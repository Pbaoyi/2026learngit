# 多中心空间结构字段字典

空间成果使用 EPSG:32651。网格字段的关联键为 `grid_id`。空值表示缺测、不适用或无正当匹配。C 阶段已有字段含义沿用 [整合指标字典](integrated_indicator_dictionary.md)。

## 网格指标与商业 KDE

| 字段 | 类型／单位 | 含义 |
|---|---|---|
| `grid_id` | 文本 | 继承的 500 m 裁剪网格唯一键。 |
| `commercial_kde_sigma_500m`、`commercial_kde_sigma_1000m`、`commercial_kde_sigma_1500m` | 浮点，设施数/km² | 三种 Gaussian 标准差对应的去重商业设施核强度，经 100 m 积分片面积加权后表达到裁剪网格。 |
| `viirs_average_smooth_1km` | 浮点，nW/sr/cm² | 格内代表点 1 km 圆邻域内按实际相交面积加权，供夜光尺度敏感性对照。 |
| `polycentric_main_sample` | 布尔 | 两指标有效且裁剪覆盖率至少 50%。 |
| `kde_percentile_rank`、`viirs_percentile_rank` | 可空浮点，0–1 | 主样本内升序平均秩除以样本数。 |
| `commercial_high_p90`、`nightlights_high_p90` | 布尔 | 主样本下百分位秩达到 P90。非入样网格由主样本字段区分。 |
| `polycentric_class` | 文本 | `common_high` 为共同高值，`commercial_only` 为仅商业高值，`nightlights_only` 为仅夜光高值，`neither_high` 为两项均非高值，`outside_sample` 为未纳入主样本。 |
| `polycentric_patch_id` | 文本 | 连续高值斑块编号，含单源和小面积斑块。 |
| `center_id` | 文本 | 主方案达到 1 km² 的共同高值中心编号。 |

## 中心斑块与峰值

中心 GeoPackage 的 `main_common_centers` 保留主方案共同候选中心，`all_high_value_patches` 保留全部共同和单源高值斑块，`sensitivity_common_centers` 保存各参数方案的达标共同区域。峰值 GeoPackage 的 `urban_activity_center_peaks` 保留两项源指标的局部峰值及共同核心。

| 字段 | 类型／单位 | 含义 |
|---|---|---|
| `patch_id`、`center_id`、`candidate_type`、`passes_min_area` | 文本、布尔 | 连片编号、主方案中心编号、共同或单源类别及面积达标状态。 |
| `area_km2`、`grid_count` | 浮点、整数 | 已裁剪面积和格数。 |
| `core_grid_id`、`core_x`、`core_y` | 文本、浮点米 | 核心代表格及坐标。共同核心依两秩较低项、较高项和格号顺序选择。 |
| `commercial_density_peak`、`mean_commercial_kde` | 浮点，设施数/km² | 连片内源指标最大值、按裁剪面积加权的均值。 |
| `viirs_peak`、`mean_viirs` | 浮点，nW/sr/cm² | 夜光格均值的区域内最大值和面积加权总体均值。 |
| `boundary_uncertainty_area_km2`、`boundary_uncertainty_grids` | 浮点、整数 | 边界不确定区与中心叠加面积、涉及格数。 |
| `water_area_km2`、`corner_only_links`、`water_only_links`、`water_contact_links` | 浮点、整数 | OSM 映射水面面积、仅角点邻接、全接触界面位于水面和与水面有接触的邻接。 |
| `components_without_water_only_links` | 整数 | 删除完全落水的邻接界面后剩余的连通分量数，仅用于水面拓扑诊断。 |
| `stability_occurrences`、`stability_median_iou`、`stability_min_iou` | 可空整数及浮点 | 十组替代方案中一对一匹配的次数，匹配的 IoU 中位和最小值。 |
| `median_core_shift_m`、`max_core_shift_m`、`matched_scenarios`、`stable` | 可空浮点米、文本、布尔 | 匹配核心偏移和方案列表。稳定描述采用至少 7 项匹配且中位 IoU 至少 0.50。 |
| `peak_type`、`value`、`plateau_grids` | 文本、可空浮点、整数 | 核密度、夜光峰值或共同／单源核心。单指标峰值采用各自原单位。并列平台用固定最小格号代表。 |

## 中心特征表

中心 ID 与主方案矢量区连接。核心点经纬度采用 WGS84，附近具名路及区属为 OSM 事后位置提示。中心间距为核心点的投影直线距离，单位米。

| 字段组 | 含义 |
|---|---|
| `population_observed`、`population_density_valid`、`population_valid_area_ratio` | 有效像元贡献人数、每平方公里有效覆盖人口密度、中心有效人口面积占比。另保留完整、部分与缺失格数。 |
| `commercial_poi_total`、`commercial_poi_density`、五项分业态数量 | 已记录商业设施的数量、实际面积密度及类别组成。 |
| `viirs_median_of_grids`、`viirs_valid_area_ratio` | 网格夜光面积加权均值的普通中位数及区域有效面积比例。 |
| `{mode}_walk_median_m`、`{mode}_walk_distance_valid_grids`、`{mode}_walk_distance_missing_ratio` | 公交或地铁最近有限路径的中位数、路径有效格与相对全中心的缺失比例。 |
| `{mode}_scope_limited_share_of_valid` | 最近路径可能受获取边界截断的格数占有限路径格数。 |
| `{mode}_{500,800}_covered_grids`、`{mode}_{500,800}_valid_grids` | 阈值内有站的已确认网格数及有阈值结果的网格数。 |
| `{mode}_{500,800}_cover_valid`、`{mode}_{500,800}_cover_floor` | 已覆盖格占阈值有结果格的比例，和占中心全部格的覆盖下界。 |
| `{mode}_{500,800}_missing_ratio`、`{mode}_{500,800}_pop_cover_floor` | 阈值缺失格占中心总格比例，和已覆盖格的观察人口占中心全部观察人口的下界。 |
| `{mode}_{500,800}_alt_additional_covered_grids` | B 阶段独立替代接入试验在同一中心得到的额外已覆盖格，仅作复核。 |

## 敏感性汇总

`record_type=scenario` 行给出单参数设置、样本数、各类高值格数量、共同候选中心数和面积，以及全方案中心并集与主方案的面积交并比。

`record_type=candidate` 行给出该方案的单个共同候选区的面积、格数、核心坐标、主方案匹配编号、面积 IoU 及核心偏移。匹配要求 IoU 至少 0.25，并按 IoU 递减逐一配对。
