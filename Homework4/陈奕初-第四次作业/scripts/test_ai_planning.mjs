import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { createModelClient, offlineIntent } from '../app/src/core/llm.js';
import { goalPreferences, goalDestinationMinutes } from '../app/src/core/activities.js';
import { routingRequest } from '../app/src/core/planner.js';
import { fmtClock } from '../app/src/core/time.js';

const now = '2026-12-14T10:30';
const previous = { from: '人民广场', fromId: 'a', to: '上海邮政博物馆', toId: 'b',
  departAt: '2026-12-13T09:05', arriveBy: '2026-12-13T10:00' };
const edit = text => offlineIntent(text, now, previous);
for (const [words, expected] of [
  ['明早八点一刻', '2026-12-15T08:15'], ['明天上午八点十五分', '2026-12-15T08:15'],
  ['明天下午三点二十五', '2026-12-15T15:25'], ['明晚九时零五分', '2026-12-15T21:05'],
  ['下星期一八点三刻', '2026-12-21T08:45'], ['十二月二十日上午十一点半', '2026-12-20T11:30'],
  ['二〇二六年十二月十九号早上七点四十五分', '2026-12-19T07:45'],
  ['今晚八点钟', '2026-12-14T20:00'], ['中午十一点十分', '2026-12-14T11:10'],
]) {
  const input = words + '从人民广场到陆家嘴';
  const trip = offlineIntent(input, now);
  assert.deepEqual([trip.from, trip.to, trip.departAt], ['人民广场','陆家嘴',expected], input);
  assert.equal(goalPreferences(input, now).when, expected);
}
for (const [words, date] of [['改到后天','2026-12-16'], ['下周六','2026-12-26'], ['12月19日','2026-12-19'],
  ['2026-12-20','2026-12-20'], ['改成一月二日','2027-01-02']]) {
  const trip = edit(words);
  assert.deepEqual([trip.departAt, trip.arriveBy, trip.from, trip.to], [date + 'T09:05',undefined,undefined,undefined]);
}
assert.equal(edit('改到明天，保留最晚到达时间').arriveBy, '2026-12-15T10:00');
assert.equal(edit('改成明天九点一刻出发，十点半之前到').arriveBy, '2026-12-15T10:30');
assert.equal(edit('上午八点半出发').arriveBy, previous.arriveBy);
assert.equal(edit('取消最晚到达时间').arriveBy, undefined);
assert.equal(edit('取消最晚到达时间').to, undefined);
assert.equal(edit('到达时间改成十点一刻').arriveBy,'2026-12-13T10:15');
assert.throws(() => edit('改到2026年2月29日'), /日期无效/);
assert.throws(() => edit('二十五点半出发'), /时间无效/);
assert.equal(edit('明晚十一点出发，次日凌晨零点四十五分到').arriveBy, '2026-12-16T00:45');
const overnight = '明晚十一点出发，晚上十二点前到';
const zeroNight = '明晚十一点出发，晚上零点半前到';
assert.equal(edit(zeroNight).arriveBy, '2026-12-16T00:30');
assert.equal(edit('明晚零点半出发').departAt, '2026-12-16T00:30');
assert.equal(edit('明晚十一点出发，次日凌晨零点半前到').arriveBy, '2026-12-16T00:30');
assert.equal(edit('明天中午十二点半出发').departAt, '2026-12-15T12:30');
for (const phrase of ['把到达时间提前半小时', '提前半小时到达', '最晚抵达时间提前30分钟']) {
  const change = edit(phrase);
  assert.deepEqual([change.departAt, change.arriveBy, change.from, change.to],
    [previous.departAt, '2026-12-13T09:30', undefined, undefined], phrase);
}
assert.equal(edit('最晚到达时间推迟半小时').arriveBy, '2026-12-13T10:30');
const twoShifts = edit('出发推迟十分钟，最晚到达时间提前十五分钟');
assert.deepEqual([twoShifts.departAt, twoShifts.arriveBy], ['2026-12-13T09:15', '2026-12-13T09:45']);
const relativeEnd = offlineIntent('现在出发，半小时后到外滩', now);
assert.deepEqual([relativeEnd.departAt, relativeEnd.arriveBy, relativeEnd.to], [now, '2026-12-14T11:00', '外滩']);
assert.equal(offlineIntent('推迟半小时到达', now, {departAt: '2026-12-31T22:00',
  arriveBy: '2026-12-31T23:45'}).arriveBy, '2027-01-01T00:15');
