"""Glossary CSV (``原文語,訳語``, UTF-8, with a header row). Spec 3.2."""

from __future__ import annotations

import csv
from dataclasses import dataclass
from pathlib import Path


@dataclass
class Glossary:
    pairs: list[tuple[str, str]]
    path: Path | None = None

    @classmethod
    def load(cls, path: Path) -> "Glossary":
        pairs: list[tuple[str, str]] = []
        with path.open(encoding="utf-8-sig", newline="") as f:
            reader = csv.reader(f)
            next(reader, None)  # header
            for row in reader:
                if len(row) >= 2 and row[0].strip() and row[1].strip():
                    pairs.append((row[0].strip(), row[1].strip()))
        # longer terms first so that "登録番号" is matched before "番号"
        pairs.sort(key=lambda p: len(p[0]), reverse=True)
        return cls(pairs, path)

    def matching(self, text: str) -> list[tuple[str, str]]:
        """Only the pairs whose source term appears in ``text``."""
        low = text.casefold()
        return [(s, t) for s, t in self.pairs if s.casefold() in low]

    @staticmethod
    def misses(pairs: list[tuple[str, str]], translation: str) -> list[tuple[str, str]]:
        low = translation.casefold()
        return [(s, t) for s, t in pairs if t.casefold() not in low]
