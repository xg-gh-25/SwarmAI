"""Pipeline v1 JSON document contracts and generated Markdown projections.

Public symbols:
- ``DocumentStore`` — validate/write REQUIREMENTS and DESIGN_SPEC JSON then render .md.
- ``render_requirements`` / ``render_design`` — deterministic human-readable projections.
- ``complete_stage`` — evaluate the exact stage-check roster and append typed events.
- ``record_decision`` — DC-1 guarded transition input persisted as a decision event.
"""
from __future__ import annotations

import json
import os
import re
import uuid
from pathlib import Path, PurePosixPath
from typing import Callable, Any, Mapping

from core.run_protocol import checks, decision, lifecycle, schemas
from core.run_protocol.store import AuditStore


class DocumentError(ValueError):
    """A pipeline document or stage completion is invalid. ``issues`` maps each
    refusing check id to its message (empty for errors that are not a check)."""

    def __init__(self, message: str, issues: Mapping[str, str] | None = None):
        super().__init__(message)
        self.issues = dict(issues or {})


def _refuse(issues, blocking) -> None:
    """Raise for the issues whose check may stop the write (``stage`` effect);
    other checks are only recorded, so their issues let the document through."""
    stopping = [row for row in issues if blocking is None or row.check_id in blocking]
    if stopping:
        by_check: dict[str, str] = {}
        for row in stopping:
            by_check.setdefault(row.check_id, f"{row.path}: {row.message}")
        raise DocumentError("; ".join(f"{row.check_id} {row.path}: {row.message}"
                                      for row in stopping), by_check)


_EARS_LEAD = {"event": "When", "state": "While", "unwanted": "If", "optional": "Where"}


def _ears(row: Mapping[str, Any]) -> str:
    """One acceptance criterion as a person reads it: its EARS pattern as the lead word
    (When / While / If / Where, or Always for a ubiquitous one), the condition, an arrow,
    the response. The response is shown as written: agents write it as a sentence of
    its own, so it is never glued onto "THE SYSTEM SHALL"."""
    lead = _EARS_LEAD.get(row.get("pattern"))
    response = one_line(row.get("response"))
    head = (f"**{lead}** {one_line(row.get('condition'))} → " if lead else "**Always** → ")
    tags = [name for name in ("negative", "universal") if row.get(name) is True]
    return head + response + "".join(f" *({tag})*" for tag in tags)


def _acceptance_lines(row: Mapping[str, Any]) -> list[str]:
    lines = [f"- **{one_line(row.get('id'))}** — {_ears(row)}"]
    if isinstance(row.get("text"), str) and row["text"].strip():
        lines.append(f"  - Wording: {one_line(row['text'])}")
    return lines


def one_line(value: Any) -> str:
    """Model-written text on one line, whitespace collapsed and never cut: it cannot open a
    heading or a list item of its own in a rendered document (its size is bounded by the
    schema when it is submitted)."""
    return " ".join(str(value or "").split())


def cell(value: Any) -> str:
    """*value* as one Markdown table cell: one line, and a ``|`` cannot end the cell (a
    backslash is escaped first, so ``\\|`` cannot turn the escape into a literal)."""
    return one_line(value).replace("\\", "\\\\").replace("|", "\\|")


_BLOCK_START = re.compile(r"(#{1,6}(?=\s|$)|[>+=\-]|`{3}|~{3})")
_ORDERED_START = re.compile(r"(\d+)([.)])")


def paragraph(value: Any) -> str:
    """*value* as a paragraph of its own: one line, and its first characters cannot open
    a heading, list, quote, rule or fence (a leading block marker is escaped)."""
    return lead_safe(one_line(value))


def lead_safe(text: str) -> str:
    """*text* (already on one line) with a leading Markdown block marker escaped."""
    ordered = _ORDERED_START.match(text)
    if ordered:
        return f"{ordered.group(1)}\\{text[len(ordered.group(1)):]}"
    return f"\\{text}" if _BLOCK_START.match(text) else text


