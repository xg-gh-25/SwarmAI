"""The part of a replay that runs INSIDE its private namespace (``core.feature_map.replay_ns``).

``replay_ns`` starts this file with ``python -I`` as the namespace's only command. Everything
that runs the repo's code starts from here: prepare, setup, services, command walks, Playwright
and its browser, and so do the parts that must share their loopback, the readiness probes and
the browser's key proxy. Beside the standard library it loads only the few modules
``replay_ns`` binds next to it (``ENGINE``); no other part of the backend is there.

It talks to the process outside in lines. In: one JSON plan (the caller key in it, so the key is
on no command line), later ``closed``. Out: ``prepared`` once every prepare step of every
target ran, then ``result <file>``, a new file in the sandbox folder holding the results. All
prepare steps come first, whatever their order in a replay without a namespace, because the way
out they download through is closed for good before any service starts: ``run`` waits for
``closed``, checks that the proxy takes no connection any more, and ends the replay when it does.

This process shares its uid and its namespace with the repo's code, so nothing it hands back is
trusted outside: ``replay_ns`` checks every result and every evidence path itself.

``probe``: whether the walls stand, asked from inside them (``problems``).

Exports: CACHE, ENGINE, PROXY_SOCKET, PYTHON, RUNTIME, SANDBOX, main, problems.
"""
from __future__ import annotations

import errno
import json
import os
import sys
from pathlib import Path

#: where ``replay_ns`` binds what a replay uses: names of its own, so no path of the machine
#: (a home, a task's folder) has to exist in the namespace
ROOT = "/replay"
SANDBOX = ROOT + "/sandbox"
RUNTIME = ROOT + "/runtime"
CACHE = ROOT + "/cache"
ENGINE = ROOT + "/engine"
PYTHON = ROOT + "/python"
PROXY_SOCKET = ROOT + "/net/proxy.sock"
#: everything the namespace's root may hold; anything else came from the machine
ROOT_ENTRIES = {"usr", "bin", "sbin", "etc", "dev", "proc", "tmp", "var", ROOT[1:]}
LOOPBACK = "127.0.0.1,localhost,::1"
IO_URING_SETUP = 425            # its number on every processor


def _say(line: str) -> None:
    sys.stdout.write(line + "\n")
    sys.stdout.flush()


def problems(plan: dict) -> list[str]:
    """What is wrong with the namespace this process is in ([] = every wall stands): it shares
    a namespace with the process outside (*plan* ``namespaces``: that one's), its root holds
    something of the machine, the instance metadata service takes a connection, a private path
    (*plan* ``private``) can be reached, its first process carries more than *plan*
    ``environment``, or a kernel object no namespace covers can be used (the
    keyrings, by the call number in *plan* ``keyctl``; AF_VSOCK; io_uring, which could open such
    a socket past the filter)."""
    import ctypes
    import socket
    from core.feature_map.replay_user_helper import METADATA, _private_open
    out = []
    for name, outside in plan["namespaces"].items():
        try:
            if os.readlink(f"/proc/self/ns/{name}") == outside:
                out.append(f"it shares the machine's {name} namespace")
        except OSError as exc:
            out.append(f"its {name} namespace cannot be read: {exc.strerror}")
    extra = sorted(e for e in os.listdir("/") if e not in ROOT_ENTRIES and not e.startswith("lib"))
    if extra:
        out.append(f"its root holds {', '.join(extra)[:200]}")
    for host, port in METADATA:
        try:
            socket.create_connection((host, port), timeout=2).close()
            out.append(f"the instance metadata service answers in it at {host}:{port}")
        except OSError:
            pass
    out += [f"{path} can be reached in it" for path in plan["private"] if _private_open(path)]
    try:
        raw = Path("/proc/1/environ").read_bytes()
    except OSError:
        raw = b""                             # it cannot be read: nothing to carry
    names = {item.partition(b"=")[0].decode("utf-8", "replace") for item in raw.split(b"\0") if item}
    if names - set(plan["environment"]):
        out.append("its first process carries the outside environment")
    # KEYCTL_GET_KEYRING_ID of the session keyring: -1 when the call is refused
    libc = ctypes.CDLL(None, use_errno=True)
    if libc.syscall(plan["keyctl"], 0, -3, 0) != -1:
        out.append("the kernel's keyrings can be read in it")
    # io_uring_setup with no parameters: "bad address" from a kernel that has it, so only the
    # filter's own answers (docker's too) count as refused
    libc.syscall(IO_URING_SETUP, 1, None)
    if ctypes.get_errno() not in (errno.ENOSYS, errno.EPERM):
        out.append("io_uring can be used in it")
    try:
        socket.socket(getattr(socket, "AF_VSOCK", 40), socket.SOCK_STREAM).close()
        out.append("a socket to the machine's host (AF_VSOCK) can be made in it")
    except OSError as exc:
        if exc.errno != errno.EPERM:          # that is the filter's answer; another is not
            out.append(f"AF_VSOCK is not refused by the filter ({exc.strerror})")
    return out


