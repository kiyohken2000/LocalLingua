"""Transcript output formats (spec 3.1)."""

from __future__ import annotations

from typing import Any


def _hms(t: float, sep: str = ",", ms: bool = True) -> str:
    total_ms = int(round(t * 1000))
    h, rem = divmod(total_ms, 3_600_000)
    m, rem = divmod(rem, 60_000)
    s, millis = divmod(rem, 1000)
    if not ms:
        return f"{h:02d}:{m:02d}:{s:02d}"
    return f"{h:02d}:{m:02d}:{s:02d}{sep}{millis:03d}"


def _text(seg: dict[str, Any]) -> str:
    text = seg["text"].strip()
    if seg.get("speaker"):
        text = f"[{seg['speaker']}] {text}"
    return text


def to_txt(segments: list[dict[str, Any]]) -> str:
    return "".join(_text(s) + "\n" for s in segments)


def to_ts_txt(segments: list[dict[str, Any]]) -> str:
    return "".join(f"[{_hms(s['start'], ms=False)}] {_text(s)}\n" for s in segments)


def to_srt(segments: list[dict[str, Any]]) -> str:
    out = []
    for i, s in enumerate(segments, 1):
        out.append(f"{i}\n{_hms(s['start'])} --> {_hms(s['end'])}\n{_text(s)}\n")
    return "\n".join(out)


def to_vtt(segments: list[dict[str, Any]]) -> str:
    out = ["WEBVTT\n"]
    for s in segments:
        out.append(f"{_hms(s['start'], '.')} --> {_hms(s['end'], '.')}\n{_text(s)}\n")
    return "\n".join(out)


WRITERS = {
    "txt": ("", ".txt", to_txt),
    "ts": ("_ts", ".txt", to_ts_txt),
    "srt": ("", ".srt", to_srt),
    "vtt": ("", ".vtt", to_vtt),
}
