"""In-process HTTP routing shared by the local server and acceptance tests."""
from datetime import datetime, timedelta
from pathlib import Path
import json
import sqlite3
import csv
import io
import re
import statistics
from functools import lru_cache

from api.live import forecast_info, cursor
from db.auth import (AuthError, change_password, current_user, login, logout,
                     notify, owner_user, require)
from db.conn import DS, ROOT, cutoff, latest, now, stamp, session
from jobs import catalog
from jobs.alerts import Conflict, edit, evaluate, get, may_operate

READ_ROLES = None          # anonymous read access
WRITE_ROLES = ("dispatcher", "admin")


def records(cursor_):
    rows = []
    for row in cursor_:
        item = dict(row)
        for key in ("reason", "detail", "risk_ref", "payload", "metrics", "pit", "rs_coef"):
            if key in item and isinstance(item[key], str):
                try:
                    item[key] = json.loads(item[key])
                except ValueError:
                    pass
        rows.append(item)
    return rows


def _validate_shift_start(value):
    try:
        if datetime.fromisoformat(value).isoformat(timespec="seconds") == value:
            return
    except (TypeError, ValueError):
        pass
    raise ValueError("班次时间格式应为 YYYY-MM-DDTHH:MM:SS")


def risk(db, q):
    origin = q.get("cutoff") or forecast_info(db).get("cutoff") or stamp(cutoff(db))
    at = q.get("shift_start") or origin
    args = [DS, origin, at]
    expr = ("(json_extract(r.reason,'$.static')+json_extract(r.reason,'$.shift'))"
            if q.get("model") == "baseline" else "r.score")
    sql = f"""WITH ranked AS (
        SELECT r.*,g.district,g.beat,g.brightness,g.greenness,g.builtup,
               k.density,{expr} AS shown,
               row_number() OVER(ORDER BY {expr} DESC,r.cell) AS rank,
               count(*) OVER() AS n,max({expr}) OVER() AS max_score
        FROM shift_risk r JOIN grid_cells g USING(ds,cell)
        LEFT JOIN cell_kde k ON k.ds=r.ds AND k.cutoff=r.cutoff AND k.cell=r.cell
        WHERE r.ds=? AND r.cutoff=? AND r.shift_start=?)
        SELECT *,CASE WHEN (rank-1)*100<n THEN 1 WHEN (rank-1)*100<5*n THEN 2
        WHEN (rank-1)*100<20*n THEN 3 ELSE 0 END AS level,
        CASE WHEN max_score>0 THEN round(2200.0*shown/max_score,1) ELSE 0.0 END AS height_m,
        round(shown,6) AS score
        FROM ranked"""
    if q.get("cell"):
        sql += " WHERE cell=?"
        args.append(q["cell"])
    args.append(max(1, min(2000, int(q.get("limit", 12)))))
    return records(db.execute(sql + " ORDER BY rank LIMIT ?", args))


def active_model(db):
    row = db.execute("SELECT version FROM model_registry WHERE ds=? AND active=1", (DS,)).fetchone()
    return row["version"] if row else None


def metadata(db):
    observed = cutoff(db)
    job = forecast_info(db)
    return {"ds": DS, "data_through": observed.date().isoformat(),
            "cutoff": job.get("cutoff", stamp(observed)),
            "snapshot_at": latest(db), "lag_days": (now().date() - observed.date()).days,
            "nowcast": "unavailable",
            "rs_available": (ROOT / "data/processed/rs_cells.csv").is_file(),
            "imagery_available": next((ROOT / "tiles/sat").glob("*/*/*.jpg"), None) is not None,
            "timezone": "America/Chicago", "demo": bool(job.get("demo")),
            "model_version": job.get("model_version") or active_model(db),
            "active_model": active_model(db),
            "revision": ".".join(map(str, cursor(db)))}


@lru_cache(maxsize=1)
def hotspots():
    path = ROOT / "outputs/maps/hotspots_all.geojson"
    features = json.loads(path.read_bytes())["features"]
    return {p["h3"]: p["z"] for feature in features if (p := feature["properties"])["z"] > 2.58}


