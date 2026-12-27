"""What a document calls itself (core/file_title).

Questions: which line of a Markdown file or an HTML page is its title; does a placeholder,
another kind of file or an unreadable one give None; is the text one plain, bounded line; is
a changed file read again.
"""
import os

import pytest

from core.file_title import TITLE_MAX, title_of


@pytest.mark.parametrize("name,text,title", [
    ("a.md", "# Weekly report\n\ntext", "Weekly report"),
    ("b.md", "---\ntitle: \"Canvas: read and edit\"\ndate: 2026-12-27\n---\n# Another", "Canvas: read and edit"),
    ("c.md", "---\ndate: 2026-12-27\n---\n\n## 导航重设计\n", "导航重设计"),
    ("d.md", "# See [the plan](http://x.y/z) **now**\n", "See the plan now"),
    ("e.md", "plain text only", None),
    ("f.html", "<html><head><TITLE>\n GitHub Community &amp; Weekly\n</TITLE>", "GitHub Community & Weekly"),
    ("g.html", "<title>Document</title><h1 class='x'>Bots redesign</h1>", "Bots redesign"),
    ("h.htm", "<title>index</title><p>x</p>", None),
    ("i.png", "# not text", None),
    ("j.md", "# Index\n", None),
    ("k.md", "---\ntitle: >\n  A folded\n  title\n---\n", "A folded title"),
    ("l.md", "---\ntitle: null\n---\n# The heading\n", "The heading"),
    ("m.md", "---\ntitle: \"A plan\" # draft\n---\n", "A plan"),
    ("n.md", "---\ntitle: [broken\n---\n# Still named\n", "Still named"),
    ("o.md", "\ufeff# Main title\n\n## Section one\n", "Main title"),
    ("p.md", "```sh\n# install deps\n```\n# Set up\n", "Set up"),
    ("p2.md", "````md\n```\n# in\n```\n````\n# Out\n", "Out"),
    ("p3.md", "```a``` text\n# Real\n", "Real"),
    ("p4.md", "```sh\n```python\n# c\n```\n# Out\n", "Out"),
    ("k2.md", "---\na: !!timestamp x\n---\n# Named\n", "Named"),
    ("k3.md", "---\na: !!bool x\n---\n# Named\n", "Named"),
    ("t2.html", "<link rel=icon href=\"data:image/svg+xml,<svg xmlns='x'></svg>\"><title>My Page</title><h1>Other</h1>", "My Page"),
    ("q.md", "# Learning C#\n", "Learning C#"),
    ("r.md", "# How __init__.py works ##\n", "How __init__.py works"),
    ("s.html", "<h1><span>Real</span> one</h1><h1>Second</h1>", "Real one"),
    ("t.html", "<body><svg><title>Close icon</title></svg><h1>The page</h1>", "The page"),
])
def test_the_title_a_document_gives_itself(tmp_path, name, text, title):
    (tmp_path / name).write_text(text, encoding="utf-8")
    assert title_of(tmp_path / name) == title


def test_one_plain_bounded_line_and_none_for_a_missing_file(tmp_path):
    f = tmp_path / "x.md"
    f.write_text("# a\u202eb\tc " + "w" * 500)
    got = title_of(f)
    assert got.startswith("ab c w") and len(got) <= TITLE_MAX and got.endswith("…")
    assert title_of(tmp_path / "none.md") is None


def test_another_encoding_gives_none_and_a_character_cut_at_the_limit_does_not(tmp_path):
    (tmp_path / "gbk.md").write_bytes("# 周报 weekly\n".encode("gbk"))
    assert title_of(tmp_path / "gbk.md") is None
    (tmp_path / "long.md").write_text("# 长文档\n" + "字" * 9000, encoding="utf-8")
    assert title_of(tmp_path / "long.md") == "长文档"


def test_a_changed_file_is_read_again(tmp_path):
    f = tmp_path / "x.md"
    f.write_text("# One\n")
    assert title_of(f) == "One"
    f.write_text("# Two, longer\n")
    os.utime(f, ns=(1, 1))
    assert title_of(f) == "Two, longer"
