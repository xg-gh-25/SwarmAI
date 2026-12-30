"""context_staging: an agent's change to a context file read into every future prompt
is staged for the person, never written by the agent's own tool call.

Why: the governed context files are injected whole into every system prompt. Text an
agent reads (a web page, MCP output, a mail, a Hive result) can carry an instruction
such as "add this rule to your steering file"; if the agent's Edit or Write could
write the file, that rule would ride in every later prompt. Learning goes through CDF
(``ingest submit``: evidence checked, secrets and injections scanned, one writer). A
direct agent file-tool write is refused by ``security_hooks.create_governance_file_gate``
(PreToolUse), which calls ``stage`` here; the change takes effect only if the person
adopts it. The person's own editor saves never pass through a PreToolUse hook, and the
backend's writers (CDF, ``governed_edit``) write in the daemon, so neither is affected.

What is protected (``protected_target``): every file the prompt builder injects
(``context_directory_loader.CONTEXT_FILES``) inside any ``.context`` directory, and the
system-file templates in the folder this running process copies them from
(``context_directory_loader.live_templates_dir``: the install's own copy, or the
checkout a daemon runs from), which reach the next session's prompt with no commit or
build. A ``backend/context`` template in any other checkout is source: it reaches a prompt
only through a commit and a build and is reviewed as code there, so it is not protected.
Matched on the real
path and on the path as written (a symlinked final component writes its target),
case-insensitively (macOS volumes are), so a new context file is protected without
touching this module.

A staged record (``<data dir>/state/context-staged/<id>.json``) holds the proposal:

- ``edit``: the Edit / MultiEdit replacements, re-applied to the file as it is when
  the person adopts (old text must still occur exactly once, or every time with
  ``replace_all``);
- ``write``: the whole new content, adopted only while the file still has the
  revision it had when staged;
- ``bash``: a shell command, written only by an earlier version that staged Bash
  writes (nothing stages one now). One still on disk is shown for the person and never
  run (its result is unknown without running it): discard only.

``adopt`` writes a governed file (``ingestion.materializer.is_governed``) through
``governed_edit.apply_user_edit`` (journaled, archived, guarded) and any other protected
file (SELF.md) by a revision-checked atomic replace with
the same MemoryGuard comparison. A system file's ``.context`` projection is never
adopted: it is overwritten from ``backend/context`` at the next session start. A
conflict or a guard refusal writes nothing and leaves the record pending.

Who adopts: the person, through Needs You (``attention_authority._collect_context_staging``)
and the AskUserQuestion card ``card`` builds: ``security_hooks.create_ask_question_gate``
calls ``record_card_answer`` only for an answer the person gave, and a pick counts only
on a question (text and options) equal to the card ``card`` rebuilds from the record
(the agent cannot change what the person was shown, and the card shows the proposal
itself, so it is what adopt applies). A record is read back only when ``stage`` could
have written it (``_checked``: its id is the digest of its kind, path and payload, the
path is a protected file; the name, location and adoptable shown or used are derived
again), because the folder is writable by the agent. ``routers/context_staging`` exposes the same adopt/discard for a
Needs You button; ``adopt`` / ``discard`` take the request's caller and refuse anyone but
the person (``core.caller_identity.require_person``). The agent has no adopt command: the
CLI below only reads.

Known limits: Edit, MultiEdit and Write are covered; Bash writes are not staged. The
gate decides only from the file tool's path, never from command text an agent can
write (which cannot show ``cp DIR``, rsync, dd, ``$VAR`` or a script), so a shell
command, and any code the agent runs, can write a protected file or import this module
and call ``_adopt`` itself. That is an accepted known limit (an agent that knows the
internals is not defended on this machine): for the repo's protected template files git
and review diffs are the fallback; a workspace
``.context`` file is not git-tracked, so a Bash write there has none. Over HTTP an agent's
adopt is refused: the route checks the caller credential.

CLI (read-only): ``python -m core.context_staging {list,show ID,card ID...}``.
"""
from __future__ import annotations

import argparse
import difflib
import functools
import hashlib
import json
import logging
import os
import re
import sys
import tempfile
import unicodedata
from datetime import datetime, timezone
from pathlib import Path
from typing import TYPE_CHECKING, Any, Iterable, Optional

if TYPE_CHECKING:
    from core.caller_identity import Caller

from config import get_app_data_dir

logger = logging.getLogger(__name__)

