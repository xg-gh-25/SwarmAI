"""ToDo completion conditions: what a ToDo waits for, as a fact a machine can check.

A ToDo may carry one condition (``todos.done_when``, a JSON object). The ToDo sweep
(``core.lifecycle_manager._sweep_todos``, every ~30 minutes on every backend form) checks
each open ToDo's condition; a ``suggest-done`` that attaches one checks it at once
(``routers/todos.py``). When the fact holds:

- a ToDo Swarm made (``SWARM_SOURCE_TYPES``: chat, ai_detected, which covers the ToDos CDF,
  Bots and Hive lessons made before 2026-12-24 (none is made on its own since), email, slack,
  meeting, integration; any other type, ``manual`` and one
  added later, is the person's) is closed by Swarm
  (``todo_manager.close_on_fact``): ``then: done`` sets ``handled`` (review ``confirmed``,
  kind ``auto``), ``then: expire`` sets ``cancelled``. The evidence (which fact, what was
  observed, when) is stored in ``todos.closed_by``; the person sees it in the ToDo drawer and
  can reopen the ToDo (``todo_manager.reopen``), which removes the condition so the same fact
  does not close it again;
- a ToDo the person made is never closed: it goes to the person's review as a suggestion
  (``todo_manager.to_review``) with a note naming the fact, and only their Confirm closes
  it (as ``cancelled`` when the fact is a lapse); their Reopen removes the condition.

When the fact can no longer come (the Swarm Out run ended ``closed`` without being
accepted, a toolkit answer marked ``"final": true`` that is not one of the states), the
condition is removed with a note saying what was seen (``todo_manager.detach_condition``):
the ToDo is plain open work again, never left waiting forever.

A condition is attached for a fact still to come: a new one (``parse(..., new=True)``:
create, update, suggest-done) whose date has already passed is
refused. What else a caller may attach is a real record it names (a Swarm Out run that
was accepted, a state the person's toolkit reads), and the evidence says exactly which,
so the person sees what closed it and can reopen it. The sweep runs in
a task of its own (``lifecycle_manager``), at most ``SWEEP_CONCURRENCY`` checks at a time,
the toolkit's declarations read once per sweep.

A model's verdict is never a condition: a session summary, the lifecycle hook or a
``suggest-done`` without a condition is a claim for the close judge
(core/todo_close_judge), never a fact.

The condition, one JSON object::

    {"kind": "date", "at": "2026-12-20", "then": "expire"}
    {"kind": "swarm_out_run", "ref": "so_0123456789ab", "states": ["accepted"]}
    {"kind": "swarm_out_work", "ref": "so_0123456789ab,pl_0123abcd", "states": ["accepted"], "by": "dispatch"}
    {"kind": "<a kind the toolkit declares>", "ref": "<the object>", "states": ["merged"]}

- ``date``: met once ``at`` (an ISO time, or a date: the end of that day in this machine's
  time zone) has passed. It only lapses a ToDo (``then`` is always ``expire``: a date is no
  evidence that work was done), and it is given when the ToDo is made (create, the radar
  CLI's ``add --expires``), never attached later
  (``attachable``), so no caller can lapse an existing ToDo by naming a date.
- ``swarm_out_run``: the local settle record of that Swarm Out dispatch
  (``core.swarm_out_settle.closed_state``): ``accepted`` or ``closed`` (an open run reads
  ``open``). ``states`` defaults to ``["accepted"]``.
- ``swarm_out_work``: the Swarm Out work a ToDo went out as, ``ref`` its runs (``so_…``)
  and plans (``pl_…``), comma-separated, at most ``MAX_WORK_REFS``. ``accepted`` when
  every run is accepted and every plan is finished with all its packages accepted
  (``core.swarm_out_plans.outcome``); ``closed`` as soon as one of them can no longer be
  (a run closed; a finished plan with a package closed); else ``open``. A plan has one
  explicit end, ``swarm_out plan finish``: before it a plan whose packages are all
  accepted is only between waves and reads ``open``, so a ToDo is never closed while its
  plan can still take another package. ``states`` defaults to ``["accepted"]``.
- any other kind exists only when the installed internal toolkit declares it in
  ``toolkit.toml``::

      [todo_conditions]
      review = "bin/review-state"     # run as: <command> <ref>, no shell, 30 s

  The command prints, as its last line, ``{"state": "<word>"}`` (with ``"final": true``
  when that state will not change any more); the condition is met when that word is in
  ``states``. A command line's first word may be a path inside the toolkit
  (resolved there; one that leaves it is refused), as for code host profiles.

A ToDo handed to Swarm Out (core/todo_handoff) gets its condition from the dispatch
itself: ``swarm_out dispatch|dispatch-many|plan dispatch --todo <id>``, once the run (or
the plan) went out, calls ``POST /todos/{id}/await-dispatch``
(``todo_manager.attach_on_dispatch``, one conditional write), which writes a
``swarm_out_work`` condition marked ``"by": "dispatch"`` (``for_dispatch``; ``parse``
refuses ``by`` from any caller, ``new=True``). ``add_dispatch`` decides: a ToDo that is
gone, closed or in review, or that carries a condition no dispatch attached (the person's,
an agent's ``suggest-done``), is left as it is and the dispatch still succeeds, its output
saying why nothing was attached; a later dispatch of the same ToDo (another run, another
plan, a next wave) joins the dispatch's condition, so the ToDo waits for all of its work.
When one of its runs ends ``closed`` without being accepted, the sweep removes the
condition as for any final state (``detach_condition``): the ToDo is open work again. The
rest of that work that can still be accepted (a plan still running) is kept in its work
packet (``dispatch_rejoin``), and the ToDo's next dispatch waits for it too, so a retry
after a sweep never waits for less than one before it (``add_dispatch`` drops a closed
member the same way).

Whatever cannot be read (no toolkit, a kind nobody declares, a command that fails, times
out or answers something else, a record that cannot be read) is unknown: the ToDo is left
exactly as it is, on every install.

``source_ref`` (``normalize_source_ref``) is the external object a ToDo is about (a mail
thread, a review, a ticket: a URL or ``<kind>:<id>``): ``todo_manager.create`` returns the
open ToDo with the same one (not one waiting in review) instead of making another,
whatever its title.

Public: ``ConditionError``, ``BUILTIN_KINDS``, ``BY_DISPATCH``, ``MAX_WORK_REFS``,
``SWARM_SOURCE_TYPES``, ``parse``, ``attachable``, ``for_dispatch``, ``by_dispatch``,
``add_dispatch``, ``open_members``, ``dumps``, ``loads_stored``, ``normalize_source_ref``, ``toolkit_kinds``,
``observe``, ``evidence_of``, ``describe``, ``describe_condition``, ``owner_is_person``,
``check_row``, ``check_one``, ``sweep``, ``start_sweep``.
"""
from __future__ import annotations