def _prepare_all(sb, fmap, targets: list[str]) -> dict:
    """Run the prepare steps of every one of *targets* (and what they need) with the way out,
    then have it closed: {target id: its SandboxError}."""
    from core.feature_map.public_proxy import Relay
    from core.feature_map.sandbox import SandboxError
    relay = Relay(PROXY_SOCKET)
    url = relay.start()
    sb.prepare_env = {**{k: url for k in ("HTTPS_PROXY", "HTTP_PROXY", "https_proxy", "http_proxy")},
                      "NO_PROXY": LOOPBACK, "no_proxy": LOOPBACK}
    failed = {}
    for tid in targets:
        try:
            sb.prepare(fmap, fmap.targets[tid])
        except SandboxError as exc:
            failed[tid] = exc
    _say("prepared")
    answer = sys.stdin.readline().strip()
    if answer != "closed" or relay.reaches():
        raise RuntimeError("the prepare steps' way out was not closed; no service was started")
    relay.close()
    sb.prepare_env = {}                   # the way out is gone: no later command is sent to it
    return failed


def run(plan: dict) -> None:
    from core.feature_map import files, replay, runtime
    from core.feature_map.sandbox import Sandbox
    folder = Path(SANDBOX)
    sb = Sandbox(folder / "checkout", keep=True, real_home=Path(CACHE), contained=True)
    sb.adopt(folder, plan["key"])
    fmap = files.load_folder(folder / plan["features"])
    sb.features = fmap.folder
    rt = runtime._layout(Path(RUNTIME)) if plan["web"] else None
    if rt is not None:
        replay._link_pinned(fmap.folder, rt)
    by_target: dict[str, list] = {}
    for fid in plan["ids"]:
        feature = fmap.feature(fid)
        by_target.setdefault(feature.target, []).append(feature)
    failed = _prepare_all(sb, fmap, sorted(by_target))
    results: list[dict] = []
    for tid in sorted(by_target):
        if tid in failed:
            results += replay._not_run(by_target[tid], failed[tid].reason, failed[tid].detail)
        else:
            results += replay._target(fmap, fmap.targets[tid], by_target[tid], sb, rt, fmap.folder,
                                      replay._seconds(plan.get("took") or {}), plan["every_window"])
    _say("result " + sb.write_new("result", ".json", json.dumps(results)).name)


def main() -> int:
    plan = json.loads(sys.stdin.readline())
    if plan["mode"] == "probe":
        _say(json.dumps({"problems": problems(plan)}))
    else:
        run(plan)
    return 0


if __name__ == "__main__":
    # -I: neither this folder nor a PYTHONPATH is searched; the bound modules are named here
    sys.path.insert(0, ENGINE)
    sys.exit(main())
