"""Angular sampling analysis; these are estimated directions, not surface visibility."""
from __future__ import annotations

import numpy as np


def orbit_framing(points, opacities, focal_pixels, image_size=512, margin=0.84):
    """Fit a robust foreground bounding sphere to the camera's field of view.

    Coordinates use the canonical z-up frame. The central 98% bounds reject
    isolated floaters; this framing guarantee applies to those bounds, not to
    every predicted Gaussian or its spatial covariance.
    """
    points = np.asarray(points, dtype=float)
    opacities = np.asarray(opacities, dtype=float).reshape(-1)
    if points.ndim != 2 or points.shape[1] != 3 or len(points) != len(opacities):
        raise ValueError("Expected matching Nx3 points and opacities")
    if not np.isfinite(focal_pixels) or focal_pixels <= 0 or not 0 < margin < 1:
        raise ValueError("Invalid focal length or framing margin")
    valid = np.isfinite(points).all(axis=1) & np.isfinite(opacities) & (opacities > 0.05)
    if valid.sum() < 8:
        valid = np.isfinite(points).all(axis=1) & np.isfinite(opacities) & (opacities > 0)
    if valid.sum() < 8:
        raise ValueError("Too few foreground points to fit the preview")
    foreground = points[valid]
    bounds = np.quantile(foreground, [0.01, 0.99], axis=0)
    center = bounds.mean(axis=0)
    sphere_radius = max(float(np.linalg.norm((bounds[1] - bounds[0]) / 2)), 1e-3)
    half_fov = np.arctan(image_size * margin / (2 * focal_pixels))
    # Orbit position z=0.12*horizontal_radius, measured relative to the center.
    distance = sphere_radius / np.sin(half_fov)
    horizontal_radius = distance / np.sqrt(1 + 0.12**2)
    return {"center": center.tolist(), "radius": float(horizontal_radius),
            "bounds": bounds.tolist(), "sphere_radius": sphere_radius,
            "focal_pixels": float(focal_pixels), "image_size": image_size, "margin": margin,
            "method": "opacity > 0.05, 1%-99% axis bounds, FOV-fitted bounding sphere",
            "note": "Framing excludes outliers and does not guarantee Gaussian footprint containment."}


def rotate_sh1_coefficients(features, rotation):
    """Rotate real SH1 RGB coefficients alongside a world-frame rotation.

    The 3DGS basis is [constant, -y, z, -x]. Preserve the evaluated color
    when a direction and the Gaussian are both rotated into the new frame.
    """
    features = np.asarray(features)
    rotation = np.asarray(rotation)
    if features.ndim != 3 or features.shape[1:] != (4, 3) or rotation.shape != (3, 3):
        raise ValueError("Expected N x 4 x 3 SH1 features and a 3 x 3 rotation")
    vectors = np.stack((-features[:, 3], -features[:, 1], features[:, 2]), axis=1)
    rotated = np.einsum("ij,njc->nic", rotation, vectors)
    result = features.copy()
    result[:, 1], result[:, 2], result[:, 3] = -rotated[:, 1], rotated[:, 2], -rotated[:, 0]
    return result


def circular_coverage(angles, sector_degrees=45.0):
    values = np.asarray(angles, dtype=float)
    if values.ndim != 1 or not len(values) or not np.isfinite(values).all():
        raise ValueError("Camera angles must be a nonempty finite vector")
    if not 0 < sector_degrees <= 360:
        raise ValueError("Invalid angular sector")
    values = np.unique(np.mod(values, 360.0))
    extended = np.r_[values, values[0] + 360.0]
    gaps = np.diff(extended)
    index = int(np.argmax(gaps))
    missing = np.maximum(gaps - sector_degrees, 0).sum()
    return {
        "angular_coverage_fraction": round(float(1 - missing / 360), 4),
        "sector_degrees": float(sector_degrees),
        "largest_gap_degrees": round(float(gaps[index]), 2),
        "next_relative_azimuth_degrees": round(float((values[index] + gaps[index] / 2) % 360), 2),
        "largest_gap_start": round(float(values[index]), 2),
        "largest_gap_end": round(float(extended[index + 1]), 2),
        "method": "equal angular sectors around estimated camera azimuths",
    }


def analyze_camera_coverage(cameras, center, valid_indices=None):
    cameras = np.asarray(cameras, dtype=float)
    center = np.asarray(center, dtype=float)
    if cameras.ndim != 3 or cameras.shape[1:] != (4, 4):
        raise ValueError("Camera-to-world matrices must have shape N x 4 x 4")
    indices = list(range(len(cameras))) if valid_indices is None else list(valid_indices)
    vectors = cameras[:, :3, 3] - center
    lengths = np.linalg.norm(vectors, axis=-1)
    if not np.isfinite(vectors).all() or np.any(lengths < 1e-6):
        raise ValueError("Degenerate estimated camera positions")
    azimuths = np.degrees(np.arctan2(vectors[:, 0], -vectors[:, 1]))
    relative = (azimuths - azimuths[0]) % 360.0
    elevations = np.degrees(np.arcsin(np.clip(vectors[:, 2] / lengths, -1, 1)))
    report = circular_coverage(relative)
    report["views"] = [{
        "index": index + 1, "relative_azimuth_degrees": round(float(azimuth), 2),
        "elevation_degrees": round(float(elevation), 2),
    } for index, azimuth, elevation in zip(indices, relative, elevations)]
    report["reference_view"] = indices[0] + 1
    report["reference_note"] = "Azimuth 0 is the first included input camera. No anatomical direction or metric scale is inferred."
    report["pose_count"] = len(cameras)
    return report


def supported_camera_coverage(cameras, center, indices, fits, input_count, minimum_support=0.35):
    """Exclude weak PnP estimates from angular advice; this is a heuristic gate."""
    if not len(cameras) == len(indices) == len(fits):
        raise ValueError("Camera estimates and diagnostics must have matching lengths")
    selected = [position for position, fit in enumerate(fits)
                if np.isfinite(fit.get("inlier_fraction", float("nan")))
                and fit["inlier_fraction"] >= minimum_support]
    if len(selected) < 2:
        return None
    report = analyze_camera_coverage(np.asarray(cameras)[selected], center, [indices[position] for position in selected])
    report["input_count"] = input_count
    report["pose_quality_gate"] = {"minimum_inlier_fraction": minimum_support,
        "excluded_views": [index + 1 for position, index in enumerate(indices) if position not in selected],
        "note": "PnP correspondence support heuristic; not measured calibration or a geometry accuracy guarantee."}
    return report
