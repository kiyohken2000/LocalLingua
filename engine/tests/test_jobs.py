import json
import re

import numpy as np
import pytest

from locallingua import cli
from locallingua.config import DEFAULTS, queue_db_path
from locallingua.queue import Queue
from locallingua.translate.engines import route


def run_cli(*args):
    return cli.main(list(args))


def test_routing():
    cfg = DEFAULTS
    assert route("ja", "en", cfg)[0] == "plamo"
    assert route("en", "ja", cfg)[0] == "plamo"
    assert route("ja", "pt", cfg)[0] == "hymt"  # Portuguese not in PLaMo
    assert route("fr", "de", cfg)[0] == "hymt"  # no ja/en side
    assert route("ja", "en", cfg, origin="ocr")[0] == "hymt"
    assert route("ja", "en", cfg, explicit="hymt")[0] == "hymt"
    with pytest.raises(ValueError):
        route("ja", "xx", cfg)


def test_translate_txt_with_glossary(tmp_path, testdata):
    out = tmp_path / "out"
    rc = run_cli("translate", str(testdata / "01-manual-ja.txt"), "--src", "ja", "--tgt", "en",
                 "--engine", "echo", "--glossary", str(testdata / "04-glossary.csv"), "--out", str(out))
    assert rc == 0
    translated = (out / "01-manual-ja_en.txt").read_text(encoding="utf-8")
    src = (testdata / "01-manual-ja.txt").read_text(encoding="utf-8")
    assert translated.count("\n") == src.count("\n")
    assert "receipt" in translated

    bil = (out / "01-manual-ja_bilingual_ja-en.md").read_text(encoding="utf-8")
    ids = re.findall(r"^### \[(P\d{3})", bil, re.M)
    n_seg = len([l for l in src.splitlines() if l.strip()])
    assert len(ids) == n_seg  # acceptance 10: one section per segment
    # each section's source equals the input paragraph and the draft equals the output line
    sections = re.split(r"^### \[P\d{3}[^\]]*\]\n", bil, flags=re.M)[1:]
    src_lines = [l for l in src.splitlines() if l.strip()]
    out_lines = [l for l in translated.splitlines() if l.strip()]
    for sec, s_line, o_line in zip(sections, src_lines, out_lines):
        quote = [l[2:] for l in sec.splitlines() if l.startswith("> ")]
        assert quote == [s_line]
        assert o_line in sec

    man = json.loads((out / "01-manual-ja.manifest.json").read_text(encoding="utf-8"))
    assert man["result"] == "success"
    assert man["source_file"] == "01-manual-ja.txt"
    assert man["glossary"]["file"] == "04-glossary.csv" and len(man["glossary"]["sha256"]) == 64
    assert man["steps"][0]["engine"] == "echo"
    assert man["steps"][0]["languages"] == {"source": "ja", "target": "en"}
    assert set(man["outputs"]) >= {"01-manual-ja_en.txt", "01-manual-ja_bilingual_ja-en.md"}
    raw = json.dumps(man, ensure_ascii=False)
    assert str(tmp_path) not in raw and "領収書" not in raw  # acceptance 12: no paths, no text


def test_no_overwrite(tmp_path, testdata):
    out = tmp_path / "out"
    for _ in range(2):
        assert run_cli("translate", str(testdata / "02-guide-en.md"), "--src", "en", "--tgt", "ja",
                       "--engine", "echo", "--out", str(out)) == 0
    assert (out / "02-guide-en_ja.md").exists() and (out / "02-guide-en_ja_2.md").exists()
    assert (out / "02-guide-en.manifest.json").exists() and (out / "02-guide-en_2.manifest.json").exists()


def test_failed_job_has_manifest(tmp_path):
    bad = tmp_path / "x.docx"
    bad.write_text("x")
    out = tmp_path / "out"
    assert run_cli("translate", str(bad), "--src", "ja", "--tgt", "en", "--engine", "echo", "--out", str(out)) == 1
    man = json.loads((out / "x.manifest.json").read_text(encoding="utf-8"))
    assert man["result"] == "failed" and "unsupported" in man["error"]
    assert str(tmp_path) not in json.dumps(man)


def test_translate_resume(tmp_path, testdata, monkeypatch):
    from locallingua.translate import engines

    calls = []
    orig = engines.EchoEngine.translate_one

    def flaky(self, text, *a, **k):
        calls.append(text)
        if len(calls) == 5:
            raise KeyboardInterrupt
        return orig(self, text, *a, **k)

    monkeypatch.setattr(engines.EchoEngine, "translate_one", flaky)
    out = tmp_path / "out"
    rc = run_cli("translate", str(testdata / "01-manual-ja.txt"), "--src", "ja", "--tgt", "en",
                 "--engine", "echo", "--out", str(out))
    assert rc == 130
    q = Queue(queue_db_path())
    assert q.list()[0].status == "interrupted"
    q.close()
    first = len(calls)
    assert run_cli("queue", "run") == 0
    total = len([l for l in (testdata / "01-manual-ja.txt").read_text(encoding="utf-8").splitlines() if l.strip()])
    # 4 finished before the interrupt are not translated again; the 5th is retried
    assert len(calls) - first == total - 4
    assert (out / "01-manual-ja_en.txt").exists()


