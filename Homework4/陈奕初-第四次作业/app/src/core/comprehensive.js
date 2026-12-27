import { railFareOf } from './router.js';
import { selectRoutes, travelMinutes, quickestRoute } from './route-efficiency.js';
import { walkingCost } from './prefs.js';
import { visitWindow } from './visits.js';
import { streetLeg } from './bus.js';
import { bikeFare } from './cycling.js';

const END = 1800;
const SOURCE = new Set(['suishenxing', 'amap']);
const boarding = (leg) => leg.type === 'ride' || leg.type === 'bus';
const signature = (plan) => JSON.stringify(plan.legs.map((l) => [l.type, l.line, l.from, l.to, l.pickupKey, l.dropoffKey]));
const epoch = (req, clock) => Date.parse(req.date + 'T00:00:00+08:00') + clock * 60000;
const cents = (value) => Math.round(value * 100) / 100;

function rank(plan, w) {
  return travelMinutes(plan) * w.time + plan.transfers * w.transfer + walkingCost(plan.walkM, plan.transferM, w)
    + plan.waitSec / 60 * w.wait + plan.bufferMin * w.risk
    + plan.fare * (w.fare ?? .85) + (plan.fareUnknown ? 6 : 0) + (plan.referenceBuses ?? 0) * 10
    + (plan.accessibility?.uses.reduce((sum, item) => sum + item.penalty, 0) ?? 0)
    + (plan.busAccessUnknown ? 12 : 0);
}

export function scheduleLegs(router, bus, templates, req, info = {}) {
  const legs = [];
  let clock = req.departMin;
  let walkM = 0, transferM = 0, waitSec = 0, rideM = 0, bikeM = 0;
  let transfers = 0, boarded = false, visitMin = 0, venueWaitMin = 0, destinationArrivalClock;
  let variety = 0, referenceBuses = 0, fareUnknown = false, fareMin = 0, fareMax = 0;
  let facilityDate, busAccessUnknown = false;
  const facilities = [];
  const limit = req.deadline ?? END;
  const finish = req.finishDeadline ?? Math.max(END, limit);
  let stopIndex = 0;
  for (const template of templates) {
    if (req.accessibility && template.stepM > 0) return null;
    const leg = { ...template, departClock: clock };
    let duration = leg.sec / 60;
    if (leg.railFacilities) {
      facilityDate ??= leg.railFacilities.asOf;
      facilities.push(...leg.railFacilities.uses);
    }
    if (boarding(leg)) {
      const d = leg.type === 'bus' ? bus.boarding(leg, clock, req, info.arrivals) : router.boarding(leg, clock, req);
      if (!d || d.time > limit || d.time - clock > (req.maxWait ?? 45) + 1e-6) return null;
      if (d.travel != null) {
        duration = d.travel;
        leg.sec = duration * 60;
      }
      leg.readyClock = clock;
      leg.departClock = d.time;
      leg.waitSec = Math.max(0, (d.time - clock) * 60);
      waitSec += leg.waitSec;
      if (boarded) transfers++;
      boarded = true;
      clock = d.time + duration;
      variety += (d.variability ?? 0) ** 2 / 12 + (duration * (leg.type === 'bus' ? .24 : .045)) ** 2;
      if (leg.type === 'bus') {
        leg.busAccessUnknown = Boolean(req.accessibility);
        busAccessUnknown ||= leg.busAccessUnknown;
        leg.waitSource = d.source;
        leg.busWindowUnknown = d.estimatedWindow;
        if (d.source === 'reference' || d.source === 'observed' || d.estimatedWindow) referenceBuses++;
        if (leg.fareRange) {
          fareMin += leg.fareRange[0];
          fareMax += leg.fareRange[1];
        } else fareUnknown = true;
      } else {
        leg.estimatedWindow = d.estimated;
        rideM += leg.m;
      }
    } else if (leg.type === 'bike') {
      if (req.accessibility) return null;
      const pickup = info.bikes?.get('pickup:' + leg.pickupKey);
      const dropoff = info.bikes?.get('return:' + leg.dropoffKey);
      if (pickup?.available === false || dropoff?.available === false) return null;
      leg.bikeInfoSources = [...new Set([pickup?.provider, dropoff?.provider].filter(Boolean))];
      leg.pickupConfirmed = pickup?.available === true;
      leg.returnConfirmed = dropoff?.available === true;
      leg.fareRange = bikeFare(leg.ridingSec, req.date, clock, req.dow);
      fareMin += leg.fareRange[0];
      fareMax += leg.fareRange[1];
      bikeM += leg.m;
      clock += duration;
      variety += (duration * .19) ** 2;
    } else if (leg.type === 'stop') {
      const place = leg.place || (leg.destination ? req.to : req.via?.[stopIndex++]);
      const stay = (leg.staySec ?? 0) / 60;
      const window = visitWindow(place, clock, stay, req.dow, Math.min(finish, leg.destination ? Infinity : limit));
      if (!window) return null;
      leg.visitStartClock = window.start;
      leg.waitBeforeSec = (window.start - clock) * 60;
      leg.hoursChecked = window.verified;
      leg.sec = (window.end - clock) * 60;
      if (leg.destination) destinationArrivalClock = clock;
      venueWaitMin += window.start - clock;
      visitMin += stay;
      boarded = false;
      clock = window.end;
    } else {
      if (leg.type === 'transfer') {
        transferM += leg.m;
      }
      walkM += leg.m;
      clock += duration;
      variety += (duration * .19) ** 2;
    }
    if (clock > (leg.destination ? finish : limit) + 1e-6) return null;
    leg.arriveClock = clock;
    legs.push(leg);
  }
  if (clock > finish + 1e-6) return null;
  const metroFare = railFareOf(legs);
  const totalMin = clock - req.departMin;
  const plan = { legs, geom: legs.flatMap((l) => l.geom), usedLines: legs.filter(boarding).map((l) => l.line),
    departClock: req.departMin, arriveClock: clock, destinationArrivalClock: destinationArrivalClock ?? clock,
    totalMin, walkM, bikeM, transferM, transfers, waitSec, rideM, visitMin, venueWaitMin,
    fare: cents(metroFare + fareMax), fareMin: cents(metroFare + fareMin), fareUnknown, referenceBuses, busAccessUnknown,
    ...(facilities.length && { accessibility: { asOf: facilityDate, uses: facilities } }),
    bufferMin: 1.28 * Math.sqrt(variety), sigmaMin: Math.sqrt(variety), multimodal: Boolean(bikeM || legs.some((leg) => leg.type === 'bus')) };
  plan.userCost = rank(plan, req.weights);
  return plan;
}

