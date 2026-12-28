import math
import random
import time
import heapq
from bisect import bisect_left, insort_left

MU = 398600.4418       # km^3/s^2
TSID = 86164.0905      # 恒星日，s
RE = 6371.0            # 地球半径，km


# ------------------------------------------------------------
# 统一物理参数
# ------------------------------------------------------------

def mission_params(h, W, inc_deg, R=RE):
    r = R + h
    T = 2.0 * math.pi * math.sqrt(r ** 3 / MU)   # 轨道周期，s
    alpha = T / TSID                              # 每圈经度步长，周

    inc = math.radians(inc_deg)
    sin_i = math.sin(inc)
    cos_i = math.cos(inc)

    if abs(sin_i) < 1e-8:
        raise ValueError("倾角太接近 0 或 180 度")

    # 考虑地球自转后的赤道有效条带宽度
    factor = math.hypot(cos_i - alpha, sin_i) / abs(sin_i)
    Weq = W * factor

    # 归一化阈值
    eps = Weq / (2.0 * math.pi * R)

    return T, alpha, Weq, eps


# ------------------------------------------------------------
# 算法一：数论解析法
# ------------------------------------------------------------

def analytic_min_n(alpha, eps):
    """
    返回 (N_min, blocks)
    N_min：最少升交点观测次数
    blocks：检查过的连分数块数，用于复杂度统计
    """
    if eps >= 1.0:
        return 1, 0

    if eps <= 0:
        return None, 0

    beta = min(alpha, 1.0 - alpha)

    # q_{-1}=0, q_0=1
    qm, q = 0, 1

    # p_{-1}=1, p_0=0
    pm, p = 1, 0

    # Δ_{-1}=1, Δ_0=beta
    Dm, D = 1.0, beta

    # 当前完整商
    w = 1.0 / beta

    blocks = 0

    for _ in range(100000):
        blocks += 1

        a = int(math.floor(w))

        raw = (Dm + D - eps) / D
        r = max(1, int(math.ceil(raw - 1e-12)))

        # 浮点误差修正
        while r > 1 and Dm - (r - 2) * D <= eps + 1e-14:
            r -= 1
        while Dm - (r - 1) * D > eps + 1e-12:
            r += 1

        if r <= a:
            N = r * q + qm
            return N, blocks

        qnew = a * q + qm
        pnew = a * p + pm
        Dnew = abs(qnew * beta - pnew)
        frac = w - a

        if frac < 1e-13 or Dnew < 1e-15 * max(1.0, abs(qnew * beta)):
            return None, blocks

        qm, q = q, qnew
        pm, p = p, pnew
        Dm, D = D, Dnew

        w = 1.0 / frac

    return None, blocks


# ------------------------------------------------------------
# 算法二：数值模拟法
# ------------------------------------------------------------

def numeric_min_n(alpha, eps, max_n=200000):
    """
    逐个轨道周期模拟，维护排序点集和圆周空隙堆。
    返回 (N_min, insertions)
    """
    if eps >= 1.0:
        return 1, 0

    pts = []          # 已排序经度点，范围 [0,1)
    succ = {}         # 后继节点
    heap = []         # 最大空隙堆，存 (-gap, left, right)
    insertions = 0

    def gap_len(l, r):
        d = r - l
        if d <= 0:
            d += 1.0
        if d == 0:
            d = 1.0
        return d

    for event in range(1, max_n + 1):
        x = ((event - 1) * alpha) % 1.0

        if not pts:
            pts.append(x)
            succ[x] = x
            heapq.heappush(heap, (-1.0, x, x))
            insertions += 1
        else:
            pos = bisect_left(pts, x)

            # 避免数值上重复点
            duplicate = False
            if pos < len(pts) and abs(pts[pos] - x) < 1e-14:
                duplicate = True
            if pos > 0 and abs(pts[pos - 1] - x) < 1e-14:
                duplicate = True

            if not duplicate:
                if pos == 0:
                    left = pts[-1]
                    right = pts[0]
                elif pos == len(pts):
                    left = pts[-1]
                    right = pts[0]
                else:
                    left = pts[pos - 1]
                    right = pts[pos]

                # 拆旧空隙 left -> right 为 left -> x -> right
                succ[left] = x
                succ[x] = right

                insort_left(pts, x)

                heapq.heappush(
                    heap,
                    (-gap_len(left, x), left, x)
                )
                heapq.heappush(
                    heap,
                    (-gap_len(x, right), x, right)
                )
                insertions += 1

        # 清理已经失效的空隙记录
        while heap:
            neg_gap, l, r = heap[0]
            if succ.get(l) == r and abs((-neg_gap) - gap_len(l, r)) < 1e-10:
                break
            heapq.heappop(heap)

        max_gap = -heap[0][0]

        if max_gap <= eps + 1e-12:
            return event, insertions

    return None, insertions