def seq(value: Any) -> list[Any]:
    """A list field as a list: a lone value (a document that skipped validation) is one
    item, never read one character at a time; nothing is no items."""
    if value is None or value == "":
        return []
    return list(value) if isinstance(value, (list, tuple)) else [value]


def code(value: Any) -> str:
    """*value* (a path, a symbol, a test ref) as inline code on one line; the fence is
    longer than any backtick run inside, so the text cannot close it early."""
    text = one_line(value)
    if not text:
        return ""
    run = max((len(m) for m in re.findall(r"`+", text)), default=0)
    fence = "`" * (run + 1)
    pad = " " if text.startswith("`") or text.endswith("`") else ""
    return f"{fence}{pad}{text}{pad}{fence}"


def fenced(info: str, body: str) -> list[str]:
    """A fenced block whose fence no line of *body* can close."""
    run = max((len(m) for m in re.findall(r"`{3,}", body)), default=0)
    fence = "`" * max(3, run + 1)
    return [f"{fence}{info}", body.rstrip("\n"), fence]


def _ids(values: Any) -> str:
    return ", ".join(one_line(v) for v in seq(values))


def _natural(value: str) -> list[tuple[int, Any]]:
    """R1.2 before R1.10."""
    return [(0, int(part)) if part.isdigit() else (1, part)
            for part in re.split(r"(\d+)", value) if part]


def _summary(*counts: tuple[int, str]) -> str:
    return " · ".join(f"{n} {label}" for n, label in counts if n)


def _knowledge_lines(document: Mapping[str, Any]) -> list[str]:
    refs = [str(ref) for ref in seq(document.get("knowledge_refs"))]
    searched = [row for row in seq(document.get("knowledge_checked"))
                if isinstance(row, Mapping)]
    if not refs and not searched:
        return []
    lines = ["## Knowledge used", ""]
    if refs:
        lines.append(f"- Relied on: {', '.join(refs)}")
    for row in searched:
        found = _ids(row.get("result_ids")) or "nothing"
        lines.append(f"- Searched “{one_line(row.get('query'))}” → {found}")
    return lines + [""]


def render_requirements(document: Mapping[str, Any]) -> str:
    requirements = [row for row in document.get("requirements") or []
                    if isinstance(row, Mapping)]
    criteria = sum(len(row.get("acceptance") or []) for row in requirements)
    lines = ["# Requirements", "",
             _summary((len(requirements), "requirements"), (criteria, "acceptance criteria")),
             ""]
    understanding = document.get("understanding")
    if isinstance(understanding, Mapping):
        lines += ["## Understanding", "", paragraph(understanding.get("claim")), ""]
        extra = [f"- **Reading:** {one_line(text)}"
                 for text in seq(understanding.get("readings"))]
        extra += [f"- **Evidence:** {code(text)}"
                  for text in seq(understanding.get("evidence"))]
        cause = understanding.get("root_cause")
        if isinstance(cause, Mapping) and cause:
            extra.append("- **Root cause:** " + "; ".join(
                f"{one_line(key)}: {one_line(value)}" for key, value in sorted(cause.items())))
        if extra:
            lines += extra + [""]
    for requirement in requirements:
        lines += [f"## {one_line(requirement.get('id'))}", ""]
        if requirement.get("story"):
            lines += [f"> {paragraph(requirement['story'])}", ""]
        for row in requirement.get("acceptance") or []:
            lines += _acceptance_lines(row)
        lines.append("")
    split = document.get("split")
    if isinstance(split, Mapping):
        lines += ["## Split", "", f"**{split.get('decision')}** — {split.get('reason') or ''}", ""]
        lines += [f"- Part {i}: {', '.join(str(ref) for ref in part)}"
                  for i, part in enumerate(split.get("parts") or (), 1) if isinstance(part, list)]
        lines.append("")
    bugfix = document.get("bugfix")
    if isinstance(bugfix, Mapping):
        lines += ["## Bugfix contract", ""]
        for key, title in (("current", "Today (the defect)"), ("expected", "After the fix"),
                           ("unchanged", "Must stay the same")):
            lines += [f"### {title}", ""]
            for row in bugfix.get(key, []):
                lines += _acceptance_lines(row)
            lines.append("")
    if document.get("analysis"):
        lines += ["## Analysis", ""] + [
            f"- **{one_line(row['kind'])}** ({', '.join(row['refs'])}) — "
            f"{one_line(row['note'])} → *{one_line(row['resolution'])}*"
            for row in document["analysis"]] + [""]
    if document.get("clarifications"):
        lines += ["## Clarifications", ""] + [
            f"- **{row['qid']}** {row['question']} — {row['answer']} ({row['answered_by']})"
            for row in document["clarifications"]] + [""]
    lines += _knowledge_lines(document)
    return "\n".join(lines).rstrip() + "\n"


