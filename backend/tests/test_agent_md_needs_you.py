"""AGENT.md § Escalation and the module docstrings say how Swarm's Needs You items are
carried now: without a click, through the Swarm Out session, bounded, and reaching the
person only with one of four reasons. None of them still describes the click.
"""
from __future__ import annotations

from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]


def _admission() -> str:
    text = (BACKEND / "context" / "AGENT.md").read_text(encoding="utf-8")
    start = text.index("**Needs You admission")
    return text[start:text.index("### Fixing review findings", start)]


def test_agent_md_names_the_four_reasons_and_the_automatic_path():
    rule = " ".join(_admission().split())
    for words in ("an intent only they know", "an irreversible or off-machine act",
                  "their data or privacy reaching others", "their sign-in, account or money",
                  "without a click", "Swarm Out session", "bounded number of attempts",
                  "attempts spent are no reason of the person's"):
        assert words in rule, words
    assert "already tried and could not move" not in rule      # the old fifth reason
    assert "hands its work to an attended Swarm session" not in rule


def test_no_docstring_or_rule_describes_the_click():
    for rel in ("context/AGENT.md", "core/attention_auto.py", "core/attention_authority.py",
                "core/todo_handoff.py", "core/swarm_hub.py"):
        text = (BACKEND / rel).read_text(encoding="utf-8")
        assert "Hand to Swarm" not in text, rel
        assert "attended Swarm session" not in text, rel
