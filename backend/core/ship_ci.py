"""ship_ci — CI on every push, owned by the landing (the ship loop's part C).

Design docs/design/2026-12-01-ship-loop.md §4.2, §4.3, §5.2 (floor 6), §5.3 and §8 row C.
It builds on ``core/ship_ledger`` (the landings and their owners) and ``core/ci_reader``
(what CI concluded for one sha), used as they are.

**The watch.** ``ship_ledger.refresh_all`` (the Swarm Out refresh loop's pass, on the
``ship_ledger`` pool) calls ``watch(repo, branch)`` after each repo's refresh, and a SHIP
pass calls it again right after its fetch, before floor 5 decides, when origin's tip is
one it has not taken yet (``takes``; core/ship_engine floor 2). A pass fetches only when
a newer origin could matter (``ship_engine._seen_quiet``: among others, a landing above
origin, or CI waiting for a newer origin tip, ``waits_for_origin``), so a quiet
repository's tracking ref moves only by the person's own git, a SHIP push or such a
fetch. A **pushed sha** is any new ``refs/remotes/origin/<branch>`` tip the pass sees, whoever pushed it (the
person in a terminal, a session, later SHIP): it is recorded with
``ship_ledger.record_push`` and is *pending* until its required workflows have a terminal
result. Each pass reads ``[ship]`` once with ``ship_settings(repo, "origin/<branch>")`` and
asks ``ci_reader.read`` once per pending sha (newest first, at most
``MAX_READS_PER_PASS``; one waiting longer than ``WAIT_SLOW_AFTER_S`` only every
``WAIT_SLOW_EVERY_S``): no loop inside a pass, no timeout beyond the reader's own hang
guards. The result goes to ``ship_ledger.record_ci``:

- ``success`` → ``shipped``: every landing the sha contains is shipped, earlier ones whose
  own run was superseded (or red) included; the reds it contains close, and the older
  pending shas it contains are decided by it;
- ``superseded`` → recorded, no other effect (a newer push replaced the run);
- ``red`` → the landings in ``(last green, red]`` on first-parent
  (``ship_ledger.landings_in_range``) become ``red``; ``infra`` → they become ``infra``.
  A red record is opened (below) and each failed run's log is saved with
  ``ci_reader.failed_log`` into ``<ship state dir>/ci-logs/<repo key>/<red sha>/``;
- ``wait`` → nothing, but the time the sha was first seen waiting is kept (its age); a run
  red only because a job got no runner is read as passed or ``wait`` (below).

A reader that raises, or answers ``wait`` with problems, leaves the sha pending; ``watch``
never raises into the pass.

**A job no runner picked up is not a code red** (``_read``, every read of CI here goes
through it). GitHub sometimes finds no hosted runner for a job (macOS arm64): it is
cancelled with no step run and fails its run. A failed required run whose only failing jobs
never started on any attempt (``JOB_FAILED`` with zero steps, the rule
.github/scripts/rerun-unstarted-jobs.sh reruns by) is taken as passed when each of those
jobs passed, having run, in another completed run on the same sha that is the same job
(``_stands_in``: a run of the same workflow file, or exactly ``<caller> / <name>`` where
``<caller>`` is the one job that calls this workflow file as a reusable workflow, read from
the workflow file at that commit; a job that only shares a name or a suffix never) or in
an earlier
attempt of its own run; otherwise the sha waits for a runner (pending, ``no_runner``, shown
by ``status``; release-rerun.yml while its bounded reruns last, else a newer tip, moves it
on: ``waits_for_origin`` lets a pass fetch one) and wakes nobody; SHIP reruns nothing. A job that ran
and failed (a step ran: failure, timed_out, cancelled) keeps its run red, whatever the
others did; jobs that cannot be listed leave the run as the reader said. An open red whose
re-read turns out to be such a runner gap closes (``closed.by`` ``no_runner``, ``_unred``)
and its sha waits again.

**How a red closes.** A red on *sha* closes when CI on *sha* itself turns green, or when a
green or a red on a newer sha that contains it is concluded (``closed.by`` ``green`` /
``newer``; an infra result closes only infra reds). CI on *sha* can turn green outside SHIP (``gh run rerun`` in a terminal, the
GitHub UI, a workflow's own retry), so each pass also reads again the open reds of the
branch whose sha is not pending (``_reread``): at most ``MAX_READS_PER_PASS`` of them,
newest first, each at most once every ``WAIT_SLOW_EVERY_S`` (``reread_at``). A ``success``
is concluded as above (the red closes, its landings ship, the ledger's CI on *sha* is
green, so ship_engine's floor 5 no longer holds the line on it). A ``red`` or ``infra``
with the same conclusion and failed workflows changes nothing (no new round, so no new
wake); a different one is concluded as a new round, except an ``infra`` on a red (it would
replace the ledger's red that holds floor 5, and says nothing about the landings). A
result with a required run still running (a rerun in progress), ``wait``, ``superseded``
and a reader that raises change nothing: the red stays as it is.

**Watched workflows** (``[ship] watch``, ``_watch_flows``). A workflow that runs on the
branch by itself (a nightly schedule, a manual run) belongs to no push, so nothing above
reads it. Each pass reads at most one workflow file the table names, the one read longest
ago, each at most once every ``WAIT_SLOW_EVERY_S``: its newest run with a result
(``_flow_verdict`` over ``ci_reader.branch_runs``: whatever started it but a pull request). It
is red when the run failed and a job of it ran a step and failed (``_ran_and_failed``); a run
red only because jobs got no runner, a cancelled or skipped one and one that cannot be read
change nothing. A red whose run is being rerun is in flight: nobody is woken until the rerun
ends. A red is not a landing's CI: it touches no landing, no ledger entry and no red of the
record, so floor 5 never sees it. It is one fact of ``open_facts`` (kind ``watch``, one
per run and attempt), closed by the workflow's next green run (a green rerun of the same run
included), replaced by its next red one, or closed by whoever takes it with ``fixed`` on the
run id: a fix landed, or none is needed, and the next run tells. Without the key nothing is
read or recorded. On the person's private SSH machine Hive nothing is
read: the Host reads the same runs.

**The CI record** is ``<ship state dir>/<repo key>.ci.json`` next to the ledger (the ledger's
schema is part A's contract and is not widened): ``pending`` (sha → branch, first seen,
problems), ``decided`` (sha → the newer sha that decided it) and ``reds`` (sha → its
conclusion, round, failed workflows, runs, last green, the range's landings and owners, the
tip landing, saved logs, ``in_flight``, ``reread_at``, ``closed`` and what owners did: ``reruns``,
``fixes``, ``reverts``), and, once a workflow is watched, ``watch`` (branch -> workflow file -> when it
was read, why it could not be, its last concluded run and attempt and, for a red, what
``open_facts`` says of it and ``done``). Its writers are the watch (on the ledger pool) and the owner
commands (on the ``ship_io`` pool), each a locked read-modify-write under
``ship_ledger``'s per-key lock, written with temp file + rename. A red's **round** counts
how often its sha concluded red or infra: a rerun that fails again is a new round, so a new
change for the wake (``fingerprint``). A red is **in flight** while a newer pending pushed
sha contains it (a fix is on CI) or its own sha is pending again (a rerun), for at most
``WAIT_SLOW_AFTER_S`` of that sha's wait: nobody is woken about it then. An ``infra``
result leaves landings already red, and their open red, as they are.

**The command reader is the person's.** When the person set the repository's CI reader
command (``ship_policy.ci_command``, written only by the person-only route ``PUT
/api/ship/ci-command``), the watch reads each pushed sha with it (core/ci_reader's command
reader), whatever ``[ship] ci`` says. A command found in ``[ship] ci`` is never run: it
comes from whatever was last pushed, so running it unattended would let anyone who can
push run code here. Such a repo's shas wait with ``COMMAND_READER_WAITS`` until the person
sets the command (design §8 "Open for D").

**Who takes a red** (``recipients``): the live owner sessions of the range's landings; when
the range holds only outside landings, no owner of it is live, or the conclusion is infra,
the steward (``ship_ledger.steward_for`` given only the range's *live* owners, so a dead
owner falls through to the newest live owner of the repo); with no live session at all,
nobody (one Needs You item, core/swarm_out_wake ``ship_needs_you``). Live = the session
table holds the session (``attention_authority.session_confirmed``'s rule).

**The owner's commands** (routers/ship.py, ``swarm_out ship ...``): ``status``, ``rerun``
(``gh run rerun <id> --failed`` through ``_gh_rerun``, the one seam; at most
``MAX_RERUNS_PER_RED``, counted with ``ship_ledger.count`` on the red's tip landing;
when gh reruns none of the failed runs, CI on the red sha is read once more and a green
there closes the red instead of an error; a watched workflow's red takes ``fixed`` only),
``fixed`` (a landing is the fix; at most ``MAX_FIX_ROUNDS`` per red landing, counted on the
caller's own landings of the range, the steward's on all of them; the two counters bound
an agent's rounds, never the person's: what is still open goes to the person, P5) and
``reverted``. Each
refuses (``ShipRefused``) a caller that is neither an owner of a landing in the red's range,
nor its steward, nor the person.

CI-written text never reaches an agent from here: workflow names come from the ``[ship]``
settings (repo config), a run URL is kept only when it has a plain URL shape, logs are
files. Blocking throughout; callers run it off the event loop.

**What SHIP recorded for an owner** (``open_facts``, part E): a divergence the last SHIP
pass found (``ship[<branch>].diverged``) and each landing an exposure scan holds; core/
swarm_out_wake wakes who takes them (``recipients``: the owners first, else the steward)
with the red line's rules. A red run of a watched workflow (above) is one too.

Public: ``watch``, ``load_record``, ``open_reds``, ``open_facts``,
``fingerprint``, ``live_sessions``, ``recipients``, ``status``, ``rerun``, ``fixed``,
``waits_for_origin``, ``takes``,
``reverted``, ``ShipError``, ``ShipRefused``, ``MAX_RERUNS_PER_RED``,
``MAX_FIX_ROUNDS``, ``FACT_KINDS``, ``JOB_FAILED``.
"""
from __future__ import annotations

import dataclasses
import hashlib
import json
import logging
import os
import re
import shutil
import subprocess
import threading
import time
import uuid
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator, Optional

from core import ci_reader, ship_ledger, ship_policy
from core.repo_pipeline_config import GITHUB_ACTIONS

logger = logging.getLogger(__name__)

RECORD_VERSION = 1
#: design §4.3 / §5.2 floor 6: one rerun of the failed jobs per red run
MAX_RERUNS_PER_RED = 1
#: design §4.3 / §5.2 floor 6: fix rounds per landing; then the owner reverts it
MAX_FIX_ROUNDS = 2
#: pending shas one pass asks CI about (newest first); the rest wait for the next pass
MAX_READS_PER_PASS = 5
#: pending shas kept per repo (the oldest go: a newer result decides for them)
MAX_PENDING = 20
#: decided shas kept (so a sha a newer result decided is never read again)
MAX_DECIDED = 200
#: a pushed sha still waiting after this long (a branch whose CI never runs) is asked about
#: only every WAIT_SLOW_EVERY_S, so such a repo does not cost a gh call every pass forever
WAIT_SLOW_AFTER_S = 3600
WAIT_SLOW_EVERY_S = 600
#: failed runs whose logs are saved per red, and the passes that try to save them
MAX_LOGS = 5
MAX_LOG_TRIES = 3
#: a closed red (and its saved logs) is kept this long for ``status``, then removed
RED_KEEP_S = 14 * 86400
SLOW_MS = 1000

