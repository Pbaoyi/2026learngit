"""Foreground matting for a single shoe. Reuse the CPU session between jobs."""
import os
import time

from .config import DATA, setting

_rembg_session = None
_rembg_session_key = None


def segment_foreground(image):
    global _rembg_session, _rembg_session_key
    started = time.perf_counter()
    choice = setting("SEGMENTER", "auto")
    if choice not in {"auto", "u2netp", "isnet-general-use"}:
        raise ValueError("SHOEBOX_SEGMENTER must be auto, u2netp or isnet-general-use")
    model_name = "u2netp" if choice == "auto" else choice
    os.environ.setdefault("U2NET_HOME", str(DATA / "checkpoints/rembg"))
    import rembg
    if _rembg_session is None or _rembg_session_key != model_name:
        _rembg_session = rembg.new_session(model_name, providers=["CPUExecutionProvider"])
        _rembg_session_key = model_name
    result = rembg.remove(image, session=_rembg_session)
    return result, {"method": model_name, "seconds": round(time.perf_counter() - started, 4)}
