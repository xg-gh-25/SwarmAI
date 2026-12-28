"""A chat that worked when SwarmAI stopped goes on by itself after the restart (an update,
a rebuild, a crash).

Two steps, both run by the backend that owns the data directory (``should_run``):

**1. ``plan(router)``**, awaited in the lifespan before any turn can start. It closes each
turn the last process left open with the ``daemon_stopped`` outcome (core/turn_outcome),
read and written by core/hive_boot's own functions, and picks what to continue. A turn a
graceful shutdown cut already ended so (``SessionRouter.disconnect_all``). A Hive's orders
are not looked at: core/hive_boot closes those and their dispatcher decides. Which
sessions are read: those with a row written since the last process started
(``STATE_FILE`` keeps the start of the last boot that finished this step), so a turn left
open is closed however long SwarmAI was off, and an old conversation is never touched.
Also open, beyond what hive_boot reads: a turn the CLI started by itself (it answers a
background agent, has no user row, and follows a turn that ended).

**2. ``run(router, ready)``**, a task of its own once the server answers. For each picked
session one system message (``core/swarm_hub.send_message``: never steered, idempotent by a
client id made from the session and the cut turn's outcome row), so the session resumes
with ``--resume`` and continues. One after another: the next one starts when the one
before runs its process, and only while memory leaves room for one more session after it
(the person's own next message); without that room it waits for a continuation to end.
Everything goes through the router's normal admission. A send that fails is logged and the
session stays stopped, with Continue on its card. Nothing is retried.

What is continued: a cut turn, and a session whose turn had ended while background work of
its CLI was still alive (``background`` in session_state.json). What is not (``Skip``):

- ``person_first`` — the person (or anything else) wrote in the session or started a turn
  in it since the start; checked in the plan and again right before the send;
- ``stopped`` — the turn carries the person's Stop, or they stopped the session's computer
  use and have not written since (core/computer_use ``is_stopped``);
- ``closed`` — the session was deleted, or no open tab shows it (``open_tabs.json``;
  a list that cannot be read closes nothing);
- ``continued`` — the turn is itself such a continuation, or wakes alone came after one: one
  automatic continuation per message, so no restart loop;
- ``old`` — it last wrote more than ``CONTINUE_WITHIN_S`` before this start; background
  work: neither its turn wrote nor it gave a sign of life since (a dev server silent
  beside an idle chat is old, an agent that was busy is not);
- ``ended`` — the turn has an ending of its own (an error, a crash, a Stop, a completed
  turn with no background work), or it was over before it started
  (``metadata.not_started``);
- ``order`` — a session of a Hive's order (above), not even closed here: one an order
  names, or whose own record says it was dispatched. A Hive with an order that does not
  read continues nothing;
- ``waits`` — it waits on a pipeline decision, which survives the restart;
- ``channel``, ``unattended`` — a channel's session, and one the person never wrote in (a
  Bot, a job, a hidden or judge session), except the Swarm Out session, whose work the
  person dispatches with a click. Each has its own recovery.

While a session waits for its continuation, a Swarm Out wake leaves it alone
(``waiting``, asked by core/swarm_out_wake ``_idle``): the continuation's own turn carries
the digest of its runs, so one restart is one turn.

The message's row carries ``metadata.origin = "restart"``; the chat shows it as one system
line. Every decision here is made from stored facts: rows, ids, times. No model is asked.

Public: ``should_run``, ``plan``, ``run``, ``waiting``, ``CONTINUE_WITHIN_S``, ``MARKER``,
``Cut``, ``Skip``.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import os
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Awaitable, Callable, Mapping, Optional

from core import hive_boot

logger = logging.getLogger(__name__)

#: a turn that last wrote longer than this before the start stays stopped: a laptop opened
#: the next day does not start working by itself
CONTINUE_WITHIN_S = 3600
#: how far back the first boot with this module looks (no STATE_FILE yet)
FIRST_LOOK_BACK_S = 24 * 3600
STATE_FILE = "restart_continue.json"
#: newest rows read to see that a session's last turn ended (most have)
_TAIL_ROWS = 4

MARKER = "[SwarmAI restarted]"
_CHECK = (" Check what was already done before you repeat anything: a tool call that was running "
          "is marked interrupted and may have taken effect. Background agents and commands you had "
          "started ended with the restart: start again only what is still needed. A question or an "
          "approval that was open is gone: ask again if you still need it.")
TEXT = {
    "turn": MARKER + " SwarmAI restarted while you were working. Continue that work." + _CHECK,
    "background": (MARKER + " SwarmAI restarted while background work you had started was still "
                   "running. Continue that work." + _CHECK),
}
#: added when messages the person had queued ride the same turn (session_router's
#: cold-spawn merge puts them in front of this one)
QUEUED_NOTE = " The person's messages above were queued before the restart: they come first."

#: blocks a Stop or a turn's end writes after the work; anything else is work
_ENDING_BLOCKS = frozenset({"turn_outcome", "turn_stop", "turn_changes", "turn_deliverables",
                            "turn_look", "turn_product", "turn_notice"})


class Skip(str):
    """Why a session is not continued (module doc)."""


@dataclass(frozen=True)
class Cut:
    """A session to continue."""
    session_id: str
    agent_id: str
    kind: str                  # "turn" | "background"
    outcome_key: str           # the row and time of the outcome the turn ended with
    newest_id: str             # the session's newest row when it was picked
    ended_at: datetime

    @property
    def client_id(self) -> str:
        raw = f"{self.session_id}\n{self.outcome_key}"
        return "restart-continue-" + hashlib.sha256(raw.encode()).hexdigest()[:24]


#: the sessions picked and not sent yet
_WAITING: "dict[str, Cut]" = {}


def waiting(session_id: str) -> bool:
    """Whether *session_id* waits for its continuation (module doc)."""
    return session_id in _WAITING


def should_run(owns_data_dir: bool, env: Mapping[str, str] = os.environ) -> bool:
    """Only a launched backend that owns the data directory: a second one would close the
    live one's running turns, and a build probe or a test never speaks in a chat."""
    return (owns_data_dir and bool(env.get("SWARMAI_MODE")) and env.get("SWARMAI_VERIFY_BUILD") != "1"
            and env.get("SWARMAI_NO_CLI_SWEEP") != "1")


