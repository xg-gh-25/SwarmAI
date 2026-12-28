"""A Hive's scratch outside any order (core/hive_workspace ``clear_scratch``, the reclaim
route in routers/hive_brains, the SSH carrier's disk words in core/carriers/ssh and the
health look's measure in hive/ssh_provisioner).

On an SSH machine Hive a finished run's session left 5.1 GB of cargo targets in the
container's own /tmp (``mkdir -p /tmp/rc842``), another a 4.1 GB ``.cargo-target-r2`` in
the run worktree root next to the run dirs: no order's release reaches either, and the
disk look counted neither as the Hive's, so the machine stopped taking tasks and SwarmAI
offered to clear nothing.

Real work orders (test_hive_work_root's hidden Hive, its roots switched under a base of
its own), a folder standing in for the container's /tmp. One question per test:
- does the release of the last open order clear the /tmp stand-in and the unowned entries
  of both roots, and the release of an earlier one (another still open) remove nothing,
  the roots' markers, the order dirs, the run dirs and what a process holds kept?
- does the sweep with no open order clear the same, a link in /tmp removed as a link and
  what it names kept, and nothing outside the Hive's places touched?
- is it a no-op on Elastic Workers, on a carrier it does not know, off a Hive, outside the
  daemon (no session router) and while a session has a turn open; does an open order stop
  the sweep's clear; does an unreadable /proc keep /tmp; is a root without SwarmAI's marker
  left alone; is a git checkout in a root (the person's home) never removed?
- does the reclaim route clear it first and say so, and do the Host's words count it?
- does the health look count the container's writable layer and both roots as the Hive's?
"""
from __future__ import annotations

import asyncio
import os
import shutil
import subprocess
import time
from pathlib import Path

import pytest

from core import hive_workspace as hw, worktree_base as wb
from tests.test_hive_work_root import _switch, hidden  # noqa: F401 — the fixture
from tests.test_hive_workspace import W1, W2, _repo, _ship, world  # noqa: F401 — the fixture

OLD = time.time() - 2 * 86400


def _scratch_settled(timeout: float) -> bool:
    """Wait for the clear ``clear_scratch_soon`` started last; whether it ended."""
    from concurrent.futures import TimeoutError as FutureTimeout
    fut = hw._SCRATCH_LAST
    if fut is None:
        return True
    try:
        fut.result(timeout)
    except FutureTimeout:
        return False
    return True


def _old(*paths: Path) -> None:
    for p in paths:
        os.utime(p, (OLD, OLD), follow_symlinks=False)


class _Router:
    """The daemon's session router as clear_scratch asks it: its units, whether each has a
    turn open, and whether one has background work running."""
    def __init__(self, busy: bool = False, background: bool = False):
        self.busy, self.background = busy, background

    def list_units(self):
        return [type("U", (), {"session_id": "s-1", "has_background_work": self.background})()]

    def is_busy(self, sid):
        return self.busy


