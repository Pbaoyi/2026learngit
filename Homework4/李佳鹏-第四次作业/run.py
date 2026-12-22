"""Validate the submitted assets and launch the local CityDNA site."""
import argparse
import hashlib
import json
import socket
import threading
import time
import webbrowser

import uvicorn

from backend.main import ASSETS, BANDS, CITIES, ROOT, app, health, tile_bytes


def verify():
    checks = json.loads((ROOT / "data/checksums.json").read_text(encoding="utf-8"))
    for name, digest in checks.items():
        if hashlib.sha256((ROOT / name).read_bytes()).hexdigest() != digest:
            raise ValueError(f"文件与提交结果不符，请还原 {name}")
    required = [ROOT / "assets" / file for file in ASSETS]
    required += [ROOT / "web" / file for file in (
        "index.html", "mark.svg", "app.js", "app.css", "charts.js", "charts.css", "atlas.js", "atlas.css"
    )]
    required.append(ROOT / "backend/docs.html")
    for path in required:
        if not path.is_file() or not path.stat().st_size:
            raise FileNotFoundError(path)
    for cid, city in CITIES.items():
        meta = json.loads((ROOT / "tiles" / cid / "meta.json").read_text(encoding="utf-8"))
        if any(city.get(k) != v for k, v in meta.items()):
            raise ValueError(f"片区数据与统计文件不一致 {cid}")
        for band in BANDS:
            tile_bytes(cid, band)
    print(f"已校验 {health()['cities']} 城、{len(CITIES)} 个片区、{len(CITIES)*len(BANDS)} 张切片。", flush=True)


def open_when_ready(server, url):
    for _ in range(200):
        if server.started:
            webbrowser.open(url)
            return
        time.sleep(0.05)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check-only", action="store_true", help="仅检查数据与网页资源")
    parser.add_argument("--no-browser", action="store_true", help="不自动打开浏览器")
    args = parser.parse_args()
    verify()
    if args.check_only:
        return
    with socket.socket() as sock:
        try:
            sock.bind(("127.0.0.1", 8000))
        except OSError:
            sock.bind(("127.0.0.1", 0))
        url = f"http://127.0.0.1:{sock.getsockname()[1]}/"
        server = uvicorn.Server(uvicorn.Config(app, access_log=False))
        print(f"CityDNA  {url}  按 Ctrl+C 停止服务。", flush=True)
        if not args.no_browser:
            threading.Thread(target=open_when_ready, args=(server, url), daemon=True).start()
        server.run(sockets=[sock])


if __name__ == "__main__":
    main()
