from math import floor

def min_points(alpha, eps):
    # 连分数展开
    cf, x = [], alpha % 1
    while True:
        a = floor(x)
        cf.append(a)
        if x - a < 1e-13:
            break
        x = 1 / (x - a)

    # 递推渐近分母 q_n 和误差 eps_n = |q_n·α − p_n|
    p0, p1, q0, q1 = 0, 1, 1, 0
    qs, errs = [], []
    for a in cf:
        p0, p1 = p1, a * p1 + p0
        q0, q1 = q1, a * q1 + q0
        qs.append(q1)
        errs.append(abs(q1 * alpha - p1))

    # 三间隙定理两段判据，按 n 递增找最小 N
    for n in range(1, len(qs)):
        if errs[n] + errs[n - 1] <= eps:
            return qs[n]
        if errs[n - 1] <= eps and qs[n] + qs[n - 1] < (qs[n + 1] if n + 1 < len(qs) else float("inf")):
            return qs[n] + qs[n - 1]

    # 连分数终止 => 有理数
    return qs[-1] if 1 / qs[-1] <= eps else float("inf")


if __name__ == "__main__":
    alpha = float(input("alpha = "))
    eps = float(input("eps   = "))
    print(min_points(alpha, eps))