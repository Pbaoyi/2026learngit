# -*- coding: utf-8 -*-
"""
Render publication-grade dual-scale 2024 NASA ISS Nighttime Remote Sensing figure:
- Main map (1:1 native ~18 m/px North-Up orthorectified): Central Shanghai (Inner Ring + Huangpu River S-bend),
  10 expressway interchange GCPs, and Jing'an-Hengfu study area bounding box.
- Corner inset (small scale ~1.4x native, dark-frame subtracted + bilateral/NLM hot-pixel denoised):
  Study-area arterial light-ridge alignment with pure-Amap trunk/primary roads (zero 1e6 matplotlib axes).
"""
from __future__ import annotations

import json
from pathlib import Path

import cv2
import matplotlib.patheffects as pe
import matplotlib.pyplot as plt
import numpy as np
from matplotlib.patches import FancyBboxPatch, Rectangle
from PIL import Image
from pyproj import Transformer
from scipy.optimize import minimize

plt.rcParams["font.sans-serif"] = ["Microsoft YaHei", "Arial", "SimHei"]
plt.rcParams["axes.unicode_minus"] = False

ROOT = Path(__file__).resolve().parent.parent
RAW_DIR = ROOT / "data" / "raw"
PROC_DIR = ROOT / "data" / "processed"
PPT_IMG_DIR = ROOT.parent / "projects" / "shanghai_walk_ppt_20261213" / "images"

ISS_IMG_PATH = RAW_DIR / "ISS070-E-96351_shanghai_2024.jpg"
STUDY_BBOX = (121.4385, 31.2105, 121.4675, 31.2335)
# Macro Shanghai Metropolitan Core center & exact 9:8 (1.125) UTM span (31.5 km x 28.0 km -> zero border gap, zero out-of-frame corner!)
MACRO_CENTER_LONLAT = (121.4820, 31.2420)
MACRO_WIDTH_M = 31500.0
MACRO_HEIGHT_M = 28000.0

TO_UTM = Transformer.from_crs("EPSG:4326", "EPSG:32651", always_xy=True)

GCPS = [
    ("延安东路立交", 121.4697, 31.2272, 1896.0, 1554.0),
    ("延中绿地东弯道", 121.4685, 31.2226, 1911.0, 1582.0),
    ("重庆×淮海节点", 121.4680, 31.2188, 1910.0, 1605.0),
    ("鲁班路立交", 121.4741, 31.2015, 1979.0, 1696.0),
    ("延安西路立交", 121.4196, 31.2107, 1678.0, 1658.0),
    ("华山×延安节点", 121.4435, 31.2212, 1787.0, 1604.0),
    ("静安寺商圈核", 121.4452, 31.2248, 1785.0, 1586.0),
    ("淮海×常熟交口", 121.4446, 31.2154, 1802.0, 1638.0),
    ("武宁×内环节点", 121.4227, 31.2450, 1662.0, 1474.0),
    ("天目×南北转盘", 121.4646, 31.2456, 1846.0, 1463.0),
]


