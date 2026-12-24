"""An internal toolkit update reaches the next session, with no restart and no bind.

The internal toolkit (``core.internal_toolkit``) is updated outside SwarmAI (a pull of its
directory), and two copies of it lag behind until something re-runs them:

- an internal Brain's copies of the toolkit's manifest skills and gates
  (``core.internal_provisioning.provision``), which ran only when a repository was bound;
- the workspace projection ``.claude/skills/`` the CLI reads (``ProjectionLayer``), which ran
  only at boot and after a Brain install or delete.

A Brain's copy also shadows the toolkit's own skill in the projection (the ``ddd`` tier wins),
so a stale copy kept every new session on the old skill until the next bind.

``ensure_current`` closes that: it hashes what the toolkit holds (its skills, its gates and its
manifest) and compares the digest with the one applied last (``STATE`` in the app data dir).
When they differ it provisions every internal Brain (``classify_project`` says ``internal``),
re-projects the workspace skills and records the digest. ``SessionUnit._spawn`` calls it before
every process start, so the session that starts after an update sees the update. Unchanged:
one hash of a few small directories, nothing written.

The digest is recorded even when a Brain's provisioning failed (logged): a failure that holds
for this toolkit (a manifest it cannot use) would otherwise repeat the whole refresh on every
spawn; a new toolkit is a new digest and tries again. Inert on a Hive (``app_role.is_worker``):
a Hive's Brains and their skills come from the Host. No toolkit: nothing.

Public: ``STATE``, ``toolkit_digest()``, ``ensure_current(workspace)``.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import os
from pathlib import Path
from typing import Optional

from core import executors

logger = logging.getLogger(__name__)

#: the digest of the toolkit last applied, in the app data dir
STATE = "internal-toolkit-applied.json"

_lock: Optional[asyncio.Lock] = None


def _state_path() -> Path:
    from config import get_app_data_dir
    return Path(get_app_data_dir()) / STATE


def toolkit_digest() -> Optional[str]:
    """sha256 over the toolkit's skills tree, gates tree and manifest bytes; None when no
    toolkit is installed. Raises ``OSError`` for a file that cannot be read."""
    from core import internal_toolkit as tk
    from core.internal_provisioning import tree_hash
    if not tk.installed():
        return None
    h = hashlib.sha256()
    for name, d in (("skills", tk.skills_dir()), ("gates", tk.gates_dir())):
        h.update(f"{name}\0{tree_hash(d) if d.is_dir() else '-'}\0".encode())
    manifest = tk.toolkit_dir() / tk.MANIFEST
    h.update(manifest.read_bytes() if manifest.is_file() else b"-")
    return h.hexdigest()


def _unapplied() -> Optional[str]:
    """The installed toolkit's digest when it is not the one applied last; None when there is
    nothing to do (a Hive, no toolkit, already applied). Blocking."""
    from core.app_role import is_worker
    if is_worker():
        return None
    digest = toolkit_digest()
    return None if digest is None or digest == _applied() else digest


def _applied() -> Optional[str]:
    try:
        value = json.loads(_state_path().read_text(encoding="utf-8")).get("digest")
    except (OSError, ValueError, AttributeError):
        return None
    return value if isinstance(value, str) else None


def _record(digest: str) -> None:
    p = _state_path()
    tmp = p.with_name(p.name + ".tmp")
    tmp.write_text(json.dumps({"digest": digest}), encoding="utf-8")
    os.replace(tmp, p)


def _provision_internal_brains(workspace: Path) -> list[str]:
    """Provision every internal Brain under ``<workspace>/Projects``; one line per change, a
    Brain that fails is logged and the others go on."""
    from core.ddd_bindings import classify_project
    from core.ddd_paths import ddd_write_path
    from core.internal_provisioning import provision
    out: list[str] = []
    projects = workspace / "Projects"
    try:
        brains = sorted(p for p in projects.iterdir() if p.is_dir() and not p.name.startswith("."))
    except OSError:
        return out
    for brain in brains:
        if classify_project(brain) != "internal":
            continue
        try:
            out += [f"{brain.name}: {line}" for line in provision(brain, ddd_write_path(brain, "capabilities"))]
        except Exception as exc:  # noqa: BLE001 — one Brain's failure never stops the others
            logger.error("internal toolkit refresh: provisioning %s failed: %s", brain.name, exc)
    return out


async def ensure_current(workspace: Path) -> bool:
    """Bring the internal Brains' copies and the workspace projection in step with the
    installed toolkit when it changed since the last refresh. True when a refresh ran. Never
    raises: a failure is logged and the session starts as it would have.

    It waits for a skill refresh in progress (at boot, after a Brain install), so the process
    about to start does not read ``.claude/skills/`` while that one copies. A refresh that
    begins after this check is not waited for."""
    global _lock
    try:
        if _lock is None:
            _lock = asyncio.Lock()
        async with _lock:                     # one refresh at a time; a spawn that waited sees it done
            from core.projection_layer import refresh_lock, refresh_workspace_skills
            async with refresh_lock():
                digest = await executors.run_in("skills", _unapplied)
            if digest is None:
                return False
            # not on 'skills': it may wait for a Brain's run lock another process holds
            lines = await executors.run_in("io", _provision_internal_brains, Path(workspace))
            await refresh_workspace_skills(Path(workspace), why="internal toolkit update")
            await executors.run_in("skills", _record, digest)
        for line in lines:
            logger.info("internal toolkit refresh: %s", line)
        return True
    except Exception as exc:  # noqa: BLE001 — a refresh never stops a session from starting
        logger.error("internal toolkit refresh failed: %s", exc)
        return False
