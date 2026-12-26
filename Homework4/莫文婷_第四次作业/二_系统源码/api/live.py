"""Committed SQLite rows are the event log shared by independent CLI and HTTP processes."""
import json
import time
from db.conn import DS,session,latest

def forecast_info(db):
    row=db.execute("SELECT detail FROM job_runs WHERE ds=? AND job='infer' AND status='ok' ORDER BY rowid DESC LIMIT 1",(DS,)).fetchone()
    return json.loads(row[0]) if row else {}

def cursor(db):
    return tuple(db.execute("""SELECT
        (SELECT coalesce(max(rowid),0) FROM snapshots WHERE note='published'),
        (SELECT coalesce(max(rowid),0) FROM job_runs WHERE ds=? AND status='ok' AND job IN ('infer','alerts','watch_stop')),
        (SELECT coalesce(max(rowid),0) FROM alert_events WHERE ds=?)""",(DS,DS)).fetchone())

def frame(kind,data,position):
    key=".".join(map(str,position))
    return f"id: {key}\nevent: {kind}\ndata: {json.dumps(data,ensure_ascii=False,separators=(',',':'))}\n\n".encode()

def changes(db,pos):
    result=[]
    pos=list(pos)
    for r in db.execute("SELECT rowid,snapshot_at,n_rows FROM snapshots WHERE note='published' AND rowid>? ORDER BY rowid",(pos[0],)):
        pos[0]=r[0]
        result.append(frame("snapshot",{"snapshot_at":r[1],"rows":r[2]},pos))
    for r in db.execute("""SELECT rowid,job,detail FROM job_runs WHERE rowid>? AND ds=? AND status='ok'
        AND job IN ('infer','alerts','watch_stop') ORDER BY rowid""",(pos[1],DS)):
        pos[1]=r[0]
        kind={"infer":"risk","alerts":"alert","watch_stop":"watch-stop"}[r[1]]
        result.append(frame(kind,json.loads(r[2]),pos))
    for r in db.execute("SELECT rowid,alert_id,seq,to_state FROM alert_events WHERE rowid>? AND ds=? ORDER BY rowid",(pos[2],DS)):
        pos[2]=r[0]
        result.append(frame("alert",{"id":r[1],"revision":r[2],"state":r[3]},pos))
    return tuple(pos),result

def stream(last_id="",duration=300,heartbeat=15):
    end=time.monotonic()+duration
    with session() as db:
        db.execute("BEGIN")
        current=cursor(db)
        try:
            pos=tuple(int(s) for s in last_id.split("."))
            if len(pos)!=3 or not all(0<=x<=y for x,y in zip(pos,current)):
                raise ValueError
        except ValueError:
            pos=current
        initial=forecast_info(db)
    yield b": connected\nretry: 1500\n\n"
    if pos==current and initial:
        yield frame("risk",{**initial,"initial":True},pos)
    ping=time.monotonic()+heartbeat
    with session() as db:
        while time.monotonic()<end:
            if cursor(db)!=pos:
                pos,events=changes(db,pos)
                yield from events
            if time.monotonic()>=ping:
                yield b": ping\n\n"
                ping=time.monotonic()+heartbeat
            time.sleep(min(.25,max(0,end-time.monotonic())))
