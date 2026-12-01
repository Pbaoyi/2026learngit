# -*- coding: utf-8 -*-
"""
图1 南京 vs 苏州 城市发展雷达图
样式参照 plottie.art/plots/8157（Nature 光电纤维性能评估图）：
八轴雷达 + 双层虚线八边形 + 逐轴刻度 + 半透明填充 + 径向误差棒 + 色块图例
数据：地级市数据.csv，2019-2021 均值，误差棒为 ±1 s.d.（n = 3）
"""
import numpy as np
import pandas as pd
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import matplotlib.patheffects as pe
from matplotlib.patches import Patch, Polygon

plt.rcParams.update({
    "font.family": "sans-serif",
    "font.sans-serif": ["Microsoft YaHei", "Noto Sans SC", "SimHei"],
    "font.size": 12,
    "text.color": "#000000",
    "axes.unicode_minus": False,
    "figure.facecolor": "white",
    "savefig.facecolor": "white",
})

DATA = r"C:\Users\王玉欣\Desktop\空间分析\第十次课\china\地级市数据.csv"
OUT = r"C:\Users\王玉欣\db"

NAVY, CRIM = "#151A5F", "#B21648"     # 参考图颜色
FS_LABEL, FS_TICK, FS_LEG = 16, 10.5, 13.5
ALPHA = 0.20

AXES = [
    ("人均 GDP\n(万元)",           "人均GDP万",            20.0,  "{:.0f}"),
    ("经济密度\n(亿元/km²)",        "城市经济密度",           3.0,  "{:.1f}"),
    ("城镇化率\n(%)",               "城镇化率",             100.0, "{:.0f}"),
    ("产业结构\n高级化",             "产业结构高级化",         2.0,  "{:.1f}"),
    ("人力资本\n(指数)",             "人力资本水平",           0.15, "{:.3f}"),
    ("金融发展\n(指数)",             "金融发展程度",           6.0,  "{:.1f}"),
    ("基础设施\n(指数)",             "基础设施",             300.0, "{:.0f}"),
    ("专利授权\n(万件)",             "专利授权数",            20.0, "{:.0f}"),
]


def load():
    d = pd.read_csv(DATA)
    d["人均GDP万"] = np.exp(d["经济发展水平"]) / 1e4
    d["城镇化率"] = d["城镇化水平"] * 100
    d["专利授权数"] = d["专利授权数_件_全市年鉴公布"] / 1e4
    return d[d["year"] >= 2019]


def build_grid(ax):
    ang = np.deg2rad(90 - 45 * np.arange(8))
    cx, cy = np.cos(ang), np.sin(ang)
    for k in range(8):                       # 辐条
        ax.plot([0, cx[k]], [0, cy[k]], color="#4A4A4A", lw=0.8,
                ls=(0, (3.5, 3)), zorder=1)
    for R, lw, dash in [(0.5, 1.2, (5, 3)), (1.0, 1.5, (7, 3.5))]:
        xs, ys = np.r_[cx, cx[0]] * R, np.r_[cy, cy[0]] * R
        ax.plot(xs, ys, color="#000000", lw=lw, ls=(0, dash), zorder=2)
    ax.add_patch(plt.Circle((0, 0), 0.05, facecolor="white", edgecolor="none", zorder=5))
    ax.text(0, 0, "0", ha="center", va="center", fontsize=FS_LABEL - 1.5,
            fontweight="bold", color="#000000", zorder=6)


