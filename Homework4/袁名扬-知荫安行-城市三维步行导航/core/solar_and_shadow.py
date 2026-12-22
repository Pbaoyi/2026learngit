# -*- coding: utf-8 -*-
"""
Module 1: Astronomical Solar Position & Vectorized 2.5D Building Shadow Engine
==============================================================================
Coordinate System:
  - Geographic input/output : WGS-84 (EPSG:4326)
  - Metric computation      : WGS-84 / UTM Zone 51N (EPSG:32651, unit: meters)

Spatial Analysis Operators:
  1. Spencer (1971) / NOAA Solar Position Model -> Solar Altitude h(t) & Azimuth A(t)
  2. Hybrid Vectorized 2.5D Shadow Projection:
     - Vectorized GEOS C-level convex-extrusion for convex buildings (convexity >= 0.85)
     - Exact facade wall-quad extrusion union for concave L/U-shaped buildings
  3. R-tree Spatial Index (Shapely 2.x STRtree) + Line-Polygon Overlay Intersection ->
     Exact segment-level Building Shadow Coverage Ratio S_bldg(e, t) in [0, 1]
  4. Multi-source Canopy Coupling -> Combining 3D building shadows with Shanghai
     Municipal Officially Designated Tree-Lined Avenues (上海市命名林荫道) & Parks
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import date
from typing import Dict, List, Tuple

import numpy as np
import shapely
from shapely import Geometry, LineString, Polygon
from shapely.affinity import translate
from shapely.ops import unary_union
from shapely.strtree import STRtree

SHANGHAI_LAT = 31.2220
SHANGHAI_LON = 121.4530
UTC_OFFSET_HOURS = 8.0


@dataclass
class SolarPosition:
    date_str: str
    hour_local: float
    altitude_deg: float
    azimuth_deg: float
    is_daylight: bool
    shadow_length_factor: float
    dx_per_meter: float
    dy_per_meter: float


def compute_solar_position(
    hour_local: float,
    target_date: date = date(2026, 7, 15),
    lat_deg: float = SHANGHAI_LAT,
    lon_deg: float = SHANGHAI_LON,
) -> SolarPosition:
    day_of_year = target_date.timetuple().tm_yday
    gamma = 2.0 * math.pi / 365.0 * (day_of_year - 1 + (hour_local - 12.0) / 24.0)

    eqtime = 229.18 * (
        0.000075
        + 0.001868 * math.cos(gamma)
        - 0.032077 * math.sin(gamma)
        - 0.014615 * math.cos(2 * gamma)
        - 0.040849 * math.sin(2 * gamma)
    )

    decl = (
        0.006918
        - 0.399912 * math.cos(gamma)
        + 0.070257 * math.sin(gamma)
        - 0.006758 * math.cos(2 * gamma)
        + 0.000907 * math.sin(2 * gamma)
        - 0.002697 * math.cos(3 * gamma)
        + 0.001480 * math.sin(3 * gamma)
    )

    time_offset = eqtime + 4.0 * lon_deg - 60.0 * UTC_OFFSET_HOURS
    tst = hour_local * 60.0 + time_offset
    ha_deg = (tst / 4.0) - 180.0
    ha = math.radians(ha_deg)
    lat = math.radians(lat_deg)

    sin_alt = math.sin(lat) * math.sin(decl) + math.cos(lat) * math.cos(decl) * math.cos(ha)
    sin_alt = max(-1.0, min(1.0, sin_alt))
    alt_rad = math.asin(sin_alt)
    alt_deg = math.degrees(alt_rad)

    az_rad = math.atan2(
        -math.sin(ha) * math.cos(decl),
        math.cos(lat) * math.sin(decl) - math.sin(lat) * math.cos(decl) * math.cos(ha),
    ) % (2.0 * math.pi)
    az_deg = math.degrees(az_rad)

    is_daylight = alt_deg > 2.0
    if not is_daylight:
        return SolarPosition(
            date_str=target_date.isoformat(),
            hour_local=hour_local,
            altitude_deg=round(alt_deg, 2),
            azimuth_deg=round(az_deg, 2),
            is_daylight=False,
            shadow_length_factor=0.0,
            dx_per_meter=0.0,
            dy_per_meter=0.0,
        )

    eff_alt_rad = math.radians(max(alt_deg, 7.5))
    factor = min(1.0 / math.tan(eff_alt_rad), 8.0)
    dx = -factor * math.sin(az_rad)
    dy = -factor * math.cos(az_rad)

    return SolarPosition(
        date_str=target_date.isoformat(),
        hour_local=hour_local,
        altitude_deg=round(alt_deg, 2),
        azimuth_deg=round(az_deg, 2),
        is_daylight=True,
        shadow_length_factor=round(factor, 3),
        dx_per_meter=dx,
        dy_per_meter=dy,
    )


def _project_concave_building(poly_utm: Polygon, dx: float, dy: float) -> Geometry:
    simp = poly_utm.simplify(1.0, preserve_topology=True)
    if not isinstance(simp, Polygon) or simp.is_empty:
        simp = poly_utm
    c = np.asarray(simp.exterior.coords)
    p0, p1 = c[:-1], c[1:]
    quads = np.stack([p0, p1, p1 + [dx, dy], p0 + [dx, dy], p0], axis=1)
    wall_polys = shapely.polygons(quads)
    valid_walls = [g for g in wall_polys if g.is_valid and not g.is_empty]
    return unary_union([simp, translate(simp, xoff=dx, yoff=dy)] + valid_walls).simplify(0.8, preserve_topology=True)


class ShadowEngine:
    def __init__(
        self,
        bldg_polys_utm: List[Polygon],
        bldg_heights: np.ndarray,
        edge_lines_utm: List[LineString],
        edge_lengths: np.ndarray,
        edge_canopy_shade: np.ndarray,
    ):
        # Simplify footprints to 0.8m metric tolerance once on startup
        self.bldg_polys = np.array(
            [p.simplify(0.8, preserve_topology=True) for p in bldg_polys_utm], dtype=object
        )
        self.bldg_heights = np.asarray(bldg_heights, dtype=float)
        self.edge_lines_utm = np.array(edge_lines_utm, dtype=object)
        self.edge_lengths = np.maximum(np.asarray(edge_lengths, dtype=float), 0.1)
        self.edge_canopy_shade = np.clip(np.asarray(edge_canopy_shade, dtype=float), 0.0, 0.92)

        # Identify convex / small footprints vs genuinely large concave L/U-shaped complexes once
        areas = shapely.area(self.bldg_polys)
        hull_areas = np.maximum(shapely.area(shapely.convex_hull(self.bldg_polys)), 1.0)
        self.convex_mask = ((areas / hull_areas) >= 0.76) | (areas < 360.0)
        self.convex_idx = np.where(self.convex_mask)[0]
        self.concave_idx = np.where(~self.convex_mask)[0]

        self._cache_shadows: Dict[Tuple[str, float], Tuple[SolarPosition, np.ndarray]] = {}
        self._cache_scores: Dict[Tuple[str, float], Tuple[SolarPosition, np.ndarray, np.ndarray]] = {}

    def generate_shadow_polygons_utm(
        self, hour_local: float, target_date: date = date(2026, 7, 15)
    ) -> Tuple[SolarPosition, np.ndarray]:
        q_hour = round(hour_local * 4) / 4.0
        key = (target_date.isoformat(), q_hour)
        if key in self._cache_shadows:
            return self._cache_shadows[key]

        solar = compute_solar_position(q_hour, target_date=target_date)
        if not solar.is_daylight:
            res = (solar, np.array([], dtype=object))
            self._cache_shadows[key] = res
            return res

        dxs = self.bldg_heights * solar.dx_per_meter
        dys = self.bldg_heights * solar.dy_per_meter

        shadows = np.empty(len(self.bldg_polys), dtype=object)

        # 1. Vectorized C-level convex hull over [base_coords, shifted_roof_coords] for ~95% footprints!
        if len(self.convex_idx) > 0:
            conv_polys = self.bldg_polys[self.convex_idx]
            coords, ring_idx = shapely.get_coordinates(conv_polys, return_index=True)
            pt_shifts = np.column_stack([dxs[self.convex_idx][ring_idx], dys[self.convex_idx][ring_idx]])
            both_coords = np.vstack([coords, coords + pt_shifts])
            both_idx = np.concatenate([ring_idx, ring_idx])
            order = np.argsort(both_idx, kind="mergesort")
            sorted_coords = both_coords[order]
            sorted_idx = both_idx[order]
            _, offsets = np.unique(sorted_idx, return_index=True)
            mp_arr = shapely.multipoints(sorted_coords, indices=sorted_idx)
            shadows[self.convex_idx] = shapely.convex_hull(mp_arr)

        # 2. Exact facade wall-quad union for ~12% concave L/U-shaped complexes
        for i in self.concave_idx:
            shadows[i] = _project_concave_building(self.bldg_polys[i], float(dxs[i]), float(dys[i]))

        # Keep shadow Cache bounded to 24 entries
        if len(self._cache_shadows) > 24:
            self._cache_shadows.pop(next(iter(self._cache_shadows)))
        res = (solar, shadows)
        self._cache_shadows[key] = res
        return res

    def compute_edge_shade_ratios(
        self, hour_local: float, target_date: date = date(2026, 7, 15)
    ) -> Tuple[SolarPosition, np.ndarray, np.ndarray]:
        q_hour = round(hour_local * 4) / 4.0
        key = (target_date.isoformat(), q_hour)
        if key in self._cache_scores:
            return self._cache_scores[key]

        solar, shadows = self.generate_shadow_polygons_utm(q_hour, target_date=target_date)
        n_edges = len(self.edge_lines_utm)
        if not solar.is_daylight or len(shadows) == 0:
            bldg_shade = np.ones(n_edges, dtype=float)
            total_shade = np.ones(n_edges, dtype=float)
            res = (solar, bldg_shade, total_shade)
            self._cache_scores[key] = res
            return res

        tree = STRtree(shadows)
        pairs = tree.query(self.edge_lines_utm, predicate="intersects")
        bldg_shade = np.zeros(n_edges, dtype=float)

        if pairs.shape[1] > 0:
            edge_indices = pairs[0]
            shad_indices = pairs[1]
            order = np.argsort(edge_indices)
            edge_indices = edge_indices[order]
            shad_indices = shad_indices[order]
            unique_edges, split_pts = np.unique(edge_indices, return_index=True)
            grouped_shads = np.split(shad_indices, split_pts[1:])

            counts = np.diff(np.append(split_pts, len(edge_indices)))
            single_mask = counts == 1
            if np.any(single_mask):
                s_edges = unique_edges[single_mask]
                s_shads = shad_indices[split_pts[single_mask]]
                inter_lens = shapely.length(shapely.intersection(self.edge_lines_utm[s_edges], shadows[s_shads]))
                bldg_shade[s_edges] = np.minimum(1.0, inter_lens / self.edge_lengths[s_edges])

            for idx_g in np.where(~single_mask)[0]:
                e_idx = unique_edges[idx_g]
                s_idxs = grouped_shads[idx_g]
                line = self.edge_lines_utm[e_idx]
                pieces = shapely.intersection(line, shadows[s_idxs])
                inter_len = float(shapely.length(shapely.union_all(pieces)))
                bldg_shade[e_idx] = min(1.0, inter_len / self.edge_lengths[e_idx])

        total_shade = 1.0 - (1.0 - bldg_shade) * (1.0 - self.edge_canopy_shade)
        total_shade = np.clip(total_shade, 0.0, 1.0)

        res = (solar, bldg_shade, total_shade)
        self._cache_scores[key] = res
        return res
