"""Evaluate frozen weekly forecasts using only pre-origin training observations."""
from collections import Counter, defaultdict
from datetime import timedelta
import hashlib
import json
import math
from random import Random
from statistics import fmean, median
from uuid import uuid4

from crimew.metrics import pai
from db.conn import DS, cutoff, latest, stamp, session, log_job
from jobs.calibration import Replay, WEEK, TYPES, fit, ensure_registry
from jobs.infer import TARGET, equal_tail_interval, interval, spatial_index

PERCENT = (1, 5, 10, 20)
MODELS = ("m0", "m1a", "m1m", "m1rs")


def poisson_mass(k, mean):
    if mean == 0:
        return float(k == 0)
    return math.exp(-mean+k*math.log(mean)-math.lgamma(k+1))


def poisson_cdf(k, mean):
    if k < 0:
        return 0.
    if mean > 700:
        return min(1., math.fsum(poisson_mass(i, mean) for i in range(k+1)))
    mass = total = math.exp(-mean)
    for i in range(1, k+1):
        mass *= mean/i
        total += mass
    return min(1., total)


def auc(truth, scores):
    groups = defaultdict(lambda: [0, 0])
    for y, s in zip(truth, scores):
        groups[s][int(y > 0)] += 1
    negatives = wins = positives = 0
    for s in sorted(groups):
        n, p = groups[s]
        wins += p*(negatives+n/2)
        negatives += n
        positives += p
    return wins/(negatives*positives) if negatives and positives else None


TEMPORAL = ("m0", "m1a", "m1m")


def temporal_summary(histories, reference):
    names = [f"{kind}_{model}" for kind in ("fixed","actual") for model in TEMPORAL]
    strata = defaultdict(list)
    per_cell = {}
    split = median(reference.values())
    for cell, rows in histories.items():
        counts, *predictions = zip(*rows)
        if len(counts) != 126:
            raise ValueError("Expected 126 held-out shifts per cell")
        threshold = median(counts)
        labels = [count > threshold for count in counts]
        pairs = sum(labels)*(len(labels)-sum(labels))
        values = {name:auc(labels,pred) for name,pred in zip(names,predictions)}
        per_cell[cell] = dict(n=len(rows), positives=sum(labels), median=threshold, pairs=pairs, auc=values)
        if pairs:
            row = (pairs,values)
            strata["all"].append(row)
            strata["high" if reference[cell]>=split else "low"].append(row)
    summary = {}
    for group, records in strata.items():
        total = sum(pairs for pairs,_ in records)
        scores = {name:sum(pairs*values[name] for pairs,values in records)/total for name in names}
        if scores["fixed_m0"] != .5:
            raise AssertionError("Constant within-cell baseline must have AUC 0.5")
        summary[group] = dict(cells=len(records), rows=126*len(records), pairs=total, auc=scores)
        print("within_cell", group, summary[group], flush=True)
    return dict(summary=summary, per_cell=per_cell)


