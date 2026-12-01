"""Text to speech (spec 3.3): Kokoro-82M via mlx-audio, macOS ``say`` as fallback.

Text is split into sentences; each sentence is synthesized separately (resume
unit) and the results are joined with a short silence into one file.
"""

from __future__ import annotations

import re
import shutil
import subprocess
import tempfile
import wave
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from . import langs
from .config import models_dir

SAMPLE_RATE = 24000

# Kokoro language codes and default voices (verified ones are used first)
KOKORO_LANGS: dict[str, tuple[str, str]] = {
    "en": ("a", "af_heart"),
    "en-US": ("a", "af_heart"),
    "en-GB": ("b", "bf_emma"),
    "ja": ("j", "jf_alpha"),
    "zh-Hans": ("z", "zf_xiaobei"),
    "es": ("e", "ef_dora"),
    "fr": ("f", "ff_siwis"),
    "hi": ("h", "hf_alpha"),
    "it": ("i", "if_sara"),
    "pt": ("p", "pf_dora"),
    "pt-BR": ("p", "pf_dora"),
}


class TTSUnsupported(RuntimeError):
    pass


# ------------------------------------------------------------------ text preparation

def md_to_speech_text(text: str) -> str:
    """Drop what should not be read aloud: code, URLs, images, markup symbols."""
    text = re.sub(r"^(```|~~~).*?^\1\s*$", "", text, flags=re.M | re.S)  # fenced code
    text = re.sub(r"^(?: {4}|\t).*$", "", text, flags=re.M)  # indented code
    text = re.sub(r"`[^`]*`", "", text)  # inline code
    text = re.sub(r"!\[[^\]]*\]\([^)]*\)", "", text)  # images
    text = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", text)  # links -> text
    text = re.sub(r"<[^>]+>", "", text)  # html
    text = re.sub(r"https?://\S+", "", text)  # bare urls
    text = re.sub(r"^\s{0,3}#{1,6}\s*", "", text, flags=re.M)  # heading marks
    text = re.sub(r"^\s*([-*+]|\d+[.)])\s+", "", text, flags=re.M)  # list marks
    text = re.sub(r"^\s*>\s?", "", text, flags=re.M)  # quotes
    text = re.sub(r"^\s*\|?\s*:?-{3,}.*$", "", text, flags=re.M)  # table separators
    text = text.replace("|", "、")
    text = re.sub(r"(\*\*|__|\*|_|~~)(\S.*?\S|\S)\1", r"\2", text)  # emphasis
    text = re.sub(r"^\s*([-*_]\s*){3,}$", "", text, flags=re.M)  # rules
    return text


def split_sentences(text: str) -> list[str]:
    out: list[str] = []
    for para in re.split(r"\n\s*\n|\n", text):
        para = para.strip()
        if not para:
            continue
        parts = re.split(r"(?<=[。！？!?])|(?<=[.;:])\s+(?=[A-Z0-9\"'(])", para)
        for p in parts:
            p = (p or "").strip()
            if p and re.search(r"\w", p):
                out.append(p)
    return out


# ------------------------------------------------------------------ engines

@dataclass
class Voice:
    engine: str  # kokoro / say
    name: str
    lang: str


def say_voices() -> list[tuple[str, str]]:
    """(voice name, locale) pairs from ``say -v ?``."""
    if not shutil.which("say"):
        return []
    out = subprocess.run(["say", "-v", "?"], capture_output=True, text=True).stdout
    res = []
    for line in out.splitlines():
        m = re.match(r"^(.+?)\s+([a-z]{2,3}_[A-Z0-9]{2,3})\s+#", line)
        if m:
            res.append((m.group(1).strip(), m.group(2)))
    return res


def kokoro_path() -> Path:
    return models_dir() / "Kokoro-82M-bf16"


def choose_voice(lang: str, preferred: str | None = None, engine: str = "auto") -> Voice:
    tag = langs.output_tag(lang)
    norm = langs.normalize(lang)
    if engine in ("auto", "kokoro") and kokoro_path().exists():
        k = KOKORO_LANGS.get(tag) or KOKORO_LANGS.get(norm)
        if k:
            return Voice("kokoro", preferred or k[1], tag)
    if engine in ("auto", "say"):
        base = norm.split("-")[0]
        for name, loc in say_voices():
            if loc.split("_")[0] == base:
                if preferred and preferred != name:
                    continue
                return Voice("say", name, tag)
    raise TTSUnsupported(f"no TTS voice available for language: {lang}")


def _use_bundled_espeak() -> None:
    """Point phonemizer at the espeak-ng shipped in the espeakng-loader wheel (no Homebrew needed).
    Must run before misaki is imported: misaki otherwise looks for a Homebrew path."""
    try:
        import espeakng_loader
        from phonemizer.backend.espeak.wrapper import EspeakWrapper
    except ImportError:
        return
    if not EspeakWrapper._ESPEAK_LIBRARY:
        EspeakWrapper.set_library(espeakng_loader.get_library_path())
    try:
        EspeakWrapper.set_data_path(espeakng_loader.get_data_path())
    except Exception:
        pass


class KokoroEngine:
    def __init__(self, lang: str):
        self.lang_code = (KOKORO_LANGS.get(lang) or KOKORO_LANGS[langs.normalize(lang)])[0]
        self.model = None

    def load(self) -> None:
        _use_bundled_espeak()
        from mlx_audio.tts.utils import load_model

        self.model = load_model(str(kokoro_path()))

    def unload(self) -> None:
        self.model = None
        import gc

        gc.collect()

    def synth(self, text: str, voice: str, speed: float):
        import numpy as np

        chunks = []
        for r in self.model.generate(text=text, voice=voice, speed=speed, lang_code=self.lang_code):
            chunks.append(np.asarray(r.audio, dtype=np.float32).reshape(-1))
        return np.concatenate(chunks) if chunks else np.zeros(0, dtype=np.float32)


class SayEngine:
    def load(self) -> None: ...

    def unload(self) -> None: ...

    def synth(self, text: str, voice: str, speed: float):
        rate = int(175 * speed)
        with tempfile.TemporaryDirectory() as td:
            aiff = Path(td) / "s.aiff"
            txt = Path(td) / "s.txt"
            txt.write_text(text, encoding="utf-8")
            subprocess.run(["say", "-v", voice, "-r", str(rate), "-o", str(aiff), "-f", str(txt)], check=True)
            return read_audio(aiff)


def read_audio(path: Path):
    from .audio import decode

    return decode(path, SAMPLE_RATE)


def write_wav(path: Path, audio) -> None:
    import numpy as np

    pcm = (np.clip(audio, -1, 1) * 32767).astype("<i2")
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SAMPLE_RATE)
        w.writeframes(pcm.tobytes())


def wav_to_mp3(wav: Path, mp3: Path) -> None:
    from .audio import encode_mp3

    encode_mp3(read_audio(wav), SAMPLE_RATE, mp3)


def create_engine(voice: Voice):
    return KokoroEngine(voice.lang) if voice.engine == "kokoro" else SayEngine()


def capabilities() -> dict[str, Any]:
    """Which languages each TTS engine can speak (for the UI)."""
    say_langs = sorted({loc.split("_")[0] for _, loc in say_voices()})
    return {
        "kokoro": sorted(KOKORO_LANGS) if kokoro_path().exists() else [],
        "say": say_langs,
    }
