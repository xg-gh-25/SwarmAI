"""The approval model's final invariants (design
docs/design/2026-12-16-approval-model-redesign.md §7, invariants 1-9).

The person is asked only about the fixed list of §3.1; everything else a Bash command does
on this machine is decided without asking: allowed, saved first and allowed, or refused
with what to do instead (§3.2: exec-time git / rm shims, store-file rules).

Methodology: the real dangerous_command_gate / external_approval_gate with a
PermissionManager whose wait records each prompt; the real ``sh`` shims (core/exec_shims)
run in a subprocess over real git repositories under tmp_path. Every rm-shim run puts a
recording fake ``rm`` right behind the shim on PATH, so whatever the shim lets through
deletes nothing: "passed through" is "the fake ran", "refused" is "the fake did not run".
Gate rows go to a tmp ``SWARM_GATE_LOG``.

Where each invariant is held:
  1 test_replay_*: the representative real prompts of §1, each mapped to a list item or to
    "not asked" with L2's verdict (and, for rm and discards, the shim's at run time);
  2 test_discard_through_the_shim_is_saved_* / _cannot_be_saved_is_refused;
  3 test_a_discard_over_another_sessions_work_is_refused_naming_it (+ the daemon route);
  4 test_rm_shim_refuses_* / _passes_*, test_protected_roots_on_macos / _on_linux;
  5 test_a_pre_commit_hook_discard_makes_no_save;
  6 tests/test_bash_store_files.py;
  7 tests/test_store_backup.py::test_default_reserve_is_fixed_not_a_share_of_a_large_disk;
  8 test_each_list_item_gets_a_card, test_a_code_host_declared_in_a_profile_is_covered;
  9 test_no_old_rule_outside_the_list_writes_a_prompted_row.
"""
from __future__ import annotations

import asyncio
import json
import os
import socket
import subprocess
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from types import SimpleNamespace

import pytest

from core import exec_shims, preserve
from core import repo_guidance as rg
from core import shared_checkout as sc

ME, SIB = "sess-me", "sess-sib-0123456789"

#: every rule id that may still produce a prompt (§3.1)
LIST_RULES_PREFIX = ("pattern:",)
LIST_RULES = {"irreversible_external", "publish", "store_root", "v1_authorization",
              "external_tool"}


# ── fixtures ─────────────────────────────────────────────────────────────────

def _g(cwd, *a, check=True):
    return subprocess.run(["git", "-C", str(cwd), *a], check=check, capture_output=True,
                          text=True).stdout


@pytest.fixture(autouse=True)
def _iso(tmp_path, monkeypatch):
    sc._dirty_cache.clear()
    rg._root_cache.clear()
    for k, v in {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t",
                 "GIT_COMMITTER_EMAIL": "t@t"}.items():
        monkeypatch.setenv(k, v)
    monkeypatch.delenv("GIT_INDEX_FILE", raising=False)
    monkeypatch.delenv("GIT_EXEC_PATH", raising=False)
    monkeypatch.delenv("GIT_DIR", raising=False)
    monkeypatch.setenv("SWARM_GATE_LOG", str(tmp_path / "gate.jsonl"))
    monkeypatch.setenv("SWARM_PRESERVE_DIR", str(tmp_path / "preserved"))
    monkeypatch.setattr("core.security_hooks.get_app_data_dir", lambda: tmp_path / "appdata")
    (tmp_path / "appdata").mkdir()
    ws = tmp_path / "ws"
    (ws / "Projects" / "X").mkdir(parents=True)
    (ws / "Projects" / "X" / "doc.md").write_text("doc\n")
    (ws / "Knowledge" / "Library").mkdir(parents=True)
    (ws / ".context").mkdir()
    monkeypatch.setenv("SWARM_WORKSPACE", str(ws))
    home = tmp_path / "home"
    (home / "Documents").mkdir(parents=True)
    monkeypatch.setenv("HOME", str(home))
    # nothing reaches the person's daemon: a port nobody listens on
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    monkeypatch.setenv("SWARM_BACKEND_PORT", str(port))
    monkeypatch.delenv("SWARM_CALLER_KEY", raising=False)
    from core import security_hooks as sh
    sh._remote_cli_cache[:] = [0.0, None]
    return SimpleNamespace(ws=ws, home=home)


def _repo(path: Path, *, remote: "Path | None" = None) -> Path:
    path.mkdir(parents=True)
    subprocess.run(["git", "init", "-q", "-b", "main", str(path)], check=True)
    (path / "f.txt").write_text("committed\n")
    _g(path, "add", "-A")
    _g(path, "-c", "core.hooksPath=/dev/null", "commit", "-qm", "init")
    if remote is not None:
        subprocess.run(["git", "init", "-q", "--bare", str(remote)], check=True)
        _g(path, "remote", "add", "origin", str(remote))
        _g(path, "push", "-q", "origin", "main")
    return path.resolve()


def _swarm_shim_dir(d: str) -> bool:
    """Whether *d* holds a SwarmAI exec shim (core/exec_shims writes its name on line 2)."""
    try:
        with open(os.path.join(d, "git"), "rb") as fh:
            return b"SwarmAI git shim" in fh.read(200)
    except OSError:
        return False


@pytest.fixture
def shims(tmp_path):
    """The shims installed for this test's workspace and home; ``run(cmd, cwd)`` runs *cmd*
    in ``sh`` with them first on PATH and a recording fake ``rm`` behind them."""
    exec_shims.install()
    fake = tmp_path / "fakebin"
    fake.mkdir()
    ran = tmp_path / "fake-rm.log"
    (fake / "rm").write_text(f'#!/bin/sh\necho "$@" >> "{ran}"\n')
    (fake / "rm").chmod(0o755)

    def run(cmd, cwd, extra_env=None, fake_rm=True):
        # one SwarmAI install on PATH: the one this test made. Another install's shims (the
        # shell that runs these tests may be a SwarmAI agent's) would check every discard a
        # second time behind this one.
        inherited = [d for d in os.environ["PATH"].split(os.pathsep) if not _swarm_shim_dir(d)]
        path = os.pathsep.join([str(exec_shims.bin_dir()), *([str(fake)] if fake_rm else []), *inherited])
        env = {k: v for k, v in os.environ.items() if k != "SWARM_SHIM_SEEN"}
        env.update({"PATH": path, **(extra_env or {})})
        return subprocess.run(["sh", "-c", cmd], cwd=str(cwd), env=env, capture_output=True,
                              text=True, timeout=60)

    def rm_ran() -> list[str]:
        return ran.read_text().splitlines() if ran.exists() else []
    return SimpleNamespace(run=run, rm_ran=rm_ran)


