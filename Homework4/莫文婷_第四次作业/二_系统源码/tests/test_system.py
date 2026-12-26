"""Acceptance runs use the real published snapshot. Invalid writes roll back."""
from contextlib import closing
from datetime import datetime, timedelta
import json
from math import fsum
from statistics import fmean
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch
from api.app import audit, route as _route
from db import conn,seed
from db.conn import ROOT,DS,session,cutoff,stamp
from crimew.metrics import pai
from jobs.infer import kernel,TIME,SPACE,interval
from scripts.check_frontend import check_label_coverage, check_selection_ui

_TOKENS={}

def setUpModule():
    """Seeded accounts start with must_change=1 and cannot write until rotated.

    Tests act on already-prepared accounts, so clear the flag as fixture setup;
    the rotation flow itself is covered by test_v2_modules.
    """
    with session() as db:
        db.execute("UPDATE users SET must_change=0 "
                   "WHERE name IN ('admin','disp1','analyst')")

def login(name,password):
    status,data=_route("POST","/api/v1/login",{},{'name':name,'password':password})
    assert status==200,data
    return data["_cookie"].split(";")[0].split("=",1)[1]

def route(method,path,query,body,token=None):
    # Writes authenticate as admin by default; the explicit auth test overrides this.
    if token is None and method=="POST":
        key=str(conn.DATABASE)
        if key not in _TOKENS:
            _TOKENS[key]=login("admin","admin123")
        token=_TOKENS[key]
    return _route(method,path,query,body,token)

