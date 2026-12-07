"""S6 document intake: the cognition units an agent extracted from workspace documents
(``ingest document``; design 2026-12-07-ready-brain-document-intake §3.1).

The agent that read the documents writes the units, each naming the ``--source`` it
came from, and declares their relations to existing entries (``same`` / ``adds``).
Everything else is fixed here, by code, never taken from the agent:

- the evidence: each document is read from the workspace and registered as a
  ``file_revision`` root (trust ``external``, locator ``<absolute path>#file``, as the
  Library inbox registers a file); a unit's ``evidence`` becomes its document's root, and
  its ``user_quote``, ``relation_hint`` and ``overrides`` are dropped, so a document's
  content never passes for the person's words and replaces nothing;
- the project: every unit is scoped to the command's project (``world`` for the General
  Brain) and queued with it as the explicit project; the ``document:`` ref makes the
  judge hold it there (``pipeline_v2._project_fixed_by_code``);
- the kind: cognition only (a document leaves no ToDo, no event, no reference).

All units and sources are checked before any row is written: one refused unit or source
refuses the whole call, and nothing is written. Once the checks pass, the documents are
registered and the units queued one by one; a store that fails or answers busy then can
leave the call partly queued (the reply says which units were not), and running the same
call again is safe: what was queued comes back ``duplicate``. What follows is the ordinary
CDF (routing, relations, restatement, taint, the writer), which also renders the document
as the entry's ``(sources: file:...)``.
"""
from __future__ import annotations

import hashlib
import logging
import sqlite3
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from core.ingestion import api_v2, contracts_v2
from core.ingestion.provenance import check_unit

logger = logging.getLogger(__name__)

EXTRACTOR_VERSION = "document-1"
# a document is read whole to register it (its hash); one larger than this is no document
# an agent read and extracted from, and reading it would only spend memory
MAX_DOCUMENT_BYTES = 20 * 1024 * 1024
# what the agent may not set on a document's unit: a document is neither the person's
# words nor a decision that replaces an entry (its evidence is overwritten with the
# document's root when it is queued)
_DROPPED = ("user_quote", "relation_hint", "overrides")


class DocumentRefused(ValueError):
    """The call is refused as a whole: nothing was registered or queued.
    ``refusals``: ``{"index", "reason"}`` for each unit (``index`` = its position in
    the units list, from 0), or ``{"source", "reason"}`` for a source."""

    def __init__(self, refusals: list[dict[str, Any]]):
        super().__init__("; ".join(f"{r.get('index', r.get('source'))}: {r['reason']}"
                                   for r in refusals))
        self.refusals = refusals


@dataclass(frozen=True)
class _Document:
    given: str          # the --source value, as given
    path: Path          # resolved, inside the workspace
    content: bytes

    @property
    def locator(self) -> str:
        return f"{self.path}#file"

    @property
    def ref(self) -> str:
        digest = hashlib.sha256(self.locator.encode("utf-8", errors="surrogatepass")).hexdigest()
        return f"{contracts_v2.DOCUMENT_REF_PREFIX}{digest}"


def _workspace() -> Path:
    from core.project_registry import get_swarmws
    return Path(get_swarmws()).expanduser().resolve()


def _read_source(given: str, workspace: Path) -> _Document | str:
    """The document *given* names (a relative path from the current directory, as the
    shell that gave it sees it), or why it may not be read: outside the workspace (a
    symlink counts by its target), missing, not a file, larger than MAX_DOCUMENT_BYTES,
    or a file that may hold credentials (``brain_bootstrap.apply.is_secret_file``)."""
    from core.brain_bootstrap.apply import is_secret_file
    raw = Path(given).expanduser()
    path = raw if raw.is_absolute() else Path.cwd() / raw
    try:
        resolved = path.resolve(strict=True)
    except (OSError, RuntimeError):
        return "does not exist"
    try:
        resolved.relative_to(workspace)
    except ValueError:
        return "is outside the workspace"
    if not resolved.is_file():
        return "is not a file"
    if is_secret_file(path) or is_secret_file(resolved):
        return "may hold credentials (a secret file)"
    try:
        if resolved.stat().st_size > MAX_DOCUMENT_BYTES:
            return f"is larger than {MAX_DOCUMENT_BYTES // (1024 * 1024)} MB"
        return _Document(given, resolved, resolved.read_bytes())
    except OSError as exc:
        return f"cannot be read ({type(exc).__name__})"


def _scope_for(project: str) -> tuple[str, dict[str, Any]]:
    from core.project_agent import GENERAL_BRAIN
    if project == GENERAL_BRAIN:
        return "world", {}
    return f"project:{project}", {"explicit_project": project}


