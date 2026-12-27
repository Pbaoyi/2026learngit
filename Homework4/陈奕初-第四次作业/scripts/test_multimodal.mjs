import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { mkdtemp, writeFile, rm, rmdir } from 'node:fs/promises';
import { join } from 'node:path';
import { tmpdir } from 'node:os';
import { gunzipSync } from 'node:zlib';
import { BusNetwork, busDeparture } from '../app/src/core/bus.js';
import { goalPlans, goalPreferences, meetupPlans } from '../app/src/core/activities.js';
import { BikeConnections, bikeFare, parkingAllowed } from '../app/src/core/cycling.js';
import { ComprehensiveRouter, normalizeRealtime } from '../app/src/core/comprehensive.js';
import { MetroGraph } from '../app/src/core/graph.js';
import { accessFailure, checkRoute, estimatedAccess, routingRequest } from '../app/src/core/planner.js';
import { travelMinutes } from '../app/src/core/route-efficiency.js';
import { modeById } from '../app/src/core/prefs.js';
import { RaptorRouter } from '../app/src/core/raptor.js';
import { WalkingNetwork } from '../app/src/core/walking.js';
import { WaterIndex } from '../app/src/core/water.js';
import { transitInfo } from '../app/transit-info.js';
import { amapDirections } from '../app/amap-directions.js';
import { compareAmap, comparisonSegments } from '../app/src/core/amap.js';

const date = '2026-12-09';
const request = { date, dow: 3 };
const route = { label: '48路', start: 300, end: 1380, minutes: [0, 10], headways: [['all', 480, 700, 8]] };
assert.deepEqual(busDeparture(route, 1, 600, request), { time: 604, source: 'frequency', estimatedWindow: false, variability: 8 });
assert.equal(busDeparture({ ...route, headways: [] }, 0, 600, request).source, 'reference');
assert.equal(busDeparture(route, 0, 1400, { ...request, deadline: 1420 }), null);
assert.equal(busDeparture({ ...route, label: '330路', start: null, end: null }, 0, 580, { ...request, deadline: 660 }), null);
const next = Date.parse(date + 'T10:03:00+08:00');
const lateLive = Date.parse(date + 'T10:35:00+08:00');
const laterBus = { departures: [lateLive], provider: 'amap', coverUntil: lateLive };
assert.equal(busDeparture(route, 0, 600, { ...request, deadline: 630 }, laterBus), null);
assert.equal(busDeparture(route, 0, 600, { ...request, deadline: 635 }, laterBus).time, 635);
assert.equal(busDeparture(route, 0, 600, { ...request, deadline: 630 }).time, 604);
assert.equal(busDeparture(route, 0, 636, request, laterBus).source, 'frequency');
assert.equal(busDeparture(route, 0, 600, request, { departures: [next], provider: 'amap', coverUntil: next }).time, 603);
assert.deepEqual(bikeFare(900, date, 600, 3), [1.5, 1.5]);
assert.deepEqual(bikeFare(901, date, 600, 3), [2.5, 2.5]);
assert.deepEqual(bikeFare(901, '2026-12-12', 600, 6), [3.3, 3.3]);
assert.deepEqual(bikeFare(600, '2026-10-01', 600, 4), [1.8, 1.8]);
assert.deepEqual(bikeFare(600, '2026-12-11', 1510, 5), [1.8, 1.8]);