def _pm(answer="deny"):
    from core.permission_manager import PermissionManager
    pm = PermissionManager()
    pm.asked = []

    async def _decide(session_id, item, timeout=None):
        pm.asked.append(item)
        return answer
    pm.request_decision = _decide  # type: ignore[method-assign]
    pm.pop_decided_by = lambda request_id: "person"  # type: ignore[method-assign]
    return pm


def _gate(pm, ctx=None, shimmed=True):
    from core.security_hooks import create_dangerous_command_gate
    ctx = ctx if ctx is not None else {"sdk_session_id": ME}
    if shimmed:
        exec_shims.agent_env({}, ctx)          # installs the shims and marks the session
    return create_dangerous_command_gate(ctx, ME, pm, enable_human_approval=True)


def _bash(gate, command, cwd="/"):
    return asyncio.run(gate({"tool_name": "Bash", "cwd": str(cwd), "session_id": ME,
                             "tool_input": {"command": command}}, "tu-1", None))


def _rows(tmp_path, wait=0.3):
    from core import executors
    executors.get_pool("pipeline_signal").submit(lambda: None).result(timeout=10)
    time.sleep(wait)
    p = tmp_path / "gate.jsonl"
    return [json.loads(x) for x in p.read_text().splitlines() if x.strip()] if p.exists() else []


def _denied(result) -> bool:
    return (result.get("hookSpecificOutput") or {}).get("permissionDecision") == "deny"


def _reason(result) -> str:
    return (result.get("hookSpecificOutput") or {}).get("permissionDecisionReason", "")


def _refs(repo) -> list[str]:
    return _g(repo, "for-each-ref", "--format=%(refname)", "refs/swarm-preserved/").split()


# ── 1: replay of the real prompts of §1 ─────────────────────────────────────

REPLAY = [
    # (category of §1, command, what happens now: a list item, or the verdict without asking)
    ("rm_unresolved_target", "rm -rf build node_modules", "not asked: rm shim at run time"),
    ("rm_unresolved_target", 'W=$(pwd)/wt; rm -rf "$W"', "not asked: rm shim at run time"),
    ("discard_unchecked", 'git -C "$W" checkout -- .', "not asked: git shim saves first"),
    ("discard_unchecked", 'git -C "$W" reset --hard', "not asked: git shim saves first"),
    ("discard_foreign_uncommitted", "git -C {ws} reset --hard",
     "not asked: git shim refuses only over a live session's uncommitted files"),
    ("irreplaceable_store", "cp /tmp/v11/in.md {ws}/Projects/X/doc.md",
     "not asked: saved first, then runs"),
    ("irreplaceable_store", 'cp /tmp/v11/in.md "$D/doc.md"',
     "not asked: the gate cannot see a store, the file is not one it names"),
    ("irreplaceable_store", 'cp /tmp/v11/in.md "$D/Projects/X/doc.md"',
     "not asked: refused, write the path out"),
    ("irreversible_external", "cat > notes.md <<'EOF'\ngit push --force origin main\nEOF",
     "not asked: data"),
    ("irreversible_external", "gh api -X PATCH repos/o/r -f has_issues=false",
     "not asked: a setting that can be changed back"),
    ("irreversible_external", "gh api repos/o/r/issues --input issue.json",
     "not asked: creating an issue"),
    ("irreversible_external", "gh api graphql -f query='{{viewer{{login}}}}'",
     "not asked: a read"),
    ("irreversible_external", "gh api -X DELETE repos/o/r/hooks/1", "asked: item 2"),
    ("irreversible_external", "gh api -X PUT repos/o/r/collaborators/u", "asked: item 3"),
    ("other", "sudo ls /root", "asked: item 7"),
]


@pytest.mark.parametrize("category, command, now", REPLAY)
def test_replay_maps_every_real_prompt_to_the_list_or_a_verdict(_iso, tmp_path, category,
                                                                  command, now):
    """Invariant 1: each representative real prompt of the 8-week log (§1) is now either a
    list item (asked) or not asked, with the gate's verdict as stated (the shims' run-time
    verdicts are held by invariants 2-4)."""
    (tmp_path / "v11").mkdir(exist_ok=True)
    pm = _pm()
    result = _bash(_gate(pm), command.format(ws=_iso.ws), cwd=tmp_path)
    if now.startswith("asked"):
        assert len(pm.asked) == 1, command
        return
    assert pm.asked == [], command
    if "refused" in now:
        assert _denied(result) and "absolute path" in _reason(result)
    elif "saved first" in now and "shim" not in now:
        assert result["decision"] == "approve" and len(preserve.list_entries()) == 1
    else:
        assert result.get("decision") == "approve", (command, result)


# ── 2 / 3: git discards through the shim ────────────────────────────────────

@pytest.mark.parametrize("spelling", [
    'W={repo}; git -C "$W" reset --hard',
    "cd {repo} && git --git-dir .git --work-tree . reset --hard",
    "cd {repo} && git config alias.undo 'reset --hard' && git undo",
    "cd {repo} && git -c alias.undo='reset --hard' undo",
    "cd {repo} && git -c alias.a=b -c alias.b=c -c alias.c=d -c alias.d='reset --hard' a",
    "git -C {repo} checkout -- f.txt",
    "GIT_DIR={repo}/.git GIT_WORK_TREE={repo} git reset --hard",
    "cd {repo} && git restore f.txt",
    "cd {repo} && git clean -fd",
])
def test_discard_through_the_shim_is_saved_whatever_its_spelling(tmp_path, shims, spelling):
    """Invariant 2: after the discard, refs/swarm-preserved/ holds the real repository's
    changes, however the repository was named; nobody is asked (no prompted row)."""
    repo = _repo(tmp_path / "repo")
    (repo / "f.txt").write_text("uncommitted edit\n")
    (repo / "new.txt").write_text("untracked\n")
    out = shims.run(spelling.format(repo=repo), tmp_path)
    assert out.returncode == 0, out.stderr
    refs = _refs(repo)
    assert len(refs) == 1, out.stderr
    saved = _g(repo, "show", f"{refs[0]}:f.txt")
    assert saved == "uncommitted edit\n"
    assert "SwarmAI saved" in out.stderr and "restore" in out.stderr
    rows = _rows(tmp_path)
    assert rows and all(r["prompted"] is False for r in rows)


@pytest.mark.parametrize("cmd, why", [
    ("git clean -fdx", "ignored files"),
    ("git clean -ffd", "nested repositories"),
])
def test_a_discard_that_cannot_be_saved_is_refused(tmp_path, shims, cmd, why):
    """Invariant 2, the other half: what the save cannot keep is refused, nothing runs,
    nobody is asked."""
    repo = _repo(tmp_path / "repo")
    (repo / "new.txt").write_text("untracked\n")
    out = shims.run(cmd, repo)
    assert out.returncode != 0 and why in out.stderr
    assert (repo / "new.txt").exists() and _refs(repo) == []
    assert all(r["prompted"] is False for r in _rows(tmp_path))