_SHA = re.compile(r"[0-9a-f]{40}(?:[0-9a-f]{24})?")
_HEX = re.compile(r"[0-9a-fA-F]{7,64}")
#: a run URL as the wake may name it: scheme, host, port, a plain path; nothing else
_SAFE_URL = re.compile(r"https?://[A-Za-z0-9.-]{1,253}(?::\d{1,5})?(?:/[A-Za-z0-9._~%/+-]{0,400})?")
#: why a sha of a repo whose ``[ship] ci`` is a command stays waiting (the watch never runs it)
COMMAND_READER_WAITS = ("the [ship] ci command is not run by the unattended CI watch: a command "
                        "read from origin/<branch> is whatever the last push says; it waits until "
                        "the person sets the repository's CI reader command")
_LEDGER_STATE = {"success": "shipped", "superseded": "superseded", "red": "red",
                 "infra": "infra", "wait": "wait"}

_CMD_LOCK = threading.Lock()


class ShipError(Exception):
    """A ship command could not be done; the message is safe to show (400)."""


class ShipRefused(ShipError):
    """The caller may not give this command now (403)."""


def _now() -> int:
    return int(time.time())


# ── the CI record ────────────────────────────────────────────────────────────


def _logs_dir(key: str, sha: str) -> Path:
    return ship_ledger.state_dir() / "ci-logs" / key / sha


def _empty(repo: Path, key: str) -> dict:
    return {"version": RECORD_VERSION, "repo": str(repo), "key": key, "pending": {},
            "decided": {}, "reds": {}}


def _parse(path: Path) -> Optional[dict]:
    """The record at *path*, None when there is none; ValueError when it is not one."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    except (OSError, UnicodeDecodeError) as e:
        raise ValueError(type(e).__name__) from None
    if (not isinstance(data, dict) or data.get("version") != RECORD_VERSION
            or not all(isinstance(data.get(k), dict) for k in ("pending", "decided", "reds"))):
        raise ValueError("not a CI record")
    return data


def load_record(repo: "str | Path") -> dict:
    """*repo*'s CI record as written (an absent or unreadable one reads empty)."""
    real = Path(os.path.realpath(str(repo)))
    key = ship_ledger.repo_key(real)
    ek = ship_ledger.earlier_key(real, key)
    try:
        rec = ship_ledger.read_moving(_parse, ship_ledger.state_dir() / f"{key}.ci.json",
                                      ship_ledger.state_dir() / f"{ek}.ci.json" if ek else None)
    except ValueError:
        return _empty(real, key)
    return {**rec, "key": key} if rec else _empty(real, key)


@contextmanager
def _update(repo: "str | Path") -> Iterator[dict]:
    """Locked read-modify-write of *repo*'s CI record (written when the block changed it).
    An unreadable file is renamed aside, never deleted; the next passes rebuild what is
    still pending from the remote."""
    from core.run_lock import atomic_write_json
    real = Path(os.path.realpath(str(repo)))
    key = ship_ledger.repo_key(real)
    path = ship_ledger.state_dir() / f"{key}.ci.json"
    with ship_ledger._locked(f"{key}.ci"):
        ek = ship_ledger.earlier_key(real, key)
        if ship_ledger.move_earlier(path, ship_ledger.state_dir() / f"{ek}.ci.json" if ek else None):
            # its pending, decided and red shas move with it, and the red logs they name
            old_logs, new_logs = _logs_dir(ek, "x").parent, _logs_dir(key, "x").parent
            if old_logs.is_dir() and not new_logs.exists():
                os.replace(old_logs, new_logs)
        try:
            rec = _parse(path) or _empty(real, key)
        except ValueError as why:
            aside = path.with_name(f"{path.name}.corrupt-{time.strftime('%Y%m%dT%H%M%S')}"
                                   f"-{uuid.uuid4().hex[:6]}")
            os.replace(path, aside)
            logger.warning("ship_ci: %s unreadable (%s); set aside as %s", path.name, why, aside.name)
            rec = _empty(real, key)
        before = json.dumps(rec, sort_keys=True)
        rec["key"] = key                     # a moved record's red logs are under this one
        yield rec
        if json.dumps(rec, sort_keys=True) != before:
            atomic_write_json(path, rec)


# ── the watch ────────────────────────────────────────────────────────────────

def watch(repo: "str | Path", branch: str) -> dict:
    """One pass of the CI watch for *repo*'s *branch* (module doc). Never raises: a
    failure is logged and returned as ``{"error": <its type>}``."""
    t0 = time.monotonic()
    try:
        out = _watch(Path(os.path.realpath(str(repo))), branch)
    except Exception as e:  # noqa: BLE001 — logged; the next pass tries again
        logger.warning("ship_ci: watching CI of %s failed (%s)", Path(str(repo)).name,
                       type(e).__name__)
        return {"error": type(e).__name__}
    ms = int((time.monotonic() - t0) * 1000)
    if ms >= SLOW_MS:
        logger.info("ship_ci: watching CI of %s took %d ms", Path(str(repo)).name, ms)
    return {**out, "ms": ms}


def _taken(rec: dict, led: dict, sha: str) -> bool:
    """Whether the watch already took *sha* (pending, a red, decided, or concluded in the
    ledger): ``_watch`` records a tip only when not."""
    return (sha in rec["pending"] or sha in rec["reds"] or sha in rec["decided"]
            or sha in (led.get("ci") or {}))


def takes(repo: "str | Path", sha: str) -> bool:
    """Whether ``watch`` would take *sha* as a new pushed sha were it origin's tip now:
    core/ship_engine runs the watch after its fetch only for such a tip (its CI is read
    before floor 5 decides). Blocking (file reads); never raises: True when unreadable."""
    real = Path(os.path.realpath(str(repo)))
    try:
        return not _taken(load_record(real), ship_ledger.load(real), sha)
    except (ship_ledger.LedgerError, OSError, ValueError, KeyError, TypeError):
        return True


def waits_for_origin(repo: "str | Path", branch: str, led: Optional[dict] = None) -> bool:
    """Whether CI of *branch* waits for an origin tip the watch may not have seen, which
    only a fetch brings (core/ship_engine fetches for it though no landing is above
    origin): an open red (it closes when CI on a newer tip that contains it concludes,
    module doc), or a landing on origin still ``pushed`` that no waiting sha contains (its
    own run was superseded or cancelled, so only a newer tip's result ships it). A waiting
    sha (pending, or ``wait`` in the ledger's CI records, which a pending sha the record
    pruned or lost keeps) needs no fetch: its own CI is what decides. *led*: the ledger,
    when the caller has it. Blocking (file reads, and per waiting sha what
    ``ship_ledger._contained`` still has to ask); never raises: when the record or git
    cannot be read it answers True (the caller fetches, as it always did)."""
    real = Path(os.path.realpath(str(repo)))
    try:
        rec = load_record(real)
        if any(isinstance(x, dict) and x.get("branch") == branch and not x.get("closed")
               for x in rec["reds"].values()):
            return True
        led = ship_ledger.load(real) if led is None else led
        left = {lg["new"] for lg in led.get("landings") or ()
                if lg.get("branch") == branch and lg.get("on_remote") and lg.get("state") == "pushed"}
        # a sha whose jobs wait for a runner may never get one (release-rerun's reruns
        # are bounded): a newer tip decides it, so it does not stand for its landings
        waiting = [s for s, p in rec["pending"].items()
                   if isinstance(p, dict) and p.get("branch") == branch and not p.get("no_runner")]
        waiting += [s for s, c in (led.get("ci") or {}).items()
                    if isinstance(c, dict) and c.get("state") == "wait" and s not in rec["pending"]]
        for sha in waiting:
            if not left:
                break
            left -= ship_ledger._contained(real, left, sha)
        return bool(left)
    except (ship_ledger.LedgerError, OSError, ValueError, KeyError, TypeError) as e:
        logger.info("ship_ci: whether CI of %s waits for origin is unknown (%s)", real.name,
                    type(e).__name__)
        return True


def _watch(repo: Path, branch: str) -> dict:
    ship_ledger._check_branch(branch)
    led = ship_ledger.load(repo)
    rec = load_record(repo)
    tip = ship_ledger._remote_tip(repo, branch)
    now = _now()
    if tip and not _taken(rec, led, tip):
        ship_ledger.record_push(repo, tip, now, branch=branch)
        with _update(repo) as r:
            r["pending"].setdefault(tip, {"branch": branch, "since": now, "problems": [], "reads": 0})
    rec = load_record(repo)
    todo = sorted(((s, p) for s, p in rec["pending"].items() if p.get("branch") == branch
                   and not (now - int(p.get("since") or now) >= WAIT_SLOW_AFTER_S
                            and now - int(p.get("read_at") or 0) < WAIT_SLOW_EVERY_S)),
                  key=lambda sp: sp[1].get("since") or 0, reverse=True)[:MAX_READS_PER_PASS]
    read = 0
    settings, chosen = None, False
    if todo:
        settings, chosen = _reader_settings(repo, branch), True
        if settings is None:
            # a command read from origin/<branch> is whatever the last push says: anyone who
            # can push would run code here as the person. The unattended watch never runs
            # it; the repo waits until the person sets its command (design §8 "Open for D")
            for sha, _p in todo:
                _note_wait(repo, branch, sha, [], [COMMAND_READER_WAITS])
            todo = []
        for sha, _p in todo:
            read += 1
            try:
                res, gaps = _read(repo, sha, settings)
            except Exception as e:  # noqa: BLE001 — the sha stays pending; next pass asks again
                logger.warning("ship_ci: reading CI of %s in %s failed (%s)", sha[:12], repo.name,
                               type(e).__name__)
                _note_wait(repo, branch, sha, [], [f"the CI reader failed ({type(e).__name__})"])
                continue
            if res.state not in _LEDGER_STATE:
                _note_wait(repo, branch, sha, [], [f"the CI reader answered {str(res.state)[:20]!r}"])
            elif res.state == "wait":
                _note_wait(repo, branch, sha, _runs(res), list(res.problems), gaps)
            else:
                _conclude(repo, branch, sha, res, settings)
    # the open reds no pending read covers: CI on their sha may have turned green outside
    # SHIP (module doc, "How a red closes"). Chosen after the pending reads, which may have
    # closed some of them already
    rec = load_record(repo)
    due = sorted(((s, x) for s, x in rec["reds"].items()
                  if x.get("branch") == branch and not x.get("closed") and s not in rec["pending"]
                  and now - int(x.get("reread_at") or x.get("at") or 0) >= WAIT_SLOW_EVERY_S),
                 key=lambda sx: sx[1].get("at") or 0, reverse=True)[:MAX_READS_PER_PASS]
    reread = 0
    if due:
        if not chosen:            # the pending reads, if any, already chose the settings
            settings = _reader_settings(repo, branch)
        for sha, _x in due if settings is not None else ():
            reread += 1
            _reread(repo, branch, sha, settings)
    _retry_logs(repo, branch)
    _update_flight(repo, branch)
    _prune(repo)
    try:
        _watch_flows(repo, branch, tip)
    except Exception as e:  # noqa: BLE001 — never costs the pass what it read of the pushes
        logger.warning("ship_ci: reading the watched workflows of %s failed (%s)", repo.name,
                       type(e).__name__)
    return {"read": read, "reread": reread,
            "pending": sum(1 for p in load_record(repo)["pending"].values()
                           if p.get("branch") == branch)}


