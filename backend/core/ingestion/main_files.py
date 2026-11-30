"""The main cognition files, and withdrawing what is ticked done in them.

- ``main_cognition_files``: the four DDD documents of every project, MEMORY and
  EVOLUTION, and the General Brain documents CDF writes into: what CDF's automated
  withdrawals may reach (``governed_edit.withdraw``), what health and the brain cleanup
  read.
- ``withdraw_ticked``: every entry ticked ``- [x]`` in those files is finished, so it
  leaves its main file (design 2026-10-30-brain-driven §2.2); the daily maintenance runs
  it (``worker._withdraw_ticked``).
- ``run_query``: the text a pipeline run's recall is ranked by (its REQUIREMENTS).
"""
from __future__ import annotations

import logging
import re
from pathlib import Path

logger = logging.getLogger(__name__)

_TICKED = re.compile(r"^- \[[xX]\]")
_OPEN_CHILD = re.compile(r"\n[ \t]+- \[ \]")


def run_query(run_dir: Path | str | None) -> str:
    """The text a run's recall is ranked by: its REQUIREMENTS, else nothing."""
    if run_dir is None:
        return ""
    try:
        return (Path(run_dir) / "REQUIREMENTS.md").read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return ""


def withdraw_ticked(workspace: Path, *, files: "list[Path] | None" = None) -> int:
    """Withdraw every entry ticked ``- [x]`` from the main cognition files as ``done``
    (design 2026-10-30-brain-driven §2.2: a finished item is mechanically not in force;
    done is history a recurrence may repeat). Returns how many were withdrawn; one that a
    concurrent edit made stale is left for the next pass."""
    from .governed_edit import StaleRevision, withdraw
    from .units import parse_units
    targets = files if files is not None else main_cognition_files(workspace)
    count = 0
    for path in targets:
        try:
            units = parse_units(path, root=workspace)
        except (OSError, ValueError):
            logger.warning("withdraw_ticked: %s unreadable", path, exc_info=True)
            continue
        for unit in units:
            if not _TICKED.match(unit.text.lstrip()):
                continue
            if _OPEN_CHILD.search(unit.text):
                # an open sub-item under a ticked parent is not done: left for the person
                logger.info("withdraw_ticked: %s has an open sub-item; kept", unit.anchor)
                continue
            try:
                withdraw(unit.anchor, "ticked done", actor="cdf:maintenance", status="done")
                count += 1
            except (StaleRevision, ValueError, PermissionError):
                logger.info("withdraw_ticked: %s left for the next pass", unit.anchor, exc_info=True)
    return count


def main_cognition_files(workspace: Path) -> list[Path]:
    """The four DDD documents of every project, MEMORY and EVOLUTION, and the General
    Brain documents CDF writes into (a brain like a project's, read in every project)."""
    from core.project_registry import DDD_CANONICAL_DOCS
    from core.ddd_paths import ddd_path
    out: list[Path] = []
    projects = workspace / "Projects"
    if projects.is_dir():
        for project in sorted(p for p in projects.iterdir() if p.is_dir() and not p.name.startswith(".")):
            out += [p for doc in DDD_CANONICAL_DOCS
                    if (p := ddd_path(project, "understanding") / doc).is_file()]
    out += [p for n in ("MEMORY.md", "EVOLUTION.md") if (p := workspace / ".context" / n).is_file()]
    from .relations_v2 import general_brain_files
    return out + general_brain_files(workspace)


__all__ = ["main_cognition_files", "run_query", "withdraw_ticked"]
