"""One plan format for every conductor: a conversation session's dispatch plan and a lead
run's ``children.json`` (design docs/design/2026-11-30-session-dispatch-plan.md §4.1).

A plan is a list of work packages, each ``{wp, title, brief, task, acceptance, execution,
why, returns, mode, base, repos, after}`` (``repos``: the names of the repositories the
package needs, core/task_spec; left out, every one the Brain binds) (a session's package adds ``brain``: the packages of one
session plan may go under different Brains; a lead run's go under the run's project; and
``hive`` and ``needs_private``, what a dispatch takes of them: design
docs/design/2026-11-30-runs-grouped-by-plan.md §4.1; and ``files``, the repository paths or
folders a package that returns commits expects to change).
``after`` names the packages a package waits for. Dependencies are hints, not gates: an
unready package may still be dispatched, and what the plan shows marks it (decision: the
agent can change ``after`` or use no plan at all, so a block would stop nothing).

Everything here is deterministic and reads no file:

- ``validate(items, session=…)``: the plan checked whole (today's ``child plan`` rules,
  plus no self-dependency and no cycle: the packages on a cycle are named). Raises
  PlanError.
- ``overlaps(items, repos_of, going)``: the paths packages that would run at the same time
  both expect to change (``files``), named before they go out; advice, never a refusal.
- ``frozen_changes(old, new, keys)``: what a rewrite changes of a package that went out.
- ``derive(packages, rows, facts, now)``: what the plan looks like now, computed and never
  stored: each package's layer, its state (ready / waits for X / upstream closed, or sent
  with its Swarm Out stage, done, closed), whether it is dropped (discarded on purpose, or
  behind packages that were), the marks "sent before its upstream" and "upstream closed
  later", the ready packages, whether the plan is done (every package accepted or
  dropped) and the longest chain with durations.
- ``render_text(view)``: the layered text DAG ``plan show`` prints for the agent, and a
  channel reply carries (core/swarm_out_plan_card).
- ``reserve(...)`` / ``release(...)``: the dispatch counters every plan shares (at most
  MAX_WP_DISPATCHES per work package, in-flight dispatches included; a lead run's
  children also count against the run's total, ``swarm_run.MAX_RUN_DISPATCHES``),
  moved here from ``core/swarm_run.check_child_dispatch``, which calls them for a lead
  run's children as ``core/swarm_out_plans`` does for a session's packages.
- ``spec_all(...)`` / ``send_specced(...)`` / ``send_batch(...)``: the one way the CLIs
  send packages (``swarm_out dispatch-many`` and ``plan dispatch``, a lead run's ``child
  dispatch``): ``/spec`` for each package's revision, then one ``POST /dispatch/batch``
  whose items carry the plan's link and their ``wp`` (one deadline for the whole batch,
  one Brain package and one bundle per repository: core/swarm_out.dispatch_batch).
"""
from __future__ import annotations

import re
import threading
from datetime import datetime, timezone
from typing import Any, Callable, Iterable, Optional

#: a lead run's package (``children.json``)
PLAN_KEYS = ("wp", "title", "brief", "task", "acceptance", "execution", "why", "returns", "mode",
             "base", "repos", "after", "page_for")
#: a session plan's package: the Brain it goes under too, the Hive it asks for (none: the
#: dispatch layer places it), why it needs a private network (core/task_spec) and the
#: outside object it works on (``source_ref``, core/source_ref: one open dispatch each), and the
#: paths it expects to change (``files``: only compared here, ``overlaps``; no dispatch takes
#: them, so they may change after the package went out)
SESSION_KEYS = PLAN_KEYS + ("brain", "hive", "needs_private", "source_ref", "files")
#: what a package that went out keeps when the plan is written again: the work it was
#: given (a renamed or rewritten package would be a new one under an old count). A
#: session package's ``needs_private`` is part of its work (it decides where the task may
#: run); its ``hive`` is not: ``--again`` may send it to another one. Nor is its
#: ``source_ref``: the outside object is what the work is about, and ``--again`` sends it
#: with the same one
SENT_KEYS = ("task", "acceptance", "execution", "returns", "mode", "base", "repos", "page_for")
SESSION_SENT_KEYS = SENT_KEYS + ("brain", "needs_private", "source_ref")
MAX_TASK_CHARS = 20000
MAX_TITLE_CHARS = 120
WP_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,31}")
#: what a dispatch takes of each field: a package longer than that would be kept, shown
#: ready, and refused at every dispatch. ``acceptance`` is what admission takes
#: (core/task_spec MAX_ACCEPTANCE_CHARS, 2000; the route's 4000 is only its body limit), the
#: rest the route's own limits (routers/swarm_out DispatchBody). Pinned equal by
#: tests/test_dispatch_plan.py
FIELD_CAPS = {"acceptance": 2000, "why": 600, "brief": 800, "mode": 80, "execution": 40, "returns": 20,
              "needs_private": 600, "hive": 128, "page_for": 1000}
MAX_BASE_REFS = 8
#: a package's ``repos``: what a task carries at most (core/task_repos.MAX_REPOS, the
#: route's own limit; pinned equal by tests/test_task_spec_named_repos.py)
MAX_PACKAGE_REPOS = 32
#: a package's ``files``: how many paths, and how long each
MAX_PACKAGE_FILES = 100
MAX_FILE_CHARS = 300
#: dispatches of one work package, corrections and replacements included
MAX_WP_DISPATCHES = 3
#: the Swarm Out stages a package's latest dispatch can be in (core/swarm_out_settle.STAGES)
DONE = "accepted"
CLOSED = "closed"


