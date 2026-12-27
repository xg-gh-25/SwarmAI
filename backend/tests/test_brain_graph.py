"""Tests for core/brain_graph — the entries of MEMORY.md, EVOLUTION.md and STEERING.md for the
page of what every reply carries: type counts (nodes: only types that have entries, in display
order), every entry with its date, its text and what withdraws it, newest first.
"""
from __future__ import annotations

import pytest

from core.brain_graph import (
    EVOLUTION_DISPLAY_ORDER, MEMORY_DISPLAY_ORDER, build_brain_graph, build_evolution_graph,
    build_rules_graph,
)
from core.ddd_entry_lifecycle import VALID_TYPES


SAMPLE = """
## Principles
- [principle] **P-one** — first principle (2026-08-01)
  <!-- ref:3 | last:2026-08-01 | decay:active -->
- [principle] **P-two** — second principle (2026-07-01)
  <!-- ref:0 | last:2026-07-01 | decay:dormant -->

## Pitfalls
- [pitfall] **Pit-one** — a trap (2026-08-02)
  <!-- ref:1 | last:2026-08-02 | decay:active -->
"""


# ── MEMORY ──────────────────────────────────────────────────────────────────
def test_nodes_are_only_types_with_entries_in_display_order():
    g = build_brain_graph(SAMPLE)
    assert g["nodes"] == [{"type": "principle", "count": 2}, {"type": "pitfall", "count": 1}]
    assert g["total"] == 3


def test_entries_carry_type_and_date_and_are_newest_first():
    g = build_brain_graph(SAMPLE)
    assert [(e["title"], e["type"], e["date"]) for e in g["entries"]] == [
        ("Pit-one", "pitfall", "2026-08-02"),
        ("P-one", "principle", "2026-08-01"),
        ("P-two", "principle", "2026-07-01"),
    ]
    assert all({"title", "meta", "type", "date", "text", "anchor"} <= set(e) for e in g["entries"])


def test_date_is_the_trailing_stamp_not_an_earlier_date_in_the_text():
    body = ("## Pitfalls\n"
            "- [pitfall] **Sev-2 (2026-10-17): a recovery path removed** — fixed later. "
            "(2026-11-02, run_abc)\n")
    g = build_brain_graph(body)
    assert g["entries"][0]["date"] == "2026-11-02"


def test_date_falls_back_to_the_line_date_then_last_referenced_then_none():
    body = ("## Guidelines\n"
            "- [guideline] **Dated in line** — seen (2026-09-09 once, then again\n"
            "- [guideline] **Only referenced** — no date in text\n"
            "  <!-- ref:1 | last:2026-09-01 | decay:active -->\n"
            "- [guideline] **Undated** — nothing at all\n")
    g = build_brain_graph(body)
    assert [(e["title"], e["date"]) for e in g["entries"]] == [
        ("Dated in line", "2026-09-09"), ("Only referenced", "2026-09-01"), ("Undated", None)]


def test_newest_first_even_when_the_file_is_not_in_date_order():
    # the live MEMORY.md is grouped by section, so the newest entry can sit anywhere
    body = ("## Principles\n- [principle] **Old** — x (2026-01-01)\n"
            "## Guidelines\n- [guideline] **New** — y (2026-11-18)\n"
            "## Pitfalls\n- [pitfall] **Mid** — z (2026-06-01)\n")
    g = build_brain_graph(body)
    assert [e["title"] for e in g["entries"]] == ["New", "Mid", "Old"]


def test_equal_dates_keep_document_order():
    body = "## Pitfalls\n" + "".join(f"- [pitfall] **T{i}** — x (2026-11-02)\n" for i in range(4))
    assert [e["title"] for e in build_brain_graph(body)["entries"]] == ["T0", "T1", "T2", "T3"]


def test_total_equals_sum_of_node_counts():
    g = build_brain_graph(SAMPLE)
    assert g["total"] == sum(n["count"] for n in g["nodes"]) == len(g["entries"])


def test_empty_content_safe():
    g = build_brain_graph("")
    assert g["nodes"] == [] and g["entries"] == [] and g["total"] == 0


def test_memory_display_order_is_exactly_the_seven_valid_types():
    assert set(MEMORY_DISPLAY_ORDER) == set(VALID_TYPES)
    assert len(MEMORY_DISPLAY_ORDER) == len(VALID_TYPES)


def test_valid_types_tuple_unchanged():
    assert VALID_TYPES == ("guideline", "pitfall", "decision", "model", "process",
                           "principle", "correction")


