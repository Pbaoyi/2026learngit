# -*- coding: utf-8 -*-
"""
Step 1d: Systemic Full-Category Amap POI Expansion + OSM Institutional Campus Polygons
======================================================================================
1. Expands Amap Place v5 POI coverage across a 4x4 grid to capture ALL street-level
   active urban POIs previously omitted:
     - Dining, Fast Food, Western/Japanese, Snacks (050100|050200|050300|050400)
     - Cafes, Tea/Boba, Bakeries & Pastry e.g. 红宝石/NAO!CAFE (050500|050600|050700|050800|050900)
     - Convenience, Supermarkets, Food Shops, Fashion & Lifestyle Retail (060200|060300|060400|060700|060800|061100|061200)
     - Pharmacies, Banks, 24h ATMs, Subway Exits & Bus Stops (090600|090601|160100|160300|150500|150700)
   Strictly capped at <= 260 API calls (keeps >4,600 monthly quota untouched!).

2. Fetches all OSM Campus/Compound Polygons (schools, universities, research institutes,
   hospitals, cultural compounds, commercial landuse) so entire multi-building campuses
   are classified cohesively without point-snapping errors.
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
CACHE_PATH = RAW_DIR / "amap_pois_full.json"
CAMPUS_PATH = RAW_DIR / "osm_compounds.json"

LON_MIN, LON_MAX = 121.4380, 121.4680
LAT_MIN, LAT_MAX = 31.2100, 31.2340

HARD_CALL_LIMIT_THIS_RUN = 260

NEW_TASKS = [
    {
        "group": "dining_restaurants_snacks",
        "types": "050100|050200|050300|050400",
        "nx": 5,
        "ny": 4,
        "max_pages": 4,
    },
    {
        "group": "cafes_bakeries_drinks",
        "types": "050500|050600|050700|050800|050900",
        "nx": 4,
        "ny": 4,
        "max_pages": 4,
    },
    {
        "group": "street_retail_supermarket_convenience",
        "types": "060200|060201|060202|060300|060400|060600|060700|060800|061100|061200",
        "nx": 4,
        "ny": 4,
        "max_pages": 4,
    },
    {
        "group": "pharmacy_bank_atm_transit",
        "types": "090600|090601|160100|160300|150500|150700",
        "nx": 4,
        "ny": 3,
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
    return [(lons[i], lats[j], lons[i + 1], lats[j + 1]) for i in range(nx) for j in range(ny)]


def fetch_amap_expansion():
    key = load_key()
    if not key:
        raise RuntimeError("AMAP_API_KEY missing")

    store = json.loads(CACHE_PATH.read_text(encoding="utf-8")) if CACHE_PATH.exists() else {
        "completed_queries": [], "api_calls_used": 0, "pois_by_id": {}
    }
    completed = set(store.get("completed_queries", []))
    pois_by_id: Dict[str, dict] = store.get("pois_by_id", {})
    calls_this_run = 0

    for task in NEW_TASKS:
        grp = task["group"]
        tiles = make_tiles(task["nx"], task["ny"])
        grp_added = 0
        for t_idx, (w_lon0, w_lat0, w_lon1, w_lat1) in enumerate(tiles):
            q_id = f"{grp}_tile{t_idx}_{task['nx']}x{task['ny']}"
            if q_id in completed:
                continue
            if calls_this_run >= HARD_CALL_LIMIT_THIS_RUN:
                break

            g_lon0, g_lat1 = wgs84_to_gcj02(w_lon0, w_lat1)
            g_lon1, g_lat0 = wgs84_to_gcj02(w_lon1, w_lat0)
            poly_str = f"{g_lon0:.6f},{g_lat1:.6f}|{g_lon1:.6f},{g_lat0:.6f}"

            tile_ok = False
            for page in range(1, task["max_pages"] + 1):
                if calls_this_run >= HARD_CALL_LIMIT_THIS_RUN:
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
                    print(f"[{grp} t{t_idx} p{page}] Error: {type(exc).__name__}")
                    break

                calls_this_run += 1
                store["api_calls_used"] = store.get("api_calls_used", 0) + 1
                if res.get("status") != "1":
                    print(f"[{grp}] API status!=1: {res.get('info')}")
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
                time.sleep(0.21)
                if len(pois) < 25:
                    break

            if tile_ok:
                completed.add(q_id)
                store["completed_queries"] = sorted(completed)
                store["pois_by_id"] = pois_by_id
                CACHE_PATH.write_text(json.dumps(store, ensure_ascii=False, indent=2), encoding="utf-8")

        print(f"[{grp}] Added {grp_added} new POIs | Calls this run: {calls_this_run}")

    print(f"Total unique Amap POIs now cached: {len(pois_by_id)} | Total calls ever: {store['api_calls_used']}/5000")


def fetch_osm_compounds():
    if CAMPUS_PATH.exists() and CAMPUS_PATH.stat().st_size > 5_000:
        print(f"[SKIP] {CAMPUS_PATH.name} already exists")
        return

    bbox = f"{LAT_MIN},{LON_MIN},{LAT_MAX},{LON_MAX}"
    query = f"""
[out:json][timeout:45];
(
  way["amenity"~"school|university|college|kindergarten|hospital|clinic|theatre|arts_centre|library|police|townhall|research_institute|courthouse"]({bbox});
  relation["amenity"~"school|university|college|kindergarten|hospital|clinic|theatre|arts_centre|library|police|townhall|research_institute|courthouse"]({bbox});
  way["landuse"~"education|institutional|commercial|retail|religious|hospital"]({bbox});
  relation["landuse"~"education|institutional|commercial|retail|religious|hospital"]({bbox});
  way["tourism"~"museum|gallery|hotel"]({bbox});
);
out geom;
"""
    payload = urllib.parse.urlencode({"data": query}).encode("utf-8")
    for mirror in [
        "https://maps.mail.ru/osm/tools/overpass/api/interpreter",
        "https://overpass-api.de/api/interpreter",
        "https://overpass.kumi.systems/api/interpreter",
    ]:
        try:
            req = urllib.request.Request(mirror, data=payload, headers={"User-Agent": "ShanghaiSpatialAnalysis/1.0"})
            with urllib.request.urlopen(req, timeout=40) as r:
                obj = json.loads(r.read().decode("utf-8"))
            CAMPUS_PATH.write_text(json.dumps(obj, ensure_ascii=False), encoding="utf-8")
            print(f"[OSM Compounds] Saved {len(obj.get('elements', []))} compound polygons via {mirror}")
            return
        except Exception as e:
            print(f"[OSM Compounds] Mirror {mirror} failed: {e}")


if __name__ == "__main__":
    fetch_osm_compounds()
    fetch_amap_expansion()
