"""SubRip subtitles: keep numbers and timecodes, translate only the text (spec 3.2).

Each block is one segment. Neighbouring blocks (default ±2) are given as context;
only the block itself is translated. Lines longer than the per-language limit are
reported as warnings (no automatic re-wrapping).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from ..segment import Segment

_TIME = re.compile(r"^\s*(\d{1,2}:\d{2}:\d{2}[,.]\d{1,3})\s*-->\s*(\d{1,2}:\d{2}:\d{2}[,.]\d{1,3})(.*)$")

# Max characters per line (spec 3.2 initial values); other languages fall back to the Latin value
LINE_LIMITS = {"ja": 16, "zh-Hans": 16, "zh-Hant": 16, "ko": 18}
DEFAULT_LINE_LIMIT = 42


@dataclass
class Block:
    number: str
    timing: str  # full timing line as in the source
    segment: Segment


@dataclass
class SrtDocument:
    blocks: list[Block] = field(default_factory=list)
    target_cjk: bool = False
    newline: str = "\n"

    @property
    def segments(self) -> list[Segment]:
        return [b.segment for b in self.blocks]

    @classmethod
    def parse(cls, text: str) -> "SrtDocument":
        doc = cls(newline="\r\n" if "\r\n" in text else "\n")
        text = text.replace("\r\n", "\n").replace("\r", "\n").strip("\n")
        for n, raw in enumerate(re.split(r"\n[ \t]*\n+", text), 1):
            lines = raw.split("\n")
            if len(lines) >= 2 and _TIME.match(lines[1]):
                number, timing, body = lines[0].strip(), lines[1].strip(), lines[2:]
            elif _TIME.match(lines[0]):  # block without a number
                number, timing, body = "", lines[0].strip(), lines[1:]
            else:
                raise ValueError(f"invalid srt block #{n}")
            m = _TIME.match(timing)
            source = "\n".join(body)
            seg_id = f"S{int(number):03d}" if number.isdigit() else f"S{n:03d}"
            label = f"{m.group(1)} --> {m.group(2)}"
            # Lines of one subtitle are one sentence: translate them joined
            text_for_engine = " ".join(l.strip() for l in body if l.strip())
            doc.blocks.append(Block(number, timing, Segment(id=seg_id, kind="subtitle", source=source,
                                                              text=text_for_engine, label=label)))
        return doc

    def render(self) -> str:
        out = []
        for b in self.blocks:
            s = b.segment
            body = s.translation if s.translation is not None else s.source
            head = f"{b.number}\n{b.timing}" if b.number else b.timing
            out.append(f"{head}\n{body.strip()}\n")
        return self.newline.join(o.replace("\n", self.newline) for o in out)

    def check_line_lengths(self, tgt: str) -> int:
        """Add ``srt-line-too-long`` warnings; returns the number of blocks over the limit."""
        limit = LINE_LIMITS.get(tgt, DEFAULT_LINE_LIMIT)
        n = 0
        for b in self.blocks:
            s = b.segment
            if s.translation is None:
                continue
            longest = max((len(l) for l in s.translation.split("\n")), default=0)
            if longest > limit:
                s.warnings.append(f"srt-line-too-long: {longest}>{limit}")
                n += 1
        return n
