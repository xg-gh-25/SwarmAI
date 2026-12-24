"""ToDo admission: the field checks every ToDo create passes, whoever writes it (design
docs/design/2026-12-24-todo-admission-and-close-judge.md §3).

``check(data, by_person=...)`` is called by ``todo_manager.create`` for every source:
the app's form and the person's own clicks (``POST /api/todos`` with the person's
caller) and the radar skill's CLI (which creates through the same route, as an agent,
when the person asked for the ToDo). No model creates a ToDo on its own: an
``ai_detected`` create is refused before admission (``todo_manager.AutomaticToDoRefused``,
the person's rule of 2026-12-24). It looks at the fields only and raises
``AdmissionError`` (a ValueError: the route answers 400) naming what is missing:

- ``priority`` is high, medium or low: ``none`` is never written;
- ``owner`` is person or swarm;
- ``owner=swarm`` needs ``start_when``: a condition a machine can check that does not
  hold yet (``parse_start``). Swarm's work with nothing to wait for is no ToDo: it goes
  to Swarm Out now, or is dropped (``NO_START``);
- a ToDo a model writes (``by_person`` False) also needs ``priority_reason`` (one
  sentence), ``next_step`` and ``acceptance`` in its work packet (``acceptance`` is what
  the close judge checks the work against), and, when it is the person's, a
  ``person_reason`` from ``PERSON_REASONS`` (§3.2, the four reasons of AGENT.md
  § Escalation, Needs You admission). The person's own ToDo needs neither: what they
  ask for is what they want.

``effective_owner(row)`` is who must act on a stored ToDo: its ``owner``, or for a row
written before the field existed a default from where it came from (§8: ``manual``,
``email``, ``slack``, ``meeting`` and a ToDo a Bot made before 2026-12-24 are the person's,
any other Swarm's).
``SQL_EFFECTIVE_OWNER`` is the same rule as a SQL expression over the ``todos`` table
(``owner_sql`` builds it for a table that lacks a column).

``owner`` says who must act. Who closes a ToDo on a met ``done_when`` fact stays decided
by who made it (``core.todo_conditions.owner_is_person``): that rule is unchanged.

Public: ``PRIORITIES``, ``OWNERS``, ``PERSON_REASONS``, ``NO_START``, ``AdmissionError``,
``parse_start``, ``check``, ``effective_owner``, ``SQL_EFFECTIVE_OWNER``, ``owner_sql``.
"""
from __future__ import annotations

import json
from typing import Any, Optional

PRIORITIES = ("high", "medium", "low")
OWNERS = ("person", "swarm")
PERSON_REASONS = ("intent", "irreversible", "privacy", "account")
#: the source types whose ToDos written before ``owner`` existed are the person's (§8)
LEGACY_PERSON_TYPES = ("manual", "email", "slack", "meeting")
#: the ``source`` a ToDo a Bot made carries (Bots made ToDos until 2026-12-24; their rows stay)
BOT_SOURCE_PREFIX = "Bot "
#: what a refused Swarm ToDo with nothing to wait for is told (§3.1)
NO_START = ("a ToDo of Swarm's (owner=swarm) needs start_when: a condition a machine can "
            "check that does not hold yet (a date still to come, a Swarm Out run or plan to be "
            "accepted, a state the toolkit reads). Work that can start now is no ToDo: hand it "
            "to Swarm Out now; work not worth doing is dropped")
MAX_REASON = 500
MAX_NOTE = 300
_START_KEYS = frozenset({"kind", "ref", "states", "at", "note"})


class AdmissionError(ValueError):
    """Why a ToDo is not written (the route answers 400 with it)."""


def _value(v: Any) -> Any:
    return getattr(v, "value", v)


def parse_start(value: Any) -> dict:
    """*value* as a ``start_when`` to store, or AdmissionError: a JSON object of the
    shape of a completion condition (core/todo_conditions) without ``then``/``by``: a
    ``date`` (``at``, still to come) or a kind the machine checks (``swarm_out_run``,
    ``swarm_out_work``, or one the internal toolkit declares) with ``ref`` and
    ``states``; plus an optional ``note`` (at most MAX_NOTE characters): the part a
    machine cannot check, kept for whoever takes the ToDo. A Swarm Out run or plan already
    in one of its states does not wait for anything: refused."""
    from core import todo_conditions as tc
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except ValueError:
            raise AdmissionError("start_when is a JSON object") from None
    if not isinstance(value, dict):
        raise AdmissionError("start_when is a JSON object, e.g. "
                             '{"kind": "date", "at": "2026-12-31"}')
    extra = set(value) - _START_KEYS
    if extra:
        raise AdmissionError(f"start_when has unknown keys {sorted(extra)}")
    note = value.get("note")
    if note is not None and (not isinstance(note, str) or len(note) > MAX_NOTE):
        raise AdmissionError(f"start_when.note is text of at most {MAX_NOTE} characters")
    kind = value.get("kind")
    cond = {k: value[k] for k in ("kind", "ref", "states", "at") if k in value}
    if kind == "date":
        cond["then"] = "expire"          # the condition parser's form of a date
    try:
        parsed = tc.parse(cond, new=True)
    except tc.ConditionError as exc:
        raise AdmissionError(f"start_when: {exc}") from None
    if parsed["kind"] not in tc.BUILTIN_KINDS and parsed["kind"] not in tc.toolkit_kinds():
        raise AdmissionError(f"start_when: no machine here checks a {parsed['kind']!r} condition "
                             f"(built in: {', '.join(tc.BUILTIN_KINDS)}, or a kind the toolkit declares)")
    if parsed["kind"] in ("swarm_out_run", "swarm_out_work"):
        seen = tc.observe(parsed)
        if seen is not None and seen.get("met"):
            raise AdmissionError("start_when already holds: " + NO_START)
    out = {k: v for k, v in parsed.items() if k not in ("then", "by")}
    if note:
        out["note"] = " ".join(note.split())
    return out


