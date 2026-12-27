// 寻路引擎命令行自测（不依赖浏览器）
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { MetroGraph } from '../app/src/core/graph.js';
import { planRoutes } from '../app/src/core/router.js';
import { computeWeights, MODES } from '../app/src/core/prefs.js';
import { fmtClock, parseDateTimeLocal } from '../app/src/core/time.js';
import { fmtMin, fmtDist } from '../app/src/core/geo.js';

const ROOT = path.dirname(path.dirname(fileURLToPath(import.meta.url)));
const raw = JSON.parse(fs.readFileSync(path.join(ROOT, 'data/metro_graph.json'), 'utf8'));
const poi = JSON.parse(fs.readFileSync(path.join(ROOT, 'data/poi.json'), 'utf8'));
const graph = new MetroGraph(raw);
console.log(`节点 ${graph.nodes.size} / 站点 ${graph.stationNodes.size}`);

function findPlace(name) {
  const hit = poi.filter((p) => p.n === name);
  if (hit.length) return { lon: hit[0].lon, lat: hit[0].lat, name };
  for (const [st, nodes] of graph.stationNodes) {
    if (st.includes(name)) return { lon: nodes[0].lon, lat: nodes[0].lat, name: st };
  }
  throw new Error('未找到: ' + name);
}

function run(fromName, toName, when, modeId, slidersOverride = {}, via = []) {
  const mode = MODES.find((m) => m.id === modeId);
  const sliders = { ...mode.sliders, ...slidersOverride };
  const weights = computeWeights(modeId, sliders);
  const dt = parseDateTimeLocal(when);
  const t0 = Date.now();
  const res = planRoutes(graph, {
    from: findPlace(fromName), to: findPlace(toName), via: via.map(findPlace),
    departMin: dt.min, dow: dt.dow, weights, maxCandidates: 5,
  });
  const ms = Date.now() - t0;
  console.log(`\n=== ${fromName} → ${toName} | ${mode.name} | 出发 ${fmtClock(dt.min)} | ${ms}ms ===`);
  if (!res.plans.length) { console.log('  无可用方案'); return; }
  for (const p of res.plans) {
    const badge = p.onPareto ? '★' : ' ';
    console.log(`${badge} [${p.strategyLabel}] ${fmtMin(p.totalMin)} | ${fmtClock(p.departClock)}→${fmtClock(p.arriveClock)} | 换乘${p.transfers} 步行${fmtDist(p.walkM)} 等车${fmtMin(p.waitSec / 60)} 票¥${p.fare} ±${p.sigmaMin.toFixed(1)}分`);
    console.log('    ' + p.legs.map((l) => {
      if (l.type === 'ride') return `${l.lineName}(${l.from}→${l.to},${l.stops}站)`;
      if (l.type === 'transfer') return `换乘@${l.station}${l.exit ? '(出站)' : ''}${Math.round(l.m)}m`;
      return `${l.kind === 'access' ? '步行到' : '步行至'}${l.toStation || l.fromStation}${Math.round(l.m)}m`;
    }).join(' → '));
  }
}

run('人民广场', '虹桥火车站', '2026-11-30T08:30', 'fast');
run('人民广场', '虹桥火车站', '2026-11-30T08:30', 'commute');
run('五角场', '迪士尼', '2026-11-30T09:00', 'tour');
run('徐家汇', '龙阳路', '2026-11-30T07:45', 'fast');
run('静安寺', '浦东1号2号航站楼', '2026-11-30T07:45', 'care');
run('上海南站', '复旦大学', '2026-11-30T08:00', 'fast');
run('人民广场', '虹桥火车站', '2026-11-30T23:20', 'fast');
run('人民广场', '虹桥火车站', '2026-11-30T05:10', 'fast');
