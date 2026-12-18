"""A source-built Host makes its own build's Hive package from the commit its build records,
once the checkout it came from has moved on (hive/host_artifacts).

A real temporary git repository is the checkout; its hive/release.sh is a small script that
records how it was run and writes a package of the source it runs in (its BUILD.json from the
real backend/scripts/build_identity.py), fails, or hangs. No network, no AWS.

Questions:
- does a checkout that moved on past the Host's build get the package of that build, made in a
  temporary worktree at the commit the build identity records (its computed id the Host's),
  with the checkout's node_modules linked in and its venv first on PATH, and put in the
  checkout's dist/;
- is a Host built with uncommitted changes refused for good, saying so, and nothing run;
- is a recorded commit the checkout does not hold a reason that runs out, not a permanent one;
- is the worktree gone (no directory, no git worktree entry, the checkout's node_modules
  intact) after a success, a failure and a timeout, and is a slot a killed process left
  removed before the next build;
- does a timeout end release.sh's whole process group, and does this process's exit end a
  build's groups; is a group a killed process left ended before the next build (only while its
  leader is still the recorded process);
- are the checkout's dependencies reused only when the commit holds the same lockfile, and
  installed in the worktree otherwise;
- is a temporary area inside the checkout refused, and do the checkout's git hooks stay off.
"""
from __future__ import annotations

import asyncio
import json
import os
import stat
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

from core import build_identity as bi
from hive import host_artifacts as ha
from hive import provisioner as prov

VERSION = "9.9.9"
_TOOL = Path(__file__).resolve().parents[1] / "scripts" / "build_identity.py"
_GIT = ["-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "commit.gpgsign=false"]

_RELEASE = """#!/bin/bash
set -e
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
V="${@: -1}"
python3 - "$ROOT" "$@" <<'PY' >> "$FAKE_RELEASE_LOG"
import json, os, subprocess, sys
root = sys.argv[1]
nm = os.path.join(root, "desktop", "node_modules")
head = subprocess.run(["git", "-C", root, "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
print(json.dumps({"argv": sys.argv[2:], "cwd": os.getcwd(), "root": root, "head": head,
                  "node_modules": os.readlink(nm) if os.path.islink(nm) else None,
                  "path0": os.environ.get("PATH", "").split(os.pathsep)[0]}))
PY
case "${FAKE_RELEASE_MODE:-ok}" in
  fail) echo "ERROR: the frontend build failed" >&2; exit 3 ;;
  hang) (sleep 60; touch "$ROOT/late") & echo $! > "$FAKE_RELEASE_CHILD"; sleep 60 ;;
esac
mkdir -p "$ROOT/dist"
NAME="swarmai-hive-v${V}-linux-arm64"
printf 'package of %s\\n' "$(git -C "$ROOT" rev-parse HEAD)" > "$ROOT/dist/$NAME.tar.gz"
python3 "$FAKE_RELEASE_TOOL" write "$ROOT" "$ROOT/dist/$NAME.build.json.in" --version "$V" >/dev/null
python3 "$FAKE_RELEASE_TOOL" sidecar "$ROOT/dist/$NAME.build.json.in" "$ROOT/dist/$NAME.tar.gz" "$ROOT/dist/$NAME.build.json"
rm -f "$ROOT/dist/$NAME.build.json.in"
"""


def _git(root: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(root), *_GIT, *args], check=True, capture_output=True,
                          text=True).stdout.strip()


def _commit(root: Path, msg: str) -> str:
    _git(root, "add", "-A")
    _git(root, "commit", "-q", "-m", msg)
    return _git(root, "rev-parse", "HEAD")


@pytest.fixture
def world(tmp_path, monkeypatch):
    """A checkout (commit C1, its build the Host's), and the data directory beside it."""
    root = tmp_path / "checkout"
    for rel, text in {"VERSION": VERSION + "\n", "backend/app.py": "print('one')\n",
                      "backend/uv.lock": "lock one\n", "desktop/package-lock.json": "{}\n",
                      "desktop/src/main.ts": "export {}\n", "hive/release.sh": _RELEASE,
                      ".gitignore": "dist/\nnode_modules/\n.venv/\nlate\n"}.items():
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_text(text)
    script = root / "hive" / "release.sh"
    script.chmod(script.stat().st_mode | stat.S_IEXEC)
    (root / "desktop" / "node_modules").mkdir()
    (root / "desktop" / "node_modules" / "marker").write_text("installed\n")
    (root / "backend" / ".venv" / "bin").mkdir(parents=True)
    _git(tmp_path, "init", "-q", str(root))
    c1 = _commit(root, "the Host's build")
    data = tmp_path / "data"
    monkeypatch.setenv("SWARM_DATA_DIR", str(data))
    log = tmp_path / "release.log"
    monkeypatch.setenv("FAKE_RELEASE_LOG", str(log))
    monkeypatch.setenv("FAKE_RELEASE_TOOL", str(_TOOL))
    monkeypatch.setenv("FAKE_RELEASE_CHILD", str(tmp_path / "child.pid"))
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", os.devnull)      # no global core.hooksPath masks a hook
    monkeypatch.setattr(bi, "source_root", lambda: root)
    monkeypatch.setattr(prov, "_local_package_dirs", lambda: [root / "dist"])
    host = bi._tool().compute(root)
    monkeypatch.setattr(bi, "_CACHE", [True, host])
    return {"root": root, "c1": c1, "host": host, "data": data, "log": log, "tmp": tmp_path}


