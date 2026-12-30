"""session_changes — Canvas Changes: what ONE session changed in code, and whether it is merged.

Design: docs/design/canvas-changes-from-turns.md (v4). What each turn changed is read from
the session's persisted messages only; how a change was made (native edit,
pipeline worktree, sub-agent, Bash) is never asked, and no run.json is read. What is not
merged yet and the landings come from git, feature checks from the Feature Map ledgers,
acceptance screenshots from the session's record of its files (below).

- **Not merged yet** — per worktree of this session that still exists
  (turn_changes.session_trees): its branch's commits ahead of where it lands and its
  uncommitted files, each file from that base to the working state (``_unmerged``). Read
  from git at every read, never stored; a landed branch with nothing new is not listed, so
  work moves from here to **Landed**.
- **Files changed** — each persisted ``turn_changes`` block (the turn's "N files
  changed" card, core/turn_changes), exactly as recorded: one group per turn.
- **Landed** — the session's landings, what it brought in from a Hive included, read from
  the stamp a landing writes into git (core/session_landings, design
  docs/design/2026-10-25-turn-result-card.md §5.3): newest LANDED_MAX within
  LANDED_DAYS, each checked against git. The transcript is never read for them.
- **Feature checks** — the Feature Map walks the session replayed, per repo
  (core/feature_map/session_view, design
  docs/design/2026-12-03-feature-map-evidence-retention-and-native-review.md §5.2): read
  from the ledgers in app data, never from the transcript; ``[]`` when it replayed none.
- **Acceptance screenshots** — the pictures that came back with the commits of a Hive run
  this session answers for (``_acceptance``): from the session's own record of its files
  (core/session_outputs, which the caller reads), told from products by the product catalog
  (``ProductRegistry.lookup``), so one file is never in Artifacts and here; ``[]``: none.

``read`` is ONE blocking call for the ``canvas_changes`` pool. It opens its own
read-only sqlite3 connection (never the shared aiosqlite pool, so no JSON is decoded
on the event loop and no chat reader is borrowed) and reads a newest-first WINDOW of
the session's candidate rows (pages of PAGE_ROWS, at most WINDOW_ROWS / WINDOW_BYTES;
"earlier messages not scanned" past it). Later reads take only the rows whose
transcript rev moved (schema v15 transcript_revs, at most INCR_ROWS / INCR_BYTES);
a deletion, a change older than the window or a bigger increment re-reads the window.
Facts are cached per session in an LRU bounded by bytes (CACHE_BYTES). Landings are
cached per session by the bound checkouts' branch tips (a landing moves a tip), at
most LANDED_TTL_S; a read that did not get everything is not kept.

``working_repo`` is the terminal's default location from the same window: the newest
card's first bound-repo gitRoot, its landings before its rows
(docs/design/terminal-locations.md, docs/design/2026-10-25-landings-consumers.md D2).

Public: ``read``, ``working_repo``, ``row_facts``, ``tree_diff``, ``clear_cache``,
and the limits below.
"""
from __future__ import annotations

import json
import logging
import os
import sqlite3
import threading
import time
from collections import OrderedDict
from pathlib import Path
from typing import Any, Iterable, Optional

logger = logging.getLogger(__name__)

PAGE_ROWS = 100
WINDOW_ROWS = 400
WINDOW_BYTES = 8 * 1024 * 1024
ROW_MAX_BYTES = 1024 * 1024       # a larger single row is not read ("not scanned")
ROW_MAX_CARDS = 3                 # per row (a row normally holds one card)
CARD_MAX_FILES = 60               # the card's own cap (turn_changes.MAX_FILES)
INCR_ROWS = 100
INCR_BYTES = 2 * 1024 * 1024
MAX_TURNS = 200
CACHE_BYTES = 4 * 1024 * 1024
MAX_SESSIONS = 64
LANDED_MAX = 20
LANDED_DAYS = 30
LANDED_BUDGET_S = 10.0
LANDED_TTL_S = 60.0
UNMERGED_BUDGET_S = 10.0          # no worktree, and no long step of one, is started after it (it is said)
UNMERGED_MAX_FILES = 500          # per worktree; the rest counted (``omitted``)