def _reader_settings(repo: Path, branch: str):
    """The ``[ship]`` settings CI of *branch* is read with (read at ``origin/<branch>``),
    the person's CI reader command in place of ``ci`` when they set one. None when
    ``[ship] ci`` is a command and the person set none: that command is never run here
    (module doc, "The command reader is the person's")."""
    from core.repo_pipeline_config import ship_settings
    settings, problems = ship_settings(repo, f"origin/{branch}")
    if problems:
        logger.info("ship_ci: %s [ship] settings fell back to the defaults: %s", repo.name,
                    "; ".join(problems)[:300])
    pinned = ship_policy.ci_command(repo)
    if pinned:
        # the person's own CI reader command (PUT /api/ship/ci-command) is the reader
        return dataclasses.replace(settings, ci=pinned)
    return settings if settings.ci == GITHUB_ACTIONS else None


# ── a job no runner picked up (not a code red) ──────────────────────────────

#: a job's conclusions that fail its run. One that never started (no step ran: GitHub found
#: no runner and cancelled it) is not a code result. The same rule as
#: .github/scripts/rerun-unstarted-jobs.sh, which reruns such a run's jobs (release-rerun.yml,
#: a bounded number of times): SHIP waits for a runner on exactly the jobs that rerun
#: would rerun, never on one it leaves for a person (tests/test_ship_ci.py holds the two to
#: the same conclusions). Once its reruns are spent, only a newer tip decides the sha; SHIP
#: reruns nothing itself
JOB_FAILED = ("failure", "cancelled", "timed_out")
#: a job's conclusions that fail nothing
_JOB_FINE = ("success", "skipped", "neutral")
#: other runs on the sha whose jobs are read for one a job passed in, and jobs a pending
#: sha names as waiting for a runner
MAX_DONOR_RUNS = 10
MAX_GAPS = 10
#: a job name as ``status`` may show it (CI text: any other shape is not shown)
_SAFE_JOB = re.compile(r"[A-Za-z0-9 ._()/,:+\[\]-]{1,120}")


def _ran(job: "ci_reader.CiJob") -> bool:
    return (job.status or "").lower() == "completed" and job.steps > 0


def _job_states(jobs: list) -> "dict[str, str]":
    """Each job name of one run (every attempt in *jobs*) -> its state:

    - ``failed``: the newest attempt that ran it (a step ran) did not pass; a rerun that
      never got a runner does not hide it. Also a conclusion SHIP does not take for a
      runner gap (never guessed one);
    - ``passed``: its newest attempt is fine (success, skipped, neutral);
    - ``covered``: its newest attempt never started (``JOB_FAILED``, no step), and an
      earlier attempt ran it and passed;
    - ``unstarted``: no attempt ever ran it, and its newest failed with no step run."""
    by_name: "dict[str, list]" = {}
    for j in jobs:
        by_name.setdefault(j.name, []).append(j)
    out = {}
    for name, rows in by_name.items():
        ran = [j for j in rows if _ran(j)]
        top_ran = max((j.attempt for j in ran), default=None)
        ran_ok = all((j.conclusion or "").lower() in _JOB_FINE for j in ran if j.attempt == top_ran)
        top = max(j.attempt for j in rows)
        last = [j for j in rows if j.attempt == top]
        if ran and not ran_ok:
            out[name] = "failed"
        elif all((j.conclusion or "").lower() in _JOB_FINE for j in last):
            out[name] = "passed"
        elif all((j.status or "").lower() == "completed" and j.steps == 0
                 and (j.conclusion or "").lower() in JOB_FAILED for j in last):
            out[name] = "covered" if ran else "unstarted"
        else:
            out[name] = "failed"
    return out


#: a workflow file as a run names it and ``_caller`` reads it at the commit
_WORKFLOW_FILE = re.compile(r"\.github/workflows/[A-Za-z0-9._-]{1,100}\.ya?ml")


def _caller(repo: Path, sha: str, caller: str, callee: str) -> Optional[str]:
    """The name GitHub prefixes the called jobs with (``<name> / <job>``) when workflow file
    *caller*, as committed at *sha*, has exactly one job that calls workflow file *callee*
    of the same repository (``uses: ./<callee>``): that job's ``name``, else its id. None
    when no job or more than one calls it (two calls' jobs could not be told apart),
    another job of the file is shown, or may be shown (a computed name), under the same
    name or one starting ``<name> / ``,
    the call runs a matrix or has a computed name (its prefix carries values), or the file
    cannot be read. The file is the repository's own content at the commit CI ran on."""
    if not (_WORKFLOW_FILE.fullmatch(caller) and _WORKFLOW_FILE.fullmatch(callee)) \
            or ".." in caller or ".." in callee:
        return None
    try:
        rc, text = ship_ledger._git(repo, "show", f"{sha}:{caller}", ok=(0, 128))
    except ship_ledger.LedgerError:
        return None
    if rc != 0:
        return None
    import yaml
    try:
        doc = yaml.safe_load(text)
    except yaml.YAMLError:
        return None
    jobs = doc.get("jobs") if isinstance(doc, dict) else None
    if not isinstance(jobs, dict):
        return None
    hits = [(jid, j) for jid, j in jobs.items() if isinstance(j, dict)
            and isinstance(j.get("uses"), str) and j["uses"].strip() == f"./{callee}"]
    if len(hits) != 1:
        return None
    jid, job = hits[0]
    name = job.get("name", jid)
    if not isinstance(jid, str) or not isinstance(name, str) or not name.strip() \
            or "${{" in name or job.get("strategy") is not None:
        return None
    # another job shown under the same name (or one named "<name> / ...") would make
    # "<name> / <job>" mean two jobs; a computed name is known only up to its first
    # expression, so it clashes when that literal start could still grow into either
    for oid, other in jobs.items():
        shown = other.get("name", oid) if isinstance(other, dict) else oid
        if oid == jid:
            continue
        if not isinstance(shown, str):
            return None
        start = shown.split("${{", 1)[0] if "${{" in shown else None
        if shown == name or shown.startswith(f"{name} / ") or (start is not None and (
                f"{name} / ".startswith(start) or start.startswith(f"{name} / "))):
            return None
    return name


def _stands_in(job: str, flow: "ci_reader.CiWorkflow", donor: str,
               dflow: "ci_reader.CiWorkflow", caller) -> bool:
    r"""Whether the job *donor* of a run of *dflow* is the job *job* of a run of *flow*: the
    same name in a run of the same workflow file, or exactly ``<caller> / <name>`` where
    ``<caller>`` is the one job of one workflow file that calls the other file
    (*caller*\ (caller file, called file) gives its name, ``_caller``). A job that only
    shares a name, or a suffix (another call's ``lint / test``, a job named ``smoke /
    test``), is never one."""
    if dflow.path == flow.path:
        return donor == job
    name = caller(dflow.path, flow.path)
    if name is not None and donor == f"{name} / {job}":
        return True
    name = caller(flow.path, dflow.path)
    return name is not None and job == f"{name} / {donor}"


def _passed_names(jobs: list) -> "set[str]":
    """The job names of a run that ran and passed (its newest attempt that ran them): a
    skipped job proves nothing."""
    return {n for n, st in _job_states(jobs).items() if st in ("passed", "covered")
            and any(j.name == n and _ran(j) for j in jobs)}


def _read(repo: Path, sha: str, settings) -> "tuple[ci_reader.CiResult, list]":
    """``ci_reader.read`` of *sha*, with each failed required run whose only failures are
    jobs no runner picked up taken for what it is: not a code red. Such a run counts as
    passed when every one of those jobs ran and passed in an earlier attempt of this run,
    or in another completed run on the same sha that is the same job (``_stands_in``: a
    run of the same workflow file, or exactly ``<caller> / <name>`` of the one job that
    calls this workflow file, or that this one's calls, as a reusable workflow); else it is
    still running, waiting for a runner.
    Returns (the result, the jobs still waiting for a runner as ``{job, run, workflow}``,
    empty unless the state is ``wait``). Concluded again over those runs, the result is
    passed or waiting; when it is still red or infra (another required run ran and
    failed), the reader's own result is returned unchanged, so the red's failed runs (and
    what ``rerun`` reruns) stay as they are. A run with any job that ran and failed, or
    whose jobs cannot be listed, is left as the reader said. GitHub Actions only: the
    command reader has no jobs."""
    res = ci_reader.read(repo, sha, settings)
    if res.state not in ("red", "infra") or getattr(settings, "ci", None) != GITHUB_ACTIONS:
        return res, []
    required = set(res.required)
    cache: "dict[tuple, Any]" = {}

    def ask(kind: str, run_id: Any):
        """``run_jobs`` / ``run_workflow`` of *run_id*, once per read; None when unknown."""
        if not isinstance(run_id, int) or isinstance(run_id, bool):
            return None
        if (kind, run_id) not in cache:
            try:
                cache[(kind, run_id)] = (ci_reader.run_jobs if kind == "jobs"
                                         else ci_reader.run_workflow)(repo, run_id)
            except (ci_reader.CiReadError, ValueError) as e:
                logger.info("ship_ci: the %s of run %s in %s are unknown (%s)", kind, run_id,
                            repo.name, str(e)[:160] if isinstance(e, ci_reader.CiReadError)
                            else type(e).__name__)
                cache[(kind, run_id)] = None
        return cache[(kind, run_id)]

    names: "dict[tuple, Optional[str]]" = {}

    def caller(caller_file: str, callee_file: str) -> Optional[str]:
        if (caller_file, callee_file) not in names:
            names[(caller_file, callee_file)] = _caller(repo, sha, caller_file, callee_file)
        return names[(caller_file, callee_file)]

    others = [r for r in res.runs if (r.status or "").lower() == "completed"]
    runs, gaps, changed = [], [], False
    for run in res.runs:
        if run.workflow not in required or not _failed(run):
            runs.append(run)
            continue
        listed = ask("jobs", run.id)
        states = _job_states(listed) if listed else {}
        unstarted = [n for n, st in states.items() if st == "unstarted"]
        if not any(st in ("unstarted", "covered") for st in states.values()) \
                or any(st == "failed" for st in states.values()):
            runs.append(run)              # it ran and failed (or nothing shows why): red
            continue
        waiting = list(unstarted)
        flow = ask("flow", run.id) if waiting else None
        # every other completed run on the sha, whatever its order: one that is the same
        # job may stand in for one that never started
        for other in others[:MAX_DONOR_RUNS + 1] if flow is not None else ():
            if not waiting:
                break
            if other.id == run.id:
                continue
            dflow = ask("flow", other.id)
            passed = _passed_names(ask("jobs", other.id) or []) if dflow is not None else set()
            waiting = [n for n in waiting
                       if not any(_stands_in(n, flow, d, dflow, caller) for d in passed)]
        changed = True
        if waiting:
            gaps += [{"job": n if _SAFE_JOB.fullmatch(n) else None, "run": run.id,
                      "workflow": run.workflow} for n in waiting]
            runs.append(dataclasses.replace(run, status="in_progress", conclusion=""))
        else:
            runs.append(dataclasses.replace(run, status="completed", conclusion="success"))
    if not changed:
        return res, []
    state = ci_reader.conclude(runs, list(res.required))
    if state in ("red", "infra"):
        return res, []                    # another run ran and failed: the reader's red
    problems = [f"job {g['job'] or '(unnamed)'} of run {g['run']} ({g['workflow']}) got no runner: "
                "it waits for one (release-rerun reruns it while its reruns last, or a newer "
                "tip decides)" for g in gaps[:5]] if state == "wait" else []
    return dataclasses.replace(res, state=state, runs=runs, problems=problems), \
        (gaps[:MAX_GAPS] if state == "wait" else [])