# ── EVOLUTION ───────────────────────────────────────────────────────────────
EVO_SAMPLE = """# SwarmAI Evolution Registry

## Design Philosophy — What "Evolution" Means

### Evolution Target Hierarchy

Some narrative text that is NOT a real entry.

### Core Principle

More narrative.

## Corrections Captured

### C093 | 2026-11-01 · CLASS B: observe before asserting
- **Correction**: **Assert a state only from an observation made in this turn** Before I say…

### C103 | 2026-11-24
- **Correction**: **[C-bias] Next-step proposals stay one-by-one when the found work has independent parts: propose one plan** After…

### C098 | 2026-11-02
- **Correction**: **Whoever dispatched a Hive run judges its landing; ask the person only for what the agent cannot decide** I left…

## Governance Candidates

| ID | Proposed Rule |
|----|--------------|

## Competence Learned

### K001 | 2026-10-29
- **Competence**: **The agent must know its CDF** The CDF is…

### K003 | 2026-10-30
- **Competence**: **Authorship line written as 'Claude' instead of 'SwarmAI' — a recurring mistake** When…

## Failed Evolutions
"""


def test_evolution_counts_competence_entries():
    # the K entries under "## Competence Learned" were missed before (15 shown of 18)
    g = build_evolution_graph(EVO_SAMPLE)
    assert g["nodes"] == [{"type": "correction", "count": 3}, {"type": "competence", "count": 2}]
    assert g["total"] == 5


def test_evolution_entries_newest_first_with_date_id_and_label():
    g = build_evolution_graph(EVO_SAMPLE)
    assert [(e["id"], e["date"], e["type"]) for e in g["entries"]] == [
        ("C103", "2026-11-24", "correction"),
        ("C098", "2026-11-02", "correction"),
        ("C093", "2026-11-01", "correction"),
        ("K003", "2026-10-30", "competence"),
        ("K001", "2026-10-29", "competence"),
    ]
    labels = {e["id"]: e["label"] for e in g["entries"]}
    # the header's own text when it has one; else the body's bold, tags dropped, cut
    # where it turns into its explanation
    assert labels["C093"] == "CLASS B: observe before asserting"
    assert labels["C103"] == "Next-step proposals stay one-by-one when the found work has independent parts"
    assert labels["C098"] == "Whoever dispatched a Hive run judges its landing"
    assert labels["K003"] == "Authorship line written as 'Claude' instead of 'SwarmAI'"
    assert labels["K001"] == "The agent must know its CDF"
    # title stays the full header (backward compatible)
    assert g["entries"][0]["title"] == "C103 | 2026-11-24"


def test_evolution_block_body_stops_at_the_next_section():
    # a ## section between two blocks is not part of the first block's body
    g = build_evolution_graph("### C001 | 2026-01-01\n## Other\n- **Correction**: **Not mine** x\n")
    # nothing past the id and the date, no bold in its body: no label (the UI shows the id)
    assert g["entries"][0]["label"] == ""


def test_evolution_filters_structural_headers():
    g = build_evolution_graph(EVO_SAMPLE)
    assert all(e["type"] != "entry" for e in g["entries"])


def test_evolution_older_kinds_still_classify():
    body = ("### CLASS A: Confidence Skip Process\n- x\n"
            "### class foo lowercase\n- x\n"
            "### DATA-POINT — held the knowledge\n- x\n"
            "### C049 | 2026-08-11 [Bias A]\n- **Pattern**: improve-before-justify\n")
    g = build_evolution_graph(body)
    by_kind = {n["type"]: n["count"] for n in g["nodes"]}
    assert by_kind == {"class": 2, "correction": 1, "data-point": 1}
    assert g["total"] == sum(by_kind.values())
    # a header whose rest is only a tag and a body without a bold title has no label;
    # the header itself is not repeated as one ("C049 · C049 | 2026-08-11 [Bias A]")
    c049 = next(e for e in g["entries"] if e["id"] == "C049")
    assert c049["label"] == "" and c049["title"] == "C049 | 2026-08-11 [Bias A]"


def test_a_competence_header_with_only_its_id_and_date_has_no_label():
    g = build_evolution_graph("## Competence Learned\n### K001 | 2026-10-29\n- plain text, no bold\n")
    (e,) = g["entries"]
    assert (e["id"], e["type"], e["label"]) == ("K001", "competence", "")


def test_evolution_nodes_follow_display_order():
    g = build_evolution_graph(EVO_SAMPLE + "### CLASS Z: pattern\n- x\n")
    order = [n["type"] for n in g["nodes"]]
    assert order == [k for k in EVOLUTION_DISPLAY_ORDER if k in order]
    assert order[0] == "class"


def test_evolution_empty_safe():
    g = build_evolution_graph("")
    assert g["nodes"] == [] and g["entries"] == [] and g["total"] == 0


