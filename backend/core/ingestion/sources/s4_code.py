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

A commit's record is at most ``COMMIT_CHARS`` (``_bounded``): a commit that carries built, test
or vendored files is megabytes, and reading it is reading a code base. What is shown is whole: the
message, then whole file diffs, smallest first; what is left out is named with its size.
"""
from __future__ import annotations

import json
import re
import uuid
from typing import Any, Iterable

from core.ingestion import api_v2, commit_origin

from . import commit_coverage, common
from .extract_llm import EXTRACTOR_VERSION

_ALLOWED = ("cognition",)
# characters of commit records per extractor call.
# Inside a 1M-token window whatever the text: a token is at least one byte, and the JSON
# the batch is sent as writes a character in at most 6 bytes (a control character as
# \u0000; a quote or newline takes 2, CJK text 3, an emoji 4), so at most 900,000 tokens
BATCH_CHARS = 150_000
# characters one commit's record holds at most. What is worth keeping of someone else's commit
# is what changed and why: its message, and enough of its diff to check it. Without a limit of
# its own a week's commits of one install were 200M characters, nine tenths of them built
# bundles and test data
COMMIT_CHARS = 20_000

# where one file's diff starts in ``git show``: a commit's (--git), a merge's (--cc,
# --combined). The message is indented and a diff's own lines carry a prefix, so neither
# has such a line.
_FILE_DIFF = re.compile(r"^diff --(?:git|cc|combined) ", re.MULTILINE)
_NEW_NAME = re.compile(r"^(?:rename|copy) to (.+)$", re.MULTILINE)


def _path_of(diff: str) -> str:
    """The path one file's diff is about (the new one of a rename), as git writes it."""
    line = diff.partition("\n")[0]
    names = line.split(" ", 2)[2]
    if not line.startswith("diff --git "):
        return names                                    # a merge's diff names the path once
    hunk = diff.find("\n@@")
    renamed = _NEW_NAME.search(diff, 0, hunk if hunk >= 0 else len(diff))
    if renamed:
        return renamed.group(1)
    old, new = names[:len(names) // 2], names[len(names) // 2 + 1:]     # "a/<path> b/<path>"
    if old == new:
        return new                                      # diff.noprefix
    path = new.partition("/")[2]
    if path and path == old.partition("/")[2]:
        return ('"' if new.startswith('"') else "") + path      # git quotes an unusual path
    return names


def _by_folder(files: list[tuple[str, int]], depth: int) -> str:
    """One line per folder, at most *depth* levels deep: how many of *files* ((path, size)
    pairs) it holds and their size together; at depth 0 one line for all of them."""
    if not depth:
        return f"- in all folders: {len(files):,} files, {sum(s for _p, s in files):,} characters\n"
    folders: dict[str, list[int]] = {}
    for path, size in files:
        folder = "/".join(path.strip('"').split("/")[:-1][:depth])
        folders.setdefault(f"{folder}/" if folder else "(repository root)", []).append(size)
    return "".join(f"- {folder}: {len(sizes):,} files, {sum(sizes):,} characters\n"
                   for folder, sizes in folders.items())


def _fit(head: str, diffs: list[str]) -> str | None:
    """*head*, then as many whole *diffs* as fit in COMMIT_CHARS, smallest first (in the
    commit's order), then the name and size of every one left out; None when *head* leaves
    no room for that. Too many files to name each: they are named by folder, in at most
    half the room, so that diffs are still shown."""
    room = COMMIT_CHARS - len(head)
    if sum(map(len, diffs)) <= room:
        return head + "".join(diffs)
    if not diffs:
        return None                 # an empty commit, a merge without conflicts: only a message
    files = [(_path_of(diff), len(diff)) for diff in diffs]
    lines = [f"- {path}: {size:,} characters\n" for path, size in files]

    def note(left: list[int], depth: int | None) -> str:
        named = ("".join(lines[i] for i in left) if depth is None
                 else _by_folder([files[i] for i in left], depth))
        return (f"[{len(left):,} of this commit's {len(diffs):,} file diffs are left out: with them "
                f"the record is longer than one extraction reads. Left out, with the size of the "
                f"diff:]\n{named}")

    every = list(range(len(diffs)))
    depth: int | None = None
    if len(note(every, None)) > room:
        deepest = max(path.count("/") for path, _size in files)
        depth = next((d for d in range(deepest, -1, -1)
                      if len(note(every, d)) <= (room // 2 if d else room)), None)
        if depth is None:
            return None
    used, shown = len(note(every, depth)), set()
    for i in sorted(every, key=lambda i: len(diffs[i])):
        used += len(diffs[i]) - (len(lines[i]) if depth is None else 0)
        if used > room:
            break
        shown.add(i)
    return (head + "".join(diffs[i] for i in every if i in shown)
            + note([i for i in every if i not in shown], depth))


def _bounded(record: str) -> str:
    """*record* (one commit as ``git show`` prints it) in at most COMMIT_CHARS characters,
    unchanged when it already is. Nothing is cut in the middle: the commit's header, its
    message and each file's diff are shown whole or named with their size. The header and
    the message come first; the message is left out only when it leaves no room even to
    name the files."""
    if len(record) <= COMMIT_CHARS:
        return record
    starts = [m.start() for m in _FILE_DIFF.finditer(record)]
    ends = starts[1:] + [len(record)]
    diffs = [record[a:b] for a, b in zip(starts, ends)]
    head = record[:starts[0]] if starts else record
    header, blank, message = head.partition("\n\n")
    for shown in (head,
                  f"{header}{blank}[the commit message is left out: {len(message):,} characters]\n\n",
                  f"[the commit header and message are left out: {len(head):,} characters]\n\n"):
        fitted = _fit(shown, diffs)
        if fitted is not None:
            return fitted
    raise ValueError(f"COMMIT_CHARS={COMMIT_CHARS} has no room to name a commit's parts")


def _bounded_row(row: dict[str, Any]) -> dict[str, Any]:
    """*row* with its record bounded (``_bounded``)."""
    field = "record" if row.get("record") else "content"
    text = str(row.get(field) or "")
    return row if len(text) <= COMMIT_CHARS else {**row, field: _bounded(text)}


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
    # bounded before it is registered: the evidence is what the extractor read
    selected = [_bounded_row(row) for row in candidates if _commit_sha(row) not in covered]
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
    every unit of the call. No record is larger than COMMIT_CHARS (``_bounded``)."""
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