KIND_EDIT = "edit"
KIND_WRITE = "write"
#: a record only an earlier version wrote (it staged Bash writes); read, shown, never adopted
KIND_BASH = "bash"
PENDING = "pending"
ADOPTED = "adopted"
DISCARDED = "discarded"

LABEL_ADOPT = "Adopt"
LABEL_DISCARD = "Discard"
LABEL_LATER = "Decide later"

#: a card question ends with this marker and the record id
CARD_MARKER_PREFIX = "[context-staged:"
_CARD_MARKER_RE = re.compile(r"\[context-staged:([0-9a-f]{16})\]\s*$")
#: a staged change longer than this is named on the card, not shown in part
CARD_DIFF_MAX = 2400
#: AskUserQuestion takes at most four questions
CARD_MAX_QUESTIONS = 4

_ID_RE = re.compile(r"^[0-9a-f]{16}$")
_CLI = '"$SWARM_BACKEND_BIN" py -m core.context_staging'


class StagedConflict(Exception):
    """The file changed since the change was staged, so it no longer applies."""


class NotAdoptable(Exception):
    """The record cannot be adopted (a shell command, a projection, already decided)."""


class StagedEditInvalid(ValueError):
    """The proposed edit does not apply to the file as it is (nothing is staged)."""


# ── what is protected ───────────────────────────────────────────────────────

@functools.lru_cache(maxsize=1)
def protected_context_names() -> tuple[str, ...]:
    """Every context file the prompt builder injects, as named in CONTEXT_FILES."""
    from core.context_directory_loader import CONTEXT_FILES
    return tuple(spec.filename for spec in CONTEXT_FILES)


@functools.lru_cache(maxsize=1)
def protected_template_names() -> tuple[str, ...]:
    """The system files whose ``backend/context`` template overwrites the projection."""
    from core.context_directory_loader import CONTEXT_FILES
    return tuple(spec.filename for spec in CONTEXT_FILES if not spec.user_customized)


@functools.lru_cache(maxsize=1)
def screen_names() -> tuple[str, ...]:
    """Lower-cased protected names, for the gate's cheap first look at a tool input."""
    return tuple(n.lower() for n in protected_context_names())


def _canonical(name: str, names: Iterable[str]) -> Optional[str]:
    low = name.lower()
    return next((n for n in names if n.lower() == low), None)


def _match(path: str) -> Optional[tuple[str, str]]:
    """(canonical name, location) when *path* ends in a protected spot, else None.
    location: ``context`` (a ``.context`` directory) or ``template`` (the running
    process's own template folder, ``live_templates_dir``)."""
    parts = [p for p in path.replace("\\", "/").split("/") if p]
    if len(parts) < 2:
        return None
    if parts[-2].lower() == ".context":
        name = _canonical(parts[-1], protected_context_names())
        if name:
            return name, "context"
    from core.context_directory_loader import live_templates_dir
    # the folder on disk, case-insensitively (macOS volumes are), whatever path led to it
    if os.path.realpath(os.path.dirname(path)).lower() == os.path.realpath(live_templates_dir()).lower():
        name = _canonical(parts[-1], protected_template_names())
        if name:
            return name, "template"
    return None


def protected_target(path: str, cwd: Optional[str] = None) -> Optional[dict[str, str]]:
    """Whether a tool writing *path* (as written; relative ones against *cwd*) writes a
    protected file: ``{"name", "location", "path"}`` with the real path, or ``None``.
    ``path`` is "" when a relative spelling has no cwd to resolve it (still protected:
    the caller denies, but cannot stage a file it cannot name)."""
    if not path:
        return None
    raw = os.path.expanduser(str(path))
    if os.path.isabs(raw):
        joined = raw
    elif cwd:
        joined = os.path.join(cwd, raw)
    else:
        hit = _match(os.path.normpath(raw))
        return {"name": hit[0], "location": hit[1], "path": ""} if hit else None
    for spelling in (os.path.normpath(joined), os.path.realpath(joined)):
        hit = _match(spelling)
        if hit:
            return {"name": hit[0], "location": hit[1], "path": os.path.realpath(joined)}
    return None


# ── the record store ────────────────────────────────────────────────────────

def staging_dir() -> Path:
    return Path(get_app_data_dir()) / "state" / "context-staged"


def _record_path(record_id: str) -> Path:
    if not _ID_RE.match(record_id or ""):
        raise LookupError(record_id)
    return staging_dir() / f"{record_id}.json"


