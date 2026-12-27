// 出行时间模型：时间以「当天 0 点起的分钟数」表示，允许跨午夜（>1440）

export const WEEKDAY_NAMES = ['周日', '周一', '周二', '周三', '周四', '周五', '周六'];

/** 解析 <input type="datetime-local"> 的值 -> {min, dow, label} */
export function parseDateTimeLocal(value) {
  const m = /^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2})$/.exec(value || '');
  if (!m) return null;
  const d = new Date(`${m[1]}-${m[2]}-${m[3]}T${m[4]}:${m[5]}:00Z`);
  if (!Number.isFinite(d.valueOf()) || d.toISOString().slice(0, 16) !== value) return null;
  return {
    min: +m[4] * 60 + +m[5],
    dow: d.getUTCDay(),
    date: `${m[1]}-${m[2]}-${m[3]}`,
    dateObj: new Date(d.valueOf() - 8 * 60 * 60 * 1000),
  };
}

export function nowDateTimeLocal(offsetMin = 0) {
  return new Date(Date.now() + (8 * 60 + offsetMin) * 60_000).toISOString().slice(0, 16);
}

const DATE_WORD = String.raw`\d{4}-\d{1,2}-\d{1,2}|(?:\d{4}年)?\d{1,2}月\d{1,2}[日号]|(?:下下|下|本|这)?(?:周|星期|礼拜)[一二三四五六日天]|今天|今日|今早|今晚|明天|明日|明早|明晚|大后天|后天|次日|第二天`;
const PERIOD = '凌晨|清晨|早晨|早上|上午|中午|下午|傍晚|晚上|夜里|夜间';
const TRIP_CLOCK = new RegExp(
  String.raw`(?<!\d)(?:(?<date>${DATE_WORD})[T\s]*)?(?:(?<period>${PERIOD})\s*)?(?<hour>\d{1,2})(?::(?<minute>\d{1,2})|\s*[点时](?:钟|整|(?:\s*(?<pointMinute>半|1刻钟?|3刻钟?|\d{1,2})分?))?)(?!\d)`, 'g');
const LATE_PERIOD = /下午|傍晚|晚上|夜里|夜间/;
const NEXT_DAY = /次日|第二天/;
const CLAUSE = /[,。;.!?！？\n]/;
const SHIFT = /(?:(?:把|将)?((?:最晚|最迟)?(?:出发|到达|抵达|截止)(?:时间|时刻)?|最晚|最迟)\s*)?(提前|推迟|延后|往后推|往前挪)\s*(\d+(?:\.\d+)?)\s*(小时|分钟)\s*(?:再)?(出发|动身|启程|到达|抵达|到)?/g;
const FROM_NOW = /(?:(?:把|将)?((?:最晚|最迟)?(?:到达|抵达|截止)时间)(?:改到|改成|改为|调整为)?)?(?:从现在(?:起|开始)?|再过|过)?\s*(\d+(?:\.\d+)?)\s*(小时|分钟)\s*(?:以|之)?后\s*(?:再)?(出发|动身|启程|走|抵达|到达?|(?=从|去|前往|[,。;!?！？]|$))/;

// Revisions shift the corresponding prior clock. "N minutes from now"
// references the current Shanghai clock, even in a follow-up.
function relativeTimes(text) {
  const result = {};
  for (const shift of text.matchAll(SHIFT)) {
    const [, prefix, action, count, unit, suffix] = shift;
    const before = text.slice(0, shift.index).split(CLAUSE).at(-1);
    if (!prefix && !suffix && /停留|参观|游玩/.test(before)) continue;
    const target = /到|抵达|截止|^最[晚迟]$/.test(suffix || prefix || '') ? 'arrival' : 'departure';
    const sign = /提前|往前/.test(action) ? -1 : 1;
    result[target] = { phrase: shift[0], revision: true, minutes: sign * Math.round(+count * (unit === '小时' ? 60 : 1)) };
  }
  const later = FROM_NOW.exec(text);
  if (later && !/(?:停留|参观|游玩|逛|待|休息|玩|乘车|步行|骑行|候车|等车)\s*$/.test(text.slice(0, later.index))) {
    const [, prefix, count, unit, suffix] = later;
    const arrival = prefix || /到|抵达/.test(suffix);
    // Keep the verb when it introduces a destination, e.g. 半小时后到外滩.
    const phrase = arrival && suffix && /^[\p{Script=Han}]/u.test(text.slice(later.index + later[0].length))
      ? later[0].slice(0, -suffix.length) : later[0];
    result[arrival ? 'arrival' : 'departure'] ??= { phrase, minutes: Math.round(+count * (unit === '小时' ? 60 : 1)) };
  }
  const now = /现在(?:就)?(?:出发|动身|启程)/.exec(text);
  if (now) result.departure ??= { phrase: now[0], minutes: 0 };
  return result;
}