def _unred(repo: Path, branch: str, sha: str, res: "ci_reader.CiResult", settings,
           gaps: list) -> None:
    """The open red on *sha* was red only because jobs never got a runner (``_read``): the
    reds it had closed as newer open again, its landings no other open red holds go back to
    ``pushed``, the ledger's CI on *sha* waits (ship_engine's floor 5 no longer holds the
    line on it), then the red closes (``closed.by`` ``no_runner``) and *sha* waits again
    (pending, ``no_runner``), so nobody is woken about it. The ledger is written before the
    red closes: a stop in between leaves the red open, and its next re-read does the rest
    (a landing already ``pushed`` is left alone)."""
    rec = load_record(repo)
    x = rec["reds"].get(sha)
    if x is None or x.get("closed"):
        return
    reopen = [s for s, y in rec["reds"].items() if s != sha and y.get("branch") == branch
              and (y.get("closed") or {}).get("by") == "newer"
              and (y.get("closed") or {}).get("sha") == sha]
    held = {lg.get("id") for s, y in rec["reds"].items()
            if s != sha and y.get("branch") == branch and (not y.get("closed") or s in reopen)
            for lg in y.get("landings") or ()}
    back = [lg.get("id") for lg in x.get("landings") or () if lg.get("id") not in held]
    runs = _runs(res)
    led = {lg.get("id"): lg for lg in ship_ledger.load(repo).get("landings") or ()}
    for lid in back:
        if (led.get(lid) or {}).get("state") in ("red", "infra"):
            ship_ledger.set_state(repo, lid, "pushed", f"CI on {sha[:12]}: a job got no runner, "
                                  "not a code red")
    ship_ledger.record_ci(repo, sha, runs, "wait", branch=branch)
    now = _now()
    with _update(repo) as r:
        y = r["reds"].get(sha)
        if y is None or y.get("closed"):
            return
        y["closed"] = {"by": "no_runner", "sha": sha, "at": now}
        for s in reopen:
            if s in r["reds"]:
                r["reds"][s]["closed"] = None
        r["pending"][sha] = {"branch": branch, "since": now, "problems": [], "reads": 1,
                             "read_at": now}
    _note_wait(repo, branch, sha, runs, list(res.problems), gaps)


def _reread(repo: Path, branch: str, sha: str, settings) -> None:
    """Read CI on the open red *sha* again (module doc, "How a red closes"). A green is
    concluded (the red closes, its landings ship). A red or infra whose required runs have
    all completed is concluded as a new round only when its failed workflows differ, or it
    is a red where the record holds an infra; an infra never replaces a red (the ledger's
    red on *sha* is what holds ship_engine's floor 5, and an infra says nothing about the
    landings). Anything else (a rerun still running, wait, superseded, a reader that
    raises) only records when it was read. The red is read from the record, so one an
    earlier re-read of this pass closed (a newer sha's new round contains it) is not read."""
    red = load_record(repo)["reds"].get(sha) or {}
    if not red or red.get("closed"):
        return
    try:
        res, gaps = _read(repo, sha, settings)
    except Exception as e:  # noqa: BLE001 — the red stays as it is; read again later
        logger.warning("ship_ci: reading CI of the red %s in %s again failed (%s)", sha[:12],
                       repo.name, type(e).__name__)
        res, gaps = None, []
    if res is not None and res.state == "success":
        _conclude(repo, branch, sha, res, settings)
        return
    if res is not None and res.state == "wait" and gaps:
        # it was red only because a job never got a runner (a red recorded before the watch
        # told the two apart): not a code red, so it wakes nobody; the sha waits again
        _unred(repo, branch, sha, res, settings, gaps)
        return
    required = set(res.required) if res is not None else set()
    if res is not None and res.state in ("red", "infra") and not (
            res.state == "infra" and red.get("state") == "red") and all(
            (r.status or "").lower() == "completed" for r in res.runs if r.workflow in required):
        failed = sorted({r["workflow"] for r in _runs(res) if r["failed"]})
        if res.state != red.get("state") or failed != sorted(red.get("failed") or ()):
            _conclude(repo, branch, sha, res, settings)
            return
    with _update(repo) as r:
        x = r["reds"].get(sha)
        if x is not None and not x.get("closed"):
            x["reread_at"] = _now()


def _safe_url(url: Any) -> Optional[str]:
    return url if isinstance(url, str) and len(url) <= 700 and _SAFE_URL.fullmatch(url) else None


def _failed(run: "ci_reader.CiRun") -> bool:
    return (run.status or "").lower() == "completed" and \
        (run.conclusion or "").lower() not in ("success", "cancelled")


def _runs(res: "ci_reader.CiResult") -> list:
    """The runs as the record keeps them: a required workflow's name (repo config, never
    CI text: a run of another workflow is named by nothing), its id, a URL of plain
    shape, and whether it failed."""
    required = set(res.required)
    out = []
    for r in res.runs:
        if r.workflow not in required:
            continue
        out.append({"id": r.id if isinstance(r.id, int) and not isinstance(r.id, bool) else None,
                    "workflow": r.workflow, "url": _safe_url(r.url), "failed": _failed(r)})
    return out


def _note_wait(repo: Path, branch: str, sha: str, runs: list, problems: list,
               gaps: Optional[list] = None) -> None:
    """A pending sha that is still waiting: its first-seen time stays, its problems are
    the last read's (and ``no_runner``, the jobs that wait for a runner, ``_read``); the
    ledger shows it as waiting from the first read on."""
    first = False
    with _update(repo) as r:
        p = r["pending"].setdefault(sha, {"branch": branch, "since": _now(), "problems": [], "reads": 0})
        p["problems"] = [str(x)[:200] for x in problems][:5]
        if gaps:
            p["no_runner"] = list(gaps)[:MAX_GAPS]
        else:
            p.pop("no_runner", None)
        p["reads"] = int(p.get("reads") or 0) + 1
        p["read_at"] = _now()
        first = p["reads"] == 1
    if first:
        ship_ledger.record_ci(repo, sha, runs, "wait", branch=branch)


def _last_green(repo: Path, led: dict, red: str) -> Optional[str]:
    """The newest sha on *red*'s first-parent history (red itself excluded) whose CI
    shipped, else None."""
    greens = {s for s, c in (led.get("ci") or {}).items()
              if isinstance(c, dict) and c.get("state") == "shipped" and s != red}
    if not greens:
        return None
    for s in ship_ledger._git(repo, "rev-list", "--first-parent", red, "--")[1].split()[1:]:
        if s in greens:
            return s
    return None


def _range_rows(landings: list) -> list:
    """The landings of a red's range as a record names them."""
    return [{"id": lg["id"], "owner": lg.get("owner") or {}, "commits": len(lg.get("shas") or ()),
             "first": (lg.get("shas") or [""])[0], "last": (lg.get("shas") or [""])[-1]}
            for lg in landings]


def _conclude(repo: Path, branch: str, sha: str, res: "ci_reader.CiResult", settings) -> None:
    state = _LEDGER_STATE[res.state]
    runs = _runs(res)
    ship_ledger.record_ci(repo, sha, runs, state, branch=branch)
    rec = load_record(repo)
    if state == "superseded":
        with _update(repo) as r:
            r["pending"].pop(sha, None)
        return
    # what this result decides besides itself: older pending shas and open reds it contains
    others = [s for s, p in rec["pending"].items() if s != sha and p.get("branch") == branch]
    open_reds = [s for s, x in rec["reds"].items()
                 if s != sha and x.get("branch") == branch and not x.get("closed")]
    older = ship_ledger._contained(repo, others, sha) if others else set()
    covered = ship_ledger._contained(repo, open_reds, sha) if open_reds else set()
    now = _now()
    if state == "shipped":
        with _update(repo) as r:
            r["pending"].pop(sha, None)
            for s in older:
                r["pending"].pop(s, None)
                r["decided"][s] = sha
            red = r["reds"].get(sha)
            if red is not None and not red.get("closed"):
                red["closed"] = {"by": "green", "sha": sha, "at": now}
            for s in covered:
                r["reds"][s]["closed"] = {"by": "green", "sha": sha, "at": now}
        return
    led = ship_ledger.load(repo)
    last_green = _last_green(repo, led, sha)
    landings = ship_ledger.landings_in_range(led, last_green, sha)
    # an infra result says nothing about the landings: one already red stays red, and the
    # red it belongs to stays open (only a red or a green on a newer sha decides it)
    movable = ("landed", "pushed", "red", "infra") if state == "red" else ("landed", "pushed")
    for lg in landings:
        if lg.get("state") in movable and lg.get("state") != state:
            ship_ledger.set_state(repo, lg["id"], state, f"CI {state} on {sha[:12]}")
    if state == "infra":
        covered = {s for s in covered if rec["reds"][s].get("state") == "infra"}
    failed = sorted({r["workflow"] for r in runs if r["failed"]})
    with _update(repo) as r:
        prev = r["reds"].get(sha) or {}
        r["pending"].pop(sha, None)
        for s in older:
            r["pending"].pop(s, None)
            r["decided"][s] = sha
        for s in covered:
            r["reds"][s]["closed"] = {"by": "newer", "sha": sha, "at": now}
        r["reds"][sha] = {
            "branch": branch, "state": state, "at": now,
            "round": int(prev.get("round") or 0) + 1,
            "reader": settings.ci, "failed": failed, "runs": runs, "last_green": last_green,
            "landings": _range_rows(landings),
            "owners": [lg.get("owner") or {} for lg in landings],
            "tip_landing": landings[-1]["id"] if landings else None,
            "logs": [], "log_problems": [], "log_tries": 0, "log_round": 0,
            "in_flight": None, "closed": None,
            "reruns": prev.get("reruns") or [], "fixes": prev.get("fixes") or [],
            "reverts": prev.get("reverts") or [], "last_action": prev.get("last_action"),
        }
    _save_logs(repo, sha)


