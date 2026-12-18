"""a Bot's measure scripts run under the product's sandbox where it exists
(design 2026-11-27-bots §15 item 7: isolated, no data.db), and where it does not the
enable/accept form says so.

The sandbox is the one the product's jobs use: ``sandbox-exec`` on macOS, bubblewrap
(``bwrap``) on Linux. No network, reads of the Bot's folder, the interpreter and the
system's libraries only, writes to a fresh temp dir. The command is checked here for
both systems; the real isolation test runs only on a machine that has the sandbox.
"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

from core.bots import drafts, executor, sandbox, store
from core.bots.definition import load_bot
from tests import bots_fixtures as bf
from tests.bots_fixtures import BOT


def _bot(tmp_path, monkeypatch, code: str = "print(0.5)\n") -> tuple[Path, object, dict]:
    ws = bf.make_workspace(tmp_path, monkeypatch, measures=("replied_share",))
    (ws / "Bots" / BOT / "scripts" / "replied_share.py").write_text(code, encoding="utf-8")
    bf.ready_bot(ws)
    return ws, load_bot(ws, BOT), store.get_accepted(BOT)


def _pretend(monkeypatch, system: str, tools: dict[str, str]) -> None:
    monkeypatch.setattr(sandbox, "_system", lambda: system)
    monkeypatch.setattr(sandbox, "_which", lambda name: tools.get(name))


def _capture(monkeypatch) -> list[dict]:
    calls: list[dict] = []

    def run(argv, **kwargs):
        calls.append({"argv": list(argv), **kwargs})
        return subprocess.CompletedProcess(argv, 0, stdout=b"0.5\n", stderr=b"")
    monkeypatch.setattr(executor.process_group, "run", run)
    return calls


def test_measure_runs_under_sandbox_command(tmp_path, monkeypatch):
    from config import get_app_data_dir
    ws, defn, accepted = _bot(tmp_path, monkeypatch)
    folder = str((ws / "Bots" / BOT).resolve())
    data_dir = str(Path(get_app_data_dir()).resolve())

    _pretend(monkeypatch, "Linux", {"bwrap": "/usr/bin/bwrap"})
    calls = _capture(monkeypatch)
    values, notes = executor.run_measures(ws, defn, accepted)
    assert values == {"replied_share": 0.5} and notes == {}
    (call,) = calls
    argv = call["argv"]
    assert argv[0] == "/usr/bin/bwrap"
    assert "--unshare-all" in argv and "--die-with-parent" in argv and "--clearenv" in argv
    binds = [(argv[i], argv[i + 1], argv[i + 2]) for i, a in enumerate(argv)
             if a in ("--bind", "--ro-bind", "--ro-bind-try")]
    assert ("--ro-bind", folder, folder) in binds, "the Bot's own folder, read-only"
    writable = [b for b in binds if b[0] == "--bind"]
    assert len(writable) == 1 and writable[0][1] not in (folder, str(ws), data_dir), writable
    assert all(not b[1].startswith(data_dir) for b in binds), "the app data (data.db) is never bound"
    assert all(b[1] != str(ws.resolve()) for b in binds), "nor the workspace"
    assert argv[-3:] == [sandbox.interpreter(), "-I", "-"]
    assert call["input"] == b"print(0.5)\n", "the hashed bytes are what runs"
    assert "PYTHONPATH" not in (call.get("env") or {})

    _pretend(monkeypatch, "Darwin", {"sandbox-exec": "/usr/bin/sandbox-exec"})
    calls = _capture(monkeypatch)
    assert executor.run_measures(ws, defn, accepted)[0] == {"replied_share": 0.5}
    argv = calls[0]["argv"]
    assert argv[:2] == ["/usr/bin/sandbox-exec", "-p"]
    profile = argv[2]
    assert "(deny network*)" in profile and f'(subpath "{folder}")' in profile
    rules = profile.splitlines()
    assert "(deny default)" in rules and "(allow default)" not in rules, "nothing is allowed by default"
    allowed_reads = [r for r in rules if r.startswith("(allow file-read*")][-1]
    hidden = next(r for r in rules if r.startswith("(deny file-read*"))
    assert rules.index(allowed_reads) > rules.index(hidden), "the Bot folder is read past the deny"
    assert f'(subpath "{data_dir}")' in hidden and data_dir not in allowed_reads
    writes = next(r for r in rules if r.startswith("(allow file-write*"))
    assert folder not in writes and data_dir not in writes
    (execs,) = [r for r in rules if r.startswith("(allow process-exec")]
    assert execs == f'(allow process-exec (literal "{sandbox.interpreter()}"))', "only the interpreter runs"
    assert not [r for r in rules if r.startswith("(allow") and any(
        op in r for op in ("mach-lookup", "appleevent", "process-fork", "network"))], \
        "no LaunchServices, Apple Events, fork or network: `open` cannot leave the sandbox"
    assert executor.measure_sandbox()["sandboxed"] is True


@pytest.mark.skipif(not sandbox.availability()[0], reason="no sandbox on this machine")
def test_measure_sandbox_blocks_reads_writes_and_network(tmp_path, monkeypatch):
    from config import get_app_data_dir
    secret = Path(get_app_data_dir()) / "probe-secret.txt"
    secret.write_text("secret", encoding="utf-8")
    outside = tmp_path / "written-by-script.txt"
    code = (
        "import socket\n"
        "score = 0\n"
        f"try:\n    open({str(secret)!r}).read()\nexcept OSError:\n    score += 1\n"
        f"try:\n    open({str(outside)!r}, 'w').write('x')\nexcept OSError:\n    score += 1\n"
        "try:\n    socket.create_connection(('1.1.1.1', 53), timeout=3)\nexcept OSError:\n    score += 1\n"
        "print(score)\n")
    ws, defn, accepted = _bot(tmp_path, monkeypatch, code)
    values, notes = executor.run_measures(ws, defn, accepted)
    assert values == {"replied_share": 3}, notes
    assert not outside.exists()


def test_no_sandbox_is_stated_in_draft_view(tmp_path, monkeypatch):
    ws, defn, accepted = _bot(tmp_path, monkeypatch)
    _pretend(monkeypatch, "Linux", {})
    state = executor.measure_sandbox()
    assert state["sandboxed"] is False and "bubblewrap" in state["why"]
    view = drafts.draft_view(ws, BOT)
    assert view["measure_sandbox"] == state, "the enable/accept form says the scripts run unsandboxed"
    # the scripts still run, as before (an allowlist of the environment, python -I)
    calls = _capture(monkeypatch)
    assert executor.run_measures(ws, defn, accepted)[0] == {"replied_share": 0.5}
    assert calls[0]["argv"] == [sys.executable, "-I", "-"]
    _pretend(monkeypatch, "Windows", {})
    assert "Windows" in executor.measure_sandbox()["why"]


def test_packaged_app_runs_measures_through_its_own_binary(tmp_path, monkeypatch):
    """The packaged app has no separate Python: a script runs through its own ``py -``,
    with its bundle mounted read-only in the sandbox."""
    ws, defn, accepted = _bot(tmp_path, monkeypatch)
    binary = tmp_path / "app" / "SwarmAI-Agent"
    binary.parent.mkdir()
    binary.write_bytes(b"")
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", str(binary))
    assert sandbox.command() == [str(binary.resolve()), "py", "-"]
    _pretend(monkeypatch, "Linux", {"bwrap": "/usr/bin/bwrap"})
    calls = _capture(monkeypatch)
    assert executor.run_measures(ws, defn, accepted)[0] == {"replied_share": 0.5}
    argv = calls[0]["argv"]
    assert argv[-3:] == [str(binary.resolve()), "py", "-"]
    bundle = str(binary.parent.resolve())
    assert ["--ro-bind", bundle, bundle] == argv[argv.index(bundle) - 1:argv.index(bundle) + 2]
    _pretend(monkeypatch, "Linux", {})
    calls = _capture(monkeypatch)
    executor.run_measures(ws, defn, accepted)
    assert calls[0]["argv"] == [str(binary.resolve()), "py", "-"], "unsandboxed, still its own py"

