import json
import numpy as np
import pytest
from fastapi.testclient import TestClient


@pytest.fixture
def client_and_directory(tmp_path, monkeypatch):
    import shoebox.server as server
    monkeypatch.setattr(server, "OUTPUTS", tmp_path / "outputs")
    monkeypatch.setattr(server, "DATA", tmp_path)
    monkeypatch.setattr(server, "_jobs", {})
    directory = tmp_path / "outputs" / ("a" * 32)
    directory.mkdir(parents=True)
    (directory / "job.json").write_text(json.dumps({"id": "a" * 32, "status": "complete"}))
    poses = []
    for x in [-1, 1]:
        pose = np.eye(4); pose[:3, 3] = [x, 0, -8]; poses.append(pose.tolist())
    (directory / "cameras.json").write_text(json.dumps({"indices": [0, 1], "c2w": poses, "focal_pixels": 500}))
    with TestClient(server.app) as client:
        yield client, directory, tmp_path


def test_landmark_api_saves_analysis_and_serves_download(client_and_directory):
    client, directory, _ = client_and_directory
    payload = {"observations": [{"label": "detail_a", "view": 1, "xy": [318.5, 256]},
                                {"label": "detail_a", "view": 2, "xy": [193.5, 256]}]}
    response = client.post('/api/jobs/' + 'a' * 32 + '/landmarks', json=payload)
    assert response.status_code == 200
    assert response.json()["landmarks"][0]["usable"]
    assert not response.json()["gaussian_optimization_applied"]
    assert (directory / "geometry.json").is_file()
    assert client.get('/api/jobs/' + 'a' * 32 + '/files/geometry.json').status_code == 200


def test_invalid_landmarks_do_not_write_result(client_and_directory):
    client, directory, _ = client_and_directory
    response = client.post('/api/jobs/' + 'a' * 32 + '/landmarks', json={"observations": [
        {"label": "detail_a", "view": 1, "xy": [-10, 200]}]})
    assert response.status_code == 400
    assert not (directory / "geometry.json").exists()


def test_pause_blocks_submission_and_is_visible_in_health(client_and_directory):
    client, _, root = client_and_directory
    (root / "gpu-paused").write_text("paused")
    assert client.get('/api/health').json()["reconstruction_paused"]
    response = client.post('/api/jobs', files=[('files', ('a.jpg', b'fake', 'image/jpeg')),
                                               ('files', ('b.jpg', b'fake', 'image/jpeg'))])
    assert response.status_code == 503


def test_running_job_cannot_be_annotated(client_and_directory):
    client, directory, _ = client_and_directory
    (directory / "job.json").write_text(json.dumps({"id": "a" * 32, "status": "running"}))
    response = client.post('/api/jobs/' + 'a' * 32 + '/landmarks', json={"observations": []})
    assert response.status_code == 409
    assert not (directory / "geometry.json").exists()
