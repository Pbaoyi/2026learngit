"""全局配置：路径、空间分辨率、罪名映射、模型超参。"""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA_RAW = ROOT / "data" / "raw"
DATA_PROC = ROOT / "data" / "processed"
OUT_FIG = ROOT / "outputs" / "figures"
OUT_MAP = ROOT / "outputs" / "maps"
OUT_METRICS = ROOT / "outputs" / "metrics"

for _p in (DATA_RAW, DATA_PROC, OUT_FIG, OUT_MAP, OUT_METRICS):
    _p.mkdir(parents=True, exist_ok=True)

# ---------------------------------------------------------------- 空间
# Chicago 局部平面投影原点（等距圆柱近似，市区范围内误差 < 0.1%）
LAT0 = 41.8781
LON0 = -87.6298

H3_RES = 8  # 平均面积 ~0.737 km²，边长 ~531 m —— 巡逻责任区量级
H3_RES_COARSE = 7  # 平均面积 ~5.16 km² —— 分区/大屏总览

# 研究区裁剪框（略大于行政边界，后续可用 city boundary 精确裁剪）
BBOX = {"lat_min": 41.64, "lat_max": 42.03, "lon_min": -87.95, "lon_max": -87.52}

# ---------------------------------------------------------------- 罪名
VIOLENT = {
    "HOMICIDE",
    "CRIMINAL SEXUAL ASSAULT",
    "ROBBERY",
    "ASSAULT",
    "BATTERY",
    "KIDNAPPING",
    "HUMAN TRAFFICKING",
    "SEX OFFENSE",
    "STALKING",
    "INTIMIDATION",
    "OFFENSE INVOLVING CHILDREN",
}

PROPERTY = {
    "BURGLARY",
    "THEFT",
    "MOTOR VEHICLE THEFT",
    "ARSON",
    "CRIMINAL DAMAGE",
    "CRIMINAL TRESPASS",
    "DECEPTIVE PRACTICE",
}

# 街头/秩序类：巡逻与场所管控最直接相关
STREET = {
    "NARCOTICS",
    "WEAPONS VIOLATION",
    "PROSTITUTION",
    "LIQUOR LAW VIOLATION",
    "GAMBLING",
    "PUBLIC PEACE VIOLATION",
    "INTERFERENCE WITH PUBLIC OFFICER",
}

# 建模目标剔除项：诈骗类几乎不含地理信息，混入会稀释热点的空间信号
TARGET_EXCLUDE = {"DECEPTIVE PRACTICE"}

CATEGORY_OF = (
    {t: "VIOLENT" for t in VIOLENT}
    | {t: "PROPERTY" for t in PROPERTY}
    | {t: "STREET" for t in STREET}
)

CATEGORY_LABEL_CN = {
    "VIOLENT": "暴力犯罪",
    "PROPERTY": "财产犯罪",
    "STREET": "街头与秩序类",
    "OTHER": "其他",
}

# ---------------------------------------------------------------- 时间
# 芝加哥本地时间；数据无时区标记，按本地墙钟处理
TZ = "America/Chicago"

# ---------------------------------------------------------------- 模型
# 报案录入延迟（reporting lag）：最近 2 周的案件仍在回填，直接进测试集会系统性偏低。
# 训练与评估只用"已沉淀"的周；预测下一周时也用最后一个沉淀周作为最新观测。
REPORT_LAG_WEEKS = 2

TRAIN_END_OFFSET_WEEKS = 8  # 最后 8 周做时间外推测试集
LGB_PARAMS = dict(
    objective="poisson",
    metric="poisson",
    learning_rate=0.05,
    num_leaves=31,
    min_data_in_leaf=40,
    feature_fraction=0.85,
    bagging_fraction=0.85,
    bagging_freq=1,
    lambda_l2=1.0,
    verbose=-1,
    seed=42,
)
N_ROUNDS = 600
EARLY_STOP = 60

# 评估用的巡区覆盖率
TOP_K_PCTS = (0.01, 0.05, 0.10, 0.20)
