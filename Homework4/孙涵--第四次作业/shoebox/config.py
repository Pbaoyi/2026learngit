from pathlib import Path
import os

ROOT = Path(__file__).resolve().parents[1]


def setting(name, default=None):
    """Read settings from this application's environment namespace."""
    return os.environ.get("SHOEBOX_" + name, default)


DATA = Path(setting("DATA_DIR", ROOT / "data")).expanduser().resolve()
OUTPUTS = DATA / "outputs"
CHECKPOINT = DATA / "checkpoints/freesplatter-object.safetensors"
EXAMPLE = Path(setting("EXAMPLE_DIR", DATA / "examples/shoe-demo")).expanduser().resolve()
UPSTREAM = Path(setting("FREESPLATTER_DIR", ROOT / "third_party/FreeSplatter")).expanduser().resolve()
STATIC = Path(__file__).resolve().parent / "static"
MAX_VIEWS = 8
MAX_IMAGE_BYTES = 20 * 1024 * 1024


def prepare_dirs():
    OUTPUTS.mkdir(parents=True, exist_ok=True)
