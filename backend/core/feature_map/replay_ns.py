"""A private network, process and file view for one replay (design §6.3).

On a machine whose instance metadata service hands out credentials, the replayed code (the repo
under test) must reach neither that service nor the person's data. Where the kernel lets an
ordinary user make namespaces, bubblewrap (``bwrap``) gives each replay one of its own, with no
root, no firewall rule and no systemd: an Elastic Workers microVM, the Hive container on an SSH
machine, any Linux cloud machine. Every process that runs the repo's code is inside it:

- **network**: a namespace with only its own loopback. The metadata service, the private
  network and the internet are not filtered, they are not there. The browser, the UI, the API
  and the browser's proxy share it, for they talk over 127.0.0.1;
- **processes**: a PID namespace. It sees and can signal only its own; when its first process
  ends, the kernel ends all of them, also one that left its group or cleared its environment;
- **files**: an empty root holding an ALLOWLIST (``Namespace.argv``): the system folders
  (``/usr``, ``/bin``, ``/sbin``, ``/lib*``) and the files of ``/etc`` in ``_ETC`` read-only, a
  private ``/tmp``, ``/proc`` and ``/dev``; under names of its own (``replay_inside``) the
  sandbox folder and the repository's own package cache (``_cache_dir``) read-write, and the pinned runtime, the engine's
  few modules and their Python read-only. The task tools the PATH names (``_tool_folders``, in
  ``replay_user.shared_dir``) are read-only at their own path. Nothing else exists: no
  home, no data folder, no ``/run`` (a socket in the file system would cross the network
  namespace), no docker socket, no mount of the machine. Never bind something here because one
  machine has it;
- **kernel objects no namespace covers** (``_filter``, a seccomp filter): the kernel's keyrings,
  which every process of this uid shares and where a sign-in tool may keep its credentials, and
  AF_VSOCK, a virtual machine's line to its host. io_uring, which opens sockets past a filter,
  goes with them;
- an emptied environment, bwrap's own included (``_BWRAP_ENV``), and no capabilities.

``replay_inside`` is what runs in it. This process, outside, copies the checkout, runs the
prepare steps' way out (``public_proxy``, closed before a service starts), and reads what comes
back once every process of the namespace has ended (``_ended``): the results are data (``checked``),
an evidence path counts only when it is a regular file inside the sandbox with no link on the
way (``evidence_file``).

**Which boundary a machine uses** (``choose``) is decided from facts, closed on doubt. A machine
that needs none (``replay_user.needs_replay_user``: a desktop) runs as the person, as before.
One that does uses a namespace when a probe run inside one, built exactly as a replay's, finds
every wall standing (``replay_inside.problems``); else the replay user, as before; else the walks are
``not_run`` with both reasons. The answer is worked out for every replay, never kept, and no
setting turns the boundary off. ``bwrap`` is looked for in the system's folders, then on the
caller's PATH: which one it is does not matter, the probe judges what it built.

Replays in namespaces share nothing but their repository's package cache (whose tools lock it
themselves), so several may run at once: the replay user's lock is not taken.

Exports: InsideFailed, Namespace, checked, choose, evidence_file, find_bwrap, here, run.
"""
from __future__ import annotations

import glob
import hashlib
import json
import logging
import os
import re
import select
import shutil
import platform
import stat
import struct
import subprocess
import sys
import tempfile
import threading
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Any, Iterable

from core import process_group
from core.feature_map import replay_inside as inside
from core.feature_map import replay_user
from core.feature_map.public_proxy import PublicProxy
from core.feature_map.replay_user import Unavailable

logger = logging.getLogger(__name__)

BACKEND = Path(__file__).resolve().parents[2]
#: the backend's modules the inside part loads (``core/feature_map`` is bound whole)
MODULES = ("core/__init__.py", "core/process_group.py", "core/media_tools.py", "core/owner_id.py",
           "core/feature_map")
