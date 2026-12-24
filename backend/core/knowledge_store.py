"""Knowledge Library Indexing — scan, chunk, and index Knowledge/ files.

Provides a searchable FTS5 keyword index over the entire Knowledge/ directory
(DailyActivity, Designs, Notes, Signals, Library, etc.). Delta-sync via
content_hash ensures only changed chunks are re-indexed. Recall is pure
FTS5+BM25 — the sqlite-vec vector leg was removed 2026-08-14 (see ensure_tables).

This module is the Phase 1 foundation for the Recall Engine (Phase 2).
MEMORY.md (Brain) stays source of truth for curated memory — this indexes
the episodic memory in Knowledge/ (Library) for keyword recall.

Public symbols:

- ``KnowledgeStore``          — SQLite store for chunks + FTS5 (keyword index)
- ``chunk_markdown``          — Split markdown by heading into chunks
- ``sync_knowledge_index``    — Top-level: scan dir, chunk, delta-sync; a file whose
                                stat is what it was when it was last indexed in full
                                (``knowledge_files``) is not read again
- ``index_text_items``        — delta-sync (path, text) pairs under one key prefix
                                (library mounts, a bound repo's docs)

Namespaces. Knowledge/ files are keyed by their relative path. Two other writers share
the store under their own prefixes (``FOREIGN_KEY_PREFIXES``), each owning its keys:
``mount:<id>/`` (a Library mount: a docs mount's text, ``library_mounts.index_docs_mount``,
or a code mount's documentation, ``library_mounts.index_code_mount``) and
``bind:<project>/<repo>/`` (a repo a project owns, indexed in place,
``brain_bootstrap.doc_index``). The Knowledge/ sync never prunes them. ``bind:`` chunks
are returned only to a search scoped to that project (``fts5_search(bind_project=)``);
every other search excludes them.
"""

import hashlib
import json
import logging
import os
import re
import sqlite3
import time
from pathlib import Path
from typing import Optional

from .cjk_index import _CJK_RE, expand_cjk, expand_cjk_query

logger = logging.getLogger(__name__)

MOUNT_KEY_PREFIX = "mount:"
BIND_KEY_PREFIX = "bind:"
FOREIGN_KEY_PREFIXES: tuple[str, ...] = (MOUNT_KEY_PREFIX, BIND_KEY_PREFIX)


def bind_key_prefix(project: str, repo: str | None = None) -> str:
    """``bind:<project>/`` or ``bind:<project>/<repo>/`` — the keys of a project's
    repo documents. Names are used verbatim; a ``/`` in either is refused so one
    project's prefix can never be a prefix of another's."""
    for name in (project, repo):
        if name is not None and (not name or "/" in name):
            raise ValueError(f"invalid name for a bind key: {name!r}")
    return f"{BIND_KEY_PREFIX}{project}/" + (f"{repo}/" if repo else "")

# Directories to skip when scanning Knowledge/
# Archives is NO LONGER skipped (pure-filesystem recall design §3.2/§5.8,
# 2026-06-28): long-term archived cognition (*-archive*.md — MEMORY + EVOLUTION +
# any future family) must be reachable by FTS5 recall — it was the real gap
# (recall could never see archived memory).
_SKIP_DIRS = {"__pycache__", ".git", ".artifacts"}

# Skip job/signal FLOW-LOG dirs — they are time-series dumps (channel-monitor
# logs, job results), not memory; indexing them floods FTS5 with noise (design
# §5.8). Cognitive archives (*-archive*.md, loose .md) ARE indexed.
# NOTE: this matches a `JobResults*` dir at ANY level — both the top-level
# `Knowledge/JobResults/` (131 flow-log files, previously indexed as noise) AND
# nested `Archives/JobResults-*` — because the part-walk below includes the
# top-level subdir name. This top-level exclusion is INTENTIONAL (same noise
# class, design §5.8 spirit), not an accident — adversarial-review-confirmed.
_SKIP_NESTED_DIRS = {"JobResults-2026-May", "JobResults-2026Q1"}
_SKIP_NESTED_PREFIXES = ("JobResults",)  # any JobResults* dir = flow log, skip

# Heading regex: ## or ### (not #, which is the file title)
_HEADING_RE = re.compile(r"^(#{2,3})\s+(.+)$", re.MULTILINE)

# run_3cb6b9ae Cycle-4 (#4): an ENTRY-START within an archived section body — a
# canonical `- [type] **title**` bullet (or the legacy `- {date}: ...` / bare
# `[type]` form). Used ONLY for *-archive*.md files to sub-chunk a size-archived
# section into per-entry chunks, so an archived entry is recallable by its OWN
# content (FTS5) instead of collapsing into one coarse section-wide blob.
# Gate-2 MED (run_3cb6b9ae): the bare-`[` alternative is NARROW — a lowercase
# `[type]` tag only (entry types are lowercase), NOT any `[Letter`, so a col-0
# wrapped continuation like `[see also](url)` or `[NOTE] ...` cannot phantom-split.
_ARCHIVE_ENTRY_RE = re.compile(r"(?m)^(?=- \[|- \d{4}-\d{2}-\d{2}:|\[[a-z]+\])")


# ── Chunking ──────────────────────────────────────────────────────────

# What the chunks of an unchanged file depend on besides the file: raise it with any
# change to what ``_cdf_chunks_for_file`` returns for the same text (``chunk_markdown``,
# ``is_cdf_multi_unit``, ``core.ingestion.units``), or files already indexed keep the old
# chunks. ``test_the_chunking_version_names_what_the_chunker_does`` fails when it is
# forgotten.
CHUNKING_VERSION = 1

# A file changed less than this (ns) before it was read is read again next time even with
# an equal stat: a file system with coarse timestamps (FAT: 2 s) can keep them across a
# second change (git's "racily clean" entries).
_RACY_NS = 2_000_000_000


def _file_stamp(st: os.stat_result) -> str:
    """What a file's stat must still be for its indexed chunks to stand. ctime too: a
    same-size rewrite whose mtime was put back (``cp -p``, ``rsync -t``) keeps the other
    three. Text: an inode can exceed SQLite's signed 64-bit integer."""
    return f"{st.st_ino}:{st.st_mtime_ns}:{st.st_ctime_ns}:{st.st_size}"


# A section whose body has fewer word characters than this is a bare heading
# (a "## Section" immediately followed by its "### Subsection", an empty
# template slot like "## 🔴 Act Now", a lone "---"). Indexed, it matches any
# query that names the heading and carries nothing; 1873 of 22830 chunks
# (2026-10-22) were these, and the same template headings repeated 60+ times.
_MIN_BODY_WORD_CHARS = 3
_WORD_CHAR_RE = re.compile(r"\w")


