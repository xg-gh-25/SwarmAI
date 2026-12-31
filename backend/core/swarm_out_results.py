"""What a dispatched Swarm Out run ended with, fetched from its Hive and kept here.

Design: docs/design/2026-10-28-swarm-out-run-results.md §4.2–§4.5. The Host reads the
run's session from the Hive's own messages API (``/api/chat/sessions/{id}/messages``,
the last ``FETCH_TURNS`` user turns, each whole, with the previous ETag), turns the
blocks the Hive persisted into one result (``summarize``) and keeps it in
``state/swarm-out/results/<dispatch_id>.json``. A Hive may be stopped or deleted
later; the kept file is then the only copy, so nothing here deletes one.

Everything read from a Hive is data: each field is checked for type and length and a
field that is not as expected is dropped and counted (``dropped``). ``public`` builds
the ``/runs`` copy, which the CLI prints and the local agent reads, from an allowlist
of enums, numbers, shas and accepted repository names: no text the Hive's agent wrote
gets in. The whole record is served to the panel (``/runs/{id}/result``).

- ``summarize(messages, has_more)`` — pure: the result of one run.
- ``load(dispatch_id)`` / ``save(record)`` — the kept record (atomic write).
- ``fetch(row)``   — check the Hive once (async; never raises).
- ``attach(rows, status_of)`` — add each row's kept result, start the checks due.
- ``spend_of(dispatch_ids)`` — each run's spend in the usage ledger (sync, read-only).
- ``public(record, declared, agent, spend)`` — the record as ``/runs`` carries it.

Tokens and cost come from the usage ledger (core/usage_accounting, the platform's one
definition of spend), whose rows for a dispatched session the host pulls from its Hive
(core/usage_hive_sync, tied to the dispatch). The record's own figures are the
fallback until those rows arrive: its cost is the CLI's process total (sub-agents
included) but its tokens are the CLI result's ``usage``, the main conversation only,
so a run that started sub-agents used more; such tokens are marked ``tokens_partial``.
"""
from __future__ import annotations

import asyncio
import functools
import json
import logging
import math
import os
import re
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Optional

from core.command_wrappers import MAX_LINE_CHARS, commands_in
from core.turn_outcome import turn_costs

logger = logging.getLogger(__name__)

#: user turns read per check (the messages API's ``turns`` page, each turn whole)
FETCH_TURNS = 20
#: a run stopped this recently is checked on every poll (the panel's recent window)
RECENT_S = 24 * 3600
#: checks running at once, across all Hives
MAX_CONCURRENT_CHECKS = 2
#: a bound repo's changed files the summary lists (``files_total`` says how many in all)
MAX_DELIVERABLES = 50
MAX_TOOL_NAMES = 20
#: rounds ``public`` carries (the latest); ``turns`` counts them all
MAX_SPANS = 50
#: bumped whenever ``summarize`` changes what it derives: a kept result of another
#: version is fetched again in full (no ETag), so it is re-summarised instead of
#: staying as the older rules made it
SUMMARY_VERSION = 21

DISPATCH_ID_RE = re.compile(r"so_[0-9a-f]{12}")
_SHA_RE = re.compile(r"[0-9a-f]{7,64}")
#: a pipeline run id (core/run_protocol: ``run_`` and 8 hex): the one Hive-reported id
#: /runs carries, by its shape (the host agent names a Hive run by it)
_RUN_ID_RE = re.compile(r"run_[0-9a-f]{8}")
_NAME_RE = re.compile(r"[A-Za-z0-9_.:-]{1,64}")

#: ``daemon_stopped``: the Hive's daemon died while the turn ran and recorded so when it
#: started again (core/hive_boot): final, unlike ``no_record``, which an older Hive leaves
ENDED = ("completed", "turn_limit", "error", "crashed", "paused", "no_terminal", "stopped",
         "restarted", "superseded", "gave_up", "no_record", "daemon_stopped")
_NOTICE_REASONS = ("restarted", "superseded", "gave_up")
_VERDICTS = ("PASS", "WARN", "BLOCK", "NA", "N/A", "PENDING")


# ── field checks ──────────────────────────────────────────────────────────────

class _Drops:
    def __init__(self) -> None:
        self.n = 0

    def s(self, v: Any, n: int) -> Optional[str]:
        if v is None:
            return None
        if not isinstance(v, str):
            self.n += 1
            return None
        return v[:n]

    def i(self, v: Any) -> Optional[int]:
        if v is None:
            return None
        if isinstance(v, bool) or not isinstance(v, int) or v < 0:
            self.n += 1
            return None
        return v


def _blocks(row: Any) -> list[dict]:
    content = row.get("content") if isinstance(row, dict) else None
    return [b for b in content if isinstance(b, dict)] if isinstance(content, list) else []


#: how many changed files / open findings of a run's review a result keeps
MAX_REVIEW_ROWS = 60


def _review_left(summary: dict, d: _Drops) -> dict[str, Any]:
    """What the run's end block says no reviewer saw or closed (core/pipeline_stage_events
    ``_review_left``): ``unreviewed`` (each file changed after the last reviewed tree, with
    its lines), ``open_findings`` (each finding left open, with its severity), how many
    there are of each, and ``closed_unjudged`` (each finding closed by a test no expert
    judged). Keys absent for a Hive whose version does not say."""
    if not isinstance(summary.get("openFindings"), list):
        return {}
    def findings(rows: Any) -> list[dict[str, Any]]:
        return [{"severity": row["severity"], "kind": d.s(row.get("kind"), 30),
                 "file": d.s(row.get("file"), 400), "line": d.i(row.get("line")),
                 "claim": d.s(row.get("claim"), 2000)}
                for row in (rows if isinstance(rows, list) else [])
                if isinstance(row, dict) and row.get("severity") in _SEVERITIES]
    changed, found = [], findings(summary["openFindings"])
    for row in summary.get("unreviewed") if isinstance(summary.get("unreviewed"), list) else []:
        if isinstance(row, dict) and isinstance(row.get("path"), str):
            lines = [x[:24] for x in row.get("lines") or [] if isinstance(x, str)] \
                if isinstance(row.get("lines"), list) else []
            changed.append({"repo": d.s(row.get("repo"), 100), "path": d.s(row["path"], 400),
                            "lines": lines, "added": d.i(row.get("added")),
                            "deleted": d.i(row.get("deleted")), "dropped": d.i(row.get("dropped"))})
    out = {"unreviewed": changed[:MAX_REVIEW_ROWS],
           "unreviewed_total": max(d.i(summary.get("unreviewedTotal")) or 0, len(changed)),
           "open_findings": found[:MAX_REVIEW_ROWS],
           "open_findings_total": max(d.i(summary.get("openFindingsTotal")) or 0, len(found)),
           "closed_unjudged": findings(summary.get("closedUnjudged"))[:MAX_REVIEW_ROWS]}
    if summary.get("unreviewedUnknown"):
        out["unreviewed_unknown"] = d.s(summary["unreviewedUnknown"], 300)
    return out


_SEVERITIES = ("CRITICAL", "HIGH", "MEDIUM", "LOW")


def _repo_fact(f: Any, d: _Drops) -> Optional[dict]:
    if not isinstance(f, dict):
        d.n += 1
        return None
    files = []
    for x in (f.get("files") or [])[:MAX_DELIVERABLES] if isinstance(f.get("files"), list) else []:
        if isinstance(x, dict) and isinstance(x.get("path"), str):
            files.append({"path": x["path"][:300], "added": d.i(x.get("added")),
                          "deleted": d.i(x.get("deleted"))})
    commits = [c for c in (f.get("commits") or []) if isinstance(c, str) and _SHA_RE.fullmatch(c)] \
        if isinstance(f.get("commits"), list) else []
    pushed = f.get("pushed") if f.get("pushed") in ("yes", "no", "nothing_to_push", "unknown") else "unknown"
    present = f.get("present") if isinstance(f.get("present"), bool) else None
    om = f.get("origin_matches") if isinstance(f.get("origin_matches"), bool) else None
    return {"url": d.s(f.get("url"), 300), "ref": d.s(f.get("ref"), 100), "dir": d.s(f.get("dir"), 300),
            "present": present, "origin_matches": om,
            "base": f["base"] if isinstance(f.get("base"), str) and _SHA_RE.fullmatch(f["base"]) else None,
            "head": f["head"] if isinstance(f.get("head"), str) and _SHA_RE.fullmatch(f["head"]) else None,
            "commits": commits[:20], "commits_total": d.i(f.get("commits_total")) or 0,
            "files": files, "files_total": d.i(f.get("files_total")) or 0,
            "added": d.i(f.get("added")) or 0, "deleted": d.i(f.get("deleted")) or 0,
            "untracked": d.i(f.get("untracked")) or 0, "pushed": pushed,
            "error": d.s(f.get("error"), 200), "bundle": _bundle_fact(f.get("bundle")),
            # why the task could not fetch its upstream there (core/task_upstream): its
            # commits came back on the commit they started from
            **({"upstream_error": d.s(f["upstream_error"], 200)} if f.get("upstream_error") else {})}


def _bundle_fact(b: Any) -> Optional[dict]:
    """A Hive bundle's key, sha256 and size (core/hive_bundle), or its error as one of
    the fixed texts; None when there is none."""
    from core import hive_bundle
    if not isinstance(b, dict) or not isinstance(b.get("key"), str) or not hive_bundle.KEY_RE.fullmatch(b["key"]):
        return None
    if b.get("error") is not None:
        err = b["error"] if b["error"] in (hive_bundle.ERR_TOO_LARGE, hive_bundle.ERR_FAILED,
                                           hive_bundle.ERR_MOVED) else hive_bundle.ERR_FAILED
        return {"key": b["key"], "error": err}
    sha, size = b.get("sha256"), b.get("size")
    if not isinstance(sha, str) or not re.fullmatch(r"[0-9a-f]{64}", sha) or not isinstance(size, int) \
            or isinstance(size, bool) or not 0 < size <= hive_bundle.MAX_BUNDLE_BYTES:
        return None
    seq = b.get("seq")
    return {"key": b["key"], "sha256": sha, "size": size,
            # the run-record entry it was sealed as (core/hive_records), on a Hive that keeps one
            **({"seq": seq} if isinstance(seq, int) and not isinstance(seq, bool) and seq > 0 else {})}


# ── summarize ─────────────────────────────────────────────────────────────────

_THUMB_RE = re.compile(r"[A-Za-z0-9+/]{1,80000}={0,2}")


def _look_fact(blocks: list[dict], d: _Drops) -> Optional[dict]:
    """What was seen of the pages the run made (its ``turn_look`` blocks, core/turn_look): each
    page's latest entry, field by field; None when it says nothing of any page. A page seen in
    one round and not looked at again after a later change keeps what was seen, as changed since."""
    from core.first_look import CHECKS, REASONS
    from core.look_facts import MAX_PAGES
    pages: dict[str, dict] = {}
    page_for: Optional[bool] = None
    for b in blocks:
        if b.get("type") != "turn_look":
            continue
        page_for = b["page_for"] if isinstance(b.get("page_for"), bool) else page_for
        for p in b.get("pages") or [] if isinstance(b.get("pages"), list) else []:
            name = d.s(p.get("page"), 300) if isinstance(p, dict) else None
            if not name:
                continue
            reason = p.get("reason") if p.get("reason") in REASONS else "error"
            if p.get("looked") is not True:
                if pages.get(name, {}).get("looked"):
                    pages[name] = {**pages[name], "changed_since": True}
                else:
                    pages[name] = {"page": name, "looked": False, "reason": reason, "more": d.i(p.get("more")) or 0}
                continue
            found = [{"check": f["check"], "severity": "HIGH" if f.get("severity") == "HIGH" else "MEDIUM",
                      "fixed": f.get("fixed") is True,
                      **{k: d.s(f.get(k), 2000) or "" for k in ("place", "what", "fix")}}
                     for f in p.get("findings") or [] if isinstance(f, dict) and f.get("check") in CHECKS]
            thumb = p.get("thumb")
            pages[name] = {"page": name, "looked": True, "findings": found[:2 * len(CHECKS)],
                           "serious": sum(f["severity"] == "HIGH" for f in found),
                           "fixed": sum(f["fixed"] for f in found),
                           **({"changed_since": True} if p.get("changed_since") is True else {}),
                           **({"thumb": thumb} if isinstance(thumb, str) and _THUMB_RE.fullmatch(thumb) else {})}
    return {"pages": list(pages.values())[:MAX_PAGES], "page_for": page_for} if pages else None


