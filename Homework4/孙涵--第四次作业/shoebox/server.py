from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import re
import shutil
import threading
import time
import traceback
import uuid

from fastapi import FastAPI, File, Form, HTTPException, UploadFile, Body
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from . import __version__
from .config import CHECKPOINT, DATA, EXAMPLE, MAX_IMAGE_BYTES, MAX_VIEWS, OUTPUTS, STATIC

_pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="shoebox-gpu")
_lock = threading.RLock()
_jobs = {}
_engine = None
_demo_guard = threading.Lock()


def job_dir(job_id):
    if not re.fullmatch(r"[a-f0-9]{32}", job_id):
        raise HTTPException(404, "没有找到这次重建")
    directory = (OUTPUTS / job_id).resolve()
    if directory.parent != OUTPUTS.resolve() or not directory.is_dir():
        raise HTTPException(404, "没有找到这次重建")
    return directory


def save_state(state):
    path = OUTPUTS / state["id"] / "job.json"
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
    temporary.replace(path)


def state_for(job_id):
    directory = job_dir(job_id)
    with _lock:
        if job_id in _jobs:
            return json.loads(json.dumps(_jobs[job_id]))
    path = directory / "job.json"
    if not path.exists():
        raise HTTPException(404, "没有找到这次重建")
    state = json.loads(path.read_text(encoding="utf-8"))
    if state.get("status") in ["queued", "running"]:
        state.update(status="interrupted", message="服务曾重启，请重新提交照片。")
    return state


def run_job(job_id, paths, remove_background, provenance):
    global _engine
    directory = OUTPUTS / job_id

    def progress(stage, percent, message):
        with _lock:
            _jobs[job_id].update(status="running", stage=stage, progress=percent, message=message)
            save_state(_jobs[job_id])
    try:
        from .engine import ReconstructionEngine
        if _engine is None:
            _engine = ReconstructionEngine()
        report = _engine.reconstruct(paths, directory, remove_background, progress, provenance)
        with _lock:
            _jobs[job_id].update(status="complete", stage="complete", progress=100, message="重建完成", report=report)
            save_state(_jobs[job_id])
        if provenance == "official_sample":
            (DATA / "shoebox-demo.json").write_text(json.dumps({"job_id": job_id}))
    except Exception as exc:
        (directory / "error.log").write_text(traceback.format_exc(), encoding="utf-8")
        message = str(exc) if isinstance(exc, ValueError) else "重建未能完成。请检查照片，或查看本地任务日志。"
        if "out of memory" in str(exc).lower():
            message = "显存不足，请减少到 2–4 张照片后重试。"
        with _lock:
            _jobs[job_id].update(status="failed", message=message, stage="failed")
            save_state(_jobs[job_id])


def submit_job(directory, paths, remove_background, provenance, display_name=""):
    job_id = directory.name
    state = {"id": job_id, "status": "queued", "stage": "queued", "progress": 0,
             "message": "等待重建", "created_at": time.time(), "input_count": len(paths), "provenance": provenance,
             "subject": "single_shoe", "display_name": display_name or "未命名鞋款"}
    with _lock:
        _jobs[job_id] = state
        save_state(state)
    _pool.submit(run_job, job_id, paths, remove_background, provenance)
    return state


app = FastAPI(title="Shoebox", version=__version__)


@app.middleware("http")
async def isolation_headers(request, call_next):
    response = await call_next(request)
    response.headers["Cross-Origin-Opener-Policy"] = "same-origin"
    response.headers["Cross-Origin-Embedder-Policy"] = "require-corp"
    response.headers["Cross-Origin-Resource-Policy"] = "same-origin"
    response.headers["X-Content-Type-Options"] = "nosniff"
    return response


@app.get("/api/health")
def health():
    return {"status": "ok", "product": "shoebox", "target": "single_shoe", "version": __version__, "model_downloaded": CHECKPOINT.is_file(),
            "example_available": EXAMPLE.is_dir(), "max_views": MAX_VIEWS,
            "reconstruction_paused": (DATA / "gpu-paused").is_file()}