assert.throws(() => offlineIntent('把到达时间提前半小时', now), /到达时间/);
const sequential = '从人民广场出发，先去上海邮政博物馆待一小时，再到外滩';
const ordered = offlineIntent(sequential, now);
assert.deepEqual([ordered.from, ordered.to, ordered.destinationStayMin], ['人民广场', '外滩', undefined]);
assert.deepEqual(ordered.via, [{ name: '上海邮政博物馆', stayMin: 60 }]);
assert.equal(offlineIntent(sequential + '停留20分钟', now).destinationStayMin, 20);
assert.equal(offlineIntent(sequential + '，停留20分钟', now).destinationStayMin, 20);
assert.equal(edit('先去上海邮政博物馆待一小时，再到外滩').from, undefined);
const followup = { ...previous, to: '外滩', via: ordered.via };
assert.equal(offlineIntent('把途经地停留时间改为30分钟', now, followup).via[0].stayMin, 30);
assert.equal(offlineIntent('把上海邮政博物馆停留时间改成半小时', now, followup).via[0].stayMin, 30);
assert.equal(offlineIntent('目的地不再停留', now, followup).destinationStayMin, 0);
const multiple = offlineIntent('从人民广场先去上海邮政博物馆待一小时，接着去南京东路停留15分钟，最后去外滩玩半小时', now);
assert.deepEqual(multiple.via.map(p => p.stayMin), [60, 15]);
assert.equal(multiple.destinationStayMin, 30);
assert.throws(() => offlineIntent('把途经地停留时间改为30分钟', now, multiple), /途经地名称/);
assert.equal(edit(overnight).departAt, '2026-12-15T23:00');
assert.equal(edit(overnight).arriveBy, '2026-12-16T00:00');
assert.equal(edit('明晚十一点出发，凌晨零点半到').arriveBy, '2026-12-16T00:30');
assert.equal(edit('明早九点出发，中午十二点前到').arriveBy, '2026-12-15T12:00');
assert.equal(edit('明晚十二点半出发').departAt, '2026-12-16T00:30');
assert.equal(edit('推迟半小时出发').departAt, '2026-12-13T09:35');
assert.equal(edit('提前一刻钟').departAt, '2026-12-13T08:50');
assert.equal(edit('一个半小时后出发').departAt, '2026-12-14T12:00');
assert.equal(edit('一个半小时后出发').arriveBy, undefined);
assert.equal(edit('现在出发').departAt, now);
assert.equal(edit('途经人民广场停留半小时后出发').departAt, previous.departAt);
assert.equal(goalPreferences('半小时后出发去人民广场', now).when, '2026-12-14T11:00');
const shifted = offlineIntent('推迟半小时出发', now, { departAt: '2026-12-31T23:45', arriveBy: '2027-01-01T00:10' });
assert.equal(shifted.departAt, '2027-01-01T00:15');
assert.equal(shifted.arriveBy, undefined);
assert.equal(offlineIntent('一个半小时后从人民广场到陆家嘴', '2026-12-31T23:10').departAt, '2027-01-01T00:40');
for (const [words, minutes] of [['玩一个半小时',90],['游玩一小时半',90],['逛半个小时',30],
  ['停留三刻钟',45],['参观一小时三十分',90],['游玩时长改为四十五分钟',45],
  ['待1.5小时',90],['停留一百二十分钟',120],['玩两个钟头',120]]) {
  const text = '从人民广场到上海邮政博物馆' + words;
  const intent = offlineIntent(text, now);
  assert.deepEqual([intent.to, intent.destinationStayMin], [previous.to, minutes], words);
  assert.equal(goalDestinationMinutes(text, previous.to), minutes);
  assert.equal(goalPreferences(text, now).maxMinutes, undefined);
  const via = edit('从人民广场途经上海邮政博物馆，' + words + '，再去陆家嘴');
  assert.deepEqual(via.via, [{ name: previous.to, stayMin: minutes }]);
  assert.equal(via.destinationStayMin, undefined);
}
assert.equal(edit('游玩时长改为一个半小时').destinationStayMin, 90);
assert.equal(edit('候车不超过十分钟').destinationStayMin, undefined);
assert.equal(edit('候车不超过十分钟').maxWait, 10);
assert.equal(edit('改到后天上午九点半，游玩一小时').destinationStayMin, 60);
assert.equal(edit('改到本周六，最晚到达时间不变').arriveBy, '2026-12-19T10:00');
assert.equal(edit('从人民广场到上海邮政博物馆，预计参观约一个小时').destinationStayMin, 60);

