"""A change that waits for the person's approval on a card in the chat that prepared it.

For what only the person decides but may be typed for them. A route that takes a chat's change checks it whole,
keeps it here (``keep``) with how the card shows it and what writes it, and answers the chat with the one command
to ask: ``"$SWARM_BACKEND_BIN" py -m core.approved_change ask <id>``. ``security_hooks.dangerous_command_gate``
recognises exactly that command (``asked_by``), shows the card before the command runs and, approved by the person,
marks the change (``approve``). The command then calls ``POST /api/approved-changes/<id>``, which writes it
(``carry_out``) and answers what came of it.

- **The card is made here** from what is kept: the ask command holds an id, no text. Every text is in it whole.
  What the chat wants to say with it goes into that call's ``description`` (``SAY``): the gate passes it on and the
  chat shows it above the card, as the agent's words.
- **What is written is what the card showed.** ``write`` is made with the change by who keeps it, and raises
  ``Refused`` when what stands there is no longer what the card said.
- **Once, in its own chat.** A change is gone when it is written, refused, or answered with anything but the
  person's approval; an approval unused for ``APPROVAL_TTL_S`` is none. Kept in this process's memory only: a file
  an agent can write holds none of it, and a restart forgets it.
- **Only a chat somebody watches** (``asking_chat``): an owner's chat in a turn the person sent
  (``PERSONS_TURN_KEY``, set by the session router for each turn), a sub-agent's call in it among them. A job, a
  channel's session, a turn nobody sent (a wake, an unattended run, one the CLI begins when background work ended) and
  a session that carries a run get the refusal every caller but the person gets, and no card.

It guards against the honest mistake, not against a program that attacks this process's memory.

Public: ``Part``, ``Change``, ``Refused``, ``PERSONS_TURN_KEY``, ``CARD``, ``SAY``, ``watched``, ``asking_chat``, ``keep``,
``asked_by``, ``approve``, ``drop``, ``carry_out``, ``main``.
"""
from __future__ import annotations

import re
import secrets
import sys
import time
from dataclasses import asdict, dataclass, field
from typing import Any, Awaitable, Callable, Optional

from core.caller_identity import Caller, NotThePerson

PERSONS_TURN_KEY = "_persons_turn"
#: an approval not used by then is none; the ask command uses it at once
APPROVAL_TTL_S = 300.0
#: a change nobody was asked about, and how many are kept: the oldest go first
KEEP_S = 24 * 3600.0
KEEP_MAX = 200

#: the card's tool name. No tool has it (a session's are built in or ``mcp__…``), and only a card with it shows its
#: ``toolInput`` as a change: what another tool puts into its own input never stands for what it does
CARD = "approved_change"
ASK = '"$SWARM_BACKEND_BIN" py -m core.approved_change ask {id}'
#: told to the agent wherever it is given an ask command (here and core/exec_guard)
SAY = ("In that call's `description`, tell the person in their language what this is for and what you suggest they "
       "answer: it stands above the card. What you write before the call may be folded away.")
_ASK_RE = re.compile(r'"?\$\{?SWARM_BACKEND_BIN\}?"? py -m core\.approved_change ask ([0-9a-f]{12})')


class Refused(Exception):
    """The change is not written: ``code`` for a program, the message in words."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


@dataclass(frozen=True)
class Part:
    """One thing that changes, in the names the person knows it by. ``before`` and ``after`` are plain text, whole."""
    #: what it belongs to; parts with the same one stand together
    group: str
    name: str
    before: str
    after: str
    #: what the person should know before they approve it
    note: str = ""


@dataclass
class Change:
    session: str
    #: one line: what is changed
    title: str
    #: what an approval does, in a sentence
    says: str
    parts: "tuple[Part, ...]"
    write: "Callable[[], Awaitable[Any]]"
    id: str = field(default_factory=lambda: secrets.token_hex(6))
    kept_at: float = field(default_factory=time.time)
    approved_at: Optional[float] = None

    @property
    def shown(self) -> dict:
        """The card's body: the ``toolInput`` of a prompt whose tool is ``CARD``."""
        return {"command": self.title, "changes": [asdict(p) for p in self.parts]}


_kept: "dict[str, Change]" = {}


# ── who may ask ──

