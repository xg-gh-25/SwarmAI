"""The Host side of a Bot whose home is another machine (design
docs/design/2026-11-27-bots.md §7, B4; the machine's side is core/bots/hosted).

The Host stays the Bot's owner and the only writer of its ledger, as for Brain sync. For
each Bot whose home check accepted another machine (core/bots/runtime) a sync
(``sync``, every ``SYNC_EVERY_S`` from the Bots timer loop, ``sync_all``):

1. **Pulls** the machine's outbox after the last record the Host appended
   (``GET /api/hive/bots/{id}/records?after=``) and appends each record to this
   machine's ledger through the executor (``executor.record``), marked with where it ran
   (``ran_at``) and its number there (``remote``). A record is data from another machine:
   only a ``wake``, ``open``, ``close``, ``remind`` or ``escalation`` record whose number is higher
   than the last one appended and whose size is bounded is taken (``clean_record``); a
   ``close`` only of an item that machine opened (a loop or item opened here, at home, is
   closed here: by its thread, or by the person; an ``open`` from it that names an item
   this ledger knows from elsewhere is not taken either), and the text an ``open`` carries
   (``what``, ``title``, ``to_name``, ``to``) is cleaned as the data it is: control and
   direction-override characters out, whitespace collapsed, length bounded;
   ``escalation_closed`` never is (only the person closes what a Bot asks), nor anything of
   the permission ladder, which only this machine's own wake runs (design §20): a
   reply-class proposal (an ``escalation`` with ``auto_class``) is not taken, and a
   ``wake`` loses its ``ladder`` rows and ``auto_send`` actions. An SOP the
   Bot proposed there (``proposal_text``) is stored here as a proposal. The Bot's
   measures run here, once per sync that took a wake record, on the last one.
2. **Pushes** the package (``package``: definition, policy, goal, accepted SOP, paused,
   failing, the open items (open loops included), open escalations, input cursors and
   recent open-loop reminders of this ledger, and the
   last record number taken, so the machine drops what it sent) when it changed or half
   its lease (``LEASE_S``) is used.
3. Where the Bot no longer runs (its home changed, it cannot start, its definition went),
   **removes** the package from the machine it was pushed to, after pulling all that is
   still in that machine's outbox; the machine removes it only when nothing in its
   outbox is newer than what the Host took (a pull that fails, or a record written since,
   keeps the package there: tried again next sync). A check that could not be made now (``runtime.TRANSIENT``: no answer, an
   expired certificate, an out-of-date machine, a stopped Hive) changes nothing there.

Where it was pushed is kept in the Bot's protected store (``hosting.json``), so a
restart of this machine still removes it there. A machine that does not answer is tried
again on the next sync; nothing is written for it meanwhile.

Public: ``SYNC_EVERY_S``, ``LEASE_S``, ``package``, ``digest``, ``clean_record``,
``sync``, ``sync_all``.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import time
from pathlib import Path
from typing import Any, Optional

logger = logging.getLogger(__name__)

SYNC_EVERY_S = 60
LEASE_S = 7 * 24 * 3600
TIMEOUT_S = 20.0
#: a pulled record larger than this is not taken
MAX_RECORD_BYTES = 64 * 1024
PULLED_KINDS = ("wake", "open", "close", "remind", "escalation")
#: the records a hosted wake keeps for itself: its ``started`` record (the machine resumes a
#: wake it killed, core/bots/triggers), never taken and never a warning
LOCAL_KINDS = ("started",)
#: how many days of open-loop reminders the package carries (``state.reminds``)
REMIND_DAYS = 2
#: fields a pulled record may not set: this machine's own
_OWN = frozenset({"v", "at", "bot", "bot_id", "kind", "seq", "remote", "ran_at", "proposal_text"})
#: what only the Host's own wake writes (the permission ladder, design §20): never taken
#: from a pulled record
_LADDER_FIELDS = frozenset({"ladder", "auto_class", "sends"})


def _workspace() -> Path:
    from config import get_swarmws
    return Path(get_swarmws())


# ── the package ──────────────────────────────────────────────────────────────

def package(workspace: Path, bot_id: str, after: int, lease_until: float) -> Optional[dict]:
    """The package for the machine, or None when the Bot cannot be sent (no policy or
    accepted SOP, or a protected record -- its definition's runtime included --
    holds what the Bots page did not write, ``record_hashes.changed``: read after the
    files, so what is sent was checked). Blocking."""
    from core.bots import ledger, record_hashes, store
    from core.bots.definition import load_bot
    from core.bots.policy import policy_to_dict
    defn = load_bot(workspace, bot_id)
    policy = store.get_policy(bot_id)
    # the person's goal, or "" when they set none: the Bot works to its definition's keeps
    # line there too (research.goal_line)
    goal = (store.get_goal(bot_id) or {}).get("said", "")
    sop = (store.get_accepted(bot_id).get("sop") or {}).get("text")
    if defn.problems or policy is None or not sop:
        return None
    paused = store.is_paused(bot_id)
    try:
        if record_hashes.changed(bot_id):
            return None
    except record_hashes.RecordsUnchecked:
        return None
    records, summary = ledger.snapshot(bot_id, since=store.resumed_at(bot_id))
    return {
        "v": 1, "bot": bot_id, "lease_until": float(lease_until),
        "definition": {"name": defn.name, "keeps": defn.keeps, "inputs": list(defn.inputs),
                       "triggers": [{"kind": t.kind, "value": t.value} for t in defn.triggers]},
        "policy": policy_to_dict(policy), "goal": goal, "sop": sop,
        "paused": paused,
        # when the person last resumed it: the machine ends a start's hold on it then
        # (core/bots/triggers ``_still_held``)
        "resumed_at": store.resumed_at(bot_id) or "",
        "failing": summary["failure_streak"] >= ledger.FAILURE_STREAK,
        "state": {"open_items": [_strip(r) for r in summary["open_items"]],
                  "open_escalations": [_strip(r) for r in summary["open_escalations"]],
                  "cursors": summary["cursors"],
                  "reminds": _recent_reminds(records)},
        "after": int(after),
    }


def _recent_reminds(records: list[dict]) -> list[dict]:
    """The open-loop reminders of the last ``REMIND_DAYS`` local days (``loops`` reminds
    a loop once a day: the machine counts these with its own)."""
    from datetime import date, timedelta
    since = (date.today() - timedelta(days=REMIND_DAYS - 1)).isoformat()
    return [{k: r.get(k) for k in ("item", "day", "why", "actions")}
            for r in records if r.get("kind") == "remind" and str(r.get("day") or "") >= since]


def _strip(record: dict) -> dict:
    return {k: v for k, v in record.items() if k not in ("v", "bot", "kind", "remote")}


def digest(pkg: dict) -> str:
    """The package's content without its lease: what decides a push."""
    body = {k: v for k, v in pkg.items() if k != "lease_until"}
    return hashlib.sha256(json.dumps(body, sort_keys=True, ensure_ascii=False, default=str)
                          .encode("utf-8")).hexdigest()


