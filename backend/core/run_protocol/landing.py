"""Authorized Pipeline v1 landing and manual-run recovery protocol.

Public symbols:
- ``record_untracked`` — log the untracked, non-ignored files a landing's code tree takes.
- ``prepare_request`` — land_intent → REPORT → tree guards → land_request.
- ``request_event`` — the logged land_request payload: the only source execution reads.
- ``approve_from_event`` — the daemon's ``auth`` fact after the person approved (C1, C3).
- ``consume_authorization`` — one-use consume under the run lock; a second is integrity (C6).
- ``execute_request`` — exact tree recheck against the event, consume, commit-tree, land.
- ``LandingError`` — a deterministic guard, authorization, or git failure.
"""
from __future__ import annotations

import copy
import dataclasses
import hashlib
import json
import logging
import os
import re
import subprocess
import time
import uuid
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence

from core import process_group
from core.run_protocol import auth, checks, git_tree, tree
from core.run_protocol.store import NEXT, AuditStore

logger = logging.getLogger(__name__)


class LandingError(RuntimeError):
    """Landing evidence, authorization, tree identity, or integration is invalid."""


def _evaluate(ids: list[str], context: checks.CheckContext) -> dict[str, tuple[bool, str]]:
    return {check_id: checks.evaluate(check_id, context) for check_id in ids}


def _require(results: Mapping[str, tuple[bool, str]]) -> None:
    failed = {check_id: detail for check_id, (passed, detail) in results.items() if not passed}
    if failed:
        raise LandingError(f"landing guards failed: {failed}")


def record_untracked(store: AuditStore, repos: Mapping[str, str], run_id: str, *,
                     at: str, landing: str) -> dict[str, list[str]]:
    """Log, as one metric(delivery_untracked) event, every repo's files that its code
    tree leaves out because they are untracked (not ignored, never added to git) in the
    run's worktree. Both landings call it after building the code trees and before
    land_intent, so the REPORT rendered from the events before land_intent lists them,
    and every later audit rebuild still has them once the worktree is gone. *landing* is
    the request_id (run-land) or stage_attempt_event_id (land) the land event will name,
    so the audit shows the list of the landing that landed (audit.select_untracked). The
    list goes into a blob: a path list can pass the event line limit. A listing that
    fails is logged with its reason instead of stopping the landing."""
    from core.run_protocol.audit import UNTRACKED_METRIC
    reserved = (tree.reserved_dir(run_id),)
    files: dict[str, list[str]] = {}
    reason = None
    try:
        for name, root in sorted(repos.items()):
            paths = git_tree.untracked_files(root, reserved)
            if paths:
                files[name] = paths
    except git_tree.GitTreeError as exc:
        files, reason = {}, f"untracked files could not be listed: {exc}"
    attempt = 1 + sum(event.get("kind") == "metric"
                      and event.get("payload", {}).get("name") == UNTRACKED_METRIC
                      for event in store.read_events())
    blob = store.put_blob(json.dumps({"files": files}, sort_keys=True,
                                     ensure_ascii=False).encode("utf-8"))
    payload: dict[str, Any] = {"name": UNTRACKED_METRIC,
                               "value": sum(len(paths) for paths in files.values()),
                               "files_blob": blob, "landing": landing}
    if reason:
        payload["reason"] = reason
    store.append_new(writer=store.authority.writer("cli"), kind="metric", at=at,
                     stage="deliver", attempt=attempt, payload=payload)
    return files


