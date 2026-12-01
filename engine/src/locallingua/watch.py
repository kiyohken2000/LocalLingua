"""Folder watch mode (spec 4.3).

Polls the inbox, waits until a file stops changing (size and mtime stable for
``stable_seconds``), ignores temporary files, moves it to ``inbox/_processed/``
and enqueues a job. Content hashes are recorded so that a file placed again (or
one that cannot be moved) is never processed twice. The outbox must not be the
inbox or inside it (loop prevention).
"""

from __future__ import annotations

import hashlib
import shutil
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from . import events
from .manifest import sha256_file
from .naming import unique_path

PROCESSED_DIR = "_processed"
TEMP_SUFFIXES = {".tmp", ".temp", ".part", ".partial", ".crdownload", ".download", ".gdoc", ".lock"}


class WatchConfigError(ValueError):
    pass


def validate_folders(inbox: Path, outbox: Path) -> None:
    if not str(inbox) or not str(outbox):
        raise WatchConfigError("inbox and outbox must both be set")
    i, o = inbox.expanduser().resolve(), outbox.expanduser().resolve()
    if i == o:
        raise WatchConfigError("the output folder must not be the same as the input folder")
    if i in o.parents:
        raise WatchConfigError("the output folder must not be inside the input folder")
    if not i.is_dir():
        raise WatchConfigError("the input folder does not exist")


def is_ignored(path: Path) -> bool:
    name = path.name
    return (name.startswith(".") or name.startswith("~$") or name.startswith("~")
            or path.suffix.lower() in TEMP_SUFFIXES or name.endswith("~"))


def job_for(path: Path, cfg: dict[str, Any]) -> tuple[str, dict[str, Any]] | None:
    """(kind, params) for a file according to watch.defaults, or None if unhandled."""
    w = cfg["watch"]
    spec = w["defaults"].get(path.suffix.lower())
    if not spec:
        return None
    params: dict[str, Any] = {"src": w.get("src", "ja"), "tgt": w.get("tgt", "en"), "engine": "auto",
                              "language": w.get("src", "auto"), "source": "watch"}
    if spec.startswith("pipeline:"):
        params["preset"] = spec.split(":", 1)[1]
        return "pipeline", params
    if spec == "tts":
        params["lang"] = w.get("src", "ja")
    return spec, params


@dataclass
class _Seen:
    size: int
    mtime: float
    since: float
    failures: int = 0


@dataclass
class Watcher:
    inbox: Path
    outbox: Path
    cfg: dict[str, Any]
    enqueue: Callable[[Path, str, dict[str, Any], Path], str]  # (file, kind, params, out_dir) -> job id
    is_processed: Callable[[str], bool]
    mark_processed: Callable[[str, str, str, str | None], None]
    seen: dict[Path, _Seen] = field(default_factory=dict)
    # files left in the inbox after being handled (could not be moved): (size, mtime)
    handled: dict[Path, tuple[int, float]] = field(default_factory=dict)

    def __post_init__(self) -> None:
        self.inbox = self.inbox.expanduser().resolve()
        self.outbox = self.outbox.expanduser().resolve()
        validate_folders(self.inbox, self.outbox)

    def poll(self, now: float | None = None) -> list[str]:
        """One scan; returns the ids of jobs enqueued."""
        now = time.time() if now is None else now
        stable = float(self.cfg["watch"].get("stable_seconds", 10))
        retries = int(self.cfg["watch"].get("read_retries", 3))
        enqueued: list[str] = []
        present = set()
        for path in sorted(self.inbox.iterdir()):
            if path.is_dir() or is_ignored(path):
                continue
            present.add(path)
            try:
                st = path.stat()
            except OSError:
                continue
            if self.handled.get(path) == (st.st_size, st.st_mtime):
                continue
            s = self.seen.get(path)
            if s is None or s.size != st.st_size or s.mtime != st.st_mtime:
                self.seen[path] = _Seen(st.st_size, st.st_mtime, now, s.failures if s else 0)
                continue
            if now - s.since < stable or st.st_size == 0:
                continue
            try:
                job_id = self._ingest(path)
            except OSError as e:
                s.failures += 1
                events.log(f"cannot read file from inbox ({e.__class__.__name__}); will retry", level="warning",
                           file=path.name, attempt=s.failures)
                if s.failures >= retries:
                    events.log("giving up on file after retries", level="error", file=path.name)
                    self.seen.pop(path, None)
                    self.mark_processed(f"unreadable:{path.name}:{st.st_size}:{st.st_mtime}", path.name,
                                        str(path), None)
                continue
            self.seen.pop(path, None)
            if path.exists():
                self.handled[path] = (st.st_size, st.st_mtime)
            if job_id:
                enqueued.append(job_id)
        for gone in set(self.seen) - present:
            self.seen.pop(gone, None)
        for gone in set(self.handled) - present:
            self.handled.pop(gone, None)
        return enqueued

    def _ingest(self, path: Path) -> str | None:
        digest = sha256_file(path)  # also proves the file is readable (Drive streaming mode)
        if self.is_processed(digest):
            events.log("file already processed; skipped", file=path.name)
            self._move_processed(path)
            return None
        spec = job_for(path, self.cfg)
        if spec is None:
            events.log("no default job for this file type; skipped", file=path.name)
            self.mark_processed(digest, path.name, str(path), None)
            return None
        target = self._move_processed(path) or path
        kind, params = spec
        job_id = self.enqueue(target, kind, params, self.outbox)
        self.mark_processed(digest, path.name, str(target), job_id)
        events.emit("watch_ingested", file=path.name, job_id=job_id, kind=kind)
        return job_id

    def _move_processed(self, path: Path) -> Path | None:
        dest_dir = self.inbox / PROCESSED_DIR
        try:
            dest_dir.mkdir(exist_ok=True)
            dest = unique_path(dest_dir / path.name)
            shutil.move(str(path), str(dest))
            return dest
        except OSError as e:
            events.log(f"could not move file to {PROCESSED_DIR} ({e.__class__.__name__}); tracked by hash instead",
                       level="warning", file=path.name)
            return None
