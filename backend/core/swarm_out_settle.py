"""Accepting and settling a dispatched task, Host side (design
docs/design/2026-10-31-swarm-out-run-review.md §1, §3; the settle rules from
docs/design/2026-10-30-dispatch-center.md §6).

A task that went out under a Project Agent is followed to its end here, from what the
Host already keeps (the dispatch row, the run's result, the code it brought back, its
lessons) plus one small record per dispatch, ``state/swarm-out/settle/<dispatch>.json``,
that holds what was decided, by the person or by the agent that dispatched the run
(core/swarm_out_actor; ``commands`` keeps each of that agent's commands with its reason):

- ``verdict``: ``pass``, for a task whose deliverable is an answer or a document,
  bound to the result it judged (``ended_at``): a new turn on the Hive voids it. A task
  that delivers commits has no verdict of its own: landing them is the pass, "landed by
  hand" (``manual_landed_at``) too: the person's word, or the dispatching agent's checked
  record of its own hand landing (``set_landed_by_hand``: ``manual_landed_by`` agent and
  the commits in ``manual_landed``); when the dispatching agent landed them with
  return-land, its own judgment (its ``accept`` after the landing) completes the pass. Not good enough is not
  a verdict: the run is re-run with a correction (a new turn) or discarded.
- ``ask_person``: the dispatching agent handed its landed result to the person
  (core/swarm_out_record; design 2026-11-02-hive-run-decision-record): while it is
  open, or while the revert the person asked for is not done, the run does not settle;
  a verified revert settles it as ``reverted``.
- ``abandoned_at`` (+ ``discard_note``): the person discarded the task.
- ``settled``: when the conditions held, or it expired (``annotate``), and whether the
  Hive's workspace was released (``released``: True / False while the Hive could not be
  told, with ``tries`` and ``next_try_at`` for the backoff / None: no Hive to tell).

``derive(row, kept)`` gives the run's ``stage`` (running, needs_answer, awaiting,
stopped, accepted, closed: with ``why`` discarded / reverted / expired / hive_gone; a task
that delivers commits whose result brought none back is ``stopped`` / ``nothing_to_land``,
never awaiting: nothing can be accepted, it is re-run, discarded, or recorded landed by
hand from an earlier round's bundle or from the patch files it returned) and
the ``actions`` the person can take in it
(at most one primary; "open session" while it can open; "discard" last), and whether it
settles:

- the verdict is decided (pass, discarded, or the Hive is gone);
- the code is handled (landed in every repository that brought commits back, landed by
  hand, or none came back; a task that returns an answer or a document has none to land);
- the files are here: every returned file the release would remove (under
  ``Outputs/<id>/``) is placed in the Brain, or its Hive said it is gone (a file listed,
  then moved or deleted before its turn ended: nothing of it is left to remove), or none
  can come any more (the round's result is lost), or the dispatching agent settled the run
  without them (``settle_without_files``, a recorded decision with its reason);
- the lessons are in: the Hive's run record is closed (or the run has none) and every
  lesson it brought is queued for this machine's CDF; or nothing more is pulled (the
  Hive is stopped or gone, or no new entry for the records backstop). No one takes or
  declines lessons (CDF design D13: they go to the CDF as they arrive);
- its session is known to be stopped: never while it runs, and never while its Hive does
  not answer (``state`` unknown), unless a person discarded it.

A stopped round whose result can no longer come (``result_lost``: an Elastic Workers round
past its lifetime whose store was read whole after it could write nothing more, with no
final result: core/swarm_out_results ``round_end``) is ``stopped`` / ``no_result``, its
lessons count as in (none can follow), and its ``/runs`` row and the dispatching agent's
run summary (core/swarm_out_follow) carry a ``note`` saying what came back (``lost_note``;
the desktop panel shows the stage and the ``no_result`` why text, not the note): the
dispatching agent may discard it (core/swarm_out_actor), as nothing can arrive any more.

A round whose machine fell silent (no heartbeat, nothing written) reads as stopped, but
nothing proves it is gone: its store may only refuse its writes for a while. Once its store
was read whole for INTERRUPTED_AFTER_S and still brought no final result
(``machine_silent``), the run is ``stopped`` / ``no_result`` too, with its own ``note``
(``silent_note``): its agent is woken and may re-run or discard it. This is no record: no
``end`` is written, and a round that shows itself again (or its result) puts the run back
where it stands.

Settling tells the Hive to remove the task's workspace (``Hive/work/<id>/`` and
``Outputs/<id>/``), so code and files must have left it first: for a task that delivers
commits, commits the Hive could not seal into a bundle (``unsealed``) and a repository
not yet landed hold it back; for any task, a file not placed here does. A task that
returns an answer or a document is judged on it: commits its repositories hold at the end
are shown on its card but never land here and hold nothing back (its code is ``none``). Only discarding overrides that (the panel says what it
removes). No model decides anything here (P5): the verdict is given by the person or the
dispatching agent through the routes, the rest is counted.

- ``end``: how the run's session ended (``end_of``: its own final result, or proof that no
  result will come), written once by the first look that shows it; a later machine state
  (a Hive stopped now, a carrier past its lifetime) never changes it, and ``state_reason``
  stays the machine's state of the moment. A re-run's turn gets its own end.
- ``annotate(rows)``         — each row's stage, actions, settle and end; settles and
  expires what is due.
- ``set_verdict`` / ``set_manual_landed`` / ``set_landed_by_hand`` / ``discard`` / ``settle_without_files`` — the person's or the dispatching
  agent's actions (routes in routers/swarm_out; what an agent may not do with them is
  core/swarm_out_actor's).
- ``code_waiting`` — whether a dispatch's returned code still waits to land (core/ship_sets).
- ``release_due`` — tell the Hives (``annotate`` hands each row out once per try, with backoff).

Every write is a read-modify-write of one record under that dispatch's lock
(``_update``): the runs are refreshed by the background loop and by the panel at once.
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
from typing import Any, Callable, Optional

logger = logging.getLogger(__name__)

#: a result fetch that failed for good (core/swarm_out_results fetch_error)
NO_RESULT_ERRORS = ("no session", "session_gone")
VERDICTS = ("pass",)
MAX_NOTE_CHARS = 2000
#: the person is reminded this many days before the Host's records of a run are swept
#: (hive_records.RETENTION_DAYS after their last change)
REMIND_DAYS = 3
#: a Hive that could not be told is told again after 30 s, doubling, at most an hour
RETRY_FIRST_S = 30
RETRY_MAX_S = 3600


class SettleError(ValueError):
    """The action cannot be taken; the message is safe to show."""


def _now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def _path(dispatch_id: str) -> Path:
    from core import swarm_out, swarm_out_results
    if not swarm_out_results.DISPATCH_ID_RE.fullmatch(dispatch_id or ""):
        raise SettleError("not a dispatch id")
    return swarm_out._state_dir() / "settle" / f"{dispatch_id}.json"


def load(dispatch_id: str) -> dict[str, Any]:
    try:
        d = json.loads(_path(dispatch_id).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return d if isinstance(d, dict) else {}


def look(dispatch_id: str) -> dict[str, Any]:
    """``load`` to look at only: a settled run's record is kept while its file is unchanged
    (core/record_cache), so every refresh does not parse it again. Shared: never change it;
    a change goes through ``_update``, which reads the file."""
    from core import record_cache
    return record_cache.read(_path(dispatch_id), lambda: load(dispatch_id), is_settled)


def is_settled(rec: dict) -> bool:
    return isinstance(rec.get("settled"), dict)


_LOCKS: dict[str, threading.Lock] = {}
_LOCKS_GUARD = threading.Lock()


def _lock(dispatch_id: str) -> threading.Lock:
    with _LOCKS_GUARD:
        return _LOCKS.setdefault(dispatch_id, threading.Lock())


def _update(dispatch_id: str, change: Callable[[dict[str, Any]], Optional[bool]]) -> dict[str, Any]:
    """Load the record, apply ``change`` (it may raise SettleError; returning False
    writes nothing) and write it back, all under the dispatch's lock."""
    p = _path(dispatch_id)
    with _lock(dispatch_id):
        rec = load(dispatch_id)
        if change(rec) is False:
            return rec
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.parent / f".{p.name}.{secrets.token_hex(6)}.tmp"
        tmp.write_text(json.dumps(rec, indent=1), encoding="utf-8")
        os.replace(tmp, p)
        return rec


def _not_settled(rec: dict) -> None:
    if rec.get("settled"):
        raise SettleError("this task is settled")


# ── what the person decides ──────────────────────────────────────────────────

def _row(dispatch_id: str) -> dict[str, Any]:
    from core import swarm_out
    try:
        return swarm_out._log_row_of(dispatch_id)
    except swarm_out.SwarmOutError as e:
        raise SettleError(str(e)) from None


def set_verdict(dispatch_id: str, value: str, note: str, ended_at: Optional[str]) -> dict[str, Any]:
    """The person's verdict on an answer or a document, on the result that ended at
    ``ended_at`` (the one the card showed)."""
    row = _row(dispatch_id)
    if value not in VERDICTS:
        raise SettleError("the verdict is pass (not good enough: re-run with a correction, or discard)")
    from core import swarm_run
    if swarm_run.is_child(row):
        # a Swarm Run's child: accepting it is its lead run taking the result
        set_handled(dispatch_id, note, ended_at)
        return {"handled": True}
    if (row.get("project_agent") or {}).get("returns") == "commits":
        # landing them is the pass; after the dispatching agent landed them, its own
        # judgment (this accept, kept as the run's decision by the route) closes the
        # funnel (core/swarm_out_record.judgment_pending)
        from core import swarm_out_record
        rec = load(dispatch_id)
        if swarm_out_record.judgment_pending(rec) and \
                _code(row, _current_result(dispatch_id), rec) == "landed":
            _not_settled(rec)
            return {"judged": True}
        raise SettleError("a task that delivers commits is accepted by landing them")
    if not row.get("session_id"):
        raise SettleError("this task has no session, so no result to judge: discard it instead")
    if not isinstance(ended_at, str) or not ended_at:
        raise SettleError("say which result the verdict is on (its ended_at)")
    current = _current_result(dispatch_id)
    if not _final(current) or current.get("ended_at") != ended_at:
        # a panel or a CLI read before the run moved on (a re-run, a new turn): a
        # verdict on an old result would hold every command back (closed_state)
        raise SettleError("the run's result changed since it was shown: reload it and judge the "
                          "result there is now")

    def change(rec):
        _not_settled(rec)
        rec["verdict"] = {"value": value, "note": " ".join((note or "").split())[:MAX_NOTE_CHARS],
                          "ended_at": ended_at, "at": _now()}
    return _update(dispatch_id, change)


