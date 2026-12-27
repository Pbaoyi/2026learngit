// 多准则寻路引擎
//
// 思路：地铁网络很小（500 余个「站×线」节点），可以反复跑标量化的 Dijkstra。
// 用多组权重各求一条最优路径 -> 去重 -> Pareto 过滤 -> 按用户权重排序，
// 得到「一小撮各有取舍」的方案，而不是唯一一条。
//
// 时间模型：等待 = 发车间隔/2（按出行时刻查表），首末班车不可用时该线路直接剪掉。
// 风险模型：把每段的时间波动按方差累加，用 1.28σ 作为 90% 分位的迟到缓冲。

import { walkDistance, WALK_SPEED, haversine } from './geo.js';
import { dayType as dayTypeOf } from './time.js';

const MAX_CLOCK = 30 * 60;        // 最多搜索到次日 06:00
const ACCESS_RADIUS = 3500;       // 步行接驳搜索半径（米）
const ACCESS_LIMIT = 10;          // 每个端点考虑的接驳站数
const LABELS_PER_NODE = 4;        // 每节点保留的非支配标签数

// ------------------------------------------------------------------ 票价

export function fareOf(rideMeters) {
  const km = rideMeters / 1000;
  if (km <= 0) return 0;
  if (km <= 6) return 3;
  return Math.min(15, 3 + Math.ceil((km - 6) / 10));
}

export function railFareOf(legs) {
  let fare = 0, distance = 0;
  for (const leg of legs) {
    if (leg.type === 'ride') distance += leg.m;
    else if (leg.exit || leg.kind === 'egress' || ['stop', 'bus', 'bike'].includes(leg.type)) {
      fare += fareOf(distance);
      distance = 0;
    }
  }
  return fare + fareOf(distance);
}

// ------------------------------------------------------------------ 优先队列

class Heap {
  constructor() { this.a = []; }
  get size() { return this.a.length; }
  push(item) {
    const a = this.a; a.push(item);
    let i = a.length - 1;
    while (i > 0) {
      const p = (i - 1) >> 1;
      if (a[p].cost <= a[i].cost) break;
      [a[p], a[i]] = [a[i], a[p]]; i = p;
    }
  }
  pop() {
    const a = this.a, top = a[0], last = a.pop();
    if (a.length) {
      a[0] = last;
      let i = 0;
      for (;;) {
        const l = 2 * i + 1, r = l + 1;
        let m = i;
        if (l < a.length && a[l].cost < a[m].cost) m = l;
        if (r < a.length && a[r].cost < a[m].cost) m = r;
        if (m === i) break;
        [a[m], a[i]] = [a[i], a[m]]; i = m;
      }
    }
    return top;
  }
}

// ------------------------------------------------------------------ 端点

function endpointsFor(graph, place) {
  const out = [];
  const add = (node, wm, straight, station) => {
    out.push({ node, walkM: wm, walkSec: wm / WALK_SPEED, straight, station });
  };
  if (place.node) {
    add(place.node, 0, 0, graph.nodes.get(place.node).st);
  }
  for (const s of graph.nearbyStations(place.lon, place.lat, ACCESS_RADIUS, ACCESS_LIMIT)) {
    const wm = s.d < 60 ? 0 : walkDistance(place.lon, place.lat, s.lon, s.lat);
    // 换乘站的每条线路都是一个可上车的节点
    for (const n of s.nodes) add(n.node, wm, s.d, s.station);
  }
  const seen = new Map();
  for (const e of out) {
    if (!seen.has(e.node) || seen.get(e.node).walkM > e.walkM) seen.set(e.node, e);
  }
  return [...seen.values()];
}

// ------------------------------------------------------------------ 单次搜索

function sigOf(graph, edges) {
  return edges.map((e) => e.f + '>' + e.t).join('|');
}

/**
 * 在「站×线」网络上做一次带时间依赖的 Dijkstra。
 * 返回每个终点节点的最优标签。
 */
