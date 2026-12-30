"""A file a program wrote is listed in the Canvas Artifacts of the chat that made it, and in
no other chat's.

A script a command starts (python, node, ffmpeg) names its output nowhere in the tool call.
Two signals attribute it, neither by time alone:

- the folder a chat's running command works in (core/open_commands, core/surface_injection):
  exactly one chat whose command ran when the file changed, two to nobody; judged once, then;
- the files a turn's final answer hands over (core/answer_outputs).

Real here: the CLI stream reader and the SDK's messages, the session units, the watcher's
batch, the git check, the product rule, the session record and the list the Canvas asks for.
Stand-ins: the CLI process (its frames are given to the reader) and the sessions table.
"""
from __future__ import annotations

import asyncio
import os
import subprocess
import time
from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest
import watchfiles
from claude_agent_sdk import AssistantMessage, ResultMessage, SystemMessage, ToolResultBlock, ToolUseBlock, UserMessage

from core import canvas_session, executors, session_outputs, surface_injection
from core.cli_stream_reader import CliStreamReader
from core.session_unit import SessionState, SessionUnit
from core.workspace_surface_watcher import WorkspaceSurfaceWatcher

FILM = "Projects/X/assets/film"


@pytest.fixture
def ws(tmp_path, monkeypatch):
    root = tmp_path / "ws"
    root.mkdir()
    subprocess.run(["git", "init", "-q"], cwd=root, check=True)
    (root / ".gitignore").write_text("Projects/*\n*.mp4\n")
    from core import session_registry
    units: list = []
    monkeypatch.setattr(session_registry, "session_router", SimpleNamespace(list_units=lambda: list(units)))
    monkeypatch.setattr("core.project_registry.get_swarmws", lambda: root)
    surface_injection._reset_for_test()
    yield SimpleNamespace(root=root, units=units)
    surface_injection._reset_for_test()


class Chat:
    """One chat tab: a real unit and reader, given the frames a CLI would send."""

    def __init__(self, ws, sid: str, *, streaming: bool = True, channel: bool = False) -> None:
        self.sid, self.unit = sid, SessionUnit(sid, "default")
        self.unit.state = SessionState.STREAMING if streaming else SessionState.IDLE
        self.unit.is_channel_session = channel
        self.reader = self.unit._stream_reader = CliStreamReader(None, sid, commands=self.unit.open_commands)
        ws.units.append(self.unit)

    def call(self, tool: str, tid: str = "t1", parent: str | None = None, **tool_input) -> None:
        self.reader._route(AssistantMessage(content=[ToolUseBlock(id=tid, name=tool, input=tool_input)],
                                            model="m", parent_tool_use_id=parent))
        if parent is None:
            self.unit._open_tool_uses[tid] = (0.0, tool)

    def bash(self, command: str, tid: str = "t1", parent: str | None = None, cwd=None) -> None:
        self.call("Bash", tid, parent, command=command)
        if cwd is not None:
            self.unit.open_commands.starts_in(tid, str(cwd))

    def ended(self, tid: str = "t1", parent: str | None = None) -> None:
        self.reader._route(UserMessage(content=[ToolResultBlock(tool_use_id=tid, content="ok")],
                                       parent_tool_use_id=parent))
        self.unit._open_tool_uses.pop(tid, None)

    def result(self) -> None:
        self.reader._route(ResultMessage(subtype="success", duration_ms=1, duration_api_ms=1, is_error=False,
                                         num_turns=1, session_id="s"))

    def task(self, sub: str, tid: str, **data) -> None:
        self.reader._route(SystemMessage(subtype=sub, data={"task_id": f"task-{tid}", "tool_use_id": tid, **data}))


class Clock:
    """The clock the calls are timed with; files keep the real one."""

    def __init__(self, monkeypatch) -> None:
        self.ago = 0.0
        monkeypatch.setattr("core.open_commands.time", SimpleNamespace(time=lambda: time.time() - self.ago))


def _write(ws, *rels: str) -> list[str]:
    out = []
    for rel in rels:
        f = ws.root / rel
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_bytes(b"made")
        out.append(str(f))
    return out


async def _seen(ws, *rels: str) -> None:
    """The watcher reports these files, as one batch of what its filter lets through."""
    watcher = WorkspaceSurfaceWatcher(ws.root)
    await watcher._handle_batch([p for p in _write(ws, *rels) if watcher._filter(None, p)])


async def _artifacts(ws, sid: str) -> list[str]:
    """What the Canvas gets for the chat: read from disk, so also what a restart shows."""
    rows = await executors.run_in("canvas_session", canvas_session._artifacts, sid, str(ws.root), None)
    return sorted(r["path"] for r in rows)


async def _rows(sid: str) -> list[dict]:
    """The record, read behind every write queued so far."""
    return (await executors.run_in("canvas_session", session_outputs.read, sid))["rows"]


# ── signal A: the folder a command works in ──────────────────────────────────

@pytest.mark.asyncio
async def test_what_a_script_writes_goes_to_the_chat_whose_command_works_there(ws):
    a, b = Chat(ws, "chat-a"), Chat(ws, "chat-b")
    (ws.root / FILM).mkdir(parents=True)
    a.bash(f"cd {ws.root}/{FILM} && python make.py")
    b.bash("npm test")
    queues = {c.sid: surface_injection.register(c.sid) for c in (a, b)}
    await _seen(ws, f"{FILM}/out/film.mp4", f"{FILM}/out/page.html", f"{FILM}/make.py",
                f"{FILM}/build/S01.mp4", f"{FILM}/build/page.html")
    assert await _artifacts(ws, "chat-a") == [f"{FILM}/out/film.mp4", f"{FILM}/out/page.html"]
    assert await _artifacts(ws, "chat-b") == []
    assert queues["chat-a"].qsize() == 2 and queues["chat-b"].empty()        # and live


@pytest.mark.asyncio
async def test_two_chats_in_one_folder_and_the_file_goes_to_neither(ws):
    a, b = Chat(ws, "chat-a"), Chat(ws, "chat-b")
    (ws.root / FILM).mkdir(parents=True)
    a.bash(f"cd {ws.root}/{FILM} && python make.py")
    b.bash(f"cd {ws.root}/{FILM} && node other.mjs")
    await _seen(ws, f"{FILM}/page.html")
    assert await _artifacts(ws, "chat-a") == await _artifacts(ws, "chat-b") == []


