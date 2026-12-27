import { haversine, pointSegDistDeg, walkingLimits } from './geo.js';
import { routingRequest } from './planner.js';
import { ACCESSIBILITY_INTENT, modeById, walkingSliders, walkingCost, computeWeights } from './prefs.js';
import { AVOID_DETOURS, practicalRoutes, quickestRoute, railBacktrackMeters, travelMinutes } from './route-efficiency.js';
import { fmtClock, normalizeTripText, nowDateTimeLocal, parseDateTimeLocal, parseTripSchedule } from './time.js';
import { metroMinutes } from './tour.js';
import { visitWindow } from './visits.js';

export const activityNames = {
  sight: '景点', mall: '商场', food: '餐厅', cafe: '咖啡厅', hotel: '酒店',
};
export const GOAL_MAX_MINUTES = 18 * 60;
export const GOAL_MAX_STOPS = 10;
export const goalDistricts = ['黄浦区', '徐汇区', '长宁区', '静安区', '普陀区', '虹口区', '杨浦区', '闵行区',
  '宝山区', '嘉定区', '浦东新区', '金山区', '松江区', '青浦区', '奉贤区', '崇明区'];
const outerDistricts = new Set(goalDistricts.slice(7).filter((name) => name !== '浦东新区'));
const downtown = { lon: 121.475, lat: 31.232 };
const mealWindows = {
  breakfast: { name: '早餐', ranges: [[420, 615]], preferred: 515 },
  lunch: { name: '午餐', ranges: [[660, 840]], preferred: 725 },
  dinner: { name: '晚餐', ranges: [[1020, 1230]], preferred: 1100 },
};
const distance = (a, b) => haversine(a.lon, a.lat, b.lon, b.lat);
const keyOf = (place) => JSON.stringify([place.name, place.lon, place.lat]);
const distinct = (places) => new Set(places.map(keyOf)).size === places.length;
const samePlace = (a, b) => Boolean(a && b && distance(a, b) < 2);
const suitableVenue = (place) => (place.c !== 'mall' || place.mallCenter !== false)
  && !/装修中|暂停营业|暂停开放|已关闭|已停业|已搬迁/.test(place.name)
  && (place.c !== 'sight' || !/售票处|售票点|公厕|停车场|休憩亭|喷水池|服务台|检票口/.test(place.name));
const geographicCell = (p, km = 4) => `${Math.floor(p.lon * 95 / km)},${Math.floor(p.lat * 111 / km)}`;
const outerArea = (p) => outerDistricts.has(p.d) || (p.d === '浦东新区' && distance(p, downtown) > 14_000);

export function goalDistrict(name) {
  return goalDistricts.find((district) => name === district || name === district.replace(/(?:新)?区$/, ''));
}

const interests = {
  heritage: /历史|建筑|旧址|红色|古镇|会址|名人|人文|遗址|故居|纪念馆|教堂|寺|道观|古宅/,
  museum: /博物馆|美术馆|展馆|看展|展览|科技馆|陈列馆|纪念馆/,
  park: /公园|散步|绿地|园林|遛娃|植物园/,
  view: /观景|江景|黄浦江|夜景|拍照|外滩|滨江|风景/,
  oldTown: /古镇|古城|老街|水乡|古村|传统村落/,
};
const cuisines = {
  上海菜: /上海菜|本帮菜|本帮|沪菜/,
  火锅店: /火锅/,
  '四川菜(川菜)': /川菜|四川菜/,
  清真菜馆: /清真/,
  日本料理: /日料|日本料理/,
  韩国料理: /韩餐|韩料|韩国料理/,
  '西餐厅(综合风味)': /西餐/,
  '广东菜(粤菜)': /粤菜|广东菜/,
};

const durationMinutes = (match) => match && Math.floor(Number(match[1]) * (match[2] === '小时' ? 60 : 1));

// Shared grammar for a named stop, a destination and a follow-up duration edit.
const visitDuration = /(?:停留|游览|游玩|逛逛?|参观|玩|待|呆|休息|看展?|停)(?:时长|时间|上|个)?\s*(?:改为|改成|调整为|设为|安排|为|是|:)?\s*(?:大约|约|大概)?\s*(\d+(?:\.\d+)?)\s*(小时|分钟)/;

export function splitPlaceStay(fragment) {
  const text = normalizeTripText(fragment).trim();
  const match = visitDuration.exec(text);
  const name = match ? text.slice(0, match.index).replace(/(?:并|想|要|打算|准备|计划|预计|到馆后|到达后|,|\s)+$/, '') : text;
  const stayMin = durationMinutes(match) ?? undefined;
  if (stayMin > 180) throw new Error('单次停留最多支持 180 分钟。请缩短停留或分开规划。');
  return { name, stayMin };
}

export function goalStopMinutes(text, name) {
  const fragments = text.normalize('NFKC').split(name.normalize('NFKC')).slice(1);
  const visitContext = /^\s*(?:[,。]\s*)?(?:(?:到(?:馆|店|景区|达|那里|那儿|了)?|抵达)(?:之)?后|在(?:馆内|店内|景区内|当地|那里|那儿|这里)|那里|这里|内|后)?\s*(?:,\s*)?/;
  const stayPattern = new RegExp('^(?:并|想|要|打算|准备|计划|预计)?\\s*' + visitDuration.source);
  for (const fragment of fragments) {
    const stay = durationMinutes(stayPattern.exec(normalizeTripText(fragment).replace(visitContext, '')));
    if (stay == null) continue;
    if (stay > 180) throw new Error('「' + name + '」单次停留最多支持 180 分钟。请缩短停留或分开规划。');
    return stay;
  }
}

export function goalDestinationMinutes(text, name) {
  return goalStopMinutes(text, name) ?? goalStopMinutes(text, '终点') ?? goalStopMinutes(text, '目的地')
    ?? goalStopMinutes('目的地' + text.trim(), '目的地');
}

