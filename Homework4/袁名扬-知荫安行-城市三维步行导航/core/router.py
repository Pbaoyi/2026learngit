# -*- coding: utf-8 -*-
"""
Module 4: Dynamic Multi-Criteria Impedance Network Router & Pareto Analyzer
===========================================================================
Constructs a topological NetworkX pedestrian graph over 6,488 intersections and
6,952 micro-segments, solving 3 simultaneous routes for any (Origin, Destination, Time):
  1. Shortest Distance Route (alpha = 0, beta = 0)
  2. Balanced Human-Centric Route (moderate detour ~5-10% for major comfort/safety gain)
  3. Optimal Cool / Safe Route (strong sun-exposure or dark-alley avoidance)
"""
from __future__ import annotations

from typing import Dict, List, Optional, Tuple

import networkx as nx
import numpy as np
from scipy.spatial import cKDTree

WALK_SPEED_M_PER_MIN = 75.0  # 1.25 m/s comfortable urban walking speed


class PedestrianRouter:
    def __init__(
        self,
        node_features: List[dict],
        edge_features: List[dict],
        poi_xy_utm: np.ndarray,
    ):
        self.node_features = node_features
        self.edge_features = edge_features
        self.poi_xy_utm = poi_xy_utm

        self.node_lonlat = np.array(
            [f["geometry"]["coordinates"] for f in node_features], dtype=float
        )
        self.node_utm = np.array(
            [[f["properties"]["x_utm"], f["properties"]["y_utm"]] for f in node_features],
            dtype=float,
        )
        # Approximate metric tree on lon/lat scaled to Shanghai meters for instant click snapping
        self._lonlat_scaled = np.column_stack(
            [self.node_lonlat[:, 0] * 95100.0, self.node_lonlat[:, 1] * 110880.0]
        )
        self.snap_tree = cKDTree(self._lonlat_scaled)

        self.G = nx.Graph()
        for f in node_features:
            nid = f["properties"]["node_id"]
            self.G.add_node(nid, lon=self.node_lonlat[nid, 0], lat=self.node_lonlat[nid, 1])

        self.edge_lookup: Dict[Tuple[int, int], int] = {}
        for f in edge_features:
            p = f["properties"]
            eid = p["edge_id"]
            u, v = p["u"], p["v"]
            self.G.add_edge(u, v, edge_id=eid, length_m=p["length_m"])
            self.edge_lookup[(u, v)] = eid
            self.edge_lookup[(v, u)] = eid

    def snap_lonlat(self, lon: float, lat: float) -> Tuple[int, float, List[float]]:
        dist_m, nid = self.snap_tree.query([lon * 95100.0, lat * 110880.0], k=1)
        nid = int(nid)
        return nid, round(float(dist_m), 1), [
            round(float(self.node_lonlat[nid, 0]), 6),
            round(float(self.node_lonlat[nid, 1]), 6),
        ]

    def _build_edge_weights(
        self,
        mode: str,
        total_shade: np.ndarray,
        bldg_shade: np.ndarray,
        safety_index: np.ndarray,
        alpha: float,
        beta: float,
    ) -> np.ndarray:
        lengths = np.array([f["properties"]["length_m"] for f in self.edge_features], dtype=float)
        sun_exp = 1.0 - total_shade
        dark_risk = 1.0 - safety_index

        if mode == "day_cool":
            # Non-linear thermal discomfort penalty on sun-baked segments
            penalty = alpha * (sun_exp ** 1.55)
        elif mode == "night_safe":
            alley_pen = np.array(
                [
                    0.55 * beta
                    if (
                        f["properties"]["highway"] in ("service", "steps", "path")
                        or "弄" in f["properties"].get("name", "")
                        or f["properties"].get("name", "") == "里弄支巷"
                    )
                    else 0.0
                    for f in self.edge_features
                ],
                dtype=float,
            )
            penalty = beta * ((dark_risk * 1.35) ** 1.85) + alley_pen
        else:
            # Hybrid all-day comfort
            penalty = alpha * (sun_exp ** 1.45) + beta * (dark_risk ** 1.55)

        return lengths * (1.0 + np.maximum(0.0, penalty))

    def solve_single_path(
        self,
        orig_node: int,
        dest_node: int,
        edge_weights: np.ndarray,
    ) -> Tuple[List[int], List[int]]:
        def w_func(u: int, v: int, d: dict) -> float:
            return float(edge_weights[d["edge_id"]])

        def heuristic(u: int, v: int) -> float:
            # Admissible Euclidean lower bound (since weight >= 1.0 * length_m)
            dx = self.node_utm[u, 0] - self.node_utm[v, 0]
            dy = self.node_utm[u, 1] - self.node_utm[v, 1]
            return float(np.hypot(dx, dy))

        nodes = nx.astar_path(self.G, orig_node, dest_node, heuristic=heuristic, weight=w_func)
        eids = [self.edge_lookup[(nodes[i], nodes[i + 1])] for i in range(len(nodes) - 1)]
        return nodes, eids

    def summarize_path(
        self,
        route_key: str,
        route_label: str,
        nodes: List[int],
        eids: List[int],
        total_shade: np.ndarray,
        bldg_shade: np.ndarray,
        safety_index: np.ndarray,
        active_poi_xy: Optional[np.ndarray] = None,
    ) -> dict:
        coords = [[round(float(self.node_lonlat[n, 0]), 6), round(float(self.node_lonlat[n, 1]), 6)] for n in nodes]
        if not eids:
            return {
                "key": route_key,
                "label": route_label,
                "coordinates": coords,
                "total_length_m": 0.0,
                "walk_minutes": 0.0,
                "mean_shade_pct": 0.0,
                "bldg_shade_pct": 0.0,
                "tree_avenue_pct": 0.0,
                "sun_exposed_m": 0.0,
                "mean_safety_pct": 0.0,
                "dark_alley_m": 0.0,
                "active_pois_along": 0,
                "main_streets": [],
                "profile": [],
            }

        seg_lens = np.array([self.edge_features[e]["properties"]["length_m"] for e in eids], dtype=float)
        tot_len = float(np.sum(seg_lens))
        seg_shades = total_shade[eids]
        seg_bshades = bldg_shade[eids]
        seg_safes = safety_index[eids]
        seg_trees = np.array([1.0 if self.edge_features[e]["properties"]["is_tree_avenue"] else 0.0 for e in eids])

        mean_shade = float(np.sum(seg_shades * seg_lens) / tot_len)
        mean_bshade = float(np.sum(seg_bshades * seg_lens) / tot_len)
        tree_pct = float(np.sum(seg_trees * seg_lens) / tot_len)
        sun_exposed_m = float(np.sum(seg_lens[seg_shades < 0.40]))
        mean_safety = float(np.sum(seg_safes * seg_lens) / tot_len)
        dark_alley_m = float(np.sum(seg_lens[seg_safes < 0.42]))

        # Count unique active bright POIs within 35m corridor along the route
        pois_along = 0
        if active_poi_xy is not None and len(active_poi_xy) > 0:
            route_utm = self.node_utm[nodes]
            r_tree = cKDTree(route_utm)
            dists, _ = r_tree.query(active_poi_xy, k=1, distance_upper_bound=35.0)
            pois_along = int(np.sum(np.isfinite(dists)))

        # Ordered major streets summary & spatial profile array
        streets = []
        profile = []
        cum_d = 0.0
        for e, sl, sh, sf in zip(eids, seg_lens, seg_shades, seg_safes):
            ef = self.edge_features[e]
            nm = ef["properties"]["name"]
            c0, c1 = ef["geometry"]["coordinates"]
            if nm not in ("街区道路", "里弄支巷") and (not streets or streets[-1] != nm):
                streets.append(nm)
            cum_d += float(sl)
            profile.append({
                "dist_m": round(cum_d, 1),
                "shade_pct": round(float(sh) * 100.0, 1),
                "safety_pct": round(float(sf) * 100.0, 1),
                "street": nm,
                "lon": round((c0[0] + c1[0]) * 0.5, 6),
                "lat": round((c0[1] + c1[1]) * 0.5, 6),
            })

        return {
            "key": route_key,
            "label": route_label,
            "coordinates": coords,
            "total_length_m": round(tot_len, 1),
            "walk_minutes": round(tot_len / WALK_SPEED_M_PER_MIN, 1),
            "mean_shade_pct": round(mean_shade * 100.0, 1),
            "bldg_shade_pct": round(mean_bshade * 100.0, 1),
            "tree_avenue_pct": round(tree_pct * 100.0, 1),
            "sun_exposed_m": round(sun_exposed_m, 1),
            "mean_safety_pct": round(mean_safety * 100.0, 1),
            "dark_alley_m": round(dark_alley_m, 1),
            "active_pois_along": pois_along,
            "main_streets": streets[:8],
            "profile": profile,
        }

    def compare_three_routes(
        self,
        orig_lon: float,
        orig_lat: float,
        dest_lon: float,
        dest_lat: float,
        mode: str,
        total_shade: np.ndarray,
        bldg_shade: np.ndarray,
        safety_index: np.ndarray,
        active_poi_xy: Optional[np.ndarray] = None,
        custom_intensity: float = 1.0,
    ) -> dict:
        orig_nid, orig_snap_m, orig_pt = self.snap_lonlat(orig_lon, orig_lat)
        dest_nid, dest_snap_m, dest_pt = self.snap_lonlat(dest_lon, dest_lat)

        if mode == "day_cool":
            configs = [
                ("shortest", "最短距离路线", 0.0, 0.0),
                ("balanced", "均衡清凉推荐", 1.35 * custom_intensity, 0.0),
                ("optimal", "极致林荫遮阴", 5.20 * custom_intensity, 0.0),
            ]
        elif mode == "night_safe":
            configs = [
                ("shortest", "最短距离路线", 0.0, 0.0),
                ("balanced", "均衡明亮推荐", 0.0, 1.40 * custom_intensity),
                ("optimal", "极致安全守望", 0.0, 6.20 * custom_intensity),
            ]
        else:
            configs = [
                ("shortest", "最短距离路线", 0.0, 0.0),
                ("balanced", "均衡舒适路线", 1.2 * custom_intensity, 1.2 * custom_intensity),
                ("optimal", "高舒适安全路线", 3.2 * custom_intensity, 3.2 * custom_intensity),
            ]

        routes = []
        prev_eids_set = set()
        for key, label, a, b in configs:
            w = self._build_edge_weights(mode, total_shade, bldg_shade, safety_index, alpha=a, beta=b)
            nodes, eids = self.solve_single_path(orig_nid, dest_nid, w)
            summary = self.summarize_path(
                key, label, nodes, eids, total_shade, bldg_shade, safety_index, active_poi_xy=active_poi_xy
            )
            # If higher-preference tier selected exact same edges as previous tier, probe alternative corridor
            if routes and set(eids) == prev_eids_set and len(eids) > 4:
                w_alt = w.copy()
                # Penalize middle 70% of shared edges slightly to discover distinct shaded/lit parallel streets
                mid_eids = eids[max(1, len(eids) // 6) : len(eids) - max(1, len(eids) // 6)]
                for me in mid_eids:
                    w_alt[me] *= 1.18
                nodes2, eids2 = self.solve_single_path(orig_nid, dest_nid, w_alt)
                if set(eids2) != prev_eids_set:
                    sum2 = self.summarize_path(
                        key, label, nodes2, eids2, total_shade, bldg_shade, safety_index, active_poi_xy=active_poi_xy
                    )
                    prev_r = routes[-1]
                    is_better_or_valid = (
                        (mode == "day_cool" and sum2["mean_shade_pct"] >= prev_r["mean_shade_pct"] - 1.5 and sum2["total_length_m"] <= routes[0]["total_length_m"] * 1.25)
                        or (mode == "night_safe" and (sum2["mean_safety_pct"] >= prev_r["mean_safety_pct"] - 0.8 or sum2["active_pois_along"] > prev_r["active_pois_along"]) and sum2["total_length_m"] <= routes[0]["total_length_m"] * 1.25)
                    )
                    if is_better_or_valid:
                        eids = eids2
                        summary = sum2
            prev_eids_set = set(eids)
            routes.append(summary)

        # Compute trade-off deltas relative to shortest path
        base = routes[0]
        base_len = max(base["total_length_m"], 1.0)
        for r in routes:
            extra_m = r["total_length_m"] - base["total_length_m"]
            r["extra_length_m"] = round(extra_m, 1)
            r["detour_pct"] = round(extra_m / base_len * 100.0, 1)
            if base["sun_exposed_m"] > 1.0:
                r["sun_reduction_pct"] = round(
                    (base["sun_exposed_m"] - r["sun_exposed_m"]) / base["sun_exposed_m"] * 100.0, 1
                )
            else:
                r["sun_reduction_pct"] = 0.0
            if base["dark_alley_m"] > 1.0:
                r["dark_reduction_pct"] = round(
                    (base["dark_alley_m"] - r["dark_alley_m"]) / base["dark_alley_m"] * 100.0, 1
                )
            else:
                r["dark_reduction_pct"] = 0.0
            r["shade_gain_pts"] = round(r["mean_shade_pct"] - base["mean_shade_pct"], 1)
            r["safety_gain_pts"] = round(r["mean_safety_pct"] - base["mean_safety_pct"], 1)

        return {
            "origin": {"node_id": orig_nid, "snap_dist_m": orig_snap_m, "coordinates": orig_pt},
            "destination": {"node_id": dest_nid, "snap_dist_m": dest_snap_m, "coordinates": dest_pt},
            "mode": mode,
            "routes": routes,
        }
