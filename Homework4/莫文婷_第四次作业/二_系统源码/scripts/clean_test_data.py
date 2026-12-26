"""清理演示用的测试数据，把库恢复到原始真实快照。

只删演示数据：incidents 里 source_id 以 DEMO- 开头的行、weather_daily 里
W-DEMO- 开头的行，以及对应的接入批次、拒收记录、无内容的快照和游标。
真实数据（source_id 不是 DEMO- 的）一行都不动。
"""
import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from db.conn import DS, ROOT, latest, session  # noqa: E402


def main():
    with session() as db:
        batches = [r[0] for r in db.execute(
            "SELECT batch_id FROM import_batches WHERE source_file LIKE 'demo_%' "
            "OR dataset_id='demo_weather'")]
        snaps = [r[0] for r in db.execute(
            "SELECT DISTINCT snapshot_at FROM import_batches WHERE source_file LIKE 'demo_%' "
            "OR dataset_id='demo_weather'")]

        before = dict(
            incidents=db.execute("SELECT count(*) FROM incidents").fetchone()[0],
            batches=db.execute("SELECT count(*) FROM import_batches").fetchone()[0],
            snapshots=db.execute("SELECT count(*) FROM snapshots").fetchone()[0],
            tables=db.execute("SELECT count(*) FROM sqlite_master WHERE type='table'").fetchone()[0],
        )

        if batches:
            marks = ",".join("?" for _ in batches)
            db.execute(f"DELETE FROM import_rejects WHERE batch_id IN ({marks})", batches)
            db.execute(f"DELETE FROM import_batches WHERE batch_id IN ({marks})", batches)
        db.execute("DELETE FROM incidents WHERE source_id LIKE 'DEMO-%'")
        db.execute("DELETE FROM pull_cursors WHERE dataset_id='demo_weather'")

        if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='weather_daily'").fetchone():
            if db.execute("SELECT 1 FROM weather_daily WHERE source_id NOT LIKE 'W-DEMO-%'").fetchone():
                print("  警告: weather_daily 里有非演示数据，未删表")
            else:
                db.execute("DROP TABLE weather_daily")

        for at in snaps:
            left = (db.execute("SELECT count(*) FROM incidents WHERE snapshot_at=?", (at,)).fetchone()[0])
            if not left:
                db.execute("DELETE FROM snapshots WHERE snapshot_at=?", (at,))

        after = dict(
            incidents=db.execute("SELECT count(*) FROM incidents").fetchone()[0],
            batches=db.execute("SELECT count(*) FROM import_batches").fetchone()[0],
            snapshots=db.execute("SELECT count(*) FROM snapshots").fetchone()[0],
            tables=db.execute("SELECT count(*) FROM sqlite_master WHERE type='table'").fetchone()[0],
        )
        try:
            current = latest(db)
        except ValueError:
            current = None
    print("清理前:", before)
    print("清理后:", after)
    print(f"  删除 incidents {before['incidents'] - after['incidents']} 行")
    print("当前上线快照:", current)
    print("结论:", "已清理演示数据" if not after["batches"] else "仍有残留批次，请检查")


if __name__ == "__main__":
    main()
