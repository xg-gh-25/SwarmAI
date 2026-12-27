"""The Host side of a Swarm Run (design docs/design/2026-10-31-swarm-run.md; how it is
built: docs/design/2026-11-03-swarm-run-impl.md).

A Swarm Run is a pipeline run (the *lead run*) that hands parts of its work to Hives as
*child* runs. A child is an ordinary Swarm Out dispatch whose record also names the lead
run (``parent_run``), its project and the work package it carries (``wp``). Everything
else about it (the task spec, admission, the Hive, the result, the decision record) is
the standard one. What this module decides is who answers for a child and whether a
child may be dispatched:

- ``lead(run_id)``: the lead run's project, current owner session and status, read from
  its audit log (re-read only when the log changed, a failed read included). None when it
  is not a readable v1 run.
- ``owner_of(row)``: the session that answers for a dispatched run. A child: the lead
  run's current owner (the run may have been taken over since the child went out;
  responsibility follows the run, design §5.6). Any other run: the session that adopted
  it (``adopted``: its owner session was gone, or the person started a new session in the
  Swarm Out tab; core/swarm_out_actor ``adopt`` / ``hand_over``), else the session that
  dispatched it (``dispatched_from``). Every check of "is this run yours" reads this.
- ``adopted(dispatch_id)`` / ``set_owner(...)``: the adoptions, one small file
  (``state/swarm-out/owners.json``), read through a cache keyed by its stat.
- ``handed_over(key)``: the owner entry of a run (or a session plan) that SwarmAI itself
  moved to the Swarm Out session because its owner did not move (``by: product``, with the
  session it came ``from``; core/swarm_out_wake). What the session that took it over and
  the one that lost it are told (core/swarm_out_follow), and what lets the latter take it
  back (core/swarm_out_actor ``adopt_blocker``), both read this.
- ``check_child_dispatch(parent_run, wp, session, rows)``: refuses a child dispatch that
  is not the lead run's owner's, for a run that has ended, or that would send the same
  work package a fourth time (design §6 point 4: at most ``MAX_WP_DISPATCHES``; the
  counting is core/dispatch_plan.reserve, which a session plan's dispatches share). A
  dispatch that passes holds a place until ``release(parent_run, wp)``: its row is
  written only when the dispatch ends (minutes later), so two at once cannot both count
  the same free place.
- ``is_child(row)``: whether a dispatched run belongs to a Swarm Run.
- ``freeze(workspace, run_id, brain)``: what every child of one Swarm Run shares (design
  §5.1): the Brain package of the first child's dispatch (its bytes and digest), the
  Project Agent revision and the host's model, kept under ``state/swarm-run/<run>/``.
  Later children push those bytes and run on that model, whatever the host has learned
  since. ``held_hives(rows, brain, digest, run_id)``: the Hives where another running
  Swarm Run holds *brain* at a different digest (a dispatch does not replace it there).

Deterministic; nothing here asks a model. The only write is ``set_owner``'s.
"""
from __future__ import annotations

import logging
import re
import threading
import time
from dataclasses import dataclass
from typing import Any, Callable, Iterable, Optional

logger = logging.getLogger(__name__)

#: dispatches of one work package, corrections and replacements included (design §6.4;
#: counted by core/dispatch_plan.reserve, the counters every plan shares)
from core.dispatch_plan import MAX_WP_DISPATCHES, WP_RE  # noqa: E402  (one definition each)
#: dispatches of one Swarm Run in all: its plan's packages and their corrections; a work
#: package renamed in the plan does not reset its count here
MAX_RUN_DISPATCHES = 40
RUN_ID_RE = re.compile(r"run_[0-9a-f]{8,32}")
TERMINAL = frozenset({"completed", "abandoned", "failed"})


class ChildRefused(ValueError):
    """A child dispatch the Host does not send; the message says why."""


@dataclass(frozen=True)
class Lead:
    run_id: str
    project: str
    owner: str
    status: str
    stage: str

    @property
    def ended(self) -> bool:
        return self.status in TERMINAL