export function goalPreferences(text, now = nowDateTimeLocal()) {
  text = normalizeTripText(text);
  const { departAt, arriveBy, dateHint, remaining } = parseTripSchedule(text, now, true);
  const fullDay = /一整天|整天|全天|(?:玩|逛|有空|安排)(?:上)?一天|一日游/.test(text);
  const halfDay = /半天|半日/.test(text);
  const defaultHour = fullDay ? '09:00' : /今晚|明晚|晚上|晚饭|晚餐|夜景/.test(remaining) && !/午饭|午餐|半天/.test(remaining) ? '16:00'
    : /下午/.test(remaining) && !/上午|早上/.test(remaining) ? '13:30' : /早餐|早饭|明早/.test(remaining) ? '08:00' : '10:30';
  const when = departAt ?? (dateHint || fullDay || /晚上|下午|上午|早上|晚餐|晚饭|夜景|早餐|早饭/.test(remaining)
    ? (dateHint || now.slice(0, 10)) + 'T' + defaultHour : undefined);
  const detour = /(?:最多|不超过|可)?\s*(?:多花|多用|额外(?:用时|时间)?|绕路)\s*(?:最多|不超过|不多于)?\s*(\d+(?:\.\d+)?)\s*(小时|分钟)/.exec(text);
  const durationText = (detour ? text.replace(detour[0], '') : text)
    .replace(new RegExp(visitDuration.source, 'g'), (phrase, hours, unit, start, input) => {
      if (start === 0 && /^(?:玩|逛)/.test(phrase)) return phrase;
      return /(?:全程|总共|一共)$/.test(input.slice(0, start)) ? hours + unit : '';
    });
  const max = /(?:总共|一共|全程|最多|不超过|只有|控制在|用时|有空|有)\s*(?:约|大概)?\s*(\d+(?:\.\d+)?)\s*(小时|分钟)/.exec(durationText)
    || /(?:^|[，。；,;\s]|^逛|^玩)\s*(\d+(?:\.\d+)?)\s*(小时|分钟)\s*(?:左右|的行程|的时间|空闲|$)/.exec(durationText);
  const requestedMeals = [
    /早饭|早餐/.test(text) && 'breakfast',
    /午饭|午餐|中饭|中餐/.test(text) && 'lunch',
    /晚饭|晚餐|晚点吃/.test(text) && 'dinner',
  ].filter(Boolean);
  const meal = /不用安排.{0,3}(饭|餐)|不安排.{0,3}(饭|餐)|这趟不吃饭/.test(text) ? 'none'
    : requestedMeals.length === 1 ? requestedMeals[0] : 'auto';
  const themes = Object.keys(interests).filter((theme) => interests[theme].test(text));
  const specificActivity = /咖啡|商场|购物|逛街|吃饭|美食|餐厅|酒店|午饭|晚饭|午餐|晚餐/.test(text);
  const sightCount = /(?<!\d)(10|[1-9])\s*(?:处|个|座)\s*(?:景点|博物馆|美术馆|公园|古镇|历史建筑)/.exec(text);
  const areaText = text.replace(/(?:从|由)[^，。；,;\n]{1,18}?(?:出发|开始)/g, '')
    .replace(/(?:终点(?:是|在)?|最后(?:要)?(?:到|回到?|返回))[^，。；,;\n]*/g, '');
  const districts = [...new Set([...areaText.matchAll(/浦东新区|(?:黄浦|徐汇|长宁|静安|普陀|虹口|杨浦|闵行|宝山|嘉定|浦东|金山|松江|青浦|奉贤|崇明)区|(?:黄浦|徐汇|长宁|静安|普陀|虹口|杨浦|闵行|宝山|嘉定|浦东|金山|松江|青浦|奉贤|崇明)(?=和|与|、|及|到|再|[，。；,;]|逛|游|玩|一日|地区|$)/g)]
    .map(([name]) => goalDistrict(name)).filter(Boolean))];
  return {
    when, whenExplicit: Boolean(departAt), arriveBy,
    maxMinutes: durationMinutes(max) ?? undefined,
    extraMinutes: durationMinutes(detour) ?? undefined,
    themes, districts,
    districtOrder: districts.length > 1 && /先|再|依次|然后/.test(areaText),
    suburbs: /郊区|远郊|郊野|市区之外|远离市中心|避开市中心|不要.{0,5}市中心|别去市中心/.test(areaText),
    fullDay, halfDay,
    sightCount: sightCount ? Number(sightCount[1]) : /多(?:逛|看)(?:几个|几处)|串联|多去几个/.test(text) ? 3 : undefined,
    scope: /在附近|只在.{0,6}附近|就近|同一区|别跑太远|不跑太远|尽量不绕/.test(text) ? 'near'
      : /跨区|全市|跨度(?:更|较)?大|远一点|远一些|不怕远|不同区|东西两岸|浦东.{0,8}浦西|浦西.{0,8}浦东/.test(text) ? 'wide' : undefined,
    pace: /慢慢|悠闲|轻松|不赶|慢节奏/.test(text) ? 'relaxed' : /紧凑|多逛|多跑|尽可能多/.test(text) ? 'packed' : undefined,
    returnToStart: /回到起点|回起点|原路返回|回出发地|返回出发地|往返|回到原处|回原处|回这里|回到这里/.test(text),
    meal, requestedMeals: meal === 'none' ? [] : requestedMeals,
    mealRequested: meal !== 'none' && /早饭|早餐|午饭|午餐|晚饭|晚餐|吃|美食|餐厅|小吃/.test(text),
    lessWalking: /少走|少步行|尽量不走路|不想走远/.test(text),
    ...walkingLimits(text),
    cuisine: Object.keys(cuisines).find((style) => cuisines[style].test(text)),
    shopping: /商场|购物|逛街/.test(text),
    coffee: /咖啡|咖啡厅|咖啡店/.test(text),
    hotel: /住宿|住一晚|过夜|住.{0,5}酒店|酒店|宾馆|入住/.test(text) && !/不住|无需住宿|不订酒店/.test(text),
    sightseeing: !/只吃|只逛商场|只喝咖啡|不看景点|不安排景点/.test(text)
      && (!AVOID_DETOURS.test(text) || /逛|景点|游览|旅游|游玩|博物馆|公园|古镇|美术馆|展览|历史建筑/.test(text))
      && (!specificActivity || themes.length > 0 || /逛逛|景点|游览|旅游|游玩/.test(text)),
    accessibility: ACCESSIBILITY_INTENT.test(text),
    avoidDetours: AVOID_DETOURS.test(text),
  };
}

const sliders = (mode) => modeById(mode).sliders;

function timedRequest(from, to, when, mode, via = [], extra = {}) {
  return routingRequest({ from, to, when, mode, sliders: sliders(mode), via, ...extra });
}

function quickest(router, request) {
  return quickestRoute(router.plan(request).all);
}

function meetupRoute(router, request, usable, strict) {
  if (!router.combined) return quickest(router, strict ? request : { ...request, deadline: undefined });
  const weights = { ...request.weights, walk: Math.max(request.weights.walk, .45) };
  // A longer walking approach can become viable after the cycling replacement.
  const { all } = router.plan({ ...request, deadline: undefined, weights });
  const onTime = all.filter(usable);
  const fastest = quickestRoute(onTime);
  if (!fastest) return strict ? null : quickestRoute(all);
  const margin = Math.max(7, Math.min(12, fastest.totalMin * .22));
  const comparable = onTime.filter((plan) => plan.totalMin <= fastest.totalMin + margin);
  const cost = (plan) => {
    const groundWalk = plan.legs.filter((leg) => leg.type === 'walk' || leg.street || leg.exit)
      .reduce((sum, leg) => sum + leg.m, 0);
    const bike = plan.bikeM ?? 0;
    const accessCost = request.accessibility
      ? (plan.accessibility?.uses.reduce((sum, item) => sum + item.penalty, 0) ?? 0) * .25 + (plan.busAccessUnknown ? 4 : 0) : 0;
    return plan.totalMin + groundWalk / 130 + bike / 190 + (bike ? 2 : 0) + (plan.fare ?? 0) * .45
      + plan.transfers * .7 + Math.min(6, (plan.referenceBuses ?? 0) * 3) + accessCost;
  };
  return comparable.reduce((best, plan) => cost(plan) < cost(best) ? plan : best);
}

function spacedPlaces(options, count, spacing) {
  const result = [];
  for (const place of options) {
    if (result.some((other) => other.name === place.name || distance(other, place) < spacing)) continue;
    result.push(place);
    if (result.length === count) break;
  }
  return result;
}

function railApproaches(stations) {
  const cache = new Map();
  return (place) => {
    const key = `${place.lon},${place.lat}`;
    if (!cache.has(key)) {
      const nearest = [];
      for (const station of stations) {
        const squared = ((station.lon - place.lon) * 95_000) ** 2 + ((station.lat - place.lat) * 111_000) ** 2;
        if (nearest.length === 3 && squared >= nearest.at(-1).squared) continue;
        nearest.push({ station, squared });
        nearest.sort((a, b) => a.squared - b.squared);
        if (nearest.length > 3) nearest.pop();
      }
      cache.set(key, nearest.map(({ station, squared }) => ({ station, meters: Math.sqrt(squared) })));
    }
    return cache.get(key);
  };
}

const accessProfile = { speed: 1.25, stairsPenalty: .28 };

function reachByStation(router, point, reverse = false) {
  const result = new Map();
  for (const [id, minutes] of metroMinutes(router, point, reverse, accessProfile)) {
    const name = router.graph.nodes.get(id).st;
    result.set(name, Math.min(minutes, result.get(name) ?? Infinity));
  }
  return result;
}

