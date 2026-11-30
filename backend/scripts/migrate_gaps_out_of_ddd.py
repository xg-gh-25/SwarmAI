"""One-time retirement of the gaps CDF wrote into the DDD (design
docs/design/2026-11-30-cdf-gaps-out-of-ddd.md §3).

CDF no longer writes gaps: work left for later is a ToDo, a lasting weak point a
pitfall. The gaps it wrote before stay in the main files until this script retires them.
One rule, no judgment per entry: every entry carrying ``gap kind:`` and CDF's
``<!-- cand:… -->`` marker, in a project's IMPROVEMENT "What to Watch For" or a General
Brain document's "Open Gaps", leaves its main file with status ``closed`` (history a
recurrence may repeat, never ``withdrawn``, which would refuse the same weak point when
it comes back), and its whole text goes into an archive document under
``Knowledge/Archives/`` (``<date>-<project>-retired-gaps.md``, each entry's first line
marked ``[retired gap <date>]``), where a search still finds it. No ToDo is made and
nothing is rewritten as a pitfall. Entries without the marker or without a gap kind
(written by hand, by the New Brain bootstrap) are not touched. The rule recognises the
gap shape only, in any project.

Steps:
1. The dry run (the default) lists the gaps per project, class (``A-risk``, ``A-debt``,
   ``A-deferred``, ``A-process``) and kind with their ids, when and from which source
   each was written, and how many gaps the three old closing paths closed before, into
   ``--out`` (JSON and Markdown). It changes nothing.
2. ``--apply`` needs ``--said``: the person's own words of this turn, one whole sentence
   of their latest message in this session (``SWARM_APP_SESSION_ID``), checked as a
   withdrawal on their words is (``withdraw_on_words._check_words``). One authorisation,
   one run. The script checks only that the words are the person's; which classes they
   authorise is read by whoever runs it, who names those with ``--classes`` (design §3.2:
   one sentence may authorise every class, or one class each).
3. Then: a backup of every file it will change (tar.gz, each member's sha256 checked)
   and of ``ingestion.db`` (sqlite backup API; the copy must open, pass its integrity
   check and hold as many rows per table as the store). Without a verified backup
   nothing else runs.
4. The archive is written and every id of the batch checked in it; then each file's
   gaps of one class are withdrawn at once (``governed_edit.withdraw_many``: status
   ``closed``, actor ``user`` carried out by the agent, the words recorded), and each
   result is a line of the record (JSONL, keyed by cand id). A second run finds nothing
   left and changes nothing.

Usage (from backend/):
    python -m scripts.migrate_gaps_out_of_ddd                      # dry run
    python -m scripts.migrate_gaps_out_of_ddd --apply --said "<the person's sentence>"
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sqlite3
import sys
import tarfile
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

from core.ingestion.withdraw_on_words import WithdrawError  # noqa: F401 (raised to the caller)

_KIND = re.compile(r"gap kind:\s*([a-z_]+)")
SECTIONS = ("What to Watch For", "Open Gaps")
CLASS_OF = {"risk": "A-risk", "debt": "A-debt", "deferred_finding": "A-deferred",
            "process_issue": "A-process"}
GENERAL = "General Brain"
REASON = "plan A: gaps leave the DDD ({klass})"


class BackupFailed(RuntimeError):
    """The backup did not verify: nothing was changed."""


@dataclass(frozen=True)
class Gap:
    project: str          # the project, or GENERAL for a General Brain document
    path: str             # workspace-relative
    anchor: str
    cand: str             # the candidate id (the inbox row's id)
    kind: str
    klass: str
    text: str


# ── scan ───────────────────────────────────────────────────────────────────────

def _files(workspace: Path) -> list[tuple[str, Path]]:
    """(project or GENERAL, file) for every project IMPROVEMENT and General Brain
    document."""
    from core.ingestion.main_files import main_cognition_files
    out = []
    for path in main_cognition_files(workspace):
        rel = path.relative_to(workspace).parts
        if rel[0] == "Projects" and path.name == "IMPROVEMENT.md":
            out.append((rel[1], path))
        elif rel[0] == "Knowledge":
            out.append((GENERAL, path))
    return out


def scan(workspace: Path) -> list[Gap]:
    """Every CDF-written gap entry in force, in file order."""
    from core.ingestion.units import parse_units
    out = []
    for project, path in _files(workspace):
        for unit in parse_units(path, root=workspace):
            identity = str(unit.identity)
            if unit.section not in SECTIONS or not identity.startswith("cand:"):
                continue
            kind = _KIND.search(unit.text)
            if kind is None:
                continue
            cand = identity[len("cand:"):].removesuffix(".unit")
            out.append(Gap(project, path.relative_to(workspace).as_posix(), unit.anchor, cand,
                           kind.group(1), CLASS_OF.get(kind.group(1), f"A-{kind.group(1)}"),
                           unit.text))
    return out


def _sources(gaps: list[Gap]) -> dict[str, dict[str, Any]]:
    """cand -> {written, source}: when and from which source each gap was written."""
    from core.ingestion.store import connect_ro
    try:
        conn = connect_ro()
    except Exception:  # noqa: BLE001 -- no store: the report says unknown
        return {}
    try:
        out = {}
        for gap in gaps:
            row = conn.execute("SELECT created_at, COALESCE(source_v2, source) FROM ingestion_inbox "
                               "WHERE id=?", (gap.cand,)).fetchone()
            out[gap.cand] = {"written": row[0], "source": row[1]} if row else {}
        return out
    finally:
        conn.close()


def _closed_before() -> dict[str, int]:
    """How many gaps each of the three old closing paths closed: a run's report (its
    ``gaps_closed`` events), an S7 event (a closed retirement by ``cdf:override``) and a
    tick (``cdf:maintenance``)."""
    from core.ingestion.store import connect_ro
    out = {"run_report": 0, "session_event": 0, "ticked": 0, "other": 0}
    try:
        conn = connect_ro()
    except Exception:  # noqa: BLE001
        return out
    try:
        for (detail,) in conn.execute("SELECT detail FROM ingestion_events WHERE kind='gaps_closed'"):
            try:
                out["run_report"] += json.loads(detail or "{}").get("result") == "closed"
            except (TypeError, ValueError):
                continue
        for absent, relations in conn.execute(
                "SELECT anchors_absent, relations FROM ingestion_writes "
                "WHERE op_kind='user_redact' AND step='done'"):
            try:
                text = (json.loads(absent or "[]") or [""])[0]
                item = (json.loads(relations or "[]") or [{}])[0]
            except (TypeError, ValueError, IndexError):
                continue
            if item.get("status") != "closed" or "gap kind:" not in str(text):
                continue
            actor = str(item.get("actor") or "")
            if actor.startswith("cdf:run"):
                continue                   # a run's close: counted by its event above
            if actor == "cdf:override":
                out["session_event"] += 1
            elif actor == "cdf:maintenance":
                out["ticked"] += 1
            else:
                out["other"] += 1
        return out
    finally:
        conn.close()


def report(gaps: list[Gap]) -> dict[str, Any]:
    by_project: dict[str, int] = {}
    by_class: dict[str, int] = {}
    by_kind: dict[str, int] = {}
    for gap in gaps:
        by_project[gap.project] = by_project.get(gap.project, 0) + 1
        by_class[gap.klass] = by_class.get(gap.klass, 0) + 1
        by_kind[gap.kind] = by_kind.get(gap.kind, 0) + 1
    sources = _sources(gaps)
    return {"total": len(gaps), "by_project": by_project, "by_class": by_class, "by_kind": by_kind,
            "ids": [g.cand for g in gaps], "closed_before": _closed_before(),
            "gaps": [{"cand": g.cand, "project": g.project, "path": g.path, "class": g.klass,
                      "kind": g.kind, **sources.get(g.cand, {})} for g in gaps]}


def _write_report(out_dir: Path, rep: dict[str, Any]) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "migrate-gaps-dry-run.json").write_text(
        json.dumps(rep, ensure_ascii=False, indent=1), encoding="utf-8")
    lines = [f"# CDF gaps to retire: {rep['total']}", "", "| Project | Gaps |", "|---|---|"]
    lines += [f"| {k} | {v} |" for k, v in rep["by_project"].items()]
    lines += ["", "| Class | Gaps |", "|---|---|"] + [f"| {k} | {v} |" for k, v in rep["by_class"].items()]
    lines += ["", "Closed before, by path: " + ", ".join(f"{k} {v}" for k, v in rep["closed_before"].items()), ""]
    (out_dir / "migrate-gaps-dry-run.md").write_text("\n".join(lines), encoding="utf-8")


# ── backup ─────────────────────────────────────────────────────────────────────

def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _tar_backup(files: list[Path], dest: Path) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    want = {}
    with tarfile.open(dest, "w:gz") as tar:
        for path in files:
            want[str(path).lstrip("/")] = _sha(path.read_bytes())
            tar.add(path, arcname=str(path))
    with tarfile.open(dest, "r:gz") as tar:
        got = {m.name.lstrip("/"): _sha(tar.extractfile(m).read()) for m in tar.getmembers() if m.isfile()}
    if got != want:
        raise BackupFailed(f"{dest} does not hold the files as they are")


def _verify_db_copy(source: sqlite3.Connection, copy: Path) -> None:
    check = sqlite3.connect(f"file:{copy.resolve().as_posix()}?mode=ro", uri=True)
    try:
        if check.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            raise BackupFailed(f"{copy} fails its integrity check")
        tables = [r[0] for r in source.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")]
        for table in tables:
            a = source.execute(f'SELECT COUNT(*) FROM "{table}"').fetchone()[0]
            b = check.execute(f'SELECT COUNT(*) FROM "{table}"').fetchone()[0]
            if a != b:
                raise BackupFailed(f"{copy}: {table} holds {b} rows, the store {a}")
    finally:
        check.close()


def backup(files: list[Path], root: Path) -> dict[str, str]:
    """The verified backup of *files* and ingestion.db under *root*; raises BackupFailed."""
    from core.ingestion.api import ingestion_db_path
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    folder = root / f"migrate-gaps-{stamp}"
    docs = folder / "docs.tar.gz"
    _tar_backup(files, docs)
    db = folder / "ingestion.db"
    source = sqlite3.connect(str(ingestion_db_path()))
    try:
        copy = sqlite3.connect(str(db))
        try:
            source.backup(copy)
        finally:
            copy.close()
        _verify_db_copy(source, db)
    finally:
        source.close()
    return {"docs": str(docs), "db": str(db)}


# ── archive and withdrawal ─────────────────────────────────────────────────────

def _slug(project: str) -> str:
    from core.ingestion.contracts_v2 import slugify
    return slugify(project) or "project"


def _archive_path(workspace: Path, project: str, day: str) -> Path:
    return workspace / "Knowledge" / "Archives" / f"{day}-{_slug(project)}-retired-gaps.md"


def _write_archive(workspace: Path, project: str, gaps: list[Gap], day: str) -> Path:
    """Add *gaps* (whole, first line marked) to the project's archive document."""
    path = _archive_path(workspace, project, day)
    text = path.read_text(encoding="utf-8") if path.is_file() else (
        f"# Retired gaps: {project} ({day})\n\n"
        "CDF gap entries retired from the main files with status closed (design "
        "2026-11-30-cdf-gaps-out-of-ddd). Not in force: kept so that a search finds them; a "
        "session that meets one again checks it against the code and extracts it anew.\n")
    for kind in sorted({g.kind for g in gaps}):
        new = [g for g in gaps if g.kind == kind and f"cand:{g.cand}.unit" not in text
               and f"cand:{g.cand} " not in text]
        if not new:
            continue
        heading = f"## {kind}"
        block = "\n".join(f"[retired gap {day}] {g.text.strip()}" for g in new)
        if heading in text:
            head = text.index(heading) + len(heading)
            nxt = text.find("\n## ", head)
            at = len(text) if nxt < 0 else nxt
            text = text[:at].rstrip("\n") + "\n" + block + "\n" + text[at:]
        else:
            text = text.rstrip("\n") + f"\n\n{heading}\n\n{block}\n"
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)
    return path