@pytest.mark.asyncio
async def test_two_chats_around_the_file_and_the_deeper_folder_settles_nothing(ws, monkeypatch):
    """Which of the two wrote it cannot be told, so neither lists it, whoever's answer names it."""
    a, b = Chat(ws, "chat-a"), Chat(ws, "chat-b")
    (ws.root / FILM / "out").mkdir(parents=True)
    a.bash(f"cd {ws.root}/{FILM} && python make.py")
    b.bash(f"awk 1 {ws.root}/{FILM}/out/page.html")
    await _seen(ws, f"{FILM}/out/page.html")
    for sid in ("chat-a", "chat-b"):
        await _answer(monkeypatch, sid, f"See `{FILM}/out/page.html`.", datetime.now() - timedelta(hours=1))
    assert await _artifacts(ws, "chat-a") == await _artifacts(ws, "chat-b") == []


@pytest.mark.asyncio
@pytest.mark.parametrize("folder,rel", [
    (".", "Projects/X/assets/page.html"), ("Projects", "Projects/X/assets/page.html"),
    ("Projects/X", "Projects/X/assets/page.html"), ("Knowledge", "Knowledge/Reports/r.html"),
    ("Knowledge/Reports", "Knowledge/Reports/r.html")])
async def test_a_shared_folder_is_no_place_of_work(ws, folder, rel):
    a, b = Chat(ws, "chat-a"), Chat(ws, "chat-b")
    _write(ws, rel)
    a.bash(f"cd {ws.root}/{folder} && python make.py")
    b.bash("npm test")
    await _seen(ws, rel)
    assert await _artifacts(ws, "chat-a") == await _artifacts(ws, "chat-b") == []


@pytest.mark.asyncio
async def test_a_file_the_other_chat_wrote_with_its_own_tool_is_the_other_chats(ws):
    a, b = Chat(ws, "chat-a"), Chat(ws, "chat-b")
    (ws.root / FILM).mkdir(parents=True)
    a.bash(f"cd {ws.root}/{FILM} && python -m http.server")
    b.call("Write", file_path=f"{ws.root}/{FILM}/page.html", content="x")
    await _seen(ws, f"{FILM}/page.html")
    assert await _artifacts(ws, "chat-a") == []
    assert await _artifacts(ws, "chat-b") == [f"{FILM}/page.html"]


@pytest.mark.asyncio
async def test_a_channel_sessions_file_reaches_no_chat(ws):
    a, slack = Chat(ws, "chat-a"), Chat(ws, "slack", channel=True)
    (ws.root / FILM).mkdir(parents=True)
    slack.bash(f"cd {ws.root}/{FILM} && python make.py")
    a.bash("npm test")
    await _seen(ws, f"{FILM}/page.html")
    assert await _artifacts(ws, "chat-a") == await _artifacts(ws, "slack") == []


@pytest.mark.asyncio
@pytest.mark.parametrize("look", ["ls -la {f}/out", "cat {f}/out/page.html | head", "ffprobe {f}/out/film.mp4 2>&1",
                                  "cd {f}/out && ls && wc -c film.mp4 2>/dev/null", "find {f}/out -name '*.html'",
                                  "sed -n '1,80p' {f}/out/page.html", "git -C {f}/out status --short",
                                  "cd {f}/out && git diff --stat 2>&1", "for i in {f}/out/*; do ls -l $i; done"])
async def test_a_chat_that_only_looks_into_the_folder_gets_nothing(ws, look):
    a, b = Chat(ws, "chat-a"), Chat(ws, "chat-b")
    _write(ws, f"{FILM}/out/film.mp4", f"{FILM}/out/page.html")
    a.bash(f"cd {ws.root}/{FILM} && python make.py")
    b.bash(look.format(f=f"{ws.root}/{FILM}"))
    await _seen(ws, f"{FILM}/out/film.mp4", f"{FILM}/out/page.html")
    assert await _artifacts(ws, "chat-a") == [f"{FILM}/out/film.mp4", f"{FILM}/out/page.html"]
    assert await _artifacts(ws, "chat-b") == []


@pytest.mark.asyncio
async def test_a_command_claims_only_what_changed_while_it_ran(ws, monkeypatch):
    clock = Clock(monkeypatch)
    a, b = Chat(ws, "chat-a"), Chat(ws, "chat-b")
    (ws.root / FILM).mkdir(parents=True)
    clock.ago = 40
    b.bash("npm test")
    a.bash(f"cd {ws.root}/{FILM} && python make.py")
    clock.ago = 10
    a.ended()                                        # ten seconds before the file changes
    clock.ago = 0
    await _seen(ws, f"{FILM}/not-its.html")
    assert await _artifacts(ws, "chat-a") == await _artifacts(ws, "chat-b") == []


@pytest.mark.asyncio
async def test_a_slow_watcher_and_a_later_command_do_not_change_whose_file_it_is(ws, monkeypatch):
    clock = Clock(monkeypatch)
    a, b = Chat(ws, "chat-a"), Chat(ws, "chat-b")
    (ws.root / FILM).mkdir(parents=True)
    a.bash(f"cd {ws.root}/Projects/X/assets && python make.py")
    [page] = _write(ws, f"{FILM}/page.html")
    a.ended()
    clock.ago = -20                                  # the batch is judged twenty seconds later
    b.bash(f"cd {ws.root}/{FILM} && python other.py")      # deeper, but it started after
    await WorkspaceSurfaceWatcher(ws.root)._handle_batch([page])
    assert await _artifacts(ws, "chat-a") == [f"{FILM}/page.html"]
    assert await _artifacts(ws, "chat-b") == []


@pytest.mark.asyncio
async def test_a_stop_or_a_crash_does_not_give_the_file_to_the_other_chat(ws):
    a, b = Chat(ws, "chat-a"), Chat(ws, "chat-b")
    (ws.root / FILM).mkdir(parents=True)
    a.bash(f"cd {ws.root}/{FILM} && python make.py")
    b.bash("npm test")
    [page] = _write(ws, f"{FILM}/page.html")
    a.reader.close()                                 # the process is taken down
    a.unit._stream_reader, a.unit.state = None, SessionState.COLD
    await WorkspaceSurfaceWatcher(ws.root)._handle_batch([page])
    assert await _artifacts(ws, "chat-a") == [f"{FILM}/page.html"]
    assert await _artifacts(ws, "chat-b") == []