def _has_body(section_text: str) -> bool:
    """True when the section has content beyond its heading line."""
    body = section_text.split("\n", 1)[1] if "\n" in section_text else ""
    return len(_WORD_CHAR_RE.findall(body)) >= _MIN_BODY_WORD_CHARS


def chunk_markdown(
    content: str,
    source_file: str,
) -> list[dict]:
    """Split markdown content into chunks by ## headings.

    Each chunk includes the heading as context. Files without headings
    produce a single chunk with the entire content.

    Args:
        content: Raw markdown text.
        source_file: Relative path (e.g. "DailyActivity/2026-04-01.md").

    Returns:
        List of chunk dicts with keys: source_file, chunk_index, heading,
        content, content_hash.
    """
    if not content or not content.strip():
        return []

    # run_3cb6b9ae Cycle-4 (#4): archive files (*-archive*.md) sub-chunk each
    # section's body at ENTRY (bullet) granularity so an archived entry is
    # recallable by its own content, not only as a coarse section-wide blob.
    # Gate-2 MED: anchor on the ARCHIVE FILENAME (basename contains `-archive`
    # AND ends `.md`), not a bare substring — so an incidental path like
    # `Notes/design-archive-notes.md` or `foo-archived/live.md` does NOT trigger.
    _base = source_file.rsplit("/", 1)[-1]
    is_archive = "-archive" in _base and _base.endswith(".md")

    # Find all ## and ### headings
    matches = list(_HEADING_RE.finditer(content))

    if not matches:
        # No headings — single chunk with full content
        text = content.strip()
        return [{
            "source_file": source_file,
            "chunk_index": 0,
            "heading": None,
            "content": text,
            "content_hash": hashlib.sha256(text.encode()).hexdigest(),
        }]

    chunks: list[dict] = []

    # Content before first heading (intro/frontmatter)
    pre_content = content[:matches[0].start()].strip()
    if pre_content and len(pre_content) > 20:
        chunks.append({
            "source_file": source_file,
            "chunk_index": len(chunks),
            "heading": None,
            "content": pre_content,
            "content_hash": hashlib.sha256(pre_content.encode()).hexdigest(),
        })

    # Each heading → next heading (or end)
    for i, match in enumerate(matches):
        heading = match.group(2).strip()
        start = match.start()
        end = matches[i + 1].start() if i + 1 < len(matches) else len(content)

        text = content[start:end].strip()
        if not text or not _has_body(text):
            continue

        if is_archive:
            # Sub-chunk this section body at entry (bullet) granularity. Split the
            # body (below the heading line) on entry starts; each entry — with its
            # trailing metadata/continuation lines — becomes its own chunk, PREFIXED
            # with the section heading for recall context. A section with no
            # entry-shaped bullets falls back to one section chunk (below).
            heading_line = content[start:start + (content[start:].find("\n") + 1
                                    if "\n" in content[start:] else len(text))]
            body = content[start + len(heading_line):end]
            parts = [p for p in _ARCHIVE_ENTRY_RE.split(body) if p.strip()]
            entry_parts = [p for p in parts if p.lstrip().startswith(("- ", "["))]
            if entry_parts:
                for ep in entry_parts:
                    entry_text = f"{heading_line.strip()}\n{ep.strip()}"
                    chunks.append({
                        "source_file": source_file,
                        "chunk_index": len(chunks),
                        "heading": heading,
                        "content": entry_text,
                        "content_hash": hashlib.sha256(entry_text.encode()).hexdigest(),
                    })
                continue  # entries emitted; skip the whole-section chunk

        chunks.append({
            "source_file": source_file,
            "chunk_index": len(chunks),
            "heading": heading,
            "content": text,
            "content_hash": hashlib.sha256(text.encode()).hexdigest(),
        })

    return chunks


# ── KnowledgeStore ────────────────────────────────────────────────────


