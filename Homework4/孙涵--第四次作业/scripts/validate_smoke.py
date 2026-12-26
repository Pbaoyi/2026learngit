"""Exercise the real HTTP upload, CPU segmentation, CUDA model and exported files.

Use the four public shoe previews from fetch_shoe_samples.py.
Run after starting the local single-user application.
"""
from __future__ import annotations

import io
import json
import os
from pathlib import Path
import time
import sys

import imageio.v2 as imageio
import numpy as np
from PIL import Image
from plyfile import PlyData
import requests

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from shoebox.config import DATA, EXAMPLE
BASE = os.environ.get("SHOEBOX_TEST_URL", "http://127.0.0.1:7860")


def main():
    session = requests.Session()
    session.trust_env = False  # Keep this localhost test outside any HTTP proxy.
    checks = []

    def check(name, condition):
        assert condition, name
        checks.append(name)
        print("PASS", name, flush=True)

    check("health", session.get(BASE + "/api/health", timeout=10).json()["model_downloaded"])
    one = [("files", ("a.png", b"x", "image/png"))]
    check("reject_one_view", session.post(BASE + "/api/jobs", files=one, timeout=10).status_code == 400)
    unsupported = [("files", (name, b"x")) for name in ["a.txt", "b.png"]]
    check("reject_unsupported_extension", session.post(BASE + "/api/jobs", files=unsupported, timeout=10).status_code == 400)
    empty = [("files", (name, b"")) for name in ["a.png", "b.png"]]
    check("reject_empty_file", session.post(BASE + "/api/jobs", files=empty, timeout=10).status_code == 400)
    check("reject_invalid_job", session.get(BASE + "/api/jobs/not-a-job", timeout=10).status_code == 404)
    files = []
    for path in sorted(EXAMPLE.glob("*.png")):
        with Image.open(path) as source:
            rgba = source.convert("RGBA")
            background = Image.new("RGBA", rgba.size, "white")
            rgb = Image.alpha_composite(background, rgba).convert("RGB")
            buffer = io.BytesIO()
            rgb.save(buffer, format="JPEG", quality=95)
            files.append(("files", (path.stem + ".jpg", buffer.getvalue(), "image/jpeg")))
    check("four_rgb_inputs_without_alpha", len(files) == 4)
    response = session.post(BASE + "/api/jobs", files=files, data={"remove_background": "true", "source_kind": "scan_preview", "name": "Public shoe validation"}, timeout=30)
    check("multipart_upload_accepted", response.status_code == 202)
    job = response.json()
    job_id = job["id"]
    check("active_job_cannot_be_deleted", session.delete(BASE + "/api/jobs/" + job_id, timeout=10).status_code == 409)
    deadline = time.monotonic() + 600
    last = ""
    while job["status"] not in ["complete", "failed", "interrupted"]:
        assert time.monotonic() < deadline, "Reconstruction exceeded ten minutes"
        time.sleep(1)
        job = session.get(BASE + "/api/jobs/" + job_id, timeout=10).json()
        if job.get("stage") != last:
            last = job.get("stage")
            print("STAGE", last, job.get("message"), flush=True)
    check("rgb_segmentation_and_reconstruction_complete", job["status"] == "complete")
    report = job["report"]
    check("all_inputs_have_no_supplied_alpha", all(not q["alpha_supplied"] for q in report["quality"]))
    output = DATA / "outputs" / job_id
    vertices = PlyData.read(output / "model.ply")["vertex"].data
    check("ply_vertex_count_matches_report", len(vertices) == report["gaussian_count"])
    check("ply_fields_finite", all(np.isfinite(vertices[name]).all() for name in vertices.dtype.names))
    check("ply_quaternions_normalized", np.allclose(np.sqrt(sum(vertices[f"rot_{i}"] ** 2 for i in range(4))), 1, atol=1e-4))
    rows = np.fromfile(output / "scene.splat", dtype=np.uint8).reshape(-1, 32)
    check("splat_vertex_count_matches_ply", len(rows) == len(vertices))
    numeric = rows[:, :24].copy().view(np.float32).reshape(-1, 6)
    check("splat_scales_positive_and_finite", bool(np.isfinite(numeric).all() and (numeric[:, 3:] > 0).all()))
    video = imageio.get_reader(output / "orbit.mp4")
    try:
        check("orbit_48_readable_frames", video.count_frames() == 48 and video.get_data(0).shape == (512, 512, 3))
    finally:
        video.close()
    check("artifact_allowlist_hides_internal_files", session.get(BASE + f"/api/jobs/{job_id}/files/error.log", timeout=10).status_code == 404)
    check("report_download", session.get(BASE + f"/api/jobs/{job_id}/files/report.json", timeout=10).status_code == 200)
    result = {"kind": "shoe_demo_rgb_upload", "checks": checks, "job_id": job_id, "report": report}
    (DATA / "reports").mkdir(exist_ok=True)
    (DATA / "reports/smoke-validation.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print("SMOKE_VALIDATION_OK", len(checks), job_id, flush=True)


if __name__ == "__main__":
    main()