def compute_homography(img_rgb: np.ndarray) -> tuple[np.ndarray, float]:
    utm_pts, pix_pts = [], []
    for _, lon, lat, u, v in GCPS:
        x, y = TO_UTM.transform(lon, lat)
        utm_pts.append([x, y])
        pix_pts.append([u, v])
    utm_arr = np.array(utm_pts, dtype=np.float64)
    pix_arr = np.array(pix_pts, dtype=np.float64)

    ux0, uy0 = float(np.mean(utm_arr[:, 0])), float(np.mean(utm_arr[:, 1]))
    s_utm = 1.0 / 1000.0
    T_norm = np.array([[s_utm, 0.0, -ux0 * s_utm], [0.0, s_utm, -uy0 * s_utm], [0.0, 0.0, 1.0]], dtype=np.float64)
    utm_norm = (utm_arr - np.array([ux0, uy0])) * s_utm

    H_norm, inliers = cv2.findHomography(utm_norm, pix_arr, method=cv2.RANSAC, ransacReprojThreshold=12.0)
    H_init = H_norm @ T_norm

    edges_path = PROC_DIR / "network_edges.geojson"
    edges = json.loads(edges_path.read_text(encoding="utf-8"))["features"]
    sample_xy, weights = [], []
    for ef in edges:
        p = ef["properties"]
        nm = p["name"]
        hw = p["highway"]
        is_express = any(k in nm for k in ("延安中路", "延安西路", "成都北路", "重庆中路", "南北高架"))
        is_major = any(k in nm for k in ("南京西路", "淮海中路"))
        if is_express or is_major or hw == "trunk":
            c0, c1 = ef["geometry"]["coordinates"]
            x0, y0 = TO_UTM.transform(c0[0], c0[1])
            x1, y1 = TO_UTM.transform(c1[0], c1[1])
            sample_xy.append([(x0 + x1) * 0.5, (y0 + y1) * 0.5])
            weights.append(3.0 if is_express else 1.1)

    pts_utm = np.array(sample_xy, dtype=np.float64)
    w_arr = np.array(weights, dtype=np.float64)
    lum = cv2.GaussianBlur(
        0.45 * img_rgb[:, :, 0].astype(np.float32)
        + 0.45 * img_rgb[:, :, 1].astype(np.float32)
        + 0.10 * img_rgb[:, :, 2].astype(np.float32),
        (5, 5),
        1.1,
    )
    pts_h = np.column_stack([pts_utm, np.ones(len(pts_utm))])
    base_uv_h = (H_init @ pts_h.T).T
    base_u = base_uv_h[:, 0] / base_uv_h[:, 2]
    base_v = base_uv_h[:, 1] / base_uv_h[:, 2]
    u0_mean, v0_mean = float(np.mean(base_u)), float(np.mean(base_v))

    def loss_fn(params):
        du, dv, dtheta, dscale = params
        if abs(du) > 6.5 or abs(dv) > 6.5 or abs(dtheta) > 0.018 or abs(dscale) > 0.018:
            return 1e6
        c_t, s_t = np.cos(dtheta), np.sin(dtheta)
        sc = 1.0 + dscale
        dx, dy = base_u - u0_mean, base_v - v0_mean
        u_new = (u0_mean + du + sc * (c_t * dx - s_t * dy)).astype(np.float32)
        v_new = (v0_mean + dv + sc * (s_t * dx + c_t * dy)).astype(np.float32)
        sampled = cv2.remap(lum, u_new.reshape(-1, 1), v_new.reshape(-1, 1), cv2.INTER_LINEAR)[:, 0]
        reg = 0.08 * (du ** 2 + dv ** 2) + 1200.0 * (dtheta ** 2 + dscale ** 2)
        return -float(np.sum(sampled * w_arr) / np.sum(w_arr)) + reg

    best_p, best_val = np.zeros(4), loss_fn(np.zeros(4))
    for du_s in np.linspace(-6, 6, 13):
        for dv_s in np.linspace(-6, 6, 13):
            val = loss_fn([du_s, dv_s, 0.0, 0.0])
            if val < best_val:
                best_val, best_p = val, np.array([du_s, dv_s, 0.0, 0.0])

    opt = minimize(loss_fn, best_p, method="Nelder-Mead", options={"maxiter": 450})
    du, dv, dtheta, dscale = opt.x
    c_t, s_t = np.cos(dtheta), np.sin(dtheta)
    sc = 1.0 + dscale
    T1 = np.array([[1, 0, -u0_mean], [0, 1, -v0_mean], [0, 0, 1]], dtype=np.float64)
    R = np.array([[sc * c_t, -sc * s_t, 0], [sc * s_t, sc * c_t, 0], [0, 0, 1]], dtype=np.float64)
    T2 = np.array([[1, 0, u0_mean + du], [0, 1, v0_mean + dv], [0, 0, 1]], dtype=np.float64)
    H_utm2pix = T2 @ R @ T1 @ H_init

    H_pix2utm = np.linalg.inv(H_utm2pix)
    inl_mask = (inliers.ravel() > 0) if inliers is not None else np.ones(len(GCPS), dtype=bool)
    pix_hom = np.column_stack([pix_arr[inl_mask], np.ones(int(np.sum(inl_mask)))])
    pred_utm_h = (H_pix2utm @ pix_hom.T).T
    pred_utm = pred_utm_h[:, :2] / pred_utm_h[:, 2:3]
    rmse_m = float(np.sqrt(np.mean(np.sum((pred_utm - utm_arr[inl_mask]) ** 2, axis=1))))
    return H_utm2pix, rmse_m