import asyncio
import json
import logging
import re
import shlex
import subprocess
from datetime import date, datetime, time, timedelta, timezone
from typing import Any, Optional
from urllib.parse import urlsplit, urlunsplit

logger = logging.getLogger(__name__)

BUILTIN_KINDS = ("date", "swarm_out_run", "swarm_out_work")
#: the source types of a ToDo Swarm made, closed by Swarm when its condition holds; every
#: other type (``manual``, and any type added later) is the person's
SWARM_SOURCE_TYPES = frozenset({"chat", "ai_detected", "email", "slack", "meeting", "integration"})
#: checks run at once by one sweep
SWEEP_CONCURRENCY = 4
THEN = ("done", "expire")
SWARM_OUT_STATES = ("accepted", "closed")
#: ``by`` of a condition a Swarm Out dispatch attached (``swarm_out dispatch --todo``): the
#: only condition a later dispatch of the same ToDo adds to; any other is left as it is
BY_DISPATCH = "dispatch"
#: the runs and plans one ``swarm_out_work`` condition waits for, at most
MAX_WORK_REFS = 40
#: a toolkit command still running after this is ended and says nothing
TOOLKIT_TIMEOUT_S = 30
MAX_SOURCE_REF = 500

_KIND_RE = re.compile(r"^[a-z][a-z0-9_-]{0,31}$")
# one argv item: no whitespace, no leading dash, a bounded URL-ish charset
_REF_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:/#@+=~%?&!,;$()\[\]-]{0,299}$")
_STATE_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,31}$")
_MAX_STATES = 8
_KEYS = frozenset({"kind", "ref", "states", "at", "then", "by"})
# a member of a swarm_out_work ref: a dispatch id or a plan id
_WORK_REF_RE = re.compile(r"^(?:so_[0-9a-f]{12}|pl_[0-9a-f]{8})$")
_URL_RE = re.compile(r"^[A-Za-z][A-Za-z0-9+.-]*://")
# a URL query parameter whose name says it carries a credential
_SECRET_PARAM = re.compile(r"(?i)(^|[&;])([^=&;]*(?:token|key|secret|sig|signature|password|passwd|auth|credential|session)[^=&;]*)=[^&;]*")


