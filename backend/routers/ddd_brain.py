"""DDD Brain Hub — projection router (/api/ddd/brains…).

The backend half of the Brain Hub "lens" (design 2026-07-28), grown across four
Runs. Every endpoint is a READ projection over existing state that introduces NO
stored metric (R30#4: every count is computed live per request).

The read handlers:

  GET  /api/ddd/brains                     → Gallery: one summary card per DDD (with
                                             learnedWeek, what each Brain learned in
                                             the last 7 days).
  GET  /api/ddd/brains/{name}              → Brain view: six-section breakdown +
                                             per-entry type/section of ② docs.
  PUT  /api/ddd/brains/{name}/level        → The project's level (core/content_level).
  GET  /api/ddd/brains/{name}/knowledge    → What the Brain learned: CDF-written
                                             entries by layer and type (core/brain_knowledge).
  GET  /api/ddd/brains/{name}/distribution → Distribute: the last output + its freshness.
  GET  /api/ddd/brain/search               → the Brain page's search: every Brain, memory,
                                             corrections, Library, or one Brain (core/brain_find).
  POST /api/ddd/brain/search/further       → the same search looked at by a model, best first,
                                             in any language (core/brain_find_further).
  GET  /api/ddd/brain/recent               → what was decided and corrected in the last 7 days.

The only change a person makes to what a Brain learned is the withdrawal route of the
ingestion router (it deletes the entry); the git-diff review queue, its watermark and
its hunk reject were removed (design 2026-10-30-brain-change-feed: a user's own Brains
are not in git, so it showed nothing for them).

No app-layer auth on these reads — consistent with every other SwarmAI router (the
daemon binds 127.0.0.1 and Hive fronts /api/* with Caddy basic_auth). The one write a
Brain page makes, withdrawing an entry, goes through POST /api/ingestion/redact.

Data sources:
  - structure   ← core.ddd_paths (six-section layout SSOT — NEVER hardcode dirs)
  - judgment    ← core.ddd_entry_lifecycle.parse_entries (type/section/source)
  - change      ← `git status --porcelain -z` (run here via asyncio.to_thread —
                  Gate-1 revision: we do NOT import workspace_api's private
                  `_get_git_status` across a router boundary) + `git log -1`
  - pending     ← core.attention_authority (per-brain Need-You items)

Design conformance:
  - ⑤ Delivery (bindings.yaml) / ⑥ Refresher (REFRESHER.md) resolve to the
    project ROOT via ddd_paths; they are single well-known FILES, so we
    enumerate them as such and NEVER iterdir the project root (Gate-1 revision).
  - No ref_count / recall-heat number is emitted (ref_count is dead — showing it
    would be fabricated data).
  - An empty ③Gates section is COMPLETE, not broken (R31).
"""

from __future__ import annotations

import asyncio
import json
from core import executors
import logging
import os
import subprocess
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Literal, Optional

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

from core.ddd_entry_lifecycle import (
    VALID_TYPES,
    EntryMetadata,
    parse_entries,
)
from core.ddd_paths import IDENTITY_FILE, ddd_path, section_dir
from core.project_agent import (
    PROJECT_AGENT_FILE,
    dispatch_problems,
    load_project_agent,
    project_agent_status,
)
from core.ddd_setup_state import read_setup_progress, read_setup_state
from core.project_registry import DDD_CANONICAL_DOCS, get_pinned_projects

logger = logging.getLogger(__name__)


def _GIT_READ_ENV() -> dict:
    """Environment for this module's git calls: ``GIT_OPTIONAL_LOCKS=0`` so a
    read (status / diff / log) never refreshes the index, which would take
    .git/index.lock and collide with chat's per-turn snapshot (design
    left-nav-backend-and-visual-system.md B5)."""
    return {**os.environ, "GIT_OPTIONAL_LOCKS": "0"}

router = APIRouter(tags=["ddd-brain"])

# The 4 canonical ② docs whose entries carry a type. Single-source
# from project_registry (Run 0 rule — never hardcode the canonical-4 tuple).
_KNOWLEDGE_DOCS = DDD_CANONICAL_DOCS

# Section descriptor: (key, circled-num, display label, OWN|GOVERN, curator role).
# Curator roles are informational seams for future multi-user ownership (design
# §4.2) — single writer today. Verbatim from the AGENTS.md six-section table.
_SECTIONS: tuple[tuple[str, str, str, str, str], ...] = (
    ("identity", "①", "Identity & Manifest", "OWN", "Owner"),
    ("knowledge", "②", "Knowledge", "OWN", "PM / Tech Lead / QA / TPM"),
    ("gates", "③", "Gates", "OWN", "Tech Lead"),
    ("capabilities", "④", "Capabilities", "OWN", "Tech Lead"),
    ("delivery", "⑤", "Delivery Contract", "GOVERN", "TPM / SDM"),
    ("refresher", "⑥", "Refresher", "GOVERN", "TPM / SDM"),
)


# ─── Workspace resolution ────────────────────────────────────────────────────

def _workspace_root() -> Path:
    """Resolve the active workspace root (…/SwarmWS).

    Uses the swarm_workspace_manager's resolver so tests + prod agree. Falls
    back to the conventional path if the manager isn't wired (test import).
    """
    try:
        from core.swarm_workspace_manager import swarm_workspace_manager

        # public wrapper (== _resolve_workspace_path(None)) — avoids coupling to
        # the private method (meta-review nit); same resolver projects.py uses.
        return Path(swarm_workspace_manager.get_workspace_path())
    except Exception:  # pragma: no cover - defensive fallback
        logger.debug("_workspace_root: suppressed exception on a fail-safe path", exc_info=True)
        from config import get_swarmws
        return get_swarmws()


def _projects_root() -> Path:
    return _workspace_root() / "Projects"


def _resolve_brain_dir(name: str) -> Optional[Path]:
    """Resolve a brain NAME to its project dir, CONTAINED within Projects/.

    Defense-in-depth (Gate-2 security): Starlette already normalizes `../` in the
    URL path (a traversal name 404s at routing), but this is where an endpoint
    (the Brain knowledge view) turns an external name into a filesystem path. So we
    containment-check here too: the
    resolved dir MUST be a direct child of the resolved Projects/ root AND carry a
    .project.json. Anything else → None (→ 404), never a path outside Projects/."""
    root = _projects_root().resolve()
    try:
        pd = (_projects_root() / name).resolve()
    except (OSError, ValueError):
        return None
    if pd.parent != root:                      # must be a DIRECT child of Projects/
        return None
    if not (pd.is_dir() and (pd / ".project.json").exists()):
        return None
    return pd


def _list_project_dirs() -> list[Path]:
    """Every DDD project dir (a Projects/ child carrying a .project.json)."""
    root = _projects_root()
    if not root.is_dir():
        return []
    dirs = [
        d for d in root.iterdir()
        if d.is_dir() and (d / ".project.json").exists()
    ]
    dirs.sort(key=lambda d: d.name.lower())
    return dirs


# ─── Runs: last landing + in-progress, per project ───────────────────────────

def _run_facts(ws: Path) -> dict[str, dict]:
    """{project name: {"landed_at": ISO | None, "live": bool}} from the runs of the
    last 30 days (core.run_index.recent, a cached read; no git). Design
    left-nav-backend-and-visual-system.md B3: a project's changes and commits are
    what its pipeline runs landed, so Brain Hub reads them from the runs.

    landed: a legacy run with recorded ``commits`` (its ``completed_at``), or a v1 run
    whose ``landing`` is landed / human_override (its ``updated_at``). live: any run
    whose status is in ``run_index.LIVE_STATUSES``. Blocking: call it off the loop."""
    from core import run_index
    out: dict[str, dict] = {}
    for r in run_index.recent(ws):
        name = r.path.parents[3].name
        facts = out.setdefault(name, {"landed_at": None, "live": False})
        data = r.data
        if data.get("status") in run_index.LIVE_STATUSES:
            facts["live"] = True
        if data.get("commits"):
            at = data.get("completed_at") or data.get("updated_at")
        elif data.get("landing") in ("landed", "human_override"):
            at = data.get("updated_at")
        else:
            at = None
        if isinstance(at, str) and at and (facts["landed_at"] is None or at > facts["landed_at"]):
            facts["landed_at"] = at
    return out


