import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { gunzipSync } from 'node:zlib';
import { MetroGraph } from '../app/src/core/graph.js';
import { createLlmAdapter, createModelClient, destinationStay, modelEndpoint, offlineIntent, tourGuide } from '../app/src/core/llm.js';
import { discoverStops, routingRequest } from '../app/src/core/planner.js';
import { practicalRoutes, railBacktrackMeters, travelMinutes } from '../app/src/core/route-efficiency.js';
import { modeById } from '../app/src/core/prefs.js';
import { RaptorRouter } from '../app/src/core/raptor.js';
import { parseDateTimeLocal } from '../app/src/core/time.js';
import { attachHours, visitWindow } from '../app/src/core/visits.js';
import { reasonForRoute, reasonForVisit, routeHighlight } from '../app/src/core/route-reasons.js';
import { railFareOf } from '../app/src/core/router.js';
import { WalkingNetwork } from '../app/src/core/walking.js';

const data = (file) => JSON.parse(readFileSync(new URL(`../data/${file}`, import.meta.url)));
const graph = new MetroGraph(data('metro_graph.json'));
const router = new RaptorRouter(graph);
const pois = data('poi.json');
const station = (name) => ({ ...graph.stations[name], station: name });
const route = (from, to, when, mode = 'fast', extra = {}) => routingRequest({
  from: station(from), to: station(to), via: [], when, mode, sliders: modeById(mode).sliders, ...extra,
});
const best = (req) => router.plan(req).plans[0];

// Ready time at platform, independent of street access and entry time.
function checkWait(line, a, b, dow, ready, seconds) {
  const pattern = router.patterns.find(p => p.line === line && p.nodes.includes(a + '|' + line)
    && p.nodes.indexOf(b + '|' + line) > p.nodes.indexOf(a + '|' + line));
  const i = pattern.nodes.indexOf(a + '|' + line);
  const stops = pattern.nodes.indexOf(b + '|' + line) - i;
  const d = router.boarding({ rail: [pattern.id, i], stops }, ready, { dow });
  assert.ok(Math.abs((d.time - ready) * 60 - seconds) < .001, a + ' → ' + b);
}
checkWait('8', '人民广场', '曲阜路', 0, 630, 110);
checkWait('8', '人民广场', '曲阜路', 1, 480, 60);
checkWait('8', '曲阜路', '人民广场', 1, 480, 67.5);
checkWait('12', '曲阜路', '天潼路', 6, 630, 180);
checkWait('2', '南京东路', '人民广场', 1, 599.9, 75);
checkWait('2', '南京东路', '人民广场', 1, 600, 150);
checkWait('2', '南京东路', '虹桥火车站', 1, 480, 112.5);
checkWait('10', '老西门', '航中路', 0, 630, 300);
checkWait('10', '老西门', '虹桥火车站', 0, 630, 180);
checkWait('5', '莘庄', '闵行开发区', 0, 630, 270);
checkWait('5', '莘庄', '闵行开发区', 1, 480, 225);
checkWait('5', '莘庄', '东川路', 1, 480, 75);
checkWait('11', '曹杨路', '花桥', 0, 630, 300);
for (const [a,b] of [['天潼路','老西门'],['老西门','天潼路']]) {
  const request = route(a,b,'2026-12-13T10:30','fast',{maxWait: 6});
  const train = router.plan(request).all.find(p => p.usedLines.join() === '10');
  assert.ok(train && Math.abs(train.waitSec - 112.5) < .001);
  const [entry, ride, exit] = train.legs;
  assert.ok(entry.kind === 'entry' && exit.kind === 'exit');
  assert.equal(router.boarding(ride, entry.arriveClock, request).time, ride.departClock);
  assert.ok(!router.plan({ ...request, maxWait: 1 }).all.some(p => p.usedLines.join() === '10'));
}
const morning = route('人民广场', '虹桥火车站', '2026-11-30T08:30');
const direct = best(morning);
assert.deepEqual(direct.usedLines, ['2']);
assert.equal(direct.transfers, 0);
assert.ok(direct.legs.find(l => l.type === 'ride').stops > 1 && direct.waitSec < 300);
assert.notEqual(best({ ...morning, dow: 0 }).waitSec, direct.waitSec);

