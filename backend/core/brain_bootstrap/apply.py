"""bootstrap-apply — write a new brain's first entries, checked, never guessed.

Design docs/design/2026-10-27-new-brain-initial-ddd.md §5.4–§5.6 (phase one). The
agent reads the survey and writes ``.artifacts/bootstrap/bootstrap-entries.json`` — or,
for a brain read by several readers, each reader writes its shard's file of the reading
plan (``plan.py``, design 2026-12-07-brain-setup-systematic §3.3) and one run takes the
whole directory (``entries_dir``), where an entry is also refused when its shard does
not own its section in the plan (``_ownership``); this module decides,
deterministically, which of those entries reach the four docs.
The model judges what to write; this code owns where it goes, its shape, its evidence
and whether the doc may be touched at all.

The format below is also written for the agent, generated from the same constants
(``entry_contract()``, ``.artifacts/bootstrap/entry-contract.json``): there is no second
copy of these rules to drift.

Entry (one JSON object; unknown keys are refused, so a misspelt field is caught)::

    {"kind": "cognition", "type": "<VALID_TYPES>", "section": "<skeleton section>",
     "title": …, "what": …, "how"?, "why"?, "applicability"?,
     "rejected_alternatives"?, "sources": [ … ]}
    {"kind": "gap", "section": "What to Watch For", "title": …, "what": …,
     "why"?, "proposed_next"?, "sources"?: [ … ]}

Rules (each refusal names its reason in ``rejected.json``):
- the section is a skeleton section and admits the type (``ddd_skeleton.SECTION_TYPES``,
  CDF's routing matrix reversed); a gap goes to What to Watch For only;
- a decision has ``why`` and ``rejected_alternatives`` ("none" is an answer, empty is
  not; text, or a list of texts written joined with "; "); a pitfall has
  ``applicability``; a process has ``how``;
- every cognition entry cites at least one source, and each source is checkable:
  ``<path>[#heading|:line]`` (``<repo>:<path>…`` when the brain owns several repos) must
  be a tracked file of a repo the brain owns; ``file:<absolute path>`` an existing,
  non-secret file; ``url:<http(s) URL>``; ``user`` the person's own answer. Anything
  but ``user`` is outside content: the entry is written with ``taint:external``;
- a title of at most ``MAX_TITLE`` characters and fields of at most ``MAX_FIELD`` are
  never cut: a longer one is refused, to be split;
- the brain is ``setting-up`` (``ddd_setup_state``), and the target doc holds nothing
  but the skeleton plus entries a writer appended: this tool's, unchanged (each
  ``source:bootstrap`` entry's first line is one ``applied.json`` recorded), and CDF's
  writer's (a CDF source, ``contracts_v2.SOURCES_V2``, e.g. the after-session review's
  ``source:S7``, still its entry line with the ``cand:`` marker and its metadata line);
  removing those entries' two rendered lines leaves exactly the skeleton. A doc the
  person has written in (an entry or note of their own, changed skeleton text, an edited
  bootstrap entry) is reported and left alone.

Every refusal has a ``kind`` (``REFUSALS``): an entry is refused for its ``shape``
(fields, type, section, length — or the file's format: what a fix-and-re-run settles)
or its ``evidence`` (a source that points at nothing this brain may cite); a whole doc
for holding the person's writing (``doc``); the whole run when the brain is not setting
up (``state``).

Writes only insert, at the end of the entry's section; every existing byte, line
endings included, is kept. An entry whose rendered line is already in its section is
skipped, so a re-run is safe. ``applied.json`` (each written entry: its rendered line
and full source list) is written BEFORE the doc, so a crash in between can only leave
a recorded line that is not in the doc yet — which the next run writes — never a
written line the next run would mistake for someone else's. ``rejected.json`` holds
this run's refusals, of every file the run read (a refused run writes its reason
there too). The report also names
the PRODUCT and TECH sections still without evidence: ``need_gap`` (every section P6
will fail until it holds an entry or a gap). Nobody is asked: a section with no evidence
gets its gap, which the Brain Hub shows.

Reader of what this writes: ``ddd_entry_lifecycle.parse_entries`` (the entries), the P6
gate (content check), CDF's baseline later (``taint``). When CDF replaces this writer
(its phase B), this module's write path is deleted (design §5.5, CDF §8).
"""
from __future__ import annotations

import json
import logging
import os
import re
import tempfile
from datetime import date
from pathlib import Path
from typing import Any

from . import repo_read as rr

logger = logging.getLogger(__name__)

BOOTSTRAP_DIR = Path(".artifacts") / "bootstrap"
ENTRIES_FILE = BOOTSTRAP_DIR / "bootstrap-entries.json"
CONTRACT_FILE = BOOTSTRAP_DIR / "entry-contract.json"
APPLIED_FILE = BOOTSTRAP_DIR / "applied.json"
REJECTED_FILE = BOOTSTRAP_DIR / "rejected.json"
MAX_TITLE = 200
MAX_FIELD = 4000
MAX_ENTRIES = 500

