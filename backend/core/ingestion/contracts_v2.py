"""CDF unit contract v2 (design r16.5 §5.3): the ONE source for unit kinds, ontology,
routing, trust floors and source ownership.

Every source submits one ``SourceUnit`` (Cognition | Event | Todo | Reference).
``route_unit``, the DB CHECK values and the design-doc tables are generated from or
validated against this module; nothing re-declares them.

Key public symbols:
- ``TYPES`` / ``TYPE_TO_LAYER`` — the seven cognition types; layer is derived from
  type only (source never supplies it).
- ``CognitionUnit`` / ``EventUnit`` / ``TodoUnit`` / ``ReferenceUnit`` / ``SourceUnit`` /
  ``SOURCE_UNIT`` — what a source submits; ``SEMANTIC_FIELDS`` lists the fields that
  must never be truncated (first principle).
- ``REFERENCE_FOLDERS``, ``slugify``, ``link_file_for``, ``DestinationV2``,
  ``route_unit`` — the destination is a pure function of the unit's own kind, scope,
  type and topic (design 2026-10-29-cdf-refactor §3.1); there is no reroute.
- ``URL_CREDENTIAL_PARAMS`` / ``sanitize_source_url`` / ``semantic_urls_have_credentials``
  — §5.12 credential handling (before secret scan).
- ``S1_MAX_UNITS_PER_MESSAGE``, ``ExtractionPass``, ``TRUSTED_PASS_ROOT_KINDS`` — §9.1.
- ``PARKED_DEFER_REASONS`` — deferrals that consume no retry.
- ``SOURCES_V2`` — S1..S6 lane and owned evidence-root kinds (§5.2).
- ``EvidenceRootKind`` / ``RootTrust`` / ``ROOT_TRUST_ORDER`` — §9 provenance tiers.
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Annotated, Literal, TypeAlias

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, model_validator

from core.credential_patterns import PRESIGN_PARAMS, URL_CREDENTIAL_PARAMS  # noqa: F401 (re-exported)


# The heading of the CDF-managed appendix of STEERING / USER / TOOLS (writer.py). Files
# written before it became English carry the legacy heading: both are recognised
# (``find_system_appendix``), so an existing appendix is reused, never doubled.
SYSTEM_APPENDIX_HEADING = "## System appendix (auto-extracted)"
LEGACY_SYSTEM_APPENDIX_HEADING = "## 系统追加（自动提取）"
SYSTEM_APPENDIX_HEADINGS: tuple[str, ...] = (SYSTEM_APPENDIX_HEADING, LEGACY_SYSTEM_APPENDIX_HEADING)
_SYSTEM_APPENDIX_RE = re.compile(
    "^(?:" + "|".join(re.escape(h) for h in SYSTEM_APPENDIX_HEADINGS) + r")\s*$", re.MULTILINE)


def find_system_appendix(content: str) -> "re.Match[str] | None":
    """The first appendix heading line of *content* (the new or the legacy heading)."""
    return _SYSTEM_APPENDIX_RE.search(content)


# ── ontology (§5.3) ───────────────────────────────────────────────────────────
CognitionType = Literal["principle", "correction", "decision", "model", "guideline", "pitfall", "process"]
TYPES: tuple[str, ...] = ("principle", "correction", "decision", "model", "guideline", "pitfall", "process")
TYPE_TO_LAYER: dict[str, str] = {
    "principle": "meta", "correction": "meta",
    "decision": "cognitive", "model": "cognitive",
    "guideline": "operational", "pitfall": "operational", "process": "operational",
}
TYPE_LABEL_ZH: dict[str, str] = {
    "principle": "原则", "correction": "纠错", "decision": "决定", "model": "心智模型",
    "guideline": "经验", "pitfall": "坑", "process": "流程",
}


Scope = str  # "user" | "agent" | "world" | "project:<name>"
EvidenceAnchor = Annotated[str, Field(min_length=3, pattern=r"^(event|finding|run_event|doc|commit|unit|metric|web):.+")]
ReferenceKind = Literal["learned", "analysis", "design", "spec", "note", "link"]
# Work an agent at the end of its work decided to leave for later is a ``todo`` unit,
# written as a ToDo (design 2026-11-30-cdf-gaps-out-of-ddd §2.1); a lasting weak point
# is a ``pitfall``; a state of the moment is not written at all.
TODO_TITLE_MAX = 500          # a ToDo's title (schemas.todo.ToDoCreate)
TODO_TEXT_MAX = 3000          # what, why, next_step: together they fit a ToDo description whole
# an open CDF ToDo a run's report says its todo is the same as (``pipeline-v1 events``
# lists them as open_todos): the ToDo's own id
TODO_ID = r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$"


# What _valid_scope accepts, in words: shown to the extractor (extract_llm.unit_schema),
# which cannot see this validator. Change both together.
# how long a cognition unit should be, stated to the extractors (extract_llm.UNIT_SIZE_RULE)
# as a writing rule; nothing refuses a unit for its length (design 2026-10-29-cdf-refactor
# §3.5: card 0 counted characters and dropped the most complete units)
MAX_COGNITION_CHARS = 600
# The reach is part of the definition (design 2026-10-31-memory-chain-audit M1): agent and
# world are read in every session (EVOLUTION, MEMORY), so reliability alone must not put a
# fact there; knowledge that matters only when one tool, library, API or subject comes up
# is recalled when it does (a project's DDD, or the General Brain under that subject).
SCOPE_RULE = ('one of "user", "agent", "world", or "project:<project name>". "agent" and '
              '"world" are read in every future session: only what changes how you judge in '
              'most tasks, whatever the project (principles, decisions, models, corrections, '
              'broad lessons). Knowledge that matters only when one tool, library, API or '
              'subject comes up, however reliable, is "project:<that project or subject>"')
TOPIC_RULE = ('for scope=project:X only, which project document it belongs in: "decision" (a '
              'project decision), "product" (what the product is for, its users, non-goals; '
              'a defect, a bug or something that went wrong while building it is a lesson, '
              'never product), "architecture" (how it is built, conventions, runtime traps), '
              '"lesson" (what worked or failed while building it)')
SKILL_RULE = ('the skill this unit is about, when it is about how one skill behaved: its '
              'folder name as invoked (e.g. "s_pdf"); empty otherwise. A correction that names '
              'a skill counts against that skill\'s success (skill health)')
# The model validators below, in words, per kind (same contract: change both together).
UNIT_RULES: dict[str, tuple[str, ...]] = {
    "cognition": (
        "type=decision needs why and rejected_alternatives (write 'none' if none)",
        "type=process needs how",
        "scope=user needs user_kind; user_kind only for scope=user",
    ),
    "event": ("needs impact or outcome", "when is an ISO date or timestamp (at least 10 characters)"),
    "todo": ('scope is "project:<the project>": the work of one Brain',
             f"title at most {TODO_TITLE_MAX} characters",
             "next_step is the first concrete step; acceptance says what counts as done",
             "priority is high, medium or low, with priority_reason: one sentence on why",
             "a correction of a Brain entry is never a todo: it is a cognition unit's overrides"),
    "reference": ("source_url, when given, is https with a host and no credentials",
                  "reference_kind=link needs source_url"),
}


def _valid_scope(value: str | None) -> bool:
    return value is None or value in {"user", "agent", "world"} or (
        value.startswith("project:") and len(value) > len("project:"))



class _Unit(BaseModel):
    model_config = ConfigDict(extra="forbid")
    evidence: list[EvidenceAnchor] = Field(min_length=1)
    relation_hint: dict | None = None  # {"kind": supersedes|derived_from, "target": anchor}

    @model_validator(mode="after")
    def _scope_ok(self):
        if not _valid_scope(getattr(self, "scope", None)):
            raise ValueError("invalid scope")
        return self


# An existing entry a decision context says this unit replaces (design 2026-10-30-
# brain-driven §2.1): "<8-character id> | <its first line>", the id as ``knowledge find`` /
# ``get`` printed it, the first line so a wrong id cannot retire another entry. A flat
# string: the structured-output schema carries no nested objects (extract_llm._flat).
OverrideRef = Annotated[str, Field(pattern=r"^[0-9a-f]{8} \| \S.{6,298}$")]
OVERRIDE_RE = re.compile(r"^([0-9a-f]{8}) \| (.+)$", re.S)


# the sources that may declare an override: the after-session review (the user's own
# words) and a pipeline run's report (its own change). Any other source's are ignored.
OVERRIDE_SOURCES = frozenset({"S7", "S3"})

# A correction (design 2026-12-25-ddd-refresh-corrects-entries): a machine-written DDD entry
# with the sentences a merged commit made untrue replaced. Built by code
# (``ingestion.corrections``) and only by it: a unit carrying ``corrects`` is accepted from
# CORRECTION_SOURCE in CORRECTION_PASS and from nowhere else (``provenance.enqueue_unit``),
# so no text a model extracted can retire an entry by declaring one. S4's ordinary units
# still retire nothing (OVERRIDE_SOURCES).
CORRECTION_SOURCE = "S4"
CORRECTION_PASS = "correction"


class Corrects(BaseModel):
    """What a correction replaces, as the code that built it read it."""
    model_config = ConfigDict(extra="forbid")
    anchor: str = Field(min_length=3)          # <path>#<section>#<identity> of the entry
    span_hash: str = Field(pattern=r"^[0-9a-f]{64}$")      # governed_edit.span_hash of its bytes
    commits: list[str] = Field(min_length=1)   # the commits cited, as the change record shows them
    because: list[str] = Field(min_length=1)   # the passages of them, word for word
    # the entry said a person decided it: true of its corrected text too, however worded
    own_only: bool = False


def _applicability_required(schema: dict) -> None:
    """The schema every extractor answers in keeps ``applicability`` required
    (extract_llm.unit_schema reads ``required``); only a correction may lack it."""
    if "applicability" not in schema.setdefault("required", []):
        schema["required"].append("applicability")


class CognitionUnit(_Unit):
    """A judged, reusable claim. Fields left empty are left empty: never invented."""

    model_config = ConfigDict(extra="forbid", json_schema_extra=_applicability_required)

    kind: Literal["cognition"] = "cognition"
    type: CognitionType
    scope: Scope
    user_kind: Literal["preference", "profile", "environment"] | None = None  # scope=user only
    title: str = Field(min_length=1)
    what: str = Field(min_length=1)
    how: str | None = None
    why: str | None = None
    # when it applies: a recognisable trigger. Required of every unit, so an account of
    # what happened (which has none) is not produced as knowledge (design
    # 2026-11-02-cdf-extraction-input); the schema every model extractor answers in
    # carries the requirement (extract_llm.unit_schema). A correction of an entry that
    # never had one has none: nothing is invented for it (``_conditional``).
    applicability: str | None = Field(default=None, min_length=1)
    rejected_alternatives: str | None = None
    # which project document a scope=project:X unit belongs in (DDD_MATRIX); the
    # extractor, who has the context, says it (design 2026-10-29-cdf-refactor §3.1)
    topic: Literal["decision", "product", "architecture", "lesson"] | None = None
    # entries this unit replaces, declared by the context that made the new decision
    # (as many as it makes untrue: a change that removes a mechanism makes every entry
    # about it untrue, and each declaration is checked on its own, overrides.check)
    overrides: list[OverrideRef] = Field(default_factory=list)
    # the user's own words this unit rests on, copied verbatim from a cited user message
    # (design 2026-10-30-cdf-agent-decides §2): the only thing that counts as "the user
    # said it" for the files injected every turn; checked as a substring by code
    user_quote: str | None = Field(default=None, max_length=2000)
    # what the producing agent declared about existing entries (§3 D1), each
    # "<8-character id> | <first line>": the same claim (``same``), the same subject
    # with something new (``adds``), and for a correction the earlier correction of the
    # same mistake (``repeats``). Code only checks that id and first line name one entry.
    same: OverrideRef | None = None
    adds: OverrideRef | None = None
    repeats: OverrideRef | None = None
    # the skill the unit is about (SKILL_RULE), named by the agent that saw it used; a
    # correction naming one is what skill health counts (queries.corrections)
    skill: str | None = Field(default=None, max_length=80)
    # set by code only, on a correction (``Corrects``)
    corrects: Corrects | None = None

    @model_validator(mode="after")
    def _conditional(self):
        if self.corrects is not None:
            # an entry keeps the fields it was written with: what it lacked stays lacking
            if len(self.overrides) != 1 or not str(self.scope).startswith("project:"):
                raise ValueError("a correction overrides the one entry it corrects, in its project")
            if self.same or self.adds or self.repeats or self.user_quote:
                raise ValueError("a correction declares no other relation and no user quote")
            return self
        if not self.applicability:
            raise ValueError("applicability is required")
        if self.repeats and self.type != "correction":
            raise ValueError("repeats only for type=correction")
        if self.same and self.adds:
            raise ValueError("same and adds exclude each other")
        if self.type == "decision" and not (self.why and self.rejected_alternatives):
            raise ValueError("decision needs why and rejected_alternatives (write 'none' if none)")
        if self.type == "process" and not self.how:
            raise ValueError("process needs how")
        if self.scope == "user" and self.user_kind is None:
            raise ValueError("scope=user needs user_kind")
        if self.scope != "user" and self.user_kind is not None:
            raise ValueError("user_kind only for scope=user")
        return self


class EventUnit(_Unit):
    """A significant event for TIMELINE (§5.6)."""

    kind: Literal["event"] = "event"
    when: str = Field(min_length=10)  # ISO-8601 date or datetime
    scope: Scope | None = None
    title: str = Field(min_length=1)
    what: str = Field(min_length=1)
    impact: str | None = None
    outcome: str | None = None
    event_kind: Literal["event", "month_summary", "month_supplement"] = "event"
    # declared in the review's relation step (design 2026-10-31-extraction-at-task-end
    # E3) or by a run's report: the event already recorded (``same``: not written again);
    # the recorded event this one is a later step of (``adds``: designed, approved,
    # landed, verified; it resolves to that event and is not written again, pipeline_v2);
    # and the events of this same session this one completes or restates (``overrides``:
    # retired). overrides.check_session_own holds overrides to this session's own events.
    same: OverrideRef | None = None
    adds: OverrideRef | None = None
    overrides: list[OverrideRef] = Field(default_factory=list)

    @model_validator(mode="before")
    @classmethod
    def _no_follow_up(cls, data):
        """A payload stored, or sent by a Hive, before follow_up was removed (design
        2026-10-31-continue-lookback-todo D2) or before gaps left the DDD (``closes``,
        design 2026-11-30-cdf-gaps-out-of-ddd §2.6) still carries the key: it is
        dropped, so the event stays valid."""
        if isinstance(data, dict) and ("follow_up" in data or "closes" in data):
            data = {k: v for k, v in data.items() if k not in ("follow_up", "closes")}
        return data

    @model_validator(mode="after")
    def _one_relation(self):
        if self.same and self.adds:
            raise ValueError("same and adds exclude each other")
        return self

    @model_validator(mode="after")
    def _impact_or_outcome(self):
        if not (self.impact or self.outcome):
            raise ValueError("event needs impact or outcome")
        return self


#: why a todo unit's work was left (design 2026-12-24-todo-admission-and-close-judge §6);
#: optional and read by nothing since no ToDo is made from a todo unit (writer ``todo_off``)
LeftBecause = Literal["scope", "capability", "review_cap", "waits_on", "needs_person"]


class TodoUnit(_Unit):
    """Work the producing agent, at the end of its work and in its context, decided to
    leave for later (design 2026-11-30-cdf-gaps-out-of-ddd §2.1): one piece of work of
    one Brain. Never a release step and never a state of the moment. Never reinforced.

    The CDF writer makes no ToDo from it and hands its work nowhere: it ends rejected
    ``todo_off`` (a ToDo is made only when the person asks for one, the person's rule of
    2026-12-24). ``left_because``, ``start_when`` and ``person_reason`` may still be carried;
    nothing routes on them."""

    kind: Literal["todo"] = "todo"
    scope: Scope
    title: str = Field(min_length=1, max_length=TODO_TITLE_MAX)
    # what is to be done and why it is not done yet: a reader needs no session for it
    what: str = Field(min_length=1, max_length=TODO_TEXT_MAX)
    # the first concrete step (a ToDo's linked_context carries one, schemas.todo)
    next_step: str = Field(min_length=1, max_length=TODO_TEXT_MAX)
    # what counts as done: what the close judge checks a claim against
    acceptance: str = Field(min_length=1, max_length=TODO_TEXT_MAX)
    left_because: LeftBecause | None = None
    priority: Literal["high", "medium", "low"]
    priority_reason: str = Field(min_length=1, max_length=500)
    # the start condition as JSON text (a flat field: the structured-output schema carries
    # no nested objects)
    start_when: str | None = Field(default=None, max_length=1000)
    person_reason: Literal["intent", "irreversible", "privacy", "account"] | None = None
    why: str | None = Field(default=None, max_length=TODO_TEXT_MAX)
    # the open CDF ToDo this is the same work as (a run's report, from open_todos)
    same: str | None = Field(default=None, pattern=TODO_ID)

    @model_validator(mode="after")
    def _project(self):
        if not str(self.scope or "").startswith("project:"):
            raise ValueError('a todo is the work of one Brain: scope "project:<name>"')
        return self


class ReferenceUnit(_Unit):
    """A self-contained document for Knowledge/ (§5.12)."""

    kind: Literal["reference"] = "reference"
    reference_kind: ReferenceKind
    scope: Scope | None = None
    title: str = Field(min_length=1)
    summary: str = Field(min_length=1)  # one complete sentence, never sliced
    body: str = Field(min_length=1)  # for kind=link: why it is worth keeping, what it covers
    ontology_types: list[CognitionType] = Field(default_factory=list)
    # External / internet provenance (§5.12 外部链接). Required for kind=link; for any other
    # kind it records where fetched content came from.
    source_url: str | None = None
    retrieved_at: str | None = None
    content_hash: str | None = None  # of what was read at retrieved_at, if fetched

    @model_validator(mode="after")
    def _link(self):
        if self.source_url is not None:
            from urllib.parse import urlsplit
            parts = urlsplit(self.source_url)
            if parts.scheme != "https" or not parts.netloc or parts.username or parts.password:
                raise ValueError("source_url must be https with a host and no credentials")
        if self.reference_kind == "link" and not self.source_url:
            raise ValueError("link needs source_url")
        return self


SourceUnit: TypeAlias = Annotated[
    CognitionUnit | EventUnit | TodoUnit | ReferenceUnit, Field(discriminator="kind")]
SOURCE_UNIT = TypeAdapter(SourceUnit)

# First principle: these fields are never truncated, regex-stripped or line-folded.
SEMANTIC_FIELDS: dict[str, tuple[str, ...]] = {
    "cognition": ("title", "what", "how", "why", "applicability", "rejected_alternatives"),
    "event": ("title", "what", "impact", "outcome"),
    "todo": ("title", "what", "why", "next_step", "acceptance", "priority_reason"),
    "reference": ("title", "summary", "body", "source_url"),
}

# ── card 1 v2 answers (re-check) ──────────────────────────────────────────────
# TIMELINE is read when the work looks back (retros, "when and why did this change"); only
# its month summaries reach the prompt (memory_injection.select_timeline), and they are
# drawn from the events. So an event is one of the charter's three kinds (SWARMAI.md, the
# context-file table: a decision and why, a milestone, an incident and how it was
# resolved), led by what it is, one per piece of work. The CDF judge found the timeline's
# dominant miss was the construction log: a defect found and fixed in the same session, a
# sync or rebuild, a rollup of where things stand; SAME_WORK_STEP says so where the agent
# extracts. "A deliverable the user asked for landed" once counted as a milestone: every
# session delivers one, so a month recorded over 300 events, nearly all features already
# in the version history. The second miss was the same work recorded again by each session that
# touched it (designed, approved, landed, verified, each its own event): LATER_STEP says
# such a step is ``adds`` to the event already recorded, which the decision step resolves
# to that event (not written again); it applies where recorded events are shown (the
# session review's relations turn, a run's report), so a door shown none records the work
# as before. Stated by both extraction prompts (extract_llm, s7_review) and the run's
# REFLECT report (``pipeline-v1 events`` returns it as event_rule). The standard is what
# the extractor reads: nothing checks an event against it.
SAME_WORK_STEP = ("A step begun and finished within the same piece of work is not an event, "
                  "however much effort it took: a defect found and fixed while the work was "
                  "built (a layout bug, a failing test, a review finding), a sync, copy or "
                  "rebuild, a rollup of where things stand. It records what was done, not "
                  "what a later session needs, and belongs to the one event of what the work "
                  "delivered, or to none. A defect is an incident only when it reached beyond "
                  "the work in progress: a person using the product, a running system, "
                  "stored data.")
LATER_STEP = ("When the recorded events are shown and one of them records the piece of work, "
              "a later step of it (it was designed, then approved, landed or verified; a "
              "follow-up of the same incident) is not a new event, whichever conversation "
              "recorded the first: declare it adds to that event, which stays the one record "
              "of that work.")
EVENT_RULE = ("An event is recorded only when a session a month later, looking back at when and "
              "why something changed, would still need it, and it is one of three things: a "
              "decision or change of direction (and why); a milestone, reached beyond the "
              "work itself: a release, a launch, a first use by others, a sign-off, a "
              "commitment to other people; an incident, something that went wrong beyond the "
              "work in progress, with real loss or rework (and how it was resolved). It is "
              "worded as it stands at the end, and leads with what it is: the title names "
              "the decision, milestone or "
              "incident, and the first sentence of what says what was decided, reached or "
              "went wrong, in plain words, never left inside file names, a checklist or "
              f"status detail. {SAME_WORK_STEP} {LATER_STEP} Routine operations are not "
              "events whether they succeed or fail: a build, a restart, a deploy, an "
              "install, a test run, checking a result, dispatching the next step of a plan, "
              "publishing, a minor edit, an admin action. The steps of one "
              "deliverable are one event, not one each: its notes, docs, copies, CI fixes, "
              "review rounds and design revisions belong to the event of what it delivered. "
              "An event is never a status and never work still to do: an outcome that only "
              "says where the work sits (on local main, pushed, under review, in progress, "
              "waiting for a build) is a status, so state what changed instead, or record "
              "no event. A title states what changed, never a commit subject (fix(x): ...). "
              "Work that was asked for and delivered is no milestone by itself: a feature, a "
              "fix, a page, a document or a tool that landed is already in the version "
              "history and in the day's session record. So most sessions record no event. "
              "Work left for later is a todo unit (its own kind), never an event: no ToDo is "
              "written from an event.\n")
# A conventional-commit subject: a commit type (``fix: …``, ``test(conftest): …``,
# ``release: …``) or any lowercase word with a scope (``brain(x): …``), then ``:``. The
# shape of a commit line, which git already records; an event titled so is a commit
# copied into the timeline. Reads the shape only, so it holds whatever language the rest
# of the title is in; a plain lead word (``v2: …``, ``e2e: …``) is not a commit subject.
COMMIT_SUBJECT = re.compile(
    r"^\s*(?:(?:feat|fix|docs|style|refactor|perf|test|tests|build|ci|chore|revert|release)"
    r"(?:\([^)\n]*\))?|[a-z][a-z0-9-]*\([^)\n]*\))!?:\s")


def commit_shaped(title: str | None) -> bool:
    """Whether an event *title* has the shape of a conventional-commit subject."""
    return bool(COMMIT_SUBJECT.match(title or ""))


def event_date_rule() -> str:
    """The date an event falls back to: with none in the source the model invented one
    (2025-01-01T00:00:00), which filed the event under a month of its own."""
    from datetime import datetime, timezone
    today = datetime.now(timezone.utc).date().isoformat()
    return (f"Date an event (when) from the source; when the source shows no date, use "
            f"today, {today}.\n")


# ── routing (§5.10, §5.12, §9.1) ──────────────────────────────────────────────
# Reference kinds write only to Learned / Internal / Notes, never to the public Library: a
# link is filed by its host, and nothing here can tell an intranet page from a public one.
# Reports/ and Designs/ are user deliverables, not governed.
REFERENCE_FOLDERS: dict[str, str] = {
    "learned": "Knowledge/Learned", "spec": "Knowledge/Internal", "link": "Knowledge/Internal/Links",
    "analysis": "Knowledge/Notes", "design": "Knowledge/Notes", "note": "Knowledge/Notes",
}
TIMELINE_PATH = ".context/TIMELINE.md"
# COMMON_DDD is a General Brain document (<subject>.md in one of GENERAL_BRAIN_DIRS, sectioned
# like a DDD): the home of a unit whose project does not exist (route_general). rerouted_from
# marks a unit its evidence kept out of the every-turn files (pipeline_v2._admitted).
# TODO is no file: the writer makes no ToDo from it and rejects the unit ``todo_off``
# (a ToDo is made only when the person asks for one).
StoreV2 = Literal["KNOWLEDGE", "COMMON_DDD", "STEERING", "USER", "TOOLS", "EVOLUTION", "DDD", "MEMORY",
                  "TIMELINE", "TODO"]


class DestinationV2(BaseModel):
    model_config = ConfigDict(extra="forbid")
    store: StoreV2
    relative_path: str
    section: str | None = None
    project: str | None = None
    injectable: bool = True  # False => recall-only
    rerouted_from: str | None = None  # pre-refactor decisions only (see StoreV2)


def slugify(text: str) -> str:
    """Deterministic slug (§5.10): NFKC, lower, non-alphanumeric -> '-', collapse."""
    import re
    import unicodedata
    norm = unicodedata.normalize("NFKC", text).lower()
    return re.sub(r"-{2,}", "-", re.sub(r"[^0-9a-z\u4e00-\u9fff]+", "-", norm)).strip("-")


def link_file_for(source_url: str) -> str:
    """Links are filed by canonical host (deterministic, §5.12)."""
    from urllib.parse import urlsplit
    host = (urlsplit(source_url).hostname or "").lower().rstrip(".")
    if not host:
        raise ValueError("link needs a host")
    return f"{REFERENCE_FOLDERS['link']}/{host}.md"


def snapshot_project(snapshot: object) -> str | None:
    """The project a source declared for its unit in ``project_snapshot``:
    ``explicit_project`` (S1, Hive lessons, a document's units) or ``project`` (S3,
    S4, the other S6 units)."""
    if not isinstance(snapshot, dict):
        return None
    for key in ("explicit_project", "project"):
        value = snapshot.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return None


def project_candidates(unit: object, snapshot: object) -> list[str]:
    """The projects the judge may choose for *unit*. A project the source declared
    (``snapshot_project``) is the one candidate, and the router falls back to it when the
    judge gives none. The project a session worked in (``session_project``) is only
    offered, and only to a unit its extractor scoped to a project: offered to an agent,
    user or world unit, the judge moved it into that project (A/B on 54 live units,
    2026-10-29), where sessions of other projects cannot reach it."""
    declared = snapshot_project(snapshot)
    if declared:
        return [declared]
    session = snapshot.get("session_project") if isinstance(snapshot, dict) else None
    scope = getattr(unit, "scope", None) or ""
    if isinstance(session, str) and session.strip() and scope.startswith("project:"):
        return [session.strip()]
    return []


# ── URL credentials (§5.12) ───────────────────────────────────────────────────
# PRESIGN_PARAMS / URL_CREDENTIAL_PARAMS: defined once in core.credential_patterns,
# with the redactors that read them (imported above)
_TRACKING_PREFIXES = ("utm_",)


def _is_presigned(names: set[str]) -> bool:
    return bool(names & PRESIGN_PARAMS) or {"signature", "expires"} <= names


def sanitize_source_url(url: str) -> str:
    """Return the canonical ``source_url``: presigned -> ValueError('credentialed_url');
    other credential params and tracking params dropped; lower-case scheme/host; no
    fragment; no trailing '/'. Runs before secret scanning and canonicalisation."""
    from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit
    parts = urlsplit(url)
    if parts.scheme.lower() != "https" or not parts.hostname or parts.username or parts.password:
        raise ValueError("source_url must be https with a host and no credentials")
    pairs = parse_qsl(parts.query, keep_blank_values=True)
    names = {k.lower() for k, _ in pairs}
    if _is_presigned(names):
        raise ValueError("credentialed_url")
    kept = [(k, v) for k, v in pairs
            if k.lower() not in URL_CREDENTIAL_PARAMS and not k.lower().startswith(_TRACKING_PREFIXES)]
    netloc = parts.hostname.lower() + (f":{parts.port}" if parts.port else "")
    path = parts.path.rstrip("/")
    return urlunsplit(("https", netloc, path, urlencode(kept), ""))


def semantic_urls_have_credentials(*texts: str | None) -> bool:
    """§5.12 r16.4: a URL carrying a credential param inside summary/body rejects the whole
    unit (``credentialed_url``); semantic fields are never rewritten."""
    import re
    from urllib.parse import parse_qsl, urlsplit
    for text in texts:
        for url in re.findall(r"https?://[^\s<>()\"']+", text or ""):
            names = {k.lower() for k, _ in parse_qsl(urlsplit(url).query, keep_blank_values=True)}
            if names & URL_CREDENTIAL_PARAMS or _is_presigned(names):
                return True
    return False


# ── provenance tiers (§9) ─────────────────────────────────────────────────────
# inferred: not external content, and not shown by the user's words or a measurement (an
# entry CDF wrote from the agent's own reading); a unit citing it is at most inferred
# and is not external because of it (cdf-fixing-spec C1)
RootTrust = Literal["user", "measured", "inferred", "external"]
ROOT_TRUST_ORDER: dict[str, int] = {"external": 0, "inferred": 1, "measured": 2, "user": 3}
EvidenceRootKind = Literal[
    "user_message", "human_answer", "measured_field", "corpus_unit", "agent_document",
    "run_finding", "run_validation", "commit", "file_revision", "tool_text", "web_document",
    "metric_window", "channel_message",
    # on a Hive, the answer of the agent that dispatched the run (never the person's)
    "host_answer",
]

# ── sources (§5.2) ────────────────────────────────────────────────────────────
SourceId = Literal["S0", "S1", "S2", "S3", "S4", "S5", "S6", "S7"]  # S0 = system summaries (scheduled lane)
SOURCES_V2: dict[str, dict] = {
    # S0 writes TIMELINE month summaries only. Its candidates use the scheduled lane: the
    # inbox admits only immediate/session/run/scheduled/maintenance, and a lane of its own
    # was refused there, so no summary was ever stored.
    "S0": {"name": "system_summary", "lane": "scheduled"},
    "S1": {"name": "user_directive", "lane": "immediate"},
    "S2": {"name": "session", "lane": "session"},
    "S3": {"name": "run", "lane": "run"},
    "S4": {"name": "code_change", "lane": "scheduled"},
    # S5: the cross-run metrics source was deleted (it had no producer); the id stays so
    # stored rows and the store's CHECK keep their meaning.
    "S5": {"name": "metrics", "lane": "scheduled"},
    "S6": {"name": "external", "lane": "scheduled"},
    # S7: the after-session review in a fork of the same session (2026-10-29-cdf-session-review.md)
    "S7": {"name": "session_review", "lane": "session"},
}

# S6 is every unit whose content comes from outside this machine's sessions and runs.
# Two kinds of S6 unit have their project fixed by the code that queued them, and the
# judge may not move them to another project (pipeline_v2._project_fixed_by_code):
# A Hive run's lessons (core/hive_lessons): S6 units whose source_ref starts with this.
# Their project is the run's Brain (none for the General Brain). Only these S6 units
# may be todos (pipeline_v2._is_hive_lesson).
HIVE_REF_PREFIX = "hive:"
# The units an agent extracted from workspace documents (``ingest document``,
# sources/s6_document): "document:<sha256 of the document's locator>". Their project is
# the command's --project; their evidence is the document itself, registered by the
# command. Cognition only: a document never leaves a ToDo.
DOCUMENT_REF_PREFIX = "document:"

# ── trusted passes, S1, entailment (§9.1, §9.2) ───────────────────────────────
ExtractionPass = Literal["main", "user_utterance", "human_answer", "s1", "correction"]
# A unit from a trusted pass is accepted only if EVERY evidence root is of these kinds and
# owned by the unit's session (user_message) or run (human_answer).
TRUSTED_PASS_ROOT_KINDS: dict[str, frozenset[str]] = {
    "user_utterance": frozenset({"user_message"}),
    "human_answer": frozenset({"human_answer"}),
}
S1_MAX_UNITS_PER_MESSAGE = 3


# ── deferrals (§5.10, §9.2, §7) ───────────────────────────────────────────────
# Parked: consumes no retry, never becomes failed_poison, excluded from the 24h deferred
# age gate; re-queued when the awaited thing appears; purged at 30 days (§4.4).
# missing_section waits for a heading of the file it goes to; brain_setting_up waits for
# the Brain it goes to to finish its setup (core.ddd_setup_state.holds_cdf: ready, its
# automatic resumes spent, or the unit 7 days old), so a chat's lesson never lands beside
# the first knowledge the setup is still writing (design 2026-12-07-brain-setup §3.2).
PARKED_DEFER_REASONS: frozenset[str] = frozenset({"missing_section", "brain_setting_up"})


TERMINAL_OUTCOMES = frozenset({"merged", "written", "reinforced", "rejected", "failed_poison", "expired_unprocessed"})



# ── routing: a pure function of what the extractor declared (cdf-refactor §3.1) ──

USER_KIND_FILE = {"preference": "STEERING", "profile": "USER", "environment": "TOOLS"}
# a project unit that did not say which document (an S3 run report has no topic):
# what was learned while building it is a lesson, a decision a decision, a model or
# principle of how it is built its architecture
_DEFAULT_TOPIC = {"pitfall": "lesson", "correction": "lesson", "guideline": "lesson",
                  "process": "lesson", "decision": "decision", "model": "architecture",
                  "principle": "architecture"}


#: where the ingestion files general knowledge, always: a folder that is not public
#: (core/content_level). ``Knowledge/Library`` is the library a person curates; what is there
#: a person put there, or an agent on their word, and nothing here writes to it
GENERAL_BRAIN_DIR = "Knowledge/Internal"
LIBRARY_DIR = "Knowledge/Library"
#: the General Brain's documents: where an entry is looked for
GENERAL_BRAIN_DIRS = (GENERAL_BRAIN_DIR, LIBRARY_DIR)


def is_general_document(path: str) -> bool:
    """Whether the workspace path *path* is in either folder of the General Brain."""
    return path.startswith(tuple(f"{d}/" for d in GENERAL_BRAIN_DIRS))


def general_twins(path: str) -> list[str]:
    """The documents of both folders with the name of the General Brain document *path*, itself
    first: one subject may have a document in each (a person moved it, or it was written before
    this folder), so what is looked for in one is looked for in both."""
    folder, _, name = path.rpartition("/")
    if folder not in GENERAL_BRAIN_DIRS:
        return [path]
    return [path, *(f"{d}/{name}" for d in GENERAL_BRAIN_DIRS if d != folder)]


def route_general(unit: "SourceUnit", subject: str | None) -> DestinationV2:
    """The General Brain home (design 2026-10-30-cdf-agent-decides §3 D7) of a project
    unit whose project does not exist, and of a unit its evidence keeps out of the
    every-turn files when it has no project: one document per named *subject* in
    ``GENERAL_BRAIN_DIR``, sectioned like a DDD document. Recalled with the Library, never injected. A todo has
    none: it is the work of an existing Brain (route_unit)."""
    from .contracts import DDD_MATRIX
    rel = f"{GENERAL_BRAIN_DIR}/{slugify(subject or '') or 'general'}.md"
    topic = getattr(unit, "topic", None) or _DEFAULT_TOPIC[unit.type]
    section = DDD_MATRIX[topic][unit.type][1]
    return DestinationV2(store="COMMON_DDD", relative_path=rel, section=section,
                         project=subject or None, injectable=False)


def route_unit(unit: "SourceUnit", project: str | None) -> DestinationV2:
    """Where *unit* goes, from its own declaration and the resolved *project* (the
    existing project its scope or its source named). Raises ``ValueError(reason)``."""
    from core.ddd_entry_lifecycle import MEMORY_TYPE_TO_SECTION
    from .contracts import DDD_MATRIX
    if isinstance(unit, EventUnit):
        return DestinationV2(store="TIMELINE", relative_path=TIMELINE_PATH)
    if isinstance(unit, ReferenceUnit):
        if unit.reference_kind == "link":
            if not unit.source_url:
                raise ValueError("link needs source_url")
            rel = link_file_for(unit.source_url)
        else:
            rel = REFERENCE_FOLDERS[unit.reference_kind] + "/"
        return DestinationV2(store="KNOWLEDGE", relative_path=rel, project=project, injectable=False)
    from core.ddd_paths import ddd_new_path
    if isinstance(unit, TodoUnit):
        if not project:
            raise ValueError("todo_without_project")
        return DestinationV2(store="TODO", relative_path="", project=project, injectable=False)
    scope = unit.scope
    if scope == "user":
        store = USER_KIND_FILE[unit.user_kind or "preference"]
        return DestinationV2(store=store, relative_path=f".context/{store}.md")
    if scope == "agent":
        section = "Corrections Captured" if unit.type == "correction" else "Competence Learned"
        return DestinationV2(store="EVOLUTION", relative_path=".context/EVOLUTION.md", section=section)
    if scope == "world":
        return DestinationV2(store="MEMORY", relative_path=".context/MEMORY.md",
                             section=MEMORY_TYPE_TO_SECTION[unit.type])
    if not project:
        raise ValueError("unknown_project")
    topic = unit.topic or _DEFAULT_TOPIC[unit.type]
    file_name, section = DDD_MATRIX[topic][unit.type]
    rel = ddd_new_path(Path("Projects") / project, file_name).as_posix()
    return DestinationV2(store="DDD", relative_path=rel, section=section, project=project,
                         injectable=False)
