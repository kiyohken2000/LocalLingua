"""Markdown: parse to an AST and translate only text blocks (spec 3.2).

Translated: heading text, paragraphs (including inside list items and block
quotes), table cells, link text.
Kept as is: fenced/indented code blocks, inline code, URLs, images, HTML,
reference definitions, front matter-like blocks, horizontal rules.

The source is rebuilt line by line: each text block's lines are replaced by a
single line made of the original line prefix (``## ``, ``- ``, ``> ``,
indentation...) followed by the translation.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from markdown_it import MarkdownIt

from ..segment import Segment, placeholder

# Order matters: earlier patterns win.
_PROTECT = re.compile(
    r"(?P<code>(`+)[\s\S]*?(?<!`)\2(?!`))"
    r"|(?P<image>!\[[^\]]*\]\([^)]*\))"
    r"|(?P<dest>\]\([^)]*\))"
    r"|(?P<refl>\]\[[^\]]*\])"
    r"|(?P<autolink><(?:https?|mailto|ftp):[^>\s]+>)"
    r"|(?P<html></?[A-Za-z][^>]*>)"
    r"|(?P<url>https?://[^\s)<>]+)"
)

_PREFIX_OK = re.compile(r"^[\s>#*+\-0-9.)]*$")


def protect(text: str) -> tuple[str, list[str]]:
    protected: list[str] = []

    def repl(m: re.Match) -> str:
        s = m.group(0)
        if m.group("dest") or m.group("refl"):
            # keep the closing bracket of the link text visible to the model
            protected.append(s[1:])
            return "]" + placeholder(len(protected) - 1)
        protected.append(s)
        return placeholder(len(protected) - 1)

    return _PROTECT.sub(repl, text), protected


@dataclass
class _Edit:
    start: int  # first line index
    end: int  # exclusive
    segments: list[Segment]
    # builds the replacement text from translated strings
    build: callable


@dataclass
class MarkdownDocument:
    lines: list[str]
    edits: list[_Edit] = field(default_factory=list)
    target_cjk: bool = False

    @property
    def segments(self) -> list[Segment]:
        return [s for e in self.edits for s in e.segments]

    @classmethod
    def parse(cls, text: str) -> "MarkdownDocument":
        md = MarkdownIt("commonmark").enable("table")
        tokens = md.parse(text)
        lines = text.splitlines(keepends=True)
        doc = cls(lines=lines)
        counter = [0]

        def new_seg(kind: str, content: str) -> Segment:
            counter[0] += 1
            body, prot = protect(content)
            return Segment(id=f"P{counter[0]:03d}", kind=kind, source=content, text=body, protected=prot)

        context: list[str] = []  # stack of container types
        i = 0
        while i < len(tokens):
            t = tokens[i]
            if t.type in ("bullet_list_open", "ordered_list_open", "blockquote_open"):
                context.append(t.type)
            elif t.type in ("bullet_list_close", "ordered_list_close", "blockquote_close"):
                context.pop()
            elif t.type in ("heading_open", "paragraph_open") and t.map:
                inline = tokens[i + 1]
                start, end = t.map
                setext = t.type == "heading_open" and t.markup in ("=", "-")
                if setext:
                    end -= 1  # keep the underline
                if t.type == "heading_open":
                    kind = "heading"
                elif "blockquote_open" in context:
                    kind = "quote"
                elif any(c.endswith("list_open") for c in context):
                    kind = "list"
                else:
                    kind = "paragraph"
                seg = new_seg(kind, inline.content)
                doc.edits.append(doc._block_edit(start, end, inline.content, seg))
                i += 2
                continue
            elif t.type == "tr_open" and t.map:
                start, end = t.map
                cells: list[Segment] = []
                j = i + 1
                while tokens[j].type != "tr_close":
                    if tokens[j].type == "inline":
                        cells.append(new_seg("table", tokens[j].content))
                    j += 1
                doc.edits.append(doc._row_edit(start, end, cells))
                i = j + 1
                continue
            i += 1
        return doc

    def _block_edit(self, start: int, end: int, content: str, seg: Segment) -> _Edit:
        first_line = self.lines[start].rstrip("\n")
        last_line = self.lines[end - 1].rstrip("\n")
        content_lines = content.split("\n")
        fc, lc = content_lines[0], content_lines[-1]
        idx = first_line.find(fc)
        while idx > 0 and not _PREFIX_OK.match(first_line[:idx]):
            idx = first_line.find(fc, idx + 1)
        prefix = first_line[:idx] if idx >= 0 else ""
        if end - 1 == start:
            tail_at = first_line.find(lc, max(idx, 0)) + len(lc) if idx >= 0 else len(first_line)
            suffix = first_line[tail_at:]
        else:
            pos = last_line.rfind(lc)
            suffix = last_line[pos + len(lc):] if pos >= 0 else ""
        newline = "\n" if self.lines[end - 1].endswith("\n") else ""

        def build(_segs=(seg,)) -> str:
            s = _segs[0]
            text = s.translation if s.translation is not None else s.source
            if s.translation is not None and "\n" in text:
                joiner = "" if self.target_cjk else " "
                text = joiner.join(part.strip() for part in text.split("\n"))
            elif s.translation is None:
                # untranslated: keep original lines exactly
                return "".join(self.lines[start:end])
            return f"{prefix}{text}{suffix}{newline}"

        return _Edit(start, end, [seg], build)

    def _row_edit(self, start: int, end: int, cells: list[Segment]) -> _Edit:
        line = self.lines[start]
        newline = "\n" if line.endswith("\n") else ""
        stripped = line.rstrip("\n")
        indent = stripped[: len(stripped) - len(stripped.lstrip())]
        lead = stripped.lstrip().startswith("|")
        trail = stripped.rstrip().endswith("|") and not stripped.rstrip().endswith("\\|")

        def build(_cells=cells) -> str:
            if all(c.translation is None for c in _cells):
                return line
            vals = [(c.translation if c.translation is not None else c.source).replace("\n", " ").replace("|", "\\|")
                    for c in _cells]
            row = " | ".join(vals)
            return f"{indent}{'| ' if lead else ''}{row}{' |' if trail else ''}{newline}"

        return _Edit(start, end, cells, build)

    def render(self) -> str:
        out: list[str] = []
        pos = 0
        for e in sorted(self.edits, key=lambda e: e.start):
            out.extend(self.lines[pos:e.start])
            out.append(e.build())
            pos = e.end
        out.extend(self.lines[pos:])
        return "".join(out)