def draw_series(ax, radii, err, color, z):
    ang = np.deg2rad(90 - 45 * np.arange(8))
    cx, cy = np.cos(ang), np.sin(ang)
    ax.add_patch(Polygon(np.c_[cx * radii, cy * radii], closed=True,
                         facecolor=color, alpha=ALPHA, edgecolor="none", zorder=z))
    ax.plot(np.r_[cx * radii, cx[0] * radii[0]], np.r_[cy * radii, cy[0] * radii[0]],
            color=color, lw=2.1, zorder=z + 1, solid_joinstyle="round")
    for k in range(8):                       # 径向误差棒 + 端帽
        r0, r1 = max(radii[k] - err[k], 0), min(radii[k] + err[k], 1.02)
        ax.plot([cx[k] * r0, cx[k] * r1], [cy[k] * r0, cy[k] * r1],
                color=color, lw=1.0, zorder=z + 2)
        dx, dy = -cy[k] * 0.016, cx[k] * 0.016
        for r in (r0, r1):
            ax.plot([cx[k] * r - dx, cx[k] * r + dx], [cy[k] * r - dy, cy[k] * r + dy],
                    color=color, lw=1.0, zorder=z + 2)


def draw_labels(ax, specs):
    """轴名（粗体、大号，置于雷达外）与轴上限刻度（粗体、小号，外环外侧）"""
    for k, (name, _, vmax, fmt) in enumerate(specs):
        a = np.deg2rad(90 - 45 * k)
        cx, cy = np.cos(a), np.sin(a)
        x, y = cx * 1.20, cy * 1.20
        ha = "center" if abs(cx) < 0.2 else ("left" if cx > 0 else "right")
        va = "center" if abs(cy) < 0.2 else ("bottom" if cy > 0 else "top")
        ax.text(x, y, name, ha=ha, va=va, fontsize=FS_LABEL, fontweight="bold",
                linespacing=1.22, color="#000000")
        # 内环刻度：文字加白色描边
        ax.text(cx * 0.5 - cy * 0.038, cy * 0.5 + cx * 0.038, fmt.format(vmax / 2),
                fontsize=7.6, fontweight="bold", color="#000000", ha="center", va="center",
                zorder=7, path_effects=[pe.withStroke(linewidth=1.5, foreground="white")])
        # 外环（轴上限）刻度：置于八边形之外并切向错开
        R, off = 1.075, 0.09
        tx, ty = cx * R - cy * off, cy * R + cx * off
        ax.text(tx, ty, fmt.format(vmax), fontsize=FS_TICK, fontweight="bold",
                color="#000000", ha="center", va="center", zorder=6)


def main():
    d = load()
    stats = {}
    for cname, full in {"南京": "南京市", "苏州": "苏州市"}.items():
        s = d[d["city"] == full]
        stats[cname] = {key: (s[key].mean(), s[key].std(ddof=1))
                        for _, key, _, _ in AXES}

    fig = plt.figure(figsize=(7.4, 6.0))
    ax = fig.add_axes([0.01, 0.02, 0.98, 0.96])
    ax.set_xlim(-1.76, 1.76)
    ax.set_ylim(-1.50, 1.50)
    ax.set_aspect("equal")
    ax.axis("off")

    build_grid(ax)

    for cname, color, z in [("苏州", CRIM, 3), ("南京", NAVY, 6)]:
        r = np.array([stats[cname][k][0] / vmax for _, k, vmax, _ in AXES])
        e = np.array([stats[cname][k][1] / vmax for _, k, vmax, _ in AXES])
        draw_series(ax, r, e, color, z)

    draw_labels(ax, AXES)

    handles = [Patch(facecolor=NAVY, edgecolor=NAVY, label="南京"),
               Patch(facecolor=CRIM, edgecolor=CRIM, label="苏州")]
    ax.legend(handles=handles, loc="upper right", bbox_to_anchor=(0.985, 1.0),
              frameon=False, prop={"size": FS_LEG, "weight": "bold"},
              handlelength=1.6, handleheight=1.25,
              handletextpad=0.6, labelspacing=0.55, borderaxespad=0.0)

    fig.savefig(f"{OUT}\\图1_南京苏州城市发展雷达图.png", dpi=600)
    fig.savefig(f"{OUT}\\图1_南京苏州城市发展雷达图.pdf")
    plt.close(fig)
    print("done")


if __name__ == "__main__":
    main()
