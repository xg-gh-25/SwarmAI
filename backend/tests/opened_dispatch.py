"""``swarm_out.dispatch`` for a test that names only a machine.

In production placement opens the run's round on a location first and ``dispatch`` reads it
from ``deadline.opened``; this opens round 1 on the named machine (started when it is
stopped) and then sends, with the location marked in flight as placement marks it."""
from __future__ import annotations

import time
from typing import Any, Optional

from core import swarm_out
from core.carriers.base import EC2, RunHandle


def round_on(inst: dict[str, Any]) -> RunHandle:
    kind = str(inst.get("carrier") or EC2)
    return RunHandle(carrier=kind, location_id=str(inst["id"]), round=1, run_ref=None,
                     address=inst.get("cloudfront_domain") if kind == EC2 else None,
                     auth_ref=f"hive_instances:{inst['id']}", opened_at=time.time())


async def dispatch(hive_ref: str, *args: Any, deadline: Optional[Any] = None, **kwargs: Any) -> dict[str, Any]:
    deadline = deadline or swarm_out._Deadline(swarm_out.DISPATCH_DEADLINE_S)
    with swarm_out._Placed() as placed:
        placed.at(hive_ref)
        inst = await (await swarm_out._machine(hive_ref)).up(deadline)
        deadline.opened = round_on(inst)
        return await swarm_out.dispatch(*args, deadline=deadline, **kwargs)
