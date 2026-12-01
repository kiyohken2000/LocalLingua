"""``needs_review`` judgement for transcription segments (spec 3.1).

This is a hint, not a guarantee: Whisper can be confidently wrong on names and
numbers, so segments without the flag are not guaranteed to be correct.
"""

from __future__ import annotations

import re
from typing import Any


# Phrases Whisper is known to produce on silence or noise (from subtitle-heavy training data)
KNOWN_HALLUCINATIONS = [
    "ご視聴ありがとうございました", "ご清聴ありがとうございました", "チャンネル登録", "字幕作成",
    "thank you for watching", "thanks for watching", "please subscribe", "subtitles by",
    "谢谢观看", "请不吝点赞", "시청해 주셔서 감사합니다",
]
# More characters per second than anyone can speak (CJK counts each character)
MAX_CHARS_PER_SECOND = 25.0


def _norm(text: str) -> str:
    return re.sub(r"[\s、。,.!?！？「」]", "", text).casefold()


def assess(segments: list[dict[str, Any]], th: dict[str, float]) -> int:
    """Fill ``needs_review`` and ``review_reasons`` in place. Returns the number of repetitions found."""
    repetitions = 0
    prev = None
    for seg in segments:
        reasons: list[str] = []
        if seg.get("avg_logprob") is not None and seg["avg_logprob"] < th["min_avg_logprob"]:
            reasons.append("low_confidence")
        if seg.get("no_speech_prob") is not None and seg["no_speech_prob"] > th["max_no_speech_prob"]:
            reasons.append("no_speech")
        if seg.get("compression_ratio") is not None and seg["compression_ratio"] > th["max_compression_ratio"]:
            reasons.append("high_compression")
        words = seg.get("words") or []
        low = [w for w in words if w.get("probability") is not None and w["probability"] < th["min_word_prob"]]
        if low:
            reasons.append("low_word_prob")
            seg["low_prob_words"] = [w["word"].strip() for w in low]
        text = seg.get("text", "")
        low = text.casefold()
        if any(h in low for h in KNOWN_HALLUCINATIONS):
            reasons.append("known_hallucination")
        if seg.get("start") is not None and seg.get("end") is not None:
            dur = seg["end"] - seg["start"]
            chars = len(re.sub(r"\s", "", text))
            if chars and (dur <= 0 or chars / dur > MAX_CHARS_PER_SECOND):
                reasons.append("implausible_timing")
        cur = _norm(text)
        if cur and prev is not None and cur == prev["_norm"]:
            reasons.append("repetition")
            if "repetition" not in prev["review_reasons"]:
                prev["review_reasons"].append("repetition")
                prev["needs_review"] = True
            repetitions += 1
        seg["review_reasons"] = reasons
        seg["needs_review"] = bool(reasons)
        seg["_norm"] = cur
        prev = seg
    for seg in segments:
        seg.pop("_norm", None)
    return repetitions


def reason_counts(segments: list[dict[str, Any]]) -> dict[str, int]:
    out: dict[str, int] = {}
    for s in segments:
        for r in s.get("review_reasons", []):
            out[r] = out.get(r, 0) + 1
    return out
