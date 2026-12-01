"""The dispatching session lands a Hive run's person-only files once it names each one
reviewed (core/hive_return ``reviewed_refusal``): only its main agent may name them
(run_owner_gate refuses a sub-agent's ``--reviewed``, and one that sets the session
itself), the option is never taken abbreviated (the gate reads it from the command text),
and no product text still says a person must land a Hive run.
"""
from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
DID = "so_0123456789ab"
SO = '"$SWARM_BACKEND_BIN" py -m scripts.swarm_out'
LAND = f"{SO} return-land {DID} --key k --tip t --summary-file /tmp/s --reviewed .mcp.json --why w"
HAND = f"{SO} landed-by-hand {DID} --commit abcdef1 --reviewed=.mcp.json --why w"
MERGE = ('"$SWARM_BACKEND_BIN" pipeline-v1 child merge --project P --run-id run_abc '
         f"{DID} --reviewed .mcp.json")


def _gate(command: str, agent_id: "str | None" = None) -> dict:
    from core import run_owner_gate
    gate = run_owner_gate.create_run_owner_gate({"sdk_session_id": "s-abc123"})
    data = {"tool_name": "Bash", "tool_input": {"command": command}}
    if agent_id:
        data["agent_id"] = agent_id
    return asyncio.run(gate(data, "t1", None)) or {}


def _decision(out: dict) -> "str | None":
    return (out.get("hookSpecificOutput") or {}).get("permissionDecision") or out.get("decision")


def test_a_sub_agent_or_a_forged_session_may_not_name_reviewed_files():
    for cmd in (LAND, HAND, MERGE, f'cd /tmp && {SO} return-land {DID} --key k --tip t '
                                   '--summary-file f --reviewed ".github/workflows/ci.yml" --why w'):
        out = _gate(cmd, "sub-agent-1")["hookSpecificOutput"]
        assert out["permissionDecision"] == "deny", cmd
        assert "named --reviewed only by the main agent" in out["permissionDecisionReason"]
    for cmd in (f"SWARM_APP_SESSION_ID=s-other {LAND}", f"export SWARM_TURN_ID={'t' * 32}; {HAND}"):
        assert _decision(_gate(cmd)) == "deny", cmd
    # the main agent's landing gets its session, as every swarm_out line does
    out = _gate(LAND)["hookSpecificOutput"]
    assert out["permissionDecision"] == "allow"
    assert out["updatedInput"]["command"].startswith("export SWARM_APP_SESSION_ID=s-abc123")
    # the CLI run in other forms is the same CLI; a search or a read of it is no run
    for cmd in ('"$SWARM_BACKEND_BIN" py scripts/swarm_out.py return-land so_0123456789ab --key k --tip t '
                "--summary-file f --reviewed .mcp.json --why w",
                "cd backend && python -m swarm_out landed-by-hand so_0123456789ab --commit abcdef1 "
                "--reviewed .mcp.json --why w",
                "python3 -c 'from scripts import swarm_out' --reviewed x"):
        assert _decision(_gate(cmd, "sub-agent-1")) == "deny", cmd
    for cmd in ('grep -rn "scripts.swarm_out return-land .* --reviewed" backend/skills',
                "grep -n -- --reviewed backend/scripts/swarm_out.py backend/core/run_protocol/child_cli.py",
                'grep -rn "pipeline-v1 child merge.*--reviewed" backend'):
        assert _decision(_gate(cmd, "sub-agent-1")) != "deny", cmd
    # a sub-agent's landing that names nothing reviewed is not this gate's (the daemon refuses
    # it for any person-only file it holds)
    plain = f"{SO} return-land {DID} --key k --tip t --summary-file /tmp/s --why w"
    assert _decision(_gate(plain, "sub-agent-1")) != "deny"


