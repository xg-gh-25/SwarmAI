"""Where a Feature Map sandbox lives when another user runs its processes
(core/feature_map/sandbox.py ``Sandbox.__enter__``, core/feature_map/replay_user.py
``sandbox_parent``).

The replay user must pass through every folder above the sandbox. The caller's TMPDIR may be
private: on a Hive a task's TMPDIR is a 0700 folder inside the Hive user's home, which the
replay user has no way into by design, so a sandbox made there leaves every walk not_run (the
replay user cannot even open its spawn file). Questions: with a replay user, is the sandbox
made in the system's shared temporary folder, never under a private TMPDIR, with every folder
above it passable by others; without one, does it stay under TMPDIR; which folders count as
the shared temporary folder; is a machine without one refused before the runtime is fetched;
does the probe check that the replay user can pass through it; and, on a machine with a real
replay user and sudo, does a process of that user start in a sandbox while TMPDIR is private?
"""
from __future__ import annotations

import os
import pwd
import shutil
import stat
import subprocess
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace

import pytest

from core.feature_map import files, replay as replay_mod, replay_user
from core.feature_map.replay import Selection, replay
from core.feature_map.sandbox import Sandbox
from tests.feature_map_fixtures import make_repo, no_namespace
from tests.test_feature_map_replay_user import TARGET, WALKS, _fake_sudo, _user

pytestmark = pytest.mark.skipif(not sys.platform.startswith("linux"),
                                reason="the replay user exists on Linux")


@pytest.fixture(autouse=True)
def _no_namespace(monkeypatch):
    no_namespace(monkeypatch)


@pytest.fixture
def private_tmpdir(tmp_path, monkeypatch) -> Path:
    """TMPDIR set to a mode 0700 folder (a Hive task's own), tempfile's cache cleared."""
    private = tmp_path / "private-tmp"
    private.mkdir(mode=0o700)
    private.chmod(0o700)
    monkeypatch.setenv("TMPDIR", str(private))
    monkeypatch.setattr(tempfile, "tempdir", None)
    return private.resolve()


@pytest.fixture
def fresh(monkeypatch, tmp_path):
    monkeypatch.setenv("SWARM_DATA_DIR", str(tmp_path / "appdata"))
    monkeypatch.delenv("SWARMAI_MODE", raising=False)
    monkeypatch.setattr(replay_user, "_current", None)
    monkeypatch.setattr(replay_user, "_lock_fd", None)
    monkeypatch.setattr(replay_user, "network_rule_loaded", lambda: True)


def _passable_by_others(folder: Path) -> list[str]:
    """The folders above *folder* that a user who is neither their owner nor in their group
    cannot pass through (no execute bit for others)."""
    return [str(p) for p in Path(folder).parents if not os.stat(p).st_mode & stat.S_IXOTH]


def _repo(tmp_path: Path) -> Path:
    return make_repo(tmp_path / "r", specs={}, target=TARGET, features=WALKS)


def test_with_a_replay_user_the_sandbox_is_outside_a_private_tmpdir(tmp_path, private_tmpdir, monkeypatch):
    # the machine's own temporary folders (the suite points them elsewhere): every folder
    # above the sandbox must be passable, which a folder under this test's TMPDIR is not.
    # Nothing is swept here (only resolve sweeps); the sandbox is removed on close.
    monkeypatch.delenv(replay_user.SANDBOX_PARENT_ENV, raising=False)
    fake, _log = _fake_sudo(tmp_path)
    sb = Sandbox(_repo(tmp_path), user=_user(tmp_path, fake))
    monkeypatch.setattr(sb.user.__class__, "grant", lambda self, folder: None)
    monkeypatch.setattr(sb.user.__class__, "kill_all", lambda self: 0)
    with sb:
        assert not sb.dir.is_relative_to(private_tmpdir), sb.dir
        assert _passable_by_others(sb.dir) == [], "the replay user cannot reach the sandbox"
        assert sb.dir.parent == replay_user.sandbox_parent().resolve()
        assert stat.S_IMODE(os.stat(sb.dir).st_mode) == 0o700     # only the ACL lets it in
        assert sb.dir.name.startswith(replay_user.SANDBOX_PREFIX)  # what the sweep may take
        made = sb.dir
    assert not made.exists()


def test_without_a_replay_user_the_sandbox_stays_under_tmpdir(tmp_path, private_tmpdir):
    with Sandbox(_repo(tmp_path)) as sb:
        assert sb.dir.parent == private_tmpdir
        assert not sb.dir.name.startswith(replay_user.SANDBOX_PREFIX)  # never swept


