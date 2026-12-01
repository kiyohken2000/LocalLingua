"""Plain text: translate paragraph by paragraph and keep the layout (spec 3.2)."""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from ..segment import Segment


@dataclass
class TextDocument:
    # parts: literal strings (layout) and Segment objects, in order
    parts: list[str | Segment] = field(default_factory=list)

    @property
    def segments(self) -> list[Segment]:
        return [p for p in self.parts if isinstance(p, Segment)]

    @classmethod
    def parse(cls, text: str, unit: str = "line") -> "TextDocument":
        doc = cls()
        n = 0
        if unit == "blank":
            # Blocks separated by blank lines; the separators are kept verbatim.
            pieces = re.split(r"(\n[ \t]*\n+)", text)
        else:
            pieces = re.split(r"(\n)", text)
        for piece in pieces:
            if piece == "" or piece.strip() == "":
                doc.parts.append(piece)
                continue
            # keep leading/trailing whitespace of the piece out of the segment
            m = re.match(r"^(\s*)(.*?)(\s*)$", piece, re.S)
            lead, body, trail = m.group(1), m.group(2), m.group(3)
            if lead:
                doc.parts.append(lead)
            n += 1
            doc.parts.append(Segment(id=f"P{n:03d}", kind="paragraph", source=body, text=body))
            if trail:
                doc.parts.append(trail)
        return doc

    def render(self) -> str:
        out = []
        for p in self.parts:
            if isinstance(p, Segment):
                out.append(p.translation if p.translation is not None else p.source)
            else:
                out.append(p)
        return "".join(out)
