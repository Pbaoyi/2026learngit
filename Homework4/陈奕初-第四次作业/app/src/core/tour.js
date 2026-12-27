import { haversine, pointSegDistDeg } from './geo.js';
import { practicalRoutes, railBacktrackMeters, travelMinutes } from './route-efficiency.js';

const separation = (a, b) => haversine(a.lon, a.lat, b.lon, b.lat);
const scenicThemes = {
  heritage: /会址|旧址|历史|故居|遗址|古镇|纪念|教堂|寺|道观/,
  museum: /博物馆|纪念馆|美术馆|展览馆|科技馆/,
  park: /园林|公园|植物园|绿地|滨江|花园/,
  view: /观景|观光|外滩|滨江|江畔|天台|景观/,
};

function corridorDistance(poi, geometry) {
  let min = Infinity;
  for (let i = 1; i < geometry.length; i++) {
    min = Math.min(min, pointSegDistDeg(poi.lon, poi.lat, ...geometry[i - 1], ...geometry[i]));
  }
  return min;
}

function candidatesFor(places, routeParts, pois, budget, guide) {
  const wide = guide.wide || budget >= 55;
  const radius = wide ? Math.min(4800, 1050 + budget * 24) : 850;
  const focus = new Set(guide.suggestedStops || []);
  const interests = guide.interests || [];
  const odDistance = places.slice(1).map((to, i) => separation(places[i], to));
  const ranked = [];
  for (const poi of pois) {
    if (poi.c !== 'sight' && poi.c !== 'mall') continue;
    const fromPlaces = places.map((place) => separation(poi, place));
    if (fromPlaces.some((distance) => distance < 230)) continue;
    const quality = (poi.s ?? 80) / 9
      + (poi.c === 'sight' ? 2 : 0)
      + (poi.openingHours ? 2.5 : 0)
      + (scenicThemes.heritage.test(poi.n) || scenicThemes.museum.test(poi.n) ? 1.7 : 0)
      + (focus.has(poi.n) ? 12 : 0)
      + (interests.some((theme) => theme === 'shopping' ? poi.c === 'mall' : scenicThemes[theme]?.test(poi.n)) ? 5 : 0);
    let best;
    for (let index = 0; index < odDistance.length; index++) {
      const offset = fromPlaces[index] + fromPlaces[index + 1] - odDistance[index];
      if (offset > radius * 2.3) continue;
      const corridor = corridorDistance(poi, routeParts[index]);
      if (corridor >= radius) continue;
      const rank = corridor / (wide ? 750 : 240) + offset / 2300 - quality;
      if (!best || rank < best.rank) best = { poi, index, rank, corridor };
    }
    if (best) ranked.push(best);
  }
  return ranked.sort((a, b) => a.rank - b.rank);
}

// Service-neutral reachability only orders hypotheses. RAPTOR verifies the timed trip.
export function metroMinutes(router, place, reverse, profile) {
  const { graph } = router;
  const adjacency = new Map();
  for (const edge of graph.raw.edges) {
    const from = reverse ? edge.t : edge.f;
    const to = reverse ? edge.f : edge.t;
    if (!adjacency.has(from)) adjacency.set(from, []);
    adjacency.get(from).push({ to, min: edge.s / 60 + (edge.k === 'ride' ? 0 : 3) });
  }
  const best = new Map();
  for (const [id, walk] of router.connectors(place, reverse, profile)) best.set(id, ((walk.sec || 0) + (walk.indoor?.sec ?? 0)) / 60 + 2);
  const visited = new Set();
  for (;;) {
    let next;
    let time = Infinity;
    for (const [id, min] of best) {
      if (min < time && !visited.has(id)) { time = min; next = id; }
    }
    if (next == null) break;
    visited.add(next);
    for (const edge of adjacency.get(next) || []) {
      const min = time + edge.min;
      if (min < (best.get(edge.to) ?? Infinity)) best.set(edge.to, min);
    }
  }
  return best;
}

function stationOptions(router, poi, reverse, reach, profile, sameStation) {
  const result = new Map();
  for (const [id, walk] of router.connectors(poi, reverse, profile)) {
    const station = router.graph.nodes.get(id).st;
    if (!reach.has(id) || station === sameStation || walk.m > 1350) continue;
    const cost = reach.get(id) + ((walk.sec || 0) + (walk.indoor?.sec ?? 0)) / 60;
    if (cost < (result.get(station)?.cost ?? Infinity)) result.set(station, { station, cost, meters: walk.m });
  }
  return [...result.values()];
}

function stationPairs(router, poi, places, reach, profile) {
  const exits = stationOptions(router, poi, true, reach.from, profile, places[0].station);
  const entries = stationOptions(router, poi, false, reach.to, profile, places[1].station);
  const pairs = [];
  for (const exit of exits) for (const entry of entries) {
    if (exit.station === entry.station || exit.meters + entry.meters > 2100) continue;
    const rank = exit.cost + entry.cost + (exit.meters + entry.meters) / 380;
    pairs.push({ alightStation: exit.station, boardStation: entry.station, rank });
  }
  return pairs.sort((a, b) => a.rank - b.rank).slice(0, 3);
}

