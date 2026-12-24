"""A message in another language than the Brain: accidental matches are dropped and the
agent is told to search in the Brain's language (core.knowledge_language)."""
import json
import sqlite3
from datetime import datetime, timedelta, timezone

import pytest

from core import knowledge_language as kl
from core import session_router as sr
from core.injected_blocks import (RECALL_HEADER, RECALL_HINT, RECALL_MISS, RECALL_PROVENANCE,
                                  strip_injected_blocks)

EN = "\n".join(f"- [decision] **Rule {i}** The dispatcher retries a stalled run once and then "
               f"reports the cause to its owner, number {i}." for i in range(60))
ZH = "- [guideline] **派发任务的展示分两层** 派发任务超时以后，展示分成两层，后者在前者上加一条规则。"
MIXED = f"# TECH\n\n## Architecture\n\n{ZH}\n\n{EN}\n\n- [pitfall] **ship_ledger lock** the ship_ledger lock is held while SHIP reads.\n"


def _main(docs):
    shares = kl.brain_languages(docs)
    return max(shares, key=shares.get) if shares else None


def test_brain_language_is_what_most_of_it_is_written_in():
    assert _main({"TECH.md": MIXED}) == "latin"
    # a big document that opens with old entries in another language
    assert _main({"TECH.md": ZH * 400 + EN * 60}) == "latin"
    # one big document outweighs two small ones, though each is read in as many slices
    assert _main({"TECH.md": ZH * 8000, "A.md": EN * 6, "B.md": EN * 6}) == "zh"
    assert _main({}) is None


def test_mismatch_needs_two_known_and_different_languages():
    docs = {"TECH.md": MIXED}
    assert kl.mismatch("派发任务为什么会超时", docs) == ("zh", "latin", True)
    assert kl.mismatch("why does the dispatcher stall", docs) is None
    assert kl.mismatch("ok", docs) is None
    assert kl.mismatch("why does it stall", {"TECH.md": ZH * 50}) == ("latin", "zh", True)
    assert kl.mismatch("派发任务为什么会超时", {}) is None
    assert kl.mismatch("設定変更", {"TECH.md": "これは設定を変更するための説明です。" * 80}) is None


@pytest.fixture
def leg(tmp_path, monkeypatch):
    base = tmp_path / "Projects" / "P"
    (base / "2-understanding").mkdir(parents=True)
    monkeypatch.setenv("SWARM_WORKSPACE", str(tmp_path))
    metrics = []
    monkeypatch.setattr("core.recall_metrics.record_recall_metric",
                        lambda *a, **k: metrics.append(k))

    def run(text, message, signal="signal2_bound_repo"):
        (base / "2-understanding" / "TECH.md").write_text(text, encoding="utf-8")
        out = []
        sr._inject_ddd_for_active_project(None, message, ("P", signal), out.append)
        return "".join(out), metrics
    return run


def test_accidental_matches_are_dropped_and_the_agent_is_told_to_search(leg):
    block, metrics = leg(MIXED, "派发任务超时以后展示分成两层")
    assert "派发任务的展示分两层" not in block
    assert "The message is in Chinese, this Brain mostly in English" in block
    assert "cognition find --project P" in block
    assert metrics[-1] == {"hit_count": 0, "degraded_reason": "language_mismatch"}


def test_a_match_on_a_name_both_languages_share_is_kept(leg):
    block, metrics = leg(MIXED, "ship_ledger 的 lock 为什么一直占着")
    assert "ship_ledger lock" in block and "The message is in Chinese" in block
    assert metrics[-1]["hit_count"] >= 1


def test_a_match_on_shared_names_is_kept_even_in_the_messages_language(leg):
    named = MIXED.split("- [pitfall]")[0] + EN * 3 + "\n- [pitfall] **ship_ledger 的 lock 一直占着** 读取的时候锁没有放开，要先看谁拿着。\n"
    assert "一直占着" in leg(named, "ship_ledger 的 lock 为什么一直占着")[0]


def test_a_brain_with_a_real_part_in_the_messages_language_keeps_its_matches(leg):
    half = "# TECH\n\n## Architecture\n\n" + ZH + "\n" + "\n".join(
        f"- [decision] **第{i}条规则** 每次发布之前先检查一遍配置，再通知负责人确认结果。" for i in range(90)) + "\n\n" + EN
    block, _ = leg(half, "派发任务超时以后展示分成两层")
    assert "派发任务的展示分两层" in block and "The message is in Chinese" in block