def cell_detail(db, cell, q):
    g = db.execute("SELECT cell,lat,lon,beat,district,area_m2,brightness,greenness,builtup "
                   "FROM grid_cells WHERE ds=? AND cell=?", (DS, cell)).fetchone()
    if g is None:
        raise KeyError("未知格子")
    origin = cutoff(db)
    first = origin - timedelta(days=28)
    where = " FROM incidents WHERE ds=? AND h3_r8=? AND snapshot_at=? AND event_at>=? AND event_at<?"
    args = (DS, cell, latest(db), stamp(first), stamp(origin))
    counts = dict(db.execute("SELECT substr(event_at,1,10),count(*)" + where + " GROUP BY 1", args))
    trend = []
    for j in range(28):
        day = (first + timedelta(days=j)).date().isoformat()
        trend.append({"day": day, "count": counts.get(day, 0)})
    kde = db.execute("SELECT density FROM cell_kde WHERE ds=? AND cell=? ORDER BY cutoff DESC LIMIT 1",
                     (DS, cell)).fetchone()
    return {**dict(g), "trend": trend,
            "categories": dict(db.execute("SELECT category,count(*)" + where + " GROUP BY 1", args)),
            "density": kde["density"] if kde else None,
            "risk": next(iter(risk(db, {**q, "cell": cell})), None),
            "alerts": records(db.execute(
                "SELECT * FROM alerts WHERE ds=? AND cell=? ORDER BY rowid DESC", (DS, cell)))}


def basemap(db, q):
    risks = {r["cell"]: r for r in risk(db, {**q, "limit": 2000})}
    if not risks:
        raise KeyError("未找到该预测起点和班次")
    active = {r["cell"]: r["id"] for r in db.execute(
        "SELECT cell,id FROM alerts WHERE ds=? AND state NOT IN ('DISMISSED','EXPIRED','CLOSED') "
        "ORDER BY level,due_at DESC", (DS,))}
    features = []
    for g in db.execute("SELECT * FROM grid_cells WHERE ds=? ORDER BY cell", (DS,)):
        cell = g["cell"]
        if cell not in risks:
            continue
        r = risks[cell]
        props = {k: r[k] for k in ("score", "level", "height_m", "lower", "upper",
                                   "cutoff", "shift_start", "rank")}
        props.update(cell=cell, lon=g["lon"], lat=g["lat"], kind="grid",
                     brightness=g["brightness"], greenness=g["greenness"],
                     builtup=g["builtup"], density=r["density"])
        geometry = json.loads(g["boundary"])
        features.append({"type": "Feature",
                         "properties": {**props, "beat": g["beat"], "district": g["district"]},
                         "geometry": geometry})
        if cell in hotspots():
            features.append({"type": "Feature",
                             "properties": {**props, "kind": "hotspot", "z": hotspots()[cell]},
                             "geometry": geometry})
        if cell in active:
            features.append({"type": "Feature",
                             "properties": {**props, "kind": "alert", "alert_id": active[cell]},
                             "geometry": {"type": "Point", "coordinates": [g["lon"], g["lat"]]}})
    first = next(iter(risks.values()))
    return {"type": "FeatureCollection", "features": features,
            "meta": {**metadata(db), **{k: first[k] for k in ("cutoff", "shift_start", "max_score")}}}


def model_rows(db):
    rows = records(db.execute("SELECT * FROM model_registry WHERE ds=? "
                              "ORDER BY created_at DESC, version", (DS,)))
    for row in rows:
        m = row.get("metrics") or {}
        row["pai10"] = m.get("pai10")
        row["coverage80"] = m.get("coverage0.8")
        row["pit_max_pp"] = m.get("pit_max_pp")
    return rows


def _retry_locked(fn, attempts=3):
    """Retry a write that lost the race for the SQLite write lock."""
    for attempt in range(attempts):
        try:
            return fn()
        except sqlite3.OperationalError as exc:
            if "locked" not in str(exc).lower() or attempt == attempts - 1:
                raise
            import time
            time.sleep(0.2 * (attempt + 1))


