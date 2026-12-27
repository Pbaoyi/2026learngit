"""Extract a pedestrian graph and matched opening hours from the local OSM PBF."""

import argparse
from array import array
from collections import defaultdict
from dataclasses import dataclass
import gzip
import json
import math
from pathlib import Path
import re
import struct
import unicodedata
import zlib

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "Shanghai_OSM_20261128" / "shanghai-261128.osm.pbf"
DATA = ROOT / "data"
HIGHWAYS = set("footway pedestrian path steps living_street residential service unclassified "
               "tertiary secondary primary tertiary_link secondary_link primary_link track "
               "corridor road bridleway cycleway trunk trunk_link".split())
FOOT_ALLOWED = {"yes", "designated", "permissive", "official", "destination"}
RESTRICTED = {"no", "private", "customers", "agricultural", "forestry", "use_sidepath"}
LON_M = 0.00951
LAT_M = 0.01112
FORWARD, BACKWARD, STEPS = 1 << 31, 1 << 30, 1 << 29
OSM_SOURCE = "OpenStreetMap 2026-11-28"
DINING_TYPES = {b"restaurant": "food", b"fast_food": "food", b"food_court": "food", b"cafe": "cafe"}
OSM_CUISINES = {b"shanghainese": "上海菜", b"sichuan": "四川菜(川菜)", b"hot_pot": "火锅店",
                b"japanese": "日本料理", b"korean": "韩国料理", b"cantonese": "广东菜(粤菜)"}
# Export a conservative subset of the weekly rules used by the planner.
DAY = r"(?:Mo|Tu|We|Th|Fr|Sa|Su)"
DAY_LIST = rf"{DAY}(?:\s*-\s*{DAY})?(?:\s*,\s*{DAY}(?:\s*-\s*{DAY})?)*"
HOURS = r"(?:[01]\d|2[0-3]):[0-5]\d\s*-\s*(?:[01]\d|2[0-4]):[0-5]\d"
WEEKLY_RULE = re.compile(rf"(?:(?:{DAY_LIST})\s+)?(?:24/7|off|closed|{HOURS}(?:\s*,\s*{HOURS})*)")


@dataclass(frozen=True)
class OpeningPlace:
    names: tuple[str, ...]
    rule: str
    dining: str | None
    district: str
    cuisine: str
    address: str


def integer(data, index):
    value, shift = 0, 0
    while True:
        byte = data[index]
        index += 1
        value |= (byte & 127) << shift
        if byte < 128:
            return value, index
        shift += 7


def fields(data):
    cursor = 0
    while cursor < len(data):
        key, cursor = integer(data, cursor)
        kind = key & 7
        if kind == 0:
            item, cursor = integer(data, cursor)
        elif kind == 2:
            size, cursor = integer(data, cursor)
            item = data[cursor:cursor + size]
            cursor += size
        elif kind in (1, 5):
            cursor += 8 if kind == 1 else 4
            continue
        else:
            raise ValueError(f"Unsupported protobuf wire type {kind}")
        yield key >> 3, item


def packed(data):
    cursor = 0
    while cursor < len(data):
        item, cursor = integer(data, cursor)
        yield item


def zigzag(value):
    return (value >> 1) ^ -(value & 1)


def deltas(data):
    total = 0
    for value in packed(data):
        total += zigzag(value)
        yield total


def signed(value):
    return value - (1 << 64) if value >= 1 << 63 else value


def blocks():
    with SOURCE.open("rb") as pbf:
        while prefix := pbf.read(4):
            header = dict(fields(pbf.read(struct.unpack(">I", prefix)[0])))
            blob = dict(fields(pbf.read(header[3])))
            if header[1] != b"OSMData":
                continue
            if 1 in blob:
                yield blob[1]
            elif 3 in blob:
                yield zlib.decompress(blob[3])
            else:
                raise ValueError("Unsupported OSM PBF blob compression")


def groups(block):
    return [message for key, message in fields(block) if key == 2]


