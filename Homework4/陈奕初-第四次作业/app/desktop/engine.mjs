import { travelMinutes } from '../src/core/route-efficiency.js';
import { readFileSync } from 'node:fs';
import { createInterface } from 'node:readline';
import { gunzipSync } from 'node:zlib';
import { facilityDate, facilityDetail } from '../src/core/accessibility.js';
import { fmtDist, fmtMin, haversine } from '../src/core/geo.js';
import { MetroGraph } from '../src/core/graph.js';
import { createLlmAdapter, createModelClient, destinationStay, offlineIntent, tourGuide } from '../src/core/llm.js';
import { discoverStops, routingRequest } from '../src/core/planner.js';
import { MODES, SLIDER_DEFS, modeById } from '../src/core/prefs.js';
import { RaptorRouter } from '../src/core/raptor.js';
import { reasonForRoute, reasonForVisit } from '../src/core/route-reasons.js';
import { fmtClock, nowDateTimeLocal } from '../src/core/time.js';
import { attachHours } from '../src/core/visits.js';
import { WalkingNetwork } from '../src/core/walking.js';

const input = createInterface({ input: process.stdin, crlfDelay: Infinity })[Symbol.asyncIterator]();
const send = (data) => process.stdout.write(JSON.stringify(data) + '\n');
const readData = (file) => readFileSync(new URL('../../data/' + file, import.meta.url));
const json = (file) => JSON.parse(readData(file));
const normalize = (name) => name.normalize('NFKC').toLowerCase().replace(/[\s·・•]/g, '');
const categories = { metro: '地铁站', sight: '景点', mall: '商场', hotel: '酒店', school: '学校', hub: '交通枢纽' };
const online = createModelClient(async (_, options) => {
  send({ chat: JSON.parse(options.body).messages });
  const { value } = await input.next();
  if (!value) throw new Error('连接已关闭。');
  const { error, reply } = JSON.parse(value);
  return { ok: !error, json: async () => error ? { error } : reply };
});

let places, byId, poi, router, trip, previous, pending;

function init() {
  const raw = json('metro_graph.json');
  poi = attachHours(json('poi.json'), json('visit_hours.json'));
  const stations = Object.values(raw.stations).map((p) => ({ ...p, station: p.name, c: 'metro', s: 100 }));
  places = [...stations, ...poi.filter((p) => p.c !== 'metro').map((p) => ({ ...p, name: p.n }))];
  places.forEach((place, i) => Object.assign(place, { id: `p${i + 1}`, key: normalize(place.name) }));
  byId = new Map(places.map((place) => [place.id, place]));
  const walking = gunzipSync(readData('walking.bin.gz'));
  const network = new WalkingNetwork(walking.buffer.slice(walking.byteOffset, walking.byteOffset + walking.byteLength), json('basemap.json').water);
  router = new RaptorRouter(new MetroGraph({ ...raw, accessibility: json('accessibility.json') }), network);
  return { count: stations.length, modes: MODES, sliders: SLIDER_DEFS, today: nowDateTimeLocal().slice(0, 10),
    stations: stations.map(({ name, lon, lat, id }) => ({ name, lon, lat, id })) };
}

function placeMatches(name) {
  const key = normalize(name || '');
  const rank = (p) => {
    const pos = p.key.indexOf(key);
    const alias = p.station && (key === p.key + '站' || key + '站' === p.key);
    if (pos < 0 && !alias) return Infinity;
    return (alias || p.key === key ? 0 : pos === 0 ? 50 : 100) + (p.station ? 0 : 10) + (100 - (p.s || 80)) / 20;
  };
  const candidates = key ? places : places.filter((p) => ['徐家汇', '陆家嘴', '人民广场', '豫园', '上海火车站'].includes(p.station));
  return candidates.map((p) => ({ p, rank: rank(p) })).filter((p) => Number.isFinite(p.rank))
    .sort((a, b) => a.rank - b.rank || a.p.name.length - b.p.name.length).slice(0, 12).map(({ p }) => p);
}

function candidateOf({ id, name, c, d, visitMin, openingHours }) {
  return { id, name, type: categories[c], district: d, recommendedVisitMin: visitMin, hasOpeningHours: Boolean(openingHours) };
}

function placeOf(value) {
  if (value?.id && byId.has(value.id)) return byId.get(value.id);
  if (Number.isFinite(value?.lon) && Number.isFinite(value?.lat)) {
    return { name: '地图选点', lon: value.lon, lat: value.lat };
  }
  const name = value?.name?.trim();
  if (!name) return null;
  const matches = placeMatches(name);
  const key = normalize(name);
  const station = matches.find((p) => p.station && (p.key === key || p.key + '站' === key || p.key === key + '站'));
  if (station) return station;
  const exact = matches.filter((p) => p.key === key);
  return exact.length === 1 ? exact[0] : matches.length === 1 ? matches[0] : null;
}

