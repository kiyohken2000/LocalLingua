"""PDF text extraction with per-page OCR fallback (spec 3.2).

Pages with a text layer are read with pypdfium2. Pages without one are OCR'd
with ``ll-ocr`` (Vision framework). Visual lines are joined into paragraphs:
a line that ends with sentence-final punctuation closes a paragraph.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

from .config import app_home

MIN_TEXT_CHARS = 10  # fewer non-space characters than this => treat the page as an image
_END = re.compile(r"[。．！？!?」』）)\]】:：]$|[.](\s*)$")
_CJK = re.compile(r"[぀-ヿ㐀-鿿가-힯]")


@dataclass
class Extracted:
    text: str
    pages: int
    ocr_pages: list[int] = field(default_factory=list)
    ocr_min_confidence: float | None = None

    @property
    def origin(self) -> str:
        return "ocr" if self.ocr_pages else "text"


def find_ocr_binary(configured: str = "") -> Path | None:
    import os

    cands = []
    if os.environ.get("LOCALLINGUA_OCR_BINARY"):
        cands.append(Path(os.environ["LOCALLINGUA_OCR_BINARY"]))
    if configured:
        cands.append(Path(configured).expanduser())
    cands.append(app_home() / "bin" / "ll-ocr")
    cands.append(Path(__file__).resolve().parents[3] / "tools" / "ll-ocr" / ".build" / "release" / "ll-ocr")
    which = shutil.which("ll-ocr")
    if which:
        cands.append(Path(which))
    for c in cands:
        if c.is_file():
            return c
    return None


def join_lines(lines: list[str]) -> list[str]:
    """Join wrapped visual lines into paragraphs."""
    paras: list[str] = []
    cur = ""
    for raw in lines:
        line = raw.strip()
        if not line:
            if cur:
                paras.append(cur)
                cur = ""
            continue
        if cur:
            sep = "" if (_CJK.search(cur[-1]) and _CJK.search(line[0])) else " "
            if cur.endswith("-") and not _CJK.search(line[0]):
                cur, sep = cur[:-1], ""
            cur = cur + sep + line
        else:
            cur = line
        if _END.search(line):
            paras.append(cur)
            cur = ""
    if cur:
        paras.append(cur)
    return paras


def ocr_pages(pdf: Path, pages: list[int], binary: Path, langs: list[str]) -> dict[int, tuple[list[str], float]]:
    cmd = [str(binary), "--lang", ",".join(langs), "--pages", ",".join(map(str, pages)), str(pdf)]
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode != 0:
        raise RuntimeError(f"ll-ocr failed: {proc.stderr.strip()[-300:]}")
    out: dict[int, tuple[list[str], float]] = {}
    for line in proc.stdout.splitlines():
        if not line.strip():
            continue
        rec = json.loads(line)
        ls = rec["lines"]
        texts: list[str] = []
        prev = None
        for l in ls:
            # a vertical gap larger than one line height starts a new paragraph
            if prev is not None and l["y"] - (prev["y"] + prev["h"]) > max(prev["h"], l["h"]) * 1.0:
                texts.append("")
            texts.append(l["text"])
            prev = l
        conf = min((l["confidence"] for l in ls), default=1.0)
        out[rec["page"]] = (texts, conf)
    return out


def extract(pdf: Path, ocr_binary: Path | None, ocr_langs: list[str]) -> Extracted:
    import pypdfium2 as pdfium

    doc = pdfium.PdfDocument(str(pdf))
    page_lines: dict[int, list[str]] = {}
    need_ocr: list[int] = []
    try:
        for i in range(len(doc)):
            text = doc[i].get_textpage().get_text_range().replace("\r\n", "\n").replace("\r", "\n")
            if len(re.sub(r"\s", "", text)) < MIN_TEXT_CHARS:
                need_ocr.append(i + 1)
            else:
                page_lines[i + 1] = text.split("\n")
        n_pages = len(doc)
    finally:
        doc.close()

    result = Extracted(text="", pages=n_pages, ocr_pages=need_ocr)
    if need_ocr:
        if ocr_binary is None:
            raise RuntimeError("this PDF has image-only pages but ll-ocr was not found "
                               "(build it with tools/ll-ocr/build.sh)")
        ocr = ocr_pages(pdf, need_ocr, ocr_binary, ocr_langs)
        for p, (lines, conf) in ocr.items():
            page_lines[p] = lines
            result.ocr_min_confidence = conf if result.ocr_min_confidence is None else min(conf, result.ocr_min_confidence)

    paras: list[str] = []
    for p in sorted(page_lines):
        paras.extend(join_lines(page_lines[p]))
    result.text = "\n\n".join(paras) + "\n"
    return result
