import { fixedSchedule, sectionSchedule } from './headways.js';
import { haversine, WALK_SPEED, walkDistance } from './geo.js';
import { fareOf, railFareOf } from './router.js';
import { selectRoutes } from './route-efficiency.js';
import { walkingCost } from './prefs.js';
import { visitWindow } from './visits.js';
import { addFacility, StationFacilities } from './accessibility.js';

const ACCESS_RADIUS = 2600;
const ACCESS_STATIONS = 8;
const ACCESS_PATH_LIMIT = 3600;
const STANDARD_ROUNDS = 7;
const MAX_LABELS = 4;
const DAY = 1440;
const END_OF_SEARCH = 30 * 60;
const EPS = 1e-6;

const point = (place) => [place.lon, place.lat];
const rideKey = (edge) => edge.f + '>' + edge.t;
const normalize = (name) => ({
  '蟠祥路·国家会计学院': '国家会展中心',
  '新天地': '一大会址·新天地',
  '黄陂南路': '一大会址·黄陂南路',
})[name] || name;

function clockType(dow) {
  if (dow === 5) return 3;
  return dow === 0 || dow === 6 ? 1 : 0;
}

function cumulative(edges) {
  const minutes = [0];
  for (const edge of edges) minutes.push(minutes.at(-1) + edge.s / 60);
  return minutes;
}

function windowsFor(graph, pattern) {
  const { nodes, line, circle, minutes } = pattern;
  const terminal = graph.nodes.get(nodes[pattern.boardCount - 1]).st;
  const table = graph.raw.firstlast[line] || {};
  const known = nodes.slice(0, pattern.boardCount).map((id, i) => {
    const rows = table[graph.nodes.get(id).st] || [];
    return rows.filter((r) => {
      if (circle) return r.dir.includes(circle[0]);
      const [origin, destination] = r.dir.includes('始发') ? r.dir.split(/始发\s*往/) : ['', r.dir.replace(/^往/, '')];
      if (normalize(destination.trim()) !== terminal) return false;
      const source = origin.trim();
      return !source || nodes.slice(0, i + 1).some((node) => graph.nodes.get(node).st === normalize(source));
    }).map((r) => [r.f, r.l < r.f ? r.l + DAY : r.l]);
  });
  return known.map((local, i) => {
    if (local.length) return { first: Math.min(...local.map((row) => row[0])),
      last: Math.max(...local.map((row) => row[1])), estimated: false };
    const neighbor = known.map((rows, j) => ({ rows, j }))
      .filter(({ rows }) => rows.length)
      .sort((a, b) => Math.abs(minutes[a.j] - minutes[i]) - Math.abs(minutes[b.j] - minutes[i]))[0];
    if (neighbor) {
      const { rows, j } = neighbor;
      const offset = minutes[i] - minutes[j];
      return { first: Math.min(...rows.map((row) => row[0])) + offset,
        last: Math.max(...rows.map((row) => row[1])) + offset, estimated: true };
    }
    return { first: 330 + minutes[i], last: 1385 + minutes[i], estimated: true };
  });
}

function prepare(graph) {
  const rides = new Map(graph.raw.edges.filter((e) => e.k === 'ride').map((e) => [rideKey(e), e]));
  return graph.raw.patterns.map((source, id) => {
    const original = source.nodes;
    const loop = Boolean(source.circle && original[0] === original.at(-1));
    const boardCount = original.length - Number(loop);
    const nodes = loop ? [...original.slice(0, -1), ...original] : original;
    const edges = nodes.slice(1).map((node, i) => rides.get(nodes[i] + '>' + node));
    if (edges.some((edge) => !edge)) throw new Error('地铁站序与区间数据不一致');
    const metres = [0];
    for (const edge of edges) metres.push(metres.at(-1) + edge.m);
    const pattern = { ...source, id, nodes, edges, minutes: cumulative(edges), metres, boardCount, loop };
    pattern.schedule = sectionSchedule(graph, pattern);
    pattern.fixed = fixedSchedule(graph, pattern);
    if (!pattern.fixed) pattern.windows = windowsFor(graph, pattern);
    return pattern;
  });
}