# ── where it was pushed ──────────────────────────────────────────────────────

def _hosting_path(bot_id: str) -> Path:
    from core.bots.store import bot_store_dir
    return bot_store_dir(bot_id) / "hosting.json"


def read_hosting(bot_id: str) -> Optional[dict]:
    try:
        data = json.loads(_hosting_path(bot_id).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict) or not isinstance(data.get("location_id"), str):
        return None
    return data


def _write_hosting(bot_id: str, value: Optional[dict]) -> None:
    from core.bots.store import _write_json
    if value is None:
        _hosting_path(bot_id).unlink(missing_ok=True)
    else:
        _write_json(_hosting_path(bot_id), value)


def pulled_upto(bot_id: str, location_id: str) -> int:
    """The highest record number of that machine already in this ledger."""
    from core.bots import ledger
    top = 0
    for r in ledger.read_ledger(bot_id):
        remote = r.get("remote")
        if isinstance(remote, dict) and remote.get("location") == location_id and isinstance(remote.get("seq"), int):
            top = max(top, remote["seq"])
    return top


# ── taking records ───────────────────────────────────────────────────────────

#: the text an ``open`` record carries, and how long each may be
_TEXT_FIELDS = {"what": 300, "title": 200, "to_name": 100, "to": 200}


def _clean_text(value: Any, limit: int) -> str:
    """Text from another machine, kept as data: no control or direction-override
    characters, whitespace collapsed, at most *limit* characters."""
    import unicodedata
    text = "".join(" " if unicodedata.category(c) in ("Cc", "Cf", "Zl", "Zp") else c
                   for c in str(value or ""))
    return " ".join(text.split())[:limit]