#: the card fields Changes shows (the rest of a block row is not kept)
_FILE_FIELDS = ("path", "absolutePath", "repo", "status", "added", "deleted", "binary",
                "diffable", "gitRoot", "start", "end")


# ── extraction ──────────────────────────────────────────────────────────────

def row_facts(row_id: str, created_at: str, content: str) -> Optional[dict]:
    """The Changes facts of one assistant row: its ``turn_changes`` cards; None when
    it has none (or is not a
    block list)."""
    try:
        blocks = json.loads(content) if isinstance(content, str) else content
    except (TypeError, ValueError):
        return None
    if not isinstance(blocks, list):
        return None
    cards = []
    for i, blk in enumerate(blocks):
        if not isinstance(blk, dict):
            continue
        if blk.get("type") == "turn_changes" and len(cards) < ROW_MAX_CARDS:
            rows = [f for f in blk.get("files") or [] if isinstance(f, dict) and f.get("path")]
            files = [{k: f.get(k) for k in _FILE_FIELDS} for f in rows[:CARD_MAX_FILES]]
            # the repos the card names: its landings first (the card shows them first),
            # then its rows (design 2026-10-25-landings-consumers.md D2)
            roots: list[str] = []
            for g in [*(blk.get("landed") or []), *files]:
                r = g.get("gitRoot") if isinstance(g, dict) else None
                if isinstance(r, str) and r and r not in roots:
                    roots.append(r)
            if files or roots:
                omitted = blk.get("omitted")
                omitted = (omitted if isinstance(omitted, int) and omitted > 0 else 0) + max(0, len(rows) - CARD_MAX_FILES)
                cards.append({"id": f"{row_id}:{i}", "at": created_at, "files": files,
                              "omitted": omitted, "roots": roots})
    if not cards:
        return None
    return {"cards": cards}


# ── reading the transcript (own read-only connection, worker thread) ───────────

_CANDIDATE = ("m.session_id = ? AND m.role = 'assistant' AND (m.sent IS NULL OR m.sent != 0) "
              "AND instr(m.content, '\"turn_changes\"') > 0")


def _is_candidate(role: Any, sent: Any, content: Any) -> bool:
    return (role == "assistant" and sent != 0 and isinstance(content, str)
            and '"turn_changes"' in content)


def _connect(db_path: str) -> sqlite3.Connection:
    uri = Path(db_path).resolve().as_uri() + "?mode=ro"
    conn = sqlite3.connect(uri, uri=True, timeout=5.0, check_same_thread=False)
    try:
        conn.execute("PRAGMA query_only = 1")
    except sqlite3.Error:
        conn.close()
        raise
    return conn


def _revs(conn: sqlite3.Connection, session_id: str) -> tuple[int, int]:
    try:
        row = conn.execute("SELECT rev, deleted_rev FROM session_revs WHERE session_id = ?",
                           (session_id,)).fetchone()
    except sqlite3.OperationalError:      # a database before schema v15
        return 0, 0
    return (int(row[0]), int(row[1])) if row else (0, 0)


class _Entry:
    """One session's window: the output-bearing rows by row id, the rev it is at, and
    how far back it was read (``boundary``: the oldest scanned row's key; everything
    older is unread unless ``scanned_all``)."""

    __slots__ = ("rev", "rows", "boundary", "scanned_all", "size")

    def __init__(self, rev: int) -> None:
        self.rev = rev
        self.rows: dict[str, dict] = {}
        self.boundary: Optional[tuple[str, int]] = None
        self.scanned_all = False
        self.size = 0

    def put(self, row_id: str, key: tuple[str, int], facts: Optional[dict]) -> None:
        old = self.rows.pop(row_id, None)
        if old is not None:
            self.size -= old["size"]
        if facts is not None:
            size = len(json.dumps(facts, separators=(",", ":")))
            self.rows[row_id] = {"key": key, **facts, "size": size}
            self.size += size

    def trim(self) -> None:
        """Keep the newest WINDOW_ROWS rows within CACHE_BYTES; what is dropped
        becomes "not scanned"."""
        if len(self.rows) <= WINDOW_ROWS and self.size <= CACHE_BYTES:
            return
        ordered = sorted(self.rows.items(), key=lambda kv: kv[1]["key"], reverse=True)
        keep, size = {}, 0
        for rid, r in ordered:
            if len(keep) >= WINDOW_ROWS or (keep and size + r["size"] > CACHE_BYTES):
                break
            keep[rid] = r
            size += r["size"]
        self.rows, self.size, self.scanned_all = keep, size, False
        self.boundary = min(r["key"] for r in keep.values()) if keep else None


