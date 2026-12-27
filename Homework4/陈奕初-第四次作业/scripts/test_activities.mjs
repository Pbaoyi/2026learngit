import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { gunzipSync } from 'node:zlib';
import { checkGoalTrip, GOAL_MAX_MINUTES, goalDestinationMinutes, goalPlans, goalPreferences, goalStopMinutes, meetupPlans } from '../app/src/core/activities.js';
import { MetroGraph } from '../app/src/core/graph.js';
import { RaptorRouter } from '../app/src/core/raptor.js';
import { attachHours, visitWindow, weeklyHours } from '../app/src/core/visits.js';
import { WalkingNetwork } from '../app/src/core/walking.js';

const data = (name) => readFileSync(new URL(`../data/${name}`, import.meta.url));
const json = (name) => JSON.parse(data(name + '.json'));
const raw = json('metro_graph');
const road = gunzipSync(data('walking.bin.gz'));
const walking = new WalkingNetwork(road.buffer.slice(road.byteOffset, road.byteOffset + road.byteLength), json('basemap').water);
const router = new RaptorRouter(new MetroGraph(raw), walking);
const pool = [...attachHours(json('poi'), json('visit_hours')), ...json('dining')].map((p) => ({ ...p, name: p.n }));
const station = (name) => ({ ...raw.stations[name], station: name });
const now = '2026-12-03T10:00';
const osmDining = pool.filter((p) => (p.c === 'food' || p.c === 'cafe') && p.openingHoursSource?.startsWith('OpenStreetMap'));
assert.ok(osmDining.some((p) => p.c === 'food') && osmDining.some((p) => p.c === 'cafe'));
assert.ok(osmDining.every((p) => weeklyHours(p.openingHours)));

const goal = goalPreferences('明天10:30逛历史建筑，午饭吃上海菜，下午逛商场，最晚15:30结束。全程最多四小时。', now);
assert.equal(goal.when, '2026-12-04T10:30');
assert.equal(goal.arriveBy, '2026-12-04T15:30');
assert.equal(goal.maxMinutes, 240);
assert.equal(goal.cuisine, '上海菜');
assert.equal(goal.meal, 'lunch');
assert.equal(goalPreferences('最晚下午五点到，额外不超过半小时', now).arriveBy, '2026-12-03T17:00');
assert.equal(goalPreferences('明天下午想喝咖啡', now).sightseeing, false);
assert.equal(goalPreferences('最多多花45分钟', now).extraMinutes, 45);
assert.equal(goalPreferences('全程不超过90分钟，额外不超过90分钟', now).maxMinutes, 90);
assert.equal(goalPreferences('额外不超过半小时', now).extraMinutes, 30);
assert.equal(goalPreferences('少走路，步行不超过1.5公里', now).maxWalkM, 1500);
assert.deepEqual(goalPreferences('午饭和晚饭都帮我安排', now).requestedMeals, ['lunch', 'dinner']);
assert.equal(goalPreferences('只有一个半小时', now).maxMinutes, 90);
assert.equal(goalPreferences('明天9:00到18:00玩一天', now).arriveBy, '2026-12-04T18:00');
for (const text of ['今天23:00从人民广场出发，明天01:00前结束',
  '2026-12-03 23:00从人民广场出发，2026-12-04 01:00前结束']) {
  const { when, arriveBy } = goalPreferences(text, now);
  assert.deepEqual([when, arriveBy], ['2026-12-03T23:00', '2026-12-04T01:00']);
}
const roundTrip = goalPreferences('下午两点从静安寺出发，六点前回这里', now);
assert.equal(roundTrip.arriveBy, '2026-12-03T18:00');
assert.equal(roundTrip.returnToStart, true);
assert.equal(goalStopMinutes('上海邮政博物馆停留四十五分钟', '上海邮政博物馆'), 45);
assert.equal(goalDestinationMinutes('到终点后停留四十五分钟', '上海邮政博物馆'), 45);
for (const duration of ['1小时30分钟', '一小时三十分钟', '一个半小时', '90分钟']) {
  assert.equal(goalDestinationMinutes('上海邮政博物馆参观' + duration, '上海邮政博物馆'), 90);
  assert.equal(goalPreferences('全程' + duration).maxMinutes, 90);
}
assert.throws(() => goalStopMinutes('上海邮政博物馆参观3小时1分钟', '上海邮政博物馆'), /180/);
const scopedLimits = goalPreferences('全程步行不超过1.5公里，换乘步行不超过200米，步行最多2公里');
assert.deepEqual([scopedLimits.maxWalkM, scopedLimits.maxTransferM], [1500, 200]);
const branches = json('dining').filter((p) => p.n === '麦当劳');
assert.ok(branches.length > 1 && branches.every((p) => p.locationHint?.includes('直线约')));
assert.equal(new Set(branches.map((p) => p.locationHint)).size, branches.length);
assert.equal(goalDestinationMinutes('终点是上海邮政博物馆，到馆后，参观45分钟', '上海邮政博物馆'), 45);
assert.equal(goalDestinationMinutes('终点是上海邮政博物馆，在馆内参观45分钟', '上海邮政博物馆'), 45);
assert.throws(() => goalDestinationMinutes('终点是上海邮政博物馆，停留4小时', '上海邮政博物馆'), /180 分钟/);
assert.deepEqual(visitWindow({ visitRanges: [[660, 840]] }, 650, 45, 5, 800), {
  start: 660, end: 705, verified: false,
});
assert.equal(visitWindow({ openingHours: '09:00-12:00', visitRanges: [[660, 840]] }, 690, 45, 5, 800), null);