class ConditionError(ValueError):
    """The condition cannot be used; the message is safe to show."""


# ── the condition's shape ────────────────────────────────────────────────────

def _at_of(value: Any) -> "datetime":
    """The moment a ``date`` condition is met: an ISO time (naive = this machine's zone), or
    a bare date (the end of that day, this machine's zone)."""
    if not isinstance(value, str) or not value.strip():
        raise ConditionError("a date condition needs 'at': an ISO date or time")
    text = value.strip()
    try:
        if len(text) == 10:
            day = date.fromisoformat(text)
            local = datetime.combine(day + timedelta(days=1), time(0, 0)).astimezone()
            return local
        moment = datetime.fromisoformat(text[:-1] + "+00:00" if text.endswith("Z") else text)
    except ValueError:
        raise ConditionError(f"'at' is not an ISO date or time: {text[:40]!r}") from None
    return moment if moment.tzinfo else moment.astimezone()


def parse(value: Any, *, new: bool = False) -> dict:
    """The condition *value* (a dict, or its JSON text) checked and in its stored form:
    ``kind``, ``ref`` (not for date), ``states`` (not for date), ``at`` (date only),
    ``then``, and ``by`` as stored (a dispatch's ``swarm_out_work`` only). ConditionError
    for anything else. *new*: it is being attached now, so a date that has already passed
    is refused (a condition waits for a fact still to come), and so is ``by`` (only
    ``for_dispatch`` writes it). The
    radar CLI (todo_db.py ``_check_condition``) applies the same rules; a test holds the
    two equal."""
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except ValueError:
            raise ConditionError("the condition is not JSON") from None
    if not isinstance(value, dict):
        raise ConditionError("the condition is a JSON object")
    unknown = sorted(set(value) - _KEYS)
    if unknown:
        raise ConditionError(f"the condition has unknown keys {unknown}")
    kind = value.get("kind")
    if not isinstance(kind, str) or not _KIND_RE.fullmatch(kind):
        raise ConditionError("'kind' is a short lowercase name (date, swarm_out_run, or a "
                             "kind the internal toolkit declares)")
    then = value.get("then", "expire" if kind == "date" else "done")
    if then not in THEN:
        raise ConditionError("'then' is done or expire")
    if kind == "date" and then != "expire":
        raise ConditionError("a date condition only lapses a ToDo (then: expire): a date is "
                             "no evidence that work was done")
    out: dict = {"kind": kind}
    by = value.get("by")
    if by is not None:
        # written by Swarm when a dispatch attaches the condition (``for_dispatch``), never
        # given by a caller: it decides which condition a later dispatch may add to
        if new:
            raise ConditionError("'by' is written by Swarm when a Swarm Out dispatch attaches the "
                                 "condition (swarm_out dispatch --todo), never given")
        if by != BY_DISPATCH or kind != "swarm_out_work":
            raise ConditionError("'by' is only 'dispatch', on a swarm_out_work condition")
    if kind == "date":
        if "ref" in value or "states" in value:
            raise ConditionError("a date condition has only 'at' and 'then'")
        at = _at_of(value.get("at"))
        if new and at <= datetime.now(timezone.utc):
            raise ConditionError("the date has already passed: a condition waits for a fact "
                                 "still to come")
        out["at"] = value["at"].strip()
        out["then"] = then
        return out
    if "at" in value:
        raise ConditionError("only a date condition has 'at'")
    ref = value.get("ref")
    if kind == "swarm_out_work":
        ref = ",".join(_work_refs(ref))
    elif not isinstance(ref, str) or not _REF_RE.fullmatch(ref.strip()):
        raise ConditionError("'ref' names the object: up to 300 characters, no spaces, "
                             "not starting with '-'")
    states = value.get("states")
    if states is None:
        if kind not in ("swarm_out_run", "swarm_out_work"):
            raise ConditionError("'states' lists the states that mean the condition holds")
        states = ["accepted"]
    if (not isinstance(states, list) or not states or len(states) > _MAX_STATES
            or not all(isinstance(s, str) and _STATE_RE.fullmatch(s) for s in states)):
        raise ConditionError(f"'states' is a list of 1 to {_MAX_STATES} lowercase words")
    if kind in ("swarm_out_run", "swarm_out_work") and any(s not in SWARM_OUT_STATES for s in states):
        raise ConditionError(f"a Swarm Out run's states are {', '.join(SWARM_OUT_STATES)}")
    out.update(ref=ref.strip(), states=list(dict.fromkeys(states)), then=then)
    if by is not None:
        out["by"] = by
    return out