@pytest.fixture
def scratch(hidden, monkeypatch):  # noqa: F811 — the imported fixture
    """The hidden Hive with both roots switched, a /tmp stand-in, and in each place what a
    task left (old) next to what must stay."""
    from core import session_registry
    monkeypatch.setattr(session_registry, "session_router", _Router())
    hive = _switch(hidden)
    wroot = hidden["base"] / wb.RUN_DIR
    assert (wroot / wb.ROOT_MARKER).is_file() and (hive / wb.ROOT_MARKER).is_file()
    tmp = hidden["tmp"] / "container-tmp"
    tmp.mkdir()
    monkeypatch.setenv(hw.CONTAINER_TMP_ENV, str(tmp))
    outside = hidden["tmp"] / "the-persons"
    outside.mkdir()
    (outside / "notes").write_text("the person's")
    (tmp / "rc842" / "target" / "debug").mkdir(parents=True)
    (tmp / "rc842" / "target" / "debug" / "app").write_bytes(b"x" * 4096)
    (tmp / "loose.log").write_text("x")
    (tmp / "to-home").symlink_to(outside, target_is_directory=True)
    (tmp / "held.txt").write_text("open")
    (tmp / "fresh").mkdir()                                   # changed just now: kept
    cli = [tmp / f"claude-{os.geteuid()}", tmp / "cc-socks", tmp / "node-compile-cache"]
    for d in cli:                                             # the session CLI's own
        d.mkdir()
    (wroot / ".cargo-target-r2" / "debug").mkdir(parents=True)
    (wroot / "stray").mkdir()
    (wroot / "run_abc123" / "lib").mkdir(parents=True)        # a run's: its own lifecycle
    (wroot / ".quarantine").mkdir()
    (wroot / "fix-x" / ".git").mkdir(parents=True)            # a checkout: never removed
    (hive / ".cargo-target-x").mkdir()
    (hive / "notes.txt").write_text("x")
    (hive / "clone" / "sub" / ".git").mkdir(parents=True)
    (wroot / "fresh-build").mkdir()                           # changed just now: kept
    (wroot / ".cargo-target-live" / "debug").mkdir(parents=True)  # a build writes deep inside: kept
    (wroot / ".cargo-target-live" / "debug" / "app.o").write_bytes(b"o")
    root_user = os.geteuid() == 0                             # root reads a chmod 0 folder
    if not root_user:
        (hive / "locked" / "inner" / "deep").mkdir(parents=True)  # partly cannot be looked into: kept whole
        (hive / "locked" / "readable.txt").write_text("x")
    left = [tmp / "rc842", tmp / "loose.log", tmp / "to-home", wroot / ".cargo-target-r2",
            wroot / "stray", hive / ".cargo-target-x", hive / "notes.txt"]
    kept = [tmp / "fresh", tmp / "held.txt", *cli, wroot / wb.ROOT_MARKER, wroot / "fresh-build", wroot / "run_abc123",
            wroot / ".quarantine", wroot / "fix-x" / ".git", hive / wb.ROOT_MARKER,
            hive / "clone" / "sub" / ".git", outside / "notes", wroot / ".cargo-target-live" / "debug" / "app.o",
            *([] if root_user else [hive / "locked" / "readable.txt"])]
    _old(*left, tmp / "held.txt", *cli, wroot / "run_abc123", wroot / ".quarantine", wroot / "fix-x",
         hive / "clone", wroot / wb.ROOT_MARKER, hive / wb.ROOT_MARKER, wroot / ".cargo-target-live",
         wroot / ".cargo-target-live" / "debug",
         wroot / ".cargo-target-r2" / "debug", wroot / "fix-x" / ".git", hive / "clone" / "sub" / ".git",
         hive / "clone" / "sub")
    _old(wroot / ".cargo-target-r2", wroot / "fix-x", hive / "clone")
    if not root_user:
        _old(hive / "locked" / "inner" / "deep", hive / "locked" / "inner", hive / "locked" / "readable.txt",
             hive / "locked")
        (hive / "locked" / "inner").chmod(0)
    held = open(tmp / "held.txt", encoding="utf-8")           # a live process holds it
    if not os.path.isdir("/proc/self/fd"):
        # no /proc (macOS, a developer's machine): what /proc would show is that this test
        # holds held.txt open; the product keeps all of /tmp without /proc (its own test)
        monkeypatch.setattr(hw, "_pids", lambda: ["1"])
        monkeypatch.setattr(hw, "_held_names",
                            lambda top: (({"held.txt"} if top == tmp else set()) if hw._pids() else None))
    try:
        yield {**hidden, "hive": hive, "wroot": wroot, "ctmp": tmp, "left": left, "kept": kept}
    finally:
        held.close()
        if (hive / "locked" / "inner").exists():
            (hive / "locked" / "inner").chmod(0o700)


@pytest.fixture(autouse=True)
def _settled():
    """A clear a release left running ends inside its own test."""
    yield
    assert _scratch_settled(30)


def _there(paths) -> list[str]:
    return [str(p) for p in paths if os.path.lexists(p)]


