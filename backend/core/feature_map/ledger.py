"""The ledger: one append-only line per walk result, per Brain and repo.

``<app data>/feature_map/<brain>/<repo>/ledger.jsonl``. Keyed by Brain and repo, not by
checkout, so results from session worktrees, pipeline run worktrees and the main
checkout share one history (design §7). Each line records what the CLI observed:

    {"at", "feature", "walk", "project", "key", "hash", "commit", "clean", "code_tree",
     "checkout", "trigger", "run", "result", "reason", "error", "duration_s", "evidence",
     "evidence_files", "session"}

- ``key`` = ``<feature>::<walk title>::<project>`` (project = the viewport project, or
  ``command`` for a command walk);
- ``hash`` = the walk's content hash (``files.content_hash``): editing a walk starts its
  history over, so an edited walk never inherits an old pass or an old quarantine;
- ``trigger`` = ``verify`` | ``replay`` | ``base`` (a replay at a pipeline run's base,
  only for walks that failed at head) | ``manual``;
- ``result`` = ``pass`` | ``fail`` | ``flaky`` | ``not_run``;
- ``session`` = the 12-hex key of the app session that ran the replay
  (``core.session_landings.attribution``), or null outside a session.

States are computed from the lines when asked; nothing stores a derived "verified"
flag (PROJECT.md decision: Feature Map reports facts). A walk is quarantined when it
was flaky in 3 of its last 10 results (for its hash), and released after 5 passes in a
row.

Retention (design 2026-12-03-feature-map-evidence-retention-and-native-review §3):
``sweep`` runs at each write, never on a timer. A line's evidence is kept while it is its
walk key's last non-base pass, its current non-base failure (``fail`` or ``flaky``), or
younger than ``EVIDENCE_DAYS``; a line is kept while it is younger than ``LINE_DAYS``,
among the last ``KEEP_LATEST`` own results of its key's latest hash, or its evidence is
kept, and every line of a key and hash stays when dropping some would change
``quarantined``. Lines are never edited: a kept line whose evidence was swept still names
its paths, and a reader checks they exist (core/feature_map/session_view, which shows a
session's lines in its Canvas Changes tab, lists only files that still exist). ``append``
and ``sweep`` hold one exclusive lock
(``<ledger dir>/ledger.lock``), so a rewrite never loses a line another process appends.
Exports: UNBOUND, VIEWPORTS, LATER_WINDOWS, brain_key, ledger_dir, append, read, results_for, quarantined, status,
sweep, walk_key, of_change, open_failures.
"""
from __future__ import annotations

import json
import os
import shutil
import tempfile
import time
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Iterator, Mapping, Sequence

#: retention (module doc): evidence and line windows in days, the latest hash's last N
#: results, and how old a folder no line names must be before it is taken as an orphan
EVIDENCE_DAYS, LINE_DAYS, KEEP_LATEST, ORPHAN_DAYS = 7, 30, 30, 1
FLAKY_WINDOW, FLAKY_LIMIT, RELEASE_STREAK = 10, 3, 5
RESULTS = ("pass", "fail", "flaky", "not_run")


def _app_data() -> Path:
    from config import get_app_data_dir
    return Path(get_app_data_dir())


def _safe(part: str) -> str:
    out = "".join(c if c.isalnum() or c in "-_." else "_" for c in part)[:120]
    return "_" if not out.strip(".") else out     # "", "." and ".." never name a folder


UNBOUND = "_unbound"

#: the viewport projects a walk runs in: ``(project, width, height)``. The first is every
#: replay's; a walk runs in a later one for a change only when it is tagged ``@small``
#: (core/feature_map/replay), so an older result there is no replay that was missed
VIEWPORTS = (("regular", 1440, 900), ("compact", 1024, 640))
LATER_WINDOWS = frozenset(name for name, _w, _h in VIEWPORTS[1:])


def brain_key(project: str | None) -> str:
    """The ledger's Brain name for a project (the CLI and the engine both use this, so
    a run without a project writes and reads the same ledger)."""
    return str(project or "") or UNBOUND


def ledger_dir(brain: str, repo: str) -> Path:
    return _app_data() / "feature_map" / _safe(brain) / _safe(repo)


def walk_key(feature: str, walk: str, project: str) -> str:
    return f"{feature}::{walk}::{project}"


