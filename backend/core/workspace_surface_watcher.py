"""Layer-2 filesystem watcher for Canvas live-surfacing (author-agnostic).

WHAT / WHY
----------
Layer-1 (streaming_orchestrator._build_file_write_events) surfaces the files a tool call
names. A file written by a program the command starts, by a background sub-agent between
turns or by a hook is named nowhere there. This watcher catches those writes at the
filesystem and routes them — via surface_injection, which has the attribution rule — into
the Canvas record of the chat that made them and onto its live SSE stream. Additive: the
Layer-1 per-tool emit is unchanged.

DESIGN (the pattern of the former code-intel file watcher)
----------------------------------------------------------
- watchfiles.awatch over SwarmWS with a LIGHTWEIGHT ``watch_filter`` (extension +
  path-segment only — NO git subprocess in the filter; that would be one
  check-ignore per event = a flood).
- On a debounced batch, who works on what is taken first, before anything is awaited (a turn
  may end while the batch is judged). Then ``file_events`` judges the batch
  ONCE, OFF-LOOP (executors.run_in('io')) — one check-ignore subprocess per owning tree and
  rule, not per file.
- Only ``content``/``knowledge`` verdicts are surfaced (matches the frontend
  Canvas gate: useReferencedFiles drops process/source from the rail,
  useCanvasAutoSurface pops only content/knowledge). ``source`` is a turn's change, not a
  product; ``process`` never surfaces.
- daemon/hive only (started from main.py, same gate as CodeIntelWatcher).

FAIL-SAFE: the watch loop is wrapped so a watcher error never crashes the daemon
(mirrors CodeIntelWatcher._watch_loop). A per-batch exception is logged and
skipped — surfacing is best-effort, never load-bearing.
"""

from __future__ import annotations

import asyncio
import logging
import os
from pathlib import Path

from core import executors, surface_injection
from core.canvas_noise import NOISE_SEGMENTS
from core.needs_human_review import VIDEO_EXTENSIONS

logger = logging.getLogger(__name__)

_DEBOUNCE_MS = 2000  # match CodeIntelWatcher; coalesces a burst of writes
_STEP_MS = 200
_MAX_BATCH = 50  # a larger batch is a checkout/bulk op or a render's frames — cap what we surface

# Extensions that can be user-facing deliverables (content/knowledge docs +
# common report/artifact formats). The batch verdict (needs_human_review) makes
# the FINAL call; this is just the cheap first-pass filter so we don't verdict
# every binary/cache write.
_WATCHED_EXTENSIONS = {
    ".md", ".txt", ".html", ".htm", ".json", ".csv", ".tsv",
    ".pdf", ".docx", ".ppt", ".pptx", ".xlsx", ".png", ".jpg", ".jpeg", ".svg",
    ".gif", ".webp", ".avif",
} | VIDEO_EXTENSIONS

# Path segments that never carry a surfaceable deliverable — skip in the cheap
# filter so their bulk writes never even reach the (more expensive) batch verdict.
# needs_human_review is the authority that ultimately drops noise; this is a
# performance pre-filter, deliberately a SUPERSET-safe subset (only skip what is
# unambiguously non-deliverable).
#
# The GENERIC half (vcs/build/cache dirs) is imported from canvas_noise so it stays
# byte-identical to the denylist Layer-1 applies to outside-tree paths — the
# run_4de279ca lesson: a hand-copied second denylist drifts from the real boundary.
# Only the SwarmWS-SPECIFIC machine dirs are listed here, since they mean nothing
# outside this workspace.
# ("Signals" is the archived history of the retired signal digest, under Archives/.)
_SWARMWS_SKIP_SEGMENTS = {
    "DailyActivity", "JobResults", "Signals", "EvalHistory",
    ".artifacts", "Services",
}
_SKIP_SEGMENTS = set(NOISE_SEGMENTS) | _SWARMWS_SKIP_SEGMENTS


def file_events(paths: list[str], root: Path) -> list[dict]:
    """The ``file_changed`` events of those *paths* (files of the workspace at *root*) a chat
    is shown, by the same verdict as Layer-1: ``needs_human_review``, or a product git ignores
    (``ProductRegistry.is_ignored_product``). ``product`` says whether the product rule keeps
    the file in the Canvas list. A file that is gone, or lies outside the workspace once its
    links are followed, gives none; nor does one git ignores whose name looks like a
    secret's. Blocking."""
    from core.needs_human_review import needs_human_review_batch
    from core.product_registry import ProductRegistry, _is_secretish_name

    real_root = Path(root).resolve()
    registry = ProductRegistry(root)
    events: list[dict] = []
    for raw_path, verdict in needs_human_review_batch(paths, swarmws_root=str(root)).items():
        kind = verdict.kind if verdict.review_worthy else (
            "content" if registry.is_ignored_product(raw_path) else "process")
        if kind not in ("content", "knowledge"):
            continue
        try:
            real = Path(raw_path).resolve()
            if not real.is_file() or (not verdict.review_worthy and (
                    _is_secretish_name(real.name) or _is_secretish_name(Path(raw_path).name))):
                continue
            # Separators normalized to '/' (fix4, run_bfbbe0fd): on Windows a WindowsPath str
            # has backslashes, but Layer-1 + the frontend path-key dedup Map use forward
            # slashes — a mismatch double-pops the same file.
            rel = str(real.relative_to(real_root)).replace("\\", "/")
        except ValueError:
            # Never an absolute string as `path`: it breaks the event contract and the
            # frontend's path-key dedup.
            logger.warning("file_events: %s is not under root %s — skipping", raw_path, root)
            continue
        except (OSError, RuntimeError):       # unreadable, or a link that loops
            continue
        events.append({"type": "file_changed", "path": rel, "absolutePath": str(real),
                       "kind": kind, "operation": "written"})
    facts = registry.lookup([e["absolutePath"] for e in events]) if events else {}
    return [{**e, "product": bool(facts[e["absolutePath"]]["product"])} for e in events]


