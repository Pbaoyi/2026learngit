# 步行网络与交通接驳字段字典

道路来源为 B1 验收的 2026-01-01 OSM 浙江快照。站点来源为 CPTOND-2025 杭州公交和地铁去重层，观测时点 2025-06。所有空间图层坐标系为 EPSG:32651。边、节点和分量编号属于本次生成结果。网格的跨阶段连接键为 `grid_id`，站点的连接键为各方式图层内的 `stop_id`。

## pedestrian_network.gpkg

| 图层 | 字段 | 类型和用途 |
|---|---|---|
| `walk_edges` | `edge_id`、`parent_segment_id`、`graph_from`、`graph_to` | 整数。路由边、插入接入点前的范围内物理段、两端图节点。 |
| `walk_edges` | `osm_way_id`、`osm_segment_index`、`osm_ref_from`、`osm_ref_to` | 整数。原 OSM way、从 0 开始的相邻段序号和对应的原始两端 node ID。裁剪或分段后仍保留原引用。 |
| `walk_edges` | `length_m`、`component_id` | 米、整数。边长和弱连通分量。投影点在同一父段上按沿线顺序相连。 |
| `walk_edges` | `walk_forward`、`walk_backward` | 布尔。分别沿原始 way 节点顺序与逆序允许步行。 |
| `walk_edges` | `access_rule`、`model_layer`、`structure` | 文本、整数、文本。纳入依据、层级值、桥／隧／地面分类。缺层级时可由桥隧和楼层标签推断。 |
| `walk_edges` | `highway`、`name`、`access`、`foot`、`oneway`、`bridge`、`tunnel`、`layer`、`sidewalk`、`crossing`、`barrier`、`service`、`surface` | 原 OSM 标签，可空。完整 way 标签可通过 `osm_way_id` 回查 B1。 |
| `walk_nodes` | `graph_node_id`、`osm_node_id`、`node_kind`、`component_id` | 图节点及原 OSM 节点号。类型为原节点 `osm`、拆分端口 `osm_port`、范围裁剪点 `scope_cut`、接入投影点 `projection`。后两种没有原 OSM 节点号。 |
| `topology_review` | `osm_node_id`、`grade_action`、`barrier_action`、`ports`、`grades_json`、`ways_json`、`tags_json` | 原节点号、层级处置、障碍物处置、端口数，以及层级、道路和原标签。包含有记录的过街与信号灯。 |
| `snap_obstacles` | `obstacle_kind`、`osm_type`、`osm_id` | 用于接入检查的水面、水线、围栏墙体和受限快速路。水体与部分障碍物从已保存的 OSM PBF 提取。 |

## pedestrian_access_connectors.gpkg

`grid_origins`、`bus_origins`、`metro_origins` 为接入前原位置点，包含所有失败记录。`grid_connectors`、`bus_connectors`、`metro_connectors` 为成功且接入段有正长度的线，零长度接入保留在点层。

| 字段 | 类型和用途 |
|---|---|
| `grid_id` 或 `stop_id`、`stop_name`、`in_study` | 网格键，或站点 ID、站名和原研究区内标记。 |
| `original_x`、`original_y` | EPSG:32651，米。网格使用裁剪格内部代表点，站点使用发布点的位置。 |
| `raw_nearest_edge`、`raw_nearest_distance_m` | 最近物理步行段编号及几何距离，尚未检查接入线障碍、层级与长度限制。 |
| `snap_success`、`reason`、`rejected_candidates_json` | 接入成功标志、失败原因、依序尝试时被拒的候选类型及数量。 |
| `snap_edge`、`snap_osm_way_id`、`snap_highway` | 通过过滤的物理边编号、原 way 编号和道路类型。 |
| `snap_x`、`snap_y`、`snap_distance_m`、`limit_m` | 选定的道路投影坐标、接入长度和筛选上限，单位米。失败记录的选定投影和长度为空。 |
| `fraction`、`graph_node_id`、`component_id` | 投影在物理段的 0–1 位置、图节点及弱连通分量。 |

`example_shortest_paths` 保存公交和地铁的实例路径。`distance_m` 为含两端接入的距离，`inside_nearest_m` 为同起点至最近同方式站点的直线距离，`target_straight_m` 为至该路径目标站的直线距离，二者可指向不同站点。`example` 表示与同起点直线差最大或接近有效网格距离中位数的例子。

## grid_500m_walk_access.gpkg / grid_500m_walk_access.csv

包含 3,719 个原裁剪网格。沿用 A 阶段全部属性。B 新增字段如下，`{mode}` 为 `bus` 或 `metro`。

| 字段 | 类型 | 含义 |
|---|---|---|
| `grid_network_connected` | 布尔 | 网格代表点通过道路投影接入条件。 |
| `grid_network_snap_distance_m`、`grid_network_component_id`、`grid_network_snap_reason` | 浮点、整数、文本 | 接入距离、网络分量或失败原因。失败时距离和分量为空。 |
| `nearest_bus_walk_distance_m`、`nearest_metro_walk_distance_m` | 浮点，米 | 网格接入、步行图路径和站点接入距离之和。无路径时为空。 |
| `nearest_{mode}_walk_stop_id` | 文本 | 该路径到达的同方式站点 ID。 |
| `bus_stops_walk_within_500m`、`bus_stops_walk_within_800m`、`metro_stations_walk_within_500m`、`metro_stations_walk_within_800m` | 可空整数，站 | 各阈值内唯一站点数，含两端接入成本。未接入格为空，接入格在阈值内无站为 0。 |
| `{mode}_network_access_valid`、`{mode}_network_access_status` | 布尔、文本 | 有可计算路径及状态。状态区分已找到路径、网格未接入、分量无站、缺少可行方向路径。 |
| `{mode}_network_scope_complete` | 布尔 | 可计算路径且距离不大于起点至获取范围边缘的最短距离。 |
| `walk_origin_to_scope_edge_m`、`walk_500m_search_scope_complete`、`walk_800m_search_scope_complete` | 米、布尔 | 网格代表点至获取范围边缘的最短距离及两档阈值的几何覆盖条件。 |
| `nearest_{mode}_inside_point_straight_m`、`{mode}_routed_stop_straight_m` | 浮点，米 | 同一个裁剪格代表点至全部获取站点中最近的直线距离，以及至路由所选站的直线距离。 |
| `{mode}_walk_to_inside_straight_ratio`、`{mode}_walk_to_a_straight_ratio` | 浮点 | 步行与同起点最近直线的比、步行与 A 阶段完整格中心最近直线的比。前者可用于判断绕行。 |
| `bus_stops_inside_straight_within_{500,800}m`、`metro_stations_inside_straight_within_{500,800}m` | 整数，站 | 改用同一裁剪格代表点后的直线阈值站点数量。 |
| `{mode}_walk_minus_a_count_{500,800}m` | 可空整数，站 | 步行阈值内数量减去 A 阶段直线数量。 |

最近步行距离和覆盖是在现有站点、路网与规则下的模型值。接入位置为几何近似，真实站口、道路两侧、设施开闭时段和步行时间需另有数据。不同阶段采用不同网格起点，跨阶段比例保留供复核。
