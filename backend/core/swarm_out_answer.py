"""swarm_out_answer: the runs answer as ``GET /api/swarm-out/runs`` sends it.

The in-process snapshot (core/swarm_out ``snapshot``) holds each run's whole dispatch log
row: a new round is sent from it, the settle and pin code read it. The desktop polls the
answer every 30 seconds and the CLI's ``runs`` prints it, and neither reads the parts a
dispatch keeps for the machine it goes to. With 709 runs those parts were 19 of the 24 MB of
every poll. ``encode`` leaves them out of the bytes, and only there: the log, the snapshot
and every reader in this process keep the whole row.

Before a reader of the route uses a field named here, take it off the list. A new field of a
row is sent unless it is added here.

Exports: encode, ROW_LEFT_OUT, AGENT_LEFT_OUT.
"""
from __future__ import annotations

import json
from typing import Any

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


def encode(data: dict[str, Any], as_of: list[dict[str, Any]]) -> bytes:
    """*data* (the runs answer) as the route's JSON body. *as_of*: for each row, in order,
    the fields that are of this answer and not of the snapshot (core/swarm_out
    ``runs_body``). CPU work: run it off the event loop. Row by row, so other threads get
    their turn between two rows."""
    rows = b",".join([_dumps(_row(r, x)) for r, x in zip(data.get("runs") or [], as_of)])
    rest = _dumps({k: v for k, v in data.items() if k != "runs"})
    return b'{"runs":[' + rows + b"]" + (b"," + rest[1:] if rest != b"{}" else b"}")