// Exercise the real route worker with local files. The only model is a scripted Chat Completions peer.
const data = name => readFileSync(new URL('../data/' + name, import.meta.url));
const json = name => JSON.parse(data(name + '.json'));
const raw = { ...json('metro_graph'), accessibility: json('accessibility') };
const station = { ...raw.stations[previous.from], station: previous.from, id: 'a' };
const museum = { ...json('poi').find(p => p.n === previous.to), name: previous.to, id: 'b',
  openingHours: 'We-Th, Sa-Su 09:00-17:00' };
const candidates = [station,museum].map(({id,name}) => ({id,name}));
let response;
globalThis.fetch = async path => {
  assert.ok(path.startsWith('/data/'));
  return new Response(data(path.slice(6)));
};
globalThis.self = { postMessage: message => { response = message; } };
await import('../app/src/route-worker.js');
async function worker(type, payload) {
  response = null;
  await self.onmessage({ data: { type, id: 1, ...payload } });
  assert.ok(response && !response.error, response?.error);
  return response.result;
}
await worker('init', {raw, pois: [], dining: [], water: json('basemap').water});
const request = intent => routingRequest({ from: station, to: museum, mode: 'commute', via: [],
  when: intent.departAt, arriveBy: intent.arriveBy, destinationStayMin: intent.destinationStayMin });
const model = handler => createModelClient(async (url, { body }) => {
  assert.equal(url, '/api/chat');
  const { messages } = JSON.parse(body);
  const reply = handler(JSON.parse(messages.at(-1).content), messages.length);
  return Response.json({ choices: [{ message: { content: JSON.stringify(reply) } }] });
});
const stale = model(() => ({ departAt: now, arriveBy: '2026-12-14T11:00', via: [{name:'南京东路', stayMin: 0}] }));
const bund = { ...json('poi').find(p => p.n === '外滩'), name: '外滩', id: 'c' };
const multi = { fromId: 'a', via: [{placeId: 'b', stayMin: 60}], toId: 'c', destinationStayMin: 0 };
const viaRequest = intent => routingRequest({ from: station, via: [{...museum, stayMin: intent.via[0].stayMin}],
  to: bund, mode: 'commute', when: '2026-12-16T09:30', destinationStayMin: intent.destinationStayMin });
let viaTrial;
const confirmed = await model((payload, count) => count === 2 ? {checkTrip: multi} : multi).plan({
  instruction: sequential, now, candidates: [...candidates, {name: bund.name, id: bund.id}],
}, {checkTrip: async draft => viaTrial = await worker('route-check', {request: viaRequest(draft)})});
assert.equal(viaTrial.options[0].visitMinutes, 60);
const viaResult = (await worker('route', {request: viaRequest(confirmed)})).plans[0];
assert.equal(viaResult.visitMin, 60);
assert.equal(viaResult.arriveClock, viaResult.destinationArrivalClock);
assert.equal(viaTrial.options[0].totalMinutes, Math.round(viaResult.totalMin));
const duplicate = await model(() => ({ ...multi, destinationStayMin: 60 })).plan({
  instruction: sequential, now, candidates: [...candidates, {name: bund.name, id: bund.id}],
});
assert.equal(duplicate.destinationStayMin, undefined);
assert.equal(duplicate.via[0].stayMin, 60);
for (const [instruction, departAt, arriveBy] of [
  [overnight, '2026-12-15T23:00', '2026-12-16T00:00'],
  [zeroNight, '2026-12-15T23:00', '2026-12-16T00:30'],
  ['把到达时间提前半小时', previous.departAt, '2026-12-13T09:30'],
  ['提前半小时到达', previous.departAt, '2026-12-13T09:30'],
  ['推迟半小时出发', '2026-12-13T09:35', previous.arriveBy],
  ['一个半小时后出发', '2026-12-14T12:00', undefined],
]) {
  const raw = instruction === overnight ? { departAt, arriveBy } : { departAt: previous.departAt, arriveBy: previous.arriveBy };
  let trial;
  const peer = model((payload, count) => {
    if (count === 2) {
      assert.deepEqual([payload.localTiming.departAt, payload.localTiming.arriveBy], [departAt, arriveBy]);
      return { checkTrip: raw };
    }
    return raw;
  });
  const result = await peer.plan({ instruction, now, previous, candidates }, {
    checkTrip: draft => { trial = request(draft); return { feasible: true }; },
  });
  assert.deepEqual([result.departAt, result.arriveBy], [departAt, arriveBy]);
  assert.deepEqual(trial, request(result));
  if (instruction === overnight) assert.equal(trial.deadline, 1440);
}
const priorWithVia = { ...previous, via: [{name:'南京东路', stayMin: 15}] };
const onlyStay = await stale.plan({ instruction: '游玩时长改为一小时半', now, previous: priorWithVia, candidates });
assert.deepEqual([onlyStay.departAt, onlyStay.arriveBy, onlyStay.destinationStayMin, onlyStay.via],
  [previous.departAt, previous.arriveBy, 90, undefined]);