class PlanError(ValueError):
    """A plan that cannot be kept as given; the message says why. ``index``: the place
    (from 0) in the plan as given of the package it is about, None for the plan as a
    whole (so a caller names the item of its own file)."""

    def __init__(self, message: str, index: Optional[int] = None) -> None:
        super().__init__(message)
        self.index = index


# ── the format ───────────────────────────────────────────────────────────────

def validate(raw: Any, *, session: bool = False) -> list[dict[str, Any]]:
    """The plan's packages, checked whole, each with only the format's fields. *raw*: the
    list, or ``{"children": [...]}`` / ``{"packages": [...]}``. *session*: a session plan's
    packages (each names its ``brain``; ``base`` is a ref, never the lead run's
    ``@worktree``). Raises PlanError naming the first rule broken (its ``index``: the
    package it is about, as given); a cycle names every package on it."""
    items = raw
    if isinstance(raw, dict):
        items = raw.get("packages") if "packages" in raw else raw.get("children")
    if not isinstance(items, list) or not items:
        raise PlanError('the plan is {"%s": [{"wp", "title", "task", "acceptance", "execution", '
                        '"returns", ...}, ...]}' % ("packages" if session else "children"))
    keys = SESSION_KEYS if session else PLAN_KEYS
    out, seen = [], set()
    for i, c in enumerate(items):
        if not isinstance(c, dict):
            raise PlanError(f"work package {i + 1} is not an object", i)
        extra = set(c) - set(keys)
        if extra:
            raise PlanError(f"work package {i + 1}: unknown field(s) {', '.join(sorted(extra))}", i)
        wp = str(c.get("wp") or "")
        if not WP_RE.fullmatch(wp) or wp in seen:
            raise PlanError(f"work package {i + 1}: wp must be a unique id (letters, digits, - or _)", i)
        seen.add(wp)
        for key in ("title", "task", "acceptance", "execution", "returns") + (("brain",) if session else ()):
            if not isinstance(c.get(key), str) or not c[key].strip():
                raise PlanError(f"{wp}: {key} is required (one complete text)", i)
        if len(c["task"]) > MAX_TASK_CHARS:
            raise PlanError(f"{wp}: the task is longer than {MAX_TASK_CHARS} characters", i)
        for key, most in FIELD_CAPS.items():
            if isinstance(c.get(key), str) and len(c[key]) > most:
                raise PlanError(f"{wp}: {key} is longer than {most} characters (a dispatch takes at most that)", i)
        if session and len(c["title"]) > MAX_TITLE_CHARS:
            raise PlanError(f"{wp}: the title is longer than {MAX_TITLE_CHARS} characters", i)
        if session and len(c["brain"]) > 80:
            raise PlanError(f"{wp}: brain is a Brain's name", i)
        for key in ("hive", "needs_private") if session else ():
            if c.get(key) is not None and not isinstance(c[key], str):
                raise PlanError(f"{wp}: {key} is a text", i)
        if c.get("page_for") is not None and not isinstance(c["page_for"], str):
            raise PlanError(f"{wp}: page_for is a text: who comes to the page and what they come to answer", i)
        after = c.get("after") or []
        if not isinstance(after, list) or not all(isinstance(a, str) for a in after):
            raise PlanError(f"{wp}: after is a list of work package ids", i)
        base = c.get("base")
        if base is not None and not (isinstance(base, list) and all(isinstance(b, str) for b in base)):
            raise PlanError(f"{wp}: base is a list like [\"<ref>\"] or [\"<repo>=<ref>\"]", i)
        if base is not None and len(base) > MAX_BASE_REFS:
            raise PlanError(f"{wp}: base names at most {MAX_BASE_REFS} starts", i)
        if session and base and "@worktree" in base:
            raise PlanError(f"{wp}: @worktree is a lead run's base; a session plan's base is a ref", i)
        repos = c.get("repos")
        if repos is not None and not (isinstance(repos, list) and repos
                                      and all(isinstance(r, str) and r.strip() for r in repos)):
            raise PlanError(f"{wp}: repos is a list of repository names like [\"A\", \"B\"] "
                            "(left out: every one the Brain binds)", i)
        if repos is not None and len(repos) > MAX_PACKAGE_REPOS:
            raise PlanError(f"{wp}: repos names at most {MAX_PACKAGE_REPOS} repositories", i)
        files = c.get("files") if session else None
        if files is not None:
            try:
                files = _clean_files(files)
            except ValueError as e:
                raise PlanError(f"{wp}: {e}", i) from None
            if files and c["returns"] != "commits":
                raise PlanError(f"{wp}: files are what a package that returns commits changes; this one "
                                f"returns {c['returns'][:20]}", i)
        for key in ("brief", "why", "mode") if session else ():
            if c.get(key) is not None and not isinstance(c[key], str):
                raise PlanError(f"{wp}: {key} is a text", i)
        kept = {k: c[k] for k in keys if k in c}
        if files is not None:
            kept["files"] = files
        if session and "source_ref" in kept:
            from core import source_ref
            try:
                ref = source_ref.clean(kept.pop("source_ref"))
            except source_ref.SourceRefError as e:
                raise PlanError(f"{wp}: {e}", i) from None
            if ref is not None:
                kept["source_ref"] = ref                # kept as a dispatch keeps it: trimmed
        out.append(kept)
    ids = {c["wp"] for c in out}
    for i, c in enumerate(out):
        if c["wp"] in (c.get("after") or []):
            raise PlanError(f"{c['wp']}: after names {c['wp']} itself; a package cannot wait for itself", i)
        missing = [a for a in c.get("after") or [] if a not in ids]
        if missing:
            raise PlanError(f"{c['wp']}: after names {', '.join(missing)}, not in the plan", i)
    loop = cycle(out)
    if loop:
        first = min(i for i, c in enumerate(out) if c["wp"] in loop)
        raise PlanError("after makes a cycle: " + ", ".join(
            f"{a} waits for {b}" for a, b in zip(loop, loop[1:] + loop[:1]))
            + " (packages on the cycle: " + ", ".join(loop) + ")", first)
    return out