def activate(db, version, force, actor=None):
    target = db.execute("SELECT * FROM model_registry WHERE ds=? AND version=?", (DS, version)).fetchone()
    if target is None:
        raise KeyError("模型版本不存在")
    current = db.execute("SELECT * FROM model_registry WHERE ds=? AND active=1", (DS,)).fetchone()
    mine = (json.loads(target["metrics"]) or {}).get("pai10")
    theirs = (json.loads(current["metrics"]) or {}).get("pai10") if current else None
    if (current and current["version"] != version and mine is not None and theirs is not None
            and mine < theirs and not force):
        raise Conflict(f"候选版本 PAI@10%={mine:.4f} 低于当前上线 {theirs:.4f}；如确需上线请传 force=true")
    db.execute("UPDATE model_registry SET active=0 WHERE ds=?", (DS,))
    db.execute("UPDATE model_registry SET active=1 WHERE ds=? AND version=?", (DS, version))
    seq = db.execute("SELECT COALESCE(max(seq),0)+1 FROM model_activations WHERE ds=?",
                     (DS,)).fetchone()[0]
    db.execute("INSERT INTO model_activations VALUES(?,?,?,?,?)",
               (DS, seq, version, stamp(), actor))
    return {"activated": version, "previous": current["version"] if current else None,
            "pai10": mine, "previous_pai10": theirs}


def rollback(db, actor=None):
    """Roll back to the version that was active immediately before the current one."""
    target = db.execute("""
        SELECT a.version FROM model_activations a
        JOIN model_registry m USING(ds,version)
        WHERE a.ds=? AND m.active=0 ORDER BY a.seq DESC LIMIT 1
        """, (DS,)).fetchone()
    if target is None:
        raise Conflict("没有可回滚的其他已上线版本")
    return activate(db, target["version"], True, actor)


def kpi(db):
    rows = records(db.execute("SELECT state,count(*) AS n,min(due_at) AS due FROM alerts "
                              "WHERE ds=? GROUP BY state", (DS,)))
    by_state = {r["state"]: r["n"] for r in rows}
    today = now().date().isoformat()
    triggered_today = db.execute("SELECT count(*) FROM alert_events WHERE ds=? AND action='TRIGGER' "
                                 "AND substr(at,1,10)=?", (DS, today)).fetchone()[0]
    overdue = db.execute("SELECT count(*) FROM alerts WHERE ds=? AND state IN "
                         "('TRIGGERED','ASSIGNED','ACKNOWLEDGED') AND due_at<?",
                         (DS, stamp())).fetchone()[0]
    spans = [r[0] for r in db.execute("""
        SELECT (julianday(a.at)-julianday(t.at))*1440.0 FROM alerts al
        JOIN alert_events t ON t.ds=al.ds AND t.alert_id=al.id AND t.action='TRIGGER'
        JOIN alert_events a ON a.ds=al.ds AND a.alert_id=al.id AND a.action='ACKNOWLEDGE'
        WHERE al.ds=?""", (DS,))]
    # True median: average the two middle values for an even sample.
    median = round(statistics.median(spans), 1) if spans else None
    return {"new_today": triggered_today, "pending": sum(
        by_state.get(k, 0) for k in ("TRIGGERED", "ASSIGNED", "ACKNOWLEDGED", "ARRIVED")),
        "overdue": overdue, "median_response_minutes": median,
        "response_samples": len(spans), "by_state": by_state}


def audit(db, q):
    source = """ FROM alert_events e JOIN alerts a ON a.ds=e.ds AND a.id=e.alert_id
        WHERE e.ds=?"""
    args = [DS]
    for field, column in (("from", "e.at>="), ("to", "e.at<="), ("actor", "e.actor="),
                          ("action", "e.action=")):
        if q.get(field):
            source += " AND " + column + "?"
            args.append(q[field])
    include_merged = (q.get("action") == "MERGED" or
                      str(q.get("include_merged", "")).lower() in ("1", "true"))
    merged_count = db.execute("SELECT count(*)" + source + " AND e.action='MERGED'", args).fetchone()[0]
    if not include_merged:
        source += " AND e.action<>'MERGED'"
    limit = 500
    items = records(db.execute("SELECT e.*,a.cell" + source + " ORDER BY e.at DESC LIMIT ?",
                               [*args, limit]))
    return {"items": items, "merged_count": merged_count, "limit": limit}


def _upload(q, body):
    from jobs import importer
    if not body.get("_upload"):
        raise ValueError("缺少上传文件")
    path = Path(body["_upload"])
    if not path.is_file():
        raise ValueError("上传文件已失效")
    limit = q.get("limit")
    if limit is not None:
        if not re.fullmatch(r"[0-9]+", str(limit)) or not 0 < int(limit) <= 2**63-1:
            raise ValueError("limit 必须为正整数")
        limit = int(limit)
    result = importer.run(q.get("dataset") or "chicago_crime", path,
                          snapshot_at=q.get("snapshot_at") or None, limit=limit,
                          dry_run=str(q.get("dry_run")).lower() in ("1", "true"),
                          publish=str(q.get("publish")).lower() in ("1", "true"),
                          url="")  # Uploads must use the provided file even for URL-backed contracts.
    return 200, dict(result, source_file=q.get("name") or path.name)


