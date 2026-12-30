"""Preserve-not-destroy primitives for irreplaceable data stores.

WHY THIS EXISTS (COE data.db loss, 2026-08-12): the entire user data.db was wiped
(months of chat/channel/agent data, no backup) and destructive operations were
scattered across code paths (main.py `_purge_corrupt_db` hard-unlinked data.db,
`swarm_workspace_manager.delete_project` rmtree'd a whole DDD, etc.) with NO
pre-action human authorization and NO isolation — the heaviest irreversible action
gated by the weakest judge (STEERING #20, SOUL P4).

⚠️ CAUSAL NOTE (do NOT cite the purge path as the 8-12 trigger — log-falsified):
A `DatabaseError → _purge_corrupt_db(unlink) → _reseed_from_seed(empty)` recovery
path DID exist (introduced 7-18) and is exactly this destroy-user-data anti-pattern,
which is WHY this module guards it. But daemon-log evidence shows it NEVER FIRED for
the 8-12 loss: the purge/reseed signature is absent from all logs (incl. the window
covering 8-12), and the 8-12 boot was `Using existing user database / Fast startup`.
The actual 8-12 mechanism was DIFFERENT — a daemon-external process defaulting to the
live production DB and full-init'ing a fresh one (the upstream `get_app_data_dir` /
`SQLiteDatabase(db_path=None)` / create-if-missing class, addressed separately by the
`SWARM_DATA_DIR` escape hatch). SAME failure CLASS (irreplaceable user data destroyed,
no approval/backup), DIFFERENT path. This module hardens the anti-pattern regardless
of which path fired; the lesson holds either way.

THE FIX — a shared PRESERVE-not-DESTROY primitive (`isolate_store`): ISOLATE
(rename, never delete) before anything replaces a store.

WHAT ROUTES THROUGH WHAT (be precise — do not claim more wiring than exists):
  * `isolate_store` (rename + sidecars, never unlink) is the shared preserve
    primitive. The BOOT DB-corruption path (`main._init_db_bounded` →
    `_purge_corrupt_db`) uses it DIRECTLY: boot cannot await an approval (it would
    wedge the daemon in `initializing` until launchd kills it), so it isolates + re-seeds a fresh store + drops a recovery
    marker that surfaces the recover-vs-discard decision at the next session open.
  * `delete_project` (a user-initiated delete) applies the SAME preserve invariant
    as a directory trash-move (rename into `Projects/.trash/`).

DESIGN INVARIANTS (run_a456640f — do NOT regress):
  * PRESERVE, never DESTROY: `isolate_store` RENAMES (target + -wal/-shm sidecars
    together) to `<name>.corrupt-<ts>`; it NEVER unlink/replace-over the original.
  * SELECTIVE, not blanket: `classify_store` returns REPLACEABLE for
    index/cache/*.tmp (rebuildable stores). Fail-CLOSED: an unknown path →
    IRREPLACEABLE.
  * NON-BLOCKING: the isolate rename is a sync-fast (<1ms) op run inline (NOT via
    `asyncio.to_thread` / the default pool — COE run_b36c7880's 16-worker
    saturation). It runs ONLY at the rare destroy-moment; it is never on the
    send/streaming hot path.
"""
from __future__ import annotations

import errno
import json
import logging
import shutil
import sqlite3
from datetime import datetime
from enum import Enum
from pathlib import Path
from uuid import uuid4

logger = logging.getLogger(__name__)

# The filename of the boot-recovery marker dropped in the app data dir when a
# suspected-corrupt store was isolated + a fresh store re-seeded. Its EXISTENCE
# is what makes the reseed NON-SILENT: the attention channel reads it at the
# next session open and surfaces a BLOCKING "recover or discard?" decision to
# the user IN their chat window (STEERING #20 "reach the human"). Cleared once
# the user decides.
RECOVERY_MARKER_NAME = ".db-recovery-pending.json"

# Genuine SQLite corruption signatures. ONLY these justify isolating + re-seeding
# the store. STEERING #20 + the COE (run_2d3417d9): the heaviest irreversible
# action (replacing the live store) must NEVER be triggered by the weakest judge
# — a bare `DatabaseError`. A locked/busy db, a full disk, a permissions error
# are NOT corruption; treating them as such is exactly what destroyed a valid db.
_CORRUPTION_SIGNATURES = (
    "database disk image is malformed",
    "file is not a database",
    "file is encrypted or is not a database",
    "malformed database schema",
    "unsupported file format",   # header/version damage (adv review — real corruption)
    "database is corrupt",
    "database corruption",
)


