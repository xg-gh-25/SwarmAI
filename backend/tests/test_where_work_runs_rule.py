"""Where a task runs (this chat or a Hive) is judged by three questions, written once (AGENT R1).

The rule is text the agent reads every turn; its skill (s_swarm-out) triggers when R1 sends a
task to a Hive, points at the three questions and does not state them again (two copies had to be
kept equal by hand). These assertions pin the content the agent relies on: the questions in their
order, asked again when the work grows; what cannot leave and what can; dispatching without
waiting for an answer; a run's off-Hive actions still the person's; what each way of staying here
is for; the person's "keep it local"; and with no Hive a proposal made once for long work.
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


QUESTIONS = ["Can it stand alone?", "What does it need?", "Is it worth sending?"]

R1_SAYS = [
    # asked at intake and again
    "asked when I take the work and again when it grows",
    # 1: what cannot leave, and what can
    "A worker gets only the task text, the Brain and the repositories",
    "the person's answers along the way (a design or trade-off they help decide)",
    "facts that only this conversation or this machine holds and that cannot be written into the "
    "task, the Brain or a repository",
    "checking on this machine's own data, build or running services",
    "I split before I decide", "its execution, long builds and test runs, an investigation with "
    "one clear question, and a review that gains from not seeing my reasoning",
    # 2: the machine
    "An internal repository, network or sign-in: only a Hive on a machine that reaches it",
    "Code: a repository with a remote a Hive can clone; without one → here",
    # 3: worth it
    "it is long (about 20 minutes or more), has independent parts to run at once, or arrives "
    "while this machine is busy or the person is leaving", "A small change is not",
    # going out
    "say in one line where it went and why, without waiting for an answer",
    "their own SwarmAI, on their own AWS account or machine",
    "What a run may do off its Hive (push, publish, external messages) still needs the person",
    "Judging what comes back is always mine",
    # staying
    "background sub-agents for short investigations and reviews (a restart ends them, so nothing long)",
    "separate session worktrees for code changes whose files do not overlap",
    "Long work that stays: I say why in one line and record it "
    '(`"$SWARM_BACKEND_BIN" py -m scripts.swarm_out stay --why <reason>`)',
    '"Keep it local" from the person holds for the same kind of task in this session',
    "With no Hive, everything runs here, and I propose one once when the work is long, never per task",
    "On a Hive itself, everything runs there",
]


def test_agent_r1_asks_three_questions_in_order():
    r1 = _r1()
    for phrase in R1_SAYS:
        assert phrase in r1, phrase
    at = [r1.index(q) for q in QUESTIONS]
    assert at == sorted(at)
    assert "only once they accept" not in r1 and "Never dispatch without" not in r1


def test_swarm_out_points_at_the_questions_and_does_not_repeat_the_rule():
    front, body = _skill()
    assert "AGENT R1 sends a task you took to a Hive" in front["description"]
    section = body.split("## Where a task runs", 1)[1].split("## A dispatched ToDo", 1)[0]
    assert "the three questions of AGENT R1" in section and "again when it grows" in section
    for word in ("`hives`", "`blocked`", "`load`", "`private`", "`private_reach`"):
        assert word in section, word
    assert "say in one line where it went and why; do not wait for an answer" in section
    assert "still need the person" in section
    # one home: the conditions are R1's alone
    for copy in ("interactive back-and-forth", "this machine is busy", "long (", "small change",
                 "keep it local", "No Hive:"):
        assert copy not in section, copy
    steps = body.split("## Steps", 1)[1]
    assert "or the person's answers along the way, it is not a Hive task: do that part here, and " \
        "dispatch only the parts that stand alone" in steps


def test_the_charter_names_every_kind_of_hive():
    charter = " ".join((BACKEND / "context" / "SWARMAI.md").read_text(encoding="utf-8").split())
    assert "Elastic Workers, an EC2 instance, or their own machine over SSH" in charter
    assert "the EC2 cloud backend" not in charter
