"""The acceptance screenshots a Hive run brought back are cleared 7 days after their change was
accepted (design docs/design/2026-10-26-artifacts-one-rule.md §2d).

Which files they are is asked in one place, ``hive_files.acceptance_pictures``.

**The note** (``NOTE`` in the run's folder ``<Brain>/deliverables/hive/<day>-<dispatch>/``)
keeps that answer with the files: ``{"run", "title", "pictures": {<path in the folder>: <sha256
as returned>}}``. The run's record is removed 30 days after its last activity, its files stay.
Written while there is a record: when files are placed, and for the folders without one.

**The cleanup** (``sweep``, after a run's files are placed; no timer). A picture the note lists
is deleted when the run's change was accepted more than ``KEEP_DAYS`` ago
(``swarm_out_settle.accepted_at``), its bytes are the ones returned, the person neither
starred it nor commented on it, and no text in the folder names it (``_named``). What was cleared is kept in the run's settle record, not in the note: a folder brought
back from a backup brings its old note along, and its pictures must then stay.

Two limits: ``BUDGET_S`` (a placement waits for the pass; the rest is done at the next one, in
another order, so a folder whose pictures stay never holds up the others) and ``MAX_TEXT`` (a
returned log of hundreds of MB is not read into memory).

- ``read_note(folder)`` — the note of a run's folder, or None
- ``keep_notes(run)``   — write the notes of *run*'s folders and of those that have none
- ``sweep(run)``        — ``keep_notes``, then the cleanup; how many pictures and bytes
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import random
import re
import stat
import time
from contextlib import contextmanager
from pathlib import Path
from typing import BinaryIO, Iterable, Iterator, Optional
from urllib.parse import unquote

logger = logging.getLogger(__name__)

#: hidden, so no list of files shows it; ``hive_files`` never places a returned file on it
NOTE = ".acceptance.json"
KEEP_DAYS = 7
BUDGET_S = 5.0
MAX_TEXT = 32 * 1024 * 1024
#: what may show a picture without writing its whole name (a script puts it together)
PAGES = (".html", ".htm", ".xhtml", ".svg", ".mdx", ".ipynb")

_FOLDER = re.compile(r"(?:\d{4}-\d{2}-\d{2}|undated)-(so_[0-9a-f]{12})")


def _ext(path: str) -> str:
    return os.path.splitext(path)[1].lower()


def _run_of(folder: Path) -> str:
    return _FOLDER.fullmatch(folder.name).group(1)


def _folders() -> list[Path]:
    """Every run's folder in every Brain here."""
    from core.project_agent import general_brain_dir
    from core.project_registry import get_swarmws
    ws = Path(get_swarmws())
    return [d for brain in (*ws.glob("Projects/*"), general_brain_dir(ws))
            for d in brain.glob("deliverables/hive/*") if _FOLDER.fullmatch(d.name)]


@contextmanager
def _opened(folder: Path) -> Iterator[int]:
    """A descriptor of the run's folder; SyncError when the Brain's directory or anything below
    it is a link."""
    from core import brain_sync
    brain = folder.parents[2]
    fds = [os.open(str(brain.parent), brain_sync._DIR_FLAGS)]
    try:
        for name in (brain.name, *folder.relative_to(brain).parts):
            fds.append(brain_sync._open_dir(fds[-1], name, create=False))
        yield fds[-1]
    finally:
        for fd in fds:
            os.close(fd)


@contextmanager
def _run_lock(run: str) -> Iterator[bool]:
    """The lock the run's files are placed under (``hive_files.place_pending``), not waited for:
    False while it is held. A run whose record is gone has none, and gets no files any more."""
    from core import hive_records
    from utils.file_lock import flock_exclusive_nb, flock_unlock
    d = hive_records.local_dir(run)
    if not d.is_dir():
        yield True
        return
    with open(d / ".placed.lock", "a+") as f:
        try:
            flock_exclusive_nb(f)
        except OSError:
            yield False
            return
        try:
            yield True
        finally:
            flock_unlock(f)


# ── the note ─────────────────────────────────────────────────────────────────

