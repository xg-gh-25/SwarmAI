"""validation_report — the agent's own test report for BUILD / TEST (design
docs/design/2026-10-24-swarmai-usable-by-anyone.md §3.3.3, S6-1).

The pipeline does not run or observe tests. BUILD and TEST end with
``stage-complete --artifact -`` carrying ``{"reports": [<one per repo>]}``:

    {"repo": "<expected repo name>",
     "commands": [{"command": "...", "cwd": "...",
                   "result": "pass|fail|not_run|pre_existing",
                   "reason": "...",            # reason required unless pass
                   "validation": "<id>",       # optional: the Brain's check this command runs
                   "base_result": "pass|fail"}],  # optional: the same command on the base
     "tests_changed": ["path", ...],            # tests added or changed
     "rationale": "why these tests show the change is right",
     "risk": ["security"],                      # optional (§3.5.2): dispatches security
     "decisions": [{"id": "D1", "question": "...", "choice": "...",
                    "reason": "..."}],           # optional: judgment calls made here
     "mutation": {...},                         # optional: what scripts/mutation_check
                                                # printed (a list for several commands)
     "no_mutation": "adds no check"}            # or why there is none

``decisions`` (optional, an empty list is fine) are the agent's judgment calls made while
building or testing, in the shape DESIGN_SPEC uses (``schemas.decision_issues`` checks
both). The event payload carries them inline, so the REPORT reads them from the log.

``base_result`` (optional) is the result of the same command run in the directory
``pipeline-v1 base-tree`` prints (the code the run started from). A row whose
``base_result`` is ``fail`` and whose ``result`` is ``pass`` is a fail-to-pass test: it
shows the change fixes what was broken. The event counts them (``n_fail_to_pass``); a
bugfix run's audit says when there is none, never a refusal.

``mutation`` says whether a test fails when each check the change adds (a refusal, a
validation, a permission, a lock, a limit) is taken out: a check with no such test can be
deleted, or never work, and everything stays green. It is what ``scripts/mutation_check``
printed, or ``no_mutation`` with the reason. ``settle_mutation`` turns it into the summary
the report keeps, for its reviewers: ``{"result": "caught", "n", "names", "files"}``, or
``{"result": "missed" | "unproven" | "none", "why"}``. The event carries the result and
the count only, no words of the agent (an event line is short, and the audit prints it).
The audit says when a repo's reports say nothing, missed or unproven (``mutation_lines``);
nothing is refused for it, a malformed value included.

``validation`` names one of the checks of the Brain's kind of work recorded at create
(design 2026-11-09-project-agent-contract §3.2): the event payload's ``checks`` keeps
``{id: result}`` for those ids, an id that is not one of them is a warning
(``unknown_checks``), never a refusal, and the REPORT lists each check as its result or
"not run". Which command runs which check is said by the agent, not matched by text:
commands are reported wrapped in a time cap and with an interpreter path.

The engine writes one ``validation_report`` event per repo; the event's ``code_tree``
is the tree the engine computes for that repo's worktree at that moment, never a value
the agent supplied. The log records only that this report was submitted on this tree;
whether its content is true is for review to judge.

Public: ``parse``, ``event_payload``, ``read``, ``latest``, ``report_lines``, ``reports_reviewed``,
``fail_to_pass_rows``, ``fail_to_pass``, ``settle_mutation``, ``mutation_lines``, ``STAGES``, ``RESULTS``, ``BASE_RESULTS``, ``RISKS``,
``ReportError``.
"""
from __future__ import annotations

import json
import logging
from typing import Any, Mapping, Sequence

logger = logging.getLogger(__name__)

# review: a fix's tests, reported for a ``reported_test`` proof (S6-2)
STAGES = frozenset({"build", "review", "test"})
# pre_existing: it ran and failed the same way on the run's base (red before the run;
# design 2026-11-01-pipeline-delivery-friction D6): like not_run it does not block, and
# the REPORT lists it apart, as the agent's statement
RESULTS = ("pass", "fail", "not_run", "pre_existing")
MAX_COMMANDS = 50
MAX_TESTS = 200
MAX_COMMAND_CHARS = 2_000
MAX_REASON_CHARS = 1_000
MAX_RATIONALE_CHARS = 6_000
MAX_MUTATIONS = 50
_KEYS = {"repo", "commands", "tests_changed", "rationale", "risk", "decisions", "mutation",
         "no_mutation"}
