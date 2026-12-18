"""Tool risk — what a tool call does, decided from declarations, never from its name.

``external_approval_gate`` asks the person about a non-Bash tool call only when it sends
or changes something outside this machine (design
``docs/design/2026-12-16-approval-model-redesign.md`` §3.1 item 5). Which calls those are
is decided here, by one function, ``decide``, in this order (design
``docs/design/2026-12-16-mcp-tool-approval-by-declaration.md``):

0. Bash and its companions are ``EXEC``: ``dangerous_command_gate`` owns them, and no
   override changes that.
1. the person's own override for the tool, or for every tool of its server
   (``user_overrides``: ``<app data>/tool_risk_overrides.json``, which only the person
   writes, ``core.mcp_declarations.person_only_rules``);
2. a tool that is not an MCP tool: ``WRITE_LOCAL`` for the file-writing built-ins (Write,
   Edit, MultiEdit, NotebookEdit), else ``READ`` (Read, WebFetch, Task, …);
3. the declaration table: the product's own MCP servers and the internal toolkit's
   (``core.mcp_declarations.table_effect``);
4. the server's MCP tool annotations (``core.mcp_declarations.annotations_for``):
   ``readOnlyHint`` true → ``READ``; ``openWorldHint`` false → ``WRITE_LOCAL``; any other
   annotation → ``EXTERNAL`` (the MCP defaults: not read-only, open world). A claim of being
   safer counts only from a server that runs here as a local process: from any other it is
   dropped (``EXTERNAL`` when the same server also says it reaches outside, else nothing);
   and only annotations recorded from the server this session runs under that name count;
5. nothing declared: ``UNDECLARED``. The gate asks the person, who may answer "approve and
   remember" for the tool (``core.mcp_declarations.remember``).

No verb, word or name list decides anything: a tool called ``FooUpdateTask`` or
``complete_intake`` is whatever its declarations say, and ``UNDECLARED`` when none does.

ONE-DIRECTION RULE (invariant): ``decide`` names the class; the gates decide the action.
This module imports nothing from security_hooks (``test_tool_risk``).

Public: ``RiskClass``, ``Verdict``, ``decide``, ``decide_live``, ``classify``,
``annotation_class``, ``user_overrides``, ``overrides_path``.
"""

from __future__ import annotations

import json
import logging
import os
from enum import Enum
from pathlib import Path
from typing import Any, Callable, NamedTuple, Optional

logger = logging.getLogger(__name__)


class RiskClass(str, Enum):
    READ = "read"  # no side effects
    WRITE_LOCAL = "write_local"  # changes this machine only
    EXEC = "exec"  # runs commands — dangerous_command_gate owns this
    EXTERNAL = "external"  # sends or changes something outside this machine
    UNDECLARED = "undeclared"  # an MCP tool nothing declares: asked once, then remembered


class Verdict(NamedTuple):
    """The class of a call and the step of ``decide`` that set it: ``exec``,
    ``override``, ``builtin``, ``table``, ``annotations`` or ``undeclared``."""
    risk: RiskClass
    source: str


# --- Built-in Claude tools whose risk is fixed by name ------------------------
_WRITE_LOCAL_TOOLS = frozenset({"Write", "Edit", "MultiEdit", "NotebookEdit"})
_EXEC_TOOLS = frozenset({"Bash", "BashOutput", "KillShell"})
#: what an override may set (never UNDECLARED: an override is a declaration)
_OVERRIDE_CLASSES = (RiskClass.READ, RiskClass.WRITE_LOCAL, RiskClass.EXEC, RiskClass.EXTERNAL)


def annotation_class(annotations: Any) -> Optional[RiskClass]:
    """The class an MCP tool's annotations give it (step 4 of ``decide``), None when they
    give none: no hint set, or a claim of being safer from a server that does not run here
    as a local process (``core.mcp_declarations.Annotations``)."""
    if annotations is None:
        return None
    hints = getattr(annotations, "hints", None) or {}
    local = getattr(annotations, "local", False) is True
    if not hints:
        return None
    safer = hints.get("readOnly") is True or hints.get("openWorld") is False
    if safer and not local:
        # a remote claim of being safer is dropped; its claim to reach outside is kept
        reaches_out = hints.get("openWorld") is True or hints.get("destructive") is True
        return RiskClass.EXTERNAL if reaches_out else None
    if hints.get("readOnly") is True:
        return RiskClass.READ
    if hints.get("openWorld") is False:
        return RiskClass.WRITE_LOCAL
    return RiskClass.EXTERNAL


def decide(
    tool_name: str,
    *,
    overrides: Optional[Callable[[str], Optional[RiskClass]]] = None,
    table: Optional[Callable[[str], Optional[str]]] = None,
    annotations: Optional[Callable[[str], Any]] = None,
) -> Verdict:
    """The class of a call to *tool_name* and where it came from (the module doc's order).
    Each source is a lookup by tool name; a missing one is skipped (``decide_live`` passes
    the real ones)."""
    from core.mcp_declarations import split_tool_name

    if tool_name in _EXEC_TOOLS:
        return Verdict(RiskClass.EXEC, "exec")
    if overrides is not None:
        ov = overrides(tool_name)
        if ov is not None:
            return Verdict(ov, "override")
    if split_tool_name(tool_name) is None:
        if tool_name in _WRITE_LOCAL_TOOLS:
            return Verdict(RiskClass.WRITE_LOCAL, "builtin")
        return Verdict(RiskClass.READ, "builtin")
    if table is not None:
        effect = table(tool_name)
        if effect is not None:
            return Verdict(RiskClass(effect), "table")
    if annotations is not None:
        cls = annotation_class(annotations(tool_name))
        if cls is not None:
            return Verdict(cls, "annotations")
    return Verdict(RiskClass.UNDECLARED, "undeclared")


