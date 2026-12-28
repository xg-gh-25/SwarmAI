"""A system prompt too long for a command line reaches the CLI in a file.

Linux refuses to start a program with one argument of 128 KiB or more, so a chat whose
context files had grown past that never started.
"""
import asyncio
import os
import stat
import threading
from pathlib import Path

import pytest
from claude_agent_sdk import ClaudeAgentOptions

from core import claude_environment as env


class _Client:
    """Stands in for the SDK's client: keeps what it was given, and what the file said."""
    seen: list = []
    fail = False

    def __init__(self, options):
        self.options = options

    async def __aenter__(self):
        prompt = self.options.system_prompt
        path = Path(prompt["path"]) if isinstance(prompt, dict) and "path" in prompt else None
        _Client.seen.append((prompt, path and path.read_text(encoding="utf-8"), path and stat.S_IMODE(path.stat().st_mode)))
        if self.fail:
            raise RuntimeError("did not start")
        return self


@pytest.fixture
def client(monkeypatch, tmp_path):
    monkeypatch.setenv("SWARM_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(env, "ClaudeSDKClient", _Client)
    monkeypatch.setattr(_Client, "seen", [])
    return _Client


@pytest.mark.asyncio
async def test_a_long_prompt_goes_in_a_file_that_is_removed_after_the_start(client):
    text = "规则 rule\n" * 12_000          # bytes count, not characters
    options = ClaudeAgentOptions(system_prompt=text, max_turns=7)
    await env._ClaudeClientWrapper(options).__aenter__()
    (prompt, said, mode), = client.seen
    assert prompt["type"] == "file" and said == text and mode == 0o600
    assert not Path(prompt["path"]).exists()
    assert options.system_prompt == text     # the caller's options are its own


@pytest.mark.asyncio
async def test_the_file_is_removed_when_the_start_fails(client, monkeypatch):
    monkeypatch.setattr(client, "fail", True)
    with pytest.raises(RuntimeError):
        await env._ClaudeClientWrapper(ClaudeAgentOptions(system_prompt="x" * 200_000)).__aenter__()
    assert not Path(client.seen[0][0]["path"]).exists()


@pytest.mark.asyncio
async def test_a_start_cancelled_while_the_file_is_written_leaves_none(client, monkeypatch, tmp_path):
    real, begun, go_on = env._prompt_as_file, threading.Event(), threading.Event()

    def slow(options):
        begun.set()
        go_on.wait(5)
        return real(options)
    monkeypatch.setattr(env, "_prompt_as_file", slow)
    start = asyncio.ensure_future(env._ClaudeClientWrapper(ClaudeAgentOptions(system_prompt="x" * 200_000)).__aenter__())
    await asyncio.to_thread(begun.wait, 5)
    start.cancel()
    with pytest.raises(asyncio.CancelledError):
        await start
    go_on.set()
    folder = tmp_path / "run" / "prompts"
    for _ in range(100):
        await asyncio.sleep(0.02)
        if folder.is_dir() and not list(folder.iterdir()):
            break
    assert folder.is_dir() and list(folder.iterdir()) == [] and client.seen == []


@pytest.mark.asyncio
async def test_a_file_a_killed_backend_left_goes_with_the_next(client, tmp_path):
    folder = tmp_path / "run" / "prompts"
    folder.mkdir(parents=True)
    old, fresh = folder / "prompt-old.txt", folder / "prompt-fresh.txt"
    old.write_text("x")
    fresh.write_text("x")
    os.utime(old, (0, 0))
    await env._ClaudeClientWrapper(ClaudeAgentOptions(system_prompt="x" * 200_000)).__aenter__()
    assert list(folder.iterdir()) == [fresh]


@pytest.mark.asyncio
@pytest.mark.parametrize("prompt", ["short", None, {"type": "preset", "preset": "claude_code"}])
async def test_any_other_prompt_is_passed_as_it_is(client, prompt):
    await env._ClaudeClientWrapper(ClaudeAgentOptions(system_prompt=prompt)).__aenter__()
    assert client.seen[0][0] == prompt
