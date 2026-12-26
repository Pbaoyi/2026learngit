import time
from datetime import timedelta
from db.conn import session,cutoff,stamp,log_job
from jobs import infer,alerts

def run(interval=20,rounds=None):
    if interval<=0 or (rounds is not None and rounds<1):
        raise ValueError("interval 与 rounds 必须大于零")
    print(f"演示模式：cutoff 每 {interval} 秒前移一班，非真实数据更新",flush=True)
    with session() as db:
        origin=cutoff(db)
    i=0
    try:
        while rounds is None or i<rounds:
            start=time.monotonic()
            origin+=timedelta(hours=8)
            result=infer.run(origin,interval)
            alerts.run(origin)
            print(f"[watch] cutoff={stamp(origin)} rows={result['rows']}",flush=True)
            i+=1
            if rounds is None or i<rounds:
                time.sleep(max(0,interval-(time.monotonic()-start)))
    except KeyboardInterrupt:
        pass
    finally:
        with session() as db,log_job(db,"watch_stop") as log:
            log["cutoff"]=stamp(origin)