def _mermaid_label(value: Any) -> str:
    """Text inside a quoted mermaid label: the characters that end or reshape a label
    become mermaid's numeric entity codes (``#`` first, so no code is coded twice)."""
    text = one_line(value)
    for char, entity in (("#", "#35;"), ('"', "#34;"), ("<", "#60;"), (">", "#62;"),
                         ("`", "#96;")):
        text = text.replace(char, entity)
    return text


def _task_graph(tasks: list[Mapping[str, Any]]) -> list[str]:
    """The tasks' ``depends_on`` order as a mermaid flowchart, drawn from the document
    alone; nothing when no task waits for another."""
    node = {str(row["id"]): f"t{i}" for i, row in enumerate(tasks)}
    edges = [(node[str(dep)], node[str(row["id"])])
             for row in tasks for dep in seq(row.get("depends_on")) if str(dep) in node]
    if not edges:
        return []
    body = ["flowchart LR"]
    for row in tasks:
        name = PurePosixPath(str(row.get("file") or "")).name
        symbol = one_line(row.get("symbol"))
        label = " · ".join(part for part in (one_line(row["id"]), name,
                                              symbol if len(symbol) <= 40 else "") if part)
        body.append(f'  {node[str(row["id"])]}["{_mermaid_label(label)}"]')
    body += [f"  {a} --> {b}" for a, b in edges]
    return fenced("mermaid", "\n".join(body))


def _flow_lines(flow: Any) -> list[str]:
    """``design.flow`` (``step -> step; condition -> outcome``, one path per line) as
    numbered steps; a step whose condition names a failure (the DS-6 rule) gets ⚠.
    Several paths are labelled, so each list numbers from 1."""
    paths = [[step.strip() for step in line.split(";") if step.strip()]
             for line in str(flow or "").splitlines()]
    paths = [steps for steps in paths if steps]
    lines: list[str] = []
    for number, steps in enumerate(paths, 1):
        if len(paths) > 1:
            lines += [f"**Path {number}**", ""]
        for i, step in enumerate(steps, 1):
            condition = step.split("->", 1)[0]
            failure = "->" in step and schemas._FAILURE_WORD.search(condition)
            lines.append(f"{i}. {'⚠ ' if failure else ''}"
                         f"{one_line(step).replace('->', '→')}")
        lines.append("")
    return lines


def _trace_lines(tasks: list[Mapping[str, Any]], exits: list[Mapping[str, Any]],
                 properties: list[Mapping[str, Any]],
                 failures: list[Mapping[str, Any]]) -> list[str]:
    """Each requirement id the design names, with the tasks that change it, the exit
    criteria that cover it and the properties that validate it. An exit also covers the
    design's own properties and failure modes; those are shown with their tests in
    their own sections, so they are not rows here."""
    own = {str(row.get("id")) for row in (*properties, *failures)}
    by: dict[str, dict[str, list[str]]] = {}
    for column, rows, key in (("tasks", tasks, "requirements"), ("exits", exits, "covers"),
                              ("properties", properties, "validates")):
        for row in rows:
            for ref in seq(row.get(key)):
                if str(ref) in own:
                    continue
                by.setdefault(str(ref), {}).setdefault(column, []).append(str(row.get("id")))
    if not by:
        return []
    lines = ["## Traceability", "",
             "| Requirement | Tasks | Exit criteria | Properties |", "|---|---|---|---|"]
    for ref in sorted(by, key=_natural):
        row = by[ref]
        mark = "" if row.get("exits") else " ⚠ no exit"
        lines.append(f"| {cell(ref)}{mark} | {cell(', '.join(row.get('tasks', []))) or '—'} | "
                     f"{cell(', '.join(row.get('exits', []))) or '—'} | "
                     f"{cell(', '.join(row.get('properties', []))) or '—'} |")
    return lines + [""]


