"""The close judge: every agent's claim that a ToDo is done is checked before Swarm closes
it (design docs/design/2026-12-24-todo-admission-and-close-judge.md §4, D2).

**Who claims** (``claim``): ``POST /api/todos/{id}/suggest-done`` without a completion
condition (the radar CLI's ``suggest-done``, the Swarm Out hub reporting a result), the
lifecycle hook when a session bound to a ToDo ends with something done, the activity
summary's ``done``, and the AutoToDo Bot's ``close_todo``. None of them closes a ToDo
itself, and none sends it to the person to confirm.

**The claim** names its evidence, each a string ``parse_evidence`` reads:

- ``commit:<sha>`` or ``commit:<sha>@<repo path>``: a commit in that repository (the
  workspace or one a Brain binds, ``ship_ledger.bound_repos``), or without a path in any of
  them;
- ``run:so_<id>``: a Swarm Out run that was accepted (its local settle record);
- ``file:<path>``: a file that exists, inside the workspace or a bound repository;
- ``todo:<id>``: another open ToDo (a duplicate merged into it).

Every one must resolve before any model runs (``resolve``); one that does not refuses the
claim. A ToDo that is closed, waits in the person's review or is being judged now, or was
judged not done ``MAX_JUDGINGS`` times, is refused too (``ClaimRefused``).

**The judge** (``run_judge``) is an unattended session of its own
(``core.unattended.run_unattended``, ``sealed=True``, the read tools only, reading inside
the workspace): it never sees the working session's context, only the ToDo's title,
``acceptance``, ``next_step`` and description (inside the UNTRUSTED fence: a ToDo can
come from outside text), the claimant's note and what each piece of evidence resolved
to. It answers one ``VERDICT`` block: ``close`` (done against ``acceptance``, citing the
evidence it relied on), ``not_done`` (what is missing) or ``needs_person`` (one of
``todo_admission.PERSON_REASONS``).

**The deterministic shell** (``apply``) decides from that record, never from the model's
opinion alone:

- ``close`` closes the ToDo only when the judge's session is a sealed one
  (``unattended.is_sealed_strict``: a marker that cannot be read is no seal), the verdict
  cites at least one piece of evidence, every one it cites resolves again now, and what it
  resolves to is evidence the claim named. Both sides are compared in their resolved form
  (``cite``: a commit by its full id and repository, a file by its real path), so a claim
  of ``commit:<short sha>`` and a verdict citing the line the judge was shown are the same
  evidence. Then the ToDo is ``handled`` (review ``confirmed``,
  kind ``auto``) and ``closed_by`` holds ``{"by": "close_judge", "verdict", "evidence",
  "judge_session", "at"}``, shown in the ToDo drawer; the person's Reopen
  (``todo_manager.reopen``) clears it and the judge's record. A ``close`` that fails any
  of this counts as ``not_done``;
- ``not_done`` adds what is missing to the ToDo's notes and counts one judgment; the
  ``MAX_JUDGINGS``-th leaves the ToDo open work again (``pending``, its dispatch cleared)
  and further claims are refused until the person hands it off again or reopens it
  (both clear the count: ``reset_rounds``, ``todo_manager.reopen``);
- ``needs_person`` puts the ToDo in the person's review with the reason: the only way a
  claim reaches them.

A judge that stops (an error, a question, a hang past ``JUDGE_TIMEOUT_S``) closes
nothing and counts nothing (a hung one is stopped). At most ``JUDGE_CONCURRENCY`` judge
sessions run at once; more claims wait, ``judging``, and a ToDo whose judgment waits or
runs in this process is never claimed again meanwhile, however long it waits. The judgment runs in a task of its own; its state is the
work packet's ``close_judge`` (``{"state": "judging" | "done", "since", "rounds",
"last"}``, a product mark no edit sets: ``todo_manager.REVIEW_MARKS``), so the claimant
reads the result with ``GET /api/todos/{id}/close-judge``. A ``judging`` state older
than ``JUDGE_STALE_S`` (the backend restarted under it) no longer blocks a claim.

A ``done_when`` fact closes a ToDo without any judge (core/todo_conditions): it is a
fact, not an agent's word.

Public: ``MAX_JUDGINGS``, ``JUDGE_TIMEOUT_S``, ``JUDGE_STALE_S``, ``ClaimRefused``,
``parse_evidence``, ``cite``, ``resolve``, ``claim``, ``run_judge``, ``apply``, ``parse_verdict``,
``state_of``, ``reset_rounds``, ``judge_message``.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import subprocess
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Optional

logger = logging.getLogger(__name__)

#: the first judgment and at most two re-judgments of one ToDo (design §4)
MAX_JUDGINGS = 3
#: a judge session that runs longer hangs (a slow one finishes well before)
JUDGE_TIMEOUT_S = 900.0
#: a ``judging`` state this old was left by a backend that stopped under it
JUDGE_STALE_S = 1800.0
MAX_EVIDENCE = 12
MAX_NOTE = 2000
GIT_TIMEOUT_S = 15
VERDICTS = ("close", "not_done", "needs_person")
#: a commit id: a short one, or a full SHA-1 (40) or SHA-256 (64) id
_SHA = re.compile(r"^[0-9a-f]{7,64}$")
_RUN = re.compile(r"^so_[0-9a-f]{12}$")
_TODO = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
_VERDICT_LINE = re.compile(r"^\s*VERDICT\s*:?\s*$", re.MULTILINE)
#: judge sessions that run at once at most: more claims wait (still ``judging``)
JUDGE_CONCURRENCY = 2
#: running judgments, kept so a task is not collected while it runs
_TASKS: set[asyncio.Task] = set()
#: ToDos whose judgment waits for a slot or runs in this process (a ``judging`` state
#: that outlived its process is only judged stale by its age)
_ACTIVE: set[str] = set()
_GATE: Optional[asyncio.Semaphore] = None
_GATE_LOOP: Any = None


def _gate() -> asyncio.Semaphore:
    """The semaphore of this event loop (a test's loop, or the backend's own)."""
    global _GATE, _GATE_LOOP
    loop = asyncio.get_running_loop()
    if _GATE is None or _GATE_LOOP is not loop:
        _GATE, _GATE_LOOP = asyncio.Semaphore(JUDGE_CONCURRENCY), loop
    return _GATE


class ClaimRefused(ValueError):
    """Why a claim is not judged (the route answers ``status``)."""

    def __init__(self, why: str, status: int = 409) -> None:
        super().__init__(why)
        self.status = status


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S+00:00")


# ── evidence ─────────────────────────────────────────────────────────────────

def parse_evidence(items: Any) -> list[dict]:
    """The evidence strings of a claim as ``{"kind", "ref", "repo"?}``, or ClaimRefused
    (400) naming the one that is not evidence."""
    if not isinstance(items, (list, tuple)) or not items:
        raise ClaimRefused("a claim names its evidence: commit:<sha>[@<repo>], run:so_<id>, "
                           "file:<path> or todo:<id>", 400)
    if len(items) > MAX_EVIDENCE:
        raise ClaimRefused(f"at most {MAX_EVIDENCE} pieces of evidence", 400)
    out: list[dict] = []
    for raw in items:
        text = " ".join(str(raw or "").split())
        kind, _, rest = text.partition(":")
        if kind == "commit":
            sha, _, repo = rest.partition("@")
            if not _SHA.fullmatch(sha.lower()):
                raise ClaimRefused(f"not a commit: {text[:80]}", 400)
            out.append({"kind": "commit", "ref": sha.lower(), **({"repo": repo} if repo else {})})
        elif kind == "run" and _RUN.fullmatch(rest):
            out.append({"kind": "run", "ref": rest})
        elif kind == "file" and rest and "\x00" not in rest:
            out.append({"kind": "file", "ref": rest})
        elif kind == "todo" and _TODO.fullmatch(rest):
            out.append({"kind": "todo", "ref": rest})
        else:
            raise ClaimRefused(f"not evidence: {text[:80]} (commit:<sha>[@<repo>], run:so_<id>, "
                               "file:<path>, todo:<id>)", 400)
    return out


def evidence_text(ev: dict) -> str:
    """The string form of one piece of evidence as it was given (a claim's, a verdict's)."""
    if ev["kind"] == "commit" and ev.get("repo"):
        return f"commit:{ev['ref']}@{ev['repo']}"
    return f"{ev['kind']}:{ev['ref']}"


def cite(resolved: dict) -> str:
    """The canonical string of evidence as it resolved (``resolve``), built from what
    SwarmAI found, never from the string it was given: ``commit:<full id>@<repository>``,
    ``file:<real path>``, ``run:so_<id>``, ``todo:<id>``. The claim's ``claimed`` list
    and the verdict's citations are compared in this form."""
    if resolved["kind"] == "commit":
        return f"commit:{resolved['commit']}@{resolved['repo']}"
    if resolved["kind"] == "file":
        return f"file:{resolved['path']}"
    return f"{resolved['kind']}:{resolved['ref']}"


