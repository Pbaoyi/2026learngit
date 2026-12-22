"""Data types and file operations shared by the CityDNA scripts."""
from pathlib import Path
import hashlib
import json
import sys


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
BANDS = ("water", "veg", "dem", "streets", "truecolor")
DNA = ("ndvi", "water_pct", "water_lsi", "built_pct", "slope_deg", "grid_order", "road_density", "dead_end_pct")

def read_json(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))

def save_json(path, data):
    path.parent.mkdir(exist_ok=True, parents=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, allow_nan=False, indent=2)+"\n", encoding="utf8")
    tmp.replace(path)

def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

def check_image(path, fmt):
    from PIL import Image
    with Image.open(path) as im:
        im.verify()
    with Image.open(path) as im:
        im.load()
        if im.format != fmt:
            raise ValueError(f"wrong format for {path.name}")
        if fmt == "PNG":
            if im.size != (512,512) or im.mode != "RGBA" or im.getpixel((0,0))[3] or not im.getpixel((256,256))[3]:
                raise ValueError(f"incorrect disc {path.name}")
            if max(b-a for a,b in im.convert("RGB").crop((120,120,392,392)).getextrema()) < 2:
                raise ValueError(f"blank disc {path.name}")