# ─── Git: per-file marks of the brain detail view (read-only, no index lock) ──


def _map_git_xy(xy: str) -> str:
    """Map a porcelain XY code to our status vocabulary (read by
    ``_batch_git_status``)."""
    if "U" in xy:
        return "conflicting"
    if "R" in xy:
        return "renamed"
    if xy == "??":
        return "untracked"
    if "D" in xy:
        return "deleted"
    if "A" in xy:
        return "added"
    return "modified"


def _batch_git_status(project_dir: Path) -> dict[str, str]:
    """ONE `git status --porcelain -z` over the project subtree → {ws-rel path →
    status} (run_43dc94f6 perf). Replaces N per-file forks in the detail view.

    Keyed by WORKSPACE-relative posix path (``project_dir.relative_to(ws)/file_rel``,
    as the detail view builds it), so a member lookup is
    `.get(ws_rel, "clean")` — a file NOT in porcelain (unchanged, or gitignored per
    STEERING #5) is absent → caller defaults "clean", identical to the per-file
    "empty stdout → clean". Scoped `-- <project_rel>` so git scans only this subtree
    (not the whole repo → no latency regression). Fail-soft: .git-absent / non-zero /
    timeout / OSError → {} so every lookup falls back to "clean" (parity with the
    per-file except path). Rename-aware: porcelain -z emits `R<sp> new\\0old\\0` as
    TWO null fields (VERIFIED against real git — the FIRST field is the NEW path, the
    second is OLD) — key the NEW path (the one on disk + in a member list), consume
    both fields (Gate-1 E)."""
    ws = _workspace_root()
    if not (ws / ".git").exists():  # worktree/submodule has .git as a FILE
        return {}
    try:
        proj_rel = project_dir.relative_to(ws).as_posix()
    except ValueError:
        return {}
    try:
        result = subprocess.run(  # lifetime: a short local git command; starts no long-lived children
            ["git", "status", "--porcelain", "-z", "-unormal", "--", proj_rel],
            cwd=str(ws), capture_output=True, text=True, timeout=5,
            env=_GIT_READ_ENV(),
        )
    except (OSError, subprocess.TimeoutExpired):
        return {}
    if result.returncode != 0:
        return {}
    out: dict[str, str] = {}
    fields = result.stdout.split("\0")
    i = 0
    while i < len(fields):
        rec = fields[i]
        if not rec.strip():
            i += 1
            continue
        xy = rec[:2]
        path = rec[3:]  # porcelain: "XY <path>", path starts at index 3
        if "R" in xy:
            # rename/copy: this field is the NEW path; the NEXT field is the OLD path
            # (porcelain -z order). Key the new path, consume both fields.
            out[path] = "renamed"
            i += 2
            continue
        out[path] = _map_git_xy(xy)
        i += 1
    return out


def _relative_time(iso: Optional[str]) -> str:
    """Human 'N ago' from an ISO timestamp (computed live — never stored)."""
    if not iso:
        return "never"
    try:
        then = datetime.fromisoformat(iso)
    except ValueError:
        return "unknown"
    if then.tzinfo is None:
        then = then.replace(tzinfo=timezone.utc)
    delta = datetime.now(timezone.utc) - then
    secs = int(delta.total_seconds())
    if secs < 0:
        return "just now"
    if secs < 3600:
        return f"{max(1, secs // 60)}m ago"
    if secs < 86400:
        return f"{secs // 3600}h ago"
    return f"{secs // 86400}d ago"


# ─── Pending Need-You items (read-only) ───────────────────────────────────────

def _pending_by_source(project_name: str) -> dict[str, int]:
    """THIS brain's Need You items, counted per source (escalation | job | …).

    Asks the unified AttentionAuthority (per-brain query), so a brain with an open
    L2 escalation never shows "✓ Nothing needs you" (design
    2026-08-08 §1 root cause #1). The per-source split lets the Hub say WHAT waits
    (a Run, an escalation). Governance (brain=None) is OS-level and excluded.
    """
    try:
        from core.attention_authority import collect

        out: dict[str, int] = {}
        for it in collect(_workspace_root(), brain=project_name).items:
            if it.handler == "person":  # what Swarm handles itself never waits on the person
                out[it.source] = out.get(it.source, 0) + 1
        return out
    except Exception as e:
        # Degrade-observable (GC19): still return {} so the gallery cannot 500
        # (list_brains needs no-500), but LOG the failure type — a silent
        # empty result renders a real authority failure as "nothing needs you".
        logger.warning("pending_count failed for %s, defaulting to 0: %s", project_name, e)
        return {}


def _setup_parked(project_dir: Path) -> Optional[int]:
    """The CDF units parked until this Brain's setup is finished, or None when it is not
    setting up or the CDF store cannot be read (the card then says nothing about them)."""
    if read_setup_state(project_dir) != "setting-up":
        return None
    try:
        from core.ingestion.pipeline_v2 import setup_parked_count
        return setup_parked_count(project_dir.name)
    except Exception as e:  # noqa: BLE001 -- the gallery never 500s on this line
        logger.warning("setup parked count failed for %s: %s", project_dir.name, e)
        return None


def _pending_count(project_name: str) -> int:
    """Count of items in THIS brain's Need You queue (all sources)."""
    return sum(_pending_by_source(project_name).values())


# ─── Section member enumeration (six-section, SSOT-resolved) ─────────────────

def _section_members(project_dir: Path, key: str) -> list[str]:
    """Project-relative member paths for a section, via ddd_paths SSOT.

    ⑤/⑥ resolve to '.' (root) — they are single well-known FILES, so we return
    the specific file (if present) and NEVER iterdir the root (Gate-1 revision).
    ① is the single AGENTS.md file. ②/③/④ are real directories we scan (files
    for ②, immediate children for ③/④).
    """
    if key == "identity":
        return [IDENTITY_FILE] if (project_dir / IDENTITY_FILE).exists() else []

    if key == "delivery":
        # ⑤ = bindings.yaml (what it governs + the repo delivery contract) and the
        # Project Agent definition next to it (how it delivers).
        out = []
        p = ddd_path(project_dir, "bindings.yaml")
        if p.exists():
            out.append(_rel(project_dir, p))
        if (project_dir / PROJECT_AGENT_FILE).is_file():
            out.append(PROJECT_AGENT_FILE)
        return out

    if key == "refresher":
        p = ddd_path(project_dir, "REFRESHER.md")
        return [_rel(project_dir, p)] if p.exists() else []

    if key == "knowledge":
        # ② members = the canonical docs (PRODUCT/TECH/…). They live directly
        # under 2-understanding/ (resolved per-doc via ddd_path's canonical-doc
        # special case) — NOT under section_dir("knowledge"), which is the
        # 2-understanding/knowledge/ recall CORPUS subdir. Enumerate per-doc.
        out = []
        for doc in _KNOWLEDGE_DOCS:
            fp = ddd_path(project_dir, doc)
            if fp.exists():
                out.append(_rel(project_dir, fp))
        return out

    # ③ gates / ④ capabilities — real section directories, immediate children.
    d = section_dir(project_dir, key)
    if not d.is_dir() or d == project_dir:
        return []

    # skip dotfiles / .gitkeep.
    out = []
    for child in sorted(d.iterdir(), key=lambda c: c.name.lower()):
        if child.name.startswith("."):
            continue
        out.append(_rel(project_dir, child))
    return out


def _rel(project_dir: Path, p: Path) -> str:
    try:
        return p.relative_to(project_dir).as_posix()
    except ValueError:
        return p.name


# ─── Summary + detail builders ───────────────────────────────────────────────

# The 7 knowledge types — imported from the SSOT (ddd_entry_lifecycle.VALID_TYPES),
# NOT re-declared, so a future 8th type can't be silently under-counted here.
_TYPE_KEYS = VALID_TYPES


