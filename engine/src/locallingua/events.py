"""Progress and log events.

In JSON Lines mode (used by the SwiftUI app) every event is one JSON object per
line on stdout. Otherwise events are printed as human-readable lines on stderr.
Spec 5: never put source or translated text into events or logs.
"""

from __future__ import annotations

import json
import sys
import time
from typing import Any

_jsonl = False


def set_jsonl(enabled: bool) -> None:
    global _jsonl
    _jsonl = enabled


def emit(event: str, **fields: Any) -> None:
    if _jsonl:
        rec = {"event": event, "ts": time.time(), **fields}
        sys.stdout.write(json.dumps(rec, ensure_ascii=False) + "\n")
        sys.stdout.flush()
        return
    if event == "progress":
        job = fields.get("job_id", "")
        stage = fields.get("stage", "")
        done, total = fields.get("done"), fields.get("total")
        frac = f"{done}/{total}" if total else ""
        print(f"[{job}] {stage} {frac}", file=sys.stderr, flush=True)
    else:
        level = fields.pop("level", None)
        msg = fields.pop("message", "")
        prefix = f"{level.upper()}: " if level and level != "info" else ""
        extra = " ".join(f"{k}={v}" for k, v in fields.items())
        print(f"{prefix}{event} {msg} {extra}".rstrip(), file=sys.stderr, flush=True)


def log(message: str, level: str = "info", **fields: Any) -> None:
    emit("log", level=level, message=message, **fields)
