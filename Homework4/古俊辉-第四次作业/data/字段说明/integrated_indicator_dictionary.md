# 500 m 夜间灯光与多源指标字典

两个 GeoPackage 和相应 CSV 各有 3,719 条记录，`grid_id` 为唯一文本键。两份 GeoPackage 采用验收版裁剪网格几何和 EPSG:32651。CSV 采用 UTF-8 BOM，空白数值表示缺失。覆盖比例以 0–1 记录。

## 图层与来源

| 图层 | 内容 |
|---|---|
| `grid_500m_nightlights` | 原裁剪网格字段、2024 VIIRS 八波段统计及逐波段质量字段 |
| `grid_500m_integrated_indicators` | 第四阶段 A 基础指标、第四阶段 B 正式步行指标、裁剪网格属性及阶段 C 夜光指标 |

完整网格、裁剪网格和边界不确定性字段沿用原口径。坐标字段以米为单位，`inside_area_m2` 是实际研究区覆盖面积。继承字段参见 [阶段 A 网格指标字段字典](grid_500m_indicator_dictionary.md) 和 [阶段 B 步行网络字段字典](pedestrian_network_data_dictionary.md)。

| 来源 | 继承字段及使用口径 |
|---|---|
| 网格 | `coverage_ratio`、`inside_area_m2`、`is_boundary_grid`、`uncertainty_area_m2`、`uncertainty_ratio`、`is_uncertainty_grid` 等。 |
| WorldPop 2024 | `population_2024_observed` 为有效像元贡献，`population_valid_ratio`、`population_coverage_status`、`population_is_valid` 为覆盖和质量字段。有效零值保留，完全缺测格的人口估计留空。密度按有效覆盖面积计算。 |
| OSM 2026-01-01 | `commercial_poi_total`、分类计数及密度表示已记录的去重实体，并受 OSM 覆盖偏差影响。 |
| CPTOND-2025（2025-06） | A 阶段直线距离从完整网格中心计算，单位米。B 阶段步行指标从裁剪格内代表点计算，包含接入和路网距离。 |
| B 阶段质量 | `grid_network_connected` 为原正式接入状态。`bus_network_access_valid`、`metro_network_access_valid` 等分别记录路径是否可用。未接入网格的步行站点数为空。有阈值结果且无站可达时记录 0。替代接入试验结果独立归档。 |
| VIIRS 2024 | Earth Engine `NOAA/VIIRS/DNB/ANNUAL_V22`，影像 `20240101`，原生 EPSG:4326 和 15 角秒网格。 |

## 夜间灯光指标

面积加权均值的权重为原生像元与裁剪网格的交叠面积，分母取相应波段有效交叠面积。每格和每个波段有独立有效范围。夜间辐亮度是强度量，单位均为 nW/sr/cm²。像元维持原生分辨率，目标网格为统计单元。

| 字段 | 类型、单位与统计定义 |
|---|---|
| `viirs_average` | 可空浮点。年度平均辐亮度的格内面积加权平均。主要夜光指标。 |
| `viirs_average_masked` | 可空浮点。经过产品掩膜处理的平均辐亮度的格内面积加权平均。 |
| `viirs_median` | 可空浮点。原生像元年度中位数波段的格内空间加权平均。解释时区分格内空间平均与跨全部观测的时间中位数。 |
| `viirs_median_masked` | 可空浮点。原生像元的掩膜中位数波段的格内空间加权平均。 |
| `viirs_maximum` | 可空浮点。在格内存在正面积交叠的有效 `maximum` 像元的最大值。 |
| `viirs_minimum` | 可空浮点。在格内存在正面积交叠的有效 `minimum` 像元的最小值。 |
| `viirs_cf_cvg` | 可空浮点，次。无云观测次数的面积加权平均。 |
| `viirs_cvg` | 可空浮点，次。无日光和月光干扰的观测次数的面积加权平均。 |
| `viirs_valid_area_m2`、`viirs_nodata_area_m2` | 浮点，m²。主波段 `average` 的有效、无效相交面积。 |
| `viirs_valid_ratio`、`viirs_valid_pixel_count` | 浮点及整数。主波段有效面积占实际格面积的比例、正面积相交的有效原生像元数。相邻格可共用边缘像元。 |
| `viirs_{band}_valid_ratio` | 浮点。按八个波段分别计算的有效面积比例。`viirs_average_valid_ratio` 同主波段比例。 |
| `viirs_{band}_coverage_status` | 文本。逐波段标记 `complete`（有效覆盖完整）、`partial`（部分覆盖）、`missing`（无有效覆盖）。面积比较容差 0.001 m²。 |
| `viirs_{band}_validity_differs_from_average` | 布尔。除 `average` 外逐波段标志，表示格内至少一个有正面积相交的像元与主波段有效状态不同。 |
| `viirs_band_coverage_differs` | 布尔。格内任一波段的有效掩膜不同于主波段。 |

NoData 标签为 -9999，栅格中观测到的 NaN 同样按缺失处理。格内无有效像元时强度和观测次数均留空，覆盖面积与像元数量保留 0。有效负数、高值和有效零值保留源口径。观测覆盖次数用于质量解释。

## 汇总表与专题图

`grid_500m_nightlights_summary.csv` 按波段记录有值、完整覆盖、部分覆盖与缺失网格数，以及强度或观测次数分布。高值计数采用严格大于同波段网格 P99 的规则，是经验分布描述。整区核对采用直接与研究边界求交，并对照所有网格的再汇总结果。

多源图的两个 800 m 面板表示步行阈值内的唯一站点数。缺失面板统计人口估计、主夜光指标和公交、地铁最近步行距离四个字段的缺测数，四项都有值时另外标记人口部分覆盖。图例单独标记有效零值和空值。