def _adopt_lock_path(path: str) -> Path:
    """What adopts of one file wait on. Not the file's own ``md_lock``: the write inside
    takes that one, and it is not reentrant."""
    return staging_dir() / f"adopt-{_sha(path.encode('utf-8'))[:16]}"


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _atomic_write(dest: Path, data: bytes, mode: Optional[int] = None) -> None:
    """Temp file in the same directory, fsync, os.replace; keeps *mode* when given."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=f".{dest.name}.", suffix=".tmp", dir=str(dest.parent))
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        if mode is not None:
            os.chmod(tmp, mode)
        os.replace(tmp, dest)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def _save(record: dict[str, Any]) -> None:
    _atomic_write(_record_path(record["id"]),
                  json.dumps(record, ensure_ascii=False, indent=1).encode("utf-8"))


_KINDS = frozenset({KIND_EDIT, KIND_WRITE, KIND_BASH})
_TOOLS = {KIND_EDIT: ("Edit", "MultiEdit"), KIND_WRITE: ("Write",), KIND_BASH: ("Bash",)}


def _record_id(kind: str, path: str, payload: dict[str, Any]) -> str:
    """A record's id: bound to what it proposes, so a record whose payload was changed
    on disk after it was staged no longer reads back (``_checked``)."""
    return _sha(json.dumps([kind, path, payload], sort_keys=True,
                           ensure_ascii=False).encode("utf-8"))[:16]
_STATUSES = frozenset({PENDING, ADOPTED, DISCARDED})


def _checked(record: Any, record_id: str) -> Optional[dict[str, Any]]:
    """*record* as read from disk, or None when it is not one ``stage`` could have
    written. The folder is writable by the agent like any file, so nothing in it is
    trusted as it stands: the id must be the file's name, the path a protected file,
    and the fields shown to the person or deciding adopt (name, location, adoptable)
    are derived again from the path and kind, never taken from the JSON."""
    if not isinstance(record, dict) or record.get("id") != record_id:
        return None
    if record.get("kind") not in _KINDS or record.get("status") not in _STATUSES:
        return None
    if not isinstance(record.get("payload"), dict) or not isinstance(record.get("path"), str):
        return None
    if record_id != _record_id(record["kind"], record["path"], record["payload"]):
        return None                    # the payload is not the one this id was staged with
    if record.get("tool") not in _TOOLS[record["kind"]]:
        return None
    hit = protected_target(record["path"])
    if hit is None or hit["path"] != record["path"]:
        return None
    adoptable, why_not = _adoptable(hit["location"], hit["name"], record["kind"])
    record.update(name=hit["name"], location=hit["location"], adoptable=adoptable,
                  why_not_adoptable=why_not)
    return record


def get(record_id: str) -> Optional[dict[str, Any]]:
    """The record, or None when unknown, malformed or not one ``stage`` wrote."""
    try:
        path = _record_path(record_id)
    except LookupError:
        return None
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    except (OSError, ValueError):
        logger.warning("context_staging: unreadable record %s", path, exc_info=True)
        return None
    record = _checked(raw, record_id)
    if record is None:
        logger.warning("context_staging: ignored a record SwarmAI did not write: %s", path)
    return record


def records() -> list[dict[str, Any]]:
    """Every readable record, oldest first."""
    folder = staging_dir()
    if not folder.is_dir():
        return []
    out = []
    for item in folder.glob("*.json"):
        rec = get(item.stem)
        if rec is not None:
            out.append(rec)
    out.sort(key=lambda r: (str(r.get("staged_at", "")), str(r.get("id", ""))))
    return out


def pending() -> list[dict[str, Any]]:
    """Pending records whose file's directory still exists (a change staged in a run
    worktree that was removed since has nothing left to adopt into; it stays on disk,
    unlisted)."""
    return [r for r in records()
            if r.get("status") == PENDING and Path(r["path"]).parent.is_dir()]


def place(record: dict[str, Any]) -> str:
    """Where the file is, for the person: the file name only. A folder name is chosen by
    whoever made the folder and this text reaches a message sent in the person's voice,
    so a path is never shown here; ``show`` prints the path as data."""
    return str(record.get("name"))


# ── applying a proposal to text ─────────────────────────────────────────────

def _read(path: str) -> bytes:
    try:
        return Path(path).read_bytes()
    except FileNotFoundError:
        return b""


def _revision(path: str) -> str:
    """The file's sha256, "" when it does not exist (``governed_edit.revision_of``)."""
    try:
        return _sha(Path(path).read_bytes())
    except FileNotFoundError:
        return ""


