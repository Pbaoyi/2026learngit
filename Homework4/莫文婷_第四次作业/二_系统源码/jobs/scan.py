from bisect import bisect_right
from collections import Counter
from datetime import datetime, timedelta
from functools import lru_cache
from itertools import accumulate, combinations
import json
from math import inf, isfinite, log
from random import Random

from db.conn import DS, ROOT, cutoff as default_cutoff, latest, session, stamp, write
from jobs.infer import TARGET, distance


RADII = (0, 400, 800, 1200)


@lru_cache(maxsize=2)
def _regions(coordinates):
    nearby = [{radius: [i] for radius in RADII} for i in range(len(coordinates))]
    for (i, a), (j, b) in combinations(enumerate(coordinates), 2):
        metres = distance(*a, *b)
        for radius in RADII[1:]:
            if metres <= radius:
                nearby[i][radius].append(j)
                nearby[j][radius].append(i)
    # Identical memberships yield identical counts in every observed and simulated period.
    unique = {}
    for center, circles in enumerate(nearby):
        for radius, circle in circles.items():
            members = tuple(sorted(circle))
            previous = unique.get(members)
            if previous is None or radius < previous[1]:
                unique[members] = center, radius, members
    return tuple(unique.values())


def _load(weeks, cutoff):
    with session() as db:
        db.execute("BEGIN")
        origin = default_cutoff(db) if cutoff is None else cutoff
        if isinstance(origin, str):
            origin = datetime.fromisoformat(origin)
        if not isinstance(origin, datetime) or origin.tzinfo is not None:
            raise ValueError("cutoff 必须是芝加哥本地时间")
        try:
            start = origin - timedelta(weeks=weeks)
            history_start = start - timedelta(weeks=52)
        except OverflowError:
            raise ValueError("扫描周数超出日期范围") from None

        grid = db.execute("SELECT cell,lat,lon FROM grid_cells WHERE ds=? ORDER BY cell",
                          (DS,)).fetchall()
        if not grid:
            raise ValueError("请先导入网格")
        indices = {row["cell"]: i for i, row in enumerate(grid)}
        coordinates = tuple((row["lat"], row["lon"]) for row in grid)
        where = f"FROM incidents WHERE ds=? AND snapshot_at=? AND {TARGET}"
        args = DS, latest(db)
        boundary = [start]
        monday = (start + timedelta(days=7 - start.weekday())).replace(
            hour=0, minute=0, second=0, microsecond=0)
        while monday < origin:
            boundary.append(monday)
            monday += timedelta(weeks=1)
        boundary.append(origin)

        baseline = [0] * len(grid)
        for cell, count in db.execute(
                f"SELECT h3_r8,count(*) {where} AND event_at>=? AND event_at<? GROUP BY h3_r8",
                (*args, stamp(history_start), stamp(start))):
            if cell in indices:
                baseline[indices[cell]] = count
        if not sum(baseline):
            raise ValueError("扫描窗口之前没有可用于网格基线的可信记录")

        matrix = [[0] * len(grid) for _ in boundary[1:]]
        monday_dates = [value.date().isoformat() for value in boundary[:-1]]
        for cell, week, count in db.execute(
                f"""SELECT h3_r8,date(event_at,'-6 days','weekday 1') AS week,count(*)
                    {where} AND event_at>=? AND event_at<? GROUP BY h3_r8,week""",
                (*args, stamp(start), stamp(origin))):
            if cell in indices:
                # The first ISO week can start before the requested event-time interval.
                period = max(0, bisect_right(monday_dates, week) - 1)
                matrix[period][indices[cell]] += count
    return origin, tuple(indices), coordinates, boundary, baseline, matrix


def _llr(observed, expected, total):
    if expected == 0:
        return None
    if observed <= expected:
        return 0.0
    other = total - observed
    outside = other * log(other / (total - expected)) if other else 0.0
    return observed * log(observed / expected) + outside


def _scan(matrix, regions, windows, expected_counts, total, *, collect=False):
    candidates = 0
    maximum = 0.0
    hits = []
    for region_id, (_, _, members) in enumerate(regions):
        if len(members) == 1:
            cell = members[0]
            cumulative = (0, *accumulate(row[cell] for row in matrix))
        else:
            cumulative = (0, *accumulate(sum(row[cell] for cell in members) for row in matrix))
        for window_id, ((start, end), expected) in enumerate(zip(windows, expected_counts[region_id])):
            observed = cumulative[end] - cumulative[start]
            if observed < 3:
                continue
            if collect:
                candidates += 1
            if observed <= expected:
                continue
            llr = _llr(observed, expected, total)
            if llr is None:
                continue
            if collect:
                hits.append((llr, region_id, window_id, observed, expected))
            elif llr > maximum:
                maximum = llr
    return (candidates, hits) if collect else maximum