def _rows(document: Mapping[str, Any], key: str) -> list[Mapping[str, Any]]:
    return [row for row in document.get(key) or [] if isinstance(row, Mapping)]


def render_design(document: Mapping[str, Any]) -> str:
    tasks, exits = _rows(document, "tasks"), _rows(document, "exit_criteria")
    properties, failures = _rows(document, "properties"), _rows(document, "failure_modes")
    lines = ["# Design Spec", "",
             _summary((len(tasks), "tasks"), (len(exits), "exit criteria"),
                      (len(properties), "properties"), (len(failures), "failure modes")), ""]
    chosen = document.get("chosen")
    if chosen:
        picked = schemas.chosen_alternative(document)
        named = next((row for row in document.get("alternatives") or []
                      if isinstance(row, Mapping) and picked and row.get("id") == picked
                      and row.get("what")), None)
        text = f"**{picked}** — {one_line(named['what'])}" if named else paragraph(chosen)
        lines += ["## Chosen approach", "", text, ""]
    diagrams = _rows(document, "diagrams")
    graph = _task_graph([row for row in tasks if row.get("id")])
    if diagrams or graph:
        lines += ["## Diagrams", ""]
        for row in diagrams:
            lines += [f"### {one_line(row.get('title'))}", "",
                      *fenced("mermaid", str(row.get("mermaid") or "")), ""]
        if graph:
            lines += ["### Task order", "", *graph, ""]
    design = document.get("design")
    if isinstance(design, Mapping):
        lines += ["## Design", "", "### How a person meets it", "",
                  paragraph(design.get("user_workflow")), "",
                  "### Architecture", "", paragraph(design.get("architecture")), "",
                  "### Flow", "", *_flow_lines(design.get("flow"))]
        states = [row for row in design.get("states") or [] if isinstance(row, Mapping)]
        if states:
            lines += ["### State it keeps", ""]
            lines += [f"- **{one_line(row.get('name'))}** — created by: "
                      f"{one_line(row.get('created_by'))}; removed by: "
                      f"{one_line(row.get('removed_by'))}" for row in states]
            lines.append("")
    decided = [row for row in document.get("decisions") or [] if isinstance(row, Mapping)]
    if decided:
        lines += ["## Decisions", ""]
        lines += [f"- **{one_line(row.get('id'))}** {one_line(row.get('question'))} → "
                  f"{one_line(row.get('choice')).rstrip(' .')}. Why: {one_line(row.get('reason'))}"
                  for row in decided]
        lines.append("")
    rejected = schemas.not_taken(document)
    if rejected:
        lines += ["## Considered and not taken", ""]
        for row in rejected:
            head = f"**{row['id']}** — " if row["id"] else ""
            why = one_line(row["why_not"]) if row["why_not"] else "no reason recorded"
            lines.append(f"- {head}{one_line(row['what']).rstrip(' .')}. Not taken: {why}")
        lines.append("")
    if properties:
        lines += ["## Properties", ""]
        for row in properties:
            extra = [f"validates {_ids(row.get('validates'))}" if row.get("validates") else "",
                     f"test {code(row['test'])}" if row.get("test") else "",
                     f"{one_line(row['kind'])}" if row.get("kind") else ""]
            tail = " · ".join(part for part in extra if part)
            lines.append(f"- **{one_line(row.get('id'))}** — {one_line(row.get('statement'))}"
                         + (f" *({tail})*" if tail else ""))
        lines.append("")
    if failures:
        lines += ["## Failure modes", ""]
        for row in failures:
            expected = f" → {one_line(row['expected'])}" if row.get("expected") else ""
            test = f" · test {code(row['test'])}" if row.get("test") else ""
            lines.append(f"- **{one_line(row.get('id'))}** — **If** "
                         f"{one_line(row.get('scenario'))}{expected}{test}")
        lines.append("")
    boundaries = document.get("security_boundaries")
    if isinstance(boundaries, list) and boundaries:
        lines += ["## Security boundaries", ""]
        for row in boundaries:
            text = ("; ".join(f"{one_line(k)}: {one_line(v)}" for k, v in sorted(row.items()))
                    if isinstance(row, Mapping) else one_line(row))
            lines.append(f"- {text}")
        lines.append("")
    if tasks:
        lines += ["## Tasks", ""]
        for row in tasks:
            where = " · ".join(code(row[key]) for key in ("file", "symbol") if row.get(key))
            lines.append(f"- **{one_line(row.get('id'))}** {where} — {one_line(row.get('change'))}")
            notes = [f"covers {_ids(row.get('requirements'))}" if row.get("requirements") else "",
                     f"waits for {_ids(row.get('depends_on'))}" if row.get("depends_on") else "",
                     "creates " + ", ".join(code(p) for p in seq(row["creates_test_files"]))
                     if row.get("creates_test_files") else ""]
            notes = [note for note in notes if note]
            if notes:
                lines.append(f"  - {'; '.join(notes)}")
        lines.append("")
    lines += _trace_lines(tasks, exits, properties, failures)
    if exits:
        lines += ["## Exit criteria", ""]
        for row in exits:
            kind = f" · {one_line(row['kind'])}" if row.get("kind") else ""
            covers = f" — covers {_ids(row.get('covers'))}" if row.get("covers") else ""
            ref = f" · {code(row['ref'])}" if row.get("ref") else ""
            lines.append(f"- **{one_line(row.get('id'))}**{kind}{ref}{covers}")
        lines.append("")
    consumers = document.get("consumers")
    lines += ["## Consumers", ""]
    if isinstance(consumers, list):
        for row in consumers:
            if not isinstance(row, Mapping):
                lines.append(f"- {one_line(row)}")
                continue
            paths = ", ".join(code(p) for p in seq(row.get("paths")))
            readers = ", ".join(code(p) for p in seq(row.get("readers")))
            lines.append(f"- **{one_line(row.get('id'))}** {code(row.get('contract'))}"
                         + (f" — in {paths}" if paths else "")
                         + (f"; read by {readers}" if readers else "")
                         + (f" (found with {code(row['pattern'])})" if row.get("pattern") else ""))
    else:
        lines.append(str(document.get("no_contract_change_reason") or ""))
    lines.append("")
    lines += _knowledge_lines(document)
    return "\n".join(lines).rstrip() + "\n"


