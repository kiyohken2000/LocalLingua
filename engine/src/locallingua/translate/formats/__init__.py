from __future__ import annotations

from pathlib import Path

from .md import MarkdownDocument
from .txt import TextDocument

SUPPORTED = {".txt": "txt", ".md": "md", ".markdown": "md"}


def detect_format(path: Path) -> str:
    fmt = SUPPORTED.get(path.suffix.lower())
    if fmt is None:
        raise UnsupportedFormat(
            f"unsupported input format for translation: {path.suffix} "
            "(stage 1 supports .txt and .md; srt/pdf come in stage 3)"
        )
    return fmt


class UnsupportedFormat(ValueError):
    pass


def parse(path: Path, fmt: str, txt_unit: str = "line"):
    text = path.read_text(encoding="utf-8-sig")
    if fmt == "txt":
        return TextDocument.parse(text, unit=txt_unit)
    if fmt == "md":
        return MarkdownDocument.parse(text)
    raise UnsupportedFormat(fmt)
