import numpy as np
import pytest

from shoebox.calibration import analyze_landmarks


def synthetic_annotations():
    poses = []
    for x, y in [(-1, 0), (1, 0), (0, 1)]:
        pose = np.eye(4); pose[:3, 3] = [x, y, -8]
        poses.append(pose)
    points = {"toe_mark": [-0.8, -1.35, 0], "detail_a": [0.8, -1.35, 0],
              "heel_mark": [-0.8, 1.35, 0], "detail_b": [0.8, 1.35, 0]}
    observations = []
    for label, xyz in points.items():
        for index, pose in enumerate(poses):
            camera = np.asarray(xyz) - pose[:3, 3]
            xy = 500 * camera[:2] / camera[2] + 256
            observations.append({"label": label, "view": index + 1, "xy": xy.tolist()})
    payload = {"observations": observations, "known_distance": {"a": "toe_mark", "b": "heel_mark", "metres": 2.7}}
    cameras = {"indices": [0, 1, 2], "c2w": [pose.tolist() for pose in poses], "focal_pixels": 500}
    return payload, cameras, points


def test_multi_view_points_recover_scale():
    payload, cameras, truth = synthetic_annotations()
    report = analyze_landmarks(payload, cameras)
    for point in report["landmarks"]:
        assert point["usable"]
        np.testing.assert_allclose(point["point"], truth[point["label"]], atol=1e-6)
        assert point["median_reprojection_pixels"] < 1e-6
    assert report["scaling"]["metres_per_model_unit"] == pytest.approx(1)
    assert not report["gaussian_optimization_applied"]


def test_single_view_and_tiny_baseline_do_not_claim_scale():
    payload, cameras, _ = synthetic_annotations()
    payload["observations"] = payload["observations"][:1]
    report = analyze_landmarks(payload, cameras)
    assert not report["landmarks"][0]["usable"]
    assert report["scaling"] is None
    payload, cameras, _ = synthetic_annotations()
    payload["observations"] = payload["observations"][:2]
    cameras["c2w"][1] = cameras["c2w"][0]
    payload["observations"][1]["xy"] = payload["observations"][0]["xy"]
    assert not analyze_landmarks(payload, cameras)["landmarks"][0]["usable"]


def test_known_distance_resolves_scale_without_changing_the_model():
    payload, cameras, truth = synthetic_annotations()
    for pose in cameras["c2w"]:
        for axis in range(3): pose[axis][3] *= 2
    report = analyze_landmarks(payload, cameras)
    assert report["scaling"]["metres_per_model_unit"] == pytest.approx(0.5)
    assert not report["scaling"]["applied_to_gaussians"]
    for point in report["landmarks"]:
        np.testing.assert_allclose(point["point"], np.array(truth[point["label"]]) * 2, atol=1e-6)


def test_one_grossly_wrong_correspondence_does_not_produce_a_scale():
    payload, cameras, _ = synthetic_annotations()
    payload["observations"][2]["xy"] = [500, 50]
    report = analyze_landmarks(payload, cameras)
    assert not report["landmarks"][0]["usable"]
    assert report["scaling"] is None


@pytest.mark.parametrize("change", ["duplicate", "nan", "bad_view", "bad_scale"])
def test_invalid_annotations_are_rejected(change):
    payload, cameras, _ = synthetic_annotations()
    if change == "duplicate": payload["observations"].append(payload["observations"][0])
    elif change == "nan": payload["observations"][0]["xy"][0] = float("nan")
    elif change == "bad_view": payload["observations"][0]["view"] = 99
    else: payload["known_distance"]["metres"] = -3
    with pytest.raises(ValueError): analyze_landmarks(payload, cameras)
