"""Library API — the agent's bookshelf (Native store + Mount points).

Run 5 (overlay-first) scope: read-only endpoints that back the Library overlay's
Browse + Recent views over the EXISTING Native store (`Knowledge/`). Mounts are
introduced by later cycles; `GET /mounts` returns an empty list until then.

Design: Knowledge/Designs/2026-08-02-library-mount-points-design.md
- Library is an INDEX, not a warehouse. Native = `Knowledge/` (already in recall).
- All counts/sizes are LIVE filesystem reads — never baked (R30). A 0-file
  category returns 0, proving the read is live, not fabricated.

Endpoints (Run 5):
    GET /api/library/native  — Knowledge/ top-level categories + live file counts
    GET /api/library/recent  — what changed in Knowledge/ this week, and who wrote it
    GET /api/library/mounts  — registered mount points (empty until the mount runs)
"""

from __future__ import annotations

import asyncio
from core import executors
import json
import logging
import os
import time
from pathlib import Path
from typing import Optional

from fastapi import APIRouter, Body, HTTPException, Query, Request

from core.initialization_manager import initialization_manager

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/library", tags=["library"])

# Directories under Knowledge/ that are system/flow-log noise, not browsable
# user knowledge (mirrors knowledge_store._SKIP_DIRS intent). Kept local so this
# read-only view never depends on the indexer's internals.
_SKIP_CATEGORIES = {"__pycache__", ".git", ".DS_Store"}
_RECENT_WINDOW_SECONDS = 7 * 24 * 3600


def _knowledge_dir() -> Path:
    ws_path = initialization_manager.get_cached_workspace_path()
    if not ws_path:
        raise HTTPException(status_code=503, detail="Workspace not initialized")
    kdir = Path(ws_path) / "Knowledge"
    if not kdir.is_dir():
        raise HTTPException(status_code=404, detail="Knowledge/ directory not found")
    return kdir


@router.get("/native")
async def native_categories() -> dict:
    """Live category list for the Native store (`Knowledge/`).

    One entry per top-level subdirectory: {name, file_count, total_bytes}.
    Counts are computed live (rglob) so a category with 0 files reports 0 —
    never a baked number (R30). Files at Knowledge/ root are grouped under a
    synthetic "(root)" category.
    """
    kdir = _knowledge_dir()

    # iterdir + per-subdir rglob over the whole Knowledge/ tree — one worker thread
    # for the WHOLE walk (run_b2d3ece0), never per-item to_thread inside the loop.
    def _scan() -> list[dict]:
        categories: list[dict] = []
        root_files = [p for p in kdir.iterdir() if p.is_file() and not p.name.startswith(".")]
        if root_files:
            categories.append({
                "name": "(root)",
                "file_count": len(root_files),
                "total_bytes": sum(_safe_size(p) for p in root_files),
            })
        for sub in sorted(kdir.iterdir()):
            if not sub.is_dir() or sub.name in _SKIP_CATEGORIES:
                continue
            files = [p for p in sub.rglob("*") if p.is_file() and not p.name.startswith(".")]
            categories.append({
                "name": sub.name,
                "file_count": len(files),
                "total_bytes": sum(_safe_size(p) for p in files),
            })
        return categories

    categories = await executors.run_nav(_scan)
    return {
        "source": "native",
        "root": "Knowledge/",
        "category_count": len(categories),
        "categories": categories,
    }


@router.get("/recent")
async def recent_feed(days: int = Query(default=7, ge=1, le=30)) -> dict:
    """What changed in `Knowledge/` in the last N days (default 7), and who wrote it.

    Each item: {path, category, mtime, size, source, cdf_units}; `source` is `cdf`
    (CDF's write journal has a done unit write to the path in the window), `job`
    (JobResults / DailyActivity / Archives) or `chat`. Lock sidecars, machine twins,
    sqlite files and the mounts' own index dir are not content and are left out (see
    core.library_recent). `this_week` / `last_week` / `by_source` are counted before
    the item cap. Newest first.
    """
    from core.library_recent import scan_recent
    kdir = _knowledge_dir()
    # the whole walk + the read-only journal query in one worker thread (run_b2d3ece0)
    return await executors.run_nav(scan_recent, kdir, days)


