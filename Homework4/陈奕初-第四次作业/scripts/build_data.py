#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
构建前端寻路所需的全部数据资产。

输入:
  Shanghai_metro_data/Shanghai_metro_shapefiles/Shanghai/*.shp   地铁站点/区间/线路 (WGS84)
  Shanghai_metro_data/transfer_distance_amap.csv                 高德估算换乘走行距离
  Shanghai_metro_data/地铁运营时间/metro_headway_intervals.csv   分时段发车间隔
  Shanghai_metro_data/地铁运营时间/metro_transfer_firstlast.csv  首末班车
  Shanghai_poi/poi_exports/*.csv                                 精选 POI 和出入口

输出 (data/):
  metro_graph.json   节点/边/线路/服务窗口
  network.geojson    线路几何(绘图用) + 站点
  poi.json           精简 POI 索引 (已转 WGS84)
  meta.json          统计与元信息

用法: uv run --with pyshp python scripts/build_data.py
"""
import csv
import json
import math
import os
import re
import collections

import shapefile
from build_dining import dining_points

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
METRO = os.path.join(ROOT, "Shanghai_metro_data")
SHP = os.path.join(METRO, "Shanghai_metro_shapefiles", "Shanghai")
POI_EXPORTS = os.path.join(ROOT, "Shanghai_poi", "poi_exports")
OUT = os.path.join(ROOT, "data")
TIMETABLES = os.path.join(METRO, "地铁运营时间")
os.makedirs(OUT, exist_ok=True)

# ---------------------------------------------------------------- 常量

# 线路商业运行速度 (km/h, 含停站) 与停站附加时间
SPEED = {"16": 52.0, "PJ": 30.0, "17": 45.0, "16-exp": 60.0}
SPEED_DEFAULT = 37.0
DWELL_MIN = 0.4  # 每站停站 + 加减速附加

# 线路主题色 (上海地铁官方色系近似)
LINE_STYLE = {
    "1": ("1号线", "#E4002B"),
    "2": ("2号线", "#97D700"),
    "3": ("3号线", "#FFD100"),
    "4": ("4号线", "#5F259F"),
    "5": ("5号线", "#8D6DCA"),
    "6": ("6号线", "#D9027D"),
    "7": ("7号线", "#FF6900"),
    "8": ("8号线", "#00A3E0"),
    "9": ("9号线", "#71C5E8"),
    "10": ("10号线", "#C1A7DC"),
    "11": ("11号线", "#76232F"),
    "12": ("12号线", "#007B5F"),
    "13": ("13号线", "#EF95CF"),
    "14": ("14号线", "#827A04"),
    "15": ("15号线", "#BBA786"),
    "16": ("16号线", "#98D5CA"),
    "16-exp": ("16号线大站车", "#98D5CA"),
    "17": ("17号线", "#BC8D6B"),
    "18": ("18号线", "#C6A500"),
    "PJ": ("浦江线", "#B5B5AC"),
}

# 数据源把站名末尾的“站”字去掉了，且部分站名带冗余后缀；统一修正为口语习惯名
STATION_FIX = {
    "上海火车": "上海火车站",
    "上海南": "上海南站",
    "上海西": "上海西站",
    "虹桥火车": "虹桥火车站",
    "上海松江": "上海松江站",
    "虹桥2号航楼": "虹桥2号航站楼",
    "浦东1号2号航楼": "浦东1号2号航站楼",
    "浦东南路(原东昌路)": "浦东南路",
    "国家会展中心(2号线)": "国家会展中心",
    "国家会展中心(17号线)": "国家会展中心",
    "景洪路(15号线)": "景洪路",
}


def fix_name(n):
    return STATION_FIX.get(n.strip(), n.strip())


# 换乘表/首末班车表 站名 -> shapefile 站名 的补丁(命名口径不一致)
CSV_ALIAS = {
    "新天地": "一大会址·新天地",
    "黄陂南路": "一大会址·黄陂南路",
    "浦东南路": "浦东南路(原东昌路)",
    "虹桥2号航站楼": "虹桥2号航楼",
    "浦东1号2号航站楼": "浦东1号2号航楼",
}

# 换乘表里的线路别名 -> 内部线路 id
LINE_ALIAS = {"浦江线": "PJ", "磁浮": None, "机场联络线": None}


def norm_line(x):
    s = (x or "").strip()
    if s in LINE_ALIAS:
        return LINE_ALIAS[s]
    if s == "41":
        return "4"
    if s == "51":
        return "5"
    return s or None

# ---------------------------------------------------------------- 工具


def read_shp(name):
    path = os.path.join(SHP, name + ".shp")
    r = shapefile.Reader(path, encoding="utf-8")
    out = []
    for sr in r.iterShapeRecords():
        out.append((sr.record.as_dict(), sr.shape))
    return out


def haversine(lon1, lat1, lon2, lat2):
    R = 6371000.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = p2 - p1
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * R * math.asin(math.sqrt(a))


# ---- GCJ-02 -> WGS-84 (高德 POI 转 OSM 底图坐标)
_X_PI = math.pi * 3000.0 / 180.0
_A = 6378245.0
_EE = 0.00669342162296594323


def _transform_lat(x, y):
    ret = -100.0 + 2.0 * x + 3.0 * y + 0.2 * y * y + 0.1 * x * y + 0.2 * math.sqrt(abs(x))
    ret += (20.0 * math.sin(6.0 * x * math.pi) + 20.0 * math.sin(2.0 * x * math.pi)) * 2.0 / 3.0
    ret += (20.0 * math.sin(y * math.pi) + 40.0 * math.sin(y / 3.0 * math.pi)) * 2.0 / 3.0
    ret += (160.0 * math.sin(y / 12.0 * math.pi) + 320 * math.sin(y * math.pi / 30.0)) * 2.0 / 3.0
    return ret


def _transform_lon(x, y):
    ret = 300.0 + x + 2.0 * y + 0.1 * x * x + 0.1 * x * y + 0.1 * math.sqrt(abs(x))
    ret += (20.0 * math.sin(6.0 * x * math.pi) + 20.0 * math.sin(2.0 * x * math.pi)) * 2.0 / 3.0
    ret += (20.0 * math.sin(x * math.pi) + 40.0 * math.sin(x / 3.0 * math.pi)) * 2.0 / 3.0
    ret += (150.0 * math.sin(x / 12.0 * math.pi) + 300.0 * math.sin(x / 30.0 * math.pi)) * 2.0 / 3.0
    return ret


def gcj02_to_wgs84(lon, lat):
    dlat = _transform_lat(lon - 105.0, lat - 35.0)
    dlon = _transform_lon(lon - 105.0, lat - 35.0)
    radlat = lat / 180.0 * math.pi
    magic = math.sin(radlat)
    magic = 1 - _EE * magic * magic
    sqrtmagic = math.sqrt(magic)
    dlat = (dlat * 180.0) / ((_A * (1 - _EE)) / (magic * sqrtmagic) * math.pi)
    dlon = (dlon * 180.0) / (_A / sqrtmagic * math.cos(radlat) * math.pi)
    return round(lon - dlon, 6), round(lat - dlat, 6)


# ---------------------------------------------------------------- 线路解析

RE_LINE = re.compile(r"地铁(\d+)号线")


def line_id(route_cn):
    if "浦江线" in route_cn:
        return "PJ"
    m = RE_LINE.search(route_cn)
    if not m:
        return None
    n = m.group(1)
    if "大站车" in route_cn:
        return n + "-exp"
    if "夜班" in route_cn:
        return n + "-night"
    return n


def base_line(lid):
    """16-exp / 2-night -> 16 / 2"""
    return lid.split("-")[0]


# ---------------------------------------------------------------- 1. 线路与站点

routes = read_shp("shanghai_metro_routes")
segs = read_shp("shanghai_metro_segments")
stops = read_shp("shanghai_metro_stops")

status_of = {}
for rec, _ in routes:
    status_of[rec["route_cn"]] = rec["status"]

# 区间距离索引 (无向)
seg_dist = {}
for rec, shp in segs:
    a, b = rec["s_stopid"], rec["e_stopid"]
    try:
        d = float(rec["distance"])
    except (TypeError, ValueError):
        continue
    if d <= 0:
        continue
    seg_dist[(a, b)] = d
    seg_dist[(b, a)] = d

# 站名 -> 该线上的坐标 (node 坐标按线区分, 避免同名异址站被错误合并)
node_pt = {}
by_route = collections.defaultdict(list)
for rec, shp in stops:
    rid = line_id(rec["route_cn"])
    if rid is None:
        continue
    if status_of.get(rec["route_cn"], "1") != "1":  # 只要运营中
        continue
    name = fix_name(rec["name_cn"])
    seq = int(rec["sequence"])
    lon, lat = shp.points[0][0], shp.points[0][1]
    by_route[rec["route_cn"]].append((seq, name, rec["stop_id"], lon, lat))
    node_pt[(name, rid)] = (lon, lat)

# 站点主坐标 (同名站取重心, 用于地图展示与选站)
station_pts = collections.defaultdict(list)
for (name, rid), (lon, lat) in node_pt.items():
    station_pts[name].append((lon, lat))

stations = {}
for name, pts in station_pts.items():
    lon = sum(p[0] for p in pts) / len(pts)
    lat = sum(p[1] for p in pts) / len(pts)
    stations[name] = {"name": name, "lon": round(lon, 6), "lat": round(lat, 6), "lines": []}

# 每条线路 -> 有序站序列表(每个方向一份)
line_seqs = collections.defaultdict(list)
for route_cn, arr in by_route.items():
    arr.sort(key=lambda x: x[0])
    lid = line_id(route_cn)
    line_seqs[lid].append([(nm, sid) for _, nm, sid, _, _ in arr])
    for _, nm, _, _, _ in arr:
        if lid not in stations[nm]["lines"]:
            stations[nm]["lines"].append(lid)

# ---- 建乘车边
ride_edges = {}  # (u_node, v_node) -> edge dict

def add_ride(lid, seq):
    spd = SPEED.get(lid, SPEED_DEFAULT)
    for i in range(len(seq) - 1):
        (n1, s1), (n2, s2) = seq[i], seq[i + 1]
        if n1 == n2:
            continue
        km = seg_dist.get((s1, s2))
        if km is None:
            km = haversine(*node_pt[(n1, lid)], *node_pt[(n2, lid)]) / 1000.0
        if km <= 0:
            continue
        t = km / spd * 60.0 + DWELL_MIN
        u = n1 + "|" + lid
        v = n2 + "|" + lid
        for a, b in ((u, v), (v, u)):
            key = (a, b)
            edge = {
                "f": a, "t": b, "k": "ride", "line": lid,
                "m": int(round(km * 1000)), "s": int(round(t * 60)),
            }
            if key not in ride_edges or ride_edges[key]["s"] > edge["s"]:
                ride_edges[key] = edge


for lid, seqs in line_seqs.items():
    for seq in seqs:
        add_ride(lid, seq)

patterns = []
for route_name, rows in by_route.items():
    lid = line_id(route_name)
    ids = [name + "|" + lid for _, name, _, _, _ in rows]
    ids = [node for i, node in enumerate(ids) if i == 0 or node != ids[i - 1]]
    if len(ids) > 1:
        circle = "内圈" if "内圈" in route_name else "外圈" if "外圈" in route_name else None
        patterns.append({"line": lid, "nodes": ids, "circle": circle})

# ---- 换乘边
def norm_name(n):
    n = n.strip()
    n = n.replace("（", "(").replace("）", ")")
    return n


def simplify(name):
    """去掉括号注释与空格，用于跨数据源站名归一"""
    s = norm_name(name)
    s = re.sub(r"\(.*?\)", "", s)
    return s.replace(" ", "")


# (简化站名, 线路id) -> 真实站名
node_index = {}
for name, st in stations.items():
    for lid in st["lines"]:
        node_index[(simplify(name), lid)] = name


def resolve(csv_station, csv_line):
    """把换乘表里的 (站名, 线路) 解析成图中的 (真实站名, 线路id)；不存在则返回 (None, None)"""
    lid = norm_line(csv_line)
    if lid is None:
        return None, None
    st = csv_station.strip()
    cands = [st, CSV_ALIAS.get(st)]
    # 数据源把站名末尾的“站”去掉了: 上海火车站 -> 上海火车
    if st.endswith("站"):
        cands.append(st[:-1])
        al = CSV_ALIAS.get(st)
        if al and al.endswith("站"):
            cands.append(al[:-1])
    for cand in cands:
        if not cand:
            continue
        for s in (norm_name(cand), simplify(cand)):
            if (s, lid) in node_index:
                return node_index[(s, lid)], lid
    return None, None

transfer_edges = {}
missing = []
with open(os.path.join(METRO, "transfer_distance_amap.csv"), encoding="utf-8-sig") as f:
    for row in csv.DictReader(f):
        la, lb = row["线路A"].strip(), row["线路B"].strip()
        sa, la = resolve(row["换乘站"], la)
        sb, lb = resolve(row["换乘站"], lb)
        if sa is None or sb is None:
            missing.append("%s(%s/%s)" % (row["换乘站"], row["线路A"], row["线路B"]))
            continue
        st = sa
        na, nb = sa + "|" + la, sb + "|" + lb
        if (sa, la) not in node_pt or (sb, lb) not in node_pt:
            missing.append("%s(%s/%s)" % (row["换乘站"], la, lb))
            continue
        try:
            meters = int(row["高德估算换乘走行(米)"])
        except (TypeError, ValueError):
            meters = 300
        # 走行时间: 1.25 m/s 步行, 出站换乘另加 120s 进出闸与寻路
        mode = row["换乘方式"] or "站内"
        walk_s = meters / 1.25
        overhead = 150 if mode == "出站" else 60
        if mode == "同台":
            walk_s, overhead = meters / 1.25, 0
        total = int(round(walk_s + overhead))
        for a, b in ((na, nb), (nb, na)):
            transfer_edges[(a, b)] = {
                "f": a, "t": b, "k": "transfer", "line": "*",
                "m": meters, "s": total,
                "mode": mode, "station": st,
                "lines": [la, lb], "exit": mode == "出站",
            }

# 同服务族换乘: 16号线 <-> 16号线大站车 (共站可互转)
def add_family_transfer(base, other, stations_shared):
    for st in stations_shared:
        a, b = st + "|" + base, st + "|" + other
        if (st, base) in node_pt and (st, other) in node_pt:
            for x, y in ((a, b), (b, a)):
                transfer_edges[(x, y)] = {
                    "f": x, "t": y, "k": "transfer", "line": "*",
                    "m": 30, "s": 90, "mode": "同台", "station": st,
                    "lines": [base, other], "exit": False,
                }


def shared(a, b):
    return [s for s, v in stations.items() if a in v["lines"] and b in v["lines"]]


add_family_transfer("16", "16-exp", shared("16", "16-exp"))
# 夜班车与正线在共站可互转
for base in ("2", "10"):
    add_family_transfer(base, base + "-night", shared(base, base + "-night"))

all_edges = list(ride_edges.values()) + list(transfer_edges.values())

# ---------------------------------------------------------------- 2. 发车间隔

DAY_WEEK = {"周一～周五", "周一～周五（工作日）", "周一~周五"}
DAY_WEEKEND = {"周六、周日", "周六、周日（双休日）"}


def parse_hms(s):
    s = s.strip().replace("：", ":")
    m = re.match(r"^(\d{1,2}):(\d{2})$", s)
    if not m:
        return None
    return int(m.group(1)) * 60 + int(m.group(2))


def parse_range(txt):
    txt = txt.replace("～", "~").replace("-", "~").replace("—", "~")
    parts = [p.strip() for p in txt.split("~")]
    if len(parts) != 2:
        return None
    a, b = parse_hms(parts[0]), parse_hms(parts[1])
    if a is None or b is None:
        return None
    return a, b


def parse_interval(txt):
    if not txt:
        return None
    try:
        arr = json.loads(txt)
    except Exception:
        return None
    if not isinstance(arr, list) or not arr:
        return None
    vals = [float(x) for x in arr]
    if len(vals) == 1:
        return vals[0]
    return sum(vals) / len(vals)  # 区间 -> 中值


headway = collections.defaultdict(list)  # line -> [{day:0/1, a:min, b:min, h:sec}]
with open(os.path.join(TIMETABLES, "metro_headway_intervals.csv"), encoding="utf-8-sig") as f:
    for row in csv.DictReader(f):
        lid = row["line"].strip()
        if lid == "41":
            lid = "4"
        elif lid == "51":
            lid = "5"
        h = parse_interval(row.get("interval_min_sec"))
        if h is None or h <= 0:
            continue
        dg = (row.get("day_group") or "").strip()
        days = (0, 3) if dg in DAY_WEEK else {
            "周一～周四": (0,), "周五": (3,),
        }.get(dg, (1,) if dg in DAY_WEEKEND else (2,))
        rng = parse_range(row.get("cell1") or "")
        a, b = rng or (0, 1440)
        for day in days:
            headway[lid].append({"day": day, "a": a, "b": b, "h": h})

# 兜底: 无数据的线路给一个合理默认
for lid in set(base_line(k) for k in list(line_seqs.keys())):
    if lid not in headway and lid not in ("16-exp",):
        headway[lid] = [{"day": 2, "a": 0, "b": 1440, "h": 300}]
for lid in ("16-exp",):
    headway.setdefault(lid, [{"day": 2, "a": 0, "b": 1440, "h": 900}])

# 简化: 每个 (line, day) 合并为按时间排序的区间表, 缺口用最长值填
def build_headway_table():
    table = {}
    for lid, rows in headway.items():
        out = {}
        for day in (0, 1, 2, 3):
            rr = [r for r in rows if r["day"] in (day, 2)]
            if not rr:
                rr = rows
            covered, pieces = [], []
            # 先放窄区间, 再放大区间, 后者只填未覆盖部分
            for r in sorted(rr, key=lambda x: (x["b"] - x["a"])):
                a, b = r["a"], r["b"]
                if b <= a:
                    continue
                segs_left = [[a, b]]
                for ca, cb in covered:
                    nxt = []
                    for sa, sb in segs_left:
                        if cb <= sa or ca >= sb:
                            nxt.append([sa, sb])
                        else:
                            if sa < ca:
                                nxt.append([sa, ca])
                            if cb < sb:
                                nxt.append([cb, sb])
                    segs_left = nxt
                for sa, sb in segs_left:
                    pieces.append([sa, sb, r["h"]])
                    covered.append([sa, sb])
            if not pieces:
                pieces = [[0, 1440, max(x["h"] for x in rr)]]
            pieces.sort()
            out[day] = [[int(a), int(b), int(h)] for a, b, h in pieces]
        table[lid] = out
    return table


headway_table = build_headway_table()

# ---------------------------------------------------------------- 3. 首末班车

firstlast = collections.defaultdict(dict)  # line -> station -> {fwd:.., bwd:..}
with open(os.path.join(TIMETABLES, "metro_transfer_firstlast.csv"), encoding="utf-8-sig") as f:
    for row in csv.DictReader(f):
        st, lid = resolve(row["station"], row["line"])
        if st is None:
            continue
        try:
            ft = parse_hms(row["first_time"])
            lt = parse_hms(row["last_time"])
        except Exception:
            continue
        if ft is None or lt is None:
            continue
        entry = {
            "dir": row["direction"],
            "f": ft,
            "l": lt,
        }
        rows = firstlast[lid].setdefault(st, [])
        if entry not in rows:
            rows.append(entry)

# ---------------------------------------------------------------- 4. 线路几何

# 用 routes 的整条线几何做可视化(更连贯); 若缺失则退回 segments
route_geom = collections.defaultdict(list)
_seen_geom = set()
for rec, shp in routes:
    if status_of.get(rec["route_cn"], "1") != "1":
        continue
    lid = line_id(rec["route_cn"])
    if lid is None or lid not in LINE_STYLE or not shp.points:
        continue
    starts = [*shp.parts, len(shp.points)]
    for a, b in zip(starts, starts[1:]):
        coords = tuple((round(x, 6), round(y, 6)) for x, y in shp.points[a:b])
        key = (lid, min(coords, coords[::-1]))
        if len(coords) > 1 and key not in _seen_geom:
            _seen_geom.add(key)
            route_geom[lid].append(coords)

# ---------------------------------------------------------------- 5. POI

def suggested_visit(name, category, source_type):
    text = name + source_type
    if category == "mall":
        return 40
    if category != "sight":
        return None
    if re.search("迪士尼|欢乐谷|动物园|主题乐园|野生动物|海洋馆", text):
        return 150
    if re.search("博物馆|科技馆|美术馆|展览馆|纪念馆", text):
        return 75
    if re.search("公园|园林|植物园|古镇|滨江|海滩|风景区", text):
        return 55
    if re.search("寺|教堂|道观|故居|纪念地", text):
        return 35
    if re.search("观景点|观景台|旧址|桥", text):
        return 20
    return 35


station_entrances = collections.defaultdict(list)
entrance_file = os.path.join(POI_EXPORTS, "poi_地铁站出入口_all.csv")
with open(entrance_file, encoding="utf-8-sig") as f:
    for row in csv.DictReader(f):
        original, marker, gate = (row.get("name") or "").partition("地铁站")
        station = fix_name(CSV_ALIAS.get(original, original))
        if not marker or station not in stations or not gate or gate in ("出入口", "出口", "入口"):
            continue
        try:
            lon, lat = gcj02_to_wgs84(*map(float, row["location"].split(",")))
        except (KeyError, ValueError):
            continue
        center = stations[station]
        if haversine(lon, lat, center["lon"], center["lat"]) <= 600:
            station_entrances[station].append({
                "name": gate, "lon": lon, "lat": lat,
                "entry": "仅出" not in gate, "exit": "仅进" not in gate,
            })

POI_FILES = [
    ("poi_景点公园_top1000.csv", "sight", "景点"),
    ("poi_商场_top1000.csv", "mall", "商场"),
    ("poi_酒店_top1000.csv", "hotel", "酒店"),
    ("poi_学校_top1000.csv", "school", "学校"),
    ("poi_交通枢纽_all.csv", "hub", "交通枢纽"),
]
MALL_NAME = re.compile(r"购物中心|商业中心|购物广场|商业广场|万达广场|恒隆广场|商场|百货|来福士|大悦城|环球港|新世界城|龙之梦|iapm", re.I)
MALL_COMPONENT = re.compile(r"门店|专卖店|分店|品牌店|旗舰店|[（(][^）)]*店[）)]|出入口|停车场|停车库|服务台|暂停营业|已停业")

pois = []
seen = set()
for rel, cat, cat_cn in POI_FILES:
    path = os.path.join(POI_EXPORTS, rel)
    if not os.path.exists(path):
        continue
    with open(path, encoding="utf-8-sig") as f:
        for row in csv.DictReader(f):
            name = (row.get("name") or "").strip()
            loc = (row.get("location") or "").strip()
            if not name or "," not in loc:
                continue
            try:
                lon, lat = [float(x) for x in loc.split(",")]
            except ValueError:
                continue
            if not (120.8 < lon < 122.2 and 30.6 < lat < 31.9):
                continue
            try:
                score = float(row.get("importance_score") or 50)
            except ValueError:
                score = 50
            wlon, wlat = gcj02_to_wgs84(lon, lat)
            key = (name, round(wlon, 4), round(wlat, 4))
            if key in seen:
                continue
            seen.add(key)
            visit = suggested_visit(name, cat, row.get("type") or "")
            entry = {
                "n": name, "c": cat, "lon": wlon, "lat": wlat,
                "d": row.get("adname") or "", "s": int(score),
            }
            if visit is not None:
                entry["visitMin"] = visit
            if cat == "hotel" and row.get("address"):
                entry["address"] = row["address"]
            if cat == "mall":
                source_type = row.get("type") or ""
                entry["mallCenter"] = not MALL_COMPONENT.search(name) and (
                    "购物服务;商场;购物中心" in source_type
                    or ("免税品店" not in source_type and bool(MALL_NAME.search(name)))
                )
            pois.append(entry)

# A terminal's map point may be inside the building. Keep public doors from the
# same terminal as street-routing endpoints when the map point cannot connect.
terminal_doors = collections.defaultdict(list)
for place in pois:
    if place["c"] != "hub":
        continue
    match = re.fullmatch(r"(.*机场\d+号航站楼)(?:\(([^()]+)\)|([^()]+))", place["n"])
    if match:
        label = match[2] or match[3]
        if re.search("出发|到达|出入口", label):
            terminal_doors[match[1]].append({"name": label, "lon": place["lon"], "lat": place["lat"]})
for place in pois:
    if place["c"] == "hub" and place["n"] in terminal_doors:
        place["approaches"] = terminal_doors[place["n"]]

# Small, explicitly curated WGS84 additions selected from the local OSM snapshot.
with open(os.path.join(POI_EXPORTS, "poi_景点公园_补充.csv"), encoding="utf-8-sig") as f:
    for row in csv.DictReader(f):
        lon, lat = float(row["lon"]), float(row["lat"])
        key = (row["name"], round(lon, 4), round(lat, 4))
        if key in seen:
            continue
        seen.add(key)
        pois.append({"n": row["name"], "c": "sight", "lon": lon, "lat": lat, "d": row["district"],
                     "s": int(row["importance_score"]), "visitMin": int(row["visit_min"]),
                     "openingHours": row["opening_hours"], "source": row["source"]})

# 地铁站也进 POI 索引, 便于起终点搜索
for name, st in stations.items():
    pois.append({"n": name, "c": "metro", "lon": st["lon"], "lat": st["lat"],
                 "d": "", "s": 80, "lines": st["lines"]})

# ---------------------------------------------------------------- 6. 输出

nodes = []
for (name, lid), (lon, lat) in node_pt.items():
    nodes.append({
        "id": name + "|" + lid, "st": name, "line": lid,
        "lon": round(lon, 6), "lat": round(lat, 6),
    })

lines_meta = {}
for lid in line_seqs:
    nm, color = LINE_STYLE.get(lid, LINE_STYLE.get(base_line(lid), (lid, "#888888")))
    if lid.endswith("-night"):
        nm += "夜班车"
    lines_meta[lid] = {"name": nm, "color": color, "base": base_line(lid),
                       "loop": lid == "4", "night": lid.endswith("-night")}

graph = {
    "stations": stations,
    "nodes": nodes,
    "edges": all_edges,
    "lines": lines_meta,
    "headway": headway_table,
    "entrances": station_entrances,
    "firstlast": firstlast,
    "route_geom": route_geom,
    "patterns": patterns,
}

network = {
    "type": "FeatureCollection",
    "features": [
        {
            "type": "Feature",
            "properties": {"line": lid, "name": lines_meta[lid]["name"],
                           "color": lines_meta[lid]["color"]},
            "geometry": {"type": "MultiLineString", "coordinates": geom},
        }
        for lid, geom in route_geom.items() if geom
    ],
}

def dump(path, obj, indent=None):
    with open(os.path.join(OUT, path), "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, separators=(",", ":") if indent is None else None)

dump("metro_graph.json", graph)
dump("network.geojson", network)
dump("poi.json", pois)
dump("dining.json", dining_points(os.path.join(POI_EXPORTS, "poi_餐饮_top2000.csv"), gcj02_to_wgs84))

meta = {
    "stations": len(stations),
    "nodes": len(nodes),
    "ride_edges": len(ride_edges),
    "transfer_edges": len(transfer_edges),
    "lines": len(lines_meta),
    "pois": len(pois),
    "missing_transfer": sorted(set(missing)),
    "generated": "build_data.py",
}
dump("meta.json", meta, indent=2)

print(json.dumps(meta, ensure_ascii=False, indent=2))
