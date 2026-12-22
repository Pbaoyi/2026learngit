# -*- coding: utf-8 -*-
"""
Step 1: Fetch complete OpenStreetMap multi-layer spatial data for
Shanghai Jing'an Temple - JuFuChang - Hengfu / Middle Huaihai Road study area.

Core study bbox : 31.212°N - 31.232°N, 121.440°E - 121.466°E (~2.48 km x 2.22 km)
Fetch bbox (+200m buffer to eliminate shadow & KDE spatial boundary effects):
                  31.210°N - 31.234°N, 121.438°E - 121.468°E
"""
import json
import os
import time
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RAW_DIR = ROOT / "data" / "raw"
RAW_DIR.mkdir(parents=True, exist_ok=True)

FETCH_BBOX = "31.210,121.438,31.234,121.468"

MIRRORS = [
    "https://maps.mail.ru/osm/tools/overpass/api/interpreter",
    "https://overpass.kumi.systems/api/interpreter",
    "https://overpass.private.coffee/api/interpreter",
    "https://overpass-api.de/api/interpreter",
]

QUERIES = {
    "buildings": f"""
[out:json][timeout:60];
(
  way["building"]({FETCH_BBOX});
  relation["building"]({FETCH_BBOX});
  way["building:part"]({FETCH_BBOX});
);
out geom;
""",
    "highways": f"""
[out:json][timeout:60];
(
  way["highway"]({FETCH_BBOX});
);
out geom;
""",
    "pois_and_green": f"""
[out:json][timeout:60];
(
  node["amenity"]({FETCH_BBOX});
  way["amenity"]({FETCH_BBOX});
  node["shop"]({FETCH_BBOX});
  way["shop"]({FETCH_BBOX});
  node["tourism"]({FETCH_BBOX});
  node["railway"="subway_entrance"]({FETCH_BBOX});
  node["highway"="street_lamp"]({FETCH_BBOX});
  node["natural"="tree"]({FETCH_BBOX});
  way["natural"="tree_row"]({FETCH_BBOX});
  way["leisure"~"park|garden"]({FETCH_BBOX});
  relation["leisure"~"park|garden"]({FETCH_BBOX});
  way["landuse"~"grass|forest|recreation_ground|Commercial|retail"]({FETCH_BBOX});
  way["natural"="water"]({FETCH_BBOX});
);
out geom;
""",
}


def fetch_overpass(name: str, query: str) -> dict:
    out_path = RAW_DIR / f"osm_{name}.json"
    if out_path.exists() and out_path.stat().st_size > 10_000:
        print(f"[SKIP] {out_path.name} already exists ({out_path.stat().st_size / 1024:.1f} KB)")
        with open(out_path, "r", encoding="utf-8") as f:
            return json.load(f)

    payload = urllib.parse.urlencode({"data": query}).encode("utf-8")
    last_err = None
    for mirror in MIRRORS:
        try:
            print(f"[{name}] Fetching from {mirror} ...")
            t0 = time.time()
            req = urllib.request.Request(
                mirror,
                data=payload,
                headers={"User-Agent": "ShanghaiShadeSafeWalk/1.0 (SpatialAnalysisCourseProject)"},
            )
            with urllib.request.urlopen(req, timeout=55) as resp:
                raw = resp.read().decode("utf-8")
            obj = json.loads(raw)
            elems = obj.get("elements", [])
            if not elems:
                raise ValueError("Empty elements returned")
            with open(out_path, "w", encoding="utf-8") as f:
                json.dump(obj, f, ensure_ascii=False)
            print(f"[{name}] Saved {len(elems)} elements ({out_path.stat().st_size / 1024:.1f} KB) in {time.time() - t0:.1f}s")
            return obj
        except Exception as exc:
            last_err = exc
            print(f"[{name}] Mirror {mirror} failed: {exc}")
    raise RuntimeError(f"Failed to fetch {name}: {last_err}")


def main():
    summary = {}
    for name, q in QUERIES.items():
        data = fetch_overpass(name, q)
        summary[name] = len(data.get("elements", []))
    print("Fetch complete! Summary:", summary)


if __name__ == "__main__":
    main()
