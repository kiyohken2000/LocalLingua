"""Command line interface.

    locallingua translate FILE... --src ja --tgt en [--engine auto|plamo|hymt|echo]
    locallingua transcribe FILE... [--lang auto] [--formats txt,srt]
    locallingua queue list | run | cancel ID | retry ID
    locallingua models

``translate``/``transcribe`` add jobs to the queue and then process the queue
(use ``--enqueue-only`` to just add). ``--jsonl`` switches progress output to
JSON Lines on stdout (for the SwiftUI app).
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import __version__, events, langs
from .config import app_home, apply_offline_env, load_config, models_dir, queue_db_path
from .jobs import JobStopped, run_job
from .naming import default_output_dir, new_job_id
from .queue import Queue


def _queue() -> Queue:
    return Queue(queue_db_path())


def process_queue(cfg: dict) -> int:
    """Run all runnable jobs. Returns the number of failed jobs."""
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
            events.emit("job_started", job_id=job.id, kind=job.kind, file=Path(job.input_path).name)
            try:
                run_job(job, cfg, q)
            except JobStopped as e:
                events.emit("job_stopped", job_id=job.id, reason=str(e))
            except KeyboardInterrupt:
                q.set_status(job.id, "interrupted")
                events.emit("job_stopped", job_id=job.id, reason="interrupted")
                raise
            except Exception as e:
                failed += 1
                q.set_status(job.id, "failed", f"{type(e).__name__}: {e}")
                events.emit("job_failed", job_id=job.id, reason=f"{type(e).__name__}: {e}")
            else:
                q.set_status(job.id, "done")
                events.emit("job_done", job_id=job.id)
    finally:
        q.close()
    return failed


def _out_dir(inp: Path, args, cfg) -> Path:
    if args.out:
        return Path(args.out).expanduser().resolve()
    return default_output_dir(inp, cfg["output"]["dir"]).resolve()


def cmd_translate(args, cfg) -> int:
    langs_ok = all(langs.hymt_supports(c) or langs.plamo_supports(c) for c in (args.src, args.tgt))
    if not langs_ok:
        print(f"unsupported language: {args.src} / {args.tgt}", file=sys.stderr)
        return 2
    q = _queue()
    for f in args.files:
        inp = Path(f).expanduser().resolve()
        if not inp.exists():
            print(f"not found: {f}", file=sys.stderr)
            return 2
        params = {"src": args.src, "tgt": args.tgt, "engine": args.engine, "form": args.form,
                  "context": args.context, "origin": args.origin,
                  "glossary": str(Path(args.glossary).expanduser().resolve()) if args.glossary else None,
                  "bilingual": not args.no_bilingual}
        job = q.add(new_job_id(), "translate", inp, _out_dir(inp, args, cfg), params)
        events.emit("job_queued", job_id=job.id, kind="translate", file=inp.name)
    q.close()
    return 0 if args.enqueue_only else (1 if process_queue(cfg) else 0)


def cmd_transcribe(args, cfg) -> int:
    q = _queue()
    formats = [x.strip() for x in args.formats.split(",")] if args.formats else None
    for f in args.files:
        inp = Path(f).expanduser().resolve()
        if not inp.exists():
            print(f"not found: {f}", file=sys.stderr)
            return 2
        params = {"language": args.lang, "model": args.model, "formats": formats,
                  "word_timestamps": not args.no_word_timestamps}
        job = q.add(new_job_id(), "transcribe", inp, _out_dir(inp, args, cfg), params)
        events.emit("job_queued", job_id=job.id, kind="transcribe", file=inp.name)
    q.close()
    return 0 if args.enqueue_only else (1 if process_queue(cfg) else 0)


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
                    print(f"{j.id}  {j.kind:<10} {j.status:<11} {Path(j.input_path).name}{err}")
            return 0
        job = q.get(args.job_id) if args.job_id else None
        if job is None:
            print("job not found", file=sys.stderr)
            return 2
        if args.action == "cancel":
            q.set_status(job.id, "cancelled")
        elif args.action == "retry":
            q.set_status(job.id, "queued")
        print(f"{job.id}: {q.status_of(job.id)}")
        return 0
    finally:
        q.close()


def cmd_models(args, cfg) -> int:
    from .transcribe.asr import WHISPER_MODELS, whisper_path
    from .translate.engines import HymtEngine, PlamoEngine

    rows = []
    for name in WHISPER_MODELS:
        p = whisper_path(name)
        rows.append((f"whisper {name}", p, p.exists()))
    for eng in (PlamoEngine(cfg["engines"]["plamo"]), HymtEngine(cfg["engines"]["hymt"])):
        rows.append((f"{eng.name} {eng.size} ({eng.backend_name})", eng.path, eng.path.exists()))
    print(f"models dir: {models_dir()}")
    for label, p, ok in rows:
        print(f"  [{'ok' if ok else '--'}] {label:<32} {p.name}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="locallingua", description="LocalLingua engine")
    ap.add_argument("--version", action="version", version=__version__)
    ap.add_argument("--jsonl", action="store_true", help="emit JSON Lines events on stdout")
    ap.add_argument("--config", help="path to config.toml")
    sub = ap.add_subparsers(dest="cmd", required=True)

    t = sub.add_parser("translate", help="translate txt/md files")
    t.add_argument("files", nargs="+")
    t.add_argument("--src", required=True, help="source language (BCP 47, e.g. ja)")
    t.add_argument("--tgt", required=True, help="target language (BCP 47, e.g. en)")
    t.add_argument("--engine", default="auto", choices=["auto", "plamo", "hymt", "echo"])
    t.add_argument("--form", choices=["plain", "polite"], help="Japanese target style")
    t.add_argument("--glossary", help="glossary CSV (source,target with header row)")
    t.add_argument("--context", help="background information passed to the engine")
    t.add_argument("--origin", default="text", choices=["text", "ocr"])
    t.add_argument("--no-bilingual", action="store_true")
    t.add_argument("--out", help="output folder")
    t.add_argument("--enqueue-only", action="store_true")
    t.set_defaults(func=cmd_translate)

    s = sub.add_parser("transcribe", help="transcribe audio/video files")
    s.add_argument("files", nargs="+")
    s.add_argument("--lang", default="auto")
    s.add_argument("--model", choices=["large-v3-turbo", "large-v3"])
    s.add_argument("--formats", help="comma separated: txt,ts,srt,vtt")
    s.add_argument("--no-word-timestamps", action="store_true")
    s.add_argument("--out", help="output folder")
    s.add_argument("--enqueue-only", action="store_true")
    s.set_defaults(func=cmd_transcribe)

    qp = sub.add_parser("queue", help="inspect and run the job queue")
    qp.add_argument("action", choices=["list", "run", "cancel", "retry"])
    qp.add_argument("job_id", nargs="?")
    qp.add_argument("--json", action="store_true")
    qp.set_defaults(func=cmd_queue)

    m = sub.add_parser("models", help="show which models are in place")
    m.set_defaults(func=cmd_models)
    return ap


def main(argv: list[str] | None = None) -> int:
    apply_offline_env()
    args = build_parser().parse_args(argv)
    events.set_jsonl(args.jsonl)
    cfg = load_config(Path(args.config) if args.config else None)
    app_home().mkdir(parents=True, exist_ok=True)
    try:
        return args.func(args, cfg)
    except KeyboardInterrupt:
        print("interrupted; run `locallingua queue run` to resume", file=sys.stderr)
        return 130


if __name__ == "__main__":
    sys.exit(main())
