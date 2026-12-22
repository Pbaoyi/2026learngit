# 500 m 网格基础指标字段字典

`grid_500m_base_indicators.gpkg` 的同名图层含 3,719 个验收版裁剪网格，坐标系 EPSG:32651。其同名 CSV 包含相同属性，编码为 UTF-8 BOM。两份结果以文本 `grid_id` 与完整、裁剪网格一一关联。数值空白表示缺失。布尔字段为 true/false。

## 继承网格字段

| 字段 | 类型及单位 | 含义 |
|---|---|---|
| `grid_id` | 文本 | 原 500 m 网格唯一键。 |
| `grid_col`、`grid_row` | 整数 | UTM 500 m 列、行索引。 |
| `cell_area_m2`、`inside_area_m2` | 浮点，m² | 完整网格面积、实际研究区面积。 |
| `coverage_ratio`、`is_boundary_grid` | 浮点，比值；布尔 | 裁剪面积与完整面积的比值，及是否为边界网格。 |
| `center_x`、`center_y` | 浮点，m | 完整 500 m 正方形中心，交通距离的计算原点。 |
| `inside_point_x`、`inside_point_y` | 浮点，m | 裁剪网格内代表点，沿用原字段。 |
| `uncertainty_area_m2`、`uncertainty_ratio`、`is_uncertainty_grid` | 浮点，m²；浮点，比值；布尔 | 原边界不确定区与网格交叠面积、比例和标记。 |

## 人口字段

来源为 WorldPop 2024 中国 100 m 约束型人口计数 R2025A v1 Alpha。按 3 角秒原生像元面积比例分配至 EPSG:32651 裁剪网格。每个源像元的单位为人/像元。有效贡献容许非整数。

| 字段 | 类型及单位 | 含义 |
|---|---|---|
| `population_2024_observed` | 可空浮点，人 | 有效像元按面积比例分配的估计人口总和。无有效像元时为空。 |
| `population_density_observed` | 可空浮点，人/km² | 有效估计人口除以有效覆盖面积（km²）。无有效像元时为空。 |
| `population_valid_area_m2` | 浮点，m² | 有效像元与裁剪网格的交叠面积之和。 |
| `population_valid_ratio` | 浮点，0–1 | 有效覆盖面积除以实际研究区面积。 |
| `population_nodata_area_m2` | 浮点，m² | NoData 像元与裁剪网格的交叠面积之和。 |
| `population_valid_pixel_count` | 整数，像元 | 与该格有正面积交集的有效源像元数。一个像元可参与多个网格，逐格计数不能加总为唯一像元数量。 |
| `population_valid_zero_pixel_count` | 整数，像元 | 有效像元数中原始像元值恰为 0 的部分。 |
| `population_is_valid` | 布尔 | 有正面积的有效人口像元交叠。也包含部分覆盖网格。 |
| `population_coverage_status` | 文本 | `complete` 为完整覆盖，`partial` 为部分覆盖，`no_valid_pixels` 为无有效像元。 |
| `population_source` | 文本 | 数据集、年份、约束型及 Alpha 版本。 |

## 商业字段

来源为 2026-01-01 OSM/Geofabrik 快照的 B1 去重商业点层。每个 `canonical_uid` 最多归属一个研究区内的裁剪网格。分类取 B1 由原始标签确定的单一主类。优先有效 `shop`，然后依次匹配 `amenity`、`tourism`、`leisure`、`office`、`craft` 白名单。多标签实体的分类计数互斥。

| 字段 | 类型及单位 | 含义 |
|---|---|---|
| `commercial_poi_total` | 整数，处 | 格内唯一商业候选实体数。0 表示该快照和规则下无匹配实体。 |
| `commercial_poi_density` | 浮点，处/km² | 商业实体总数除以实际研究区面积（km²）。极小边界格的密度对单个点敏感。 |
| `shop_count` | 整数，处 | 零售和购物点主类。 |
| `amenity_commercial_count` | 整数，处 | 餐饮、银行等 B1 白名单商业服务主类。 |
| `tourism_count` | 整数，处 | 酒店、旅馆等住宿和旅游服务主类。 |
| `leisure_count` | 整数，处 | 健身等指定休闲娱乐设施主类。 |
| `other_commercial_count` | 整数，处 | `office` 和 `craft` 中满足 B1 商业白名单的其他实体。 |
| `poi_stat_success` | 布尔 | 该格的匹配和计数已完成，包含值为 0 的格。 |
| `commercial_poi_source` | 文本 | OSM 快照日期及 B1 去重来源层。 |

GeoPackage 的 `commercial_poi_grid_match` 点图层保留匹配的原 `canonical_uid`、`osm_uid`、`class_key`、`class_value`、`tags_json` 及 B1 属性，并添加 `grid_id`。按 `canonical_uid` 可追溯 B1 对应的 node、way、relation。

## 公共交通字段

来源为 CPTOND-2025 杭州 v2 去重公交和地铁站点，观测月份为 2025-06。搜索使用整个 2 km 获取范围，计算原点为完整网格中心。距离为 EPSG:32651 平面欧氏距离。**这些字段表示站点空间邻近性**。实际步行距离、出行时间、班次频率和完整交通可达性需要其他数据及方法。

| 字段 | 类型及单位 | 含义 |
|---|---|---|
| `nearest_bus_stop_distance_m`、`nearest_metro_station_distance_m` | 可空浮点，m | 完整网格中心至获取区内最近同方式站点的直线距离。无可用站点时为空。 |
| `bus_stops_within_500m`、`bus_stops_within_800m` | 整数，站 | 以网格中心为圆心，分别统计距离小于等于 500 m、800 m 的公交唯一 `stop_id`。 |
| `metro_stations_within_500m`、`metro_stations_within_800m` | 整数，站 | 同上口径的地铁唯一 `stop_id` 数。 |
| `bus_distance_valid`、`metro_distance_valid` | 布尔 | 有对应方式的已获取站点，可计算有限最近距离。 |
| `bus_no_stop_within_2km`、`metro_no_stop_within_2km` | 布尔 | 获取区内站点中，未找到距该网格中心 2 km 内的同方式站点。 |
| `bus_nearest_scope_complete`、`metro_nearest_scope_complete` | 布尔 | 距最近已获取站点的半径圆落在获取范围内。为假时更近站点可能位于获取范围外。 |
| `transit_center_to_scope_edge_m` | 浮点，m | 完整网格中心至获取范围边缘的最短距离，用于判断搜索范围截断。 |
| `transit_800m_search_scope_complete` | 布尔 | 获取范围内包含从该中心出发的整个 800 m 搜索圆，亦覆盖其 500 m 搜索圆。 |
| `transit_stop_source` | 文本 | CPTOND 版本和观测月份。 |

## 汇总表

`field` 和 `unit` 标示指标及单位。`valid_grids`、`missing_grids` 和 `zero_grids` 分别计有值、缺失及零值格。可跨格加总的指标填写 `sum`。`min`、`median`、`mean`、`p90`、`max` 为有值网格的描述性汇总。