def _publish_batch(db, body):
    from jobs.importer import _identifier
    batch_id = body.get("batch_id")
    if not isinstance(batch_id, str) or not batch_id.strip():
        raise ValueError("请提供 batch_id")
    force = body.get("force") is True
    # Hold the writer lock from the comparison through publication.
    db.execute("BEGIN IMMEDIATE")
    batch = db.execute("""SELECT dataset_id,snapshot_at,detail,rows_imported FROM import_batches
                          WHERE batch_id=? AND ds=?""", (batch_id, DS)).fetchone()
    if not batch:
        return 404, {"message": "批次不存在"}
    name = (json.loads(batch["detail"] or "{}") or {}).get("write_to")
    if not name:
        raise ValueError("该批次缺少写入表信息")
    table = _identifier(name)
    version = batch["snapshot_at"]
    snapshot = db.execute("SELECT note FROM snapshots WHERE snapshot_at=?", (version,)).fetchone()
    if not snapshot:
        return 404, {"message": "快照不存在"}
    result = dict(batch_id=batch_id, snapshot_at=version, note="published")
    if snapshot["note"] == "published":
        return 200, dict(result, already=True)
    if snapshot["note"] != "staging" or not batch["rows_imported"]:
        raise ValueError("只能发布有新增数据的暂存批次")

    def count(at):
        return db.execute(f"SELECT count(*) FROM {table} WHERE ds=? AND snapshot_at=?",
                          (DS, at)).fetchone()[0]

    target = count(version)
    if not target:
        raise ValueError("目标快照没有数据")
    try:
        previous = latest(db)
    except ValueError:
        previous = None
    if previous is not None and not force:
        current = count(previous)
        if target < current:
            return 409, {"message": f"该快照有 {target} 行，少于当前上线快照的 {current} 行，"
                                    "可能是增量或不完整数据；确认发布请加 force=true"}
    db.execute("UPDATE snapshots SET note='published' WHERE snapshot_at=?", (version,))
    return 200, dict(result, rows=target, forced=force)


def _discard_batch(db, body):
    """撤销一条暂存接入：删掉它所在快照的数据、批次、拒收并移除快照。已发布的不许删。"""
    from jobs.importer import _identifier
    batch_id = body.get("batch_id")
    if not isinstance(batch_id, str) or not batch_id.strip():
        raise ValueError("请提供 batch_id")
    db.execute("BEGIN IMMEDIATE")
    batch = db.execute("SELECT snapshot_at, detail FROM import_batches "
                       "WHERE batch_id=? AND ds=?", (batch_id, DS)).fetchone()
    if not batch:
        return 404, {"message": "批次不存在"}
    version = batch["snapshot_at"]
    snapshot = db.execute("SELECT note FROM snapshots WHERE snapshot_at=?", (version,)).fetchone()
    if snapshot is None:
        return 404, {"message": "快照不存在"}
    if snapshot["note"] == "published":
        return 409, {"message": "已发布的快照不能删除；只有暂存（staging）的接入可以撤销"}
    if snapshot["note"] != "staging":
        return 409, {"message": "该快照正在加载，暂时不能删除"}
    name = (json.loads(batch["detail"] or "{}") or {}).get("write_to")
    if not name:
        raise ValueError("该批次缺少写入表信息")
    table = _identifier(name)
    siblings = db.execute("SELECT batch_id, detail FROM import_batches "
                          "WHERE snapshot_at=? AND ds=?", (version, DS)).fetchall()
    targets = {json.loads(row["detail"] or "{}").get("write_to") for row in siblings}
    if targets != {name}:
        raise ValueError("该快照含写入不同表的批次，无法安全删除")
    ids = [row["batch_id"] for row in siblings]
    marks = ",".join("?" for _ in ids)
    removed = db.execute(f"DELETE FROM {table} WHERE ds=? AND snapshot_at=?",
                         (DS, version)).rowcount
    db.execute(f"DELETE FROM import_rejects WHERE batch_id IN ({marks})", ids)
    db.execute(f"DELETE FROM import_batches WHERE batch_id IN ({marks})", ids)
    db.execute("DELETE FROM snapshots WHERE snapshot_at=?", (version,))
    return 200, {"snapshot_at": version, "removed_batches": len(ids), "removed_rows": removed}


