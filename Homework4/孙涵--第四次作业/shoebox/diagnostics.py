"""Small CPU-only crash checkpoints; this module never imports a GPU runtime."""
from __future__ import annotations

from datetime import datetime, timezone
import json
import os
from pathlib import Path
import time


class StageRecorder:
    def __init__(self, path):
        self.path = Path(path)

    def __call__(self, event, **details):
        record = {"event": event, "time_epoch": time.time(),
                  "time_utc": datetime.now(timezone.utc).isoformat(), "pid": os.getpid(), **details}
        # Persist the checkpoint before entering the next potentially failing operation.
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("a", encoding="utf-8") as output:
            output.write(json.dumps(record, ensure_ascii=False) + "\n")
            output.flush()
            os.fsync(output.fileno())