def prepare_request(
    store: AuditStore, *, run_id: str, session_id: str, action: str,
    repos: Mapping[str, str], context: checks.CheckContext, at: str,
    render_report: Callable[[str, Mapping[str, tuple[bool, str]]], bytes],
    note: str | None = None, request_id: str,
    integration_roots: Mapping[str, str] | None = None,
    branches: Mapping[str, str] | None = None,
    trusted: Mapping[str, Sequence[str]] | None = None,
) -> dict[str, Any]:
    """Prepare a one-use manual landing request without committing anything. Every
    fact execution and the approval card need is in the logged land_request event
    (C1); the JSON the CLI also writes is only for display. *branches* and *trusted*: each
    repo's integration branch and the upstream commits the engine saw, for where its main
    checkout stands at the landing (``run_worktree.landing_base``)."""
    if action not in ("land", "land_skip_tests"):
        raise LandingError("manual landing action must be land or land_skip_tests")
    if note is not None and (not isinstance(note, str) or len(note) > auth.NOTE_MAX):
        raise LandingError(f"--note is limited to {auth.NOTE_MAX} characters")
    guard_ids = (["LG-3", "LG-4"] if action == "land_skip_tests"
                 else ["LG-1", "LG-3", "LG-4"])
    from core.run_protocol.documents import close_interrupted_attempt
    close_interrupted_attempt(store, at=at)
    prior_attempts = [event for event in store.read_events()
                      if event.get("kind") == "stage_attempt" and event.get("stage") == "land"]
    attempt_number = len(prior_attempts) + 1
    attempt_event, _ = store.append_new(
        writer=store.authority.writer("cli"), kind="stage_attempt", at=at,
        stage="land", attempt=attempt_number, payload={"check_ids": guard_ids})
    code_trees = tree.build_code_trees(repos, run_id, git_tree.write_tree, git_tree.list_reserved)
    roots = dict(integration_roots or {})
    if set(roots) != set(repos):
        raise LandingError("manual landing needs every repo's integration root")
    # the run's own fork point is its base; LG-4 holds when main has not moved past it
    # (a main only behind a base its upstream has is fast-forwarded there first)
    run_bases = dict(context.run.get("run_bases") or {})
    from core import run_worktree
    heads = {name: run_worktree.landing_base(roots[name], (branches or {}).get(name),
                                             run_bases.get(name), (trusted or {}).get(name, ()))
             for name in repos}
    run_facts = {**dict(context.run), "code_trees": code_trees, "landing_bases": heads,
                 "run_bases": run_bases, "skip_tests": action == "land_skip_tests"}
    current = dataclasses.replace(context, events=tuple(store.read_events()), run=run_facts)
    pre_ids = [] if action == "land_skip_tests" else ["LG-1"]
    pre = _evaluate(pre_ids, current)
    for check_id, (passed, detail) in pre.items():
        store.append_new(
            writer=store.authority.writer("cli"), kind="check", at=at,
            stage="land", attempt=attempt_number,
            payload={"stage_attempt_event_id": attempt_event["event_id"],
                     "check_id": check_id, "passed": passed, "detail": detail})
    _require(pre)
    # before land_intent: the REPORT rendered below reads it
    record_untracked(store, repos, run_id, at=at, landing=request_id)
    intent, _ = store.append_new(
        writer=store.authority.writer("cli"), kind="land_intent", at=at,
        stage="deliver", attempt=attempt_number, payload={"request_id": request_id},
    )
    report = render_report(request_id, pre)
    if not isinstance(report, bytes):
        raise LandingError("REPORT renderer must return bytes")
    report_sha = store.put_blob(report)
    render, _ = store.append_new(
        writer=store.authority.writer("cli"), kind="render", at=at,
        stage="deliver", attempt=attempt_number,
        payload={"document": "REPORT", "blob_sha": report_sha},
    )
    bindings = tree.build_delivery_trees(
        repos, run_id, code_trees, report, report_sha, git_tree.list_reserved)
    run_facts["lg3_args"] = {
        "repos": repos, "run_id": run_id, "bindings": bindings,
        "rendered_report_sha": report_sha, "diff_trees": git_tree.diff_trees,
    }
    post_context = dataclasses.replace(
        context, events=tuple(store.read_events()), run=run_facts)
    post_ids = ["LG-3", "LG-4"]
    post = _evaluate(post_ids, post_context)
    for check_id, (passed, detail) in post.items():
        store.append_new(
            writer=store.authority.writer("cli"), kind="check", at=at,
            stage="land", attempt=attempt_number,
            payload={"stage_attempt_event_id": attempt_event["event_id"],
                     "check_id": check_id, "passed": passed, "detail": detail})
    dv1 = _evaluate(["DV-1"], post_context)
    _require({**post, **dv1})
    normalized = {name: {key: row[key] for key in ("code_tree", "delivery_tree", "report_sha")}
                  for name, row in bindings.items()}
    bases = dict(run_bases)
    request = auth.make_request(request_id=request_id, session_id=session_id,
                                run_id=run_id, action=action, bindings=normalized, note=note)
    guard_ids = [*pre_ids, *post_ids]
    from core.run_protocol.store import StoreError
    try:
        event, _ = store.append_new(
            writer=store.authority.writer("cli"), kind="land_request", at=at,
            stage="deliver", attempt=attempt_number,
            payload={"request_id": request_id, "action": action,
                     "binding_digest": request["binding_digest"], "request": request,
                     "report_sha": report_sha, "bases": bases,
                     "guard_attempt_event_id": attempt_event["event_id"],
                     "guard_check_ids": guard_ids},
        )
    except StoreError as exc:   # e.g. too many repos for one logged event line
        raise LandingError(f"land_request could not be recorded: {exc}") from exc
    return {"request": request, "event": event, "bindings": normalized,
            "bases": bases, "report_sha": report_sha, "render_event_id": render["event_id"]}


AUTH_TTL_SECONDS = 30 * 60


def request_event(store: AuditStore, request_id: str) -> dict[str, Any]:
    """The land_request payload for *request_id* (C1: the only source). read_events
    verifies every checksum and the hash chain; the lifecycle validated the payload
    when it was appended."""
    found = [event for event in store.read_events() if event.get("kind") == "land_request"
             and event.get("payload", {}).get("request_id") == request_id]
    if len(found) != 1 or not isinstance(found[0]["payload"].get("request"), Mapping):
        raise LandingError(f"no land_request {request_id!r} in this run's audit log")
    return copy.deepcopy(found[0]["payload"])


def approve_from_event(store: AuditStore, request_id: str, *, now: float,
                       at: str, authorized_by: str) -> dict[str, Any]:
    """Hook-side approval, written by the DAEMON after the command was approved: the
    ``auth`` fact for exactly the request the logged land_request names (C1, C3).
    *authorized_by* (required) comes from the approval record: ``person``, or ``host`` for
    the agent that answers for the run: on a Hive the dispatching agent (design
    2026-10-31-hive-approvals §2.4), on this machine the run's own agent landing it
    (security_hooks.AGENT_AUTHORIZED_ACTIONS); the person's carries no such field, as
    before. Anything else raises LandingError."""
    if authorized_by not in ("person", "host"):
        raise LandingError(f"an authorization is the person's or the host's, not {authorized_by!r}")
    request = request_event(store, request_id)["request"]
    payload = {"request_id": request["request_id"], "session_id": request["session_id"],
               "run_id": request["run_id"], "action": request["action"],
               "binding_digest": request["binding_digest"],
               "expires_at": now + AUTH_TTL_SECONDS}
    if authorized_by == "host":
        payload["authorized_by"] = "host"
    event, _ = store.append_new(
        writer=store.authority.writer("hook"), kind="auth", at=at, payload=payload,
    )
    return event


