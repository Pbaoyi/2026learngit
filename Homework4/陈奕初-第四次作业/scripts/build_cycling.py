"""Build an OSM cycle graph strictly inside the supplied HelloBike polygons."""

from pathlib import Path
import json
import sqlite3
import struct

import numpy as np
import shapely

from build_walking import BACKWARD, FORWARD, blocks, build_graph, deltas, fields, groups, read_points, strings, tags_of

ROOT = Path(__file__).resolve().parents[1]
COVERAGE = ROOT / 'Shanghai_bike_data' / 'Shanghai_HelloBike_Coverage.gpkg'
DATA = ROOT / 'data'
BIKE_LIMITED = {b'no', b'private', b'customers', b'agricultural', b'forestry', b'use_sidepath', b'dismount'}
BIKE_ALLOWED = {b'yes', b'designated', b'permissive', b'official'}
WAY_TYPES = set(b'cycleway living_street residential service unclassified tertiary secondary primary '
                b'tertiary_link secondary_link primary_link track path road footway'.split())
ONE_WAY = {b'yes', b'1', b'true'}

# Bounds use the OSM intersections, with a small margin for dual carriageways.
NO_RIDE = {
    '淮海中路': None,
    '南京西路': (121.43515, 121.44360),
    '北京西路': (121.44229, 121.45070),
    '陕西北路': (121.44735, 121.44878),
}

# Conservative planning areas around the specified attractions. Operator geofences can be finer.
NO_PARKING = [
    ['外滩', 121.4815, 31.2307, 121.4935, 31.2485],
    ['人民广场', 121.4652, 31.2234, 121.4813, 31.2371],
    ['豫园、城隍庙', 121.4827, 31.2205, 121.4950, 31.2325],
    ['新天地', 121.4708, 31.2128, 121.4822, 31.2247],
    ['田子坊', 121.4654, 31.2044, 121.4750, 31.2145],
]


def coverage():
    with sqlite3.connect(COVERAGE.resolve().as_uri() + '?mode=ro', uri=True) as source:
        polygons = []
        for (raw,) in source.execute("SELECT geom FROM coverage_estimated WHERE mode='bicycle'"):
            if raw[:2] != b'GP':
                raise ValueError('Invalid GeoPackage geometry')
            envelope = (raw[3] >> 1) & 7
            endian = '<' if raw[3] & 1 else '>'
            typ = struct.unpack_from(endian + 'i', raw, 4)[0]
            if typ != 4326 or envelope > 4:
                raise ValueError('Expected WGS84 coverage polygons')
            polygons.append(shapely.make_valid(shapely.from_wkb(raw[8 + [0, 32, 48, 48, 64][envelope]:])))
    if not polygons:
        raise ValueError('No bicycle coverage polygons found')
    return shapely.union_all(polygons)


def bicycle_flags(tags):
    road = tags.get(b'highway')
    bike = tags.get(b'bicycle')
    if road not in WAY_TYPES or bike in BIKE_LIMITED or (tags.get(b'access') in BIKE_LIMITED and bike not in BIKE_ALLOWED):
        return 0
    if road in {b'path', b'footway'} and bike not in BIKE_ALLOWED:
        return 0
    direction = tags.get(b'oneway:bicycle', tags.get(b'oneway'))
    if b'oneway:bicycle' not in tags:
        if any(tags.get(key, b'').startswith(b'opposite') for key in (b'cycleway', b'cycleway:left', b'cycleway:right')):
            direction = b'no'
        if not direction and tags.get(b'junction') == b'roundabout':
            direction = b'yes'
    return (FORWARD if direction != b'-1' else 0) | (BACKWARD if direction not in ONE_WAY else 0)


def cycle_ways():
    ways, blocked, ids = [], [], set()
    for block in blocks():
        records = [record for group in groups(block) for key, record in fields(group) if key == 3]
        if not records:
            continue
        table = strings(block)
        for raw in records:
            item = dict(fields(raw))
            if 8 not in item:
                continue
            tags = tags_of(item, table)
            names = {tags[k].decode('utf8', 'replace') for k in (b'name', b'name:zh', b'name:zh-Hans', b'alt_name') if k in tags}
            restricted = [bounds for name, bounds in NO_RIDE.items() if bounds and any(name in n for n in names)]
            fully_blocked = tags.get(b'highway') == b'pedestrian' or any('步行街' in name or '淮海中路' in name for name in names)
            flags = bicycle_flags(tags)
            if not flags and not fully_blocked and not restricted:
                continue
            refs = tuple(deltas(item[8]))
            if len(refs) >= 2:
                if fully_blocked or restricted:
                    blocked.append((refs, [] if fully_blocked else restricted))
                if flags and not fully_blocked:
                    ways.append((refs, flags, restricted))
                ids.update(refs)
    return ways, blocked, ids


def intersects_section(a, b, restricted):
    return any(min(a[0], b[0]) <= last * 1e7 and max(a[0], b[0]) >= first * 1e7 for first, last in restricted)


def inside_edges(ways, points, area, blocked):
    """Check each whole line against the polygon union, including holes."""
    shapely.prepare(area)
    block_xy = np.asarray([[points[a], points[b]] for refs, restricted in blocked for a, b in zip(refs, refs[1:])
                           if a in points and b in points and points[a] != points[b]
                           and (not restricted or intersects_section(points[a], points[b], restricted))], dtype=np.float64) / 1e7
    blocked_lines = shapely.linestrings(block_xy)
    road_index = shapely.STRtree(blocked_lines)
    scale = np.array([95100, 111120])
    batch = []

    def emit(rows):
        xy = np.asarray([[points[a], points[b]] for a, b, _ in rows], dtype=np.float64) / 1e7
        lines = shapely.linestrings(xy)
        inside = shapely.covers(area, lines)
        # OSM may map a parallel cycleway separately from its street without the street name.
        # Exclude close parallel geometry while allowing crossings of the restricted road.
        a, b = road_index.query(lines, predicate='dwithin', distance=.00010)
        if a.size:
            u = (xy[a, 1] - xy[a, 0]) * scale
            v = (block_xy[b, 1] - block_xy[b, 0]) * scale
            aligned = np.abs((u * v).sum(axis=1)) >= .88 * np.linalg.norm(u, axis=1) * np.linalg.norm(v, axis=1)
            centers = shapely.points(xy[a].mean(axis=1))
            close = shapely.distance(centers, blocked_lines[b]) <= .00010
            inside[a[aligned & close]] = False
        return [((a, b), flags) for (a, b, flags), keep in zip(rows, inside) if keep]

    for refs, flags, restricted in ways:
        for a, b in zip(refs, refs[1:]):
            if a not in points or b not in points or points[a] == points[b]:
                continue
            if intersects_section(points[a], points[b], restricted):
                continue
            batch.append((a, b, flags))
            if len(batch) >= 28000:
                yield from emit(batch)
                batch.clear()
    if batch:
        yield from emit(batch)


def main():
    area = coverage()
    ways, blocked, ids = cycle_ways()
    points, _ = read_points(ids)
    # A small inward tolerance keeps integer coordinates and inserted vertices within the source boundary.
    nodes, edges = build_graph(inside_edges(ways, points, area.buffer(-0.000001), blocked), points, DATA / 'cycling.bin.gz')
    (DATA / 'bike-policy.json').write_text(json.dumps({'noParking': NO_PARKING}, ensure_ascii=False), encoding='utf-8')
    print(f'{nodes} cycling vertices, {edges} adjacency records, {len(NO_PARKING)} no-parking planning areas')


if __name__ == '__main__':
    main()
