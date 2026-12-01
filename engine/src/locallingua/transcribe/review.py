"""``needs_review`` judgement for transcription segments (spec 3.1).

This is a hint, not a guarantee: Whisper can be confidently wrong on names and
numbers, so segments without the flag are not guaranteed to be correct.
"""

from __future__ import annotations

import re
from typing import Any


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
        cur = _norm(seg.get("text", ""))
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