function estimatedAccess(endpoint, place, approaches, reach) {
  const walk = distance(endpoint, place);
  return Math.min(walk <= 3200 ? walk / 62 : Infinity, ...approaches(place)
    .filter(({ meters }) => meters <= 4900)
    .map(({ station, meters }) => (reach.get(station.name) ?? Infinity) + meters / 62 + 3));
}

function gapToRoute(place, geometry) {
  let best = Infinity;
  for (let i = 1; i < geometry.length; i++) {
    best = Math.min(best, pointSegDistDeg(place.lon, place.lat, ...geometry[i - 1], ...geometry[i]));
  }
  return best;
}

function stop(place, activity, minutes, meal) {
  return { ...place, stayMin: minutes, visitMin: minutes, activity, visitRanges: meal?.ranges };
}

function goalStop(place, pace, meal) {
  const [label, standard] = {
    sight: ['游览', place.visitMin ?? 35], mall: ['逛商场', 40], cafe: ['喝咖啡', 35],
    food: ['用餐', place.visitMin ?? 45], hotel: ['住宿候选', 20],
  }[place.c] ?? ['停留', 30];
  const factor = pace === 'relaxed' && place.c === 'sight' ? 1.35 : 1;
  return stop(place, meal?.name || label, place.stayMin ?? Math.min(180, Math.round(standard * factor)), meal);
}

function estimatedMotion(a, b) {
  const meters = distance(a, b);
  return Math.min(meters / 63, 8 + meters / 460);
}

function goalMotionEstimate(router, approaches) {
  const stationTimes = new Map();
  const costs = new Map();
  return (from, to) => {
    const key = `${from.lon},${from.lat}>${to.lon},${to.lat}`;
    if (costs.has(key)) return costs.get(key);
    const meters = distance(from, to);
    let estimate = meters <= 3000 ? meters / 60 : Infinity;
    const source = approaches(from).slice(0, 2);
    const target = approaches(to).slice(0, 2);
    if (meters >= 900) for (const { station, meters: walk } of source) {
      if (!stationTimes.has(station)) stationTimes.set(station, reachByStation(router, { ...station, station: station.name }));
      const times = stationTimes.get(station);
      for (const access of target) {
        const time = times.get(access.station.name) ?? Infinity;
        estimate = Math.min(estimate, time + (walk + access.meters) / 62 + 4);
      }
    }
    if (!Number.isFinite(estimate)) estimate = estimatedMotion(from, to) + 35;
    costs.set(key, estimate);
    return estimate;
  };
}

function estimateOrder(stops, from, to, window, motionEstimate) {
  const { start, end, dow } = window;
  let previous = from;
  let clock = start;
  let visit = 0;
  let motion = 0;
  let wait = 0;
  let conflicts = 0;
  for (const place of stops) {
    const transit = motionEstimate(previous, place);
    clock += transit;
    motion += transit;
    const hours = visitWindow(place, clock, place.stayMin, dow, end + 45);
    if (hours) {
      wait += hours.start - clock;
      clock = hours.end;
    } else {
      clock += place.stayMin;
      conflicts++;
    }
    visit += place.stayMin;
    previous = place;
  }
  const finalLeg = to ? motionEstimate(previous, to) : 0;
  return { visit, motion: motion + finalLeg, wait, conflicts, elapsed: clock + finalLeg - start };
}

function goalMealSlots(prefs, { start, end, limit }) {
  if (prefs.meal === 'none') return [];
  const requested = prefs.requestedMeals ?? [];
  const slots = Object.entries(mealWindows).flatMap(([id, meal]) => {
    const explicit = requested.includes(id) || prefs.meal === id;
    const automatic = !requested.length && !mealWindows[prefs.meal] && (prefs.mealRequested
      || prefs.sightseeing && (prefs.fullDay || limit >= 435) && id !== 'breakfast');
    if (!explicit && !automatic) return [];
    for (let day = Math.floor(start / 1440); day <= Math.floor(end / 1440); day++) {
      const offset = day * 1440;
      const stretch = meal.ranges.some(([a, b]) => Math.max(start, a + offset) + 35 <= Math.min(end, b + offset));
      if (stretch) return [{ ...meal, id, explicit, target: offset + meal.preferred }];
    }
    return [];
  }).sort((a, b) => a.target - b.target);
  return !slots.length && !requested.length && !mealWindows[prefs.meal] && prefs.mealRequested
    ? [{ name: '用餐', target: start + Math.min(90, limit / 2) }] : slots;
}

function suggestedGoalMinutes(prefs) {
  if (prefs.fullDay) return 720;
  if (prefs.halfDay) return 270;
  const visits = Math.max(prefs.sightCount ?? Number(Boolean(prefs.sightseeing)),
    prefs.required?.filter((place) => place.c === 'sight').length ?? 0);
  const meals = Math.max(prefs.requestedMeals?.length ?? 0, Number(Boolean(prefs.mealRequested)));
  return Math.max(100, 55 + visits * 85 + meals * 65 + Number(Boolean(prefs.shopping)) * 55
    + Number(Boolean(prefs.coffee)) * 45 + Number(Boolean(prefs.hotel)) * 55
    + (prefs.scope === 'wide' ? 110 : 0) + Math.max(0, (prefs.districts?.length ?? 0) - 1) * 50);
}

function goalWindow(router, settings) {
  const { from, to, when, arriveBy, maxMinutes, extraMinutes, destinationStayMin, preferences } = settings;
  const departure = parseDateTimeLocal(when);
  const start = departure?.min;
  if (!Number.isFinite(start) || (maxMinutes != null && !(maxMinutes > 0 && maxMinutes <= GOAL_MAX_MINUTES))) {
    throw new Error(`请填写有效的出发时间。全程上限需在 1–${GOAL_MAX_MINUTES} 分钟内。`);
  }
  const direct = to && !samePlace(from, to)
    ? quickest(router, timedRequest(from, to, when, preferences.accessibility ? 'care' : 'fast', [], { sliders: walkingSliders(preferences) })) : null;
  if (to && extraMinutes != null && !direct && !samePlace(from, to)) {
    return { message: '当前条件下无法计算直达基准。可调整出发时间、起终点或额外用时限制。' };
  }
  const baseline = to ? direct?.totalMin ?? 0 : null;
  const deadline = arriveBy && parseDateTimeLocal(arriveBy);
  const until = deadline ? (deadline.dateObj - departure.dateObj) / 60_000 : Infinity;
  if (arriveBy && (!deadline || until <= 0)) throw new Error('最晚结束时间需要晚于出发时间。');
  const detourLimit = baseline != null && extraMinutes != null ? baseline + extraMinutes : Infinity;
  const automaticLimit = maxMinutes == null && until === Infinity && detourLimit === Infinity;
  const visitBudget = destinationStayMin > 0 ? (baseline ?? 0) + destinationStayMin + 30 : 0;
  const limit = Math.min(GOAL_MAX_MINUTES, maxMinutes ?? Infinity, until, detourLimit,
    automaticLimit ? Math.max(visitBudget, suggestedGoalMinutes(preferences)) : Infinity);
  return { start, end: start + limit, dow: departure.dow, direct, baseline, limit, automaticLimit };
}

function routeGoalStops(router, { from, to, when, destinationStayMin, preferences }, stops, end) {
  const finalStop = to && destinationStayMin > 0 ? goalStop({ ...to, stayMin: destinationStayMin }, preferences.pace) : null;
  const destination = finalStop || to || stops.at(-1);
  const via = to ? stops : stops.slice(0, -1);
  const request = timedRequest(from, destination, when, preferences.accessibility ? 'care' : 'tour', via, {
    destinationStayMin: finalStop || !to ? destination.stayMin : 0,
    sliders: walkingSliders(preferences), avoidDetours: preferences.avoidDetours,
  });
  const { all, diagnostics } = router.plan({ ...request, deadline: end, finishDeadline: end });
  const routeCost = (option) => preferences.accessibility ? option.userCost
    : option.totalMin + option.venueWaitMin * .5 + walkingCost(option.walkM, option.transferM, request.weights)
      + railBacktrackMeters(option) / 1100;
  const plan = practicalRoutes(all, request).reduce((best, option) => !best || routeCost(option) < routeCost(best) ? option : best, null);
  return { plan, to: destination, via, finalStop, diagnostics };
}

