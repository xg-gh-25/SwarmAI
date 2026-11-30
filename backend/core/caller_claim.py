"""Which process may claim the person key: the installed SwarmAI app binary, nothing else.

``POST /api/caller/claim`` (``routers/caller.py``) hands the person key
(``core/caller_identity.py``) to the process on the other end of the request's TCP
connection only when all of these hold:

1. every process that holds the request's TCP connection is found (:func:`find_peer_pids`,
   process by process: a socket a process shares with a child it forked is held by both,
   and the system-wide listing names only one of them, so a process in the daemon's tree
   could otherwise talk through a socket an outside process also holds);
2. none of them is the daemon or one of its descendants (``in_backend_tree``): every agent
   CLI, job and script SwarmAI starts is in that tree;
3. the executable of every one of them, resolved to its real path, is the app:

   a. the daemon's launch parent, when that parent's executable is named ``swarmai``
      (Windows / Linux: the app spawns the backend as its child, so the app is the parent,
      never a descendant). Recorded once at start (:func:`record_launch_parent`);
   b. the main executable of a ``.app`` bundle whose ``Info.plist`` says
      ``CFBundleIdentifier`` = ``com.swarmai.desktop`` (macOS: the daemon runs under
      launchd, the app is a separate process);
   c. only in a source run of the daemon (not a frozen build), the debug shell of the same
      checkout, ``desktop/src-tauri/target/debug/swarmai`` (``npm run tauri dev``).

No setting or environment variable widens these rules (the agent can edit both). (A
Feature Map replay's own throwaway backend is given its person key by the replay instead,
``resource_monitor.replay_person_key``: never claimed, and only in that backend.) No app
running (a headless daemon, jobs before the app starts) means nobody can claim: no person
exists. A Hive daemon has no person key at all (the person there is the Hive web login).

Not defended (threat model tier 3: an agent that knows these internals, on the same OS
user, against ad-hoc signed builds that carry no team identity to check): code injected
into the real app process; a bundle the agent builds itself with SwarmAI's bundle
identifier in its ``Info.plist`` (rule b reads a file the user, and so the agent, can
write); in a source run, a debug shell the agent rebuilt in the checkout (rule c; there the
agent edits the daemon's own source anyway, so a source run is no boundary against it); and
a process in the daemon's tree that keeps its copy of the socket out of every descriptor
table while the holders are read (passing it to itself over a UNIX socket), since the
holder set is read at one moment and the reply goes to whoever reads the socket after it.
The enforcement step must not let a person caller decide anything a prompt-injected agent
must not decide until the claim proves the app's code (a signature with a team identity,
or a secret only the shipped shell holds).

Blocking (psutil): call through a thread pool, never on the event loop.

Public: ``check_claim``, ``find_peer_pids``, ``is_app_executable``, ``record_launch_parent``,
``APP_BUNDLE_ID``.
"""
from __future__ import annotations

import logging
import os
import plistlib
import sys
from pathlib import Path
from typing import Optional

import psutil

from core.inbox import caller as _peer
from core.inbox.caller import CallerRefused

logger = logging.getLogger(__name__)

#: The app's bundle identifier (desktop/src-tauri/tauri.conf.json ``identifier``).
APP_BUNDLE_ID = "com.swarmai.desktop"
#: The app's executable name, normalized (``SwarmAI``, ``SwarmAI.exe``, ``swarmai``,
#: ``swarm-ai`` all normalize to it).
APP_EXE_NAME = "swarmai"

_REPO_ROOT = Path(__file__).resolve().parents[2]

# The app executable that started this daemon (rule a), or None.
_launch_parent_exe: Optional[str] = None


def _norm_name(path: str) -> str:
    name = os.path.basename(path).lower()
    if name.endswith(".exe"):
        name = name[:-4]
    return name.replace("-", "").replace("_", "").replace(" ", "")


def _real(path: str) -> str:
    return os.path.normcase(os.path.realpath(path))