def _work_refs(ref: Any) -> list[str]:
    """The members of a ``swarm_out_work`` ref: dispatch ids (``so_…``) and plan ids
    (``pl_…``), comma-separated, each once, 1 to MAX_WORK_REFS. ConditionError otherwise."""
    if not isinstance(ref, str) or not ref.strip():
        raise ConditionError("a swarm_out_work 'ref' lists Swarm Out runs (so_…) and plans (pl_…), "
                             "comma-separated")
    members = [m.strip() for m in ref.split(",")]
    if not all(_WORK_REF_RE.fullmatch(m) for m in members):
        raise ConditionError("a swarm_out_work 'ref' lists Swarm Out runs (so_ and 12 hex digits) and "
                             "plans (pl_ and 8 hex digits), comma-separated")
    members = list(dict.fromkeys(members))
    if len(members) > MAX_WORK_REFS:
        raise ConditionError(f"a swarm_out_work condition waits for at most {MAX_WORK_REFS} runs and plans")
    return members


def for_dispatch(member: str) -> dict:
    """The condition a Swarm Out dispatch attaches to the ToDo it carries
    (``swarm_out dispatch --todo``): the run (``so_…``) or the plan (``pl_…``) it went out
    as, accepted, marked ``by: dispatch``. ConditionError for anything else."""
    return {**parse({"kind": "swarm_out_work", "ref": member}, new=True), "by": BY_DISPATCH}


def by_dispatch(cond: Optional[dict]) -> bool:
    """*cond* (parsed) was attached by a Swarm Out dispatch, not given by the person or by
    an agent's ``suggest-done``."""
    return isinstance(cond, dict) and cond.get("by") == BY_DISPATCH and cond.get("kind") == "swarm_out_work"