def strings(block):
    table = next(message for key, message in fields(block) if key == 1)
    return [item for _, item in fields(table)]


def tags_of(message, table):
    return {table[k]: table[v] for k, v in zip(packed(message.get(2, b"")), packed(message.get(3, b"")))}


def permits_pedestrians(tags):
    road = tags.get(b"highway", b"").decode("ascii", "ignore")
    foot = tags.get(b"foot", b"").decode("ascii", "ignore")
    access = tags.get(b"access", b"").decode("ascii", "ignore")
    if road not in HIGHWAYS or foot in RESTRICTED or (access in RESTRICTED and foot not in FOOT_ALLOWED):
        return False
    if road in {"cycleway", "trunk", "trunk_link"} and foot not in FOOT_ALLOWED:
        return False
    return True


def opening_record(tags):
    rule = tags.get(b"opening_hours")
    if not rule:
        return None
    names = tuple(dict.fromkeys(tags[key].decode("utf8", "replace").strip()
                               for key in (b"name:zh-Hans", b"name:zh", b"name", b"short_name") if tags.get(key)))
    if names:
        return OpeningPlace(names, rule.decode("utf8", "replace").strip(), DINING_TYPES.get(tags.get(b"amenity")),
                            tags.get(b"addr:district", b"").decode("utf8", "replace"),
                            OSM_CUISINES.get(tags.get(b"cuisine"), ""),
                            (tags.get(b"addr:full") or (tags.get(b"addr:street", b"") +
                             tags.get(b"addr:housenumber", b"") if tags.get(b"addr:street") else b"")).decode("utf8", "replace"))
    return None


def read_ways(include_walking=True):
    ways, named = [], []
    used = set()
    for block in blocks():
        route_records = [message for group in groups(block) for key, message in fields(group) if key == 3]
        if not route_records:
            continue
        table = strings(block)
        for record in route_records:
            message = dict(fields(record))
            tags = tags_of(message, table)
            opening = opening_record(tags)
            walk = include_walking and permits_pedestrians(tags)
            if (not walk and not opening) or 8 not in message:
                continue
            refs = tuple(deltas(message[8]))
            if len(refs) < 2:
                continue
            used.update(refs)
            if opening:
                named.append((refs, opening))
            if walk:
                one_way = tags.get(b"oneway:foot")
                forward = one_way != b"-1"
                backward = one_way not in {b"yes", b"1", b"true"}
                flags = STEPS if tags.get(b"highway") == b"steps" else 0
                ways.append((refs, flags | (FORWARD if forward else 0) | (BACKWARD if backward else 0)))
    return ways, used, named


def read_points(used):
    points, named = {}, []
    for block in blocks():
        parts = list(fields(block))
        block_groups = [item for key, item in parts if key == 2]
        meta = dict((key, item) for key, item in parts if key in (17, 19, 20))
        scale = meta.get(17, 100)
        lon_offset, lat_offset = signed(meta.get(20, 0)), signed(meta.get(19, 0))
        table = None
        for group in block_groups:
            for kind, body in fields(group):
                if kind not in (1, 2):
                    continue
                if table is None:
                    table = strings(block)
                record = dict(fields(body))
                if kind == 1:
                    node_rows = [(zigzag(record[1]), zigzag(record[9]), zigzag(record[8]), tags_of(record, table))]
                else:
                    node_rows = zip(deltas(record[1]), deltas(record[9]), deltas(record[8]),
                                    dense_tags(record.get(10, b""), table))
                for osm_id, x, y, tags in node_rows:
                    lon, lat = round((x * scale + lon_offset) / 100), round((y * scale + lat_offset) / 100)
                    if osm_id in used:
                        points[osm_id] = (lon, lat)
                    opening = opening_record(tags) if tags else None
                    if opening:
                        named.append((lon, lat, opening))
    return points, named


