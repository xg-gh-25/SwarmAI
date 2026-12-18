"""Claims on a Hive row, and their release when the process that held one is gone.

A Hive row is claimed by setting ``hive_instances.status`` to one of ``CLAIMED`` while
background work runs on it: an update ('updating': hive/provisioner ``claim_update``,
hive/ssh_provisioner ``claim_update``), an SSH machine's restart ('restarting':
ssh_provisioner ``claim_restart``), a retry's or a delete's cleanup ('deleting':
routers/hive ``retry_instance``, hive/provisioner ``cleanup``), and a lifecycle step
(``TRANSIENT``: a deploy queued at create or retry and running, 'pending' and
'provisioning'; an install, 'installing'; an EC2 stop or start, 'stopping' and 'starting'). Every background look skips
a row that is not 'running', so a claim nothing runs under keeps the machine unprobed,
unrenewed and unused.

Each claim records, in the same write, the boot id of the process that made it
(``claim_boot``: core/boot_id ``BOOT_ID``). Only the backend daemon writes claims (the CLI
goes through its routes), and the work it runs under a claim ends with the process. So at
the daemon's start every claim of another boot, or of none (written by a daemon from before
the column existed), is one this Host runs nothing under any more, and
``release_other_boots`` releases it at once. What that work had started outside the process
can still be running: an EC2 update's SSM script goes on on the Hive, so the update script
and every other script that edits the Caddyfile (the origin guard, the access list, the
route edit) take the Hive's own lock (hive/user_data ``UPDATE_LOCK_SH``), and one sent while
another still runs stops before it touches anything.

A claim of the running boot is never released by its age: each wait under a claim has its
own bound (the SSM polls, CloudFront's 20 minutes, the snapshot waiter's 40, the ssh steps'
timeouts, the /health waits), and the work then ends the claim itself. When the write that
ends it fails (the store did not answer), the writer keeps that end (``end_failed``) and the
next hive_idle round writes it (``write_failed_ends``), only while the row is still claimed
by this boot; any later status write of the row by this process (an end written after all,
a new claim) drops a kept end, so it never ends a later claim.

``claim_boot`` means something only while the status is one of ``CLAIMED``; a row that left
them keeps the value of its last claim, and nothing reads it there.
"""
from __future__ import annotations

import logging
from pathlib import Path
from typing import Any, Union

from core.boot_id import BOOT_ID

logger = logging.getLogger(__name__)

#: the statuses that claim a row for background work of this process
CLAIMED = ("updating", "restarting", "deleting")
#: the lifecycle steps that claim a row too (a deploy queued or running, an install, an EC2
#: stop or start): a stopped SwarmAI's leaves the row in 'error', which Retry and Start take
TRANSIENT = ("pending", "provisioning", "installing", "stopping", "starting")
CLAIMED = CLAIMED + TRANSIENT

#: ``release_other_boots`` has succeeded once in this process (``release_if_pending``)
_RELEASED = {"done": False}

#: per row id, the last status change of this process the store did not take (``end_failed``)
_FAILED_ENDS: dict[str, dict[str, Any]] = {}

#: the columns a kept end may write (the writers' own names, never a caller's)
_END_COLUMNS = ("status", "error_message", "version")

_OTHER_BOOT = "(claim_boot IS NULL OR claim_boot != ?)"


def boot_fields(fields: dict[str, Any]) -> dict[str, Any]:
    """*fields* of a row write, with ``claim_boot`` set to this boot when the write claims
    the row (its ``status`` is one of ``CLAIMED``): the generic row writers pass every write
    through it, so no status argument can claim a row without saying which process holds it.
    Once such a write is committed the writer calls ``written``."""
    if fields.get("status") in CLAIMED:
        return {**fields, "claim_boot": BOOT_ID}
    return fields


def claimed(row_id: Any) -> None:
    """*row_id* was just claimed: an end kept for an earlier claim of it is dropped, so
    ``write_failed_ends`` never ends this one. Every claim writer calls it once its claim is
    committed (a claim that was refused keeps the end: the row is still in the old claim)."""
    _FAILED_ENDS.pop(str(row_id), None)


def written(row_id: Any, fields: dict[str, Any]) -> None:
    """A writer of this process committed *fields* to *row_id*: any status written since an
    end was kept is a newer decision about the row (an end written after all, or a new claim
    once it is running again), so the kept end is dropped (``claimed``)."""
    if fields.get("status"):
        claimed(row_id)


def end_failed(row_id: Any, fields: dict[str, Any]) -> None:
    """A write of *fields* to *row_id* that moves it to a status outside ``CLAIMED`` failed:
    the end of a claim, when the row is in one, that its work could not record. Kept, and
    written by the next hive_idle round while the row is still claimed by this boot
    (``write_failed_ends``); a write with no status, or one that claims, keeps nothing."""
    status = fields.get("status")
    if not status or status in CLAIMED:
        return
    _FAILED_ENDS[str(row_id)] = {k: fields[k] for k in _END_COLUMNS if k in fields}
    logger.error("hive claims: writing status %r of Hive %s failed; the next Hive round writes "
                 "it if the row is still claimed by this SwarmAI", status, row_id)