def add_dispatch(stored: Any, member: str, rejoin: Any = None) -> "tuple[Optional[dict], str, str]":
    """What a dispatch of the run or plan *member* (``so_…`` / ``pl_…``) does to a ToDo whose
    stored condition is *stored*: ``(the condition to write or None, result, reason)``.

    - none: ``attached``, the dispatch's own condition (``for_dispatch``), joined by the
      work *rejoin* names (``dispatch_rejoin``: what the sweep kept when one member of an
      earlier dispatch condition closed, ``open_members``) that can still be accepted, so
      a retry after a sweep waits for the same work as one before it;
    - one no dispatch attached (the person's, an agent's ``suggest-done``, one that cannot
      be read): ``skipped``, left as it is;
    - the dispatch's own, naming *member* already: ``already``;
    - the dispatch's own, naming other work: ``added``, *member* joins it, so the ToDo
      waits for all of it; a member already ``closed`` is dropped (it would only free the
      ToDo at the next sweep, and this dispatch is its next try); past MAX_WORK_REFS:
      ``full``, and the caller removes the condition rather than let part of the work
      close the ToDo.

    Blocking (it reads the members' states)."""
    mine = for_dispatch(member)
    if stored is None or stored == "":
        earlier = [m for m in (rejoin.split(",") if isinstance(rejoin, str) else [])
                   if _WORK_REF_RE.fullmatch(m) and m != member]
        kept = open_members(earlier)[: MAX_WORK_REFS - 1]
        return ({**mine, "ref": ",".join([*kept, member])} if kept else mine), "attached", ""
    try:
        cond = parse(loads_stored(stored) or stored)
    except ConditionError:
        return None, "skipped", "its condition cannot be read (the ToDo sweep removes it); left as it is"
    if not by_dispatch(cond):
        return None, "skipped", ("it already waits for a condition no dispatch attached "
                                 f"({describe_condition(cond)}); left as it is")
    members = cond["ref"].split(",")
    if member in members:
        return None, "already", f"it already waits for {member}"
    kept = open_members(members)
    if len(kept) + 1 > MAX_WORK_REFS:
        return None, "full", (f"it would wait for more than {MAX_WORK_REFS} runs and plans, so its "
                              "condition is removed: one ToDo's work goes out as one plan")
    return {**cond, "ref": ",".join([*kept, member])}, "added", ""


def attachable(cond: dict) -> None:
    """Refuse (ConditionError) a condition that may be given only when a ToDo is made: a
    date (an existing ToDo is never lapsed by a date someone names later)."""
    if cond.get("kind") == "date":
        raise ConditionError("a date is given when the ToDo is made (--expires on add), not "
                             "attached to an existing one")


def dumps(cond: dict) -> str:
    return json.dumps(cond, ensure_ascii=False, sort_keys=True)


def loads_stored(value: Any) -> Optional[dict]:
    """A stored ``done_when`` / ``closed_by`` (a dict the table read parsed, or JSON text) as
    a dict, or None."""
    if isinstance(value, dict):
        return value
    if isinstance(value, str) and value.strip():
        try:
            got = json.loads(value)
        except ValueError:
            return None
        return got if isinstance(got, dict) else None
    return None


def normalize_source_ref(value: Optional[str]) -> Optional[str]:
    """The source object key as compared: whitespace collapsed; a URL with its scheme and host
    lowercased, its fragment and a trailing ``/`` dropped, the value of a query parameter
    named like a credential (token, key, secret, sig, password, auth, session) replaced;
    anything else case-folded. None
    when empty. ConditionError when longer than MAX_SOURCE_REF. The radar CLI
    (s_radar-todo/scripts/todo_db.py ``_normalize_source_ref``) keeps an identical copy."""
    if value is None:
        return None
    text = " ".join(str(value).split())
    if not text:
        return None
    if _URL_RE.match(text):
        parts = urlsplit(text)
        path = parts.path.rstrip("/")
        query = _SECRET_PARAM.sub(lambda m: f"{m.group(1)}{m.group(2)}=REDACTED", parts.query)
        text = urlunsplit((parts.scheme.lower(), parts.netloc.lower(), path, query, ""))
    else:
        text = text.casefold()
    if len(text) > MAX_SOURCE_REF:
        raise ConditionError(f"source_ref is at most {MAX_SOURCE_REF} characters")
    return text


# ── observing a fact ─────────────────────────────────────────────────────────

def toolkit_kinds() -> dict[str, str]:
    """The kinds the installed toolkit declares (``[todo_conditions]``): kind -> its command
    line, a toolkit-relative program resolved. {} with no toolkit, no table, or a table that
    cannot be used (logged)."""
    from core import internal_toolkit as tk
    try:
        data = tk._manifest_data()
    except tk.ToolkitError as exc:
        logger.warning("todo_conditions: the toolkit manifest cannot be read: %s", exc)
        return {}
    table = (data or {}).get("todo_conditions")
    if table is None:
        return {}
    if not isinstance(table, dict):
        logger.warning("todo_conditions: %s [todo_conditions] is not a table", tk.MANIFEST)
        return {}
    out: dict[str, str] = {}
    for kind, line in table.items():
        if not isinstance(kind, str) or not _KIND_RE.fullmatch(kind) or kind in BUILTIN_KINDS:
            logger.warning("todo_conditions: [todo_conditions] kind %r is not usable", kind)
            continue
        try:
            out[kind] = _toolkit_command(line, tk.toolkit_dir())
        except ConditionError as exc:
            logger.warning("todo_conditions: [todo_conditions] %s: %s", kind, exc)
    return out


