"""Pipeline REFLECT five-part knowledge-report contract for CDF v2.

- ``prepare_lenient`` keeps every valid contracts_v2 unit of the five named sections
  and drops each one that is not valid (wrong shape or section, evidence outside the
  run), saying why: one bad entry never costs the rest of the report (design
  2026-11-01-pipeline-delivery-friction E1). A missing section is empty; an unknown key
  is dropped. ``open_work`` keeps at most ``OPEN_WORK_TOP`` todo units, the work the run
  leaves for later (design 2026-11-30-cdf-gaps-out-of-ddd §2.2); each one past it is
  named in ``dropped``. A report written before that design still sends a ``gaps``
  section and ``closes`` on its events: the section is dropped and the field taken off
  the event, each named, the rest kept. Only a report that is not the five-part form at
  all (the old lesson list) is refused.
- ``prepare`` is the strict form: the same validation, and any dropped entry raises
  (the RF re-check of a report already prepared).
- ``ReflectError`` reports malformed, cross-section, or foreign-evidence content.

Old lesson-list artifacts are intentionally incompatible.
"""
from __future__ import annotations

from typing import Any, Mapping

from core.ingestion import contracts_v2

SCHEMA = 2
SECTIONS = ("delivered", "decisions", "corrections", "practices", "open_work")
#: the todos one run's report may leave (s_radar-todo: at most two per session)
OPEN_WORK_TOP = 2
#: the section a report written before 2026-11-30-cdf-gaps-out-of-ddd sends
_LEGACY_SECTION = "gaps"
_LEGACY_REASON = ("the gaps section is no longer part of the report: work this run leaves "
                  "for later is a todo in open_work, a lasting weak point a pitfall in "
                  "corrections")
_CLOSES_REASON = "closes is no longer a field of an event: dropped, the event kept"


class ReflectError(ValueError):
    """The five-part report is malformed or cites evidence outside this run."""


def _section_accepts(section: str, unit: contracts_v2.SourceUnit) -> bool:
    if section == "delivered":
        return unit.kind in {"event", "cognition"}
    if section == "decisions":
        return unit.kind == "cognition" and unit.type == "decision"
    if section == "corrections":
        return unit.kind == "cognition" and unit.type in {"correction", "pitfall"}
    if section == "practices":
        return unit.kind == "cognition" and unit.type in {"guideline", "process"}
    return unit.kind == "todo"


def _unit(section: str, raw: Any, *, allowed_anchors: set[str]) -> dict[str, Any]:
    """One validated unit of *section*, or ReflectError naming why it is not one."""
    try:
        unit = contracts_v2.SOURCE_UNIT.validate_python(raw)
    except Exception as exc:
        raise ReflectError(f"not a contracts_v2 unit: {exc}") from exc
    if not _section_accepts(section, unit):
        raise ReflectError("wrong unit kind or cognition type for this section")
    if getattr(unit, "kind", "") == "event" and contracts_v2.commit_shaped(unit.title):
        # refused here, where the run's author sees it and can retitle it, rather than
        # by CDF later, where the event would be lost silently
        raise ReflectError("an event title states what changed, not a commit subject "
                           "(fix(x): ...): retitle it")
    unknown = set(unit.evidence) - allowed_anchors
    if unknown:
        raise ReflectError(f"cites evidence outside this run: {sorted(unknown)}")
    return unit.model_dump(mode="json", exclude_none=True)


#: put in front of a dropped entry's reason when its evidence was refused
_EVIDENCE_HINT = ("evidence must be anchors of this run, listed by `pipeline-v1 events` "
                  "under `anchors`:")


def nothing_kept_warning(document: Mapping[str, Any], dropped: list[Any]) -> str | None:
    """A warning when entries were sent but none was kept (nothing of the report reaches
    CDF), else None. Only a warning: REFLECT never fails the step (design
    2026-11-01-pipeline-delivery-friction E1). A field taken off a kept entry
    (``field``) is no dropped entry."""
    kept = sum(len(rows) for rows in (document.get("sections") or {}).values())
    sent = sum(1 for d in dropped if isinstance(d, Mapping) and d.get("index") is not None
               and not d.get("field"))
    if kept or not sent:
        return None
    return (f"nothing of this report was kept: all {sent} entr{'y' if sent == 1 else 'ies'} "
            "were dropped (see dropped), so no lesson, decision or todo reaches CDF. Fix "
            "them and run reflect-prepare again with the whole report.")


def prepare_lenient(report: Mapping[str, Any], *, allowed_anchors: set[str]) -> dict[str, Any]:
    """``{"schema", "sections", "dropped"}``: every valid unit kept, each invalid one in
    ``dropped`` as ``{"section", "index", "reason"}`` (index None for a whole section or
    an unknown key; ``field`` for a field taken off a kept entry). Raises ReflectError
    only for a report that is not a mapping or has none of the five sections (the old
    lesson-list artifact)."""
    if not isinstance(report, Mapping) or not set(report) & (set(SECTIONS) | {_LEGACY_SECTION}):
        raise ReflectError(f"reflect report must contain the sections: {', '.join(SECTIONS)}"
                           " (each a list, any of them empty)")
    dropped: list[dict[str, Any]] = [
        {"section": str(key), "index": None,
         "reason": _LEGACY_REASON if key == _LEGACY_SECTION else "not a section of the report"}
        for key in report if key not in SECTIONS]
    sections: dict[str, list[dict[str, Any]]] = {}
    for section in SECTIONS:
        raw_rows = report.get(section, [])
        if not isinstance(raw_rows, list):
            dropped.append({"section": section, "index": None, "reason": "must be a list"})
            sections[section] = []
            continue
        rows = []
        for index, raw in enumerate(raw_rows):
            if isinstance(raw, Mapping) and "closes" in raw:
                raw = {k: v for k, v in raw.items() if k != "closes"}
                dropped.append({"section": section, "index": index, "field": "closes",
                                "reason": _CLOSES_REASON})
            try:
                unit = _unit(section, raw, allowed_anchors=allowed_anchors)
            except ReflectError as exc:
                reason = str(exc)
                if "evidence" in reason:
                    # say where the citable anchors are: the reason alone names only the
                    # pattern or the ids it refused
                    reason = f"{_EVIDENCE_HINT} {reason}"
                dropped.append({"section": section, "index": index, "reason": reason[:500]})
                continue
            if section == "open_work" and len(rows) >= OPEN_WORK_TOP:
                dropped.append({"section": section, "index": index, "reason": (
                    f"open_work keeps at most {OPEN_WORK_TOP} todos per run: keep the ones "
                    "that matter most")})
                continue
            rows.append(unit)
        sections[section] = rows
    return {"schema": SCHEMA, "sections": sections, "dropped": dropped}


def prepare(report: Mapping[str, Any], *, allowed_anchors: set[str]) -> dict[str, Any]:
    """Validate and normalize one complete five-part report; any entry that
    ``prepare_lenient`` would drop raises instead."""
    if not isinstance(report, Mapping) or set(report) != set(SECTIONS):
        raise ReflectError(f"reflect report must contain exactly: {', '.join(SECTIONS)}")
    document = prepare_lenient(report, allowed_anchors=allowed_anchors)
    if document["dropped"]:
        first = document["dropped"][0]
        where = first["section"] + (f"[{first['index']}]" if first["index"] is not None else "")
        raise ReflectError(f"{where} {first['reason']}")
    return {"schema": document["schema"], "sections": document["sections"]}
