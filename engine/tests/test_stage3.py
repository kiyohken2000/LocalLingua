import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

import pytest

from locallingua import cli
from locallingua.config import DEFAULTS, dump_toml, load_config, save_config_overrides
from locallingua.pdf import join_lines
from locallingua.queue import Queue
from locallingua.translate.formats.srt import SrtDocument
from locallingua.tts import md_to_speech_text, split_sentences
from locallingua.watch import Watcher, WatchConfigError, validate_folders


def run_cli(*args):
    return cli.main(list(args))


def test_srt_structure_kept(tmp_path, testdata):
    out = tmp_path / "out"
    assert run_cli("translate", str(testdata / "03-dialogue-ja.srt"), "--src", "ja", "--tgt", "en",
                   "--engine", "echo", "--out", str(out)) == 0
    src = (testdata / "03-dialogue-ja.srt").read_text(encoding="utf-8")
    dst = (out / "03-dialogue-ja_en.srt").read_text(encoding="utf-8")
    pat = re.compile(r"^(\d+)\n(\S+ --> \S+)$", re.M)
    assert pat.findall(src) == pat.findall(dst)  # acceptance 1
    bil = (out / "03-dialogue-ja_bilingual_ja-en.md").read_text(encoding="utf-8")
    assert "### [S001 00:00:00,000 --> 00:00:03,500]" in bil
    assert len(re.findall(r"^### \[S\d{3} ", bil, re.M)) == len(pat.findall(src))


def test_srt_multiline_and_context():
    doc = SrtDocument.parse("1\n00:00:01,000 --> 00:00:02,000\nline one\nline two\n\n"
                            "2\n00:00:03,000 --> 00:00:04,000\nnext\n")
    assert doc.segments[0].text == "line one line two"
    assert doc.segments[0].source == "line one\nline two"
    for s in doc.segments:
        s.translation = "x" * 50
    assert doc.check_line_lengths("en") == 2
    assert doc.render().startswith("1\n00:00:01,000 --> 00:00:02,000\nxxxx")


def test_srt_context_blocks():
    from locallingua.translate.engines import Options, build_context

    doc = SrtDocument.parse("\n\n".join(f"{i}\n00:00:0{i},000 --> 00:00:0{i},500\nb{i}" for i in range(1, 7)))
    ctx = build_context(doc.segments, 3, None, Options(context_segments=(2, 2)))
    assert ctx.split("\n") == ["b2", "b3", "…", "b5", "b6"]


def test_pdf_line_joining():
    lines = ["このアプリは、購入者が自分で", "発行できます。", "Free plan allows up to", "ten receipts.", "", "見出し"]
    assert join_lines(lines) == ["このアプリは、購入者が自分で発行できます。", "Free plan allows up to ten receipts.", "見出し"]


def test_pdf_text_layer(tmp_path, testdata):
    out = tmp_path / "out"
    assert run_cli("translate", str(testdata / "09-text-ja.pdf"), "--src", "ja", "--tgt", "en",
                   "--engine", "echo", "--out", str(out)) == 0
    txt = (out / "09-text-ja_en.txt").read_text(encoding="utf-8")
    assert "[en] 返金済みの注文では、発行ボタンは表示されません。" in txt
    man = json.loads((out / "09-text-ja.manifest.json").read_text(encoding="utf-8"))
    assert man["steps"][0]["name"] == "extract" and man["steps"][0]["options"]["ocr_pages"] == 0


def test_tts_text_preparation():
    md = "# Title\n\nSee `code` and [the page](https://x.example).\n\n```\nprint(1)\n```\n\n- item one\n"
    t = md_to_speech_text(md)
    assert "print" not in t and "https" not in t and "`" not in t and "#" not in t
    assert split_sentences(t) == ["Title", "See  and the page.", "item one"]
    assert split_sentences("一文目です。二文目！三文目") == ["一文目です。", "二文目！", "三文目"]


def test_config_roundtrip(isolated_home):
    import tomllib

    assert tomllib.loads(dump_toml(DEFAULTS)) == DEFAULTS
    save_config_overrides({"watch": {"tgt": "pt"}, "output": {"overwrite": True}})
    cfg = load_config()
    assert cfg["watch"]["tgt"] == "pt" and cfg["output"]["overwrite"] is True
    assert cfg["watch"]["src"] == "ja"  # defaults kept


