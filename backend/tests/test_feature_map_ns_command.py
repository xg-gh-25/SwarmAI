"""The walls of a replay's private namespace as they are asked of bubblewrap and the kernel
(core/feature_map/replay_ns.py), judged without making one, so CI can.

Questions: does the bwrap command give every replay its own network, processes and the rest, bind
only what the allowlist names and only the sandbox and the cache for writing; does the filter,
run here instruction by instruction, refuse the keyrings, AF_VSOCK and io_uring on both
processors, and allow the rest? Whether the walls hold for real is asked from inside a namespace:
tests/test_feature_map_replay_ns.py.
"""
from __future__ import annotations

import os
import struct
import sys
from pathlib import Path

import pytest

from core.feature_map import replay_inside, replay_ns, replay_user

pytestmark = pytest.mark.skipif(not sys.platform.startswith("linux"), reason="bubblewrap is Linux only")


@pytest.fixture
def command(tmp_path, monkeypatch):
    home = tmp_path / "home"
    (home / "bin").mkdir(parents=True)
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("PATH", f"{home}/bin:/opt/machine/bin:/usr/bin")
    monkeypatch.setenv("A_SECRET", "s")
    return replay_ns.Namespace("bwrap").argv(tmp_path / "box", tmp_path / "net", tmp_path / "cache", 9,
                                             tmp_path / "runtime"), tmp_path


def _triples(cmd, option):
    return [(cmd[i + 1], cmd[i + 2]) for i, a in enumerate(cmd) if a == option]


def test_every_namespace_is_its_own(command):
    cmd, _ = command
    for flag in ("--unshare-user", "--unshare-net", "--unshare-pid", "--unshare-ipc", "--unshare-uts",
                 "--die-with-parent"):
        assert flag in cmd, flag
    # every option there is: one that is not named here is looked at before it is used
    assert {a for a in cmd[:cmd.index("--")] if a.startswith("--")} == {
        "--unshare-user", "--unshare-net", "--unshare-pid", "--unshare-ipc", "--unshare-uts",
        "--unshare-cgroup-try", "--die-with-parent", "--cap-drop", "--seccomp", "--setenv", "--symlink",
        "--ro-bind", "--bind", "--proc", "--dev", "--tmpfs", "--dir", "--remount-ro", "--chdir"}
    assert cmd[cmd.index("--cap-drop") + 1] == "ALL" and cmd[cmd.index("--seccomp") + 1] == "9"
    assert set(replay_ns._BWRAP_ENV) == {"LANG"}


def test_only_the_allowlist_is_bound(command):
    cmd, tmp = command
    assert _triples(cmd, "--bind") == [(str(tmp / "cache"), replay_inside.CACHE), (str(tmp / "box"), replay_inside.SANDBOX)]
    assert _triples(cmd, "--remount-ro") == [("/", "--chdir")] and cmd.index("--remount-ro") > max(
        i for i, a in enumerate(cmd) if a in ("--bind", "--ro-bind"))
    assert [cmd[i + 1] for i, a in enumerate(cmd) if a in ("--tmpfs", "--dir")] == ["/tmp", "/var"]
    # written out here, not taken from the code: a name added there is a decision to make again
    etc = ("passwd group nsswitch.conf ld.so.cache ld.so.conf ld.so.conf.d alternatives fonts localtime crypto-policies "
           "ssl/certs ssl/cert.pem ssl/openssl.cnf pki/tls/certs pki/tls/cert.pem pki/tls/openssl.cnf "
           "pki/ca-trust/extracted hosts").split()
    allowed = ["/usr", "/bin", "/sbin", *(f"/etc/{n}" for n in etc), "/replay"]
    for src, dest in _triples(cmd, "--ro-bind"):
        assert any(dest == a or dest.startswith(a + "/") for a in allowed) or dest.startswith("/lib"), (src, dest)
        if not dest.startswith(replay_inside.ROOT + "/") and dest != "/etc/hosts":
            assert src == dest                                  # a system path is bound as itself
    sources = {src for option in ("--ro-bind", "--bind") for src, _ in _triples(cmd, option)}
    for private in ("/", "/run", "/var", "/home", "/root", "/opt", "/etc", str(Path.home()), str(replay_ns.BACKEND)):
        assert private not in sources, private


def test_the_environment_names_no_folder_of_the_machine(command):
    cmd, _ = command
    env = dict(_triples(cmd, "--setenv"))
    assert set(env) <= {"PATH", *replay_ns._LOCALE} and env["PATH"].split(":")[0] == "/usr/bin"
    assert all(e.startswith(("/usr", "/bin")) for e in env["PATH"].split(":"))