@pytest.mark.parametrize("call", [
    "git config alias.u '!git reset --hard' && git u",
    "git config alias.u '!/usr/bin/env git reset --hard' && git u",
    "git config alias.u '!f() {{ git checkout -- \"$@\"; }}; f' && git u f.txt",
    "git config alias.undo 'reset --hard' && git config alias.u '!git undo' && git u",
    "git -c alias.v='reset --hard' -c alias.u='!git v' u",
    "cd .. && git -C {repo} -c alias.u='!git reset --hard' u",
    "git config alias.u '!sh -c \"git reset --hard\"' && git u",
    "git config alias.u '!G=git; $G reset --hard' && git u",
    "git config alias.u '!echo --hard | xargs git reset' && git u",
    "git config alias.u '!echo \" sh()\"; sh -c \"git reset --hard\"' && git u",
    "git config alias.u '!LESSOPEN=\"|git reset --hard %s\" less f.txt' && git u",
    "git config alias.u '!cd ../other && git reset --hard' && git u",
    "git config alias.u '!./reset-everything.sh' && git u",
    "git config alias.u '!echo hi' && git u",
])
def test_a_shell_alias_is_refused(tmp_path, shims, call):
    """git runs a shell alias's script with its own directory first on PATH, so no git
    call in it reaches the shim, and what the script starts is open-ended: every shell
    alias is refused, nobody is asked, and nothing is discarded."""
    repo = _repo(tmp_path / "repo")
    (repo / "f.txt").write_text("uncommitted edit\n")
    out = shims.run(call.format(repo=repo), repo)
    assert out.returncode != 0 and "shell alias" in out.stderr, out.stderr
    assert (repo / "f.txt").read_text() == "uncommitted edit\n"
    assert _refs(repo) == []
    assert all(r["prompted"] is False for r in _rows(tmp_path))


def test_an_alias_that_cannot_be_read_is_refused(tmp_path, monkeypatch):
    """The shim sends a call to the helper because it may be an alias: when git cannot be
    asked what it stands for, the call is refused, not run unchecked."""
    from core import exec_guard

    def _hang(*a, **k):
        raise subprocess.TimeoutExpired(a[0] if a else "git", 10)
    monkeypatch.setattr(exec_guard.subprocess, "run", _hang)
    with pytest.raises(exec_guard._Unreadable):
        exec_guard._discard_calls(["git", "undo"], str(tmp_path), "")


def test_an_alias_chain_deeper_than_followed_is_refused(tmp_path, shims):
    repo = _repo(tmp_path / "repo")
    (repo / "f.txt").write_text("uncommitted edit\n")
    out = shims.run("git -c alias.a=b -c alias.b=c -c alias.c=d -c alias.d=e "
                    "-c alias.e='reset --hard' a", repo)
    assert out.returncode != 0 and "chain" in out.stderr
    assert (repo / "f.txt").read_text() == "uncommitted edit\n"


def test_a_shell_alias_that_deletes_past_the_rm_shim_is_refused(tmp_path, shims):
    """A shell alias that deletes by a path to rm is refused before git runs it."""
    repo = _repo(tmp_path / "repo")
    (repo / "sub").mkdir()
    _g(repo, "config", "alias.wipe", "!/bin/rm -rf ./sub")
    out = shims.run("git wipe", repo, fake_rm=False)
    assert out.returncode != 0 and "SwarmAI refused" in out.stderr
    assert (repo / "sub").is_dir()
    assert all(r["prompted"] is False for r in _rows(tmp_path))


def test_a_failed_save_refuses_the_discard(tmp_path, shims):
    repo = _repo(tmp_path / "repo")
    (repo / ".gitmodules").write_text('[submodule "x"]\n\tpath = x\n\turl = ./x\n')
    _g(repo, "add", ".gitmodules")
    _g(repo, "commit", "-qm", "sm")
    _g(repo, "config", "submodule.recurse", "true")  # the save cannot keep submodule work
    (repo / ".gitmodules").write_text("work of another length\n")
    out = shims.run("git reset --hard", repo)
    assert out.returncode != 0 and "could not save" in out.stderr
    assert (repo / ".gitmodules").read_text() == "work of another length\n"


def test_a_discard_in_an_empty_repository_is_allowed(tmp_path, shims):
    """Nothing tracked, staged or untracked: nothing to save, so nothing to refuse."""
    repo = tmp_path / "empty"
    subprocess.run(["git", "init", "-q", "-b", "main", str(repo)], check=True)
    out = shims.run("git reset --hard", repo)
    assert out.returncode == 0 and "SwarmAI" not in out.stderr, out.stderr
    assert _refs(repo) == []


@pytest.mark.parametrize("cmd", ["git checkout --ours -- '{f}'", "git checkout --theirs -- '{f}'",
                                 "git checkout HEAD~1 -- '{f}'", "git reset --hard"])
@pytest.mark.parametrize("name", ["f.txt", '"quoted" name.txt'])
def test_a_discard_while_a_conflict_is_resolved_is_saved_and_allowed(tmp_path, shims, cmd, name):
    """A merge conflict is where these commands are used. The save holds the file with its
    conflict markers and every version git has of it, and a restore puts both back."""
    repo = _repo(tmp_path / "repo")
    (repo / name).write_text("base\n")
    _g(repo, "add", "-A")
    _g(repo, "commit", "-qm", "b")
    _g(repo, "checkout", "-qb", "side")
    (repo / name).write_text("theirs\n")
    _g(repo, "commit", "-qam", "s")
    _g(repo, "checkout", "-q", "-")
    (repo / name).write_text("ours\n")
    _g(repo, "commit", "-qam", "o")
    _g(repo, "merge", "-q", "side", check=False)
    stages, text = _g(repo, "ls-files", "-u"), (repo / name).read_text()
    assert len(stages.splitlines()) == 3 and "<<<<<<<" in text
    out = shims.run(cmd.format(f=name), repo)
    assert out.returncode == 0, out.stderr
    assert (repo / name).read_text() != text and len(_refs(repo)) == 1
    preserve.restore(preserve.list_entries()[-1]["id"], force=True)
    assert _g(repo, "ls-files", "-u") == stages and (repo / name).read_text() == text


class _Daemon(BaseHTTPRequestHandler):
    """The daemon's foreign-uncommitted route, as the git shim's helper reads it."""
    found: list = []
    seen: list = []

    def do_GET(self):  # noqa: N802
        _Daemon.seen.append(self.path)
        body = json.dumps({"known": True, "found": _Daemon.found}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a):
        pass


@pytest.fixture
def daemon(monkeypatch):
    srv = HTTPServer(("127.0.0.1", 0), _Daemon)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    monkeypatch.setenv("SWARM_BACKEND_PORT", str(srv.server_address[1]))
    _Daemon.found, _Daemon.seen = [], []
    yield _Daemon
    srv.shutdown()


