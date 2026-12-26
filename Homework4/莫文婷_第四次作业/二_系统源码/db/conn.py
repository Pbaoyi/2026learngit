from contextlib import closing, contextmanager
from datetime import datetime,timedelta,timezone
from pathlib import Path
import json
import os
import sqlite3
import time

ROOT=Path(__file__).resolve().parents[1]
DATABASE=ROOT/"data/crimew.db"
DS = os.environ.get("CW_DS") or "CHICAGO_OPEN"

def now():
    # US Central civil time, using the post-2007 US transition dates.
    utc=datetime.now(timezone.utc).replace(tzinfo=None)
    march=datetime(utc.year,3,1,8)
    november=datetime(utc.year,11,1,7)
    start=march+timedelta(days=(6-march.weekday())%7+7)
    end=november+timedelta(days=(6-november.weekday())%7)
    return utc-timedelta(hours=5 if start<=utc<end else 6)

def stamp(value=None):
    return (value or now()).isoformat(timespec="seconds")

def connect():
    conn=sqlite3.connect(DATABASE,timeout=5.0)
    conn.row_factory=sqlite3.Row
    conn.execute("PRAGMA cache_size=-65536")
    conn.execute("PRAGMA foreign_keys=ON")
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA busy_timeout=5000")
    return conn

@contextmanager
def session():
    with closing(connect()) as db, db:
        yield db

@contextmanager
def write(attempts=3, pause=0.2):
    """Write transaction with bounded retries on lock contention.

    BEGIN IMMEDIATE takes the write lock up front, so two writers cannot both
    start and then deadlock; the loser waits up to busy_timeout, then retries.
    """
    last=None
    for attempt in range(attempts):
        db=connect()
        try:
            db.execute("BEGIN IMMEDIATE")
            yield db
            db.commit()
            return
        except sqlite3.OperationalError as exc:
            db.rollback()
            last=exc
            message=str(exc).lower()
            if "locked" not in message and "busy" not in message:
                raise
            time.sleep(pause*(attempt+1))
        except Exception:
            db.rollback()
            raise
        finally:
            db.close()
    raise last if last else RuntimeError("写事务失败")

def latest(db):
    row=db.execute("SELECT snapshot_at FROM snapshots WHERE note='published' ORDER BY snapshot_at DESC LIMIT 1").fetchone()
    if row is None:
        raise ValueError("尚无完整快照")
    return row[0]

def cutoff(db):
    at=db.execute("SELECT max(event_at) FROM incidents WHERE snapshot_at=?",(latest(db),)).fetchone()[0]
    return datetime.fromisoformat(at).replace(hour=0,minute=0,second=0)+timedelta(days=1)

@contextmanager
def log_job(db,name):
    started=stamp()
    detail={}
    try:
        yield detail
        status="ok"
    except Exception as exc:
        db.rollback()
        detail["error"]=str(exc)
        status="failed"
        raise
    finally:
        # Multiple identical invocations within a wall-clock second share a journal entry.
        db.execute("INSERT OR REPLACE INTO job_runs VALUES(?,?,?,?,?,?)",(DS,name,started,stamp(),status,json.dumps(detail)))
        db.commit()
