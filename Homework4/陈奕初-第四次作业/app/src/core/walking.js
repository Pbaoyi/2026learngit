import { walkDistance } from './geo.js';
import { WaterIndex } from './water.js';

const SCALE = 1e7;
const LON_M = 0.00951;
const LAT_M = 0.01112;
const CELL = 20000;
const SNAP_LIMIT = 120;
// Allow for rounding a map pin to four decimal places (about 7.3 m).
const BRIDGE_TOLERANCE = 8;
const LOCAL_RADIUS = 200; // Fast pass for nearby alternate pins.
const INDEX_MASK = 0x1fffffff;
const STEPS = 0x20000000;
const BACKWARD = 0x40000000;
const FORWARD = 0x80000000;
const CELL_KEY = (x, y) => x * 100000 + y;

const distance = (x, y, xx, yy) => Math.hypot((x - xx) * LON_M, (y - yy) * LAT_M);

class Queue {
  nodes = [];
  costs = [];

  push(node, cost) {
    let index = this.nodes.length;
    while (index) {
      const parent = (index - 1) >> 1;
      if (this.costs[parent] <= cost) break;
      this.nodes[index] = this.nodes[parent];
      this.costs[index] = this.costs[parent];
      index = parent;
    }
    this.nodes[index] = node;
    this.costs[index] = cost;
  }

  pop() {
    const winner = this.nodes[0];
    this.cost = this.costs[0];
    const node = this.nodes.pop();
    const cost = this.costs.pop();
    const size = this.nodes.length;
    if (!size) return winner;
    let index = 0;
    while (index * 2 + 1 < size) {
      let child = index * 2 + 1;
      if (child + 1 < size && this.costs[child + 1] < this.costs[child]) child++;
      if (this.costs[child] >= cost) break;
      this.nodes[index] = this.nodes[child];
      this.costs[index] = this.costs[child];
      index = child;
    }
    this.nodes[index] = node;
    this.costs[index] = cost;
    return winner;
  }
}

export class WalkingNetwork {
  constructor(binary, water) {
    const header = new DataView(binary);
    const count = header.getUint32(4, true);
    const edges = header.getUint32(8, true);
    if (header.getUint32(0, true) !== 0x31575053 || !count || binary.byteLength !== 16 + count * 12 + edges * 4) {
      throw new Error('OSM 步行网络文件格式无效。');
    }
    this.xy = new Int32Array(binary, 12, 2 * count);
    this.offsets = new Uint32Array(binary, 12 + count * 8, count + 1);
    this.neighbors = new Uint32Array(binary, 16 + count * 12, edges);
    this.cells = new Map();
    this.water = water?.length ? new WaterIndex(water) : null;
    this.next = new Int32Array(count);
    this.snapCache = new Map();
    for (let i = 0; i < count; i++) {
      const key = CELL_KEY(Math.floor(this.xy[2 * i] / CELL), Math.floor(this.xy[2 * i + 1] / CELL));
      this.next[i] = this.cells.get(key) ?? -1;
      this.cells.set(key, i);
    }
    this.serial = 0;
    this.stamps = new Uint32Array(count);
    this.costs = new Float64Array(count);
    this.parents = new Int32Array(count);
    this.viaSteps = new Uint8Array(count);
  }

  point(node) {
    return [this.xy[2 * node] / SCALE, this.xy[2 * node + 1] / SCALE];
  }

  nearbyPoints(place, radius, limit, eligible) {
    const lon = Math.round(place.lon * SCALE);
    const lat = Math.round(place.lat * SCALE);
    const range = Math.ceil(radius / (CELL * LON_M));
    const x = Math.floor(lon / CELL);
    const y = Math.floor(lat / CELL);
    const nearest = [];
    for (let i = x - range; i <= x + range; i++) for (let j = y - range; j <= y + range; j++) {
      for (let node = this.cells.get(CELL_KEY(i, j)) ?? -1; node >= 0; node = this.next[node]) {
        const meters = distance(lon, lat, this.xy[2 * node], this.xy[2 * node + 1]);
        if (meters <= radius && this.offsets[node + 1] > this.offsets[node]) nearest.push({ node, meters });
      }
    }
    nearest.sort((a, b) => a.meters - b.meters);
    const selected = [];
    for (const { node } of nearest) {
      const [lon, lat] = this.point(node);
      const candidate = { lon, lat, networkNode: node };
      if (!eligible(candidate) || selected.some((p) => distance(p.lon * SCALE, p.lat * SCALE, lon * SCALE, lat * SCALE) < 30)) continue;
      selected.push(candidate);
      if (selected.length >= limit) break;
    }
    return selected;
  }

