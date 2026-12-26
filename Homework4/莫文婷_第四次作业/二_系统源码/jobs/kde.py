"""Quadratic-kernel density of reports on the analysis grid (bandwidth 800 m)."""
from datetime import timedelta
import math

from db.conn import DS, ROOT, cutoff, latest, log_job, session, stamp
from jobs.infer import distance, spatial_index


def kernel(d, bandwidth):
    if d >= bandwidth:
        return 0.0
    u = d / bandwidth
    return 0.75 * (1 - u * u)


def compute(db, origin, bandwidth=800.0, days=28):
    _, nearby = spatial_index(db)
    start = origin - timedelta(days=days)
    density = {}
    for cell, points in _points(db, start, origin, nearby):
        density[cell] = density.get(cell, 0.0) + points
    return density


def _points(db, start, origin, nearby):
    grid = {g["cell"]: (g["lat"], g["lon"]) for g in
            db.execute("SELECT cell,lat,lon FROM grid_cells WHERE ds=?", (DS,))}
    rows = db.execute("""SELECT h3_r8,lat,lon FROM incidents WHERE ds=? AND snapshot_at=?
        AND time_suspect=0 AND event_at>=? AND event_at<?""",
        (DS, latest(db), stamp(start), stamp(origin)))
    for r in rows:
        if r["h3_r8"] not in nearby:
            continue
        for neighbour in nearby[r["h3_r8"]]:
            target = grid.get(neighbour["cell"])
            if target is None:
                continue
            weight = kernel(distance(target[0], target[1], r["lat"], r["lon"]), 800.0)
            if weight:
                yield neighbour["cell"], weight / (math.pi * 800.0 ** 2)


def run(origin=None):
    with session() as db, log_job(db, "kde") as log:
        origin = origin or cutoff(db)
        density = compute(db, origin)
        cells = [r[0] for r in db.execute("SELECT cell FROM grid_cells WHERE ds=?", (DS,))]
        peak = max(density.values()) if density else 0.0
        db.execute("DELETE FROM cell_kde WHERE ds=? AND cutoff=?", (DS, stamp(origin)))
        db.executemany("INSERT INTO cell_kde VALUES(?,?,?,?)",
                       [(DS, stamp(origin), cell,
                         round(density.get(cell, 0.0) / peak, 6) if peak else 0.0)
                        for cell in cells])
        log.update(rows=len(cells), cutoff=stamp(origin), peak=peak)
        return log
