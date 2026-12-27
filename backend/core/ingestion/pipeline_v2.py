"""CDF v2 unit pipeline, evidence reinforcement, and parked-unit requeueing.

The source unit is already validated and its trust is already derived when this module
runs. Design docs/design/2026-10-30-cdf-agent-decides.md: what a unit means (its type,
scope, destination, whether it is new or the same as an entry, what it replaces) is the
producing agent's declaration; this module only checks facts and routes:

- where it goes: the unit's own declaration (contracts_v2.route_unit), a project that
  does not exist going to the General Brain (route_general); a Hive lesson or a
  document's unit (S6 with a ``hive:`` or ``document:`` ref) only into the project the
  code that queued it fixed (``project_outside_brain`` otherwise);
- what it rests on (§2): the user's words (a ``user_quote`` found verbatim in a cited user
  message), a cited measurement, or external content in its own evidence
  (``cited_external``: its cited lineage holds third-party content or content whose
  origin cannot be told, ``provenance.lineage_origin``; one definition, recomputed from the
  lineage on every read, ``_resolved``). Every tool result is external trust, the
  session's own git, test and CI output included, so trust is never the question: a
  lineage known to be own work is not ``cited_external``. Every reader below reads that
  one value: the basis an entry is recorded with (``Facts.basis``, which decides its
  ``taint:external`` mark and its UNTRUSTED fence), where a unit about the agent or the
  world goes (``_home``), TIMELINE placement and declared overrides. The person's words
  carry a unit on their own only when it cites nothing but their messages; beside anything
  else they need the user check (``Facts.words_hold``).
  The every-turn files take only what this admits
  (``_admitted``); anything else is recalled on demand (``_home``): about the agent or the
  world, from the General Brain, read in every project; otherwise from the project's DDD,
  or the General Brain. A unit bound for an every-turn file on the user's words also
  passes the one model call here, ``user_check``, shown only the user's messages and the
  claim (STEERING / USER / TOOLS: the words state it; MEMORY / EVOLUTION: the claim comes
  from them): the person's words reach an every-turn file through the isolated check,
  never on the agent's own say-so. A
  project unit with the person's words passes the same check as MEMORY / EVOLUTION (design
  2026-12-01-project-agent-from-ddd §2): an entry resting on the person's words is one of
  its Brain's policies, delivered to every session, reviewer and Hive task of that Brain
  (core.project_agent_ddd), so its basis is ``user`` only when the check confirms;
- where an event goes in TIMELINE: under its month, unless it is ``cited_external``,
  which goes under "Not injected": the month summaries, the only part of TIMELINE the
  prompt carries, are drawn from the month sections;
- its declared relations (relations_v2.resolve: id and first line name one entry) and
  overrides (overrides.check). A unit resting on the person's words that is the same as an
  entry resting on less raises that entry to ``user`` when user_check grounds the entry's
  own text in the messages the unit cites (``basis_rejudge.raise_restated``; design
  2026-12-02-person-words-provenance G2): it is reinforced, never replaced;
- an exact restatement of a withdrawn entry, an event already recorded (by its key, or
  declared ``same`` as it, or ``adds`` to it when it retires nothing: a later step of
  the same work);
- a unit bound for the DDD of a Brain still being set up (``brain_setting_up``, design
  2026-12-07-brain-setup-systematic §3.2): parked, released by ``requeue_parked`` when
  the Brain turns ready (``ddd_setup_state.write_setup_state``) and by
  ``release_setup_parked`` (the CDF worker, hourly) once ``ddd_setup_state.holds_cdf``
  no longer holds it, then judged from the start;
- a ``todo`` (design 2026-11-30-cdf-gaps-out-of-ddd §2.2): only from a run's report (S3)
  or a Hive's lessons (S6 with a ``hive:`` ref), and only for an existing project; it
  goes to the writer's TODO destination, which creates the ToDo. An inbox payload of the
  retired ``gap`` kind is refused before it is validated (``gap_retired``).

It never rewrites semantic fields: it routes the original values to the writer.
"""
from __future__ import annotations

import hashlib
import json
import logging
import re
import sqlite3
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, Mapping

from pydantic import ValidationError

from . import api_v2, contracts_v2, relations_v2, withdrawn
from .contracts import Card0Answer, UnitDecision
from .contracts_v2 import (
    PARKED_DEFER_REASONS,
    snapshot_project,
    CognitionUnit,
    DestinationV2,
    EventUnit,
    ReferenceUnit,
    TodoUnit,
    SOURCE_UNIT,
    SourceUnit,
    semantic_urls_have_credentials,
)
from .worker import _json_value

logger = logging.getLogger(__name__)

_H2 = re.compile(r"^##\s+(.+?)\s*$", re.MULTILINE)


@dataclass(frozen=True)
class ReinforcementResult:
    """The deterministic claim-support outcome for one duplicate/refuting hit."""

    reinforced: bool
    novel_root_ids: tuple[str, ...]


AGENT_SELF_STORES = frozenset({"EVOLUTION", "MEMORY"})
USER_CONTEXT_STORES = frozenset({"STEERING", "USER", "TOOLS"})
#: a project's DDD: an entry resting on the person's words is a policy of its Brain
#: (core.project_agent_ddd), so a unit bound there with them passes user_check too
POLICY_STORES = frozenset({"DDD"})


def _user_texts(unit: SourceUnit, row: Any) -> list[str]:
    """The user-written text of every user message *unit* cites (the session's own,
    user-trust inputs), and for S1 the message its envelope names; none when they cannot
    be read (``read_user_texts``)."""
    return read_user_texts(unit, row) or []


def read_user_texts(unit: SourceUnit, row: Any) -> list[str] | None:
    """``_user_texts``, or None when the unit cites messages and the session store cannot
    be read (no file, a database error): a caller that records the answer for good
    (basis_rejudge) tells "could not read" from "not there"."""
    import sqlite3
    from core import session_inputs
    ids = [a[len("event:"):] for a in unit.evidence if a.startswith("event:")]
    envelope = _json_value(_get(row, "envelope"), {})
    if str(_get(row, "source_v2", "")) == "S1":
        ids += [str(e) for e in envelope.get("source_event_ids") or envelope.get("event_ids") or []]
    if not ids:
        return []
    path = session_inputs._db_path()
    if not path.exists():
        return None
    marks = ",".join("?" * len(ids))
    try:
        with sqlite3.connect(f"file:{path.resolve()}?mode=ro", uri=True, timeout=1.0) as conn:
            found = [r[0] for r in conn.execute(
                f"SELECT event_id FROM session_inputs WHERE event_id IN ({marks}) "
                "AND kind='user_message' AND trust='user'", ids)]
        # each text read back strictly: a store that cannot be read is no "not there"
        texts = [session_inputs.user_authored_text(event_id, strict=True) or ""
                 for event_id in found]
    except (OSError, sqlite3.Error):
        return None
    # only text read back (hash-checked) from session_inputs counts: nothing a payload or
    # an envelope carries is the user's words
    return [t for t in texts if t.strip()]


_QUOTE_NOISE = re.compile(r"[\s\"'`“”‘’「」『』《》]+")


def _quote_norm(text: str) -> str:
    """Comparable form for the verbatim check: NFKC, case-folded, without whitespace or
    quotation marks (an extractor writes 「」 for a straight quote, JSON-safe)."""
    import unicodedata
    return _QUOTE_NOISE.sub("", unicodedata.normalize("NFKC", text or "").casefold())


def _quote_found(quote: str | None, texts: list[str]) -> bool:
    """Whether *quote* appears verbatim (up to whitespace and quotation marks) in one
    of the cited user messages."""
    q = _quote_norm(quote or "")
    return len(q) >= 2 and any(q in _quote_norm(t) for t in texts)