def test_sandbox_parent_is_a_sticky_folder_every_user_may_use(tmp_path, monkeypatch):
    # on disk first: /tmp is often a tmpfs in memory, and a sandbox holds a checkout copy
    # with freshly installed dependencies
    assert replay_user.SYSTEM_TMP_DIRS == ("/var/tmp", "/tmp")
    monkeypatch.delenv(replay_user.SANDBOX_PARENT_ENV, raising=False)
    real = tmp_path / "real-tmp"
    real.mkdir()
    real.chmod(0o1777)
    link = tmp_path / "link-tmp"
    link.symlink_to(real)
    private = tmp_path / "private"
    private.mkdir()
    private.chmod(0o700)
    open_no_sticky = tmp_path / "open"
    open_no_sticky.mkdir()
    open_no_sticky.chmod(0o777)
    unreadable = tmp_path / "hardened"     # sticky, others may write and pass, not list
    unreadable.mkdir()
    unreadable.chmod(0o1733)
    missing = tmp_path / "missing"
    monkeypatch.setattr(replay_user, "SYSTEM_TMP_DIRS",
                        (str(missing), str(link), str(private), str(open_no_sticky), str(unreadable),
                         str(real)))
    assert replay_user.sandbox_parent() == real
    monkeypatch.setattr(replay_user, "SYSTEM_TMP_DIRS",
                        (str(missing), str(link), str(private), str(open_no_sticky), str(unreadable)))
    assert replay_user.sandbox_parent() is None
    # TMPDIR never decides it
    monkeypatch.setenv("TMPDIR", str(real))
    assert replay_user.sandbox_parent() is None
    # the suite's own folder, checked the same way; set but empty: none
    monkeypatch.setenv(replay_user.SANDBOX_PARENT_ENV, str(real))
    assert replay_user.sandbox_parent() == real
    monkeypatch.setenv(replay_user.SANDBOX_PARENT_ENV, str(private))
    assert replay_user.sandbox_parent() is None
    monkeypatch.setenv(replay_user.SANDBOX_PARENT_ENV, "")
    monkeypatch.setattr(replay_user, "SYSTEM_TMP_DIRS", (str(real),))
    assert replay_user.sandbox_parent() is None


TITLE_SPEC = """\
import { test, expect } from '@playwright/test';
test('title', async ({ page }) => { await page.goto('/'); });
"""


def test_no_usable_system_temp_folder_is_not_run_before_the_runtime(tmp_path, fresh, monkeypatch):
    fake, log = _fake_sudo(tmp_path)
    me = pwd.getpwuid(os.getuid())
    monkeypatch.setattr(replay_user, "needs_replay_user", lambda: True)
    monkeypatch.setattr(replay_user, "REPLAY_USER", me.pw_name)
    monkeypatch.setattr(replay_user, "_find_sudo", lambda: str(fake))
    monkeypatch.setattr(replay_user, "sandbox_parent", lambda: None)

    def no_runtime(*_a, **_k):
        raise AssertionError("the runtime was fetched on a machine that cannot replay")
    monkeypatch.setattr(replay_mod, "ensure", no_runtime)
    with pytest.raises(replay_user.Unavailable) as why:
        replay_user.precheck()
    assert "temporary folder" in why.value.reason
    root = make_repo(tmp_path / "r", specs={"title.spec.ts": TITLE_SPEC},
                     features="schema: 1\nfeatures:\n"
                              "  - {id: title-a1, title: Title shows, target: web, spec: specs/title.spec.ts}\n")
    fmap = files.load_folder(root / ".swarmai/features")
    results, sbdir = replay(fmap, root, Selection(list(fmap.features)))
    assert sbdir is None
    assert [(r["result"], r["reason"]) for r in results] == [("not_run", "runtime unavailable")]
    assert "temporary folder" in results[0]["error"]
    assert not log.exists(), "sudo ran on a machine that cannot replay"
    # a Sandbox used on its own refuses too, before it makes anything
    with pytest.raises(replay_user.Unavailable):
        Sandbox(root, user=_user(tmp_path, fake)).__enter__()


def _resolvable(tmp_path, monkeypatch) -> replay_user.ReplayUser:
    """A replay user resolve() accepts: this same user through the fake sudo, the probe passed."""
    fake, _log = _fake_sudo(tmp_path)
    user = _user(tmp_path, fake)
    monkeypatch.setattr(replay_user, "needs_replay_user", lambda: True)
    monkeypatch.setattr(replay_user.ReplayUser, "kill_all", lambda self: 0)
    monkeypatch.setattr(replay_user, "REPLAY_USER", user.name)
    monkeypatch.setattr(replay_user.pwd, "getpwnam", lambda name: SimpleNamespace(
        pw_uid=user.uid, pw_dir=str(user.home)))
    monkeypatch.setattr(replay_user, "_find_sudo", lambda: str(fake))
    monkeypatch.setattr(replay_user.ReplayUser, "probe", lambda self, paths=(): [])
    return user


