"""Fetch three small official GSO shoe assets and their synthetic preview views."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import shutil
import sys
from urllib.request import ProxyHandler, Request, build_opener
import zipfile

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from shoebox.config import DATA, EXAMPLE, setting

MODELS = ["11pro_SL_TRX_FG", "Reebok_ZIGLITE_RUSH_AC", "adistar_boost_m"]


def fetch(url, target, limit):
    if target.is_file():
        return target.read_bytes()
    proxy = setting("PROXY")
    opener = build_opener(ProxyHandler({"http": proxy, "https": proxy} if proxy else None))
    with opener.open(Request(url, headers={"User-Agent": "Shoebox/0.2 research validation"}), timeout=45) as response:
        data = response.read(limit + 1)
    if len(data) > limit:
        raise ValueError("Shoe sample download exceeded its size limit")
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(data)
    return data


def main():
    root = DATA / "datasets/gso-shoes"
    for name in MODELS:
        directory = root / name
        directory.mkdir(parents=True, exist_ok=True)
        model_url = f"https://fuel.gazebosim.org/1.0/GoogleResearch/models/{name}"
        metadata = json.loads(fetch(model_url, directory / "fuel.json", 1024**2))
        if metadata.get("owner") != "GoogleResearch" or metadata.get("private") or "Shoe" not in metadata.get("categories", []):
            raise ValueError("Unexpected source model metadata")
        version = metadata["version"]
        url = f"{model_url}/{version}/{name}.zip"
        archive_path = directory / (name + ".zip")
        raw = fetch(url, archive_path, 30 * 1024**2)
        with zipfile.ZipFile(archive_path) as archive:
            if sum(item.file_size for item in archive.infolist()) > 100 * 1024**2:
                raise ValueError("Shoe archive is unexpectedly large")
            for item in archive.infolist():
                destination = (directory / item.filename).resolve()
                if not destination.is_relative_to(directory.resolve()) or item.file_size > 30 * 1024**2:
                    raise ValueError("Unsafe or oversized source member")
            if archive.testzip() is not None:
                raise ValueError("Source ZIP failed CRC verification")
            # Only plain preview JPEGs are needed for the demo. Never unpack
            # arbitrary archive members into the data directory.
            thumbnails = directory / "thumbnails"
            thumbnails.mkdir(exist_ok=True)
            views = []
            for item in archive.infolist():
                member = Path(item.filename)
                if member.parent != Path("thumbnails") or member.suffix.lower() != ".jpg":
                    continue
                target = thumbnails / member.name
                if target.is_symlink() or target in views:
                    raise ValueError("Unsafe or duplicate preview file")
                target.write_bytes(archive.read(item))
                views.append(target)
            views.sort()
        if len(views) < 4:
            raise ValueError("Expected four or more preview renderings")
        source = {"name": name, "owner": "GoogleResearch", "source_url": url, "version": version,
                  "license": metadata["license_name"], "license_url": metadata["license_url"],
                  "archive_sha256": hashlib.sha256(raw).hexdigest(), "views": [path.name for path in views],
                  "image_kind": "synthetic preview rendering of a real scanned shoe", "camera_parameters_available": False,
                  "purpose": "Qualitative reconstruction baseline; not real-photo validation or training"}
        (directory / "source.json").write_text(json.dumps(source, indent=2), encoding="utf-8")
        print("SHOE_SAMPLE_READY", name, len(views), flush=True)
    example = root / "adistar_boost_m"
    EXAMPLE.mkdir(parents=True, exist_ok=True)
    for index, path in enumerate(sorted((example / "thumbnails").glob("*.jpg"))[:4]):
        with Image.open(path) as image:
            image.convert("RGB").save(EXAMPLE / f"{index + 1:02d}.png")
    shutil.copy2(example / "source.json", EXAMPLE / "source.json")
    print("SHOEBOX_DEMO_READY", EXAMPLE, flush=True)


if __name__ == "__main__":
    main()
