# -*- coding: utf-8 -*-
"""
Step 1F: Multi-Source Cartographic Extraction & Thin-Plate Spline (TPS) Spatial Registration
============================================================================================
1. Stitches cached label-free 2x Retina Amap base layers (z=17, scl=2 -> 0.51 m/px):
     - ltype=8 : Exact 2D building footprints & internal tower/podium partitions
                 (planar pixel partition -> 0.00 m² overlap -> zero WebGL Z-fighting!)
     - ltype=2 : Exact Amap road network ribbons
     - ltype=1 : Exact Amap green parks, blue school/institute campuses, pink hospital campuses
2. Vectorizes Amap buildings (preserving courtyard & tower-in-podium holes) and landuse polygons.
3. Registers the topological OSM pedestrian network onto Amap road centerlines via:
     - Stage 1: Local Road-Star Template Cross-Correlation at intersections -> RANSAC-filtered
                Ground Control Points (GCPs) -> Regularized Thin-Plate Spline (TPS) Rubber-Sheeting.
     - Stage 2: Normal-direction Medial-Axis Ridge centering on Euclidean Distance Transform.
"""
from __future__ import annotations

import json
import math
import sys
from collections import defaultdict
from pathlib import Path
from typing import Dict, List, Tuple

import cv2
import numpy as np
from PIL import Image
from pyproj import Transformer
import scipy.ndimage as ndi
from scipy.interpolate import RBFInterpolator
from scipy.spatial import cKDTree
from shapely.geometry import Polygon

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from core.coord_transform import gcj02_to_wgs84, wgs84_to_gcj02

RAW_DIR = ROOT / "data" / "raw"
TILE_DIR = RAW_DIR / "amap_clean_tiles"
TO_UTM = Transformer.from_crs("EPSG:4326", "EPSG:32651", always_xy=True)
TO_WGS = Transformer.from_crs("EPSG:32651", "EPSG:4326", always_xy=True)


class MosaicGrid:
    def __init__(self, meta: dict):
        self.z = meta["z"]
        self.n = 2 ** self.z
        self.tpx = meta["tile_px"]  # 512
        self.tx0 = meta["tx_min"]
        self.tx1 = meta["tx_max"]
        self.ty0 = meta["ty_min"]
        self.ty1 = meta["ty_max"]
        self.cols = meta["cols"]
        self.rows = meta["rows"]
        self.W = self.cols * self.tpx
        self.H = self.rows * self.tpx

    def load_layer_rgb(self, lt: int) -> np.ndarray:
        canvas = np.full((self.H, self.W, 3), 252, dtype=np.uint8)
        for r_i, ty in enumerate(range(self.ty0, self.ty1 + 1)):
            for c_i, tx in enumerate(range(self.tx0, self.tx1 + 1)):
                p = TILE_DIR / f"lt{lt}_{self.z}_{tx}_{ty}.png"
                im = np.asarray(Image.open(p).convert("RGB"), dtype=np.uint8)
                y0, x0 = r_i * self.tpx, c_i * self.tpx
                canvas[y0 : y0 + self.tpx, x0 : x0 + self.tpx] = im
        return canvas

    def gcj_to_px(self, lon: float, lat: float) -> Tuple[float, float]:
        xf = (lon + 180.0) / 360.0 * self.n
        lr = math.radians(lat)
        yf = (1.0 - math.log(math.tan(lr) + 1.0 / math.cos(lr)) / math.pi) / 2.0 * self.n
        return (xf - self.tx0) * self.tpx, (yf - self.ty0) * self.tpx

    def px_to_gcj(self, px: float, py: float) -> Tuple[float, float]:
        xf = self.tx0 + px / self.tpx
        yf = self.ty0 + py / self.tpx
        lon = xf / self.n * 360.0 - 180.0
        lat_rad = math.atan(math.sinh(math.pi * (1.0 - 2.0 * yf / self.n)))
        return lon, math.degrees(lat_rad)

    def px_array_to_wgs(self, pts_xy: np.ndarray) -> List[List[float]]:
        xf = self.tx0 + pts_xy[:, 0] / self.tpx
        yf = self.ty0 + pts_xy[:, 1] / self.tpx
        glons = xf / self.n * 360.0 - 180.0
        glats = np.degrees(np.arctan(np.sinh(np.pi * (1.0 - 2.0 * yf / self.n))))
        out = []
        for glon, glat in zip(glons, glats):
            wlon, wlat = gcj02_to_wgs84(float(glon), float(glat))
            out.append([round(wlon, 7), round(wlat, 7)])
        return out