# ── the last boot that looked ────────────────────────────────────────────────

def _state_path() -> Path:
    from config import get_app_data_dir
    return Path(get_app_data_dir()) / STATE_FILE


def _last_boot() -> Optional[datetime]:
    try:
        return datetime.fromisoformat(json.loads(_state_path().read_text(encoding="utf-8"))["started_at"])
    except (OSError, ValueError, KeyError, TypeError):
        return None


def _save_boot(started: datetime) -> None:
    path = _state_path()
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps({"started_at": started.isoformat()}), encoding="utf-8")
    os.replace(tmp, path)


# ── reading one session ──────────────────────────────────────────────────────

def _blocks(rows: list[dict]) -> list[dict]:
    return [b for r in rows if r.get("role") == "assistant" for b in hive_boot._blocks(r)]


def _last_outcome(rows: list[dict]) -> "tuple[Optional[dict], Optional[dict]]":
    """(the row, the block) of the newest ``turn_outcome`` in *rows*."""
    for r in reversed(rows):
        if r.get("role") == "assistant":
            for b in reversed(hive_boot._blocks(r)):
                if b.get("type") == "turn_outcome":
                    return r, b
    return None, None


def _meta(row: dict) -> dict:
    m = row.get("metadata")
    return m if isinstance(m, dict) else {}


def _turn_rows(rows: list[dict]) -> list[dict]:
    """The rows after the newest message that starts a turn (all of them when it is older
    than the rows read)."""
    from core.swarm_out_results import _is_turn_start
    start = max((i for i, r in enumerate(rows) if _is_turn_start(r)), default=-1)
    return rows[start + 1:]


def _settled(tail: list[dict]) -> bool:
    """The session's newest row ends with an ending of its own: nothing to close."""
    last = next((r for r in reversed(tail) if r.get("role") != "system"), None)
    blocks = hive_boot._blocks(last) if last and last.get("role") == "assistant" else []
    return bool(blocks) and blocks[-1].get("type") == "turn_outcome" \
        and blocks[-1].get("ended") not in ("paused", "daemon_stopped")


def _own_turn_cut(turn: list[dict]) -> bool:
    """A turn with no message of its own (its rows' key: one the CLI started by itself,
    SessionRouter.run_injected_turn, or one that went on when the model could be reached
    again, core/model_wait) wrote work after the last outcome and has none of its own."""
    after: list[dict] = []
    for r in turn:
        if r.get("role") != "assistant":
            continue
        blocks = hive_boot._blocks(r)
        last = max((i for i, b in enumerate(blocks) if b.get("type") == "turn_outcome"), default=-1)
        if last >= 0:
            after = []
        if str(_meta(r).get("client_id") or "").startswith(("injected-", "resume-")):
            after += blocks[last + 1:]
    return any(b.get("type") not in _ENDING_BLOCKS for b in after)


