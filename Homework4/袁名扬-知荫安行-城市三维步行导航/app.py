# -*- coding: utf-8 -*-
"""
FastAPI Backend for《知荫·安行》(Shade & Safe Walk — Shanghai Jing'an · JuFuChang · Hengfu)
Run with:
    .venv\\Scripts\\python.exe app.py
Opens at:
    http://127.0.0.1:8000
"""
from __future__ import annotations

import os
import sys
import threading
import time
import webbrowser
from contextlib import asynccontextmanager
from datetime import date
from pathlib import Path
from typing import Dict, Optional

from fastapi import FastAPI, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from shapely.geometry import LineString
import numpy as np
import uvicorn

from core.coord_transform import gcj02_to_wgs84, wgs84_to_gcj02, wgs84_to_gcj02_array
from core.workspace_service import SpatialAnalysisService

ROOT = Path(__file__).resolve().parent
STATIC_DIR = ROOT / "static"
OUT_DIR = ROOT / "outputs"

svc: Optional[SpatialAnalysisService] = None


@asynccontextmanager
async def lifespan(app: FastAPI):
    global svc
    svc = SpatialAnalysisService()
    if "--open" in sys.argv:
        threading.Timer(0.6, lambda: webbrowser.open(f"http://127.0.0.1:8000/?v={int(time.time())}")).start()
    yield


app = FastAPI(
    title="知荫·安行 | 城市微尺度人本步行空间分析与导航系统",
    version="1.0.0",
    lifespan=lifespan,
)
app.add_middleware(GZipMiddleware, minimum_size=1000)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


def get_svc() -> SpatialAnalysisService:
    global svc
    if svc is None:
        svc = SpatialAnalysisService()
    return svc


def _read_local_env() -> Dict[str, str]:
    env_map: Dict[str, str] = {}
    env_path = ROOT / ".env"
    if env_path.exists():
        for raw_line in env_path.read_text(encoding="utf-8", errors="ignore").splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            env_map[k.strip()] = v.strip().strip('"').strip("'")
    return env_map


@app.get("/api/amap_config")
def api_amap_config():
    """Serves AMap JS API 2.0 credentials strictly to local browser runtime from .env."""
    env_map = _read_local_env()
    js_key = os.environ.get("AMAP_JS_KEY") or env_map.get("AMAP_JS_KEY") or os.environ.get("AMAP_KEY") or env_map.get("AMAP_KEY") or ""
    js_secret = os.environ.get("AMAP_JS_SECRET") or env_map.get("AMAP_JS_SECRET") or os.environ.get("AMAP_SECRET") or env_map.get("AMAP_SECRET") or ""
    return {
        "has_js_key": bool(js_key),
        "js_key": js_key,
        "js_secret": js_secret,
    }


@app.get("/")
def index():
    return FileResponse(
        STATIC_DIR / "index.html",
        headers={"Cache-Control": "no-store, no-cache, must-revalidate, max-age=0"},
    )


@app.get("/api/init")
def api_init():
    s = get_svc()
    exp_metrics = None
    exp_path = OUT_DIR / "experiment_metrics.json"
    if exp_path.exists():
        import json
        with open(exp_path, "r", encoding="utf-8") as f:
            exp_metrics = json.load(f)

    return {
        "summary": s.db_summary,
        "crs": "GCJ-02 (高德原生3D白模 + 规划走廊60m精细3D按需融合)",
        "landmarks": s.landmarks_gcj,
        "experiment_metrics": exp_metrics,
    }


@app.get("/api/clean_labels")
def api_clean_labels():
    """Serves curated icon-prefixed POIs and residential compound names (zero building/door unit numbers like 17号/18号)."""
    s = get_svc()
    return {"count": len(s.clean_map_labels), "labels": s.clean_map_labels}


@app.get("/api/search")
def api_search(
    q: str = Query(""),
    limit: int = Query(10, ge=1, le=25),
):
    """Instant offline search across 8 landmarks, named 3D buildings, and 5,277 local POIs (<1ms, 0 API quota)."""
    s = get_svc()
    return {"results": s.search_places(q, limit=limit)}


@app.get("/api/edges_layer")
def api_edges_layer():
    """Lazy-loaded full-area road micro-segments (only fetched when opening Gi* Diagnostics or Road Heatmap)."""
    s = get_svc()
    return {"edges": s.edges_gcj_fc}


@app.get("/api/environment")
def api_environment(
    hour: float = Query(14.0, ge=0.0, le=24.0),
    date_str: str = Query("2026-07-15"),
    include_shadows: bool = Query(True),
):
    s = get_svc()
    try:
        target_dt = date.fromisoformat(date_str)
    except ValueError:
        target_dt = date(2026, 7, 15)

    st = s.get_dynamic_state(hour, target_date=target_dt)
    shadows_fc = {"type": "FeatureCollection", "features": []}
    if include_shadows and st["solar"]["is_daylight"]:
        shadows_fc = s.get_shadow_geojson(hour, target_date=target_dt, min_height_m=14.5)["geojson"]

    return {
        "solar": st["solar"],
        "edge_total_shade": np.round(st["total_shade"], 3).tolist(),
        "edge_bldg_shade": np.round(st["bldg_shade"], 3).tolist(),
        "edge_safety": np.round(st["safety_index"], 3).tolist(),
        "edge_phys_lux": np.round(st["physical_illuminance"], 3).tolist(),
        "active_poi_mask": st["active_poi_mask"].astype(int).tolist(),
        "active_poi_count": st["active_poi_count"],
        "total_poi_count": st["total_poi_count"],
        "active_by_category": st["active_by_category"],
        "mean_shade_pct": round(float(np.mean(st["total_shade"])) * 100.0, 1),
        "mean_bldg_shade_pct": round(float(np.mean(st["bldg_shade"])) * 100.0, 1),
        "mean_safety_pct": round(float(np.mean(st["safety_index"])) * 100.0, 1),
        "mean_phys_lux_pct": round(float(np.mean(st["physical_illuminance"])) * 100.0, 1),
        "dim_segment_pct": st["dim_segment_pct"],
        "shadows": shadows_fc,
    }


