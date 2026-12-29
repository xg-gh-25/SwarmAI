"""What the gate's plain reader and the Bash store-file rule read of a command (design
docs/design/2026-11-25-approval-prompt-false-positives-r2.md), pinned both ways.

- B: a variable the command itself assigns a literal path (``W=/abs; cp x $W/f``) is used
  (``_known_vars`` / ``_subst_vars``); any rebinding, any conditional or subshell assignment,
  any quoting it cannot see through → unknown.
- C: the fd number of a redirect (``2>/dev/null``) is no word of the command.
- D: ``git checkout --detach <x>`` is a branch move, not a discard.
- F: ``mv`` into a store is judged like ``cp``: only what it overwrites counts.
- G: every external_approval_gate prompt leaves one gate_decisions row.
"""
from __future__ import annotations

import json
import os

import pytest

from core import security_hooks as sh
from tests.store_rule import destroys_a_store


def _value(prefix, word="$W"):
    """*word*, used after *prefix*, as the resolver reads it."""
    segs = sh._gate_shell_segments(f"{prefix}; use {word}")
    return sh._subst_seg(segs[-1], sh._known_vars(f"{prefix}; use {word}")[-1])[-1]


def test_an_ordinary_builtin_or_external_program_keeps_the_value():
    """An external program cannot change the shell's variables, and these builtins bind
    nothing by an expansion they are handed."""
    for prefix in ('export PATH="$P:$PATH"', "stat $W", "echo $W", "cd $W", "test -d $W",
                   "printf '%s' $W", "set -e", "python3 x.py $W", "mytool $W", "[[ -d $W ]]", '[ -d "$W" ]',
                   '"$SWARM_BACKEND_BIN" py -m x $W', "command -v jq", "env -i python3 x.py"):
        assert _value(f"W=/abs; {prefix}") == "/abs", prefix


def test_the_resolver_substitutes_only_a_proven_value():
    assert _value("W=/abs", "${W}/sub") == "/abs/sub"
    assert _value("W=~/r") == os.path.expanduser("~/r")
    assert _value("W=$(mktemp -d)") == "$W"


@pytest.mark.parametrize("prefix", [
    "W=/abs; W=/b",
    "export W=/abs",
    "W=/abs; export W",
    "W=/abs; unset W",
    "(W=/abs)",
    "{ W=/abs; }",
    "if true; then W=/abs; fi",
    "false && W=/abs",
    "true || W=/abs",
    "W=/abs | cat",
    "W=/abs &",
    "W=/abs true",
    "W=/a/../b",
    "W=/a*",
    "W='/a b'",
    "W='$x'",
    "W=",
    "W=/abs; IFS=/",
    "W=/abs; . ./x",
    "W=/abs; eval x",
    "W=/abs; echo `true`",
    "W=/abs; (( W = 1 ))",
    "W=/abs; let 'W = 1'",
    "W=/abs; printf -v W %s /",
    "W=/abs; declare -n R=W",
    "W=/abs; mapfile W",
    "W='~/abs'",
    "W=/abs; for i in 1; do W=/; done",
    # binders nobody listed: any other appearance of the name makes it unknown
    "W=/abs; builtin read W",
    "W=/abs; print -v W /",
    "W=/abs; set -A W /",
    "W=/abs; : ${W::=/}",
    "W=/abs; exec {W}>/dev/null",
    "W=/abs; printf -vW /",
    "W=/abs; vared W",
    'X=W; W=/abs; printf -v "$X" /',
    'W=/abs; Y=$(printf V); printf -v "$Y" /',
    'W=/abs; Y=$(printf V); builtin printf -v "$Y" /',
    'W=/abs; Y=$(printf V); declare -n R="$Y"; R=/',
    # a name spelled without its letters, code run by trap, zsh parameter flags
    "W=/abs; trap $'\\x57=~' DEBUG",
    "W=/abs; zformat -a $'\\x57' : x",
    "X=$'\\x57'; W=/abs; zformat -a $X : x",
    "X=$(printf V); W=/abs; : ${(P)X::=/}",
    "W=/abs; trap 'echo hi' EXIT",
    "W=/abs; X=$(printf V); zstat -A $X f",
    "W=/abs; X=$(printf V); zformat -a $X : x",
    'W=/abs; export "$X=/"',
    "W=/abs; stat -A $X f",
    "W=/abs; noglob read $X",
])
def test_a_variable_the_command_does_not_pin_stays_unknown(prefix):
    assert _value(prefix) == "$W"


