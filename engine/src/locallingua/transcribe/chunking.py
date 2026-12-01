"""Turn VAD speech regions into transcription chunks (resume unit, spec 4.2).

Chunks never contain a silence of ``split_gap_s`` or longer, so Whisper does
not see long silences (hallucination guard) and chunk borders fall in pauses
(sentences are not cut). A chunk that grows beyond ``max_chunk_s`` is split at
its widest internal pause.
"""

from __future__ import annotations


def plan_chunks(speech: list[tuple[float, float]], duration: float, split_gap_s: float = 3.0,
                max_chunk_s: float = 300.0, pad_s: float = 0.2) -> list[tuple[float, float]]:
    if not speech:
        return []
    groups: list[list[tuple[float, float]]] = [[speech[0]]]
    for s, e in speech[1:]:
        if s - groups[-1][-1][1] >= split_gap_s:
            groups.append([(s, e)])
        else:
            groups[-1].append((s, e))

    def split(group: list[tuple[float, float]]) -> list[list[tuple[float, float]]]:
        if group[-1][1] - group[0][0] <= max_chunk_s or len(group) == 1:
            return [group]
        # widest gap
        gaps = [(group[i + 1][0] - group[i][1], i) for i in range(len(group) - 1)]
        _, i = max(gaps)
        return split(group[: i + 1]) + split(group[i + 1:])

    chunks = []
    for g in groups:
        for part in split(g):
            start = max(0.0, part[0][0] - pad_s)
            end = min(duration, part[-1][1] + pad_s)
            chunks.append((round(start, 3), round(end, 3)))
    return chunks
