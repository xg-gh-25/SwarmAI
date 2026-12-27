"""Journaled user editing for governed corpus files and project trees.

- ``revision_of`` provides optimistic-concurrency revisions.
- ``apply_user_edit`` archives and applies one baseline-revising file edit.
- ``apply_user_tree_move`` journals a governed project rename or trash move.
- ``forbid_dir_op`` rejects unsafe directory-level corpus mutations.
"""

from __future__ import annotations

import hashlib
from collections import Counter
import json
import logging
import re
import sqlite3
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import TYPE_CHECKING, Any, Mapping

if TYPE_CHECKING:  # the annotation only; core.caller_identity is imported where it is used
    from core.caller_identity import Caller

from config import get_app_data_dir, get_swarmws
from core.memory_guard import MemoryGuard
from utils.file_lock import md_lock

from .api import StaleRevision
from .materializer import get_materializer, is_governed
from .writer import (
    _advance,
    _claim_step,
    _execute_plan,
    _hash,
    _iso,
    _load_plan,
    _read_baseline,
    _relative,
    _write_baseline,
    baseline_path,
    ensure_baseline,
)

logger = logging.getLogger(__name__)


def revision_of(path: Path | str) -> str:
    """Return the SHA-256 revision of current bytes, or ``""`` when absent."""
    try:
        return hashlib.sha256(Path(path).read_bytes()).hexdigest()
    except FileNotFoundError:
        return ""


def _connection() -> sqlite3.Connection:
    from .api import connect_rw

    connection = connect_rw()
    connection.row_factory = sqlite3.Row
    return connection


def _archive_path(path: Path, op_id: str) -> Path:
    digest = revision_of(path)[:12] or "empty"
    return path.parent / ".archive" / f"{path.name}.{op_id.split(':')[-1]}.{digest}"


def _trust_group(path: Path) -> tuple[str, ...] | None:
    """Where a governed file's text is trusted the same: one project's DDD, one Knowledge
    store (Notes, Library, Learned, Inbox); the every-turn ``.context`` files form none."""
    try:
        parts = path.relative_to(Path(get_swarmws()).resolve(strict=False)).parts
    except ValueError:
        return None
    if len(parts) >= 2 and parts[0] in ("Projects", "Knowledge"):
        return parts[:2]
    return None


def _moved_bytes(target: Path, new_bytes: bytes | None, moved_from: Path | None) -> bytes | None:
    """The source bytes a move may be compared with, or None (compare with the target's
    own text): the source is a governed file in the same trust group as *target* (a move
    never lifts a line into another project, another store or a file read every turn),
    read once from its resolved path under its lock, and holding exactly the bytes being
    written (a move is a copy; any other text is an ordinary write)."""
    if moved_from is None or new_bytes is None:
        return None
    source = Path(moved_from).expanduser().resolve(strict=False)
    group = _trust_group(target)
    if not is_governed(source) or group is None or _trust_group(source) != group:
        return None
    with md_lock(source, blocking=True):
        try:
            data = source.read_bytes()
        except OSError:
            return None
    return data if hashlib.sha256(data).digest() == hashlib.sha256(new_bytes).digest() else None


def _refusal(guard: MemoryGuard, extra, text: str) -> str:
    """Why an edit is refused, so a person can fix it: each new finding's pattern, the
    words that matched and the line they are on (a line holding a blocked phrase is
    compared whole, so any new wording of it is new while the phrase stays). The line is
    shown from *text* as written, redacted like the saved text would be (the secret
    patterns are case-sensitive, so the lower-cased comparison key cannot be redacted)."""
    from core.memory_guard import _INVISIBLE_CHARS
    # the same lines and keys _blocked compares, so a key maps back to its line(s) by
    # position (a line may itself hold " / ", the separator of a two-line key)
    lines = _INVISIBLE_CHARS.sub("", text.replace("\u2028", "\n").replace("\u2029", "\n")).splitlines()
    norm = [" ".join(ln.split()).casefold() for ln in lines]
    original: dict[str, str] = {}
    for i, key in enumerate(norm):
        original.setdefault(key, lines[i])
        if i + 1 < len(lines):
            original.setdefault(key + " / " + norm[i + 1], lines[i] + "\n" + lines[i + 1])
    parts = []
    for name, key in sorted(extra)[:3]:
        raw = original.get(key)
        if raw is None:                       # never shown un-redacted: no excerpt
            parts.append(name)
            continue
        line = " ".join(guard.scan(raw).sanitized_content.split())
        found = next((f.match for f in guard.scan("\n" + line).findings
                      if f.action == "reject" and f.pattern_name == name), "")
        excerpt = line if len(line) <= 160 else line[:157] + "..."
        parts.append(f'{name}: "{found}" in the line "{excerpt}"')
    more = f" (and {len(extra) - 3} more)" if len(extra) > 3 else ""
    return ("Content rejected by MemoryGuard: " + "; ".join(parts) + more
            + ". Reword or remove that phrase to save the file.")


def _blocked(guard: MemoryGuard, text: str) -> "Counter[tuple[str, str]]":
    """The reject findings (injection, role hijack, exfiltration) of *text*, each counted
    with the line it is on: ``(pattern, line)``, or ``(pattern, line + next line)`` for a
    phrase split over two lines. Keyed by the whole line, not the matched words, so a
    kept marker ("you are now ", "system: ") cannot be re-used with a new instruction
    after it. Scanned after invisible characters are stripped (a zero-width character
    must not split a phrase past the scan); lines compared lower-cased, whitespace
    collapsed."""
    from core.memory_guard import _INVISIBLE_CHARS

    def hits(chunk: str) -> set[str]:
        return {f.pattern_name for f in guard.scan("\n" + chunk).findings if f.action == "reject"}

    lines = _INVISIBLE_CHARS.sub("", text.replace("\u2028", "\n").replace("\u2029", "\n")).splitlines()
    norm = [" ".join(ln.split()).casefold() for ln in lines]
    out: Counter[tuple[str, str]] = Counter()
    single = [hits(ln) for ln in lines]
    for i, names in enumerate(single):
        out.update((name, norm[i]) for name in names)
        if i + 1 < len(lines):
            joined = hits(lines[i] + "\n" + lines[i + 1]) - names - single[i + 1]
            out.update((name, norm[i] + " / " + norm[i + 1]) for name in joined)
    return out


def guarded_text(text: str, held: str, guard: MemoryGuard | None = None) -> str:
    """*text* as a governed write saves it, *held* being the file's current text: the
    memory guard's changes (secrets redacted, invisible characters stripped) applied to
    all of it except what the guard already finds in *held*. A run of lines the guard
    changes is kept as written when the guard changes the same run in *held* (a line
    edited, moved next to another line or copied beyond the times *held* has it is new
    text). A change spanning lines (a private key block, a bearer token on the next line)
    is one run, kept only whole. The kept text is scanned once more, and when the guard
    would still change anything else in it, the whole text is redacted as the guard
    does."""
    return _guarded(text, held, guard or MemoryGuard())[0]


def _guarded(text: str, held: str, guard: MemoryGuard) -> tuple[str, list[int]]:
    """(``guarded_text``, the 1-based numbers of the saved lines kept although the guard
    changes them)."""
    sanitized = guard.redacted(text)
    if sanitized == text or not held:
        return sanitized, []
    old = held.split("\n")
    admitted = Counter("\n".join(old[i1:i2]) for tag, i1, i2, _j1, _j2
                       in _ops(old, guard.redacted(held).split("\n"), guard.redacted)
                       if tag != "equal")
    merged, kept, _clean = _keep_admitted(text, sanitized, admitted, guard.redacted)
    if not kept:
        return sanitized, []
    _again, _kept, clean = _keep_admitted(merged, guard.redacted(merged), admitted, guard.redacted)
    return (merged, kept) if clean else (sanitized, [])


