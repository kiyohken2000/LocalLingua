"""Stage 1 translation benchmark (spec 7).

Runs each engine on testdata/01 (ja->en, with glossary) and testdata/02 (en->ja)
in a separate process, measuring wall time and peak memory footprint
(``/usr/bin/time -l``). Writes outputs and a summary under bench/results/.

    .venv/bin/python bench/bench_translate.py [--engines plamo,hymt]
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TESTDATA = ROOT / "testdata"
RESULTS = Path(__file__).resolve().parent / "results"

CASES = [
    ("01-manual-ja.txt", "ja", "en", ["--glossary", str(TESTDATA / "04-glossary.csv")]),
    ("02-guide-en.md", "en", "ja", ["--form", "polite"]),
]


def run(engine: str, case, out_dir: Path) -> dict:
    name, src, tgt, extra = case
    cmd = ["/usr/bin/time", "-l", sys.executable, "-m", "locallingua.cli", "translate", str(TESTDATA / name),
           "--src", src, "--tgt", tgt, "--engine", engine, "--out", str(out_dir), *extra]
    t0 = time.monotonic()
    p = subprocess.run(cmd, capture_output=True, text=True)
    wall = time.monotonic() - t0
    peak = re.search(r"(\d+)\s+peak memory footprint", p.stderr)
    rss = re.search(r"(\d+)\s+maximum resident set size", p.stderr)
    manifests = sorted(out_dir.glob(f"{Path(name).stem}*.manifest.json"), key=lambda x: x.stat().st_mtime)
    man = json.loads(manifests[-1].read_text(encoding="utf-8")) if manifests else {}
    step = (man.get("steps") or [{}])[0]
    return {
        "engine": engine, "file": name, "pair": f"{src}-{tgt}", "rc": p.returncode,
        "wall_s": round(wall, 1), "translate_s": step.get("duration_s"),
        "peak_footprint_gb": round(int(peak.group(1)) / 1e9, 2) if peak else None,
        "max_rss_gb": round(int(rss.group(1)) / 1e9, 2) if rss else None,
        "model": step.get("model"), "warnings": man.get("warnings"), "result": man.get("result"),
        "error": man.get("error") or (p.stderr[-800:] if p.returncode else None),
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--engines", default="plamo,hymt")
    args = ap.parse_args()
    stamp = time.strftime("%Y%m%d-%H%M%S")
    rows = []
    for engine in args.engines.split(","):
        for case in CASES:
            out = RESULTS / stamp / engine
            r = run(engine, case, out)
            rows.append(r)
            print(json.dumps(r, ensure_ascii=False))
    (RESULTS / stamp / "summary.json").write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