const temp = await mkdtemp(join(tmpdir(), 'transit-contract-'));
const file = join(temp, 'transit.config.json');
try {
  await writeFile(file, JSON.stringify({ providers: [
    { name: 'suishenxing', endpoint: 'https://arrival.example.invalid/mock' }, { name: 'amap', endpoint: 'https://map.example.invalid/mock' },
  ] }));
  const now = Date.now();
  const at = new Date(now + 120000).toISOString();
  const targets = { bus: [{ key: 'a', at }, { key: 'b', at }], bike: [{ key: 'pickup:c', at }] };
  const reply = await transitInfo(targets, file, async (url, { body }) => {
    const query = JSON.parse(body);
    if (url.hostname.startsWith('arrival')) return Response.json({ arrivals: [{ key: 'a', departures: [at] }] });
    assert.deepEqual(query.bus.map(({ key }) => key), ['b']);
    return Response.json({ arrivals: [{ key: 'b', departures: [at] }, { key: 'unrequested', departures: [at] }],
      bikes: [{ key: 'pickup:c', available: false }] });
  });
  const sources = normalizeRealtime(reply, targets, now);
  assert.equal(sources.arrivals.get('a').provider, 'suishenxing');
  assert.equal(sources.arrivals.get('b').provider, 'amap');
  assert.equal(sources.arrivals.has('unrequested'), false);
  assert.deepEqual(sources.bikes.get('pickup:c'), { provider: 'amap', available: false });
  await writeFile(file, JSON.stringify({ amapDirections: { apiKey: 'fixture' } }));
  const from = { lon: 121.48, lat: 31.23 }, to = { lon: 121.50, lat: 31.24 };
  const segments = comparisonSegments({ departClock: 560, destinationArrivalClock: 640,
    legs: [{ type: 'stop', departClock: 580, arriveClock: 625 }] }, [from, to, from]);
  assert.deepEqual(segments.map(({ minutes }) => minutes), [20, 15]);
  const comparison = await compareAmap(segments[0], async (path, { body }) => {
    assert.equal(path, '/api/amap-directions');
    return Response.json(await amapDirections(JSON.parse(body), file, async (url) => {
      assert.equal(url.origin + url.pathname, 'https://restapi.amap.com/v3/direction/transit/integrated');
      assert.equal(url.searchParams.get('city'), '021');
      assert.equal(url.searchParams.get('origin'), '121.484502,31.228040');
      return Response.json({ status: '1', route: { transits: [{ duration: '2100' },
        { duration: '1800', walking_distance: '420', cost: '3', segments: [{ bus: { buslines: [{ name: '2号线(浦东1号2号航站楼方向)' }] } }] }] } });
    }));
  });
  assert.deepEqual(comparison, { status: 'ok', plan: { minutes: 30, walkM: 420, fare: 3, lines: ['2号线'] } });
  assert.deepEqual(await compareAmap(segments[0], async () => Response.json({ status: 'unconfigured' })), { status: 'unconfigured' });
} finally {
  await rm(file, { force: true });
  await rmdir(temp);
}

const data = (name) => readFileSync(new URL(`../data/${name}`, import.meta.url));
const json = (name) => JSON.parse(data(name));
function loadNetwork(name) {
  const raw = gunzipSync(data(name));
  return new WalkingNetwork(raw.buffer.slice(raw.byteOffset, raw.byteOffset + raw.byteLength),
    name === 'walking.bin.gz' ? json('basemap.json').water : undefined);
}
const graph = new MetroGraph({ ...json('metro_graph.json'), accessibility: json('accessibility.json') });
const rail = new RaptorRouter(graph, loadNetwork('walking.bin.gz'));
const bus = new BusNetwork(JSON.parse(gunzipSync(data('bus-network.json.gz'))), rail.walking, graph.stationList);
const policy = json('bike-policy.json');
const bike = new BikeConnections(rail.walking, loadNetwork('cycling.bin.gz'), policy);
const combined = new ComprehensiveRouter(rail, bus, bike, async () => ({}));
const station = (name) => ({ ...graph.stations[name], station: name });
const query = (from, to, extra = {}) => routingRequest({ from, to, via: [], mode: 'commute', sliders: modeById('commute').sliders,
  when: date + 'T09:30', ...extra });
const compute = async (req) => combined.plan(req, rail.plan(req));