class KnowledgeStore:
    """SQLite store for knowledge chunks with an FTS5 keyword index.

    Recall is pure FTS5+BM25 (the sqlite-vec vector leg was removed 2026-08-14).

    Tables:
    - knowledge_chunks: structured chunk data with content_hash for delta sync
    - knowledge_fts: FTS5 virtual table for keyword search
    - knowledge_files: per Knowledge/ file, the stat it had when its chunks were last
      written in full (``mark_file_indexed``), so an unchanged file is not read again.
      Triggers on knowledge_chunks drop a file's row with any change of its chunks, so
      no writer can leave it naming chunks that are not there.
    """

    def __init__(self, conn: sqlite3.Connection):
        self._conn = conn

    def ensure_tables(self) -> None:
        """Create tables if they don't exist."""
        self._conn.execute("""
            CREATE TABLE IF NOT EXISTS knowledge_chunks (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                source_file TEXT NOT NULL,
                chunk_index INTEGER NOT NULL,
                heading TEXT,
                content TEXT NOT NULL,
                content_hash TEXT NOT NULL,
                metadata TEXT,
                updated_at TEXT NOT NULL DEFAULT (datetime('now'))
            )
        """)
        self._conn.execute("""
            CREATE UNIQUE INDEX IF NOT EXISTS idx_chunk_source
            ON knowledge_chunks(source_file, chunk_index)
        """)

        # NOTE: the sqlite-vec `knowledge_vec` virtual table was removed (2026-08-14)
        # — recall is pure FTS5+BM25, the vector leg is dead. Creating it required the
        # vec0 module and made ensure_tables crash on any plain sqlite3 conn without
        # sqlite-vec loaded. FTS5 needs no such dependency.

        # CJK segmentation columns (run_4ed75215). The FTS index points at THESE,
        # not at the raw columns, so every path that re-derives tokens from the
        # content source — 'rebuild', DELETE FROM <fts>, and any raw-old.* trigger
        # — re-derives the ALREADY-EXPANDED text. Writing expanded text into an
        # index whose source is the raw column corrupts it (verified: stale
        # postings survive, and integrity-check rank=1 reports "database disk
        # image is malformed"). See core/cjk_index for the full rationale.
        for _seg_col in ("content_seg", "heading_seg", "source_file_seg"):
            try:
                self._conn.execute(
                    f"ALTER TABLE knowledge_chunks ADD COLUMN {_seg_col} TEXT")
            except sqlite3.OperationalError:
                pass  # already present

        self._conn.execute("""
            CREATE TABLE IF NOT EXISTS knowledge_files (
                source_file TEXT PRIMARY KEY,
                stamp TEXT NOT NULL,
                chunks INTEGER NOT NULL,
                chunking INTEGER NOT NULL
            )
        """)
        for _event, _row in (("INSERT", "NEW"), ("DELETE", "OLD"),
                             ("UPDATE OF source_file, chunk_index, content, content_hash", "OLD")):
            self._conn.execute(
                f"CREATE TRIGGER IF NOT EXISTS knowledge_files_{_event.split()[0].lower()} "
                f"AFTER {_event} ON knowledge_chunks BEGIN "
                f"DELETE FROM knowledge_files WHERE source_file = {_row}.source_file; END")

        # FTS5 for keyword search — content-sync'd with knowledge_chunks
        # Using external content table pattern for FTS5
        self._conn.execute("""
            CREATE VIRTUAL TABLE IF NOT EXISTS knowledge_fts USING fts5(
                content_seg, heading_seg, source_file_seg,
                content=knowledge_chunks, content_rowid=id
            )
        """)
        self._migrate_fts_to_seg_columns()
        self._reconcile_fresh_index()

        self._conn.commit()

    # Column set the index MUST have. A pre-run_4ed75215 database has the raw
    # columns instead; a virtual table cannot be ALTERed, so migrating means
    # DROP + CREATE + repopulate.
    _FTS_COLUMNS = ("content_seg", "heading_seg", "source_file_seg")

    # (source column, segmented column) pairs this table maintains.
    _SEG_PAIRS = (('content', 'content_seg'), ('heading', 'heading_seg'), ('source_file', 'source_file_seg'))

    def _populate_seg_columns(self, chunk_size: int = 500) -> int:
        """Fill any NULL/stale ``*_seg`` value from its source column.

        Called before a rebuild so the index has something to derive from. The
        alternative — rebuild now, populate later via a script — leaves the index
        EMPTY for every pre-existing row, which silently kills historical search
        while ``integrity-check`` still reports OK.

        Idempotent by predicate (a row whose segmented value already equals the
        expansion is skipped), and COMMITTED PER CHUNK — not merely looped in
        chunks. Without the commit the chunking is cosmetic: all N updates plus the
        rebuild that follows sit in ONE transaction holding the write lock the
        daemon needs (measured 27.7s for 41K rows), and an interrupted upgrade
        discards every row. Per-chunk commits let a killed migration resume,
        because the predicate skips rows already done. Returns rows written.
        """
        from .cjk_index import expand_cjk

        src_cols = ", ".join(s for s, _ in self._SEG_PAIRS)
        seg_cols = ", ".join(g for _, g in self._SEG_PAIRS)
        set_clause = ", ".join(f"{g} = ?" for _, g in self._SEG_PAIRS)
        n = len(self._SEG_PAIRS)
        try:
            # Stream the cursor rather than fetchall(): this reads every row of the
            # table, and materializing the whole corpus (plus an expansion per row)
            # is a needless spike on a 636 MB database.
            cursor = self._conn.execute(
                f"SELECT rowid, {src_cols}, {seg_cols} FROM knowledge_chunks")
        except sqlite3.DatabaseError:
            return 0  # columns not present yet — ensure_tables adds them first

        pending = []
        for row in cursor:
            wanted = [expand_cjk(str(v or "")) for v in row[1:1 + n]]
            if list(row[1 + n:1 + 2 * n]) != wanted:
                pending.append((wanted, row[0]))
        for i in range(0, len(pending), chunk_size):
            self._conn.commit()  # per chunk — see the docstring
            for wanted, rowid in pending[i:i + chunk_size]:
                self._conn.execute(
                    f"UPDATE knowledge_chunks SET {set_clause} WHERE rowid = ?",
                    (*wanted, rowid))
        if pending:
            logger.info("knowledge_chunks: populated %d segmentation column set(s)",
                        len(pending))
        return len(pending)

    def _reconcile_fresh_index(self) -> None:
        """Reconcile the index with its content source ONCE per database.

        A freshly CREATEd external-content index holds no postings while its source
        column already has a value for every row. Those two states disagree, and the
        disagreement is not cosmetic: ``integrity-check rank=1`` reports "database
        disk image is malformed", and on a trigger-backed table the next UPDATE
        fails outright — measured on a copy of the real database, where it made the
        segmentation backfill die and search return 0 for EVERY query, Chinese and
        English alike.

        GATED ON A STORED MARKER, not on probing. The obvious design — run
        ``integrity-check`` and rebuild if it fails — is what this replaced: that
        probe RE-DERIVES every token from the content source, so it costs the same
        as the rebuild it is deciding about (measured: ~100 ms per 3,000 rows,
        identical to a full rebuild), on every single startup. Probing to avoid
        work that costs exactly as much as the probe is not a guard, it is the work
        done twice. So the reconcile runs once, records that it ran, and is a
        single cheap SELECT thereafter.

        Rebuilding is free of data risk — the index is DERIVED from the base table.
        """
        try:
            self._conn.execute(
                "CREATE TABLE IF NOT EXISTS knowledge_chunks_index_state ("
                "  marker TEXT PRIMARY KEY,"
                "  applied_at TEXT NOT NULL DEFAULT (datetime('now'))"
                ")")
            done = self._conn.execute(
                "SELECT 1 FROM knowledge_chunks_index_state WHERE marker = ?",
                ("cjk_seg_v1",)).fetchone()
            if done:
                return
            self._conn.execute(
                "INSERT INTO knowledge_fts(knowledge_fts) VALUES('rebuild')")
            self._forget_files()
            self._conn.execute(
                "INSERT OR IGNORE INTO knowledge_chunks_index_state(marker) VALUES(?)",
                ("cjk_seg_v1",))
            logger.info(
                "knowledge_fts: reconciled with its content source (one-time, marker %s)",
                "cjk_seg_v1")
        except sqlite3.DatabaseError as exc:
            # Leave the marker UNSET so the next startup retries. repair_fts_index
            # owns the nuclear path if even rebuild cannot read the shadow tables.
            logger.error(
                "knowledge_fts: reconcile failed, will retry next startup: %s: %s",
                type(exc).__name__, exc)

    def _migrate_fts_to_seg_columns(self) -> None:
        """Re-point a pre-existing knowledge_fts at the segmentation columns.

        Idempotent: reads the virtual table's actual column list and returns
        immediately when it already indexes the _seg columns. Safe to lose — the
        index is DERIVED from knowledge_chunks, so a DROP destroys no user data
        (which is why this is not gated behind the migration script's approval).
        Rows are populated by ``backfill_seg_columns``; until then _seg is NULL
        and the index is simply empty for those rows, never wrong.
        """
        try:
            cols = [r[1] for r in self._conn.execute(
                "PRAGMA table_info(knowledge_fts)")]
        except sqlite3.DatabaseError:
            return  # unreadable — repair_fts_index owns that path
        if not cols or self._FTS_COLUMNS[0] in cols:
            return
        logger.info(
            "knowledge_fts: migrating index from %s to CJK-segmented columns", cols)
        self._conn.execute("DROP TABLE IF EXISTS knowledge_fts")
        self._conn.execute("""
            CREATE VIRTUAL TABLE knowledge_fts USING fts5(
                content_seg, heading_seg, source_file_seg,
                content=knowledge_chunks, content_rowid=id
            )
        """)
        # POPULATE BEFORE REBUILDING. A rebuild derives the index from the
        # content source, which is now the *_seg columns — and those are NULL for
        # every pre-existing row. Rebuilding first therefore produces an EMPTY
        # index and silently kills ALL historical search, English included
        # (reproduced: a chunk matching '"daemon"' before the migration returned
        # nothing after, while integrity-check still reported OK — so the health
        # probe cannot see the outage). Deferring this to an operator-run script
        # was the original design and it is not acceptable: this method runs
        # automatically on daemon start.
        self._populate_seg_columns()
        self._conn.execute(
            "INSERT INTO knowledge_fts(knowledge_fts) VALUES('rebuild')")
        self._forget_files()

    def _forget_files(self) -> None:
        """Every file is read again at the next sync: the index was rebuilt. In the
        caller's transaction."""
        self._conn.execute("DELETE FROM knowledge_files")

    def indexed_file_stamps(self) -> dict[str, tuple[str, int]]:
        """``{source_file: (stamp, chunks)}`` of the files indexed in full by the current
        chunker (``CHUNKING_VERSION``)."""
        return {row[0]: (row[1], int(row[2])) for row in self._conn.execute(
            "SELECT source_file, stamp, chunks FROM knowledge_files WHERE chunking = ?",
            (CHUNKING_VERSION,))}

    def mark_file_indexed(self, source_file: str, stamp: str, chunks: int) -> None:
        """Record that *source_file*'s chunks are all in the store as of *stamp*. No
        commit: it belongs to the transaction that wrote them, after the last of them
        (a chunk write drops it)."""
        self._conn.execute(
            "INSERT OR REPLACE INTO knowledge_files(source_file, stamp, chunks, chunking) "
            "VALUES (?, ?, ?, ?)", (source_file, stamp, chunks, CHUNKING_VERSION))

    def forget_files_except(self, current: set[str]) -> None:
        """Drop the record of every file not in *current* (deleted, renamed). The chunk
        rows' own removal drops it too; this one also reaches a file that had none."""
        gone = [(row[0],) for row in self._conn.execute(
            "SELECT source_file FROM knowledge_files") if row[0] not in current]
        if gone:
            self._conn.executemany("DELETE FROM knowledge_files WHERE source_file = ?", gone)
            self._conn.commit()

    def chunk_counts(self) -> dict[str, int]:
        """``{source_file: chunks stored}`` for every file in the index."""
        return {row[0]: int(row[1]) for row in self._conn.execute(
            "SELECT source_file, COUNT(*) FROM knowledge_chunks GROUP BY source_file")}

    def upsert_chunk(
        self,
        source_file: str,
        chunk_index: int,
        heading: Optional[str],
        content: str,
        content_hash: str,
        metadata: Optional[dict] = None,
        *,
        commit: bool = True,
    ) -> int:
        """Insert or update a chunk. Returns the chunk rowid."""
        metadata_json = json.dumps(metadata) if metadata else None

        # Check if exists
        existing = self._conn.execute(
            "SELECT id FROM knowledge_chunks WHERE source_file = ? AND chunk_index = ?",
            (source_file, chunk_index),
        ).fetchone()

        if existing:
            rowid = existing[0]
            # Delete the OLD FTS5 entry before update. CRITICAL: external-content
            # FTS5 'delete' must be given the OLD column values currently stored
            # for this rowid — it reverses the posting lists using them. Binding
            # the NEW content here desyncs the index → progressive
            # "database disk image is malformed" (run_1d198980 root cause).
            # Mirrors remove_stale_chunks/remove_file_entries + the messages_fts
            # trigger (sqlite.py:1977 uses old.content).
            # Read the OLD *_seg values — 'delete' must be given exactly what
            # was indexed, and what was indexed is the segmented text.
            _old = self._conn.execute(
                "SELECT content_seg, heading_seg, source_file_seg "
                "FROM knowledge_chunks WHERE id = ?",
                (rowid,),
            ).fetchone()
            if _old is not None:
                self._conn.execute(
                    "INSERT INTO knowledge_fts(knowledge_fts, rowid, content_seg, heading_seg, source_file_seg) "
                    "VALUES('delete', ?, ?, ?, ?)",
                    (rowid, _old[0] or "", _old[1] or "", _old[2] or ""),
                )
            # Update the chunk
            self._conn.execute(
                "UPDATE knowledge_chunks SET heading = ?, content = ?, content_hash = ?, "
                "metadata = ?, content_seg = ?, heading_seg = ?, source_file_seg = ?, "
                "updated_at = datetime('now') "
                "WHERE id = ?",
                (heading, content, content_hash, metadata_json,
                 expand_cjk(content), expand_cjk(heading or ""),
                 expand_cjk(source_file), rowid),
            )
        else:
            cursor = self._conn.execute(
                "INSERT INTO knowledge_chunks (source_file, chunk_index, heading, content, "
                "content_hash, metadata, content_seg, heading_seg, source_file_seg) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (source_file, chunk_index, heading, content, content_hash, metadata_json,
                 expand_cjk(content), expand_cjk(heading or ""), expand_cjk(source_file)),
            )
            rowid = cursor.lastrowid

        # Insert FTS5 entry — the SEGMENTED text, matching what the index
        # declares and what every delete path will read back.
        self._conn.execute(
            "INSERT INTO knowledge_fts(rowid, content_seg, heading_seg, source_file_seg) "
            "VALUES(?, ?, ?, ?)",
            (rowid, expand_cjk(content), expand_cjk(heading or ""),
             expand_cjk(source_file)),
        )

        if commit:
            self._conn.commit()
        return rowid

    def get_existing_hashes(self, source_file: str) -> dict[int, str]:
        """Get content_hash for all chunks of a file. Returns {chunk_index: hash}."""
        rows = self._conn.execute(
            "SELECT chunk_index, content_hash FROM knowledge_chunks WHERE source_file = ?",
            (source_file,),
        ).fetchall()
        return {row[0]: row[1] for row in rows}

    def remove_stale_chunks(self, source_file: str, keep_indexes: set[int], *,
                            commit: bool = True) -> int:
        """Remove chunks not in keep_indexes. Returns count removed."""
        # Read the *_seg values: 'delete' reverses postings using the values it
        # is given, and the index holds segmented text.
        rows = self._conn.execute(
            "SELECT id, chunk_index, content_seg, heading_seg, source_file_seg "
            "FROM knowledge_chunks WHERE source_file = ?",
            (source_file,),
        ).fetchall()

        removed = 0
        for rowid, idx, content_seg, heading_seg, source_file_seg in rows:
            if idx not in keep_indexes:
                # Delete from FTS5 first
                self._conn.execute(
                    "INSERT INTO knowledge_fts(knowledge_fts, rowid, content_seg, heading_seg, source_file_seg) "
                    "VALUES('delete', ?, ?, ?, ?)",
                    (rowid, content_seg or "", heading_seg or "", source_file_seg or ""),
                )
                self._conn.execute("DELETE FROM knowledge_chunks WHERE id = ?", (rowid,))
                removed += 1

        if removed and commit:
            self._conn.commit()
        return removed

    def remove_file_entries(self, source_file: str) -> int:
        """Remove all chunks for a file. Returns count removed."""
        rows = self._conn.execute(
            "SELECT id, content_seg, heading_seg, source_file_seg "
            "FROM knowledge_chunks WHERE source_file = ?",
            (source_file,),
        ).fetchall()

        for rowid, content_seg, heading_seg, source_file_seg in rows:
            self._conn.execute(
                "INSERT INTO knowledge_fts(knowledge_fts, rowid, content_seg, heading_seg, source_file_seg) "
                "VALUES('delete', ?, ?, ?, ?)",
                (rowid, content_seg or "", heading_seg or "", source_file_seg or ""),
            )

        self._conn.execute(
            "DELETE FROM knowledge_chunks WHERE source_file = ?",
            (source_file,),
        )
        self._conn.commit()
        return len(rows)

    def remove_mount_chunks(self, mount_id: str) -> int:
        """Remove ALL chunks belonging to a library mount (source_file prefix
        ``mount:<id>/``). Returns count removed.

        A docs mount indexes its files, a code mount its documentation, under
        mount-namespaced keys (index_docs_mount / index_code_mount, library_mounts.py);
        on unmount, disable or a kind switch this clears them so recall never
        hits an orphan chunk of a deleted/moved mount. Mirrors remove_file_entries'
        FTS5 external-content delete, but scoped by LIKE-prefix (one mount → many
        source_file keys). The prefix is anchored + '/'-terminated so mount 'ab' can
        never match mount 'abc' (a bare 'mount:ab%' would)."""
        prefix = f"mount:{mount_id}/"
        rows = self._conn.execute(
            "SELECT id, content_seg, heading_seg, source_file_seg FROM knowledge_chunks "
            "WHERE source_file LIKE ? ESCAPE '\\'",
            (prefix.replace("%", "\\%").replace("_", "\\_") + "%",),
        ).fetchall()
        for rowid, content_seg, heading_seg, source_file_seg in rows:
            self._conn.execute(
                "INSERT INTO knowledge_fts(knowledge_fts, rowid, content_seg, heading_seg, source_file_seg) "
                "VALUES('delete', ?, ?, ?, ?)",
                (rowid, content_seg or "", heading_seg or "", source_file_seg or ""),
            )
        if rows:
            ids = [r[0] for r in rows]
            self._conn.executemany(
                "DELETE FROM knowledge_chunks WHERE id = ?", [(i,) for i in ids]
            )
            self._conn.commit()
        return len(rows)

    def _fts_is_healthy(self) -> bool:
        """Probe: does the FTS5 index answer a ranked query without a malformed/
        corrupt error? Returns False on DatabaseError (the corruption signal),
        True otherwise. Used by the maintenance layer (NOT the read path) to
        decide whether to repair. A no-data index is still 'healthy'.

        CRITICAL: the probe term must EXIST in the index so the query actually
        traverses the (possibly-corrupt) posting lists + rank structure. A
        no-match term short-circuits before touching them and would report a
        corrupt index as healthy (observed run_1d198980). So derive the probe
        term from a real stored chunk; if the store is empty, it is trivially
        healthy.
        """
        row = self._conn.execute(
            "SELECT content FROM knowledge_chunks "
            "WHERE content IS NOT NULL AND length(content) > 0 LIMIT 1"
        ).fetchone()
        if row is None:
            return True  # empty index — nothing to corrupt
        # First alphanumeric token of a real chunk → guaranteed to exist.
        # Deliberately NOT CJK-expanded: the probe picks an ASCII-only token,
        # which expansion passes through verbatim, so expanding here would add
        # nothing and could mask a genuine malformed-index signal.
        import re as _re
        m = _re.search(r"[A-Za-z0-9]{3,}", row[0])
        probe = m.group(0) if m else None
        if probe is None:
            return True
        try:
            self._conn.execute(
                "SELECT kc.id FROM knowledge_fts fts "
                "JOIN knowledge_chunks kc ON kc.id = fts.rowid "
                'WHERE knowledge_fts MATCH ? ORDER BY rank LIMIT 1',
                (f'"{probe}"',),
            ).fetchall()
            return True
        except sqlite3.DatabaseError:
            return False

    def repair_fts_index(self) -> None:
        """Repair the external-content FTS5 index from knowledge_chunks.

        Zero data loss — the content lives in knowledge_chunks; the FTS index
        carries no unique data.

        ``'rebuild'`` is SAFE here and needs no CJK special-casing: it re-derives
        from the content source, which is the segmented ``*_seg`` columns, so the
        expansion survives a repair. That is the whole reason the index points at
        those columns rather than holding expanded text over a raw source — under
        the raw-source shape a repair would silently un-fix CJK search. Two-tier:
          1. ``'rebuild'`` re-derives the index in place (fast, fixes a stale /
             mildly-desynced index).
          2. If 'rebuild' ITSELF raises malformed (the shadow tables are
             corrupt enough that even rebuild can't read them), DROP + recreate
             the virtual table and rebuild fresh — the nuclear option that
             always works because the source data is external.
        MUST be called from the maintenance layer (context_health_hook), not the
        recall read path — it takes a write lock + re-tokenizes every chunk.
        Every file is read again at the next sync (``_forget_files``).
        See run_1d198980.
        """
        try:
            self._conn.execute("INSERT INTO knowledge_fts(knowledge_fts) VALUES('rebuild')")
            self._forget_files()
            self._conn.commit()
            return
        except sqlite3.DatabaseError as exc:
            # Only escalate to the destructive DROP path on genuine corruption.
            # A transient lock / disk error must NOT trigger a nuclear rebuild
            # (Gate-2 hardening): re-raise anything that isn't a malformed/corrupt
            # signal so the caller (best-effort health hook) logs + retries later.
            msg = str(exc).lower()
            if "malformed" not in msg and "corrupt" not in msg:
                raise
            self._conn.rollback()
        # Shadow tables too corrupt for in-place rebuild — drop & recreate, all
        # inside one transaction so a mid-repair crash cannot leave the table
        # missing (it rolls back to the old — still-corrupt but present — table,
        # which the next health-hook pass re-probes and repairs).
        self._conn.execute("BEGIN")
        try:
            self._conn.execute("DROP TABLE IF EXISTS knowledge_fts")
            self._conn.execute("""
                CREATE VIRTUAL TABLE knowledge_fts USING fts5(
                    content_seg, heading_seg, source_file_seg,
                    content=knowledge_chunks, content_rowid=id
                )
            """)
            self._conn.execute("INSERT INTO knowledge_fts(knowledge_fts) VALUES('rebuild')")
            self._forget_files()
            self._conn.commit()
        except Exception:
            self._conn.rollback()
            raise

    @staticmethod
    def _scope_clause(bind_project: Optional[str]) -> tuple[str, tuple]:
        """The SQL filter that keeps ``bind:`` chunks to their own project.

        ``bind_project=None`` (every caller that does not name a project) excludes all
        ``bind:`` chunks; a project name returns ONLY that project's. Applied in SQL,
        before ``LIMIT``, so excluded chunks never take a result slot. ``substr`` rather
        than ``LIKE``: a project name may contain ``_`` or ``%``.
        """
        if bind_project is None:
            n = len(BIND_KEY_PREFIX)
            return f"AND substr(kc.source_file, 1, {n}) != ? ", (BIND_KEY_PREFIX,)
        prefix = bind_key_prefix(bind_project)
        return "AND substr(kc.source_file, 1, ?) = ? ", (len(prefix), prefix)

    def has_bind_chunks(self, project: str) -> bool:
        """Whether *project* has any repo document indexed — a range query on the
        source_file index (well under a millisecond), so recall can skip a scoped
        full-text search for the projects that have none."""
        prefix = bind_key_prefix(project)
        upper = prefix[:-1] + chr(ord("/") + 1)
        row = self._conn.execute(
            "SELECT 1 FROM knowledge_chunks WHERE source_file >= ? AND source_file < ? LIMIT 1",
            (prefix, upper)).fetchone()
        return row is not None

    def fts5_search(
        self,
        query: str,
        limit: int = 20,
        bind_project: Optional[str] = None,
    ) -> list[dict]:
        """Full-text search via FTS5. Returns chunks ranked by relevance.

        Without *bind_project* the result never holds a ``bind:`` chunk; with it, the
        result holds only that project's repo documents (``_scope_clause``).
        """
        if not query or not query.strip():
            return []

        # Escape special FTS5 characters and build query
        # Strip FTS5 operators and escape quotes/parens to prevent OperationalError.
        # Also strip FTS5 boolean keywords (NEAR, NOT, AND, OR) which would be
        # interpreted as operators if passed unquoted.
        _FTS5_KEYWORDS = {"AND", "OR", "NOT", "NEAR"}
        clean_words = []
        for word in query.split():
            if not word or word.startswith(("-", "+", "*")):
                continue
            # Strip FTS5 special chars: " ( ) { } ^
            cleaned = re.sub(r'["\(\)\{\}\^]', '', word)
            if cleaned and cleaned.upper() not in _FTS5_KEYWORDS:
                clean_words.append(cleaned)
        if not clean_words:
            return []
        # Use OR semantics: queries are typically focus keywords where
        # ANY matching term is relevant. AND is too restrictive —
        # "daemon crash SIGKILL OOM" matches zero chunks with AND but
        # 356 with OR. FTS5 rank still boosts chunks matching more terms.
        # Quote-wrap each term to prevent any residual operator interpretation.
        # CJK-aware: a Chinese term must be searched as the AND of its bigrams,
        # because that is how it was indexed. Falls back to the plain quoted-OR
        # form when the text has no CJK, so English behaviour is unchanged.
        clean_query = expand_cjk_query(" ".join(clean_words))
        if not clean_query:
            return []

        scope_sql, scope_args = self._scope_clause(bind_project)
        try:
            rows = self._conn.execute(
                "SELECT kc.id, kc.source_file, kc.chunk_index, kc.heading, kc.content, "
                "rank "
                "FROM knowledge_fts fts "
                "JOIN knowledge_chunks kc ON kc.id = fts.rowid "
                "WHERE knowledge_fts MATCH ? "
                + scope_sql +
                "ORDER BY rank "
                "LIMIT ?",
                (clean_query, *scope_args, limit),
            ).fetchall()
        except sqlite3.OperationalError:
            # FTS5 query syntax error — fall back to simpler query
            logger.debug("FTS5 query failed for '%s', trying individual terms", query)
            return self._fts5_fallback_search(query, limit, bind_project)

        return [
            {
                "id": row[0],
                "source_file": row[1],
                "chunk_index": row[2],
                "heading": row[3],
                "content": row[4],
                "fts_rank": row[5],
            }
            for row in rows
        ]

    def _fts5_fallback_search(self, query: str, limit: int,
                              bind_project: Optional[str] = None) -> list[dict]:
        """Fallback: search each word with OR."""
        # len>2 would drop every 2-char CJK word (the most common Chinese word
        # length), so keep any term that survives CJK-aware tokenization.
        words = [w for w in query.split() if len(w) > 2 or _CJK_RE.search(w)]
        if not words:
            return []

        or_query = expand_cjk_query(" ".join(words))
        if not or_query:
            return []
        scope_sql, scope_args = self._scope_clause(bind_project)
        try:
            rows = self._conn.execute(
                "SELECT kc.id, kc.source_file, kc.chunk_index, kc.heading, kc.content, "
                "rank "
                "FROM knowledge_fts fts "
                "JOIN knowledge_chunks kc ON kc.id = fts.rowid "
                "WHERE knowledge_fts MATCH ? "
                + scope_sql +
                "ORDER BY rank "
                "LIMIT ?",
                (or_query, *scope_args, limit),
            ).fetchall()
            return [
                {
                    "id": row[0],
                    "source_file": row[1],
                    "chunk_index": row[2],
                    "heading": row[3],
                    "content": row[4],
                    "fts_rank": row[5],
                }
                for row in rows
            ]
        except sqlite3.OperationalError:
            return []

    def get_indexed_files(self) -> set[str]:
        """Return the set of source_files currently indexed."""
        rows = self._conn.execute(
            "SELECT DISTINCT source_file FROM knowledge_chunks"
        ).fetchall()
        return {row[0] for row in rows}


