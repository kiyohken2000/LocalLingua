"""Job execution: translation and transcription (stage 1)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Callable

from . import events, langs
from .manifest import Manifest
from .naming import bilingual_name, manifest_name, translated_name, unique_path
from .queue import Job, Queue
from .transcribe import asr
from .transcribe.chunking import plan_chunks
from .transcribe.review import assess, reason_counts
from .transcribe.writers import WRITERS
from .translate.bilingual import render_bilingual
from .translate.engines import EngineUnavailable, Options, create_engine, route
from .translate.formats import detect_format, parse
from .translate.glossary import Glossary


class JobStopped(Exception):
    """The job was cancelled or interrupted between units."""


def work_dir(job: Job) -> Path:
    return Path(job.output_dir) / "work" / job.id


def _write_output(path: Path, text: str, man: Manifest) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    man.add_output(path)


def run_job(job: Job, cfg: dict[str, Any], queue: Queue) -> None:
    """Run one job, always leaving a manifest. Raises on failure / stop."""
    out_dir = Path(job.output_dir)
    params = job.params
    # The manifest name is fixed on the first run so that a resumed job overwrites its own manifest.
    if "manifest_name" not in params:
        params["manifest_name"] = unique_path(out_dir / manifest_name(Path(job.input_path)),
                                              cfg["output"]["overwrite"]).name
        queue.update_params(job.id, params)
    man = Manifest(job.id, job.kind, Path(job.input_path).name)
    wd = work_dir(job)

    def check_stop() -> None:
        st = queue.status_of(job.id)
        if st in ("cancelled", "interrupted"):
            raise JobStopped(st)

    try:
        if job.kind == "translate":
            run_translate(job, cfg, man, check_stop)
        elif job.kind == "transcribe":
            run_transcribe(job, cfg, man, check_stop)
        else:
            raise ValueError(f"unknown job kind: {job.kind}")
        man.result = "success"
    except JobStopped as e:
        man.result = "stopped"
        man.error = str(e)
        raise
    except KeyboardInterrupt:
        man.result = "stopped"
        man.error = "interrupted"
        raise
    except Exception as e:
        man.result = "failed"
        man.error = f"{type(e).__name__}: {e}"
        raise
    finally:
        man.add_output(out_dir / params["manifest_name"])
        man.write(out_dir / params["manifest_name"], wd)


# ------------------------------------------------------------------ translation

def run_translate(job: Job, cfg: dict[str, Any], man: Manifest, check_stop: Callable[[], None]) -> None:
    p = job.params
    inp = Path(job.input_path)
    out_dir = Path(job.output_dir)
    wd = work_dir(job)
    wd.mkdir(parents=True, exist_ok=True)
    tcfg = cfg["translate"]
    src_tag, tgt_tag = langs.output_tag(p["src"]), langs.output_tag(p["tgt"])
    origin = p.get("origin", "text")

    fmt = detect_format(inp)
    doc = parse(inp, fmt, tcfg.get("txt_unit", "line"))
    if fmt == "md":
        doc.target_cjk = langs.normalize(p["tgt"]) in ("ja", "zh-Hans", "zh-Hant", "ko")
    segments = doc.segments

    glossary = None
    if p.get("glossary"):
        gpath = Path(p["glossary"])
        glossary = Glossary.load(gpath)
        man.set_glossary(gpath)

    engine_name, reason = route(p["src"], p["tgt"], cfg, origin, p.get("engine"))
    step = man.add_step("translate")
    step.languages = {"source": src_tag, "target": tgt_tag}
    options = Options(form=p.get("form"), origin=origin,
                      history_segments=int(tcfg.get("history_segments", 2)),
                      max_new_tokens=int(tcfg.get("max_new_tokens", 1024)),
                      context_before_chars=int(tcfg.get("context_before_chars", 600)),
                      context_after_chars=int(tcfg.get("context_after_chars", 200)))
    step.options = {"format": fmt, "form": options.form, "history_segments": options.history_segments,
                    "context": bool(p.get("context")),
                    "surrounding_context_chars": [options.context_before_chars, options.context_after_chars],
                    "segments": len(segments), "routing": reason}

    # resume: segments already translated in a previous run
    progress_file = wd / "translations.jsonl"
    done: dict[str, dict] = {}
    if progress_file.exists():
        for line in progress_file.read_text(encoding="utf-8").splitlines():
            if line.strip():
                rec = json.loads(line)
                done[rec["id"]] = rec
    for seg in segments:
        if seg.id in done and done[seg.id]["source"] == seg.source:
            seg.translation = done[seg.id]["translation"]
            seg.warnings = done[seg.id].get("warnings", [])
    if done:
        events.log("resuming translation", job_id=job.id,
                   done=sum(s.translation is not None for s in segments), total=len(segments))

    engine = create_engine(engine_name, cfg)
    try:
        engine.load()
    except (EngineUnavailable, ImportError) as e:
        if reason == "plamo-pair":
            events.log(f"PLaMo unavailable ({e}); falling back to Hy-MT3", level="warning", job_id=job.id)
            man.count("engine_fallback")
            engine_name, reason = "hymt", "fallback"
            step.options["routing"] = reason
            engine = create_engine(engine_name, cfg)
            engine.load()
        else:
            raise
    step.engine = engine_name
    step.model = engine.model_info()
    events.log("translation engine selected", job_id=job.id, engine=engine_name, reason=reason,
               model=step.model.get("name"), size=step.model.get("size"))

    total = len(segments)
    n_done = [sum(s.translation is not None for s in segments)]

    def on_result(seg):
        with progress_file.open("a", encoding="utf-8") as f:
            f.write(json.dumps({"id": seg.id, "source": seg.source, "translation": seg.translation,
                                "warnings": seg.warnings}, ensure_ascii=False) + "\n")
        n_done[0] += 1
        events.emit("progress", job_id=job.id, stage="translate", done=n_done[0], total=total)
        for w in seg.warnings:
            if w.startswith("glossary-miss"):
                events.log("glossary term not reflected", level="warning", job_id=job.id, segment=seg.id)
        check_stop()

    try:
        engine.translate(segments, p["src"], p["tgt"], glossary, p.get("context"), options, on_result=on_result)
    finally:
        engine.unload()
        step.finish()

    for seg in segments:
        for w in seg.warnings:
            key = "glossary_miss" if w.startswith("glossary-miss") else w.split(":")[0].replace("-", "_")
            man.count(key)

    overwrite = cfg["output"]["overwrite"]
    out_path = unique_path(out_dir / translated_name(inp, tgt_tag), overwrite)
    _write_output(out_path, doc.render(), man)
    if p.get("bilingual", tcfg.get("bilingual", True)):
        bpath = unique_path(out_dir / bilingual_name(inp, src_tag, tgt_tag), overwrite)
        _write_output(bpath, render_bilingual(segments, inp.name, src_tag, tgt_tag), man)
    events.log("translation finished", job_id=job.id, output=out_path.name)


# ------------------------------------------------------------------ transcription

def run_transcribe(job: Job, cfg: dict[str, Any], man: Manifest, check_stop: Callable[[], None]) -> None:
    p = job.params
    inp = Path(job.input_path)
    out_dir = Path(job.output_dir)
    wd = work_dir(job)
    chunk_dir = wd / "chunks"
    chunk_dir.mkdir(parents=True, exist_ok=True)
    tc = cfg["transcribe"]
    model_name = p.get("model") or tc["model"]
    word_ts = bool(p.get("word_timestamps", tc["word_timestamps"]))
    formats = p.get("formats") or tc["formats"]
    language = p.get("language") or None
    if language == "auto":
        language = None

    step = man.add_step("transcribe")
    step.engine = "mlx-whisper"
    model_path = asr.whisper_path(model_name)
    step.model = {"name": f"Whisper {model_name}", "size": model_name, "quantization": None,
                  "file": model_path.name}
    step.options = {"word_timestamps": word_ts, "vad": "silero", "formats": formats}
    if not model_path.exists():
        raise FileNotFoundError(f"Whisper model not found: {model_path.name}")

    events.emit("progress", job_id=job.id, stage="load_audio", done=0, total=1)
    audio = asr.load_audio(inp)
    duration = len(audio) / asr.SAMPLE_RATE

    plan_file = wd / "plan.json"
    if plan_file.exists():
        plan = json.loads(plan_file.read_text(encoding="utf-8"))
    else:
        events.emit("progress", job_id=job.id, stage="vad", done=0, total=1)
        speech = asr.detect_speech(audio, tc["vad"])
        chunks = plan_chunks(speech, duration, float(tc["vad"]["split_gap_s"]), float(tc["vad"]["max_chunk_s"]))
        plan = {"duration": duration, "chunks": chunks, "language": language}
        plan_file.write_text(json.dumps(plan), encoding="utf-8")

    chunks = plan["chunks"]
    lang = plan.get("language")
    prev_text = None
    done_n = 0
    for k, (cs, ce) in enumerate(chunks):
        cfile = chunk_dir / f"{k:04d}.json"
        if cfile.exists():
            res = json.loads(cfile.read_text(encoding="utf-8"))
        else:
            check_stop()
            a = audio[int(cs * asr.SAMPLE_RATE): int(ce * asr.SAMPLE_RATE)]
            prompt = prev_text[-200:] if prev_text else None
            raw = asr.transcribe_chunk(a, model_path, lang, word_ts, prompt)
            res = {"start": cs, "end": ce, "language": raw.get("language"),
                   "segments": [_seg_from_whisper(s, cs) for s in raw.get("segments", [])]}
            tmp = cfile.with_suffix(".tmp")
            tmp.write_text(json.dumps(res, ensure_ascii=False), encoding="utf-8")
            tmp.replace(cfile)  # a chunk counts as done only once fully written
        if lang is None and res.get("language"):
            lang = res["language"]  # keep the language detected on the first chunk
            plan["language"] = lang
            plan_file.write_text(json.dumps(plan), encoding="utf-8")
        texts = [s["text"] for s in res["segments"]]
        if texts:
            prev_text = "".join(texts)
        done_n += 1
        events.emit("progress", job_id=job.id, stage="transcribe", done=done_n, total=len(chunks))

    segments: list[dict[str, Any]] = []
    for k in range(len(chunks)):
        res = json.loads((chunk_dir / f"{k:04d}.json").read_text(encoding="utf-8"))
        segments.extend(s for s in res["segments"] if s["text"].strip())
    for i, s in enumerate(segments, 1):
        s["id"] = f"T{i:04d}"

    reps = assess(segments, tc["review"])
    step.languages = {"source": langs.output_tag(lang) if lang else "und"}
    step.finish()

    with (wd / "segments.jsonl").open("w", encoding="utf-8") as f:
        for s in segments:
            rec = {"id": s["id"], "start": s["start"], "end": s["end"], "text": s["text"],
                   "speaker": s.get("speaker"), "avg_logprob": s.get("avg_logprob"),
                   "no_speech_prob": s.get("no_speech_prob"), "compression_ratio": s.get("compression_ratio"),
                   "needs_review": s["needs_review"], "review_reasons": s["review_reasons"]}
            if s.get("low_prob_words"):
                rec["low_prob_words"] = s["low_prob_words"]
            if word_ts:
                rec["words"] = s.get("words") or []
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")

    counts = reason_counts(segments)
    man.warnings["needs_review"] = {"segments": sum(s["needs_review"] for s in segments), "by_reason": counts}
    man.warnings["repetition"] = reps
    man.warnings["segments_total"] = len(segments)
    if reps:
        events.log("repeated sentences detected", level="warning", job_id=job.id, count=reps)

    overwrite = cfg["output"]["overwrite"]
    for fmt in formats:
        suffix, ext, fn = WRITERS[fmt]
        path = unique_path(out_dir / f"{inp.stem}{suffix}{ext}", overwrite)
        _write_output(path, fn(segments), man)
    events.log("transcription finished", job_id=job.id, segments=len(segments),
               needs_review=man.warnings["needs_review"]["segments"])


def _seg_from_whisper(s: dict[str, Any], offset: float) -> dict[str, Any]:
    out = {
        "start": round(s["start"] + offset, 3),
        "end": round(s["end"] + offset, 3),
        "text": s["text"].strip(),
        "avg_logprob": s.get("avg_logprob"),
        "no_speech_prob": s.get("no_speech_prob"),
        "compression_ratio": s.get("compression_ratio"),
    }
    if s.get("words"):
        out["words"] = [{"word": w["word"], "start": round(w["start"] + offset, 3),
                         "end": round(w["end"] + offset, 3), "probability": w.get("probability")}
                        for w in s["words"]]
    return out