def _current_result(dispatch_id: str) -> dict[str, Any]:
    """The run's kept result now (core/swarm_out_results), or {}."""
    from core import swarm_out_results
    res = (swarm_out_results.load(dispatch_id) or {}).get("result")
    return res if isinstance(res, dict) else {}


def mark_code_landed(dispatch_id: str) -> bool:
    """A repository's commits landed on this machine (core/hive_return.land). Once every
    repository that brought commits back is landed or rejected (``_code``), the run is
    accepted from now on (``closed_state``), so no re-run or session write can add
    commits a release would then remove unlanded. While one still waits, nothing is
    written: re-run and discard stay open for it. True when the run is now accepted."""
    try:
        row = _row(dispatch_id)
    except SettleError:
        return False
    if _code(row, _current_result(dispatch_id), load(dispatch_id)) != "landed":
        return False

    def change(rec):
        if rec.get("code_landed_at"):
            return False
        rec["code_landed_at"] = _now()
    _update(dispatch_id, change)
    return True


def correctable_landing(rec: dict) -> bool:
    """A run whose landing (``return-land``) the dispatching agent has not judged yet and that
    has not settled: its Hive still keeps the session and the workspace, so a landing that
    turned out wrong (CI went red on it) goes back to its worker with a correction
    (core/swarm_out ``rerun``) instead of being fixed in the session that landed it. Never
    one landed by hand, discarded, handled, or with a question open to the person."""
    from core import swarm_out_record
    return bool(rec.get("code_landed_at")) and not any(
        rec.get(k) for k in ("settled", "manual_landed_at", "abandoned_at", "handled_at")) \
        and swarm_out_record.ask(rec) is None and swarm_out_record.judgment_pending(rec)


def reopen_landing(dispatch_id: str) -> None:
    """A correction was sent into a run after its landing (``correctable_landing``): it is no
    longer accepted, so what the new turn brings back is taken back and landed like any
    result; with nothing new the landing stands and still waits for its judgment
    (``_code``)."""
    def change(rec):
        if not rec.get("code_landed_at"):
            return False
        del rec["code_landed_at"]
    _update(dispatch_id, change)


def code_waiting(dispatch_id: str) -> bool:
    """Whether the dispatch's returned code still waits to be landed in some repository
    (``_code`` is ``waiting`` or ``unsealed``): core/ship_sets keeps a set of its landings
    from being delivered while more of it is still to land. False for a dispatch this
    machine has no record of (a Hive, a dispatch gone) and once its code is landed,
    rejected or landed by hand."""
    try:
        row = _row(dispatch_id)
        return _code(row, _current_result(dispatch_id), load(dispatch_id)) in ("waiting", "unsealed")
    except SettleError:
        return False


def _brought_commits(dispatch_id: str) -> bool:
    from core import swarm_out_results
    res = (swarm_out_results.load(dispatch_id) or {}).get("result") or {}
    return any(isinstance(r, dict) and ((r.get("commits_total") or 0) > 0 or isinstance(r.get("bundle"), dict))
               for r in ((res.get("work") or {}).get("repos") or []))


def set_manual_landed(dispatch_id: str) -> dict[str, Any]:
    """The person landed the commits by hand (they did not merge as they were)."""
    row = _row(dispatch_id)
    returns = (row.get("project_agent") or {}).get("returns")
    if returns not in (None, "commits") or (returns is None and not _brought_commits(dispatch_id)):
        raise SettleError("this task delivers no commits")

    def change(rec):
        _not_settled(rec)
        rec["manual_landed_at"] = _now()
    return _update(dispatch_id, change)


def set_landed_by_hand(dispatch_id: str, commits: list[str], dropped: list[str], why: str,
                       session: Optional[str], round: Optional[int] = None,
                       reviewed: Optional[list[str]] = None,
                       patches: Optional[list[str]] = None) -> dict[str, Any]:
    """The dispatching agent landed the run's commits by hand (``return-land`` answered a
    conflict, or its take-back is ``taken_back``: the base the Hive built on was rewritten
    here and the commits do not build on the branch): checked from git here before
    anything is written. Every repository that brought commits back is prepared or taken
    back here (``return-prepare``: its state is what the check reads) or already landed, either of the commits the run's current result names
    (core/hive_return ``of_result``: an earlier turn's take-back would settle the run with
    a later turn's commits never reviewed or landed); the named commits pass
    ``hive_return.verify_hand_landing`` for each one still waiting. Then, in one update,
    ``manual_landed_at``, ``manual_landed_by: "agent"`` and ``manual_landed`` (the commits,
    dropped paths and reviewed person-only files per repository, the why, the session) and
    one ``land`` entry of kind ``by_hand`` in the decision record, listing the reviewed files: the run is landed by hand and passes, like
    the person's ``set_manual_landed``, with no judgment after it (the agent landed and
    tested it itself); a return-land of another repository of the run still waits for
    the agent's accept (core/swarm_out_record.judgment_pending).

    A run whose current result brought no commits back (an Elastic Workers round that
    found nothing to do, or whose result never came, after an earlier round sealed its
    commits here) is checked against what its rounds left on this host instead: for each
    declared repository, the newest bundle the run's records keep across its rounds (or
    of the round *round* names), taken into ``refs/hive`` (core/hive_return
    ``take_kept_bundle``, prepare's checks), with the run's own start as the base
    (``hive_return.run_start``); each repository entry then names its ``round``. *round*
    is refused while the current result has commits of its own: those are what land. A
    record refused after that take leaves the run's ``refs/hive`` ref at the bundle's tip,
    where a re-run starts from too (``import_newest``); nothing else is written. A run whose
    rounds brought no commits back at all, because it delivered its change as patch files in
    its Outputs that this host applied (``git am``), is checked against those: *patches* names
    them (``_outputs_states``: each a file the run returned and that is placed here, given as
    the path it came back as or its place here, ``<url>::<path>`` when the run declared
    several repositories), applied in order to the run's start (``hive_return.outputs_tip``),
    and each repository entry then lists its ``patches``; refused with *round*, and while the
    current result has commits of its own. A run that
    returned person-only paths (core/hive_return ``PERSON_ONLY``: CI pipelines, git hooks and
    filters, coding-agent configuration) is recorded only when *reviewed* names exactly those
    files, every one the run returned whether ``dropped`` or not, as the agent's
    ``return-land`` checks them; otherwise it is refused with nothing written. Which agent may
    (the session that answers for the run, never on a Swarm Run's child) is the route's
    (core/swarm_out_actor)."""
    from core import hive_bundle, hive_return, swarm_out_record
    row = _row(dispatch_id)
    returns = (row.get("project_agent") or {}).get("returns")
    if returns not in (None, "commits"):
        raise SettleError("this task delivers no commits")
    why = " ".join((why or "").split())[:MAX_NOTE_CHARS]
    if not why:
        raise SettleError("say how you landed them (--why)")
    # the repository as this host declared it, never the Hive's own report of it
    declared = {r.get("dir"): r.get("url") for r in row.get("repos") or [] if isinstance(r, dict)}
    waiting, brought = [], 0
    for r in ((_current_result(dispatch_id).get("work") or {}).get("repos") or []):
        if not isinstance(r, dict):
            continue
        name = declared.get(r.get("dir")) or str(r.get("dir") or "a repository")
        if not _sealed(r):
            if only_on_the_hive(r):
                raise SettleError(f"the commits of {name} were never sealed into a bundle: they are only on "
                                  "the Hive, not prepared here")
            continue
        brought += 1
        try:
            state = hive_return.load(dispatch_id, hive_bundle.key(r["dir"])) or {}
        except hive_return.ReturnError:
            state = {}
        current = hive_return.of_result(state, r.get("head"))
        if state.get("status") in ("landed", "rejected") and current:
            continue                       # handled already (return-land)
        if state.get("status") in ("prepared", "taken_back", "landed", "rejected") and not current:
            raise SettleError(f"the commits of {name} taken back here are an earlier turn's, not the ones the "
                              f"run's result names now: `swarm_out return-prepare {dispatch_id} --url {name}` "
                              "again, then land them")
        # taken_back: the base was rewritten here; the hand landing is what lands it
        if state.get("status") not in ("prepared", "taken_back") \
                or not all(state.get(k) for k in ("repo", "branch", "base", "tip")):
            raise SettleError(f"the commits of {name} were not prepared on this machine: "
                              f"`swarm_out return-prepare {dispatch_id} --url {name}` first")
        waiting.append(state)
    patches = [str(x) for x in patches or [] if str(x or "").strip()]
    if brought and (round is not None or patches):
        raise SettleError("the run's current result names commits of its own: land those (return-prepare, "
                          "return-land), or record their hand landing without --round or --patch")
    if patches and round is not None:
        raise SettleError("--patch and --round name two different sources of the run's change: give one")
    if not brought:
        waiting = (_outputs_states(dispatch_id, row, patches) if patches
                   else _kept_round_states(dispatch_id, row, round))
    if not waiting:
        raise SettleError("every repository of this run is landed already")
    try:
        landed = hive_return.verify_hand_landing(waiting, commits, dropped, reviewed)
    except hive_return.ReturnError as e:
        raise SettleError(str(e)) from None
    rounds = {x.get("key"): x["round"] for x in waiting if isinstance(x.get("round"), int)}
    applied = {x.get("key"): x["patches"] for x in waiting if x.get("patches")}
    if applied:
        _person_only_beyond([x for x in waiting if x.get("key") in applied], landed)
    for x in landed:
        if x.get("key") in rounds:
            x["round"] = rounds[x["key"]]          # the round whose kept bundle it landed
        if x.get("key") in applied:
            x["patches"] = applied[x["key"]]       # the returned patch files it landed
    shas = [c for x in landed for c in x["commits"]]
    several = len(landed) > 1
    checked = [f"{x['url']}::{r}" if several else r for x in landed for r in x.get("reviewed") or []]
    e = swarm_out_record.entry("agent", "land", why, session, "landed_by_hand",
                               {"commits": shas, "kind": "by_hand", "reviewed": checked},
                               swarm_out_record.observed(dispatch_id))

    def change(rec):
        _not_settled(rec)
        if rec.get("manual_landed_at"):
            raise SettleError("this run is already recorded as landed by hand")
        if rec.get("abandoned_at"):
            raise SettleError("this run is discarded")
        rec["manual_landed_at"] = e["at"]
        rec["manual_landed_by"] = "agent"
        rec["manual_landed"] = {"repos": landed, "why": why, "session": session}
        cmds = rec.get("commands") if isinstance(rec.get("commands"), list) else []
        cmds.append(e)
        rec["commands"] = cmds
    _update(dispatch_id, change)
    return {"landed_by_hand": True, "repos": landed}


