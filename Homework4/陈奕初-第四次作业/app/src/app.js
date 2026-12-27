import { fmtDist, fmtMin, haversine } from './core/geo.js';
import { createLlmAdapter, createModelClient, destinationStay, offlineIntent, tourGuide } from './core/llm.js';
import { accessFailure, estimatedAccess, routingRequest } from './core/planner.js';
import { reasonForRoute, reasonForVisit, routeHighlight } from './core/route-reasons.js';
import { AVOID_DETOURS, quickestRoute, travelMinutes } from './core/route-efficiency.js';
import { compareAmap, comparisonSegments } from './core/amap.js';
import { facilityDate, facilityDetail } from './core/accessibility.js';
import { ACCESSIBILITY_INTENT, MODES, SLIDER_DEFS, modeById, walkingSliders } from './core/prefs.js';
import { fmtClock, nowDateTimeLocal, parseDateTimeLocal } from './core/time.js';
import { attachHours } from './core/visits.js';
import { RouteMap } from './map.js';
import { activityNames, goalDestinationMinutes, goalDistrict, goalPreferences, goalStopMinutes, GOAL_MAX_MINUTES, GOAL_MAX_STOPS } from './core/activities.js';

const $ = (id) => document.getElementById(id);
const category = { ...activityNames, metro: '地铁站', school: '学校', hub: '交通枢纽' };
const panels = ['manual', 'ai', 'goal', 'meetup'];
const form = $('route-form');
const worker = new Worker('/src/route-worker.js', { type: 'module' });
const pending = new Map();
let sequence = 0;
let routeVersion = 0;
let discoveryVersion = 0;
let count = 0;
let mode = 'commute';
let places = [];
let placesById = new Map();
let stations = [];
let waypoints = [];
let state;
let ready = false;
const localHelp = createLlmAdapter();
let connection;
let aiModeChoice;
let aiDefaultMode;
try { aiModeChoice = localStorage.getItem('planner.aiMode'); } catch { /* optional browser storage */ }
let lastAiQuery;
let panel = 'manual';
let mapTarget;
let lastField;
let mapCaption = '';
let routeMode = 'metro';
let activityResult;

function element(tag, className, content) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (content !== undefined) node.textContent = content;
  return node;
}

function requestWorker(type, data) {
  const id = ++sequence;
  return new Promise((resolve, reject) => {
    pending.set(id, { resolve, reject });
    worker.postMessage({ id, type, ...data });
  });
}

worker.onmessage = ({ data }) => {
  const { id, result, error } = data;
  const wait = pending.get(id);
  if (!wait) return;
  pending.delete(id);
  if (error) wait.reject(new Error(error));
  else wait.resolve(result);
};
worker.onerror = () => {
  for (const wait of pending.values()) wait.reject(new Error('寻路进程未能启动，请刷新页面。'));
  pending.clear();
};

function normalized(name) {
  return name.normalize('NFKC').toLowerCase().replace(/[\s·・•]/g, '');
}

function placeLabel(p) {
  return p?.locationHint ? `${p.name}（${p.locationHint}）` : p?.name;
}

function branchMatches(p, query) {
  if (!p.locationHint || !query.includes(p.key)) return false;
  const area = query.replace(p.key, '').replace(/[()]/g, '');
  return area && p.addressKey.includes(area);
}

function lookup(text, searchAddress = false) {
  const query = normalized(text);
  if (!query) return stations.filter((p) => ['徐家汇', '陆家嘴', '人民广场', '虹桥火车站', '东方体育中心', '迪士尼'].includes(p.name));
  const hits = [];
  for (const p of places) {
    const i = p.key.indexOf(query);
    const stationAlias = p.station && (p.key + '站' === query || p.key.endsWith('站') && p.key.slice(0, -1) === query);
    const address = ((searchAddress || p.locationHint) && p.addressKey?.includes(query)) || branchMatches(p, query);
    if (i < 0 && !stationAlias && !address) continue;
    const rank = (p.key === query || stationAlias ? 0 : i === 0 ? 50 : address && i < 0 ? 150 : 100)
      + (p.station ? 0 : 10) + (100 - (p.s || 80)) / 20;
    hits.push({ p, rank });
  }
  return hits.sort((a, b) => a.rank - b.rank || a.p.name.length - b.p.name.length).slice(0, 9).map(({ p }) => p);
}

function field(root, type, title) {
  const id = `place-${++count}`;
  root.dataset.kind = type;
  const marker = element('span', 'marker');
  marker.setAttribute('aria-hidden', 'true');
  const fieldBox = element('div', 'place-field');
  const label = element('label', null, title);
  label.htmlFor = id;
  const input = element('input');
  input.type = 'text';
  input.id = id;
  input.placeholder = '搜索站点或地点';
  input.autocomplete = 'off';
  input.setAttribute('role', 'combobox');
  input.setAttribute('aria-autocomplete', 'list');
  input.setAttribute('aria-expanded', 'false');
  const list = element('div', 'suggestions');
  list.id = id + '-suggestions';
  list.hidden = true;
  list.setAttribute('role', 'listbox');
  list.setAttribute('aria-label', title + '建议');
  input.setAttribute('aria-controls', list.id);
  fieldBox.append(label, input, list);
  root.append(marker, fieldBox);
  let matches = [];
  let selected = -1;
  const control = { input, root, title, value: null, set, stay: null };

  function close() {
    list.hidden = true;
    input.setAttribute('aria-expanded', 'false');
    input.removeAttribute('aria-activedescendant');
  }

  function set(p) {
    control.value = p ?? null;
    input.value = placeLabel(p) ?? '';
    if (control.bridgeHint) {
      control.bridgeHint.textContent = p?.alightStation && p?.boardStation
        ? `${p.alightStation}下车 · ${p.boardStation}上车` : '';
      control.bridgeHint.hidden = !control.bridgeHint.textContent;
    }
    close();
  }

  function select(p) {
    set(p);
    if (control.stay) setStay(control.stay, p);
    if (type === 'destination') setDestinationVisit(p);
    control.didEdit?.();
    changed();
  }

  function show() {
    matches = lookup(input.value, control.searchAddress);
    selected = -1;
    input.removeAttribute('aria-activedescendant');
    list.replaceChildren();
    matches.forEach((p, index) => {
      const option = element('button');
      option.type = 'button';
      option.tabIndex = -1;
      option.id = id + '-option-' + index;
      option.setAttribute('role', 'option');
      option.setAttribute('aria-selected', 'false');
      option.append(element('span', null, p.name), element('small', null,
        [category[p.c], p.d, p.address, p.locationHint].filter(Boolean).join(' · ')));
      option.addEventListener('pointerdown', (event) => event.preventDefault());
      option.addEventListener('click', () => select(p));
      list.append(option);
    });
    if (!matches.length) list.append(element('p', 'hint', '没有找到匹配的地点。'));
    list.hidden = false;
    input.setAttribute('aria-expanded', 'true');
  }

  input.addEventListener('focus', () => { lastField = control; show(); });
  input.addEventListener('input', () => {
    control.value = null;
    if (control.bridgeHint) control.bridgeHint.hidden = true;
    if (type === 'destination') setDestinationVisit(null);
    show();
    control.didEdit?.();
    changed();
  });
  input.addEventListener('blur', close);
  input.addEventListener('keydown', (event) => {
    if (event.key === 'Escape' && !list.hidden) {
      event.preventDefault();
      close();
    } else if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
      event.preventDefault();
      if (list.hidden) show();
      if (!matches.length) return;
      selected = selected < 0 && event.key === 'ArrowUp' ? matches.length - 1
        : (selected + (event.key === 'ArrowDown' ? 1 : -1) + matches.length) % matches.length;
      [...list.children].forEach((option, i) => option.setAttribute('aria-selected', String(i === selected)));
      const option = list.children[selected];
      input.setAttribute('aria-activedescendant', option.id);
      option.scrollIntoView({ block: 'nearest' });
    } else if (event.key === 'Enter' && !list.hidden && matches.length && !event.isComposing) {
      event.preventDefault();
      select(matches[Math.max(0, selected)]);
    }
  });
  return control;
}

const origin = field($('origin'), 'origin', '出发地');
const destination = field($('destination'), 'destination', '目的地');
const goalOrigin = field($('goal-origin'), 'extra', '出发地（可选）');
const goalDestination = field($('goal-destination'), 'extra', '终点（可选）');
let people = [];

function meetupField(row, title) {
  const item = field(row, 'extra', title);
  row.classList.add('meetup-point');
  item.input.placeholder = '搜索名称、地址或输入经纬度';
  item.searchAddress = true;
  item.didEdit = updateMeetupDraft;
  const button = element('button', 'button secondary', '地图');
  button.type = 'button';
  const actions = element('div', 'point-actions');
  item.mapButton = button;
  item.actions = actions;
  labelMeetupPoint(item);
  button.setAttribute('aria-pressed', 'false');
  button.addEventListener('click', () => {
    if (mapTarget === item) setMapTarget(null);
    else {
      setMapTarget(item);
      $('map').focus({ preventScroll: true });
      $('map-stage').scrollIntoView({ block: 'nearest' });
    }
  });
  actions.append(button);
  row.append(actions);
  return item;
}

function labelMeetupPoint(item) {
  item.root.querySelector('label').textContent = item.title;
  item.mapButton.setAttribute('aria-label', `在地图上选择${item.title}`);
  item.mapButton.title = item.mapButton.getAttribute('aria-label');
  item.input.setAttribute('aria-label', item.title);
}

const meetupPlace = meetupField($('meetup-place'), '指定会合点（可选）');

function addPerson() {
  const row = element('div');
  const number = people.length + 1;
  const item = meetupField(row, `朋友 ${number} 的出发地`);
  if (number > 2) {
    const remove = element('button', 'remove-waypoint', '×');
    remove.type = 'button';
    remove.setAttribute('aria-label', '移除此出发地');
    remove.addEventListener('click', () => {
      if (lastField === item) lastField = null;
      if (mapTarget === item) setMapTarget(null);
      people = people.filter((entry) => entry !== item);
      row.remove();
      people.forEach((entry, i) => {
        entry.title = `朋友 ${i + 1} 的出发地`;
        labelMeetupPoint(entry);
      });
      $('add-person').disabled = false;
      updateMeetupDraft();
    });
    item.actions.append(remove);
  }
  people.push(item);
  $('meetup-people').append(row);
  $('add-person').disabled = people.length === 8;
  if (number > 2) {
    updateMeetupDraft();
    item.input.focus();
  }
}

addPerson();
addPerson();
$('add-person').addEventListener('click', addPerson);

function setStay(input, place, minutes) {
  input.dataset.automatic = String(minutes == null);
  input.value = minutes ?? (mode === 'tour' ? place?.visitMin ?? 0 : 0);
}

function setDestinationVisit(place, minutes) {
  const length = $('destination-stay');
  const shown = Boolean(place?.visitMin || minutes);
  $('destination-visit').hidden = !shown;
  setStay(length, place, minutes);
  if (!shown) length.value = '';
}

