"""Which COEs are open: rendered from the COE Registry plus the not-yet-distilled signals.

A COE's state (open / resolved) is live working state, so nothing writes it into
MEMORY.md's Open Threads any more (CDF design: only CDF writes governed files, and
written text is never edited in place). The state is computed on read from two
inputs, each covering its own days, with no overlap and no guess:

1. **Baseline: MEMORY.md ``## COE Registry``.** Each registry entry carries its status
   (``🔍 Investigating`` / ``✅ Resolved``), folded by distillation from every
   DailyActivity day it has marked ``distilled: true``. Entries with neither status
   (hand-written post-mortems) are records, not live problems, and are skipped.
2. **Delta: the DailyActivity days not marked distilled.** Their JSONL sidecar records
   carry ``coe_signal`` (``candidate`` | ``resolution``) and ``coe_topic``. Folded in
   date order, file order within a day: a candidate opens (or counts on) a COE, a
   resolution closes it, a later candidate re-opens it.

After the CDF cutover distillation never runs, so every new day is in the delta and
the registry stays as the frozen baseline. Matching is by ``coe_key`` only (the key the
registry uses), never by shared words. Nothing here writes a file.

Every day stays in the delta, so what a day's two files say is kept in memory
(``_days``) and a file is read again only when its own state (inode, size, mtime)
changed. All of it is blocking file work: an async caller runs it on a thread pool.

Reader: the DailyActivity summariser (open COE titles, so a later report of the same
problem reuses its title and key).

Key public symbols: ``coe_key``, ``COEState``, ``coe_states``, ``open_coes``,
``open_coe_titles``.
"""
from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

logger = logging.getLogger(__name__)

_SIGNALS = ("candidate", "resolution")
_OPEN_MARK = "🔍 Investigating"
_RESOLVED_MARK = "✅ Resolved"
_DATE_RE = re.compile(r"\d{4}-\d{2}-\d{2}")


def coe_key(topic: str) -> str:
    """Record key of a COE topic: its title as format_memory_entry stores it
    (``strip().strip("*").rstrip(".").strip()``) with inner ``**`` dropped (an Open
    Threads title is written without them), casefolded. The one definition."""
    return topic.strip().strip("*").rstrip(".").strip().replace("**", "").casefold()


@dataclass
class COEState:
    """State of one COE key."""

    key: str
    title: str
    open: bool = False
    last: str = ""           # date of the latest known signal


def _registry_baseline(memory_text: str) -> dict[str, COEState]:
    """COE Registry entries that carry a live status, keyed by ``coe_key``."""
    from core.ddd_entry_lifecycle import parse_entries

    m = re.search(r"^## COE Registry[ \t]*$", memory_text, re.M)
    if not m:
        return {}
    body = memory_text[m.end():]
    nxt = re.search(r"^## (?!#)", body, re.M)
    if nxt:
        body = body[:nxt.start()]
    # parse_entries numbers lines from 0 (the synthetic header is line 0), so the
    # entry's lead is combined line ``line_number``.
    combined = "## COE Registry" + body
    lines = combined.split("\n")
    out: dict[str, COEState] = {}
    for e in parse_entries(combined):
        lead = lines[e.line_number] if 0 <= e.line_number < len(lines) else ""
        if _OPEN_MARK in lead:
            is_open = True
        elif _RESOLVED_MARK in lead:
            is_open = False
        else:
            continue
        dates = _DATE_RE.findall(lead.split("Sessions:", 1)[-1]) if "Sessions:" in lead else []
        key = coe_key(e.title)
        if key:
            out[key] = COEState(key=key, title=e.title.strip("*").strip(), open=is_open,
                                last=max(dates) if dates else "")
    return out


def _day_file(knowledge: Path, name: str) -> Path | None:
    """The day's .md wherever retention left it: DailyActivity/, then the archive
    (context_health and distillation move it to Archives/; older layouts used
    Archives/DailyActivity/)."""
    for folder in ("DailyActivity", "Archives", "Archives/DailyActivity"):
        path = knowledge / folder / name
        if path.is_file():
            return path
    return None