const commute = route('人民广场', '南京西路', '2026-11-30T08:30', 'commute');
const balanced = router.plan(commute).plans;
const timeAndWalking = router.plan({ ...commute, weights: { ...commute.weights, fare: 0 } }).plans;
assert.equal(balanced[0].fare, 3);
assert.ok(Math.abs(balanced[0].userCost - timeAndWalking[0].userCost - 7.5) < .001);
const freeWalk = balanced.find((plan) => plan.fare === 0);
assert.ok(freeWalk && freeWalk.totalMin > balanced[0].totalMin);
assert.match(reasonForRoute(freeWalk, balanced, 'commute'), /票价少 ¥3.*晚到/);
const fareLegs = (between) => [{ type: 'ride', m: 1800 }, between, { type: 'ride', m: 2400 }];
assert.equal(railFareOf(fareLegs({ type: 'transfer' })), 3);
assert.equal(railFareOf(fareLegs({ type: 'transfer', exit: true })), 6);
assert.equal(railFareOf(fareLegs({ type: 'stop' })), 6);

const late = router.plan(route('虹桥火车站', '龙阳路', '2026-11-27T23:20')).all.find(p => p.usedLines.join() === '2-night');
assert.equal(late.legs.find(l => l.type === 'ride').departClock, 1410);
assert.ok(!router.plan(route('虹桥火车站', '龙阳路', '2026-11-27T23:40')).all.some(p => p.usedLines.includes('2-night')));
const express = router.plan(route('龙阳路','滴水湖','2026-12-14T07:25','fast',{ maxWait: 6 })).all
  .flatMap(p => p.legs).find(l => l.nonstop);
assert.equal(express.departClock, 450);
assert.equal(express.arriveClock, 484);
assert.equal(express.stops, 1);
checkWait('16-exp', '龙阳路', '惠南', 1, 450, 9000);
checkWait('16-exp', '龙阳路', '惠南', 0, 450, 1800);
assert.deepEqual(late.usedLines, ['2-night']);
assert.ok(late.arriveClock > 1440);
assert.ok(!router.plan(route('人民广场', '虹桥火车站', '2026-11-29T23:50'))
  .all.some((plan) => plan.usedLines.includes('2-night')));

const branch = best(route('花桥', '嘉定北', '2026-11-30T10:00'));
assert.deepEqual(branch.usedLines, ['11', '11']);
assert.equal(branch.legs.find((leg) => leg.type === 'transfer').station, '嘉定新城');
assert.equal(branch.transfers, 1);
const ring = best(route('大连路', '宝山路', '2026-11-30T10:00'));
assert.equal(ring.legs.find(l => l.type === 'ride').direction, '外圈');

const constrained = route('五角场', '迪士尼', '2026-11-30T09:00', 'care', { maxWait: 6, maxTransferM: 110 });
const constrainedPlans = router.plan(constrained).plans;
assert.ok(constrainedPlans.length);
for (const plan of constrainedPlans) {
  for (const leg of plan.legs) {
    if (leg.type === 'ride') assert.ok(leg.waitSec <= 360.001);
  }
}

const waypoint = { ...station('人民广场'), stayMin: 14 };
const trip = best(route('徐家汇', '陆家嘴', '2026-11-29T09:30', 'tour', { via: [waypoint] }));
const stop = trip.legs.find((leg) => leg.type === 'stop');
assert.equal(stop.from, waypoint.name);
assert.equal(stop.arriveClock - stop.departClock, 14);
assert.ok(trip.legs.every((leg, i) => !i || leg.departClock >= trip.legs[i - 1].arriveClock - .0001));
assert.ok(Math.abs(trip.legs.reduce((time, leg) => time + leg.sec + (leg.waitSec || 0), 0) / 60 - trip.totalMin) < .001);

const tour = route('徐家汇', '陆家嘴', '2026-11-29T09:30', 'tour');
const base = best(tour);
const stops = discoverStops(router, tour, base, pois, 25, 10);
assert.ok(stops.length > 0);
assert.ok(stops.every(({ addedMin, stop: poi, plan }) => addedMin <= 25.001
  && ['sight', 'mall'].includes(poi.c) && plan.legs.some((leg) => leg.type === 'stop' && leg.sec === 600)));
assert.deepEqual(discoverStops(router, tour, base, pois, 5, 10), []);

assert.equal(parseDateTimeLocal('2026-02-30T09:30'), null);
assert.equal(parseDateTimeLocal('2026-11-29T09:30').dow, 0);
assert.equal(await createLlmAdapter(async () => '可比较的路线').explain(base), '可比较的路线');
const fallback = createLlmAdapter(async () => { throw new Error('offline'); });
const intent = await fallback.parse('从徐家汇到陆家嘴，带爸妈，尽量少换乘，09:30 出发');
assert.deepEqual([intent.from, intent.to, intent.mode, intent.time], ['徐家汇', '陆家嘴', 'care', '09:30']);