def test_only_the_tool_folders_the_path_names_are_bound(tmp_path, monkeypatch):
    """Never the shared folder they are in, which holds other repositories' caches and other
    tasks' environments, however the PATH writes it."""
    shared = tmp_path / "shared"
    for name in ("mise/bin", "work/mine/python/bin", "work/theirs/python/bin", "replay-cache/other", "runtime"):
        (shared / name).mkdir(parents=True)
    shared.chmod(0o750)
    monkeypatch.setenv("SWARM_REPLAY_SHARED_DIR", str(shared))
    monkeypatch.setattr(replay_user, "_homes", lambda: {"/nowhere"})

    def bound(*entries):
        monkeypatch.setenv("PATH", ":".join([*(f"{shared}{e}" for e in entries), "/usr/bin"]))
        cmd = replay_ns.Namespace("bwrap").argv(tmp_path / "box", tmp_path / "net", tmp_path / "cache", 9)
        env = dict(_triples(cmd, "--setenv"))
        return ({s.removeprefix(str(shared)) for s, d in _triples(cmd, "--ro-bind") if s.startswith(str(shared))},
                [e.removeprefix(str(shared)) for e in env["PATH"].split(":") if e.startswith(str(shared))])
    tools = ["/mise/bin", "/work/mine/python/bin"]
    assert bound(*tools) == ({"/mise", "/work/mine"}, tools)
    assert bound("/mise/bin") == ({"/mise"}, ["/mise/bin"])
    for other in ("", "/work", "/replay-cache/other", "/runtime", "/work/../replay-cache/other",
                  "/work/mine/../theirs/python/bin"):
        assert bound(other) == (set(), []), other


def test_two_repositories_never_share_a_package_cache(tmp_path, monkeypatch):
    monkeypatch.setenv("SWARM_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setattr(replay_user, "shared_dir", lambda: None)
    origins = {"a": "https://code.example/a.git", "b": "https://code.example/b.git", "a2": "https://code.example/a.git"}
    monkeypatch.setattr(replay_ns, "_repository", lambda root: origins[Path(root).name])
    a, b, a2 = (replay_ns._cache_dir(tmp_path / n) for n in origins)
    assert a != b and a == a2 and a.parent == b.parent
    assert os.stat(a).st_mode & 0o077 == 0


def _run(program: bytes, arch: int, number: int, first: int = 0) -> int:
    """What the kernel would answer: the classic BPF *program* over one call's data."""
    data = struct.pack("=IIQQ", number, arch, 0, first)
    code = [struct.unpack_from("=HBBI", program, i) for i in range(0, len(program), 8)]
    at = acc = 0
    while True:
        op, jt, jf, k = code[at]
        at += 1
        if op == 0x06:
            return k
        if op == 0x20:
            [acc] = struct.unpack_from("=I", data, k)
        elif op == 0x15:
            at += jt if acc == k else jf
        elif op == 0x35:
            at += jt if acc >= k else jf
        else:
            raise AssertionError(f"an instruction this test does not know: {op:#x}")


ALLOW, EPERM, ENOSYS = 0x7FFF0000, 0x00050001, 0x00050026


@pytest.mark.parametrize("machine", ["x86_64", "aarch64"])
def test_the_filter_refuses_what_no_namespace_covers(monkeypatch, machine):
    monkeypatch.setattr(replay_ns.platform, "machine", lambda: machine)
    program = replay_ns._filter()
    arch, keys, socket_call = replay_ns._CALLS[machine]
    # the numbers themselves, from the kernel's tables
    assert (keys, socket_call) == {"x86_64": ((248, 249, 250), 41), "aarch64": ((217, 218, 219), 198)}[machine]
    for number in keys:
        assert _run(program, arch, number) == EPERM
    assert _run(program, arch, 425) == ENOSYS                                  # io_uring_setup
    assert _run(program, arch, socket_call, 40) == EPERM                       # AF_VSOCK
    for family in (1, 2, 10, 16):                                              # unix, inet, inet6, netlink
        assert _run(program, arch, socket_call, family) == ALLOW
    refused = {*keys, 425}
    assert all(_run(program, arch, n) == ALLOW for n in range(0, 470) if n not in refused)
    assert _run(program, 0x40000003, 0) == ENOSYS                              # 32-bit x86
    assert _run(program, arch, 0x40000000 + 41, 40) == ENOSYS                  # x32


def test_the_seconds_walks_took_go_in_with_the_plan_as_numbers_only(tmp_path, monkeypatch):
    """``replay(..., took=)`` evens the groups inside the namespace too: the plan carries each
    walk's seconds, and nothing that is not a finite number of seconds."""
    from types import SimpleNamespace
    from core.feature_map import replay as rp
    seen = {}

    def run(_ns, _root, _sandbox, plan, _runtime):
        seen.update(plan)
        return [], True
    monkeypatch.setattr(replay_ns, "run", run)
    sb = SimpleNamespace(dir=tmp_path, person_key="k")
    took = {"a › one › regular": 12.5, "b": 3, "nan": float("nan"), "inf": float("inf"),
            "neg": -1, "text": "9", "flag": True, 7: 1.0}
    rp._inside(object(), tmp_path, sb, rp.Selection([], every_window=False), tmp_path / "features", None, took)
    assert seen["took"] == {"a › one › regular": 12.5, "b": 3.0}
    assert seen["every_window"] is False             # and which windows the walks run in