# ── Shared delta-sync under a key prefix ─────────────────────────────


def index_text_items(store: "KnowledgeStore", key_prefix: str, items) -> dict:
    """Delta-sync ``(rel, text)`` pairs into *store* under ``key_prefix + rel``.

    The one indexer for every namespace that is not Knowledge/ (a Library docs mount,
    a project's repo documents). Per file: chunk with ``chunk_markdown``, write only
    the chunks whose hash changed, drop chunk indexes that no longer exist. Then every
    key under *key_prefix* not seen this pass is removed (the file is gone). A file
    whose text yields no chunk is not "seen", so its old chunks are removed too.

    A text of ``None`` keeps the file's chunks as they are (the caller knows it is
    unchanged and reading it again costs). *items* may be a generator: one file's text
    is held at a time. Returns
    ``{"written": chunks written, "files": content-bearing files, "removed": files
    pruned}``.
    """
    if not key_prefix or not key_prefix.endswith("/"):
        raise ValueError(f"key_prefix must end with '/': {key_prefix!r}")
    written = 0
    seen: set[str] = set()
    for rel, content in items:
        source_file = f"{key_prefix}{rel}"
        if content is None:
            # the caller knows the file is unchanged: its chunks stand, if it has any
            if store.get_existing_hashes(source_file):
                seen.add(source_file)
            continue
        chunks = chunk_markdown(content or "", source_file)
        if not chunks:
            continue
        seen.add(source_file)
        existing = store.get_existing_hashes(source_file)
        keep: set[int] = set()
        for chunk in chunks:
            idx = chunk["chunk_index"]
            keep.add(idx)
            if existing.get(idx) == chunk["content_hash"]:
                continue
            store.upsert_chunk(source_file=source_file, chunk_index=idx,
                               heading=chunk.get("heading"), content=chunk["content"],
                               content_hash=chunk["content_hash"])
            written += 1
        store.remove_stale_chunks(source_file, keep)
    removed = 0
    for old_key in store.get_indexed_files():
        if old_key.startswith(key_prefix) and old_key not in seen:
            store.remove_file_entries(old_key)
            removed += 1
    return {"written": written, "files": len(seen), "removed": removed}