def clean_record(raw: Any, after: int, opened_there: Optional[set] = None
                 ) -> Optional[tuple[int, str, dict, str]]:
    """``(seq, kind, fields, proposal_text)`` of a pulled record that may be appended,
    or None (module docstring). *opened_there*: the items that machine opened (a ``close``
    of any other is not taken; None: no close is taken)."""
    from core.bots.store import MAX_PROPOSAL_CHARS
    if not isinstance(raw, dict):
        return None
    seq, kind = raw.get("seq"), raw.get("kind")
    if isinstance(seq, bool) or not isinstance(seq, int) or seq <= after or kind not in PULLED_KINDS:
        return None
    try:
        size = len(json.dumps(raw, ensure_ascii=False, default=str).encode("utf-8"))
    except (TypeError, ValueError):
        return None
    if size > MAX_RECORD_BYTES:
        return None
    if kind == "open" and not isinstance(raw.get("item"), str):
        return None
    if kind in ("close", "remind") and not isinstance(raw.get("item"), str):
        return None
    if kind == "close" and raw["item"] not in (opened_there or ()):
        # a loop or item opened at home closes at home (its thread, or the person)
        return None
    if kind == "escalation" and not isinstance(raw.get("escalation"), str):
        return None
    if kind == "escalation" and "auto_class" in raw:
        # a reply-class proposal: only the Host's own wake makes one (a hosted wake runs no
        # step of the permission ladder), so one from the machine is never taken
        return None
    text = raw.get("proposal_text") if kind == "escalation" else None
    text = text[:MAX_PROPOSAL_CHARS] if isinstance(text, str) and text.strip() else ""
    fields = {k: v for k, v in raw.items() if k not in _OWN and k not in _LADDER_FIELDS}
    if kind == "open":
        for key, limit in _TEXT_FIELDS.items():
            if key in fields:
                fields[key] = _clean_text(fields[key], limit)
    if kind == "wake" and isinstance(fields.get("actions"), list):
        # nor an automatic reply: the Bot page would list it as one the Host's Bot sent
        fields["actions"] = [a for a in fields["actions"]
                             if not (isinstance(a, dict) and a.get("action") == "auto_send")]
    return seq, kind, fields, text


def _append_pulled(workspace: Path, bot_id: str, rows: list, after: int, location_id: str,
                   runs_at: str) -> int:
    """Append the records that may be taken, in order; the highest number taken.
    Blocking (the ledger, the protected store, the measures)."""
    from core.bots import executor, ledger, store
    from core.bots.definition import load_bot
    taken = []
    top = after
    # the items that machine opened: the only ones a close from it may close; an open from
    # it that names an item this ledger knows from anywhere else (a home loop, whose id the
    # package carries) is not taken, so it cannot make a home item its own
    opened = ledger.read_ledger(bot_id, kinds=("open",))
    opened_there = {str(r.get("item")) for r in opened
                    if isinstance(r.get("remote"), dict) and r["remote"].get("location") == location_id}
    known_here = {str(r.get("item")) for r in opened} - opened_there
    for raw in sorted((r for r in rows if isinstance(r, dict) and isinstance(r.get("seq"), int)),
                      key=lambda r: r["seq"]):
        if raw.get("kind") in LOCAL_KINDS:
            continue
        got = clean_record(raw, top, opened_there)
        if got is not None and got[1] == "open" and str(got[2].get("item")) in known_here:
            got = None
        if got is None:
            logger.warning("bots hosting: a record of %s from %s was not taken", bot_id, location_id)
            continue
        taken.append(got)
        top = got[0]
        if got[1] == "open":
            opened_there.add(str(got[2].get("item")))
    last_wake = max((i for i, t in enumerate(taken) if t[1] == "wake"), default=None)
    if last_wake is not None:
        defn = load_bot(workspace, bot_id)
        values, notes = executor.run_measures(workspace, defn, store.get_accepted(bot_id)) \
            if not defn.problems else ({}, {})
        seq, kind, fields, text = taken[last_wake]
        taken[last_wake] = (seq, kind, {**fields, "measures": values, "measure_notes": notes}, text)
    for seq, kind, fields, text in taken:
        if isinstance(fields.get("research_at"), list):
            # research the machine ran itself is research at the Bot's home there
            fields["research_at"] = [{**r, "ran_at": runs_at} if isinstance(r, dict) and r.get("ran_at") == "hosted"
                                     else r for r in fields["research_at"]]
        if text:
            fields["proposal"] = store.add_proposal(bot_id, text, wake=str(fields.get("wake") or ""))
        executor.record(bot_id, kind, **fields, ran_at=runs_at,
                        remote={"location": location_id, "seq": seq})
    return top


