"""S4 code-change source for the commits no SwarmAI session or run covers.

The adapter accepts complete commit records and, before any LLM call, leaves out the
commits whose knowledge another door already extracts with the work's whole context: the
ones a pipeline run landed (its run audit, S3), and the ones a SwarmAI session made here
or a Project Agent Hive run landed (``commit_coverage``: S7 reviews every session, a
Hive run's lessons return through S6). What is left (a person's own commits, commits
pulled from others) is extracted to the shared knowledge standard, with the note that
the repository's own files are not restated (``extract_llm.SOURCE_NOTES``), and emitted
as taint-preserving Cognition units through api_v2 only. Each commit's root records, when
it is registered, whether the person (the repository's ``user.email``) or Swarm (the
product's attribution identity) made it (``commit_origin``): a unit citing such a commit
cites own work; a teammate's commit stays of unknown origin. It writes no events: the commit
history already records what landed, and the events of that work come from the session
review (S7) and the run report (S3) that hold its context.
"""
from __future__ import annotations

import json
import uuid
from typing import Any, Iterable

from core.ingestion import api_v2, commit_origin

from . import commit_coverage, common
from .extract_llm import EXTRACTOR_VERSION

_ALLOWED = ("cognition",)
# characters of commit records per extractor call: well inside one model call's input
# window, CJK text included (about one token per character)
BATCH_CHARS = 150_000




def landed_commit_shas(workspace: Any) -> set[str]:
    """Read landed commit SHAs from immutable run audit projections."""
    from pathlib import Path
    shas: set[str] = set()
    root = Path(workspace) / "Projects"
    for path in root.glob("*/.artifacts/runs/*/run_audit.json") if root.is_dir() else ():
        try:
            value = json.loads(path.read_text(encoding="utf-8"))
            shas.update(str(sha) for sha in
                        ((value.get("details") or {}).get("commits") or {}).values()
                        if sha)
        except (OSError, ValueError, AttributeError):
            continue
    return shas


def _commit_sha(row: dict[str, Any]) -> str:
    return str(row.get("sha") or row.get("commit") or "")


def _repository(row: dict[str, Any]) -> str:
    return str(row.get("repository") or row.get("repo") or "").strip()


def _covered(rows: list[dict[str, Any]], project: str | None) -> dict[str, str]:
    """{sha: reason} of the commits a session or Hive run covers for *project*, read per
    repository (``commit_coverage.covered``; a repository it cannot read covers nothing)."""
    by_repo: dict[str, list[str]] = {}
    for row in rows:
        by_repo.setdefault(_repository(row), []).append(_commit_sha(row))
    out: dict[str, str] = {}
    for repository, shas in by_repo.items():
        if repository:
            out.update(commit_coverage.covered(repository, shas, project))
    return out


def _record_empty(commits: list[str], project_hint: str | None,
                  skipped: dict[str, str] | None = None) -> None:
    evidence: dict[str, Any] = {"commits": commits, "project": project_hint}
    if skipped:
        evidence["skipped"] = skipped
    attempt = api_v2.ExtractionAttempt(
        source="S4", evidence_range=evidence,
        extractor_version=EXTRACTOR_VERSION,
        attempt_id=f"attempt:{uuid.uuid4().hex}")
    api_v2.record_extraction_attempt(attempt, status="no_unit")


def extract_commits(commits: Iterable[dict[str, Any]], *,
                    workspace: Any | None = None,
                    run_landed_commits: set[str] | None = None,
                    project_hint: str | None = None,
                    project_snapshot: dict[str, Any] | None = None,
                    llm: Any | None = None,
                    covered_commits: dict[str, str] | None = None) -> list[Any]:
    """Extract one scheduled batch after deterministically removing the commits a run
    landed and those a session or Hive run covers (*covered_commits*, {sha: reason};
    read from each row's repository when not given)."""
    rows = [dict(row) for row in commits]
    owned = run_landed_commits if run_landed_commits is not None else landed_commit_shas(workspace)
    candidates = [row for row in rows
                  if _commit_sha(row) and _commit_sha(row) not in owned]
    covered = (covered_commits if covered_commits is not None
               else _covered(candidates, project_hint))
    selected = [row for row in candidates if _commit_sha(row) not in covered]
    if not selected:
        skipped = {sha: ("run" if sha in owned else covered.get(sha, "no_sha"))
                   for sha in (_commit_sha(row) for row in rows)}
        _record_empty([_commit_sha(row) for row in rows], project_hint, skipped)
        return []
    left_out = {_commit_sha(row): covered[_commit_sha(row)] for row in candidates
                if _commit_sha(row) in covered}
    if left_out:     # the audit says which commits another door covers, and why
        _record_empty(list(left_out), project_hint, left_out)
    snapshot = dict(project_snapshot or {})
    if project_hint:
        snapshot.setdefault("project", project_hint)
    out: list[Any] = []
    for batch in _batches(selected):
        batch_shas = [_commit_sha(row) for row in batch]
        registered: dict[str, dict[str, str]] = {}      # {repository: {sha: root id}}
        for row, sha in zip(batch, batch_shas):
            repository = _repository(row)
            if not repository:
                raise ValueError(f"S4 commit {sha} is missing repository identity")
            record = str(row.get("record") or row.get("content") or "")
            registered.setdefault(repository, {})[sha] = api_v2.register_root(
                "commit", f"{commit_origin.PREFIX}{repository}:{sha}", record, "external")
        # whose each commit is (the person's or Swarm's = own work), decided from git now,
        # before any unit cites it: the read path never runs git (commit_origin)
        for repository, roots in registered.items():
            commit_origin.record(repository, roots)
        out += common.extract_and_enqueue(
            "S4", ",".join(batch_shas), json.dumps(batch, ensure_ascii=False, default=str),
            tuple(f"commit:{sha}" for sha in batch_shas),
            evidence_range={"commits": batch_shas, "project": project_hint},
            project_snapshot=snapshot, extraction_pass="main",
            allowed_kinds=_ALLOWED, llm=llm)
    return out


def _batches(rows: list[dict[str, Any]]) -> list[list[dict[str, Any]]]:
    """*rows* in consecutive batches of at most BATCH_CHARS of records, each read by one
    extractor call: with every commit in one call, a reply cut at its token limit loses
    every unit of the call. A commit larger than a batch is a batch of its own."""
    batches: list[list[dict[str, Any]]] = []
    size = 0
    for row in rows:
        n = len(str(row.get("record") or row.get("content") or ""))
        if batches and size + n <= BATCH_CHARS:
            batches[-1].append(row)
            size += n
        else:
            batches.append([row])
            size = n
    return batches