@contextmanager
def _locked(d: Path) -> Iterator[None]:
    """The ledger's exclusive lock, shared by every process that writes it (``append``,
    ``sweep``). Never taken twice in one process: the second would wait on the first."""
    from utils.file_lock import flock_exclusive, flock_unlock
    d.mkdir(parents=True, exist_ok=True)
    fh = open(d / "ledger.lock", "a+")  # noqa: SIM115 — released and closed in finally
    try:
        flock_exclusive(fh)
        try:
            yield
        finally:
            flock_unlock(fh)
    finally:
        fh.close()


def append(brain: str, repo: str, lines: Iterable[Mapping[str, Any]]) -> list[dict]:
    """Append result lines (``at`` added) and return them as written."""
    out = []
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    d = ledger_dir(brain, repo)
    with _locked(d), open(d / "ledger.jsonl", "a", encoding="utf-8") as fh:
        for line in lines:
            row = {"at": now, **line}
            if row.get("result") not in RESULTS:
                raise ValueError(f"ledger: unknown result {row.get('result')!r}")
            fh.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n")
            out.append(row)
        fh.flush()
        os.fsync(fh.fileno())
    return out


def read(brain: str, repo: str) -> list[dict]:
    path = ledger_dir(brain, repo) / "ledger.jsonl"
    if not path.is_file():
        return []
    rows = []
    for raw in _lines(path):
        try:
            row = json.loads(raw)
        except json.JSONDecodeError:
            continue                      # a torn last line from a killed writer
        if isinstance(row, dict):
            rows.append(row)
    return rows


def _lines(path: Path) -> list[str]:
    """The file's lines, split on ``\\n`` only: a JSON string written with
    ``ensure_ascii=False`` may hold U+2028 or NEL, which ``splitlines`` would cut."""
    return path.read_text(encoding="utf-8").split("\n")


def results_for(rows: Sequence[Mapping[str, Any]], key: str, content_hash: str) -> list[dict]:
    """The walk's own results (not base replays), oldest first, for this content hash."""
    return [dict(r) for r in rows if r.get("key") == key and r.get("hash") == content_hash
            and r.get("trigger") != "base" and r.get("result") in ("pass", "fail", "flaky")]


def quarantined(rows: Sequence[Mapping[str, Any]], key: str, content_hash: str) -> bool:
    """Flaky in ``FLAKY_LIMIT`` of its last ``FLAKY_WINDOW`` results → quarantined;
    released by ``RELEASE_STREAK`` passes in a row (the window restarts at release)."""
    q, streak, start = False, 0, 0
    results = [r["result"] for r in results_for(rows, key, content_hash)]
    for i, result in enumerate(results):
        if not q:
            window = results[max(start, i - FLAKY_WINDOW + 1):i + 1]
            if window.count("flaky") >= FLAKY_LIMIT:
                q, streak = True, 0
        else:
            streak = streak + 1 if result == "pass" else 0
            if streak >= RELEASE_STREAK:
                q, start = False, i + 1
    return q


def status(rows: Sequence[Mapping[str, Any]], key: str, content_hash: str) -> dict[str, Any]:
    """What a walk's history says, as facts: its last result and where it ran, its
    last pass (commit and tree), and whether it is quarantined. ``never_passed`` when
    no pass exists for this content hash."""
    mine = [dict(r) for r in rows if r.get("key") == key and r.get("hash") == content_hash
            and r.get("trigger") != "base"]
    last = mine[-1] if mine else None
    passes = [r for r in mine if r.get("result") == "pass"]
    lp = passes[-1] if passes else None
    return {
        "key": key, "hash": content_hash,
        "last": ({k: last.get(k) for k in ("at", "result", "reason", "commit", "clean",
                                            "trigger", "run")} if last else None),
        "last_pass": ({k: lp.get(k) for k in ("at", "commit", "clean", "code_tree")}
                      if lp else None),
        "never_passed": lp is None,
        "quarantined": quarantined(rows, key, content_hash),
    }


def open_failures(rows: Sequence[Mapping[str, Any]], hashes: Mapping[str, str],
                  ran: Iterable[str]) -> list[str]:
    """The walk keys in a later window whose last own result for the feature's content hash
    (*hashes*: feature id -> hash) failed and that did not get a result since (*ran*: the keys
    that did, when *rows* does not hold them yet): a pass in the first window says nothing of them."""
    last: dict[str, str] = {}
    for r in rows:
        if r.get("project") in LATER_WINDOWS and r.get("trigger") != "base" \
                and r.get("result") in ("pass", "fail", "flaky") and r.get("hash") == hashes.get(str(r.get("feature"))):
            last[str(r.get("key"))] = str(r["result"])
    return sorted(k for k, result in last.items() if result == "fail" and k not in set(ran))