def test_the_last_release_clears_the_scratch_and_an_earlier_one_nothing(scratch):
    ws = scratch["ws"]
    sha = _ship(scratch)
    for w in (W1, W2):
        hw.prepare(ws, w, [_repo(sha)])
    assert hw.release(ws, W1, lambda sid: False) and _scratch_settled(30)
    assert _there(scratch["left"]) == [str(p) for p in scratch["left"]], "W2 is still open"
    assert (scratch["hive"] / W2 / "repos" / "lib" / ".git").is_dir()
    assert hw.release(ws, W2, lambda sid: False)
    assert _scratch_settled(30)
    assert _there(scratch["left"]) == []
    assert _there(scratch["kept"]) == [str(p) for p in scratch["kept"]]


def test_the_release_does_not_wait_for_the_clear(scratch, monkeypatch):
    """The Host's release request returns once the order is gone: the clear runs on a
    worker of its own, never the pool other requests share."""
    import threading
    ws = scratch["ws"]
    hw.prepare(ws, W1, [_repo(_ship(scratch))])
    go, names = threading.Event(), []
    real = hw.clear_scratch

    def slow(now=None):
        names.append(threading.current_thread().name)
        assert go.wait(30)
        return real(now)
    monkeypatch.setattr(hw, "clear_scratch", slow)
    assert hw.release(ws, W1, lambda sid: False)              # returned while the clear waits
    assert not _scratch_settled(0.2) and _there(scratch["left"]) == [str(p) for p in scratch["left"]]
    go.set()
    assert _scratch_settled(30) and _there(scratch["left"]) == []
    assert names and names[0].startswith("hive-scratch"), names


def test_the_sweep_with_no_open_order_clears_and_touches_nothing_outside(scratch, monkeypatch):
    ws = scratch["ws"]
    orphan = scratch["hive"] / ("so_" + "e" * 12)                # an order dir: the sweep's own rule
    orphan.mkdir()
    assert hw.sweep(ws, lambda sid: False) == 0
    assert _there(scratch["left"]) == []
    assert _there(scratch["kept"]) == [str(p) for p in scratch["kept"]] and orphan.is_dir()
    # the link in /tmp went as a link: what it named is the person's and stays
    assert (scratch["tmp"] / "the-persons" / "notes").read_text() == "the person's"


@pytest.mark.parametrize("why", ["elastic", "unknown_carrier", "not_a_hive", "no_router", "session_active",
                                 "background_work", "order_open"])
def test_nothing_is_cleared_where_the_scratch_is_not_the_hives_alone(scratch, monkeypatch, why):
    from core import session_registry
    if why == "elastic":
        monkeypatch.setenv("SWARMAI_CARRIER", "agentcore")
    elif why == "unknown_carrier":
        monkeypatch.setenv("SWARMAI_CARRIER", "some-future-carrier")
    elif why == "not_a_hive":
        monkeypatch.delenv("SWARMAI_MODE")
    elif why == "no_router":                                  # a job run outside the daemon
        monkeypatch.setattr(session_registry, "session_router", None)
    elif why == "session_active":
        monkeypatch.setattr(session_registry, "session_router", _Router(busy=True))
    elif why == "background_work":                            # a command left running between turns
        monkeypatch.setattr(session_registry, "session_router", _Router(background=True))
    else:
        hw.prepare(scratch["ws"], W1, [_repo(_ship(scratch))])
    assert hw.sweep(scratch["ws"], lambda sid: False) == 0
    got = hw.clear_scratch()
    assert got["cleared"] is False and got["removed"] == 0
    assert _there(scratch["left"]) == [str(p) for p in scratch["left"]]
    if why == "background_work":
        assert "background work" in got["why"]


def test_a_tree_too_large_to_walk_counts_as_in_use(scratch, monkeypatch):
    big = scratch["wroot"] / ".venv-old"
    big.mkdir()
    for i in range(5):
        (big / f"f{i}").write_text("x")
    _old(big, *big.iterdir())
    monkeypatch.setattr(hw, "WALK_MAX_ENTRIES", 2)
    hw.clear_scratch()
    assert big.is_dir() and not os.path.lexists(scratch["wroot"] / "stray")
    monkeypatch.setattr(hw, "WALK_MAX_ENTRIES", 200_000)
    monkeypatch.setattr(hw, "WALK_MAX_S", -1.0)                 # out of time at once
    hw.clear_scratch()
    assert big.is_dir()
    monkeypatch.setattr(hw, "WALK_MAX_S", 10.0)
    hw.clear_scratch()
    assert not big.exists()