function junctions(graph) {
  return new Set([...graph.nodes.keys()].filter((id) =>
    new Set(graph.edgesFrom(id).filter((edge) => edge.k === 'ride').map((edge) => edge.t)).size > 2));
}

function departure(graph, pattern, i, clock, dow, j, boardLimit, nonstop = false) {
  if (pattern.fixed) {
    for (const offset of [0, 1]) {
      const d = pattern.fixed(i, j, (dow + offset) % 7, clock - offset * DAY - EPS, nonstop);
      if (d && d.time + offset * DAY <= boardLimit) {
        return { ...d, time: Math.max(clock, d.time + offset * DAY), estimated: false, variability: 0 };
      }
    }
    return null;
  }
  const { first, last, estimated } = pattern.windows[i];
  const day = Math.floor(clock / DAY);
  for (const offset of [day - 1, day, day + 1]) {
    const start = first + offset * DAY;
    const end = last + offset * DAY;
    if (clock > end + EPS || start > boardLimit) continue;
    const ready = Math.max(clock, start);
    const type = clockType((dow + offset + 7) % 7);
    const seconds = pattern.schedule?.interval(i, j, (dow + offset + 7) % 7, ready);
    const h = (seconds ?? graph.headway(pattern.line, type, ready)) / 60;
    const time = clock <= start ? start : Math.min(end, ready + h / 2);
    if (time <= boardLimit) return {
      time, estimated, variability: clock <= start ? 0 : Math.min(h, Math.max(0, end - ready)),
    };
  }
  return null;
}

function stationAccessPoints(graph, facilities, reverse) {
  return graph.stationList.flatMap((station) => {
    const name = station.name;
    const original = graph.raw.entrances?.[name] || [];
    const records = Object.values(facilities.stations?.[name]?.gates || {});
    const gates = facilities.gateTargets({ station: name }, reverse, original);
    if (gates.length) return gates.map((gate) => ({ ...gate, station: name, gate: gate.name }));
    if (original.length || records.some((gate) => gate.locations.length) || (records.length && records.every((gate) => gate.open === false))) return [];
    return [{ lon: station.lon, lat: station.lat, station: name, gate: null }];
  });
}

// Line-specific stop coordinates approximate the platform. No indoor geometry is available.
function stationWalk(node, target, reverse, profile) {
  const distance = target?.gate ? walkDistance(node.lon, node.lat, target.lon, target.lat) : NaN;
  const fallback = !(distance >= 0 && distance <= 1300);
  const m = fallback ? 110 : Math.round(distance);
  const overhead = reverse ? 30 : 60;
  return { type: 'station', station: target?.station || node.node.split('|')[0], gate: target?.gate,
    line: node.line, m, sec: m / (profile.speed ?? WALK_SPEED) + overhead, overhead, fallback, geom: [] };
}

