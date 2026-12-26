import cv2
import numpy as np

from shoebox.camera import estimate_camera, mapped_principal_point


def test_per_view_focal_search_recovers_camera_for_dense_correspondences():
    height = width = 64
    ys, xs = np.mgrid[:height, :width]
    focal = np.geomspace(32, 192, 21)[12]
    depth = 3 + 0.4 * np.sin(xs / 8) * np.cos(ys / 9)
    camera_points = np.stack([(xs - 32) * depth / focal, (ys - 32) * depth / focal, depth], axis=-1)
    rotation = cv2.Rodrigues(np.array([0.12, -0.2, 0.05]))[0]
    translation = np.array([0.2, -0.3, 0.5])
    world_points = (camera_points - translation) @ rotation
    pose, report = estimate_camera(world_points, np.ones((height, width), dtype=bool))
    assert report["inlier_fraction"] > 0.99
    assert report["median_reprojection_pixels"] < 1e-3
    assert abs(report["focal_pixels"] - focal) < 1e-3
    np.testing.assert_allclose(pose[:3, :3], rotation.T, atol=1e-4)
    np.testing.assert_allclose(pose[:3, 3], -rotation.T @ translation, atol=1e-4)


def test_off_center_principal_point_recovers_camera_for_cropped_view():
    height = width = 64
    ys, xs = np.mgrid[:height, :width]
    focal, principal = 90.0, [17.0, 43.0]
    depth = 3 + 0.4 * np.sin(xs / 8) * np.cos(ys / 9)
    points = np.stack([(xs - principal[0]) * depth / focal, (ys - principal[1]) * depth / focal, depth], axis=-1)
    pose, fit = estimate_camera(points, np.ones((height, width), dtype=bool), focal_hint=focal, principal_point=principal)
    assert fit["inlier_fraction"] > 0.99
    assert fit["median_reprojection_pixels"] < 1e-3
    assert fit["principal_point"] == principal
    np.testing.assert_allclose(pose, np.eye(4), atol=1e-4)


def test_crop_affine_maps_principal_point_instead_of_recentering_it():
    quality = {"original_size": [1000, 600], "source_to_processed": [[0.5, 0, -100], [0, 0.5, 20], [0, 0, 1]]}
    np.testing.assert_allclose(mapped_principal_point(quality), [150, 170])