const offline = offlineIntent('明天上午 9 点半从徐家汇出发，经过人民广场停留 15 分钟，再去陆家嘴。带爸妈。', '2026-11-30T17:20');
const onlyDeadline = offlineIntent('从徐家汇到陆家嘴，最晚今天20:30到。', '2026-12-12T09:00');
assert.equal(onlyDeadline.arriveBy, '2026-12-12T20:30');
assert.equal(onlyDeadline.departAt, undefined);
const informalDeadline = offlineIntent('从徐家汇到陆家嘴，今晚20:30到', '2026-12-12T09:00');
assert.equal(informalDeadline.departAt, undefined);
assert.equal(informalDeadline.arriveBy, '2026-12-12T20:30');
for (const time of ['晚上8点出发，9点前到', '今晚八点出发，九点前到']) {
  const { departAt, arriveBy } = offlineIntent('从徐家汇到陆家嘴，' + time, '2026-12-12T09:00');
  assert.deepEqual([departAt, arriveBy], ['2026-12-12T20:00', '2026-12-12T21:00']);
}
const bothTimes = offlineIntent('从徐家汇到陆家嘴，明天19:00出发，20:00前到。', '2026-12-12T09:00');
assert.deepEqual([bothTimes.departAt, bothTimes.arriveBy], ['2026-12-13T19:00', '2026-12-13T20:00']);
const overnight = offlineIntent('从徐家汇到陆家嘴，明天23:00出发，次日凌晨12点半前到。', '2026-12-12T09:00');
assert.deepEqual([overnight.departAt, overnight.arriveBy], ['2026-12-13T23:00', '2026-12-14T00:30']);
assert.equal(offline.departAt, '2026-12-01T09:30');
assert.deepEqual(offline.via, [{ name: '人民广场', stayMin: 15 }]);
const today = '2026-12-12T09:00';
for (const timing of ['', '明天早上8点出发，']) {
  const viaTrip = offlineIntent('从徐家汇到陆家嘴，' + timing + '途经人民广场停留15分钟', today);
  assert.deepEqual([viaTrip.from, viaTrip.to, viaTrip.via], ['徐家汇', '陆家嘴', offline.via]);
}
const followup = offlineIntent('改成11:00出发', today, '2026-12-13T09:00');
assert.equal(followup.departAt, '2026-12-13T11:00');
assert.equal(followup.via, undefined);
assert.deepEqual(offlineIntent('取消途经地', today).via, []);
assert.deepEqual(offlineIntent('从徐家汇经由静安寺、人民广场停留1小时30分钟到陆家嘴', today).via,
  [{ name: '静安寺', stayMin: 0 }, { name: '人民广场', stayMin: 90 }]);
const timedPlaces = offlineIntent('19:00从徐家汇出发，20:30到陆家嘴', today);
assert.deepEqual([timedPlaces.from, timedPlaces.to, timedPlaces.arriveBy], ['徐家汇', '陆家嘴', '2026-12-12T20:30']);
const separated = offlineIntent('明天，从徐家汇到陆家嘴，9点出发，10点前到', today);
assert.deepEqual([separated.departAt, separated.arriveBy], ['2026-12-13T09:00', '2026-12-13T10:00']);
for (const h of [10, 11]) {
  const night = offlineIntent(`明天晚上，8点出发，${h}点前到`, today);
  assert.deepEqual([night.departAt, night.arriveBy], ['2026-12-13T20:00', `2026-12-13T${h + 12}:00`]);
}
assert.equal(offlineIntent('晚上8点出发，09:00前到', today).arriveBy, '2026-12-12T09:00');
assert.equal(offlineIntent('换乘步行不超过200米', today).maxWalkM, undefined);
assert.equal(offlineIntent('从人民广场到上海邮政博物馆参观1小时30分钟', today).destinationStayMin, 90);
assert.equal(modelEndpoint('http://127.0.0.1:11434/v1/'), 'http://127.0.0.1:11434/v1/chat/completions');
assert.equal(modelEndpoint('https://example.org:8443/'), 'https://example.org:8443/v1/chat/completions');
assert.throws(() => modelEndpoint('http://example.org/v1'));
let calls = 0;
const model = createModelClient(async (url, { body, headers }) => {
    assert.equal(url, '/api/chat');
    assert.equal(headers['x-planner-request'], '1');
    const request = JSON.parse(body);
    assert.deepEqual(Object.keys(request), ['messages']);
    if (++calls === 1) {
      assert.equal(JSON.parse(request.messages.at(-1).content).instruction, '示例行程');
      return new Response(JSON.stringify({ choices: [{ message: { content: '{"searchPlaces":["人民广场"]}' } }] }));
    }
    const search = JSON.parse(request.messages.at(-1).content);
    assert.equal(search.localPlaceResults[0].matches[0].id, 'p42');
    return new Response(JSON.stringify({ choices: [{ message: { content: JSON.stringify({
      from: '徐家汇', to: '陆家嘴', departAt: '2026-12-01T09:30', arriveBy: '2026-12-01T11:00',
      via: [{ name: '人民广场', stayMin: 14, placeId: 'p42' }], mode: 'care', maxWait: 9, maxTransferM: 300, maxWalkM: 800,
    }) } }] }));
  });
