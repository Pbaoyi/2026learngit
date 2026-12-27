// The basemap stores water polygons as rings, including holes for islands.
// Only test straight, unmapped links. A mapped road may be a bridge or tunnel.
const band = lat => Math.floor(lat * 100);

function intersects(rings, x, y, u, v) {
  let inside = false;
  const dx = u - x, dy = v - y;
  for (const ring of rings) {
    for (let i = 0, j = ring.length - 1; i < ring.length; j = i++) {
      const [a, b] = ring[j], [c, d] = ring[i];
      if ((b > y) !== (d > y) && x < a + (c - a) * (y - b) / (d - b)) inside = !inside;
      // Solve P + t*(Q-P) = A + s*(B-A). Checking every edge also
      // catches a narrow channel between two dry endpoints.
      const det = dx * (d - b) - dy * (c - a);
      if (!det) continue;
      const t = ((a - x) * (d - b) - (b - y) * (c - a)) / det;
      if (t <= 0 || t >= 1) continue;
      const s = ((a - x) * dy - (b - y) * dx) / det;
      if (s >= 0 && s <= 1) return true;
    }
  }
  return inside;
}

export class WaterIndex {
  constructor(polygons) {
    this.bands = new Map();
    for (const rings of polygons) {
      let west = Infinity, south = Infinity, east = -Infinity, north = -Infinity;
      for (const ring of rings) for (const [x, y] of ring) {
        west = Math.min(west, x);
        east = Math.max(east, x);
        south = Math.min(south, y);
        north = Math.max(north, y);
      }
      const area = { rings, west, east, south, north };
      for (let i = band(south); i <= band(north); i++) {
        if (!this.bands.has(i)) this.bands.set(i, []);
        this.bands.get(i).push(area);
      }
    }
  }

  blocks({ lon: x, lat: y }, u = x, v = y) {
    const south = Math.min(y, v), north = Math.max(y, v);
    const west = Math.min(x, u), east = Math.max(x, u);
    const first = band(south);
    for (let i = first; i <= band(north); i++) {
      for (const area of this.bands.get(i) ?? []) {
        if (area.south > north || area.north < south || area.west > east || area.east < west) continue;
        if (i > first && band(area.south) < i) continue;
        if (intersects(area.rings, x, y, u, v)) return true;
      }
    }
    return false;
  }
}
