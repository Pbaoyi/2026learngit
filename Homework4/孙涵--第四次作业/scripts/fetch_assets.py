"""Fetch the reconstruction model, three shoe samples and web libraries.

Weights and npm archives are checked against their publishers' content hashes.
No model training, account tokens, or generated views are involved.
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import io
import json
import os
from pathlib import Path
import tarfile
import time
from urllib.request import ProxyHandler, Request, build_opener

ROOT = Path(__file__).resolve().parents[1]
DATA = Path(os.environ.get("SHOEBOX_DATA_DIR", ROOT / "data")).expanduser()
PROXY = os.environ.get("SHOEBOX_PROXY")
WEIGHT_HASH = "2be98cc80e64dfc0bc2d20773c02565daf66ff6e77ea6995185a02a61218ac61"


def opener(url: str):
    proxies = {"http": PROXY, "https": PROXY} if PROXY else None
    return build_opener(ProxyHandler(proxies))


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for block in iter(lambda: source.read(4 * 1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def download(url: str, path: Path, expected: str | None = None) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists() and (not expected or sha256(path) == expected):
        print("CACHED", path.name, flush=True)
        return
    partial = path.with_suffix(path.suffix + ".part")
    for attempt in range(4):
        try:
            offset = partial.stat().st_size if partial.exists() else 0
            headers = {"User-Agent": "Shoebox/0.1 (research prototype)"}
            if offset:
                headers["Range"] = f"bytes={offset}-"
            with opener(url).open(Request(url, headers=headers), timeout=60) as response:
                append = response.status == 206 and offset > 0
                count = offset if append else 0
                last = time.monotonic()
                with partial.open("ab" if append else "wb") as target:
                    for block in iter(lambda: response.read(1024 * 1024), b""):
                        target.write(block)
                        count += len(block)
                        if time.monotonic() - last >= 10:
                            print("DOWNLOAD_MB", path.name, round(count / 1024**2, 1), flush=True)
                            last = time.monotonic()
            if expected and sha256(partial) != expected:
                raise ValueError("Publisher checksum does not match: " + path.name)
            partial.replace(path)
            print("VERIFIED" if expected else "DOWNLOADED", path.name, path.stat().st_size, flush=True)
            return
        except Exception as exc:
            print("DOWNLOAD_RETRY", path.name, attempt + 1, type(exc).__name__, flush=True)
            if isinstance(exc, ValueError):
                partial.unlink(missing_ok=True)
            if attempt == 3:
                raise
            time.sleep(2 ** (attempt + 1))


def npm_file(package: str, version: str, member: str, target: Path) -> None:
    url = f"https://registry.npmjs.org/{package}/{version}"
    with opener(url).open(url, timeout=30) as response:
        meta = json.load(response)
    archive_url = meta["dist"]["tarball"]
    with opener(archive_url).open(archive_url, timeout=60) as response:
        archive = response.read()
    actual = "sha512-" + base64.b64encode(hashlib.sha512(archive).digest()).decode()
    if actual != meta["dist"]["integrity"]:
        raise ValueError("npm package integrity failed: " + package)
    with tarfile.open(fileobj=io.BytesIO(archive), mode="r:gz") as bundle:
        source = bundle.extractfile("package/" + member)
        if source is None:
            raise ValueError("Missing npm member: " + member)
        target.parent.mkdir(parents=True, exist_ok=True)
        content = source.read()
        if package == "@mkkellogg/gaussian-splats-3d":
            content = patch_viewer_disposal(content)
        if hashlib.sha256(content).hexdigest() != VENDOR_HASHES[package]:
            raise ValueError("Unexpected viewer content: " + package)
        target.write_bytes(content)
        for license_name in ["LICENSE", "LICENSE.md", "LICENSE.txt"]:
            try:
                license_file = bundle.extractfile("package/" + license_name)
                if license_file:
                    target.with_suffix(".LICENSE.txt").write_bytes(license_file.read())
                    break
            except KeyError:
                pass
    print("VENDOR_VERIFIED", package, version, flush=True)


def patch_viewer_disposal(content: bytes) -> bytes:
    """The pinned viewer otherwise removes a caller-owned nested DOM root."""
    source = content.decode("utf-8")
    marker = "        this.usingExternalRenderer = (this.dropInMode || this.renderer) ? true : false;"
    old = "            if (!this.usingExternalRenderer) {\n                document.body.removeChild(this.rootElement);"
    if source.count(marker) != 1 or source.count(old) != 1:
        raise ValueError("Pinned viewer disposal patch no longer matches")
    source = source.replace(marker, marker + "\n        this.ownsRootElement = !this.rootElement && !this.usingExternalRenderer;")
    source = source.replace(old, "            if (this.ownsRootElement) {\n                document.body.removeChild(this.rootElement);")
    return ("// Shoebox modification (2026-12-09): dispose only viewer-owned root elements.\n" + source).encode("utf-8")


VENDOR_HASHES = {
    "@mkkellogg/gaussian-splats-3d": "74c430d1c7aa15ecb745d56a9fd2d31ebaa8b8b58dd4131ee2713d06bc9de72e",
    "three": "76dea8151bc9352aef3528b4262e249b2604f62543828328db978d060d61a495",
}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    only = parser.add_mutually_exclusive_group()
    for asset in ("vendor", "weights", "samples"):
        only.add_argument(f"--{asset}-only", dest="only", action="store_const", const=asset)
    args = parser.parse_args()
    if args.only in (None, "vendor"):
        folder = ROOT / "shoebox/static/vendor"
        npm_file("@mkkellogg/gaussian-splats-3d", "0.4.7", "build/gaussian-splats-3d.module.js",
                 folder / "gaussian-splats-3d.module.js")
        npm_file("three", "0.160.0", "build/three.module.js", folder / "three.module.js")
    if args.only in (None, "weights"):
        download("https://huggingface.co/TencentARC/FreeSplatter/resolve/main/freesplatter-object.safetensors?download=true",
                 DATA / "checkpoints/freesplatter-object.safetensors", WEIGHT_HASH)
    if args.only in (None, "samples"):
        from fetch_shoe_samples import main as fetch_shoes
        fetch_shoes()
    print("ASSETS_READY", flush=True)


if __name__ == "__main__":
    main()
