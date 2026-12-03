"""The walks one session replayed, for its Canvas Changes tab (design
docs/design/2026-12-03-feature-map-evidence-retention-and-native-review.md §5.2).

``for_session(session_id)`` reads every ledger under ``<app data>/feature_map/<brain>/
<repo>/`` and returns, per ledger holding a line of this session, the run card's
``FeatureCheckRepo`` shape (routers/pipelines ``_feature_checks``):

    {"repo", "rows", "missing", "missingKnown", "blocking": False,
     "changedExpectations": [], "error": ""}

- **rows**: the latest non-base line of each walk key whose ``session`` is this session's
  key (``app_session_id.session_key`` of the raw id: a ledger never holds the raw id), as
  ``{feature, walk, project, result, preExisting: False, files, cleared, commit, dirty}``.
  ``commit`` is the short sha the replay ran on, ``dirty`` that it ran with uncommitted
  changes. Only files that still exist inside the ledger's own evidence folder are
  listed (the engine's copy rule); a row whose files were swept says ``cleared``.
- **missing**: the features the session's commits reached and did not replay since, from
  the commit notice's in-process state (``notice.pending``, keyed by the raw id), matched
  to a ledger by the checkout its lines ran in (symlinks resolved), else by the repo
  folder's name when only one ledger of all has that name. When it is not known (the session was created before
  this process started, or its notice state was dropped since), ``missingKnown`` is false:
  never an empty list that reads as "all replayed". Entry labels are unique: a repo name
  two Brains share is ``<brain> · <repo>``, a reached repo with no ledger of its own that
  shares a name is its root.
- ``blocking`` is false (native work is never blocked); ``changedExpectations`` is empty
  (no run diff; the commit message lists them).

A session with no replay gets ``[]`` (no section), whatever the notice holds. Each parsed
ledger is cached on its file's mtime, size and inode, as an index of the latest line per
session and walk key, so an unchanged ledger is never read twice and a new line is seen at
once. Read-only; blocking, on the ``canvas_changes`` pool (core/session_changes.read).

Exports: for_session, clear_cache.
"""
from __future__ import annotations

import json
import logging
import os
import threading
from pathlib import Path
from typing import Any

from core.app_session_id import session_key
from core.feature_map import ledger, notice

logger = logging.getLogger(__name__)

SHORT_SHA = 9

#: the line fields a row is built from (the rest of a line is not kept in the cache)
_KEEP = ("feature", "walk", "project", "result", "commit", "clean", "checkout",
         "evidence_files")

#: ledger path -> ((mtime_ns, size, inode), {session key: {walk key: line}})
_CACHE: dict[str, tuple[tuple[int, int, int], dict[str, dict[str, dict]]]] = {}
_CACHE_LOCK = threading.Lock()


def clear_cache() -> None:
    with _CACHE_LOCK:
        _CACHE.clear()


def _parse(path: Path) -> dict[str, dict[str, dict]]:
    """The latest non-base line per walk key of every session the ledger names, in file
    (append) order. A line that does not parse, or whose session or key is not text, is
    skipped."""
    out: dict[str, dict[str, dict]] = {}
    for raw in ledger._lines(path):
        if not raw.strip():
            continue
        try:
            row = json.loads(raw)
        except json.JSONDecodeError:
            continue                          # a torn last line from a killed writer
        if not isinstance(row, dict) or row.get("trigger") == "base":
            continue
        sk, key = row.get("session"), row.get("key")
        if not isinstance(sk, str) or not sk or not isinstance(key, str):
            continue
        out.setdefault(sk, {})[key] = {k: row.get(k) for k in _KEEP}   # a later line wins
    return out


def _index(path: Path) -> dict[str, dict[str, dict]]:
    st = path.stat()
    sig = (st.st_mtime_ns, st.st_size, st.st_ino)
    with _CACHE_LOCK:
        hit = _CACHE.get(str(path))
        if hit and hit[0] == sig:
            return hit[1]
    # stat before read: a line appended meanwhile is cached under the older signature,
    # which the next stat no longer matches, so it is read again
    idx = _parse(path)
    with _CACHE_LOCK:
        _CACHE[str(path)] = (sig, idx)
    return idx