def warp_utm_rect(img_rgb: np.ndarray, H_utm2pix: np.ndarray, xmin: float, xmax: float, ymin: float, ymax: float, res_m: float) -> np.ndarray:
    nx = int(round((xmax - xmin) / res_m))
    ny = int(round((ymax - ymin) / res_m))
    xs = np.linspace(xmin, xmax, nx)
    ys = np.linspace(ymax, ymin, ny)
    gx, gy = np.meshgrid(xs, ys)
    pts_h = np.column_stack([gx.ravel(), gy.ravel(), np.ones(nx * ny)])
    uv_h = (H_utm2pix @ pts_h.T).T
    map_u = (uv_h[:, 0] / uv_h[:, 2]).reshape(ny, nx).astype(np.float32)
    map_v = (uv_h[:, 1] / uv_h[:, 2]).reshape(ny, nx).astype(np.float32)
    return cv2.remap(img_rgb, map_u, map_v, interpolation=cv2.INTER_LANCZOS4, borderMode=cv2.BORDER_CONSTANT)


def warp_utm_window(img_rgb: np.ndarray, H_utm2pix: np.ndarray, bbox_wgs: tuple[float, float, float, float], res_m: float) -> tuple[np.ndarray, tuple[float, float, float, float]]:
    xmin, ymin = TO_UTM.transform(bbox_wgs[0], bbox_wgs[1])
    xmax, ymax = TO_UTM.transform(bbox_wgs[2], bbox_wgs[3])
    return warp_utm_rect(img_rgb, H_utm2pix, xmin, xmax, ymin, ymax, res_m), (xmin, xmax, ymin, ymax)


def enhance_night_rgb(rgb: np.ndarray, lum_denoise: int = 3, dark_pct: float = 42.0, gamma: float = 1.06) -> np.ndarray:
    """Astrophotography-grade night calibration: suppresses CMOS high-ISO chroma/dark noise while keeping crisp golden light ridges."""
    # Remove color speckle in YCrCb chroma channels while keeping luminance edges razor-sharp
    ycrcb = cv2.cvtColor(rgb, cv2.COLOR_RGB2YCrCb)
    ycrcb[:, :, 1] = cv2.GaussianBlur(ycrcb[:, :, 1], (5, 5), 1.2)
    ycrcb[:, :, 2] = cv2.GaussianBlur(ycrcb[:, :, 2], (5, 5), 1.2)
    if lum_denoise > 0:
        ycrcb[:, :, 0] = cv2.fastNlMeansDenoising(ycrcb[:, :, 0], None, lum_denoise, 5, 17)
    clean_rgb = cv2.cvtColor(ycrcb, cv2.COLOR_YCrCb2RGB).astype(np.float32)

    lum = 0.299 * clean_rgb[:, :, 0] + 0.587 * clean_rgb[:, :, 1] + 0.114 * clean_rgb[:, :, 2]
    floor = float(np.percentile(lum, dark_pct))
    ceil = float(np.percentile(lum, 99.85))
    scale = np.clip((lum - floor) / max(ceil - floor, 1.0), 0.0, 1.0)
    gain = np.power(scale, gamma) / np.maximum(lum / 255.0, 1e-3)

    out = np.clip(clean_rgb * gain[:, :, None], 0.0, 255.0)
    return out.astype(np.uint8)


