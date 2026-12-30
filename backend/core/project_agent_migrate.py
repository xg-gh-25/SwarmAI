"""One-time cleanup of what the retired Project Agent confirmation left on disk.

Until 2026-11-01 a person confirmed each Brain's ``project-agent.yaml``; that step is
gone (design 2026-11-01-brain-to-hive-zero-touch §2 item 1). Existing Brains still
carry its traces, which mislead whoever reads them, the agent included:

- retired keys (``status``, ``reviewed_*``, ``reserved_for_human``, ``placements``, …)
  and a header saying the file is a draft until someone confirms it;
- ``.project-agent-check.json``, the source check of the confirm step;
- in ``AGENTS.md``, the sentence that the definition "takes effect only once the owner
  confirms it on the Brain Hub card".

Since design 2026-12-01-project-agent-from-ddd §5 it also retires the knowledge a
definition used to copy (``identity.summary``, ``intake.handles`` / ``repos`` /
``placement``, ``watches``: copies of the DDD and bindings, retired as they are) and the
person's Brain rules (``rules``). The rules are the person's own words, so before a
definition that holds them is rewritten they are appended, word for word with their dates,
to ``.artifacts/project-agent/rules-archive.md`` (``archive_rules``), and only when that
append is read back whole is the definition rewritten; otherwise it is left as it is and
reported (``no-archive``). The archive is no DDD write (CDF is the DDD's only writer) and
the migration never decides which kind of knowledge a rule was: the person's requirements
reach the DDD through CDF. The rules' verification records are kept.

The summary is a copy only where the Brain's AGENTS.md says what the Brain is. Where it
does not (no AGENTS.md, no "What this DDD is", or still the new-Brain template's generic
paragraph), the summary was the one place that told this Brain apart, so it is first
written into that section (``carry_identity``, the AGENTS.md backed up first) and only
then retired; when that cannot be done the definition is left as it is (``no-identity``).

``migrate(workspace)`` runs at every workspace start and is a no-op once nothing is left
to clean, so it needs no marker. Every file it rewrites or deletes is first copied to
the Brain's ``.artifacts/project-agent/`` and the copy is checked byte for byte; when
the copy cannot be made or does not match, that file is left as it is and reported.
"""
from __future__ import annotations

import logging
import os
import re
import time
from pathlib import Path
from typing import Any

import yaml

logger = logging.getLogger(__name__)

PROJECT_AGENT_FILE = "project-agent.yaml"
CHECK_FILE = ".project-agent-check.json"
BACKUP_DIR = ".artifacts/project-agent"
#: where the retired Brain rules go, word for word (``archive_rules``)
RULES_ARCHIVE = f"{BACKUP_DIR}/rules-archive.md"
_ARCHIVE_HEAD = ("# Retired Brain rules\n\n"
                 "The person's rules for this Brain, kept word for word when Brain rules were retired\n"
                 "(design docs/design/2026-12-01-project-agent-from-ddd.md §5). Nothing reads this file:\n"
                 "a standing requirement reaches the Brain's policies through CDF, from the person's words.\n")
# the old headers: "A draft until a person confirms it on the Brain Hub form.",
# "Confirmed on the Brain Hub review card; ..." (the current HEADER says "Nothing in it is
# confirmed", which must not match)
_CONFIRM_HEADER = re.compile(r"a draft until|confirmed on the brain hub|confirms it on the brain hub", re.I)
# the AGENTS.md sentence, as agents wrote it: "It is a draft and takes effect only once
# the owner confirms it on the Brain Hub card." or "... and takes effect only once ..."
_DRAFT_SENTENCE = re.compile(r"It is a draft and takes effect only once the\s+owner confirms it on the\s+"
                             r"Brain Hub card\.")
_AND_CLAUSE = re.compile(r"\s+and takes effect only once the\s+owner confirms it on the\s+Brain Hub card\.")
_KEEPS = "The agent keeps it current; a dispatch uses the latest."


#: copies kept of one file: one migration writes AGENTS.md up to twice, and the first of the
#: two is the person's text. Older ones are in the hourly snapshot (core/store_backup).
_KEEP_COPIES = 3