@dataclass(frozen=True)
class Facts:
    """What a unit rests on (design §2), from provenance only."""

    user_words: bool        # a user_quote found verbatim in a cited user message
    measured: bool          # every root of its lineage is the person's or a measurement
    # its cited lineage holds third-party content or content of unknown origin
    # (ResolvedEvidence.cited_external, the one definition)
    cited_external: bool
    confirmed: bool = False  # user_check found the person's words carry the claim
    # every root of its lineage is a person's own words (ResolvedEvidence.person_only)
    person_only: bool = False

    @property
    def words_hold(self) -> bool:
        """The unit rests on the person's words: a verified quote, and, when the unit
        cites anything beside the person's own messages (a tool's output, the agent's own
        message, an entry), the isolated user_check's confirmation. A real but unrelated
        quote beside the agent's own output is not the person's words for its claim
        (design 2026-12-18-cdf-provenance-at-source §3)."""
        return self.user_words and (self.confirmed or self.person_only)

    @property
    def basis(self) -> str:
        """The trust an entry written from the unit is registered with (K3), which
        decides its ``taint:external`` mark and its UNTRUSTED fence: ``external`` when what
        it cites is third-party or of unknown origin (``cited_external``); a unit citing
        the session's own tool output is ``inferred``. The origin follows a tool's name and
        a Read's path (``session_inputs.third_party_tool``): what a shell command fetched
        counts as own work (the accepted residual, design 2026-12-18 §6)."""
        if self.words_hold:
            return "user"
        if self.cited_external:
            return "external"
        return "measured" if self.measured else "inferred"


def _facts(unit: SourceUnit, row: Any, resolved: Any, texts: list[str] | None = None) -> Facts:
    """The facts of *unit*'s evidence. A ``user_quote`` found verbatim in a cited user
    message is the user's words whatever else the unit cites: a session review cites the
    tool output of the work beside the person's correction. What that admits is
    ``_admitted``'s, after user_check (``confirmed``). *texts*: the cited messages, when
    the caller read them already. Every fact is read from *resolved*: no origin is judged
    here."""
    quote = getattr(unit, "user_quote", None)
    if texts is None:
        texts = _user_texts(unit, row)
    words = bool(quote) and _quote_found(quote, texts)
    return Facts(user_words=words,
                 measured=getattr(resolved, "strength", "") == "measured",
                 cited_external=bool(getattr(resolved, "cited_external", True)),
                 person_only=bool(getattr(resolved, "person_only", False)))


def _admitted(store: str, facts: Facts) -> bool:
    """§2 K1 / K2: may a unit resting on *facts* go into *store*? The user's own files
    take only the user's words; MEMORY and EVOLUTION the user's words or a measurement.
    A unit citing anything beside the person's messages gets in on the user's words only
    when user_check confirmed them (``Facts.words_hold``); a measurement is a lineage of
    the person's words and measurements only. Every other store takes it (its basis is
    recorded)."""
    if store in USER_CONTEXT_STORES:
        return facts.words_hold
    if store in AGENT_SELF_STORES:
        return facts.words_hold or facts.measured
    return True


def _get(row: Any, key: str, default: Any = None) -> Any:
    if isinstance(row, Mapping):
        return row.get(key, default)
    try:
        return row[key]
    except (KeyError, IndexError, TypeError):
        return getattr(row, key, default)


def _unit_text(unit: SourceUnit) -> str:
    """Join complete semantic fields without clipping or rewriting their contents."""
    if isinstance(unit, CognitionUnit):
        fields = (unit.title, unit.what, unit.how, unit.why, unit.applicability,
                  unit.rejected_alternatives)
    elif isinstance(unit, EventUnit):
        fields = (unit.title, unit.what, unit.impact, unit.outcome)
    elif isinstance(unit, TodoUnit):
        fields = (unit.title, unit.what, unit.why, unit.next_step)
    else:
        fields = (unit.title, unit.summary, unit.body, unit.source_url)
    return "\n".join(value for value in fields if value is not None)


def _resolved(row: Any) -> api_v2.ResolvedEvidence:
    """The evidence of the unit in *row*: its roots and lineage as its envelope recorded
    them at enqueue (immutable), its origin asked again now from that lineage
    (``provenance.lineage_origin``), never a value the envelope stored: a unit queued or
    deferred before a rule changed is judged by the rule in force. A store that cannot be
    read raises ``provenance.OriginUnreadable`` (an ``OSError``: the worker defers the unit
    and judges it again), never an origin recorded for good as one that cannot be told."""
    from .provenance import lineage_origin, lineage_person_only
    envelope = _json_value(_get(row, "envelope"), {})
    roots = tuple(_json_value(_get(row, "evidence_root_ids"), envelope.get("root_ids", [])))
    lineage = tuple(envelope.get("lineage_root_ids", roots))
    return api_v2.ResolvedEvidence(
        root_ids=roots,
        lineage_root_ids=lineage,
        strength=envelope.get("strength", envelope.get("evidence", "inferred")),
        cited_origin=lineage_origin(lineage, strict=True),
        person_only=lineage_person_only(lineage, strict=True),
        unresolved=tuple(envelope.get("unresolved", ())),
    )


def _with_relations(decision: UnitDecision, declared: dict[str, Any],
                    refused: list[dict[str, str]]) -> UnitDecision:
    """*decision* carrying the relations the agent declared: ``repeats`` (the anchor of the
    earlier correction it names) and the declarations that named no entry."""
    if refused:
        decision.version_vector["relation_refused"] = refused
    if "repeats" in declared:
        decision.version_vector["repeats"] = declared["repeats"].anchor
    return decision


def _checked(decision: UnitDecision, user_check: dict[str, Any] | None) -> UnitDecision:
    """*decision* carrying what user_check answered, when it was asked: the record says why
    the unit rests on what it does, on every outcome past the check (a caller that records
    the answer for good tells a "no" from a check that did not answer)."""
    if user_check is not None:
        decision.version_vector["user_check"] = user_check
    return decision


def _same_entry(decision: UnitDecision, entry: Any) -> UnitDecision:
    """*decision* naming the entry the unit is the same as: a reinforcement strengthens
    that entry, which may sit in another file than the unit's own destination (the
    Cognition flow view shows where it really landed)."""
    decision.version_vector["same_anchor"] = entry.anchor
    decision.version_vector["same_path"] = entry.path
    return decision


def _decision(unit_id: str, decision: str, action: str, reason: str, *,
              vectors: list[dict[str, Any]], **values: Any) -> UnitDecision:
    hashes = [str(vector.get("prompt_hash", "")) for vector in vectors]
    vector = dict(vectors[-1]) if vectors else {}
    vector["prompt_hashes"] = hashes
    if hashes:
        vector["prompt_hash"] = hashlib.sha256("".join(hashes).encode("ascii")).hexdigest()
    # model_construct takes the destination as built here, unvalidated, while keeping
    # the UnitDecision return type and serialization the worker uses.
    return UnitDecision.model_construct(
        unit_id=unit_id,
        decision=decision,
        action=action,
        reason=reason,
        version_vector=vector,
        destination=values.get("destination"),
        card0=values.get("card0"),
        reroutes=values.get("reroutes", 0),
    )


def _card0(unit: SourceUnit, row: Any) -> Card0Answer:
    """Apply v2 card 0: facts only (an empty unit, a URL carrying credentials); what a
    unit says is never matched against a pattern (design 2026-10-30-cdf-agent-decides I6)."""
    text = _unit_text(unit)
    if not text.strip():
        return Card0Answer(passed=False, reason="noisy")
    if isinstance(unit, ReferenceUnit) and semantic_urls_have_credentials(unit.summary, unit.body):
        return Card0Answer(passed=False, reason="credentialed_url")
    return Card0Answer(passed=True)


def _ddd_exists(root: Path, project: str | None) -> bool:
    if not project:
        return False
    try:
        from core.ddd_paths import ddd_path
        from core.project_registry import DDD_CANONICAL_DOCS
        return any(ddd_path(root / "Projects" / project, name).is_file()
                   for name in DDD_CANONICAL_DOCS)
    except (OSError, ValueError):
        return False


def _section_exists(root: Path, destination: DestinationV2) -> bool:
    if destination.store in {"KNOWLEDGE", "COMMON_DDD", "TIMELINE", "TODO"}:
        return True                  # no section to wait for (TODO: no file at all)
    target = root / destination.relative_path
    if not target.is_file():
        return False
    if destination.section is None:
        return True
    from .writer import product_sections
    if destination.section in product_sections(destination.store):
        return True                  # the writer adds a product-defined section itself
    headings = {" ".join(match.group(1).split())
                for match in _H2.finditer(target.read_text(encoding="utf-8"))}
    return " ".join(destination.section.split()) in headings