# what a report may declare about its change (§3.5.2); each name dispatches a reviewer
RISKS = ("security",)
_COMMAND_KEYS = {"command", "cwd", "result", "reason", "validation", "base_result"}
#: what ``base_result`` may say: the command's result on the run's base (base-tree)
BASE_RESULTS = ("pass", "fail")


class ReportError(ValueError):
    """The submitted report does not follow the schema; the message says what to fix."""


def _text(value: Any, where: str, limit: int, *, empty: bool = False) -> str:
    if not isinstance(value, str) or (not empty and not value.strip()):
        raise ReportError(f"{where} must be a non-empty string")
    if len(value) > limit:
        raise ReportError(f"{where} is longer than {limit} characters")
    return value


def _one(row: Any, i: int, expected: Sequence[str]) -> dict[str, Any]:
    where = f"reports[{i}]"
    if not isinstance(row, Mapping):
        raise ReportError(f"{where} must be an object")
    extra = set(row) - _KEYS
    if extra:
        raise ReportError(f"{where} has unknown keys {sorted(extra)}")
    repo = row.get("repo")
    if repo not in expected:
        raise ReportError(f"{where}.repo must be one of this run's repos {list(expected)}, "
                          f"not {repo!r}")
    commands = row.get("commands")
    if not isinstance(commands, list) or len(commands) > MAX_COMMANDS:
        raise ReportError(f"{where}.commands must be a list of at most {MAX_COMMANDS}")
    out_commands = []
    for j, cmd in enumerate(commands):
        cw = f"{where}.commands[{j}]"
        if not isinstance(cmd, Mapping) or set(cmd) - _COMMAND_KEYS:
            raise ReportError(f"{cw} must be an object with keys {sorted(_COMMAND_KEYS)}")
        result = cmd.get("result")
        if result not in RESULTS:
            raise ReportError(f"{cw}.result must be one of {list(RESULTS)}")
        item = {"command": _text(cmd.get("command"), f"{cw}.command", MAX_COMMAND_CHARS),
                "cwd": _text(cmd.get("cwd", ""), f"{cw}.cwd", MAX_COMMAND_CHARS, empty=True),
                "result": result}
        if result != "pass":
            item["reason"] = _text(cmd.get("reason"), f"{cw}.reason (required when the "
                                   f"result is {result})", MAX_REASON_CHARS)
        elif cmd.get("reason"):
            item["reason"] = _text(cmd.get("reason"), f"{cw}.reason", MAX_REASON_CHARS)
        # the check this command runs: kept as given (one line); an id that is not a
        # check of the run's mode is a warning later (unknown_checks), never a refusal
        check = " ".join(str(cmd.get("validation") or "").split())[:MAX_COMMAND_CHARS]
        if check:
            item["validation"] = check
        if "base_result" in cmd:
            if cmd["base_result"] not in BASE_RESULTS:
                raise ReportError(f"{cw}.base_result must be one of {list(BASE_RESULTS)} "
                                  "(the command's result in the pipeline-v1 base-tree "
                                  "directory)")
            item["base_result"] = cmd["base_result"]
        out_commands.append(item)
    tests = row.get("tests_changed")
    if not isinstance(tests, list) or len(tests) > MAX_TESTS:
        raise ReportError(f"{where}.tests_changed must be a list of at most {MAX_TESTS}")
    tests = [_text(t, f"{where}.tests_changed[{k}]", MAX_COMMAND_CHARS)
             for k, t in enumerate(tests)]
    out = {"repo": repo, "commands": out_commands, "tests_changed": tests,
           "rationale": _text(row.get("rationale"), f"{where}.rationale",
                              MAX_RATIONALE_CHARS)}
    if "risk" in row:
        risk = row["risk"]
        if not isinstance(risk, list) or any(r not in RISKS for r in risk):
            raise ReportError(f"{where}.risk must be a list of {list(RISKS)}")
        if risk:
            out["risk"] = sorted(set(risk))
    if "decisions" in row:
        from core.run_protocol.schemas import decision_issues
        problems = decision_issues(row["decisions"], f"{where}.decisions")
        if problems:
            raise ReportError("; ".join(f"{path}: {message}" for path, message in problems))
        if row["decisions"]:
            out["decisions"] = [{key: entry[key].strip()
                                 for key in ("id", "question", "choice", "reason")}
                                for entry in row["decisions"]]
    # judged by settle_mutation, which knows the change; never a refusal of the report
    for key in ("mutation", "no_mutation"):
        if row.get(key):
            out[key] = row[key]
    return out