def _how_open(rows: list[dict], paused_closes: bool, first_boot: bool) -> Optional[str]:
    """How the session's newest turn was left open (hive_boot ``open_turn``), or None."""
    from core.turn_outcome import is_stop
    turn = _turn_rows(rows)
    start = rows[-len(turn) - 1] if len(turn) < len(rows) else None
    _row, last = _last_outcome(turn)
    if last is None and start is not None:
        if _meta(start).get("not_started") is True and not _blocks(turn):
            return None                          # over before it started
        if first_boot and not any(r.get("role") == "assistant" for r in turn):
            return None                          # an older version did not say so
    if last is not None and last.get("ended") == "paused" and any(is_stop(b) for b in _blocks(turn)):
        return None                              # stopped on its question
    how = hive_boot.open_turn(rows, None, paused_closes)
    if how in (None, "unsealed"):                # a Hive's order record has no part here
        how = "open" if last is not None and _own_turn_cut(turn) else None
    return how


async def _why_not(cut: Cut, users: list[dict], turn: list[dict]) -> Optional[Skip]:
    """Why *cut* is not continued, or None. *users*: its newest user rows (newest first)."""
    if _person_first(users):
        return Skip("person_first")
    from core import swarm_hub
    from core.computer_use import is_stopped
    if any(b.get("type") == "turn_stop" for b in _blocks(turn)) \
            or await asyncio.to_thread(is_stopped, cut.session_id):
        return Skip("stopped")
    started_by = next((r for r in users if r.get("sent") != 0
                       and not {"steer", "steered"} & _meta(r).keys()
                       and (_meta(r).get("origin") != "wake" or swarm_hub.is_own_work(_meta(r)))), None)
    if started_by is None or _meta(started_by).get("origin") == "restart":
        return Skip("continued")
    if (_started_at() - cut.ended_at).total_seconds() > CONTINUE_WITHIN_S:
        return Skip("old")
    if str(_meta(started_by).get("client_id") or "").startswith("channel"):
        return Skip("channel")
    return await asyncio.to_thread(_not_the_persons, cut.session_id) or await _closed(cut.session_id)


def _person_first(users: list[dict]) -> bool:
    """A message reached the session since this process started, queued ones included."""
    from core import hive_records
    return any((at := hive_records._at(r.get("created_at"))) is not None and at >= hive_boot.STARTED_AT
               for r in users)


def _not_the_persons(session_id: str) -> Optional[Skip]:
    """``channel`` / ``unattended`` (module doc). Blocking (the session tables, a file)."""
    from core import session_inputs, swarm_hub, unattended
    from core.attention_authority import session_person
    from core.session_router import PREWARM_SESSION_PREFIX
    exists, person = session_person(session_id)
    if not exists:
        return Skip("closed")
    if person or not swarm_hub._channel_free(session_id):
        return Skip("channel")
    if session_id.startswith(PREWARM_SESSION_PREFIX) or unattended.is_sealed(session_id):
        return Skip("unattended")
    if session_inputs.person_wrote_in(session_id) \
            or session_id in (swarm_hub.tab_session(), swarm_hub.owned()):
        return None
    return Skip("unattended")


async def _closed(session_id: str) -> Optional[Skip]:
    from routers.settings import owned_session_ids
    owned = await asyncio.to_thread(owned_session_ids)
    return Skip("closed") if owned is not None and session_id not in owned else None


def _started_at() -> datetime:
    return hive_boot.STARTED_AT.astimezone(timezone.utc)


# ── step 1: close and pick ───────────────────────────────────────────────────

class _Decisions:
    """The sessions a pipeline decision waits in, read once and only when a turn paused."""

    def __init__(self) -> None:
        self._read: Optional[set] = None

    async def closes_paused(self, session_id: str) -> bool:
        """No decision of the session waits. False when that cannot be read."""
        from core import pipeline_human
        if self._read is None:
            try:
                self._read = {d.get("session_id") for d in
                              await asyncio.to_thread(pipeline_human.pending_decisions)
                              if isinstance(d, dict)}
            except Exception as exc:  # noqa: BLE001 — such a turn is left as it is
                logger.warning("restart_continue: pipeline decisions unreadable (%s)", type(exc).__name__)
                return False
        return session_id not in self._read


