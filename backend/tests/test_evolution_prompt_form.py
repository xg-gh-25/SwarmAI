"""EVOLUTION.md is the record; the prompt carries the rules (design
docs/design/2026-12-28-evolution-prompt-form.md). The file grew from 7K to 60K tokens in a
month and every prompt carried all of it, because each repeat of a known mistake added a line."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from core import memory_injection as mi  # noqa: E402
from core.ingestion import repeat_classes, untrusted_fence, writer  # noqa: E402

HEAD = "# SwarmAI Evolution Registry\n\n## Design notes\n\nLong prose about evolution.\n\n## Corrections Captured\n\n"


def _once(n: int, day: str = "2026-12-01", kind: str = "C") -> str:
    word = "Correction" if kind == "C" else "Competence"
    return (f"### {kind}{n:03d} | {day}\n- **{word}**: **Rule {n}; signal {n}** Body of {n}.\n"
            f"<!-- cand:cand-{n}.unit | source:S7 -->\n")


@pytest.fixture(autouse=True)
def _nothing_external(monkeypatch):
    monkeypatch.setattr(untrusted_fence, "external_ids", lambda ids: frozenset())


def test_a_repeat_of_a_known_kind_adds_nothing_to_the_prompt():
    block = writer._fold_into(_once(1).rstrip(), "- C002 (2026-12-02): Again <!-- cand:cand-2.unit -->", "C002")
    before, anchors = mi.evolution_prompt(HEAD + block)
    for n in range(3, 53):
        block = writer._fold_into(block, f"- C{n:03d} (2026-12-03): Again {n} <!-- cand:cand-{n}.unit -->",
                                  f"C{n:03d}")
    assert "C052" in block                                # the file keeps every one
    after, _ = mi.evolution_prompt(HEAD + block)
    assert after == before
    assert "Body of 1." in after and "Again" not in after and "Holds" not in after
    assert anchors == (".context/EVOLUTION.md#Corrections Captured#cand:cand-1.unit",)


def test_an_entry_seen_once_gives_its_title_and_its_rule_when_it_happens_again():
    text, anchors = mi.evolution_prompt(HEAD + _once(1))
    assert "- C001: Rule 1; signal 1" in text and "Body of 1." not in text and anchors == ()
    again = writer._fold_into(_once(1).rstrip(), "- C002 (2026-12-02): Again <!-- cand:cand-2.unit -->", "C002")
    text, _ = mi.evolution_prompt(HEAD + again)
    assert "Body of 1." in text


@pytest.mark.parametrize("title", [
    "Use **kwargs only** when; signal",                       # bold inside the bold
    "Pass **kwargs on; signal",                               # two stars that open nothing
    "Pass `**kwargs` and `f(**a)`; signal",                   # in code they are no bold
    "Never **skip** a (**slow**) test; signal.",
    "Read 2 ** 3 as a power; signal",
    "先读代码：**不要猜。** 再改；信号。",
    "不要**直接**改；信号",
])
def test_a_title_is_read_to_the_mark_that_ends_it(title, tmp_path):
    entry = _once(1).replace("Rule 1; signal 1", title).replace("Body of 1.", "Body of 1. **Why:** it **broke** once.")
    text, _ = mi.evolution_prompt(HEAD + entry)
    assert f"- C001: {title}\n" in text + "\n" and "Body of 1." not in text
    # the repeat classes read the same title
    (tmp_path / ".context").mkdir()
    (tmp_path / ".context" / "EVOLUTION.md").write_text(HEAD + entry, encoding="utf-8")
    assert repeat_classes.class_index(tmp_path).title("C001") == title


def test_one_time_entries_are_bounded_newest_first_and_the_rest_is_counted():
    many = "\n".join(_once(n, f"2026-11-{n:02d}") for n in range(1, 31))
    text, _ = mi.evolution_prompt(HEAD + many)
    shown = [line for line in text.splitlines() if line.startswith("- C")]
    assert len(shown) == mi.EVOLUTION_ONCE_SHOWN and shown[0].startswith("- C030")
    assert f"({30 - mi.EVOLUTION_ONCE_SHOWN} older entries" in text and "--in evolution" in text
    assert "Long prose" not in text


def test_a_file_with_no_entry_goes_in_as_it_is():
    text, anchors = mi.evolution_prompt(HEAD + "_No corrections recorded yet._\n")
    assert "Long prose" in text and anchors == ()


def test_an_external_entry_is_fenced_in_both_forms(monkeypatch):
    monkeypatch.setattr(untrusted_fence, "external_ids",
                        lambda ids: frozenset(i for i in ids if i in ("cand-1.unit", "cand-3.unit")))
    kind = writer._fold_into(_once(1).rstrip(), "- C002 (2026-12-02): Again <!-- cand:cand-2.unit -->", "C002")
    text, _ = mi.evolution_prompt(HEAD + kind + "\n\n" + _once(3) + "\n" + _once(4))
    fenced = [part.split("</untrusted-entry>")[0] for part in text.split(untrusted_fence.FENCE_OPEN)[1:]]
    assert len(fenced) == 2 and "Body of 1." in fenced[0] and "Rule 3" in fenced[1]
    assert not any("Rule 4" in part for part in fenced)


def test_the_loader_carries_the_rules_and_records_them(tmp_path):
    path = tmp_path / ".context" / "EVOLUTION.md"
    path.parent.mkdir()
    kind = writer._fold_into(_once(1).rstrip(), "- C002 (2026-12-02): Again <!-- cand:cand-2.unit -->", "C002")
    path.write_text(HEAD + kind + "\n\n" + _once(3), encoding="utf-8")
    sel = mi.select_context_file(path, conn=None)
    assert "Body of 1." in sel.text and "cand:" not in sel.text and "Again" not in sel.text
    assert sel.anchors == (".context/EVOLUTION.md#Corrections Captured#cand:cand-1.unit",)


def test_an_entry_of_an_older_format_or_written_by_hand_is_named_not_lost():
    text, _ = mi.evolution_prompt(
        HEAD + "### X001 | 2026-05-01\n- **Correction**: never push unasked\n\n"
        "### C012 | 2026-05-02 | Never push to main\n- a plain bullet\n<!-- cand:cand-12.unit -->\n\n"
        "### Ask before you delete\n- because\n\n" + _once(20)
        + "\n## Failed Evolutions\n\n### F001 | 2026-05-03\nA thing that failed.\n")
    for line in ("- X001: **Correction**: never push unasked", "- C012: Never push to main",
                 "- Ask before you delete", "- C020: Rule 20; signal 20", "- F001: A thing that failed."):
        assert line in text, line


def test_one_external_marker_among_several_fences_the_title(monkeypatch):
    monkeypatch.setattr(untrusted_fence, "external_ids",
                        lambda ids: frozenset(i for i in ids if i == "cand-1.unit"))
    text, _ = mi.evolution_prompt(HEAD + "### C012 | 2026-05-02\n- **Correction**: **evil** x <!-- cand:cand-1.unit -->\n"
                                         "- more\n<!-- cand:cand-2.unit -->\n")
    assert "evil" in text.split(untrusted_fence.FENCE_OPEN)[1].split("</untrusted-entry>")[0]


def test_the_mistake_audit_counts_as_delivered_only_what_the_prompt_carries(tmp_path):
    from jobs.handlers import brain_mistake_audit as audit
    path = tmp_path / "EVOLUTION.md"
    kind = writer._fold_into(_once(1).rstrip(), "- C002 (2026-12-02): Again the same <!-- cand:cand-2.unit -->", "C002")
    path.write_text(HEAD + kind + "\n\n" + "\n".join(_once(n, f"2026-11-{n:02d}") for n in range(3, 30)), encoding="utf-8")

    def delivered(text):
        return audit._delivered(None, tmp_path, {"mode": "chat", "date": "2026-12-28"},
                                {"store": "context", "path": str(path), "text": text})
    assert delivered(kind) is True and delivered(_once(29)) is True
    assert delivered("- C002 (2026-12-02): Again the same <!-- cand:cand-2.unit -->") is None
    assert delivered(_once(3)) is None                       # older than the newest shown