def _source_line(name: str, text: str) -> str:
    """The projection's last line (r6 §2.2): the source bytes it was rendered from (the
    very text just written), so a reader can tell a stale Markdown file from a current one."""
    import hashlib
    digest = hashlib.sha256(text.encode("utf-8")).hexdigest()
    return f"\n<!-- rendered from {name} sha256:{digest} -->\n"


class DocumentStore:
    """Write validated JSON sources and generated Markdown into one run directory."""

    def __init__(self, run_dir: str | Path,
                 on_render_failed: "Callable[[str, Exception], None] | None" = None):
        self.run_dir = Path(run_dir)
        # the Markdown is a projection of the validated JSON source (K4, F23): with a
        # recorder, a failed render is recorded and the write still succeeds
        self.on_render_failed = on_render_failed

    def _render(self, document: str, path: Path, render: "Callable[[], str]") -> None:
        try:
            self._atomic(path, render())
        except Exception as exc:  # noqa: BLE001 — a projection, never the decision
            from core.run_protocol.infra import find
            if self.on_render_failed is None or find(exc) is not None:
                raise
            self.on_render_failed(document, exc)

    @staticmethod
    def _atomic(path: Path, text: str) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        temp = path.with_name(f".{path.name}.{os.getpid()}.{uuid.uuid4().hex}.tmp")
        try:
            with open(temp, "x", encoding="utf-8") as handle:
                handle.write(text); handle.flush(); os.fsync(handle.fileno())
            os.replace(temp, path)
        finally:
            try: temp.unlink()
            except FileNotFoundError: pass

    def write_requirements(self, value: Mapping[str, Any], *, variant: str, profile: str,
                           blocking: set[str] | None = None) -> list[str]:
        _refuse(schemas.validate_requirements(value, variant=variant, profile=profile), blocking)
        source = self.run_dir / "artifacts" / "requirements.json"
        rendered = self.run_dir / "REQUIREMENTS.md"
        text = json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2)
        self._atomic(source, text)
        self._render("REQUIREMENTS", rendered,
                     lambda: render_requirements(value) + _source_line(source.name, text))
        return [str(source), str(rendered)]

    def write_design(self, value: Mapping[str, Any], *, variant: str, profile: str,
                     requirements: Mapping[str, Any], requirement_variant: str,
                     existing_files: set[str], blocking: set[str] | None = None) -> list[str]:
        _refuse(schemas.validate_contract(
            requirements, value, requirement_variant=requirement_variant,
            design_variant=variant, profile=profile, existing_files=existing_files), blocking)
        source = self.run_dir / "artifacts" / "design_spec.json"
        rendered = self.run_dir / "DESIGN_SPEC.md"
        text = json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2)
        self._atomic(source, text)
        self._render("DESIGN_SPEC", rendered,
                     lambda: render_design(value) + _source_line(source.name, text))
        return [str(source), str(rendered)]