def _kept_round_states(dispatch_id: str, row: dict, round: Optional[int]) -> list[dict]:
    """The take-back of each declared repository from what the run's rounds left here
    (``set_landed_by_hand`` for a run whose current result brought no commits back): its
    newest kept bundle across the rounds, or of *round*, in ``refs/hive``
    (core/hive_return ``take_kept_bundle``), as ``verify_hand_landing`` reads a prepared
    state (``url, key, repo, branch, base, tip``, and the ``round``). Raises SettleError
    when a check refuses a bundle, the run's start cannot be found, or no round left one."""
    from core import hive_return
    out = []
    for d in row.get("repos") or []:
        if not isinstance(d, dict) or not isinstance(d.get("url"), str):
            continue
        name = d.get("name") or d["url"]
        try:
            got = hive_return.take_kept_bundle(dispatch_id, row, d, round, rewritten_ok=True)
        except hive_return.ReturnError as e:
            raise SettleError(f"the commits of {name} its rounds left here could not be taken back: {e}") from None
        if got is None:
            continue
        base = hive_return.run_start(Path(got["repo"]), d.get("sha"), got["tip"], got["branch"])
        if not base:
            raise SettleError(f"where the run started in {name} cannot be found in this machine's checkout")
        out.append({"url": d["url"], "key": got["key"], "repo": got["repo"], "branch": got["branch"],
                    "base": base, "tip": got["tip"], "round": got["round"]})
    if not out:
        which = f"round {round}" if round is not None else "any of its rounds"
        raise SettleError(f"this run brought no commits back in {which}: there is nothing landed by hand to record"
                          + ("" if round is not None else _patches_hint(dispatch_id, row)))
    return out


#: what a returned file must end with to be offered as a patch in a refusal's hint
_PATCH_SUFFIXES = (".patch", ".diff", ".mbox")


def _patches_hint(dispatch_id: str, row: Optional[dict] = None) -> str:
    """The refusal's way on when the run returned patch files: name them with --patch."""
    import shlex
    from core import hive_files
    names = sorted({str(x.get("path")) for x in hive_files.placed(dispatch_id)
                    if x.get("local") and str(x.get("path") or "").endswith(_PATCH_SUFFIXES)})
    if not names:
        return ""
    several = len([d for d in (row or {}).get("repos") or [] if isinstance(d, dict)]) > 1
    return ("; if you landed the patch files it returned, name each with --patch in the order you "
            "applied them" + (", as <url>::<path> (the run declared several repositories)" if several else "")
            + "; it returned: " + " ".join(shlex.quote(n) for n in names[:10]))


def _person_only_beyond(states: list[dict], landed: list[dict]) -> None:
    """Raise SettleError when a commit named for a run's returned patches changes a
    person-only path (core/hive_return ``person_only``) that the patches, applied to the
    run's start (``base..tip``), do not: on this path the agent applied the files itself,
    and a reading of them that differs from its own (``patch -p0`` lands a prefix-less
    path where ``git apply`` strips its first part) must not put a person-only change on
    the branch outside the check. Read-only."""
    from core import hive_return
    by_key = {x.get("key"): x for x in states}
    for x in landed:
        st = by_key.get(x.get("key"))
        if st is None:
            continue
        repo = Path(st["repo"])
        try:
            theirs = set(hive_return.person_only(sorted(hive_return._changed(repo, st["base"], st["tip"]))))
            for c in x.get("commits") or []:
                parents = hive_return._out(repo, "rev-parse", f"{c}^@").split()
                mine = set().union(*(hive_return._changed(repo, par, c) for par in parents))
                extra = sorted(set(hive_return.person_only(sorted(mine))) - theirs)
                if extra:
                    raise SettleError(f"{c[:12]} changes person-only {', '.join(extra[:5])}, which the run's "
                                      "patches do not change: land only the run's change in the commits you "
                                      "name (a person-only file of yours is your own commit, not the run's)")
        except hive_return.ReturnError as e:
            raise SettleError(f"the commits named in {x.get('url')} could not be read: {e}") from None