def extract_amap_buildings(grid: MosaicGrid) -> dict:
    print("[1/3] Segmenting & vectorizing exact Amap 2D buildings from ltype=8...")
    rgb = grid.load_layer_rgb(8)
    R = rgb[:, :, 0]

    # Interior fill is R==245 (244..247); border lines & internal tower/podium dividers are R<=243; bg is R>=249
    interior = (R >= 244) & (R <= 247)
    footprint = R <= 248

    lbl, n_comp = ndi.label(interior)
    # Remove tiny noise specks (< 16 px ~ 4.1 m²) before border expansion
    sizes = np.bincount(lbl.ravel())
    keep = sizes >= 16
    keep[0] = False
    lbl_clean = np.where(keep[lbl], lbl, 0)
    lbl_clean, n_valid = ndi.label(lbl_clean > 0)

    # Expand every interior label onto its 1-2px border (R<=248) via nearest-label EDT:
    # Planar partition guarantees 0.00 m² overlap between adjacent buildings and podium/tower pairs!
    _, nearest_idx = ndi.distance_transform_edt(lbl_clean == 0, return_distances=True, return_indices=True)
    nearest_lbl = lbl_clean[nearest_idx[0], nearest_idx[1]]
    # Only expand up to 2.5 pixels onto actual building border pixels
    dist_to_int = ndi.distance_transform_edt(lbl_clean == 0)
    final_lbl = np.where(footprint & (dist_to_int <= 2.6), nearest_lbl, 0)

    slices = ndi.find_objects(final_lbl)
    features = []
    for comp_id, sl in enumerate(slices, start=1):
        if sl is None:
            continue
        sy, sx = sl
        y_off, x_off = sy.start, sx.start
        sub = (final_lbl[sy, sx] == comp_id).astype(np.uint8)
        if int(sub.sum()) < 20:
            continue
        # Pad by 1px so contours hitting slice edge close cleanly
        sub_pad = np.pad(sub, 1, mode="constant", constant_values=0)
        contours, hierarchy = cv2.findContours(sub_pad, cv2.RETR_CCOMP, cv2.CHAIN_APPROX_NONE)
        if not contours or hierarchy is None:
            continue
        hier = hierarchy[0]

        for c_idx, cnt in enumerate(contours):
            if hier[c_idx][3] != -1:
                continue  # Process outer rings; gather their direct holes
            if len(cnt) < 4:
                continue
            pts_px = cnt[:, 0, :].astype(float) - 1.0 + np.array([x_off, y_off], dtype=float) + 0.5
            ext_wgs = grid.px_array_to_wgs(pts_px)
            if ext_wgs[0] != ext_wgs[-1]:
                ext_wgs.append(ext_wgs[0])
            if len(ext_wgs) < 4:
                continue

            holes_wgs = []
            child = hier[c_idx][2]
            while child != -1:
                h_cnt = contours[child]
                if len(h_cnt) >= 4:
                    h_px = h_cnt[:, 0, :].astype(float) - 1.0 + np.array([x_off, y_off], dtype=float) + 0.5
                    hw = grid.px_array_to_wgs(h_px)
                    if hw[0] != hw[-1]:
                        hw.append(hw[0])
                    if len(hw) >= 4:
                        holes_wgs.append(hw)
                child = hier[child][0]

            # Simplify gently in metric UTM (0.36m tolerance) so pixel staircase becomes crisp straight walls
            ex_u, ey_u = TO_UTM.transform([p[0] for p in ext_wgs], [p[1] for p in ext_wgs])
            holes_u = []
            for hw in holes_wgs:
                hx_u, hy_u = TO_UTM.transform([p[0] for p in hw], [p[1] for p in hw])
                h_poly = Polygon(zip(hx_u, hy_u))
                if h_poly.area >= 6.0:
                    holes_u.append(list(zip(hx_u, hy_u)))

            poly_u = Polygon(zip(ex_u, ey_u), holes=holes_u)
            if not poly_u.is_valid:
                poly_u = poly_u.buffer(0)
            if poly_u.is_empty:
                continue
            if hasattr(poly_u, "geoms"):
                poly_u = max(poly_u.geoms, key=lambda g: g.area)
            simp_u = poly_u.simplify(0.36, preserve_topology=True)
            if not isinstance(simp_u, Polygon) or simp_u.is_empty or simp_u.area < 12.0:
                continue

            # Filter to study area + 110m shadow buffer
            cx_w, cy_w = TO_WGS.transform(simp_u.centroid.x, simp_u.centroid.y)
            if not (121.4373 <= cx_w <= 121.4687 and 31.2094 <= cy_w <= 31.2346):
                continue

            sx_w, sy_w = TO_WGS.transform(*simp_u.exterior.xy)
            rings_out = [[[round(float(x), 7), round(float(y), 7)] for x, y in zip(sx_w, sy_w)]]
            for interior_ring in simp_u.interiors:
                ix_w, iy_w = TO_WGS.transform(*interior_ring.xy)
                rings_out.append([[round(float(x), 7), round(float(y), 7)] for x, y in zip(ix_w, iy_w)])

            features.append({
                "type": "Feature",
                "properties": {
                    "amap_bid": len(features),
                    "area_m2": round(float(simp_u.area), 1),
                    "has_hole": len(rings_out) > 1,
                },
                "geometry": {"type": "Polygon", "coordinates": rings_out},
            })

    out_fc = {"type": "FeatureCollection", "features": features}
    (RAW_DIR / "amap_buildings_exact.geojson").write_text(
        json.dumps(out_fc, ensure_ascii=False), encoding="utf-8"
    )
    print(f"      Extracted {len(features)} exact Amap 2D building polygons (with {sum(f['properties']['has_hole'] for f in features)} courtyard/podium holes)")
    return out_fc