def _plain(value: Any, limit: int) -> str:
    """The agent's words on one line, storable whatever they hold (a lone surrogate is
    valid JSON and no UTF-8)."""
    return " ".join(str(value).encode("utf-8", "replace").decode("utf-8").split())[:limit]


def settle_mutation(report: dict[str, Any], changed: Sequence[str], root: "str | None") -> None:
    """Replace what the report says of its mutation check by one summary under
    ``mutation`` (see the module docstring); nothing when it says nothing of a change that
    has code. *changed*: the paths the run changed in this repo; *root*: its worktree.
    Never raises: whatever was given, the report stands."""
    from core.doc_paths import is_doc_path, is_test_path
    raw, reason = report.pop("mutation", None), report.pop("no_mutation", None)
    if raw is None:
        if not reason and all(is_doc_path(p) or is_test_path(p) for p in changed):
            reason = "no code changed"
        if reason:
            report["mutation"] = {"result": "none", "why": _plain(reason, MAX_REASON_CHARS)}
        return
    tests = {*report["tests_changed"], *(path for path in changed if is_test_path(path))}
    try:
        report["mutation"] = _judged(raw if isinstance(raw, list) else [raw], changed, tests, root)
    except Exception:  # noqa: BLE001 -- the agent's JSON, any shape: a problem of its own, never the report's
        logger.warning("validation report: a mutation result could not be read", exc_info=True)
        report["mutation"] = {"result": "unproven", "why": "the mutation result could not be read"}


def _judged(results: Sequence[Any], changed: Sequence[str], tests: "set[str]",
            root: "str | None") -> dict[str, Any]:
    from core.run_protocol.findings import mutation_summary
    caught, names, files = 0, [], set()
    for result in results:
        summary, wrong = mutation_summary(result, changed, tests=tests, root=root)
        if summary is None:
            rows = result.get("mutations") if isinstance(result, Mapping) else None
            missed = isinstance(rows, list) and any(
                isinstance(row, Mapping) and row.get("status") == "missed" for row in rows)
            return {"result": "missed" if missed else "unproven", "why": _plain(wrong, MAX_REASON_CHARS)}
        caught += summary["caught"]
        files |= set(summary["files"])
        names += [_plain(m.get("name") or m.get("file"), 200) for m in result["mutations"]]
    return {"result": "caught", "n": caught, "names": names[:MAX_MUTATIONS],
            "files": [_plain(f, MAX_COMMAND_CHARS) for f in sorted(files)]}


#: what the audit says of a repo's new checks, per result; None: no report says anything
MUTATION_OPEN = {
    None: "the report does not say whether a test fails when the checks this change adds are taken out",
    "missed": "a check this change adds can be taken out with every test green",
    "unproven": "the mutation check in the report proves nothing about the checks this change adds",
}


def mutation_lines(events: Sequence[Mapping[str, Any]]) -> list[str]:
    """What is open about the new checks of each repo with a report. The last result
    decides, but a later "none" does not take back a check already reported missed."""
    said: dict[str, "str | None"] = {}
    for event in events:
        payload = event.get("payload") or {}
        if event.get("kind") == "validation_report":
            repo = str(payload.get("repo"))
            result = (payload.get("mutation") or {}).get("result")
            if result != "none" or said.get(repo) is None:
                said[repo] = result or said.get(repo)
    return [(f"{repo}: " if len(said) > 1 else "") + MUTATION_OPEN[result]
            for repo, result in sorted(said.items()) if result in MUTATION_OPEN]


