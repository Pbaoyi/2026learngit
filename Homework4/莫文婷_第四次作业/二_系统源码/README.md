# 芝加哥报案研判与规划工作台

六周滚动回测覆盖 126 个班次，每模型 111,384 条格子－班次观测。**格子间排序**的 PAI@10% 为静态基线 m0 **3.3081**、加性近重复 m1a **3.3101**、乘性近重复 m1m **3.3081**、加入遥感的 m1rs **3.3063**。**格内班次排序**以每格六周实际报案数中位数为界，仅比较同格正负班次。固定格内基线后，m0、m1a、m1m 的 AUC 分别为 **0.5000、0.4995、0.5024**；保留实际班次因子与逐折历史基线时分别为 **0.5851、0.5860、0.5853**。在本市这六周和这两个已检验的排序目标下，近重复项没有显示出足以支持勤务决策的稳定增益，遥感也未改善格子排名。系统面向研判与规划，其价值在于可解释的风险分解与可审计的处置闭环。公开报案数据约有 8 天发布延迟，真实实时预警需接入 110 接警级数据源。

## v2 模块交付（账号 / 治理 / 看板 / 审计 / 冲突修复）

### 已交付

| 模块 | 内容 |
|---|---|
| 0.5 冲突修复 | `MERGED` 不再 bump `revision`；`alert_events.seq` 与 `revision` 解耦。后台合并不再让正在处理的人提交时 409（实测：合并后 revision 不变，ASSIGN 返回 200） |
| 模型治理 | `model_registry` 实体表 + `model_activations` 上线历史；`train [--model m1a]` 登记版本（各折 α/γ、IRLS 拟合的 RS 系数、真实训练窗）；**`activate` 后 `infer` 按选中家族算分并写入该版本号**，`meta.model_version` 随之变化；`rollback` 依上线历史回退 |
| 账号与权限 | `users`/`sessions` 表，`hashlib.scrypt` 存密码，Cookie 会话；三角色；写接口必须登录且**初始密码未改时拒绝写入**；**dispatcher 只能操作尚未被他人认领的工单**（`ASSIGN` 即认领，`owner` 改写为操作人） |
| 任务看板 | `/board.html` 四列 Kanban，卡片可直接推进状态，admin 可改派 |
| 通知 | 规则新建工单写 dispatcher 通知；指派时按 owner 解析，解析不到则广播给 dispatcher；看板顶栏有铃铛与未读数，点击可标记已读 |
| 审计 | `/audit.html` 按时间/操作人/动作筛选 `alert_events`（最多 500 条） |
| 空间分析 | `python run.py kde` 计算二次核密度（带宽 800 m）入 `cell_kde`；图层面板共 8 个可开关图层，含**核密度热力**与**遥感三专题**（建成亮度/植被绿度/建成占比）；`/compare.html` 左右分屏对比静态基线与上线模型 |
| 布防优化 | `python run.py deploy --units 12 --radius 800` 对比按排名、贪心最大覆盖和随机方案，输出提升比例。接口为 `GET /api/v1/deploy`。12 个单位、800 米实测，贪心比按排名多覆盖 40.62%。 |
| 时空扫描 | `python run.py scan --weeks 12 --sims 99` 使用泊松似然比，演示用 99 次蒙特卡洛，可在 999 次以内调整模拟次数。结果写入 `scan_clusters`，通过 `GET /api/v1/scan` 读取，`POST /api/v1/scan` 由 admin 发起重算。主库此前记录约 2.9 秒，本次默认参数复测为 3.459 秒。 |
| 属性表联动 | 框选后显示七列属性表，可升降序排序。点行定位地图，点地图定位对应行，可导出全部选中格子的 CSV。 |
| 本地问答 | 打开 `/ask.html` 或调用匿名只读接口 `GET /api/v1/ask?q=…`。本地规则识别中文问题，查询数据库生成回答、来源和追问建议，不接外部大模型。 |
| 数据接入 | `datasets/*.json` 的 `import` 块是可执行契约，`mapping` 方向为**目标列→源列**，例如 `"h3_r8": "cell"`。`python run.py import --dataset chicago_crime --file <csv> [--snapshot-at YYYY-MM-DDTHH:MM:SS] [--limit N] [--dry-run] [--publish]`。默认 staging 不被 latest() 选中，发布前不影响模型和地图。管理员可在数据页「导入新数据」向导完成预检 → 暂存 → 发布。上传用 `/api/v1/import/upload`（原始 body，上限 200 MB），发布用 `/api/v1/import/publish`（行数少于当前上线快照时需 `force=true`）。演示用测试数据在 `data/test_samples/`（含说明与清理脚本）。「最近接入」每条暂存记录都有「发布」「删除」两个按钮：发布只影响该行对应的那一个快照，删除只允许暂存（已发布不能删）；这两个动作不改变其它暂存记录。 |
| 数据目录与质量 | `datasets/*.json` 是资产说明与质量门槛的唯一真相源。`GET /api/v1/catalog` 返回目录和读取警告，`GET /api/v1/quality` 现算指标并按目录门槛判定。`/data.html` 汇总展示，两接口均允许匿名只读访问。 |
| 运维 | `python run.py daemon` 每日 05:00 全链路（**失败即停、每步重试 3 次**）、每 5 分钟查队列（**部分写入的批次也算未完成**），心跳含 `next_run` 由 `/health` 暴露；`busy_timeout=5000` + 写重试；`demo` 末尾打印 `created/merged` |
| 演示脚本 | `docs/DEMO.md` 十步答辩流程、布防优化与时空扫描演示，以及两个加分演示 |