function search(graph, sources, targets, weights, startClock, dayType) {
  const labels = new Map();     // nodeId -> [{cost, clock, ...}]
  const heap = new Heap();

  const dom = (node, cand) => {
    const arr = labels.get(node);
    if (!arr) return false;
    for (const l of arr) {
      if (l.cost <= cand.cost && l.clock <= cand.clock) return true;
    }
    return false;
  };
  const push = (label) => {
    if (dom(label.node, label)) return;
    const arr = labels.get(label.node) || [];
    const kept = arr.filter((l) => !(label.cost <= l.cost && label.clock <= l.clock));
    kept.push(label);
    if (kept.length > LABELS_PER_NODE) {
      kept.sort((a, b) => a.cost - b.cost);
      kept.length = LABELS_PER_NODE;
    }
    labels.set(label.node, kept);
    heap.push(label);
  };

  for (const s of sources) {
    const walkMin = s.walkSec / 60;
    push({
      node: s.node, clock: startClock + walkMin, cost: walkMin * weights.time + (s.walkM / 100) * weights.walk,
      walkM: s.walkM, transfers: 0, waitSec: 0, rideM: 0, sigma2: (walkMin * 0.18) ** 2,
      via: [s], prev: null, edge: null, depth: 0, line: null, onboard: false,
    });
  }

  let guard = 0;
  while (heap.size) {
    const cur = heap.pop();
    if (++guard > 400000) break;
    if (cur.clock > MAX_CLOCK) continue;

    // 已到达终点：仍然继续扩展（终点可能有更优的后续标签），但不从此处再出发
    const isTarget = targets.has(cur.node);

    for (const e of graph.edgesFrom(cur.node)) {
      if (e.k === 'ride') {
        const line = e.line;
        // 只有“从站台重新上车”才计等车；已在车上继续坐不计
        const boarding = !(cur.onboard && cur.line === line);
        let waitSec = 0;
        if (boarding) {
          const w = graph.waitAt(line, cur.node.split('|')[0], cur.clock, dayType);
          if (!w.feasible) continue;            // 该时段此线路不可乘坐 -> 剪枝
          waitSec = w.wait;
        }
        const waitMin = waitSec / 60;
        const rideMin = e.s / 60;
        const clock = cur.clock + waitMin + rideMin;
        if (clock > MAX_CLOCK) continue;
        const cost = cur.cost + waitMin * (weights.time + weights.wait) + rideMin * weights.time;
        const sigma2 = cur.sigma2
          + (waitMin * 0.5) ** 2 * 0.33          // 等待的随机性（均匀分布方差/12）
          + (rideMin * 0.06) ** 2;
        push({
          node: e.t, clock, cost,
          walkM: cur.walkM, transfers: cur.transfers, waitSec: cur.waitSec + waitSec,
          rideM: cur.rideM + e.m, sigma2,
          prev: cur, edge: e, depth: cur.depth + 1, line, onboard: true,
        });
      } else {
        // 换乘通道
        const walkMin = e.s / 60;
        const clock = cur.clock + walkMin;
        if (clock > MAX_CLOCK) continue;
        const cost = cur.cost
          + walkMin * weights.time
          + (e.m / 100) * weights.walk * weights.transferWalk
          + weights.transfer
          + (e.exit ? weights.exit : 0);
        const sigma2 = cur.sigma2 + (walkMin * 0.22) ** 2;
        push({
          node: e.t, clock, cost,
          walkM: cur.walkM + e.m, transfers: cur.transfers + 1, waitSec: cur.waitSec,
          rideM: cur.rideM, sigma2,
          prev: cur, edge: e, depth: cur.depth + 1, line: null, onboard: false,
        });
      }
    }
  }

  return labels;
}

// ------------------------------------------------------------------ 路径还原

function rebuild(label) {
  const edges = [];
  const nodes = [];
  let p = label;
  while (p) {
    nodes.push(p.node);
    if (p.edge) edges.push(p.edge);
    p = p.prev;
  }
  edges.reverse(); nodes.reverse();
  return { edges, nodes };
}

function edgePathOf(label) {
  const out = [];
  let p = label;
  while (p) { if (p.edge) out.push({ edge: p.edge, node: p.node }); p = p.prev; }
  return out.reverse();
}

// ------------------------------------------------------------------ 行程装配