function endpoints(graph, walking, access, place, reverse, profile, facilities, stationLimit) {
  const result = new Map();
  const action = reverse ? 'egress' : 'access';
  const detail = (node, gate) => facilities?.use(graph.nodes.get(node.node), action, gate);
  const explicit = graph.nodes.get(place.node);
  const station = place.station || explicit?.st;
  const meters = path => path.m + (path.indoor?.m ?? 0);
  const score = path => profile.preferDistance && !facilities ? meters(path)
    : path.sec + (path.indoor?.sec ?? 0) + (path.facility?.penalty ?? 0) * 60;
  if (station && (!stationLimit || stationLimit === station)) {
    const gates = access.filter(target => target.station === station);
    for (const node of graph.stationNodes.get(station) || []) {
      if (explicit) {
        if (node.node === place.node) result.set(node.node, { m: 0, sec: 0, facility: detail(node) });
        continue;
      }
      // An unmapped station has a placeholder. An empty list means all known gates disallow this direction.
      if (!gates.length) continue;
      const options = gates.map(target => ({
        m: 0, sec: 0, gate: target.gate, indoor: stationWalk(node, target, reverse, profile),
        facility: detail(node, target.gate ? { name: target.gate, code: target.code } : undefined),
      }));
      const best = options.reduce((a,b) => score(a) <= score(b) ? a : b);
      if (best.facility?.gate) best.facility.recommendedGate = true;
      result.set(node.node, best);
    }
  }
  if (!walking) {
    for (const nearby of graph.nearbyStations(place.lon, place.lat, ACCESS_RADIUS, ACCESS_STATIONS)) {
      if (nearby.station === station || (stationLimit && nearby.station !== stationLimit)) continue;
      for (const node of nearby.nodes) {
        const m = walkDistance(place.lon, place.lat, node.lon, node.lat);
        result.set(node.node, { m, sec: m / (profile.speed ?? WALK_SPEED), facility: detail(node, {}),
          indoor: stationWalk(node, nearby, reverse, profile) });
      }
    }
    return result;
  }

  function findConnections(start, limit, placeAccess, retry = false) {
    const targets = access.filter((target) => (!stationLimit || stationLimit === target.station)
      && station !== target.station && haversine(start.lon, start.lat, target.lon, target.lat) <= limit + 25);
    const options = { ...profile, reverse, limit, extraAfterFirst: ACCESS_PATH_LIMIT };
    const paths = retry ? walking.retryAccess(start, targets, options) : walking.path(start, targets, options);
    for (const [index, connection] of paths) {
      const target = targets[index];
      for (const node of graph.stationNodes.get(target.station)) {
        const original = result.get(node.node);
        const facility = detail(node, { name: target.gate, code: target.code });
        const item = { ...connection, gate: target.gate, station: target.station, facility, placeAccess,
          indoor: stationWalk(node, target, reverse, profile), stationAccessApprox: !target.gate };
        if (!original) {
          result.set(node.node, item);
          continue;
        }
        const { alternate, ...prior } = original;
        const winner = score(item) < score(prior) ? item : prior;
        const shortest = [item, prior, alternate].filter(Boolean).reduce((a, b) => meters(a) <= meters(b) ? a : b);
        result.set(node.node, meters(shortest) < meters(winner) ? { ...winner, alternate: shortest } : winner);
      }
    }
  }
  const limits = [ACCESS_PATH_LIMIT, Infinity];
  for (const limit of limits) {
    findConnections(place, limit);
    if (!result.size) {
      for (const entrance of place.approaches || []) findConnections(entrance, limit, entrance.name);
    }
    if (result.size || station) break;
  }
  if (!result.size && walking.retryAccess && !station) {
    findConnections(place, Infinity, undefined, true);
  }
  return result;
}

const variance = (minutes, factor) => (minutes * factor) ** 2;
const buffer = (l) => 1.28 * Math.sqrt(l.sigma2);

const labelFare = (l) => l.farePaid + fareOf(l.fareDistance);

function closeFare(label) {
  return label.fareDistance == null ? label : { ...label, farePaid: labelFare(label), fareDistance: 0 };
}

function preference(l, w, start) {
  return (l.clock - start - l.stopMin) * w.time + l.transfers * w.transfer
    + walkingCost(l.walkM, l.transferM, w)
    + l.wait * w.wait + l.exits * w.exit + buffer(l) * w.risk + l.facilityPenalty
    + (l.fareDistance == null ? 0 : labelFare(l) * w.fare);
}

const dimensions = (l) => [l.clock, l.clock - l.stopMin, l.transfers, l.walkM, l.transferM, l.wait, l.exits, l.sigma2,
  l.facilityPenalty, l.farePaid, l.fareDistance ?? 0];

function addLabel(list, label, max, score) {
  const dims = dimensions(label);
  const dominates = (a, b) => a.every((v, i) => v <= b[i] + EPS);
  if (list.some((old) => dominates(dimensions(old), dims))) return;
  for (let i = list.length - 1; i >= 0; i--) {
    if (dominates(dims, dimensions(list[i]))) list.splice(i, 1);
  }
  list.push(label);
  if (list.length <= max) return;
  const ranked = [
    ...[score, (l) => l.clock, (l) => l.walkM,
      ...(label.fareDistance == null ? [] : [labelFare]), (l) => l.wait, buffer]
      .map((metric) => list.reduce((a, b) => metric(a) <= metric(b) ? a : b)),
    ...list.toSorted((a, b) => score(a) - score(b)),
  ];
  list.splice(0, list.length, ...[...new Set(ranked)].slice(0, max));
}

function put(map, node, label, score) {
  if (!map.has(node)) map.set(node, []);
  addLabel(map.get(node), label, MAX_LABELS, score);
}