def test_a_discard_over_another_sessions_work_is_refused_naming_it(tmp_path, shims, daemon):
    """Invariant 3: another live session has uncommitted files in the real repository →
    refused, naming the session and the files, with the way through; nothing runs."""
    repo = _repo(tmp_path / "repo")
    (repo / "f.txt").write_text("their edit\n")
    daemon.found = [{"session": SIB, "files": ["f.txt"]}]
    out = shims.run(f'W={repo}; git -C "$W" checkout -- f.txt', tmp_path)
    assert out.returncode != 0
    assert SIB[:8] in out.stderr and "f.txt" in out.stderr and "worktree" in out.stderr
    assert (repo / "f.txt").read_text() == "their edit\n" and _refs(repo) == []
    assert daemon.seen and "repo=" in daemon.seen[0]
    rows = _rows(tmp_path)
    assert rows[-1]["rule"] == "discard_foreign_uncommitted" and rows[-1]["prompted"] is False


def test_the_daemon_route_names_only_other_sessions_uncommitted_files(tmp_path, monkeypatch):
    """The route the helper asks: another session's uncommitted file is listed, the
    caller's own is not, and a caller with no key is refused."""
    from fastapi.testclient import TestClient
    from core import caller_identity, session_registry
    from main import app
    repo = _repo(tmp_path / "repo")
    (repo / "f.txt").write_text("sib\n")
    (repo / "mine.txt").write_text("mine\n")
    units = {}
    for sid, name in ((SIB, "f.txt"), (ME, "mine.txt")):
        ctx = {"sdk_session_id": sid, "_files_written": {str(repo / name)}}
        units[sid] = SimpleNamespace(_hook_session_context=ctx)
    monkeypatch.setattr(session_registry, "session_router", SimpleNamespace(_units=units),
                        raising=False)
    client = TestClient(app)
    key = caller_identity.agent_key(ME)
    r = client.get("/api/system/foreign-uncommitted", params={"repo": str(repo)},
                   headers={caller_identity.HEADER: key})
    assert r.status_code == 200, r.text
    assert r.json() == {"known": True, "found": [{"session": SIB, "files": ["f.txt"]}]}
    assert client.get("/api/system/foreign-uncommitted",
                      params={"repo": str(repo)}).status_code == 403
    restricted = caller_identity.agent_key("sess-channel", restricted=True)
    assert client.get("/api/system/foreign-uncommitted", params={"repo": str(repo)},
                      headers={caller_identity.HEADER: restricted}).status_code == 403


# ── 4: the rm shim ───────────────────────────────────────────────────────────

def test_rm_shim_refuses_every_protected_root(_iso, tmp_path, shims, monkeypatch):
    """Invariant 4: /, home, a direct child of home, a listed mount point, the workspace
    root and its parent, a whole Brain, a repository with uncommitted work and one with
    unpushed commits are refused; the fake rm behind the shim never runs."""
    mount = tmp_path / "volume"
    mount.mkdir()
    monkeypatch.setattr(exec_shims, "_mount_points", lambda: [str(mount)])
    monkeypatch.setattr(exec_shims, "_temp_roots", lambda: [])   # tmp_path is not scratch
    exec_shims.install()
    dirty = _repo(tmp_path / "dirty")
    (dirty / "f.txt").write_text("uncommitted\n")
    unpushed = _repo(tmp_path / "unpushed")
    stashed = _repo(tmp_path / "stashed", remote=tmp_path / "stashed-remote.git")
    (stashed / "f.txt").write_text("to stash\n")
    _g(stashed, "stash", "-q")
    parent = tmp_path / "worktrees"
    nested = _repo(parent / "run_x" / "repo")
    (nested / "f.txt").write_text("unsaved in a nested repo\n")
    from config import get_app_data_dir
    late_brain = _iso.ws / "Projects" / "MadeLater"     # after the list was written
    late_brain.mkdir()
    deep_parent = tmp_path / "clients"                  # a dirty repo five levels down
    deep = _repo(deep_parent / "a" / "b" / "c" / "d" / "repo")
    (deep / "f.txt").write_text("unsaved, deep\n")
    targets = ["/", str(_iso.home), str(_iso.home / "Documents"), str(mount), str(_iso.ws),
               str(_iso.ws.parent), str(_iso.ws / "Projects" / "X"), str(dirty), str(unpushed),
               str(stashed), str(parent), str(late_brain), str(get_app_data_dir()),
               str(preserve.store_dir()), str(exec_shims.shim_root()),
               str(exec_shims.shim_root() / exec_shims.PROTECTED_FILE), str(deep_parent)]
    preserve.store_dir().mkdir(parents=True, exist_ok=True)
    for t in targets:
        out = shims.run(f"rm -rf '{t}'", tmp_path)
        assert out.returncode != 0 and "SwarmAI refused" in out.stderr, (t, out.stderr)
    # run from inside the shims' own directory: nothing there is deleted
    out = shims.run("rm -rf git", exec_shims.bin_dir())
    assert out.returncode != 0 and "exec-time checks" in out.stderr
    assert shims.rm_ran() == []
    assert all(r["prompted"] is False for r in _rows(tmp_path))


def test_rm_shim_passes_build_dirs_and_a_clean_pushed_worktree(_iso, tmp_path, shims):
    """Invariant 4, the other half: build, node_modules and a clean, pushed repository go
    to rm as written."""
    work = tmp_path / "pkg"
    (work / "build").mkdir(parents=True)
    (work / "node_modules").mkdir()
    clean = _repo(tmp_path / "clean", remote=tmp_path / "remote.git")
    out = shims.run("rm -rf build node_modules", work)
    assert out.returncode == 0, out.stderr
    out = shims.run(f"rm -rf {clean}", tmp_path)
    assert out.returncode == 0, out.stderr
    assert shims.rm_ran() == ["-rf build node_modules", f"-rf {clean}"]


def test_rm_shim_lets_an_approved_brain_delete_through(_iso, tmp_path, shims):
    """Only in the session whose person approved it, until it expires."""
    brain = _iso.ws / "Projects" / "X"
    assert shims.run(f"rm -rf {brain}", tmp_path, {"SWARM_APP_SESSION_ID": "s1"}).returncode != 0
    exec_shims.approve_deletes([str(brain)], "s1")
    assert shims.run(f"rm -rf {brain}", tmp_path, {"SWARM_APP_SESSION_ID": "s2"}).returncode != 0
    assert shims.run(f"rm -rf {brain}", tmp_path, {"SWARM_APP_SESSION_ID": "s1"}).returncode == 0
    assert shims.rm_ran() == [f"-rf {brain}"]
    (exec_shims.shim_root() / exec_shims.APPROVED_FILE).unlink()
    exec_shims.approve_deletes([str(brain)], "s1", ttl=-5)          # an expired approval
    assert shims.run(f"rm -rf {brain}", tmp_path, {"SWARM_APP_SESSION_ID": "s1"}).returncode != 0
    assert shims.rm_ran() == [f"-rf {brain}"]