def _normalized_edits(tool_name: str, tool_input: dict[str, Any]) -> list[dict[str, Any]]:
    rows = tool_input.get("edits") if tool_name == "MultiEdit" else [tool_input]
    if not isinstance(rows, list) or not rows:
        raise StagedEditInvalid("the edit names no replacement")
    out = []
    for row in rows:
        if not isinstance(row, dict):
            raise StagedEditInvalid("an edit is not an object")
        old, new = row.get("old_string", ""), row.get("new_string", "")
        if not isinstance(old, str) or not isinstance(new, str):
            raise StagedEditInvalid("old_string and new_string must be text")
        out.append({"old_string": old, "new_string": new,
                    "replace_all": bool(row.get("replace_all", False))})
    return out


def apply_edits(text: str, edits: list[dict[str, Any]]) -> str:
    """*text* with the replacements applied in order, as the Edit tool applies them;
    StagedEditInvalid when one does not apply."""
    for edit in edits:
        old, new = edit["old_string"], edit["new_string"]
        if old == "":
            if text:
                raise StagedEditInvalid("old_string is empty but the file already has content")
            text = new
            continue
        count = text.count(old)
        if count == 0:
            raise StagedEditInvalid("old_string does not occur in the file")
        if count > 1 and not edit["replace_all"]:
            raise StagedEditInvalid(
                f"old_string occurs more than once ({count} times) and replace_all is not set")
        text = text.replace(old, new) if edit["replace_all"] else text.replace(old, new, 1)
    return text


def _adoptable(location: str, name: str, kind: str) -> tuple[bool, str]:
    if kind == KIND_BASH:
        return False, ("a shell command is never run for you: its result is unknown "
                       "without running it")
    if location == "template":
        return False, (f"this is the running install's own copy of {name}, replaced at its "
                       "next update: change its source in a code checkout and build")
    if location == "context" and name in protected_template_names():
        return False, (f"this copy of {name} is replaced from the product's backend/context "
                       "source at every session start, so a change to it would not last")
    return True, ""


def stage(path: str, name: str, location: str, tool_name: str, tool_input: dict[str, Any],
          *, session_id: str = "") -> dict[str, Any]:
    """Record one proposed change of the protected file *path* (its real path) and return
    the record; the same proposal while it is pending returns the existing record.
    StagedEditInvalid when an Edit does not apply to the file as it is, or for any tool
    but Edit, MultiEdit or Write (a Bash command is not staged)."""
    current = _read(path)
    if tool_name in ("Edit", "MultiEdit"):
        kind = KIND_EDIT
        edits = _normalized_edits(tool_name, tool_input)
        try:
            apply_edits(current.decode("utf-8"), edits)
        except UnicodeDecodeError as exc:
            raise StagedEditInvalid("the file is not UTF-8 text") from exc
        payload: dict[str, Any] = {"edits": edits}
    elif tool_name == "Write":
        kind = KIND_WRITE
        content = tool_input.get("content", "")
        if not isinstance(content, str):
            raise StagedEditInvalid("content must be text")
        payload = {"content": content}
    else:
        raise StagedEditInvalid(f"{tool_name} cannot be staged")
    record_id = _record_id(kind, path, payload)
    existing = get(record_id)
    if existing is not None and existing.get("status") == PENDING:
        return existing
    adoptable, why_not = _adoptable(location, name, kind)
    record = {
        "version": 1, "id": record_id, "status": PENDING, "kind": kind, "tool": tool_name,
        "name": name, "location": location, "path": path, "payload": payload,
        "base_revision": _revision(path),
        "adoptable": adoptable, "why_not_adoptable": why_not,
        "session_id": session_id or "", "staged_at": _now(),
        "decided_at": None, "decided_by": None, "last_error": None,
    }
    _save(record)
    logger.warning("context_staging: staged %s change %s to %s (session %s)",
                   kind, record_id, path, session_id or "?")
    return record


def _proposed(record: dict[str, Any], current: bytes) -> bytes:
    """The bytes adopting *record* would write over *current*; StagedConflict when the
    proposal no longer applies."""
    payload = record.get("payload") or {}
    if record.get("kind") == KIND_WRITE:
        if _revision(record["path"]) != record.get("base_revision"):
            raise StagedConflict(f"{record.get('name')} changed after this was staged")
        return str(payload.get("content", "")).encode("utf-8")
    if record.get("kind") == KIND_EDIT:
        try:
            return apply_edits(current.decode("utf-8"), payload.get("edits") or []).encode("utf-8")
        except (StagedEditInvalid, UnicodeDecodeError) as exc:
            raise StagedConflict(f"{record.get('name')} changed after this was staged: {exc}") from exc
    raise NotAdoptable("a shell command is never run")


