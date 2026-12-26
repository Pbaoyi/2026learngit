import csv
import math
from db.conn import ROOT,DS,session,log_job

COLUMNS=("brightness","greenness","builtup")

def run():
    with session() as db,log_job(db,"rs_features") as log:
        path=ROOT/"data/processed/rs_cells.csv"
        if not path.is_file():raise ValueError("未发现 data/processed/rs_cells.csv；该遥感派生文件未随提交包提供，运行系统直接使用数据库里已有的 brightness/greenness/builtup")
        with path.open(encoding="utf-8-sig",newline="") as f:
            rows=[(*(float(row[k]) for k in COLUMNS),DS,row["cell"]) for row in csv.DictReader(f)]
        cells={r[0] for r in db.execute("SELECT cell FROM grid_cells WHERE ds=?",(DS,))}
        if not cells or len(rows)!=len(cells) or {r[-1] for r in rows}!=cells:
            raise ValueError("遥感指标的格号与 grid_cells 不完全匹配")
        if any(not(0<=a<=1 and -1<=b<=1 and 0<=c<=1) for a,b,c,_,_ in rows):
            raise ValueError("遥感指标越界")
        db.execute("BEGIN IMMEDIATE")
        existing={r[1] for r in db.execute("PRAGMA table_info(grid_cells)")}
        for col in COLUMNS:
            if col not in existing:db.execute(f"ALTER TABLE grid_cells ADD COLUMN {col} REAL")
        db.executemany("UPDATE grid_cells SET brightness=?,greenness=?,builtup=? WHERE ds=? AND cell=?",rows)
        log["rows"]=len(rows)
        return log
