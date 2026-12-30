"""Working and episodic memory injection.

- ``select_context_file``: MEMORY.md whole, every unit (no budget, no score: design
  2026-10-30-cdf-agent-decides D11). Of EVOLUTION.md, which is a record like TIMELINE,
  the rule of every kind of mistake made more than once, and the newest one-time entries
  by title (``evolution_prompt``: design 2026-12-28-evolution-prompt-form).
- ``select_daily_activity`` admits the complete session rows of the two most recent
  days that have rows, newest first, with no follow-up lines (design
  docs/design/2026-10-31-continue-lookback-todo.md D1).
- ``select_timeline`` admits complete month summaries (current and previous month),
  counted on the text the prompt shows; events are read from the file (design
  docs/design/2026-10-31-continue-lookback-todo.md D3).
- Nothing slices, shortens, or rewrites semantic content. A unit CDF's store records as
  external is shown inside an UNTRUSTED fence (``core.ingestion.untrusted_fence``).
"""
from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, replace
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable


from core.context_directory_loader import (
    DAILY_ACTIVITY_INJECTION_BUDGET as DAILY_ACTIVITY_BUDGET,
    TIMELINE_BUDGET_TOKENS as TIMELINE_BUDGET,
)
from core.daily_activity_writer import parse_frontmatter, read_jsonl_sidecar

# The rows of the two most recent days that have rows, one per session-day, whole rows
# newest first; what does not fit is named in the suffix. The budgets are the loader's, which reserves the same room
# (EPHEMERAL_HEADROOM): one number, so the reservation and the selection never differ.
SELECTION_VERSION = "cdf-whole-v2"     # the recorded selection: MEMORY whole, EVOLUTION's kinds

#: how many one-time EVOLUTION entries the prompt names, newest first: the title only
EVOLUTION_ONCE_SHOWN = 12
#: the sections whose ``###`` blocks are entries (the last three: files of older versions);
#: a block under any other heading is prose about the registry
_EVO_SECTIONS = frozenset({"Corrections Captured", "Competence Learned", "Failed Evolutions",
                           "Capabilities Built", "Optimizations Learned"})
_EVO_HEAD = re.compile(r"^### +(?:([A-Z]\d+)\b)?[ \t|—–:-]*(\d{4}-\d{2}-\d{2})?[ \t|·—–:-]*([^\n]*)")
_EVO_HOLDS = re.compile(r"[ \t]*\*\*(?:Also )?[Hh]olds:\*\*[ \t]*[CK]\d+(?:[ \t]*,[ \t]*[CK]\d+)*\.?")
#: a bare entry number in a rule's text ("(C068, C091; ...)"): it changes no decision, and the
#: entry it names is found by its words. The entry's own heading keeps its number.
_EVO_REF = re.compile(r" ?\((?:[CK]\d+(?:, ?[CK]\d+)*)\)|(?<=\()[CK]\d+(?:, ?[CK]\d+)*; ?")
_EVO_REPEAT = re.compile(r"^- [CK]\d+ \([^)\n]*\): [^\n]*?<!--\s*cand:\S+?\s*-->[ \t]*(?:\n|$)", re.MULTILINE)
#: an entry's line from its title's opening mark on; ``_bold_end`` says where the title ends
_EVO_TITLE = re.compile(r"^- \*\*[^*\n]+\*\*:\s*\*\*([^\n]+)", re.MULTILINE)
_CODE_SPAN = re.compile(r"`[^`]*`")
_LEADS_IN = frozenset("([{<\"'=,:;/-—–（「『《“‘，：；、")


@dataclass(frozen=True)
class Selection:
    text: str
    omitted: int
    anchors: tuple[str, ...] = ()
    #: how many of the units are in ``text`` (0 where nobody asks); of ``rules``, how many of
    #: the other entries are named by title
    shown: int = 0
    #: which form of the file ``text`` is: ``whole``, ``rules`` (``evolution_prompt``) or
    #: ``summaries`` (``select_timeline``)
    load: str = "whole"