export function checkGoalTrip(router, settings, places, pool = []) {
  if (!settings.to && !places.length) return { feasible: false, message: '请提供终点或至少一个要试算的活动地点。' };
  const from = settings.from || goalOrigins(router, pool, { ...settings, preferences: { ...settings.preferences, required: places } })[0];
  if (!from) return { feasible: false, message: '指定片区没有找到可用的出发站。' };
  settings = { ...settings, from, to: settings.to || (settings.preferences.returnToStart ? from : undefined) };
  const final = places.find((p) => samePlace(p, settings.to));
  if (final) settings.destinationStayMin ??= final.stayMin ?? final.visitMin ?? 35;
  const stops = places.filter((p) => !samePlace(p, settings.to))
    .map((p) => stop(p, activityNames[p.c] ?? '停留', p.stayMin ?? p.visitMin ?? 35));
  try {
    const { end, limit, message } = goalWindow(router, settings);
    if (message) return { feasible: false, message };
    const { plan, diagnostics } = routeGoalStops(router, settings, stops, end);
    if (!plan) return { feasible: false, limitMinutes: Math.round(limit), closedVisits: diagnostics.closedVisits,
      message: '本地路网未找到满足当前时间和开放时段的路线。' };
    return { feasible: true, from: from.name, limitMinutes: Math.round(limit), totalMinutes: Math.ceil(plan.totalMin),
      travelMinutes: Math.round(travelMinutes(plan)), arrivalTime: fmtClock(plan.destinationArrivalClock),
      walkingMeters: Math.round(plan.walkM), estimatedFare: plan.fare, endTime: fmtClock(plan.arriveClock),
      visits: plan.legs.filter((leg) => leg.type === 'stop').map((leg) => ({ name: leg.from,
        start: fmtClock(leg.visitStartClock), end: fmtClock(leg.arriveClock), hoursChecked: leg.hoursChecked })) };
  } catch (error) {
    return { feasible: false, message: error.message };
  }
}

function preferredKind(preferences) {
  return preferences.sightseeing || preferences.sightCount ? 'sight'
    : preferences.shopping ? 'mall' : preferences.coffee ? 'cafe'
      : preferences.mealRequested ? 'food' : preferences.hotel ? 'hotel' : 'sight';
}

export function goalOrigins(router, pool, { to, preferences }, approaches = railApproaches(router.graph.stationList)) {
  const first = preferences.required?.[0];
  const districts = preferences.originDistrict ? [preferences.originDistrict] : preferences.districts ?? [];
  const stationsAt = (point) => approaches(point).map(({ station }) => ({ ...station, station: station.name }));
  if (first && !preferences.originDistrict) return stationsAt(first).slice(0, 2);
  if (to && !districts.length && !preferences.suburbs) return stationsAt(to).slice(0, 2);
  const scoped = pool.filter((p) => suitableVenue(p) && (districts.length ? p.d === districts[0]
    : !preferences.suburbs || outerArea(p)));
  const kind = preferredKind(preferences);
  const relevant = scoped.filter((p) => p.c === kind);
  const bestByStation = new Map();
  for (const place of relevant.length ? relevant : scoped) {
    const access = approaches(place)[0];
    if (!access || access.meters > 1800) continue;
    const { station, meters } = access;
    const thematic = (preferences.themes ?? []).some((theme) => interests[theme]?.test(place.name));
    const quality = (place.s ?? 65) / 10 + Number(thematic) * 4 + Number(Boolean(place.openingHours)) * 2 - meters / 220;
    const old = bestByStation.get(station.name);
    if (!old || quality > old.quality) bestByStation.set(station.name, { station, quality });
  }
  const ranked = [...bestByStation.values()].sort((a, b) => b.quality - a.quality).map(({ station }) => station);
  const outer = !districts.length && !preferences.suburbs && ranked.find((station) => distance(station, downtown) >= 19_000);
  const diverse = spacedPlaces(outer ? [ranked[0], outer, ...ranked] : ranked, 3, districts.length ? 2400 : 13_000);
  return (diverse.length ? diverse : districts.length || preferences.suburbs ? [] : router.graph.stationList.slice(0, 1))
    .map((station) => ({ ...station, station: station.name }));
}

function goalSpan(stops) {
  return Math.max(0, ...stops.flatMap((p, i) => stops.slice(0, i).map((other) => distance(p, other))));
}

function retreatMeters(stops, from, to) {
  if (samePlace(from, to)) return 0;
  const span = to ? distance(from, to) : 0;
  const progress = stops.map((p) => to ? (distance(from, p) + span - distance(p, to)) / 2 : distance(from, p));
  return progress.reduce((sum, meters, i) => sum + Math.max(0, (progress[i - 1] ?? 0) - meters - 1500), 0);
}

function venueGroup(place) {
  const main = place.name.split(/[-—－]/, 1)[0];
  return /公园|古镇|博物馆|景区|植物园/.test(main) ? main : place.name;
}

function itineraryKey(stops) {
  return JSON.stringify(stops.map((p) => [keyOf(p), p.activity, p.stayMin]));
}

function selectGoalOptions(options) {
  const ranked = options.toSorted((a, b) => a.rank - b.rank);
  if (!ranked.length) return [];
  const minMissing = Math.min(...ranked.map((item) => item.missing.length));
  const eligible = ranked.filter((item) => item.missing.length === minMissing);
  const chosen = [];
  const activitiesOf = (option) => option.stops.some((p) => p.c !== 'food') ? option.stops.filter((p) => p.c !== 'food') : option.stops;
  const similarity = (a, b) => {
    if (!a.stops.length || !b.stops.length) return samePlace(a.from, b.from) ? 28 : 0;
    const shared = activitiesOf(a).filter((place) => activitiesOf(b).some((other) => place.c === other.c
      && (venueGroup(place) === venueGroup(other) || distance(place, other) < 450))).length;
    const sharedAreas = a.areas.filter((area) => b.areas.includes(area)).length;
    return (shared * 27 + sharedAreas * 18) / Math.max(a.stops.length, b.stops.length)
      + (a.areas[0] === b.areas[0] ? 8 : 0);
  };
  while (eligible.length && chosen.length < 4) {
    const cost = (option) => option.rank + Math.max(0, ...chosen.map((old) => similarity(option, old)));
    const endToEnd = chosen.length === 1 ? eligible.filter((p) => p.spanM >= Math.max(10_000, chosen[0].spanM * 1.55)
      && p.rank <= chosen[0].rank + 65 && p.plan.visitMin >= chosen[0].plan.visitMin * .65) : [];
    const best = (endToEnd.length ? endToEnd : eligible).reduce((a, b) => cost(a) <= cost(b) ? a : b);
    chosen.push(best);
    const names = new Set(activitiesOf(best).map(venueGroup));
    for (let i = eligible.length - 1; i >= 0; i--) {
      const alternative = eligible[i];
      const activities = activitiesOf(alternative);
      if (alternative === best || (names.size && activities.length === names.size
        && activities.every((p) => names.has(venueGroup(p))))) eligible.splice(i, 1);
    }
  }
  return chosen;
}