def test_an_order_being_prepared_and_a_clear_wait_for_each_other(scratch, monkeypatch):
    """The Host may send its next order the moment a release returns, while the clear that
    release started still runs: the order waits for it, and no clear starts under one."""
    import threading
    ws = scratch["ws"]
    sha = _ship(scratch)
    go, removing = threading.Event(), threading.Event()
    real = hw._drop

    def slow(p):
        removing.set()
        assert go.wait(30)
        return real(p)
    monkeypatch.setattr(hw, "_drop", slow)
    clear = threading.Thread(target=hw.clear_scratch)
    clear.start()
    assert removing.wait(30)
    made = threading.Thread(target=hw.prepare, args=(ws, W1, [_repo(sha)]))
    made.start()
    made.join(0.5)
    assert made.is_alive() and hw.load(ws, W1) is None, "the order waits for the clear"
    go.set()
    clear.join(30)
    made.join(60)
    assert not made.is_alive() and hw.load(ws, W1) is not None
    hw.release(ws, W1, lambda sid: False)
    assert _scratch_settled(30)
    # and a clear while an order is being prepared removes nothing
    monkeypatch.setattr(hw, "_drop", real)
    (scratch["wroot"] / "stray2").mkdir()
    _old(scratch["wroot"] / "stray2")
    monkeypatch.setattr(hw, "_PREPARING", 1)
    assert hw.clear_scratch()["why"] == "an order is open" and (scratch["wroot"] / "stray2").is_dir()


def test_a_turn_that_started_during_the_walk_stops_the_removal(scratch, monkeypatch):
    answers = iter([False, True])
    monkeypatch.setattr(hw, "_sessions_active", lambda: next(answers))
    got = hw.clear_scratch()
    assert got["removed"] == 0 and _there(scratch["left"]) == [str(p) for p in scratch["left"]]


def test_releases_in_a_row_queue_one_clear(scratch, monkeypatch):
    import threading
    go = threading.Event()
    monkeypatch.setattr(hw, "_clear_quietly", lambda now=None: go.wait(30))
    first = hw.clear_scratch_soon()               # runs, and waits
    for _ in range(50):
        if first.running():
            break
        time.sleep(0.02)
    second = hw.clear_scratch_soon()              # queued
    assert hw.clear_scratch_soon() is second and second is not first
    go.set()
    assert _scratch_settled(30) and first.done()


def test_with_proc_unreadable_tmp_stays_and_the_roots_are_cleared(scratch, monkeypatch):
    monkeypatch.setattr(hw, "_pids", lambda: [])
    hw.clear_scratch()
    tmp_left = [p for p in scratch["left"] if p.parent == scratch["ctmp"]]
    assert _there(tmp_left) == [str(p) for p in tmp_left]
    assert _there([p for p in scratch["left"] if p not in tmp_left]) == []


def test_a_root_swarmai_did_not_make_is_left_alone(scratch, monkeypatch):
    other = scratch["tmp"] / "elsewhere"
    (other / "stray").mkdir(parents=True)
    _old(other / "stray")
    monkeypatch.setenv("SWARM_WORKTREE_ROOT", str(other))      # no marker, not the data dir's
    hw.clear_scratch()
    assert (other / "stray").is_dir()
    (other / wb.ROOT_MARKER).touch()
    hw.clear_scratch()
    assert not (other / "stray").exists()


