"""Session Recall — FTS5-based full-text search across session messages.

Enables searching past conversations by topic and returning contextual
message windows around matches. Uses SQLite FTS5 for efficient full-text
indexing with automatic sync via triggers.

The FTS5 virtual table and sync triggers are created by the DB migration
in ``database/sqlite.py``.  This module only *verifies* the table exists
at init time and performs read-only searches.  Connections are opened with
WAL mode and busy_timeout to match the main DB layer's settings.

Key public symbols:

- ``SessionRecall``  — Search + recall engine.
- ``SessionMatch``   — Per-session match result.
- ``RecallResult``   — Overall search result.
- ``session_naming`` — The session whose messages name one output most.
"""
from __future__ import annotations

import contextlib
import logging
import re
import sqlite3
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path

from core.cjk_index import expand_cjk, expand_cjk_query

logger = logging.getLogger(__name__)

# Upper bound on FTS rows fetched by search() (run_78bd708f). WITHOUT this, a broad
# multi-word query OR-joins its terms and matches tens of thousands of rows in the
# messages table (measured: 41K rows / 8.6s on a 284K-message DB), which are all
# fetchall()-ed and grouped in Python, so one recall took seconds. SQLite early-terminates the
# `ORDER BY fts.rank LIMIT N` sort with a top-N heap, so this returns the GLOBAL
# top-N-by-BM25-rank rows (verified: full[:N] == limited(N)). N=500 keeps the
# rank-primary top sessions identical to the unbounded result on real queries
# (verified stable across N=200..1000) while dropping the worst query 8.6s→<0.6s.
_SEARCH_ROW_LIMIT = 500


@dataclass
class SessionMatch:
    session_id: str
    date: str           # from created_at
    match_count: int
    key_messages: list[dict] = field(default_factory=list)  # [{role, content, created_at}]


@dataclass
class RecallResult:
    query: str
    sessions: list[SessionMatch] = field(default_factory=list)
    # Count of matched rows CONSIDERED for ranking — capped at _SEARCH_ROW_LIMIT
    # (run_78bd708f), so for a very broad query this is the top-N-by-rank count, not
    # the true grand total. No production consumer relies on it as an exact total.
    total_matches: int = 0


# the "N more matching messages ... not shown" line of a session hit, at most
_REST_LINE_MAX = 110