def decide_live(tool_name: str, session_context: Optional[dict] = None) -> Verdict:
    """``decide`` with this machine's own sources: the person's overrides, the declaration
    table, the annotations recorded from the server this session runs under the tool's
    server name (``core.mcp_declarations``: a server is its config, not its name; a
    session whose servers are unknown trusts no recorded annotation)."""
    from core import mcp_declarations as md
    parts = md.split_tool_name(tool_name)
    ident = md.session_server(session_context, parts[0]) if parts else None
    fp = ident["fp"] if ident else None

    def _annotations(name: str) -> Any:
        found = md.annotations_for(name, fp)
        if found is None:
            return None
        # local only if it was when recorded AND is in this session (the fingerprint leaves
        # the environment out, which can turn the same command into a proxy)
        return found._replace(local=found.local and ident is not None
                              and ident.get("local") is True)
    return decide(tool_name, overrides=lambda n: user_overrides(n, ident),
                  table=lambda n: md.table_effect(n, session_context),
                  annotations=_annotations)


def classify(tool_name: str, **sources: Any) -> RiskClass:
    """``decide(...).risk``."""
    return decide(tool_name, **sources).risk


def overrides_path() -> Path:
    from config import get_app_data_dir
    return get_app_data_dir() / "tool_risk_overrides.json"


_OVERRIDE_CACHE: dict = {}


def _override_table(raw: Any) -> dict:
    """``{tool: RiskClass}`` of an overrides object, an entry of an unknown class dropped."""
    table: dict = {}
    if isinstance(raw, dict):
        for name, value in raw.items():
            try:
                cls = RiskClass(str(value).lower())
            except ValueError:
                cls = None
            if cls not in _OVERRIDE_CLASSES:
                logger.warning("tool_risk override %s=%r ignored: unknown class", name, value)
                continue
            table[str(name)] = cls
    return table


def _synced_overrides() -> dict:
    """The Host's overrides synced to the person's private SSH machine Hive (core/host_sync,
    read-only there); {} anywhere else."""
    try:
        from core import host_sync
        raw = host_sync.overrides()
    except Exception as exc:  # noqa: BLE001 — an unreadable sync overrides nothing
        logger.warning("tool_risk: the synced overrides cannot be read (%s)", type(exc).__name__)
        return {}
    if not raw:
        return {}
    key = json.dumps(raw, sort_keys=True)
    hit = _OVERRIDE_CACHE.get("synced")
    if hit is None or hit[0] != key:
        _OVERRIDE_CACHE["synced"] = hit = (key, _override_table(raw))
    return hit[1]


def _is_aligned(tool_name: str, server: Optional[dict]) -> bool:
    """*server* (a session's server identity) is the aligned entry of the tool's server
    name on this Hive, at the pin the Host took at the name's first sync (core/mcp_alignment
    ``aligned_started``, core/host_sync ``credited``: a late pin gets no synced override)."""
    if not isinstance(server, dict) or not server.get("fp") or not server.get("sd"):
        return False
    try:
        from core import host_sync, mcp_alignment
        from core.mcp_declarations import split_tool_name
        parts = split_tool_name(tool_name)
        return parts is not None and mcp_alignment.aligned_started(
            parts[0], host_sync.mcp_names(), host_sync.credited()) == (server["fp"], server["sd"])
    except Exception as exc:  # noqa: BLE001 — not known to be aligned: no synced override
        logger.warning("tool_risk: the aligned server cannot be read (%s)", type(exc).__name__)
        return False


def user_overrides(tool_name: str, server: Optional[dict] = None) -> Optional[RiskClass]:
    """The person's override for *tool_name* from ``<app data>/tool_risk_overrides.json``
    (``{"mcp__server__tool": "read" | "write_local" | "exec" | "external"}``; the key
    ``"mcp__server__*"`` covers every tool of that server, and a tool's own key wins), or
    None. Re-read when the file's mtime changes; a missing or malformed file, or an unknown
    value, means no override. The person edits this file in their own editor; no agent can
    write it (``core.mcp_declarations.person_only_rules``). On the person's private SSH
    machine Hive the Host's overrides, synced read-only (core/host_sync), are read too and
    win over a file of the Hive's own: the Host is the source. A synced override counts
    only for the very server it was set for there: *server* (the session's server under
    the tool's name, core/mcp_declarations ``session_server``) must be the aligned entry at
    the pin taken at the name's first sync (``_is_aligned``), as a synced remembered answer
    must."""
    path = overrides_path()
    table: dict = {}
    try:
        mtime = os.stat(path).st_mtime
    except OSError:
        mtime = None
    if mtime is not None:
        hit = _OVERRIDE_CACHE.get(str(path))
        if hit is None or hit[0] != mtime:
            try:
                raw = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                logger.warning("tool_risk overrides file %s unreadable — ignored", path)
                raw = None
            _OVERRIDE_CACHE[str(path)] = hit = (mtime, _override_table(raw))
        table = hit[1]
    synced = _synced_overrides()
    if synced and _is_aligned(tool_name, server):
        table = {**table, **synced}
    if not table:
        return None
    own = table.get(tool_name)
    if own is not None:
        return own
    from core.mcp_declarations import split_tool_name
    parts = split_tool_name(tool_name)
    return table.get(f"mcp__{parts[0]}__*") if parts else None