def _not_listed_elsewhere(events: list[dict], whose: list) -> list:
    """*whose*, without the files another chat's record already holds as they are now. Opening
    a file on macOS reports it too, and after a restart no verdict on it is left: the chat
    that made it keeps it. Blocking."""
    from core import session_outputs
    out = []
    for event, owner in zip(events, whose):
        if owner.session != surface_injection.NOBODY:
            path = event["absolutePath"]
            try:
                if session_outputs.listed_elsewhere(owner.session, {path: os.path.getmtime(path)}):
                    owner = surface_injection.Owner()
            except OSError:
                owner = surface_injection.Owner()
        out.append(owner)
    return out


def _finished_first(paths: list[str], root: Path) -> list[str]:
    """*paths* with those the product rule may keep first, so a cap never drops the finished
    film for the frames written beside it. Blocking (paths are resolved; no git)."""
    from core.product_registry import ProductRegistry
    registry = ProductRegistry(root)
    return sorted(paths, key=lambda p: not registry.may_be_product(p))


class WorkspaceSurfaceWatcher:
    """Background watcher that surfaces author-agnostic writes to the Canvas."""

    def __init__(self, root: Path):
        self._root = Path(root)
        self._task: asyncio.Task | None = None
        self._running = False

    async def start(self) -> None:
        """Start watching. Idempotent."""
        if self._running:
            return
        self._running = True
        self._task = asyncio.create_task(self._watch_loop())
        logger.info("WorkspaceSurfaceWatcher started at %s", self._root)

    async def stop(self) -> None:
        """Stop watching. Idempotent."""
        self._running = False
        if self._task:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
            self._task = None
        logger.info("WorkspaceSurfaceWatcher stopped")

    def _filter(self, change, path: str) -> bool:
        """Lightweight per-event filter (NO subprocess). Extension + segment only."""
        p = Path(path)
        if any(part in _SKIP_SEGMENTS for part in p.parts):
            return False
        return p.suffix.lower() in _WATCHED_EXTENSIONS

    async def _watch_loop(self) -> None:
        try:
            import watchfiles
        except ImportError:
            logger.warning("watchfiles not installed — WorkspaceSurfaceWatcher disabled")
            self._running = False
            return

        try:
            async for changes in watchfiles.awatch(
                self._root,
                watch_filter=self._filter,
                debounce=_DEBOUNCE_MS,
                step=_STEP_MS,
            ):
                if not self._running:
                    break
                # changes: set of (Change, path). Surface only additions/mods
                # (a deletion is not a "written deliverable").
                paths = [
                    path for change, path in changes
                    if getattr(change, "name", "") != "deleted"
                ]
                if not paths:
                    continue
                if len(paths) > _MAX_BATCH:
                    logger.info(
                        "WorkspaceSurfaceWatcher: large batch (%d) — surfacing %d of it",
                        len(paths), _MAX_BATCH,
                    )
                try:
                    await self._handle_batch(paths)
                except Exception as exc:  # noqa: BLE001
                    # Best-effort: one bad batch never kills the loop.
                    logger.warning("WorkspaceSurfaceWatcher batch failed: %s", exc)
        except asyncio.CancelledError:
            pass
        except Exception as exc:  # noqa: BLE001
            logger.error("WorkspaceSurfaceWatcher loop error: %s", exc)
        finally:
            self._running = False

    async def _handle_batch(self, paths: list[str]) -> None:
        """Judge a batch (off-loop), register its products and give each file a chat is
        shown to the chat that made it (surface_injection's attribution rule)."""
        at = surface_injection.arrival()      # before the first await (module doc)
        if len(paths) > _MAX_BATCH:
            paths = (await executors.run_in("io", _finished_first, paths, self._root))[:_MAX_BATCH]

        # Shared PRODUCT registry write (Artifacts B′ Run 1), on the RAW batch: the registry
        # classifies raw paths itself, whatever the surface verdict says. Off-loop;
        # fail-safe so a registry error never breaks surface emission.
        try:
            from core.product_registry import ProductRegistry

            await executors.run_in(
                "io", lambda: ProductRegistry(self._root).register_batch(paths)
            )
        except Exception:  # noqa: BLE001 — registry write must never break the watcher
            logger.warning("WorkspaceSurfaceWatcher: product registry write failed", exc_info=True)

        events = await executors.run_in("io", file_events, paths, self._root)
        if not events:
            return
        whose = await executors.run_in(
            "io", surface_injection.owners, [e["absolutePath"] for e in events], at,
            str(self._root.resolve()))
        whose = await executors.run_in("io", _not_listed_elsewhere, events, whose)
        for event, owner in zip(events, whose):
            if owner.session != surface_injection.NOBODY:
                surface_injection.deliver(owner.session, event)