def _public_look(look: Any) -> Optional[dict]:
    """``look`` for the CLI and the run's own page: counts, this host's own words for them, never a
    page's name or a finding (``read`` has those)."""
    if not isinstance(look, dict) or not look.get("pages"):
        return None
    from core.first_look import REASONS
    from core.look_facts import line
    pages = [{"looked": p.get("looked") is True, "serious": _int(p.get("serious")), "fixed": _int(p.get("fixed")),
              "changed_since": p.get("changed_since") is True, "more": _int(p.get("more")),
              "reason": _one_of(p.get("reason"), REASONS)} for p in look["pages"] if isinstance(p, dict)]
    page_for = look.get("page_for") if isinstance(look.get("page_for"), bool) else None
    return {"line": line(pages, page_for), "pages": len(pages), "looked": sum(p["looked"] for p in pages),
            "serious": sum(p["serious"] for p in pages), "fixed": sum(p["fixed"] for p in pages),
            "page_for": page_for}


def _is_turn_start(row: dict) -> bool:
    """A user row that starts a turn: not a steer, which the running turn reads
    mid-way (``metadata.steer`` / ``metadata.steered``, core/session_pending); the
    turn's one outcome may land after it."""
    if row.get("role") != "user":
        return False
    meta = row.get("metadata")
    return not (isinstance(meta, dict) and ("steered" in meta or "steer" in meta))


#: what the Host can say about a required check: it saw it run, saw it error, saw it run
#: with no result, or saw no record of it (``not_seen``). Never "not run": a check run in
#: a shell loop, a script or a target is not seen, and a Host that says "not run" for it
#: says something false (design 2026-10-31-swarm-out-agent-owns-its-runs §2.7).
#: ``pre_existing``: it errored, and the Hive's record says the same check, run once more
#: on the commit the run started from (for a correction round that starts at an earlier
#: round's tip, still round 1's start, or its equivalent on a rewritten branch:
#: core/hive_workspace ``base_clone``), errored there
#: too with the same exit code
#: (scripts/task_checks ``base_exit``): a failure the base already had, which does not
#: stop an agent landing (core/swarm_out_actor ``land_blocker``) and is shown apart from
#: ``errored``. An exit code cannot say the change added no new failure inside a check
#: already failing: the agent that lands it checks that on its own machine (s_swarm-out).
#: ``not_affected``: the Hive's record says task_checks did not run it because the task's
#: change touches no file under the directory the check is declared in, nor any path its
#: repository declares that directory's checks read (scripts/task_checks ``not_affected``,
#: decided from git, never by the agent); it does not stop an agent landing.
#: ``not_carried``: a check the mode declares in a repository the task does not carry (it
#: named the repositories it needs, core/task_spec ``validations_not_carried``): never
#: sent to the Hive, so not run, and not a failure; it does not stop an agent landing.
#: ``no_build_dir``: the Hive's record says task_checks did not run it because its
#: repository is one a build workspace provider builds and it has no build dir there (the
#: reason is in the record, scripts/task_checks ``no_build_dir``): not a result of the
#: code, shown as its own status (never ``not_seen``, which says the Host saw nothing);
#: like ``not_seen`` it does not stop an agent landing, and the card counts it as missed.
_CHECK_STATUSES = ("ran", "errored", "pre_existing", "unknown", "not_seen", "not_affected", "not_carried",
                   "no_build_dir")


def check_status(v: Any) -> str:
    """A kept check status as it is shown: a value from before ``not_seen`` (``not_run``)
    or any value not in the set reads as ``not_seen``. Used on every read of a kept
    record, which is never rewritten for it."""
    return v if v in _CHECK_STATUSES else "not_seen"
_REFUSAL_KEY_RE = re.compile(r"[A-Za-z0-9_.:-]{1,90}")


def _norm(cmd: Any) -> str:
    return " ".join(cmd.split()) if isinstance(cmd, str) else ""


@functools.lru_cache(maxsize=1024)
def _commands(line: str) -> "tuple[tuple[str, ...], ...]":
    """commands_in of *line* (its first MAX_LINE_CHARS, the part commands_in reads),
    kept: each Bash call is matched against every check of the dispatch."""
    return tuple(tuple(c) for c in commands_in(line))


def _runs(call: str, check: str) -> bool:
    """True when the shell line *call* runs *check* as commands of its own: the check's
    commands (core/command_wrappers.commands_in, wrappers removed on both sides: a cap,
    ``env``, an assignment, ``scripts.capped``) appear in a row among the call's, the
    last one with any further arguments. Not when the call only mentions it
    (``grep "pytest -q"``, ``echo ...``) or writes it into a heredoc (nothing after
    ``<<`` is read)."""
    want, got = _commands(check[:MAX_LINE_CHARS]), _commands(call[:MAX_LINE_CHARS])
    if not want:
        return False
    *head, last = want
    for k in range(len(got) - len(want) + 1):
        if all(got[k + j] == w for j, w in enumerate(head)) \
                and got[k + len(head)][:len(last)] == last:
            return True
    return False


def _checks(blocks: list[dict], agent: Optional[dict],
            tests: Optional[list[dict]] = None,
            records: Optional[list[dict]] = None) -> Optional[list[dict]]:
    """Each check the dispatch expected (``agent.validations``, the host's own list).

    With ``records`` (the Hive's check record, one line per check that
    ``scripts/task_checks`` ran, by id: ``{id, exit, ...}``) each check's status is the
    record's: ``ran`` for exit 0, ``errored`` for any other exit, ``pre_existing`` for one
    whose line also holds a ``base_exit`` equal to its exit (task_checks ran it on the
    run's base, where its first round started (or its equivalent on a rewritten
    branch), and it failed there too, the same way as far as an exit code says; a
    ``base_exit`` of 0, another code such as a runner's "no such test" or a shell's
    "command not found", or none, stays ``errored``),
    ``not_affected`` for a line with ``not_affected`` and no exit (task_checks did not
    run it: the change touches nothing under its directory nor its declared reads),
    ``no_build_dir`` for a line with ``no_build_dir`` and no exit (task_checks did not run
    it: its repository has no build dir on the Hive),
    ``unknown`` for a check started and never ended, ``not_seen`` for a check with no line. The record is written
    by the program that ran the check, so how the session's Bash calls were written and
    what the agent's reply claims no longer decide the status. It is the Hive's record,
    not proof: the Hive's agent runs as the same OS user and could write that file (on a
    Hive no file is out of the agent's reach, core/hive_workspace module doc), so it
    removes accidental misreports, not a deliberate forgery. The rest of this docstring
    is the fallback for a Hive that keeps no record (``checks_inferred``).

    First from the run's own TEST report (``tests``: the commands of the session's
    pipeline summary, the record the run's REPORT shows): ``ran`` for a ``pass``,
    ``errored`` for a ``fail``, ``unknown`` otherwise, by the last command that runs the
    check. A check the report does not list is read from the Bash calls: ``ran`` when a
    call runs it and its result was not an error, ``errored`` when the last such call
    errored, ``not_seen`` otherwise: the Host found no call or report row that runs it,
    which is not "it did not run" (the persisted call: ``display.object``, the command as
    shown, cut at its display limit). A report row the run marked ``not_run`` is
    ``not_seen`` too. Never "passed": both are the Hive's own word on whether a command
    errored, not on what it found."""
    wanted = [v for v in (agent or {}).get("validations") or [] if isinstance(v, dict)
              and isinstance(v.get("id"), str) and _norm(v.get("command"))]
    out = _checked(blocks, wanted, tests, records) if wanted else []
    # the mode's checks of repositories the task did not carry: named, never run
    out += [{"id": i, "status": "not_carried"} for i in _not_carried(agent)]
    return out or None


def _not_carried(agent: Optional[dict]) -> list[str]:
    """The ids of the checks the dispatch left out with their repositories
    (``agent.validations_not_carried``, the host's own list)."""
    return [v["id"] for v in (agent or {}).get("validations_not_carried") or []
            if isinstance(v, dict) and isinstance(v.get("id"), str)]


def _checked(blocks: list[dict], wanted: list[dict], tests: Optional[list[dict]],
             records: Optional[list[dict]]) -> list[dict]:
    """``_checks`` of the checks the dispatch sent (*wanted*)."""
    if records is not None:
        last: dict[str, dict] = {}
        for line in records:
            if isinstance(line, dict) and isinstance(line.get("id"), str):
                last[line["id"]] = line          # the last line of a check is its latest run
        out = []
        for v in wanted:
            line = last.get(v["id"])
            code = line.get("exit") if line else None
            base = line.get("base_exit") if line else None
            status = ("not_seen" if line is None
                      else "not_affected" if code is None and isinstance(line.get("not_affected"), dict)
                      else "no_build_dir" if code is None and isinstance(line.get("no_build_dir"), str)
                      else "unknown" if not isinstance(code, int) or isinstance(code, bool)
                      else "ran" if code == 0
                      else "pre_existing" if isinstance(base, int) and not isinstance(base, bool) and base == code
                      else "errored")
            stands = _carried(line) if status == "ran" else None
            out.append({"id": v["id"], "status": status, **({"carried": stands} if stands else {})})
        return out
    reported = [("\n".join(_norm(x) for x in str(t.get("command")).splitlines()), t.get("result"))
                for t in tests or [] if isinstance(t, dict) and isinstance(t.get("command"), str)]
    errored = {b.get("tool_use_id"): b.get("is_error") is True for b in blocks
               if b.get("type") == "tool_result"}
    calls = []
    for b in blocks:
        if b.get("type") == "tool_use" and b.get("name") == "Bash":
            disp = b.get("display") if isinstance(b.get("display"), dict) else {}
            line = disp.get("object") or b.get("summary") or ""
            # whitespace inside a line collapsed, the lines kept (a newline separates commands)
            calls.append(("\n".join(_norm(x) for x in str(line).splitlines()), errored.get(b.get("id"))))
    out = []
    for v in wanted:
        said = [r for cmd, r in reported if _runs(cmd, _norm(v["command"]))]
        if said:
            out.append({"id": v["id"], "status": {"pass": "ran", "fail": "errored",
                                                  "pre_existing": "errored",
                                                  "not_run": "not_seen"}.get(said[-1], "unknown")})
            continue
        hits = [e for cmd, e in calls if _runs(cmd, _norm(v["command"]))]
        status = "not_seen" if not hits else "unknown" if hits[-1] is None \
            else "errored" if hits[-1] else "ran"
        out.append({"id": v["id"], "status": status})
    return out



def _interventions(all_blocks: list) -> "tuple[int, int, int, int, int, int]":
    """(approved, denied, permission prompts not answered, questions answered, questions
    not answered, handled by the host) over a run's blocks. The first five are the
    person's; what the dispatching agent answered itself (design
    2026-10-31-hive-approvals §2.4: ``decided_by`` / ``answered_by`` host) is the host's,
    counted apart, never as the person stepping in."""
    approved = denied = unanswered_perm = answered_q = unanswered_q = host_handled = 0
    for b in all_blocks:
        if b.get("type") == "cmd_permission_request":
            dec = b.get("decision")
            if dec in ("approve", "deny") and b.get("decided_by") == "host":
                host_handled += 1
            elif dec == "approve":
                approved += 1
            elif dec == "deny":
                denied += 1
            else:
                unanswered_perm += 1
        elif b.get("type") == "ask_user_question":
            if isinstance(b.get("answers"), dict) and b["answers"]:
                if b.get("answered_by") == "host":
                    host_handled += 1
                else:
                    answered_q += 1
            else:
                unanswered_q += 1
    return approved, denied, unanswered_perm, answered_q, unanswered_q, host_handled


#: who started a round (``turn_spans``): the dispatch itself, the person, the dispatching
#: agent (a correction it sent, ``metadata.origin`` host) or a wake
SPAN_BY = ("dispatch", "person", "agent", "wake")