# ── the sync ─────────────────────────────────────────────────────────────────

async def _record(carrier: str, location_id: str) -> dict:
    from core.carriers import registry
    return await registry.carrier(carrier).location(location_id).hive()


async def _pull(inst: dict, bot_id: str, after: int) -> list:
    from core.carriers import registry
    async with registry.client_for(inst, TIMEOUT_S) as client:
        r = await client.get(f"/api/hive/bots/{bot_id}/records", params={"after": after})
    if r.status_code == 404:
        return []
    if r.status_code != 200:
        raise RuntimeError(f"records answered HTTP {r.status_code}")
    rows = (r.json() or {}).get("records")
    return rows if isinstance(rows, list) else []


async def _push(inst: dict, bot_id: str, pkg: dict) -> None:
    from core.carriers import registry
    async with registry.client_for(inst, TIMEOUT_S) as client:
        r = await client.put(f"/api/hive/bots/{bot_id}", json=pkg)
    if r.status_code != 200:
        raise RuntimeError(f"the package answered HTTP {r.status_code}")


class Unpulled(RuntimeError):
    """The machine kept the package: its outbox has records after what the Host took."""


async def _remove(prev: dict, bot_id: str, upto: int) -> None:
    """Remove the package there, only if its outbox holds nothing after *upto* (the
    machine checks, under the same lock its outbox is written with: a record written
    after the last pull keeps the package, 409, and the next sync pulls it)."""
    from core.carriers import registry
    inst = await _record(str(prev.get("carrier") or ""), prev["location_id"])
    async with registry.client_for(inst, TIMEOUT_S) as client:
        r = await client.delete(f"/api/hive/bots/{bot_id}", params={"upto": upto})
    if r.status_code == 409:
        raise Unpulled("the machine has records not taken yet")
    if r.status_code not in (200, 404):
        raise RuntimeError(f"removing answered HTTP {r.status_code}")


async def _take(workspace: Path, bot_id: str, inst: dict, location_id: str, runs_at: str,
                out: dict) -> int:
    """Pull the machine's whole outbox into this ledger, a page at a time until a page
    comes back short (``hosted.READ_PAGE``); the last record number read (a record that
    may not be taken is read and left: it never holds a removal back)."""
    from core import executors
    from core.bots import hosted
    after = await executors.run_in("bots", pulled_upto, bot_id, location_id)
    while True:
        rows = await _pull(inst, bot_id, after)
        if not rows:
            return after
        top = await executors.run_in("bots", _append_pulled, workspace, bot_id, rows, after,
                                     location_id, runs_at)
        out["pulled"] = out.get("pulled", 0) + len(rows)
        seen = max([top, *(r["seq"] for r in rows if isinstance(r, dict) and isinstance(r.get("seq"), int)
                           and not isinstance(r.get("seq"), bool))])
        if seen <= after or len(rows) < hosted.READ_PAGE:
            return seen                 # the last page, or nothing new on it
        after = seen