def _move_on(root: Path) -> str:
    """Another session lands a change: the checkout is no longer at the Host's build."""
    (root / "backend" / "app.py").write_text("print('two')\n")
    return _commit(root, "landed by another session")


def _ask_twice(want: str):
    """The first ask (Building, the build started), then the ask after it ended: its package,
    or the Unavailable it raised."""
    async def go():
        with pytest.raises(ha.Building):
            await ha.package(VERSION, want)
        await ha.settle()
        try:
            return await ha.package(VERSION, want)
        except ha.Unavailable as e:
            return e
    return asyncio.run(go())


def _running(pid: int) -> bool:
    """Whether *pid* still runs (a zombie nobody reaped has ended: an init that does not reap
    orphans keeps them listed)."""
    got = subprocess.run(["ps", "-o", "stat=", "-p", str(pid)], capture_output=True, text=True).stdout.strip()
    return bool(got) and not got.startswith("Z")


def _group_running(pgid: int) -> bool:
    """Whether any process of group *pgid* still runs (zombies nobody reaped have ended)."""
    out = subprocess.run(["ps", "-A", "-o", "pgid=,stat="], capture_output=True, text=True).stdout
    return any(ln.split()[0] == str(pgid) and not ln.split()[1].startswith("Z")
               for ln in out.splitlines() if len(ln.split()) >= 2)


def _runs(log: Path) -> list[dict]:
    return [json.loads(ln) for ln in log.read_text().splitlines()] if log.exists() else []


def _no_worktree_left(w: dict) -> None:
    root = w["root"]
    listed = [ln.split(" ", 1)[1] for ln in _git(root, "worktree", "list", "--porcelain").splitlines()
              if ln.startswith("worktree ")]
    assert [Path(p).resolve() for p in listed] == [root.resolve()]
    slots = w["data"].joinpath(*ha.SLOTS_DIR)
    assert not slots.exists() or list(slots.iterdir()) == []
    # the checkout's own dependencies were linked, never removed
    assert (root / "desktop" / "node_modules" / "marker").read_text() == "installed\n"


def test_moved_checkout_gets_its_package_from_the_recorded_commit(world):
    root, host = world["root"], world["host"]
    c2 = _move_on(root)
    assert bi._tool().compute(root)["id"] != host["id"]
    got = _ask_twice(host["id"])
    assert not isinstance(got, Exception), got
    data, info = got
    assert info["id"] == host["id"] and info["commit"] == world["c1"]
    assert data == f"package of {world['c1']}\n".encode()
    (run,) = _runs(world["log"])
    slot = ha._slot(VERSION, host["id"])
    assert Path(run["root"]) == slot.resolve() and run["head"] == world["c1"]
    assert not str(slot.resolve()).startswith(str(root.resolve()))          # never inside the checkout
    assert run["argv"] == ["--no-upload", "--fresh-frontend", VERSION]
    assert run["node_modules"] == str(root / "desktop" / "node_modules")
    assert run["path0"] == str(root / "backend" / ".venv" / "bin")
    # the checkout stays where the other sessions left it; the package lands in its dist/
    assert _git(root, "rev-parse", "HEAD") == c2 and _git(root, "status", "--porcelain") == ""
    assert (root / "dist" / f"swarmai-hive-v{VERSION}-linux-arm64.tar.gz").is_file()
    _no_worktree_left(world)
    # made once: the next ask finds it in dist/
    assert asyncio.run(ha.package(VERSION, host["id"]))[1]["id"] == host["id"] and len(_runs(world["log"])) == 1