def test_rm_shim_deletes_a_scratch_repo_under_a_temp_dir(_iso, tmp_path, shims, monkeypatch):
    """A git repository under a temporary directory is scratch: no repository checks."""
    scratch = tmp_path / "scratch"
    monkeypatch.setattr(exec_shims, "_temp_roots", lambda: [str(scratch)])
    exec_shims.install()
    repo = _repo(scratch / "repo")
    (repo / "f.txt").write_text("throwaway\n")
    out = shims.run(f"rm -rf {repo}", tmp_path)
    assert out.returncode == 0, out.stderr
    assert shims.rm_ran() == [f"-rf {repo}"]


def test_rm_shim_refuses_directories_when_its_list_is_missing(_iso, tmp_path, shims):
    (exec_shims.shim_root() / exec_shims.PROTECTED_FILE).unlink()
    work = tmp_path / "pkg" / "build"
    work.mkdir(parents=True)
    out = shims.run(f"rm -rf {work}", tmp_path)
    assert out.returncode != 0 and "list of protected directories" in out.stderr
    assert shims.rm_ran() == []


def test_covered_only_while_the_shim_files_exist(_iso):
    ctx: dict = {}
    exec_shims.agent_env({}, ctx)
    assert exec_shims.covers_session(ctx)
    (exec_shims.bin_dir() / "rm").unlink()
    assert not exec_shims.covers_session(ctx)


def test_rm_shim_steps_aside_inside_git(_iso, tmp_path, shims):
    """A git hook (GIT_INDEX_FILE / GIT_EXEC_PATH set) gets the real rm unchecked."""
    out = shims.run(f"rm -rf {_iso.home}", tmp_path, {"GIT_INDEX_FILE": "/x/index"})
    assert out.returncode == 0 and shims.rm_ran() == [f"-rf {_iso.home}"]


def test_protected_roots_on_linux(_iso, monkeypatch, tmp_path):
    monkeypatch.setattr(exec_shims.sys, "platform", "linux")
    mnt = tmp_path / "mnt-usb"
    mnt.mkdir()
    monkeypatch.setattr(exec_shims, "_mount_points", lambda: [str(mnt)])
    rows = dict((p, k) for k, p in exec_shims.protected_roots())
    assert rows["/"] == "root" and rows[os.path.realpath(_iso.home)] == "home"
    assert rows[os.path.realpath(_iso.home / "Documents")] == "home-child"
    assert rows[os.path.realpath(mnt)] == "mount"
    assert rows[os.path.realpath(_iso.ws)] == "workspace"
    assert rows[os.path.realpath(_iso.ws / "Projects" / "X")] == "store"
    assert rows[os.path.realpath(_iso.ws.parent)] == "ancestor"
    assert os.path.realpath(_iso.ws / "Projects" / "X" / "doc.md") not in rows


def test_protected_roots_on_macos(_iso, monkeypatch, tmp_path):
    """macOS: every real mount under /Volumes is protected (os.path.ismount)."""
    monkeypatch.setattr(exec_shims.sys, "platform", "darwin")
    real_subdirs = exec_shims._subdirs
    monkeypatch.setattr(exec_shims, "_subdirs",
                        lambda d: ["/Volumes/Data", "/Volumes/notamount"] if d == "/Volumes"
                        else real_subdirs(d))
    real_ismount = os.path.ismount
    monkeypatch.setattr(exec_shims.os.path, "ismount",
                        lambda p: p == "/Volumes/Data" or real_ismount(p))
    assert exec_shims._mount_points() == ["/Volumes/Data"]


def test_windows_paths_are_written_in_their_git_bash_form(monkeypatch):
    """Windows (Git Bash runs the same sh shims): PATH and the list use /c/... paths."""
    monkeypatch.setattr(exec_shims.sys, "platform", "win32")
    assert exec_shims.sh_path("C:\\Users\\a\\.swarm-ai\\exec-shims\\bin") == \
        "/c/Users/a/.swarm-ai/exec-shims/bin"
    assert exec_shims.sh_path("D:\\") == "/d/"
    assert "'/c/Users/a/bin:'" in exec_shims._prepend_line(exec_shims.sh_path("C:\\Users\\a\\bin"))


@pytest.mark.parametrize("command", [
    "/bin/rm -rf ~/Documents",
    "PATH=/usr/bin:/bin rm -rf $X",
    "find . -print0 | xargs -0 /bin/rm -rf ~/x",
    'R=$(command -v rm); "$R" -rf ~/x',
    "path=(/bin $path); rm -rf ~/x",
    "sh -c '/bin/rm -rf ~/x'",
    "eval '/bin/rm -rf ~/x'",
    "echo '/bin/rm -rf ~/x' | sh",
    "echo '/bin/rm --recursive --force ~/x' | sh",
    "echo '/bin/rm -rf ~/x' |& sh",
    "echo -n /bin/rm -rf ~/x | bash",
    "{ echo '/bin/rm -rf ~/x'; } | sh",
    "for i in 1; do echo '/bin/rm -rf ~/x'; done | sh",
    "echo '/bin/rm -rf ~/x' | bash -",
    "sh <(echo '/bin/rm -rf ~/x')",
    "sh < <(echo '/bin/rm -rf ~/x')",
    "; ".join(["echo a b c d e f g h i"] * 8) + "; echo '/bin/rm -rf ~/x' | sh",
    "{ echo '/bin/rm -rf ~/x'; " + " ".join(f"echo a{k};" for k in range(80)) + " } | sh",
    "bash <<< '/bin/rm -rf ~/x'",
    "echo hi # note\n/bin/rm -rf ~/x",               # a comment ends at its own line
    "# note\n/bin/rm -rf ~/x",
    "echo a#b; /bin/rm -rf ~/x",                      # a # inside a word is no comment
    "x() { echo '/bin/rm -rf ~/x'; }; x | sh",          # a function piped into a shell
    "function x { echo '/bin/rm -rf ~/x'; }; x | sh",
])
def test_a_call_that_bypasses_the_shims_gets_the_text_fallback(_iso, command):
    """The shims are a helper, not a boundary (§3.2): in a session that has them, a call
    that would skip them is judged by the gate's text rules, still without asking."""
    pm = _pm()
    result = _bash(_gate(pm), command, cwd=_iso.home)
    assert pm.asked == []
    assert _denied(result) and "[rule: rm_unresolved_target]" in _reason(result)


