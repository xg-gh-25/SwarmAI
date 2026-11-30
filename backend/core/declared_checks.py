"""declared_checks — which Bash calls are runs of a check a person declared.

A measurement is a system record, never text an agent, a tool or a web page can write:
the exit status of a Bash tool call itself (its ``is_error`` flag, set by the CLI from the
process exit, as the tool_result reaches the daemon), of a command that is a check a
Brain declares (the ``validations`` of every mode in a Brain's ``project-agent.yaml``).
A number printed in a tool's output, a JSON field of a WebFetch or MCP result, an
``echo`` of ``{"exit_code": 0}``: none of these is a measurement.

Which Brain: a tool result does not carry its session's project, so a command counts
when any Brain on this machine declares it (each Brain's file is read once and kept
until its mtime changes). Matching is ``swarm_out_results._runs``: the check runs as a
command of its own in the call (at its start or after a separator, past a wall-clock
cap or ``env``), not merely mentioned (``grep "pytest -q"``) or written into a heredoc.

Public: ``check_of``, ``observed_checks``, ``declared_checks``.
"""
from __future__ import annotations

import logging
import threading
from pathlib import Path
from typing import Any, Iterable, Mapping, Optional

logger = logging.getLogger(__name__)

_lock = threading.Lock()
# project-agent.yaml path -> (mtime_ns, size, [(id, command)])
_cache: dict[str, tuple[int, int, list[tuple[str, str]]]] = {}


def _brain_files() -> list[Path]:
    from config import get_swarmws
    projects = Path(get_swarmws()) / "Projects"
    try:
        return sorted(p / "project-agent.yaml" for p in projects.iterdir() if p.is_dir())
    except OSError:
        return []


def _checks_of_file(path: Path) -> list[tuple[str, str]]:
    from core.project_agent import load_project_agent
    from core.swarm_out_results import _norm
    view = load_project_agent(path.parent) or {}
    out: list[tuple[str, str]] = []
    for mode in view.get("modes") or []:
        for row in mode.get("validations") or []:
            cid, cmd = str(row.get("id") or "").strip(), _norm(row.get("command"))
            if cid and cmd and (cid, cmd) not in out:
                out.append((cid, cmd))
    return out


_LIST_TTL_S = 2.0
_listed: dict[str, Any] = {"at": -1e9, "checks": []}


def declared_checks() -> list[tuple[str, str]]:
    """``[(check id, command)]`` every Brain on this machine declares, in Brain order.
    Read again at most every ``_LIST_TTL_S`` (it is asked once per Bash tool result)."""
    import time
    now = time.monotonic()
    with _lock:
        if now - _listed["at"] < _LIST_TTL_S:
            return list(_listed["checks"])
    out = _read_declared()
    with _lock:
        _listed.update(at=now, checks=list(out))
    return out


def _read_declared() -> list[tuple[str, str]]:
    out: list[tuple[str, str]] = []
    for path in _brain_files():
        try:
            st = path.stat()
        except OSError:
            continue
        key = str(path)
        with _lock:
            hit = _cache.get(key)
        if hit is None or hit[0] != st.st_mtime_ns or hit[1] != st.st_size:
            try:
                checks = _checks_of_file(path)
            except Exception:  # noqa: BLE001 -- an unreadable Brain declares nothing
                logger.debug("declared_checks: %s unreadable", path, exc_info=True)
                checks = []
            with _lock:
                _cache[key] = (st.st_mtime_ns, st.st_size, checks)
        else:
            checks = hit[2]
        out.extend(c for c in checks if c not in out)
    return out


def check_of(command: Any, checks: Optional[Iterable[tuple[str, str]]] = None) -> Optional[str]:
    """The id of the declared check the Bash *command* runs, or None. *checks* defaults
    to every Brain's (``declared_checks``)."""
    from core.swarm_out_results import _norm, _runs
    if not isinstance(command, str) or not command.strip():
        return None
    line = "\n".join(_norm(x) for x in command.splitlines())
    for cid, cmd in (declared_checks() if checks is None else checks):
        if _runs(line, _norm(cmd)):
            return cid
    return None


def observed_checks(rows: Iterable[Mapping[str, Any]],
                    checks: Iterable[Mapping[str, Any]]) -> dict[str, str]:
    """``{check id: "pass" | "fail"}`` for each of *checks* (``[{"id", "command"}]``) that
    a Bash call in the transcript *rows* ran, by the exit status of its last such call
    (the tool_result's ``is_error``). A check no call ran is absent."""
    from core.session_inputs import tool_calls
    rows = list(rows)
    wanted = [(str(c.get("id")), str(c.get("command"))) for c in checks
              if isinstance(c, Mapping) and c.get("id") and c.get("command")]
    if not wanted:
        return {}
    calls = tool_calls(rows)
    out: dict[str, str] = {}
    for row in rows:
        content = row.get("content") if isinstance(row, Mapping) else None
        if not isinstance(content, list):
            continue
        for block in content:
            if not (isinstance(block, Mapping) and block.get("type") == "tool_result"
                    and isinstance(block.get("is_error"), bool)):
                continue
            name, command = calls.get(str(block.get("tool_use_id") or ""), ("", None))
            if name != "Bash":
                continue
            if isinstance(command, Mapping):
                command = command.get("command")
            cid = check_of(command, wanted)
            if cid is not None:
                out[cid] = "fail" if block["is_error"] else "pass"
    return out