@pytest.mark.asyncio
@pytest.mark.parametrize("channel", [False, True])
@pytest.mark.parametrize("command", ["python /opt/make.py", "cd $OUT && python make.py"])
async def test_the_only_streaming_chat_gets_nothing_another_session_may_have_made(ws, channel, command):
    other, b = Chat(ws, "other", streaming=False, channel=channel), Chat(ws, "chat-b")
    other.bash(command)
    b.bash("npm test")
    await _seen(ws, f"{FILM}/page.html", "Knowledge/Reports/r.html")
    assert await _artifacts(ws, "chat-b") == await _artifacts(ws, "other") == []


@pytest.mark.asyncio
@pytest.mark.parametrize("command", ['OUT="$(python /opt/make.py)"', 'echo "made: `./make.sh`"', "cat <(python make.py)",
                                     "ls &> list.html", "cat a 1> b.html", "sed -i s/a/b/ x.html"])
async def test_a_reader_that_runs_or_writes_something_is_no_reader(ws, command):
    other, b = Chat(ws, "other", streaming=False), Chat(ws, "chat-b")
    other.bash(command)
    b.bash("npm test")
    await _seen(ws, "Knowledge/Reports/r.html")
    assert await _artifacts(ws, "chat-b") == []


@pytest.mark.asyncio
@pytest.mark.parametrize("tool,theirs", [("mcp__media__render", []), ("Read", ["Knowledge/Reports/r.html"])])
async def test_another_sessions_tool_that_may_write_casts_doubt_too(ws, monkeypatch, tool, theirs):
    other, b = Chat(ws, "other", streaming=False), Chat(ws, "chat-b")
    other.call(tool, name="x")
    b.bash("python /opt/make.py")
    await _seen(ws, "Knowledge/Reports/r.html")
    assert await _artifacts(ws, "chat-b") == []
    await _answer(monkeypatch, "chat-b", "Made `Knowledge/Reports/r.html`.", datetime.now() - timedelta(hours=1))
    assert await _artifacts(ws, "chat-b") == theirs


@pytest.mark.asyncio
async def test_a_call_that_only_came_near_the_change_never_wins(ws, monkeypatch):
    clock = Clock(monkeypatch)
    a, b = Chat(ws, "chat-a"), Chat(ws, "chat-b")
    (ws.root / FILM / "out").mkdir(parents=True)
    clock.ago = 10
    a.bash("python /opt/render.py")                  # the writer names no folder
    b.bash(f"cd {ws.root}/{FILM} && python other.py")
    clock.ago = 1
    b.ended()                                        # a second before the file changes
    clock.ago = 0
    await _seen(ws, f"{FILM}/page.html")
    assert await _artifacts(ws, "chat-b") == await _artifacts(ws, "chat-a") == []


@pytest.mark.asyncio
async def test_a_call_of_another_chat_that_came_near_the_change_makes_it_nobodys(ws):
    """Its last frame may have been late: which of the two wrote the file cannot be told."""
    a, b = Chat(ws, "chat-a"), Chat(ws, "chat-b")
    (ws.root / FILM).mkdir(parents=True)
    a.bash(f"cd {ws.root}/{FILM} && python make.py")
    b.bash(f"cd {ws.root}/{FILM} && node other.mjs")
    b.ended()
    for call in b.unit.open_commands.recent():
        call.started_at -= 10
        call.ended_at -= 1
    await _seen(ws, f"{FILM}/page.html")
    assert await _artifacts(ws, "chat-a") == await _artifacts(ws, "chat-b") == []


@pytest.mark.asyncio
async def test_a_file_that_changed_again_since_waits_for_its_next_batch(ws, monkeypatch):
    from core import workspace_surface_watcher as wsw
    a, b = Chat(ws, "chat-a"), Chat(ws, "chat-b")
    (ws.root / FILM).mkdir(parents=True)
    a.bash(f"cd {ws.root}/{FILM} && python -m http.server")
    judge = wsw.file_events

    def meanwhile(paths, root):
        time.sleep(0.02)
        b.bash(f"cd {ws.root}/{FILM} && python other.py")
        _write(ws, f"{FILM}/page.html")
        return judge(paths, root)
    monkeypatch.setattr(wsw, "file_events", meanwhile)
    await _seen(ws, f"{FILM}/page.html")
    assert await _artifacts(ws, "chat-a") == []


@pytest.mark.asyncio
@pytest.mark.parametrize("command", [None, "ls -la", "cat notes.md"])
async def test_the_only_working_chat_gets_nothing_its_own_command_cannot_have_made(ws, command):
    """A scheduled job, or the person, writes a file while the only working chat has a tool open."""
    a = Chat(ws, "chat-a")
    a.bash(command) if command else a.unit._open_tool_uses.update(t=(0.0, "Read"))
    await _seen(ws, "Knowledge/Reports/r.html")
    assert await _artifacts(ws, "chat-a") == []


@pytest.mark.asyncio
async def test_who_works_is_taken_when_the_batch_arrives(ws, monkeypatch):
    from core import workspace_surface_watcher as wsw
    a, b = Chat(ws, "chat-a"), Chat(ws, "chat-b")
    (ws.root / FILM).mkdir(parents=True)
    for c in (a, b):
        c.bash(f"cd {ws.root}/{FILM} && python make.py")
    judge = wsw.file_events

    def slow(paths, root):
        ws.units.remove(a.unit)                           # A is closed while the batch is judged
        return judge(paths, root)
    monkeypatch.setattr(wsw, "file_events", slow)
    await _seen(ws, f"{FILM}/page.html")
    assert await _artifacts(ws, "chat-b") == []