def _admit(units: list[str], budget: int, estimate: Callable[[str], int]) -> Selection:
    kept: list[str] = []
    used = 0
    omitted = 0
    for unit in units:
        cost = estimate(unit)
        if used + cost <= budget:
            kept.append(unit)
            used += cost
        else:
            omitted += 1
    return Selection("\n".join(kept), omitted, shown=len(kept))


#: the days of rows injected: the most recent days that have rows, within the last 7
#: (design 2026-10-31-continue-lookback-todo D1: recall of rows by age is 83% useful
#: within 2 days, 42% at 3-7; older rows are reached by recall)
DAILY_ACTIVITY_DAYS = 2
_LOOKBACK_DAYS = 7


def _recent_days(today: date) -> list[date]:
    return [today - timedelta(days=offset) for offset in range(_LOOKBACK_DAYS)]


def _legacy_records(path: Path) -> list[dict]:
    """Convert existing markdown session blocks to row data without slicing prose."""
    if not path.is_file():
        return []
    _, body = parse_frontmatter(path.read_text(encoding="utf-8"))
    headers = list(re.finditer(r"^##\s+(\d{2}:\d{2})\s+\|\s+([^|]+)\|\s+(.+)$", body, re.MULTILINE))
    records: list[dict] = []
    for index, match in enumerate(headers):
        end = headers[index + 1].start() if index + 1 < len(headers) else len(body)
        block = body[match.end():end]
        summary_match = re.search(r"^Summary:\s*(.+)$", block, re.MULTILINE)
        sentence = summary_match.group(1).strip() if summary_match else ""
        records.append({
            "session_id": match.group(2).strip(), "timestamp": match.group(1),
            "title": match.group(3).strip(), "summary_sentence": sentence,
        })
    return records


def _upgrade_record(record: dict) -> dict:
    """An old sidecar row with the fields a row needs. Its sentence is its
    deliverables when it has no summary; never its topics (the user's words)."""
    upgraded = dict(record)
    if not upgraded.get("summary_sentence"):
        delivered = [item for item in upgraded.get("deliverables", []) if isinstance(item, str)]
        upgraded["summary_sentence"] = "; ".join(delivered)
    return upgraded


def _row(day: date, record: dict) -> str:
    """One session row: date, time, title, what was done and where it stopped. No
    follow-up list (design 2026-10-31-continue-lookback-todo)."""
    title = str(record.get("title") or "Untitled").strip()
    sentence = str(record.get("summary_sentence") or "").strip()
    head = f"- {day.isoformat()} {record.get('timestamp', '')} {title}".rstrip()
    return head + (f": {sentence}" if sentence else "")


def select_daily_activity(
    workspace: Path,
    *,
    today: date,
    estimate: Callable[[str], int],
    budget: int = DAILY_ACTIVITY_BUDGET,
) -> Selection:
    """The session rows of the DAILY_ACTIVITY_DAYS most recent days that have rows,
    within the last 7, as whole units: days newest first, rows newest first within a
    day. What does not fit is named in the suffix."""
    directory = Path(workspace) / "Knowledge" / "DailyActivity"
    records_by_day: dict[date, list[dict]] = {}
    for day in _recent_days(today):
        records = read_jsonl_sidecar(directory / f"{day.isoformat()}.jsonl")
        raw_records = records or _legacy_records(directory / f"{day.isoformat()}.md")
        if raw_records:
            records_by_day[day] = [_upgrade_record(record) for record in raw_records]
        if len(records_by_day) == DAILY_ACTIVITY_DAYS:
            break
    units = [
        _row(day, record)
        for day in records_by_day
        for record in sorted(records_by_day[day], key=lambda r: str(r.get("timestamp") or ""),
                             reverse=True)
    ]
    selected = _admit(units, budget, estimate)
    if selected.omitted:
        suffix = (f"({selected.omitted} more sessions not shown; "
                  "they are in Knowledge/DailyActivity/)")
        return Selection(
            selected.text + ("\n" if selected.text else "") + suffix,
            selected.omitted,
            shown=selected.shown,
        )
    return selected


