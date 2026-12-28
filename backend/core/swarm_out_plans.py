"""A conversation session's dispatch plans, kept by the daemon (design
docs/design/2026-11-30-session-dispatch-plan.md §4.3; the format is core/dispatch_plan).

A session that splits a large piece of work into several Swarm Out dispatches may write
them down first as a plan: its packages, what each waits for (``after``), the Brain each
goes under. The plan lives on the Host, so a compaction, a restart or self-healing loses
nothing; its picture (``view``) is computed from the plan, the dispatch log and the runs
snapshot every time it is read.

- Files: ``state/swarm-out/plans/<plan>.json`` (the plan: id, title, the session that wrote
  it, the person it is, its packages, when each package's task last changed, ``rev``: how
  many times it was written, what a write that adds a wave checks it read) and
  ``<plan>.sent.json`` (the packages a dispatch set out to send: written by the plan check
  before anything is sent, removed only when that dispatch was plainly refused and left
  no row). Only this module writes them, under ``_LOCK``; the CLI calls the routes.
- Owner: ``state/swarm-out/owners.json`` keyed by the plan id, the same entries and lock as
  a run's adoption (core/swarm_run ``set_owner``, ``_OWNERS_LOCK``); no entry: the session
  that wrote it. ``hand_over`` moves every open plan of the old session to the new one (or,
  with ``only``, the plan of a run SwarmAI moves itself), ``adopt_plan`` takes a plan with
  an adopted run only when the plan's owner session is gone, or when SwarmAI had moved the
  plan away from the adopting session (core/swarm_out_actor).
- ``check_dispatch``: what ``core/swarm_out.dispatch_spec`` asks before a dispatch that
  names a plan goes out: the caller owns the plan, the package is in it, the dispatch
  carries the package's work as the plan has it (its frozen fields), and the counters
  (core/dispatch_plan.reserve) let it through. Dependencies are not checked: an unready
  package is sent, and the view marks it.
- ``forget_unsent``: a plan that nothing went out of, removed by the command that just
  wrote it (``dispatch-many --new`` / ``dispatch --new`` whose every send was refused).
- ``finish``: the plan's one explicit end. Its owner says no package will be added or
  dispatched again (every package went out); from then on a rewrite and every dispatch of
  it, ``--again`` included, are refused. A plan whose packages are all accepted, or
  dropped (core/dispatch_plan.derive: discarded on purpose, or behind packages that were),
  is only ``done`` (a later wave can still be added to it, and ``--again`` on a dropped
  package opens it again); ``outcome`` reads a plan as finished
  work: ``accepted`` once it is finished and every package's latest dispatch is
  accepted, ``closed`` once it is finished and one of them can no longer be (closed, or
  never sent), else ``open``. A ToDo dispatched to a plan waits for that
  (core/todo_conditions ``swarm_out_work``).
- ``view`` / ``session_views`` / ``run_view`` / ``all_views`` / ``plan_view``: what ``GET
  /api/swarm-out/plans`` answers (``?session=``, ``?run=``, ``?scope=all``: every plan of
  this person on this Host, for the Swarm Out panel; design
  docs/design/2026-11-30-runs-grouped-by-plan.md §4.2; ``?plan=``: one plan by its id,
  for a plan card in a chat, design docs/design/2026-11-30-plan-dag-in-chat.md §4.2),
  each package with its
  ``attempts``; ``digest_line``: the plan's line in the change block before the next
  message (core/swarm_out_follow.digest).

Everything shown is a Host field: ids and titles this machine's agent wrote, stages,
times. No text a Hive wrote reaches a plan.
"""
from __future__ import annotations

import json
import logging
import os
import re
import secrets
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Iterable, Optional

from core import dispatch_plan

logger = logging.getLogger(__name__)

PLAN_ID_RE = re.compile(r"pl_[0-9a-f]{8}")
MAX_TITLE_CHARS = dispatch_plan.MAX_TITLE_CHARS
#: plans of one session a view lists: the open ones, and the done ones this recent
DONE_SHOWN_DAYS = 3
#: guards every plan file and sent mark (held for one small read or write, and for a
#: dispatch's check: the count's lock is taken inside it, never the other way round)
_LOCK = threading.Lock()


class PlanRefused(ValueError):
    """A plan write or a plan dispatch that is refused; the message is safe to show."""


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _dir() -> Path:
    from core import swarm_out
    return swarm_out._state_dir() / "plans"


def _rev(doc: dict[str, Any]) -> int:
    """How many times the plan was written (``rev``); 0 for a plan kept before it, or a
    value that is not a whole number (a file edited by hand reads as never counted)."""
    v = doc.get("rev")
    return v if isinstance(v, int) and not isinstance(v, bool) and v >= 0 else 0


def valid_id(plan_id: Any) -> bool:
    return isinstance(plan_id, str) and bool(PLAN_ID_RE.fullmatch(plan_id))


def _path(plan_id: str) -> Path:
    if not valid_id(plan_id):
        raise PlanRefused("not a plan id (pl_ and 8 hex digits)")
    return _dir() / f"{plan_id}.json"


def _sent_path(plan_id: str) -> Path:
    return _path(plan_id).with_name(f"{plan_id}.sent.json")


def _write(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.parent / f".{path.name}.{secrets.token_hex(6)}.tmp"
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, path)


def load(plan_id: str) -> Optional[dict[str, Any]]:
    """The plan *plan_id* as kept, or None (no such plan, or a file that does not read)."""
    try:
        d = json.loads(_path(plan_id).read_text(encoding="utf-8"))
    except (OSError, ValueError, PlanRefused):
        return None
    return d if isinstance(d, dict) and d.get("plan") == plan_id else None