def parse(artifact: Any, expected_repos: Sequence[str]) -> list[dict[str, Any]]:
    """The normalised reports in *artifact* (``{"reports": [...]}``): exactly one per
    expected repo. Raises ReportError."""
    if not isinstance(artifact, Mapping) or not isinstance(artifact.get("reports"), list):
        raise ReportError('the artifact must be {"reports": [one report per repo]}')
    expected = list(expected_repos)
    rows = [_one(row, i, expected) for i, row in enumerate(artifact["reports"])]
    names = [row["repo"] for row in rows]
    if len(names) != len(set(names)):
        raise ReportError("one report per repo: a repo appears twice")
    missing = sorted(set(expected) - set(names))
    if missing:
        raise ReportError(f"missing a report for {missing}")
    return rows


#: when one check is reported by several rows, the worst result is its result
_WORST = ("fail", "pre_existing", "not_run", "pass")


def _named_checks(report: Mapping[str, Any], check_ids: Sequence[str]) -> dict[str, str]:
    """``{id: result}`` for the rows naming one of *check_ids* (worst result wins)."""
    out: dict[str, str] = {}
    for c in report["commands"]:
        cid = c.get("validation")
        if cid in check_ids:
            prev = out.get(cid)
            out[cid] = c["result"] if prev is None else min(prev, c["result"], key=_WORST.index)
    return out


def unknown_checks(reports: Sequence[Mapping[str, Any]], check_ids: Sequence[str],
                   mode: str | None = None) -> list[str]:
    """One warning per row whose ``validation`` is not a check of the run's *mode*."""
    out = []
    for report in reports:
        for c in report["commands"]:
            cid = c.get("validation")
            if cid and cid not in check_ids:
                where = (f"the checks are {', '.join(check_ids)}" if check_ids else
                         f"mode {mode} has no checks" if mode else
                         "this run records no kind of work")
                out.append(f"{report['repo']}: validation {cid!r} is not a check of this run's "
                           f"mode ({where}); the row is kept, not counted as a check")
    return out


def fail_to_pass_rows(report: Mapping[str, Any]) -> int:
    """How many of *report*'s commands fail on the run's base and pass on the change."""
    return sum(1 for c in report.get("commands") or ()
               if c.get("base_result") == "fail" and c.get("result") == "pass")


def fail_to_pass(events: Sequence[Mapping[str, Any]]) -> int:
    """The most fail-to-pass rows any one ``validation_report`` of the run counted."""
    return max((int((event.get("payload") or {}).get("n_fail_to_pass") or 0)
                for event in events if event.get("kind") == "validation_report"), default=0)


def event_payload(stage: str, report: Mapping[str, Any], code_tree: str,
                  check_ids: Sequence[str] = (), *, base: "str | None" = None) -> dict[str, Any]:
    """The ``validation_report`` event payload: summary inline, the report as a blob;
    ``checks`` ({id: result}) when a row names one of *check_ids*. *base*: the commit the
    run's change in *code_tree* counts from, so a landing on a newer one can tell whether
    the change is still the one these tests ran on."""
    counts = {r: sum(1 for c in report["commands"] if c["result"] == r) for r in RESULTS}
    fail_to_pass = fail_to_pass_rows(report)
    named = _named_checks(report, check_ids)
    return {"stage": stage, "repo": report["repo"], "code_tree": code_tree,
            **({"base": base} if base else {}),
            "n_pass": counts["pass"], "n_fail": counts["fail"],
            "n_not_run": counts["not_run"],
            **({"n_pre_existing": counts["pre_existing"]} if counts["pre_existing"] else {}),
            **({"n_fail_to_pass": fail_to_pass} if fail_to_pass else {}),
            # inline, so the REPORT's Decisions section is a function of the log alone
            **({"decisions": [dict(d) for d in report["decisions"]]}
               if report.get("decisions") else {}),
            # and the audit's lines on the new checks: no words of the agent
            **({"mutation": {k: report["mutation"][k] for k in ("result", "n")
                             if k in report["mutation"]}} if report.get("mutation") else {}),
            # inline too: the REPORT's Brain checks lines read the log alone
            **({"checks": named} if named else {}),
            "report_json": json.dumps(
                report, ensure_ascii=False, sort_keys=True)}