def _row_text(row: dict) -> str:
    return next((b["text"] for b in _blocks(row) if b.get("type") == "text" and isinstance(b.get("text"), str)), "")


def _span_by(row: dict, first: bool) -> str:
    from core.swarm_out_wake import is_wake_text
    if first:
        return "dispatch"
    if (row.get("metadata") or {}).get("origin") == "host":
        return "agent"
    return "wake" if is_wake_text(_row_text(row)) else "person"


def _time(v: Any) -> Optional[str]:
    """A time as UTC with its offset written out. The Hive writes its rows' times with no
    zone (its clock, read as UTC everywhere here, ``_parse_time``); a reader that parses a
    zoneless time as its own local time would be off by its offset. None when unreadable."""
    t = _parse_time(v[:40]) if isinstance(v, str) else None
    return t.astimezone(timezone.utc).isoformat() if t else None


def _turn_spans(rows: list[dict], has_more: bool, d: _Drops) -> "tuple[list[dict], bool]":
    """Each round of the session, in order: ``{start, end, active_s, by}``. ``start`` is
    the user row that started it, ``end`` its last outcome's ``at`` (None while it has
    none), ``active_s`` the sum of its outcomes' CLI durations (None with no outcome). An
    outcome without one (a stopped or crashed turn, a daemon that died) counts from the
    round's previous outcome, else its start, up to its own ``at``, and makes the second
    value True (partial); an unreadable time counts nothing. Outcomes before the first
    turn start read (older turns not read) are a round with no start."""
    spans: list[dict] = []
    marks: list[Optional[str]] = []         # each span's last counted moment
    ms: list[int] = []
    partial = False
    first_turn = not has_more
    for r in rows:
        if _is_turn_start(r):
            start = _time(r.get("created_at"))
            spans.append({"start": start, "end": None, "active_s": None, "by": _span_by(r, first_turn)})
            marks.append(start)
            ms.append(0)
            first_turn = False
            continue
        if r.get("role") != "assistant":
            continue
        for b in _blocks(r):
            if b.get("type") != "turn_outcome":
                continue
            if not spans:
                spans.append({"start": None, "end": None, "active_s": None, "by": None})
                marks.append(None)
                ms.append(0)
            at = _time(b.get("at"))
            dur = d.i(b.get("duration_ms"))
            if dur is None:
                partial = True
                a, z = _parse_time(marks[-1]), _parse_time(at)
                dur = max(0, round((z - a).total_seconds() * 1000)) if a and z else 0
            ms[-1] += dur
            spans[-1]["end"] = at or spans[-1]["end"]
            spans[-1]["active_s"] = round(ms[-1] / 1000)
            marks[-1] = at or marks[-1]
    return spans, partial


def summarize(messages: Any, has_more: bool = False, agent: Optional[dict] = None,
              dispatch_id: Optional[str] = None,
              check_records: Optional[list[dict]] = None) -> dict[str, Any]:
    """The result of one run from its session's rows (chronological, as the
    messages API returns them). Pure; never raises on malformed input. ``agent``: the
    Project Agent the dispatch went under (the host's log row): its checks are read from
    ``check_records`` (the Hive's check record, ``_fetch``) when the run kept one, else
    looked up in the run's Bash calls (``checks_inferred``)."""
    d = _Drops()
    rows = [m for m in messages if isinstance(m, dict)] if isinstance(messages, list) else []
    last_user = max((i for i, r in enumerate(rows) if _is_turn_start(r)), default=-1)
    turns = sum(1 for r in rows if _is_turn_start(r))
    # what the person said in the session after the task itself: each later user
    # message, a new turn or a steer read mid-turn (a re-run with a correction is one;
    # so is anything typed in the Hive tab). With older turns not read, the first row
    # read is not the task, so every one counts.
    users = [r for r in rows if r.get("role") == "user"]
    # a message the Host's agent sent (a lead run's correction, swarm-run §5.10) is not
    # the person's: counted on its own, never as what the person said
    host_said = sum(1 for r in users if (r.get("metadata") or {}).get("origin") == "host")
    said = len(users) - host_said - (0 if has_more else 1)
    said = max(0, said)
    all_blocks = [b for r in rows if r.get("role") == "assistant" for b in _blocks(r)]
    after_rows = [r for r in rows[last_user + 1:] if r.get("role") == "assistant"]
    after = [b for r in after_rows for b in _blocks(r)]

    outcomes = [b for b in all_blocks if b.get("type") == "turn_outcome"]
    after_outcomes = [b for b in after if b.get("type") == "turn_outcome"]
    last_outcome = after_outcomes[-1] if after_outcomes else None
    stopped = any(b.get("type") == "turn_stop" for b in after)
    notices = [b.get("reason") for b in after if b.get("type") == "turn_notice"
               and b.get("reason") in _NOTICE_REASONS]

    ended_raw = last_outcome.get("ended") if last_outcome else None
    if stopped:
        ended = "stopped"
    elif ended_raw in ("completed", "turn_limit", "error", "crashed", "paused", "daemon_stopped"):
        ended = ended_raw
    elif notices:
        ended = notices[-1]
    elif ended_raw == "none":
        ended = "no_terminal"        # recorded: the turn ended with no terminal event
    else:
        ended = "no_record"
    provisional = ended in ("paused", "no_record") and not stopped

    error = None
    if ended == "error" and last_outcome:
        error = {"code": d.s(last_outcome.get("code"), 64) or d.s(last_outcome.get("subtype"), 32),
                 "message": d.s(last_outcome.get("message"), 300)}
    elif ended == "crashed" and last_outcome:
        error = {"code": "crashed", "message": d.s(last_outcome.get("exception"), 64)}

    ended_at = d.s(last_outcome.get("at"), 40) if last_outcome else None
    if ended_at is None and rows:
        ended_at = d.s(rows[-1].get("created_at"), 40)

    spans, active_partial = _turn_spans(rows, has_more, d)
    # the four kinds of token in each turn's CLI ``usage``: input not read from the cache,
    # output, cache reads and cache writes. That ``usage`` covers the main conversation
    # only, while the cost (the CLI's process total) also counts its sub-agents, so these
    # tokens are a lower bound; ``public`` takes the ledger's figures when it has them.
    tokens = dict.fromkeys(("input", "output", "cache_read", "cache_write"), 0)
    for o in outcomes:
        u = o.get("usage")
        if isinstance(u, dict):
            tokens["input"] += d.i(u.get("input_tokens")) or 0
            tokens["output"] += d.i(u.get("output_tokens")) or 0
            tokens["cache_read"] += d.i(u.get("cache_read_input_tokens")) or 0
            tokens["cache_write"] += d.i(u.get("cache_creation_input_tokens")) or 0
    costs, missing = turn_costs(outcomes)
    known = [c for c in costs if c is not None]
    cost = round(sum(known), 6) if known else None
    # a user turn with no outcome of its own (killed, or a Hive before the record)
    # left its spend out; counted per turn, as continuations and injected turns add
    # outcomes without a user row
    per_turn: list[int] = []
    for r in rows:
        if _is_turn_start(r):
            per_turn.append(0)
        elif per_turn and r.get("role") == "assistant":
            per_turn[-1] += sum(1 for b in _blocks(r) if b.get("type") == "turn_outcome")
    cost_partial = bool(missing or has_more or not outcomes or any(n == 0 for n in per_turn))

    texts = [b.get("text") for b in after if b.get("type") == "text"
             and isinstance(b.get("text"), str) and b["text"].strip()]
    report_full = texts[-1] if texts else ""

    deliverables: list[dict] = []
    seen: set[str] = set()
    deliverables_omitted = 0
    for b in all_blocks:
        if b.get("type") != "turn_deliverables":
            continue
        deliverables_omitted += d.i(b.get("omitted")) or 0
        for f in b.get("files") or [] if isinstance(b.get("files"), list) else []:
            if not isinstance(f, dict) or not isinstance(f.get("path"), str) or f["path"] in seen:
                continue
            seen.add(f["path"])
            # every listed file: the release check (core/swarm_out_settle._files_missing)
            # reads this list, so a file left out of it would be removed unreturned
            kind = f.get("kind") if f.get("kind") in ("content", "knowledge", "external-diff",
                                                       "external-nodiff") else "other"
            ap = f.get("absolutePath")
            deliverables.append({"path": f["path"][:300], "kind": kind,
                                 # the file's identity, for its copy here (attach_local)
                                 **({"abs": ap} if isinstance(ap, str) and len(ap) <= 1000 else {})})

    look = _look_fact(all_blocks, d)
    bound: dict[str, dict] = {}            # turn_changes, by git root
    for b in all_blocks:
        if b.get("type") != "turn_changes":
            continue
        for f in b.get("files") or [] if isinstance(b.get("files"), list) else []:
            if not isinstance(f, dict):
                continue
            root = d.s(f.get("gitRoot"), 300) or "?"
            e = bound.setdefault(root, {"root": root, "paths": set(), "added": 0, "deleted": 0, "landed": []})
            if isinstance(f.get("path"), str):
                e["paths"].add(f["path"][:300])
            e["added"] += d.i(f.get("added")) or 0
            e["deleted"] += d.i(f.get("deleted")) or 0
        # a landing (core/session_landings._landing): its commits ``onto..new`` and its
        # files, which turn_changes lists under the landing instead of in ``files``
        for land in b.get("landed") or [] if isinstance(b.get("landed"), list) else []:
            if not isinstance(land, dict):
                continue
            root = d.s(land.get("gitRoot"), 300) or "?"
            e = bound.setdefault(root, {"root": root, "paths": set(), "added": 0, "deleted": 0, "landed": []})
            if isinstance(land.get("new"), str) and _SHA_RE.fullmatch(land["new"]):
                e["landed"].append(land["new"][:12])
            for f in land.get("files") or [] if isinstance(land.get("files"), list) else []:
                if isinstance(f, dict) and isinstance(f.get("path"), str):
                    e["paths"].add(f["path"][:300])
                    e["added"] += d.i(f.get("added")) or 0
                    e["deleted"] += d.i(f.get("deleted")) or 0
    changes = [{"root": e["root"], "repo": os.path.basename(e["root"]), "files": len(e["paths"]), "added": e["added"],
                "deleted": e["deleted"], "landed": e["landed"][:20]} for e in bound.values()]

    repos = None
    repos_omitted = 0
    for o in reversed(outcomes):
        if isinstance(o.get("repos"), list):
            # every repository the task carried (a task carries at most MAX_REPOS); a
            # longer list from a Hive is kept to that, the rest counted, never dropped unsaid
            from core.task_repos import MAX_REPOS
            repos = [r for r in (_repo_fact(x, d) for x in o["repos"][:MAX_REPOS]) if r]
            repos_omitted = max(0, len(o["repos"]) - MAX_REPOS)
            break

    tools: dict[str, int] = {}
    steps_total = failed = agents = 0
    for b in all_blocks:
        if b.get("type") == "tool_use":
            steps_total += 1
            name = b.get("name") if isinstance(b.get("name"), str) and _NAME_RE.fullmatch(b["name"]) else "other"
            tools[name] = tools.get(name, 0) + 1
            if name in ("Agent", "Task"):
                agents += 1
        elif b.get("type") == "tool_result" and b.get("is_error") is True:
            failed += 1
    top = dict(sorted(tools.items(), key=lambda kv: -kv[1])[:MAX_TOOL_NAMES])

    approved, denied, unanswered_perm, answered_q, unanswered_q, host_handled = _interventions(all_blocks)

    pipeline = None
    summaries = [b for b in all_blocks if b.get("type") == "pipeline_summary"]
    # every run the session worked in, in order, from the blocks written while a run is
    # in progress (pipeline_run, pipeline_stage) as well as at its end: a run that
    # stopped short of an end status has no summary but still ran (execution_check)
    runs_seen: list[dict[str, Any]] = []
    for b in all_blocks:
        if b.get("type") in ("pipeline_run", "pipeline_stage", "pipeline_summary") and isinstance(b.get("runId"), str):
            rid = d.s(b["runId"], 64)
            if rid and all(x["run_id"] != rid for x in runs_seen):
                runs_seen.append({"run_id": rid, "profile": d.s(b.get("profile"), 20)})
    own = agent.get("run_id") if isinstance(agent, dict) else None
    if own:
        # the runs this dispatch named (its first, and each correction's:
        # core/swarm_out.pipeline_run_id), the last one the session ended (another
        # run's summary may be here too: it abandoned a stale run, say)
        from core.swarm_out import pipeline_run_ids
        ids = (pipeline_run_ids(dispatch_id) if dispatch_id else set()) | {own}
        summaries = [b for b in summaries if b.get("runId") in ids] or summaries
    if summaries:
        s = summaries[-1]
        audit = []
        for r in s.get("audit") or [] if isinstance(s.get("audit"), list) else []:
            if isinstance(r, dict) and isinstance(r.get("dim"), str):
                v = r.get("verdict") if r.get("verdict") in _VERDICTS else None
                audit.append({"dim": r["dim"][:40], "verdict": v, "detail": d.s(r.get("detail"), 200)})
        landed = s.get("landedSha")
        pipeline = {"run_id": d.s(s.get("runId"), 64), "profile": d.s(s.get("profile"), 20),
                    "status": d.s(s.get("status"), 20), "landing": d.s(s.get("landing"), 20),
                    "landed_sha": landed[:12] if isinstance(landed, str) and _SHA_RE.fullmatch(landed) else None,
                    "audit": audit[:5], **_review_left(s, d)}

    # a file written inside a declared repository is that repository's change (its
    # line in ``repos``), not a document of its own
    repo_dirs = ["/" + r["dir"].strip("/") + "/" for r in repos or [] if isinstance(r.get("dir"), str) and r["dir"]]
    deliverables = [f for f in deliverables
                    if not any(rd in "/" + f["path"].lstrip("/") for rd in repo_dirs)]

    kinds = []
    if pipeline:
        kinds.append("pipeline")
    if changes or any((r.get("files_total") or r.get("commits_total")) for r in repos or []):
        kinds.append("code")
    if deliverables:
        kinds.append("files")
    # "only an answer" is said of a run that finished: a stopped or failed one left its
    # last words mid-way, which is not its answer
    if not kinds and report_full and ended in ("completed", "turn_limit"):
        kinds.append("answer")

    # None: no outcome says (a Hive that does not count them, or not a Project Agent run)
    refusals: Optional[dict[str, int]] = None
    for o in outcomes:
        g = o.get("gate_refusals")
        if not isinstance(g, dict):
            continue
        refusals = refusals if refusals is not None else {}
        for k, n in g.items():
            if isinstance(k, str) and _REFUSAL_KEY_RE.fullmatch(k) and d.i(n):
                refusals[k] = refusals.get(k, 0) + d.i(n)

    return {
        "ended": ended, "provisional": provisional, "outcome_recorded": bool(after_outcomes),
        "checks": _checks(all_blocks, agent, summaries[-1].get("tests") if summaries else None,
                          check_records),
        # the statuses were inferred from the session's command text: the Hive keeps no
        # check record for this run (an older Hive, or a task sent without task_checks)
        "checks_inferred": check_records is None and bool((agent or {}).get("validations")),
        # the statuses are the Hive's own record (scripts/task_checks): the card says so,
        # since the Hive's agent could have written that record too (``_checks``)
        "checks_from_record": check_records is not None and bool((agent or {}).get("validations")),
        "gate_refusals": refusals,
        # an outcome's count was lost (its daemon died mid-turn: core/hive_boot)
        "gate_refusals_partial": any(o.get("gate_refusals_partial") is True for o in outcomes),
        # older turns were not read: a check or refusal there is not seen
        "checks_partial": bool(has_more),
        # any turn of the session has an outcome: the Hive records them, so a missing one
        # means the turn did not reach its end (a killed process), not an old Hive
        "hive_records_outcomes": bool(outcomes),
        "error": error, "ended_at": ended_at, "turns": turns,
        "older_turns_not_read": bool(has_more),
        # Hive work: the sum of the rounds' own times (``turn_spans``), never the clock
        # between the first send and the last end, which counts the gaps between rounds
        "active_s": sum(x["active_s"] or 0 for x in spans) if outcomes else None,
        "turn_spans": spans,
        # some outcome had no CLI duration (stopped, crashed, the daemon died): its time is
        # counted up to its end, so ``active_s`` is at least this
        "active_partial": active_partial,
        "tokens": tokens if outcomes else None,
        "cost_usd": cost, "cost_partial": cost_partial,
        # the whole reply: a reply is one unit, shown whole or not at all (the list view
        # carries only its length, ``public``)
        "report": report_full, "report_chars": len(report_full),
        "kinds": kinds,
        "work": {
            "repos": repos, "repos_omitted": repos_omitted, "changes": changes,
            "files": deliverables, "files_omitted": deliverables_omitted,
            "steps": {"total": steps_total, "failed": failed, "agents": agents, "by_tool": top},
            "human": {"approved": approved, "denied": denied, "unanswered": unanswered_perm + unanswered_q,
                      "answered_questions": answered_q, "said": said},
            "host_handled": host_handled,
            # corrections the Host's agent sent (not the person's, swarm-run §5.10)
            "host_said": host_said,
        },
        "look": look,
        "pipeline": pipeline,
        "pipeline_runs": runs_seen[:10],
        "dropped": d.n,
    }


