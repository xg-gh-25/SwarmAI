"""Computer use: SwarmAI looks at and operates the person's Mac apps (design
``docs/design/2026-12-18-computer-use.md`` §3.1).

- ``server`` — the in-process MCP server ``swarm_computer`` (observe, act, type, press,
  act_confirmed, stop) and ``ComputerUse``, the state behind it;
- ``guards`` — the four checks every action passes (target denylist, foreground lease,
  frontmost check, the send / delete / pay / sign-in rule), all deterministic;
- ``backends`` — the execution backend interface; ``backends.peekaboo`` the macOS one, at
  a pinned version installed into ``<app data>/computer_use/<pin>/``;
- ``commands`` — the peekaboo subcommands a Bash command may run (the rest send input
  and ``dangerous_command_gate`` refuses them).

Where it runs (``offered``): a session that gets the UI tool (``prompt_builder.
offers_ui_tool``: the owner's desktop sessions, never a channel session or an unattended
automatic run), on a backend that runs on macOS and is not a Hive (a Hive or Elastic
Workers machine has no person at its screen and none of their apps), when the person has
turned Computer use on in Capabilities (``enabled_in``).

The ``computer_lease`` event ``{type: "computer_lease", state: "active" | "ended", app,
session_id}`` goes out on the session's event stream (``core.session_events``, outside any
turn); ``POST /api/computer/stop`` (``routers/computer.py``) is the person's Stop.

Public: ``SERVER_NAME``, ``CATALOG_ID``, ``offered``, ``available_here``, ``enabled_in``,
``controller``, ``get_computer_mcp_server``, ``lease_holder``, ``user_stop``, ``is_stopped``,
``on_person_message``, ``on_turn_end``, ``confirmation``, ``decided``, ``switch_path``,
``set_switch``, ``switch_on``, ``ACT_CONFIRMED_TOOL``.
"""
from __future__ import annotations

import asyncio
import logging
import re
import sys
from pathlib import Path
from typing import Any, Optional

from .server import ACT_CONFIRMED, SERVER_NAME, ComputerUse

logger = logging.getLogger(__name__)

#: the Capabilities catalog entry that turns computer use on (desktop/resources/mcp-catalog.json)
CATALOG_ID = "computer-use"
ACT_CONFIRMED_TOOL = f"mcp__{SERVER_NAME}__{ACT_CONFIRMED}"

_CONTROLLER: Optional[ComputerUse] = None


def _system() -> str:
    return sys.platform


def available_here() -> bool:
    """This backend can operate a screen: it runs on macOS and is not a Hive (a resident
    Hive, an SSH machine's or an Elastic Workers microVM all run ``SWARMAI_MODE=hive``)."""
    from core.app_role import is_worker
    return _system() == "darwin" and not is_worker()


def switch_path() -> Path:
    """The person's switch (``mcp_declarations.PERSON_ONLY_FILES``): written only by the
    person's enable of the Computer use entry (``routers/mcp.update_catalog_entry``, after
    its catalog write; installing writes nothing), removed when the entry is turned off;
    every chat session's file tools are denied it and Bash naming it is refused."""
    from config import get_app_data_dir
    return Path(get_app_data_dir()) / "computer_use_switch.json"


def set_switch(on: bool, *, by: str) -> None:
    """Turn the person's switch on (*by* must be ``person``) or off (anyone)."""
    path = switch_path()
    if not on:
        path.unlink(missing_ok=True)
        return
    if by != "person":
        raise ValueError("only the person turns Computer use on")
    import json
    import time
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps({"on": True, "by": "person",
                               "at": time.strftime("%Y-%m-%dT%H:%M:%S%z")}), encoding="utf-8")
    tmp.replace(path)