async def watched(session_context: "Optional[dict]") -> bool:
    """Whether the person sent the turn that runs in this session, and it carries no run."""
    if not session_context or session_context.get(PERSONS_TURN_KEY) is not True:
        return False
    from core.restatement_gate import _carries_a_run
    return not await _carries_a_run(session_context)


async def asking_chat(caller: Caller, what: str) -> str:
    """The session *caller* is when it may ask the person now; ``NotThePerson`` for any other."""
    if caller.kind == "agent" and caller.id and not caller.restricted:
        from core import session_registry
        router = session_registry.session_router
        unit = router.get_unit(caller.id) if router is not None else None
        if await watched(getattr(unit, "_hook_session_context", None)):
            return caller.id
    raise NotThePerson(what, caller)


# ── what is kept ──

def keep(session: str, *, title: str, says: str, parts: "list[Part]", write: "Callable[[], Awaitable[Any]]") -> str:
    """Keep a checked change of *session* (``asking_chat``); the command that asks the person."""
    now = time.time()
    for old in [c for c in _kept.values() if now - c.kept_at > KEEP_S]:
        del _kept[old.id]
    while len(_kept) >= KEEP_MAX:
        del _kept[next(iter(_kept))]
    change = Change(session, title, says, tuple(parts), write)
    _kept[change.id] = change
    return ASK.format(id=change.id)


def asked_by(command: str, session: str) -> Optional[Change]:
    """The change of *session* that exactly *command* asks about, else None (the command says so itself)."""
    m = _ASK_RE.fullmatch(command.strip())
    change = _kept.get(m.group(1)) if m else None
    return change if change is not None and change.session == session else None


def approve(change: Change) -> None:
    """The person approved the card of *change* (the gate has the record that it was them)."""
    change.approved_at = time.time()


def drop(change: Change) -> None:
    """It was answered with no approval: nothing is left to carry out."""
    _kept.pop(change.id, None)


async def carry_out(change_id: str, caller: Caller) -> Any:
    """Write the change the person approved, once; what its ``write`` answers. ``Refused`` says why not."""
    change = _kept.get(change_id)
    if change is None or caller.kind != "agent" or caller.restricted or caller.id != change.session:
        raise Refused("not_found", "No such change waits in this chat (SwarmAI may have started again since). "
                                   "Nothing was written. Make the change again to get a new card.")
    if change.approved_at is None:
        raise Refused("not_approved", "Not approved, so nothing was written. Run exactly the ask command, alone, with "
                                      "the Bash tool, so SwarmAI can show the person the card.")
    drop(change)            # before anything is waited for: a second call finds none
    if time.time() - change.approved_at > APPROVAL_TTL_S:
        raise Refused("expired", "The approval was not used in time. Nothing was written. Make the change again.")
    return await change.write()


# ── the ask command ──

TIMEOUT_S = 120     # a hang guard: a write may wait for what it stops first


def _ask(change_id: str) -> int:
    import json
    import urllib.error
    import urllib.request
    from core.caller_identity import client_headers
    from core.daemon_api import resolve_port
    req = urllib.request.Request(f"http://127.0.0.1:{resolve_port()}/api/approved-changes/{change_id}", data=b"{}",
                                 method="POST", headers={"Content-Type": "application/json", **client_headers()})
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(req, timeout=TIMEOUT_S) as resp:
            print(json.dumps(json.loads(resp.read()), ensure_ascii=False, indent=1))
        return 0
    except urllib.error.HTTPError as exc:
        said = exc.read().decode("utf-8", "replace")
        try:
            said = json.loads(said)["detail"]["message"]
        except (ValueError, KeyError, TypeError):
            said = f"HTTP {exc.code}: {said[:2000]}"
        print(said, file=sys.stderr)
        return 1
    except OSError as exc:
        print(f"no answer from SwarmAI's backend ({getattr(exc, 'reason', None) or exc}); read what stands there now "
              "before you repeat the change", file=sys.stderr)
        return 2


def main(argv: "Optional[list[str]]" = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if len(argv) == 2 and argv[0] == "ask" and re.fullmatch(r"[0-9a-f]{12}", argv[1]):
        return _ask(argv[1])
    print("usage: python -m core.approved_change ask <id>", file=sys.stderr)
    return 64


if __name__ == "__main__":
    sys.exit(main())