# ── the kept record ───────────────────────────────────────────────────────────

def _dir() -> Path:
    from core.swarm_out import _state_dir
    p = _state_dir() / "results"
    p.mkdir(parents=True, exist_ok=True)
    return p


def _path(dispatch_id: str) -> Optional[Path]:
    return _dir() / f"{dispatch_id}.json" if DISPATCH_ID_RE.fullmatch(dispatch_id or "") else None


def load(dispatch_id: str) -> Optional[dict]:
    p = _path(dispatch_id)
    if p is None or not p.exists():
        return None
    try:
        rec = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        logger.warning("swarm_out_results: unreadable record %s", dispatch_id)
        return None
    return rec if isinstance(rec, dict) else None


def _ended_before_resend(res: Any, resent_at: Any) -> bool:
    """The result is of the turn before the last re-send (``resent_at``): the one test
    ``_superseded`` and the records path (``_from_records``) both use."""
    sent = _parse_time(resent_at)
    if not isinstance(res, dict) or sent is None:
        return False
    ended = _parse_time(res.get("ended_at"))
    return ended is not None and ended < sent


def _superseded(record: dict) -> None:
    """A result that ended before the last re-send (``resent_at``, ``turn_started``) is
    the turn the re-send replaces: it is not final (``provisional``) and says so
    (``superseded``), so nothing accepts it while the new turn runs or before its result
    is read. Applied at the one write point (``save``), so no reader has to remember."""
    res = record.get("result")
    if _ended_before_resend(res, record.get("resent_at")):
        res["provisional"] = True
        res["superseded"] = True


def _on_disk(p: Path) -> dict:
    """The record as the file on disk holds it now ({} when there is none or it is unreadable)."""
    try:
        rec = json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}
    except (OSError, ValueError):
        return {}
    return rec if isinstance(rec, dict) else {}


def _later_resend(record: dict, disk: dict) -> None:
    """Keep the latest ``resent_at`` of the record being written and the one on disk."""
    on_disk = disk.get("resent_at")
    mine, theirs = _parse_time(record.get("resent_at")), _parse_time(on_disk)
    if theirs is not None and (mine is None or theirs > mine):
        # the re-send came after this record was loaded: it also restarted the
        # "no ending recorded" timer (``turn_started``), which this copy predates
        record["resent_at"] = on_disk
        record["no_record_since"] = record["no_record_of"] = None


def _parse_time(v: Any) -> Optional[datetime]:
    if not isinstance(v, str):
        return None
    try:
        t = datetime.fromisoformat(v.replace("Z", "+00:00"))
    except ValueError:
        return None
    return t if t.tzinfo else t.replace(tzinfo=timezone.utc)


def _final_mark(record: dict, disk: dict) -> None:
    """``final_at``: when the result for its ``ended_at`` (``final_of``) was first written
    final (not provisional), the moment a wait on whoever takes the result starts. Kept
    from the file on disk while the result's end stays the same (a check rebuilds the
    record without it, ``_fetch``); set now when a final result has a new end; cleared
    when the result is not final and its end is new."""
    res = record.get("result")
    ended = res.get("ended_at") if isinstance(res, dict) else None
    if isinstance(ended, str) and disk.get("final_of") == ended and isinstance(disk.get("final_at"), str):
        record["final_at"], record["final_of"] = disk["final_at"], ended
    elif isinstance(ended, str) and res.get("provisional") is not True:
        # a record kept before final_at was recorded, its result already final for this
        # end: when it became final is not known; its end is the nearest known moment
        # (never the first save after the upgrade, which would restart every long wait)
        old = disk.get("result") if isinstance(disk.get("result"), dict) else {}
        legacy = "final_of" not in disk and old.get("ended_at") == ended and old.get("provisional") is not True
        record["final_at"], record["final_of"] = (ended if legacy else _now()), ended
    else:
        record["final_at"] = record["final_of"] = None


def save(record: dict) -> None:
    """Write the record atomically (a crash leaves the old file or the new one). The
    re-send mark is the later of this record's and the one on disk: ``turn_started``
    writes it without the run's check lock, so a check that loaded the record before
    the re-send and saves after it keeps the mark (``_later_resend``). Then a result older
    than that re-send is marked superseded (``_superseded``), and the moment the result
    became final is kept or set (``_final_mark``)."""
    p = _path(record.get("dispatch_id") or "")
    if p is None:
        raise ValueError("record without a valid dispatch_id")
    disk = _on_disk(p)
    _later_resend(record, disk)
    _superseded(record)
    _final_mark(record, disk)
    fd, tmp = tempfile.mkstemp(dir=str(p.parent), prefix=".tmp-", suffix=".json")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(record, f, ensure_ascii=False)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, p)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


# ── fetch ─────────────────────────────────────────────────────────────────────

_locks: dict[tuple[int, str], asyncio.Lock] = {}   # one check per run at a time, per loop


def _lock_for(did: str) -> asyncio.Lock:
    loop_id = id(asyncio.get_running_loop())
    if any(k[0] != loop_id for k in _locks):   # a lock binds to one loop (as _sems)
        _locks.clear()
    key = (loop_id, did)
    lock = _locks.get(key)
    if lock is None:
        lock = _locks[key] = asyncio.Lock()
    return lock      # kept for the process (one small lock per dispatched run)




async def fetch(row: dict) -> dict:
    """Check the run's session on its Hive once and keep what came back; returns the
    kept record. Never raises: a failure is written as ``fetch_error`` and the
    previous result stays. Checks of one run (the background check, the card's
    refresh) run one after the other, so each starts from what the last one kept and
    an older answer never replaces a newer one."""
    async with _lock_for(row.get("dispatch_id") or ""):
        return await _fetch(row)