def consume_authorization(store: AuditStore, request_id: str, *, session_id: str,
                          bindings: Mapping[str, Any], at: str, now: float) -> dict[str, Any]:
    """Consume the hook's ``auth`` for *request_id* once: it must exist, be unexpired,
    unconsumed, and bind exactly *bindings*. The check and the append happen under the
    run lock (the store's validator folds the chain there); a second consumption is
    refused and recorded as integrity (C6)."""
    from core.run_protocol import lifecycle
    from core.run_protocol.store import StoreError
    request = request_event(store, request_id)["request"]
    events = store.read_events()
    grants = [event for event in events if event.get("kind") == "auth"
              and event.get("producer") == "hook"
              and event["payload"].get("request_id") == request_id
              and event["payload"].get("binding_digest") == request["binding_digest"]]
    if not grants:
        raise LandingError("no approval recorded for this request (the hook writes it "
                           "when the person approves the command)")
    auth_event_id, grant = grants[-1]["event_id"], grants[-1]["payload"]
    if any(event.get("kind") == "auth_consumed"
           and event["payload"].get("auth_event_id") == auth_event_id for event in events):
        _record_double_consume(store, request_id, auth_event_id, at)
        raise LandingError("authorization already consumed; prepare a new landing request")
    oracle = auth.AuthorizationOracle()
    expires_at = float(grant["expires_at"])
    oracle.issue(request, auth_event_id=auth_event_id,
                 decided_at=expires_at - AUTH_TTL_SECONDS, expires_at=expires_at)
    result = oracle.consume(request_id=request_id, session_id=session_id,
                            run_id=request["run_id"], action=request["action"],
                            bindings=bindings, now=now)
    if not result.ok or result.consumption is None:
        raise LandingError(result.reason)
    try:
        consumed, _ = store.append_new(
            writer=store.authority.writer("cli"), kind="auth_consumed", at=at,
            stage="deliver", attempt=1, payload=result.consumption)
    except (StoreError, lifecycle.LifecycleError, ValueError) as exc:
        if "already consumed" in str(exc) or "already exists" in str(exc):
            _record_double_consume(store, request_id, auth_event_id, at)
            raise LandingError("authorization already consumed; prepare a new landing "
                               "request") from exc
        raise
    return {"request": request, "consumed": consumed, "consumption": result.consumption}


def _unpaired_consumption(store: AuditStore, request_id: str,
                          session_id: str) -> "dict[str, Any] | None":
    """The logged ``auth_consumed`` of *request_id* that no ``land`` / ``partial_land``
    answers yet, when this same session consumed it; else None."""
    events = store.read_events()
    answered = {(event.get("payload") or {}).get("auth_consumed_event_id")
                for event in events if event.get("kind") in ("land", "partial_land")}
    for event in reversed(events):
        payload = event.get("payload") or {}
        if event.get("kind") == "auth_consumed" and payload.get("request_id") == request_id:
            if event.get("event_id") in answered or payload.get("session_id") != session_id:
                return None
            return event
    return None


def _record_double_consume(store: AuditStore, request_id: str, auth_event_id: str,
                           at: str) -> None:
    from core.run_protocol import events as ev
    from core.run_protocol.store import StoreError
    try:
        store.append_new(
            writer=store.authority.writer("cli"), kind="integrity", at=at,
            ordinal=NEXT,
            payload={"conflict_id": f"auth_consumed:{auth_event_id}:{len(store.read_events())}",
                     "conflict_type": "auth_consumed_twice",
                     "first_hash": auth_event_id, "new_hash": request_id})
    except (StoreError, ev.EventError, ValueError) as exc:
        # the refusal still reaches the caller; only the integrity row is lost
        import logging
        logging.getLogger(__name__).warning("integrity row for %s not written: %s",
                                            request_id, exc)


def check_message(message: str) -> str:
    """*message* without trailing whitespace; LandingError when it is empty."""
    text = str(message or "").rstrip()
    if not text:
        raise LandingError("landing commit message is empty")
    return text


def with_trailer(message: str, trailer: str, extra: Sequence[str] = ()) -> str:
    """*message* with the repo's landing *trailer* line and the *extra* trailer lines
    (``Agent-Run: <run_id>``, ``Hive-Dispatch: <id>``: which agent run made the commit)
    added once each if missing, as one trailer paragraph (none when all are empty). The
    trailer comes from the repo's ``.swarmai/pipeline.toml`` (``repo_pipeline_config``),
    frozen in the landing plan."""
    text = check_message(message)
    if not extra:
        # unchanged since before *extra*: a landing plan froze this message's hash
        if not trailer or trailer in text.splitlines():
            return text + "\n"
        return f"{text}\n\n{trailer}\n"
    present = set(text.splitlines())
    lines = [t for t in (trailer, *extra) if t and t not in present]
    if not lines:
        return text + "\n"
    last = text.rsplit("\n\n", 1)[-1]
    if "\n\n" in text and all(_TRAILER_LINE.match(line) for line in last.splitlines()):
        # the message already ends in a trailer paragraph: git reads trailers only from
        # the last paragraph, so the new lines join it rather than start another
        return text + "\n" + "\n".join(lines) + "\n"
    return text + "\n\n" + "\n".join(lines) + "\n"


#: a git trailer line (``Key: value``), as ``git interpret-trailers`` reads one
_TRAILER_LINE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9-]*: \S")


def run_trailer(run_id: str) -> str:
    """The trailer line naming the pipeline run that landed a commit, so a reader of the
    history tells an agent run's commit from a person's. Not written in a repository whose
    Brain turned attribution off (``repo_attribution.attribution_off``): the landing's
    reflog stamp (``swarm-land run/<id>``) names the run there (``ship_ledger``)."""
    return f"Agent-Run: {run_id}"


def _swarm_ident() -> str:
    from core.repo_pipeline_config import SWARM_IDENTITY
    return f"{SWARM_IDENTITY[0]} <{SWARM_IDENTITY[1]}>"


def repo_ident(root: str) -> str:
    """``Name <email>`` git would use for a commit in *root* (its own user config).
    LandingError when the repo has no user configured."""
    try:
        out = _git(root, "var", "GIT_AUTHOR_IDENT")
    except LandingError as exc:
        raise LandingError(f"{root}: git has no user.name / user.email configured; set "
                           "them, or declare [landing] author = \"swarm\" in "
                           ".swarmai/pipeline.toml") from exc
    ident = out.rsplit(" ", 2)[0] if out.count(" ") >= 2 else ""
    if "<" not in ident or not ident.endswith(">"):
        raise LandingError(f"{root}: cannot read the git identity ({out[:80]!r})")
    return ident


def landing_settings(root: str, base: str) -> dict:
    """{"author": "Name <email>", "trailer": str} for one repo's landing, read from its
    ``.swarmai/pipeline.toml`` as committed in *base* (the landing's parent)."""
    from core.repo_pipeline_config import load_at
    cfg = load_at(root, base)
    author = _swarm_ident() if cfg.author == "swarm" else repo_ident(root)
    return {"author": author, "trailer": cfg.trailer}