# ---------------------------------------------------------------- folder watch

def test_watch_rejects_loops(tmp_path):
    inbox = tmp_path / "in"
    inbox.mkdir()
    with pytest.raises(WatchConfigError):
        validate_folders(inbox, inbox)
    with pytest.raises(WatchConfigError):
        validate_folders(inbox, inbox / "out")
    validate_folders(inbox, tmp_path / "out")


def test_watch_ingests_once(tmp_path, testdata, isolated_home):
    inbox, outbox = tmp_path / "in", tmp_path / "out"
    inbox.mkdir()
    q = Queue(isolated_home / "queue.db")
    jobs = []

    def enqueue(f, kind, params, out):
        jobs.append((f.name, kind, params.get("preset")))
        return f"job{len(jobs)}"

    cfg = json.loads(json.dumps(DEFAULTS))
    cfg["watch"]["stable_seconds"] = 5
    w = Watcher(inbox, outbox, cfg, enqueue=enqueue, is_processed=q.is_processed, mark_processed=q.mark_processed)
    src = (testdata / "01-manual-ja.txt").read_bytes()
    (inbox / "a.txt").write_bytes(src)
    (inbox / "~$lock.txt").write_text("x")
    (inbox / "b.mp4.part").write_text("x")
    t = 1000.0
    assert w.poll(t) == []  # first sight
    assert w.poll(t + 2) == []  # not stable yet
    assert w.poll(t + 6) == ["job1"]
    assert jobs == [("a.txt", "translate", None)]
    assert (inbox / "_processed" / "a.txt").exists() and not (inbox / "a.txt").exists()
    # the same content placed again (e.g. sync delay / re-upload) is not processed twice (acceptance 7)
    (inbox / "a-copy.txt").write_bytes(src)
    w.poll(t + 10)
    assert w.poll(t + 20) == []
    assert len(jobs) == 1
    # a video goes to pipeline 1 by default
    (inbox / "v.mp4").write_bytes(b"\x00" * 100)
    w.poll(t + 30)
    assert w.poll(t + 40) == ["job2"]
    assert jobs[-1] == ("v.mp4", "pipeline", "video_to_subtitles")
    q.close()


# ---------------------------------------------------------------- serve (JSON Lines)

def test_serve_protocol(tmp_path, testdata, isolated_home):
    env = dict(os.environ, LOCALLINGUA_HOME=str(isolated_home), PYTHONPATH=str(Path(cli.__file__).parents[1]))
    p = subprocess.Popen([sys.executable, "-m", "locallingua.cli", "serve"], stdin=subprocess.PIPE,
                         stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=env, bufsize=1)

    def send(obj):
        p.stdin.write(json.dumps(obj) + "\n")
        p.stdin.flush()

    def wait_for(pred, timeout=60):
        end = time.time() + timeout
        while time.time() < end:
            line = p.stdout.readline()
            if not line:
                break
            ev = json.loads(line)
            if pred(ev):
                return ev
        raise AssertionError("event not received")

    try:
        assert wait_for(lambda e: e["event"] == "ready")["protocol"] == 1
        send({"id": 1, "cmd": "get_capabilities"})
        caps = wait_for(lambda e: e["event"] == "capabilities")
        assert caps["request_id"] == 1 and "video_to_subtitles" in caps["presets"]
        send({"id": 2, "cmd": "enqueue", "kind": "translate", "files": [str(testdata / "02-guide-en.md")],
              "params": {"src": "en", "tgt": "ja", "engine": "echo"}, "output_dir": str(tmp_path / "out")})
        job_id = wait_for(lambda e: e["event"] == "enqueued")["job_ids"][0]
        done = wait_for(lambda e: e["event"] in ("job_done", "job_failed") and e.get("job_id") == job_id)
        assert done["event"] == "job_done", done
        assert "02-guide-en_ja.md" in done["outputs"]
        send({"id": 3, "cmd": "get_status"})
        st = wait_for(lambda e: e["event"] == "status")
        assert [j["status"] for j in st["jobs"]] == ["done"]
        send({"id": 4, "cmd": "nope"})
        assert "unknown command" in wait_for(lambda e: e["event"] == "error")["message"]
        send({"cmd": "shutdown"})
        wait_for(lambda e: e["event"] == "shutdown")
    finally:
        p.kill()