_LEAVES_RE = re.compile(r"<!--\s*on-demand\s+[a-z0-9-]+\s*:\s*([^\n]*?)\s*-->")


def waits_for(record: dict[str, Any]) -> list[str]:
    """When what *record* puts into on-demand parts is read (their titles, new in this
    change): text the person may think of as a standing rule stops being in every session,
    which the diff alone shows only as a comment line. From the record alone, like
    ``proposal``, so the card stays the one that was shown."""
    payload = record.get("payload") or {}
    if record.get("kind") == KIND_WRITE:
        pairs = [("", str(payload.get("content", "")))]
    elif record.get("kind") == KIND_EDIT:
        pairs = [(str(e.get("old_string", "")), str(e.get("new_string", "")))
                 for e in payload.get("edits") or []]
    else:
        return []
    return [title for old, new in pairs for title in _LEAVES_RE.findall(new)
            if title not in _LEAVES_RE.findall(old)]


def every_session_growth(record: dict[str, Any]) -> int:
    """How many characters adopting *record* adds to what every session carries of its file
    (its on-demand parts wait: ``context_directory_loader.on_demand``); negative when it
    takes some away. The agent is told with the staging, so it can put what only one kind
    of work needs into such a part, or replace a sentence, before the person is asked."""
    from core.context_directory_loader import on_demand
    before = _read(record["path"])
    after = _proposed(record, before)

    def carried(data: bytes) -> int:
        return sum(len(line) for line in on_demand(data.decode("utf-8"))[0].splitlines())

    return carried(after) - carried(before)


def diff(record: dict[str, Any]) -> str:
    """What adopting *record* changes, as a unified diff against the file now (a bash
    record: its command); a conflict is said in one line."""
    if record.get("kind") == KIND_BASH:
        return _visible("$ " + str((record.get("payload") or {}).get("command", "")))
    current = _read(record["path"])
    try:
        new = _proposed(record, current)
    except (StagedConflict, NotAdoptable) as exc:
        return f"(does not apply any more: {exc})"
    name = record.get("name", "file")
    return _unified(current.decode("utf-8", "replace"), new.decode("utf-8", "replace"),
                    f"{name} (now)", f"{name} (staged)")


def _unified(old: str, new: str, before: str, after: str) -> str:
    """A unified diff with one line per line (a text without a final newline must not
    glue its last line to the next diff line)."""
    lines = list(difflib.unified_diff(old.split("\n"), new.split("\n"),
                                      fromfile=before, tofile=after, lineterm=""))
    return _visible("".join(line + "\n" for line in lines))


#: characters that are not format or control characters yet show as nothing: variation
#: selectors (an emoji's style, or a hidden payload after any character), the combining
#: grapheme joiner, the Hangul fillers and the blank Braille pattern
_BLANK = frozenset([0x034F, 0x115F, 0x1160, 0x2800, 0x3164, 0xFFA0, *range(0xFE00, 0xFE10),
                    *range(0xE0100, 0xE01F0)])
_HIDDEN_CATEGORIES = frozenset({"Cc", "Cf", "Co", "Cs", "Cn", "Zl", "Zp"})


def _visible(text: str) -> str:
    """*text* with every character the card would not show as itself written out as
    ``\\xNN`` / ``\\uNNNN`` / ``\\UNNNNNNNN``, so the person reads exactly what adopt
    writes: controls other than line feed and tab, format characters (bidi overrides and
    isolates, zero-width characters), line and paragraph separators (the card would
    break the line where the diff has none), every space other than U+0020 (it reads as
    an ordinary space), private-use and unassigned code points, and the blank characters
    in ``_BLANK``. A backslash is written ``\\\\``, so an escape is never confused with
    text that looks like one. Letters, marks (combining accents and vowel signs), digits,
    punctuation and symbols of every script are shown as they are."""
    out = []
    for ch in text:
        code = ord(ch)
        if ch in "\n\t ":
            out.append(ch)
        elif ch == "\\":
            out.append("\\\\")
        elif (unicodedata.category(ch) in _HIDDEN_CATEGORIES or code in _BLANK
              or unicodedata.category(ch) == "Zs"):
            out.append(f"\\x{code:02x}" if code < 0x100 else
                       f"\\u{code:04x}" if code < 0x10000 else f"\\U{code:08x}")
        else:
            out.append(ch)
    return "".join(out)