def _recorded(record: Path) -> set[str]:
    if not record.is_file():
        return set()
    out = set()
    for line in record.read_text(encoding="utf-8").splitlines():
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if row.get("result") == "withdrawn":
            out.add(str(row.get("cand")))
    return out


def _append(record: Path, row: dict[str, Any]) -> None:
    record.parent.mkdir(parents=True, exist_ok=True)
    with record.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps({**row, "at": datetime.now(timezone.utc).isoformat()},
                            ensure_ascii=False) + "\n")


def apply(workspace: Path, gaps: list[Gap], *, said: str, session_id: str, backup_root: Path,
          record: Path, day: str) -> dict[str, Any]:
    """Retire *gaps* (module docstring, steps 2-4)."""
    from core.ingestion.governed_edit import StaleRevision, withdraw_many
    from core.ingestion.withdraw_on_words import _check_words
    _check_words(said, session_id)                       # raises WithdrawError
    done = _recorded(record)
    gaps = [g for g in gaps if g.cand not in done]
    if not gaps:
        return {"withdrawn": 0, "backup": None, "archives": []}
    files = sorted({workspace / g.path for g in gaps})
    saved = backup(files, backup_root)                   # raises BackupFailed
    archives = []
    for project in sorted({g.project for g in gaps}):
        mine = [g for g in gaps if g.project == project]
        path = _write_archive(workspace, project, mine, day)
        text = path.read_text(encoding="utf-8")
        missing = [g.cand for g in mine if f"cand:{g.cand}" not in text]
        if missing:
            raise RuntimeError(f"the archive {path} lacks {missing}: nothing withdrawn")
        archives.append(str(path.relative_to(workspace)))
    withdrawn = 0
    for rel in sorted({g.path for g in gaps}):
        for klass in sorted({g.klass for g in gaps if g.path == rel}):
            batch = [g for g in gaps if g.path == rel and g.klass == klass]
            for attempt in (1, 2):
                try:
                    withdraw_many([g.anchor for g in batch], REASON.format(klass=klass), actor="user",
                                  status="closed", carried_by="agent", said=said)
                    break
                except StaleRevision:
                    if attempt == 2:
                        raise
            for g in batch:
                _append(record, {"cand": g.cand, "anchor": g.anchor, "class": klass,
                                 "result": "withdrawn", "archive": str(_archive_path(
                                     workspace, g.project, day).relative_to(workspace))})
            withdrawn += len(batch)
    return {"withdrawn": withdrawn, "backup": saved, "archives": archives}