function addWaypoint(place, stay, focus = true) {
  const row = element('div', 'endpoint');
  const item = field(row, 'waypoint', '途经地');
  const remove = element('button', 'remove-waypoint', '×');
  remove.type = 'button';
  remove.setAttribute('aria-label', '移除途经地');
  remove.addEventListener('click', () => {
    if (lastField === item) lastField = null;
    waypoints = waypoints.filter((entry) => entry !== item);
    row.remove();
    changed();
  });
  const stayLabel = element('label', 'waypoint-stay', '停留');
  const bridgeHint = element('span', 'waypoint-bridge');
  const length = element('input');
  length.type = 'number';
  length.min = '0';
  length.max = '180';
  setStay(length, place, stay);
  length.addEventListener('input', () => { length.dataset.automatic = 'false'; });
  length.addEventListener('input', changed);
  stayLabel.append(length, '分钟');
  item.stay = length;
  item.bridgeHint = bridgeHint;
  row.append(remove, stayLabel, bridgeHint);
  waypoints.push(item);
  $('waypoints').append(row);
  item.set(place);
  if (focus) item.input.focus();
  return item;
}

function limit(id) {
  return $(id).value === '' ? undefined : Number($(id).value);
}

function queryPlace(control) {
  if (!control.value && control.input.value.trim()) {
    const target = control.input.value.trim();
    const same = lookup(target).filter((p) => p.key === normalized(target));
    if (same.length === 1 || same[0]?.station) {
      control.set(same[0]);
      if (control.stay) setStay(control.stay, same[0]);
      if (control === destination) setDestinationVisit(same[0]);
    }
  }
  return control.value;
}

function query() {
  return {
    from: queryPlace(origin), to: queryPlace(destination),
    via: waypoints.map((entry) => {
      const place = queryPlace(entry);
      return place && { ...place, stayMin: Number(entry.stay.value) || 0 };
    }),
    when: $('depart').value, arriveBy: $('arrive-by').value, finishBy: $('finish-by').value, mode,
    sliders: Object.fromEntries(SLIDER_DEFS.map(({ key }) => [key, Number($(key).value)])),
    maxWait: limit('max-wait'),
    budget: Number($('tour-budget').value), stay: limit('tour-stay'), destinationStayMin: limit('destination-stay'),
  };
}

const map = new RouteMap($('map'), $('map-scale'), (place) => {
  if (!mapTarget) return;
  if (!inMapRange(place)) {
    const note = '请选择上海及周边线网范围内的地点。';
    if (panel === 'meetup') $('meetup-status').textContent = note;
    else message(note, true);
    return;
  }
  const target = mapTarget;
  target.set(place);
  if (target === destination) setDestinationVisit(place);
  if (target.stay) setStay(target.stay, place);
  if (target === origin) setMapTarget(destination);
  else setMapTarget(null);
  target.didEdit?.();
  changed();
});

function inMapRange(place) {
  return place.lon >= 120.8 && place.lon <= 122.25 && place.lat >= 30.6 && place.lat <= 32;
}

function setMapTarget(control) {
  mapTarget?.mapButton?.setAttribute('aria-pressed', 'false');
  mapTarget = control;
  mapTarget?.mapButton?.setAttribute('aria-pressed', 'true');
  $('map-select').setAttribute('aria-pressed', String(Boolean(control && !control.mapButton)));
  $('map').classList.toggle('picking', Boolean(control));
  $('map-subtitle').textContent = control ? `点击地图选择${control.title}，或按回车选中心点` : mapCaption;
}
$('map').addEventListener('keydown', (event) => {
  if (event.key === 'Escape' && mapTarget) {
    const button = mapTarget.mapButton;
    setMapTarget(null);
    button?.focus();
  }
});

function message(text, error = false) {
  $('form-message').textContent = text;
  $('form-message').classList.toggle('error', error);
}

function changed() {
  if (state && panel === 'manual') message('行程条件已修改，重新规划后更新路线。');
}

function setSliders(sliders) {
  for (const { key } of SLIDER_DEFS) {
    if (Number.isFinite(sliders[key])) {
      $(key).value = Math.max(0, Math.min(100, sliders[key]));
      $(key + '-value').value = $(key).value;
    }
  }
}

for (const definition of SLIDER_DEFS) {
  const { key, name, lo, hi } = definition;
  const row = element('div', 'slider');
  const label = element('label', null, name);
  label.htmlFor = key;
  const input = element('input');
  input.type = 'range';
  input.id = key;
  input.min = '0';
  input.max = '100';
  input.title = lo + ' / ' + hi;
  const output = element('output');
  output.id = key + '-value';
  output.htmlFor = key;
  input.addEventListener('input', () => { output.value = input.value; changed(); });
  row.append(label, input, output);
  $('sliders').append(row);
}

function setMode(id) {
  const preset = modeById(id);
  mode = preset.id;
  if ($('destination-stay').dataset.automatic === 'true') setDestinationVisit(destination.value);
  for (const item of waypoints) {
    if (item.stay.dataset.automatic === 'true') setStay(item.stay, item.value);
  }
  setSliders(preset.sliders);
  for (const button of $('modes').children) button.setAttribute('aria-pressed', String(button.dataset.mode === mode));
  $('tour-controls').hidden = mode !== 'tour';
  for (const control of $('tour-controls').querySelectorAll('input')) control.disabled = mode !== 'tour';
}

for (const preset of MODES) {
  const button = element('button');
  button.type = 'button';
  button.dataset.mode = preset.id;
  button.title = preset.desc;
  button.setAttribute('aria-description', preset.desc);
  button.textContent = preset.name;
  button.addEventListener('click', () => {
    if (mode === preset.id) return;
    const accessibilityChanged = mode === 'care' || preset.id === 'care';
    setMode(preset.id);
    if (!accessibilityChanged) return changed();
    routeVersion++;
    discoveryVersion++;
    state = undefined;
    $('submit-route').disabled = !ready;
    clearActivityResults('manual', '');
    void planRoutes();
  });
  $('modes').append(button);
}
setMode(mode);

$('add-waypoint').addEventListener('click', () => { addWaypoint(); changed(); });
$('swap').addEventListener('click', () => {
  const fromText = origin.input.value;
  const toText = destination.input.value;
  const from = origin.value;
  origin.set(destination.value);
  destination.set(from);
  setDestinationVisit(from);
  origin.input.value = toText;
  destination.input.value = fromText;
  const reversed = waypoints.toReversed();
  waypoints = reversed;
  for (const entry of reversed) $('waypoints').append(entry.root);
  changed();
});
$('map-select').addEventListener('click', () => {
  if (mapTarget) {
    setMapTarget(null);
    return;
  }
  const field = lastField && (waypoints.includes(lastField) || lastField === destination) ? lastField : origin;
  setMapTarget(field);
  $('map').focus({ preventScroll: true });
  $('map-stage').scrollIntoView({ block: 'nearest' });
});
$('zoom-in').addEventListener('click', () => map.zoom(1.28));
$('zoom-out').addEventListener('click', () => map.zoom(1 / 1.28));
$('fit-route').addEventListener('click', () => map.fit());
$('destination-stay').addEventListener('input', (event) => { event.target.dataset.automatic = 'false'; });
for (const id of ['depart', 'arrive-by', 'finish-by', 'max-wait', 'tour-budget', 'tour-stay', 'destination-stay']) {
  $(id).addEventListener('input', changed);
}

function writeQuery(active) {
  origin.set(active.from);
  destination.set(active.to);
  setDestinationVisit(active.to, active.destinationStayMin || 0);
  $('depart').value = active.when;
  $('arrive-by').value = active.arriveBy || '';
  const finish = $('finish-by');
  finish.value = active.finishBy || '';
  if (finish.value) {
    finish.closest('.limits').open = true;
    finish.closest('.preferences').open = true;
  }
  setMode(active.mode);
  setSliders(active.sliders);
  $('max-wait').value = active.maxWait ?? '';
  $('tour-budget').value = active.budget;
  $('tour-stay').value = active.stay ?? '';
  for (const entry of waypoints) entry.root.remove();
  waypoints = [];
  for (const p of active.via) addWaypoint(p, p.stayMin, false);
}

function pill(leg) {
  const p = element('span', 'line-pill', leg.lineName);
  p.style.setProperty('--line-color', leg.color);
  return p;
}

function cardMetrics(metrics) {
  const row = element('span', 'card-metrics');
  for (const [label, value] of metrics) {
    const metric = element('span', 'card-metric');
    const amount = element('strong', 'metric-value');
    amount.append(value);
    metric.append(element('span', 'metric-label', label), amount);
    row.append(metric);
  }
  return row;
}

function durationValue(minutes) {
  const duration = document.createDocumentFragment();
  for (const [, digits, unit] of fmtMin(minutes).matchAll(/([<\d]+)([^<\d]+)/g)) {
    duration.append(digits, element('span', 'metric-unit', unit));
  }
  return duration;
}

function fareText(plan) {
  if (plan.fareUnknown && !plan.fare) return '待核对';
  if (plan.fareMin != null && plan.fareMin < plan.fare) return `¥${plan.fareMin}–${plan.fare}`;
  return `¥${plan.fare}`;
}

const tripMetrics = (plan) => cardMetrics([['交通用时', durationValue(travelMinutes(plan))],
  [plan.fareUnknown && plan.fare ? '已知费用' : plan.bikeM ? '估算费用' : '估算票价', fareText(plan)]]);

function stopTimes(plan) {
  if (!plan.visitMin && !plan.venueWaitMin) return [];
  return [plan.visitMin > 0 && `停留 ${fmtMin(plan.visitMin)}`,
    plan.venueWaitMin > 0 && `等开放 ${fmtMin(plan.venueWaitMin)}`,
    `全程共 ${fmtMin(plan.totalMin)}`].filter(Boolean);
}
const busWaitSource = { suishenxing: '随申行到站', amap: '高德到站', frequency: '本地班距估算',
  observed: '公开班距参考', reference: '候车仅供参考' };
const providerName = { suishenxing: '随申行', amap: '高德' };

function routeCard(plan, index) {
  const button = element('button', 'route-card');
  button.type = 'button';
  button.setAttribute('aria-pressed', String(index === state.selected));
  const lines = element('span', 'line-list');
  const seen = new Set();
  for (const leg of plan.legs) {
    if (['ride', 'bus'].includes(leg.type) && !seen.has(leg.line)) {
      seen.add(leg.line);
      lines.append(pill(leg));
    }
  }
  if (plan.bikeM) lines.append(pill({ lineName: '共享单车', color: '#087b66' }));
  if (!seen.size && !plan.bikeM) lines.append(element('span', 'line-pill', '步行'));
  const facts = element('span', 'card-facts');
  facts.append(element('span', null, `${fmtClock(plan.destinationArrivalClock)} 到`),
    element('span', null, `步行 ${fmtDist(plan.walkM)}`));
  if (seen.size) facts.append(element('span', null, plan.transfers ? `换乘 ${plan.transfers} 次` : '直达'));
  if (plan.bikeM) facts.append(element('span', null, `骑行 ${fmtDist(plan.bikeM)}`));
  if (plan.legs.some(leg => leg.snapFallback)) facts.append(element('span', 'route-reference', '含估算接驳'));
  if (plan.referenceBuses) facts.append(element('span', 'route-reference', '公交仅供参考'));
  if (plan.busAccessUnknown) facts.append(element('span', 'route-reference', '公交无障碍待核实'));
  for (const note of stopTimes(plan)) facts.append(element('span', null, note));
  if (plan.arriveClock > plan.destinationArrivalClock) facts.append(element('span', null, `${fmtClock(plan.arriveClock)} 结束`));
  const heading = element('span', 'card-heading');
  heading.append(lines);
  const badge = [!index && '推荐', routeHighlight(plan, state.plans)].filter(Boolean).join(' · ');
  if (badge) heading.append(element('span', 'card-tag', badge));
  button.append(heading, tripMetrics(plan), facts);
  button.addEventListener('click', () => {
    selectPlan(index);
    $('routes').children[index]?.focus({ preventScroll: true });
  });
  return button;
}