function stopTemplate(place, minutes, destination) {
  return { type: 'stop', place, from: place.name, to: place.name, m: 0, sec: minutes * 60,
    staySec: minutes * 60, destination, venue: Boolean(place.visitMin), geom: [[place.lon, place.lat]] };
}

function surfaceTransfer(legs, end) {
  const index = end ? legs.length - 1 : 0;
  const leg = legs[index];
  if (!leg || leg.type !== 'walk') return legs;
  const result = legs.slice();
  result[index] = { ...leg, type: 'transfer', kind: 'transfer', street: true, mode: '地铁与公交',
    station: end ? leg.from : leg.to };
  return result;
}

function railTemplates(plan) {
  if (!plan.accessibility?.uses.length || !plan.legs.length) return plan.legs;
  return [{ ...plan.legs[0], railFacilities: plan.accessibility }, ...plan.legs.slice(1)];
}

// Work on a single journey segment. Each eligible street leg can be walked
// or cycled independently, including the two ends of a bus/metro connection.
function streetVariants(segment, bike, request) {
  const options = [segment];
  if (!bike) return options;
  for (let i = segment.length - 1; i >= 0; i--) {
    const rides = bike.replace(segment[i], request);
    if (!rides) continue;
    const count = options.length;
    for (let j = 0; j < count; j++) {
      const legs = options[j];
      options.push([...legs.slice(0, i), ...rides, ...legs.slice(i + 1)]);
    }
  }
  return options;
}

function rankOptions(plans, req) {
  const seen = new Set();
  return plans.filter((plan) => plan && (!req.accessibility || !plan.legs.some((leg) => leg.type === 'bike' || leg.stepM > 0)))
    .sort((a, b) => rank(a, req.weights) - rank(b, req.weights)).filter((plan) => {
    const key = signature(plan);
    if (seen.has(key)) return false;
    seen.add(key);
    return true;
  });
}

// Keep independent alternatives through each pruning stage. A whole group
// of cheap cycling variants can depend on exactly the same pickup point.
function shortlist(plans, req, count) {
  const ranked = rankOptions(plans, req);
  if (ranked.length <= count || !ranked.some(p => p.bikeM)) return ranked.slice(0, count);
  const transit = ranked.filter(p => !p.bikeM && p.legs.some(boarding));
  const keep = new Set([transit[0], quickestRoute(transit), ranked.find(p => !p.bikeM)]);
  return ranked.filter((p, i) => i < count || keep.has(p));
}

