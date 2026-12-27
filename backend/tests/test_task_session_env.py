"""A Hive task's agent shell runs with what its setup collected, and setup can run twice
(scripts/task_checks ``setup``, core/hive_workspace ``task_session_env``, the spawn path
in core/session_router ``_resolve_task_env`` and core/prompt_builder ``with_task_env``).

Real git, a real work order and real bash, through the real spawn path: the router puts
the order's environment in the session context, ``build_options`` builds the CLI's
options from it, and a Bash command runs the way the CLI the product pins (Claude Code
2.1.354, bundled with claude-agent-sdk 0.2.201; measured on it and on 2.1.301) runs one: the text of the file named by
``CLAUDE_ENV_FILE``, read once at the session's first Bash command, before ``eval`` of the
command, the pieces joined with `` && ``.

Questions: (1) after a setup that added a directory to ``$GITHUB_PATH`` and a variable
to ``$GITHUB_ENV``, does a Bash command of the order's session see both, with the
environment file read at spawn, before setup ran; (2) does any other session get none;
(3) does a value with shell metacharacters arrive as literal text, with nothing run;
(4) does a second setup run no line and keep the environment file; (5) does
``setup --again`` remove what setup made, keep the agent's own files, and run again;
(6) does a failed ``setup --again`` keep the earlier environment files.
"""
from __future__ import annotations

import json
import shlex
import stat
import subprocess
import uuid
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from core import hive_workspace as hw
from scripts import task_checks
from tests.test_hive_workspace import W1, _repo, _ship, world  # noqa: F401 — the fixture


@pytest.fixture
async def async_client():
    """The full app, called with the person key (core/caller_identity.py): a write
    without a caller credential is refused 401 before any route runs."""
    from httpx import ASGITransport, AsyncClient

    from core import caller_identity
    from main import app
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test",
                           headers={caller_identity.HEADER: caller_identity.start_person()}) as ac:
        yield ac


SID = "sid-of-the-task"


@pytest.fixture
def order(world, monkeypatch):  # noqa: F811 — the imported fixture
    from core import project_registry
    monkeypatch.setattr(task_checks, "_workspace", lambda: world["ws"])
    monkeypatch.setattr(project_registry, "get_swarmws", lambda: world["ws"])
    sha = _ship(world)

    def make(setup):
        got = hw.prepare(world["ws"], W1, [_repo(sha)], {"setup": setup, "validations": []})
        assert hw.claim(W1) and hw.bind(world["ws"], W1, SID)
        return got
    return make


def _line(command):
    return {"command": command, "repo": "lib", "cwd": ""}


async def _router_ctx(session_id, work_id=None) -> dict:
    """The session context a send of *session_id* hands ``build_options``: the router's
    real ``run_conversation`` (the turn's SDK send stubbed)."""
    from unittest.mock import AsyncMock, patch
    from core.session_router import SessionRouter
    from core.session_unit import SessionState
    seen = {}

    async def build_options(**kw):
        seen["ctx"] = dict(kw["session_context"])
        return MagicMock(model="test", system_prompt="test")
    pb = MagicMock()
    pb.build_options = AsyncMock(side_effect=build_options)
    router = SessionRouter(prompt_builder=pb, config=MagicMock())

    def send(**_kw):
        async def gen():
            yield {"type": "session_start", "sessionId": session_id}
            yield {"type": "result", "sessionId": session_id}
        return gen()

    async def go():
        unit = router.get_or_create_unit(session_id, "default")
        unit._client = object()
        if unit.state != SessionState.IDLE:
            unit._transition(SessionState.IDLE)
        with patch("core.session_unit.SessionUnit.send", side_effect=send):
            async for ev in router.run_conversation(agent_id="default", user_message="hi",
                                                    session_id=session_id, client_id=f"c-{uuid.uuid4().hex}",
                                                    work_id=work_id):
                seen.setdefault("events", []).append(ev)
    await go()
    assert "ctx" in seen, seen.get("events")
    return seen["ctx"]