def _workspace() -> Path:
    from config import get_swarmws
    return Path(os.path.realpath(str(get_swarmws())))


def _bound_repos() -> list[Path]:
    try:
        from core.ship_ledger import bound_repos
        return [Path(p) for p, _branch in bound_repos()]
    except Exception as exc:  # noqa: BLE001 — no binding readable: only a named repo resolves
        logger.warning("close judge: bound repositories unreadable (%s)", type(exc).__name__)
        return []


def _git(repo: Path, *args: str) -> Optional[str]:
    """stdout of one read-only git command in *repo*, or None. No hook, fsmonitor or
    signature check runs."""
    try:
        done = subprocess.run(["git", "-c", "core.fsmonitor=false", "-c", "log.showSignature=false",  # lifetime: a read-only git query under GIT_TIMEOUT_S; fsmonitor, ext-diff and textconv off, so it starts no helper
                               "-C", str(repo), *args],
                              capture_output=True, text=True, timeout=GIT_TIMEOUT_S, check=False,
                              env={**os.environ, "GIT_OPTIONAL_LOCKS": "0", "GIT_TERMINAL_PROMPT": "0"})
    except (OSError, subprocess.TimeoutExpired):
        return None
    return done.stdout if done.returncode == 0 else None


def _known_repos() -> list[Path]:
    """The repositories a commit may be resolved in: the workspace and the bound ones."""
    return [_workspace(), *(Path(os.path.realpath(str(r))) for r in _bound_repos())]


