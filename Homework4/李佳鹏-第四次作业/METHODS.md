# 处理方法与来源

[返回项目首页](README.md)

## 从方窗到八项指标

每个 WGS84 中心按经度选择北半球 UTM 分区。地表指标在边长 3,600 m 的正方形内计算，页面上的圆形遮罩仅用于展示。两个窗口中心之间的距离和方位角由 WGS84 椭球逆解得到。在线高德地图使用 GCJ-02 坐标。

| 字段 | 定义 | 单位 |
| --- | --- | --- |
| `ndvi` | 有效像元的平均归一化植被指数，使用 B08 和 B04 | 无量纲 |
| `water_pct` | MNDWI > 0.02 的有效像元比例，使用 B03 和 B11 | % |
| `water_lsi` | 水体周长除以同面积圆的周长。四邻域计边，计入方窗外缘，排除无效像元接缝。 | 无量纲 |
| `built_pct` | NDBI > −0.05 的有效像元比例，使用 B11 和 B08，作为硬化地表的近似值 | % |
| `slope_deg` | 在 30 m 地表模型上以 Horn 3×3 梯度计算的平均坡度 | 度 |
| `grid_order` | 道路方向规整度 Φ = 1 − (H − ln 4) / (ln 36 − ln 4)，H 为方向熵 | 无量纲 |
| `road_density` | 方窗内去重、裁切后的车行道路总长除以面积 | km/km² |
| `dead_end_pct` | 窗内度数为 1 的节点数占窗内节点总数的比例，节点度数在带缓冲区的路网上计算 | % |

[遥感处理](scripts/earth.py) 读取 Sentinel-2 L2A 的 2024、2025 年影像。处理基线达到 04.00 时，非零 DN 先减 1,000，再按 0.0001 缩放。光谱指标使用 10 m 网格，20 m 波段双线性重采样，SCL 采用最近邻。保留 SCL 类别 2、4、5、6、7，有效指数像元占比至少为 98%。坡度计算在边缘额外保留一圈像元。读取和切片绘制见 [demo_cog.py](scripts/demo_cog.py)。

[道路处理](scripts/roads.py) 按物理道路去重，再按方窗裁切。路段用两端连线确定方向，以长度按双向计入 36 个方向箱。端点距离不足 5 m 的路段计入总长，不参与方向统计。

## 距离和检验

1. 对各指标按样本标准差进行标准化。以协方差矩阵计算马氏距离，同时计算标准化欧氏距离供比较。异城近邻排除同城片区，两个距离定义下的前三名共有 74 个重合位置，总计 120 个名额。
2. 用标准化矩阵做主成分分析和 Ward 层次聚类。聚类预设四组，按第一主成分的组均值排列组号。
3. 取地理距离和马氏距离矩阵的上三角计算 Pearson 相关，置换窗口标签检验相关性。另按每城一个片区重算 16 种组合，检查重复取样的影响。
4. 对每个指标用五近邻、行标准化权重计算全局 Moran’s I。八个双侧检验用 Benjamini–Hochberg 方法校正。Mantel 和 Moran 检验均使用随机种子 42。
5. 六个固定片区使用同景、同中心的嵌套方窗，比较三种尺度下规整度和水系形状指数的秩次。双侧精确检验枚举 6! = 720 种排列。各尺度路网查询时间可能存在差异。

## 可选的重新采集

演示和统计复算可直接使用提交的数据。若需检查上游特征提取，可在本目录安装采集依赖。第一条命令需要联网，第二条仅审核已有的 200 张切片与元数据。

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-fetch.txt
.\.venv\Scripts\python.exe scripts\fetch.py --audit
```

要实际重新采集，可运行 `.\.venv\Scripts\python.exe scripts\fetch.py --ids xian_gaoxin`。此命令访问 Planetary Computer 和 OpenStreetMap 的 Overpass 服务，写入 `cache/` 与 `rebuild/`。脚本优先检索提交记录的影像日期。使用 `--pilot` 测试两个片区，通过后可用 `--all` 采集全部 40 个片区。

当前作业保存的是提取后的指标和展示切片，未附原始栅格缓存、苏州本地路网 GeoPackage 与历史查询缓存。缺少本地路网时脚本将通过 Overpass 查询。重新采集的道路、影像或服务可用性可能变化。采集结果单独保存，统计脚本仍读取提交时的观测数据。

## 数据和软件来源

- 遥感影像包含修改后的 Copernicus Sentinel 数据（2024、2025）。数据取自 [Microsoft Planetary Computer](https://planetarycomputer.microsoft.com/catalog)，处理说明见 [Sentinel-2 产品处理](https://sentiwiki.copernicus.eu/web/s2-processing)。
- 地形图及坡度基于 [Copernicus DEM GLO-30](https://dataspace.copernicus.eu/explore-data/data-collections/copernicus-contributing-missions/collections-description/COP-DEM)，分幅编号见各片区元数据。Terrain layers produced using Copernicus WorldDEM-30 © DLR e.V. 2010–2014 and © Airbus Defence and Space GmbH 2014–2018 provided under COPERNICUS by the European Union and ESA, all rights reserved.
- 路网数据来自 [© OpenStreetMap contributors](https://www.openstreetmap.org/copyright)，按 ODbL 标注。新增片区的地标来源可在[样本配置](data/cities_config.py)中查阅。八个原型窗口沿用先前 CityDNA 样本中心。
- 前端采用 [Apache ECharts 5.5.1](https://www.npmjs.com/package/echarts/v/5.5.1) 和 [MapLibre GL JS 4.7.1](https://www.npmjs.com/package/maplibre-gl/v/4.7.1)，随附 [ECharts 许可](assets/echarts-LICENSE.txt)、[NOTICE](assets/echarts-NOTICE.txt)、[D3 许可](assets/echarts-LICENSE-d3.txt) 和 [MapLibre 许可](assets/maplibre-LICENSE.txt)。
- 在线地图和可选地名查询由高德地图提供。