def read(store: Any, event: Mapping[str, Any]) -> dict[str, Any]:
    """The full report of one ``validation_report`` event (its blob)."""
    raw = event["payload"]["report_json"]
    if isinstance(raw, Mapping):
        raw = store.read_blob(raw["blob"]).decode("utf-8")
    return json.loads(raw)


def latest(events: Sequence[Mapping[str, Any]], stage: str | None = None) -> dict[str, dict]:
    """repo -> the last ``validation_report`` event (of *stage*, when given)."""
    out: dict[str, dict] = {}
    for event in events:
        if event.get("kind") != "validation_report":
            continue
        payload = event.get("payload") or {}
        if stage is None or payload.get("stage") == stage:
            out[payload.get("repo")] = dict(event)
    return out


def find_command(store: Any, events: Sequence[Mapping[str, Any]], *, repo: str,
                 code_tree: str, command: str) -> "tuple[dict, dict] | None":
    """The newest report of *repo* on *code_tree* (any stage) with a ``pass`` command
    whose text is exactly *command*: ``(event, report)``, else None (S6-2)."""
    for event in reversed(list(events)):
        payload = event.get("payload") or {}
        if event.get("kind") != "validation_report" or payload.get("repo") != repo \
                or payload.get("code_tree") != code_tree:
            continue
        report = read(store, event)
        if any(row.get("command") == command and row.get("result") == "pass"
               for row in report.get("commands", [])):
            return dict(event), report
    return None


def report_lines(events: Sequence[Mapping[str, Any]], *, mode: str | None = None,
                 checks: Sequence[Mapping[str, Any]] = ()) -> list[str]:
    """REPORT lines from the events alone (the REPORT is a pure function of the log):
    per stage and repo, the latest report's tree and counts. The commands themselves
    are in the report blob (``read``). With the run's *mode* and its *checks* (only for
    a profile that has TEST): one line per check, the result the latest TEST reports
    gave it, or "not run". Never a blocking fact."""
    lines: list[str] = []
    for stage in ("build", "test"):
        for repo, event in sorted(latest(events, stage).items()):
            p = event["payload"]
            mutation = p.get("mutation") or {}
            lines.append(f"- {stage} · {repo} @ {str(p['code_tree'])[:12]}: "
                         f"{p['n_pass']} pass, {p['n_fail']} fail, {p['n_not_run']} not run"
                         + (f"; {mutation['n']} new check(s) taken out, each caught by a test"
                            if mutation.get("result") == "caught" else ""))
    if mode and checks:
        results: dict[str, str] = {}
        for event in latest(events, "test").values():
            for cid, result in ((event.get("payload") or {}).get("checks") or {}).items():
                prev = results.get(cid)
                results[cid] = result if prev is None else min(prev, result, key=_WORST.index)
        lines.append(f"- the Brain's checks ({mode}), as the TEST reports name them:")
        lines += [f"  - {c['id']}: {results.get(c['id'], 'not run')}" for c in checks]
    if lines:
        head = ("## Tests (reported by the agent, not rerun by the pipeline; review experts read these reports)"
                if reports_reviewed(events) else
                "## Tests (reported by the agent only: not rerun by the pipeline, not checked by a review expert)")
        lines = [head, ""] + lines
    return lines


def reports_reviewed(events: Sequence[Mapping[str, Any]]) -> bool:
    """A REVIEW expert answered: someone other than the agent read the run's reports
    (the review handout carries them). Without one, the reports are the agent's word
    alone, and the REPORT says so."""
    return any(event.get("kind") == "answer" and event.get("stage") == "review"
               for event in events)