  // Keep the original pin for display. Only substitute the Dijkstra endpoint and
  // charge the estimated approach against both the distance and the time budget.
  alternateSnaps(place, reverse) {
    if (place.station || place.node || place.approaches?.length || Number.isInteger(place.networkNode)) return [];
    const primary = this.snap(place);
    const direction = reverse ? BACKWARD : FORWARD;
    const points = this.nearbyPoints(place, primary ? 40 : LOCAL_RADIUS, 6, ({networkNode: node}) => {
      if (node === primary?.node || this.water?.blocks(place, ...this.point(node))) return false;
      for (let i = this.offsets[node]; i < this.offsets[node + 1]; i++) {
        if (this.neighbors[i] & direction) return true;
      }
      return false;
    });
    return points.map(p => ({ ...place, networkNode: p.networkNode,
      linkMeters: walkDistance(place.lon, place.lat, p.lon, p.lat) }));
  }

  // Expand only for unmapped pins. Anchor to the nearest road, even if it
  // is disconnected: choosing the nearest *connected* road can jump an island.
  extendedPin(place) {
    if (place.station || place.node || place.approaches?.length || this.snap(place) || this.water?.blocks(place)) return;
    const { xy } = this;
    const x = Math.round(place.lon * SCALE), y = Math.round(place.lat * SCALE);
    let best = Infinity, node;
    let west = Infinity, east = -Infinity, south = Infinity, north = -Infinity;
    for (let n = 0; n < this.next.length; n++) {
      const lon = xy[n * 2], lat = xy[n * 2 + 1];
      west = Math.min(west, lon); east = Math.max(east, lon);
      south = Math.min(south, lat); north = Math.max(north, lat);
      const d = ((x - lon) * LON_M) ** 2 + ((y - lat) * LAT_M) ** 2;
      if (d < best && this.offsets[n + 1] > this.offsets[n]) { best = d; node = n; }
    }
    if (node == null || x < west || x > east || y < south || y > north) return;
    if (this.water?.blocks(place, ...this.point(node))) {
      // Try roads around the nearest one on this bank. Never search past
      // a water barrier for an arbitrary distant transit-connected road.
      const [dry] = this.nearbyPoints(place, Math.sqrt(best) + LOCAL_RADIUS, 1,
        p => !this.water.blocks(place, p.lon, p.lat));
      if (!dry) return;
      node = dry.networkNode;
    }
    return { ...place, networkNode: node, linkMeters: walkDistance(place.lon, place.lat, ...this.point(node)) };
  }

  retryAccess(place, targets, options) {
    const result = new Map();
    if (!targets.length || options.avoidSteps || options.accessibility) return result;
    let closest = Infinity;
    const candidates = this.alternateSnaps(place, options.reverse);
    if (!candidates.length && options.limit === Infinity) {
      const pin = this.extendedPin(place);
      if (pin) candidates.push(pin);
    }
    for (const candidate of candidates) {
      // Compare nearby alternatives, but don't jump to a distant road to save a walk.
      if (candidate.linkMeters > closest + 45) break;
      const paths = this.path(candidate, targets, options);
      if (paths.size) closest = Math.min(closest, candidate.linkMeters);
      for (const [key, path] of paths) {
        if (path.sec < (result.get(key)?.sec ?? Infinity)) result.set(key, path);
      }
    }
    return result;
  }

  directWalk(from, to, options) {
    const direct = this.path(from, [to], options).get(0);
    if (direct || options.avoidSteps || options.accessibility) return direct;
    // Never shortcut two mapped but disconnected roads (e.g. opposite riverbanks).
    const a = this.snap(from), b = this.snap(to);
    if (a && b) return;
    const starts = a ? [from] : this.alternateSnaps(from, false);
    const ends = b ? [to] : this.alternateSnaps(to, true);
    if (!starts.length) {
      const pin = this.extendedPin(from);
      if (pin) starts.push(pin);
    }
    if (!ends.length) {
      const pin = this.extendedPin(to);
      if (pin) ends.push(pin);
    }
    for (const start of starts) {
      const choices = this.path(start, ends, options);
      if (choices.size) return [...choices.values()].sort((x,y) => x.sec - y.sec)[0];
    }
  }