_HTML_COMMENT_RE = re.compile(r"<!--.*?-->", re.DOTALL)


def _shown(text: str) -> str:
    """*text* as the prompt shows it: metadata comments and the blank lines they
    leave removed. A unit from an external source is fenced before this by the caller
    (``untrusted_fence``, read from the store, not from these comments)."""
    cleaned = _HTML_COMMENT_RE.sub("", text)
    return "\n".join(line for line in cleaned.splitlines() if line.strip()).strip()


def _utc_datetime(value: datetime | date | None) -> datetime:
    if value is None:
        return datetime.now(timezone.utc)
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    return datetime.combine(value, datetime.min.time(), tzinfo=timezone.utc)


def _prompt_form(text: str) -> str:
    """Return the bytes the loader would expose after removing private metadata. The
    caller fences the external units first (``untrusted_fence.fence``)."""
    cleaned = _HTML_COMMENT_RE.sub("", text).strip()
    lines = cleaned.split("\n", 1)
    if lines and lines[0].strip().startswith("# ") and not lines[0].strip().startswith("## "):
        cleaned = lines[1].strip() if len(lines) > 1 else ""
    return cleaned


def _bold_end(rest: str) -> int | None:
    """Where the bold that opened just before *rest* ends, or None when it never does. A
    title can hold bold of its own (``Use **kwargs only** when``): each mark that opens one
    is closed first. Two stars that open nothing (``**kwargs``) leave that count short, and
    the first mark that can close ends the title."""
    plain = _CODE_SPAN.sub(lambda m: "x" * len(m.group(0)), rest)
    depth, first = 1, None
    for mark in re.finditer(r"\*\*", plain):
        before, after = plain[:mark.start()][-1:], plain[mark.end():][:1]
        can_close = bool(before.strip()) and before not in _LEADS_IN
        if can_close and first is None:
            first = mark.start()
        # between two characters (Chinese has no spaces there) it opens in the title itself,
        # whose own end the writer always follows with a space, and closes what is open in it
        if after.strip() and (not can_close or (depth == 1 and after.isalnum())):
            depth += 1
        elif can_close:
            depth -= 1
            if not depth:
                return mark.start()
    return first


def evolution_bold_title(text: str) -> str | None:
    """The bold title the writer gives an EVOLUTION entry, whole; None when *text* has none."""
    line = _EVO_TITLE.search(text)
    end = _bold_end(line.group(1)) if line else None
    return line.group(1)[:end].strip() if line and end is not None else None


def evolution_title(text: str) -> str:
    """The title of the EVOLUTION entry *text*: the writer's bold title, else what its
    heading says, else its first line of text (an entry written by hand or by an older
    version). "" when *text* is no entry (a repeat's own line)."""
    head = _EVO_HEAD.match(text)
    if head is None:
        return ""
    title = evolution_bold_title(text)
    if title is not None:
        return title
    if head.group(3).strip():
        return head.group(3).strip()
    body = (_HTML_COMMENT_RE.sub("", line).strip() for line in text.splitlines()[1:])
    return next((line.removeprefix("- ") for line in body if line), "(no title)")


def evolution_prompt(raw: str) -> tuple[str, tuple[str, ...]]:
    """(what the prompt carries of the EVOLUTION.md text *raw*, the anchors of the entries
    it carries whole).

    The file is the record of every correction; the prompt needs what to do differently.
    So a kind of mistake (an entry with a ``**Holds:**`` list, made more than once) gives
    its rule, without the list and without the one line each repeat added: another repeat
    adds nothing to the prompt. An entry seen once gives its title, for the newest
    ``EVOLUTION_ONCE_SHOWN``; it gives its rule when it happens again (the writer's fold
    makes it a kind). The rest is counted, with the command that reads it. An external
    unit is fenced by the store's record, as everywhere (``untrusted_fence``)."""
    return _evolution_form(raw)[:2]


