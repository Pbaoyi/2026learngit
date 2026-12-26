"""生成演示用测试数据（虚构记录，不写入数据库）。

所有来源编号以 DEMO- 开头，格网取自数据库里的真实 H3 单元，
坐标、警区、警片取自对应格网，日期落在数据截止前 15 天内。
"""
import csv
import json
import random
import sqlite3
import sys
from datetime import timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from db.conn import ROOT, cutoff  # noqa: E402

OUT = ROOT / "data" / "test_samples"
HEADER = ["source_id", "event_at", "cell", "primary_type", "category",
          "beat", "district", "lat", "lon", "time_suspect"]
TYPES = [("BURGLARY", "PROPERTY"), ("THEFT", "PROPERTY"), ("ROBBERY", "VIOLENT"),
         ("ASSAULT", "VIOLENT"), ("MOTOR VEHICLE THEFT", "PROPERTY"),
         ("BATTERY", "VIOLENT"), ("CRIMINAL DAMAGE", "PROPERTY")]


def load_cells():
    db = sqlite3.connect(ROOT / "data" / "crimew.db")
    db.row_factory = sqlite3.Row
    top = db.execute("""
        SELECT r.cell, g.district, g.beat, g.lat, g.lon
        FROM shift_risk r JOIN grid_cells g ON g.ds=r.ds AND g.cell=r.cell
        WHERE r.cutoff=(SELECT max(cutoff) FROM shift_risk)
          AND r.shift_start=(SELECT min(shift_start) FROM shift_risk
                             WHERE cutoff=(SELECT max(cutoff) FROM shift_risk))
        ORDER BY r.score DESC LIMIT 80""").fetchall()
    cells, seen = [], set()
    for row in top:
        if row["district"] in seen:
            continue
        seen.add(row["district"])
        cells.append(row)
        if len(cells) == 6:
            break
    end = cutoff(db)
    db.close()
    return cells, end


def make_rows(cells, end, count, start, rng):
    rows = []
    for i in range(start, start + count):
        cell = cells[(i - start) % len(cells)]
        kind, category = TYPES[rng.randrange(len(TYPES))]
        event = (end - timedelta(days=rng.randint(1, 15))).replace(
            hour=rng.randint(0, 23), minute=rng.choice((0, 15, 30, 45)), second=0)
        rows.append({
            "source_id": f"DEMO-{i:04d}",
            "event_at": event.strftime("%Y-%m-%dT%H:%M:%S"),
            "cell": cell["cell"],
            "primary_type": kind,
            "category": category,
            "beat": cell["beat"],
            "district": cell["district"],
            "lat": f"{cell['lat']:.6f}",
            "lon": f"{cell['lon']:.6f}",
            "time_suspect": "1" if i % 9 == 0 else "0",
        })
    return rows


def write_csv(path, rows, header=HEADER):
    with path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=header, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    cells, end = load_cells()
    rng = random.Random(42)
    clean = make_rows(cells, end, 30, 1, rng)

    write_csv(OUT / "demo_clean_30.csv", clean)
    write_csv(OUT / "demo_duplicate_10.csv", clean[:10])
    write_csv(OUT / "demo_tiny_3.csv", make_rows(cells, end, 3, 5001, random.Random(7)))

    # 20 条合法 + 1 条重复 + 9 条应被拒收，用来演示 预检/拒收
    problems = [dict(row) for row in clean[:20]]
    base = dict(clean[0])
    bad = []
    def variant(**changes):
        row = dict(base)
        row.update(changes)
        return row

    bad.append(variant(source_id="DEMO-P01", lat=""))              # 必填为空
    bad.append(variant(source_id="DEMO-P02", lat="999"))           # 超出范围
    bad.append(variant(source_id="DEMO-P03", lon="abc"))           # 类型解析失败
    bad.append(variant(source_id="DEMO-P04", time_suspect="2"))    # 超出范围
    bad.append(variant(source_id=""))                              # 必填为空
    bad.append(variant(source_id="DEMO-P06", event_at=""))         # 必填为空
    bad.append(variant(source_id="DEMO-P07", cell=""))             # 必填为空
    bad.append(variant(source_id="DEMO-P08", primary_type=""))     # 必填为空
    bad.append(variant(source_id="DEMO-P09", time_suspect="1.5"))  # 类型解析失败
    dup = dict(clean[0])                                           # 与前面重复
    rows = problems + bad + [dup]
    write_csv(OUT / "demo_problems_30.csv", rows)

    weather = []
    for i in range(1, 11):
        weather.append({"id": f"W-DEMO-{i:02d}", "date": f"2026-11-{i:02d}",
                        "temp": f"{8 + (i % 5) * 1.5:.1f}"})
    write_csv(OUT / "demo_weather_10.csv", weather, ["id", "date", "temp"])

    contract = {
        "format": "csv", "encoding": "utf-8-sig", "write_to": "weather_daily",
        "auto_create": True,
        "schema": {
            "columns": [
                {"name": "source_id", "type": "TEXT"},
                {"name": "observed_at", "type": "TEXT"},
                {"name": "temp_c", "type": "REAL"},
                {"name": "ds", "type": "TEXT"},
                {"name": "snapshot_at", "type": "TEXT"},
            ],
            "primary_key": ["ds", "source_id", "snapshot_at"],
        },
        "mapping": {"source_id": "id", "observed_at": "date", "temp_c": "temp"},
        "required": ["id", "date"], "types": {"temp_c": "float"},
        "dedupe_on": ["source_id"],
    }
    (OUT / "weather_contract.json").write_text(
        json.dumps(contract, ensure_ascii=False, indent=2) + "\n", encoding="utf8")

    for path in sorted(OUT.glob("*.csv")):
        print(f"  {path.name:<26} {sum(1 for _ in path.open(encoding='utf-8-sig')) - 1:>3} 条数据")


if __name__ == "__main__":
    main()