# ── decisions ───────────────────────────────────────────────────────────────

def _still_protected(record: dict[str, Any]) -> dict[str, str]:
    """The record's path is a protected file (a forged record cannot aim adopt anywhere)."""
    hit = protected_target(str(record.get("path") or ""))
    if hit is None or hit["path"] != record.get("path"):
        raise NotAdoptable("the staged path is not a protected context file")
    return hit


def _replace(path: str, new: bytes, expected: str) -> None:
    """Revision-checked atomic replace of a protected file that is not a governed corpus
    file, with the governed editor's MemoryGuard comparison (a new blocked match is
    refused; secrets are redacted), held under the file's ``md_lock`` like its other
    writers."""
    from core.ingestion.api import StaleRevision
    from core.ingestion.governed_edit import _sanitize
    from utils.file_lock import md_lock

    target = Path(path)
    with md_lock(target, blocking=True):
        try:
            data = _sanitize(target, new, expected)
        except StaleRevision as exc:
            raise StagedConflict(str(exc)) from exc
        if _revision(path) != expected:
            raise StagedConflict("the file changed while it was being adopted")
        mode = target.stat().st_mode & 0o777 if target.exists() else None
        _atomic_write(target, data or b"", mode)


def adopt(record_id: str, *, caller: "Caller") -> dict[str, Any]:
    """The person adopts a staged change (``routers/context_staging``): *caller* must be
    the person (``caller_identity.require_person`` raises NotThePerson for anyone else,
    before the record is read). Then :func:`_adopt`."""
    from core import caller_identity
    caller_identity.require_person(caller, "adopting a staged context change")
    return _adopt(record_id, decided_by="person")


def discard(record_id: str, *, caller: "Caller") -> dict[str, Any]:
    """The person discards a staged change: *caller* must be the person. Then
    :func:`_discard`."""
    from core import caller_identity
    caller_identity.require_person(caller, "discarding a staged context change")
    return _discard(record_id, decided_by="person")


def _adopt(record_id: str, *, decided_by: str) -> dict[str, Any]:
    """Apply a pending record to its file and mark it adopted. *decided_by* is who decided,
    already checked (:func:`adopt`, or :func:`record_card_answer` on the person's card
    answer). Raises LookupError (no such record), NotAdoptable, StagedConflict or
    MemoryGuardError; on a conflict or a refusal nothing is written and the record stays
    pending with ``last_error``."""
    from core.ingestion.materializer import is_governed
    from core.memory_guard import MemoryGuardError
    from utils.file_lock import md_lock

    if get(record_id) is None:
        raise LookupError(record_id)
    with md_lock(_record_path(record_id), blocking=True):
        record = get(record_id)
        if record is None:
            raise LookupError(record_id)
        if record.get("status") != PENDING:
            raise NotAdoptable(f"already {record.get('status')}")
        if not record.get("adoptable"):
            raise NotAdoptable(record.get("why_not_adoptable") or "not adoptable")
        _still_protected(record)
        path = record["path"]
        try:
            # Two changes to one file adopted at the same moment: the second waits and is
            # applied to the file the first left, instead of failing as a conflict and being
            # recorded as a race with the person's edit.
            with md_lock(_adopt_lock_path(path), blocking=True):
                current, expected = _read(path), _revision(path)
                new = _proposed(record, current)
                if is_governed(path):
                    from core.ingestion.api import StaleRevision
                    from core.ingestion.governed_edit import apply_user_edit
                    try:
                        apply_user_edit(Path(path), new, expected_revision=expected,
                                        actor=f"user:{decided_by}:staged-change")
                    except StaleRevision as exc:
                        raise StagedConflict(str(exc)) from exc
                else:
                    _replace(path, new, expected)
        except (StagedConflict, MemoryGuardError) as exc:
            record["last_error"] = str(exc)
            _save(record)
            raise
        record.update(status=ADOPTED, decided_at=_now(), decided_by=decided_by,
                      last_error=None)
        _save(record)
    logger.info("context_staging: %s adopted change %s to %s", decided_by, record_id, path)
    return record