def _clean_files(files: Any) -> list[str]:
    """``files`` as kept: each a repository path or folder with ``/`` between its parts, without
    a leading ``./`` or a trailing ``/``, each once; a pattern stands for the folder above its
    first ``*`` (``src/*.py``: ``src``), which can only name more. ValueError otherwise."""
    say = ('files is a list of repository paths or folders like ["src/a.py", "docs"], relative to the '
           "repository's root")
    if not isinstance(files, list) or not all(isinstance(f, str) and f.strip() for f in files):
        raise ValueError(say)
    if len(files) > MAX_PACKAGE_FILES:
        raise ValueError(f"files names at most {MAX_PACKAGE_FILES} paths (a folder stands for all in it)")
    out = []
    for f in files:
        parts = [p for p in f.strip().split("/") if p != "."]
        if parts and parts[-1] == "":
            parts.pop()
        parts = parts[:next((n for n, p in enumerate(parts) if "*" in p), len(parts))]
        if not parts or "" in parts or ".." in parts or len(f) > MAX_FILE_CHARS:
            raise ValueError(f"{say}; not {f[:80]!r}")
        out.append("/".join(parts))
    return list(dict.fromkeys(out))


def cycle(packages: list[dict[str, Any]]) -> Optional[list[str]]:
    """The packages of one cycle along ``after`` (each waits for the next, the last for the
    first), or None when the graph has none. Depth-first, in the plan's order, so the same
    plan always names the same cycle."""
    after = {c["wp"]: [a for a in c.get("after") or [] if isinstance(a, str)] for c in packages}
    state: dict[str, int] = {}               # 1: on the path, 2: done
    path: list[str] = []

    def visit(wp: str) -> Optional[list[str]]:
        state[wp] = 1
        path.append(wp)
        for a in after.get(wp, []):
            if a not in after:
                continue
            if state.get(a) == 1:
                return path[path.index(a):]
            if a not in state:
                found = visit(a)
                if found:
                    return found
        path.pop()
        state[wp] = 2
        return None

    for c in packages:
        if c["wp"] not in state:
            found = visit(c["wp"])
            if found:
                return list(found)
    return None


def layers(packages: list[dict[str, Any]]) -> dict[str, int]:
    """wp -> its layer: 0 without ``after``, else one more than the highest layer it waits
    for. *packages* must have no cycle (``validate``)."""
    by = {c["wp"]: c for c in packages}
    out: dict[str, int] = {}

    def layer(wp: str, depth: int = 0) -> int:
        if wp in out:
            return out[wp]
        if depth > len(by):                  # a cycle: validate refuses it; never loop here
            raise PlanError("after makes a cycle")
        ups = [a for a in by[wp].get("after") or [] if a in by]
        out[wp] = 1 + max((layer(a, depth + 1) for a in ups), default=-1)
        return out[wp]

    for c in packages:
        layer(c["wp"])
    return out


#: said once with ``overlaps``
OVERLAP_ADVICE = (
    "Packages that change the same paths at the same time conflict when they come back: the second one is landed "
    "by hand. Put the shared part into a first package the others wait for (`after`), or join them into one. "
    "Only a version number, a README entry or locale lines are fine to change in both. This is advice: nothing "
    "was refused")