def _is_hive_lesson(row: Any) -> bool:
    from .contracts_v2 import HIVE_REF_PREFIX
    return (str(_get(row, "source_v2", _get(row, "source", ""))) == "S6"
            and str(_get(row, "source_ref", "")).startswith(HIVE_REF_PREFIX))


def _project_fixed_by_code(row: Any) -> bool:
    """An S6 unit whose project the code that queued it fixed: a Hive lesson (the run's
    Brain) or a document's unit (``ingest document --project``). Either lands only in
    that project, never in one its scope names instead (``project_outside_brain``).
    Only the first may be a todo (``_is_hive_lesson``)."""
    from .contracts_v2 import DOCUMENT_REF_PREFIX, HIVE_REF_PREFIX
    return (str(_get(row, "source_v2", _get(row, "source", ""))) == "S6"
            and str(_get(row, "source_ref", "")).startswith((HIVE_REF_PREFIX, DOCUMENT_REF_PREFIX)))


def _event_key(unit: EventUnit, roots: tuple[str, ...]) -> str:
    day = unit.when[:10]
    title = " ".join(unit.title.casefold().split())
    material = json.dumps([sorted(roots), day, title], ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(material.encode("utf-8")).hexdigest()


def _root_rows(conn: sqlite3.Connection) -> dict[str, tuple[str, tuple[str, ...], str]]:
    rows = conn.execute("SELECT root_id,locator,parent_root_ids,trust FROM evidence_roots").fetchall()
    return {str(row[0]): (str(row[1]), tuple(_json_value(row[2], [])), str(row[3])) for row in rows}


def _descends_from_target(root_id: str, target_anchor: str,
                          roots: dict[str, tuple[str, tuple[str, ...], str]]) -> bool:
    targets = {item for item, (locator, _, _) in roots.items() if locator == target_anchor}
    stack = [root_id]
    seen: set[str] = set()
    while stack:
        current = stack.pop()
        if current in seen:
            continue
        seen.add(current)
        if current in targets:
            return True
        row = roots.get(current)
        if row:
            stack.extend(row[1])
    return False


def reinforce_or_reject(target_anchor: str, resolved: api_v2.ResolvedEvidence, *,
                         source_unit_id: str = "", polarity: str = "support",
                         conn: sqlite3.Connection | None = None) -> ReinforcementResult:
    """Persist only independent novel roots for a qualified Cognition duplicate/refute."""
    owned = conn is None
    if conn is None:
        from .store import connect_rw
        conn = connect_rw()
    try:
        existing = {str(row[0]) for row in conn.execute(
            "SELECT root_id FROM claim_support WHERE claim_anchor=? AND inactive=0",
            (target_anchor,),
        )}
        roots = _root_rows(conn)
        novel = tuple(sorted(root_id for root_id in set(resolved.root_ids)
                             if root_id not in existing
                             and not _descends_from_target(root_id, target_anchor, roots)))
        now = __import__("datetime").datetime.now(__import__("datetime").timezone.utc).isoformat()
        weight = {"user": 1.0, "measured": 0.8, "inferred": 0.5, "external": 0.3}
        for root_id in novel:
            trust = roots.get(root_id, ("", (), "external"))[2]
            conn.execute(
                """INSERT INTO claim_support(claim_anchor,root_id,source_unit_id,weight,polarity,created_at)
                   VALUES(?,?,?,?,?,?) ON CONFLICT(claim_anchor,root_id) DO NOTHING""",
                (target_anchor, root_id, source_unit_id, weight.get(trust, 0.3), polarity, now),
            )
        conn.commit()
        return ReinforcementResult(bool(novel), novel)
    finally:
        if owned:
            conn.close()


# A "supersedes" edge only links two entries: nothing is hidden for it (an entry another one
# replaces leaves the file by a declared override, overrides.py). A unit from a model may name
# a related entry, recorded as derived_from: measured on 2026-10-30, 10 of the 16 supersedes
# edges from model judgement paired the wrong entries. No source may declare one since the
# drift-fix path (the only S4 producer of one) was removed.
_SUPERSEDES_SOURCES: frozenset[str] = frozenset()


def _check_overrides(unit, row, root, destination, corpus_project, resolved, home=None,
                     basis=None):
    """``overrides.check`` for a cognition unit that declares overrides,
    ``overrides.check_session_own`` for an event, else None. An unreadable store refuses
    every declaration (logged): nothing is retired on a guess. What decides provenance is
    where the unit's cited lineage comes from (``ResolvedEvidence.cited_origin``, of which
    ``cited_external`` is the yes/no), never its trust."""
    declared = getattr(unit, "overrides", None)
    if not isinstance(unit, (CognitionUnit, EventUnit)) or not declared:
        return None
    from . import overrides
    from .api import connect_ro
    origin = getattr(resolved, "cited_origin", "unknown")
    source = str(_get(row, "source_v2", _get(row, "source", "")))
    project = getattr(destination, "project", None) or corpus_project
    try:
        conn = connect_ro()
    except Exception:  # noqa: BLE001
        logger.warning("cdf: overrides not checked (store unreadable)", exc_info=True)
        return overrides.Checked(refused=[{"ref": d, "reason": "store_unreadable"} for d in declared])
    try:
        if isinstance(unit, EventUnit):
            return overrides.check_session_own(
                conn, workspace=Path(root), project=project, source=source, declared=declared,
                session_ref=str(_get(row, "source_ref", "") or "") or None,
                cited_origin=origin)
        return overrides.check(conn, workspace=Path(root), project=project, source=source,
                               declared=declared, new_root_ids=getattr(resolved, "root_ids", ()),
                               cited_origin=origin,
                               home=home, destination_store=getattr(destination, "store", None),
                               basis=basis,
                               destination_path=getattr(destination, "relative_path", None))
    finally:
        conn.close()


SAME_ENTRY_REFUSAL = "same_entry"
#: an event found the same as an event already recorded is not written, so it retires none
#: of the earlier events its declarations name
EVENT_NOT_WRITTEN = "event_not_written"


def _statement_home(destination, same):
    """The destination the floor of an override is judged by for a unit found the same as
    the entry *same*: that entry's own file, where the unit's statement lives (it is never
    written where it was routed). Its store: the context file's name for ``.context/``
    (MEMORY, EVOLUTION, ...), ``COMMON_DDD`` for the General Brain, else ``DDD``; the
    project stays the routed one (the home-project rule is the source's)."""
    path = str(same.path)
    if path.startswith(".context/"):
        store = Path(path).stem
    elif path.startswith("Knowledge/Library/"):
        store = "COMMON_DDD"
    else:
        store = "DDD"
    return destination.model_copy(update={"store": store, "relative_path": path})


def _check_same_overrides(unit, row, root, destination, corpus_project, resolved, home, *,
                          basis, same, ask: bool = True):
    """``_check_overrides`` for a cognition unit found the same as the entry *same*: the
    same rules as for a unit that is written, judged where its statement lives
    (``_statement_home``: the every-turn and General Brain floor ask whether *that* file
    may replace the target), and *same* is never one of its own targets (refused
    ``same_entry`` before any other rule: the entry the unit restates is where its
    statement lives). A unit said earlier than one of its targets is stale, as on the
    written path, where it is not written and retires nothing: every target is refused
    ``older_than_existing``. *ask*: whether a target resting on the person's words is put
    to the isolated user check now (the replay's dry run does not ask). None when it
    declares nothing."""
    from .overrides import Checked
    declared = list(getattr(unit, "overrides", None) or ())
    if not isinstance(unit, CognitionUnit) or not declared:
        return None
    # refused before the other rules, so its reason is always this one (a check of it as a
    # target would refuse it for what it rests on, or retire it)
    own = [ref for ref in declared if relations_v2.resolve(ref, [same])[0] is not None]
    rest = [ref for ref in declared if ref not in own]
    checked = Checked()
    if rest:
        checked = _check_overrides(unit.model_copy(update={"overrides": rest}), row, root,
                                   _statement_home(destination, same), corpus_project, resolved,
                                   home, basis=basis)
    checked.refused = [{"ref": ref, "reason": SAME_ENTRY_REFUSAL} for ref in own] + checked.refused
    if checked.older and checked.targets:
        checked.refused += [{"ref": a, "reason": "older_than_existing"} for a in checked.targets]
        checked.targets, checked.ask_user = [], []
    if ask and checked.ask_user:
        _ask_user_about_targets(checked, unit, row)
    return checked


def _with_overrides(decision: UnitDecision, checked) -> UnitDecision:
    """*decision* recording what its declared overrides came to: the anchors to retire
    (``overrides``, retired by ``overrides.apply``) and the refused declarations."""
    if checked is not None and checked.targets:
        decision.version_vector["overrides"] = list(checked.targets)
    if checked is not None and checked.refused:
        decision.version_vector["override_refused"] = list(checked.refused)
    return decision


def _class_basis(anchor: str) -> str:
    """What the entry *anchor* names (a class entry or a standalone correction) rests on
    (unit_basis); unknown (no record, a person's entry, an unreadable store) counts as the
    strongest, ``user``, as for an override target (overrides._target_basis)."""
    identity = anchor.rsplit("#", 1)[-1]
    if not identity.startswith("cand:"):
        return "user"
    from .api import connect_ro
    try:
        conn = connect_ro()
    except Exception:  # noqa: BLE001 -- not folded on a guess
        logger.warning("cdf: class basis not read (store unreadable): %s counts as user", anchor,
                       exc_info=True)
        return "user"
    try:
        row = conn.execute("SELECT basis FROM unit_basis WHERE unit_id=?",
                           (identity[len("cand:"):],)).fetchone()
    except sqlite3.Error:
        logger.warning("cdf: class basis not read (query failed): %s counts as user", anchor,
                       exc_info=True)
        row = None
    finally:
        conn.close()
    return str(row[0]) if row and row[0] in contracts_v2.ROOT_TRUST_ORDER else "user"


def _fold_target(entry, destination, basis: str, checked) -> str | None:
    """The anchor of the EVOLUTION entry a unit declared to add to is folded into (writer:
    one line and its number in that entry, the unit verbatim in the month's archive shard;
    design 2026-11-30-every-turn-weight ②), or None to write it as its own block: the
    target is foldable (a class entry, or a standalone correction, which becomes one:
    writer.foldable) under the unit's own section of the file it goes to; the unit retires
    nothing (an override's anchor would be a fold line); and it rests on no less than the
    target does (an entry resting on the person's words is not extended by an inference,
    as an override of it is refused, overrides.py)."""
    from .writer import foldable
    if entry is None or destination.store != "EVOLUTION":
        return None
    if entry.path != destination.relative_path or entry.section != (destination.section or ""):
        return None
    if checked is not None and checked.targets:
        return None
    if not foldable(entry.text, entry.section):
        return None
    order = contracts_v2.ROOT_TRUST_ORDER
    if order.get(basis, -1) < order[_class_basis(entry.anchor)]:
        return None
    return entry.anchor


def _ask_user_about_targets(checked, unit, row) -> None:
    """Keep a target that rests on the user's words only when the isolated user check finds
    that what the user said replaces it (decision D, extended to overrides): the unit's own
    claim being the user's words says nothing about whether they are about that entry, and
    injected text can pair a real, unrelated quote with an override."""
    from . import user_check as _check
    texts = _user_texts(unit, row)
    for anchor, text in checked.ask_user:
        old = " ".join(re.sub(r"<!--.*?-->", " ", text, flags=re.S).split())
        head = f"{_check.claim_of(unit)}\n\nThis replaces the earlier entry, which no longer holds:\n"
        room = _check.MAX_CLAIM_CHARS - len(head)
        if len(old) > room:
            # the check reads at most MAX_CLAIM_CHARS: a long entry is shown by its start
            # (title and first sentences), else it could never be retired; the check still
            # fails closed when that start is not enough to tell
            old = old[:max(0, room - 2)].rstrip() + " …"
        claim = head + old
        verdict = _check.grounds(claim, texts)
        if not verdict.holds and anchor in checked.targets:
            checked.targets.remove(anchor)
            checked.refused.append({"ref": anchor, "reason": "user_check", "detail": verdict.reason})


def _withdrawn_records() -> list:
    """The completed withdrawals (``withdrawn.records``); none when the store cannot be read,
    logged (the unit is then judged without them, as before this check existed)."""
    from .api import connect_ro
    try:
        conn = connect_ro()
    except Exception:  # noqa: BLE001 -- judged without them, said in the log
        logger.warning("cdf: withdrawn records unreadable; judging without them", exc_info=True)
        return []
    try:
        return withdrawn.records(conn)
    except Exception:  # noqa: BLE001
        logger.warning("cdf: withdrawn records unreadable; judging without them", exc_info=True)
        return []
    finally:
        conn.close()


def _relation_hints(unit: SourceUnit, source: str) -> list[dict[str, str]]:
    hint = unit.relation_hint or {}
    kind, target = hint.get("kind"), hint.get("target")
    if kind not in {"supersedes", "derived_from"} or not target:
        return []
    if kind == "supersedes" and source not in _SUPERSEDES_SOURCES:
        kind = "derived_from"
    return [{"predicate": kind, "object_anchor": str(target)}]


def _now_iso() -> str:
    """The ISO time every other writer stamps: CURRENT_TIMESTAMP ('2026-10-29 11:09')
    sorts before every ISO time of the same day, so comparisons call it hours old."""
    from datetime import datetime, timezone
    return datetime.now(timezone.utc).isoformat()


def requeue_parked(reason: str, key: str) -> int:
    """Requeue matching parked rows without consuming an attempt. *key* names what the
    units waited for: for ``missing_section`` a JSON object with the ``relative_path`` and
    ``section`` that now exist; for ``brain_setting_up`` the name of the project whose
    setup is finished. Nothing is parked in a store that does not exist yet (0)."""
    if reason not in PARKED_DEFER_REASONS:
        return 0
    from .store import connect_rw, ingestion_db_path
    if not ingestion_db_path().is_file():
        return 0
    if reason == "brain_setting_up":
        if not isinstance(key, str) or not key.strip():
            return 0
        where, params = "json_extract(destination,'$.project')=?", (key,)
    else:
        try:
            awaited = json.loads(key)
            where = ("json_extract(destination,'$.relative_path')=? AND "
                     "json_extract(destination,'$.section')=?")
            params = (str(awaited["relative_path"]), str(awaited["section"]))
        except (KeyError, TypeError, ValueError, json.JSONDecodeError):
            return 0
    conn = connect_rw()
    try:
        ids = [str(row[0]) for row in conn.execute(
            f"SELECT unit_id FROM ingestion_units WHERE state='deferred' "
            f"AND defer_reason=? AND {where}",
            (reason, *params),
        )]
        return _release_parked_ids(conn, ids)
    finally:
        conn.close()


def _release_parked_ids(conn, ids: list[str]) -> int:
    """Put the parked units *ids* back to queued (no attempt consumed), resolve their
    missing-section events, commit; how many moved."""
    if not ids:
        return 0
    marks = ",".join("?" for _ in ids)
    cursor = conn.execute(
        f"""UPDATE ingestion_units SET state='queued',defer_reason=NULL,reason=NULL,
                   next_attempt_at=NULL,updated_at=?
            WHERE unit_id IN ({marks}) AND state='deferred'""",
        (_now_iso(), *ids),
    )
    conn.execute(
        f"""UPDATE ingestion_events SET resolved=1
            WHERE kind='missing_section'
              AND json_extract(detail,'$.unit_id') IN ({marks})""",
        ids,
    )
    conn.commit()
    return cursor.rowcount


def _epoch(value: Any) -> float | None:
    """An ISO time (the inbox's ``created_at``) as epoch seconds, None when unreadable;
    a time without a zone is UTC (every writer stamps UTC)."""
    from datetime import datetime, timezone
    try:
        at = datetime.fromisoformat(str(value))
    except (TypeError, ValueError):
        return None
    if at.tzinfo is None:
        at = at.replace(tzinfo=timezone.utc)
    return at.timestamp()


def _holds_for_setup(root: Path, project: str | None, arrived: Any,
                     now: float | None = None) -> bool:
    """Whether a unit that arrived at *arrived* (ISO) and goes to *project*'s DDD waits
    for that Brain's setup (core.ddd_setup_state.holds_cdf: the one rule for parking and
    for releasing)."""
    if not project:
        return False
    from core.ddd_setup_state import holds_cdf
    return holds_cdf(root / "Projects" / project, _epoch(arrived), now)


def release_setup_parked(workspace_root: Path | str, now: float | None = None) -> int:
    """Requeue the units parked ``brain_setting_up`` that their Brain no longer holds:
    it is ready (a release at its ``write_setup_state`` that did not happen) or gone, its
    automatic resumes are spent, or the unit is 7 days old. Run by CDF's worker (its
    startup maintenance and hourly, ``IngestionWorker.run_once``)."""
    from .store import connect_rw, ingestion_db_path
    if not ingestion_db_path().is_file():
        return 0
    root = Path(workspace_root)
    conn = connect_rw()
    try:
        rows = conn.execute(
            """SELECT u.unit_id, json_extract(u.destination,'$.project'), i.created_at
               FROM ingestion_units u JOIN ingestion_inbox i ON i.id=u.candidate_id
               WHERE u.state='deferred' AND u.defer_reason='brain_setting_up'
               ORDER BY u.unit_id""").fetchall()
        ids = [str(unit_id) for unit_id, project, created in rows
               if not _holds_for_setup(root, project, created, now)]
        return _release_parked_ids(conn, ids)
    finally:
        conn.close()


def release_if_not_held(conn, unit_id: str, workspace_root: Path | str, project: str | None,
                        arrived: Any) -> bool:
    """Look at the Brain of a unit just parked ``brain_setting_up`` (the park committed)
    once more, and release the unit at once when the Brain no longer holds it. This closes
    the race with a ready written between the unit's judgment and its park: the release in
    ``write_setup_state`` queries after the file is written, so it saw the unit still
    queued; a park committed after that query reads the ready here. *conn* is the
    worker's (autocommit) connection."""
    if _holds_for_setup(Path(workspace_root), project, arrived):
        return False
    return _release_parked_ids(conn, [unit_id]) == 1


def setup_parked_count(project: str) -> int | None:
    """How many units wait for *project*'s setup to finish (Brain Hub's being-born card);
    0 with no CDF store yet, None when the store cannot be read."""
    from .store import connect_ro, ingestion_db_path
    if not ingestion_db_path().is_file():
        return 0
    try:
        conn = connect_ro()
    except (OSError, sqlite3.Error):
        return None
    try:
        return int(conn.execute(
            "SELECT COUNT(*) FROM ingestion_units WHERE state='deferred' "
            "AND defer_reason='brain_setting_up' AND json_extract(destination,'$.project')=?",
            (project,)).fetchone()[0])
    except sqlite3.Error:
        return None
    finally:
        conn.close()


def requeue_units(reason: str) -> int:
    """Give units poisoned or deferred with *reason* (``error:OSError``)
    a fresh start once its cause is fixed: queued with no attempts, the candidate pending
    again, their poison events resolved. Only exact-reason matches; returns how many
    units were requeued. A unit whose cause is still there fails or parks again."""
    from .store import connect_rw
    conn = connect_rw()
    try:
        return _requeue(conn, conn.execute(
            "SELECT unit_id,candidate_id FROM ingestion_units WHERE state IN ('failed_poison','deferred') "
            "AND reason=?",
            (reason,)).fetchall())
    finally:
        conn.close()


def requeue_error_poisons(conn) -> int:
    """At startup, give every unit an exception poisoned (it carries the error's
    fingerprint) a fresh start: the binary may now hold the fix, and without this the
    unit stays lost until someone names its reason to ``requeue_units``. A cause that is
    still there poisons it again after its few quick retries; that is the whole cost."""
    return _requeue(conn, conn.execute(
        "SELECT unit_id,candidate_id FROM ingestion_units WHERE state='failed_poison' "
        "AND error_fingerprint IS NOT NULL").fetchall())


def _requeue(conn, rows) -> int:
    """Put *rows* (unit_id, candidate_id) back to queued with no attempts, resolve their
    poison events and recompute their candidates."""
    if not rows:
        return 0
    ids = [str(row[0]) for row in rows]
    candidates = sorted({str(row[1]) for row in rows})
    marks = ",".join("?" for _ in ids)
    cursor = conn.execute(
        f"""UPDATE ingestion_units SET state='queued',reason=NULL,defer_reason=NULL,attempts=0,
                   next_attempt_at=NULL,error_class=NULL,error_fingerprint=NULL,
                   updated_at=?
            WHERE unit_id IN ({marks}) AND state IN ('failed_poison','deferred')""",
        (_now_iso(), *ids))
    conn.execute(
        f"""UPDATE ingestion_events SET resolved=1 WHERE kind='poison' AND resolved=0
              AND json_extract(detail,'$.unit_id') IN ({marks})""", ids)
    count = cursor.rowcount
    # recomputed from the units by the one aggregation the worker uses (a candidate
    # can be done or still in_progress, and the worker selects neither); it commits
    from .worker import reaggregate_candidates
    reaggregate_candidates(conn, candidates)
    return count


def requeue_missing_sections(workspace_root: Path | str, target_path: Path | str | None = None) -> int:
    """Requeue parked units whose exact target heading now exists."""
    from .store import connect_rw

    root = Path(workspace_root).resolve(strict=False)
    selected = Path(target_path).resolve(strict=False) if target_path is not None else None
    conn = connect_rw()
    try:
        rows = conn.execute(
            """SELECT destination FROM ingestion_units
               WHERE state='deferred' AND defer_reason='missing_section'
               ORDER BY unit_id"""
        ).fetchall()
    finally:
        conn.close()
    keys: list[str] = []
    for row in rows:
        value = _json_value(row[0], {})
        try:
            destination = DestinationV2.model_validate(value)
        except Exception as exc:
            logger.warning("CDF parked unit has an unreadable destination: %s", exc)
            continue
        path = (root / destination.relative_path).resolve(strict=False)
        if selected is not None and path != selected:
            continue
        if _section_exists(root, destination):
            keys.append(json.dumps({
                "relative_path": destination.relative_path,
                "section": destination.section or "",
            }, sort_keys=True))
    return sum(requeue_parked("missing_section", key) for key in dict.fromkeys(keys))


# ── refactor 2026-10-29: whoever holds the context decides ────────────────────
# Design 2026-10-29-cdf-refactor. The destination is the extractor's declaration
# (contracts_v2.route_unit); trust is the unit's own cited evidence; facts are checked,
# never what a unit says (the one model call is user_check, for the user's own words); a
# hit in another file is linked, never rewritten or hidden.

def _project_key(name: str) -> str:
    return re.sub(r"[\s_\-]+", "", name).casefold()


# what follows a project's name when a scope names a part of it ("SwarmAI/Inbox",
# "SwarmAI (CDF)", "SwarmAI: Hive", "SwarmAI - Swarm Out", "SwarmAI — Brain Hub"); a bare
# hyphen stays part of a name ("billing-service")
_PART_OF = re.compile(r"\s*(?:[/\\:(\[#>·]|\s[-–—]\s|[–—])")
_PROJECTS_PREFIX = re.compile(r"^\s*Projects\s*/\s*", re.IGNORECASE)


def _resolve_project(root: Path, name: str | None) -> str | None:
    """The existing project *name* refers to (case, spaces, - and _ ignored), or None:
    an invented name ("Hive Tab Pipeline") never becomes a new file. A name that is an
    existing project's name followed by a part of it ("SwarmAI/Inbox", "SwarmAI (CDF)",
    "Projects/SwarmAI") is that project: the scope named it, and the part is no subject
    of its own. A name that only starts with a project's letters ("Swarm Out" beside a
    project "Swarm") is not: no subsystem is guessed."""
    if not name:
        return None
    found = _existing_project(root, name)
    if found is not None:
        return found
    head = _PART_OF.split(_PROJECTS_PREFIX.sub("", name), 1)[0].strip()
    return _existing_project(root, head) if head and head != name.strip() else None


def _existing_project(root: Path, name: str) -> str | None:
    projects = root / "Projects"
    if not projects.is_dir():
        return None
    key = _project_key(name)
    # the folder's own spelling: a case-insensitive file system also opens "widget"
    matches = [folder.name for folder in sorted(projects.iterdir())
               if folder.is_dir() and _project_key(folder.name) == key]
    exact = [found for found in matches if found == name]
    for found in exact + matches:
        if _ddd_exists(root, found):
            return found
    return None


# a unit about the agent itself or about the world is read in every project, not one: the
# General Brain is recalled in every session, a project's DDD only when that project is
# the active one (live finding 2026-10-31: 118 such units sat in SwarmAI's DDD, unseen in
# every session about another project)
GENERAL_SUBJECTS = {"agent": "Agent self-knowledge", "world": "General knowledge"}


def internal_brain(root: Path, project: str | None) -> bool:
    """Whether *project*'s Brain binds a repository on an internal code host (a ``kind:
    internal`` binding, as ``ddd_bindings.classify_project`` reads it): what was learned
    there stays in that Brain, never in the General Brain, which every Hive receives
    (``brain_sync``), the cloud ones too. A ``bindings.yaml`` that exists but cannot be
    read counts as internal (fail closed; ``classify_project`` reads it as none, which is
    right for provisioning, not for keeping internal knowledge home)."""
    if not project:
        return False
    from core.ddd_bindings import load_bindings
    path = Path(root) / "Projects" / project / "bindings.yaml"
    if not path.is_file():
        return False
    try:
        doc = load_bindings(path)
    except Exception:  # noqa: BLE001 -- unreadable or malformed: kept home
        logger.warning("cdf: %s cannot be read; what %s learned stays in it", path, project,
                       exc_info=True)
        return True
    return any(binding.kind == "internal" for binding in doc.bindings)


def _home(unit: SourceUnit, destination: Any, project: str | None, subject: str | None,
          *, cited_external: bool = True, internal: bool = False) -> Any:
    """Where a unit goes that its evidence keeps out of an every-turn file: about the agent
    or the world, the General Brain under GENERAL_SUBJECTS, unless it cites external
    content or was learned in a Brain that binds an internal repository (*internal*,
    ``internal_brain``): either stays in the project it came in through, not read in every
    project nor sent to every Hive; otherwise the DDD of the project it was learned in, else
    the General Brain (recalled on demand, never injected every turn). Marked with the
    store it was declared for."""
    general = (None if cited_external or internal
               else GENERAL_SUBJECTS.get(str(getattr(unit, "scope", "") or "")))
    if general:
        return contracts_v2.route_general(unit, general).model_copy(
            update={"rerouted_from": destination.store})
    scoped = unit.model_copy(update={"scope": f"project:{project}"}) if project else unit
    try:
        home = contracts_v2.route_unit(scoped, project) if project else None
    except ValueError:
        home = None
    if home is None:
        home = contracts_v2.route_general(unit, subject)
    return home.model_copy(update={"rerouted_from": destination.store})


def _event_known(root: Path, event_key: str) -> bool:
    """Whether an event with *event_key* is already in TIMELINE or on its way there."""
    try:
        if f"event_key:{event_key}" in (root / contracts_v2.TIMELINE_PATH).read_text(encoding="utf-8"):
            return True
    except OSError:
        pass
    try:
        from .store import connect_ro
        conn = connect_ro()
    except (OSError, sqlite3.Error):
        return False
    try:
        return conn.execute(
            "SELECT 1 FROM ingestion_units WHERE state IN ('judged','writing','written') "
            "AND decision LIKE ?", (f'%"event_key": "{event_key}"%',)).fetchone() is not None
    except sqlite3.Error:
        return False
    finally:
        conn.close()


@dataclass(frozen=True)
class _Projects:
    """The projects a unit is judged against (``_unit_projects``)."""

    declared: str | None          # the project a source fixed, as given
    scope_project: str | None     # the project the unit's own scope names, as given
    session_home: str | None      # the existing project the session worked in
    project: str | None           # the existing project the unit belongs to
    wants_project: bool           # a todo or a project lesson: needs a project
    home: str | None              # the project the source fixed: overrides stay inside it

    @property
    def corpus_project(self) -> str | None:
        return self.project or self.session_home


def _unit_projects(unit: SourceUnit, row: Any, root: Path) -> _Projects:
    """The project: one a source fixed (an S3 run's Brain, a Hive lesson, a document's
    --project, S1's explicit project; the inbox's project_hint) wins for a project unit or
    todo when it exists; otherwise the unit's own scope=project:X. The project the session
    worked in is not a declaration: it is the project of a project unit that names one
    that does not exist. *home* is the project the source fixed, never the unit's own
    scope: the run's for S3, the session's for S7 (a session about one project does not
    retire another's entries)."""
    snapshot = _json_value(_get(row, "project_snapshot"), {})
    declared = _get(row, "project_hint") or snapshot_project(snapshot)
    session_project = snapshot.get("session_project") if isinstance(snapshot, dict) else None
    scope = getattr(unit, "scope", None) or ""
    scope_project = scope[len("project:"):].strip() if scope.startswith("project:") else None
    # only a todo and a project lesson need a project to have a destination; an event or a
    # reference goes where its kind says, whatever its scope names
    wants_project = isinstance(unit, TodoUnit) or (isinstance(unit, CognitionUnit) and bool(scope_project))
    session_home = _resolve_project(root, session_project)
    fixed = _resolve_project(root, declared)
    if wants_project:
        # the project the producing agent named, or none: a name that is no project goes
        # to the General Brain under that name (D7). The session's project is not
        # guessed for it — the agent was shown the projects that exist (s7_review) and
        # names one of them when that is where the unit belongs. A project the source
        # declared wins when it exists; one that does not never hides an existing
        # project the unit's own scope names (that scope is where the unit belongs).
        project = fixed or _resolve_project(root, scope_project)
    else:
        project = fixed
    return _Projects(declared=declared, scope_project=scope_project, session_home=session_home,
                     project=project, wants_project=wants_project, home=fixed or session_home)


#: the outcomes after which a unit is done with: written (or added to), reinforced,
#: rejected. A deferred unit is judged again from the start, a merged one as the unit it
#: merged into: neither records what its declared overrides came to.
TERMINAL_DECISIONS = frozenset({"write", "reinforce", "reject"})
#: the prefix of the reason a declaration is refused with when the unit's own outcome
#: retires nothing (``unit_<the decision's reason>``: ``unit_noisy``, ``unit_withdrawn``, ...)
UNIT_REFUSAL_PREFIX = "unit_"


def run_unit_v2(row: Any, workspace_root: Path | str) -> UnitDecision:
    """Decide one unit from its declaration and the facts of its evidence (module doc).

    Every terminal outcome says what each override the unit declared came to (design
    2026-12-18-cdf-provenance-at-source §7): a target to retire (``overrides``) or a
    refusal with its reason (``override_refused``). The paths that check them
    (``_check_overrides``, ``_check_same_overrides``) record their own answers; any other
    terminal exit refuses each declaration ``unit_<reason>``, since that outcome retires
    nothing. A defer records nothing: the unit is judged again."""
    return _declarations_recorded(_judge_unit(row, workspace_root), row)


def _declared_overrides(row: Any) -> list[str]:
    """The override declarations of the unit in *row*, as its payload carries them (also a
    payload no longer valid as a unit: what it declared is recorded all the same)."""
    payload = _json_value(_get(row, "payload"), {})
    refs = payload.get("overrides") if isinstance(payload, dict) else None
    if not isinstance(refs, list):
        return []
    return list(dict.fromkeys(str(ref) for ref in refs if isinstance(ref, str) and ref.strip()))


def _declarations_recorded(decision: UnitDecision, row: Any) -> UnitDecision:
    """*decision*, every declared override recorded on it when it is terminal and nothing
    about them is yet (``run_unit_v2``)."""
    if decision.decision not in TERMINAL_DECISIONS:
        return decision
    vector = decision.version_vector
    if vector.get("overrides") or vector.get("override_refused"):
        # a check ran: it answers every declaration (overrides.check, check_session_own,
        # _check_same_overrides), a target or an older one by its anchor, not its ref
        return decision
    declared = _declared_overrides(row)
    if declared:
        reason = f"{UNIT_REFUSAL_PREFIX}{decision.reason}"
        vector["override_refused"] = [{"ref": ref, "reason": reason} for ref in declared]
    return decision


def _judge_correction(unit: CognitionUnit, row: Any, root: Path, unit_id: str, resolved: Any,
                      projects: _Projects, common: dict[str, Any]) -> UnitDecision:
    """A correction (``contracts_v2.Corrects``): an entry's own text with what a merged commit
    made untrue replaced. It is written where that entry is, in its file and section, when it
    may retire it (``overrides.check_correction``), and rejected whole when it may not: beside
    the entry it would only say the same thing twice, once wrongly.

    It is never compared with other entries for being the same: most of it is the entry it
    replaces, word for word, and a correction of the reason alone changes nothing else. Only
    a text the person took out themselves stays out. It rests on the weaker of the commit
    and the old entry (both are its evidence), so what was marked external stays marked."""
    refused = "correction_refused"
    source = str(_get(row, "source_v2", _get(row, "source", "")))
    if (unit.corrects is None or source != contracts_v2.CORRECTION_SOURCE
            or _get(row, "extraction_pass") != contracts_v2.CORRECTION_PASS):
        return _decision(unit_id, "reject", "reject", "correction_source", **common)
    project = projects.project
    path, section, _identity = unit.corrects.anchor.rsplit("#", 2)
    if project:
        common["destination"] = DestinationV2(store="DDD", relative_path=path, section=section,
                                              project=project, injectable=False)
        if _holds_for_setup(root, project, _get(row, "created_at")):
            return _decision(unit_id, "defer", "defer", "brain_setting_up", **common)
    persons = [r for r in _withdrawn_records() if r.status == "withdrawn"]
    if withdrawn.restating(unit.model_dump(mode="json"), persons):
        return _decision(unit_id, "reject", "reject", "withdrawn", **common)
    from . import overrides
    from .api import connect_ro
    conn = connect_ro()             # one that cannot be read raises: judged again later
    try:
        checked = overrides.check_correction(conn, workspace=root, project=project, home=projects.home,
                                             unit=unit, root_ids=resolved.root_ids)
    finally:
        conn.close()
    if not checked.targets:
        return _with_overrides(_decision(unit_id, "reject", "reject", refused, **common), checked)
    result = _with_overrides(_decision(unit_id, "write", "add", "corrects", **common), checked)
    result.version_vector["relation_hints"] = []
    result.version_vector["basis"] = _facts(unit, row, resolved, texts=[]).basis
    return result


def _judge_unit(row: Any, workspace_root: Path | str) -> UnitDecision:
    """``run_unit_v2``'s judgment, before its declarations are recorded."""
    root = Path(workspace_root)
    unit_id = str(_get(row, "unit_id") or f"{_get(row, 'id', 'unit')}.unit")
    vectors: list[dict[str, Any]] = []
    payload = _json_value(_get(row, "payload"), {})
    if isinstance(payload, dict) and payload.get("kind") == "gap":
        # a gap left in the inbox when the kind was retired (design 2026-11-30-cdf-gaps-
        # out-of-ddd §2.1): refused once, with its reason, never retried as a malformed
        # payload. What it was (work or knowledge) only its extractor could say.
        return _decision(unit_id, "reject", "reject", "gap_retired", vectors=vectors)
    try:
        unit = SOURCE_UNIT.validate_python(payload)
    except ValidationError:
        # a payload no unit of the contract in force (an older shape): refused once, never
        # retried, its declarations recorded like any terminal outcome's (run_unit_v2)
        return _decision(unit_id, "reject", "reject", "malformed_payload", vectors=vectors)
    resolved = _resolved(row)
    card0 = _card0(unit, row)
    if not card0.passed:
        return _decision(unit_id, "reject", "reject", card0.reason, vectors=vectors, card0=card0)

    # the projects it is judged against (_unit_projects)
    projects = _unit_projects(unit, row, root)
    if isinstance(unit, CognitionUnit) and (
            unit.corrects is not None or _get(row, "extraction_pass") == contracts_v2.CORRECTION_PASS):
        return _judge_correction(unit, row, root, unit_id, resolved, projects,
                                 dict(vectors=vectors, card0=card0))
    declared, scope_project = projects.declared, projects.scope_project
    if _project_fixed_by_code(row) and scope_project and (
            not declared or _resolve_project(root, scope_project) != _resolve_project(root, declared)):
        # a Hive lesson lands only in the Brain its run used, a document's unit only in
        # the command's --project (none for the General Brain)
        return _decision(unit_id, "reject", "reject", "project_outside_brain", vectors=vectors, card0=card0)
    source = str(_get(row, "source_v2", _get(row, "source", "")))
    if isinstance(unit, TodoUnit) and not (source == "S3" or _is_hive_lesson(row)):
        # only an agent at the end of its work, in context, leaves a todo: a run's report,
        # or a Hive's run or review (they come back as S6 lessons; design §2.2)
        return _decision(unit_id, "reject", "reject", "todo_source", vectors=vectors, card0=card0)
    wants_project, session_home = projects.wants_project, projects.session_home
    subject = declared or scope_project
    project, corpus_project = projects.project, projects.corpus_project
    try:
        if wants_project and project is None and not isinstance(unit, TodoUnit):
            # no such project: the General Brain keeps it under the subject it named (D7)
            destination = contracts_v2.route_general(unit, subject)
        else:
            destination = contracts_v2.route_unit(unit, project)
    except ValueError as exc:
        return _decision(unit_id, "reject", "reject", str(exc), vectors=vectors, card0=card0)

    facts = _facts(unit, row, resolved)
    if isinstance(unit, TodoUnit):
        # a todo is no entry of any file: it has no relations to the brain's entries and
        # retires nothing. Whether it is the same as an open ToDo, and whether the ToDo
        # gate takes it, is decided by the writer when it creates the ToDo (design §2.3)
        result = _decision(unit_id, "write", "add", "new", vectors=vectors, card0=card0,
                           destination=destination)
        result.version_vector["basis"] = facts.basis
        return result
    user_check = None
    if destination.store in USER_CONTEXT_STORES | AGENT_SELF_STORES | POLICY_STORES and facts.user_words:
        # the quote is in the user's message; whether it says what the unit claims is
        # asked of a model that sees only the user's messages and the claim (decision D,
        # user_check): injected text in the session cannot reach it. The user's own files
        # need the words to state it; MEMORY and EVOLUTION need the claim to come from
        # them (an agent's lesson may generalise the correction). Not so: not the user's
        # words, so the unit goes where its other facts admit it (a measurement), else
        # to the project's DDD like any other. A unit that also cites external content
        # (tool output read in the session) is admitted on the user's words only when
        # this check confirms them (Facts.words_hold). A project unit is asked as MEMORY
        # is: confirmed, it rests on the person and is one of its Brain's policies.
        from . import user_check as _check
        ask = _check.says if destination.store in USER_CONTEXT_STORES else _check.grounds
        verdict = ask(_check.claim_of(unit), _user_texts(unit, row))
        user_check = {"holds": verdict.holds, "reason": verdict.reason, "version": _check.CHECK_VERSION}
        facts = replace(facts, confirmed=verdict.holds)
        if not verdict.holds:
            facts = replace(facts, user_words=False)
    if not _admitted(destination.store, facts):
        destination = _home(unit, destination, corpus_project, subject,
                            cited_external=facts.cited_external,
                            internal=internal_brain(root, corpus_project))
    if destination.store == "TIMELINE":
        # an event citing third-party content, or content whose origin cannot be told
        # (cited_external), is kept out of the injected month summary (writer: "Not
        # injected"); the session's own tool output is no reason to: the month summary
        # is drawn from the month's own work
        destination = destination.model_copy(update={"injectable": not facts.cited_external})
    done = dict(vectors=vectors, card0=card0, destination=destination)
    if destination.store == "DDD" and _holds_for_setup(root, destination.project,
                                                       _get(row, "created_at")):
        # the Brain is still being set up: its first knowledge is being written by the
        # setup, and a lesson written now lands beside it, said twice. The unit waits,
        # unretried, and is judged from the start once the Brain is ready, its automatic
        # resumes are spent or it is 7 days old (core.ddd_setup_state.holds_cdf), its
        # duplicate check then reading what the setup wrote (design 2026-12-07 §3.2)
        return _checked(_decision(unit_id, "defer", "defer", "brain_setting_up", **done), user_check)

    event_key = None
    if isinstance(unit, EventUnit):
        if unit.event_kind == "event" and contracts_v2.commit_shaped(unit.title):
            return _decision(unit_id, "reject", "reject", "commit_title", **done)
        event_key = _event_key(unit, resolved.root_ids)
        if _event_known(root, event_key):
            return _decision(unit_id, "reject", "reject", "already_exists", **done)

    # the entries the review was shown come from the session's project; a unit scoped to
    # another project declares against that one's too: both are in force
    entries = relations_v2.pool(root, corpus_project)
    if session_home and session_home != corpus_project:
        known = {e.anchor for e in entries}       # the every-turn files are in both pools
        entries += [e for e in relations_v2.pool(root, session_home) if e.anchor not in known]

    # what the user withdrew stays out: an exact restatement is refused. One exception: every
    # record it restates was overridden (never withdrawn by the user) and an entry in force
    # in that same file says it too: the override wrote the whole current statement and
    # carried the old text forward, so the unit is the same as that entry
    withdrawn_all = _withdrawn_records()
    carried = None
    restated_by = withdrawn.restating(unit.model_dump(mode="json"), withdrawn_all)
    if restated_by:
        if not isinstance(unit, EventUnit):
            carried = withdrawn.carried_by(unit.model_dump(mode="json"), restated_by, entries)
        if carried is None:
            return _checked(_decision(unit_id, "reject", "reject", "withdrawn", **done), user_check)

    # the relations the producing agent declared (D1): code checks only that the id and
    # the first line name one entry; a declaration that does not stands for nothing
    entries += relations_v2.withdrawn_entries(withdrawn_all)
    if isinstance(unit, EventUnit):
        # an event is the same as an event only (extraction-at-task-end E2)
        entries = relations_v2.timeline_entries(root) + [
            e for e in entries if e.path == relations_v2.TIMELINE_FILE]
    refused: list[dict[str, str]] = []
    declared_rel: dict[str, Any] = {}
    for name in ("same", "adds", "repeats"):
        ref = getattr(unit, name, None)
        if not ref:
            continue
        entry, why = relations_v2.resolve(ref, entries)
        if entry is None:
            refused.append({"relation": name, "ref": ref, "reason": why})
        else:
            declared_rel[name] = entry
    if carried is not None:
        declared_rel["same"] = carried
    for name in ("same", "adds"):
        entry = declared_rel.get(name)
        if entry is None or not entry.section.startswith("withdrawn:"):
            continue
        if entry.section[len("withdrawn:"):] in withdrawn.REFUSING:
            # the same as (or more of) what the user took out: it stays out
            return _checked(_decision(unit_id, "reject", "reject", "withdrawn", **done), user_check)
        # the same as a closed or done entry is a recurrence: written again as new
        declared_rel.pop(name)
    if "same" not in declared_rel and isinstance(unit, CognitionUnit):
        # an entry withdrawn as closed or done is history a recurrence may repeat: the
        # same text written again is new, never "already_exists" (withdrawn.REFUSING)
        known = [e for e in entries if not e.section.startswith(withdrawn.ANCHOR_PREFIX)
                 or e.section[len(withdrawn.ANCHOR_PREFIX):] in withdrawn.REFUSING]
        if destination.store == "EVOLUTION":
            # a unit folded into a class keeps only its title in the file: its text is in
            # the archive shard, and saying it again is the same unit, not a second fold
            from .writer import folded_entries
            known = known + folded_entries(root, destination.relative_path)
        again = relations_v2.restated(unit.title, unit.what, known, destination.relative_path)
        if again is not None:
            declared_rel["same"] = again              # the same text written again
    if "same" in declared_rel:
        # what was declared is kept on every outcome: a correction said again (same as the
        # earlier one) is exactly the repeat the repeat rate counts (queries.corrections)
        if isinstance(unit, CognitionUnit) and facts.basis == "user":
            # the person's words restating an entry that rests on less: the isolated check
            # is asked about that entry's own text, and the entry rests on the person when
            # it holds (design 2026-12-02-person-words-provenance G2); nothing is replaced
            from . import basis_rejudge
            basis_rejudge.raise_restated(declared_rel["same"], unit, row, unit_id)
        same = declared_rel["same"]
        # what the deciding context says this unit replaces is checked as for a unit that
        # is written, on both outcomes: the statement lives on in the entry it is the same
        # as, so the entry it replaces is retired while that one is in force
        # (overrides.apply). A unit said earlier than a target retires nothing (refused
        # older_than_existing) and its outcome stays: it adds nothing to write.
        checked = _check_same_overrides(unit, row, root, destination, corpus_project, resolved,
                                        projects.home, basis=facts.basis, same=same)
        if isinstance(unit, EventUnit) and unit.overrides:
            # an event retires an entry only once it is written (overrides.apply), and one
            # the same as an event already recorded is not: each declaration is recorded
            # as refused for that, never dropped without a trace
            from .overrides import Checked
            checked = Checked(refused=[{"ref": ref, "reason": EVENT_NOT_WRITTEN}
                                       for ref in dict.fromkeys(unit.overrides)])
        if isinstance(unit, CognitionUnit):
            support = reinforce_or_reject(same.anchor, resolved, source_unit_id=unit_id)
            if support.reinforced:
                return _checked(_with_overrides(_same_entry(_with_relations(
                    _decision(unit_id, "reinforce", "reinforce", "reinforced", **done),
                    declared_rel, refused), same), checked), user_check)
        return _checked(_with_overrides(_same_entry(_with_relations(
            _decision(unit_id, "reject", "reject", "already_exists", **done),
            declared_rel, refused), same), checked), user_check)
    # last before writing: a unit refused or already known never asks for a section
    if not _section_exists(root, destination):
        return _checked(_decision(unit_id, "defer", "defer", "missing_section", **done), user_check)
    hints = _relation_hints(unit, str(_get(row, "source_v2", _get(row, "source", ""))))
    if "adds" in declared_rel:
        hints.append({"predicate": "derived_from", "object_anchor": declared_rel["adds"].anchor})
    # what the deciding context says this unit replaces (S7 / S3 only; brain-driven §2.1),
    # inside the project the source fixed (_Projects.home)
    checked = _check_overrides(unit, row, root, destination, corpus_project, resolved, projects.home,
                               basis=facts.basis)
    if checked is not None and checked.older:
        # said earlier than a target: the unit is stale itself and retires nothing; each
        # declaration keeps the reason the check gave it (older_than_existing, or what
        # refused it before that)
        checked.refused += [{"ref": a, "reason": "older_than_existing"} for a in checked.targets]
        checked.targets, checked.ask_user = [], []
        return _checked(_with_overrides(
            _decision(unit_id, "reject", "reject", "older_than_existing", **done), checked), user_check)
    if checked is not None and checked.ask_user:
        _ask_user_about_targets(checked, unit, row)
    earlier = declared_rel.get("adds")
    if (isinstance(unit, EventUnit) and earlier is not None
            and earlier.path == relations_v2.TIMELINE_FILE
            and not (checked is not None and checked.targets)):
        # a later step of an event already recorded (designed, approved, landed, verified)
        # is that event (contracts_v2.LATER_STEP): it resolves to the earlier one and is
        # not written again. One that also retires its own session's event is written,
        # linked to the earlier one: an event retires an entry only once it is written
        # (overrides.apply). Its declarations are recorded as they were refused, so the
        # record says why nothing was retired (health check C11 counts them)
        return _with_overrides(_same_entry(_with_relations(
            _decision(unit_id, "reject", "reject", "already_exists", **done),
            declared_rel, refused), earlier), checked)
    result = _with_overrides(
        _decision(unit_id, "write", "add", "adds" if "adds" in declared_rel else "new", **done), checked)
    _with_relations(result, declared_rel, refused)
    _checked(result, user_check)
    result.version_vector["relation_hints"] = hints
    # what the entry rests on: the trust the baseline registers it with, so a unit citing
    # it later is no stronger than it; only "external" (third-party or unknown origin,
    # Facts.basis) is marked in the file and fenced when it is delivered
    result.version_vector["basis"] = facts.basis
    fold = _fold_target(declared_rel.get("adds"), destination, facts.basis, checked)
    if fold:
        result.version_vector["fold"] = fold
    if event_key:
        result.version_vector["event_key"] = event_key
    return result
