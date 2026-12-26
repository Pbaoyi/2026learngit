"""Shared event-time forecasting functions. All datetimes are Chicago wall times."""
from collections import Counter,defaultdict
from contextlib import nullcontext
from datetime import datetime,timedelta
import json
import math
from statistics import correlation, fmean, median
from db.conn import DS,cutoff,latest,stamp,session,log_job


TIME=((3,6.07),(7,3.58),(14,2.55))
SPACE=((100,1.),(200,.56),(400,.23),(800,.19))
TARGET="time_suspect=0 AND primary_type!='DECEPTIVE PRACTICE'"

def distance(a,b,c,d):
    angle=math.radians
    h=math.sin(angle(c-a)/2)**2+math.cos(angle(a))*math.cos(angle(c))*math.sin(angle(d-b)/2)**2
    return 12742017.6*math.asin(math.sqrt(min(1,h)))

def kernel(x,knots):
    if x<=knots[0][0]:
        return knots[0][1]
    for (a,y),(b,z) in zip(knots,knots[1:]):
        if x<=b:
            return y+(z-y)*(x-a)/(b-a)
    return 0.

def spatial_index(db):
    grid=list(db.execute("SELECT * FROM grid_cells WHERE ds=? ORDER BY cell",(DS,)))
    if not grid:
        raise ValueError("请先导入网格")
    nearby={}
    for src in grid:
        ring=json.loads(src["boundary"])["coordinates"][0]
        radius=max(distance(src["lat"],src["lon"],y,x) for x,y in ring)
        nearby[src["cell"]]=[r for r in grid if abs(src["lat"]-r["lat"])*110000<=radius+801
            and distance(src["lat"],src["lon"],r["lat"],r["lon"])<=radius+801]
    return grid,nearby