def _save_logs(repo: Path, sha: str) -> None:
    """Save the failed runs' logs of the red on *sha* (its current round) as files."""
    rec = load_record(repo)
    red = rec["reds"].get(sha)
    if not red or red.get("closed") or red.get("log_round") == red.get("round"):
        return
    ids = [r["id"] for r in red.get("runs") or () if r.get("failed") and r.get("id")][:MAX_LOGS]
    dest = _logs_dir(rec["key"], sha)
    paths, problems = [], []
    for run_id in ids:
        try:
            paths.append(str(ci_reader.failed_log(repo, run_id, dest)))
        except (ci_reader.CiReadError, ValueError, OSError) as e:
            problems.append(f"run {run_id}: {str(e)[:200] if isinstance(e, ci_reader.CiReadError) else type(e).__name__}")
    with _update(repo) as r:
        red = r["reds"].get(sha)
        if red is None:
            return
        red["logs"] = paths or red.get("logs") or []
        red["log_problems"] = problems
        red["log_tries"] = int(red.get("log_tries") or 0) + 1
        if not problems or red["log_tries"] >= MAX_LOG_TRIES:
            red["log_round"] = red.get("round")


def _retry_logs(repo: Path, branch: str) -> None:
    rec = load_record(repo)
    for sha, red in rec["reds"].items():
        if red.get("branch") == branch and not red.get("closed") \
                and red.get("log_round") != red.get("round") \
                and int(red.get("log_tries") or 0) < MAX_LOG_TRIES and red.get("log_tries"):
            _save_logs(repo, sha)


def _update_flight(repo: Path, branch: str) -> None:
    """Mark each open red of *branch* in flight while a pending pushed sha contains it."""
    rec = load_record(repo)
    reds = [s for s, x in rec["reds"].items() if x.get("branch") == branch and not x.get("closed")]
    if not reds:
        return
    now = _now()
    # a pending sha counts only while it is young: one whose CI never answers (gh signed
    # out, a push no workflow runs on) must not keep the red quiet for good
    pending = sorted(((s, p) for s, p in rec["pending"].items() if p.get("branch") == branch
                      and now - int(p.get("since") or now) < WAIT_SLOW_AFTER_S),
                     key=lambda sp: sp[1].get("since") or 0, reverse=True)
    flight: dict[str, Optional[str]] = {s: None for s in reds}
    for p, _ in pending:
        if p in flight:
            flight[p] = flight[p] or p                   # its own sha is on CI again
        for s in ship_ledger._contained(repo, [s for s in reds if s != p], p):
            flight[s] = flight[s] or p
    with _update(repo) as r:
        for s, p in flight.items():
            if s in r["reds"]:
                r["reds"][s]["in_flight"] = p


def _prune(repo: Path) -> None:
    rec = load_record(repo)
    now = _now()
    gone = [s for s, x in rec["reds"].items()
            if (x.get("closed") or {}).get("at") and now - int(x["closed"]["at"]) > RED_KEEP_S]
    over = len(rec["pending"]) > MAX_PENDING or len(rec["decided"]) > MAX_DECIDED
    if not gone and not over:
        return
    with _update(repo) as r:
        for s in gone:
            r["reds"].pop(s, None)
        if len(r["pending"]) > MAX_PENDING:
            keep = sorted(r["pending"], key=lambda s: r["pending"][s].get("since") or 0)[-MAX_PENDING:]
            r["pending"] = {s: r["pending"][s] for s in keep}
        if len(r["decided"]) > MAX_DECIDED:
            r["decided"] = dict(list(r["decided"].items())[-MAX_DECIDED:])
    for s in gone:
        shutil.rmtree(_logs_dir(rec["key"], s), ignore_errors=True)


# ── watched workflows: runs that belong to no push (module doc) ──────────────

#: (checkout, branch) -> (origin's tip, what ``_watched`` read there): once per tip
_WATCHED: "dict[tuple[str, str], tuple[str, Optional[tuple[str, ...]]]]" = {}
#: a run's conclusions that may be a code result; its jobs tell whether one is
_RUN_FAILED = ("failure", "timed_out")
#: failed runs one read asks the jobs of: a run no runner served is passed over for the next
MAX_FLOW_JOB_READS = 3


def _watched(repo: Path, branch: str, tip: str) -> "Optional[tuple[str, ...]]":
    """The workflow files watched as of origin's *tip*; None when that is not known (the
    table cannot be read, or its ``watch`` is malformed)."""
    from core.repo_pipeline_config import ship_settings
    kept = _WATCHED.get((str(repo), branch))
    if kept is None or kept[0] != tip:
        settings, problems = ship_settings(repo, tip)
        if problems:
            return None
        kept = _WATCHED[(str(repo), branch)] = (tip, settings.watch)
    return kept[1]


def _flows(rec: dict, branch: str) -> "dict[str, dict]":
    """Workflow file -> what the record holds of it on *branch* (a checkout can be bound on
    several branches: each has its own)."""
    rows = (rec.get("watch") or {}).get(branch)
    return rows if isinstance(rows, dict) else {}


def _flow_logs(key: str, branch: str, name: str) -> Path:
    from urllib.parse import quote
    return _logs_dir(key, f"watch-{quote(branch, safe='')}@{name}")


def _watch_flows(repo: Path, branch: str, tip: Optional[str]) -> None:
    """The watched workflows' part of a pass (module doc): forget the ones *branch* no
    longer watches, then read the one that is due and was read longest ago."""
    if not tip or ship_policy._synced_here():
        return
    names = _watched(repo, branch, tip)
    rec = load_record(repo)
    rows, now = _flows(rec, branch), _now()
    if names is None:
        names = tuple(rows)      # not known now: an open red is still read, so it can close
    gone = [n for n in rows if n not in names]
    if gone:
        with _update(repo) as r:
            for n in gone:
                _flows(r, branch).pop(n, None)
        for n in gone:
            shutil.rmtree(_flow_logs(rec["key"], branch, n), ignore_errors=True)
    read_at = {n: int((rows.get(n) or {}).get("read_at") or 0) for n in names}
    due = [n for n in names if now - read_at[n] >= WAIT_SLOW_EVERY_S]
    if due:
        _read_flow(repo, branch, min(due, key=read_at.__getitem__), rec)


def _ran_and_failed(jobs: list, since: int = 0) -> bool:
    """Whether a job of the run ran a step and failed in an attempt after *since*, by
    ``_job_states`` (a rerun that got no runner does not hide the failure before it). A job
    cancelled midway counts (a job stopped at its time limit) unless a job got no runner:
    that fails the run, and GitHub then cancels its siblings."""
    states = _job_states(jobs)
    failing = tuple(c for c in JOB_FAILED if c != "cancelled" or "unstarted" not in states.values())
    return any(states[j.name] == "failed" and _ran(j) and j.attempt > since
               and (j.conclusion or "").lower() in failing for j in jobs)


def _flow_verdict(repo: Path, runs: list, old: dict) -> "tuple[Optional[str], Any, bool]":
    """What *runs* (newest first) say beyond *old*, the record's row: (``green``, ``red`` or
    ``no_runner``, the run that says it), or (None, None) for nothing new; then whether the
    recorded run is being rerun.

    The newest run with a result decides, among those newer than the recorded one. A first
    attempt with no result (still going, cancelled, skipped, never started), or red only for
    jobs no runner picked up, is passed over. A rerun with no result hides the one its run
    had, so no older run is asked then. When none of them says anything, a newer attempt of
    the recorded run does: green closes it, a new failure is a new red, a rerun no runner
    served leaves it as it is, and one whose failures passed but for a job without a runner is
    no red any more."""
    had, tried, asked = int(old.get("run") or 0), int(old.get("attempt") or 0), 0

    def word(run) -> str:
        return run.conclusion.lower() if run.status.lower() == "completed" else ""

    for run in (r for r in runs if r.id > had):
        if word(run) == "success":
            return "green", run, False
        if word(run) in _RUN_FAILED:
            if asked >= MAX_FLOW_JOB_READS:
                break
            asked += 1
            if _ran_and_failed(ci_reader.run_jobs(repo, run.id)):
                return "red", run, False
        elif run.attempt > 1:
            break
    run = next((r for r in runs if r.id == had and r.attempt > tried), None)
    if run is None:
        return None, None, False
    if word(run) == "success":
        return "green", run, False
    if word(run) in _RUN_FAILED:
        jobs = ci_reader.run_jobs(repo, run.id)
        if _ran_and_failed(jobs, tried):
            return "red", run, False
        if "failed" not in _job_states(jobs).values():
            return "no_runner", run, False
    return None, None, run.status.lower() != "completed"


def _read_flow(repo: Path, branch: str, name: str, rec: dict) -> None:
    """Read watched workflow *name* once and record what is new (``_flow_verdict``)."""
    old = _flows(rec, branch).get(name) or {}
    new, problem, rerunning, runs, now = None, None, False, [], _now()
    try:
        runs = ci_reader.branch_runs(repo, name, branch)
        state, run, rerunning = _flow_verdict(repo, runs, old)
        if run is not None:
            # the newest green run up to this one; the record's when the listing goes back less far
            green = next((r.sha for r in runs if r.id <= run.id and r.status.lower() == "completed"
                          and r.conclusion.lower() == "success"), old.get("last_green"))
            new = {"state": state, "run": run.id, "attempt": run.attempt, "sha": run.sha, "at": now,
                   "last_green": green}
            if state == "red":
                new.update(url=_safe_url(run.url), landings=None, owners=[], logs=[], log_tries=0,
                           done=None)
    except Exception as e:  # noqa: BLE001 — nothing is concluded; read again later
        problem = str(e)[:200] if isinstance(e, ci_reader.CiReadError) else type(e).__name__
        logger.info("ship_ci: watched workflow %s of %s could not be read (%s)", name, repo.name,
                    problem)
    red = new or old
    late: "dict[str, Any]" = {}
    if red.get("state") == "red" and not red.get("done"):
        # what a red still lacks, looked for before it is recorded so its first wake has it
        if red.get("landings") is None:
            landings = _flow_range(repo, red.get("last_green"), red["sha"])
            if landings is not None:
                late.update(landings=landings, owners=[lg["owner"] for lg in landings])
        if not red.get("logs") and int(red.get("log_tries") or 0) < MAX_LOG_TRIES:
            late.update(logs=_flow_log(repo, _flow_logs(rec["key"], branch, name), red["run"],
                                       fresh=new is not None),
                        log_tries=int(red.get("log_tries") or 0) + 1)
    with _update(repo) as r:
        # the row as it is now: ``fixed`` may have closed the red meanwhile
        row = new or _flows(r, branch).get(name) or {}
        row.update(late, read_at=now, problem=problem, in_flight=rerunning)
        r.setdefault("watch", {}).setdefault(branch, {})[name] = row


