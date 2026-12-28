"""The seccomp profile of the SSH machine's Hive container, asked of the kernel (hive/ssh_seccomp).

Questions: does bubblewrap build a replay's namespaces under the shipped profile, and not under
docker's own default; is each added call needed?

Without docker: the profile's rules are turned into the kernel filter runc makes of them (for
this machine's architecture and a container with docker's default capabilities), put on a
process, and that process runs a replay's own bwrap command. Skipped only where the kernel lets
no ordinary user make namespaces, or has no compiler to read its call numbers with; not in the CI
allowlist.
"""
from __future__ import annotations

import json
import platform
import re
import shutil
import struct
import subprocess
import sys
from pathlib import Path

import pytest

from core.feature_map import replay_ns
from hive import ssh_seccomp
from tests.test_feature_map_replay_ns import namespaces  # noqa: F401

pytestmark = pytest.mark.skipif(not sys.platform.startswith("linux"), reason="a Linux kernel filter")

_AUDIT = {"aarch64": 0xC00000B7, "x86_64": 0xC000003E}
#: docker's default capabilities, the ones the profile's rules ask about
_CAPS = {"CAP_SYS_CHROOT", "CAP_AUDIT_WRITE", "CAP_MKNOD"}
_ARCH = {"aarch64": "arm64", "x86_64": "amd64"}


def _numbers() -> dict[str, int]:
    """This machine's system call numbers, from the kernel's own headers."""
    out = subprocess.run(["gcc", "-E", "-dM", "-"], input="#include <asm/unistd.h>\n",
                         capture_output=True, text=True, timeout=60).stdout
    defs = dict(re.findall(r"^#define __NR(?:3264)?_(\w+) (\w+)$", out, re.M))
    for name, value in re.findall(r"^#define __NR_(\w+) (__NR3264_\w+)$", out, re.M):
        defs[name] = defs.get(value.removeprefix("__NR3264_"), "x")
    return {k: int(v) for k, v in defs.items() if v.isdigit()}


def _applies(rule: dict) -> bool:
    inc, exc = rule.get("includes") or {}, rule.get("excludes") or {}
    arch = _ARCH[platform.machine()]
    return not (("arches" in inc and arch not in inc["arches"]) or not set(inc.get("caps") or ()) <= _CAPS
                or arch in (exc.get("arches") or ()) or set(exc.get("caps") or ()) & _CAPS)


def _filter(profile: str) -> bytes:
    """The BPF program of *profile*: allow / errno per call, compared argument by argument."""
    numbers, doc = _numbers(), json.loads(profile)
    ld, jeq, land, ret = 0x20, 0x15, 0x54, 0x06

    def action(rule):
        return 0x7FFF0000 if rule["action"] == "SCMP_ACT_ALLOW" else 0x00050000 | rule.get("errnoRet", 1)
    code = [(ld, 0, 0, 4), (jeq, 1, 0, _AUDIT[platform.machine()]), (ret, 0, 0, 0x80000000), (ld, 0, 0, 0)]
    for rule in filter(_applies, doc["syscalls"]):
        for name in rule["names"]:
            if name not in numbers:
                continue
            if not rule.get("args"):
                code += [(jeq, 0, 1, numbers[name]), (ret, 0, 0, action(rule))]
                continue
            [arg] = rule["args"]
            load = [(ld, 0, 0, 16 + 8 * arg["index"])]
            value, skip = arg["value"], (0, 1)
            if arg["op"] == "SCMP_CMP_MASKED_EQ":
                load.append((land, 0, 0, arg["value"]))
                value = arg.get("valueTwo", 0)
            elif arg["op"] == "SCMP_CMP_NE":
                skip = (1, 0)
            body = [*load, (jeq, *skip, value), (ret, 0, 0, action(rule)), (ld, 0, 0, 0)]
            code += [(jeq, 0, len(body), numbers[name]), *body]
    code.append((ret, 0, 0, 0x00050000 | doc["defaultErrnoRet"]))
    return b"".join(struct.pack("=HBBI", *c) for c in code)


_UNDER = r'''
import ctypes, os, sys
prog = open(sys.argv[1], "rb").read()
class Prog(ctypes.Structure):
    _fields_ = [("len", ctypes.c_ushort), ("filter", ctypes.c_void_p)]
buf = ctypes.create_string_buffer(prog)
libc = ctypes.CDLL(None, use_errno=True)
assert libc.prctl(38, 1, 0, 0, 0) == 0
fprog = Prog(len(prog) // 8, ctypes.addressof(buf))
if libc.prctl(22, 2, ctypes.byref(fprog), 0, 0) != 0:
    sys.exit(f"no filter: {os.strerror(ctypes.get_errno())}")
os.execv(sys.argv[2], sys.argv[2:])
'''


def _under(tmp_path: Path, profile: str, *argv: str) -> subprocess.CompletedProcess:
    prog = tmp_path / "filter.bpf"
    prog.write_bytes(_filter(profile))
    return subprocess.run([sys.executable, "-c", _UNDER, str(prog), *argv], capture_output=True,
                          text=True, timeout=60)


def _replays_bwrap(box: Path, net: Path) -> list[str]:
    """A replay's own bwrap command, without the filter it hands over in a pipe."""
    cmd = replay_ns.Namespace(replay_ns.find_bwrap()).argv(box, net, box, 0)
    at = cmd.index("--seccomp")
    return cmd[:at] + cmd[at + 2:]


@pytest.fixture
def filters(namespaces):  # noqa: F811
    if platform.machine() not in _AUDIT or shutil.which("gcc") is None:
        pytest.skip("the profile is checked on arm64 and x86_64 Linux with gcc (system call numbers)")


def test_bubblewrap_works_under_the_profile_and_not_under_dockers_default(filters, tmp_path):
    """The very command a replay starts, its probe included."""
    box, net = tmp_path / "box", replay_ns._net_folder(tmp_path)
    box.mkdir()
    cmd = _replays_bwrap(box, net)
    cmd = [*cmd[:cmd.index("--") + 1], "/bin/sh", "-c", "echo inside $$; ls /proc/self >/dev/null"]
    refused = _under(tmp_path, ssh_seccomp.DOCKER_DEFAULT, *cmd)
    assert refused.returncode != 0 and "inside" not in refused.stdout, refused
    ran = _under(tmp_path, ssh_seccomp.profile(), *cmd)
    assert ran.returncode == 0 and ran.stdout.startswith("inside "), ran.stderr


@pytest.mark.parametrize("call", ssh_seccomp.CALLS)
def test_each_added_call_is_needed(filters, tmp_path, call):
    doc = json.loads(ssh_seccomp.profile())
    doc["syscalls"][-1]["names"].remove(call)
    doc["syscalls"] += [r for r in json.loads(ssh_seccomp.DOCKER_DEFAULT)["syscalls"]
                        if r["names"] == ["clone"] and r.get("args")]
    box, net = tmp_path / "box", replay_ns._net_folder(tmp_path)
    box.mkdir()
    cmd = _replays_bwrap(box, net)
    ran = _under(tmp_path, json.dumps(doc), *cmd[:cmd.index("--") + 1], "/bin/true")
    assert ran.returncode != 0, f"bubblewrap works without {call}: the profile need not add it"
