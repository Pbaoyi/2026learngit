// 地理与格式化工具
export const EARTH_R = 6371000;
export const WALK_SPEED = 1.25;      // m/s 步行速度
export const WALK_DETOUR = 1.28;     // 直线距离 -> 实际步行距离 绕行系数

const rad = (d) => (d * Math.PI) / 180;

export function haversine(lon1, lat1, lon2, lat2) {
  const p1 = rad(lat1), p2 = rad(lat2);
  const dp = p2 - p1, dl = rad(lon2 - lon1);
  const a = Math.sin(dp / 2) ** 2 + Math.cos(p1) * Math.cos(p2) * Math.sin(dl / 2) ** 2;
  return 2 * EARTH_R * Math.asin(Math.sqrt(a));
}

/** 两点步行距离估计（米） */
export function walkDistance(lon1, lat1, lon2, lat2) {
  return haversine(lon1, lat1, lon2, lat2) * WALK_DETOUR;
}

export function walkingLimits(text = '') {
  const limit = /(换乘\s*(?:步行|走路|走行)?|(?:全程|总)?(?:步行|走路))\s*(?:距离)?(?:总共)?\s*(?:最多|不超过|至多|上限(?:是|为)?|控制在)\s*(\d+(?:\.\d+)?)\s*(公里|千米|km\b|米|m\b)/gi;
  const caps = {};
  for (const [, scope, value, unit] of text.normalize('NFKC').matchAll(limit)) {
    const key = scope.startsWith('换乘') ? 'maxTransferM' : 'maxWalkM';
    const meters = Math.round(Number(value) * (/公里|千米|km/i.test(unit) ? 1000 : 1));
    caps[key] = Math.min(caps[key] ?? Infinity, meters);
  }
  return caps;
}

/** 秒 -> "4分30秒" / "1小时6分" */
export function fmtDur(sec) {
  const m = Math.round(sec / 60);
  if (m < 60) return m + '分';
  const h = Math.floor(m / 60), r = m % 60;
  return r ? `${h}小时${r}分` : `${h}小时`;
}

/** 分钟 -> "8分" */
export function fmtMin(m) {
  const v = Math.round(m);
  if (v < 1) return '<1分';
  if (v < 60) return v + '分';
  const h = Math.floor(v / 60), r = v % 60;
  return r ? `${h}小时${r}分` : `${h}小时`;
}

/** 分钟 -> "480m" / "1.2km" */
export function fmtDist(m) {
  if (m < 1000) return Math.round(m) + 'm';
  return (m / 1000).toFixed(1) + 'km';
}

export function clamp(v, a, b) { return Math.max(a, Math.min(b, v)); }

/** 点到线段距离（米，近似平面），用于判断 POI 是否贴着路线 */
export function pointSegDistDeg(px, py, ax, ay, bx, by) {
  const dx = bx - ax, dy = by - ay;
  const L2 = dx * dx + dy * dy;
  let t = L2 === 0 ? 0 : ((px - ax) * dx + (py - ay) * dy) / L2;
  t = clamp(t, 0, 1);
  const cx = ax + t * dx, cy = ay + t * dy;
  return haversine(px, py, cx, cy);
}
