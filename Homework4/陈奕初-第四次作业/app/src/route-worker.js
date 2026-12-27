import { MetroGraph } from './core/graph.js';
import { RaptorRouter } from './core/raptor.js';
import { checkRoute, discoverStops } from './core/planner.js';
import { loadWalkingNetwork } from './core/walking.js';
import { checkGoalTrip, goalPlans, meetupPlans } from './core/activities.js';
import { BusNetwork } from './core/bus.js';
import { BikeConnections } from './core/cycling.js';
import { ComprehensiveRouter } from './core/comprehensive.js';

let router;
let pois;
let activities;
let comprehensive;

async function loadComprehensive() {
  const data = async (name, compressed = false) => {
    const response = await fetch('/data/' + name);
    if (!response.ok) throw new Error('无法读取本地交通数据。');
    return compressed ? new Response(response.body.pipeThrough(new DecompressionStream('gzip'))).json() : response.json();
  };
  const [buses, bike] = await Promise.allSettled([
    data('bus-network.json.gz', true),
    Promise.all([loadWalkingNetwork('/data/cycling.bin.gz'), data('bike-policy.json')]),
  ]);
  const bus = buses.status === 'fulfilled' ? new BusNetwork(buses.value, router.walking, router.graph.stationList) : null;
  const cycling = bike.status === 'fulfilled' ? new BikeConnections(router.walking, ...bike.value) : null;
  return { engine: new ComprehensiveRouter(router, bus, cycling), missing: [!bus && '公交', !cycling && '共享单车'].filter(Boolean) };
}
self.onmessage = async ({ data }) => {
  const { id, type } = data;
  try {
    if (type === 'init') {
      router = new RaptorRouter(new MetroGraph(data.raw), await loadWalkingNetwork('/data/walking.bin.gz', data.water));
      comprehensive = undefined;
      pois = data.pois;
      activities = [...pois, ...data.dining].map((point) => ({ ...point, name: point.n }));
      self.postMessage({ id, result: true });
      return;
    }
    if (type === 'route-check') {
      const combined = data.transport === 'comprehensive' ? (await (comprehensive ??= loadComprehensive())).engine : undefined;
      self.postMessage({ id, result: checkRoute(router, data.request, combined) });
      return;
    }
    if (type === 'comprehensive' || data.transport === 'comprehensive') {
      comprehensive ??= loadComprehensive();
      const { engine, missing } = await comprehensive;
      const result = type === 'comprehensive'
        ? { ...await engine.plan(data.request, data.metro), missing: data.request.accessibility ? missing.filter((name) => name !== '共享单车') : missing }
        : type === 'goal-check' ? await engine.activity((transport) => checkGoalTrip(transport, data.settings, data.stops, activities))
          : type === 'goal' ? await engine.activity((transport) => goalPlans(transport, activities, data.settings),
            ({ plans }) => plans.map(({ plan }) => plan))
            : { plans: await engine.activity((transport) => meetupPlans(transport, activities, data.settings),
              (plans) => plans.flatMap(({ trips }) => trips.map(({ plan }) => plan))) };
      self.postMessage({ id, result: type === 'comprehensive' || type === 'goal-check' ? result : { ...result, missingAssets: missing } });
      return;
    }
    const result = type === 'route' ? router.plan(data.request)
      : type === 'goal' ? goalPlans(router, activities, data.settings)
        : type === 'goal-check' ? checkGoalTrip(router, data.settings, data.stops, activities)
        : type === 'meetup' ? { plans: meetupPlans(router, activities, data.settings) }
          : discoverStops(router, data.request, data.base, pois, data.budget, data.stay, data.guide);
    self.postMessage({ id, result });
  } catch (error) {
    self.postMessage({ id, error: error.message });
  }
};
