# 测试数据（演示用，全部为编造记录）

> 这些记录是**虚构的**，仅用于演示「导入新数据」流程，不能当作真实警情解读。
> 所有来源编号以 `DEMO-` 开头，不会与真实报案（961,587 条）冲突。
> 格网编号、坐标、警区、警片取自数据库里真实的 H3 单元，因此落库后能直接落在
> 地图和风险预测的同一套格子上；日期落在数据截止日（2026-11-22）前 15 天内。

## 文件清单与预检预期值

预检（dry-run）不写库，下面的数字是选定文件后的预期结果：

| 文件 | 行数 | 读入 | 写入 | 重复 | 拒收 | 用途 |
|---|---:|---:|---:|---:|---:|---|
| `demo_clean_30.csv` | 30 | 30 | 30 | 0 | 0 | 正常导入演示 |
| `demo_problems_30.csv` | 30 | 30 | 20 | 1 | 9 | 演示校验与拒收 |
| `demo_duplicate_10.csv` | 10 | 10 | 0 | 10 | 0 | 演示“重复”（见说明） |
| `demo_tiny_3.csv` | 3 | 3 | 3 | 0 | 0 | 最快的试跑 |
| `demo_weather_10.csv` + `weather_contract.json` | 10 | 10 | 10 | 0 | 0 | 新结构数据集（命令行） |

**关于“重复”**：去重键是 `(ds, source_id, snapshot_at)`。默认每次导入的快照时间是“现在”，
所以重新导同一份文件会**新开一个快照、全部算新增**。要看到“重复 10、写入 0”，
需要把预检/导入时的「快照时间」填成与第一次导入**完全相同**的值
（第一次导入成功后，页面摘要里会显示 `快照 2026-…`，把它抄下来填进去）。

## 演示步骤（网页，管理员）

1. 打开 <http://127.0.0.1:8000/data.html>，用管理员账号登录（`admin` / `admin123`）。
2. 找到「导入新数据」：数据集选「芝加哥报案记录 · chicago_crime (csv)」。
3. 文件选 `demo_problems_30.csv` → 点「预检」。
   应看到：**读入 30 ｜ 预计写入 20 ｜ 重复 1 ｜ 拒收 9**，下方「拒收明细」列出 9 条原因
   （必填列为空、超出范围、无法解析为数值等）。
4. 点「导入为暂存」。页面显示 `状态 staging`，下方「最近接入」多出一条记录。
   **不要点「发布」**——这是只含几十行的测试快照，若发布，模型、地图、看板的“最新数据”就会被它顶掉。
5. （可选）再演示一次重复：选 `demo_duplicate_10.csv`，在「快照时间」里填入第 4 步显示的那个时间，
   再点「预检」，应看到 **读入 10 ｜ 预计写入 0 ｜ 重复 10**。
6. 演示结束，在命令行清掉演示数据：

   ```bash
   python scripts/clean_test_data.py
   ```

   它只删 `source_id` 以 `DEMO-` 开头的行及其批次/拒收/快照，真实数据一行不动。

## 新结构数据集（命令行，自动建表）

```bash
python run.py import --dataset demo_weather \
  --file data/test_samples/demo_weather_10.csv \
  --contract data/test_samples/weather_contract.json --dry-run

python run.py import --dataset demo_weather \
  --file data/test_samples/demo_weather_10.csv \
  --contract data/test_samples/weather_contract.json
```

第二条会**自动创建 `weather_daily` 表**（主键 `ds, source_id, snapshot_at`）并写入 10 行，
列为 `source_id / observed_at / temp_c / ds / snapshot_at`。清理脚本会删除这些行，
表空了以后会一并删除这张演示表。

## 说明

- 重新生成这些文件：`python scripts/make_test_data.py`（固定随机种子 42，可复现）。
- 若库里还留着上次演示的 `DEMO-` 行，预检的“写入/重复”数字会与上表不同——先跑清理脚本再演示。
- 全量 `demo_clean_30.csv` 也能用真实报案同款 CSV 表头，时间、格网、警区都对得上，
  只是数量只有 30 条，**绝不能发布**（页面发布接口会以 409 拒绝，除非强制）。