def test_an_opener_without_keywords_still_gets_the_note(leg):
    assert not sr._extract_query_keywords("继续做吧")
    assert "The message is in Chinese" in leg(MIXED, "继续做吧")[0]


def test_same_language_is_unchanged(leg):
    block, metrics = leg(ZH + "\n", "派发任务超时以后展示分成两层")
    assert "The message is in" not in block
    assert metrics[-1]["degraded_reason"] is None
    block, _ = leg(MIXED, "zebra giraffe platypus burrows")
    assert block == ""          # bound repo, nothing matched: no second pointer


def test_an_entry_is_shown_only_when_it_covers_the_words_itself(leg, monkeypatch):
    """Recall returns a whole section, whose text holds every word somewhere; what the
    agent is shown is one entry of it, so that entry is what must cover the words."""
    from core import recall_multi
    text = ("# TECH\n\n## Architecture\n\n- [decision] **Wombat cache** flushed hourly.\n"
            "- [decision] **Quokka rule** about midnight snacks.\n"
            "- [decision] **Platypus burrow** depth.\n")
    section_hit = type("R", (), {"buckets": {"ddd": [{"doc": "TECH.md", "section": "Architecture"}]}})
    monkeypatch.setattr(recall_multi, "recall_all", lambda *a, **k: section_hit)
    assert leg(text, "wombat quokka platypus")[0] == ""     # one word each, never two
    assert "Wombat cache" in leg(text, "wombat cache flushed")[0]
    # the top-scored entry does not cover the words, a lower one does: that one is shown
    text = ("# TECH\n\n## Architecture\n\n- [decision] **Wombat wombat** wombat.\n"
            "- [decision] **Flush order** the cache is flushed by the scheduler, in the order the "
            "writers registered, and each of them waits for the one before it.\n")
    assert "Flush order" in leg(text, "wombat cache scheduler stall")[0]


def test_reworded_hints_are_stripped_and_so_are_the_earlier_ones():
    old_hint = ("\n\n_(Recall above is keyword/FTS-based — no semantic match. If it looks thin or "
                "off-topic for your task, re-search yourself: Grep `Knowledge/` with synonyms.)_")
    old_miss = (RECALL_HEADER + "\n_(Keyword recall found no direct match for this query. If prior "
                "context likely exists under different wording, Grep `Knowledge/` with synonyms.)_")
    for hint in (RECALL_HINT, old_hint):
        assert strip_injected_blocks(
            f"{RECALL_HEADER}\n{RECALL_PROVENANCE}body{hint}\n\n继续做") == "继续做"
    quoted = "- entry quoting `_(Recall above is keyword/FTS-based` in passing\n- another entry"
    assert strip_injected_blocks(
        f"{RECALL_HEADER}\n{RECALL_PROVENANCE}{quoted}{RECALL_HINT}\n\n继续做") == "继续做"
    for miss in (RECALL_MISS, old_miss):
        assert strip_injected_blocks(f"{miss}\n\n继续做") == "继续做"
        assert strip_injected_blocks(miss) == ""


def test_lookup_rate_counts_working_sessions_without_a_lookup():
    from scripts.brain_lookup_rate import rates
    now = datetime.now(timezone.utc)
    at = now.astimezone().replace(tzinfo=None)
    db = sqlite3.connect(":memory:")
    db.execute("CREATE TABLE messages (id INTEGER PRIMARY KEY, session_id, role, content, metadata, created_at)")

    def add(sid, role, text, i, kind="text"):
        db.execute("INSERT INTO messages(session_id, role, content, metadata, created_at) VALUES (?,?,?,?,?)",
                   (sid, role, json.dumps([{"type": kind, "text": text}]), "{}",
                    (at - timedelta(milliseconds=i)).isoformat()))
    for sid, n in (("searched", 4), ("never", 5), ("short", 3)):
        for i in range(n):
            add(sid, "user", f"message {i}", i)
    add("searched", "assistant", "Running: cognition find --query x", 0, "tool_use")
    add("never", "assistant", "you can run cognition find yourself", 0)
    assert rates(db, now, 1)[0] | {"week": ""} == {"week": "", "sessions": 2, "never_searched": 1}