def _commit(ev: dict) -> Optional[dict]:
    known = _known_repos()
    if ev.get("repo"):
        named = Path(os.path.realpath(os.path.expanduser(ev["repo"])))
        repos = [named] if named in known else []          # no repository of the caller's choosing
    else:
        repos = known
    for repo in repos:
        if not (repo / ".git").exists():
            continue
        full = (_git(repo, "rev-parse", "--verify", "--quiet", f"{ev['ref']}^{{commit}}") or "").strip()
        if not re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", full):
            continue                                       # not there, or an ambiguous short id
        shown = _git(repo, "show", "--stat", "--no-ext-diff", "--no-textconv",
                     "--format=%H%n%s%n%n%b", "--no-color", full) or ""
        return {"kind": "commit", "ref": ev["ref"], "repo": str(repo), "commit": full,
                "shown": shown[:3000]}
    return None


def _file(ev: dict) -> Optional[dict]:
    ws = _workspace()
    raw = os.path.expanduser(ev["ref"])
    real = Path(os.path.realpath(raw if os.path.isabs(raw) else os.path.join(ws, raw)))
    roots = [ws, *_bound_repos()]
    if not any(real == r or str(real).startswith(str(r) + os.sep) for r in roots):
        return None
    if not real.exists() or " ".join(str(real).split()) != str(real):
        return None                     # a path a citation cannot carry whole is no evidence
    return {"kind": "file", "ref": ev["ref"], "path": str(real),
            "size": real.stat().st_size if real.is_file() else None}


