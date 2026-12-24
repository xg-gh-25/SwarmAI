"""A generated dispatch log shaped like a long-used Host's: *n* runs of which all but the
newest few settled, each with its settle, hive_return and result record on disk.

The sizes per row follow a measured log of 709 runs, whose ``GET /api/swarm-out/runs``
answered 23.9 MB: a Project Agent's ``policies`` about 20 KB, the elastic round's
``round_task`` about 6.5 KB, the public ``result`` 2.7 KB. Everything in it is made up.

Used by tests/test_swarm_out_runs_payload.py.
"""
from __future__ import annotations

import json
import time
from pathlib import Path

HIVE = "hive-row-1"
OWNER = "11111111-2222-4333-8444-555555555555"
URL = "https://example.com/acme/widgets.git"
#: the newest runs, not settled yet
OPEN = 5
#: run 0 went out five days ago, one more every ten minutes: old enough to have ended, young
#: enough that an open one has not expired
_T0 = int(time.time()) - 5 * 86400


def did(i: int) -> str:
    return f"so_{i:012x}"


def _at(i: int, plus: int = 0) -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(_T0 + i * 600 + plus))


def _sha(i: int, k: int = 0) -> str:
    return f"{i:020x}{k:020x}"


def log_row(i: int) -> dict:
    d = f"Hive/work/{did(i)}/repos/widgets"
    return {
        "dispatch_id": did(i), "hive_id": HIVE, "hive": "worker-1", "session_id": f"sess-{i}",
        "title": f"Widget change number {i}", "origin": "agent", "sent_at": _at(i),
        "repos": [{"url": URL, "ref": "main", "dir": d, "sha": _sha(i), "name": "widgets", "access": "write"}],
        "brief": "One sentence about what the task changes and for whom. " * 3,
        "hive_reason": "idle", "placement": {"reason": "idle", "candidates": [{"name": "worker-1", "open": 0}] * 3},
        "brain_sync": {"state": "current", "digest": _sha(i) + _sha(i)[:24]},
        "dispatched_from": OWNER, "timings": [{"step": s, "seconds": 1.5} for s in ("choose", "sync", "start")],
        "repo_notes": [{"name": "widgets", "url": URL, "dirty": 0}],
        "project_agent": {
            "brain": "Widgets", "mode": "code-change", "revision": "r" * 12, "profile": "bugfix",
            "acceptance": "The widget opens in one step and its tests pass. " * 4,
            "gates": ["no_git_push", "no_publish"],
            "policies": [f"[decision] Rule {k}: " + "how this project does a thing and why. " * 25 for k in range(20)],
            "execution": "native", "execution_why": "small and self-contained", "returns": "commits",
            "validations": [{"id": f"check-{k}", "command": "python -m pytest tests/test_widget.py -q " + "x" * 40}
                            for k in range(12)],
            "checks_by_id": True},
        "round_task": "The task as it was sent, with its setup and checks. " * 125,
        "work_checks": {"setup": [{"command": "npm ci", "repo": "widgets", "cwd": "desktop"}],
                        "validations": [{"id": f"check-{k}", "command": "python -m pytest -q", "repo": "widgets",
                                         "cwd": "backend"} for k in range(12)]},
    }


