"""Session state persistence for fast resume after daemon restart.

Persists the sdk_session_ids of live sessions (IDLE, STREAMING, WAITING_INPUT) to
disk every 60s (lifecycle loop) and on graceful shutdown. On startup,
``load_persisted_state()`` returns the mapping; SessionRouter injects
sdk_session_ids lazily at unit creation time, and the next spawn resumes the CLI's
own conversation with ``--resume``.

Design reference:
    Knowledge/Designs/2026-06-20-session-stability-graceful-degradation-design.md §2B

Key invariants (PE-reviewed):
- A session cut off mid-turn is persisted too. The CLI resumes an interrupted
  conversation intact: measured with CLI 2.1.301, a session SIGKILLed during a Bash
  call, and one SIGKILLed while a permission prompt was open, resumed with the same
  id and its transcript unchanged; the CLI added a "Tool call interrupted" result for
  the open call. Without the id the session came back from the database rebuild,
  which carries no tool results (the model could not quote an earlier command's
  output). COLD and DEAD units have no conversation of their own to persist.
- Atomic write via tmp+rename (crash-safe)
- Staleness check: discard if >24hr old (F9)
- File NOT deleted on read — next persist cycle overwrites atomically (crash-safe)
- Lazy injection at get_or_create_unit (not boot-time restore on empty dict)
- ``background: true`` on an entry: the session had background work of its CLI alive (an
  agent, a command, or a finished one it had not answered yet) when it was written. The
  work dies with the process, so the next start continues such a session
  (core/restart_continue). ``background_at``: the work's last sign of life (epoch
  seconds), so work silent for hours (a dev server beside an idle chat) is told from an
  agent that was busy. Both optional: a file without them, from an older version, loads
  the same and names no session.
"""

from __future__ import annotations

import json
import logging
import time
from pathlib import Path
from typing import Any, Dict, Optional

logger = logging.getLogger(__name__)

# Maximum age (seconds) before state file is considered stale and discarded.
MAX_STATE_AGE_SECONDS = 86400  # 24 hours


def persist_session_state(
    units: Dict[str, Any],
    state_file: Path,
    pending_ids: Optional[Dict[str, str]] = None,
    pending_background: Optional[Dict[str, float]] = None,
) -> int:
    """Persist live session metadata to disk for crash/restart recovery.

    Args:
        units: Dict of session_id → SessionUnit (or mock with same interface).
        state_file: Path to write the state JSON.
        pending_ids: Unconsumed cached sdk_session_ids (from router._persisted_sdk_ids).
            Merged into the output so sessions not yet re-opened survive a second restart.
        pending_background: those of them whose background work ended with an earlier
            restart and which were not continued yet, with its last sign of life (kept for
            the same reason).

    Returns:
        Number of sessions persisted.
    """
    from .session_unit import SessionState

    _RESUMABLE_STATES = (SessionState.IDLE, SessionState.STREAMING, SessionState.WAITING_INPUT)
    state: Dict[str, Any] = {
        "_persisted_at": time.time(),
    }

    count = 0
    for sid, unit in units.items():
        # A turn in progress (STREAMING / WAITING_INPUT) is persisted like an idle one:
        # --resume continues it with the interrupted tool call marked as not finished
        # (module docstring). COLD / DEAD units have no live conversation.
        if unit.state in _RESUMABLE_STATES and getattr(unit, "_sdk_session_id", None):
            health = getattr(unit, "_health_sensor", None)
            state[sid] = {
                "sdk_session_id": unit._sdk_session_id,
                "turn_count": health.turn_count if health else 0,
                "last_used": getattr(unit, "last_used", 0),
            }
            if getattr(unit, "has_background_work", False) is True:
                state[sid].update(_background(unit.background_sign_at()))
            count += 1

    # Merge unconsumed cached IDs for sessions not yet re-opened.
    # Without this, the first persist (overwrite semantics) would drop B,C
    # if only A was re-opened — losing their fast-resume on a second restart.
    if pending_ids:
        for sid, sdk_id in pending_ids.items():
            if sid not in state:  # live unit takes precedence
                state[sid] = {
                    "sdk_session_id": sdk_id,
                    "turn_count": 0,
                    "last_used": 0,
                }
                if pending_background and sid in pending_background:
                    state[sid].update(_background(pending_background[sid]))
                count += 1

    if count == 0:
        # Nothing to persist — don't write empty file
        return 0

    # Atomic write: tmp + rename (crash-safe)
    tmp_file = state_file.with_suffix(".tmp")
    try:
        state_file.parent.mkdir(parents=True, exist_ok=True)
        tmp_file.write_text(json.dumps(state, indent=2))
        tmp_file.rename(state_file)
    except OSError as exc:
        logger.warning("Failed to persist session state: %s", exc)
        tmp_file.unlink(missing_ok=True)
        return 0

    logger.debug("Persisted %d session state(s) to %s", count, state_file)
    return count