def _ledgers() -> list[tuple[str, str, Path]]:
    """(brain, repo, ledger dir) of every ledger, sorted."""
    root = ledger._app_data() / "feature_map"
    out = []
    try:
        brains = sorted(p for p in root.iterdir() if p.is_dir())
    except OSError:
        return []
    for b in brains:
        try:
            repos = sorted(p for p in b.iterdir() if (p / "ledger.jsonl").is_file())
        except OSError:
            continue
        out.extend((b.name, r.name, r) for r in repos)
    return out


def _real(path: str) -> str:
    """*path* with its symlinks resolved (a checkout reached through a link is the same
    checkout); the path as given when it cannot be resolved."""
    try:
        return os.path.realpath(path)
    except (OSError, ValueError):
        return path


def _row(line: dict, evidence_root: Path) -> dict[str, Any]:
    listed = [f for f in line.get("evidence_files") or [] if isinstance(f, str) and f]
    inside, files = [], []
    for f in listed:
        try:
            p = Path(f).resolve()
        except (OSError, RuntimeError):       # RuntimeError: a symlink loop (Python < 3.13)
            continue
        if p.is_relative_to(evidence_root):
            inside.append(f)
            if p.is_file():
                files.append(f)
    commit = line.get("commit")
    return {"feature": str(line.get("feature") or ""), "walk": str(line.get("walk") or ""),
            "project": str(line.get("project") or ""), "result": str(line.get("result") or ""),
            "preExisting": False, "files": files, "cleared": len(files) < len(inside),
            "commit": commit[:SHORT_SHA] if isinstance(commit, str) else "",
            "dirty": line.get("clean") is False}


def for_session(session_id: str, *, created_at: float | None = None) -> list[dict[str, Any]]:
    """The session's Feature Map checks (module doc); ``[]`` when it replayed nothing.
    *created_at*: when the session was created (epoch seconds; None: unknown), which
    decides whether what it did not replay is known (``notice.pending``)."""
    if not isinstance(session_id, str) or not session_id:
        return []
    sk = session_key(session_id)
    entries: list[dict[str, Any]] = []
    ledgers = _ledgers()
    names_all = [repo for _b, repo, _d in ledgers]
    for brain, repo, d in ledgers:
        try:
            mine = _index(d / "ledger.jsonl").get(sk)
        except OSError as exc:                # a ledger that vanished or cannot be read
            logger.warning("feature map session view: %s/%s not read: %s", brain, repo, exc)
            continue
        if not mine:
            continue
        evidence_root = (d / "evidence").resolve()
        lines = sorted(mine.values(), key=lambda r: (str(r.get("feature")), str(r.get("walk")),
                                                     str(r.get("project"))))
        entries.append({"brain": brain, "repo": repo,
                        "checkouts": {str(r.get("checkout")) for r in lines if r.get("checkout")},
                        "rows": [_row(r, evidence_root) for r in lines], "missing": set()})
    if not entries:
        return []
    reached = notice.pending(session_id, created_at=created_at)
    for root, features in (reached or {}).items():
        name = os.path.basename(root.rstrip("/")) or root
        real = _real(root)
        by_name = [e for e in entries if e["brain"] and e["repo"] == name]
        target = (next((e for e in entries if real in {_real(c) for c in e["checkouts"]}), None)
                  # by name only when one ledger of all has that name: a name two Brains
                  # share decides nothing, whether or not the session replayed in both
                  or (by_name[0] if len(by_name) == 1 and names_all.count(name) == 1 else None))
        if target is None:
            target = {"brain": "", "repo": name, "root": root, "checkouts": {root},
                      "rows": [], "missing": set()}
            entries.append(target)
        target["missing"].update(features)
    names = [e["repo"] for e in entries]
    out = []
    for e in entries:
        label = e["repo"]
        if names.count(e["repo"]) > 1:
            # two Brains with a repo of one name: the Brain tells them apart; a reached
            # repo with no ledger of its own: its root
            label = f"{e['brain']} · {e['repo']}" if e["brain"] else e["root"]
        out.append({"repo": label, "rows": e["rows"], "missing": sorted(e["missing"]),
                    "missingKnown": reached is not None, "blocking": False,
                    "changedExpectations": [], "error": ""})
    return out