# ── run ────────────────────────────────────────────────────────────────────────

def main(argv: Optional[list[str]] = None, *, session_id: Optional[str] = None) -> dict[str, Any]:
    from config import get_app_data_dir, get_swarmws
    ap = argparse.ArgumentParser(prog="migrate_gaps_out_of_ddd", description=__doc__.splitlines()[0])
    ap.add_argument("--workspace", help="the SwarmWS root (default: as the backend resolves it)")
    ap.add_argument("--out", help="where the dry-run report goes (default: <workspace>/Outputs/"
                                  "migrate-gaps-out-of-ddd)")
    ap.add_argument("--backup-root", help="default: <app data>/backups")
    ap.add_argument("--record", help="default: <app data>/state/migrate_gaps_out_of_ddd.jsonl")
    ap.add_argument("--classes", help="comma-separated classes (A-risk,A-debt,A-deferred,A-process)")
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--said", help="with --apply: the person's own sentence of this turn")
    a = ap.parse_args(argv)
    workspace = Path(a.workspace or get_swarmws()).expanduser()
    data = Path(get_app_data_dir())
    gaps = scan(workspace)
    if a.classes:
        wanted = {c.strip() for c in a.classes.split(",") if c.strip()}
        gaps = [g for g in gaps if g.klass in wanted]
    rep = report(gaps)
    _write_report(Path(a.out).expanduser() if a.out else workspace / "Outputs" / "migrate-gaps-out-of-ddd", rep)
    if not a.apply:
        return {"dry_run": True, **{k: v for k, v in rep.items() if k != "gaps"}}
    if not a.said:
        raise SystemExit("--apply needs --said: the person's own words of this turn")
    sid = session_id if session_id is not None else os.environ.get("SWARM_APP_SESSION_ID", "").strip()
    day = datetime.now(timezone.utc).date().isoformat()
    out = apply(workspace, gaps, said=a.said, session_id=sid,
                backup_root=Path(a.backup_root).expanduser() if a.backup_root else data / "backups",
                record=Path(a.record).expanduser() if a.record else data / "state" / "migrate_gaps_out_of_ddd.jsonl",
                day=day)
    return {"dry_run": False, "total": rep["total"], **out, "left": len(scan(workspace))}


if __name__ == "__main__":
    try:
        result = main()
    except (WithdrawError, BackupFailed) as exc:
        print(json.dumps({"ok": False, "detail": str(exc)}, ensure_ascii=False))
        sys.exit(2)
    print(json.dumps({"ok": True, **result}, ensure_ascii=False, indent=1))
