"""Read-only asset descriptions and live quality measurements."""
import json
import math
import os

from db import conn

DIRECTORY = conn.ROOT / "datasets"


class Catalog(list):
    """List-compatible result with diagnostics local to this read."""

    def __init__(self):
        super().__init__()
        self.warnings = []


def load():
    items = Catalog()
    seen = set()
    for path in sorted(DIRECTORY.glob("*.json")):
        try:
            item = json.loads(path.read_text(encoding="utf-8-sig"))
            if not isinstance(item, dict) or not isinstance(item.get("id"), str):
                raise ValueError("缺少资产标识")
            if not item["id"] or item["id"] in seen:
                raise ValueError("资产标识为空或重复")
            if not all(isinstance(item.get(k), list) for k in ("fields", "tables", "serves", "files", "keys")):
                raise ValueError("资产列表字段不完整")
            gates = item["quality_gates"]
            if not isinstance(gates, dict) or any(
                    type(v) not in (int, float) or not math.isfinite(v) for v in gates.values()):
                raise ValueError("质量门槛应为数值")
            lag = item["documented_lag_days"]
            if lag is not None and (type(lag) is not int or lag < 0):
                raise ValueError("滞后天数无效")
            seen.add(item["id"])
            items.append(item)
        except (OSError, ValueError, KeyError, OverflowError) as exc:
            items.warnings.append(f"{path.name}: {exc}")
    items.sort(key=lambda item: item["id"])
    return items


def _imagery():
    root = conn.ROOT / "tiles/sat"
    count = size = 0
    zooms = set()
    if root.is_dir():
        for level in root.iterdir():
            if not level.name.isdecimal() or not level.is_dir():
                continue
            for column in level.iterdir():
                if not column.is_dir():
                    continue
                with os.scandir(column) as entries:
                    for file in entries:
                        if file.name.lower().endswith(".jpg") and file.is_file():
                            size += file.stat().st_size
                            count += 1
                            zooms.add(int(level.name))
    return dict(tiles=count, bytes=size, zoom_min=min(zooms, default=None),
                zoom_max=max(zooms, default=None))


def quality(db):
    catalog = load()
    assets = {item["id"]: item for item in catalog}
    crime = assets.get("chicago_crime", {})
    lag = crime.get("documented_lag_days")
    cutoff = conn.cutoff(db).date()
    age = (conn.now().date() - cutoff).days

    rows, suspect, missing, empty, start, end = db.execute("""
        SELECT count(*), count(*) FILTER (WHERE time_suspect=1),
               count(*) FILTER (WHERE lat IS NULL OR lon IS NULL),
               count(*) FILTER (WHERE h3_r9 IS NULL OR h3_r9=''),
               min(event_at), max(event_at) FROM incidents""").fetchone()
    # Count extra copies of each ID across the entire table.
    duplicates = db.execute("""
        SELECT coalesce(sum(n-1),0) FROM (
            SELECT count(*) AS n FROM incidents GROUP BY source_id HAVING count(*)>1
        )""").fetchone()[0]
    incidents = dict(rows=rows, time_suspect_rows=suspect, time_suspect_rate=suspect / rows,
                     duplicate_source_id=duplicates, duplicate_rate=duplicates / rows,
                     null_coordinates=missing, h3_r9_empty=empty, h3_r9_empty_rate=empty / rows,
                     event_min=start, event_max=end,
                     snapshots=db.execute("SELECT count(*) FROM snapshots").fetchone()[0])
    cells, complete = db.execute("""
        SELECT count(*), count(*) FILTER (WHERE brightness IS NOT NULL
            AND greenness IS NOT NULL AND builtup IS NOT NULL) FROM grid_cells""").fetchone()
    grid = dict(cells=cells, with_rs=complete, missing_rs=cells-complete)
    n, cells, shifts, latest = db.execute("""
        SELECT count(*), count(DISTINCT cell), count(DISTINCT shift_start),
               max(cutoff) FROM shift_risk""").fetchone()
    versions = [r[0] for r in db.execute("SELECT DISTINCT model_version FROM shift_risk ORDER BY 1")]
    risk = dict(rows=n, cells=cells, shifts=shifts, cutoff=latest,
                model_version=versions[0] if len(versions) == 1 else versions)
    clusters, batches = db.execute("SELECT count(*), count(DISTINCT run_at) FROM scan_clusters").fetchone()
    derived = dict(kde_rows=db.execute("SELECT count(*) FROM cell_kde").fetchone()[0],
                   scan_clusters=clusters, scan_batches=batches,
                   alerts_by_state=dict(db.execute("SELECT state,count(*) FROM alerts GROUP BY state")))
    imagery = _imagery()
    checks = []
    freshness = dict(cutoff=cutoff.isoformat(), snapshot_age_days=age,
                     documented_lag_days=lag, status="warn")
    for asset, key, value, note in (
        ("chicago_crime", "time_suspect_rate_max", incidents["time_suspect_rate"], "时间可疑记录占比"),
        ("chicago_crime", "duplicate_rate_max", incidents["duplicate_rate"], "同一来源编号除首条外的记录占比"),
        ("chicago_crime", "null_coordinate_max", missing, "经度或纬度缺失的记录数"),
        ("chicago_crime", "snapshot_age_days_max", age, "芝加哥当地日期与数据截止日期之差"),
        ("chicago_imagery", "tile_count_min", imagery["tiles"], "离线 JPEG 瓦片数"),
    ):
        threshold = assets.get(asset, {}).get("quality_gates", {}).get(key)
        if threshold is None:
            catalog.warnings.append(f"{asset} 缺少 {key}，未执行该检查")
            continue
        name, direction = key.rsplit("_", 1)
        passed = value <= threshold if direction == "max" else value >= threshold
        status = "ok" if passed else "fail"
        if name == "snapshot_age_days":
            if passed and lag is not None and age > lag:
                status = "warn"
            freshness["status"] = status
        checks.append(dict(name=name, value=value, threshold=threshold, status=status,
                           note=note, direction=direction))
    return dict(freshness=freshness, incidents=incidents, grid=grid, risk=risk,
                imagery=imagery, derived=derived, checks=checks, warnings=catalog.warnings)