def _read_window(conn: sqlite3.Connection, session_id: str, rev: int) -> _Entry:
    """The newest candidate rows, page by page, until WINDOW_ROWS / WINDOW_BYTES. Each
    page lists row lengths first; content is fetched only for the rows the byte budget
    still admits, and a row over ROW_MAX_BYTES is not read (it counts as not scanned)."""
    entry = _Entry(rev)
    rows_read, bytes_read, last, skipped = 0, 0, None, False
    head = "SELECT m.created_at, m.rowid, m.id, length(m.content) FROM messages m WHERE " + _CANDIDATE
    while True:
        if last is None:
            page = conn.execute(head + " ORDER BY m.created_at DESC, m.rowid DESC LIMIT ?",
                                (session_id, PAGE_ROWS)).fetchall()
        else:
            page = conn.execute(head + " AND (m.created_at < ? OR (m.created_at = ? AND m.rowid < ?)) "
                                "ORDER BY m.created_at DESC, m.rowid DESC LIMIT ?",
                                (session_id, last[0], last[0], last[1], PAGE_ROWS)).fetchall()
        take: list[tuple[str, int, str]] = []
        budget_hit = False
        for created_at, rowid, row_id, length in page:
            length = int(length or 0)
            if rows_read + len(take) >= WINDOW_ROWS or (rows_read or take) and bytes_read + length > WINDOW_BYTES:
                budget_hit = True
                break
            last = (str(created_at), int(rowid))
            if length > ROW_MAX_BYTES:
                skipped = True
                continue
            take.append((last[0], last[1], row_id))
            bytes_read += length
        if take:
            marks = ",".join("?" for _ in take)
            contents = dict(conn.execute(f"SELECT id, content FROM messages WHERE id IN ({marks})",
                                         [t[2] for t in take]).fetchall())
            for created_at, rowid, row_id in take:
                entry.put(row_id, (created_at, rowid), row_facts(row_id, created_at, contents.get(row_id)))
            rows_read += len(take)
        if budget_hit:
            break
        if len(page) < PAGE_ROWS:
            entry.scanned_all = not skipped
            break
    entry.boundary = last
    entry.trim()
    return entry


def _apply_increment(conn: sqlite3.Connection, session_id: str, entry: _Entry, rev: int) -> bool:
    """Bring *entry* to *rev* from the rows whose rev moved; False when the window has
    to be read again (too many / too large, or a change older than the window)."""
    heads = conn.execute(
        "SELECT r.row_id, length(m.content) FROM transcript_revs r JOIN messages m ON m.id = r.row_id "
        "WHERE r.session_id = ? AND r.kind = 'message' AND r.rev > ? LIMIT ?",
        (session_id, entry.rev, INCR_ROWS + 1)).fetchall()
    if len(heads) > INCR_ROWS or sum(int(h[1] or 0) for h in heads) > INCR_BYTES:
        return False
    large = {h[0] for h in heads if int(h[1] or 0) > ROW_MAX_BYTES}
    ids = [h[0] for h in heads if h[0] not in large]
    for row_id in large:               # not read: its old facts go, and it counts as not scanned
        entry.put(row_id, (), None)
        entry.scanned_all = False
    if ids:
        marks = ",".join("?" for _ in ids)
        rows = conn.execute(
            f"SELECT m.created_at, m.rowid, m.id, m.role, m.sent, m.content FROM messages m "
            f"WHERE m.id IN ({marks})", ids).fetchall()
        for created_at, rowid, row_id, role, sent, content in rows:
            key = (str(created_at), int(rowid))
            if not (entry.scanned_all or entry.boundary is None or key >= entry.boundary):
                if _is_candidate(role, sent, content) or row_id in entry.rows:
                    return False          # older than the window: its old facts are unknown
                continue
            facts = row_facts(row_id, key[0], content) if _is_candidate(role, sent, content) else None
            entry.put(row_id, key, facts)
    entry.rev = rev
    entry.trim()
    return True