const planned = await model.plan({ instruction: '示例行程', now: '2026-11-30T17:20', candidates: [] },
  (term) => [{ id: 'p42', name: term }]);
assert.equal(planned.via[0].placeId, 'p42');
assert.equal(planned.maxWalkM, 800);
const scheduled = route(planned.from, planned.to, planned.departAt, planned.mode, {
  via: planned.via.map((p) => ({ ...station(p.name), stayMin: p.stayMin })),
  arriveBy: planned.arriveBy, maxWait: planned.maxWait, maxTransferM: planned.maxTransferM,
});
assert.equal(scheduled.deadline, 660);
const fromModel = best(scheduled);
assert.ok(fromModel.legs.some((leg) => leg.type === 'stop' && leg.sec === 840));
assert.ok(!best({ ...scheduled, deadline: scheduled.departMin + 4 }));

const toolReplies = [
  { searchPlaces: ['上海邮政博物馆'] },
  { checkTrip: { fromId: 'p1', toId: 'unknown', stops: [{ placeId: 'p2', stayMin: 45 }, { placeId: 'unknown' }] } },
  { fromId: 'p1', stops: [{ placeId: 'p2', stayMin: 45 }], sightCount: 3, scope: 'wide' },
];
const guideClient = createModelClient(async (_, { body }) => {
  const { messages } = JSON.parse(body);
  const context = JSON.parse(messages.at(-1).content);
  if (toolReplies.length === 2) assert.equal(context.localPlaceResults[0].matches[0].id, 'p2');
  if (toolReplies.length === 1) assert.equal(context.localTripResult.totalMinutes, 57);
  return new Response(JSON.stringify({ choices: [{ message: { content: JSON.stringify(toolReplies.shift()) } }] }));
});
const guided = await guideClient.guide({ instruction: '明天参观邮政博物馆并跨区游览', now: '2026-12-03T14:00',
  candidates: [], constraints: { fromId: 'p1' } }, {
  searchPlaces: (name) => [{ id: 'p2', name }],
  checkTrip: async (draft) => {
    assert.deepEqual(draft, { fromId: 'p1', toId: undefined, when: undefined, stops: [{ placeId: 'p2', stayMin: 45 }] });
    return { feasible: true, totalMinutes: 57 };
  },
});
assert.equal(guided.scope, 'wide');
assert.equal(guided.maxMinutes, undefined);
assert.deepEqual(guided.stops, [{ placeId: 'p2', stayMin: 45 }]);

const buffer = gunzipSync(readFileSync(new URL('../data/walking.bin.gz', import.meta.url)));
const network = new WalkingNetwork(buffer.buffer.slice(buffer.byteOffset, buffer.byteOffset + buffer.byteLength), data('basemap.json').water);
const walkRouter = new RaptorRouter(graph, network);
const venues = attachHours(pois, data('visit_hours.json'));
const poi = (name) => ({ ...venues.find((p) => p.n === name), name });
const museum = poi('上海邮政博物馆');
const oldPlace = { ...museum, id: 'museum' };
const changed = offlineIntent('目的地改为陆家嘴', today);
assert.equal(changed.to, '陆家嘴');
assert.equal(destinationStay(changed, station(changed.to), oldPlace, 75), 0);
assert.equal(destinationStay({}, { ...oldPlace, id: 'other' }, oldPlace, 75), 0);
assert.equal(destinationStay({}, { ...museum, lon: museum.lon + .01 }, museum, 75), 0);
assert.equal(destinationStay(offlineIntent('改成明天9点出发', today), { ...oldPlace }, oldPlace, 75), 75);
assert.equal(destinationStay(offlineIntent('取消目的地停留', today), oldPlace, oldPlace, 75), 0);
assert.equal(offlineIntent('从人民广场到陆家嘴，不停留', today).destinationStayMin, 0);
assert.equal(offlineIntent('途经陆家嘴不停留', today).destinationStayMin, undefined);
assert.equal(destinationStay(offlineIntent('终点换成上海邮政博物馆，游玩1小时', today), museum, station('陆家嘴'), 45), 60);
assert.equal(destinationStay({ visitDestination: true }, museum, station('陆家嘴'), 45), museum.visitMin);
const echo = createModelClient(async () => new Response(JSON.stringify({
  choices: [{ message: { content: JSON.stringify({ to: '陆家嘴', destinationStayMin: 75 }) } }],
})));
const update = instruction => echo.plan({ instruction, now: today, candidates: [], previous: { to: museum.name } });
assert.equal((await update('目的地改为陆家嘴')).destinationStayMin, undefined);
assert.equal((await update('目的地改为陆家嘴，不停留')).destinationStayMin, 0);
assert.equal((await update('目的地改为陆家嘴，停留30分钟')).destinationStayMin, 30);
const visitDeadline = { to: museum, destinationStayMin: 45, finishBy: '2026-12-12T11:36' };
const visitQuery = route('人民广场', '南京东路', '2026-12-12T10:30', 'tour', visitDeadline);
const finishOnTime = walkRouter.plan(visitQuery).all;
assert.ok(finishOnTime.length && finishOnTime.every((plan) => plan.arriveClock <= 696 && plan.visitMin === 45));
const arriveOnTime = walkRouter.plan(route('人民广场', '南京东路', '2026-12-12T10:30', 'tour',
  { to: museum, destinationStayMin: 45, arriveBy: visitDeadline.finishBy })).all;
