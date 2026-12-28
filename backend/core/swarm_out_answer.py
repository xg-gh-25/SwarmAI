"""swarm_out_answer: the runs answer as ``GET /api/swarm-out/runs`` sends it.

The in-process snapshot (core/swarm_out ``snapshot``) holds each run's whole dispatch log
row: a new round is sent from it, the settle and pin code read it. The desktop polls the
answer every 30 seconds for as long as it is open. Whole, it was 24 MB for 709 runs; without
the parts only the Hive needs still 5 MB for 771, nearly all of it runs that ended long ago,
and building and reading it held up everything else the app asked at the time. So a list gets
what its rows show, and a run's own page the rest:

- **a list row** (``list_row``) holds the fields named in ``ROW_FIELDS`` and the parts of its
  ``project_agent``, ``result``, ``funnel`` and ``settle`` named beside it: what a list, a
  count, a card or the history's figures read (desktop services/swarmOut ``SwarmOutRun``). An
  empty value is sent as it is: a run with no command is not one that names none;
- **a whole row** (``whole_row``) is what ``GET /runs/{id}`` answers when a run is opened, and
  ``GET /runs`` answers a caller that does not ask for the table: the CLI (an agent reads its
  runs there), an app window opened before an update. It leaves out only what no reader of
  these routes uses (``ROW_LEFT_OUT``, ``AGENT_LEFT_OUT``).

Before a list reads another field of a row, name it here; its type in the desktop is the same
list, so a reader of a field that is not sent does not compile.

The rows travel as a table (``pack``), because the names of the fields in front of the values
of 800 rows weigh more than the values: ``{"n": rows, "cols": {field: [value per row]},
"same": {field: [values]}}``. A field inside a part is named by its path (``result.ended_at``);
a column under ``same`` holds each value's place in that list instead of the value (a Hive's
name, a stage). null: the row does not say. ``unpack`` is the way back (desktop
services/runsTable).

An answer carries a ``token`` (a hash of what it says), and a reader that sends the token of
the answer it holds gets only the difference (``Answer.since``):

- the same token: ``{"token", "unchanged": true}``;
- a token this process still knows: the whole answer without ``table``, plus ``since`` (that
  token), ``ids`` (every run's dispatch id, in order) and ``changed`` (a table of the rows that
  are new or say something else); the reader puts the rest from what it holds
  (desktop services/swarmOut ``mergeRuns``);
- any other token (an older answer, another process): the whole answer.

Exports: encode_answer, encode_whole, Answer, list_row, whole_row, pack, unpack, ROW_FIELDS,
AGENT_FIELDS, RESULT_FIELDS, ROW_LEFT_OUT, AGENT_LEFT_OUT.
"""
from __future__ import annotations

import hashlib
import json
from collections import OrderedDict
from typing import Any, Callable, Iterable, Optional

#: of a run's row: what a new round of it is sent (core/swarm_out ``_round_message``,
#: ``_rerun_on_new_round``)
ROW_LEFT_OUT = ("round_task", "work_checks")
#: of its ``project_agent``: the Brain's rules as they were rendered for the Hive, and the
#: checks' commands (how each check went is ``result.checks``, by its id)
AGENT_LEFT_OUT = ("policies", "validations")

#: what a list row holds as the snapshot has it
ROW_FIELDS = ("dispatch_id", "hive_id", "hive", "hive_alias", "session_id", "session_unknown", "title", "sent_at",
              "state", "state_reason", "stage", "why", "actions", "end", "cleanup_soon", "stuck", "sending",
              "person_decisions", "owner_session", "needs_person", "parent_run", "wp", "plan", "machine",
              "live_stage", "live_now")
#: ... and of its parts
AGENT_FIELDS = ("brain", "mode", "profile", "returns", "execution")
RESULT_FIELDS = ("ended", "provisional", "ended_at", "active_s", "active_partial", "turns", "tokens", "cost_usd",
                 "cost_partial")
_SETTLED = ("accepted", "closed")


def _plain(v: Any) -> bytes:
    return _ENCODER.encode(v).encode("utf-8")


def _odd(v: Any) -> Any:
    from pydantic_core import to_jsonable_python
    return to_jsonable_python(v)


_ENCODER = json.JSONEncoder(ensure_ascii=False, allow_nan=False, separators=(",", ":"), default=_odd)


def _dumps(value: Any) -> bytes:
    # as FastAPI answers a dict: starlette's JSON, a value that is not plain JSON through
    # pydantic, NaN and infinity as null (one bad number never fails the whole answer)
    try:
        return _plain(value)
    except ValueError:
        from pydantic_core import to_jsonable_python
        return _plain(to_jsonable_python(value, inf_nan_mode="null"))


# ── the rows ─────────────────────────────────────────────────────────────────

