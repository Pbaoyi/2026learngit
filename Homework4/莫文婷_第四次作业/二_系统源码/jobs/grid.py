import csv
from db.conn import DS,ROOT,session,log_job

def run():
    with session() as db, log_job(db,"grid") as log:
        with (ROOT/"data/processed/grid_cells.csv").open(encoding="utf-8-sig",newline="") as f:
            rows=[(DS,r["cell"],float(r["lat"]),float(r["lon"]),r["boundary_geojson"],float(r["area_m2"]),r["beat"],r["district"])
                  for r in csv.DictReader(f)]
        db.executemany("""INSERT INTO grid_cells(ds,cell,lat,lon,boundary,area_m2,beat,district) VALUES(?,?,?,?,?,?,?,?) ON CONFLICT(ds,cell) DO UPDATE SET
            lat=excluded.lat,lon=excluded.lon,boundary=excluded.boundary,area_m2=excluded.area_m2,
            beat=excluded.beat,district=excluded.district""",rows)
        log["rows"]=len(rows)
        return log