_COGNITION_KEYS = {"kind", "type", "section", "title", "what", "how", "why",
                   "applicability", "rejected_alternatives", "sources"}
_GAP_KEYS = {"kind", "section", "title", "what", "why", "proposed_next", "sources"}
_REQUIRED = {"decision": ("why", "rejected_alternatives"), "pitfall": ("applicability",),
             "process": ("how",)}
# What each required-by-type field means (stated in the contract).
_REQUIRED_MEANING = {"why": "why it was decided", "rejected_alternatives":
                     "what was considered and not chosen ('none' is an answer, empty is not)",
                     "applicability": "when it bites (the trigger)", "how": "the command"}
# Fields every entry of a kind must have (``validate`` checks exactly these).
_KIND_REQUIRED = {"cognition": ("kind", "type", "section", "title", "what", "sources"),
                  "gap": ("kind", "section", "title", "what")}
# Fields that also take a list of texts, written joined with this separator.
_LIST_FIELDS = {"rejected_alternatives": "; "}
_ANCHOR_RE = re.compile(r"^(?P<path>[^#]+?)(?:#.+|:\d+(?:-\d+)?)?$")


SHAPE, EVIDENCE = "shape", "evidence"
# A report row can also be about a whole doc or the whole run, never fixed in the file:
DOC, STATE = "doc", "state"
REFUSALS = {
    SHAPE: "a field, type, section or length, or the file's format: fix the entries file "
           "and run bootstrap-apply again",
    EVIDENCE: "a source that points at nothing this brain may cite: cite a real one, or "
              "drop the claim",
    DOC: "the doc already holds the person's own writing: nothing was added; show them "
         "the entry and ask (never edit the entries file for it)",
    STATE: "the brain is not setting up: bootstrap writes only a newborn brain",
}


class Rejected(ValueError):
    """An entry this tool will not write; the message is the reason and ``kind`` is
    ``shape`` or ``evidence``."""

    def __init__(self, reason: str, kind: str) -> None:
        if kind not in (SHAPE, EVIDENCE):
            raise ValueError(f"unknown refusal kind {kind!r}")
        super().__init__(reason)
        self.kind = kind


# ── sources ──────────────────────────────────────────────────────────────────

def is_secret_file(path: Path) -> bool:
    """True when the absolute *path*, or the file it resolves to (a symlink's target),
    may hold credentials: ``repo_read.is_secret_path`` on the whole path, so its
    directory rules (``.ssh``, ``.aws``, ``.gnupg``, ``.docker/config.json``) apply too,
    not only its name rules."""
    return rr.is_secret_path(path.as_posix()) or rr.is_secret_path(path.resolve().as_posix())


class Evidence:
    """What a source may point at: the files of each repo, by repo name (a git repo's
    tracked files, else the walked tree — ``repo_read.list_files``)."""

    def __init__(self, roots: dict[str, Path]) -> None:
        self.repos: dict[str, set[str]] = {}
        for name, root in roots.items():
            try:
                self.repos[name] = set(rr.list_files(Path(root)))
            except Exception as exc:  # noqa: BLE001 — a repo that cannot be listed cites nothing
                logger.warning("bootstrap-apply: cannot list %s: %s", name, exc)
                self.repos[name] = set()

    @classmethod
    def for_project(cls, project_dir: Path) -> "Evidence":
        """The repos the brain owns (``survey.owned_repos``)."""
        from .survey import owned_repos
        return cls({r["name"]: Path(r["root"]) for r in owned_repos(project_dir)})

    def check(self, source: str) -> bool:
        """True when *source* is outside content (taint), False for ``user``.
        Raises Rejected when it points at nothing checkable."""
        s = source.strip()
        if s == "user":
            return False
        if s.startswith("url:"):
            if not re.match(r"^https?://\S+$", s[4:]):
                raise Rejected(f"source {s!r}: url: needs an http(s) URL", EVIDENCE)
            return True
        if s.startswith("file:"):
            try:
                p = Path(s[5:]).expanduser()
                ok = p.is_absolute() and p.is_file() and not is_secret_file(p)
            except (OSError, RuntimeError, ValueError):
                ok = False
            if not ok:
                raise Rejected(f"source {s!r}: file: needs an existing, absolute, non-secret file",
                               EVIDENCE)
            return True
        repo, rest = None, s
        head, sep, tail = s.partition(":")
        if sep and head in self.repos and "/" not in head:
            repo, rest = head, tail
        m = _ANCHOR_RE.match(rest)
        path = m.group("path") if m else ""
        candidates = [repo] if repo else [n for n, files in self.repos.items() if path in files]
        if repo and path not in self.repos.get(repo, set()):
            candidates = []
        if not candidates:
            raise Rejected(f"source {s!r}: not a tracked file of a repo this brain owns "
                           "(use <path>#heading, <repo>:<path>, file:, url: or user)", EVIDENCE)
        if len(candidates) > 1:
            raise Rejected(f"source {s!r}: in several repos ({', '.join(sorted(candidates))}); "
                           "prefix it with the repo name", EVIDENCE)
        return True