def is_corruption_error(exc: BaseException) -> bool:
    """Is this exception genuine whole-store corruption (vs a transient/benign fault)?

    FAIL-CLOSED FOR THE DESTRUCTIVE ACTION (the inverse of classify_store's
    fail-closed): an UNRECOGNIZED error is NOT classified as corruption, so the
    caller does NOT isolate+reseed — it propagates as a bounded restart instead.
    Data loss is unbounded+irreversible; a crash-loop is bounded (launchd
    KeepAlive) — never trade the unbounded harm to avoid the bounded one.

    * sqlite3.OperationalError (locked/busy) → False (subclass of DatabaseError,
      checked first — a valid-but-busy db must never be judged corrupt).
    * sqlite3.DatabaseError whose message matches a known corruption signature
      → True.
    * anything else (full disk, permission, novel message, non-sqlite) → False.
    """
    if isinstance(exc, sqlite3.OperationalError):
        return False
    if isinstance(exc, sqlite3.DatabaseError):
        msg = str(exc).lower()
        return any(sig in msg for sig in _CORRUPTION_SIGNATURES)
    return False


def write_recovery_marker(app_data_dir: Path | str, *, isolated_path: Path | str, reason: str,
                          data_as_of: str | None = None) -> Path:
    """Record that a store was isolated, pending the user's recover-vs-discard decision.

    Written on the cold-start recovery path (option B), IMMEDIATELY after isolate
    (before any reseed), so the isolated location is recorded on every path.

    ACCRUES, never clobbers (adversarial MED, run_a456640f): a SECOND corruption
    before the first is resolved must NOT overwrite the first marker — that would
    orphan the first isolated `.corrupt-<ts>` file (data preserved on disk but never
    surfaced). So the marker holds a LIST of pending entries; a new isolate appends,
    and entries whose isolated file no longer exists (already resolved) are pruned on
    write. `read_recovery_marker` returns the MOST RECENT pending entry for back-compat
    (the shape stays a flat dict), plus a `pending` list for callers that surface all.

    *data_as_of*: when the data in it was current, for a copy older than its isolation (a
    backup's): what is said about the store it replaces goes by that.

    Best-effort: a marker-write failure must never block boot (caller wraps it).
    """
    marker = Path(app_data_dir) / RECOVERY_MARKER_NAME
    entry = {
        "isolated_path": str(isolated_path),
        "reason": reason,
        "isolated_at": datetime.now().isoformat(),
        **({"data_as_of": data_as_of} if data_as_of else {}),
    }
    from utils.file_lock import md_lock
    # Under the marker's lock, written whole (temp file + replace): the person's card
    # rewrites the same file (record / discard below), and a write between its read and
    # its write would otherwise drop this entry, orphaning the isolated file.
    with md_lock(marker):
        # Load any existing pending entries; prune resolved ones (isolated file gone).
        pending: list[dict] = []
        if marker.exists():
            try:
                prior = json.loads(marker.read_text(encoding="utf-8"))
                prior_list = prior.get("pending") if isinstance(prior, dict) else None
                if not prior_list and isinstance(prior, dict) and prior.get("isolated_path"):
                    prior_list = [prior]  # migrate a legacy flat marker into the list
                for e in (prior_list or []):
                    ip = e.get("isolated_path", "")
                    # keep only still-pending prior isolates (file present, not a sentinel)
                    if ip and ip != "<already-absent>" and Path(ip).exists():
                        pending.append(e)
            except Exception as exc:
                logger.warning("data_safety: unreadable prior recovery marker (overwriting): %s", exc)
        pending.append(entry)
        # Flat fields mirror the MOST RECENT entry (back-compat); `pending` is the full set.
        payload = {**entry, "pending": pending}
        tmp = marker.with_name(marker.name + ".tmp")
        tmp.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        tmp.replace(marker)
    return marker


def read_recovery_marker(app_data_dir: Path | str) -> dict | None:
    """Read the pending-recovery marker, or None if absent. FAIL-SOFT: a garbage
    marker returns None (never crash the session-open / attention scan).

    Returns a flat dict (most-recent entry's fields) that ALSO carries a `pending`
    list of all unresolved isolate entries. Back-compat: callers reading
    `isolated_path`/`reason` see the newest; callers surfacing every pending
    recovery iterate `pending`."""
    marker = Path(app_data_dir) / RECOVERY_MARKER_NAME
    if not marker.exists():
        return None
    try:
        data = json.loads(marker.read_text(encoding="utf-8"))
        if isinstance(data, dict) and "pending" not in data and data.get("isolated_path"):
            data["pending"] = [dict(data)]  # legacy flat marker → expose a pending list
        return data
    except Exception as exc:
        logger.warning("data_safety: unreadable recovery marker %s: %s", marker, exc)
        return None


class StoreClass(str, Enum):
    """Durability class of a data store — decides whether destruction is gated."""

    IRREPLACEABLE = "irreplaceable"  # user data that cannot be rebuilt → gate + isolate
    RECOVERABLE = "recoverable"      # recoverable via recall (archives) → isolate, softer
    REPLACEABLE = "replaceable"      # index/cache/tmp — rebuildable from source → pass


