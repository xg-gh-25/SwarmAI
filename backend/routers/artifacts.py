"""FastAPI router for the Artifacts API.

Public endpoints:

- ``GET  /artifacts/products``        — the product registry's deliverables
- ``PUT  /artifacts/products/star``   — star / unstar a product
- ``GET  /artifacts/thumb``           — a product's picture (``core/artifact_thumbs``)
- ``GET  /artifacts/look``            — a picture a page was looked at with (``core/first_look``)
"""

import asyncio
import logging
import os
from pathlib import Path
from typing import Optional

from core import artifact_thumbs, executors, first_look
from fastapi import APIRouter, Header, HTTPException, Query, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from core.swarm_workspace_manager import swarm_workspace_manager
from database import db
from routers.workspace_api import _resolve_file_path

logger = logging.getLogger(__name__)

router = APIRouter(tags=["artifacts"])


# ─────────────────────────────────────────────────────────────────────────────
# Helpers
# ─────────────────────────────────────────────────────────────────────────────

async def _get_workspace_path() -> str:
    """Resolve the active workspace path from the database config.

    Uses the same singleton workspace config pattern as
    ``workspace_api._get_workspace_path``.

    Returns:
        Expanded absolute path to the workspace root.

    Raises:
        HTTPException: 404 if no workspace config exists.
    """
    config = await db.workspace_config.get_config()
    if config is None:
        raise HTTPException(status_code=404, detail="Workspace not configured")
    return swarm_workspace_manager.expand_path(config["file_path"])


# ─────────────────────────────────────────────────────────────────────────────
# Products — the shared workspace-level PRODUCT registry projection (Artifacts B′ Run 2)
# ─────────────────────────────────────────────────────────────────────────────
#
# The Artifacts overlay reads this, so a gitignored deck (which a git-log projection
# structurally cannot see) surfaces too. The store is written by the workspace
# file-watcher (Run 1); this is the read/projection half.


class ProductResponse(BaseModel):
    """One product row projected from products.json (camelCase for the frontend)."""

    path: str
    role: str            # Deliverables | Knowledge | Pipeline | Activity (never Other — dropped at write)
    kind: str
    gitignored: bool
    firstProduced: str
    lastTouched: str
    displayLabel: str    # Run-3 AC8: human label — task name for Pipeline rows, basename otherwise
    starred: bool        # run_2b7230be: user favorite (persisted in products.json)
    title: str | None = None   # what the document calls itself (product_registry.product_title); None: only its name


# ── loading-B: day-one backfill runs in the BACKGROUND, never on the read path ──
# The read (`get_products`) returns stored products IMMEDIATELY so the overlay's
# first paint never blocks on the 30-day git-log. On first-ever open we SCHEDULE the
# backfill as a fire-and-forget task. Two guards, both required:
#   • `_backfill_tasks` — a module-level STRONG-REF set holding the Task object.
#     `asyncio.create_task` only weak-refs its task, so without this the task can be
#     GC'd mid-run before the backfill finishes (CPython footgun — Gate-1). A
#     done-callback discards it (on success OR failure) so the set never grows.
#   • `_backfill_inflight` — workspace paths with a backfill currently scheduled, so N
#     concurrent first-reads (before has_backfilled() flips at the END of backfill) do
#     NOT each spawn a task. check-and-add is atomic on the single event loop (no await
#     between). Cleared in the same done-callback (even on crash) so a failed backfill
#     never wedges the key forever.
_backfill_tasks: set = set()
_backfill_inflight: set = set()


def _schedule_backfill(workspace_path: str) -> None:
    """Fire-and-forget the day-one backfill for `workspace_path` (at most one in
    flight per workspace). No-op if one is already scheduled. Safe to call on every
    read — the has_backfilled() gate upstream + this in-flight gate bound it."""
    from core.product_registry import ProductRegistry

    if workspace_path in _backfill_inflight:
        return
    _backfill_inflight.add(workspace_path)  # atomic w.r.t. the loop (no await before)

    async def _run() -> None:
        try:
            await executors.run_in(
                "io", lambda: ProductRegistry(workspace_path).backfill_from_gitlog(days=30)
            )
        except Exception:  # noqa: BLE001 — a bg backfill failure must never crash the loop
            logger.exception("products: background backfill failed for %s", workspace_path)

    task = asyncio.create_task(_run())
    _backfill_tasks.add(task)  # STRONG ref — else the loop may GC the task mid-run

    def _done(t: asyncio.Task) -> None:
        _backfill_tasks.discard(t)
        _backfill_inflight.discard(workspace_path)  # clear on success OR failure

    task.add_done_callback(_done)