function shiftTime(stamp, minutes) {
  const shifted = new Date(Date.parse(stamp + 'Z') + minutes * 60_000);
  if (!Number.isFinite(shifted.valueOf())) throw new Error('相对时间无效，请检查出发时间。');
  return shifted.toISOString().slice(0, 16);
}

function chineseNumber(value) {
  const digits = value.replace(/[零〇一二两三四五六七八九]/g, c => '零一二三四五六七八九'.indexOf(c === '两' ? '二' : c === '〇' ? '零' : c));
  if (/^\d+$/.test(digits)) return String(Number(digits));
  const parts = /^(?:(\d)百)?(?:([1-9]?)十)?(\d)?$/.exec(digits.replace(/0(?=\d)/g, ''));
  if (!parts) return value;
  return String(100 * (parts[1] || 0) + 10 * (parts[2] === '' ? 1 : parts[2] || 0) + Number(parts[3] || 0));
}

export function normalizeTripText(text) {
  return text.normalize('NFKC')
    .replace(/(\d{4})\/(\d{1,2})\/(\d{1,2})/g, '$1-$2-$3')
    .replace(/钟头/g, '小时').replace(/半\s*个\s*小时/g, '半小时')
    .replace(/([零〇一二两三四五六七八九十百\d]+)\s*个\s*小时/g, '$1小时')
    .replace(/((?:周|星期|礼拜)[一二三四五六日天])(?=[零〇一二两三四五六七八九十])/g, '$1 ')
    .replace(/[零〇一二两三四五六七八九十百]+(?=\s*(?:年|月[\d零〇一二两三四五六七八九十]|(?:个)?(?:半)?小时|分钟|点|时(?!间|长)|[处个座]))/g, chineseNumber)
    .replace(/(月)([一二两三四五六七八九十]+)(?=[日号])/g, (_, m, n) => m + chineseNumber(n))
    .replace(/([点时]\s*)([零〇一二两三四五六七八九十]+)(?=分|刻|整|出发|到|前|从|去|左右|启程|动身|抵达|之前|以前|结束|[,。;!?\s]|$)/g, (_, unit, n) => unit + chineseNumber(n))
    .replace(/(\d+)\s*(?:个\s*半\s*小时|个?小时半)/g, '$1.5小时')
    .replace(/(\d+)\s*(?:个小时|h(?:ours?|rs?)?\b)/gi, '$1小时').replace(/半\s*小时/g, '0.5小时')
    .replace(/小时\s*(?:又)?([一二三123])刻钟/g, (_, n) => '小时' + Number(chineseNumber(n)) * 15 + '分钟')
    .replace(/(\d+(?:\.\d+)?)\s*小时\s*(?:零|又)?\s*(\d+)\s*分(?:钟)?/g,
      (_, hours, minutes) => (Number(hours) * 60 + Number(minutes)) + '分钟')
    .replace(/(?<![点时])([一二三四1234])刻钟/g, (_, n) => Number(chineseNumber(n)) * 15 + '分钟');
}

export function withoutTripClocks(text) {
  let normalized = normalizeTripText(text);
  for (const { phrase } of Object.values(relativeTimes(normalized))) normalized = normalized.replace(phrase, '');
  return normalized.replace(TRIP_CLOCK, '').replace(new RegExp(DATE_WORD + '|' + PERIOD, 'g'), '');
}

function resolveTripDate(word, today, departureDate) {
  if (!word) return departureDate;
  const calendar = /^(?:(\d{4})[-年])?(\d{1,2})[-月](\d{1,2})[日号]?$/.exec(word);
  if (calendar) {
    const md = calendar[2].padStart(2, '0') + '-' + calendar[3].padStart(2, '0');
    const year = calendar[1] || Number(today.slice(0, 4)) + Number(md < today.slice(5));
    const date = year + '-' + md;
    if (!parseDateTimeLocal(date + 'T00:00')) throw new Error('日期无效，请检查「' + word + '」。');
    return date;
  }
  const week = /^(下下|下|本|这)?(?:周|星期|礼拜)(.)$/.exec(word);
  const nextDay = NEXT_DAY.test(word);
  let offset = word === '大后天' ? 3 : word === '后天' ? 2 : nextDay || /^明/.test(word) ? 1 : 0;
  if (week) {
    const weekday = (new Date(today + 'T00:00Z').getUTCDay() + 6) % 7;
    offset = '一二三四五六日'.indexOf(week[2].replace('天','日')) - weekday;
    if (week[1]?.startsWith('下')) offset += week[1].length * 7;
    else if (!week[1] && offset < 0) offset += 7;
  }
  const date = new Date(Date.parse((nextDay ? departureDate : today) + 'T00:00Z') + offset * 86_400_000);
  return Number.isFinite(date.valueOf()) ? date.toISOString().slice(0, 10) : undefined;
}

