"""Audio loading, VAD and Whisper wrappers. Heavy imports are lazy."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path
from typing import Any

from ..config import models_dir

SAMPLE_RATE = 16000

WHISPER_MODELS = {
    # setting value -> folder under the models dir (Hugging Face repo in comments)
    "large-v3-turbo": "whisper-large-v3-turbo",  # mlx-community/whisper-large-v3-turbo
    "large-v3": "whisper-large-v3-mlx",  # mlx-community/whisper-large-v3-mlx
}


class AudioError(RuntimeError):
    pass


def load_audio(path: Path):
    """Decode any audio/video file to mono float32 16 kHz with ffmpeg."""
    import numpy as np

    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise AudioError("ffmpeg not found (install with: brew install ffmpeg)")
    cmd = [ffmpeg, "-nostdin", "-threads", "0", "-i", str(path), "-vn", "-f", "s16le", "-ac", "1",
           "-acodec", "pcm_s16le", "-ar", str(SAMPLE_RATE), "-loglevel", "error", "-"]
    proc = subprocess.run(cmd, capture_output=True)
    if proc.returncode != 0:
        raise AudioError(f"ffmpeg failed to decode the input ({proc.stderr.decode(errors='replace')[-300:]})")
    return np.frombuffer(proc.stdout, np.int16).flatten().astype(np.float32) / 32768.0


def detect_speech(audio, vad_cfg: dict[str, Any]) -> list[tuple[float, float]]:
    import torch
    from silero_vad import get_speech_timestamps, load_silero_vad

    model = load_silero_vad()
    ts = get_speech_timestamps(
        torch.from_numpy(audio), model, sampling_rate=SAMPLE_RATE,
        threshold=float(vad_cfg.get("threshold", 0.5)),
        min_silence_duration_ms=int(vad_cfg.get("min_silence_ms", 300)),
        speech_pad_ms=int(vad_cfg.get("speech_pad_ms", 200)),
        return_seconds=True,
    )
    return [(float(t["start"]), float(t["end"])) for t in ts]


def whisper_path(model: str) -> Path:
    folder = WHISPER_MODELS.get(model, model)
    p = Path(folder).expanduser()
    return p if p.is_absolute() else models_dir() / folder


def transcribe_chunk(audio, model_path: Path, language: str | None, word_timestamps: bool,
                     initial_prompt: str | None) -> dict[str, Any]:
    import mlx_whisper

    return mlx_whisper.transcribe(
        audio,
        path_or_hf_repo=str(model_path),
        language=language,
        word_timestamps=word_timestamps,
        initial_prompt=initial_prompt,
        condition_on_previous_text=True,
        verbose=None,
    )
