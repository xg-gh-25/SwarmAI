"""Where a task runs (this machine or a Hive) is judged at intake (AGENT R1).

The rule is text the agent reads every turn, and its skill (s_swarm-out) must trigger when
R1 leans a task to a Hive and say the same conditions. These assertions pin the content the
agent relies on: a lean-to-Hive list, a stay-local list, dispatching without waiting for an
answer (the Hives are the person's own, like a background sub-agent or a lead run's child),
a run's off-Hive actions still the person's, the person's "keep it local", and with no Hive a
proposal made once for long work, never per task.
"""
from __future__ import annotations

import re
from pathlib import Path

import yaml

BACKEND = Path(__file__).resolve().parents[1]


def _r1() -> str:
    text = (BACKEND / "context" / "AGENT.md").read_text(encoding="utf-8")
    match = re.search(r"\*\*R1\..*?(?=\n\*\*R2\.)", text, re.S)
    assert match, "AGENT.md has no R1"
    return " ".join(match.group(0).split())


def _skill() -> tuple[dict, str]:
    text = (BACKEND / "skills" / "s_swarm-out" / "SKILL.md").read_text(encoding="utf-8")
    _, front, body = text.split("---", 2)
    return yaml.safe_load(front), " ".join(body.split())


SHARED = ["long", "full or bugfix pipeline run", "independent parts", "busy",
          "interactive back-and-forth", "small change",
          "internal or private resources and no SSH machine reaches them", "private_reach",
          "this machine's own data, build or daemon", "say in one line where it went and why"]

# What stays with the dispatching session and what goes to a worker: first whether the task can
# stand alone (a worker gets only the task text, the Brain and the repos); only then length and place.
STANDS_ALONE = ["ask whether the task can stand alone",
                "a worker gets only the task text, the Brain and the repositories",
                "facts that only this conversation or this machine holds",
                "cannot be written into the task, the Brain or a repository",
                "the person's answers along the way",
                "a design or trade-off they will help decide, any interactive back-and-forth",
                "facts only this machine reaches may go to a local sub-agent",
                "however long it is", "carrying out a settled design",
                "an investigation with one clear question",
                "a review that gains from not seeing", "Judging what comes back is always"]


def test_agent_r1_and_swarm_out_say_where_work_runs():
    r1 = _r1()
    for phrase in SHARED:
        assert phrase in r1, phrase
    assert "without waiting for an answer" in r1
    assert "their own SwarmAI on their own account" in r1
    assert "still needs the person" in r1
    assert 'say "keep it local"' in r1
    assert "With no Hive, everything runs locally, and I propose one once when the work is long" in r1
    for phrase in STANDS_ALONE:
        assert phrase in r1, phrase
    assert "The conductor keeps the parts that cannot stand alone" in r1
    assert "only once they accept" not in r1 and "Never dispatch without" not in r1

    front, body = _skill()
    assert "AGENT R1 leans a task you took to a Hive" in front["description"]
    section = body.split("## Where a task runs", 1)[1].split("## When to ask", 1)[0]
    for phrase in SHARED:
        assert phrase in section, phrase
    assert "do not wait for an answer" in section and "still need the person" in section
    assert "dispatch only once they accept" not in section
    assert "No Hive: run it here, and propose a Hive once when the work is long, never per task" in section
    for phrase in STANDS_ALONE:
        assert phrase in section, phrase
    steps = body.split("## Steps", 1)[1]
    assert "or the person's answers along the way, it is not a Hive task: do that part here, and " \
        "dispatch only the parts that stand alone" in steps