def record_launch_parent(parent_pid: Optional[int] = None) -> Optional[str]:
    """Remember the daemon's parent executable when it is the app (rule a). Called once at
    daemon start; returns what was recorded."""
    global _launch_parent_exe
    _launch_parent_exe = None
    try:
        exe = psutil.Process(os.getppid() if parent_pid is None else parent_pid).exe()
    except (psutil.Error, OSError, ValueError):
        return None
    if exe and _norm_name(exe) == APP_EXE_NAME:
        _launch_parent_exe = _real(exe)
    return _launch_parent_exe


def _bundle_app(exe: str) -> bool:
    """Rule b: ``<x>.app/Contents/MacOS/<exe>`` of the SwarmAI bundle."""
    p = Path(exe)
    macos = p.parent
    contents = macos.parent
    bundle = contents.parent
    if macos.name != "MacOS" or contents.name != "Contents" or bundle.suffix != ".app":
        return False
    try:
        with open(contents / "Info.plist", "rb") as f:
            info = plistlib.load(f)
    except (OSError, plistlib.InvalidFileException, ValueError):
        return False
    return (isinstance(info, dict) and info.get("CFBundleIdentifier") == APP_BUNDLE_ID
            and info.get("CFBundleExecutable") == p.name)


def _source_debug_shell(exe: str, frozen: bool) -> bool:
    """Rule c: in a source run only, this checkout's ``tauri dev`` shell."""
    if frozen:
        return False
    debug = _REPO_ROOT / "desktop" / "src-tauri" / "target" / "debug"
    return exe in {_real(str(debug / "swarmai")), _real(str(debug / "swarmai.exe"))}


def is_app_executable(exe: Optional[str], *, frozen: Optional[bool] = None) -> bool:
    """Whether *exe* (a peer's executable) is the installed SwarmAI app (rules a-c)."""
    if not exe:
        return False
    real = _real(exe)
    if _launch_parent_exe and real == _launch_parent_exe:
        return True
    if _bundle_app(os.path.realpath(exe)):
        return True
    return _source_debug_shell(real, bool(getattr(sys, "frozen", False)) if frozen is None else frozen)


def _peer_exe(pid: int) -> Optional[str]:
    try:
        return psutil.Process(pid).exe()
    except (psutil.Error, OSError):
        return None


def find_peer_pids(client, server) -> set[int]:
    """Every pid that holds the socket ``client`` connected to ``server`` (the request's two
    ends as the server sees them). Asked process by process: each process reports the
    sockets among its own descriptors, so a socket shared after a fork is reported by every
    holder (the system-wide listing reports one owner per socket). Processes whose sockets
    cannot be read are skipped."""
    want_local = (_peer._norm_ip(client[0]), int(client[1]))
    want_remote = (_peer._norm_ip(server[0]), int(server[1]))
    pids: set[int] = set()
    for proc in psutil.process_iter(["pid"]):
        try:
            conns = proc.net_connections(kind="tcp")
        except (psutil.AccessDenied, psutil.NoSuchProcess, psutil.ZombieProcess, OSError):
            continue
        for c in conns:
            if _peer._same(c.laddr, want_local) and _peer._same(c.raddr, want_remote):
                pids.add(proc.pid)
                break
    return pids


def check_claim(client, server) -> int:
    """Raise ``CallerRefused`` (``no_peer`` / ``backend_process`` / ``backend_descendant``
    / ``not_app``) unless every process holding the request's connection is the app outside
    the daemon's tree; returns the lowest holder pid."""
    if not client or not server or client[1] is None or server[1] is None:
        raise CallerRefused("no_peer")
    pids = find_peer_pids((str(client[0]), int(client[1])), (str(server[0]), int(server[1])))
    if not pids:
        raise CallerRefused("no_peer")
    for pid in sorted(pids):
        reason = _peer.in_backend_tree(pid)
        if reason:
            raise CallerRefused(reason)
        if not is_app_executable(_peer_exe(pid)):
            raise CallerRefused("not_app")
    return min(pids)
