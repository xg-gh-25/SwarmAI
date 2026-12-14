"""A Bot this machine keeps for its Host: the Hive side of a Bot whose home is another
machine (design docs/design/2026-11-27-bots.md §7, B4; the Host side is core/bots/hosting).

The Host owns the Bot: its definition, policy, goal, accepted SOP and ledger stay there,
and the Host is the only writer of its ledger, as for Brain sync. This machine runs the
Bot's loop with its own inputs (its own sign-ins), from a **package** the Host sends
(``PUT /api/hive/bots/{id}``, routers/hive_bots) and keeps here whole:

    {"v": 1, "bot", "lease_until",                 # epoch seconds: renewed by each sync
     "definition": {"name", "keeps", "inputs", "triggers": [{"kind", "value"}]},
     "policy", "goal", "sop", "paused", "failing",
     "resumed_at",                                 # when the person last resumed it ("" never)
     "state": {"open_items", "open_escalations", "cursors",    # from the Host's ledger
               "reminds"},     # its recent open-loop reminders (one a loop a day, either side)
     "after"}                                      # the last outbox seq the Host appended

A wake here (``runner.wake(..., hosted=True)``, ``load_state``) reads that package, and
what it would write to a ledger goes to this Bot's **outbox** (``append``: one JSON line
per record with a ``seq``), which the Host reads (``GET .../records?after=``) and appends
to its own ledger. An SOP the Bot proposes travels on its escalation record
(``proposal_text``); the Host stores it. Nothing else is written.

A package past its lease is never woken (a Bot moved away from this machine while its
Host could not tell it stops by itself); a paused one is not woken either, and one whose
wakes failed wakes and tries again, as at home. The one Bot runtime (core/bots/triggers,
``hosted=True``) checks, resumes and wakes these Bots as it does a Bot at home; a wake
here writes its ``started`` record to the outbox too, and the Host takes only the kinds it
pulls (core/bots/hosting ``PULLED_KINDS``).
No measure runs here (the scripts stay with the Host), no step is delegated, and no step of
the permission ladder runs (no reply class is proposed, demoted or sent automatically:
that evidence and those classes are the Host's). The wake
runs every step a wake at home runs (core/bots/runner), open loops included: their
``remind`` records go to the outbox with the rest, and the reminders the Host already
made (``state.reminds``) count, so a loop is reminded once a day wherever it wakes. No
watch list travels, and this machine has no owner resolver (core/inbox/bot_input is
installed only on the owner's own backend, ``triggers.should_run``): a hosted wake's
message to the person is never built here, its record says why, and the open-loop
reminders it would have carried are recorded not done (tried again at a later wake).

Everything is under ``<app data>/state/pipeline_agent_audit/bots_hosted/<id>/``, the
directory the audit write gate denies to every agent session on this machine
(core.bots.store says the same of the Host's side).

Public: ``HOSTING_VERSION``, ``PackageError``, ``validate``, ``store_package``,
``get_package``, ``drop``, ``Unpulled``, ``hosted_ids``, ``append``, ``add_proposal``,
``records_after``, ``load_state``, ``due_timers``, ``wakes_on_input``.
"""
from __future__ import annotations

import json
import logging
import os
import secrets
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

from core.bots.definition import _TIME_RE, valid_bot_id

logger = logging.getLogger(__name__)

#: the hosting protocol this machine serves (``bots`` in admission-state)
HOSTING_VERSION = 1
PACKAGE_VERSION = 1
MAX_PACKAGE_BYTES = 512 * 1024
MAX_LEASE_S = 14 * 24 * 3600
MAX_ITEMS = 1000
MAX_SOP_CHARS = 20_000
MAX_GOAL_CHARS = 2000
#: records one read returns (the Host reads again from the last one it got)
READ_PAGE = 200

_LOCK = threading.Lock()
#: (bot, proposal id) -> the SOP text of a proposal made by the wake running now; its
#: escalation record carries it to the Host (``append``)
_PENDING: dict[tuple[str, str], str] = {}


class PackageError(ValueError):
    """Why a package was not kept."""


def root() -> Path:
    from config import get_app_data_dir
    return Path(get_app_data_dir()) / "state" / "pipeline_agent_audit" / "bots_hosted"


def _dir(bot_id: str) -> Path:
    if not valid_bot_id(bot_id):
        raise ValueError(f"not a Bot id: {bot_id!r}")
    return root() / bot_id


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


# ── the package ──────────────────────────────────────────────────────────────

def _text(v: Any, what: str, limit: int) -> str:
    if not isinstance(v, str) or len(v) > limit:
        raise PackageError(f"{what} is text of at most {limit} characters")
    return v


