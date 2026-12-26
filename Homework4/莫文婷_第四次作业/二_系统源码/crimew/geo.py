"""空间工具：H3 网格、局部平面投影、邻接权重、GeoJSON 输出。"""

from __future__ import annotations

import json
from pathlib import Path

import h3
import numpy as np
import pandas as pd

from . import config

# 米/度（在 LAT0 处的等距圆柱近似）
_M_PER_DEG_LAT = 110_540.0
_M_PER_DEG_LON = 111_320.0 * np.cos(np.radians(config.LAT0))


def assign_h3(lat: pd.Series, lon: pd.Series, res: int = config.H3_RES) -> list[str]:
    """经纬度 -> H3 单元索引（向量化程度受限于 h3 的标量 API）。"""
    return [h3.latlng_to_cell(a, b, res) for a, b in zip(lat.to_numpy(), lon.to_numpy())]


def cell_centers(cells) -> tuple[np.ndarray, np.ndarray]:
    """H3 单元 -> 中心点 (lat, lon)。"""
    ll = [h3.cell_to_latlng(c) for c in cells]
    arr = np.asarray(ll, dtype=float)
    return arr[:, 0], arr[:, 1]


def project(lat, lon) -> tuple[np.ndarray, np.ndarray]:
    """经纬度 -> 局部平面米坐标（以 config.LAT0/LON0 为原点）。"""
    lat = np.asarray(lat, dtype=float)
    lon = np.asarray(lon, dtype=float)
    x = (lon - config.LON0) * _M_PER_DEG_LON
    y = (lat - config.LAT0) * _M_PER_DEG_LAT
    return x, y


def neighbor_map(cells) -> dict[str, list[str]]:
    """每个单元的一环邻居（6 个，不含自身）——Gi* 的邻接定义。"""
    return {c: [n for n in h3.grid_disk(c, 1) if n != c] for c in cells}


def spatial_weights(cells, order_idx: dict[str, int], symmetric: bool = False):
    """一环邻接的二值空间权重矩阵（稀疏 dict-of-list 形式，规模 <1e4 足够）。"""
    nb = neighbor_map(cells)
    rows, cols = [], []
    for c, neigh in nb.items():
        i = order_idx[c]
        for n in neigh:
            j = order_idx.get(n)
            if j is not None:
                rows.append(i)
                cols.append(j)
    if symmetric:
        return rows + cols, cols + rows
    return rows, cols


def hex_geojson(records: list[dict], prop_keys: list[str] | None = None) -> dict:
    """把 [{cell, value...}] 转成 GeoJSON FeatureCollection（WGS84, [lon,lat]）。"""
    feats = []
    for rec in records:
        cell = rec["cell"]
        ring = [[lng, lat] for lat, lng in h3.cell_to_boundary(cell)]
        ring.append(ring[0])
        props = {k: rec[k] for k in (prop_keys or rec.keys()) if k != "cell"}
        props["h3"] = cell
        feats.append(
            {
                "type": "Feature",
                "properties": props,
                "geometry": {"type": "Polygon", "coordinates": [ring]},
            }
        )
    return {"type": "FeatureCollection", "features": feats}


def write_geojson(path: Path, fc: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(fc, ensure_ascii=False), encoding="utf-8")