def _same_bytes(local: Path, sha256: Any) -> bool:
    """Whether the file at *local* still holds the bytes the run returned (*sha256*, from
    its record entry)."""
    import hashlib
    if not isinstance(sha256, str) or not sha256:
        return False
    h = hashlib.sha256()
    with open(local, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest() == sha256


def _outputs_states(dispatch_id: str, row: dict, patches: list[str]) -> list[dict]:
    """The state ``verify_hand_landing`` reads for a run that delivered its change as patch
    files (``set_landed_by_hand`` with *patches*): per declared repository named, its
    Brain checkout and branch (core/hive_return ``_checkout``, ``_target_branch``), the
    run's start (the row's ``sha``) as the base, and as the tip the start with the
    patches applied in the order named (``hive_return.outputs_tip``, kept at
    ``refs/hive/<dispatch>/<key>-outputs``). Each patch is a file the run returned and that
    is placed here (core/hive_files.placed), named by the path it came back as or its place
    here; ``<url>::<path>`` when the run declared several repositories. Every patch file
    the run returned is read as the bytes it returned (the sha256 its record entry carried,
    core/hive_files.returned): a copy changed here is refused, so what is checked is what
    the run sent. The run's change is every patch file it returned (``*.patch``, ``*.diff``,
    ``*.mbox``): each is named, or the record is refused, so the person-only files of all of
    them are in the check, each named reviewed whether landed or dropped, as on the bundle
    path (the returned set is the run's, never the agent's choice; one that does not apply
    to the start refuses). What else the run returned is a document, not a change: copying
    from one is no landing this checks, as on the bundle path. The commits named for them
    may change no person-only path the patches do not (``_person_only_beyond``: a patch
    applied another way, ``patch -p0`` say, lands what this reading of it did not see). A
    refusal after a tip is built leaves its ``-outputs`` ref (read by nothing until a check
    passes). Raises SettleError naming what does not hold."""
    from core import hive_bundle, hive_files, hive_return
    from core.project_registry import get_swarmws
    declared = [d for d in row.get("repos") or [] if isinstance(d, dict) and isinstance(d.get("url"), str)]
    if not declared:
        raise SettleError("this run declared no repository to land its patches in")
    agent = row.get("project_agent") if isinstance(row.get("project_agent"), dict) else {}
    if not isinstance(agent.get("brain"), str):
        raise SettleError("the run names no Brain whose checkout its patches landed in")
    ws = Path(get_swarmws()).resolve()
    placed = [x for x in hive_files.returned(dispatch_id) if isinstance(x, dict) and x.get("local")]
    per: dict[str, list[tuple[str, Path]]] = {}
    named: set[str] = set()
    for name in patches:
        url, rel = (name.split("::", 1) if "::" in name else (None, name))
        if url is None:
            if len(declared) > 1:
                raise SettleError(f"the run declared several repositories: name the patch as <url>::{rel}")
            url = declared[0]["url"]
        if not any(d["url"] == url for d in declared):
            raise SettleError(f"the run declared no repository {url}")
        hit = next((x for x in placed if rel in (x.get("path"), x.get("local"))
                    or os.path.realpath(rel) == os.path.realpath(ws / str(x.get("local")))), None)
        if hit is None:
            raise SettleError(f"{rel} is not a file this run returned that is placed here"
                              + _patches_hint(dispatch_id, row))
        local = ws / str(hit["local"])
        if local.is_symlink() or not local.is_file():
            raise SettleError(f"{rel} is not a regular file here")
        if not _same_bytes(local, hit.get("sha256")):
            raise SettleError(f"{rel} changed here since it came back: its bytes are not the ones the run returned")
        named.add(str(hit["local"]))
        per.setdefault(url, []).append((str(hit.get("path") or rel), local))
    left = sorted(str(x.get("path")) for x in placed
                  if str(x["local"]) not in named and str(x.get("path") or "").endswith(_PATCH_SUFFIXES))
    if left:
        raise SettleError("the run's change is every patch file it returned, and these are not named: "
                          + ", ".join(left[:10]) + (f" (+{len(left) - 10} more)" if len(left) > 10 else "")
                          + ": name each with --patch in the order you applied them; a part you did not land "
                          "goes in --dropped (a person-only file also in --reviewed)")
    out = []
    for d in declared:
        if d["url"] not in per:
            continue
        name = d.get("name") or d["url"]
        k = hive_bundle.key(str(d.get("dir") or d["url"]))
        try:
            repo = hive_return._checkout(agent["brain"], d["url"])
            branch = hive_return._target_branch(repo, d.get("ref"))
            start = str(d.get("sha") or "")
            p = hive_return._git(repo, "rev-parse", "--verify", "--quiet", f"{start}^{{commit}}") if start else None
            base = p.stdout.decode().strip() if p is not None and p.returncode == 0 else ""
            if not base:
                raise SettleError(f"where the run started in {name} ({start[:12] or 'not recorded'}) is not a "
                                  "commit in this machine's checkout")
            tip = hive_return.outputs_tip(repo, base, [x[1] for x in per[d["url"]]],
                                          f"refs/hive/{dispatch_id}/{k}-outputs")
        except hive_return.ReturnError as e:
            raise SettleError(f"the patches of {name}: {e}") from None
        out.append({"url": d["url"], "key": k, "repo": str(repo), "branch": branch, "base": base, "tip": tip,
                    "patches": [x[0] for x in per[d["url"]]]})
    return out


def discard(dispatch_id: str, note: str = "") -> dict[str, Any]:
    """The person does not want the run: it is decided ("abandoned") and nothing else
    holds it back, so the next look settles it and tells its Hive to remove the
    workspace. ``note``: why, if they said (kept for the repeat-correction count)."""
    _row(dispatch_id)

    def change(rec):
        _not_settled(rec)
        if rec.get("abandoned_at"):
            raise SettleError("this run is already discarded")
        rec["abandoned_at"] = _now()
        clean = " ".join((note or "").split())[:MAX_NOTE_CHARS]
        if clean:
            rec["discard_note"] = clean
    return _update(dispatch_id, change)


def set_handled(dispatch_id: str, note: str, ended_at: Optional[str], *, by: str = "lead") -> dict[str, Any]:
    """A Swarm Run's child is handled by its lead run (design 2026-10-31-swarm-run §5.7):
    ``by="lead"``, the lead run took the result that ended at ``ended_at`` (its commits
    must be on this host first, in ``refs/hive``: nothing is lost when the workspace
    goes); ``by="run_end"``, the lead run ended and the child goes with it (the Conductor,
    core/swarm_run_conductor). Either way the child is accepted from now on: no re-run,
    no session write, and it settles once it has stopped and its lessons are in."""
    from core import swarm_out_actor, swarm_run
    row = _row(dispatch_id)
    if not swarm_run.is_child(row):
        raise SettleError("only a Swarm Run's child is handled by its lead run")
    if by == "lead":
        current = _current_result(dispatch_id)
        if not isinstance(ended_at, str) or not ended_at or not _final(current) \
                or current.get("ended_at") != ended_at:
            raise SettleError("the run's result changed since it was shown: reload it and take the "
                              "result there is now")
        if _brought_commits(dispatch_id) and not swarm_out_actor.commits_here(dispatch_id, current):
            raise SettleError("its commits are only on the Hive: take them back first "
                              "(`pipeline-v1 child merge`, or `swarm_out return-prepare`)")

    def change(rec):
        if rec.get("handled_at") or rec.get("abandoned_at") or rec.get("settled"):
            return False
        rec["handled_at"] = _now()
        rec["handled"] = {"by": by, "ended_at": ended_at,
                          "note": " ".join((note or "").split())[:MAX_NOTE_CHARS]}
    return _update(dispatch_id, change)


# ── what follows from the records ────────────────────────────────────────────

def _sealed(repo: dict) -> bool:
    """A result's repository came back as a bundle this host can take back."""
    b = repo.get("bundle")
    # the panel's result says ``available``; the kept one has the bundle's sha256
    return isinstance(b, dict) and bool(b.get("available") or b.get("sha256")) and isinstance(repo.get("dir"), str)


def only_on_the_hive(repo: dict) -> bool:
    """It has commits that did not come back: settling or discarding the run removes them."""
    return (repo.get("commits_total") or 0) > 0 and not _sealed(repo)


def _code(row: dict, res: dict, rec: dict) -> str:
    """``none`` (no commits came back), ``landed`` (every repository that brought commits
    back is landed or rejected, one at least landed; or landed by hand), ``rejected``
    (all rejected), ``unsealed`` (a repository has commits the Hive did not seal into a
    bundle: they exist only in its workspace) or ``waiting``. A repository's take-back
    counts only when it is of the commits *res* names for it (core/hive_return
    ``of_result``): an earlier turn's landing leaves a later turn's commits waiting, and a
    later turn that brought none leaves the landing standing.
    For a task that returns an answer or a document, ``derive`` reads ``unsealed`` and
    ``waiting`` as ``none``: its commits never land here."""
    from core import hive_bundle, hive_return
    if rec.get("manual_landed_at"):
        return "landed"
    states = []
    for r in ((res.get("work") or {}).get("repos") or []):
        if not isinstance(r, dict):
            continue
        if _sealed(r):
            try:
                st = hive_return.load(row["dispatch_id"], hive_bundle.key(r["dir"])) or {}
            except hive_return.ReturnError:
                st = {}
            states.append(st.get("status") if hive_return.of_result(st, r.get("head")) else None)
        elif only_on_the_hive(r):
            states.append("unsealed")
        elif isinstance(r.get("dir"), str) and not r.get("error"):
            # a turn after the landing that brought nothing new: what landed stays landed
            try:
                st = hive_return.load(row["dispatch_id"], hive_bundle.key(r["dir"])) or {}
            except hive_return.ReturnError:
                st = {}
            if st.get("landed_tip") and st.get("status") in ("landed", "prepared"):
                states.append("landed")
    if not states:
        return "none"
    if "unsealed" in states:
        return "unsealed"
    if all(s == "rejected" for s in states):
        return "rejected"
    if all(s in ("landed", "rejected") for s in states):
        return "landed"
    return "waiting"


def _final(res: Optional[dict]) -> bool:
    from core.swarm_out_results import ENDED
    return isinstance(res, dict) and res.get("ended") in ENDED and res.get("provisional") is not True


#: reasons a listed file was not sealed after which waiting brings nothing back: ``gone``
#: (nothing of it is left) and ``hive`` (under the Hive's own ``Hive/`` area, never returned)
from core.hive_files import HOLDS_NOTHING as _NEVER_BACK  # noqa: E402 — one set, both sides


def _skipped(rec: dict, ended_at: Optional[str]) -> frozenset:
    """The listed file paths the agent settled the run without (``settle_without_files``),
    for the result that ended at *ended_at* only: they count as never coming back. A newer
    result (a new turn) is judged afresh."""
    got = rec.get("files_skipped") if isinstance(rec.get("files_skipped"), dict) else {}
    if not ended_at or got.get("ended_at") != ended_at:
        return frozenset()
    return frozenset(x for x in got.get("paths") or [] if isinstance(x, str) and x)


def _files_here(dispatch_id: str, kept_result: dict, skipped: frozenset = frozenset()) -> bool:
    """Every returned file the release would remove is here (``_files_missing``)."""
    return not _files_missing(dispatch_id, kept_result, skipped)


def _files_missing(dispatch_id: str, kept_result: dict, skipped: frozenset = frozenset()) -> list[str]:
    """The listed paths of the returned files that hold the run back (empty: every file
    the release would remove is here). A file listed under
    ``Outputs/<id>/`` (core/hive_workspace.outputs_rel; the release also removes
    ``Hive/work/<id>/``, and a path there with ``Outputs/<id>/`` in it is in scope too) is
    placed in the Brain, as core/hive_files.placed records it, unless its Hive's newest word
    is that it did not seal it for a reason that a later turn could change (a newer copy
    that may exist only there: it holds even when an older copy is placed). Two reasons
    hold nothing (``_NEVER_BACK``): ``gone`` (core/hive_files.not_sealed: it no longer
    existed when its turn ended, so the release removes nothing of it) and ``hive`` (it lies
    under the Hive's own ``Hive/`` area, which never comes back: no later pull can bring it,
    so holding would only keep the run open until its records expire; measured: a pipeline
    run wrote its scratch files into ``Hive/work/<id>/Outputs/<id>/`` and could be neither
    settled nor discarded). A file not placed and not reported holds. A file elsewhere on
    the Hive is not touched by the release, so it holds nothing back. A file the Hive named
not sealed under ``Outputs/<id>/`` holds by that reason alone, also when the result's list
(capped) does not carry it. A path in *skipped*
    (the agent's recorded ``settle_without_files``) holds nothing: it counts as never
    coming. Read from the placement and record, never from the ``local`` the result
    summary carries: a summary written before that field existed never has it, though its
    files are placed."""
    from core import hive_files, hive_workspace
    rel = hive_workspace.outputs_rel(dispatch_id).strip("/") + "/"
    here: set = set()
    for p in hive_files.placed(dispatch_id):
        if isinstance(p, dict) and isinstance(p.get("local"), str) and p["local"]:
            here.update(x for x in (p.get("listed"), p.get("path")) if isinstance(x, str))
    words: Optional[dict] = None
    missing: list[str] = []
    for f in ((kept_result.get("work") or {}).get("files") or []):
        if not isinstance(f, dict):
            continue
        names = [x for x in (f.get("abs"), f.get("path")) if isinstance(x, str) and x]
        if not any(("/" + n.lstrip("/")).find("/" + rel) >= 0 for n in names):
            continue                                   # not in the release's scope
        if skipped & set(names):
            continue                                   # settled without it: never coming
        if words is None:                              # the Hive's newest word, by listed path
            words = hive_files.not_sealed(dispatch_id)
        said = {words[n] for n in names if n in words}
        if said and not said <= _NEVER_BACK:           # a copy that may exist only on the Hive
            missing.append(names[0])
            continue
        if said or here & set(names):                  # gone or never returnable, or placed
            continue
        missing.append(names[0])
    # a reason the Hive gave for a file under the release's scope that the result's list
    # does not carry (the list keeps the run's first MAX_DELIVERABLES files): it holds too
    if words is None:
        words = hive_files.not_sealed(dispatch_id)
    listed = {n for f in ((kept_result.get("work") or {}).get("files") or []) if isinstance(f, dict)
              for n in (f.get("abs"), f.get("path")) if isinstance(n, str)}
    for name, why in sorted(words.items()):
        # a placed copy does not count: not_sealed gives a reason only when it is newer
        if name in listed or name in skipped or why in _NEVER_BACK:
            continue
        if ("/" + name.lstrip("/")).find("/" + rel) >= 0:
            missing.append(name)
    return missing


#: listed paths one settle-without-files decision names in its record entry (all of them
#: are kept in ``files_skipped``)
SKIPPED_SHOWN = 20


def settle_without_files(dispatch_id: str, why: str, by: str = "agent", session: Optional[str] = None,
                         pulled: Optional[bool] = None, ended_at: Optional[str] = None) -> dict[str, Any]:
    """The dispatching agent (or the person) settles the run without the returned files
    that never came back: every file that holds it now (``_files_missing``) is kept in
    ``files_skipped`` and from then on counts as never coming, and the decision is one
    entry of the run's record with *why*, the paths and whether the pull tried just
    before reached its Hive (*pulled*). Only the files are released this way: a run
    whose files were its only blocker settles at the next look (its Hive removes the
    workspace and whatever of them is still there). Bound to the result that ended at
    *ended_at* (the one the caller judged; None: the current one): a newer result is
    refused, and the skip never covers a later result's files. ``{"skipped": [...]}``;
    an empty list when nothing holds any more (the pull brought them) writes nothing."""
    from core import swarm_out_record
    clean = " ".join(str(why or "").split())[:MAX_NOTE_CHARS]
    if not clean:
        raise SettleError("say why the run settles without its files")
    kept_res = _current_result(dispatch_id)
    now_at = kept_res.get("ended_at")
    if ended_at is not None and now_at != ended_at:
        raise SettleError("the run's result changed since it was judged: look at it again")
    out: dict[str, Any] = {"skipped": []}

    def change(rec):
        _not_settled(rec)
        missing = _files_missing(dispatch_id, kept_res, _skipped(rec, now_at))
        if not missing:
            return False
        out["skipped"] = missing
        rec["files_skipped"] = {"at": _now(), "by": by, "why": clean, "ended_at": now_at,
                                "paths": sorted(_skipped(rec, now_at) | set(missing))}
        rec.setdefault("commands", []).append(swarm_out_record.entry(
            by, "settle_without_files", clean, session, "settle_without_files",
            facts={"files": missing[:SKIPPED_SHOWN], "files_total": len(missing), "pulled": pulled}))
    _update(dispatch_id, change)
    return out


def closed_state(rec: dict, dispatch_id: Optional[str] = None) -> Optional[str]:
    """``closed`` (discarded, expired, its Hive gone), ``accepted`` (settled as passed,
    its commits landed here or by hand, or a pass verdict on the result there is now:
    files or lessons may still be coming), or None. One rule for everything that
    refuses a command or a write on a run: the Host proxy
    (core/swarm_out_remote.closed_for) and the person's commands (core/swarm_out). With
    *dispatch_id*, a pass verdict counts only on the run's current result (``derive``
    voids one a newer turn replaced); without it, any pass verdict counts."""
    settled = rec.get("settled") if isinstance(rec.get("settled"), dict) else None
    if rec.get("abandoned_at") or (settled and settled.get("outcome") in ("abandoned", "gone", "expired",
                                                                           "reverted")):
        return "closed"
    if settled or rec.get("manual_landed_at") or rec.get("code_landed_at") or rec.get("handled_at"):
        return "accepted"
    verdict = rec.get("verdict") if isinstance(rec.get("verdict"), dict) else None
    if verdict and verdict.get("value") == "pass" and (
            dispatch_id is None or verdict.get("ended_at") == _current_result(dispatch_id).get("ended_at")):
        return "accepted"
    return None


def cleared_screenshots(dispatch_id: str) -> list[str]:
    """The paths of the run's acceptance screenshots that were deleted after its change was
    accepted (core/hive_evidence). To look at only."""
    return look(dispatch_id).get("cleared_screenshots") or []


def mark_screenshot_cleared(dispatch_id: str, path: str) -> None:
    def change(rec):
        if not rec:                    # there is one, unreadable just now: never written over
            raise OSError("the settle record cannot be read")
        rec["cleared_screenshots"] = [*(rec.get("cleared_screenshots") or []), path]
    _update(dispatch_id, change)


def accepted_at(dispatch_id: str, rec: dict, parent_run: Optional[str] = None) -> Optional[str]:
    """When the run's change was accepted, by its record *rec*: the time it settled as passed
    with its commits landed. A child its lead run (*parent_run*) took (``set_handled``) counts
    once that lead run completed, from then on. None for every other run (open, waiting for a
    judgment, discarded, reverted, expired, its Hive gone, a repository's commits rejected) and
    for a time that cannot be read. Blocking (file reads)."""
    from core import hive_return, swarm_run
    s = rec.get("settled") if isinstance(rec.get("settled"), dict) else {}
    at = _iso(s.get("at"))
    if at is None or any(st.get("status") == "rejected" for st in hive_return.states_of(dispatch_id)):
        return None
    if s.get("outcome") == "passed" and s.get("code") in (None, "landed"):
        return s["at"]
    if s.get("outcome") == "handled" and (rec.get("handled") or {}).get("by") == "lead":
        lead, ended = swarm_run.lead(parent_run), swarm_run.last_change(parent_run)
        if lead is not None and lead.status == "completed" and ended is not None:
            return datetime.fromtimestamp(max(ended, at.timestamp()), timezone.utc).isoformat()
    return None


#: the stages a person sees (design 2026-10-31-swarm-out-run-review §1.2). ``closed``: the
#: run ended without being accepted; ``why`` says how (``discarded``, ``reverted``,
#: ``expired``, ``hive_gone``). One stage, because no reader treats those endings
#: differently (design 2026-11-02-swarm-out-hive-deaths-diagnostics-states §3 S1).
#: They are ``running``, ``needs_answer``, ``awaiting``, ``stopped``, ``accepted``, ``closed``.
#: a settle outcome -> its stage (``reverted``: the person had what landed undone)
_OUTCOME_STAGE = {"passed": "accepted", "abandoned": "closed", "gone": "closed", "expired": "closed",
                  "reverted": "closed", "handled": "accepted"}
#: a settle outcome -> the ``why`` of its stage (stored outcomes keep their names);
#: ``swarm_run``: a child its lead run handled (design 2026-10-31-swarm-run §5.7)
_OUTCOME_WHY = {"abandoned": "discarded", "gone": "hive_gone", "expired": "expired", "reverted": "reverted",
                "handled": "swarm_run"}
#: a result that ended this way delivered what it set out to (anything else, the turn
#: limit included, stopped: design §3.2)
_DELIVERED = ("completed",)
#: a turn its Hive recorded as cut off by its daemon's death (core/hive_boot): stopped at
#: once, as an interrupted ``no_record`` turn is after INTERRUPTED_AFTER_S (an older Hive
#: records nothing). It is final, so it reaches ``stopped`` through ``_DELIVERED`` (its
#: ``why`` the Hive's word) and its returned commits go through the funnel like any
#: final result's; a Hive that is gone closes it the ``no_record`` way unless commits
#: of it can still land here or an ask holds it (``derive``).
_CUT_OFF = ("daemon_stopped",)


def _cut_off(res: Optional[dict]) -> bool:
    return isinstance(res, dict) and res.get("ended") in _CUT_OFF


def _act(key: str, primary: bool = False, variant: Optional[str] = None) -> dict[str, Any]:
    a: dict[str, Any] = {"key": key, "primary": primary}
    if variant:
        a["variant"] = variant
    return a


def _actions(stage: str, alive: bool, accept: Optional[str],
             reason: Optional[str] = None, ask: Optional[str] = None) -> list[dict[str, Any]]:
    """The commands a person can give in ``stage``, in their order (§1.2): at most one
    primary, "open session" while the session can be opened, "discard" last.
    ``alive``: the run's Hive session can still take a message; ``accept``: how accept
    works here (``land`` / ``manual``: commits the Hive could not seal, only for a task that
    delivers commits / ``verdict``: an answer or a document, whatever its repositories
    hold), None when it cannot; ``reason``:
    the run's ``state_reason``. Waiting on an answer, ``answer`` is a hint, not a
    command (the dispatching agent answers with ``swarm_out answer``, the person in the
    panel's wait card), and ``stop`` ends the waiting turn; after an answer the Hive
    refused, opening the session to answer there leads; after an answer sent and not yet
    taken there is nothing to do but wait.
    ``ask``: the state of the run's ask-person (core/swarm_out_record): open, the person
    keeps or reverts what landed; revert, the dispatching agent carries it out (its
    ``swarm_out reverted``), nothing to give here: what landed counts as accepted for
    every other command (core/swarm_out ``_not_closed``), so a revert the host cannot
    match exactly waits until the run's records expire. ``judge``: the dispatching agent landed the result and judges
    it: accept (its judgment), send it back to its worker with a correction while its session
    is kept (``rerun``: ``correctable_landing``), or hand it to the person (``swarm_out
    ask-person``); what landed is not discarded (the run counts as accepted for that:
    core/swarm_out ``_not_closed``)."""
    session = [_act("open_session")] if alive else []
    if stage == "awaiting" and ask == "open":
        return [_act("keep", True), _act("revert"), *session]
    if stage == "awaiting" and ask == "revert":
        return session
    if stage == "awaiting" and ask == "judge":
        return [_act("accept", True, "verdict"), *([_act("rerun")] if alive else []), *session]
    if stage == "running":
        if reason == "answer_sent":
            return [*session, _act("discard")]
        return [_act("stop", True), *session, _act("discard")]
    if stage == "needs_answer":
        # stop ends the turn that waits (then discard can follow): a run waiting on an
        # answer nobody will give is never left without a way out
        if reason == "answer_refused":
            return [*([_act("open_session", True)] if alive else []), _act("stop"), _act("discard")]
        return [_act("answer", False, "hint"), _act("stop"), *session, _act("discard")]
    if stage == "awaiting":
        head = [_act("accept", True, accept)] if accept else []
        rerun = [_act("rerun", not head)] if alive else []
        return [*head, *rerun, *session, _act("discard")]
    if stage == "stopped":
        return [*([_act("rerun", True)] if alive else []), *session, _act("discard")]
    if stage == "accepted":
        return [_act("open_session", variant="read_only")] if alive else []
    return []


#: how long a stopped run's result may say "no ending recorded" before the turn counts
#: as cut off (a Hive restart): the turn's end record can lag the session's stop by a
#: check or two
INTERRUPTED_AFTER_S = 300


def interrupted(row: dict, res: Optional[dict], kept: Optional[dict]) -> bool:
    """The run stopped mid-turn: its session is not running, and its result has said
    ``no_record`` (no end record for the last turn) for INTERRUPTED_AFTER_S
    (core/swarm_out_results records since when). A Hive that records the cut-off says
    ``daemon_stopped`` instead (``_CUT_OFF``)."""
    if row.get("state") != "stopped":
        return False
    if not isinstance(res, dict) or res.get("ended") != "no_record":
        return False
    # a record kept before the time was recorded: from its last check
    since = _iso((kept or {}).get("no_record_since") or (kept or {}).get("checked_at"))
    return since is not None and (datetime.now(timezone.utc) - since).total_seconds() >= INTERRUPTED_AFTER_S


def machine_silent(row: dict, kept: Optional[dict]) -> Optional[dict]:
    """``{"since"}`` (the last sign of life) when the run's machine fell silent and what it
    had written was read whole, again and again for INTERRUPTED_AFTER_S, with no final result
    (core/swarm_out_results ``silence_of``); None otherwise, and at once when the round shows
    itself again or its result comes."""
    from core import swarm_out_results
    res = row.get("result") if isinstance(row.get("result"), dict) else None
    if row.get("state") != "stopped" or _final(res):
        return None
    mark = swarm_out_results.silence_of(row, kept) or {}
    first, last = _iso(mark.get("since")), _iso(mark.get("last"))
    if first is None or last is None or (last - first).total_seconds() < INTERRUPTED_AFTER_S:
        return None
    return {"since": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(mark["sign"]))}