async def write_failed_ends(db_path: Union[str, Path]) -> int:
    """Write each kept end (``end_failed``) to its row while that row is still claimed by this
    boot; an end whose row has left its claim meanwhile is dropped. How many rows changed. An
    end the store still does not take is kept for the next round. Never raises."""
    import aiosqlite
    n = 0
    for row_id, fields in list(_FAILED_ENDS.items()):
        sets = ", ".join(f"{k} = ?" for k in fields)
        try:
            async with aiosqlite.connect(str(db_path)) as conn:
                await conn.execute("PRAGMA busy_timeout = 3000")
                if _FAILED_ENDS.get(row_id) is not fields:   # a claim dropped it meanwhile
                    continue
                cursor = await conn.execute(
                    f"UPDATE hive_instances SET {sets}, updated_at = datetime('now') WHERE id = ? "
                    f"AND status IN ({', '.join('?' for _ in CLAIMED)}) AND claim_boot = ?",
                    (*fields.values(), row_id, *CLAIMED, BOOT_ID))
                await conn.commit()
        except Exception as e:  # noqa: BLE001 — kept for the next round
            logger.warning("hive claims: writing the kept end of Hive %s failed again (%s)",
                           row_id, type(e).__name__)
            continue
        if _FAILED_ENDS.get(row_id) is fields:        # not replaced or dropped meanwhile
            del _FAILED_ENDS[row_id]
        n += cursor.rowcount
    if n:
        logger.info("hive claims: wrote %d kept claim end(s)", n)
    return n


async def release_other_boots(db_path: Union[str, Path], boot: str = BOOT_ID) -> int:
    """End every claim of a process other than *boot* (a SwarmAI that quit or crashed in the
    middle), so the card offers its actions again and the background looks take the machine
    again. How many rows changed. Raises when the database cannot be written.

    - 'updating' → 'running', saying the version is unknown (an EC2 update's script rolls back
      a failure of its own steps, but one stopped by SwarmAI may have left either version);
    - 'restarting' (an SSH machine's: ssh_provisioner.restart) → 'running': its container is
      as the restart left it, and the next hive_idle round looks again;
    - 'deleting' → 'error', keeping the last step the retry recorded in error_message, so the
      person knows how far it got; the next Retry checks the instance again;
    - a lifecycle step (``TRANSIENT``: a deploy queued or running, an install, an EC2 stop or
      start) → 'error' naming the step: Retry (a deploy, an SSH install) and Start (an EC2
      Hive whose instance exists) take a row in 'error' and look at the machine again."""
    import aiosqlite
    async with aiosqlite.connect(str(db_path)) as conn:
        await conn.execute("PRAGMA busy_timeout = 3000")
        cursor = await conn.execute(
            "UPDATE hive_instances SET status = 'running', error_message = ?, "
            f"updated_at = datetime('now') WHERE status = 'updating' AND {_OTHER_BOOT}",
            ("Update interrupted (SwarmAI stopped during it); the Hive's version is "
             "unknown, check it before updating again.", boot),
        )
        n = cursor.rowcount
        cursor = await conn.execute(
            "UPDATE hive_instances SET status = 'running', updated_at = datetime('now') "
            f"WHERE status = 'restarting' AND {_OTHER_BOOT}", (boot,))
        n += cursor.rowcount
        cursor = await conn.execute(
            "UPDATE hive_instances SET status = 'error', error_message = "
            "'Interrupted (SwarmAI stopped during it). Last step: ' || "
            "COALESCE(error_message, 'not recorded'), updated_at = datetime('now') "
            f"WHERE status = 'deleting' AND {_OTHER_BOOT}", (boot,))
        n += cursor.rowcount
        cursor = await conn.execute(
            "UPDATE hive_instances SET status = 'error', error_message = "
            "'Interrupted (SwarmAI stopped while the Hive was ' || status || "
            "'); retry it or start it again', updated_at = datetime('now') "
            f"WHERE status IN ({', '.join('?' for _ in TRANSIENT)}) AND {_OTHER_BOOT}",
            (*TRANSIENT, boot))
        n += cursor.rowcount
        await conn.commit()
    if n:
        logger.info("hive claims: released %d claim(s) a stopped SwarmAI left", n)
    return n


async def release_at_start(db_path: Union[str, Path]) -> int:
    """``release_other_boots`` at the daemon's start (main.lifespan, the backend that owns
    the data dir). A failure is logged and left to ``release_if_pending``. Never raises."""
    try:
        n = await release_other_boots(db_path)
    except Exception as e:  # noqa: BLE001 — the next hive_idle round tries again
        logger.error("hive claims: releasing the claims a stopped SwarmAI left failed (%s); "
                     "the next Hive round tries again", type(e).__name__)
        return 0
    _RELEASED["done"] = True
    return n


async def release_if_pending(db_path: Union[str, Path]) -> int:
    """The start's release once more, only while it has not succeeded in this process (the
    database could not be written then): first in every hive_idle round. After one success
    nothing is released again before the next start: every claim this process makes
    carries its own boot. How many rows changed; raises as ``release_other_boots``."""
    if _RELEASED["done"]:
        return 0
    n = await release_other_boots(db_path)
    _RELEASED["done"] = True
    return n
