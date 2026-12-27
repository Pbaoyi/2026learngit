import { haversine } from './geo.js';
import { busObservations } from './bus-observations.js';

const DAY = 1440;
const CELL = .009;
const RADIUS = 1350;
const PATH_LIMIT = 1500;
const UNKNOWN_WAIT = 12;
const BLUE = '#1f63a7';
const point = (p) => [p.lon, p.lat];
const gap = (a, b) => haversine(a.lon, a.lat, b.lon, b.lat);
const cellKey = (x, y) => `${x},${y}`;

function spatialIndex(places) {
  const cells = new Map();
  for (const place of places) {
    const key = cellKey(Math.floor(place.lon / CELL), Math.floor(place.lat / CELL));
    if (!cells.has(key)) cells.set(key, []);
    cells.get(key).push(place);
  }
  return (place, radius) => {
    const x = Math.floor(place.lon / CELL), y = Math.floor(place.lat / CELL);
    const range = Math.ceil(radius / 840);
    const hits = [];
    for (let i = x - range; i <= x + range; i++) for (let j = y - range; j <= y + range; j++) {
      for (const target of cells.get(cellKey(i, j)) ?? []) {
        const meters = gap(place, target);
        if (meters <= radius) hits.push({ target, meters });
      }
    }
    return hits.sort((a, b) => a.meters - b.meters);
  };
}

export function streetLeg(path, from, to, kind) {
  return { ...path, type: kind === 'transfer' ? 'transfer' : 'walk', kind, street: true,
    from: from.name, to: to.name, station: kind === 'transfer' ? to.name : undefined };
}

export function busDeparture(route, i, ready, request, live) {
  const day = Math.floor(ready / DAY);
  const travelToStop = route.minutes[i];
  const verifiedWindow = route.start != null && route.end != null;
  const night = /^(?:3[0-9]{2}路)|夜宵|夜班/.test(route.label);
  const special = /早高峰|晚高峰|定班|专班|工作日班车/.test(route.label);
  if (!verifiedWindow && special && !live) return null;
  const dateEpoch = Date.parse(request.date + 'T00:00:00+08:00');
  const upcoming = live?.departures?.map((time) => (time - dateEpoch) / 60000).filter((time) => time >= ready - 1e-6) ?? [];
  const latest = request.deadline ?? 1800;
  for (const offset of [day - 1, day, day + 1]) {
    const first = (route.start ?? (night ? 1380 : 390)) + travelToStop + offset * DAY;
    let end = route.end ?? (night ? 1710 : 1230);
    if (route.start == null && night && end < 330) end += DAY;
    const last = end + travelToStop + offset * DAY;
    if (ready > last + 1e-6 || first > latest) continue;
    const liveNext = Math.min(...upcoming.filter((time) => !verifiedWindow || time >= first - 2 && time <= last + 2));
    if (Number.isFinite(liveNext) && live.coverUntil >= dateEpoch + ready * 60000) {
      // A known next bus beyond the deadline rules out this boarding.
      // Falling through to a headway estimate would invent an earlier bus.
      if (liveNext > latest) return null;
      return { time: Math.max(ready, liveNext), source: live.provider, estimatedWindow: !verifiedWindow,
        variability: 4 };
    }
    if (!verifiedWindow && special) continue;
    const clock = Math.max(first, ready) - travelToStop - offset * DAY;
    const weekDay = (request.dow + offset + 7) % 7;
    const kind = weekDay === 0 || weekDay === 6 ? 'weekend' : 'weekday';
    const local = route.headways.find(([days, a, b]) => days === kind && clock >= a && clock < b)
      ?? route.headways.find(([days, a, b]) => days === 'all' && clock >= a && clock < b);
    const observed = route.observedHeadway;
    const reference = observed?.dow === weekDay && clock >= observed.start && clock < observed.end;
    const headway = local?.[3] ?? (reference ? observed.minutes : undefined);
    // With missing service hours only offer a daytime reference. No first or last bus is claimed.
    const wait = headway == null ? UNKNOWN_WAIT : headway / 2;
    const time = ready <= first && verifiedWindow ? first : Math.min(last, Math.max(first, ready) + wait);
    if (time <= latest) return { time, source: local ? 'frequency' : reference ? 'observed' : 'reference',
      estimatedWindow: !verifiedWindow, variability: headway ?? 24 };
  }
  return null;
}