function walk(label, distance, kind, from, to, extra = {}) {
  const minutes = (extra.sec ?? distance / WALK_SPEED) / 60;
  return {
    ...label, clock: label.clock + minutes, walkM: label.walkM + distance,
    sigma2: label.sigma2 + variance(minutes, kind === 'transfer' ? 0.22 : 0.18),
    prev: label,
    leg: { type: kind === 'transfer' ? 'transfer' : 'walk', kind,
      m: distance, sec: minutes * 60, from: from.name || from.st, to: to.name || to.st,
      departClock: label.clock, arriveClock: label.clock + minutes,
      geom: [point(from), point(to)], ...extra },
  };
}

function rideLabel(on, pattern, j) {
  const { label, i, departure: d } = on;
  const travel = d.travel ?? (pattern.minutes[j] - pattern.minutes[i]);
  return {
    ...label, clock: d.time + travel, boardings: label.boardings + 1,
    fareDistance: label.fareDistance == null ? undefined : label.fareDistance + pattern.metres[j] - pattern.metres[i],
    wait: label.wait + d.time - label.clock,
    sigma2: label.sigma2 + (d.variability ** 2) / 12 + variance(travel, 0.045),
    prev: label, leg: { type: 'ride', pattern, i, j, waitSec: (d.time - label.clock) * 60,
      departClock: d.time, arriveClock: d.time + travel,
      estimatedWindow: d.estimated, ...(on.nonstop && { nonstop: true }), sec: travel * 60 },
  };
}

function connectorLabels(label, connector, action, from, to) {
  const { alternate, ...primary } = connector;
  return (alternate ? [primary, alternate] : [primary]).map(({ facility, indoor, ...path }) => {
    const entry = action === 'access';
    const platform = entry ? to : from;
    let next = label;
    if (indoor && !entry) next = walk(next, indoor.m, 'exit', platform, platform, indoor);
    if (path.m) next = walk(next, path.m, action, from, to, path);
    if (indoor && entry) next = walk(next, indoor.m, 'entry', platform, platform, indoor);
    return addFacility(next, facility);
  });
}