def _clusters(hits, maxima, regions, windows, boundaries, cells, coordinates, total):
    selected = []
    used_regions = []
    skipped_degenerate = 0
    hits.sort(key=lambda hit: (-hit[0], hit[1], hit[2]))
    for llr, region_id, window_id, observed, expected in hits:
        center, radius, members = regions[region_id]
        group = set(members)
        if any(2 * len(group & other) > min(len(group), len(other)) for other in used_regions):
            continue
        remaining = total - observed
        rr = observed * (total - expected) / (expected * remaining) if expected and remaining else inf
        p_value = (1 + sum(value >= llr for value in maxima)) / (1 + len(maxima))
        if not all(isfinite(value) for value in (observed, expected, rr, p_value)):
            skipped_degenerate += 1
            continue
        used_regions.append(group)
        first, last = windows[window_id]
        lat, lon = coordinates[center]
        selected.append({
            "cluster_id": len(selected) + 1,
            "cells": [cells[center], *(cells[i] for i in members if i != center)],
            "t_start": stamp(boundaries[first]), "t_end": stamp(boundaries[last]),
            "observed": observed, "expected": expected, "rr": rr, "p_value": p_value,
            "center_lat": lat, "center_lon": lon, "radius_m": radius,
        })
        if len(selected) == 10:
            break
    return selected, skipped_degenerate


def _store(result):
    # Reuse the appended schema statement when running against an already initialized DB.
    header = "CREATE TABLE IF NOT EXISTS scan_clusters("
    schema = (ROOT / "db/schema.sql").read_text(encoding="utf8")
    with write() as db:
        db.execute(header + schema.split(header, 1)[1].split(";", 1)[0])
        run_at = stamp()
        db.execute("DELETE FROM scan_clusters WHERE ds=? AND run_at=?", (DS, run_at))
        db.executemany(
            """INSERT INTO scan_clusters(
                ds,run_at,cluster_id,cells,t_start,t_end,observed,expected,rr,p_value,
                center_lat,center_lon,radius_m
            ) VALUES (:ds,:run_at,:cluster_id,:cells,:t_start,:t_end,:observed,:expected,
                      :rr,:p_value,:center_lat,:center_lon,:radius_m)""",
            ({**cluster, "ds": DS, "run_at": run_at,
              "cells": json.dumps(cluster["cells"])} for cluster in result["clusters"]),
        )
        # Record empty runs too, so GET cannot mistake an older result for the latest.
        summary = {key: value for key, value in result.items() if key != "clusters"}
        db.execute("INSERT OR REPLACE INTO job_runs VALUES (?,?,?,?,?,?)",
                   (DS, "scan", run_at, run_at, "ok", json.dumps(summary)))


def latest_clusters(db):
    run_at = db.execute("SELECT max(started_at) FROM job_runs WHERE ds=? AND job='scan' AND status='ok'",
                        (DS,)).fetchone()[0]
    items = []
    if run_at is not None:
        for row in db.execute(
            "SELECT * FROM scan_clusters WHERE ds=? AND run_at=? ORDER BY cluster_id", (DS, run_at)
        ):
            cluster = dict(row)
            cluster["cells"] = json.loads(cluster["cells"])
            if not isfinite(cluster["rr"]):
                cluster["rr"] = None
            items.append(cluster)
    return {"run_at": run_at, "items": items}


def validate_weeks(weeks):
    if type(weeks) is not int or not 1 <= weeks <= 26:
        raise ValueError("weeks 必须在 1 到 26 之间")
    return weeks


def run(weeks=12, sims=99, seed=42, cutoff=None):
    validate_weeks(weeks)
    if type(sims) is not int or sims < 99:
        raise ValueError("sims 必须是至少 99 的整数")
    if type(seed) is not int:
        raise ValueError("seed 必须是整数")
    origin, cells, coordinates, boundaries, baseline, matrix = _load(weeks, cutoff)
    periods = len(matrix)
    totals = [sum(row) for row in matrix]
    cumulative_totals = (0, *accumulate(totals))
    total = cumulative_totals[-1]
    regions = _regions(coordinates)
    windows = [(i, j) for i in range(periods) for j in range(i+1, min(i+3, periods)+1)]
    window_totals = [cumulative_totals[j] - cumulative_totals[i] for i, j in windows]
    # Dividing both historical counts by the same available duration cancels in the
    # normalization. The share times each observed period's total is its expectation.
    history_total = sum(baseline)
    historical_counts = [sum(baseline[cell] for cell in members) for _, _, members in regions]
    expected_counts = [[window_total * count / history_total for window_total in window_totals]
                       for count in historical_counts]
    candidates, hits = _scan(matrix, regions, windows, expected_counts, total, collect=True)

    cumulative_weights = tuple(accumulate(baseline))
    population = range(len(cells))
    maxima = []
    for i in range(sims):
        rng = Random(seed + i)
        simulated = []
        for count in totals:
            counts = Counter(rng.choices(population, cum_weights=cumulative_weights, k=count))
            simulated.append([counts[cell] for cell in population])
        maxima.append(_scan(simulated, regions, windows, expected_counts, total))
    clusters, skipped_degenerate = _clusters(
        hits, maxima, regions, windows, boundaries, cells, coordinates, total
    )
    result = {"cutoff": stamp(origin), "sims": sims, "candidates": candidates,
              "unique_cylinders": len(regions) * len(windows), "clusters": clusters,
              "degenerate": skipped_degenerate, "skipped_degenerate": skipped_degenerate}
    _store(result)
    return result