def _toolkit_command(line: Any, toolkit) -> str:
    """*line* resolved as a code host profile's command is (``code_host_profiles.
    _toolkit_command``: a toolkit-relative first word resolved inside *toolkit*, one that
    leaves it or names no file refused; an absolute program or one on PATH as written)."""
    from core.code_host_profiles import ProfileError, _toolkit_command as resolve
    try:
        return resolve(line, "condition command", toolkit, "toolkit.toml [todo_conditions]")
    except ProfileError as exc:
        raise ConditionError(str(exc)) from None


def _run_toolkit(command: str, ref: str) -> "Optional[tuple[str, bool]]":
    """``(state, final)`` *command* answers for *ref*, or None (failed, timed out,
    unreadable). Blocking."""
    from core import internal_toolkit as tk
    from core import process_group
    try:
        # its own process group (core.process_group): a timeout, or anything the command
        # leaves running, ends the whole group
        done = process_group.run([*shlex.split(command), ref], cwd=str(tk.toolkit_dir()),
                                 stdin=subprocess.DEVNULL, capture_output=True, text=True,
                                 timeout=TOOLKIT_TIMEOUT_S)
    except subprocess.TimeoutExpired:
        logger.warning("todo_conditions: %s did not answer within %ss", command[:80], TOOLKIT_TIMEOUT_S)
        return None
    except OSError as exc:
        logger.warning("todo_conditions: %s cannot run (%s)", command[:80], type(exc).__name__)
        return None
    if done.returncode != 0:
        logger.info("todo_conditions: %s exited %s", command[:80], done.returncode)
        return None
    stdout = done.stdout
    lines = [ln for ln in (stdout or "").splitlines() if ln.strip()]
    try:
        answer = json.loads(lines[-1]) if lines else None
    except ValueError:
        answer = None
    state = answer.get("state") if isinstance(answer, dict) else None
    if not isinstance(state, str) or not _STATE_RE.fullmatch(state):
        logger.info("todo_conditions: %s gave no {\"state\": <word>} answer", command[:80])
        return None
    return state, answer.get("final") is True


def _swarm_out_state(ref: str) -> Optional[str]:
    from core import swarm_out_results, swarm_out_settle
    if not swarm_out_results.DISPATCH_ID_RE.fullmatch(ref):
        return None
    try:
        return swarm_out_settle.closed_state(swarm_out_settle.load(ref), ref) or "open"
    except Exception as exc:  # noqa: BLE001 — an unreadable record is unknown, never a fact
        logger.warning("todo_conditions: Swarm Out run %s unreadable (%s)", ref, type(exc).__name__)
        return None


def open_members(members: list[str]) -> list[str]:
    """The members of a ``swarm_out_work`` condition that can still be accepted (any state
    but ``closed``; one that cannot be read is kept). Blocking."""
    return [m for m in members if _member_state(m) != "closed"]


def _member_state(ref: str) -> Optional[str]:
    """``accepted`` / ``closed`` / ``open`` of one ``swarm_out_work`` member, or None when it
    cannot be read: a run's local settle record; a plan's ``swarm_out_plans.outcome``
    (accepted only once it is finished and all its packages are, so a plan that can still
    take another wave never reads accepted)."""
    if ref.startswith("so_"):
        return _swarm_out_state(ref)
    from core import swarm_out_plans
    try:
        return swarm_out_plans.outcome(ref)
    except Exception as exc:  # noqa: BLE001 — an unreadable plan is unknown, never a fact
        logger.warning("todo_conditions: Swarm Out plan %s unreadable (%s)", ref, type(exc).__name__)
        return None


