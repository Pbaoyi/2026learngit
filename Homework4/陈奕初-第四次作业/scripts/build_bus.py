"""Build directed bus routes from local WGS84 Shapefiles and optional headways."""

from collections import defaultdict
import csv
import gzip
import json
import math
from pathlib import Path
import re

import shapefile

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / 'Shanghai_bus_data'
SHAPES = SOURCE / 'Shanghai_bus_shapefiles' / 'Shanghai'
OUTPUT = ROOT / 'data' / 'bus-network.json.gz'


def records(name):
    with shapefile.Reader(str(SHAPES / f'shanghai_bus_{name}'), encoding='utf-8') as reader:
        for item in reader.iterShapeRecords():
            yield item.record.as_dict(), item.shape


def clock(text):
    value = re.fullmatch(r'(\d{1,2}):?(\d{2})', str(text).strip())
    if value and int(value[1]) < 48 and int(value[2]) < 60:
        return int(value[1]) * 60 + int(value[2])
    return None


def price(value):
    text = str(value).strip()
    return float(text) if re.fullmatch(r'\d+(?:\.\d+)?', text) else None


def coord(pair):
    return [round(pair[0], 6), round(pair[1], 6)]


def gap(a, b):
    return math.hypot((a[0] - b[0]) * 95100, (a[1] - b[1]) * 111120)


def frequencies():
    index = defaultdict(list)
    path = SOURCE / 'headways.csv'
    if not path.is_file():
        return index
    with path.open(encoding='utf-8-sig', newline='') as source:
        for row in csv.DictReader(source):
            start, end = clock(row['start']), clock(row['end'])
            minutes = float(row['minutes'])
            days = row['days'].strip()
            key = (row.get('route_id') or row.get('route_cn') or '').strip()
            if not key or start is None or end is None or start == end or days not in {'all', 'weekday', 'weekend'} or not 0 < minutes <= 180:
                raise ValueError(f'Invalid headway row: {row}')
            index[key].append([days, start, end if end > start else end + 1440, minutes])
    return index


def main():
    timetable = {}
    for row, _ in records('routes'):
        kind = row['route_type']
        name = row['route_cn']
        if row['status'] != '1' or (kind not in {'普通公交', '旅游专线', '社区专车', '机场大巴'}
                                    and (kind or not re.search(r'路|公交|巴士|定班车', name))):
            continue
        previous = timetable.get(name)
        if previous and previous['start_time'] and previous['end_time']:
            continue
        timetable[name] = row

    stop_index, stops, patterns = {}, [], defaultdict(list)
    for row, shape in records('stops'):
        name = row['route_cn']
        if name not in timetable or not shape.points or not row['sequence'] or not row['stop_id']:
            continue
        stop_id = row['stop_id']
        if stop_id not in stop_index:
            stop_index[stop_id] = len(stops)
            stops.append([stop_id, row['name_cn'], *coord(shape.points[0])])
        patterns[(name, row['route_id'])].append((int(row['sequence']), stop_index[stop_id]))

    links = {}
    for row, shape in records('segments'):
        a, b = row['s_stopid'], row['e_stopid']
        if a not in stop_index or b not in stop_index or not shape.points:
            continue
        first, last = stops[stop_index[a]][2:], stops[stop_index[b]][2:]
        geom = [coord(p) for p in shape.points]
        if gap(first, geom[0]) + gap(last, geom[-1]) > gap(first, geom[-1]) + gap(last, geom[0]):
            geom.reverse()
        if gap(first, geom[0]) > 250 or gap(last, geom[-1]) > 250:
            continue
        meters = round(sum(gap(p, q) for p, q in zip(geom, geom[1:])))
        if meters:
            links[(stop_index[a], stop_index[b])] = (meters, geom)

    headways = frequencies()
    routes, shapes, shape_ids = [], [], {}
    for (name, route_id), rows in patterns.items():
        row = timetable[name]
        nodes = [node for _, node in sorted(set(rows))]
        if len(nodes) < 2:
            continue
        start, end = clock(row['start_time']), clock(row['end_time'])
        if start is not None and end is not None and end < start:
            end += 1440
        first, last = price(row['basic_prc']), price(row['total_prc'])
        # A lower fare alone gives no upper fare for sectional routes.
        fare = [first, max(first, last)] if first is not None and last is not None else None
        segments = []
        for a, b in zip(nodes, nodes[1:]):
            key = (a, b)
            link = links.get(key)
            if not link:
                segments.append([round(gap(stops[a][2:], stops[b][2:]) * 1.20), -1])
                continue
            meters, geometry = link
            if key not in shape_ids:
                shape_ids[key] = len(shapes)
                shapes.append(geometry)
            segments.append([meters, shape_ids[key]])
        label = re.split(r'\([^()]*--', name, maxsplit=1)[0]
        # Terminal names can contain parentheses. The DBF's explicit source field fixes the split.
        if row['s_stop_cn']:
            label = name.split('(' + row['s_stop_cn'] + '--')[0]
        routes.append({'id': route_id, 'name': name, 'label': label, 'direction': row['e_stop_cn'],
                       'start': start, 'end': end, 'fare': fare, 'stops': nodes, 'segments': segments,
                       'headways': headways.get(name, headways.get(route_id, []))})

    with gzip.open(OUTPUT, 'wt', encoding='utf-8', compresslevel=6) as out:
        json.dump({'version': 1, 'stops': stops, 'routes': routes, 'shapes': shapes}, out, ensure_ascii=False, separators=(',', ':'))
    print(f'{len(routes)} directed routes, {len(stops)} stops, '
          f'{sum(r["start"] is not None and r["end"] is not None for r in routes)} complete service windows, '
          f'{sum(bool(r["headways"]) for r in routes)} with local headways')


if __name__ == '__main__':
    main()