const onlyDate = await stale.plan({ instruction: '改到明天', now, previous: priorWithVia, candidates });
assert.deepEqual([onlyDate.departAt, onlyDate.arriveBy, onlyDate.via], ['2026-12-15T09:05', undefined, undefined]);
const wrong = { fromId: 'a', toId: 'b', departAt: previous.departAt, arriveBy: previous.arriveBy, destinationStayMin: 5 };
let preview;
const client = model((payload, count) => {
  if (count === 2) {
    assert.equal(payload.localTiming.departAt, '2026-12-16T09:05');
    assert.equal(payload.localTiming.arriveBy, undefined);
    return { searchPlaces: [previous.to] };
  }
  if (count === 4) {
    assert.equal(payload.localPlaceResults[0].matches[0].id, 'b');
    return { checkTrip: wrong };
  }
  preview = payload.localTripResult;
  return wrong;
});
const instruction = '改到后天，目的地游玩一个半小时';
const final = await client.plan({ instruction, now, previous, candidates: [] }, {
  searchPlaces: () => [candidates[1]],
  checkTrip: intent => worker('route-check', { request: request(intent), transport: 'metro' }),
});
assert.equal(preview.feasible, true);
assert.equal(final.departAt, '2026-12-16T09:05');
assert.equal(final.arriveBy, undefined);
assert.equal(final.destinationStayMin, 90);
const trip = (await worker('route', { request: request(final) })).plans[0];
assert.equal(preview.options[0].arrivalTime, fmtClock(trip.destinationArrivalClock));
assert.equal(preview.options[0].visitMinutes, 90);
assert.equal(preview.options[0].totalMinutes, preview.options[0].travelMinutes + 90);
assert.ok(!JSON.stringify(preview).includes('geom'));
const closed = await worker('route-check', { request: request({ ...final, departAt: '2026-12-14T09:05' }) });
assert.equal(closed.feasible, false);
assert.deepEqual(closed.closedVisits, [previous.to]);
const combined = await worker('route-check', { request: request(final), transport: 'comprehensive' });
assert.ok(combined.feasible && combined.options.every(o => o.visitMinutes === 90));
const guide = await model((payload, count) => count === 2 ? { checkTrip: wrong } : wrong).guide({
  instruction: '周三上午九点一刻从人民广场到上海邮政博物馆参观一个半小时，十二点前结束',
  now, candidates, constraints: {},
}, { checkTrip: draft => {
  assert.deepEqual([draft.when,draft.arriveBy,draft.destinationStayMin],['2026-12-16T09:15','2026-12-16T12:00',90]);
  return { feasible: true };
} });
assert.deepEqual([guide.when,guide.arriveBy,guide.destinationStayMin],['2026-12-16T09:15','2026-12-16T12:00',90]);
console.log('已验证中文时间与时长、日期追问、模型查地点、本地地铁及综合试算、正式路线和开放时段。');