def _display_label(product, workspace_path: str, cache: dict) -> str:
    """Run-3 AC8: a product row's human label (ProductRegistry.display_label)."""
    from core.product_registry import display_label
    return display_label(product, workspace_path, cache)


@router.get("/artifacts/products", response_model=list[ProductResponse])
async def get_products(
    workspace_id: str = Query(..., description="Workspace identifier (resolved via DB)"),
) -> list[ProductResponse]:
    """Return the workspace product registry, role-typed (Artifacts B′ Run 2, AC1).

    Projects ``ProductRegistry.list_products()`` — the role-classified user products
    (decks/reports/images/DDD docs) both the overlay and (future) rail read from. On
    first read of an EMPTY store, backfills from the last 30d of git-log so the overlay
    is not empty day-one (AC7). FAIL-SAFE: any error → [] (never 500) — an empty
    Artifacts list is a benign degrade; a 500 breaks the overlay.
    """
    from core.product_registry import ProductRegistry, product_title

    try:
        workspace_path = await _get_workspace_path()
    except HTTPException:
        raise
    except Exception:  # noqa: BLE001 — fail-safe: unresolved workspace → empty, not 500
        logger.exception("products: workspace resolution failed")
        return []

    def _load() -> tuple[list, dict, bool]:
        # loading-B: the READ never backfills — it returns stored products immediately
        # so the overlay's first paint is instant (never blocks on the 30-day git-log).
        # Returns (products, needs_backfill) so the async caller can SCHEDULE a
        # background backfill without blocking this read.
        reg = ProductRegistry(workspace_path)
        found = reg.list_products()
        titles = {p.path: product_title(p.role, os.path.join(workspace_path, p.path)) for p in found}
        return found, titles, (not reg.has_backfilled())

    try:
        products, titles, needs_backfill = await executors.run_in("io", _load)
    except Exception:  # noqa: BLE001 — fail-safe: never surface a 500 to the overlay
        logger.exception("products: registry read failed")
        return []

    # Day-one backfill (AC3): schedule OFF the read path so the response is immediate.
    # has_backfilled()==False → fire-and-forget one background backfill (in-flight-guarded).
    if needs_backfill:
        _schedule_backfill(workspace_path)

    label_cache: dict[str, str] = {}
    return [
        ProductResponse(
            path=p.path,
            role=getattr(p.role, "value", p.role),  # enum-safe: .value not 'Role.X' (Gate-2 F5)
            kind=p.kind,
            gitignored=bool(p.gitignored),
            firstProduced=p.first_produced,
            lastTouched=p.last_touched,
            displayLabel=_display_label(p, workspace_path, label_cache),
            starred=bool(getattr(p, "starred", False)),
            title=titles.get(p.path),
        )
        for p in products
    ]


class StarRequest(BaseModel):
    """Body for PUT /artifacts/products/star — toggle a product's favorite flag."""

    path: str
    starred: bool


@router.get("/artifacts/session")
async def get_output_session(
    key: str = Query(..., min_length=3, max_length=300,
                     description="The output's file or folder name, or its Swarm Out run id"),
) -> dict:
    """The chat session that made an output, as ``{"session_id": id | null}``.

    The product registry records files, not who wrote them (many are written by a script a
    session ran). The session that made an output names it over and over, so it is the one
    whose messages name it most; ``core.session_recall.session_naming`` holds the rule.
    """
    from core.session_recall import session_naming
    from database import db

    return {"session_id": await executors.run_in("io", lambda: session_naming(db.db_path, key))}