assert.ok(arriveOnTime.some((plan) => plan.destinationArrivalClock <= 696 && plan.arriveClock > 696));
const stepFree = walkRouter.plan(route('徐家汇', '陆家嘴', '2026-12-12T10:30', 'care', {
  from: poi('上海金茂大厦88层观光厅'), to: poi('滨江大道'),
}));
assert.ok(stepFree.plans.length && stepFree.all.every((plan) => plan.legs.every((leg) => !leg.stepM)));
const xujiahuiPin = { name: '徐家汇地图坐标', lon: 121.431978, lat: 31.197384 };
const pinTrip = walkRouter.plan(route('徐家汇', '陆家嘴', '2026-12-11T20:37', 'commute', { from: xujiahuiPin }));
const pinAccess = pinTrip.plans[0]?.legs.find((leg) => leg.kind === 'access');
assert.ok(pinAccess?.gate && pinAccess.snapFallback && pinAccess.m > 0 && !pinTrip.diagnostics.disconnectedWalking);
assert.deepEqual(pinAccess.geom[0], [xujiahuiPin.lon, xujiahuiPin.lat]);
const fromMuseum = walkRouter.plan(route('人民广场', '南京东路', '2026-12-11T20:12', 'commute', { from: museum })).plans;
const museumTrain = fromMuseum.find(plan => plan.fare === 3);
assert.ok(museumTrain?.walkM < 600 && museumTrain.legs.filter(l => l.type === 'station').length === 2);
assert.equal(routeHighlight(museumTrain, fromMuseum), '少步行');
const museumWalk = fromMuseum.find((plan) => plan.fare === 0);
assert.ok(museumWalk && routeHighlight(museumWalk, fromMuseum) === '省钱');
const acrossRiver = [poi('上海之巅观光厅'), poi('豫园')];
assert.equal(network.path(acrossRiver[0], [acrossRiver[1]], { limit: 3500 }).size, 0);
const riverTrip = walkRouter.plan({ ...tour, from: acrossRiver[0], to: acrossRiver[1], destinationStayMin: 30 }).plans[0];
assert.ok(riverTrip.legs.some((leg) => leg.type === 'ride'));
assert.ok(riverTrip.legs.filter((leg) => leg.type === 'walk').every((leg) => leg.osm && leg.geom.length > 4));
assert.ok(riverTrip.legs.some((leg) => leg.type === 'walk' && leg.gate));
assert.equal(riverTrip.arriveClock - riverTrip.destinationArrivalClock, 30);
assert.equal(riverTrip.legs.at(-1).hoursChecked, true);
const earlyMuseum = route('人民广场', '陆家嘴', '2026-12-02T08:30', 'tour', { to: museum, destinationStayMin: 45 });
const museumVisit = walkRouter.plan(earlyMuseum).plans[0].legs.at(-1);
assert.equal(museumVisit.visitStartClock, 540);
assert.equal(museumVisit.arriveClock, 585);
assert.ok(museumVisit.waitBeforeSec > 0);
const lateMuseum = walkRouter.plan({ ...earlyMuseum, departMin: 1000 });
assert.deepEqual(lateMuseum.diagnostics.closedVisits, [museum.name]);
assert.equal(lateMuseum.plans.length, 0);
assert.deepEqual(visitWindow({ openingHours: 'Mo 21:00-02:00' }, 1450, 60, 1, 1600),
  { start: 1450, end: 1510, verified: true });