_SESSIONS: "OrderedDict[str, _Entry]" = OrderedDict()
_SESSIONS_LOCK = threading.Lock()       # the LRU and _LOCKS only, held briefly
_LOCKS: dict[str, threading.Lock] = {}  # one per session: its entry's only mutator


def _session_lock(session_id: str) -> threading.Lock:
    with _SESSIONS_LOCK:
        lock = _LOCKS.get(session_id)
        if lock is None:
            if len(_LOCKS) > 4 * MAX_SESSIONS:   # drop the idle locks of uncached sessions
                for sid in [s for s, lk in _LOCKS.items() if s not in _SESSIONS and not lk.locked()]:
                    del _LOCKS[sid]
            lock = _LOCKS[session_id] = threading.Lock()
        return lock


def _window(session_id: str, db_path: str) -> tuple[list[dict], bool]:
    """A snapshot of the session's current window: its rows newest first (copies) and
    whether everything was scanned. Reads of one session are serialized by its lock;
    other sessions never wait on them."""
    with _session_lock(session_id):
        with _SESSIONS_LOCK:
            entry = _SESSIONS.get(session_id)
        conn = _connect(db_path)
        try:
            rev, deleted = _revs(conn, session_id)
            fresh = entry is not None and entry.rev == rev and deleted <= entry.rev
            if not fresh and (entry is None or deleted > entry.rev
                              or not _apply_increment(conn, session_id, entry, rev)):
                entry = _read_window(conn, session_id, rev)
        finally:
            conn.close()
        rows = sorted((dict(r) for r in entry.rows.values()), key=lambda r: r["key"], reverse=True)
        scanned_all = entry.scanned_all
        with _SESSIONS_LOCK:
            _SESSIONS[session_id] = entry
            _SESSIONS.move_to_end(session_id)
            total = sum(e.size for e in _SESSIONS.values())
            while len(_SESSIONS) > 1 and (total > CACHE_BYTES or len(_SESSIONS) > MAX_SESSIONS):
                _, gone = _SESSIONS.popitem(last=False)
                total -= gone.size
        return rows, scanned_all


def clear_cache() -> None:
    """Drop every cached window and landing read (tests; a session's delete)."""
    with _SESSIONS_LOCK:
        _SESSIONS.clear()
        _LOCKS.clear()
    with _LANDED_LOCK:
        _LANDED.clear()


# ── landings (core/session_landings) ──────────────────────────────────────────

_LANDED_LOCK = threading.Lock()
#: session id -> (bound checkouts' branch tips, when, result)
_LANDED: "OrderedDict[str, tuple[tuple, float, dict]]" = OrderedDict()


def _tips() -> tuple:
    """((checkout, HEAD ref, its commit), ...) of the bound checkouts: a landing moves
    one, so an unchanged tuple means no new landing. Read-only file reads, no git."""
    from core import session_landings
    out = []
    for root in session_landings._bound_checkouts():
        try:
            head = Path(root, ".git", "HEAD").read_text().strip()
            ref = head[len("ref: "):] if head.startswith("ref: ") else ""
            tip = Path(root, ".git", ref).read_text().strip() if ref and Path(root, ".git", ref).is_file() else None
        except OSError:
            ref, tip = "", None
        out.append((root, ref, tip))
    return tuple(out)