@pytest.mark.asyncio
async def test_a_background_agent_and_a_background_command_work_for_their_chat(ws, monkeypatch):
    clock = Clock(monkeypatch)
    a, b = Chat(ws, "chat-a", streaming=False), Chat(ws, "chat-b")
    for d in ("agent", "render"):
        (ws.root / "Projects/X/assets" / d).mkdir(parents=True)
    _write(ws, "Projects/X/assets/agent/make.py")
    clock.ago = 300
    b.bash("npm test")
    # a render left running in the background: its call is answered at once
    a.bash(f"cd {ws.root}/Projects/X/assets/render && ffmpeg -i a.mov film.mp4", "bg")
    a.task("task_started", "bg", task_type="local_bash")
    a.ended("bg")
    # an agent left running: its own command, under its call, after the turn ended
    a.call("Agent", "agent", prompt="p")
    a.task("task_started", "agent", task_type="local_agent")
    a.ended("agent")
    a.result()
    a.bash(f"python {ws.root}/Projects/X/assets/agent/make.py", "sub", parent="agent")
    clock.ago = 0
    await _seen(ws, "Projects/X/assets/render/film.mp4", "Projects/X/assets/agent/page.html")
    # a command left running (a render, or a dev server) is there for hours, whoever writes
    assert await _artifacts(ws, "chat-a") == ["Projects/X/assets/agent/page.html"]
    await _answer(monkeypatch, "chat-a", "The film: `Projects/X/assets/render/film.mp4`", datetime.now() - timedelta(hours=1))
    assert await _artifacts(ws, "chat-a") == ["Projects/X/assets/agent/page.html",
                                              "Projects/X/assets/render/film.mp4"]
    # both ended ten seconds before these change: nothing of theirs ran any more
    clock.ago = 10
    a.task("task_notification", "bg", status="completed")
    a.task("task_notification", "agent", status="completed")
    clock.ago = 0
    await _seen(ws, "Projects/X/assets/render/later.mp4", "Projects/X/assets/agent/later.html")
    assert len(await _artifacts(ws, "chat-a")) == 2


@pytest.mark.asyncio
@pytest.mark.parametrize("end", ["result", "idle"])
async def test_a_turn_that_ended_leaves_no_command_of_its_own_open(ws, monkeypatch, end):
    clock = Clock(monkeypatch)
    a, b = Chat(ws, "chat-a"), Chat(ws, "chat-b")
    for d in ("one", "two"):
        (ws.root / "Projects/X/assets" / d).mkdir(parents=True)
    clock.ago = 60
    b.bash("npm test")
    a.bash(f"cd {ws.root}/Projects/X/assets/one && python make.py")     # neither result ever comes
    a.call("Agent", "agent", prompt="p")
    a.bash(f"cd {ws.root}/Projects/X/assets/two && python make.py", "sub", parent="agent")
    clock.ago = 10
    if end == "result":
        a.result()
    else:
        a.reader._route(SystemMessage(subtype="session_state_changed", data={"state": "idle"}))
    clock.ago = 0
    await _seen(ws, "Projects/X/assets/one/page.html", "Projects/X/assets/two/page.html")
    assert await _artifacts(ws, "chat-a") == []


@pytest.mark.asyncio
async def test_a_foreground_command_of_a_few_seconds_is_no_background_one(ws):
    """The CLI reports a task for it too, as recorded in fixtures/cli_stream/race_fold.jsonl
    (L2BDb): started, ended, and only then the call's result."""
    a, b = Chat(ws, "chat-a"), Chat(ws, "chat-b")
    (ws.root / FILM).mkdir(parents=True)
    a.bash(f"cd {ws.root}/{FILM} && python make.py", "slow")
    a.task("task_started", "slow", task_type="local_bash")
    b.bash("npm test")
    await _seen(ws, f"{FILM}/during.html")
    a.task("task_notification", "slow", status="completed")
    a.ended("slow")
    await _seen(ws, f"{FILM}/just-after.html")
    assert await _artifacts(ws, "chat-a") == [f"{FILM}/during.html", f"{FILM}/just-after.html"]
    assert await _artifacts(ws, "chat-b") == []


@pytest.mark.asyncio
async def test_a_command_a_sub_agent_left_running_outlives_it(ws, monkeypatch):
    clock = Clock(monkeypatch)
    a, b = Chat(ws, "chat-a", streaming=False), Chat(ws, "chat-b")
    (ws.root / FILM).mkdir(parents=True)
    clock.ago = 60
    b.bash("npm test")
    a.call("Agent", "agent", prompt="p")
    a.bash(f"cd {ws.root}/{FILM} && python make.py", "bg", parent="agent")
    a.task("task_started", "bg", task_type="local_bash")
    a.ended("bg", parent="agent")
    a.ended("agent")
    a.result()
    clock.ago = 0
    await _seen(ws, f"{FILM}/page.html")
    await _answer(monkeypatch, "chat-a", f"Made `{FILM}/page.html`.", datetime.now() - timedelta(hours=1))
    assert await _artifacts(ws, "chat-a") == [f"{FILM}/page.html"]
    assert await _artifacts(ws, "chat-b") == []


def test_the_end_of_an_old_reader_is_no_end_of_the_next_ones_calls():
    from core.open_commands import OpenCommands
    calls = OpenCommands()
    old = CliStreamReader(None, "s", commands=calls)
    old.close()
    calls.started("t", "Bash", {"command": "make"})       # the next process's
    old._fail_all(None)                                   # the old task's own end comes late
    assert calls.recent()[0].ended_at is None


def test_the_calls_kept_are_bounded_and_the_running_ones_stay(monkeypatch):
    from core import open_commands
    calls = open_commands.OpenCommands()
    calls.started("render", "Bash", {"command": "ffmpeg"})
    for i in range(open_commands.MAX_CALLS + 50):
        calls.started(str(i), "Bash", {"command": f"echo {i}"})
        calls.ended(str(i))
    kept = calls.recent()
    assert len(kept) == open_commands.MAX_CALLS and kept[0].command == "ffmpeg"


@pytest.mark.asyncio
async def test_what_no_folder_tells_waits_for_the_answer_of_the_only_chat_that_can_have_made_it(ws, monkeypatch):
    """A scheduled job, or the person, may have written it: being the only busy chat is no proof."""
    a = Chat(ws, "chat-a")
    Chat(ws, "chat-b", streaming=False)
    a.bash("python /opt/tools/make.py")
    await _seen(ws, "Knowledge/Reports/r.html", "Knowledge/Reports/other.html", "notes.json")
    assert await _artifacts(ws, "chat-a") == []
    await _answer(monkeypatch, "chat-a", "The report: `Knowledge/Reports/r.html`, from `notes.json`.", datetime.now() - timedelta(hours=1))
    # what the product rule leaves out takes no row of the record
    assert [r["path"] for r in await _rows("chat-a")] == ["Knowledge/Reports/r.html"]