@router.get("/mounts")
async def list_mounts(scope: Optional[str] = Query(default=None)) -> dict:
    """Registered mount points + live health (real registry read).

    Default (scope=None) lists ALL mounts — the overlay shows the whole shelf
    (GLOBAL + any per-project mounts) regardless of active project. Pass an
    explicit scope to filter.

    OFF-LOOP (run_a1f4c2d8): a synchronous sqlite3 session — connect, ensure_table (a
    DDL write), the SELECT, close — ran directly in this ``async def`` body, so every
    mount listing blocked the event loop for the whole DB round-trip. That is a
    DISTINCT blocking class from one-shot FS I/O (a session lifecycle, not a single
    call), which is why test_router_async_blocking.py named it as a known gap instead of
    denylisting ``sqlite3.connect`` while it was still unfixed. The whole session now
    lives in the sync ``_read`` helper, dispatched via asyncio.to_thread."""
    def _read() -> dict:
        import sqlite3
        from jobs.paths import DB_PATH
        from core.library_mounts import LibraryMounts
        if not DB_PATH.exists():
            return {"count": 0, "mounts": [], "registry_ready": False}
        conn = sqlite3.connect(str(DB_PATH))
        conn.row_factory = sqlite3.Row
        try:
            store = LibraryMounts(conn)
            store.ensure_table()
            rows = store.list_mounts(scope=scope)
            mounts = [
                {
                    "id": r["id"], "path": r["path"], "kind": r["kind"],
                    "health": r["health"], "enabled": bool(r["enabled"]),
                    "last_synced": r["last_synced"],
                }
                for r in rows
            ]
            return {"count": len(mounts), "mounts": mounts, "registry_ready": True}
        finally:
            conn.close()

    try:
        return await executors.run_nav(_read)
    except Exception as exc:  # noqa: BLE001 — overlay tolerates an empty list
        logger.warning("library mounts list failed: %s", exc)
        return {"count": 0, "mounts": [], "registry_ready": False}


@router.post("/mounts")
async def register_mount(path: str = Query(...), scope: str = Query(default="GLOBAL")) -> dict:
    """Register an external directory as a mount AND index it by kind.

    The +Add Folder button lands here. Judges the kind (a repo marker → code, else
    docs), registers it in library_mounts, then starts its index in a child process —
    recall-reachable once it lands, no chat/LLM (B1, run_3f837bdd); the response says
    ``indexing`` and the mount's last_synced follows:
      - code → index_code_mount (per-mount code_intel graph, plus the repository's
        markdown / plain-text documentation chunked into the shared Knowledge FTS5)
      - docs → index_docs_mount (the dir's text, pptx/docx/pdf included, chunked into
        the shared Knowledge FTS5)
    Never copies the directory's bytes into the registry (the FTS5 chunks ARE the
    searchable index, mirroring how Knowledge/ itself is indexed). 400 if not a dir.

    OFF-LOOP (run_a1f4c2d8): this was the heaviest loop-blocker in the file — a
    judge_mount_kind rglob walk, a synchronous sqlite3 session, AND index_code_mount
    (a whole tree-sitter code-graph build) all ran in the async body, so mounting a
    real source tree froze every other request and every chat tab's SSE stream for the
    duration of the index. All three now run in the sync ``_work`` helper on the
    ``nav_action`` pool (executors.run_nav_action), not on a 'nav' thread the overlay
    reads wait on.

    The two REJECTION guards stay in the async body on purpose: they must fail fast,
    BEFORE any work is dispatched, and both are cheap (one is_dir() stat, one
    resolve()). Doing the security check inside the worker would mean the thread hop
    happens before we know the path is even allowed.
    """
    src = Path(path).expanduser()
    if not src.is_dir():
        raise HTTPException(status_code=400, detail=f"{path} is not a directory (a single file goes to the Inbox; only directories are mounted)")
    from core.library_mounts import is_protected_system_path
    # SECURITY (Gate-2 #1): same guard as the Inbox endpoint — a caller-supplied
    # path under a protected system root (/etc, ~/.ssh-adjacent, /var, ...) must
    # NOT be indexed into a searchable graph (host-content exfiltration).
    if is_protected_system_path(str(src)):
        raise HTTPException(status_code=400, detail=f"{path} is under a protected system path — system directories cannot be mounted (exfiltration guard).")

    def _work() -> dict:
        import sqlite3
        from jobs.paths import DB_PATH
        from core.library_mounts import (
            LibraryMounts, judge_mount_kind,
        )
        kind = judge_mount_kind(str(src))
        conn = sqlite3.connect(str(DB_PATH))
        conn.row_factory = sqlite3.Row
        try:
            store = LibraryMounts(conn)
            store.ensure_table()
            mid = store.add_mount(scope=scope, path=str(src), kind=kind)
            # Indexed in a child process: the daemon never parses a repo (design
            # 2026-10-29-code-intel-unification §0.2), nor a mounted document, which
            # is untrusted (pptx / docx / pdf go through their parsers): a parse that
            # hangs or crashes must not take a daemon thread with it, and the child
            # has a per-document time limit. The mount's last_synced is stamped by the
            # child once its index holds something.
            from core.code_intel.build import spawn_child
            spawn_child(["-m", "core.library_mounts", f"index-{kind}", mid])
            return {"id": mid, "kind": kind, "status": "indexing", "symbols": 0, "chunks": 0}
        finally:
            conn.close()

    try:
        # registering and the kind judge's walk are an action, not a read: never on a
        # 'nav' thread every overlay read waits on
        return await executors.run_nav_action(_work)
    except HTTPException:
        raise
    except Exception as exc:  # noqa: BLE001
        logger.warning("register_mount failed: %s", exc)
        raise HTTPException(status_code=500, detail="mount failed")


