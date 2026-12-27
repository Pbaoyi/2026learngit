// Local geometry is WGS84. AMap expects GCJ-02, as in the inverse conversion in build_data.py.
function amapPoint({ lon, lat }) {
  const x = lon - 105, y = lat - 35;
  const wave = (v, a, b) => (a * Math.sin(v) + b * Math.sin(v / 3)) * 2 / 3;
  const common = wave(6 * x * Math.PI, 20, 20);
  const dLat = -100 + 2 * x + 3 * y + .2 * y ** 2 + .1 * x * y + .2 * Math.sqrt(Math.abs(x))
    + common + wave(y * Math.PI, 20, 40) + (160 * Math.sin(y * Math.PI / 12) + 320 * Math.sin(y * Math.PI / 30)) * 2 / 3;
  const dLon = 300 + x + 2 * y + .1 * x ** 2 + .1 * x * y + .1 * Math.sqrt(Math.abs(x))
    + common + wave(x * Math.PI, 20, 40) + (150 * Math.sin(x * Math.PI / 12) + 300 * Math.sin(x * Math.PI / 30)) * 2 / 3;
  const radians = lat * Math.PI / 180;
  const eccentricity = .006693421622965943;
  const magic = 1 - eccentricity * Math.sin(radians) ** 2;
  const radius = 6378245 / Math.sqrt(magic);
  const adjustedLat = lat + dLat * 180 * magic / (radius * (1 - eccentricity) * Math.PI);
  const adjustedLon = lon + dLon * 180 / (radius * Math.cos(radians) * Math.PI);
  return `${adjustedLon.toFixed(6)},${adjustedLat.toFixed(6)}`;
}

export function comparisonSegments(plan, places) {
  const stops = plan.legs.filter((leg) => leg.type === 'stop' && !leg.destination);
  return places.slice(1).map((to, index) => ({ from: places[index], to,
    minutes: (stops[index]?.departClock ?? plan.destinationArrivalClock) - (stops[index - 1]?.arriveClock ?? plan.departClock) }));
}

export async function compareAmap(segment, fetcher = fetch) {
  try {
    const response = await fetcher('/api/amap-directions', { method: 'POST', signal: AbortSignal.timeout(5500),
      headers: { 'content-type': 'application/json', 'x-planner-request': '1' },
      body: JSON.stringify({ origin: amapPoint(segment.from), destination: amapPoint(segment.to) }) });
    if (!response.ok) return { status: 'unavailable' };
    const payload = await response.json();
    if (payload.status !== 'ok') return { status: payload.status === 'unconfigured' ? 'unconfigured' : 'unavailable' };
    const number = (value) => (typeof value === 'string' && value.trim() || typeof value === 'number') && Number(value) >= 0
      && Number.isFinite(Number(value)) ? Number(value) : undefined;
    const candidates = Array.isArray(payload.transits) ? payload.transits : [];
    const plans = candidates.flatMap((plan) => {
      const duration = number(plan?.duration);
      if (!duration) return [];
      const lines = Array.isArray(plan.segments) ? plan.segments.flatMap((segment) => {
        const name = segment?.bus?.buslines?.[0]?.name;
        return typeof name === 'string' ? [name.split('(')[0].slice(0, 40)] : [];
      }) : [];
      return [{ minutes: duration / 60, walkM: number(plan.walking_distance), fare: number(plan.cost), lines }];
    }).sort((a, b) => a.minutes - b.minutes);
    return plans.length ? { status: 'ok', plan: plans[0] } : { status: 'empty' };
  } catch {
    return { status: 'unavailable' };
  }
}