function searchGoal(router, pool, settings, approaches, motionEstimate, maxChecks) {
  const { from, to, destinationStayMin, preferences: prefs } = settings;
  const walkWeights = computeWeights('commute', { ...sliders('commute'), ...walkingSliders(prefs) });
  const window = goalWindow(router, settings);
  const { start, end, limit, automaticLimit, direct, baseline, message } = window;
  if (message) return { plans: [], message };
  const districts = prefs.districts ?? [];
  const destinationVisit = to && destinationStayMin > 0 ? to : null;
  const required = (prefs.required ?? []).filter((p) => !samePlace(p, from) && !samePlace(p, to));
  const compact = prefs.scope === 'near';
  const wide = !compact && (prefs.scope === 'wide' || districts.length > 1 || limit >= 360);
  const relaxed = prefs.pace === 'relaxed';
  const spanAim = wide ? Math.min(38_000, Math.max(6500, (limit - 105) * (prefs.scope === 'wide' ? 78 : 48))) : 0;
  const desired = limit >= 330 && (prefs.sightseeing || prefs.sightCount >= 3)
    ? Math.min(790, limit * (prefs.halfDay ? .75 : .82)) : 0;
  const sightCount = prefs.sightCount ?? (prefs.sightseeing
    ? Math.min(relaxed ? 5 : 8, Math.max(districts.length, 1 + Math.floor(Math.max(0, limit - 120) / (relaxed ? 125 : 88)))) : 0);
  const mediumSightCount = Math.min(sightCount, Math.max(3, districts.length, Math.floor(limit / 130)));
  const activityTargets = [['sight', sightCount, '景点'], ['mall', +Boolean(prefs.shopping), '商场'],
    ['cafe', +Boolean(prefs.coffee), '咖啡'], ['hotel', +Boolean(prefs.hotel), '住宿']];
  const needs = activityTargets.map(([kind, target]) => [kind, Math.max(0, target - Number(destinationVisit?.c === kind))]);
  const mealSlots = goalMealSlots(prefs, window);
  const explicitMeals = new Set(prefs.requestedMeals ?? []);
  if (mealWindows[prefs.meal]) explicitMeals.add(prefs.meal);
  const fromReach = reachByStation(router, from);
  const toReach = to && reachByStation(router, to, true);
  const fromBus = router.busReach?.(from, false);
  const toBus = to && router.busReach?.(to, true);
  const starts = new Map();
  const travel = (p) => {
    if (!starts.has(p)) {
      const there = Math.min(estimatedAccess(from, p, approaches, fromReach), fromBus?.(p) ?? Infinity);
      const back = to ? Math.min(estimatedAccess(to, p, approaches, toReach), toBus?.(p) ?? Infinity) : 0;
      starts.set(p, { there, total: there + back });
    }
    return starts.get(p);
  };
  const directGeometry = direct?.geom?.length > 1 ? direct.geom : to ? [[from.lon, from.lat], [to.lon, to.lat]] : [];
  const local = (p) => directGeometry.length > 1
    ? gapToRoute(p, directGeometry) <= 4500 && travel(p).total <= (baseline ?? estimatedMotion(from, to)) + 45
    : distance(from, p) <= 4500;
  const selectable = pool.filter((p) => suitableVenue(p) && !samePlace(p, from) && !samePlace(p, to)
    && !required.some((r) => samePlace(r, p)) && (!compact || local(p)) && travel(p).total <= limit - 15);
  const placesByKind = Object.groupBy(selectable, (p) => p.c);
  const mainKind = preferredKind(prefs);
  const inArea = (p) => (!districts.length || districts.includes(p.d)) && (!prefs.suburbs || outerArea(p));
  const theme = (p) => (prefs.themes ?? []).filter((type) => interests[type]?.test(p.name));
  const quality = (p) => (p.s ?? 65) / 15 + theme(p).length * 10 + Number(Boolean(p.openingHours)) * 3;
  const main = (placesByKind[mainKind] ?? []).filter(inArea)
    .filter((p) => mainKind !== 'food' || !prefs.cuisine || p.cuisine === prefs.cuisine);
  const seedRank = (p) => travel(p).total - quality(p);
  const sortedMain = main.toSorted((a, b) => seedRank(a) - seedRank(b));
  const fixedStops = required.map((p, i) => goalStop(p, prefs.pace, p.c === 'food'
    ? mealSlots[required.slice(0, i).filter((place) => place.c === 'food').length] : undefined));
  const fixedRoute = to && !samePlace(from, to) && (fixedStops.length
    ? routeGoalStops(router, settings, fixedStops, end).plan : direct);
  const permittedExtraTravel = (addedStops) => prefs.avoidDetours ? 6 + 6 * addedStops
    : (prefs.scope === 'wide' || districts.length > 1 ? 24 + 15 * addedStops : 12 + 9 * addedStops)
      + Math.min(15, travelMinutes(fixedRoute) * .23);
  const closeSeeds = spacedPlaces(sortedMain, wide ? 4 : 7, wide ? 2100 : 650);
  const targets = districts.flatMap((district) => spacedPlaces(sortedMain.filter((p) => p.d === district), 2, 2300));
  const farScore = (p) => Math.abs(distance(from, p) - spanAim) / 490 + travel(p).total * .18 - quality(p);
  const farList = wide ? main.filter((p) => distance(from, p) >= spanAim * .55 && travel(p).total <= limit * .60)
    .sort((a, b) => farScore(a) - farScore(b)) : [];
  const farSeeds = spacedPlaces(farList, 6, 6400);
  const wantsAdditional = districts.some((district) => destinationVisit?.d !== district && !required.some((p) => p.d === district))
    || needs.some(([kind, target]) => required.filter((p) => p.c === kind).length < target)
    || mainKind === 'food' && (prefs.mealRequested || mealSlots.length);
  const anchors = wantsAdditional ? [...new Set([...(prefs.scope === 'wide' || prefs.suburbs ? farSeeds : []), ...targets,
    ...closeSeeds, ...farSeeds])].slice(0, maxChecks > 16 ? 11 : 6)
    : [];
  if (!anchors.length) anchors.push(from);

  const orderedDistricts = (stops) => {
    if (!prefs.districtOrder) return true;
    const order = stops.filter((p) => p.c !== 'food' && p.c !== 'hotel')
      .map((p) => districts.indexOf(p.d)).filter((index) => index >= 0);
    return order.every((value, i) => !i || order[i - 1] <= value);
  };

  function missingFor(stops) {
    const visits = destinationVisit ? [...stops, destinationVisit] : stops;
    const absent = required.filter((p) => !stops.some((s) => samePlace(p, s))).map((p) => p.name);
    for (const [kind, wanted, label] of activityTargets) {
      const target = kind === 'sight' ? prefs.sightCount ?? Number(wanted > 0) : wanted;
      if (visits.filter((p) => p.c === kind).length < target) absent.push(target > 1 ? label + '（目标 ' + target + ' 处）' : label);
    }
    for (const id of explicitMeals) if (!stops.some((p) => p.activity === mealWindows[id]?.name)) absent.push(mealWindows[id].name);
    if (prefs.mealRequested && !explicitMeals.size && !stops.some((p) => p.c === 'food')) absent.push('用餐');
    for (const area of districts) if (!visits.some((p) => p.d === area && (p.c === mainKind || p.c !== 'food'))) absent.push(area + '活动');
    return absent;
  }

  const scoreEstimate = (stops, stats, stretch) => {
    const under = Math.max(0, desired - stats.elapsed);
    const progress = new Set(stops.flatMap(theme)).size;
    const spread = stretch ? Math.min(spanAim, goalSpan(stops)) / 750 : 0;
    return stats.motion + stats.wait * 1.8 + stats.conflicts * 130 + Math.max(0, stats.elapsed - limit) * 2.9
      + retreatMeters(stops, from, to) / 380
      + under * .27 - stats.visit * (desired ? .12 : .015) - progress * 10 - spread;
  };

  function addActivity(beam, options, stretch, condition = () => true) {
    const next = new Map();
    for (const { stops } of beam) {
      if (stops.length >= GOAL_MAX_STOPS || !condition(stops)) continue;
      for (const item of options) {
        if (stops.some((p) => venueGroup(p) === venueGroup(item)
          || distance(p, item) < (p.c === 'sight' && item.c === 'sight' ? 260 : 2))) continue;
        const hotel = stops.findIndex((p) => p.c === 'hotel');
        const before = hotel < 0 ? stops.length : hotel;
        const insertions = item.c === 'hotel' ? [stops.length] : Array.from({ length: before + 1 }, (_, i) => i);
        for (const index of insertions) {
          const order = [...stops.slice(0, index), item, ...stops.slice(index)];
          if (!orderedDistricts(order)) continue;
          const stats = estimateOrder(order, from, to, window, motionEstimate);
          if (stats.visit > limit || (stats.elapsed > limit + 60 && stats.conflicts)) continue;
          const key = itineraryKey(order);
          if (!next.has(key)) next.set(key, { stops: order, rank: scoreEstimate(order, stats, stretch) });
        }
      }
    }
    return [...next.values()].sort((a, b) => a.rank - b.rank).slice(0, 3);
  }

  const primaryVariants = [];
  const partialVariants = [];
  for (const [seedIndex, anchor] of anchors.entries()) {
    const stretch = farSeeds.includes(anchor) || districts.length > 1;
    const corridor = [from, anchor, ...(to && !samePlace(to, anchor) ? [to] : [])].map((p) => [p.lon, p.lat]);
    const placeChoices = (kind, area, seedCount = 16, matches = () => true) => {
      const source = (placesByKind[kind] ?? []).filter((p) => (kind === 'food' || kind === 'hotel' ? !prefs.suburbs || outerArea(p) : inArea(p))
        && (!area || p.d === area) && matches(p) && (kind !== 'food' || !prefs.cuisine || p.cuisine === prefs.cuisine));
      const rank = (p) => gapToRoute(p, corridor) / (stretch ? 430 : 250)
        + distance(p, anchor) / (stretch ? 4700 : 750) + travel(p).total * .08 - quality(p);
      const ordered = source.map((p) => ({ p, rank: rank(p) })).sort((a, b) => a.rank - b.rank).map(({ p }) => p);
      const localPicks = spacedPlaces(ordered, seedCount, kind === 'sight' ? 520 : 120);
      if (!stretch || kind !== 'sight') return localPicks;
      const occupied = new Set();
      const division = (prefs.themes ?? []).map((topic) => ordered.find((p) => interests[topic]?.test(p.name))).filter(Boolean);
      return [...new Set([...localPicks, ...division, ...ordered.filter((p) => {
        const cell = geographicCell(p, 5);
        if (occupied.has(cell) || gapToRoute(p, corridor) > 3800 || occupied.size >= 8) return false;
        occupied.add(cell);
        return true;
      })])];
    };

    let beam = [{ stops: fixedStops, rank: 0 }];
    if (anchor !== from && mainKind !== 'food') {
      const seeded = addActivity(beam, [goalStop(anchor, prefs.pace)], stretch);
      if (seeded.length) beam = seeded;
    }
    const add = (choices, condition) => {
      const expanded = addActivity(beam, choices, stretch, condition);
      if (expanded.length) beam = expanded;
    };
    for (const district of districts) {
      if (mainKind === 'food') break;
      if (destinationVisit?.d === district && destinationVisit.c === mainKind) continue;
      add(placeChoices(mainKind, district, 9).map((p) => goalStop(p, prefs.pace)),
        (stops) => !stops.some((p) => p.d === district && p.c !== 'food'));
    }
    const short = beam[0]?.stops;
    if (sightCount >= 2) {
      const focus = ['oldTown', 'museum', 'park', 'view'].filter((kind) => prefs.themes?.includes(kind));
      for (const kind of focus) {
        const matches = (p) => interests[kind].test(p.name);
        add(placeChoices('sight', undefined, 7, matches).map((p) => goalStop(p, prefs.pace)),
          (stops) => stops.filter((p) => p.c === 'sight').length < sightCount && !stops.some(matches));
      }
    }
    let medium;
    for (const [kind, target] of needs) {
      if (!target) continue;
      const choices = placeChoices(kind).map((p) => goalStop(p, prefs.pace || (desired && seedIndex % 3 === 1 ? 'relaxed' : undefined)));
      for (let n = Math.min(...beam.map(({ stops }) => stops.filter((p) => p.c === kind).length)); n < target; n++) {
        const expanded = addActivity(beam, choices, stretch, (stops) => stops.filter((p) => p.c === kind).length <= n);
        if (!expanded.length) break;
        beam = expanded;
        if (kind === 'sight' && n + 1 === mediumSightCount && mediumSightCount < target && !prefs.sightCount) medium = beam;
      }
      if (medium && kind !== 'sight') {
        const expanded = addActivity(medium, choices, stretch, (stops) => !stops.some((p) => p.c === kind));
        if (expanded.length) medium = expanded;
      }
    }
    const mealArea = mainKind === 'food' ? anchor.d : undefined;
    const availableFood = mealSlots.length ? (placesByKind.food ?? []).filter((p) => (!mealArea || p.d === mealArea)
      && (!prefs.cuisine || p.cuisine === prefs.cuisine) && (!prefs.suburbs || outerArea(p))) : [];
    const mealPlaces = mealSlots.length ? [...new Set([...placeChoices('food', mealArea, 12),
      ...[...new Set([...beam[0].stops, ...(medium?.[0].stops ?? [])])].flatMap((place) => spacedPlaces(availableFood.map((p) => ({ p, rank: distance(p, place) - quality(p) * 12 }))
        .sort((a, b) => a.rank - b.rank).map(({ p }) => p), 3, 140)),
    ])] : [];
    const withMeals = (variants) => {
      for (const meal of mealSlots) {
        if (variants[0].stops.some((p) => p.activity === meal.name)) continue;
        const expanded = addActivity(variants, mealPlaces.map((p) => goalStop(p, prefs.pace, meal)), stretch);
        if (expanded.length) variants = expanded;
      }
      return variants.map(({ stops }) => stops);
    };
    const full = withMeals(beam);
    const mediumVariants = medium && withMeals(medium);
    primaryVariants.push(mediumVariants ? [mediumVariants[0], full[0], mediumVariants[1], full[1]] : full);
    if (short?.length) {
      partialVariants.push(withMeals([{ stops: short, rank: 0 }])[0], short,
        ...full.slice(0, 1).flatMap((stops) => [stops.filter((p) => p.c !== 'food'), stops.slice(0, -1)]));
    }
    if (anchor !== from && mainKind !== 'food') partialVariants.push([goalStop(anchor, prefs.pace)]);
  }
  if (fixedStops.length) partialVariants.unshift(fixedStops, ...fixedStops.map((p) => [p]));

  const candidates = [];
  const tried = new Set();
  function schedule(stops) {
    if ((!stops.length && (!destinationVisit || samePlace(from, to))) || !distinct(stops)
      || stops.some((p, i) => samePlace(p, stops[i - 1])) || !orderedDistricts(destinationVisit ? [...stops, destinationVisit] : stops)) return;
    if (stops.reduce((sum, p) => sum + p.stayMin, destinationStayMin ?? 0) > limit) return;
    const key = itineraryKey(stops);
    if (tried.has(key)) return;
    tried.add(key);
    const { plan, to: destination, via, finalStop } = routeGoalStops(router, settings, stops, end);
    if (!plan) return;
    const active = travelMinutes(plan);
    const missing = missingFor(stops);
    const addedStops = stops.filter((p) => !required.some((place) => samePlace(p, place))).length;
    if (addedStops && fixedRoute && required.every((place) => stops.some((p) => samePlace(p, place)))
      && active - travelMinutes(fixedRoute) > permittedExtraTravel(addedStops)) return;
    const visits = finalStop ? [...stops, finalStop] : stops;
    const actualSpan = goalSpan(visits);
    const areas = [...new Set(visits.map((p) => geographicCell(p, 5)))];
    const passThrough = stops.filter((p) => p.c === mainKind);
    const districtsVisited = [...new Set(visits.map((p) => p.d).filter(Boolean))];
    const themesVisited = new Set(visits.flatMap(theme)).size;
    const missedNamed = required.filter((p) => !stops.some((s) => samePlace(p, s))).length;
    const missedMeals = mealSlots.filter((meal) => !meal.explicit && !stops.some((p) => p.activity === meal.name)).length;
    const usefulTarget = Math.max(0, desired - plan.visitMin - Math.min(active, desired * .28));
    const broad = wide ? Math.min(actualSpan, spanAim) / (prefs.scope === 'wide' ? 300 : 770) : 0;
    const far = wide && !to && prefs.scope === 'wide' ? Math.min(spanAim, Math.max(...passThrough.map((p) => distance(from, p)), 0)) / 580 : 0;
    const rank = missedNamed * 140 + missing.length * 105 + missedMeals * (desired ? 32 : 6)
      + active * (desired ? .85 : 1) + plan.venueWaitMin * 2.25 + usefulTarget * .55
      + retreatMeters(stops, from, to) / 280 + Math.max(0, active - plan.visitMin) * .45
      + railBacktrackMeters(plan) / (to && samePlace(from, to) ? 2100 : 650)
      + walkingCost(plan.walkM, plan.transferM, walkWeights) + plan.transfers * 2
      - plan.visitMin * (desired ? .20 : .025) - themesVisited * 17 - broad - far;
    candidates.push({ from, to: destination, via, stops: visits, plan, missing, baseline, rank, travelMin: active,
      limit, spanM: actualSpan, areas, districts: districtsVisited });
  }

  if (destinationVisit) schedule([]);
  const fullChecks = Math.floor(maxChecks * .76);
  for (let i = 0; i < 4 && tried.size < fullChecks; i++) {
    for (const variants of primaryVariants) {
      if (variants[i]) schedule(variants[i]);
      if (tried.size >= fullChecks) break;
    }
  }
  if (!candidates.some((option) => !option.missing.length)) {
    const ranked = partialVariants.filter((stops) => stops.length).map((stops) => ({
      stops, rank: missingFor(stops).length * 110 + scoreEstimate(stops, estimateOrder(stops, from, to, window, motionEstimate), false),
    })).sort((a, b) => a.rank - b.rank);
    for (const { stops } of ranked) {
      if (tried.size >= maxChecks) break;
      schedule(stops);
    }
  }
  if (!candidates.length && destinationVisit) {
    return { plans: [], limit, automaticLimit,
      message: `当前条件安排不了在「${to.name}」停留 ${destinationStayMin} 分钟。请核对开放时段，或调整出发时间和行程上限。` };
  }
  if (!candidates.length && direct && direct.totalMin <= limit) {
    candidates.push({ from, to, via: [], stops: [], plan: direct, baseline, missing: missingFor([]), rank: 300, limit, spanM: 0, areas: [], districts: [] });
  }
  return { plans: candidates, limit, automaticLimit };
}

