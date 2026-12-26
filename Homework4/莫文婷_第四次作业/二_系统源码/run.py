import argparse
import importlib
import json
import sys
from time import perf_counter

from db.conn import ROOT, session

STEPS = {"init": "db.seed", "ingest": "jobs.ingest", "grid": "jobs.grid",
         "rs_features": "jobs.rs_features", "kde": "jobs.kde", "train": "jobs.train",
         "infer": "jobs.infer", "alerts": "jobs.alerts", "evaluate": "jobs.evaluate"}
COMMANDS = tuple(STEPS) + ("expire-stale", "watch", "daemon", "demo", "check", "serve", "test",
                           "registry-prune", "deploy", "scan", "import", "sync")
DEMO = ("init", "ingest", "grid", "rs_features", "kde", "train", "infer", "alerts", "evaluate")


def step(name):
    return importlib.import_module(STEPS[name]).run()


def summary():
    with session() as db:
        counts = {t: db.execute(f"SELECT count(*) FROM {t}").fetchone()[0]
                  for t in ("incidents", "grid_cells", "shift_risk", "cell_kde",
                            "alerts", "alert_events", "model_registry")}
        models = [dict(r) for r in db.execute(
            "SELECT version,family,active,json_extract(metrics,'$.pai10') AS pai10,"
            "json_extract(metrics,'$.\"coverage0.8\"') AS cov80 FROM model_registry "
            "ORDER BY created_at DESC,version")]
        active = next((m for m in models if m["active"]), None)
        open_alerts = db.execute("SELECT count(*) FROM alerts WHERE state='TRIGGERED'").fetchone()[0]
    return {"counts": counts, "active_model": active, "open_alerts": open_alerts, "models": models}


def _scan_weeks(value):
    from jobs.scan import validate_weeks
    try:
        return validate_weeks(int(value))
    except ValueError:
        raise argparse.ArgumentTypeError("weeks 必须在 1 到 26 之间") from None


def main():
    parser = argparse.ArgumentParser(description="芝加哥报案时空研判平台")
    parser.add_argument("command", choices=COMMANDS)
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--interval", type=int, default=20)
    parser.add_argument("--rounds", type=int, default=0)
    parser.add_argument("--model", choices=("m0", "m1a", "m1m", "m1rs"), default=None)
    parser.add_argument("--yes", action="store_true", help="执行 registry-prune 清理")
    parser.add_argument("--units", default=12)
    parser.add_argument("--radius", default=800)
    parser.add_argument("--shift-start")
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--weeks", type=_scan_weeks, choices=range(1, 27), metavar="1..26", default=12)
    parser.add_argument("--sims", type=int, default=99)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--dataset", default="chicago_crime")
    parser.add_argument("--file")
    parser.add_argument("--url")
    parser.add_argument("--contract")
    parser.add_argument("--snapshot-at")
    parser.add_argument("--limit", type=int)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--publish", action="store_true")
    args = parser.parse_args()
    cmd = args.command
    if cmd in ("import", "sync"):
        from jobs.importer import run
        def execute():
            return run(args.dataset, args.file, args.snapshot_at, args.limit,
                       args.dry_run, args.publish, contract_path=args.contract, url=args.url)

        if cmd == "sync":
            from time import sleep
            if args.rounds < 0 or args.interval < 0 or (args.dry_run and args.publish):
                parser.error("轮数和间隔不得为负，试跑和发布不能同时指定")
            failed = False
            for number in range(1, (args.rounds or 1) + 1):
                if number > 1:
                    sleep(args.interval)
                prefix = f"sync round={number} dataset={args.dataset}"
                try:
                    result = execute()
                    print(prefix, f"imported={result['rows_imported']} cursor={result['cursor'] or '-'} "
                          f"status={result['status']}", flush=True)
                except Exception as exc:
                    failed = True
                    print(prefix, "imported=0 cursor=- status=error 同步失败", str(exc), flush=True)
            return int(failed)
        try:
            result = execute()
        except (ValueError, OSError) as exc:
            parser.error(str(exc))
        print(("import dataset={dataset_id} rows={rows_read} imported={rows_imported} "
               "duplicate={rows_duplicate} rejected={rows_rejected} snapshot={snapshot_at} "
               "note={note} dry_run={dry_run} source={source} url={url}").format(**result))
        return 0
    if cmd == "registry-prune":
        from jobs.registry import prune
        prune(args.yes)
        return 0

    if cmd == "serve":
        from server import serve
        serve(args.port)
        return 0
    if cmd == "test":
        import unittest
        suite = unittest.defaultTestLoader.discover(str(ROOT / "tests"))
        return int(not unittest.TextTestRunner(verbosity=2).run(suite).wasSuccessful())
    if cmd == "deploy":
        from jobs.deploy import run
        try:
            result = run(args.units, args.radius, shift_start=args.shift_start)
        except ValueError as exc:
            parser.error(str(exc))
        if args.json:
            print(json.dumps(result, ensure_ascii=False))
        else:
            rank, greedy, random = (result["methods"][name]["covered"]
                                    for name in ("rank", "greedy", "random"))
            pct = result["improvement"]["greedy_vs_rank_pct"]
            print(f"deploy units={result['units']:g} radius={result['radius_m']:g} "
                  f"rank={rank:.6f} greedy={greedy:.6f} random={random:.6f} 提升={pct:.2f}%")
        return 0
    if cmd == "scan":
        from jobs.scan import run
        started = perf_counter()
        try:
            result = run(args.weeks, args.sims, args.seed)
        except ValueError as exc:
            parser.error(str(exc))
        clusters = result["clusters"]
        if clusters:
            top = clusters[0]
            detail = (f"cell={top['cells'][0]} 观测={top['observed']} "
                      f"期望={top['expected']:.3f} RR={top['rr']:.3f} p={top['p_value']:.4f}")
        else:
            detail = "cell=— 观测=— 期望=— RR=— p=—"
        print(f"scan clusters={len(clusters)} 最强簇 {detail} 耗时={perf_counter()-started:.3f}s")
        print(f"scan candidates={result['candidates']} unique_cylinders={result['unique_cylinders']} "
              f"sims={result['sims']} skipped_degenerate={result['skipped_degenerate']}")
        return 0
    if cmd == "check":
        with session() as db:
            for row in db.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name"):
                print(row[0], db.execute('SELECT count(*) FROM "' + row[0] + '"').fetchone()[0])
        return 0
    if cmd == "expire-stale":
        from jobs.alerts import expire_stale
        r = expire_stale()
        print(f"expired={r['expired']} current_version={r['current_version']} "
              f"cells={r['cells']} unknown_version={r['unknown_version']}")
        return 0
    if cmd == "watch":
        from jobs.watch import run
        run(args.interval, args.rounds or None)
        return 0
    if cmd == "daemon":
        from jobs.daemon import run
        return run(args.interval)
    if cmd == "demo":
        results = {}
        for name in DEMO:
            results[name] = step(name)
            print(name, results[name], flush=True)
        alerts = results.get("alerts") or {}
        print(f"alerts_summary created={alerts.get('created')} merged={alerts.get('merged')} "
              f"all_when={alerts.get('all_when')}", flush=True)
        print("summary", summary())
        return 0
    if cmd == "train" and args.model:
        from jobs.train import run as train
        print("train", train(args.model), flush=True)
        return 0
    print(cmd, step(cmd), flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
