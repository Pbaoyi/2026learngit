"""Fit the rolling backtest and register model versions."""
import json

from db.conn import DS, log_job, session, stamp
from jobs import evaluate as evaluate_job

FAMILIES = ("m0", "m1a", "m1m", "m1rs")
KEEP = ("pai1", "pai5", "pai10", "pai20",
        "precision1", "precision5", "precision10", "precision20", "auc",
        "coverage0.8", "coverage0.95", "width0.8", "width0.95",
        "theory0.8", "theory0.95", "singleton0.8", "pit_max_pp")


def _fits(spec, family):
    fits = spec.get("fits")
    if isinstance(fits, dict):
        return [fits[family]] if family in fits else []
    if isinstance(fits, list):
        return [f for f in fits if isinstance(f, dict) and f.get("family") == family]
    return []


def _mean(values):
    values = [v for v in values if v is not None]
    return sum(values) / len(values) if values else None


def _rs_coefficients(betas):
    """Average the per-fold IRLS beta vectors so the version is reproducible."""
    if not betas:
        return None
    width = min(len(b) for b in betas)
    return json.dumps({"beta": [_mean([b[i] for b in betas]) for i in range(width)],
                       "folds": len(betas)})


def register(db, run_id, metrics, spec, started, finished, only=None):
    created = []
    for family in FAMILIES:
        if only and family != only:
            continue
        m = metrics.get(family)
        if not m:
            continue
        fits = _fits(spec, family)
        version = f"{family}.{run_id[:8]}"
        starts = [f.get("fit_start") for f in fits if f.get("fit_start")]
        ends = [f.get("fit_end_exclusive") for f in fits if f.get("fit_end_exclusive")]
        betas = [f["beta"] for f in fits if isinstance(f.get("beta"), list)]
        payload = {k: m[k] for k in KEEP if k in m}
        payload.update(folds=len(fits),
                       alphas=[f.get("alpha") for f in fits],
                       gammas=[f.get("gamma") for f in fits])
        db.execute("INSERT OR REPLACE INTO model_registry VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                   (DS, version, family,
                    _mean([f.get("alpha") for f in fits]),
                    _mean([f.get("gamma") for f in fits]),
                    _rs_coefficients(betas),
                    min(starts) if starts else started,
                    max(ends) if ends else finished,
                    json.dumps(payload), json.dumps(m.get("pit")) if m.get("pit") else None,
                    run_id, 0, stamp()))
        created.append({"version": version, "family": family,
                        "pai10": payload.get("pai10"), "coverage80": payload.get("coverage0.8")})
    return created


def run(only=None):
    started = stamp()
    result = evaluate_job.run()
    run_id = result["run_id"]
    with session() as db, log_job(db, "train") as log:
        row = db.execute("SELECT metrics,spec FROM backtest_runs WHERE ds=? AND run_id=?",
                         (DS, run_id)).fetchone()
        metrics = json.loads(row["metrics"])
        spec = json.loads(row["spec"])
        created = register(db, run_id, metrics, spec, started, stamp(), only)
        if not created:
            raise ValueError("回测没有产出任何模型指标" + (f"（family={only}）" if only else ""))
        bootstrapped = None
        if db.execute("SELECT 1 FROM model_registry WHERE ds=? AND active=1", (DS,)).fetchone() is None:
            best = max(created, key=lambda r: r["pai10"] or 0)
            db.execute("UPDATE model_registry SET active=1 WHERE ds=? AND version=?",
                       (DS, best["version"]))
            seq = db.execute("SELECT COALESCE(max(seq),0)+1 FROM model_activations WHERE ds=?",
                             (DS,)).fetchone()[0]
            db.execute("INSERT INTO model_activations VALUES(?,?,?,?,?)",
                       (DS, seq, best["version"], stamp(), "train"))
            bootstrapped = best["version"]
            log["bootstrapped_active"] = bootstrapped
        log.update(run_id=run_id, versions=created)
        return log
