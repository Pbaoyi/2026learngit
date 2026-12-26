"""Numerical primitives shared by the renderer and the NumPy smoke test."""

import numpy as np

auto_deploy = False


def center_pair(depth, gap, near_mass):
    """Position a nonnegative layer separation around expected camera-space z."""
    return depth - (1 - near_mass) * gap, depth + near_mass * gap


def fit_plane(points, scale):
    """Fit points @ normal = 1 with seven robust least-squares updates."""
    if len(points) <= 32 or scale <= 0:
        raise ValueError("Insufficient surface support")
    weight = np.ones(len(points))
    for _ in range(7):
        normal, _, rank, _ = np.linalg.lstsq(points * weight[:, None], weight, rcond=None)
        if rank < 3 or np.linalg.norm(normal) < 1e-10:
            raise ValueError("Degenerate chart")
        dist = (points @ normal - 1) / np.linalg.norm(normal) / scale
        weight = 1 / np.sqrt(1 + (dist / .004) ** 2)
    mad = float(np.median(abs(dist)))
    if not mad < .010:
        raise ValueError("Chart is too far from planar")
    return normal, mad