def _dispatched(session: Optional[dict]) -> bool:
    """On a Hive: the session's own record says an order started it."""
    from core import hive_records
    from core.project_agent_session import PIN_KEY
    meta = (session or {}).get("metadata")
    return hive_records.on_hive() and isinstance(meta, dict) and bool(meta.get("task_repos") or meta.get(PIN_KEY))


async def _look(router: Any, session_id: str, *, background: Optional[float], orders: list[str],
                decisions: _Decisions, first_boot: bool) -> "Cut | Skip":
    """Close the session's open turn, if any, and say whether to continue it.
    *background*: the last sign of life of its background work, None when it had none."""
    from core import hive_records
    from database import db
    session = await db.sessions.get(session_id)
    if session_id in orders or _dispatched(session):
        return Skip("order")
    tail = await db.messages.list_by_session_paginated(session_id, limit=_TAIL_ROWS)
    if not tail or (_settled(tail) and background is None):
        return Skip("ended")
    rows = await db.messages.list_by_session_paginated(session_id, limit=hive_records.TURN_ROWS)
    paused = (_last_outcome(_turn_rows(rows))[1] or {}).get("ended") == "paused"
    closes = await decisions.closes_paused(session_id) if paused else True
    how = _how_open(rows, closes, first_boot)
    if how is not None:
        if not await hive_boot.write_stopped(router, session_id, rows, how):
            return Skip("person_first")
        logger.info("restart_continue: closed the %s turn of %s as daemon_stopped", how, session_id[:8])
        rows = await db.messages.list_by_session_paginated(session_id, limit=hive_records.TURN_ROWS)
    turn = _turn_rows(rows)
    row, last = _last_outcome(turn)
    ended = (last or {}).get("ended")
    if ended == "daemon_stopped":
        kind = "turn"
    elif background is not None and ended in ("completed", "turn_limit"):
        kind = "background"
    else:
        return Skip("waits" if ended == "paused" and not closes else "ended")
    at = hive_boot.ended_at(turn)
    if at is None or not session:
        return Skip("closed" if not session else "old")
    # when the turn last wrote: for a turn this boot closed that is the outcome's own time,
    # not its row's
    wrote = _outcome_time(last) if kind == "turn" else max(
        datetime.fromisoformat(at), datetime.fromtimestamp(background or 0, timezone.utc))
    cut = Cut(session_id=session_id, agent_id=str(session.get("agent_id") or "default"), kind=kind,
              outcome_key=f"{row.get('id')}\n{last.get('at')}", newest_id=str(rows[-1].get("id")),
              ended_at=wrote or datetime.fromisoformat(at))
    users = await db.messages.newest_user_rows(session_id)
    return await _why_not(cut, users, turn) or cut


def _outcome_time(block: dict) -> Optional[datetime]:
    try:
        t = datetime.fromisoformat(str(block.get("at")).replace("Z", "+00:00"))
    except ValueError:
        return None
    return t if t.tzinfo else t.astimezone(timezone.utc)


async def plan(router: Any) -> int:
    """Step 1 (module doc); how many sessions will be continued. Never raises: a session
    that cannot be read is logged and left as it is."""
    from core.project_registry import get_swarmws
    from database import db
    _WAITING.clear()
    if router is None:
        return 0
    started = hive_boot.STARTED_AT
    try:
        last = await asyncio.to_thread(_last_boot)
        since = started - timedelta(seconds=FIRST_LOOK_BACK_S) if last is None \
            else min(last, started - timedelta(seconds=CONTINUE_WITHIN_S))
        sessions = await db.messages.sessions_written_since(since.isoformat())
        orders = await asyncio.to_thread(hive_boot.order_sessions, get_swarmws())
        lost = await asyncio.to_thread(hive_boot.unreadable_orders, get_swarmws())
    except Exception as exc:  # noqa: BLE001 — never holds the boot
        logger.warning("restart_continue: the open turns could not be looked for (%s)", type(exc).__name__)
        return 0
    if lost:
        logger.warning("restart_continue: %d order(s) could not be read, so their sessions are not "
                       "known: nothing is continued", len(lost))
        return 0
    background = dict(getattr(router, "persisted_background", None) or {})
    decisions = _Decisions()
    picked: list[Cut] = []
    for sid in dict.fromkeys([*sessions, *sorted(background)]):
        try:
            got = await _look(router, sid, background=background.get(sid), orders=orders,
                              decisions=decisions, first_boot=last is None)
        except Exception as exc:  # noqa: BLE001 — one session never stops the others
            logger.warning("restart_continue: %s could not be read (%s): left as it is", sid[:8],
                           type(exc).__name__)
            continue
        if isinstance(got, Cut):
            picked.append(got)
        elif got != "ended":
            logger.info("restart_continue: %s is not continued (%s)", sid[:8], got)
    for cut in sorted(picked, key=lambda c: c.ended_at, reverse=True):
        _WAITING[cut.session_id] = cut
    router.persisted_background = {c.session_id: background[c.session_id] for c in picked
                                   if c.kind == "background"}
    try:
        await asyncio.to_thread(_save_boot, started)
    except OSError as exc:
        logger.warning("restart_continue: %s not written (%s)", STATE_FILE, type(exc).__name__)
    if picked:
        logger.info("restart_continue: %d session(s) to continue", len(picked))
    return len(picked)


