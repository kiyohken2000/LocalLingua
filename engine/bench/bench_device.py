"""Per-machine benchmark (e.g. M2 Air 24GB): speed, peak memory and sustained load.

Runs with the Python bundled in the app, so no dev setup is needed on the target Mac:

    /Applications/LocalLingua.app/Contents/Resources/python/bin/python3 -I engine/bench/bench_device.py
    ... bench_device.py --long          # also a ~60 min transcription + repeated translation (thermal check)
    ... bench_device.py --only translate,transcribe

Quit LocalLingua.app first (it competes for memory). Each case runs in its own process
under ``/usr/bin/time -l``, with a private LOCALLINGUA_HOME (own queue/config; the models
folder is symlinked), so the app's queue and settings are never touched. Models that are
not installed are skipped. Results: engine/bench/results/<stamp>-<machine>/summary.{json,md}
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import re
import subprocess
import sys
import time
import wave
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TESTDATA = ROOT / "testdata"
RESULTS = Path(__file__).resolve().parent / "results"
REAL_HOME = Path(os.environ.get("LOCALLINGUA_HOME") or Path.home() / "Library/Application Support/LocalLingua")
MODELS = REAL_HOME / "models"
GLOSSARY = str(TESTDATA / "04-glossary.csv")

# (label, model folder that must exist, config.toml overrides)
TRANSLATORS = [
    ("plamo-8b", "plamo-3-translate-8b-MLX-4bit", {"plamo": {"size": "8b"}}),
    ("plamo-2b", "plamo-3-translate-2b-MLX-4bit", {"plamo": {"size": "2b"}}),
    ("hymt-7b", "Hy-MT3-7B-GGUF", {"hymt": {"size": "7B"}}),
    ("hymt-1.8b", "Hy-MT3-1.8B-GGUF", {"hymt": {"size": "1.8B"}}),
]


def sh(*cmd: str) -> str:
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=10).stdout.strip()
    except Exception:
        return ""


def machine() -> dict:
    return {
        "model": sh("sysctl", "-n", "hw.model"),
        "chip": sh("sysctl", "-n", "machdep.cpu.brand_string"),
        "memory_gb": round(int(sh("sysctl", "-n", "hw.memsize") or 0) / 2**30),
        "macos": platform.mac_ver()[0],
        "locallingua": sh(sys.executable, "-m", "locallingua.cli", "--version"),
    }


def swap_used_mb() -> float | None:
    m = re.search(r"used = ([\d.]+)M", sh("sysctl", "-n", "vm.swapusage"))
    return float(m.group(1)) if m else None


def make_home(base: Path, label: str, engines: dict) -> Path:
    """Private app home: own queue.db / config.toml, shared models (symlink)."""
    home = base / "home" / label
    home.mkdir(parents=True, exist_ok=True)
    link = home / "models"
    if not link.exists():
        link.symlink_to(MODELS)
    lines = []
    for eng, kv in engines.items():
        lines.append(f"[engines.{eng}]")
        lines += [f'{k} = "{v}"' for k, v in kv.items()]
    (home / "config.toml").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return home


def run(case: str, home: Path, out: Path, args: list[str]) -> dict:
    out.mkdir(parents=True, exist_ok=True)
    env = dict(os.environ, LOCALLINGUA_HOME=str(home))
    cmd = ["/usr/bin/time", "-l", sys.executable, "-m", "locallingua.cli", *args, "--out", str(out)]
    swap0 = swap_used_mb()
    t0 = time.monotonic()
    p = subprocess.run(cmd, capture_output=True, text=True, env=env)
    wall = time.monotonic() - t0
    swap1 = swap_used_mb()
    peak = re.search(r"(\d+)\s+peak memory footprint", p.stderr)
    mans = sorted(out.glob("*.manifest.json"), key=lambda x: x.stat().st_mtime)
    man = json.loads(mans[-1].read_text(encoding="utf-8")) if mans else {}
    steps = {s.get("name"): s.get("duration_s") for s in man.get("steps") or []}
    row = {
        "case": case, "rc": p.returncode, "wall_s": round(wall, 1), "steps_s": steps,
        "peak_footprint_gb": round(int(peak.group(1)) / 1e9, 2) if peak else None,
        "swap_delta_mb": round(swap1 - swap0) if swap0 is not None and swap1 is not None else None,
        "warnings": man.get("warnings"),
        "error": man.get("error") or (p.stderr[-600:] if p.returncode else None),
    }
    print(json.dumps(row, ensure_ascii=False), flush=True)
    return row


def long_audio(path: Path, minutes: int) -> Path:
    """~N minutes of speech by repeating testdata 06+07 (throughput/thermal only, not accuracy)."""
    if path.exists():
        return path
    sys.path.insert(0, str(ROOT / "engine" / "src"))
    import numpy as np
    from locallingua.audio import decode

    sr = 16000
    gap = np.zeros(sr, dtype=np.float32)
    unit = np.concatenate([decode(TESTDATA / "06-meeting-ja.mp3", sr), gap,
                           decode(TESTDATA / "07-lecture-en.mp3", sr), gap])
    reps = int(minutes * 60 * sr / len(unit)) + 1
    pcm = (np.clip(np.tile(unit, reps)[: minutes * 60 * sr], -1, 1) * 32767).astype("<i2")
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes(pcm.tobytes())
    return path


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", default="translate,transcribe,pipeline",
                    help="comma separated: translate,transcribe,pipeline")
    ap.add_argument("--long", action="store_true", help="add ~60 min transcription and a 5x translation loop")
    ap.add_argument("--long-minutes", type=int, default=60)
    a = ap.parse_args()
    only = set(a.only.split(","))

    info = machine()
    tag = re.sub(r"[^A-Za-z0-9]+", "", info["model"]) or "mac"
    base = RESULTS / f"{time.strftime('%Y%m%d-%H%M%S')}-{tag}"
    base.mkdir(parents=True, exist_ok=True)
    print(json.dumps(info, ensure_ascii=False), flush=True)
    rows: list[dict] = []
    have = lambda folder: (MODELS / folder).is_dir()
    default_home = make_home(base, "default", {})

    if "translate" in only:
        for label, folder, engines in TRANSLATORS:
            if not have(folder):
                print(f"skip {label}: {folder} not installed", flush=True)
                continue
            home = make_home(base, label, engines)
            eng = label.split("-")[0]
            rows.append(run(f"translate {label} 01 ja-en", home, base / label,
                            ["translate", str(TESTDATA / "01-manual-ja.txt"), "--src", "ja", "--tgt", "en",
                             "--engine", eng, "--glossary", GLOSSARY]))
            rows.append(run(f"translate {label} 02 en-ja", home, base / label,
                            ["translate", str(TESTDATA / "02-guide-en.md"), "--src", "en", "--tgt", "ja",
                             "--engine", eng, "--form", "polite"]))

    if "transcribe" in only and have("whisper-large-v3-turbo"):
        for name, lang in (("06-meeting-ja.mp3", "ja"), ("07-lecture-en.mp3", "en")):
            rows.append(run(f"transcribe turbo {name}", default_home, base / "transcribe",
                            ["transcribe", str(TESTDATA / name), "--lang", lang, "--formats", "txt,srt"]))

    if "pipeline" in only and have("whisper-large-v3-turbo"):
        if have("plamo-3-translate-8b-MLX-4bit"):
            rows.append(run("pipeline 1 08-video ja-en", default_home, base / "pipeline",
                            ["pipeline", "1", str(TESTDATA / "08-video-ja.mp4"), "--src", "ja", "--tgt", "en"]))
        if have("pyannote-speaker-diarization-community-1"):
            rows.append(run("pipeline 4 06-meeting", default_home, base / "pipeline",
                            ["pipeline", "4", str(TESTDATA / "06-meeting-ja.mp3"), "--src", "ja",
                             "--num-speakers", "2"]))

    if a.long:
        if have("whisper-large-v3-turbo"):
            wav = long_audio(base / f"long-{a.long_minutes}min.wav", a.long_minutes)
            r = run(f"transcribe turbo long {a.long_minutes}min", default_home, base / "long",
                    ["transcribe", str(wav), "--lang", "auto", "--formats", "txt"])
            r["realtime_x"] = round(a.long_minutes * 60 / r["wall_s"], 1) if r["wall_s"] else None
            rows.append(r)
            wav.unlink(missing_ok=True)
        if have("plamo-3-translate-8b-MLX-4bit"):
            home = make_home(base, "plamo-8b", TRANSLATORS[0][2])
            for i in range(5):  # same job back to back: a fanless Mac slows down as it heats up
                rows.append(run(f"thermal loop {i + 1}/5 plamo-8b 01 ja-en", home, base / f"loop{i + 1}",
                                ["translate", str(TESTDATA / "01-manual-ja.txt"), "--src", "ja", "--tgt", "en",
                                 "--engine", "plamo", "--glossary", GLOSSARY]))

    (base / "summary.json").write_text(json.dumps({"machine": info, "rows": rows}, ensure_ascii=False, indent=2),
                                       encoding="utf-8")
    md = [f"# {info['model']} / {info['chip']} / {info['memory_gb']}GB / macOS {info['macos']}", "",
          "| ケース | 結果 | 時間(秒) | ピークメモリ(GB) | スワップ増(MB) |", "|---|---|---|---|---|"]
    for r in rows:
        extra = f"（{r['realtime_x']}倍速）" if r.get("realtime_x") else ""
        md.append(f"| {r['case']} | {'OK' if r['rc'] == 0 else '失敗'} | {r['wall_s']}{extra} | "
                  f"{r['peak_footprint_gb']} | {r['swap_delta_mb']} |")
    (base / "summary.md").write_text("\n".join(md) + "\n", encoding="utf-8")
    print(f"\nresults: {base}")


if __name__ == "__main__":
    main()
