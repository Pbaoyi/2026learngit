"""Compare patrol placements using the forecast scores and grid-centre distances."""
from collections import Counter
from itertools import combinations
from math import fsum
from random import Random
from statistics import fmean

from db.conn import DS, session
from jobs.infer import distance


def _parameters(units, radius_m):
    try:
        units = int(str(units))
    except (TypeError, ValueError):
        raise ValueError("巡逻单位数（units）必须是 1 到 200 之间的整数") from None
    if not 1 <= units <= 200:
        raise ValueError("巡逻单位数（units）必须是 1 到 200 之间的整数")
    try:
        radius_m = int(str(radius_m))
    except (TypeError, ValueError):
        raise ValueError("覆盖半径（radius）必须是 100 到 5000 米之间的整数") from None
    if not 100 <= radius_m <= 5000:
        raise ValueError("覆盖半径（radius）必须是 100 到 5000 米之间的整数")
    return units, radius_m


def _load_shift(cutoff, shift_start):
    with session() as db:
        db.execute("BEGIN")
        if cutoff is None:
            cutoff = db.execute(
                "SELECT max(cutoff) FROM shift_risk WHERE ds=?", (DS,)
            ).fetchone()[0]
        if shift_start is None:
            shift_start = db.execute(
                "SELECT min(shift_start) FROM shift_risk WHERE ds=? AND cutoff=?",
                (DS, cutoff),
            ).fetchone()[0]
        rows = db.execute(
            "SELECT r.cell, g.lat, g.lon, r.score FROM shift_risk AS r "
            "LEFT JOIN grid_cells AS g ON g.ds=r.ds AND g.cell=r.cell "
            "WHERE r.ds=? AND r.cutoff=? AND r.shift_start=? ORDER BY r.cell",
            (DS, cutoff, shift_start),
        ).fetchall()
    if not rows:
        raise ValueError("指定班次没有风险预测")
    return cutoff, shift_start, rows


def _coverage(cells, radius_m):
    coverage = [{i} for i in range(len(cells))]
    for (i, a), (j, b) in combinations(enumerate(cells), 2):
        if distance(a["lat"], a["lon"], b["lat"], b["lon"]) <= radius_m:
            coverage[i].add(j)
            coverage[j].add(i)
    return coverage


def _greedy(coverage, units, weight):
    available = set(range(len(coverage)))
    selected = []
    covered = set()
    for _ in range(units):
        site = min(available, key=lambda i: (-weight(coverage[i] - covered), i))
        selected.append(site)
        available.remove(site)
        covered.update(coverage[site])
    return selected


def _improve(selected, coverage, weight):
    for _ in range(50):
        counts = Counter(cell for site in selected for cell in coverage[site])
        outside = {site: weight(cells - counts.keys())
                   for site, cells in enumerate(coverage) if site not in selected}
        best_gain = 0.0
        best_swap = None
        for pos, old_site in enumerate(selected):
            unique = {cell for cell in coverage[old_site] if counts[cell] == 1}
            for new_site, outside_gain in outside.items():
                lost = weight(unique - coverage[new_site])
                gain = outside_gain - lost
                if gain > best_gain:
                    best_gain = gain
                    best_swap = pos, new_site
        if best_swap is None:
            break
        pos, new_site = best_swap
        new_selection = selected.copy()
        new_selection[pos] = new_site
        new_covered = set().union(*(coverage[site] for site in new_selection))
        if weight(new_covered) <= weight(counts):
            break
        selected = new_selection
    return selected


def run(units=12, radius_m=800, cutoff=None, shift_start=None):
    units, radius_m = _parameters(units, radius_m)
    cutoff, shift_start, rows = _load_shift(cutoff, shift_start)
    cells = [dict(row) for row in rows if row["lat"] is not None and row["lon"] is not None]
    skipped = len(rows) - len(cells)
    if units > len(cells):
        raise ValueError(f"只有 {len(cells)} 个有坐标的格子，无法放置 {units} 个巡逻单位"
                         f"（已跳过 {skipped} 个缺少坐标的格子）")

    coverage = _coverage(cells, radius_m)
    scores = [float(cell["score"]) for cell in cells]
    indices = range(len(cells))

    def weight(indices):
        return fsum(scores[i] for i in indices)

    def summarize(selection):
        covered = set()
        stations = []
        for i in selection:
            row = cells[i]
            stations.append({"cell": row["cell"], "lat": float(row["lat"]),
                             "lon": float(row["lon"]), "own_score": scores[i],
                             "marginal": weight(coverage[i] - covered)})
            covered.update(coverage[i])
        return {"units": stations, "covered": weight(covered)}, float(len(covered))

    rank = sorted(indices, key=lambda i: (-scores[i], i))[:units]
    greedy = _improve(_greedy(coverage, units, weight), coverage, weight)
    rng = Random(42)
    trials = [summarize(rng.sample(indices, units)) for _ in range(20)]
    rank_result, rank_count = summarize(rank)
    greedy_result, greedy_count = summarize(greedy)
    random_result = {"units": [], "covered": fmean(result["covered"] for result, _ in trials),
                     "trials": [dict(result, covered_cells=count) for result, count in trials]}

    # Relative improvement has no denominator when rank covers no forecast weight.
    baseline = rank_result["covered"]
    greedy_pct = 100 * (greedy_result["covered"] - baseline) / baseline if baseline else 0.0
    random_pct = 100 * (random_result["covered"] - baseline) / baseline if baseline else 0.0
    return {
        "cutoff": cutoff, "shift_start": shift_start, "units": units, "radius_m": radius_m,
        "total_score": fsum(scores), "skipped_cells": float(skipped),
        "methods": {"rank": rank_result, "greedy": greedy_result, "random": random_result},
        "improvement": {"greedy_vs_rank_pct": greedy_pct, "random_vs_rank_pct": random_pct},
        "covered_cells": {"rank": rank_count, "greedy": greedy_count,
                          "random": fmean(count for _, count in trials)},
    }