class SessionRecall:
    """FTS5-based session search and recall engine."""

    def __init__(self, db_path: Path) -> None:
        self._db_path = db_path
        self._verify_fts()

    def _open_conn(self) -> sqlite3.Connection:
        """Open a connection with WAL mode and busy_timeout matching the main DB layer."""
        conn = sqlite3.connect(str(self._db_path))
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA busy_timeout=5000")
        return conn

    def _verify_fts(self) -> None:
        """Verify that the FTS5 virtual table exists (created by DB migration).

        Does NOT recreate the table or triggers — that is the responsibility
        of ``database/sqlite.py``.  Logs a warning if the table is missing
        so callers know search will return empty results.
        """
        conn = self._open_conn()
        try:
            row = conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name='messages_fts'"
            ).fetchone()
            if row is None:
                logger.warning(
                    "messages_fts table not found — session recall search "
                    "will return empty results until the DB migration runs"
                )
        except Exception as exc:
            logger.error("Failed to verify FTS5 table: %s", exc)
        finally:
            conn.close()

    def search(self, query: str, max_sessions: int = 3,
               exclude_session_id: str | None = None) -> RecallResult:
        """Search messages using FTS5 and return grouped results.

        1. FTS5 search for matching rowids
        2. Join with messages table for session_id only: most matched rows
           belong to sessions that are not chosen
        3. Group by session_id
        4. Take top max_sessions by best match (then by match count)
        5. For each session: load the text messages around each match

        ``exclude_session_id``: the session asking. Its own first message is
        persisted before recall runs and contains every query term, so without
        this the asking session recalls itself as the best match.
        """
        conn = self._open_conn()
        conn.row_factory = sqlite3.Row
        try:
            # OR-join per-quoted-term so a multi-word query recalls sessions
            # matching ANY term, ranked by BM25 (fts.rank). Wrapping the whole
            # query as ONE phrase required all words verbatim+adjacent → near-0
            # recall for multi-word queries (R3, run_c730a9c0). Each term stays
            # individually quoted so an FTS5 keyword term (OR/NEAR/NOT) is a
            # phrase-literal, never an operator (injection-safe). Single term →
            # OR-of-one → identical to the old single-term behavior.
            # CJK-aware (run_4ed75215): messages_fts indexes the SEGMENTED
            # column, so a Chinese term must be searched as the AND of its
            # bigrams. expand_cjk_query keeps the same per-term quoting, so an
            # FTS5 keyword arriving in user text stays a phrase literal.
            # Cap term COUNT here as `search_session_list` already does: each term
            # adds an OR-clause, so an enormous query builds an enormous MATCH
            # expression whose cost scales with terms x matching rows. (Per-term
            # LENGTH is capped inside expand_cjk_query.) The HTTP route limits the
            # query string, but internal callers reach this directly.
            _terms = [t for t in query.split() if t][:32]
            if _terms:
                safe_query = expand_cjk_query(" ".join(_terms))
            else:
                safe_query = expand_cjk_query(query)
            if not safe_query:
                return RecallResult(query=query, sessions=[], total_matches=0)

            # One snapshot for the match query and the reads around each match: a
            # row re-stamped in between (session_pending.restamp_steer) would
            # otherwise be missed or shown twice. Ends with the connection.
            conn.execute("BEGIN")

            # Step 1-2: FTS5 search joined with messages.
            # Root-1 SSOT Phase 2: the FTS insert trigger indexes ALL message
            # rows including unsent pending ones (sent=0). This raw JOIN bypasses
            # the SQLiteMessagesTable chokepoint, so it MUST filter sent != 0
            # itself — otherwise a queued-but-undelivered message phantom-injects
            # into recall context (P3). Treat NULL as sent (pre-v6 rows).
            # LIMIT is mandatory (run_78bd708f): it bounds the fetch to the global
            # top-N by fts.rank (BM25), so a broad query can't fetchall() 40K+ rows
            # and blow the recall disaster-timeout cap. It is quality-preserving ONLY
            # in combination with the rank-primary _session_relevance below — the
            # surfaced session is the one owning the best-BM25 message, which a
            # top-N-by-rank LIMIT is guaranteed to keep.
            # No created_at here: it is stored after content, so reading it walks
            # through all of a large row's content too.
            rows = conn.execute("""
                SELECT m.rowid as msg_rowid, m.session_id, fts.rank as fts_rank
                FROM messages_fts fts
                JOIN messages m ON m.rowid = fts.rowid
                WHERE messages_fts MATCH ?
                  AND (m.sent IS NULL OR m.sent != 0)
                  AND m.session_id != ?
                ORDER BY fts.rank
                LIMIT ?
            """, (safe_query, exclude_session_id or "", _SEARCH_ROW_LIMIT)).fetchall()

            if not rows:
                return RecallResult(query=query, sessions=[], total_matches=0)

            # Step 3: Group by session_id. Carry each match's fts.rank so session
            # scoring can be rank-primary (the best/min rank per session decides
            # ordering, which makes the LIMIT above quality-preserving).
            session_matches: dict[str, list[dict]] = {}
            for row in rows:
                sid = row["session_id"]
                session_matches.setdefault(sid, []).append({
                    "rowid": row["msg_rowid"],
                    "rank": row["fts_rank"],
                })

            total_matches = len(rows)

            # Step 4: Rank sessions RANK-PRIMARY (run_78bd708f).
            #
            # Primary key: the session's best (min) fts.rank — i.e. the strongest
            # BM25 match it owns. Tiebreak: match density (capped). This REPLACES the
            # old density*0.4 + recency*0.35 + richness*0.25 formula for two reasons:
            #
            #  1. Quality-preservation under LIMIT: the top session is the one owning
            #     the globally-best-ranked message, and `ORDER BY fts.rank LIMIT N`
            #     keeps exactly the top-N-by-rank rows — so that deciding message is
            #     never dropped. A density/recency-weighted score depends on ALL of a
            #     session's matched rows, which the LIMIT truncates → its top session
            #     shifts with N (measured). rank-primary top sessions are stable
            #     across N (verified on real queries).
            #  2. It fixes a latent bug: density-primary let a verbose session with
            #     many mediocre mentions outrank a session with one excellent hit
            #     (the best-BM25 message's session was not even in the old top-5).
            #
            # Recency is INTENTIONALLY dropped: it is incompatible with (1) — a
            # recency term reintroduces a full-row-set dependency that breaks LIMIT
            # preservation — and BM25 rank is already the relevance signal a topic
            # recall wants. Sessions are keyed by min-rank; near-ties in relevance
            # fall back to density, not age.

            def _session_relevance(item: tuple[str, list[dict]]) -> tuple[float, float]:
                sid, matches = item
                # fts.rank is negative (more negative = better BM25 match). Negate so
                # a LARGER key = MORE relevant, consistent with reverse=True sort.
                ranks = [m.get("rank", 0.0) for m in matches]
                best_rank = min(ranks) if ranks else 0.0
                relevance = -best_rank
                density = min(len(matches), 10) / 10.0  # tiebreak only
                return (relevance, density)

            top_sessions = sorted(
                session_matches.items(),
                key=_session_relevance,
                reverse=True,
            )[:max_sessions]

            # Step 5: Load context window around each match
            results: list[SessionMatch] = []
            for session_id, matches in top_sessions:
                rowids = [m["rowid"] for m in matches]
                created = {r["rowid"]: r["created_at"] for r in conn.execute(
                    "SELECT rowid, created_at FROM messages WHERE rowid IN "
                    f"({','.join('?' * len(rowids))})", rowids)}
                # Get the date from the first match
                match_date = created[rowids[0]][:10]

                # Load context: the text messages around each match
                key_messages = self._load_context_window(
                    conn, session_id, [(created[rid], rid) for rid in rowids])

                results.append(SessionMatch(
                    session_id=session_id,
                    date=match_date,
                    match_count=len(matches),
                    key_messages=key_messages,
                ))

            return RecallResult(
                query=query,
                sessions=results,
                total_matches=total_matches,
            )
        except Exception as exc:
            logger.error("Session recall search failed: %s", exc)
            return RecallResult(query=query, sessions=[], total_matches=0)
        finally:
            conn.close()

    def search_session_list(
        self,
        query: str,
        limit: int = 50,
        workspace_id: str | None = None,
    ) -> list[dict]:
        """FTS-search message CONTENT and return a de-duplicated SESSION list.

        This is the History-overlay backend (``GET /api/search/sessions``). Unlike
        ``search()`` — which is tuned for recall injection (top-3 sessions,
        context windows) — this returns a flat list of session *display rows*
        (id/agent_id/title/created_at/last_accessed) suitable for the History UI.

        Key contract (distinct from ``search()``):
        - **Content search:** matches a word inside a message BODY, so a session
          whose *title* doesn't contain the term still surfaces.
        - **De-duplicated per session:** ``GROUP BY s.id`` collapses a session's N
          matching messages to ONE row, ordered by the session's best (MIN) BM25
          rank. (A ``SELECT DISTINCT ... ORDER BY fts.rank`` would emit dup rows —
          the message-level rank is not in the DISTINCT key.)
        - **Unsent drafts excluded:** ``(m.sent IS NULL OR m.sent != 0)`` — the same
          P3 phantom-injection guard ``search()`` applies; a queued-but-undelivered
          message must never surface a session.
        - **Scope:** ``workspace_id=None`` is app-wide (matches the workspace-blind
          ``list_sessions`` the empty-query fallback view uses, so search never
          hides a session the fallback shows); a ``workspace_id`` scopes to it.

        Returns ``[]`` for a blank query (the frontend falls back to its grouped
        session list) and on any error (fail-safe, like ``search()``).
        """
        # Cap term count (defense-in-depth): each term adds an FTS OR-clause, so an
        # enormous query would build a huge MATCH expression whose cost scales with
        # terms × matching rows. 32 terms is far beyond any real search intent.
        _terms = [t for t in query.split() if t][:32]
        if not _terms:
            return []
        # Internal hard cap (defense-in-depth): the router clamps to 1..100, but a
        # direct internal caller shouldn't be able to request an unbounded scan.
        limit = max(1, min(limit, 100))
        # Reuse search()'s OR-join, injection-safe term quoting: each term is a
        # phrase-literal, so an FTS5 keyword (OR/NEAR/NOT) can never act as an
        # operator. Single term → OR-of-one → identical to a plain phrase search.
        safe_query = expand_cjk_query(" ".join(_terms))
        if not safe_query:
            return []

        conn = self._open_conn()
        conn.row_factory = sqlite3.Row
        try:
            # Bounded-scan shape (mirrors search()'s _SEARCH_ROW_LIMIT rationale,
            # session_recall.py top-of-file): an INNER subquery takes the global
            # BM25 top-N matching message rows via `ORDER BY fts.rank LIMIT`, which
            # SQLite satisfies with a top-N heap WITHOUT materializing every match.
            # We then GROUP BY session over that bounded set. This is required
            # because a bare `GROUP BY s.id ... ORDER BY MIN(rank) LIMIT` applies the
            # LIMIT only AFTER aggregation, forcing a full scan of every matching row
            # to compute per-session MIN — ~8.6s worst case on a large corpus, run on
            # every debounced keystroke. Quality-preserving for the SAME reason
            # search() is rank-primary: the surfaced session owns a globally-best-rank
            # message, which a top-N-by-rank cut is guaranteed to keep.
            sql = """
                SELECT sub.session_id AS id, s.agent_id, s.title,
                       s.created_at, s.last_accessed, MIN(sub.rank) AS best_rank
                FROM (
                    SELECT m.session_id AS session_id, fts.rank AS rank
                    FROM messages_fts fts
                    JOIN messages m ON m.rowid = fts.rowid
                    WHERE messages_fts MATCH ?
                      AND (m.sent IS NULL OR m.sent != 0)
                    ORDER BY fts.rank
                    LIMIT ?
                ) sub
                JOIN sessions s ON s.id = sub.session_id
            """
            params: list = [safe_query, _SEARCH_ROW_LIMIT]
            if workspace_id is not None:
                sql += " WHERE s.workspace_id = ?"
                params.append(workspace_id)
            sql += """
                GROUP BY sub.session_id
                ORDER BY best_rank
                LIMIT ?
            """
            params.append(limit)

            rows = conn.execute(sql, params).fetchall()
            return [
                {
                    "id": r["id"],
                    "agent_id": r["agent_id"],
                    "title": r["title"],
                    "created_at": r["created_at"],
                    "last_accessed": r["last_accessed"],
                }
                for r in rows
            ]
        except Exception as exc:
            logger.error("Session list search failed: %s", exc)
            return []
        finally:
            conn.close()

    @staticmethod
    def _walk(conn: sqlite3.Connection, session_id: str, key: tuple[str, int],
              back: bool) -> Iterator[sqlite3.Row]:
        """Yield a session's sent rows outward from *key*, a (created_at, rowid).

        Backward starts at *key* itself, forward right after it. Rows come off
        idx_messages_session_created one at a time as the caller asks for them,
        so a caller that stops early has read only what it took. The rows that
        share *key*'s timestamp are a seek of their own: SQLite cannot seek on
        ``(created_at, rowid) > (?, ?)`` past the first column, and would step
        through all of them.

        Root-1 SSOT Phase 2: unsent pending rows (sent=0) must never surface in
        recall (P3). Treat NULL as sent (pre-v6 rows).
        """
        cmp, order = ("<", "DESC") if back else (">", "ASC")
        same = f"created_at = ? AND rowid {cmp}{'=' if back else ''} ?"
        for where, args in ((same, key), (f"created_at {cmp} ?", key[:1])):
            yield from conn.execute(f"""
                SELECT rowid, role, content, created_at
                FROM messages
                WHERE session_id = ? AND {where}
                  AND (sent IS NULL OR sent != 0)
                ORDER BY created_at {order}, rowid {order}
            """, (session_id, *args))

    def _load_context_window(
        self,
        conn: sqlite3.Connection,
        session_id: str,
        match_keys: list[tuple[str, int]],
        window: int = 3,
    ) -> list[dict]:
        """Load the matched messages and ±window TEXT messages around each.

        *match_keys* are the matches' ``(created_at, rowid)``, which is also the
        order of a session's messages. ``content`` is returned as readable text
        (text blocks + tool summaries, core/message_search_text.py), not the
        stored JSON, and rows with no text (a lone tool_result, thinking) are
        skipped: they are most rows of an agent session and carry nothing a
        reader can use. The window counts text rows, so it spans real
        conversation turns.

        Reads outward from each match until its window is full, not the whole
        session (a long one is thousands of rows and megabytes of JSON). There is
        no cap on the rows without text in between: one would change the result.
        The matches are taken in order and a row that one match's window already
        read is not read again.
        """
        from core.message_search_text import message_search_text

        kept: list[dict] = []           # the result: text rows, in session order
        position: dict[int, int] = {}   # rowid -> index in kept
        read_to: tuple[str, int] | None = None  # last row the walks have covered

        def _keep(row: sqlite3.Row, text: str) -> None:
            position[row["rowid"]] = len(kept)
            kept.append({"role": row["role"], "content": text,
                         "created_at": row["created_at"]})

        for key in sorted(match_keys):
            if read_to is None or key > read_to:
                # Back from the match to its window's start, or to the rows an
                # earlier match already covered: those continue the window.
                before: list[tuple[sqlite3.Row, str]] = []
                for row in self._walk(conn, session_id, key, back=True):
                    if read_to is not None and (row["created_at"], row["rowid"]) <= read_to:
                        break
                    text = message_search_text(row["content"]).strip()
                    if not before and (row["rowid"] != key[1] or not text):
                        break  # the match is gone or has no text: nothing to show
                    if text:
                        before.append((row, text))
                        if len(before) > window:
                            break
                if not before:
                    continue
                for row, text in reversed(before):
                    _keep(row, text)
                read_to = key

            pos = position.get(key[1])
            if pos is None:
                continue  # already read, and it has no text
            missing = pos + window + 1 - len(kept)
            if missing <= 0:
                continue
            for row in self._walk(conn, session_id, read_to, back=False):
                read_to = (row["created_at"], row["rowid"])
                text = message_search_text(row["content"]).strip()
                if text:
                    _keep(row, text)
                    missing -= 1
                    if not missing:
                        break
        return kept

    def recall_about_hits(self, topic: str, max_sessions: int = 3, budget_chars: int = 3000,
                          exclude_session_id: str | None = None,
                          max_per_session: int | None = None) -> list[dict]:
        """One ``{"session_id", "date", "text", "matched"}`` per matched session.

        ``date`` is the YYYY-MM-DD of the session's best match, kept as a field
        so the relevance filter can judge age without parsing the text. The
        character budget is split across sessions (each at most *max_per_session*),
        and each session's ``text`` stays within its share: its matched messages
        WHOLE, best first, while they fit, then one line counting the rest -- a
        message is never cut (CDF first principle). ``matched`` holds every matched
        message whole, for the relevance gate only; it is never rendered.
        """
        result = self.search(topic, max_sessions=max_sessions,
                             exclude_session_id=exclude_session_id)
        if not result.sessions:
            return []

        # Rank a session's messages by how many query terms they contain. The
        # old ranking matched the WHOLE query as one phrase (which a multi-term
        # query never is), so it fell through to "longest message first".
        terms = [t.lower() for t in topic.split() if t]

        def _term_hits(content: str) -> int:
            low = content.lower()
            return sum(1 for t in terms if t in low)

        per_session = max(budget_chars // max(len(result.sessions), 1), 400)
        if max_per_session is not None:
            per_session = min(per_session, max_per_session)

        out: list[dict] = []

        for sess in result.sessions:
            ranked = sorted(
                (m for m in sess.key_messages if _term_hits(m.get("content", ""))),
                key=lambda m: (-_term_hits(m.get("content", "")), len(m.get("content", ""))),
            )
            if not ranked:
                continue
            # Each matched message WHOLE, best first, while they fit; the rest are
            # counted (CDF first principle: a message is never cut). ``matched`` is
            # every matched message's text, for the relevance gate, so a session
            # whose best message is too long to show is judged by what it said.
            from core.recall_filter import take_whole

            def _line(m: dict) -> str:
                return f"- {m.get('role', 'unknown').capitalize()}: {m.get('content', '')}"
            lines = [f"**{sess.date} · session {sess.session_id[:8]}**"]
            room = per_session - len(lines[0]) - _REST_LINE_MAX
            shown, rest = take_whole(ranked, room, lambda m: len(_line(m)) + 1)
            lines += [_line(m) for m in shown]
            if rest:
                lines.append(f"- ({len(rest)} more matching message"
                             f"{'' if len(rest) == 1 else 's'} in this session not shown, so "
                             f"that each one shown stays whole)")
            out.append({"session_id": sess.session_id, "date": sess.date,
                        "text": "\n".join(lines).strip(),
                        "matched": "\n".join(m.get("content", "") for m in ranked)})

        return out


# A session that merely talks about an output names it once or twice; the one that made it
# names it in the request, in its commands and in its report.
_NAMED_AT_LEAST = 3
_NAMING_ROW_LIMIT = 2000


def session_naming(db_path: Path, name: str) -> str | None:
    """The session whose delivered messages name *name* most (the later one on a tie), or
    None when no session names it at least ``_NAMED_AT_LEAST`` times.

    *name* is matched as one phrase (a file or folder name, a run id), never as separate
    words. Read-only; any error is None: the caller then starts a new chat.
    """
    phrase = expand_cjk(name).replace('"', " ").strip()
    if not phrase:
        return None
    try:
        with contextlib.closing(sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)) as conn:
            conn.execute("PRAGMA busy_timeout=5000")
            row = conn.execute(
                """
                SELECT m.session_id, COUNT(*) AS n
                FROM (SELECT rowid FROM messages_fts WHERE messages_fts MATCH ?
                      ORDER BY rowid DESC LIMIT ?) AS hit
                JOIN messages m ON m.rowid = hit.rowid
                JOIN sessions s ON s.id = m.session_id
                WHERE m.sent IS NULL OR m.sent != 0
                GROUP BY m.session_id
                ORDER BY n DESC, MAX(m.rowid) DESC
                LIMIT 1
                """,
                (f'"{phrase}"', _NAMING_ROW_LIMIT),
            ).fetchone()
    except sqlite3.Error as exc:
        logger.warning("session_naming failed: %s", exc)
        return None
    return row[0] if row and row[1] >= _NAMED_AT_LEAST else None