async def _fetch(row: dict) -> dict:
    from core import swarm_out
    did, sid = row.get("dispatch_id") or "", row.get("session_id")
    prev = await asyncio.to_thread(load, did) or {}
    rec = {"dispatch_id": did, "hive_id": row.get("hive_id"), "session_id": sid,
           "etag": prev.get("etag"), "transcript_rev": prev.get("transcript_rev"),
           "fetched_at": prev.get("fetched_at"), "checked_at": _now(),
           "fetch_error": None, "result": prev.get("result"),
           "summary_version": prev.get("summary_version"), "lessons": prev.get("lessons"),
           "records": prev.get("records"), "no_record_since": prev.get("no_record_since"),
           "no_record_of": prev.get("no_record_of"), "resent_at": prev.get("resent_at"),
           "check_records": prev.get("check_records"), "round_end": prev.get("round_end"),
           "silence": prev.get("silence")}
    if not isinstance(sid, str) or not swarm_out.KEY_RE.fullmatch(sid):
        rec["fetch_error"] = "no session"
        return rec
    try:
        # the run's current round, reached through its carrier (a row written before
        # rounds: the one its Hive and session name, core/carriers/base.rounds_of)
        from core.carriers import registry
        handle = registry.handle_of(row)
        car = registry.carrier(handle.carrier)
        if getattr(car, "run_scoped", False):
            # a round that is a machine of its own (Elastic Workers): its record, checks
            # and usage are read from where it wrote them (S3), never from the session,
            # which may have ended (a request to it would boot an empty microVM)
            return await _keep(await _from_round(row, rec, prev, car, handle))
        inst = await car.connect(handle)
        # the Hive's check record (scripts/task_checks), for a task sent with checks by
        # id; kept here, because the Hive removes it with the workspace
        await _take_check_records(row, inst, rec)
        # a Hive that keeps run records (core/hive_records): take the new entries, then
        # read only the copy kept here
        records = False
        if DISPATCH_ID_RE.fullmatch(did):
            from core import hive_records
            pulled = await asyncio.wait_for(hive_records.pull(row, inst), PULL_TIMEOUT_S)
            records = pulled["supported"]
            if not records:
                rec["records"] = None
            elif await _from_records(row, rec, prev, pulled):
                return await _keep(rec)
            # a record that does not start at the session's first turn (a session older
            # than its Hive's records): its result is still read the old way below
        current = prev.get("summary_version") == SUMMARY_VERSION
        # the check record is an input of the summary too: when it changed, the
        # messages are read again even if they did not (their ETag covers only them)
        same_checks = rec.get("check_records") == prev.get("check_records")
        headers = {"If-None-Match": rec["etag"]} \
            if rec["etag"] and rec["result"] is not None and current and same_checks else {}
        async with registry.client_for(inst) as client:
            r = await client.get(f"/api/chat/sessions/{sid}/messages",
                                 params={"turns": FETCH_TURNS}, headers=headers)
        if r.status_code == 304:
            pass
        elif r.status_code == 404:
            rec["fetch_error"] = "session_gone"
        elif r.status_code != 200:
            rec["fetch_error"] = f"http_{r.status_code}"
        else:
            body = r.json()
            if not isinstance(body, list):
                rec["fetch_error"] = "unexpected_body"
            else:
                agent = row.get("project_agent") if isinstance(row.get("project_agent"), dict) else None
                # a summary reads Hive-written text: off the event loop
                rec["result"] = await asyncio.to_thread(summarize, body, r.headers.get("x-has-more") == "1", agent,
                                                        rec.get("dispatch_id"), _records_of(row, rec))
                rec["summary_version"] = SUMMARY_VERSION
                etag = r.headers.get("etag")
                rec["etag"] = etag[:200] if isinstance(etag, str) else None
                rev = r.headers.get("x-transcript-rev")
                rec["transcript_rev"] = int(rev) if isinstance(rev, str) and rev.isdigit() else None
                rec["fetched_at"] = rec["checked_at"]
        if rec["fetch_error"] is None and not records:
            # the run's lessons, kept here and queued for this machine's CDF (core/hive_lessons)
            from core import hive_lessons
            got = await hive_lessons.take(row, inst, prev.get("lessons"))
            if got is not None:
                rec["lessons"] = got
    except swarm_out.SwarmOutError as e:
        rec["fetch_error"] = "hive_not_running" if "not running" in str(e) else "hive_unusable"
    except asyncio.TimeoutError:
        rec["fetch_error"] = "hive_silent"     # the record pull's own bound: kept what it kept
    except Exception as e:  # noqa: BLE001 — Hive slow or unreachable: keep the old result
        logger.warning("swarm_out_results: checking %s failed (%s)", did, type(e).__name__)
        rec["fetch_error"] = "hive_silent"
    return await _keep(rec)


async def _from_round(row: dict, rec: dict, prev: dict, car: Any, handle: Any) -> dict:
    """``_fetch`` for a round read from its carrier's store (``Carrier.outputs``: the
    record entries and the check record, as ``hive_records.pull`` and the Hive's check
    route give them). There is no other way to read it: a record that cannot give the
    result yet leaves the previous one. The round's usage rows are stored here too (the
    carrier's ``usage``, keyed per dispatch and round: read again, nothing is stored
    twice). Raises like the HTTP read (a read past the carrier's own bound: TimeoutError);
    ``_fetch`` maps it."""
    did = rec["dispatch_id"]
    if not DISPATCH_ID_RE.fullmatch(did):
        rec["fetch_error"] = "no session"
        return rec
    # taken before the read: only a read that started once the round could write nothing
    # more can show that a result missing then never comes (``_note_round_end``)
    started = time.time()
    # the carrier bounds each of its reads from the moment a thread of its own pool starts
    # it (core/carriers/agentcore ``_round_read``); a bound here would count the wait for
    # that thread too, and fail a read for time it never ran
    pulled = await car.outputs(handle, did, row)
    agent = row.get("project_agent") if isinstance(row.get("project_agent"), dict) else {}
    if agent.get("checks_by_id") is True and isinstance(pulled.get("check_records"), list):
        rec["check_records"] = pulled["check_records"]
    usage = getattr(car, "usage", None)
    if usage is not None:
        try:
            await usage(handle, did)
        except Exception as e:  # noqa: BLE001 — usage is read again with the next result
            logger.warning("swarm_out_results: usage of %s not read (%s)", did, type(e).__name__)
    if not pulled.get("supported"):
        rec["records"] = None                # nothing written yet (no turn ended)
        return rec
    # the record is the only way to read the round: a turn longer than the rows its
    # record read back is summarised as it is (``only_way``); a record with no turn
    # yet leaves the previous result, and the next check reads it again
    await _from_records(row, rec, prev, pulled, only_way=True)
    _note_round_end(rec, car, handle, started, pulled)
    _note_silence(rec, handle, row.get("silent_since"), pulled)
    return rec


def _note_round_end(rec: dict, car: Any, handle: Any, started: float, pulled: dict) -> None:
    """Keep ``round_end`` (``{round, run_ref, checked_at}``) when this read shows that the
    round will never send anything more: the read started after the round could write nothing
    more (the carrier's ``writes_end_at``: its machine is past its lifetime, its store
    said it wrote its last (a seal before the lifetime, a backend not restarted), or its
    session ended itself before that), read every
    entry the round listed (``drained``, no error), and its record is not closed. A result
    not final then never comes (core/swarm_out_settle ``result_lost``, which reads a result
    that did come first), and neither do the lessons of one that is (``evaluate``). Kept
    once, for that round: nothing written later can exist."""
    writes_end_at = getattr(car, "writes_end_at", None)
    end = writes_end_at(handle) if writes_end_at is not None else None
    if end is None or started < end or not pulled.get("supported") or pulled.get("error") \
            or pulled.get("drained") is not True:
        return
    if (rec.get("records") or {}).get("closed") is True:
        return
    mark = rec.get("round_end") if isinstance(rec.get("round_end"), dict) else None
    if mark and mark.get("round") == handle.round and mark.get("run_ref") == handle.run_ref:
        return
    rec["round_end"] = {"round": handle.round, "run_ref": handle.run_ref, "checked_at": rec["checked_at"]}


def _note_silence(rec: dict, handle: Any, sign: Any, pulled: dict) -> None:
    """Keep ``silence`` (``{round, run_ref, sign, seq, since, last}``): the first and the
    latest read that took everything a silent round had written. *sign*: the round's last sign
    of life as this refresh read it (the row's ``silent_since``); None (the round is not
    silent, or the caller did not ask) keeps what is there, as a read that failed or stopped
    short does: neither says anything about the silence. Another sign, another round or a new
    entry begins it again, so a round that came back and fell silent anew is waited for
    anew. Read by ``silence_of``."""
    if sign is None or pulled.get("error") or pulled.get("drained") is not True:
        return
    of = {"round": handle.round, "run_ref": handle.run_ref, "sign": sign,
          "seq": (rec.get("records") or {}).get("seq")}
    mark = rec.get("silence") if isinstance(rec.get("silence"), dict) else {}
    same = all(mark.get(k) == v for k, v in of.items())
    rec["silence"] = {**of, "since": mark["since"] if same else rec["checked_at"], "last": rec["checked_at"]}


def silence_of(row: dict, kept: Optional[dict]) -> Optional[dict]:
    """The kept record's ``silence`` (``_note_silence``) when it is of the silence the row
    reads now (its current round, the same last sign of life), else None."""
    mark = _mark_of_round(row, kept, "silence")
    sign = row.get("silent_since")
    return mark if mark and sign is not None and mark.get("sign") == sign else None


def round_end_of(row: dict, kept: Optional[dict]) -> Optional[dict]:
    """The kept record's ``round_end`` (``_note_round_end``) when it is of the row's
    current round (its number and session), else None: an earlier round's mark says
    nothing of the round that runs now."""
    return _mark_of_round(row, kept, "round_end")


def _mark_of_round(row: dict, kept: Optional[dict], key: str) -> Optional[dict]:
    mark = (kept or {}).get(key) if isinstance(kept, dict) else None
    if not isinstance(mark, dict):
        return None
    from core.carriers.base import current_handle
    try:
        cur = current_handle(row)
    except (TypeError, ValueError):
        return None
    if mark.get("round") != cur.round or not mark.get("run_ref") or mark.get("run_ref") != cur.run_ref:
        return None
    return mark


#: lines of a check record taken from a Hive (a task has at most a few dozen checks,
#: each run a few times)
MAX_CHECK_LINES = 500
#: the longest directory a ``not_affected`` line is kept with (``check_line``)
MAX_CHECK_DIR = 300
#: how much of the reason a check had no build directory is kept (``check_line``)
MAX_CHECK_REASON = 300
_COMMIT_RE = re.compile(r"[0-9a-f]{40,64}")


def check_line(x: Any) -> Optional[dict]:
    """One line of a Hive's check record (scripts/task_checks) as the Host keeps it, or
    None for a line that is not one: only the fields the Host reads, each of its type.
    Every carrier's reader keeps lines through it (EC2's ``_take_check_records``,
    core/carriers/agentcore ``_check_lines``), so both doors keep the same shape.
    ``base_exit`` (the check's exit on the task's base, scripts/task_checks) is kept only
    when the line has one that is a whole number: a line without it is kept exactly as
    before it existed, so a kept record compares equal to a fresh read of the same one.
    What task_checks records of the code a check ran on (``trees``, ``command_sha``,
    ``run_id``) and of a pass it reused instead of running (``reused_from``) is not kept:
    a reused pass is an exit 0 like any other, and reads ``ran``. One that stands from before
    newer upstream commits came in reads ``ran`` too, and ``carried`` (``_carried``) keeps
    the commit it ran on and how many came in since. ``not_affected`` (a
    check task_checks did not run because the change touches nothing under its
    directory nor its declared reads: ``{"dir", "base"}``) is kept, as the same two texts, only when the line has
    it in that shape (a directory of at most ``MAX_CHECK_DIR`` characters, a commit id);
    a line without it is kept as before. ``no_build_dir`` (a check task_checks did not run
    because its repository has no build directory there: the reason) is kept as text of at
    most ``MAX_CHECK_REASON`` characters; dropped, the check read as started and never
    ended (``unknown``)."""
    if not isinstance(x, dict) or not isinstance(x.get("id"), str) or len(x["id"]) > 100:
        return None
    code, base = x.get("exit"), x.get("base_exit")
    out = {"id": x["id"],
           "exit": code if isinstance(code, int) and not isinstance(code, bool) else None,
           "started_at": x.get("started_at") if isinstance(x.get("started_at"), str) else None,
           "ended_at": x.get("ended_at") if isinstance(x.get("ended_at"), str) else None}
    if isinstance(base, int) and not isinstance(base, bool):
        out["base_exit"] = base
    na = x.get("not_affected")
    if (isinstance(na, dict) and isinstance(na.get("dir"), str) and 0 < len(na["dir"]) <= MAX_CHECK_DIR
            and isinstance(na.get("base"), str) and _COMMIT_RE.fullmatch(na["base"])):
        out["not_affected"] = {"dir": na["dir"], "base": na["base"]}
    if isinstance(x.get("no_build_dir"), str):
        out["no_build_dir"] = x["no_build_dir"][:MAX_CHECK_REASON]
    if _carried(x):
        out["carried"] = _carried(x)
    return out