function evaluate(router, request, base, budget, candidate, pair, overrideStay, travelCap) {
  const { poi, index, rank } = candidate;
  const stop = { ...poi, name: poi.n, stayMin: overrideStay || poi.visitMin || 35,
    ...(pair && { alightStation: pair.alightStation, boardStation: pair.boardStation }) };
  const via = request.via.slice();
  via.splice(index, 0, stop);
  const finishDeadline = Math.min(base.arriveClock + budget, request.finishDeadline ?? Infinity);
  const deadline = Math.min(finishDeadline, request.deadline ?? Infinity);
  const { all } = router.plan({ ...request, via, deadline, finishDeadline, maxCandidates: 1 });
  const plan = practicalRoutes(all, request).find((option) => travelMinutes(option) <= travelMinutes(base) + travelCap);
  if (!plan) return;
  const visits = plan.legs.filter((leg) => leg.type === 'stop' && !leg.destination);
  const visit = visits[index];
  if (!visit) return;
  const position = plan.legs.indexOf(visit);
  const before = index ? plan.legs.indexOf(visits[index - 1]) + 1 : 0;
  const after = index + 1 < visits.length ? plan.legs.indexOf(visits[index + 1]) : plan.legs.length;
  const inbound = plan.legs.slice(before, position).findLast((leg) => leg.type === 'ride');
  const outbound = plan.legs.slice(position + 1, after).find((leg) => leg.type === 'ride');
  const incomingWalk = plan.legs[position - 1];
  const outgoingWalk = plan.legs[position + 1];
  const bridge = inbound && outbound && incomingWalk?.kind === 'egress' && outgoingWalk?.kind === 'access'
    && inbound.to !== outbound.from ? {
      alightStation: inbound.to, boardStation: outbound.from,
      alightLine: inbound.lineName, boardLine: outbound.lineName,
      walkM: incomingWalk.m + outgoingWalk.m,
    } : null;
  if (pair && (!bridge || bridge.alightStation !== pair.alightStation || bridge.boardStation !== pair.boardStation)) return;
  const addedMin = plan.totalMin - base.totalMin;
  const walkChange = plan.walkM - base.walkM;
  const backtrack = Math.max(0, railBacktrackMeters(plan) - railBacktrackMeters(base));
  if (backtrack > (request.avoidDetours ? 800 : 2600)) return;
  return { stop, visit, via, plan, addedMin, walkChange, bridge, finishDeadline,
    rank: rank * 2 + Math.max(0, addedMin - stop.stayMin) * 0.4 + Math.max(0, walkChange) / 450
      + Math.max(0, plan.transfers - base.transfers) * 2 + backtrack / 350 };
}

function withinArea(list, poi, meters) {
  return list.some((other) => other.stop.n === poi.n || separation(other.stop, poi) < meters);
}

export function discoverStops(router, request, base, pois, budget, stay, guide = {}) {
  if (!base?.geom.length || (stay && budget < stay) || budget <= 0) return [];
  const places = [request.from, ...request.via, request.to];
  const routeParts = [[]];
  for (const leg of base.legs) {
    if (leg.type === 'stop' && !leg.destination) routeParts.push([]);
    else routeParts.at(-1).push(...leg.geom);
  }
  const candidates = candidatesFor(places, routeParts, pois, budget, guide)
    .filter(({ poi }) => (stay || poi.visitMin || 35) <= budget);
  const result = [];
  const wide = router.walking && (guide.wide || budget >= 55);
  const travelCap = request.avoidDetours ? 8 : wide ? 30 : 16;
  if (wide) {
    const profile = { speed: request.walkSpeed ?? 1.25, stairsPenalty: request.stairsPenalty ?? 0.28 };
    const reach = new Map();
    let evaluated = 0;
    for (const candidate of candidates) {
      if (evaluated >= (request.maxCandidates > 4 ? 18 : 14)) break;
      if (withinArea(result, candidate.poi, 200)) continue;
      const adjacent = places.slice(candidate.index, candidate.index + 2);
      if (!reach.has(candidate.index)) reach.set(candidate.index, {
        from: metroMinutes(router, adjacent[0], false, profile),
        to: metroMinutes(router, adjacent[1], true, profile),
      });
      evaluated++;
      const pairs = stationPairs(router, candidate.poi, adjacent, reach.get(candidate.index), profile);
      const tested = pairs.map((pair) => evaluate(router, request, base, budget, candidate, pair, stay, travelCap)).filter(Boolean);
      if (tested.length) result.push(tested.sort((a, b) => a.rank - b.rank)[0]);
    }
  }
  const extended = request.maxCandidates > 4;
  const cross = result.sort((a, b) => a.rank - b.rank).slice(0, extended ? 4 : 3);
  const nearby = [];
  let attempts = 0;
  for (const candidate of candidates.filter((candidate) => candidate.corridor < 850)) {
    if (attempts >= 15 || nearby.length >= (extended ? 6 - cross.length : cross.length ? 2 : 3)) break;
    if (withinArea(cross, candidate.poi, 250) || withinArea(nearby, candidate.poi, 350)) continue;
    attempts++;
    const option = evaluate(router, request, base, budget, candidate, undefined, stay, travelCap);
    if (option) nearby.push(option);
  }
  return [...cross, ...nearby].sort((a, b) => a.rank - b.rank);
}