const result = goalPlans(router, pool, { from: station('人民广场'), when: goal.when,
  arriveBy: goal.arriveBy, maxMinutes: goal.maxMinutes, preferences: goal });
assert.ok(result.plans.length >= 2);
assert.ok(result.plans.some(({ stops }) => ['sight', 'food', 'mall'].every((category) => stops.some((p) => p.c === category))));
assert.equal(pool.find((p) => p.name.includes('奔富·不凡空间'))?.mallCenter, false);
for (const { plan, stops } of result.plans) {
  assert.ok(plan.totalMin <= 240);
  assert.ok(stops.filter((p) => p.c === 'food').every((p) => p.cuisine === '上海菜'));
  assert.ok(stops.filter((p) => p.c === 'mall').every((p) => p.mallCenter));
  for (const meal of plan.legs.filter((leg) => leg.activity === '午餐')) {
    assert.ok(meal.visitStartClock >= 660 && meal.arriveClock <= 840);
  }
}

const wide = goalPreferences('明天9:00出发，18:00前结束，跨区逛三个景点，午餐吃上海菜', now);
const varied = goalPlans(router, pool, { from: station('人民广场'), when: wide.when, arriveBy: wide.arriveBy, preferences: wide });
assert.equal(varied.limit, 540);
assert.equal(varied.automaticLimit, false);
assert.ok(varied.plans.some(({ stops, plan, missing }) => !missing.length && plan.totalMin > 240
  && stops.filter((p) => p.c === 'sight').length === 3 && new Set(stops.map((p) => p.d).filter(Boolean)).size >= 2));
assert.ok(varied.plans.every(({ plan }) => plan.arriveClock <= 1080));

const short = goalPreferences('明天9:00出发，最多90分钟，就近看历史建筑', now);
const nearby = goalPlans(router, pool, { from: station('人民广场'), when: short.when, maxMinutes: short.maxMinutes, preferences: short });
assert.equal(nearby.limit, 90);
assert.ok(nearby.plans.length > 0 && nearby.plans.every(({ plan }) => plan.totalMin <= 90));
const distantStop = { ...pool.find((p) => p.name === '上海朱家角古镇旅游区-游艇码头'), stayMin: 35 };
assert.equal(distantStop.name, '上海朱家角古镇旅游区-游艇码头');
const efficientGoal = { from: station('人民广场'), to: station('南京东路'), when: '2026-12-04T10:30', maxMinutes: 360,
  preferences: goalPreferences('安排一个景点，别绕路', now) };
const trimmed = goalPlans(router, [distantStop], efficientGoal);
assert.ok(trimmed.plans.length && trimmed.plans.every(({ stops, plan }) => !stops.length && plan.totalMin < 25));
const requiredDetour = goalPlans(router, [distantStop], { ...efficientGoal,
  preferences: { ...efficientGoal.preferences, required: [distantStop] } });