def _ident_env(author: str) -> dict:
    name, _, email = author.rpartition(" <")
    email = email.rstrip(">")
    return {"GIT_AUTHOR_NAME": name, "GIT_AUTHOR_EMAIL": email,
            "GIT_COMMITTER_NAME": name, "GIT_COMMITTER_EMAIL": email}


def _row_settings(row: Mapping[str, Any]) -> dict:
    """A plan row's frozen {"author", "trailer"}, and its ``run_trailer`` when it has one.
    Every plan row carries author and trailer (written at its first landing attempt); a
    row without them is from a pipeline this one does not read (no old-run
    compatibility, design usable-by-anyone r16) → LandingError. ``run_trailer`` (the
    ``Agent-Run`` line) is on every row written since it existed, except a repo whose
    Brain turned attribution off; a row without it lands with the message it froze,
    without the line. A row is frozen at the run's first landing attempt and kept as it
    is (its ``message_sha`` is how a retry adopts a commit a crash already landed), so a
    Brain's ``attribution`` changed after that attempt applies from the next run."""
    author = row.get("author") if isinstance(row, Mapping) else None
    trailer = row.get("trailer") if isinstance(row, Mapping) else None
    if not isinstance(author, str) or not author or not isinstance(trailer, str):
        raise LandingError("landing plan row has no author / trailer; this run's landing "
                           "state is not from this pipeline version")
    out = {"author": author, "trailer": trailer}
    if isinstance(row.get("run_trailer"), str) and row["run_trailer"]:
        out["run_trailer"] = row["run_trailer"]
    return out


def _row_message(message: str, row: Mapping[str, Any]) -> str:
    """The exact commit message of one plan row."""
    settings = _row_settings(row)
    return with_trailer(message, settings["trailer"],
                        (settings["run_trailer"],) if settings.get("run_trailer") else ())


def _row_author(row: Mapping[str, Any]) -> str:
    return _row_settings(row)["author"]


def _git(root: str, *args: str, env: Mapping[str, str] | None = None) -> str:
    try:
        # surrogateescape: a file name that is not UTF-8 (git prints it raw on stderr when
        # it refuses a checkout) must not turn the refusal into a decode error
        result = process_group.run(["git", "-C", root, *args], check=True,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                text=True, errors="surrogateescape", timeout=120,
                                env=dict(env) if env else None)
    except (OSError, subprocess.SubprocessError) as exc:
        raise LandingError(f"git {' '.join(args[:2])} failed: {exc}") from exc
    return result.stdout.strip()




class PartialLanding(LandingError):
    """Every repo passed the pre-check, yet a fast-forward failed after at least one
    repo had moved (another session raced the window). *landed* is repo -> commit."""

    def __init__(self, message: str, *, landed: Mapping[str, str], failed: str,
                 unsettled: Sequence[str] = ()):
        super().__init__(message)
        self.landed, self.failed = dict(landed), failed
        self.unsettled = sorted(set(unsettled) & set(self.landed))


def _prepare_commit(root: str, base: str, delivery_tree: str, message: str, *,
                    author: str, branch: str | None = None,
                    trusted: Sequence[str] = ()) -> str:
    """Phase 1 for one repo: everything that can fail, and no ref moves (§A3.7).
    The integration branch is still at *base*, or only behind it on its upstream
    (``run_worktree.landing_base`` on *branch*, *base* one of *trusted*: phase 2
    fast-forwards it there first, ``_catch_up``); the commit object is written; and git
    itself, in a dry run of the same two-tree checkout ``merge --ff-only`` performs,
    confirms the main checkout's index and files (tracked, untracked, case aliases,
    directory/file swaps, symlinks, gitlinks) let it through. Predicting this in
    Python instead was the round-1 review's HIGH finding."""
    if _git(root, "rev-parse", "HEAD") != base:
        from core import run_worktree
        if not branch or run_worktree.landing_base(root, branch, base, trusted) != base:
            raise LandingError("integration branch moved since the run's base")
    commit = _git(root, "commit-tree", delivery_tree, "-p", base, "-m", message,
                  env={**os.environ, **_ident_env(author)})
    if len(commit) != 40:
        raise LandingError("commit-tree returned invalid sha")
    try:
        _git(root, "read-tree", "-n", "-m", "-u", "HEAD", commit)
    except LandingError as exc:
        raise LandingError(f"the main checkout would refuse the fast-forward "
                           f"(an uncommitted change is in the way{_in_the_way(root, base, commit)}): "
                           f"{exc}") from exc
    return commit


#: paths named in a refused fast-forward's message (the rest are counted)
_WAY_LISTED = 5


def _in_the_way(root: str, base: str, commit: str) -> str:
    """The uncommitted files of the main checkout *root* that the landing *base*..*commit*
    also changes, each with the path-limited git discard that undoes it there
    (core.worktree_write_gate ``main_undo_command``: a run may undo its own stray copy;
    the discard rule and the git shim save it first and refuse over another session's
    work), as text for the refusal; '' when git cannot tell. Read-only, and never raises:
    it runs inside the refusal, which must stand whatever happens here."""
    try:
        return _way_text(root, base, commit)
    except Exception as exc:  # a hint only: the refusal stands without it
        logger.warning("landing: the files in the way of %s could not be listed: %s", root, exc)
        return ""


def _utf8(text: str) -> bool:
    try:
        text.encode("utf-8")
    except UnicodeEncodeError:
        return False
    return True


