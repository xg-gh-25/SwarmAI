"""Who is calling the daemon: caller credentials, issued and held in memory only.

Design: ``docs/design/2026-11-30-caller-inventory.md``. Credentials are ISSUED here and
every request is IDENTIFIED by ``middleware/caller_identity.py`` (a :class:`Caller` in
``request.state.caller``), which also refuses a write that carries none (401). The
decisions the product hands to the person are checked where they are made: the deciding
function takes the caller (never a default) and calls :func:`require_person`, which raises
:class:`NotThePerson` (403, one handler in ``main.py``) for anyone else.

Caller kinds:

- ``person`` — one key per daemon start, made here at start (never on a Hive, where the
  person is the Hive web login). It is handed only to the installed app binary through
  ``POST /api/caller/claim`` (``core/caller_claim.py``) and lives in daemon memory, the Rust
  shell's memory and the webview's module memory: never in a file, log, URL, cookie,
  command line or the keychain.
- ``agent:<session>`` — one key per app session, passed to that session's CLI subprocess as
  the environment variable ``SWARM_CALLER_KEY`` (``prompt_builder.with_caller_key``),
  the same for every spawn of the session, revoked when the session is deleted
  (``session_manager.delete_session``). A non-owner channel session's key is
  ``restricted``: the middleware refuses it the owner's Swarm Out, Hive and AWS-account
  routes.
- ``job:<id>`` — one key per job run, in the job's environment (``jobs/executor.py``),
  revoked when the run ends (a run of a script job's key is marked ``script``: it runs the
  person's own program, never a model); and ``job:service:<name>`` for each process of a
  managed service (``core/service_manager.py``), revoked when that process ends.
- ``hive`` — the Host's dispatch credential on a Hive (the Basic user HiveAuth verified,
  ``middleware/hive_auth.py``); a person's Hive web login is ``person``. On a Hive the Host
  speaks for the person (:func:`speaks_for_person`): it forwards only what its own
  person-only routes accepted, and it manages the Hive's settings for the person.
- ``system`` — not an HTTP credential: the value daemon-internal callers (cleanup,
  maintenance) pass in code.
- ``none`` — no credential, or one this daemon did not issue.

Lookup is constant-time in the key: the registry is indexed by an HMAC of the key under a
per-process random secret, and the stored key is then compared with
``hmac.compare_digest``. Keys are 256-bit random (``secrets.token_urlsafe(32)``).

Known limit (threat model tier 3, not defended locally): an agent or job key sits in its
process's environment, which other processes of the same OS user can read, so a key tells
agents and jobs from the person, not one agent from another.

Import-light on purpose (stdlib only): SwarmAI's CLIs import :func:`client_headers`.

Public: ``Caller``, ``HEADER``, ``ENV``, ``NONE``, ``SYSTEM``, ``HIVE``, ``PERSON``,
``registry``, ``start_person``, ``person_key``, ``agent_key``, ``rebind_agent``,
``revoke_agent``, ``issue_job``, ``revoke``, ``resolve``, ``client_headers``,
``CallerRefused``, ``NotThePerson``, ``speaks_for_person``, ``is_person_here``,
``is_script_job``, ``is_person_or_chat``, ``require_person``, ``of_request``, ``journal_actor``.
"""
from __future__ import annotations

import hashlib
import hmac
import os
import secrets
import threading
from collections import OrderedDict
from dataclasses import dataclass
from typing import Mapping, Optional

#: The HTTP header a caller sends its key in (not CORS-safelisted: a web page cannot set it
#: on a cross-site request without a preflight the CORS allow-list answers).
HEADER = "X-Swarm-Caller-Key"
#: ``HEADER`` as it appears in an ASGI scope (lower-case bytes).
HEADER_BYTES = HEADER.lower().encode("latin-1")
#: The environment variable an agent session's or job's processes carry their key in.
ENV = "SWARM_CALLER_KEY"

# Agent sessions whose key is kept: past this, the session whose key was spawned with or
# presented least recently loses it (bounds the registry over a long daemon life; a session
# whose CLI calls the daemon keeps moving to the newest end).
_MAX_SESSIONS = 4096

# Longest key accepted for a lookup: a real key is 43 characters; anything far longer is
# not one of ours and is not hashed (bounded work per request).
_MAX_KEY_LEN = 256


@dataclass(frozen=True)
class Caller:
    """One caller: ``kind`` (person, agent, job, hive, system or none) and, for an agent or a job, its id.
    ``restricted``: an agent of a non-owner channel session. ``script``: a run of a script
    job (``issue_job(..., script=True)``), never an agent-task job or a service."""

    kind: str
    id: Optional[str] = None
    restricted: bool = False
    script: bool = False

    @property
    def label(self) -> str:
        """``agent:<session>`` / ``job:<id>``, else the kind."""
        return f"{self.kind}:{self.id}" if self.id else self.kind

    def __str__(self) -> str:  # never a key: a Caller holds none
        return self.label