class IsolationError(Exception):
    """Raised when isolate_store() COULD NOT preserve the store (rename failed and
    no recovery was possible — e.g. a read-only filesystem or a Windows open handle).

    This is DISTINCT from `isolate_store` returning normally: it means the store is
    STILL AT ITS ORIGINAL PATH, untouched. The boot caller MUST let this propagate
    (a bounded launchd restart with the data intact) and MUST NOT proceed to reseed —
    reseeding over a store that was never moved away would be a 2nd data-wipe
    (STEERING #20). A cross-device rename (EXDEV) is NOT this error: it is recovered
    via shutil.move (still preserves), so isolate_store returns normally there.
    """


# --- classification tables (declarative; edit here, not in the guard logic) ---
#
# ⚠️ ORDER OF PRECEDENCE (adversarial HIGH, run_a456640f): a GOVERNED STORE DIR
# dominates a basename hint. A file living under .context / Projects / Knowledge/
# Library is IRREPLACEABLE no matter what its basename contains — otherwise
# `.context/knowledge_fts_notes.md` (basename has "_fts") would misclassify
# REPLACEABLE and skip BOTH the Bash gate AND isolate-before-replace (a
# fail-OPEN in the one authority both layers trust). So the dir check runs FIRST,
# and the REPLACEABLE markers are ANCHORED (exact/suffix), never loose substrings.

# IRREPLACEABLE governed-store DIR markers (matched as PATH SEGMENTS, highest
# precedence) — user data with no rebuild path.
_IRREPLACEABLE_DIR_SEGMENTS = (".context", "projects")  # single-segment markers
# adjacency pairs: Knowledge/Library (a store), not any stray knowledge+library
_IRREPLACEABLE_DIR_PAIRS = (("knowledge", "library"), ("knowledge", "internal"), ("knowledge", "personal"))
_IRREPLACEABLE_NAME_EXACT = ("data.db", "ingestion.db")

# REPLACEABLE: rebuildable from a source of truth → never gated. ANCHORED, not
# substring: an exact basename or a real suffix, so a store file whose name merely
# CONTAINS one of these tokens is NOT downgraded.
_REPLACEABLE_SUFFIXES = (".tmp", ".lock", ".cache")
_REPLACEABLE_NAME_EXACT = ("code_intel.db", "l1_system_prompts.md", "l1_system_prompts.json")
_REPLACEABLE_NAME_SUFFIXES = ("_fts.db", "_fts")  # FTS5 index tables (knowledge_fts, transcript_fts)

# RECOVERABLE: archived cognition — recall can still reach it; isolate but softer.
_RECOVERABLE_NAME_MARKERS = ("-archive",)


def classify_store(target: Path | str) -> StoreClass:
    """Classify a path's durability. FAIL-CLOSED: unknown → IRREPLACEABLE.

    PRECEDENCE (do NOT reorder — adversarial HIGH run_a456640f):
      1. Governed-store DIR (path segment .context / projects / Knowledge-Library)
         → IRREPLACEABLE. A store dir dominates any basename hint, so a REPLACEABLE-
         looking name inside a governed tree can never be downgraded to ungated.
      2. Exact IRREPLACEABLE basename (data.db).
      3. ANCHORED REPLACEABLE (suffix/exact basename) → REPLACEABLE (rebuildable
         index/cache/tmp; never gated, no over-ask). Anchored, not substring.
      4. RECOVERABLE archive basename.
      5. Fail-closed default: unknown → IRREPLACEABLE (ask before destroying).
    """
    p = Path(target)
    name = p.name.lower()
    segs = str(p).lower().replace("\\", "/").split("/")

    # 1. Governed-store DIR wins outright (segment match, not substring).
    if any(m in segs for m in _IRREPLACEABLE_DIR_SEGMENTS):
        return StoreClass.IRREPLACEABLE
    for a, b in _IRREPLACEABLE_DIR_PAIRS:
        if a in segs and (segs.index(a) + 1 < len(segs)) and segs[segs.index(a) + 1] == b:
            return StoreClass.IRREPLACEABLE

    # 2. Exact irreplaceable basename.
    if name in _IRREPLACEABLE_NAME_EXACT:
        return StoreClass.IRREPLACEABLE

    # 3. ANCHORED REPLACEABLE (rebuildable) — suffix or exact basename only.
    if p.suffix.lower() in _REPLACEABLE_SUFFIXES:
        return StoreClass.REPLACEABLE
    if name in _REPLACEABLE_NAME_EXACT:
        return StoreClass.REPLACEABLE
    if any(name.endswith(s) for s in _REPLACEABLE_NAME_SUFFIXES):
        return StoreClass.REPLACEABLE

    # 4. RECOVERABLE archive.
    if any(m in name for m in _RECOVERABLE_NAME_MARKERS):
        return StoreClass.RECOVERABLE

    # 5. Fail-closed default: unknown → IRREPLACEABLE (ask before destroying).
    return StoreClass.IRREPLACEABLE


