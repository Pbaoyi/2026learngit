# -*- coding: utf-8 -*-
"""
Unified Spatial Analysis Service orchestrating:
  - 3D Building Shadow Projection (ShadowEngine)
  - Temporal POI KDE & Nighttime Safety Field (NightSafetyEngine)
  - Moran's I & Getis-Ord Gi* Blind-Spot Diagnostics (SpatialDiagnosticsEngine)
  - Multi-Criteria Dynamic Impedance Routing (PedestrianRouter)
"""
from __future__ import annotations

import json
import re
from datetime import date
from pathlib import Path
from typing import Dict, List, Tuple

import numpy as np
from pyproj import Transformer
from shapely.geometry import LineString, MultiPolygon, Point, Polygon, box
from shapely.ops import unary_union
from shapely.strtree import STRtree

from core.coord_transform import (
    gcj02_to_wgs84,
    geojson_fc_wgs84_to_gcj02,
    wgs84_to_gcj02,
    wgs84_to_gcj02_array,
)
from core.router import PedestrianRouter
from core.safety_kde import NightSafetyEngine
from core.solar_and_shadow import ShadowEngine
from core.spatial_stats import SpatialDiagnosticsEngine

ROOT = Path(__file__).resolve().parent.parent
PROC_DIR = ROOT / "data" / "processed"

TO_UTM = Transformer.from_crs("EPSG:4326", "EPSG:32651", always_xy=True)
TO_WGS = Transformer.from_crs("EPSG:32651", "EPSG:4326", always_xy=True)


def decompose_to_hole_free_polygons(geom, min_hole_area_m2: float = 9000.0) -> List[Polygon]:
    """
    Splits any Polygon/MultiPolygon with LARGE interior holes (>= min_hole_area_m2) into hole-free Polygons.
    Small interior holes (< 9000 m², e.g. narrow median blocks between parallel route variants) are absorbed
    directly so AMap.Buildings receives 1-2 ultra-low-vertex masks instead of 8-10 fragmented polygons!
    """
    if geom is None or geom.is_empty:
        return []
    raw_list = list(geom.geoms) if isinstance(geom, MultiPolygon) else ([geom] if isinstance(geom, Polygon) else [])
    queue: List[Polygon] = []
    for g in raw_list:
        if not isinstance(g, Polygon) or g.is_empty or g.area < 50.0:
            continue
        big_holes = [ring for ring in g.interiors if Polygon(ring).area >= min_hole_area_m2]
        queue.append(Polygon(g.exterior, holes=big_holes))

    simple_polys: List[Polygon] = []
    guard = 0
    while queue and guard < 40:
        guard += 1
        p = queue.pop(0)
        if not isinstance(p, Polygon) or p.is_empty or p.area < 50.0:
            continue
        if len(p.interiors) == 0:
            simple_polys.append(p)
            continue
        # Slice horizontally across the centroid of the first large interior hole
        hole_c = Polygon(p.interiors[0]).centroid
        minx, miny, maxx, maxy = p.bounds
        eps = 0.2
        top_part = p.intersection(box(minx - 5.0, hole_c.y + eps, maxx + 5.0, maxy + 5.0))
        bot_part = p.intersection(box(minx - 5.0, miny - 5.0, maxx + 5.0, hole_c.y - eps))
        for part in (top_part, bot_part):
            if isinstance(part, Polygon) and part.area >= 50.0:
                big_h = [r for r in part.interiors if Polygon(r).area >= min_hole_area_m2]
                queue.append(Polygon(part.exterior, holes=big_h))
            elif isinstance(part, MultiPolygon):
                for sg in part.geoms:
                    if sg.area >= 50.0:
                        big_h = [r for r in sg.interiors if Polygon(r).area >= min_hole_area_m2]
                        queue.append(Polygon(sg.exterior, holes=big_h))
    return simple_polys


_SH_X0, _SH_Y0 = TO_UTM.transform(121.35, 31.14)
_SH_X1, _SH_Y1 = TO_UTM.transform(121.58, 31.30)
SHANGHAI_OUTER_BOX_UTM = box(_SH_X0, _SH_Y0, _SH_X1, _SH_Y1)