def close_interrupted_attempt(store: AuditStore, *, at: str) -> bool:
    """Close a stage attempt a stopped process left open (its checks only half
    recorded), so the run can go on: every check it did not record gets ``cause:
    interrupted``, and the fold closes the attempt without counting it as one of the
    stage's attempts (``lifecycle._failed_stage``). Called by each place that opens an
    attempt, right before it does, inside the run's operation lock: an attempt still
    open then belongs to no running operation (the lock is a flock, released when its
    process dies), and opening a second attempt over it is refused by the fold. True
    when it closed one."""
    from core.run_protocol import lifecycle
    try:
        state = lifecycle.fold(store.read_events(), store.authority,
                               allow_pending_transition=True)
    except lifecycle.LifecycleError:
        return False        # no run lifecycle in this log (a bare store): nothing to close
    attempt = state.get("open_attempt")
    if not attempt or set(attempt["results"]) == set(attempt["check_ids"]):
        return False                    # nothing open, or complete (a land waits for it)
    for check_id in attempt["check_ids"]:
        if check_id not in attempt["results"]:
            store.append_new(
                writer=store.authority.writer("cli"), kind="check", at=at,
                stage=attempt["stage"], attempt=attempt["attempt"],
                payload={"stage_attempt_event_id": attempt["event_id"],
                         "check_id": check_id, "passed": False,
                         "detail": "interrupted: the process running this attempt stopped "
                                   "before it recorded this check",
                         "cause": "interrupted"})
    return True