@app.get("/api/route")
def api_route(
    orig_lon: float = Query(...),
    orig_lat: float = Query(...),
    dest_lon: float = Query(...),
    dest_lat: float = Query(...),
    hour: float = Query(14.0, ge=0.0, le=24.0),
    date_str: str = Query("2026-07-15"),
    mode: str = Query("day_cool"),
    intensity: float = Query(1.0, ge=0.2, le=3.0),
):
    s = get_svc()
    try:
        target_dt = date.fromisoformat(date_str)
    except ValueError:
        target_dt = date(2026, 7, 15)

    # Frontend map operates in Amap GCJ-02: convert input OD to WGS-84 for metric routing,
    # then convert output route polylines back to GCJ-02 for 0-offset map rendering!
    w_orig_lon, w_orig_lat = gcj02_to_wgs84(orig_lon, orig_lat)
    w_dest_lon, w_dest_lat = gcj02_to_wgs84(dest_lon, dest_lat)

    st = s.get_dynamic_state(hour, target_date=target_dt)
    active_xy = s.safety_engine.poi_xy[st["active_poi_mask"]]
    result = s.router.compare_three_routes(
        orig_lon=w_orig_lon,
        orig_lat=w_orig_lat,
        dest_lon=w_dest_lon,
        dest_lat=w_dest_lat,
        mode=mode,
        total_shade=st["total_shade"],
        bldg_shade=st["bldg_shade"],
        safety_index=st["safety_index"],
        active_poi_xy=active_xy,
        custom_intensity=intensity,
    )
    # Slice 60m corridor fine 3D buildings, hole-free native white-model masks, shadows & active POIs
    wgs_routes_coords = [r["coordinates"] for r in result["routes"] if r.get("coordinates")]
    corridor = s.get_route_corridor_bundle(
        wgs_routes_coords=wgs_routes_coords,
        hour_local=hour,
        target_date=target_dt,
        active_poi_mask=st["active_poi_mask"],
        buffer_m=60.0,
    )

    o_glon, o_glat = wgs84_to_gcj02(*result["origin"]["coordinates"])
    d_glon, d_glat = wgs84_to_gcj02(*result["destination"]["coordinates"])
    result["origin"]["coordinates"] = [round(o_glon, 6), round(o_glat, 6)]
    result["destination"]["coordinates"] = [round(d_glon, 6), round(d_glat, 6)]
    for r in result["routes"]:
        if r["coordinates"]:
            raw_coords = r["coordinates"]
            if len(raw_coords) >= 4:
                simp_line = LineString(raw_coords).simplify(0.000010, preserve_topology=False)
                arr = np.asarray(simp_line.coords, dtype=float)
            else:
                arr = np.asarray(raw_coords, dtype=float)
            glons, glats = wgs84_to_gcj02_array(arr[:, 0], arr[:, 1])
            r["coordinates"] = np.round(np.column_stack([glons, glats]), 6).tolist()
        if r.get("profile"):
            p_lons = np.array([pt["lon"] for pt in r["profile"]], dtype=float)
            p_lats = np.array([pt["lat"] for pt in r["profile"]], dtype=float)
            pg_lons, pg_lats = wgs84_to_gcj02_array(p_lons, p_lats)
            for pt, glon_i, glat_i in zip(r["profile"], pg_lons, pg_lats):
                pt["lon"] = round(float(glon_i), 6)
                pt["lat"] = round(float(glat_i), 6)

    result["solar"] = st["solar"]
    result["hour"] = hour
    result["kpi"] = {
        "mean_shade_pct": round(float(np.mean(st["total_shade"])) * 100.0, 1),
        "mean_phys_lux_pct": round(float(np.mean(st["physical_illuminance"])) * 100.0, 1),
        "dim_segment_pct": st["dim_segment_pct"],
        "active_poi_count": st["active_poi_count"],
    }
    result["corridor"] = corridor
    return result


@app.get("/api/diagnostics")
def api_diagnostics(
    diag_type: str = Query("sun_exposure"),
    hour: float = Query(13.5, ge=0.0, le=24.0),
    date_str: str = Query("2026-07-15"),
    intervene_streets: str = Query(""),
):
    s = get_svc()
    try:
        target_dt = date.fromisoformat(date_str)
    except ValueError:
        target_dt = date(2026, 7, 15)
    streets_list = [x.strip() for x in intervene_streets.split(",") if x.strip()] if intervene_streets else []
    return s.get_spatial_diagnostics(
        diag_type=diag_type,
        hour_local=hour,
        target_date=target_dt,
        intervene_streets=streets_list,
    )


if STATIC_DIR.exists():
    app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")
if OUT_DIR.exists():
    app.mount("/outputs", StaticFiles(directory=str(OUT_DIR)), name="outputs")


if __name__ == "__main__":
    print("=" * 68)
    print("  知荫·安行 (Shade & Safe Walk) 空间分析交互系统已启动")
    print("  浏览器打开: http://127.0.0.1:8000")
    print("=" * 68)
    uvicorn.run(app, host="127.0.0.1", port=8000)
