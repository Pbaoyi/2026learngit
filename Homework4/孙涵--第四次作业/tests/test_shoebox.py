import json
from types import SimpleNamespace
import sys

from fastapi.testclient import TestClient
from PIL import Image


def test_shoebox_settings_override_defaults(monkeypatch):
    from shoebox.config import setting
    monkeypatch.setenv("SHOEBOX_TEST_VALUE", "current")
    assert setting("TEST_VALUE") == "current"
    monkeypatch.delenv("SHOEBOX_TEST_VALUE")
    assert setting("TEST_VALUE", "fallback") == "fallback"


def test_default_shoe_matting_uses_u2netp(monkeypatch):
    import shoebox.segmentation as segmentation
    monkeypatch.setenv("SHOEBOX_SEGMENTER", "auto")
    monkeypatch.setattr(segmentation, "_rembg_session", None)
    monkeypatch.setattr(segmentation, "_rembg_session_key", None)
    models = []
    monkeypatch.setitem(sys.modules, "rembg", SimpleNamespace(new_session=lambda name, **kwargs: models.append(name) or object(), remove=lambda image, **kwargs: image))
    result, metadata = segmentation.segment_foreground(Image.new("RGBA", (160, 160), "white"))
    assert models == ["u2netp"]
    assert metadata["method"] == "u2netp"
    assert result.size == (160, 160)


def test_collection_contains_only_completed_shoes_and_keeps_history_readable(tmp_path, monkeypatch):
    import shoebox.server as server
    monkeypatch.setattr(server, "OUTPUTS", tmp_path)
    monkeypatch.setattr(server, "_jobs", {})
    for number, subject, status in [("a", "single_shoe", "complete"), ("b", None, "complete"), ("c", "single_shoe", "running")]:
        directory = tmp_path / (number * 32)
        directory.mkdir()
        (directory / "job.json").write_text(json.dumps({"id": number * 32, "status": status, "subject": subject, "display_name": "我的鞋", "input_count": 4, "created_at": 10}), encoding="utf-8")
    client = TestClient(server.app)
    items = client.get("/api/collection").json()["items"]
    assert [item["id"] for item in items] == ["a" * 32]
    assert items[0]["name"] == "我的鞋"
    assert client.get("/api/jobs/" + "b" * 32).status_code == 200


def test_shoe_name_is_saved_without_starting_gpu_and_invalid_names_are_rejected(tmp_path, monkeypatch):
    import shoebox.server as server
    monkeypatch.setattr(server, "OUTPUTS", tmp_path)
    monkeypatch.setattr(server, "DATA", tmp_path)
    monkeypatch.setattr(server, "_jobs", {})
    monkeypatch.setattr(server._pool, "submit", lambda *args: None)
    client = TestClient(server.app)
    def uploads():
        return [("files", ("front.png", b"test", "image/png")), ("files", ("back.png", b"test", "image/png"))]
    response = client.post("/api/jobs", files=uploads(), data={"name": "  我的白鞋  "})
    assert response.status_code == 202
    state = response.json()
    assert state["display_name"] == "我的白鞋" and state["subject"] == "single_shoe"
    assert (tmp_path / state["id"] / "job.json").is_file()
    assert client.post("/api/jobs", files=uploads(), data={"name": "x" * 61}).status_code == 400
    preview = client.post("/api/jobs", files=uploads(), data={"name": "公开鞋类样本", "source_kind": "scan_preview"})
    assert preview.json()["provenance"] == "public_scan_preview"


def test_shoe_correspondence_labels_are_accepted():
    from shoebox.calibration import analyze_landmarks
    import numpy as np
    cameras = {"indices": [0], "c2w": [np.eye(4).tolist()], "focal_pixels": 500}
    result = analyze_landmarks({"observations": [{"label": "toe_mark", "view": 1, "xy": [200, 250]}]}, cameras)
    assert result["observations"][0]["label"] == "toe_mark"
    assert not result["gaussian_optimization_applied"]