def of_change(row: Mapping[str, Any], *, run: str | None, session: str | None, checkout: str,
              commits: frozenset[str] = frozenset(), since: float | None = None) -> bool:
    """Whether *row* was recorded for the change a replay is run for: by the same pipeline
    *run* (or since it began, epoch seconds), on a commit of the change, or on uncommitted
    work by the same session or in the same checkout."""
    if row.get("commit") in commits:
        return True
    if run:
        return row.get("run") == run or (since is not None and _epoch(row) >= since)
    return not row.get("clean") and (row.get("checkout") == checkout
                                     or bool(session) and row.get("session") == session)


def _epoch(row: Mapping[str, Any]) -> float:
    """When a line was written, in epoch seconds; 0 when its time cannot be read."""
    try:
        at = datetime.fromisoformat(str(row.get("at")))
    except (TypeError, ValueError):
        return 0.0
    return (at if at.tzinfo else at.replace(tzinfo=timezone.utc)).timestamp()


def evidence_dir(brain: str, repo: str, line_id: str) -> Path:
    return ledger_dir(brain, repo) / "evidence" / _safe(line_id)


def _age_days(row: Mapping[str, Any], now: float) -> float:
    """How old a line is; 0 (young, kept) when its time cannot be read."""
    at = _epoch(row)
    return max(0.0, (now - at) / 86400) if at else 0.0


def _evidence_name(row: Mapping[str, Any], root: Path) -> str | None:
    """The name of the evidence folder *row* names, when that folder sits directly in
    *root* (the evidence root, resolved); None for no evidence or any other path."""
    raw = str(row.get("evidence") or "")
    if not raw:
        return None
    p = Path(raw)
    if not p.is_absolute() or p.name in ("", ".", ".."):
        return None
    try:
        if p.parent.resolve() != root:
            return None
    except (OSError, RuntimeError):     # RuntimeError: a symlink loop (Python < 3.13)
        return None
    return p.name


def _remove_folder(root: Path, name: str) -> bool:
    """Delete ``root/name`` when it is a real folder (a symlink is never followed nor
    removed) inside *root*. Returns whether it was removed."""
    path = root / name
    try:
        if path.is_symlink() or not path.is_dir() or not path.resolve().is_relative_to(root):
            return False
    except (OSError, RuntimeError):     # RuntimeError: a symlink loop (Python < 3.13)
        return False
    shutil.rmtree(path, ignore_errors=True)
    return not path.exists()


_STR_FIELDS = ("at", "key", "hash", "trigger", "result", "evidence")


def _well_formed(row: Any) -> bool:
    """A line the sweep may judge: an object whose fields it reads are text or null. Any
    other line is kept as it is."""
    return isinstance(row, dict) and all(
        isinstance(row.get(f), (str, type(None))) for f in _STR_FIELDS)


def _evidence_root(d: Path) -> Path | None:
    """The resolved evidence root of ledger folder *d*, or None when nothing may be
    deleted there: the Brain, repo or evidence folder is a symlink, or the root resolves
    outside ``<app data>/feature_map`` (§3.5: no symlink followed, nothing outside)."""
    fm = _app_data() / "feature_map"
    ev = d / "evidence"
    try:
        if any(p.is_symlink() for p in (d.parent, d, ev)) or d.parent.parent != fm:
            return None
        root = ev.resolve()
        return root if root.is_relative_to(fm.resolve()) and root != fm.resolve() else None
    except (OSError, RuntimeError):     # RuntimeError: a symlink loop (Python < 3.13)
        return None


