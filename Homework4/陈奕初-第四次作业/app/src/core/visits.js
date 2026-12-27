const DAYS = ['Su', 'Mo', 'Tu', 'We', 'Th', 'Fr', 'Sa'];
const DAY = 1440;
const parsedRules = new Map();
const minutes = (value) => {
  const [hour, minute] = value.split(':').map(Number);
  return hour * 60 + minute;
};

function daysIn(text) {
  if (!text) return DAYS.map((_, day) => day);
  const result = new Set();
  for (const piece of text.matchAll(/(Mo|Tu|We|Th|Fr|Sa|Su)(?:\s*-\s*(Mo|Tu|We|Th|Fr|Sa|Su))?/g)) {
    let i = DAYS.indexOf(piece[1]);
    const end = piece[2] ? DAYS.indexOf(piece[2]) : i;
    while (i !== end) {
      result.add(i);
      i = (i + 1) % 7;
    }
    result.add(end);
  }
  return [...result];
}

export function weeklyHours(rule) {
  if (!rule) return null;
  if (parsedRules.has(rule)) return parsedRules.get(rule);
  const slots = DAYS.map(() => []);
  let valid = true;
  for (const item of rule.split(';').map((part) => part.trim())) {
    const match = /^(?:(?<days>(?:(?:Mo|Tu|We|Th|Fr|Sa|Su)(?:\s*-\s*(?:Mo|Tu|We|Th|Fr|Sa|Su))?)(?:\s*,\s*(?:Mo|Tu|We|Th|Fr|Sa|Su)(?:\s*-\s*(?:Mo|Tu|We|Th|Fr|Sa|Su))?)*)\s+)?(?<hours>24\/7|off|closed|(?:\d{2}:[0-5]\d\s*-\s*\d{2}:[0-5]\d)(?:\s*,\s*\d{2}:[0-5]\d\s*-\s*\d{2}:[0-5]\d)*)$/.exec(item);
    if (!match) { valid = false; break; }
    const { days, hours } = match.groups;
    const selected = daysIn(days);
    if (hours === 'off' || hours === 'closed') {
      for (const day of selected) slots[day] = [];
      continue;
    }
    const ranges = hours === '24/7' ? [[0, DAY]] : hours.split(',').map((pair) => pair.split('-').map((value) => minutes(value.trim())));
    if (ranges.some(([a, b]) => a >= DAY || b > DAY * 2 || a === b)) { valid = false; break; }
    for (const day of selected) slots[day].push(...ranges.map(([a, b]) => [a, b < a ? b + DAY : b]));
  }
  const output = valid ? slots : null;
  parsedRules.set(rule, output);
  return output;
}

export function visitWindow(place, arrival, stay, dow, endLimit) {
  const hours = weeklyHours(place.openingHours);
  const daily = place.visitRanges;
  if (!stay || (!hours && !daily)) {
    return arrival + stay <= endLimit ? { start: arrival, end: arrival + stay, verified: false } : null;
  }
  const firstDay = Math.floor(arrival / DAY) - 1;
  const lastDay = Math.floor(endLimit / DAY);
  const windows = [];
  for (let day = firstDay; day <= lastDay; day++) {
    for (const [a, b] of hours?.[(dow + day + 7) % 7] ?? [[0, DAY]]) {
      for (const [start, end] of daily ?? [[0, DAY * 2]]) {
        const first = Math.max(a, start);
        const last = Math.min(b, end);
        if (first < last) windows.push([day * DAY + first, day * DAY + last]);
      }
    }
  }
  windows.sort((a, b) => a[0] - b[0]);
  const merged = [];
  for (const [a, b] of windows) {
    if (merged.length && a <= merged.at(-1)[1]) merged.at(-1)[1] = Math.max(b, merged.at(-1)[1]);
    else merged.push([a, b]);
  }
  for (const [a, b] of merged) {
    const start = Math.max(a, arrival);
    if (start + stay <= Math.min(b, endLimit)) return { start, end: start + stay, verified: Boolean(hours) };
  }
  return null;
}

export function attachHours(pois, rows) {
  const hours = new Map(rows.map(([name, lon, lat, rule]) => [JSON.stringify([name, lon, lat]), rule]));
  return pois.map((point) => {
    const openingHours = hours.get(JSON.stringify([point.n, point.lon, point.lat]));
    return openingHours ? { ...point, openingHours } : point;
  });
}