def _read_sent(plan_id: str) -> set[str]:
    try:
        d = json.loads(_sent_path(plan_id).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return set()
    return {w for w in d if isinstance(w, str)} if isinstance(d, list) else set()


def owner(doc: dict[str, Any]) -> Optional[str]:
    """The session that answers for the plan: the one it was handed over or adopted to
    (``owners.json``), else the one that wrote it."""
    from core import swarm_run
    took = swarm_run.adopted(doc.get("plan"))
    s = took or doc.get("session")
    return s if isinstance(s, str) and s else None


def _rows_of(plan_id: str, log: Iterable[dict]) -> list[dict]:
    return [r for r in log if isinstance(r, dict) and r.get("plan") == plan_id]


def sent_packages(plan_id: str, log: Iterable[dict]) -> set[str]:
    """Packages that went out or are going out: the sent mark and the log's rows."""
    return _read_sent(plan_id) | {str(r.get("wp")) for r in _rows_of(plan_id, log) if r.get("wp")}


def _log() -> list[dict]:
    from core import swarm_out
    return swarm_out._read_log()


# ── writing a plan ───────────────────────────────────────────────────────────

def write(session: Optional[str], raw: Any, plan_id: Optional[str] = None, *,
          log: Callable[[], list[dict]] = _log, person: Optional[str] = None,
          expect: Optional[int] = None) -> dict[str, Any]:
    """Check *raw* (``{"title", "packages": [...]}``, an optional top-level ``brain`` for
    packages that name none) whole and keep it: a new plan of *session*, or with
    *plan_id* that plan rewritten, by its owner only. A package that went out (or is going
    out) stays, its work as sent (``dispatch_plan.SESSION_SENT_KEYS``); its title, brief,
    ``why`` and ``after`` may change, and packages not sent may be added, changed or
    removed. *person*: the person *session* is (core/swarm_out._person_of), kept with a
    new plan. *expect*: with *plan_id*, the plan's ``rev`` the caller read (the CLI adding
    a wave: its packages plus the new ones); a plan written since is refused, so one wave
    never overwrites another. ``rev`` counts the plan's writes (a plan kept before it
    reads 0). Raises PlanRefused."""
    from core.app_session_id import valid_app_session_id
    if not valid_app_session_id(session):
        raise PlanRefused("this command has no session id: run it as one plain command in your Bash tool")
    if not isinstance(raw, dict):
        raise PlanRefused('the plan is {"title": "...", "packages": [{"wp", "title", "brain", "task", ...}]}')
    title = " ".join(str(raw.get("title") or "").split())
    if not title or len(title) > MAX_TITLE_CHARS:
        raise PlanRefused(f"the plan needs a title (at most {MAX_TITLE_CHARS} characters)")
    unknown = set(raw) - {"title", "packages", "brain"}
    if unknown:
        raise PlanRefused(f"unknown plan field(s) {', '.join(sorted(unknown))}")
    items = raw.get("packages")
    if isinstance(raw.get("brain"), str) and isinstance(items, list):
        items = [{**({"brain": raw["brain"]} if isinstance(p, dict) and not p.get("brain") else {}),
                  **(p if isinstance(p, dict) else {})} if isinstance(p, dict) else p for p in items]
    try:
        packages = dispatch_plan.validate({"packages": items}, session=True)
    except dispatch_plan.PlanError as exc:
        raise PlanRefused(str(exc)) from None
    now = _now()
    with _LOCK:                    # a dispatch's check marks what it sends under the same lock
        if plan_id is not None:
            doc = load(plan_id)
            if doc is None:
                raise PlanRefused(f"there is no plan {str(plan_id)[:40]!r} (`swarm_out plan show` lists yours)")
            if owner(doc) != session:
                raise PlanRefused(f"{plan_id} is another session's plan: only the session that answers for it "
                                  "rewrites it")
            if doc.get("finished_at"):
                raise PlanRefused(f"{plan_id} is finished: no package is added to it any more. More work "
                                  "is a new plan (--new)")
            if expect is not None and _rev(doc) != expect:
                raise PlanRefused(f"{plan_id} changed since it was read (another write of it ran meanwhile): "
                                  "run the command again; nothing was written")
            old = {c["wp"]: c for c in doc.get("packages") or [] if isinstance(c, dict) and c.get("wp")}
            new = {c["wp"]: c for c in packages}
            for wp in sorted(sent_packages(plan_id, log()) & set(old)):
                changed = dispatch_plan.frozen_changes(old[wp], new.get(wp), dispatch_plan.SESSION_SENT_KEYS)
                if changed == ["*"]:
                    raise PlanRefused(f"{wp} went out already: it stays in the plan")
                if changed:
                    raise PlanRefused(f"{wp} went out already: its {', '.join(changed)} stay as sent (a "
                                      "correction goes with `swarm_out plan dispatch --again <wp> --note-file F`)")
            was = doc.get("task_at") if isinstance(doc.get("task_at"), dict) else {}
            task_at = {wp: (was.get(wp) or now) if wp in old and old[wp].get("task") == c.get("task") else now
                       for wp, c in new.items()}
        else:
            plan_id = "pl_" + secrets.token_hex(4)
            # an id whose sent mark is still on disk is taken too: a new plan never reads
            # another plan's mark
            while _path(plan_id).exists() or _sent_path(plan_id).exists():
                plan_id = "pl_" + secrets.token_hex(4)
            doc = {"plan": plan_id, "session": session, "person": person or "", "created_at": now}
            task_at = {c["wp"]: now for c in packages}
        doc = {**doc, "title": title, "packages": packages, "task_at": task_at, "updated_at": now,
               "rev": _rev(doc) + 1}
        try:
            _write(_path(plan_id), doc)
        except OSError as exc:
            raise PlanRefused(f"the plan could not be kept ({type(exc).__name__})") from None
    return doc


# ── dispatching one of its packages ──────────────────────────────────────────

def _same(key: str, pkg: dict[str, Any], fields: dict[str, Any], again: bool) -> bool:
    want, got = pkg.get(key) or None, fields.get(key) or None
    if key == "task" and again and isinstance(got, str) and isinstance(want, str):
        return got == want or got.startswith(want + dispatch_plan.CORRECTION_HEAD)
    return want == got


def check_dispatch(plan_id: str, wp: str, session: Optional[str], fields: dict[str, Any], *,
                   again: bool = False, log: "Callable[[], list[dict]]" = _log) -> None:
    """Let one dispatch of package *wp* of plan *plan_id* through, or raise PlanRefused.
    The caller must own the plan now, the package must be in it, and *fields* (the
    dispatch's ``brain task acceptance execution returns mode base repos page_for needs_private source_ref``) must be the
    package's (with *again*, the task may carry the correction after it). Counted by
    ``dispatch_plan.reserve`` (each one let through is ``dispatch_ended`` later), and
    marked as going out before anything is sent, so a rewrite meanwhile cannot change it."""
    if not valid_id(plan_id):
        raise PlanRefused("not a plan id (pl_ and 8 hex digits)")
    if not isinstance(wp, str) or not dispatch_plan.WP_RE.fullmatch(wp):
        raise PlanRefused("a plan's package needs its work package id: letters, digits, - or _, at most 32")
    if not session:
        raise PlanRefused("a plan's package is dispatched by the session that answers for the plan: "
                          "run it as one plain command in your Bash tool")
    with _LOCK:
        doc = load(plan_id)
        if doc is None:
            raise PlanRefused(f"there is no plan {plan_id}")
        if owner(doc) != session:
            raise PlanRefused(f"only the session that answers for {plan_id} dispatches its packages")
        if doc.get("finished_at"):
            raise PlanRefused(f"{plan_id} is finished: none of its packages is dispatched again. More work "
                              "is a new plan (--new)")
        pkg = next((c for c in doc.get("packages") or [] if isinstance(c, dict) and c.get("wp") == wp), None)
        if pkg is None:
            raise PlanRefused(f"{wp} is not a package of {plan_id} (`swarm_out plan show --plan {plan_id}`)")
        differ = [k for k in dispatch_plan.SESSION_SENT_KEYS if not _same(k, pkg, fields, again)]
        if differ:
            raise PlanRefused(f"{wp}: the dispatch's {', '.join(differ)} are not the plan's: dispatch it with "
                              "`swarm_out plan dispatch`, or change the plan first")
        try:
            dispatch_plan.reserve(plan_id, wp, log, belongs=lambda r: r.get("plan") == plan_id, again=again,
                                  is_open=dispatch_plan.is_open, kind="plan")
        except dispatch_plan.CountRefused as exc:
            raise PlanRefused(str(exc)) from None
        try:
            _write(_sent_path(plan_id), sorted(_read_sent(plan_id) | {wp}))
        except OSError as exc:
            dispatch_plan.release(plan_id, wp)
            raise PlanRefused(f"the plan's record could not be written ({type(exc).__name__}); "
                              "nothing was sent") from None


def dispatch_ended(plan_id: str, wp: str, *, sent_nothing: bool, again: bool = False,
                   log: "Callable[[], list[dict]]" = _log) -> None:
    """The dispatch ``check_dispatch`` let through has ended. *sent_nothing*: it ended in
    anything but SwarmOutMaybeSent: a first dispatch's mark goes unless the log has a row
    of it (every dispatch that may have reached a Hive writes one, so a mark without a row
    would only leave a package nobody can change, correct or dispatch again)."""
    dispatch_plan.release(plan_id, wp)
    if not sent_nothing or again:
        return
    try:
        with _LOCK:
            if any(r.get("wp") == wp for r in _rows_of(plan_id, log())):
                return
            _write(_sent_path(plan_id), sorted(_read_sent(plan_id) - {wp}))
    except OSError:
        logger.warning("swarm_out_plans: %s %s stays marked sent (the mark could not be written)", plan_id, wp)


def forget_unsent(session: Optional[str], plan_id: str, *, log: Callable[[], list[dict]] = _log) -> None:
    """Remove the plan *plan_id* that nothing went out of: its file, its sent mark and its
    owner entry. What ``dispatch-many --new`` and ``dispatch --new`` call when the plan they
    just wrote sent nothing (each send refused), so a plan kept only as a dead copy of the
    one written when the command is run again never stays. Refused (PlanRefused) unless
    *session* answers for it, it was written exactly once (``rev`` 1: no later wave, no
    finish), no row of the dispatch log names it, no sent mark holds a package (one that
    may have gone out) and none is being dispatched now; all checked under the lock a
    dispatch's check marks its package under."""
    from core import swarm_run
    if not valid_id(plan_id):
        raise PlanRefused("not a plan id (pl_ and 8 hex digits)")
    with _LOCK:
        doc = load(plan_id)
        if doc is None:
            raise PlanRefused(f"there is no plan {plan_id}")
        if owner(doc) != session:
            raise PlanRefused(f"{plan_id} is another session's plan: only the session that answers for it "
                              "removes it")
        if _rev(doc) != 1 or doc.get("finished_at"):
            raise PlanRefused(f"{plan_id} was written more than once: it is kept")
        if dispatch_plan.in_flight(plan_id) or sent_packages(plan_id, log()):
            raise PlanRefused(f"a package of {plan_id} went out, or may have: it is kept")
        # each step leaves a whole plan until the last: its sent mark removed (it holds no
        # package, checked above, so a plan kept without it is the same plan), the plan
        # file moved out of the plans' listing (a hidden name no glob reads), its owner
        # entry dropped (the file moved back when that fails: plan and entry stay
        # together), then the moved file removed (a failure there leaves a hidden file
        # nothing reads)
        gone = _path(plan_id).with_name(f".{plan_id}.{secrets.token_hex(6)}.gone")
        try:
            _sent_path(plan_id).unlink(missing_ok=True)
            os.replace(_path(plan_id), gone)
        except OSError as exc:
            raise PlanRefused(f"the plan could not be removed ({type(exc).__name__}): it is kept") from None
        try:
            swarm_run.forget_owner(plan_id)
        except OSError as exc:
            try:
                os.replace(gone, _path(plan_id))
            except OSError:
                logger.error("swarm_out_plans: %s could not be put back after its owner entry stayed", plan_id)
            raise PlanRefused(f"the plan could not be removed ({type(exc).__name__}): it is kept") from None
        try:
            gone.unlink(missing_ok=True)
        except OSError:
            logger.warning("swarm_out_plans: %s of a removed plan stays on disk", gone.name)


# ── its end ──────────────────────────────────────────────────────────────────

def finish(session: Optional[str], plan_id: str, *, log: Callable[[], list[dict]] = _log) -> dict[str, Any]:
    """End the plan *plan_id*: no package is added to it or dispatched again (``write`` and
    ``check_dispatch`` refuse from now on). Its owner only, and only when every package
    went out (the dispatch log has a row of it: one never sent is removed from the plan
    first, or dispatched) and none is being dispatched now (a first dispatch or an
    ``--again`` that ``check_dispatch`` let through, under the same lock, is waited for);
    a plan finished already is returned as it is. Raises PlanRefused."""
    if not valid_id(plan_id):
        raise PlanRefused("not a plan id (pl_ and 8 hex digits)")
    with _LOCK:
        doc = load(plan_id)
        if doc is None:
            raise PlanRefused(f"there is no plan {plan_id}")
        if owner(doc) != session:
            raise PlanRefused(f"{plan_id} is another session's plan: only the session that answers for it "
                              "finishes it")
        if doc.get("finished_at"):
            return doc
        # a dispatch let through (check_dispatch reserves under this same lock) and not
        # ended yet, a first one or an --again: the plan is not finished under it
        flying = dispatch_plan.in_flight(plan_id)
        if flying:
            raise PlanRefused(f"{', '.join(flying)} is being dispatched now: finish the plan once that "
                              "dispatch has answered")
        # a dispatch row, not only the sent mark: a package still going out has no row
        # yet, and the plan is finished only on what reached the log
        sent = {str(r.get("wp")) for r in _rows_of(plan_id, log()) if r.get("wp")}
        unsent = [str(c.get("wp")) for c in doc.get("packages") or []
                  if isinstance(c, dict) and c.get("wp") not in sent]
        if unsent:
            raise PlanRefused(f"{', '.join(unsent)} did not go out (or is still going out): dispatch {'it' if len(unsent) == 1 else 'them'}, "
                              f"or take {'it' if len(unsent) == 1 else 'them'} out of the plan "
                              f"(`swarm_out plan write --plan {plan_id}`), before finishing it")
        doc = {**doc, "finished_at": _now(), "updated_at": _now(), "rev": _rev(doc) + 1}
        try:
            _write(_path(plan_id), doc)
        except OSError as exc:
            raise PlanRefused(f"the plan could not be kept ({type(exc).__name__})") from None
    return doc


def outcome(plan_id: str) -> Optional[str]:
    """The plan as finished work: ``accepted`` (finished, every package's latest dispatch
    accepted), ``closed`` (finished, and a package's latest dispatch is closed or it never
    went out: it can no longer be accepted), ``open`` (not finished, or a package still
    runs), or None when there is no such plan. Reads files; call it off the event loop."""
    from core import swarm_out
    doc = load(plan_id)
    if doc is None:
        return None
    if not doc.get("finished_at"):
        return "open"
    v = view(doc, swarm_out._read_log(), swarm_out.snapshot())
    states = [i.get("state") for i in v.get("packages") or []]
    if not states:
        return "closed"
    if any(st not in ("done", "sent") for st in states):
        return "closed"
    return "accepted" if all(st == "done" for st in states) else "open"


# ── what a plan looks like now ───────────────────────────────────────────────

def _times(dispatch_id: str) -> dict[str, Any]:
    """From the run's settle record: the stage it says (accepted / closed / none), when it
    was accepted and when it was closed, and whether an explicit discard closed it
    (``discarded``, with ``discard_why``: ``_discard_of``)."""
    from core import swarm_out_settle
    try:
        rec = swarm_out_settle.load(dispatch_id)
    except Exception as exc:  # noqa: BLE001 — a record that cannot be read says nothing
        logger.debug("swarm_out_plans: settle record of %s unreadable (%s)", dispatch_id, type(exc).__name__)
        return {}
    settled = rec.get("settled") if isinstance(rec.get("settled"), dict) else {}
    verdict = rec.get("verdict") if isinstance(rec.get("verdict"), dict) else {}
    state = swarm_out_settle.closed_state(rec)
    done = sorted(t for t in (verdict.get("at") if verdict.get("value") == "pass" else None,
                              rec.get("handled_at"), rec.get("code_landed_at"), rec.get("manual_landed_at"),
                              settled.get("at") if state == "accepted" else None)
                  if isinstance(t, str) and t)
    closed = rec.get("abandoned_at") or (settled.get("at") if state == "closed" else None)
    out = {"stage": state, "done_at": done[0] if done else None, "closed_at": closed}
    discard = _discard_of(rec) if state == "closed" else None
    if discard is not None:
        out.update(discarded=True, discard_why=discard)
    return out


def _discard_of(rec: dict[str, Any]) -> Optional[str]:
    """The why of an explicit discard of the run (one line), None when it was not
    discarded: closed by expiry, its Hive gone or a revert is not one. Discarded: the
    discard's own mark (``abandoned_at``, written only by core/swarm_out_settle.discard,
    which only the discard route calls, for the agent or the person; or its settled
    outcome ``abandoned``), or a discard command in the run's decision record. The why:
    the last discard command's (core/swarm_out_record, the agent's ``--why`` or the
    person's; kept best-effort after the discard), else the discard's note."""
    cmds = rec.get("commands") if isinstance(rec.get("commands"), list) else []
    last = None
    for c in cmds:
        if isinstance(c, dict) and "discard" in (c.get("command"), c.get("decision")):
            last = c
    settled = rec.get("settled") if isinstance(rec.get("settled"), dict) else {}
    if last is None and not rec.get("abandoned_at") and settled.get("outcome") != "abandoned":
        return None
    why = dispatch_plan._line((last or {}).get("why")) or dispatch_plan._line(rec.get("discard_note"))
    return why or ("discarded by the person" if (last or {}).get("by") == "person" else "discarded")


def facts_of(rows: Iterable[dict], snapshot_rows: dict[str, dict], *, records: bool = True) -> dict[str, dict]:
    """dispatch id -> ``{stage, done_at, closed_at[, discarded, discard_why]}`` for *rows*:
    the stage the runs snapshot shows, else the settle record's; the times and the discard
    from the settle record (none with ``records`` False: the stage alone, and a discard
    only from the snapshot row: ``closed`` with why ``discarded``, core/swarm_out_settle
    derive, its reason then unknown)."""
    out = {}
    for r in rows:
        did = str(r.get("dispatch_id") or "")
        if not did:
            continue
        snap = snapshot_rows.get(did) or {}
        t = _times(did) if records else {}
        out[did] = {"stage": snap.get("stage") or t.get("stage"), "done_at": t.get("done_at"),
                    "closed_at": t.get("closed_at")}
        if t.get("discarded") or (snap.get("stage") == dispatch_plan.CLOSED and snap.get("why") == "discarded"):
            out[did].update(discarded=True, discard_why=t.get("discard_why"))
    return out


def _notes(packages: list[dict], view: dict, task_at: dict) -> list[str]:
    """What a package not sent yet does not get from the packages it waits for (design
    §4.2): only commits of the same Brain reach it (they land on this machine's checkout,
    where its dispatch starts); anything else the agent writes into its task before it
    sends it."""
    by = {c["wp"]: c for c in packages}
    items = {i["wp"]: i for i in view["packages"]}
    out = []
    for c in packages:
        if items[c["wp"]]["sent"]:
            continue
        for u in c.get("after") or []:
            up = by.get(u)
            if up is None:
                continue
            if up.get("returns") != "commits":
                out.append(f"{u} returns {'an' if str(up.get('returns'))[:1] in 'aeiou' else 'a'} "
                           f"{up.get('returns')}: before you dispatch {c['wp']}, write {u}'s conclusion into "
                           f"{c['wp']}'s task")
            elif up.get("brain") != c.get("brain"):
                out.append(f"{u} is under {up.get('brain')} and {c['wp']} under {c.get('brain')}: {u}'s commits "
                           f"do not reach {c['wp']}; write what it needs from {u} into its task")
            else:
                continue
            done_at = dispatch_plan._epoch(items[u].get("done_at"))
            changed = dispatch_plan._epoch(task_at.get(c["wp"]))
            if items[u]["state"] == "done" and done_at is not None and (changed is None or changed < done_at):
                out.append(f"{u} is done and {c['wp']}'s task has not changed since: write {u}'s conclusion "
                           f"into it before you dispatch it")
    return out


def view(doc: dict[str, Any], log: Iterable[dict], snapshot: Optional[dict], *, now: Any = None,
         records: bool = True) -> dict[str, Any]:
    """A session plan as ``GET /plans`` shows it: the derived picture
    (``dispatch_plan.derive``) with each package's own fields, the notes on what a
    package does not get from its upstream, and the text DAG (``text``)."""
    pid = str(doc.get("plan"))
    packages = [c for c in doc.get("packages") or [] if isinstance(c, dict)]
    rows = _rows_of(pid, log)
    snap = {str(r.get("dispatch_id")): r for r in (snapshot or {}).get("runs") or [] if isinstance(r, dict)}
    facts = facts_of(rows, snap, records=records)
    out = _derived(packages, rows, facts, now)
    out.update(kind="plan", plan=pid, title=doc.get("title"), owner=owner(doc), updated_at=doc.get("updated_at"),
               rev=_rev(doc), finished_at=doc.get("finished_at"))
    out["notes"] = _notes(packages, out, doc.get("task_at") if isinstance(doc.get("task_at"), dict) else {})
    out["text"] = dispatch_plan.render_text(out)
    if doc.get("finished_at"):
        out["text"] += f"\nfinished {doc['finished_at']}: no package is added or dispatched again"
    return out


def overlaps(view: dict[str, Any], going: Optional[Iterable[str]] = None) -> dict[str, Any]:
    """``dispatch_plan.overlaps`` for a plan as ``view`` shows it: two packages work on one
    repository when their Brains bind the same clone URL (its ``https``, ``git@`` and ``ssh://``
    forms are one), each limited to its ``repos``. Reads the Brains' bindings; a Brain that
    cannot be read counts as one repository. Never raises: what is shared is advice."""
    from core.project_agent import _bindings
    from core.project_agent_session import brain_dir
    from core.project_registry import get_swarmws
    from core.task_repos import TaskRepoError, repo_dir
    bound: dict[str, dict[str, str]] = {}

    def key(brain: str, name: str, url: str) -> str:
        try:
            return repo_dir(url)
        except TaskRepoError:
            return f"{brain}/{name}"

    def repos_of(item: dict[str, Any]) -> Iterable[str]:
        brain = str(item.get("brain") or "")
        if brain not in bound:
            try:
                got = _bindings(brain_dir(Path(get_swarmws()), brain))
                bound[brain] = {n: key(brain, n, str(b.clone or "")) for n, b in got.items()}
            except Exception as exc:  # noqa: BLE001 — advice only
                logger.debug("swarm_out_plans: the bindings of %s are unreadable (%s)", brain, type(exc).__name__)
                bound[brain] = {}
        names = bound[brain]
        return [k for n, k in names.items() if n in (item.get("repos") or names)] if names else [brain]
    try:
        return dispatch_plan.overlaps([i for i in view.get("packages") or [] if isinstance(i, dict) and i.get("wp")],
                                      repos_of, going)
    except Exception:  # noqa: BLE001 — a help to the reader; the plan is written or sent without it
        logger.warning("swarm_out_plans: the packages of %s were not compared", view.get("plan"), exc_info=True)
        return {"overlaps": []}


def attempts(wp: str, rows: list[dict], facts: dict) -> list[dict[str, Any]]:
    """Every dispatch of package *wp* among *rows* (the plan's own: ``plan`` or
    ``parent_run`` already matched), in the log's order: ``{dispatch_id, sent_at, hive,
    stage, ended}``, ``ended`` when it was accepted or closed (None while open). The one
    link between a package and its dispatches: ids, never titles."""
    out = []
    for r in rows:
        if r.get("wp") != wp:
            continue
        f = facts.get(str(r.get("dispatch_id") or "")) or {}
        st = f.get("stage")
        out.append({"dispatch_id": r.get("dispatch_id"), "sent_at": r.get("sent_at"), "hive": r.get("hive"),
                    "stage": st, "ended": f.get("done_at") if st == dispatch_plan.DONE
                    else f.get("closed_at") if st == dispatch_plan.CLOSED else None})
    return out


def _derived(packages: list[dict], rows: list[dict], facts: dict, now: Any) -> dict[str, Any]:
    out = dispatch_plan.derive(packages, rows, facts, now)
    by = {c["wp"]: c for c in packages}
    for i in out["packages"]:
        c = by[i["wp"]]
        i.update({k: c.get(k) for k in ("brief", "task", "acceptance", "returns", "execution", "brain", "mode",
                                        "base", "repos", "why", "hive", "needs_private", "source_ref", "files",
                                        "page_for")
                  if c.get(k) is not None})
        f = facts.get(str(i.get("dispatch_id") or "")) or {}
        if f.get("done_at"):
            i["done_at"] = f["done_at"]
        i["attempts"] = attempts(i["wp"], rows, facts)
    return out


def owned_by(session: str) -> list[dict[str, Any]]:
    """The plans *session* answers for, the latest written first."""
    try:
        names = sorted(p.name for p in _dir().glob("pl_*.json") if not p.name.endswith(".sent.json"))
    except OSError:
        return []
    out = []
    for n in names:
        doc = load(n[:-5])
        if doc is not None and owner(doc) == session:
            out.append(doc)
    return sorted(out, key=lambda d: str(d.get("updated_at") or ""), reverse=True)


def session_views(session: str, *, now: Any = None) -> list[dict[str, Any]]:
    """What ``GET /plans?session=`` answers: every open plan the session answers for, and
    those done within DONE_SHOWN_DAYS (the latest written first; ``_shown``: a plan nothing
    ever went out of counts as done). Reads files; call it off the event loop."""
    from core import swarm_out
    docs = owned_by(session)
    if not docs:
        return []
    log = swarm_out._read_log()
    snap = swarm_out.snapshot()
    t_now = dispatch_plan._epoch(now) if now is not None else datetime.now(timezone.utc).timestamp()
    out = []
    for d in docs:
        v = view(d, log, snap, now=now)
        if _shown(v, d, t_now):
            out.append(v)
    return out


def plan_view(plan_id: str, *, now: Any = None) -> Optional[dict[str, Any]]:
    """What ``GET /plans?plan=`` answers: the plan *plan_id* as ``view`` shows it, whoever
    answers for it now and however long ago it was done (a plan card in a chat's history
    reads it by its id); None when there is no such plan. Reads files; call it off the
    event loop."""
    from core import swarm_out
    doc = load(plan_id)
    if doc is None:
        return None
    return view(doc, swarm_out._read_log(), swarm_out.snapshot(), now=now)


def _ended_at(item: dict[str, Any]) -> float:
    """When a package ended: accepted, or its latest dispatch closed when it is dropped (0:
    no such time)."""
    t = dispatch_plan._epoch(item.get("done_at"))
    if t is None and item.get("dropped") and item.get("attempts"):
        t = dispatch_plan._epoch(item["attempts"][-1].get("ended"))
    return t or 0


def _shown(v: dict[str, Any], doc: dict[str, Any], t_now: float) -> bool:
    """Open, or done within DONE_SHOWN_DAYS: done when its last package was accepted or
    its dropped dispatch closed; a record without that time: when the plan was last
    written (never 0: the plan would vanish the moment it is done). A plan none of whose
    packages was ever dispatched (no row of the log names it) counts as done too: it
    leaves once it was last written more than DONE_SHOWN_DAYS ago (its file stays)."""
    written = dispatch_plan._epoch(doc.get("updated_at")) or t_now
    old = DONE_SHOWN_DAYS * 86400
    if not any(i.get("dispatches") for i in v["packages"]) and not dispatch_plan.in_flight(str(doc.get("plan"))):
        return t_now - written <= old
    last = max([_ended_at(i) for i in v["packages"]] + [written])
    return not (v["done"] and t_now - last > old)


# ── every plan of this person (the Swarm Out panel) ──────────────────────────

#: how long one ``all_views`` answer is kept with the same inputs: a plan's durations run
#: to now, so an answer is never kept longer than this
ALL_CACHE_S = 60
#: the last ``all_views`` answer: its key, the snapshot it read (the same object) and the
#: answer
_ALL: dict[str, Any] = {"key": None, "snap": None, "value": None}
_ALL_LOCK = threading.Lock()


def _stamp(path: Path) -> Optional[tuple[int, int]]:
    try:
        st = path.stat()
    except OSError:
        return None
    return st.st_mtime_ns, st.st_size


def _live(row: dict) -> bool:
    return row.get("stage") not in (dispatch_plan.DONE, dispatch_plan.CLOSED)


def all_views(person: str = "", *, now: Any = None) -> list[dict[str, Any]]:
    """What ``GET /plans?scope=all`` answers: every plan on this Host of *person* (the
    plan's ``person``; "" the install's owner, who the App is), open or done within
    DONE_SHOWN_DAYS, and the plan of each lead run the runs snapshot has a live child of
    (that person's), the latest written first, each with ``owner_title`` (the title of
    the session that answers for it). The dispatch log is read once; a plan file (and its
    sent mark) not changed in DONE_SHOWN_DAYS is not read unless the snapshot has a live
    run of it; the answer is kept until the log, the plans folder, the owners file, a
    lead run's ``children.json`` or the snapshot change, at most ALL_CACHE_S (a session
    renamed meanwhile shows its new title within that). Reads files; call it off the
    event loop."""
    from core import swarm_out, swarm_run
    snap = swarm_out.snapshot()
    t_now = dispatch_plan._epoch(now) if now is not None else datetime.now(timezone.utc).timestamp()
    children = tuple((run_id, _stamp(path) if path else None)
                     for run_id in _live_leads(snap, person) for path in [_children_path(run_id)])
    key = (person, _stamp(swarm_out._log_path()), _stamp(_dir()), _stamp(swarm_run._owners_path()), children,
           int(t_now // ALL_CACHE_S))
    with _ALL_LOCK:
        if _ALL["key"] == key and _ALL["snap"] is snap and _ALL["value"] is not None:
            return _ALL["value"]
    value = _all_views(person, snap, t_now, now)
    with _ALL_LOCK:
        _ALL.update(key=key, snap=snap, value=value)
    return value


def _live_leads(snap: Optional[dict], person: str) -> list[str]:
    """The lead runs the snapshot has a live child of, of *person*."""
    from core import swarm_out_actor
    rows = [r for r in (snap or {}).get("runs") or [] if isinstance(r, dict)]
    return sorted({str(r.get("parent_run")) for r in rows if r.get("parent_run") and _live(r)
                   and swarm_out_actor.run_person(r) == person})


def _all_views(person: str, snap: Optional[dict], t_now: float, now: Any) -> list[dict[str, Any]]:
    from core import swarm_out
    rows = [r for r in (snap or {}).get("runs") or [] if isinstance(r, dict)]
    live_plans = {str(r.get("plan")) for r in rows if r.get("plan") and _live(r)}
    leads = _live_leads(snap, person)
    try:
        names = sorted(n.name for n in _dir().glob("pl_*.json") if not n.name.endswith(".sent.json"))
    except OSError:
        names = []
    cutoff = t_now - DONE_SHOWN_DAYS * 86400
    log: Optional[list[dict]] = None
    out = []
    for name in names:
        pid = name[:-5]
        if pid not in live_plans:
            touched = [s[0] / 1e9 for s in (_stamp(_dir() / name), _stamp(_dir() / f"{pid}.sent.json")) if s]
            if not touched or max(touched) < cutoff:
                continue
        doc = load(pid)
        if doc is None or str(doc.get("person") or "") != person:
            continue
        if log is None:
            log = swarm_out._read_log()
        v = view(doc, log, snap, now=now)
        if _shown(v, doc, t_now):
            out.append(v)
    out.sort(key=lambda v: str(v.get("updated_at") or ""), reverse=True)
    for run_id in leads:
        if log is None:
            log = swarm_out._read_log()
        v = run_view(run_id, now=now, log=log, snapshot=snap)
        if v and v.get("packages"):
            out.append(v)
    titles = _session_titles({str(v["owner"]) for v in out if v.get("owner")})
    for v in out:
        v["owner_title"] = titles.get(str(v.get("owner") or ""))
    return out


def _session_titles(ids: set[str]) -> dict[str, str]:
    """session id -> its title, from this Host's session table (one read-only query); a
    table that cannot be read gives none."""
    import sqlite3
    from config import get_app_data_dir
    if not ids:
        return {}
    db = Path(get_app_data_dir()) / "data.db"
    if not db.exists():
        return {}
    marks = ",".join("?" for _ in ids)
    try:
        conn = sqlite3.connect(f"file:{db}?mode=ro", uri=True, timeout=5.0)
        try:
            got = conn.execute(f"SELECT id, title FROM sessions WHERE id IN ({marks})",  # nosec B608 — placeholders only
                               sorted(ids)).fetchall()
        finally:
            conn.close()
    except (OSError, sqlite3.Error) as exc:
        logger.debug("swarm_out_plans: session titles unreadable (%s)", type(exc).__name__)
        return {}
    return {str(i): str(t) for i, t in got if t}


def _children_path(run_id: str) -> Optional[Path]:
    """A lead run's ``children.json`` in its run directory (``Projects/<project>/.artifacts/
    runs/<run>`` of the workspace, the engine's ``run_dir``: core/pipeline_human.load_engine),
    its project from core/swarm_run.lead (cached by the audit log's stat, so the change
    block before a message reads no audit log for it); None when the run cannot be read."""
    from core import swarm_run
    from core.pipeline_human import _workspace
    found = swarm_run.lead(run_id)
    if found is None:
        return None
    return Path(_workspace()) / "Projects" / found.project / ".artifacts" / "runs" / run_id / "children.json"


def _read_children(run_id: str) -> list[dict]:
    p = _children_path(run_id)
    if p is None:
        return []
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    items = data.get("children") if isinstance(data, dict) else None
    return [c for c in items or [] if isinstance(c, dict)]


def run_view(run_id: str, *, now: Any = None, log: Optional[list[dict]] = None,
             snapshot: Optional[dict] = None, records: bool = True) -> Optional[dict[str, Any]]:
    """A lead run's plan (``children.json``) as ``GET /plans?run=`` shows it, its children
    the dispatches that carry its packages (``parent_run``), every ``after`` edge kept
    whether a package went out or not. None when *run_id* is not a readable lead run.
    Reads files; call it off the event loop."""
    from core import swarm_out, swarm_run
    found = swarm_run.lead(run_id)
    if found is None:
        return None
    raw = _read_children(run_id)
    log = swarm_out._read_log() if log is None else log
    rows = [r for r in log if isinstance(r, dict) and r.get("parent_run") == run_id]
    snap = {str(r.get("dispatch_id")): r for r in ((swarm_out.snapshot() if snapshot is None else snapshot)
                                                   or {}).get("runs") or [] if isinstance(r, dict)}
    title = run_id
    try:
        from core.pipeline_human import load_engine
        engine = load_engine(run_id)
        title = (engine._run_title() if engine is not None else None) or run_id
    except Exception as exc:  # noqa: BLE001 — the plan is named by the run's id then
        logger.debug("swarm_out_plans: %s has no readable title (%s)", run_id, type(exc).__name__)
    base = {"kind": "run", "plan": run_id, "title": title, "owner": found.owner}
    if not raw:
        return {**base, "packages": [], "layers": [], "ready": [], "done": False,
                "longest": {"chain": [], "seconds": 0}, "notes": [], "text": ""}
    try:
        packages = dispatch_plan.validate(raw)
    except dispatch_plan.PlanError as exc:
        # a plan kept before the cycle check: shown flat, saying why
        packages = [{**c, "after": []} for c in raw if isinstance(c, dict) and c.get("wp")]
        base["error"] = str(exc)
    out = {**base, **_derived(packages, rows, facts_of(rows, snap, records=records), now), "notes": []}
    out["text"] = dispatch_plan.render_text(out)
    return out


# ── the change block's line ──────────────────────────────────────────────────

def digest_line(row: dict[str, Any], data: dict[str, Any], now: Any = None) -> Optional[tuple[str, str]]:
    """(the plan's key, its one line) for a run of the change block that belongs to a plan
    (``plan``) or a lead run's plan (``parent_run``), from the runs snapshot *data* and the
    plan's own file only; None when it belongs to none or the plan cannot be read."""
    rows = list(reversed([r for r in data.get("runs") or [] if isinstance(r, dict)]))    # oldest first
    snap = {str(r.get("dispatch_id")): r for r in rows}
    pid, run = row.get("plan"), row.get("parent_run")
    if valid_id(pid):
        doc = load(pid)
        if doc is None:
            return None
        packages = [c for c in doc.get("packages") or [] if isinstance(c, dict)]
        mine = _rows_of(pid, rows)
        title = doc.get("title")
        key = pid
    elif isinstance(run, str) and run:
        try:
            packages = dispatch_plan.validate(_read_children(run))
        except dispatch_plan.PlanError:
            return None
        mine = [r for r in rows if r.get("parent_run") == run]
        title, key = run, run
    else:
        return None
    try:
        v = dispatch_plan.derive(packages, mine, facts_of(mine, snap, records=False), now)
    except dispatch_plan.PlanError:
        return None
    return key, dispatch_plan.summary_line({**v, "title": title, "plan": key})


# ── who answers for a plan ───────────────────────────────────────────────────

def is_open(doc: dict[str, Any], log: Optional[list[dict]] = None) -> bool:
    """The plan still has work its owner answers for: it is not done (a package neither
    accepted nor dropped: core/dispatch_plan.derive), or it is not finished and a package
    is dropped (``plan dispatch --again`` may still send that one). From the settle
    records; the runs snapshot when it has them."""
    from core import swarm_out
    v = view(doc, swarm_out._read_log() if log is None else log, swarm_out.snapshot())
    return not v["done"] or (not doc.get("finished_at") and any(i.get("dropped") for i in v["packages"]))


def hand_over(from_session: str, to_session: str, person: str, log: Optional[list[dict]] = None, *,
              by: str, only: Optional[str] = None) -> list[str]:
    """Every open plan *from_session* answers for, of *person*, answers to *to_session*
    from now on (its dispatches are handed over on their own: core/swarm_out_actor).
    *only*: that one plan, open or not (a run of it moves, and whoever answers for the run
    sends the plan's next packages or finishes it). *by*: who moves it, kept in its owner
    entry. Returns the plan ids moved."""
    from core import swarm_out, swarm_run
    moved = []
    docs = [d for d in owned_by(from_session) if only is None or d["plan"] == only]
    log = swarm_out._read_log() if log is None and docs and only is None else log
    for doc in docs:
        if str(doc.get("person") or "") != person or (only is None and not is_open(doc, log)):
            continue
        try:
            swarm_run.set_owner(str(doc["plan"]), to_session, from_session, by, _now())
        except swarm_run.OwnerChanged:
            continue                          # another session took it meanwhile
        moved.append(str(doc["plan"]))
    return moved


def adopt_plan(row: dict[str, Any], session: str) -> Optional[str]:
    """A session adopted *row*'s run: when the run belongs to a plan whose owner session no
    longer exists (and is the same person's), or that SwarmAI moved away from *session*
    itself (core/swarm_run ``handed_over``), the plan answers to *session* too; when its
    owner still exists otherwise, only the run moved. Returns the plan id moved, or None."""
    from core import attention_authority, swarm_out_actor, swarm_run
    pid = row.get("plan") if isinstance(row, dict) else None
    if not valid_id(pid):
        return None
    doc = load(pid)
    if doc is None:
        return None
    cur = owner(doc)
    back = (swarm_run.handed_over(pid) or {}).get("from") == session
    if cur == session or (cur and not back and attention_authority.session_confirmed(cur)):
        return None
    if str(doc.get("person") or "") != swarm_out_actor.run_person(row):
        return None
    try:
        swarm_run.set_owner(pid, session, cur, "agent", _now())
    except swarm_run.OwnerChanged:
        return None
    return pid