def overlaps(items: Iterable[dict[str, Any]], repos_of: Callable[[dict[str, Any]], Iterable[str]],
             going: Optional[Iterable[str]] = None) -> dict[str, Any]:
    """What the packages of one plan that would run at the same time both expect to change.
    *items*: the plan's packages as its view has them (``derive``'s ``state`` and ``dropped`` with
    ``after``, ``returns`` and ``files``); *repos_of*: the repositories a package works on, by one
    key each. *going*: the packages a dispatch sends now, compared with each other and with those
    still running; None (the plan was written): every package not over yet, two that wait for one
    another left out unless both run already. A pair that both went out before is left out: it is
    too late to say. Only packages that return commits to one repository are compared.

    ``{"overlaps": [{"path", "packages"}], "overlap_advice", "files_wanted"}``: each shared path
    (the narrower one when a folder holds a file) with the packages in the plan's order; the
    advice when there is one; and, for a plan that was written, one sentence asking for ``files``
    when packages that would run together in one repository could not be compared for want of it."""
    items = list(items)
    after = {i["wp"]: i.get("after") or [] for i in items}       # a wait may pass through a document
    items = [i for i in items if i.get("returns") == "commits"]
    sends = None if going is None else set(going)
    live = [i for i in items if i["wp"] in (sends or ()) or i.get("state") == "sent"
            or (sends is None and i.get("state") not in ("done", "closed") and not i.get("dropped"))]
    repos = {i["wp"]: set(repos_of(i)) for i in live}
    files = {i["wp"]: set(i.get("files") or ()) for i in live}

    def out(i: dict[str, Any]) -> bool:
        return i["wp"] in (sends or ()) or i.get("state") == "sent"

    def waits(a: str, b: str) -> bool:
        seen, todo = set(), [a]
        while todo:
            for u in after.get(todo.pop(), ()):
                if u == b:
                    return True
                if u not in seen:
                    seen.add(u)
                    todo.append(u)
        return False

    def inside(some: set, others: set) -> set:
        """The paths of *some* that *others* holds, itself or a folder above it."""
        return {f for f in some if any(f[:n] in others for n in
                                       [k for k, ch in enumerate(f) if ch == "/"] + [len(f)])}
    shared: dict[tuple[str, str], set[str]] = {}
    bare: set[str] = set()
    for n, a in enumerate(live):
        for b in live[n + 1:]:
            both = repos[a["wp"]] & repos[b["wp"]]
            if not both or (out(a) and out(b) if sends is None else not {a["wp"], b["wp"]} & sends):
                continue
            if not (out(a) and out(b)) and (waits(a["wp"], b["wp"]) or waits(b["wp"], a["wp"])):
                continue
            fa, fb = files[a["wp"]], files[b["wp"]]
            bare |= {i["wp"] for i, f in ((a, fa), (b, fb)) if not f}
            for path in inside(fa, fb) | inside(fb, fa):
                for repo in both:
                    shared.setdefault((path, repo), set()).update((a["wp"], b["wp"]))
    order = [i["wp"] for i in live]
    # the same path of two repositories is two conflicts, unless the same packages share both
    at: dict[str, list[set[str]]] = {}
    for (path, _repo), wps in sorted(shared.items(), key=lambda kv: (kv[0][0], -len(kv[1]), kv[0][1])):
        if not any(wps <= more for more in at.setdefault(path, [])):
            at[path].append(wps)
    found = [{"path": path, "packages": [w for w in order if w in wps]} for path in at for wps in at[path]]
    got: dict[str, Any] = {"overlaps": found}
    if found:
        got["overlap_advice"] = OVERLAP_ADVICE
    if bare and sends is None:
        got["files_wanted"] = (
            f"{', '.join(w for w in order if w in bare)}: no `files` on a package that would return commits to a "
            "repository another one changes at the same time, so what they share is not known. Write the paths or "
            "folders each expects to change into the plan (\"files\": [\"src/a.py\", \"docs\"])")
    return got


def frozen_changes(old: dict[str, Any], new: Optional[dict[str, Any]], keys: Iterable[str]) -> list[str]:
    """The frozen fields (*keys*) a rewrite changes of a package that went out; ``["*"]``
    when the rewrite drops it."""
    if new is None:
        return ["*"]
    return [k for k in keys if (old.get(k) or None) != (new.get(k) or None)]


# ── what the plan looks like now (derived, never stored) ─────────────────────

def _epoch(value: Any) -> Optional[float]:
    if isinstance(value, (int, float)):
        return float(value)
    if not isinstance(value, str) or not value:
        return None
    try:
        d = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return (d if d.tzinfo else d.replace(tzinfo=timezone.utc)).timestamp()