@pytest.mark.asyncio
async def test_a_command_that_names_the_file_itself_made_it_also_in_a_shared_folder(ws):
    a, b = Chat(ws, "chat-a"), Chat(ws, "chat-b")
    a.bash(f"python gen.py --out {ws.root}/Knowledge/Reports/r.html")
    b.bash("npm test")
    await _seen(ws, "Knowledge/Reports/r.html", "Knowledge/Reports/other.html")
    assert await _artifacts(ws, "chat-a") == ["Knowledge/Reports/r.html"]
    assert await _artifacts(ws, "chat-b") == []


@pytest.mark.asyncio
async def test_many_other_files_in_one_batch_do_not_push_the_finished_one_out(ws, monkeypatch):
    a = Chat(ws, "chat-a")
    (ws.root / FILM).mkdir(parents=True)
    a.bash(f"cd {ws.root}/{FILM} && python make.py")
    paths = _write(ws, *[f"{FILM}/frames/{i:04}.png" for i in range(80)],
                   *[f"Projects/X/data/{i}.json" for i in range(80)], f"{FILM}/out/film.mp4", f"{FILM}/page.html")

    async def one_batch(*_a, **_k):
        yield {(watchfiles.Change.added, p) for p in paths}
    monkeypatch.setattr("watchfiles.awatch", one_batch)
    watcher = WorkspaceSurfaceWatcher(ws.root)
    watcher._running = True
    await watcher._watch_loop()
    assert await _artifacts(ws, "chat-a") == [f"{FILM}/out/film.mp4", f"{FILM}/page.html"]


@pytest.mark.asyncio
async def test_an_ignored_file_named_like_a_secret_is_not_listed(ws, monkeypatch):
    a = Chat(ws, "chat-a")
    (ws.root / FILM / "out").mkdir(parents=True)
    a.bash(f"cd {ws.root}/{FILM} && python make.py")
    names = [f"{FILM}/out/aws_credentials.csv", f"{FILM}/out/id_rsa.pdf", f"{FILM}/session_tokens.html"]
    await _seen(ws, *names)
    (ws.root / FILM / "page.html").symlink_to(ws.root / names[0])       # by a harmless name
    await WorkspaceSurfaceWatcher(ws.root)._handle_batch([str(ws.root / FILM / "page.html")])
    names.append(f"{FILM}/page.html")
    await _answer(monkeypatch, "chat-a", " ".join(f"`{n}`" for n in names), datetime.now() - timedelta(hours=1))
    assert await _rows("chat-a") == []


# ── reading the folders of a command ─────────────────────────────────────────

@pytest.mark.parametrize("command,named", [
    ("cd /w/P && python make.py", ["/w/P", "/w/P/python", "/w/P/make.py"]),
    ("cd /w && cd a/b; node x.mjs", ["/w/a/b", "/w/a/b/node", "/w/a/b/x.mjs"]),
    ("cd ~/w && make", ["/home/me/w", "/home/me/w/make"]),
    ('cd "$HOME/my film" && make', ["/home/me/my film", "/home/me/my film/make"]),
    ("(cd ${HOME}/w && make)", ["/home/me/w", "/home/me/w/make"]),
    ("cd $DIR && python make.py", []),
    ('D=~/w; R=$D/out; mkdir -p "$R" && cd ${R} && make', ["/home/me/w/out", "/home/me/w/out/make"]),
    ("export D=/w/P && python x.py > $D/a.html", ["/w/P", "/w/P/a.html"]),
    ("D=/w/P; D=$(pick) && cd $D && make", []),
    ("D=/w/P; for D in a b; do make $D; done", []),
    ("bash -c 'cd /w/P && make'", ["/w/P", "/w/P/make"]),
    ("timeout 600 bash -lc 'cd /w/P && make'", ["/w/P", "/w/P/make"]),
    ("cd /w/P && make # it's slow", ["/w/P", "/w/P/make"]),
    ("D=/w/P python3 --out=/w/Q", ["/w/P", "/w/Q"]),
    ("convert /w/P/*.png", ["/w/P"]),
    ("cd /w/P && ls -la", []),
    ("cat /w/P/a.txt > /w/Q/b.txt", ["/w/P/a.txt", "/w/Q/b.txt"]),
    ("make <<'EOF'\nread /w/P/notes.md\nEOF", []),
    ("python3 - <<'PY'\nopen('/w/P/page.html','w').write('x')\nPY", ["/w/P/page.html"]),
    ("echo 'unbalanced", []),
    ("cd /w/P && bash -c 'npm run render'", ["/w/P", "/w/P/npm", "/w/P/run", "/w/P/render"]),
    ("for f in /w/P/*.mov; do ffmpeg -i $f out.mp4; done", ["/w/P"]),
    ("for f in /w/P/*.mov; do ls $f; done", []),
    ('cd /w/P && echo "$(python make.py)"', ["/w/P", "/w/P/echo"]),
])
def test_the_paths_a_command_names(command, named):
    from core.file_change_classifier import parse_bash_named_paths
    got = parse_bash_named_paths(command, "/base", home="/home/me")
    assert [p for p in got if not p.startswith("/base")] == named


@pytest.mark.parametrize("command", ["python3 - <<E\n" + "open(" * 13000, "python " * 9000 + " <<",
                                     "python3 <<E\nE\n" * 4500, "a/" * 32000, "( " * 32000, "$(" * 32000,
                                     "python" + "1." * 32000 + " <<", "do " * 21000, "> " * 32000, "sed " + "1," * 32000],
                         ids=str.__len__)
def test_a_hostile_command_is_read_quickly(command):
    """The parse holds the interpreter: a slow one would stop every chat."""
    from core.file_change_classifier import bash_only_reads, parse_bash_named_paths
    at = time.monotonic()
    parse_bash_named_paths(command, "/base", home="/home/me")
    bash_only_reads(command)
    assert time.monotonic() - at < 0.9


# ── signal B: files the answer hands over ────────────────────────────────────

