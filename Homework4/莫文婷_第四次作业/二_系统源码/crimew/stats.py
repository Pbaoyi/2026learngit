"""空间统计与评估指标：Getis-Ord Gi*、Knox 近重复检验、Pinball/PAI。"""

from __future__ import annotations

import numpy as np
import pandas as pd
from scipy.spatial import cKDTree


# ---------------------------------------------------------------- Getis-Ord Gi*
def getis_ord_gi_star(values: np.ndarray, rows, cols, n: int | None = None) -> np.ndarray:
    """Getis-Ord Gi* z 分数（含自身权重 i==j 的定义）。

    参数
    ----
    values : (n,) 观测值向量，按单元索引顺序
    rows, cols : 邻接关系（col 为 row 的邻居），会额外加入 i==i 的对角项

    返回
    ----
    z : (n,) 标准化 z 分数；|z|>1.96 约 95% 显著，|z|>2.58 约 99% 显著

    公式（Ord & Getis 1995，Gi* 版本）：
        z_i = (W_i·x̄ - x̄·Σ_j w_ij) 的偏差形式和，
        分母 s·sqrt( (n·Σw_ij² - (Σw_ij)²) / (n-1) )
    """
    x = np.asarray(values, dtype=float)
    n = n or x.size
    rows = np.asarray(rows, dtype=int)
    cols = np.asarray(cols, dtype=int)

    # 加入自身权重 w_ii = 1
    self_rows = np.arange(n)
    r = np.concatenate([rows, self_rows])
    c = np.concatenate([cols, self_rows])

    # 邻接二值权重：W_i = 度 + 1，S1_i = 度 + 1（权重均为 1）
    w_i = np.bincount(r, minlength=n).astype(float)
    s1_i = np.bincount(r, minlength=n).astype(float)  # 权重平方和，同为 1

    xbar = x.mean()
    s = np.sqrt(np.sum(x * x) / n - xbar * xbar)

    lag = np.bincount(r, weights=x[c], minlength=n)
    num = lag - xbar * w_i
    den = s * np.sqrt(np.maximum((n * s1_i - w_i**2) / (n - 1), 1e-12))
    with np.errstate(divide="ignore", invalid="ignore"):
        z = np.where(den > 0, num / den, 0.0)
    return z


def gi_star_from_frame(df: pd.DataFrame, value_col: str, cells_col: str = "cell"):
    """对 (cell, value) 表算 Gi*，自动补齐缺失单元为 0。

    返回 DataFrame[cell, value, z, p_class]，p_class ∈ hot99/hot95/cold95/cold99/ns
    """
    universe = sorted(df[cells_col].unique())
    idx = {c: i for i, c in enumerate(universe)}
    v = np.zeros(len(universe))
    for c, val in zip(df[cells_col], df[value_col]):
        v[idx[c]] = float(val)

    from . import geo

    rows, cols = geo.spatial_weights(universe, idx)
    z = getis_ord_gi_star(v, rows, cols, n=len(universe))

    out = pd.DataFrame({cells_col: universe, value_col: v, "z": z})
    out["p_class"] = np.select(
        [out.z >= 2.58, out.z >= 1.96, out.z <= -2.58, out.z <= -1.96],
        ["hot99", "hot95", "cold99", "cold95"],
        default="ns",
    )
    return out.sort_values("z", ascending=False).reset_index(drop=True)


# ---------------------------------------------------------------- Knox 近重复
def knox_test(
    coords_m: np.ndarray,
    times_days: np.ndarray,
    dist_max: float,
    time_max: float,
    n_perm: int = 199,
    seed: int = 42,
    max_points: int | None = 40_000,
) -> dict:
    """Knox 近重复检验：距离与时窗同时接近的案件对数是否超随机期望。

    思路
    ----
    1. 用 cKDTree 一次性取出所有距离 ≤ dist_max 的点对（与时间无关）。
    2. 观测统计量 = 其中 |Δt| ≤ time_max 的对数。
    3. 零假设下，保持空间位置不变、随机重排时间标签，重复 n_perm 次得到期望分布。
       (即检验"时间上是否聚集"——近重复效应)
    4. 比值 = 观测/置换均值；p = 置换中 ≥ 观测的比例（单侧）。
    """
    rng = np.random.default_rng(seed)
    coords_m = np.asarray(coords_m, dtype=float)
    t = np.asarray(times_days, dtype=float)

    if max_points is not None and len(t) > max_points:
        keep = rng.choice(len(t), size=max_points, replace=False)
        keep.sort()
        coords_m, t = coords_m[keep], t[keep]

    pairs = cKDTree(coords_m).query_pairs(dist_max, output_type="ndarray")
    if pairs.size == 0:
        return {"obs": 0, "expected": np.nan, "ratio": np.nan, "p": np.nan, "n_pairs": 0}

    i, j = pairs[:, 0], pairs[:, 1]
    obs = int(np.sum(np.abs(t[i] - t[j]) <= time_max))

    sims = np.empty(n_perm)
    for k in range(n_perm):
        tp = rng.permutation(t)
        sims[k] = np.sum(np.abs(tp[i] - tp[j]) <= time_max)

    exp = float(sims.mean())
    ge = int(np.sum(sims >= obs))
    return {
        "obs": obs,
        "expected": exp,
        "ratio": float(obs / exp) if exp > 0 else np.nan,
        "p": (ge + 1) / (n_perm + 1),
        "n_pairs": int(pairs.shape[0]),
        "n_perm": n_perm,
    }


# ---------------------------------------------------------------- 评估指标
def pai(y_true: np.ndarray, risk: np.ndarray, k_pct: float) -> dict:
    """Prediction Accuracy Index（命中率 / 覆盖面积比）。

    PAI@k = (被 top-k 单元覆盖的犯罪占比) / (top-k 单元占研究单元的比例)

    PAI = 1 表示与随机铺警力等价；> 1 才是有效果。这是热点警务的标准指标。
    """
    y_true = np.asarray(y_true, dtype=float)
    risk = np.asarray(risk, dtype=float)
    n = y_true.size
    k = max(1, int(round(n * k_pct)))
    order = np.argsort(-risk)
    top = order[:k]

    total = y_true.sum()
    captured = y_true[top].sum()
    hit_rate = captured / total if total > 0 else np.nan
    area_share = k / n
    return {
        "k_pct": k_pct,
        "k_cells": k,
        "captured": float(captured),
        "hit_rate": float(hit_rate),
        "area_share": float(area_share),
        "pai": float(hit_rate / area_share) if area_share > 0 and total > 0 else np.nan,
    }


def precision_at_k(y_true: np.ndarray, risk: np.ndarray, k: int) -> float:
    """top-k 单元中有实际发案的单元比例。"""
    order = np.argsort(-np.asarray(risk, dtype=float))[:k]
    return float((np.asarray(y_true)[order] > 0).mean())


def spearman(a: np.ndarray, b: np.ndarray) -> float:
    """排序一致性（不引入 scipy.stats 的重依赖）。"""
    a = pd.Series(np.asarray(a, dtype=float)).rank()
    b = pd.Series(np.asarray(b, dtype=float)).rank()
    return float(np.corrcoef(a, b)[0, 1])