NONE = Caller("none")
SYSTEM = Caller("system")
HIVE = Caller("hive")
PERSON = Caller("person")


class KeyRegistry:
    """The keys this daemon issued: key -> Caller, in memory only. Thread-safe (the job
    scheduler issues keys from its own thread)."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._secret = secrets.token_bytes(32)
        # HMAC(secret, key) -> (key bytes, Caller)
        self._by_digest: dict[bytes, tuple[bytes, Caller]] = {}
        self._person: Optional[str] = None
        self._sessions: "OrderedDict[str, str]" = OrderedDict()  # session id -> its key, LRU

    # -- issuing --------------------------------------------------------------------------

    def _digest(self, key: bytes) -> bytes:
        return hmac.new(self._secret, key, hashlib.sha256).digest()

    def _add(self, caller: Caller) -> str:
        key = secrets.token_urlsafe(32)
        raw = key.encode("ascii")
        self._by_digest[self._digest(raw)] = (raw, caller)
        return key

    def _drop(self, key: str) -> None:
        self._by_digest.pop(self._digest(key.encode("ascii")), None)

    def start_person(self, key: Optional[str] = None) -> str:
        """Make the person key (once per process; later calls return the same key).
        *key*: the key to use instead of a fresh one, given only by ``main.py`` for a
        Feature Map replay's own throwaway backend (``resource_monitor.replay_person_key``)."""
        with self._lock:
            if self._person is None:
                if key:
                    raw = key.encode("ascii")
                    self._by_digest[self._digest(raw)] = (raw, PERSON)
                    self._person = key
                else:
                    self._person = self._add(PERSON)
            return self._person

    def person_key(self) -> Optional[str]:
        """The person key, or None when this daemon has none (a Hive, or before start)."""
        with self._lock:
            return self._person

    def agent_key(self, session_id: str, restricted: bool = False) -> str:
        """The key of the agent session *session_id*, made on first use. Every spawn of the
        session (resume, a retry with the same options, a respawn after its unit died) gets
        the same key, until the session is deleted (:meth:`revoke_agent`) or it is the least
        recently spawned of ``_MAX_SESSIONS`` sessions. *restricted*: a non-owner channel
        session; a session asked for once restricted stays restricted (a later call cannot
        lift it)."""
        session_id = str(session_id)
        with self._lock:
            key = self._sessions.get(session_id)
            if key is not None and restricted:
                entry = self._by_digest.get(self._digest(key.encode("ascii")))
                if entry is not None and not entry[1].restricted:
                    raw = key.encode("ascii")
                    self._by_digest[self._digest(raw)] = (raw, Caller("agent", session_id, True))
            if key is None:
                key = self._add(Caller("agent", session_id, restricted))
                self._sessions[session_id] = key
                while len(self._sessions) > _MAX_SESSIONS:
                    _, old = self._sessions.popitem(last=False)
                    self._drop(old)
            else:
                self._sessions.move_to_end(session_id)
            return key

    def rebind_agent(self, old_session: str, new_session: str) -> None:
        """A prewarmed unit adopted by a real session: its subprocess keeps the key it was
        spawned with, which from now on stands for *new_session*."""
        with self._lock:
            key = self._sessions.pop(str(old_session), None)
            if key is None:
                return
            # the real session may already hold a key (its earlier unit died): that key
            # stops naming it, so deleting the session revokes every key it had
            previous = self._sessions.pop(str(new_session), None)
            if previous is not None and previous != key:
                self._drop(previous)
            raw = key.encode("ascii")
            old = self._by_digest.get(self._digest(raw))
            restricted = bool(old and old[1].restricted)
            self._by_digest[self._digest(raw)] = (raw, Caller("agent", str(new_session), restricted))
            self._sessions[str(new_session)] = key

    def revoke_agent(self, session_id: str) -> None:
        """The session was deleted: its key stops naming it."""
        with self._lock:
            key = self._sessions.pop(str(session_id), None)
            if key is not None:
                self._drop(key)

    def issue_job(self, job_id: str, script: bool = False) -> str:
        """A fresh key for one run of the job *job_id*; :meth:`revoke` it when the run ends.
        *script*: the run of a script job (``jobs/executor._handle_script``)."""
        with self._lock:
            return self._add(Caller("job", str(job_id), script=bool(script)))

    def revoke(self, key: Optional[str]) -> None:
        if not key:
            return
        with self._lock:
            self._drop(key)
            for sid, k in list(self._sessions.items()):
                if hmac.compare_digest(k, key):
                    del self._sessions[sid]

    # -- resolving ------------------------------------------------------------------------

    def resolve(self, key: "str | bytes | None") -> Optional[Caller]:
        """The Caller *key* was issued for, else None (missing, malformed or unknown)."""
        if not key:
            return None
        raw = key.encode("latin-1", "replace") if isinstance(key, str) else bytes(key)
        raw = raw.strip()
        if not raw or len(raw) > _MAX_KEY_LEN:
            return None
        entry = self._by_digest.get(self._digest(raw))
        if entry is None:
            return None
        stored, caller = entry
        if not hmac.compare_digest(stored, raw):
            return None
        if caller.kind == "agent":
            with self._lock:  # in use: the newest end of the bound
                if caller.id in self._sessions:
                    self._sessions.move_to_end(caller.id)
        return caller