// Both transit engines used to return no candidates when the end pin was 123 m from the road.
const westPin = { name: '地图点 121.3677, 31.2660', lon: 121.3677, lat: 31.2660 };
const eastPin = { name: '地图点 121.6344, 31.2018', lon: 121.6344, lat: 31.2018 };
const pinRequest = (from, to) => query(from, to, { when: '2026-12-14T09:30' });
assert.equal(rail.walking.snap(eastPin), null);
for (const [from, to] of [[westPin, eastPin], [eastPin, westPin]]) {
  const req = pinRequest(from, to);
  const reverse = to === eastPin;
  const metro = rail.plan(req);
  assert.ok(!metro.diagnostics.disconnectedWalking && metro.plans.some(p => p.transfers === 1));
  assert.ok(bus.nearbyAccess(eastPin, reverse, req).some(item => item.path.snapFallback));
  const { plans } = await combined.plan(req, metro);
  assert.ok(plans.length > 1 && plans.some(p => p.bikeM));
  for (const plan of [...metro.plans, ...plans]) {
    const links = estimatedAccess(plan);
    assert.ok(links.length === 1 && links[0].name === eastPin.name && links[0].meters > 120);
    const leg = plan.legs.at(reverse ? -1 : 0);
    assert.equal(leg.type, 'walk');
    assert.ok(leg.snapFallback && leg.m >= links[0].meters - .5 && leg.sec >= leg.m / req.walkSpeed - .01);
    assert.deepEqual(leg.geom.at(reverse ? -1 : 0), [eastPin.lon, eastPin.lat]);
    assert.ok(Math.abs(plan.totalMin * 60 - plan.legs.reduce((s,l) => s + l.sec + (l.waitSec || 0), 0)) < .001);
  }
  const careReq = { ...req, accessibility: true };
  const care = rail.plan(careReq);
  assert.equal(care.plans.length, 0);
  assert.ok(accessFailure(care.diagnostics, careReq).includes(reverse ? '终点' : '起点'));
  assert.equal(bus.nearbyAccess(eastPin, reverse, careReq).length, 0);
  assert.equal(rail.plan({ ...req, deadline: req.departMin + 10 }).plans.length, 0);
}
const nearRoad = rail.walking.alternateSnaps(eastPin, true)[0];
const [lon, lat] = rail.walking.point(nearRoad.networkNode);
const directPath = rail.walking.directWalk({ lon, lat }, eastPin, { limit: 3500 });
assert.ok(directPath.snapFallback && directPath.estimatedEndM > 120);
assert.equal(rail.walking.directWalk({ lon, lat }, eastPin, { limit: 3500, avoidSteps: true }), undefined);
assert.equal(rail.walking.alternateSnaps({ lon: 122.5, lat: 31 }, true).length, 0);