def complete_stage(store: AuditStore, *, profile: str, stage: str, variant: str | None,
                   context: checks.CheckContext, at: str, attempt: int,
                   check_ids: list[str] | None = None,
                   forced: Mapping[str, str] | None = None) -> dict[str, Any]:
    """Open one stage attempt and close it: every declared check gets a result.

    *attempt* comes from the lifecycle projection (the one place that numbers
    attempts). *check_ids* defaults to the registry roster; an attempt of a registry-
    rostered stage (not DELIVER) is stamped with ``checks.ROSTER_VERSION``, the roster
    it is judged by on replay. A check named in *forced*
    is recorded failed with that detail instead of being evaluated (a document the
    schema refused); when anything is forced, the other checks are recorded
    ``not evaluated`` — their inputs were never written."""
    roster = list(check_ids) if check_ids is not None else [
        spec.check_id for spec in checks.stage_checks(profile, stage, variant)]
    forced = dict(forced or {})
    close_interrupted_attempt(store, at=at)
    payload: dict[str, Any] = {"check_ids": roster}
    if stage != "deliver":
        payload["roster_version"] = checks.ROSTER_VERSION
    if stage in lifecycle.CONTINUE_ON_EXHAUSTED:
        # a third refusal degrades this stage and the run goes on to the next one, so
        # REVIEW and TEST still judge the change (the rule is logged with the attempt)
        payload["on_exhausted"] = "continue"
    attempt_event, _ = store.append_new(
        writer=store.authority.writer("cli"), kind="stage_attempt", at=at,
        stage=stage, attempt=attempt, payload=payload,
    )
    results: list[dict[str, Any]] = []
    for check_id in roster:
        cause = None
        if check_id in forced:
            passed, detail = False, forced[check_id]
        elif forced:
            passed, detail = False, "not evaluated: the document was refused"
            cause = "not_evaluated"
        else:
            passed, detail = checks.evaluate(check_id, context)
        payload = {"stage_attempt_event_id": attempt_event["event_id"],
                   "check_id": check_id, "passed": passed, "detail": detail}
        if cause is not None:
            payload["cause"] = cause
        event, _ = store.append_new(
            writer=store.authority.writer("cli"), kind="check", at=at,
            stage=stage, attempt=attempt, payload=payload,
        )
        results.append({"id": check_id, "passed": passed,
                        "detail": detail, "event_id": event["event_id"]})
    return {"attempt": attempt, "stage_attempt_event_id": attempt_event["event_id"],
            "passed": all(row["passed"] for row in results), "checks": results}


def record_decision(store: AuditStore, value: Mapping[str, Any], *,
                    known_refs: Mapping[str, Mapping[str, Any]], document: str,
                    at: str, decisions_answered: int, cap: int,
                    after_cap: Mapping[str, Any] | None = None) -> dict[str, Any]:
    """Record a DC-1-valid decision. Below the cap it asks the person; at the cap the
    agent's evidence-based choice (*after_cap*: option_id + evidence_refs) is resolved
    by ``decision.resolve_after_cap`` and recorded instead — DC-2 then fails push
    (v13 §A1.2/§B5.2, conformance F12). At the cap without a choice it is refused."""
    issues = decision.validate(value, known_refs)
    if issues:
        raise DocumentError("; ".join(f"{row.path}: {row.message}" for row in issues))
    payload: dict[str, Any] = {
        "request_id": value["request_id"], "decision_kind": value["kind"],
        "document": document,
        "decision_json": json.dumps(dict(value), sort_keys=True, ensure_ascii=False)}
    if not decision.may_ask(decisions_answered, cap):
        if not isinstance(after_cap, Mapping):
            raise DocumentError("decision cap reached: choose from evidence — pass "
                                "after_cap {option_id, evidence_refs}; DC-2 records it")
        try:
            resolved = decision.resolve_after_cap(
                value, option_id=str(after_cap.get("option_id")),
                evidence_refs=list(after_cap.get("evidence_refs") or []),
                known_refs=known_refs, decisions_answered=decisions_answered, cap=cap)
        except decision.DecisionError as exc:
            raise DocumentError(str(exc)) from exc
        payload.update(decided_by="agent_after_cap", option_id=resolved["option_id"],
                       evidence_refs=resolved["evidence_refs"])
    elif after_cap is not None:
        raise DocumentError("after_cap is for a decision past the cap; ask the person")
    event, _ = store.append_new(writer=store.authority.writer("cli"), kind="decision",
                                at=at, payload=payload)
    return event
