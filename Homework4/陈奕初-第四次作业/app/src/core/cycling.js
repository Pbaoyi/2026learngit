const DAY = 1440;
const RIDE_SPEED = 4.1;
const PICKUP_SECONDS = 75;
const RETURN_SECONDS = 45;

// 国办发明电〔2025〕7号，包括放假调休区间。周末仍按用户给定的周末价格。
const HOLIDAYS_2026 = [['01-01', '01-03'], ['02-15', '02-23'], ['04-04', '04-06'], ['05-01', '05-05'],
  ['06-19', '06-21'], ['09-25', '09-27'], ['10-01', '10-07']];

export function bikeFare(seconds, date, clock, dow) {
  const offset = Math.floor(clock / DAY);
  const stamp = Date.parse(date + 'T00:00:00Z');
  const day = (dow + offset % 7 + 7) % 7;
  const calendar = Number.isFinite(stamp) ? new Date(stamp + offset * 86400000).toISOString().slice(0, 10) : '';
  const knownCalendar = calendar.startsWith('2026-');
  const premium = day === 0 || day === 6 || knownCalendar
    && HOLIDAYS_2026.some(([a, b]) => calendar.slice(5) >= a && calendar.slice(5) <= b);
  const blocks = Math.max(0, Math.ceil(seconds / 900) - 1);
  const weekday = 1.5 + blocks;
  const weekend = Math.round((1.8 + blocks * 1.5) * 10) / 10;
  return premium ? [weekend, weekend] : knownCalendar ? [weekday, weekday] : [weekday, weekend];
}

export function parkingAllowed(point, noParking) {
  return !noParking.some(([, west, south, east, north]) =>
    point.lon >= west && point.lon <= east && point.lat >= south && point.lat <= north);
}

const point = ([lon, lat]) => ({ lon, lat });
const streetPoint = ({ lon, lat }) => ({ lon, lat });
const rideKey = (coord) => coord.map((n) => n.toFixed(5)).join(',');

export class BikeConnections {
  constructor(walking, cycling, policy) {
    this.walking = walking;
    this.cycling = cycling;
    this.noParking = policy.noParking;
    this.cache = new Map();
  }

  replace(leg, req) {
    if (!leg.osm || !['walk', 'transfer'].includes(leg.type) || leg.type === 'transfer' && !leg.street
      || leg.m <= 600 || leg.geom.length < 2) return null;
    // A bike path can be longer than the footpath yet still get there sooner.
    const limit = (leg.sec - PICKUP_SECONDS - RETURN_SECONDS) * RIDE_SPEED;
    if (limit <= 600) return null;
    // The unmapped part must remain on foot even if the street portion can be cycled.
    if (leg.snapFallback) {
      const { estimatedStartM: start, estimatedEndM: end } = leg;
      const speed = req.walkSpeed ?? 1.25;
      const link = (m, first) => ({ type: 'walk', kind: 'approach', m, sec: m / speed, snapM: m, snapFallback: true,
        estimatedStartM: first ? m : 0, estimatedEndM: first ? 0 : m,
        from: first ? leg.from : '路网接驳点', to: first ? '路网接驳点' : leg.to,
        geom: first ? leg.geom.slice(0, 2) : leg.geom.slice(-2) });
      const road = { ...leg, snapFallback: false, m: leg.m - start - end, sec: leg.sec - (start + end) / speed,
        from: start ? '路网接驳点' : leg.from, to: end ? '路网接驳点' : leg.to,
        geom: leg.geom.slice(start ? 1 : 0, end ? -1 : undefined) };
      const rides = this.replace(road, req);
      return rides && [...(start ? [link(start, true)] : []), ...rides, ...(end ? [link(end, false)] : [])];
    }
    return this.connection(leg.geom[0], leg.geom.at(-1), leg.from, leg.to, limit, leg.sec, req, leg.gate);
  }

  direct(from, to, minutes, req) {
    const limit = (minutes * 60 - PICKUP_SECONDS - RETURN_SECONDS) * RIDE_SPEED;
    if (limit <= 600 || req.accessibility) return null;
    return this.connection([from.lon, from.lat], [to.lon, to.lat], from.name, to.name, limit, minutes * 60, req);
  }

  connection(origin, destination, from, to, limit, seconds, req, gate) {
    const key = JSON.stringify([origin, destination, limit, req.walkSpeed, req.stairsPenalty]);
    if (!this.cache.has(key)) {
      if (this.cache.size >= 128) this.cache.delete(this.cache.keys().next().value);
      this.cache.set(key, this.find(point(origin), point(destination), limit, req));
    }
    const result = this.cache.get(key);
    if (!result || result.sec > seconds) return null;
    const { first, last, ride } = result;
    const [pickup, dropoff] = [ride.geom[0], ride.geom.at(-1)];
    return [
      ...(first.m > 1 ? [{ ...first, type: 'walk', kind: 'bike-pickup', from, to: '建议取车点' }] : []),
      { ...ride, type: 'bike', from: first.m > 1 ? '建议取车点' : from,
        to: last.m > 1 ? '建议还车点' : to, sec: ride.sec + PICKUP_SECONDS + RETURN_SECONDS,
        ridingSec: ride.sec, pickupKey: rideKey(pickup), dropoffKey: rideKey(dropoff), gate },
      ...(last.m > 1 ? [{ ...last, type: 'walk', kind: 'bike-return', from: '建议还车点', to, gate }] : []),
    ];
  }

  find(from, to, limit, req) {
    const legal = (p) => parkingAllowed(p, this.noParking);
    const sources = this.cycling.nearbyPoints(from, 300, 7, legal);
    const targets = this.cycling.nearbyPoints(to, 300, 7, legal);
    if (!sources.length || !targets.length) return null;
    const walking = { limit: 430, speed: req.walkSpeed, stairsPenalty: req.stairsPenalty };
    const starts = this.walking.path(from, sources.map(streetPoint), walking);
    const ends = this.walking.path(to, targets.map(streetPoint), { ...walking, reverse: true });
    if (!starts.size || !ends.size) return null;
    const reachable = [...ends.keys()];
    let best;
    for (const [source, first] of [...starts].sort((a, b) => a[1].sec - b[1].sec).slice(0, 4)) {
      const options = this.cycling.path(sources[source], reachable.map((i) => targets[i]),
        { limit, speed: RIDE_SPEED, preferDistance: true });
      for (const [key, ride] of options) {
        if (ride.m <= 600 || ride.m > limit) continue;
        const last = ends.get(reachable[key]);
        const sec = first.sec + ride.sec + last.sec + PICKUP_SECONDS + RETURN_SECONDS;
        if (!best || sec < best.sec) best = { first, last, ride, sec };
      }
    }
    return best ?? null;
  }
}