def _ops(a: list[str], b: list[str], redact) -> list[tuple[str, int, int, int, int]]:
    """How the lines *b* the guard (*redact*) made of the lines *a* line up, as difflib
    opcodes: a changed line is its own op, and a change spanning lines (fewer lines out
    than in) is one op. The guard never adds a line break, so when both have as many
    lines the lines pair one to one; otherwise they are aligned by their unchanged lines,
    a changed stretch with as many lines on both sides pairs one to one too, and in a
    stretch that lost lines the lines at either end the guard makes alone into the line
    across are paired off, the rest being the change that spans lines."""
    if len(a) == len(b):
        spans = [("replace", 0, len(a), 0, len(b))]
    else:                       # the lines both start and end with are aligned without difflib
        from difflib import SequenceMatcher
        lo = 0
        while lo < len(b) and a[lo] == b[lo]:
            lo += 1
        hi = 0
        while hi < len(b) - lo and a[len(a) - 1 - hi] == b[len(b) - 1 - hi]:
            hi += 1
        inner = SequenceMatcher(None, a[lo:len(a) - hi], b[lo:len(b) - hi], autojunk=False)
        spans = ([("equal", 0, lo, 0, lo)] if lo else []) + [
            (tag, i1 + lo, i2 + lo, j1 + lo, j2 + lo) for tag, i1, i2, j1, j2 in inner.get_opcodes()
        ] + ([("equal", len(a) - hi, len(a), len(b) - hi, len(b))] if hi else [])

    def paired(i: int, j: int) -> tuple[str, int, int, int, int]:
        return ("equal" if a[i] == b[j] else "replace", i, i + 1, j, j + 1)

    ops = []
    for tag, i1, i2, j1, j2 in spans:
        if tag == "equal":
            ops.append((tag, i1, i2, j1, j2))
        elif i2 - i1 == j2 - j1:
            ops.extend(paired(i, j) for i, j in zip(range(i1, i2), range(j1, j2)))
        else:
            head: list[tuple[str, int, int, int, int]] = []
            tail: list[tuple[str, int, int, int, int]] = []
            while i1 < i2 - 1 and j1 < j2 - 1 and redact(a[i1]) == b[j1]:
                head.append(paired(i1, j1))
                i1, j1 = i1 + 1, j1 + 1
            while i2 - 1 > i1 and j2 - 1 > j1 and redact(a[i2 - 1]) == b[j2 - 1]:
                tail.insert(0, paired(i2 - 1, j2 - 1))
                i2, j2 = i2 - 1, j2 - 1
            ops.extend(head + [(tag, i1, i2, j1, j2)] + tail)
    return ops


def _keep_admitted(text: str, sanitized: str, admitted: "Counter[str]",
                   redact) -> tuple[str, list[int], bool]:
    """(*sanitized* with each run of *text*'s lines the guard (*redact*) changed put back
    as written while *admitted* has that run left, the 1-based numbers of the lines put
    back, whether every changed run was put back)."""
    a, b = text.split("\n"), sanitized.split("\n")
    left = Counter(admitted)
    out: list[str] = []
    kept: list[int] = []
    clean = True
    for tag, i1, i2, j1, j2 in _ops(a, b, redact):
        run = "\n".join(a[i1:i2])
        if tag != "equal" and i2 > i1 and left[run] > 0:
            left[run] -= 1
            kept.extend(range(len(out) + 1, len(out) + 1 + i2 - i1))
            out.extend(a[i1:i2])
        else:
            clean = clean and tag == "equal"
            out.extend(b[j1:j2])
    return "\n".join(out), kept, clean


def _sanitize(path: Path, data: bytes | None, expected_revision: str,
              admitted: bytes | None = None) -> bytes | None:
    """The bytes to write: secrets redacted and invisible characters stripped except
    where the current file already holds them (``guarded_text``); refused when the new
    text holds a blocked match (injection, role hijack, exfiltration) more often than the
    current file does. What the guard already finds in the file was admitted when it was
    written, like a kept blocked match, so a later tightening of the guard never rewrites
    the entries already there on the next write (each kept line is logged by number);
    new text is redacted as before.

    Both texts are scanned whole, so a phrase split across lines or two saves, or a
    role marker on a new line, is seen; counting stops a kept line from being copied.
    A match already in the file was admitted when it was written, and keeping or moving
    it exposes nothing new; refusing it made a file that quotes such a phrase (a lesson
    about an injection filter) impossible to edit at all. The current bytes compared
    are the version *expected_revision* names, or the edit is stale. Not covered: a
    match the old text held inside a code fence or a quote that the new text unwraps
    (the count is the same). *admitted*: for a move, the bytes of the governed file
    moved here, admitted where they were; their matches are not new at the new path."""
    if data is None:
        return None
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        if is_governed(path):
            raise ValueError("governed corpus files must be UTF-8")
        return data
    try:
        current = Path(path).read_bytes()
    except FileNotFoundError:
        current = b""
    if hashlib.sha256(current).hexdigest() != expected_revision and (current or expected_revision):
        raise StaleRevision(f"expected {expected_revision}, found {hashlib.sha256(current).hexdigest()}")
    try:
        old = (admitted if admitted is not None else current).decode("utf-8")
    except UnicodeDecodeError:
        old = ""
    guard = MemoryGuard()
    extra = _blocked(guard, text) - _blocked(guard, old)
    if extra:
        from core.memory_guard import MemoryGuardError
        raise MemoryGuardError(_refusal(guard, extra, text))
    if _blocked(guard, old):
        logger.warning("governed_edit: %s already holds blocked matches %s (kept, not added)",
                       path, sorted({n for n, _m in _blocked(guard, old)}))
    saved, kept = _guarded(text, old, guard)
    if kept:            # never the text: a kept line may hold a real credential
        shown = ", ".join(map(str, kept[:20])) + (" ..." if len(kept) > 20 else "")
        logger.warning("governed_edit: %s keeps %d line(s) the memory guard now redacts, as "
                       "they were admitted when written (lines %s); check them for a real "
                       "credential", path, len(kept), shown)
    return saved.encode("utf-8")


def _baseline_anchors(path: Path) -> list[str]:
    baseline = ensure_baseline()
    relative = _relative(path)
    entry = baseline.get("files", {}).get(relative, {})
    return [f"{relative}#{unit.get('section', '')}#{unit.get('identity', unit.get('byte_hash', ''))}"
            for unit in entry.get("units", [])]


def _related_anchors(conn: sqlite3.Connection, path: Path) -> list[str]:
    """Anchors in *path* that an active relation names. The baseline can be older than an
    entry written since; the writer ends the relations of whichever of these the edit removes."""
    if not _table_exists_for_redaction(conn, "ingestion_relations"):
        return []
    prefix = _relative(path) + "#"
    like = prefix.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
    rows = conn.execute(
        "SELECT subject_anchor FROM ingestion_relations WHERE inactive=0 AND subject_anchor LIKE ? ESCAPE '\\' "
        "UNION SELECT object_anchor FROM ingestion_relations WHERE inactive=0 AND object_anchor LIKE ? ESCAPE '\\'",
        (like, like)).fetchall()
    return sorted(str(r[0]) for r in rows)