export function parseTripSchedule(instruction, now, activities = false, previousWhen, previousDeadline) {
  const text = normalizeTripText(instruction);
  const clocks = [...text.matchAll(TRIP_CLOCK)];
  const today = now.slice(0, 10);
  const deadlinePrefix = activities
    ? /(?:最晚|最迟|不晚于|必须在|须在|玩到|逛到|安排到)\s*(?:于|在)?\s*$/
    : /(?:最晚|最迟|不晚于|必须在|须在)\s*(?:于|在)?\s*$/;
  let departure, deadline, rangeEnd = -1;
  let remaining = text;
  for (const [i, match] of clocks.entries()) {
    const start = match.index;
    const end = start + match[0].length;
    const previous = clocks[i - 1];
    const context = text.slice(previous ? previous.index + previous[0].length : 0, start);
    const before = context.split(CLAUSE).at(-1);
    const after = text.slice(end, clocks[i + 1]?.index);
    const dateMatch = !match.groups.date && [...context.matchAll(new RegExp(DATE_WORD, 'g'))].at(-1);
    const date = match.groups.date || dateMatch?.[0];
    const period = match.groups.period || context.match(new RegExp('(' + PERIOD + ')[,\\s]*$'))?.[1]
      || (/今晚|明晚/.test(date) ? '晚上' : /明早|今早/.test(date) ? '早上' : '');
    const hour = Number(match.groups.hour);
    const part = match.groups.pointMinute;
    const minute = part === '半' ? 30 : part?.includes('刻') ? Number(part[0]) * 15 : Number(match.groups.minute ?? part ?? 0);
    if (hour > 23 || minute > 59) throw new Error('时间无效，请检查「' + match[0] + '」。');
    const pm = LATE_PERIOD.test(period) || period === '中午' && hour < 6;
    const midnight = (hour === 0 || hour === 12) && /晚上|夜里|夜间/.test(period);
    const zeroHour = midnight || hour === 12 && period === '凌晨';
    const clock = (zeroHour ? 0 : hour < 12 && pm ? hour + 12 : hour) * 60 + minute;
    const value = { date, clock, period, midnight, shortHour: /^(?:[1-9]|1[01])$/.test(match.groups.hour) };
    const explicitDeparture = /^\s*(?:(?:之前|以前|前)\s*)?(?:出发|启程|动身)/.test(after);
    const startsRange = i + 1 < clocks.length && /^\s*(?:到|至|[-—–~])\s*$/.test(after);
    const prefixed = deadlinePrefix.test(before) || /(?:到达时间|抵达时间|截止时间|最晚到达|最迟到达)(?:改为|改到|改成|是|为|在)?\s*$/.test(before);
    const suffixed = /^\s*(?:之前|以前|前|到|抵达)/.test(after)
      || activities && /^\s*(?:结束|返回|回去|回到)/.test(after);
    if (i === rangeEnd || !explicitDeparture && !startsRange && (prefixed || suffixed)) {
      if (!deadline) {
        deadline = value;
        remaining = text.slice(0, start) + text.slice(end);
        if (dateMatch && !/[,。;]/.test(context.slice(dateMatch.index))) {
          const offset = start - context.length + dateMatch.index;
          remaining = remaining.slice(0, offset) + remaining.slice(offset + date.length);
        }
      }
    } else {
      departure ??= value;
      if (startsRange) rangeEnd = i + 1;
    }
  }
  const dateHint = remaining.match(new RegExp(DATE_WORD))?.[0]
    ?? (!departure && previousWhen && /(?:日期|行程|出发|改到|改成|改为)/.test(text)
      && !/(?:截止|到达)时间改/.test(text) && !NEXT_DAY.test(deadline?.date) ? deadline?.date : undefined);
  const prior = parseDateTimeLocal(previousWhen);
  let departureDate = resolveTripDate(departure?.date || dateHint, today, prior?.date || today);
  if (departure?.midnight) departureDate = resolveTripDate('次日', today, departureDate);
  const { departure: relative, arrival: arrivalShift } = relativeTimes(text);
  if (relative && (!departure || relative.revision)) {
    if (relative.revision && !prior && !departure && relative.minutes < 0) {
      throw new Error('请先指定原出发时间，再调整提前量。');
    }
    const base = departure ? clockToInput(departure.clock, departureDate)
      : relative.revision && prior ? departureDate + previousWhen.slice(10) : now;
    const shifted = parseDateTimeLocal(shiftTime(base, relative.minutes));
    departure = { clock: shifted.min };
    departureDate = shifted.date;
  }
  let deadlineDate = resolveTripDate(deadline?.date, today, departureDate);
  let finish = deadline?.clock;
  const start = departure?.clock ?? prior?.min;
  // “晚上十二点” marks the end of the named day. “次日凌晨”
  // already identifies the right date and must not advance twice.
  const nightTrip = deadline && !deadline.date && start >= 18 * 60;
  if (nightTrip && !deadline.period && finish >= 720 && finish < 780) finish -= 720;
  const afterMidnight = nightTrip && finish < 6 * 60 && (!deadline.period || deadline.period === '凌晨');
  if ((deadline?.midnight && (deadline.date || !departure?.midnight)) || afterMidnight) {
    deadlineDate = resolveTripDate('次日', today, deadlineDate);
  }
  if (deadline && deadlineDate === departureDate && deadline.shortHour && !deadline.period
    && start >= 12 * 60 && finish <= start && finish + 12 * 60 > start) {
    finish += 12 * 60;
  }
  // A period alone must not silently reuse a previous departure in the opposite half of the day.
  const period = !departure && !clocks.length && /凌晨|清晨|早晨|早上|上午|今早|明早|中午|下午|傍晚|晚上|今晚|明晚|夜间|夜里/.exec(text)?.[0];
  const periodHour = !period ? undefined : /凌晨/.test(period) ? 1 : /早|上午/.test(period) ? 9
    : /中午/.test(period) ? 12 : /下午/.test(period) ? 14 : /傍晚/.test(period) ? 18 : 20;
  const baseClock = (prior ?? parseDateTimeLocal(now))?.min;
  const inferred = periodHour != null ? periodHour * 60 : dateHint && (!deadline || prior) ? baseClock : undefined;
  const stamp = (value, date) => value == null || !date ? undefined : clockToInput(value, date);
  let arriveBy = stamp(finish, deadlineDate);
  if (arrivalShift && !arrivalShift.revision) {
    arriveBy = shiftTime(now, arrivalShift.minutes);
  } else if (arrivalShift) {
    if (!arriveBy && !parseDateTimeLocal(previousDeadline)) {
      throw new Error('请先指定原到达时间，再调整提前或推迟的分钟数。');
    }
    // Keep the original overnight offset if the user also moved the trip.
    const days = !arriveBy && prior ? (Date.parse(departureDate) - Date.parse(prior.date)) / 86_400_000 : 0;
    arriveBy = shiftTime(arriveBy ?? previousDeadline, days * 1440 + arrivalShift.minutes);
  }
  return {
    departAt: stamp(departure?.clock ?? (activities ? undefined : inferred), departureDate),
    approximatePeriod: periodHour != null,
    arriveBy,
    dateHint: dateHint && departureDate,
    remaining,
  };
}