async def _spawn_env(session_id, work_id=None) -> dict:
    """The env of the CLI subprocess a send of *session_id* spawns: the router's
    ``run_conversation``, then the real ``build_options`` with the context it built."""
    from core.prompt_builder import PromptBuilder
    ctx = await _router_ctx(session_id, work_id)
    cfg = MagicMock()
    values = {"thinking_mode": "adaptive", "thinking_effort": "high"}
    cfg.get = MagicMock(side_effect=lambda k, d=None: values.get(k, d))
    cfg.get_model = MagicMock(return_value="claude-opus-5-5")
    opts = await (PromptBuilder(cfg).build_options(
        agent_config={"model": "claude-opus-5-5"}, enable_skills=False, enable_mcp=False,
        resume_session_id=None, session_context=ctx, channel_context=None,
        editor_context=None, terminal_context=None, cached_system_prompt="CACHED"))
    return dict(opts.env or {})


def _session_script(env: dict) -> str:
    """What the CLI keeps from CLAUDE_ENV_FILE at its first Bash command ("" for none)."""
    f = env.get("CLAUDE_ENV_FILE")
    if not f:
        return ""
    try:
        with open(f, encoding="utf-8") as fh:
            return fh.read().strip()
    except FileNotFoundError:
        return ""


def _bash(script: str, command: str, cwd) -> subprocess.CompletedProcess:
    """*command* run as the CLI runs a Bash command: the session script, then ``eval``."""
    parts = ([f"{script}\n:"] if script else []) + [f"eval {shlex.quote(command)}"]
    return subprocess.run(["bash", "-c", " && ".join(parts)], cwd=str(cwd), capture_output=True,
                          text=True, timeout=30)


def _tool(dirpath):
    dirpath.mkdir(parents=True)
    probe = dirpath / "probe-tool"
    probe.write_text("#!/bin/sh\necho probe-ran\n")
    probe.chmod(probe.stat().st_mode | stat.S_IEXEC)
    return dirpath


@pytest.mark.asyncio
async def test_a_task_sessions_bash_commands_see_what_setup_collected(world, order, tmp_path):
    tool = _tool(tmp_path / "tools")
    order([_line(f'echo "{tool}" >> "$GITHUB_PATH"; echo "FROM_SETUP=yes" >> "$GITHUB_ENV"')])
    # the session starts (and its CLI reads the script) before the agent runs setup
    script = _session_script(await _spawn_env(SID, W1))
    assert script, "the task session's CLI got no CLAUDE_ENV_FILE"
    before = _bash(script, 'command -v probe-tool || echo none; echo "[${FROM_SETUP:-}]"', tmp_path)
    assert before.stdout.split() == ["none", "[]"]
    assert task_checks.main(["setup", W1]) == 0
    got = _bash(script, 'probe-tool && printf "%s\\n" "$FROM_SETUP"', tmp_path)
    assert got.returncode == 0, got.stderr
    assert got.stdout.split() == ["probe-ran", "yes"]
    # a later start of the same session (a respawn, a restart) finds its order by its id
    again = _session_script(await _spawn_env(SID))
    assert again == script
    assert _bash(again, "probe-tool", tmp_path).stdout.strip() == "probe-ran"


@pytest.mark.asyncio
async def test_other_sessions_get_no_task_environment(world, order, tmp_path):
    tool = _tool(tmp_path / "tools")
    order([_line(f'echo "{tool}" >> "$GITHUB_PATH"; echo "FROM_SETUP=yes" >> "$GITHUB_ENV"')])
    assert task_checks.main(["setup", W1]) == 0
    assert "CLAUDE_ENV_FILE" in await _spawn_env(SID)
    other = await _spawn_env("sid-of-another-session")
    # every session's env file puts the exec-time shims first (core/exec_shims); only the
    # order's own session's sources the order's environment too
    from core import exec_shims
    assert other["CLAUDE_ENV_FILE"] == str(exec_shims.shim_root() / "env.sh")
    # naming the order does not give it to a session the order is not bound to
    named = await _spawn_env("sid-of-another-session", W1)
    assert named["CLAUDE_ENV_FILE"] == str(exec_shims.shim_root() / "env.sh")
    got = _bash(_session_script(other), 'command -v probe-tool || echo none; echo "[${FROM_SETUP:-}]"',
                tmp_path)
    assert got.stdout.split() == ["none", "[]"]