// Suburban origin: the first actual metro gate is over 7 km away.
const suburban = { name: '地图点 121.2217, 31.2575', lon: 121.2217, lat: 31.2575 };
const south = { name: '地图点 121.4640, 31.1450', lon: 121.464, lat: 31.145 };
{
  const realNow = Date.now;
  try {
    Date.now = () => Date.parse('2026-12-14T09:30:00+08:00');
    let checked = 0;
    const unavailable = new ComprehensiveRouter(rail, bus, bike, async targets => {
      checked += targets.bike.length;
      return { bikes: targets.bike.map(({key}) => ({key, provider: 'amap', available: false})) };
    });
    const req = { ...pinRequest(suburban, south), deadline: 750 };
    const fallback = await unavailable.plan(req, rail.plan(req));
    assert.ok(checked && fallback.plans.some(p => !p.bikeM && p.arriveClock <= 738 && p.legs.some(l => l.type === 'bus')));
    assert.ok(fallback.plans.every(p => p.arriveClock <= req.deadline));
    const tight = { ...req, deadline: 720 };
    assert.equal((await unavailable.plan(tight, rail.plan(tight))).plans.length, 0);
  } finally {
    Date.now = realNow;
  }
}
for (const [from, to] of [[suburban, south], [south, suburban]]) {
  const req = pinRequest(from, to);
  const metro = rail.plan(req);
  assert.ok(metro.plans.length > 1 && !metro.diagnostics.disconnectedWalking);
  const best = metro.plans[0];
  const link = best.legs.at(from === suburban ? 0 : -1);
  assert.ok(link.osm && !link.snapFallback && link.m > 7000 && best.usedLines.includes('11'));
  assert.ok(best.totalMin > 210 && best.totalMin < 220);
  const mixed = await combined.plan(req, metro);
  assert.ok(mixed.plans.some(p => p.totalMin < best.totalMin && p.walkM < best.walkM));
  assert.ok(mixed.plans.some(p => !p.bikeM && p.legs.some(l => l.type === 'bus')));
  if (from === suburban) {
    const noon = { ...req, deadline: 720 };
    const onTime = (await compute(noon)).plans;
    assert.ok(onTime.some(p => p.bikeM && p.legs.some(l => l.type === 'bus') && p.arriveClock <= 716));
    assert.ok(onTime.every(p => p.arriveClock <= noon.deadline));
    assert.equal(onTime[0].arriveClock, mixed.plans[0].arriveClock);
    const preview = checkRoute(rail, noon, combined);
    assert.ok(preview.feasible && preview.options[0].travelMinutes === Math.round(onTime[0].totalMin));
    assert.equal(preview.options[0].cyclingMeters, Math.round(onTime[0].bikeM));
    for (const plan of onTime) {
      const seconds = plan.legs.reduce((sum, leg) => sum + leg.sec + (leg.waitSec ?? 0), 0);
      assert.ok(Math.abs(seconds - plan.totalMin * 60) < .001);
    }
    assert.equal((await compute({ ...req, deadline: 600 })).plans.length, 0);
  }
  assert.equal(rail.plan({ ...req, deadline: req.departMin + 30 }).plans.length, 0);
}
// A 4.8 km walk beats a 13 km walk plus two trains. A time limit should
// not be needed to discover the same direct walk or bike ride.
const shortTrip = pinRequest(suburban, { name: '郊区短途', lon: 121.255, lat: 31.25 });
const direct = rail.plan(shortTrip).plans[0];
assert.ok(direct.legs.length === 1 && direct.legs[0].kind === 'direct' && direct.walkM > 4700 && direct.totalMin < 65);
const ride = (await compute(shortTrip)).plans[0];
assert.ok(ride.bikeM > 4600 && ride.totalMin < 23);
assert.equal((await compute({ ...shortTrip, deadline: 600 })).plans[0].arriveClock, ride.arriveClock);
assert.equal((await compute({ ...shortTrip, deadline: 600, finishDeadline: 600, destinationStayMin: 15 })).plans.length, 0);
assert.ok((await compute({ ...shortTrip, deadline: 600, destinationStayMin: 15 })).plans.some(p =>
  p.destinationArrivalClock <= 600 && p.arriveClock > 600 && p.visitMin === 15));