#: The daemon's one registry.
registry = KeyRegistry()


def start_person(key: Optional[str] = None) -> str:
    return registry.start_person(key)


def person_key() -> Optional[str]:
    return registry.person_key()


def agent_key(session_id: str, restricted: bool = False) -> str:
    return registry.agent_key(session_id, restricted)


def rebind_agent(old_session: str, new_session: str) -> None:
    registry.rebind_agent(old_session, new_session)


def revoke_agent(session_id: str) -> None:
    registry.revoke_agent(session_id)


def issue_job(job_id: str, script: bool = False) -> str:
    return registry.issue_job(job_id, script)


def revoke(key: Optional[str]) -> None:
    registry.revoke(key)


def resolve(key: "str | bytes | None") -> Optional[Caller]:
    return registry.resolve(key)


def client_headers(env: Optional[Mapping[str, str]] = None) -> dict[str, str]:
    """The header a SwarmAI CLI or script adds to its calls to the daemon: its own
    ``SWARM_CALLER_KEY``, when it has one; ``{}`` otherwise."""
    value = (os.environ if env is None else env).get(ENV, "")
    value = value.strip() if isinstance(value, str) else ""
    return {HEADER: value} if value else {}


# ── deciding: who may make the person's decisions ────────────────────────────────────


class CallerRefused(PermissionError):
    """This caller may not do this; ``main.py`` answers it with 403 and the message (which
    names no key and no internal detail); nothing was recorded."""


class NotThePerson(CallerRefused):
    """A decision only the person makes was asked for by another caller."""

    def __init__(self, what: str, caller: "Caller") -> None:
        super().__init__(f"{what} is the person's decision (asked by: {caller.kind})")


def _hive_mode() -> bool:
    return os.environ.get("SWARMAI_MODE", "daemon") == "hive"


def speaks_for_person(caller: "Caller") -> bool:
    """*caller* is the person: the person key, a person's Hive web login, or on a Hive the
    Host (``hive``), which forwards only what its own person-only routes accepted and
    manages the Hive's settings for the person. Never an agent, a job, the system or none."""
    if not isinstance(caller, Caller):
        raise TypeError(f"a Caller is required, not {type(caller).__name__}")
    if caller.kind == "person":
        return True
    return caller.kind == "hive" and caller.id is None and _hive_mode()


def is_person_here(caller: "Caller") -> bool:
    """*caller* is the person at this computer: the key of the installed app. Never on a Hive,
    where the person's web login is ``person`` too, but the computer is not the person's."""
    return caller.kind == "person" and not _hive_mode()


def is_script_job(caller: "Caller") -> bool:
    """*caller* is one run of a scheduled script job: the ``job:<id>`` key
    ``jobs/executor.py`` issues for that run, marked ``script`` when it is issued. Never an
    agent-task job's run (a model reads text there), a managed service or the warmer, an
    agent, the person, the system or none."""
    if not isinstance(caller, Caller):
        raise TypeError(f"a Caller is required, not {type(caller).__name__}")
    return caller.kind == "job" and caller.script and bool(caller.id)


def is_person_or_chat(caller: "Caller", what: str) -> bool:
    """Whether *caller* is the person; False for an owner's chat session, which may too. Raises
    :class:`NotThePerson` for anyone else."""
    if caller.kind == "agent" and caller.id and not caller.restricted:
        return False
    require_person(caller, what)
    return True


def require_person(caller: "Caller", what: str) -> None:
    """Raise :class:`NotThePerson` unless *caller* :func:`speaks_for_person`; a TypeError when
    no Caller is given (not passing one is an error, never the person)."""
    if not speaks_for_person(caller):
        raise NotThePerson(what, caller)


def of_request(request: object) -> "Caller":
    """The caller ``CallerIdentityMiddleware`` put on *request* (``request.state.caller``),
    else :data:`NONE` (a router mounted without the middleware has no caller)."""
    state = getattr(request, "state", None)
    caller = getattr(state, "caller", None) if state is not None else None
    return caller if isinstance(caller, Caller) else NONE


def journal_actor(caller: "Caller") -> str:
    """The actor a governed edit journals for *caller*: ``user`` for the person (the governed
    edit vocabulary: ``governed_edit.withdraw`` accepts a person's withdrawal only as
    ``user``), else the caller's label (``agent:<session>``, ``job:<id>``, ``system``)."""
    return "user" if speaks_for_person(caller) else caller.label