function legText(leg) {
  if (leg.type === 'station') {
    const gate = leg.gate || '站口待确认';
    const entry = leg.kind === 'entry';
    return [leg.station + ' · ' + (entry ? gate + ' → 站台' : '站台 → ' + gate),
      (entry ? '进站' : '出站') + '估算 ' + fmtMin(leg.sec / 60) + ' · 站内约 ' + fmtDist(leg.m)
      + (leg.fallback ? '（参考距离）' : '（按线路站点与站口位置估算）') + (entry ? ' · 含安检、过闸及上下楼' : ' · 含过闸及上下楼')];
  }
  if (leg.type === 'bus') {
    const fare = leg.fareRange ? `票价 ${fareText({ fare: leg.fareRange[1], fareMin: leg.fareRange[0] })}` : '票价待核对';
    return [`公交 ${leg.lineName} · ${leg.from} → ${leg.to}`,
      [`${fmtClock(leg.departClock)} 上车 · 往 ${leg.direction} · ${leg.stops} 站`,
        `候车约 ${Math.round(leg.waitSec / 60)} 分钟`, busWaitSource[leg.waitSource],
        `车上约 ${fmtMin(leg.sec / 60)}（${leg.calibratedTiming ? '区间资料参考' : '按距离估算'}）`,
        leg.busWindowUnknown ? '首末班待核对' : '', fare, leg.busAccessUnknown ? '低地板车辆及无障碍上下车条件待核实' : '',
        leg.approximateGeometry ? '部分区间线形估算' : ''].filter(Boolean).join(' · ')];
  }
  if (leg.type === 'bike') {
    const fare = fareText({ fare: leg.fareRange[1], fareMin: leg.fareRange[0] });
    return [`共享单车 · ${leg.from} → ${leg.to}`,
      [`${fmtDist(leg.m)} · ${fmtMin(leg.sec / 60)}（含取还车） · ${fare}`,
        leg.pickupConfirmed ? '已查到附近车源' : '车源待确认', leg.returnConfirmed ? '已查到还车信息' : '还车点以运营方为准',
        ...leg.bikeInfoSources.map((provider) => providerName[provider])].join(' · ')];
  }
  if (leg.type === 'ride') {
    return [`${leg.lineName} · ${leg.from} → ${leg.to}`,
      `${fmtClock(leg.departClock)} 上车 · ${/圈$/.test(leg.direction) ? leg.direction : '往 ' + leg.direction} · ${leg.stops} 站 · ${fmtMin(leg.sec / 60)}${leg.waitSec > 1 ? ' · 预计候车 ' + fmtMin(leg.waitSec / 60) : ''}`];
  }
  if (leg.type === 'stop') {
    const action = leg.activity || (leg.venue ? '游玩' : '停留');
    const timing = [`${fmtClock(leg.departClock)} 到达`];
    if (leg.waitBeforeSec > 1) timing.push(`等开放 ${fmtMin(leg.waitBeforeSec / 60)}`);
    if (leg.staySec) timing.push(`${fmtClock(leg.visitStartClock)}–${fmtClock(leg.arriveClock)} ${action} ${fmtMin(leg.staySec / 60)}`);
    if (leg.venue && leg.staySec) timing.push(leg.hoursChecked ? '已按 OSM 常规时段核对' : '开放时间待核实');
    return [`${leg.destination ? '目的地' : '途经'} ${leg.from}`, timing.join(' · ')];
  }
  if (leg.type === 'transfer') return [`${leg.station} · ${leg.mode || '站内'}换乘`, `${fmtDist(leg.m)} · ${fmtMin(leg.sec / 60)}`];
  const gate = leg.gate ? (leg.kind === 'access' ? '从 ' + leg.gate + ' 进站' : '从 ' + leg.gate + ' 出站')
    : leg.stationAccessApprox ? '站口位置待核对' : '';
  const method = leg.osm ? '' : '估算接驳';
  const steps = leg.stepM > 1 ? '含台阶' : '';
  const snap = leg.snapFallback || leg.snapM > 25 ? `含约 ${fmtDist(leg.snapM)} 的短接驳估算` : '';
  const target = leg.placeAccess && leg.kind === 'egress' ? `${leg.to}（${leg.placeAccess}）` : leg.to;
  const source = leg.placeAccess && leg.kind === 'access' ? `从 ${leg.placeAccess} 接驳` : '';
  return [`步行至 ${target}`, [fmtDist(leg.m), fmtMin(leg.sec / 60), source, gate, method, steps, snap].filter(Boolean).join(' · ')];
}

function amapComparison(plan, places) {
  const segments = comparisonSegments(plan, places);
  const section = element('div', 'amap-comparison');
  const controls = element('div', 'amap-controls');
  const select = element('select');
  select.setAttribute('aria-label', '选择要与高德对照的路段');
  segments.forEach(({ from, to }, index) => {
    const option = element('option', null, `${from.name} → ${to.name}`);
    option.value = index;
    select.append(option);
  });
  const button = element('button', 'button secondary', '高德公交对照');
  button.type = 'button';
  const status = element('p', 'hint');
  status.setAttribute('role', 'status');
  select.addEventListener('change', () => { status.textContent = ''; });
  button.addEventListener('click', async () => {
    const segment = segments[Number(select.value)];
    select.disabled = button.disabled = true;
    status.textContent = '正在查询高德公交路线…';
    const result = await compareAmap(segment);
    select.disabled = button.disabled = false;
    if (result.status !== 'ok') {
      status.textContent = { unconfigured: '尚未配置高德 Web 服务 Key。', empty: '高德未返回该路段的公交方案。',
        unavailable: '暂时无法获取高德公交路线。' }[result.status];
      return;
    }
    const { minutes, walkM, fare, lines } = result.plan;
    status.textContent = [`此段本地方案 ${fmtMin(segment.minutes)}`, `高德当前参考 ${fmtMin(minutes)}`,
      walkM != null && `步行 ${fmtDist(walkM)}`, fare != null && `¥${fare}`, lines.join(' → ')].filter(Boolean).join(' · ');
  });
  if (segments.length > 1) controls.append(select);
  controls.append(button);
  section.append(controls, status);
  return section;
}

function renderTimeline(plan, { detour = false, modelName, reason, comparison } = {}) {
  const timeline = $('timeline');
  timeline.hidden = !plan;
  timeline.replaceChildren();
  if (!plan) return;
  for (const link of estimatedAccess(plan)) {
    timeline.append(element('p', 'hint', '「' + link.name + '」与附近道路之间约 ' + fmtDist(link.meters)
      + ' 为估算步行，已计入用时。请核对实际出入口和通行条件。'));
  }
  const details = element('details');
  if (detour) details.open = true;
  details.append(element('summary', null, detour ? '顺路行程明细' : '查看行程明细'));
  if (reason) details.append(element('p', 'timeline-reason', reason));
  const stats = [`${fmtClock(plan.departClock)} 出发`, `${fmtClock(plan.destinationArrivalClock)} 到达`,
    `交通用时 ${fmtMin(travelMinutes(plan))}`, ...stopTimes(plan),
    `其中候车 ${plan.waitSec > 1 ? fmtMin(plan.waitSec / 60) : '0分'}`,
    `预留约 ${Math.ceil(plan.bufferMin)} 分钟`];
  if (plan.arriveClock > plan.destinationArrivalClock) stats.push(`${fmtClock(plan.arriveClock)} 游玩结束`);
  if (plan.fare > 0 || plan.fareUnknown) stats.push(`${plan.fareUnknown ? '部分票价待核对 · 已知费用' : '估算费用'} ${fareText(plan)}`);
  details.append(element('p', 'hint', stats.join(' · ')));
  if (plan.accessibility?.uses.length) {
    const facilities = element('div', 'facility-detail');
    const date = facilityDate(plan);
    facilities.append(element('strong', null, date ? '车站设施 · ' + date : '车站设施'));
    const action = { access: '进站', transfer: '换乘', egress: '出站' };
    for (const fact of plan.accessibility.uses) {
      const lineLabel = (line) => line === 'PJ' ? '浦江线' : line.split('-')[0] + '号线';
      const lines = [...new Set([fact.line, fact.toLine].filter(Boolean).map(lineLabel))].join(' / ');
      const row = element('div');
      row.append(element('b', null, fact.station + ' · ' + lines + ' · ' + action[fact.action]),
        element('p', 'hint', facilityDetail(fact).join('；') + '。'));
      facilities.append(row);
    }
    details.append(facilities);
  }
  const list = element('ol');
  for (const leg of plan.legs) {
    const [title, subtitle] = legText(leg);
    const li = element('li');
    if (leg.color) li.style.setProperty('--leg-color', leg.color);
    li.append(element('span', null, title), element('small', null, subtitle));
    list.append(li);
  }
  details.append(list);
  if (plan.legs.some((leg) => leg.type === 'ride' && leg.estimatedWindow)) details.append(element('p', 'hint', '本方案含推算的地铁服务窗口。'));
  const onlineExplanation = modelName && currentAiMode() === 'online';
  const explain = element('button', 'text-button', onlineExplanation ? '用在线模型解释' : '解释这一方案');
  explain.type = 'button';
  const explanation = element('p', 'hint');
  explanation.setAttribute('role', 'status');
  explain.addEventListener('click', async () => {
    explain.disabled = true;
    try {
      explanation.textContent = onlineExplanation && currentAiMode() === 'online'
        ? await createModelClient().explain(plan) : await localHelp.explain(plan);
    } catch (error) {
      explanation.textContent = error.message;
    } finally {
      explain.disabled = false;
    }
  });
  details.append(explain, explanation);
  if (comparison?.length > 1 && plan.totalMin > 0) details.append(amapComparison(plan, comparison));
  timeline.append(details);
}

function updateModeLegend(legs = []) {
  for (const kind of ['bus', 'bike']) document.querySelector(`.map-legend [data-kind="${kind}"]`).hidden = !legs.some((leg) => leg.type === kind);
}

function activityModes(plans) {
  const routed = plans.filter(Boolean);
  return [routed.some((plan) => plan.legs.some((leg) => leg.type === 'bus')) && '公交',
    routed.some((plan) => plan.bikeM) && '共享单车', routed.some((plan) => plan.referenceBuses) && '公交仅供参考'].filter(Boolean);
}