#: run_id -> (stamp, Lead, None) or, for a failed read, (stamp, None, (the run's
#: directories, monotonic expiry))
_CACHE: dict[str, tuple[tuple, Optional[Lead], Optional[tuple]]] = {}
#: a failed read is kept at most this long (s): well below the Conductor's ORPHAN_AFTER_S
FAILURE_TTL_S = 60.0
#: run_id -> the stamp whose failed read was last warned about
_WARNED: dict[str, tuple] = {}
#: guards _CACHE, _WARNED and _FREEZE_LOCKS only: held for dictionary reads and writes, never
#: while a file is read or a Brain packaged
_LOCK = threading.Lock()
#: run_id -> the lock its freeze is made under (one Brain package per run)
_FREEZE_LOCKS: dict[str, threading.Lock] = {}


def _stamp(run_id: str) -> Optional[tuple]:
    from config import get_app_data_dir
    from core.run_protocol.store import AuditPaths
    from pathlib import Path
    paths = AuditPaths(Path(get_app_data_dir()) / "state" / "pipeline_agent_audit", run_id)
    try:
        st = paths.events.stat()
        ct = paths.contract.stat()
    except OSError:
        return None
    return (st.st_mtime_ns, st.st_size, ct.st_mtime_ns)


def _run_dirs(run_id: str) -> tuple:
    """Where the run's directory is now, as ``load_engine`` looks for it besides the
    audit files (``find_run_dir``: exactly one ``Projects/*/.artifacts/runs/<run_id>``):
    each match with its inode and mtime. Part of a failed read's cache key."""
    from pathlib import Path
    from core import pipeline_human
    out = []
    for path in sorted((Path(pipeline_human._workspace()) / "Projects").glob(
            f"*/.artifacts/runs/{run_id}")):
        try:
            st = path.stat()
        except OSError:
            continue
        out.append((str(path), st.st_ino, st.st_mtime_ns))
    return tuple(out)


def lead(run_id: Optional[str]) -> Optional[Lead]:
    """The lead run *run_id* as its audit log says now; None when there is no such v1 run
    (or its log cannot be read: then nobody answers for its children).

    Cached under the stamp of its events and contract files, a failed read too (both
    ``load_engine`` returning None and the load raising): a damaged log is parsed, and
    warned about, once per version of its files, not on every call (design
    2026-11-30-every-turn-weight §2.3 ②: two bad logs were re-read six times a turn). A
    failure is kept only while the run's directory is also as it was (``_run_dirs``):
    ``load_engine`` finds the run there, so a run directory that was missing, doubled
    or moved for a moment is read again once it is back, whatever the log does. One
    that moved while the read ran is not kept at all, and none is kept longer than
    ``FAILURE_TTL_S``: a cause no stamp sees (the directory moved away and back during
    the read) recovers well before the Conductor's orphan limit. The warning is logged
    once per stamp, also when an expired failure is read again."""
    if not isinstance(run_id, str) or not RUN_ID_RE.fullmatch(run_id):
        return None
    stamp = _stamp(run_id)
    if stamp is None:
        return None
    with _LOCK:
        hit = _CACHE.get(run_id)
    if hit and hit[0] == stamp:
        if hit[1] is not None:
            return hit[1]
        where, until = hit[2]
        if time.monotonic() < until and where == _run_dirs(run_id):
            return None
    before = _run_dirs(run_id)
    found: Optional[Lead] = None
    try:
        from core.pipeline_human import load_engine
        engine = load_engine(run_id)
        if engine is not None:
            state = engine.projection()
            found = Lead(run_id=run_id, project=engine.project, owner=engine.owner_session(),
                         status=str(state.get("status") or ""),
                         stage=str(state.get("stage") or ""))
    except Exception as exc:                      # a damaged or foreign log answers for nothing
        with _LOCK:
            warn = _WARNED.get(run_id) != stamp
            _WARNED[run_id] = stamp
        if warn:
            logger.warning("swarm_run: lead run %s unreadable (%s)", run_id,
                           type(exc).__name__)
        found = None
    if found is None:
        if _run_dirs(run_id) != before:
            # moved during the read and maybe about to be put back as it was: keyed on
            # `before` it would then look unchanged, so it is not kept at all
            return None
        entry = (stamp, None, (before, time.monotonic() + FAILURE_TTL_S))
    else:
        entry = (stamp, found, None)
    with _LOCK:
        _CACHE[run_id] = entry
        if found is not None:
            _WARNED.pop(run_id, None)             # a later failure is a new episode: warn
    return found


