# -*- coding: utf-8 -*-
"""
图 2 区域发展绩效指标点阵图（Dot Plot / Bubble Heatmap）
仿照单细胞 Dot Plot 的表达语法（Lázár et al., Nat. Genet. 2025, 57: 2756）：
  行 = 指标标志物（按主题分三组，左侧彩色竖排标签 + 色条）
  列 = 代表省份（按四大区域分组，底部编号 + 分组括线）
  点色 = 该省指标的标准化均值（红高蓝低）
  点大小 = 省内高于全国均值的城市占比
  虚线框 = 共识区块（区域系统性占优 / 结构性错位）
数据：地级市数据.csv，2019–2021 年均值
"""
import numpy as np
import pandas as pd
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.colors import LinearSegmentedColormap, TwoSlopeNorm
from matplotlib.patches import Rectangle

DATA = r"C:\Users\王玉欣\Desktop\空间分析\第十次课\china\地级市数据.csv"
OUT = r"C:\Users\王玉欣\db"

plt.rcParams.update({
    "font.family": "sans-serif",
    "font.sans-serif": ["Microsoft YaHei", "Arial"],
    "font.size": 7,
    "axes.unicode_minus": False,
    "figure.facecolor": "white",
    "savefig.facecolor": "white",
})

CMAP = LinearSegmentedColormap.from_list(
    "ref_dot", ["#2E6DA4", "#4C86B4", "#9BC0DC", "#E7F0F6", "#FFFFFF",
                "#FBEFEA", "#E97A5D", "#C8321F", "#7E1B16"])
VMIN, VMAX = -1.25, 1.25

REGION_ORDER = ["东部", "中部", "西部", "东北"]
REGION = {
    "东部": ["江苏", "广东", "浙江", "山东", "福建"],
    "中部": ["河南", "安徽", "湖北", "湖南", "江西"],
    "西部": ["四川", "广西", "陕西", "甘肃", "云南"],
    "东北": ["辽宁", "黑龙江", "吉林"],
}
REG_COLOR = {"东部": "#B03A5B", "中部": "#1B7C8C", "西部": "#2E6DA4", "东北": "#7A5195"}

ROWS = [
    ("人均 GDP",   "pgdp",  True,  0),
    ("经济密度",   "dens",  True,  0),
    ("金融发展",   "fin",   True,  0),
    ("基础设施",   "infra", False, 0),
    ("城镇化率",   "urban", False, 1),
    ("产业高级化", "stru",  False, 1),
    ("人力资本",   "hc",    False, 1),
    ("专利授权",   "pat",   True,  2),
    ("市场化水平", "mkt",   False, 2),
    ("对外开放",   "open",  True,  2),
]
GROUPS = [(0, "产出与效率", "#B03A2E"), (1, "结构与人力", "#1B7C8C"), (2, "创新与开放", "#2E6DA4")]


def load():
    d = pd.read_csv(DATA)
    d["省份简称"] = (d["省份"].str.replace("省", "", regex=False)
                     .str.replace("市", "", regex=False)
                     .str.replace("壮族自治区", "", regex=False)
                     .str.replace("回族自治区", "", regex=False)
                     .str.replace("维吾尔自治区", "", regex=False)
                     .str.replace("自治区", "", regex=False))
    d = d[d["year"] >= 2019]
    d["pgdp"] = np.exp(d["经济发展水平"])
    d["dens"] = d["城市经济密度"]
    d["fin"] = d["金融发展程度"]
    d["infra"] = d["基础设施"]
    d["urban"] = d["城镇化水平"] * 100
    d["stru"] = d["产业结构高级化"]
    d["hc"] = d["人力资本水平"]
    d["pat"] = d["专利授权数_件_全市年鉴公布"]
    d["mkt"] = d["市场化水平"]
    d["open"] = d["对外开放水平"]
    return d.groupby(["city", "省份简称"])[[r[1] for r in ROWS]].mean().reset_index()


def size_of(pct):
    return 12 + 1.78 * pct          # 0 → 12, 100 → 190 pt²