def _run(ev: dict) -> Optional[dict]:
    from core.todo_conditions import _swarm_out_state
    state = _swarm_out_state(ev["ref"])
    return {"kind": "run", "ref": ev["ref"], "state": state} if state == "accepted" else None


def _resolve_blocking(ev: dict) -> Optional[dict]:
    if ev["kind"] == "commit":
        return _commit(ev)
    if ev["kind"] == "file":
        return _file(ev)
    if ev["kind"] == "run":
        return _run(ev)
    return None


async def resolve(ev: dict, *, todo_id: str = "") -> Optional[dict]:
    """What *ev* resolves to now (the record it names), or None. A ``todo`` resolves to
    another open ToDo (never the one claimed)."""
    if ev.get("kind") == "todo":
        from core.todo_manager import ACTIVE_STATUSES
        from database import db
        if ev["ref"] == todo_id:
            return None
        row = await db.todos.get(ev["ref"])
        if not row or row.get("status") not in ACTIVE_STATUSES:
            return None
        return {"kind": "todo", "ref": ev["ref"], "title": str(row.get("title") or "")[:200]}
    try:
        return await asyncio.to_thread(_resolve_blocking, ev)
    except Exception as exc:  # noqa: BLE001 — what cannot be read does not resolve
        logger.warning("close judge: evidence %s unreadable (%s)", ev.get("kind"), type(exc).__name__)
        return None


async def _resolve_all(evidence: list[dict], todo_id: str) -> tuple[list[dict], list[str]]:
    resolved, missing = [], []
    for ev in evidence:
        got = await resolve(ev, todo_id=todo_id)
        if got is None:
            missing.append(evidence_text(ev)[:200])
        else:
            resolved.append(got)
    return resolved, missing


# ── the judge's state on the ToDo ────────────────────────────────────────────

def _packet(row: dict) -> dict:
    try:
        ctx = json.loads(row.get("linked_context") or "{}")
    except (TypeError, ValueError):
        ctx = {}
    return ctx if isinstance(ctx, dict) else {}


def state_of(row: dict) -> dict:
    """The ToDo's close judge record (``{}`` when it was never judged)."""
    got = _packet(row).get("close_judge")
    return dict(got) if isinstance(got, dict) else {}


def _stale(state: dict) -> bool:
    try:
        since = datetime.fromisoformat(str(state.get("since") or "").replace("Z", "+00:00"))
    except ValueError:
        return True
    return datetime.now(timezone.utc) - since > timedelta(seconds=JUDGE_STALE_S)


def _with_note(ctx: dict, note: str) -> dict:
    from core.credential_patterns import redact_credentials
    note = redact_credentials(note)
    existing = ctx.get("notes") or ""
    ctx["notes"] = f"{existing}\n{note}".strip() if existing else note
    return ctx


async def reset_rounds(todo_id: str) -> None:
    """Clear the judge's count of a ToDo (a new hand-off). Its last verdict stays as a
    note; nothing else changes."""
    from core.todo_manager import ACTIVE_STATUSES
    from database import db
    for _ in range(2):
        row = await db.todos.get(todo_id)
        if not row:
            return
        ctx = _packet(row)
        state = ctx.get("close_judge")
        if not isinstance(state, dict) or state.get("state") == "judging":
            return
        ctx.pop("close_judge", None)
        if await db.todos.update_if(todo_id, {"linked_context": json.dumps(ctx, ensure_ascii=False)},
                                    status_in=ACTIVE_STATUSES,
                                    where_eq={"updated_at": row.get("updated_at")}):
            return


# ── the judge ────────────────────────────────────────────────────────────────