def derive(row: dict, kept: Optional[dict]) -> dict[str, Any]:
    """``{"stage", "actions", "why", "verdict", "code", "settles", "why_not", "settled",
    "result_lost", "machine_silent", "note"}``
    for one row with its public ``result`` attached; ``kept`` is the run's kept record
    (core/swarm_out_results.load: its ``records`` and its whole ``result``), or None.

    ``stage`` and ``actions`` are what the panel shows and offers (design
    2026-10-31-swarm-out-run-review §1.2, §3.2); ``why`` says why a run stopped
    (``no_session`` / ``start_failed``: its Hive refused to start the session, nothing ran /
    ``no_result`` / ``hive_stopped``: its Hive is stopped and its result
    was not fetched / ``nothing_to_land``: a task that delivers commits came back with
    none, and ``why_not`` then says ``nothing_back`` where it would say ``verdict`` / how
    its result ended) or how a ``closed`` run ended
    (``discarded`` / ``reverted`` / ``expired`` / ``hive_gone``). The rest decides whether
    it settles: the verdict is decided (accepted, discarded, the Hive gone), the code is
    handled, the files the release would remove are here, the lessons are in, and its
    session is known to be stopped (a person's discard settles unless it runs). A run
    whose Hive does not answer (``state`` unknown) settles here only when a person
    discarded it: settling tells the Hive to release the workspace, and a turn or
    background work may still be going there (design
    2026-11-02-swarm-out-hive-deaths-diagnostics-states §3 S3)."""
    from core import hive_records, swarm_out_record, swarm_run
    from core.carriers.base import rounds_of
    rec = load(row["dispatch_id"])
    child = swarm_run.is_child(row)
    handled = child and bool(rec.get("handled_at"))
    # closed because its lead run ended: like a discard, a wait left open on its Hive
    # does not keep it from settling (nothing will answer it; core/swarm_run_conductor)
    run_end = handled and (rec.get("handled") or {}).get("by") == "run_end"
    kept = kept if isinstance(kept, dict) else {}
    recs = kept.get("records") if isinstance(kept.get("records"), dict) else None
    kept_res = kept.get("result") if isinstance(kept.get("result"), dict) else {}
    res = row.get("result") if isinstance(row.get("result"), dict) else None
    gone = row.get("state_reason") == "hive_gone"
    abandoned = bool(rec.get("abandoned_at"))
    returns = (row.get("project_agent") or {}).get("returns")
    # with no result read yet the code is ``none`` unless the run was landed by hand (a
    # landing recorded from an earlier round's commits: ``set_landed_by_hand``)
    code = _code(row, res or {}, rec)
    # a row dispatched before ``returns`` existed: commits if any came back, else an answer
    kind = returns or ("commits" if code != "none" else "answer")
    # a task that returns an answer or a document is judged on that alone: commits its
    # repositories hold at the end (sealed into a bundle or not) never land here, so they
    # are no code to wait on (the card still shows them from its result). Landed or
    # rejected stays as recorded: it already happened
    if kind != "commits" and code in ("unsealed", "waiting"):
        code = "none"
    # a task that delivers commits whose result brought none back (nor did an earlier
    # round's landing count): nothing here can be accepted, so it is no verdict that holds
    # it; re-running it (or discarding it) is the way on
    nothing_back = kind == "commits" and code == "none"
    # the funnel (core/swarm_out_record): an open ask waits on the person, a revert on
    # the dispatching agent; the agent's own landing waits on its judgment
    ask_rec = swarm_out_record.ask(rec)
    ask = ask_rec.get("state") if ask_rec else None
    judging = kind == "commits" and code == "landed" and swarm_out_record.judgment_pending(rec)
    # a Hive that is gone closes a result that may still change, and a cut-off turn
    # (``_CUT_OFF``) the same way when nothing it returned can still land here (commits
    # kept here, ``waiting``, or landed go through the funnel) and no ask holds it
    closes_gone = gone and (not _final(res) or (_cut_off(res) and code in ("none", "rejected", "unsealed")
                                                and ask is None))
    # the verdict: the person's on this result, the landing for commits, or discarded
    verdict: Optional[str] = None
    if abandoned:
        verdict = "abandoned"
    elif handled:
        verdict = "handled"
    elif ask == "reverted":
        verdict = "reverted"
    elif closes_gone:
        verdict = "gone"
    elif ask in ("open", "revert"):
        verdict = None
    elif kind == "commits" and code != "none":
        verdict = "pass" if code == "landed" and not judging else None
    else:
        v = rec.get("verdict") if isinstance(rec.get("verdict"), dict) else None
        if v and res and v.get("ended_at") == res.get("ended_at") and v.get("value") == "pass":
            verdict = "pass"                               # a newer turn voids it
    lessons = (res or {}).get("lessons")
    unqueued = isinstance(lessons, dict) and (lessons.get("pending") or 0) > 0
    # the round's result can no longer come: its store was read whole after its machine
    # could write nothing more (``result_lost``); nothing else will be pulled for it
    lost = result_lost(row, kept)
    # its machine fell silent with nothing back: most likely gone, but nothing proves it
    silent = None if lost else machine_silent(row, kept)
    # its turn was cut off: that is why it stopped, silent or not
    cut_off = interrupted(row, res, kept)
    # nothing more is pulled: the Hive is stopped or gone, the round's machine can write
    # nothing more (also when its result did come but its record was never closed: its
    # lessons never come) or fell silent, or the records backstop passed
    pulled_out = gone or bool(_round_end(row, kept) or (silent and not cut_off)) or row.get("state_reason") == "hive_stopped" or (
        recs is not None and recs.get("closed") is not True
        and hive_records.backstop_passed(recs.get("last_at") or row.get("sent_at")))
    closed = recs.get("closed") if recs else None           # None: this run keeps no record
    lessons_done = abandoned or pulled_out or (closed is not False and not unqueued)
    # a handled child's commits are its lead run's material (in refs/hive, or no longer
    # wanted once the run ended): nothing here waits on landing them
    code_done = abandoned or gone or handled or code in ("none", "landed", "rejected")
    # the files: placed, or none can come any more (its Hive gone, the round's result
    # lost: its store was read whole), or the agent settled without them
    files_done = abandoned or gone or bool(lost) or _files_here(row["dispatch_id"], kept_res,
                                                                _skipped(rec, kept_res.get("ended_at")))
    decided = verdict in ("pass", "abandoned", "gone", "reverted", "handled")
    stopped_without_result = _no_result_ever(row, res)

    # the session can still take a message: named, its Hive here, not lost
    alive = bool(row.get("session_id")) and not gone and not stopped_without_result

    why: Optional[str] = None
    # the probe's view of the session (core/swarm_out.run_state); ``unknown``: its Hive did
    # not answer, so a turn or background work may still be going there
    state = row.get("state")
    settled = rec.get("settled") if isinstance(rec.get("settled"), dict) else None
    if settled:
        stage = _OUTCOME_STAGE.get(settled.get("outcome"), "accepted")
        why = _OUTCOME_WHY.get(settled.get("outcome"))
    elif abandoned:
        stage, why = "closed", "discarded"                 # settles at the next look
    elif handled:
        stage, why = "accepted", "swarm_run"               # settles once stopped, lessons in
    elif closes_gone:
        stage, why = "closed", "hive_gone"
    elif state == "waiting":
        stage = "needs_answer"
    elif row.get("state_reason") == "start_failed" and len(rounds_of(row)) == 1:
        # its Hive refused to start the session (core/swarm_out ``_find_sessions``, an
        # elastic round's own end): nothing ran, the row's ``start_failed`` says why. A
        # later round's failed start is that round's alone: earlier rounds' results stand
        stage, why = "stopped", "start_failed"
    elif not row.get("session_id"):
        stage, why = "stopped", "no_session"
    elif stopped_without_result or lost:
        stage, why = "stopped", "no_result"
    elif state == "stopped" and row.get("state_reason") == "hive_stopped" and not _final(res):
        # no session runs on a stopped Hive, and its result was not fetched before it
        # stopped: stopped, never "running" (the result is read once the Hive runs again)
        stage, why = "stopped", "hive_stopped"
    elif cut_off:
        stage, why = "stopped", "no_record"                # cut off: re-run it
    elif silent:
        stage, why = "stopped", "no_result"                # until the round shows itself again
    elif state == "running" or res is None or not _final(res):
        stage = "running"
    elif verdict == "reverted":
        stage, why = "closed", "reverted"                  # settles at the next look
    elif ask in ("open", "revert") or judging:
        stage, why = "awaiting", {"open": "ask_person", "revert": "revert"}.get(ask or "", "judge")
    elif verdict == "pass":
        stage = "accepted"                                 # files or lessons still coming
    elif res.get("ended") not in _DELIVERED:
        stage, why = "stopped", str(res.get("ended") or "")[:30] or None
    elif nothing_back:
        stage, why = "stopped", "nothing_to_land"           # re-run it, or discard it
    else:
        stage = "awaiting"
    # how accept works: land the commits that came back (by hand when they cannot be
    # taken as they are), else the person's verdict on what came back (an answer or a
    # document always: its code is ``none`` unless it landed earlier); a task that
    # delivers commits and has none to land (none came, or an older record rejected
    # them all) cannot be accepted: re-run or discard
    if child:
        accept: Optional[str] = "child"                    # the lead run takes it (set_handled)
    elif judging:
        accept = "verdict"                                 # the agent's judgment of its landing
    elif code == "waiting":
        accept = "land"
    elif code == "unsealed":
        accept = "manual"
    elif kind == "commits":
        accept = None
    else:
        accept = "verdict"
    # ``nothing_back`` in place of ``verdict``: no verdict can come (nothing to land), the
    # run waits on a re-run or a discard
    why_not = [w for w, ok in (("nothing_back" if nothing_back else "verdict", decided), ("code", code_done),
                               ("files", files_done), ("lessons", lessons_done)) if not ok]
    actions = _actions(stage, alive, accept, row.get("state_reason"),
                       ask or ("judge" if why == "judge" else None))
    out = {"stage": stage, "actions": _person_actions(actions) if child else actions,
           "why": why, "verdict": verdict, "code": code,
           # a discarded run (or a child closed by its run's end) settles though a wait
           # stays open on its Hive (a pipeline decision outlives the stopped chat):
           # nothing will answer it. Never while it
           # runs, and never while its Hive does not answer unless a person discarded it:
           # settling tells the Hive to release the workspace, which ends the session's
           # pipeline runs and removes what background work may still be writing
           "settles": not why_not and (state == "stopped" or (abandoned and state != "running")
                                       or (run_end and state == "waiting")),
           "why_not": why_not, "settled": settled,
           "result_lost": lost, "machine_silent": silent,
           "note": start_failed_note(row) if why == "start_failed" else lost_note(row, lost) if lost
           else silent_note(row, silent) if silent and why == "no_result" else None}
    if child:
        # the lead run's commands on its child (core/swarm_out_actor reads these for it):
        # take it (accept, variant child), correct it (rerun), stop, discard
        out["lead_actions"] = actions
    out["funnel"] = swarm_out_record.funnel(row, rec, {**out, "files_done": files_done,
                                                       "result_final": _final(res)})
    out["person_decisions"] = swarm_out_record.person_decisions(rec, bool(row.get("dispatched_from")))
    # read with the rest of this row, so a wake pass never pairs it with an older state
    out["person_handled"] = swarm_out_record.person_handled(rec)
    return out