def _check_unit(item: Any, documents: dict[str, _Document],
                scope: str) -> tuple[dict[str, Any] | None, str | None]:
    """(the unit as it will be queued, but for its evidence; None) or (None, reason):
    every check ``enqueue_unit`` makes that needs no evidence (``check_unit``), and the
    kind and scope this call allows."""
    if not isinstance(item, dict) or not isinstance(item.get("unit"), dict):
        return None, 'not an object {"source": ..., "unit": {...}}'
    source = item.get("source")
    if not isinstance(source, str) or source not in documents:
        return None, f"source {source!r} is not one of the --source values"
    unit = item["unit"]
    if unit.get("kind") != "cognition":
        return None, f"kind {unit.get('kind')!r}: a document gives cognition units only"
    if unit.get("scope") != scope:
        return None, (f"scope {unit.get('scope')!r}: a unit of this call is scoped {scope} "
                      "(project_outside_brain)")
    raw = {k: v for k, v in unit.items() if k not in _DROPPED}
    _typed, refusal = check_unit(dict(raw, evidence=["doc:pending"]))
    return (None, refusal) if refusal else (raw, None)


def _project_refusal(project: str, workspace: Path) -> str | None:
    from core.project_agent import GENERAL_BRAIN
    if project == GENERAL_BRAIN:
        return None
    if (not project or project.strip() != project or project.startswith(".")
            or "/" in project or "\\" in project):
        return f"{project!r} is not a project name"
    folder = workspace / "Projects" / project
    if folder.is_symlink() or not folder.is_dir():
        return f"no project {project!r} in the workspace"
    return None


def ingest_document(project: str, sources: list[str], items: Any) -> dict[str, Any]:
    """Queue the cognition units *items* (``[{"source": <one of sources>, "unit": {...}}]``)
    as S6, each resting on its document (module doc). Raises ``DocumentRefused`` when a
    source or a unit is refused (nothing written). Returns ``{"status": "done",
    "units": [{"index", "source", "status", "candidate_id", "detail"}]}``, ``status``
    being what ``enqueue_unit`` answered (queued, duplicate, rejected, busy), or
    ``not_queued`` for a unit the call did not reach because the store failed
    (``"status": "failed"`` and its ``detail``; the same call can be run again)."""
    workspace = _workspace()
    refusals: list[dict[str, Any]] = []
    wrong_project = _project_refusal(project, workspace)
    if wrong_project:
        refusals.append({"source": None, "reason": wrong_project})
    documents: dict[str, _Document] = {}
    for given in dict.fromkeys(sources):
        read = _read_source(given, workspace)
        if isinstance(read, str):
            refusals.append({"source": given, "reason": f"{given} {read}"})
        else:
            documents[given] = read
    if refusals:
        raise DocumentRefused(refusals)
    if not isinstance(items, list) or not items:
        raise DocumentRefused([{"index": None, "reason": "the units file holds no list of units"}])
    scope, snapshot = _scope_for(project)
    checked: list[tuple[int, _Document, dict[str, Any]]] = []
    for index, item in enumerate(items):
        raw, reason = _check_unit(item, documents, scope)
        if reason is not None:
            refusals.append({"index": index, "reason": reason})
        else:
            checked.append((index, documents[item["source"]], raw))
    if refusals:
        raise DocumentRefused(refusals)

    attempt = api_v2.ExtractionAttempt(
        source="S6", evidence_range={"external": sorted({d.ref for d in documents.values()}),
                                     "documents": sorted(str(d.path) for d in documents.values())},
        extractor_version=EXTRACTOR_VERSION, attempt_id=f"attempt:{uuid.uuid4().hex}")
    out: list[dict[str, Any]] = []
    failure: str | None = None
    try:
        roots = {doc.given: api_v2.register_root("file_revision", doc.locator, doc.content, "external")
                 for doc in documents.values()}
        read_roots = tuple(dict.fromkeys(roots.values()))
        for index, doc, raw in checked:
            typed = contracts_v2.SOURCE_UNIT.validate_python(
                {**raw, "evidence": [f"doc:{roots[doc.given]}"]})
            res = api_v2.enqueue_unit(
                "S6", doc.ref, typed, session_id=None, run_id=None, read_root_ids=read_roots,
                project_snapshot=snapshot, attempt_id=attempt.attempt_id)
            out.append({"index": index, "source": doc.given, "status": res.status,
                        "candidate_id": res.candidate_id, "detail": res.detail})
    except (sqlite3.Error, OSError) as exc:      # the store, not a unit: retry the call
        logger.warning("ingest document: the store failed (%s)", type(exc).__name__)
        failure = f"the CDF store failed ({type(exc).__name__}); run the same call again"
    finally:
        queued = sum(1 for r in out if r["status"] in ("queued", "duplicate"))
        api_v2.record_extraction_attempt(
            attempt, status="failed" if failure else ("ok" if queued else "no_unit"),
            units_emitted=queued, error=failure)
    done = {r["index"] for r in out}
    out += [{"index": index, "source": doc.given, "status": "not_queued", "candidate_id": None,
             "detail": failure} for index, doc, _raw in checked if index not in done]
    result: dict[str, Any] = {"status": "failed" if failure else "done", "units": out}
    if failure:
        result["detail"] = failure
    return result