PREAMBLE = (
    "You are the close judge of a ToDo. Another agent says the work of the ToDo below is "
    "done. Decide, on the evidence alone, whether it is: compare what the evidence shows "
    "with the ToDo's acceptance (what counts as done). You may read files with Read, Grep "
    "and Glob to check. You have none of the working session's context, and you never "
    "do the work yourself.\n\n"
    "End your reply with a line VERDICT and, after it, one JSON object:\n"
    '  {"verdict": "close", "evidence": ["<the evidence you relied on, each as its line below begins>"]}\n'
    '  {"verdict": "not_done", "missing": "<what is still missing, one or two sentences>"}\n'
    '  {"verdict": "needs_person", "reason": "intent|irreversible|privacy|account", '
    '"missing": "<what the person must do or decide>"}\n'
    "close only when the evidence shows the acceptance is met; when it does not, or you "
    "cannot tell, not_done. needs_person only when what is left is the person's alone: "
    "an intent only they know, an irreversible or off-machine act kept for them, their data "
    "or privacy reaching others, their sign-in, account or money.\n\n")


def judge_message(row: dict, resolved: list[dict], note: str) -> str:
    """What the judge is given: the ToDo (fenced: its text may come from outside), the
    claimant's note (fenced) and what each piece of evidence resolved to: its kind, ref
    and path as product lines built from what SwarmAI resolved (``cite``), never from the
    claimant's string; any text it carries (a commit's message and stat, another ToDo's
    title) fenced too, since someone else wrote it."""
    from core.ingestion.untrusted_fence import FENCE_CLOSE, FENCE_NOTE, _inner
    ctx = _packet(row)
    todo = "\n".join(part for part in (
        f"Title: {row.get('title') or ''}",
        f"Acceptance (what counts as done): {ctx.get('acceptance') or '(none given: judge against the title and description)'}",
        f"Next step it named: {ctx.get('next_step') or '(none)'}",
        f"Description: {row.get('description') or '(none)'}") if part)
    def fenced(source: str, text: str) -> str:
        return f"<untrusted-entry source=\"{source}\">\n{_inner(text)}\n{FENCE_CLOSE}"
    facts = []
    for ev in resolved:
        if ev["kind"] == "commit":
            shown = "\n".join(str(ev.get("shown") or "").splitlines()[:60])
            facts.append(f"- {cite(ev)}: a commit in that repository; its message and files:\n"
                         f"{fenced('commit', shown)}")
        elif ev["kind"] == "file":
            size = ev.get("size")
            facts.append(f"- {cite(ev)}: the file exists"
                         + (f" ({int(size)} bytes)" if isinstance(size, int) else " (a directory)"))
        elif ev["kind"] == "run":
            facts.append(f"- {cite(ev)}: Swarm Out run, accepted by the one who dispatched it")
        elif ev["kind"] == "todo":
            facts.append(f"- {cite(ev)}: another open ToDo; its title:\n"
                         f"{fenced('todo', str(ev.get('title') or ''))}")
    return (f"{FENCE_NOTE}\n<untrusted-entry source=\"todo\">\n{_inner(todo)}\n{FENCE_CLOSE}\n\n"
            f"The claimant's note:\n<untrusted-entry source=\"claim\">\n{_inner(note or '(none)')}\n"
            f"{FENCE_CLOSE}\n\nThe evidence, as SwarmAI resolved it:\n" + "\n".join(facts) + "\n")


def parse_verdict(text: str) -> Optional[dict]:
    """The last VERDICT block of *text* as ``{"verdict", "evidence", "missing", "reason"}``,
    or None when there is none or it is not one of the three."""
    found = list(_VERDICT_LINE.finditer(text or ""))
    if not found:
        return None
    rest = text[found[-1].end():].strip()
    start, end = rest.find("{"), rest.rfind("}")
    if start < 0 or end < start:
        return None
    try:
        got = json.loads(rest[start:end + 1])
    except ValueError:
        return None
    if not isinstance(got, dict) or got.get("verdict") not in VERDICTS:
        return None
    from core.todo_admission import PERSON_REASONS
    evidence = [" ".join(str(e).split()) for e in got.get("evidence") or [] if isinstance(e, str)]
    out = {"verdict": got["verdict"], "evidence": evidence[:MAX_EVIDENCE],
           "missing": " ".join(str(got.get("missing") or "").split())[:500],
           "reason": got.get("reason") if got.get("reason") in PERSON_REASONS else None}
    if out["verdict"] == "needs_person" and out["reason"] is None:
        return None
    return out