function segments(graph, patterns, junctionNodes, from, to, access, seed, req, score, facilities) {
  let ready = new Map();
  let reboard = new Map();
  const { sources, targets } = access;
  const results = [];
  const deadline = req.deadline ?? END_OF_SEARCH;
  const finish = (label) => {
    if (label.clock <= deadline) addLabel(results, label, 12, score);
  };
  for (const [id, connector] of sources) {
    for (const label of connectorLabels(seed, connector, 'access', from, graph.nodes.get(id))) put(ready, id, label, score);
  }

  if (!targets.size) return results;
  const earliest = new Map();
  for (let round = 0; ready.size || reboard.size; round++) {
    if (round >= STANDARD_ROUNDS && results.length) break;
    const arrived = new Map();
    for (const pattern of patterns) {
      if (!pattern.nodes.some((id) => ready.has(id) || reboard.has(id))) continue;
      const zones = pattern.schedule?.zones;
      const predict = (on, j) => {
        if (on.zone !== zones?.[j - 1]) {
          on.departure = departure(graph, pattern, on.i, on.label.clock, req.dow, j, deadline);
          on.zone = zones[j - 1];
        }
        const d = on.departure;
        return d && d.time - on.label.clock <= (req.maxWait ?? 45) + EPS ? rideLabel(on, pattern, j) : null;
      };
      let onboard = [];
      for (let j = 0; j < pattern.nodes.length; j++) {
        const node = pattern.nodes[j];
        onboard = onboard.filter((on) => !pattern.loop || j - on.i < pattern.boardCount);
        for (const on of onboard) {
          const label = predict(on, j);
          if (!label) continue;
          if (label.clock <= deadline) put(arrived, node, label, score);
        }
        if (j >= pattern.boardCount || j === pattern.nodes.length - 1 || (!ready.has(node) && !reboard.has(node))) continue;
        // Keep labels from different boarding sections independent until the exit is known.
        const next = new Map();
        function retain(on) {
          const prediction = predict(on, j + 1);
          if (!prediction) return;
          const key = zones?.[on.i] ?? 0;
          if (!next.has(key)) next.set(key, []);
          if (pattern.loop) next.get(key).push({ ...prediction, on });
          else addLabel(next.get(key), { ...prediction, on }, MAX_LABELS, score);
        }
        for (const on of onboard) retain(on);
        const sameLine = reboard.has(node) ? [...reboard.get(node).values()].flat() : [];
        for (const label of [...(ready.get(node) || []), ...sameLine]) {
          const previous = label.leg?.sameLineArrival;
          if (previous && (previous.pattern === pattern || pattern.nodes[j + 1] === previous.inbound)) continue;
          if (pattern.line === '16-exp') {
            // Direct trains skip intermediate stops and must not be pruned by the next-stop wait limit.
            for (let k = j + 1; k < pattern.nodes.length; k++) {
              for (const nonstop of (j === 0 && k === pattern.nodes.length - 1 ? [false, true] : [false])) {
                const d = departure(graph, pattern, j, label.clock, req.dow, k, deadline, nonstop);
                if (!d || d.time - label.clock > (req.maxWait ?? 45) + EPS) continue;
                const arrival = rideLabel({ label, i: j, departure: d, nonstop }, pattern, k);
                if (arrival.clock <= deadline) put(arrived, pattern.nodes[k], arrival, score);
              }
            }
            continue;
          }
          const d = departure(graph, pattern, j, label.clock, req.dow, j + 1, deadline);
          if (d) retain({ label, i: j, departure: d, zone: zones?.[j] });
        }
        onboard = [...next.values()].flatMap(list => list.map(l => l.on));
      }
    }

    ready = new Map();
    reboard = new Map();
    for (const [node, labels] of arrived) {
      const fromNode = graph.nodes.get(node);
      const connector = targets.get(node);
      for (const label of labels) {
        if (connector) for (const next of connectorLabels(label, connector, 'egress', fromNode, to)) finish(next);
        // In recovery rounds, expand only new or earlier arrivals. Keep
        // inbound branches distinct where same-line transfers are possible.
        const key = junctionNodes.has(node)
          ? node + ':' + label.leg.pattern.id + ':' + label.leg.pattern.nodes[label.leg.j - 1] : node;
        const prior = earliest.get(key) ?? Infinity;
        if (label.clock < prior) earliest.set(key, label.clock);
        else if (round >= STANDARD_ROUNDS) continue;
        if (junctionNodes.has(node)) {
          const { pattern, j } = label.leg;
          const moved = walk(label, 35, 'transfer', fromNode, fromNode, {
            station: fromNode.st, sec: 90, exit: false, mode: '同线',
            fromLine: pattern.line, toLine: pattern.line, sameLineArrival: { pattern, inbound: pattern.nodes[j - 1] },
          });
          moved.transferM += 35;
          moved.transfers++;
          if (!reboard.has(node)) reboard.set(node, new Map());
          put(reboard.get(node), pattern.id + ':' + pattern.nodes[j - 1],
            addFacility(moved, facilities?.use(fromNode, 'transfer', undefined, fromNode)), score);
        }
        for (const edge of graph.edgesFrom(node)) {
          if (edge.k === 'ride') continue;
          const toNode = graph.nodes.get(edge.t);
          const moved = walk(label, edge.m, 'transfer', fromNode, toNode, {
            station: edge.station, sec: edge.s, exit: !!edge.exit, mode: edge.mode,
            fromLine: fromNode.line, toLine: toNode.line,
          });
          moved.transferM += edge.m;
          moved.transfers++;
          moved.exits += Number(edge.exit);
          put(ready, edge.t, addFacility(edge.exit ? closeFare(moved) : moved,
            facilities?.use(fromNode, 'transfer', undefined, toNode)), score);
        }
      }
    }
  }
  return results;
}