def _rows(v: Any, what: str) -> list[dict]:
    if not isinstance(v, list) or len(v) > MAX_ITEMS or not all(isinstance(r, dict) for r in v):
        raise PackageError(f"{what} is a list of records")
    return v


def validate(bot_id: str, raw: Any) -> dict:
    """The package as kept, or PackageError (module docstring)."""
    from core.bots.inputs import INPUT_KINDS
    from core.bots.policy import parse_policy, policy_to_dict
    if not valid_bot_id(bot_id):
        raise PackageError("not a Bot id")
    if not isinstance(raw, dict) or raw.get("v") != PACKAGE_VERSION or raw.get("bot") != bot_id:
        raise PackageError(f"not a version {PACKAGE_VERSION} package of this Bot")
    lease = raw.get("lease_until")
    if isinstance(lease, bool) or not isinstance(lease, (int, float)) or lease > time.time() + MAX_LEASE_S:
        raise PackageError("lease_until is a time at most 14 days ahead")
    d = raw.get("definition")
    if not isinstance(d, dict):
        raise PackageError("definition is a mapping")
    inputs = d.get("inputs")
    if not isinstance(inputs, list) or not inputs or any(k not in INPUT_KINDS for k in inputs):
        raise PackageError("definition.inputs are known input kinds")
    triggers = []
    for t in d.get("triggers") if isinstance(d.get("triggers"), list) else []:
        kind, value = (t.get("kind"), t.get("value")) if isinstance(t, dict) else (None, None)
        if kind == "input" and value in inputs:
            triggers.append({"kind": kind, "value": value})
        elif kind == "timer" and isinstance(value, str) and _TIME_RE.fullmatch(value):
            triggers.append({"kind": kind, "value": value})
        else:
            raise PackageError("a trigger is {kind: input, value: <input>} or {kind: timer, value: HH:MM}")
    try:
        policy = policy_to_dict(parse_policy(raw.get("policy")))
    except ValueError as exc:
        raise PackageError(f"policy: {exc}") from None
    state = raw.get("state")
    if not isinstance(state, dict):
        raise PackageError("state is a mapping")
    cursors = state.get("cursors") or {}
    if not isinstance(cursors, dict) or any(k not in INPUT_KINDS for k in cursors):
        raise PackageError("state.cursors maps an input kind to its cursor")
    after = raw.get("after", 0)
    if isinstance(after, bool) or not isinstance(after, int) or after < 0:
        raise PackageError("after is a record number")
    for key in ("paused", "failing"):
        if not isinstance(raw.get(key, False), bool):
            raise PackageError(f"{key} is true or false")
    out = {
        "v": PACKAGE_VERSION, "bot": bot_id, "lease_until": float(lease),
        "definition": {"name": _text(d.get("name"), "definition.name", 200),
                       "keeps": _text(d.get("keeps"), "definition.keeps", 1000),
                       "inputs": list(dict.fromkeys(inputs)), "triggers": triggers},
        "policy": policy,
        "goal": _text(raw.get("goal"), "goal", MAX_GOAL_CHARS),
        "sop": _text(raw.get("sop"), "sop", MAX_SOP_CHARS),
        "paused": bool(raw.get("paused", False)), "failing": bool(raw.get("failing", False)),
        "resumed_at": _text(raw.get("resumed_at") or "", "resumed_at", 64),
        "state": {"open_items": _rows(state.get("open_items") or [], "state.open_items"),
                  "open_escalations": _rows(state.get("open_escalations") or [], "state.open_escalations"),
                  "cursors": cursors,
                  "reminds": _rows(state.get("reminds") or [], "state.reminds")},
        "after": after,
    }
    if len(json.dumps(out, ensure_ascii=False, default=str).encode("utf-8")) > MAX_PACKAGE_BYTES:
        raise PackageError("the package is too large")
    return out


def _write_json(path: Path, value: Any) -> None:
    import tempfile
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=f".{path.name}.", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(value, fh, ensure_ascii=False, default=str)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def store_package(bot_id: str, raw: Any) -> dict:
    """Keep the Host's package (replacing the one before) and drop the outbox records
    it says it has. ``resumed`` is True when the package says the person resumed the Bot
    since the package before (the caller ends a start's hold on it then,
    ``triggers.check_now``). Raises PackageError; then nothing changes. Blocking."""
    pkg = validate(bot_id, raw)
    with _LOCK:
        before = get_package(bot_id)
        _write_json(_dir(bot_id) / "package.json", pkg)
        _prune(bot_id, pkg["after"])
    resumed = bool(pkg["resumed_at"]) and (before or {}).get("resumed_at") != pkg["resumed_at"]
    return {"bot": bot_id, "lease_until": pkg["lease_until"], "after": pkg["after"],
            "resumed": resumed}