def test_the_reclaim_route_clears_the_scratch_first_and_says_so(scratch, monkeypatch):
    from core import build_workspace
    from routers import hive_brains
    monkeypatch.setattr(hive_brains, "_workspace", lambda: scratch["ws"])
    import threading
    seen: list[list[str]] = []
    threads: list[str] = []
    real, clear = build_workspace.reclaim, hw.clear_scratch
    monkeypatch.setattr(build_workspace, "reclaim", lambda gb: (seen.append(_there(scratch["left"])), real(gb))[1])
    monkeypatch.setattr(hw, "clear_scratch", lambda now=None: (threads.append(threading.current_thread().name),
                                                               clear(now))[1])
    got = asyncio.run(hive_brains.reclaim())
    assert seen == [[]], "the providers ran after the clear"
    # on the reclaim's own worker, never the pool other requests share
    assert len(threads) == 1 and threads[0].startswith("build-reclaim"), threads
    assert got["scratch"]["cleared"] is True and got["scratch"]["removed"] == len(scratch["left"])


# ── the Host: what the disk look counts, and its words ──────────────────────────────────

def test_the_disk_parse_counts_the_layer_and_both_roots_as_the_hives():
    from hive import ssh_provisioner as sp
    text = "\n".join(["home_free_gb=3", "docker_free_gb=3", "used_gb=85", "hive_dir_gb=2",
                      "hive_images_gb=2", "docker_df=Images=2GB;BuildCache=0B;", "same_disk=yes",
                      "layer_size=5.87GB", f"hive_work_kb={1 * 1048576}", f"worktrees_kb={7 * 1048576}",
                      f"ctmp_kb={5 * 1048576}", f"hive_work_stray_kb={0}", f"worktrees_stray_kb={4 * 1048576}"])
    u = sp.parse_health(text)["usage"]
    assert u["hive_gb"] == 18 and u["scratch_gb"] == 9.0, u    # 2 + 2 + 5.87 + 8; /tmp + strays
    assert u["other_gb"] == 85 - 2 - 8 - 2 - 6, u                # the layer is on the same disk
    from core.carriers import ssh
    words = ssh.usage_words({"usage": u})
    assert "the Hive takes 18 GB" in words and "9.0 GB of the Hive's part is scratch" in words
    assert "SwarmAI clears as soon as the Hive holds no task" in words
    assert "9.0 GB" in ssh.usage_words({"usage": u}, "zh")
    assert "scratch" not in ssh.usage_words({"usage": {**u, "scratch_gb": 0.4}})


@pytest.mark.skipif(any(shutil.which(c) is None for c in ("bash", "df", "timeout")),
                    reason="needs bash, df and timeout (coreutils), as on a Hive machine")