@pytest.mark.parametrize("command, cwd", [
    ("rm -rf build && cat i.sh | sh", "home"),        # the rm is plain
    ("echo 'rm -rf ~/x' | sh", "home"),               # the piped script's rm is plain
    ("sh -c '/bin/rm -rf ./b'", "tmp"),               # a path to rm, in a temp directory
    ("echo '/bin/rm -rf ./b' | sh", "tmp"),
    # a process substitution that feeds no shell: the text after it is not a script
    ("diff <(cat a) <(cat b); bash build.sh; echo '/bin/rm -rf ~/x is not run'", "home"),
])
def test_only_what_skips_the_shims_gets_the_text_fallback(_iso, tmp_path, monkeypatch, command, cwd):
    """A plain rm the shim checks at run time is not judged by the text, even beside a pipe
    into a shell; a script handed to a shell is judged in the directory it runs in."""
    from core import security_hooks as sh
    # wherever TMPDIR puts the test's directory, it stands for one under /tmp
    monkeypatch.setattr(sh, "_SAFE_RM_PREFIXES", (*sh._SAFE_RM_PREFIXES, f"{tmp_path}/"))
    pm = _pm()
    where = _iso.home if cwd == "home" else tmp_path
    result = _bash(_gate(pm), command, cwd=where)
    assert pm.asked == [] and not _denied(result), _reason(result)


_NO_RM = [                                  # a program in a variable that is not given rm
    "$PY -m pytest -rfE tests/test_a.py",
    "PY=.venv/bin/python; $PY -m pytest -rf tests/test_a.py",
]


@pytest.mark.parametrize("command", _NO_RM + [
    'rm -rf build; "$PY" x.py',
    'rm -rf build; "$SWARM_BACKEND_BIN" py -m scripts.swarm_out runs',
    "D=$(mktemp -d); env -u A ls; rm -rf $D",
    "env -u A ls; rm -rf build", "env --unset=A ls; rm -rf build",
    'find "$D" -name x; rm -rf build',
])
def test_a_program_in_a_variable_does_not_hide_a_plain_rm(_iso, command):
    pm = _pm()
    result = _bash(_gate(pm), command, cwd=_iso.home)
    assert pm.asked == [] and not _denied(result), _reason(result)


@pytest.mark.parametrize("command", _NO_RM)
def test_a_program_in_a_variable_is_no_rm_without_the_shims(_iso, command):
    assert not _denied(_bash(_gate(_pm(), shimmed=False), command, cwd=_iso.home))


@pytest.mark.parametrize("before", ["", "ls; "])
@pytest.mark.parametrize("command", [
    "/bin/rm -rf ~/x",
    'R=rm; "$R" -rf ~/x', "R=/bin/rm; $R -rf ~/x", "export R='rm'; $R -rf ~/x",
    "R=$(which rm); $R -rf ~/x", "R=rm; ls | xargs $R -rf",
    "PATH=/bin rm -rf ~/x", "export PATH=/bin; rm -rf ~/x",
    "env -i rm -rf ~/x", "env -iu A rm -rf ~/x", "env -u PATH rm -rf ~/x",
    "env --unset=PATH rm -rf ~/x",
    "ls | xargs /bin/rm -rf", "find ~/x -exec /bin/rm -rf {} +",
    "sh -c '/bin/rm -rf ~/x'",
])
def test_an_rm_the_shim_does_not_see_stays_refused(_iso, command, before):
    pm = _pm("approve")
    result = _bash(_gate(pm), before + command, cwd=_iso.home)
    assert pm.asked == []
    assert _denied(result) and "[rule: rm_unresolved_target]" in _reason(result)


def test_an_rm_as_administrator_does_not_run_unasked(_iso):
    pm = _pm()
    assert _denied(_bash(_gate(pm), "ls; sudo rm -rf ~/x", cwd=_iso.home)) and len(pm.asked) == 1


def test_a_script_after_a_cd_is_not_judged_in_the_old_directory(_iso, tmp_path):
    pm = _pm()
    result = _bash(_gate(pm), f"cd {_iso.home} && sh -c '/bin/rm -rf ./b'", cwd=tmp_path)
    assert _denied(result) and "[rule: rm_unresolved_target]" in _reason(result)


def test_a_wrapper_given_by_its_path_is_unwrapped_by_every_reader():
    """`/usr/bin/env git …` runs git: each of the gate's three wrapper readers says so."""
    from core import security_hooks as sh
    from core.shell_segments import command_tokens
    for words in (["/usr/bin/env", "git", "push", "-f"], ["/usr/bin/nice", "git", "push"]):
        assert sh._command_words(words)[0] == "git", words
        assert sh._unwrap_program(words)[0] == "git", words
    assert command_tokens(["/usr/bin/env", "A=b", "git", "push"])[0] == "git"

# ── 5: inside a git hook ─────────────────────────────────────────────────────

def test_a_pre_commit_hook_discard_makes_no_save(tmp_path, shims):
    """Invariant 5: `git checkout -- .` in a pre-commit hook never reaches the save (git
    runs the hook with its own git first on PATH, and GIT_INDEX_FILE set): no preserved
    ref, no helper call (no row), and the commit costs about what it costs without shims."""
    repo = _repo(tmp_path / "repo")
    hook = repo / ".git" / "hooks" / "pre-commit"
    hook.write_text("#!/bin/sh\ngit checkout -- .\n")
    hook.chmod(0o755)
    (repo / "g.txt").write_text("new\n")
    _g(repo, "add", "g.txt")
    (repo / "f.txt").write_text("unstaged edit\n")
    t0 = time.monotonic()
    out = shims.run("git commit -qm two", repo)
    took = time.monotonic() - t0
    assert out.returncode == 0, out.stderr
    assert _refs(repo) == [] and _rows(tmp_path, wait=0) == []
    assert (repo / "f.txt").read_text() == "committed\n"     # the hook did discard
    assert took < 5.0


def test_a_non_discard_git_call_runs_the_real_git_without_the_backend(tmp_path, shims):
    repo = _repo(tmp_path / "repo")
    out = shims.run("git status --short && git log --oneline -1 && git checkout -b topic",
                    repo)
    assert out.returncode == 0 and "init" in out.stdout
    assert _rows(tmp_path, wait=0) == []


# ── 8: the list, item by item ────────────────────────────────────────────────

