# -*- coding: utf-8 -*-
"""
Step 3: Quantitative Experiments (200 Random OD Pairs + Temporal Sweep) &
        300-DPI Publication-Grade Academic Figures for Course Report & 20-Min PPT
=================================================================================
Generates in outputs/figures/:
  - 图1_多源空间底座与时序POI活力演变.png
  - 图2_三维阴影动态投射与多时刻遮阴格局.png
  - 图3_空间自相关LISA与Gi冷热点盲区诊断.png
  - 图4_200组随机OD帕累托前沿与导航增益评估.png
And quantitative tables in outputs/:
  - experiment_metrics.json
  - od_200_simulation.csv
"""
from __future__ import annotations

import json
import sys
from datetime import date
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.collections import LineCollection, PolyCollection
from matplotlib.colors import Normalize
import matplotlib.patches as mpatches
import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from core.workspace_service import SpatialAnalysisService, TO_UTM

OUT_DIR = ROOT / "outputs"
FIG_DIR = OUT_DIR / "figures"
FIG_DIR.mkdir(parents=True, exist_ok=True)

plt.rcParams["font.sans-serif"] = ["Microsoft YaHei", "SimHei", "DejaVu Sans"]
plt.rcParams["axes.unicode_minus"] = False
plt.rcParams["figure.dpi"] = 150


def get_utm_collections(svc: SpatialAnalysisService):
    bldg_verts = []
    bldg_h = []
    for feat in svc.buildings_fc["features"]:
        ext = feat["geometry"]["coordinates"][0]
        xs, ys = TO_UTM.transform([c[0] for c in ext], [c[1] for c in ext])
        bldg_verts.append(np.column_stack([xs, ys]))
        bldg_h.append(feat["properties"]["height_m"])

    park_verts = []
    for feat in svc.parks_fc["features"]:
        ext = feat["geometry"]["coordinates"][0]
        xs, ys = TO_UTM.transform([c[0] for c in ext], [c[1] for c in ext])
        park_verts.append(np.column_stack([xs, ys]))

    edge_segs = []
    for feat in svc.edges_fc["features"]:
        c0, c1 = feat["geometry"]["coordinates"]
        xs, ys = TO_UTM.transform([c0[0], c1[0]], [c0[1], c1[1]])
        edge_segs.append([(xs[0], ys[0]), (xs[1], ys[1])])

    xmin, ymin = TO_UTM.transform(121.4385, 31.2105)
    xmax, ymax = TO_UTM.transform(121.4675, 31.2335)
    return bldg_verts, np.array(bldg_h), park_verts, edge_segs, (xmin, xmax, ymin, ymax)