def _work_state(ref: str) -> Optional[str]:
    """All of a ``swarm_out_work`` condition's members: ``closed`` when one is (it can no
    longer be accepted), else None when one cannot be read, ``accepted`` when every one is,
    else ``open``."""
    got = [_member_state(m) for m in ref.split(",")]
    if "closed" in got:
        return "closed"
    if None in got:
        return None
    return "accepted" if all(g == "accepted" for g in got) else "open"


def observe(cond: dict, *, now: Optional[datetime] = None,
            kinds: Optional[dict[str, str]] = None) -> Optional[dict]:
    """``{"met", "observed", "source", "final"}`` for the parsed *cond*, or None when the fact
    cannot be read here. ``final``: the observed state will not change any more (a Swarm Out
    run ``closed``, a toolkit answer marked final). *kinds*: the toolkit's declarations as
    read once by the sweep (read here when not given). Blocking (a toolkit command, file
    reads)."""
    kind = cond["kind"]
    if kind == "date":
        at = _at_of(cond["at"])
        passed = (now or datetime.now(timezone.utc)) >= at
        return {"met": passed, "observed": "passed" if passed else "not_yet", "source": "date",
                "final": passed}
    if kind in ("swarm_out_run", "swarm_out_work"):
        state = (_swarm_out_state if kind == "swarm_out_run" else _work_state)(cond["ref"])
        source, final = kind, state == "closed"
    else:
        command = (toolkit_kinds() if kinds is None else kinds).get(kind)
        if command is None:
            return None
        got, source = _run_toolkit(command, cond["ref"]), "toolkit"
        state, final = got if got else (None, False)
    if state is None:
        return None
    return {"met": state in cond["states"], "observed": state, "source": source, "final": final}


def evidence_of(cond: dict, obs: dict) -> dict:
    """What ``closed_by`` stores: the condition, what was observed, by which reader, when."""
    return {"by": "swarm", "condition": cond, "observed": obs["observed"], "source": obs["source"],
            "then": cond["then"],
            "checked_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S+00:00")}


def describe(evidence: dict) -> str:
    """One line saying which fact was seen, for a note."""
    cond = evidence.get("condition") or {}
    when = evidence.get("checked_at", "")
    if cond.get("kind") == "date":
        return f"the date {cond.get('at')} has passed (checked {when})"
    return f"{describe_condition(cond)} is {evidence.get('observed')} (checked {when})"


def describe_condition(cond: dict) -> str:
    """What *cond* (parsed) waits on, in a few words, without its state."""
    if cond.get("kind") == "date":
        return f"the date {cond.get('at')}"
    if cond.get("kind") == "swarm_out_run":
        return f"Swarm Out run {cond.get('ref')}"
    if cond.get("kind") == "swarm_out_work":
        return f"Swarm Out work {str(cond.get('ref') or '').replace(',', ', ')}"
    return f"{cond.get('kind')} {cond.get('ref')}"


def owner_is_person(row: dict) -> bool:
    """The person made this ToDo: any source type not in ``SWARM_SOURCE_TYPES`` (``manual``,
    and a type added later), so only their Confirm closes it."""
    return str(row.get("source_type") or "") not in SWARM_SOURCE_TYPES


# ── the check ────────────────────────────────────────────────────────────────