def _normalize_hit_source(domain: str, source: str) -> str:
    """Make a search hit's `source` resolvable by /workspace/file/resolve.

    ONLY library-domain hits need fixing: their `source` comes from
    knowledge_store.source_file, which is Knowledge-relative WITHOUT the
    `Knowledge/` prefix (e.g. ``Notes/x.md``). resolve()'s Stage-1 direct lookup
    misses (real file is at ``Knowledge/Notes/x.md``) and its Stage-3/4 bare-name
    walk is skipped for slashed paths → 404. Prefixing `Knowledge/` makes the
    direct lookup hit. (Bug: Browse search-hit click showed "File not found".)

    Domain-scoped + guarded so it NEVER touches the other domains' sources:
    - codeintel hits carry `file_path` (project-relative → resolve Stage-2
      ``Projects/{name}/{path}``) — must NOT be prefixed.
    - mount hits carry `mount_path` (absolute → resolve Stage-0) — must NOT be prefixed.
    - docs-MOUNT library hits carry a synthetic ``mount:<id>/<rel>`` key (a virtual
      recall key, NOT a Knowledge/-relative path) — prefixing it would yield a bogus
      ``Knowledge/mount:<id>/…`` that resolves to nothing (run_3f837bdd Gate-2). Leave
      it untouched; a mount hit is resolved to its live source via mount_path
      separately.
    - a project's repo-document hits carry ``bind:<project>/<repo>/<rel>`` (indexed
      in place, brain_bootstrap.doc_index) — also virtual, also left untouched.
    So: only prefix a plain Knowledge/-relative library key — non-empty, NOT already
    Knowledge/-prefixed, NOT absolute, and NOT a mount: / bind: virtual key.
    """
    if (
        domain == "library"
        and source
        and not source.startswith("Knowledge/")
        and not source.startswith(("mount:", "bind:"))
        and not os.path.isabs(source)
    ):
        return f"Knowledge/{source}"
    return source


def _text_mount_paths() -> dict:
    """{mount_id: absolute source dir} for every mount whose files are chunked into
    the Knowledge FTS5 (a docs mount's text, a code mount's documentation) — used to
    resolve a 'mount:<id>/<rel>' recall key back to its LIVE source file. Best-effort: a
    registry-open failure yields {} (mount hits then fall back to the raw key,
    never a crash)."""
    try:
        import sqlite3
        from jobs.paths import DB_PATH
        from core.library_mounts import LibraryMounts
        if not DB_PATH.exists():
            return {}
        conn = sqlite3.connect(str(DB_PATH))
        conn.row_factory = sqlite3.Row
        try:
            store = LibraryMounts(conn)
            store.ensure_table()
            return {r["id"]: r["path"] for r in store.list_mounts()
                    if r["kind"] in ("docs", "code")}
        finally:
            conn.close()
    except Exception:  # noqa: BLE001
        logger.debug("_text_mount_paths: suppressed exception on a fail-safe path", exc_info=True)
        return {}


