"""CityDNA · Phase 1 车行路网。继承 demo 的本地苏州分支、镜像、方向分箱与配色。

OSMnx 2.1 负责 drive 过滤、网络拓扑简化。长度在 UTM 正方形内裁切后量测，
断头路按缓冲网络里的真实节点计数，展示用的圆形遮罩不参与统计。
"""

import gzip
import hashlib
import json
import math
import os
from collections import Counter
from pathlib import Path
from tempfile import NamedTemporaryFile

import numpy as np
import requests
from PIL import Image, ImageDraw
from pyproj import Transformer
from shapely.geometry import box
from requests import Session as SourceSession
HOSTS=("overpass.openstreetmap.fr","lz4.overpass-api.de","overpass-api.de","overpass.kumi.systems")

ROOT = Path(__file__).resolve().parents[1]
CACHE = ROOT / "cache" / "roads"
SOURCE = ROOT / "inputs"
SUZHOU = SOURCE / "suzhou_roads.gpkg"
MIRRORS = HOSTS


def _validate(payload):
    if payload.get("remark") or not payload.get("elements"):
        raise ValueError("Overpass 返回空数据或附带错误")
    if not any(e.get("type") == "way" for e in payload["elements"]):
        raise ValueError("Overpass 未返回道路")


def _write_cache(path, record):
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=path.parent, delete=False) as f:
        tmp = Path(f.name)
        f.write(gzip.compress(json.dumps(record, separators=(",", ":")).encode(), compresslevel=4))
    os.replace(tmp, path)


def _fetch(city, epsg, width_m, window, offline=False):
    """先查本项目原始缓存，最后向四个镜像发有界请求。"""
    import osmnx as ox

    lon, lat = city["lon"], city["lat"]
    drive = ox._overpass._get_network_filter("drive")
    # 同一中心的 3 km 窗口复用标准窗，5 km 需单独扩展，禁止拿小窗外推。
    span = max(3600, width_m)
    key = hashlib.sha256(f"{lon}|{lat}|{epsg}|{span:g}|{drive}".encode()).hexdigest()[:16]
    path = CACHE / f"{city['id']}_{span:g}_{key}.json.gz"
    if path.exists():
        try:
            record = json.loads(gzip.decompress(path.read_bytes()))
            _validate(record["osm"])
            if record["key"] == key:
                return record
        except (ValueError, KeyError, OSError, EOFError, TypeError, AttributeError):
            print(f"[OSM] {city['id']} 缓存损坏，重新获取", flush=True)

    def store(payload, host, query, origin):
        _validate(payload)
        record = dict(osm=payload, host=host, query=query, origin=origin, key=key)
        _write_cache(path, record)
        return record

    if offline:
        raise RuntimeError(f"{city['id']} 缺少可用的本地路网数据。离线检查不会访问镜像。")
    tf = Transformer.from_crs(epsg, 4326, always_xy=True)
    halo = 500 + (span - width_m) / 2
    w, s, e, n = tf.transform_bounds(*window.buffer(halo).bounds)
    query = f"[out:json][timeout:35];(way{drive}({s:.7f},{w:.7f},{n:.7f},{e:.7f});>;);out;"
    errors = []
    for host in MIRRORS:
        try:
            with SourceSession() as connection:
                response = connection.post(
                    f"https://{host}/api/interpreter", data={"data": query},
                    headers={"User-Agent": "CityDNA/1.0 (urban morphology coursework)"},
                    timeout=(5, 50),
                )
            response.raise_for_status()
            return store(response.json(), host, query, "overpass")
        except (requests.RequestException, ValueError, KeyError) as exc:
            status = getattr(getattr(exc, "response", None), "status_code", None)
            why = f"HTTP {status}" if status else type(exc).__name__
            errors.append(f"{host} {why}")
            print(f"[OSM] {city['id']} {errors[-1]}", flush=True)
    raise RuntimeError(f"{city['id']} OSM 四个镜像均不可用 | " + " | ".join(errors))


def _edges(city, epsg, width_m, window, offline=False):
    """保留缓冲网络的原始端点与立交拓扑。两方向共用同一几何时物理道路只计一次。"""
    if city["id"].startswith("suzhou_") and SUZHOU.is_file():
        import pyogrio

        crs = pyogrio.read_info(SUZHOU)["crs"]
        bbox = Transformer.from_crs(epsg, crs, always_xy=True).transform_bounds(
            *window.buffer(500).bounds
        )
        edges = pyogrio.read_dataframe(
            SUZHOU, bbox=bbox, columns=["u", "v", "highway", "access", "service"]
        ).to_crs(epsg=epsg)
        wrong = edges.highway.str.contains(
            "footway|pedestrian|steps|cycleway|bridleway|path|track|service|construction|proposed",
            na=True,
        ) | edges.access.isin(["private", "no"]) | edges.service.isin(
            ["alley", "driveway", "emergency_access", "parking", "parking_aisle", "private"]
        )
        edges = edges.loc[~wrong].copy()
        source = {"origin": "local_gpkg", "file": SUZHOU.name, "crs": crs}
    else:
        import osmnx as ox

        record = _fetch(city, epsg, width_m, window, offline=offline)
        payload = record["osm"]
        graph = ox.graph._create_graph([payload], bidirectional=False)
        # 不按窗口先截断，不裁至最大连通分量，以保留隔水路网与真实断头路。
        graph = ox.simplification.simplify_graph(graph, remove_rings=False)
        edges = ox.graph_to_gdfs(graph, nodes=False).reset_index().to_crs(epsg=epsg)
        if "access" in edges:
            edges = edges.loc[~edges.access.isin(["no", "private"])].copy()
        source = {
            "origin": record["origin"], "host": record["host"], "cache_key": record["key"],
            "timestamp": payload.get("osm3s", {}).get("timestamp_osm_base"),
        }
    assert edges.crs.to_epsg() == epsg
    edges["lo"] = np.minimum(edges.u, edges.v)
    edges["hi"] = np.maximum(edges.u, edges.v)
    edges["shape_key"] = edges.geometry.normalize().to_wkb()
    return edges.drop_duplicates(["lo", "hi", "shape_key"]), source


