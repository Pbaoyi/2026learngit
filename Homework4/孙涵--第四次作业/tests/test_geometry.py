import numpy as np
import pytest

from shoebox.geometry import circular_coverage, analyze_camera_coverage, rotate_sh1_coefficients, orbit_framing
from shoebox.geometry import supported_camera_coverage


def test_weak_camera_estimates_do_not_inflate_angular_advice():
    cameras = np.tile(np.eye(4), (3, 1, 1))
    cameras[:, :3, 3] = [[0, -2, 0], [2, 0, 0], [0, 2, 0]]
    fits = [{"inlier_fraction": fraction} for fraction in [.6, .1, .5]]
    result = supported_camera_coverage(cameras, np.zeros(3), [0, 1, 3], fits, 4)
    assert [view["index"] for view in result["views"]] == [1, 4]
    assert result["pose_count"] == 2 and result["input_count"] == 4
    assert result["pose_quality_gate"]["excluded_views"] == [2]
    fits[-1]["inlier_fraction"] = .2
    assert supported_camera_coverage(cameras, np.zeros(3), [0, 1, 3], fits, 4) is None


def test_gap_crossing_zero_is_measured_circularly():
    result = circular_coverage([350, 10])
    assert result["largest_gap_degrees"] == 340
    assert result["next_relative_azimuth_degrees"] == 180


def test_duplicate_directions_do_not_inflate_coverage():
    unique = circular_coverage([0, 90, 180, 270])
    assert circular_coverage([0, 0, 90, 90, 180, 270]) == unique
    assert unique["angular_coverage_fraction"] == 0.5


def test_full_eight_direction_sampling_and_translated_object():
    angles = np.arange(8) * np.pi / 4
    center = np.array([4, -3, 2])
    cameras = np.tile(np.eye(4), (8, 1, 1))
    cameras[:, :3, 3] = center + np.c_[2 * np.sin(angles), -2 * np.cos(angles), np.zeros(8)]
    report = analyze_camera_coverage(cameras, center)
    assert report["angular_coverage_fraction"] == 1
    assert report["largest_gap_degrees"] == 45
    assert [v["relative_azimuth_degrees"] for v in report["views"]] == list(range(0, 360, 45))


def test_invalid_pose_does_not_produce_a_recommendation():
    with pytest.raises(ValueError):
        circular_coverage([float("nan"), 90])
    with pytest.raises(ValueError):
        analyze_camera_coverage(np.eye(4)[None], np.zeros(3))


def test_rotated_sh_preserves_view_dependent_color():
    rng = np.random.default_rng(42)
    features = rng.normal(size=(50, 4, 3))
    directions = rng.normal(size=(50, 3))
    directions /= np.linalg.norm(directions, axis=1, keepdims=True)
    rotation = np.array([[1, 0, 0], [0, 0, 1], [0, -1, 0]])
    rotated = rotate_sh1_coefficients(features, rotation)

    def evaluate(sh, direction):
        basis = np.c_[np.full(len(direction), 0.28209479177387814),
                      -0.4886025119029199 * direction[:, 1],
                      0.4886025119029199 * direction[:, 2],
                      -0.4886025119029199 * direction[:, 0]]
        return np.einsum("nb,nbc->nc", basis, sh)

    np.testing.assert_allclose(evaluate(features, directions), evaluate(rotated, directions @ rotation.T))
    np.testing.assert_array_equal(rotated[:, 0], features[:, 0])


def test_framing_keeps_long_subject_in_view_for_every_orbit_angle():
    rng = np.random.default_rng(2026)
    points = rng.uniform([-2.5, -1, -0.7], [2.5, 1, 0.7], (4000, 3)) + [12, -5, 4]
    result = orbit_framing(points, np.ones(len(points)), focal_pixels=1100)
    center, radius = np.array(result["center"]), result["radius"]
    bounds = np.array(result["bounds"])
    from itertools import product
    corners = np.array(list(product(*zip(bounds[0], bounds[1]))))
    for angle in np.linspace(0, 2 * np.pi, 49):
        position = center + radius * np.array([np.sin(angle), -np.cos(angle), 0.12])
        forward = (center - position) / np.linalg.norm(center - position)
        right = np.cross(forward, [0, 0, 1]); right /= np.linalg.norm(right)
        down = np.cross(forward, right)
        delta = corners - position
        depths = delta @ forward
        assert np.all(depths > 0)
        pixels = 1100 * np.c_[delta @ right, delta @ down] / depths[:, None]
        assert np.max(np.abs(pixels)) <= 256 * result["margin"] + 1e-6


def test_framing_changes_with_focal_and_ignores_isolated_outlier():
    rng = np.random.default_rng(10)
    points = rng.uniform(-1, 1, (2000, 3))
    near = orbit_framing(points, np.ones(2000), 500)
    far = orbit_framing(np.r_[points, [[1e6, 1e6, 1e6]]], np.ones(2001), 1000)
    assert far["radius"] > near["radius"]
    assert far["radius"] < 20
