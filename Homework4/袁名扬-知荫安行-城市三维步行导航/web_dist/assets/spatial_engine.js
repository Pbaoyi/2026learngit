/* -*- coding: utf-8 -*-
 * Pure-Frontend Autonomous Spatial Analysis Engine for 《知荫·安行》
 * =================================================================
 * Ports 100% of the Python spatial analysis stack (core/*.py) to Vanilla Browser JS:
 *   1. WGS-84 <-> GCJ-02 <-> UTM Zone 51N (EPSG:32651) metric projections
 *   2. Spencer/NOAA Solar Position & 2.5D Building Shadow Projection + 1D Exact Interval Overlay
 *   3. 9-Class Seasonal Nighttime Building Light Spill + Quartic KDE + Guardian Proximity Engine
 *   4. Binary-Heap A* Multi-Criteria Pareto 3-Route Solver + 1.18x Corridor Diversity Probe
 *   5. 60m Route-Corridor 3D Slicing + Marching-Squares Positive-Margin Cutout & 0.0m² Disjoint Exterior Masks
 *   6. ESDA Global Moran's I, Ord & Getis (1995) Gi*, Anselin LISA & 42m Micro-Renewal Governance Sandbox
 *
 * Security: Zero API keys or secrets are stored or referenced in this engine.
 */