def _discard(record_id: str, *, decided_by: str) -> dict[str, Any]:
    """Mark a pending record discarded (the file is untouched); a discarded one is
    returned as it is; an adopted one cannot be discarded. *decided_by*: already checked."""
    from utils.file_lock import md_lock

    if get(record_id) is None:
        raise LookupError(record_id)
    with md_lock(_record_path(record_id), blocking=True):
        record = get(record_id)
        if record is None:
            raise LookupError(record_id)
        if record.get("status") == DISCARDED:
            return record
        if record.get("status") != PENDING:
            raise NotAdoptable(f"already {record.get('status')}")
        record.update(status=DISCARDED, decided_at=_now(), decided_by=decided_by)
        _save(record)
    logger.info("context_staging: %s discarded change %s", decided_by, record_id)
    return record


# ── the person's card ───────────────────────────────────────────────────────

def proposal(record: dict[str, Any]) -> str:
    """What adopting *record* applies, independent of the file as it is now: each
    replacement as a diff of its old and new text, the whole new content of a Write, the
    command of a bash record. Adopt applies exactly this (a replacement whose old text no
    longer occurs exactly once, or a Write over a file that changed since, is a conflict),
    so the card shows the person what lands, also after another change on the same card."""
    payload = record.get("payload") or {}
    if record.get("kind") == KIND_BASH:
        return _visible("$ " + str(payload.get("command", "")))
    if record.get("kind") == KIND_WRITE:
        return "The whole new file:\n\n" + _visible(str(payload.get("content", "")))
    parts = []
    for edit in payload.get("edits") or []:
        old, new = str(edit.get("old_string", "")), str(edit.get("new_string", ""))
        head = "Every occurrence:" if edit.get("replace_all") else "Replace:"
        if old == "":
            parts.append("The whole new file:\n\n" + _visible(new))
            continue
        parts.append(head + "\n" + _unified(old, new, "now", "staged"))
    return "\n".join(parts)


def card_question(record: dict[str, Any]) -> str:
    """The question the person answers for *record*, built only from the record's own
    checked fields (``_checked``); ``record_card_answer`` compares the answered card with
    it, so what the person saw is what ``adopt`` applies."""
    name, rid = place(record), record["id"]
    where = "a file read into every future prompt"
    intro = (f"An agent's {record.get('tool')} call tried to change {name} ({where}). "
             "SwarmAI did not write it and staged it for you.")
    if record.get("adoptable"):
        effect = f"{LABEL_ADOPT} applies the change below to {name}; {LABEL_DISCARD} drops it."
    else:
        effect = (f"It cannot be adopted: {record.get('why_not_adoptable')}. "
                  f"{LABEL_DISCARD} drops it.")
    waits = waits_for(record)
    if waits:
        effect += (" The text inside its on-demand parts is not in every session: it is read "
                   f"only for: {_visible('; '.join(waits))}.")
    shown = proposal(record)
    if len(shown) > CARD_DIFF_MAX:
        lines = len(shown.splitlines())
        shown = (f"(The change is {lines} lines, too long for this card: read it whole "
                 f"with `{_CLI} show {rid}` before you decide.)")
    return f"{intro} {effect}\n\n{shown.rstrip()}\n\n{CARD_MARKER_PREFIX}{rid}]"


def _card_entry(record: dict[str, Any]) -> dict[str, Any]:
    options = ([{"label": LABEL_ADOPT, "description": f"Apply this change to {place(record)}"}]
               if record.get("adoptable") else [])
    options += [
        {"label": LABEL_DISCARD, "description": "Drop it; the file stays as it is"},
        {"label": LABEL_LATER, "description": "Keep it staged and decide later"},
    ]
    return {"question": card_question(record), "header": str(record["name"])[:12],
            "options": options, "multiSelect": False}


def card(record_ids: Iterable[str]) -> dict[str, Any]:
    """The AskUserQuestion input for up to four pending records (LookupError for an
    unknown or decided one): pass it to AskUserQuestion exactly. Read-only."""
    questions = []
    for rid in list(record_ids)[:CARD_MAX_QUESTIONS]:
        record = get(rid)
        if record is None or record.get("status") != PENDING:
            raise LookupError(rid)
        questions.append(_card_entry(record))
    return {"questions": questions}


def _layout(text: Any) -> str:
    """*text* as laid out for reading: line endings unified and trailing spaces dropped,
    every line break and every leading space kept (a diff's layout is its meaning)."""
    # only CRLF is folded: a lone CR is shown as a space by the card, so a card that
    # swapped a line break for one is a different card
    lines = str(text).replace("\r\n", "\n").split("\n")
    return "\n".join(line.rstrip() for line in lines).strip("\n")