SYSTEM_DIRS = ("/usr", "/bin", "/sbin")
#: what programs need of /etc: users' names, name lookup order, the loader's cache, the
#: alternatives' links, fonts, time, and the public certificate stores with openssl's settings
_ETC = ("passwd", "group", "nsswitch.conf", "ld.so.cache", "ld.so.conf", "ld.so.conf.d",
        "alternatives", "fonts", "localtime", "crypto-policies", "ssl/certs", "ssl/cert.pem",
        "ssl/openssl.cnf", "pki/tls/certs", "pki/tls/cert.pem", "pki/tls/openssl.cnf",
        "pki/ca-trust/extracted")
_HOSTS = "127.0.0.1 localhost\n::1 localhost\n"
_LOCALE = ("LANG", "LC_ALL", "TERM", "TZ")
_NAMESPACES = ("user", "net", "pid", "mnt", "ipc")
#: bwrap's own environment, and so all of the namespace's but what ``argv`` adds. bwrap stays as
#: the namespace's first process, and the code inside can read what that one was started with
#: (/proc/1/environ): emptying the environment only from there on (``--clearenv``) leaves it readable
_BWRAP_ENV = {"LANG": "C.UTF-8"}
PROBE_TIMEOUT_S = 60
HANG_S = 6 * 3600              # a hang guard for the whole inside part, never a budget
ENDED_S = 30                   # how long the kernel may take to end the namespace's processes
_RESULT_NAME = re.compile(r"result\.[0-9a-f]{16}\.json")
_RESULT_MAX = 64 * 1024 * 1024
_RESULTS = ("pass", "fail", "flaky", "not_run")


#: per processor: its audit number and the numbers of add_key, request_key, keyctl, and socket
_CALLS = {"x86_64": (0xC000003E, (248, 249, 250), 41), "aarch64": (0xC00000B7, (217, 218, 219), 198)}
_AF_VSOCK = 40
_EPERM, _ENOSYS = 0x00050001, 0x00050026       # SECCOMP_RET_ERRNO | errno


def _filter() -> bytes:
    """The seccomp program (classic BPF) of a replay: every call is allowed but the ones that
    reach a kernel object no namespace covers. A call made the way of another processor mode
    (32-bit, x32) is answered "not implemented": its numbers are others."""
    known = _CALLS.get(platform.machine())
    if known is None:
        raise Unavailable(f"the kernel keyring cannot be closed on this processor ({platform.machine()})")
    arch, keys, socket_call = known
    load, equal, at_least, answer = 0x20, 0x15, 0x35, 0x06
    code = [(load, 0, 0, 4), (equal, 1, 0, arch), (answer, 0, 0, _ENOSYS),
            (load, 0, 0, 0), (at_least, 0, 1, 0x40000000), (answer, 0, 0, _ENOSYS)]
    for number in keys:
        code += [(equal, 0, 1, number), (answer, 0, 0, _EPERM)]
    code += [(equal, 0, 1, inside.IO_URING_SETUP), (answer, 0, 0, _ENOSYS),
             (equal, 0, 3, socket_call), (load, 0, 0, 16),       # its first argument, the family
             (equal, 0, 1, _AF_VSOCK), (answer, 0, 0, _EPERM),
             (answer, 0, 0, 0x7FFF0000)]
    return b"".join(struct.pack("=HBBI", *c) for c in code)


def _filter_pipe() -> int:
    """A pipe's read end holding ``_filter``, for bwrap to read (its ``--seccomp``)."""
    program = _filter()
    r, w = os.pipe()
    os.write(w, program)
    os.close(w)
    return r


class InsideFailed(RuntimeError):
    """The inside part ended without results; the message says why."""


def find_bwrap() -> str | None:
    system = os.pathsep.join(replay_user.SYSTEM_TOOL_DIRS)
    return shutil.which("bwrap", path=system) or shutil.which("bwrap")


def _within(path: Path | str, folders: Iterable[Path | str]) -> bool:
    return any(Path(path).is_relative_to(f) for f in folders)