def test_the_health_look_measures_the_layer_and_the_roots(tmp_path):
    from hive import ssh_provisioner as sp
    bin_ = tmp_path / "bin"
    bin_.mkdir()
    (bin_ / "docker").write_text(
        "#!/usr/bin/env bash\n"
        f"case \"$1\" in info) echo '{tmp_path}';; inspect) echo 'running false 0 2026-12-14T02:30:01Z';; "
        "ps) printf 'other 9GB (virtual 9GB)\\nswarmai-hive 5.87GB (virtual 7.2GB)\\n';; "
        f"exec) shift 2; a=(\"${{@/#\\/tmp/{tmp_path}/ctmp}}\"); \"${{a[@]}}\";; "
        "system) printf 'Images=0B\\nBuildCache=0B\\n';; esac\n")
    (bin_ / "docker").chmod(0o755)
    data = tmp_path / ".swarmai-hive" / "data"
    data.mkdir(parents=True)
    base = tmp_path / "SwarmAI"

    def blob(d: Path, kb: int) -> None:
        d.mkdir(parents=True)
        (d / "blob").write_bytes(os.urandom(kb * 1024))
    blob(tmp_path / "ctmp" / "rc842", 3072)                       # the container's /tmp
    blob(tmp_path / "ctmp" / "claude-1000", 4096)                 # the CLI's own: kept, not scratch
    for sub in (wb.HIVE_DIR, wb.RUN_DIR):
        (base / sub).mkdir(parents=True)
        (base / sub / wb.ROOT_MARKER).touch()
    blob(base / wb.HIVE_DIR / ".cargo-target", 2048)              # stray
    blob(base / wb.HIVE_DIR / ("so_" + "a" * 12), 1024)           # an order's: not scratch
    blob(base / wb.RUN_DIR / ".cargo-target-r2", 3072)            # stray
    blob(base / wb.RUN_DIR / "run_abc", 1024)                     # a run's: not scratch
    blob(base / wb.RUN_DIR / "fix-x" / ".git", 1024)              # a checkout: not scratch
    (data / "hive-work-base").write_text(f"{base}\n")
    (data / "worktree-base").write_text(f"{base}\n")
    env = {"PATH": f"{bin_}{os.pathsep}{os.environ['PATH']}", "HOME": str(tmp_path)}

    def look() -> dict:
        out = subprocess.run(["bash", "-c", sp.HEALTH_SH, "bash", str(sp.LOOP_WINDOW_S), "100000000"],
                             env=env, capture_output=True, timeout=30, text=True)
        assert out.returncode == 0, out.stderr
        return sp._parse_kv(out.stdout)
    kv = look()
    assert kv["layer_size"] == "5.87GB" and 3072 <= int(kv["ctmp_kb"]) < 4096, kv
    assert int(kv["hive_work_kb"]) >= 3072 and int(kv["worktrees_kb"]) >= 5120, kv
    # changed in the last SCRATCH_MIN_AGE_S: not scratch yet, as the clear judges it
    assert f"- {hw.SCRATCH_MIN_AGE_S} ))" in sp.HEALTH_SH
    assert kv["hive_work_stray_kb"] == "0" and kv["worktrees_stray_kb"] == "0", kv
    old = time.time() - 3600
    for d in (base / wb.HIVE_DIR, base / wb.RUN_DIR):
        for q in d.rglob("*"):
            os.utime(q, (old, old), follow_symlinks=False)
    kv = look()
    assert 2048 <= int(kv["hive_work_stray_kb"]) < 3072 and 3072 <= int(kv["worktrees_stray_kb"]) < 4096, kv
    # a stray changed deep inside its tree stays; one find cannot look through counts as in use
    blob(base / wb.RUN_DIR / ".cargo-target-live" / "debug", 1024)
    os.utime(base / wb.RUN_DIR / ".cargo-target-live", (old, old))
    assert 3072 <= int(look()["worktrees_stray_kb"]) < 4096
    if os.geteuid() != 0:                                         # root reads a chmod 0 folder
        locked = base / wb.RUN_DIR / "locked"
        blob(locked, 4096)
        (locked / "inner").mkdir()
        for q in (locked / "blob", locked / "inner", locked):
            os.utime(q, (old, old))
        (locked / "inner").chmod(0)
        try:
            assert 3072 <= int(look()["worktrees_stray_kb"]) < 4096
        finally:
            (locked / "inner").chmod(0o700)
    # a root on another disk than the home's is not the home disk's: not counted
    (bin_ / "df").write_text(
        "#!/usr/bin/env bash\n"
        f"case \"${{@: -1}}\" in {base}*) d=/dev/other;; *) d=/dev/home;; esac\n"
        "printf 'Filesystem 1024-blocks Used Available Capacity Mounted on\\n%s 1000000 500000 100 50%% /\\n' \"$d\"\n")
    (bin_ / "df").chmod(0o755)
    kv = look()
    assert "used_gb" in kv and "worktrees_kb" not in kv and "hive_work_kb" not in kv, kv
    # df names no device (its free space still reads): no disk is known the same, so no
    # root is counted
    (bin_ / "df").write_text(
        "#!/usr/bin/env bash\n"
        "[ \"$1\" = -P ] && exit 1\n"
        "printf 'Filesystem 1024-blocks Used Available Capacity Mounted on\\n/dev/home 1000000 500000 100 50%% /\\n'\n")
    kv = look()
    assert "used_gb" in kv and "worktrees_kb" not in kv and "hive_work_kb" not in kv, kv
    (bin_ / "df").unlink()
    # a pointer naming a folder without SwarmAI's marker is not counted
    (base / wb.RUN_DIR / wb.ROOT_MARKER).unlink()
    kv = look()
    assert "worktrees_kb" not in kv and "worktrees_stray_kb" not in kv