def derive(packages: list[dict[str, Any]], rows: Iterable[dict[str, Any]],
           facts: Optional[dict[str, dict[str, Any]]] = None, now: Any = None) -> dict[str, Any]:
    """What the plan looks like now, from three inputs only: its *packages* (validated),
    the dispatch *rows* that carry its packages (``wp``, ``dispatch_id``, ``sent_at``; in
    the dispatch log's order, oldest first) and *facts* about those dispatches
    (dispatch id -> ``{stage, done_at, closed_at, discarded, discard_why}``: the Swarm Out
    stage, when it was accepted or closed, and whether an explicit discard closed it, with
    that command's why). *now*: an ISO time or epoch seconds (default: the clock).

    A package is done when its latest dispatch is ``accepted``. A package not sent is
    ``ready`` (every package it waits for is done), ``upstream_closed`` (one of them has a
    latest dispatch that is ``closed``: discarded, its Hive gone, expired, reverted, or is
    a package not sent that is dropped), else ``waiting`` (``waits_for``: the ones not
    done). A sent one is ``done``, ``closed`` or ``sent`` with its stage, and two marks:
    ``early`` (the upstream packages none of whose dispatches had been accepted when it
    was sent) and ``closed_later`` (those that closed after it was sent).

    Every package carries ``dropped`` and ``dropped_why``: a ``closed`` one whose latest
    dispatch was closed by an explicit discard (its facts say ``discarded``, with
    ``discard_why``) is dropped, and so is an ``upstream_closed`` one each of whose closed
    upstream packages is dropped (``dropped_why``: "upstream W2 dropped"). A package
    closed any other way is not: it still needs its agent's decision. The plan is
    ``done`` when every package is either accepted or dropped (so nothing is live and
    nothing can still go out). The
    longest chain is the one with the most packages along ``after`` (a tie: the longer
    time, then the plan's order); a sent package's time runs from its latest send to its
    acceptance or close, or to now."""
    facts = facts or {}
    t_now = _epoch(now) if now is not None else datetime.now(timezone.utc).timestamp()
    by = {c["wp"]: c for c in packages}
    latest: dict[str, dict[str, Any]] = {}
    count: dict[str, int] = {}
    every: dict[str, list[dict[str, Any]]] = {}
    for r in rows:
        wp = r.get("wp") if isinstance(r, dict) else None
        if wp in by:
            latest[wp] = r                    # the log's order: the last row is the latest
            count[wp] = count.get(wp, 0) + 1
            every.setdefault(wp, []).append(r)

    def done_by(wp: str, at: Optional[float]) -> bool:
        """One of *wp*'s dispatches was accepted at or before *at* (one accepted with no
        time known counts as before: nothing says otherwise)."""
        for r in every.get(wp, []):
            f = facts.get(str(r.get("dispatch_id"))) or {}
            if f.get("stage") != DONE:
                continue
            t = _epoch(f.get("done_at"))
            if t is None or at is None or t <= at:
                return True
        return False
    layer = layers(packages)

    def fact(wp: str) -> dict[str, Any]:
        r = latest.get(wp)
        if r is None:
            return {}
        return facts.get(str(r.get("dispatch_id"))) or {}

    def stage(wp: str) -> Optional[str]:
        return fact(wp).get("stage") if wp in latest else None

    done = {wp for wp in by if stage(wp) == DONE}
    closed = {wp for wp in by if stage(wp) == CLOSED}
    out = []
    for c in packages:
        wp = c["wp"]
        ups = list(c.get("after") or [])
        item: dict[str, Any] = {"wp": wp, "title": c.get("title"), "after": ups, "layer": layer[wp],
                                "dispatches": count.get(wp, 0)}
        if wp not in latest:
            shut = [u for u in ups if u in closed]
            waits = [u for u in ups if u not in done]
            item.update(sent=False, state="upstream_closed" if shut else "waiting" if waits else "ready",
                        waits_for=waits, closed_upstream=shut, seconds=None)
        else:
            r, f = latest[wp], fact(wp)
            sent_at = _epoch(r.get("sent_at"))
            st = f.get("stage")
            end = _epoch(f.get("done_at") if st == DONE else f.get("closed_at") if st == CLOSED else None)
            early, later = [], []
            for u in ups:
                uf = fact(u)
                # judged as of its send: an upstream accepted before and dispatched again
                # since is not "not done" for it
                if not done_by(u, sent_at):
                    early.append(u)
                u_closed = _epoch(uf.get("closed_at"))
                if u in closed and (u_closed is None or sent_at is None or u_closed > sent_at):
                    later.append(u)
            stop = end if end is not None else (t_now if st not in (DONE, CLOSED) else None)
            item.update(sent=True, state="done" if st == DONE else "closed" if st == CLOSED else "sent",
                        stage=st, dispatch_id=r.get("dispatch_id"), sent_at=r.get("sent_at"),
                        early=early, closed_later=later,
                        seconds=max(0, int(stop - sent_at)) if stop is not None and sent_at is not None else None)
        item.update(dropped=False, dropped_why=None)
        if item["state"] == "closed" and fact(wp).get("discarded"):
            item.update(dropped=True, dropped_why=_line(fact(wp).get("discard_why")) or "discarded")
        out.append(item)
    items = {i["wp"]: i for i in out}
    # a package not sent behind dropped ones (in layer order: its upstream is judged first)
    for c in sorted(packages, key=lambda c: layer[c["wp"]]):
        i = items[c["wp"]]
        if i["sent"]:
            continue
        ups = list(c.get("after") or [])
        gone = [u for u in ups if u in items and not items[u]["sent"] and items[u]["dropped"]]
        if gone:
            i.update(state="upstream_closed",
                     closed_upstream=[u for u in ups if u in set(i["closed_upstream"]) | set(gone)])
        shut = i.get("closed_upstream") or []
        if i["state"] == "upstream_closed" and shut and all(items[u]["dropped"] for u in shut):
            i.update(dropped=True, dropped_why=f"upstream {', '.join(shut)} dropped")
    # the longest chain: most packages, then the longest time, then the plan's order
    best: dict[str, tuple[int, int, list[str]]] = {}
    for c in sorted(packages, key=lambda c: layer[c["wp"]]):
        wp = c["wp"]
        own = items[wp].get("seconds") or 0
        prev = [best[a] for a in c.get("after") or [] if a in best]
        top = max(prev, key=lambda b: (b[0], b[1]), default=(0, 0, []))
        best[wp] = (top[0] + 1, top[1] + own, top[2] + [wp])
    order = {c["wp"]: i for i, c in enumerate(packages)}
    tip = max(best.values(), key=lambda b: (b[0], b[1], -order[b[2][-1]])) if best else (0, 0, [])
    chain = [{"wp": wp, "seconds": items[wp].get("seconds"), "state": items[wp]["state"]} for wp in tip[2]]
    by_layer: dict[int, list[str]] = {}
    for c in packages:
        by_layer.setdefault(layer[c["wp"]], []).append(c["wp"])
    return {"packages": out,
            "layers": [by_layer[k] for k in sorted(by_layer)],
            "ready": [i["wp"] for i in out if i["state"] == "ready"],
            "done": all(i["state"] == "done" or i["dropped"] for i in out),
            "longest": {"chain": chain, "seconds": tip[1]}}


#: how much of a discard's why a package carries (one line)
MAX_DROPPED_WHY_CHARS = 200


def _line(text: Any) -> str:
    """*text* as one line of at most MAX_DROPPED_WHY_CHARS ("" for none)."""
    return " ".join(str(text or "").split())[:MAX_DROPPED_WHY_CHARS]


# ── the text DAG ─────────────────────────────────────────────────────────────

