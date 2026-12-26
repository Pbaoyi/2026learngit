import csv
import hashlib
from db.conn import DS,ROOT,stamp,session,log_job

def run():
    path=ROOT/"data/processed/incidents_flat.csv"
    with path.open("rb") as f:
        digest=hashlib.file_digest(f,"sha256").hexdigest()
    with session() as db, log_job(db,"ingest") as log:
        db.execute("BEGIN IMMEDIATE")
        prev=db.execute("SELECT * FROM snapshots WHERE source_digest=?",(digest,)).fetchone()
        if prev and prev["note"]=="published":
            log.update(rows=prev["n_rows"],reused=True)
            return log
        version=prev["snapshot_at"] if prev else stamp()
        if not prev:
            db.execute("INSERT INTO snapshots VALUES(?,?,1,'loading')",(version,digest))
        db.commit()
        sql="""INSERT INTO incidents VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)
            ON CONFLICT(ds,source_id,snapshot_at) DO NOTHING"""
        batch=[]
        total=0
        with path.open(encoding="utf-8-sig",newline="") as f:
            for r in csv.DictReader(f):
                total+=1
                batch.append((DS,r["source_id"],version,r["event_at"],r["cell"],None,r["primary_type"],r["category"],
                              r["beat"],r["district"],float(r["lat"]),float(r["lon"]),int(r["time_suspect"])))
                if len(batch)==5000:
                    db.executemany(sql,batch)
                    db.commit()
                    batch.clear()
        db.executemany(sql,batch)
        count=db.execute("SELECT count(*) FROM incidents WHERE snapshot_at=?",(version,)).fetchone()[0]
        if count!=total or not count:
            raise ValueError(f"快照行数异常 {count}/{total}")
        db.execute("UPDATE snapshots SET n_rows=?,note='published' WHERE snapshot_at=?",(total,version))
        log.update(rows=total,reused=False)
        return log