function displayPlan(plan, via, detour) {
  const { from, to, mode, modelName } = state.query;
  const places = [from, ...via, to].filter(Boolean);
  map.setRoute(plan, places);
  updateModeLegend(plan?.legs);
  mapCaption = detour ? `顺路游览 · ${detour}` : plan ? `${placeLabel(from)} → ${placeLabel(to)}` : '';
  if (!mapTarget) $('map-subtitle').textContent = mapCaption;
  const reason = plan && !detour ? reasonForRoute(plan, state.plans, mode) : undefined;
  renderTimeline(plan, { detour: Boolean(detour), modelName, reason, comparison: places });
}

function selectPlan(index, promote = false) {
  state.selected = index;
  const { query: active, plans } = state;
  $('routes').replaceChildren(...plans.map(routeCard));
  displayPlan(plans[index], active.via);
  if (plans[index].multimodal) {
    discoveryVersion++;
    $('discover').hidden = true;
    return;
  }
  return showDiscovery(plans[index], promote);
}

function previewDiscovery(option) {
  for (const button of $('routes').children) button.setAttribute('aria-pressed', 'false');
  displayPlan(option.plan, option.via, option.stop.name);
}

async function showDiscovery(base, promote) {
  const id = ++discoveryVersion;
  $('discover').hidden = state?.query.mode !== 'tour' || !base;
  $('discover-items').replaceChildren();
  if ($('discover').hidden) return;
  const { query: active, request } = state;
  $('discover-budget').textContent = `比不加景点的最快方案最多多用 ${active.budget} 分钟`;
  if (active.stay && active.budget < active.stay) {
    $('discover-status').textContent = '额外时间低于设置的景点停留时长。';
    return;
  }
  $('discover-status').textContent = active.guide?.wide || active.budget >= 55
    ? '正在查找景点两侧可下车和重新上车的车站…' : '正在尝试把沿途景点加入行程…';
  try {
    const cached = state.discoveries;
    const reference = quickestRoute(state.metro.all) ?? base;
    if (!cached.has(reference)) {
      cached.set(reference, requestWorker('discover', { request, base: reference, budget: active.budget, stay: active.stay, guide: active.guide })
        .catch((error) => { cached.delete(reference); throw error; }));
    }
    const options = await cached.get(reference);
    if (id !== discoveryVersion) return;
    $('discover-status').textContent = options.length ? '已重新计算下车步行、游玩、重新上车和到达时间。'
      : '在当前时间预算和精选地点中，未找到可安排的停留。';
    if (promote && options.length) previewDiscovery(options[0]);
    for (const option of options) {
      const card = element('article', 'discover-card');
      const difference = Math.round(option.addedMin);
      const extra = difference >= 0 ? `多用约 ${difference} 分钟` : `早到约 ${-difference} 分钟`;
      const { visit } = option;
      const arrival = fmtClock(visit.departClock);
      const start = fmtClock(visit.visitStartClock);
      const end = fmtClock(visit.arriveClock);
      const check = visit.hoursChecked ? '已核对 OSM 常规时段' : '开放时间待核实';
      const time = visit.waitBeforeSec > 1 ? `${arrival} 到访，${start}–${end} 游玩` : `${arrival}–${end} 游玩`;
      card.append(element('h3', null, option.stop.name), element('p', 'hint', time),
        element('p', 'hint', `${extra} · ${fmtClock(option.plan.destinationArrivalClock)} 到达 · ${check}`));
      if (option.bridge) {
        const { alightLine, boardLine, alightStation, boardStation, walkM } = option.bridge;
        const route = `${alightLine}在${alightStation}下车，游玩后步行到${boardStation}乘${boardLine}。`;
        card.append(element('p', 'bridge-summary', route + `两段步行约 ${fmtDist(walkM)}。`));
      }
      if (active.source === 'ai') card.append(element('p', 'discovery-reason', '理由：' + reasonForVisit(option, options)));
      const actions = element('div', 'discover-actions');
      const view = element('button', 'text-button', '查看地图');
      view.type = 'button';
      view.addEventListener('click', () => {
        previewDiscovery(option);
        $('map-title').scrollIntoView({ block: 'nearest' });
      });
      const add = element('button', 'text-button', '加入行程');
      add.type = 'button';
      add.addEventListener('click', () => {
        const withStop = { ...active, via: option.via, autoTour: false, discoveryFinish: option.finishDeadline };
        writeQuery(withStop);
        if (active.source === 'ai') {
          lastAiQuery = withStop;
          renderAiSummary(withStop);
        }
        void runPlan(withStop).catch((error) => message(error.message, true));
      });
      actions.append(view, add);
      card.append(actions);
      $('discover-items').append(card);
    }
    return promote ? options[0] : undefined;
  } catch {
    if (id === discoveryVersion) $('discover-status').textContent = '顺路方案暂时无法计算。';
  }
}

function updateRouteTabs() {
  $('route-options').setAttribute('aria-labelledby', `route-${routeMode}`);
  for (const mode of ['metro', 'comprehensive']) {
    const tab = $(`route-${mode}`);
    tab.tabIndex = routeMode === mode ? 0 : -1;
    tab.setAttribute('aria-selected', String(routeMode === mode));
  }
}

async function renderRouteMode(active, promote = false) {
  updateRouteTabs();
  const selected = routeMode;
  let result = active.metro;
  let note = '';
  if (selected === 'comprehensive') {
    $('results-status').textContent = active.request.accessibility ? '正在计算公交接驳…' : '正在计算公交和单车接驳…';
    $('routes').replaceChildren();
    displayPlan(null, active.query.via);
    $('discover').hidden = true;
    active.comprehensive ??= requestWorker('comprehensive', { request: active.request, metro: active.metro })
      .catch(() => ({ plans: active.metro.plans, missing: [active.request.accessibility ? '公交' : '公交和共享单车'] }));
    result = await active.comprehensive;
    if (routeMode !== selected || active !== state || active.version !== routeVersion) return;
    note = result.missing?.length ? `${result.missing.join('、')}数据暂不可用。` : '';
  }
  if (active !== state || active.version !== routeVersion) return;
  active.plans = result.plans;
  const { closedVisits, disconnectedWalking } = active.metro.diagnostics;
  $('results-status').textContent = result.plans.length ? note : closedVisits.length
    ? `${closedVisits.join('、')} 的已知开放时段排不下这次游玩。可调整出发或游玩时间。`
    : disconnectedWalking ? accessFailure(active.metro.diagnostics, active.request)
      : '当前出发时间和限制下没有找到路线。可以调整出发时间或时间限制。';
  if (result.plans.length) return selectPlan(0, promote);
  $('routes').replaceChildren();
  displayPlan(null, active.query.via);
}

function chooseRouteMode(choice) {
  routeMode = choice;
  discoveryVersion++;
  updateRouteTabs();
  if (panel === 'goal' || panel === 'meetup') {
    if (activityResult?.version === routeVersion) void renderActivityMode(activityResult);
  } else if (state?.version === routeVersion) void renderRouteMode(state);
}

for (const choice of ['metro', 'comprehensive']) {
  const tab = $(`route-${choice}`);
  tab.addEventListener('click', () => chooseRouteMode(choice));
  tab.addEventListener('keydown', (event) => {
    if (!['ArrowLeft', 'ArrowRight', 'Home', 'End'].includes(event.key)) return;
    event.preventDefault();
    const other = event.key === 'Home' ? 'metro' : event.key === 'End' ? 'comprehensive'
      : choice === 'metro' ? 'comprehensive' : 'metro';
    chooseRouteMode(other);
    $(`route-${other}`).focus();
  });
}

async function runPlan(submitted) {
  const request = routingRequest(submitted);
  if (state && state.request.accessibility !== request.accessibility) {
    state = undefined;
    clearActivityResults(panel, '');
  }
  setMapTarget(null);
  const version = ++routeVersion;
  discoveryVersion++;
  $('results-title').textContent = '路线方案';
  updateRouteTabs();
  $('activity-detail').hidden = true;
  $('discover').hidden = true;
  $('results-meta').textContent = '';
  $('submit-route').disabled = true;
  $('results-status').textContent = '正在计算路线…';
  try {
    const result = await requestWorker('route', { request });
    if (version !== routeVersion) return;
    state = { query: submitted, request, version, metro: result, plans: result.plans, selected: -1, discoveries: new Map() };
    const active = state;
    const discovery = renderRouteMode(active, submitted.autoTour);
    if (submitted.autoTour || routeMode === 'comprehensive') result.recommendedTour = await discovery;
    return { ...result, plans: active.plans };
  } catch (error) {
    if (version !== routeVersion) return;
    $('results-status').textContent = error.message || '路线计算出错。';
    throw error;
  } finally {
    if (version === routeVersion) $('submit-route').disabled = false;
  }
}

async function planRoutes() {
  if (!ready || !form.reportValidity()) return;
  try {
    message('');
    await runPlan(query());
  } catch (error) {
    message(error.message, true);
  }
}

form.addEventListener('submit', (event) => { event.preventDefault(); void planRoutes(); });

function activatePanel(name) {
  const crossesFeature = panel !== name && (panels.indexOf(name) >= 2 || panels.indexOf(panel) >= 2);
  panel = name;
  for (const entry of panels) {
    const tab = $(entry + '-tab');
    tab.setAttribute('aria-selected', String(entry === name));
    tab.tabIndex = entry === name ? 0 : -1;
    $(entry + '-panel').hidden = entry !== name;
  }
  if (panel !== 'manual') setMapTarget(null);
  if (crossesFeature) {
    routeVersion++;
    discoveryVersion++;
    $('submit-route').disabled = !ready;
    clearActivityResults(name, '');
    if (name === 'meetup') showMeetupPins();
    if (name === 'manual' && ready) void planRoutes();
  }
}

for (const [i, entry] of panels.entries()) {
  $(entry + '-tab').addEventListener('click', () => activatePanel(entry));
  $(entry + '-tab').addEventListener('keydown', (event) => {
    if (!['ArrowLeft', 'ArrowRight', 'Home', 'End'].includes(event.key)) return;
    event.preventDefault();
    const target = event.key === 'Home' ? panels[0] : event.key === 'End' ? panels.at(-1)
      : panels[(i + (event.key === 'ArrowLeft' ? -1 : 1) + panels.length) % panels.length];
    activatePanel(target);
    $(target + '-tab').focus();
  });
}

function clearActivityResults(kind, status) {
  activityResult = undefined;
  $('results-title').textContent = { goal: '行程方案', meetup: '会合地点' }[kind] || '路线方案';
  $('results-meta').textContent = '';
  updateRouteTabs();
  updateModeLegend();
  $('results-status').textContent = status;
  $('routes').replaceChildren();
  $('discover').hidden = true;
  $('discover-items').replaceChildren();
  for (const id of ['timeline', 'activity-detail']) {
    $(id).hidden = true;
    $(id).replaceChildren();
  }
  mapCaption = '';
  setMapTarget(null);
  map.setRoute(null, []);
}

function showMeetupPins() {
  const pins = people.flatMap((person, i) => person.value ? [{ ...person.value, pinMark: String(i + 1) }] : []);
  if (meetupPlace.value) pins.push({ ...meetupPlace.value, pinMark: '会' });
  map.setRoute(null, pins, false);
}

