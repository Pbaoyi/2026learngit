# -*- coding: utf-8 -*-
"""
Fetch & cache label-free 2x Retina Amap base layers (z=17, scl=2 -> 512x512 px/tile, ~0.51 m/px)
across the study area + outer buffer:
  - ltype=8 : Pure Amap 2D building footprints & internal tower/podium borders
  - ltype=2 : Pure Amap road network ribbons (for TPS + Medial-Axis road registration)
  - ltype=1 : Pure Amap landuse polygons (blue school/hospital campuses & green parks)
Uses public Amap web map tiles (consumes 0 Web Service API quota).
"""
from __future__ import annotations

import json
import math
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
import urllib.request

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from core.coord_transform import wgs84_to_gcj02

OUT_DIR = ROOT / "data" / "raw" / "amap_clean_tiles"
OUT_DIR.mkdir(parents=True, exist_ok=True)

Z = 17
N = 2 ** Z

# Study area [121.4385..121.4675, 31.2105..31.2335] + ~150m outer buffer
WGS_LON_MIN, WGS_LAT_MIN = 121.4370, 31.2092
WGS_LON_MAX, WGS_LAT_MAX = 121.4690, 31.2348


def lonlat_to_tile_xy(lon: float, lat: float):
    tx = int((lon + 180.0) / 360.0 * N)
    lr = math.radians(lat)
    ty = int((1.0 - math.log(math.tan(lr) + 1.0 / math.cos(lr)) / math.pi) / 2.0 * N)
    return tx, ty


def fetch_one(task):
    lt, tx, ty = task
    p = OUT_DIR / f"lt{lt}_{Z}_{tx}_{ty}.png"
    if p.exists() and p.stat().st_size > 200:
        return True
    host_id = ((tx + ty) % 4) + 1
    url = (
        f"https://webrd0{host_id}.is.autonavi.com/appmaptile"
        f"?lang=zh_cn&size=1&scale=1&style=8&scl=2&ltype={lt}&x={tx}&y={ty}&z={Z}"
    )
    for _ in range(3):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(req, timeout=10) as r:
                data = r.read()
            if len(data) > 200:
                p.write_bytes(data)
                return True
        except Exception:
            pass
    return False


def main():
    glon_min, glat_min = wgs84_to_gcj02(WGS_LON_MIN, WGS_LAT_MIN)
    glon_max, glat_max = wgs84_to_gcj02(WGS_LON_MAX, WGS_LAT_MAX)
    tx0, ty1 = lonlat_to_tile_xy(glon_min, glat_min)
    tx1, ty0 = lonlat_to_tile_xy(glon_max, glat_max)

    meta = {
        "z": Z,
        "tile_px": 512,
        "tx_min": tx0,
        "tx_max": tx1,
        "ty_min": ty0,
        "ty_max": ty1,
        "cols": tx1 - tx0 + 1,
        "rows": ty1 - ty0 + 1,
        "layers": [1, 2, 8],
    }
    (OUT_DIR / "meta.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")

    tasks = [
        (lt, tx, ty)
        for lt in (8, 2, 1)
        for ty in range(ty0, ty1 + 1)
        for tx in range(tx0, tx1 + 1)
    ]
    print(f"Fetching {len(tasks)} clean 2x tiles ({meta['cols']}x{meta['rows']} x 3 layers)...")
    ok = 0
    with ThreadPoolExecutor(max_workers=10) as ex:
        futs = [ex.submit(fetch_one, t) for t in tasks]
        for f in as_completed(futs):
            if f.result():
                ok += 1
    print(f"Done: {ok}/{len(tasks)} tiles cached in {OUT_DIR}")


if __name__ == "__main__":
    main()