function realtimeTargets(plans, now) {
  const bus = new Map(), bike = new Map();
  const within = (at) => at >= now - 120000 && at <= now + 30 * 60000;
  for (const { plan, req } of plans) for (const leg of plan.legs) {
    const at = epoch(req, leg.readyClock ?? leg.departClock);
    if (!within(at)) continue;
    if (leg.type === 'bus') bus.set(leg.lookup.key, { ...leg.lookup, at: new Date(at).toISOString() });
    if (leg.type === 'bike') {
      for (const [action, key, coord] of [['pickup', leg.pickupKey, leg.geom[0]], ['return', leg.dropoffKey, leg.geom.at(-1)]]) {
        const time = action === 'pickup' ? at : epoch(req, leg.arriveClock);
        if (within(time)) bike.set(`${action}:${key}`, { key: `${action}:${key}`, action,
          lon: coord[0], lat: coord[1], at: new Date(time).toISOString() });
      }
    }
  }
  return { bus: [...bus.values()].slice(0, 16), bike: [...bike.values()].slice(0, 16) };
}

export function normalizeRealtime(payload, targets, now) {
  const arrivals = new Map(), bikes = new Map();
  const busKeys = new Set(targets.bus.map(({ key }) => key));
  const bikeKeys = new Set(targets.bike.map(({ key }) => key));
  for (const item of Array.isArray(payload?.arrivals) ? payload.arrivals : []) {
    if (!busKeys.has(item?.key) || arrivals.has(item.key) || !SOURCE.has(item.provider) || !Array.isArray(item.departures)) continue;
    const departures = item.departures.map((value) => typeof value === 'string' ? Date.parse(value) : NaN)
      .filter((time) => time >= now - 120000 && time <= now + 45 * 60000).sort((a, b) => a - b);
    if (departures.length) arrivals.set(item.key, { provider: item.provider, departures, coverUntil: departures.at(-1) });
  }
  for (const item of Array.isArray(payload?.bikes) ? payload.bikes : []) {
    if (bikeKeys.has(item?.key) && !bikes.has(item.key) && SOURCE.has(item.provider) && typeof item.available === 'boolean') {
      bikes.set(item.key, { provider: item.provider, available: item.available });
    }
  }
  return { arrivals, bikes };
}

export async function fetchTransitInfo(targets) {
  const reply = await fetch('/api/transit-info', { method: 'POST', signal: AbortSignal.timeout(4100),
    headers: { 'content-type': 'application/json', 'x-planner-request': '1' }, body: JSON.stringify(targets) });
  if (!reply.ok) return null;
  return reply.json();
}

export class ComprehensiveRouter {
  constructor(rail, bus, bike, getInfo = fetchTransitInfo) {
    this.rail = rail;
    this.bus = bus;
    this.bike = bike;
    this.getInfo = getInfo;
  }

  segment(req, seeds, compact, info) {
    const { rail, bus } = this;
    const templates = [];
    if (seeds) templates.push(...seeds.map(railTemplates));
    else templates.push(...rail.plan(req).all.slice(0, compact ? 3 : 7).map(railTemplates));
    if (!bus) return templates;
    const { buses, busFirst, busLast } = bus.proposals(req, compact);
    templates.push(...buses);
    const withRail = (from, to, start) => rail.plan({ ...req, from, to, departMin: start,
      via: [], destinationStayMin: 0, requireMetro: true, avoidStreetSteps: req.accessibility }).all.slice(0, compact ? 1 : 2);
    for (const { stop, draft } of busFirst) {
      const prefix = [streetLeg(draft.path, req.from, draft.stop, 'access'), bus.leg(draft)];
      const head = scheduleLegs(rail, bus, prefix, req, info)
        ?? (this.bike && !req.accessibility && scheduleLegs(rail, bus, streetVariants(prefix, this.bike, req).at(-1), req, info));
      if (!head) continue;
      for (const plan of withRail(stop, req.to, head.arriveClock)) templates.push([...prefix, ...surfaceTransfer(railTemplates(plan), false)]);
    }
    for (const { stop, draft } of busLast) {
      for (const plan of withRail(req.from, stop, req.departMin)) templates.push([...surfaceTransfer(railTemplates(plan), true),
        bus.leg(draft), streetLeg(draft.path, draft.stop, req.to, 'egress')]);
    }
    return templates;
  }