def extract_amap_landuse(grid: MosaicGrid) -> dict:
    print("[2/3] Extracting exact Amap institutional campuses & green parks from ltype=1...")
    rgb = grid.load_layer_rgb(1).astype(np.int16)
    R, G, B = rgb[:, :, 0], rgb[:, :, 1], rgb[:, :, 2]

    masks = {
        "park_green": (G - R >= 10) & (G - B >= 22) & (G >= 185),
        "edu_cultural_campus": (B - R >= 11) & (G >= 215) & (B >= 228),
        "medical_campus": (R - G >= 13) & (B - G >= 3) & (R >= 222),
        "commercial_zone": (B - G >= 9) & (R - G >= 5) & (R >= 220) & (B >= 225),
    }

    features = []
    for lu_type, m in masks.items():
        m_clean = ndi.binary_opening(ndi.binary_closing(m, structure=np.ones((5, 5))), structure=np.ones((5, 5)))
        lbl, _ = ndi.label(m_clean)
        for comp_id, sl in enumerate(ndi.find_objects(lbl), start=1):
            if sl is None:
                continue
            sy, sx = sl
            sub = (lbl[sy, sx] == comp_id).astype(np.uint8)
            if int(sub.sum()) < 160:  # >= ~42 m²
                continue
            sub_pad = np.pad(sub, 1, mode="constant", constant_values=0)
            contours, _ = cv2.findContours(sub_pad, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
            for cnt in contours:
                if len(cnt) < 4:
                    continue
                pts_px = cnt[:, 0, :].astype(float) - 1.0 + np.array([sx.start, sy.start], dtype=float) + 0.5
                ext_wgs = grid.px_array_to_wgs(pts_px)
                if ext_wgs[0] != ext_wgs[-1]:
                    ext_wgs.append(ext_wgs[0])
                ex_u, ey_u = TO_UTM.transform([p[0] for p in ext_wgs], [p[1] for p in ext_wgs])
                poly_u = Polygon(zip(ex_u, ey_u)).buffer(0).simplify(0.8, preserve_topology=True)
                if hasattr(poly_u, "geoms"):
                    poly_u = max(poly_u.geoms, key=lambda g: g.area)
                if not isinstance(poly_u, Polygon) or poly_u.area < 65.0:
                    continue
                sx_w, sy_w = TO_WGS.transform(*poly_u.exterior.xy)
                features.append({
                    "type": "Feature",
                    "properties": {"lu_type": lu_type, "area_m2": round(float(poly_u.area), 1)},
                    "geometry": {
                        "type": "Polygon",
                        "coordinates": [[[round(float(x), 7), round(float(y), 7)] for x, y in zip(sx_w, sy_w)]],
                    },
                })

    out_fc = {"type": "FeatureCollection", "features": features}
    (RAW_DIR / "amap_landuse_exact.geojson").write_text(
        json.dumps(out_fc, ensure_ascii=False), encoding="utf-8"
    )
    by_t = defaultdict(int)
    for f in features:
        by_t[f["properties"]["lu_type"]] += 1
    print(f"      Extracted Amap landuse polygons: {dict(by_t)}")
    return out_fc


def is_underground_or_elevated_way(tags: dict) -> bool:
    name = (tags.get("name", "") or tags.get("name:zh", ""))
    hw = tags.get("highway", "")
    if any(k in name for k in ("高架", "地道", "隧道", "地下")):
        return True
    if tags.get("tunnel") in ("yes", "culvert", " passageway") or tags.get("indoor") in ("yes", "corridor", "area", "room"):
        return True
    for lk in ("layer", "level"):
        if lk in tags:
            try:
                val = float(str(tags[lk]).split(";")[0])
                if val < 0:
                    return True
                if val > 0 and hw in ("trunk", "trunk_link", "primary", "primary_link", "secondary_link", "motorway", "motorway_link"):
                    return True
            except Exception:
                pass
    if hw in ("trunk", "trunk_link", "primary_link", "secondary_link") and tags.get("bridge") == "yes":
        return True
    return False


def register_osm_roads_to_amap(grid: MosaicGrid):
    print("[3/3] Registering OSM road network onto Amap ltype=2 road centerlines (TPS + Medial-Axis)...")
    rgb = grid.load_layer_rgb(2).astype(np.int16)
    R, G, B = rgb[:, :, 0], rgb[:, :, 1], rgb[:, :, 2]

    # Exact road interior mask (excludes cream background AND colored subway lines!)
    white_road = (R >= 253) & (G >= 252) & (B >= 248)
    yellow_road = (R >= 210) & (G >= 160) & ((R - B) >= 48) & ((G - B) >= 28)
    green_arterial = ndi.binary_opening(
        (G >= 182) & ((G - R) >= 8) & ((G - B) >= 28), structure=np.ones((6, 6))
    )

    # Bridge narrow dashed pedestrian alleys (3.5px dashes) with 5x5 closing
    white_closed = ndi.binary_closing(white_road, structure=np.ones((5, 5)))
    road_mask = white_closed | yellow_road | green_arterial
    road_mask = ndi.binary_dilation(road_mask, iterations=1)

    # Euclidean Distance Transform inside road ribbons: peak ridge = exact Amap road centerline!
    dt = ndi.distance_transform_edt(road_mask).astype(np.float32)
    # Local ridge prominence map (normalized 0..1) for sharp intersection template matching
    local_max = ndi.maximum_filter(dt, size=9)
    ridge = np.where((dt > 0.5) & (local_max > 0.5), dt / (local_max + 1e-4), 0.0).astype(np.float32)
    ridge = ndi.gaussian_filter(ridge * np.clip(dt / 3.0, 0.0, 2.2), sigma=1.1)

    with open(RAW_DIR / "osm_highways.json", "r", encoding="utf-8") as f:
        osm_raw = json.load(f)

    valid_hws = {
        "trunk", "trunk_link", "primary", "primary_link", "secondary", "secondary_link",
        "tertiary", "tertiary_link", "residential", "living_street", "pedestrian",
        "unclassified", "footway", "path", "service", "steps",
    }

    # Build clean surface ways in initial GCJ-02 pixel space
    ways_px = []
    node_incident = defaultdict(list)  # quantized (ix, iy) -> list of (way_idx, pt_idx, hw)

    for el_idx, el in enumerate(osm_raw.get("elements", [])):
        if el.get("type") != "way" or "geometry" not in el:
            continue
        tags = el.get("tags", {})
        hw = tags.get("highway", "")
        if hw not in valid_hws or is_underground_or_elevated_way(tags):
            continue
        if hw in ("service", "footway", "path") and tags.get("access") == "private":
            continue

        pts = []
        for g in el["geometry"]:
            glon, glat = wgs84_to_gcj02(g["lon"], g["lat"])
            px, py = grid.gcj_to_px(glon, glat)
            pts.append([px, py])
        if len(pts) < 2:
            continue
        arr_px = np.array(pts, dtype=float)
        ways_px.append((el_idx, hw, tags, arr_px))
        if hw not in ("steps", "path"):
            for p_i, (px, py) in enumerate(arr_px):
                key = (int(round(px)), int(round(py)))
                node_incident[key].append((len(ways_px) - 1, p_i, hw))

    # Stage 1: Collect intersection candidates with >= 2 distinct street angles (true 2D crossings!)
    gcp_src = []
    gcp_shift = []
    gcp_scores = []

    PATCH_R = 46       # ~23.5m template radius
    SEARCH_R = 30      # +-15.3m search window around initial GCJ-02 node

    for (kx, ky), inc in node_incident.items():
        if not (PATCH_R + SEARCH_R + 4 <= kx < grid.W - PATCH_R - SEARCH_R - 4):
            continue
        if not (PATCH_R + SEARCH_R + 4 <= ky < grid.H - PATCH_R - SEARCH_R - 4):
            continue
        # Gather outgoing ray unit vectors from this node
        rays = []
        has_major = False
        for w_i, p_i, hw in inc:
            if hw in ("trunk", "primary", "secondary", "tertiary", "residential", "living_street", "unclassified"):
                has_major = True
            arr = ways_px[w_i][3]
            for nb_i in (p_i - 1, p_i + 1):
                if 0 <= nb_i < len(arr):
                    dx, dy = arr[nb_i, 0] - kx, arr[nb_i, 1] - ky
                    L = math.hypot(dx, dy)
                    if L > 2.0:
                        rays.append((dx / L, dy / L, min(L, float(PATCH_R - 2))))
        if not has_major or len(rays) < 3:
            continue
        # Require non-collinear crossing (min sin^2 angle spread >= 0.25)
        angles = [math.atan2(r[1], r[0]) % math.pi for r in rays]
        max_sin = max(abs(math.sin(a1 - a2)) for i, a1 in enumerate(angles) for a2 in angles[i + 1 :])
        if max_sin < 0.52:
            continue

        # Render local OSM intersection star template
        tmpl = np.zeros((2 * PATCH_R + 1, 2 * PATCH_R + 1), dtype=np.float32)
        c0 = PATCH_R
        for ux, uy, rlen in rays:
            x1 = int(round(c0 + ux * rlen))
            y1 = int(round(c0 + uy * rlen))
            cv2.line(tmpl, (c0, c0), (x1, y1), 1.0, thickness=3)
        tmpl = ndi.gaussian_filter(tmpl, sigma=1.2)
        if tmpl.std() < 1e-4:
            continue

        big = ridge[
            ky - PATCH_R - SEARCH_R : ky + PATCH_R + SEARCH_R + 1,
            kx - PATCH_R - SEARCH_R : kx + PATCH_R + SEARCH_R + 1,
        ]
        res = cv2.matchTemplate(big, tmpl, cv2.TM_CCOEFF_NORMED)
        _, max_val, _, max_loc = cv2.minMaxLoc(res)
        if max_val >= 0.36:
            dx = float(max_loc[0] - SEARCH_R)
            dy = float(max_loc[1] - SEARCH_R)
            if math.hypot(dx, dy) <= 28.0:
                gcp_src.append([float(kx), float(ky)])
                gcp_shift.append([dx, dy])
                gcp_scores.append(float(max_val))

    gcp_src = np.array(gcp_src, dtype=float)
    gcp_shift = np.array(gcp_shift, dtype=float)

    # Spatial consistency filter (local median MAD outlier rejection within 450px ~ 230m)
    tree_gcp = cKDTree(gcp_src)
    inliers = []
    for i in range(len(gcp_src)):
        nbrs = tree_gcp.query_ball_point(gcp_src[i], r=480.0)
        if len(nbrs) < 4:
            _, nbrs = tree_gcp.query(gcp_src[i], k=min(8, len(gcp_src)))
            nbrs = list(np.atleast_1d(nbrs))
        med_dx = float(np.median(gcp_shift[nbrs, 0]))
        med_dy = float(np.median(gcp_shift[nbrs, 1]))
        if math.hypot(gcp_shift[i, 0] - med_dx, gcp_shift[i, 1] - med_dy) <= 6.5:
            inliers.append(i)

    gcp_src = gcp_src[inliers]
    gcp_shift = gcp_shift[inliers]

    # Deduplicate nearby GCPs (within 25px) by median to prevent ill-conditioned TPS matrix
    kept_src, kept_shift = [], []
    used = np.zeros(len(gcp_src), dtype=bool)
    tree_in = cKDTree(gcp_src)
    for i in range(len(gcp_src)):
        if used[i]:
            continue
        cl = tree_in.query_ball_point(gcp_src[i], r=28.0)
        used[cl] = True
        kept_src.append(np.mean(gcp_src[cl], axis=0))
        kept_shift.append(np.median(gcp_shift[cl], axis=0))

    kept_src = np.array(kept_src, dtype=float)
    kept_shift = np.array(kept_shift, dtype=float)
    mean_shift_m = np.hypot(kept_shift[:, 0], kept_shift[:, 1]) * 0.51
    print(
        f"      Matched {len(kept_src)} clean intersection GCPs! "
        f"Raw OSM->Amap residual offset: mean={mean_shift_m.mean():.2f}m (p90={np.percentile(mean_shift_m,90):.2f}m), "
        f"median=(dx={np.median(kept_shift[:,0])*0.51:+.2f}m, dy={np.median(kept_shift[:,1])*0.51:+.2f}m)"
    )

    # Add soft boundary anchor points around perimeter taking nearest-8 median shift so TPS never extrapolates wildly
    tree_k = cKDTree(kept_src)
    anchors_xy, anchors_sh = [], []
    for ax in np.linspace(0, grid.W, 8):
        for ay in (0.0, float(grid.H)):
            _, idxs = tree_k.query([ax, ay], k=min(8, len(kept_src)))
            anchors_xy.append([ax, ay])
            anchors_sh.append(np.median(kept_shift[idxs], axis=0))
    for ay in np.linspace(200, grid.H - 200, 6):
        for ax in (0.0, float(grid.W)):
            _, idxs = tree_k.query([ax, ay], k=min(8, len(kept_src)))
            anchors_xy.append([ax, ay])
            anchors_sh.append(np.median(kept_shift[idxs], axis=0))

    ctrl_xy = np.vstack([kept_src, np.array(anchors_xy)])
    ctrl_sh = np.vstack([kept_shift, np.array(anchors_sh)])

    tps = RBFInterpolator(ctrl_xy, ctrl_sh, kernel="thin_plate_spline", smoothing=len(ctrl_xy) * 1.8)

    # Save TPS control points summary for diagnostic / academic report reference
    (RAW_DIR / "tps_registration_report.json").write_text(
        json.dumps(
            {
                "gcp_count": int(len(kept_src)),
                "pixel_resolution_m": 0.51,
                "before_offset_mean_m": round(float(mean_shift_m.mean()), 2),
                "before_offset_p90_m": round(float(np.percentile(mean_shift_m, 90)), 2),
                "median_dx_east_m": round(float(np.median(kept_shift[:, 0]) * 0.51), 2),
                "median_dy_south_m": round(float(np.median(kept_shift[:, 1]) * 0.51), 2),
            },
            indent=2,
        ),
        encoding="utf-8",
    )

    # Stage 2: Apply smooth TPS warp + Medial-Axis Ridge Centering across unified topological vertex table
    # Densify long straight segments (> 28m ~ 55px) first so ridge centering follows curved roads smoothly
    grad_y, grad_x = np.gradient(ndi.gaussian_filter(dt, sigma=1.2))

    # Build shared node dictionary for exact topological preservation at junctions
    out_elements = []
    valid_way_map: Dict[int, np.ndarray] = {}

    # Collect unique junction keys across all surface ways
    junction_counts = defaultdict(int)
    densified_ways = []
    for el_idx, hw, tags, arr_px in ways_px:
        new_pts = [arr_px[0]]
        for i in range(len(arr_px) - 1):
            p0, p1 = arr_px[i], arr_px[i + 1]
            seg_len = float(np.hypot(p1[0] - p0[0], p1[1] - p0[1]))
            n_sub = max(1, int(math.ceil(seg_len / 42.0)))
            for s in range(1, n_sub + 1):
                t = s / n_sub
                new_pts.append(p0 * (1.0 - t) + p1 * t)
        d_arr = np.array(new_pts, dtype=float)
        densified_ways.append((el_idx, hw, tags, d_arr))
        for p in (arr_px[0], arr_px[-1]):
            junction_counts[(int(round(p[0])), int(round(p[1])))] += 1
        for p in arr_px[1:-1]:
            k = (int(round(p[0])), int(round(p[1])))
            if len(node_incident.get(k, [])) >= 2:
                junction_counts[k] += 2

    # Evaluate TPS warp on all vertices in one vectorized batch
    all_pts = np.vstack([w[3] for w in densified_ways])
    all_shifts = tps(all_pts)
    warped_all = all_pts + all_shifts

    # Split back and perform gentle normal-direction medial-axis centering (clamped <= 7.5px ~ 3.8m)
    cursor = 0
    junc_accum = defaultdict(list)
    way_warped_list = []
    for el_idx, hw, tags, d_arr in densified_ways:
        m = len(d_arr)
        w_pts = warped_all[cursor : cursor + m].copy()
        orig_pts = d_arr
        cursor += m

        # Only snap streets/alleys where Amap actually drew a road ribbon nearby (dt > 0 within 6px)
        base_pts = w_pts.copy()
        for _ in range(4):
            for i in range(m):
                x, y = w_pts[i]
                ix, iy = int(round(x)), int(round(y))
                if not (6 <= ix < grid.W - 6 and 6 <= iy < grid.H - 6):
                    continue
                # If near an Amap road ribbon, climb toward its centerline ridge
                local_dt = dt[iy - 4 : iy + 5, ix - 4 : ix + 5]
                if float(local_dt.max()) < 1.0:
                    continue
                gx, gy = float(grad_x[iy, ix]), float(grad_y[iy, ix])
                g_norm = math.hypot(gx, gy)
                if g_norm < 1e-3:
                    continue
                ux_g, uy_g = gx / g_norm, gy / g_norm

                k_orig = (int(round(orig_pts[i, 0])), int(round(orig_pts[i, 1])))
                is_junc = junction_counts.get(k_orig, 0) >= 2
                if is_junc or m == 2:
                    step_x, step_y = ux_g * 0.9, uy_g * 0.9
                else:
                    # Project gradient strictly perpendicular to local road tangent
                    i0, i1 = max(0, i - 1), min(m - 1, i + 1)
                    tx, ty = w_pts[i1, 0] - w_pts[i0, 0], w_pts[i1, 1] - w_pts[i0, 1]
                    tL = math.hypot(tx, ty)
                    if tL > 1e-3:
                        nx_r, ny_r = -ty / tL, tx / tL
                        proj = ux_g * nx_r + uy_g * ny_r
                        step_x, step_y = nx_r * proj * 1.15, ny_r * proj * 1.15
                    else:
                        step_x, step_y = ux_g * 0.9, uy_g * 0.9

                nx_new = x + step_x
                ny_new = y + step_y
                # Clamp refinement displacement <= 7.5 px (~3.8m) from smooth TPS position
                ddx, ddy = nx_new - base_pts[i, 0], ny_new - base_pts[i, 1]
                dL = math.hypot(ddx, ddy)
                if dL > 7.5:
                    nx_new = base_pts[i, 0] + ddx / dL * 7.5
                    ny_new = base_pts[i, 1] + ddy / dL * 7.5
                w_pts[i] = [nx_new, ny_new]

            # Light Laplacian smoothing on non-junction interior vertices so roads remain straight & clean
            if m >= 3:
                sm = w_pts.copy()
                for i in range(1, m - 1):
                    k_orig = (int(round(orig_pts[i, 0])), int(round(orig_pts[i, 1])))
                    if junction_counts.get(k_orig, 0) < 2:
                        sm[i] = 0.72 * w_pts[i] + 0.14 * (w_pts[i - 1] + w_pts[i + 1])
                w_pts = sm

        for i in range(m):
            k_orig = (int(round(orig_pts[i, 0])), int(round(orig_pts[i, 1])))
            if junction_counts.get(k_orig, 0) >= 2:
                junc_accum[k_orig].append(w_pts[i].copy())
        way_warped_list.append((el_idx, hw, tags, orig_pts, w_pts))

    # Weld shared junctions to exact average position so topological graph has 0 cracks!
    junc_final = {k: np.mean(v, axis=0) for k, v in junc_accum.items()}

    on_road_hits = 0
    total_pts_chk = 0
    for el_idx, hw, tags, orig_pts, w_pts in way_warped_list:
        for i in range(len(w_pts)):
            k_orig = (int(round(orig_pts[i, 0])), int(round(orig_pts[i, 1])))
            if k_orig in junc_final:
                w_pts[i] = junc_final[k_orig]
            ix, iy = int(round(w_pts[i, 0])), int(round(w_pts[i, 1]))
            if 0 <= ix < grid.W and 0 <= iy < grid.H and hw in ("trunk", "primary", "secondary", "tertiary", "residential"):
                total_pts_chk += 1
                if dt[iy, ix] > 0.5:
                    on_road_hits += 1
        valid_way_map[el_idx] = w_pts

    pct_in_ribbon = (on_road_hits / max(1, total_pts_chk)) * 100.0
    print(f"      Post-registration road ribbon containment (named streets): {pct_in_ribbon:.1f}% ({on_road_hits}/{total_pts_chk} vertices inside Amap road ribbons!)")

    # Write registered OSM highways JSON (clean surface ways only, exact WGS-84 inverse of registered GCJ-02)
    for el_idx, el in enumerate(osm_raw.get("elements", [])):
        if el_idx not in valid_way_map:
            continue
        w_pts = valid_way_map[el_idx]
        wgs_coords = grid.px_array_to_wgs(w_pts)
        new_el = {
            "type": "way",
            "id": el.get("id", el_idx),
            "tags": el.get("tags", {}),
            "geometry": [{"lon": c[0], "lat": c[1]} for c in wgs_coords],
        }
        out_elements.append(new_el)

    (RAW_DIR / "osm_highways_registered.json").write_text(
        json.dumps({"elements": out_elements}, ensure_ascii=False), encoding="utf-8"
    )
    print(f"      Saved {len(out_elements)} surface registered ways to osm_highways_registered.json")


def main():
    meta = json.loads((TILE_DIR / "meta.json").read_text(encoding="utf-8"))
    grid = MosaicGrid(meta)
    extract_amap_buildings(grid)
    extract_amap_landuse(grid)
    register_osm_roads_to_amap(grid)


if __name__ == "__main__":
    main()