assert.equal(visitWindow({ openingHours: 'Mo 09:00-17:00; PH off' }, 510, 30, 1, 1200).verified, false);
const walkingTour = walkRouter.plan(tour).plans[0];
const visits = discoverStops(walkRouter, tour, walkingTour, venues, 70);
assert.ok(visits.length && visits.every((item) => item.addedMin <= 70.001
  && item.visit.staySec === item.stop.visitMin * 60));

const exploratoryText = '明天09:30从豫园去上海火车站，旅游模式。时间冗余度高，沿途安排上啥景点随你定。';
const wideIntent = offlineIntent(exploratoryText, '2026-11-30T14:00');
const guide = tourGuide(exploratoryText, wideIntent);
assert.deepEqual([wideIntent.from, wideIntent.to, wideIntent.departAt, wideIntent.mode], ['豫园', '上海火车站', '2026-12-01T09:30', 'tour']);
assert.ok(guide.wide && guide.delegated && guide.budget === 100);
assert.equal(tourGuide('不赶时间，不过额外时间不超过20分钟', { budget: 30 }).budget, 20);
const yuyuan = route(wideIntent.from, wideIntent.to, wideIntent.departAt, 'tour');
const baseYuyuan = walkRouter.plan(yuyuan).plans[0];
const explored = discoverStops(walkRouter, yuyuan, baseYuyuan, venues, guide.budget, undefined, guide);
const preferred = explored[0];
const strictDiscovery = discoverStops(walkRouter, { ...yuyuan, avoidDetours: true }, baseYuyuan, venues, guide.budget, undefined, guide);
assert.ok(strictDiscovery.length && strictDiscovery.every(({ plan }) => travelMinutes(plan) <= travelMinutes(baseYuyuan) + 8
  && railBacktrackMeters(plan) <= railBacktrackMeters(baseYuyuan) + 800));
const slowLoop = { ...baseYuyuan, arriveClock: baseYuyuan.arriveClock + 25, totalMin: baseYuyuan.totalMin + 25 };
assert.deepEqual(practicalRoutes([slowLoop, baseYuyuan], { avoidDetours: true }), [baseYuyuan]);
assert.equal(preferred.stop.name, '中共一大会址');
assert.deepEqual(preferred.plan.legs.filter((leg) => leg.type === 'ride').map((leg) => [leg.line, leg.from, leg.to]), [
  ['10', '豫园', '一大会址·新天地'], ['1', '一大会址·黄陂南路', '上海火车站'],
]);
assert.ok(preferred.visit.hoursChecked && preferred.addedMin > 35 && preferred.addedMin <= guide.budget);
assert.ok(preferred.plan.legs.filter((leg) => leg.type === 'walk').every((leg) => leg.osm));
assert.ok(explored.some((option) => option.bridge && option.bridge.alightStation !== preferred.bridge.alightStation));
assert.match(reasonForVisit(preferred, explored), /新天地.*黄陂南路/);
const accepted = walkRouter.plan({ ...yuyuan, via: preferred.via, finishDeadline: preferred.finishDeadline }).plans[0];
assert.equal(accepted.arriveClock, preferred.plan.arriveClock);
assert.ok(discoverStops(walkRouter, yuyuan, baseYuyuan, venues, 30)
  .every((option) => !option.via.some((place) => place.alightStation) && option.addedMin <= 30));
assert.equal(route('徐家汇', '陆家嘴', '2026-12-01T09:30', 'tour', { source: 'ai' }).maxCandidates, 8);
const baseOptions = walkRouter.plan({ ...yuyuan, maxCandidates: 6 }).plans;
assert.ok(baseOptions.length > 1 && baseOptions.every((plan) => reasonForRoute(plan, baseOptions, 'tour').endsWith('。')));

const accessibility = data('accessibility.json');
const accessibleRouter = new RaptorRouter(new MetroGraph({ ...graph.raw, accessibility }), network);
const gateProfile = { speed: 1.25 };
const accessAt = (name, line, reverse = false) => accessibleRouter.connectors(station(name), reverse, gateProfile).get(name + '|' + line).indoor;
assert.notEqual(accessAt('人民广场','8').gate, accessAt('人民广场','2').gate);
assert.ok(accessAt('人民广场','8').sec > accessAt('人民广场','8',true).sec);
const gateTrip = accessibleRouter.plan(route('人民广场','天潼路','2026-12-13T10:30','fast',{to:museum})).all
  .find(p => p.usedLines.join() === '8,12');