# ── Top-level sync ────────────────────────────────────────────────────


def _write_file_chunks(store: "KnowledgeStore", source_file: str,
                       chunks: list[dict]) -> tuple[int, int, int]:
    """Make *source_file*'s rows exactly *chunks*, writing only what differs by content
    hash. ``(added, skipped, removed)``. In the caller's transaction: no commit."""
    existing = store.get_existing_hashes(source_file)
    keep: set[int] = set()
    added = skipped = 0
    for chunk in chunks:
        index = int(chunk["chunk_index"])
        keep.add(index)
        if existing.get(index) == chunk["content_hash"]:
            skipped += 1
            continue
        store.upsert_chunk(source_file=source_file, chunk_index=index,
                           heading=chunk.get("heading"), content=chunk["content"],
                           content_hash=chunk["content_hash"], commit=False)
        added += 1
    return added, skipped, store.remove_stale_chunks(source_file, keep, commit=False)


def sync_knowledge_index(
    store: "KnowledgeStore",
    knowledge_dir: Path,
    deadline: Optional[float] = None,
) -> dict:
    """Scan Knowledge/ directory, chunk, and delta-sync to the FTS5 store.

    Recall is pure FTS5+BM25 (the vector leg was removed 2026-08-14), so this
    is keyword-index-only — no embedding step.

    A file is read only when its stat (``_file_stamp``) is not the one recorded when its
    chunks were last written in full, or when fewer or more chunks than recorded are
    there; what is read is compared by content hash, chunk by chunk. A file's chunks and
    that record are one transaction.

    Args:
        store: KnowledgeStore instance (tables must be ensured).
        knowledge_dir: Path to Knowledge/ directory.
        deadline: Optional ``time.monotonic()`` wall-clock deadline. On a large
            changeset (first full index) this can overrun the caller's
            executor timeout, recording a spurious hook "timeout". When given,
            the per-file loop stops cleanly once the deadline passes, leaving
            the remaining files for the next session — the delta-sync is
            content_hash based, so deferral is safe and self-healing. The
            ``deferred`` stat reports how many files were skipped this way.

    Returns:
        Stats dict: files_scanned (looked at, read or not), chunks_added,
        chunks_skipped (unchanged, those of an unread file included),
        chunks_removed, files_removed, deferred.
    """
    stats = {
        "files_scanned": 0,
        "chunks_added": 0,
        "chunks_skipped": 0,
        "chunks_removed": 0,
        "files_removed": 0,
        "deferred": 0,
    }

    if not knowledge_dir.is_dir():
        return stats

    # Scan all .md files
    current_files: dict[str, Path] = {}  # relative_path → full_path
    for subdir in sorted(knowledge_dir.iterdir()):
        if not subdir.is_dir() or subdir.name in _SKIP_DIRS:
            continue
        for md_file in sorted(subdir.rglob("*.md")):
            if not md_file.is_file():
                continue
            # Skip job/signal flow-log subdirs nested under Archives (or anywhere):
            # they are time-series dumps, not memory (design §5.8). Check every
            # path part so e.g. Archives/JobResults-2026Q1/*.md is excluded.
            rel_to_sub = md_file.relative_to(subdir)
            parts = (subdir.name, *rel_to_sub.parts[:-1])
            if any(
                p in _SKIP_NESTED_DIRS or p.startswith(_SKIP_NESTED_PREFIXES)
                for p in parts
            ):
                continue
            # files a Hive run brought back (core/hive_files): deliverables on disk,
            # not knowledge -- what a Hive wrote reaches recall only through CDF
            from core.hive_files import is_returned
            if is_returned(parts):
                continue
            rel_path = f"{subdir.name}/{rel_to_sub}"
            current_files[rel_path] = md_file

    # ── Privacy-partition coverage (CYCLE 1' → widened STEP2): ALL cognitive
    # archives (MEMORY-archive*, EVOLUTION-archive*, …) live in the gitignored
    # .context/ (a SIBLING of Knowledge/), NOT in git-tracked Knowledge/Archives/.
    # Index them here so recall still reaches archived cognition after it moves out
    # of Knowledge/. The guiding principle (SwarmAI TECH.md § Architecture, "活/冷
    # 二分"): ACTIVE files (MEMORY.md / EVOLUTION.md / USER.md / STEERING.md /
    # TOOLS.md) are FULL-INJECTED into the system prompt → never FTS5-indexed;
    # every .context/ *-archive*.md (cold) → recall (FTS5+BM25).
    #
    # STRICT ALLOWLIST via the '*-archive*.md' glob: the '-archive' infix
    # FAIL-CLOSED-excludes the active docs (MEMORY.md/EVOLUTION.md/USER.md have no
    # '-archive' infix), so no active private doc can ever match. This is a
    # domain-neutral rule — a new archive family (e.g. a future KNOWLEDGE-archive)
    # is covered automatically, no code change.
    #
    # rel_path uses a DISTINCT ".context/Archives/" prefix — NOT a bare "Archives/".
    # A bare prefix would COLLIDE with a legacy Knowledge/Archives/MEMORY-archive-
    # YYYY-MM.md of the same basename (both map to the same current_files key → the
    # second insert silently drops the first from the index + causes chunk-thrash).
    # The synthetic prefix still contains the literal "Archives" so recall
    # source_file semantics + the "Archives in source_file"
    # invariant hold, while keeping the two physical files' keys disjoint.
    context_dir = knowledge_dir.parent / ".context"
    if context_dir.is_dir():
        for arch in sorted(context_dir.glob("*-archive*.md")):
            if arch.is_file():
                current_files[f".context/Archives/{arch.name}"] = arch

    # Remove entries for deleted files.
    # CRITICAL (run_3f837bdd Gate-2): library-MOUNT chunks live in this SAME store
    # under 'mount:<id>/…' keys (index_docs_mount, index_code_mount's documentation
    # pass), but they are NOT in this Knowledge/
    # scan's current_files — so a naive prune would treat EVERY mount chunk as a
    # deleted file and wipe it on every session's health-hook sync, silently killing
    # recall for all mounted dirs. Mount keys are owned by the two mount indexers /
    # delete_mount (their own delta-sync + unmount cleanup); this Knowledge/ sync must
    # NOT touch them. The same holds for a project's repo documents under 'bind:'
    # (brain_bootstrap.doc_index). Scope the prune to Knowledge/ keys.
    stored = store.chunk_counts()
    indexed_files = {f for f in stored if not f.startswith(FOREIGN_KEY_PREFIXES)}
    for old_file in indexed_files - set(current_files.keys()):
        store.remove_file_entries(old_file)
        stats["files_removed"] += 1
    store.forget_files_except(set(current_files))
    indexed = store.indexed_file_stamps()

    # Process each file
    for rel_path, full_path in current_files.items():
        # Wall-clock budget: stop before the caller's executor timeout fires.
        # Checked at the top of the loop (before the per-chunk embed, the
        # expensive part) so we never start a file we can't afford. Remaining
        # files carry to the next session (delta-sync is content_hash based).
        if deadline is not None and time.monotonic() > deadline:
            stats["deferred"] = len(current_files) - stats["files_scanned"]
            break

        stats["files_scanned"] += 1

        # Both before the read: a change during it leaves a stat that is not this one.
        before = time.time_ns()
        try:
            st = full_path.stat()
        except OSError:
            continue
        stamp = _file_stamp(st)
        if indexed.get(rel_path) == (stamp, stored.get(rel_path, 0)):
            stats["chunks_skipped"] += stored.get(rel_path, 0)
            continue

        try:
            content = full_path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue

        try:
            chunks = _cdf_chunks_for_file(full_path, rel_path, content)
        except ValueError:          # parse_units refused the file: index it by heading
            chunks = chunk_markdown(content, rel_path)
        settled = max(st.st_mtime_ns, st.st_ctime_ns) < before - _RACY_NS
        try:
            # The write lock before the hashes are read: a writer that read an older text
            # (``sync_knowledge_file``) could else commit it between them and the record,
            # which would then call that text current for good.
            store._conn.execute("BEGIN IMMEDIATE")
            added, skipped, removed = _write_file_chunks(store, rel_path, chunks)
            if settled:
                store.mark_file_indexed(rel_path, stamp, len(chunks))
            store._conn.commit()
        except BaseException:
            store._conn.rollback()
            raise
        stats["chunks_added"] += added
        stats["chunks_skipped"] += skipped
        stats["chunks_removed"] += removed

    return stats