class Acceptance(unittest.TestCase):
    def test_import_upload_and_publish(self):
        upload, publish = "/api/v1/import/upload", "/api/v1/import/publish"
        with tempfile.TemporaryDirectory() as tmp, patch.object(conn, "DATABASE", Path(tmp)/"wizard.db"):
            seed.run()
            with session() as db:
                db.execute("UPDATE users SET must_change=0 WHERE name IN ('admin','analyst')")
                db.execute("INSERT INTO snapshots VALUES('2026-01-01T00:00:00','old',1,'published')")
                before = conn.latest(db)
            admin = login("admin", "admin123")
            analyst = login("analyst", "ana123")
            path = Path(tmp)/"test.csv"
            lines = (ROOT/"data/samples/incidents_sample.csv").read_text("utf-8-sig").splitlines()
            path.write_text("\n".join(lines[:4]), encoding="utf-8-sig")
            body = {"_upload": str(path)}
            q = {"dataset":"chicago_crime", "snapshot_at":"2026-01-02T00:00:00", "dry_run":"1"}
            status, trial = _route("POST", upload, q, body, admin)
            self.assertEqual(status, 200, trial)
            self.assertTrue(trial["dry_run"])
            self.assertEqual(trial["rows_imported"], 3)
            with session() as db:
                self.assertEqual(db.execute("SELECT count(*) FROM import_batches").fetchone()[0], 0)
            q["dry_run"] = "0"
            status, first = _route("POST", upload, q, body, admin)
            self.assertEqual(status, 200, first)
            self.assertEqual(first["note"], "staging")
            with session() as db:
                self.assertEqual(db.execute("SELECT count(*) FROM import_batches").fetchone()[0], 1)
                staging_ok = conn.latest(db) == before
                self.assertTrue(staging_ok)
            batch = {"batch_id": first["batch_id"]}
            status, result = _route("POST", publish, {}, batch, admin)
            self.assertEqual(status, 200, result)
            self.assertEqual(result["note"], "published")
            self.assertEqual(result["rows"], 3)
            with session() as db:
                publish_ok = conn.latest(db) == first["snapshot_at"]
                self.assertTrue(publish_ok)
            self.assertTrue(_route("POST", publish, {}, batch, admin)[1]["already"])
            q["snapshot_at"] = "2026-01-03T00:00:00"
            path.write_text("\n".join(lines[:2]), encoding="utf8")
            status, second = _route("POST", upload, q, body, admin)
            self.assertEqual(status, 200, second)
            self.assertEqual(second["rows_imported"], 1)
            batch = {"batch_id": second["batch_id"]}
            guard, warning = _route("POST", publish, {}, batch, admin)
            self.assertEqual(guard, 409)
            self.assertRegex(warning["message"], "1 行.*3 行")
            self.assertEqual(_route("POST", publish, {}, dict(batch, force="false"), admin)[0], 409)
            with session() as db:
                self.assertEqual(conn.latest(db), first["snapshot_at"])
            for endpoint, payload in ((upload, body), (publish, batch)):
                self.assertEqual(_route("POST", endpoint, {}, payload, analyst)[0], 403)
                self.assertEqual(_route("POST", endpoint, {}, payload, None)[0], 401)
                self.assertIn(_route("GET", endpoint, {}, None)[0], (404,405))
            status, result = _route("POST", publish, {}, dict(batch, force=True), admin)
            self.assertEqual(status, 200, result)
            self.assertTrue(result["forced"])
            with session() as db:
                self.assertEqual(conn.latest(db), second["snapshot_at"])
            for endpoint in (upload, publish):
                self.assertEqual(_route("POST", endpoint, {}, {}, admin)[0], 400)
            for limit in ("0","-1","1.5","bad"):
                self.assertEqual(_route("POST", upload, {"limit":limit}, body, admin)[0], 400)
            for endpoint in ("imports", "cursors", "ask"):
                self.assertEqual(_route("POST", "/api/v1/"+endpoint, {}, {}, admin)[0], 404)
            print(f"import wizard ok={trial['dry_run']} staging_ok={staging_ok} publish_ok={publish_ok} guard={guard}")

    def test_import_discard_staging(self):
        upload, publish, discard = ("/api/v1/import/upload", "/api/v1/import/publish",
                                     "/api/v1/import/discard")
        with tempfile.TemporaryDirectory() as tmp, patch.object(conn, "DATABASE", Path(tmp)/"discard.db"):
            seed.run()
            with session() as db:
                db.execute("UPDATE users SET must_change=0 WHERE name IN ('admin','analyst')")
                db.execute("INSERT INTO snapshots VALUES('2026-01-01T00:00:00','old',1,'published')")
            admin = login("admin", "admin123")
            analyst = login("analyst", "ana123")
            path = Path(tmp)/"test.csv"
            lines = (ROOT/"data/samples/incidents_sample.csv").read_text("utf-8-sig").splitlines()
            path.write_text("\n".join(lines[:4]), encoding="utf-8-sig")
            body = {"_upload": str(path)}
            q = {"dataset": "chicago_crime", "snapshot_at": "2026-01-02T00:00:00"}
            status, staged = _route("POST", upload, q, body, admin)
            self.assertEqual(status, 200, staged)
            self.assertEqual(staged["rows_imported"], 3)
            with session() as db:
                self.assertEqual(db.execute("SELECT count(*) FROM incidents").fetchone()[0], 3)
            self.assertEqual(_route("POST", discard, {}, {"batch_id": staged["batch_id"]}, analyst)[0], 403)
            self.assertEqual(_route("POST", discard, {}, {"batch_id": staged["batch_id"]}, None)[0], 401)
            self.assertEqual(_route("POST", discard, {}, {}, admin)[0], 400)
            self.assertEqual(_route("POST", discard, {}, {"batch_id": "nope"}, admin)[0], 404)
            status, removed = _route("POST", discard, {}, {"batch_id": staged["batch_id"]}, admin)
            self.assertEqual(status, 200, removed)
            self.assertEqual((removed["removed_rows"], removed["removed_batches"]), (3, 1))
            with session() as db:
                self.assertEqual(db.execute("SELECT count(*) FROM incidents").fetchone()[0], 0)
                self.assertEqual(db.execute("SELECT count(*) FROM import_batches").fetchone()[0], 0)
                self.assertEqual(db.execute("SELECT count(*) FROM snapshots WHERE snapshot_at=?",
                                            (staged["snapshot_at"],)).fetchone()[0], 0)
                self.assertEqual(conn.latest(db), "2026-01-01T00:00:00")
            status, staged = _route("POST", upload, q, body, admin)
            self.assertEqual(status, 200, staged)
            self.assertEqual(_route("POST", publish, {}, {"batch_id": staged["batch_id"]}, admin)[0], 200)
            guard, warning = _route("POST", discard, {}, {"batch_id": staged["batch_id"]}, admin)
            self.assertEqual(guard, 409)
            self.assertRegex(warning["message"], "已发布")
            print(f"discard ok=rows:{removed['removed_rows']} batches:{removed['removed_batches']} "
                  f"published_guard={guard}")

    def test_ask_endpoint(self):
        from api.app import risk

        def ask(question, intent):
            status, result = _route("GET", "/api/v1/ask", {"q": question}, None)
            self.assertEqual(status, 200, result)
            self.assertEqual(result["intent"], intent)
            self.assertTrue(result["answer"])
            self.assertEqual(result["question"], question)
            return result

        top = ask("现在最危险的 5 个格子是哪些", "top_risk")
        self.assertEqual(len(top["data"]), 5)
        with session() as db:
            self.assertEqual(top["data"][0]["cell"], risk(db, {"limit": 1})[0]["cell"])
        quality = ask("数据质量怎么样", "quality")
        self.assertRegex(quality["answer"], "数据截止|滞后")
        self.assertTrue({"snapshots", "incidents"}.intersection(quality["sources"]))
        deploy = ask("12 个单位 800 米怎么布防", "deploy")
        self.assertEqual(len(deploy["data"]), 3)
        self.assertRegex(deploy["answer"], r"提升 [0-9.]+%")
        unknown = ask("今天天气怎么样", "unknown")
        self.assertEqual(len(unknown["suggestions"]), 4)
        for q in ({}, {"q": ""}, {"q": "？"}, {"q": "问" * 301}):
            self.assertEqual(_route("GET", "/api/v1/ask", q, None)[0], 400)
        self.assertEqual(_route("POST", "/api/v1/ask", {}, {})[0], 404)
        status, page = _route("GET", "/ask.html", {}, None)
        self.assertEqual(status, 200)
        self.assertTrue(Path(page["_file"]).is_file())
        self.assertEqual(ask("fffffffffffffff", "cell_risk")["data"], [])
        self.assertEqual(len(ask("高风险前3名", "top_risk")["data"]), 3)
        for q, intent in (("帮助", "help"), ("警区 18", "district"), ("热点", "scan"),
                          ("待处置", "alerts"), ("上线模型", "model")):
            ask(q, intent)
        print(f"ask intents ok top={top['data'][0]['cell']} deploy={deploy['answer']} "
              f"quality={quality['answer']} unknown={unknown['intent']}")

    def test_pull_json_with_incremental_cursor(self):
        import io
        from jobs import importer
        with tempfile.TemporaryDirectory() as tmp, patch.object(conn, "DATABASE", Path(tmp)/"api.db"):
            seed.run()
            with session() as db:
                db.execute("INSERT INTO snapshots VALUES('2025-01-01T00:00:00','old',1,'published')")
                before = conn.latest(db)
            spec = importer._contract("chicago_crime")
            spec.update(format="json", json_path="results", url="https://example.invalid/api",
                        cursor={"field":"event_at", "template":"since={cursor}"})
            contract = Path(tmp)/"api.json"
            contract.write_text(json.dumps(spec), encoding="utf8")

            def response(*days):
                rows = [dict(source_id=str(d), event_at=f"2026-01-{d:02}T00:00:00",
                             cell="882664c1a9fffff", primary_type="BURGLARY", category="PROPERTY",
                             lat=41.88, lon=-87.63, time_suspect=0) for d in days]
                return io.BytesIO(json.dumps({"results":rows}).encode())

            def pull(**kwargs):
                return importer.run("demo_api", contract_path=contract, **kwargs)

            def check_state(value, batches):
                with session() as db:
                    self.assertEqual(conn.latest(db), before)
                    self.assertEqual(db.execute("SELECT cursor_value FROM pull_cursors WHERE ds=? "
                        "AND dataset_id='demo_api'", (conn.DS,)).fetchone()[0], value)
                    self.assertEqual(db.execute("SELECT count(*) FROM import_batches").fetchone()[0], batches)
                    self.assertEqual(db.execute("SELECT count(*) FROM import_batches WHERE status='ok'").fetchone()[0], batches)

            with patch("urllib.request.urlopen", side_effect=[
                    response(1,2,3), response(4), response(5)]) as mock:
                self.assertEqual(pull()["rows_imported"], 3)
                check_state("2026-01-03T00:00:00", 1)
                self.assertEqual(pull()["rows_imported"], 1)
                self.assertIn("since=2026-01-03T00:00:00", mock.call_args.args[0].full_url)
                check_state("2026-01-04T00:00:00", 2)
                self.assertEqual(pull(dry_run=True)["rows_imported"], 1)
                check_state("2026-01-04T00:00:00", 2)
                print("pull cursor ok=True cursor=2026-01-04T00:00:00")

    def test_new_dataset_autocreates_table(self):
        from jobs import importer
        with tempfile.TemporaryDirectory() as tmp, patch.object(conn, "DATABASE", Path(tmp)/"weather.db"), \
                patch("urllib.request.urlopen", side_effect=AssertionError("本地导入不得联网")):
            seed.run()
            fields = ["source_id","observed_at","temp_c","ds","snapshot_at"]
            pk = ["ds","source_id","snapshot_at"]
            spec = dict(format="csv", write_to="demo_weather", auto_create=True,
                        schema=dict(columns=[dict(name=k,type="REAL" if k=="temp_c" else "TEXT")
                                             for k in fields], primary_key=pk),
                        mapping=dict(source_id="id",observed_at="date",temp_c="temp"),
                        required=["id","date"],dedupe_on=["source_id"],types={"temp_c":"float"},
                        encoding="utf-8-sig")
            contract, path = Path(tmp)/"weather.json", Path(tmp)/"weather.csv"
            path.write_text("id,date,temp\n1,2026-01-01,12.3\n2,2026-01-02,13.1\n", encoding="utf-8-sig")
            def load(**kwargs):
                contract.write_text(json.dumps(spec), encoding="utf8")
                return importer.run("demo_weather",path,"2026-01-03T00:00:00",contract_path=contract,**kwargs)

            self.assertEqual(load(dry_run=True)["rows_imported"], 2)
            with session() as db:
                self.assertFalse(db.execute("PRAGMA table_info(demo_weather)").fetchall())
            self.assertEqual(load()["rows_imported"], 2)
            repeat = load()
            self.assertEqual((repeat["rows_imported"],repeat["rows_duplicate"]), (0,2))
            with session() as db:
                info = db.execute("PRAGMA table_info(demo_weather)").fetchall()
                self.assertEqual([r[1] for r in info],fields)
                self.assertEqual([r[1] for r in sorted(info,key=lambda r:r[5]) if r[5]], pk)
                count = db.execute("SELECT count(*) FROM demo_weather").fetchone()[0]
                self.assertEqual(count, 2)
            del spec["schema"]
            spec["write_to"] = "missing_weather"
            with self.assertRaisesRegex(ValueError,"缺少 schema"):
                load()
            print(f"autocreate cols={len(info)} rows={count}")

    def test_import_contract_and_dedupe(self):
        from jobs import importer

        with tempfile.TemporaryDirectory() as temp, patch.object(conn, "DATABASE", Path(temp)/"import.db"):
            seed.run()
            old, stage, new = [f"2026-01-0{i}T00:00:00" for i in (6, 7, 8)]
            with session() as db:
                db.execute("INSERT INTO snapshots VALUES(?,?,1,'published')", (old, "baseline"))
                before = conn.latest(db)
            path = Path(temp)/"sample.csv"
            header = "source_id,event_at,cell,primary_type,category,beat,district,lat,lon,time_suspect"
            rows = [f"{i:03},2026-01-05T12:00:00,882664c1a9fffff,BURGLARY,PROPERTY,112,1,{lat},-87.63,0"
                    for i, lat in zip([1,2,3,4,5,1,6,7], ["41.88"]*6 + ["","999"])]
            path.write_text("\n".join([header, *rows]), encoding="utf-8-sig")
            def counts(r):
                return tuple(r["rows_"+key] for key in ("read","imported","duplicate","rejected"))

            trial = importer.run(path=path, snapshot_at=stage, dry_run=True)
            self.assertTrue(trial["dry_run"])
            self.assertEqual(counts(trial), (8,5,1,2))
            with session() as db:
                for table in ("import_batches", "incidents"):
                    self.assertEqual(db.execute(f"SELECT count(*) FROM {table}").fetchone()[0], 0)
                self.assertEqual(db.execute("SELECT count(*) FROM snapshots").fetchone()[0], 1)

            first = importer.run(path=path, snapshot_at=stage)
            self.assertEqual(first["note"], "staging")
            self.assertEqual(counts(first), (8,5,1,2))
            with session() as db:
                self.assertEqual(db.execute("SELECT count(*) FROM incidents WHERE snapshot_at=? AND "
                    "h3_r8='882664c1a9fffff' AND h3_r9 IS NULL", (stage,)).fetchone()[0], 5)
                self.assertEqual(db.execute("SELECT count(*) FROM import_rejects").fetchone()[0], 2)
                self.assertEqual(conn.latest(db), before)
                staging_ok = conn.latest(db) == before
            code, detail = _route("GET", "/api/v1/imports", {"batch":first["batch_id"]}, None)
            self.assertEqual(code, 200)
            self.assertEqual([r["reason"] for r in detail["rejects"]],
                             ["必填列 lat 为空", "列 lat 超出范围 [-90, 90]"])
            preview = importer.run(path=path, snapshot_at=stage, dry_run=True)
            self.assertEqual(counts(preview), (8,0,6,2))
            repeat = importer.run(path=path, snapshot_at=stage)
            self.assertEqual(counts(repeat), (8,0,6,2))
            self.assertEqual(repeat["status"], "empty")
            published = importer.run(path=path, snapshot_at=new, publish=True)
            self.assertEqual(published["note"], "published")
            self.assertEqual(published["rows_imported"], 5)
            with session() as db:
                self.assertEqual(conn.latest(db), new)
                self.assertEqual(db.execute("SELECT n_rows FROM snapshots WHERE snapshot_at=?",
                                            (stage,)).fetchone()[0], 5)
                batches = db.execute("SELECT count(*) FROM import_batches").fetchone()[0]
                self.assertEqual(batches, 3)
            with self.assertRaisesRegex(ValueError, "已发布"):
                importer.run(path=path, snapshot_at=new)
            path.write_text(header.replace(",lat,", ","), encoding="utf8")
            with self.assertRaisesRegex(ValueError, "lat"):
                importer.run(path=path)
            with session() as db:
                self.assertEqual(db.execute("SELECT count(*) FROM import_batches").fetchone()[0], batches)
            print(f"import rows={first['rows_read']} imported={first['rows_imported']} "
                  f"duplicate={first['rows_duplicate']} rejected={first['rows_rejected']} "
                  f"snapshot={stage} staging_ok={staging_ok}")

    def test_data_catalog_and_quality(self):
        import time
        from jobs.catalog import quality

        code, catalog = route("GET", "/api/v1/catalog", {}, None)
        self.assertEqual(code, 200)
        items = catalog["items"]
        self.assertGreaterEqual(len(items), 4)
        for item in items:
            self.assertTrue({"id", "name", "fields", "tables"} <= item.keys())
        self.assertEqual(len({item["id"] for item in items}), len(items))

        code, result = route("GET", "/api/v1/quality", {}, None)
        self.assertEqual(code, 200)
        incidents, fresh = result["incidents"], result["freshness"]
        with session() as db:
            self.assertEqual(incidents["rows"], db.execute("SELECT count(*) FROM incidents").fetchone()[0])
            age = (conn.now().date() - conn.cutoff(db).date()).days
            self.assertEqual(fresh["snapshot_age_days"], age)
            started = time.perf_counter()
            measured = quality(db)
            elapsed = time.perf_counter() - started
        print(f"catalog items={len(items)} quality rows={incidents['rows']} age={age} "
              f"status={fresh['status']} elapsed={elapsed:.3f}s")
        self.assertLess(elapsed, 3)
        self.assertEqual(measured["incidents"]["rows"], incidents["rows"])
        self.assertTrue(0 <= incidents["time_suspect_rate"] <= 1)
        self.assertIn(fresh["status"], {"ok", "warn", "fail"})
        self.assertTrue(result["checks"])
        for check in result["checks"]:
            self.assertTrue({"name", "value", "threshold", "status"} <= check.keys())
        # 数据目录必须描述到库里真实存在的表，且不能漏掉接入层的游标表
        with session() as db:
            db_tables = {r[0] for r in db.execute(
                "SELECT name FROM sqlite_master WHERE type='table'")}
        catalog_tables = set()
        for item in items:
            catalog_tables.update(item.get("tables") or [])
        self.assertTrue(catalog_tables <= db_tables, catalog_tables - db_tables)
        self.assertIn("pull_cursors", catalog_tables)
        imports = next(i for i in items if i["id"] == "chicago_imports")
        self.assertEqual(
            len([f for f in imports["fields"] if f["name"].startswith("pull_cursors.")]), 5)
        print("catalog tables cover pull_cursors="
              f"{'pull_cursors' in catalog_tables}")
        code, page = route("GET", "/data.html", {}, None)
        self.assertEqual(code, 200)
        self.assertTrue(Path(page["_file"]).is_file())
        for path in ("/api/v1/quality", "/api/v1/catalog"):
            self.assertIn(route("POST", path, {}, {})[0], (404, 405))

    def test_selection_ui(self):
        check_selection_ui()

    def test_labels_cover_all_states(self):
        states, actions = check_label_coverage()
        print(f"labels states={states} actions={actions}")

    def test_02_counts_and_reasons(self):
        with session() as db:
            tables=[r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")]
            self.assertEqual(len(tables),20)
            for name,n in (("incidents",961587),("grid_cells",884),("shift_risk",884*24)):
                self.assertEqual((db.execute("SELECT count(*) FROM shift_risk WHERE cutoff=?",(stamp(cutoff(db)),)).fetchone()[0] if name=="shift_risk" else db.execute("SELECT count(*) FROM "+name).fetchone()[0]),n)
            err=db.execute("""SELECT max(abs(score-json_extract(reason,'$.static')-
                json_extract(reason,'$.near_repeat')-json_extract(reason,'$.shift'))) FROM shift_risk""").fetchone()[0]
            self.assertLessEqual(err,1e-6)
            print("tables=20 incidents=961587 grids=884 risks=21216 max_decomposition_error=",err)

    def test_deploy_mclp(self):
        from jobs import deploy
        from jobs.infer import distance

        result = deploy.run(12, 800)
        methods = result["methods"]
        rank, greedy, random = (methods[name]["covered"]
                                for name in ("rank", "greedy", "random"))
        self.assertGreaterEqual(greedy, rank - 1e-9)
        self.assertLessEqual(random, greedy + 1e-9)
        self.assertEqual(result, deploy.run(12, 800))

        with session() as db:
            cells = db.execute(
                "SELECT g.cell, g.lat, g.lon, r.score FROM shift_risk AS r "
                "JOIN grid_cells AS g ON g.ds=r.ds AND g.cell=r.cell "
                "WHERE r.ds=? AND r.cutoff=? AND r.shift_start=? "
                "AND g.lat IS NOT NULL AND g.lon IS NOT NULL",
                (DS, result["cutoff"], result["shift_start"]),
            ).fetchall()

        def verify_coverage(method, count):
            stations = method["units"]
            self.assertEqual(len(stations), 12)
            self.assertEqual(len({station["cell"] for station in stations}), 12)
            covered = [row["score"] for row in cells if any(
                distance(station["lat"], station["lon"], row["lat"], row["lon"]) <= 800
                for station in stations)]
            self.assertLess(abs(fsum(covered) - method["covered"]), 1e-6)
            self.assertEqual(len(covered), count)

        for name in ("rank", "greedy"):
            verify_coverage(methods[name], result["covered_cells"][name])

        top_cells = sorted(cells, key=lambda row: (-row["score"], row["cell"]))[:12]
        self.assertEqual([row["cell"] for row in top_cells],
                         [station["cell"] for station in methods["rank"]["units"]])
        trials = methods["random"]["trials"]
        self.assertEqual(len(trials), 20)
        for trial in trials:
            verify_coverage(trial, trial["covered_cells"])
        self.assertEqual(random, fmean(trial["covered"] for trial in trials))
        self.assertEqual(result["covered_cells"]["random"],
                         fmean(trial["covered_cells"] for trial in trials))

        pct = result["improvement"]["greedy_vs_rank_pct"]
        print(f"deploy rank={rank:.6f} greedy={greedy:.6f} random={random:.6f} 提升={pct:.2f}%")

    def test_analysis_page_and_apis(self):
        for path in ("/analysis.html", "/web/analysis.js"):
            status, asset = route("GET", path, {}, None)
            self.assertEqual(status, 200, path)
            self.assertTrue(Path(asset["_file"]).is_file(), path)
        status, deploy = route("GET", "/api/v1/deploy", {"units": "12", "radius": "800"}, None)
        self.assertEqual(status, 200)
        methods = deploy["methods"]
        self.assertGreaterEqual(methods["greedy"]["covered"], methods["rank"]["covered"] - 1e-9)
        status, scan = route("GET", "/api/v1/scan", {}, None)
        self.assertEqual(status, 200)
        self.assertTrue(scan["items"])
        for item in scan["items"]:
            self.assertTrue(0 <= item["p_value"] <= 1, item)
        print(f"analysis page=200 deploy={methods['greedy']['covered']:.6f} scan={len(scan['items'])}")

    def test_deploy_api_contract(self):
        path = "/api/v1/deploy"
        status, payload = route("GET", path, {"units": "12", "radius": "800"}, None)
        self.assertEqual(status, 200, payload)
        self.assertIs(type(payload["units"]), int)
        self.assertIs(type(payload["radius_m"]), int)
        methods = payload["methods"]
        self.assertEqual(set(methods), {"rank", "greedy", "random"})
        rank, greedy = methods["rank"]["covered"], methods["greedy"]["covered"]
        self.assertGreaterEqual(greedy, rank - 1e-9)
        for query in ({"units": "0"}, {"units": "300"}, {"radius": "50"}, {"radius": "99999"}):
            status, error = route("GET", path, query, None)
            self.assertEqual(status, 400, error)
            self.assertRegex(error["message"], r"[\u4e00-\u9fff]")
        status, error = route("GET", path, {"shift_start": "1999-01-01T00:00:00"}, None)
        self.assertEqual(status, 400, error)
        self.assertEqual(error["message"], "指定班次没有风险预测")
        print(f"deploy api ok rank={rank:.6f} greedy={greedy:.6f}")

    def test_attr_table_data_contract(self):
        status, feature_collection = route("GET", "/tiles/basemap.geojson", {}, None)
        self.assertEqual(status, 200, feature_collection)
        keys = {"cell", "score", "level", "density", "beat", "district", "lat", "lon", "rank"}
        cells = [feature["properties"] for feature in feature_collection["features"]
                 if feature["properties"]["kind"] == "grid"]
        self.assertEqual(len(cells), 884)
        for cell in cells:
            self.assertTrue(keys <= cell.keys(), f"{cell.get('cell')}: {keys - cell.keys()}")
        print(f"attr contract cells={len(cells)} keys={len(keys)}")

    def test_audit_hides_merged_by_default(self):
        path = "/api/v1/audit"
        status, hidden = route("GET", path, {}, None)
        self.assertEqual(status, 200)
        self.assertTrue(all(row["action"] != "MERGED" for row in hidden["items"]))
        self.assertIs(type(hidden["merged_count"]), int)
        self.assertEqual(hidden["limit"], 500)

        status, shown = route("GET", path, {"include_merged": "1"}, None)
        self.assertEqual(status, 200)
        self.assertGreater(len(shown["items"]), len(hidden["items"]))
        self.assertEqual(len(shown["items"]),
                         min(shown["limit"], len(hidden["items"]) + hidden["merged_count"]))

        status, explicit = route("GET", path, {"action": "MERGED"}, None)
        self.assertEqual(status, 200)
        self.assertTrue(explicit["items"])
        self.assertTrue(all(row["action"] == "MERGED" for row in explicit["items"]))

        with session() as db:
            total = db.execute("SELECT count(*) FROM alert_events WHERE action='MERGED'").fetchone()[0]
        for response in (hidden, shown, explicit):
            self.assertEqual(response["merged_count"], total)
        self.assertEqual(len(explicit["items"]), min(total, explicit["limit"]))
        print(f"audit merged hidden={len(hidden['items'])} shown={len(shown['items'])} total={total}")

    def test_audit_merged_count_respects_filters_before_limit(self):
        with closing(sqlite3.connect(":memory:")) as db:
            db.row_factory = sqlite3.Row
            db.executescript("""
                CREATE TABLE alerts (ds TEXT, id INTEGER, cell TEXT);
                CREATE TABLE alert_events (ds TEXT, alert_id INTEGER, at TEXT, actor TEXT, action TEXT);
            """)
            db.execute("INSERT INTO alerts VALUES (?, 1, 'cell')", (DS,))
            db.executemany("INSERT INTO alert_events VALUES (?, 1, ?, ?, ?)", [
                (DS, "2026-12-08T12:00:00", "engine", "MERGED"),
            ] * 501 + [
                (DS, "2026-12-08T11:00:00", "engine", "TRIGGER"),
                (DS, "2026-12-08T12:00:00", "other", "MERGED"),
                (DS, "2026-12-07T12:00:00", "engine", "MERGED"),
                (DS, "2026-12-09T12:00:00", "engine", "MERGED"),
            ])
            filters = {"from": "2026-12-08T00:00:00", "to": "2026-12-08T23:59:59", "actor": "engine"}
            hidden = audit(db, filters)
            self.assertEqual([row["action"] for row in hidden["items"]], ["TRIGGER"])
            self.assertEqual(hidden["merged_count"], 501)
            shown = audit(db, {**filters, "include_merged": "true"})
            self.assertEqual(len(shown["items"]), 500)
            self.assertTrue(all(row["action"] == "MERGED" for row in shown["items"]))
            self.assertEqual(shown["merged_count"], 501)
            trigger = audit(db, {**filters, "action": "TRIGGER", "include_merged": "1"})
            self.assertEqual(len(trigger["items"]), 1)
            self.assertEqual(trigger["merged_count"], 0)

    def test_auth_roles(self):
        anonymous=_route("GET","/api/v1/alerts",{},None)
        self.assertEqual(anonymous[0],200)
        deny=_route("POST","/api/v1/alerts/evaluate",{},{})
        self.assertEqual(deny[0],401)
        analyst=login("analyst","ana123")
        forbidden=_route("POST","/api/v1/alerts/evaluate",{},{},analyst)
        self.assertEqual(forbidden[0],403)
        dispatcher=login("disp1","disp123")
        allowed=_route("POST","/api/v1/alerts/evaluate",{},{},dispatcher)
        self.assertEqual(allowed[0],200)
        admin_only=_route("POST","/api/v1/models/rollback/rollback",{},{},dispatcher)
        self.assertEqual(admin_only[0],403)
        print("anonymous_read=200 write_without_session=401 analyst=403 dispatcher=200 admin_only=403")

    def test_03_04_invalid_writes(self):
        with session() as db:
            db.execute("SAVEPOINT invalid_rows")
            self.assertEqual(db.execute("PRAGMA foreign_keys").fetchone()[0],1)
            self.assertEqual(db.execute("PRAGMA journal_mode").fetchone()[0],"wal")
            row=list(db.execute("SELECT * FROM shift_risk LIMIT 1").fetchone())
            # Keep a unique valid key to isolate each individual constraint.
            row[1]="2000-01-01T00:00:00"
            for name,alter in (("bad_sum",{"static":12,"shift":1,"near_repeat":0,"text":"test"}),
                               ("missing_key",{"static":1,"shift":0,"text":"test"})):
                candidate=row.copy()
                candidate[5]=1
                candidate[8]=json.dumps(alter)
                with self.assertRaises(sqlite3.IntegrityError) as exc:
                    db.execute("INSERT INTO shift_risk VALUES(?,?,?,?,?,?,?,?,?,?,?)",candidate)
                self.assertIn("CHECK constraint failed",str(exc.exception))
                print(name,type(exc.exception).__name__,str(exc.exception).split(":")[0])
            row[2]="missing-cell"
            with self.assertRaisesRegex(sqlite3.IntegrityError,"FOREIGN KEY") as exc:
                db.execute("INSERT INTO shift_risk VALUES(?,?,?,?,?,?,?,?,?,?,?)",row)
            print("unknown_cell",type(exc.exception).__name__,exc.exception)
            a=list(db.execute("SELECT * FROM alerts LIMIT 1").fetchone())
            a[1],a[3],a[4]="fixture-one","constraint-fixture","TRIGGERED"
            db.execute("INSERT INTO alerts VALUES(?,?,?,?,?,?,?,?,?,?,?)",a)
            a[1]="fixture-two"
            with self.assertRaisesRegex(sqlite3.IntegrityError,"UNIQUE") as exc:
                db.execute("INSERT INTO alerts VALUES(?,?,?,?,?,?,?,?,?,?,?)",a)
            print("duplicate_active",type(exc.exception).__name__,exc.exception)
            db.execute("ROLLBACK TO invalid_rows")
            db.execute("RELEASE invalid_rows")

    def test_05_06_lifecycle(self):
        with session() as db:
            origin=cutoff(db)
        # Use a separate file with authentic rows from the same cutoff. No demo tickets are changed.
        src=conn.DATABASE
        with tempfile.TemporaryDirectory() as temp,patch.object(conn,"DATABASE",Path(temp)/"case.db"):
            seed.run()
            with session() as db:
                db.execute("UPDATE users SET must_change=0 "
                           "WHERE name IN ('admin','disp1','analyst')")
                db.execute("ATTACH DATABASE ? AS original",(str(src),))
                for table, clause, args in (
                    ("snapshots", "", ()), ("grid_cells", "", ()),
                    ("shift_risk", " WHERE shift_start=?", (stamp(origin),)),
                ):
                    cols = ",".join(r[1] for r in db.execute(f"PRAGMA main.table_info({table})"))
                    db.execute(f"INSERT INTO main.{table}({cols}) SELECT {cols} FROM original.{table}" + clause, args)
                # A deterministic positive control exercises rule creation independently
                # of the real batch's reports. Preserve the authentic risk rows.
                target = db.execute("""SELECT r.cell,g.lat,g.lon FROM shift_risk r
                    JOIN grid_cells g USING(ds,cell) ORDER BY
                    json_extract(r.reason,'$.u_percentile') DESC, r.cell LIMIT 1""").fetchone()
                snapshot = conn.latest(db)
                for i in range(2):
                    db.execute("INSERT INTO incidents VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                               (DS,f"fixture-{i}",snapshot,stamp(origin-timedelta(hours=1)),
                                target["cell"],None,"BURGLARY","PROPERTY",None,None,
                                target["lat"],target["lon"],0))
                # Seed the lifecycle itself directly with a real grid/risk reference.
                row = db.execute("""SELECT r.cell,r.cutoff,r.shift_start,g.beat FROM shift_risk r
                    JOIN grid_cells g USING(ds,cell) WHERE r.cell!=? ORDER BY r.cell LIMIT 1""",
                    (target["cell"],)).fetchone()
                ref = json.dumps({key:row[key] for key in ("cell","cutoff","shift_start")})
                aid = "fixture-lifecycle"
                db.execute("INSERT INTO alerts VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                           (DS,aid,row["cell"],"fixture-lifecycle","TRIGGERED",3,row["beat"],
                            stamp(conn.now()+timedelta(hours=2)),"{}",ref,1))
                db.execute("INSERT INTO alert_events VALUES(?,?,?,?,?,?,?,?,?)",
                           (DS,aid,1,stamp(),"fixture","TRIGGER",None,"TRIGGERED","{}"))
            status,result=route("POST","/api/v1/alerts/evaluate",{}, {})
            self.assertEqual(status,200,result)
            self.assertGreater(result["created"],0)
            a=next(item for item in route("GET","/api/v1/alerts",{},None)[1]["items"] if item["id"]==aid)
            self.assertEqual((a["state"],a["revision"]),("TRIGGERED",1))
            url="/api/v1/alerts/"+a["id"]
            print("TRIGGERED revision=1")
            stale=route("POST",url+"/transition",{},{"action":"ASSIGN","expected_revision":0})
            self.assertEqual(stale[0],409)
            for rev,(action,state) in enumerate((("ASSIGN","ASSIGNED"),("ACKNOWLEDGE","ACKNOWLEDGED"),
                    ("ARRIVE","ARRIVED"),("VERIFY","VERIFIED"),("CLOSE","CLOSED")),1):
                body={"action":action,"expected_revision":rev}
                if action=="VERIFY":
                    body.update(arrived=True,duration_min=15,finding=False)
                status,result=route("POST",url+"/transition",{},body)
                self.assertEqual((status,result["state"],result["revision"]),(200,state,rev+1))
                print(state,"revision="+str(rev+1))
            events=route("GET",url+"/events",{},None)[1]["items"]
            self.assertEqual(len(events),6)
            with session() as db:
                self.assertEqual(db.execute("SELECT count(*) FROM patrol_outcomes").fetchone()[0],1)
            status,error=route("POST",url+"/transition",{},{"action":"ACKNOWLEDGE","expected_revision":6})
            self.assertEqual(status,409)
            print("events=6 outcomes=1 stale_revision=409 CLOSED+ACKNOWLEDGE=",status,error["code"])
            status,again=route("POST","/api/v1/alerts/evaluate",{}, {})
            self.assertEqual((status,again["created"]),(200,0))
            remaining=route("GET","/api/v1/alerts",{},None)[1]["items"]
            merged=[x for x in remaining if x["state"]=="TRIGGERED"]
            self.assertEqual(again["merged"],len(merged))
            if merged:
                b=merged[0]
                path="/api/v1/alerts/"+b["id"]
                history=route("GET",path+"/events",{},None)[1]["items"]
                self.assertEqual(history[-1]["action"],"MERGED")
                for body in ({"action":"DISMISS","reason":""},{"action":"EXPIRE"}):
                    self.assertEqual(route("POST",path+"/transition",{},dict(body,expected_revision=b["revision"]))[0],409)
                code,ticket=route("POST",path+"/transition",{},{"action":"DISMISS","reason":"演示核验结束","expected_revision":b["revision"]})
                self.assertEqual((code,ticket["state"]),(200,"DISMISSED"))

    def test_v2_modules(self):
        from db.auth import create_user,hash_password
        with session() as db:
            if db.execute("SELECT 1 FROM users WHERE name='qa_tmp'").fetchone() is None:
                create_user(db,"qa_tmp","qa123456","analyst",must_change=1)
            # Reset so the test is re-runnable; the previous run rotated this password.
            pw_hash,salt=hash_password("qa123456")
            db.execute("UPDATE users SET pw_hash=?,salt=?,must_change=1 WHERE name='qa_tmp'",
                       (pw_hash,salt))
        token=login("qa_tmp","qa123456")
        # An analyst with must_change=1 must be able to rotate its own password.
        status,result=route("POST","/api/v1/password",{},
                            {"old":"qa123456","new":"qa1234567","confirm":"qa1234567"},token)
        self.assertEqual(status,200,result)
        self.assertEqual(login("qa_tmp","qa1234567") is not None,True)
        for page in ("/board.html","/models.html","/audit.html","/compare.html",
                     "/login.html","/password.html"):
            status,result=route("GET",page,{},None)
            self.assertEqual(status,200,page)
            self.assertTrue(Path(result["_file"]).is_file(),page)
        models=route("GET","/api/v1/models",{},None)[1]
        families={m["family"] for m in models["items"]}
        self.assertEqual(families,{"m0","m1a","m1m","m1rs"})
        self.assertGreaterEqual(len(models["items"]),4)
        self.assertTrue(all(len(m["pit"])==10 for m in models["items"] if m["pit"]))
        self.assertIn(models["active"],{m["version"] for m in models["items"]})
        active_rows=[m for m in models["items"] if m["active"]]
        self.assertEqual(len(active_rows),1,"同时只能有一个上线版本")
        kpi=route("GET","/api/v1/kpi",{},None)[1]
        for key in ("new_today","pending","overdue","median_response_minutes"):
            self.assertIn(key,kpi)
        base=route("GET","/api/v1/risk",{"model":"baseline","limit":5},None)[1]["items"]
        full=route("GET","/api/v1/risk",{"limit":5},None)[1]["items"]
        self.assertEqual(len(base),5)
        self.assertEqual(len(full),5)
        print("analyst self-password=200 pages=6 models=4 kpi_keys=4 compare_sides=5")

    def test_unknown_paths_and_session_survives_init(self):
        # A three-segment path used to raise IndexError before the 404 branch.
        for path in ("/api/v1/nothing","/api/v1/x/y","/api/v1/models/unknown/activate"):
            status,result=_route("GET",path,{},None)
            self.assertIn(status,(404,401,405),path)
        token=login("admin","admin123")
        self.assertEqual(_route("GET","/api/v1/me",{},None,token)[1]["user"]["name"],"admin")
        seed.run()
        self.assertIsNotNone(_route("GET","/api/v1/me",{},None,token)[1]["user"],
                             "init 不应清掉仍有效的会话")
        print("unknown_paths=404 session_survives_init=ok")

    def test_static_assets_resolve(self):
        """Every asset a page references must be served; a 200 on the HTML is not enough."""
        import re
        web = ROOT / "web"
        pages = ["index.html", "map.html", "board.html", "models.html", "audit.html",
                 "compare.html", "login.html", "password.html"]
        missing = []
        checked = 0
        for page in pages:
            html = (web / page).read_text(encoding="utf8")
            refs = re.findall(r'(?:src|href)="(/web/[^"]+)"', html)
            for ref in refs:
                checked += 1
                status, result = route("GET", ref, {}, None)
                if status != 200 or "_file" not in (result or {}):
                    missing.append((page, ref, status))
        self.assertEqual(missing, [], f"资源未正确提供: {missing}")
        for asset in ("/web/app.css", "/web/auth.js", "/web/app.js", "/web/map.js",
                      "/web/vendor/maplibre-gl.js"):
            status, result = route("GET", asset, {}, None)
            self.assertEqual(status, 200, asset)
            self.assertTrue(Path(result["_file"]).is_file())
        print(f"static assets checked={checked} missing=0")

    def test_model_activation_drives_inference(self):
        """activate -> infer -> shift_risk -> meta must all carry the same version."""
        admin=_TOKENS.get(str(conn.DATABASE)) or login("admin","admin123")
        models=_route("GET","/api/v1/models",{},None)[1]["items"]
        active=next(m for m in models if m["active"])
        candidate=next(m for m in models if not m["active"] and m["family"]!=active["family"])
        path=f"/api/v1/models/{candidate['version']}/activate"
        with patch("jobs.infer.run",side_effect=ValueError("recompute failed")) as infer:
            status,result=_route("POST",f"/api/v1/models/{active['version']}/activate",
                                 {},{"force":True},admin)
            self.assertEqual(status,200,result)
            self.assertNotIn("model_version",result)
            infer.assert_not_called()
            with session() as db:
                activations=db.execute("SELECT count(*) FROM model_activations WHERE ds=?",(DS,)).fetchone()[0]
            status,result=_route("POST",path,{},{"force":True,"recompute":True},admin)
            self.assertEqual(status,400,result)
            infer.assert_called_once()
            with session() as db:
                self.assertEqual(db.execute("SELECT count(*) FROM model_activations WHERE ds=?",(DS,))
                                 .fetchone()[0],activations)
            self.assertEqual(_route("GET","/api/v1/models",{},None)[1]["active"],active["version"])

        status,result=_route("POST",path,{},{"force":True,"recompute":True},admin)
        self.assertEqual(status,200,result)
        self.assertEqual(result["model_version"],candidate["version"])
        with session() as db:
            stamped={r[0] for r in db.execute("SELECT DISTINCT model_version FROM shift_risk")}
        self.assertEqual(stamped,{candidate["version"]})
        meta=_route("GET","/api/v1/meta",{},None)[1]
        self.assertEqual(meta["model_version"],candidate["version"])
        self.assertEqual(meta["active_model"],candidate["version"])
        print(f"activate->infer->meta 版本一致: {candidate['version']}")
        status,result=_route("POST",f"/api/v1/models/{active['version']}/activate",
                             {},{"force":True,"recompute":True},admin)
        self.assertEqual(status,200,result)

    def test_scan_detects_injected_outbreak(self):
        from random import Random
        from jobs import scan

        start = datetime(2025, 1, 6)
        outbreak = start + timedelta(weeks=17)
        origin = start + timedelta(weeks=24)
        snapshot = stamp(origin)
        rng = Random(42)
        coordinates = [(41.88, -87.80 + i * 0.01) for i in range(20)]
        rows = []
        for week in range(24):
            for i, (lat, lon) in enumerate(coordinates, 1):
                count = 13 if week == 17 and i in (6, 7, 8) else 1
                for _ in range(count):
                    event = start + timedelta(weeks=week, hours=rng.randrange(1, 168))
                    rows.append((DS, str(len(rows)), snapshot, stamp(event), f"cell-{i:02d}",
                                 None, "BURGLARY", "PROPERTY", None, None, lat, lon, 0))
        with tempfile.TemporaryDirectory() as directory, patch.object(
                conn, "DATABASE", Path(directory) / "scan.db"):
            seed.run()
            with session() as db:
                db.execute("INSERT INTO snapshots VALUES (?,?,?,?)",
                           (snapshot, "injected", len(rows), "published"))
                db.executemany(
                    "INSERT INTO grid_cells (ds,cell,lat,lon,boundary,area_m2) VALUES (?,?,?,?,?,?)",
                    ((DS, f"cell-{i:02d}", lat, lon, "{}", 1.0)
                     for i, (lat, lon) in enumerate(coordinates, 1)),
                )
                db.executemany("INSERT INTO incidents VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)", rows)
            result = scan.run(cutoff=origin)
            self.assertTrue(result["clusters"])
            top = result["clusters"][0]
            self.assertLessEqual(top["t_start"], stamp(outbreak))
            self.assertGreaterEqual(top["t_end"], stamp(outbreak + timedelta(weeks=1)))
            self.assertIn("cell-07", top["cells"])
            self.assertLess(top["p_value"], 0.05)
            self.assertGreater(top["rr"], 2)
            self.assertEqual(result, scan.run(cutoff=origin))
            status, saved = _route("GET", "/api/v1/scan", {}, None)
            self.assertEqual(status, 200)
            self.assertEqual(len(saved["items"]), len(result["clusters"]))
            self.assertEqual(saved["items"][0]["cells"], top["cells"])
            self.assertEqual(_route("POST", "/api/v1/scan", {}, {})[0], 401)
        print(f"scan injected cluster={top['cells'][0]} obs={top['observed']} "
              f"exp={top['expected']:.3f} rr={top['rr']:.3f} p={top['p_value']:.4f}")

    def test_registry_prune_preserves_active_and_latest_history(self):
        from jobs.registry import prune
        with tempfile.TemporaryDirectory() as temp,patch.object(conn,"DATABASE",Path(temp)/"registry.db"):
            with session() as db:
                db.executescript((ROOT/"db/schema.sql").read_text(encoding="utf8"))
                db.executemany("""INSERT INTO model_registry(ds,version,family,active,created_at,metrics)
                    VALUES(?,?,'m0',?,?,'{}')""", [
                    (DS,f"v{i}",i==1,f"2026-01-0{i}") for i in range(1,6)
                ]+[("OTHER","v2",1,"2026-01-01")])
                db.executemany("INSERT INTO model_activations VALUES(?,?,?,'2026-01-05',NULL)",
                               [(DS,i,v) for i,v in enumerate(
                                   ("v1","v2","v4","v5","v4","v1","orphan"),1)]
                               +[("OTHER",1,"v2")])
            prune()
            with session() as db:
                self.assertEqual(db.execute("SELECT count(*) FROM model_registry WHERE ds=?",(DS,))
                                 .fetchone()[0],5)
                self.assertEqual(db.execute("SELECT count(*) FROM model_activations WHERE ds=?",(DS,))
                                 .fetchone()[0],7)
            prune(apply=True)
            prune(apply=True)
            with session() as db:
                self.assertEqual([tuple(r) for r in db.execute(
                    "SELECT version,active FROM model_registry WHERE ds=? ORDER BY version",(DS,))],
                    [("v1",1),("v4",0),("v5",0)])
                self.assertEqual([tuple(r) for r in db.execute(
                    "SELECT seq,version FROM model_activations WHERE ds=? ORDER BY seq",(DS,))],
                    [(4,"v5"),(5,"v4"),(6,"v1")])
                self.assertEqual(db.execute("SELECT count(*) FROM model_registry WHERE ds='OTHER'")
                                 .fetchone()[0],1)
                self.assertEqual(db.execute("SELECT count(*) FROM model_activations WHERE ds='OTHER'")
                                 .fetchone()[0],1)

    def test_rollback_follows_activation_history(self):
        admin=_TOKENS.get(str(conn.DATABASE)) or login("admin","admin123")
        models=_route("GET","/api/v1/models",{},None)[1]["items"]
        families={}
        for row in models:
            families.setdefault(row["family"],row["version"])
        first,second=families["m0"],families["m1a"]
        for version in (first,second):
            status,_=_route("POST",f"/api/v1/models/{version}/activate",{},{'force':True},admin)
            self.assertEqual(status,200,version)
        status,result=_route("POST","/api/v1/models/x/rollback",{},{},admin)
        self.assertEqual(status,200,result)
        self.assertEqual(result["activated"],first)
        self.assertEqual(result["previous"],second)
        print(f"rollback {second} -> {first}")

    def test_ownership_between_dispatchers(self):
        from db.auth import create_user,hash_password
        src=conn.DATABASE
        with tempfile.TemporaryDirectory() as temp,patch.object(conn,"DATABASE",Path(temp)/"own.db"):
            seed.run()
            with session() as db:
                db.execute("UPDATE users SET must_change=0")
                if db.execute("SELECT 1 FROM users WHERE name='disp2'").fetchone() is None:
                    create_user(db,"disp2","disp2345","dispatcher",must_change=0)
                db.execute("ATTACH DATABASE ? AS original",(str(src),))
                for table in ("snapshots","grid_cells"):
                    cols=",".join(r[1] for r in db.execute(f"PRAGMA main.table_info({table})"))
                    db.execute(f"INSERT INTO main.{table}({cols}) SELECT {cols} FROM original.{table}")
                cell=db.execute("SELECT cell,beat FROM main.grid_cells LIMIT 1").fetchone()
                shift=stamp(conn.now())
                db.execute("INSERT INTO alerts VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                           (DS,"own-fixture",cell["cell"],"own-rule","TRIGGERED",3,cell["beat"],
                            stamp(conn.now()+timedelta(hours=2)),"{}",
                            json.dumps({"cutoff":shift,"shift_start":shift,
                                        "cell":cell["cell"]}),1))
                db.execute("INSERT INTO alert_events VALUES(?,?,?,?,?,?,?,?,?)",
                           (DS,"own-fixture",1,stamp(),"fixture","TRIGGER",None,"TRIGGERED","{}"))
            token1=login("disp1","disp123")
            token2=login("disp2","disp2345")
            url="/api/v1/alerts/own-fixture"
            status,result=_route("POST",url+"/transition",{},
                                 {"action":"ASSIGN","expected_revision":1},token1)
            self.assertEqual(status,200,result)
            self.assertEqual(result["owner"],"disp1")
            denied=_route("POST",url+"/transition",{},
                          {"action":"ACKNOWLEDGE","expected_revision":2},token2)
            self.assertEqual(denied[0],403)
            mine=_route("POST",url+"/transition",{},
                        {"action":"ACKNOWLEDGE","expected_revision":2},token1)
            self.assertEqual(mine[0],200,mine)
            _TOKENS.clear()
            print("owner=disp1 -> disp2 403, disp1 200")

    def test_write_retry_under_lock(self):
        """A writer must wait for a held lock instead of raising database is locked."""
        import threading
        import time
        from db.conn import connect,write
        with session() as db:
            self.assertLessEqual(db.execute("PRAGMA busy_timeout").fetchone()[0],10000)
        hold=connect()
        hold.execute("BEGIN IMMEDIATE")
        hold.execute("UPDATE alerts SET owner=owner WHERE rowid=1")
        done={}
        def worker():
            try:
                with write() as db:
                    db.execute("UPDATE alerts SET owner=owner WHERE rowid=1")
                done["ok"]=True
            except Exception as exc:  # noqa: BLE001
                done["err"]=repr(exc)
        thread=threading.Thread(target=worker)
        thread.start()
        time.sleep(0.6)
        hold.commit()
        hold.close()
        thread.join(timeout=30)
        self.assertTrue(done.get("ok"),done)
        print("concurrent writer waited and committed:",done)

    def test_07_08_routes(self):
        for path in ("/health","/api/v1/meta","/","/map.html"):
            status,result=route("GET",path,{},None)
            self.assertEqual(status,200,result)
            if path=="/health":
                self.assertEqual(result["db"],"ok")
                print(path,status,"db="+result["db"])
            elif path.endswith("meta"):
                self.assertEqual(result["nowcast"],"unavailable")
                print(path,status,json.dumps(result,ensure_ascii=False))
            else:
                html=Path(result["_file"]).read_text(encoding="utf8")
                labels=["本班次布防建议","进行中与待处置"] if path=="/" else ["班次风险地图","vendor/maplibre-gl.js","/web/map.js"]
                for label in labels:
                    self.assertIn(label,html)
                print(path,status," ".join(labels))
        risks=route("GET","/api/v1/risk",{},None)[1]["items"]
        self.assertEqual(len(risks),12)
        cell=route("GET","/api/v1/cells/"+risks[0]["cell"],{},None)[1]
        self.assertEqual(len(cell["trend"]),28)
        features=route("GET","/tiles/basemap.geojson",{},None)[1]["features"]
        self.assertEqual(sum(f["properties"]["kind"]=="grid" and f["geometry"]["type"]=="Polygon" for f in features),884)
        print("top=12 trend_days=28 geojson_polygons=884")

    def test_10_offline(self):
        files=[p for p in (ROOT/"web").rglob("*") if p.suffix in (".html",".css",".js")]
        import hashlib
        import re
        vendor_hashes={"maplibre-gl.js":"be9633c4d870e26fb37f1cfe5c5a77181667114003ea16207ac7850d8da8add1",
                       "maplibre-gl.css":"576b085fdd9487a65a19215328c1e086c07ce5bf6da09b666b3806d3d008dae9"}
        documentation={"https://maplibre.org/","https://github.com/mapbox/mapbox-gl-js/issues/2907",
                       "https://github.com/maplibre/maplibre-gl-js/blob/v4.7.1/LICENSE.txt"}
        seen=set()
        for p in files:
            vendor=p.parent.name=="vendor"
            if vendor:
                self.assertEqual(hashlib.sha256(p.read_bytes()).hexdigest(),vendor_hashes[p.name])
            content=p.read_text(encoding="utf8")
            for url in re.findall(r"""https?://[^\s"'<>]+""",content):
                self.assertTrue(url.startswith("http://www.w3.org/") or (vendor and url in documentation),(p.name,url))
                seen.add(url)
            if "data:" in content:
                seen.add("data:")
        print("offline files="+str(len(files))+" external_resource_matches=0")
        print("exemptions:",*sorted(seen))

    def test_model_known_answers(self):
        self.assertEqual(pai([10,0,0,0],[.9,.5,.3,.1],.25)["pai"],4)
        self.assertEqual([kernel(x,TIME) for x in (3,7,14,15)],[6.07,3.58,2.55,0])
        self.assertAlmostEqual(kernel(300,SPACE),.395)
        self.assertEqual(interval(1),(0,2))
        self.assertEqual(interval(0),(0,0))