# ---------------------------------------------------------------- transcription with fakes

def fake_asr(monkeypatch, tmp_path, fail_at=None):
    from locallingua.transcribe import asr

    model = tmp_path / "home" / "models" / "whisper-large-v3-turbo"
    model.mkdir(parents=True, exist_ok=True)
    calls = []
    monkeypatch.setattr(asr, "load_audio", lambda p: np.zeros(16000 * 60, dtype=np.float32))
    monkeypatch.setattr(asr, "detect_speech", lambda a, c: [(1.0, 5.0), (5.5, 9.0), (20.0, 25.0), (40.0, 44.0)])

    def tr(audio, model_path, language, word_ts, prompt):
        calls.append(len(audio))
        if fail_at is not None and len(calls) == fail_at:
            raise KeyboardInterrupt
        n = len(calls)
        return {"language": "ja", "segments": [
            {"start": 0.1, "end": 1.5, "text": f"文{n}", "avg_logprob": -0.2, "no_speech_prob": 0.01,
             "compression_ratio": 1.1, "words": [{"word": "文", "start": 0.1, "end": 0.5, "probability": 0.9}]},
            {"start": 1.6, "end": 3.0, "text": "同じ文", "avg_logprob": -1.5, "no_speech_prob": 0.01,
             "compression_ratio": 1.1, "words": [{"word": "同じ", "start": 1.6, "end": 2.0, "probability": 0.1}]},
        ]}

    monkeypatch.setattr(asr, "transcribe_chunk", tr)
    return calls


def test_transcribe_outputs_and_review(tmp_path, monkeypatch, testdata):
    calls = fake_asr(monkeypatch, tmp_path)
    out = tmp_path / "out"
    assert run_cli("transcribe", str(testdata / "07-lecture-en.mp3"), "--formats", "txt,ts,srt,vtt",
                   "--out", str(out)) == 0
    assert len(calls) == 3  # chunks split at gaps >= 3 s
    srt = (out / "07-lecture-en.srt").read_text(encoding="utf-8")
    assert "00:00:00,900 --> 00:00:02,300" in srt  # offset by chunk start (1.0 - 0.2 pad = 0.8)
    assert (out / "07-lecture-en_ts.txt").read_text(encoding="utf-8").startswith("[00:00:00] 文1")
    assert (out / "07-lecture-en.vtt").read_text(encoding="utf-8").startswith("WEBVTT")
    work = next((out / "work").iterdir())
    segs = [json.loads(l) for l in (work / "segments.jsonl").read_text(encoding="utf-8").splitlines()]
    assert [s["id"] for s in segs][:2] == ["T0001", "T0002"]
    assert segs[0]["needs_review"] is False
    assert set(segs[1]["review_reasons"]) >= {"low_confidence", "low_word_prob"}
    assert "repetition" not in segs[3]["review_reasons"]  # not consecutive -> not a repetition
    man = json.loads((out / "07-lecture-en.manifest.json").read_text(encoding="utf-8"))
    assert man["warnings"]["needs_review"]["segments"] >= 3
    assert man["steps"][0]["languages"]["source"] == "ja"


def test_transcribe_resume_skips_done_chunks(tmp_path, monkeypatch, testdata):
    calls = fake_asr(monkeypatch, tmp_path, fail_at=3)
    out = tmp_path / "out"
    assert run_cli("transcribe", str(testdata / "07-lecture-en.mp3"), "--out", str(out)) == 130
    calls2 = fake_asr(monkeypatch, tmp_path)
    assert run_cli("queue", "run") == 0
    assert len(calls2) == 1  # only the unfinished chunk (acceptance 6)
    assert (out / "07-lecture-en.txt").exists()


def test_review_consecutive_repetition():
    from locallingua.config import DEFAULTS
    from locallingua.transcribe.review import assess

    segs = [{"text": "はい。"}, {"text": "ありがとうございました。"}, {"text": "ありがとうございました"},
            {"text": "以上です"}]
    n = assess(segs, DEFAULTS["transcribe"]["review"])
    assert n == 1
    assert [s["needs_review"] for s in segs] == [False, True, True, False]


def test_review_hallucination_flags():
    from locallingua.config import DEFAULTS
    from locallingua.transcribe.review import assess

    segs = [{"text": "本日はありがとうございます。", "start": 0.0, "end": 2.0},
            {"text": "ご視聴ありがとうございました。", "start": 59.56, "end": 59.62}]
    assess(segs, DEFAULTS["transcribe"]["review"])
    assert segs[0]["needs_review"] is False
    assert {"known_hallucination", "implausible_timing"} <= set(segs[1]["review_reasons"])