def duration(seconds: Optional[int]) -> str:
    """``35m``, ``1h12m``, ``2d3h``; ``—`` for none."""
    if seconds is None:
        return "—"
    m = int(seconds) // 60
    if m < 60:
        return f"{m}m"
    h, m = divmod(m, 60)
    if h < 48:
        return f"{h}h{m:02d}m" if m else f"{h}h"
    d, h = divmod(h, 24)
    return f"{d}d{h}h"


_STAGE_WORD = {"running": "running", "needs_answer": "waiting for an answer", "awaiting": "result back",
               "stopped": "stopped"}


def label(item: dict[str, Any]) -> str:
    """One package as the text DAG shows it."""
    wp, st = item["wp"], item["state"]
    if item.get("dropped"):
        word = "dropped: " + str(item.get("dropped_why") or "discarded")
    elif st == "done":
        word = "✓"
    elif st == "closed":
        word = "✗ closed"
    elif st == "sent":
        word = _STAGE_WORD.get(str(item.get("stage") or ""), "sent")
    elif st == "ready":
        word = "ready"
    elif st == "upstream_closed":
        word = "upstream closed (" + ", ".join(item.get("closed_upstream") or []) + ")"
    else:
        word = "waits for " + ", ".join(item.get("waits_for") or [])
    marks = []
    if item.get("early"):
        marks.append("sent before " + ", ".join(item["early"]) + " was done")
    if item.get("closed_later"):
        marks.append(", ".join(item["closed_later"]) + " closed after it was sent")
    return f"{wp} {word}" + (f" [{'; '.join(marks)}]" if marks else "")


def render_text(view: dict[str, Any]) -> str:
    """The layered text DAG (design §4.3): a head line, one line per layer, the longest
    chain with each package's time (… while it still runs) and the time it has taken, the
    packages ready to dispatch, and the notes (``view["notes"]``)."""
    items = {i["wp"]: i for i in view.get("packages") or []}
    n = len(items)
    head = f"{view.get('kind') or 'plan'} {view.get('plan')} · {view.get('title') or ''} · {n} package" \
           + ("" if n == 1 else "s")
    lines = [head]
    for k, wps in enumerate(view.get("layers") or []):
        lines.append(f"layer {k}  " + "   ".join(label(items[w]) for w in wps if w in items))
    chain = (view.get("longest") or {}).get("chain") or []
    if chain:
        bits = []
        for c in chain:
            t = c.get("seconds")
            more = "…" if c.get("state") == "sent" else ""
            bits.append(c["wp"] + (f" {duration(t)}{more}" if t is not None else ""))
        lines.append("longest chain  " + " → ".join(bits)
                     + f"    elapsed {duration((view.get('longest') or {}).get('seconds') or 0)}")
    lines.append("ready  " + (", ".join(view.get("ready") or []) or "—"))
    for note in view.get("notes") or []:
        lines.append("note  " + note)
    return "\n".join(lines)


def summary_line(view: dict[str, Any]) -> str:
    """The plan in one line, for the change block before a message: what is ready and
    what waits (``plan <title>: W6 ready; W8 waits for W6``)."""
    bits = []
    for i in view.get("packages") or []:
        if i.get("dropped"):
            continue
        if i["state"] == "ready":
            bits.append(f"{i['wp']} ready")
        elif i["state"] == "waiting":
            bits.append(f"{i['wp']} waits for {', '.join(i.get('waits_for') or [])}")
        elif i["state"] == "upstream_closed":
            bits.append(f"{i['wp']} upstream closed ({', '.join(i.get('closed_upstream') or [])})")
        elif i.get("closed_later"):
            bits.append(f"{i['wp']}: {', '.join(i['closed_later'])} closed after it was sent")
    title = " ".join(str(view.get("title") or view.get("plan") or "").split())[:80]
    n = len(view.get("packages") or [])
    if not bits:
        if view.get("done"):
            dropped = sum(1 for i in view.get("packages") or [] if i.get("dropped"))
            if dropped:
                return f"plan {title}: all {n} packages ended ({dropped} dropped)"
            return f"plan {title}: all {n} packages done"
        return f"plan {title}: every package sent, none waiting to go"
    return f"plan {title}: " + "; ".join(bits)


# ── the dispatch counters ────────────────────────────────────────────────────

#: held for a whole count, the dispatch log's read included (so two dispatches of one
#: package cannot both count the log before either row is written)
_DISPATCH_LOCK = threading.Lock()
#: guards _INFLIGHT only, never held over a read: ``release`` (called on the event loop)
#: takes nothing else
_FLIGHT_LOCK = threading.Lock()
#: (plan or lead run id, wp) -> dispatches of it in flight (counted with the log's rows)
_INFLIGHT: dict[tuple[str, str], int] = {}


class CountRefused(ValueError):
    """A dispatch the counters do not let through; the message says why."""


#: what each refusal says, for a lead run's child and for a session plan's package
_WORDS = {
    "child": {
        "again_cmd": "(`child rerun`, or `child dispatch --again`)",
        "open": "still has an open child: discard or take it first",
        "self": "do it in the run yourself, or leave it out and say so in the delivery",
        "total": "children", "rest": "do the rest in the run yourself, or leave it out and say so in the delivery",
    },
    "plan": {
        "again_cmd": "(`swarm_out rerun`, or `swarm_out plan dispatch --again <wp> --note-file F`)",
        "open": "still has an open dispatch: accept or discard it first",
        "self": "do it yourself, or leave it out and tell the person",
        "total": "packages", "rest": "do the rest yourself, leave it out and tell the person, or start a new "
                                     "plan for the rest with --new",
    },
}


