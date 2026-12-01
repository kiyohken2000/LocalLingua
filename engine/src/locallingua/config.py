"""Paths and settings.

Settings are read from ``<app home>/config.toml`` and merged over DEFAULTS.
The app home is ``~/Library/Application Support/LocalLingua`` unless the
environment variable ``LOCALLINGUA_HOME`` points elsewhere (used by tests).
"""

from __future__ import annotations

import copy
import os
import tomllib
from pathlib import Path
from typing import Any


def app_home() -> Path:
    env = os.environ.get("LOCALLINGUA_HOME")
    if env:
        return Path(env).expanduser()
    return Path.home() / "Library" / "Application Support" / "LocalLingua"


def models_dir() -> Path:
    return app_home() / "models"


def queue_db_path() -> Path:
    return app_home() / "queue.db"


DEFAULTS: dict[str, Any] = {
    "output": {
        # "" means: <input folder>/output
        "dir": "",
        "overwrite": False,
    },
    "translate": {
        # Routing rule (spec 2.2.1)
        "routing": {
            # PLaMo is used when both languages are PLaMo-supported and one side is in this list
            "plamo_pivot_langs": ["ja", "en"],
            # Text that came from OCR goes to this engine
            "ocr_engine": "hymt",
            # If PLaMo cannot run on this machine, set to false to send everything to Hy-MT3
            "plamo_enabled": True,
        },
        "bilingual": True,
        # txt segmentation unit: "line" (each non-empty line) or "blank" (blocks separated by blank lines)
        "txt_unit": "line",
        # Number of previous translated segments passed as history/context
        "history_segments": 2,
        # Surrounding source text given to the engine as context
        "context_before_chars": 600,
        "context_after_chars": 200,
        "max_new_tokens": 1024,
        # srt: neighbouring blocks given as context
        "srt_context_blocks": 2,
    },
    "ocr": {
        "binary": "",  # "" = search <app home>/bin, the repo build folder and PATH
        "languages": ["ja", "en"],
    },
    "tts": {
        "format": "mp3",  # mp3 | wav
        "speed": 1.0,
        "gap_s": 0.3,
    },
    "watch": {
        "inbox": "",
        "outbox": "",
        "src": "ja",
        "tgt": "en",
        "stable_seconds": 10,
        "poll_seconds": 2,
        "read_retries": 3,
        # file extension -> job ("translate", "transcribe", "tts" or "pipeline:<preset>")
        "defaults": {
            ".mp4": "pipeline:video_to_subtitles", ".mov": "pipeline:video_to_subtitles",
            ".mp3": "transcribe", ".wav": "transcribe", ".m4a": "transcribe",
            ".pdf": "pipeline:scan_to_text",
            ".txt": "translate", ".md": "translate", ".srt": "translate",
        },
    },
    "engines": {
        "plamo": {
            "size": "8b",
            "backend": "mlx",  # mlx | llamacpp
            "path": "",  # explicit model path; "" = derived from size/backend under models dir
            "gguf_quant": "Q4_K_M",
        },
        "hymt": {
            "size": "7B",
            "backend": "llamacpp",  # llamacpp | mlx
            "path": "",
            "gguf_quant": "Q8_0",
            "temperature": 0.7,
            "top_p": 0.6,
            "top_k": 20,
            "repetition_penalty": 1.05,
            "n_ctx": 8192,
        },
    },
    "transcribe": {
        "model": "large-v3-turbo",  # large-v3-turbo | large-v3
        "word_timestamps": True,
        "formats": ["txt", "srt"],
        # folder under the models dir (pyannote pipeline, placed once after accepting its terms)
        "diarization_model": "pyannote-speaker-diarization-community-1",
        "vad": {
            "threshold": 0.5,
            "min_silence_ms": 300,
            "speech_pad_ms": 200,
            # Chunks are split at silences at least this long
            "split_gap_s": 3.0,
            "max_chunk_s": 300.0,
        },
        # needs_review thresholds (initial values; tuned with testdata/06, 07)
        "review": {
            "min_avg_logprob": -0.8,
            "max_no_speech_prob": 0.6,
            "max_compression_ratio": 2.4,
            "min_word_prob": 0.35,
        },
    },
}


def _merge(base: dict, override: dict) -> dict:
    out = copy.deepcopy(base)
    for k, v in override.items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _merge(out[k], v)
        else:
            out[k] = v
    return out


def load_config(path: Path | None = None) -> dict[str, Any]:
    path = path or (app_home() / "config.toml")
    if path.exists():
        with path.open("rb") as f:
            return _merge(DEFAULTS, tomllib.load(f))
    return copy.deepcopy(DEFAULTS)


def apply_offline_env() -> None:
    """Spec 5: no network access, no telemetry from dependencies."""
    for k, v in {
        "HF_HUB_OFFLINE": "1",
        "TRANSFORMERS_OFFLINE": "1",
        "HF_HUB_DISABLE_TELEMETRY": "1",
        "HF_HUB_DISABLE_IMPLICIT_TOKEN": "1",
        "DO_NOT_TRACK": "1",
        "TOKENIZERS_PARALLELISM": "false",
    }.items():
        os.environ.setdefault(k, v)


def _toml_value(v: Any) -> str:
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (int, float)):
        return repr(v)
    if isinstance(v, str):
        return '"' + v.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n") + '"'
    if isinstance(v, (list, tuple)):
        return "[" + ", ".join(_toml_value(x) for x in v) + "]"
    if isinstance(v, dict):
        return "{ " + ", ".join(f"{_toml_key(k)} = {_toml_value(x)}" for k, x in v.items()) + " }"
    raise TypeError(f"cannot write {type(v).__name__} to TOML")


def _toml_key(k: str) -> str:
    import re

    return k if re.fullmatch(r"[A-Za-z0-9_-]+", k) else _toml_value(k)


def dump_toml(data: dict[str, Any]) -> str:
    """Minimal TOML writer for the settings file (tables of scalars, lists and inline tables)."""
    lines: list[str] = []

    def table(prefix: str, d: dict[str, Any]) -> None:
        scalars = {k: v for k, v in d.items() if not isinstance(v, dict)}
        subs = {k: v for k, v in d.items() if isinstance(v, dict) and k not in scalars}
        if scalars:
            if prefix:
                lines.append(f"[{prefix}]")
            for k, v in scalars.items():
                lines.append(f"{_toml_key(k)} = {_toml_value(v)}")
            lines.append("")
        for k, v in subs.items():
            table(f"{prefix}.{_toml_key(k)}" if prefix else _toml_key(k), v)

    table("", data)
    return "\n".join(lines)


def save_config_overrides(overrides: dict[str, Any], path: Path | None = None) -> None:
    """Merge ``overrides`` into the user's config.toml (only user-set values are stored)."""
    path = path or (app_home() / "config.toml")
    current: dict[str, Any] = {}
    if path.exists():
        with path.open("rb") as f:
            current = tomllib.load(f)
    merged = _merge(current, overrides)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(dump_toml(merged), encoding="utf-8")
    tmp.replace(path)