# ── What an entry says, and what withdraws it ───────────────────────────────
MARK = "<!-- cand:cand-{}.unit -->"


def test_a_memory_entry_carries_its_text_and_the_anchor_of_its_own_marker():
    body = ("## Decisions\n"
            f"- [decision] **Ship on green** Push only what passed. **Why:** a red main stops everyone. {MARK.format('aa1')}\n"
            "  <!-- source:S7 -->\n"
            "- [decision] **Written by hand** — no marker here (2026-01-01)\n"
            "  and a second line\n")
    g = build_brain_graph(body)
    by = {e["title"]: e for e in g["entries"]}
    kept = by["Ship on green"]
    assert kept["text"] == "Push only what passed. **Why:** a red main stops everyone."
    assert kept["anchor"] == ".context/MEMORY.md#Decisions#cand:cand-aa1.unit"
    hand = by["Written by hand"]
    assert hand["text"] == "no marker here (2026-01-01)\n  and a second line"
    assert hand["anchor"] is None


def test_the_anchor_is_the_one_a_withdrawal_resolves():
    # governed_edit.withdraw finds the entry by the identity units.parse_text gives it
    from core.ingestion.units import parse_text
    body = f"## Pitfalls\n- [pitfall] **Trap** — x {MARK.format('bb2')}\n"
    (unit,) = parse_text(body, "MEMORY.md", rel=".context/MEMORY.md")
    assert build_brain_graph(body)["entries"][0]["anchor"] == unit.anchor


def test_an_evolution_entry_says_its_block_without_the_title_twice():
    body = ("## Corrections Captured\n"
            "### C201 | 2026-12-01\n"
            f"- **Correction**: **Ask once** Then act. **Why:** asked three times. {MARK.format('cc3')}\n\n"
            "### C202 | 2026-12-02\n"
            "- **Correction**: **Read the design first: the reference is named in the task** I guessed.\n")
    by = {e["id"]: e for e in build_evolution_graph(body)["entries"]}
    assert by["C201"]["text"] == "Then act. **Why:** asked three times."
    assert by["C201"]["anchor"] == ".context/EVOLUTION.md#Corrections Captured#cand:cand-cc3.unit"
    # its title is only the start of its sentence: the sentence stays whole
    assert by["C202"]["label"] == "Read the design first"
    assert by["C202"]["text"].startswith("**Read the design first: the reference is named")
    assert by["C202"]["anchor"] is None


def test_an_entry_folded_into_a_class_never_lends_it_its_anchor():
    # withdrawing by the folded unit's marker would take out only its line
    body = ("## Corrections Captured\n"
            "### C081 | 2026-12-01 · CLASS: reply language\n"
            "**Holds:** C079\n"
            f"- C079 (2026-11-01): an older one {MARK.format('dd4')}\n")
    (e,) = build_evolution_graph(body)["entries"]
    assert e["anchor"] is None


STEERING = """<!-- YOUR FILE.
     - An example in a comment is no rule
-->
# Steering

> **What this file is:** guidance.

## Standing Rules

_(Permanent rules that apply every session.)_

- Always answer in the language I write in,
  whatever the tools print
- When I say ship:
  - commit
  - push
Never deploy on a Friday.

## 系统追加（自动提取）
- [guideline] **Short messages** Draft the short form first. (2026-12-02) <!-- cand:cand-ee5.unit -->

---
"""


def test_rules_are_what_the_person_wrote_and_what_was_kept_from_their_words():
    g = build_rules_graph(STEERING)
    assert g["nodes"] == [{"type": "rule", "count": 4}] and g["total"] == 4
    kept, *own = g["entries"]            # dated first, then the file's order
    assert (kept["title"], kept["text"], kept["meta"]) == (
        "Short messages", "Draft the short form first. (2026-12-02)", "系统追加（自动提取）")
    assert kept["anchor"] == ".context/STEERING.md#系统追加（自动提取）#cand:cand-ee5.unit"
    assert [(e["title"], e["text"], e["anchor"]) for e in own[:2]] == [
        ("Always answer in the language I write in, whatever the tools print", "", None),
        ("When I say ship:", "- commit\n- push", None),
    ]
    assert own[2]["title"] == "Never deploy on a Friday."


def test_every_rule_of_the_person_is_there_with_its_whole_first_line():
    g = build_rules_graph("""# Steering
> The file about itself.
_Edit anytime._

## Standing Rules
- **Never** commit to main without asking
- _Never_ push to _main_
- **Tests first.** A failing one before the fix. (2026-11-03)

#1 rule: be brief

> Always answer in English

_No emoji._

_(Nothing set.)_
---
_Standing rules stay until you remove them._
""")
    assert [(e["title"], e["text"], e["date"]) for e in g["entries"]] == [
        ("Tests first.", "A failing one before the fix. (2026-11-03)", "2026-11-03"),
        ("**Never** commit to main without asking", "", None),
        ("_Never_ push to _main_", "", None), ("#1 rule: be brief", "", None),
        ("Always answer in English", "", None), ("_No emoji._", "", None)]


