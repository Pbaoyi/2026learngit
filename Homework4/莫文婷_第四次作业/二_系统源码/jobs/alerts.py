from collections import defaultdict
from datetime import datetime,timedelta
import json
from uuid import uuid4
from db.conn import DS,ROOT,cutoff,latest,now,stamp,session
from jobs.infer import distance,spatial_index

STEPS={"ASSIGN":("TRIGGERED","ASSIGNED"),"ACKNOWLEDGE":("ASSIGNED","ACKNOWLEDGED"),
       "ARRIVE":("ACKNOWLEDGED","ARRIVED"),"VERIFY":("ARRIVED","VERIFIED"),"CLOSE":("VERIFIED","CLOSED")}
FINAL=("CLOSED","EXPIRED","DISMISSED")

class Conflict(ValueError):
    pass

def event(db,a,action,old,detail,actor=None):
    # seq is an append-only log cursor; revision is the optimistic-lock token.
    # They must stay independent so background merges never invalidate a user's open form.
    seq=db.execute("SELECT COALESCE(max(seq),0)+1 FROM alert_events WHERE ds=? AND alert_id=?",
                   (DS,a["id"])).fetchone()[0]
    db.execute("INSERT INTO alert_events VALUES(?,?,?,?,?,?,?,?,?)",
        (DS,a["id"],seq,stamp(),actor or ("工作台" if action not in ("TRIGGER","MERGED") else "规则引擎"),
         action,old,a["state"],json.dumps(detail,ensure_ascii=False)))

def get(db,aid):
    row=db.execute("SELECT * FROM alerts WHERE ds=? AND id=?",(DS,aid)).fetchone()
    if row is None:
        raise KeyError("预警不存在")
    return dict(row)

def may_operate(db,user,alert):
    """Ownership rule.

    owner is a beat code right after the rule fires (nobody has claimed it yet);
    on ASSIGN it is overwritten with the acting account name. So a dispatcher may
    act while the ticket is unclaimed, and afterwards only on their own ticket.
    """
    if user["role"]=="admin":
        return True
    owner=(alert.get("owner") or "").strip()
    if not owner or owner==user["name"]:
        return True
    claimed=db.execute("SELECT 1 FROM users WHERE name=?",(owner,)).fetchone() is not None
    return not claimed

def clusters(db,origin,condition,nearby):
    # The anchor is a real report in the target cell. Count reports within the specified
    # distance of that anchor, including itself. Multiple anchors never double-count.
    groups=defaultdict(list)
    for r in db.execute("""SELECT h3_r8,lat,lon FROM incidents WHERE ds=? AND snapshot_at=? AND
        primary_type=? AND event_at>=? AND event_at<? AND time_suspect=0""",
        (DS,latest(db),condition["crime_type"],stamp(origin-timedelta(days=condition["window_days"])),stamp(origin))):
        groups[r[0]].append((r[1],r[2]))
    result={}
    for cell,anchors in groups.items():
        # Compare the small window's occupied buckets. Boundary-to-boundary neighbors
        # may have centers farther apart than the kernel search distance.
        candidates=[point for g in nearby[cell] for point in groups.get(g["cell"],())]
        result[cell]=max(sum(distance(*a,*p)<=condition["radius_m"] for p in candidates) for a in anchors)
    return result

