"""swarm_out_answer: the runs answer as ``GET /api/swarm-out/runs`` sends it.

The in-process snapshot (core/swarm_out ``snapshot``) holds each run's whole dispatch log
row: a new round is sent from it, the settle and pin code read it. The desktop polls the
answer every 30 seconds and the CLI's ``runs`` prints it, and neither reads the parts a
dispatch keeps for the machine it goes to. With 709 runs those parts were 19 of the 24 MB of
every poll. ``encode_answer`` leaves them out of the bytes, and only there: the log, the snapshot
and every reader in this process keep the whole row.

Before a reader of the route uses a field named here, take it off the list. A new field of a
row is sent unless it is added here.

Even so the answer is some 5 MB for 700 runs, nearly all of them ended long ago and the same
at every poll. So an answer carries a ``token`` (a hash of what it says), and a reader that
sends the token of the answer it holds gets only the difference (``Answer.since``):

- the same token: ``{"token", "unchanged": true}``;
- a token this process still knows: the whole answer without ``runs``, plus ``since`` (that
  token), ``ids`` (every run's dispatch id, in order) and ``changed`` (the rows that are new
  or say something else); the reader puts the rest from what it holds
  (desktop services/swarmOut ``mergeRuns``);
- any other token (an older answer, another process): the whole answer.

Exports: encode_answer, Answer, ROW_LEFT_OUT, AGENT_LEFT_OUT.
"""
from __future__ import annotations

import hashlib
import json
from collections import OrderedDict
from typing import Any, Optional

#: of a run's row: what a new round of it is sent (core/swarm_out ``_round_message``,
#: ``_rerun_on_new_round``)
ROW_LEFT_OUT = ("round_task", "work_checks")
#: of its ``project_agent``: the Brain's rules as they were rendered for the Hive, and the
#: checks' commands (how each check went is ``result.checks``, by its id)
AGENT_LEFT_OUT = ("policies", "validations")


def _dumps(value: Any) -> bytes:
    # as FastAPI answers a dict: starlette's JSON, a value that is not plain JSON through
    # pydantic, NaN and infinity as null (one bad number never fails the whole answer)
    from pydantic_core import to_jsonable_python

    def dumps(v: Any) -> bytes:
        return json.dumps(v, ensure_ascii=False, allow_nan=False, separators=(",", ":"),
                          default=to_jsonable_python).encode("utf-8")
    try:
        return dumps(value)
    except ValueError:
        return dumps(to_jsonable_python(value, inf_nan_mode="null"))


def _row(r: Any, as_of: dict[str, Any]) -> Any:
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
    out.update(as_of)
    return out


class Answer:
    """One runs answer, encoded: ``body`` whole, ``since(known)`` what a reader needs that
    holds the answer whose token is *known*."""

    def __init__(self, rows: list[tuple[Optional[str], bytes]], rest: bytes):
        self._rows, self._rest = rows, rest
        self.digests = {i: hashlib.sha1(b, usedforsecurity=False).digest() for i, b in rows if i}
        # a row without an id, or two with one id, cannot be named: such an answer is only sent whole
        self.named = len(self.digests) == len(rows)
        h = hashlib.sha1(rest, usedforsecurity=False)
        for _i, b in rows:
            h.update(hashlib.sha1(b, usedforsecurity=False).digest())
        self.token = h.hexdigest()
        self.body = self._join(b'"runs":[' + b",".join(b for _i, b in rows) + b"]")

    def _join(self, first: bytes) -> bytes:
        token = b'"token":' + _dumps(self.token)
        return b"{" + first + b"," + token + (b"," + self._rest[1:] if self._rest != b"{}" else b"}")

    def since(self, known: Optional[str]) -> bytes:
        if known and known == self.token:
            return b'{"token":' + _dumps(self.token) + b',"unchanged":true}'
        held = _HELD.get(known) if known and self.named else None
        if held is None:
            return self.body
        changed = b",".join(b for i, b in self._rows if held.get(i) != self.digests[i])
        return self._join(b'"since":' + _dumps(known) + b',"ids":' + _dumps([i for i, _b in self._rows])
                          + b',"changed":[' + changed + b"]")


#: token -> {dispatch id: hash of its row} of the last answers: what a reader's token stands for
_HELD: "OrderedDict[str, dict[str, bytes]]" = OrderedDict()
_HELD_MAX = 8


def _hold(answer: Answer) -> None:
    if answer.named:
        _HELD[answer.token] = answer.digests
        _HELD.move_to_end(answer.token)
        while len(_HELD) > _HELD_MAX:
            _HELD.popitem(last=False)


def encode_answer(data: dict[str, Any], as_of: list[dict[str, Any]]) -> Answer:
    """*data* (the runs answer) as the route sends it. *as_of*: for each row, in order,
    the fields that are of this answer and not of the snapshot (core/swarm_out
    ``runs_body``). CPU work: run it off the event loop. Row by row, so other threads get
    their turn between two rows."""
    rows = []
    for r, x in zip(data.get("runs") or [], as_of):
        rid = r.get("dispatch_id") if isinstance(r, dict) else None
        rows.append((rid if isinstance(rid, str) and rid else None, _dumps(_row(r, x))))
    answer = Answer(rows, _dumps({k: v for k, v in data.items() if k != "runs"}))
    _hold(answer)
    return answer