def _sidecars(target: Path) -> list[Path]:
    """SQLite -wal/-shm sidecars that MUST move with a DB so no orphan WAL is left
    beside a fresh file (foreign-WAL-replay re-corruption, COE run_2d3417d9)."""
    return [Path(str(target) + suffix) for suffix in ("-wal", "-shm")]


def isolate_store(target: Path | str, label: str = "corrupt") -> Path:
    """PRESERVE the store by RENAMING it (never deleting). Returns the isolated path.

    Renames the target AND its -wal/-shm sidecars together to `<name>.<label>-<ts>`
    (``corrupt`` by default; ``replaced`` for the store a recovery set aside,
    ``apply_recovery_choices``) so no orphan sidecar is left behind. Sync-fast (<1ms) — safe to call inline on
    an event loop; never uses a thread pool.

    ⚠️ This function must NEVER unlink / os.replace-over the original. That reversal
    is what turns test_isolate_renames_not_deletes RED (the mutation guard).
    """
    target = Path(target)
    # A deterministic-enough, collision-resistant stamp (uuid tail avoids clobber if
    # two isolations land in the same second).
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S") + "-" + uuid4().hex[:6]
    isolated = target.with_name(f"{target.name}.{label}-{stamp}")
    # rename() can raise on a read-only fs, a Windows open handle, or a cross-device
    # move (EXDEV). A bare rename that propagated would crash the boot caller
    # (main.py:_purge_corrupt_db → lifespan) into a KeepAlive crash-loop. Handle it:
    #   - EXDEV → the destination is on another filesystem; shutil.move copies+unlinks
    #     across devices, still PRESERVING the data (returns normally).
    #   - any other OSError (read-only fs, held handle) → we CANNOT preserve here;
    #     raise IsolationError so the boot caller skips reseed + re-raises (the store
    #     is untouched at its original path — a bounded restart, never a 2nd wipe).
    def _relocate(src: Path, dst: Path) -> None:
        try:
            src.rename(dst)
        except OSError as exc:
            if exc.errno == errno.EXDEV:
                # cross-device: shutil.move copies+unlinks, still PRESERVING the data.
                # But the copy itself can fail mid-way (ENOSPC on a full dest, EROFS,
                # a shutil.Error) — that failure MUST surface as IsolationError too,
                # never a bare OSError: the boot caller relies on IsolationError to skip
                # reseed (else it would os.replace over the un-moved live store = 2nd
                # wipe).
                try:
                    shutil.move(str(src), str(dst))
                except (OSError, shutil.Error) as move_exc:
                    raise IsolationError(
                        f"could not isolate {src} → {dst} (cross-device copy failed): "
                        f"{type(move_exc).__name__}: {move_exc} "
                        f"(store left in place, NOT destroyed)"
                    ) from move_exc
            else:
                raise IsolationError(
                    f"could not isolate {src} → {dst}: {type(exc).__name__}: {exc} "
                    f"(store left in place, NOT destroyed)"
                ) from exc

    _relocate(target, isolated)
    for sidecar in _sidecars(target):
        if sidecar.exists():
            sidecar_dst = isolated.with_name(isolated.name + sidecar.name[len(target.name):])
            # A sidecar (-wal/-shm) is reconstructable; never fail the whole isolation
            # (primary data already preserved) on a sidecar relocation hiccup.
            # BUT: the primary is now gone from `target`, so a sidecar LEFT BEHIND is
            # an orphan WAL beside where reseed will write a FRESH data.db → SQLite
            # replays the foreign WAL → re-corruption (COE run_2d3417d9, the exact
            # failure this run exists to prevent). So if relocation fails, DELETE the
            # orphan (it is reconstructable and now references a db that no longer
            # exists at this path) — never leave it.
            try:
                _relocate(sidecar, sidecar_dst)
            except IsolationError as _sc_exc:
                logger.warning(
                    "data_safety: sidecar not relocated (%s); deleting orphan to prevent "
                    "foreign-WAL-replay re-corruption", _sc_exc,
                )
                try:
                    sidecar.unlink()
                except OSError as _rm_exc:
                    logger.error(
                        "data_safety: orphan sidecar %s could NOT be removed (%s) — "
                        "reseed target may replay foreign WAL", sidecar, _rm_exc,
                    )
    logger.warning(
        "data_safety: ISOLATED %s -> %s (preserved, not destroyed)",
        target, isolated,
    )
    return isolated