### 系统规模

共 11 个 HTML 页面（含登录、修改密码和数据页），34 个自动化测试。数据目录覆盖报案、格网与遥感特征、卫星影像瓦片、派生模型与研判结果、数据接入日志与增量游标。多表资产的字段与主键采用 `表名.字段名` 标明归属。

### v2 测试覆盖

- `test_auth_roles`：匿名读 200、未登录写 401、analyst 写 403、dispatcher 写 200、admin 专属 403。
- `test_ownership_between_dispatchers`：disp1 认领后 disp2 操作返回 403，disp1 自己可以继续。
- `test_model_activation_drives_inference`：`activate → infer → shift_risk → meta` 四处版本号一致。
- `test_rollback_follows_activation_history`：连续激活两个版本后回滚回到前一个。
- `test_write_retry_under_lock`：持锁期间另一写事务等待并最终提交，不抛 `database is locked`。
- `test_static_assets_resolve`：8 个页面引用的 36 个 `/web/*` 资源逐个校验可访问。
- `test_unknown_paths_and_session_survives_init`：三段路径返回 404 而非抛异常；`init` 不清除有效会话。
- 表数量断言更新为 20，含 `pull_cursors`、 `import_batches` 和 `import_rejects`。

### 尚未完成 / 已知限制

- **`activate` 不会自动重算**：切换后需再执行 `python run.py infer` 才会改变地图分数（界面已注明「下次推理生效」）。
- **默认完整训练（`train` 或 `demo`）每批为 4 个模型家族分别登记版本**，版本记录长期运行会累积，需要时手工清理旧版本。
- 未做辖区级数据隔离：认领机制是「先到先得 + 仅本人可继续」，不是按警区划分权限。
- `/api/v1/alerts` 与 `/api/v1/audit` 无分页；审计硬上限 500 条。
- 时间动画播放和 Jenks 分级切换（原 Tier 3）未做。
- 矩形框选、圆形缓冲和多边形选择已支持区域统计及属性表，可排序、导出 CSV、点行定位地图。

### 可重复性自检

- `python run.py init` 可重复执行（旧视图若存在会自动迁移为表）。
- `python run.py test` → 34/34 通过。
- `python run.py demo` 端到端可跑通，末尾打印 `created/merged`（需要 `data/processed` 下两份 CSV，见 `CSV说明.txt`；未随提交包提供）。
- `python scripts/check_frontend.py` —— 用 QuickJS 逐个解析前端 JS，并按页面检查脚本引用与词法声明冲突；vendor 包改为校验 SHA-256（QuickJS 解析 800 KB 压缩包会触引擎栈限制）。
- 并发写：持锁 1.5 s 时另开写事务会等待后成功，不抛 `database is locked`。
- 时区：`db.conn.now()` 返回芝加哥墙钟；会话、`due_at`、前端倒计时统一用这一口径。宿主系统时区（UTC+8）不参与任何比较。