def _flow_log(repo: Path, dest: Path, run_id: int, *, fresh: bool) -> "list[str]":
    """The saved log of a red run, [] when it cannot be saved. *dest* keeps one run's."""
    if fresh:
        shutil.rmtree(dest, ignore_errors=True)
    try:
        return [str(ci_reader.failed_log(repo, run_id, dest))]
    except (ci_reader.CiReadError, ValueError, OSError) as e:
        logger.info("ship_ci: the log of run %s in %s could not be saved (%s)", run_id, repo.name,
                    type(e).__name__)
        return []


def _flow_range(repo: Path, green: Optional[str], sha: str) -> "Optional[list[dict]]":
    """The landings in (*green*, *sha*] as a record names them; None when that is not known:
    no green run is known, or a commit is not in this checkout yet (looked at again on the
    next reads)."""
    if green is None:
        return None
    try:
        return _range_rows(ship_ledger.landings_in_range(ship_ledger.load(repo), green, sha))
    except ship_ledger.LedgerError as e:
        logger.info("ship_ci: the range of a watched run in %s is unknown (%s)", repo.name, e)
        return None


def _flow_facts() -> "list[dict]":
    """Each open red of a watched workflow, of every bound repo, as ``open_facts`` lists it
    (none on a machine that leaves them to the Host, ``_watch_flows``)."""
    if ship_policy._synced_here():
        return []
    # the checkout bound now, not the one the record was first written for
    return [{"kind": "watch", "repo": str(repo), "key": rec["key"],
             "branch": branch, "sha": _sha_or_none(x.get("sha")), "workflow": name,
             "run": x.get("run"), "attempt": x.get("attempt"), "url": _safe_url(x.get("url")),
             "last_green": x.get("last_green"), "owners": x.get("owners") or [],
             "landings": x.get("landings") or [], "range_known": x.get("landings") is not None,
             "logs": x.get("logs") or [], "missing": [], "in_flight": bool(x.get("in_flight")),
             "fingerprint": _fact_fp("watch", rec["key"], branch, name, str(x.get("run")),
                                     str(x.get("attempt")))}
            for repo, branch, rec in _records() for name, x in _flows(rec, branch).items()
            if x.get("state") == "red" and not x.get("done")]


# ── reds, and who takes them ────────────────────────────────────────────────

def fingerprint(key: str, sha: str, red: dict) -> str:
    """One change of a red: the repo, the red sha, the failed workflows, the conclusion and
    the round (a rerun that fails again is a new change)."""
    raw = json.dumps([key, sha, sorted(red.get("failed") or ()), red.get("state"),
                      int(red.get("round") or 0)])
    return hashlib.sha256(raw.encode()).hexdigest()[:24]


def _bound() -> "list[tuple[Path, str]]":
    """The bound repos and branches the reds are read for (ship_ledger.bound_repos; the
    seam tests pin)."""
    return ship_ledger.bound_repos()


def _records() -> "list[tuple[Path, str, dict]]":
    out = []
    for repo, branch in _bound():
        try:
            out.append((repo, branch, load_record(repo)))
        except Exception as e:  # noqa: BLE001 — one repo's record never hides the others
            logger.warning("ship_ci: the CI record of %s is unreadable (%s)", repo.name, type(e).__name__)
    return out


def open_reds() -> "list[dict]":
    """Every open red of every bound repo's branch: its record plus ``sha``, ``repo``,
    ``key`` and ``fingerprint``. Blocking (file reads)."""
    out = []
    for repo, branch, rec in _records():
        for sha, red in rec["reds"].items():
            if red.get("branch") != branch or red.get("closed"):
                continue
            out.append({**red, "sha": sha, "repo": rec.get("repo") or str(repo), "key": rec["key"],
                        "fingerprint": fingerprint(rec["key"], sha, red)})
    return out


def _session_ids() -> "Optional[list[str]]":
    """Every session the session table holds (read-only): [] when there is no database
    (no session exists), None when it cannot be read (not knowing is not "none": the
    callers decide nothing on it)."""
    import sqlite3
    from config import get_app_data_dir
    db = Path(get_app_data_dir()) / "data.db"
    if not db.exists():
        return []
    try:
        conn = sqlite3.connect(f"file:{db}?mode=ro", uri=True, timeout=5.0)
        try:
            return [str(r[0]) for r in conn.execute("SELECT id FROM sessions") if r and r[0]]
        finally:
            conn.close()
    except (OSError, sqlite3.Error) as e:
        logger.warning("ship_ci: the session table is unreadable (%s)", type(e).__name__)
        return None


def live_sessions() -> "Optional[dict[str, str]]":
    """Session key (the 12 hex a landing names) -> app session id, of every live session;
    None when the session table cannot be read."""
    from core.app_session_id import session_key, valid_app_session_id
    ids = _session_ids()
    if ids is None:
        return None
    return {session_key(s): s for s in ids if valid_app_session_id(s)}


def recipients(red: dict, live: "dict[str, str]") -> "tuple[str, list[str]]":
    """(role, app session ids) of who takes *red* now: ``owners`` (the live owners of its
    range's landings, for a red), ``steward`` (one session) or ``nobody``. A fact of
    ``open_facts`` (a divergence, a scan hold, a watched workflow's red) is taken the same way: its owners first."""
    owners_first = red.get("state") == "red" or red.get("kind") in FACT_KINDS
    owned = [o for o in red.get("owners") or () if isinstance(o, dict)
             and o.get("kind") != "outside" and o.get("session") in live]
    if owners_first and owned:
        keys = list(dict.fromkeys(o["session"] for o in owned))
        return "owners", [live[k] for k in keys]
    try:
        led = ship_ledger.load(red["repo"])
    except Exception as e:  # noqa: BLE001 — no ledger: only the range's owners could steward
        logger.debug("ship_ci: ledger of %s unreadable (%s)", red.get("repo"), type(e).__name__)
        led = {"landings": []}
    steward = ship_ledger.steward_for(led, owned, list(live))
    if steward and steward in live:
        return "steward", [live[steward]]
    return "nobody", []


# ── what SHIP recorded for an owner (design §5.2 floors 2 and 3) ─────────────

#: the facts ``open_facts`` lists besides the reds
FACT_KINDS = ("diverged", "scan", "watch")
#: saved scan outputs and missing programs one fact names at most
MAX_FACT_ITEMS = 5
#: the shape of a [ship] scan placeholder (``ship_engine._PLACEHOLDER``)
_PLACEHOLDER_WORD = re.compile(r"\{[a-z][a-z_]*\}")


def _fact_fp(*parts: str) -> str:
    return hashlib.sha256(json.dumps(["fact", *parts]).encode()).hexdigest()[:24]


def _sha_or_none(value: Any) -> Optional[str]:
    return value if isinstance(value, str) and _SHA.fullmatch(value) else None


def open_facts() -> "list[dict]":
    """The facts recorded for an owner to take. Two are SHIP's (core/ship_engine), of every
    bound repo whose ship grant is ``auto`` (with the grant off nothing ships, and nothing is
    woken about them):

    - ``diverged``: the last pass found origin moved elsewhere (``ship[<branch>].diverged``,
      floor 2). Its owners are those of the landings it keeps on this machine; one change is
      its origin tip (a rewritten origin: the local tip).
    - ``scan``: a landing held by an exposure scan (``hold.by == "scan"``, floor 3), a
      failing scan or a program missing here, whose commits the local branch still holds
      (``ship_ledger.on_branch``). Its owner is the landing's; one change is the
      hold's why (a new range, result or program). Its saved outputs and missing programs
      come from ``hold.facts`` (never from the why text).

    One is the CI watch's, whatever the grant, as for a red: ``watch``, a red run of a
    watched workflow (module doc; also ``workflow``, ``run``, ``attempt``, ``url``,
    ``last_green``, ``range_known``, ``in_flight``). Its owners are those of the landings between that workflow's last green
    run and the red one; one change is the run and its attempt.

    Each: ``kind``, ``repo``, ``key``, ``branch``, ``sha``, ``owners``, ``landings``,
    ``logs``, ``missing``, ``fingerprint`` (and ``origin`` / ``local`` / ``landing``); a
    scan fact also ``looked``, ``not_run`` (the failing scans that could not run,
    ``{scan, log}``) and ``found`` (the saved outputs of those that found something,
    ``ship_engine.scan_found``): ``not_run`` with no ``found`` is a hold whose every failing
    scan could not run. A hold recorded before ``not_run`` existed has none: a finding.
    Blocking (file reads; ``repo_key`` asks git for the origin URL)."""
    from core.ship_engine import scan_found
    out: "list[dict]" = []
    for repo, branch in _bound():
        try:
            if ship_policy.ship_grant(repo) != "auto":
                continue
            led = ship_ledger.load(repo)
            key = ship_ledger.repo_key(repo)
        except Exception as e:  # noqa: BLE001 — one repo's ledger never hides the others
            logger.warning("ship_ci: the ship facts of %s are unreadable (%s)", Path(str(repo)).name,
                           type(e).__name__)
            continue
        last = (led.get("ship") or {}).get(branch) or {}
        div = last.get("diverged")
        if last.get("outcome") == "diverged" and isinstance(div, dict):
            rows = [x for x in div.get("landings") or () if isinstance(x, dict) and x.get("id")]
            origin, local = _sha_or_none(div.get("origin")), _sha_or_none(div.get("local"))
            out.append({"kind": "diverged", "repo": str(repo), "key": key, "branch": branch,
                        "sha": origin, "origin": origin, "local": local,
                        "owners": [x.get("owner") or {} for x in rows],
                        "landings": [{"id": str(x["id"]), "owner": x.get("owner") or {}} for x in rows],
                        "logs": [], "missing": [],
                        "fingerprint": _fact_fp("diverged", key, branch, origin or f"rewritten:{local}")})
        held = [lg for lg in led.get("landings") or ()
                if lg.get("branch") == branch and lg.get("state") == "held" and not lg.get("on_remote")
                and (lg.get("hold") or {}).get("by") == "scan"]
        # a landing whose commits left the branch is never shipped: no fact about it
        for lg in ship_ledger.on_branch(repo, branch, held) if held else ():
            hold = lg.get("hold") or {}
            facts = hold.get("facts") if isinstance(hold.get("facts"), dict) else {}
            shas = lg.get("shas") or [""]
            out.append({"kind": "scan", "repo": str(repo), "key": key, "branch": branch,
                        "sha": _sha_or_none(lg.get("new")), "landing": lg.get("id"),
                        "owners": [lg.get("owner") or {}],
                        "landings": [{"id": lg.get("id"), "owner": lg.get("owner") or {},
                                      "commits": len(lg.get("shas") or ()),
                                      "first": shas[0], "last": shas[-1]}],
                        "logs": [p for p in facts.get("logs") or () if isinstance(p, str)][:MAX_FACT_ITEMS],
                        "missing": [m for m in facts.get("missing") or () if isinstance(m, str)][:MAX_FACT_ITEMS],
                        # [ship] scan placeholders this SHIP does not fill (ship_engine
                        # unknown_placeholders): the shape only, so a wake can name them
                        "unknown": [w for w in facts.get("unknown") or ()
                                    if isinstance(w, str) and _PLACEHOLDER_WORD.fullmatch(w)][:MAX_FACT_ITEMS],
                        "looked": [w for w in facts.get("looked") or () if isinstance(w, str)][:MAX_FACT_ITEMS],
                        # the failing scans that could not run, and the outputs of those that
                        # found something (decided on the whole lists, before the cut)
                        "not_run": [{"scan": str(x.get("scan") or ""),
                                     "log": x["log"] if isinstance(x.get("log"), str) else None}
                                    for x in facts.get("not_run") or ()
                                    if isinstance(x, dict)][:MAX_FACT_ITEMS],
                        "found": scan_found(facts)[:MAX_FACT_ITEMS],
                        "fingerprint": _fact_fp("scan", key, branch, str(lg.get("id")),
                                                str(hold.get("why") or ""))})
    return out + _flow_facts()