def _batch(db,origin):
    db.execute("BEGIN IMMEDIATE")
    origin=origin or cutoff(db)
    _,nearby=spatial_index(db)
    rules=json.loads((ROOT/"jobs/rules.json").read_text(encoding="utf8"))
    created=merged=0
    risks=list(db.execute("""SELECT r.*,g.beat FROM shift_risk r JOIN grid_cells g USING(ds,cell)
        WHERE r.ds=? AND cutoff=? AND shift_start=?""",(DS,stamp(origin),stamp(origin))))
    percentiles = {r["score"]: rank/len(risks) for rank,r in enumerate(sorted(risks,key=lambda r:r["score"]),1)}
    warnings = []
    matches = []
    for rule in rules:
        before = created + merged
        rule_matches = 0
        conditions=rule["when"]
        observed={i:clusters(db,origin,c,nearby) for i,c in enumerate(conditions) if c["metric"]=="near_repeat_count"}
        options=rule["then"]
        for r in risks:
            actual=[]
            for i,c in enumerate(conditions):
                if c["op"]!=">=" or c["metric"] not in ("near_repeat_count","near_repeat_percentile","shift_risk_percentile","shift_risk_score"):
                    raise ValueError("不支持的规则条件")
                if i in observed:
                    actual.append(observed[i].get(r["cell"],0))
                elif c["metric"] == "near_repeat_percentile":
                    reason = json.loads(r["reason"])
                    if "u_percentile" not in reason:
                        raise ValueError("Missing raw kernel percentile for this batch; rerun infer")
                    actual.append(reason["u_percentile"])
                elif c["metric"] == "shift_risk_percentile":
                    actual.append(percentiles[r["score"]])
                else:
                    actual.append(r["score"])
            if not all(value>=c["value"] for c,value in zip(conditions,actual)):
                continue
            rule_matches += 1
            match = dict(rule=rule["id"],cell=r["cell"],percentile=percentiles[r["score"]])
            raw = json.loads(r["reason"])
            match.update(u_raw=raw.get("u_raw"), u_percentile=raw.get("u_percentile"))
            matches.append(match)
            prior=db.execute("""SELECT * FROM alerts WHERE ds=? AND cell=? AND rule_id=?
                ORDER BY rowid DESC LIMIT 1""",(DS,r["cell"],rule["id"])).fetchone()
            detail={c["metric"]:v for c,v in zip(conditions,actual)}
            if prior and prior["state"] not in FINAL:
                # Merge appends an audit row only. It must not bump revision,
                # otherwise a background run invalidates every open workbench form.
                event(db,get(db,prior["id"]),"MERGED",prior["state"],detail)
                match["result"] = "merged"
                merged+=1
                continue
            if prior:
                # Supersession releases the old model's cooldown for its replacement.
                # Read the latest EXPIRED event: seq is no longer tied to revision.
                last_expire = db.execute("""SELECT json_extract(detail,'$.reason') AS reason,
                    json_extract(detail,'$.old_version') AS old FROM alert_events
                    WHERE ds=? AND alert_id=? AND action='EXPIRED' ORDER BY seq DESC LIMIT 1""",
                    (DS,prior["id"])).fetchone()
                superseded = bool(last_expire) and last_expire["reason"]=="superseded_model" \
                    and last_expire["old"]!=r["model_version"]
                last=json.loads(prior["risk_ref"])["cutoff"]
                if not superseded and origin<datetime.fromisoformat(last)+timedelta(hours=options["suppress_same_cell_hours"]):
                    match["result"] = "suppressed"
                    continue
            aid=uuid4().hex
            due=stamp(now()+timedelta(minutes=options["sla_minutes"]))
            ref=json.dumps({"cutoff":r["cutoff"],"shift_start":r["shift_start"],"cell":r["cell"],"model_version":r["model_version"]})
            owner=r["beat"] if options["dispatch_to"]=="beat_owner" else options["dispatch_to"]
            db.execute("INSERT INTO alerts VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                (DS,aid,r["cell"],rule["id"],"TRIGGERED",options["level"],owner,due,json.dumps(detail),ref,1))
            event(db,get(db,aid),"TRIGGER",None,detail)
            match["result"] = "created"
            created+=1
            payload=json.dumps(dict(alert_id=aid,cell=r["cell"],level=options["level"],
                                    rule=rule["id"]),ensure_ascii=False)
            for account in db.execute("SELECT id FROM users WHERE role='dispatcher'"):
                db.execute("INSERT INTO notifications VALUES(?,?,?,?,0,?)",
                           (uuid4().hex,account["id"],"new_alert",payload,stamp()))
        if rule_matches and created + merged == before:
            warning = f"WARNING {rule['id']}: all_when={rule_matches}, created=0, merged=0"
            print(warning, flush=True)
            warnings.append(warning)
    return dict(created=created, merged=merged, all_when=len(matches), rows=created+merged, matches=matches,
                drift_warnings=warnings, drift_detector="triggered" if warnings else "not triggered")


def evaluate(db,origin=None):
    started = stamp()
    try:
        result = _batch(db,origin)
    except Exception as exc:
        db.rollback()
        db.execute("INSERT OR REPLACE INTO job_runs VALUES(?,?,?,?,?,?)",
                   (DS,"alerts",started,stamp(),"failed",json.dumps(dict(error=str(exc)))))
        db.commit()
        raise
    status = "failed" if result["drift_warnings"] else "ok"
    db.execute("INSERT OR REPLACE INTO job_runs VALUES(?,?,?,?,?,?)",
               (DS,"alerts",started,stamp(),status,json.dumps(result)))
    return result

def edit(db,aid,body,outcome=False):
    db.execute("BEGIN IMMEDIATE")
    a=get(db,aid)
    if type(body.get("expected_revision")) is not int or body["expected_revision"]!=a["revision"]:
        raise Conflict("版本冲突，请刷新")
    old=a["state"]
    action="OUTCOME" if outcome else str(body.get("action","")).upper()
    if old in FINAL:
        raise Conflict("终态不能流转")
    if action=="DISMISS" and isinstance(body.get("reason"),str) and body["reason"].strip():
        state="DISMISSED"
    elif action=="EXPIRE" and stamp()>=a["due_at"]:
        state="EXPIRED"
    elif outcome and old in ("ARRIVED","VERIFIED"):
        state=old
    elif action in STEPS and STEPS[action][0]==old:
        state=STEPS[action][1]
    else:
        raise Conflict("非法流转或缺少驳回原因")
    a["revision"]+=1
    a["state"]=state
    # Claiming the ticket: a dispatcher who assigns it becomes its owner, so that
    # a second dispatcher can no longer act on it (see may_operate).
    actor=body.get("actor")
    if action=="ASSIGN" and state=="ASSIGNED" and actor:
        a["owner"]=actor
    if outcome or (action=="VERIFY" and "finding" in body):
        if not all(type(body.get(k)) is bool for k in ("arrived","finding")) or type(body.get("duration_min")) is not int or body["duration_min"]<0:
            raise ValueError("处置结果需填写到场、分钟数及是否有发现")
        db.execute("INSERT INTO patrol_outcomes VALUES(?,?,?,?,?,?,?,?)",(DS,aid,a["revision"],stamp(),
            body["arrived"],body["duration_min"],body["finding"],body.get("note","")))
    db.execute("UPDATE alerts SET state=?,revision=?,owner=? WHERE ds=? AND id=?",
               (state,a["revision"],a["owner"],DS,aid))
    event(db,a,action,old,body)
    return a

def expire_stale():
    with session() as db:
        db.execute("BEGIN IMMEDIATE")
        versions = [r[0] for r in db.execute("""SELECT DISTINCT model_version FROM shift_risk
            WHERE ds=? AND cutoff=(SELECT max(cutoff) FROM shift_risk WHERE ds=?)""",(DS,DS))]
        if len(versions) != 1:
            raise ValueError("Expected one model version in the latest inference batch")
        active = versions[0]
        expired = []
        unknown = []
        tickets = list(db.execute("""SELECT a.*,e.at AS triggered_at FROM alerts a
            LEFT JOIN alert_events e ON (a.ds=e.ds AND a.id=e.alert_id AND e.seq=1 AND e.action='TRIGGER')
            WHERE a.ds=? AND a.state IN ('TRIGGERED','ASSIGNED','ACKNOWLEDGED') ORDER BY a.cell""",(DS,)))
        for ticket in tickets:
            ref = json.loads(ticket["risk_ref"])
            old = ref.get("model_version")
            if not old:
                # Historical forecasts for the same cutoff may have since been replaced.
                run = db.execute("""SELECT json_extract(detail,'$.model_version') FROM job_runs
                    WHERE ds=? AND job='infer' AND status='ok' AND finished_at<=?
                    AND json_extract(detail,'$.cutoff')=? ORDER BY finished_at DESC,started_at DESC LIMIT 1""",
                    (DS,ticket["triggered_at"],ref["cutoff"])).fetchone()
                old = run[0] if run else None
            if not old:
                unknown.append(ticket["id"])
                continue
            if old == active:
                continue
            ref["model_version"] = old
            db.execute("""UPDATE alerts SET state='EXPIRED',revision=revision+1,risk_ref=?
                WHERE ds=? AND id=?""",(json.dumps(ref),DS,ticket["id"]))
            detail = dict(reason="superseded_model",old_version=old,new_version=active)
            event(db,get(db,ticket["id"]),"EXPIRED",ticket["state"],detail,actor="expire-stale")
            expired.append(ticket["cell"])
    return dict(expired=len(expired),cells=expired,current_version=active,unknown_version=unknown)


def run(origin=None):
    with session() as db:
        result = evaluate(db,origin)
    if result["drift_warnings"]:
        print("alerts",result,flush=True)
        raise RuntimeError("; ".join(result["drift_warnings"]))
    return result