def _python() -> tuple[str, list[tuple[str, str]]]:
    """This process's own Python as the namespace sees it, and what to bind for it: a system
    one is there already; another (a tool manager's, maybe inside the home) is bound by its
    installation folder. Raises ``Unavailable`` when there is no such folder."""
    real, base = Path(os.path.realpath(sys.executable)), Path(os.path.realpath(sys.base_prefix))
    if getattr(sys, "frozen", False) or not real.is_relative_to(base):
        raise Unavailable("this SwarmAI has no Python of its own to run the replay with")
    if _within(real, SYSTEM_DIRS):
        return str(real), []
    return f"{inside.PYTHON}/{real.relative_to(base)}", [(str(base), inside.PYTHON)]


def _repository(root: Path) -> str:
    """What names the repository checked out at *root* for its package cache: where it was
    cloned from (every task's clone of it shares one cache), else its own git folder. Read from
    the checkout's git configuration, which no file of the repository can set."""
    def git(*args: str) -> str:
        return process_group.run(["git", "-C", str(root), *args], capture_output=True, text=True,
                                 timeout=60).stdout.strip()
    return (git("config", "--get", "remote.origin.url")
            or git("rev-parse", "--path-format=absolute", "--git-common-dir") or str(root))


def _cache_dir(root: Path) -> Path:
    """The package cache of replays of the repository at *root*: never the person's, for a
    replay writes it, and never another repository's, for code of one could leave a changed
    package there that another's prepare step would install. Made on first use, a real folder
    of this user."""
    shared = replay_user.shared_dir()
    if shared is None:
        from config import get_app_data_dir
        shared = Path(get_app_data_dir()) / "feature_map"
    path = shared / "replay-cache" / hashlib.sha256(_repository(root).encode()).hexdigest()[:16]
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    st = path.lstat()
    if not stat.S_ISDIR(st.st_mode) or st.st_uid != os.getuid():
        raise Unavailable(f"{path} is not a folder of this user")
    return path


def _tool_folders(shared: Path, entry: str) -> set[Path]:
    """What to bind for *entry*, a folder of the PATH, when it holds task tools (hive/bin/
    task-tools): the tool manager's folder, and a task's own environment, which links into it.
    Never *shared* itself: the other repositories' package caches and other tasks' environments
    are in it."""
    folders = {shared / "mise"}
    if _within(entry, [shared / "work"]):
        parts = Path(entry).relative_to(shared).parts
        if len(parts) > 1 and ".." not in parts:
            folders.add(shared / "work" / parts[1])
    return folders