def is_child(row: Any) -> bool:
    return isinstance(row, dict) and bool(row.get("parent_run"))


def owner_of(row: Any) -> Optional[str]:
    """The session that answers for this dispatched run (see the module doc)."""
    if not isinstance(row, dict):
        return None
    if row.get("parent_run"):
        found = lead(row.get("parent_run"))
        return found.owner if found else None
    took = adopted(row.get("dispatch_id"))
    if took:
        return took
    owner = row.get("dispatched_from")
    return owner if isinstance(owner, str) and owner else None


#: the adoptions as last read: (the file's stat, dispatch id -> its entry)
_OWNERS: dict[str, Any] = {"stamp": None, "map": {}}
#: guards _OWNERS and every write of the file (held over one small read or write)
_OWNERS_LOCK = threading.Lock()


def _owners_path():
    from core import swarm_out
    return swarm_out._state_dir() / "owners.json"


def _owners() -> dict[str, dict]:
    """dispatch id -> ``{session, from, by, at}``; re-read only when the file changed. A
    file that does not read holds no adoption (each run's owner is then its dispatcher)."""
    import json
    import os
    p = _owners_path()
    try:
        st = os.stat(p)
        stamp: tuple = (str(p), st.st_mtime_ns, st.st_size)
    except OSError:
        stamp = (str(p), None)
    with _OWNERS_LOCK:
        if stamp == _OWNERS["stamp"]:
            return _OWNERS["map"]
        got: dict[str, dict] = {}
        if stamp[1] is not None:
            try:
                d = json.loads(p.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                d = {}
            got = {k: v for k, v in (d.items() if isinstance(d, dict) else ())
                   if isinstance(k, str) and isinstance(v, dict) and isinstance(v.get("session"), str)}
        _OWNERS.update(stamp=stamp, map=got)
        return got


def adopted(dispatch_id: Any) -> Optional[str]:
    """The session that adopted this run, or None."""
    if not isinstance(dispatch_id, str) or not dispatch_id:
        return None
    e = _owners().get(dispatch_id)
    return e["session"] if e else None


def handed_over(key: Any) -> Optional[dict]:
    """The owner entry ``{session, from, by, at}`` of the run (or session plan) *key* when
    SwarmAI moved it to the Swarm Out session by itself (module doc), else None."""
    e = _owners().get(key) if isinstance(key, str) else None
    return e if e and e.get("by") == "product" and isinstance(e.get("from"), str) and e["from"] else None


class OwnerChanged(ValueError):
    """The run's owner changed since the caller checked it; the message is safe to show."""


def set_owner(dispatch_id: str, session: str, previous: Optional[str], by: str, at: str) -> None:
    """Record that *session* answers for *dispatch_id* from now on (core/swarm_out_actor
    checks who may). *previous*: the owner the caller checked; when the file names
    another adopter by now (two adoptions at once), OwnerChanged and nothing is written.
    What SwarmAI moved (``handed_over``) and the person then moves on with the Swarm Out tab
    (*by* ``person``: its New session) stays so marked, only its session changes: the next
    Swarm Out session needs the same history, and the session it came from can still be
    told and take it back. Written whole to a fresh name renamed into place, under the lock."""
    import json
    import os
    import secrets
    p = _owners_path()
    with _OWNERS_LOCK:
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            d = {}
        d = d if isinstance(d, dict) else {}
        was = d.get(dispatch_id) if isinstance(d.get(dispatch_id), dict) else {}
        cur = was.get("session")
        if cur is not None and cur != previous:
            raise OwnerChanged("another session took this run over a moment ago")
        kept = by == "person" and was.get("by") == "product" and was.get("from") not in (None, session)
        d[dispatch_id] = {**was, "session": session} if kept else \
            {"session": session, "from": previous, "by": by, "at": at}
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.parent / f".{p.name}.{secrets.token_hex(6)}.tmp"
        tmp.write_text(json.dumps(d, indent=1), encoding="utf-8")
        os.replace(tmp, p)
        _OWNERS["stamp"] = ("written",)         # the next read takes the file as written


def forget_owner(key: str) -> None:
    """Drop the owner entry of *key* (a session plan that is removed: core/swarm_out_plans
    ``forget_unsent``); nothing to do when it has none. Written like ``set_owner``; a
    write that fails raises OSError and leaves the file as it was (no stray temp file)."""
    import json
    import os
    import secrets
    p = _owners_path()
    with _OWNERS_LOCK:
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return
        except ValueError:
            return                              # a file that does not read holds no adoption
        if not isinstance(d, dict) or key not in d:
            return
        d.pop(key)
        tmp = p.parent / f".{p.name}.{secrets.token_hex(6)}.tmp"
        try:
            tmp.write_text(json.dumps(d, indent=1), encoding="utf-8")
            os.replace(tmp, p)
        except OSError:
            tmp.unlink(missing_ok=True)
            raise
        _OWNERS["stamp"] = ("written",)


def check_child_dispatch(parent_run: str, wp: str, session: Optional[str],
                         rows: "Iterable[dict] | Callable[[], Iterable[dict]]", *,
                         again: bool = False) -> Lead:
    """The lead run, when *session* may dispatch work package *wp* for it now; else
    ChildRefused naming the rule. *rows*: the dispatch log (every row so far), or the
    function that reads it (then read under the count's lock). *again*: a new attempt at
    a package that went out; without it a package that went out, or is going out now,
    is refused (a correction is said to be one). Counted: *wp*'s dispatches (at most
    MAX_WP_DISPATCHES) and the run's (at most MAX_RUN_DISPATCHES), in flight included;
    each one let through is ``release``d when it ends."""
    if not isinstance(wp, str) or not WP_RE.fullmatch(wp):
        raise ChildRefused("a child needs a work package id: letters, digits, - or _, at most 32")
    found = lead(parent_run)
    if found is None:
        raise ChildRefused(f"{str(parent_run)[:40]!r} is not a pipeline run on this machine")
    if not session or session != found.owner:
        raise ChildRefused(f"only the session that drives {found.run_id} dispatches its children")
    if found.ended:
        raise ChildRefused(f"{found.run_id} has ended ({found.status}); it dispatches nothing more")
    from core import dispatch_plan
    try:
        dispatch_plan.reserve(parent_run, wp, rows, belongs=lambda r: r.get("parent_run") == parent_run,
                              again=again, is_open=dispatch_plan.is_open, max_wp=MAX_WP_DISPATCHES,
                              max_plan=MAX_RUN_DISPATCHES, kind="child")
    except dispatch_plan.CountRefused as exc:
        raise ChildRefused(str(exc)) from None
    return found


def release(parent_run: str, wp: str) -> None:
    """The dispatch that ``check_child_dispatch`` let through has ended (its row, if one
    was written, is in the log now)."""
    from core import dispatch_plan
    dispatch_plan.release(parent_run, wp)


def _freeze_dir(run_id: str):
    from pathlib import Path
    from core import swarm_out
    if not RUN_ID_RE.fullmatch(run_id or ""):
        raise ChildRefused("not a run id")
    return Path(swarm_out._state_dir()).parent / "swarm-run" / run_id


def frozen(run_id: str) -> Optional[dict]:
    """The freeze of *run_id* (``{brain, digest, files, revision, model, at}``), or None."""
    import json
    try:
        data = json.loads((_freeze_dir(run_id) / "freeze.json").read_text(encoding="utf-8"))
    except (OSError, ValueError, ChildRefused):
        return None
    return data if isinstance(data, dict) else None


def frozen_package(run_id: str) -> Optional[tuple[bytes, str, int]]:
    f = frozen(run_id)
    if not f:
        return None
    try:
        data = (_freeze_dir(run_id) / "brain.pkg").read_bytes()
    except OSError:
        return None
    return data, f["digest"], int(f.get("files") or 0)


def freeze(workspace, run_id: str, brain: str, revision: str) -> dict:
    """The run's freeze, made now if it has none (see the module doc). Raises
    ChildRefused when the Brain cannot be packaged or is not the run's."""
    import json
    import os
    import time
    _freeze_dir(run_id)                       # a bad run id is refused before a lock is made
    with _LOCK:
        run_lock = _FREEZE_LOCKS.setdefault(run_id, threading.Lock())
    # the run's own lock: two first children of one run make one package; lead() and
    # other runs' freezes do not wait for the packaging
    with run_lock:
        have = frozen(run_id)
        if have:
            if have.get("brain") != brain:
                raise ChildRefused(f"{run_id}'s children go under {have.get('brain')}")
            return have
        from core import brain_sync_host, swarm_out_model
        try:
            data, digest, n = brain_sync_host._package(workspace, brain, brain in brain_sync_host.DEFAULT_BRAINS)
        except Exception as exc:  # noqa: BLE001 — named to the lead run
            raise ChildRefused(f"{brain} cannot be packaged for the Swarm Run: {exc}") from None
        rec = {"brain": brain, "digest": digest, "files": n, "revision": revision,
               "model": swarm_out_model.host_model() or "", "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
        d = _freeze_dir(run_id)
        d.mkdir(parents=True, exist_ok=True)
        (d / "brain.pkg.tmp").write_bytes(data)
        os.replace(d / "brain.pkg.tmp", d / "brain.pkg")
        (d / "freeze.json.tmp").write_text(json.dumps(rec), encoding="utf-8")
        os.replace(d / "freeze.json.tmp", d / "freeze.json")
        return rec


def drop_freeze(run_id: str) -> None:
    """Remove an ended run's freeze (its children no longer need the package)."""
    import shutil
    try:
        shutil.rmtree(_freeze_dir(run_id), ignore_errors=True)
    except ChildRefused:
        pass
    # the run's freeze lock stays: a freeze still being made holds it, and a new one
    # would let a second packaging run beside it (one lock per run costs nothing)


def held_hives(rows: Iterable[dict], brain: str, digest: Optional[str], run_id: Optional[str]) -> set[str]:
    """Hive ids where another Swarm Run that has not ended holds *brain* frozen at a digest
    other than *digest* (design §5.1, I15): a dispatch does not put another version of
    the Brain there while that run's children use it."""
    out: set[str] = set()
    for r in rows:
        if not is_child(r) or r.get("project") != brain or r.get("parent_run") == run_id:
            continue
        f = frozen(str(r.get("parent_run")))
        found = lead(r.get("parent_run"))
        if not f or found is None or found.ended or f.get("digest") == digest:
            continue
        if r.get("hive_id"):
            out.add(str(r["hive_id"]))
    return out


def child_report(run_id: str, recorded: Iterable[dict]) -> list[dict]:
    """For a lead run's REPORT and REFLECT (design §5.8, §7 point 9, §16): each child of
    the run in Swarm Out's dispatch log (the truth of what went out: a dispatch whose
    ``child_dispatched`` event was never written is listed too), with what the run's log
    adds (``again_of``), how it ended in Swarm Out and what the lead run did with it (its
    decision record's ``by: agent`` entries, design 2026-11-02-hive-run-decision-record
    §3). *recorded*: the ``child_dispatched`` payloads. Read from files; never asks a Hive."""
    from core import swarm_out, swarm_out_settle
    events = {str(c.get("dispatch_id")): c for c in recorded if isinstance(c, dict) and c.get("dispatch_id")}
    try:
        logged = children(swarm_out._read_log(), run_id)
    except (OSError, ValueError):
        logged = []                    # the run's own log is all there is to say then
    items, seen = [], set()
    for r in logged:
        did = str(r.get("dispatch_id") or "")
        if not did or did in seen:
            continue
        seen.add(did)
        e = events.get(did) or {}
        items.append({"dispatch_id": did, "wp": r.get("wp") or e.get("wp"),
                      "hive": r.get("hive") or e.get("hive"), "again_of": e.get("again_of")})
    items += [e for did, e in events.items() if did not in seen]
    out = []
    for c in items:
        did = str(c.get("dispatch_id") or "")
        if not did:
            continue
        try:
            rec = swarm_out_settle.load(did)
        except Exception as exc:  # noqa: BLE001 — a child whose record is gone is listed as such
            logger.warning("swarm_run: settle record of %s unreadable for REPORT (%s)", did, type(exc).__name__)
            rec = {}
        settled = rec.get("settled") if isinstance(rec.get("settled"), dict) else {}
        outcome = settled.get("outcome") or ("handled" if rec.get("handled_at") else
                                             "discarded" if rec.get("abandoned_at") else "open")
        lead_did = [{"decision": e.get("decision"), "why": e.get("why")}
                    for e in rec.get("commands") or []
                    if isinstance(e, dict) and e.get("by") == "agent" and e.get("decision") != "dispatch"]
        out.append({"dispatch_id": did, "wp": c.get("wp"), "hive": c.get("hive"),
                    "again_of": c.get("again_of"), "outcome": outcome, "lead_run": lead_did})
    return out


def open_children(run_id: str) -> list[dict]:
    """The children of *run_id* nothing has closed yet (read from the dispatch log and the
    settle records; for ``next``)."""
    from core import swarm_out, swarm_out_settle
    out = []
    for r in children(swarm_out._read_log(), run_id):
        rec = swarm_out_settle.load(str(r.get("dispatch_id")))
        if not (rec.get("handled_at") or rec.get("abandoned_at") or rec.get("settled")):
            out.append(r)
    return out


def view(run_id: str) -> Optional[dict]:
    """What the Swarm Run card shows above its children (design §5.9): the lead run's
    title, project, profile and status, how many packages its plan has (the plan itself,
    every package with its dependencies sent or not, is core/swarm_out_plans.run_view), and
    the children's spend (each child's own, by dispatch id: never added twice, I10). The
    children's rows themselves are Swarm Out's ``/runs`` (filtered by ``parent_run``).
    None when *run_id* is not a readable v1 run."""
    import json
    found = lead(run_id)
    if found is None:
        return None
    from core import swarm_out, swarm_out_results
    from core.pipeline_human import load_engine
    engine = load_engine(run_id)
    if engine is None:
        return None                   # gone since its log was read
    try:
        title = engine._run_title()
    except Exception as exc:  # noqa: BLE001 — the card names the run by its id then
        logger.debug("swarm_run: %s has no readable title (%s)", run_id, type(exc).__name__)
        title = None
    try:
        plan = json.loads((engine.run_dir / "children.json").read_text(encoding="utf-8")).get("children") or []
    except (OSError, ValueError, AttributeError):
        plan = []
    kids = children(swarm_out._read_log(), run_id)
    spend = swarm_out_results.spend_of([str(r.get("dispatch_id")) for r in kids])
    cost = sum(float(v.get("cost_usd") or 0) for v in spend.values())
    return {"run_id": run_id, "project": found.project, "title": title or run_id,
            "profile": engine.contract.get("profile"), "status": found.status, "stage": found.stage,
            "children": len(kids), "planned": len(plan),
            "children_cost_usd": round(cost, 4) if spend else None}


def children(rows: Iterable[dict], run_id: str) -> list[dict]:
    """The dispatched children of *run_id*, oldest first."""
    return [r for r in rows if isinstance(r, dict) and r.get("parent_run") == run_id]