async def _answer(monkeypatch, sid: str, text: str, created: datetime) -> list[dict]:
    """The turn of *sid* ends with *text*, through the one writer of a turn's rows; what is
    sent to the client before its result."""
    from core.turn_writer import TurnWriter
    from database import db

    async def get(sid_):
        return {"id": sid_, "created_at": created.isoformat()}
    # on the table itself: another test's patch of it leaves the real method there when undone
    monkeypatch.setattr(db.sessions, "get", get)

    class Router:
        async def _persist_stream_event(self, *_a, **_k):
            return []
    writer = TurnWriter(Router(), sid, row_key=None)
    await writer.write({"type": "assistant", "content": [
        {"type": "text", "text": f"I will read `{FILM}/seen-before.html`"}, {"type": "tool_use", "id": "t", "name": "Bash"}]})
    await writer.write({"type": "assistant", "content": [{"type": "text", "text": text}]})
    # a background agent's call arrives while the answer is written: the answer stands
    await writer.write({"type": "assistant", "content": [
        {"type": "tool_use", "id": "u", "name": "Bash", "parent_tool_use_id": "agent"}]})
    return await writer.write({"type": "result"})


@pytest.mark.asyncio
async def test_the_chat_whose_answer_hands_the_file_over_gets_it(ws, monkeypatch):
    Chat(ws, "chat-a").bash("python /opt/make.py")
    _write(ws, f"{FILM}/out/film.mp4", f"{FILM}/out/page.html", f"{FILM}/out/second page.html",
           f"{FILM}/seen-before.html", f"{FILM}/make.py", f"{FILM}/build/S01.mp4", "notes.json")
    text = (f"Done: `{FILM}/out/film.mp4`, [the page](/{str(ws.root).lstrip('/')}/{FILM}/out/page.html) and "
            f"[two](./{FILM}/out/second%20page.html#base=abcdef1). Made by `{FILM}/make.py` from "
            f"`{FILM}/build/S01.mp4`, `notes.json`.")
    sent = await _answer(monkeypatch, "chat-a", text, datetime.now() - timedelta(hours=1))
    assert await _artifacts(ws, "chat-a") == [
        f"{FILM}/out/film.mp4", f"{FILM}/out/page.html", f"{FILM}/out/second page.html"]
    # the page refreshes its list on these: it can miss the end of a short turn
    assert [(e["type"], e["path"]) for e in sent] == [
        ("file_changed", f"{FILM}/out/{n}") for n in ("film.mp4", "page.html", "second page.html")]
    assert await _artifacts(ws, "chat-b") == []
    # named again: nothing was written, so the row stays as it was
    before = await _rows("chat-a")
    assert await _answer(monkeypatch, "chat-a", text, datetime.now() - timedelta(hours=1)) == []
    assert await _rows("chat-a") == before


@pytest.mark.asyncio
async def test_an_old_file_the_answer_only_mentions_adds_nothing(ws, monkeypatch):
    Chat(ws, "chat-a").bash("python /opt/make.py")
    [old] = _write(ws, f"{FILM}/out/film.mp4")
    os.utime(old, (time.time() - 7200, time.time() - 7200))
    await _answer(monkeypatch, "chat-a", f"See `{FILM}/out/film.mp4`", datetime.now() - timedelta(hours=1))
    assert await _rows("chat-a") == []


@pytest.mark.asyncio
async def test_a_name_in_a_folder_the_answer_names_is_that_file(ws, monkeypatch):
    Chat(ws, "chat-a").bash("python /opt/make.py")
    _write(ws, f"{FILM}/out/film.mp4", "Projects/Y/assets/film.mp4", "Projects/Y/assets/other.mp4")
    await _answer(monkeypatch, "chat-a", f"In `{FILM}/out/`: `film.mp4`, and `other.mp4`.",
                  datetime.now() - timedelta(hours=1))
    assert await _artifacts(ws, "chat-a") == [f"{FILM}/out/film.mp4"]


@pytest.mark.asyncio
async def test_a_path_two_projects_have_names_neither(ws, monkeypatch):
    Chat(ws, "chat-a").bash("python /opt/make.py")
    _write(ws, "Projects/X/assets/page.html", "Projects/Y/assets/page.html", "Projects/Y/assets/only.html")
    await _answer(monkeypatch, "chat-a", "`assets/page.html` and `assets/only.html`",
                  datetime.now() - timedelta(hours=1))
    assert await _artifacts(ws, "chat-a") == ["Projects/Y/assets/only.html"]


@pytest.mark.asyncio
async def test_an_answer_names_nothing_outside_the_workspace(ws, monkeypatch, tmp_path):
    Chat(ws, "chat-a").bash("python /opt/make.py")
    secret = tmp_path / "secret.html"
    secret.write_text("x")
    _write(ws, f"{FILM}/a.html")
    (ws.root / FILM / "link.html").symlink_to(secret)
    (ws.root / FILM / "loop.html").symlink_to(ws.root / FILM / "loop.html")
    names = [str(secret), "../secret.html", f"{FILM}/link.html", f"{FILM}/loop.html", f"{FILM}/../../../../../secret.html",
             "a/\x00b.html", "~nobody/x.html", "//evil.example/share/x.html", "\\\\evil.example\\share\\x/y.html", "/" + "a/" * 3000 + "x.html", f"{FILM}/a.html"]
    await _answer(monkeypatch, "chat-a", " ".join(f"`{n}`" for n in names) + f"\n```\n{FILM}/out/film.mp4\n```",
                  datetime.now() - timedelta(hours=1))
    assert [r["path"] for r in await _rows("chat-a")] == [f"{FILM}/a.html"]


@pytest.mark.asyncio
async def test_a_path_outside_the_workspace_is_refused_before_the_disk_is_asked(ws, monkeypatch):
    from core import answer_outputs
    asked = []
    monkeypatch.setattr(answer_outputs, "_file", lambda name, *_a: asked.append(name))
    monkeypatch.setattr(answer_outputs.os.path, "isdir", lambda p: asked.append(p) or False)
    answer_outputs.named_files("`//evil.example/share/x.html` `/etc/x.html` `../x/y.html` `~/x.html`", ws.root)
    assert asked == []
    # beside a folder the answer names too: what holds a separator or a drive is no bare name
    monkeypatch.setattr(answer_outputs.os.path, "isdir", lambda p: p.endswith("Projects/X"))
    answer_outputs.named_files("`Projects/X/` `\\\\evil.example\\share\\x.html` `C:x.html` `ok.html`", ws.root)
    assert [p for p in asked if p.startswith(f"{ws.root}/Projects/X/")] == [f"{ws.root}/Projects/X/ok.html"]