// Both ends of the old shortcut were dry. The segment between them crossed water.
const bank = { name: '河岸地图点', lon: 121.217, lat: 31.2635 };
const water = rail.walking.water;
const bridge = {name: '桥面地图点', lon: 121.4764, lat: 31.2421};
assert.ok(water.blocks(bridge));
// Two pins on a single eastbound crossing. Neither end may bypass
// directionality or avoidSteps by snapping straight to a bank.
{
  const binary = new Uint32Array([0x31575053, 2, 2, 1210000000, 310000000,
    1210004000, 310000000, 0, 1, 2, 0x80000001, 0x40000000]);
  const channel = [[[[121.00005,30.999],[121.00035,30.999],[121.00035,31.001],[121.00005,31.001]]]];
  const crossing = new WalkingNetwork(binary.buffer, channel);
  const west = { lon: 121.0001, lat: 31 }, east = { lon: 121.0003, lat: 31 };
  const distance = crossing.directWalk(west, east, { limit: 20 }).m;
  assert.ok(Math.abs(distance - 19.02) < .01);
  assert.equal(crossing.directWalk(east, west, { limit: 100 }), undefined);
  assert.equal(crossing.path(east, [west], { reverse: true }).get(0).m, distance);
  assert.equal(crossing.directWalk(west, east, { limit: 19 }), undefined);
  assert.equal(crossing.snap({lon: west.lon, lat: 31.0002}), null);
  binary[10] |= 0x20000000;
  binary[11] |= 0x20000000;
  const steps = new WalkingNetwork(binary.buffer, channel);
  assert.equal(steps.directWalk(west, east, { avoidSteps: true }), undefined);
  assert.equal(steps.directWalk(west, east, {}).stepM, distance);
}
for (const [from, to] of [[bridge, station('人民广场')], [station('人民广场'), bridge]]) {
  const req = pinRequest(from, to);
  const metro = rail.plan(req);
  assert.ok(metro.plans.length && !metro.diagnostics.disconnectedWalking);
  const leg = metro.plans[0].legs.at(from === bridge ? 0 : -1);
  assert.deepEqual(leg.geom.at(from === bridge ? 0 : -1), [bridge.lon, bridge.lat]);
  assert.ok(!leg.snapFallback && leg.osm);
  assert.ok((await combined.plan(req, metro)).plans.length);
}
assert.ok(!water.blocks(bank) && water.blocks(bank, 121.2150997, 31.2618755));
const bankTrip = rail.plan(pinRequest(bank, station('人民广场'))).plans[0];
const bankLeg = bankTrip.legs[0];
assert.ok(bankLeg.estimatedStartM && !water.blocks(bank, ...bankLeg.geom[1]));
const wetPin = { name: '水域地图点', lon: 121.22, lat: 31.264 };
assert.equal(rail.walking.extendedPin(wetPin), undefined);
const wetRequest = pinRequest(wetPin, station('人民广场'));
const wetResult = rail.plan(wetRequest);
assert.equal(wetResult.plans.length, 0);
assert.match(accessFailure(wetResult.diagnostics, wetRequest), /底图标注的水域/);
const island = new WaterIndex([[[[1,1],[5,1],[5,5],[1,5]], [[2,2],[4,2],[4,4],[2,4]]]]);
assert.ok(!island.blocks({lon: 3, lat: 3}, 3.5, 3.5));
assert.ok(island.blocks({lon: 3, lat: 3}, 6, 3));
const rural = { name: '郊区地图点', lon: 121.221, lat: 31.251 };
assert.ok(!rail.walking.snap(rural) && !rail.walking.alternateSnaps(rural, false).length);
assert.ok(rail.plan(pinRequest(rural, south)).plans[0].legs[0].estimatedStartM > 200);
const busPin = { lon: 121.464, lat: 31.144 };
assert.ok(bus.nearbyAccess(busPin, true, pinRequest(suburban, south))[0].path.m > 1500);
const nightReq = { ...pinRequest(suburban, south), departMin: 120 };
assert.ok(rail.plan(nightReq).plans.some(p => p.walkM > 3500 && !p.usedLines.length));
assert.equal(rail.plan({ ...nightReq, requireMetro: true }).plans.length, 0);

const sectionRoute = bus.routes.find((route) => route.id === '900000092190');
const section = bus.leg({ route: sectionRoute, i: sectionRoute.calibration.first, j: sectionRoute.calibration.last });
assert.equal(section.from, '东方绿舟站');
assert.equal(section.to, '金商公路大观园');
assert.ok(section.calibratedTiming && Math.abs(section.sec / 60 - 26) < .001);
const friday = { date: '2026-12-11', dow: 5 };
assert.equal(busDeparture(sectionRoute, section.bus[1], 1250, friday).source, 'observed');
assert.equal(busDeparture(sectionRoute, section.bus[1], 1250, friday).time, 1256);
assert.equal(busDeparture(sectionRoute, section.bus[1], 1250, request).source, 'reference');
assert.equal(busDeparture({ ...sectionRoute, headways: [['all', 1245, 1430, 10]] }, section.bus[1], 1250, friday).source, 'frequency');