def get_package(bot_id: str) -> Optional[dict]:
    try:
        data = json.loads((_dir(bot_id) / "package.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    try:
        return validate(bot_id, data)
    except (PackageError, TypeError, ValueError):
        logger.warning("bots hosted: the package of %s is not valid; treated as none", bot_id)
        return None


class Unpulled(Exception):
    """The outbox holds records the Host has not taken: the Bot is not dropped."""


def drop(bot_id: str, upto: int) -> bool:
    """Forget the Bot (the Host moved it or removed it): its package and outbox, only
    when no outbox record is after *upto*, the last one the Host took (checked under the
    lock every outbox write holds, so a record written after the Host's last read keeps
    it). False when it is not kept here; Unpulled when records would be lost."""
    import shutil
    folder = _dir(bot_id)
    with _LOCK:
        if not folder.is_dir():
            return False
        if any(r["seq"] > upto and r.get("kind") != "mark" for r in _read_outbox(bot_id)):
            raise Unpulled(f"the outbox has records after {upto}")
        shutil.rmtree(folder)
    return True


def hosted_ids() -> list[str]:
    try:
        return sorted(d.name for d in root().iterdir()
                      if valid_bot_id(d.name) and (d / "package.json").is_file())
    except OSError:
        return []


# ── the outbox ───────────────────────────────────────────────────────────────

def _outbox(bot_id: str) -> Path:
    return _dir(bot_id) / "outbox.jsonl"


def _read_outbox(bot_id: str) -> list[dict]:
    try:
        lines = _outbox(bot_id).read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return []
    out = []
    for line in lines:
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if isinstance(row, dict) and isinstance(row.get("seq"), int):
            out.append(row)
    return out


def _prune(bot_id: str, upto: int) -> None:
    """Drop the outbox records up to *upto* (the Host has them). The highest number
    stays as a mark line, also when the outbox is new or empty (a Bot hosted here again
    after it was dropped), so numbering never starts again at or below what the Host
    has: a record numbered there would never be taken."""
    path = _outbox(bot_id)
    rows = _read_outbox(bot_id)
    if not rows and upto <= 0:
        return
    top = max([upto, *(r["seq"] for r in rows)])
    keep = [r for r in rows if r["seq"] > upto and r.get("kind") != "mark"]
    if not keep:
        keep = [{"seq": top, "kind": "mark"}]
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text("".join(json.dumps(r, ensure_ascii=False, default=str) + "\n" for r in keep),
                   encoding="utf-8")
    os.replace(tmp, path)


def append(bot_id: str, kind: str, **fields: Any) -> dict:
    """The hosted wake's record writer (``WakeState.record_fn``): one outbox line."""
    from core.bots.ledger import KINDS
    if kind not in KINDS or kind == "escalation_closed":
        raise ValueError(f"a hosted Bot does not write {kind!r} records")
    if kind == "escalation":
        text = _PENDING.pop((bot_id, str(fields.get("proposal") or "")), None)
        if text is not None:
            fields = {**fields, "proposal_text": text, "proposal": None}
    with _LOCK:
        rows = _read_outbox(bot_id)
        seq = max([0, *(r["seq"] for r in rows)]) + 1
        record = {**fields, "seq": seq, "at": _now_iso(), "kind": kind}
        path = _outbox(bot_id)
        path.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(path, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
        try:
            os.write(fd, (json.dumps(record, ensure_ascii=False, default=str) + "\n").encode("utf-8"))
        finally:
            os.close(fd)
    return record


def add_proposal(bot_id: str, text: str, wake: str = "") -> str:
    """The hosted wake's proposal writer: the text waits for its escalation record."""
    pid = "pending-" + secrets.token_hex(4)
    _PENDING[(bot_id, pid)] = str(text)[:MAX_SOP_CHARS]
    return pid


def records_after(bot_id: str, after: int) -> list[dict]:
    """The outbox records after *after*, oldest first, at most READ_PAGE."""
    return [r for r in _read_outbox(bot_id) if r["seq"] > after and r.get("kind") != "mark"][:READ_PAGE]


# ── a hosted wake ────────────────────────────────────────────────────────────

def _records(bot_id: str, pkg: dict) -> list[dict]:
    """What the Bot knows, as ledger records: the Host's open items, open escalations,
    recent reminders and cursors, then this machine's records the Host has not taken yet."""
    from core.bots import ledger
    state = pkg["state"]
    synth = [{**i, "kind": "open"} for i in state["open_items"] if isinstance(i.get("item"), str)]
    synth += [{**e, "kind": "escalation"} for e in state["open_escalations"]
              if isinstance(e.get("escalation"), str)]
    synth += [{**r, "kind": "remind"} for r in state.get("reminds") or []
              if isinstance(r.get("item"), str)]
    synth.append({"kind": "wake", "outcome": "done", "cursors": dict(state["cursors"]), "at": ""})
    mine = [r for r in _read_outbox(bot_id) if r["seq"] > pkg["after"] and r.get("kind") in ledger.KINDS]
    return synth + mine


def _summary(bot_id: str, pkg: dict) -> dict:
    from core.bots import ledger
    return ledger.summary(bot_id, records=_records(bot_id, pkg))


def _streak(pkg: dict, records: list[dict], summary: dict) -> int:
    """The failed wakes in a row: the Host's (``failing``: at least ``FAILURE_STREAK``, at
    its last push) followed by this machine's wakes it has not taken yet, all failed;
    once one of those succeeded, only this machine's own streak after it."""
    from core.bots import ledger
    mine = [r for r in records if r.get("kind") == "wake" and "seq" in r]
    if pkg["failing"] and all(r.get("outcome") == "failed" for r in mine):
        return ledger.FAILURE_STREAK + len(mine)
    return summary["failure_streak"]


def load_state(workspace: Path, bot_id: str) -> Any:
    """A hosted Bot's ``runner.WakeState``. Blocking."""
    from core.bots import ledger
    from core.bots.definition import BotDefinition, Trigger
    from core.bots.policy import parse_policy
    from core.bots.runner import NOT_STARTED, ONLINE, PAUSED, Status, WakeState, failure_params
    pkg = get_package(bot_id)
    if pkg is None:
        return WakeState(definition=BotDefinition(id=bot_id, problems=["not kept here"]),
                         status=Status(NOT_STARTED, "this machine does not keep it"),
                         summary=ledger.summary(bot_id, records=[]), policy=None, goal="", accepted={},
                         record_fn=append, proposal_fn=add_proposal, measures=False, delegate=False,
                         ladder=False,
                         where="hosted")
    d = pkg["definition"]
    defn = BotDefinition(id=bot_id, name=d["name"], keeps=d["keeps"], inputs=list(d["inputs"]),
                         triggers=[Trigger(t["kind"], t["value"]) for t in d["triggers"]],
                         runtime_home="local")
    records = _records(bot_id, pkg)
    summary = ledger.summary(bot_id, records=records)
    if pkg["lease_until"] <= time.time():
        status = Status(NOT_STARTED, "its Host has not renewed it here")
    elif pkg["paused"]:
        status = Status(PAUSED, "the person paused it")
    else:
        # it wakes whatever its last wakes did (runner._wake); the status names a failure
        status = Status(ONLINE, "", code="online",
                        params=failure_params(summary, streak=_streak(pkg, records, summary)))
    return WakeState(definition=defn, status=status, summary=summary, policy=parse_policy(pkg["policy"]),
                     goal=pkg["goal"], accepted={"sop": {"text": pkg["sop"]}}, record_fn=append,
                     proposal_fn=add_proposal, measures=False, delegate=False, ladder=False,
                     where="hosted", records=records)


def due_timers(last: datetime, now: datetime, fired: set[tuple[str, str, str]]) -> list[tuple[str, str]]:
    """The hosted Bots' (bot, HH:MM) timers due between *last* and *now* (as
    ``triggers.due_timers``). Blocking."""
    day = now.date().isoformat()
    after = last.strftime("%H:%M") if last.date() == now.date() else ""
    until = now.strftime("%H:%M")
    out = []
    for bot_id in hosted_ids():
        pkg = get_package(bot_id)
        if pkg is None:
            continue
        for t in pkg["definition"]["triggers"]:
            if t["kind"] != "timer":
                continue
            v = t["value"]
            if (after < v <= until if after else v <= until) and (bot_id, day, v) not in fired:
                out.append((bot_id, v))
    return out


def wakes_on_input(kind: str) -> list[str]:
    """The hosted Bots that wake on input *kind*. Blocking."""
    out = []
    for bot_id in hosted_ids():
        pkg = get_package(bot_id)
        if pkg and any(t["kind"] == "input" and t["value"] == kind for t in pkg["definition"]["triggers"]):
            out.append(bot_id)
    return out
