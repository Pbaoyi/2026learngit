import { selectRoutes, travelMinutes } from './route-efficiency.js';
import { haversine } from './geo.js';
import { computeWeights, modeById, walkingSliders } from './prefs.js';
import { fmtClock, parseDateTimeLocal } from './time.js';
export { discoverStops } from './tour.js';

export function accessFailure(diagnostics, request) {
  const reasons = diagnostics.missingAccess?.map(({ role, name, offNetwork, inWater }) =>
    role + '「' + name + '」' + (inWater ? '在底图标注的水域内，无法确认步行接驳'
      : offNetwork ? '附近未匹配到可用步行道路' : '未找到通往地铁站口的步行路径'));
  return (reasons?.join('。') || '未找到步行接驳') + '。' +
    (request.accessibility ? '无障碍模式下不推测未知通道，请改选可通行的出入口。' : '请将对应地点移到附近道路或实际出入口。');
}

export function estimatedAccess(plan) {
  return plan.legs.flatMap(leg => [
    ...(leg.estimatedStartM ? [{ name: leg.from, meters: Math.round(leg.estimatedStartM) }] : []),
    ...(leg.estimatedEndM ? [{ name: leg.to, meters: Math.round(leg.estimatedEndM) }] : []),
  ]);
}

// Preview only local data. Recompute the final request after place confirmation and any live updates.
export function checkRoute(rail, request, combined) {
  const metro = rail.plan(request);
  const plans = combined ? selectRoutes(combined.resolve(combined.search(request, metro)).all, request) : metro.plans;
  const { closedVisits, disconnectedWalking } = metro.diagnostics;
  if (!plans.length) return { feasible: false, closedVisits, message: closedVisits.length ? '开放时段排不下游玩'
    : disconnectedWalking ? accessFailure(metro.diagnostics, request) : '当前出发、到达或候车限制下未找到可行路线' };
  return { feasible: true, transport: combined ? 'comprehensive' : 'metro', date: request.date,
    departureTime: fmtClock(request.departMin), options: plans.slice(0, 3).map(p => ({
      unverifiedWalks: estimatedAccess(p), lines: p.usedLines, transfers: p.transfers, travelMinutes: Math.round(travelMinutes(p)),
      waitingMinutes: Math.round(p.waitSec / 60), walkingMeters: Math.round(p.walkM), cyclingMeters: Math.round(p.bikeM || 0),
      visitMinutes: p.visitMin, venueWaitMinutes: Math.round(p.venueWaitMin),
      arrivalTime: fmtClock(p.destinationArrivalClock), endTime: fmtClock(p.arriveClock),
      totalMinutes: Math.round(p.totalMin), estimatedFare: p.fareUnknown ? undefined : p.fare,
    })) };
}

export function routingRequest(query) {
  const time = parseDateTimeLocal(query.when);
  if (!time) throw new Error('请填写有效的出发日期和时间。');
  if (!query.from || !query.to || query.via.some((place) => !place)) {
    throw new Error('请从搜索建议或地图中选择地点。');
  }
  const places = [query.from, ...query.via, query.to];
  if (places.some((place, i) => i && haversine(place.lon, place.lat, places[i - 1].lon, places[i - 1].lat) < 1)) {
    throw new Error('相邻的行程地点需要不同。');
  }
  const readDeadline = (value, label) => {
    if (!value) return Infinity;
    const parsed = parseDateTimeLocal(value);
    const elapsed = parsed && (parsed.dateObj - time.dateObj) / 60_000;
    if (!elapsed || elapsed <= 0) throw new Error(label + '需要晚于出发时间。');
    return time.min + elapsed;
  };
  const finish = Math.min(readDeadline(query.finishBy, '最晚结束时间'), query.discoveryFinish ?? Infinity);
  const deadline = Math.min(readDeadline(query.arriveBy, '最晚到达时间'), finish);
  return {
    from: query.from, to: query.to, via: query.via, departMin: time.min, dow: time.dow, date: time.date,
    weights: computeWeights(query.mode, { ...modeById(query.mode).sliders, ...query.sliders, ...walkingSliders(query) }),
    maxWait: query.maxWait ?? 45, maxCandidates: 8,
    deadline: Number.isFinite(deadline) ? deadline : undefined,
    finishDeadline: Number.isFinite(finish) ? finish : undefined,
    walkSpeed: query.mode === 'care' ? 0.95 : 1.25, stairsPenalty: query.mode === 'care' ? 0.95 : 0.28,
    accessibility: query.mode === 'care',
    avoidDetours: query.avoidDetours || undefined,
    destinationStayMin: query.destinationStayMin || 0,
  };
}