  search(req, metro, compact = false, info) {
    const { rail, bus } = this;
    const bike = req.accessibility ? null : this.bike;
    const schedule = (legs, request = req) => scheduleLegs(rail, bus, legs, request, info);
    const now = Date.now();
    const departureAt = epoch(req, req.departMin);
    const nearNow = departureAt >= now - 120000 && departureAt <= now + 30 * 60000;
    const preview = [];
    const places = [req.from, ...req.via, req.to];
    let chains = [{ legs: [], arriveClock: req.departMin }];
    for (let i = 1; i < places.length; i++) {
      const next = [];
      const place = places[i];
      const destination = i === places.length - 1;
      const stay = destination ? req.destinationStayMin : place.stayMin;
      for (const chain of chains) {
        const sub = { ...req, from: places[i - 1], to: place, departMin: chain.arriveClock,
          via: [], destinationStayMin: 0, finishDeadline: undefined };
        if (nearNow && bus) sub.maxWait = Math.max(sub.maxWait ?? 45, 45);
        // Walking to a stop can miss the deadline even when cycling gets
        // there in time. Only loosen template generation, never the final
        // schedule (including boarding times, visits and opening hours).
        const relaxed = bike && sub.deadline != null && sub.deadline < END;
        if (relaxed) sub.deadline = undefined;
        const seeds = places.length === 2 && !stay && !relaxed ? metro.all.slice(0, compact ? 3 : 7) : undefined;
        const segments = this.segment(sub, seeds, compact, info);
        const consider = segment => {
          const templates = [...chain.legs, ...segment];
          if (stay || !destination) templates.push(stopTemplate(place, stay || 0, destination));
          const plan = schedule(templates);
          if (plan) next.push(plan);
          if (!plan && !info && nearNow && destination && bus && templates.some((leg) => leg.type === 'bus')) {
            const timed = schedule(templates, { ...req, deadline: req.deadline == null ? undefined : req.deadline + 18,
              maxWait: Math.max(req.maxWait ?? 45, 45) });
            if (timed) preview.push(timed);
          }
        };
        for (const segment of segments) {
          for (const option of streetVariants(segment, bike, req)) consider(option);
        }
        if (bike && !req.requireMetro && !sub.from.boardStation && !sub.to.alightStation
          && !segments.some(legs => legs.length === 1 && legs[0].kind === 'direct')) {
          // A long direct walk may lose to rail while a direct ride can win.
          const fastest = Math.min(...next.map(p => p.arriveClock));
          const minutes = Math.min(req.deadline ?? END, fastest + 30) - chain.arriveClock;
          const rides = bike.direct(sub.from, sub.to, minutes, req);
          if (rides) consider(rides);
        }
      }
      chains = shortlist(next, req, destination ? 17 : compact ? 2 : 3);
      if (!chains.length) break;
    }

    const templates = shortlist([...chains, ...metro.all], req, 20);
    if (compact) {
      const railPlans = metro.all.filter((plan) => plan.legs.some((leg) => leg.type === 'ride'));
      const first = quickestRoute(railPlans);
      if (first && !templates.includes(first)) templates.push(first);
    }
    return { req, metro, compact, templates, liveCandidates: shortlist(preview, req, 8), diagnostics: metro.diagnostics };
  }

  resolve(search, info) {
    const { req, templates, liveCandidates, diagnostics } = search;
    const plans = info ? [...templates, ...liveCandidates].map((plan) => plan.multimodal
      ? scheduleLegs(this.rail, this.bus, plan.legs, req, info) : plan) : templates;
    let all = rankOptions(plans, req);
    // If live data invalidated every mixed option, search once with that
    // information applied before pruning, including at intermediate stops.
    if (info && templates.some(p => p.multimodal) && !all.some(p => p.multimodal)) {
      all = this.search(req, search.metro, search.compact, info).templates;
    }
    return { all, diagnostics };
  }

  async lookup(plans) {
    const now = Date.now();
    const targets = realtimeTargets(plans, now);
    if (targets.bus.length || targets.bike.length) {
      try {
        const info = normalizeRealtime(await this.getInfo(targets), targets, now);
        if (info.arrivals.size || info.bikes.size) return info;
      } catch { /* Offline fallback is already scheduled. */ }
    }
  }

  async plan(req, metro) {
    const search = this.search(req, metro);
    const ranked = shortlist([...search.liveCandidates, ...search.templates].filter(p => p.multimodal), req, 15);
    const info = await this.lookup(ranked.map((plan) => ({ plan, req })));
    return { plans: selectRoutes(this.resolve(search, info).all, req) };
  }

  async activity(run, selectedPlans) {
    const searches = new Map();
    const requests = new WeakMap();
    let info;
    const router = {
      graph: this.rail.graph,
      connectors: this.rail.connectors.bind(this.rail),
      busReach: this.bus && this.bus.reachFrom.bind(this.bus),
      combined: true,
      plan: (req) => {
        const key = JSON.stringify(req);
        if (!searches.has(key)) searches.set(key, this.search(req, this.rail.plan(req), true));
        const result = this.resolve(searches.get(key), info);
        for (const plan of result.all) requests.set(plan, req);
        return result;
      },
    };
    const result = run(router);
    if (!selectedPlans) return result;
    const rows = selectedPlans(result).filter((plan) => plan?.multimodal && requests.has(plan))
      .map((plan) => ({ plan, req: requests.get(plan) }));
    info = await this.lookup(rows);
    return info ? run(router) : result;
  }
}