def test_a_comment_after_a_kept_rule_is_not_its_text():
    g = build_rules_graph("## Standing Rules\n- [guideline] **Short** Two lines. <!-- cand:cand-1.unit -->\n"
                          "<!--\nExamples:\n- an example\n-->\n")
    assert [(e["title"], e["text"]) for e in g["entries"]] == [("Short", "Two lines.")]
    # what stands behind the comment is the person's own
    g = build_rules_graph("## Standing Rules\n- [guideline] **Short** Two lines. <!-- cand:cand-1.unit -->\n"
                          "<!--\nan example\n-->\nMy other rule\n- **Never** push\n")
    assert [e["title"] for e in g["entries"]] == ["Short", "My other rule", "**Never** push"]


def test_a_list_after_an_empty_line_belongs_to_the_rule_above_it():
    g = build_rules_graph("## Standing Rules\n- When I say ship:\n\n  - commit\n  - push\n\n- Next\n")
    assert [(e["title"], e["text"]) for e in g["entries"]] == [("When I say ship:", "- commit\n- push"), ("Next", "")]


@pytest.mark.parametrize("build, content", [
    (build_brain_graph, "## Pitfalls\n- [pitfall] **First** a <!-- cand:cand-1.unit -->\n"
                        "- [pitfall] **Second** b <!-- cand:cand-1.unit -->\n"
                        "- [pitfall] **Third** c <!-- cand:cand-3.unit -->\n"),
    (build_rules_graph, "## Standing Rules\n- [guideline] **First** a <!-- cand:cand-1.unit -->\n"
                        "- [guideline] **Second** b <!-- cand:cand-1.unit -->\n"
                        "- [guideline] **Third** c <!-- cand:cand-3.unit -->\n"),
    (build_evolution_graph, "## Corrections Captured\n### C001 | 2026-01-01\n- **Correction**: **First** a <!-- cand:cand-1.unit -->\n"
                            "### C002 | 2026-01-01\n- **Correction**: **Second** b <!-- cand:cand-1.unit -->\n"
                            "### C003 | 2026-01-01\n- **Correction**: **Third** c <!-- cand:cand-3.unit -->\n"),
])
def test_a_copied_marker_withdraws_neither_entry(build, content):
    # the withdrawal takes the first entry with the marker: asked on the second, it would
    # take out the other one
    anchors = [(e["anchor"] or "").rsplit(":", 1)[-1] for e in build(content)["entries"]]
    assert anchors == ["", "", "cand-3.unit"]


def test_the_shipped_files_hold_no_entry_yet():
    # their guidance to the reader is no entry, on the first day of an install
    from pathlib import Path
    seeds = Path(__file__).resolve().parents[1] / "context"
    for name, build in (("STEERING", build_rules_graph), ("MEMORY", build_brain_graph),
                        ("EVOLUTION", build_evolution_graph)):
        assert build((seeds / f"{name}.md").read_text(encoding="utf-8"))["entries"] == [], name


def test_the_route_serves_each_file(tmp_path, monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    import config
    from routers.eval import router
    ctx = tmp_path / ".context"
    ctx.mkdir()
    (ctx / "MEMORY.md").write_text("## Pitfalls\n- [pitfall] **M** x\n", encoding="utf-8")
    (ctx / "EVOLUTION.md").write_text("### C001 | 2026-01-01\n- **Correction**: **E** x\n", encoding="utf-8")
    (ctx / "STEERING.md").write_text("## Standing Rules\n- S\n", encoding="utf-8")
    monkeypatch.setattr(config, "get_swarmws", lambda: tmp_path)
    app = FastAPI()
    app.include_router(router, prefix="/api")
    client = TestClient(app)
    path = next(r.path for r in app.routes if r.path.endswith("/brain-graph"))
    got = {s: client.get(path, params={"source": s}).json()["entries"][0]["type"]
           for s in ("memory", "evolution", "rules")}
    assert got == {"memory": "pitfall", "evolution": "correction", "rules": "rule"}
    # a file that is not there is empty, not an error
    (ctx / "STEERING.md").unlink()
    assert client.get(path, params={"source": "rules"}).json() == {"nodes": [], "entries": [], "total": 0}
    # one that cannot be read is an error, never "no entries"
    (ctx / "MEMORY.md").write_bytes(b"## Pitfalls\n- [pitfall] **M** \xff\n")
    assert client.get(path).status_code == 503
