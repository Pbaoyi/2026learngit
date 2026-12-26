"""Single-process scheduler: daily pipeline at 05:00 plus a periodic queue check."""
from datetime import timedelta
import json
import time
import traceback

from db.conn import DS, now, session, stamp

PIPELINE = ("ingest", "grid", "rs_features", "infer", "alerts", "evaluate")
RETRIES = 3          # three retries on top of the first attempt
QUEUE_EVERY = 5      # minutes between queue checks
HEARTBEAT_SECONDS = 60


def _record(db, detail):
    db.execute("INSERT OR REPLACE INTO job_runs VALUES(?,?,?,?,?,?)",
               (DS, "scheduler", detail["last_tick"], stamp(), detail["status"],
                json.dumps(detail, ensure_ascii=False)))
    db.commit()


def _run_one(name):
    import importlib
    module = importlib.import_module("jobs." + name)
    for attempt in range(RETRIES + 1):
        try:
            return {"job": name, "ok": True, "result": module.run()}
        except Exception as exc:  # noqa: BLE001
            if attempt == RETRIES:
                return {"job": name, "ok": False, "error": str(exc),
                        "attempts": attempt + 1,
                        "trace": traceback.format_exc(limit=2)}
            time.sleep(2 ** (attempt + 1))


def _run_pipeline(steps=PIPELINE):
    """Run the chain in order and stop at the first failure."""
    results = []
    for name in steps:
        outcome = _run_one(name)
        results.append(outcome)
        if not outcome["ok"]:
            results.append({"job": "__halted__", "ok": False, "at": name,
                            "note": "上游失败，后续步骤未执行"})
            break
    return results


def _next_run(current):
    target = current.replace(hour=5, minute=0, second=0, microsecond=0)
    return target if current < target else target + timedelta(days=1)


def _pending(db):
    """True when the latest inference batch is missing or incomplete."""
    rows = db.execute("SELECT count(*) FROM shift_risk WHERE ds=? AND cutoff=("
                      "SELECT max(cutoff) FROM shift_risk WHERE ds=?)", (DS, DS)).fetchone()[0]
    cells = db.execute("SELECT count(*) FROM grid_cells WHERE ds=?", (DS,)).fetchone()[0]
    return rows < cells * 24, rows


def tick(state, current=None):
    """One scheduler pass. Returns the detail dict that is journalled."""
    current = current or now()
    detail = {"last_tick": stamp(current), "status": "ok", "failures": [],
              "next_run": _next_run(current).isoformat(timespec="seconds"),
              "next_daily": "05:00", "tick": state["tick"]}
    due = state["last_daily"] != current.date() and (current.hour, current.minute) >= (5, 0)
    if due:
        detail["daily"] = _run_pipeline()
        detail["failures"] = [r["job"] for r in detail["daily"] if not r["ok"]]
        if not detail["failures"]:
            state["last_daily"] = current.date()
    else:
        with session() as db:
            incomplete, rows = _pending(db)
            detail["pending_rows"] = rows
        # A partially written batch also counts as incomplete, not as done.
        if incomplete and current - state["last_queue"] >= timedelta(minutes=QUEUE_EVERY):
            detail["queue"] = _run_pipeline(("infer", "alerts"))
            detail["failures"] = [r["job"] for r in detail["queue"] if not r["ok"]]
            state["last_queue"] = current
    detail["status"] = "failed" if detail["failures"] else "ok"
    return detail


def run(interval=HEARTBEAT_SECONDS):
    print("daemon: 每日 05:00 全链路，每 5 分钟检查队列。Ctrl+C 停止。", flush=True)
    state = {"tick": 0, "last_daily": None, "last_queue": now() - timedelta(minutes=QUEUE_EVERY)}
    while True:
        state["tick"] += 1
        try:
            detail = tick(state)
        except Exception as exc:  # noqa: BLE001
            detail = {"last_tick": stamp(), "status": "failed", "failures": [],
                      "next_run": _next_run(now()).isoformat(timespec="seconds"),
                      "tick": state["tick"], "error": str(exc)}
        with session() as db:
            _record(db, detail)
        if state["tick"] % 5 == 0 or detail["status"] != "ok":
            print("daemon", detail["status"], detail["last_tick"],
                  detail.get("failures"), flush=True)
        time.sleep(interval)