async def sync(workspace: Path, bot_id: str, check: Any, hold: bool = False) -> dict:
    """One sync of *bot_id* (module docstring). *check*: its home check when it can
    start at another machine, else None (it runs nowhere else). *hold*: the check could
    not be made now (the machine did not answer, its certificate ended, it is out of
    date): nothing is pushed or removed, and the lease keeps or ends it there. A package
    is removed only after the machine's outbox was pulled into this ledger, so nothing
    the Bot wrote there is lost. Never raises: what failed is in the answer and tried
    again next time."""
    from core import executors
    out: dict[str, Any] = {"bot": bot_id}
    if hold:
        out["held"] = True
        return out
    prev = await executors.run_in("bots", read_hosting, bot_id)
    target = (check.carrier, check.location_id) if check is not None and check.remote else None
    if prev is not None and (target is None or (prev.get("carrier"), prev["location_id"]) != target):
        try:
            gone = await _record(str(prev.get("carrier") or ""), prev["location_id"])
            upto = await _take(workspace, bot_id, gone, prev["location_id"],
                               str(prev.get("place") or prev["location_id"]), out)
            await _remove(prev, bot_id, upto)
            await executors.run_in("bots", _write_hosting, bot_id, None)
            out["removed"] = prev["location_id"]
        except Exception as exc:  # noqa: BLE001 — tried again next sync; its lease ends it meanwhile
            logger.warning("bots hosting: %s not removed from %s (%s)", bot_id, prev["location_id"],
                           type(exc).__name__)
            out["error"] = f"not removed from {prev.get('place') or prev['location_id']}"
            return out
        prev = None
    if target is None:
        return out
    carrier, location_id = target
    try:
        inst = await _record(carrier, location_id)
        after = await _take(workspace, bot_id, inst, location_id, check.runs_at, out)
        now = time.time()
        lease = float((prev or {}).get("lease_until") or 0)
        renew = lease - now < LEASE_S / 2
        pkg = await executors.run_in("bots", package, workspace, bot_id, after,
                                     now + LEASE_S if renew or prev is None else lease)
        if pkg is None:
            return out
        d = digest(pkg)
        if prev is None or prev.get("digest") != d or renew:
            await _push(inst, bot_id, pkg)
            await executors.run_in("bots", _write_hosting, bot_id, {
                "carrier": carrier, "location_id": location_id, "place": check.runs_at,
                "digest": d, "lease_until": pkg["lease_until"], "at": now})
            out["pushed"] = True
    except Exception as exc:  # noqa: BLE001 — tried again next sync
        logger.warning("bots hosting: sync of %s with %s failed (%s)", bot_id, location_id,
                       type(exc).__name__)
        out["error"] = f"{check.runs_at} did not answer ({type(exc).__name__})"
    return out


def _candidates(workspace: Path) -> list[tuple[str, Any, Any, bool]]:
    """(bot, definition, policy, pushed before) of every Bot a sync is for: a home that
    is not this machine, or a package pushed somewhere. Blocking."""
    from core.bots import store
    from core.bots.definition import list_bots, load_bot
    out = []
    for bot_id in list_bots(workspace):
        defn = load_bot(workspace, bot_id)
        pushed = read_hosting(bot_id) is not None
        if defn.runtime_home not in ("", "local") or pushed:
            out.append((bot_id, defn, store.get_policy(bot_id), pushed))
    return out


async def sync_all(workspace: Optional[Path] = None) -> list[dict]:
    """Sync every Bot whose home is another machine, or was (module docstring)."""
    from core import executors
    from core.bots import runner, runtime
    ws = workspace or _workspace()
    done = []
    try:
        candidates = await executors.run_in("io", _candidates, ws)
    except Exception:  # noqa: BLE001 — tried again next time
        logger.warning("bots hosting: the Bots could not be listed", exc_info=True)
        return done
    for bot_id, defn, policy, _pushed in candidates:
        try:
            check, hold = None, False
            if not defn.problems and defn.runtime_home not in ("", "local") and policy is not None:
                got = await runtime.check_home(bot_id, defn, policy)
                status = await executors.run_in("bots", runner.bot_status, ws, bot_id, defn)
                if status.state in (*runner.RUNNABLE, runner.PAUSED):
                    check = status.home
                # a check that could not be made now says nothing about the place
                hold = not got.accepted and bool(got.unmet) and set(got.unmet) <= runtime.TRANSIENT
            done.append(await sync(ws, bot_id, check, hold=hold))
        except Exception:  # noqa: BLE001 — one Bot never stops the others' sync
            logger.warning("bots hosting: sync of %s failed", bot_id, exc_info=True)
    return done
