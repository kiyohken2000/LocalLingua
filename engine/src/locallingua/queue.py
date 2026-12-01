"""Persistent job queue in SQLite (spec 4.2)."""

from __future__ import annotations

import json
import os
import sqlite3
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .manifest import now_iso

SCHEMA = """
CREATE TABLE IF NOT EXISTS jobs (
    seq INTEGER PRIMARY KEY AUTOINCREMENT,
    id TEXT UNIQUE NOT NULL,
    kind TEXT NOT NULL,
    input_path TEXT NOT NULL,
    output_dir TEXT NOT NULL,
    params TEXT NOT NULL,
    status TEXT NOT NULL,
    error TEXT,
    pid INTEGER,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS processed (
    sha256 TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    path TEXT NOT NULL,
    job_id TEXT,
    at TEXT NOT NULL
);
"""

# queued -> running -> done | failed | cancelled
# running -> interrupted (Ctrl-C / crash, picked up again by the next run)
# running -> paused (UI pause; back to queued on resume)
RUNNABLE = ("queued", "interrupted")


@dataclass
class Job:
    seq: int
    id: str
    kind: str
    input_path: str
    output_dir: str
    params: dict[str, Any]
    status: str
    error: str | None
    pid: int | None
    created_at: str
    updated_at: str


def _pid_alive(pid: int | None) -> bool:
    if not pid:
        return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


class Queue:
    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(str(path), timeout=30, isolation_level=None)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.executescript(SCHEMA)

    def close(self) -> None:
        self.conn.close()

    def _row(self, r: sqlite3.Row | None) -> Job | None:
        if r is None:
            return None
        d = dict(r)
        d["params"] = json.loads(d["params"])
        return Job(**d)

    def add(self, job_id: str, kind: str, input_path: Path, output_dir: Path, params: dict[str, Any]) -> Job:
        now = now_iso()
        self.conn.execute(
            "INSERT INTO jobs (id, kind, input_path, output_dir, params, status, created_at, updated_at)"
            " VALUES (?, ?, ?, ?, ?, 'queued', ?, ?)",
            (job_id, kind, str(input_path), str(output_dir), json.dumps(params, ensure_ascii=False), now, now),
        )
        return self.get(job_id)

    def get(self, job_id: str) -> Job | None:
        return self._row(self.conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone())

    def list(self, statuses: tuple[str, ...] | None = None) -> list[Job]:
        if statuses:
            q = f"SELECT * FROM jobs WHERE status IN ({','.join('?' * len(statuses))}) ORDER BY seq"
            rows = self.conn.execute(q, statuses).fetchall()
        else:
            rows = self.conn.execute("SELECT * FROM jobs ORDER BY seq").fetchall()
        return [self._row(r) for r in rows]

    def set_status(self, job_id: str, status: str, error: str | None = None) -> None:
        pid = os.getpid() if status == "running" else None
        self.conn.execute("UPDATE jobs SET status = ?, error = ?, pid = ?, updated_at = ? WHERE id = ?",
                          (status, error, pid, now_iso(), job_id))

    def update_params(self, job_id: str, params: dict[str, Any]) -> None:
        self.conn.execute("UPDATE jobs SET params = ?, updated_at = ? WHERE id = ?",
                          (json.dumps(params, ensure_ascii=False), now_iso(), job_id))

    def recover_stale(self) -> int:
        """Jobs left 'running' by a dead process become 'interrupted' (resumable)."""
        n = 0
        for j in self.list(("running",)):
            if not _pid_alive(j.pid) or j.pid == os.getpid():
                self.set_status(j.id, "interrupted")
                n += 1
        return n

    def claim_next(self) -> Job | None:
        """Atomically take the next runnable job."""
        self.conn.execute("BEGIN IMMEDIATE")
        try:
            r = self.conn.execute(
                f"SELECT * FROM jobs WHERE status IN ({','.join('?' * len(RUNNABLE))}) ORDER BY seq LIMIT 1",
                RUNNABLE,
            ).fetchone()
            if r is None:
                self.conn.execute("COMMIT")
                return None
            self.conn.execute("UPDATE jobs SET status = 'running', pid = ?, updated_at = ? WHERE id = ?",
                              (os.getpid(), now_iso(), r["id"]))
            self.conn.execute("COMMIT")
        except Exception:
            self.conn.execute("ROLLBACK")
            raise
        return self.get(r["id"])

    def status_of(self, job_id: str) -> str | None:
        r = self.conn.execute("SELECT status FROM jobs WHERE id = ?", (job_id,)).fetchone()
        return r["status"] if r else None

    def remove(self, job_id: str) -> None:
        self.conn.execute("DELETE FROM jobs WHERE id = ?", (job_id,))

    def clear_finished(self) -> int:
        cur = self.conn.execute("DELETE FROM jobs WHERE status IN ('done', 'cancelled')")
        return cur.rowcount

    def set_all(self, from_status: str, to_status: str) -> int:
        cur = self.conn.execute("UPDATE jobs SET status = ?, updated_at = ? WHERE status = ?",
                                (to_status, now_iso(), from_status))
        return cur.rowcount

    # folder watch: files already taken in (by content hash)
    def is_processed(self, sha256: str) -> bool:
        return self.conn.execute("SELECT 1 FROM processed WHERE sha256 = ?", (sha256,)).fetchone() is not None

    def mark_processed(self, sha256: str, name: str, path: str, job_id: str | None) -> None:
        self.conn.execute("INSERT OR REPLACE INTO processed (sha256, name, path, job_id, at) VALUES (?, ?, ?, ?, ?)",
                          (sha256, name, path, job_id, now_iso()))