function updateMeetupDraft() {
  if (panel !== 'meetup') return;
  routeVersion++;
  activityResult = undefined;
  updateModeLegend();
  $('routes').replaceChildren();
  $('timeline').hidden = true;
  $('activity-detail').hidden = true;
  $('results-meta').textContent = '';
  $('results-status').textContent = '';
  const chosen = Boolean(meetupPlace.value || meetupPlace.input.value.trim());
  $('meetup-type').disabled = chosen;
  $('submit-meetup').textContent = chosen ? '核算会合路线' : '寻找会合地点';
  $('meetup-status').classList.remove('error');
  $('meetup-status').textContent = '';
  showMeetupPins();
}

function activityCard(name, metrics, facts, reason) {
  const card = element('button', 'route-card activity-card');
  card.type = 'button';
  card.setAttribute('aria-pressed', 'false');
  card.append(element('strong', 'activity-title', name));
  if (metrics) card.append(metrics);
  card.append(element('span', 'card-facts', facts));
  if (reason) card.append(element('span', 'card-reason', reason));
  return card;
}

function selectedButton(container, button) {
  for (const child of container.children) child.setAttribute('aria-pressed', String(child === button));
}

function chosenPlace(control) {
  if (control.mapButton && !control.value) {
    const coordinates = /^\s*(-?\d{1,3}(?:\.\d+)?)\s*[,，\s]\s*(-?\d{1,3}(?:\.\d+)?)\s*$/.exec(control.input.value);
    if (coordinates) {
      const [lon, lat] = coordinates.slice(1).map(Number);
      const place = { name: `地图点 ${lon.toFixed(4)}, ${lat.toFixed(4)}`, lon, lat };
      if (!inMapRange(place)) throw new Error(`${control.title}的经纬度不在上海及周边线网范围内。`);
      control.set(place);
    }
  }
  const place = queryPlace(control);
  if (!place && control.input.value.trim()) throw new Error(`请从搜索建议中确认${control.title}。`);
  return place;
}

function goalPlace(name) {
  if (!name) return null;
  const key = normalized(name);
  const matches = slotMatches(name);
  return matches.find((p) => p.station && [p.key, p.key + '站', p.key + '地铁站'].includes(key))
    || (matches.length === 1 && (matches[0].key === key || branchMatches(matches[0], key)) ? matches[0] : null);
}

function goalEndpoints(text) {
  const compact = text.normalize('NFKC');
  const candidates = mentionedPlaces(compact).map(({ id }) => placesById.get(id));
  const after = (pattern, before) => {
    const match = pattern.exec(compact);
    if (!match) return '';
    const fragment = match[1].trim();
    const key = normalized(fragment);
    const exact = candidates.find((p) => key.startsWith(p.key) || (before && key.endsWith(p.key)));
    if (exact) return exact.locationHint && branchMatches(exact, key) ? fragment : exact.name;
    if (!before && fragment.length <= 24) return fragment.replace(/(?:出发|开始|附近|结束)$/, '');
    return '';
  };
  const explicitDestination = after(/(?:最后(?:要)?(?:到|回到?|返回)|终点(?:是|在)?|(?:结束后|晚饭后)回到?)\s*([^，。；,;\n]+)/);
  const multipleStops = /再(?:去|到|逛|看)|然后|接着|依次|先.{1,36}后/.test(compact);
  const travelOnly = !/游玩|游览|逛|参观|停留|玩|喝咖啡|吃饭/.test(compact);
  return {
    from: after(/(?:从|由)\s*([^，。；,;\n]+?)(?=出发|开始|前往|去|到|[，。；,;\n]|$)/)
      || after(/^[^，。；,;\n]*?([^，。；,;\s]+)出发/, true),
    to: /^(?:起点|出发地|原处)/.test(explicitDestination) ? '' : explicitDestination
      || (!multipleStops && travelOnly ? after(/(?:从|由)[^，。；,;\n]+?(?:到|去|前往)\s*([^，。；,;\n]+)/) : ''),
  };
}

function guideTime(now) {
  const today = now.slice(0, 10);
  if (now.slice(11) < '10:30') return today + 'T10:30';
  if (now.slice(11) < '17:30') return now;
  const tomorrow = new Date(Date.parse(today + 'T00:00:00Z') + 86_400_000).toISOString().slice(0, 10);
  return tomorrow + 'T10:30';
}

function goalDeparture(now, inferred, arriveBy) {
  if (!arriveBy) return inferred || guideTime(now);
  const date = arriveBy.slice(0, 10);
  if (date === now.slice(0, 10) && (!inferred || inferred >= arriveBy || inferred < now)) return now;
  if (inferred && inferred < arriveBy) return inferred;
  const start = Math.max(Date.parse(date + 'T00:00Z'), Date.parse(arriveBy + 'Z') - 120 * 60_000);
  return new Date(Math.min(start, Date.parse(date + 'T10:30Z'))).toISOString().slice(0, 16);
}

function mentionedBy(text, name) {
  const key = normalized(name || '');
  return key.length >= 2 && text.includes(key);
}

function goalNamedStops(instruction, candidates, from, to, modelStops) {
  const text = normalized(instruction);
  const endpoints = [from, to].filter(Boolean);
  const matches = candidates.map(({ id }) => placesById.get(id)).filter((p) => p.key.length >= 3
    && activityNames[p.c] && !endpoints.some((end) => end.name === p.name || haversine(end.lon, end.lat, p.lon, p.lat) < 2));
  const used = new Set();
  const exact = matches.filter((p) => {
    if (used.has(p.key) || matches.some((other) => other.key.length > p.key.length && other.key.includes(p.key))) return false;
    if (p.locationHint && matches.some((other) => other !== p && other.key === p.key)) {
      const branches = matches.filter((other) => other.key === p.key
        && [other.address, other.locationHint?.split('地铁站')[0], other.d].some((value) => mentionedBy(text, value)));
      if (branches.length !== 1) throw new Error(`「${p.name}」有多家分店，请补充门店地址或附近地铁站。`);
      if (branches[0] !== p) return false;
    }
    used.add(p.key);
    return true;
  });
  const model = new Map((modelStops ?? []).map((stop) => [stop.placeId, stop]));
  const modelPlaces = Array.from(model.keys(), (id) => placesById.get(id)).filter((p) => p && p.c !== 'metro'
    && !exact.some((spot) => spot.locationHint && spot.key === p.key && spot !== p)
    && (mentionedBy(text, p.name) || mentionedBy(text, model.get(p.id)?.mentionedAs))
    && !endpoints.some((end) => end.name === p.name || haversine(end.lon, end.lat, p.lon, p.lat) < 2));
  const combined = [...modelPlaces, ...exact.filter((p) => !modelPlaces.some((spot) => p.key === spot.key || spot.key.includes(p.key)))];
  const position = (place) => Math.min(Infinity, ...[place.name, model.get(place.id)?.mentionedAs]
    .filter((name) => mentionedBy(text, name)).map((name) => text.indexOf(normalized(name))));
  return combined.sort((a, b) => position(a) - position(b))
    .slice(0, GOAL_MAX_STOPS).map((p) => ({ ...p, stayMin: goalStopMinutes(instruction, p.name) ?? model.get(p.id)?.stayMin }));
}

function renderGoal(result, summary) {
  if (!result.plans.length) {
    $('results-status').textContent = result.message;
    return;
  }
  const container = $('routes');
  $('results-meta').textContent = `${result.automaticLimit ? '估算上限' : '行程上限'} ${fmtMin(result.limit)}`;
  for (const [index, option] of result.plans.entries()) {
    const { from, to, via, stops, plan, missing, baseline, travelMin, spanM, districts } = option;
    const names = stops.map(placeLabel);
    const added = baseline == null || travelMin == null ? '' : `路上比直达多 ${Math.max(0, Math.ceil(travelMin - baseline))} 分钟`;
    const firstMeal = plan.legs.find((leg) => ['早餐', '午餐', '晚餐'].includes(leg.activity));
    const timing = firstMeal ? `${fmtClock(firstMeal.visitStartClock)} ${firstMeal.activity}` : '';
    const title = names.slice(0, 2).join(' → ') + (names.length > 2 ? ` 等 ${names.length} 站` : '');
    const facts = [summary.suggestedOrigin && `${from.name}出发`, `${fmtClock(plan.arriveClock)} 结束`, ...stopTimes(plan),
      districts.length > 1 && `跨 ${districts.length} 区`, spanM >= 1500 && `活动跨度 ${fmtDist(spanM)}`,
      `步行 ${fmtDist(plan.walkM)}`, ...activityModes([plan]), plan.bikeM && `骑行 ${fmtDist(plan.bikeM)}`, timing].filter(Boolean).join(' · ');
    const card = activityCard(title || '直接到达', tripMetrics(plan), facts, stops.length ? added : '');
    card.addEventListener('click', () => {
      selectedButton(container, card);
      mapCaption = `${from.name}出发 · ${fmtClock(plan.arriveClock)}结束`;
      $('map-subtitle').textContent = mapCaption;
      map.setRoute(plan, [from, ...via, to]);
      updateModeLegend(plan.legs);
      renderTimeline(plan, { comparison: [from, ...via, to] });
      const detail = $('activity-detail');
      const list = element('ul', 'stop-list');
      let nextStop = 0;
      for (const leg of plan.legs) {
        if (leg.type === 'bus') {
          const [line, info] = legText(leg);
          const row = element('li');
          row.append(element('strong', null, line), element('small', null, info));
          list.append(row);
          continue;
        }
        if (leg.type !== 'stop') continue;
        const place = stops[nextStop++];
        if (!place) continue;
        const row = element('li');
        row.append(element('strong', null, `${place.activity} · ${place.name}`));
        row.append(element('small', null, `${fmtClock(leg.visitStartClock)}–${fmtClock(leg.arriveClock)} · ${leg.hoursChecked ? '已核对常规开放时段' : place.c === 'hotel' ? '入住政策与空房待核实' : '营业时间待核实'}`));
        const hotel = place.hotelAccess && `${place.hotelAccess.station}站步行约 ${fmtDist(place.hotelAccess.m)}`;
        const address = [place.cuisine, place.d, place.address, place.locationHint, hotel].filter(Boolean).join(' · ');
        if (address) row.append(element('small', null, address));
        list.append(row);
      }
      const edit = element('button', 'button secondary', '在手动规划中调整');
      edit.addEventListener('click', () => {
        const mode = summary.accessibility ? 'care' : 'tour';
        writeQuery({ from, to, via, when: summary.when, mode, sliders: { ...modeById(mode).sliders, ...summary.walking }, budget: 70,
          destinationStayMin: plan.legs.find((leg) => leg.destination)?.staySec / 60 || 0,
          finishBy: new Date(Date.parse(summary.when + 'Z') + (option.limit ?? result.limit) * 60_000).toISOString().slice(0, 16) });
        activatePanel('manual');
      });
      detail.replaceChildren(element('h3', null, '行程细则'));
      if (list.childElementCount) detail.append(list);
      if (stops.length) detail.append(element('p', 'hint', [`交通 ${fmtMin(travelMinutes(plan))}`, ...stopTimes(plan)].join(' · ')));
      if (missing.length) detail.append(element('p', 'hint', `在当前条件内未安排${missing.join('、')}。`));
      if (stops.some((p) => p.c === 'hotel')) detail.append(element('p', 'hint', '酒店按行程位置和地铁接驳推荐。房价、空房和入住政策需向酒店确认。'));
      detail.append(edit);
      detail.hidden = false;
    });
    container.append(card);
    if (index === 0) card.click();
  }
}

