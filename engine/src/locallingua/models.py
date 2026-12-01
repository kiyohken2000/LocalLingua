"""Model catalog and first-time download (spec 2.3).

Downloading is the only time the engine goes online. It runs in its own
process (``locallingua models download ID``) with the Hugging Face Hub
temporarily allowed; every other command keeps ``HF_HUB_OFFLINE=1``.
Files go to ``<folder>.download`` first and are renamed when complete, so a
half-downloaded model is never mistaken for an installed one.
"""

from __future__ import annotations

import os
import shutil
import threading
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from . import events
from .config import models_dir


@dataclass(frozen=True)
class ModelSpec:
    id: str
    title: str
    purpose: str
    repo: str
    folder: str
    size_gb: float
    license: str
    license_url: str
    patterns: tuple[str, ...] | None = None
    recommended: bool = True
    gated: bool = False  # needs a Hugging Face token after accepting the terms on the website
    note: str = ""
    config_key: tuple[str, ...] = field(default_factory=tuple)


CATALOG: list[ModelSpec] = [
    ModelSpec("whisper-large-v3-turbo", "Whisper large-v3-turbo", "文字起こし（標準）",
              "mlx-community/whisper-large-v3-turbo", "whisper-large-v3-turbo", 1.61, "MIT",
              "https://github.com/openai/whisper/blob/main/LICENSE"),
    ModelSpec("whisper-large-v3", "Whisper large-v3", "文字起こし（品質重視）",
              "mlx-community/whisper-large-v3-mlx", "whisper-large-v3-mlx", 3.08, "MIT",
              "https://github.com/openai/whisper/blob/main/LICENSE", recommended=False),
    ModelSpec("plamo-3-translate-8b", "PLaMo 3 Translate 8B（MLX 4bit）", "翻訳（日英）",
              "pfnet/plamo-3-translate-8b-MLX-4bit", "plamo-3-translate-8b-MLX-4bit", 6.07,
              "PLaMo Community License", "https://plamo.preferredai.jp/info/plamo-community-license",
              note="商用利用（受託業務を含む）には事前の利用登録が必要です（売上10億円以下は無料）。"),
    ModelSpec("plamo-3-translate-2b", "PLaMo 3 Translate 2B（MLX 4bit）", "翻訳（日英・軽量）",
              "pfnet/plamo-3-translate-2b-MLX-4bit", "plamo-3-translate-2b-MLX-4bit", 2.42,
              "PLaMo Community License", "https://plamo.preferredai.jp/info/plamo-community-license",
              recommended=False, note="商用利用には事前の利用登録が必要です。"),
    ModelSpec("hy-mt3-7b", "Hy-MT3 7B（GGUF Q8_0）", "翻訳（その他の言語・OCR文）",
              "tencent/Hy-MT3-7B-GGUF", "Hy-MT3-7B-GGUF", 8.73, "Apache-2.0",
              "https://huggingface.co/tencent/Hy-MT3-7B-GGUF/blob/main/LICENSE.txt",
              patterns=("Hy-MT3-7B-Q8_0.gguf", "LICENSE.txt", "README.md")),
    ModelSpec("hy-mt3-1.8b", "Hy-MT3 1.8B（GGUF Q8_0）", "翻訳（その他の言語・軽量）",
              "tencent/Hy-MT3-1.8B-GGUF", "Hy-MT3-1.8B-GGUF", 1.91, "Apache-2.0",
              "https://huggingface.co/tencent/Hy-MT3-1.8B-GGUF", recommended=False,
              patterns=("Hy-MT3-1.8B-Q8_0.gguf", "LICENSE.txt", "README.md")),
    ModelSpec("kokoro", "Kokoro-82M", "音声化（TTS）", "mlx-community/Kokoro-82M-bf16", "Kokoro-82M-bf16", 0.39,
              "Apache-2.0", "https://huggingface.co/hexgrad/Kokoro-82M"),
    ModelSpec("pyannote-community-1", "pyannote speaker-diarization-community-1", "話者分け（任意）",
              "pyannote/speaker-diarization-community-1", "pyannote-speaker-diarization-community-1", 0.03,
              "CC-BY-4.0", "https://huggingface.co/pyannote/speaker-diarization-community-1",
              recommended=False, gated=True,
              note="Hugging Faceで利用規約に同意し、アクセストークンを入力する必要があります。"),
]
BY_ID = {m.id: m for m in CATALOG}