def _no_result_ever(row: dict, res: Optional[dict]) -> bool:
    """No result will come: the run is stopped and none can be fetched for good (a
    passing fetch error, the Hive silent or unusable, may still bring it)."""
    return res is None and row.get("state") == "stopped" and (
        row.get("result_status") == "not_applicable"
        or (row.get("result_status") == "failed" and row.get("result_error") in NO_RESULT_ERRORS))


# ── how the run's session ended (``end``) ─────────────────────────────────────

#: a final result's ending -> its end reason (``stopped`` is named by who stopped it);
#: an ending missing here (paused, no_terminal, no_record, restarted, superseded) does
#: not say the session ended
_END_OF = {"completed": "completed", "turn_limit": "turn_limit", "error": "crashed",
           "crashed": "crashed", "gave_up": "crashed", "daemon_stopped": "hive_stopped"}
#: a stop or discard recorded this long after the result's end still stopped it (the
#: command is recorded after the Hive answered, and the clocks may differ)
STOP_SLACK_S = 120


def _stopped_by(rec: dict, ended_at: Any, kept: Optional[dict] = None) -> str:
    """Who stopped the turn: the last stop or discard command recorded during it (after
    the last re-send, core/swarm_out_results ``resent_at``, up to its end; ``commands``,
    core/swarm_out_record), the person's or an agent's; none recorded: the person, from
    the Hive's own page."""
    end = _iso(ended_at)
    sent = _iso((kept or {}).get("resent_at"))
    by = None
    for c in rec.get("commands") if isinstance(rec.get("commands"), list) else []:
        if not isinstance(c, dict) or c.get("command") not in ("stop", "discard"):
            continue
        at = _iso(c.get("at"))
        if end is not None and (at is None or (at - end).total_seconds() > STOP_SLACK_S):
            continue
        if sent is not None and at is not None and at < sent:
            continue                                   # a stop of an earlier turn
        by = c.get("by")
    return "stopped_by_person" if by in (None, "person") else "stopped_by_agent"


