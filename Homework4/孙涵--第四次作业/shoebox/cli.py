from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import uuid


def main():
    parser = argparse.ArgumentParser(description="Shoebox reconstruction workbench")
    commands = parser.add_subparsers(dest="command", required=True)
    serve = commands.add_parser("serve")
    serve.add_argument("--host", default="127.0.0.1")
    serve.add_argument("--port", type=int, default=int(os.environ.get("SHOEBOX_PORT", "7860")))
    reconstruct = commands.add_parser("reconstruct")
    reconstruct.add_argument("images", nargs="*")
    reconstruct.add_argument("--example", action="store_true")
    reconstruct.add_argument("--no-rembg", action="store_true")
    reconstruct.add_argument("--output", type=Path)
    args = parser.parse_args()
    if args.command == "serve":
        import uvicorn
        uvicorn.run("shoebox.server:app", host=args.host, port=args.port, workers=1)
        return
    from .config import DATA, EXAMPLE, OUTPUTS, prepare_dirs
    from .engine import ReconstructionEngine
    prepare_dirs()
    paths = sorted(EXAMPLE.glob("*.png")) if args.example else [Path(p) for p in args.images]
    if not 2 <= len(paths) <= 8:
        parser.error("Supply 2–8 photographs, or --example after fetching assets")
    directory = args.output or OUTPUTS / uuid.uuid4().hex
    directory.mkdir(parents=True, exist_ok=True)
    report = ReconstructionEngine().reconstruct(paths, directory, not args.no_rembg,
        lambda stage, percent, message: print(f"{percent:3}% {stage}: {message}", flush=True),
        "official_sample" if args.example else "user_upload")
    state = {"id": directory.name, "status": "complete", "stage": "complete", "progress": 100,
             "message": "重建完成", "input_count": len(paths), "provenance": report["provenance"], "report": report,
             "subject": "single_shoe", "display_name": "示例鞋款" if args.example else "未命名鞋款", "created_at": __import__("time").time()}
    (directory / "job.json").write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
    if args.example and directory.parent.resolve() == OUTPUTS.resolve():
        (DATA / "shoebox-demo.json").write_text(json.dumps({"job_id": directory.name}))
    print(json.dumps({"output": str(directory), "report": report}, ensure_ascii=False, indent=2), flush=True)


if __name__ == "__main__":
    main()