function manual(draft) {
  const resolve = (value, title) => {
    const place = placeOf(value);
    if (!place) throw new Error(`${title}需要确认，请用「搜索」选择地点。`);
    return place;
  };
  return plan({ ...draft, from: resolve(draft.from, '出发地'), to: resolve(draft.to, '目的地'),
    via: draft.via.map((value, i) => ({ ...resolve(value, `途经地 ${i + 1}`), stayMin: value.stayMin })) });
}

function legText(leg) {
  if (leg.type === 'station') return leg.station + (leg.gate || '') + (leg.kind === 'entry' ? ' 进站' : ' 出站') + '约' + fmtMin(leg.sec / 60) + ' · 站内估算' + leg.m + '米';
  if (leg.type === 'ride') return `${fmtClock(leg.departClock)}  ${leg.lineName} ${leg.from} → ${leg.to}\n往${leg.direction} · ${leg.stops}站 · 候车${fmtMin(leg.waitSec / 60)}`;
  if (leg.type === 'transfer') return `${leg.station} · ${leg.mode || '站内'}换乘 · ${fmtDist(leg.m)} · ${fmtMin(leg.sec / 60)}`;
  if (leg.type === 'stop') {
    const stay = leg.staySec ? ` · ${fmtClock(leg.visitStartClock)}–${fmtClock(leg.arriveClock)} ${leg.venue ? '游玩' : '停留'}${fmtMin(leg.staySec / 60)}` : '';
    const hours = leg.staySec && leg.venue ? leg.hoursChecked ? ' · 已核对常规开放时段' : ' · 开放时间待核实' : '';
    return `${fmtClock(leg.departClock)} 到达${leg.from}${stay}${hours}${leg.waitBeforeSec > 1 ? ` · 等开放${fmtMin(leg.waitBeforeSec / 60)}` : ''}`;
  }
  const gate = leg.gate ? ` · ${leg.gate}${leg.kind === 'access' ? '进站' : '出站'}` : '';
  return `步行至${leg.to} · ${fmtDist(leg.m)} · ${fmtMin(leg.sec / 60)}${gate}${leg.osm ? '' : ' · 估算接驳'}${leg.stepM > 1 ? ' · 含台阶' : ''}`;
}

function presentation(route, places, label, reason) {
  const stats = `${fmtClock(route.departClock)} 出发 · ${fmtClock(route.destinationArrivalClock)} 到达 · 总候车 ${fmtMin(route.waitSec / 60)} · 建议预留 ${Math.ceil(route.bufferMin)} 分钟`;
  const fare = route.fare > 0 ? ` · 估算票价 ¥${route.fare}` : '';
  const facilities = route.accessibility?.uses?.map((fact) =>
    `${fact.station}（${{ access: '进站', transfer: '换乘', egress: '出站' }[fact.action]}）\n${facilityDetail(fact).join('；')}`);
  const details = [stats + fare, ...route.legs.map(legText)];
  if (facilities?.length) details.push(facilityDate(route), ...facilities);
  if (route.legs.some((leg) => leg.estimatedWindow)) details.push('部分地铁服务窗口为推算。');
  const lines = [...new Set(route.legs.filter((leg) => leg.type === 'ride').map((leg) => leg.lineName))].join(' / ');
  return { label, reason: `理由：${reason}`, detail: details.join('\n\n'),
    facts: `交通用时 ${fmtMin(travelMinutes(route))} · ${lines || '步行'} · 换乘${route.transfers}次 · 步行${fmtDist(route.walkM)}`,
    paths: route.legs.map(({ geom, type, color }) => ({ geom, type, color })),
    pins: places.map(({ name, lon, lat }) => ({ name, lon, lat })) };
}

function plan(query) {
  const request = routingRequest(query);
  const { plans, diagnostics } = router.plan(request);
  trip = { query, request, plans, tours: new Map() };
  if (plans.length && query.source === 'ai') previous = query;
  const routes = plans.map((route, index) => presentation(route, [query.from, ...query.via, query.to],
    index === 0 ? `${modeById(query.mode).name}推荐` : `备选 ${index + 1}`, reasonForRoute(route, plans, query.mode)));
  const message = plans.length ? '' : diagnostics.closedVisits.length
    ? `${diagnostics.closedVisits.join('、')}的开放时段排不下本次游玩。` : diagnostics.disconnectedWalking
      ? '有地点无法连接本地步行路网。可改选附近的站点或道路。' : '当前时间和限制下暂无路线。';
  return { query, routes, message };
}

function explore(index) {
  const { query, request, plans, tours } = trip;
  if (!plans[index] || query.mode !== 'tour') return [];
  if (!tours.has(index)) tours.set(index, discoverStops(router, request, plans[index], poi, query.budget, query.stay, query.guide));
  const options = tours.get(index);
  return options.map((option) => presentation(option.plan, [query.from, ...option.via, query.to],
    `${option.stop.name} · 多用约 ${Math.max(0, Math.round(option.addedMin))} 分钟`, reasonForVisit(option, options)));
}

