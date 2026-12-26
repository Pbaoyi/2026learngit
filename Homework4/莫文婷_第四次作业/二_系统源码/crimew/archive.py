"""Full Chicago exports and the first observed appearance of each source ID."""
from collections import Counter
import csv
from datetime import date, datetime, timedelta, timezone
import gzip
import json
from pathlib import Path

from .delay import ArchiveCurve, MIN_ARCHIVE_DAYS, mature_end
from .visibility import CHICAGO


def record_snapshot(db, path, snapshot_at, report):
    """Commit the full CSV and first-seen index together, in capture order."""
    if snapshot_at.tzinfo is None:
        raise ValueError("snapshot_at needs an offset")
    stamp = snapshot_at.astimezone(timezone.utc).isoformat()
    db.executescript("""
        CREATE TABLE IF NOT EXISTS snapshots (
          snapshot_at TEXT PRIMARY KEY, report TEXT NOT NULL, csv_gzip BLOB NOT NULL);
        CREATE TABLE IF NOT EXISTS first_seen (
          source_id TEXT PRIMARY KEY, event_day TEXT NOT NULL, snapshot_at TEXT NOT NULL);
        CREATE INDEX IF NOT EXISTS first_seen_day ON first_seen(event_day);
    """)
    with db:
        db.execute("BEGIN IMMEDIATE")
        last = db.execute("SELECT max(snapshot_at) FROM snapshots").fetchone()[0]
        if last and stamp <= last:
            raise ValueError("snapshot_at must advance")
        with Path(path).open(encoding="utf-8-sig", newline="") as fh:
            rows = csv.DictReader(fh)
            if not {"id","date"} <= set(rows.fieldnames or []):
                raise ValueError("missing snapshot columns")
            db.executemany("INSERT OR IGNORE INTO first_seen VALUES (?,?,?)",
                           ((r["id"], r["date"][:10], stamp) for r in rows))
            if rows.line_num < 2:
                raise ValueError("empty snapshot")
        payload = gzip.compress(Path(path).read_bytes(), compresslevel=1)
        db.execute("INSERT INTO snapshots VALUES (?,?,?)", (stamp,json.dumps(report),payload))


def archive_curve(db, cutoff):
    if cutoff.tzinfo is None:
        raise ValueError("cutoff needs an offset")
    if not db.execute("SELECT 1 FROM sqlite_master WHERE name='snapshots'").fetchone():
        return None
    limit = cutoff.astimezone(timezone.utc).isoformat()
    days = {datetime.fromisoformat(r[0]).astimezone(CHICAGO).date() for r in
            db.execute("SELECT snapshot_at FROM snapshots WHERE snapshot_at < ?", (limit,))}
    if not days or (cutoff.astimezone(CHICAGO).date() - max(days)).days > 1:
        return None
    first = max(days)
    while first - timedelta(days=1) in days:
        first -= timedelta(days=1)
    if (max(days) - first).days + 1 < MIN_ARCHIVE_DAYS:
        return None
    # Seed-day stock is left censored. Only mature event cohorts enter the denominator.
    hist = Counter()
    for day, stamp in db.execute("""SELECT event_day,snapshot_at FROM first_seen
            WHERE event_day>? AND event_day<? AND snapshot_at<?""",
            (first.isoformat(), mature_end(cutoff).isoformat(), limit)):
        age = (datetime.fromisoformat(stamp).astimezone(CHICAGO).date() - date.fromisoformat(day)).days
        if age >= 0:
            hist[age] += 1
    if not hist:
        return None
    total, running = sum(hist.values()), 0
    ages, cdf = sorted(hist), []
    for age in ages:
        running += hist[age]
        cdf.append(running / total)
    return ArchiveCurve(tuple(ages), tuple(cdf), cutoff)