@dataclass(frozen=True)
class Namespace:
    bwrap: str

    def argv(self, sandbox: Path, net: Path, cache: Path, seccomp: int,
             runtime: Path | None = None) -> list[str]:
        """The bwrap command that runs ``replay_inside`` in a new namespace over *sandbox*;
        *net*: a folder of this process holding the way out's socket and the hosts file;
        *cache*: the package cache (``_cache_dir``);
        *seccomp*: ``_filter_pipe``'s handle, passed on to bwrap."""
        import psutil
        import yaml
        python, python_binds = _python()
        shared = replay_user.shared_dir()
        path, tools = [], set()
        for entry in replay_user.replay_path(os.environ.get("PATH", "")).split(os.pathsep):
            if _within(entry, SYSTEM_DIRS):
                path.append(entry)
            elif shared is not None and _within(entry, _tool_folders(shared, entry)):
                path.append(entry)
                tools |= _tool_folders(shared, entry)
        env = {"PATH": os.pathsep.join(path),
               **{k: os.environ[k] for k in _LOCALE if k in os.environ}}
        cmd = [self.bwrap, "--unshare-user", "--unshare-net", "--unshare-pid", "--unshare-ipc",
               "--unshare-uts", "--unshare-cgroup-try", "--die-with-parent", "--cap-drop", "ALL",
               "--seccomp", str(seccomp)]
        for name, value in env.items():
            cmd += ["--setenv", name, value]
        for folder in (*SYSTEM_DIRS, *sorted(glob.glob("/lib*"))):
            if os.path.islink(folder):                     # /bin -> usr/bin
                cmd += ["--symlink", os.readlink(folder), folder]
            elif os.path.isdir(folder):
                cmd += ["--ro-bind", folder, folder]
        for name in _ETC:
            if os.path.exists(f"/etc/{name}"):
                cmd += ["--ro-bind", f"/etc/{name}", f"/etc/{name}"]
        cmd += ["--ro-bind", str(net / "hosts"), "/etc/hosts", "--proc", "/proc", "--dev", "/dev",
                "--tmpfs", "/tmp", "--dir", "/var", "--symlink", "../tmp", "/var/tmp"]
        binds = [*python_binds, *((str(BACKEND / m), f"{inside.ENGINE}/{m}") for m in MODULES),
                 (str(Path(yaml.__file__).resolve().parent), f"{inside.ENGINE}/yaml"),
                 # the groups' room (replay._group_count): without it a namespace runs one
                 (str(Path(psutil.__file__).resolve().parent), f"{inside.ENGINE}/psutil"),
                 (str(net), os.path.dirname(inside.PROXY_SOCKET))]
        if runtime is not None:
            binds.append((str(runtime), inside.RUNTIME))
        binds += [(str(t), str(t)) for t in sorted(tools) if t.is_dir()]
        for src, dest in binds:
            cmd += ["--ro-bind", src, dest]
        cmd += ["--bind", str(cache), inside.CACHE, "--bind", str(sandbox), inside.SANDBOX,
                "--remount-ro", "/", "--chdir", inside.SANDBOX, "--",
                python, "-I", f"{inside.ENGINE}/core/feature_map/replay_inside.py"]
        return cmd

    def problems(self) -> list[str]:
        """Why this machine's namespaces are no boundary ([] = they are): a probe run in one
        built as a replay's is."""
        private = [str(p) for p in replay_user.private_paths()]
        plan = {"mode": "probe", "keyctl": _CALLS.get(platform.machine(), (0, (0, 0, 0), 0))[1][2],
                "namespaces": {n: os.readlink(f"/proc/self/ns/{n}") for n in _NAMESPACES},
                "environment": sorted(_BWRAP_ENV),
                "private": [*private, *sorted(replay_user._homes() - set(private)), "/run", "/var/run"]}
        with tempfile.TemporaryDirectory(prefix="swarm-feature-map-probe-") as tmp:
            sandbox, net = Path(tmp) / "sandbox", _net_folder(Path(tmp))
            sandbox.mkdir()
            (cache := Path(tmp) / "cache").mkdir()
            seccomp = _filter_pipe()
            try:
                proc = process_group.run(self.argv(sandbox, net, cache, seccomp), input=json.dumps(plan) + "\n",
                                         capture_output=True, text=True, timeout=PROBE_TIMEOUT_S,
                                         pass_fds=(seccomp,), env=_BWRAP_ENV)
            except subprocess.TimeoutExpired:
                return [f"a namespace did not answer in {PROBE_TIMEOUT_S}s"]
            except OSError as exc:
                return [f"{self.bwrap} could not start: {exc}"]
            finally:
                os.close(seccomp)
        try:
            found = json.loads(proc.stdout.strip().splitlines()[-1])["problems"]
        except (IndexError, ValueError, KeyError, TypeError):
            tail = (proc.stderr or proc.stdout or "").strip().splitlines()[-2:]
            return [f"no namespace could be made (exit {proc.returncode}): {' | '.join(tail)[:300]}"]
        return [str(p) for p in found]


def _net_folder(parent: Path) -> Path:
    net = parent / "net"
    net.mkdir(mode=0o700)
    (net / "hosts").write_text(_HOSTS, encoding="ascii")
    return net


def here() -> tuple[Namespace | None, str]:
    """``(the namespace replays use on this machine, "")``, or ``(None, why there is none)``."""
    if not sys.platform.startswith("linux"):
        return None, "private namespaces exist on Linux only"
    bwrap = find_bwrap()
    if bwrap is None:
        return None, "no private namespace: bubblewrap (bwrap) is not installed on this machine"
    ns = Namespace(bwrap)
    try:
        found = ns.problems()
    except (OSError, Unavailable) as exc:
        found = [str(exc)]
    return (None, "no private namespace: " + "; ".join(found)) if found else (ns, "")