# ── The person's decision on an isolated store (its Needs You card) ─────────────────
#
# Design 2026-12-14-needs-you-direct-actions (db_recovery). The card offers RECOVER and
# DISCARD for an isolated store; both are the person's (routers/db_recovery.py checks
# the caller). Neither touches a live store:
#   * RECOVER only RECORDS the choice (``record_recovery_choice``) after the isolated
#     copy passed a read check on a scratch copy (``check_recoverable``). The record
#     holds the copy's sha256 and size (and its sidecars'), and lives in a daemon-only
#     file (``decisions_path``: on ``protected_paths.control_rules`` and denied to every
#     chat session's file tools), never in the marker an agent can write. The swap runs
#     at the NEXT backend start, before data.db is opened (``apply_recovery_choices``,
#     called by main.lifespan), only for a copy that still hashes as recorded: the store
#     in use then is set aside (renamed, and surfaced as a pending entry of its own),
#     never deleted. A live swap under the open connection pool would tear reads or
#     re-corrupt (the reason the chat prompt says "stop the daemon first").
#   * DISCARD moves the isolated file and its sidecars to the Trash (``send2trash``),
#     never unlinks them (STEERING #20: no automatic destruction of user data).
# Only a path that is exactly a still-pending marker entry naming an isolated store
# beside the stores (``_acted_on``) is acted on, so neither route can move another file.

#: what an isolated file's name carries after the store's own name (``isolate_store``)
#: (``.restored-``: a backup's copy the person chose in Settings, ``core/store_restore``)
_ISOLATE_LABELS = (".corrupt-", ".replaced-", ".restored-")
_DATABASES = ("data.db", "ingestion.db")
#: the stores the boot, AppConfigManager and a restore set aside, by their own file names
_ISOLATED_STORES = (*_DATABASES, "config.json", "secrets.json")
_SIDECAR_SUFFIXES = ("-wal", "-shm")


def isolated_store_name(isolated_path: Path | str) -> str:
    """The store's own file name (``data.db``) of the isolated copy at *isolated_path*."""
    name = Path(isolated_path).name
    label = next((lb for lb in _ISOLATE_LABELS if lb in name), None)
    return name.split(label)[0] if label else name


def isolated_store_kind(isolated_path: Path | str) -> str:
    """``db`` (an isolated data.db or ingestion.db), ``file`` (an isolated settings file:
    config.json / secrets.json) or ``in_place`` (a file that could not be isolated and
    was left where it is: the marker points at the live file itself)."""
    name = Path(isolated_path).name
    label = next((lb for lb in _ISOLATE_LABELS if lb in name), None)
    if label is None:
        return "in_place"     # never a live store's own name: nothing is moved or trashed
    return "db" if isolated_store_name(name) in _DATABASES else "file"


def _acted_on(isolated_path: Path | str, app_data_dir: Path | str) -> bool:
    """May a card act on *isolated_path*? Only an isolated copy of one of the stores
    the backend isolates (``<store>.corrupt-<ts>`` / ``.replaced-<ts>``), a regular file
    (never a symlink, nor its sidecars) beside where that store lives: the app data
    dir, or the workspace folder that holds config.json / secrets.json. The marker sits
    in a folder an agent can write, so a planted entry naming any other file is never
    moved or trashed."""
    p = Path(isolated_path)
    name = p.name
    label = next((lb for lb in _ISOLATE_LABELS if lb in name), None)
    if label is None or name.split(label)[0] not in _ISOLATED_STORES:
        return False
    if p.is_symlink() or not p.is_file():
        return False
    if any(Path(str(p) + s).is_symlink() for s in _SIDECAR_SUFFIXES):
        return False
    dirs = {Path(app_data_dir).resolve()}
    try:
        from config import get_swarmws
        dirs.add(Path(get_swarmws()).resolve())
    except Exception as exc:  # noqa: BLE001 — only the app data dir then
        logger.warning("data_safety: workspace folder unknown, only the app data dir is allowed: %s", exc)
    return p.parent.resolve() in dirs


def _marker_path(app_data_dir: Path | str) -> Path:
    return Path(app_data_dir) / RECOVERY_MARKER_NAME


def decisions_path(app_data_dir: Path | str) -> Path:
    """The daemon-only record of the person's RECOVER choices (protected_paths
    ``db_recovery_rule``): ``{"version": 1, "recover": {<isolated path>: {"sha256",
    "size", "sidecars": {suffix: sha256}, "decided_at"}}, "errors": {<path>: why}}``."""
    return Path(app_data_dir) / "state" / "db-recovery" / "decisions.json"


def _read_json(path: Path, default: dict) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return default
    if not isinstance(data, dict):
        raise ValueError(f"{path.name} is not an object")
    return data