def _stamp(v: Any) -> str:
    t = _iso(v)
    return t.strftime("%Y-%m-%dT%H:%M:%SZ") if t else _now()


def end_of(row: dict, rec: dict, kept: Optional[dict]) -> Optional[dict]:
    """``{"reason", "at"}``: how the run's session ended, or None while nothing proves it
    did. From the session's own final result (``at`` its ``ended_at``); else from proof
    that no result will come: the round's store read whole after its machine could write
    no more (``result_lost``: ``carrier_expired`` when its lifetime ended it, ``crashed``
    when its backend died for good), its Hive
    gone, or no result for good (``lost``). A Hive that is only stopped, a carrier past
    its lifetime whose store was not read yet, or a turn whose ending has not been
    recorded for a while (``interrupted``, a timer), is not an end: the result may still
    come and say how it ended (a turn the Hive's stop cut off says ``daemon_stopped``)."""
    res = row.get("result") if isinstance(row.get("result"), dict) else None
    if _final(res):
        ended = res.get("ended")
        reason = _stopped_by(rec, res.get("ended_at"), kept) if ended == "stopped" else _END_OF.get(ended)
        if reason:
            return {"reason": reason, "at": _stamp(res.get("ended_at"))}
    lost = result_lost(row, kept)
    if lost:
        why = row.get("state_reason")
        return {"reason": why if why in ("carrier_expired", "crashed") else "lost",
                "at": _stamp(lost.get("checked_at"))}
    if row.get("state_reason") == "hive_gone" or _no_result_ever(row, res):
        return {"reason": "lost", "at": _now()}
    return None


def _of_earlier_turn(end: Any, kept: Optional[dict]) -> bool:
    """The end is of a turn before the last re-send (core/swarm_out_results ``resent_at``):
    a correction went into the same session after it."""
    sent = _iso((kept or {}).get("resent_at"))
    at = _iso(end.get("at")) if isinstance(end, dict) else None
    return sent is not None and at is not None and at < sent


def _note_end(row: dict, rec: dict, kept: Optional[dict]) -> Optional[dict]:
    """The run's ``end`` as ``/runs`` shows it, written first if due: once, the first
    look that proves how the session ended writes it and no later look changes it (a
    later machine state, ``hive_stopped`` or ``carrier_expired``, never replaces it). A
    re-run's turn gets its own: an end older than the re-send is not shown and the new
    turn's end replaces it. A record that cannot be written: the row lists without one,
    and the next look writes it."""
    cur = rec.get("end") if isinstance(rec.get("end"), dict) else None
    if cur and not _of_earlier_turn(cur, kept):
        return cur
    end = end_of(row, rec, kept)
    if end is None or _of_earlier_turn(end, kept):
        return None
    out: dict[str, Any] = {}

    def change(r: dict):
        have = r.get("end") if isinstance(r.get("end"), dict) else None
        if have and not _of_earlier_turn(have, kept):
            out["end"] = have                      # another look wrote it first
            return False
        r["end"] = out["end"] = end
    try:
        _update(row["dispatch_id"], change)
    except (OSError, SettleError) as e:
        logger.warning("swarm_out_settle: the end of %s was not kept (%s)", row.get("dispatch_id"), type(e).__name__)
        return None
    return out.get("end")


def _round_end(row: dict, kept: Optional[dict]) -> Optional[dict]:
    from core import swarm_out_results
    return swarm_out_results.round_end_of(row, kept)


def result_lost(row: dict, kept: Optional[dict]) -> Optional[dict]:
    """``{"why", "checked_at"}`` when the run's stopped current round will never bring a
    final result: the kept record's ``round_end`` is of that round (its number and
    session; core/swarm_out_results.round_end_of) and the result is not final. None
    otherwise: a result that did come, a later round, or a run not stopped."""
    res = row.get("result") if isinstance(row.get("result"), dict) else None
    if row.get("state") != "stopped" or _final(res):
        return None
    mark = _round_end(row, kept)
    if not mark:
        return None
    return {"why": str(row.get("state_reason") or "ended")[:40], "checked_at": mark.get("checked_at")}


#: files a card names by path before it only counts the rest
NOTE_FILES = 8
_END_WORDS = {"carrier_expired": "reached the Elastic Workers session limit",
              "carrier_replaced": "was replaced", "closed": "closed", "released": "was released",
              "idle": "ended", "crashed": "crashed"}


#: a returned path is the worker's text: shown on one line, quoted, cut to this length
NOTE_PATH_MAX = 120


def _shown(path: str, cap: int = NOTE_PATH_MAX) -> str:
    """A path as a card names it: control and format characters dropped, whitespace
    collapsed (a path with a newline never starts a line of its own), in backticks
    (none inside), at most *cap* characters."""
    import unicodedata
    clean = "".join(c for c in path if unicodedata.category(c)[0] != "C" or c in " \t\n")
    clean = " ".join(clean.split()).replace("`", "'")
    return "`" + (clean[:cap - 1] + "…" if len(clean) > cap else clean) + "`"


def start_failed_note(row: dict) -> str:
    """The ``note`` of a run whose Hive refused to start its session: the Hive's reason
    (the row's ``start_failed``, worded by core/hive_workspace ``start_refusal``: never the
    task's text) and the way on."""
    from core import hive_workspace
    reason = hive_workspace._plain_text(row.get("start_failed") or hive_workspace.START_REFUSED,
                                        hive_workspace.START_REASON_MAX).replace('"', "'")
    return (f'Its Hive refused to start the session; the Hive said: "{reason}". Nothing ran there '
            "and nothing will come back: discard the run and send the task again.")


def lost_note(row: dict, lost: dict) -> str:
    """The ``note`` of a run whose result can no longer come (its ``/runs`` row and the
    agent's run summary; the desktop panel shows only the stage and why): how its session
    ended, that nothing more can arrive, and what did come back (the files placed in the
    Brain, files that came back but could not be placed, commit bundles with no result to
    land them by). Blocking (small file reads)."""
    how = _END_WORDS.get(lost.get("why") or "", f"ended ({lost.get('why')})")
    return (f"The worker's session {how} before its final result came back. Its result store was "
            f"read after the session could write nothing more, so nothing more will arrive. "
            f"What came back: {_came_back(row)}. Discard it, or re-run it to finish the work.")


def silent_note(row: dict, silent: dict) -> str:
    """The ``note`` of a run whose machine fell silent (``machine_silent``; read where
    ``lost_note`` is): since when, what came back, and that it may still come back."""
    return (f"Its machine has shown no sign of life since {silent['since']} and brought no final result: it is "
            f"most likely gone. What came back: {_came_back(row)}. `diagnose` it first: log lines newer than that "
            "mean it still works and only its writes fail (then wait: the run reads as running again by itself). "
            "Else re-run it, or discard it and send the task again: either one gives this machine up and stops it.")