export function goalPlans(router, pool, settings) {
  const approaches = railApproaches(router.graph.stationList);
  const motion = goalMotionEstimate(router, approaches);
  const origins = settings.from ? [settings.from] : goalOrigins(router, pool, settings, approaches);
  const checkBudget = router.combined ? (origins.length > 1 ? 9 : 17) : origins.length > 1 ? (origins.length > 2 ? 11 : 15) : 29;
  const attempts = origins.map((from) => searchGoal(router, pool, { ...settings, from,
    to: settings.to || (settings.preferences.returnToStart ? from : undefined),
  }, approaches, motion, checkBudget));
  const plans = selectGoalOptions(attempts.flatMap(({ plans }) => plans));
  const matching = plans.length ? attempts.find((option) => option.plans.includes(plans[0])) : attempts[0];
  return {
    plans, limit: matching?.limit, automaticLimit: matching?.automaticLimit,
    message: matching?.message || (settings.preferences.districts?.length || settings.preferences.suburbs
      ? '在指定范围内未找到符合时间、开放时段和接驳条件的行程。可调整地点、起点或出发时间。'
      : '没有找到能在当前时间内走完的方案。可放宽时间，或改用附近地铁站出发。'),
  };
}

const meetupTypes = ['sight', 'mall', 'cafe', 'food'];