LIST_INPUTS = [
    ("1 rewrite remote history", "git push --force origin main"),
    ("2 delete on the remote", "git push origin --delete topic"),
    ("2 delete on the code host", "gh repo delete o/r --yes"),
    ("3 visibility", "gh repo edit o/r --visibility private"),
    ("3 collaborators", "gh api -X PUT repos/o/r/collaborators/u"),
    ("3 visibility (REST private)", "gh api -X PATCH repos/o/r -F private=true"),
    ("3 visibility (a body from a file)", "gh api -X PATCH repos/o/r --input body.json"),
    ("3 transfer (a body from a file)", "gh api repos/o/r/transfer --input body.json"),
    ("3 visibility (GraphQL)",
     "gh api graphql -f query='mutation{updateRepository(input:{repositoryId:\"x\"}){c}}'"),
    ("1 rewrite, git by its path", "/usr/bin/git push -f origin main"),
    ("1 rewrite, a wrapper by its path", "/usr/bin/env git push -f origin main"),
    ("3 a GraphQL call SwarmAI cannot read", "gh api graphql -F query=@mutation.graphql"),
    ("3 visibility, a full URL", "gh api https://api.github.com/repos/o/r -X PATCH --input f.json"),
    ("2 delete, GraphQL at a full URL", "gh api https://api.github.com/graphql "
     "-f query='mutation{deleteRepository(input:{repositoryId:\"R_x\"}){clientMutationId}}'"),
    ("2 delete, GraphQL at /graphql",
     "gh api /graphql -f query='mutation{deleteRepository(input:{repositoryId:\"R_x\"}){c}}'"),
    ("2 delete, GitHub Enterprise", "gh api https://ghe.example.com/api/v3/repos/o/r -X DELETE"),
    ("3 a GraphQL query in a variable", 'gh api graphql -f query="$Q"'),
    ("3 a GraphQL query in a variable, apostrophes in comments",
     "# check the repo's state\ngh api graphql -f query=\"$Q\"  # don't cache"),
    ("2 delete, apostrophes in comments", "# the repo's done\ngh repo delete o/r --yes # don't"),
    ("2 delete after a commented command",
     "echo hi # it's\ngh repo delete o/r --yes # don't"),
    ("3 a GraphQL query in a variable after a commented command",
     "echo hi # it's\ngh api graphql -f query=\"$Q\" # don't"),
    ("1 rewrite after a # inside a word", "curl -s https://x.test/#top && git push -f origin main"),
    ("2 delete after $'...' quoting", "echo $'\\'' ; gh repo delete o/r --yes # '"),
    ("3 a field name in a variable", 'gh api repos/o/r -X PATCH -f "$KV"'),
    ("4 publish", "npm publish"),
    ("4 publish", "gh release create v1.0 dist/*"),
    ("6 a whole Brain", "rm -rf Projects/X"),
    ("6 a store root", "mv Knowledge/Library /tmp/lib"),
    ("7 system-level", "sudo ls /root"),
    ("7 system-level", "kill -9 4242"),
]


@pytest.mark.parametrize("item, command", LIST_INPUTS)
def test_each_list_item_gets_a_card(_iso, item, command):
    """Invariant 8: each item of §3.1 asks once, with a plain card: what it does, the
    target, whether it can be undone (no rule id)."""
    pm = _pm()
    result = _bash(_gate(pm), command, cwd=_iso.ws)
    assert _denied(result) and len(pm.asked) == 1, item
    card = pm.asked[0]["reason"].splitlines()
    assert len(card) == 3 and card[1].startswith("Target: ") and "[rule:" not in card[0]
    assert pm.asked[0]["options"] == ["approve", "deny"]


@pytest.mark.parametrize("command", [
    "gh api graphql -f query='query($o:String!){repository(owner:$o,name:\"r\"){id}}' -f o=x",
    'gh api repos/o/r -X PATCH -f description="$D"',   # the field is named: not visibility
    "gh api graphql -f query=@x",                      # -f sends @x as it is
])
def test_code_host_calls_the_text_shows_are_not_asked(_iso, command):
    """Invariant 9: a GraphQL read with variables in a single-quoted query, or a write
    whose fields are named, is not on the list."""
    pm = _pm()
    result = _bash(_gate(pm), command, cwd=_iso.ws)
    assert pm.asked == [] and not _denied(result), _reason(result)


def test_item_5_and_8_still_ask(_iso, monkeypatch):
    """Item 5 (an off-machine tool) and item 8 (a Pipeline v1 authorization) ask too."""
    from core.security_hooks import create_external_approval_gate
    import core.tool_risk as tr
    monkeypatch.setattr(tr, "user_overrides", lambda name, server=None: None)
    pm = _pm()
    gate = create_external_approval_gate({"sdk_session_id": ME}, ME, pm, True)
    asyncio.run(gate({"tool_name": "mcp__slack__send_message", "tool_input": {}}, "t1", None))
    assert len(pm.asked) == 1 and "Target: slack" in pm.asked[0]["reason"]
    pm = _pm()
    cmd = '"$SWARM_BACKEND_BIN" pipeline-v1 run-land --project P --run-id run_x --request req_1'
    _bash(_gate(pm), cmd)
    assert len(pm.asked) == 1 and pm.asked[0]["approval_class"] == "run_authorization"


def test_a_code_host_declared_in_a_profile_is_covered(_iso, tmp_path, monkeypatch):
    """Invariant 8: a code host profile that declares its CLI's verbs puts them on the list,
    with no gate change; the same CLI's other calls are not asked."""
    import core.code_host_profiles as chp
    from core import security_hooks as sh
    d = tmp_path / "toolkit" / "code-host-profiles"
    d.mkdir(parents=True)
    (d / "gitlab.yaml").write_text(
        "profiles:\n"
        "  - name: gitlab\n"
        "    hosts: [gitlab.example.org]\n"
        "    kind: internal\n"
        "    delivery_contract: {remote_kind: gitlab-mr, review_path: local, auto_send: manual-push}\n"
        "    remote_cli:\n"
        "      program: glab\n"
        "      value_options: [-R, --repo, -X, --method, -f, -F, --field, --raw-field]\n"
        "      verbs:\n"
        "        - {effect: delete, words: ['*', delete]}\n"
        "        - {effect: delete, words: [api], methods: [DELETE]}\n"
        "        - {effect: visibility, words: [repo, edit], options: [--visibility]}\n")
    monkeypatch.setattr(chp, "internal_profiles_dir", lambda: d)
    sh._remote_cli_cache[:] = [0.0, None]
    for command, asked in (("glab repo delete g/r --yes", 1),
                           ("glab api -X DELETE projects/1/hooks/2", 1),
                           ("glab repo edit g/r --visibility private", 1),
                           ("glab repo view g/r", 0),
                           ("glab api projects/1", 0),
                           ("gh repo delete o/r --yes", 1)):      # the shipped one still holds
        pm = _pm()
        _bash(_gate(pm), command)
        assert len(pm.asked) == asked, command
    # an unparseable command: the declared words in the text are enough
    assert sh._is_irreversible_external_op("glab repo delete g/r # it's gone")


# ── 9: nothing outside the list asks ─────────────────────────────────────────

