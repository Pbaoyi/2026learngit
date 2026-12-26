import builtins
import json

import pytest

from shoebox.diagnostics import StageRecorder


def test_paused_engine_rejects_before_importing_torch(tmp_path, monkeypatch):
    import shoebox.engine as engine
    monkeypatch.setattr(engine, "DATA", tmp_path)
    (tmp_path / "gpu-paused").write_text("paused")
    original = builtins.__import__

    def forbid_gpu_import(name, *args, **kwargs):
        if name == "torch":
            raise AssertionError("Paused reconstruction must not import a GPU runtime")
        return original(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", forbid_gpu_import)
    model = engine.ReconstructionEngine()
    with pytest.raises(RuntimeError, match="暂停"):
        model.load()
    with pytest.raises(RuntimeError, match="暂停"):
        model.reconstruct([], tmp_path / "job")
    assert model.model is None


def test_stage_checkpoints_remain_separate_json_records(tmp_path):
    path = tmp_path / "job/events.jsonl"
    recorder = StageRecorder(path)
    recorder("export.ply.begin", gaussian_count=400)
    recorder("export.ply.end")
    records = [json.loads(line) for line in path.read_text().splitlines()]
    assert [item["event"] for item in records] == ["export.ply.begin", "export.ply.end"]
    assert records[0]["gaussian_count"] == 400
    assert records[1]["time_epoch"] >= records[0]["time_epoch"]
