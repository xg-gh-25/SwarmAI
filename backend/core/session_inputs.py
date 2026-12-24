"""Append-only provenance ledger for content entering a session.

- ``record_session_input`` stores one immutable input event and its evidence root.
- ``record_tool_result`` records untrusted tool text, the row's kind saying whether the
  result is explicitly third-party content, and a measurement only for the exit status
  of a Bash call of a declared check (``core.declared_checks``).
- ``third_party_tool`` says from a tool's name and input alone whether its result is
  explicitly third-party; ``tool_result_third_party`` reads it back for ledger rows.
- ``session_input_ids`` returns the persisted ledger carried into lifecycle hooks.
- ``user_authored_text`` verifies and returns only a person's authored message text
  (optionally only of one session); ``user_message_events`` lists a session's own
  messages, newest first; ``person_wrote_in`` says whether it has any.

Every tool result is registered the same way whatever its tool (root kind ``tool_text``,
trust ``external``). Nothing in a result's text is ever a measurement: a field named
``exit_code`` or ``passed`` in a WebFetch, an MCP result or an ``echo`` is text. The one
measured root a result adds is the exit status of a Bash call itself (its ``is_error``
flag, set by the CLI, with the call's command), when the command is a check a Brain
declares (``declared_checks.check_of``): ``measured_field`` under the ref
``<ref>#check:<check id>:<pass|fail>``. What the ledger adds is one fact, whether the result
is explicitly third-party content, read by ``provenance.lineage_origin``: the one
definition of whether a unit is ``cited_external``, which every CDF reader reads (its
basis, taint mark and UNTRUSTED fence, General Brain routing, TIMELINE placement, declared
overrides). The agent's own message is its own work only when no tool result before it in
its turn is third-party or of unknown origin (``input_origins``).
It is decided from the tool's name and, for a Read / Grep / Glob, the resolved path only:
WebFetch, WebSearch, any MCP tool (``mcp__*``), and a Read (or a search) of a path under
the workspace's ``Attachments/`` or the user's ``Downloads/``. A shell command is never
parsed: a Bash result is not explicitly third-party, nor is a sub-agent's (accepted
residual: a ``curl`` output, or a sub-agent's account of a page, can reach an event, which
is the extractor's own account of it; the sub-agent's own WebFetch result is recorded as
third-party). A tool the product does not know, or a Read whose path was not recorded,
cannot be told (None). The answer is kept in the row's kind (``TOOL_RESULT_KINDS``); a row
recorded without an answer keeps the kind ``tool_result`` and is told from the session
transcript's tool call, or not at all.
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
import uuid
from datetime import datetime, timezone
from typing import Any, Literal, Mapping, Sequence

from config import get_app_data_dir

Trust = Literal["user", "external", "agent", "measured"]


def _db_path():
    return get_app_data_dir() / "data.db"


def _canonical(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str)


def _root_kind(kind: str, trust: Trust) -> str:
    lowered = kind.lower()
    if trust == "measured" or lowered == "measured_field":
        return "measured_field"
    if "channel" in lowered:
        return "channel_message"
    if lowered in {"web", "web_document", "fetched_web"}:
        return "web_document"
    if trust == "user":
        return "user_message"
    return "tool_text"


def _record_one(session_id: str, kind: str, trust: Trust, content: Any, *,
                ref: str | None = None) -> str:
    if not session_id or not kind or trust not in {"user", "external", "agent", "measured"}:
        raise ValueError("session_id, kind, and a valid trust are required")
    raw = content if isinstance(content, str) else _canonical(content)
    event_id = f"input:{uuid.uuid4().hex}"
    content_hash = hashlib.sha256(raw.encode("utf-8", errors="surrogatepass")).hexdigest()
    root_kind = _root_kind(kind, trust)
    root_trust = trust if trust in {"user", "measured"} else "external"
    locator = str(ref or raw) if root_kind == "web_document" else f"{session_id}:{event_id}"
    from core.ingestion.api_v2 import register_root
    root_id = register_root(root_kind, locator, raw, root_trust)
    conn = sqlite3.connect(str(_db_path()), timeout=5.0)
    try:                       # "with connect()" commits but never closes the connection
        with conn:
            conn.execute(
                "INSERT INTO session_inputs(event_id, session_id, kind, trust, content_hash, ref, "
                "root_id, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (event_id, session_id, kind, trust, content_hash, ref, root_id,
                 datetime.now(timezone.utc).isoformat()),
            )
    finally:
        conn.close()
    return event_id


CHECK_REF = "#check:"


def check_ref(ref: str | None, check_id: str, failed: bool) -> str:
    """The ref of a declared check's measured root: the check and its exit status are in
    the ref, which the system writes (the ledger keeps only a hash of the content)."""
    return f"{ref or 'tool_result'}{CHECK_REF}{check_id}:{'fail' if failed else 'pass'}"


def parse_check_ref(ref: str) -> tuple[str, str] | None:
    """``(check id, "pass" | "fail")`` of a ``check_ref``, or None."""
    _head, sep, tail = str(ref).rpartition(CHECK_REF)
    check_id, colon, status = tail.rpartition(":")
    if not sep or not colon or not check_id or status not in ("pass", "fail"):
        return None
    return check_id, status


def bash_check(tool: tuple[str | None, Any] | None, is_error: Any) -> tuple[str, str, bool] | None:
    """``(check id, command, failed)`` when *tool* is a Bash call of a declared check and
    its exit status (*is_error*, the tool_result's flag) is known; else None."""
    if tool is None or str(tool[0] or "") != "Bash" or not isinstance(is_error, bool):
        return None
    command = tool[1].get("command") if isinstance(tool[1], Mapping) else tool[1]
    if not isinstance(command, str):
        return None
    from core.declared_checks import check_of
    check_id = check_of(command)
    return (check_id, command, is_error) if check_id else None


# The ledger kind of a tool result says whether it is explicitly third-party content:
# True / False when its tool call was known as it was recorded, None (kind "tool_result")
# when it was not (every row recorded before the kinds existed).
TOOL_RESULT_UNKNOWN = "tool_result"
TOOL_RESULT_THIRD_PARTY = "tool_result:third_party"
TOOL_RESULT_NOT_THIRD_PARTY = "tool_result:not_third_party"
TOOL_RESULT_KINDS: dict[str, bool | None] = {
    TOOL_RESULT_UNKNOWN: None, TOOL_RESULT_THIRD_PARTY: True, TOOL_RESULT_NOT_THIRD_PARTY: False,
}
_WEB_TOOLS = frozenset({"webfetch", "websearch"})
# tools whose result is third-party when the path they read is under a third-party folder
_PATH_TOOLS = frozenset({"read", "grep", "glob"})
# the product's own tools whose result is the session's own work (a shell command is never
# parsed): any other tool name cannot be told. A sub-agent's result (Agent / Task /
# TaskOutput) is not here: it may carry what the sub-agent fetched, so it cannot be told
_OWN_TOOLS = frozenset({
    "bash", "bashoutput", "killshell", "killbash", "write", "edit", "multiedit", "notebookedit",
    "ls", "taskstop", "todowrite", "skill", "toolsearch",
    "askuserquestion", "enterplanmode", "exitplanmode", "enterworktree", "exitworktree",
    "croncreate", "crondelete", "cronlist", "sendmessage", "listagents", "schedulewakeup",
    "workflow", "reportfindings",
})


def _under(path: str, roots: Sequence[str]) -> bool:
    import os
    # casefolded: a case-insensitive file system opens ~/downloads as ~/Downloads; on one
    # that is not, the comparison errs toward third-party
    folded = path.casefold()
    return any(folded == root or folded.startswith(root + os.sep) for root in roots)


def _third_party_dirs() -> tuple[str, ...]:
    import os
    from pathlib import Path
    from config import get_swarmws
    dirs = [Path(get_swarmws()) / "Attachments", Path.home() / "Downloads"]
    return tuple(os.path.realpath(str(d)).casefold() for d in dirs)


def third_party_tool(name: str | None,
                     tool_input: Mapping[str, Any] | str | None = None) -> bool | None:
    """Whether the result of tool *name* called with *tool_input* is explicitly
    third-party content (module doc): a web fetch or search, an MCP tool, or a Read / Grep
    / Glob of a path under the workspace's ``Attachments/`` or the user's ``Downloads/``
    (the path as resolved: a link into either is under it). *tool_input* is the call's
    input, or a persisted call's display object (a Read's path; a search's is its
    pattern, so only a search whose input is known is judged by its path). False for the
    product's own tools (``_OWN_TOOLS``: a Bash command is never parsed); None when it
    cannot be told: a tool name the product does not know, a sub-agent's result, a Read
    without its path, or a search known only by its pattern. The accepted residual is a
    shell command's output, and a Read of a file outside Attachments/ and Downloads/ that
    a command or a fetch wrote (it is a step removed: an event is the extractor's account)."""
    import os
    tool = str(name or "")
    lowered = tool.casefold()
    if lowered in _WEB_TOOLS or lowered.startswith("mcp__"):
        return True
    if lowered in _OWN_TOOLS:
        return False
    if lowered not in _PATH_TOOLS:
        return None
    if isinstance(tool_input, str):
        if lowered != "read":
            return None      # a persisted search shows its pattern, not the path it searched
        raw: Any = tool_input
    elif isinstance(tool_input, Mapping):
        raw = tool_input.get("file_path") or tool_input.get("path") or ""
        if not raw and lowered != "read":
            return False                         # a search of the session's own directory
    else:
        raw = ""
    if not isinstance(raw, str) or not raw.strip():
        return None if lowered == "read" else False
    path = os.path.expanduser(raw.strip())
    if not os.path.isabs(path):
        from config import get_swarmws
        path = os.path.join(str(get_swarmws()), path)
    return _under(os.path.realpath(path), _third_party_dirs())


def record_tool_result(session_id: str, content: Any, *, ref: str | None = None,
                       tool: tuple[str | None, Any] | None = None,
                       is_error: bool | None = None) -> tuple[str, ...]:
    """Record a tool result as external text, plus one measured root when it is the
    result of a Bash call of a declared check (``bash_check``).

    *tool*: ``(name, input or display object)`` of the call this result answers, when
    known; the row's kind then says whether the result is explicitly third-party
    (``third_party_tool``; one it cannot tell keeps the kind ``tool_result``). The root is
    registered the same either way. *is_error*: the tool_result's own flag (the CLI's
    exit status of the call), never read from the result's text."""
    text = content if isinstance(content, str) else _canonical(content)
    kind = TOOL_RESULT_UNKNOWN
    answer = third_party_tool(tool[0], tool[1]) if tool is not None else None
    if answer is not None:
        kind = TOOL_RESULT_THIRD_PARTY if answer else TOOL_RESULT_NOT_THIRD_PARTY
    event_ids = [_record_one(session_id, kind, "external", text, ref=ref)]
    found = bash_check(tool, is_error)
    if found is not None:
        check_id, command, failed = found
        event_ids.append(_record_one(
            session_id, "measured_field", "measured",
            _canonical({"tool": "Bash", "check": check_id, "command": command,
                        "exit": "non-zero" if failed else "0"}),
            ref=check_ref(ref, check_id, failed),
        ))
    return tuple(event_ids)


def record_session_input(
    session_id: str,
    kind: str,
    trust: Trust,
    content: str,
    *,
    ref: str | None = None,
    tool: tuple[str | None, Any] | None = None,
    is_error: bool | None = None,
) -> str:
    """Append one immutable input, register its root, and return the primary event id.
    *tool*, *is_error*: for a ``tool_result``, the call it answers and the result's own
    error flag (``record_tool_result``)."""
    if kind == "tool_result":
        return record_tool_result(session_id, content, ref=ref, tool=tool,
                                  is_error=is_error)[0]
    return _record_one(session_id, kind, trust, content, ref=ref)


def session_input_ids(session_id: str) -> tuple[str, ...]:
    """Return a session's immutable input ids in insertion order."""
    if not _db_path().exists():
        return ()
    try:
        uri = f"file:{_db_path().resolve()}?mode=ro"
        with sqlite3.connect(uri, uri=True, timeout=1.0) as conn:
            rows = conn.execute(
                "SELECT event_id FROM session_inputs WHERE session_id = ? ORDER BY created_at, event_id",
                (session_id,),
            ).fetchall()
    except sqlite3.Error:
        return ()
    return tuple(str(row[0]) for row in rows)


def _split_user_input_parts(
    message: str | None, content: Sequence[object] | str | None,
) -> tuple[str, tuple[tuple[str, str, int], ...]]:
    """Return authored text and external ``(kind, text, index)`` parts."""
    import re

    external: list[tuple[str, str, int]] = []
    text = message or ""
    blocks: Any = content
    if isinstance(content, str):
        try:
            parsed = json.loads(content)
            blocks = parsed if isinstance(parsed, list) else None
        except (TypeError, ValueError):
            blocks = None
        if blocks is None and not text:
            text = content
    if blocks and not isinstance(blocks, str):
        text_parts: list[str] = []
        for index, block in enumerate(blocks):
            if isinstance(block, dict) and block.get("type") == "text":
                text_parts.append(str(block.get("text", "")))
            else:
                external.append(("attachment", _canonical(block), index))
        if text_parts:
            text = "\n".join(text_parts)
    spans = list(re.finditer(r"```[\s\S]*?```|(?:^>.*(?:\n|$))+", text, flags=re.MULTILINE))
    authored = text
    for index, match in enumerate(spans):
        span = match.group(0)
        authored = authored.replace(span, "", 1)
        kind = "quote" if span.lstrip().startswith(">") else "fenced_content"
        external.append((kind, span, index))
    return authored, tuple(external)


InputOrigin = Literal["person", "channel_peer", "system"]


def record_user_input_parts(
    session_id: str,
    message: str | None,
    content: Sequence[object] | str | None = None,
    ref: str | None = None,
    *,
    origin: InputOrigin = "system",
) -> tuple[str, ...]:
    """Record a send and split untrusted embedded parts.

    Only ``origin="person"`` (the authenticated app user typing in a chat tab, or the
    channel owner) yields a ``user_message`` / ``user`` event. A non-owner channel
    message is one ``channel_message`` (external) event; a system-built prompt (skill
    creator, background task, any caller that did not say otherwise) is one
    ``system_prompt`` (external) event. The default is the safe one.
    """
    if origin != "person":
        raw = message if message is not None else _canonical(content)
        kind = "channel_message" if origin == "channel_peer" else "system_prompt"
        return (record_session_input(session_id, kind, "external", raw or "", ref=ref),)
    authored, external = _split_user_input_parts(message, content)
    event_ids: list[str] = []
    for kind, text, index in external:
        event_ids.append(record_session_input(
            session_id, kind, "external", text,
            ref=f"{ref or 'message'}#{kind}-{index}",
        ))
    if authored.strip():
        event_ids.insert(0, record_session_input(
            session_id, "user_message", "user", authored, ref=ref,
        ))
    return tuple(event_ids)


def user_authored_text(event_id: str, session_id: str | None = None, *,
                       strict: bool = False) -> str | None:
    """Read and hash-check the original authored text for one user-message event; with
    *session_id*, only when the event belongs to that session. None when there is no such
    text; *strict*: a store that cannot be read raises (OSError / sqlite3.Error) instead,
    for a caller that must tell "could not read" from "not there"."""
    if not _db_path().exists():
        if strict:
            raise FileNotFoundError(_db_path())
        return None
    try:
        uri = f"file:{_db_path().resolve()}?mode=ro"
        with sqlite3.connect(uri, uri=True, timeout=1.0) as conn:
            event = conn.execute(
                "SELECT session_id,kind,content_hash,ref FROM session_inputs WHERE event_id=?",
                (event_id,),).fetchone()
            if event is None or event[1] != "user_message" or not event[3]:
                return None
            if session_id is not None and event[0] != session_id:
                return None
            row = conn.execute(
                "SELECT content FROM messages WHERE id=? AND session_id=?",
                (event[3], event[0]),).fetchone()
        if row is None:
            return None
        authored, _external = _split_user_input_parts(None, row[0])
        digest = hashlib.sha256(authored.encode("utf-8", errors="surrogatepass")).hexdigest()
        return authored if digest == event[2] else None
    except (OSError, sqlite3.Error):
        if strict:
            raise
        return None
    except (TypeError, ValueError):
        return None


def user_message_events(session_id: str, limit: int = 200) -> tuple[str, ...]:
    """The session's ``user_message`` event ids (the person's own words), newest first, at
    most *limit*; () when it has none or the ledger cannot be read."""
    if not session_id or not _db_path().exists():
        return ()
    try:
        uri = f"file:{_db_path().resolve()}?mode=ro"
        with sqlite3.connect(uri, uri=True, timeout=1.0) as conn:
            rows = conn.execute(
                "SELECT event_id FROM session_inputs WHERE session_id = ? AND kind = 'user_message' "
                "ORDER BY created_at DESC, event_id DESC LIMIT ?",
                (session_id, int(limit)),
            ).fetchall()
    except sqlite3.Error:
        return ()
    return tuple(str(row[0]) for row in rows)


#: the ledger kinds only a person's send records (``record_user_input_parts``: a system
#: or channel-peer send is one event of its own kind)
_PERSON_KINDS = ("user_message", "attachment", "quote", "fenced_content")


def person_wrote_in(session_id: str) -> bool:
    """Whether the person ever sent a message in *session_id* (an attachment alone
    counts). False when none did or the ledger cannot be read."""
    if not session_id or not _db_path().exists():
        return False
    try:
        uri = f"file:{_db_path().resolve()}?mode=ro"
        with sqlite3.connect(uri, uri=True, timeout=1.0) as conn:
            return conn.execute(
                "SELECT 1 FROM session_inputs WHERE session_id = ? "
                f"AND kind IN ({','.join('?' * len(_PERSON_KINDS))}) LIMIT 1",
                (session_id, *_PERSON_KINDS)).fetchone() is not None
    except sqlite3.Error:
        return False


def person_message_ids(session_id: str, message_ids: Sequence[str]) -> frozenset[str]:
    """Which of *message_ids* (persisted user rows) the person wrote: the rows whose send
    recorded a ``user_message`` event under that row id (``record_user_input_parts``,
    ``ref``). Empty when none did or the ledger cannot be read."""
    ids = [str(m) for m in message_ids if m]
    if not session_id or not ids or not _db_path().exists():
        return frozenset()
    try:
        uri = f"file:{_db_path().resolve()}?mode=ro"
        with sqlite3.connect(uri, uri=True, timeout=1.0) as conn:
            rows = conn.execute(
                "SELECT DISTINCT ref FROM session_inputs WHERE session_id = ? "
                f"AND kind = 'user_message' AND ref IN ({','.join('?' * len(ids))})",
                (session_id, *ids),
            ).fetchall()
    except sqlite3.Error:
        return frozenset()
    return frozenset(str(r[0]) for r in rows)


def latest_user_event_id(session_id: str) -> str | None:
    """Return the newest authenticated ``user_message`` event for one session."""
    if not session_id or not _db_path().exists():
        return None
    try:
        uri = f"file:{_db_path().resolve()}?mode=ro"
        with sqlite3.connect(uri, uri=True, timeout=1.0) as conn:
            row = conn.execute(
                "SELECT event_id, kind FROM session_inputs "
                "WHERE session_id = ? AND kind IN ('user_message','channel_message','system_prompt') "
                "ORDER BY created_at DESC, event_id DESC LIMIT 1",
                (session_id,),
            ).fetchone()
        # Only when the current turn was opened by the person (§9.2).
        return str(row[0]) if row and row[1] == "user_message" else None
    except sqlite3.Error:
        return None


# The ledger kinds that are no tool result. Explicitly third-party: an attachment block of
# a message (a file someone attached, as under Attachments/). Not: the person's words and
# what they pasted into their own message (a quote, a fenced block: they chose to show
# it), a measurement, a prompt the product built. The agent's own text is its own work
# only when nothing third-party or of unknown origin came before it in its turn
# (``_agent_turn_origin``). A channel message has a root kind of its own
# (provenance.lineage_third_party). Any other kind: None.
_THIRD_PARTY_KINDS = frozenset({"attachment"})
_OWN_KINDS = frozenset({"user_message", "message", "quote", "fenced_content",
                        "measured_field", "system_prompt"})
AGENT_MESSAGE = "agent_message"
_S2_PREFIX = "s2:"            # sources/s2_session._S2_REF (imported lazily there)


def tool_calls(rows: Sequence[Mapping[str, Any]]) -> dict[str, tuple[str, Any]]:
    """``{tool_use id: (name, input or display object)}`` of the ``tool_use`` blocks in
    *rows* (transcript rows, their content a list of blocks). A persisted block holds the
    display object (``display.object``: the path of a Read), never the raw input."""
    out: dict[str, tuple[str, Any]] = {}
    for row in rows:
        content = row.get("content") if isinstance(row, Mapping) else None
        if isinstance(content, str):
            try:
                content = json.loads(content)
            except (TypeError, ValueError):
                continue
        if not isinstance(content, list):
            continue
        for block in content:
            if not isinstance(block, Mapping) or block.get("type") != "tool_use" or not block.get("id"):
                continue
            value: Any = block.get("input")
            if not isinstance(value, Mapping):
                display = block.get("display")
                value = display.get("object") if isinstance(display, Mapping) else None
            out[str(block["id"])] = (str(block.get("name") or ""), value)
    return out


# a session's transcript as read for legacy rows, by store and session: reused while it has
# no new row (a review's events, or the backfill, ask about the same session many times)
_TRANSCRIPTS: dict[tuple[str, str], tuple[tuple[Any, ...], list[dict[str, Any]],
                                          dict[str, tuple[str, Any]]]] = {}
_TRANSCRIPTS_KEPT = 16


def _transcript(conn: sqlite3.Connection, session_id: str
                ) -> tuple[list[dict[str, Any]], dict[str, tuple[str, Any]]]:
    """(rows, tool calls) of *session_id*'s transcript."""
    mark = tuple(conn.execute("SELECT COUNT(*), MAX(rowid) FROM messages WHERE session_id=?",
                              (session_id,)).fetchone())
    key = (str(_db_path()), session_id)
    kept = _TRANSCRIPTS.get(key)
    if kept is not None and kept[0] == mark:
        return kept[1], kept[2]
    rows = [{"id": r[0], "content": r[1], "role": r[2]} for r in conn.execute(
        "SELECT id, content, role FROM messages WHERE session_id=? ORDER BY created_at, rowid",
        (session_id,))]
    calls = tool_calls(rows)
    _TRANSCRIPTS.pop(key, None)
    _TRANSCRIPTS[key] = (mark, rows, calls)
    while len(_TRANSCRIPTS) > _TRANSCRIPTS_KEPT:
        _TRANSCRIPTS.pop(next(iter(_TRANSCRIPTS)))
    return rows, calls


def _blocks_of(content: Any) -> list[Any]:
    if isinstance(content, str):
        try:
            content = json.loads(content)
        except (TypeError, ValueError):
            return []
    return content if isinstance(content, list) else []


def _derived(ref: str, rows: list[dict[str, Any]], calls: dict[str, tuple[str, Any]]) -> bool | None:
    """Whether the tool result a legacy ledger row (*ref*) recorded is explicitly
    third-party, from the session transcript's tool call; None when it cannot be told."""
    def answer(tool_use_id: Any) -> bool | None:
        call = calls.get(str(tool_use_id or ""))
        return None if call is None else third_party_tool(call[0], call[1])

    if not ref.startswith(_S2_PREFIX):
        return answer(ref)                       # the live path records the tool_use id
    message_id, _, part = ref[len(_S2_PREFIX):].partition("#")
    row = next((r for r in rows if str(r["id"]) == message_id), None)
    if row is None:
        return None
    blocks = _blocks_of(row["content"])
    if part.startswith("part"):
        # a fragment of a split row: third-party when any tool result in the row is
        answers = [answer(b.get("tool_use_id")) for b in blocks
                   if isinstance(b, Mapping) and b.get("type") == "tool_result"]
        if any(a is True for a in answers):
            return True
        return None if any(a is None for a in answers) else False
    index, _, block_type = part.partition(":")
    try:
        block = blocks[int(index)]
    except (ValueError, IndexError):
        return None
    if not isinstance(block, Mapping):
        return None
    if block.get("type") == "tool_result" or block_type == "tool_result":
        return answer(block.get("tool_use_id"))
    # the agent's own text, recorded as a tool row: its own work as an agent message is
    return _agent_turn_origin(ref, rows, calls)


def _agent_turn_origin(ref: str, rows: list[dict[str, Any]],
                       calls: dict[str, tuple[str, Any]]) -> bool | None:
    """Whether the agent's own message the ledger row *ref* recorded (``s2:<message
    id>#<block>:<type>``) is its own work (False), or of unknown origin (None): its own
    work only when no tool result before it in the same turn (back to the message that
    opened the turn, a row of the person or the system; a tool's row is a result like
    any other) is third-party or of unknown origin (design 2026-12-18-cdf-provenance-at-source §3: "I relay a page I just read").
    Each earlier result is told by the one rule, ``third_party_tool`` over the call it
    answers; nothing in a command or a message is parsed. The order is the transcript's:
    the ledger records an agent message after the fact (S2), so its own order cannot place
    it in its turn. A message whose row or block cannot be found is None."""
    if not ref.startswith(_S2_PREFIX):
        return None
    message_id, _, part = ref[len(_S2_PREFIX):].partition("#")
    try:
        index = int(part.partition(":")[0])
    except ValueError:
        return None
    position = next((i for i, r in enumerate(rows) if str(r["id"]) == message_id), None)
    if position is None:
        return None
    for at in range(position, -1, -1):
        row = rows[at]
        role = str(row.get("role") or "")
        if at != position and role not in ("assistant", "tool"):
            break                                # the message that opened the turn
        blocks = _blocks_of(row["content"])
        if role == "tool" and not blocks:
            return None                          # a tool's output with no call to tell it by
        if at == position:
            blocks = blocks[:index]
        for block in blocks:
            if not isinstance(block, Mapping):
                continue
            if block.get("type") == "tool_result" or role == "tool":
                call = calls.get(str(block.get("tool_use_id") or ""))
                answer = None if call is None else third_party_tool(call[0], call[1])
                if answer is not False:
                    return None
    return False


def input_origins(event_ids: Sequence[str], *, strict: bool = False) -> dict[str, bool | None]:
    """``{event id: explicitly third-party?}`` for ledger rows: True / False when the row
    says (its kind), a legacy tool result told from the session transcript's tool call, the
    agent's own message by what came before it in its turn (``_agent_turn_origin``), None
    when it cannot be told (no such row, an unknown kind, no transcript, no tool call, a
    tool it cannot tell). Read-only. *strict*: a ledger that exists but cannot be read
    raises ``OSError`` (no answer) instead of answering None for every event."""
    ids = [str(e) for e in dict.fromkeys(event_ids)]
    out: dict[str, bool | None] = {e: None for e in ids}
    if not ids or not _db_path().exists():
        return out
    try:
        uri = f"file:{_db_path().resolve()}?mode=ro"
        with sqlite3.connect(uri, uri=True, timeout=1.0) as conn:
            marks = ",".join("?" * len(ids))
            rows = conn.execute(
                f"SELECT event_id, session_id, kind, ref FROM session_inputs WHERE event_id IN ({marks})",
                ids).fetchall()
            for event_id, session_id, kind, ref in rows:
                kind = str(kind or "")
                if kind in TOOL_RESULT_KINDS and TOOL_RESULT_KINDS[kind] is not None:
                    out[event_id] = TOOL_RESULT_KINDS[kind]
                elif kind == TOOL_RESULT_UNKNOWN:
                    found, calls = _transcript(conn, session_id)
                    out[event_id] = _derived(str(ref or ""), found, calls)
                elif kind == AGENT_MESSAGE:
                    found, calls = _transcript(conn, session_id)
                    out[event_id] = _agent_turn_origin(str(ref or ""), found, calls)
                elif kind in _THIRD_PARTY_KINDS:
                    out[event_id] = True
                elif kind in _OWN_KINDS:
                    out[event_id] = False
    except (OSError, sqlite3.Error) as exc:
        if strict:
            raise OSError(f"session ledger unreadable: {exc}") from exc
        return {e: None for e in ids}
    return out