def _resolve_mount_source(raw_source: str, mount_paths: dict) -> tuple:
    """Resolve a 'mount:<id>/<rel>' recall key to (absolute_source_path, mount_id).
    Returns (raw_source, None) for a non-mount key. The absolute path lets the
    frontend's swarm:open-file → /workspace/file/resolve (Stage-0 absolute) open the
    LIVE external file the chunk came from."""
    if not raw_source.startswith("mount:"):
        return raw_source, None
    rest = raw_source[len("mount:"):]
    mid, sep, rel = rest.partition("/")
    if not sep or mid not in mount_paths:
        return raw_source, mid or None
    from pathlib import Path as _P
    return str(_P(mount_paths[mid]).expanduser() / rel), mid


@router.get("/search")
async def library_search(q: str = Query(...), scope: str = Query(default="GLOBAL")) -> dict:
    """Search the library the SAME way recall does (the Guide tab's promise made
    real): recall_all over the library (Native Knowledge/ + mounted files: a docs
    mount's text, a code mount's documentation) +
    codeintel (project graph + code mounts) domains. Empty q → empty hits."""
    if not q.strip():
        return {"query": q, "hits": []}
    try:
        from core.recall_multi import recall_library_hits, LIBRARY_DOMAINS
        _t0 = time.perf_counter()
        # recall_library_hits is a SYNCHRONOUS, CPU/IO-heavy walk (BM25 tokenize +
        # file reads across Knowledge/ + code mounts). Left inline it BLOCKED the
        # event loop for the whole search — measured 7–13× /health stall while a
        # search was in flight. Every OTHER handler in this router already offloads
        # its sync work via asyncio.to_thread (list_mounts/register_mount/health/
        # categories/items); this was the one leg the offload sweep missed, so the
        # "routers/ is STRICT no-blocking" guarantee was only half-true. Offload it.
        result = await executors.run_nav(recall_library_hits, q, scope)
        _latency_ms = (time.perf_counter() - _t0) * 1000.0
        mount_paths = _text_mount_paths()  # {mount_id: abs source dir} for key resolution
        hits: list[dict] = []
        for domain in LIBRARY_DOMAINS:
            for h in (result.buckets.get(domain) or []):
                raw_source = h.get("source") or h.get("file_path") or h.get("mount_path") or ""
                # A mount's chunk carries a synthetic 'mount:<id>/<rel>' key. Resolve
                # it to the LIVE source file (mount dir + rel) so clicking the hit opens
                # the real file, not a non-existent virtual path (run_3f837bdd Gate-2).
                resolved, mid = _resolve_mount_source(raw_source, mount_paths)
                # Normalize the COMPOSED source (post-fallback) ONCE so the frontend's
                # swarm:open-file → /workspace/file/resolve can locate the file, and so
                # the title fallback shows the SAME spelling as the source column
                # (Gate-2 api-contract: a heading-less hit must not show title
                # "Notes/x.md" beside source "Knowledge/Notes/x.md", run_b4120a78).
                norm_source = resolved if mid else _normalize_hit_source(domain, raw_source)
                hits.append({
                    "domain": domain,
                    "title": h.get("heading") or h.get("name") or norm_source or "",
                    "source": norm_source,
                    "content": (h.get("content") or "")[:400],
                    "mount_id": h.get("mount_id") or mid,
                })
        # Recall metrics (run_40091f5c): one sample for this overlay search.
        # Fire-and-forget — never breaks the search.
        try:
            from core.recall_metrics import record_recall_metric
            record_recall_metric("library_overlay", LIBRARY_DOMAINS, _latency_ms,
                                  hit_count=len(hits))
        except Exception:  # noqa: BLE001
            logger.debug("library_search: suppressed exception on a fail-safe path", exc_info=True)
            pass
        return {"query": q, "scope": scope, "count": len(hits), "hits": hits}
    except Exception as exc:  # noqa: BLE001 — search must degrade to empty, never 500 the overlay
        logger.warning("library search failed: %s", exc)
        return {"query": q, "hits": [], "error": "search unavailable"}