def test_uncommitted_build_is_refused_for_good(world, monkeypatch):
    root = world["root"]
    (root / "backend" / "app.py").write_text("print('not committed')\n")
    dirty = bi._tool().compute(root)                    # the Host was built from this tree
    assert dirty["commit"] == world["c1"] and dirty["id"] != world["host"]["id"]
    monkeypatch.setattr(bi, "_CACHE", [True, dirty])
    _git(root, "checkout", "--", "backend/app.py")
    _move_on(root)
    got = _ask_twice(dirty["id"])
    assert isinstance(got, ha.Unavailable)
    assert "uncommitted changes" in str(got) and world["c1"][:12] in str(got)
    assert ha.package_expires(VERSION, dirty["id"]) is False
    assert _runs(world["log"]) == []
    _no_worktree_left(world)


def test_recorded_commit_not_in_the_checkout_runs_out(world, monkeypatch):
    missing = dict(world["host"], commit="f" * 40)
    monkeypatch.setattr(bi, "_CACHE", [True, missing])
    _move_on(world["root"])
    with pytest.raises(ha.Unavailable) as got:
        asyncio.run(ha.package(VERSION, missing["id"]))
    assert "is not in the checkout" in str(got.value) and "f" * 12 in str(got.value)
    assert ha.package_expires(VERSION, missing["id"]) is True
    _no_worktree_left(world)


def test_failed_release_leaves_no_worktree(world, monkeypatch):
    monkeypatch.setenv("FAKE_RELEASE_MODE", "fail")
    _move_on(world["root"])
    got = _ask_twice(world["host"]["id"])
    assert isinstance(got, ha.Unavailable) and "failed (exit 3): ERROR: the frontend build failed" in str(got)
    assert ha.package_expires(VERSION, world["host"]["id"]) is True
    assert len(_runs(world["log"])) == 1
    _no_worktree_left(world)


def test_timed_out_release_is_ended_whole_and_leaves_no_worktree(world, monkeypatch):
    monkeypatch.setenv("FAKE_RELEASE_MODE", "hang")
    monkeypatch.setattr(ha, "PACKAGE_TIMEOUT_S", 2)
    _move_on(world["root"])
    started = time.monotonic()
    got = _ask_twice(world["host"]["id"])
    assert time.monotonic() - started < 30
    assert isinstance(got, ha.Unavailable) and "did not finish within" in str(got)
    child = int((world["tmp"] / "child.pid").read_text())
    for _ in range(50):                                     # what release.sh started was ended too
        if not _running(child):
            break
        time.sleep(0.1)
    assert not _running(child)
    _no_worktree_left(world)


def test_a_slot_left_by_a_killed_process_is_removed_first(world):
    root, host = world["root"], world["host"]
    _move_on(root)
    slot = ha._slot(VERSION, host["id"])
    slot.parent.mkdir(parents=True)
    _git(root, "worktree", "add", "-q", "--detach", str(slot), world["c1"])   # still registered
    (slot / "desktop" / "node_modules").symlink_to(root / "desktop" / "node_modules")
    stray = slot.parent / "package-1.0.0-0123456789abcdef"                     # an older target's
    (stray / "dist").mkdir(parents=True)
    (stray / "dist" / "half.tar.gz").write_text("half")
    got = _ask_twice(host["id"])
    assert not isinstance(got, Exception), got
    assert got[1]["id"] == host["id"]
    assert not stray.exists()
    _no_worktree_left(world)


def test_checkout_at_the_build_is_built_in_place(world):
    """Unchanged: a checkout still at the Host's build makes the package in itself."""
    got = _ask_twice(world["host"]["id"])
    assert not isinstance(got, Exception), got
    (run,) = _runs(world["log"])
    assert Path(run["root"]) == world["root"].resolve() and run["node_modules"] is None
    _no_worktree_left(world)


def _fake_tool(bin_dir: Path, name: str, log: Path, makes: str) -> None:
    """A stand-in *name* on PATH that records its argv and cwd and creates *makes* in its cwd."""
    bin_dir.mkdir(exist_ok=True)
    tool = bin_dir / name
    tool.write_text("#!/bin/bash\n"
                    f"printf '%s\\n' \"$(pwd) {name} $*\" >> {log}\n"
                    f"mkdir -p {makes}\n")
    tool.chmod(tool.stat().st_mode | stat.S_IEXEC)