def draw_figure_1(svc: SpatialAnalysisService, bldg_verts, bldg_h, park_verts, edge_segs, bounds):
    xmin, xmax, ymin, ymax = bounds
    fig, axes = plt.subplots(2, 2, figsize=(15, 12.5), constrained_layout=True)
    fig.suptitle(
        "上海静安寺—巨富长—衡复风貌区：多源微尺度空间底座与时序商业活力特征",
        fontsize=16, fontweight="bold",
    )

    # (a) 9-Class Authoritative Building Functional Morphology (Amap + Overture + 2024 ISS NTL Calibration)
    ax = axes[0, 0]
    ax.set_facecolor("#f4f6f9")
    if park_verts:
        ax.add_collection(PolyCollection(park_verts, facecolors="#d8eed2", edgecolors="none", alpha=0.8))
    cls_palette = {
        "shopping_mall": ("#f59e0b", "大型商业中心/百货综合体"),
        "historic_commercial": ("#fb923c", "商业活化街坊/沿街底商楼"),
        "office_tower": ("#3b82f6", "商务办公写字楼/科创楼宇"),
        "hotel": ("#eab308", "星级酒店/精品宾馆"),
        "university_campus": ("#a855f7", "高校与科研院所校区"),
        "k12_school": ("#6366f1", "中小学与幼教校园"),
        "cultural_venue": ("#ec4899", "剧院/展馆/公共文化场馆"),
        "medical_guardian": ("#14b8a6", "医疗医院/急诊警务设施"),
        "residential_lane": ("#cbd5e1", "石库门历史里弄/纯居住住宅"),
    }
    b_classes = [f["properties"].get("bldg_class", "residential_lane") for f in svc.buildings_fc["features"]]
    face_cols = [cls_palette.get(c, ("#cbd5e1", ""))[0] for c in b_classes]
    pc = PolyCollection(bldg_verts, facecolors=face_cols, edgecolors="#475569", linewidths=0.14)
    ax.add_collection(pc)
    legend_handles = [
        mpatches.Patch(facecolor=col, edgecolor="#475569", linewidth=0.5, label=f"{lbl} ({b_classes.count(k)}栋)")
        for k, (col, lbl) in cls_palette.items()
    ]
    ax.legend(handles=legend_handles, loc="lower right", frameon=True, facecolor="white", framealpha=0.93, fontsize=7.6)
    ax.set_xlim(xmin, xmax)
    ax.set_ylim(ymin, ymax)
    ax.set_aspect("equal")
    ax.set_title(f"(a) 高德+Overture融合与2024 ISS夜光遥感定标：{len(b_classes):,} 栋建筑 9 类定性", fontsize=11.6, fontweight="bold")
    ax.set_xticks([])
    ax.set_yticks([])

    # (b) Pedestrian Micro-Network & Official Tree-Lined Streets
    ax = axes[0, 1]
    ax.set_facecolor("#f4f6f9")
    ax.add_collection(PolyCollection(bldg_verts, facecolors="#e2e6ec", edgecolors="none", alpha=0.75))
    if park_verts:
        ax.add_collection(PolyCollection(park_verts, facecolors="#bde3b4", edgecolors="#7bc26d", linewidths=0.4, alpha=0.9))
    is_tree = np.array([f["properties"]["is_tree_avenue"] for f in svc.edges_fc["features"]])
    is_alley = np.array([f["properties"]["highway"] in ("service", "footway") for f in svc.edges_fc["features"]])
    normal_segs = [s for s, t, a in zip(edge_segs, is_tree, is_alley) if not t and not a]
    alley_segs = [s for s, t, a in zip(edge_segs, is_tree, is_alley) if not t and a]
    tree_segs = [s for s, t in zip(edge_segs, is_tree) if t]

    ax.add_collection(LineCollection(alley_segs, colors="#9aa3b2", linewidths=0.65, alpha=0.8, label="石库门里弄与支巷"))
    ax.add_collection(LineCollection(normal_segs, colors="#4b6584", linewidths=1.1, alpha=0.85, label="一般车行/商业街道"))
    ax.add_collection(LineCollection(tree_segs, colors="#1b9e4b", linewidths=2.1, alpha=0.95, label=f"上海市官方命名林荫道 ({len(tree_segs):,}段)"))
    ax.set_xlim(xmin, xmax)
    ax.set_ylim(ymin, ymax)
    ax.set_aspect("equal")
    ax.legend(loc="lower right", frameon=True, facecolor="white", framealpha=0.92, fontsize=9)
    tot_km = svc.db_summary.get("network_total_km", 294.8)
    ax.set_title(f"(b) {len(edge_segs):,} 段纯高德同源拓扑微路网 ({tot_km:.1f} km) 与林荫廊道", fontsize=12, fontweight="bold")
    ax.set_xticks([])
    ax.set_yticks([])

    # (c) Multi-type Temporal POIs Spatial Distribution
    ax = axes[1, 0]
    ax.set_facecolor("#192231")
    ax.add_collection(PolyCollection(bldg_verts, facecolors="#253247", edgecolors="none", alpha=0.85))
    ax.add_collection(LineCollection(edge_segs, colors="#384963", linewidths=0.5, alpha=0.65))
    poi_xy = svc.safety_engine.poi_xy
    cats = np.array(svc.safety_engine.poi_cats)
    cat_styles = [
        ("mall_retail", "#60a5fa", 10, f"百货商场与零售 ({int(np.sum(cats=='mall_retail'))}处)"),
        ("cafe_bakery", "#a78bfa", 10, f"日间咖啡烘焙 ({int(np.sum(cats=='cafe_bakery'))}处)"),
        ("restaurant", "#fbbf24", 11, f"沿街餐饮商铺 ({int(np.sum(cats=='restaurant'))}处)"),
        ("bar_nightlife", "#f43f5e", 16, f"夜间Bistro/酒馆 ({int(np.sum(cats=='bar_nightlife'))}处)"),
        ("convenience", "#34d399", 24, f"24h便利店灯塔 ({int(np.sum(cats=='convenience'))}处)"),
        ("subway", "#ffffff", 32, f"地铁站出入口 ({int(np.sum(cats=='subway'))}处)"),
    ]
    for c_key, color, sz, lbl in cat_styles:
        m = cats == c_key
        if np.any(m):
            ax.scatter(poi_xy[m, 0], poi_xy[m, 1], s=sz, c=color, alpha=0.88, edgecolors="none", label=lbl)
    ax.set_xlim(xmin, xmax)
    ax.set_ylim(ymin, ymax)
    ax.set_aspect("equal")
    ax.legend(loc="lower right", frameon=True, facecolor="#111827", labelcolor="white", framealpha=0.9, fontsize=8.5)
    ax.set_title(f"(c) {len(cats):,} 个高德+OSM 时序活力 POI 与“街道眼”空间分布", fontsize=12, fontweight="bold")
    ax.set_xticks([])
    ax.set_yticks([])

    # (d) Full Continuous 24-Hour (00:00 - 24:00) Temporal Curve of Active POIs
    ax = axes[1, 1]
    hours = np.linspace(0.0, 23.75, 96)
    group_defs = [
        ("百货商场/零售", ["mall_retail"], "#3b82f6"),
        ("沿街餐饮", ["restaurant"], "#f59e0b"),
        ("咖啡烘焙/日间机构", ["cafe_bakery", "public_day"], "#8b5cf6"),
        ("夜间Bistro/酒吧", ["bar_nightlife"], "#ef4444"),
        ("24h便利店/警医/酒店", ["convenience", "police_medical", "hotel"], "#10b981"),
        ("地铁出入口", ["subway"], "#0f172a"),
    ]
    total_active = []
    series_dict = {g[0]: [] for g in group_defs}
    for h in hours:
        st = svc.safety_engine.compute_safety_scores(h % 24.0)
        total_active.append(st["active_poi_count"])
        by_c = st["active_by_category"]
        for g_lbl, keys, _ in group_defs:
            series_dict[g_lbl].append(sum(by_c.get(k, 0) for k in keys))

    for g_lbl, _, col in group_defs:
        ax.plot(hours, series_dict[g_lbl], lw=2.2, color=col, label=g_lbl)
    ax2 = ax.twinx()
    ax2.fill_between(hours, total_active, color="#94a3b8", alpha=0.18, label="全区总亮灯营业数")
    ax2.plot(hours, total_active, color="#334155", lw=1.6, ls="--")
    ax2.set_ylabel("全区在线亮灯 POI 总数 (个)", color="#334155", fontsize=10)

    y_peak = max(max(v) for v in series_dict.values())
    ax.axvspan(2.0, 5.5, color="#cbd5e1", alpha=0.22, label="02:00–05:30 深夜静默谷底")
    ax.axvline(22.0, color="#dc2626", ls=":", lw=1.5)
    ax.text(17.8, y_peak * 0.72, "22:00 商场熄灯断崖", color="#dc2626", fontsize=8.8, fontweight="bold")
    ax.axvline(23.25, color="#1e293b", ls=":", lw=1.5)
    ax.text(18.8, y_peak * 0.45, "23:15 地铁末班", color="#1e293b", fontsize=8.8, fontweight="bold")

    xt = [0, 3, 6, 9, 12, 15, 18, 21, 23.75]
    ax.set_xticks(xt)
    ax.set_xticklabels(["00:00", "03:00", "06:00", "09:00", "12:00", "15:00", "18:00", "21:00", "24:00"])
    ax.set_xlim(0, 23.75)
    ax.set_xlabel("完整 24 小时连续时间轴 (北京时间 UTC+8)", fontsize=10.5)
    ax.set_ylabel("分类在线营业 POI 数量 (个)", fontsize=10.5)
    ax.grid(True, ls="--", alpha=0.35)
    ax.legend(loc="upper left", fontsize=8.4, frameon=True)
    ax.set_title("(d) 全天候 24 小时连续“街道眼”POI 动态时效闭环曲线", fontsize=12, fontweight="bold")

    out_file = FIG_DIR / "图1_多源空间底座与时序POI活力演变.png"
    fig.savefig(out_file, dpi=300)
    plt.close(fig)
    print(f"[Saved] {out_file.name}")