@pytest.mark.asyncio
async def test_collected_values_arrive_as_literal_text(world, order, tmp_path):
    weird = "a'b\"c$(touch PWNED1)`touch PWNED2`;touch PWNED3 \\ $HOME"
    odd_dir = _tool(tmp_path / "it's $(touch PWNED4)")
    gh_env = tmp_path / "env-lines"
    gh_env.write_text(f"WEIRD={weird}\nMULTI<<EOF\nfirst $(touch PWNED5)\n'second'\nEOF\n"
                      "BAD-NAME=1\nBASH_ENV=/nonexistent/should-not-be-set\n")
    gh_path = tmp_path / "path-lines"
    gh_path.write_text(f"{odd_dir}\n")
    order([_line(f'cat {shlex.quote(str(gh_env))} >> "$GITHUB_ENV"; '
                 f'cat {shlex.quote(str(gh_path))} >> "$GITHUB_PATH"')])
    run_dir = tmp_path / "cwd"
    run_dir.mkdir()
    script = _session_script(await _spawn_env(SID, W1))
    assert task_checks.main(["setup", W1]) == 0
    got = _bash(script, 'printf "%s|" "$WEIRD" "$MULTI" "${BASH_ENV-unset}"; probe-tool', run_dir)
    assert got.returncode == 0, got.stderr
    assert got.stdout == f"{weird}|first $(touch PWNED5)\n'second'|unset|probe-ran\n"
    assert list(run_dir.iterdir()) == []                     # nothing in the values ran
    assert not list(tmp_path.glob("**/PWNED*"))
    text = (hw.checks_dir(world["ws"], W1) / hw.AGENT_ENV_FILE).read_text()
    assert "BAD-NAME" not in text and "BASH_ENV" not in text


def test_a_second_setup_does_not_rerun_its_lines(world, order, tmp_path, capsys):
    count = tmp_path / "count"
    order([_line(f'echo ran >> {shlex.quote(str(count))}; echo "V=1" >> "$GITHUB_ENV"')])
    assert task_checks.main(["setup", W1]) == 0
    cdir = hw.checks_dir(world["ws"], W1)
    env_bytes = (cdir / task_checks.ENV_FILE).read_bytes()
    capsys.readouterr()
    assert task_checks.main(["setup", W1]) == 0
    assert count.read_text().splitlines() == ["ran"]          # its line ran once
    assert (cdir / task_checks.ENV_FILE).read_bytes() == env_bytes
    assert "already ran" in capsys.readouterr().out


def test_setup_again_reruns_from_what_setup_made(world, order, tmp_path):
    count = tmp_path / "count"
    # like `uv venv .venv`: the line refuses a directory it made before
    order([_line(f"mkdir made && echo ran >> {shlex.quote(str(count))} && date +%N > made/stamp")])
    clone = world["ws"] / hw.repo_rel(W1, "lib")
    assert task_checks.main(["setup", W1]) == 0
    first = (clone / "made" / "stamp").read_text()
    (clone / "mine.txt").write_text("the agent's own file")
    (clone / "a").write_text("the agent's edit of a tracked file")
    assert task_checks.main(["setup", W1, "--again"]) == 0
    assert count.read_text().splitlines() == ["ran", "ran"]
    assert (clone / "made" / "stamp").read_text() != first    # made again
    assert (clone / "mine.txt").read_text() == "the agent's own file"
    assert (clone / "a").read_text() == "the agent's edit of a tracked file"


def test_a_failed_setup_again_keeps_the_earlier_environment(world, order, tmp_path):
    flag, value = tmp_path / "fail", tmp_path / "value"
    value.write_text("first")
    order([_line(f'echo "V=$(cat {shlex.quote(str(value))})" >> "$GITHUB_ENV"'),
           _line(f"[ ! -e {shlex.quote(str(flag))} ]")])
    assert task_checks.main(["setup", W1]) == 0
    cdir = hw.checks_dir(world["ws"], W1)
    env_bytes = (cdir / task_checks.ENV_FILE).read_bytes()
    agent_bytes = (cdir / hw.AGENT_ENV_FILE).read_bytes()
    assert json.loads(env_bytes)["env"] == {"V": "first"}
    value.write_text("second")
    flag.write_text("")
    assert task_checks.main(["setup", W1, "--again"]) == 1
    assert (cdir / task_checks.ENV_FILE).read_bytes() == env_bytes
    assert (cdir / hw.AGENT_ENV_FILE).read_bytes() == agent_bytes
    # after a failed call, a plain setup runs again
    flag.unlink()
    assert task_checks.main(["setup", W1]) == 0
    assert json.loads((cdir / task_checks.ENV_FILE).read_text())["env"] == {"V": "second"}