def test_a_single_quoted_or_escaped_reference_is_not_substituted():
    assert _value("W=/abs", "'$W'") == "$W"
    assert _value("W=/abs", "\\$W") == "$W"


@pytest.mark.parametrize("cmd,want", [
    ("rm -rf /tmp/a 2>/dev/null", [["rm", "-rf", "/tmp/a"]]),
    ("rm -rf /tmp/a >/dev/null 2>&1", [["rm", "-rf", "/tmp/a"]]),
    ("git checkout -q main 2>/dev/null || git checkout -q master",
     [["git", "checkout", "-q", "main"], ["git", "checkout", "-q", "master"]]),
    ("make 1>>log 2>err", [["make"]]),
    ("echo 2 > /tmp/x", [["echo", "2"]]),
    ('echo "2>x" a2>b', [["echo", "2>x", "a2"]]),
])
def test_a_redirects_fd_number_is_not_a_word(cmd, want):
    assert sh._gate_shell_segments(cmd) == want


# ── D: a detached checkout is a branch move ──────────────────────────────────
@pytest.mark.parametrize("cmd,discards", [
    ("git checkout -q --detach refs/hive/x/y", False),
    ("git checkout --detach", False),
    ("git switch --detach x", False),
    ("git switch -d x", False),
    ("git checkout -f --detach x", True),
    ("git checkout --detach -f x", True),
    ("git checkout --force --detach x", True),
    ("git checkout -qf --detach x", True),
    ("git checkout --detach x -- a.py", True),
    ("git checkout -- .", True),
    ("git checkout HEAD -- path", True),
    ("git switch --detach --discard-changes x", True),
])
def test_detach_is_a_branch_move_unless_forced(cmd, discards):
    seg = sh._gate_shell_segments(cmd)[0]
    assert sh._segment_discards(seg, None) is discards


# ── F: mv into a store is judged like cp; temp copies are scratch ────────────
@pytest.mark.parametrize("cmd", [
    # representative 12 (nothing overwritten where it lands)
    "mv /Users/u/.swarm-ai/SwarmWS/Knowledge/Designs/2026-11-25-x-design.md "
    "/Users/u/.swarm-ai/SwarmWS/Projects/SwarmAI/2-understanding/knowledge/designs/",
    # representative 11 (a copy into /tmp; the DDD is only read)
    "W=/tmp/so/iso2/SwarmWS; p=/Users/u/.swarm-ai/SwarmWS/Projects/SwarmAI; n=SwarmAI; "
    "mkdir -p $W/Projects/$n; cp -R $p/2-understanding $W/Projects/$n/",
    "set -e; W=/tmp/so_review_B/ws; mkdir -p $W/.context; cp /tmp/so_base/c/*.md $W/.context/",
])
def test_a_move_or_copy_that_destroys_no_store_is_not_gated(cmd):
    assert not destroys_a_store(cmd)


