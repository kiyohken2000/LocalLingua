"""JSON Lines server for the SwiftUI app (``locallingua serve``). See docs/protocol.md.

stdin: one command object per line. stdout: one event object per line.
Each job runs in its own child process (``locallingua run-job``) so that model
memory is released after every job and a crash in a job never takes the server
(or the UI) down. Folder watching runs in a thread of this process.
"""

from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any

from . import __version__, events, langs
from .config import app_home, load_config, models_dir, queue_db_path, save_config_overrides
from .naming import default_output_dir, new_job_id
from .queue import Queue

PROTOCOL_VERSION = 1


class Server:
    def __init__(self, config_path: Path | None):
        self.config_path = config_path
        self.cfg = load_config(config_path)
        self.lock = threading.Lock()
        self.paused = False
        self.stopping = False
        self.child: subprocess.Popen | None = None
        self.child_job: str | None = None
        self.wake = threading.Event()
        self.watcher = None
        self.watch_thread: threading.Thread | None = None
        self.watch_stop = threading.Event()
        self.downloads: dict[str, subprocess.Popen] = {}

    # ------------------------------------------------------------ helpers
    def q(self) -> Queue:
        return Queue(queue_db_path())

    def reply(self, req: dict, event: str, **fields: Any) -> None:
        if "id" in req:
            fields["request_id"] = req["id"]
        events.emit(event, **fields)

    def error(self, req: dict, message: str) -> None:
        self.reply(req, "error", message=message, cmd=req.get("cmd"))

    # ------------------------------------------------------------ commands
    def enqueue(self, kind: str, path: Path, params: dict[str, Any], out_dir: Path | None) -> str:
        q = self.q()
        try:
            out = out_dir or default_output_dir(path, self.cfg["output"]["dir"])
            job = q.add(new_job_id(), kind, path.resolve(), out.resolve(), params)
        finally:
            q.close()
        events.emit("job_queued", job_id=job.id, kind=kind, file=path.name)
        self.wake.set()
        return job.id

    def cmd_enqueue(self, req: dict) -> None:
        kind = req.get("kind")
        if kind not in ("translate", "transcribe", "tts", "pipeline"):
            return self.error(req, f"unknown kind: {kind}")
        params = dict(req.get("params") or {})
        out_dir = Path(req["output_dir"]).expanduser() if req.get("output_dir") else None
        ids = []
        for f in req.get("files") or []:
            p = Path(f).expanduser()
            if not p.exists():
                self.error(req, f"file not found: {p.name}")
                continue
            ids.append(self.enqueue(kind, p, params, out_dir))
        self.reply(req, "enqueued", job_ids=ids)

    def cmd_status(self, req: dict) -> None:
        q = self.q()
        try:
            jobs = [{"id": j.id, "kind": j.kind, "file": Path(j.input_path).name, "status": j.status,
                     "error": j.error, "preset": j.params.get("preset"), "output_dir": j.output_dir,
                     "created_at": j.created_at, "updated_at": j.updated_at} for j in q.list()]
        finally:
            q.close()
        self.reply(req, "status", jobs=jobs, paused=self.paused, running=self.child_job,
                   watching=self.watcher is not None)

    def cmd_cancel(self, req: dict) -> None:
        jid = req.get("job_id")
        q = self.q()
        try:
            job = q.get(jid)
            if not job:
                return self.error(req, "job not found")
            q.set_status(jid, "cancelled")
        finally:
            q.close()
        if req.get("force") and self.child_job == jid and self.child:
            self.child.send_signal(signal.SIGINT)
        self.reply(req, "job_cancelled", job_id=jid)

    def cmd_retry(self, req: dict) -> None:
        q = self.q()
        try:
            if not q.get(req.get("job_id")):
                return self.error(req, "job not found")
            q.set_status(req["job_id"], "queued")
        finally:
            q.close()
        self.wake.set()
        self.reply(req, "job_requeued", job_id=req["job_id"])

    def cmd_remove(self, req: dict) -> None:
        q = self.q()
        try:
            j = q.get(req.get("job_id"))
            if j and j.status == "running":
                return self.error(req, "cannot remove a running job; cancel it first")
            q.remove(req.get("job_id"))
        finally:
            q.close()
        self.reply(req, "job_removed", job_id=req.get("job_id"))

    def cmd_clear_finished(self, req: dict) -> None:
        q = self.q()
        try:
            n = q.clear_finished()
        finally:
            q.close()
        self.reply(req, "cleared", count=n)

    def cmd_pause(self, req: dict) -> None:
        self.paused = True
        if self.child_job:
            q = self.q()
            try:
                q.set_status(self.child_job, "paused")
            finally:
                q.close()
        self.reply(req, "paused")

    def cmd_resume(self, req: dict) -> None:
        q = self.q()
        try:
            q.set_all("paused", "queued")
        finally:
            q.close()
        self.paused = False
        self.wake.set()
        self.reply(req, "resumed")

    def cmd_get_config(self, req: dict) -> None:
        self.reply(req, "config", config=self.cfg)

    def cmd_set_config(self, req: dict) -> None:
        overrides = req.get("config") or {}
        save_config_overrides(overrides, self.config_path)
        self.cfg = load_config(self.config_path)
        self.reply(req, "config", config=self.cfg)

    def cmd_capabilities(self, req: dict) -> None:
        from . import tts
        from .jobs import PRESETS
        from .pdf import find_ocr_binary
        from .transcribe.asr import WHISPER_MODELS, whisper_path
        from .transcribe.diarize import pipeline_path
        from .translate.engines import HymtEngine, PlamoEngine

        plamo = PlamoEngine(self.cfg["engines"]["plamo"])
        hymt = HymtEngine(self.cfg["engines"]["hymt"])
        self.reply(
            req, "capabilities",
            version=__version__, protocol=PROTOCOL_VERSION, models_dir=str(models_dir()),
            models={
                "whisper": {k: whisper_path(k).exists() for k in WHISPER_MODELS},
                "plamo": plamo.path.exists(),
                "hymt": hymt.path.exists(),
                "kokoro": tts.kokoro_path().exists(),
                "diarization": pipeline_path(self.cfg["transcribe"].get("diarization_model")
                                             or "pyannote-speaker-diarization-community-1").exists(),
                "ocr": find_ocr_binary(self.cfg.get("ocr", {}).get("binary", "")) is not None,
            },
            translation_languages={"plamo": sorted(langs.PLAMO_CODES), "hymt": sorted(langs.HYMT_NAMES)},
            tts_languages=tts.capabilities(),
            presets={k: {"no": v["no"], "title": v["title"], "steps": v["steps"]} for k, v in PRESETS.items()},
        )

    def cmd_get_models(self, req: dict) -> None:
        from . import models as catalog

        self.reply(req, "models", models=catalog.catalog_status(), models_dir=str(models_dir()),
                   hf_cli_login=catalog.hf_cli_token() is not None)

    def cmd_download_model(self, req: dict) -> None:
        """Download in a child process (the only online operation). The token is passed via env, never stored."""
        model = req.get("model")
        if model in self.downloads:
            return self.error(req, "already downloading")
        cmd = [sys.executable, "-m", "locallingua.cli", "--jsonl", "models", "download", model]
        env = os.environ.copy()
        env.pop("HF_TOKEN", None)
        if req.get("token"):
            env["HF_TOKEN"] = req["token"]
        elif req.get("use_cli_token"):
            env["LOCALLINGUA_USE_HF_CLI_TOKEN"] = "1"  # the engine reads the token file itself
        p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, bufsize=1, env=env)
        self.downloads[model] = p

        def relay() -> None:
            err: list[str] = []
            threading.Thread(target=lambda: err.extend(p.stderr), daemon=True).start()
            for line in p.stdout:
                if line.strip():
                    with events.lock:
                        sys.stdout.write(line.strip() + "\n")
                        sys.stdout.flush()
            rc = p.wait()
            self.downloads.pop(model, None)
            if rc not in (0, 1):
                events.emit("model_download_failed", model=model, reason=f"exit code {rc}: {''.join(err)[-200:]}")

        threading.Thread(target=relay, daemon=True).start()
        self.reply(req, "model_download_queued", model=model)

    def cmd_remove_model(self, req: dict) -> None:
        from . import models as catalog

        model = req.get("model")
        if model not in catalog.BY_ID:
            return self.error(req, f"unknown model: {model}")
        if self.child_job:
            return self.error(req, "処理中のジョブがあるため削除できません。完了するか一時停止してから削除してください。")
        if model in self.downloads:
            return self.error(req, "ダウンロード中のモデルは削除できません")
        catalog.remove(model)
        self.reply(req, "model_removed", model=model)
        self.cmd_get_models({})

    def cmd_cancel_download(self, req: dict) -> None:
        p = self.downloads.get(req.get("model"))
        if p:
            p.terminate()
        self.reply(req, "model_download_cancelled", model=req.get("model"))

    def cmd_start_watch(self, req: dict) -> None:
        from .watch import Watcher, WatchConfigError

        w = dict(self.cfg["watch"])
        inbox = Path(req.get("inbox") or w.get("inbox") or "")
        outbox = Path(req.get("outbox") or w.get("outbox") or "")
        if self.watcher is not None:
            return self.error(req, "already watching")
        try:
            q = self.q()
            self.watcher = Watcher(inbox, outbox, self.cfg,
                                   enqueue=lambda f, k, p, o: self.enqueue(k, f, p, o),
                                   is_processed=lambda h: self._q_call("is_processed", h),
                                   mark_processed=lambda *a: self._q_call("mark_processed", *a))
            q.close()
        except (WatchConfigError, OSError) as e:
            self.watcher = None
            return self.error(req, str(e))
        self.watch_stop.clear()
        self.watch_thread = threading.Thread(target=self._watch_loop, daemon=True)
        self.watch_thread.start()
        self.reply(req, "watch_started", inbox=str(self.watcher.inbox), outbox=str(self.watcher.outbox))

    def cmd_stop_watch(self, req: dict) -> None:
        self.watch_stop.set()
        self.watcher = None
        self.reply(req, "watch_stopped")

    def _q_call(self, name: str, *args):
        q = self.q()
        try:
            return getattr(q, name)(*args)
        finally:
            q.close()

    def _watch_loop(self) -> None:
        interval = float(self.cfg["watch"].get("poll_seconds", 2))
        while not self.watch_stop.is_set() and self.watcher is not None:
            try:
                self.watcher.poll()
            except Exception as e:
                events.log(f"watch error: {type(e).__name__}: {e}", level="error")
            self.watch_stop.wait(interval)

    # ------------------------------------------------------------ worker
    def worker(self) -> None:
        q = self.q()
        n = q.recover_stale()
        q.close()
        if n:
            events.log("recovered interrupted jobs", count=n)
        while not self.stopping:
            job = None
            if not self.paused:
                q = self.q()
                try:
                    job = q.claim_next()
                finally:
                    q.close()
            if job is None:
                self.wake.wait(1.0)
                self.wake.clear()
                continue
            self.run_child(job.id)

    def run_child(self, job_id: str) -> None:
        cmd = [sys.executable, "-m", "locallingua.cli", "--jsonl"]
        if self.config_path:
            cmd += ["--config", str(self.config_path)]
        cmd += ["run-job", job_id]
        self.child_job = job_id
        try:
            self.child = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                                          bufsize=1, env=os.environ.copy())
            err_lines: list[str] = []
            t = threading.Thread(target=lambda: err_lines.extend(self.child.stderr), daemon=True)
            t.start()
            for line in self.child.stdout:  # relay the child's JSON Lines events
                line = line.strip()
                if line:
                    with events.lock:
                        sys.stdout.write(line + "\n")
                        sys.stdout.flush()
            rc = self.child.wait()
            t.join(timeout=2)
            if rc not in (0, 1, 130):  # crashed (e.g. killed by the OS)
                q = self.q()
                try:
                    if q.status_of(job_id) == "running":
                        tail = "".join(err_lines[-5:]).strip()[-300:]
                        q.set_status(job_id, "failed", f"engine process exited with code {rc}: {tail}")
                finally:
                    q.close()
                events.emit("job_failed", job_id=job_id, reason=f"engine process exited with code {rc}")
        finally:
            self.child = None
            self.child_job = None

    # ------------------------------------------------------------ main loop
    def serve(self) -> int:
        events.set_jsonl(True)
        app_home().mkdir(parents=True, exist_ok=True)
        events.emit("ready", version=__version__, protocol=PROTOCOL_VERSION, pid=os.getpid())
        threading.Thread(target=self.worker, daemon=True).start()
        handlers = {
            "enqueue": self.cmd_enqueue, "get_status": self.cmd_status, "cancel": self.cmd_cancel,
            "retry": self.cmd_retry, "remove": self.cmd_remove, "clear_finished": self.cmd_clear_finished,
            "pause": self.cmd_pause, "resume": self.cmd_resume, "get_config": self.cmd_get_config,
            "set_config": self.cmd_set_config, "get_capabilities": self.cmd_capabilities,
            "start_watch": self.cmd_start_watch, "stop_watch": self.cmd_stop_watch,
            "get_models": self.cmd_get_models, "download_model": self.cmd_download_model,
            "cancel_download": self.cmd_cancel_download, "remove_model": self.cmd_remove_model,
        }
        for line in sys.stdin:
            line = line.strip()
            if not line:
                continue
            try:
                req = json.loads(line)
            except json.JSONDecodeError:
                events.emit("error", message="invalid JSON")
                continue
            cmd = req.get("cmd")
            if cmd == "shutdown":
                break
            h = handlers.get(cmd)
            if h is None:
                self.error(req, f"unknown command: {cmd}")
                continue
            try:
                h(req)
            except Exception as e:
                self.error(req, f"{type(e).__name__}: {e}")
        # stdin closed (UI quit) or shutdown: stop the running job at its next unit
        self.stopping = True
        self.watch_stop.set()
        for p in list(self.downloads.values()):
            p.terminate()
        if self.child_job:
            q = self.q()
            try:
                q.set_status(self.child_job, "interrupted")
            finally:
                q.close()
            if self.child:
                try:
                    self.child.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    self.child.send_signal(signal.SIGINT)
        events.emit("shutdown")
        return 0


def main(config_path: Path | None) -> int:
    return Server(config_path).serve()