def choose():
    """The boundary for a replay on this machine: ``(namespace, facts)``. A namespace when one
    is needed and proven here; else None and what ``replay_user.resolve`` takes as *facts* (None:
    no boundary needed). Raises ``Unavailable`` with both reasons when neither can be used."""
    if not replay_user.needs_replay_user():
        return None, None
    ns, why = here()
    if ns is not None:
        return ns, None
    try:
        return None, replay_user.precheck(needed=True)
    except Unavailable as exc:
        raise Unavailable(f"{why}; {exc.reason}") from None


# ── one replay ───────────────────────────────────────────────────────────────

def _first_process(info: int) -> int | None:
    """A handle (pidfd) of the namespace's first process, from what bwrap writes to its info
    pipe; None when bwrap ended before it made one."""
    data = b""
    while chunk := os.read(info, 4096):
        data += chunk
    try:
        return os.pidfd_open(json.loads(data)["child-pid"])
    except (ValueError, KeyError, TypeError, OSError):
        return None


def _ended(first: int | None) -> bool:
    """Whether every process of the namespace has ended, waited for. bwrap itself may end a
    moment before them; the kernel reports the first process as ended only once it has reaped
    all the others."""
    if first is None:
        return False
    return bool(select.select([first], [], [], ENDED_S)[0])


def run(ns: Namespace, root: Path, sandbox: Path, plan: dict[str, Any], runtime: Path | None
        ) -> tuple[list[dict], bool]:
    """Run *plan* (``replay_inside.run``: features, ids, web, key) over *sandbox*, a copy of the
    checkout at *root*, in a new namespace: ``(its results, checked; whether all its processes have ended)``. Every process
    has been told to end when it returns or raises. Raises ``InsideFailed`` when it gave none."""
    cache = _cache_dir(root)
    net_parent = Path(tempfile.mkdtemp(prefix="swarm-feature-map-net-"))
    proc = first = None
    result_name, refused = "", []
    errors = tempfile.TemporaryFile()
    try:
        net = _net_folder(net_parent)
        proxy = PublicProxy(net / "proxy.sock")
        proxy.start()
        try:
            seccomp = _filter_pipe()
            info_r, info_w = os.pipe()
            try:
                cmd = ns.argv(sandbox, net, cache, seccomp, runtime)
                proc = process_group.spawn([cmd[0], "--info-fd", str(info_w), *cmd[1:]],
                                           stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                           stderr=errors, pass_fds=(info_w, seccomp), cwd="/",
                                           env=_BWRAP_ENV)
            finally:
                os.close(info_w)
                os.close(seccomp)
                if proc is not None:
                    first = _first_process(info_r)
                os.close(info_r)
            hang = threading.Timer(HANG_S, process_group.kill_group, (proc,), {"grace": 0})
            hang.daemon = True
            hang.start()
            try:
                proc.stdin.write((json.dumps({**plan, "mode": "run"}) + "\n").encode())
                proc.stdin.flush()
                while line := proc.stdout.readline(4096):
                    word, _, rest = line.decode("utf-8", "replace").strip().partition(" ")
                    if word == "prepared":
                        proxy.close()
                        proc.stdin.write(b"closed\n")
                        proc.stdin.flush()
                    elif word == "result":
                        result_name = rest
            except BrokenPipeError:
                pass                                  # it ended: no result, said below
            finally:
                hang.cancel()
        finally:
            refused = proxy.refused
            proxy.close()
            if proc is not None:
                process_group.kill_group(proc, grace=0)
        ended = _ended(first)
        if not _RESULT_NAME.fullmatch(result_name):
            errors.seek(0, os.SEEK_END)
            errors.seek(max(0, errors.tell() - 4096))
            tail = errors.read().decode("utf-8", "replace").strip().splitlines()[-3:]
            raise InsideFailed(f"the replay's namespace ended (exit {proc.returncode}) without a "
                               "result: " + " | ".join(tail)[:400])
        try:
            raw = json.loads(_read(sandbox / result_name))
        except (OSError, ValueError, RecursionError) as exc:
            raise InsideFailed(f"the replay's result could not be read: {exc}") from exc
        results = checked(raw, set(plan["ids"]), sandbox)
        for r in results:
            if refused and r["result"] == "not_run" and r["reason"] == "dependencies missing":
                r["error"] = (f"[the prepare steps' way out reaches public addresses only and "
                              f"refused: {'; '.join(refused)[:300]}] {r['error']}")[:1200]
        return results, ended
    finally:
        if first is not None:
            os.close(first)
        if proc is not None:
            for pipe in (proc.stdin, proc.stdout):
                try:
                    pipe.close()
                except OSError:
                    pass
        errors.close()
        shutil.rmtree(net_parent, ignore_errors=True)