@pytest.mark.parametrize("cmd", [
    "mv Projects/ACME /tmp",
    "mv .context/MEMORY.md x",
    "mv new.md Projects/P/PRODUCT.md",
    "mv -t Projects/P new.md",
    "mv /Users/u/.swarm-ai/SwarmWS/Projects/ACME /tmp/old",
    "rm .context/MEMORY.md",
    "cp /dev/null Knowledge/Library/x.md",
    "W=/Users/u/ws; mv $W/Projects/ACME /tmp",
    "W=$(pwd); mv new.md $W/Projects/P/PRODUCT.md",
    "if true; then rm .context/MEMORY.md; fi",
    "if true; then sudo rm .context/MEMORY.md; fi",
    "noglob rm .context/MEMORY.md",
    "for x in a; do rm .context/MEMORY.md; done",
    "nice -n 5 rm .context/MEMORY.md",
    "env -i mv Projects/ACME /tmp",
])
def test_a_store_moved_away_or_overwritten_is_gated(cmd):
    assert destroys_a_store(cmd)


def test_mv_destination_is_gated_only_when_it_overwrites(tmp_path, monkeypatch):
    monkeypatch.setattr(sh, "_SAFE_RM_PREFIXES", ())
    monkeypatch.setattr(sh, "_SAFE_RM_EXACT", frozenset())
    base = tmp_path.resolve()
    proj = base / "ws" / "Projects" / "P"
    proj.mkdir(parents=True)
    (base / "new.md").write_text("x")
    assert not destroys_a_store(f"mv {base}/new.md {proj}/")
    (proj / "new.md").write_text("old")
    assert destroys_a_store(f"mv {base}/new.md {proj}/")
    assert destroys_a_store(f"mv {base}/new.md {proj}/new.md")


def test_a_store_under_a_temp_dir_is_scratch_unless_a_link_leads_out(tmp_path, monkeypatch):
    base = tmp_path.resolve()
    scratch = base / "scratch"
    monkeypatch.setattr(sh, "_SAFE_RM_PREFIXES", (str(scratch) + "/",))
    monkeypatch.setattr(sh, "_SAFE_RM_EXACT", frozenset())
    ddd = scratch / "ws" / "Projects" / "P" / "2-understanding"
    ddd.mkdir(parents=True)
    (base / "src" / "2-understanding").mkdir(parents=True)
    assert not destroys_a_store(
        f"cp -R {base}/src/2-understanding {scratch}/ws/Projects/P/")
    real = base / "real" / "Projects" / "P"
    real.mkdir(parents=True)
    (real / "PRODUCT.md").write_text("x")
    os.symlink(base / "real", scratch / "link")
    assert destroys_a_store(f"rm {scratch}/link/Projects/P/PRODUCT.md")


# ── G: every external_approval_gate prompt leaves one row ────────────────────
class _PM:
    def __init__(self, answer):
        self.answer = answer

    def decided_status(self, *a):
        return None

    def store_pending_request(self, req):
        pass

    def remove_pending_request(self, request_id):
        pass

    def pop_decided_by(self, request_id):
        return "person"

    async def request_decision(self, sid, item, timeout=None):
        return self.answer


@pytest.mark.asyncio
@pytest.mark.parametrize("answer", ["approve", "deny", "timeout"])
async def test_every_external_prompt_leaves_one_row(tmp_path, monkeypatch, answer):
    from core import executors
    from core.gate_decision_log import with_decision_log
    log = tmp_path / "gate_decisions.jsonl"
    monkeypatch.setenv("SWARM_GATE_LOG", str(log))
    gate = with_decision_log("external_approval_gate", sh.create_external_approval_gate(
        {"sdk_session_id": "s-1"}, "s-1", _PM(answer), True))
    # a tool declared external (the product's declaration table)
    await gate({"tool_name": "mcp__channel-tools__send_file", "tool_input": {"file_path": "x"}},
               "toolu_1", None)
    executors.get_pool("pipeline_signal").submit(lambda: None).result(timeout=10)
    rows = [json.loads(x) for x in log.read_text().splitlines() if x.strip()]
    assert len(rows) == 1
    row = rows[0]
    assert row["gate"] == "external_approval_gate"
    assert row["decision"] == answer
    assert row["rule"] == "external_tool"
    assert row["match"] == "mcp__channel-tools__send_file"
    assert row["prompted"] is True