def route(method: str, path: str, query: dict, body: dict | None, token: str | None = None):
    q = query or {}
    body = body or {}
    try:
        if path in ("/api/v1/imports", "/api/v1/cursors", "/api/v1/ask") and method != "GET":
            raise KeyError("路由不存在")
        if method == "GET" and path.startswith("/tiles/sat/"):
            if not re.fullmatch(r"/tiles/sat/[0-9]{1,2}/[0-9]{1,6}/[0-9]{1,6}\.jpg", path):
                raise KeyError("瓦片不存在")
            file = ROOT / path.lstrip("/")
            if not file.is_file() or file.stat().st_size == 0:
                raise KeyError("本地影像瓦片缺失")
            return 200, {"_file": str(file)}
        if method == "GET" and path == "/map-sw.js":
            return 200, {"_file": str(ROOT / "web/map-sw.js")}
        if method == "GET" and (path in ("/", "/map.html", "/login.html", "/board.html",
                                         "/models.html", "/audit.html", "/password.html",
                                         "/compare.html", "/analysis.html", "/data.html", "/ask.html")
                                or path.startswith("/web/")):
            web = (ROOT / "web").resolve()
            if path == "/":
                name = "index.html"
            elif path.startswith("/web/"):
                name = path[len("/web/"):]
            else:
                name = path[1:]
            file = (web / name).resolve()
            if web not in file.parents or not file.is_file():
                raise KeyError("文件不存在")
            return 200, {"_file": str(file)}
        if method == "GET" and "shift_start" in q and path in (
                "/api/v1/deploy", "/api/v1/risk", "/tiles/basemap.geojson"):
            _validate_shift_start(q["shift_start"])
        if method == "GET" and path == "/api/v1/deploy":
            from jobs.deploy import run
            return 200, run(q.get("units", 12), q.get("radius", 800),
                            shift_start=q.get("shift_start"))
        with session() as db:
            user = current_user(db, token)
            if method == "POST" and path == "/api/v1/login":
                new_token, account = login(db, str(body.get("name", "")), str(body.get("password", "")))
                return 200, {"_cookie": f"sid={new_token}; HttpOnly; SameSite=Lax; Path=/; Max-Age=43200",
                             "user": {k: account[k] for k in ("name", "role", "must_change")}}
            if method == "POST" and path == "/api/v1/logout":
                logout(db, token)
                return 200, {"_cookie": "sid=; Path=/; Max-Age=0", "ok": True}
            if method == "GET" and path == "/api/v1/me":
                if user is None:
                    return 200, {"user": None}
                return 200, {"user": {k: user[k] for k in ("id", "name", "role", "must_change")}}
            if method == "POST" and path == "/api/v1/password":
                # Any signed-in account must be able to rotate its own password,
                # otherwise an analyst with must_change=1 is locked out entirely.
                require(user)
                change_password(db, user, str(body.get("old", "")), str(body.get("new", "")),
                                str(body.get("confirm", "")))
                return 200, {"ok": True, **{"user": {"name": user["name"], "role": user["role"],
                                                     "must_change": 0}}}
            # A rotating initial password must be changed before any other write.
            if (user and user["must_change"] and method == "POST"
                    and path not in ("/api/v1/password", "/api/v1/logout")):
                raise AuthError(403, "请先修改初始密码")
            if path in ("/api/v1/import/upload", "/api/v1/import/publish",
                        "/api/v1/import/discard"):
                if method != "POST":
                    raise KeyError("路由不存在")
                require(user, "admin")
                if path == "/api/v1/import/upload":
                    return _upload(q, body)
                if path == "/api/v1/import/publish":
                    return _publish_batch(db, body)
                return _discard_batch(db, body)
            if path == "/api/v1/scan":
                if method == "GET":
                    from jobs.scan import latest_clusters
                    db.execute("BEGIN")
                    return 200, latest_clusters(db)
                if method == "POST":
                    from jobs.scan import run
                    require(user, "admin")
                    return 200, run(weeks=body.get("weeks", 12), sims=body.get("sims", 99),
                                    seed=body.get("seed", 42))
            if method == "GET":
                if path == "/api/v1/ask":
                    from jobs.ask import answer
                    question = q.get("q")
                    if not question or not question.strip():
                        return 400, {"message": "请提供问题 q"}
                    db.execute("BEGIN")
                    return 200, answer(db, question)
                if path == "/api/v1/cursors":
                    return 200, {"items": records(db.execute("""
                        SELECT ds,dataset_id,cursor_field,cursor_value,updated_at
                        FROM pull_cursors ORDER BY updated_at DESC,ds,dataset_id"""))}
                if path == "/api/v1/imports":
                    if "batch" not in q:
                        return 200, {"items": records(db.execute("""
                            SELECT b.batch_id,b.dataset_id,b.snapshot_at,b.rows_read,b.rows_imported,
                                   b.rows_duplicate,b.rows_rejected,b.status,b.started_at,b.finished_at,
                                   s.note AS snapshot_note
                            FROM import_batches b LEFT JOIN snapshots s ON s.snapshot_at=b.snapshot_at
                            ORDER BY b.started_at DESC,b.rowid DESC LIMIT 20"""))}
                    args = (q["batch"],)
                    rows = records(db.execute("SELECT * FROM import_batches WHERE batch_id=?", args))
                    if not rows:
                        return 404, {"message": "接入批次不存在"}
                    rows[0]["rejects"] = records(db.execute("""
                        SELECT line_no,reason,raw FROM import_rejects WHERE batch_id=?
                        ORDER BY line_no LIMIT 200""", args))
                    return 200, rows[0]
                if path == "/api/v1/catalog":
                    items = catalog.load()
                    return 200, {"items": items, "warnings": items.warnings}
                if path == "/api/v1/quality":
                    db.execute("BEGIN")
                    return 200, catalog.quality(db)
                if path == "/health":
                    db.execute("SELECT 1 FROM datasets LIMIT 1")
                    sched = db.execute(
                        "SELECT detail FROM job_runs WHERE job='scheduler' "
                        "ORDER BY started_at DESC LIMIT 1").fetchone()
                    scheduler = json.loads(sched["detail"]) if sched else None
                    return 200, {"status": "ok", "db": "ok",
                                 "last_jobs": records(db.execute(
                                     "SELECT job,status,finished_at FROM job_runs "
                                     "ORDER BY started_at DESC LIMIT 6")),
                                 "scheduler": ({k: scheduler.get(k) for k in
                                                ("last_tick", "next_run", "next_daily",
                                                 "failures", "status")}
                                               if scheduler else None)}
                if path == "/api/v1/meta":
                    return 200, metadata(db)
                if path == "/api/v1/risk":
                    if q.get("format") == "csv":
                        rows = risk(db, {**q, "limit": 2000})
                        if not rows:
                            raise KeyError("该班次没有预测")
                        buf = io.StringIO(newline="")
                        fields = ("cell", "district", "beat", "cutoff", "shift_start",
                                  "score", "lower", "upper", "rank", "level")
                        writer = csv.DictWriter(buf, fieldnames=fields, extrasaction="ignore")
                        writer.writeheader()
                        writer.writerows(rows)
                        return 200, {"_csv": buf.getvalue()}
                    return 200, {"items": risk(db, q)}
                if path.startswith("/api/v1/cells/"):
                    return 200, cell_detail(db, path.split("/")[-1], q)
                if path == "/tiles/basemap.geojson":
                    return 200, basemap(db, q)
                if path == "/api/v1/alerts":
                    args = [DS]
                    sql = "SELECT * FROM alerts WHERE ds=?"
                    if q.get("state"):
                        sql += " AND state=?"
                        args.append(q["state"])
                    return 200, {"items": records(db.execute(sql + " ORDER BY level DESC,due_at,id", args))}
                if path == "/api/v1/models":
                    return 200, {"items": model_rows(db), "active": active_model(db)}
                if path.startswith("/api/v1/models/"):
                    version = path.split("/")[-1]
                    row = next((r for r in model_rows(db) if r["version"] == version), None)
                    if row is None:
                        raise KeyError("模型版本不存在")
                    return 200, row
                if path == "/api/v1/notifications":
                    require(user)
                    return 200, {"items": records(db.execute(
                        "SELECT * FROM notifications WHERE user_id=? ORDER BY created_at DESC LIMIT 50",
                        (user["id"],)))}
                if path == "/api/v1/kpi":
                    return 200, kpi(db)
                if path == "/api/v1/audit":
                    db.execute("BEGIN")  # Read the count and list from the same snapshot.
                    return 200, audit(db, q)
                if path == "/api/v1/kde":
                    origin = q.get("cutoff") or stamp(cutoff(db))
                    return 200, {"items": records(db.execute(
                        "SELECT cell,density FROM cell_kde WHERE ds=? AND cutoff=?", (DS, origin)))}
            parts = path.strip("/").split("/")
            if parts[:3] == ["api", "v1", "alerts"]:
                if parts[3:] == ["evaluate"] and method == "POST":
                    require(user, *WRITE_ROLES)
                    return 200, evaluate(db)
                if len(parts) == 5:
                    aid, action = parts[3:]
                    if action == "events" and method == "GET":
                        get(db, aid)
                        return 200, {"items": records(db.execute(
                            "SELECT * FROM alert_events WHERE ds=? AND alert_id=? ORDER BY seq", (DS, aid)))}
                    if method == "POST" and action in ("transition", "outcome"):
                        require(user, *WRITE_ROLES)
                        alert = get(db, aid)
                        if not may_operate(db, user, alert):
                            raise AuthError(403, "该工单已由其他处置人认领")
                        before = alert["state"]
                        result = _retry_locked(lambda: edit(
                            db, aid, {**body, "actor": user["name"]}, action == "outcome"))
                        if before == "TRIGGERED" and result["state"] == "ASSIGNED":
                            payload = {"alert_id": aid, "cell": result["cell"],
                                       "by": user["name"]}
                            target = owner_user(db, result.get("owner"))
                            if target:
                                notify(db, target, "assigned", payload)
                            else:
                                for account in db.execute(
                                        "SELECT id FROM users WHERE role='dispatcher'"):
                                    notify(db, account["id"], "assigned", payload)
                        return 200, result
                    if method == "POST" and action == "reassign":
                        require(user, "admin")
                        alert = get(db, aid)
                        if alert["state"] in ("CLOSED", "EXPIRED", "DISMISSED"):
                            raise Conflict("终态不能改派")
                        new_owner = str(body.get("owner", ""))
                        # Bump revision so a page still holding the old revision cannot
                        # act on the ticket after ownership changed.
                        db.execute("UPDATE alerts SET owner=?,revision=revision+1 "
                                   "WHERE ds=? AND id=?", (new_owner, DS, aid))
                        db.execute("""INSERT INTO alert_events VALUES(?,?,?,?,?,?,?,?,?)""",
                                   (DS, aid, db.execute(
                                       "SELECT COALESCE(max(seq),0)+1 FROM alert_events "
                                       "WHERE ds=? AND alert_id=?", (DS, aid)).fetchone()[0],
                                    stamp(), user["name"], "REASSIGNED", alert["state"],
                                    alert["state"],
                                    json.dumps({"owner": new_owner,
                                                "reason": body.get("reason", "")},
                                               ensure_ascii=False)))
                        notify(db, owner_user(db, new_owner), "reassigned",
                               {"alert_id": aid, "cell": alert["cell"], "by": user["name"]})
                        return 200, {"ok": True, "owner": body.get("owner")}
            if len(parts) == 5 and parts[:3] == ["api", "v1", "models"]:
                require(user, "admin")
                if method == "POST" and parts[4] == "activate":
                    db.execute("BEGIN IMMEDIATE")
                    result = activate(db, parts[3], bool(body.get("force")))
                    if body.get("recompute") is True:
                        from jobs import infer
                        result["model_version"] = infer.run(db=db)["model_version"]
                    return 200, result
                if method == "POST" and parts[4] == "rollback":
                    db.execute("BEGIN IMMEDIATE")
                    return 200, rollback(db)
            if len(parts) == 5 and parts[:3] == ["api", "v1", "notifications"]:
                require(user)
                if method == "POST" and parts[4] == "seen":
                    db.execute("UPDATE notifications SET seen=1 WHERE id=? AND user_id=?",
                               (parts[3], user["id"]))
                    return 200, {"ok": True}
        raise KeyError("路由不存在")
    except AuthError as exc:
        return exc.status, {"code": "AUTH", "message": exc.message}
    except Conflict as exc:
        return 409, {"code": "CONFLICT", "message": str(exc)}
    except KeyError as exc:
        return 404, {"code": "NOT_FOUND", "message": str(exc)}
    except (ValueError, TypeError) as exc:
        return 400, {"code": "INVALID", "message": str(exc)}
    except sqlite3.DatabaseError as exc:
        return 503, {"code": "DATABASE", "message": str(exc)}