def _evolution_form(raw: str) -> tuple[str, tuple[str, ...], str, int]:
    """``evolution_prompt``, which form it is (``rules``, or ``whole`` while the file has no
    entry) and how many entries it names by title."""
    from core.ingestion.units import parse_text
    from core.ingestion.untrusted_fence import fence_many
    kinds, once = [], []
    for unit in parse_text(raw, "EVOLUTION.md", rel=".context/EVOLUTION.md"):
        if unit.section not in _EVO_SECTIONS:
            continue
        head = _EVO_HEAD.match(unit.text)
        if _EVO_HOLDS.search(unit.text):
            rule = _EVO_REF.sub("", _EVO_HOLDS.sub("", _EVO_REPEAT.sub("", unit.text)))
            kinds.append((unit.anchor, re.sub(r"\n{2,}", "\n", rule)))
        else:
            once.append((head.group(2) or "", len(once), head.group(1) or "", evolution_title(unit.text),
                         "\n".join(re.findall(r"<!--\s*cand:\S+.*?-->", unit.text))))
    if not kinds and not once:
        return fence_many([(raw, "EVOLUTION.md")])[0], (), "whole", 0      # no entry yet: the file as it is
    parts: list[str] = []
    if kinds:
        parts.append("### Mistakes made more than once: the rule for each kind\n\n" + "\n\n".join(
            text.strip() for text in fence_many([(t, "EVOLUTION.md") for _a, t in kinds])))
    newest = sorted(once, reverse=True)[:EVOLUTION_ONCE_SHOWN]
    if newest:
        # every marker of the block goes to the fence: one external unit in it fences it
        titles = [(number, title, marks) for _day, _i, number, title, marks in newest]
        # fenced as the block they come from (the fence parser knows an EVOLUTION block, not
        # a list line); what no fence replaced is shown as a list line
        blocks = [f"### {number}\n{title}\n{mark}".rstrip() for number, title, mark in titles]
        shown = [fenced if fenced != block else f"- {number}: {title}" if number else f"- {title}"
                 for (number, title, _m), block, fenced
                 in zip(titles, blocks, fence_many([(block, "EVOLUTION.md") for block in blocks]))]
        parts.append("### Seen once, newest first (titles)\n\n" + "\n".join(shown))
    older = len(once) - len(newest)
    parts.append(f"({f'{older} older entries, the' if older else 'The'} text of the ones above and every repeat are in "
                 ".context/EVOLUTION.md and its archives: `\"$SWARM_BACKEND_BIN\" cognition find "
                 "--in evolution --query \"<words>\"`)")
    return "\n\n".join(parts), tuple(anchor for anchor, _t in kinds), "rules", len(newest)


