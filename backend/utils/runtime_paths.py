"""runtime_paths — where the deployed backend lives (design
docs/design/2026-10-24-swarmai-usable-by-anyone.md §3.1; the fixed path:
docs/design/2026-11-30-macos-backend-identity.md D1).

The desktop app (src-tauri/src/runtime_deploy.rs) and dev tooling (scripts/daemon-lib.sh)
deploy the backend under ``<app data>/runtime/``. On macOS it runs from the one fixed dir
``runtime/active/`` (macOS keeps a privacy grant under the executable's path), with
``runtime/current`` naming the version in it; on Windows and Linux it runs from
``runtime/<version>/``, the version ``current`` names. The launchd wrapper picks the same
dir in the same order: ``active/``, then ``<current>/``, then the legacy single location
``<app data>/daemon/``. On Windows the runtime root is ``%LOCALAPPDATA%/SwarmAI/runtime``,
as in the Rust code. This module is the Python side of that one rule.

Public: ``runtime_root``, ``current_version``, ``current_backend_dir``.
"""
from __future__ import annotations

import os
import re
import sys
from pathlib import Path

_VERSION_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9.+_-]{0,63}$")
# names in the runtime root that are not versions (runtime_deploy.rs RESERVED)
_RESERVED = frozenset({"active", "previous", "current", "failed"})


def _app_data() -> Path:
    from config import get_app_data_dir
    return get_app_data_dir()


def runtime_root() -> Path:
    """Where the app deploys the backend: ``<app data>/runtime``; on Windows
    ``%LOCALAPPDATA%/SwarmAI/runtime``, the same root as ``runtime_deploy::runtime_root``."""
    if sys.platform == "win32":
        base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
        return Path(base) / "SwarmAI" / "runtime"
    return _app_data() / "runtime"


def current_version() -> "str | None":
    try:
        text = (runtime_root() / "current").read_text(encoding="utf-8").strip()
    except OSError:
        return None
    return text if _VERSION_RE.match(text) and text not in _RESERVED else None


def _has_backend(d: Path) -> bool:
    # either executable name (utils.backend_bin: a copy from before the rename still runs)
    from utils.backend_bin import backend_exe_in
    return backend_exe_in(d) is not None


def current_backend_dir() -> Path:
    """The directory of the backend the daemon runs: ``runtime/active/`` when it holds an
    executable, else ``runtime/<current>/`` when that does, else the legacy ``daemon/``."""
    active = runtime_root() / "active"
    if _has_backend(active):
        return active
    version = current_version()
    if version:
        d = runtime_root() / version
        if _has_backend(d):
            return d
    return _app_data() / "daemon"