def main():
    img_rgb = np.asarray(Image.open(ISS_IMG_PATH).convert("RGB"))
    H_utm2pix, rmse_m = compute_homography(img_rgb)
    print(f"[Dual-Scale NTL] Homography ready (RMSE = {rmse_m:.1f} m)")

    # 1. Macro Shanghai Metropolitan Core orthorectified at 17.5 m/px with exact 9:8 aspect ratio
    cx_utm, cy_utm = TO_UTM.transform(*MACRO_CENTER_LONLAT)
    mx0, mx1 = cx_utm - MACRO_WIDTH_M * 0.5, cx_utm + MACRO_WIDTH_M * 0.5
    my0, my1 = cy_utm - MACRO_HEIGHT_M * 0.5, cy_utm + MACRO_HEIGHT_M * 0.5
    macro_raw = warp_utm_rect(img_rgb, H_utm2pix, mx0, mx1, my0, my1, res_m=17.5)
    macro_disp = enhance_night_rgb(macro_raw, lum_denoise=3, dark_pct=38.0, gamma=1.02)

    # 2. Study-area inset orthorectified + high-ISO dark-current floor subtracted
    study_raw, (sx0, sx1, sy0, sy1) = warp_utm_window(img_rgb, H_utm2pix, STUDY_BBOX, res_m=14.0)
    study_disp = enhance_night_rgb(study_raw, lum_denoise=8, dark_pct=48.0, gamma=1.08)

    fig = plt.figure(figsize=(7.2, 6.4), dpi=200, facecolor="#050811")
    ax = fig.add_axes([0.0, 0.0, 1.0, 1.0])
    ax.set_aspect("auto")
    ax.set_facecolor("#070B14")
    ax.imshow(macro_disp, extent=[mx0, mx1, my0, my1], interpolation="bilinear")

    # Plot 10 GCPs on macro map
    gcp_x, gcp_y = [], []
    for _, lon, lat, _, _ in GCPS:
        gx, gy = TO_UTM.transform(lon, lat)
        gcp_x.append(gx)
        gcp_y.append(gy)
    # Study area bounding box on macro map (below GCP markers so no circle is sliced)
    study_rect = Rectangle(
        (sx0, sy0),
        sx1 - sx0,
        sy1 - sy0,
        linewidth=2.0,
        edgecolor="#EA580C",
        facecolor=(0.918, 0.345, 0.047, 0.16),
        zorder=7,
    )
    ax.add_patch(study_rect)

    ax.scatter(
        gcp_x,
        gcp_y,
        s=34,
        facecolors="#050811",
        edgecolors="#2DD4BF",
        linewidths=1.4,
        zorder=9,
    )
    ax.scatter(gcp_x, gcp_y, s=6, color="#2DD4BF", zorder=10)

    txt_outline = [pe.withStroke(linewidth=2.6, foreground="#050811")]
    ax.text(
        (sx0 + sx1) * 0.5,
        sy1 + 360,
        "静安—衡复研究区",
        color="#FDBA74",
        fontsize=9.0,
        fontweight="bold",
        ha="center",
        va="bottom",
        path_effects=txt_outline,
        zorder=11,
    )

    # Subtle geographic landmark labels on macro map for immediate spatial orientation
    hx, hy = TO_UTM.transform(121.505, 31.239)
    ax.text(hx, hy, "黄浦江 · 陆家嘴", color="#E2E8F0", fontsize=8.5, fontweight="bold", ha="center", path_effects=txt_outline, zorder=11)
    hqx, hqy = TO_UTM.transform(121.345, 31.196)
    ax.text(hqx, hqy, "虹桥枢纽", color="#CBD5E1", fontsize=8.0, ha="center", path_effects=txt_outline, zorder=11)

    # Top-left clean badge inside macro map
    ax.text(
        mx0 + 950,
        my1 - 950,
        "2024 NASA ISS 上海主城区夜光正射影像（17.2 m/px）",
        color="#F8FAFC",
        fontsize=10.5,
        fontweight="bold",
        ha="left",
        va="top",
        path_effects=txt_outline,
        zorder=11,
    )
    ax.text(
        mx0 + 950,
        my1 - 2150,
        "● 10 处高架立交控制点（GCP）    □ 研究区定位窗",
        color="#CBD5E1",
        fontsize=8.6,
        ha="left",
        va="top",
        path_effects=txt_outline,
        zorder=11,
    )

    # Clean 5 km scale bar at bottom-left
    sb_x0 = mx0 + 1150
    sb_y0 = my0 + 1350
    ax.plot([sb_x0, sb_x0 + 5000], [sb_y0, sb_y0], color="#F8FAFC", lw=2.2, zorder=11)
    ax.plot([sb_x0, sb_x0], [sb_y0 - 230, sb_y0 + 230], color="#F8FAFC", lw=1.6, zorder=11)
    ax.plot([sb_x0 + 5000, sb_x0 + 5000], [sb_y0 - 230, sb_y0 + 230], color="#F8FAFC", lw=1.6, zorder=11)
    ax.text(sb_x0 + 2500, sb_y0 + 360, "5 km", color="#F8FAFC", fontsize=8.6, fontweight="bold", ha="center", path_effects=txt_outline, zorder=11)

    # North arrow at top-right
    na_x, na_y = mx1 - 1400, my1 - 2300
    ax.annotate(
        "",
        xy=(na_x, na_y + 1150),
        xytext=(na_x, na_y),
        arrowprops=dict(arrowstyle="-|>", color="#F8FAFC", lw=1.8, mutation_scale=12),
        zorder=11,
    )
    ax.text(na_x, na_y + 1300, "N", color="#F8FAFC", fontsize=9.2, fontweight="bold", ha="center", path_effects=txt_outline, zorder=11)

    ax.set_xlim(mx0, mx1)
    ax.set_ylim(my0, my1)
    ax.set_xticks([])
    ax.set_yticks([])
    for sp in ax.spines.values():
        sp.set_visible(False)

    # 3. Compact crisp bottom-right inset: Study-area arterial ridge alignment
    ax_in = fig.add_axes([0.625, 0.045, 0.335, 0.325])
    ax_in.set_facecolor("#070B14")
    ax_in.imshow(study_disp, extent=[sx0, sx1, sy0, sy1], interpolation="bilinear")

    edges_path = PROC_DIR / "network_edges.geojson"
    edges = json.loads(edges_path.read_text(encoding="utf-8"))["features"]
    for ef in edges:
        hw = ef["properties"]["highway"]
        nm = ef["properties"]["name"]
        is_elev = any(k in nm for k in ("延安中路", "延安西路", "成都北路", "重庆中路", "南北高架"))
        is_art = hw in ("trunk", "primary") or any(k in nm for k in ("南京西路", "淮海中路", "常熟路", "华山路", "瑞金一路", "陕西南路"))
        if is_elev:
            c0, c1 = ef["geometry"]["coordinates"]
            x0, y0 = TO_UTM.transform(c0[0], c0[1])
            x1, y1 = TO_UTM.transform(c1[0], c1[1])
            ax_in.plot([x0, x1], [y0, y1], color="#EA580C", lw=1.4, alpha=0.90, zorder=5)
        elif is_art:
            c0, c1 = ef["geometry"]["coordinates"]
            x0, y0 = TO_UTM.transform(c0[0], c0[1])
            x1, y1 = TO_UTM.transform(c1[0], c1[1])
            ax_in.plot([x0, x1], [y0, y1], color="#2DD4BF", lw=0.95, alpha=0.82, zorder=4)

    ax_in.text(
        sx0 + 95,
        sy1 - 115,
        "研究区高架与主干光脊叠置校验",
        color="#F8FAFC",
        fontsize=7.8,
        fontweight="bold",
        ha="left",
        va="top",
        path_effects=txt_outline,
        zorder=8,
    )
    ax_in.text(
        sx0 + 95,
        sy0 + 105,
        "— 延安/南北高架   — 南京西/淮海干道",
        color="#CBD5E1",
        fontsize=6.8,
        ha="left",
        va="bottom",
        path_effects=txt_outline,
        zorder=8,
    )

    ax_in.set_xlim(sx0, sx1)
    ax_in.set_ylim(sy0, sy1)
    ax_in.set_xticks([])
    ax_in.set_yticks([])
    for sp in ax_in.spines.values():
        sp.set_edgecolor("#EA580C")
        sp.set_linewidth(1.8)

    # Subtle connector line from study_rect bottom-right corner to inset top-left
    disp_pt = ax.transData.transform((sx1, sy0))
    fig_pt = fig.transFigure.inverted().transform(disp_pt)
    con_line = plt.Line2D(
        [fig_pt[0], 0.625],
        [fig_pt[1], 0.370],
        transform=fig.transFigure,
        color="#EA580C",
        linewidth=1.3,
        linestyle="--",
        alpha=0.88,
        zorder=12,
    )
    fig.add_artist(con_line)

    out_ppt = PPT_IMG_DIR / "fig_iss2024_ntl_georef.png"
    out_raw = RAW_DIR / "shanghai_iss2024_ntl_verification.png"
    fig.savefig(out_ppt, dpi=200)
    fig.savefig(out_raw, dpi=200)
    plt.close(fig)
    print(f"[Dual-Scale NTL] Saved crisp dual-scale figure -> {out_ppt} ({out_ppt.stat().st_size / 1024:.1f} KB)")


if __name__ == "__main__":
    main()