assert.deepEqual(gateTrip.legs.map(l => l.kind || l.type), ['entry','ride','transfer','ride','exit','egress']);
assert.equal(gateTrip.legs.at(-2).gate, gateTrip.legs.at(-1).gate);
assert.ok(Math.abs(gateTrip.totalMin * 60 - gateTrip.waitSec - gateTrip.legs.reduce((s,l) => s + l.sec, 0)) < .001);
assert.ok(Math.abs(gateTrip.walkM - gateTrip.legs.filter(l => l.type !== 'ride').reduce((s,l) => s + l.m, 0)) < .001);
const commuteToMuseum = (when, destinationStayMin) => accessibleRouter.plan(
  route('人民广场', '南京东路', when, 'commute', { to: museum, destinationStayMin })).plans[0];
for (const when of ['2026-12-12T10:30', '2026-12-12T08:00']) {
  const plain = commuteToMuseum(when, 0);
  const visit = commuteToMuseum(when, 75);
  assert.ok(Math.abs(travelMinutes(visit) - plain.totalMin) < 1e-6);
  assert.equal(visit.destinationArrivalClock, plain.arriveClock);
  assert.ok(Math.abs(visit.userCost - plain.userCost) < 1e-6);
  assert.equal(visit.visitMin, 75);
  assert.equal(visit.venueWaitMin > 0, when.endsWith('08:00'));
  assert.ok(Math.abs(visit.arriveClock - plain.arriveClock - 75 - visit.venueWaitMin) < 1e-6);
}
assert.match(await fallback.explain(commuteToMuseum('2026-12-12T10:30', 75)), /10:52 到达，交通用时 22分/);
assert.ok(commuteToMuseum('2026-12-11T10:30', 0));
assert.equal(commuteToMuseum('2026-12-11T10:30', 75), undefined);
assert.ok(Math.abs(travelMinutes(trip) - (trip.totalMin - 14)) < 1e-6);
const caps = offlineIntent('换乘步行不超过200米，全程步行不超过1.5公里', today);
assert.deepEqual([caps.maxTransferM, caps.maxWalkM], [200, 1500]);
const scoped = route('人民广场', '南京东路', '2026-12-12T10:30', 'commute',
  { to: museum, maxTransferM: caps.maxTransferM, maxWalkM: caps.maxWalkM });
assert.ok(accessibleRouter.plan(scoped).plans.length);
assert.ok(offlineIntent('步行不超过300米', today).sliders.metroFirst > offlineIntent('步行不超过1.5公里', today).sliders.metroFirst);
assert.ok(offlineIntent('尽量少走', today).sliders.metroFirst > offlineIntent('可以多走', today).sliders.metroFirst);
const preferredWalk = (text) => accessibleRouter.plan(route('人民广场', '南京东路', '2026-12-12T10:30', 'commute',
  { to: museum, sliders: offlineIntent(text, today).sliders })).plans[0];
assert.ok(preferredWalk('尽量少走').walkM + 450 < preferredWalk('可以多走').walkM);
const flexible = route('人民广场', '南京东路', '2026-12-12T10:30', 'commute',
  { to: museum, maxWalkM: 300, maxTransferM: 0 });
const options = accessibleRouter.plan(flexible).plans;
assert.ok(options.length >= 3 && options.length <= 8);
assert.ok(options.every((plan) => plan.totalMin < 35));
assert.ok(options.some((plan) => plan.transferM > 0));
assert.ok(options.some((plan) => plan.transfers === 0));
assert.ok(options.some((plan) => plan.walkM < 500));
assert.ok(!accessibleRouter.plan({ ...flexible, deadline: flexible.departMin + 10 }).plans.length);
for (const distance of ['0.3 公里', '300 米']) {
  const interpreted = offlineIntent('从人民广场到上海邮政博物馆，10:30出发，全程步行不超过' + distance, '2026-12-12T09:00');
  assert.equal(interpreted.maxWalkM, 300);
  const limited = route('人民广场', '南京东路', interpreted.departAt, 'commute', { to: museum, maxWalkM: interpreted.maxWalkM });
  const choices = accessibleRouter.plan(limited).plans;
  assert.ok(choices[0].walkM > 300 && choices[0].walkM < 530 && choices[0].totalMin < 23);
  assert.ok(choices.some(p => p.totalMin < 19 && p.walkM < 530));
  assert.ok(choices.some(p => !p.transfers && p.walkM > choices[0].walkM + 400));
  assert.ok(choices.some(p => p.walkM < 500 && p.totalMin > 20));
}
const lujiazui = accessibility.stations['陆家嘴'];
const nearGate = { ...lujiazui.gates['2'].locations[0], name: '陆家嘴2号口附近' };
const accessProfile = { speed: 0.95, stairsPenalty: 0.95, accessibility: true };
const rankedGate = accessibleRouter.connectors(nearGate, false, accessProfile).get('陆家嘴|2');
assert.equal(rankedGate.gate, '1号口');
assert.equal(rankedGate.alternate.gate, '2号口');
assert.match(rankedGate.facility.gateLift.name, /地面-站厅/);
assert.equal(rankedGate.facility.toilet.accessible, true);
const closedGate = accessibility.stations['徐家汇'].gates['19'];
assert.equal(closedGate.open, false);
const nearClosed = { ...closedGate.locations[0], name: '徐家汇19号口附近' };
const xujiahui = accessibleRouter.graph.nearbyStations(nearClosed.lon, nearClosed.lat).find((station) => station.station === '徐家汇');
assert.ok(accessibleRouter.facilities.gateTargets(xujiahui, false, graph.raw.entrances['徐家汇'])
  .every((gate) => !gate.name.startsWith('19号')));