def _parse_knowledge_docs_grouped(project_dir: Path) -> dict[str, list[EntryMetadata]]:
    """Parse the ② canonical docs ONCE into {project-relative-path → entries}
    (run_43dc94f6 perf). Keyed by _rel(project_dir, ddd_path(doc)) — the SAME
    string _section_members yields for a knowledge member — so a detail caller can
    reuse it for ALL parse consumers (typeCounts, sections[].entries,
    per-file entryCount) instead of reading+parsing the same 4 docs 4+ times.

    Stores ALL entries UNFILTERED: every entry in a main file is in force.
    Missing/unreadable doc degrades to no key (matches the sibling helpers' skip),
    so a caller's `.get(key, [])` yields the same [] the self-parse path would.
    """
    grouped: dict[str, list[EntryMetadata]] = {}
    for doc in _KNOWLEDGE_DOCS:
        p = ddd_path(project_dir, doc)
        if not p.exists():
            continue
        try:
            grouped[_rel(project_dir, p)] = parse_entries(p.read_text(encoding="utf-8"))
        except (OSError, ValueError, UnicodeError):
            continue
    return grouped


def _gallery_entry_stats(
    project_dir: Path, parsed: Optional[dict[str, list[EntryMetadata]]] = None
) -> dict:
    """ONE parse pass over the ② canonical docs → {typeCounts}.

    `parsed`: a pre-parsed {rel→entries} dict from the detail path to REUSE instead
    of re-reading the docs; None → self-parse, identical output. typeCounts is keyed
    by the 7 VALID_TYPES; parse_entries clamps any unknown type to 'guideline'.
    There is no sinking count: nothing in a main file decays (brain-driven §2.3).
    """
    type_counts = {k: 0 for k in _TYPE_KEYS}
    for doc in _KNOWLEDGE_DOCS:
        p = ddd_path(project_dir, doc)
        if not p.exists():
            continue
        try:
            if parsed is not None:
                entries = parsed.get(_rel(project_dir, p), [])
            else:
                entries = parse_entries(p.read_text(encoding="utf-8"))
            for e in entries:
                # entry_type is guaranteed ∈ VALID_TYPES (clamped in parse_entries);
                # .get guard is belt-and-suspenders against a future new type.
                if e.entry_type in type_counts:
                    type_counts[e.entry_type] += 1
        # UnicodeError (a ValueError) on a non-UTF-8 doc must NOT crash the
        # gallery — a single bad file degrades to 0, never a 500 (PIT44 class).
        except (OSError, ValueError, UnicodeError):
            continue
    return {"typeCounts": type_counts}


def _entry_count(project_dir: Path) -> int:
    total = 0
    for doc in _KNOWLEDGE_DOCS:
        p = ddd_path(project_dir, doc)
        if p.exists():
            try:
                total += len(parse_entries(p.read_text(encoding="utf-8")))
            except (OSError, ValueError, UnicodeError):
                continue
    return total


def _file_mtime_relative(fp: Path) -> str:
    """Human 'N ago' of a file's FILESYSTEM mtime (NOT git-commit time).

    Filesystem stat is the correct source for the DDD-doc hero cards' "last
    updated": non-SwarmAI DDD projects are gitignored (STEERING #5), so a
    git-commit time would be empty/wrong for them, while st_mtime is always real.
    Computed live (never stored — R30#4). Feeds the existing _relative_time
    formatter via an ISO string. Missing/unstattable file → "unknown"."""
    try:
        ts = datetime.fromtimestamp(fp.stat().st_mtime, tz=timezone.utc).isoformat()
    except OSError:
        return "unknown"
    return _relative_time(ts)


def _brain_health_base(project_dir: Path, pending: int, *,
                       run_facts: Optional[dict] = None) -> dict:
    """The CHEAP health fields present at EVERY density (gallery + detail).

    `run_facts` is this project's entry of `_run_facts`: the
    gallery computes it once for every project; None (detail / single brain) reads
    it here (a cached run_index read, no git).

    - liveRun: the project has a pipeline run in progress.
    - lastChangeRelative: when its newest landed run landed, "--" when none landed
      in the last 30 days.
    """
    facts = run_facts if run_facts is not None else \
        _run_facts(_workspace_root()).get(project_dir.name, {})
    landed = facts.get("landed_at")
    return {
        "pending": pending,
        "liveRun": bool(facts.get("live")),
        "lastChangeRelative": _relative_time(landed) if landed else "--",
    }


def build_brain_state(
    project_dir: Path, *, with_noise: bool, pending_override: Optional[dict[str, int]] = None,
    parsed: Optional[dict[str, list[EntryMetadata]]] = None,
    run_facts: Optional[dict] = None,
) -> dict:
    """THE single source of a brain's state (Cycle-1 unify — no fork).

    ONE builder feeds BOTH routes; the ONLY axis is `with_noise` (a.k.a. detail):
      - with_noise=False → gallery projection: identity + sectionsPresent +
        lifecycleStage + the CHEAP health base + typeCounts. The ONE cheap parse
        pass (_gallery_entry_stats) yields the 7-type histogram;
        it does NOT compute the detail-only block.
      - with_noise=True  → detail superset: the same base PLUS the admission-passing
        detail metrics (escalation/recall/recent activity). The parameter keeps
        its old name; there is no noise metric (nothing decays, brain-driven §2.3).

    The health shape is a SUPERSET, not two different shapes: detail = base ∪ metrics.
    typeCounts is a top-level SIBLING of health (like lifecycleStage), NOT nested in
    health — so the gallery's exact 4-key health contract is preserved.

    Callers (_brain_summary, _brain_detail) delegate here — there is no second,
    independent health builder. `_brain_detail` layers sections/entries/specs on top.
    """
    name = project_dir.name
    present = _sections_present(project_dir)
    # pending_override lets the GALLERY (list_brains) aggregate the attention channel
    # ONCE via collect(ws) and partition per-brain, instead of paying a full-workspace
    # collect(brain=name) scan per project (measured 4.67s × N = the 7s stall). When
    # None (the detail/single-brain path), fall back to the per-brain _pending_count.
    by_source = pending_override if pending_override is not None else _pending_by_source(name)
    pending = sum(by_source.values())
    # `parsed` (run_43dc94f6): the detail path parses the ② docs once and passes them
    # here so the stats reuse them (None → self-parse, gallery unchanged).
    stats = _gallery_entry_stats(project_dir, parsed=parsed)  # typeCounts
    health = _brain_health_base(project_dir, pending, run_facts=run_facts)
    recent = _recent_activity(project_dir)
    if with_noise:
        # Thread the already-computed `pending` into the detail metrics so
        # escalationPending reuses it instead of a SECOND _pending_count() scan
        # (the per-open double-scan; _pending_count → collect() is the expensive leg).
        health.update(_brain_detail_metrics(project_dir, pending=pending,
                                            recent_activity=recent))
    # On the detail path `parsed` is in hand — reuse its entry count instead of
    # a third re-parse inside _lifecycle_stage (_entry_count re-reads the same ②
    # docs). sum-over-parsed == _entry_count(project_dir): both iterate _KNOWLEDGE_DOCS
    # with the same parse_entries + same fault-skip, unfiltered. None (gallery) →
    # _lifecycle_stage self-parses, unchanged.
    entry_count = sum(len(v) for v in parsed.values()) if parsed is not None else None
    return {
        "name": name,
        "kind": _read_kind(project_dir),
        "description": _read_description(project_dir),
        "sectionsPresent": present,
        "lifecycleStage": _lifecycle_stage(project_dir, pending, entry_count=entry_count),
        # setting-up | ready | None (no record: a Brain made before setup tracking)
        "setupState": read_setup_state(project_dir),
        # {done, total} checks from the last P6 --record while setting up, else None
        "setupProgress": read_setup_progress(project_dir),
        # while setting up: how many CDF units wait for the setup to finish (parked
        # brain_setting_up, written once it is ready), else None
        "setupParked": _setup_parked(project_dir),
        # ready (a Hive task can run on it) | invalid (the agent fixes it) | None (no file)
        "projectAgentStatus": project_agent_status(project_dir),
        "health": health,
        "typeCounts": stats["typeCounts"],
        # health.pending split by source: escalation | job | ….
        # A sibling of health (the gallery's 4-key health contract holds).
        "pendingBySource": by_source,
        # CDF writes into this DDD in the last 30 days. A sibling of health (like
        # typeCounts) so the gallery's 4-key health contract holds; detail health
        # carries the same number as health.recentActivity (one computation).
        "recentActivity": recent,
    }