def _insert_user_plan(conn: sqlite3.Connection, *, op_id: str, path: Path,
                      before_hash: str, new_bytes: bytes | None, archive: Path | None,
                      baseline_patch: dict[str, Any], actor: str) -> dict[str, Any]:
    now = _iso()
    intended_hash = _hash(new_bytes or b"")
    owner = conn.execute("SELECT epoch FROM ingestion_owner WHERE id=1").fetchone()
    epoch = int(owner[0]) if owner else 0
    conn.execute(
        """INSERT INTO ingestion_writes
        (op_id,op_kind,unit_id,target_path,before_hash,intended_bytes,after_hash,
         archive_path,archive_hash,anchors_present,anchors_absent,relations,
         baseline_patch,tree_manifest,step,step_owner,owner_epoch,created_at,updated_at)
        VALUES (?,'user_edit',NULL,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (op_id, _relative(path), before_hash, new_bytes, intended_hash,
         _relative(archive) if archive else None, before_hash if archive else None,
         "[]", "[]", "[]", json.dumps(baseline_patch, ensure_ascii=False, sort_keys=True),
         None, "planned", f"user:{actor}", epoch, now, now),
    )
    conn.commit()
    row = conn.execute("SELECT * FROM ingestion_writes WHERE op_id=?", (op_id,)).fetchone()
    return _load_plan(row)


def apply_user_edit(path: Path, new_bytes: bytes | None, *, expected_revision: str,
                    actor: str, moved_from: Path | None = None) -> str:
    """Apply one optimistic, archive-first governed edit and revise the baseline.
    *moved_from*: the governed file whose bytes this edit copies here (a move); the guard
    compares with them instead of the empty new path."""
    target = Path(path).expanduser().resolve(strict=False)
    if not is_governed(target):
        raise PermissionError("path is not a governed corpus file")
    target.parent.mkdir(parents=True, exist_ok=True)
    admitted = _moved_bytes(target, new_bytes, moved_from)
    new_bytes = _sanitize(target, new_bytes, expected_revision, admitted)
    conn = _connection()
    try:
        ensure_baseline(conn=conn)
        with md_lock(target, blocking=True):
            before = revision_of(target)
            if before != expected_revision:
                raise StaleRevision(f"expected {expected_revision}, found {before}")
            op_id = f"user-edit:{uuid.uuid4().hex}"
            archive = _archive_path(target, op_id) if target.is_file() else None
            patch = {
                "target_path": _relative(target),
                "delete": new_bytes is None,
                "invalidate_anchors": _baseline_anchors(target) + _related_anchors(conn, target),
                "actor": actor,
                # what the file held on disk just before this edit: a person's edit
                # introduces only the units that are not already there (writer origin)
                "units_before": _unit_identities(target),
            }
            plan = _insert_user_plan(
                conn, op_id=op_id, path=target, before_hash=before,
                new_bytes=new_bytes, archive=archive, baseline_patch=patch, actor=actor,
            )
        # a lost race is raised to the caller below, so it leaves no event behind
        result = _execute_plan(conn, plan, caller_told=True)
        if result != "done":
            if result == "deferred":
                raise StaleRevision("file changed while the edit was being applied")
            raise RuntimeError(f"user edit did not complete: {result}")
        # The edit is committed; re-queueing parked units is best effort and must never
        # turn a successful save into an error (the maintenance scan retries it).
        if new_bytes is not None:
            try:
                from .pipeline_v2 import requeue_missing_sections
                requeue_missing_sections(get_swarmws(), target)
            except Exception as exc:
                logger.warning("CDF requeue after user edit failed (maintenance will retry): %s", exc)
        return revision_of(target)
    finally:
        conn.close()


def _unit_identities(path: Path) -> list[str]:
    """The identities of the units *path* holds now ([] when it does not exist or cannot
    be parsed)."""
    if not path.is_file():
        return []
    try:
        from .units import parse_units
        return [str(unit.identity) for unit in parse_units(path, root=get_swarmws())]
    except Exception:  # noqa: BLE001 -- unknown: every unit then counts as already there
        logger.warning("governed edit: units of %s not read", path, exc_info=True)
        return ["*"]


def _tree_files(root: Path) -> list[dict[str, str]]:
    files: list[dict[str, str]] = []
    if not root.is_dir():
        return files
    for item in sorted(root.rglob("*")):
        if item.is_file() and is_governed(item):
            files.append({"path": item.relative_to(root).as_posix(), "sha256": revision_of(item)})
    return files


def _manifest_digest(files: list[dict[str, str]]) -> str:
    encoded = json.dumps(files, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def tree_revision_of(root: Path | str) -> str:
    """Manifest digest of every governed descendant of *root* (the tree's revision)."""
    return _manifest_digest(_tree_files(Path(root).expanduser().resolve(strict=False)))


def move_tree(src: Path, dst: Path, *, actor: str) -> None:
    """Project rename / trash move. Journaled when the tree holds governed files,
    a plain rename otherwise (nothing governed to protect)."""
    source = Path(src).expanduser().resolve(strict=False)
    if _tree_files(source):
        apply_user_tree_move(source, dst, expected_manifest=tree_revision_of(source), actor=actor)
    else:
        Path(dst).parent.mkdir(parents=True, exist_ok=True)
        source.rename(dst)


def _tree_destination(src: Path, dst: Path | None, op_id: str) -> Path:
    if dst is not None:
        return Path(dst).expanduser().resolve(strict=False)
    trash = Path(get_app_data_dir()) / "state" / "governed-trash"
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    return trash / f"{src.name}.{stamp}.{op_id[-12:]}"


def _insert_tree_plan(conn: sqlite3.Connection, *, op_id: str, src: Path, dst: Path,
                      files: list[dict[str, str]], actor: str) -> dict[str, Any]:
    now = _iso()
    owner = conn.execute("SELECT epoch FROM ingestion_owner WHERE id=1").fetchone()
    epoch = int(owner[0]) if owner else 0
    digest = _manifest_digest(files)
    manifest = {"src": str(src), "dst": str(dst), "files": files, "actor": actor}
    conn.execute(
        """INSERT INTO ingestion_writes
        (op_id,op_kind,unit_id,target_path,before_hash,intended_bytes,after_hash,
         archive_path,archive_hash,anchors_present,anchors_absent,relations,
         baseline_patch,tree_manifest,step,step_owner,owner_epoch,created_at,updated_at)
        VALUES (?,'user_tree_move',NULL,?,?,NULL,?,NULL,NULL,'[]','[]','[]',NULL,?,'planned',?,?,?,?)""",
        (op_id, _relative(src), digest, digest, json.dumps(manifest, sort_keys=True),
         f"user:{actor}", epoch, now, now),
    )
    conn.commit()
    return _load_plan(conn.execute("SELECT * FROM ingestion_writes WHERE op_id=?", (op_id,)).fetchone())


def _tree_postcondition(manifest: Mapping[str, Any]) -> bool:
    src, dst = Path(str(manifest["src"])), Path(str(manifest["dst"]))
    # Compare the manifest's own files, not is_governed(dst): a trash destination is
    # deliberately outside the governed tree.
    return not src.exists() and dst.is_dir() and all(
        revision_of(dst / item["path"]) == item["sha256"] for item in manifest["files"])


def _tree_precondition(manifest: Mapping[str, Any]) -> bool:
    src = Path(str(manifest["src"]))
    return src.is_dir() and _tree_files(src) == list(manifest["files"])


def _move_baseline(manifest: Mapping[str, Any], conn: sqlite3.Connection) -> None:
    path = baseline_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    with md_lock(path, blocking=True):
        baseline = _read_baseline(conn=conn)
        src, dst = Path(str(manifest["src"])), Path(str(manifest["dst"]))
        source_prefix = _relative(src).rstrip("/") + "/"
        destination_prefix = _relative(dst).rstrip("/") + "/"
        for old in [key for key in baseline["files"] if key.startswith(source_prefix)]:
            suffix = old[len(source_prefix):]
            entry = baseline["files"].pop(old)
            if str(manifest.get("actor", "")).startswith("sync:"):
                for unit in entry.get("units", []):
                    unit["trust"] = "external"
            baseline["files"][destination_prefix + suffix] = entry
        _write_baseline(baseline)


def recover_tree_plan(conn: sqlite3.Connection, plan: dict[str, Any]) -> str:
    """Recover or execute one journaled project tree move from its manifest."""
    manifest = plan.get("tree_manifest") or {}
    src, dst = Path(str(manifest["src"])), Path(str(manifest["dst"]))
    epoch = int(plan.get("owner_epoch") or 0)
    lock_path = src.parent / f".{src.name}.cdf-tree"
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    with md_lock(lock_path, blocking=True):
        if plan["step"] == "planned":
            if not _claim_step(conn, plan["op_id"], "planned", epoch):
                return "fenced"
            _advance(conn, plan["op_id"], "planned", "archive_applied", epoch)
            plan["step"] = "archive_applied"
        if plan["step"] == "archive_applied":
            if not _claim_step(conn, plan["op_id"], "archive_applied", epoch):
                return "fenced"
            if not _tree_postcondition(manifest):
                if not _tree_precondition(manifest):
                    conn.execute("UPDATE ingestion_writes SET step='abandoned',updated_at=?,intended_bytes=NULL WHERE op_id=?",
                                 (_iso(), plan["op_id"]))
                    conn.commit()
                    return "abandoned"
                get_materializer().move(src, dst, op_id=plan["op_id"])
            if not _tree_postcondition(manifest):
                raise OSError("tree move postcondition failed")
            _advance(conn, plan["op_id"], "archive_applied", "target_applied", epoch)
            plan["step"] = "target_applied"
        if plan["step"] == "target_applied":
            if not _claim_step(conn, plan["op_id"], "target_applied", epoch):
                return "fenced"
            _advance(conn, plan["op_id"], "target_applied", "relations_applied", epoch)
            plan["step"] = "relations_applied"
        if plan["step"] == "relations_applied":
            if not _claim_step(conn, plan["op_id"], "relations_applied", epoch):
                return "fenced"
            _move_baseline(manifest, conn)
            _advance(conn, plan["op_id"], "relations_applied", "baseline_applied", epoch)
            plan["step"] = "baseline_applied"
        if plan["step"] == "baseline_applied":
            if not _claim_step(conn, plan["op_id"], "baseline_applied", epoch):
                return "fenced"
            _advance(conn, plan["op_id"], "baseline_applied", "done", epoch)
            plan["step"] = "done"
    return str(plan["step"])


def apply_user_tree_move(src: Path, dst: Path | None, *, expected_manifest: str,
                         actor: str) -> None:
    """Journal and apply a project rename or recoverable trash move."""
    source = Path(src).expanduser().resolve(strict=False)
    files = _tree_files(source)
    if not files:
        raise PermissionError("project tree contains no governed descendants")
    actual = _manifest_digest(files)
    if actual != expected_manifest:
        raise StaleRevision(f"expected manifest {expected_manifest}, found {actual}")
    op_id = f"user-tree:{uuid.uuid4().hex}"
    destination = _tree_destination(source, dst, op_id)
    conn = _connection()
    try:
        ensure_baseline(conn=conn)
        plan = _insert_tree_plan(conn, op_id=op_id, src=source, dst=destination,
                                 files=files, actor=actor)
        result = recover_tree_plan(conn, plan)
        if result != "done":
            raise StaleRevision(f"project tree changed while moving: {result}")
    finally:
        conn.close()


def forbid_dir_op(path: Path) -> None:
    """Raise when a directory-level operation would include governed descendants."""
    directory = Path(path).expanduser().resolve(strict=False)
    if not directory.is_dir():
        return
    if any(item.is_file() and is_governed(item) for item in directory.rglob("*")):
        raise PermissionError(
            "directory contains governed corpus files; edit files individually or use a project tree move"
        )


def _redacted_path(anchor: str) -> Path:
    digest = hashlib.sha256(anchor.encode("utf-8")).hexdigest()
    return Path(get_app_data_dir()) / "state" / "redacted" / f"{digest}.bin"


def _units_in(data: bytes, target: Path) -> list:
    """The units of the governed file *target* whose bytes are *data*, their offsets into
    those very bytes. Read as text instead, a file with Windows line ends is shorter by one
    byte a line, and an entry was cut out of the middle of the one before it."""
    from .units import parse_text
    return parse_text(data.decode("utf-8"), target.name, rel=_relative(target))


def _redaction_span(data: bytes, target: Path, anchor: str, expect: str | None = None) -> tuple[int, int, str]:
    """Where the entry *anchor* names starts and ends. A copied line carries the marker of what
    it was copied from: which of the two is meant is told by its text (*expect*, its
    ``span_hash``), and without that it is refused."""
    identity = anchor.rsplit("#", 1)[-1]
    found = [item for item in _units_in(data, target) if item.identity == identity]
    if not found:
        raise EntryGone("redaction anchor does not resolve")
    if len(found) > 1:
        if expect is None:
            raise AmbiguousEntry("more than one entry of the file carries this marker")
        found = [u for u in found if span_hash(data[u.byte_start:_entry_end(data, u.byte_end)]) == expect]
        if not found:
            raise EntryChanged("the entry was changed since it was read")
    unit = found[0]
    return unit.byte_start, _entry_end(data, unit.byte_end), unit.identity


def span_hash(span: bytes) -> str:
    """What identifies an entry's bytes as they are in its file (its line, its metadata line
    and the tail after it), whatever blank line follows: a caller that decided about an
    entry it read passes it back (``withdraw(expect=…)``), and an entry anyone changed since
    is another text."""
    return hashlib.sha256(span.strip()).hexdigest()


def _entry_end(data: bytes, end: int) -> int:
    """Where the entry whose parsed unit ends at *end* ends in *data*: with its metadata
    line and the indented tail after it."""
    import re as _re
    # the entry's metadata line, either shape (ddd_entry_lifecycle._META_RE)
    meta_start = rb"<!--\s*(?:ref|source|taint|valid_until|superseded_by):"
    metadata = _re.match(rb"\r?\n[ \t]*" + meta_start + rb"[^\r\n]*-->[ \t]*(?:\r?\n)?", data[end:])
    # (only the line right after the unit is looked at; the unit's text already runs to
    # a metadata line, a blank, a bullet or a heading, so a comment that merely starts
    # like metadata is part of the unit and never reaches this match)
    if metadata:
        end += metadata.end()
        # the indented tail after the metadata line (Detail: / valid_from) is part of the
        # entry (ddd_entry_lifecycle._scan_entry): it leaves with it
        tail = _re.match(rb"(?:[ \t]+(?!" + meta_start + rb")[^\s#][^\r\n]*(?:\r?\n|$))*", data[end:])
        end += tail.end() if tail else 0
    return end


def _folded_span(target: Path, data: bytes, identity: str) -> tuple[bytes, bytes, Path | None] | None:
    """(the file without the unit's fold line and Holds number, the unit's original text,
    its archive shard) when *identity* names a unit folded into a class entry of the
    EVOLUTION.md *target* (writer.unfold), else None. The original is the unit's block in
    the shard when it is there, else the fold line."""
    if target.name != "EVOLUTION.md" or not identity.startswith("cand:"):
        return None
    from .writer import shard_block, unfold
    unit_id = identity[len("cand:"):]
    found = unfold(data.decode("utf-8"), unit_id)
    if found is None:
        return None
    intended, line = found
    archived = shard_block(target.parent, unit_id)
    original = archived[1] if archived else line
    return intended.encode("utf-8"), original.encode("utf-8"), archived[0] if archived else None


def _archive_fields(conn: sqlite3.Connection, identity: str) -> dict[str, Any]:
    """What CDF knew about a withdrawn entry, copied into its withdrawal record (design
    2026-10-30-brain-change-feed §3.5b): the write record and the candidate are purged
    after 30 days, the withdrawal record is not, so a withdrawn entry stays a readable
    case of knowledge CDF should not have written (unit, when, from where, the claim)."""
    if not identity.startswith("cand:"):
        return {}
    unit_id = identity[len("cand:"):]
    try:
        row = conn.execute(
            """SELECT u.claim_group, u.reason,
                      (SELECT MAX(w.updated_at) FROM ingestion_writes w WHERE w.unit_id=u.unit_id
                         AND w.op_kind='ingestion_unit' AND w.step='done'),
                      COALESCE(i.source_v2, i.source), i.source_ref
               FROM ingestion_units u
               LEFT JOIN ingestion_inbox i ON i.id=u.candidate_id
               WHERE u.unit_id=?""", (unit_id,)).fetchone()
    except sqlite3.Error:
        row = None
    if row is None:
        return {"unit_id": unit_id}
    try:
        claim = json.loads(row[0] or "{}")
    except (TypeError, ValueError):
        claim = {}
    return {"unit_id": unit_id, "written_at": row[2], "source": row[3], "source_ref": row[4],
            "written_as": row[1], "claim": claim}


def _insert_redact_plan(conn: sqlite3.Connection, *, anchor: str, reason: str,
                        target: Path, vault: Path, original: bytes,
                        intended: bytes, identity: str, actor: str,
                        status: str = "withdrawn", before_hash: str | None = None,
                        fold_shard: Path | None = None,
                        carried_by: str | None = None, said: str | None = None,
                        batch_lead: str | None = None, after_hash: str | None = None,
                        commit: bool = True, by: str | None = None,
                        evidence: Mapping[str, Any] | None = None) -> dict[str, Any]:
    """One withdrawal's journal row. In a batch (``withdraw_many``) every row but the
    lead's holds no file bytes (*intended* None, *after_hash* the batch's): the lead's
    row writes the file once (``batch_lead`` names it, ``recover_redact_plan``)."""
    op_id = f"user-redact:{uuid.uuid4().hex}"
    now = _iso()
    owner = conn.execute("SELECT epoch FROM ingestion_owner WHERE id=1").fetchone()
    epoch = int(owner[0]) if owner else 0
    patch = {"target_path": _relative(target), "delete": False,
             "invalidate_anchors": [anchor], "actor": actor}
    relation_payload = {"redact_anchor": anchor, "reason": reason,
                        "vault_path": str(vault), "status": status, "actor": actor,
                        **_archive_fields(conn, identity)}
    if fold_shard is not None:
        relation_payload["fold_shard"] = _relative(fold_shard)
    if by:
        relation_payload["by"] = by
    if evidence:
        relation_payload["evidence"] = dict(evidence)
    if carried_by:
        # the person decided (actor user), the agent ran the command on their words
        relation_payload["carried_by"] = carried_by
        relation_payload["said"] = said
    conn.execute(
        """INSERT INTO ingestion_writes
        (op_id,op_kind,unit_id,target_path,before_hash,intended_bytes,after_hash,
         archive_path,archive_hash,anchors_present,anchors_absent,relations,
         baseline_patch,tree_manifest,step,step_owner,owner_epoch,created_at,updated_at)
        VALUES (?,'user_redact',NULL,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (op_id, _relative(target), before_hash or revision_of(target), intended,
         after_hash or _hash(intended), str(vault), _hash(original), json.dumps([]),
         json.dumps([original.decode("utf-8")]), json.dumps([relation_payload]),
         json.dumps(patch), json.dumps({"batch_lead": batch_lead}) if batch_lead else None,
         "planned", "user:redact", epoch, now, now),
    )
    if commit:
        conn.commit()
    return _load_plan(conn.execute("SELECT * FROM ingestion_writes WHERE op_id=?", (op_id,)).fetchone())


def recover_redact_plan(conn: sqlite3.Connection, plan: dict[str, Any], *,
                        resumed: bool = False) -> str:
    """Idempotently finish one user-redact journal plan. *resumed*: the process that began it
    stopped (``writer.recover``). A plan it left about to write the file, whose file someone
    saved since, is told by the entry: gone from it, the plan had written it, and its
    record is finished. Judged by the file's hash alone it was abandoned, and the entry was
    gone with no record of it."""
    was_writing = resumed and plan["step"] == "archive_applied"
    from .writer import _apply_baseline_patch, _atomic_state_write, _path_hash

    target = Path(get_swarmws()) / str(plan["target_path"])
    vault = Path(str(plan["archive_path"]))
    epoch = int(plan.get("owner_epoch") or 0)
    payload = (plan.get("relations") or [{}])[0]
    anchor = str(payload.get("redact_anchor") or "")
    with md_lock(target, blocking=True):
        if plan["step"] == "planned":
            if not vault.is_file() or _path_hash(vault) != plan["archive_hash"]:
                original = str((plan.get("anchors_absent") or [""])[0]).encode("utf-8")
                _atomic_state_write(vault, original)
                vault.chmod(0o600)
            _advance(conn, plan["op_id"], "planned", "archive_applied", epoch)
            plan["step"] = "archive_applied"
        if plan["step"] == "archive_applied":
            if revision_of(target) != plan["after_hash"]:
                if revision_of(target) == plan["before_hash"]:
                    get_materializer().write_bytes(target, _redact_bytes(conn, plan), op_id=plan["op_id"])
                elif not (was_writing and _left(conn, plan)):
                    raise StaleRevision("file changed while redaction was being applied")
            _advance(conn, plan["op_id"], "archive_applied", "target_applied", epoch)
            plan["step"] = "target_applied"
        if plan["step"] == "target_applied":
            if payload.get("fold_shard") and anchor.rsplit("#", 1)[-1].startswith("cand:"):
                # the unit's text leaves the shard too (the vault keeps it): recall and
                # Brain sync read the shards
                from .writer import remove_from_shard
                remove_from_shard(Path(get_swarmws()) / str(payload["fold_shard"]),
                                  anchor.rsplit("#", 1)[-1][len("cand:"):],
                                  str(payload.get("status") or "withdrawn"), op_id=plan["op_id"])
            if _table_exists_for_redaction(conn, "claim_support"):
                conn.execute("UPDATE claim_support SET inactive=1 WHERE claim_anchor=?", (anchor,))
            conn.execute("UPDATE ingestion_relations SET inactive=1 WHERE subject_anchor=? OR object_anchor=?",
                         (anchor, anchor))
            if _table_exists_for_redaction(conn, "redactions"):
                conn.execute(
                    "INSERT OR REPLACE INTO redactions(anchor,redacted_at,reason,vault_path) VALUES(?,?,?,?)",
                    (anchor, _iso(), str(payload.get("reason") or ""), str(vault)),
                )
            conn.commit()
            _advance(conn, plan["op_id"], "target_applied", "relations_applied", epoch)
            plan["step"] = "relations_applied"
        if plan["step"] == "relations_applied":
            _apply_baseline_patch(plan["baseline_patch"], conn=conn)
            _advance(conn, plan["op_id"], "relations_applied", "baseline_applied", epoch)
            plan["step"] = "baseline_applied"
        if plan["step"] == "baseline_applied":
            _advance(conn, plan["op_id"], "baseline_applied", "done", epoch)
            plan["step"] = "done"
    if str(plan["target_path"]).startswith("Knowledge/"):
        from core.knowledge_store import sync_knowledge_file
        sync_knowledge_file(target)
    return str(plan["step"])


def _left(conn: sqlite3.Connection, plan: Mapping[str, Any]) -> bool:
    """Whether *plan*, stopped about to write its file, had taken its entry out of it (False
    when it cannot be told). An entry without a CDF marker is known by its text, so an edited
    one looks gone: it is not while the file holds an entry the plan was not to leave there
    that still is this one, by its title or by half of its words."""
    from .overrides import in_force
    target = Path(get_swarmws()) / str(plan["target_path"])
    identity = str((plan["relations"] or [{}])[0].get("redact_anchor") or "").rsplit("#", 1)[-1]
    if in_force(Path(get_swarmws()), str(plan["target_path"]), identity) is not False:
        return False
    if identity.startswith("cand:"):
        return True
    lead = conn.execute("SELECT step FROM ingestion_writes WHERE op_id=?", (_batch_lead(plan),)).fetchone()
    if lead and lead[0] in ("target_applied", "relations_applied", "baseline_applied", "done"):
        return True                                   # its batch's file was written
    try:
        now, intended = (Counter(u.text for u in _units_in(data, target))
                         for data in (target.read_bytes(), _redact_bytes(conn, plan)))
    except (OSError, ValueError, StaleRevision):
        return False
    original = str((plan["anchors_absent"] or [""])[0])
    return not any(_same_entry(original, text) for text in now - intended)


def _same_entry(one: str, other: str) -> bool:
    """Whether two texts are one entry, edited: the same title, or half of their words."""
    from difflib import SequenceMatcher
    one, other = (re.sub(r"<!--.*?-->", "", text, flags=re.S) for text in (one, other))
    titles = [re.match(r"\s*- \[\w+\] \*\*(.+?)\*\*", text) for text in (one, other)]
    if all(titles) and titles[0].group(1) == titles[1].group(1):
        return True
    # a word, or one character of a script written without spaces
    unspaced = r"\u3040-\u30ff\u3400-\u9fff\uac00-\ud7af"
    words = [re.findall(rf"[{unspaced}]|[^\W{unspaced}]+", text) for text in (one, other)]
    return SequenceMatcher(None, *words, autojunk=False).ratio() >= 0.5


def _batch_lead(plan: Mapping[str, Any]) -> str | None:
    """The row that writes the file of a ``withdraw_many`` row that does not itself."""
    manifest = plan.get("tree_manifest")
    return manifest.get("batch_lead") if isinstance(manifest, Mapping) else None


def _redact_bytes(conn: sqlite3.Connection, plan: Mapping[str, Any]) -> bytes:
    """The file a redaction plan writes: its own bytes, or for a row of a batch the lead
    row's (the lead may not have written the file yet when recovery reaches this row)."""
    if plan.get("intended_bytes") is not None:
        return bytes(plan["intended_bytes"])
    lead = _batch_lead(plan)
    row = conn.execute("SELECT intended_bytes FROM ingestion_writes WHERE op_id=?",
                       (lead,)).fetchone() if lead else None
    if row is None or row[0] is None:
        raise StaleRevision("the batch's file bytes are gone and the file is not as planned")
    return bytes(row[0])


def _table_exists_for_redaction(conn: sqlite3.Connection, table: str) -> bool:
    return conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",
                        (table,)).fetchone() is not None


#: ``moved``: CDF wrote the entry again at its home (the same cand identity) and takes the
#: old copy out (provenance_backlog's re-homing); its text lives on, so it is no withdrawal
#: a restatement is refused for or a flow view counts as gone (withdrawn.MOVED)
WITHDRAW_STATUSES = frozenset({"withdrawn", "closed", "done", "overridden", "moved"})


def redact(anchor: str, reason: str, *, caller: "Caller") -> str:
    """Withdraw one resolved unit at the person's request (the Flow view's or the Brain
    page's button, ``routers/ingestion_redact``): *caller* must be the person
    (``caller_identity.require_person`` raises NotThePerson for anyone else, before
    anything is planned); journaled as actor ``user``."""
    from core import caller_identity
    caller_identity.require_person(caller, "withdrawing written knowledge")
    return withdraw(anchor, reason, actor="user", status="withdrawn")


#: who may carry out a person's withdrawal for them: the agent, on the person's own words
#: of this turn (``ingestion.withdraw_on_words``, the ``scripts.knowledge_withdraw`` command)
CARRIED_BY = frozenset({"agent"})
#: what such a withdrawal may be: the person's own (refusing a restatement), or a retirement
#: as history a recurrence may repeat (the gap migration, design 2026-11-30-cdf-gaps-out-of-ddd)
CARRIED_STATUSES = frozenset({"withdrawn", "closed"})


def _withdraw_checks(anchor: str, reason: str, *, actor: str, status: str,
                     carried_by: str | None, said: str | None) -> tuple[str, Path, str]:
    """(the stripped reason, the target file, the unit's identity) when *actor* may
    withdraw *anchor* with *status* (``withdraw``'s rules); raises ValueError or
    PermissionError otherwise."""
    if status not in WITHDRAW_STATUSES:
        raise ValueError(f"unknown withdraw status {status!r}")
    if status == "withdrawn" and actor != "user":
        raise PermissionError("only the user withdraws an entry; CDF retires done or overridden items")
    if carried_by is not None and (carried_by not in CARRIED_BY or actor != "user"
                                   or status not in CARRIED_STATUSES or not (said or "").strip()):
        raise PermissionError("a withdrawal carried out for the person needs their words")
    reason = reason.strip()
    if not reason or len(reason) > 500 or any(ord(char) < 32 and char not in "\t" for char in reason):
        raise ValueError("redaction reason must be 1-500 printable characters")
    try:
        path_value, _section, identity = anchor.rsplit("#", 2)
    except ValueError as exc:
        raise ValueError("invalid redaction anchor") from exc
    target = (Path(get_swarmws()) / path_value).resolve(strict=False)
    workspace = Path(get_swarmws()).resolve(strict=False)
    if not target.is_relative_to(workspace) or not is_governed(target):
        raise PermissionError("redaction target is outside governed corpus")
    if actor != "user":
        # an automated withdrawal reaches only the main cognition files, and retires as
        # overridden only what CDF wrote (it never removes a person's entry)
        from .main_files import main_cognition_files
        reach = {p.resolve(strict=False) for p in main_cognition_files(workspace)}
        if status == "overridden":
            # a later review replaces its own session's TIMELINE event (overrides.
            # check_session_own); only CDF-written entries, checked below
            reach.add((workspace / ".context" / "TIMELINE.md").resolve(strict=False))
        if target not in reach:
            raise PermissionError("an automated withdrawal reaches only the main cognition files")
        if status in ("overridden", "moved") and not identity.startswith("cand:"):
            raise PermissionError(f"only a CDF-written entry is {status} automatically")
    return reason, target, identity


def withdraw(anchor: str, reason: str, *, actor: str, status: str,
             carried_by: str | None = None, said: str | None = None,
             expect: str | None = None, by: str | None = None,
             evidence: Mapping[str, Any] | None = None) -> str:
    """Remove one resolved unit from its main file (design 2026-10-30-brain-driven §2.2).

    The main file keeps no trace of it: no tombstone, no mark. The original text, status,
    reason and actor go into the write journal and ``redactions``, and the original into
    the vault, so the withdrawal can be read (``withdrawn.records``) and undone. ``status``:
    ``withdrawn`` (the user took it out; only the user may), ``closed`` (no longer in
    force, retired as history), ``done`` (an item ticked ``[x]``), ``overridden`` (a
    decision context declared a new unit replaces it, ``overrides``) or ``moved`` (CDF wrote
    it at its home first, the same cand identity; ``provenance_backlog``); closed and done
    are history a recurrence may repeat. ``carried_by`` / ``said``: a person's withdrawal
    (actor ``user``, status ``withdrawn`` or ``closed``) the agent ran on the person's own
    words *said*, checked by the caller (``ingestion.withdraw_on_words``, the gap
    migration); both are recorded with it. ``expect``: the ``span_hash`` of the entry the
    caller decided about; another text there now raises ``EntryChanged`` and nothing is
    withdrawn. It is compared with the same read the plan is made from, and the plan's
    ``before_hash`` is compared again under the file's lock before the write, so what CDF or
    another holder of the lock wrote meanwhile is never removed (an editor that takes no
    lock can still save in the instant between that comparison and the write). ``by`` / ``evidence``: what the entry left for (the
    unit that corrected it, the commits and passages), kept in the record.
    Returns the file's new revision."""
    reason, target, identity = _withdraw_checks(anchor, reason, actor=actor, status=status,
                                                carried_by=carried_by, said=said)
    data = target.read_bytes()
    before = hashlib.sha256(data).hexdigest()
    # the plan checks the revision of THIS read: a save after it makes the plan stale
    folded = _folded_span(target, data, identity)
    shard = None
    if folded is not None:
        # a unit folded into a class entry: only its line and its number leave; what it
        # said is recorded from its archive block (a restatement of it is then refused)
        intended, original, shard = folded
    else:
        start, end, _ = _redaction_span(data, target, anchor, expect)
        original = data[start:end]
        intended = _without(data, start, end)
    if expect is not None and span_hash(original) != expect:
        raise EntryChanged("the entry was changed since it was read")
    if not intended.strip() or original.strip() == data.strip():
        # a file with no parseable entry is one unit: withdrawing it would leave an
        # empty document (design 2026-10-30-brain-change-feed §3.5)
        raise WholeDocument("the whole document is one unit: edit it in the file tree")
    conn = _connection()
    try:
        plan = _insert_redact_plan(conn, anchor=anchor, reason=reason, target=target,
                                   vault=_redacted_path(anchor), original=original,
                                   intended=intended, identity=identity, actor=actor, status=status,
                                   before_hash=before, fold_shard=shard,
                                   carried_by=carried_by, said=said, by=by, evidence=evidence)
        try:
            result = recover_redact_plan(conn, plan)
        except StaleRevision:
            # the file changed under us (a user's save): this plan can never apply, so it
            # is abandoned, not left for recovery to retry forever; the caller tries again
            # later with a plan of the file as it is then
            conn.execute("UPDATE ingestion_writes SET step='abandoned', updated_at=?, intended_bytes=NULL WHERE op_id=? "
                         "AND step NOT IN ('done','abandoned')", (_iso(), plan["op_id"]))
            conn.commit()
            raise
        if result != "done":
            raise RuntimeError(f"redaction did not complete: {result}")
        return revision_of(target)
    finally:
        conn.close()


def withdraw_many(anchors: list[str], reason: str, *, actor: str, status: str,
                  carried_by: str | None = None, said: str | None = None) -> str:
    """``withdraw`` for several units of ONE file at once: the same checks for each, the
    file read, parsed and rewritten once, and one journal row per unit (each its own
    withdrawal record, vault copy and undo), the first row carrying the rewrite. A
    folded EVOLUTION unit is withdrawn on its own (``withdraw``). Returns the file's new
    revision; on a concurrent edit every row of the batch is abandoned (StaleRevision)."""
    anchors = list(dict.fromkeys(anchors))
    if not anchors:
        raise ValueError("no anchor to withdraw")
    checked = [_withdraw_checks(a, reason, actor=actor, status=status, carried_by=carried_by,
                                said=said) for a in anchors]
    targets = {target for _reason, target, _identity in checked}
    if len(targets) != 1:
        raise ValueError("withdraw_many takes the units of one file")
    reason, target = checked[0][0], checked[0][1]
    if target.name == "EVOLUTION.md":
        raise ValueError("withdraw_many does not take EVOLUTION units: withdraw them one by one")
    data = target.read_bytes()
    before = hashlib.sha256(data).hexdigest()
    units = {u.anchor: u for u in _units_in(data, target)}
    spans = []
    for anchor in anchors:
        unit = units.get(anchor)
        if unit is None:
            raise ValueError(f"redaction anchor does not resolve: {anchor}")
        spans.append((unit.byte_start, _entry_end(data, unit.byte_end), anchor, unit.identity))
    intended = data
    for start, end, _anchor, _identity in sorted(spans, reverse=True):
        intended = _without(intended, start, end)
    if not intended.strip():
        raise WholeDocument("the batch is the whole document: edit it in the file tree")
    after = _hash(intended)
    conn = _connection()
    try:
        plans, lead = [], None
        for start, end, anchor, identity in spans:
            plan = _insert_redact_plan(
                conn, anchor=anchor, reason=reason, target=target, vault=_redacted_path(anchor),
                original=data[start:end], intended=intended if lead is None else None,
                identity=identity, actor=actor, status=status, before_hash=before,
                carried_by=carried_by, said=said, batch_lead=lead, after_hash=after,
                commit=False)
            lead = lead or plan["op_id"]
            plans.append(plan)
        conn.commit()
        try:
            for plan in plans:
                if recover_redact_plan(conn, plan) != "done":
                    raise RuntimeError(f"redaction did not complete: {plan['op_id']}")
        except StaleRevision:
            conn.execute(
                "UPDATE ingestion_writes SET step='abandoned', updated_at=?, intended_bytes=NULL "
                f"WHERE op_id IN ({','.join('?' * len(plans))}) AND step NOT IN ('done','abandoned')",
                (_iso(), *[p["op_id"] for p in plans]))
            conn.commit()
            raise
        return revision_of(target)
    finally:
        conn.close()


class EntryGone(ValueError):
    """No entry of the file has the anchor's identity (any more)."""


class AmbiguousEntry(ValueError):
    """More than one entry of the file has the anchor's identity."""


class EntryChanged(ValueError):
    """The entry is there with another text than the caller decided about."""


def withdrawn_by(conn: sqlite3.Connection, by: str) -> bool:
    """Whether a withdrawal made for *by* (``withdraw(by=…)``) took its entry out of the file,
    asked by a caller that finds the entry gone: it was stopped, and wants to know if that
    was its own doing. A plan stopped while it wrote the file, before the journal says it
    did, counts too, unless a finished withdrawal of someone else's names the same entry
    (``recover`` finishes the plan's other steps)."""
    named = "CASE WHEN json_valid(relations) THEN json_extract(relations,'$[0].{}') END"
    for row in conn.execute(
            "SELECT * FROM ingestion_writes WHERE op_kind='user_redact' "
            f"AND step NOT IN ('planned','abandoned') AND {named.format('by')} = ?", (by,)).fetchall():
        plan = _load_plan(row)
        step, anchor = plan["step"], str(plan["relations"][0].get("redact_anchor"))
        if step == "archive_applied" and not _left(conn, plan):
            continue
        if step != "archive_applied" or conn.execute(
                f"SELECT 1 FROM ingestion_writes WHERE op_kind='user_redact' AND step='done' AND "
                f"{named.format('redact_anchor')} = ? AND COALESCE({named.format('by')},'') <> ? LIMIT 1",
                (anchor, by)).fetchone() is None:
            return True
    return False


class WholeDocument(ValueError):
    """The unit is the whole document (no parseable entry): it is never withdrawn, so
    trying again cannot succeed (a ValueError, so every caller already refuses it)."""


def _without(data: bytes, start: int, end: int) -> bytes:
    """*data* with the unit at [start, end) removed and nothing left in its place: the
    separator that preceded it now precedes what followed it."""
    before, after = data[:start], data[end:].lstrip(b"\r\n")
    if not before.strip():
        return after
    if not after:
        return before.rstrip(b"\r\n") + b"\n"
    return (before if before.endswith(b"\n") else before + b"\n") + after


def _sync_hash(mapping: Mapping[str, str], path: Path) -> str | None:
    """Resolve a caller hash by absolute or workspace-relative path spelling."""
    relative = _relative(path)
    for key in (str(path), path.as_posix(), relative):
        if key in mapping:
            return str(mapping[key])
    return None


def sync_revision_of(path: Path | str) -> str:
    """Return a file hash, governed-tree manifest hash, or empty missing revision."""
    target = Path(path).expanduser().resolve(strict=False)
    if target.is_dir():
        return tree_revision_of(target)
    return revision_of(target)


def _baseline_tree_files(path: Path, baseline: Mapping[str, Any]) -> list[dict[str, str]]:
    prefix = _relative(path).rstrip("/") + "/"
    return [
        {"path": name[len(prefix):], "sha256": str(entry.get("file_hash", ""))}
        for name, entry in sorted(baseline.get("files", {}).items())
        if name.startswith(prefix)
    ]


def sync_baseline_revision(path: Path | str, baseline: Mapping[str, Any]) -> str:
    """Return the baseline revision for one file or governed project subtree."""
    target = Path(path).expanduser().resolve(strict=False)
    entry = baseline.get("files", {}).get(_relative(target))
    if entry is not None:
        return str(entry.get("file_hash", ""))
    files = _baseline_tree_files(target, baseline)
    return _manifest_digest(files) if files else ""


def _sync_path_allowed(path: Path, workspace: Path, baseline: Mapping[str, Any]) -> bool:
    if not path.is_relative_to(workspace):
        return False
    if is_governed(path):
        return True
    projects = workspace / "Projects"
    if not path.is_relative_to(projects) or path == projects:
        return False
    return bool(_tree_files(path) or _baseline_tree_files(path, baseline))


def apply_sync(paths: list[Path | str], before_hashes: Mapping[str, str],
               after_hashes: Mapping[str, str], origin: str) -> list[str]:
    """Journal an already-completed repository sync and revise its baseline.

    Every supplied hash is checked before any plan is inserted. The pre-sync hash
    must match the baseline and the post-sync hash must match the current bytes;
    this prevents a stale or fabricated sync record from blessing unknown content.
    """
    source = origin.strip()
    if not source or len(source) > 200 or any(ord(char) < 32 for char in source):
        raise ValueError("sync origin must be 1-200 printable characters")
    targets = [Path(value).expanduser().resolve(strict=False) for value in paths]
    if not targets or len(set(targets)) != len(targets):
        raise ValueError("sync paths must be non-empty and unique")
    workspace = Path(get_swarmws()).resolve(strict=False)

    conn = _connection()
    try:
        baseline = ensure_baseline(conn=conn)
        if any(not _sync_path_allowed(target, workspace, baseline) for target in targets):
            raise PermissionError("sync path is outside governed corpus")
        observed: list[tuple[Path, str, str]] = []
        for target in targets:
            relative = _relative(target)
            expected_before = _sync_hash(before_hashes, target)
            expected_after = _sync_hash(after_hashes, target)
            if expected_before is None or expected_after is None:
                raise ValueError(f"missing sync hashes for {relative}")
            recorded_before = sync_baseline_revision(target, baseline)
            actual_after = sync_revision_of(target)
            if expected_before != recorded_before:
                raise StaleRevision(
                    f"sync before hash for {relative} does not match baseline"
                )
            if expected_after != actual_after:
                raise StaleRevision(
                    f"sync after hash for {relative} does not match current content"
                )
            if expected_before != expected_after:
                observed.append((target, expected_before, expected_after))

        used: set[Path] = set()
        tree_moves: list[tuple[Path, Path, str]] = []
        for old_path, before, after in observed:
            if not before or after or not _baseline_tree_files(old_path, baseline):
                continue
            matches = [
                new_path for new_path, new_before, new_after in observed
                if new_before == "" and new_after == before and new_path.is_dir()
            ]
            if len(matches) != 1:
                raise StaleRevision("sync directory move is missing a unique destination")
            destination = matches[0]
            used.update((old_path, destination))
            tree_moves.append((old_path, destination, before))

        checked: list[tuple[Path, str, str, bytes | None, list[str]]] = []
        for target, before, after in observed:
            if target in used:
                continue
            if target.is_dir() or _baseline_tree_files(target, baseline):
                raise ValueError("changed sync directory is not a complete move pair")
            relative = _relative(target)
            data = target.read_bytes() if target.is_file() else None
            anchors = [
                f"{relative}#{unit.get('section', '')}#"
                f"{unit.get('identity', unit.get('byte_hash', ''))}"
                for unit in baseline.get("files", {}).get(relative, {}).get("units", [])
            ]
            checked.append((target, before, after, data, anchors))

        completed: list[str] = []
        for old_path, destination, digest in tree_moves:
            op_id = f"sync-tree:{uuid.uuid4().hex}"
            plan = _insert_tree_plan(
                conn, op_id=op_id, src=old_path, dst=destination,
                files=_tree_files(destination), actor=f"sync:{source}",
            )
            result = recover_tree_plan(conn, plan)
            if result != "done":
                raise RuntimeError(f"sync tree record did not complete: {result}")
            conn.execute(
                "INSERT INTO ingestion_events(at,kind,detail) VALUES(?,?,?)",
                (_iso(), "sync_applied", json.dumps({
                    "op_id": op_id, "target_path": _relative(destination),
                    "before_hash": digest, "after_hash": digest,
                    "writer": f"sync:{source}", "moved_from": _relative(old_path),
                }, ensure_ascii=False, sort_keys=True)),
            )
            conn.commit()
            completed.append(op_id)

        for target, before, after, data, anchors in checked:
            op_id = f"sync:{uuid.uuid4().hex}"
            patch = {
                "target_path": _relative(target),
                "delete": data is None,
                "invalidate_anchors": anchors,
                "actor": f"sync:{source}",
                "trust": "external",
            }
            plan = _insert_user_plan(
                conn, op_id=op_id, path=target, before_hash=before,
                new_bytes=data, archive=None, baseline_patch=patch,
                actor=f"sync:{source}",
            )
            result = _execute_plan(conn, plan)
            if result != "done":
                raise RuntimeError(f"sync record did not complete: {result}")
            conn.execute(
                "INSERT INTO ingestion_events(at,kind,detail) VALUES(?,?,?)",
                (_iso(), "sync_applied", json.dumps({
                    "op_id": op_id,
                    "target_path": _relative(target),
                    "before_hash": before,
                    "after_hash": after,
                    "writer": f"sync:{source}",
                }, ensure_ascii=False, sort_keys=True)),
            )
            conn.commit()
            completed.append(op_id)
        return completed
    finally:
        conn.close()