def _background(sign_at: float) -> Dict[str, Any]:
    return {"background": True, "background_at": sign_at}


def load_background_sessions(state_file: Path) -> Dict[str, float]:
    """The sessions the file says had background work alive -> its last sign of life
    (module docstring; 0 when not said). Read before ``load_persisted_state``, which judges
    the file's age and removes a broken one; a file that cannot be read names none."""
    try:
        state = json.loads(state_file.read_text())
    except (OSError, ValueError):
        return {}
    if not isinstance(state, dict):
        return {}
    out: Dict[str, float] = {}
    for sid, meta in state.items():
        if isinstance(meta, dict) and meta.get("background") is True and meta.get("sdk_session_id"):
            at = meta.get("background_at")
            out[sid] = float(at) if isinstance(at, (int, float)) and not isinstance(at, bool) else 0.0
    return out


def load_persisted_state(state_file: Path) -> Dict[str, str]:
    """Load persisted session state and return session_id → sdk_session_id mapping.

    This is the READ side of state persistence. Called once at startup by
    SessionRouter.__init__ to cache the mapping. Individual sessions get their
    sdk_session_id injected lazily when get_or_create_unit() is called.

    Design insight (PE review): The old ``restore_session_state(units, ...)``
    was broken because it iterated ``units`` which is EMPTY at boot (sessions
    are lazy-created). This function simply returns the mapping; the router
    injects at creation time.

    Args:
        state_file: Path to the persisted state JSON.

    Returns:
        Dict mapping session_id → sdk_session_id. Empty dict if file missing,
        corrupt, or stale (>24hr).
    """
    if not state_file.exists():
        # Clean up orphaned .tmp from interrupted writes (MEDIUM-2)
        state_file.with_suffix(".tmp").unlink(missing_ok=True)
        return {}

    # Parse file
    try:
        raw = state_file.read_text()
        state = json.loads(raw)
    except (json.JSONDecodeError, OSError) as exc:
        logger.warning("Corrupt session state file, discarding: %s", exc)
        state_file.unlink(missing_ok=True)
        return {}

    # PE F9: Staleness check — discard if >24hr old or missing timestamp
    persisted_at = state.pop("_persisted_at", None)
    if persisted_at is None:
        logger.warning("Session state file missing _persisted_at timestamp, discarding")
        state_file.unlink(missing_ok=True)
        return {}
    age_seconds = time.time() - persisted_at
    if age_seconds > MAX_STATE_AGE_SECONDS:
        logger.warning(
            "Session state file too old (%.1fh), discarding",
            age_seconds / 3600,
        )
        state_file.unlink(missing_ok=True)
        return {}

    # Extract session_id → sdk_session_id mapping
    result: Dict[str, str] = {}
    for sid, meta in state.items():
        sdk_id = meta.get("sdk_session_id") if isinstance(meta, dict) else None
        if sdk_id:
            result[sid] = sdk_id

    logger.info(
        "Loaded %d persisted session identities from state file (age=%.0fs)",
        len(result), age_seconds,
    )

    # Don't unlink — let the next persist_session_state() overwrite atomically.
    # Unlinking here creates a crash window: if daemon dies after unlink but
    # before any user reconnects, the persisted IDs (only in memory) are lost.
    # The staleness check (24hr) + atomic overwrite handle lifecycle safely.
    return result