  // Only resolve a water pin if it lies on an existing mapped crossing.
  // Road segments are split at 45 m during import, so their endpoints
  // are in this cell or a neighboring cell.
  crossing(place, x, y) {
    const { xy, offsets, neighbors } = this;
    const cx = Math.floor(x / CELL), cy = Math.floor(y / CELL);
    let best = null;
    for (let i = cx - 1; i <= cx + 1; i++) for (let j = cy - 1; j <= cy + 1; j++) {
      for (let a = this.cells.get(CELL_KEY(i, j)) ?? -1; a >= 0; a = this.next[a]) {
        const ax = xy[2 * a], ay = xy[2 * a + 1];
        for (let k = offsets[a]; k < offsets[a + 1]; k++) {
          const edge = neighbors[k], b = edge & INDEX_MASK;
          if (a >= b) continue; // both endpoints carry reciprocal direction flags
          const dx = (xy[2 * b] - ax) * LON_M, dy = (xy[2 * b + 1] - ay) * LAT_M;
          const length2 = dx * dx + dy * dy;
          if (!length2) continue;
          const t = ((x - ax) * LON_M * dx + (y - ay) * LAT_M * dy) / length2;
          if (t < 0 || t > 1) continue;
          const px = ax + t * (xy[2 * b] - ax), py = ay + t * (xy[2 * b + 1] - ay);
          const meters = distance(x, y, px, py);
          if (meters > BRIDGE_TOLERANCE || meters >= (best?.meters ?? Infinity)) continue;
          const projection = [px / SCALE, py / SCALE];
          if (!this.water.blocks({lon: projection[0], lat: projection[1]})) continue;
          best = { a, b, edge, t, length: Math.sqrt(length2), projection, meters };
        }
      }
    }
    return best;
  }

  snap(place) {
    if (Number.isInteger(place.networkNode)) return { node: place.networkNode, meters: place.linkMeters ?? place.stopSnapM ?? 0 };
    const lon = Math.round(place.lon * SCALE);
    const lat = Math.round(place.lat * SCALE);
    const key = lon + ',' + lat;
    if (this.snapCache.has(key)) return this.snapCache.get(key);
    const x = Math.floor(lon / CELL);
    const y = Math.floor(lat / CELL);
    let best = null;
    let bestDistance = SNAP_LIMIT;
    for (let i = x - 1; i <= x + 1; i++) {
      for (let j = y - 1; j <= y + 1; j++) {
        for (let node = this.cells.get(CELL_KEY(i, j)) ?? -1; node >= 0; node = this.next[node]) {
          const meters = distance(lon, lat, this.xy[2 * node], this.xy[2 * node + 1]);
          if (meters < bestDistance && !(meters > 0 && this.water?.blocks(place, ...this.point(node)))) {
            bestDistance = meters;
            best = { node, meters };
          }
        }
      }
    }
    if (!best && this.water?.blocks(place)) best = this.crossing(place, lon, lat);
    if (this.snapCache.size >= 1600) this.snapCache.delete(this.snapCache.keys().next().value);
    this.snapCache.set(key, best);
    return best;
  }