async def check_row(row: dict, kinds: Optional[dict[str, str]] = None) -> str:
    """Check one open ToDo's condition: ``closed`` (Swarm's, closed with evidence),
    ``suggested`` (the person's, put into their review), ``detached`` (the fact can no
    longer come, or the stored condition cannot be read at all: the condition removed, the
    ToDo open work again), ``unchanged`` or ``invalid`` (unreadable, and the removal lost a
    race). *kinds*: the toolkit's declarations as the sweep read them."""
    from core.todo_manager import todo_manager
    try:
        cond = parse(loads_stored(row.get("done_when")) or row.get("done_when"))
    except ConditionError as exc:
        # never checkable (a raw write, an older shape): removed with a note once, instead
        # of failing on every sweep while the ToDo waits for nothing
        logger.warning("todo_conditions: ToDo %s has an unusable condition: %s", str(row.get("id"))[:8], exc)
        dropped = await todo_manager.detach_condition(row, None, why=str(exc))
        return "invalid" if not dropped else "detached"
    person = owner_is_person(row)
    if person and row.get("review_state"):
        return "unchanged"           # already waiting for the person: nothing to add
    obs = await asyncio.to_thread(observe, cond, kinds=kinds)
    if obs is None:
        return "unchanged"
    evidence = evidence_of(cond, obs)
    if not obs["met"]:
        if obs.get("final"):
            # a dispatch's condition: what of its work can still be accepted is kept for the
            # ToDo's next dispatch (``add_dispatch`` rejoin), so a retry never waits for less
            keep = (await asyncio.to_thread(open_members, cond["ref"].split(","))
                    if by_dispatch(cond) else [])
            return ("detached" if await todo_manager.detach_condition(row, evidence, keep=keep)
                    else "unchanged")
        return "unchanged"
    if person:
        note = (f"[{evidence['checked_at']}] Its condition holds: {describe(evidence)}. "
                "Confirm to close it.")
        moved = await todo_manager.to_review(row["id"], note, source="condition", suggested=True,
                                             marks={"review_suggested_then": cond["then"]})
        return "suggested" if moved else "unchanged"
    return "closed" if await todo_manager.close_on_fact(row, evidence) else "unchanged"


async def check_one(todo_id: str) -> str:
    """``check_row`` for one ToDo, read now; ``unchanged`` when it is not open or has none."""
    from core.todo_manager import ACTIVE_STATUSES
    from database import db
    row = await db.todos.get(todo_id)
    if not row or row.get("status") not in ACTIVE_STATUSES or not row.get("done_when"):
        return "unchanged"
    return await check_row(row)


async def sweep() -> dict[str, int]:
    """Check every open ToDo that carries a condition, at most SWEEP_CONCURRENCY at a time,
    the toolkit's declarations read once. One ToDo's failure is logged and does not stop the
    others."""
    from core.todo_manager import ACTIVE_STATUSES
    from database import db
    counts = {"checked": 0, "closed": 0, "suggested": 0, "detached": 0}
    rows = await db.todos.list_with_condition(status_in=ACTIVE_STATUSES)
    if not rows:
        return counts
    kinds = await asyncio.to_thread(toolkit_kinds)
    gate = asyncio.Semaphore(SWEEP_CONCURRENCY)

    async def one(row: dict) -> None:
        async with gate:
            counts["checked"] += 1
            try:
                result = await check_row(row, kinds)
            except Exception:  # noqa: BLE001 — one ToDo never stops the sweep
                logger.warning("todo_conditions: checking ToDo %s failed", str(row.get("id"))[:8],
                               exc_info=True)
                return
            if result in counts:
                counts[result] += 1
    await asyncio.gather(*(one(r) for r in rows))
    if counts["closed"] or counts["suggested"] or counts["detached"]:
        logger.info("todo_conditions: %d checked, %d closed, %d to review, %d no longer waiting",
                    counts["checked"], counts["closed"], counts["suggested"], counts["detached"])
    return counts


_SWEEP_TASK: "Optional[asyncio.Task]" = None


def start_sweep() -> bool:
    """Start ``sweep`` in a task of its own, unless the last one still runs (a slow toolkit
    check never holds up the caller, and sweeps never pile up). True when one was started.
    Must be called on the event loop."""
    global _SWEEP_TASK
    if _SWEEP_TASK is not None and not _SWEEP_TASK.done():
        return False

    async def run() -> None:
        try:
            await sweep()
        except Exception:  # noqa: BLE001 — logged; the next maintenance cycle tries again
            logger.warning("todo_conditions: the sweep failed", exc_info=True)
    _SWEEP_TASK = asyncio.get_running_loop().create_task(run(), name="todo_conditions.sweep")
    return True


__all__ = ["BUILTIN_KINDS", "BY_DISPATCH", "ConditionError", "MAX_WORK_REFS", "SWARM_SOURCE_TYPES",
           "add_dispatch", "open_members", "attachable", "by_dispatch", "check_one", "check_row", "describe",
           "describe_condition", "dumps", "evidence_of", "for_dispatch", "loads_stored",
           "normalize_source_ref", "observe", "owner_is_person", "parse", "start_sweep", "sweep",
           "toolkit_kinds"]