def _kept(rows: Sequence[Mapping[str, Any]], now: float) -> tuple[set[int], set[int]]:
    """Which parsed rows keep their evidence and which rows stay (indexes into *rows*),
    by the module doc's rules. Rows are in file order (oldest first)."""
    by_key: dict[str, list[int]] = {}
    for i, r in enumerate(rows):
        by_key.setdefault(str(r.get("key")), []).append(i)
    keep_ev: set[int] = set()
    keep_line: set[int] = set()
    for i, r in enumerate(rows):
        age = _age_days(r, now)
        if age < EVIDENCE_DAYS:
            keep_ev.add(i)                                   # (c) recent
        if age < LINE_DAYS:
            keep_line.add(i)
    for key, idx in by_key.items():
        own = [i for i in idx if rows[i].get("trigger") != "base"]   # base is never "latest"
        passes = [i for i in own if rows[i].get("result") == "pass"]
        if passes:
            keep_ev.add(passes[-1])                          # (a) last good, any hash
        if own:
            latest = own[-1]
            if rows[latest].get("result") in ("fail", "flaky"):
                keep_ev.add(latest)                          # (b) current failure
            h = rows[latest].get("hash")
            keep_line.update([i for i in own if rows[i].get("hash") == h][-KEEP_LATEST:])
    keep_line |= {i for i in keep_ev if rows[i].get("evidence")}
    # pruning never changes a quarantine, in either direction: where it would, the key
    # and hash keep every line
    for key, idx in by_key.items():
        mine = [rows[i] for i in idx]
        for h in {rows[i].get("hash") for i in idx}:
            pair = [i for i in idx if rows[i].get("hash") == h]
            if all(i in keep_line for i in pair):
                continue
            kept = [rows[i] for i in idx if i in keep_line]
            if quarantined(mine, key, h) != quarantined(kept, key, h):
                keep_line.update(pair)
    return keep_ev, keep_line


def sweep(brain: str, repo: str, *, now: float | None = None) -> dict[str, int]:
    """Apply the retention rule (module doc) to one ledger and its evidence. Holding the
    ledger lock it reads the lines, decides, and rewrites the ledger (temp file, atomic
    rename) without the dropped lines; a line it cannot judge is kept as it is. Then,
    after the lock (a new line only ever names a new folder), it deletes the evidence
    folders named by the lines whose evidence it drops, and folders no line names that
    are older than ``ORPHAN_DAYS``. Returns ``{"evidence_removed", "lines_dropped"}``."""
    now = time.time() if now is None else now
    d = ledger_dir(brain, repo)
    path = d / "ledger.jsonl"
    with _locked(d):
        if not path.is_file():
            return {"evidence_removed": 0, "lines_dropped": 0}
        raws = _lines(path)
        parsed: list[tuple[int, dict]] = []
        unparsed: list[str] = []
        for n, raw in enumerate(raws):
            try:
                row = json.loads(raw)
            except json.JSONDecodeError:
                row = None
            if _well_formed(row):
                parsed.append((n, row))
            elif raw.strip():
                unparsed.append(raw)
        rows = [row for _n, row in parsed]
        keep_ev, keep_line = _kept(rows, now)
        drop_lines = {parsed[i][0] for i in range(len(rows)) if i not in keep_line}
        if drop_lines:
            body = "".join(raw + "\n" for n, raw in enumerate(raws)
                           if n not in drop_lines and raw.strip())
            fd, tmp = tempfile.mkstemp(dir=d, prefix=".ledger.", suffix=".tmp")
            try:
                with os.fdopen(fd, "w", encoding="utf-8") as fh:
                    fh.write(body)
                    fh.flush()
                    os.fsync(fh.fileno())
                os.replace(tmp, path)
            except BaseException:
                Path(tmp).unlink(missing_ok=True)
                raise
    root = _evidence_root(d)
    if root is None:
        return {"evidence_removed": 0, "lines_dropped": len(drop_lines)}
    named = {i: _evidence_name(r, root) for i, r in enumerate(rows)}
    keep_names = {named[i] for i in keep_ev if named[i]}
    drop_names = {name for i, name in named.items()
                  if name and i not in keep_ev and name not in keep_names}
    removed = sum(1 for name in sorted(drop_names) if _remove_folder(root, name))
    # an orphan: a folder no line names, by its name wherever the line's path points (app
    # data moved) or in a line it cannot judge, old enough to be past any replay whose
    # line is not appended yet
    all_names = {Path(str(r["evidence"])).name for r in rows if r.get("evidence")}
    entries: list[os.DirEntry] = []
    if root.is_dir():
        with os.scandir(root) as it:
            entries = list(it)
    for entry in entries:
        if entry.name in all_names or any(entry.name in raw for raw in unparsed):
            continue
        try:
            st = entry.stat(follow_symlinks=False)
        except OSError:
            continue
        if (now - st.st_mtime) / 86400 > ORPHAN_DAYS and _remove_folder(root, entry.name):
            removed += 1
    return {"evidence_removed": removed, "lines_dropped": len(drop_lines)}