@router.put("/artifacts/products/star")
async def set_product_starred(
    body: StarRequest,
    workspace_id: str = Query(..., description="Workspace identifier (resolved via DB)"),
) -> dict:
    """run_2b7230be: toggle the `starred` favorite flag on an EXISTING product.

    Confined-by-construction: reuses the SAME single DB-resolved workspace as
    get_products, and delegates to ProductRegistry.set_starred, which flips ONLY the
    boolean on a row matched by EXACT path equality (no filesystem resolution, no
    create). An unknown/traversal path matches nothing → 404, never appends a row.
    """
    from core.product_registry import ProductRegistry

    try:
        workspace_path = await _get_workspace_path()
    except HTTPException:
        raise

    def _toggle() -> bool:
        return ProductRegistry(workspace_path).set_starred(body.path, body.starred)

    matched = await executors.run_in("io", _toggle)
    if not matched:
        raise HTTPException(status_code=404, detail="product not found")
    return {"path": body.path, "starred": body.starred}


def _product_file(workspace: Path, path: str) -> Optional[Path]:
    """The real file of the product stored as exactly *path*, a workspace-relative path; None
    for anything else, and when the file is gone or leaves the workspace through a symlink."""
    from core.product_registry import ProductRegistry

    if os.path.isabs(path) or path.startswith("~") or not ProductRegistry(workspace).holds(path):
        return None
    try:
        target, is_external = _resolve_file_path(path, workspace)
        return target if not is_external and target.is_file() else None
    except (HTTPException, OSError, RuntimeError, ValueError):
        return None


def _etag_matches(header: Optional[str], etag: str) -> bool:
    tags = [t.strip().removeprefix("W/") for t in (header or "").split(",")]
    return etag in tags or "*" in tags


@router.get("/artifacts/thumb", response_class=Response, responses={
    200: {"content": {"image/webp": {}}, "description": "At most 640x400, 16:10"},
    202: {"description": "Being made: ask again"},
    304: {"description": "The picture the ETag names"},
    404: {"description": "Not a product, or `no_picture`: this file has none"},
})
async def get_product_picture(
    path: str = Query(..., max_length=4096, description="A product's workspace-relative path"),
    if_none_match: Optional[str] = Header(default=None),
) -> Response:
    """The picture of one product, for its card on the Outputs page."""
    workspace = Path(await _get_workspace_path())
    look = await artifact_thumbs.picture(workspace, path,
                                         lambda: _product_file(workspace, path))
    fresh = {"Cache-Control": "no-store"}
    if look.state == artifact_thumbs.MAKING:
        return Response(status_code=202, headers=fresh)
    if look.state != artifact_thumbs.READY:
        unknown = look.state == artifact_thumbs.UNKNOWN
        return JSONResponse({"detail": "product not found" if unknown else "no_picture"},
                            status_code=404, headers=fresh)
    headers = {"ETag": look.etag, "Cache-Control": "private"}
    if _etag_matches(if_none_match, look.etag):
        return Response(status_code=304, headers=headers)
    return Response(look.data, media_type="image/webp",
                    headers={**headers, "X-Content-Type-Options": "nosniff"})


@router.get("/artifacts/look", response_class=Response, responses={
    200: {"content": {"image/webp": {}}, "description": "The page as it was drawn for the look"},
    404: {"description": "No such picture, or it is no longer kept"},
})
async def get_look_picture(
    key: str = Query(..., max_length=64, description="The look, as a `turn_look` page names it"),
    name: str = Query(..., max_length=32, description="One of its pictures"),
) -> Response:
    """One kept picture of a page that was looked at, to read a finding beside it."""
    def read() -> "tuple[bytes, str] | None":
        found = first_look.picture_file(key, name)
        try:
            return (found.read_bytes(), found.suffix[1:]) if found else None
        except OSError:                 # swept since
            return None
    got = await executors.run_nav(read)
    if got is None:
        return JSONResponse({"detail": "no_picture"}, status_code=404, headers={"Cache-Control": "no-store"})
    return Response(got[0], media_type=f"image/{got[1]}",
                    headers={"Cache-Control": "private, max-age=86400", "X-Content-Type-Options": "nosniff"})