assert.ok(requiredDetour.plans.some(({ stops }) => stops.some((place) => place.name === distantStop.name)));
const museum = { ...pool.find((p) => p.name === '上海邮政博物馆'), stayMin: 45 };
const returnSettings = { from: station('人民广场'), to: station('人民广场'), when: '2026-12-02T10:30',
  preferences: { scope: 'near', required: [museum] } };
const trial = checkGoalTrip(router, returnSettings, [museum]);
assert.ok(trial.feasible && trial.visits[0].hoursChecked && trial.totalMinutes < trial.limitMinutes, JSON.stringify(trial));
assert.ok(!checkGoalTrip(router, { ...returnSettings, maxMinutes: 30 }, [museum]).feasible);
const returned = goalPlans(router, pool, returnSettings);
assert.ok(returned.automaticLimit && returned.limit !== 240 && returned.plans.length);
assert.equal(returned.plans[0].to.name, returnSettings.from.name);
assert.equal(returned.plans[0].plan.visitMin, 45);
const throughMuseum = goalPlans(router, pool, { ...returnSettings, to: station('南京东路'), when: '2026-12-12T10:30',
  arriveBy: '2026-12-12T12:00', preferences: { required: [{ ...museum, stayMin: 35 }], avoidDetours: true } }).plans[0];
const museumStop = throughMuseum.plan.legs.findIndex((leg) => leg.type === 'stop');
assert.ok(museumStop > 0 && throughMuseum.plan.legs.slice(museumStop + 1).some((leg) => leg.type === 'ride'));
assert.equal(throughMuseum.plan.fare, 6);
const finalInstruction = '从人民广场出发，终点是上海邮政博物馆，到馆后参观45分钟，别绕路。';
const finalVisit = { from: station('人民广场'), to: museum, when: '2026-12-12T10:30', maxMinutes: 90,
  preferences: goalPreferences(finalInstruction, now), destinationStayMin: goalDestinationMinutes(finalInstruction, museum.name) };
const atMuseum = goalPlans(router, pool, finalVisit).plans[0];
assert.deepEqual(atMuseum.stops.map((place) => place.name), [museum.name]);
assert.equal(atMuseum.via.length, 0);
assert.equal(atMuseum.plan.visitMin, 45);
assert.ok(atMuseum.plan.legs.at(-1).destination && atMuseum.plan.legs.at(-1).hoursChecked);
const afterClosing = goalPlans(router, pool, { ...finalVisit, when: '2026-12-12T16:40' });
assert.equal(afterClosing.plans.length, 0);
assert.match(afterClosing.message, /上海邮政博物馆.*45 分钟/);
const toolFinalVisit = checkGoalTrip(router, { ...finalVisit, destinationStayMin: undefined }, [museum]);
assert.ok(toolFinalVisit.feasible && toolFinalVisit.visits[0]?.name === museum.name && toolFinalVisit.visits[0].hoursChecked);

const regionalNow = '2026-12-04T08:00';
const regional = goalPreferences('明天9:00出发，先游松江区再去青浦区，游览五处景点，午饭和晚饭，全程最多十四小时', regionalNow);
assert.deepEqual(regional.districts, ['松江区', '青浦区']);
assert.ok(regional.districtOrder && regional.maxMinutes > 720 && regional.maxMinutes <= GOAL_MAX_MINUTES);
const regionalResult = goalPlans(router, pool, { from: station('佘山'), when: regional.when, maxMinutes: regional.maxMinutes, preferences: regional });
assert.equal(regionalResult.limit, 840);
assert.ok(regionalResult.plans.length >= 2);
assert.ok(regionalResult.plans.every(({ plan, spanM, stops, missing }) => {
  const sights = stops.filter((p) => p.c === 'sight');
  const regions = [...new Set(sights.map((p) => p.d))];
  const lunch = plan.legs.find((leg) => leg.activity === '午餐');
  const dinner = plan.legs.find((leg) => leg.activity === '晚餐');
  return !missing.length && plan.totalMin >= 480 && plan.totalMin <= 840 && plan.visitMin >= 220 && spanM >= 10_000
    && sights.length === 5 && regions.join('、') === '松江区、青浦区'
    && lunch?.visitStartClock >= 660 && lunch.arriveClock <= 840 && dinner?.visitStartClock >= 1020 && dinner.arriveClock <= 1230;
}));
const nearbyCafe = goalPreferences('明天10:00出发，青浦区就近喝咖啡，最多两小时', regionalNow);
const cafePlans = goalPlans(router, pool, { when: nearbyCafe.when, maxMinutes: nearbyCafe.maxMinutes, preferences: nearbyCafe });
assert.ok(cafePlans.plans.length >= 2 && cafePlans.plans.every(({ from, stops, plan }) => from.name !== '人民广场'
  && stops.every((p) => p.d === '青浦区') && plan.totalMin <= 120));

