"""S6 out-of-session external Reference source.

External content seen inside a session belongs to S2 and inside a run to S3. S6
never fetches a URL; callers provide content already obtained by their own boundary.

A scheduled job's result (``Knowledge/JobResults``, sent by ``attention_auto.learn_digest``)
is not an outside document: it is the job's own report of one run, and the file stays where it
is, searchable. ``job_result_text`` drops its frontmatter (the run's id, time, status, tokens
and duration) and ``JOB_RESULT_NOTE`` tells the extractor what in it can be a reference; under
the generic rule ("a result that only appeared here") a run's status and counts were kept too.
"""
from __future__ import annotations

import json
from typing import Any

from . import common

# Measured on real results of two daily jobs (2026-12-27). Six results that had given run logs,
# ten times each: 12 of 137 units were about the job itself without this note, 0 of 144 with it,
# and as many lessons were kept. A note that also ruled out everything a job drafted left 4
# units of 56 on 18 results: a draft is often where the lesson stands.
JOB_RESULT_NOTE = (
    "The source is what one run of a scheduled job wrote: its report of that run and, often, "
    "text it drafted. The file itself stays and is searched where it is. Never a reference: "
    "what the run did (its status, counts and scores, what it routed, skipped or still has to"
    " send), how the job itself works (how it ranks, scores, picks or routes), and a draft as"
    " such (that it was written, for whom, its wording). A reference is a finding that holds "
    "without this job, also when a draft is where it stands: a lesson or rule with its "
    "reason, a measured result, an outside source and why it matters. Write it on its own, "
    "without the run or the draft. When two units would say the same lesson, write it once, "
    "as the one complete unit. A run without such a finding has none.\n")


def job_result_text(content: str) -> str:
    """A job result file's text without its frontmatter (the run's own record: id, time,
    status, tokens, duration); a file without one is returned whole."""
    from core.daily_activity_writer import parse_frontmatter
    meta, body = parse_frontmatter(content)
    return body if meta else content


def extract_external(source_ref: str, content: str, *,
                     evidence_anchor: str,
                     project_hint: str | None = None,
                     llm: Any | None = None, note: str | None = None) -> list[Any]:
    """Extract Reference units from content that is outside every session and run. *note*:
    what this content is, when the caller knows (``JOB_RESULT_NOTE`` for a job's result);
    without one, the prompt carries no source note (``extract_llm.SOURCE_NOTES`` has none
    for S6)."""
    snapshot = {"project": project_hint} if project_hint else {}
    return common.extract_and_enqueue(
        "S6", source_ref, json.dumps({"content": content}, ensure_ascii=False), (evidence_anchor,),
        evidence_range={"external": source_ref},
        project_snapshot=snapshot, extraction_pass="main",
        allowed_kinds=("reference",), llm=llm, note=note)