def _recent_activity(project_dir: Path) -> int:
    """recentActivity — "is it growing?" (value, not size): how many units CDF wrote into
    this project's DDD in the last 30 days, counted in the CDF write journal (the record of
    every write; the old ddd-changelog.jsonl has no writer any more). It is a
    sedimentation signal, never an entry count, so the UI calls it "sediments". No journal
    yet (a fresh install) or an unreadable one → 0, never fabricated, never None. The
    project is matched by its folder name, case-sensitively, as CDF records it."""
    import sqlite3
    try:
        from core.ingestion.queries import project_write_count
        from core.ingestion.store import connect_ro
        conn = connect_ro()
    except (FileNotFoundError, sqlite3.Error):
        return 0
    try:
        since = (datetime.now(timezone.utc) - timedelta(days=30)).isoformat()
        return project_write_count(conn, project_dir.name, since)
    except sqlite3.Error:
        return 0
    finally:
        conn.close()


def _brain_detail_metrics(
    project_dir: Path, pending: Optional[int] = None, recent_activity: Optional[int] = None,
) -> dict:
    """The DETAIL-only, admission-passing DDD health metrics (per-open).

    Design: Knowledge/Designs/2026-08-04-ddd-health-metrics-brainhub-component.md.
    Each metric earns its place by the §1 admission gate (owner action + live/read,
    never a frozen verdict). Layered on top of the cheap base ONLY when
    build_brain_state(with_noise=True) — NEVER on the gallery projection
    (with_noise=False). This is the sole detail-only block; the base is always cheap.

    - escalationPending: the caller's already-computed `pending` (same source as the
      gallery — no divergence, and no SECOND _pending_count scan per open). Falls back
      to _pending_count(name) only if the caller passes None (defensive / direct call).
    - recall: {value:None, experimental:True} — recall_suite is a pinned-corpus
      benchmark with no cheap per-DDD value; the tile is shown but labeled experimental
      (design §4), never fabricated.
    """
    recent_activity = recent_activity if recent_activity is not None else _recent_activity(project_dir)

    return {
        "escalationPending": pending if pending is not None else _pending_count(project_dir.name),
        "recall": {"value": None, "experimental": True},
        "recentActivity": recent_activity,
    }


def _sections_present(project_dir: Path) -> dict[str, bool]:
    return {key: bool(_section_members(project_dir, key)) for key, *_ in _SECTIONS}


def _lifecycle_stage(
    project_dir: Path, pending: int,
    entry_count: Optional[int] = None,
) -> str:
    """Heuristic stage (design §4.1 R4 — explicit + cheap, not over-modeled).

    CREATE     — skeleton only, no sedimented knowledge yet.
    GROW       — has ② knowledge entries (the default steady state).
    REVIEW     — has pending Need-You items awaiting a human decision.
    DISTRIBUTE — has a distribute output under .artifacts/.
    A brain with 0 governed assets is COMPLETE, not stuck (R31) — so we never
    emit a 'blocked' stage; the four are progressive-but-non-terminal.

    ORDER — REVIEW dominates DISTRIBUTE (not step-index order). A brain that has
    already distributed AND has accrued new pending items must surface REVIEW,
    not DISTRIBUTE: a pending human decision is the more actionable signal, and the
    frontend renders lifecycleStage as a linear stepper (DISTRIBUTE = terminal),
    so DISTRIBUTE-first would light the bar fully green and HIDE the un-reviewed
    work. `health.pending` still carries the count independently.

    `entry_count` (perf, run_9af622ee): the detail path already parsed the ② docs
    (build_brain_state's `parsed`) and passes their entry count here so this doesn't
    re-parse via _entry_count(). It is authoritative for the request — both counts
    derive from the same _KNOWLEDGE_DOCS parse under the same read, so they match; a
    TOCTOU divergence (a doc becoming unreadable mid-request) would only make the passed
    count the fresher of two equally-valid reads. None (gallery + direct callers) →
    self-parse via _entry_count, byte-identical to before.
    """
    if pending > 0:
        return "REVIEW"
    if _has_distribute_output(project_dir):
        return "DISTRIBUTE"
    # `entry_count` (detail path) is the count from the caller's single ②-doc parse —
    # reuse it instead of a redundant _entry_count() re-parse. It is authoritative for
    # this request (both derive from the same _KNOWLEDGE_DOCS parse under the same read).
    # None (gallery / the 4 direct unit tests) → self-parse via _entry_count, unchanged.
    count = entry_count if entry_count is not None else _entry_count(project_dir)
    if count > 0:
        return "GROW"
    return "CREATE"


def _distribute_output_dir(project_dir: Path) -> Optional[Path]:
    """The distribute-output dir under .artifacts/ if one exists, else None.

    Single source for BOTH the lifecycle-stage bool (via _has_distribute_output)
    and the Run-3 distribution projection (which needs the PATH + mtime). Returns
    the FIRST matching well-known output dir."""
    art = project_dir / ".artifacts"
    if not art.is_dir():
        return None
    for pat in ("dist", "distribute", "package", "packages"):
        cand = art / pat
        if cand.exists():
            return cand
    return None


def _has_distribute_output(project_dir: Path) -> bool:
    return _distribute_output_dir(project_dir) is not None


def _read_kind(project_dir: Path) -> str:
    """The asset kind, read from aim.json if present (asset-neutral — R31)."""
    aim = project_dir / "aim.json"
    if aim.exists():
        try:
            import json

            data = json.loads(aim.read_text(encoding="utf-8"))
            kind = data.get("kind") or data.get("asset_kind")
            if isinstance(kind, str) and kind:
                return kind
        except (OSError, ValueError):
            pass
    return "knowledge"


def _read_description(project_dir: Path) -> Optional[str]:
    """A one-line brain briefing, read from aim.json `description` if present
    (same aim.json file _read_kind reads — one small extra read_text per project, not
    a tree scan). Returns None when aim.json is absent/unreadable/malformed or the
    field is missing/non-string, so the gallery card cleanly omits the briefing line
    (daemon-skew safe). The create-time placeholder (DEFAULT_AIM_DESCRIPTION, exact
    match) also reads as None: it describes the format, not the Brain."""
    from core.swarm_workspace_manager import DEFAULT_AIM_DESCRIPTION

    aim = project_dir / "aim.json"
    if aim.exists():
        try:
            import json

            data = json.loads(aim.read_text(encoding="utf-8"))
            desc = data.get("description") if isinstance(data, dict) else None
            if isinstance(desc, str) and desc.strip():
                desc = desc.strip()
                if desc == DEFAULT_AIM_DESCRIPTION.replace("{project_name}", project_dir.name):
                    return None
                return desc
        except (OSError, ValueError):
            pass
    return None


def _brain_summary(project_dir: Path, pending_override: Optional[dict[str, int]] = None,
                   run_facts: Optional[dict] = None) -> dict:
    """Gallery card data (cheap: build_brain_state with_noise=False).

    `pending_override` / `run_facts` are the gallery's once-per-request aggregates
    (attention channel, _run_facts), so no card re-scans them."""
    return build_brain_state(
        project_dir, with_noise=False, pending_override=pending_override,
        run_facts=run_facts,
    )