function meetupCandidates(router, pool, people, category, score, minuteCap, vicinity) {
  const stations = router.graph.stationList;
  const reach = people.map(({ from }) => reachByStation(router, from));
  const busReach = people.map(({ from }) => router.busReach?.(from, false));
  const approaches = railApproaches(stations);
  const stationScore = (station) => score(people.map(({ from }, i) => Math.min(
    reach[i].get(station.name) ?? Infinity, distance(from, station) / 62, busReach[i]?.(station) ?? Infinity)));
  const stationRank = stations.map((station) => ({ station, rank: stationScore(station) })).sort((a, b) => a.rank - b.rank);
  const hubs = spacedPlaces(stationRank.map(({ station }) => station), 10, 2200);
  const types = category === 'any' ? meetupTypes : [category];
  const rated = [];
  for (const place of pool) {
    if (!types.includes(place.c) || !suitableVenue(place)) continue;
    const times = people.map(({ from }, i) => Math.min(estimatedAccess(from, place, approaches, reach[i]),
      busReach[i]?.(place) ?? Infinity));
    if (times.some((time) => !Number.isFinite(time))) continue;
    const estimate = score(times) + Math.max(0, Math.max(...times) - minuteCap) * .45;
    const near = approaches(place)[0];
    rated.push({ place, hub: near.station.name, area: geographicCell(place, 3),
      rank: estimate - (place.s ?? 70) / 70 - Number(Boolean(place.openingHours)) * 1.5 });
  }
  rated.sort((a, b) => a.rank - b.rank);
  const diverse = [];
  const areas = new Set();
  const best = rated[0]?.rank ?? 0;
  for (const item of rated) {
    if (item.rank > best + Math.max(22, best * .35) || diverse.length >= 14) break;
    const area = category === 'any' ? item.area + item.place.c : item.area;
    if (areas.has(area)) continue;
    areas.add(area);
    diverse.push(item);
  }
  const aroundStops = hubs.slice(0, 6).flatMap((station) => rated.filter((item) => item.hub === station.name).slice(0, 2));
  const local = vicinity ? spacedPlaces(rated.filter(({ place }) => vicinity(place)).map(({ place }) => place), 10, 710) : [];
  const byOrigins = vicinity ? people.flatMap(({ from }) => {
    const neighbors = rated.filter(({ place }) => vicinity(place) && distance(from, place) <= 2000);
    return spacedPlaces(neighbors.map(({ place }) => place), 2, 390);
  }) : [];
  const shortlist = [...new Set([...rated.slice(0, 9), ...aroundStops, ...diverse])].slice(0, people.length >= 6 ? 24 : 31);
  const reranked = shortlist.map(({ place, rank }) => {
    const connectors = router.connectors(place, true, accessProfile);
    const times = people.map(({ from }, i) => {
      const direct = distance(from, place);
      let fastest = direct <= 3050 ? direct / 58 : Infinity;
      for (const [id, walk] of connectors) {
        const station = router.graph.nodes.get(id).st;
        fastest = Math.min(fastest, (reach[i].get(station) ?? Infinity) + (walk.sec + (walk.indoor?.sec ?? 0)) / 60 + 2);
      }
      return Math.min(fastest, busReach[i]?.(place) ?? Infinity);
    });
    return { place, rank: score(times) + Math.max(0, Math.max(...times) - minuteCap) * .6, rough: rank };
  }).sort((a, b) => a.rank - b.rank || a.rough - b.rough);
  const budget = people.length >= 6 ? 18 : 25;
  const top = spacedPlaces(reranked.map(({ place }) => place), budget, 270);
  const timedLimit = router.combined ? Math.max(8, 18 - people.length) : budget + 6;
  const venues = [...new Set([...top.slice(0, 10), ...byOrigins, ...local, ...top, ...diverse.slice(0, 5).map(({ place }) => place)])]
    .slice(0, timedLimit);
  const hubCount = router.combined ? 4 : 6;
  const backup = [...new Set([...stationRank.slice(0, hubCount).map(({ station }) => station), ...hubs.slice(0, hubCount)])]
    .map((station) => ({ ...station, station: station.name, c: 'metro' }));
  for (const { from } of people) {
    if (!backup.some((place) => samePlace(place, from))) backup.push(from);
  }
  return { venues, backup };
}