def dense_tags(raw, table):
    if not raw:
        while True:
            yield {}
    it = iter(packed(raw))
    for key in it:
        tags = {}
        while key:
            tags[table[key]] = table[next(it)]
            key = next(it)
        yield tags


def comparable(name):
    return re.sub(r"[\s·・()（）]", "", unicodedata.normalize("NFKC", name)).lower()


def distance_m(x, y, a, b):
    return math.hypot((x - a) * LON_M, (y - b) * LAT_M)


def dining_key(name):
    return comparable(re.sub(r"\s*\([^()]+店\)$", "", unicodedata.normalize("NFKC", name)))


def update_dining_hours(openings):
    stations = list(json.loads((DATA / "metro_graph.json").read_text(encoding="utf-8"))["stations"].values())

    def station_hint(p):
        def offset(s):
            return ((p["lon"] - s["lon"]) * 1e7 * LON_M, (p["lat"] - s["lat"]) * 1e7 * LAT_M)
        nearest = min(stations, key=lambda s: math.hypot(*offset(s)))
        dx, dy = offset(nearest)
        direction = ("北", "东北", "东", "东南", "南", "西南", "西", "西北")[round(math.atan2(dx, dy) * 4 / math.pi) % 8]
        return f'{nearest["name"]}地铁站{direction}侧直线约{round(math.hypot(dx, dy))}米'

    target = DATA / "dining.json"
    existing = [p for p in json.loads(target.read_text(encoding="utf-8")) if p.get("source") != OSM_SOURCE]
    names, imported = defaultdict(list), defaultdict(list)
    dining = [(x, y, place) for x, y, place in openings
              if place.dining and any(":" in part or "24/7" in part for part in place.rule.split(";"))
              and all(WEEKLY_RULE.fullmatch(part.strip()) for part in place.rule.split(";"))]
    for x, y, place in dining:
        for name in place.names:
            names[place.dining, comparable(name)].append((x, y, place.rule))

    matched, added = 0, 0
    for p in existing:
        if p.get("openingHoursSource") == OSM_SOURCE:
            p.pop("openingHours", None)
            p.pop("openingHoursSource")
        x, y = p["lon"] * 1e7, p["lat"] * 1e7
        imported[p["c"], dining_key(p["n"])].append((x, y))
        matches = sorted((distance_m(x, y, a, b), rule) for a, b, rule in names[p["c"], comparable(p["n"])]
                         if distance_m(x, y, a, b) < 100)
        if len({rule for _, rule in matches}) == 1 and not p.get("openingHours"):
            p.update(openingHours=matches[0][1], openingHoursSource=OSM_SOURCE)
            matched += 1

    for x, y, place in dining:
        if any(distance_m(x, y, a, b) < 100 for name in place.names
               for a, b in imported[place.dining, dining_key(name)]):
            continue
        rules_at_location = {rule for name in place.names for a, b, rule in names[place.dining, comparable(name)]
                             if distance_m(x, y, a, b) < 100}
        if len(rules_at_location) != 1:
            continue
        name = place.names[0]
        district = place.district if place.district.endswith("区") else ""
        existing.append({"n": name, "c": place.dining, "lon": x / 1e7, "lat": y / 1e7, "d": district,
                         **({"address": place.address} if place.address else {}),
                         "cuisine": place.cuisine, "s": 50, "visitMin": 35 if place.dining == "cafe" else 45,
                         "openingHours": place.rule, "openingHoursSource": OSM_SOURCE, "source": OSM_SOURCE})
        for alias in place.names:
            imported[place.dining, dining_key(alias)].append((x, y))
        added += 1
    branches = defaultdict(list)
    for p in existing:
        branches[p["n"]].append(p)
    for group in branches.values():
        seen = set()
        for p in group:
            if len(group) > 1 or not p.get("address"):
                hint = station_hint(p)
                if hint in seen:
                    hint += f'（{p["lon"]:.5f}, {p["lat"]:.5f}）'
                seen.add(hint)
                p["locationHint"] = hint
    target.write_text(json.dumps(existing, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    return matched, added


def match_opening(points, named, way_names):
    for refs, opening in way_names:
        found = [points[osm_id] for osm_id in refs if osm_id in points]
        if found:
            named.append((round(sum(p[0] for p in found) / len(found)),
                          round(sum(p[1] for p in found) / len(found)), opening))
    names = defaultdict(list)
    for x, y, place in named:
        for name in place.names:
            names[comparable(name)].append((x, y, place.rule))
    pois = json.loads((DATA / "poi.json").read_text(encoding="utf-8"))
    result = [None] * len(pois)
    for i, p in enumerate(pois):
        if p["c"] not in {"sight", "mall"}:
            continue
        x, y = p["lon"] * 1e7, p["lat"] * 1e7
        matches = [(math.hypot((x - a) * LON_M, (y - b) * LAT_M), rule)
                   for a, b, rule in names[comparable(p["n"])]]
        if matches and min(matches)[0] < 240:
            result[i] = min(matches)[1]
    # Store keys as well as values so a refreshed POI list cannot misalign hours.
    info = [[p["n"], p["lon"], p["lat"], result[i]] for i, p in enumerate(pois) if result[i]]
    (DATA / "visit_hours.json").write_text(json.dumps(info, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    return len(info), update_dining_hours(named)


def build_graph(ways, points, destination=DATA / "walking.bin.gz"):
    coords, degree = array("i"), array("I")
    edges = array("I")
    ids = {}

    def vertex(x, y):
        index = len(degree)
        coords.extend((x, y))
        degree.append(0)
        return index

    def osm_vertex(node):
        if node not in ids:
            ids[node] = vertex(*points[node])
        return ids[node]

    def edge(a, b, flags):
        if a == b:
            return
        degree[a] += 1
        degree[b] += 1
        edges.extend((a, b, flags))

    for refs, flags in ways:
        for p, q in zip(refs, refs[1:]):
            if p not in points or q not in points or points[p] == points[q]:
                continue
            x, y = points[p]
            xx, yy = points[q]
            previous = osm_vertex(p)
            segments = math.ceil(math.hypot((xx - x) * LON_M, (yy - y) * LAT_M) / 45)
            for step in range(1, segments):
                part = step / segments
                middle = vertex(round(x + part * (xx - x)), round(y + part * (yy - y)))
                edge(previous, middle, flags)
                previous = middle
            edge(previous, osm_vertex(q), flags)

    offsets = array("I", [0])
    for count in degree:
        offsets.append(offsets[-1] + count)
    assert len(degree) < STEPS
    neighbors = array("I", [0]) * offsets[-1]
    cursors = array("I", offsets)
    for i in range(0, len(edges), 3):
        a, b, flags = edges[i:i + 3]
        reverse_flags = (flags & STEPS) | ((flags & FORWARD) >> 1) | ((flags & BACKWARD) << 1)
        neighbors[cursors[a]] = b | flags
        neighbors[cursors[b]] = a | reverse_flags
        cursors[a] += 1
        cursors[b] += 1
    with gzip.open(destination, "wb", compresslevel=6) as output:
        output.write(struct.pack("<4sII", b"SPW1", len(degree), len(neighbors)))
        for values in (coords, offsets, neighbors):
            if struct.pack("=I", 1)[0] != 1:
                values.byteswap()
            output.write(values)
    return len(degree), len(neighbors)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--hours-only", action="store_true", help="refresh venue hours without rebuilding the walking graph")
    args = parser.parse_args()
    walks, referenced, named_ways = read_ways(include_walking=not args.hours_only)
    coords, named_points = read_points(referenced)
    venues, (matched, added) = match_opening(coords, named_points, named_ways)
    print(f"Matched opening hours: {venues} sights and malls, {matched} curated dining locations", flush=True)
    print(f"Added dining locations with opening hours: {added}", flush=True)
    if not args.hours_only:
        print("Walking vertices/edges:", build_graph(walks, coords), flush=True)