# ── one entry ────────────────────────────────────────────────────────────────

def _text(entry: dict, key: str) -> str:
    v = entry.get(key)
    if v is None:
        return ""
    if key in _LIST_FIELDS and isinstance(v, list):
        if not v or not all(isinstance(x, str) and x.strip() for x in v):
            raise Rejected(f"{key} must be text or a list of non-empty texts", SHAPE)
        v = _LIST_FIELDS[key].join(x.strip() for x in v)
    if not isinstance(v, str):
        raise Rejected(f"{key} must be text"
                       + (" or a list of texts" if key in _LIST_FIELDS else ""), SHAPE)
    v = v.strip()
    limit = MAX_TITLE if key == "title" else MAX_FIELD
    if len(v) > limit:
        raise Rejected(f"{key} is {len(v)} characters (limit {limit}); split the entry", SHAPE)
    return v


def validate(entry, evidence: Evidence) -> dict:
    """``{doc, section, render, taint, sources}`` for an entry that may be written, or
    Rejected."""
    from core.ddd_skeleton import GAP_SECTION, SECTION_TYPES, locate_section
    if not isinstance(entry, dict):
        raise Rejected("an entry must be a JSON object", SHAPE)
    kind = entry.get("kind")
    if kind not in ("cognition", "gap"):
        raise Rejected("kind must be 'cognition' or 'gap'", SHAPE)
    unknown = set(entry) - (_COGNITION_KEYS if kind == "cognition" else _GAP_KEYS)
    if unknown:
        raise Rejected(f"unknown field(s): {', '.join(sorted(unknown))}", SHAPE)
    place = locate_section(str(entry.get("section") or ""))
    if place is None:
        raise Rejected(f"section {entry.get('section')!r} is not a skeleton section", SHAPE)
    title, what = _text(entry, "title"), _text(entry, "what")
    if not title or not what:
        raise Rejected("title and what are required", SHAPE)
    sources = entry.get("sources") or []
    if not isinstance(sources, list) or not all(isinstance(s, str) and s.strip() for s in sources):
        raise Rejected("sources must be a list of non-empty strings", SHAPE)

    if kind == "gap":
        if place != GAP_SECTION:
            raise Rejected(f"a gap goes to {GAP_SECTION[1]}, not {place[1]}", SHAPE)
        # a section with no evidence yet: written as a guideline (gap is no entry type)
        render = {"type": "guideline", "title": title, "what": what, "why": _text(entry, "why")}
        nxt = _text(entry, "proposed_next")
        if nxt:
            render["what"] = f"{what} Next: {nxt}"
    else:
        etype = entry.get("type")
        if not isinstance(etype, str):
            raise Rejected("type must be text", SHAPE)
        allowed = SECTION_TYPES.get(place)
        if allowed is None:
            raise Rejected(f"{place[1]} takes no bootstrap entry"
                           + (" (gaps only)" if place == GAP_SECTION else " (the person's live state)"), SHAPE)
        if etype not in allowed:
            raise Rejected(f"type {etype!r} does not belong in {place[1]} "
                           f"(allowed: {', '.join(sorted(allowed))})", SHAPE)
        for key in _REQUIRED.get(etype, ()):
            if not _text(entry, key):
                raise Rejected(f"a {etype} needs {key}", SHAPE)
        if not sources:
            raise Rejected("a cognition entry needs at least one source", SHAPE)
        render = {"type": etype, "title": title, "what": what, "how": _text(entry, "how"),
                  "why": _text(entry, "why"), "applicability": _text(entry, "applicability"),
                  "rejected": _text(entry, "rejected_alternatives")}
    taint = any([evidence.check(s) for s in sources])
    render["sources"] = [s.strip() for s in sources]
    return {"doc": place[0], "section": place[1], "render": render,
            "taint": "external" if taint else None, "sources": render["sources"]}


def check_entry(entry, evidence: Evidence, stamp: str) -> dict:
    """``validate`` plus the rendered block (``block``): exactly what a run does to
    one entry before it is placed. Raises Rejected; the renderer's own ValueError
    (e.g. a title that is not one line) becomes a ``shape`` refusal. The eval's
    ``bootstrap_counts`` calls this too, to count the shape refusals an agent's answer
    would get from the rules that would write it."""
    from core.ddd_entry_lifecycle import render_ddd_unit
    v = validate(entry, evidence)
    try:
        v["block"] = render_ddd_unit(v["render"], date_str=stamp, source="bootstrap",
                                     taint=v["taint"])
    except Rejected:
        raise
    except ValueError as exc:  # the renderer's own shape rules (e.g. a one-line title)
        raise Rejected(str(exc), SHAPE) from exc
    return v