def _pick(part: Any, keys: Iterable[str]) -> dict[str, Any]:
    return {k: part[k] for k in keys if k in part} if isinstance(part, dict) else {}


def _dicts(value: Any) -> list[dict[str, Any]]:
    return [x for x in value if isinstance(x, dict)] if isinstance(value, list) else []


def _list_result(row: dict[str, Any]) -> dict[str, Any]:
    """The parts of a run's result its rows, counts and figures read."""
    res = row.get("result")
    if not isinstance(res, dict):
        return {}
    from core import swarm_out_settle
    out = _pick(res, RESULT_FIELDS)
    if res.get("final_at") != res.get("ended_at"):
        out["final_at"] = res.get("final_at")
    if (res.get("execution_check") or {}).get("state") == "differs":
        out["execution_check"] = res["execution_check"]
    if not isinstance(row.get("project_agent"), dict):      # an older dispatch: the result says it
        out["project_agent"] = _pick(res.get("project_agent"), ("brain", "mode", "profile"))
    pipe = res.get("pipeline")
    if isinstance(pipe, dict):
        out["pipeline"] = {**_pick(pipe, ("run_id", "profile")),
                           "audit": [_pick(a, ("dim", "verdict")) for a in _dicts(pipe.get("audit"))]}
    spans = _dicts(res.get("turn_spans"))
    if spans and spans[-1].get("end") is None:              # the round that runs: since when
        out["turn_spans"] = [_pick(spans[-1], ("start", "end"))]
    work = res.get("work") if isinstance(res.get("work"), dict) else {}
    commits = sum(r.get("commits_total") or 0 for r in _dicts(work.get("repos")))
    repos = [{"commits_total": commits}] if commits else None
    if repos and any(swarm_out_settle.only_on_the_hive(r) for r in _dicts(work.get("repos"))):
        repos[0]["unsealed"] = True         # what discarding the run would lose
    out["work"] = {"repos": repos,
                   "files": [{"kind": "other"}] if work.get("files") else None,
                   "human": _pick(work.get("human"), ("answered_questions", "said"))}
    return out


def _list_funnel(row: dict[str, Any]) -> dict[str, Any]:
    funnel = row.get("funnel")
    if not isinstance(funnel, dict):
        return {}
    gates = [_pick(g, ("key", "state")) for g in _dicts(funnel.get("gates"))]
    # a run that is over stands at the last gate it reached; the others are its page's
    return {**_pick(funnel, ("current", "reruns")), "gates": gates[-1:] if row.get("stage") in _SETTLED else gates,
            "ask": _pick(funnel.get("ask"), ("state", "at"))}


def list_row(r: dict[str, Any], as_of: Optional[dict[str, Any]] = None) -> dict[str, Any]:
    """A run as a list gets it (module docstring). *as_of*: the fields that are of this
    answer and not of the snapshot (core/swarm_out ``runs_body``)."""
    row = dict(r)       # one C-level copy: the event loop may put a ``sending`` on it meanwhile
    row.pop("sending", None)
    row.update(as_of or {})
    settle = row.get("settle") if isinstance(row.get("settle"), dict) else {}
    settled = _pick(settle.get("settled"), ("at", "outcome"))
    out = {**_pick(row, ROW_FIELDS), "project_agent": _pick(row.get("project_agent"), AGENT_FIELDS),
           "result": _list_result(row), "funnel": _list_funnel(row),
           "settle": {**_pick(settle, ("code", "why_not")), "settled": settled},
           "rounds": [_pick(x, ("carrier",)) for x in _dicts(row.get("rounds"))][-1:]}
    # an owner the row does not know of is not "nobody": the session that sent it stands in
    if "owner_session" not in row and row.get("dispatched_from"):
        out["dispatched_from"] = row["dispatched_from"]
    return out


def whole_row(r: Any, as_of: Optional[dict[str, Any]] = None) -> Any:
    """A run as its own page and the CLI get it (module docstring)."""
    if not isinstance(r, dict):
        return r
    # one C-level copy: the event loop may put a row's ``sending`` on it, or take it off,
    # while this runs in a thread
    out = dict(r)
    for k in ROW_LEFT_OUT:
        out.pop(k, None)
    agent = out.get("project_agent")
    if isinstance(agent, dict):
        out["project_agent"] = {k: v for k, v in agent.items() if k not in AGENT_LEFT_OUT}
    out.pop("sending", None)
    out.update(as_of or {})
    return out


# ── the table ────────────────────────────────────────────────────────────────

def _leaves(row: dict[str, Any], path: str = "") -> Iterable[tuple[str, Any]]:
    for k, v in row.items():
        if isinstance(v, dict):
            yield from _leaves(v, f"{path}{k}.")
        elif v is not None:
            yield path + k, v