def build_disjoint_exterior_theme_polygons(corridor_void_polys: List[Polygon]) -> List[Polygon]:
    """
    Computes hole-free simple polygons covering Shanghai OUTSIDE `corridor_void_polys`
    (`SHANGHAI_OUTER_BOX_UTM \\ unary_union(corridor_void_polys)`).
    Guarantees 0.00 m² overlap with the 60m route corridor while keeping a gentle overlap seam
    ONLY outside the corridor so surrounding AMap native 3D buildings render seamlessly with zero gaps.
    """
    if not corridor_void_polys:
        return [SHANGHAI_OUTER_BOX_UTM]
    void_union = unary_union(corridor_void_polys)
    diff_geom = SHANGHAI_OUTER_BOX_UTM.difference(void_union)
    if diff_geom is None or diff_geom.is_empty:
        return [SHANGHAI_OUTER_BOX_UTM]

    queue: List[Polygon] = list(diff_geom.geoms) if isinstance(diff_geom, MultiPolygon) else (
        [diff_geom] if isinstance(diff_geom, Polygon) else []
    )
    out_polys: List[Polygon] = []
    guard = 0
    while queue and guard < 40:
        guard += 1
        p = queue.pop(0)
        if not isinstance(p, Polygon) or p.is_empty or p.area < 100.0:
            continue
        if len(p.interiors) == 0:
            out_polys.append(p)
            continue
        h0 = Polygon(p.interiors[0])
        _, h_miny, _, h_maxy = h0.bounds
        h_span = max(h_maxy - h_miny, 1.0)
        y_mid = 0.5 * (h_miny + h_maxy)
        ov_half = min(34.0, 0.25 * h_span) if h_span > 30.0 else 0.0
        minx, miny, maxx, maxy = p.bounds
        top_part = p.intersection(box(minx - 5.0, y_mid - ov_half, maxx + 5.0, maxy + 5.0))
        bot_part = p.intersection(box(minx - 5.0, miny - 5.0, maxx + 5.0, y_mid + ov_half))
        for part in (top_part, bot_part):
            if isinstance(part, Polygon) and part.area >= 100.0:
                queue.append(part)
            elif isinstance(part, MultiPolygon):
                for sg in part.geoms:
                    if sg.area >= 100.0:
                        queue.append(sg)
    return out_polys


