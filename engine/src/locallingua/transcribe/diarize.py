"""Speaker diarization with pyannote.audio (best effort, spec 3.1).

The pipeline is loaded from a local folder under the models dir (placed once;
the Hugging Face model requires accepting its terms). Each transcript segment
gets the speaker with the largest time overlap, labelled 話者A, 話者B, ...
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from ..config import models_dir

DEFAULT_PIPELINE = "pyannote-speaker-diarization-community-1"


def pipeline_path(name: str = DEFAULT_PIPELINE) -> Path:
    p = Path(name).expanduser()
    return p if p.is_absolute() else models_dir() / name


def diarize(audio, sample_rate: int, path: Path, num_speakers: int | None = None) -> list[tuple[float, float, str]]:
    import torch
    from pyannote.audio import Pipeline

    if not path.exists():
        raise FileNotFoundError(f"diarization model not found: {path.name}")
    pipe = Pipeline.from_pretrained(str(path))
    try:
        pipe.to(torch.device("mps"))
    except Exception:
        pass
    wav = torch.from_numpy(audio).unsqueeze(0)
    kw = {"num_speakers": num_speakers} if num_speakers else {}
    out = pipe({"waveform": wav, "sample_rate": sample_rate}, **kw)
    ann = getattr(out, "speaker_diarization", out)  # pyannote 4 returns an output object
    return [(float(turn.start), float(turn.end), str(spk)) for turn, _, spk in ann.itertracks(yield_label=True)]


def assign_speakers(segments: list[dict[str, Any]], turns: list[tuple[float, float, str]],
                    label_prefix: str = "話者") -> int:
    """Set ``speaker`` on each segment; returns the number of distinct speakers."""
    order: dict[str, str] = {}
    for seg in segments:
        best, best_ov = None, 0.0
        for s, e, spk in turns:
            ov = min(seg["end"], e) - max(seg["start"], s)
            if ov > best_ov:
                best, best_ov = spk, ov
        if best is None:
            continue
        if best not in order:
            order[best] = f"{label_prefix}{chr(ord('A') + len(order))}" if len(order) < 26 else f"{label_prefix}{len(order) + 1}"
        seg["speaker"] = order[best]
    return len(order)