def test_reviewed_is_never_taken_abbreviated():
    from core.run_protocol import cli_commands
    from scripts import swarm_out as cli
    land = ["return-land", DID, "--key", "k", "--tip", "t", "--summary-file", "f", "--why", "w"]
    hand = ["landed-by-hand", DID, "--commit", "abcdef1", "--why", "w"]
    merge = ["child", "--project", "P", "--run-id", "run_abc", "merge", DID]
    assert cli._parser().parse_args([*land, "--reviewed", "a", "--reviewed", "b"]).reviewed == ["a", "b"]
    assert cli._parser().parse_args([*hand, "--reviewed", "a"]).reviewed == ["a"]
    assert cli_commands.parser().parse_args([*merge, "--reviewed", "a"]).reviewed == ["a"]
    for parser, argv in ((cli._parser(), [*land, "--revi", "a"]), (cli._parser(), [*hand, "--revi", "a"]),
                         (cli_commands.parser(), [*merge, "--rev", "a"])):
        with pytest.raises(SystemExit):
            parser.parse_args(argv)


def test_no_text_says_only_a_person_lands_a_hive_run():
    from core import hive_return
    texts = {p: (ROOT / p).read_text(encoding="utf-8") for p in (
        "core/hive_return.py", "core/swarm_out_actor.py", "core/swarm_out_settle.py", "core/swarm_out_ops.py",
        "core/run_protocol/child_merge.py", "routers/swarm_out.py", "scripts/swarm_out.py",
        "skills/s_swarm-out/SKILL.md", "skills/s_autonomous-pipeline/stages/build.md")}
    for path, text in texts.items():
        flat = " ".join(text.lower().split())
        for stale in ("only a person lands", "only the person lands", "the person may land them",
                      "person to land", "never land from an agent", "an agent never lands",
                      "re-run the child asking it to leave them out", "leaves the run to the person"):
            assert stale not in flat, (path, stale)
    refusal = hive_return.person_only_refusal([".mcp.json"])
    assert ".mcp.json" in refusal and "--reviewed <path>" in refusal and "dispatching session" in refusal
    skill = " ".join(texts["skills/s_swarm-out/SKILL.md"].split())
    assert "the person never lands a Hive run" in skill and "--reviewed <path>" in skill
    # the BUILD card stays within its size limit: the merge's own refusal says what to name
    from core.run_protocol import child_merge
    assert "--reviewed" in hive_return.reviewed_refusal([".mcp.json"], []) and "reviewed" in child_merge.__doc__


def test_a_path_two_repositories_hold_is_named_per_repository_in_a_child_merge():
    """Children of one repository share its chain, so a path is named once there; when
    two repositories hold the same path, each is named <url>::<path>, as a hand landing
    names it."""
    from core.run_protocol.child_merge import reviewed_check
    a, b = "https://github.com/acme/a.git", "https://github.com/acme/b.git"
    one_repo = [(a, [".mcp.json"]), (a, [".mcp.json", "AGENTS.md"])]
    assert reviewed_check(one_repo, [".mcp.json", "AGENTS.md"]) is None
    two = [(a, [".mcp.json"]), (b, [".mcp.json"])]
    why = reviewed_check(two, [".mcp.json"])
    assert why and "<url>::<path>" in why
    assert reviewed_check(two, [f"{a}::.mcp.json"]) and ".mcp.json" in reviewed_check(two, [f"{a}::.mcp.json"])
    assert reviewed_check(two, [f"{a}::.mcp.json", f"{b}::.mcp.json"]) is None
    assert reviewed_check([(a, [])], []) is None and reviewed_check([(a, [])], ["x"]) is not None


def test_the_reviewed_list_a_body_takes_is_far_above_a_real_landing():
    """The set --reviewed must equal comes from git with no bound: the body's bound is only
    against an oversized request, so a landing with many person-only files is not stuck."""
    from routers.swarm_out import LandedByHandBody, ReturnBody
    many = [f"pkg{i}/AGENTS.md" for i in range(5000)]
    assert len(ReturnBody(reviewed=many).reviewed) == 5000
    assert len(LandedByHandBody(commits=["abcdef1"], reviewed=many).reviewed) == 5000