  path(from, targets, { reverse = false, limit = 4200, extraAfterFirst = Infinity, speed = 1.25, stairsPenalty = 0.28, preferDistance = false, avoidSteps = false } = {}) {
    const origin = this.snap(from);
    const output = new Map();
    if (!origin || !targets.length) return output;
    const penalty = preferDistance ? 0 : stairsPenalty * speed;
    // A projection is a virtual point on one directed edge. Only seed
    // endpoints reachable in the requested direction, including for egress.
    function links(snap, leaving) {
      if (!snap.projection) return [snap];
      const { a, b, edge, t, length, meters, projection } = snap;
      if (avoidSteps && (edge & STEPS)) return [];
      const link = (node, partial) => ({ node, meters: meters + partial,
        partial, projection, stepM: edge & STEPS ? partial : 0 });
      const result = [];
      if (edge & (leaving ? BACKWARD : FORWARD)) result.push(link(a, length * t));
      if (edge & (leaving ? FORWARD : BACKWARD)) result.push(link(b, length * (1 - t)));
      return result;
    }
    const starts = links(origin, !reverse);
    if (!starts.length) return output;
    const endPoints = new Map();
    targets.forEach((target, key) => {
      const snap = this.snap(target);
      if (!snap) return;
      if (origin.projection && snap.a === origin.a && snap.b === origin.b) {
        const delta = snap.t - origin.t;
        const partial = Math.abs(delta) * origin.length;
        const stepM = origin.edge & STEPS ? partial : 0;
        const snapM = origin.meters + snap.meters;
        const m = partial + snapM;
        if ((!delta || (origin.edge & ((delta > 0) !== reverse ? FORWARD : BACKWARD))) && m + stepM * penalty <= limit) {
          const geom = [[from.lon, from.lat], origin.projection, snap.projection, [target.lon, target.lat]];
          output.set(key, { m, sec: m / speed + stepM * stairsPenalty, stepM, snapM, osm: true, geom: reverse ? geom.reverse() : geom });
          return;
        }
      }
      for (const link of links(snap, reverse)) {
        if (!endPoints.has(link.node)) endPoints.set(link.node, []);
        endPoints.get(link.node).push({ ...link, target, key });
      }
    });
    if (!endPoints.size) return output;
    if (++this.serial >= 0xffffffff) {
      this.stamps.fill(0);
      this.serial = 1;
    }
    const marker = this.serial;
    const { xy, offsets, neighbors, stamps, costs, parents, viaSteps } = this;
    const queue = new Queue();
    const direction = reverse ? BACKWARD : FORWARD;
    // For point-to-point walks and small sets of bike parking locations, use
    // distance to their bounding box as a lower bound. Keep the ordinary
    // Dijkstra order when collecting stations beyond the first arrival.
    let estimate = () => 0;
    if (endPoints.size <= 8 && extraAfterFirst === Infinity) {
      const nodes = [...endPoints.keys()];
      const xs = nodes.map(n => xy[2 * n]), ys = nodes.map(n => xy[2 * n + 1]);
      const west = Math.min(...xs), east = Math.max(...xs), south = Math.min(...ys), north = Math.max(...ys);
      estimate = n => {
        const x = xy[2 * n], y = xy[2 * n + 1];
        return Math.hypot(Math.max(0, west - x, x - east) * LON_M, Math.max(0, south - y, y - north) * LAT_M);
      };
    }
    for (const start of starts) {
      stamps[start.node] = marker;
      costs[start.node] = start.meters + (start.stepM ?? 0) * penalty;
      parents[start.node] = -1;
      queue.push(start.node, costs[start.node] + estimate(start.node));
    }
    while (queue.nodes.length && endPoints.size) {
      const node = queue.pop();
      if (queue.cost !== costs[node] + estimate(node)) continue;
      if (queue.cost > limit) break;
      const found = endPoints.get(node);
      if (found) {
        const points = [];
        let stepsM = 0;
        let meters = 0;
        let root = node;
        for (let i = node; i !== -1; i = parents[i]) {
          root = i;
          points.push(this.point(i));
          const p = parents[i];
          if (p === -1) continue;
          const segment = distance(xy[i * 2], xy[i * 2 + 1], xy[p * 2], xy[p * 2 + 1]);
          meters += segment;
          if (viaSteps[i]) stepsM += segment;
        }
        points.reverse();
        const start = starts.find(s => s.node === root);
        if (start.projection) points.unshift(start.projection);
        for (const goal of found) {
          const m = meters + start.meters + goal.meters;
          const snapM = start.meters + goal.meters - (start.partial ?? 0) - (goal.partial ?? 0);
          const stepM = stepsM + (start.stepM ?? 0) + (goal.stepM ?? 0);
          const sec = m / speed + stepM * stairsPenalty;
          if (m + stepM * penalty > limit || sec >= (output.get(goal.key)?.sec ?? Infinity)) continue;
          const geom = [[from.lon, from.lat], ...points];
          if (goal.projection) geom.push(goal.projection);
          geom.push([goal.target.lon, goal.target.lat]);
          output.set(goal.key, { m, sec,
            ...(from.linkMeters || goal.target.linkMeters ? { snapFallback: true,
              estimatedStartM: (reverse ? goal.target : from).linkMeters ?? 0,
              estimatedEndM: (reverse ? from : goal.target).linkMeters ?? 0 } : {}),
            osm: true, stepM, snapM, geom: reverse ? geom.reverse() : geom });
        }
        // Bound only the collection of alternatives, never the first reachable path.
        if (output.size) limit = Math.min(limit, queue.cost + extraAfterFirst);
        endPoints.delete(node);
      }
      for (let i = offsets[node]; i < offsets[node + 1]; i++) {
        const edge = neighbors[i];
        if (!(edge & direction)) continue;
        const other = edge & INDEX_MASK;
        const step = Boolean(edge & STEPS);
        if (avoidSteps && step) continue;
        const meters = distance(xy[node * 2], xy[node * 2 + 1], xy[other * 2], xy[other * 2 + 1]);
        const next = costs[node] + meters * (1 + Number(step && !preferDistance) * stairsPenalty * speed);
        if (next > limit || (stamps[other] === marker && costs[other] <= next)) continue;
        stamps[other] = marker;
        costs[other] = next;
        parents[other] = node;
        viaSteps[other] = Number(step);
        queue.push(other, next + estimate(other));
      }
    }
    return output;
  }
}

export async function loadWalkingNetwork(file = '/data/walking.bin.gz', water) {
  const response = await fetch(file);
  if (!response.ok || !response.body) throw new Error('无法加载本地 OSM 路网。');
  const stream = response.body.pipeThrough(new DecompressionStream('gzip'));
  return new WalkingNetwork(await new Response(stream).arrayBuffer(), water);
}
