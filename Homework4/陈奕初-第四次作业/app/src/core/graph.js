// 地铁网络图：索引、发车间隔、首末班、线路几何切片
import { haversine } from './geo.js';
import { dayType as dayTypeOf } from './time.js';

// 夜班车运营窗口（数据源首末班表未覆盖，按公开时刻近似）
export const NIGHT_WINDOWS = {
  '2-night': [[22 * 60 + 40, 25 * 60 + 30]],
  '10-night': [[22 * 60 + 20, 24 * 60 + 50]],
};

const DEFAULT_WINDOW = [5 * 60 + 30, 23 * 60 + 5];

export class MetroGraph {
  constructor(raw) {
    this.raw = raw;
    this.lines = raw.lines;
    this.stations = raw.stations;
    this.nodes = new Map();
    this.adj = new Map();
    this.stationNodes = new Map();   // station -> [{node, line, lon, lat}]
    this.stationList = Object.values(raw.stations);

    for (const n of raw.nodes) {
      this.nodes.set(n.id, n);
      if (!this.stationNodes.has(n.st)) this.stationNodes.set(n.st, []);
      this.stationNodes.get(n.st).push({ node: n.id, line: n.line, lon: n.lon, lat: n.lat });
    }

    for (const e of raw.edges) {
      if (!this.adj.has(e.f)) this.adj.set(e.f, []);
      this.adj.get(e.f).push(e);
    }

    this._trackCache = new Map();
    this._trackIdx = null;
    this._headwayCache = new Map();
  }

  /** 线路颜色 / 名称 */
  lineMeta(line) {
    return this.lines[line] || { name: line, color: '#888', base: line };
  }

  edgesFrom(nodeId) { return this.adj.get(nodeId) || []; }

  /** 站点周边的换乘站（按直线距离升序），返回该站所有线路的节点 */
  nearbyStations(lon, lat, radius = 4000, limit = 8) {
    const out = [];
    for (const [name, nodes] of this.stationNodes) {
      let best = null;
      for (const n of nodes) {
        const d = haversine(lon, lat, n.lon, n.lat);
        if (!best || d < best.d) best = { d, n };
      }
      if (best && best.d <= radius) {
        out.push({ station: name, d: best.d, lon: best.n.lon, lat: best.n.lat, nodes });
      }
    }
    out.sort((a, b) => a.d - b.d);
    return out.slice(0, limit);
  }

  /**
   * 某线路在指定时刻的发车间隔（秒）
   * dayType: 0 工作日 / 1 周末
   */
  headway(line, dayType, minuteOfDay) {
    const tbl = this.raw.headway[line];
    if (!tbl) return 300;
    const rows = tbl[dayType] || tbl[2] || tbl[0] || [];
    const m = ((Math.floor(minuteOfDay) % 1440) + 1440) % 1440;
    for (const [a, b, h] of rows) {
      if (m >= a && m < b) return h;
    }
    // 落在表外（深夜）时取该时段最近的一段
    let best = null;
    for (const [a, b, h] of rows) {
      const d = m < a ? a - m : m - b;
      if (!best || d < best.d) best = { d, h };
    }
    return best ? best.h : 300;
  }

  /** 首末班车服务窗口（分钟，可能跨越午夜） */
  serviceWindow(line, station) {
    if (NIGHT_WINDOWS[line]) return NIGHT_WINDOWS[line];
    const tbl = this.raw.firstlast[line] || {};
    const rows = tbl[station];
    if (!rows || !rows.length) {
      const any = Object.values(tbl)[0];
      if (!any || !any.length) return [DEFAULT_WINDOW];
      const f = Math.min(...any.map((r) => r.f));
      const l = Math.max(...any.map((r) => r.l));
      return [[f, l]];
    }
    const f = Math.min(...rows.map((r) => r.f));
    let l = Math.max(...rows.map((r) => r.l));
    if (l < f) l += 1440;
    return [[f, l]];
  }

  /**
   * 在 station 站等 line 的车，clock 时刻到达站台。
   * 返回 { wait, feasible, reason }
   */
  waitAt(line, station, clock, dayType = 0) {
    const wins = this.serviceWindow(line, station);
    const c = clock % 1440;
    let inWin = false;
    for (const [a, b] of wins) {
      const cc = c < a - 720 ? c + 1440 : c;
      if (cc >= a && cc <= b) { inWin = true; break; }
    }
    const [a0, b0] = wins[0];
    const cc = c < a0 - 720 ? c + 1440 : c;
    if (!inWin) {
      if (cc < a0) return { wait: (a0 - cc) * 60, feasible: false, reason: '未到首班车' };
      return { wait: 0, feasible: false, reason: '已过末班车' };
    }
    const h = this.headway(line, dayType, clock);
    return { wait: h / 2, feasible: true, reason: '', headway: h };
  }

  // ------------------------------------------------------------ 线路几何

  /** 每条线的轨迹部件（含支线），并建立站点->顶点索引 */
  _tracks() {
    if (this._trackCache.size) return this._trackCache;
    const geoms = this.raw.route_geom || {};
    for (const [line, parts] of Object.entries(geoms)) {
      const idx = parts.map(() => new Map());
      const nodes = this.stationNodes;
      for (const [station, list] of nodes) {
        for (const n of list) {
          if (n.line !== line) continue;
          parts.forEach((coords, pi) => {
            let best = { i: -1, d: Infinity };
            for (let i = 0; i < coords.length; i++) {
              const d = haversine(n.lon, n.lat, coords[i][0], coords[i][1]);
              if (d < best.d) best = { i, d };
            }
            if (best.d < 400) idx[pi].set(station, best);
          });
        }
      }
      this._trackCache.set(line, { parts, idx });
    }
    return this._trackCache;
  }

  /** 取线路上 a→b 两个站之间的实际轨道几何；失败则退化直线 */
  sliceTrack(line, aStation, bStation, aLon, aLat, bLon, bLat) {
    const t = this._tracks().get(line);
    let best;
    let score = Infinity;
    if (t) {
      for (let pi = 0; pi < t.parts.length; pi++) {
        const a = t.idx[pi].get(aStation);
        const b = t.idx[pi].get(bStation);
        if (!a || !b || a.i === b.i) continue;
        const coords = t.parts[pi];
        const path = a.i <= b.i ? coords.slice(a.i, b.i + 1) : coords.slice(b.i, a.i + 1).reverse();
        let length = a.d + b.d;
        for (let i = 1; i < path.length; i++) length += haversine(...path[i - 1], ...path[i]);
        if (length < score) {
          best = path;
          score = length;
        }
      }
    }
    const direct = haversine(aLon, aLat, bLon, bLat);
    return [[aLon, aLat], ...(best && score < direct * 5 + 500 ? best : []), [bLon, bLat]];
  }
}

export async function loadGraph(base = '../../data') {
  const [g, net, poi] = await Promise.all([
    fetch(`${base}/metro_graph.json`).then((r) => r.json()),
    fetch(`${base}/network.geojson`).then((r) => r.json()),
    fetch(`${base}/poi.json`).then((r) => r.json()),
  ]);
  return { graph: new MetroGraph(g), network: net, poi };
}
