# -*- coding: utf-8 -*-
"""
Step 1b: Quota-Frugal Amap Place v5 Multi-Category Spatial Fetcher
==================================================================
Strictly capped at <= 160 API calls (< 3.2% of 5,000 monthly quota!), with
incremental disk caching so re-runs cost 0 calls.
Never prints or logs AMAP_API_KEY.
"""
from __future__ import annotations

import json
import os
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Dict, List, Tuple

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from core.coord_transform import gcj02_to_wgs84, wgs84_to_gcj02

RAW_DIR = ROOT / "data" / "raw"
RAW_DIR.mkdir(parents=True, exist_ok=True)
CACHE_PATH = RAW_DIR / "amap_pois_full.json"

# Core + 150m margin in WGS-84
LON_MIN, LON_MAX = 121.4390, 121.4670
LAT_MIN, LAT_MAX = 31.2110, 31.2330

HARD_CALL_LIMIT = 160

# Carefully designed spatial grid & category plan
TASKS = [
    {
        "group": "shopping_malls_and_streets",
        "types": "060100|060101|060102|060103|061000|061001",
        "nx": 2,
        "ny": 2,
        "max_pages": 5,
    },
    {
        "group": "office_towers_and_parks",
        "types": "120100|120200|120201|120202|120203",
        "nx": 3,
        "ny": 3,
        "max_pages": 4,
    },
    {
        "group": "residential_estates_and_lanes",
        "types": "120300|120301|120302|120303|120304",
        "nx": 4,
        "ny": 3,
        "max_pages": 4,
    },
    {
        "group": "hotels",
        "types": "100100|100101|100102|100103|100104|100105|100200",
        "nx": 2,
        "ny": 2,
        "max_pages": 4,
    },
    {
        "group": "public_cultural_medical_edu",
        "types": "090100|090101|090200|140100|140200|140400|140500|080600|080601|141201|141202|141203|130100",
        "nx": 2,
        "ny": 2,
        "max_pages": 4,
    },
    {
        "group": "convenience_24h_and_bars",
        "types": "060200|080304",
        "nx": 3,
        "ny": 2,
        "max_pages": 4,
    },
]


def load_key() -> str:
    env_file = ROOT / ".env"
    if env_file.exists():
        for line in env_file.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line.startswith("AMAP_API_KEY="):
                return line.split("=", 1)[1].strip().strip('"').strip("'")
    return os.environ.get("AMAP_API_KEY", "")


def make_tiles(nx: int, ny: int) -> List[Tuple[float, float, float, float]]:
    lons = [LON_MIN + (LON_MAX - LON_MIN) * i / nx for i in range(nx + 1)]
    lats = [LAT_MIN + (LAT_MAX - LAT_MIN) * j / ny for j in range(ny + 1)]
    tiles = []
    for i in range(nx):
        for j in range(ny):
            tiles.append((lons[i], lats[j], lons[i + 1], lats[j + 1]))
    return tiles


def main():
    key = load_key()
    if not key:
        raise RuntimeError("AMAP_API_KEY not found in .env")

    if CACHE_PATH.exists():
        store = json.loads(CACHE_PATH.read_text(encoding="utf-8"))
    else:
        store = {"completed_queries": [], "api_calls_used": 0, "pois_by_id": {}}

    completed = set(store.get("completed_queries", []))
    pois_by_id: Dict[str, dict] = store.get("pois_by_id", {})
    calls_this_run = 0

    for task in TASKS:
        grp = task["group"]
        tiles = make_tiles(task["nx"], task["ny"])
        grp_added = 0
        for t_idx, (w_lon0, w_lat0, w_lon1, w_lat1) in enumerate(tiles):
            q_id = f"{grp}_tile{t_idx}_{task['nx']}x{task['ny']}"
            if q_id in completed:
                continue

            # Convert WGS84 tile corners (top-left & bottom-right) to GCJ-02 for Amap query
            g_lon0, g_lat1 = wgs84_to_gcj02(w_lon0, w_lat1)
            g_lon1, g_lat0 = wgs84_to_gcj02(w_lon1, w_lat0)
            poly_str = f"{g_lon0:.6f},{g_lat1:.6f}|{g_lon1:.6f},{g_lat0:.6f}"

            tile_ok = False
            for page in range(1, task["max_pages"] + 1):
                if calls_this_run >= HARD_CALL_LIMIT:
                    print(f"[SAFETY CAP] Reached {HARD_CALL_LIMIT} API calls, stopping cleanly.")
                    break

                params = {
                    "key": key,
                    "polygon": poly_str,
                    "types": task["types"],
                    "page_size": "25",
                    "page_num": str(page),
                    "show_fields": "business",
                }
                url = "https://restapi.amap.com/v5/place/polygon?" + urllib.parse.urlencode(params)
                try:
                    with urllib.request.urlopen(url, timeout=15) as resp:
                        res = json.loads(resp.read().decode("utf-8"))
                except Exception as exc:
                    print(f"[{grp} tile {t_idx} p{page}] Network error: {type(exc).__name__}")
                    break

                calls_this_run += 1
                store["api_calls_used"] = store.get("api_calls_used", 0) + 1

                if res.get("status") != "1":
                    print(f"[{grp}] API returned non-OK info: {res.get('info')}")
                    break

                tile_ok = True

                pois = res.get("pois", [])
                for p in pois:
                    pid = p.get("id")
                    loc = p.get("location", "")
                    if not pid or "," not in loc:
                        continue
                    glon, glat = map(float, loc.split(","))
                    wlon, wlat = gcj02_to_wgs84(glon, glat)
                    biz = p.get("business") or {}
                    if pid not in pois_by_id:
                        grp_added += 1
                    pois_by_id[pid] = {
                        "id": pid,
                        "name": p.get("name", ""),
                        "type": p.get("type", ""),
                        "typecode": p.get("typecode", ""),
                        "address": p.get("address", ""),
                        "wgs_lon": round(wlon, 6),
                        "wgs_lat": round(wlat, 6),
                        "gcj_lon": round(glon, 6),
                        "gcj_lat": round(glat, 6),
                        "opentime_today": biz.get("opentime_today", ""),
                        "opentime_week": biz.get("opentime_week", ""),
                        "keytag": biz.get("keytag", ""),
                        "alias": biz.get("alias", ""),
                        "rating": biz.get("rating", ""),
                        "group_fetched": grp,
                    }

                time.sleep(0.22)  # Gentle rate limit (~4.5 QPS, safe for personal tier)
                if len(pois) < 25:
                    break

            if tile_ok:
                completed.add(q_id)
                store["completed_queries"] = sorted(completed)
                store["pois_by_id"] = pois_by_id
                CACHE_PATH.write_text(json.dumps(store, ensure_ascii=False, indent=2), encoding="utf-8")

        print(f"[{grp}] Done! Unique new POIs added: {grp_added} | Calls used this run: {calls_this_run}")

    print("=" * 60)
    print(f"Total unique Amap POIs cached: {len(pois_by_id)}")
    print(f"API calls consumed in this run: {calls_this_run} (Total ever: {store['api_calls_used']} / 5000)")
    print("=" * 60)


if __name__ == "__main__":
    main()
