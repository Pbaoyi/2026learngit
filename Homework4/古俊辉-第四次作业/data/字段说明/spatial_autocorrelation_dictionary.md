# 第五阶段 A 空间自相关字段字典

分析投影为 EPSG:32651。网格主表和 GeoPackage 的 `grid_500m_spatial_autocorrelation` 图层保留 3,719 个裁剪网格，以 `grid_id` 唯一关联。面积汇总使用裁剪后的实际面积。CSV 采用 UTF-8 BOM，空单元格表示缺失，数值零保留。

## 原指标与五组派生字段

| 字段前缀 | 既有字段 | 原单位与用法 |
|---|---|---|
| `population` | `population_density_observed` | 人/km²，WorldPop 2024 人口有效覆盖区密度，主方案人口有效覆盖率 ≥ 80% |
| `commercial` | `commercial_kde_sigma_1000m` | 处/km²，第四阶段 D 商业设施 Gaussian KDE，σ = 1,000 m |
| `nightlights` | `viirs_average` | nW/sr/cm²，VIIRS 原生像元的既有网格面积加权年均辐亮度 |
| `bus` | `bus_stops_walk_within_800m` | 站，800 m 步行路径内可接驳的去重公交站 |
| `metro` | `metro_stations_walk_within_800m` | 站，800 m 步行路径内可接驳的去重地铁站 |

主方案均要求实际研究区覆盖率 ≥ 50%。公交及地铁分别判断数值有效性，已接入且无 800 m 内站点保留 0，未接入留空。站点计数衡量静态步行接驳机会。上游原字段见[整合指标字典](integrated_indicator_dictionary.md)和[多中心字段字典](polycentric_indicator_dictionary.md)。

| 按前缀展开的后缀 | 类型 | 含义 |
|---|---|---|
| `standardized_value` | 浮点，无量纲 | 参与样本中心化并以总体标准差缩放后的 z |
| `spatial_lag` | 浮点，无量纲 | 行标准化 Queen 权重的邻居 z 加权均值 |
| `local_i` | 浮点，无量纲 | `(n−1) z_i (Wz)_i / Σz²` |
| `conditional_expected_i` | 浮点，无量纲 | 固定本地 z 后的局部随机期望 `−z_i²/Σz²` |
| `p_raw` | 浮点 | 条件双侧置换概率，使用绝对偏差及加一修正 |
| `q_bh`, `q_by` | 浮点 | 各变量内的 BH 与任意依赖 BY 调整概率 |
| `quadrant` | 文本 | 本地 z 与空间滞后的符号组合，未经显著性筛选。HH 为 +/+，LL 为 −/−，HL 为 +/−，LH 为 −/+。任一统计量等于零时记 `neutral` |
| `class_raw`, `class_bh`, `class_by` | 文本 | `HH`、`LL`、`HL`、`LH`、`not_significant`（不显著）、`missing`（原始缺失）、`quality_excluded`（质量排除）、`island`（孤岛）。原始显著阈值 p < 0.05，校正显著阈值 q ≤ 0.05 |
| `sample_status` | 文本 | 主方案为 `tested`、`missing`、`low_area_coverage`、`population_low_coverage` 或 `island`。原始缺失优先于质量排除，面积不足优先于人口覆盖不足 |
| `is_sample_valid`, `is_island` | 布尔 | 分别标记实际纳入检验、以及指标质量合格但在有效子图中无邻居 |

局部数值在未参与格保留空值。无邻居由实际裁剪几何与每个变量的有效子图共同确定。主权重 Queen 允许有效角接触，Rook 要求共享边界具有正长度。邻接刻画网格拓扑。

## 统计与质检成果

| 文件 | 字段释义 |
|---|---|
| `global_moran_results.csv` | `variable`、`label`、`unit`、`source_field` 为变量标识；`moran_i`、`expected_i`、`perm_mean`、`perm_sd`、`z_permutation` 为观察量、理论期望和置换分布统计；`p_two_sided`、`p_bh_five_tests` 为原始与五项全局 BH 校正概率；`scatter_slope` 为 Moran 散点斜率；`n`、`weights`、`transform`、`seed`、`permutations`、`test` 记录口径 |
| `indicator_descriptive_summary.csv` | 实际有效格的最小值、最大值、均值、样本标准差、分位数、样本校正偏度和零值比例。原始缺失比例以全部网格为分母 |
| `local_moran_summary.csv` | `correction` 为 raw、bh 或 by；`category` 为集聚或质量状态；`grid_count`、`fraction_of_tested`、`area_km2` 为数量、占检验样本比例、实面积；`population_observed` 为对应网格有效 WorldPop 贡献，部分覆盖时沿用既有估计 |
| `spatial_weights_summary.csv` | `analysis_family`、`scenario`、`variable` 为模型组与变量；`n_before_islands`、`island_count`、`n` 为有效子图剔除孤岛前、孤岛、实际检验数；`edges_undirected`、`weights_directed`、`s0` 为无向边、有向边、权重总和；`neighbors_*`、`components`、`largest_component` 为度数和剔除孤岛后的连通分量；`*_count` 质量字段可重叠，详见报告 |
| `spatial_autocorrelation_sensitivity.csv` | 方案与对照、`reference_i`、`delta_i`、共同样本规模、BH 显著比例和 HH 面积；`HH_iou_area_on_shared_sample`、`HH_centroid_shift_m_on_shared_sample` 为共同有效样本内 HH 面积交并比和面积加权质心位移 |
| `urban_center_lisa_comparison.csv` | `scope` 为 C01、C02、C03、三中心合计或中心外；`correction` 为 raw 或 bh；`commercial`、`nightlights` 和 `joint` 三组统计分别给出 HH 网格数、格比例、重合面积、占范围实际面积比例、HH 与范围的面积交并比 |
| `hh_components_outside_centers`（GPKG） | 中心外商业及夜光 HH 连片几何，按变量、调整口径及实际面积排序，给出格数、面积和辅助区位 |
| `spatial_autocorrelation_quality.json` | 上游及输出文件 SHA-256、软件版本、基础几何邻接、按方案的实际权重顺序与孤岛 ID、主要斑块位置及中心外组团 |

`queen_common` 和 `rook_common` 使用同一批可比较的网格。其他方案依次考察排除边界不确定格、人口完整覆盖、原始商业设施密度及明显右偏的非负原变量 log1p。最近距离仅使用有有限步行路径的格，`walk_distance_scope` 进一步排除可能受 2 km 获取范围截断的记录。距离型 HH 表示长距离接驳，计数型 HH 表示站点机会较多。