# ── the contract ─────────────────────────────────────────────────────────────

def _read_whole(survey: Any) -> list[dict]:
    """The documents of a survey to read in full before writing: every tier-2 and tier-3
    document, and a tier-1 document that was not inlined (over the reading budget, or
    flagged). A tier-1 document already inlined is read in the survey itself."""
    out = []
    for repo in (survey or {}).get("repos") or []:
        for d in repo.get("docs") or []:
            if not isinstance(d, dict) or not isinstance(d.get("path"), str):
                continue
            tier = d.get("tier")
            if tier in (2, 3) or (tier == 1 and not d.get("included")):
                out.append({"repo": repo.get("repo"), "path": d["path"], "tier": tier})
    return out


def entry_contract(project_dir: str | Path | None = None, *,
                   repo_names: list[str] | None = None, survey: Any = None) -> dict:
    """The entry format, for the agent that writes the entries file, and the standard it
    extracts to. The format is generated from the constants ``validate`` and the renderer
    enforce (tests hold each rule to its enforcement), so it says nothing they do not;
    ``knowledge_standard`` (core/knowledge_standard, CDF's own) is what is worth writing,
    read while writing and never checked against an entry, as are each section's
    ``take_from`` / ``not`` (ddd_skeleton.SECTION_GUIDE), the ``examples`` and
    ``read_whole`` (the documents of *survey*, or of the brain's own survey.json, to read in
    full before writing). With *project_dir* it also names the
    repos that brain owns — none means only ``file:``, ``url:`` and ``user`` can be
    cited; *repo_names* gives those names directly (the eval fixtures, whose brains are
    not bound). Written to ``CONTRACT_FILE`` by ``write_entry_contract``."""
    from core import knowledge_standard as ks
    from core.ddd_entry_lifecycle import COMMENT_MARKERS, TITLE_FORBIDDEN
    from core.ddd_skeleton import (DOCS, GAP_SECTION, GUIDE_EXAMPLES, SECTION_GUIDE,
                                   SECTION_TYPES, skeleton_sections)
    typed = {place: sorted(types) for place, types in SECTION_TYPES.items()}
    repos = None
    if project_dir is not None or repo_names is not None:
        if repo_names is None:
            from .survey import owned_repos
            repo_names = [r["name"] for r in owned_repos(Path(project_dir))]
        names = sorted(repo_names)
        repos = {"owned": names} if names else {
            "owned": [], "note": "this brain owns no repo: cite file:, url: or user"}
    sections = []
    for doc in DOCS:
        for name in skeleton_sections(doc):
            place = (doc, name)
            if place in typed:
                takes = {"cognition_types": typed[place]}
            elif place == GAP_SECTION:
                takes = {"gaps_only": True}
            else:
                takes = {"nothing": "the person's live state"}
            sections.append({"doc": doc, "section": name, **takes, **SECTION_GUIDE.get(place, {})})
    if survey is None and project_dir is not None:
        from .survey import SURVEY_REL
        try:
            survey = json.loads((Path(project_dir) / SURVEY_REL).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            survey = None
    read_whole = _read_whole(survey)
    return {
        "schema": "swarmai.bootstrap-entry-contract", "version": 1,
        "file": ENTRIES_FILE.as_posix(),
        "file_format": "one JSON document: a list of entry objects separated by commas "
                       "(or {\"entries\": [...]}); bare objects one after another (JSON "
                       f"Lines) are refused; at most {MAX_ENTRIES} entries",
        "kinds": {
            "cognition": {"fields": sorted(_COGNITION_KEYS),
                          "required": list(_KIND_REQUIRED["cognition"]),
                          "required_by_type": {t: list(keys) for t, keys in _REQUIRED.items()},
                          "meaning": dict(_REQUIRED_MEANING),
                          "type": "one of the section's cognition_types"},
            "gap": {"fields": sorted(_GAP_KEYS), "required": list(_KIND_REQUIRED["gap"]),
                    "section": GAP_SECTION[1],
                    "title_convention": "<Section>: no evidence yet — the form that marks a "
                                        "PRODUCT or TECH section as explained (need_gap)"},
        },
        "values": {
            "text": "every field is text, except sources and the list fields below",
            "lists": {k: f"text, or a list of texts (written joined with {sep!r})"
                      for k, sep in _LIST_FIELDS.items()},
            "sources": "a list of non-empty texts",
            "title": f"one line, at most {MAX_TITLE} characters, without "
                     + " or ".join(repr(x) for x in TITLE_FORBIDDEN),
            "other_fields": f"at most {MAX_FIELD} characters",
            "over_a_limit": "refused, never cut: split the entry",
            "never": "an HTML comment marker (" + ", ".join(COMMENT_MARKERS) + ") in any field",
        },
        "sources": {
            "<path>, <path>#heading, <path>:line or <path>:line-line":
                "a tracked file of a repo this brain owns",
            "<repo>:<path>": "the same, when the brain owns several repos",
            "file:<absolute path>": "an existing, non-secret file (a document the person gave)",
            "url:<http(s) URL>": "a web page",
            "user": "the person's own answer (the only source that is not outside content)",
        },
        # what is worth writing, the same standard CDF's session review extracts to
        # (core/knowledge_standard): read while writing, never checked against an entry
        "knowledge_standard": ks.sentences(),
        "sections": sections,
        "examples": GUIDE_EXAMPLES,
        **({"read_whole": read_whole} if read_whole else {}),
        "refusals": dict(REFUSALS),
        **({} if repos is None else {"repos": repos}),
    }


def write_entry_contract(project_dir: str | Path) -> Path:
    """Write ``entry_contract()`` to the brain's ``CONTRACT_FILE``; returns the path."""
    path = Path(project_dir) / CONTRACT_FILE
    _write_json(path, entry_contract(project_dir))
    return path


# ── docs ─────────────────────────────────────────────────────────────────────

def _squash(text: str) -> str:
    lines = [ln.rstrip() for ln in text.replace("\r\n", "\n").split("\n")]
    return re.sub(r"\n{2,}", "\n\n", "\n".join(lines)).strip()


# The identity marker CDF's writer ends every entry line it writes with
# (``ingestion.writer._render_ddd``): ``<!-- cand:<id>[ | project_hint:…] -->``.
_CDF_MARKER_END = re.compile(r"<!--\s*cand:[^>\n]*-->\s*$")


def _bootstrap_only(doc: str, text: str, project_name: str, written_lines: set[str]) -> bool:
    """True when *text* is the skeleton plus only entries a writer appended, unchanged
    in shape: each ``source:bootstrap`` entry's first line is one *written_lines*
    recorded (``applied.json``); each entry CDF's writer wrote (its source a CDF
    source, ``contracts_v2.SOURCES_V2``, e.g. ``source:S7`` from the after-session
    review) is still its two rendered lines, the entry line ending with the writer's
    ``<!-- cand:… -->`` marker and the metadata line right after it. Those two lines
    are removed and what is left must be the skeleton. So anything else — a note inside
    or after an entry, an edited bootstrap entry, a person's own entry (no source, or any
    other) — makes the doc someone's work. A person's edit to the words of a CDF entry
    keeps its marker and source and leaves nothing in the doc to tell it apart (the
    editor records it only in CDF's journal): such an entry is treated as CDF's."""
    from core.ddd_entry_lifecycle import is_meta_line, parse_entries
    from core.ddd_skeleton import render_skeleton
    from core.ingestion.contracts_v2 import SOURCES_V2
    lines = text.replace("\r\n", "\n").split("\n")
    drop: set[int] = set()
    for e in parse_entries("\n".join(lines)):
        if e.source == "bootstrap":
            if lines[e.line_number] not in written_lines:
                return False
        elif e.source in SOURCES_V2:
            if (e.end_line != e.line_number + 1 or not is_meta_line(lines[e.end_line])
                    or not _CDF_MARKER_END.search(lines[e.line_number])):
                return False
        else:
            continue
        drop.update((e.line_number, e.line_number + 1))
    rest = "\n".join(ln for i, ln in enumerate(lines) if i not in drop)
    return _squash(rest) == _squash(render_skeleton(doc, project_name))


def _section_span(lines: list[str], section: str) -> tuple[int, int] | None:
    """``(heading index, end index)`` of ``## section`` in *lines* (each line with its
    own ending), end = the next ``## `` heading or the end of the doc."""
    from core.ddd_skeleton import normalize_heading
    def body(ln: str) -> str:
        return ln.rstrip("\r\n")
    start = next((i for i, ln in enumerate(lines) if body(ln).startswith("## ")
                  and normalize_heading(body(ln)[3:]) == normalize_heading(section)), None)
    if start is None:
        return None
    end = next((i for i in range(start + 1, len(lines)) if body(lines[i]).startswith("## ")),
               len(lines))
    return start, end


def _append_to_section(text: str, section: str, blocks: list[str]) -> str:
    """*blocks* inserted at the end of ``## section`` (after its last non-blank line).
    Only inserts: every existing character, line endings included, is kept — the
    lines are split with their own endings and joined back unchanged."""
    nl = "\r\n" if "\r\n" in text else "\n"
    lines = text.splitlines(keepends=True)
    span = _section_span(lines, section)
    if span is None:
        raise Rejected(f"## {section} is not in the doc", SHAPE)
    start, end = span
    at = end
    while at > start + 1 and not lines[at - 1].strip():
        at -= 1
    if at > 0 and not lines[at - 1].endswith(("\n", "\r")):
        lines[at - 1] += nl          # the doc ended without a newline: end that line
    new = [nl] + [ln + nl for b in blocks for ln in b.split("\n")]
    if at < len(lines) and at == end:
        new.append(nl)               # keep a blank line before the next heading
    return "".join(lines[:at] + new + lines[at:])


def _write_atomic(path: Path, text: str) -> None:
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as fh:
            fh.write(text)
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def _write_json(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    _write_atomic(path, json.dumps(data, ensure_ascii=False, indent=1) + "\n")


# ── the run ──────────────────────────────────────────────────────────────────

def _read_entries_file(path: Path) -> tuple[list | None, str | None]:
    """``(entries, None)`` from one entries file, or ``(None, reason)`` when it is not one
    JSON document holding a list of entries."""
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        return None, (f"{path.name} is not one JSON document: {exc.msg} at line {exc.lineno}, "
                      f"column {exc.colno} (a JSON list of entries, separated by commas)")
    except (OSError, ValueError, RecursionError) as exc:   # RecursionError: nested too deep
        return None, f"cannot read {path.name}: {type(exc).__name__}"
    items = raw.get("entries") if isinstance(raw, dict) else raw
    if not isinstance(items, list):
        return None, "the file must hold a list of entries"
    return items, None


def _load_plan(project_dir: Path) -> tuple[dict[str, dict] | None, str | None]:
    """``({file name: shard}, None)`` from the reading plan (``plan.PLAN_FILE``), each
    shard with ``owned`` (its ``(doc, section)`` slots) and ``alone`` (those it owns with
    subject ``brain``), or ``(None, reason)`` when there is no plan, it is not one, or it
    is not the plan the brain's survey gives now.

    plan.json sits where the readers write, so it is not trusted as it is: the plan is
    made again from survey.json (``plan.make_plan``, with the DISTILL materials the plan
    lists) and its shards (id, output, owns) must be the ones on disk. A plan a reader
    edited, or one made from an earlier survey, refuses the run; the shards used are the
    fresh ones, whose ids and outputs ``make_plan`` keeps unique."""
    from . import plan as pl
    path = project_dir / pl.PLAN_FILE
    rel = pl.PLAN_FILE.as_posix()
    hint = "run `artifact_cli bootstrap-plan` first"
    try:
        plan = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None, f"no reading plan ({rel}): {hint}"
    except (OSError, ValueError, RecursionError) as exc:
        return None, f"cannot read {rel}: {type(exc).__name__}; {hint}"
    shards = plan.get("shards") if isinstance(plan, dict) else None
    if not isinstance(plan, dict) or plan.get("schema") != pl.SCHEMA or not isinstance(shards, list):
        return None, f"{rel} is not a reading plan; {hint}"
    materials = sorted({i["path"] for s in shards if isinstance(s, dict)
                        for i in (s.get("inputs") if isinstance(s.get("inputs"), list) else [])
                        if isinstance(i, dict) and i.get("kind") == "material"
                        and isinstance(i.get("path"), str)})
    try:
        fresh = pl.make_plan(project_dir, materials, budget=pl.SHARD_BUDGET_CHARS)
    except (pl.PlanError, OSError) as exc:
        return None, f"{rel} cannot be checked against the survey ({exc}); {hint}"

    def _key(items: list) -> list:
        return [[s.get(k) for k in ("id", "output", "owns")] if isinstance(s, dict) else s
                for s in items]

    if _key(shards) != _key(fresh["shards"]):
        return None, (f"{rel} is not the plan survey.json gives now (it was edited, or the "
                      f"survey changed since); {hint}")
    by_file: dict[str, dict] = {}
    for s in fresh["shards"]:
        by_file[Path(s["output"]).name] = {
            "id": s["id"],
            "owned": {(o["doc"], o["section"]) for o in s["owns"]},
            "alone": {(o["doc"], o["section"]) for o in s["owns"] if o["subject"] == "brain"}}
    return by_file, None


def _ownership(shard: dict, v: dict, owners: dict[tuple[str, str], list[str]]) -> str | None:
    """Why the entry *v* (``validate``'s result) may not come from *shard*, or None.

    A section is written only by a shard that owns it. What to Watch For has no owner (a
    reader writes gaps about its own inputs), but a gap whose title STARTS with a planned
    section's name as whole words ("Non-Goals: no evidence yet", and equally
    "Architecture of the loader is undocumented") marks that section as explained, the
    way ``ddd_skeleton.unexplained_sections`` reads it; so such a gap comes only from the
    shard owning that section with subject ``brain``, and a section shared by subjects
    gets its gap after the apply, from ``need_gap``. Any other gap is free."""
    from core.ddd_skeleton import GAP_SECTION, starts_with_section
    place = (v["doc"], v["section"])

    def _who(slot: tuple[str, str]) -> str:
        return ", ".join(owners.get(slot) or ["no shard"])

    if place != GAP_SECTION:
        if place in shard["owned"]:
            return None
        return (f"shard {shard['id']!r} does not own {place[0]} § {place[1]} "
                f"(owner: {_who(place)}); write only the sections your shard owns")
    named = [slot for slot in owners if starts_with_section(v["render"]["title"], slot[1])]
    if not named:
        return None
    slot = max(named, key=lambda s: (len(s[1]), s))     # the longest section name it starts with
    if slot in shard["alone"]:
        return None
    return (f"shard {shard['id']!r} may not write the gap of {slot[0]} § {slot[1]} "
            f"(owner: {_who(slot)}); a section's gap comes from the shard owning it alone, "
            "or after the apply from need_gap")


def entry_files(folder: str | Path) -> list[Path]:
    """The entries files of *folder* an ``entries_dir`` run reads: every regular
    ``*.json`` file that is not hidden (an editor's copy), by name; none when *folder*
    is not a directory. ``plan.write_plan`` names the stale ones from the same list."""
    folder = Path(folder)
    if not folder.is_dir():
        return []
    return sorted((p for p in folder.glob("*.json")
                   if p.is_file() and not p.name.startswith(".")), key=lambda p: p.name)


def apply_entries(project_dir: str | Path, entries_path: str | Path | None = None, *,
                  entries_dir: str | Path | None = None,
                  dry_run: bool = False, today: date | None = None) -> dict:
    """Validate and (unless *dry_run*) write the entries file — or, with *entries_dir*,
    every ``*.json`` file in that directory (``entry_files``: the shard files of
    ``bootstrap-plan``, read in name order), checked one entry at a time exactly as one
    file is, in ONE run with ONE ``rejected.json``. With *entries_dir* the reading plan
    (``plan.PLAN_FILE``) decides who writes what: every file must be one shard's
    ``output`` (matched by name), and an entry whose section its shard does not own is a
    ``shape`` row naming the shard and the section's owner (``_ownership``). No plan, or
    one that is not a plan, refuses the run; a file that cannot be read or is no shard's
    output refuses it too, and in a dry run is a row of ``rejected`` while the other files
    are checked. A single entries file has no plan and no ownership check. Returns the report:
    ``{status, written: {doc: n}, already_present, rejected: [{index, title, reason}],
    refused_docs: {doc: reason}, need_gap}`` (with *entries_dir*, each rejected row also
    names its ``file``); ``status`` is ``refused`` when the brain is not setting up or an
    entries file cannot be read (nothing written). ``MAX_ENTRIES`` bounds the run, all
    files together."""
    from core.ddd_paths import ddd_path
    from core.ddd_setup_state import read_setup_state
    from core.ddd_skeleton import GAP_DOCS, unexplained_sections

    if entries_path is not None and entries_dir is not None:
        raise ValueError("give an entries file or an entries directory, not both")
    project_dir = Path(project_dir)
    name = project_dir.name

    def _refuse(reason: str, kind: str = SHAPE, rows: list[dict] | None = None) -> dict:
        rows = rows or [{"index": None, "title": None, "kind": kind, "reason": reason}]
        if not dry_run:
            _write_json(project_dir / REJECTED_FILE, rows)
        return {"status": "refused", "kind": kind, "reason": reason, "rejected": rows}

    if read_setup_state(project_dir) != "setting-up":
        return _refuse("the brain is not setting up; bootstrap writes only a newborn brain", STATE)
    if not dry_run:
        write_entry_contract(project_dir)   # brains made before the contract get it here
    # (file name or None, index in that file, entry), in the order they are checked
    items: list[tuple[str | None, int, Any]] = []
    broken: list[dict] = []           # (entries_dir) files that are no list of entries
    plan_shards: dict[str, dict] = {}  # (entries_dir) file name -> its shard of the plan
    owners: dict[tuple[str, str], list[str]] = {}   # (entries_dir) slot -> owning shard ids
    if entries_dir is None:
        path = Path(entries_path) if entries_path else project_dir / ENTRIES_FILE
        one, reason = _read_entries_file(path)
        if reason:
            return _refuse(reason)
        items = [(None, i, e) for i, e in enumerate(one)]
    else:
        folder = Path(entries_dir)
        files = entry_files(folder)
        if not files:
            return _refuse(f"no entries files (*.json) in {folder}")
        loaded, reason = _load_plan(project_dir)
        if loaded is None:
            return _refuse(reason)
        plan_shards = loaded
        for f in files:
            if f.name not in plan_shards:
                broken.append({"index": None, "title": None, "kind": SHAPE, "file": f.name,
                               "reason": f"{f.name} is no shard's output in the reading plan; "
                                         "remove it, or re-run bootstrap-plan"})
                continue
            one, reason = _read_entries_file(f)
            if reason:
                broken.append({"index": None, "title": None, "kind": SHAPE,
                               "reason": reason if reason.startswith(f.name) else f"{f.name}: {reason}",
                               "file": f.name})
                continue
            items += [(f.name, i, e) for i, e in enumerate(one)]
        if broken and not dry_run:
            return _refuse(f"{len(broken)} of {len(files)} entries files cannot be read or "
                           "are no shard of the plan; nothing written", rows=broken)
        # a dry run while readers still write: the unreadable files are rows, the rest
        # is checked
        for sh in sorted(plan_shards.values(), key=lambda s: s["id"]):
            for slot in sorted(sh["owned"]):
                owners.setdefault(slot, []).append(sh["id"])
    if len(items) > MAX_ENTRIES:
        return _refuse(f"more than {MAX_ENTRIES} entries in one run")
    log_path = project_dir / APPLIED_FILE
    try:
        old_log = json.loads(log_path.read_text(encoding="utf-8"))
        old_log = old_log if isinstance(old_log, list) else []
    except (OSError, ValueError):
        old_log = []
    written_lines = {a["line"] for a in old_log if isinstance(a, dict) and isinstance(a.get("line"), str)}

    def _row(file: str | None, i: int, title, kind: str, reason: str) -> dict:
        row = {"index": i, "title": title, "kind": kind, "reason": reason}
        if file is not None:
            row["file"] = file
        return row

    evidence = Evidence.for_project(project_dir)
    stamp = (today or date.today()).isoformat()
    rejected: list[dict] = list(broken)
    by_doc: dict[str, list[tuple[str | None, int, dict]]] = {}
    for file, i, entry in items:
        try:
            v = check_entry(entry, evidence, stamp)
        except Rejected as exc:
            rejected.append(_row(file, i, (entry or {}).get("title") if isinstance(entry, dict) else None,
                                 exc.kind, str(exc)))
            continue
        if file is not None:          # entries_dir: the plan decides who writes a section
            why = _ownership(plan_shards[file], v, owners)
            if why:
                rejected.append(_row(file, i, v["render"]["title"], SHAPE, why))
                continue
        by_doc.setdefault(v["doc"], []).append((file, i, v))

    written: dict[str, int] = {}
    already = 0
    refused_docs: dict[str, str] = {}
    applied_log: list[dict] = []
    texts: dict[str, str] = {}
    for doc in sorted(by_doc):
        p = ddd_path(project_dir, doc)
        try:
            with open(p, encoding="utf-8", newline="") as fh:
                text = fh.read()
        except OSError as exc:
            refused_docs[doc] = f"unreadable: {type(exc).__name__}"
            continue
        if not _bootstrap_only(doc, text, name, written_lines):
            refused_docs[doc] = ("already holds the person's own writing (or an edited "
                                 "bootstrap entry); nothing added")
            for file, i, v in by_doc[doc]:
                rejected.append(_row(file, i, v["render"]["title"], DOC,
                                     f"{doc} already holds the person's own writing; "
                                     "not added — show it to them and ask"))
            continue
        lines = text.splitlines(keepends=True)
        sections: dict[str, list[str]] = {}
        doc_log: list[dict] = []
        for _file, _i, v in by_doc[doc]:
            first = v["block"].split("\n", 1)[0]
            span = _section_span(lines, v["section"])
            present = span and any(ln.rstrip("\r\n") == first for ln in lines[span[0]:span[1]])
            if present or any(b.split("\n", 1)[0] == first for b in sections.get(v["section"], [])):
                already += 1
                continue
            sections.setdefault(v["section"], []).append(v["block"])
            doc_log.append({"doc": doc, "section": v["section"], "title": v["render"]["title"],
                            "type": v["render"]["type"], "taint": v["taint"],
                            "sources": v["sources"], "line": first, "at": stamp})
        new = text
        for section, blocks in sections.items():
            new = _append_to_section(new, section, blocks)
        if new != text:
            written[doc] = sum(len(b) for b in sections.values())
            if not dry_run:
                # The log first: a crash before the doc write leaves a recorded line the
                # next run writes; the reverse would leave a line it calls foreign.
                applied_log.extend(doc_log)
                _write_json(log_path, old_log + applied_log)
                _write_atomic(p, new)
        texts[doc] = new

    def _doc_text(doc: str) -> str:
        if doc in texts:
            return texts[doc]
        try:
            return ddd_path(project_dir, doc).read_text(encoding="utf-8")
        except OSError:
            return ""

    improvement = _doc_text("IMPROVEMENT.md")
    unexplained = [s for doc in GAP_DOCS
                   for s in unexplained_sections(doc, _doc_text(doc), improvement)]
    report = {"status": "dry-run" if dry_run else "applied", "written": written,
              "already_present": already, "rejected": rejected, "refused_docs": refused_docs,
              "need_gap": unexplained}
    if not dry_run:
        _write_json(project_dir / REJECTED_FILE, rejected)
    return report