async def run_judge(row: dict, resolved: list[dict], note: str) -> dict:
    """One judgment of *row* (module docstring): the record ``apply`` decides from,
    ``{"verdict", "evidence", "missing", "reason", "judge_session", "at"}``; ``verdict``
    ``stopped`` when the session did not end on a verdict (nothing is closed or counted)."""
    from core import unattended
    ws = str(_workspace())
    record: dict = {"verdict": "stopped", "evidence": [], "missing": "", "reason": None,
                    "judge_session": None, "at": _now()}
    started: list = []
    try:
        run = await asyncio.wait_for(unattended.run_unattended(
            judge_message(row, resolved, note), preamble=PREAMBLE, tools=unattended.READ_TOOLS,
            read_scope=unattended.ReadScope(roots=(ws,), workspace=ws),
            scope={"kind": "todo_close_judge", "todo": str(row.get("id"))}, sealed=True,
            on_session=started.append), JUDGE_TIMEOUT_S)
    except asyncio.TimeoutError:
        record["missing"] = f"the judge did not answer within {int(JUDGE_TIMEOUT_S)} s"
        await _stop_session(next((sid for sid in started if sid), None))
        return record
    except (unattended.UnattendedRefused, LookupError) as exc:
        record["missing"] = f"no judge could run here ({exc})"[:300]
        return record
    record["judge_session"] = run.session_id
    if run.stopped:
        record["missing"] = f"the judge stopped ({run.stopped}{': ' + run.detail if run.detail else ''})"[:300]
        return record
    got = parse_verdict(run.text)
    if got is None:
        record["missing"] = "the judge ended without a usable VERDICT block"
        return record
    record.update(got)
    return record


async def _stop_session(session_id: Optional[str]) -> None:
    """Stop a judge session that hung, so its process does not outlive the judgment."""
    if not session_id:
        return
    from core import session_registry
    router = session_registry.session_router
    if router is None:
        return
    try:
        await router.interrupt_session(session_id)
    except Exception:  # noqa: BLE001 — the judgment ends stopped either way
        logger.warning("close judge: could not stop session %s", session_id[:8], exc_info=True)


def _sealed(session_id: Optional[str]) -> bool:
    """Whether *session_id* is a sealed judge session (``unattended.is_sealed_strict``: a
    marker that cannot be read is no seal)."""
    from core import unattended
    return unattended.is_sealed_strict(session_id)


async def apply(todo_id: str, record: dict) -> str:
    """The deterministic shell (module docstring): what *record* does to the ToDo.
    Returns ``closed``, ``not_done``, ``open_again``, ``needs_person``, ``stopped`` or
    ``changed`` (the ToDo is gone, closed or in review). The write is conditional on the
    row as read; a write that lost to another (an edit, the sweep) is decided again on the
    row as it is then, once more: the verdict does not depend on it."""
    for _ in range(2):
        out = await _apply_once(todo_id, record)
        if out != "lost":
            return out
    return "changed"


