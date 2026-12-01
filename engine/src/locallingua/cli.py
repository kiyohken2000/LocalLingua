"""Command line interface.

    locallingua translate FILE... --src ja --tgt en [--engine auto|plamo|hymt|echo]
    locallingua transcribe FILE... [--lang auto] [--formats txt,ts,srt,vtt] [--diarize]
    locallingua tts FILE... --lang ja [--voice NAME] [--speed 1.0] [--audio-format mp3]
    locallingua pipeline PRESET FILE... --src ja --tgt en
    locallingua watch [--inbox DIR --outbox DIR]
    locallingua queue list | run | cancel ID | retry ID | remove ID | clear
    locallingua models
    locallingua serve          (JSON Lines server for the app, see docs/protocol.md)

Job commands add jobs to the queue and then process the queue (use
``--enqueue-only`` to just add). ``--jsonl`` switches progress output to JSON
Lines on stdout.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

from . import __version__, events, langs
from .config import app_home, apply_offline_env, load_config, models_dir, queue_db_path
from .jobs import PRESET_BY_NO, PRESETS, JobStopped, run_job
from .naming import default_output_dir, new_job_id
from .queue import Queue


def _queue() -> Queue:
    return Queue(queue_db_path())


def execute(job, cfg: dict, q: Queue) -> bool:
    """Run a claimed job and record its final status. Returns False if it failed."""
    events.emit("job_started", job_id=job.id, kind=job.kind, file=Path(job.input_path).name,
                preset=job.params.get("preset"))
    try:
        outputs = run_job(job, cfg, q)
    except JobStopped as e:
        events.emit("job_stopped", job_id=job.id, reason=str(e))
        return True
    except KeyboardInterrupt:
        if q.status_of(job.id) == "running":
            q.set_status(job.id, "interrupted")
        events.emit("job_stopped", job_id=job.id, reason=q.status_of(job.id))
        raise
    except Exception as e:
        reason = f"{type(e).__name__}: {e}"
        q.set_status(job.id, "failed", reason)
        events.emit("job_failed", job_id=job.id, reason=reason)
        return False
    if q.status_of(job.id) == "running":
        q.set_status(job.id, "done")
    events.emit("job_done", job_id=job.id, outputs=outputs, output_dir=job.output_dir)
    return True


def process_queue(cfg: dict) -> int:
    """Run all runnable jobs in this process. Returns the number of failed jobs."""
    q = _queue()
    failed = 0
    try:
        n = q.recover_stale()
        if n:
            events.log("recovered interrupted jobs", count=n)
        while True:
            job = q.claim_next()
            if job is None:
                break
            if not execute(job, cfg, q):
                failed += 1
    finally:
        q.close()
    return failed


def _out_dir(inp: Path, args, cfg) -> Path:
    if getattr(args, "out", None):
        return Path(args.out).expanduser().resolve()
    return default_output_dir(inp, cfg["output"]["dir"]).resolve()


def _add_jobs(args, cfg, kind: str, params: dict) -> int:
    q = _queue()
    try:
        for f in args.files:
            inp = Path(f).expanduser().resolve()
            if not inp.exists():
                print(f"not found: {f}", file=sys.stderr)
                return 2
            job = q.add(new_job_id(), kind, inp, _out_dir(inp, args, cfg), dict(params))
            events.emit("job_queued", job_id=job.id, kind=kind, file=inp.name)
    finally:
        q.close()
    return 0 if args.enqueue_only else (1 if process_queue(cfg) else 0)


def _check_langs(*codes: str) -> bool:
    for c in codes:
        if c and c != "auto" and not (langs.hymt_supports(c) or langs.plamo_supports(c)):
            print(f"unsupported language: {c}", file=sys.stderr)
            return False
    return True


def _translate_params(args) -> dict:
    return {"src": args.src, "tgt": args.tgt, "engine": args.engine, "form": args.form,
            "context": args.context, "origin": getattr(args, "origin", "text"),
            "glossary": str(Path(args.glossary).expanduser().resolve()) if args.glossary else None,
            "bilingual": not args.no_bilingual, "pdf_output": args.pdf_output}


def cmd_translate(args, cfg) -> int:
    if not _check_langs(args.src, args.tgt):
        return 2
    return _add_jobs(args, cfg, "translate", _translate_params(args))


def cmd_transcribe(args, cfg) -> int:
    formats = [x.strip() for x in args.formats.split(",")] if args.formats else None
    return _add_jobs(args, cfg, "transcribe", {"language": args.lang, "model": args.model, "formats": formats,
                                               "word_timestamps": not args.no_word_timestamps,
                                               "diarize": args.diarize, "num_speakers": args.num_speakers})


def cmd_tts(args, cfg) -> int:
    return _add_jobs(args, cfg, "tts", {"lang": args.lang, "voice": args.voice, "speed": args.speed,
                                        "audio_format": args.audio_format, "tts_engine": args.tts_engine})


def cmd_pipeline(args, cfg) -> int:
    preset = PRESET_BY_NO.get(args.preset, args.preset)
    if preset not in PRESETS:
        print(f"unknown preset: {args.preset} (choose from {', '.join(PRESETS)} or 1-5)", file=sys.stderr)
        return 2
    if not _check_langs(args.src, args.tgt):
        return 2
    params = _translate_params(args)
    params.update({"preset": preset, "language": args.src, "model": args.model,
                   "diarize": False if args.no_diarize else (True if args.diarize else None),
                   "num_speakers": args.num_speakers, "voice": args.voice, "speed": args.speed,
                   "audio_format": args.audio_format, "tts_engine": args.tts_engine})
    return _add_jobs(args, cfg, "pipeline", params)


def cmd_run_job(args, cfg) -> int:
    """Run one queued job (used by ``serve`` to isolate every job in its own process)."""
    q = _queue()
    try:
        job = q.get(args.job_id)
        if job is None:
            print("job not found", file=sys.stderr)
            return 2
        q.set_status(job.id, "running")
        return 0 if execute(q.get(job.id), cfg, q) else 1
    finally:
        q.close()


def cmd_queue(args, cfg) -> int:
    if args.action == "run":
        return 1 if process_queue(cfg) else 0
    q = _queue()
    try:
        if args.action == "list":
            jobs = q.list()
            if args.json:
                print(json.dumps([{"id": j.id, "kind": j.kind, "file": Path(j.input_path).name,
                                   "status": j.status, "error": j.error} for j in jobs], ensure_ascii=False))
            else:
                for j in jobs:
                    err = f"  ({j.error})" if j.error else ""
                    kind = j.kind + (f":{j.params['preset']}" if j.params.get("preset") else "")
                    print(f"{j.id}  {kind:<30} {j.status:<11} {Path(j.input_path).name}{err}")
            return 0
        if args.action == "clear":
            print(f"removed {q.clear_finished()} finished jobs")
            return 0
        job = q.get(args.job_id) if args.job_id else None
        if job is None:
            print("job not found", file=sys.stderr)
            return 2
        if args.action == "cancel":
            q.set_status(job.id, "cancelled")
        elif args.action == "retry":
            q.set_status(job.id, "queued")
        elif args.action == "remove":
            q.remove(job.id)
            print(f"{job.id}: removed")
            return 0
        print(f"{job.id}: {q.status_of(job.id)}")
        return 0
    finally:
        q.close()


def cmd_watch(args, cfg) -> int:
    from .watch import Watcher, WatchConfigError

    inbox = Path(args.inbox or cfg["watch"]["inbox"] or "")
    outbox = Path(args.outbox or cfg["watch"]["outbox"] or "")
    q = _queue()

    def enqueue(f: Path, kind: str, params: dict, out: Path) -> str:
        job = q.add(new_job_id(), kind, f.resolve(), out.resolve(), params)
        events.emit("job_queued", job_id=job.id, kind=kind, file=f.name)
        return job.id

    try:
        w = Watcher(inbox, outbox, cfg, enqueue=enqueue, is_processed=q.is_processed, mark_processed=q.mark_processed)
    except WatchConfigError as e:
        print(f"watch: {e}", file=sys.stderr)
        return 2
    events.log("watching", inbox=w.inbox.name, outbox=w.outbox.name)
    interval = float(cfg["watch"].get("poll_seconds", 2))
    while True:
        if w.poll():
            process_queue(cfg)
        if args.once:
            return 0
        time.sleep(interval)


def cmd_models(args, cfg) -> int:
    from . import models as catalog

    if args.action == "download":
        import os

        try:
            catalog.download(args.model_id, os.environ.get("HF_TOKEN") or None,
                             use_cli_token=os.environ.get("LOCALLINGUA_USE_HF_CLI_TOKEN") == "1")
        except Exception as e:
            events.emit("model_download_failed", model=args.model_id, reason=str(e))
            print(f"download failed: {e}", file=sys.stderr)
            return 1
        return 0
    if args.action == "remove":
        catalog.remove(args.model_id)
        return 0
    if args.action == "catalog":
        print(json.dumps(catalog.catalog_status(), ensure_ascii=False, indent=2))
        return 0
    from . import tts
    from .pdf import find_ocr_binary
    from .transcribe.asr import WHISPER_MODELS, whisper_path
    from .transcribe.diarize import pipeline_path
    from .translate.engines import HymtEngine, PlamoEngine

    rows = []
    for name in WHISPER_MODELS:
        p = whisper_path(name)
        rows.append((f"whisper {name}", p.name, p.exists()))
    for eng in (PlamoEngine(cfg["engines"]["plamo"]), HymtEngine(cfg["engines"]["hymt"])):
        rows.append((f"{eng.name} {eng.size} ({eng.backend_name})", eng.path.name, eng.path.exists()))
    rows.append(("tts kokoro", tts.kokoro_path().name, tts.kokoro_path().exists()))
    dp = pipeline_path(cfg["transcribe"].get("diarization_model") or "pyannote-speaker-diarization-community-1")
    rows.append(("diarization (pyannote)", dp.name, dp.exists()))
    ocr = find_ocr_binary(cfg.get("ocr", {}).get("binary", ""))
    rows.append(("ocr (ll-ocr)", ocr.name if ocr else "ll-ocr", ocr is not None))
    print(f"models dir: {models_dir()}")
    for label, name, ok in rows:
        print(f"  [{'ok' if ok else '--'}] {label:<32} {name}")
    return 0


def cmd_serve(args, cfg) -> int:
    from .server import main as serve_main

    return serve_main(Path(args.config) if args.config else None)


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="locallingua", description="LocalLingua engine")
    ap.add_argument("--version", action="version", version=__version__)
    ap.add_argument("--jsonl", action="store_true", help="emit JSON Lines events on stdout")
    ap.add_argument("--config", help="path to config.toml")
    sub = ap.add_subparsers(dest="cmd", required=True)

    def translate_opts(p, required=True):
        p.add_argument("--src", required=required, default="auto", help="source language (BCP 47, e.g. ja)")
        p.add_argument("--tgt", required=True, help="target language (BCP 47, e.g. en)")
        p.add_argument("--engine", default="auto", choices=["auto", "plamo", "hymt", "echo"])
        p.add_argument("--form", choices=["plain", "polite"], help="Japanese target style")
        p.add_argument("--glossary", help="glossary CSV (source,target with header row)")
        p.add_argument("--context", help="background information passed to the engine")
        p.add_argument("--no-bilingual", action="store_true")
        p.add_argument("--pdf-output", default="txt", choices=["txt", "md"])

    def common(p):
        p.add_argument("files", nargs="+")
        p.add_argument("--out", help="output folder")
        p.add_argument("--enqueue-only", action="store_true")

    def tts_opts(p):
        p.add_argument("--voice")
        p.add_argument("--speed", type=float, default=1.0)
        p.add_argument("--audio-format", default="mp3", choices=["mp3", "wav"])
        p.add_argument("--tts-engine", default="auto", choices=["auto", "kokoro", "say"])

    t = sub.add_parser("translate", help="translate txt/md/srt/pdf files")
    common(t)
    translate_opts(t)
    t.add_argument("--origin", default="text", choices=["text", "ocr"])
    t.set_defaults(func=cmd_translate)

    s = sub.add_parser("transcribe", help="transcribe audio/video files")
    common(s)
    s.add_argument("--lang", default="auto")
    s.add_argument("--model", choices=["large-v3-turbo", "large-v3"])
    s.add_argument("--formats", help="comma separated: txt,ts,srt,vtt")
    s.add_argument("--no-word-timestamps", action="store_true")
    s.add_argument("--diarize", action="store_true", help="label speakers (best effort)")
    s.add_argument("--num-speakers", type=int)
    s.set_defaults(func=cmd_transcribe)

    v = sub.add_parser("tts", help="read txt/md files aloud")
    common(v)
    v.add_argument("--lang", required=True)
    tts_opts(v)
    v.set_defaults(func=cmd_tts)

    pp = sub.add_parser("pipeline", help="run a preset: " + ", ".join(f"{v['no']}={k}" for k, v in PRESETS.items()))
    pp.add_argument("preset")
    common(pp)
    translate_opts(pp, required=False)
    pp.add_argument("--model", choices=["large-v3-turbo", "large-v3"])
    pp.add_argument("--diarize", action="store_true")
    pp.add_argument("--no-diarize", action="store_true", help="meeting preset: skip speaker labels")
    pp.add_argument("--num-speakers", type=int)
    tts_opts(pp)
    pp.set_defaults(func=cmd_pipeline)
    # meeting preset needs no target language
    pp.set_defaults(tgt=None)
    for a in pp._actions:
        if a.dest == "tgt":
            a.required = False

    w = sub.add_parser("watch", help="watch an inbox folder and process new files")
    w.add_argument("--inbox")
    w.add_argument("--outbox")
    w.add_argument("--once", action="store_true", help="scan once and exit (testing)")
    w.set_defaults(func=cmd_watch)

    qp = sub.add_parser("queue", help="inspect and run the job queue")
    qp.add_argument("action", choices=["list", "run", "cancel", "retry", "remove", "clear"])
    qp.add_argument("job_id", nargs="?")
    qp.add_argument("--json", action="store_true")
    qp.set_defaults(func=cmd_queue)

    m = sub.add_parser("models", help="show / download models (download is the only online operation)")
    m.add_argument("action", nargs="?", default="status", choices=["status", "catalog", "download", "remove"])
    m.add_argument("model_id", nargs="?")
    m.set_defaults(func=cmd_models)

    sv = sub.add_parser("serve", help="JSON Lines server for the app (stdin/stdout)")
    sv.set_defaults(func=cmd_serve)

    rj = sub.add_parser("run-job", help=argparse.SUPPRESS)
    rj.add_argument("job_id")
    rj.set_defaults(func=cmd_run_job)
    return ap


def main(argv: list[str] | None = None) -> int:
    apply_offline_env()
    args = build_parser().parse_args(argv)
    events.set_jsonl(args.jsonl or args.cmd == "serve")
    cfg = load_config(Path(args.config) if args.config else None)
    app_home().mkdir(parents=True, exist_ok=True)
    try:
        return args.func(args, cfg)
    except KeyboardInterrupt:
        print("interrupted; run `locallingua queue run` to resume", file=sys.stderr)
        return 130


if __name__ == "__main__":
    sys.exit(main())