def _came_back(row: dict) -> str:
    """What a run with no final result brought here, in words (``lost_note``). Blocking."""
    from core import hive_files, hive_records
    did = str(row.get("dispatch_id") or "")
    placed = [p for p in hive_files.placed(did) if isinstance(p, dict)]
    here = sorted({p["local"] for p in placed if isinstance(p.get("local"), str) and p["local"]})
    unplaced = sum(1 for p in placed if not p.get("local"))
    try:
        bundles = sum(1 for e in hive_records.local_entries(did) if e.get("kind") == "bundle")
    except (OSError, ValueError):
        bundles = 0
    parts = []
    if here:
        named = ", ".join(_shown(x) for x in here[:NOTE_FILES]) \
            + (f" and {len(here) - NOTE_FILES} more" if len(here) > NOTE_FILES else "")
        parts.append(f"{len(here)} file{'s' if len(here) != 1 else ''} placed in the Brain ({named})")
    if unplaced:
        parts.append(f"{unplaced} file{'s' if unplaced != 1 else ''} that could not be placed")
    if bundles:
        one = bundles == 1
        parts.append(f"{bundles} commit bundle{'' if one else 's'} with no result naming "
                     f"{'its' if one else 'their'} repository, so not landed (kept on this host with "
                     f"the run's records, {_shown(str(hive_records.local_dir(did)), 200)}, until they expire)")
    return "; ".join(parts) if parts else "nothing"


def _iso(v: Any) -> Optional[datetime]:
    if not isinstance(v, str) or not v:
        return None
    try:
        t = datetime.fromisoformat(v.replace("Z", "+00:00"))
    except ValueError:
        return None
    return t if t.tzinfo else t.replace(tzinfo=timezone.utc)


def _idle_days(row: dict, kept: dict) -> Optional[float]:
    """Days since the run's records last changed: the newest of when it was sent, when
    its result ended and when its record took an entry (what the sweeps count from)."""
    recs = kept.get("records") if isinstance(kept.get("records"), dict) else {}
    res = row.get("result") if isinstance(row.get("result"), dict) else {}
    times = [t for t in (_iso(row.get("sent_at")), _iso(res.get("ended_at")), _iso(recs.get("last_at"))) if t]
    if not times:
        return None
    return (datetime.now(timezone.utc) - max(times)).total_seconds() / 86400


def _person_actions(actions: list[dict]) -> list[dict]:
    """What the person is offered on a Swarm Run's child: taking it and correcting it are
    the lead run's (design 2026-10-31-swarm-run §5.9, I12); stop, discard and opening the
    session stay theirs."""
    return [a for a in actions if a.get("key") not in ("accept", "rerun")]


def _settle_now(r: dict, d: dict) -> Optional[dict]:
    """Write ``settled`` if no one did meanwhile; the record's ``settled``, or None when it
    was already settled."""
    from core import swarm_out_record
    outcome = {"pass": "passed", "abandoned": "abandoned", "gone": "gone",
               "expired": "expired", "reverted": "reverted", "handled": "handled"}.get(d["verdict"], "passed")
    gone = r.get("state_reason") == "hive_gone"
    out: dict = {}

    def change(rec):
        if rec.get("settled"):
            return False
        # a Hive that is gone has no workspace to release (None); else told (False until
        # it answers)
        rec["settled"] = out["s"] = {"at": _now(), "outcome": outcome, "verdict": d["verdict"],
                                     "code": d["code"], "released": None if gone else False,
                                     "tries": 0, "next_try_at": 0}
        # the product's own decision, one line of the run's record
        rec.setdefault("commands", []).append(swarm_out_record.entry(
            "product", "settle", outcome, facts={"outcome": outcome, "code": d["code"]}))
    _update(r["dispatch_id"], change)
    return out.get("s")


def _show_settled(r: dict, s: dict, rec: Optional[dict] = None) -> None:
    """A settled row's stage and commands: an accepted run's session opens read-only; a
    closed one's does not open (§3.4), and its ``why`` says how it ended. *rec*: its
    record when the caller has it as it is now, else it is read."""
    stage = _OUTCOME_STAGE.get(s.get("outcome"), "accepted")
    alive = bool(r.get("session_id")) and r.get("state_reason") != "hive_gone"
    r["stage"], r["actions"], r["why"] = stage, _actions(stage, alive, None), _OUTCOME_WHY.get(s.get("outcome"))
    r["cleanup_soon"] = False
    r["settle"] = {"code": s.get("code"), "why_not": [], "settled": s}
    from core import swarm_out_record
    rec = look(r["dispatch_id"]) if rec is None else rec
    r["funnel"] = swarm_out_record.funnel(r, rec, {"stage": stage, "verdict": s.get("verdict"),
                                                   "code": s.get("code"), "files_done": True,
                                                   "result_final": True})
    r["person_decisions"] = swarm_out_record.person_decisions(rec, bool(r.get("dispatched_from")))
    r["person_handled"] = swarm_out_record.person_handled(rec)


def annotate(rows: list[dict], can_tell: bool = True) -> list[dict]:
    """Each Project Agent row's ``stage``, ``actions`` and ``why`` (what the panel shows
    and offers, ``derive``), ``settle`` (verdict, code, why it is not settled, when it
    was) and ``cleanup_soon`` (unsettled, its records swept within REMIND_DAYS). Settles
    what is due, and expires (outcome ``expired``) an unsettled run nothing changed in
    for hive_records.RETENTION_DAYS: its records go then. Returns the rows to tell their
    Hive about now (newly settled, and earlier ones whose retry is due; none while
    ``can_tell`` is False, a release still running: they wait for the next look).
    Blocking (file reads)."""
    from core import hive_records, swarm_out_results
    tell = []
    for r in rows:
        if not isinstance(r.get("project_agent"), dict) or not r.get("dispatch_id"):
            continue
        rec = look(r["dispatch_id"])
        s = rec.get("settled")
        if not isinstance(s, dict):
            kept = swarm_out_results.load(r["dispatch_id"]) or {}
            r["end"] = _note_end(r, rec, kept)
            d = derive(r, kept)
            idle = _idle_days(r, kept)
            # a run asking a question nobody answered expires too (the Hive sweeps it
            # then), and so does one whose Hive no longer answers; one still running does not
            expire = idle is not None and idle >= hive_records.RETENTION_DAYS and r.get("state") != "running"
            if not d["settles"] and not expire:
                r["stage"], r["actions"], r["why"] = d["stage"], d["actions"], d["why"]
                if "lead_actions" in d:
                    r["lead_actions"] = d["lead_actions"]
                r["settle"] = {"code": d["code"], "why_not": d["why_not"], "settled": None,
                               "result_lost": d["result_lost"], "machine_silent": d["machine_silent"]}
                r["note"] = d["note"]
                r["funnel"], r["person_decisions"] = d["funnel"], d["person_decisions"]
                r["person_handled"] = d["person_handled"]
                r["cleanup_soon"] = idle is not None and idle >= hive_records.RETENTION_DAYS - REMIND_DAYS
                continue
            s = _settle_now(r, d if d["settles"] else {**d, "verdict": "expired"}) \
                or load(r["dispatch_id"]).get("settled")
            if not isinstance(s, dict):
                continue
            rec = None                             # settling wrote it
        else:
            # settled: nothing runs any more; an older record may still take its end
            r["end"] = _note_end(r, rec, None)
        _show_settled(r, s, rec)
        if can_tell and _retry_due(r, s) and _claim(r["dispatch_id"]):
            tell.append(r)
    return tell


def _retry_due(r: dict, s: dict) -> bool:
    """A settled row whose Hive is still to be told, and may be now: not gone or stopped
    (a stopped Hive is told once it runs again), and past its backoff (or handed out to a
    process that is gone: ``_due``)."""
    return (s.get("released") is False and r.get("state_reason") not in ("hive_gone", "hive_stopped")
            and _due(s))


def _due(s: dict) -> bool:
    """Past its next try, or handed out to be told (``_claim``) by a process that is gone:
    its claim names it (``told_by``, a core/owner_id token), and nothing will answer it."""
    if time.time() >= float(s.get("next_try_at") or 0):
        return True
    from core import owner_id
    return bool(s.get("told_by")) and owner_id.alive(s.get("told_by")) is False


#: a row handed out to be told is not handed out again for this long while the process it
#: was handed to runs (the tell's own timeout is well under it); its answer then sets the
#: real next try. A hang guard: a claim of a process that is gone is free at once (_due).
CLAIM_S = 120


def _claim(dispatch_id: str) -> bool:
    """Hand the row out to be told, once: two looks at the same moment tell it once."""
    got = {"ok": False}

    def change(rec):
        s = rec.get("settled")
        if not isinstance(s, dict) or s.get("released") is not False or not _due(s):
            return False
        from core import owner_id
        s["next_try_at"] = time.time() + CLAIM_S
        s["told_by"] = owner_id.token()
        got["ok"] = True
    _update(dispatch_id, change)
    return got["ok"]


def mark_released(dispatch_id: str, released: bool) -> None:
    """Record the Hive's answer. True stays True; a failure sets the next try (doubling
    from RETRY_FIRST_S up to RETRY_MAX_S)."""
    def change(rec):
        s = rec.get("settled")
        if not isinstance(s, dict) or s.get("released") is not False:
            return False
        s.pop("told_by", None)
        if released:
            s["released"] = True
        else:
            s["tries"] = int(s.get("tries") or 0) + 1
            s["next_try_at"] = time.time() + min(RETRY_MAX_S, RETRY_FIRST_S * 2 ** (s["tries"] - 1))
    _update(dispatch_id, change)


async def release_due(rows: list[dict]) -> None:
    """Tell each row's Hive to remove the task's workspace (a Hive that refuses, a session
    still running there (409), or no answer: told again after the backoff; 404, no such
    order there: nothing to remove). Never raises."""
    for r in rows:
        try:
            await _tell(r)
        except Exception as exc:  # noqa: BLE001 — the next look tries again
            logger.warning("swarm_out_settle: telling %s failed (%s)", r.get("dispatch_id"), type(exc).__name__)


async def _tell(r: dict) -> None:
    """Release the run's workspace through its carrier (``Carrier.release`` of the
    current round; a row written before rounds: the round its Hive and session name)."""
    import asyncio
    from core.carriers import registry
    try:
        handle = registry.handle_of(r)
        await registry.carrier(handle.carrier).release(handle, r["dispatch_id"])
        ok, why = True, "released"
    except Exception as exc:  # noqa: BLE001 — told again after the backoff
        ok, why = False, str(exc)[:200] or type(exc).__name__
    if not ok and not (((r.get("settle") or {}).get("settled") or {}).get("tries")):
        logger.info("swarm_out_settle: %s not released yet (%s), trying again later", r.get("dispatch_id"), why)
    await asyncio.to_thread(mark_released, r["dispatch_id"], ok)