@app.post("/api/jobs", status_code=202)
async def create_job(files: list[UploadFile] = File(...), remove_background: bool = Form(True), name: str = Form(""), source_kind: str = Form("user_photo")):
    if (DATA / "gpu-paused").exists():
        raise HTTPException(503, "GPU 重建已暂停，请稍后重试。")
    if not 2 <= len(files) <= MAX_VIEWS:
        raise HTTPException(400, f"请选择 2–{MAX_VIEWS} 张照片，建议使用 4–8 个相邻视角。")
    name = name.strip()
    if len(name) > 60 or any(ord(character) < 32 for character in name):
        raise HTTPException(400, "鞋款名称请控制在 60 个字符以内，不包含换行。")
    if source_kind not in {"user_photo", "scan_preview"}:
        raise HTTPException(400, "照片来源类型无效。")
    directory = OUTPUTS / uuid.uuid4().hex
    originals = directory / "originals"
    originals.mkdir(parents=True)
    paths = []
    try:
        for index, upload in enumerate(files):
            extension = Path(upload.filename or "").suffix.lower()
            if extension not in [".png", ".jpg", ".jpeg", ".webp"]:
                raise HTTPException(400, "目前支持 JPG、PNG 和 WebP 照片。")
            path = originals / f"{index + 1:02d}{extension}"
            count = 0
            with path.open("wb") as output:
                while chunk := await upload.read(1024 * 1024):
                    count += len(chunk)
                    if count > MAX_IMAGE_BYTES:
                        raise HTTPException(413, "单张照片请控制在 20 MB 以内。")
                    output.write(chunk)
            if count == 0:
                raise HTTPException(400, "照片文件为空。")
            paths.append(path)
    except Exception:
        shutil.rmtree(directory)
        raise
    finally:
        for upload in files:
            await upload.close()
    provenance = "public_scan_preview" if source_kind == "scan_preview" else "user_upload"
    return submit_job(directory, paths, remove_background, provenance, name)


@app.get("/api/collection")
def collection():
    items = []
    for path in OUTPUTS.glob("*/job.json"):
        if not re.fullmatch(r"[a-f0-9]{32}", path.parent.name) or path.parent.resolve().parent != OUTPUTS.resolve():
            continue
        try:
            state = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if state.get("status") != "complete" or state.get("subject") != "single_shoe" or state.get("id") != path.parent.name:
            continue
        items.append({"id": state["id"], "name": state.get("display_name", "未命名鞋款"),
                      "created_at": state.get("created_at", 0), "input_count": state.get("input_count", 0),
                      "provenance": state.get("provenance"), "cover": f"/api/jobs/{state['id']}/views/1"})
    items.sort(key=lambda item: item["created_at"], reverse=True)
    return {"items": items[:100]}


@app.post("/api/demo")
def demo():
    if (DATA / "gpu-paused").exists():
        raise HTTPException(503, "GPU 重建已暂停，请稍后重试。")
    with _demo_guard:
        manifest = DATA / "shoebox-demo.json"
        if manifest.exists():
            try:
                state = state_for(json.loads(manifest.read_text(encoding="utf-8"))["job_id"])
                if state["status"] == "complete" and state.get("subject") == "single_shoe":
                    return state
            except (HTTPException, KeyError, ValueError):
                pass
        with _lock:
            for state in _jobs.values():
                if state.get("provenance") == "official_sample" and state["status"] in ["queued", "running"]:
                    return json.loads(json.dumps(state))
        paths = sorted(EXAMPLE.glob("*.png"))[:MAX_VIEWS]
        if len(paths) < 2:
            raise HTTPException(503, "示例照片尚未准备好。")
        directory = OUTPUTS / uuid.uuid4().hex
        directory.mkdir()
        return submit_job(directory, paths, True, "official_sample", "adistar boost · 公开渲染样本")


@app.get("/api/jobs/{job_id}")
def get_job(job_id: str):
    return state_for(job_id)


@app.post("/api/jobs/{job_id}/landmarks")
def save_landmarks(job_id: str, payload: dict = Body(...)):
    directory = job_dir(job_id)
    if state_for(job_id)["status"] != "complete":
        raise HTTPException(409, "请在本次重建完成后标注。")
    from .calibration import analyze_landmarks
    try:
        report = analyze_landmarks(payload, json.loads((directory / "cameras.json").read_text(encoding="utf-8")))
    except (ValueError, TypeError, KeyError) as exc:
        raise HTTPException(400, str(exc)) from exc
    with _lock:
        temporary = directory / "geometry.json.tmp"
        temporary.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        temporary.replace(directory / "geometry.json")
    return report


@app.get("/api/jobs/{job_id}/files/{filename}")
def artifact(job_id: str, filename: str):
    allowed = {"model.ply", "scene.splat", "orbit.mp4", "preview.jpg", "inputs.jpg", "report.json", "coverage.json", "cameras.json", "geometry.json"}
    if filename not in allowed:
        raise HTTPException(404)
    path = job_dir(job_id) / filename
    if not path.is_file():
        raise HTTPException(404)
    return FileResponse(path)


@app.get("/api/jobs/{job_id}/views/{index}")
def input_preview(job_id: str, index: int):
    if index < 1 or index > MAX_VIEWS:
        raise HTTPException(404)
    path = job_dir(job_id) / "processed" / f"{index:02d}.png"
    if not path.exists():
        raise HTTPException(404)
    return FileResponse(path)


@app.delete("/api/jobs/{job_id}")
def delete_job(job_id: str):
    directory = job_dir(job_id)
    with _lock:
        state = state_for(job_id)
        if state["status"] in ["queued", "running"]:
            raise HTTPException(409, "请等本次重建结束后再删除。")
        shutil.rmtree(directory)
        _jobs.pop(job_id, None)
    return {"deleted": True}


app.mount("/static", StaticFiles(directory=STATIC), name="static")


@app.get("/")
def index():
    return FileResponse(STATIC / "index.html")