def _write_json(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
    tmp.replace(path)


def _read_marker_raw(marker: Path) -> dict:
    data = _read_json(marker, {})
    if "pending" not in data and data.get("isolated_path"):
        data["pending"] = [{k: v for k, v in data.items() if k != "pending"}]
    if not isinstance(data.get("pending") or [], list):
        raise ValueError("the recovery marker's pending list is not a list")
    data.setdefault("pending", [])
    return data


def _write_marker_raw(marker: Path, data: dict) -> None:
    pending = [e for e in data.get("pending") or []
               if isinstance(e, dict) and e.get("isolated_path")
               and Path(str(e["isolated_path"])).exists()]
    if not pending:
        # nothing left to decide: an empty marker raises no item; the file is ours
        # (a JSON note, never user data), so it goes
        marker.unlink(missing_ok=True)
        return
    _write_json(marker, {**pending[-1], "pending": pending})


def _read_decisions(app_data_dir: Path | str) -> dict:
    data = _read_json(decisions_path(app_data_dir), {})
    rec = data.get("recover") if isinstance(data.get("recover"), dict) else {}
    errs = data.get("errors") if isinstance(data.get("errors"), dict) else {}
    return {"version": 1, "recover": rec, "errors": errs}


def recovery_choice(app_data_dir: Path | str, isolated_path: str) -> dict:
    """What the card shows of the person's choice for *isolated_path*:
    ``{"decision": "recover" | None, "recover_error": str | None}`` (fail-soft)."""
    try:
        d = _read_decisions(app_data_dir)
    except (OSError, ValueError):
        return {"decision": None, "recover_error": None}
    err = d["errors"].get(isolated_path)
    return {"decision": "recover" if isolated_path in d["recover"] else None,
            "recover_error": err if isinstance(err, str) else None}


def _fingerprint(path: Path) -> dict:
    """sha256 and size of *path* and of its -wal / -shm (None when absent)."""
    import hashlib

    def sha(p: Path) -> str:
        h = hashlib.sha256()
        with open(p, "rb") as fh:
            for block in iter(lambda: fh.read(1 << 20), b""):
                h.update(block)
        return h.hexdigest()
    sidecars = {}
    for suffix in _SIDECAR_SUFFIXES:
        side = Path(str(path) + suffix)
        sidecars[suffix] = sha(side) if side.exists() else None
    return {"sha256": sha(path), "size": path.stat().st_size, "sidecars": sidecars}


def find_pending(app_data_dir: Path | str, isolated_path: str) -> dict | None:
    """The still-pending marker entry for exactly *isolated_path* (its file still
    exists; an isolated copy only where ``_acted_on`` allows it), else None."""
    marker = read_recovery_marker(app_data_dir) or {}
    for e in marker.get("pending") or []:
        if isinstance(e, dict) and e.get("isolated_path") == isolated_path \
                and isolated_path and Path(isolated_path).exists():
            if isolated_store_kind(isolated_path) != "in_place" \
                    and not _acted_on(isolated_path, app_data_dir):
                return None
            return e
    return None


def check_recoverable(isolated_path: Path | str) -> str | None:
    """Does the isolated data.db open and pass ``PRAGMA quick_check``? None when it does,
    else a short reason for the person (the detail is logged). Read-only for the
    isolated file: the check runs on a scratch copy (with its -wal/-shm, so a WAL is
    replayed into the copy only) in a temporary folder beside it, removed afterwards. A
    copy that is still damaged would only be isolated again at the next start, so it
    is not recorded for recovery."""
    import tempfile
    src = Path(isolated_path)
    scratch = Path(tempfile.mkdtemp(prefix=".recover-check-", dir=str(src.parent)))
    try:
        copy = scratch / "check.db"
        shutil.copy2(src, copy)
        for suffix in _SIDECAR_SUFFIXES:
            side = Path(str(src) + suffix)
            if side.exists():
                shutil.copy2(side, Path(str(copy) + suffix))
        conn = sqlite3.connect(str(copy))
        try:
            # judged as a backup's copy is: a store that may be copied may be taken back
            from core.store_databases import damage
            found = damage(conn)
        finally:
            conn.close()
        if found:
            logger.warning("data_safety: %s fails quick_check: %s", src, found[:5])
            return "it does not pass SQLite's integrity check"
        return None
    except sqlite3.DatabaseError as exc:
        logger.warning("data_safety: %s cannot be opened as a database: %s", src, exc)
        return "it cannot be opened as a database"
    finally:
        shutil.rmtree(scratch, ignore_errors=True)   # our own scratch copy, never user data


def record_recovery_choice(app_data_dir: Path | str, isolated_path: str) -> dict:
    """Record the person's RECOVER for the pending database entry *isolated_path*, with
    the copy's fingerprint, in the daemon-only decisions file: it is swapped in at the
    next backend start (``apply_recovery_choices``), only if it still hashes the same.
    Touches no store. One recovery of a store at a time: an earlier choice is replaced.
    Raises LookupError when no such entry is pending, ValueError when it is not an isolated
    database."""
    from utils.file_lock import md_lock
    if isolated_store_kind(isolated_path) != "db":
        raise ValueError("only an isolated database is recovered from here")
    if find_pending(app_data_dir, isolated_path) is None or not _acted_on(isolated_path, app_data_dir):
        raise LookupError(isolated_path)
    path = decisions_path(app_data_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    with md_lock(path):
        d = _read_decisions(app_data_dir)
        rec = {**_fingerprint(Path(isolated_path)), "decided_at": datetime.now().isoformat()}
        store = isolated_store_name(isolated_path)
        d["recover"] = {**{p: r for p, r in d["recover"].items() if isolated_store_name(p) != store},
                        isolated_path: rec}
        d["errors"].pop(isolated_path, None)
        _write_json(path, d)
    return rec


def forget_restored(app_data_dir: Path | str, store: str) -> None:
    """Drops every copy of *store* a restore laid out and nobody put in place
    (``<store>.restored-<ts>``), its choice and its marker entry. Only such a file is deleted,
    and it is no user data: the backup it was unpacked from is still there."""
    from utils.file_lock import md_lock
    root = Path(app_data_dir)
    for f in root.glob(f"{store}.restored-*"):
        f.unlink(missing_ok=True)
    marker, dpath = _marker_path(root), decisions_path(root)
    dpath.parent.mkdir(parents=True, exist_ok=True)
    with md_lock(dpath), md_lock(marker):
        if marker.exists():
            _write_marker_raw(marker, _read_marker_raw(marker))        # drops what is gone
        d = _read_decisions(root)
        for part in ("recover", "errors"):
            d[part] = {p: v for p, v in d[part].items()
                       if not (".restored-" in Path(p).name and isolated_store_name(p) == store)}
        _write_json(dpath, d)


def restored_choice(app_data_dir: Path | str, store: str) -> dict | None:
    """The copy of *store* that waits for the next start: ``{"path", "chosen_at"}``; or, when
    the last start could not put it in place, ``{"path", "error"}``; None when there is none."""
    try:
        d = _read_decisions(app_data_dir)
    except (OSError, ValueError):
        return None
    for part, key in (("recover", "chosen_at"), ("errors", "error")):
        for p, v in d[part].items():
            if ".restored-" in Path(p).name and isolated_store_name(p) == store:
                return {"path": p, key: v.get("decided_at") if isinstance(v, dict) else v}
    return None


def discard_isolated(app_data_dir: Path | str, isolated_path: str) -> list[str]:
    """The person's DISCARD of the pending entry *isolated_path* (an isolated data.db or
    settings file, never one left in place): the file and its -wal/-shm go to the Trash
    (``send2trash``), never unlinked, and the entry leaves the marker
    (and any recorded choice for it goes). Returns the paths moved. Raises LookupError
    when no such entry is pending, ValueError for a file that was left in place (that is
    the live file)."""
    from send2trash import send2trash as trash
    from utils.file_lock import md_lock
    marker = _marker_path(app_data_dir)
    with md_lock(marker):
        data = _read_marker_raw(marker)
        if not any(isinstance(e, dict) and e.get("isolated_path") == isolated_path
                   for e in data["pending"]) or not Path(isolated_path).exists():
            raise LookupError(isolated_path)
        if isolated_store_kind(isolated_path) == "in_place":
            raise ValueError("This file was left in place: it is the live file, never discarded here.")
        if not _acted_on(isolated_path, app_data_dir):
            raise LookupError(isolated_path)
        moved = []
        for p in [Path(isolated_path), *(Path(isolated_path + s) for s in _SIDECAR_SUFFIXES)]:
            if p.exists():
                trash(str(p))
                moved.append(str(p))
        _write_marker_raw(marker, data)
    dpath = decisions_path(app_data_dir)
    if dpath.exists():
        with md_lock(dpath):
            d = _read_decisions(app_data_dir)
            if d["recover"].pop(isolated_path, None) is not None or d["errors"].pop(isolated_path, None):
                _write_json(dpath, d)
    logger.warning("data_safety: the person discarded %s (moved to the Trash)", isolated_path)
    return moved


def _move_with_sidecars(src: Path, dst: Path) -> None:
    """Rename *src* to *dst* and its -wal/-shm with it (to *dst*-wal / -shm). Raises on
    the main file; a sidecar that cannot follow raises too (a WAL left behind would be
    replayed into the wrong store)."""
    src.rename(dst)
    for suffix in _SIDECAR_SUFFIXES:
        side = Path(str(src) + suffix)
        if side.exists():
            side.rename(Path(str(dst) + suffix))


def _set_aside(db_path: Path) -> Path | None:
    """Move the store in use (and its sidecars) aside before a recovery swaps another
    in: ``isolate_store(..., "replaced")`` for data.db of any size; leftover sidecars of
    a missing data.db are renamed aside too, so no WAL is replayed onto the recovered
    store. Never deletes. Returns the set-aside data.db, or None when there was none."""
    if db_path.exists():
        return isolate_store(db_path, "replaced")
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S") + "-" + uuid4().hex[:6]
    for suffix in _SIDECAR_SUFFIXES:
        side = Path(str(db_path) + suffix)
        if side.exists():
            side.rename(side.with_name(f"{side.name}.replaced-{stamp}"))
    return None


def _set_aside_entry(db_path: Path, aside: Path, src: Path, entry: dict) -> dict:
    """The marker entry of the store *aside*, which *src* takes the place of."""
    since = entry.get("data_as_of") or entry.get("isolated_at") or "the isolation"
    return {"isolated_path": str(aside), "isolated_at": datetime.now().isoformat(),
            "reason": (f"The {db_path.name} in use was set aside when your earlier data "
                       f"({src.name}) was recovered at this start. It holds what was "
                       f"written since {since}. Recover it, or discard it.")}


def apply_recovery_choices(app_data_dir: Path | str, db_path: Path | str) -> list[str]:
    """At backend start, BEFORE *db_path* (data.db or ingestion.db) is opened: swap in the
    isolated copy of it the person chose to RECOVER (the daemon-only decisions file),
    when it is still a pending entry beside *db_path* and still hashes as it did when
    the person chose it (with its sidecars). The store in use is set aside first
    (``_set_aside``: renamed, never deleted) and recorded as a pending entry of its own,
    so the person can still take it back or discard it; then the isolated copy and its
    sidecars are renamed into place. A copy that changed since is not swapped (the
    choice goes, the reason is shown on the card); a step that fails puts the set-aside
    store back when it can and records why. Never unlinks a store. Returns the isolated
    paths recovered."""
    from utils.file_lock import md_lock, store_lock
    db_path = Path(db_path)
    dpath = decisions_path(app_data_dir)
    if not dpath.exists():
        return []
    marker = _marker_path(app_data_dir)
    recovered: list[str] = []
    # the store's own lock too: an opener that made a new store between the two renames would
    # leave its WAL beside the recovered one
    with store_lock(db_path, 45.0), md_lock(dpath), md_lock(marker):
        try:
            decisions = _read_decisions(app_data_dir)
            data = _read_marker_raw(marker)
        except (OSError, ValueError) as exc:
            logger.error("data_safety: recovery records unreadable; nothing recovered: %s", exc)
            return []
        pending = {str(e.get("isolated_path")): e for e in data["pending"] if isinstance(e, dict)}
        for path, want in list(decisions["recover"].items()):
            src = Path(path)
            if isolated_store_name(path) != db_path.name:
                continue                               # another store's, decided by its own call
            entry = pending.get(path)
            decisions["recover"].pop(path, None)       # acted on once, whatever the outcome
            if entry is None or not src.exists() or isolated_store_kind(path) != "db" \
                    or not _acted_on(path, app_data_dir) or src.parent.resolve() != db_path.parent.resolve():
                continue
            try:
                same = isinstance(want, dict) and {k: want.get(k) for k in ("sha256", "size", "sidecars")} \
                    == _fingerprint(src)
            except OSError:
                same = False
            if not same:
                decisions["errors"][path] = ("the preserved file changed after you chose to recover it, "
                                             "so it was not put back; choose again")
                logger.error("data_safety: %s changed since the person chose it; not recovered", src)
                continue
            aside: Path | None = None
            try:
                aside = _set_aside(db_path)
                if aside is not None:
                    # on record before anything takes its place: a stop right after would
                    # leave the newest data under a name nobody is told about
                    data["pending"].append(_set_aside_entry(db_path, aside, src, entry))
                    _write_marker_raw(marker, data)
                _move_with_sidecars(src, db_path)
            except (OSError, IsolationError) as exc:
                decisions["errors"][path] = "the files could not be moved; both stores are kept"
                if aside is not None and not db_path.exists():
                    try:
                        _move_with_sidecars(aside, db_path)
                        aside = None
                    except OSError as back_exc:
                        logger.error("data_safety: the set-aside store stays at %s: %s", aside, back_exc)
                logger.error("data_safety: recovering %s failed: %s", src, exc)
            else:
                recovered.append(path)
                logger.warning("data_safety: recovered %s into %s (the person's choice)", src, db_path)
        _write_marker_raw(marker, data)
        _write_json(dpath, decisions)
    return recovered
