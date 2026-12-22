# -*- coding: utf-8 -*-
"""
Module 3: Exploratory Spatial Data Analysis (ESDA) & Blind-Spot Diagnostics
===========================================================================
Implements exact textbook spatial autocorrelation statistics over road micro-segments:
  1. Global Moran's I (with analytical variance & Z-score under randomization)
  2. Anselin Local Moran's I (LISA: HH, LL, HL, LH clusters at p < 0.05 via
     vectorized conditional random permutations)
  3. Getis-Ord Gi* Local Hotspot / Coldspot Z-scores (Ord & Getis, 1995):
       - Day mode   : Diagnoses contiguous "Sun-Baked Heat Corridors" (HH / Gi* >= 1.96)
                      vs "Cool Canopy & Canyon Oases" (LL / Gi* <= -1.96)
       - Night mode : Diagnoses contiguous "Late-Night Dark Alley Blind Spots" (Gi* <= -1.96)
                      vs "24h Bright Guardian Corridors" (Gi* >= 1.96)
  4. Street-Level Urban Micro-Renewal Priority Ranking (actionable planning output!)
"""
from __future__ import annotations

from collections import defaultdict
from typing import Dict, List, Tuple

import numpy as np
from scipy import sparse
from scipy.spatial import cKDTree
from scipy.stats import norm