def _backup(project_dir: Path, src: Path, name: str) -> bool:
    """Copy *src* into the Brain's backup directory and check the copy, the newest
    ``_KEEP_COPIES`` of which stay; False when it could not be made or does not match (the
    caller then leaves *src* alone)."""
    try:
        data = src.read_bytes()
        stamp = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
        dest = project_dir / BACKUP_DIR / f"{name}-{stamp}{src.suffix}"
        n = 1
        while dest.exists():
            n += 1
            dest = dest.with_name(f"{name}-{stamp}-{n}{src.suffix}")
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(data)
        if dest.read_bytes() != data:
            return False
        made = re.compile(rf"{re.escape(name)}-\d{{8}}T\d{{6}}Z(?:-\d+)*{re.escape(src.suffix)}")
        copies = sorted((p for p in dest.parent.iterdir() if made.fullmatch(p.name)),
                        key=lambda p: (p.stat().st_mtime_ns, len(p.name), p.name))
        for old in copies[:-_KEEP_COPIES]:
            old.unlink()
        return True
    except OSError as exc:
        logger.warning("project agent migration: no backup of %s: %s", src, exc)
        return False


def _archived_rows(raw: Any) -> list[tuple[str, str]]:
    """(words, date) of each rule a definition's ``rules`` holds, in order: a mapping's
    ``said`` and ``added``, or a bare string (written by hand)."""
    out: list[tuple[str, str]] = []
    for r in raw if isinstance(raw, list) else [raw] if raw else []:
        if isinstance(r, dict) and isinstance(r.get("said"), str) and r["said"].strip():
            out.append((r["said"], str(r.get("added") or "")))
        elif isinstance(r, str) and r.strip():
            out.append((r, ""))
    return out


def archive_rules(project_dir: Path, rules: Any) -> bool:
    """Append *rules* (a definition's ``rules`` value) word for word, each with the day it
    was added, to the Brain's ``RULES_ARCHIVE`` and read the file back: True when every
    rule is in it (a rule already archived is not written twice; nothing to archive is
    True). False when it could not be written or read back: the caller then keeps the
    definition as it is. Never raises."""
    rows = _archived_rows(rules)
    if not rows:
        return True
    path = Path(project_dir) / RULES_ARCHIVE
    try:
        if path.is_symlink():
            return False
        known = path.read_text(encoding="utf-8") if path.is_file() else ""
        new = [(said, added) for said, added in rows if f"\n{said}\n" not in known]
        if new:
            stamp = time.strftime("%Y-%m-%d", time.localtime())
            block = "".join(f"\n## Rule added {added or 'on an unknown day'} (archived {stamp})\n\n{said}\n"
                            for said, added in new)
            path.parent.mkdir(parents=True, exist_ok=True)
            exists = path.exists()
            with path.open("a", encoding="utf-8") as f:
                if not exists:
                    f.write(_ARCHIVE_HEAD)
                f.write(block)
        text = path.read_text(encoding="utf-8")
        return all(f"\n{said}\n" in text for said, _added in rows)
    except (OSError, UnicodeError) as exc:
        logger.warning("project agent migration: rules of %s not archived: %s", project_dir, exc)
        return False


def carry_identity(project_dir: Path, doc: Any) -> bool:
    """Put a definition's ``identity.summary`` into the Brain's AGENTS.md "What this DDD
    is" when the Brain has no identity of its own there (module doc). True when the Brain
    has an identity afterwards, or there is no summary to keep; False when AGENTS.md could
    not be backed up or written (the caller then keeps the definition). Never raises."""
    from core.project_agent_ddd import IDENTITY_HEADING, identity, section_text, without_template
    ident = doc.get("identity") if isinstance(doc, dict) else None
    summary = " ".join(str(ident.get("summary") or "").split()) if isinstance(ident, dict) else ""
    project_dir = Path(project_dir)
    if not summary or identity(project_dir):
        return True
    p = project_dir / "AGENTS.md"
    try:
        if p.is_symlink():
            return False
        if p.is_file():
            text = p.read_text(encoding="utf-8")
            if not _backup(project_dir, p, "AGENTS"):
                return False
        else:
            text = f"# {project_dir.name} — DDD Agent Guide\n"
        head = re.search(rf"^##\s+{re.escape(IDENTITY_HEADING)}\s*$", text, re.M)
        if head is None:
            new = text.rstrip("\n") + f"\n\n## {IDENTITY_HEADING}\n{summary}\n"
        else:
            rest = text[head.end():]
            end = re.search(r"^#{1,2}\s", rest, re.M)
            tail = rest[end.start():] if end else ""
            new = text[:head.end()] + f"\n{summary}\n" + ("\n" + tail if tail else "")
        _write(p, new)
        return identity(project_dir) == summary and \
            without_template(section_text(new) or "", project_dir.name) == summary
    except (OSError, UnicodeError) as exc:
        logger.warning("project agent migration: identity of %s not carried: %s", project_dir, exc)
        return False


