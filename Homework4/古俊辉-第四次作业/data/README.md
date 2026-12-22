# 数据与统计表

[返回首页](../README.md) · [主线来源登记](来源登记.csv) · [指标字典](字段说明/)

[下载空间数据与统计表 ZIP](空间数据与统计表.zip)。将压缩包中的两个文件夹解压至本目录。下文的文件路径均相对于 `data`。分组统计、临水候选表和余杭塘河情景表可直接在线查看。

## 先看课堂版

1. 在 QGIS 打开 `interim/grid_500m/grid_500m.gpkg`，选择 `grid_500m_clipped` 图层。完整方格也在同一个包内。
2. 按 UTF-8 导入 `课堂版/grid.csv` 作为无几何表，以 `grid_id` 关联 3,719 个裁剪网格。投影为 EPSG:32651，平面距离单位为米。
3. 课堂的岸距采用 `near_m`、`nearest`、`band`，包含西湖。原有四河字段 `water_m`、`river`、`distance_band` 用于书面版。151 格没有可用的陆地代表位置。
4. 用 `any_high` 识别高人口或高商业的网格，用 `joint` 查看五种接驳状态。网格未接入和无可靠路径采用待判，已接入且可完成搜索但范围内没有站才计零站。全域 819 格待判，其中 110 格属于高需求样本。

| 入口 | 内容 |
|---|---|
| [分组统计](课堂版/bands.csv) | 筛选 `water=五水最近` 读取课堂四个互斥距离组。各水体单独分组时覆盖范围可以重叠。 |
| [临水双零站网格](课堂版/near_candidates.csv) | 一湖四河口径，23 格。 |
| 双荡弄 `课堂版/双荡弄/` | 直线与网络距离、去重编号和坐标、EPSG:32651 路径及核验 JSON。 |
| [余杭塘河增设通道](课堂版/余杭塘河情景_按汇报摘录.csv) | 据原图及课堂讲解记录摘录两条指定行程。 |
| [汇报第 17 页](../02_成果图/01_课堂主图/10_跨河绕行筛查.webp) | 跨河绕行筛查的汇总图。 |

`bands.csv` 中，`n` 为可分组网格数，`valid`、`missing`、`gap` 分别为高需求组的可判、待判和双零站格数。`density`、`kde`、`light` 记录三项中位数，`kmean` 是商业核密度均值。`ratio` 为人口栅格有效面积覆盖率，`quality_` 开头的列采用裁剪覆盖至少 50%、人口有效覆盖至少 80% 的子样本。

## 书面报告与补充材料

| 目录 | 可核对的内容 |
|---|---|
| 研究区 `interim/boundary_digitization/` · 网格 `interim/grid_500m/` | 规划附图数字化的研究工作边界、边界不确定性和完整/裁剪网格。 |
| 多源指标 `interim/indicators/` · 候选中心 `interim/polycentric/` | 人口、POI、夜光、步行接驳指标和三个候选区。 |
| 第五阶段汇总 `interim/stage5_integrated/` | 全局与局部空间自相关、六方向关联、同格错配及敏感性对照。 |
| 水系与路网 `interim/hydro_pedestrian_network/` | 水系线、水面、桥面、道路过街点、网络比较和拓扑修复记录。 |
| 网络情景 `interim/stage7B_network_scenarios/` | 桥梁核实记录、S1 至 S3、三个原始站对实验。 |
| 四河综合诊断 `interim/stage7C_spatial_inequality/` | 书面报告四河梯度、联合接驳、候选区和中北桥自由选站。综合包内的 `grid_diagnosis` 为四河版。 |
| 中北桥补充复核 `interim/zhongbei_paired_recheck/` | 原 S3 与局部更新版，固定站对、自由选站、南岸同起点对照和 WGS84 路径。 |

## 来源与署名

- 工作边界依据《杭州市国土空间总体规划（2021—2035年）》公开稿附图 10 数字化。图件用于课程研究，正式规划范围以主管部门发布为准。
- [WorldPop 2024 中国约束型人口估计](https://hub.worldpop.org/geodata/summary?id=72926) R2025A v1 Alpha，CC BY 4.0。人口单元为人/像元，按有效覆盖计算密度。
- [VIIRS DNB 年度 V2.2](https://developers.google.com/earth-engine/datasets/catalog/NOAA_VIIRS_DNB_ANNUAL_V22)，Earth Observation Group，2024 年年均辐亮度。
- [CPTOND-2025](https://doi.org/10.6084/m9.figshare.29377427)，Wang 等，杭州 2025 年 6 月站点，CC BY 4.0。800 m 是本研究的网络步行距离阈值。
- © [OpenStreetMap contributors](https://www.openstreetmap.org/copyright)，[Geofabrik 浙江数据](https://download.geofabrik.de/asia/china/zhejiang.html)，2026-01-01 快照。OSM 数据及适用的衍生数据库按 [ODbL 1.0](https://opendatacommons.org/licenses/odbl/1-0/) 使用。中北桥补充核对另用局部 OSM 资料。
- 课堂版第 2 页钱江新城照片署名 MasaneMiyaPA，2020，CC BY-SA 4.0。第三方图像、数据和学校标识保留各自权利与署名。