def _landed(session_id: str) -> dict:
    """``{landed, landedTruncated, unverified, unknown}`` for Canvas, cached per session
    while the bound checkouts' tips stay put (a packed ref reads as None: re-read
    after LANDED_TTL_S at most)."""
    from core import session_landings
    tips, now = _tips(), time.monotonic()
    with _LANDED_LOCK:
        hit = _LANDED.get(session_id)
        if hit and hit[0] == tips and now - hit[1] < LANDED_TTL_S:
            return hit[2]
    res = session_landings.read_session(
        session_id, deadline=session_landings.Deadline(LANDED_BUDGET_S),
        since_days=LANDED_DAYS, limit=LANDED_MAX)
    out = {"landed": res["landed"], "landedTruncated": res["truncated"],
           "unverified": res["unverified"], "unknown": res["unknown"]}
    if res["unknown"]:
        return out                  # read again the next time it is looked at
    with _LANDED_LOCK:
        _LANDED[session_id] = (tips, now, out)
        _LANDED.move_to_end(session_id)
        while len(_LANDED) > MAX_SESSIONS:
            _LANDED.popitem(last=False)
    return out


# ── not merged yet (the session's own worktrees, git now) ─────────────────────

def _unmerged(session_id: str) -> dict:
    """``{unmerged, unmergedUnknown}``: one entry per worktree of this session with work that
    is not merged (``_unmerged_tree``); a worktree that could not be read is said
    (``{repo, branch, reason}``: ``timeout`` / ``unreadable``)."""
    from core import turn_changes
    until = time.monotonic() + UNMERGED_BUDGET_S
    out: list[dict] = []
    unknown: list[dict] = []
    for top, branch in turn_changes.session_trees(session_id):
        why = "timeout"
        if time.monotonic() < until:
            try:
                try:
                    entry = _unmerged_tree(top, branch, until)
                except turn_changes.HeadMoved:       # a rebase runs there: once more
                    entry = _unmerged_tree(top, branch, until)
                if entry:
                    out.append(entry)
                continue
            except TimeoutError:
                pass
            except Exception as exc:  # noqa: BLE001 — said in the section, never a failed read
                logger.warning("session_changes: worktree %s not read: %s", top, exc)
                why = "unreadable"
        unknown.append({"repo": os.path.basename(top), "branch": branch, "reason": why})
    return {"unmerged": out, "unmergedUnknown": unknown}


def _unmerged_tree(top: str, branch: str, until: float) -> Optional[dict]:
    """One worktree's work that is not merged, or None: the commits of its HEAD that neither
    the branch it lands on nor that branch's upstream has, and every file that differs
    between where they start and the working state (``uncommitted``: git status names it).
    Commits whose change is there under another commit (a squash) are merged:
    session_worktree's own judgment (``landed_on``). TimeoutError once *until* (monotonic)
    has passed: looked at before each of the two long steps; HeadMoved: tree_rows."""
    from core import turn_changes as tc
    from core.review_order import ordered
    from core.session_landings import MAX_SUBJECTS
    from scripts.session_worktree import landed_on

    def in_time() -> None:
        if time.monotonic() >= until:
            raise TimeoutError(top)
    refs = tc.base_refs(top)
    mark = tc.index_mark(top)
    now = tc._state(top)
    if not now.head:
        raise RuntimeError("no commit checked out")
    ahead = (now.head, "--not", *refs, "--")
    count = int(tc._git(top, "rev-list", "--count", *ahead).strip() or 0)
    git_root = tc._main_checkout(top)
    in_time()
    if count and landed_on(Path(git_root), now.head, refs[0]):
        count = 0
    if not count and not now.entries:
        return None
    in_time()
    base = tc.fork(top, now.head, refs) if count else now.head
    rows, left = tc.tree_rows(top, tc._git(top, "rev-parse", f"{base}^{{tree}}").strip(), now.head, mark, now.new)
    if not count and not rows:
        return None                     # only a repository of its own inside it
    dirty = {e[3:] for e, _st in now.entries}
    files = [{**f, "uncommitted": f["path"] in dirty} for f in ordered(rows)]
    log = tc._git(top, "log", f"--max-count={MAX_SUBJECTS}", "--format=%h%x00%s", *ahead) if count else ""
    omitted = max(0, len(files) - UNMERGED_MAX_FILES) + left
    return {"id": f"unmerged:{top}", "repo": os.path.basename(git_root), "gitRoot": git_root,
            "branch": branch, "dest": refs[0].removeprefix("refs/heads/"), "count": count,
            "subjects": [dict(zip(("sha", "subject"), line.split("\0", 1)))
                         for line in log.splitlines() if "\0" in line],
            "files": files[:UNMERGED_MAX_FILES], "omitted": omitted}