def test_the_first_replay_of_a_process_sweeps_the_sandboxes_earlier_replays_left(tmp_path, fresh, monkeypatch):
    parent = tmp_path / "shared-tmp"
    parent.mkdir()
    parent.chmod(0o1777)
    monkeypatch.setenv(replay_user.SANDBOX_PARENT_ENV, str(parent))
    _resolvable(tmp_path, monkeypatch)
    left = parent / "swarm-feature-map-replay-ab_cd123"        # a killed or kept replay's
    (left / "checkout").mkdir(parents=True)
    (left / "checkout" / ".env").write_text("SECRET=1")
    (left / "checkout").chmod(0o500)                      # what the replay user left read-only
    base = parent / "swarm-feature-map-base-ab_cd123"     # scripts.feature_map's base worktree
    base.mkdir()
    persons = parent / "swarm-feature-map-ab_cd123"       # one the person runs in: maybe in use
    persons.mkdir()
    not_mkdtemps = parent / "swarm-feature-map-replay-notes-of-mine"  # not a name mkdtemp gives
    not_mkdtemps.mkdir()
    named_file = parent / "swarm-feature-map-replay-zz_zz999"
    named_file.write_text("not a folder")
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "keep").write_text("x")
    linked = parent / "swarm-feature-map-replay-ln_ln999"
    linked.symlink_to(outside)
    removed: list[str] = []
    real_remove = replay_user.ReplayUser.remove

    def remove(self, path):
        removed.append(str(path))
        real_remove(self, path)
    monkeypatch.setattr(replay_user.ReplayUser, "remove", remove)
    assert replay_user.resolve() is not None
    assert not left.exists() and removed == [str(left)], "removed as the replay user first"
    assert base.is_dir() and persons.is_dir() and not_mkdtemps.is_dir()
    assert named_file.is_file() and linked.is_symlink()
    assert (outside / "keep").exists(), "a link is never followed"
    # a later replay of the same process (a head then a base replay) sweeps nothing: the
    # head's sandbox is still the caller's
    again = parent / "swarm-feature-map-replay-ef_gh456"
    again.mkdir()
    assert replay_user.resolve() is not None
    assert again.is_dir()


def test_the_sweep_covers_every_usable_folder_and_counts_only_what_went(tmp_path, monkeypatch, caplog):
    """A sandbox an earlier version made in another usable folder (/tmp, where /var/tmp is
    chosen now) is swept too; one that could not be removed is logged, not counted."""
    monkeypatch.delenv(replay_user.SANDBOX_PARENT_ENV, raising=False)
    chosen, other = tmp_path / "var-tmp", tmp_path / "tmp"
    for folder in (chosen, other):
        folder.mkdir()
        folder.chmod(0o1777)
    monkeypatch.setattr(replay_user, "SYSTEM_TMP_DIRS", (str(chosen), str(other)))
    fake, _log = _fake_sudo(tmp_path)
    user = _user(tmp_path, fake)
    in_chosen = chosen / "swarm-feature-map-replay-aa_aa111"
    in_other = other / "swarm-feature-map-replay-bb_bb222"
    in_chosen.mkdir()
    in_other.mkdir()
    assert replay_user.sandbox_parent() == chosen
    assert replay_user.sweep_sandboxes(user) == 2
    assert not in_chosen.exists() and not in_other.exists()
    stuck = other / "swarm-feature-map-replay-cc_cc333"
    stuck.mkdir()
    monkeypatch.setattr(replay_user.ReplayUser, "remove", lambda self, path: None)
    monkeypatch.setattr(replay_user.shutil, "rmtree", lambda *a, **k: None)
    with caplog.at_level("WARNING", logger=replay_user.__name__):
        assert replay_user.sweep_sandboxes(user) == 0
    assert stuck.is_dir() and str(stuck) in caplog.text


