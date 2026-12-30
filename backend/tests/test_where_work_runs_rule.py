"""A chat conducts, Hives execute: where a task runs is written once (AGENT R1).

The rule is text the agent reads every turn; its skill (s_swarm-out) triggers when R1 sends a
task to a Hive, points at the rule and does not state it again (two copies had to be kept equal
by hand). These assertions pin the content the agent relies on: execution goes out by default,
judged as a whole and again when it grows; the two conditions under which it stays; what a task
brings back; dispatching without waiting for an answer; a run's off-Hive actions still the
person's; the person's "keep it local"; and with no Hive a proposal made once for long work.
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


R1_SAYS = [
    # the default, and what the chat keeps
    "a chat conducts, Hives execute",
    "understanding, design with the person, splitting, answering waits, judging, the landing",
    "Execution goes to a Hive by default, whatever its size: code, tests, page walks, builds, "
    "reviews, investigations, bringing a returned result onto the newest main",
    # a machine that costs money by use is not started for a moment's work
    "AWS account pays for by use (Elastic Workers, EC2) it goes only when it takes more than a few minutes",
    # judged whole, and again
    "I judge the whole piece of work, never one step", "when I take it and again when it grows",
    "nearly finished is no reason to keep it",
    # staying: both conditions
    "It stays here only when both hold:* it is quick (a few minutes in all), and a Hive does not fit",
    "it needs the person along the way",
    "facts or data only this conversation or this machine has and that cannot go into the task, "
    "the Brain or a repository", "code no Hive can clone",
    "a change so small that sending and judging it takes longer than making it",
    "that part stays, the rest goes",
    "Background sub-agents follow the same rule: quick look-ups, not execution",
    # going out
    "an internal repository, network or sign-in needs a machine that reaches it",
    "say in one line where it went and why, without waiting for an answer",
    "comes back on the newest main, ready to land",
    "a result that needs more work goes back to its worker",
    "What a run does off its Hive (publish, external messages, a push no ship grant covers) still needs the person",
    '(`"$SWARM_BACKEND_BIN" py -m scripts.swarm_out stay --why <reason>`)',
    '"Keep it local" from the person holds for the same kind of task in this session',
    "With no Hive, everything runs here", "I propose one once when the work is long",
    "On a Hive itself, everything runs there",
]


def test_agent_r1_says_hives_execute_and_when_work_stays():
    r1 = _r1()
    for phrase in R1_SAYS:
        assert phrase in r1, phrase
    # the old default, which kept every step under its threshold here
    assert "Is it worth sending" not in r1 and "20 minutes" not in r1


def test_swarm_out_points_at_the_rule_and_does_not_repeat_it():
    front, body = _skill()
    assert "AGENT R1 sends a task you took to a Hive" in front["description"]
    section = body.split("## Where a task runs", 1)[1].split("## A dispatched ToDo", 1)[0]
    assert "by AGENT R1: a chat conducts, Hives execute" in section and "again when it grows" in section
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
    for kind in ("Elastic Workers", "an EC2 instance", "their own machine over SSH"):
        assert kind in charter, kind
    assert "the EC2 cloud backend" not in charter