# ── the read ─────────────────────────────────────────────────────────────────

def read(session_id: str, db_path: str, outputs: Iterable[dict] = (),
         workspace: Optional[str] = None) -> dict[str, Any]:
    """The session's Changes: ``{turns, olderTurns, scannedAll, unmerged, unmergedUnknown,
    landed, landedTruncated, unverified, unknown, featureChecks, acceptance}`` — turns newest
    first (each one card: ``{id, at, files, omitted}``), its worktrees' work that is not merged,
    landings newest first, the walks the session replayed per repo (``[]``: none), the
    acceptance screenshots among *outputs* (its session_outputs rows) per run. Blocking: run
    it on the ``canvas_changes`` pool."""
    rows, scanned_all = _window(session_id, db_path)
    # display cards only: a card that only landed is listed under "Landed", never as
    # a "0 files" turn (its roots still name the working repo)
    cards = [_display(c) for r in rows for c in reversed(r["cards"]) if c["files"]]
    return {"turns": cards[:MAX_TURNS], "olderTurns": max(0, len(cards) - MAX_TURNS),
            "scannedAll": scanned_all, **_unmerged(session_id), **_landed(session_id),
            "featureChecks": _feature_checks(session_id, db_path),
            "acceptance": _acceptance(outputs, workspace)}


def _acceptance(outputs: Iterable[dict], workspace: Optional[str]) -> list[dict]:
    """The acceptance screenshots among *outputs*, one group per run, the newest first:
    ``{id, title, merged, at, pictures: [{path, absolutePath}], cleared}``. ``title``: the task's;
    ``merged``: ``_run_merged``, False says nothing; ``at``: when its newest picture came
    back; ``path``: below the run's outputs folder, by name; ``cleared``: how many were removed
    after the change was accepted (core/hive_evidence). Any other picture no longer there is
    left out. What cannot be read leaves the file where it is without this rule, under
    Artifacts (``hive_files.acceptance_pictures``)."""
    from core.hive_files import run_file
    from core.product_registry import ProductRegistry
    rows = {r["absolutePath"]: r for r in outputs if run_file(r["absolutePath"])}
    if not rows or not workspace:
        return []
    try:
        facts = ProductRegistry(workspace).lookup(list(rows))
    except Exception:  # noqa: BLE001 — the rest of Changes still comes back
        logger.warning("session_changes: acceptance screenshots not read", exc_info=True)
        return []
    groups: dict[str, dict] = {}
    for path, row in rows.items():
        of = facts[path]["evidence"]
        here = os.path.isfile(path)
        if of is None or (row.get("deleted") if here else not of.cleared):
            continue
        g = groups.setdefault(of.run, {"id": of.run, "title": of.title, "merged": _run_merged(of.run),
                                       "at": "", "pictures": [], "cleared": 0})
        # its removal may be a later write of the row (the workspace watcher saw it go)
        g["at"] = max(g["at"], str(row.get("lastAt" if here else "firstAt") or ""))
        if here:
            g["pictures"].append({"path": of.path.removeprefix(f"Outputs/{of.run}/"), "absolutePath": path})
        else:
            g["cleared"] += 1
    for g in groups.values():                 # by name, so before/x.png stands next to after/x.png
        g["pictures"].sort(key=lambda p: (os.path.basename(p["path"]), p["path"]))
    return sorted(groups.values(), key=lambda g: g["at"], reverse=True)