/** 0=工作日, 1=周末, 2=全周通用 */
export function dayType(dow) {
  return dow === 0 || dow === 6 ? 1 : 0;
}

export function dayTypeName(t) {
  return t === 1 ? '双休日' : '工作日';
}

/** 时间窗解析 "7:00~9:00" -> {a,b} 分钟 */
export function parseWindow(txt) {
  const t = String(txt || '').replace(/：/g, ':').replace(/[～\-—~]/g, '~');
  const m = /^(\d{1,2}):(\d{2})~(\d{1,2}):(\d{2})$/.exec(t.trim());
  if (!m) return null;
  return { a: +m[1] * 60 + +m[2], b: +m[3] * 60 + +m[4] };
}

/** 分钟 -> "08:30"（跨日加 "次日"） */
export function fmtClock(min) {
  const v = Math.round(min);
  const day = Math.floor(v / 1440);
  const mm = ((v % 1440) + 1440) % 1440;
  const h = Math.floor(mm / 60), s = mm % 60;
  const base = `${String(h).padStart(2, '0')}:${String(s).padStart(2, '0')}`;
  if (day === 1) return '次日 ' + base;
  if (day > 1) return `+${day}天 ` + base;
  return base;
}

export function clockToInput(min, dateStr) {
  const mm = ((Math.round(min) % 1440) + 1440) % 1440;
  const h = String(Math.floor(mm / 60)).padStart(2, '0');
  const s = String(mm % 60).padStart(2, '0');
  return `${dateStr}T${h}:${s}`;
}