function assemble(graph, label, start, weights, facilities) {
  const legs = [];
  let rideM = 0;
  for (let l = label; l?.leg; l = l.prev) {
    if (l.leg.type !== 'ride') {
      const { sameLineArrival, ...leg } = l.leg;
      legs.push(leg);
      continue;
    }
    const { pattern, i, j, ...leg } = l.leg;
    const nodes = pattern.nodes.slice(i, j + 1).map((id) => graph.nodes.get(id));
    const geom = [];
    for (let k = 1; k < nodes.length; k++) {
      const a = nodes[k - 1];
      const b = nodes[k];
      geom.push(...graph.sliceTrack(pattern.line, a.st, b.st, a.lon, a.lat, b.lon, b.lat));
    }
    const m = pattern.metres[j] - pattern.metres[i];
    rideM += m;
    const { name, color } = graph.lineMeta(pattern.line);
    legs.push({ ...leg, geom, m, rail: [pattern.id, i], line: pattern.line, lineName: name, color,
      from: nodes[0].st, to: nodes.at(-1).st, stops: leg.nonstop ? 1 : j - i,
      stopList: nodes.slice(leg.nonstop ? -1 : 1).map((node) => node.st),
      direction: pattern.circle || graph.nodes.get(pattern.nodes[pattern.boardCount - 1]).st });
  }
  legs.reverse();
  const geom = legs.flatMap((l) => l.geom);
  const usedLines = legs.filter((l) => l.type === 'ride').map((l) => l.line);
  const totalMin = label.clock - start;
  const destinationStop = legs.find((leg) => leg.destination);
  return { legs, geom, usedLines, totalMin, departClock: start, arriveClock: label.clock,
    destinationArrivalClock: destinationStop?.departClock ?? label.clock,
    visitMin: legs.filter((leg) => leg.type === 'stop').reduce((sum, leg) => sum + leg.staySec / 60, 0),
    venueWaitMin: legs.filter((leg) => leg.type === 'stop').reduce((sum, leg) => sum + leg.waitBeforeSec / 60, 0),
    transfers: label.transfers,
    walkM: label.walkM, transferM: label.transferM, waitSec: label.wait * 60, bufferMin: buffer(label),
    sigmaMin: Math.sqrt(label.sigma2), rideM, fare: railFareOf(legs),
    userCost: preference(label, weights, start),
    ...(facilities && { accessibility: { asOf: facilities.asOf, uses: label.facilityUses } }) };
}

export class RaptorRouter {
  constructor(graph, walking) {
    this.graph = graph;
    this.walking = walking;
    const facilities = new StationFacilities(graph.raw.accessibility);
    this.facilities = graph.raw.accessibility && facilities;
    this.accessPoints = [stationAccessPoints(graph, facilities, false), stationAccessPoints(graph, facilities, true)];
    this.accessCache = new Map();
    this.patterns = prepare(graph);
    this.junctions = junctions(graph);
  }

  boarding(leg, ready, request) {
    const [id, i] = leg.rail;
    const pattern = this.patterns[id];
    return departure(this.graph, pattern, i, ready, request.dow, leg.nonstop ? pattern.nodes.length - 1 : i + leg.stops,
      request.deadline ?? END_OF_SEARCH, leg.nonstop);
  }

  connectors(place, reverse, profile, stationLimit) {
    const key = JSON.stringify([place.lon, place.lat, place.station, place.node, place.approaches, reverse, profile, stationLimit]);
    if (this.accessCache.has(key)) return this.accessCache.get(key);
    const result = endpoints(this.graph, this.walking, this.accessPoints[Number(reverse)], place, reverse, profile,
      profile.accessibility ? this.facilities : undefined, stationLimit);
    if (this.accessCache.size >= 96) this.accessCache.delete(this.accessCache.keys().next().value);
    this.accessCache.set(key, result);
    return result;
  }

  segmentAccess(from, to, profile) {
    return {
      sources: this.connectors(from, false, profile, from.boardStation),
      targets: this.connectors(to, true, profile, to.alightStation),
    };
  }