def _brain_detail(project_dir: Path) -> dict:
    # Detail = the single builder's full state (with_noise=True) PLUS the
    # per-open-only structural extras (sections/entries/specs/hasCodeIntel).
    # health/identity/lifecycle come from build_brain_state — no second builder.
    #
    # PERF (run_43dc94f6): parse the ② docs ONCE + fetch git status ONCE up front,
    # then feed EVERY downstream consumer from those two caches — instead of the old
    # path that read+parsed the same 4 docs 4+ times (_gallery_entry_stats +
    # _knowledge_entries + per-member _file_entry_count)
    # and forked git once per member (the old per-member _file_entry_count parse is
    # gone — entryCount now reads len off the shared parse). Response JSON is
    # byte-identical; only faster.
    parsed = _parse_knowledge_docs_grouped(project_dir)
    git_status = _batch_git_status(project_dir)
    ws = _workspace_root()

    def _git_of(rel: str) -> str:
        # Look up the member's WS-relative path in the batch dict (parity with the old
        # per-file key); absent (unchanged/gitignored) → "clean".
        try:
            ws_rel = (project_dir.relative_to(ws) / rel).as_posix()
        except ValueError:
            ws_rel = rel
        return git_status.get(ws_rel, "clean")

    state = build_brain_state(project_dir, with_noise=True, parsed=parsed)
    sections = []
    for key, num, label, own_govern, curator in _SECTIONS:
        member_rels = _section_members(project_dir, key)
        members = [
            {"path": rel, "gitStatus": _git_of(rel)}
            for rel in member_rels
        ]
        # ② knowledge members are the 4 canonical DDD docs surfaced as hero cards
        # (run_a607f2b0): enrich each with its own last-updated (fs mtime) + entry
        # count so the card answers "is this doc active, and how big". DETAIL-only —
        # never on the cheap gallery projection (build_brain_state with_noise=False).
        # entryCount reuses the shared parse (len of THIS doc's entries) — keyed by
        # m["path"], the same rel string _parse_knowledge_docs_grouped keys on.
        if key == "knowledge":
            for m in members:
                m["mtime"] = _file_mtime_relative(project_dir / m["path"])
                m["entryCount"] = len(parsed.get(m["path"], []))
        section = {
            "key": key,
            "num": num,
            "label": label,
            "ownGovern": own_govern,
            "curator": curator,
            "members": members,
            "entries": [],
            # R31: an empty section (esp. ③Gates) is COMPLETE, not broken.
            "completeNotBroken": len(members) == 0,
        }
        if key == "knowledge":
            section["entries"] = _knowledge_entries(project_dir, parsed=parsed)
        sections.append(section)

    # Layer the per-open structural extras onto the single builder's state.
    state["sections"] = sections
    # hasCodeIntel = a live PRESENCE check of the on-disk code_intel.db, NOT gated
    # on `kind` (all DDDs resolve to kind='knowledge'). One stat, per-brain-on-open.
    from core.code_intel import code_intel_db_for
    state["hasCodeIntel"] = code_intel_db_for(project_dir) is not None
    # hasSpecs = a survey.json exists (design 2026-10-27 §5.3): the Specs disclosure
    # renders only then, and fetches the list only when expanded.
    from core.brain_bootstrap.survey import survey_path
    state["hasSpecs"] = survey_path(project_dir).is_file()
    # projectAgent = the ⑤ Project Agent definition (project-agent.yaml), parsed and
    # validated; None when the Brain has none yet. One small file read, on open only.
    state["projectAgent"] = _agent_view(project_dir)
    from core import content_level
    state["level"] = content_level.view(project_dir.parent.parent, project_dir.name)
    return state


def _agent_view(project_dir: Path) -> dict | None:
    """The definition as a Brain's own page shows it. Its problems are the ones
    ``projectAgentStatus`` is decided by, so the page names what the list warned of."""
    agent = load_project_agent(project_dir, policies=True)
    if agent is not None:
        agent["problems"] = dispatch_problems(project_dir)
    return agent


def _knowledge_entries(
    project_dir: Path, parsed: Optional[dict[str, list[EntryMetadata]]] = None
) -> list[dict]:
    """Per-entry type/section for the ② canonical docs.

    `parsed` (run_43dc94f6): reuse the shared {rel→entries} dict instead of a live
    re-parse. None → self-parse (byte-identical). Doc iteration order + per-doc entry
    order are unchanged (same _KNOWLEDGE_DOCS loop, same parse_entries doc order), so
    the emitted list is identical whether shared or self-parsed.
    """
    out: list[dict] = []
    for doc in _KNOWLEDGE_DOCS:
        p = ddd_path(project_dir, doc)
        if not p.exists():
            continue
        rel = _rel(project_dir, p)
        if parsed is not None:
            entries = parsed.get(rel, [])
        else:
            try:
                entries = parse_entries(p.read_text(encoding="utf-8"))
            except (OSError, ValueError, UnicodeError):
                continue
        for e in entries:
            out.append({
                "title": e.title,
                "entryType": e.entry_type,
                "section": e.section,
                "source": e.source,
                "file": rel,
            })
    return out


# ─── Endpoints ───────────────────────────────────────────────────────────────

#: GET /ddd/brains slower than this logs its per-leg timings.
_SLOW_GALLERY_MS = 1500


def _general_summary() -> dict:
    """The General Brain on the Hub (design 2026-10-29-default-brains-and-project-agent-
    standard §3.1): not a ``Projects/`` DDD, so it is its own field, never in ``brains``.
    ``library`` counts what it really carries to a Hive: the Markdown of the sync
    allowlist (core/brain_sync, general branch). ``shadowed``: a ``Projects/`` Brain
    carries its name in some case (made before the name was reserved)."""
    from core import brain_sync
    from core.project_agent import GENERAL_BRAIN, general_brain_dir, is_general_name
    d = general_brain_dir(_workspace_root())
    files = [r for r in brain_sync._walk(d, True) if r.endswith(".md")]
    size = 0
    for r in files:
        try:
            size += (d / r).stat().st_size
        except OSError:
            pass
    from core.project_agent_ddd import identity
    return {"name": GENERAL_BRAIN,
            "description": identity(d),
            "library": {"files": len(files), "bytes": size},
            "projectAgentStatus": project_agent_status(d),
            "shadowed": any(is_general_name(p.name) for p in _list_project_dirs())}


#: an answer younger than this is not made again behind the next one
GALLERY_FRESH_S = 5.0
#: the last answer (``list_brains``), the Brains it is about, when it was made (monotonic
#: clock), and the reading that makes the next one with the Brains it reads
_GALLERY: dict[str, Any] = {"of": None, "data": None, "at": 0.0, "task": None, "task_of": None}


def _gallery_read(task: "asyncio.Task", of: tuple) -> None:
    mine = _GALLERY["task"] is task
    if mine:
        _GALLERY["task"] = None
    if task.cancelled():
        return
    if task.exception() is not None:
        logger.warning("brains gallery: reading it failed (%s)", type(task.exception()).__name__)
        return
    if mine:        # one that a newer reading took the place of says how it was before that
        _GALLERY.update(of=of, data=task.result(), at=time.monotonic())


def _read_gallery(dirs: list[Path], of: tuple, anew: bool = False, behind: bool = False) -> "asyncio.Task":
    """The reading of these Brains that runs, or a new one (*anew*: always, the one that runs
    began too early): many askers share it, and one that goes away does not end it."""
    task = _GALLERY["task"]
    if (anew or task is None or task.done() or _GALLERY["task_of"] != of
            or task.get_loop() is not asyncio.get_running_loop()):
        task = asyncio.ensure_future(_gallery(dirs, behind))
        _GALLERY.update(task=task, task_of=of)
        task.add_done_callback(lambda t: _gallery_read(t, of))
    return task


@router.get("/brains")
async def list_brains(fresh: bool = False) -> dict:
    """Gallery: one summary per DDD project (read-only). It answers from its last result and
    reads again behind it (``refreshing``: the page asks once more in a moment), because on a
    machine with many Brains a reading takes seconds and every worker of the nav pool. A Brain
    made, renamed or deleted since is another list: that one is waited for. ``fresh``: the
    caller changed a Brain's knowledge, so what was read before is not the newest."""
    dirs = await executors.run_nav(_list_project_dirs)
    of = (str(_workspace_root()), *(d.name for d in dirs))
    if _GALLERY["of"] != of:
        data = await asyncio.shield(_read_gallery(dirs, of, anew=fresh))
    else:
        data = _GALLERY["data"]
        if fresh or time.monotonic() - _GALLERY["at"] > GALLERY_FRESH_S:
            _read_gallery(dirs, of, anew=fresh, behind=True)
    return {**data, "pinned": get_pinned_projects(), "refreshing": _GALLERY["task"] is not None}