def read_note(folder: Path) -> Optional[dict]:
    """The note of a run's folder; None when it has none, or a damaged one."""
    try:
        note = json.loads((folder / NOTE).read_text(encoding="utf-8"))
        return note if note["run"] == _run_of(folder) and isinstance(note["pictures"], dict) else None
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return None


def _write_note(folder: Path, row: dict) -> None:
    from core import brain_sync, hive_files, hive_records
    from core.product_registry import IMAGE_EXTENSIONS
    run = _run_of(folder)
    pictures = (read_note(folder) or {}).get("pictures", {})
    for _round, d in reversed(hive_records.round_dirs(run)):          # the copy that came last counts
        pictures.update({x["path"]: x["sha256"] for x in hive_files.returned_in(d)
                         if x["sha256"] and _ext(x["path"]) in IMAGE_EXTENSIONS})
    note = {"run": run, "title": str(row.get("title") or ""), "pictures": pictures}
    with _opened(folder) as dfd:
        brain_sync._write(dfd, NOTE, json.dumps(note, ensure_ascii=False).encode("utf-8"))


def keep_notes(run: Optional[str] = None) -> None:
    """Write the note in the folders of *run* (its files were just placed), and in every folder
    without one, of the runs whose pictures are acceptance evidence. Blocking; never raises."""
    from core import hive_files
    try:
        folders = [f for f in _folders() if _run_of(f) == run or read_note(f) is None]
        rows = hive_files.evidence_runs(map(_run_of, folders))
        for folder in folders:
            if _run_of(folder) in rows:
                try:
                    with _run_lock(_run_of(folder)) as held:
                        if held:
                            _write_note(folder, rows[_run_of(folder)])
                except (OSError, ValueError) as exc:
                    logger.warning("hive_evidence: no note in %s (%s)", folder.name, exc)
    except Exception as exc:  # noqa: BLE001 — written at the next placement
        logger.warning("hive_evidence: notes not written (%s)", type(exc).__name__, exc_info=True)


# ── the cleanup ──────────────────────────────────────────────────────────────

def _open(dfd: int, rel: str) -> BinaryIO:
    """A regular file below the folder, no link followed."""
    from core import brain_sync
    pfd, name = brain_sync._walk_to(dfd, rel, create=False)
    try:
        fd = os.open(name, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0), dir_fd=pfd)
    finally:
        os.close(pfd)
    f = os.fdopen(fd, "rb")
    if not stat.S_ISREG(os.fstat(fd).st_mode):
        f.close()
        raise OSError(f"{rel} is not a file")
    return f


def _named(dfd: int, files: Iterable[str], pictures: Iterable[str]) -> set[str]:
    """Those of *pictures* that must be taken for shown: all of them beside a page, else each
    whose name without its extension stands anywhere in a text file, as written or URL-decoded.
    A text file that cannot be read keeps them all. (A binary one has a zero byte near its start.)"""
    from core.product_registry import IMAGE_EXTENSIONS
    if any(_ext(f) in PAGES for f in files):
        return set(pictures)
    out: set[str] = set()
    for rel in files:
        if _ext(rel) in IMAGE_EXTENSIONS or rel == NOTE:
            continue
        try:
            with _open(dfd, rel) as f:
                head = f.read(8192)
                if b"\0" in head and head[:2] not in (b"\xff\xfe", b"\xfe\xff"):     # UTF-16 is text
                    continue
                data = head + f.read(MAX_TEXT)
            if len(data) > MAX_TEXT:
                raise ValueError("too large")
            text = data.decode("utf-8")
        except (OSError, ValueError) as exc:
            logger.info("hive_evidence: %s cannot be read, its pictures stay (%s)", os.path.basename(rel), exc)
            return set(pictures)
        text = f"{text}\n{unquote(text)}".casefold()
        out |= {p for p in pictures if os.path.splitext(os.path.basename(p))[0].casefold() in text}
    return out