def result_record(i: int) -> dict:
    r = log_row(i)["repos"][0]
    return {
        "dispatch_id": did(i), "checked_at": _at(i, 1900), "fetched_at": _at(i, 1900), "fetch_error": None,
        "final_at": _at(i, 1800), "final_of": _at(i, 1800),
        "records": {"closed": True, "last_at": _at(i, 1850), "last_seq": 12},
        "lessons": {"returned": 0, "pending": 0, "candidates": [], "refused": []},
        "result": {
            "ended": "completed", "provisional": False, "outcome_recorded": True, "hive_records_outcomes": True,
            "error": None, "ended_at": _at(i, 1800), "turns": 3, "older_turns_not_read": False,
            "checks": [{"id": f"check-{k}", "status": "ran"} for k in range(12)], "checks_from_record": True,
            "active_s": 1700, "active_partial": False,
            "turn_spans": [{"start": _at(i, 600 * k), "end": _at(i, 600 * k + 500), "active_s": 500, "by": "dispatch"}
                           for k in range(3)],
            "tokens": {"input": 1000, "output": 2000, "cache_read": 3000, "cache_write": 400},
            "cost_usd": 1.25, "cost_partial": False,
            "report": "What the run did, at length. " * 250, "report_chars": 7250, "kinds": ["code"],
            "work": {
                "repos": [{"url": URL, "ref": "main", "dir": r["dir"], "present": True, "origin_matches": True,
                           "base": _sha(i), "head": _sha(i, 1), "commits": ["Change the widget"] * 3, "commits_total": 3,
                           "files": [{"path": f"src/widget/part_{k}.py", "added": 10, "deleted": 2} for k in range(40)],
                           "files_total": 40, "added": 400, "deleted": 80, "untracked": 0, "pushed": "no",
                           "error": None, "bundle": {"key": "a" * 16, "sha256": "b" * 64, "size": 12345}}],
                "changes": [], "files": [], "steps": {"total": 80, "failed": 1, "agents": 2, "by_tool": {"Bash": 60}},
                "human": {"approved": 0, "denied": 0, "unanswered": 0, "answered_questions": 0, "said": 0}},
            "pipeline": None, "pipeline_runs": [], "dropped": 0},
    }


def return_state(i: int) -> dict:
    return {"dispatch_id": did(i), "url": URL, "key": "KEY", "repo": "/repo", "branch": "refs/heads/main",
            "ref": f"refs/hive/{did(i)}/KEY", "tip": _sha(i, 1), "base": _sha(i),
            "files": [{"path": f"src/widget/part_{k}.py", "added": 10, "deleted": 2} for k in range(40)],
            "protected_files": [], "prepared_at": _at(i, 2000), "status": "landed", "landed_at": _at(i, 2100),
            "landed": _sha(i, 2), "landed_tip": _sha(i, 1), "landed_hive_tip": _sha(i, 1), "reviewed": []}


def settle_record(i: int, settled: bool) -> dict:
    seen = {"ended_at": _at(i, 1800), "ended": "completed", "checks": {f"check-{k}": "ran" for k in range(12)},
            "returned": [{"url": URL, "head": _sha(i, 1), "commits": 3}]}
    rec = {"commands": [
        {"at": _at(i, 60 * k), "by": "agent", "session": OWNER, "decision": what, "command": what,
         "why": "the reason the agent gave for this step of the run", "observed": seen}
        for k, what in enumerate(("dispatch", "review", "land", "accept"))]}
    if settled:
        rec.update(code_landed_at=_at(i, 2100), end={"reason": "completed", "at": _at(i, 1800)},
                   verdict={"value": "pass", "ended_at": _at(i, 1800), "at": _at(i, 2200)},
                   settled={"at": _at(i, 2300), "outcome": "passed", "verdict": "pass", "code": "landed",
                            "released": True, "tries": 0, "next_try_at": 0})
    return rec


def write(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data), encoding="utf-8")
    tmp.replace(path)


def generate(state: Path, n: int) -> None:
    """The log and every run's records under *state* (core/swarm_out ``_state_dir``)."""
    from core import hive_bundle
    with open(state / "dispatches.jsonl", "w", encoding="utf-8") as f:
        for i in range(n):
            row = log_row(i)
            f.write(json.dumps(row) + "\n")
            settled = i < n - OPEN
            write(state / "settle" / f"{did(i)}.json", settle_record(i, settled))
            write(state / "results" / f"{did(i)}.json", result_record(i))
            if settled:
                key = hive_bundle.key(row["repos"][0]["dir"])
                write(state / "returns" / did(i) / f"{key}.json", return_state(i))
