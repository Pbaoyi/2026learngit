"""Run with python -m research.synthetic [--cuda] from the repository root."""
import argparse

import numpy as np

from .geometry import center_pair, fit_plane

auto_deploy = False


def geometry_test():
    y, x = np.mgrid[-.2:.2:16j, -.2:.2:16j]
    xyz = np.stack([x, y, 2 + .1*x - .2*y], -1).reshape(-1, 3)
    xyz[::17, 2] += .3
    normal, mad = fit_plane(xyz, 2.)
    np.testing.assert_allclose(normal, [-.05, .1, .5], atol=1e-3)
    assert mad < .001
    p = np.linspace(0, 1, 17)
    near, far = center_pair(2., .3, p)
    np.testing.assert_allclose(p*near + (1-p)*far, 2.)
    np.testing.assert_allclose(far-near, .3)
    print("Passed robust plane fit and expected-depth conservation.")


def cuda_test():
    import torch
    from .renderer21 import LayeredProjection

    x, y = np.meshgrid(np.linspace(-.48, .48, 45), np.linspace(-.48, .48, 45))
    xyz = np.stack([x, y, np.where(x < 0, -.055, .055)], -1).reshape(-1, 3)
    n = len(xyz)
    views = np.tile(np.eye(4), (2, 1, 1))
    views[:, 2, 3] = 2.
    views[:, 0, 3] = [-.04, .04]
    rgba = np.full((2, 128, 128, 4), 255, np.uint8)
    rgba[:, 29:99, 29:99, :3] = 140
    for j, shift in enumerate((-3, 3)):
        rgba[j, 39:89:6, 40+shift:88+shift, :3] = 72
    model = LayeredProjection(
        xyz, np.tile([1., 0, 0, 0], (n, 1)), np.full((n, 3), .021),
        np.full(n, .9), np.full((n, 3), .55), views, 1., rgba,
    )
    K = np.array([[128, 0, 64], [0, 128, 64], [0, 0, 1]])
    V = views.mean(0)
    a = model.render(V, K, 128, 128, "sync")
    b = model.render(V, K, 128, 128, "joint")
    assert b.shape == (128, 128, 4) and torch.isfinite(b).all()
    assert torch.equal(a[..., 3], b[..., 3]) and b[..., 3].max() > .9
    print("Passed CUDA rendering and coverage consistency.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cuda", action="store_true")
    args = parser.parse_args()
    geometry_test()
    if args.cuda:
        cuda_test()
