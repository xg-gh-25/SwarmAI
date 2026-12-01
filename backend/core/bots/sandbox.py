"""The sandbox a Bot's measure scripts run in (design 2026-11-27-bots §15 item 7: an
isolated run that reads no ``data.db``).

A measure script is code the person accepted by its hash (``store.accept``), but it runs
unattended, on every wake, as the person's own user. So where the product's sandbox
exists it runs inside it, on the same tools the Claude CLI sandbox of the product's agent
jobs is built on (``jobs.executor._sandbox_unavailable``): ``sandbox-exec`` on macOS,
bubblewrap (``bwrap``) on Linux:

- **no network** (macOS ``(deny network*)``; Linux a new network namespace);
- **reads** of the Bot's own folder, the interpreter and the system's libraries only
  (Linux: nothing else is mounted; macOS: a ``(deny default)`` profile that allows
  reading only those and the system paths an interpreter starts from);
- **writes** to a fresh temp dir only (``HOME`` and ``TMPDIR`` point there), removed after
  the run;
- **no other program**: macOS allows executing the interpreter alone, and no Apple Events,
  no mach services and no fork (so ``open`` cannot hand anything to LaunchServices);
  Linux runs in its own PID namespace that dies with the run;
- the interpreter: the base Python, run isolated (``-I``) with an allowlist of the
  environment (the standard library only, never the backend's own packages); in the
  packaged app, which has no separate Python, the app's own binary (``py -``), with its
  bundle mounted read-only.

The test that proves the isolation runs only where the sandbox exists (a Mac, or Linux
with bubblewrap); a profile too strict for the interpreter to start makes the script
give no number (the safe side), so that test also asserts a script does give one.

``wrap`` gives the command, or None where there is no sandbox (Windows; Linux without
bubblewrap; macOS without ``sandbox-exec``): the script then runs as before (an allowlist
of the environment, ``python -I``, no sandbox), and ``availability`` says why, which the
enable and accept forms show (``executor.measure_sandbox``, ``drafts.draft_view``).

Public: ``availability``, ``wrap``, ``interpreter``, ``command``.
"""
from __future__ import annotations

import os
import platform
import shutil
import sys
from pathlib import Path
from typing import Optional

#: the system files a Linux interpreter needs to start, mounted read-only when present
_LINUX_SYSTEM = ("/usr", "/bin", "/sbin", "/lib", "/lib64", "/lib32", "/etc/ld.so.cache",
                 "/etc/ld.so.conf", "/etc/ld.so.conf.d", "/etc/localtime", "/etc/alternatives")


def _system() -> str:
    return platform.system()


def _which(name: str) -> Optional[str]:
    found = shutil.which(name)
    if found:
        return found
    fixed = Path("/usr/bin") / name
    return str(fixed) if fixed.is_file() and os.access(fixed, os.X_OK) else None


def availability() -> tuple[bool, str]:
    """``(True, what)`` when measure scripts run sandboxed here, else ``(False, why)``."""
    system = _system()
    if system == "Darwin":
        return (True, "sandbox-exec") if _which("sandbox-exec") else \
            (False, "macOS has no sandbox-exec on this machine")
    if system == "Linux":
        return (True, "bubblewrap") if _which("bwrap") else \
            (False, "this Linux machine has no bubblewrap (bwrap), the sandbox the product uses")
    return False, f"the product has no sandbox for measure scripts on {system or 'this system'}"


def _frozen() -> bool:
    return bool(getattr(sys, "frozen", False))


def interpreter() -> str:
    """The program a script runs with: the base interpreter (its real path: no venv, no
    link), or the packaged app's own binary."""
    return os.path.realpath(sys.executable)


def command() -> list[str]:
    """The command that runs a script given on stdin (module docstring): ``python -I -``,
    or in the packaged app ``<binary> py -`` (its ``py`` command, desktop_main)."""
    if _frozen():
        return [interpreter(), "py", "-"]
    return [interpreter(), "-I", "-"]