## 本机演示

在含有 run.py 的目录执行。Python 3.12 标准库负责导入、计算、服务和测试。前端 MapLibre 与本地影像瓦片已随项目提供；重建数据库所需的两份 CSV 未随提交包提供（见 `data/processed/CSV说明.txt`），运行本系统不需要它们。

```text
python run.py demo
python run.py check
python run.py test
python run.py serve
```

本机浏览器打开 localhost:8000 的首页。左栏展示当前预测班次排名前 12 的格子，右栏显示待处置预警。点击格子或预警可查看区间、理由和近 28 天趋势。按顺序分派、签收、到场、核验、关闭；核验填写到场时间长度和发现情况。地图页可切换 24 个班次，使用本地格网；浏览器缺少 WebGL 时切换至 SVG。

## 数据口径与复现

- 输入为 data/processed/incidents_flat.csv 和 grid_cells.csv。data/crimew.db 保存 20 张表。旧 ingest 流程仅发布通过行数核验的快照。同摘要重导复用已发布快照；导入中断可重跑。CSV 只提供 r8，保留的 r9 列为空。
- 全部时间使用 America/Chicago 本地墙钟，精确到秒。模型不区分夏令时回拨的重复小时，时距按墙钟计算。cutoff 为最大报案时间的次日零点，班次从 00、08、16 时开始。状态条显示数据截止边界到今天的天数；该数字也受导出日期影响。
- 模型沿用有效时间及预测目标过滤：剔除钟点可疑记录和 DECEPTIVE PRACTICE。28 天趋势与构成统计含这些报案。班均包含零报案班次，星期×班次按历史暴露班次数归一化。入室盗窃、机动车盗窃全强度；街头、暴力类系数为 0.33、0.22，其余类型仅计入静态项。近重复按实际报案点到提供的格心计算。时段项可为负；图条宽按绝对值，图例保留正负号。
- Knox 权重用于构造近重复核，幅度在测试前四周内拟合。推断展示最短泊松整数区间，评估保留等尾区间作对照。回测是按事件时间重放；单次导出无法恢复各历史预测日当时已经公开的记录。当前不作回填膨胀校正。
- 规则中的 100 米从真实入室盗窃报案点起算，按该锚点所属格子归属；近邻计数包含锚点自身，取各锚点最大值。重复评估活动工单记录 MERGED，关闭后的抑制窗口以风险 cutoff 计。处置仅记录核验事实。
- 每个预测周只用周一起点之前的历史信息，预测随后 21 班。最后六个完整周的班次 PAI 和 P@k 等权平均。同分按格子号稳定排序，随机种子 42。crimew/metrics.py 用标准库复现既有 PAI 定义。
- 单步运行可选择 init、ingest、grid、infer、alerts 或 evaluate。系统验收直接调用路由，无需端口。提交包只包含当前系统，旧研究代码与历史用例不再随附。


## 三维研判与系统推送

地图页把格网的预测报案数映射到相对柱高。同一预测起点与班次内，最高格为 2,200 显示米，其余格按比例缩放；各班次分别归一化。跨班比较请看预测起数。一级、二级、三级分别覆盖排名前 1%、随后至 5%、随后至 20%，边界按累计名额向上取整，同分按格号升序。虚线来自已有全期 Gi* 结果中 z>2.58 的格子。预警点代表活动工单。
 
在两个终端分别运行 `python run.py serve` 和 `python run.py watch --interval 20`。默认展示最新已完成推理的 cutoff。推演每次只移动预测起点，使用同一公开源快照，照常写入预测、预警和审计日志；数据截止日不随演示前移。Ctrl+C 停止推演，`python run.py infer` 可恢复以真实数据截止日为起点的默认预测。现有工单历史保留。

