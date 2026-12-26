"""CPU camera estimation with per-view intrinsics and explicit fit diagnostics."""
from __future__ import annotations

import cv2
import numpy as np


def mapped_principal_point(quality):
    """Map the assumed original-image center through the recorded crop affine."""
    width, height = quality["original_size"]
    affine = np.asarray(quality["source_to_processed"], dtype=np.float64)
    if affine.shape != (3, 3) or not np.isfinite(affine).all():
        raise ValueError("Invalid source-to-processed transform")
    point = affine @ np.array([width / 2, height / 2, 1.0])
    return (point[:2] / point[2]).tolist()


def estimate_camera(points, mask, focal_hint=None, seed=123, principal_point=None):
    points = np.asarray(points, dtype=np.float64)
    mask = np.asarray(mask, dtype=bool) & np.isfinite(points).all(axis=-1)
    height, width = mask.shape
    principal = np.asarray(principal_point if principal_point is not None else [width / 2, height / 2], dtype=np.float64)
    if principal.shape != (2,) or not np.isfinite(principal).all():
        raise ValueError("Invalid principal point")
    ys, xs = np.nonzero(mask)
    if len(xs) < 20:
        raise ValueError("Insufficient foreground correspondences")
    if len(xs) > 8192:
        indices = np.linspace(0, len(xs) - 1, 8192, dtype=int)
        ys, xs = ys[indices], xs[indices]
    objects = np.ascontiguousarray(points[ys, xs])
    pixels = np.ascontiguousarray(np.c_[xs, ys].astype(np.float64))
    candidates = [float(focal_hint)] if focal_hint is not None else np.geomspace(max(width, height) / 2, max(width, height) * 3, 21)
    best = None
    for focal in candidates:
        matrix = np.array([[focal, 0, principal[0]], [0, focal, principal[1]], [0, 0, 1]], dtype=np.float64)
        cv2.setRNGSeed(seed)
        success, rotation, translation, inliers = cv2.solvePnPRansac(
            objects, pixels, matrix, None, iterationsCount=100,
            reprojectionError=5, flags=cv2.SOLVEPNP_SQPNP)
        if not success or inliers is None or len(inliers) < 20:
            continue
        valid = inliers.ravel()
        rotation, translation = cv2.solvePnPRefineLM(objects[valid], pixels[valid], matrix, None, rotation, translation)
        projected = cv2.projectPoints(objects[valid], rotation, translation, matrix, None)[0].reshape(-1, 2)
        errors = np.linalg.norm(projected - pixels[valid], axis=1)
        score = (len(valid), -float(np.median(errors)))
        if best is None or score > best[0]:
            world_to_camera = np.eye(4)
            world_to_camera[:3, :3] = cv2.Rodrigues(rotation)[0]
            world_to_camera[:3, 3] = translation.ravel()
            depth = (objects[valid] @ world_to_camera[:3, :3].T + translation.ravel())[:, 2]
            if (depth > 0).mean() < 0.95:
                continue
            best = (score, np.linalg.inv(world_to_camera), {"focal_pixels": float(focal),
                    "principal_point": principal.tolist(), "inlier_count": len(valid),
                    "tested_correspondences": len(objects), "inlier_fraction": len(valid) / len(objects),
                    "median_reprojection_pixels": float(np.median(errors)),
                    "intrinsics_measured": False})
    if best is None:
        raise ValueError("PnP failed")
    return best[1], best[2]