for (const [from, to, kind] of [[nearClosed, station('迪士尼'), 'access'], [station('迪士尼'), nearClosed, 'egress']]) {
  const plan = accessibleRouter.plan(route('徐家汇', '迪士尼', '2026-12-04T10:30', 'fast', { from, to })).plans[0];
  const connection = plan.legs.find((leg) => leg.kind === kind);
  assert.equal(connection.station, '徐家汇');
  assert.ok(connection.gate && !connection.gate.startsWith('19号'));
}
const oneWay = { ...nearClosed, name: '19号口(仅进)', entry: true, exit: true };
const openFacilities = { stations: { '徐家汇': { gates: { 19: {
  name: '19号口', open: true, locations: [{ ...oneWay }],
} } } } };
const directionalRouter = new RaptorRouter(new MetroGraph({ ...graph.raw, accessibility: openFacilities,
  entrances: { '徐家汇': [oneWay] } }), network);
const standardProfile = { speed: 1.25, stairsPenalty: 0.28 };
assert.ok(directionalRouter.connectors(nearClosed, false, standardProfile, '徐家汇').size);
assert.equal(directionalRouter.connectors(nearClosed, true, standardProfile, '徐家汇').size, 0);

const wetland = poi('上海吴淞炮台湾国家湿地公园');
const wetlandRoute = accessibleRouter.plan(route('人民广场', '水产路', '2026-12-04T10:30', 'fast', { to: wetland })).plans[0];
assert.ok(wetlandRoute.legs.some((leg) => leg.kind === 'egress' && leg.station === '水产路' && leg.m < 3600 && leg.osm));
const observatory = poi('佘山国家森林公园-上海天文台');
const observatoryTrip = route('人民广场', '洞泾', '2026-12-04T10:30', 'fast', { to: observatory });
const observatoryRoute = accessibleRouter.plan(observatoryTrip).plans[0];
assert.ok(observatoryRoute.legs.some((leg) => leg.kind === 'egress' && leg.m > 3600 && leg.m < 5000 && leg.osm));
assert.ok(accessibleRouter.plan(route('人民广场', '洞泾', '2026-12-04T10:30', 'fast',
  { to: observatory, maxWalkM: 3000 })).plans.some((p) => p.walkM > 3000));

const terminal = poi('上海虹桥国际机场2号航站楼');
assert.equal(network.snap(terminal), null);
for (const [from, to, kind, endpoint] of [[station('人民广场'), terminal, 'egress', -1], [terminal, station('人民广场'), 'access', 0]]) {
  const plan = accessibleRouter.plan(route('人民广场', '虹桥2号航站楼', '2026-12-04T10:30', 'fast', { from, to })).plans[0];
  const connection = plan.legs.find((leg) => leg.kind === kind);
  assert.equal(connection.station, '虹桥2号航站楼');
  const door = terminal.approaches.find((approach) => approach.name === connection.placeAccess);
  assert.ok(connection.osm && door);
  assert.deepEqual(connection.geom.at(endpoint), [door.lon, door.lat]);
}
const accessibleTrip = route('徐家汇', '陆家嘴', '2026-12-01T09:30', 'care');
const accessiblePlans = accessibleRouter.plan(accessibleTrip).plans;
assert.ok(accessiblePlans[0].accessibility.uses.some((fact) => fact.action === 'access' && fact.gateLift));
assert.ok(accessiblePlans[0].accessibility.uses.some((fact) => fact.action === 'egress' && fact.toilet?.accessible));
assert.match(reasonForRoute(accessiblePlans[0], accessiblePlans, 'care'), /电梯.*厕所/);
assert.equal(accessibleRouter.plan({ ...accessibleTrip, accessibility: false }).plans[0].accessibility, undefined);
assert.equal(offlineIntent('从徐家汇到陆家嘴，要用轮椅', '2026-12-01T08:00').mode, 'care');

console.log('已验证 RAPTOR、步行和开放时段、跨站游览、模型地点检索和无障碍设施排序。');