def _way_text(root: str, base: str, commit: str) -> str:
    """``_in_the_way``'s text (it may raise; ``_in_the_way`` does not)."""
    from core.worktree_write_gate import main_undo_command

    def raw(*args: str) -> list[str]:
        # not _git: it strips the output, and a status row starts with a space (" M a.py");
        # bytes, so a file name that is not UTF-8 cannot raise
        p = process_group.run(["git", "-C", root, "-c", "core.fsmonitor=false", *args], capture_output=True,
                           timeout=30, env={**os.environ, "GIT_OPTIONAL_LOCKS": "0"})
        if p.returncode != 0:
            raise LandingError(f"git {args[0]} failed")
        return p.stdout.decode("utf-8", "surrogateescape").split("\0")
    changed = set(raw("diff", "--name-only", "-z", "--no-renames", base, commit))
    rows = raw("status", "--porcelain=v1", "-z", "--untracked-files=all", "--no-renames")
    hits = [(r[3:], r.startswith("??")) for r in rows if len(r) > 3 and r[3:] in changed]
    if not hits:
        return ""
    # a name that is not UTF-8 cannot be written into the refusal's text (it is printed as
    # UTF-8), nor typed as a command: counted, and `git status` there shows it
    odd = [h for h in hits if not _utf8(h[0])]
    hits = [h for h in hits if _utf8(h[0])]
    shown = "; ".join(f"{path}: `{main_undo_command(root, path, untracked)}`"
                      for path, untracked in hits[:_WAY_LISTED])
    more = f" (+{len(hits) - _WAY_LISTED} more)" if len(hits) > _WAY_LISTED else ""
    if odd:
        more += (f"{'; ' if shown else ''}{len(odd)} {'more ' if shown else ''}whose names are not "
                 f"UTF-8 (`git -C {root} status` lists them)")
    how = ("undo each with the command named" if shown else
           "undo each with `git -C <main checkout> restore --staged --worktree -- <path>` (a tracked "
           "file) or `clean -f -- <path>` (an untracked one)")
    return (f": {shown}{more}. If this session wrote them, {how} (SwarmAI saves it first and "
            "refuses when another session's uncommitted work is there) and land again; otherwise "
            "ask whoever wrote them")


def _ours(root: str, commit: str, base: str, delivery_tree: str, message: str,
          author: str) -> bool:
    """*commit* is the one this landing makes: same parent and tree, the exact message
    bytes commit-tree stores, and the exact author and committer the plan names (name
    and email) — not merely a commit that happens to have the same tree."""
    try:
        parent, tree_id = _commit_identity(root, commit)
        raw = subprocess.run(["git", "-C", root, "cat-file", "commit", commit], check=True,  # lifetime: a short local git command; starts no long-lived children
                             capture_output=True, timeout=30).stdout.decode("utf-8", "replace")
    except (LandingError, OSError, subprocess.SubprocessError):
        return False
    body = raw.partition("\n\n")[2]
    return (parent, tree_id) == (base, delivery_tree) \
        and body == (message if message.endswith("\n") else message + "\n") \
        and _made_by(root, commit, author)


def _made_by(root: str, commit: str, author: str) -> bool:
    """*commit*'s author and committer are exactly *author* (``Name <email>``)."""
    try:
        raw = subprocess.run(["git", "-C", root, "cat-file", "commit", commit], check=True,  # lifetime: a short local git command; starts no long-lived children
                             capture_output=True, timeout=30).stdout.decode("utf-8", "replace")
    except (OSError, subprocess.SubprocessError):
        return False
    header = raw.partition("\n\n")[0]
    people = {line.split(" ", 1)[0]: line.split(" ", 1)[1].rsplit(" ", 2)[0]
              for line in header.splitlines() if line.startswith(("author ", "committer "))}
    return people.get("author") == author and people.get("committer") == author


def _catch_up(root: str, branch: str, base: str, trusted: Sequence[str] = ()) -> bool:
    """Bring the main checkout to the run's *base* before the run's own commit lands on it:
    nothing when it is there (False); when it is only behind *base*, a commit the engine
    trusts and its upstream has (LG-4's ``run_worktree.landing_base``: the run started from
    the upstream's tip, or its landing rebased onto it), a fast-forward to *base* as a move
    of its own (core/upstream_start ``fast_forward``: on *branch*, no operation in progress,
    and git refusing to overwrite an uncommitted change), so the upstream's commits are
    never part of the run's own landing (True). LandingError, the branch where it was, when
    it may not, or when the checkout is anywhere else (it moved since phase 1, or the
    upstream no longer has *base*): the run's commit is never merged from a HEAD that is not
    *base*."""
    from core import run_worktree, upstream_start
    if _git(root, "rev-parse", "HEAD") == base:
        return False
    if run_worktree.landing_base(root, branch, base, trusted) != base:
        raise LandingError("integration branch moved since the run's base")
    why = upstream_start.fast_forward(root, branch, base, uncommitted_ok=True)
    if why or _git(root, "rev-parse", "HEAD") != base:
        raise LandingError(f"the main checkout is behind the run's base {base[:12]} on its "
                           f"upstream and could not be fast-forwarded there: "
                           f"{why or 'it moved meanwhile'}; bring it up to date (git pull "
                           "--ff-only), then land again")
    return True


def _fast_forward(root: str, commit: str, run_id: "str | None" = None) -> None:
    """Phase 2 for one repo: the only step that moves a ref. *run_id*: the merge writes
    the landing stamp of ``run/<run_id>`` (core/session_landings.stamp), the record the
    turn's changes card reads."""
    if run_id is None:
        _git(root, "merge", "--ff-only", "-q", commit)
        return
    import os
    from core.session_landings import stamp
    action = stamp(f"run/{run_id}", _git(root, "rev-parse", "HEAD"))
    _git(root, "-c", "core.logAllRefUpdates=always", "merge", "--ff-only", "-q", commit,
         env={**os.environ, "GIT_REFLOG_ACTION": action})


class Landed(dict):
    """repo -> commit on its integration branch. ``unsettled``: repos whose branch
    moved but whose ``merge --ff-only`` failed after that (its checkout is not
    finished); the logged land event names them (K5 review r2)."""

    def __init__(self, commits: Mapping[str, str], unsettled: Sequence[str] = ()):
        super().__init__(commits)
        self.unsettled = sorted(set(unsettled))