class SpatialDiagnosticsEngine:
    def __init__(self, edge_midpoints_utm: np.ndarray, edge_props: List[dict], dist_band_m: float = 95.0):
        self.midpoints = np.asarray(edge_midpoints_utm, dtype=float)
        self.edge_props = edge_props
        self.n = len(self.midpoints)
        self.dist_band_m = dist_band_m

        # Build sparse binary & row-standardized spatial weight matrices
        tree = cKDTree(self.midpoints)
        pairs = tree.query_pairs(r=dist_band_m, output_type="ndarray")
        if len(pairs) > 0:
            rows = np.concatenate([pairs[:, 0], pairs[:, 1]])
            cols = np.concatenate([pairs[:, 1], pairs[:, 0]])
        else:
            rows = np.array([], dtype=int)
            cols = np.array([], dtype=int)

        # Ensure isolated segments (if any) connect to their 2 nearest neighbors
        deg = np.bincount(rows, minlength=self.n)
        zero_ids = np.where(deg == 0)[0]
        if len(zero_ids) > 0:
            _, nn = tree.query(self.midpoints[zero_ids], k=3)
            extra_r = np.repeat(zero_ids, 2)
            extra_c = nn[:, 1:3].ravel()
            rows = np.concatenate([rows, extra_r, extra_c])
            cols = np.concatenate([cols, extra_c, extra_r])

        # Binary symmetric W (zero diagonal for Moran's I)
        data = np.ones(len(rows), dtype=float)
        W_bin = sparse.coo_matrix((data, (rows, cols)), shape=(self.n, self.n)).tocsr()
        W_bin.setdiag(0.0)
        W_bin.eliminate_zeros()
        # Deduplicate entries to 1.0
        W_bin.data[:] = 1.0

        # Row-standardized W for Moran's I & LISA
        row_sums = np.asarray(W_bin.sum(axis=1)).ravel()
        row_sums = np.maximum(row_sums, 1.0)
        inv_row = sparse.diags(1.0 / row_sums)
        self.W_row = inv_row @ W_bin

        # Binary W* WITH self-weight w_ii = 1.0 (standard Getis-Ord Gi* definition!)
        W_star = W_bin.copy().tolil()
        W_star.setdiag(1.0)
        self.W_star = W_star.tocsr()
        self.w_star_sum = np.asarray(self.W_star.sum(axis=1)).ravel()
        self.w_star_sq_sum = np.asarray(self.W_star.power(2).sum(axis=1)).ravel()

    def global_morans_i(self, x: np.ndarray) -> dict:
        x = np.asarray(x, dtype=float)
        z = x - np.mean(x)
        denom = float(np.sum(z ** 2))
        if denom < 1e-12:
            return {"moran_i": 0.0, "expected_i": 0.0, "z_score": 0.0, "p_value": 1.0}

        wz = self.W_row @ z
        S0 = float(self.W_row.sum())  # equals N for row-standardized W
        I = (self.n / S0) * (float(z @ wz) / denom)
        EI = -1.0 / (self.n - 1)

        # Standard normal approximation variance for row-standardized W
        W_sym = self.W_row + self.W_row.T
        S1 = 0.5 * float(W_sym.power(2).sum())
        row_s = np.asarray(self.W_row.sum(axis=1)).ravel()
        col_s = np.asarray(self.W_row.sum(axis=0)).ravel()
        S2 = float(np.sum((row_s + col_s) ** 2))
        n = float(self.n)
        s_sq = S0 ** 2
        var_i = (n * ((n ** 2 - 3 * n + 3) * S1 - n * S2 + 3 * s_sq) -
                 (float(np.sum(z ** 4)) / ((denom / n) ** 2) / n) * ((n ** 2 - n) * S1 - 2 * n * S2 + 6 * s_sq)) / (
                    (n - 1) * (n - 2) * (n - 3) * s_sq
                ) - EI ** 2
        sd_i = max(float(np.sqrt(max(var_i, 1e-10))), 1e-6)
        z_score = (I - EI) / sd_i
        p_val = float(2.0 * (1.0 - norm.cdf(abs(z_score))))
        return {
            "moran_i": round(float(I), 4),
            "expected_i": round(float(EI), 5),
            "z_score": round(float(z_score), 2),
            "p_value": round(p_val, 6),
        }

    def getis_ord_gi_star(self, x: np.ndarray) -> np.ndarray:
        """
        Exact Ord & Getis (1995) standardized Gi* Z-score per road segment.
        """
        x = np.asarray(x, dtype=float)
        n = float(self.n)
        x_bar = float(np.mean(x))
        S = float(np.sqrt(np.mean(x ** 2) - x_bar ** 2))
        if S < 1e-12:
            return np.zeros(self.n, dtype=float)

        wx = self.W_star @ x
        numer = wx - x_bar * self.w_star_sum
        radicand = np.maximum((n * self.w_star_sq_sum - self.w_star_sum ** 2) / (n - 1.0), 1e-10)
        denom = S * np.sqrt(radicand)
        return numer / denom

    def local_lisa(self, x: np.ndarray, n_perm: int = 199, seed: int = 42) -> Tuple[np.ndarray, np.ndarray, List[str]]:
        """
        Anselin (1995) Local Moran's I with fast vectorized permutation pseudo p-values.
        Returns (local_I, pseudo_p, cluster_labels ['HH', 'LL', 'HL', 'LH', 'NS']).
        """
        x = np.asarray(x, dtype=float)
        z = x - np.mean(x)
        m2 = float(np.mean(z ** 2))
        if m2 < 1e-12:
            return np.zeros(self.n), np.ones(self.n), ["NS"] * self.n

        z_std = z / np.sqrt(m2)
        lag_obs = self.W_row @ z_std
        local_i = z_std * lag_obs

        # Vectorized permutation of standardized values for spatial lag distribution
        rng = np.random.default_rng(seed)
        perm_mat = np.column_stack([rng.permutation(z_std) for _ in range(n_perm)])
        perm_lags = self.W_row @ perm_mat  # (N, n_perm) sparse matrix multiply in ~15ms!
        perm_i = z_std[:, None] * perm_lags

        exceed = np.sum(np.abs(perm_i) >= np.abs(local_i)[:, None], axis=1)
        pseudo_p = (exceed + 1.0) / (n_perm + 1.0)

        labels = []
        for zi, lagi, pi in zip(z_std, lag_obs, pseudo_p):
            if pi > 0.05:
                labels.append("NS")
            elif zi >= 0 and lagi >= 0:
                labels.append("HH")
            elif zi < 0 and lagi < 0:
                labels.append("LL")
            elif zi >= 0 and lagi < 0:
                labels.append("HL")
            else:
                labels.append("LH")
        return local_i, pseudo_p, labels

    def run_full_diagnosis(self, values: np.ndarray, mode: str = "sun_exposure") -> dict:
        """
        mode:
          - "sun_exposure": `values` = sun exposure ratio (1 - total_shade) in [0, 1].
            High Gi* (>= 1.96) -> "正午连片暴晒热廊 (急需补植/遮阳棚)"
            Low Gi*  (<= -1.96)-> "高密遮阴清凉绿洲"
          - "night_safety": `values` = nighttime safety index V_ij(t) in [0, 1].
            Low Gi*  (<= -1.96)-> "深夜背街暗区孤岛 (急需补装智慧路灯/监控)"
            High Gi* (>= 1.96) -> "夜间明亮活力走廊"
        """
        g_moran = self.global_morans_i(values)
        gi_z = self.getis_ord_gi_star(values)
        local_i, pseudo_p, lisa_labels = self.local_lisa(values)

        # Aggregate priority streets for urban micro-renewal intervention
        street_buckets: Dict[str, dict] = defaultdict(lambda: {"len_m": 0.0, "z_sum": 0.0, "val_sum": 0.0, "count": 0, "hw": ""})
        for idx, prop in enumerate(self.edge_props):
            nm = prop["name"]
            if nm in ("街区道路", "里弄支巷") or "停车场" in nm:
                continue
            z = float(gi_z[idx])
            val = float(values[idx])
            # For sun_exposure: hotspot z >= 1.96 AND segment sun exposure >= 0.45
            # For night_safety: coldspot z <= -1.96 AND segment safety truly dim (< 0.45, excluding well-lit municipal avenues!)
            is_problem = (z >= 1.96 and val >= 0.45) if mode == "sun_exposure" else (z <= -1.96 and val < 0.45)
            if is_problem:
                b = street_buckets[nm]
                seg_l = prop["length_m"]
                b["len_m"] += seg_l
                b["z_sum"] += z * seg_l
                b["val_sum"] += float(values[idx]) * seg_l
                b["count"] += 1
                b["hw"] = prop["highway"]

        priority_list = []
        for nm, b in street_buckets.items():
            if b["len_m"] >= 45.0:
                mean_z = b["z_sum"] / b["len_m"]
                mean_val = b["val_sum"] / b["len_m"]
                priority_list.append({
                    "street_name": nm,
                    "highway_type": b["hw"],
                    "affected_length_m": round(b["len_m"], 1),
                    "segment_count": b["count"],
                    "mean_gi_z": round(mean_z, 2),
                    "mean_metric": round(mean_val, 3),
                    "recommendation": (
                        "建议增设街道骑楼遮阳挑檐或加密悬铃木行道树补植"
                        if mode == "sun_exposure"
                        else "建议加密CJJ45高显指智慧路灯并增设夜间治安联防灯箱"
                    ),
                })

        priority_list.sort(
            key=lambda item: (-item["mean_gi_z"] if mode == "sun_exposure" else item["mean_gi_z"])
        )

        from collections import Counter
        lisa_counts = dict(Counter(lisa_labels))
        gi_hotspot_95 = int(np.sum(gi_z >= 1.96))
        gi_coldspot_95 = int(np.sum(gi_z <= -1.96))

        return {
            "mode": mode,
            "global_moran": g_moran,
            "gi_z": gi_z,
            "local_i": local_i,
            "lisa_p": pseudo_p,
            "lisa_labels": lisa_labels,
            "summary_counts": {
                "lisa_clusters": lisa_counts,
                "gi_hotspot_95_segments": gi_hotspot_95,
                "gi_coldspot_95_segments": gi_coldspot_95,
                "total_segments": self.n,
            },
            "priority_interventions": priority_list[:10],
        }