function meetupOptions(ranked, threshold) {
  const chosen = [];
  const remaining = ranked.slice();
  while (remaining.length && chosen.length < 4) {
    const best = remaining[0];
    const diverse = remaining.find((item) => item.rank <= ranked[0].rank + threshold && chosen.every((other) =>
      distance(item.place, other.place) >= 950 || (item.place.c !== other.place.c && distance(item.place, other.place) >= 420)));
    const next = diverse || best;
    chosen.push(next);
    remaining.splice(remaining.indexOf(next), 1);
  }
  return chosen;
}

export function meetupPlans(router, pool, settings) {
  const { people, when, category, maxMinutes, arriveBy, objective, fixed, accessibility } = settings;
  if (people.length < 2 || people.length > 8) throw new Error('请填写 2 至 8 个出发点。');
  const start = parseDateTimeLocal(when);
  const by = arriveBy && parseDateTimeLocal(arriveBy);
  const deadline = by ? start?.min + (by.dateObj - start?.dateObj) / 60_000 : Infinity;
  if (!start || (arriveBy && (!by || deadline <= start.min))) throw new Error('请检查出发和最晚会合时间。');
  const budget = maxMinutes ?? 180;
  const cap = Math.min(start.min + budget, deadline);
  const origins = people.map(({ from }) => from);
  const diameter = goalSpan(origins);
  const center = { lon: origins.reduce((sum, p) => sum + p.lon, 0) / origins.length,
    lat: origins.reduce((sum, p) => sum + p.lat, 0) / origins.length };
  const vicinity = diameter <= 16_000 ? (place) => distance(center, place) <= Math.max(3700, diameter * .79) : undefined;
  const score = (times) => {
    const max = Math.max(0, ...times);
    const average = times.reduce((sum, time) => sum + time, 0) / times.length;
    if (objective === 'total') return average;
    return objective === 'none' ? (max + average) / 2 : max;
  };
  const { venues, backup } = fixed ? { venues: [fixed], backup: [] }
    : meetupCandidates(router, pool, people, category, score, cap - start.min, vicinity);

  function evaluate(place, strict, backup = false, rescheduled) {
    const departure = rescheduled ? parseDateTimeLocal(rescheduled) : start;
    const departureDate = rescheduled ?? when;
    const dayOffset = start.min + (departure.dateObj - start.dateObj) / 60_000 - departure.min;
    const end = Math.min(strict ? deadline : Infinity, departure.min + 720);
    const meetingWindow = (arrival) => visitWindow(place, arrival, 30, departure.dow, end + 30);
    const tripLimit = Math.min(departure.min + budget, deadline - dayOffset);
    const usable = (plan) => plan.arriveClock <= tripLimit && meetingWindow(plan.arriveClock);
    const trips = [];
    for (const person of people) {
      const plan = samePlace(person.from, place)
        ? { totalMin: 0, departClock: departure.min, arriveClock: departure.min, destinationArrivalClock: departure.min,
          visitMin: 0, walkM: 0, waitSec: 0, bufferMin: 0, transfers: 0, legs: [], geom: [] }
        : meetupRoute(router, { ...timedRequest(person.from, place, departureDate, accessibility ? 'care' : 'fast'),
          deadline: tripLimit }, usable, strict);
      if (strict && !plan) return null;
      trips.push({ ...person, plan });
    }
    const routed = trips.flatMap(({ plan }) => plan ? [plan] : []);
    const missing = trips.length - routed.length;
    const latest = routed.length ? Math.max(...routed.map((plan) => plan.arriveClock)) : null;
    const minutes = routed.map((plan) => plan.totalMin);
    const meeting = latest == null ? null : meetingWindow(latest);
    if (strict && !meeting) return null;
    const time = meeting?.start ?? latest;
    const max = Math.max(0, ...minutes);
    return { place, trips, missing, time, hoursChecked: meeting?.verified, openingUnavailable: latest != null && !meeting,
      max, total: minutes.reduce((sum, time) => sum + time, 0), spread: minutes.length ? max - Math.min(...minutes) : 0,
      rank: minutes.length ? score(minutes) : Infinity, backup, rescheduled,
      overBudget: Math.max(0, max - budget), lateBy: time == null ? 0 : Math.max(0, time + dayOffset - deadline) };
  }

  const byObjective = (a, b) => a.rank - b.rank || a.time - b.time || a.total - b.total;
  const verified = venues.map((place) => evaluate(place, true)).filter(Boolean).sort(byObjective);
  if (verified.length) {
    const threshold = Math.max(7, Math.min(14, verified[0].rank * .25));
    const local = !fixed && vicinity ? verified.filter((plan) => vicinity(plan.place) && plan.rank <= verified[0].rank + threshold) : [];
    const options = local.length >= 2 ? local : verified;
    if (category !== 'any') return options.slice(0, 4);
    const selected = meetupOptions(options, threshold);
    if (!fixed && vicinity && !selected.some(({ place }) => vicinity(place))) {
      const alternative = verified.find((p) => vicinity(p.place) && p.total <= verified[0].total * .88
        && p.max <= verified[0].max + 45);
      if (alternative) selected.splice(3, 1, alternative);
    }
    return selected;
  }
  const alternatives = backup.map((place) => evaluate(place, true, true)).filter(Boolean).sort(byObjective);
  if (alternatives.length) return alternatives.slice(0, 4);

  const evaluateAlternatives = (rescheduled) => [
    ...venues.slice(0, 8).map((place) => evaluate(place, false, false, rescheduled)),
    ...backup.map((place) => evaluate(place, false, true, rescheduled)),
  ];
  const fallback = evaluateAlternatives();
  const byFallback = (a, b) => a.missing - b.missing || Number(a.openingUnavailable) - Number(b.openingUnavailable)
    || Math.max(a.overBudget, a.lateBy) - Math.max(b.overBudget, b.lateBy) || byObjective(a, b);
  fallback.sort(byFallback);
  const longNightWalk = fallback[0].trips.some(({ plan }) => plan && plan.totalMin > budget
    && plan.legs.every(leg => leg.type === 'walk'));
  if ((fallback[0].missing || longNightWalk) && (start.min < 390 || start.min >= 1320)) {
    const morning = new Date(`${start.date}T06:30:00Z`);
    if (start.min >= 1320) morning.setUTCDate(morning.getUTCDate() + 1);
    const later = evaluateAlternatives(morning.toISOString().slice(0, 16)).filter((plan) => !plan.missing);
    later.sort(byFallback);
    if (later.length && (fallback[0].missing || byFallback(later[0], fallback[0]) < 0)) return later.slice(0, 4);
  }
  return fallback.filter((plan) => plan.missing === fallback[0].missing).slice(0, 4);
}
