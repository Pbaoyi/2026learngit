export const AVOID_DETOURS = /不(?:要|想)?绕路|别绕路|避免绕路|尽量(?:走直达|不绕)/;

export function travelMinutes(plan) {
  return plan.totalMin - (plan.visitMin ?? 0) - (plan.venueWaitMin ?? 0);
}

export function railBacktrackMeters(plan) {
  const seen = new Set();
  let repeated = 0;
  for (const leg of plan.legs) {
    if (leg.type !== 'ride' || !leg.stopList?.length) continue;
    const distance = leg.m / leg.stopList.length;
    let previous = leg.from;
    for (const station of leg.stopList) {
      const edge = JSON.stringify([leg.line, ...[previous, station].sort()]);
      if (seen.has(edge)) repeated += distance;
      seen.add(edge);
      previous = station;
    }
  }
  return repeated;
}

export function quickestRoute(plans) {
  return plans.reduce((best, plan) => !best || travelMinutes(plan) < travelMinutes(best) ? plan : best, null);
}

export function recommendRoute(plans, weights) {
  const first = plans[0];
  if (!first || !weights.fare || weights.walk < .3 || first.walkM < 650) return first;
  // In a near tie, expose the substantially shorter walk as the balanced recommendation.
  const saving = weights.walk >= .55 ? 300 : 550;
  const alternatives = plans.filter((plan) => travelMinutes(plan) <= travelMinutes(first) + 2
    && plan.walkM <= first.walkM - saving
    && (plan.transfers <= first.transfers || (weights.walk >= 1.8 && weights.transfer < 6
      && plan.transfers === first.transfers + 1 && first.walkM - plan.walkM >= 450))
    && (plan.bikeM ?? 0) <= (first.bikeM ?? 0) && !plan.fareUnknown
    && (!weights.wait || weights.wait < 1.65 || plan.waitSec <= first.waitSec + 180)
    && plan.fare <= (first.fareMin ?? first.fare) + 3 && (plan.referenceBuses ?? 0) <= (first.referenceBuses ?? 0));
  return alternatives[0] ?? first;
}

export function practicalRoutes(plans, request) {
  const fastest = quickestRoute(plans);
  if (!fastest || request.accessibility) return plans;
  const extra = request.avoidDetours ? 6 : Math.min(18, Math.max(9, travelMinutes(fastest) * .32));
  const distance = (plan) => plan.legs.reduce((sum, leg) => sum + leg.m, 0);
  const baselineM = distance(fastest);
  return plans.filter((plan) => {
    if (plan === fastest) return true;
    const added = travelMinutes(plan) - travelMinutes(fastest);
    const largeDetour = distance(plan) > baselineM * 1.35 + 1400;
    const clearBenefit = plan.walkM <= fastest.walkM - 450 || plan.transfers < fastest.transfers
      || plan.fare != null && fastest.fare != null && !plan.fareUnknown && plan.fare <= fastest.fare - 2;
    return added <= extra && (!largeDetour || (!request.avoidDetours && clearBenefit) || added <= 4);
  });
}

// Input is already ranked by the mode's generalized cost. Keep distinct trade-offs
// before filling any spare slots with the next best line combinations.
export function selectRoutes(ranked, request) {
  if (!ranked.length) return [];
  const fastest = quickestRoute(ranked);
  const margin = request.avoidDetours ? 6 : Math.min(30, Math.max(16, travelMinutes(fastest) * .4));
  const fare = (p) => p.fareUnknown ? Infinity : p.fare;
  const candidates = ranked.filter((p) => travelMinutes(p) <= travelMinutes(fastest) + margin
    || (!request.avoidDetours && request.weights.fare && fare(p) < fare(fastest) && travelMinutes(p) <= travelMinutes(fastest) + 30)
    || (request.accessibility && p === ranked[0]));
  const better = (a, b) => travelMinutes(a) <= travelMinutes(b) && a.destinationArrivalClock <= b.destinationArrivalClock && a.walkM <= b.walkM
    && a.transfers <= b.transfers && a.transferM <= b.transferM && fare(a) <= fare(b)
    && (a.bikeM || 0) <= (b.bikeM || 0) && (a.referenceBuses || 0) <= (b.referenceBuses || 0)
    && a.waitSec <= b.waitSec + 60 && a.bufferMin <= b.bufferMin + 1
    && (travelMinutes(a) + 1 < travelMinutes(b) || a.walkM + 100 < b.walkM || a.transfers < b.transfers || fare(a) < fare(b));
  const useful = candidates.filter((p) => p === fastest || p === candidates[0] || request.accessibility
    || !candidates.some((other) => better(other, p)));
  // A shared bike may be unavailable even when there is no live feed.
  // Keep a feasible public-transport alternative visible in that case.
  const backup = fastest.bikeM && !request.avoidDetours
    ? quickestRoute(ranked.filter(p => !p.bikeM && p.legs.some(l => l.type === 'bus' || l.type === 'ride')))
    : null;
  const best = (metric) => useful.reduce((a, b) => metric(a) <= metric(b) ? a : b);
  const choices = new Set([recommendRoute(useful, request.weights), fastest,
    best((p) => p.walkM), best((p) => p.transfers), best(fare), ...(backup ? [backup] : []),
    useful.find((p) => p.legs.some((leg) => leg.type === 'bus')), useful.find((p) => p.bikeM),
    best((p) => p.waitSec), best((p) => p.bufferMin), ...useful]);
  choices.delete(undefined);
  const [first, ...others] = [...choices].slice(0, request.maxCandidates ?? 8);
  return first ? [first, ...others.sort((a, b) => ranked.indexOf(a) - ranked.indexOf(b))] : [];
}
