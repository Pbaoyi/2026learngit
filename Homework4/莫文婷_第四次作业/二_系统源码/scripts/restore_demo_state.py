"""演示前一键重置：上线最优模型、重算预测、清理旧的扫描批次。

用法：python scripts/restore_demo_state.py
可重复执行。测试套件会改变上线模型，跑完测试后再执行一次即可恢复。
"""
import sys

sys.path.insert(0, ".")

from api.app import route as R  # noqa: E402
from db.conn import session  # noqa: E402
from jobs.infer import run as infer  # noqa: E402

print("=== 1. 解锁种子账号 ===")
with session() as db:
    db.execute("UPDATE users SET must_change=0")

print("=== 2. 选最优 m1a 版本并上线 ===")
status, payload = R("POST", "/api/v1/login", {}, {"name": "admin", "password": "admin123"})
assert status == 200, payload
token = payload["_cookie"].split(";")[0].split("=", 1)[1]

models = R("GET", "/api/v1/models", {}, None)[1]["items"]
candidates = [m for m in models if m["family"] == "m1a"]
best = max(candidates, key=lambda m: m["pai10"] or 0)
status, result = R("POST", f"/api/v1/models/{best['version']}/activate", {}, {"force": True}, token)
assert status == 200, result
print(f"  上线 {best['version']}（PAI@10% = {best['pai10']:.4f}）")

print("=== 3. 按新模型重算预测 ===")
print("  infer ->", infer()["model_version"])

print("=== 4. 清理旧的扫描批次（只保留最新一批） ===")
with session() as db:
    before = db.execute("SELECT count(*), count(DISTINCT run_at) FROM scan_clusters").fetchone()
    db.execute("DELETE FROM scan_clusters WHERE run_at < "
               "(SELECT max(run_at) FROM scan_clusters)")
    after = db.execute("SELECT count(*), count(DISTINCT run_at) FROM scan_clusters").fetchone()
print(f"  删除前 {before[0]} 行 / {before[1]} 批  →  删除后 {after[0]} 行 / {after[1]} 批")

print("=== 5. 最终状态 ===")
meta = R("GET", "/api/v1/meta", {}, None)[1]
print(f"  meta.model_version = {meta['model_version']}")
print(f"  meta.active_model  = {meta['active_model']}")
print(f"  数据截止 {meta['cutoff']} ｜ 滞后 {meta['lag_days']} 天")
with session() as db:
    active = db.execute("SELECT version FROM model_registry WHERE active=1").fetchone()[0]
    stamped = [r[0] for r in db.execute("SELECT DISTINCT model_version FROM shift_risk")]
    tables = db.execute("SELECT count(*) FROM sqlite_master WHERE type='table'").fetchone()[0]
    states = db.execute("SELECT state,count(*) FROM alerts GROUP BY state").fetchall()
print(f"  注册表 active = {active}")
print(f"  shift_risk 版本 = {stamped}")
print(f"  表数量 = {tables}")
print(f"  工单状态 = {[(s, c) for s, c in states]}")

deploy = R("GET", "/api/v1/deploy", {}, None)[1]
m = deploy["methods"]
print(f"  布防 12 人 800 米：rank={m['rank']['covered']:.4f} "
      f"greedy={m['greedy']['covered']:.4f} "
      f"提升={deploy['improvement']['greedy_vs_rank_pct']:.2f}%")

scan = R("GET", "/api/v1/scan", {}, None)[1]
print(f"  时空扫描：{len(scan['items'])} 个簇，run_at={scan['run_at']}")

consistent = active == meta["model_version"] == meta["active_model"] and stamped == [active]
print("\n一致性检查:", "通过" if consistent else "不一致")
sys.exit(0 if consistent else 1)