def prepare(db,index,origin):
    grid,nearby=index
    snap=latest(db)
    where=" FROM incidents WHERE ds=? AND snapshot_at=? AND event_at<? AND "+TARGET
    args=(DS,snap,stamp(origin))
    counts=dict(db.execute("SELECT h3_r8,count(*)"+where+" GROUP BY h3_r8",args))
    if not counts:
        raise ValueError("预测起点之前没有可信班次记录")
    total=sum(counts.values())
    first=db.execute("SELECT min(event_at)"+where,args).fetchone()[0]
    day=datetime.fromisoformat(first).replace(hour=0,minute=0,second=0)
    exposures=Counter()
    while day<origin:
        exposures[day.weekday()*3+day.hour//8]+=1
        day+=timedelta(hours=8)
    shifts=sum(exposures.values())
    freq=dict(db.execute("""SELECT ((CAST(strftime('%w',event_at) AS INTEGER)+6)%7)*3+
        CAST(substr(event_at,12,2) AS INTEGER)/8 AS slot,count(*)"""+where+" GROUP BY slot",args))
    factors=[freq.get(i,0)*shifts/(exposures[i]*total) if exposures[i] else 0 for i in range(21)]
    near=defaultdict(list)
    for r in db.execute("SELECT h3_r8,lat,lon,primary_type,category,event_at"+where+" AND event_at>=?",(*args,stamp(origin-timedelta(days=14)))):
        amp=1. if r["primary_type"] in ("BURGLARY","MOTOR VEHICLE THEFT","MOTOR_VEHICLE_THEFT") else {"STREET":.33,"VIOLENT":.22}.get(r["category"],0.)
        if not amp:
            continue
        age=(origin-datetime.fromisoformat(r["event_at"])).total_seconds()/86400
        for g in nearby[r["h3_r8"]]:
            d=distance(g["lat"],g["lon"],r["lat"],r["lon"])
            if d<=800:
                near[g["cell"]].append((age,amp*kernel(d,SPACE)))
    return {g["cell"]:counts.get(g["cell"],0)/shifts for g in grid},factors,near

def forecast(prepared,origin,n):
    base,factors,near=prepared
    for j in range(n):
        start=origin+timedelta(hours=8*j)
        factor=factors[start.weekday()*3+start.hour//8]
        rows={}
        for cell,mu in base.items():
            shift=mu*(factor-1)
            nr=sum(w*kernel(age+j/3,TIME) for age,w in near[cell])
            rows[cell]=(mu,shift,nr)
        yield start,rows

def equal_tail_interval(mean, level=.8):
    if mean==0:
        return 0,0
    # Start in the lower tail for large means to avoid underflow at zero.
    k=max(0,int(mean-12*math.sqrt(mean)-12))
    probability=math.exp(-mean+k*math.log(mean)-math.lgamma(k+1))
    cumulative=probability
    lower=None
    while True:
        if lower is None and cumulative>=(1-level)/2:
            lower=k
        if cumulative>=(1+level)/2:
            return lower,k
        k+=1
        probability*=mean/k
        cumulative+=probability

def interval(mean, level=.8):
    """Shortest contiguous Poisson interval, preferring the lowest left endpoint."""
    if not math.isfinite(mean) or mean < 0 or not 0 < level < 1:
        raise ValueError("Expected finite mean >= 0 and 0 < level < 1")
    if mean == 0:
        return 0, 0
    mode = int(mean)
    masses = [0.] * (mode+1)
    masses[mode] = math.exp(-mean+mode*math.log(mean)-math.lgamma(mode+1))
    for k in range(mode, 0, -1):
        masses[k-1] = masses[k]*k/mean
    mass = 0.
    right = -1
    discarded = 0.
    best = None
    for left, left_mass in enumerate(masses):
        if discarded > 1-level:
            break
        while mass < level:
            right += 1
            if right == len(masses):
                masses.append(masses[-1]*mean/right)
            if masses[right] == 0 and right > mode:
                return best
            mass += masses[right]
        if best is None or right-left < best[1]-best[0]:
            best = (left,right)
        if right == left:
            break
        discarded += left_mass
        mass -= left_mass
    return best


def run(origin=None,watch_interval=None,*,db=None):
    # Hold the write lock before reading the active model. A joint activation and
    # inference supplies its own transaction so the forecast and switch commit together.
    with (session() if db is None else nullcontext(db)) as connection:
        if not connection.in_transaction:
            connection.execute("BEGIN IMMEDIATE")
        return _predict(connection,origin,watch_interval)


def _predict(db,origin,watch_interval):
    with log_job(db,"infer") as log:
        origin=origin or cutoff(db)
        from jobs.calibration import Replay, fit, ensure_registry
        replay = Replay(db, spatial_index(db), origin-timedelta(days=28), origin)
        fit_info = fit(replay, origin, rs=False)
        ensure_registry(db)
        active = registry_model(db)
        alpha = active["alpha"] if active and active["alpha"] is not None else fit_info["alpha"]
        gamma = active["gamma"] if active and active["gamma"] is not None else 0.0
        family = active["family"] if active else "m1a"
        version = active["version"] if active else fit_info["version"]
        prepared=prepare(db,replay.index,origin)
        rs_multiplier = rs_factor(db, active)
        total=0
        scores, contributions, ratios = [], [], []
        for start,cells in forecast(prepared,origin,24):
            rows=[]
            ranked = sorted(row[2] for row in cells.values())
            percentiles = {u:rank/len(ranked) for rank,u in enumerate(ranked,1)}
            mean_u = sum(ranked)/len(ranked) if ranked else 0.0
            for cell,(mu,shift,u_raw) in cells.items():
                static = mu
                near = (alpha*u_raw) if family in ("m1a","m1rs") else 0.0
                if family == "m0":
                    score = mu+shift
                elif family == "m1m":
                    # Multiplicative hazard: the kernel reweights the whole rate.
                    v = (u_raw/mean_u) if mean_u else 0.0
                    score = (mu+shift)*(1.0+gamma*v)
                else:
                    score = (mu+shift)*rs_multiplier.get(cell,1.0) + near
                nr = score-(mu+shift)
                scores.append(score)
                contributions.append(nr)
                if mu:
                    ratios.append(nr/mu)
                lo,hi=interval(score)
                msg=f"该格历史每班平均 {mu:.2f} 起，800 米内近期报案贡献 {nr:.2f} 起，本班时段调整 {shift:+.2f} 起。"
                reason=json.dumps(dict(static=static,near_repeat=nr,shift=shift,text=msg,
                    u_raw=u_raw,u_percentile=percentiles[u_raw],family=family),ensure_ascii=False)
                rows.append((DS,stamp(origin),cell,stamp(start),stamp(start+timedelta(hours=8)),score,lo,hi,reason,version,stamp()))
            db.executemany("INSERT OR REPLACE INTO shift_risk VALUES(?,?,?,?,?,?,?,?,?,?,?)",rows)
            total+=len(rows)
        log.update(rows=total,cutoff=stamp(origin),model_version=version,
                   family=family,alpha=alpha,gamma=gamma,fit=fit_info)
        corr = correlation(scores, contributions) if len(set(contributions)) > 1 else None
        log.update(corr_score_near_repeat=corr, near_repeat_mean=fmean(contributions),
                   median_near_repeat_over_static=median(ratios))
        if watch_interval is not None:
            log.update(demo=True,interval=watch_interval)
        return log


def registry_model(db):
    """The currently activated model record, or None when nothing is active."""
    row=db.execute("""SELECT version,family,alpha,gamma,rs_coef FROM model_registry
        WHERE ds=? AND active=1""",(DS,)).fetchone()
    return dict(row) if row else None


def rs_factor(db,active):
    """Remote-sensing multiplier per cell, exp(beta . z), for the m1rs family."""
    if not active or active["family"]!="m1rs" or not active["rs_coef"]:
        return {}
    try:
        coef=json.loads(active["rs_coef"])
    except ValueError:
        return {}
    beta=coef.get("beta") if isinstance(coef,dict) else None
    if not beta or len(beta)<4:
        return {}
    rows=list(db.execute("""SELECT cell,brightness,greenness,builtup FROM grid_cells
        WHERE ds=? AND brightness IS NOT NULL""",(DS,)))
    if not rows:
        return {}
    out={}
    for idx,key in enumerate(("brightness","greenness","builtup"),start=1):
        vals=[r[key] or 0.0 for r in rows]
        mean=sum(vals)/len(vals)
        var=sum((v-mean)**2 for v in vals)/len(vals)
        sd=var**0.5 or 1.0
        for r in rows:
            out.setdefault(r["cell"],beta[0])
            out[r["cell"]]+=beta[idx]*(((r[key] or 0.0)-mean)/sd)
    return {cell:math.exp(max(-2.0,min(2.0,value))) for cell,value in out.items()}