def reserve(key: str, wp: str, rows: "Iterable[dict] | Callable[[], Iterable[dict]]", *,
            belongs: Callable[[dict], bool], again: bool, is_open: Callable[[dict], bool],
            max_wp: int = MAX_WP_DISPATCHES, max_plan: Optional[int] = None,
            kind: str = "plan") -> None:
    """Count one dispatch of work package *wp* of the plan *key* (a session plan's id or a
    lead run's id) and hold its place, or raise CountRefused naming the rule. *rows*: the
    dispatch log (every row so far), or the function that reads it (then read under the
    count's lock); *belongs*: whether a row is one of this plan's. Without *again* a
    package that went out, or is going out now, is refused (a new attempt says it is
    one); with it, one that never went out, is going out now or still has an open dispatch
    (*is_open*). At most *max_wp* dispatches of one package and, when given, *max_plan*
    of the plan (a lead run's total), in flight included. Each one let through is ``release``d when its dispatch ends."""
    w = _WORDS[kind]
    with _DISPATCH_LOCK:
        # in flight first, then the log: a dispatch that ends between the two reads is
        # counted twice (refused at worst), never not at all
        with _FLIGHT_LOCK:
            inflight = dict(_INFLIGHT)
        log = [r for r in (rows() if callable(rows) else rows) if isinstance(r, dict) and belongs(r)]
        mine = [r for r in log if r.get("wp") == wp]
        logged = len(mine)
        flying = inflight.get((key, wp), 0)
        sent = logged + flying
        if not again and sent:
            raise CountRefused(f"{wp} went out already: a new attempt at it is a correction {w['again_cmd']}")
        if again and flying:
            raise CountRefused(f"{wp} is being dispatched now: wait for that dispatch to end")
        if again and not logged:
            raise CountRefused(f"{wp} never went out: dispatch it, not again")
        if again and any(is_open(r) for r in mine):
            raise CountRefused(f"{wp} {w['open']}")
        if sent >= max_wp:
            raise CountRefused(f"{wp} was dispatched {sent} times already (at most {max_wp}): {w['self']}")
        total = len(log) + sum(n for (k, _), n in inflight.items() if k == key)
        if max_plan is not None and total >= max_plan:
            raise CountRefused(f"{key} has dispatched {total} {w['total']} (at most {max_plan}): {w['rest']}")
        with _FLIGHT_LOCK:
            _INFLIGHT[(key, wp)] = _INFLIGHT.get((key, wp), 0) + 1


def in_flight(key: str) -> list[str]:
    """The packages of plan *key* whose dispatch ``reserve`` let through and that has not
    ended yet (no row of it may be in the log)."""
    with _FLIGHT_LOCK:
        return sorted(wp for (k, wp), n in _INFLIGHT.items() if k == key and n > 0)


def release(key: str, wp: str) -> None:
    """The dispatch ``reserve`` let through has ended (its row, if one was written, is in
    the log now)."""
    with _FLIGHT_LOCK:
        n = _INFLIGHT.get((key, wp), 0) - 1
        if n > 0:
            _INFLIGHT[(key, wp)] = n
        else:
            _INFLIGHT.pop((key, wp), None)


def is_open(row: dict) -> bool:
    """Nothing has closed this dispatch yet (settled, handled by its run, discarded): read
    from its settle record; one that cannot be read is not known closed."""
    import logging
    from core import swarm_out_settle
    try:
        rec = swarm_out_settle.load(str(row.get("dispatch_id") or ""))
    except Exception as exc:  # noqa: BLE001 — a record that cannot be read is not known closed
        logging.getLogger(__name__).warning("dispatch_plan: settle record of %s unreadable (%s)",
                                            row.get("dispatch_id"), type(exc).__name__)
        return True
    return not (rec.get("settled") or rec.get("handled_at") or rec.get("abandoned_at"))


# ── sending packages (the CLIs' side) ────────────────────────────────────────

CORRECTION_HEAD = "\n\n## Correction after the previous attempt\n\n"
#: how long the ``/spec`` calls of one send may take in all (they run four at once, before
#: the batch): the agent runs the command under a 590 s Bash timeout and the batch's own
#: wait is DISPATCH_TIMEOUT_S (540 s, scripts/swarm_out), so the specs get what is left.
#: A package whose spec has not answered by then is refused as one that did not go out
SPECS_BUDGET_S = 40


def corrected(task: str, note: str) -> str:
    """The task of a new attempt: the package's task with the correction after it."""
    if not note.strip():
        return task
    return (task + CORRECTION_HEAD + "The previous attempt at this work package did not meet the "
            "acceptance. Do the task again with this in mind:\n\n" + note.strip())


def _body(item: dict[str, Any], brain: str, note: str) -> dict[str, Any]:
    """What ``/spec`` and ``/dispatch`` both take of a package."""
    return {"brain": brain, "task": corrected(item["task"], note), "acceptance": item["acceptance"],
            "mode": item.get("mode"), "execution": item["execution"], "why": item.get("why") or "",
            "returns": item["returns"], **({"base": item["base"]} if item.get("base") else {}),
            **({"repos": item["repos"]} if item.get("repos") else {}),
            **({"page_for": item["page_for"]} if item.get("page_for") else {}),
            **({"needs_private": item["needs_private"]} if item.get("needs_private") else {}),
            **({"source_ref": item["source_ref"]} if item.get("source_ref") else {})}