@router.post("/inbox")
async def drop_to_inbox(source_path: str = Query(...)) -> dict:
    """Submit one existing external file to S6; directories are rejected."""
    from core.library_inbox import copy_to_inbox
    try:
        receipts = copy_to_inbox(_knowledge_dir(), Path(source_path))
    except (ValueError, FileNotFoundError, UnicodeDecodeError) as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return {"status": "queued" if receipts else "no_unit", "units": len(receipts)}


from core.library_health import REPORT_FILENAME as _HEALTH_REPORT  # single source of the report filename


@router.get("/health")
async def library_health() -> dict:
    """Library health report — cleanup candidates for the Native store, and what the
    weekly `library-health` job archived by itself (`auto_archived`).

    Serves the job's cached report (`Knowledge/.library-health.json`). If the report
    is missing (job hasn't run yet), scan LIVE on demand so a reader is never blank.
    Read-only (actions run via POST /health/action on an explicit call)."""
    kdir = _knowledge_dir()
    report_path = kdir / _HEALTH_REPORT

    # Cached-report read OR (on miss) a live Knowledge/ scan — both blocking; run the
    # whole decision in one worker thread (run_b2d3ece0).
    def _load_health() -> dict:
        if report_path.is_file():
            try:
                return json.loads(report_path.read_text(encoding="utf-8"))
            except (OSError, ValueError) as exc:
                logger.warning("library health report unreadable (%s) — rescanning live", exc)
        # No cached report (or corrupt) → live scan so the section always has data.
        from core.library_health import scan_library_health
        return scan_library_health(kdir)

    return await executors.run_nav(_load_health)


@router.post("/health/action")
async def library_health_action(
    http: Request,
    kind: str = Body(..., embed=True),
    paths: list[str] = Body(..., embed=True),
    confirm: bool = Body(default=False, embed=True),
) -> dict:
    """Execute a cleanup action from the health report.

    - archive_old_logs → MOVE files to Archives/ (reversible; one-click).
    - delete_empty → DELETE files, ONLY when confirm=True (destructive → the
      caller must send confirm after a user OK). Without confirm →
      {status: 'confirm_required'} and nothing is touched.

    Every path is re-validated to live under Knowledge/ (traversal guard) and to
    still exist (a stale report skips already-moved files). After applying, the
    report is refreshed so the overlay reflects the new state immediately (keeping
    the job's `auto_archived` record)."""
    from core.library_health import apply_action, scan_library_health, write_report_atomic
    valid_kinds = {"archive_old_logs", "delete_empty"}
    if kind not in valid_kinds:
        raise HTTPException(status_code=400, detail=f"unknown action kind: {kind}")
    kdir = _knowledge_dir()
    from core import caller_identity
    actor = caller_identity.journal_actor(caller_identity.of_request(http))

    # the moves / deletes and the rescan touch many files: one worker thread on the
    # action pool, never the event loop (run_a1f4c2d8)
    def _act() -> dict:
        result = apply_action(kdir, kind, paths, confirm=confirm, actor=actor)  # type: ignore[arg-type]
        # Refresh the cached report so the next GET (and other open overlays) are
        # current. Atomic (same helper as the job) — a concurrent GET never sees a torn file.
        if result.get("status") in ("success", "partial"):
            try:
                fresh = scan_library_health(kdir)
                try:
                    prev = json.loads((kdir / _HEALTH_REPORT).read_text(encoding="utf-8"))
                    if isinstance(prev, dict) and "auto_archived" in prev:
                        fresh["auto_archived"] = prev["auto_archived"]
                except (OSError, ValueError):
                    pass
                write_report_atomic(kdir, fresh)
                result["report"] = fresh
            except OSError as exc:
                logger.warning("library health report refresh failed: %s", exc)
        return result

    return await executors.run_nav_action(_act)


def _safe_size(p: Path) -> int:
    try:
        return p.stat().st_size
    except OSError:
        return 0