@pytest.mark.asyncio
async def test_a_chat_request_for_a_work_order_starts_its_task_session(async_client, world, monkeypatch):  # noqa: F811
    from routers import chat as chat_router
    from core import hive_agentcore, project_registry
    monkeypatch.setattr(project_registry, "get_swarmws", lambda: world["ws"])
    ran, pinned, seen_by_the_turn = [], [], []
    monkeypatch.setattr(hive_agentcore, "pin", pinned.append)

    class _Router:
        async def run_conversation(self, **kw):
            ran.append(kw)
            yield {"type": "session_start", "sessionId": SID}
            seen_by_the_turn.append(list(pinned))
            yield {"type": "result", "sessionId": SID}
    monkeypatch.setattr(chat_router, "_get_router", lambda: _Router())
    hw.prepare(world["ws"], W1, [_repo(_ship(world))], {"setup": [], "validations": []})
    r = await async_client.post("/api/chat/stream", json={"agent_id": "default", "message": "hi", "work_id": W1})
    assert r.status_code == 200
    r = await async_client.post("/api/chat/stream", json={"agent_id": "default", "message": "hi"})
    assert r.status_code == 200
    assert [kw.get("work_id") for kw in ran] == [W1, None]
    # an Elastic microVM exports this session's record (core/hive_agentcore), named before
    # the turn goes on to its first tool; a chat with no work order names nothing
    assert seen_by_the_turn == [[SID], [SID]]


def test_setup_never_sets_the_sessions_own_variables(world, order, tmp_path):
    gh_env = tmp_path / "env-lines"
    gh_env.write_text("".join(f"{line}\n" for line in (
        "SWARM_APP_SESSION_ID=another-session", "AWS_PROFILE=another-account",
        "LD_PRELOAD=/nonexistent/lib.so", "IFS=x", "CLAUDE_ENV_FILE=/nonexistent", "KEPT=yes")))
    order([_line(f'cat {shlex.quote(str(gh_env))} >> "$GITHUB_ENV"')])
    assert task_checks.main(["setup", W1]) == 0
    text = (hw.checks_dir(world["ws"], W1) / hw.AGENT_ENV_FILE).read_text()
    for name in ("SWARM_APP_SESSION_ID", "AWS_PROFILE", "LD_PRELOAD", "IFS", "CLAUDE_ENV_FILE"):
        assert f"export {name}=" not in text
    run = subprocess.run(
        ["bash", "-c", f". {shlex.quote(str(hw.checks_dir(world['ws'], W1) / hw.AGENT_ENV_FILE))}\n: && "
         'eval \'printf "%s|%s|%s" "$SWARM_APP_SESSION_ID" "${AWS_PROFILE-unset}" "$KEPT"\''],
        env={"PATH": "/usr/bin:/bin", "SWARM_APP_SESSION_ID": SID}, capture_output=True, text=True, timeout=30)
    assert run.stdout == f"{SID}|unset|yes"
    # the checks still get what setup collected
    assert json.loads((hw.checks_dir(world["ws"], W1) / task_checks.ENV_FILE).read_text())["env"]["AWS_PROFILE"] \
        == "another-account"