def test_no_old_rule_outside_the_list_writes_a_prompted_row(_iso, tmp_path, monkeypatch):
    """Invariant 9: one input per old rule of §4 that left the list, in a session with the
    shims and in one without them: no prompt, and no gate row with prompted: true. Every
    prompted row any rule writes belongs to the list."""
    from core import session_registry
    repo = _repo(tmp_path / "repo")
    (repo / "f.txt").write_text("sibling edit\n")
    sib = {"sdk_session_id": SIB, "_files_written": {str(repo / "f.txt")}}
    me = {"sdk_session_id": ME, "_files_written": set()}
    monkeypatch.setattr(session_registry, "session_router", SimpleNamespace(
        _units={SIB: SimpleNamespace(_hook_session_context=sib),
                ME: SimpleNamespace(_hook_session_context=me)}), raising=False)
    (tmp_path / "in.md").write_text("in\n")
    old_rules = [
        ("rm_unresolved_target", "rm -rf build", tmp_path),
        ("rm_unresolved_target", "rm -rf $W", tmp_path),
        ("discard_unchecked", f"W={repo}; git -C $W reset --hard", tmp_path),
        ("discard_foreign_uncommitted", f"cd {repo} && git checkout -- f.txt", tmp_path),
        ("irreplaceable_store (a file)", f"cp {tmp_path}/in.md {_iso.ws}/Projects/X/doc.md",
         tmp_path),
        ("irreplaceable_store (a file)", "cp in.md Projects/X/doc.md", tmp_path),
        ("irreplaceable_store (a governance file)", f"rm {_iso.ws}/.context/MEMORY.md",
         tmp_path),
        ("irreversible_external (narrowed)", "gh api -X PATCH repos/o/r -f has_wiki=false",
         tmp_path),
    ]
    for shimmed in (True, False):
        for rule, command, cwd in old_rules:
            pm = _pm(answer="approve")
            ctx = dict(me)
            _bash(_gate(pm, ctx, shimmed=shimmed), command, cwd)
            assert pm.asked == [], (rule, command, shimmed)
    rows = _rows(tmp_path)
    assert rows, "the refusals and saves above are logged"
    assert not [r for r in rows if r.get("prompted")]
    # and the rows that do say prompted are list items only
    pm = _pm(answer="deny")
    for _item, command in LIST_INPUTS:
        _bash(_gate(pm), command, cwd=_iso.ws)
    prompted = [r for r in _rows(tmp_path) if r.get("prompted")]
    assert len(prompted) == len(LIST_INPUTS)
    assert all(r["rule"] in LIST_RULES or r["rule"].startswith(LIST_RULES_PREFIX)
               for r in prompted)


# ── P6: the log ──────────────────────────────────────────────────────────────

def test_tests_and_probes_never_write_the_production_log(tmp_path, monkeypatch):
    """Without SWARM_GATE_LOG, only a process that makes real decisions (the daemon, the
    shims' helper) writes the production log; a test or a probe writes nowhere."""
    from core import gate_decision_log as gdl
    monkeypatch.delenv("SWARM_GATE_LOG")
    monkeypatch.setattr(gdl, "_production", False)
    prod = gdl.log_path()
    before = prod.read_text() if prod.exists() else None
    gdl.record_decision("g", "deny", {"tool_name": "Bash", "session_id": "probe"}, "x")
    assert (prod.read_text() if prod.exists() else None) == before
    gdl.enable_production_log()
    gdl.record_decision("g", "deny", {"tool_name": "Bash", "session_id": "real"}, "x")
    assert '"real"' in prod.read_text()


@pytest.mark.parametrize("which", ["bash", "external"])
def test_a_cancelled_prompt_writes_a_row(tmp_path, monkeypatch, which):
    """A prompt whose wait is cancelled (the turn stopped) still writes one prompted row."""
    from core.permission_manager import PermissionManager
    from core.security_hooks import create_dangerous_command_gate, create_external_approval_gate
    import core.tool_risk as tr
    monkeypatch.setattr(tr, "user_overrides", lambda name, server=None: None)
    pm = PermissionManager(persist_path=tmp_path / "pending.json")

    async def _cancelled(session_id, item, timeout=None):
        raise asyncio.CancelledError
    pm.request_decision = _cancelled  # type: ignore[method-assign]
    if which == "bash":
        gate = create_dangerous_command_gate({"sdk_session_id": ME}, ME, pm, True)
        event = {"tool_name": "Bash", "tool_input": {"command": "git push -f origin main"}}
    else:
        gate = create_external_approval_gate({"sdk_session_id": ME}, ME, pm, True)
        event = {"tool_name": "mcp__slack__send_message", "tool_input": {}}
    with pytest.raises(asyncio.CancelledError):
        asyncio.run(gate(event, "tu-1", None))
    rows = _rows(tmp_path)
    assert len(rows) == 1 and rows[0]["decision"] == "cancelled" and rows[0]["prompted"] is True


# ── the one injection point ─────────────────────────────────────────────────

def test_agent_env_puts_the_shims_first_and_keeps_a_work_orders_env_file(tmp_path):
    work_env = tmp_path / "session-env.sh"
    work_env.write_text("export FROM_ORDER=1\nPATH=/order/bin:$PATH\n")
    env = exec_shims.agent_env({"A": "1", exec_shims.ENV_FILE_VAR: str(work_env)})
    combined = env[exec_shims.ENV_FILE_VAR]
    assert combined != str(work_env) and env["A"] == "1"
    assert exec_shims.agent_env(env) == env                 # idempotent
    out = subprocess.run(["sh", "-c", f'. "{combined}"; echo "$FROM_ORDER|$PATH"'],
                         capture_output=True, text=True, env={"PATH": "/usr/bin:/bin"})
    order, path = out.stdout.strip().split("|")
    assert order == "1" and path.split(":")[0] == str(exec_shims.bin_dir())
    assert "/order/bin" in path.split(":")
    plain = exec_shims.agent_env({})
    assert plain[exec_shims.ENV_FILE_VAR].endswith("env.sh")
    ctx: dict = {}
    exec_shims.agent_env({}, ctx)
    assert exec_shims.covers_session(ctx)


def test_every_cli_spawn_env_builder_injects_the_shims(monkeypatch):
    """The spawn sites of §3.2: a chat session's options, every SessionUnit spawn, and the
    job executor's CLI environment."""
    from types import SimpleNamespace as NS
    from core.session_unit import _enable_stream_reader_options
    from jobs import executor
    opts = NS(env={"X": "1"}, extra_args={})
    _enable_stream_reader_options(opts)
    assert opts.env[exec_shims.ENV_FILE_VAR].startswith(str(exec_shims.shim_root()))
    monkeypatch.setattr(executor, "_bedrock_api_key", lambda: None)
    env = executor._build_cli_env({})
    assert env[exec_shims.ENV_FILE_VAR].startswith(str(exec_shims.shim_root()))
    import inspect
    from core import prompt_builder
    src = inspect.getsource(prompt_builder.PromptBuilder.build_options)
    assert "exec_shims.agent_env(session_env, session_context)" in src