function buildLegs(graph, label, egress) {
  const segs = edgePathOf(label);
  const legs = [];

  // 接驳步行（起点 -> 首个上车站）
  let first = label;
  while (first.prev) first = first.prev;
  const access = first.via && first.via[0] ? first.via[0] : null;
  if (access && access.walkM > 0) {
    legs.push({
      type: 'walk', kind: 'access', m: access.walkM, sec: access.walkSec,
      toStation: graph.nodes.get(first.node).st,
    });
  }

  let i = 0;
  const geom = [];
  if (legs.length) {
    const n0 = graph.nodes.get(first.node);
    geom.push([n0.lon, n0.lat]);
  }

  while (i < segs.length) {
    const { edge } = segs[i];
    if (edge.k === 'ride') {
      const line = edge.line;
      const stations = [];
      const fromNode = graph.nodes.get(edge.f);
      const startStation = fromNode.st;
      let j = i;
      let sec = 0, m = 0;
      const vehicle = [];
      while (j < segs.length && segs[j].edge.k === 'ride' && segs[j].edge.line === line) {
        sec += segs[j].edge.s; m += segs[j].edge.m;
        vehicle.push(segs[j].edge.t);
        j++;
      }
      const lastNode = graph.nodes.get(vehicle[vehicle.length - 1]);
      const lineMeta = graph.lineMeta(line);
      legs.push({
        type: 'ride', line, lineName: lineMeta.name, color: lineMeta.color,
        from: startStation, to: lastNode.st, stops: vehicle.length,
        sec, m, stopList: vehicle.map((id) => graph.nodes.get(id).st),
      });
      // 几何
      const chain = [edge.f, ...vehicle];
      for (let k = 0; k < chain.length - 1; k++) {
        const a = graph.nodes.get(chain[k]), b = graph.nodes.get(chain[k + 1]);
        const sl = graph.sliceTrack(line, a.st, b.st, a.lon, a.lat, b.lon, b.lat);
        for (const c of sl) {
          const last = geom[geom.length - 1];
          if (!last || last[0] !== c[0] || last[1] !== c[1]) geom.push(c);
        }
      }
      i = j;
    } else {
      const a = graph.nodes.get(edge.f), b = graph.nodes.get(edge.t);
      legs.push({
        type: 'transfer', station: a.st, m: edge.m, sec: edge.s,
        exit: !!edge.exit, mode: edge.mode, fromLine: a.line, toLine: b.line,
      });
      const cur = geom[geom.length - 1];
      if (!cur || cur[0] !== a.lon || cur[1] !== a.lat) geom.push([a.lon, a.lat]);
      geom.push([b.lon, b.lat]);
      i++;
    }
  }

  if (egress && egress.walkM > 0) {
    const n = graph.nodes.get(label.node);
    legs.push({ type: 'walk', kind: 'egress', m: egress.walkM, sec: egress.walkSec, fromStation: n.st });
    geom.push([n.lon, n.lat]);
  }
  return { legs, geom };
}

function summarize() { /* deprecated */ }
// ------------------------------------------------------------------ 策略集

function strategyWeights(base) {
  const k = (o) => ({ ...base, ...o });
  return [
    { id: 'user', label: '按你的偏好', w: base, reason: '综合你的全部偏好' },
    { id: 'fast', label: '总用时最短', w: k({ time: 2.2, transfer: base.transfer * 0.35, walk: 0.1, wait: 0.5, transferWalk: 0.2, risk: 0, exit: 0.2 }),
      reason: '这条路总时间最短' },
    { id: 'few', label: '换乘最少', w: k({ transfer: 14, transferWalk: 0.3, time: 1.1 }),
      reason: '换乘次数最少，少折腾' },
    { id: 'walk', label: '走路最少', w: k({ walk: 1.1, transferWalk: 1.3, time: 1.05, transfer: base.transfer }),
      reason: '全程步行最少' },
    { id: 'steady', label: '最稳当', w: k({ risk: 3.4, wait: 1.9, transfer: base.transfer + 1.2, time: 1.05 }),
      reason: '时间波动最小，最不容易迟到' },
    { id: 'calm', label: '少等待', w: k({ wait: 3.0, time: 1.05, transfer: base.transfer }),
      reason: '等车时间最短' },
  ];
}

// ------------------------------------------------------------------ 单段求解

function solveLeg(graph, from, to, weights, startClock, dayType) {
  const sources = endpointsFor(graph, from, weights);
  const egressList = endpointsFor(graph, to, weights);
  if (!sources.length || !egressList.length) return null;

  const targets = new Map();
  for (const e of egressList) {
    if (!targets.has(e.node)) targets.set(e.node, e);
    else if (targets.get(e.node).walkM > e.walkM) targets.set(e.node, e);
  }

  const labels = search(graph, sources, targets, weights, startClock, dayType);

  let best = null;
  for (const [node, egress] of targets) {
    const arr = labels.get(node);
    if (!arr) continue;
    for (const l of arr) {
      const walkMin = egress.walkSec / 60;
      const total = l.cost + walkMin * weights.time + (egress.walkM / 100) * weights.walk;
      if (!best || total < best.total) {
        best = { total, label: l, egress, startClock };
      }
    }
  }
  if (!best) return null;

  const { legs, geom } = buildLegs(graph, best.label, best.egress);
  const sigma = Math.sqrt(best.label.sigma2 + ((best.egress?.walkSec || 0) / 60 * 0.18) ** 2);
  const departClock = startClock;
  const arriveClock = best.label.clock + (best.egress ? best.egress.walkSec / 60 : 0);

  return {
    legs, geom,
    departClock, arriveClock,
    rideM: best.label.rideM,
    walkM: best.label.walkM + (best.egress ? best.egress.walkM : 0),
    transfers: best.label.transfers,
    waitSec: best.label.waitSec,
    sigmaMin: sigma,
    accessWalkM: best.label.via?.[0]?.walkM ?? null,
  };
}