def pack(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """*rows* as a table (module docstring)."""
    cols: dict[str, list] = {}
    for i, row in enumerate(rows):
        for field, value in _leaves(row):
            cols.setdefault(field, [None] * len(rows))[i] = value
    same: dict[str, list] = {}
    for field, col in cols.items():
        place: dict[Any, int] = {}
        values: list = []
        at: list[int] = []
        for v in col:
            k = _dumps(v) if isinstance(v, list) else (type(v), v)      # 1, 1.0 and True are three values
            if k not in place:
                place[k] = len(values)
                values.append(v)
                if len(values) * 3 > len(rows):
                    break                   # mostly different values: a list of them saves nothing
            at.append(place[k])
        else:
            same[field] = values
            cols[field] = at
    return {"n": len(rows), "cols": cols, "same": same}


def unpack(table: dict[str, Any]) -> list[dict[str, Any]]:
    """The rows of a table, without the fields a row does not have."""
    rows: list[dict[str, Any]] = [{} for _ in range(table["n"])]
    for field, col in table["cols"].items():
        values = table["same"].get(field)
        *parents, leaf = field.split(".")
        for row, cell in zip(rows, col):
            value = cell if values is None else values[cell]
            if value is None:
                continue
            for p in parents:
                row = row.setdefault(p, {})
            row[leaf] = value
    return rows


# ── the answer ───────────────────────────────────────────────────────────────

class Answer:
    """One runs answer, encoded: ``body`` whole, ``since(known)`` what a reader needs that
    holds the answer whose token is *known*."""

    def __init__(self, rows: list[dict[str, Any]], rest: dict[str, Any]):
        self._rows, self._rest = rows, _dumps(rest)
        ids = (r.get("dispatch_id") for r in rows)
        self._ids = [i if isinstance(i, str) and i else None for i in ids]
        prints = [hashlib.sha1(_dumps(r), usedforsecurity=False).digest() for r in rows]
        self.digests = {i: d for i, d in zip(self._ids, prints) if i}
        # a row without an id, or two with one id, cannot be named: such an answer is only sent whole
        self.named = len(self.digests) == len(rows)
        h = hashlib.sha1(self._rest, usedforsecurity=False)
        for d in prints:
            h.update(d)
        self.token = h.hexdigest()
        self.body = self._join(b'"table":' + _dumps(pack(rows)))

    def _join(self, first: bytes) -> bytes:
        token = b'"token":' + _dumps(self.token)
        return b"{" + first + b"," + token + (b"," + self._rest[1:] if self._rest != b"{}" else b"}")

    def since(self, known: Optional[str]) -> bytes:
        if known and known == self.token:
            return b'{"token":' + _dumps(self.token) + b',"unchanged":true}'
        held = _HELD.get(known) if known and self.named else None
        if held is None:
            return self.body
        changed = [r for i, r in zip(self._ids, self._rows) if held.get(i) != self.digests[i]]
        return self._join(b'"since":' + _dumps(known) + b',"ids":' + _dumps(self._ids)
                          + b',"changed":' + _dumps(pack(changed)))


#: token -> {dispatch id: hash of its row} of the last answers: what a reader's token stands for
_HELD: "OrderedDict[str, dict[str, bytes]]" = OrderedDict()
_HELD_MAX = 8


def _hold(answer: Answer) -> None:
    if answer.named:
        _HELD[answer.token] = answer.digests
        _HELD.move_to_end(answer.token)
        while len(_HELD) > _HELD_MAX:
            _HELD.popitem(last=False)


def _rows(data: dict[str, Any], as_of: list[dict[str, Any]], one: Callable[[dict, dict], Any]) -> list:
    return [one(r, x) for r, x in zip(data.get("runs") or [], as_of) if isinstance(r, dict)]


def _rest(data: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in data.items() if k != "runs"}


def encode_answer(data: dict[str, Any], as_of: list[dict[str, Any]]) -> Answer:
    """*data* (the runs answer) as a list of the desktop gets it. *as_of*: for each row, in
    order, the fields that are of this answer and not of the snapshot (core/swarm_out
    ``runs_body``). CPU work: run it off the event loop."""
    answer = Answer(_rows(data, as_of, list_row), _rest(data))
    _hold(answer)
    return answer


def encode_whole(data: dict[str, Any], as_of: list[dict[str, Any]]) -> bytes:
    """*data* with every row whole, a plain list. CPU work: run it off the event loop. Encoded
    a row at a time: one call for all of it would hold every other thread meanwhile."""
    rows, rest = _rows(data, as_of, whole_row), _dumps(_rest(data))
    return b'{"runs":[' + b",".join(map(_dumps, rows)) + b"]" + (b"," + rest[1:] if rest != b"{}" else b"}")
