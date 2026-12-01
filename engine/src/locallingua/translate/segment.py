"""Translation unit shared by all formats and engines."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Protocol


@dataclass
class Segment:
    id: str  # e.g. "P012" or "S042"
    kind: str  # paragraph / heading / list / table / quote / line / block
    source: str  # original text exactly as in the input (used for the bilingual file)
    text: str  # text sent to the engine (protected spans replaced by placeholders)
    protected: list[str] = field(default_factory=list)
    label: str = ""  # extra label for the bilingual heading (e.g. srt timecode)
    translation: str | None = None
    warnings: list[str] = field(default_factory=list)

    @property
    def needs_translation(self) -> bool:
        stripped = PLACEHOLDER_RE.sub("", self.text)
        return bool(re.search(r"\w", stripped))

    def restore(self, translated: str) -> str:
        """Put protected spans back. Missing placeholders are reported as warnings."""
        out = translated
        for i, original in enumerate(self.protected):
            ph = placeholder(i)
            if ph in out:
                out = out.replace(ph, original, 1)
            else:
                self.warnings.append(f"placeholder-lost:{i}")
                out = out.rstrip() + " " + original
        return out


def placeholder(i: int) -> str:
    return f"⟦{i}⟧"


PLACEHOLDER_RE = re.compile(r"⟦\d+⟧")


class Document(Protocol):
    segments: list[Segment]

    def render(self) -> str:
        """Rebuild the document using ``segment.translation`` (falls back to source)."""
        ...