async def _gallery(dirs: list[Path], behind: bool = False) -> dict:
    """Every Brain's summary and the General Brain's, read now. *behind*: nobody waits for it, so
    it takes one worker of the nav pool at a time and leaves the other to who does."""
    import time as _time
    gate = asyncio.Semaphore(1 if behind else len(dirs) + 3)

    async def nav(fn, *args):
        async with gate:
            return await executors.run_nav(fn, *args)
    t_start = _time.perf_counter()
    leg_ms: dict[str, float] = {}

    async def _timed(name: str, coro):
        t = _time.perf_counter()
        try:
            return await coro
        finally:
            leg_ms[name] = (_time.perf_counter() - t) * 1000

    async def _general_leg() -> Optional[dict]:
        try:
            return await nav(_general_summary)
        except Exception as e:  # never 500 the gallery on the General Brain
            logger.warning("General Brain summary failed: %s", e)
            return None

    # Two producer legs, run concurrently; neither starts a subprocess (design
    # left-nav-backend-and-visual-system.md B3):
    # - pending: what waits on the person per Brain, from the attention channel's last
    #   whole read when it is recent, else one read for every Brain
    #   (attention_authority.person_counts). Fail-soft: any error -> every brain pending=0.
    # - runs: each project's last landing + in-progress state from its runs of the
    #   last 30 days (_run_facts, a cached run_index read). Fail-soft -> no facts.
    async def _pending_leg() -> dict[str, dict[str, int]]:
        try:
            from core.attention_authority import person_counts
            return await nav(person_counts, _workspace_root())
        except Exception as e:  # never 500 the gallery on an attention-scan hiccup
            logger.warning("attention aggregate failed, brains show pending=0: %s", e)
            return {}

    _pending_r, _runs_r, general = await asyncio.gather(
        _timed("pending", _pending_leg()),
        _timed("runs", nav(_run_facts, _workspace_root())),
        _timed("general", _general_leg()),
        return_exceptions=True,
    )
    general = general if isinstance(general, dict) else None
    pending_by_brain = _pending_r if isinstance(_pending_r, dict) else {}
    run_facts = _runs_r if isinstance(_runs_r, dict) else {}
    for _leg, _res in (("pending", _pending_r), ("runs", _runs_r)):
        if isinstance(_res, BaseException):
            logger.warning("brains list leg %s raised, degraded: %s", _leg, _res)

    t_sum = _time.perf_counter()
    results = await asyncio.gather(
        *(
            nav(_brain_summary, d, pending_by_brain.get(d.name, {}),
                              run_facts.get(d.name, {}))
            for d in dirs
        ),
        return_exceptions=True,
    )
    leg_ms["summaries"] = (_time.perf_counter() - t_sum) * 1000
    brains = []
    for d, r in zip(dirs, results):
        if isinstance(r, Exception):
            logger.warning("brain summary failed for %s: %s", d.name, r)
            continue
        brains.append(r)
    # pinned: SwarmAI-first ordered focus projects (existence-guarded). A field on
    # this response, NOT a separate endpoint (Gate-1: one fewer round-trip). The
    # frontend renders these as the top-row bento (SwarmAI big + 2 small stacked)
    # and the Welcome Top-N; the rest fall into the 3-per-row grid.
    # learnedWeek: what each Brain learned in the last 7 days (core/brain_knowledge), one
    # pass for every Brain, from the same source as the Brain page; fail-soft to absent.
    # The General Brain's entries in all, too: what its week is a share of
    try:
        from core.brain_knowledge import entry_count, week_counts
        from core.project_agent import GENERAL_BRAIN
        names = [b.get("name") for b in brains if b.get("name")] + ([GENERAL_BRAIN] if general else [])
        weeks = await _timed("learned", nav(week_counts, _workspace_root(), names))
        for b in brains:
            b["learnedWeek"] = weeks.get(b.get("name"), 0)
        if general:
            general["learnedWeek"] = weeks.get(GENERAL_BRAIN, 0)
            general["entries"] = await nav(entry_count, _workspace_root(), GENERAL_BRAIN)
    except Exception as e:  # never 500 the gallery on the count
        logger.warning("brains gallery: learned-this-week count failed: %s", e)
    total_ms = (_time.perf_counter() - t_start) * 1000
    # Measured 2026-10-23: 0.4-0.9 s warm, 3.8 s on the first call after a restart, with no
    # single leg dominating in a standalone run. Log the legs when slow, so the next slow
    # gallery says which one it was (design left-nav-overlay-single-source.md S4). The
    # total covers every leg, the learned-this-week count too: measured outside it, a
    # 7-9 s gallery (that count) logged nothing.
    if total_ms > _SLOW_GALLERY_MS:
        logger.warning("brains gallery slow: %.0f ms (%s, %d projects)", total_ms,
                       ", ".join(f"{k} {v:.0f}" for k, v in leg_ms.items()), len(dirs))
    # general: the built-in General Brain, second on the card wall (null if unreadable)
    return {"brains": brains, "general": general}


@router.get("/brains/{name}")
async def get_brain(name: str) -> dict:
    """Brain view: six-section breakdown + ② per-entry type/section.

    Resolves via _resolve_brain_dir for the SAME containment (parent==root +
    resolved-symlink) guard the review/distribution endpoints use — get_brain is
    read-only, but keeping all brain endpoints on one resolver removes the
    "why is this one different" seam (no bare _projects_root()/name join).
    """
    def _detail_or_none():
        project_dir = _resolve_brain_dir(name)   # containment-checked (parent==root, resolved)
        if project_dir is None:
            return None
        return _brain_detail(project_dir)

    detail = await executors.run_nav(_detail_or_none)
    if detail is None:
        raise HTTPException(status_code=404, detail=f"No such DDD brain: {name}")
    detail["level"] = await _with_switch(detail["level"])
    return detail


async def _with_switch(level: dict) -> dict:
    """The level view with whether Settings lists the person's switch (core/human_settings):
    the page names a way to it only then."""
    from core.human_settings import cloud_row_listed
    try:
        listed = await cloud_row_listed()
    except Exception as exc:  # noqa: BLE001 -- the Hives' store cannot be read: no way named, the page still opens
        logger.warning("ddd_brain: Hives not read (%s)", type(exc).__name__)
        listed = False
    return {**level, "switch": listed}


class LevelBody(BaseModel):
    level: Literal["public", "internal", "private"]


@router.put("/brains/{name}/level")
async def set_brain_level(name: str, body: LevelBody, request: Request) -> dict:
    """Write the project's level (core/content_level): who raises it is anyone; toward public
    it is the person's (403 for anyone else). 409 below what holds the project up (an internal
    repository, bindings nobody can read, an internal toolchain skill). Answers what
    ``GET /brains/{name}`` says as ``level``."""
    from core import caller_identity, content_level
    from core.swarm_workspace_manager import swarm_workspace_manager

    caller = caller_identity.of_request(request)

    def _checked() -> tuple[Path, str]:
        project_dir = _resolve_brain_dir(name)
        if project_dir is None:
            raise HTTPException(status_code=404, detail=f"No such DDD brain: {name}")
        ws = project_dir.parent.parent
        if content_level.lowers(ws, project_dir.name, body.level):
            caller_identity.require_person(caller, "lowering a project's level toward public")
        held = content_level.floor(project_dir) if body.level == "public" else []
        if held:
            raise HTTPException(status_code=409, detail=f"{project_dir.name} stays internal: "
                                + "; ".join(content_level.floor_words(held)))
        try:
            meta = json.loads((project_dir / ".project.json").read_text(encoding="utf-8"))
            return project_dir, str(meta["id"])
        except (OSError, ValueError, KeyError, TypeError):
            raise HTTPException(status_code=409, detail=f"{project_dir.name}'s .project.json cannot be read") from None

    project_dir, project_id = await executors.run_nav(_checked)
    ws = project_dir.parent.parent
    try:
        await swarm_workspace_manager.update_project(project_id, {"level": body.level},
                                                     source=caller_identity.journal_actor(caller),
                                                     workspace_path=str(ws))
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from None
    return await _with_switch(await executors.run_nav(content_level.view, ws, project_dir.name))