@pytest.mark.asyncio
async def test_the_look_ups_of_one_answer_are_bounded(ws, monkeypatch):
    from core import answer_outputs
    asked = []
    monkeypatch.setattr(answer_outputs, "_file", lambda name, *_a: asked.append(name))
    folders = [f"Projects/X/assets/d{i}/" for i in range(50)]
    for f in folders:
        (ws.root / f).mkdir(parents=True)
    answer_outputs.named_files(" ".join(f"`{n}`" for n in folders + [f"n{i}.html" for i in range(50)]), ws.root)
    assert 0 < len(asked) <= answer_outputs.MAX_LOOKUPS
    at = time.monotonic()
    answer_outputs.named_files(" ".join(f"`w{i}`" for i in range(30000)), ws.root)
    assert time.monotonic() - at < 1.5


@pytest.mark.asyncio
async def test_an_answer_that_mentions_another_chats_file_claims_nothing(ws, monkeypatch):
    a, b = Chat(ws, "chat-a"), Chat(ws, "chat-b")
    (ws.root / FILM).mkdir(parents=True)
    a.bash(f"cd {ws.root}/{FILM} && python make.py")
    b.bash("npm test")
    await _seen(ws, f"{FILM}/page.html")
    hour = datetime.now() - timedelta(hours=1)
    await _answer(monkeypatch, "chat-b", f"Another chat makes `{FILM}/page.html`.", hour)
    assert await _artifacts(ws, "chat-b") == []
    # what B itself makes of it later is B's to hand over
    a.ended()
    for call in a.unit.open_commands.recent():
        call.started_at -= 60
        call.ended_at -= 60
    await asyncio.sleep(0.05)       # a file's time is a clock tick behind: past the entry made for A
    _write(ws, f"{FILM}/page.html")
    await _answer(monkeypatch, "chat-b", f"Rewrote `{FILM}/page.html`.", hour)
    assert await _artifacts(ws, "chat-b") == [f"{FILM}/page.html"]


@pytest.mark.asyncio
@pytest.mark.parametrize("command", [None, "ls -la", "git status"])
async def test_an_answer_that_names_a_file_its_chat_cannot_have_made_claims_nothing(ws, monkeypatch, command):
    """Changed since the chat began and in no other chat's list: a job's, a Hive's, the person's."""
    b = Chat(ws, "chat-b")
    if command:
        b.bash(command)
    _write(ws, f"{FILM}/page.html")
    await _answer(monkeypatch, "chat-b", f"There is `{FILM}/page.html`.", datetime.now() - timedelta(hours=1))
    assert await _artifacts(ws, "chat-b") == []


@pytest.mark.asyncio
async def test_what_was_judged_when_the_file_changed_stands_hours_later(ws, monkeypatch):
    """By then the calls are forgotten and the other chat's session is gone."""
    a, b = Chat(ws, "chat-a"), Chat(ws, "chat-b")
    (ws.root / FILM).mkdir(parents=True)
    a.bash(f"cd {ws.root}/{FILM} && python make.py", "both")
    b.bash(f"cd {ws.root}/{FILM} && node other.mjs")
    await _seen(ws, f"{FILM}/both.html")
    b.ended()
    for call in b.unit.open_commands.recent():
        call.started_at -= 30
        call.ended_at -= 30
    a.ended("both")
    a.bash("python /opt/make.py", "mine")
    await _seen(ws, f"{FILM}/mine.html")
    ws.units.remove(b.unit)
    monkeypatch.setattr("core.open_commands.time", SimpleNamespace(time=lambda: time.time() + 5 * 3600))
    await _answer(monkeypatch, "chat-a", f"`{FILM}/both.html` and `{FILM}/mine.html`", datetime.now() - timedelta(hours=1))
    assert await _artifacts(ws, "chat-a") == [f"{FILM}/mine.html"]


@pytest.mark.asyncio
async def test_a_change_nobody_judged_in_time_is_nobodys(ws, monkeypatch):
    """The watcher missed it, and the calls of whoever made it are forgotten."""
    b = Chat(ws, "chat-b")
    b.bash("python /opt/make.py")
    _write(ws, f"{FILM}/page.html")
    monkeypatch.setattr("core.surface_injection.KEEP_S", 0.0)
    await _answer(monkeypatch, "chat-b", f"See `{FILM}/page.html`.", datetime.now() - timedelta(hours=1))
    assert await _artifacts(ws, "chat-b") == []


@pytest.mark.asyncio
async def test_a_command_that_ended_just_before_the_change_is_no_evidence_for_its_chat(ws, monkeypatch):
    b = Chat(ws, "chat-b")
    b.bash("python /opt/make.py")
    b.ended()
    for call in b.unit.open_commands.recent():
        call.started_at -= 10
        call.ended_at -= 1
    await _seen(ws, f"{FILM}/page.html")
    await _answer(monkeypatch, "chat-b", f"See `{FILM}/page.html`.", datetime.now() - timedelta(hours=1))
    assert await _artifacts(ws, "chat-b") == []


@pytest.mark.asyncio
async def test_a_cd_of_an_earlier_call_holds_and_the_cli_says_so(ws):
    a, b = Chat(ws, "chat-a"), Chat(ws, "chat-b")
    (ws.root / FILM).mkdir(parents=True)
    a.bash("python make.py", cwd=ws.root / FILM)
    b.bash("npm test", cwd=ws.root)
    await _seen(ws, f"{FILM}/page.html")
    assert await _artifacts(ws, "chat-a") == [f"{FILM}/page.html"]
    # both work there now, though neither command says it
    b.bash("node other.mjs", "t2", cwd=ws.root / FILM)
    await _seen(ws, f"{FILM}/second.html")
    # and a command that leaves the folder first does not work in it
    b.ended("t2")
    for call in b.unit.open_commands.recent():
        call.started_at -= 10
        call.ended_at = call.ended_at and call.ended_at - 5
    b.bash("cd /opt && node other.mjs", "t3", cwd=ws.root / FILM)
    await _seen(ws, f"{FILM}/third.html")
    assert await _artifacts(ws, "chat-a") == [f"{FILM}/page.html", f"{FILM}/third.html"]
    assert await _artifacts(ws, "chat-b") == []


