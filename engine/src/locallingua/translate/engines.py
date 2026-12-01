"""Translation engines behind one interface (spec 2.2.1).

``Engine.translate(segments, src, tgt, glossary, context, options)`` is the
shared entry point. Format handling (spec 3.2) never depends on the engine.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Iterable

from .. import langs
from ..config import models_dir
from .glossary import Glossary
from .llm import LlamaCppBackend, MLXBackend, Sampling, find_gguf
from .segment import Segment


@dataclass
class Options:
    form: str | None = None  # plain / polite (Japanese target only)
    origin: str = "text"  # text / ocr
    history_segments: int = 2
    max_new_tokens: int = 1024
    # Surrounding source text passed as context (chars before / after the segment).
    # Short segments such as headings and table cells are mistranslated without it.
    context_before_chars: int = 600
    context_after_chars: int = 200
    # (before, after) neighbouring segments as context instead of characters (srt: ±2 blocks)
    context_segments: tuple[int, int] | None = None
    extra: dict[str, Any] = field(default_factory=dict)


class EngineUnavailable(RuntimeError):
    pass


class Engine:
    name = "base"

    def model_info(self) -> dict[str, Any]:
        return {}

    def load(self) -> None: ...

    def unload(self) -> None: ...

    def translate_one(self, text: str, src: str, tgt: str, glossary: list[tuple[str, str]],
                      context: str | None, history: list[tuple[str, str]], options: Options) -> str:
        raise NotImplementedError

    def translate(self, segments: Iterable[Segment], src: str, tgt: str, glossary: Glossary | None,
                  context: str | None, options: Options,
                  history: list[tuple[str, str]] | None = None,
                  on_result: Callable[[Segment], None] | None = None) -> None:
        """Translate segments in order, filling ``segment.translation``.

        ``history`` seeds the previous (source, translation) pairs, e.g. when resuming.
        ``on_result`` is called after each segment (used to persist progress).
        """
        segments = list(segments)
        hist = list(history or [])
        for idx, seg in enumerate(segments):
            if seg.translation is not None:
                hist.append((seg.text, seg.translation))
                continue
            if not seg.needs_translation:
                seg.translation = seg.source
            else:
                pairs = glossary.matching(seg.source) if glossary else []
                ctx = build_context(segments, idx, context, options)
                raw = self.translate_one(seg.text, src, tgt, pairs, ctx,
                                         hist[-options.history_segments:] if options.history_segments else [],
                                         options)
                raw = clean_output(raw)
                hist.append((seg.text, raw))
                seg.translation = seg.restore(raw)
                for s, t in Glossary.misses(pairs, seg.translation):
                    seg.warnings.append(f"glossary-miss: {s}→{t}")
            if on_result:
                on_result(seg)


def build_context(segments: list[Segment], idx: int, user_context: str | None, options: Options) -> str | None:
    """User-supplied background plus the source text around the current segment."""
    parts = []
    if user_context:
        parts.append(user_context.strip())
    if options.context_segments:
        b, a = options.context_segments
        before = "\n".join(s.source for s in segments[max(0, idx - b):idx])
        after = "\n".join(s.source for s in segments[idx + 1:idx + 1 + a])
        if before or after:
            parts.append("\n".join(x for x in (before, "…", after) if x).strip("…\n"))
    elif options.context_before_chars > 0:
        before = "\n".join(s.source for s in segments[:idx])[-options.context_before_chars:]
        after = "\n".join(s.source for s in segments[idx + 1:])[:options.context_after_chars]
        if before or after:
            parts.append("\n".join(x for x in (before, "…", after) if x).strip("…\n"))
    return "\n\n".join(parts) or None


def clean_output(text: str) -> str:
    return text.strip()


# ---------------------------------------------------------------- echo (tests)

class EchoEngine(Engine):
    """Deterministic fake engine used by tests and dry runs. Applies glossary terms literally."""

    name = "echo"

    def model_info(self) -> dict[str, Any]:
        return {"name": "echo", "size": None, "quantization": None}

    def translate_one(self, text, src, tgt, glossary, context, history, options):
        out = text
        for s, t in glossary:
            out = out.replace(s, t)
        return f"[{tgt}] {out}"


# ---------------------------------------------------------------- PLaMo 3 Translate

PLAMO_STOPS = ["<|plamo:tag|>", "<|plamo:bos|>"]


def plamo_raw_prompt(text: str, src: str, tgt: str, glossary: list[tuple[str, str]], context: str | None,
                     history: list[tuple[str, str]], form: str | None) -> str:
    """PFML3 prompt identical to the model's chat_template.jinja (without the BOS token,
    which the runtime adds). Used when the runtime cannot apply the chat template."""
    s = langs.PLAMO_CODES[langs.normalize(src)]
    t = langs.PLAMO_CODES[langs.normalize(tgt)]
    parts = ["<|plamo:tag|>dataset<|plamo:msg|>translation"]
    if context:
        parts.append(f"<|plamo:tag|>context<|plamo:msg|>{context}")
    for hs, ht in history:
        parts.append(f"<|plamo:tag|>input<|plamo:key|>lang<|plamo:val|>{s}<|plamo:msg|>{hs}")
        parts.append(f"<|plamo:tag|>output<|plamo:key|>lang<|plamo:val|>{t}<|plamo:msg|>{ht}")
    if glossary:
        parts.append("<|plamo:tag|>glossary" + "".join(
            f"<|plamo:index|>{gs}<|plamo:item|>{gt}" for gs, gt in glossary))
    parts.append(f"<|plamo:tag|>input<|plamo:key|>lang<|plamo:val|>{s}<|plamo:msg|>{text}")
    parts.append(f"<|plamo:tag|>output<|plamo:key|>lang<|plamo:val|>{t}")
    if form and t == "ja":
        parts.append(f"<|plamo:key|>form<|plamo:val|>{form}")
    parts.append("<|plamo:msg|>")
    return "".join(parts)


class PlamoEngine(Engine):
    name = "plamo"

    def __init__(self, cfg: dict[str, Any]):
        self.size = cfg.get("size", "8b").lower()
        self.backend_name = cfg.get("backend", "mlx")
        self.quant = cfg.get("gguf_quant", "Q4_K_M")
        base = Path(cfg["path"]).expanduser() if cfg.get("path") else None
        if self.backend_name == "mlx":
            self.path = base or models_dir() / f"plamo-3-translate-{self.size}-MLX-4bit"
            self.backend = MLXBackend(self.path, trust_remote_code=True)
        else:
            d = base or models_dir() / f"plamo-3-translate-{self.size}-GGUF"
            self.path = find_gguf(d, self.quant) or d
            self.backend = LlamaCppBackend(self.path, n_ctx=int(cfg.get("n_ctx", 16384)))

    def model_info(self) -> dict[str, Any]:
        return {
            "name": "PLaMo 3 Translate",
            "size": self.size,
            "runtime": self.backend_name,
            "quantization": "4bit" if self.backend_name == "mlx" else self.quant,
            "file": self.path.name,
        }

    def load(self) -> None:
        if not self.path.exists():
            raise EngineUnavailable(f"PLaMo model not found: {self.path.name} (place it under the models folder)")
        self.backend.load()

    def unload(self) -> None:
        self.backend.unload()

    def translate_one(self, text, src, tgt, glossary, context, history, options):
        sampling = Sampling(temperature=0.0, max_tokens=options.max_new_tokens)
        form = options.form if langs.normalize(tgt) == "ja" else None
        if isinstance(self.backend, MLXBackend) and self.backend.has_chat_template():
            messages = []
            for hs, ht in history:
                messages += [{"role": "user", "content": hs}, {"role": "assistant", "content": ht}]
            messages.append({"role": "user", "content": text})
            kw: dict[str, Any] = {
                "target_lang": langs.PLAMO_CODES[langs.normalize(tgt)],
                "source_lang": langs.PLAMO_CODES[langs.normalize(src)],
            }
            if context:
                kw["context"] = context
            if glossary:
                kw["glossary"] = [{"source": s, "target": t} for s, t in glossary]
            if form:
                kw["form"] = form
            return self.backend.chat(messages, sampling, PLAMO_STOPS, **kw)
        prompt = plamo_raw_prompt(text, src, tgt, glossary, context, history, form)
        return self.backend.complete(prompt, sampling, PLAMO_STOPS)


# ---------------------------------------------------------------- Hy-MT3

FORM_STYLE = {
    "polite": "polite Japanese (desu/masu form)",
    "plain": "plain Japanese (da/dearu form)",
}


def hymt_prompt(text: str, src: str, tgt: str, glossary: list[tuple[str, str]], context: str | None,
                form: str | None, origin: str) -> str:
    """English-instruction prompt following the Hy-MT3 model card templates.

    TODO(stage 1 benchmark): compare with the card's Chinese-instruction templates
    and pin the exact wording.
    """
    target = langs.HYMT_NAMES[langs.normalize(tgt)]
    parts: list[str] = []
    if glossary:
        parts.append("Reference the following translations:\n"
                     + "\n".join(f"{s} translates to {t}" for s, t in glossary) + "\n")
    notes = []
    if form and langs.normalize(tgt) == "ja":
        notes.append(f"Note that the style of the translation must strictly follow [{FORM_STYLE[form]}].")
    if origin == "ocr":
        notes.append("The source text was produced by OCR and may contain recognition errors; "
                     "correct obvious OCR errors while translating.")
    if context:
        parts.append(f"[Background Information]\n{context}\n")
        parts.append(f"Please translate the following text into {target}, taking the provided background "
                     "information into consideration. Only output the translated result, without additional "
                     "explanation." + ("".join(" " + n for n in notes)))
        parts.append(f"[Source Text]\n{text}")
    else:
        parts.append(f"Translate the following text into {target}. Note that you only need to output the "
                     "translated result, without additional explanation." + ("".join(" " + n for n in notes))
                     + f"\n\n{text}")
    return "\n".join(parts)


class HymtEngine(Engine):
    name = "hymt"

    def __init__(self, cfg: dict[str, Any]):
        self.cfg = cfg
        self.size = cfg.get("size", "7B")
        self.backend_name = cfg.get("backend", "llamacpp")
        self.quant = cfg.get("gguf_quant", "Q8_0")
        base = Path(cfg["path"]).expanduser() if cfg.get("path") else None
        if self.backend_name == "mlx":
            self.path = base or models_dir() / f"Hy-MT3-{self.size}-MLX"
            self.backend = MLXBackend(self.path)
        else:
            d = base or models_dir() / f"Hy-MT3-{self.size}-GGUF"
            self.path = find_gguf(d, self.quant) or d
            self.backend = LlamaCppBackend(self.path, n_ctx=int(cfg.get("n_ctx", 8192)))

    def model_info(self) -> dict[str, Any]:
        return {
            "name": "Hy-MT3",
            "size": self.size,
            "runtime": self.backend_name,
            "quantization": self.quant if self.backend_name == "llamacpp" else "mlx",
            "file": self.path.name,
        }

    def load(self) -> None:
        if not self.path.exists():
            raise EngineUnavailable(f"Hy-MT3 model not found: {self.path.name} (place it under the models folder)")
        self.backend.load()

    def unload(self) -> None:
        self.backend.unload()

    def translate_one(self, text, src, tgt, glossary, context, history, options):
        prompt = hymt_prompt(text, src, tgt, glossary, context, options.form, options.origin)
        sampling = Sampling(
            temperature=float(self.cfg.get("temperature", 0.7)),
            top_p=float(self.cfg.get("top_p", 0.6)),
            top_k=int(self.cfg.get("top_k", 20)),
            repetition_penalty=float(self.cfg.get("repetition_penalty", 1.05)),
            max_tokens=options.max_new_tokens,
        )
        out = self.backend.chat([{"role": "user", "content": prompt}], sampling)
        # Drop a thinking block if the template produced one
        return re.sub(r"<think>.*?</think>", "", out, flags=re.S)


# ---------------------------------------------------------------- factory / routing

def create_engine(name: str, cfg: dict[str, Any]) -> Engine:
    if name == "plamo":
        return PlamoEngine(cfg["engines"]["plamo"])
    if name == "hymt":
        return HymtEngine(cfg["engines"]["hymt"])
    if name == "echo":
        return EchoEngine()
    raise ValueError(f"unknown engine: {name}")


def route(src: str, tgt: str, cfg: dict[str, Any], origin: str = "text", explicit: str | None = None) -> tuple[str, str]:
    """Return (engine name, reason). Spec 2.2.1 routing table."""
    if explicit and explicit != "auto":
        return explicit, "explicit"
    r = cfg["translate"]["routing"]
    if origin == "ocr":
        return r.get("ocr_engine", "hymt"), "ocr-text"
    pivots = {langs.normalize(x) for x in r.get("plamo_pivot_langs", ["ja", "en"])}
    s, t = langs.normalize(src), langs.normalize(tgt)
    if r.get("plamo_enabled", True) and langs.plamo_supports(s) and langs.plamo_supports(t) and (s in pivots or t in pivots):
        return "plamo", "plamo-pair"
    if not langs.hymt_supports(s) or not langs.hymt_supports(t):
        raise ValueError(f"language pair not supported by any engine: {src} → {tgt}")
    return "hymt", "default"