def _packet(linked_context: Optional[str]) -> dict:
    try:
        ctx = json.loads(linked_context) if linked_context else {}
    except (TypeError, ValueError):
        return {}
    return ctx if isinstance(ctx, dict) else {}


def check(data: Any, *, by_person: bool) -> dict:
    """The admission of one ToDo create (module docstring): the fields to store
    (``owner``, ``person_reason``, ``start_when`` as JSON text, ``priority_reason``), or
    AdmissionError. Blocking only for a Swarm Out ``start_when`` (a local record read)."""
    priority = _value(getattr(data, "priority", None))
    if priority not in PRIORITIES:
        raise AdmissionError("a ToDo needs a priority: high, medium or low (none is not written)")
    owner = _value(getattr(data, "owner", None))
    if owner not in OWNERS:
        raise AdmissionError("a ToDo needs an owner: person (only the person can do it) or swarm")
    reason = _value(getattr(data, "person_reason", None))
    if reason is not None and reason not in PERSON_REASONS:
        raise AdmissionError(f"person_reason is one of {', '.join(PERSON_REASONS)}")
    priority_reason = " ".join(str(getattr(data, "priority_reason", None) or "").split())
    if len(priority_reason) > MAX_REASON:
        raise AdmissionError(f"priority_reason is at most {MAX_REASON} characters")
    if not by_person:
        if not priority_reason:
            raise AdmissionError("a ToDo a model writes needs priority_reason: one sentence on why "
                                 "this priority")
        packet = _packet(getattr(data, "linked_context", None))
        missing = [k for k in ("next_step", "acceptance") if not str(packet.get(k) or "").strip()]
        if missing:
            raise AdmissionError(f"a ToDo a model writes needs {' and '.join(missing)} in its work "
                                 "packet (acceptance: what counts as done, checked by the close judge)")
        if owner == "person" and reason is None:
            raise AdmissionError("a ToDo a model gives the person needs person_reason: "
                                 f"{', '.join(PERSON_REASONS)} (only what the person alone can "
                                 "decide is theirs; anything else is Swarm's)")
    start = getattr(data, "start_when", None)
    start_when = None
    if owner == "swarm":
        if start is None:
            raise AdmissionError(NO_START)
        start_when = json.dumps(parse_start(start), ensure_ascii=False, sort_keys=True)
    elif start is not None:
        raise AdmissionError("start_when is for a ToDo of Swarm's (owner=swarm)")
    return {"owner": owner, "person_reason": reason if owner == "person" else None,
            "start_when": start_when, "priority_reason": priority_reason or None}


def effective_owner(row: Any) -> str:
    """Who must act on a stored ToDo (module docstring)."""
    get = row.get if hasattr(row, "get") else (lambda k, d=None: getattr(row, k, d))
    owner = _value(get("owner"))
    if owner in OWNERS:
        return str(owner)
    source_type = str(_value(get("source_type")) or "")
    if source_type in LEGACY_PERSON_TYPES:
        return "person"
    if source_type == "ai_detected" and str(get("source") or "").startswith(BOT_SOURCE_PREFIX):
        return "person"
    return "swarm"


#: ``effective_owner`` over the ``todos`` table (a store with the ``owner`` column)
SQL_EFFECTIVE_OWNER = (
    "COALESCE(owner, CASE WHEN source_type IN ('manual','email','slack','meeting') "
    "OR (source_type = 'ai_detected' AND COALESCE(source, '') LIKE 'Bot %') "
    "THEN 'person' ELSE 'swarm' END)")



def owner_sql(columns: "set[str] | frozenset[str]") -> str:
    """``SQL_EFFECTIVE_OWNER`` for a ``todos`` table with *columns*: a store not migrated
    yet (no ``owner``) is read by where each ToDo came from, and one with neither
    ``owner`` nor ``source_type`` counts every ToDo as the person's (nothing says
    otherwise)."""
    if "source_type" not in columns:
        return "COALESCE(owner, 'person')" if "owner" in columns else "'person'"
    source = "COALESCE(source, '')" if "source" in columns else "''"
    legacy = ("CASE WHEN source_type IN ('manual','email','slack','meeting') "
              f"OR (source_type = 'ai_detected' AND {source} LIKE 'Bot %') "
              "THEN 'person' ELSE 'swarm' END")
    return f"COALESCE(owner, {legacy})" if "owner" in columns else f"({legacy})"


__all__ = ["AdmissionError", "NO_START", "OWNERS", "PERSON_REASONS", "PRIORITIES",
           "SQL_EFFECTIVE_OWNER", "check", "effective_owner", "owner_sql", "parse_start"]