def _write(path: Path, text: str) -> None:
    tmp = path.with_name(f".{path.name}.tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


def _definition(project_dir: Path) -> str:
    """``rewritten``, ``clean``, ``absent``, ``unreadable``, ``no-backup``, ``no-archive``
    (its rules could not be archived) or ``no-identity`` (its summary could not be put
    into AGENTS.md): in the last three the file is left as it is."""
    from core import project_agent_standard as std
    p = project_dir / PROJECT_AGENT_FILE
    if not p.is_file() or p.is_symlink():
        return "absent"
    try:
        raw = p.read_text(encoding="utf-8")
        doc = yaml.safe_load(raw) or {}
    except (OSError, UnicodeError, yaml.YAMLError):
        return "unreadable"
    if not isinstance(doc, dict):
        return "unreadable"
    header = "".join(line for line in raw.splitlines(keepends=True)[:8] if line.startswith("#"))
    clean = std.ordered(doc)
    if clean == doc and not _CONFIRM_HEADER.search(header):
        return "clean"
    if not archive_rules(project_dir, doc.get("rules")):
        return "no-archive"
    if not carry_identity(project_dir, doc):
        return "no-identity"
    if not _backup(project_dir, p, "previous"):
        return "no-backup"
    _write(p, std.HEADER + "# Rewritten in the standard order, retired fields dropped.\n"
           + yaml.safe_dump(clean, sort_keys=False, allow_unicode=True, width=100))
    return "rewritten"


def _check_file(project_dir: Path) -> str:
    p = project_dir / CHECK_FILE
    if not p.is_file() or p.is_symlink():
        return "absent"
    if not _backup(project_dir, p, "project-agent-check"):
        return "no-backup"
    p.unlink()
    return "deleted"


def _agents_md(project_dir: Path) -> str:
    p = project_dir / "AGENTS.md"
    if not p.is_file() or p.is_symlink():
        return "absent"
    try:
        text = p.read_text(encoding="utf-8")
    except (OSError, UnicodeError):
        return "unreadable"
    new = _AND_CLAUSE.sub(". " + _KEEPS, _DRAFT_SENTENCE.sub(_KEEPS, text))
    if new == text:
        return "clean"
    if not _backup(project_dir, p, "AGENTS"):
        return "no-backup"
    _write(p, new)
    return "rewritten"


def brain_dirs(workspace: Path) -> list[Path]:
    from core.project_agent import general_brain_dir
    projects = Path(workspace) / "Projects"
    out = [d for d in sorted(projects.iterdir()) if d.is_dir() and not d.is_symlink()] \
        if projects.is_dir() else []
    general = general_brain_dir(Path(workspace))
    return out + ([general] if general.is_dir() else [])


def migrate(workspace: Path) -> dict[str, dict[str, Any]]:
    """Clean every Brain of *workspace*; ``{brain: {definition, check_file, agents_md}}``
    for each Brain where something was done or could not be. Never raises."""
    out: dict[str, dict[str, Any]] = {}
    for d in brain_dirs(Path(workspace)):
        try:
            row = {"definition": _definition(d), "check_file": _check_file(d),
                   "agents_md": _agents_md(d)}
        except Exception as exc:  # noqa: BLE001 — one Brain never stops the others
            logger.warning("project agent migration of %s failed: %s: %s", d.name, type(exc).__name__, exc)
            row = {"error": type(exc).__name__}
        if any(v not in ("clean", "absent") for v in row.values()):
            out[d.name] = row
    if out:
        logger.info("project agent migration: %s", out)
    return out