def _marked(run: str) -> set[str]:
    """The paths of the run's files the person starred or commented on, in any session. Raises
    when that cannot be read."""
    from core import session_outputs
    from core.hive_files import run_file
    from core.product_registry import ProductRegistry
    from core.project_registry import get_swarmws
    paths = ProductRegistry(get_swarmws()).starred()
    # also the files set aside as damaged (core/canvas_comments ``_load``): the person's words
    for p in session_outputs.store_dir().glob("*.comments.json*"):
        text = p.read_text(encoding="utf-8", errors="replace")
        if run in text:
            paths |= {c["path"] for c in json.loads(text)["comments"]}
    return {f.path for f in map(run_file, paths) if f and f.run == run}


def _accepted(run: str, parent: Optional[str], now: float) -> bool:
    from core import swarm_out_settle
    at = swarm_out_settle._iso(swarm_out_settle.accepted_at(run, swarm_out_settle.look(run), parent))
    return at is not None and now - at.timestamp() > KEEP_DAYS * 86400


def _clear(folder: Path, parent: Optional[str], now: float) -> Iterator[int]:
    """Delete what is due in one run's folder, giving the size of each picture. Raises, before
    the first is deleted, when the folder or what the person marked cannot be read."""
    from core import brain_sync, swarm_out_settle

    def fail(exc: OSError) -> None:
        raise exc
    run, note = _run_of(folder), read_note(folder)
    done = swarm_out_settle.cleared_screenshots(run)
    left = [p for p in (note or {}).get("pictures", {}) if p not in done and (folder / p).is_file()]
    if not left or not _accepted(run, parent, now):
        return
    with _run_lock(run) as held, _opened(folder) as dfd:
        if not held:
            return
        files = [os.path.normpath(os.path.join(at, name))
                 for at, _dirs, names, _fd in os.fwalk(".", onerror=fail, dir_fd=dfd) for name in names]
        left = sorted(set(left) - _named(dfd, files, left))
        left = sorted(set(left) - _marked(run)) if left else []
        for rel in left:
            try:
                with _open(dfd, rel) as f:
                    data = f.read()
            except (OSError, ValueError):    # a link now, or not to be read: it stays
                continue
            if hashlib.sha256(data).hexdigest() != note["pictures"][rel]:
                continue
            # said first: a crash in between leaves this one picture where it is
            swarm_out_settle.mark_screenshot_cleared(run, rel)
            brain_sync._remove(dfd, rel)
            yield len(data)
            _remove_empty(dfd, os.path.dirname(rel))


def _remove_empty(dfd: int, rel: str) -> None:
    from core import brain_sync
    while rel:
        pfd, name = brain_sync._walk_to(dfd, rel, create=False)
        try:
            os.rmdir(name, dir_fd=pfd)
        except OSError:                      # something else lives there
            return
        finally:
            os.close(pfd)
        rel = os.path.dirname(rel)


def sweep(run: Optional[str] = None, now: Optional[float] = None) -> tuple[int, int]:
    """The files of *run* were just placed: ``keep_notes``, then one pass of the cleanup:
    ``(pictures, bytes)`` deleted. Blocking; never raises."""
    from core import swarm_out
    now = time.time() if now is None else now
    n = size = 0
    keep_notes(run)
    try:
        parents = {r["dispatch_id"]: r.get("parent_run") for r in swarm_out._read_log()}
        until = time.monotonic() + BUDGET_S
        folders = _folders()
        random.shuffle(folders)
        for folder in folders:
            try:
                for removed in _clear(folder, parents.get(_run_of(folder)), now):
                    n, size = n + 1, size + removed
            except Exception as exc:  # noqa: BLE001 — one run never stops the others
                logger.warning("hive_evidence: the pictures in %s stay (%s)", folder.name, exc or type(exc).__name__)
            if time.monotonic() > until:
                break
    except Exception as exc:  # noqa: BLE001 — a cleanup never fails the placement
        logger.warning("hive_evidence: the cleanup stopped (%s)", type(exc).__name__, exc_info=True)
    if n:
        logger.info("hive_evidence: cleared %d acceptance screenshots, %.1f MB", n, size / 1e6)
    return n, size
