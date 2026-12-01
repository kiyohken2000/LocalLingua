"""Output file naming (spec 4.1)."""

from __future__ import annotations

import secrets
from datetime import datetime
from pathlib import Path


def unique_path(path: Path, overwrite: bool = False, reserved: set[Path] | None = None) -> Path:
    """Return ``path`` or ``name_2.ext``, ``name_3.ext``... if it already exists."""
    reserved = reserved or set()
    if overwrite or (not path.exists() and path not in reserved):
        return path
    # Handle double suffixes like ".manifest.json"
    name = path.name
    if name.endswith(".manifest.json"):
        stem, suffix = name[: -len(".manifest.json")], ".manifest.json"
    else:
        stem, suffix = path.stem, path.suffix
    n = 2
    while True:
        cand = path.with_name(f"{stem}_{n}{suffix}")
        if not cand.exists() and cand not in reserved:
            return cand
        n += 1


def new_job_id() -> str:
    return datetime.now().strftime("%Y%m%d-%H%M%S-") + secrets.token_hex(2)


def translated_name(src: Path, tgt_tag: str, ext: str | None = None) -> str:
    return f"{src.stem}_{tgt_tag}{ext or src.suffix}"


def bilingual_name(src: Path, src_tag: str, tgt_tag: str) -> str:
    return f"{src.stem}_bilingual_{src_tag}-{tgt_tag}.md"


def manifest_name(src: Path) -> str:
    return f"{src.stem}.manifest.json"


def default_output_dir(input_path: Path, configured: str = "") -> Path:
    if configured:
        return Path(configured).expanduser()
    return input_path.parent / "output"