def spec_all(http: Callable[..., dict], items: list[dict[str, Any]], *, brain_of: Callable[[dict], str],
             note: str = "", spec_link: Optional[dict] = None) -> list[dict[str, Any]]:
    """``/spec`` for each package (four at once), in *items*' order: ``{"body", "revision"}``
    for one the daemon took, ``{"failure": {wp, ok: False, detail[, refused]}}`` for one it
    refused (admission's refusals included) or that did not answer within the specs' one
    shared SPECS_BUDGET_S (each call waits only for what is left of it). *http*: the
    caller's ``(method, path, body, timeout=)`` that returns the daemon's JSON or ``{"ok":
    False, …}``."""
    import time
    from concurrent.futures import ThreadPoolExecutor
    deadline = time.monotonic() + SPECS_BUDGET_S

    def one(item: dict[str, Any]) -> dict[str, Any]:
        body = _body(item, brain_of(item), note)
        left = deadline - time.monotonic()
        if left <= 0:
            return {"failure": {"wp": item["wp"], "ok": False, "detail": (
                f"its spec did not get its turn within the {SPECS_BUDGET_S} s the specs of one send have; "
                "nothing was sent: send it again")}}
        spec = http("POST", "/spec", {**body, **(spec_link or {})}, timeout=left)
        if spec.get("ok") is False:
            return {"failure": {"wp": item["wp"], "ok": False, "detail": spec.get("detail")}}
        if spec.get("refusals"):
            return {"failure": {"wp": item["wp"], "ok": False, "refused": True, "detail": "; ".join(spec["refusals"])}}
        return {"body": body, "revision": (spec.get("spec") or {}).get("revision")}
    if not items:
        return []
    with ThreadPoolExecutor(max_workers=min(4, len(items))) as pool:
        return list(pool.map(one, items))


def send_specced(http: Callable[..., dict], items: list[dict[str, Any]], specced: list[dict[str, Any]], *,
                 session: Optional[str], link: dict[str, Any], again_of: str = "",
                 timeout: float = 540) -> list[dict[str, Any]]:
    """Dispatch the packages ``spec_all`` took in ONE ``POST /dispatch/batch``, each item
    with the plan's link (*link*: ``{"parent_run": …}`` for a lead run's child, ``{"plan":
    …}`` for a session plan's package), its ``wp``, its Hive when it names one, and
    ``again`` for a new attempt (*again_of*: the dispatch it follows). Returns each
    package's result in *items*' order: ``{wp, ok, dispatch_id, hive[, again_of, frozen]}``,
    or ``{wp, ok: False, detail[, refused, maybe_sent, fields, duplicate_of]}`` (``duplicate_of``:
    the open dispatch of the same ``source_ref`` it was refused for; the others still go out). A batch call with no
    answer (``maybe_sent`` from *http*) may have sent any of them: each says so."""
    results: list[Optional[dict[str, Any]]] = [None] * len(items)
    send: list[tuple[int, dict[str, Any]]] = []
    for i, (item, got) in enumerate(zip(items, specced)):
        if "failure" in got:
            results[i] = got["failure"]
            continue
        send.append((i, {**got["body"], "title": f"{item['wp']} · {item['title']}"[:120],
                         "brief": item.get("brief") or "", "revision": got["revision"], **link,
                         "wp": item["wp"], **({"hive": item["hive"]} if item.get("hive") else {}),
                         **({"again": True} if again_of else {})}))
    if not send:
        return [r for r in results if r is not None]
    # a plan is written whole and the plan route takes at most 100 packages, so any send
    # of a plan's packages fits one batch (the batch route takes 100 too)
    out = http("POST", "/dispatch/batch", {"session": session, "items": [b for _i, b in send]}, timeout=timeout)
    by = {r.get("index"): r for r in out.get("results") or [] if isinstance(r, dict)} \
        if out.get("ok") is not False else {}
    for n, (i, _b) in enumerate(send):
        wp = items[i]["wp"]
        r = by.get(n)
        if out.get("ok") is False:
            results[i] = {"wp": wp, "ok": False, "detail": out.get("detail"),
                          **({"maybe_sent": True} if out.get("maybe_sent") else {})}
        elif r is None:
            results[i] = {"wp": wp, "ok": False, "detail": "the daemon gave no answer for this package"}
        elif r.get("ok") is True:
            results[i] = {"wp": wp, "ok": True, "dispatch_id": r.get("dispatch_id"), "hive": r.get("hive"),
                          **({"again_of": again_of} if again_of else {}),
                          **({"frozen": r["frozen"]} if isinstance(r.get("frozen"), dict) else {})}
        else:
            results[i] = {"wp": wp, "ok": False, "detail": r.get("detail"),
                          **{k: r[k] for k in ("refused", "maybe_sent", "fields", "duplicate_of") if r.get(k)}}
    return [r for r in results if r is not None]


def send_batch(http: Callable[..., dict], items: list[dict[str, Any]], *, brain_of: Callable[[dict], str],
               session: Optional[str], link: dict[str, Any], note: str = "", again_of: str = "",
               spec_link: Optional[dict] = None, timeout: float = 540) -> list[dict[str, Any]]:
    """``spec_all`` then ``send_specced``: a package whose spec was refused says why, the
    others go out together."""
    specced = spec_all(http, items, brain_of=brain_of, note=note, spec_link=spec_link)
    return send_specced(http, items, specced, session=session, link=link, again_of=again_of, timeout=timeout)