_CDF_MULTI_PREFIXES = ("Library/Links/", "Learned/domains/", "Learned/repos/", "Learned/_common/")


def is_cdf_multi_unit(source_file: str, content: str) -> bool:
    """Is this Knowledge file a CDF multi-entry file, recalled one entry at a time?

    The CDF-owned folders, and any file CDF wrote entries into (a ``<!-- cand:`` marker):
    the General Brain's ``Library/<subject>.md`` documents. Chunked by heading, one hit
    would be a whole section of many entries. The one predicate both index writers
    (``sync_knowledge_index``, ``sync_knowledge_file``) and the recall hit shape use."""
    return source_file.startswith(_CDF_MULTI_PREFIXES) or "<!-- cand:" in content


def _cdf_chunks_for_file(path: Path, source_file: str, content: str) -> list[dict]:
    """Chunk CDF multi-unit files by parse_units boundaries; other files by heading."""
    if not is_cdf_multi_unit(source_file, content):
        return chunk_markdown(content, source_file)
    from core.ingestion.units import parse_units

    chunks = []
    root_index = max(0, len(Path(source_file).parts) - 1)
    for index, unit in enumerate(parse_units(path, root=path.parents[root_index])):
        text = unit.text
        chunks.append({
            "source_file": source_file,
            "chunk_index": index,
            "heading": unit.section or unit.title,
            "content": text,
            "content_hash": hashlib.sha256(text.encode("utf-8")).hexdigest(),
        })
    return chunks


def sync_knowledge_file(path: Path | str) -> dict[str, int]:
    """Transactionally replace the derived index rows for one Knowledge file."""
    from config import get_app_data_dir, get_swarmws
    from core.vec_db import open_vec_db

    target = Path(path).resolve(strict=False)
    knowledge = (Path(get_swarmws()) / "Knowledge").resolve(strict=False)
    try:
        source_file = target.relative_to(knowledge).as_posix()
    except ValueError as exc:
        raise ValueError("knowledge file must be under Knowledge/") from exc
    content = target.read_text(encoding="utf-8") if target.is_file() else ""
    chunks = _cdf_chunks_for_file(target, source_file, content) if target.is_file() else []
    db_path = Path(get_app_data_dir()) / "data.db"
    with open_vec_db(db_path) as conn:
        store = KnowledgeStore(conn)
        store.ensure_tables()
        conn.execute("BEGIN IMMEDIATE")
        try:
            added, skipped, removed = _write_file_chunks(store, source_file, chunks)
            conn.commit()
        except BaseException:
            conn.rollback()
            raise
    return {"chunks_added": added, "chunks_skipped": skipped,
            "chunks_removed": removed}