class SpatialAnalysisService:
    def __init__(self):
        with open(PROC_DIR / "db_summary.json", "r", encoding="utf-8") as f:
            self.db_summary = json.load(f)
        with open(PROC_DIR / "buildings.geojson", "r", encoding="utf-8") as f:
            self.buildings_fc = json.load(f)
        with open(PROC_DIR / "parks_green.geojson", "r", encoding="utf-8") as f:
            self.parks_fc = json.load(f)
        with open(PROC_DIR / "pois_temporal.geojson", "r", encoding="utf-8") as f:
            self.pois_fc = json.load(f)
        with open(PROC_DIR / "network_nodes.geojson", "r", encoding="utf-8") as f:
            self.nodes_fc = json.load(f)
        with open(PROC_DIR / "network_edges.geojson", "r", encoding="utf-8") as f:
            self.edges_fc = json.load(f)
        with open(PROC_DIR / "landmarks.json", "r", encoding="utf-8") as f:
            self.landmarks = json.load(f)

        # Reconstruct metric UTM geometries for fast C-level spatial analysis
        bldg_polys_utm: List[Polygon] = []
        bldg_heights: List[float] = []
        for feat in self.buildings_fc["features"]:
            rings = feat["geometry"]["coordinates"]
            ext = rings[0]
            xs, ys = TO_UTM.transform([c[0] for c in ext], [c[1] for c in ext])
            holes = []
            for h_ring in rings[1:]:
                hx, hy = TO_UTM.transform([c[0] for c in h_ring], [c[1] for c in h_ring])
                holes.append(list(zip(hx, hy)))
            bldg_polys_utm.append(Polygon(list(zip(xs, ys)), holes=holes))
            bldg_heights.append(float(feat["properties"]["height_m"]))

        edge_lines_utm: List[LineString] = []
        edge_lengths = []
        edge_canopy = []
        edge_lit = []
        edge_midpoints = []
        edge_highways = []
        edge_props = []

        for feat in self.edges_fc["features"]:
            p = feat["properties"]
            c0, c1 = feat["geometry"]["coordinates"]
            xs, ys = TO_UTM.transform([c0[0], c1[0]], [c0[1], c1[1]])
            edge_lines_utm.append(LineString([(xs[0], ys[0]), (xs[1], ys[1])]))
            edge_lengths.append(p["length_m"])
            edge_canopy.append(p["canopy_shade"])
            edge_lit.append(p["lit_baseline"])
            edge_midpoints.append([p["mid_x"], p["mid_y"]])
            edge_highways.append(p["highway"])
            edge_props.append(p)

        self.bldg_polys_utm = bldg_polys_utm
        self.bldg_centroids_utm = [p.centroid for p in bldg_polys_utm]
        self.bldg_tree_utm = STRtree(bldg_polys_utm)
        self.edge_midpoints = np.array(edge_midpoints, dtype=float)
        self.shadow_engine = ShadowEngine(
            bldg_polys_utm=bldg_polys_utm,
            bldg_heights=np.array(bldg_heights, dtype=float),
            edge_lines_utm=edge_lines_utm,
            edge_lengths=np.array(edge_lengths, dtype=float),
            edge_canopy_shade=np.array(edge_canopy, dtype=float),
        )
        self.safety_engine = NightSafetyEngine(
            poi_features=self.pois_fc["features"],
            edge_midpoints_utm=self.edge_midpoints,
            edge_lines_utm=edge_lines_utm,
            edge_props=edge_props,
            bldg_polys_utm=bldg_polys_utm,
            bldg_features=self.buildings_fc["features"],
        )
        self.diag_engine = SpatialDiagnosticsEngine(
            edge_midpoints_utm=self.edge_midpoints,
            edge_props=edge_props,
            dist_band_m=95.0,
        )
        self.router = PedestrianRouter(
            node_features=self.nodes_fc["features"],
            edge_features=self.edges_fc["features"],
            poi_xy_utm=self.safety_engine.poi_xy,
        )
        self._diag_cache: Dict[Tuple[str, str, float], dict] = {}
        self._shadow_fc_cache: Dict[Tuple[str, float, float, bool], dict] = {}

        # Precompute GCJ-02 FeatureCollections so frontend overlays align 1:1 with Official Amap 3D Vector Map!
        self.buildings_gcj_fc = geojson_fc_wgs84_to_gcj02(self.buildings_fc)
        self.edges_gcj_fc = geojson_fc_wgs84_to_gcj02(self.edges_fc)
        self.pois_gcj_fc = geojson_fc_wgs84_to_gcj02(self.pois_fc)
        self.landmarks_gcj = []
        for lm in self.landmarks:
            glon, glat = wgs84_to_gcj02(lm["lon"], lm["lat"])
            self.landmarks_gcj.append({**lm, "lon": round(glon, 6), "lat": round(glat, 6)})

        # Build instant offline search catalog (<1ms fuzzy lookup across landmarks, named buildings & 5,277 POIs)
        self._build_search_catalog()
        # Build curated basemap label set (icon POIs + residential compounds, ZERO unit/door numbers like 17号/18号)
        self.clean_map_labels = self._build_clean_map_labels()

        # Pre-warm default startup states so first page load responds in <5ms
        self.get_dynamic_state(14.5)

    def _build_clean_map_labels(self) -> List[dict]:
        """
        Builds a clean, unit-number-free label catalog in GCJ-02 for AMap.LabelsLayer:
          - Keeps icon-prefixed POIs (subway, mall, hospital, school, hotel, office, convenience, cafe, food, bank, park)
          - Keeps residential compounds / historic villa clusters (小区, 新村, 公寓, 别墅, 洋房, 花园, 里弄群)
          - Strictly deletes building/unit/door numbers (17号, 18号, 2号楼, A座, 正门, 停车场, 地铁几号口)
        """
        raw_amap_path = ROOT / "data" / "raw" / "amap_pois_full.json"
        if not raw_amap_path.exists():
            return []

        with open(raw_amap_path, "r", encoding="utf-8") as f:
            pois_by_id = json.load(f).get("pois_by_id", {})

        noise_re = re.compile(
            r"(^\d+[号弄栋幢座层室甲乙丙丁]?$"
            r"|(\d+|[A-Za-z]\d*)号楼"
            r"|\d+[幢栋座](?:$|\))"
            r"|[A-Za-z0-9]{1,3}[座栋区楼]$"
            r"|(?:-|·|\()?(?:东|南|西|北|正|侧|后|东北|西北|东南|西南)\d*门\)?$"
            r"|停车场|停车库|地面停车|地下车库|出入口$|卫生间|公厕|洗手间|垃圾|变电|物业|保安|门卫|售票处|自动扶梯|电梯$|ATM$|自助银行)",
            re.I,
        )
        bare_street_num_re = re.compile(r"^[\u4e00-\u9fa5]{2,8}(?:路|街|道)\d+(?:-\d+)?[号弄]$")
        sub_lane_num_re = re.compile(r"路\d+弄\d+号$")
        subway_exit_re = re.compile(
            r"^(.+?)(?:地铁站|\(地铁站\))?(?:[-·]?\d*[A-Za-z]?号?出?入口|[-·]?\d+[A-Za-z]?号?出?口|\(\d+[A-Za-z]?号?出?口\)|出入口)$"
        )
        homestay_re = re.compile(r"(民宿|管家|青年公寓|酒店式?公寓|服务式?公寓|精品公寓|短租|日租|[A-Za-z]{3,})")
        branch_Clean_re = re.compile(r"\((?:[^()]{1,18}?(?:店|分店|餐厅|支行|营业厅|专卖店|精品店|旗舰店))\)$")

        candidates: List[dict] = []
        subway_stations: Dict[str, List[Tuple[float, float]]] = {}

        for item in pois_by_id.values():
            raw_name = (item.get("name") or "").strip()
            if not raw_name or len(raw_name) < 2:
                continue
            tc = str(item.get("typecode") or "").split("|")[0]
            glon = item.get("gcj_lon")
            glat = item.get("gcj_lat")
            if glon is None or glat is None:
                continue
            glon, glat = float(glon), float(glat)

            # Consolidate subway exits ("静安寺地铁站2号口") into clean single station label ("静安寺")
            if tc.startswith("1505"):
                m_sub = subway_exit_re.match(raw_name)
                st_name = m_sub.group(1) if m_sub else raw_name.replace("(地铁站)", "").replace("地铁站", "")
                st_name = st_name.strip("-· ")
                if st_name:
                    subway_stations.setdefault(st_name, []).append((glon, glat))
                continue

            # Drop bus stops, parking, address-plate codes (19xxxx), and unit/building/gate numbers
            if tc.startswith(("19", "1507", "1509", "20", "99")):
                continue
            if noise_re.search(raw_name) or bare_street_num_re.match(raw_name) or sub_lane_num_re.search(raw_name):
                continue

            # Trim verbose chain branch suffix "(淮海中路店)" while keeping short meaningful campus tags like "(汾阳校区)"
            disp_name = branch_Clean_re.sub("", raw_name).strip()
            if len(disp_name) < 2 or noise_re.search(disp_name) or bare_street_num_re.match(disp_name):
                continue
            if len(disp_name) > 14:
                disp_name = disp_name[:14]

            try:
                rating = float(item.get("rating") or 0.0)
            except (TypeError, ValueError):
                rating = 0.0

            # Classify into: 'compound' (小区建筑群, no icon) OR 10 icon-prefixed POI categories
            cat = None
            rank = 3
            min_zoom = 16.6

            if tc.startswith("1203"):
                # Residential compound / historic villa cluster: filter out bare address strings & Airbnb homestays
                if homestay_re.search(disp_name):
                    continue
                if re.search(r"(小区|公寓|别墅|新村|花园|洋房|苑|庭|园|里|坊|村|大楼|大厦|公馆|豪庭|名苑)", disp_name):
                    cat = "compound"
                    rank = 5
                    min_zoom = 15.8
                else:
                    continue
            elif tc.startswith(("0601", "0610")):
                # Skip duplicate mall sub-zone wing names like "静安嘉里中心北区商场" if main mall exists
                if re.search(r"(东区|西区|南区|北区)(?:商场)?$", disp_name) and len(disp_name) > 6:
                    continue
                cat = "mall"
                rank = 9
                min_zoom = 14.5
            elif tc.startswith(("0901", "0902")):
                cat = "hospital"
                rank = 9 if "医院" in disp_name else 6
                min_zoom = 14.8 if "医院" in disp_name else 16.3
            elif tc.startswith("0906"):
                cat = "hospital"
                rank = 4
                min_zoom = 16.8
            elif tc.startswith(("14", "1301")):
                cat = "school"
                is_major_edu = bool(re.search(r"(大学|学院|中学|小学|图书馆|博物馆|剧院|音乐厅|展览|文化广场|艺术)", disp_name))
                rank = 8 if is_major_edu else 5
                min_zoom = 14.8 if is_major_edu else 16.4
            elif tc.startswith("11"):
                cat = "park"
                rank = 8
                min_zoom = 14.8
            elif tc.startswith("1001"):
                cat = "hotel"
                rank = 7
                min_zoom = 15.6
            elif tc.startswith("1002"):
                cat = "hotel"
                rank = 4
                min_zoom = 16.8
            elif tc.startswith(("1201", "1202")):
                cat = "office"
                rank = 7
                min_zoom = 15.7
            elif tc.startswith(("0602", "0604")):
                cat = "convenience"
                rank = 5
                min_zoom = 16.4
            elif tc.startswith(("0505", "0506", "0507", "0508", "0509")) or "酒" in str(item.get("type", "")):
                cat = "cafe"
                rank = 5 if rating >= 4.4 else 4
                min_zoom = 16.4 if rating >= 4.4 else 16.9
            elif tc.startswith("05"):
                cat = "food"
                rank = 5 if rating >= 4.5 else 3
                min_zoom = 16.4 if rating >= 4.5 else 17.0
            elif tc.startswith("1601"):
                cat = "bank"
                rank = 4
                min_zoom = 16.7
            elif tc.startswith("06"):
                cat = "mall"
                rank = 5 if rating >= 4.5 else 3
                min_zoom = 16.5 if rating >= 4.5 else 17.1
            elif tc.startswith("08"):
                cat = "school"
                rank = 4
                min_zoom = 16.8
            else:
                continue

            candidates.append({
                "name": disp_name,
                "cat": cat,
                "rank": rank,
                "min_zoom": min_zoom,
                "rating": rating,
                "lon": round(glon, 6),
                "lat": round(glat, 6),
            })

        # Add consolidated subway station master icons (highest priority!)
        for st_name, coords in subway_stations.items():
            arr = np.asarray(coords, dtype=float)
            candidates.append({
                "name": f"{st_name}(地铁站)",
                "cat": "subway",
                "rank": 10,
                "min_zoom": 13.8,
                "rating": 5.0,
                "lon": round(float(np.mean(arr[:, 0])), 6),
                "lat": round(float(np.mean(arr[:, 1])), 6),
            })

        # Sort by importance (rank desc, rating desc, shorter cleaner name first) and spatially thin (~26m grid + same-name 120m dedup)
        candidates.sort(key=lambda x: (-x["rank"], -x["rating"], len(x["name"])))
        kept_labels: List[dict] = []
        occupied_cells = set()
        name_cells = set()

        for c in candidates:
            # Uniform ~32m spatial grid cell so high-rank POIs/compounds cleanly suppress crowded low-rank duplicates
            gx = int(round(c["lon"] / 0.00032))
            gy = int(round(c["lat"] / 0.00028))
            nm_key = (c["name"].lower(), int(round(c["lon"] / 0.0014)), int(round(c["lat"] / 0.0012)))
            if nm_key in name_cells:
                continue
            if c["rank"] < 8 and (gx, gy) in occupied_cells:
                continue
            name_cells.add(nm_key)
            occupied_cells.add((gx, gy))
            kept_labels.append({
                "n": c["name"],
                "c": c["cat"],
                "r": c["rank"],
                "z": c["min_zoom"],
                "p": [c["lon"], c["lat"]],
            })

        return kept_labels

    def _build_search_catalog(self) -> None:
        catalog: List[dict] = []
        seen = set()

        for lm in self.landmarks_gcj:
            nm = (lm.get("name") or "").strip()
            if not nm:
                continue
            key = (nm.lower(), round(lm["lon"], 3), round(lm["lat"], 3))
            seen.add(key)
            catalog.append({
                "name": nm,
                "name_low": nm.lower(),
                "subtitle": "核心预设地标",
                "kind": "landmark",
                "prio": 0,
                "lon": lm["lon"],
                "lat": lm["lat"],
            })

        generic_prefixes = ("石库门", "衡复", "静安居住", "街区建筑", "里弄住宅", "院落辅楼", "无名")
        bldg_by_name: Dict[str, Tuple[float, dict]] = {}
        for feat in self.buildings_gcj_fc["features"]:
            p = feat["properties"]
            nm = (p.get("name") or "").strip()
            if not nm or "#" in nm or any(nm.startswith(gp) for gp in generic_prefixes):
                continue
            ring = feat["geometry"]["coordinates"][0]
            if not ring:
                continue
            area_val = float(p.get("area_m2") or 0.0)
            nl = nm.lower()
            if nl in bldg_by_name and bldg_by_name[nl][0] >= area_val:
                continue
            arr = np.asarray(ring, dtype=float)
            clon = round(float(np.mean(arr[:, 0])), 6)
            clat = round(float(np.mean(arr[:, 1])), 6)
            bldg_by_name[nl] = (area_val, {
                "name": nm,
                "name_low": nl,
                "subtitle": f"{p.get('bldg_class_zh', '三维建筑')} · {p.get('height_m', 12)}m",
                "kind": "building",
                "prio": 1,
                "lon": clon,
                "lat": clat,
            })

        for nl, (_, rec) in bldg_by_name.items():
            key = (nl, round(rec["lon"], 2), round(rec["lat"], 2))
            if key not in seen:
                seen.add(key)
                catalog.append(rec)

        for feat in self.pois_gcj_fc["features"]:
            p = feat["properties"]
            nm = (p.get("name") or "").strip()
            if not nm:
                continue
            lon, lat = feat["geometry"]["coordinates"]
            key = (nm.lower(), round(lon, 3), round(lat, 3))
            if key in seen:
                continue
            seen.add(key)
            catalog.append({
                "name": nm,
                "name_low": nm.lower(),
                "subtitle": p.get("archetype") or "沿街设施 POI",
                "kind": "poi",
                "prio": 2,
                "lon": round(float(lon), 6),
                "lat": round(float(lat), 6),
            })

        self.search_catalog = catalog

    def search_places(self, query: str, limit: int = 10) -> List[dict]:
        q = (query or "").strip().lower()
        if not q:
            return [
                {k: v for k, v in item.items() if k not in ("name_low", "prio")}
                for item in self.search_catalog[: min(limit, 8)]
            ]
        tokens = [t for t in q.split() if t]
        scored = []
        for item in self.search_catalog:
            nl = item["name_low"]
            if all(t in nl for t in tokens):
                exact_bonus = 0 if nl == q else (1 if nl.startswith(q) else 2)
                scored.append((exact_bonus, item["prio"], len(nl), item))
        scored.sort(key=lambda x: (x[0], x[1], x[2]))
        return [
            {k: v for k, v in rec[3].items() if k not in ("name_low", "prio")}
            for rec in scored[:limit]
        ]

    def get_route_corridor_bundle(
        self,
        wgs_routes_coords: List[List[List[float]]],
        hour_local: float,
        target_date: date = date(2026, 7, 15),
        active_poi_mask: np.ndarray | None = None,
        buffer_m: float = 60.0,
    ) -> dict:
        """
        Extracts ONLY the 60m corridor around planned routes:
          - `corridor_masks`: hole-free simple GCJ-02 polygon rings to hide Amap native white buildings
          - `corridor_buildings`: ~200-350 fine 3-Tier Fused 3D buildings inside the corridor
          - `corridor_shadows`: real-time 2.5D ground shadows cast ONLY by those corridor buildings (<2ms!)
          - `corridor_pois`: active open street-level POIs along the corridor
        """
        route_lines_utm = []
        for coords in wgs_routes_coords:
            if len(coords) >= 2:
                arr = np.asarray(coords, dtype=float)
                xs, ys = TO_UTM.transform(arr[:, 0], arr[:, 1])
                route_lines_utm.append(LineString(np.column_stack([xs, ys])))

        if not route_lines_utm:
            return {
                "corridor_masks": [],
                "exterior_masks": [],
                "corridor_buildings": {"type": "FeatureCollection", "features": []},
                "corridor_shadows": {"type": "FeatureCollection", "features": []},
                "corridor_pois": {"type": "FeatureCollection", "features": []},
            }

        corridor_utm = unary_union(route_lines_utm).buffer(buffer_m, cap_style=1, join_style=1).simplify(2.5, preserve_topology=True)

        # 1. Select fine 3D buildings along the 60m corridor via R-tree
        cand_b = self.bldg_tree_utm.query(corridor_utm, predicate="intersects")
        selected_b_idxs = []
        for bi in cand_b:
            bi = int(bi)
            bp = self.bldg_polys_utm[bi]
            if corridor_utm.contains(self.bldg_centroids_utm[bi]) or (
                corridor_utm.intersection(bp).area / max(bp.area, 1.0) >= 0.30
            ):
                selected_b_idxs.append(bi)

        corridor_bldg_feats = [self.buildings_gcj_fc["features"][bi] for bi in selected_b_idxs]

        # 2. Build a guaranteed positive-margin (~45-65 pts) hole-free cutout envelope around all selected corridor buildings!
        # Post-simplification outward mitered buffer (+6.5m) guarantees 100% of street-corner & long lane slabs (e.g. 永康路/长寿里/兴顺东里)
        # sit strictly inside the cutout mask with >=10m margin, preventing any AMap native 3D double-render overlap!
        mask_pieces = [corridor_utm.buffer(8.0, quad_segs=2)] + [
            self.bldg_polys_utm[bi].buffer(11.0, quad_segs=2, join_style=2) for bi in selected_b_idxs
        ]
        raw_union_utm = unary_union(mask_pieces)
        smoothed_mask_utm = (
            raw_union_utm
            .simplify(7.5, preserve_topology=True)
            .buffer(6.5, quad_segs=2, join_style=2)
            .simplify(2.5, preserve_topology=True)
        )
        hole_free_polys = decompose_to_hole_free_polygons(smoothed_mask_utm, min_hole_area_m2=14000.0)

        corridor_masks_gcj = []
        simp_corridor_polys_utm: List[Polygon] = []
        for hp in hole_free_polys:
            simp_hp = hp.simplify(2.2, preserve_topology=True)
            if not isinstance(simp_hp, Polygon) or simp_hp.is_empty:
                continue
            c_arr = np.asarray(simp_hp.exterior.coords, dtype=float)
            if len(c_arr) >= 4:
                simp_corridor_polys_utm.append(simp_hp)
                wlons, wlats = TO_WGS.transform(c_arr[:, 0], c_arr[:, 1])
                glons, glats = wgs84_to_gcj02_array(np.asarray(wlons), np.asarray(wlats))
                corridor_masks_gcj.append(np.round(np.column_stack([glons, glats]), 6).tolist())

        # Strictly disjoint exterior theme polygons (SHANGHAI_OUTER_BOX \ corridor_masks)
        # so no visible:true area in AMap.Buildings EVER overlaps any Loca corridor building!
        exterior_polys_utm = build_disjoint_exterior_theme_polygons(simp_corridor_polys_utm)
        exterior_masks_gcj = []
        for ep in exterior_polys_utm:
            ec_arr = np.asarray(ep.exterior.coords, dtype=float)
            if len(ec_arr) >= 4:
                ewlons, ewlats = TO_WGS.transform(ec_arr[:, 0], ec_arr[:, 1])
                eglons, eglats = wgs84_to_gcj02_array(np.asarray(ewlons), np.asarray(ewlats))
                exterior_masks_gcj.append(np.round(np.column_stack([eglons, eglats]), 6).tolist())

        # 3. Fast real-time 2.5D shadows ONLY for significant corridor buildings (~2ms, minimal alpha overdraw!)
        from core.solar_and_shadow import _project_concave_building, compute_solar_position
        from shapely.affinity import translate
        import shapely

        q_hour = round((hour_local % 24.0) * 4) / 4.0
        solar = compute_solar_position(q_hour, target_date=target_date)
        shad_feats = []
        if solar.is_daylight and selected_b_idxs:
            ring_arrays = []
            ring_hs = []
            ring_lens = []
            for bi in selected_b_idxs:
                h = float(self.shadow_engine.bldg_heights[bi])
                if h < 10.5 or (h * solar.shadow_length_factor) < 4.0:
                    continue
                bp_s = self.shadow_engine.bldg_polys[bi]
                dx = h * solar.dx_per_meter
                dy = h * solar.dy_per_meter
                if self.shadow_engine.convex_mask[bi]:
                    sh = shapely.convex_hull(shapely.geometrycollections([bp_s, translate(bp_s, xoff=dx, yoff=dy)]))
                else:
                    sh = _project_concave_building(bp_s, dx, dy)
                if sh is None or sh.is_empty:
                    continue
                poly_s = max(sh.geoms, key=lambda g: g.area) if isinstance(sh, MultiPolygon) else sh
                if isinstance(poly_s, Polygon):
                    sp = poly_s.simplify(1.8, preserve_topology=True)
                    if isinstance(sp, Polygon) and not sp.is_empty:
                        ca = np.asarray(sp.exterior.coords, dtype=float)
                        if len(ca) >= 4:
                            ring_arrays.append(ca)
                            ring_hs.append(round(h, 1))
                            ring_lens.append(len(ca))
            if ring_arrays:
                all_xy = np.vstack(ring_arrays)
                wlons, wlats = TO_WGS.transform(all_xy[:, 0], all_xy[:, 1])
                glons, glats = wgs84_to_gcj02_array(np.asarray(wlons), np.asarray(wlats))
                all_ll = np.round(np.column_stack([glons, glats]), 6).tolist()
                cur = 0
                for hv, rl in zip(ring_hs, ring_lens):
                    shad_feats.append({
                        "type": "Feature",
                        "properties": {"h": hv},
                        "geometry": {"type": "Polygon", "coordinates": [all_ll[cur : cur + rl]]},
                    })
                    cur += rl

        # 4. Active open POIs within 66m of planned routes
        poi_corridor = corridor_utm.buffer(6.0)
        minx, miny, maxx, maxy = poi_corridor.bounds
        poi_xy = self.safety_engine.poi_xy
        in_box = np.where(
            (poi_xy[:, 0] >= minx) & (poi_xy[:, 0] <= maxx) & (poi_xy[:, 1] >= miny) & (poi_xy[:, 1] <= maxy)
        )[0]
        corridor_poi_feats = []
        for pi in in_box:
            pi = int(pi)
            if active_poi_mask is not None and not active_poi_mask[pi]:
                continue
            if poi_corridor.contains(Point(poi_xy[pi, 0], poi_xy[pi, 1])):
                corridor_poi_feats.append(self.pois_gcj_fc["features"][pi])

        return {
            "corridor_bldg_count": len(corridor_bldg_feats),
            "corridor_poi_count": len(corridor_poi_feats),
            "corridor_masks": corridor_masks_gcj,
            "exterior_masks": exterior_masks_gcj,
            "corridor_buildings": {"type": "FeatureCollection", "features": corridor_bldg_feats},
            "corridor_shadows": {"type": "FeatureCollection", "features": shad_feats},
            "corridor_pois": {"type": "FeatureCollection", "features": corridor_poi_feats},
        }

    def get_shadow_geojson(
        self, hour_local: float, target_date: date = date(2026, 7, 15), min_height_m: float = 12.0, to_gcj02: bool = True
    ) -> dict:
        q_hour = round((hour_local % 24.0) * 4) / 4.0
        cache_key = (target_date.isoformat(), q_hour, round(min_height_m, 1), to_gcj02)
        if cache_key in self._shadow_fc_cache:
            return self._shadow_fc_cache[cache_key]

        solar, shadows_utm = self.shadow_engine.generate_shadow_polygons_utm(q_hour, target_date=target_date)
        features = []
        if solar.is_daylight and len(shadows_utm) > 0:
            ring_Arrays = []
            ring_heights = []
            ring_lengths = []

            min_reach_m = 4.5
            factor = max(solar.shadow_length_factor, 0.05)
            for sh, h in zip(shadows_utm, self.shadow_engine.bldg_heights):
                if h < min_height_m or (h * factor) < min_reach_m or sh is None or sh.is_empty:
                    continue
                poly = max(sh.geoms, key=lambda g: g.area) if isinstance(sh, MultiPolygon) else sh
                if not isinstance(poly, Polygon):
                    continue
                simp = poly.simplify(1.6, preserve_topology=True)
                if not isinstance(simp, Polygon) or simp.is_empty:
                    continue
                c_arr = np.asarray(simp.exterior.coords, dtype=float)
                if len(c_arr) >= 4:
                    ring_Arrays.append(c_arr)
                    ring_heights.append(round(float(h), 1))
                    ring_lengths.append(len(c_arr))

            if ring_Arrays:
                # Single vectorized C-level coordinate transformation across all shadow vertices!
                all_xy = np.vstack(ring_Arrays)
                lons, lats = TO_WGS.transform(all_xy[:, 0], all_xy[:, 1])
                lons = np.asarray(lons, dtype=float)
                lats = np.asarray(lats, dtype=float)
                if to_gcj02:
                    lons, lats = wgs84_to_gcj02_array(lons, lats)
                all_lonlat = np.round(np.column_stack([lons, lats]), 6).tolist()

                cursor = 0
                for h_val, r_len in zip(ring_heights, ring_lengths):
                    ring_coords = all_lonlat[cursor : cursor + r_len]
                    cursor += r_len
                    features.append({
                        "type": "Feature",
                        "properties": {"h": h_val},
                        "geometry": {"type": "Polygon", "coordinates": [ring_coords]},
                    })

        out = {
            "solar": solar.__dict__,
            "geojson": {"type": "FeatureCollection", "features": features},
        }
        if len(self._shadow_fc_cache) > 48:
            self._shadow_fc_cache.pop(next(iter(self._shadow_fc_cache)))
        self._shadow_fc_cache[cache_key] = out
        return out

    def get_dynamic_state(self, hour_local: float, target_date: date = date(2026, 7, 15)) -> dict:
        solar, bldg_shade, total_shade = self.shadow_engine.compute_edge_shade_ratios(
            hour_local, target_date=target_date
        )
        is_summer = 4 <= target_date.month <= 9
        safety_res = self.safety_engine.compute_safety_scores(hour_local, is_summer=is_summer)
        return {
            "solar": solar.__dict__,
            "bldg_shade": bldg_shade,
            "total_shade": total_shade,
            "safety_index": safety_res["safety_index"],
            "physical_illuminance": safety_res["physical_illuminance"],
            "building_light_spill": safety_res["building_light_spill"],
            "dim_segment_pct": safety_res["dim_segment_pct"],
            "kde_vitality": safety_res["kde_vitality"],
            "active_poi_count": safety_res["active_poi_count"],
            "total_poi_count": safety_res["total_poi_count"],
            "active_by_category": safety_res["active_by_category"],
            "active_poi_mask": safety_res["active_poi_mask"],
        }

    def get_spatial_diagnostics(
        self,
        diag_type: str = "sun_exposure",
        hour_local: float = 13.5,
        target_date: date = date(2026, 7, 15),
        intervene_streets: List[str] | None = None,
    ) -> dict:
        q_hour = round(hour_local * 2) / 2.0
        base_key = (diag_type, target_date.isoformat(), q_hour)
        if base_key not in self._diag_cache:
            state = self.get_dynamic_state(q_hour, target_date=target_date)
            if diag_type == "sun_exposure":
                base_vals = 1.0 - state["total_shade"]
            else:
                base_vals = state["safety_index"]
            base_res = self.diag_engine.run_full_diagnosis(base_vals, mode=diag_type)
            self._diag_cache[base_key] = {
                "diag_type": diag_type,
                "hour_local": q_hour,
                "global_moran": base_res["global_moran"],
                "summary_counts": base_res["summary_counts"],
                "priority_interventions": base_res["priority_interventions"],
                "edge_gi_z": np.round(base_res["gi_z"], 2).tolist(),
                "edge_lisa": base_res["lisa_labels"],
                "renewal_effect": None,
            }

        base_out = self._diag_cache[base_key]
        clean_streets = sorted({s.strip() for s in (intervene_streets or []) if s and s.strip()})
        if not clean_streets:
            return base_out

        # Simulate urban micro-renewal corridor intervention (street + 42m adjacent sidewalk/curb sub-segments)
        from scipy.spatial import cKDTree

        state = self.get_dynamic_state(q_hour, target_date=target_date)
        edge_names = [f["properties"]["name"] for f in self.edges_fc["features"]]
        edge_lens = np.array([float(f["properties"]["length_m"]) for f in self.edges_fc["features"]], dtype=float)
        target_set = set(clean_streets)
        named_mask = np.array([nm in target_set for nm in edge_names], dtype=bool)

        if not np.any(named_mask):
            return base_out

        # Include immediate unnamed intersection/sidewalk sub-segments within 42m of the retrofitted street corridor
        st_tree = cKDTree(self.edge_midpoints[named_mask])
        dists, _ = st_tree.query(self.edge_midpoints, k=1, distance_upper_bound=42.0)
        corridor_mask = named_mask | np.isfinite(dists)

        if diag_type == "sun_exposure":
            mod_shade = state["total_shade"].copy()
            mod_shade[corridor_mask] = np.maximum(mod_shade[corridor_mask], 0.88)
            mod_vals = 1.0 - mod_shade
            before_prob = base_out["summary_counts"]["gi_hotspot_95_segments"]
        else:
            mod_safety = state["safety_index"].copy()
            mod_safety[corridor_mask] = np.maximum(mod_safety[corridor_mask], 0.88)
            mod_vals = mod_safety
            before_prob = base_out["summary_counts"]["gi_coldspot_95_segments"]

        # Fast exact matrix Gi* & Global Moran's I (<15ms!)
        sim_gi_z = self.diag_engine.getis_ord_gi_star(mod_vals)
        sim_moran = self.diag_engine.global_morans_i(mod_vals)
        sim_hot_95 = int(np.sum(sim_gi_z >= 1.96))
        sim_cold_95 = int(np.sum(sim_gi_z <= -1.96))
        after_prob = sim_hot_95 if diag_type == "sun_exposure" else sim_cold_95

        base_z_arr = np.asarray(base_out["edge_gi_z"], dtype=float)
        street_after_map = {}
        for st_name in clean_streets:
            sm = np.array([nm == st_name for nm in edge_names], dtype=bool)
            if np.any(sm):
                street_after_map[st_name] = round(float(np.mean(sim_gi_z[sm])), 2)

        enriched_interventions = []
        for item in base_out["priority_interventions"]:
            sn = item["street_name"]
            enriched_interventions.append({
                **item,
                "intervened": sn in target_set,
                "after_gi_z": street_after_map.get(sn, item["mean_gi_z"]),
            })

        sim_summary = {
            **base_out["summary_counts"],
            "gi_hotspot_95_segments": sim_hot_95,
            "gi_coldspot_95_segments": sim_cold_95,
        }

        return {
            "diag_type": diag_type,
            "hour_local": q_hour,
            "global_moran": sim_moran,
            "summary_counts": sim_summary,
            "priority_interventions": enriched_interventions,
            "edge_gi_z": np.round(sim_gi_z, 2).tolist(),
            "edge_lisa": base_out["edge_lisa"],
            "renewal_effect": {
                "streets": clean_streets,
                "intervened_length_m": round(float(np.sum(edge_lens[named_mask])), 1),
                "corridor_length_m": round(float(np.sum(edge_lens[corridor_mask])), 1),
                "before_problem_segments": int(before_prob),
                "after_problem_segments": int(after_prob),
                "reduced_segments": int(max(0, before_prob - after_prob)),
                "mean_z_before": round(float(np.mean(base_z_arr[named_mask])), 2),
                "mean_z_after": round(float(np.mean(sim_gi_z[named_mask])), 2),
            },
        }