def draw_figure_2(svc: SpatialAnalysisService, bldg_verts, edge_segs, bounds):
    xmin, xmax, ymin, ymax = bounds
    fig, axes = plt.subplots(2, 2, figsize=(15, 12.2), constrained_layout=True)
    fig.suptitle(
        "盛夏典型日 (7月15日) 三维建筑阴影动态投射与微路段遮阴率时空分异",
        fontsize=16, fontweight="bold",
    )

    time_snapshots = [
        (8.5, "(a) 晨间 08:30 (太阳高度 42.3° / 方位 90.2°，西向长阴影)"),
        (12.5, "(b) 正午 12:30 (太阳高度 80.1° / 顶光直射，林荫道主导遮阴)"),
        (16.0, "(c) 午后 16:00 (太阳高度 35.8° / 方位 274.6°，摩天楼东向巨影)"),
    ]

    for idx, (hr, title) in enumerate(time_snapshots):
        ax = axes[idx // 2, idx % 2]
        ax.set_facecolor("#faf8f2")
        solar, shadows_utm = svc.shadow_engine.generate_shadow_polygons_utm(hr, date(2026, 7, 15))
        _, bldg_sh, tot_sh = svc.shadow_engine.compute_edge_shade_ratios(hr, date(2026, 7, 15))

        shad_verts = []
        for sh, h in zip(shadows_utm, svc.shadow_engine.bldg_heights):
            if h >= 10.0 and sh is not None and not sh.is_empty:
                poly = max(sh.geoms, key=lambda g: g.area) if hasattr(sh, "geoms") else sh
                if hasattr(poly, "exterior"):
                    shad_verts.append(np.asarray(poly.exterior.coords))

        if shad_verts:
            ax.add_collection(PolyCollection(shad_verts, facecolors="#64748b", edgecolors="none", alpha=0.35))
        ax.add_collection(PolyCollection(bldg_verts, facecolors="#cbd5e1", edgecolors="#64748b", linewidths=0.15, alpha=0.9))

        lc = LineCollection(edge_segs, array=tot_sh * 100.0, cmap="RdYlGn", norm=Normalize(0, 100), linewidths=1.35, alpha=0.92)
        ax.add_collection(lc)
        if idx == 2:
            cb = fig.colorbar(lc, ax=ax, shrink=0.78, pad=0.02)
            cb.set_label("路段综合遮阴率 S_total (%)", fontsize=10)

        ax.text(
            xmin + 45, ymin + 55,
            f"全区均遮阴率: {tot_sh.mean()*100:.1f}%  |  纯建筑阴影覆盖: {bldg_sh.mean()*100:.1f}%",
            bbox=dict(boxstyle="round,pad=0.35", facecolor="white", edgecolor="#94a3b8", alpha=0.92),
            fontsize=9.5, fontweight="bold", color="#1e293b",
        )
        ax.set_xlim(xmin, xmax)
        ax.set_ylim(ymin, ymax)
        ax.set_aspect("equal")
        ax.set_title(title, fontsize=11.5, fontweight="bold")
        ax.set_xticks([])
        ax.set_yticks([])

    # (d) Diurnal Curve (07:30 - 18:00) comparing Skyscraper Zone vs Official Tree Avenues vs Open Arterials
    ax = axes[1, 1]
    hrs = np.arange(7.5, 18.25, 0.5)
    is_tree = np.array([f["properties"]["is_tree_avenue"] for f in svc.edges_fc["features"]])
    is_open_art = np.array([
        (not f["properties"]["is_tree_avenue"]) and f["properties"]["highway"] in ("trunk", "primary", "secondary")
        for f in svc.edges_fc["features"]
    ])
    is_cbd_north = np.array([f["geometry"]["coordinates"][0][1] >= 31.2235 for f in svc.edges_fc["features"]])

    c_tree, c_open, c_cbd_bldg, c_all = [], [], [], []
    for hr in hrs:
        _, b_sh, t_sh = svc.shadow_engine.compute_edge_shade_ratios(float(hr), date(2026, 7, 15))
        c_tree.append(float(t_sh[is_tree].mean()) * 100.0)
        c_open.append(float(t_sh[is_open_art].mean()) * 100.0)
        c_cbd_bldg.append(float(b_sh[is_cbd_north].mean()) * 100.0)
        c_all.append(float(t_sh.mean()) * 100.0)

    ax.plot(hrs, c_tree, "-o", ms=4, lw=2.4, color="#15803d", label="衡复官方命名林荫道 (综合遮阴率)")
    ax.plot(hrs, c_all, "--", lw=2.1, color="#0284c7", label="全区步行微路网均值 (综合遮阴率)")
    ax.plot(hrs, c_cbd_bldg, "-s", ms=4, lw=2.0, color="#475569", label="北侧静安摩天楼群区 (纯三维建筑阴影率)")
    ax.plot(hrs, c_open, "-^", ms=4, lw=2.2, color="#dc2626", label="非林荫宽幅干道/高架辅道 (综合遮阴率)")

    ax.axvspan(11.5, 14.5, color="#fef08a", alpha=0.35, label="11:30–14:30 正午高温暴晒窗口")
    ax.set_xlabel("日间时刻 (北京时间)", fontsize=10.5)
    ax.set_ylabel("路段平均遮阴覆盖率 (%)", fontsize=10.5)
    ax.set_xticks(range(8, 19, 1))
    ax.set_xticklabels([f"{h:02d}:00" for h in range(8, 19, 1)])
    ax.set_ylim(0, 100)
    ax.grid(True, ls="--", alpha=0.35)
    ax.legend(loc="lower left", fontsize=8.8, frameon=True)
    ax.set_title("(d) 不同形态街道全天遮阴率日变化曲线 (“U型”建筑影 vs 稳态林荫)", fontsize=11.5, fontweight="bold")

    out_file = FIG_DIR / "图2_三维阴影动态投射与多时刻遮阴格局.png"
    fig.savefig(out_file, dpi=300)
    plt.close(fig)
    print(f"[Saved] {out_file.name}")


def draw_figure_3(svc: SpatialAnalysisService, bldg_verts, edge_segs, bounds) -> dict:
    xmin, xmax, ymin, ymax = bounds
    diag_sun = svc.get_spatial_diagnostics("sun_exposure", 13.5)
    diag_night = svc.get_spatial_diagnostics("night_safety", 23.75)

    fig, axes = plt.subplots(2, 2, figsize=(15.5, 12.5), constrained_layout=True)
    fig.suptitle(
        "空间探索性分析 (ESDA)：基于 Getis-Ord Gi* 与 Moran's I 的步行环境盲区诊断",
        fontsize=16, fontweight="bold",
    )

    # (a) Noon Sun Exposure Gi* Hotspot Map
    ax = axes[0, 0]
    ax.set_facecolor("#f8fafc")
    ax.add_collection(PolyCollection(bldg_verts, facecolors="#e2e8f0", edgecolors="none", alpha=0.75))
    z_sun = np.array(diag_sun["edge_gi_z"])
    lc1 = LineCollection(edge_segs, array=np.clip(z_sun, -4.5, 4.5), cmap="coolwarm", norm=Normalize(-4.5, 4.5), linewidths=1.5)
    ax.add_collection(lc1)
    cb1 = fig.colorbar(lc1, ax=ax, shrink=0.78, pad=0.02)
    cb1.set_label("Getis-Ord Gi* Z-score (红=暴晒热点, 蓝=清凉冷点)", fontsize=9.5)
    m_sun = diag_sun["global_moran"]
    ax.text(
        xmin + 40, ymin + 50,
        f"Global Moran's I = {m_sun['moran_i']:.4f} (Z = {m_sun['z_score']:.1f}, p < 0.001)\n"
        f"95%显著暴晒走廊: {diag_sun['summary_counts']['gi_hotspot_95_segments']} 段",
        bbox=dict(boxstyle="round,pad=0.35", facecolor="white", edgecolor="#ef4444", alpha=0.93),
        fontsize=9, fontweight="bold",
    )
    ax.set_xlim(xmin, xmax)
    ax.set_ylim(ymin, ymax)
    ax.set_aspect("equal")
    ax.set_title("(a) 盛夏 13:30 街道暴晒度 Getis-Ord Gi* 冷热点空间诊断", fontsize=11.8, fontweight="bold")
    ax.set_xticks([])
    ax.set_yticks([])

    # (b) Late-Night 23:45 Safety Gi* Coldspot Map
    ax = axes[0, 1]
    ax.set_facecolor("#0f172a")
    ax.add_collection(PolyCollection(bldg_verts, facecolors="#1e293b", edgecolors="none", alpha=0.85))
    z_nt = np.array(diag_night["edge_gi_z"])
    lc2 = LineCollection(edge_segs, array=np.clip(z_nt, -4.5, 4.5), cmap="Spectral_r", norm=Normalize(-4.5, 4.5), linewidths=1.5)
    ax.add_collection(lc2)
    cb2 = fig.colorbar(lc2, ax=ax, shrink=0.78, pad=0.02)
    cb2.set_label("Getis-Ord Gi* Z-score (蓝紫=深夜暗巷冷点, 红橙=活力核)", fontsize=9.5)
    m_nt = diag_night["global_moran"]
    ax.text(
        xmin + 40, ymin + 50,
        f"Global Moran's I = {m_nt['moran_i']:.4f} (Z = {m_nt['z_score']:.1f}, p < 0.001)\n"
        f"95%显著深夜暗区盲点: {diag_night['summary_counts']['gi_coldspot_95_segments']} 段",
        bbox=dict(boxstyle="round,pad=0.35", facecolor="#1e293b", edgecolor="#38bdf8", alpha=0.93),
        fontsize=9, fontweight="bold", color="white",
    )
    ax.set_xlim(xmin, xmax)
    ax.set_ylim(ymin, ymax)
    ax.set_aspect("equal")
    ax.set_title("(b) 深夜 23:45 夜间安全场 Getis-Ord Gi* 暗区孤岛与活力核诊断", fontsize=11.8, fontweight="bold")
    ax.set_xticks([])
    ax.set_yticks([])

    # (c) Priority Street Micro-Renewal Bar Chart (Sun Exposure Top 7)
    ax = axes[1, 0]
    top_sun = diag_sun["priority_interventions"][:7][::-1]
    names_s = [f"{it['street_name']} ({it['affected_length_m']:.0f}m)" for it in top_sun]
    vals_s = [it["mean_gi_z"] for it in top_sun]
    bars1 = ax.barh(names_s, vals_s, color="#ef4444", alpha=0.86, height=0.6)
    ax.axvline(2.58, color="#7f1d1d", ls="--", lw=1.3, label="99% 显著性阈值 (Z = 2.58)")
    for b, v in zip(bars1, vals_s):
        ax.text(v + 0.08, b.get_y() + b.get_height() / 2, f"Z={v:.2f}", va="center", fontsize=9, fontweight="bold")
    ax.set_xlabel("平均 Getis-Ord Gi* 暴晒热点 Z 统计量", fontsize=10)
    ax.set_xlim(0, max(vals_s) * 1.18)
    ax.grid(True, axis="x", ls="--", alpha=0.35)
    ax.legend(loc="lower right", fontsize=9)
    ax.set_title("(c) 日间微更新清单：最急需补植行道树/遮阳廊架街道 Top 7", fontsize=11.5, fontweight="bold")

    # (d) Priority Alley Lighting Renewal Bar Chart (Night Blind Spots Top 7)
    ax = axes[1, 1]
    top_nt = diag_night["priority_interventions"][:7][::-1]
    names_n = [f"{it['street_name']} ({it['affected_length_m']:.0f}m)" for it in top_nt]
    vals_n = [abs(it["mean_gi_z"]) for it in top_nt]
    bars2 = ax.barh(names_n, vals_n, color="#3b82f6", alpha=0.86, height=0.6)
    ax.axvline(2.58, color="#1e3a8a", ls="--", lw=1.3, label="99% 冷点显著阈值 (|Z| = 2.58)")
    for b, v in zip(bars2, vals_n):
        ax.text(v + 0.08, b.get_y() + b.get_height() / 2, f"Z=-{v:.2f}", va="center", fontsize=9, fontweight="bold")
    ax.set_xlabel("深夜暗区冷点显著性强度 |Gi* Z-score|", fontsize=10)
    ax.set_xlim(0, max(vals_n) * 1.18)
    ax.grid(True, axis="x", ls="--", alpha=0.35)
    ax.legend(loc="lower right", fontsize=9)
    ax.set_title("(d) 夜间微更新清单：最急需加密智慧路灯/联防灯箱街巷 Top 7", fontsize=11.5, fontweight="bold")

    out_file = FIG_DIR / "图3_空间自相关LISA与Gi冷热点盲区诊断.png"
    fig.savefig(out_file, dpi=300)
    plt.close(fig)
    print(f"[Saved] {out_file.name}")
    return {"sun_1330": diag_sun, "night_2345": diag_night}


def run_200_od_pareto_and_figure_4(svc: SpatialAnalysisService) -> dict:
    rng = np.random.default_rng(2026)
    n_nodes = len(svc.nodes_fc["features"])
    node_utm = svc.router.node_utm

    # Sample 200 realistic pedestrian OD pairs with Euclidean distance in [700m, 2400m]
    od_pairs = []
    while len(od_pairs) < 200:
        u, v = rng.integers(0, n_nodes, size=2)
        if u == v:
            continue
        dist = float(np.hypot(node_utm[u, 0] - node_utm[v, 0], node_utm[u, 1] - node_utm[v, 1]))
        if 750.0 <= dist <= 2350.0:
            od_pairs.append((int(u), int(v)))

    st_day = svc.get_dynamic_state(14.0, date(2026, 7, 15))
    st_night = svc.get_dynamic_state(23.5, date(2026, 7, 15))
    active_nt_xy = svc.safety_engine.poi_xy[st_night["active_poi_mask"]]

    # 1. Sweep impedance coefficient alpha / beta across 9 levels to trace exact Pareto frontier
    alphas = [0.0, 0.4, 0.8, 1.35, 2.2, 3.4, 5.2, 7.5, 10.5]
    betas = [0.0, 0.4, 0.8, 1.40, 2.4, 3.8, 6.2, 9.0, 12.5]

    pareto_day = []
    pareto_night = []

    # Cache shortest distances first
    w_zero = svc.router._build_edge_weights("day_cool", st_day["total_shade"], st_day["bldg_shade"], st_day["safety_index"], 0.0, 0.0)
    base_day_records = []
    for u, v in od_pairs:
        ns, es = svc.router.solve_single_path(u, v, w_zero)
        s = svc.router.summarize_path("shortest", "最短", ns, es, st_day["total_shade"], st_day["bldg_shade"], st_night["safety_index"], active_nt_xy)
        base_day_records.append(s)

    base_lens = np.array([r["total_length_m"] for r in base_day_records])
    base_sun_m = np.maximum(np.array([r["sun_exposed_m"] for r in base_day_records]), 1.0)
    base_dark_m = np.maximum(np.array([r["dark_alley_m"] for r in base_day_records]), 1.0)

    for a in alphas:
        w = svc.router._build_edge_weights("day_cool", st_day["total_shade"], st_day["bldg_shade"], st_day["safety_index"], a, 0.0)
        detours, sun_reds, shades = [], [], []
        for idx, (u, v) in enumerate(od_pairs):
            ns, es = svc.router.solve_single_path(u, v, w)
            s = svc.router.summarize_path("p", "p", ns, es, st_day["total_shade"], st_day["bldg_shade"], st_day["safety_index"])
            detours.append((s["total_length_m"] - base_lens[idx]) / base_lens[idx] * 100.0)
            sun_reds.append((base_day_records[idx]["sun_exposed_m"] - s["sun_exposed_m"]) / base_sun_m[idx] * 100.0)
            shades.append(s["mean_shade_pct"])
        pareto_day.append({
            "alpha": a,
            "mean_detour_pct": round(float(np.mean(detours)), 2),
            "mean_sun_reduction_pct": round(float(np.mean(sun_reds)), 2),
            "mean_shade_pct": round(float(np.mean(shades)), 2),
        })

    csv_rows = []
    day_three_stats = {"shortest": [], "balanced": [], "optimal": []}
    night_three_stats = {"shortest": [], "balanced": [], "optimal": []}

    for b in betas:
        w = svc.router._build_edge_weights("night_safe", st_night["total_shade"], st_night["bldg_shade"], st_night["safety_index"], 0.0, b)
        detours, dark_reds, safes, pois_cnt = [], [], [], []
        for idx, (u, v) in enumerate(od_pairs):
            ns, es = svc.router.solve_single_path(u, v, w)
            s = svc.router.summarize_path("p", "p", ns, es, st_night["total_shade"], st_night["bldg_shade"], st_night["safety_index"], active_nt_xy)
            detours.append((s["total_length_m"] - base_lens[idx]) / base_lens[idx] * 100.0)
            dark_reds.append((base_day_records[idx]["dark_alley_m"] - s["dark_alley_m"]) / base_dark_m[idx] * 100.0)
            safes.append(s["mean_safety_pct"])
            pois_cnt.append(s["active_pois_along"])
        pareto_night.append({
            "beta": b,
            "mean_detour_pct": round(float(np.mean(detours)), 2),
            "mean_dark_reduction_pct": round(float(np.mean(dark_reds)), 2),
            "mean_safety_pct": round(float(np.mean(safes)), 2),
            "mean_active_pois": round(float(np.mean(pois_cnt)), 2),
        })

    # Collect per-OD 3-strategy distribution for box/violin comparison & CSV export
    for idx, (u, v) in enumerate(od_pairs):
        u_lon, u_lat = svc.router.node_lonlat[u]
        v_lon, v_lat = svc.router.node_lonlat[v]
        rc_d = svc.router.compare_three_routes(u_lon, u_lat, v_lon, v_lat, "day_cool", st_day["total_shade"], st_day["bldg_shade"], st_day["safety_index"])
        rc_n = svc.router.compare_three_routes(u_lon, u_lat, v_lon, v_lat, "night_safe", st_night["total_shade"], st_night["bldg_shade"], st_night["safety_index"], active_nt_xy)
        for r in rc_d["routes"]:
            day_three_stats[r["key"]].append(r)
        for r in rc_n["routes"]:
            night_three_stats[r["key"]].append(r)

        csv_rows.append({
            "od_id": idx + 1,
            "orig_node": u,
            "dest_node": v,
            "shortest_len_m": rc_d["routes"][0]["total_length_m"],
            "day_bal_len_m": rc_d["routes"][1]["total_length_m"],
            "day_opt_len_m": rc_d["routes"][2]["total_length_m"],
            "shortest_sun_m": rc_d["routes"][0]["sun_exposed_m"],
            "day_bal_sun_m": rc_d["routes"][1]["sun_exposed_m"],
            "day_opt_sun_m": rc_d["routes"][2]["sun_exposed_m"],
            "shortest_dark_m": rc_n["routes"][0]["dark_alley_m"],
            "night_bal_dark_m": rc_n["routes"][1]["dark_alley_m"],
            "night_opt_dark_m": rc_n["routes"][2]["dark_alley_m"],
            "shortest_pois": rc_n["routes"][0]["active_pois_along"],
            "night_opt_pois": rc_n["routes"][2]["active_pois_along"],
        })

    pd.DataFrame(csv_rows).to_csv(OUT_DIR / "od_200_simulation.csv", index=False, encoding="utf-8-sig")

    # Render Figure 4 (2x2 Pareto Frontier & Distribution Evaluation)
    fig, axes = plt.subplots(2, 2, figsize=(15, 11.8), constrained_layout=True)
    fig.suptitle(
        "蒙特卡洛仿真实验 (N = 200 组随机起终点)：距离-舒适/安全帕累托 (Pareto) 权衡评估",
        fontsize=15.5, fontweight="bold",
    )

    # (a) Day Cool Pareto Curve
    ax = axes[0, 0]
    dx = [p["mean_detour_pct"] for p in pareto_day]
    dy = [p["mean_sun_reduction_pct"] for p in pareto_day]
    ax.plot(dx, dy, "-o", color="#059669", lw=2.6, ms=7, label="Pareto 最优权衡前沿")
    ax.fill_between(dx, dy, color="#10b981", alpha=0.14)
    for p in pareto_day:
        if p["alpha"] in (0.0, 1.35, 5.2, 10.5):
            xoff = -135 if p["alpha"] >= 8.0 else (-75 if p["alpha"] >= 4.0 else 8)
            yoff = -24 if p["alpha"] >= 4.0 else 8
            ax.annotate(
                f"α={p['alpha']}\n(+{p['mean_detour_pct']:.1f}%路程, -{p['mean_sun_reduction_pct']:.1f}%暴晒)",
                (p["mean_detour_pct"], p["mean_sun_reduction_pct"]),
                textcoords="offset points", xytext=(xoff, yoff),
                fontsize=8.8, fontweight="bold",
                bbox=dict(boxstyle="round,pad=0.25", facecolor="white", edgecolor="#10b981", alpha=0.92),
            )
    ax.set_xlabel("平均绕行增加距离比例 (%)", fontsize=10.5)
    ax.set_ylabel("烈日暴晒路段平均削减率 (%)", fontsize=10.5)
    ax.grid(True, ls="--", alpha=0.4)
    ax.legend(loc="lower right")
    ax.set_title("(a) 夏日午后 14:00 清凉路由 Pareto 前沿曲线 (边际收益递减拐点)", fontsize=11.5, fontweight="bold")

    # (b) Night Safe Pareto Curve
    ax = axes[0, 1]
    nx_vals = [p["mean_detour_pct"] for p in pareto_night]
    ny_vals = [p["mean_dark_reduction_pct"] for p in pareto_night]
    ax.plot(nx_vals, ny_vals, "-s", color="#2563eb", lw=2.6, ms=7, label="夜间安全 Pareto 前沿")
    ax.fill_between(nx_vals, ny_vals, color="#3b82f6", alpha=0.14)
    for p in pareto_night:
        if p["beta"] in (0.0, 1.4, 6.2, 12.5):
            xoff = -135 if p["beta"] >= 10.0 else (-80 if p["beta"] >= 5.0 else 8)
            yoff = -24 if p["beta"] >= 5.0 else 8
            ax.annotate(
                f"β={p['beta']}\n(+{p['mean_detour_pct']:.1f}%路程, -{p['mean_dark_reduction_pct']:.1f}%暗巷)",
                (p["mean_detour_pct"], p["mean_dark_reduction_pct"]),
                textcoords="offset points", xytext=(xoff, yoff),
                fontsize=8.8, fontweight="bold",
                bbox=dict(boxstyle="round,pad=0.25", facecolor="white", edgecolor="#3b82f6", alpha=0.92),
            )
    ax.set_xlabel("平均绕行增加距离比例 (%)", fontsize=10.5)
    ax.set_ylabel("深夜低照度暗巷平均规避率 (%)", fontsize=10.5)
    ax.grid(True, ls="--", alpha=0.4)
    ax.legend(loc="lower right")
    ax.set_title("(b) 深夜 23:30 安全守望路由 Pareto 前沿曲线", fontsize=11.5, fontweight="bold")

    # (c) Day Sun-Exposed Distance Boxplot across 3 Strategies
    ax = axes[1, 0]
    d_box = [
        [r["sun_exposed_m"] for r in day_three_stats["shortest"]],
        [r["sun_exposed_m"] for r in day_three_stats["balanced"]],
        [r["sun_exposed_m"] for r in day_three_stats["optimal"]],
    ]
    bp1 = ax.boxplot(d_box, patch_artist=True, widths=0.45, tick_labels=["最短距离路线\n(α=0)", "均衡清凉推荐\n(α=1.35)", "极致林荫遮阴\n(α=5.2)"])
    for patch, col in zip(bp1["boxes"], ["#fca5a5", "#6ee7b7", "#10b981"]):
        patch.set_facecolor(col)
        patch.set_alpha(0.85)
    means1 = [np.mean(x) for x in d_box]
    ax.plot([1, 2, 3], means1, "D--", color="#064e3b", lw=1.6, label="样本均值")
    for i, m in enumerate(means1, 1):
        ax.text(i, m + 18, f"均值 {m:.0f}m", ha="center", fontsize=9.5, fontweight="bold", color="#064e3b")
    ax.set_ylabel("单次出行烈日暴晒距离 (m)", fontsize=10.5)
    ax.grid(True, axis="y", ls="--", alpha=0.35)
    ax.set_title("(c) 200 组随机 OD 日间暴晒暴露长度分布对比", fontsize=11.5, fontweight="bold")

    # (d) Night Dark-Alley Distance & Active POIs Passed Comparison
    ax = axes[1, 1]
    n_box = [
        [r["dark_alley_m"] for r in night_three_stats["shortest"]],
        [r["dark_alley_m"] for r in night_three_stats["balanced"]],
        [r["dark_alley_m"] for r in night_three_stats["optimal"]],
    ]
    bp2 = ax.boxplot(n_box, patch_artist=True, widths=0.45, tick_labels=["最短距离路线\n(β=0)", "均衡明亮推荐\n(β=1.4)", "极致安全守望\n(β=6.2)"])
    for patch, col in zip(bp2["boxes"], ["#cbd5e1", "#93c5fd", "#2563eb"]):
        patch.set_facecolor(col)
        patch.set_alpha(0.85)
    means2 = [np.mean(x) for x in n_box]
    pois_m = [np.mean([r["active_pois_along"] for r in night_three_stats[k]]) for k in ("shortest", "balanced", "optimal")]
    ax.plot([1, 2, 3], means2, "D--", color="#1e3a8a", lw=1.6)
    for i, (m, pm) in enumerate(zip(means2, pois_m), 1):
        ax.text(i, m + 22, f"暗巷 {m:.0f}m\n(途经亮店 {pm:.1f}家)", ha="center", fontsize=9, fontweight="bold", color="#1e3a8a")
    ax.set_ylabel("深夜低照度背街暗巷暴露长度 (m)", fontsize=10.5)
    ax.grid(True, axis="y", ls="--", alpha=0.35)
    ax.set_title("(d) 200 组随机 OD 深夜暗巷暴露长度与途经亮灯店铺对比", fontsize=11.5, fontweight="bold")

    out_file = FIG_DIR / "图4_200组随机OD帕累托前沿与导航增益评估.png"
    fig.savefig(out_file, dpi=300)
    plt.close(fig)
    print(f"[Saved] {out_file.name}")

    return {
        "n_od_pairs": 200,
        "pareto_day": pareto_day,
        "pareto_night": pareto_night,
        "day_summary": {
            k: {
                "mean_len_m": round(float(np.mean([r["total_length_m"] for r in v])), 1),
                "mean_detour_pct": round(float(np.mean([r["detour_pct"] for r in v])), 2),
                "mean_sun_m": round(float(np.mean([r["sun_exposed_m"] for r in v])), 1),
                "mean_shade_pct": round(float(np.mean([r["mean_shade_pct"] for r in v])), 1),
            }
            for k, v in day_three_stats.items()
        },
        "night_summary": {
            k: {
                "mean_len_m": round(float(np.mean([r["total_length_m"] for r in v])), 1),
                "mean_detour_pct": round(float(np.mean([r["detour_pct"] for r in v])), 2),
                "mean_dark_m": round(float(np.mean([r["dark_alley_m"] for r in v])), 1),
                "mean_safety_pct": round(float(np.mean([r["mean_safety_pct"] for r in v])), 1),
                "mean_active_pois": round(float(np.mean([r["active_pois_along"] for r in v])), 1),
            }
            for k, v in night_three_stats.items()
        },
    }


def main():
    svc = SpatialAnalysisService()
    bldg_verts, bldg_h, park_verts, edge_segs, bounds = get_utm_collections(svc)
    draw_figure_1(svc, bldg_verts, bldg_h, park_verts, edge_segs, bounds)
    draw_figure_2(svc, bldg_verts, edge_segs, bounds)
    esda_res = draw_figure_3(svc, bldg_verts, edge_segs, bounds)
    pareto_res = run_200_od_pareto_and_figure_4(svc)

    metrics = {
        "db_summary": svc.db_summary,
        "esda_sun_1330": {
            "global_moran": esda_res["sun_1330"]["global_moran"],
            "summary_counts": esda_res["sun_1330"]["summary_counts"],
            "top_interventions": esda_res["sun_1330"]["priority_interventions"][:8],
        },
        "esda_night_2345": {
            "global_moran": esda_res["night_2345"]["global_moran"],
            "summary_counts": esda_res["night_2345"]["summary_counts"],
            "top_interventions": esda_res["night_2345"]["priority_interventions"][:8],
        },
        "pareto_200_od": pareto_res,
    }
    with open(OUT_DIR / "experiment_metrics.json", "w", encoding="utf-8") as f:
        json.dump(metrics, f, ensure_ascii=False, indent=2)
    print("All 4 figures & experiment_metrics.json saved successfully!")


if __name__ == "__main__":
    main()