def _python_roots() -> list[str]:
    if _frozen():
        roots = {os.path.dirname(interpreter())}
        bundle = getattr(sys, "_MEIPASS", None)
        if bundle:
            roots.add(os.path.realpath(bundle))
        return sorted(roots)
    roots = {os.path.realpath(p) for p in (sys.base_prefix, sys.base_exec_prefix)}
    roots.add(os.path.dirname(os.path.dirname(interpreter())))
    return sorted(roots)


def _sbpl(path: str) -> str:
    return '"' + path.replace("\\", "\\\\").replace('"', '\\"') + '"'


#: what a macOS interpreter reads to start: the system's frameworks, libraries and dyld
#: cache, its locale data, a few devices, and the root directory itself (the literal "/",
#: not what is under it: without it the interpreter aborts at start, SIGABRT, no output,
#: measured on macOS 26)
_DARWIN_SYSTEM = ("/System", "/usr/lib", "/usr/share", "/private/var/db/dyld",
                  "/private/var/db/timezone", "/Library/Apple/System")
_DARWIN_FILES = ("/", "/dev/null", "/dev/urandom", "/dev/random", "/private/etc/localtime",
                 "/etc/localtime", "/dev/dtracehelper")


def _profile(folder: str, tmp: str, hidden: list[str]) -> str:
    """The macOS profile, one rule per line (the last matching rule wins): nothing is
    allowed but reading the Bot's folder, the interpreter and the system's files, writing
    the temp dir and executing the interpreter (module docstring). *hidden*: the person's
    home, the app data and the workspace, denied again after the system paths (a system
    path is never one of them, but a Python root may sit inside the home: it is allowed
    again last)."""
    roots = _python_roots()

    def paths(items, kind="subpath"):
        return " ".join(f"({kind} {_sbpl(p)})" for p in items)
    lines = [
        "(version 1)",
        "(deny default)",
        "(deny network*)",
        "(allow file-read-metadata)",
        "(allow sysctl-read)",
        "(allow process-info* (target self))",
        "(allow signal (target self))",
        "(allow process-exec " + paths([interpreter()], "literal") + ")",
        "(allow file-map-executable " + paths([*_DARWIN_SYSTEM, *roots]) + ")",
        "(allow file-read* " + paths(_DARWIN_SYSTEM) + " " + paths(_DARWIN_FILES, "literal") + ")",
        "(deny file-read* " + paths(hidden) + ")",
        "(allow file-read* " + paths([folder, tmp, *roots]) + ")",
        "(allow file-write* " + paths([tmp]) + ' (literal "/dev/null"))',
    ]
    return "\n".join(lines) + "\n"


def wrap(command: list[str], folder: Path, tmp: Path, env: dict[str, str]) -> Optional[list[str]]:
    """*command* (the interpreter and its arguments) run in the sandbox for a script of the
    Bot folder *folder*, writing only to *tmp*; None where there is no sandbox."""
    ok, _why = availability()
    if not ok:
        return None
    folder_s, tmp_s = os.path.realpath(folder), os.path.realpath(tmp)
    if _system() == "Darwin":
        from config import get_app_data_dir, get_swarmws
        hidden = sorted({os.path.realpath(os.path.expanduser("~")),
                         os.path.realpath(get_app_data_dir()), os.path.realpath(get_swarmws())})
        return [_which("sandbox-exec") or "sandbox-exec", "-p", _profile(folder_s, tmp_s, hidden),
                *command]
    argv = [_which("bwrap") or "bwrap", "--unshare-all", "--die-with-parent", "--new-session",
            "--clearenv"]
    for path in _LINUX_SYSTEM:
        if os.path.exists(path):
            argv += ["--ro-bind", path, path]
    for root in _python_roots():
        if not any(root == s or root.startswith(s + "/") for s in _LINUX_SYSTEM):
            argv += ["--ro-bind", root, root]
    argv += ["--proc", "/proc", "--dev", "/dev",
             "--ro-bind", folder_s, folder_s, "--bind", tmp_s, tmp_s, "--chdir", folder_s]
    for key, value in sorted(env.items()):
        argv += ["--setenv", key, value]
    return [*argv, *command]