  plan(req) {
    const { graph, patterns, junctions: junctionNodes } = this;
    const { departMin: start, weights } = req;
    const facilities = req.accessibility ? this.facilities : undefined;
    const score = (l) => preference(l, weights, start);
    const places = [req.from, ...(req.via || []), req.to];
    const profile = { speed: req.walkSpeed ?? WALK_SPEED, stairsPenalty: req.stairsPenalty ?? 0.28,
      accessibility: Boolean(req.accessibility),
      avoidSteps: Boolean(req.accessibility || req.avoidStreetSteps) };
    const closedVisits = new Set();
    const missingAccess = [];
    let labels = [{ clock: start, stopMin: 0, boardings: 0, transfers: 0, walkM: 0, transferM: 0, wait: 0, exits: 0, sigma2: 0,
      facilityPenalty: 0, facilityUses: [], farePaid: 0, fareDistance: weights.fare ? 0 : undefined }];
    for (let i = 1; i < places.length && labels.length; i++) {
      const next = [];
      const access = this.segmentAccess(places[i - 1], places[i], profile);
      const from = places[i - 1], to = places[i];
      for (const label of labels) {
        for (const result of segments(graph, patterns, junctionNodes, from, to, access, label, req, score, facilities)) {
          addLabel(next, result, i === places.length - 1 ? 12 : 4, score);
        }
      }
      if (!req.requireMetro && !from.boardStation && !to.alightStation) {
        // A direct walk can beat a long transit detour. Search through the
        // full time margin used by selectRoutes, or the entire remaining
        // journey window if we haven't found a transit option yet.
        const firstArrival = Math.min(...next.map(l => l.clock));
        const latest = Math.min(req.deadline ?? END_OF_SEARCH, firstArrival + 30);
        const remaining = latest - Math.min(...labels.map(l => l.clock));
        const limit = remaining * 60 * profile.speed;
        if (limit > 0 && haversine(from.lon, from.lat, to.lon, to.lat) <= limit * 1.02) {
          if (this.walking) access.direct = this.walking.directWalk(from, to, { ...profile, limit });
          else {
            const m = walkDistance(from.lon, from.lat, to.lon, to.lat);
            if (m <= limit) access.direct = { m, sec: m / profile.speed };
          }
          if (access.direct) for (const label of labels) {
            const arrival = walk(label, access.direct.m, 'direct', from, to, access.direct);
            if (arrival.clock <= (req.deadline ?? END_OF_SEARCH)) addLabel(next, arrival, i === places.length - 1 ? 12 : 4, score);
          }
        }
      }
      if (!access.direct) {
        for (const index of [!access.sources.size && i - 1, !access.targets.size && i]) {
          if (index === false) continue;
          const place = places[index];
          const role = index === 0 ? '起点' : index === places.length - 1 ? '终点' : '途经地 ' + index;
          missingAccess.push({ role, name: place.name, offNetwork: Boolean(this.walking && !this.walking.snap(place)),
            inWater: Boolean(this.walking?.water?.blocks(place)) });
        }
      }
      const destination = i === places.length - 1;
      const stop = places[i];
      const stay = destination ? req.destinationStayMin || 0 : stop.stayMin || 0;
      const endLimit = Math.min(req.finishDeadline ?? END_OF_SEARCH, destination ? Infinity : req.deadline ?? Infinity);
      labels = destination && !stay ? next.filter((label) => label.clock <= endLimit) : next.flatMap((label) => {
        const window = visitWindow(stop, label.clock, stay, req.dow, endLimit);
        if (!window) {
          if (stay && stop.openingHours) closedVisits.add(stop.name);
          return [];
        }
        return [{ ...closeFare(label), clock: window.end, stopMin: label.stopMin + (window.end - label.clock), prev: label,
          leg: { type: 'stop', from: stop.name, to: stop.name, m: 0, sec: (window.end - label.clock) * 60,
            departClock: label.clock, arriveClock: window.end, visitStartClock: window.start, geom: [point(stop)],
            staySec: stay * 60, waitBeforeSec: (window.start - label.clock) * 60, destination,
            venue: Boolean(stop.visitMin), activity: stop.activity, hoursChecked: window.verified } }];
      });
    }
    const seen = new Set();
    const all = labels.map((label) => assemble(graph, label, start, weights, facilities))
      .sort((a, b) => a.userCost - b.userCost || a.totalMin - b.totalMin)
      .filter((plan) => {
        const signature = JSON.stringify(plan.legs.map((l) => [l.kind || l.type, l.line, l.from, l.to, facilities && l.gate]));
        if (seen.has(signature)) return false;
        seen.add(signature);
        return true;
      });
    return { plans: selectRoutes(all, req), all,
      diagnostics: { closedVisits: [...closedVisits], disconnectedWalking: missingAccess.length > 0, missingAccess } };
  }
}