@pytest.mark.parametrize("changed", ["both", "desktop", "backend"])
def test_changed_lockfiles_are_installed_fresh_in_the_worktree(world, monkeypatch, changed):
    root, host = world["root"], world["host"]
    if changed in ("both", "desktop"):
        (root / "desktop" / "package-lock.json").write_text('{"lockfileVersion": 3}\n')
    if changed in ("both", "backend"):
        (root / "backend" / "uv.lock").write_text("lock two\n")
    _move_on(root)                                   # the lockfile changed after the Host's build
    tools = world["tmp"] / "tools.log"
    for name, makes in (("npm", "node_modules/fresh"), ("uv", ".venv/bin")):
        _fake_tool(world["tmp"] / "bin", name, tools, makes)
    monkeypatch.setenv("PATH", str(world["tmp"] / "bin") + os.pathsep + os.environ["PATH"])
    got = _ask_twice(host["id"])
    assert not isinstance(got, Exception), got
    slot = ha._slot(VERSION, host["id"]).resolve()
    expect = ([f"{slot / 'desktop'} npm ci --no-audit --no-fund"] if changed != "backend" else []) + \
             ([f"{slot / 'backend'} uv sync --locked"] if changed != "desktop" else [])
    assert (tools.read_text().splitlines() if tools.exists() else []) == expect
    (run,) = _runs(world["log"])
    # installed where the lockfile changed, borrowed from the checkout where it did not
    assert run["node_modules"] == (None if changed != "backend" else str(root / "desktop" / "node_modules"))
    assert (run["path0"] == str(root / "backend" / ".venv" / "bin")) is (changed == "desktop")
    _no_worktree_left(world)


def test_temp_area_inside_the_checkout_is_refused(world, monkeypatch):
    monkeypatch.setenv("SWARM_DATA_DIR", str(world["root"] / "data"))
    _move_on(world["root"])
    with pytest.raises(ha.Unavailable) as got:
        asyncio.run(ha.package(VERSION, world["host"]["id"]))
    assert "inside the checkout" in str(got.value)
    assert ha.package_expires(VERSION, world["host"]["id"]) is False and _runs(world["log"]) == []
    assert not (world["root"] / "data").exists()


def test_the_checkouts_git_hooks_do_not_run(world):
    root = world["root"]
    ran = world["tmp"] / "hook-ran"
    hook = root / ".git" / "hooks" / "post-checkout"
    hook.write_text(f"#!/bin/bash\ntouch {ran}\n")
    hook.chmod(hook.stat().st_mode | stat.S_IEXEC)
    _move_on(root)
    got = _ask_twice(world["host"]["id"])
    assert not isinstance(got, Exception), got
    assert not ran.exists()
    _no_worktree_left(world)


def _group() -> subprocess.Popen:
    return subprocess.Popen(["bash", "-c", "sleep 60 & wait"], start_new_session=True)


def test_a_group_left_by_a_killed_process_is_ended_first(world):
    root, host = world["root"], world["host"]
    _move_on(root)
    slots = world["data"].joinpath(*ha.SLOTS_DIR)
    slots.mkdir(parents=True)
    left, other = _group(), _group()
    try:
        (slots / "package-1.0.0-0123456789abcdef.group").write_text(
            json.dumps({"pgid": left.pid, "started": ha._started(left.pid)}))
        # a recorded pid now held by another process (another start time): never ended
        (slots / "package-1.0.1-0123456789abcdef.group").write_text(
            json.dumps({"pgid": other.pid, "started": "Thu Jan  1 00:00:00 1970"}))
        got = _ask_twice(host["id"])
        assert not isinstance(got, Exception), got
        assert left.wait(timeout=10) != 0
        assert other.poll() is None
    finally:
        for proc in (left, other):
            if proc.poll() is None:
                os.killpg(proc.pid, 9)
                proc.wait(timeout=10)
    _no_worktree_left(world)


def test_this_process_exiting_ends_a_builds_running_command(tmp_path, monkeypatch):
    """A command a build runs (``_run``) is ended, with what it started, when this process
    exits (``_end_live``): the build thread then returns at once instead of holding the exit."""
    monkeypatch.setattr(ha, "_EXITING", [False])            # this test's own exit flag
    out: dict = {}
    worker = threading.Thread(target=lambda: out.setdefault("why", ha._run(
        ["bash", "-c", "sleep 60 & wait"], tmp_path, dict(os.environ), "the command")))
    worker.start()
    for _ in range(200):
        if ha._LIVE:
            break
        time.sleep(0.05)
    (proc,) = list(ha._LIVE)
    ha._end_live()
    worker.join(timeout=15)
    assert not worker.is_alive() and "the command failed" in out["why"]
    assert not _group_running(proc.pid) and not ha._LIVE
    assert ha._EXITING == [True]                             # nothing is let go after it


