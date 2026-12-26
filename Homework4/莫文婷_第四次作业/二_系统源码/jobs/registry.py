"""Retention for the forecast model registry and activation history."""

from db.conn import DS, session


def prune(apply=False):
    with session() as db:
        db.execute("BEGIN IMMEDIATE" if apply else "BEGIN")
        versions = db.execute("""
            SELECT version, active, row_number() OVER (
                PARTITION BY family ORDER BY active DESC, created_at DESC, rowid DESC
            ) AS family_rank
            FROM model_registry WHERE ds=? ORDER BY created_at DESC, rowid DESC
            """, (DS,)).fetchall()
        retained = {r["version"] for r in versions if r["family_rank"] <= 3}
        removed = [r["version"] for r in versions if r["version"] not in retained]
        active = next((r["version"] for r in versions if r["active"]), None)
        history = db.execute("""
            SELECT seq, version FROM model_activations WHERE ds=? ORDER BY seq DESC
            """, (DS,)).fetchall()
        latest = {}
        discarded = []
        for row in history:
            version = row["version"]
            if version in retained and version not in latest:
                latest[version] = row["seq"]
            else:
                discarded.append((DS, row["seq"]))
        next_active = active or next(iter(latest), versions[0]["version"] if versions else None)

        print("registry-prune", "执行" if apply else "dry-run", f"ds={DS}", flush=True)
        print(f"将删除版本 {len(removed)} 个：{', '.join(removed) or '无'}", flush=True)
        print(f"上线记录将删除 {len(discarded)} 条，{len(history)} → {len(latest)}", flush=True)
        print(f"清理后上线版本：{next_active or '无'}", flush=True)
        if not apply:
            return
        db.executemany("DELETE FROM model_activations WHERE ds=? AND seq=?", discarded)
        db.executemany("DELETE FROM model_registry WHERE ds=? AND version=? AND active=0",
                       ((DS, version) for version in removed))
        if next_active and not active:
            db.execute("UPDATE model_registry SET active=1 WHERE ds=? AND version=?",
                       (DS, next_active))
    print("registry-prune 已提交", flush=True)