const cycleReq = query(station('莘庄'), station('外环路'));
const cycle = (await compute(cycleReq)).plans.find((p) => p.bikeM);
assert.ok(cycle && cycle.walkM < 300 && cycle.fare >= 1.5);
for (const leg of cycle.legs.filter((l) => l.type === 'bike')) {
  assert.ok(leg.m > 600 && leg.m <= 3500);
  assert.ok([leg.geom[0], leg.geom.at(-1)].every(([lon, lat]) => parkingAllowed({ lon, lat }, policy.noParking)));
}
assert.ok((await compute(query(station('莘庄'), station('外环路'), { maxWalkM: 600 }))).plans.some((p) => p.bikeM > 600));
const central = await compute(query(station('静安寺'), station('人民广场')));
assert.ok(central.plans.every((plan) => plan.legs.every((l) => l.lineName !== '330路')));
assert.ok(central.plans.every((plan) => plan.legs.filter((l) => l.type === 'bike').every((l) => {
  const [lon, lat] = l.geom.at(-1);
  return parkingAllowed({ lon, lat }, policy.noParking);
})));
const garden = json('poi.json').find((p) => p.n === '上海大观园');
const remoteReq = query(station('东方绿舟'), { ...garden, name: garden.n });
const remote = await compute(remoteReq);
const connection = remote.plans.find((p) => p.legs.some((l) => l.type === 'bus' && l.lineName === '青商线'));
assert.ok(connection && connection.legs.some((l) => l.type === 'ride') && connection.referenceBuses > 0);
assert.ok(connection.fareMin < connection.fare && connection.arriveClock > connection.departClock);
assert.ok(connection.legs.every((leg, index) => !index || leg.departClock >= connection.legs[index - 1].arriveClock - 1e-6));
assert.ok(rail.plan(remoteReq).all.every((plan) => plan.legs.every((leg) => leg.type !== 'bus' && leg.type !== 'bike')));

const careReq = query(station('东方绿舟'), { ...garden, name: garden.n }, { mode: 'care', sliders: modeById('care').sliders });
const care = (await compute(careReq)).plans;
const careBus = care.find((plan) => plan.busAccessUnknown);
assert.ok(careBus?.accessibility?.uses.length && careBus.legs.some((leg) => leg.type === 'bus' && leg.busAccessUnknown));
assert.ok(care.every((plan) => plan.legs.every((leg) => leg.type !== 'bike' && !leg.stepM)));
const localCare = query(station('莘庄'), station('外环路'), { mode: 'care', sliders: modeById('care').sliders });
assert.ok((await compute(localCare)).plans.every((plan) => !plan.bikeM));

const when = date + 'T09:30';
const gardenStop = { ...garden, name: garden.n, stayMin: 35 };
const trip = await combined.activity((router) => goalPlans(router, [], { from: remoteReq.from, when, maxMinutes: 180,
  preferences: { required: [gardenStop] } }), ({ plans }) => plans.map(({ plan }) => plan));
assert.ok(trip.plans[0]?.plan.legs.some((leg) => leg.type === 'bus'));
assert.equal(trip.plans[0].plan.visitMin, 35);
assert.ok(trip.plans[0].plan.totalMin <= 180);
const meetup = (settings) => combined.activity((router) => meetupPlans(router, [], { when, category: 'any', objective: 'none', ...settings }),
  (plans) => plans.flatMap(({ trips }) => trips.map(({ plan }) => plan)));
const busMeeting = (await meetup({ people: [{ name: '甲', from: remoteReq.from }, { name: '乙', from: station('淀山湖大道') }],
  fixed: gardenStop, maxMinutes: 120, arriveBy: date + 'T11:15' }))[0];
assert.equal(busMeeting.missing, 0);
assert.ok(busMeeting.trips.every(({ plan }) => plan.legs.some((leg) => leg.type === 'bus')));
assert.equal(busMeeting.total, busMeeting.trips.reduce((sum, { plan }) => sum + plan.totalMin, 0));
assert.ok(busMeeting.time <= 675);