@router.get("/brains/{name}/eval")
async def get_brain_eval(name: str, refresh: bool = False) -> dict:
    """Brain Eval (design 2026-11-01-brain-eval-and-runs §2.2): is the Brain's knowledge
    healthy, and was it used. Read-only; a snapshot kept a few minutes
    (``core.brain_eval.snapshot``), ``refresh`` recomputes it."""
    from config import get_swarmws
    from core import brain_eval

    def _eval():
        project_dir = _resolve_brain_dir(name)
        if project_dir is None:
            return None
        return brain_eval.snapshot(project_dir.name, workspace=Path(get_swarmws()), refresh=refresh)

    result = await executors.run_nav(_eval)
    if result is None:
        raise HTTPException(status_code=404, detail=f"No such DDD brain: {name}")
    return result


# ─── What the Brain learned (design 2026-10-30-brain-change-feed) ─────────────
#
# The CDF-written entries of the Brain's main files, by layer and type, newest first,
# read from the files and the records (core/brain_knowledge) — never from git: a
# user's own Brains are not in git, so the git-diff review it replaces always showed
# nothing for them. The one action is the existing withdrawal route of the ingestion
# router, which deletes the entry.


@router.get("/brains/{name}/knowledge")
async def get_brain_knowledge(name: str, since: Literal["week", "month", "all"] = "week") -> dict:
    """What Brain *name* learned in the range (``week`` / ``month`` / ``all``)."""
    from core.brain_knowledge import knowledge
    from core.project_agent import is_general_name

    def _work() -> Optional[dict]:
        if not is_general_name(name) and _resolve_brain_dir(name) is None:   # contained (Gate-2)
            return None
        return knowledge(_workspace_root(), name, since)

    result = await executors.run_nav(_work)
    if result is None:
        raise HTTPException(status_code=404, detail=f"No such DDD brain: {name}")
    return result


# ─── Distribute tab (Run 3) ──────────────────────────────────────────────────
#
# A READ-ONLY projection of each DDD's last distribute output and its freshness.
# Nothing about reach is declared in the Brain: publishing is on demand, to the
# destination the person names in chat (s_ddd-distribute asks for it).
#
# The [Distribute this brain] button does NOT run distribution server-side:
# s_ddd-distribute is human-in-the-loop by design (asks for the destination +
# fail-closed content-safety scan + emit≠publish). The frontend sends the chat
# command instead — the HITL skill stays the only emit path (Gate-1/THINK).
# No stored metric — all live-computed (R30#4).


def _output_is_committed(out_dir: Path) -> bool:
    """Return whether the distribute-output directory has a commit in this tree.

    Uncommitted output has no commit baseline, so freshness remains unknown.
    """
    ws = _workspace_root()
    if not (ws / ".git").exists():
        return False
    try:
        rel = out_dir.relative_to(ws).as_posix()
    except ValueError:
        return False
    try:
        r = subprocess.run(  # lifetime: a short local git command; starts no long-lived children
            ["git", "log", "-1", "--format=%H", "--", rel],
            cwd=str(ws), capture_output=True, text=True, timeout=5,
            env=_GIT_READ_ENV(),
        )
    except (OSError, subprocess.TimeoutExpired):
        return False
    return r.returncode == 0 and bool(r.stdout.strip())