def switch_on() -> bool:
    import json
    try:
        raw = json.loads(switch_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    return isinstance(raw, dict) and raw.get("on") is True and raw.get("by") == "person"


def enabled_in(workspace: Path) -> bool:
    """The person turned Computer use on in Capabilities: its entry in the catalog layer
    is enabled and runs on this platform, and the person's own switch is on
    (``switch_on``: the catalog is a workspace file an agent's tools can edit, the switch
    is not). A dev-layer entry of the same id does not turn it on."""
    try:
        from core.mcp_config_loader import get_mcp_file_paths, merge_layers, read_layer
        cat, _dev = get_mcp_file_paths(Path(workspace))
        entries = merge_layers(read_layer(cat, default_enabled=False), [])
    except Exception:  # noqa: BLE001 — unreadable: not on
        logger.warning("computer_use: the catalog could not be read", exc_info=True)
        return False
    listed = any(isinstance(e, dict) and e.get("id") == CATALOG_ID
                 and e.get("connection_type") == "builtin" for e in entries)
    return listed and switch_on()


def offered(ui_tool_offered: bool, workspace: Path) -> bool:
    """Whether a session gets ``swarm_computer`` (module doc)."""
    return bool(ui_tool_offered) and available_here() and enabled_in(workspace)


def _hub_publish(session_id: str, event: dict) -> None:
    from core import session_events
    session_events.hub().publish(session_id, event, turn_id="")


def controller() -> ComputerUse:
    """The process's one controller (one screen, one lease)."""
    global _CONTROLLER
    if _CONTROLLER is None:
        from .backends import default_backend
        _CONTROLLER = ComputerUse(default_backend(), _hub_publish, was_stopped=is_stopped)
    return _CONTROLLER


def get_computer_mcp_server(session_context: dict):
    """The ``swarm_computer`` SDK server for the session *session_context* names, or None
    when the SDK is unavailable."""
    try:
        from .server import build_server
        return build_server(controller(), session_context)
    except Exception as exc:  # noqa: BLE001 — never break the session over the tool
        logger.warning("swarm_computer unavailable: %s", exc)
        return None


# ── the person's Stop, kept across a restart ─────────────────────────────────
# One marker file per stopped session, there until the person writes in it: a restart
# forgets the controller, never their Stop. Its being there is the whole fact, so there is
# nothing to parse, and one session's Stop never rewrites another's.

_SID_RE = re.compile(r"[A-Za-z0-9_-]{1,80}")


def _stop_marker(session_id: str) -> Optional[Path]:
    """In a directory no agent writes (``core.mcp_declarations.person_only_paths``)."""
    from config import get_app_data_dir
    from core.mcp_declarations import COMPUTER_USE_STOPS
    if not _SID_RE.fullmatch(session_id or ""):
        return None
    return Path(get_app_data_dir()) / COMPUTER_USE_STOPS / session_id


def _keep_stop(session_id: str) -> None:
    """Write the session's marker. Blocking."""
    marker = _stop_marker(session_id)
    if marker is None:
        return
    try:
        marker.parent.mkdir(parents=True, exist_ok=True)
        marker.touch()
    except OSError as exc:
        logger.warning("computer_use: the person's Stop will not outlive a restart (%s)", exc)


def _lift_stop(session_id: str) -> None:
    """Remove the session's marker (one unlink; on the event loop, so that it is ordered
    with the controller's own state)."""
    marker = _stop_marker(session_id)
    try:
        if marker is not None:
            marker.unlink(missing_ok=True)
    except OSError as exc:
        logger.warning("computer_use: the person's Stop of %s could not be lifted for good (%s)",
                       session_id, exc)


def is_stopped(session_id: str) -> bool:
    """Whether the person stopped the session's computer use and has not written in it
    since. A marker that cannot be checked counts as one."""
    marker = _stop_marker(session_id)
    try:
        return marker is not None and marker.exists()
    except OSError:
        return True


def lease_holder():
    """The current lease (``guards.Lease``: app, session_id), None when none."""
    return _CONTROLLER.lease_holder() if _CONTROLLER is not None else None


async def user_stop(session_id: Optional[str] = None) -> Optional[str]:
    """The person's Stop (``POST /api/computer/stop``)."""
    if _CONTROLLER is None:
        return None
    lease = _CONTROLLER.lease_holder()
    sid = session_id or (lease.session_id if lease is not None else None)
    if not sid:
        return None
    try:
        return await _CONTROLLER.user_stop(sid)     # in force before its first await
    finally:
        # then for a restart, off the loop: the Stop itself never waits for a disk
        await asyncio.to_thread(_keep_stop, sid)
        if not _CONTROLLER.stop_holds(sid):
            _lift_stop(sid)                         # the person wrote meanwhile


def on_person_message(session_id: Optional[str]) -> None:
    """The person wrote to *session_id* (``session_router.run_conversation`` with
    ``input_origin == "person"``): their computer-use Stop is lifted."""
    if not session_id:
        return
    _lift_stop(session_id)
    if _CONTROLLER is not None:
        _CONTROLLER.on_person_message(session_id)


_PENDING: set = set()


def on_turn_end(session_id: Optional[str]) -> None:
    """The session's turn ended: its lease (if any) is ended on a task of its own, so the
    turn's own cleanup never waits for it or is cut short by it."""
    if _CONTROLLER is None or not session_id:
        return

    async def end() -> None:
        try:
            await _CONTROLLER.on_turn_end(session_id)
        except Exception:  # noqa: BLE001 — a turn's end never fails over this
            logger.warning("computer_use: ending the lease at turn end failed", exc_info=True)
    try:
        task = asyncio.get_running_loop().create_task(end())
    except RuntimeError:
        return
    _PENDING.add(task)
    task.add_done_callback(_PENDING.discard)


def confirmation(session_id: Optional[str], tool_input: Any,
                 tool_use_id: Optional[str]) -> tuple[Optional[str], Optional[str]]:
    """``external_approval_gate`` before an ``act_confirmed`` call: (refusal, card). A
    refusal denies the call without asking the person (it would be refused anyway); the
    card names the element as the last observe recorded it, kept under *tool_use_id*
    (``ComputerUse.confirmation``)."""
    if _CONTROLLER is None or not session_id:
        return "Refused: observe the app first: there is nothing to show the person yet.", None
    return _CONTROLLER.confirmation(session_id, tool_input, tool_use_id)


def decided(session_id: Optional[str], tool_use_id: Optional[str], approved: bool) -> None:
    """The person's answer on an ``act_confirmed`` card (``external_approval_gate``)."""
    if _CONTROLLER is not None and session_id and tool_use_id:
        _CONTROLLER.decided(session_id, tool_use_id, approved)