// ------------------------------------------------------------------ 对外主函数

/**
 * @param graph MetroGraph
 * @param req {
 *   from:{lon,lat,name}, to:{...}, via:[{lon,lat,name}],
 *   departMin, dow, weights, poisWeight?, maxCandidates?
 * }
 */
export function planRoutes(graph, req) {
  const dayType = dayTypeOf(req.dow ?? 1);
  const stops = [req.from, ...(req.via || []), req.to];
  const strategies = strategyWeights(req.weights);

  const built = [];
  for (const st of strategies) {
    let clock = req.departMin;
    const legs = [];
    const geom = [];
    if (req.from.lon != null) geom.push([req.from.lon, req.from.lat]);
    let ok = true;
    let total = 0;
    const agg = { walkM: 0, transfers: 0, waitSec: 0, rideM: 0, sigma2: 0, accessWalkM: null };
    for (let i = 0; i < stops.length - 1; i++) {
      const seg = solveLeg(graph, stops[i], stops[i + 1], st.w, clock, dayType);
      if (!seg) { ok = false; break; }
      legs.push(...seg.legs);
      for (const c of seg.geom) {
        const last = geom[geom.length - 1];
        if (!last || last[0] !== c[0] || last[1] !== c[1]) geom.push(c);
      }
      clock = seg.arriveClock;
      agg.walkM += seg.walkM; agg.transfers += seg.transfers;
      agg.waitSec += seg.waitSec; agg.rideM += seg.rideM;
      agg.sigma2 += seg.sigmaMin ** 2;
      if (agg.accessWalkM === null) agg.accessWalkM = seg.accessWalkM;
      total += seg.arriveClock - seg.departClock;
    }
    if (!ok || !legs.length) continue;
    if (req.to.lon != null) {
      const last = geom[geom.length - 1];
      if (!last || last[0] !== req.to.lon || last[1] !== req.to.lat) geom.push([req.to.lon, req.to.lat]);
    }
    built.push({
      strategy: st.id, strategyLabel: st.label, reason: st.reason,
      departClock: req.departMin, arriveClock: clock,
      totalMin: clock - req.departMin,
      legs, geom,
      walkM: agg.walkM, transfers: agg.transfers, waitSec: agg.waitSec,
      rideM: agg.rideM, sigmaMin: Math.sqrt(agg.sigma2),
      fare: fareOf(agg.rideM),
    });
  }

  // ---- 去重 + 按用户权重打分 ----
  const scored = [];
  const seenSig = new Set();
  for (const c of built) {
    const sig = c.legs.map((l) => (l.type === 'ride' ? 'R' + l.line + l.from + l.to : l.type + (l.station || '') + Math.round(l.m || 0))).join('#');
    if (seenSig.has(sig)) continue;
    seenSig.add(sig);
    c.userCost = userCost(c, req.weights);
    scored.push(c);
  }
  scored.sort((a, b) => a.userCost - b.userCost);
  scored.forEach((c, i) => { c.rank = i; });

  // ---- Pareto 前沿（时长 / 换乘 / 步行）----
  const dominates = (a, b) => a !== b
    && a.totalMin <= b.totalMin && a.transfers <= b.transfers && a.walkM <= b.walkM
    && (a.totalMin < b.totalMin || a.transfers < b.transfers || a.walkM < b.walkM);
  for (const c of scored) c.onPareto = !scored.some((o) => dominates(o, c));

  return { plans: scored.slice(0, req.maxCandidates || 5), all: scored };
}

export function userCost(plan, w) {
  const rideMin = (plan.totalMin * 60 - plan.waitSec - plan.walkM / WALK_SPEED) / 60;
  return (
    plan.totalMin * w.time
    + plan.transfers * w.transfer
    + (plan.walkM / 100) * w.walk
    + (plan.waitSec / 60) * w.wait
    + 1.28 * plan.sigmaMin * w.risk
  );
}