async function interpret({ instruction, useOnline, modelName, reuse }) {
  const prior = reuse ? previous : undefined;
  const now = nowDateTimeLocal();
  const inputKey = normalize(instruction);
  const candidates = places.filter((p) => p.key.length >= 2 && inputKey.includes(p.key))
    .sort((a, b) => b.key.length - a.key.length).slice(0, 18).map(candidateOf);
  let priorContext;
  if (prior) {
    const { from, to, via, when, arriveBy, mode, sliders, maxWait, maxTransferM, maxWalkM, budget, stay } = prior;
    priorContext = { from: from.name, to: to.name, via: via.map(({ name, stayMin }) => ({ name, stayMin })),
      departAt: when, arriveBy, mode, sliders, maxWait, maxTransferM, maxWalkM, budget, stay };
  }
  const intent = useOnline ? await online.plan({ instruction, now, candidates, previous: priorContext },
    (name) => placeMatches(name).map(candidateOf)) : offlineIntent(instruction, now, prior);
  const guide = tourGuide(instruction, intent);
  const mode = intent.mode || (guide.delegated ? 'tour' : prior?.mode) || 'commute';
  guide.wide ||= prior?.guide?.wide;
  if (!guide.interests.length) guide.interests = prior?.guide?.interests || [];
  guide.suggestedStops = (intent.tourStopIds || []).map((id) => byId.get(id)).filter((p) => ['sight', 'mall'].includes(p?.c)).map((p) => p.name);
  const source = { ...prior, source: 'ai', modelName: useOnline ? modelName : '', mode, guide,
    when: intent.departAt || prior?.when || now, arriveBy: intent.arriveBy,
    autoTour: mode === 'tour' && guide.delegated, budget: Math.min(180, guide.budget ?? prior?.budget ?? 70),
    sliders: { ...modeById(mode).sliders, ...(prior?.mode === mode && prior.sliders), ...intent.sliders } };
  for (const key of ['maxWait', 'maxTransferM', 'maxWalkM', 'stay', 'destinationStayMin']) if (intent[key] != null) source[key] = intent[key];
  if (intent.arriveBy && !intent.departAt && !prior?.when) throw new Error('请在指令中补充出发时间。');
  const slots = [
    { title: '出发地', name: intent.from, id: intent.fromId, prior: prior?.from },
    { title: '目的地', name: intent.to, id: intent.toId, prior: prior?.to },
    ...(intent.via ?? prior?.via ?? []).map((p, i) =>
      ({ title: `途经地 ${i + 1}`, name: p.name, id: p.placeId || p.id, stayMin: p.stayMin })),
  ];
  for (const slot of slots) {
    slot.place = !slot.name && !slot.id ? slot.prior : placeOf(slot);
    if (!slot.place && !slot.name) throw new Error(intent.suggestion || `请补充${slot.title}。`);
    if (!slot.place) slot.choices = placeMatches(slot.name).map(candidateOf);
    if (!slot.place && !slot.choices.length) throw new Error(`未找到${slot.title}「${slot.name}」。请补充地点全名。`);
  }
  pending = { source, slots, intent, prior };
  const choices = slots.flatMap((slot, index) => slot.place ? [] : [{ index, title: slot.title + ' · ' + slot.name, items: slot.choices }]);
  return choices.length ? { choices } : confirm({});
}

function confirm(selections) {
  const { source, slots, intent, prior } = pending;
  const [from, to, ...via] = slots.map((slot, i) => {
    const id = selections[i];
    const place = slot.place || (slot.choices?.some((choice) => choice.id === id) && byId.get(id));
    if (!place) throw new Error(`请选择${slot.title}。`);
    return { ...place, stayMin: slot.stayMin ?? (source.mode === 'tour' ? place.visitMin : 0) ?? 0 };
  });
  pending = undefined;
  return plan({ ...source, from, to, via, destinationStayMin: destinationStay(intent, to, prior?.to, prior?.destinationStayMin) });
}

const operations = {
  init, manual, interpret, confirm, explore,
  search: (value) => placeMatches(value).map(candidateOf),
  testModel: () => online.test(),
  explain: ({ index, detour, useOnline }) => {
    const route = detour == null ? trip.plans[index] : trip.tours.get(index)?.[detour]?.plan;
    return useOnline ? online.explain(route) : createLlmAdapter().explain(route);
  },
};

for (let line = await input.next(); !line.done; line = await input.next()) {
  try {
    const { operation, data } = JSON.parse(line.value);
    send({ result: await operations[operation](data) });
  } catch (error) {
    send({ error: error.message });
  }
}