_CHILD = r"""
import asyncio, json, os, sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
from core import build_identity as bi
from hive import host_artifacts as ha
from hive import provisioner as prov
root, host, version = Path(sys.argv[2]), json.loads(sys.argv[3]), sys.argv[4]
bi.source_root = lambda: root
bi._CACHE[:] = [True, host]
prov._local_package_dirs = lambda: [root / "dist"]

async def main():
    try:
        await ha.package(version, host["id"])
    except ha.Building:
        pass
    hanging = Path(os.environ["FAKE_RELEASE_CHILD"])
    for _ in range(600):                          # release.sh is in its hang, its child started
        if ha._LIVE and hanging.is_file() and hanging.read_text().strip():
            break
        await asyncio.sleep(0.05)
    print(next(iter(ha._LIVE)).pid, flush=True)   # the Host stops here, its build mid-way
    if sys.argv[5:] == ["kill"]:
        os.kill(os.getpid(), 9)                   # killed: no exit hook runs

asyncio.run(main())
"""


def test_a_host_exiting_mid_build_ends_the_build_at_once(world, monkeypatch):
    """A Host whose loop stops while a build runs exits at once (nothing waits for the build's
    thread), the build's whole process group is ended, and the next build removes the slot it
    left."""
    root, host = world["root"], world["host"]
    backend = Path(__file__).resolve().parents[1]
    _move_on(root)
    monkeypatch.setenv("FAKE_RELEASE_MODE", "hang")
    started = time.monotonic()
    out = subprocess.run([sys.executable, "-c", _CHILD, str(backend), str(root), json.dumps(host), VERSION, "exit"],
                         capture_output=True, text=True, timeout=90, cwd=str(backend), env=dict(os.environ))
    assert out.returncode == 0, out.stderr[-3000:]
    assert time.monotonic() - started < 45
    pgid = int(out.stdout.split()[-1])
    assert not _group_running(pgid)
    assert not _running(int((world["tmp"] / "child.pid").read_text()))
    monkeypatch.setenv("FAKE_RELEASE_MODE", "ok")
    got = _ask_twice(host["id"])
    assert not isinstance(got, Exception), got
    _no_worktree_left(world)


@pytest.mark.parametrize("where", ["in the checkout", "in a worktree"])
def test_a_killed_host_leaves_nothing_running_after_the_next_build(world, monkeypatch, where):
    """A Host killed mid-build (no exit hook runs) leaves its build's group running; the next
    build ends it (its recorded leader unchanged) and removes the slot it left."""
    root, host = world["root"], world["host"]
    backend = Path(__file__).resolve().parents[1]
    if where == "in a worktree":
        _move_on(root)
    monkeypatch.setenv("FAKE_RELEASE_MODE", "hang")
    out = subprocess.run([sys.executable, "-c", _CHILD, str(backend), str(root), json.dumps(host), VERSION, "kill"],
                         capture_output=True, text=True, timeout=90, cwd=str(backend), env=dict(os.environ))
    assert out.returncode == -9, out.stderr[-3000:]
    pgid = int(out.stdout.split()[-1])
    try:
        assert _group_running(pgid)                                   # left running by the killed Host
        monkeypatch.setenv("FAKE_RELEASE_MODE", "ok")
        (world["tmp"] / "child.pid").unlink()
        got = _ask_twice(host["id"])
        assert not isinstance(got, Exception), got
        for _ in range(50):
            if not _group_running(pgid):
                break
            time.sleep(0.1)
        assert not _group_running(pgid)
    finally:
        if _group_running(pgid):
            os.killpg(pgid, 9)
    _no_worktree_left(world)


@pytest.mark.parametrize("held", ["the group cannot be recorded", "this process is exiting"])
def test_a_command_is_never_let_go_untracked_or_unrecorded(tmp_path, monkeypatch, held):
    """A build command starts held: when its group cannot be recorded, or this process has
    begun to exit, it is never let go (it does not run at all)."""
    marker = tmp_path / "ran"
    record = tmp_path / "slots" / "package-9.9.9-0123456789abcdef.group"
    if held == "the group cannot be recorded":
        pass                                         # its directory does not exist: the write fails
    else:
        record.parent.mkdir()
        monkeypatch.setattr(ha, "_EXITING", [True])
    why = ha._run(["touch", str(marker)], tmp_path, dict(os.environ), "the command", record)
    assert why is not None and "the command was not started" in why
    assert ("could not be recorded" in why) is (held == "the group cannot be recorded")
    time.sleep(0.5)
    assert not marker.exists() and not ha._LIVE and not record.exists()


def test_a_recorded_command_runs_once_let_go(tmp_path):
    marker = tmp_path / "ran"
    record = tmp_path / "package-9.9.9-0123456789abcdef.group"
    assert ha._run(["touch", str(marker)], tmp_path, dict(os.environ), "the command", record) is None
    assert marker.exists() and not record.exists()                       # its record goes when it ends