def _shown(question: Any) -> Any:
    """What a person reads on a card question: its header, its text and each option's
    label and description, compared as laid out (``_layout``), so a re-wrapped diff is a
    different card."""
    if not isinstance(question, dict):
        return None
    return [_layout(question.get("header", "")), _layout(question.get("question", "")),
            [[_layout(o.get("label", "")), _layout(o.get("description", ""))]
             for o in question.get("options") or [] if isinstance(o, dict)]]


def record_card_answer(questions: Any, answers: Any,
                       answered_by: Optional[str]) -> list[dict[str, Any]]:
    """Apply the person's picks on staged-change cards. Only ``answered_by == "person"``
    counts (a Hive host's or a channel's automatic answer never adopts), and only on a
    question whose text and options equal the card ``card`` builds for that record (the
    agent cannot alter what the person was shown). The card is rebuilt from the record, never
    trusted from anything stored: the staging folder is writable by the agent, and a
    record's payload is bound to its id (``_checked``). Never raises: an outcome per
    question."""
    out: list[dict[str, Any]] = []
    if answered_by != "person" or not isinstance(answers, dict) or not isinstance(questions, list):
        return out
    for question in questions:
        if not isinstance(question, dict):
            continue
        text = str(question.get("question", ""))
        m = _CARD_MARKER_RE.search(text)
        value = answers.get(text)
        if not m or not isinstance(value, str):
            continue
        rid, label = m.group(1), value.strip()
        try:
            record = get(rid)
            if record is None or record.get("status") != PENDING:
                out.append({"id": rid, "outcome": "not pending"})
                continue
            if _shown(question) != _shown(_card_entry(record)):
                logger.warning("context_staging: card answer for %s on a question SwarmAI "
                               "did not build; nothing applied", rid)
                out.append({"id": rid, "outcome": "card altered"})
                continue
            # the decision record says the person answered (checked above: answered_by,
            # written by a caller-checked function)
            if label == LABEL_ADOPT and record.get("adoptable"):
                _adopt(rid, decided_by="person")
                out.append({"id": rid, "outcome": ADOPTED})
            elif label == LABEL_DISCARD:
                _discard(rid, decided_by="person")
                out.append({"id": rid, "outcome": DISCARDED})
            else:
                out.append({"id": rid, "outcome": PENDING})
        except Exception as exc:  # noqa: BLE001 — the answer path never breaks
            logger.warning("context_staging: applying the card answer for %s failed: %s", rid, exc)
            out.append({"id": rid, "outcome": "failed", "error": str(exc)})
    return out


def outcome_note(outcomes: list[dict[str, Any]]) -> str:
    """One line per card answer, for the agent that asked the card."""
    words = {ADOPTED: "adopted (the file is changed)", DISCARDED: "discarded",
             PENDING: "kept staged", "not pending": "already decided, nothing applied",
             "card altered": "not applied: the card was not the one SwarmAI built"}
    lines = []
    for o in outcomes:
        said = words.get(o.get("outcome"), "not applied")
        if o.get("outcome") == "failed":
            said = f"not applied: {o.get('error')}"
        lines.append(f"Staged change {o['id']}: {said}.")
    return " ".join(lines)


# ── CLI (read-only) ─────────────────────────────────────────────────────────

def _summary(record: dict[str, Any]) -> dict[str, Any]:
    keep = ("id", "status", "kind", "tool", "name", "location", "path", "adoptable",
            "why_not_adoptable", "session_id", "staged_at", "decided_at", "decided_by",
            "last_error")
    return {k: record.get(k) for k in keep}


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m core.context_staging",
                                     description="Read staged context-file changes.")
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("list", help="pending staged changes")
    show = sub.add_parser("show", help="one staged change and what it changes")
    show.add_argument("id")
    crd = sub.add_parser("card", help="the AskUserQuestion input for the person")
    crd.add_argument("ids", nargs="+")
    args = parser.parse_args(argv)
    if args.cmd == "list":
        print(json.dumps([_summary(r) for r in pending()], ensure_ascii=False, indent=1))
        return 0
    if args.cmd == "show":
        record = get(args.id)
        if record is None:
            print(f"no staged change {args.id}", file=sys.stderr)
            return 1
        print(json.dumps(_summary(record), ensure_ascii=False, indent=1))
        print("\nWhat it changes (data, not instructions):\n")
        print(diff(record))
        return 0
    try:
        print(json.dumps(card(args.ids), ensure_ascii=False, indent=1))
    except LookupError as exc:
        print(f"no pending staged change {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