def _render(lines, bounds):
    """复用 demo 的分级配色和抗锯齿圆盘，主路最后绘制。"""
    xmin, ymin, xmax, ymax = bounds
    size = 1024
    img = Image.new("RGBA", (size, size), (18, 22, 30, 255))
    draw = ImageDraw.Draw(img)
    styles = [((148, 163, 184), 2), ((226, 232, 240), 3), ((245, 158, 11), 5)]
    for level, line in sorted(lines, key=lambda item: item[0]):
        color, width = styles[level]
        points = [((x-xmin)*size/(xmax-xmin), (ymax-y)*size/(ymax-ymin)) for x, y in line.coords]
        draw.line(points, fill=color, width=width)
    mask = Image.new("L", img.size, 0)
    ImageDraw.Draw(mask).ellipse((6, 6, size-6, size-6), fill=255)
    img.putalpha(mask)
    draw.ellipse((4, 4, size-6, size-6), outline=(245, 240, 232, 220), width=6)
    return img.resize((512, 512), Image.Resampling.LANCZOS)


def build_roads(city, width_m=3600, *, offline=False):
    """返回 512×512 RGBA 与可序列化的指标字典。rose 为从北顺时针的 36 个百分比。"""
    if width_m <= 0:
        raise ValueError("窗口宽度必须为正")
    lon, lat = city["lon"], city["lat"]
    epsg = 32600 + int((lon + 180) / 6) + 1
    assert epsg == int(city["epsg"]), f"{city['id']} UTM 不匹配"
    cx, cy = Transformer.from_crs(4326, epsg, always_xy=True).transform(lon, lat)
    h = width_m / 2
    window = box(cx-h, cy-h, cx+h, cy+h)
    edges, source = _edges(city, epsg, width_m, window, offline=offline)
    degrees = Counter()
    inside = set()
    bearings = np.zeros(36, dtype=float)
    lines = []
    total = 0.0
    from shapely import get_parts

    for row in edges.itertuples():
        geom = row.geometry
        for node, (x, y) in ((row.u, geom.coords[0]), (row.v, geom.coords[-1])):
            degrees[node] += 1
            if abs(x-cx) <= h and abs(y-cy) <= h:
                inside.add(node)
        highway = str(row.highway)
        level = (2 if any(k in highway for k in ("motorway", "trunk", "primary"))
                 else 1 if any(k in highway for k in ("secondary", "tertiary")) else 0)
        for chunk in get_parts(geom.intersection(window)):
            if chunk.geom_type != "LineString" or chunk.length <= 0:
                continue
            lines.append((level, chunk))
            total += chunk.length
            x0, y0 = chunk.coords[0]
            x1, y1 = chunk.coords[-1]
            dx, dy = x1-x0, y1-y0
            if math.hypot(dx, dy) < 5:  # 原型门限，仅用于方向，不影响路长
                continue
            k = int((math.degrees(math.atan2(dx, dy)) % 360 + 5) // 10) % 36
            bearings[k] += chunk.length
            bearings[(k+18) % 36] += chunk.length
    if not inside or not lines or bearings.sum() <= 0:
        raise ValueError(f"{city['id']} 无有效车行网络，禁止以零值代替")
    p = bearings / bearings.sum()
    nz = p[p > 0]
    entropy = float(-np.sum(nz * np.log(nz)))
    order = 1 - (entropy - math.log(4)) / (math.log(36) - math.log(4))
    ends = sum(degrees[node] == 1 for node in inside)
    assert np.allclose(p[:18], p[18:]) and np.isclose(p.sum(), 1)
    source.update({"epsg": epsg, "width_m": width_m, "nodes": len(inside), "dead_ends": ends,
                   "clipped_segments": len(lines), "length_m": total,
                   "attribution": "© OpenStreetMap contributors, ODbL"})
    return _render(lines, window.bounds), {
        "grid_order": order, "road_density": total * 1000 / width_m**2,
        "dead_end_pct": 100 * ends / len(inside), "entropy": entropy, "rose": (100*p).tolist(),
        "road_source": source,
    }
