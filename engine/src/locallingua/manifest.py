"""Job manifest (spec 3.5).

Contains no full paths and no source/translated text.
"""

from __future__ import annotations

import hashlib
import json
import time
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

from . import __version__


def now_iso() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


@dataclass
class Step:
    name: str
    engine: str = ""
    model: dict[str, Any] = field(default_factory=dict)
    languages: dict[str, str] = field(default_factory=dict)
    options: dict[str, Any] = field(default_factory=dict)
    started_at: str = ""
    finished_at: str = ""
    duration_s: float | None = None
    _t0: float = 0.0

    def start(self) -> "Step":
        self.started_at = now_iso()
        self._t0 = time.monotonic()
        return self

    def finish(self) -> None:
        self.finished_at = now_iso()
        self.duration_s = round(time.monotonic() - self._t0, 2)

    def to_dict(self) -> dict[str, Any]:
        d = {
            "name": self.name,
            "engine": self.engine,
            "model": self.model,
            "languages": self.languages,
            "options": self.options,
            "started_at": self.started_at,
            "finished_at": self.finished_at or None,
            "duration_s": self.duration_s,
        }
        return d


@dataclass
class Manifest:
    job_id: str
    job_type: str
    source_file: str  # file name only
    preset: str | None = None
    steps: list[Step] = field(default_factory=list)
    glossary: dict[str, str] | None = None
    outputs: list[str] = field(default_factory=list)
    warnings: dict[str, Any] = field(default_factory=dict)
    result: str = "running"
    error: str | None = None

    def add_step(self, name: str) -> Step:
        s = Step(name).start()
        self.steps.append(s)
        return s

    def set_glossary(self, path: Path) -> None:
        self.glossary = {"file": path.name, "sha256": sha256_file(path)}

    def add_output(self, path: Path) -> None:
        if path.name not in self.outputs:
            self.outputs.append(path.name)

    def count(self, key: str, n: int = 1) -> None:
        self.warnings[key] = self.warnings.get(key, 0) + n

    def to_dict(self) -> dict[str, Any]:
        return {
            "app": "LocalLingua",
            "app_version": __version__,
            "job_id": self.job_id,
            "job_type": self.job_type,
            "preset": self.preset,
            "steps_overview": [s.name for s in self.steps],
            "source_file": Path(self.source_file).name,
            "steps": [s.to_dict() for s in self.steps],
            "glossary": self.glossary,
            "outputs": self.outputs,
            "warnings": self.warnings,
            "result": self.result,
            "error": self.error,
        }

    def write(self, out_path: Path, work_dir: Path) -> None:
        data = json.dumps(self.to_dict(), ensure_ascii=False, indent=2) + "\n"
        work_dir.mkdir(parents=True, exist_ok=True)
        (work_dir / "manifest.json").write_text(data, encoding="utf-8")
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(data, encoding="utf-8")
