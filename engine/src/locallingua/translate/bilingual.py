"""Bilingual file: source and draft translation side by side, per segment (spec 3.2)."""

from __future__ import annotations

from .segment import Segment


def render_bilingual(segments: list[Segment], title: str, src_tag: str, tgt_tag: str) -> str:
    out = [f"# {title} ({src_tag} → {tgt_tag})\n"]
    for s in segments:
        label = s.id
        if s.label:
            label += f" {s.label}"
        elif s.kind not in ("paragraph", "line"):
            label += f" {s.kind}"
        out.append(f"\n### [{label}]\n")
        for line in s.source.split("\n"):
            out.append(f"> {line}\n" if line else ">\n")
        out.append("\n")
        out.append((s.translation if s.translation is not None else "") + "\n")
        for w in s.warnings:
            if w.startswith("glossary-miss:"):
                out.append(f"<!-- {w} -->\n")
            elif w.startswith("placeholder-lost"):
                out.append(f"<!-- {w} (code/URL position may have moved) -->\n")
    return "".join(out)