def select_context_file(
    path: Path,
    *,
    now: datetime | date | None = None,
    conn: Any = None,
) -> Selection:
    """MEMORY.md / EVOLUTION.md as the prompt carries them. MEMORY: the whole file, every
    unit (design 2026-10-30-cdf-agent-decides D11: value first; what is in a main file is
    the valid set, kept lean by the agent's same / adds / overrides declarations, so
    nothing is chosen by a score or cut to a budget). EVOLUTION: ``evolution_prompt``, the
    rule of each kind of mistake, so that a repeat adds nothing. The private metadata comments are
    removed, after each unit CDF's store records as external is put in an UNTRUSTED
    fence (``core.ingestion.untrusted_fence``: the store decides, never the comment).
    Which units were carried is recorded once per file version (recall's "outside the
    prompt" leg reads it)."""
    path = Path(path)
    if path.name not in {"MEMORY.md", "EVOLUTION.md"} or not path.is_file():
        return Selection("", 0)
    raw = path.read_bytes()
    carried: tuple[str, ...] | None = None
    load, titles = "whole", 0
    if path.name == "EVOLUTION.md":
        body, carried, load, titles = _evolution_form(raw.decode("utf-8"))
        text = _prompt_form(body)
    else:
        from core.ingestion.untrusted_fence import fence
        text = _prompt_form(fence(raw.decode("utf-8"), path.name))
    file_hash = hashlib.sha256(raw).hexdigest()
    file_path = str(path.resolve(strict=False))
    from core.ingestion import standing
    owned = conn is None
    if owned:
        conn = standing.connect(write=True)
    try:
        cached = standing.latest_selection(conn, file_path) if conn is not None else None
        if cached is not None and cached.file_hash == file_hash and cached.version == SELECTION_VERSION:
            return Selection(text, 0, cached.anchors, shown=titles, load=load)
        if carried is None:
            from core.ingestion.units import parse_units
            anchors = tuple(unit.anchor for unit in parse_units(path, root=path.parent.parent))
        else:
            anchors = carried
        if conn is not None:
            standing.record_selection(conn, file_path=file_path, file_hash=file_hash, anchors=anchors,
                                      version=SELECTION_VERSION,
                                      computed_at=_utc_datetime(now).isoformat())
        return Selection(text, 0, anchors, shown=titles, load=load)
    finally:
        if owned and conn is not None:
            conn.close()


def recorded_selection(path: Path) -> tuple[str, ...] | None:
    """Return the latest anchors for the current file hash, without creating a DB."""
    from core.ingestion import standing
    path = Path(path)
    if not path.is_file():
        return None
    conn = standing.connect()
    if conn is None:
        return None
    try:
        row = standing.latest_selection(conn, str(path.resolve(strict=False)))
        if row is None or row.file_hash != hashlib.sha256(path.read_bytes()).hexdigest():
            return None
        return row.anchors
    except OSError:
        return None
    finally:
        conn.close()


def _previous_month_key(month: str) -> str:
    first = date.fromisoformat(month + "-01")
    return (first - timedelta(days=1)).strftime("%Y-%m")


def _is_month_summary(text: str) -> bool:
    return "month_summary" in text or "month_supplement" in text


def select_timeline(
    timeline: Path,
    *,
    today: date,
    estimate: Callable[[str], int],
    budget: int = TIMELINE_BUDGET,
) -> Selection:
    """The month summaries of the current and previous month, never partial units.

    Events are not injected (design 2026-10-31-continue-lookback-todo D3: Timeline is
    for looking back, DailyActivity for continuing work): they are read from the file
    when the work looks back, and one line says how many there are and where. The
    current month has no summary until it ends, so until then none of it is shown."""
    timeline = Path(timeline)
    if not timeline.is_file():
        return Selection("", 0)
    from core.ingestion.units import parse_units

    units = [unit for unit in parse_units(timeline, root=timeline.parent.parent)
             if unit.section != "Not injected"]
    current = today.strftime("%Y-%m")
    previous = _previous_month_key(current)
    summaries = [
        unit for month in (current, previous) for unit in units
        if unit.section == month and _is_month_summary(unit.text)
    ]
    events = sum(1 for unit in units if not _is_month_summary(unit.text))
    # counted on what the prompt shows: the loader strips the metadata comments, after
    # the units the store records as external are fenced (one store query for all)
    from core.ingestion.untrusted_fence import fence_many
    ordered = [_shown(text) for text in fence_many([(unit.text, timeline.name)
                                                    for unit in summaries])]
    selected = _admit([text for text in ordered if text], budget, estimate)
    notes = []
    if selected.omitted:
        notes.append(f"({selected.omitted} more month summaries not shown)")
    if events:
        notes.append(f"({events} events are in .context/TIMELINE.md; read them when looking back)")
    if notes:
        return Selection(
            "\n".join(part for part in (selected.text, *notes) if part),
            selected.omitted, load="summaries",
        )
    return replace(selected, load="summaries")