async def _apply_once(todo_id: str, record: dict) -> str:
    from core.todo_manager import ACTIVE_STATUSES
    from database import db
    from schemas.todo import ToDoStatus
    row = await db.todos.get(todo_id)
    if not row or row.get("status") not in ACTIVE_STATUSES or row.get("review_state"):
        return "changed"
    ctx = _packet(row)
    state = ctx.get("close_judge") if isinstance(ctx.get("close_judge"), dict) else {}
    rounds = int(state.get("rounds") or 0)
    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M")
    verdict = record.get("verdict")
    last = {k: record.get(k) for k in ("verdict", "missing", "reason", "judge_session", "at")}
    updates: dict = {}
    outcome = ""
    if verdict == "close":
        sid = record.get("judge_session")
        cited = []
        why = ""
        try:
            cited = parse_evidence(record.get("evidence") or [])
        except ClaimRefused as exc:
            why = f"its verdict cites no usable evidence ({exc})"
        if not why and not _sealed(sid):
            why = "the verdict did not come from a sealed judge session"
        resolved: list[dict] = []
        if not why:
            resolved, missing = await _resolve_all(cited, todo_id)
            if missing:
                why = f"evidence it cites does not resolve: {', '.join(missing)}"
        claimed = set(state.get("claimed") or ())
        if not why and not {cite(e) for e in resolved} <= claimed:
            why = "it cites evidence the claim did not name"
        if why:
            verdict = "not_done"
            last.update(verdict="not_done", missing=f"close refused: {why}")
        else:
            now = _now()
            closed_by = {"by": "close_judge", "verdict": "close",
                         "evidence": sorted({cite(e) for e in resolved}),
                         "judge_session": sid, "at": now}
            ctx["close_judge"] = {"state": "done", "rounds": rounds + 1, "last": last}
            _with_note(ctx, f"[{stamp}] Closed by Swarm on the close judge's verdict "
                            f"(evidence: {', '.join(closed_by['evidence'])}).")
            updates = {"status": ToDoStatus.HANDLED.value, "review_state": "confirmed",
                       "review_kind": "auto", "reviewed_at": now,
                       "completed_at": row.get("completed_at") or now,
                       "closed_by": json.dumps(closed_by, ensure_ascii=False, sort_keys=True)}
            outcome = "closed"
    if verdict == "stopped":
        ctx["close_judge"] = {"state": "done", "rounds": rounds, "last": last}
        _with_note(ctx, f"[{stamp}] The close judge did not decide: {record.get('missing')}. "
                        "Nothing was closed.")
        outcome = "stopped"
    elif verdict == "not_done":
        rounds += 1
        ctx["close_judge"] = {"state": "done", "rounds": rounds, "last": last}
        _with_note(ctx, f"[{stamp}] The close judge: not done yet. Missing: "
                        f"{last.get('missing') or '(not said)'}")
        outcome = "not_done"
        if rounds >= MAX_JUDGINGS:
            _with_note(ctx, f"[{stamp}] Judged not done {rounds} times: open work again. A new "
                            "claim waits for a new hand-off or the person's Reopen.")
            updates = {"status": ToDoStatus.PENDING.value, "dispatched_session_id": None,
                       "dispatched_tab_label": None, "dispatched_at": None}
            outcome = "open_again"
    elif verdict == "needs_person":
        ctx["close_judge"] = {"state": "done", "rounds": rounds + 1, "last": last}
        ctx["review_suggested_by"] = "close_judge"
        _with_note(ctx, f"[{stamp}] The close judge says this needs you ({last.get('reason')}): "
                        f"{last.get('missing') or ''}".rstrip(": "))
        updates = {"review_state": "completed", "completed_at": _now()}
        outcome = "needs_person"
    updates["linked_context"] = json.dumps(ctx, ensure_ascii=False)
    moved = await db.todos.update_if(todo_id, updates, status_in=ACTIVE_STATUSES,
                                     review_state_null=True,
                                     where_eq={"updated_at": row.get("updated_at")})
    if not moved:
        return "lost"
    logger.info("ToDo %s: close judge %s", todo_id[:8], outcome)
    return outcome


async def _judge_and_apply(todo_id: str, row: dict, resolved: list[dict], note: str) -> str:
    try:
        try:
            async with _gate():
                record = await run_judge(row, resolved, note)
        except Exception as exc:  # noqa: BLE001 — a judge that fails closes nothing
            logger.warning("ToDo %s: the close judge failed", todo_id[:8], exc_info=True)
            record = {"verdict": "stopped", "evidence": [], "reason": None, "judge_session": None,
                      "missing": f"the judge failed ({type(exc).__name__})", "at": _now()}
        return await apply(todo_id, record)
    finally:
        _ACTIVE.discard(todo_id)