def test_a_setup_killed_midway_is_cleaned_by_the_next_call(world, order, tmp_path, capsys):
    import os
    import sys
    from pathlib import Path
    flag = tmp_path / "killed-once"
    # like `uv venv .venv` cut off by a SIGKILL: the directory is made, nothing records it
    order([_line(f"mkdir made && echo x > made/f && if [ ! -e {shlex.quote(str(flag))} ]; then touch {shlex.quote(str(flag))}; "
                 "kill -9 $PPID; sleep 5; fi")])
    clone = world["ws"] / hw.repo_rel(W1, "lib")
    (clone / ".git" / "info").mkdir(parents=True, exist_ok=True)
    (clone / ".git" / "info" / "exclude").write_text("made/\n")    # made is ignored, as a .venv is
    code = ("import sys; from pathlib import Path; from scripts import task_checks as t; "
            f"t._workspace = lambda: Path({str(world['ws'])!r}); sys.exit(t.main(['setup', {W1!r}]))")
    killed = subprocess.run([sys.executable, "-c", code], cwd=str(Path(task_checks.__file__).parents[1]),
                            env={**os.environ}, capture_output=True, text=True, timeout=60)
    assert killed.returncode == -9, killed.stderr
    assert (clone / "made").is_dir()
    st = json.loads((hw.checks_dir(world["ws"], W1) / task_checks.STATE_FILE).read_text())
    assert st["last"] == "running", st
    (clone / "made" / "f").write_text("left by the cut-off call")
    (clone / "mine.txt").write_text("the agent's own file")        # untracked, made after the cut
    capsys.readouterr()
    assert task_checks.main(["setup", W1]) == 0
    out = capsys.readouterr().out
    assert "cut off" in out and "lib/made" in out                  # the recovered path is named
    assert (clone / "made" / "f").read_text() == "x\n"              # made again by its line
    assert (clone / "mine.txt").read_text() == "the agent's own file"


def test_a_setup_that_succeeded_before_the_state_file_is_not_rerun(world, order, tmp_path):
    count = tmp_path / "count"
    order([_line(f'echo ran >> {shlex.quote(str(count))}; echo "V=1" >> "$GITHUB_ENV"')])
    assert task_checks.main(["setup", W1]) == 0
    cdir = hw.checks_dir(world["ws"], W1)
    (cdir / task_checks.STATE_FILE).unlink()                 # as the previous task_checks left it
    env_bytes = (cdir / task_checks.ENV_FILE).read_bytes()
    assert task_checks.main(["setup", W1]) == 0
    assert count.read_text().splitlines() == ["ran"]
    assert (cdir / task_checks.ENV_FILE).read_bytes() == env_bytes


def test_the_task_sessions_temporary_files_live_in_the_order_and_go_with_it(world, order):
    """A Hive's container lives across tasks, so a task's temporary files under /tmp
    (pytest's base temp, an agent's scratch) were never removed and filled the disk: the
    order's session gets TMPDIR and CARGO_TARGET_DIR in the order's own directory, which
    release removes."""
    order([])
    env = hw.task_session_env(world["ws"], SID, W1)
    tmp = env.get("TMPDIR")
    assert tmp and Path(tmp).is_dir(), env
    order_dir = hw.order_dir(world["ws"], W1)
    assert Path(tmp).resolve().is_relative_to(Path(order_dir).resolve())
    # cargo's build output too: an agent that chose its own target dir left GBs in /tmp
    target = env.get("CARGO_TARGET_DIR")
    assert target and Path(target).resolve().is_relative_to(Path(order_dir).resolve()), env
    Path(target).mkdir()
    (Path(tmp) / "pytest-of-x").mkdir()
    assert hw.task_session_env(world["ws"], "another-session", W1) == {}
    assert hw.release(world["ws"], W1, lambda sid: False) is True
    assert not Path(tmp).exists() and not Path(target).exists()


def test_the_tasks_own_processes_cannot_write_the_rounds_record(world, order, monkeypatch):
    """A run that worked on SwarmAI itself ran its tests on an AgentCore Hive: a test process
    held the round's name and bucket, exported its fixture as the run's record, and the real
    commits never came back (the keys are write-once)."""
    from core import hive_agentcore
    for k, v in {"SWARMAI_MODE": "hive", "SWARMAI_CARRIER": "agentcore", "AWS_REGION": "us-east-1",
                 "SWARMAI_AC_SID": "swarm-out-so_aaaaaaaaaaaa-round-0001", "SWARMAI_AC_BUCKET": "a-bucket"}.items():
        monkeypatch.setenv(k, v)
    order([])
    assert hive_agentcore.identity() is not None                 # the backend still has it
    env = hw.task_session_env(world["ws"], SID, W1)
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    assert hive_agentcore.identity() is None