def main():
    city = load()
    prov = [p for r in REGION_ORDER for p in REGION[r]]
    city = city[city["省份简称"].isin(prov)].copy()

    z = pd.DataFrame(index=city.index)
    pos = pd.DataFrame(index=city.index)
    for name, key, logit, grp in ROWS:
        v = np.log(city[key].clip(lower=1e-4)) if logit else city[key]
        z[key] = (v - v.mean()) / v.std()
        pos[key] = (z[key] > 0).astype(float)
    z["省份简称"] = city["省份简称"]
    pos["省份简称"] = city["省份简称"]
    P_z = z.groupby("省份简称").mean()
    P_p = pos.groupby("省份简称").mean() * 100

    order, xs, cols, bounds = [], [], [], []
    x = 0.0
    for reg in REGION_ORDER:
        ps = P_z.loc[REGION[reg]].sort_values("pgdp", ascending=False).index.tolist()
        i0 = len(xs)
        for p in ps:
            xs.append(x); cols.append((p, reg)); x += 1.0
        bounds.append((reg, i0, len(xs) - 1))
        x += 0.9
    xs = np.array(xs)
    nr = len(ROWS)
    xlast = xs[-1]

    fig = plt.figure(figsize=(8.0, 6.2))
    ax = fig.add_axes([0.015, 0.04, 0.795, 0.90])
    ax.set_xlim(-3.75, xlast + 0.55)
    ax.set_ylim(nr + 2.75, -0.55)        # y 反向：第 0 行在上
    ax.axis("off")

    # ---------- 点阵 ----------
    for i, (name, key, logit, grp) in enumerate(ROWS):
        ax.scatter(xs, np.full(len(xs), i), s=size_of(P_p[key].loc[[c[0] for c in cols]].values),
                   c=P_z[key].loc[[c[0] for c in cols]].values, cmap=CMAP,
                   norm=TwoSlopeNorm(vmin=VMIN, vcenter=0, vmax=VMAX),
                   edgecolors="#FFFFFF", linewidths=0.4, zorder=3)

    # ---------- 行标签 ----------
    for i, (name, key, logit, grp) in enumerate(ROWS):
        ax.text(-1.05, i, name, ha="right", va="center", fontsize=7.0, color="#1A1A1A")

    # ---------- 左侧行分组标签 ----------
    for g, lab, col in GROUPS:
        rr = [i for i, r in enumerate(ROWS) if r[3] == g]
        y0, y1 = min(rr), max(rr)
        ax.plot([-3.00, -3.00], [y0 - 0.42, y1 + 0.42], color=col, lw=2.6,
                clip_on=False, solid_capstyle="butt")
        ax.text(-3.36, (y0 + y1) / 2, lab, rotation=90, ha="center", va="center",
                fontsize=7.6, color=col, fontweight="bold")

    # ---------- 列名 / 编号 / 分组括线 ----------
    for j, (p, reg) in enumerate(cols):
        ax.text(xs[j], nr + 0.42, p, rotation=90, ha="center", va="top",
                fontsize=7.0, color="#1A1A1A")
    for reg, j0, j1 in bounds:
        for j in range(j0, j1 + 1):
            ax.text(xs[j], nr + 1.56, str(j - j0 + 1), ha="center", va="center",
                    fontsize=6.2, color="#333333")

    for reg, j0, j1 in bounds:
        yb = nr + 1.86
        ax.plot([xs[j0] - 0.40, xs[j0] - 0.40, xs[j1] + 0.40, xs[j1] + 0.40],
                [yb + 0.18, yb, yb, yb + 0.18], color="#4D4D4D", lw=0.9, clip_on=False)
        ax.text((xs[j0] + xs[j1]) / 2, yb + 0.34, reg, ha="center", va="top",
                fontsize=8.0, color=REG_COLOR[reg], fontweight="bold")

    # ---------- 虚线共识框 ----------
    def box(r0, r1, j0, j1, color):
        ax.add_patch(Rectangle((xs[j0] - 0.46, r0 - 0.46),
                               xs[j1] - xs[j0] + 0.92, r1 - r0 + 0.92,
                               fill=False, ec=color, lw=1.1, ls=(0, (3.5, 2.2)), zorder=5))

    box(0, 3, bounds[0][1], bounds[0][2], "#333333")      # 东部 × 产出与效率
    box(4, 6, bounds[3][1], bounds[3][2], "#333333")      # 东北 × 结构与人力
    box(7, 9, bounds[2][1], bounds[2][2], "#333333")      # 西部 × 创新与开放

    # ---------- 图例 ----------
    cax = fig.add_axes([0.862, 0.585, 0.020, 0.255])
    grad = np.linspace(VMIN, VMAX, 256).reshape(-1, 1)   # 由下至上：低→高，红在上
    cax.imshow(grad, cmap=CMAP, aspect="auto", extent=[0, 1, VMIN, VMAX], origin="lower")
    cax.set_xticks([])
    cax.set_yticks([-1.0, -0.5, 0, 0.5, 1.0])
    cax.set_yticklabels(["-1.0", "-0.5", "0", "0.5", "1.0"], fontsize=6.2)
    cax.tick_params(length=2, width=0.5, pad=1.5)
    for sp in cax.spines.values():
        sp.set_linewidth(0.5)
    fig.text(0.860, 0.848, "均值 z 分数", fontsize=6.8, ha="left", va="bottom")

    fig.text(0.860, 0.545, "高于全国均值的城市占比", fontsize=6.8, ha="left", va="bottom")
    lax = fig.add_axes([0.858, 0.315, 0.13, 0.225])
    lax.set_xlim(0, 1); lax.set_ylim(0, 1); lax.axis("off")
    for k, val in enumerate([100, 75, 50, 25]):
        yy = 0.90 - k * 0.255
        lax.scatter([0.13], [yy], s=size_of(val) * 0.42, color="#111111",
                    transform=lax.transAxes, clip_on=False)
        lax.text(0.30, yy, f"{val}%", fontsize=6.4, va="center", transform=lax.transAxes)
    lax.scatter([0.13], [0.90 - 4 * 0.255], s=size_of(0) * 0.42, color="#111111",
                transform=lax.transAxes, clip_on=False)
    lax.text(0.30, 0.90 - 4 * 0.255, "0", fontsize=6.4, va="center", transform=lax.transAxes)

    fig.savefig(f"{OUT}\\图2_区域发展绩效点阵图.png", dpi=600)
    fig.savefig(f"{OUT}\\图2_区域发展绩效点阵图.pdf")
    plt.close(fig)
    P_z.round(2).to_csv(f"{OUT}\\_dot_z.csv", encoding="utf-8-sig")
    print("done")


if __name__ == "__main__":
    main()