def _content_changed_since_output(project_dir: Path, out_dir: Path) -> Optional[bool]:
    """Return whether committed DDD content changed after the output commit.

    Commit identity, rather than filesystem or commit timestamps, defines ordering.
    Git timestamps have one-second resolution and filesystem mtimes are reset by
    checkout, so comparing either can miss a source commit created in the same second.
    ``None`` means Git could not establish the relationship.
    """
    ws = _workspace_root()
    if not (ws / ".git").exists():
        return None
    try:
        project_rel = project_dir.relative_to(ws).as_posix()
        output_rel = out_dir.relative_to(ws).as_posix()
    except ValueError:
        return None
    try:
        output_commit = subprocess.run(  # lifetime: a short local git command; starts no long-lived children
            ["git", "log", "-1", "--format=%H", "--", output_rel],
            cwd=str(ws), capture_output=True, text=True, timeout=5,
            env=_GIT_READ_ENV(),
        )
        output_hash = output_commit.stdout.strip()
        if output_commit.returncode != 0 or not output_hash:
            return None
        newer_content = subprocess.run(  # lifetime: a short local git command; starts no long-lived children
            ["git", "log", "-1", "--format=%H", f"{output_hash}..HEAD", "--",
             project_rel, f":(exclude){project_rel}/.artifacts/**"],
            cwd=str(ws), capture_output=True, text=True, timeout=5,
            env=_GIT_READ_ENV(),
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    if newer_content.returncode != 0:
        return None
    return bool(newer_content.stdout.strip())


def _distribution_state(project_dir: Path) -> dict:
    """Live distribution projection for one DDD (its last output and its freshness)."""
    out_dir = _distribute_output_dir(project_dir)
    output_path: Optional[str] = None
    last_distribute_time: Optional[str] = None
    # TRISTATE (F2): None = freshness UNKNOWN. A committed output provides an
    # exact Git baseline; later commits touching reviewable DDD content make it
    # stale. An uncommitted output has no baseline, so it remains unknown.
    source_changed_since: Optional[bool] = None
    if out_dir is not None:
        output_path = out_dir.name  # the .artifacts/<name> stem (never an abs host path)
        try:
            out_mtime = out_dir.stat().st_mtime
            last_distribute_time = datetime.fromtimestamp(
                out_mtime, tz=timezone.utc
            ).isoformat()
            if _output_is_committed(out_dir):
                # Source freshness is a commit-order question. The output commit is
                # the baseline; any later commit touching reviewable DDD content
                # (excluding .artifacts) makes the output stale.
                source_changed_since = _content_changed_since_output(project_dir, out_dir)
            # else: uncommitted output → leave None (freshness unknown)
        except (OSError, ValueError):
            source_changed_since = None
    return {
        "has_output": out_dir is not None,
        "output_path": output_path,
        "last_distribute_time": last_distribute_time,
        "source_changed_since": source_changed_since,
    }


@router.get("/brains/{name}/distribution")
async def get_distribution(name: str) -> dict:
    """Distribution state: the last output and its freshness."""

    def _work() -> Optional[dict]:
        project_dir = _resolve_brain_dir(name)   # containment-checked (Run 2 guard)
        if project_dir is None:
            return None
        return _distribution_state(project_dir)

    result = await executors.run_nav(_work)
    if result is None:
        raise HTTPException(status_code=404, detail=f"No such DDD brain: {name}")
    return result


@router.get("/brains/{name}/specs")
async def get_specs(name: str) -> dict:
    """The repo documents of one brain, by tier, from its survey.json (design
    2026-10-27-new-brain-initial-ddd §5.3). No text; ``available: false`` before the
    first survey."""

    def _work() -> Optional[dict]:
        project_dir = _resolve_brain_dir(name)   # containment-checked (Run 2 guard)
        if project_dir is None:
            return None
        from core.brain_bootstrap.survey import specs_view
        return specs_view(project_dir)

    result = await executors.run_nav(_work)
    if result is None:
        raise HTTPException(status_code=404, detail=f"No such DDD brain: {name}")
    return result


@router.get("/brains/{name}/specs/doc")
async def get_spec_doc(name: str, repo: str = "", path: str = "") -> dict:
    """One repo document's text. The path is confined again to the repo the brain
    owns now; survey.json is never trusted for where to read (§5.3, §8)."""

    def _work():
        project_dir = _resolve_brain_dir(name)
        if project_dir is None:
            return "no-brain"
        from core.brain_bootstrap.survey import read_spec
        return read_spec(project_dir, repo, path)

    result = await executors.run_nav(_work)
    if result == "no-brain":
        raise HTTPException(status_code=404, detail=f"No such DDD brain: {name}")
    if result is None:
        raise HTTPException(status_code=404, detail="No such document")
    return result


# ── The Brain page's search and its week (core/brain_find) ────────────────────


def _brain_name(brain: str) -> Optional[str]:
    """The Brain *brain* names, in its own spelling (``General``: the built-in one), or None
    when there is none. Contained: ``_resolve_brain_dir``."""
    from core.project_agent import GENERAL_BRAIN, is_general_name
    if is_general_name(brain):
        return GENERAL_BRAIN
    project_dir = _resolve_brain_dir(brain)
    return project_dir.name if project_dir is not None else None


@router.get("/brain/search")
async def search_brains(q: str = "", brain: Optional[str] = None) -> dict:
    """What Swarm knows about *q*: whole entries of every Brain, memory, the corrections and
    the Library, best first (``{"query", "items", "unread", "further"}``), found by the words
    of *q*. ``further``: whether ``/brain/search/further`` may do better. With *brain* only what
    that Brain holds; an unknown one is a 404. An empty *q* answers with nothing. Counted as
    ``brainhub_overlay`` in the recall metrics."""
    import time as _time
    from core import brain_find, brain_find_further

    def _work() -> Optional[dict]:
        name = _brain_name(brain) if brain is not None else None
        if brain is not None and name is None:
            return None
        found = brain_find.search(_workspace_root(), q, name)
        return found | {"further": bool(found["query"]) and not brain_find_further.settled(found["query"], found["items"])}

    t0 = _time.perf_counter()
    result = await executors.run_in("brain_search", _work)
    if result is None:
        raise HTTPException(status_code=404, detail=f"No such DDD brain: {brain}")
    if result["query"]:
        from core.recall_metrics import record_recall_metric
        record_recall_metric("brainhub_overlay", ("ddd",) if brain else ("ddd", "library", "context_files"),
                             (_time.perf_counter() - t0) * 1000.0, hit_count=len(result["items"]))
    return result


class FurtherSearch(BaseModel):
    q: str = ""
    brain: Optional[str] = None


@router.post("/brain/search/further")
async def search_brains_further(body: FurtherSearch, request: Request) -> dict:
    """The answer of ``/brain/search`` made better by a model, a few seconds later: ``{"query",
    "items", "unread", "best", "looked"}``, the first ``best`` items the ones that answer *q*,
    whatever language each is in. ``best`` 0: none does (``looked``), or the model could not be
    asked and the items are as ``/brain/search`` gives them. The same search, so it is not
    counted again. It changes nothing; a POST because it is paid for: a page of another site
    can send a GET here, and not this (middleware/origin_guard)."""
    from core import brain_find_further
    brain = body.brain
    name = await executors.run_nav(_brain_name, brain) if brain is not None else None
    if brain is not None and name is None:
        raise HTTPException(status_code=404, detail=f"No such DDD brain: {brain}")
    return await brain_find_further.further(_workspace_root(), body.q, name, request.is_disconnected)


@router.get("/brain/recent")
async def recent_in_brains(brain: Optional[str] = None) -> dict:
    """The decisions and the corrections of the last seven days (``{"decisions",
    "corrections"}``), newest first, at most 20 of each. With *brain*: that Brain's last
    decisions, whenever they were made, and what each of its documents got this week
    (``{"decisions", "week_by_doc"}``); an unknown one is a 404."""
    from core import brain_find

    def _work() -> Optional[dict]:
        if brain is None:
            return brain_find.recent(_workspace_root())
        name = _brain_name(brain)
        return brain_find.of_brain(_workspace_root(), name) if name is not None else None

    result = await executors.run_nav(_work)
    if result is None:
        raise HTTPException(status_code=404, detail=f"No such DDD brain: {brain}")
    return result


# ── Local repositories (design 2026-10-29-code-intel-auto D1) ─────────────────
# The user's own checkouts a Brain reads into its code graph. Declared with
# ``artifact_cli bind --local`` (an agent, or New Brain through it), owned at once;
# here they are listed, and the person removes or keeps them (Brain Hub, Needs You).
# The daemon never parses.


class LocalRootBody(BaseModel):
    path: str


def _local_roots_view(name: str, project_dir: Path) -> dict:
    """What the card lists: each root, who declared it, whether its graph is built.
    Read-only: no read path adds a root (design 2026-10-29-code-intel-auto D1)."""
    from core.code_intel import owned_graphs
    from core.code_intel.local_roots import entries
    built = {str(ref.repo_root): ref.db_path.exists() for ref in owned_graphs(project_dir)
             if ref.repo_root is not None}
    rows = []
    for e in entries(name):
        rows.append({"path": e["path"], "state": e.get("state"), "source": e.get("source"),
                     "addedAt": e.get("added_at"),
                     "graphBuilt": bool(built.get(e["path"]))})
    return {"localRoots": rows}


@router.get("/brains/{name}/local-roots")
async def get_local_roots(name: str) -> dict:
    """The local repositories this Brain reads (declared with ``bind --local``)."""

    def _work() -> dict:
        project_dir = _resolve_brain_dir(name)
        if project_dir is None:
            raise HTTPException(status_code=404, detail=f"No such DDD brain: {name}")
        return _local_roots_view(name, project_dir)

    return await executors.run_nav(_work)


@router.get("/starter-kind")
async def get_starter_kind(path: str) -> dict:
    """The role New Brain gives a local path it was handed (read-only: one hardened
    ``git rev-parse`` per directory looked at; design 2026-10-29-code-intel-auto D2).
    400 when the path does not exist; 403 off the desktop."""
    from core.code_intel.local_roots import LocalRootError, classify_starter, local_mode
    if not local_mode():
        # a Hive: no local root to offer, and no server path to probe
        raise HTTPException(status_code=403, detail="Local paths are classified on the desktop")

    def _work() -> dict:
        try:
            return classify_starter(path)
        except LocalRootError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from None

    return await executors.run_nav(_work)


def _local_root_write(request: Request, what: str) -> None:
    """The checks every local-root write makes: the person's (403 for an agent, a job or
    the system), a JSON body (a cross-site no-cors post is 415), and the desktop (403)."""
    from core import caller_identity
    from core.code_intel.local_roots import local_mode
    caller_identity.require_person(caller_identity.of_request(request), what)
    ctype = (request.headers.get("content-type") or "").split(";")[0].strip().lower()
    if ctype != "application/json":
        raise HTTPException(status_code=415, detail="a JSON request is required")
    if not local_mode():
        raise HTTPException(status_code=403, detail="Local repositories are managed on the desktop")


@router.post("/brains/{name}/local-roots/remove")
async def remove_local_root(name: str, body: LocalRootBody, request: Request) -> dict:
    """Stop reading a local repository into this Brain (its graph file is left; the
    removal is remembered). The person's, from the Brain Hub card or the Needs You card
    (``_local_root_write``); 403 off the desktop."""
    from core.code_intel.local_roots import LocalRootError, remove
    _local_root_write(request, "removing a Brain's local repository")

    def _work() -> dict:
        project_dir = _resolve_brain_dir(name)
        if project_dir is None:
            raise HTTPException(status_code=404, detail=f"No such DDD brain: {name}")
        try:
            removed = remove(name, body.path)
        except LocalRootError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from None
        if not removed:
            raise HTTPException(status_code=404, detail=f"{body.path} is not a local root of {name}")
        return _local_roots_view(name, project_dir)

    return await executors.run_nav(_work)


@router.get("/runner-agent")
async def get_runner_agent() -> dict:
    """The Runner Agent: the General Brain's Project Agent (Knowledge/Library), for
    tasks that belong to no project. ``projectAgent`` is null when it is not there."""
    from core.project_agent import general_brain_dir

    def _work() -> dict:
        return {"projectAgent": _agent_view(general_brain_dir(_workspace_root()))}

    return await executors.run_nav(_work)