const fromBike = { name: '骑行起点', lon: 121.3812205, lat: 31.1149063 };
const bikeStop = { name: '骑行目的地', lon: 121.3870771, lat: 31.1214132, c: 'sight', stayMin: 10 };
const bikeTrip = await combined.activity((router) => goalPlans(router, [], { from: fromBike, when, maxMinutes: 35,
  preferences: { required: [bikeStop], maxWalkM: 1100 } }), ({ plans }) => plans.map(({ plan }) => plan));
assert.ok(bikeTrip.plans[0]?.plan.bikeM > 600 && bikeTrip.plans[0].plan.bikeM <= 3500);
assert.equal(bikeTrip.plans[0].plan.visitMin, 10);
assert.ok(Math.abs(travelMinutes(bikeTrip.plans[0].plan) - (bikeTrip.plans[0].plan.totalMin - 10)) < 1e-6);
const careTrip = await combined.activity((router) => goalPlans(router, [], { from: fromBike, when, maxMinutes: 45,
  preferences: { ...goalPreferences('同行的人使用轮椅，需要无障碍路线', when), required: [bikeStop] } }),
({ plans }) => plans.map(({ plan }) => plan));
assert.ok(careTrip.plans.length && careTrip.plans.every(({ plan }) => plan.legs.every((leg) => leg.type !== 'bike')));
const bikeMeeting = (await meetup({ people: [{ name: '甲', from: fromBike }, { name: '乙', from: bikeStop }],
  fixed: bikeStop, maxMinutes: 15 }))[0];
assert.equal(bikeMeeting.missing, 0);
assert.ok(bikeMeeting.max <= 15 && bikeMeeting.trips[0].plan.bikeM > 600);

const restaurant = json('dining.json').find((place) => place.n === '上海梵音轻素食');
const restaurantMeeting = { people: ['中山公园', '武定路', '真如'].map((name) => ({ name, from: station(name) })),
  fixed: { ...restaurant, name: restaurant.n } };
const [railMeeting] = await meetup({ ...restaurantMeeting, maxMinutes: 65 });
assert.equal(railMeeting.missing, 0);
for (const { plan } of [railMeeting.trips[0], railMeeting.trips[2]]) {
  assert.equal(plan.legs.filter((leg) => leg.type === 'ride').at(-1).to, '隆德路');
  assert.deepEqual(plan.legs.filter(l => l.type === 'station').map(l => l.kind), ['entry', 'exit']);
  assert.ok(Math.abs(plan.totalMin * 60 - plan.legs.reduce((s,l) => s + l.sec + (l.waitSec || 0), 0)) < .001);
  assert.ok(!plan.bikeM && plan.legs.at(-1).m < 400);
}
assert.ok(railMeeting.trips[0].plan.legs.some(l => l.type === 'transfer' && !l.street));
assert.ok(railMeeting.trips[1].plan.bikeM > 600 && !railMeeting.trips[1].plan.legs.some(l => l.type === 'station'));
const [urgentMeeting] = await meetup({ ...restaurantMeeting, maxMinutes: 20, arriveBy: date + 'T09:50' });
assert.equal(urgentMeeting.missing, 0);
assert.ok(urgentMeeting.time > 590 && urgentMeeting.time < 593);
assert.equal(urgentMeeting.lateBy, urgentMeeting.time - 590);
assert.equal(urgentMeeting.overBudget, urgentMeeting.max - 20);
const [feasible] = await meetup({ ...restaurantMeeting, maxMinutes: 23, arriveBy: date + 'T09:53' });
assert.ok(feasible.time <= 593 && !feasible.lateBy && !feasible.overBudget);
console.log('已验证公交候车回退、双源到站接口、跨方式接驳、骑行费率、禁停与步行偏好。');
console.log('已验证无障碍公交与骑行排除、活动行程的公交与骑行、多人会合地铁换乘和截止时间。');