def _role(red: dict, session: Optional[str], person: bool, live: "dict[str, str]") -> Optional[str]:
    """How the caller stands to *red*: ``person``, ``owner`` (owns a landing in its
    range), ``steward``, or None."""
    from core.app_session_id import session_key, valid_app_session_id
    if person:
        return "person"
    if not session or not valid_app_session_id(session):
        return None
    key = session_key(session)
    if any(isinstance(o, dict) and o.get("kind") != "outside" and o.get("session") == key
           for o in red.get("owners") or ()):
        return "owner"
    role, ids = recipients(red, live)
    return "steward" if role == "steward" and session in ids else None


def _authorize(red: dict, session: Optional[str], person: bool) -> str:
    # an unreadable session table confirms no steward; an owner is still known by its key
    role = _role(red, session, person, live_sessions() or {})
    if role is None:
        raise ShipRefused("only a session that owns a landing in this red's range, its steward "
                          "or the person may act on it (`swarm_out ship status` shows who)")
    return role


def _is_repo(repo: Optional[str], path: Path) -> bool:
    """Whether the bound checkout *path* is the one *repo* names (its path; None: any).
    Compared by real path only: a path the caller gives is never run git in."""
    return repo is None or Path(os.path.realpath(os.path.expanduser(str(repo)))) == Path(path)


def _find_red(red_sha: Any, repo: Optional[str]) -> "tuple[Path, str, str, dict]":
    """(repo, branch, full sha, open red) for *red_sha* (a full sha or a unique prefix of
    at least 7 hex digits) among the bound repos (only the checkout *repo* when given)."""
    if not isinstance(red_sha, str) or not _HEX.fullmatch(red_sha):
        raise ShipError("--red takes a commit sha (7 to 64 hex digits)")
    want = red_sha.lower()
    hits = []
    for path, branch, rec in _records():
        if not _is_repo(repo, path):
            continue
        for sha, red in rec["reds"].items():
            if red.get("branch") == branch and sha.startswith(want):
                hits.append((path, branch, sha, {**red, "sha": sha, "repo": rec.get("repo") or str(path),
                                                 "key": rec["key"]}))
    if not hits:
        raise ShipError(f"no red {want[:12]} on a bound repository (`swarm_out ship status` lists them)")
    if len(hits) > 1:
        raise ShipError(f"{want[:12]} names more than one red: give more of the sha")
    path, branch, sha, red = hits[0]
    if red.get("closed"):
        how = red["closed"]
        raise ShipError(f"the red {sha[:12]} is closed ({how.get('by')} on {str(how.get('sha'))[:12]})")
    return path, branch, sha, red


def _why(why: Any, required: bool) -> Optional[str]:
    text = " ".join(str(why or "").split())[:ship_ledger.MAX_WHY_CHARS] or None
    if required and not text:
        raise ShipError("say why (--why): it is recorded with what you did")
    return text


def _key(session: Optional[str]) -> Optional[str]:
    from core.app_session_id import session_key, valid_app_session_id
    return session_key(session) if session and valid_app_session_id(session) else None


def _reruns_done(repo: Path, red: dict) -> int:
    tip = red.get("tip_landing")
    if tip:
        try:
            return ship_ledger.count(repo, tip, "rerun", 0)
        except ship_ledger.LedgerError:
            pass
    return len(red.get("reruns") or ())


def _fix_targets(red: dict, role: str, session: Optional[str]) -> "list[dict]":
    """The landings a fix round counts on: the owner's own in the range; for the steward
    or the person every landing in it."""
    if role == "owner":
        key = _key(session)
        return [lg for lg in red.get("landings") or ()
                if (lg.get("owner") or {}).get("kind") != "outside"
                and (lg.get("owner") or {}).get("session") == key]
    return list(red.get("landings") or ())


def _gh_rerun(repo: "str | Path", run_id: int) -> None:
    """The one seam that reruns CI: ``gh run rerun <id> --failed -R <origin>``, under
    ci_reader's process-group hang guard. Raises ShipError with gh's own first line."""
    slug, problem = ci_reader._gh_repo(repo)
    if slug is None:
        raise ShipError(problem)
    try:
        p = ci_reader._gh(["run", "rerun", str(int(run_id)), "--failed", "-R", slug],
                          timeout=ci_reader.GH_TIMEOUT_S)
    except subprocess.TimeoutExpired:
        raise ShipError(f"gh run rerun timed out after {ci_reader.GH_TIMEOUT_S}s") from None
    except (OSError, subprocess.SubprocessError) as e:
        raise ShipError(f"gh could not run ({type(e).__name__})") from None
    if p.returncode != 0:
        raise ShipError(f"gh run rerun exited {p.returncode}: {ci_reader._first_line(p.stderr)}")


def rerun(red_sha: str, *, session: Optional[str], person: bool, why: Any = None,
          repo: Optional[str] = None) -> dict:
    """Rerun the failed jobs of a red once (``MAX_RERUNS_PER_RED``; the person may rerun
    past it); its sha is pending
    again, so the next pass reads the new result. When gh reruns none of them (a run that
    was rerun outside SHIP and passed has nothing left to retry), CI on the red sha is read
    once more: green there closes the red (``closed`` in the answer) instead of an error."""
    text = _why(why, required=False)
    with _CMD_LOCK:
        path, branch, sha, red = _find_red(red_sha, repo)
        role = _authorize(red, session, person)
        if red.get("in_flight") == sha:
            raise ShipRefused(f"CI is already running again on {sha[:12]}")
        if red.get("reader") != GITHUB_ACTIONS:
            raise ShipError("this repository's CI is read by its CI reader command, not GitHub "
                            "Actions: rerun it in that CI")
        if role != "person" and _reruns_done(path, red) >= MAX_RERUNS_PER_RED:
            raise ShipRefused(f"the failed jobs of {sha[:12]} were rerun once already (at most "
                              f"{MAX_RERUNS_PER_RED} per red run): fix it forward or revert your landing")
        ids = [r["id"] for r in red.get("runs") or () if r.get("failed") and r.get("id")]
        if not ids:
            raise ShipError(f"the red {sha[:12]} names no failed run to rerun")
        ran, errors = [], []
        for run_id in ids:
            try:
                _gh_rerun(path, run_id)
                ran.append(run_id)
            except ShipError as e:
                errors.append(str(e))
        if not ran:
            closed = _green_now(path, branch, sha)
            if closed is not None:
                return {"ok": True, "red": sha, "rerun": [], "errors": errors, "closed": closed,
                        "note": f"CI on {sha[:12]} is green already (rerun outside SHIP): the "
                                "red is closed and its landings are shipped"}
            raise ShipError("; ".join(errors)[:600])
        if red.get("tip_landing"):
            ship_ledger.count(path, red["tip_landing"], "rerun", 1)
        ship_ledger.record_ci(path, sha, red.get("runs") or [], "wait", branch=branch)
        now = _now()
        with _update(path) as r:
            x = r["reds"].get(sha)
            if x is not None:
                x.setdefault("reruns", []).append({"at": now, "by": role, "session": _key(session),
                                                   "why": text, "runs": ran})
                x["in_flight"] = sha
                x["last_action"] = now
            r["pending"][sha] = {"branch": branch, "since": now, "problems": [], "reads": 1}
        return {"ok": True, "red": sha, "rerun": ran, "errors": errors}


def _green_now(repo: Path, branch: str, sha: str) -> Optional[dict]:
    """Read CI on the red *sha* once; when it is green, conclude it (the red closes) and
    return how it closed, else None (a reader that raises, or no reader that may run here,
    is None too)."""
    settings = _reader_settings(repo, branch)
    if settings is None:
        return None
    try:
        res, _gaps = _read(repo, sha, settings)
    except Exception as e:  # noqa: BLE001 — not known to be green: the rerun's error stands
        logger.warning("ship_ci: reading CI of the red %s in %s failed (%s)", sha[:12], repo.name,
                       type(e).__name__)
        return None
    if res.state != "success":
        return None
    _conclude(repo, branch, sha, res, settings)
    return (load_record(repo)["reds"].get(sha) or {}).get("closed")


def _flow_role(fact: dict, session: Optional[str], person: bool, live: "dict[str, str]") -> Optional[str]:
    """``_role`` for a watched workflow's red; besides, ``steward`` for a session woken about
    it (who the steward is moves with every landing, and it was told to close the run), and
    ``swarm`` for the Swarm Out session, which a Needs You item no owner takes is sent to
    (core/attention_auto)."""
    role = _role(fact, session, person, live)
    if role is None and session:
        from core import swarm_hub, swarm_out_wake
        if session in swarm_out_wake.ship_woken(fact["fingerprint"]):
            return "steward"
        try:
            role = "swarm" if swarm_hub.find() == session else None
        except OSError as e:
            logger.warning("ship_ci: the Swarm Out session could not be told (%s)", type(e).__name__)
    return role


def _flow_fixed(run: str, landing_id: Optional[str], *, session: Optional[str], person: bool,
                why: Optional[str], repo: Optional[str]) -> Optional[dict]:
    """``fixed`` on a watched workflow's open red, named by its run id: it closes, and that
    run and attempt wake nobody again. One that closed already says so. None when *run* is
    no recorded run of a watched workflow."""
    for x in _flow_facts():
        if str(x["run"]) != run or not _is_repo(repo, Path(x["repo"])):
            continue
        role = _flow_role(x, session, person, live_sessions() or {})
        if role is None:
            raise ShipRefused("only a session that owns a landing in this run's range, its steward, "
                              "the Swarm Out session or the person may close it (`swarm_out ship "
                              "status` shows who)")
        path = Path(x["repo"])
        if landing_id is not None and not any(
                lg.get("id") == landing_id for lg in ship_ledger.load(path)["landings"]):
            raise ShipError(f"no landing {str(landing_id)[:40]!r} in the ledger yet: leave "
                            "--landing out and say in --why what you landed")
        with _update(path) as r:
            row = _flows(r, x["branch"]).get(x["workflow"]) or {}
            if (row.get("run"), row.get("attempt")) != (x["run"], x["attempt"]):
                raise ShipError(f"run {run} was rerun or a newer run concluded meanwhile "
                                "(`swarm_out ship status` shows it)")
            row["done"] = {"at": _now(), "by": role, "session": _key(session), "why": why,
                           "landing": landing_id}
        return {"ok": True, "run": x["run"], "workflow": x["workflow"], "closed": True}
    for path, branch, rec in _records():
        for name, row in _flows(rec, branch).items() if _is_repo(repo, path) else ():
            if str(row.get("run")) == run and (row.get("state") != "red" or row.get("done")):
                return {"ok": True, "run": row["run"], "workflow": name, "closed": True,
                        "note": f"run {run} is closed already"}
    return None


