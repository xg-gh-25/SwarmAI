"""The daily look for DDD entries that merged commits made untrue (core/ingestion/corrections).

One run per project that governs a repository. A project with no commit left to judge costs a
query; one whose new knowledge is still being written is looked at again the next time. One
project's failure is recorded and the others still run, unless every project would meet it
(no credentials, no network): then the job stops there. The job reads as failed when any
project failed; a failed run's progress is where it was.

The result says what a person would ask: how many entries were corrected, retired and
refused, and why; and where the code no longer agrees with something the person said, wrote
or may have decided, which is theirs to change. Each run's whole list is its report file.
"""
from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

from jobs.paths import SWARMWS

logger = logging.getLogger(__name__)

#: how long a run waits for the CDF worker (this process's) to write what it handed over;
#: what is left then is finished, and counted, at the next run
WAIT_S = 600.0


def summary_of(report: dict[str, Any]) -> str:
    """One project's report in a sentence or two."""
    project, status = report["project"], report["status"]
    if status == "waiting":
        return f"{project}: waits, {report['pending']} new units of the refresh are still being written."
    if status != "done":
        return f"{project}: nothing to correct."
    refused = report["refused_by_reason"]
    out = [f"{project}: {report['corrected']} entries corrected, {report['retired']} retired, "
           f"{sum(refused.values())} refused"
           + (f" ({', '.join(f'{why} {n}' for why, n in refused.items())})" if refused else "")
           + f", from {report['commits']} merged commits."]
    if report["commits_waiting"]:
        out.append(f"{report['commits_waiting']} commits are not on the main branch yet and wait.")
    if report["unfinished"]:
        out.append(f"{report['unfinished']} are still being written.")
    if report["batches_given_up"]:
        out.append(f"{report['batches_given_up']} of {report['batches']} batches got no usable answer "
                   "and were given up.")
    if report["against_the_persons_words"]:
        out.append("The code no longer agrees with entries you wrote, or that rest on or speak of a "
                   "person, so they were left as they are: "
                   + ", ".join(report["against_the_persons_words"]) + ".")
    return " ".join(out)


def run_ddd_corrections() -> dict[str, Any]:
    from core.ingestion import corrections
    from core.upstream_start import without_credentials
    from jobs.executor import shutdown_count
    from jobs.handlers.ddd_refresh import _hits_every_repository
    workspace = Path(SWARMWS)
    said: list[str] = []
    failed: list[str] = []
    files: list[str] = []
    busy = ""
    shutdowns = shutdown_count()

    def stop() -> bool:
        return shutdown_count() != shutdowns
    for project in corrections.projects(workspace):
        if stop():
            break
        earlier: list[dict[str, Any]] = []
        report: dict[str, Any] = {}
        try:
            report = corrections.run(project, workspace=workspace, wait_s=WAIT_S, stop=stop, finished=earlier)
        except corrections.Busy as exc:
            busy = f"DDD corrections: {exc}."
            break                         # what the projects before it came to is still told
        except Exception as exc:  # noqa: BLE001 -- recorded and reported; the others are looked at
            logger.error("ddd-corrections: %s failed", project, exc_info=True)
            why = without_credentials(f"{type(exc).__name__}: {exc}")[:300]
            failed.append(f"{project} failed, and goes on where it was at the next run: {why}")
            if _hits_every_repository(exc):
                break
        finally:
            # also when this run failed: nothing tells their end again
            for done in earlier:
                said.append("Of an earlier run, now: " + summary_of(done))
                files.append(done["file"])
        if report.get("status", "idle") != "idle":
            said.append(summary_of(report))
        if report.get("file"):
            files.append(report["file"])
    result: dict[str, Any] = {
        "status": "failed" if failed else "success" if files else "skipped" if busy else "no_changes",
        "summary": " ".join([*failed, *said, *filter(None, [busy])]) or "DDD corrections: no merged commit left to judge."}
    if files:
        result["output_path"] = files[-1]
    return result