function renderMeetup(plans, objective) {
  const container = $('routes');
  for (const [index, option] of plans.entries()) {
    const { place, trips, missing, time, max, total, spread, hoursChecked, openingUnavailable,
      backup, rescheduled, overBudget, lateBy } = option;
    const facts = [backup ? `备选${category[place.c] || '地点'}` : category[place.c] || '地图选点'];
    facts.push(...activityModes(trips.map(({ plan }) => plan)));
    if (missing) facts.push(`${trips.length - missing}/${trips.length} 人有路线`);
    const metrics = !missing && cardMetrics([[openingUnavailable ? '最晚到达' : '会合时间', fmtClock(Math.ceil(time))],
      ['最长一程', durationValue(max)]]);
    const notes = [];
    if (rescheduled) notes.push(`改在 ${rescheduled.replace('T', ' ')} 出发。`);
    if (missing) notes.push(`有 ${missing} 人在当前出发时段无法规划到这里的路线。`);
    if (openingUnavailable) notes.push('未找到可会合的开放时段。');
    if (overBudget) notes.push(`最长一程超过用时上限约 ${Math.ceil(overBudget)} 分钟。`);
    if (lateBy) notes.push(`${missing || openingUnavailable ? '预计到达' : '会合'}超出最晚会合时间约 ${Math.ceil(lateBy)} 分钟。`);
    if (!notes.length) {
      const summary = `全组路上合计约 ${Math.round(total)} 分钟。`;
      notes.push(objective === 'total' ? summary : `最早和最晚到达相差约 ${Math.round(spread)} 分钟，${summary}`);
    }
    const card = activityCard(placeLabel(place), metrics, facts.join(' · '), notes.join(''));
    card.addEventListener('click', () => {
      selectedButton(container, card);
      const detail = $('activity-detail');
      const routes = element('div', 'member-routes');
      const overview = element('button', 'button secondary', missing ? '查看已算出的路线' : '查看全组路线');
      const picks = [...trips.map(({ from }, i) => ({ ...from, pinMark: String(i + 1) })), { ...place, pinMark: '会' }];
      const available = trips.flatMap(({ plan }) => plan ? [plan] : []);
      overview.addEventListener('click', () => {
        selectedButton(routes, overview);
        const legs = available.flatMap((plan) => plan.legs);
        map.setRoute({ geom: available.flatMap((plan) => plan.geom), legs }, picks);
        updateModeLegend(legs);
        $('map-subtitle').textContent = missing ? `${place.name} · 已算出的路线`
          : `${place.name} · ${fmtClock(Math.ceil(time))} ${openingUnavailable ? '最晚到达' : '会合'}`;
        renderTimeline(null);
      });
      if (available.length) routes.append(overview);
      const list = element('ul', 'stop-list');
      for (const [i, { from, name, plan }] of trips.entries()) {
        const row = element('li');
        row.append(element('strong', null, `${name} · ${from.name}`));
        list.append(row);
        if (!plan) {
          row.append(element('small', null, '当前出发时段无法规划路线'));
          continue;
        }
        const select = element('button', 'button secondary', `查看${name}的路线`);
        select.addEventListener('click', () => {
          selectedButton(routes, select);
          map.setRoute(plan, [picks[i], picks.at(-1)]);
          updateModeLegend(plan.legs);
          $('map-subtitle').textContent = `${name} · ${from.name} → ${place.name}`;
          renderTimeline(plan, { comparison: [from, place] });
        });
        const waiting = missing || openingUnavailable ? 0 : Math.max(0, Math.round(time - plan.destinationArrivalClock));
        const modes = activityModes([plan]);
        row.append(element('small', null, [`${fmtClock(plan.destinationArrivalClock)} 到达`, plan.totalMin ? fmtMin(plan.totalMin) : '已在会合点',
          `换乘 ${plan.transfers} 次`, ...modes, waiting && `等待约 ${waiting} 分钟`].filter(Boolean).join(' · ')));
        routes.append(select);
      }
      const description = [place.d, place.address, place.locationHint, openingUnavailable ? '开放时段不满足会合要求'
        : hoursChecked ? '已核对常规开放时段' : activityNames[place.c] ? '营业时间待核实' : '按所选地点计算会合路线'].filter(Boolean).join(' · ');
      detail.replaceChildren(element('h3', null, place.name),
        element('p', 'hint', description), routes, list);
      detail.hidden = false;
      if (available.length) overview.click();
      else {
        map.setRoute(null, picks);
        updateModeLegend();
        $('map-subtitle').textContent = place.name;
        $('timeline').hidden = true;
      }
    });
    container.append(card);
    if (index === 0) card.click();
  }
}

async function renderActivityMode(active) {
  const { kind, version, settings, summary, statusText, requests } = active;
  const accessibility = settings.accessibility || settings.preferences?.accessibility;
  const transport = routeMode;
  const rendering = ++active.rendering;
  const current = () => active === activityResult && panel === kind && routeVersion === version && routeMode === transport
    && active.rendering === rendering;
  $('results-meta').textContent = '';
  $('results-status').textContent = transport === 'comprehensive'
    ? `正在比较地铁、公交${accessibility ? '' : '和单车接驳'}…` : '正在计算地铁和步行路线…';
  $('routes').replaceChildren();
  renderTimeline(null);
  $('activity-detail').hidden = true;
  updateModeLegend();
  mapCaption = '';
  setMapTarget(null);
  if (kind === 'meetup') showMeetupPins();
  else map.setRoute(null, [settings.from, settings.to].filter(Boolean), false);
  if (!requests.has(transport)) requests.set(transport, requestWorker(kind, { settings, transport }));
  try {
    const result = await requests.get(transport);
    if (!current()) return;
    const status = $(kind + '-status');
    status.classList.remove('error');
    if (kind === 'goal') {
      status.textContent = statusText;
      renderGoal(result, summary);
    } else {
      const missing = result.plans[0]?.missing;
      status.textContent = missing ? `首选方案已算出 ${settings.people.length - missing}/${settings.people.length} 人的路线。`
        : `已核对 ${settings.people.length} 人到达每个推荐地点的路线。`;
      if (accessibility) status.textContent += '已启用无障碍模式。';
      renderMeetup(result.plans, settings.objective);
      if (!result.plans.length) $('results-status').textContent = '当前条件下未找到可计算的会合点。';
    }
    if (result.plans.length) $('results-status').textContent = result.missingAssets?.length
      ? `${result.missingAssets.join('、')}数据暂不可用。` : '';
  } catch (error) {
    requests.delete(transport);
    if (current()) {
      $(kind + '-status').textContent = '';
      $('results-status').textContent = error.message;
    }
  }
}

async function runActivity(kind, calculate) {
  if (!ready) return;
  const status = $(kind + '-status');
  const button = $('submit-' + kind);
  const version = ++routeVersion;
  discoveryVersion++;
  button.disabled = true;
  status.classList.remove('error');
  status.textContent = kind === 'goal' ? '正在理解出行目标…' : '正在计算每位朋友的路线…';
  clearActivityResults(kind, status.textContent);
  try {
    const current = () => routeVersion === version && panel === kind;
    const prepared = await calculate(status, current);
    if (current() && prepared) {
      activityResult = { ...prepared, kind, version, rendering: 0, requests: new Map() };
      await renderActivityMode(activityResult);
    }
  } catch (error) {
    status.textContent = error.message;
    status.classList.add('error');
    if (routeVersion === version) $('results-status').textContent = '';
  } finally {
    button.disabled = false;
  }
}

$('goal-form').addEventListener('submit', (event) => {
  event.preventDefault();
  void runActivity('goal', async (status, current) => {
    const instruction = $('goal-intent').value.trim();
    if (!instruction) throw new Error('请写下这趟出行想做什么。');
    const fromField = chosenPlace(goalOrigin);
    const toField = chosenPlace(goalDestination);
    const now = nowDateTimeLocal();
    const local = goalPreferences(instruction, now);
    local.accessibility ||= mode === 'care';
    const endpoints = goalEndpoints(instruction);
    const candidates = mentionedPlaces(instruction);
    const constraints = {
      fromId: fromField?.id, toId: toField?.id, from: fromField?.name, to: toField?.name,
      departAt: $('goal-depart').value || undefined, arriveBy: $('goal-by').value || undefined,
      maxMinutes: limit('goal-budget'), extraMinutes: limit('goal-extra'), walkPreference: limit('goal-walk'),
    };
    const originDistrict = !fromField && goalDistrict(endpoints.from);
    let online = {};
    let parsing = '本地规划';
    if ($('goal-online').checked) {
      try {
        if (!await refreshModel()) throw new Error('未配置在线模型');
        let checkedLocally = false;
        online = await createModelClient().guide({ instruction, now, candidates, constraints }, {
          searchPlaces: (query) => current() ? lookup(query, true).map(candidateOf) : [],
          checkTrip: ({ fromId, toId, when, stops, arriveBy: trialBy, destinationStayMin: trialStay }) => {
            if (!current()) return { feasible: false, message: '本次规划已结束。' };
            checkedLocally = true;
            const from = fromField || goalPlace(endpoints.from) || placesById.get(fromId);
            const to = toField || goalPlace(endpoints.to) || placesById.get(toId);
            const arriveBy = constraints.arriveBy || local.arriveBy || trialBy;
            const departure = constraints.departAt || (local.whenExplicit ? local.when : when) || goalDeparture(now, local.when, arriveBy);
            const maxMinutes = constraints.maxMinutes ?? local.maxMinutes;
            const extraMinutes = constraints.extraMinutes ?? local.extraMinutes;
            const destinationStayMin = to && (goalDestinationMinutes(instruction, to.name) ?? trialStay);
            const preferences = { ...local, originDistrict, walkPreference: constraints.walkPreference };
            const draft = stops.map(({ placeId, stayMin }) => ({ ...placesById.get(placeId), stayMin }));
            return requestWorker('goal-check', { transport: routeMode,
              settings: { from, to, when: departure, arriveBy, maxMinutes, extraMinutes, destinationStayMin, preferences }, stops: draft });
          },
        });
        parsing = checkedLocally ? '在线模型已调用本地试算' : '在线模型理解目标';
      } catch { parsing = '在线解析未完成，已用本地规则'; }
    }
    if (!current()) return;
    const fromName = endpoints.from || online.from;
    const toName = endpoints.to || online.to;
    const from = fromField || goalPlace(endpoints.from) || placesById.get(online.fromId) || goalPlace(online.from);
    const to = toField || goalPlace(endpoints.to) || placesById.get(online.toId) || goalPlace(online.to)
      || (!toName && (local.returnToStart || online.returnToStart) ? from : null);
    const departureDistrict = originDistrict || (!from && goalDistrict(fromName));
    if ((!from && fromName && !departureDistrict) || (!to && toName)) {
      $('goal-constraints').open = true;
      throw new Error(`未能确定「${!from && fromName && !departureDistrict ? fromName : toName}」。请在下方搜索并确认地点。`);
    }
    const arriveBy = constraints.arriveBy || local.arriveBy || online.arriveBy;
    const when = constraints.departAt || (local.whenExplicit ? local.when : online.when) || goalDeparture(now, local.when, arriveBy);
    const maxMinutes = constraints.maxMinutes ?? local.maxMinutes ?? online.maxMinutes;
    const extraMinutes = constraints.extraMinutes ?? local.extraMinutes ?? online.extraMinutes;
    const returnToStart = local.returnToStart || online.returnToStart;
    if (extraMinutes != null && !to && !returnToStart) throw new Error('填写指定终点后，才能按比直达多用的时间筛选。');
    if (maxMinutes < 1 || maxMinutes > GOAL_MAX_MINUTES || extraMinutes > 360) {
      throw new Error(`全程上限需在 1–${GOAL_MAX_MINUTES} 分钟内，额外用时上限需在 0–360 分钟内。`);
    }
    if (!parseDateTimeLocal(when)) throw new Error('请填写有效的出发日期和时间。');
    const maxWalkM = local.maxWalkM ?? online.maxWalkM;
    const required = goalNamedStops(instruction, candidates, from, to, online.stops);
    const finalStop = to && online.stops?.find((stop) => stop.placeId === to.id);
    const destinationStayMin = to ? goalDestinationMinutes(instruction, to.name)
      ?? (finalStop?.mentionedAs ? goalStopMinutes(instruction, finalStop.mentionedAs) : undefined)
      ?? online.destinationStayMin ?? finalStop?.stayMin : undefined;
    const meal = local.meal === 'auto' ? online.meal || 'auto' : local.meal;
    const preferences = { ...local, ...online, required, originDistrict: departureDistrict, returnToStart,
      districts: local.districts.length ? local.districts : online.districts ?? [],
      districtOrder: local.districtOrder || online.districtOrder, suburbs: local.suburbs || online.suburbs,
      themes: [...new Set([...local.themes, ...(online.themes || [])])],
      meal, requestedMeals: meal === 'none' ? [] : [...new Set([...local.requestedMeals, ...(online.requestedMeals || [])])],
      cuisine: local.cuisine || online.cuisine,
      scope: local.scope || online.scope, pace: local.pace || online.pace,
      sightCount: local.sightCount ?? online.sightCount,
      fullDay: local.fullDay || online.fullDay, halfDay: local.halfDay || online.halfDay,
      shopping: local.shopping || online.shopping,
      coffee: local.coffee || online.coffee,
      mealRequested: local.mealRequested || online.mealRequested,
      lessWalking: local.lessWalking || online.lessWalking,
      accessibility: local.accessibility,
      walkPreference: constraints.walkPreference, maxWalkM, maxTransferM: local.maxTransferM ?? online.maxTransferM,
      sightseeing: required.some((p) => p.c === 'sight') || (local.avoidDetours ? local.sightseeing : online.sightseeing ?? local.sightseeing),
      hotel: $('goal-hotel').checked || local.hotel || online.hotel,
    };
    const assumptions = [!from && '按行程推荐起点', preferences.accessibility && '无障碍模式'].filter(Boolean);
    return { settings: { from, to, when, arriveBy, maxMinutes, extraMinutes, destinationStayMin, preferences },
      summary: { when, walking: walkingSliders(preferences), accessibility: preferences.accessibility, suggestedOrigin: !from },
      statusText: [parsing, ...assumptions, `${when.replace('T', ' ')} 出发`].join(' · ') };
  });
});