async def claim(todo_id: str, evidence: Any, note: str, *, claimant: str,
                wait: bool = False) -> dict:
    """An agent says the work of *todo_id* is done (module docstring). Refused
    (ClaimRefused: 404, 400 or 409) before any model runs when the ToDo cannot be
    judged or the evidence does not resolve. Otherwise the ToDo is marked ``judging``
    and judged in a task of its own: ``{"judging": True}``, or with *wait* the outcome
    of ``apply`` as ``{"judging": False, "outcome"}``."""
    parsed = parse_evidence(evidence)
    note = " ".join(str(note or "").split())[:MAX_NOTE]
    if todo_id in _ACTIVE:
        raise ClaimRefused("the ToDo is being judged now: read GET /api/todos/{id}/close-judge")
    _ACTIVE.add(todo_id)                # no await between the look and the mark
    handed = False
    try:
        out = await _claim_reserved(todo_id, parsed, note, claimant, wait)
        handed = True
        return out
    finally:
        if not handed:
            _ACTIVE.discard(todo_id)


async def _claim_reserved(todo_id: str, parsed: list[dict], note: str, claimant: str,
                          wait: bool) -> dict:
    """``claim`` once this process holds *todo_id* (``_ACTIVE``): its judgment, a task or
    awaited, releases it when it ends (``_judge_and_apply``); a refusal here is released by
    ``claim``."""
    from core.todo_manager import ACTIVE_STATUSES
    from database import db
    row = await db.todos.get(todo_id)
    if not row:
        raise ClaimRefused(f"there is no ToDo {todo_id}", 404)
    if row.get("status") not in ACTIVE_STATUSES:
        raise ClaimRefused(f"the ToDo is closed ({row.get('status')})")
    if row.get("review_state"):
        raise ClaimRefused("the ToDo waits for the person's review")
    state = state_of(row)
    if state.get("state") == "judging" and not _stale(state):
        raise ClaimRefused("the ToDo is being judged now: read GET /api/todos/{id}/close-judge")
    if int(state.get("rounds") or 0) >= MAX_JUDGINGS:
        raise ClaimRefused(f"the ToDo was judged not done {MAX_JUDGINGS} times; a new claim waits "
                           "for a new hand-off or the person's Reopen")
    resolved, missing = await _resolve_all(parsed, todo_id)
    if missing:
        raise ClaimRefused(f"this evidence does not resolve: {', '.join(missing)}", 400)
    ctx = _packet(row)
    ctx["close_judge"] = {**state, "state": "judging", "since": _now(),
                          "rounds": int(state.get("rounds") or 0), "claimant": claimant[:80],
                          # what a close verdict may cite: only what the claim named
                          "claimed": sorted({cite(e) for e in resolved})}
    if not await db.todos.update_if(todo_id, {"linked_context": json.dumps(ctx, ensure_ascii=False)},
                                    status_in=ACTIVE_STATUSES, review_state_null=True,
                                    where_eq={"updated_at": row.get("updated_at")}):
        raise ClaimRefused("the ToDo changed meanwhile; claim again")
    judged = await db.todos.get(todo_id) or row
    logger.info("ToDo %s: claimed done by %s; judging", todo_id[:8], claimant[:40])
    if wait:
        return {"judging": False, "outcome": await _judge_and_apply(todo_id, judged, resolved, note)}
    task = asyncio.get_running_loop().create_task(_judge_and_apply(todo_id, judged, resolved, note),
                                                  name=f"todo-close-judge:{todo_id[:8]}")
    _TASKS.add(task)
    task.add_done_callback(_TASKS.discard)
    return {"judging": True}


__all__ = ["ClaimRefused", "JUDGE_STALE_S", "JUDGE_TIMEOUT_S", "MAX_JUDGINGS", "apply", "cite",
           "claim", "evidence_text", "judge_message", "parse_evidence", "parse_verdict", "reset_rounds",
           "resolve", "run_judge", "state_of"]