export class BusNetwork {
  constructor(raw, walking, stations) {
    if (raw.version !== 1) throw new Error('公交网络文件版本无效。');
    this.walking = walking;
    this.stops = raw.stops.map(([id, name, lon, lat], index) => ({ id, name, lon, lat, index }));
    this.nearby = spatialIndex(this.stops);
    this.nearMetro = spatialIndex(stations);
    this.shapes = raw.shapes;
    this.passages = this.stops.map(() => []);
    this.accessCache = new Map();
    this.railLinks = new Map();
    this.routes = raw.routes.map((route, routeIndex) => {
      const durations = route.segments.map(([m]) => m / 324 + .35);
      const observation = busObservations[route.id];
      let calibration;
      if (observation) {
        const first = route.stops.findIndex((index) => this.stops[index].name === observation.from);
        const last = route.stops.findIndex((index, i) => i > first && this.stops[index].name === observation.to);
        if (first >= 0 && last > first) {
          const estimated = durations.slice(first, last).reduce((sum, min) => sum + min, 0);
          const scale = observation.duration / estimated;
          for (let i = first; i < last; i++) durations[i] *= scale;
          calibration = { first, last };
        }
      }
      const minutes = [0], meters = [0];
      for (const [i, [m]] of route.segments.entries()) {
        minutes.push(minutes.at(-1) + durations[i]);
        meters.push(meters.at(-1) + m);
      }
      route.stops.forEach((stop, i) => this.passages[stop].push([routeIndex, i]));
      return { ...route, index: routeIndex, minutes, meters, calibration,
        observedHeadway: calibration ? observation.headway : undefined };
    });
  }

  nearbyAccess(place, reverse, request) {
    const key = JSON.stringify([place.lon, place.lat, reverse, request.walkSpeed, request.stairsPenalty,
      Boolean(request.accessibility || request.avoidStreetSteps)]);
    if (!this.accessCache.has(key)) {
      let targets = this.nearby(place, RADIUS).slice(0, 52).map(({ target }) => target);
      const options = { reverse, limit: PATH_LIMIT, speed: request.walkSpeed,
        stairsPenalty: request.stairsPenalty, avoidSteps: request.accessibility || request.avoidStreetSteps };
      let paths = this.walking.path(place, targets, options);
      if (!paths.size && this.walking.retryAccess && !this.walking.snap(place)) paths = this.walking.retryAccess(place, targets, options);
      if (!paths.size) {
        // Reuse stop snaps across suburban searches without evicting local pin snaps.
        this.mappedStops ??= this.stops.flatMap(stop => {
          const snap = this.walking.snap(stop);
          if (snap?.projection) return [stop];
          return snap ? [{ ...stop, networkNode: snap.node, stopSnapM: snap.meters }] : [];
        });
        targets = this.mappedStops;
        options.limit = Infinity;
        options.extraAfterFirst = PATH_LIMIT;
        paths = this.walking.path(place, targets, options);
      }
      if (!paths.size && this.walking.retryAccess) paths = this.walking.retryAccess(place, targets, options);
      const sorted = [...paths].map(([index, path]) => ({ stop: this.stops[targets[index].index], path }))
        .sort((a, b) => a.path.sec - b.path.sec).slice(0, 26);
      if (this.accessCache.size >= 42) this.accessCache.delete(this.accessCache.keys().next().value);
      this.accessCache.set(key, sorted);
    }
    return this.accessCache.get(key);
  }

  drafts(paths, reverse, request) {
    const reached = new Map();
    const maxTravel = (request.deadline ?? Infinity) - request.departMin;
    for (const { stop, path } of paths) {
      for (const [id, position] of this.passages[stop.index]) {
        const route = this.routes[id];
        const step = reverse ? -1 : 1;
        for (let k = position + step; k >= 0 && k < route.stops.length; k += step) {
          const i = reverse ? k : position, j = reverse ? position : k;
          const ride = route.minutes[j] - route.minutes[i];
          if (ride + path.sec / 60 > maxTravel) break;
          if (route.meters[j] - route.meters[i] < 280) continue;
          const key = route.stops[k];
          const hasFrequency = route.headways.length || route.observedHeadway?.dow === request.dow;
          const rank = path.sec / 60 + ride + (hasFrequency ? 4 : 9)
            + (route.start == null || route.end == null ? 6 : 0) + (route.fare?.[1] ?? 3) * .8;
          const options = reached.get(key) ?? [];
          if (options.length >= 3 && options.at(-1).rank <= rank) continue;
          options.push({ route, i, j, path, stop, rank });
          options.sort((a, b) => a.rank - b.rank);
          if (options.length > 3) options.pop();
          reached.set(key, options);
        }
      }
    }
    return reached;
  }