$('meetup-form').addEventListener('submit', (event) => {
  event.preventDefault();
  void runActivity('meetup', () => {
    const origins = people.map(chosenPlace);
    if (origins.some((place) => !place)) throw new Error('请填写每位朋友的出发地。');
    const fixed = chosenPlace(meetupPlace);
    const settings = { people: origins.map((from, i) => ({ from, name: `朋友 ${i + 1}` })),
      when: $('meetup-depart').value, arriveBy: $('meetup-by').value,
      category: $('meetup-type').value, objective: $('meetup-objective').value, maxMinutes: limit('meetup-budget'),
      fixed, accessibility: mode === 'care' };
    showMeetupPins();
    return { settings };
  });
});
for (const id of ['meetup-depart', 'meetup-by', 'meetup-budget', 'meetup-type', 'meetup-objective']) {
  $(id).addEventListener('change', updateMeetupDraft);
}

function aiMessage(text, error = false) {
  $('assistant-result').textContent = text;
  $('assistant-result').classList.toggle('error', error);
}

for (const example of document.querySelectorAll('[data-example]')) {
  example.addEventListener('click', () => {
    const input = example.form.querySelector('textarea');
    input.value = example.dataset.example;
    input.focus();
  });
}

function currentAiMode() {
  return (['online', 'offline'].includes(aiModeChoice) && aiModeChoice)
    || aiDefaultMode || (connection ? 'online' : 'offline');
}

function renderModelMode() {
  const online = currentAiMode() === 'online';
  $('ai-online').checked = online;
  $('ai-offline').checked = !online;
  $('model-state').hidden = !online;
  $('model-state').textContent = online ? connection?.model || '待连接' : '';
  $('model-state').title = $('model-state').textContent;
  $('model-disclosure').hidden = !online;
}

function chooseAiMode(mode) {
  aiModeChoice = mode;
  try { localStorage.setItem('planner.aiMode', mode); } catch { /* optional browser storage */ }
  renderModelMode();
  $('retry-offline').hidden = true;
}

for (const id of ['ai-online', 'ai-offline']) {
  $(id).addEventListener('change', (event) => { if (event.target.checked) chooseAiMode(event.target.value); });
}
$('retry-offline').addEventListener('click', () => {
  chooseAiMode('offline');
  $('assistant-form').requestSubmit();
});

async function refreshModel() {
  const status = await getJson('/api/model');
  connection = status.model ? { model: status.model } : null;
  aiDefaultMode = ['online', 'offline'].includes(status.planningMode) ? status.planningMode : undefined;
  renderModelMode();
  if (status.error) throw new Error(status.error);
  return status.model;
}

async function showModelStatus(test = false) {
  const output = $('model-result');
  const buttons = [$('reload-model'), $('test-model')];
  buttons.forEach((button) => { button.disabled = true; });
  output.classList.remove('error');
  output.textContent = test ? '正在测试接口…' : '正在读取本地配置…';
  try {
    const model = await refreshModel();
    if (!model) { output.textContent = '尚未配置模型。编辑配置文件后可在这里刷新。'; return; }
    if (test) await createModelClient().test();
    output.textContent = test ? `连接成功 · ${model}` : `当前模型 · ${model}`;
  } catch (error) {
    output.classList.add('error');
    output.textContent = error.message;
  } finally {
    buttons.forEach((button) => { button.disabled = false; });
  }
}

$('model-settings').addEventListener('click', () => {
  $('model-dialog').showModal();
  void showModelStatus();
});
$('reload-model').addEventListener('click', () => { void showModelStatus(); });
$('test-model').addEventListener('click', () => { void showModelStatus(true); });

function candidateOf(place) {
  return { id: place.id, name: place.name, type: category[place.c], district: place.d || undefined,
    address: place.address, locationHint: place.locationHint,
    recommendedVisitMin: place.visitMin, hasOpeningHours: Boolean(place.openingHours) };
}

function mentionedPlaces(text) {
  const key = normalized(text);
  const hits = places.filter((place) => place.key.length >= 2 && key.includes(place.key));
  const distinct = new Map();
  for (const p of hits.sort((a, b) => b.key.length - a.key.length)) {
    const id = JSON.stringify([p.name, p.c, p.d, p.locationHint]);
    if (!distinct.has(id)) distinct.set(id, candidateOf(p));
  }
  return [...distinct.values()].slice(0, 18);
}

function previousContext(previous) {
  if (!previous) return undefined;
  const { from, to, via, when, arriveBy, mode, sliders, maxWait, budget, stay } = previous;
  return { from: from.name, fromId: from.id, to: to.name, toId: to.id,
    via: via.map(({ id, name, stayMin }) => ({ placeId: id, name, stayMin })),
    departAt: when, arriveBy, mode, sliders, maxWait, budget, stay };
}

function slotMatches(name) {
  if (!name) return [];
  const matches = lookup(name);
  const key = normalized(name);
  const exact = matches.filter((p) => p.key === key);
  if (exact.length) return exact.filter((p, index) => p.locationHint || !exact.slice(0, index).some((q) => haversine(p.lon, p.lat, q.lon, q.lat) < 140));
  const aliases = matches.filter((p) => p.station && (p.key + '站' === key || p.key === key + '站'));
  return aliases.length ? aliases : matches;
}

function renderAiSummary(active) {
  const summary = $('ai-summary');
  const entries = [
    ['出发地', active.from?.station ? active.from.name + '（地铁站）' : placeLabel(active.from)],
    ['目的地', active.to?.station ? active.to.name + '（地铁站）' : placeLabel(active.to)],
    ['途经', active.via.map((p) => `${placeLabel(p)}${p.stayMin ? '（停留 ' + p.stayMin + ' 分钟）' : ''}`).join('、')],
    ['出发时间', active.when.replace('T', ' ')], ['最晚到达', active.arriveBy?.replace('T', ' ') || (active.clearedDeadline ? '已清除上次的到达限制' : null)],
    ['出行模式', modeById(active.mode).name],
    ['本地核验', active.checkedLocally ? '在线模型已调用路线试算' : null],
    ['目的地游玩', active.destinationStayMin ? `${active.destinationStayMin} 分钟` : null],
    ['单次候车上限', active.maxWait == null ? null : `${active.maxWait} 分钟`],
    ['顺路预算', active.mode === 'tour' ? `${active.budget} 分钟，${active.stay ? '游玩 ' + active.stay + ' 分钟' : '按各景点建议游玩'}` : null],
    ['搜索范围', active.mode === 'tour' && active.guide?.wide ? '跨站游览' : null],
  ];
  const changes = SLIDER_DEFS.filter(({ key }) => active.sliders[key] !== modeById(active.mode).sliders[key])
    .map(({ key, name }) => `${name} ${active.sliders[key]}`);
  if (changes.length) entries.push(['偏好', changes.join('、')]);
  const facts = element('dl');
  for (const [key, value] of entries) if (value) facts.append(element('dt', null, key), element('dd', null, value));
  const edit = element('button', 'text-button', '在手动规划中微调');
  edit.type = 'button';
  edit.addEventListener('click', () => {
    writeQuery(active);
    activatePanel('manual');
    $('manual-tab').focus();
  });
  summary.replaceChildren(element('h3', null, '已识别的行程条件'), facts, edit);
  summary.hidden = false;
}

function pickSlots(intent, previous) {
  const slots = [
    { title: '出发地', name: intent.from, id: intent.fromId, prior: previous?.from },
    { title: '目的地', name: intent.to, id: intent.toId, prior: previous?.to, priorStay: previous?.destinationStayMin },
    ...(intent.via ?? previous?.via ?? []).map((p, i) => ({
      title: `途经地 ${i + 1}`, name: p.name, id: p.placeId, stayMin: p.stayMin, prior: previous?.via[i],
    })),
  ];
  return slots.map((slot) => {
    if (placesById.has(slot.id)) return { ...slot, value: placesById.get(slot.id) };
    if (slot.prior && (!slot.name || normalized(slot.prior.name) === normalized(slot.name))) {
      return { ...slot, value: slot.prior };
    }
    const matches = slotMatches(slot.name);
    if (slot.title === '出发地' || slot.title === '目的地') {
      const station = matches.find((place) => place.station && place.key === normalized(slot.name || ''));
      if (station) return { ...slot, value: station };
    }
    return { ...slot, matches, value: matches.length === 1 ? matches[0] : null };
  });
}

