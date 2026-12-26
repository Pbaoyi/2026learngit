"""Sparse landmark diagnostics; does not silently deform or calibrate a Gaussian model."""
from __future__ import annotations

import itertools
import numpy as np
from scipy.optimize import least_squares

LABELS = {"toe_mark", "heel_mark", "inner_mark", "outer_mark", "detail_a", "detail_b", "detail_c", "detail_d"}


def analyze_landmarks(payload, cameras):
    observations = payload.get("observations")
    if not isinstance(observations, list) or not 1 <= len(observations) <= 64:
        raise ValueError("请提供 1–64 个点位标注。")
    indices = cameras["indices"]
    poses = np.asarray(cameras["c2w"], dtype=float)
    fits = cameras.get("per_view", [])
    view_map = {}
    for slot, index in enumerate(indices):
        fit = fits[slot] if slot < len(fits) else {}
        focal = fit.get("focal_pixels", cameras["focal_pixels"])
        cx, cy = fit.get("principal_point", [256, 256])
        matrix = np.array([[focal, 0, cx], [0, focal, cy], [0, 0, 1]], dtype=float)
        view_map[index + 1] = (poses[slot], matrix)
    grouped, normalized, seen = {}, [], set()
    for observation in observations:
        if not isinstance(observation, dict):
            raise ValueError("点位格式错误。")
        label, view = observation.get("label"), observation.get("view")
        if label not in LABELS or isinstance(view, bool) or not isinstance(view, int) or view not in view_map:
            raise ValueError("请选择有效的特征点和已成功定位的照片。")
        xy = np.asarray(observation.get("xy"), dtype=float)
        if xy.shape != (2,) or not np.isfinite(xy).all() or np.any(xy < 0) or np.any(xy > 511):
            raise ValueError("点位应位于 512×512 处理图内。")
        if (label, view) in seen:
            raise ValueError("同一照片中的同一特征点只能标注一次。")
        seen.add((label, view))
        item = {"label": label, "view": view, "xy": xy.tolist()}
        normalized.append(item)
        grouped.setdefault(label, []).append(item)
    results, warnings = [], []
    for label, track in grouped.items():
        result = {"label": label, "observation_count": len(track), "usable": False}
        if len(track) < 2:
            result["reason"] = "同一个物理点至少需要在两张照片中标注。"
            results.append(result)
            continue
        origins, directions, entries = [], [], []
        for item in track:
            pose, matrix = view_map[item["view"]]
            direction = pose[:3, :3] @ np.linalg.solve(matrix, [*item["xy"], 1])
            direction /= np.linalg.norm(direction)
            origins.append(pose[:3, 3]); directions.append(direction)
            entries.append((np.linalg.inv(pose), matrix, np.asarray(item["xy"])))
        angles = [np.degrees(np.arccos(np.clip(abs(np.dot(a, b)), 0, 1)))
                  for a, b in itertools.combinations(directions, 2)]
        result["max_ray_line_angle_degrees"] = float(max(angles))
        if max(angles) < 1:
            result["reason"] = "视差太小，不能可靠确定深度，请增加不同方向的照片。"
            results.append(result)
            continue
        blocks = np.array([np.eye(3) - np.outer(ray, ray) for ray in directions])
        system = blocks.sum(axis=0)
        if np.linalg.cond(system) > 1e8:
            result["reason"] = "射线几何退化，不能可靠三角化。"
            results.append(result)
            continue
        initial = np.linalg.solve(system, np.einsum("nij,nj->i", blocks, origins))

        def residual(point):
            errors = []
            for w2c, matrix, xy in entries:
                camera_point = w2c[:3, :3] @ point + w2c[:3, 3]
                depth = camera_point[2]
                projected = matrix @ camera_point
                safe_depth = depth if abs(depth) > 1e-8 else 1e-8
                errors.extend(projected[:2] / safe_depth - xy)
            return np.asarray(errors)

        solution = least_squares(residual, initial, loss="huber", f_scale=3, max_nfev=100)
        errors = np.linalg.norm(residual(solution.x).reshape(-1, 2), axis=1)
        positive = all((w2c[:3, :3] @ solution.x + w2c[:3, 3])[2] > 0 for w2c, _, _ in entries)
        median = float(np.median(errors))
        result.update(point=solution.x.tolist(), median_reprojection_pixels=median,
                      max_reprojection_pixels=float(errors.max()),
                      usable=bool(solution.success and positive and median <= 8 and errors.max() <= 20))
        if not result["usable"]:
            result["reason"] = "重投影不一致或点在相机后方，请检查对应点及相机估计。"
        results.append(result)
    points = {item["label"]: np.asarray(item["point"]) for item in results if item["usable"]}
    scaling = None
    distance = payload.get("known_distance")
    if distance is not None:
        if not isinstance(distance, dict) or distance.get("a") not in LABELS or distance.get("b") not in LABELS or distance.get("a") == distance.get("b"):
            raise ValueError("请选择两个不同特征点作为已知距离。")
        metres = distance.get("metres")
        if isinstance(metres, bool) or not isinstance(metres, (int, float)) or not np.isfinite(metres) or not 0.05 <= metres <= 20:
            raise ValueError("已知距离应为 0.05–20 米之间的实际测量值。")
        a, b = distance["a"], distance["b"]
        if a in points and b in points:
            model_distance = float(np.linalg.norm(points[a] - points[b]))
            if model_distance > 1e-6:
                scaling = {"a": a, "b": b, "known_metres": metres,
                           "model_distance": model_distance, "metres_per_model_unit": metres / model_distance,
                           "applied_to_gaussians": False,
                           "note": "Scale estimate only; not a shape correction or independent accuracy certificate."}
        if scaling is None:
            warnings.append("已知距离两端尚未可靠三角化，未计算尺度。")
    return {"schema_version": 1, "coordinate_frame": "first input camera; arbitrary scale",
            "observations": normalized, "landmarks": results, "scaling": scaling,
            "warnings": warnings,
            "camera_optimization_applied": False, "gaussian_optimization_applied": False,
            "accuracy_note": "Reprojection consistency uses estimated cameras; no absolute reconstruction accuracy is asserted."}