(function (global) {
  'use strict';

  const SHANGHAI_LAT = 31.2220;
  const SHANGHAI_LON = 121.4530;
  const UTC_OFFSET_HOURS = 8.0;
  const WALK_SPEED_M_PER_MIN = 75.0;

  // =========================================================================
  // 1. Coordinate Projections: WGS-84 <-> GCJ-02 <-> UTM Zone 51N (EPSG:32651)
  // =========================================================================
  const GCJ_A = 6378245.0;
  const GCJ_EE = 0.00669342162296594323;

  function outOfChina(lon, lat) {
    return !(lon >= 72.004 && lon <= 137.8347 && lat >= 0.8293 && lat <= 55.8271);
  }

  function transformLat(x, y) {
    let ret = -100.0 + 2.0 * x + 3.0 * y + 0.2 * y * y + 0.1 * x * y + 0.2 * Math.sqrt(Math.abs(x));
    ret += (20.0 * Math.sin(6.0 * x * Math.PI) + 20.0 * Math.sin(2.0 * x * Math.PI)) * (2.0 / 3.0);
    ret += (20.0 * Math.sin(y * Math.PI) + 40.0 * Math.sin((y / 3.0) * Math.PI)) * (2.0 / 3.0);
    ret += (160.0 * Math.sin((y / 12.0) * Math.PI) + 320.0 * Math.sin((y * Math.PI) / 30.0)) * (2.0 / 3.0);
    return ret;
  }

  function transformLon(x, y) {
    let ret = 300.0 + x + 2.0 * y + 0.1 * x * x + 0.1 * x * y + 0.1 * Math.sqrt(Math.abs(x));
    ret += (20.0 * Math.sin(6.0 * x * Math.PI) + 20.0 * Math.sin(2.0 * x * Math.PI)) * (2.0 / 3.0);
    ret += (20.0 * Math.sin(x * Math.PI) + 40.0 * Math.sin((x / 3.0) * Math.PI)) * (2.0 / 3.0);
    ret += (150.0 * Math.sin((x / 12.0) * Math.PI) + 300.0 * Math.sin((x / 30.0) * Math.PI)) * (2.0 / 3.0);
    return ret;
  }

  function wgs84ToGcj02(lon, lat) {
    if (outOfChina(lon, lat)) return [lon, lat];
    let dLat = transformLat(lon - 105.0, lat - 35.0);
    let dLon = transformLon(lon - 105.0, lat - 35.0);
    const radLat = (lat / 180.0) * Math.PI;
    let magic = Math.sin(radLat);
    magic = 1.0 - GCJ_EE * magic * magic;
    const sqrtMagic = Math.sqrt(magic);
    dLat = (dLat * 180.0) / (((GCJ_A * (1.0 - GCJ_EE)) / (magic * sqrtMagic)) * Math.PI);
    dLon = (dLon * 180.0) / ((GCJ_A / sqrtMagic) * Math.cos(radLat) * Math.PI);
    return [lon + dLon, lat + dLat];
  }

  function gcj02ToWgs84(gcjLon, gcjLat) {
    if (outOfChina(gcjLon, gcjLat)) return [gcjLon, gcjLat];
    let wLon = gcjLon;
    let wLat = gcjLat;
    for (let i = 0; i < 4; i++) {
      const est = wgs84ToGcj02(wLon, wLat);
      wLon += gcjLon - est[0];
      wLat += gcjLat - est[1];
    }
    return [wLon, wLat];
  }

  // Exact Transverse Mercator WGS-84 <-> UTM Zone 51N (EPSG:32651, central meridian 123°E)
  const WGS_A = 6378137.0;
  const WGS_F = 1.0 / 298.257223563;
  const WGS_E2 = 2 * WGS_F - WGS_F * WGS_F;
  const WGS_EP2 = WGS_E2 / (1.0 - WGS_E2);
  const UTM_K0 = 0.9996;
  const UTM_LON0 = (123.0 * Math.PI) / 180.0;
  const UTM_E0 = 500000.0;

  function wgs84ToUtm51N(lonDeg, latDeg) {
    const lat = (latDeg * Math.PI) / 180.0;
    const lon = (lonDeg * Math.PI) / 180.0;
    const sinLat = Math.sin(lat);
    const cosLat = Math.cos(lat);
    const tanLat = Math.tan(lat);
    const N = WGS_A / Math.sqrt(1.0 - WGS_E2 * sinLat * sinLat);
    const T = tanLat * tanLat;
    const C = WGS_EP2 * cosLat * cosLat;
    const A = cosLat * (lon - UTM_LON0);
    const e4 = WGS_E2 * WGS_E2;
    const e6 = e4 * WGS_E2;
    const M = WGS_A * (
      (1.0 - WGS_E2 / 4.0 - (3.0 * e4) / 64.0 - (5.0 * e6) / 256.0) * lat
      - ((3.0 * WGS_E2) / 8.0 + (3.0 * e4) / 32.0 + (45.0 * e6) / 1024.0) * Math.sin(2.0 * lat)
      + ((15.0 * e4) / 256.0 + (45.0 * e6) / 1024.0) * Math.sin(4.0 * lat)
      - ((35.0 * e6) / 3072.0) * Math.sin(6.0 * lat)
    );
    const A2 = A * A;
    const A3 = A2 * A;
    const A4 = A2 * A2;
    const A5 = A4 * A;
    const A6 = A3 * A3;
    const x = UTM_E0 + UTM_K0 * N * (
      A + ((1.0 - T + C) * A3) / 6.0
      + ((5.0 - 18.0 * T + T * T + 72.0 * C - 58.0 * WGS_EP2) * A5) / 120.0
    );
    const y = UTM_K0 * (
      M + N * tanLat * (
        A2 / 2.0 + ((5.0 - T + 9.0 * C + 4.0 * C * C) * A4) / 24.0
        + ((61.0 - 58.0 * T + T * T + 600.0 * C - 330.0 * WGS_EP2) * A6) / 720.0
      )
    );
    return [x, y];
  }

  function utm51NToWgs84(x, y) {
    const e1 = (1.0 - Math.sqrt(1.0 - WGS_E2)) / (1.0 + Math.sqrt(1.0 - WGS_E2));
    const e1_2 = e1 * e1;
    const e1_3 = e1_2 * e1;
    const e1_4 = e1_2 * e1_2;
    const e4 = WGS_E2 * WGS_E2;
    const e6 = e4 * WGS_E2;
    const M = y / UTM_K0;
    const mu = M / (WGS_A * (1.0 - WGS_E2 / 4.0 - (3.0 * e4) / 64.0 - (5.0 * e6) / 256.0));
    const phi1 = mu
      + ((3.0 * e1) / 2.0 - (27.0 * e1_3) / 32.0) * Math.sin(2.0 * mu)
      + ((21.0 * e1_2) / 16.0 - (55.0 * e1_4) / 32.0) * Math.sin(4.0 * mu)
      + ((151.0 * e1_3) / 96.0) * Math.sin(6.0 * mu)
      + ((1097.0 * e1_4) / 512.0) * Math.sin(8.0 * mu);
    const sin1 = Math.sin(phi1);
    const cos1 = Math.cos(phi1);
    const tan1 = Math.tan(phi1);
    const N1 = WGS_A / Math.sqrt(1.0 - WGS_E2 * sin1 * sin1);
    const T1 = tan1 * tan1;
    const C1 = WGS_EP2 * cos1 * cos1;
    const R1 = (WGS_A * (1.0 - WGS_E2)) / Math.pow(1.0 - WGS_E2 * sin1 * sin1, 1.5);
    const D = (x - UTM_E0) / (N1 * UTM_K0);
    const D2 = D * D;
    const D3 = D2 * D;
    const D4 = D2 * D2;
    const D5 = D4 * D;
    const D6 = D3 * D3;
    const lat = phi1 - ((N1 * tan1) / R1) * (
      D2 / 2.0
      - ((5.0 + 3.0 * T1 + 10.0 * C1 - 4.0 * C1 * C1 - 9.0 * WGS_EP2) * D4) / 24.0
      + ((61.0 + 90.0 * T1 + 298.0 * C1 + 45.0 * T1 * T1 - 252.0 * WGS_EP2 - 3.0 * C1 * C1) * D6) / 720.0
    );
    const lon = UTM_LON0 + (
      D
      - ((1.0 + 2.0 * T1 + C1) * D3) / 6.0
      + ((5.0 - 2.0 * C1 + 28.0 * T1 - 3.0 * C1 * C1 + 8.0 * WGS_EP2 + 24.0 * T1 * T1) * D5) / 120.0
    ) / cos1;
    return [(lon * 180.0) / Math.PI, (lat * 180.0) / Math.PI];
  }

  function utm51NToGcj02(x, y) {
    const w = utm51NToWgs84(x, y);
    const g = wgs84ToGcj02(w[0], w[1]);
    return [Math.round(g[0] * 1e6) / 1e6, Math.round(g[1] * 1e6) / 1e6];
  }

  function gcj02ToUtm51N(gLon, gLat) {
    const w = gcj02ToWgs84(gLon, gLat);
    return wgs84ToUtm51N(w[0], w[1]);
  }

  // =========================================================================
  // 2. Base64 TypedArray Decoder (Works in both Browser and Node.js)
  // =========================================================================
  function decodeBase64Bytes(b64) {
    if (typeof Buffer !== 'undefined' && typeof window === 'undefined') {
      const buf = Buffer.from(b64, 'base64');
      return new Uint8Array(buf.buffer, buf.byteOffset, buf.byteLength);
    }
    const bin = atob(b64);
    const len = bin.length;
    const bytes = new Uint8Array(len);
    for (let i = 0; i < len; i++) bytes[i] = bin.charCodeAt(i);
    return bytes;
  }

  function decodeTyped(b64, Ctor) {
    const u8 = decodeBase64Bytes(b64);
    const aligned = u8.byteOffset % Ctor.BYTES_PER_ELEMENT === 0
      ? u8.buffer.slice(u8.byteOffset, u8.byteOffset + u8.byteLength)
      : new Uint8Array(u8).buffer;
    return new Ctor(aligned);
  }

  // =========================================================================
  // 3. Astronomical Solar Position & 2D Geometry Utilities
  // =========================================================================
  function parseDayOfYear(dateStr) {
    const parts = (dateStr || '2026-07-15').split('-').map(Number);
    const yr = parts[0] || 2026;
    const mo = (parts[1] || 7) - 1;
    const dy = parts[2] || 15;
    const dt = new Date(Date.UTC(yr, mo, dy));
    const start = new Date(Date.UTC(yr, 0, 0));
    return {
      dateStr: `${yr}-${String(mo + 1).padStart(2, '0')}-${String(dy).padStart(2, '0')}`,
      month: mo + 1,
      doy: Math.floor((dt - start) / 86400000)
    };
  }

  function computeSolarPosition(hourLocal, dateStr) {
    const dInfo = parseDayOfYear(dateStr);
    const gamma = ((2.0 * Math.PI) / 365.0) * (dInfo.doy - 1 + (hourLocal - 12.0) / 24.0);
    const eqtime = 229.18 * (
      0.000075
      + 0.001868 * Math.cos(gamma)
      - 0.032077 * Math.sin(gamma)
      - 0.014615 * Math.cos(2 * gamma)
      - 0.040849 * Math.sin(2 * gamma)
    );
    const decl = 0.006918
      - 0.399912 * Math.cos(gamma)
      + 0.070257 * Math.sin(gamma)
      - 0.006758 * Math.cos(2 * gamma)
      + 0.000907 * Math.sin(2 * gamma)
      - 0.002697 * Math.cos(3 * gamma)
      + 0.001480 * Math.sin(3 * gamma);

    const timeOffset = eqtime + 4.0 * SHANGHAI_LON - 60.0 * UTC_OFFSET_HOURS;
    const tst = hourLocal * 60.0 + timeOffset;
    const ha = (((tst / 4.0) - 180.0) * Math.PI) / 180.0;
    const lat = (SHANGHAI_LAT * Math.PI) / 180.0;

    let sinAlt = Math.sin(lat) * Math.sin(decl) + Math.cos(lat) * Math.cos(decl) * Math.cos(ha);
    sinAlt = Math.max(-1.0, Math.min(1.0, sinAlt));
    const altDeg = (Math.asin(sinAlt) * 180.0) / Math.PI;

    let azRad = Math.atan2(
      -Math.sin(ha) * Math.cos(decl),
      Math.cos(lat) * Math.sin(decl) - Math.sin(lat) * Math.cos(decl) * Math.cos(ha)
    ) % (2.0 * Math.PI);
    if (azRad < 0) azRad += 2.0 * Math.PI;
    const azDeg = (azRad * 180.0) / Math.PI;

    const isDaylight = altDeg > 2.0;
    if (!isDaylight) {
      return {
        date_str: dInfo.dateStr,
        hour_local: hourLocal,
        altitude_deg: Math.round(altDeg * 100) / 100,
        azimuth_deg: Math.round(azDeg * 100) / 100,
        is_daylight: false,
        shadow_length_factor: 0.0,
        dx_per_meter: 0.0,
        dy_per_meter: 0.0
      };
    }

    const effAltRad = (Math.max(altDeg, 7.5) * Math.PI) / 180.0;
    const factor = Math.min(1.0 / Math.tan(effAltRad), 8.0);
    return {
      date_str: dInfo.dateStr,
      hour_local: hourLocal,
      altitude_deg: Math.round(altDeg * 100) / 100,
      azimuth_deg: Math.round(azDeg * 100) / 100,
      is_daylight: true,
      shadow_length_factor: Math.round(factor * 1000) / 1000,
      dx_per_meter: -factor * Math.sin(azRad),
      dy_per_meter: -factor * Math.cos(azRad)
    };
  }

  // Monotone chain 2D CCW convex hull of flat [x0, y0, x1, y1, ...]
  function convexHullFlat(pts, count) {
    const idxs = new Array(count);
    for (let i = 0; i < count; i++) idxs[i] = i;
    idxs.sort((a, b) => {
      const d = pts[2 * a] - pts[2 * b];
      return d !== 0 ? d : pts[2 * a + 1] - pts[2 * b + 1];
    });

    const lower = [];
    for (let i = 0; i < count; i++) {
      const id = idxs[i];
      const px = pts[2 * id], py = pts[2 * id + 1];
      while (lower.length >= 2) {
        const i1 = lower[lower.length - 2], i2 = lower[lower.length - 1];
        const cross = (pts[2 * i2] - pts[2 * i1]) * (py - pts[2 * i1 + 1])
                    - (pts[2 * i2 + 1] - pts[2 * i1 + 1]) * (px - pts[2 * i1]);
        if (cross <= 1e-6) lower.pop();
        else break;
      }
      lower.push(id);
    }

    const upper = [];
    for (let i = count - 1; i >= 0; i--) {
      const id = idxs[i];
      const px = pts[2 * id], py = pts[2 * id + 1];
      while (upper.length >= 2) {
        const i1 = upper[upper.length - 2], i2 = upper[upper.length - 1];
        const cross = (pts[2 * i2] - pts[2 * i1]) * (py - pts[2 * i1 + 1])
                    - (pts[2 * i2 + 1] - pts[2 * i1 + 1]) * (px - pts[2 * i1]);
        if (cross <= 1e-6) upper.pop();
        else break;
      }
      upper.push(id);
    }

    lower.pop();
    upper.pop();
    const hullIds = lower.concat(upper);
    const out = new Float64Array(hullIds.length * 2);
    for (let i = 0; i < hullIds.length; i++) {
      const id = hullIds[i];
      out[2 * i] = pts[2 * id];
      out[2 * i + 1] = pts[2 * id + 1];
    }
    return out;
  }

  function pointInRingFlat(px, py, ring, nVerts) {
    let inside = false;
    for (let i = 0, j = nVerts - 1; i < nVerts; j = i++) {
      const xi = ring[2 * i], yi = ring[2 * i + 1];
      const xj = ring[2 * j], yj = ring[2 * j + 1];
      if (((yi > py) !== (yj > py)) && (px < ((xj - xi) * (py - yi)) / (yj - yi) + xi)) {
        inside = !inside;
      }
    }
    return inside;
  }

  // Exact 1D interval clipper of segment P(ax,ay)->Q(bx,by) against arbitrary polygon ring
  function clipSegmentAgainstRing(ax, ay, bx, by, ring, nVerts, intervals) {
    if (nVerts < 3) return;
    const ux = bx - ax, uy = by - ay;
    const cuts = [0.0, 1.0];
    for (let i = 0, j = nVerts - 1; i < nVerts; j = i++) {
      const x1 = ring[2 * j], y1 = ring[2 * j + 1];
      const x2 = ring[2 * i], y2 = ring[2 * i + 1];
      const ex = x2 - x1, ey = y2 - y1;
      const denom = ux * ey - uy * ex;
      if (Math.abs(denom) > 1e-9) {
        const dx = x1 - ax, dy = y1 - ay;
        const t = (dx * ey - dy * ex) / denom;
        if (t > 1e-5 && t < 1.0 - 1e-5) {
          const s = (dx * uy - dy * ux) / denom;
          if (s >= -1e-6 && s <= 1.0 + 1e-6) {
            cuts.push(t);
          }
        }
      }
    }
    if (cuts.length > 2) cuts.sort((a, b) => a - b);
    for (let k = 0; k < cuts.length - 1; k++) {
      const t0 = cuts[k], t1 = cuts[k + 1];
      if (t1 - t0 <= 1e-4) continue;
      const tm = 0.5 * (t0 + t1);
      if (pointInRingFlat(ax + tm * ux, ay + tm * uy, ring, nVerts)) {
        intervals.push(t0, t1);
      }
    }
  }

  // Fast Cyrus-Beck clipper for CCW convex hull ring
  function clipSegmentConvexCCW(ax, ay, bx, by, hull, nVerts, intervals) {
    let tE = 0.0, tL = 1.0;
    const dx = bx - ax, dy = by - ay;
    for (let i = 0; i < nVerts; i++) {
      const j = (i + 1) % nVerts;
      const x1 = hull[2 * i], y1 = hull[2 * i + 1];
      const ex = hull[2 * j] - x1, ey = hull[2 * j + 1] - y1;
      // Outward normal for CCW edge (ex, ey) is (ey, -ex)
      const nx = ey, ny = -ex;
      const num = nx * (ax - x1) + ny * (ay - y1);
      const den = -nx * dx - ny * dy;
      if (Math.abs(den) < 1e-11) {
        if (num > 1e-7) return;
      } else {
        const t = num / den;
        if (den > 0) {
          if (t > tE) tE = t;
        } else {
          if (t < tL) tL = t;
        }
        if (tE > tL) return;
      }
    }
    if (tL - tE > 1e-4) {
      intervals.push(tE, tL);
    }
  }

  function sumMergedIntervals(intervals) {
    const m = intervals.length >> 1;
    if (m === 0) return 0.0;
    if (m === 1) return Math.min(1.0, Math.max(0.0, intervals[1] - intervals[0]));
    const pairs = new Array(m);
    for (let i = 0; i < m; i++) pairs[i] = [intervals[2 * i], intervals[2 * i + 1]];
    pairs.sort((a, b) => a[0] - b[0]);
    let total = 0.0;
    let curS = pairs[0][0], curE = pairs[0][1];
    for (let i = 1; i < m; i++) {
      if (pairs[i][0] <= curE + 1e-5) {
        if (pairs[i][1] > curE) curE = pairs[i][1];
      } else {
        total += curE - curS;
        curS = pairs[i][0];
        curE = pairs[i][1];
      }
    }
    total += curE - curS;
    return Math.min(1.0, Math.max(0.0, total));
  }

  // Ramer-Douglas-Peucker simplification for open/closed 2D ring [[x,y], ...]
  function simplifyRDP(pts, eps) {
    if (pts.length <= 3) return pts;
    const eps2 = eps * eps;
    const keep = new Uint8Array(pts.length);
    keep[0] = 1;
    keep[pts.length - 1] = 1;
    const stack = [[0, pts.length - 1]];
    while (stack.length > 0) {
      const [s, e] = stack.pop();
      if (e - s <= 1) continue;
      const ax = pts[s][0], ay = pts[s][1];
      const bx = pts[e][0], by = pts[e][1];
      const vx = bx - ax, vy = by - ay;
      const len2 = vx * vx + vy * vy;
      let maxD2 = -1, maxIdx = -1;
      for (let i = s + 1; i < e; i++) {
        const px = pts[i][0] - ax, py = pts[i][1] - ay;
        let d2;
        if (len2 < 1e-9) {
          d2 = px * px + py * py;
        } else {
          const t = Math.max(0, Math.min(1, (px * vx + py * vy) / len2));
          const dx = px - t * vx, dy = py - t * vy;
          d2 = dx * dx + dy * dy;
        }
        if (d2 > maxD2) {
          maxD2 = d2;
          maxIdx = i;
        }
      }
      if (maxD2 > eps2 && maxIdx !== -1) {
        keep[maxIdx] = 1;
        stack.push([s, maxIdx], [maxIdx, e]);
      }
    }
    const out = [];
    for (let i = 0; i < pts.length; i++) {
      if (keep[i]) out.push(pts[i]);
    }
    return out;
  }

  function simplifyClosedLoop(loopPts, eps) {
    if (loopPts.length <= 4) return loopPts;
    const n = loopPts.length;
    let iMin = 0, iMax = 0;
    for (let i = 1; i < n; i++) {
      if (loopPts[i][1] < loopPts[iMin][1]) iMin = i;
      if (loopPts[i][1] > loopPts[iMax][1]) iMax = i;
    }
    if (iMin === iMax) iMax = (iMin + (n >> 1)) % n;
    const chain1 = [];
    for (let i = iMin; ; i = (i + 1) % n) {
      chain1.push(loopPts[i]);
      if (i === iMax) break;
    }
    const chain2 = [];
    for (let i = iMax; ; i = (i + 1) % n) {
      chain2.push(loopPts[i]);
      if (i === iMin) break;
    }
    const s1 = simplifyRDP(chain1, eps);
    const s2 = simplifyRDP(chain2, eps);
    return s1.slice(0, -1).concat(s2.slice(0, -1));
  }

  // Point-to-segment squared distance
  function ptSegDist2(px, py, ax, ay, bx, by) {
    const vx = bx - ax, vy = by - ay;
    const l2 = vx * vx + vy * vy;
    if (l2 < 1e-9) {
      const dx = px - ax, dy = py - ay;
      return dx * dx + dy * dy;
    }
    let t = ((px - ax) * vx + (py - ay) * vy) / l2;
    if (t < 0) t = 0;
    else if (t > 1) t = 1;
    const dx = px - (ax + t * vx), dy = py - (ay + t * vy);
    return dx * dx + dy * dy;
  }

  // Standard normal complementary CDF for Global Moran's I p-value
  function normalTwoTailedP(zAbs) {
    const t = 1.0 / (1.0 + 0.2316419 * zAbs);
    const d = 0.3989422804014327 * Math.exp(-0.5 * zAbs * zAbs);
    const prob = d * t * (0.319381530 + t * (-0.356563782 + t * (1.781477937 + t * (-1.821255978 + t * 1.330274429))));
    return Math.min(1.0, Math.max(0.0, 2.0 * prob));
  }

  // =========================================================================
  // 4. Nighttime 9-Class Building & POI Activity Functions (Exact Parity)
  // =========================================================================
  function poiActivityFactor(openH, closeH, is24h, hour) {
    if (is24h) return 1.0;
    const h = ((hour % 24.0) + 24.0) % 24.0;
    const ramp = 0.35;
    if (openH < closeH) {
      if (h < openH || h >= closeH) return 0.0;
      if (closeH - h < ramp) return Math.max(0.15, (closeH - h) / ramp);
      return 1.0;
    } else {
      const inSpan = h >= openH || h < closeH;
      if (!inSpan) return 0.0;
      const dist = h < closeH ? closeH - h : 24.0 - h + closeH;
      if (dist < ramp) return Math.max(0.15, dist / ramp);
      return 1.0;
    }
  }

  function isOpenUntil(closeHourExt, h24) {
    if (closeHourExt >= 24.0 && closeHourExt <= 24.01) {
      return h24 >= 17.5 && h24 <= 23.99;
    }
    if (closeHourExt > 24.0) {
      const hExt = h24 < 6.0 ? h24 + 24.0 : h24;
      return hExt >= 17.5 && hExt < closeHourExt;
    }
    return h24 >= 17.5 && h24 < closeHourExt;
  }

  function buildingClassLuminance(clsId, closeHour, hour, isSummer, ntlRad) {
    const h = ((hour % 24.0) + 24.0) % 24.0;
    const onHr = isSummer ? 18.25 : 17.5;
    const muniOff = isSummer ? 23.0 : 22.0;
    if (h >= 6.0 && h < onHr) return 0.0;
    const ntlMod = 0.86 + 0.28 * Math.max(0.0, Math.min(1.0, ntlRad));
    let base = 0.03, cap = 0.96;

    // 0:shopping_mall, 1:historic_commercial, 2:office_tower, 3:hotel,
    // 4:university_campus, 5:k12_school, 6:cultural_venue, 7:medical_guardian, 8:residential_lane
    switch (clsId) {
      case 7: // medical_guardian
        base = (h >= onHr && h < 23.0) ? 0.84 : 0.68;
        cap = 0.96;
        break;
      case 3: // hotel
        base = (h >= onHr && h < 23.5) ? 0.86 : 0.58;
        cap = 0.96;
        break;
      case 0: { // shopping_mall
        const effClose = closeHour >= 21.5 ? Math.max(closeHour, muniOff) : closeHour;
        if (Math.abs(closeHour - 24.0) < 0.01) {
          base = (h >= onHr && h < muniOff) ? 0.90 : 0.52;
        } else if (isOpenUntil(closeHour, h)) {
          base = 0.92;
        } else if (h >= onHr && h < effClose) {
          base = 0.68;
        } else if (isOpenUntil(effClose + 0.5, h)) {
          base = 0.42;
        } else {
          base = 0.22;
        }
        cap = 0.96;
        break;
      }
      case 1: // historic_commercial
        base = isOpenUntil(closeHour, h) ? 0.78 : 0.14;
        cap = 0.94;
        break;
      case 2: // office_tower
        if (h >= onHr && h < 21.5) base = 0.80;
        else if (h >= 21.5 && h < muniOff) base = 0.54;
        else if (h >= muniOff && h < 23.5) base = 0.34;
        else base = 0.22;
        cap = 0.94;
        break;
      case 4: // university_campus
        if (h >= onHr && h < 22.25) base = 0.66;
        else if (h >= 22.25 && h < 23.5) base = 0.44;
        else base = 0.24;
        cap = 0.90;
        break;
      case 5: // k12_school
        base = (h >= onHr && h < 20.5) ? 0.46 : 0.12;
        cap = 0.85;
        break;
      case 6: // cultural_venue
        if (closeHour > 20.5) {
          const effEnd = Math.max(closeHour, muniOff);
          if (h >= onHr && h < closeHour) base = 0.76;
          else if (h >= closeHour && h < effEnd) base = 0.48;
          else base = 0.16;
        } else {
          base = (h >= onHr && h < 19.75) ? 0.42 : 0.12;
        }
        cap = 0.90;
        break;
      default: // residential_lane
        if (h >= onHr && h < 22.25) base = 0.20;
        else if (h >= 22.25 && h < 23.5) base = 0.10;
        else base = 0.03;
        cap = 0.45;
        break;
    }
    return Math.min(cap, Math.max(0.0, base * ntlMod));
  }

  // =========================================================================
  // 5. Binary Min-Heap for Ultra-Fast A* Graph Routing (< 1.5 ms per path)
  // =========================================================================
  class MinHeap {
    constructor(capacity) {
      this.nodes = new Int32Array(capacity);
      this.keys = new Float64Array(capacity);
      this.size = 0;
    }
    clear() {
      this.size = 0;
    }
    push(node, key) {
      let i = this.size++;
      this.nodes[i] = node;
      this.keys[i] = key;
      while (i > 0) {
        const p = (i - 1) >> 1;
        if (this.keys[p] <= key) break;
        this.nodes[i] = this.nodes[p];
        this.keys[i] = this.keys[p];
        i = p;
      }
      this.nodes[i] = node;
      this.keys[i] = key;
    }
    pop() {
      const topNode = this.nodes[0];
      const n = --this.size;
      if (n > 0) {
        const lastN = this.nodes[n];
        const lastK = this.keys[n];
        let i = 0;
        const half = n >> 1;
        while (i < half) {
          let c = (i << 1) + 1;
          const r = c + 1;
          if (r < n && this.keys[r] < this.keys[c]) c = r;
          if (lastK <= this.keys[c]) break;
          this.nodes[i] = this.nodes[c];
          this.keys[i] = this.keys[c];
          i = c;
        }
        this.nodes[i] = lastN;
        this.keys[i] = lastK;
      }
      return topNode;
    }
  }

  // =========================================================================
  // 6. Main ShanghaiSpatialEngine Class
  // =========================================================================
  class ShanghaiSpatialEngine {
    constructor(bundle) {
      if (!bundle || !bundle.buffers) {
        throw new Error('缺少空间静态数据包 window.__SH_WALK_STATIC_DATA__');
      }
      this.meta = bundle.meta;
      this.summary = bundle.summary;
      this.landmarks = bundle.landmarks;
      this.experimentMetrics = bundle.experiment_metrics;
      this.cleanLabels = bundle.clean_labels;
      this.tables = bundle.tables;

      const B = bundle.buffers;
      const M = this.meta;
      this.nNodes = M.n_nodes;
      this.nEdges = M.n_edges;
      this.nBldgs = M.n_bldgs;
      this.nPois = M.n_pois;

      // Decode Nodes
      const nGcjE6 = decodeTyped(B.node_gcj_e6, Int32Array);
      const nUtmDm = decodeTyped(B.node_utm_dm, Int32Array);
      this.nodeLon = new Float64Array(this.nNodes);
      this.nodeLat = new Float64Array(this.nNodes);
      this.nodeX = new Float64Array(this.nNodes);
      this.nodeY = new Float64Array(this.nNodes);
      for (let i = 0; i < this.nNodes; i++) {
        this.nodeLon[i] = M.lon_ref + nGcjE6[2 * i] * 1e-6;
        this.nodeLat[i] = M.lat_ref + nGcjE6[2 * i + 1] * 1e-6;
        this.nodeX[i] = M.utm_x0 + nUtmDm[2 * i] * 0.1;
        this.nodeY[i] = M.utm_y0 + nUtmDm[2 * i + 1] * 0.1;
      }

      // Decode Edges
      this.edgeUV = decodeTyped(B.edge_uv, Uint16Array);
      const eLenDm = decodeTyped(B.edge_len_dm, Uint16Array);
      const eCanU8 = decodeTyped(B.edge_canopy_u8, Uint8Array);
      const eMunU8 = decodeTyped(B.edge_muni_u8, Uint8Array);
      const eEncU8 = decodeTyped(B.edge_enc_u8, Uint8Array);
      this.edgeFlags = decodeTyped(B.edge_flags_u8, Uint8Array);
      this.edgeHwId = decodeTyped(B.edge_hw_id, Uint8Array);
      this.edgeStreetId = decodeTyped(B.edge_street_id, Uint16Array);

      this.edgeLen = new Float64Array(this.nEdges);
      this.edgeCanopy = new Float64Array(this.nEdges);
      this.edgeMuniLux = new Float64Array(this.nEdges);
      this.edgeEnclosure = new Float64Array(this.nEdges);
      this.edgeMidX = new Float64Array(this.nEdges);
      this.edgeMidY = new Float64Array(this.nEdges);

      for (let e = 0; e < this.nEdges; e++) {
        const u = this.edgeUV[2 * e], v = this.edgeUV[2 * e + 1];
        this.edgeLen[e] = eLenDm[e] * 0.1;
        this.edgeCanopy[e] = Math.min(0.92, eCanU8[e] / 250.0);
        this.edgeMuniLux[e] = eMunU8[e] / 250.0;
        this.edgeEnclosure[e] = eEncU8[e] / 250.0;
        this.edgeMidX[e] = 0.5 * (this.nodeX[u] + this.nodeX[v]);
        this.edgeMidY[e] = 0.5 * (this.nodeY[u] + this.nodeY[v]);
      }

      // Edge-Building 30m spill CSR
      this.ebOffsets = decodeTyped(B.eb_offsets, Uint32Array);
      this.ebIds = decodeTyped(B.eb_ids, Uint16Array);
      this.ebAttU8 = decodeTyped(B.eb_att, Uint8Array);

      // Build CSR Adjacency Graph for A*
      const deg = new Int32Array(this.nNodes);
      for (let e = 0; e < this.nEdges; e++) {
        deg[this.edgeUV[2 * e]]++;
        deg[this.edgeUV[2 * e + 1]]++;
      }
      this.adjOffsets = new Int32Array(this.nNodes + 1);
      for (let i = 0; i < this.nNodes; i++) this.adjOffsets[i + 1] = this.adjOffsets[i] + deg[i];
      this.adjNbr = new Int32Array(this.nEdges * 2);
      this.adjEid = new Int32Array(this.nEdges * 2);
      const curAdj = new Int32Array(this.adjOffsets);
      for (let e = 0; e < this.nEdges; e++) {
        const u = this.edgeUV[2 * e], v = this.edgeUV[2 * e + 1];
        let p1 = curAdj[u]++;
        this.adjNbr[p1] = v;
        this.adjEid[p1] = e;
        let p2 = curAdj[v]++;
        this.adjNbr[p2] = u;
        this.adjEid[p2] = e;
      }
      this._heap = new MinHeap(this.nNodes * 4);
      this._gScore = new Float64Array(this.nNodes);
      this._cameNode = new Int32Array(this.nNodes);
      this._cameEdge = new Int32Array(this.nNodes);
      this._closed = new Uint8Array(this.nNodes);

      // Decode Buildings
      this.bRingOffsets = decodeTyped(B.b_ring_offsets, Uint32Array);
      this.bGcjE6 = decodeTyped(B.b_gcj_e6, Int32Array);
      this.bShadOffsets = decodeTyped(B.b_shad_offsets, Uint32Array);
      const bUtmDm = decodeTyped(B.b_utm_dm, Int32Array);
      const nShadVerts = bUtmDm.length >> 1;
      this.bShadUtm = new Float64Array(nShadVerts * 2);
      for (let i = 0; i < nShadVerts; i++) {
        this.bShadUtm[2 * i] = M.utm_x0 + bUtmDm[2 * i] * 0.1;
        this.bShadUtm[2 * i + 1] = M.utm_y0 + bUtmDm[2 * i + 1] * 0.1;
      }

      const bHDm = decodeTyped(B.b_height_dm, Uint16Array);
      this.bArea = decodeTyped(B.b_area_f32, Float32Array);
      const bCloseQ = decodeTyped(B.b_close_q, Uint16Array);
      const bNtlQ = decodeTyped(B.b_ntl_q, Uint16Array);
      this.bNtlPct = decodeTyped(B.b_ntl_pct, Uint8Array);
      this.bFlags = decodeTyped(B.b_flags, Uint8Array);
      this.bMetaIds = decodeTyped(B.b_meta_ids, Uint16Array);

      this.bHeight = new Float64Array(this.nBldgs);
      this.bClose = new Float64Array(this.nBldgs);
      this.bNtlRad = new Float64Array(this.nBldgs);
      this.bCentX = new Float64Array(this.nBldgs);
      this.bCentY = new Float64Array(this.nBldgs);
      this.bBbox = new Float64Array(this.nBldgs * 4); // [minX, minY, maxX, maxY]

      for (let b = 0; b < this.nBldgs; b++) {
        this.bHeight[b] = bHDm[b] * 0.1;
        this.bClose[b] = bCloseQ[b] * 0.01;
        this.bNtlRad[b] = bNtlQ[b] * 0.001;
        const s0 = this.bShadOffsets[b], s1 = this.bShadOffsets[b + 1];
        let sx = 0, sy = 0;
        let minX = Infinity, minY = Infinity, maxX = -Infinity, maxY = -Infinity;
        const cnt = Math.max(1, s1 - s0);
        for (let k = s0; k < s1; k++) {
          const x = this.bShadUtm[2 * k], y = this.bShadUtm[2 * k + 1];
          sx += x; sy += y;
          if (x < minX) minX = x;
          if (y < minY) minY = y;
          if (x > maxX) maxX = x;
          if (y > maxY) maxY = y;
        }
        this.bCentX[b] = sx / cnt;
        this.bCentY[b] = sy / cnt;
        this.bBbox[4 * b] = minX;
        this.bBbox[4 * b + 1] = minY;
        this.bBbox[4 * b + 2] = maxX;
        this.bBbox[4 * b + 3] = maxY;
      }
      this._bldgFeaturesCache = new Array(this.nBldgs);

      // Decode POIs
      const pGcjE6 = decodeTyped(B.poi_gcj_e6, Int32Array);
      const pUtmDm = decodeTyped(B.poi_utm_dm, Int32Array);
      const pOpenQ = decodeTyped(B.poi_open_q, Uint16Array);
      const pCloseQ = decodeTyped(B.poi_close_q, Uint16Array);
      const pWeightQ = decodeTyped(B.poi_weight_q, Uint16Array);
      this.poiFlags = decodeTyped(B.poi_flags, Uint8Array);
      this.poiMetaIds = decodeTyped(B.poi_meta_ids, Uint16Array);

      this.poiLon = new Float64Array(this.nPois);
      this.poiLat = new Float64Array(this.nPois);
      this.poiX = new Float64Array(this.nPois);
      this.poiY = new Float64Array(this.nPois);
      this.poiOpen = new Float64Array(this.nPois);
      this.poiClose = new Float64Array(this.nPois);
      this.poiWeight = new Float64Array(this.nPois);
      for (let p = 0; p < this.nPois; p++) {
        this.poiLon[p] = M.lon_ref + pGcjE6[2 * p] * 1e-6;
        this.poiLat[p] = M.lat_ref + pGcjE6[2 * p + 1] * 1e-6;
        this.poiX[p] = M.utm_x0 + pUtmDm[2 * p] * 0.1;
        this.poiY[p] = M.utm_y0 + pUtmDm[2 * p + 1] * 0.1;
        this.poiOpen[p] = pOpenQ[p] * 0.01;
        this.poiClose[p] = pCloseQ[p] * 0.01;
        this.poiWeight[p] = pWeightQ[p] * 0.01;
      }
      this._poiFeaturesCache = new Array(this.nPois);

      // Build 55m Uniform Spatial Grid over POIs for fast 165m KDE & Guardian lookup
      this._initPoiGrid();
      // Build 80m Uniform Spatial Grid over Buildings for fast 60m corridor query
      this._initBuildingGrid();

      // Shanghai outer bounding box in UTM for disjoint exterior native building masks
      const swUtm = wgs84ToUtm51N(121.35, 31.14);
      const neUtm = wgs84ToUtm51N(121.58, 31.30);
      this.shOuterBoxUtm = [swUtm[0], swUtm[1], neUtm[0], neUtm[1]];

      // Lazy caches
      this._shadeCache = new Map();
      this._safetyCache = new Map();
      this._diagCache = new Map();
      this._edgesFcCache = null;
      this._esdaWeights = null;
      this._searchCatalog = null;
    }

    _initPoiGrid() {
      let minX = Infinity, minY = Infinity, maxX = -Infinity, maxY = -Infinity;
      for (let i = 0; i < this.nPois; i++) {
        if (this.poiX[i] < minX) minX = this.poiX[i];
        if (this.poiY[i] < minY) minY = this.poiY[i];
        if (this.poiX[i] > maxX) maxX = this.poiX[i];
        if (this.poiY[i] > maxY) maxY = this.poiY[i];
      }
      const cell = 55.0;
      const gw = Math.max(1, Math.ceil((maxX - minX) / cell) + 1);
      const gh = Math.max(1, Math.ceil((maxY - minY) / cell) + 1);
      const buckets = Array.from({ length: gw * gh }, () => []);
      for (let i = 0; i < this.nPois; i++) {
        const cx = Math.floor((this.poiX[i] - minX) / cell);
        const cy = Math.floor((this.poiY[i] - minY) / cell);
        buckets[cy * gw + cx].push(i);
      }
      this._poiGrid = { minX, minY, cell, gw, gh, buckets };
    }

    _initBuildingGrid() {
      let minX = Infinity, minY = Infinity, maxX = -Infinity, maxY = -Infinity;
      for (let b = 0; b < this.nBldgs; b++) {
        if (this.bBbox[4 * b] < minX) minX = this.bBbox[4 * b];
        if (this.bBbox[4 * b + 1] < minY) minY = this.bBbox[4 * b + 1];
        if (this.bBbox[4 * b + 2] > maxX) maxX = this.bBbox[4 * b + 2];
        if (this.bBbox[4 * b + 3] > maxY) maxY = this.bBbox[4 * b + 3];
      }
      const cell = 80.0;
      const gw = Math.max(1, Math.ceil((maxX - minX) / cell) + 1);
      const gh = Math.max(1, Math.ceil((maxY - minY) / cell) + 1);
      const buckets = Array.from({ length: gw * gh }, () => []);
      for (let b = 0; b < this.nBldgs; b++) {
        const c0 = Math.max(0, Math.floor((this.bBbox[4 * b] - minX) / cell));
        const c1 = Math.min(gw - 1, Math.floor((this.bBbox[4 * b + 2] - minX) / cell));
        const r0 = Math.max(0, Math.floor((this.bBbox[4 * b + 1] - minY) / cell));
        const r1 = Math.min(gh - 1, Math.floor((this.bBbox[4 * b + 3] - minY) / cell));
        for (let r = r0; r <= r1; r++) {
          for (let c = c0; c <= c1; c++) buckets[r * gw + c].push(b);
        }
      }
      this._bldgGrid = { minX, minY, cell, gw, gh, buckets };
    }

    getBuildingFeature(b) {
      if (this._bldgFeaturesCache[b]) return this._bldgFeaturesCache[b];
      const M = this.meta;
      const s0 = this.bRingOffsets[b], s1 = this.bRingOffsets[b + 1];
      const ring = new Array(s1 - s0 + 1);
      for (let k = s0; k < s1; k++) {
        ring[k - s0] = [
          Math.round((M.lon_ref + this.bGcjE6[2 * k] * 1e-6) * 1e6) / 1e6,
          Math.round((M.lat_ref + this.bGcjE6[2 * k + 1] * 1e-6) * 1e6) / 1e6
        ];
      }
      ring[s1 - s0] = [ring[0][0], ring[0][1]];

      const fl = this.bFlags[b];
      const clsId = fl & 0x0F;
      const tierId = (fl >> 4) & 0x03;
      const clsKey = M.bldg_classes[clsId] || 'residential_lane';
      const pct = this.bNtlPct[b];
      let ntlZh;
      if (pct >= 80) ntlZh = `高辐射商圈/干道核 (2024 ISS夜光遥感 P${pct})`;
      else if (pct >= 50) ntlZh = `中高辐射活力街块 (2024 ISS夜光遥感 P${pct})`;
      else if (pct >= 25) ntlZh = `温和生活/院校微光区 (2024 ISS夜光遥感 P${pct})`;
      else ntlZh = `低辐射静谧里弄区 (2024 ISS夜光遥感 P${pct})`;

      const st = this.tables.bldg_str;
      const feat = {
        type: 'Feature',
        properties: {
          bldg_id: b,
          name: st[this.bMetaIds[5 * b]] || '',
          btype: st[this.bMetaIds[5 * b + 1]] || '',
          bldg_class: clsKey,
          bldg_class_zh: M.bldg_class_zh[clsKey] || clsKey,
          height_source: st[this.bMetaIds[5 * b + 2]] || '',
          geom_source: st[this.bMetaIds[5 * b + 3]] || '高德精确轮廓',
          class_reason: st[this.bMetaIds[5 * b + 4]] || '',
          close_hour: Math.round(this.bClose[b] * 100) / 100,
          height_m: Math.round(this.bHeight[b] * 10) / 10,
          tier: M.tiers[tierId] || 'amap_exact',
          area_m2: Math.round(this.bArea[b] * 10) / 10,
          ntl_rad: Math.round(this.bNtlRad[b] * 1000) / 1000,
          ntl_pct: pct,
          ntl_level_zh: ntlZh
        },
        geometry: { type: 'Polygon', coordinates: [ring] }
      };
      this._bldgFeaturesCache[b] = feat;
      return feat;
    }

    getPoiFeature(p) {
      if (this._poiFeaturesCache[p]) return this._poiFeaturesCache[p];
      const fl = this.poiFlags[p];
      const catKey = this.meta.poi_cats[fl & 0x0F] || 'mall_retail';
      const st = this.tables.poi_str;
      const feat = {
        type: 'Feature',
        properties: {
          poi_id: p,
          name: st[this.poiMetaIds[2 * p]] || '',
          archetype: st[this.poiMetaIds[2 * p + 1]] || '',
          category: catKey,
          open_hour: Math.round(this.poiOpen[p] * 100) / 100,
          close_hour: Math.round(this.poiClose[p] * 100) / 100,
          is_24h: !!(fl & 0x10),
          has_real_oh: !!(fl & 0x20),
          weight: Math.round(this.poiWeight[p] * 100) / 100
        },
        geometry: {
          type: 'Point',
          coordinates: [
            Math.round(this.poiLon[p] * 1e6) / 1e6,
            Math.round(this.poiLat[p] * 1e6) / 1e6
          ]
        }
      };
      this._poiFeaturesCache[p] = feat;
      return feat;
    }

    // -----------------------------------------------------------------------
    // API Replacement 1: /api/init & /api/clean_labels & /api/edges_layer
    // -----------------------------------------------------------------------
    getInitData() {
      return {
        summary: this.summary,
        landmarks: this.landmarks,
        experiment_metrics: this.experimentMetrics
      };
    }

    getCleanLabels() {
      return { labels: this.cleanLabels };
    }

    getEdgesLayer() {
      if (!this._edgesFcCache) {
        const hwT = this.tables.hw;
        const stT = this.tables.streets;
        const feats = new Array(this.nEdges);
        for (let e = 0; e < this.nEdges; e++) {
          const u = this.edgeUV[2 * e], v = this.edgeUV[2 * e + 1];
          feats[e] = {
            type: 'Feature',
            properties: {
              edge_id: e,
              u,
              v,
              name: stT[this.edgeStreetId[e]] || '街区道路',
              highway: hwT[this.edgeHwId[e]] || 'residential',
              length_m: Math.round(this.edgeLen[e] * 10) / 10,
              canopy_shade: Math.round(this.edgeCanopy[e] * 1000) / 1000,
              is_tree_avenue: !!(this.edgeFlags[e] & 1)
            },
            geometry: {
              type: 'LineString',
              coordinates: [
                [Math.round(this.nodeLon[u] * 1e6) / 1e6, Math.round(this.nodeLat[u] * 1e6) / 1e6],
                [Math.round(this.nodeLon[v] * 1e6) / 1e6, Math.round(this.nodeLat[v] * 1e6) / 1e6]
              ]
            }
          };
        }
        this._edgesFcCache = { type: 'FeatureCollection', features: feats };
      }
      return { edges: this._edgesFcCache };
    }

    // -----------------------------------------------------------------------
    // API Replacement 2: /api/search (Offline 7,350+ Catalog Search)
    // -----------------------------------------------------------------------
    _ensureSearchCatalog() {
      if (this._searchCatalog) return;
      const catalog = [];
      const seen = new Set();

      for (const lm of this.landmarks) {
        const nm = (lm.name || '').trim();
        if (!nm) continue;
        const key = `${nm.toLowerCase()}|${lm.lon.toFixed(3)}|${lm.lat.toFixed(3)}`;
        seen.add(key);
        catalog.push({
          name: nm,
          name_low: nm.toLowerCase(),
          subtitle: '核心预设地标',
          kind: 'landmark',
          prio: 0,
          lon: lm.lon,
          lat: lm.lat
        });
      }

      const genericPrefixes = ['石库门', '衡复', '静安居住', '街区建筑', '里弄住宅', '院落辅楼', '无名', '高层住宅', '高层商务'];
      const bldgByName = new Map();
      const stB = this.tables.bldg_str;
      const M = this.meta;
      for (let b = 0; b < this.nBldgs; b++) {
        const nm = (stB[this.bMetaIds[5 * b]] || '').trim();
        if (!nm || nm.includes('#') || genericPrefixes.some(gp => nm.startsWith(gp))) continue;
        const areaVal = this.bArea[b];
        const nl = nm.toLowerCase();
        const prev = bldgByName.get(nl);
        if (prev && prev.area >= areaVal) continue;

        const s0 = this.bRingOffsets[b], s1 = this.bRingOffsets[b + 1];
        let slon = 0, slat = 0;
        const cnt = Math.max(1, s1 - s0);
        for (let k = s0; k < s1; k++) {
          slon += M.lon_ref + this.bGcjE6[2 * k] * 1e-6;
          slat += M.lat_ref + this.bGcjE6[2 * k + 1] * 1e-6;
        }
        const clsKey = M.bldg_classes[this.bFlags[b] & 0x0F] || 'residential_lane';
        bldgByName.set(nl, {
          area: areaVal,
          rec: {
            name: nm,
            name_low: nl,
            subtitle: `${M.bldg_class_zh[clsKey] || '三维建筑'} · ${Math.round(this.bHeight[b] * 10) / 10}m`,
            kind: 'building',
            prio: 1,
            lon: Math.round((slon / cnt) * 1e6) / 1e6,
            lat: Math.round((slat / cnt) * 1e6) / 1e6
          }
        });
      }

      for (const [nl, { rec }] of bldgByName.entries()) {
        const key = `${nl}|${Math.round(rec.lon * 250)}|${Math.round(rec.lat * 250)}`;
        if (!seen.has(key)) {
          seen.add(key);
          catalog.push(rec);
        }
      }

      const stP = this.tables.poi_str;
      for (let p = 0; p < this.nPois; p++) {
        const nm = (stP[this.poiMetaIds[2 * p]] || '').trim();
        if (!nm) continue;
        const lon = Math.round(this.poiLon[p] * 1e6) / 1e6;
        const lat = Math.round(this.poiLat[p] * 1e6) / 1e6;
        const nl = nm.toLowerCase();
        const key = `${nl}|${Math.round(lon * 250)}|${Math.round(lat * 250)}`;
        if (seen.has(key)) continue;
        seen.add(key);
        catalog.push({
          name: nm,
          name_low: nl,
          subtitle: stP[this.poiMetaIds[2 * p + 1]] || '沿街设施 POI',
          kind: 'poi',
          prio: 2,
          lon,
          lat
        });
      }
      this._searchCatalog = catalog;
    }

    searchPlaces(query, limit = 10) {
      this._ensureSearchCatalog();
      const q = (query || '').trim().toLowerCase();
      if (!q) {
        return {
          results: this._searchCatalog.slice(0, Math.min(limit, 8)).map(({ name, subtitle, kind, lon, lat }) => ({
            name, subtitle, kind, lon, lat
          }))
        };
      }
      const tokens = q.split(/\s+/).filter(Boolean);
      const scored = [];
      for (let i = 0; i < this._searchCatalog.length; i++) {
        const it = this._searchCatalog[i];
        const nl = it.name_low;
        let ok = true;
        for (let t = 0; t < tokens.length; t++) {
          if (!nl.includes(tokens[t])) { ok = false; break; }
        }
        if (ok) {
          const bonus = nl === q ? 0 : (nl.startsWith(q) ? 1 : 2);
          scored.push({ bonus, prio: it.prio, len: nl.length, it });
        }
      }
      scored.sort((a, b) => (a.bonus - b.bonus) || (a.prio - b.prio) || (a.len - b.len));
      return {
        results: scored.slice(0, limit).map(({ it }) => ({
          name: it.name,
          subtitle: it.subtitle,
          kind: it.kind,
          lon: it.lon,
          lat: it.lat
        }))
      };
    }

    // -----------------------------------------------------------------------
    // Core Operator A: Real-Time 3D Shadow Projection & Edge Shade Ratios
    // -----------------------------------------------------------------------
    computeEdgeShadeRatios(hourLocal, dateStr) {
      const qHour = Math.round((((hourLocal % 24.0) + 24.0) % 24.0) * 4) / 4.0;
      const dInfo = parseDayOfYear(dateStr);
      const key = `${dInfo.dateStr}|${qHour}`;
      if (this._shadeCache.has(key)) return this._shadeCache.get(key);

      const solar = computeSolarPosition(qHour, dInfo.dateStr);
      const bldgShade = new Float64Array(this.nEdges);
      const totalShade = new Float64Array(this.nEdges);

      if (!solar.is_daylight) {
        bldgShade.fill(1.0);
        totalShade.fill(1.0);
        const res = { solar, bldgShade, totalShade };
        this._shadeCache.set(key, res);
        return res;
      }

      // Build projected shadow shapes + 60m uniform spatial index for current solar angle
      let gMinX = Infinity, gMinY = Infinity, gMaxX = -Infinity, gMaxY = -Infinity;
      const shadBoxes = new Float64Array(this.nBldgs * 4);
      const hulls = new Array(this.nBldgs);
      const shifts = new Float64Array(this.nBldgs * 2);
      const scratchPts = new Float64Array(512);

      for (let b = 0; b < this.nBldgs; b++) {
        const h = this.bHeight[b];
        const dx = h * solar.dx_per_meter;
        const dy = h * solar.dy_per_meter;
        shifts[2 * b] = dx;
        shifts[2 * b + 1] = dy;

        const minX = this.bBbox[4 * b] + Math.min(0, dx);
        const minY = this.bBbox[4 * b + 1] + Math.min(0, dy);
        const maxX = this.bBbox[4 * b + 2] + Math.max(0, dx);
        const maxY = this.bBbox[4 * b + 3] + Math.max(0, dy);
        shadBoxes[4 * b] = minX;
        shadBoxes[4 * b + 1] = minY;
        shadBoxes[4 * b + 2] = maxX;
        shadBoxes[4 * b + 3] = maxY;
        if (minX < gMinX) gMinX = minX;
        if (minY < gMinY) gMinY = minY;
        if (maxX > gMaxX) gMaxX = maxX;
        if (maxY > gMaxY) gMaxY = maxY;

        const isConv = (this.bFlags[b] >> 6) & 1;
        if (isConv) {
          const s0 = this.bShadOffsets[b], s1 = this.bShadOffsets[b + 1];
          const m = s1 - s0;
          const buf = m * 4 <= scratchPts.length ? scratchPts : new Float64Array(m * 4);
          for (let k = 0; k < m; k++) {
            const x = this.bShadUtm[2 * (s0 + k)];
            const y = this.bShadUtm[2 * (s0 + k) + 1];
            buf[2 * k] = x;
            buf[2 * k + 1] = y;
            buf[2 * (m + k)] = x + dx;
            buf[2 * (m + k) + 1] = y + dy;
          }
          hulls[b] = convexHullFlat(buf, m * 2);
        }
      }

      const cell = 64.0;
      const gw = Math.max(1, Math.ceil((gMaxX - gMinX) / cell) + 1);
      const gh = Math.max(1, Math.ceil((gMaxY - gMinY) / cell) + 1);
      const grid = Array.from({ length: gw * gh }, () => []);
      for (let b = 0; b < this.nBldgs; b++) {
        const c0 = Math.max(0, Math.floor((shadBoxes[4 * b] - gMinX) / cell));
        const c1 = Math.min(gw - 1, Math.floor((shadBoxes[4 * b + 2] - gMinX) / cell));
        const r0 = Math.max(0, Math.floor((shadBoxes[4 * b + 1] - gMinY) / cell));
        const r1 = Math.min(gh - 1, Math.floor((shadBoxes[4 * b + 3] - gMinY) / cell));
        for (let r = r0; r <= r1; r++) {
          const rowOff = r * gw;
          for (let c = c0; c <= c1; c++) grid[rowOff + c].push(b);
        }
      }

      const seenStamp = new Int32Array(this.nBldgs);
      let stamp = 1;
      const intervals = [];
      const quadBuf = new Float64Array(8);

      for (let e = 0; e < this.nEdges; e++) {
        const u = this.edgeUV[2 * e], v = this.edgeUV[2 * e + 1];
        const ax = this.nodeX[u], ay = this.nodeY[u];
        const bx = this.nodeX[v], by = this.nodeY[v];
        const eMinX = ax < bx ? ax : bx, eMaxX = ax > bx ? ax : bx;
        const eMinY = ay < by ? ay : by, eMaxY = ay > by ? ay : by;

        if (eMaxX < gMinX || eMinX > gMaxX || eMaxY < gMinY || eMinY > gMaxY) {
          totalShade[e] = this.edgeCanopy[e];
          continue;
        }

        const c0 = Math.max(0, Math.floor((eMinX - gMinX) / cell));
        const c1 = Math.min(gw - 1, Math.floor((eMaxX - gMinX) / cell));
        const r0 = Math.max(0, Math.floor((eMinY - gMinY) / cell));
        const r1 = Math.min(gh - 1, Math.floor((eMaxY - gMinY) / cell));

        stamp++;
        intervals.length = 0;

        for (let r = r0; r <= r1; r++) {
          const rowOff = r * gw;
          for (let c = c0; c <= c1; c++) {
            const bucket = grid[rowOff + c];
            for (let k = 0; k < bucket.length; k++) {
              const b = bucket[k];
              if (seenStamp[b] === stamp) continue;
              seenStamp[b] = stamp;
              if (
                eMaxX < shadBoxes[4 * b] || eMinX > shadBoxes[4 * b + 2] ||
                eMaxY < shadBoxes[4 * b + 1] || eMinY > shadBoxes[4 * b + 3]
              ) {
                continue;
              }
              const hull = hulls[b];
              if (hull) {
                clipSegmentConvexCCW(ax, ay, bx, by, hull, hull.length >> 1, intervals);
              } else {
                // Exact concave building shadow: base ring U shifted roof ring U facade wall quads
                const s0 = this.bShadOffsets[b], s1 = this.bShadOffsets[b + 1];
                const m = s1 - s0;
                const baseRing = this.bShadUtm.subarray(2 * s0, 2 * s1);
                clipSegmentAgainstRing(ax, ay, bx, by, baseRing, m, intervals);
                const dx = shifts[2 * b], dy = shifts[2 * b + 1];
                const roofRing = new Float64Array(2 * m);
                for (let j = 0; j < m; j++) {
                  roofRing[2 * j] = baseRing[2 * j] + dx;
                  roofRing[2 * j + 1] = baseRing[2 * j + 1] + dy;
                }
                clipSegmentAgainstRing(ax, ay, bx, by, roofRing, m, intervals);
                for (let j = 0; j < m; j++) {
                  const jn = (j + 1) % m;
                  quadBuf[0] = baseRing[2 * j];     quadBuf[1] = baseRing[2 * j + 1];
                  quadBuf[2] = baseRing[2 * jn];    quadBuf[3] = baseRing[2 * jn + 1];
                  quadBuf[4] = roofRing[2 * jn];    quadBuf[5] = roofRing[2 * jn + 1];
                  quadBuf[6] = roofRing[2 * j];     quadBuf[7] = roofRing[2 * j + 1];
                  clipSegmentAgainstRing(ax, ay, bx, by, quadBuf, 4, intervals);
                }
              }
            }
          }
        }

        const bRatio = intervals.length > 0 ? sumMergedIntervals(intervals) : 0.0;
        bldgShade[e] = bRatio;
        totalShade[e] = Math.min(1.0, Math.max(0.0, 1.0 - (1.0 - bRatio) * (1.0 - this.edgeCanopy[e])));
      }

      if (this._shadeCache.size > 32) {
        this._shadeCache.delete(this._shadeCache.keys().next().value);
      }
      const res = { solar, bldgShade, totalShade };
      this._shadeCache.set(key, res);
      return res;
    }

    // -----------------------------------------------------------------------
    // Core Operator B: Nighttime 9-Class Light Spill + Quartic KDE Safety Field
    // -----------------------------------------------------------------------
    computeSafetyScores(hourLocal, isSummer) {
      const qHour = Math.round((((hourLocal % 24.0) + 24.0) % 24.0) * 4) / 4.0;
      const key = `${qHour}|${isSummer ? 1 : 0}`;
      if (this._safetyCache.has(key)) return this._safetyCache.get(key);

      // 1. Active POI weights & active guardian list
      const effW = new Float64Array(this.nPois);
      const activeMask = new Uint8Array(this.nPois);
      const catActive = {};
      const guardX = [];
      const guardY = [];
      let activePoiCount = 0;

      for (let p = 0; p < this.nPois; p++) {
        const fl = this.poiFlags[p];
        const is24 = !!(fl & 0x10);
        const fac = poiActivityFactor(this.poiOpen[p], this.poiClose[p], is24, qHour);
        const w = fac * this.poiWeight[p];
        effW[p] = w;
        if (w > 0.1) {
          activeMask[p] = 1;
          activePoiCount++;
          const cKey = this.meta.poi_cats[fl & 0x0F];
          catActive[cKey] = (catActive[cKey] || 0) + 1;
        }
        if (w > 0.25 && (fl & 0x40)) {
          guardX.push(this.poiX[p]);
          guardY.push(this.poiY[p]);
        }
      }

      // 2. Building luminance per building & edge spill via CSR
      const bLum = new Float64Array(this.nBldgs);
      let maxBLum = 0.0;
      for (let b = 0; b < this.nBldgs; b++) {
        const v = buildingClassLuminance(this.bFlags[b] & 0x0F, this.bClose[b], qHour, isSummer, this.bNtlRad[b]);
        bLum[b] = v;
        if (v > maxBLum) maxBLum = v;
      }

      const bldgSpill = new Float64Array(this.nEdges);
      if (maxBLum > 0.001) {
        for (let e = 0; e < this.nEdges; e++) {
          const s0 = this.ebOffsets[e], s1 = this.ebOffsets[e + 1];
          if (s0 === s1) continue;
          let prod = 1.0;
          for (let k = s0; k < s1; k++) {
            const c = Math.min(0.82, Math.max(0.0, bLum[this.ebIds[k]] * (this.ebAttU8[k] / 250.0) * 0.62));
            prod *= (1.0 - c);
          }
          bldgSpill[e] = Math.min(0.92, 1.0 - prod);
        }
      }

      // 3. Quartic KDE (bandwidth = 165m) via 55m POI grid + Guardian proximity
      const pg = this._poiGrid;
      const bw = 165.0, bw2 = bw * bw;
      const cellSpan = Math.ceil(bw / pg.cell);
      const refP92 = this.meta.ref_kde_p92 || 36.76259;
      const nGuard = guardX.length;

      const physLux = new Float64Array(this.nEdges);
      const safety = new Float64Array(this.nEdges);
      let dimCount = 0;

      for (let e = 0; e < this.nEdges; e++) {
        const mx = this.edgeMidX[e], my = this.edgeMidY[e];
        const cx = Math.floor((mx - pg.minX) / pg.cell);
        const cy = Math.floor((my - pg.minY) / pg.cell);
        const c0 = Math.max(0, cx - cellSpan), c1 = Math.min(pg.gw - 1, cx + cellSpan);
        const r0 = Math.max(0, cy - cellSpan), r1 = Math.min(pg.gh - 1, cy + cellSpan);

        let kdeSum = 0.0;
        for (let r = r0; r <= r1; r++) {
          const ro = r * pg.gw;
          for (let c = c0; c <= c1; c++) {
            const bkt = pg.buckets[ro + c];
            for (let k = 0; k < bkt.length; k++) {
              const p = bkt[k];
              const w = effW[p];
              if (w <= 0.0) continue;
              const dx = this.poiX[p] - mx, dy = this.poiY[p] - my;
              const d2 = dx * dx + dy * dy;
              if (d2 < bw2) {
                const q = 1.0 - d2 / bw2;
                kdeSum += w * 0.9375 * q * q;
              }
            }
          }
        }

        const normKde = Math.min(1.0, Math.max(0.0, kdeSum / refP92));
        const vit = Math.min(1.0, Math.sqrt(normKde) * 0.76 + 0.24 * normKde);

        let guardProx = 0.0;
        if (nGuard > 0) {
          let minD2 = Infinity;
          for (let g = 0; g < nGuard; g++) {
            const dx = guardX[g] - mx, dy = guardY[g] - my;
            const d2 = dx * dx + dy * dy;
            if (d2 < minD2) minD2 = d2;
          }
          guardProx = Math.exp(-Math.sqrt(minD2) / 95.0);
        }

        let pl = 1.0 - (1.0 - this.edgeMuniLux[e]) * (1.0 - bldgSpill[e]) * (1.0 - 0.55 * vit);
        pl = Math.min(0.99, Math.max(0.14, pl));
        let sf = (0.72 * pl + 0.18 * vit + 0.10 * guardProx) * this.edgeEnclosure[e];
        sf = Math.min(0.99, Math.max(0.12, sf));

        physLux[e] = pl;
        safety[e] = sf;
        if (sf < 0.42) dimCount++;
      }

      const res = {
        hour_local: qHour,
        safety_index: safety,
        physical_illuminance: physLux,
        building_light_spill: bldgSpill,
        dim_segment_pct: Math.round((dimCount / this.nEdges) * 1000) / 10,
        active_poi_count: activePoiCount,
        total_poi_count: this.nPois,
        active_by_category: catActive,
        active_poi_mask: activeMask
      };
      if (this._safetyCache.size > 32) {
        this._safetyCache.delete(this._safetyCache.keys().next().value);
      }
      this._safetyCache.set(key, res);
      return res;
    }

    getDynamicState(hourLocal, dateStr) {
      const dInfo = parseDayOfYear(dateStr);
      const isSummer = dInfo.month >= 4 && dInfo.month <= 9;
      const sh = this.computeEdgeShadeRatios(hourLocal, dInfo.dateStr);
      const sf = this.computeSafetyScores(hourLocal, isSummer);
      let sumShade = 0.0, sumBShade = 0.0, sumSafe = 0.0, sumLux = 0.0;
      for (let e = 0; e < this.nEdges; e++) {
        sumShade += sh.totalShade[e];
        sumBShade += sh.bldgShade[e];
        sumSafe += sf.safety_index[e];
        sumLux += sf.physical_illuminance[e];
      }
      return {
        solar: sh.solar,
        bldg_shade: sh.bldgShade,
        total_shade: sh.totalShade,
        safety_index: sf.safety_index,
        physical_illuminance: sf.physical_illuminance,
        dim_segment_pct: sf.dim_segment_pct,
        active_poi_count: sf.active_poi_count,
        total_poi_count: sf.total_poi_count,
        active_by_category: sf.active_by_category,
        active_poi_mask: sf.active_poi_mask,
        mean_shade_pct: Math.round((sumShade / this.nEdges) * 1000) / 10,
        mean_bldg_shade_pct: Math.round((sumBShade / this.nEdges) * 1000) / 10,
        mean_safety_pct: Math.round((sumSafe / this.nEdges) * 1000) / 10,
        mean_phys_lux_pct: Math.round((sumLux / this.nEdges) * 1000) / 10
      };
    }

    getEnvironment(hourLocal, dateStr) {
      const st = this.getDynamicState(hourLocal, dateStr);
      return {
        solar: st.solar,
        edge_total_shade: Array.from(st.total_shade, v => Math.round(v * 1000) / 1000),
        edge_bldg_shade: Array.from(st.bldg_shade, v => Math.round(v * 1000) / 1000),
        edge_safety: Array.from(st.safety_index, v => Math.round(v * 1000) / 1000),
        edge_phys_lux: Array.from(st.physical_illuminance, v => Math.round(v * 1000) / 1000),
        active_poi_count: st.active_poi_count,
        total_poi_count: st.total_poi_count,
        active_by_category: st.active_by_category,
        mean_shade_pct: st.mean_shade_pct,
        mean_bldg_shade_pct: st.mean_bldg_shade_pct,
        mean_safety_pct: st.mean_safety_pct,
        mean_phys_lux_pct: st.mean_phys_lux_pct,
        dim_segment_pct: st.dim_segment_pct
      };
    }

    // -----------------------------------------------------------------------
    // Core Operator C: Binary-Heap A* Pareto 3-Route Solver
    // -----------------------------------------------------------------------
    snapGcjLonLat(gLon, gLat) {
      let bestN = 0, bestD2 = Infinity;
      for (let i = 0; i < this.nNodes; i++) {
        const dx = (this.nodeLon[i] - gLon) * 95100.0;
        const dy = (this.nodeLat[i] - gLat) * 110880.0;
        const d2 = dx * dx + dy * dy;
        if (d2 < bestD2) {
          bestD2 = d2;
          bestN = i;
        }
      }
      return {
        node_id: bestN,
        snap_distance_m: Math.round(Math.sqrt(bestD2) * 10) / 10,
        coordinates: [
          Math.round(this.nodeLon[bestN] * 1e6) / 1e6,
          Math.round(this.nodeLat[bestN] * 1e6) / 1e6
        ]
      };
    }

    _buildEdgeWeights(mode, totalShade, safetyIndex, alpha, beta) {
      const w = new Float64Array(this.nEdges);
      for (let e = 0; e < this.nEdges; e++) {
        const sunExp = 1.0 - totalShade[e];
        const darkRisk = 1.0 - safetyIndex[e];
        let pen;
        if (mode === 'day_cool') {
          pen = alpha * Math.pow(sunExp, 1.55);
        } else if (mode === 'night_safe') {
          const alleyPen = (this.edgeFlags[e] & 2) ? 0.55 * beta : 0.0;
          pen = beta * Math.pow(darkRisk * 1.35, 1.85) + alleyPen;
        } else {
          pen = alpha * Math.pow(sunExp, 1.45) + beta * Math.pow(darkRisk, 1.55);
        }
        w[e] = this.edgeLen[e] * (1.0 + (pen > 0 ? pen : 0));
      }
      return w;
    }

    _solveSingleAStar(origN, destN, weights) {
      if (origN === destN) return { nodes: [origN], eids: [] };
      const gScore = this._gScore;
      const cameN = this._cameNode;
      const cameE = this._cameEdge;
      const closed = this._closed;
      gScore.fill(Infinity);
      closed.fill(0);

      const destX = this.nodeX[destN], destY = this.nodeY[destN];
      const heap = this._heap;
      heap.clear();
      gScore[origN] = 0.0;
      cameN[origN] = -1;
      heap.push(origN, Math.hypot(this.nodeX[origN] - destX, this.nodeY[origN] - destY));

      while (heap.size > 0) {
        const u = heap.pop();
        if (u === destN) break;
        if (closed[u]) continue;
        closed[u] = 1;

        const gu = gScore[u];
        const s0 = this.adjOffsets[u], s1 = this.adjOffsets[u + 1];
        for (let k = s0; k < s1; k++) {
          const v = this.adjNbr[k];
          if (closed[v]) continue;
          const eid = this.adjEid[k];
          const tentative = gu + weights[eid];
          if (tentative < gScore[v]) {
            gScore[v] = tentative;
            cameN[v] = u;
            cameE[v] = eid;
            const h = Math.hypot(this.nodeX[v] - destX, this.nodeY[v] - destY);
            heap.push(v, tentative + h);
          }
        }
      }

      if (gScore[destN] === Infinity) return { nodes: [origN], eids: [] };
      const revN = [destN];
      const revE = [];
      let cur = destN;
      while (cur !== origN && cameN[cur] !== -1) {
        revE.push(cameE[cur]);
        cur = cameN[cur];
        revN.push(cur);
      }
      revN.reverse();
      revE.reverse();
      return { nodes: revN, eids: revE };
    }

    _summarizePath(key, label, nodes, eids, totalShade, bldgShade, safetyIndex, activePoiIdxList) {
      const rawCoords = nodes.map(n => [
        Math.round(this.nodeLon[n] * 1e6) / 1e6,
        Math.round(this.nodeLat[n] * 1e6) / 1e6
      ]);
      const coords = rawCoords.length >= 4 ? simplifyRDP(rawCoords, 0.000010) : rawCoords;

      if (eids.length === 0) {
        return {
          key, label, coordinates: coords,
          total_length_m: 0, walk_minutes: 0, mean_shade_pct: 0, bldg_shade_pct: 0,
          tree_avenue_pct: 0, sun_exposed_m: 0, mean_safety_pct: 0, dark_alley_m: 0,
          active_pois_along: 0, main_streets: [], profile: []
        };
      }

      let totLen = 0, shSum = 0, bshSum = 0, sfSum = 0, trSum = 0, sunExpM = 0, darkM = 0;
      const streets = [];
      const profile = [];
      const stT = this.tables.streets;

      for (let i = 0; i < eids.length; i++) {
        const e = eids[i];
        const sl = this.edgeLen[e];
        const sh = totalShade[e];
        const bsh = bldgShade[e];
        const sf = safetyIndex[e];
        totLen += sl;
        shSum += sh * sl;
        bshSum += bsh * sl;
        sfSum += sf * sl;
        if (this.edgeFlags[e] & 1) trSum += sl;
        if (sh < 0.40) sunExpM += sl;
        if (sf < 0.42) darkM += sl;

        const nm = stT[this.edgeStreetId[e]] || '街区道路';
        if (nm !== '街区道路' && nm !== '里弄支巷' && (streets.length === 0 || streets[streets.length - 1] !== nm)) {
          streets.push(nm);
        }
        const u = this.edgeUV[2 * e], v = this.edgeUV[2 * e + 1];
        profile.push({
          dist_m: Math.round(totLen * 10) / 10,
          shade_pct: Math.round(sh * 1000) / 10,
          safety_pct: Math.round(sf * 1000) / 10,
          street: nm,
          lon: Math.round(0.5 * (this.nodeLon[u] + this.nodeLon[v]) * 1e6) / 1e6,
          lat: Math.round(0.5 * (this.nodeLat[u] + this.nodeLat[v]) * 1e6) / 1e6
        });
      }

      // Count unique active POIs within 35m of route nodes
      let poisAlong = 0;
      if (activePoiIdxList && activePoiIdxList.length > 0) {
        let rMinX = Infinity, rMinY = Infinity, rMaxX = -Infinity, rMaxY = -Infinity;
        for (let i = 0; i < nodes.length; i++) {
          const nx = this.nodeX[nodes[i]], ny = this.nodeY[nodes[i]];
          if (nx < rMinX) rMinX = nx;
          if (ny < rMinY) rMinY = ny;
          if (nx > rMaxX) rMaxX = nx;
          if (ny > rMaxY) rMaxY = ny;
        }
        rMinX -= 35.0; rMinY -= 35.0; rMaxX += 35.0; rMaxY += 35.0;
        const r2 = 35.0 * 35.0;
        for (let k = 0; k < activePoiIdxList.length; k++) {
          const p = activePoiIdxList[k];
          const px = this.poiX[p], py = this.poiY[p];
          if (px < rMinX || px > rMaxX || py < rMinY || py > rMaxY) continue;
          for (let i = 0; i < nodes.length; i++) {
            const dx = px - this.nodeX[nodes[i]], dy = py - this.nodeY[nodes[i]];
            if (dx * dx + dy * dy <= r2) {
              poisAlong++;
              break;
            }
          }
        }
      }

      return {
        key,
        label,
        coordinates: coords,
        _nodes: nodes,
        total_length_m: Math.round(totLen * 10) / 10,
        walk_minutes: Math.round((totLen / WALK_SPEED_M_PER_MIN) * 10) / 10,
        mean_shade_pct: Math.round((shSum / totLen) * 1000) / 10,
        bldg_shade_pct: Math.round((bshSum / totLen) * 1000) / 10,
        tree_avenue_pct: Math.round((trSum / totLen) * 1000) / 10,
        sun_exposed_m: Math.round(sunExpM * 10) / 10,
        mean_safety_pct: Math.round((sfSum / totLen) * 1000) / 10,
        dark_alley_m: Math.round(darkM * 10) / 10,
        active_pois_along: poisAlong,
        main_streets: streets.slice(0, 8),
        profile
      };
    }

    // -----------------------------------------------------------------------
    // Core Operator D: 60m Corridor 3D Slicing + Marching-Squares Disjoint Cutouts
    // -----------------------------------------------------------------------
    _buildCorridorBundle(routes, solar, activePoiMask) {
      // Collect all route metric segments
      const segs = [];
      let minX = Infinity, minY = Infinity, maxX = -Infinity, maxY = -Infinity;
      for (const r of routes) {
        const ns = r._nodes || [];
        for (let i = 0; i < ns.length - 1; i++) {
          const ax = this.nodeX[ns[i]], ay = this.nodeY[ns[i]];
          const bx = this.nodeX[ns[i + 1]], by = this.nodeY[ns[i + 1]];
          segs.push(ax, ay, bx, by);
          if (ax < minX) minX = ax; if (bx < minX) minX = bx;
          if (ay < minY) minY = ay; if (by < minY) minY = by;
          if (ax > maxX) maxX = ax; if (bx > maxX) maxX = bx;
          if (ay > maxY) maxY = ay; if (by > maxY) maxY = by;
        }
      }
      if (segs.length === 0) {
        return {
          corridor_bldg_count: 0, corridor_poi_count: 0,
          corridor_masks: [], exterior_masks: [],
          corridor_buildings: { type: 'FeatureCollection', features: [] },
          corridor_shadows: { type: 'FeatureCollection', features: [] },
          corridor_pois: { type: 'FeatureCollection', features: [] }
        };
      }

      const nSegs = segs.length >> 2;
      const bufM = 60.0, bufM2 = bufM * bufM;

      function minRouteDist2(px, py) {
        let best = Infinity;
        for (let s = 0; s < nSegs; s++) {
          const d2 = ptSegDist2(px, py, segs[4 * s], segs[4 * s + 1], segs[4 * s + 2], segs[4 * s + 3]);
          if (d2 < best) best = d2;
        }
        return best;
      }

      // 1. Query candidate buildings within [minX-65..maxX+65, minY-65..maxY+65]
      const bg = this._bldgGrid;
      const c0 = Math.max(0, Math.floor((minX - 65.0 - bg.minX) / bg.cell));
      const c1 = Math.min(bg.gw - 1, Math.floor((maxX + 65.0 - bg.minX) / bg.cell));
      const r0 = Math.max(0, Math.floor((minY - 65.0 - bg.minY) / bg.cell));
      const r1 = Math.min(bg.gh - 1, Math.floor((maxY + 65.0 - bg.minY) / bg.cell));
      const seenB = new Uint8Array(this.nBldgs);
      const selectedB = [];

      for (let r = r0; r <= r1; r++) {
        const ro = r * bg.gw;
        for (let c = c0; c <= c1; c++) {
          const bkt = bg.buckets[ro + c];
          for (let k = 0; k < bkt.length; k++) {
            const b = bkt[k];
            if (seenB[b]) continue;
            seenB[b] = 1;
            if (
              this.bBbox[4 * b + 2] < minX - 62.0 || this.bBbox[4 * b] > maxX + 62.0 ||
              this.bBbox[4 * b + 3] < minY - 62.0 || this.bBbox[4 * b + 1] > maxY + 62.0
            ) continue;

            if (minRouteDist2(this.bCentX[b], this.bCentY[b]) <= bufM2) {
              selectedB.push(b);
              continue;
            }
            const s0 = this.bShadOffsets[b], s1 = this.bShadOffsets[b + 1];
            let inCnt = 0;
            for (let v = s0; v < s1; v++) {
              if (minRouteDist2(this.bShadUtm[2 * v], this.bShadUtm[2 * v + 1]) <= bufM2) inCnt++;
            }
            if (inCnt / Math.max(1, s1 - s0) >= 0.30) {
              selectedB.push(b);
            }
          }
        }
      }

      const corridorBldgFeats = selectedB.map(b => this.getBuildingFeature(b));

      // 2. Build positive-margin hole-free corridor cutout mask + strictly disjoint exterior masks
      //    on a 4.0m metric grid -> guaranteed simple closed Jordan loops with >= 11m clear margin!
      let mMinX = minX - 88.0, mMinY = minY - 88.0, mMaxX = maxX + 88.0, mMaxY = maxY + 88.0;
      for (let i = 0; i < selectedB.length; i++) {
        const b = selectedB[i];
        if (this.bBbox[4 * b] - 32.0 < mMinX) mMinX = this.bBbox[4 * b] - 32.0;
        if (this.bBbox[4 * b + 1] - 32.0 < mMinY) mMinY = this.bBbox[4 * b + 1] - 32.0;
        if (this.bBbox[4 * b + 2] + 32.0 > mMaxX) mMaxX = this.bBbox[4 * b + 2] + 32.0;
        if (this.bBbox[4 * b + 3] + 32.0 > mMaxY) mMaxY = this.bBbox[4 * b + 3] + 32.0;
      }

      const gStep = 4.0;
      const gwM = Math.ceil((mMaxX - mMinX) / gStep) + 4;
      const ghM = Math.ceil((mMaxY - mMinY) / gStep) + 4;
      const occ = new Uint8Array(gwM * ghM);

      const fillCapsule = (ax, ay, bx, by, rad) => {
        const rad2 = rad * rad;
        const x0 = Math.max(2, Math.floor((Math.min(ax, bx) - rad - mMinX) / gStep));
        const x1 = Math.min(gwM - 3, Math.ceil((Math.max(ax, bx) + rad - mMinX) / gStep));
        const y0 = Math.max(2, Math.floor((Math.min(ay, by) - rad - mMinY) / gStep));
        const y1 = Math.min(ghM - 3, Math.ceil((Math.max(ay, by) + rad - mMinY) / gStep));
        for (let r = y0; r <= y1; r++) {
          const py = mMinY + (r + 0.5) * gStep;
          const ro = r * gwM;
          for (let c = x0; c <= x1; c++) {
            if (occ[ro + c]) continue;
            const px = mMinX + (c + 0.5) * gStep;
            if (ptSegDist2(px, py, ax, ay, bx, by) <= rad2) occ[ro + c] = 1;
          }
        }
      };

      // Rasterize 68m route capsules
      for (let s = 0; s < nSegs; s++) {
        fillCapsule(segs[4 * s], segs[4 * s + 1], segs[4 * s + 2], segs[4 * s + 3], 68.0);
      }
      // Rasterize every selected corridor building + 18.5m outward dilation margin!
      for (let i = 0; i < selectedB.length; i++) {
        const b = selectedB[i];
        const s0 = this.bShadOffsets[b], s1 = this.bShadOffsets[b + 1];
        const m = s1 - s0;
        const ring = this.bShadUtm.subarray(2 * s0, 2 * s1);
        for (let j = 0; j < m; j++) {
          const jn = (j + 1) % m;
          fillCapsule(ring[2 * j], ring[2 * j + 1], ring[2 * jn], ring[2 * jn + 1], 18.5);
        }
        const bx0 = Math.max(2, Math.floor((this.bBbox[4 * b] - mMinX) / gStep));
        const bx1 = Math.min(gwM - 3, Math.ceil((this.bBbox[4 * b + 2] - mMinX) / gStep));
        const by0 = Math.max(2, Math.floor((this.bBbox[4 * b + 1] - mMinY) / gStep));
        const by1 = Math.min(ghM - 3, Math.ceil((this.bBbox[4 * b + 3] - mMinY) / gStep));
        for (let r = by0; r <= by1; r++) {
          const py = mMinY + (r + 0.5) * gStep;
          const ro = r * gwM;
          for (let c = bx0; c <= bx1; c++) {
            if (!occ[ro + c] && pointInRingFlat(mMinX + (c + 0.5) * gStep, py, ring, m)) {
              occ[ro + c] = 1;
            }
          }
        }
      }

      // Ensure single connected component if multiple islands exist, then flood-fill exterior
      const compVisited = new Uint8Array(gwM * ghM);
      const compSeeds = [];
      const bfsQ = new Int32Array(gwM * ghM);
      for (let idx = 0; idx < occ.length; idx++) {
        if (occ[idx] && !compVisited[idx]) {
          compSeeds.push(idx);
          let head = 0, tail = 0;
          bfsQ[tail++] = idx;
          compVisited[idx] = 1;
          while (head < tail) {
            const cur = bfsQ[head++];
            const r = Math.floor(cur / gwM), c = cur - r * gwM;
            const nbrs = [cur - 1, cur + 1, cur - gwM, cur + gwM];
            for (let k = 0; k < 4; k++) {
              const nb = nbrs[k];
              if (nb >= 0 && nb < occ.length && occ[nb] && !compVisited[nb]) {
                compVisited[nb] = 1;
                bfsQ[tail++] = nb;
              }
            }
          }
        }
      }
      for (let i = 1; i < compSeeds.length; i++) {
        const a = compSeeds[i - 1], b = compSeeds[i];
        const ar = Math.floor(a / gwM), ac = a - ar * gwM;
        const br = Math.floor(b / gwM), bc = b - br * gwM;
        fillCapsule(mMinX + ac * gStep, mMinY + ar * gStep, mMinX + bc * gStep, mMinY + br * gStep, 9.0);
      }

      const isExt = new Uint8Array(gwM * ghM);
      let qH = 0, qT = 0;
      isExt[0] = 1;
      bfsQ[qT++] = 0;
      while (qH < qT) {
        const cur = bfsQ[qH++];
        const r = Math.floor(cur / gwM), c = cur - r * gwM;
        if (c > 0 && !occ[cur - 1] && !isExt[cur - 1]) { isExt[cur - 1] = 1; bfsQ[qT++] = cur - 1; }
        if (c + 1 < gwM && !occ[cur + 1] && !isExt[cur + 1]) { isExt[cur + 1] = 1; bfsQ[qT++] = cur + 1; }
        if (r > 0 && !occ[cur - gwM] && !isExt[cur - gwM]) { isExt[cur - gwM] = 1; bfsQ[qT++] = cur - gwM; }
        if (r + 1 < ghM && !occ[cur + gwM] && !isExt[cur + gwM]) { isExt[cur + gwM] = 1; bfsQ[qT++] = cur + gwM; }
      }

      // Trace CCW boundary loop of filled = (isExt === 0)
      const gwV = gwM + 1;
      const outEdges = new Map();
      const addDirEdge = (c1, r1, c2, r2) => {
        const k1 = r1 * gwV + c1;
        let list = outEdges.get(k1);
        if (!list) { list = []; outEdges.set(k1, list); }
        list.push({ c2, r2, used: false });
      };

      for (let r = 1; r < ghM - 1; r++) {
        const ro = r * gwM;
        for (let c = 1; c < gwM - 1; c++) {
          if (isExt[ro + c] !== 0) continue;
          if (isExt[(r - 1) * gwM + c] === 1) addDirEdge(c, r, c + 1, r);
          if (isExt[ro + c + 1] === 1) addDirEdge(c + 1, r, c + 1, r + 1);
          if (isExt[(r + 1) * gwM + c] === 1) addDirEdge(c + 1, r + 1, c, r + 1);
          if (isExt[ro + c - 1] === 1) addDirEdge(c, r + 1, c, r);
        }
      }

      let bestLoopUtm = [];
      for (const [startKey, edges] of outEdges.entries()) {
        for (const firstE of edges) {
          if (firstE.used) continue;
          firstE.used = true;
          const sc = startKey % gwV, sr = Math.floor(startKey / gwV);
          const loop = [[mMinX + sc * gStep, mMinY + sr * gStep]];
          let pc = sc, pr = sr, cc = firstE.c2, cr = firstE.r2;
          let guard = 0;
          while ((cc !== sc || cr !== sr) && guard++ < 20000) {
            loop.push([mMinX + cc * gStep, mMinY + cr * gStep]);
            const cand = outEdges.get(cr * gwV + cc);
            if (!cand) break;
            const dx = cc - pc, dy = cr - pr;
            // Prefer left turn (-dy, dx) at degree-4 saddle vertices to guarantee strictly simple Jordan loop
            const ldx = -dy, ldy = dx;
            let chosen = null;
            for (const ce of cand) {
              if (!ce.used && (ce.c2 - cc === ldx) && (ce.r2 - cr === ldy)) { chosen = ce; break; }
            }
            if (!chosen) {
              for (const ce of cand) {
                if (!ce.used) { chosen = ce; break; }
              }
            }
            if (!chosen) break;
            chosen.used = true;
            pc = cc; pr = cr; cc = chosen.c2; cr = chosen.r2;
          }
          if (loop.length > bestLoopUtm.length) bestLoopUtm = loop;
        }
      }

      // 2-pass midpoint smoothing removes 4m grid stair-steps before 6.2m RDP -> ~50 ultra-clean vertices!
      let smoothedLoop = bestLoopUtm;
      for (let pass = 0; pass < 2 && smoothedLoop.length > 8; pass++) {
        const nxt = new Array(smoothedLoop.length);
        for (let i = 0; i < smoothedLoop.length; i++) {
          const a = smoothedLoop[i], b = smoothedLoop[(i + 1) % smoothedLoop.length];
          nxt[i] = [0.5 * (a[0] + b[0]), 0.5 * (a[1] + b[1])];
        }
        smoothedLoop = nxt;
      }
      const simpLoopUtm = simplifyClosedLoop(smoothedLoop, 6.2);
      const corridorMasksGcj = [];
      const exteriorMasksGcj = [];

      if (simpLoopUtm.length >= 4) {
        const gcjRing = simpLoopUtm.map(pt => utm51NToGcj02(pt[0], pt[1]));
        gcjRing.push([gcjRing[0][0], gcjRing[0][1]]);
        corridorMasksGcj.push(gcjRing);

        // Exact North/South global extremum split of SHANGHAI_OUTER_BOX \ simpLoopUtm
        // Guarantees 0.00 m² overlap with corridor AND 56m seamless overlap outside corridor!
        let iS = 0, iN = 0;
        for (let i = 1; i < simpLoopUtm.length; i++) {
          if (simpLoopUtm[i][1] < simpLoopUtm[iS][1]) iS = i;
          if (simpLoopUtm[i][1] > simpLoopUtm[iN][1]) iN = i;
        }
        const [X0, Y0, X1, Y1] = this.shOuterBoxUtm;
        const xS = simpLoopUtm[iS][0], yS = simpLoopUtm[iS][1];
        const xN = simpLoopUtm[iN][0], yN = simpLoopUtm[iN][1];

        // CCW loop: iS -> iS+1 -> ... -> iN is East boundary; iN -> iN+1 -> ... -> iS is West boundary
        const eastChain = [];
        for (let i = iN; ; i = (i - 1 + simpLoopUtm.length) % simpLoopUtm.length) {
          eastChain.push(simpLoopUtm[i]);
          if (i === iS) break;
        }
        const westChain = [];
        for (let i = iS; ; i = (i - 1 + simpLoopUtm.length) % simpLoopUtm.length) {
          westChain.push(simpLoopUtm[i]);
          if (i === iN) break;
        }

        const ov = 28.0;
        const westUtm = [
          [X0, Y0],
          [xS + ov, Y0],
          [xS + ov, yS - 2.5],
          [xS, yS - 2.5],
          ...westChain,
          [xN, yN + 2.5],
          [xN + ov, yN + 2.5],
          [xN + ov, Y1],
          [X0, Y1]
        ];
        const eastUtm = [
          [xS - ov, Y0],
          [X1, Y0],
          [X1, Y1],
          [xN - ov, Y1],
          [xN - ov, yN + 2.5],
          [xN, yN + 2.5],
          ...eastChain,
          [xS, yS - 2.5],
          [xS - ov, yS - 2.5]
        ];

        const wGcj = westUtm.map(pt => utm51NToGcj02(pt[0], pt[1]));
        wGcj.push([wGcj[0][0], wGcj[0][1]]);
        const eGcj = eastUtm.map(pt => utm51NToGcj02(pt[0], pt[1]));
        eGcj.push([eGcj[0][0], eGcj[0][1]]);
        exteriorMasksGcj.push(wGcj, eGcj);
      }

      // 3. Real-time 2.5D ground shadow polygons for selected corridor buildings
      const shadFeats = [];
      if (solar.is_daylight && selectedB.length > 0) {
        const scratch = new Float64Array(512);
        for (let i = 0; i < selectedB.length; i++) {
          const b = selectedB[i];
          const h = this.bHeight[b];
          if (h < 10.5 || h * solar.shadow_length_factor < 4.0) continue;
          const dx = h * solar.dx_per_meter, dy = h * solar.dy_per_meter;
          const s0 = this.bShadOffsets[b], s1 = this.bShadOffsets[b + 1];
          const m = s1 - s0;
          const buf = m * 4 <= scratch.length ? scratch : new Float64Array(m * 4);
          for (let k = 0; k < m; k++) {
            const x = this.bShadUtm[2 * (s0 + k)], y = this.bShadUtm[2 * (s0 + k) + 1];
            buf[2 * k] = x; buf[2 * k + 1] = y;
            buf[2 * (m + k)] = x + dx; buf[2 * (m + k) + 1] = y + dy;
          }
          const hull = convexHullFlat(buf, m * 2);
          const hn = hull.length >> 1;
          if (hn >= 3) {
            const ringG = new Array(hn + 1);
            for (let k = 0; k < hn; k++) ringG[k] = utm51NToGcj02(hull[2 * k], hull[2 * k + 1]);
            ringG[hn] = [ringG[0][0], ringG[0][1]];
            shadFeats.push({
              type: 'Feature',
              properties: { h: Math.round(h * 10) / 10 },
              geometry: { type: 'Polygon', coordinates: [ringG] }
            });
          }
        }
      }

      // 4. Active open POIs within 66m of planned routes
      const poiRad2 = 66.0 * 66.0;
      const corridorPoiFeats = [];
      for (let p = 0; p < this.nPois; p++) {
        if (activePoiMask && !activePoiMask[p]) continue;
        const px = this.poiX[p], py = this.poiY[p];
        if (px < minX - 67.0 || px > maxX + 67.0 || py < minY - 67.0 || py > maxY + 67.0) continue;
        if (minRouteDist2(px, py) <= poiRad2) {
          corridorPoiFeats.push(this.getPoiFeature(p));
        }
      }

      return {
        corridor_bldg_count: corridorBldgFeats.length,
        corridor_poi_count: corridorPoiFeats.length,
        corridor_masks: corridorMasksGcj,
        exterior_masks: exteriorMasksGcj,
        corridor_buildings: { type: 'FeatureCollection', features: corridorBldgFeats },
        corridor_shadows: { type: 'FeatureCollection', features: shadFeats },
        corridor_pois: { type: 'FeatureCollection', features: corridorPoiFeats }
      };
    }

    // -----------------------------------------------------------------------
    // API Replacement 3: /api/route
    // -----------------------------------------------------------------------
    computeRoute(origGcjLon, origGcjLat, destGcjLon, destGcjLat, hourLocal, dateStr, mode = 'day_cool', intensity = 1.0) {
      const st = this.getDynamicState(hourLocal, dateStr);
      const origSnap = this.snapGcjLonLat(origGcjLon, origGcjLat);
      const destSnap = this.snapGcjLonLat(destGcjLon, destGcjLat);

      const activePoiIdx = [];
      for (let p = 0; p < this.nPois; p++) {
        if (st.active_poi_mask[p]) activePoiIdx.push(p);
      }

      let configs;
      if (mode === 'day_cool') {
        configs = [
          ['shortest', '最短距离路线', 0.0, 0.0],
          ['balanced', '均衡清凉推荐', 1.35 * intensity, 0.0],
          ['optimal', '极致林荫遮阴', 5.20 * intensity, 0.0]
        ];
      } else if (mode === 'night_safe') {
        configs = [
          ['shortest', '最短距离路线', 0.0, 0.0],
          ['balanced', '均衡明亮推荐', 0.0, 1.40 * intensity],
          ['optimal', '极致安全守望', 0.0, 6.20 * intensity]
        ];
      } else {
        configs = [
          ['shortest', '最短距离路线', 0.0, 0.0],
          ['balanced', '均衡舒适路线', 1.20 * intensity, 1.20 * intensity],
          ['optimal', '高舒适安全路线', 3.20 * intensity, 3.20 * intensity]
        ];
      }

      const sameEdgeSet = (a, bSet) => {
        if (a.length !== bSet.size) return false;
        for (let i = 0; i < a.length; i++) if (!bSet.has(a[i])) return false;
        return true;
      };

      const routes = [];
      let prevSet = new Set();
      for (const [key, label, a, b] of configs) {
        const w = this._buildEdgeWeights(mode, st.total_shade, st.safety_index, a, b);
        let { nodes, eids } = this._solveSingleAStar(origSnap.node_id, destSnap.node_id, w);
        let summary = this._summarizePath(key, label, nodes, eids, st.total_shade, st.bldg_shade, st.safety_index, activePoiIdx);

        if (routes.length > 0 && eids.length > 4 && sameEdgeSet(eids, prevSet)) {
          const wAlt = new Float64Array(w);
          const pad = Math.max(1, Math.floor(eids.length / 6));
          for (let i = pad; i < eids.length - pad; i++) wAlt[eids[i]] *= 1.18;
          const alt = this._solveSingleAStar(origSnap.node_id, destSnap.node_id, wAlt);
          if (!sameEdgeSet(alt.eids, prevSet)) {
            const sum2 = this._summarizePath(key, label, alt.nodes, alt.eids, st.total_shade, st.bldg_shade, st.safety_index, activePoiIdx);
            const prevR = routes[routes.length - 1];
            const ok = (
              (mode === 'day_cool' && sum2.mean_shade_pct >= prevR.mean_shade_pct - 1.5 && sum2.total_length_m <= routes[0].total_length_m * 1.25) ||
              (mode === 'night_safe' && (sum2.mean_safety_pct >= prevR.mean_safety_pct - 0.8 || sum2.active_pois_along > prevR.active_pois_along) && sum2.total_length_m <= routes[0].total_length_m * 1.25)
            );
            if (ok) {
              eids = alt.eids;
              summary = sum2;
            }
          }
        }
        prevSet = new Set(eids);
        routes.push(summary);
      }

      const base = routes[0];
      const baseLen = Math.max(1.0, base.total_length_m);
      for (const r of routes) {
        const extra = r.total_length_m - base.total_length_m;
        r.extra_length_m = Math.round(extra * 10) / 10;
        r.detour_pct = Math.round((extra / baseLen) * 1000) / 10;
        r.sun_reduction_pct = base.sun_exposed_m > 1.0
          ? Math.round(((base.sun_exposed_m - r.sun_exposed_m) / base.sun_exposed_m) * 1000) / 10
          : 0.0;
        r.dark_reduction_pct = base.dark_alley_m > 1.0
          ? Math.round(((base.dark_alley_m - r.dark_alley_m) / base.dark_alley_m) * 1000) / 10
          : 0.0;
        r.shade_gain_pts = Math.round((r.mean_shade_pct - base.mean_shade_pct) * 10) / 10;
        r.safety_gain_pts = Math.round((r.mean_safety_pct - base.mean_safety_pct) * 10) / 10;
      }

      const corridor = this._buildCorridorBundle(routes, st.solar, st.active_poi_mask);
      for (const r of routes) delete r._nodes;

      return {
        origin: origSnap,
        destination: destSnap,
        mode,
        routes,
        solar: st.solar,
        hour: hourLocal,
        kpi: {
          mean_shade_pct: st.mean_shade_pct,
          mean_phys_lux_pct: st.mean_phys_lux_pct,
          dim_segment_pct: st.dim_segment_pct,
          active_poi_count: st.active_poi_count
        },
        corridor
      };
    }

    // -----------------------------------------------------------------------
    // Core Operator E: ESDA Moran's I, Getis-Ord Gi*, LISA & Governance Sandbox
    // -----------------------------------------------------------------------
    _ensureEsdaWeights() {
      if (this._esdaWeights) return this._esdaWeights;
      const N = this.nEdges;
      const band = 95.0, band2 = band * band;

      let minX = Infinity, minY = Infinity, maxX = -Infinity, maxY = -Infinity;
      for (let i = 0; i < N; i++) {
        if (this.edgeMidX[i] < minX) minX = this.edgeMidX[i];
        if (this.edgeMidY[i] < minY) minY = this.edgeMidY[i];
        if (this.edgeMidX[i] > maxX) maxX = this.edgeMidX[i];
        if (this.edgeMidY[i] > maxY) maxY = this.edgeMidY[i];
      }
      const gw = Math.max(1, Math.ceil((maxX - minX) / band) + 1);
      const gh = Math.max(1, Math.ceil((maxY - minY) / band) + 1);
      const grid = Array.from({ length: gw * gh }, () => []);
      for (let i = 0; i < N; i++) {
        const cx = Math.floor((this.edgeMidX[i] - minX) / band);
        const cy = Math.floor((this.edgeMidY[i] - minY) / band);
        grid[cy * gw + cx].push(i);
      }

      const adj = Array.from({ length: N }, () => []);
      for (let i = 0; i < N; i++) {
        const mx = this.edgeMidX[i], my = this.edgeMidY[i];
        const cx = Math.floor((mx - minX) / band), cy = Math.floor((my - minY) / band);
        for (let r = Math.max(0, cy - 1); r <= Math.min(gh - 1, cy + 1); r++) {
          for (let c = Math.max(0, cx - 1); c <= Math.min(gw - 1, cx + 1); c++) {
            const bkt = grid[r * gw + c];
            for (let k = 0; k < bkt.length; k++) {
              const j = bkt[k];
              if (j <= i) continue;
              const dx = this.edgeMidX[j] - mx, dy = this.edgeMidY[j] - my;
              if (dx * dx + dy * dy <= band2) {
                adj[i].push(j);
                adj[j].push(i);
              }
            }
          }
        }
      }

      // Connect any isolated segment to 2 nearest neighbors
      for (let i = 0; i < N; i++) {
        if (adj[i].length === 0) {
          let b1 = -1, b2 = -1, d1 = Infinity, d2 = Infinity;
          for (let j = 0; j < N; j++) {
            if (i === j) continue;
            const dx = this.edgeMidX[j] - this.edgeMidX[i], dy = this.edgeMidY[j] - this.edgeMidY[i];
            const dd = dx * dx + dy * dy;
            if (dd < d1) { d2 = d1; b2 = b1; d1 = dd; b1 = j; }
            else if (dd < d2) { d2 = dd; b2 = j; }
          }
          if (b1 >= 0) { adj[i].push(b1); adj[b1].push(i); }
          if (b2 >= 0) { adj[i].push(b2); adj[b2].push(i); }
        }
      }

      const offsets = new Int32Array(N + 1);
      const deg = new Float64Array(N);
      for (let i = 0; i < N; i++) {
        const uniq = Array.from(new Set(adj[i]));
        adj[i] = uniq;
        deg[i] = uniq.length;
        offsets[i + 1] = offsets[i] + uniq.length;
      }
      const cols = new Int32Array(offsets[N]);
      const colSums = new Float64Array(N);
      let S1_acc = 0.0;
      for (let i = 0; i < N; i++) {
        const list = adj[i];
        const wi = 1.0 / Math.max(1.0, deg[i]);
        const base = offsets[i];
        for (let k = 0; k < list.length; k++) {
          const j = list[k];
          cols[base + k] = j;
          colSums[j] += wi;
          const wj = 1.0 / Math.max(1.0, deg[j]);
          S1_acc += (wi + wj) * (wi + wj);
        }
      }
      const S1 = 0.5 * S1_acc;
      let S2 = 0.0;
      for (let i = 0; i < N; i++) {
        const rc = 1.0 + colSums[i];
        S2 += rc * rc;
      }

      this._esdaWeights = { offsets, cols, deg, S1, S2 };
      return this._esdaWeights;
    }

    _computeGlobalMoran(x) {
      const W = this._ensureEsdaWeights();
      const N = this.nEdges;
      let sum = 0.0;
      for (let i = 0; i < N; i++) sum += x[i];
      const mean = sum / N;

      const z = new Float64Array(N);
      let denom = 0.0, z4Sum = 0.0;
      for (let i = 0; i < N; i++) {
        const zi = x[i] - mean;
        z[i] = zi;
        const z2 = zi * zi;
        denom += z2;
        z4Sum += z2 * z2;
      }
      if (denom < 1e-12) return { moran_i: 0, expected_i: 0, z_score: 0, p_value: 1.0 };

      let zWz = 0.0;
      for (let i = 0; i < N; i++) {
        const s0 = W.offsets[i], s1 = W.offsets[i + 1];
        let lag = 0.0;
        for (let k = s0; k < s1; k++) lag += z[W.cols[k]];
        lag /= Math.max(1.0, W.deg[i]);
        zWz += z[i] * lag;
      }
      const S0 = N;
      const I = (N / S0) * (zWz / denom);
      const EI = -1.0 / (N - 1);
      const sSq = S0 * S0;
      const b2 = (z4Sum / N) / Math.pow(denom / N, 2);
      const varI = (
        N * ((N * N - 3 * N + 3) * W.S1 - N * W.S2 + 3 * sSq) -
        b2 * ((N * N - N) * W.S1 - 2 * N * W.S2 + 6 * sSq)
      ) / ((N - 1) * (N - 2) * (N - 3) * sSq) - EI * EI;
      const sd = Math.max(Math.sqrt(Math.max(varI, 1e-10)), 1e-6);
      const zScore = (I - EI) / sd;
      return {
        moran_i: Math.round(I * 10000) / 10000,
        expected_i: Math.round(EI * 100000) / 100000,
        z_score: Math.round(zScore * 100) / 100,
        p_value: Math.round(normalTwoTailedP(Math.abs(zScore)) * 1e6) / 1e6
      };
    }

    _computeGiStar(x) {
      const W = this._ensureEsdaWeights();
      const N = this.nEdges;
      let sum = 0.0, sum2 = 0.0;
      for (let i = 0; i < N; i++) {
        sum += x[i];
        sum2 += x[i] * x[i];
      }
      const xBar = sum / N;
      const S = Math.sqrt(Math.max(0.0, sum2 / N - xBar * xBar));
      const gi = new Float64Array(N);
      if (S < 1e-12) return gi;

      for (let i = 0; i < N; i++) {
        const s0 = W.offsets[i], s1 = W.offsets[i + 1];
        let wx = x[i]; // self-weight w_ii = 1.0
        for (let k = s0; k < s1; k++) wx += x[W.cols[k]];
        const wSum = W.deg[i] + 1.0;
        const rad = Math.max((N * wSum - wSum * wSum) / (N - 1.0), 1e-10);
        gi[i] = (wx - xBar * wSum) / (S * Math.sqrt(rad));
      }
      return gi;
    }

    _computeLocalLisa(x, nPerm = 99) {
      const W = this._ensureEsdaWeights();
      const N = this.nEdges;
      let sum = 0.0;
      for (let i = 0; i < N; i++) sum += x[i];
      const mean = sum / N;
      const zStd = new Float64Array(N);
      let m2 = 0.0;
      for (let i = 0; i < N; i++) {
        const d = x[i] - mean;
        zStd[i] = d;
        m2 += d * d;
      }
      m2 /= N;
      if (m2 < 1e-12) return { labels: new Array(N).fill('NS'), counts: { NS: N } };
      const sd = Math.sqrt(m2);
      for (let i = 0; i < N; i++) zStd[i] /= sd;

      const lagObs = new Float64Array(N);
      const absLocalI = new Float64Array(N);
      for (let i = 0; i < N; i++) {
        const s0 = W.offsets[i], s1 = W.offsets[i + 1];
        let s = 0.0;
        for (let k = s0; k < s1; k++) s += zStd[W.cols[k]];
        lagObs[i] = s / Math.max(1.0, W.deg[i]);
        absLocalI[i] = Math.abs(zStd[i] * lagObs[i]);
      }

      // Deterministic PRNG (Mulberry32 seed=42) for conditional permutation test
      let seed = 42;
      const rand = () => {
        seed |= 0; seed = (seed + 0x6D2B79F5) | 0;
        let t = Math.imul(seed ^ (seed >>> 15), 1 | seed);
        t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
        return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
      };

      const exceed = new Uint16Array(N);
      const perm = new Float64Array(zStd);
      for (let p = 0; p < nPerm; p++) {
        for (let i = N - 1; i > 0; i--) {
          const j = Math.floor(rand() * (i + 1));
          const tmp = perm[i]; perm[i] = perm[j]; perm[j] = tmp;
        }
        for (let i = 0; i < N; i++) {
          const s0 = W.offsets[i], s1 = W.offsets[i + 1];
          let s = 0.0;
          for (let k = s0; k < s1; k++) s += perm[W.cols[k]];
          const pLag = s / Math.max(1.0, W.deg[i]);
          if (Math.abs(zStd[i] * pLag) >= absLocalI[i]) exceed[i]++;
        }
      }

      const labels = new Array(N);
      const counts = {};
      for (let i = 0; i < N; i++) {
        const pVal = (exceed[i] + 1.0) / (nPerm + 1.0);
        let lbl;
        if (pVal > 0.05) lbl = 'NS';
        else if (zStd[i] >= 0 && lagObs[i] >= 0) lbl = 'HH';
        else if (zStd[i] < 0 && lagObs[i] < 0) lbl = 'LL';
        else if (zStd[i] >= 0 && lagObs[i] < 0) lbl = 'HL';
        else lbl = 'LH';
        labels[i] = lbl;
        counts[lbl] = (counts[lbl] || 0) + 1;
      }
      return { labels, counts };
    }

    getDiagnostics(diagType = 'sun_exposure', hourLocal = 13.5, dateStr = '2026-07-15', interveneStreets = []) {
      const qHour = Math.round(hourLocal * 2) / 2.0;
      const dInfo = parseDayOfYear(dateStr);
      const baseKey = `${diagType}|${dInfo.dateStr}|${qHour}`;

      if (!this._diagCache.has(baseKey)) {
        const st = this.getDynamicState(qHour, dInfo.dateStr);
        const vals = new Float64Array(this.nEdges);
        if (diagType === 'sun_exposure') {
          for (let i = 0; i < this.nEdges; i++) vals[i] = 1.0 - st.total_shade[i];
        } else {
          vals.set(st.safety_index);
        }

        const gMoran = this._computeGlobalMoran(vals);
        const giZ = this._computeGiStar(vals);
        const lisa = this._computeLocalLisa(vals, 99);

        const stT = this.tables.streets;
        const hwT = this.tables.hw;
        const buckets = new Map();
        let hot95 = 0, cold95 = 0;

        for (let i = 0; i < this.nEdges; i++) {
          const z = giZ[i], v = vals[i];
          if (z >= 1.96) hot95++;
          if (z <= -1.96) cold95++;
          const nm = stT[this.edgeStreetId[i]] || '街区道路';
          if (nm === '街区道路' || nm === '里弄支巷' || nm.includes('停车场')) continue;
          const isProb = diagType === 'sun_exposure' ? (z >= 1.96 && v >= 0.45) : (z <= -1.96 && v < 0.45);
          if (isProb) {
            let b = buckets.get(nm);
            if (!b) { b = { len: 0, zSum: 0, vSum: 0, cnt: 0, hw: '' }; buckets.set(nm, b); }
            const sl = this.edgeLen[i];
            b.len += sl;
            b.zSum += z * sl;
            b.vSum += v * sl;
            b.cnt++;
            b.hw = hwT[this.edgeHwId[i]] || 'residential';
          }
        }

        const prio = [];
        for (const [nm, b] of buckets.entries()) {
          if (b.len >= 45.0) {
            prio.push({
              street_name: nm,
              highway_type: b.hw,
              affected_length_m: Math.round(b.len * 10) / 10,
              segment_count: b.cnt,
              mean_gi_z: Math.round((b.zSum / b.len) * 100) / 100,
              mean_metric: Math.round((b.vSum / b.len) * 1000) / 1000,
              recommendation: diagType === 'sun_exposure'
                ? '建议增设街道骑楼遮阳挑檐或加密悬铃木行道树补植'
                : '建议加密CJJ45高显指智慧路灯并增设夜间治安联防灯箱'
            });
          }
        }
        prio.sort((a, b) => diagType === 'sun_exposure' ? (b.mean_gi_z - a.mean_gi_z) : (a.mean_gi_z - b.mean_gi_z));

        this._diagCache.set(baseKey, {
          diag_type: diagType,
          hour_local: qHour,
          global_moran: gMoran,
          summary_counts: {
            lisa_clusters: lisa.counts,
            gi_hotspot_95_segments: hot95,
            gi_coldspot_95_segments: cold95,
            total_segments: this.nEdges
          },
          priority_interventions: prio.slice(0, 10),
          edge_gi_z: Array.from(giZ, v => Math.round(v * 100) / 100),
          edge_lisa: lisa.labels,
          renewal_effect: null
        });
      }

      const baseOut = this._diagCache.get(baseKey);
      const cleanStreets = Array.from(new Set((interveneStreets || []).map(s => (s || '').trim()).filter(Boolean))).sort();
      if (cleanStreets.length === 0) return baseOut;

      // Micro-renewal corridor governance simulation (street + 42m adjacent sidewalk sub-segments)
      const targetSet = new Set(cleanStreets);
      const stT = this.tables.streets;
      const namedMask = new Uint8Array(this.nEdges);
      const targetPtsX = [], targetPtsY = [];
      let intervenedLen = 0.0;

      for (let i = 0; i < this.nEdges; i++) {
        const nm = stT[this.edgeStreetId[i]] || '';
        if (targetSet.has(nm)) {
          namedMask[i] = 1;
          targetPtsX.push(this.edgeMidX[i]);
          targetPtsY.push(this.edgeMidY[i]);
          intervenedLen += this.edgeLen[i];
        }
      }
      if (targetPtsX.length === 0) return baseOut;

      const corridorMask = new Uint8Array(namedMask);
      const r42 = 42.0 * 42.0;
      let corridorLen = 0.0;
      for (let i = 0; i < this.nEdges; i++) {
        if (!corridorMask[i]) {
          const mx = this.edgeMidX[i], my = this.edgeMidY[i];
          for (let k = 0; k < targetPtsX.length; k++) {
            const dx = mx - targetPtsX[k], dy = my - targetPtsY[k];
            if (dx * dx + dy * dy <= r42) { corridorMask[i] = 1; break; }
          }
        }
        if (corridorMask[i]) corridorLen += this.edgeLen[i];
      }

      const st = this.getDynamicState(qHour, dInfo.dateStr);
      const modVals = new Float64Array(this.nEdges);
      let beforeProb;
      if (diagType === 'sun_exposure') {
        for (let i = 0; i < this.nEdges; i++) {
          const sh = corridorMask[i] ? Math.max(st.total_shade[i], 0.88) : st.total_shade[i];
          modVals[i] = 1.0 - sh;
        }
        beforeProb = baseOut.summary_counts.gi_hotspot_95_segments;
      } else {
        for (let i = 0; i < this.nEdges; i++) {
          modVals[i] = corridorMask[i] ? Math.max(st.safety_index[i], 0.88) : st.safety_index[i];
        }
        beforeProb = baseOut.summary_counts.gi_coldspot_95_segments;
      }

      const simGi = this._computeGiStar(modVals);
      const simMoran = this._computeGlobalMoran(modVals);
      let simHot = 0, simCold = 0;
      for (let i = 0; i < this.nEdges; i++) {
        if (simGi[i] >= 1.96) simHot++;
        if (simGi[i] <= -1.96) simCold++;
      }
      const afterProb = diagType === 'sun_exposure' ? simHot : simCold;

      let zBeforeSum = 0.0, zAfterSum = 0.0, nNamed = 0;
      const streetAfterSums = new Map();
      for (let i = 0; i < this.nEdges; i++) {
        if (namedMask[i]) {
          zBeforeSum += baseOut.edge_gi_z[i];
          zAfterSum += simGi[i];
          nNamed++;
          const nm = stT[this.edgeStreetId[i]];
          const cur = streetAfterSums.get(nm) || { s: 0, c: 0 };
          cur.s += simGi[i]; cur.c++;
          streetAfterSums.set(nm, cur);
        }
      }

      const enriched = baseOut.priority_interventions.map(it => {
        const stStat = streetAfterSums.get(it.street_name);
        return Object.assign({}, it, {
          intervened: targetSet.has(it.street_name),
          after_gi_z: stStat ? Math.round((stStat.s / stStat.c) * 100) / 100 : it.mean_gi_z
        });
      });

      return {
        diag_type: diagType,
        hour_local: qHour,
        global_moran: simMoran,
        summary_counts: Object.assign({}, baseOut.summary_counts, {
          gi_hotspot_95_segments: simHot,
          gi_coldspot_95_segments: simCold
        }),
        priority_interventions: enriched,
        edge_gi_z: Array.from(simGi, v => Math.round(v * 100) / 100),
        edge_lisa: baseOut.edge_lisa,
        renewal_effect: {
          streets: cleanStreets,
          intervened_length_m: Math.round(intervenedLen * 10) / 10,
          corridor_length_m: Math.round(corridorLen * 10) / 10,
          before_problem_segments: beforeProb,
          after_problem_segments: afterProb,
          reduced_segments: Math.max(0, beforeProb - afterProb),
          mean_z_before: Math.round((zBeforeSum / Math.max(1, nNamed)) * 100) / 100,
          mean_z_after: Math.round((zAfterSum / Math.max(1, nNamed)) * 100) / 100
        }
      };
    }
  }

  global.ShanghaiSpatialEngine = ShanghaiSpatialEngine;
})(typeof window !== 'undefined' ? window : globalThis);