def _atomic_progress(path: Path, value: Mapping[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(f".{path.name}.{os.getpid()}.{uuid.uuid4().hex}.tmp")
    try:
        with open(temp, "x", encoding="utf-8") as handle:
            json.dump(dict(value), handle, ensure_ascii=False, sort_keys=True, indent=2)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp, path)
    finally:
        try:
            temp.unlink()
        except FileNotFoundError:
            pass


def _commit_identity(root: str, commit: str) -> tuple[str, str]:
    return (_git(root, "rev-parse", f"{commit}^"),
            _git(root, "rev-parse", f"{commit}^{{tree}}"))


def _branch(root: str, expected: str | None) -> str:
    """The integration branch of *root*: *expected* when the run recorded one, else
    the branch checked out now. A detached main checkout has none: refused."""
    try:
        current = _git(root, "symbolic-ref", "-q", "HEAD")
    except LandingError as exc:
        raise LandingError("the main checkout has no branch checked out") from exc
    return expected if expected else current


def _same_plan(old: Any, new: Mapping[str, Mapping[str, Any]]) -> bool:
    """*old* is *new*, or *new* without fields a plan written before them lacked."""
    if not isinstance(old, Mapping) or set(old) != set(new):
        return False
    return all(isinstance(old[name], Mapping) and all(
        old[name].get(key, value) == value for key, value in new[name].items())
        for name in new)


def adoptable(integration_roots: Mapping[str, str], plan: Mapping[str, Any],
              message: str) -> bool:
    """Some repo's HEAD is the exact commit this plan makes (a crash between its
    fast-forward and every record of it): the landing must resume, not restart."""
    for name, row in (plan or {}).items():
        root = integration_roots.get(name)
        if not root or not isinstance(row, Mapping):
            continue
        try:
            head = _git(root, "rev-parse", "HEAD")
        except LandingError:
            continue
        if head != row.get("base") and _ours(root, head, row.get("base"),
                                             row.get("delivery_tree"),
                                             _row_message(message, row), _row_author(row)):
            return True
    return False


def refuse_staged_secrets(run_id: str, roots: Mapping[str, str], bases: Mapping[str, str],
                          bindings: Mapping[str, Mapping[str, str]], *,
                          skip: set[str] | frozenset[str] = frozenset()) -> None:
    """Refuse the landing, before any commit is made, when a line the run adds to a repo
    holds a credential (``git_tree.added_secrets`` over base -> delivery tree, the run's
    reserved directory left out). The error names each file and line. Both landings (``land`` and a
    person's ``run-land``) pass here: commit_repos calls it first. *skip*: repos a
    partial landing already put on their branch."""
    reserved = (tree.reserved_dir(run_id),)
    found: list[str] = []
    for name in sorted(set(roots) - set(skip)):
        try:
            hits = git_tree.added_secrets(roots[name], bases[name],
                                          bindings[name]["delivery_tree"], reserved)
        except git_tree.GitTreeError as exc:
            raise LandingError(f"{name}: the staged diff could not be scanned for secrets: {exc}") from exc
        found += [f"{name}:{path}:{line} ({kind})" for path, line, kind in hits]
    if found:
        raise LandingError(
            "landing refused: the change adds what looks like a credential in "
            + ", ".join(found[:10]) + (f" and {len(found) - 10} more" if len(found) > 10 else "")
            + ". Remove it (or, for a fixture that is not a secret, add the comment "
              "'pragma: allowlist secret' on that line), then test and land again.")


def commit_repos(
    *, run_id: str, integration_roots: Mapping[str, str], bases: Mapping[str, str],
    bindings: Mapping[str, Mapping[str, str]], message: str, progress_path: str | Path,
    branches: Mapping[str, str | None] | None = None,
    adopted: Mapping[str, str] | None = None,
    trusted: Mapping[str, Sequence[str]] | None = None,
) -> dict[str, str]:
    """Land every repo or none (design §A3.7, conformance K2).
    *trusted*: repo -> the upstream commits the engine itself saw (``run_worktree.
    landing_base``): a main checkout only behind such a base is fast-forwarded to it first.
    *adopted*: repo -> commit a logged partial_land already put on its branch; a later
    landing of the run keeps it as landed and lands only the rest (review K5 r1).

    Phase 1 checks and prepares EVERY repo while no ref has moved; phase 2 only
    fast-forwards (a main checkout only behind the run's base on its upstream first to
    that base, ``_catch_up``). A phase-2 failure after a repo moved raises ``PartialLanding``
    (the caller ends the run not_landed(partial_land)); one before any moved raises
    ``LandingError`` and nothing landed. Each repo lands on ITS integration branch:
    *branches* (the run's recorded ones) or, when none was recorded, the
    branch checked out at phase 1; the checkout must still be on it at phase 2. A
    retry verifies recorded commits against git, and adopts a fast-forward that
    happened just before a crash (``adoptable``).

    Both phases run under every repo's landing lock (``run_worktree.landing_lock``): no
    other landing of SwarmAI moves one of these branches between them. One that stays held
    raises ``LandingError`` and this call moved nothing. The credential scan reads git
    objects only, so it runs before them.
    """
    from core import run_worktree
    from core.run_lock import RunLockTimeout
    expected = set(integration_roots)
    if not expected or set(bases) != expected or set(bindings) != expected:
        raise LandingError("landing plan must contain the exact non-empty repo set")
    refuse_staged_secrets(run_id, integration_roots, bases, bindings,
                          skip=set(adopted or {}))
    try:
        with run_worktree.landing_lock(*integration_roots.values()):
            return _commit_repos(
                run_id=run_id, integration_roots=integration_roots, bases=bases,
                bindings=bindings, message=message, progress_path=progress_path,
                branches=branches, adopted=adopted, trusted=trusted)
    except RunLockTimeout as exc:
        raise LandingError("another landing into one of these repositories is running; "
                           "this call moved nothing, land again in a moment") from exc
    except run_worktree.WorktreeError as exc:
        raise LandingError(f"landing repository unreadable: {exc}") from exc


def _commit_repos(
    *, run_id: str, integration_roots: Mapping[str, str], bases: Mapping[str, str],
    bindings: Mapping[str, Mapping[str, str]], message: str, progress_path: str | Path,
    branches: Mapping[str, str | None] | None, adopted: Mapping[str, str] | None,
    trusted: Mapping[str, Sequence[str]] | None,
) -> dict[str, str]:
    """``commit_repos`` under the landing locks."""
    expected = set(integration_roots)
    path = Path(progress_path)
    old_plan = None
    if path.exists():
        try:
            old_plan = json.loads(path.read_text(encoding="utf-8")).get("plan")
        except (OSError, json.JSONDecodeError, AttributeError):
            old_plan = None
    plan = {}
    for name in sorted(expected):
        prior = old_plan.get(name) if isinstance(old_plan, Mapping) else None
        # a plan's author and trailer are frozen when it is first written
        if isinstance(prior, Mapping):
            settings = _row_settings(prior)
        else:
            settings = landing_settings(integration_roots[name], bases[name])
            # no Agent-Run line where the repo's Brain turned attribution off
            # (repo_attribution); its reflog stamp swarm-land run/<id> names the run
            from core.repo_attribution import attribution_off
            if not attribution_off(integration_roots[name]):
                settings["run_trailer"] = run_trailer(run_id)
        row = {"base": bases[name],
               "delivery_tree": bindings[name]["delivery_tree"],
               "branch": _branch(integration_roots[name], (branches or {}).get(name)),
               **settings}
        row["message_sha"] = hashlib.sha256(_row_message(message, row).encode()).hexdigest()
        plan[name] = row
    msgs = {name: _row_message(message, plan[name]) for name in plan}
    if path.exists():
        try:
            progress = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise LandingError(f"landing progress unreadable: {exc}") from exc
        if not isinstance(progress, dict) or progress.get("run_id") != run_id \
                or not isinstance(progress.get("commits"), dict) \
                or not _same_plan(progress.get("plan"), plan):
            raise LandingError("landing progress belongs to another immutable plan")
        progress["plan"] = plan     # a plan written before message/branch were bound
    else:
        progress = {"schema": 1, "run_id": run_id, "plan": plan, "commits": {}}
        _atomic_progress(path, progress)
    unsettled: list[str] = []
    commits = dict(progress["commits"])
    for name, commit in sorted((adopted or {}).items()):
        if name not in expected or name in commits:
            continue
        root = integration_roots[name]
        try:
            parent = _commit_identity(root, commit)[0] if isinstance(commit, str) else None
        except LandingError:
            parent = None
        if not isinstance(commit, str) or len(commit) != 40 or parent != bases[name] \
                or not _made_by(root, commit, plan[name]["author"]) \
                or subprocess.run(["git", "-C", root, "merge-base", "--is-ancestor", commit,  # lifetime: a short local git command; starts no long-lived children
                                   plan[name]["branch"]], stdout=subprocess.DEVNULL,
                                  stderr=subprocess.DEVNULL, timeout=30).returncode != 0:
            raise LandingError(f"{name}: the partially landed commit is not on its branch")
        commits[name] = commit
    for name, recorded in commits.items():
        if name in (adopted or {}) and recorded == (adopted or {}).get(name):
            continue
        root, base = integration_roots[name], bases[name]
        if not isinstance(recorded, str) or len(recorded) != 40 \
                or not _ours(root, recorded, base, plan[name]["delivery_tree"], msgs[name],
                             plan[name]["author"]) \
                or subprocess.run(["git", "-C", root, "merge-base", "--is-ancestor",  # lifetime: a short local git command; starts no long-lived children
                                   recorded, "HEAD"], stdout=subprocess.DEVNULL,
                                  stderr=subprocess.DEVNULL, timeout=30).returncode != 0:
            raise LandingError(f"{name}: persisted landing fact no longer matches git")
    # phase 1: every remaining repo, before any of them moves (design §A3.7)
    prepared: dict[str, str] = {}
    for name in sorted(expected - set(commits)):
        if _branch(integration_roots[name], None) != plan[name]["branch"]:
            why = f"{name}: the main checkout is not on {plan[name]['branch']}"
            if commits:
                progress["commits"] = dict(commits)
                _atomic_progress(path, progress)
                raise PartialLanding(why, landed=dict(commits), failed=name,
                                     unsettled=unsettled)
            raise LandingError(why)
        root, base, delivery_tree = integration_roots[name], bases[name], bindings[name]["delivery_tree"]
        head = _git(root, "rev-parse", "HEAD")
        if head != base and _ours(root, head, base, delivery_tree, msgs[name],
                                  plan[name]["author"]):
            commits[name] = head        # a crash after the ff, before the progress write
            continue
        try:
            prepared[name] = _prepare_commit(root, base, delivery_tree, msgs[name],
                                             author=plan[name]["author"],
                                             branch=plan[name]["branch"],
                                             trusted=(trusted or {}).get(name, ()))
        except LandingError as exc:
            if commits:
                # a repo recovered above IS landed: this is a partial land, never
                # "nothing moved" (re-audit 99f96949)
                progress["commits"] = dict(commits)
                _atomic_progress(path, progress)
                raise PartialLanding(f"{name}: {exc}", landed=dict(commits), failed=name,
                                     unsettled=unsettled) from exc
            raise LandingError(f"{name}: {exc}") from exc
    if len(commits) != len(progress["commits"]):
        progress["commits"] = dict(commits)
        _atomic_progress(path, progress)
    # phase 2: only fast-forwards remain
    for name in sorted(prepared):
        caught_up = False
        try:
            if _branch(integration_roots[name], None) != plan[name]["branch"]:
                raise LandingError(f"the main checkout left {plan[name]['branch']}")
            caught_up = _catch_up(integration_roots[name], plan[name]["branch"], bases[name],
                                  (trusted or {}).get(name, ()))
            _fast_forward(integration_roots[name], prepared[name], run_id)
        except (LandingError, OSError, subprocess.SubprocessError) as exc:
            if caught_up:       # the checkout did move: to the base, its upstream's commits
                exc = LandingError(f"{exc} (the main checkout was fast-forwarded to the run's "
                                   f"base {bases[name][:12]} on its upstream first)")
            try:
                moved = _git(integration_roots[name], "rev-parse", "HEAD") == prepared[name]
            except LandingError:
                moved = False
            if not moved and commits:
                raise PartialLanding(f"{name}: {exc}", landed=commits, failed=name,
                                     unsettled=unsettled) from exc
            if not moved:
                raise LandingError(f"{name}: {exc}") from exc
            unsettled.append(name)  # the ref moved, a later step of merge failed: landed
        commits[name] = prepared[name]
        try:
            progress["commits"] = dict(commits)
            _atomic_progress(path, progress)
        except OSError:
            # the progress file is crash recovery only: the ref moved, the commit is
            # returned (and logged by the caller); a failed write never stops the rest
            # of the landing half way (review round 1 #2)
            import logging
            logging.getLogger(__name__).warning(
                "run %s: landing progress not recorded after %s", run_id, name, exc_info=True)
    return Landed({name: commits[name] for name in sorted(expected)}, unsettled)


#: why a request prepared while a landing still committed the REPORT cannot land now
PREPARED_WITH_REPORT = (
    "landing request {request_id} was prepared before landings stopped committing the "
    "REPORT (2026-12-15): its delivery tree carries the REPORT, and a landing now commits "
    "the code tree as it is. This call changed nothing; prepare the landing again "
    "(`pipeline-v1 run-land --prepare`) and approve the new request.")


def prepared_with_report(bound: Mapping[str, Mapping[str, str]],
                         current: Mapping[str, Mapping[str, str]] | None = None) -> bool:
    """True for a request bound while the delivery tree was the code tree plus the
    REPORT: some repo's bound delivery tree differs from its bound code tree (and, with
    *current*, every repo's code is still the bound code, so the shape is the only
    difference)."""
    rows = [row for row in bound.values() if isinstance(row, Mapping)]
    if not any(row.get("delivery_tree") != row.get("code_tree") for row in rows):
        return False
    if current is None:
        return True
    return set(current) == set(bound) and all(
        current[name].get("code_tree") == row.get("code_tree") for name, row in bound.items()
        if isinstance(row, Mapping))


def execute_request(
    store: AuditStore, request_id: str, *,
    session_id: str, repos: Mapping[str, str], integration_roots: Mapping[str, str],
    message: str, at: str, now: float | None = None,
    progress_path: str | Path | None = None,
    branches: Mapping[str, str | None] | None = None,
    adopted: Mapping[str, str] | None = None,
    trusted: Mapping[str, Sequence[str]] | None = None,
) -> dict[str, str]:
    """Consume the hook's approval of *request_id*, then durably land every repo.
    Everything bound — trees, REPORT, bases — is read from the logged land_request
    event (C1); the trees are rebuilt now and must equal it exactly."""
    payload = request_event(store, request_id)
    request = payload["request"]
    if request["action"] not in ("land", "land_skip_tests"):
        raise LandingError("this request is not a landing")
    bound = request["bindings"]["repos"]
    if set(repos) != set(bound) or set(integration_roots) != set(repos):
        raise LandingError("repo set changed since prepare")
    report_sha = payload.get("report_sha")
    bases = payload.get("bases")
    if not isinstance(report_sha, str) or not isinstance(bases, Mapping) or set(bases) != set(repos):
        raise LandingError("land_request lacks its REPORT or bases")
    try:
        report = store.read_blob(report_sha)
    except OSError as exc:
        raise LandingError(f"prepared REPORT blob missing: {exc}") from exc
    code_trees = tree.build_code_trees(repos, request["run_id"], git_tree.write_tree,
                                       git_tree.list_reserved)
    current = tree.build_delivery_trees(
        repos, request["run_id"], code_trees, report, report_sha, git_tree.list_reserved)
    current_bindings = {name: {key: row[key] for key in ("code_tree", "delivery_tree", "report_sha")}
                        for name, row in current.items()}
    if current_bindings != bound and prepared_with_report(bound, current_bindings):
        raise LandingError(PREPARED_WITH_REPORT.format(request_id=request_id))
    if current_bindings != bound:
        raise LandingError("trees changed since authorization request")
    consumed = _unpaired_consumption(store, request_id, session_id)
    if consumed is None:
        consumed = consume_authorization(
            store, request_id, session_id=session_id, bindings=current_bindings, at=at,
            now=time.time() if now is None else now)["consumed"]
    # else: a crash after auth_consumed and before land / partial_land (re-audit
    # ca91762f). The trees still equal the bound ones (checked above) and the progress
    # file / the branch heads say what already moved: finish THAT landing.
    path = Path(progress_path) if progress_path is not None else (
        store.paths.run / f"landing-progress-{request_id}.json")
    try:
        commits = commit_repos(
            run_id=request["run_id"], integration_roots=integration_roots,
            bases=dict(bases), bindings=current, message=message, progress_path=path,
            branches=branches, adopted=adopted, trusted=trusted)
    except PartialLanding as exc:
        # logged evidence of what moved, before the person sees the error (K2)
        store.append_new(
            writer=store.authority.writer("cli"), kind="partial_land", at=at,
            stage="deliver", attempt=1, ordinal=NEXT,
            payload={"landed": dict(sorted(exc.landed.items())), "failed": exc.failed,
                     "detail": str(exc)[:300], "auth_consumed_event_id": consumed["event_id"],
                     **({"unsettled": list(exc.unsettled)} if exc.unsettled else {})})
        from core.run_protocol.provenance import sync_run_evidence
        sync_run_evidence(store)
        raise
    if not any(event.get("kind") == "land" and
               event.get("payload", {}).get("auth_consumed_event_id") == consumed["event_id"]
               for event in store.read_events()):
        store.append_new(
            writer=store.authority.writer("cli"), kind="land", at=at,
            stage="deliver", attempt=1, ordinal=NEXT,
            payload={"landing": "human_override", "commit": next(iter(commits.values())),
                     "commits": dict(sorted(commits.items())),
                     **({"unsettled": list(commits.unsettled)}
                        if getattr(commits, "unsettled", None) else {}),
                     "auth_consumed_event_id": consumed["event_id"]},
        )
    from core.run_protocol.provenance import sync_run_evidence
    sync_run_evidence(store)
    return commits