#: file -> (its state when read, what it said): the days of the last ``coe_states`` call
#: (replaced whole by the next one, so a deleted day leaves with it)
_days: dict[Path, tuple[tuple[int, int, int], Any]] = {}


def _kept(path: Path, read: Callable[[Path], tuple[Any, bool]], seen: dict) -> Any:
    """What *read* says of *path*: ``_days``'s answer while the file is unchanged. The state
    is taken before the read, so a file replaced meanwhile is read again next time.
    *read* returns ``(answer, whole)``; an answer that is not whole is not kept."""
    st = path.stat()
    state = (st.st_ino, st.st_size, st.st_mtime_ns)
    entry = _days.get(path)
    if entry is None or entry[0] != state:
        answer, whole = read(path)
        if not whole:
            return answer
        entry = (state, answer)
    seen[path] = entry
    return entry[1]


def _is_distilled(md: Path) -> tuple[bool, bool]:
    from core.daily_activity_writer import parse_frontmatter

    fm, _ = parse_frontmatter(md.read_text(encoding="utf-8"))
    return bool((fm or {}).get("distilled")), True


def _day_signals(jsonl: Path) -> tuple[tuple[tuple[str, str, str], ...], bool]:
    """``(signal, key, topic)`` of each COE signal in one sidecar, in file order."""
    from core.daily_activity_writer import read_jsonl_sidecar_whole

    records, whole = read_jsonl_sidecar_whole(jsonl)
    out = []
    for rec in records:
        signal = str(rec.get("coe_signal") or "").strip()
        topic = str(rec.get("coe_topic") or "").strip()
        key = coe_key(topic) if topic else ""
        if signal in _SIGNALS and key:
            out.append((signal, key, topic))
    return tuple(out), whole


def _undistilled_sidecars(workspace: Path, seen: dict) -> list[Path]:
    """JSONL sidecars of DailyActivity days whose .md is not marked distilled, by date.

    The .md (live or archived) carries the ``distilled`` flag. A sidecar whose .md is
    gone everywhere is skipped: archives are deleted after 365 days, so a COE whose
    last signal is older than that is no longer shown (stated limit, not a guess).
    """
    knowledge = workspace / "Knowledge"
    out = []
    for jsonl in sorted((knowledge / "DailyActivity").glob("*.jsonl"), key=lambda p: p.name):
        md = _day_file(knowledge, jsonl.with_suffix(".md").name)
        if md is None:
            continue
        try:
            distilled = _kept(md, _is_distilled, seen)
        except OSError:
            continue
        if not distilled:
            out.append(jsonl)
    return out


def coe_states(workspace: str | Path) -> dict[str, COEState]:
    """Registry baseline with every undistilled day's COE signals folded on top. Blocking."""
    global _days
    ws = Path(workspace)
    memory = ws / ".context" / "MEMORY.md"
    try:
        states = _registry_baseline(memory.read_text(encoding="utf-8"))
    except FileNotFoundError:
        states = {}
    seen: dict[Path, tuple[tuple[int, int, int], Any]] = {}
    for path in _undistilled_sidecars(ws, seen):
        day = path.stem[:10]
        try:
            signals = _kept(path, _day_signals, seen)
        except OSError:          # gone since it was listed
            continue
        for signal, key, topic in signals:
            st = states.get(key)
            if st is None:
                st = states[key] = COEState(key=key, title=topic.strip("*").strip())
            if signal == "candidate":
                st.open = True
            else:
                st.open = False
            st.last = day
    _days = seen
    return states


def open_coes(workspace: str | Path) -> list[COEState]:
    """Open COEs, latest signal first. Never raises: an error returns []."""
    try:
        states = coe_states(workspace)
    except Exception:  # noqa: BLE001 — the briefing must never fail on this
        logger.warning("coe_threads: COE state unavailable", exc_info=True)
        return []
    return sorted((s for s in states.values() if s.open),
                  key=lambda s: (s.last, s.key), reverse=True)


def open_coe_titles(workspace: str | Path) -> list[str]:
    """Titles of the open COEs (for the summariser to reuse verbatim)."""
    return [s.title for s in open_coes(workspace)]