def installed(spec: ModelSpec) -> bool:
    return (models_dir() / spec.folder).is_dir()


def catalog_status() -> list[dict[str, Any]]:
    out = []
    for m in CATALOG:
        d = asdict(m)
        d["patterns"] = list(m.patterns) if m.patterns else None
        d.pop("config_key", None)
        d["installed"] = installed(m)
        out.append(d)
    return out


def hf_cli_token_path() -> Path:
    """Where `hf auth login` stores the token (HF_TOKEN_PATH / HF_HOME aware)."""
    if os.environ.get("HF_TOKEN_PATH"):
        return Path(os.environ["HF_TOKEN_PATH"]).expanduser()
    home = Path(os.environ.get("HF_HOME") or (Path.home() / ".cache" / "huggingface")).expanduser()
    return home / "token"


def hf_cli_token() -> str | None:
    p = hf_cli_token_path()
    try:
        t = p.read_text(encoding="utf-8").strip()
    except OSError:
        return None
    return t or None


def _dir_size(p: Path) -> int:
    total = 0
    for root, _, files in os.walk(p):
        for f in files:
            try:
                total += os.path.getsize(os.path.join(root, f))
            except OSError:
                pass
    return total


def download(model_id: str, token: str | None = None, use_cli_token: bool = False) -> Path:
    spec = BY_ID.get(model_id)
    if spec is None:
        raise ValueError(f"unknown model: {model_id}")
    if not token and use_cli_token:
        token = hf_cli_token()
        if not token:
            raise RuntimeError("Hugging Face CLI のログイン情報が見つかりません（hf auth login を実行してください）")
    final = models_dir() / spec.folder
    if final.is_dir():
        events.emit("model_download_done", model=model_id, already=True)
        return final
    partial = models_dir() / f"{spec.folder}.download"
    partial.mkdir(parents=True, exist_ok=True)

    # The only online operation: allow the Hub for this process only
    os.environ["HF_HUB_OFFLINE"] = "0"
    os.environ.pop("TRANSFORMERS_OFFLINE", None)
    from huggingface_hub import snapshot_download

    expected = int(spec.size_gb * 1e9)
    stop = threading.Event()

    def report() -> None:
        while not stop.wait(1.0):
            done = _dir_size(partial)
            events.emit("model_download_progress", model=model_id, done=done, total=expected)

    t = threading.Thread(target=report, daemon=True)
    t.start()
    events.emit("model_download_started", model=model_id, total=expected)
    try:
        snapshot_download(repo_id=spec.repo, local_dir=str(partial),
                          allow_patterns=list(spec.patterns) if spec.patterns else None,
                          token=token or None)
    except Exception as e:
        msg = str(e)
        if spec.gated and ("401" in msg or "403" in msg or "gated" in msg.lower() or "access" in msg.lower()):
            msg = "アクセスが許可されていません。Hugging Faceで利用規約に同意し、正しいトークンを入力してください。"
        raise RuntimeError(msg) from e
    finally:
        stop.set()
        t.join(timeout=2)
    shutil.rmtree(partial / ".cache", ignore_errors=True)
    partial.rename(final)
    events.emit("model_download_done", model=model_id, size=_dir_size(final))
    return final


def remove(model_id: str) -> None:
    spec = BY_ID[model_id]
    for p in (models_dir() / spec.folder, models_dir() / f"{spec.folder}.download"):
        if p.is_symlink():
            p.unlink()
        elif p.exists():
            shutil.rmtree(p)