def _run_merged(dispatch_id: str) -> bool:
    """All the run's commits landed here (its settle record) and stand: no repository's were
    rejected (core/hive_return) and no revert of them is recorded, settled yet or not."""
    from core import hive_return, swarm_out_record, swarm_out_settle
    rec = swarm_out_settle.look(dispatch_id)
    return bool(rec.get("code_landed_at") or rec.get("manual_landed_at")) \
        and (rec.get("settled") or {}).get("outcome") != "reverted" \
        and (swarm_out_record.ask(rec) or {}).get("state") != "reverted" \
        and not any(st.get("status") == "rejected" for st in hive_return.states_of(dispatch_id))


def _session_created(session_id: str, db_path: str) -> Optional[float]:
    """When the session row was created (epoch seconds), or None when it cannot be told.
    ``created_at`` is written as ``datetime.now().isoformat()`` (core/session_manager),
    naive local time, which ``timestamp()`` reads as local."""
    from datetime import datetime
    try:
        conn = _connect(db_path)
        try:
            row = conn.execute("SELECT created_at FROM sessions WHERE id = ?", (session_id,)).fetchone()
        finally:
            conn.close()
        return datetime.fromisoformat(str(row[0])).timestamp() if row and row[0] else None
    except (sqlite3.Error, ValueError, OSError, OverflowError):
        return None


def _feature_checks(session_id: str, db_path: str) -> list[dict]:
    """The walks this session replayed (core/feature_map/session_view; its creation time
    decides whether what it did not replay is known); a read that fails is one entry
    saying so, so the rest of Changes still comes back."""
    from core.feature_map import session_view
    try:
        return session_view.for_session(session_id, created_at=_session_created(session_id, db_path))
    except Exception as exc:  # noqa: BLE001 — said in the section, never a failed Changes read
        logger.warning("session_changes: feature checks of %s not read", session_id, exc_info=True)
        return [{"repo": "", "rows": [], "missing": [], "missingKnown": False, "blocking": False,
                 "changedExpectations": [], "error": f"feature checks not read: {type(exc).__name__}"}]


def _display(c: dict) -> dict:
    return {k: v for k, v in c.items() if k != "roots"}


def working_repo(session_id: str, db_path: str) -> Optional[dict]:
    """The repo this session is coding in (the terminal's default location): the
    first ``gitRoot`` a card names (its landings, then its rows; newest card first)
    that is a bound repo's main
    checkout (repo_changes.authorized_root, ``.git`` a directory). A card's gitRoot is
    already its store's main checkout (turn_changes._main_checkout), so a change made
    in a worktree names its main. A file outside a bound repo (SwarmWS, a scratch
    clone) is skipped; nothing found is None. ``{path, name}``. Blocking, the same
    cached window as ``read``; git only via the cached repo identities."""
    from core.repo_changes import authorized_root
    rows, _ = _window(session_id, db_path)
    seen: set[str] = set()
    for r in rows:
        for c in reversed(r["cards"]):
            for root in c["roots"]:
                if not isinstance(root, str) or not root or root in seen:
                    continue
                seen.add(root)
                real = authorized_root(root)
                if real and os.path.isdir(os.path.join(real, ".git")):
                    return {"path": real, "name": os.path.basename(real)}
    return None


def tree_diff(root: str, start: str, end: str, path: str) -> Optional[str]:
    """One file's diff of a turn card, for a root of a bound repo's object store
    (repo_changes.authorized_root: bindings only, never run.json); None when not
    available. Raises turn_changes.DiffUnavailable on a transient failure. Blocking."""
    from core.repo_changes import authorized_root
    from core.turn_changes import _valid_diff_args, diff_trees
    if not _valid_diff_args(start, end, path):       # before any git work
        return None
    real = authorized_root(root)
    return diff_trees(real, start, end, path) if real else None
