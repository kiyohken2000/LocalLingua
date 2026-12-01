import re

from markdown_it import MarkdownIt

from locallingua.translate.formats.md import MarkdownDocument, protect
from locallingua.translate.formats.txt import TextDocument


def fake_translate(doc, fn=lambda s: f"T({s.text})"):
    for s in doc.segments:
        s.translation = s.restore(fn(s)) if s.needs_translation else s.source
    return doc.render()


def structure(text):
    tokens = MarkdownIt("commonmark").enable("table").parse(text)
    count = {}
    links = 0
    for t in tokens:
        count[t.type] = count.get(t.type, 0) + 1
        if t.type == "inline":
            links += sum(1 for c in t.children if c.type == "link_open")
    codes = [t.content for t in tokens if t.type in ("fence", "code_block")]
    return {k: v for k, v in count.items() if k.endswith("_open") or k in ("fence", "code_block")}, links, codes


def test_txt_roundtrip_untranslated(testdata):
    text = (testdata / "01-manual-ja.txt").read_text(encoding="utf-8")
    doc = TextDocument.parse(text)
    assert doc.render() == text
    assert all(s.source.strip() == s.source for s in doc.segments)


def test_txt_layout_kept():
    text = "見出し\n本文1\n\n  本文2  \n"
    doc = TextDocument.parse(text)
    assert [s.source for s in doc.segments] == ["見出し", "本文1", "本文2"]
    out = fake_translate(doc, lambda s: "X")
    assert out == "X\nX\n\n  X  \n"


def test_txt_blank_unit():
    doc = TextDocument.parse("a\nb\n\nc\n", unit="blank")
    assert [s.source for s in doc.segments] == ["a\nb", "c"]


def test_md_guide_structure_preserved(testdata):
    text = (testdata / "02-guide-en.md").read_text(encoding="utf-8")
    doc = MarkdownDocument.parse(text)
    assert doc.render() == text  # nothing translated -> identical
    out = fake_translate(doc)
    assert structure(out) == structure(text)
    assert "https://example.com/support" in out
    assert "**Export CSV**" in out


SAMPLE = """# Title

Intro with `code()` and a [link](https://a.example/x?y=1) and ![img](pic.png).

Setext heading
--------------

> quoted line one
> line two

1. first
2. second with <b>html</b>
   - nested item

```python
print("keep me")
```

    indented code

| A | B |
|---|:-:|
| a1 | see https://u.example |

[ref]: https://ref.example
"""


def test_md_protects_code_urls_html():
    doc = MarkdownDocument.parse(SAMPLE)
    texts = [s.text for s in doc.segments]
    joined = "\n".join(texts)
    assert "code()" not in joined
    assert "https://a.example" not in joined
    assert "pic.png" not in joined
    assert "<b>" not in joined
    assert "keep me" not in joined
    out = fake_translate(doc)
    assert structure(out) == structure(SAMPLE)
    assert 'print("keep me")' in out and "    indented code" in out
    assert "[ref]: https://ref.example" in out
    assert "--------------" in out
    assert "> T(quoted line one line two)" in out or "> T(quoted line one\nline two)" not in out
    assert re.search(r"^   - T\(nested item\)$", out, re.M)


def test_md_placeholder_loss_is_reported():
    doc = MarkdownDocument.parse("Use `x` here.\n")
    seg = doc.segments[0]
    seg.translation = seg.restore("dropped it")
    assert any(w.startswith("placeholder-lost") for w in seg.warnings)
    assert "`x`" in seg.translation


def test_protect_link_text_visible():
    body, prot = protect("see [the page](http://x) now")
    assert "the page" in body and "http://x" not in body
    assert prot == ["(http://x)"]