# ── step 2: continue ─────────────────────────────────────────────────────────

async def _moved_on(router: Any, cut: Cut) -> Optional[Skip]:
    """What changed since the plan: the person, or anything else, came first."""
    from database import db
    if router.is_busy(cut.session_id):
        return Skip("person_first")
    if _person_first(await db.messages.newest_user_rows(cut.session_id, limit=5)):
        return Skip("person_first")
    if await db.sessions.get(cut.session_id) is None:
        return Skip("closed")
    newest = await db.messages.list_by_session_paginated(cut.session_id, limit=1)
    if not newest or str(newest[-1].get("id")) != cut.newest_id:
        return Skip("person_first")
    return await _closed(cut.session_id)


def _leaves_room(router: Any) -> bool:
    """Memory still admits a session after one more starts: the person's own next one."""
    from core.resource_monitor import resource_monitor
    return resource_monitor.spawn_budget(alive_count=router.alive_count + 1).can_spawn


async def _continue_one(router: Any, cut: Cut) -> Optional["tuple[asyncio.Event, asyncio.Event]"]:
    """Send the continuation; its (started, ended) events, or None when it was not sent."""
    from core import session_pending, swarm_hub
    started, ended = asyncio.Event(), asyncio.Event()
    try:
        skip = await _moved_on(router, cut)
        if skip is not None:
            logger.info("restart_continue: %s is not continued (%s)", cut.session_id[:8], skip)
            return None
        queued = await session_pending.count_pending(cut.session_id) > 0
        await swarm_hub.send_message(
            router, cut.session_id, TEXT[cut.kind] + (QUEUED_NOTE if queued else ""),
            client_id=cut.client_id, label=f"restart-{cut.session_id[:8]}", agent_id=cut.agent_id,
            row_metadata={"origin": "restart", "restart": {"kind": cut.kind}},
            started=started, ended=ended)
    except Exception as exc:  # noqa: BLE001 — the session stays stopped, with Continue
        logger.warning("restart_continue: %s was not continued (%s: %s); it stays stopped",
                       cut.session_id[:8], type(exc).__name__, exc)
        return None
    logger.info("restart_continue: continued %s (%s)", cut.session_id[:8], cut.kind)
    return started, ended


async def run(router: Any, ready: Callable[[], Awaitable[bool]]) -> int:
    """Step 2 (module doc); how many sessions it continued. *ready* returns once the server
    answers (a session's process asks it for its credentials), False when it never did."""
    sent = 0
    running: "set[asyncio.Task]" = set()
    try:
        if not _WAITING or not await ready():
            return 0
        for cut in list(_WAITING.values()):
            while running and not _leaves_room(router):
                _done, running = await asyncio.wait(running, return_when=asyncio.FIRST_COMPLETED)
            if router.shutting_down:
                break                     # it ended what ran: the rest is the next start's
            events = await _continue_one(router, cut)
            _WAITING.pop(cut.session_id, None)
            router.persisted_background.pop(cut.session_id, None)
            if events is None:
                continue
            sent += 1
            started, ended = events
            running.add(asyncio.create_task(ended.wait(), name=f"restart-ended-{cut.session_id[:8]}"))
            await started.wait()
        return sent
    finally:
        _WAITING.clear()
        for task in running:
            task.cancel()