def _read(path: Path) -> str:
    """A file of the sandbox folder itself, a link at its name not followed."""
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as fh:
        st = os.fstat(fh.fileno())
        if not stat.S_ISREG(st.st_mode) or st.st_size > _RESULT_MAX:
            raise OSError(f"{path.name} is not a regular file of a result's size")
        return fh.read(_RESULT_MAX).decode("utf-8")


def evidence_file(raw: Any, sandbox: Path) -> str | None:
    """The file *raw*, a path as the namespace names it, is outside: a regular file inside
    *sandbox* reached through real folders only; None for anything else (a link anywhere on the
    way, ``..``, a path of the machine). Called once the namespace has ended: nothing changes
    the folder any more."""
    if not isinstance(raw, str) or "\0" in raw:
        return None
    try:
        parts = PurePosixPath(raw).relative_to(inside.SANDBOX).parts
    except ValueError:
        return None
    if not parts or ".." in parts:
        return None
    path = Path(sandbox)
    try:
        raw.encode("utf-8")
        for i, part in enumerate(parts):
            path = path / part
            mode = path.lstat().st_mode
            if not (stat.S_ISREG(mode) if i == len(parts) - 1 else stat.S_ISDIR(mode)):
                return None
    except (OSError, ValueError):                  # ValueError: a name that is no text, or no file's
        return None
    return str(path)


def _text(value: Any, size: int) -> str:
    """*value* as text that can be written out (a lone surrogate cannot), at most *size* long."""
    return value[:size].encode("utf-8", "replace").decode("utf-8") if isinstance(value, str) else ""


def checked(raw: Any, ids: set[str], sandbox: Path) -> list[dict]:
    """The results the inside part wrote, as data from code that is not trusted: only the
    features asked for (*ids*), the known outcomes, the known fields in their own type and
    length, and evidence by ``evidence_file``. An entry that is none is left out."""
    out = []
    for r in raw if isinstance(raw, list) else []:
        if not isinstance(r, dict):
            continue
        feature, result = r.get("feature"), r.get("result")
        if not (isinstance(feature, str) and feature in ids and isinstance(result, str)
                and result in _RESULTS):
            continue
        entry = {"feature": feature, "result": result}
        for key, size in (("walk", 500), ("project", 40), ("reason", 200), ("error", 1200)):
            text = r.get(key)
            entry[key] = _text(text, size)
        seconds = r.get("duration_s")
        entry["duration_s"] = (float(seconds) if isinstance(seconds, (int, float))
                               and 0 <= seconds <= HANG_S else 0.0)
        found = r.get("evidence") if isinstance(r.get("evidence"), list) else []
        entry["evidence"] = [p for p in (evidence_file(e, sandbox) for e in found) if p]
        if r.get("retries") in (0, 1):                  # Playwright runs a walk at most twice
            entry["retries"] = int(r["retries"])
        if isinstance(r.get("last_status"), str):
            entry["last_status"] = _text(r["last_status"], 40)
        out.append(entry)
    return out