页面通过同源 SSE 订阅已提交的快照、推理与工单变更。连接每 15 秒收到心跳，最长 5 分钟后自动重连。传输断开时每 15 秒检查元数据。演示停止后，已连接的推演客户端主动切换为轮询；服务器仍可正常提供请求。界面“实时”仅指这些系统更新。右上角可切换俯视与三维视角，Q/E 每次转 15°，R 恢复初始视图。顶部标签按柱顶投影定位。无 WebGL 或三维初始化超时时使用本地 SVG。

### 数据接入与命名空间

首次升级运行 `python run.py init` 创建接入日志表与游标表。在启动进程前设置环境变量 `CW_DS=其他标识` 即可切换数据集命名空间，默认值为 `CHICAGO_OPEN`。数据集契约由 `--dataset` 选择。快照时间在全库唯一，latest() 全局选择最新已发布版本，请为不同命名空间使用不同时间。

新建目录 JSON 时可复制 chicago_crime 的结构，指定唯一 id 和目标表。required 使用源列名，types、ranges、defaults 使用目标列名。目标表主键须由 ds、snapshot_at 和 dedupe_on 组成。每批文件的 SHA-256 记入 file_sha256，快照摘要另含命名空间、契约和版本。无合法行时保留批次日志，不创建空快照。质量统计仍覆盖全表，含暂存行。

匿名只读接口 `GET /api/v1/imports` 列出最近 20 批，`GET /api/v1/imports?batch=<批次标识>` 返回批次及前 200 条拒收详情。每批最多保存 500 条原始拒收记录，拒收总数单独统计。

#### 文件与 API

API 拉取需要联网；离线环境仍可用 `--file` 本地文件，行为不变。契约有 `url` 时优先使用网络，可用 `--url` 覆盖，或用 `--url ""` 清空地址后指定文件。`--contract 文件路径` 直接读取完整目录 JSON 或单独的 import 对象，`--dataset` 决定批次和游标归属。

- `format` 默认 csv，也可选 json、ndjson。默认编码 utf-8-sig。JSON 通过 `json_path` 指向数组，例如 `data.results`，空路径读取顶层数组。NDJSON 每行一个对象，忽略空行。拒收行号对 CSV 为页内实际文件行号，对 JSON 和 NDJSON 为跨页从 1 开始的记录序号。
- `method` 支持 GET，`headers` 为请求头对象，`timeout` 默认 20 秒。分页示例为 `{"page_param":"page","size":1000,"max_pages":50}`。页码从 1 开始，改用 `"offset_param":"start"` 时偏移从 0 开始。请求附带 size，遇到短页或达到页数上限即停止。
- `cursor` 示例为 `{"field":"event_at","template":"since={cursor}"}`。第一次不传 since，以后按命名空间和数据集读取游标。正式写入会把本批新增行的最大字段值按字符串记录，暂存也会推进游标。试跑、失败和零新增均不推进。请使用时间格式一致、按游标升序且同一时间的记录不会被截断的数据源。可在数据页或匿名只读接口 `GET /api/v1/cursors` 查看进度。
- `auto_create: true` 只在目标表不存在时使用 `schema.columns` 和 `schema.primary_key` 建表。每个列定义包含 name 和 type，类型限 TEXT、INTEGER、REAL。缺少 ds、snapshot_at 时自动追加这两列，主键仍须显式包含它们和全部 dedupe_on 列。已有表只校验，试跑不建表。

#### 轮询同步

`python run.py sync --dataset demo_api --contract demo_api.json --interval 30 --rounds 3 --dry-run` 每轮拉取一次，轮间等待 30 秒。省略 rounds 时运行一轮。去掉 --dry-run 即正式暂存，可改用 --publish 发布。某轮出错后继续，全部成功返回 0，有任一轮失败返回 1。

**发布范围**　latest() 全库共享。增量批次只含本轮数据，不自动合并历史。天气等独立表或不完整的增量快照请保留 staging，避免将模型输入切换为空或不完整的报案数据。
