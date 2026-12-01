"""backend_bin — how product code runs the backend program and its bundled Python (design
docs/design/2026-10-24-swarmai-usable-by-anyone.md §3.2).

One rule for every place that used to spawn a system ``python``:

- ``backend_bin()`` — the backend program. Packaged: the frozen binary itself
  (``sys.executable``: on macOS the fixed ``runtime/active/SwarmAI-Agent``, elsewhere the
  copy in ``runtime/<version>/``; never resolved through the ``current`` pointer).
  Dev: the shim ``backend/bin/python-backend``, which runs the same entry point
  (``desktop_main.py``) with the checkout's venv.
- ``EXE_NAME`` / ``LEGACY_EXE_NAME`` — the packaged executable's file name, ``SwarmAI-Agent``
  (macOS lists a bare executable's privacy grants under it; it must never normalise to
  ``swarmai``, the app's name in ``core/caller_claim``), and the name builds before it used,
  ``python-backend``, which is only ever read: an install not yet updated, a ``previous/``
  rollback copy, the legacy ``daemon/`` dir, a session whose ``SWARM_BACKEND_BIN`` still
  names it, and the dev shim.
- ``backend_exe_in(d)`` — the backend executable in directory *d* (either name, the new one
  first), or None. Every reader that looks for it in a directory asks here.
- ``is_backend_program(word)`` — a program word whose basename is the backend program
  (either name, ``.exe`` optional, any case: macOS and Windows file systems ignore case).
- ``python_argv()`` — the argv prefix that runs a Python script / ``-m`` / ``-c``:
  packaged ``[<binary>, "py"]`` (no system Python needed), dev ``[sys.executable]``.
- ``py_command(*args)`` — ``[<backend program>, "py", *args]``, for commands stored as text
  (scheduled jobs): the same form packaged and in dev.
- ``bundled_path(*parts)`` — a file the program ships (``_MEIPASS`` / ``backend/``).
- ``export_backend_bin()`` — put ``SWARM_BACKEND_BIN`` into this process's environment so
  every child (agent sessions, scheduled jobs, MCP servers) inherits it. Called once at
  daemon startup.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

ENV = "SWARM_BACKEND_BIN"
EXE_NAME = "SwarmAI-Agent"
LEGACY_EXE_NAME = "python-backend"
#: the names to look for, the new one first; each also with ``.exe`` (Windows)
EXE_NAMES = (EXE_NAME, LEGACY_EXE_NAME)
_PROGRAM_KEYS = frozenset(n.casefold() for n in EXE_NAMES)
_SHIM = Path(__file__).resolve().parents[1] / "bin" / "python-backend"


def backend_exe_in(d: "Path | str") -> "Path | None":
    """The backend executable in *d*: ``SwarmAI-Agent[.exe]``, else ``python-backend[.exe]``
    from a build before the rename, else None."""
    base = Path(d)
    for name in EXE_NAMES:
        for candidate in (base / name, base / f"{name}.exe"):
            if candidate.is_file():
                return candidate
    return None


def is_backend_program(word: str) -> bool:
    """True when the basename of *word* (``/`` or ``\\`` separated) is the backend program."""
    base = word.replace("\\", "/").rsplit("/", 1)[-1].casefold()
    if base.endswith(".exe"):
        base = base[:-4]
    return base in _PROGRAM_KEYS


def is_frozen() -> bool:
    return bool(getattr(sys, "frozen", False))


def backend_bin() -> str:
    if is_frozen():
        return str(Path(sys.executable).resolve())
    return str(_SHIM)


def python_argv() -> "list[str]":
    if is_frozen():
        return [backend_bin(), "py"]
    return [sys.executable]


def py_command(*args: str) -> "list[str]":
    """``[<backend program>, "py", *args]`` — the same form packaged and in dev (P7)."""
    return [backend_bin(), "py", *args]


def bundled_path(*parts: str) -> Path:
    """A file this program ships (skills, scripts' data): under ``sys._MEIPASS`` when
    packaged, under ``backend/`` in dev."""
    base = Path(getattr(sys, "_MEIPASS", "")) if is_frozen() else Path(__file__).resolve().parents[1]
    return base.joinpath(*parts)


def export_backend_bin() -> str:
    value = backend_bin()
    os.environ[ENV] = value
    return value


__all__ = ["ENV", "EXE_NAME", "EXE_NAMES", "LEGACY_EXE_NAME", "backend_bin", "backend_exe_in",
           "bundled_path", "export_backend_bin", "is_backend_program", "is_frozen",
           "py_command", "python_argv"]
