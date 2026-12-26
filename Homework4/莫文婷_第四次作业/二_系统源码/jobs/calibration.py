"""Chronological weekly replay and nested Poisson fits."""
from collections import Counter, defaultdict
from datetime import datetime, timedelta
from functools import lru_cache
from math import exp, log, inf
from statistics import fmean, pstdev

from db.conn import DS, latest, stamp
from jobs.infer import TARGET, forecast, prepare

WEEK = timedelta(days=7)
TYPES = ("BURGLARY", "MOTOR VEHICLE THEFT", "VIOLENT", "STREET")
RS = ("brightness", "greenness", "builtup")
ALPHAS = (0.,) + tuple(10 ** (-4 + i / 10) for i in range(41))


class Replay:
    def __init__(self, db, index, start, end):
        self.db, self.index = db, index
        self.truth = defaultdict(Counter)
        self.by_type = defaultdict(Counter)
        self.cells = [g["cell"] for g in index[0]]
        self.week = lru_cache(maxsize=5)(self._week)
        sql = """SELECT event_at,h3_r8,primary_type,category FROM incidents
                 WHERE ds=? AND snapshot_at=? AND event_at>=? AND event_at<? AND """ + TARGET
        for event, cell, primary, category in db.execute(sql, (DS, latest(db), stamp(start), stamp(end))):
            dt = datetime.fromisoformat(event)
            at = dt.replace(hour=dt.hour//8*8, minute=0, second=0, microsecond=0)
            self.truth[at][cell] += 1
            for label in {primary.replace("_", " "), category}.intersection(TYPES):
                self.by_type[at, label][cell] += 1

    def _week(self, origin):
        prepared = prepare(self.db, self.index, origin)
        shifts = []
        for at, rows in forecast(prepared, origin, 21):
            shifts.append((at, [(mu + shift, u, self.truth[at][cell])
                                for cell, (mu, shift, u) in rows.items()]))
        return prepared[0], shifts


def solve(matrix, rhs):
    a = [row[:] + [v] for row, v in zip(matrix, rhs)]
    for i in range(4):
        pivot = max(range(i, 4), key=lambda j: abs(a[j][i]))
        a[i], a[pivot] = a[pivot], a[i]
        if abs(a[i][i]) < 1e-12:
            raise ValueError("Singular RS information matrix")
        a[i] = [v/a[i][i] for v in a[i]]
        for j in range(4):
            if i != j:
                a[j] = [v-a[j][i]*w for v, w in zip(a[j], a[i])]
    return [row[-1] for row in a]


def multiplier(x, beta):
    return exp(sum(a*b for a, b in zip(x, beta)))


def irls(xrows, shifts, alpha):
    # Fisher scoring for lambda = static*exp(x*beta) + alpha*U.
    beta = [0.] * 4
    for _ in range(50):
        score = [0.] * 4
        info = [[0.] * 4 for _ in range(4)]
        for i, x in enumerate(xrows):
            scale = multiplier(x, beta)
            g = w = 0.
            for rows in shifts:
                static, u, y = rows[i]
                component = static * scale
                mean = component + alpha*u
                if mean:
                    g += component*(y/mean-1)
                    w += component*component/mean
            for j in range(4):
                score[j] += g*x[j]
                for k in range(4):
                    info[j][k] += w*x[j]*x[k]
        step = solve(info, score)
        beta = [v+d for v, d in zip(beta, step)]
        if max(map(abs, step)) < 1e-8:
            return beta
    raise ValueError("RS Poisson IRLS did not converge")


def grid_fit(obs):
    static_sum = sum(b for b, _, _ in obs)
    u_sum = sum(u for _, u, _ in obs)
    positive = [(b, u, y) for b, u, y in obs if y]
    constant = sum(y*(log(y)-1) for _, _, y in positive)
    def deviance(a):
        value = static_sum + a*u_sum + constant
        for b, u, y in positive:
            mean = b+a*u
            if mean <= 0:
                return inf
            value -= y*log(mean)
        return 2*value
    loss, alpha = min((deviance(a), a) for a in ALPHAS)
    if loss == inf:
        raise ValueError("All grid candidates have infinite Poisson deviance")
    return loss, alpha


def fit(replay, origin, rs=True):
    shifts = [rows for n in (4, 3, 2, 1) for _, rows in replay.week(origin-n*WEEK)[1]]
    obs = [row for rows in shifts for row in rows]
    loss, alpha = grid_fit(obs)
    result = dict(family="m1a", version=f"m1a{alpha:.3f}", alpha=alpha, beta=None,
                  fit_start=stamp(origin-4*WEEK), fit_end_exclusive=stamp(origin),
                  lower_bound=alpha==ALPHAS[1], zero=alpha==0, upper_bound=alpha==1, deviance=loss)
    if alpha == 1:
        print("WARNING alpha reached 1.0", result["fit_start"], flush=True)
    if not rs:
        return result
    mean_u = fmean(u for _, u, _ in obs)
    glm_rows = [(b, b*u/mean_u if mean_u else 0., y) for b,u,y in obs]
    gamma_loss, gamma = grid_fit(glm_rows)
    multiplicative = dict(family="m1m", version=f"m1m{gamma:.3f}", gamma=gamma,
                          fit_start=result["fit_start"], fit_end_exclusive=result["fit_end_exclusive"],
                          mean_u=mean_u, lower_bound=gamma==ALPHAS[1], zero=gamma==0,
                          upper_bound=gamma==1, deviance=gamma_loss)
    features = [[g[name] for g in replay.index[0]] for name in RS]
    centers, scales = list(map(fmean, features)), list(map(pstdev, features))
    xrows = [(1., *((v-m)/s for v,m,s in zip(row,centers,scales))) for row in zip(*features)]
    beta = irls(xrows, shifts, alpha)
    fitted = dict(result, family="m1rs", version=f"m1rs{alpha:.3f}", beta=beta,
                  rs_columns=RS, centers=centers, scales=scales)
    return result, multiplicative, fitted, [multiplier(x, beta) for x in xrows]


def ensure_registry(db):
    # A read-only projection over the existing run manifests keeps the ten-table schema.
    db.execute("""CREATE VIEW IF NOT EXISTS model_registry AS
        SELECT ds, json_extract(f.value,'$.version') AS version, f.value AS manifest,
               r.created_at FROM backtest_runs r,json_each(r.spec,'$.fits') f
        UNION ALL SELECT ds,json_extract(detail,'$.fit.version'),json_extract(detail,'$.fit'),
               finished_at FROM job_runs WHERE job='infer' AND json_type(detail,'$.fit')='object'""")

