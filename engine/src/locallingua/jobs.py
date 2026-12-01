"""Job execution: single jobs (translate / transcribe / tts) and pipelines (spec 3.4).

Every step works inside ``<output>/work/<job id>/`` so that intermediate files
stay available and a failed or interrupted job resumes from the last finished
unit (spec 4.2). A manifest is always written (spec 3.5).
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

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

PRESETS: dict[str, dict[str, Any]] = {
    # name: steps and a short description (spec 3.4)
    "video_to_subtitles": {"no": 1, "steps": ["transcribe", "translate"], "title": "動画→翻訳字幕"},
    "audio_to_text": {"no": 2, "steps": ["transcribe", "translate"], "title": "音声→翻訳文"},
    "text_to_speech": {"no": 3, "steps": ["translate", "tts"], "title": "文章→外国語音声"},
    "meeting": {"no": 4, "steps": ["transcribe"], "title": "議事録用起こし"},
    "scan_to_text": {"no": 5, "steps": ["extract", "translate"], "title": "スキャンPDF→翻訳文"},
}
PRESET_BY_NO = {str(v["no"]): k for k, v in PRESETS.items()}


class JobStopped(Exception):
    """The job was cancelled, paused or interrupted between units."""


@dataclass
class Ctx:
    job: Job
    cfg: dict[str, Any]
    queue: Queue
    man: Manifest
    out_dir: Path
    work: Path

    @property
    def overwrite(self) -> bool:
        return bool(self.cfg["output"]["overwrite"])

    def check_stop(self) -> None:
        st = self.queue.status_of(self.job.id)
        if st in ("cancelled", "interrupted", "paused"):
            raise JobStopped(st)

    def progress(self, stage: str, done: int, total: int) -> None:
        events.emit("progress", job_id=self.job.id, stage=stage, done=done, total=total)

    def write_final(self, path: Path, text: str) -> Path:
        path = unique_path(path, self.overwrite)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        self.man.add_output(path)
        return path


def work_dir(job: Job) -> Path:
    return Path(job.output_dir) / "work" / job.id


def run_job(job: Job, cfg: dict[str, Any], queue: Queue) -> list[str]:
    """Run one job, always leaving a manifest. Returns output file names. Raises on failure / stop."""
    out_dir = Path(job.output_dir)
    params = job.params
    if "manifest_name" not in params:  # fixed on the first run so a resumed job overwrites its own manifest
        params["manifest_name"] = unique_path(out_dir / manifest_name(Path(job.input_path)),
                                              bool(cfg["output"]["overwrite"])).name
        queue.update_params(job.id, params)
    man = Manifest(job.id, job.kind, Path(job.input_path).name)
    ctx = Ctx(job, cfg, queue, man, out_dir, work_dir(job))
    ctx.work.mkdir(parents=True, exist_ok=True)
    inp = Path(job.input_path)
    try:
        if not inp.exists():
            raise FileNotFoundError(f"input file not found: {inp.name}")
        if job.kind == "translate":
            run_translate_job(ctx, inp)
        elif job.kind == "transcribe":
            step_transcribe(ctx, inp, params, ctx.work, final=True)
        elif job.kind == "tts":
            step_tts(ctx, inp, params, ctx.work, lang=params["lang"], final_stem=inp.stem)
        elif job.kind == "pipeline":
            run_pipeline(ctx, inp)
        else:
            raise ValueError(f"unknown job kind: {job.kind}")
        man.result = "success"
    except JobStopped as e:
        man.result, man.error = "stopped", str(e)
        raise
    except KeyboardInterrupt:
        man.result, man.error = "stopped", "interrupted"
        raise
    except Exception as e:
        man.result, man.error = "failed", f"{type(e).__name__}: {e}"
        raise
    finally:
        man.add_output(out_dir / params["manifest_name"])
        man.write(out_dir / params["manifest_name"], ctx.work)
    return man.outputs


# ------------------------------------------------------------------ translation

def run_translate_job(ctx: Ctx, inp: Path) -> None:
    p = ctx.job.params
    if inp.suffix.lower() == ".pdf":
        text_path, origin = step_extract(ctx, inp, ctx.work / "extract")
        out_ext = "." + p.get("pdf_output", "txt")
        step_translate(ctx, text_path, p, ctx.work, origin=origin, name_src=inp, out_ext=out_ext, fmt="pdf-text")
    else:
        step_translate(ctx, inp, p, ctx.work, origin=p.get("origin", "text"), name_src=inp)


def step_translate(ctx: Ctx, src_file: Path, p: dict[str, Any], wd: Path, origin: str, name_src: Path,
                   out_ext: str | None = None, fmt: str | None = None, final: bool = True,
                   src_lang: str | None = None) -> list[Path]:
    """Translate ``src_file``; outputs are named after ``name_src``. Returns output paths."""
    wd.mkdir(parents=True, exist_ok=True)
    cfg, man = ctx.cfg, ctx.man
    tcfg = cfg["translate"]
    src = src_lang or p["src"]
    tgt = p["tgt"]
    src_tag, tgt_tag = langs.output_tag(src), langs.output_tag(tgt)

    if fmt == "pdf-text":
        fmt = "txt"
        doc = parse(src_file, "txt", "blank")
    else:
        fmt = detect_format(src_file)
        doc = parse(src_file, fmt, tcfg.get("txt_unit", "line"))
    if hasattr(doc, "target_cjk"):
        doc.target_cjk = langs.normalize(tgt) in ("ja", "zh-Hans", "zh-Hant", "ko")
    segments = doc.segments

    glossary = None
    if p.get("glossary"):
        gpath = Path(p["glossary"])
        glossary = Glossary.load(gpath)
        man.set_glossary(gpath)

    engine_name, reason = route(src, tgt, cfg, origin, p.get("engine"))
    step = man.add_step("translate")
    step.languages = {"source": src_tag, "target": tgt_tag}
    options = Options(form=p.get("form"), origin=origin,
                      history_segments=int(tcfg.get("history_segments", 2)),
                      max_new_tokens=int(tcfg.get("max_new_tokens", 1024)),
                      context_before_chars=int(tcfg.get("context_before_chars", 600)),
                      context_after_chars=int(tcfg.get("context_after_chars", 200)))
    if fmt == "srt":
        k = int(tcfg.get("srt_context_blocks", 2))
        options.context_segments = (k, k)
    step.options = {"format": fmt, "form": options.form, "history_segments": options.history_segments,
                    "context": bool(p.get("context")), "origin": origin, "segments": len(segments),
                    "routing": reason}
    if options.context_segments:
        step.options["context_blocks"] = list(options.context_segments)
    else:
        step.options["surrounding_context_chars"] = [options.context_before_chars, options.context_after_chars]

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
    n_done = [sum(s.translation is not None for s in segments)]
    if done:
        events.log("resuming translation", job_id=ctx.job.id, done=n_done[0], total=len(segments))

    if n_done[0] < len(segments):
        engine = create_engine(engine_name, cfg)
        try:
            engine.load()
        except (EngineUnavailable, ImportError) as e:
            if reason != "plamo-pair":
                raise
            events.log(f"PLaMo unavailable ({e}); falling back to Hy-MT3", level="warning", job_id=ctx.job.id)
            man.count("engine_fallback")
            engine_name, reason = "hymt", "fallback"
            step.options["routing"] = reason
            engine = create_engine(engine_name, cfg)
            engine.load()
        step.engine = engine_name
        step.model = engine.model_info()
        events.log("translation engine selected", job_id=ctx.job.id, engine=engine_name, reason=reason,
                   model=step.model.get("name"), size=step.model.get("size"))

        def on_result(seg):
            with progress_file.open("a", encoding="utf-8") as f:
                f.write(json.dumps({"id": seg.id, "source": seg.source, "translation": seg.translation,
                                    "warnings": seg.warnings}, ensure_ascii=False) + "\n")
            n_done[0] += 1
            ctx.progress("translate", n_done[0], len(segments))
            if any(w.startswith("glossary-miss") for w in seg.warnings):
                events.log("glossary term not reflected", level="warning", job_id=ctx.job.id, segment=seg.id)
            ctx.check_stop()

        try:
            engine.translate(segments, src, tgt, glossary, p.get("context"), options, on_result=on_result)
        finally:
            engine.unload()
    else:
        step.engine = engine_name
        step.model = create_engine(engine_name, cfg).model_info()
    step.finish()

    if fmt == "srt":
        over = doc.check_line_lengths(langs.normalize(tgt))
        if over:
            events.log("subtitle lines over the length limit", level="warning", job_id=ctx.job.id, blocks=over)
    for seg in segments:
        for w in seg.warnings:
            if w.startswith("glossary-miss"):
                man.count("glossary_miss")
            else:
                man.count(w.split(":")[0].replace("-", "_"))

    ext = out_ext or src_file.suffix
    rendered = doc.render()
    outputs: list[Path] = []
    target_dir = ctx.out_dir if final else wd
    name = translated_name(name_src, tgt_tag, ext)
    if final:
        outputs.append(ctx.write_final(target_dir / name, rendered))
    else:
        (wd / name).write_text(rendered, encoding="utf-8")
        outputs.append(wd / name)
    if p.get("bilingual", tcfg.get("bilingual", True)):
        bil = render_bilingual(segments, name_src.name, src_tag, tgt_tag)
        bname = bilingual_name(name_src, src_tag, tgt_tag)
        if final:
            outputs.append(ctx.write_final(ctx.out_dir / bname, bil))
        else:
            (wd / bname).write_text(bil, encoding="utf-8")
    events.log("translation finished", job_id=ctx.job.id, output=outputs[0].name)
    return outputs


# ------------------------------------------------------------------ PDF extraction

def step_extract(ctx: Ctx, pdf: Path, wd: Path) -> tuple[Path, str]:
    from .pdf import extract, find_ocr_binary

    wd.mkdir(parents=True, exist_ok=True)
    out = wd / f"{pdf.stem}.txt"
    info_file = wd / "extract.json"
    if out.exists() and info_file.exists():
        info = json.loads(info_file.read_text(encoding="utf-8"))
        return out, info["origin"]
    step = ctx.man.add_step("extract")
    ocfg = ctx.cfg.get("ocr", {})
    ocr_bin = find_ocr_binary(ocfg.get("binary", ""))
    ctx.progress("extract", 0, 1)
    res = extract(pdf, ocr_bin, list(ocfg.get("languages", ["ja", "en"])))
    step.engine = "pypdfium2" + (" + ll-ocr (Vision)" if res.ocr_pages else "")
    step.options = {"pages": res.pages, "ocr_pages": len(res.ocr_pages)}
    step.finish()
    if res.ocr_pages:
        ctx.man.warnings["ocr_pages"] = len(res.ocr_pages)
        events.log("OCR used for image pages", job_id=ctx.job.id, pages=len(res.ocr_pages))
    out.write_text(res.text, encoding="utf-8")
    info_file.write_text(json.dumps({"origin": res.origin, "pages": res.pages, "ocr_pages": res.ocr_pages}),
                         encoding="utf-8")
    ctx.progress("extract", 1, 1)
    return out, res.origin


# ------------------------------------------------------------------ transcription

def step_transcribe(ctx: Ctx, inp: Path, p: dict[str, Any], wd: Path, final: bool,
                    formats: list[str] | None = None) -> tuple[dict[str, Path], str | None]:
    """Transcribe ``inp``. Returns ({format: path}, detected language)."""
    tc = ctx.cfg["transcribe"]
    chunk_dir = wd / "chunks"
    chunk_dir.mkdir(parents=True, exist_ok=True)
    model_name = p.get("model") or tc["model"]
    word_ts = bool(p.get("word_timestamps", tc["word_timestamps"]))
    formats = formats or p.get("formats") or tc["formats"]
    language = p.get("language") or None
    if language == "auto":
        language = None
    want_diar = bool(p.get("diarize"))

    step = ctx.man.add_step("transcribe")
    step.engine = "mlx-whisper"
    model_path = asr.whisper_path(model_name)
    step.model = {"name": f"Whisper {model_name}", "size": model_name, "quantization": None, "file": model_path.name}
    step.options = {"word_timestamps": word_ts, "vad": "silero", "formats": formats, "diarize": want_diar}
    if not model_path.exists():
        raise FileNotFoundError(f"Whisper model not found: {model_path.name}")

    ctx.progress("load_audio", 0, 1)
    audio = asr.load_audio(inp)
    duration = len(audio) / asr.SAMPLE_RATE

    plan_file = wd / "plan.json"
    if plan_file.exists():
        plan = json.loads(plan_file.read_text(encoding="utf-8"))
    else:
        ctx.progress("vad", 0, 1)
        speech = asr.detect_speech(audio, tc["vad"])
        chunks = plan_chunks(speech, duration, float(tc["vad"]["split_gap_s"]), float(tc["vad"]["max_chunk_s"]))
        plan = {"duration": duration, "chunks": chunks, "language": language}
        plan_file.write_text(json.dumps(plan), encoding="utf-8")

    chunks = plan["chunks"]
    lang = plan.get("language")
    prev_text = None
    for k, (cs, ce) in enumerate(chunks):
        cfile = chunk_dir / f"{k:04d}.json"
        if cfile.exists():
            res = json.loads(cfile.read_text(encoding="utf-8"))
        else:
            ctx.check_stop()
            a = audio[int(cs * asr.SAMPLE_RATE): int(ce * asr.SAMPLE_RATE)]
            raw = asr.transcribe_chunk(a, model_path, lang, word_ts, prev_text[-200:] if prev_text else None)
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
        ctx.progress("transcribe", k + 1, len(chunks))

    segments: list[dict[str, Any]] = []
    for k in range(len(chunks)):
        res = json.loads((chunk_dir / f"{k:04d}.json").read_text(encoding="utf-8"))
        segments.extend(s for s in res["segments"] if s["text"].strip())
    for i, s in enumerate(segments, 1):
        s["id"] = f"T{i:04d}"

    if want_diar:
        _diarize(ctx, audio, segments, wd, p)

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
    ctx.man.warnings["needs_review"] = {"segments": sum(s["needs_review"] for s in segments), "by_reason": counts}
    ctx.man.warnings["repetition"] = reps
    ctx.man.warnings["segments_total"] = len(segments)
    if reps:
        events.log("repeated sentences detected", level="warning", job_id=ctx.job.id, count=reps)

    outputs: dict[str, Path] = {}
    for fmt in formats:
        suffix, ext, fn = WRITERS[fmt]
        name = f"{inp.stem}{suffix}{ext}"
        if final:
            outputs[fmt] = ctx.write_final(ctx.out_dir / name, fn(segments))
        else:
            (wd / name).write_text(fn(segments), encoding="utf-8")
            outputs[fmt] = wd / name
    events.log("transcription finished", job_id=ctx.job.id, segments=len(segments),
               needs_review=ctx.man.warnings["needs_review"]["segments"])
    return outputs, lang


def _diarize(ctx: Ctx, audio, segments: list[dict[str, Any]], wd: Path, p: dict[str, Any]) -> None:
    from .transcribe.diarize import assign_speakers, diarize, pipeline_path

    turns_file = wd / "diarization.json"
    try:
        if turns_file.exists():
            turns = [tuple(t) for t in json.loads(turns_file.read_text(encoding="utf-8"))]
        else:
            ctx.progress("diarize", 0, 1)
            turns = diarize(audio, asr.SAMPLE_RATE, pipeline_path(ctx.cfg["transcribe"].get("diarization_model", "")
                                                                  or "pyannote-speaker-diarization-community-1"),
                            p.get("num_speakers"))
            turns_file.write_text(json.dumps(turns), encoding="utf-8")
        n = assign_speakers(segments, turns)
        ctx.man.warnings["speakers"] = n
        ctx.progress("diarize", 1, 1)
    except Exception as e:  # best effort: continue without speaker labels
        ctx.man.count("diarization_failed")
        events.log(f"speaker diarization skipped ({type(e).__name__}: {e})", level="warning", job_id=ctx.job.id)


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


# ------------------------------------------------------------------ TTS

def step_tts(ctx: Ctx, text_file: Path, p: dict[str, Any], wd: Path, lang: str, final_stem: str) -> Path:
    from . import tts

    wd = wd / "tts" if wd == ctx.work else wd
    wd.mkdir(parents=True, exist_ok=True)
    tcfg = ctx.cfg.get("tts", {})
    raw = text_file.read_text(encoding="utf-8-sig")
    if text_file.suffix.lower() in (".md", ".markdown"):
        raw = tts.md_to_speech_text(raw)
    sentences = tts.split_sentences(raw)
    if not sentences:
        raise ValueError("no text to speak")
    voice = tts.choose_voice(lang, p.get("voice") or None, p.get("tts_engine", "auto"))
    speed = float(p.get("speed", tcfg.get("speed", 1.0)))
    step = ctx.man.add_step("tts")
    step.engine = voice.engine
    step.model = {"name": "Kokoro-82M" if voice.engine == "kokoro" else "macOS say", "voice": voice.name}
    step.languages = {"target": langs.output_tag(lang)}
    step.options = {"speed": speed, "sentences": len(sentences), "format": p.get("audio_format", "mp3")}
    events.log("tts voice selected", job_id=ctx.job.id, engine=voice.engine, voice=voice.name)

    import numpy as np

    engine = None
    parts = []
    gap = np.zeros(int(tts.SAMPLE_RATE * float(tcfg.get("gap_s", 0.3))), dtype=np.float32)
    try:
        for i, sent in enumerate(sentences, 1):
            key = hashlib.sha1(f"{voice.engine}|{voice.name}|{speed}|{sent}".encode()).hexdigest()[:10]
            f = wd / f"{i:04d}-{key}.wav"
            if f.exists():
                audio = tts.read_audio(f)
            else:
                ctx.check_stop()
                if engine is None:
                    engine = tts.create_engine(voice)
                    engine.load()
                audio = engine.synth(sent, voice.name, speed)
                if audio.size == 0:
                    raise RuntimeError(f"TTS produced no audio for sentence {i}")
                tmp = f.with_suffix(".tmp.wav")
                tts.write_wav(tmp, audio)
                tmp.replace(f)
            parts.append(audio)
            ctx.progress("tts", i, len(sentences))
    finally:
        if engine is not None:
            engine.unload()
    full = np.concatenate([x for a in parts for x in (a, gap)][:-1])
    step.finish()
    ctx.man.warnings["tts_sentences"] = len(sentences)
    ctx.man.warnings["tts_segments"] = len(parts)

    fmt = p.get("audio_format", tcfg.get("format", "mp3"))
    tag = langs.output_tag(lang)
    wav_path = wd / f"{final_stem}_{tag}.wav"
    tts.write_wav(wav_path, full)
    target = unique_path(ctx.out_dir / f"{final_stem}_{tag}.{fmt}", ctx.overwrite)
    ctx.out_dir.mkdir(parents=True, exist_ok=True)
    if fmt == "mp3":
        tts.wav_to_mp3(wav_path, target)
    else:
        target.write_bytes(wav_path.read_bytes())
    ctx.man.add_output(target)
    events.log("tts finished", job_id=ctx.job.id, output=target.name, seconds=round(len(full) / tts.SAMPLE_RATE, 1))
    return target


# ------------------------------------------------------------------ pipelines

def run_pipeline(ctx: Ctx, inp: Path) -> None:
    p = ctx.job.params
    preset = p["preset"]
    if preset in PRESET_BY_NO:
        preset = PRESET_BY_NO[preset]
    if preset not in PRESETS:
        raise ValueError(f"unknown pipeline preset: {preset}")
    ctx.man.preset = preset
    ctx.man.job_type = f"pipeline:{preset}"

    if preset in ("video_to_subtitles", "audio_to_text"):
        fmt = "srt" if preset == "video_to_subtitles" else "txt"
        outs, detected = step_transcribe(ctx, inp, p, ctx.work / "1-transcribe", final=False, formats=[fmt])
        src = p.get("src") if p.get("src") not in (None, "", "auto") else detected
        if not src:
            raise ValueError("could not determine the source language")
        step_translate(ctx, outs[fmt], p, ctx.work / "2-translate", origin="text", name_src=inp,
                       out_ext=f".{fmt}", src_lang=src)
    elif preset == "meeting":
        q = dict(p)
        q["diarize"] = True if p.get("diarize") is None else bool(p["diarize"])
        step_transcribe(ctx, inp, q, ctx.work / "1-transcribe", final=True, formats=p.get("formats") or ["ts"])
    elif preset == "text_to_speech":
        from . import tts

        tts.choose_voice(p["tgt"], p.get("voice") or None, p.get("tts_engine", "auto"))  # fail before translating
        outs = step_translate(ctx, inp, p, ctx.work / "1-translate", origin="text", name_src=inp, final=False)
        step_tts(ctx, outs[0], p, ctx.work / "2-tts", lang=p["tgt"], final_stem=inp.stem)
    elif preset == "scan_to_text":
        text_path, origin = step_extract(ctx, inp, ctx.work / "1-extract")
        step_translate(ctx, text_path, p, ctx.work / "2-translate", origin=origin, name_src=inp,
                       out_ext="." + p.get("pdf_output", "txt"), fmt="pdf-text")
