"""placement_state — which of the person's machines have room now, held in memory.

One fact source for everything that tells a session where work can run: the Hive line on a
query (core/session_router ``_decide_hive_block``), the tabs' topics in ``## Active Sessions``
(core/prompt_builder) and the mid-turn reminder (core/placement_nudge). The Host's daemon fills
it once a minute (core/swarm_out ``run_refresh_loop``) from ``swarm_out.hives``. Readers read
memory only: no database, file or network while a turn or a prompt is built. Before the first
read, and once the last one is older than ``FRESH_S``, ``current`` is None and nothing is said.

"Can take work now" is one pure function, ``can_take``: the CLI's dispatch hint
(run_protocol/cli_commands ``_running_hives``) runs in another process and applies the same one
to the rows it reads over HTTP.

Public: ``Machine``, ``Facts``, ``can_take``, ``note``, ``note_channel``, ``is_channels``,
``current``, ``words``.
"""
from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Any, Iterable, Optional

#: facts older than this say nothing (the refresh runs every minute)
FRESH_S = 600


@dataclass(frozen=True)
class Machine:
    """A machine with room: ``name`` is the alias the person gave it, else its name;
    ``private``: it reaches the private network and nothing blocks it now."""
    name: str
    carrier: str
    private: bool


@dataclass(frozen=True)
class Facts:
    """What one read found: when, the machines with room, this Host's runs executing now,
    whether the person has any Hive at all (stopped or full ones count), and the sessions a
    channel conversation uses (``is_channels``)."""
    at: float
    machines: tuple[Machine, ...]
    open_runs: int
    has_hive: bool
    channel_sessions: frozenset[str] = frozenset()


_FACTS: Optional[Facts] = None
#: sessions this process gave to a channel conversation, known before any read finds them
_CHANNELS: set[str] = set()


def can_take(row: Any) -> bool:
    """Whether a row of ``swarm_out.hives`` can take a run now: a running Hive that is not
    blocked (``blocked``: an SSH machine that does not answer, or whose disk, Hive or
    certificate keeps it from a task, core/carriers/ssh.machine_reason; a reason that keeps only
    private and named work away, a lapsed sign-in (``signin_expired``) or no SSH certificate file
    (``cert_missing``), core/carriers/ssh.PRIVATE_ONLY, is not counted: the machine still takes a
    general run, and placement sends a private one elsewhere) and not at its capacity
    (``load_runs`` >= ``capacity``: placement passes it over, core/carriers/capacity), or
    Elastic Workers on standby (carrier ``agentcore``, status ``ready``: placement takes it
    first). Pure."""
    from core.carriers.ssh import PRIVATE_ONLY
    if not isinstance(row, dict) or not row.get("name"):
        return False
    if row.get("blocked") and row.get("blocked") not in PRIVATE_ONLY:
        return False
    if _full(row):
        return False
    return row.get("status") == "running" or (
        row.get("carrier") == "agentcore" and row.get("status") == "ready")


def _full(row: dict) -> bool:
    """A listed machine at its capacity (``swarm_out hives``: ``load_runs`` / ``capacity``)."""
    n, cap = row.get("load_runs"), row.get("capacity")
    return isinstance(n, int) and isinstance(cap, int) and not isinstance(cap, bool) and n >= cap


def note(answer: dict[str, Any], channel_sessions: Iterable[str] = ()) -> None:
    """Keep what ``swarm_out.hives`` answered, and the channel conversations' sessions, as the
    facts of now."""
    global _FACTS
    rows = [r for r in answer.get("hives") or [] if isinstance(r, dict) and r.get("status") != "deleted"]
    _FACTS = Facts(
        at=time.time(),
        machines=tuple(Machine(str(r.get("alias") or r["name"]), str(r.get("carrier") or "ec2"),
                               bool(r.get("private")) and not r.get("blocked"))
                       for r in rows if can_take(r)),
        open_runs=int(answer.get("open_runs") or 0),
        has_hive=bool(rows),
        channel_sessions=frozenset(channel_sessions))


def note_channel(session_id: str) -> None:
    """*session_id* is a channel conversation's from now on (channels/gateway, before it writes
    the row): kept for the life of the process, whatever a read under way returns."""
    _CHANNELS.add(session_id)


def is_channels(session_id: str) -> bool:
    """Whether a channel conversation uses the session, as far as is known; True as well while
    there are no fresh facts to say it does not. What is told in it on a message that names no
    channel could reach other people with its next reply (core/session_router
    ``_placement_audience``). Memory only."""
    facts = current()
    return facts is None or session_id in facts.channel_sessions or session_id in _CHANNELS


def current() -> Optional[Facts]:
    """The last facts while they are fresh, else None. Memory only."""
    facts = _FACTS
    return facts if facts is not None and abs(time.time() - facts.at) <= FRESH_S else None


def words(machines: tuple[Machine, ...]) -> str:
    """The machines as the agent reads them: ``elastic; desk-1 (private network)``."""
    return "; ".join(m.name + (" (private network)" if m.private else "") for m in machines)