function prepareAi(instruction, intent, previous, now, provider) {
  const tour = tourGuide(instruction, intent);
  const text = normalized(instruction);
  if (intent.via) intent.via = intent.via.filter((place) => mentionedBy(text, place.name) || mentionedBy(text, place.mentionedAs)
    || previous?.via.some((stop) => (place.placeId && stop.id === place.placeId) || normalized(stop.name) === normalized(place.name)));
  const selectedMode = ACCESSIBILITY_INTENT.test(instruction) ? 'care'
    : intent.mode || (tour.delegated ? 'tour' : previous?.mode) || 'commute';
  const guide = { wide: tour.wide || previous?.guide?.wide,
    interests: tour.interests.length ? tour.interests : previous?.guide?.interests,
    suggestedStops: (intent.tourStopIds || []).map((id) => placesById.get(id))
      .filter((place) => place?.c === 'sight' || place?.c === 'mall').map((place) => place.name) };
  const sliders = { ...modeById(selectedMode).sliders,
    ...(previous?.mode === selectedMode ? previous.sliders : {}), ...intent.sliders };
  const arriveBy = intent.arriveBy;
  const when = intent.departAt || previous?.when || (arriveBy ? goalDeparture(now, undefined, arriveBy) : now);
  return { draft: {
    source: 'ai', modelName: provider, mode: selectedMode, sliders, when, arriveBy,
    clearedDeadline: Boolean(previous?.arriveBy && !arriveBy),
    needsDeparture: Boolean(arriveBy && !intent.departAt && !previous?.when),
    maxWait: intent.maxWait ?? previous?.maxWait,
    budget: Math.min(180, tour.budget ?? previous?.budget ?? 70), stay: intent.stay ?? previous?.stay,
    guide, autoTour: selectedMode === 'tour' && tour.delegated,
    avoidDetours: AVOID_DETOURS.test(instruction) || previous?.avoidDetours,
    destinationStayMin: intent.destinationStayMin,
    visitDestination: intent.visitDestination,
  }, slots: pickSlots(intent, previous) };
}

function resolveAi(draft, slots) {
  const unresolved = slots.filter((slot) => !slot.value);
  const from = slots[0].value;
  const to = slots[1].value;
  const via = slots.slice(2).filter((slot) => slot.value).map((slot) => ({
    ...slot.value, stayMin: slot.stayMin ?? (draft.mode === 'tour' ? slot.value.visitMin : 0) ?? 0,
  }));
  const destinationStayMin = destinationStay(draft, to, slots[1].prior, slots[1].priorStay);
  return { unresolved, submitted: { ...draft, from, to, via, destinationStayMin } };
}

async function runAiDraft(draft, slots) {
  const { unresolved, submitted } = resolveAi(draft, slots);
  const choices = $('ai-choices');
  choices.replaceChildren();
  if (unresolved.length) {
    if (lastAiQuery && !$('continue-trip').checked && unresolved.every(slot => !slot.name)) {
      aiMessage('若要修改上一趟行程，请勾选「沿用上一次 AI 行程的条件」后重新生成。也可以直接填写起终点。');
    } else aiMessage(unresolved.map((slot) => slot.name ? `${slot.title}「${slot.name}」需要确认` : `请补充${slot.title}`).join('，') + '。');
    if (unresolved.every((slot) => slot.matches.length)) {
      const next = element('button', 'button secondary', '确认地点并生成路线');
      next.type = 'button';
      next.disabled = true;
      for (const slot of unresolved) {
        const label = element('label', null, slot.title + ' · ' + slot.name);
        const select = element('select');
        const blank = element('option', null, '请选择匹配地点');
        blank.value = '';
        select.append(blank);
        for (const [i, place] of slot.matches.entries()) {
          const option = element('option', null, [place.name, category[place.c], place.d, place.address, place.locationHint].filter(Boolean).join(' · '));
          option.value = i;
          select.append(option);
        }
        select.addEventListener('change', () => {
          slot.value = select.value === '' ? null : slot.matches[+select.value];
          next.disabled = unresolved.some((item) => !item.value);
        });
        label.append(select);
        choices.append(label);
      }
      next.addEventListener('click', () => {
        next.disabled = true;
        void runAiDraft(draft, slots).catch((error) => aiMessage(error.message, true));
      });
      choices.append(next);
    }
    renderAiSummary(submitted);
    return;
  }
  if (draft.needsDeparture) {
    aiMessage(`最晚 ${draft.arriveBy.replace('T', ' ')} 到达。请补充出发时间。`);
    const label = element('label', 'time-field', '出发时间');
    const time = element('input');
    time.type = 'datetime-local';
    time.value = draft.when;
    const confirm = element('button', 'button secondary', '确认时间并生成路线');
    confirm.type = 'button';
    confirm.addEventListener('click', () => {
      if (parseDateTimeLocal(time.value)) {
        void runAiDraft({ ...draft, needsDeparture: false, when: time.value }, slots).catch((error) => aiMessage(error.message, true));
      }
    });
    label.append(time);
    choices.append(label, confirm);
    return;
  }
  aiMessage(draft.autoTour ? '地点已匹配，正在安排顺路游览…' : '地点已匹配，正在用本地线网寻路…');
  renderAiSummary(submitted);
  const result = await runPlan(submitted);
  if (!result) return;
  lastAiQuery = submitted;
  $('previous-query').hidden = false;
  if (result.recommendedTour) {
    const { stop, addedMin } = result.recommendedTour;
    aiMessage(`已安排${stop.name}，约多用 ${Math.max(0, Math.round(addedMin))} 分钟。可在顺路探索对比各方案及理由。`);
  } else if (result.plans.length) {
    aiMessage(draft.autoTour ? '已生成地铁路线。当前预算和条件下未找到可安排的顺路景点。'
      : `已生成 ${result.plans.length} 条路线。`);
  } else aiMessage('条件下暂无路线，可修改指令或切换至手动规划。');
}

$('assistant-form').addEventListener('submit', async (event) => {
  event.preventDefault();
  if (!ready) return;
  const instruction = $('intent').value.trim();
  if (!instruction) return;
  const button = $('submit-ai');
  const aiMode = currentAiMode();
  const previous = $('continue-trip').checked ? lastAiQuery : null;
  button.disabled = true;
  $('retry-offline').hidden = true;
  $('ai-choices').replaceChildren();
  $('ai-summary').hidden = true;
  let checkingOnline = aiMode === 'online';
  aiMessage(checkingOnline ? '正在连接在线模型…' : '正在离线解析出行指令…');
  try {
    const now = nowDateTimeLocal();
    let provider;
    let intent;
    let checkedLocally = false;
    if (checkingOnline) {
      provider = await refreshModel();
      if (!provider) throw new Error('在线模型尚未配置。请在「模型接入」查看配置，也可直接离线生成。');
      aiMessage('正在请在线模型解析指令并核对地点…');
      intent = await createModelClient().plan({
        instruction, now, candidates: mentionedPlaces(instruction), previous: previousContext(previous), transport: routeMode,
      }, {
        searchPlaces: name => lookup(name).map(candidateOf),
        checkTrip: async trial => {
          if (panel !== 'ai') return { feasible: false, message: '本次规划已结束。' };
          const { draft, slots } = prepareAi(instruction, trial, previous, now, provider);
          const { unresolved, submitted } = resolveAi(draft, slots);
          if (unresolved.length) return { feasible: false, message: '需要核对地点', places: unresolved.map(s => s.name || s.title) };
          if (draft.needsDeparture) return { feasible: false, message: '请用户补充出发时间。' };
          aiMessage('正在用本地线网核对到达、候车和游玩时间…');
          const result = await requestWorker('route-check', { request: routingRequest(submitted), transport: routeMode });
          checkedLocally = true;
          return result;
        },
      });
      checkingOnline = false;
    } else intent = offlineIntent(instruction, now, previous);
    if (panel !== 'ai') return;
    if (intent.suggestion && (!(intent.from || intent.fromId) || !(intent.to || intent.toId)) && !previous) {
      aiMessage(intent.suggestion);
      return;
    }
    const { draft, slots } = prepareAi(instruction, intent, previous, now, provider);
    await runAiDraft({ ...draft, checkedLocally }, slots);
  } catch (error) {
    aiMessage(error.message, true);
    $('retry-offline').hidden = !checkingOnline;
  } finally {
    button.disabled = false;
  }
});

async function getJson(path) {
  const response = await fetch(path);
  if (!response.ok) throw new Error(`无法加载 ${path}`);
  return response.json();
}

async function initialize() {
  $('submit-route').disabled = true;
  $('submit-ai').disabled = true;
  $('submit-goal').disabled = true;
  $('submit-meetup').disabled = true;
  $('depart').value = nowDateTimeLocal().slice(0, 10) + 'T09:30';
  $('meetup-depart').value = guideTime(nowDateTimeLocal());
  void refreshModel().catch(() => {});
  const water = getJson('/data/basemap.json').then((base) => {
    map.setBasemap(base);
    return base.water;
  }).catch(() => {
    $('map-subtitle').textContent = '离线底图加载失败，仅显示地铁线网';
    document.querySelector('.attribution').hidden = true;
  });
  try {
    const [raw, network, rawPoi, hours, accessibility, dining] = await Promise.all([
      getJson('/data/metro_graph.json'), getJson('/data/network.geojson'), getJson('/data/poi.json'), getJson('/data/visit_hours.json'),
      getJson('/data/accessibility.json').catch(() => undefined),
      getJson('/data/dining.json'),
    ]);
    const poi = attachHours(rawPoi, hours);
    stations = Object.values(raw.stations).map((p) => ({ ...p, c: 'metro', station: p.name, key: normalized(p.name), s: 100 }));
    places = [...stations, ...[...poi, ...dining].filter((p) => p.c !== 'metro').map((p) => ({ ...p, name: p.n, key: normalized(p.n) }))];
    places.forEach((place, i) => {
      place.id = `p${i + 1}`;
      if (place.address || place.locationHint) place.addressKey = normalized([place.d, place.address, place.locationHint].filter(Boolean).join('·'));
    });
    placesById = new Map(places.map((p) => [p.id, p]));
    map.setNetwork(network, stations);
    $('results-status').textContent = '正在读取本地 OSM 步行路网…';
    await requestWorker('init', { raw: { ...raw, accessibility }, pois: poi, dining, water: await water });
    origin.set(stations.find((p) => p.name === '徐家汇'));
    destination.set(stations.find((p) => p.name === '陆家嘴'));
    ready = true;
    $('submit-ai').disabled = false;
    $('submit-route').disabled = false;
    $('submit-goal').disabled = false;
    $('submit-meetup').disabled = false;
    if (panel === 'manual') await planRoutes();
  } catch (error) {
    $('results-status').textContent = '无法加载本地线网。请重新打开应用。';
    message(error.message, true);
  }
}

void initialize();