const people = ['五角场', '莘庄', '静安寺'].map((place, i) => ({ name: `朋友 ${i + 1}`, from: station(place) }));
const meetings = meetupPlans(router, pool, { people, when: goal.when, category: 'cafe', objective: 'fair', maxMinutes: 65,
  arriveBy: '2026-12-04T11:20' });
assert.ok(meetings.length >= 2);
for (const [i, meeting] of meetings.entries()) {
  assert.equal(meeting.place.c, 'cafe');
  assert.equal(meeting.trips.length, people.length);
  assert.ok(meeting.time <= 680);
  assert.equal(meeting.max, Math.max(...meeting.trips.map(({ plan }) => plan.totalMin)));
  assert.ok(!i || meeting.max >= meetings[i - 1].max);
}
const north = ['顾村公园', '宝安公路', '刘行'].map((name) => ({ name, from: station(name) }));
const localMeetup = (objective) => meetupPlans(router, pool, { people: north, when: regionalNow, category: 'any', objective });
const leastTravel = localMeetup('total');
const fairest = localMeetup('fair');
assert.equal(leastTravel[0].place.d, '宝山区');
assert.ok(fairest[0].max < leastTravel[0].max && leastTravel[0].total < fairest[0].total);
assert.ok(fairest.some(({ place, total, missing }) => place.d === '宝山区' && total < fairest[0].total && !missing));
const tight = meetupPlans(router, pool, { people, when: goal.when, category: 'mall', objective: 'total', maxMinutes: 5,
  arriveBy: '2026-12-04T10:35' });
assert.ok(tight[0].trips.every(({ plan }) => plan));
assert.ok(tight[0].overBudget > 0 && tight[0].lateBy > 0);
const noPreference = meetupPlans(router, [], { people, when: goal.when, category: 'food', objective: 'none', maxMinutes: 65 });
assert.ok(noPreference[0].backup);
assert.equal(noPreference[0].place.c, 'metro');
assert.ok(noPreference[0].trips.every(({ plan }) => plan));
assert.equal(noPreference[0].overBudget, 0);
const fixed = { name: '地图选点', lon: 121.4764, lat: 31.2317 };
const fixedMeeting = meetupPlans(router, pool, { people, fixed, when: goal.when, category: 'cafe', objective: 'fair', maxMinutes: 70 });
assert.equal(fixedMeeting.length, 1);
assert.equal(fixedMeeting[0].place, fixed);
assert.ok(fixedMeeting[0].trips.every(({ plan }) => plan.legs.some((leg) => leg.osm && leg.kind === 'egress')));
const lateFixed = meetupPlans(router, pool, { people, fixed, when: goal.when, category: 'any', objective: 'total', maxMinutes: 5 });
assert.equal(lateFixed[0].place, fixed);
assert.ok(lateFixed[0].overBudget > 0 && lateFixed[0].trips.every(({ plan }) => plan));
const night = meetupPlans(router, [], { people, fixed, when: '2026-12-04T02:00', category: 'any', objective: 'none' });
assert.equal(night[0].rescheduled, '2026-12-04T06:30');
assert.ok(night[0].trips.every(({ plan }) => plan));
const closed = { ...fixed, openingHours: 'off' };
const closedMeeting = meetupPlans(router, [], { people, fixed: closed, when: goal.when, objective: 'fair' });
assert.ok(closedMeeting[0].openingUnavailable && closedMeeting[0].trips.every(({ plan }) => plan));
const unreachable = { name: '地图选点', lon: 121.6, lat: 31.4 };
const partial = meetupPlans(router, [], { people: [...people, { name: '朋友 4', from: unreachable }], fixed,
  when: goal.when, objective: 'none' });
assert.equal(partial[0].missing, 1);
assert.equal(partial[0].trips.at(-1).plan, null);
console.log('已验证多站行程、营业时段、用餐窗口和多人会合时间约束。');