@pytest.mark.asyncio
async def test_the_hook_notes_the_folder_before_or_after_the_calls_frame():
    from core.open_commands import CONTEXT_KEY, OpenCommands, create_folder_note
    commands = OpenCommands()
    note = create_folder_note({CONTEXT_KEY: commands})
    await note({"cwd": "/w/before"}, "x", None)
    commands.started("x", "Bash", {"command": "make"})
    commands.started("y", "Bash", {"command": "make"})
    await note({"cwd": "/w/after"}, "y", None)
    assert [c.cwd for c in commands.recent()] == ["/w/before", "/w/after"]
    assert await create_folder_note({})({"cwd": "/w"}, "z", None) == await note(None, "z", None) == {}


@pytest.mark.asyncio
async def test_after_a_restart_opening_a_file_does_not_move_it_to_another_chat(ws):
    a = Chat(ws, "chat-a")
    (ws.root / FILM).mkdir(parents=True)
    a.bash(f"cd {ws.root}/{FILM} && python make.py")
    await _seen(ws, f"{FILM}/page.html")
    await _rows("chat-a")
    surface_injection._reset_for_test()                   # the backend started again
    ws.units.clear()
    page = ws.root / FILM / "page.html"
    os.utime(page, (time.time() - 1, time.time() - 1))
    Chat(ws, "chat-b").bash(f"cd {ws.root}/{FILM} && node other.mjs")
    os.chmod(page, 0o600)
    await WorkspaceSurfaceWatcher(ws.root)._handle_batch([str(page)])
    assert await _artifacts(ws, "chat-b") == []
    assert await _artifacts(ws, "chat-a") == [f"{FILM}/page.html"]


@pytest.mark.asyncio
async def test_opening_the_file_is_no_new_change(ws, monkeypatch):
    """macOS writes an attribute when the person opens a file: its ctime moves, nothing else."""
    a, b = Chat(ws, "chat-a"), Chat(ws, "chat-b")
    a.bash("python /opt/make.py")
    await _seen(ws, f"{FILM}/page.html")
    a.ended()
    for call in a.unit.open_commands.recent():
        call.started_at -= 30
        call.ended_at -= 30
    b.bash("npm test")
    os.chmod(ws.root / FILM / "page.html", 0o600)
    for sid in ("chat-b", "chat-a"):
        await _answer(monkeypatch, sid, f"See `{FILM}/page.html`.", datetime.now() - timedelta(hours=1))
    assert await _artifacts(ws, "chat-b") == []
    assert await _artifacts(ws, "chat-a") == [f"{FILM}/page.html"]


@pytest.mark.asyncio
async def test_a_server_left_running_in_the_folder_does_not_take_another_writers_file(ws, monkeypatch):
    a, b = Chat(ws, "chat-a"), Chat(ws, "chat-b")
    (ws.root / FILM).mkdir(parents=True)
    a.bash(f"cd {ws.root}/{FILM} && python -m http.server", "server")
    a.task("task_started", "server", task_type="local_bash")
    a.ended("server")
    b.bash("python /opt/make.py")
    await _seen(ws, f"{FILM}/page.html")
    assert await _artifacts(ws, "chat-a") == await _artifacts(ws, "chat-b") == []


@pytest.mark.asyncio
@pytest.mark.parametrize("first", ["chat-a", "chat-b"])
async def test_a_file_two_chats_can_have_made_is_in_neither_whoevers_answer_comes_first(ws, monkeypatch, first):
    for sid in ("chat-a", "chat-b"):
        Chat(ws, sid).bash("python /opt/make.py")
    await _seen(ws, f"{FILM}/page.html")
    for sid in (first, *{"chat-a", "chat-b"} - {first}):
        await _answer(monkeypatch, sid, f"See `{FILM}/page.html`.", datetime.now() - timedelta(hours=1))
    assert await _artifacts(ws, "chat-a") == await _artifacts(ws, "chat-b") == []


@pytest.mark.asyncio
async def test_an_answer_claims_no_file_another_chat_is_making_right_now(ws, monkeypatch):
    a = Chat(ws, "chat-a")
    Chat(ws, "chat-b")
    (ws.root / FILM).mkdir(parents=True)
    a.bash(f"cd {ws.root}/{FILM} && python make.py")
    _write(ws, f"{FILM}/page.html")                  # and the watcher has not reported it yet
    hour = datetime.now() - timedelta(hours=1)
    await _answer(monkeypatch, "chat-b", f"Another chat makes `{FILM}/page.html`.", hour)
    assert await _artifacts(ws, "chat-b") == []
    await _answer(monkeypatch, "chat-a", f"Made `{FILM}/page.html`.", hour)
    assert await _artifacts(ws, "chat-a") == [f"{FILM}/page.html"]


@pytest.mark.asyncio
async def test_a_slow_disk_holds_the_result_only_so_long_and_loses_nothing(ws, monkeypatch):
    from core import answer_outputs
    Chat(ws, "chat-a").bash("python /opt/make.py")
    _write(ws, f"{FILM}/page.html")
    judge = answer_outputs.named_files
    monkeypatch.setattr(answer_outputs, "WAIT_S", 0.05)
    monkeypatch.setattr(answer_outputs, "named_files", lambda *a: time.sleep(0.6) or judge(*a))
    at = time.monotonic()
    await _answer(monkeypatch, "chat-a", f"`{FILM}/page.html`", datetime.now() - timedelta(hours=1))
    assert time.monotonic() - at < 0.5
    await asyncio.sleep(1)
    assert await _artifacts(ws, "chat-a") == [f"{FILM}/page.html"]


@pytest.mark.asyncio
async def test_a_failure_of_the_reading_never_breaks_the_turn(ws, monkeypatch):
    monkeypatch.setattr("core.answer_outputs.named_files", lambda *_a: 1 / 0)
    await _answer(monkeypatch, "chat-a", f"`{FILM}/a.html`", datetime.now())
    assert await _rows("chat-a") == []


def test_the_scan_of_old_files_still_takes_no_page_from_out(ws):
    """No chat vouches for what the scan finds: a page in out/ there is an exported site."""
    from core.product_registry import ProductRegistry
    _write(ws, "Projects/X/assets/site/out/index.html", "Projects/X/assets/site/out/blog/post.html")
    registry = ProductRegistry(ws.root)
    registry.scan_product_dirs()
    assert registry.list_products() == []
    # nor is a page deeper in an out/ a chat's result: that is the export's own tree
    deep = str(ws.root / "Projects/X/assets/site/out/blog/post.html")
    assert registry.lookup([deep])[deep]["product"] is False
