import { travelMinutes } from './route-efficiency.js';
import { fmtDist } from './geo.js';
import { facilityReason } from './accessibility.js';

function movement(plan) {
  if (plan.multimodal) {
    const modes = ['ride', 'bus', 'bike', 'walk'].filter((type) => plan.legs.some((leg) => leg.type === type))
      .map((type) => ({ ride: '地铁', bus: '公交', bike: '共享单车', walk: '步行' })[type]);
    return modes.join('、') + '组合。';
  }
  const rides = plan.legs.filter((leg) => leg.type === 'ride');
  if (!rides.length) return '全程步行。';
  if (rides.length === 1) return `${rides[0].lineName}直达。`;
  const transfers = [...new Set(plan.legs.filter((leg) => leg.type === 'transfer').map((leg) => leg.station))];
  if (transfers.length) return `${transfers.join('、')}换乘。`;
  return '分段乘车，可中途停留。';
}

const metrics = [
  { metric: (plan) => plan.destinationArrivalClock, gap: 0.75, benefit: (value) => `早到约 ${Math.round(value)} 分钟` },
  { metric: (plan) => plan.transfers, gap: 1, benefit: (value) => `少换乘 ${value} 次` },
  { metric: (plan) => plan.walkM, gap: 60, benefit: (value) => `少走约 ${fmtDist(value)}` },
  { metric: (plan) => plan.waitSec / 60, gap: 0.75, benefit: (value) => `少等约 ${Math.round(value)} 分钟` },
  { metric: (plan) => plan.bufferMin, gap: 0.75, benefit: (value) => `少预留约 ${Math.round(value)} 分钟` },
];
const fare = { metric: (plan) => plan.fare, gap: 1, benefit: (value) => `估算票价少 ¥${value}` };

export function routeHighlight(plan, plans) {
  const comparableFares = plans.filter((other) => !other.fareUnknown && Number.isFinite(other.fare));
  const lowFare = (other) => other.fareMin ?? other.fare;
  if (comparableFares.includes(plan) && comparableFares.every((other) => other === plan || lowFare(other) >= plan.fare)
    && comparableFares.some((other) => lowFare(other) >= plan.fare + 1)) return '省钱';
  if (plans.every((other) => other.walkM >= plan.walkM - 5) && plans.some((other) => other.walkM >= plan.walkM + 100)) return '少步行';
  if (plans.every((other) => travelMinutes(other) >= travelMinutes(plan) - .2)
    && plans.some((other) => travelMinutes(other) >= travelMinutes(plan) + 1)) return '用时最短';
  if (plans.every((other) => other.transfers >= plan.transfers) && plans.some((other) => other.transfers > plan.transfers)
    && plan.legs.some((leg) => ['ride', 'bus'].includes(leg.type))) return '少换乘';
  return '';
}

function transportReason(plan, plans, mode) {
  if (plans.length < 2) return movement(plan);
  const first = plans[0];
  const fastest = plans.reduce((a, b) => a.destinationArrivalClock <= b.destinationArrivalClock ? a : b);
  const reference = plan === first ? fastest : first;
  const ordered = plan === first && mode === 'care' ? [metrics[2], metrics[1], metrics[3], metrics[0], metrics[4]]
    : mode === 'commute' ? [fare, metrics[2], metrics[3], metrics[1], metrics[4], metrics[0]] : metrics;
  const gain = (entry) => entry.metric(reference) - entry.metric(plan);
  const satisfied = ordered.find((entry) => gain(entry) >= entry.gap);
  const delay = Math.round(plan.destinationArrivalClock - reference.destinationArrivalClock);
  if (satisfied) {
    const label = plan === first ? '比最快方案' : '比首选';
    const trade = delay > 0 ? `，晚到约 ${delay} 分钟`
      : mode === 'commute' && plan.fare > reference.fare ? `，估算票价多 ¥${plan.fare - reference.fare}`
      : plan.walkM >= reference.walkM + 60 ? `，多走约 ${fmtDist(plan.walkM - reference.walkM)}`
        : plan.transfers > reference.transfers ? `，多换乘 ${plan.transfers - reference.transfers} 次` : '';
    return `${label}${satisfied.benefit(gain(satisfied))}${trade}。`;
  }
  if (plan === fastest && plans.some((other) => other.destinationArrivalClock >= plan.destinationArrivalClock + 0.75)) {
    return '预计最早到达。';
  }
  return movement(plan);
}

export function reasonForRoute(plan, plans, mode) {
  return (mode === 'care' && facilityReason(plan)) || transportReason(plan, plans, mode);
}

export function reasonForVisit(option, options) {
  const { visit, bridge } = option;
  const fastest = Math.min(...options.map((candidate) => candidate.addedMin));
  const stopMinutes = Math.round(visit.staySec / 60);
  if (bridge) return `${bridge.alightStation}下车，游览 ${stopMinutes} 分钟后从${bridge.boardStation}上车。`;
  if (option.addedMin <= fastest + 0.5 && options.length > 1) return '游览方案中额外用时最少。';
  return visit.hoursChecked ? `开放时段内可游览 ${stopMinutes} 分钟。` : `可留 ${stopMinutes} 分钟游览。`;
}