def _carried(x: dict) -> Optional[dict]:
    """``{"commit", "came"}`` of a check that passed on this change before newer upstream
    commits came in under it and was not run again (scripts/task_checks ``_carried``): the
    commit it ran on (None: on work not committed yet) and how many came in. None for any
    other check, or another shape."""
    c = x.get("carried")
    if not isinstance(c, dict) or not isinstance(c.get("came"), int) or isinstance(c["came"], bool) or c["came"] < 1:
        return None
    at = c.get("commit")
    return {"commit": at if isinstance(at, str) and _COMMIT_RE.fullmatch(at) else None, "came": c["came"]}


def check_lines(lines: list) -> list[dict]:
    """The last MAX_CHECK_LINES lines of a check record, each through ``check_line``."""
    return [k for k in (check_line(x) for x in lines[-MAX_CHECK_LINES:]) if k is not None]


def _records_of(row: dict, rec: dict) -> Optional[list[dict]]:
    """The check record to read the checks from: the one kept for a task sent with
    checks by id (an empty list when the Hive ran none yet), else None (the statuses are
    then inferred from the session's command text)."""
    agent = row.get("project_agent") if isinstance(row.get("project_agent"), dict) else {}
    if agent.get("checks_by_id") is not True:
        return None
    got = rec.get("check_records")
    return got if isinstance(got, list) else []


async def _take_check_records(row: dict, inst: Any, rec: dict) -> None:
    """Read the Hive's check record of this task (``GET /api/hive/work/<id>/checks``)
    into ``rec["check_records"]``. A failed read keeps what an earlier check kept: the
    record is gone from the Hive once the workspace is released. *inst*: the run's
    connection (its carrier's ``connect``, as ``registry.client_for`` takes it)."""
    agent = row.get("project_agent") if isinstance(row.get("project_agent"), dict) else {}
    did = row.get("dispatch_id") or ""
    if agent.get("checks_by_id") is not True or not DISPATCH_ID_RE.fullmatch(did):
        return
    from core import swarm_out
    from core.carriers import registry
    try:
        async with registry.client_for(inst, swarm_out.PROBE_TIMEOUT_S) as client:
            r = await client.get(f"/api/hive/work/{did}/checks")
        body = r.json() if r.status_code == 200 else None
    except Exception as e:  # noqa: BLE001 — Hive slow or unreachable: keep the kept record
        logger.warning("swarm_out_results: check record of %s not read (%s)", did, type(e).__name__)
        return
    lines = body.get("checks") if isinstance(body, dict) else None
    if not isinstance(lines, list):
        return
    rec["check_records"] = check_lines(lines)


def _note_no_record(rec: dict) -> None:
    """Since when the kept result has said ``no_record`` (the last turn has no end
    record) for the same turn (``no_record_of``: the result's ``ended_at``): the earlier
    check's time while it still does (``_fetch`` carries both over), this check's on
    the first or once the turn changed, None once there is an ending. A new turn sent
    from here clears it (``turn_started``). Read by core/swarm_out_settle.interrupted."""
    res = rec.get("result") if isinstance(rec.get("result"), dict) else {}
    if res.get("ended") == "no_record":
        same = rec.get("no_record_since") and rec.get("no_record_of") == res.get("ended_at")
        rec["no_record_since"] = rec["no_record_since"] if same else rec.get("checked_at")
        rec["no_record_of"] = res.get("ended_at")
    else:
        rec["no_record_since"] = rec["no_record_of"] = None


def turn_started(dispatch_id: str) -> None:
    """A new turn was sent into the run's session (a re-run): the kept result belongs
    to the turn before, so it is no longer final (``resent_at``, ``_superseded``), and
    its "no ending recorded" time starts again."""
    rec = load(dispatch_id)
    if not isinstance(rec, dict):
        return
    rec["resent_at"] = datetime.now(timezone.utc).isoformat()
    rec["no_record_since"] = rec["no_record_of"] = None
    try:
        save(rec)
    except (OSError, ValueError) as e:
        logger.warning("swarm_out_results: %s: %s", dispatch_id, e)


async def _keep(rec: dict) -> dict:
    _note_no_record(rec)
    try:
        await asyncio.to_thread(save, rec)
    except Exception as e:  # noqa: BLE001 — the next check writes again
        logger.error("swarm_out_results: keeping %s failed: %s", rec.get("dispatch_id"), e)
    return rec


#: a record check that failed for a reason the Hive could fix by answering again
_RECORD_TRANSIENT = ("hive_silent", "hive_unusable")


#: one record pull's wall clock from a Hive (a round that is a machine of its own bounds
#: its reads itself, ``_from_round``): a Hive streaming slowly never holds the run's lock longer
PULL_TIMEOUT_S = 120


def attach_local(result: dict, placed: list[dict], not_sealed: Optional[dict] = None) -> None:
    """Give each listed file that came back from the Hive (core/hive_files.placed) its
    ``local`` path here, or ``not_placed`` when it came back and could not be put in
    the run's Brain; one whose newest word from its Hive is that it was not sealed
    (core/hive_files.not_sealed) gets ``not_sealed``, the reason, instead (a ``gone`` one
    never came back). Matched by identity: the path its turn's block listed it under,
    exactly (never by a suffix: two files can end the same way)."""
    by_listed = {p["listed"]: p for p in placed if isinstance(p, dict) and isinstance(p.get("listed"), str)}
    files = ((result or {}).get("work") or {}).get("files")
    for f in files if isinstance(files, list) else []:
        if not isinstance(f, dict):
            continue
        why = (not_sealed or {}).get(f.get("abs"))
        if isinstance(why, str):
            f["not_sealed"] = why
            continue
        got = by_listed.get(f.get("abs"))
        if not got:
            continue
        if isinstance(got.get("local"), str):
            f["local"] = got["local"]
        elif got.get("error"):
            f["not_placed"] = True


async def _from_records(row: dict, rec: dict, prev: dict, pulled: dict, *,
                        only_way: bool = False) -> bool:
    """Fill ``rec`` from the run's record kept here (core/hive_records): the record's
    state, the lessons, and the result when the record starts at the session's first turn.
    Returns whether the result came from the record (False: read it the old way).
    *only_way*: the record is the only way to read the run (a round that is a machine of
    its own, ``_from_round``): a record that does not start at the session's first turn
    (a turn longer than the rows it read back, ``hive_records.TURN_ROWS``) is summarised
    as it is, with its older rows marked not read, since its ending (the outcome, its
    commits and bundle) is in it and nothing else will ever give it. A
    record whose last turn ended before the last re-send does not hold the re-sent turn
    yet, and never will when the Hive was cut off before sealing it: the session's rows
    show that turn (with no ending), so its result is read the old way too."""
    from core import hive_lessons, hive_records
    did = rec["dispatch_id"]
    err = pulled.get("error")
    rec["records"] = {"seq": pulled.get("seq", 0), "closed": pulled.get("closed") is True,
                      "last_at": pulled.get("last_at"), "error": err}
    got = hive_lessons._agent_of(row)
    if got is not None:
        rec["lessons"] = await asyncio.to_thread(hive_lessons.settle, got[0], got[1],
                                                 prev.get("lessons"))
    rows, complete, partial = await asyncio.to_thread(hive_records.turn_rows, did)
    if rows and not complete:
        if not only_way:
            return False
        partial = True
    agent = row.get("project_agent") if isinstance(row.get("project_agent"), dict) else None
    if rows:
        result = await asyncio.to_thread(summarize, rows, partial, agent, did, _records_of(row, rec))
        if _ended_before_resend(result, rec.get("resent_at")):
            return False
        rec["result"] = result
        from core import hive_files
        attach_local(rec["result"], await asyncio.to_thread(hive_files.placed, did),
                     await asyncio.to_thread(hive_files.not_sealed, did))
        rec["summary_version"] = SUMMARY_VERSION
        rec["fetched_at"] = rec["checked_at"]
    rec["etag"] = rec["transcript_rev"] = None
    rec["fetch_error"] = (err if err in _RECORD_TRANSIENT else "record_check_failed") if err else None
    return True


# ── checks started from /runs ─────────────────────────────────────────────────

_inflight: set[str] = set()
_tasks: set[asyncio.Task] = set()
_sems: dict[int, asyncio.Semaphore] = {}     # per event loop (a semaphore binds to one)


async def _check(row: dict) -> None:
    loop_id = id(asyncio.get_running_loop())
    sem = _sems.get(loop_id)
    if sem is None:
        _sems.clear()
        sem = _sems[loop_id] = asyncio.Semaphore(MAX_CONCURRENT_CHECKS)
    async with sem:
        await fetch(row)


def _start_check(row: dict) -> bool:
    did = row.get("dispatch_id") or ""
    if did in _inflight or not DISPATCH_ID_RE.fullmatch(did):
        return False
    _inflight.add(did)
    task = asyncio.get_running_loop().create_task(_check(dict(row)))
    _tasks.add(task)
    task.add_done_callback(_tasks.discard)
    # in the done callback, not the coroutine: a task cancelled before it first runs
    # never runs its own finally
    task.add_done_callback(lambda _t, d=did: _inflight.discard(d))
    return True