def fixed(red_sha: str, landing_id: Optional[str] = None, *, session: Optional[str], person: bool, why: Any,
          repo: Optional[str] = None) -> dict:
    """Record that *landing_id* (a landing above the red) is its fix: one fix round on each
    landing it counts on (``_fix_targets``), at most ``MAX_FIX_ROUNDS`` each for an agent
    (the person records a fix past it). *red_sha* may be the run id of a watched workflow's
    red instead (``_flow_fixed``): no landing is needed then, and nothing is counted."""
    text = _why(why, required=True)
    with _CMD_LOCK:
        done = _flow_fixed(str(red_sha), landing_id, session=session, person=person, why=text, repo=repo)
        if done is not None:
            return done
        if not landing_id:
            raise ShipError(f"{str(red_sha)[:12]} is no recorded run of a watched workflow "
                            "(`swarm_out ship status` lists them; a newer run may have replaced "
                            "it), and the fix of a red commit needs its landing (--landing)")
        path, _branch, sha, red = _find_red(red_sha, repo)
        role = _authorize(red, session, person)
        led = ship_ledger.load(path)
        fix = next((lg for lg in led["landings"] if lg.get("id") == landing_id), None)
        if fix is None:
            raise ShipError(f"no landing {str(landing_id)[:40]!r} in the ledger yet: it is there "
                            "from the ledger pass after it lands")
        if any(lg["id"] == landing_id for lg in red.get("landings") or ()) or \
                ship_ledger._contained(path, [fix["new"]], sha):
            raise ShipError(f"landing {landing_id} is part of the red {sha[:12]}, not its fix")
        if any(f.get("landing") == landing_id for f in red.get("fixes") or ()):
            raise ShipError(f"landing {landing_id} is already recorded as a fix of {sha[:12]}")
        targets = _fix_targets(red, role, session)
        for t in targets if role != "person" else ():
            if ship_ledger.count(path, t["id"], "fix", 0) >= MAX_FIX_ROUNDS:
                raise ShipRefused(f"landing {t['id']} has had its {MAX_FIX_ROUNDS} fix rounds: revert it "
                                  f"(`swarm_out ship reverted --red {sha[:12]} --commit <sha> --why <w>`)")
        rounds = {t["id"]: ship_ledger.count(path, t["id"], "fix", 1) for t in targets}
        now = _now()
        with _update(path) as r:
            x = r["reds"].get(sha)
            if x is not None:
                x.setdefault("fixes", []).append({"at": now, "by": role, "session": _key(session),
                                                  "landing": landing_id, "why": text, "rounds": rounds})
                x["last_action"] = now
        # the same record SHIP's stop-the-line floor reads (core/ship_engine floor 5): one
        # fix, one record, whichever station asks
        ship_ledger.mark_fix(path, landing_id, sha)
        return {"ok": True, "red": sha, "fix": landing_id, "rounds": rounds}


def reverted(red_sha: str, commit: str, *, session: Optional[str], person: bool, why: Any,
             repo: Optional[str] = None) -> dict:
    """Record a commit above the red that reverts (part of) it."""
    text = _why(why, required=True)
    with _CMD_LOCK:
        path, _branch, sha, red = _find_red(red_sha, repo)
        role = _authorize(red, session, person)
        if not isinstance(commit, str) or not _HEX.fullmatch(commit):
            raise ShipError("--commit takes a commit sha (7 to 64 hex digits)")
        rc, out = ship_ledger._git(path, "rev-parse", "--verify", "--quiet", f"{commit.lower()}^{{commit}}",
                                   ok=(0, 1, 128))
        full = out.strip()
        if rc != 0 or not _SHA.fullmatch(full):
            raise ShipError(f"{commit[:12]} is not a commit of {path.name}")
        if ship_ledger._contained(path, [full], sha):
            raise ShipError(f"{full[:12]} is part of the red {sha[:12]}, not a revert of it")
        now = _now()
        with _update(path) as r:
            x = r["reds"].get(sha)
            if x is not None:
                x.setdefault("reverts", []).append({"at": now, "by": role, "session": _key(session),
                                                    "commit": full, "why": text})
                x["last_action"] = now
        return {"ok": True, "red": sha, "revert": full}


# ── status ───────────────────────────────────────────────────────────────────

def _landing_row(lg: dict) -> dict:
    shas = lg.get("shas") or [""]
    owner = lg.get("owner") or {}
    return {"id": lg.get("id"), "state": lg.get("state"),
            "owner": {"kind": owner.get("kind"), "id": owner.get("id"), "session": owner.get("session")},
            "commits": len(lg.get("shas") or ()), "first": shas[0][:12], "last": shas[-1][:12],
            "on_remote": bool(lg.get("on_remote")), "counts": lg.get("counts") or {},
            "left_branch": bool(lg.get("left_branch"))}


def status(repo: Optional[str] = None, *, session: Optional[str], person: bool) -> dict:
    """Each bound repo's ledger (its landings that are not shipped yet, newest first, as
    ``ship_ledger.unshipped`` says, each with ``left_branch``; ``counts``: those per state,
    except the ones that left the branch with their change not on origin, counted as
    ``left_branch`` only, plus ``shipped``), its open reds with their range, owners,
    steward, saved logs and what the caller and each owner may still do, its watched
    workflows (``watch``: each one's last result, or why it could not be read; an open red
    with its range, who takes it and its saved log), and the pushed
    shas waiting on CI (``waiting``: ``runner`` when jobs wait for a runner, named in
    ``no_runner``, else ``ci``)."""
    from core.app_session_id import session_key as _sk
    live = live_sessions() or {}
    now = _now()
    flow_facts = {(x["key"], x["branch"], x["workflow"]): x for x in _flow_facts()}
    repos = []
    for path, branch, rec in _records():
        if not _is_repo(repo, path):
            continue
        led = ship_ledger.load(path)
        mine = [lg for lg in led.get("landings") or () if lg.get("branch") == branch]
        open_ = ship_ledger.unshipped(path, branch, mine)
        counts: dict[str, int] = {}
        for lg in open_:
            word = "left_branch" if lg["left_branch"] else (lg.get("state") or "?")
            counts[word] = counts.get(word, 0) + 1
        shipped = sum(1 for lg in mine if lg.get("state") == "shipped")
        if shipped:
            counts["shipped"] = shipped
        by_id = {lg.get("id"): lg for lg in mine}
        reds = []
        for sha, red in rec["reds"].items():
            if red.get("branch") != branch or red.get("closed"):
                continue
            full = {**red, "sha": sha, "repo": rec.get("repo") or str(path), "key": rec["key"]}
            role, ids = recipients(full, live)
            you = _role(full, session, person, live)
            reruns_left = max(0, MAX_RERUNS_PER_RED - _reruns_done(path, full))
            rows = []
            for lg in red.get("landings") or ():
                fix_n = int(((by_id.get(lg["id"]) or {}).get("counts") or {}).get("fix") or 0)
                owner = lg.get("owner") or {}
                rows.append({"id": lg["id"], "owner": {"kind": owner.get("kind"), "id": owner.get("id"),
                                                       "session": owner.get("session"),
                                                       "live": owner.get("session") in live},
                             "commits": lg.get("commits"), "first": str(lg.get("first"))[:12],
                             "last": str(lg.get("last"))[:12],
                             "state": (by_id.get(lg["id"]) or {}).get("state"),
                             "fix_rounds_left": max(0, MAX_FIX_ROUNDS - fix_n)})
            may: list[str] = []
            if you is not None:
                if reruns_left and red.get("reader") == GITHUB_ACTIONS and red.get("in_flight") != sha \
                        and any(r.get("failed") and r.get("id") for r in red.get("runs") or ()):
                    may.append("rerun")
                targets = {t["id"] for t in _fix_targets(full, you, session)}
                if any(r["fix_rounds_left"] for r in rows if r["id"] in targets):
                    may.append("fixed")
                may.append("reverted")
            reds.append({"sha": sha, "state": red.get("state"), "round": red.get("round"),
                         "failed": red.get("failed"), "runs": red.get("runs"),
                         "last_green": red.get("last_green"), "landings": rows,
                         "role": role, "woken": [_sk(i) for i in ids], "you": you, "may": may,
                         "reruns_left": reruns_left, "in_flight": red.get("in_flight"),
                         "logs": red.get("logs") or [], "log_problems": red.get("log_problems") or [],
                         "reruns": red.get("reruns") or [], "fixes": red.get("fixes") or [],
                         "reverts": red.get("reverts") or [], "at": red.get("at")})
        pending = [{"sha": s, "since": p.get("since"), "age_s": max(0, now - int(p.get("since") or now)),
                    "problems": p.get("problems") or [],
                    "waiting": "runner" if p.get("no_runner") else "ci",
                    "no_runner": p.get("no_runner") or []}
                   for s, p in rec["pending"].items() if p.get("branch") == branch]
        watch = []
        for name, x in _flows(rec, branch).items():
            row = {"workflow": name, "state": x.get("state"), "run": x.get("run"),
                   "attempt": x.get("attempt"), "sha": x.get("sha"), "at": x.get("at"),
                   "read_at": x.get("read_at"), "problem": x.get("problem"), "open": False,
                   "done": x.get("done")}
            fact = flow_facts.get((rec["key"], branch, name))
            if fact is not None:
                role, ids = recipients(fact, live)
                you = _flow_role(fact, session, person, live)
                row.update(open=True, url=fact["url"], last_green=fact["last_green"],
                           landings=fact["landings"], range_known=fact["range_known"],
                           in_flight=fact["in_flight"], logs=fact["logs"], role=role,
                           woken=[_sk(i) for i in ids], you=you, may=["fixed"] if you else [])
            watch.append(row)
        repos.append({"repo": str(path), "branch": branch, "key": rec["key"], "watch": watch,
                      "remote": ship_ledger._remote_tip(path, branch), "counts": counts,
                      "landings": [_landing_row(lg) for lg in reversed(open_)][:30],
                      "reds": reds, "pending": pending})
    return {"ok": True, "repos": repos,
            "limits": {"reruns_per_red": MAX_RERUNS_PER_RED, "fix_rounds_per_landing": MAX_FIX_ROUNDS}}