def run():
    with session() as db, log_job(db, "evaluate") as log:
        ensure_registry(db)
        origin = cutoff(db)
        days = {r[0] for r in db.execute("SELECT DISTINCT substr(event_at,1,10) FROM incidents WHERE ds=? AND snapshot_at=?", (DS,latest(db)))}
        end = origin - timedelta(days=origin.weekday())
        folds = []
        while len(folds)<6 and stamp(end)[:10]>min(days):
            end -= WEEK
            if all(stamp(end+timedelta(days=i))[:10] in days for i in range(7)):
                folds.append(end)
        if len(folds)!=6:
            raise ValueError("Six complete test weeks required")
        folds.reverse()
        replay = Replay(db, spatial_index(db), folds[0]-4*WEEK, folds[-1]+WEEK)
        rng = Random(42)
        values = defaultdict(list)
        hist = {name:[0]*10 for name in MODELS}
        coverage = Counter()
        widths = Counter()
        bands = ("[0,.1)", "[.1,.2)", "[.2,.5)", "[.5,1)", "[1,5)", ">=5")
        histories = defaultdict(list)
        failures = []
        strata = Counter()
        nrows = 0
        fits = []
        for start in folds:
            calibrated, mult, rs, scales = fit(replay, start)
            base, shifts = replay.week(start)
            if start == folds[0]:
                reference = base.copy()
            first = db.execute("SELECT min(event_at) FROM incidents WHERE ds=? AND snapshot_at=? AND event_at<? AND " + TARGET, (DS,latest(db),stamp(start))).fetchone()[0]
            static = dict(version="m0", family="m0", alpha=0, beta=None, fit_start=first, fit_end_exclusive=stamp(start))
            fits.extend((static, calibrated, mult, rs))
            print("fold", stamp(start), "m0 since", first, "inner", calibrated["fit_start"], "alpha", calibrated["alpha"], "alpha_lower_bound", calibrated["lower_bound"], "gamma", mult["gamma"], "beta", rs["beta"], flush=True)
            mid = median(base.values())
            groups = {label:[i for i,c in enumerate(replay.cells) if (base[c]>=mid)==high] for label,high in (("high",True),("low",False))}
            for at, rows in shifts:
                truth = [y for _,_,y in rows]
                b = [s for s,_,_ in rows]
                nr = [calibrated["alpha"]*u for _,u,_ in rows]
                scores = dict(random=[rng.random() for _ in rows], historical=list(base.values()),
                              last_week=[replay.truth[at-WEEK][c] for c in replay.cells],
                              m0=b, m1a=[s+n for s,n in zip(b,nr)],
                              m1m=[s*(1+mult["gamma"]*u/mult["mean_u"]) if mult["mean_u"] else s for s,u,_ in rows],
                              m1rs=[s*z+n for s,z,n in zip(b,scales,nr)])
                for i,cell in enumerate(replay.cells):
                    raw = rows[i][1]
                    factor = 1+mult["gamma"]*raw/mult["mean_u"] if mult["mean_u"] else 1.
                    fixed = reference[cell]
                    histories[cell].append((truth[i],fixed,fixed+nr[i],fixed*factor,
                                            *(scores[key][i] for key in TEMPORAL)))
                uniform = [(int.from_bytes(hashlib.sha256(f"42|{stamp(at)}|{c}".encode()).digest()[:8],"big")+.5)/2**64 for c in replay.cells]
                nrows += len(rows)
                for name, pred in scores.items():
                    for p in PERCENT:
                        metric = pai(truth,pred,p/100)
                        if metric["pai"] is not None:
                            for key in ("pai","precision"):
                                values[name,key+str(p)].append(metric[key])
                    roc = auc(truth,pred)
                    if roc is not None:
                        values[name,"auc"].append(roc)
                    if name not in MODELS:
                        continue
                    for y, mean, u in zip(truth,pred,uniform):
                        pit = poisson_cdf(y-1,mean)+u*poisson_mass(y,mean)
                        hist[name][min(9,int(10*pit))] += 1
                        for level in (.8,.95):
                            lo, hi = interval(mean, level)
                            coverage[name,level] += lo<=y<=hi
                            widths[name,level] += hi-lo
                            probability = poisson_cdf(hi,mean)-poisson_cdf(lo-1,mean)
                            coverage[name,level,"theory"] += probability
                            coverage[name,level,"singleton"] += lo==hi
                            band = bands[sum(mean>=cut for cut in (.1,.2,.5,1,5))]
                            strata[name,level,band,"n"] += 1
                            strata[name,level,band,"hits"] += lo<=y<=hi
                            strata[name,level,band,"width"] += hi-lo
                            lo, hi = equal_tail_interval(mean, level)
                            coverage[name,level,"equal_tail"] += lo<=y<=hi
                            widths[name,level,"equal_tail"] += hi-lo
                    for label,indices in groups.items():
                        val = pai([truth[i] for i in indices],[pred[i] for i in indices],.1)["pai"]
                        if val is not None:
                            values[name,label].append(val)
                    for label in TYPES:
                        val = pai([replay.by_type[at,label][c] for c in replay.cells],pred,.1)["pai"]
                        if val is not None:
                            values[name,label].append(val)
        metrics = {}
        for name in scores:
            m = {k:fmean(v) for (model,k),v in values.items() if model==name}
            if name in MODELS:
                m["pit"] = hist[name]
                for level in (.8,.95):
                    m[f"coverage{level}"] = coverage[name,level]/nrows
                    m[f"width{level}"] = widths[name,level]/nrows
                    m[f"equal_tail_coverage{level}"] = coverage[name,level,"equal_tail"]/nrows
                    m[f"equal_tail_width{level}"] = widths[name,level,"equal_tail"]/nrows
                    m[f"theory{level}"] = coverage[name,level,"theory"]/nrows
                    m[f"singleton{level}"] = coverage[name,level,"singleton"]/nrows
                    report = {}
                    for band in bands:
                        n = strata[name,level,band,"n"]
                        hits = strata[name,level,band,"hits"]
                        report[band] = dict(n=n, coverage=hits/n if n else None,
                                            width=strata[name,level,band,"width"]/n if n else None)
                        if band in bands[-2:] and n and hits < n*level:
                            failures.append(f"{name} {band} {level:.0%} HDR coverage {hits/n:.4%}")
                    m[f"hdr_by_lambda{level}"] = report
                    print(f"{name} {level:.0%} HDR observed={m[f'coverage{level}']:.4%} "
                          f"theoretical={m[f'theory{level}']:.4%} singleton={m[f'singleton{level}']:.4%}")
                m["pit_max_pp"] = max(abs(100*c/nrows-10) for c in hist[name])
                if m["pit_max_pp"] > 1:
                    failures.append(f"{name} PIT max deviation {m['pit_max_pp']:.4f} pp")
            metrics[name] = m
            print(name, json.dumps(m), flush=True)
        print("model level equal_tail_coverage HDR_coverage equal_tail_width HDR_width")
        for name in MODELS:
            for level in (.8,.95):
                m = metrics[name]
                print(name, level, *(f"{m[key+str(level)]:.6f}" for key in
                                     ("equal_tail_coverage","coverage","equal_tail_width","width")))
        metrics["within_cell"] = temporal_summary(histories,reference)
        rid = uuid4().hex
        spec = dict(folds=list(map(stamp,folds)), fits=fits, seed=42, cutoff=stamp(origin), rows_per_model=nrows)
        db.execute("INSERT INTO backtest_runs VALUES(?,?,?,?,?,?)",(DS,rid,json.dumps(spec),"ok",json.dumps(metrics),stamp()))
        log.update(run_id=rid, rows=nrows, m1a_gain=metrics["m1a"]["pai10"]-metrics["m0"]["pai10"],
                   m1m_gain=metrics["m1m"]["pai10"]-metrics["m0"]["pai10"],
                   rs_gain=metrics["m1rs"]["pai10"]-metrics["m1a"]["pai10"])
        log["calibration_failures"] = failures
        for failure in failures:
            print("FAIL:", failure)
        return log