def _age_s(sent_at: Any) -> Optional[float]:
    try:
        t = datetime.strptime(str(sent_at), "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    except ValueError:
        return None
    return time.time() - t.timestamp()


#: after a record says it is complete, how often it is asked again (a session may be
#: resumed and produce more)
CLOSED_RECHECK_S = 600


def check_due(row: dict, hive_status: Optional[str], kept: Optional[dict]) -> bool:
    """A stopped run on a running Hive is checked on every poll, and once when it has
    never been checked. A run whose Hive keeps records (core/hive_records) until its
    record is ``closed`` or its current round can send nothing more
    (``round_end_of``; then every ``CLOSED_RECHECK_S``), and never after 14 days without
    a new entry. Without records, while it is recent (``RECENT_S`` from sending)."""
    if hive_status != "running" or not row.get("session_id"):
        return False
    # a round that is a machine of its own ends closed, crashed, at its carrier's lifetime
    # or replaced (core/carriers/agentcore ``state``): its record in S3 is read then too
    if row.get("state") != "stopped" or row.get("state_reason") not in (
            "idle", "not_held", "closed", "crashed", "carrier_expired", "carrier_replaced"):
        return False
    if kept is None:
        return True
    recs = kept.get("records")
    if isinstance(recs, dict):
        from core import hive_records
        if hive_records.backstop_passed(recs.get("last_at") or row.get("sent_at")):
            return False
        if recs.get("closed") or round_end_of(row, kept):
            # a round whose result can no longer come (``round_end``) is asked again only
            # as rarely as a closed record: a late result would still be taken then
            age = _age_s(kept.get("checked_at"))
            return age is None or age > CLOSED_RECHECK_S
        return True
    age = _age_s(row.get("sent_at"))
    return age is not None and age <= RECENT_S


_TIME_RE = re.compile(r"\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2}(?:\.\d{1,6})?(?:Z|[+-]\d{2}:?\d{2})?")
_KINDS = ("pipeline", "code", "files", "answer")
_FILE_KINDS = ("content", "knowledge", "external-diff", "external-nodiff", "other")
_DIMS = ("Run Isolation", "Quality", "Autonomy", "Speed", "Token Cost")
#: the error codes the product emits (its error events, turn_outcome's ``crashed`` and
#: the CLI's result subtypes); any other code is ``other`` in /runs, as it is Hive text
ERROR_CODES = frozenset({
    "crashed", "AGENT_EXECUTION_ERROR", "AGENT_TIMEOUT", "ALL_RETRIES_EXHAUSTED",
    "ACCOUNT_NOT_CONNECTED", "CONVERSATION_ERROR", "CREDENTIALS_EXPIRED", "EMPTY_ANSWER", "EMPTY_MESSAGE",
    "MODEL_ERROR", "NOT_INITIALIZED", "OOM_DETECTED", "OOM_LIMIT_REACHED",
    "PERMISSION_EXPIRED", "POLICY_VIOLATION", "QUEUE_TIMEOUT", "RESOURCE_EXHAUSTED",
    "RETRY_SPAWN", "SDK_ERROR", "SERIALIZATION_ERROR", "SERVICE_UNAVAILABLE",
    "SESSION_BUSY", "SESSION_NOT_FOUND", "SPAWN_FAILED", "TURN_ABANDONED",
    "error_max_turns", "error_during_execution", "turn_limit_reached",
    # a failed turn's outcome (core/turn_outcome) carries the error's code, else its
    # result's subtype
    "CONTEXT_TOO_LARGE", "sdk_error",
    # the model could not be reached (core/session_utils.MODEL_BLOCKED_CODES)
    "MODEL_REGION_BLOCKED", "MODEL_UNREACHABLE", "MODEL_CREDENTIALS_MISSING",
})
_LANDINGS = ("landed", "not_landed", "no_code", "human_override")


def _int(v: Any) -> int:
    return v if isinstance(v, int) and not isinstance(v, bool) and v >= 0 else 0


def _opt_int(v: Any) -> Optional[int]:
    return v if isinstance(v, int) and not isinstance(v, bool) and v >= 0 else None


def _match(rx: re.Pattern, v: Any) -> Optional[str]:
    return v if isinstance(v, str) and rx.fullmatch(v) else None


def _one_of(v: Any, allowed: Iterable[str]) -> Optional[str]:
    return v if isinstance(v, str) and v in allowed else None


def _declared(declared: Any) -> dict[str, dict]:
    """The dispatch's own repositories (this Host's log row), by directory."""
    from core import task_repos
    try:
        return {r["dir"]: r for r in task_repos.parse(declared or [])}
    except task_repos.TaskRepoError:
        return {}


def repo_facts_of(dispatch_id: str) -> list[dict]:
    """The repositories of the run's kept result, with their files (``/runs`` leaves them
    out). Blocking (one file read)."""
    res = (load(dispatch_id) or {}).get("result")
    work = res.get("work") if isinstance(res, dict) else None
    return [r for r in (work.get("repos") or []) if isinstance(r, dict)] if isinstance(work, dict) else []


def _public_repo(r: dict, host: dict) -> dict:
    """A declared repository's numbers under the name this Host sent (``host``); its
    error only when it is one task_repos writes."""
    from core import task_repos
    err = r.get("error")
    if err is not None:
        err = err if err in task_repos.ERRORS else task_repos.ERROR_UNREADABLE
    return {"url": host["url"], "ref": host["ref"], "dir": host["dir"],
            "present": r.get("present") if isinstance(r.get("present"), bool) else None,
            "origin_matches": r.get("origin_matches") if isinstance(r.get("origin_matches"), bool) else None,
            "base": _match(_SHA_RE, r.get("base")), "head": _match(_SHA_RE, r.get("head")),
            "commits": [], "commits_total": _int(r.get("commits_total")),
            "files": [], "files_total": _int(r.get("files_total")),
            "added": _int(r.get("added")), "deleted": _int(r.get("deleted")),
            "untracked": _int(r.get("untracked")),
            "pushed": r.get("pushed") if r.get("pushed") in ("yes", "no", "nothing_to_push", "unknown") else "unknown",
            "error": err,
            # the Hive could not fetch the upstream: that it did not, no Hive text
            **({"upstream_unreached": True} if r.get("upstream_error") else {}),
            # whether the commits can be taken back (and why not), no Hive text
            "bundle": None if not isinstance(r.get("bundle"), dict) else
            ({"available": True} if r["bundle"].get("sha256") else {"available": False, "error": r["bundle"].get("error")})}




def execution_check(res: dict, agent: Any, dispatch_id: Optional[str] = None) -> Optional[dict]:
    """Did the run run the way the Host pinned it (design 2026-10-30-run-spec §4.2, the
    evidence layer)? ``{"state": "matches" | "differs" | "not_yet", "why": code}`` from
    the row's ``execution`` / ``profile`` / ``run_id`` and the run's own pipeline record
    (``res["pipeline"]``); None for a row from before the choice was made per dispatch.
    ``not_yet``: a pipeline task whose record shows no run yet, before the run ended."""
    if not isinstance(agent, dict) or agent.get("execution") not in ("native", "pipeline"):
        return None
    seen = [r for r in res.get("pipeline_runs") or [] if isinstance(r, dict) and r.get("run_id")]
    summary = res.get("pipeline") if isinstance(res.get("pipeline"), dict) else None
    if summary and summary.get("run_id") and all(r["run_id"] != summary["run_id"] for r in seen):
        seen.append({"run_id": summary["run_id"], "profile": summary.get("profile")})   # an older record
    if agent["execution"] == "native":
        return {"state": "differs", "why": "made_a_run"} if seen else {"state": "matches", "why": None}
    if not seen:
        ended = res.get("ended") in ENDED and res.get("provisional") is not True
        return {"state": "differs", "why": "no_run"} if ended else {"state": "not_yet", "why": None}
    # the task's own runs: the first, and a correction's (core/swarm_out.pipeline_run_id)
    if agent.get("run_id"):
        from core.swarm_out import pipeline_run_ids
        ids = pipeline_run_ids(dispatch_id) if dispatch_id else set()
        ids.add(agent["run_id"])
        own = [r for r in seen if r["run_id"] in ids]
    else:
        own = seen[-1:]
    if not own:
        return {"state": "differs", "why": "other_run"}
    if agent.get("profile") and own[0].get("profile") and own[0]["profile"] != agent["profile"]:
        return {"state": "differs", "why": "other_profile"}
    return {"state": "matches", "why": None}


def _public_agent(res: dict, agent: Any, dispatch_id: Optional[str] = None) -> dict:
    """The Project Agent part of ``/runs``: the brain, mode, profile and delivery from
    the host's own row; check statuses only for the row's check ids; gate refusals only
    under the row's gate names (or ``integrity``)."""
    if not isinstance(agent, dict) or not isinstance(agent.get("brain"), str):
        return {"project_agent": None, "checks": None, "gate_refusals": None, "gate_refusals_partial": False,
                "checks_partial": False, "checks_inferred": False, "checks_from_record": False, "execution_check": None}
    ids = [v.get("id") for v in agent.get("validations") or [] if isinstance(v, dict)]
    not_carried = [i for i in _not_carried(agent) if i not in ids]
    ids += not_carried
    kept = {c.get("id"): c for c in res.get("checks") or [] if isinstance(c, dict)}
    got = {i: c.get("status") for i, c in kept.items()}
    got.update({i: "not_carried" for i in not_carried})
    stands = {i: _carried(c) for i, c in kept.items() if got[i] == "ran" and _carried(c)}
    names = {g for g in agent.get("gates") or [] if isinstance(g, str)}
    gates = names | {f"error:{g}" for g in names} | {"integrity"}
    ref = res.get("gate_refusals") if isinstance(res.get("gate_refusals"), dict) else None
    return {
        "project_agent": {**{k: agent.get(k) if isinstance(agent.get(k), str) else None
                             for k in ("brain", "mode", "profile", "delivery")},
                          # how the run was dispatched to run (native / pipeline); a row from
                          # before the choice was made per dispatch has none
                          "execution": agent.get("execution") if agent.get("execution") in ("native", "pipeline")
                          else None},
        "checks": [{"id": i, "status": check_status(got.get(i)), **({"carried": stands[i]} if i in stands else {})}
                   for i in ids if isinstance(i, str)] if ids else None,
        "gate_refusals": None if ref is None else {g: _int(ref.get(g)) for g in sorted(gates) if _int(ref.get(g))},
        "gate_refusals_partial": res.get("gate_refusals_partial") is True,
        "checks_partial": res.get("checks_partial") is True,
        "checks_inferred": res.get("checks_inferred") is True,
        "checks_from_record": res.get("checks_from_record") is True,
        "execution_check": execution_check(res, agent, dispatch_id),
    }


#: a ledger total this far under the record's CLI total has not caught up yet
_COST_EPS = 0.005
#: a ledger row this long after the run's recorded end still belongs to it (the row is
#: written when the CLI result arrives, the outcome a moment later, both on the Hive)
_END_SLACK_S = 120
#: how a run ended when nothing more will be added to it
_FINAL = frozenset({"completed", "turn_limit", "error", "crashed", "stopped", "daemon_stopped"})


def is_final(record: Any) -> bool:
    """Whether a run's kept record (``load``) holds a final result: its current round ended
    and nothing of it still runs on its Hive (it waits to be reviewed, landed or re-sent)."""
    res = record.get("result") if isinstance(record, dict) else None
    return isinstance(res, dict) and res.get("ended") in _FINAL and res.get("provisional") is not True


#: the kinds of token a run's ledger rows count
_TOKEN_KINDS = ("input", "output", "cache_read", "cache_write")


def _utc(at: Any) -> Optional[datetime]:
    """An ISO time as UTC; a time with no zone is taken as UTC (a Hive runs in UTC)."""
    if not isinstance(at, str):
        return None
    try:
        t = datetime.fromisoformat(at.replace("Z", "+00:00"))
    except ValueError:
        return None
    return t if t.tzinfo else t.replace(tzinfo=timezone.utc)


def spend_of(dispatch_ids: Iterable[str], conn: Any = None,
             until: Optional[dict[str, Any]] = None) -> dict[str, dict]:
    """Each run's spend rows in the usage ledger, summed: ``{dispatch_id: {tokens, cost_usd,
    models, rows}}`` (a run with no row is absent). ``until``: a run's recorded end
    (``ended_at``); its rows after that (plus ``_END_SLACK_S``) are a later turn the
    record does not show yet and are left out. ``models``: the registry's short names,
    sorted; a model the registry does not know is ``"other"`` (a Hive's text never gets
    in). Read-only; an unreadable ledger is an empty answer."""
    ids = sorted({i for i in dispatch_ids if isinstance(i, str) and DISPATCH_ID_RE.fullmatch(i)})
    if not ids:
        return {}
    from datetime import timedelta
    from core import usage_report
    from model_registry import MODEL_NAMES, normalize_short_name
    ends = {i: e + timedelta(seconds=_END_SLACK_S) for i in ids
            if (e := _utc((until or {}).get(i))) is not None}
    own = conn is None
    try:
        conn = conn or usage_report.connect()
    except Exception as e:  # noqa: BLE001 — the result still shows the record's figures
        logger.debug("swarm_out_results: ledger not readable (%s)", type(e).__name__)
        return {}
    out: dict[str, dict] = {}
    try:
        for start in range(0, len(ids), 500):            # under SQLite's variable limit
            part = ids[start:start + 500]
            marks = ",".join("?" * len(part))
            for did, at, model, i, o, cr, cw, cost in conn.execute(
                    "SELECT dispatch_id, at_utc, model, input, output, cache_read, cache_write, cost_usd "
                    f"FROM usage_ledger WHERE kind = 'spend' AND dispatch_id IN ({marks})", part):
                end = ends.get(did)
                t = _utc(at)
                if end is not None and t is not None and t > end:
                    continue
                s = out.setdefault(did, {"tokens": dict.fromkeys(_TOKEN_KINDS, 0), "cost_usd": None,
                                         "models": set(), "rows": 0})
                for k, v in zip(_TOKEN_KINDS, (i, o, cr, cw)):
                    s["tokens"][k] += int(v or 0)
                if isinstance(cost, (int, float)) and math.isfinite(cost) and cost >= 0:
                    s["cost_usd"] = (s["cost_usd"] or 0.0) + float(cost)
                name = normalize_short_name(model) if model else ""
                if name:
                    s["models"].add(name if name in MODEL_NAMES else "other")
                s["rows"] += 1
    except Exception as e:  # noqa: BLE001
        logger.debug("swarm_out_results: ledger read failed (%s)", type(e).__name__)
        return {}
    finally:
        if own:
            conn.close()
    for s in out.values():
        s["models"] = sorted(s["models"])
    return out


def _usage(res: dict, spend: Optional[dict]) -> dict[str, Any]:
    """The tokens, cost and models a result shows. The ledger's rows are the spend once
    the run has ended and they hold at least what the CLI counted; until then the
    record's figures stand in, each kind at least the larger of the two counts, and the
    tokens are a lower bound (``tokens_partial``). A kind the record never counted (a
    record kept before the cache was counted) stays unknown unless the ledger has it."""
    tokens = res.get("tokens")
    rec = ({"input": _int(tokens.get("input")), "output": _int(tokens.get("output")),
            "cache_read": _opt_int(tokens.get("cache_read")),
            "cache_write": _opt_int(tokens.get("cache_write"))}
           if isinstance(tokens, dict) else None)
    cost = res.get("cost_usd")
    rec_cost = (cost if isinstance(cost, (int, float)) and not isinstance(cost, bool)
                and math.isfinite(cost) and cost >= 0 else None)
    rec_partial = res.get("cost_partial") is not False
    if not spend or not spend.get("rows"):
        return {"tokens": rec, "tokens_partial": rec is not None, "cost_usd": rec_cost,
                "cost_partial": rec_partial, "models": None}
    led, led_cost = spend["tokens"], spend.get("cost_usd")
    models = list(spend.get("models") or [])
    final = res.get("ended") in _FINAL and res.get("provisional") is not True
    if final and led_cost is not None and (rec_cost is None or led_cost >= rec_cost - _COST_EPS):
        # an ended run whose ledger holds at least what the CLI counted: it is the spend
        return {"tokens": dict(led), "tokens_partial": False, "cost_usd": round(led_cost, 6),
                "cost_partial": rec_partial and not (rec_cost is not None and led_cost > rec_cost + _COST_EPS),
                "models": models}
    both: dict[str, Optional[int]] = {}
    for k in _TOKEN_KINDS:
        r, l = (rec or {}).get(k), int(led.get(k) or 0)
        both[k] = None if (r is None and l == 0 and rec is not None) else max(l, r or 0)
    best = max((c for c in (rec_cost, led_cost) if c is not None), default=None)
    return {"tokens": both, "tokens_partial": True, "cost_usd": best,
            "cost_partial": rec_partial or best is None or not final, "models": models}


def public(record: Optional[dict], declared: Any = None, agent: Any = None,
           spend: Optional[dict] = None) -> Optional[dict]:
    """The result as ``/runs`` carries it, which the CLI prints and the local agent
    reads: built field by field from enums, fixed value lists, numbers, shas and a
    pipeline run id of its fixed shape. No other string the Hive chose gets in: a repository appears under the URL, ref and
    directory this Host sent (``declared``, the dispatch log row's ``repos``; a
    repository the Hive reports that was not declared is left out), and a change card
    of another repository has no name. The reply, error messages, audit details,
    file paths and tool names are served to the panel only (``/runs/{id}/result``)."""
    from core.run_protocol.lifecycle import PROFILE_STAGES
    from core.pipeline_stage_events import RUN_END_STATUSES
    res = (record or {}).get("result")
    if not isinstance(res, dict):
        return None
    hosts = _declared(declared)
    work = res.get("work") if isinstance(res.get("work"), dict) else {}
    steps = work.get("steps") if isinstance(work.get("steps"), dict) else {}
    human = work.get("human") if isinstance(work.get("human"), dict) else {}
    err = res.get("error")
    error = None
    if isinstance(err, dict):
        error = {"code": err.get("code") if err.get("code") in ERROR_CODES else "other"}
    usage = _usage(res, spend)
    p = res.get("pipeline")
    pipeline = None
    if isinstance(p, dict):
        audit = [{"dim": a["dim"], "verdict": a.get("verdict") if a.get("verdict") in _VERDICTS else None,
                  "detail": None}
                 for a in (p.get("audit") or []) if isinstance(a, dict) and a.get("dim") in _DIMS]
        pipeline = {"run_id": _match(_RUN_ID_RE, p.get("run_id")), "profile": _one_of(p.get("profile"), PROFILE_STAGES),
                    "status": _one_of(p.get("status"), RUN_END_STATUSES),
                    "landing": _one_of(p.get("landing"), _LANDINGS),
                    "landed_sha": _match(_SHA_RE, p.get("landed_sha")), "audit": audit[:5]}
        if isinstance(p.get("open_findings"), list):
            # counts only: the files and the findings' words are the Hive's (``read`` has them)
            # code no review saw at all has no list: unknown, never 0
            unknown = bool(p.get("unreviewed_unknown"))
            pipeline["unreviewed_unknown"] = unknown
            pipeline["unreviewed_total"] = None if unknown else _int(p.get("unreviewed_total"))
            pipeline["open_findings_total"] = _int(p.get("open_findings_total"))
            pipeline["closed_unjudged_total"] = len(p.get("closed_unjudged") or [])
            pipeline["open_high"] = sum(1 for f in p["open_findings"] if isinstance(f, dict)
                                        and f.get("severity") in ("CRITICAL", "HIGH"))
    repos = work.get("repos")
    names = {d.rsplit("/", 1)[-1] for d in hosts}
    return {
        "ended": res.get("ended") if res.get("ended") in ENDED else "no_record",
        "provisional": res.get("provisional") is True,
        "outcome_recorded": res.get("outcome_recorded") is True,
        "hive_records_outcomes": res.get("hive_records_outcomes") is True,
        "error": error, "ended_at": _match(_TIME_RE, res.get("ended_at")),
        "turns": _int(res.get("turns")), "older_turns_not_read": res.get("older_turns_not_read") is True,
        "active_s": _opt_int(res.get("active_s")),
        "active_partial": res.get("active_partial") is True,
        # each round's start, end and own time, and who started it (the latest rounds)
        "turn_spans": [{"start": _match(_TIME_RE, x.get("start")), "end": _match(_TIME_RE, x.get("end")),
                        "active_s": _opt_int(x.get("active_s")), "by": _one_of(x.get("by"), SPAN_BY)}
                       for x in (res.get("turn_spans") or [])[-MAX_SPANS:] if isinstance(x, dict)]
        if isinstance(res.get("turn_spans"), list) else [],
        # when this result first came back final (``_final_mark``); None for another end
        "final_at": _match(_TIME_RE, (record or {}).get("final_at"))
        if (record or {}).get("final_of") == res.get("ended_at") else None,
        # the ledger's spend when it has the run's rows, else the record's (_usage); a
        # record kept before the cache was counted has no cache keys: None, so the panel
        # says the total is not known rather than showing input + output alone
        **usage,
        "report_chars": _int(res.get("report_chars")),
        "kinds": [k for k in (res.get("kinds") or []) if k in _KINDS],
        "work": {
            "repos": [_public_repo(r, hosts[r["dir"]]) for r in repos
                      if isinstance(r, dict) and isinstance(r.get("dir"), str) and r["dir"] in hosts]
            if isinstance(repos, list) else None,
            "repos_omitted": _int(work.get("repos_omitted")),
            "changes": [{"root": None, "repo": _one_of(c.get("repo"), names),
                         "files": _int(c.get("files")), "added": _int(c.get("added")),
                         "deleted": _int(c.get("deleted")),
                         "landed": [x for x in (c.get("landed") or []) if _match(_SHA_RE, x)][:20]}
                        for c in (work.get("changes") or []) if isinstance(c, dict)],
            "files": [{"kind": f.get("kind") if f.get("kind") in _FILE_KINDS else "other"}
                      for f in (work.get("files") or []) if isinstance(f, dict)],
            "files_omitted": _int(work.get("files_omitted")),
            "steps": {"total": _int(steps.get("total")), "failed": _int(steps.get("failed")),
                      "agents": _int(steps.get("agents")), "by_tool": {}},
            "human": {k: _int(human.get(k)) for k in ("approved", "denied", "unanswered", "answered_questions", "said")},
            "host_handled": _int(work.get("host_handled")),
            "host_said": _int(work.get("host_said")),
        },
        "look": _public_look(res.get("look")),
        "pipeline": pipeline,
        "dropped": _int(res.get("dropped")),
        **_public_agent(res, agent, (record or {}).get("dispatch_id")),
        "lessons": _public_lessons(record),
    }


_DIGEST_RE = re.compile(r"[0-9a-f]{64}")
_LESSON_ERROR_RE = re.compile(r"not_supported|bad_session|too_large|hive_unusable|hive_silent|unexpected_body|not_queued|http_\d{3}")


def _public_lessons(record: Optional[dict]) -> Optional[dict]:
    """The run's lessons as counts (core/hive_lessons): how many are kept here, how many
    wait for the person (``pending``), how many went to this machine's judge and what it
    decided (``written`` / ``rejected`` / ``judging``, from ``lesson_states`` read by
    ``_read_kept``), how many were skipped (another scope or kind) or refused."""
    les = (record or {}).get("lessons")
    if not isinstance(les, dict):
        return None
    st = (record or {}).get("lesson_states")
    st = st if isinstance(st, dict) else {}
    cands = les.get("candidates")
    err = les.get("error")
    return {"returned": _int(les.get("returned")),
            # waiting for the person (design 2026-10-29 §7 D3), and whether they took some
            "pending": _int(les.get("pending")), "accepted": isinstance(les.get("accepted_at"), str),
            "sent": len(cands) if isinstance(cands, list) else 0,
            "written": _int(st.get("written")), "rejected": _int(st.get("rejected")),
            "judging": _int(st.get("pending")),
            "skipped": _int(les.get("skipped")),
            "refused": len(les["refused"]) if isinstance(les.get("refused"), list) else 0,
            # the waiting units, as this machine's hashes: what an accept takes
            "digests": [x for x in (les.get("digests") if isinstance(les.get("digests"), list) else [])
                        if isinstance(x, str) and _DIGEST_RE.fullmatch(x)][:_int(les.get("pending"))],
            "error": err if isinstance(err, str) and _LESSON_ERROR_RE.fullmatch(err) else None}


def _status(row: dict, hive_status: Optional[str], kept: Optional[dict]) -> str:
    if not row.get("session_id"):
        return "not_applicable"
    if kept and kept.get("result") is not None:
        return "fetched"
    if hive_status == "gone":
        return "not_applicable"
    if kept and kept.get("fetch_error"):
        return "failed"
    return "pending"


def _without_text(rec: Optional[dict]) -> Optional[dict]:
    """A record without what ``public`` never passes on and that makes up most of it: the
    reply and each repository's file and commit lists (their counts stay)."""
    res = (rec or {}).get("result")
    if not isinstance(res, dict):
        return rec
    res = {k: v for k, v in res.items() if k != "report"}
    work = res.get("work")
    if isinstance(work, dict) and isinstance(work.get("repos"), list):
        res["work"] = {**work, "repos": [{k: v for k, v in r.items() if k not in ("files", "commits")}
                                         if isinstance(r, dict) else r for r in work["repos"]]}
    return {**(rec or {}), "result": res}


def _kept_for_list(dispatch_id: str) -> Optional[dict]:
    """The run's record as the list needs it: a settled run's is kept while its file is
    unchanged (core/record_cache; shared, never change it), any other's read from disk."""
    from core import record_cache, swarm_out_settle
    p = _path(dispatch_id)
    if p is None or not swarm_out_settle.is_settled(swarm_out_settle.look(dispatch_id)):
        return load(dispatch_id)
    return record_cache.read(p, lambda: _without_text(load(dispatch_id)), lambda rec: rec is not None)


def _read_kept(ids: list[str]) -> dict[str, Optional[dict]]:
    out = {i: _kept_for_list(i) for i in ids}
    for i, rec in out.items():
        les = (rec or {}).get("lessons")
        if isinstance(les, dict) and les.get("candidates"):
            from core import hive_lessons
            out[i] = {**(rec or {}), "lesson_states": hive_lessons.states(les["candidates"])}
    return out


async def attach(rows: list[dict], status_of: dict[str, Optional[str]]) -> None:
    """Add ``result`` / ``result_status`` / ``result_error`` / ``result_checked_at`` to
    each row from its kept record, and start the checks that are due (in the
    background: this poll returns what is kept, the next one sees the new result)."""
    ids = [r.get("dispatch_id") or "" for r in rows]
    def _read() -> tuple[dict, dict]:
        kept = _read_kept(ids)
        # only a run with a kept result shows tokens and cost; up to its recorded end
        ends = {i: k["result"].get("ended_at") for i, k in kept.items()
                if k and isinstance(k.get("result"), dict)}
        return kept, spend_of(list(ends), until=ends)
    kept, spend = await asyncio.to_thread(_read)
    for r in rows:
        k = kept.get(r.get("dispatch_id") or "")
        st = status_of.get(r.get("hive_id"))
        r["result"] = public(k, r.get("repos"), r.get("project_agent"), spend.get(r.get("dispatch_id") or ""))
        r["result_status"] = _status(r, st, k)
        r["result_error"] = (k or {}).get("fetch_error")
        r["result_checked_at"] = (k or {}).get("checked_at")
        if check_due(r, st, k):
            _start_check(r)