def test_replay_probes_the_sandbox_parent(tmp_path, fresh, private_tmpdir, monkeypatch):
    fake, _log = _fake_sudo(tmp_path)
    user = _user(tmp_path, fake)
    probed: list[list[str]] = []
    monkeypatch.setattr(replay_user, "needs_replay_user", lambda: True)
    monkeypatch.setattr(replay_user.ReplayUser, "kill_all", lambda self: 0)
    monkeypatch.setattr(replay_user.ReplayUser, "grant", lambda self, folder: None)
    monkeypatch.setattr(replay_user, "REPLAY_USER", user.name)
    monkeypatch.setattr(replay_user.pwd, "getpwnam", lambda name: SimpleNamespace(
        pw_uid=user.uid, pw_dir=str(user.home)))
    monkeypatch.setattr(replay_user, "_find_sudo", lambda: str(fake))
    monkeypatch.setattr(replay_user.ReplayUser, "probe",
                        lambda self, paths=(): probed.append([str(p) for p in paths]) or [])
    root = _repo(tmp_path)
    fmap = files.load_folder(root / ".swarmai/features")
    results, sbdir = replay(fmap, root, Selection(list(fmap.features)))
    try:
        assert [r["result"] for r in results] == ["pass"], results
        assert len(probed) == 1 and str(replay_user.sandbox_parent()) in probed[0]
        assert Path(sbdir).parent == replay_user.sandbox_parent().resolve()
    finally:
        replay_user.remove_tree(sbdir)


def _helper():
    import importlib.util
    spec = importlib.util.spec_from_file_location("fm_helper", replay_user.HELPER)
    helper = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(helper)
    return helper


@pytest.mark.skipif(os.geteuid() == 0, reason="root passes through any folder")
def test_the_helper_probe_reports_a_folder_it_cannot_pass_through(tmp_path, monkeypatch, capsys):
    import json
    helper = _helper()
    monkeypatch.setattr(helper, "METADATA", (("127.0.0.1", 1),))
    shut = tmp_path / "shut"
    shut.mkdir()
    shut.chmod(0o600)                      # listable, not passable
    try:
        with pytest.raises(SystemExit) as end:
            helper._probe([str(shut), str(tmp_path)])
    finally:
        shut.chmod(0o700)
    out = json.loads(capsys.readouterr().out)
    assert end.value.code == 3
    assert out["problems"] == [f"cannot pass through {shut}"]


def _real_replay_user() -> replay_user.ReplayUser | None:
    """The machine's real replay user, when this user may run commands as it with sudo -n,
    with a system Python outside every home to run the helper; else None."""
    if os.geteuid() == 0:
        return None
    try:
        pw = pwd.getpwnam(replay_user.REPLAY_USER)
    except KeyError:
        return None
    sudo = shutil.which("sudo", path="/usr/bin:/bin")
    python = next((p for p in ("/usr/bin/python3", "/usr/local/bin/python3") if os.access(p, os.X_OK)), None)
    if not sudo or not python or not shutil.which("setfacl", path="/usr/bin:/bin"):
        return None
    try:
        ok = subprocess.run([sudo, "-n", "-u", pw.pw_name, "--", "/bin/true"], capture_output=True,
                            timeout=30, stdin=subprocess.DEVNULL).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return None
    return replay_user.ReplayUser(pw.pw_name, pw.pw_uid, Path(pw.pw_dir), sudo, python) if ok else None


def test_a_real_replay_user_starts_in_a_sandbox_under_a_private_tmpdir(tmp_path, private_tmpdir, monkeypatch):
    # the machine's own temporary folders: the real replay user must reach the sandbox
    # (nothing is swept: no resolve here)
    monkeypatch.delenv(replay_user.SANDBOX_PARENT_ENV, raising=False)
    user = _real_replay_user()
    if user is None:
        pytest.skip("no replay user this user may run commands as (sudo -n)")
    parent = replay_user.sandbox_parent()
    if parent is None:
        pytest.skip("no shared temporary folder")
    # the helper as the installed backend has it: outside every home (this checkout may be
    # inside the Hive user's home, which the replay user cannot enter)
    outside = Path(tempfile.mkdtemp(prefix="fm-helper-", dir=str(parent)))
    try:
        outside.chmod(0o755)
        helper = outside / "replay_user_helper.py"
        shutil.copy2(replay_user.HELPER, helper)
        helper.chmod(0o644)
        monkeypatch.setattr(replay_user, "HELPER", helper)
        sb = Sandbox(_repo(tmp_path), user=user)
        # only this sandbox's own processes are stopped, never another replay's on the machine
        monkeypatch.setattr(replay_user.ReplayUser, "kill_all",
                            lambda self: (self.kill(sb.dir.name + "/", prefix=True), 0)[1])
        with sb:
            proc = sb.popen(["/bin/cat", str(sb.checkout / "site" / "index.html")], cwd=sb.checkout,
                            env={"PATH": "/usr/bin:/bin"}, stdout=subprocess.PIPE,
                            stderr=subprocess.STDOUT)
            out, _ = proc.communicate(timeout=60)
            assert proc.returncode == 0, out.decode("utf-8", "replace")[-600:]
            assert b"data-testid" in out
    finally:
        shutil.rmtree(outside, ignore_errors=True)