  leg({ route, i, j }) {
    const from = this.stops[route.stops[i]], to = this.stops[route.stops[j]];
    const geom = [];
    let approximateGeometry = false;
    for (let k = i; k < j; k++) {
      const shape = this.shapes[route.segments[k][1]];
      if (!shape) approximateGeometry = true;
      geom.push(...(shape ?? [point(this.stops[route.stops[k]]), point(this.stops[route.stops[k + 1]])]));
    }
    return { type: 'bus', from: from.name, to: to.name, direction: route.direction || to.name,
      line: `bus:${route.index}`, lineName: route.label, color: BLUE, geom, approximateGeometry,
      bus: [route.index, i], lookup: { key: `${route.index}:${i}`, routeId: route.id, routeName: route.name,
        direction: route.direction, stopId: from.id, stopName: from.name, lon: from.lon, lat: from.lat },
      fareRange: route.fare, stops: j - i, m: route.meters[j] - route.meters[i],
      calibratedTiming: Boolean(route.calibration && i >= route.calibration.first && j <= route.calibration.last),
      sec: (route.minutes[j] - route.minutes[i]) * 60 };
  }

  reachFrom(place, reverse) {
    const request = { departMin: 0, walkSpeed: 1.25, stairsPenalty: .28 };
    const reached = this.drafts(this.nearbyAccess(place, reverse, request), reverse, request);
    const cache = new WeakMap();
    return (target) => {
      if (!cache.has(target)) cache.set(target, Math.min(...this.nearby(target, 1350).slice(0, 10)
        .map(({ target: stop, meters }) => (reached.get(stop.index)?.[0]?.rank ?? Infinity) + meters / 62)));
      return cache.get(target);
    };
  }

  proposals(req, compact = false) {
    const access = this.nearbyAccess(req.from, false, req);
    const egress = this.nearbyAccess(req.to, true, req);
    const forward = this.drafts(access, false, req);
    const reverse = this.drafts(egress, true, req);
    const direct = [], transfers = [];
    for (const { stop, path } of egress) for (const draft of forward.get(stop.index) ?? []) {
      direct.push({ draft, stop, path, rank: draft.rank + path.sec / 60 });
    }
    for (const [index, arriving] of forward) {
      if (!reverse.has(index)) continue;
      const transfer = this.stops[index];
      for (const a of arriving) for (const b of reverse.get(index)) {
        if (a.route.name === b.route.name || a.stop.index === b.stop.index) continue;
        transfers.push({ a, b, transfer, rank: a.rank + b.rank + 5 });
      }
    }
    const byRank = (a, b) => a.rank - b.rank;
    const seen = new Set();
    const unique = (rows, id, count) => {
      seen.clear();
      return rows.sort(byRank).filter((row) => {
        const key = id(row);
        if (seen.has(key)) return false;
        seen.add(key);
        return true;
      }).slice(0, count);
    };
    const buses = unique(direct, (row) => row.draft.route.index, compact ? 5 : 10).map(({ draft, stop, path }) => [
      streetLeg(draft.path, req.from, draft.stop, 'access'), this.leg(draft), streetLeg(path, stop, req.to, 'egress'),
    ]);
    for (const { a, b, transfer } of unique(transfers, ({ a, b }) => `${a.route.index}:${b.route.index}`, compact ? 2 : 5)) {
      const change = { type: 'transfer', street: true, mode: '公交', from: transfer.name, to: transfer.name,
        station: transfer.name, m: 0, sec: 75, geom: [point(transfer)] };
      buses.push([streetLeg(a.path, req.from, a.stop, 'access'), this.leg(a), change, this.leg(b),
        streetLeg(b.path, b.stop, req.to, 'egress')]);
    }
    const mixed = (list, end, start) => {
      const choices = [];
      for (const [index, drafts] of list) {
        const stop = this.stops[index];
        if (gap(stop, start) < 1150 || gap(stop, end) < 900) continue;
        if (!this.railLinks.has(index)) this.railLinks.set(index, this.nearMetro(stop, 650)[0]);
        const link = this.railLinks.get(index);
        if (!link) continue;
        const estimate = 4 + gap(stop, end) / 450 + link.meters / 65;
        for (const draft of drafts.slice(0, 2)) choices.push({ stop, draft, hub: link.target.name, rank: draft.rank + estimate });
      }
      return unique(choices, ({ hub }) => hub, compact ? 2 : 4);
    };
    return { buses, busFirst: mixed(forward, req.to, req.from), busLast: mixed(reverse, req.from, req.to) };
  }

  boarding(leg, ready, request, arrivals) {
    const [route, i] = leg.bus;
    return busDeparture(this.routes[route], i, ready, request, arrivals?.get(leg.lookup.key));
  }
}