# ------------------------------------------------------------
# 随机对比测试
# ------------------------------------------------------------

def benchmark(n_cases=8, max_analytic_n=12000, seed=20261224):
    random.seed(seed)

    cases = []

    # 先生成一批 N 不太极端的随机参数，避免数值法单次跑太久
    while len(cases) < n_cases:
        h = random.uniform(300, 1200)       # km
        W = random.uniform(50, 120)         # km
        inc = random.uniform(70, 110)       # deg

        try:
            T, alpha, Weq, eps = mission_params(h, W, inc)
        except ValueError:
            continue

        if eps <= 0 or eps >= 0.1:
            continue

        Na, _ = analytic_min_n(alpha, eps)

        # 过滤掉数值法极端耗时的样本
        if Na is None or Na > max_analytic_n:
            continue

        cases.append((h, W, inc, T, alpha, Weq, eps, Na))

    print("=" * 108)
    print(
        f"{'序号':<4} {'h/km':>7} {'W/km':>7} {'i/deg':>7} "
        f"{'N':>7} {'解析/ms':>11} {'数值/ms':>11} "
        f"{'加速比':>10} {'CF块数':>8} {'插入次数':>9} {'覆盖天数':>10}"
    )
    print("-" * 108)

    for idx, (h, W, inc, T, alpha, Weq, eps, Na0) in enumerate(cases, 1):
        # 解析法重复多次取平均
        repeats = 200
        t0 = time.perf_counter()

        for _ in range(repeats):
            Na, blocks = analytic_min_n(alpha, eps)

        ta = (time.perf_counter() - t0) / repeats

        # 数值法单次计时
        t0 = time.perf_counter()
        Nn, insertions = numeric_min_n(alpha, eps)
        tn = time.perf_counter() - t0

        # 两种算法必须给出一致结果
        if Na != Nn:
            print(
                f"不一致！h={h:.1f}, W={W:.1f}, i={inc:.1f}, "
                f"解析={Na}, 数值={Nn}"
            )
            continue

        speedup = tn / ta if ta > 0 else float("inf")
        days = (Na - 1) * T / 86400.0

        print(
            f"{idx:<4d} {h:7.1f} {W:7.1f} {inc:7.2f} "
            f"{Na:7d} {ta * 1000:11.4f} {tn * 1000:11.3f} "
            f"{speedup:10.1f} {blocks:8d} {insertions:9d} {days:10.3f}"
        )

    print("=" * 108)


if __name__ == "__main__":
    # 默认例：800 km, 80 km, 90°
    h0, W0, i0 = 800.0, 80.0, 90.0
    T0, alpha0, Weq0, eps0 = mission_params(h0, W0, i0)

    N_analytic, blocks = analytic_min_n(alpha0, eps0)
    N_numeric, insertions = numeric_min_n(alpha0, eps0)

    print("固定算例：h=800 km, W=80 km, i=90°")
    print(f"alpha       = {alpha0:.10f}")
    print(f"W_eq        = {Weq0:.3f} km")
    print(f"epsilon     = {eps0:.8e}")
    print(f"解析 N      = {N_analytic}, 连分数块数 = {blocks}")
    print(f"数值 N      = {N_numeric}, 插入次数 = {insertions}")
    print(
        f"覆盖时间    = {(N_analytic - 1) * T0 / 86400.0:.3f} 天"
    )
    print()

    benchmark()