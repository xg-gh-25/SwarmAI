"""addressing — what a DDD holds, where, and each unit of it with one identity.

Knowledge addressing design (docs/design/2026-10-28-knowledge-addressing.md) §2.3–§2.5.
Recall pushes a bounded starting set; this module is what lets an agent find the rest
on its own and cite what it found:

- ``ddd_units(project)`` — every recall unit of a project's DDD, with its file, first
  line, section and ``unit_id``. The scope is the four canonical docs, each one's
  ``*-archive*.md``, the ``2-understanding/knowledge/`` corpus and the data-source
  asset's ``data-contract/``. ``knowledge find`` searches it and the run engine checks
  citations against it, so "can be found" and "can be cited" are the same set.
- ``ddd_map(project, size)`` — what the DDD holds, generated at the point of use (a
  run's knowledge files, an expert's handout, ``knowledge map``), never stored and
  never put in the system prompt (the 2026-08-14 hot/cold rule: no in-prompt index).
- ``find(project, query, ...)`` — whole units ranked by BM25 (the recall scorer),
  each with ``path:line`` and its id; the ones that do not fit are named.
- ``get(project, ref)`` — one unit by id or ``path:line``.
- ``projects()`` — every project and whether it has a DDD (``knowledge map --projects``).
- ``brain_root(name)`` — the Brain's dir: a project's dir, or ``Knowledge/Library`` for the
  built-in General Brain (on a Hive, the version the session's turn holds when a newer one
  was installed since: ``core.brain_versions``; ``stable_root`` is always the stable dir). Every function above takes a Brain name, so ``General`` has a unit
  table, a map and ids like a project DDD (cognition entrance design §1.3 item 6): its
  top-level ``*.md`` files, with those of ``Knowledge/Internal`` (``general_folders``), are its
  documents (the same set as CDF's ``brain_files``), the ``*.md`` files of their subfolders its corpus. ``project_root`` stays the project's dir only:
  its other callers mean a ``Projects/`` folder, and the General Brain has none (a project
  dir would let Brain CRUD act on it).

Layout comes only from ``ddd_paths`` / ``DDD_CANONICAL_DOCS``; nothing here knows a
directory name, so a layout change cannot leave it describing the old tree. Only files
inside the project dir (after resolving symlinks) are read; hidden files, ``.artifacts/``,
lock files and databases never are. Nothing here raises for a missing, partial or
unreadable DDD: what cannot be read is left out and named in ``skipped``.
"""
from __future__ import annotations

import logging
import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

logger = logging.getLogger(__name__)

MAP_FULL_BUDGET = 8000        # characters; whole lines only
SUBHEAD_OVER = 20_000         # a ## section larger than this lists its ### headings
CORPUS_MAX_FILES = 200
CORPUS_MAX_BYTES = 512 * 1024
FIND_TOP = 8
FIND_BUDGET = 12_000          # characters of unit text one find prints

_COMMENT_RE = re.compile(r"<!--.*?-->", re.S)


@dataclass
class Unit:
    path: str            # absolute path of the file
    rel: str             # path relative to the project dir
    line: int            # 1-based first line of the unit
    store: str           # doc | archive | corpus | data-contract
    doc: str             # canonical doc name (TECH.md) or the corpus file's rel path
    section: str         # the ## heading it sits under ("" before the first one)
    kind: str            # entry | block
    text: str
    id: str

    @staticmethod
    def first_line(text: str) -> str:
        first = _COMMENT_RE.sub("", text or "").strip().splitlines()
        return first[0][:160] if first else ""

    @property
    def title(self) -> str:
        return self.first_line(self.text)


@dataclass
class UnitTable:
    project: str
    root: Optional[Path]
    units: list[Unit] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)


def project_root(project: str) -> Optional[Path]:
    """The project's dir, or None for no / an unknown / an unsafe name."""
    from core.project_registry import canonical_project_name, get_projects_dir
    if not project or "/" in project or "\\" in project or project.startswith("."):
        return None
    projects_dir = get_projects_dir()
    # the folder's own spelling: "swarmai" opens SwarmAI on macOS and nothing on Linux
    base = projects_dir / canonical_project_name(project)
    if not base.is_dir() or base.is_symlink():
        return None
    try:
        if base.resolve().parent != projects_dir.resolve():
            return None
    except OSError:
        return None
    return base


def is_general(name: str) -> bool:
    from core.project_agent import is_general_name
    return is_general_name(name)


def stable_root(name: str) -> Optional[Path]:
    """The Brain's stable dir: ``Knowledge/Library`` for the General Brain (its name in any
    case), else ``project_root(name)``. None when it does not exist or is a symlink."""
    if is_general(name):
        from core.project_agent import general_brain_dir
        from core.project_registry import get_swarmws
        lib = general_brain_dir(get_swarmws())
        return lib if lib.is_dir() and not lib.is_symlink() else None
    return project_root(name)


def brain_root(name: str, session_id: Optional[str] = None) -> Optional[Path]:
    """The Brain's dir as this session reads it: on a Hive, the version its turn holds
    when a newer one was installed since (``core.brain_versions.view``; the session
    defaults to ``SWARM_APP_SESSION_ID``), else ``stable_root(name)``. None when the
    Brain does not exist."""
    root = stable_root(name)
    if root is None:
        return None
    from core import brain_versions
    from core.project_agent import GENERAL_BRAIN
    from core.project_registry import get_swarmws
    return brain_versions.view(get_swarmws(), GENERAL_BRAIN if is_general(name) else root.name, root,
                               session_id)


def _inside(path: Path, root: Path) -> bool:
    try:
        return path.resolve().is_relative_to(root.resolve())
    except OSError:
        return False


def _readable_file(path: Path, root: Path) -> bool:
    """A regular ``.md`` file inside *root*, not a symlink, with no hidden part (``.x``,
    ``.artifacts``) in its path relative to *root* after resolving -- the same rule as
    the shared lane, which refuses symlinked docs."""
    if path.suffix != ".md" or path.name.endswith(".lock") or path.is_symlink() or not path.is_file():
        return False
    try:
        rel = path.resolve().relative_to(root.resolve())
    except (OSError, ValueError):
        return False
    return not any(part.startswith(".") for part in rel.parts)


def _doc_files(root: Path) -> list[tuple[str, str, Path]]:
    """(store, doc label, path) for the canonical docs and their archives."""
    from core.ddd_paths import ddd_path
    from core.project_registry import DDD_CANONICAL_DOCS
    out: list[tuple[str, str, Path]] = []
    for doc in DDD_CANONICAL_DOCS:
        p = ddd_path(root, doc)
        if _readable_file(p, root):
            out.append(("doc", doc, p))
        stem = Path(doc).stem
        if p.parent.is_dir():
            for a in sorted(p.parent.glob(f"{stem}-archive*.md")):
                if _readable_file(a, root):
                    out.append(("archive", a.name, a))
    return out


def _tree_files(root: Path, top: Path, store: str, skipped: list[str]) -> list[tuple[str, str, Path]]:
    if not top.is_dir() or not _inside(top, root):
        return []
    out: list[tuple[str, str, Path]] = []
    files = sorted(p for p in top.rglob("*.md"))
    for p in files:
        if len(out) >= CORPUS_MAX_FILES:
            skipped.append(f"{top.relative_to(root)}: {len(files) - CORPUS_MAX_FILES} more files not read")
            break
        if not _readable_file(p, root):
            continue
        try:
            if p.stat().st_size > CORPUS_MAX_BYTES:
                skipped.append(f"{p.relative_to(root)}: larger than {CORPUS_MAX_BYTES // 1024}K, not read")
                continue
        except OSError:
            continue
        out.append((store, str(p.relative_to(root)), p))
    return out


def general_folders(root: Path) -> list[Path]:
    """The folders the General Brain is kept in: *root*, and the workspace's
    ``Knowledge/Internal`` CDF writes to (``contracts_v2``), where the workspace is the person's.
    A package a Hive received may carry those documents inside itself (``brain_sync.INTERNAL_PART``)."""
    from core.app_role import reads_own_memory
    from core.brain_sync import INTERNAL_PART
    from core.ingestion.contracts_v2 import GENERAL_BRAIN_DIR
    from core.project_registry import get_swarmws
    beside = get_swarmws() / GENERAL_BRAIN_DIR
    own = reads_own_memory() and not (root / INTERNAL_PART).is_dir()
    return [root, beside] if own and beside.is_dir() and not beside.is_symlink() else [root]


def _rel(path: Path, root: Path) -> str:
    """*path* from *root*; ``../Internal/x.md`` for the General Brain's folder beside it."""
    return os.path.relpath(path, root)


def _general_docs(root: Path) -> list[tuple[str, str, Path]]:
    """The General Brain's documents: the top-level ``*.md`` of its folders (CDF's ``brain_files``)."""
    return [("doc", p.name, p) for d in general_folders(root) for p in sorted(d.glob("*.md")) if _readable_file(p, d)]


def _general_corpus(root: Path, skipped: list[str]) -> list[tuple[str, str, Path]]:
    """The ``*.md`` files of the General Brain's subfolders (not hidden, not links)."""
    out: list[tuple[str, str, Path]] = []
    for folder in general_folders(root):
        for d in sorted(folder.iterdir()):
            if d.is_dir() and not d.is_symlink() and not d.name.startswith("."):
                out += [(store, _rel(p, root), p) for store, _doc, p in _tree_files(folder, d, "corpus", skipped)]
    return out


def _all_files(root: Path, skipped: list[str], general: bool = False) -> list[tuple[str, str, Path]]:
    if general:
        return _general_docs(root) + _general_corpus(root, skipped)
    from core.ddd_paths import data_contract_dir, ddd_path
    return (_doc_files(root)
            + _tree_files(root, ddd_path(root, "knowledge"), "corpus", skipped)
            + _tree_files(root, data_contract_dir(root), "data-contract", skipped))


_H2_RE = re.compile(r"^##\s+(.+)$")


def section_name(heading: str) -> str:
    """A ``## `` heading's name as recall reports it (``memory_index.section_name``)."""
    from core.memory_index import section_name as _name
    return _name(heading)


def _file_units(store: str, doc: str, path: Path, root: Path, text: str) -> list[Unit]:
    """The units of one file, section by section, split exactly as recall splits them:
    sections by ``memory_index.section_spans`` (the text before the first heading is a
    section named ""), each body by ``split_blocks_at``."""
    from core.ddd_entry_lifecycle import split_blocks_at, unit_id
    from core.memory_index import section_spans
    lines = text.splitlines()
    rel = _rel(path, root)
    out: list[Unit] = []
    spans = section_spans(text)
    bounds = [("", 0, spans[0][1] - 1 if spans else len(lines))] + spans
    for sec, first, end in bounds:
        body = "\n".join(lines[first:end])
        for kind, unit_text, local in split_blocks_at(body):
            if kind == "block" and all(not l.strip() or l.lstrip().startswith("#")
                                       for l in _COMMENT_RE.sub("", unit_text).splitlines()):
                continue                                  # only headings / comments
            out.append(Unit(str(path), rel, first + local + 1, store, doc, sec, kind,
                            unit_text, unit_id(unit_text)))
    return out


def ddd_units(project: str) -> UnitTable:
    """Every unit of *project*'s DDD, or of the General Brain (see the module docstring).
    Never raises."""
    root = brain_root(project)
    general = is_general(project)
    from core.project_agent import GENERAL_BRAIN
    stable = stable_root(project) if root is not None and not general else None
    name = GENERAL_BRAIN if general else (stable.name if stable is not None else project)  # its own spelling
    table = UnitTable(name, root)
    if root is None:
        return table
    for store, doc, path in _all_files(root, table.skipped, general):
        try:
            text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError) as exc:
            table.skipped.append(f"{_rel(path, root)}: unreadable ({type(exc).__name__})")
            continue
        try:
            table.units += _file_units(store, doc, path, root, text)
        except Exception as exc:  # noqa: BLE001 -- one file that fails is left out alone
            logger.warning("addressing: %s skipped", path, exc_info=True)
            table.skipped.append(f"{_rel(path, root)}: not parsed ({type(exc).__name__})")
    return table


def unit_ids(project: str) -> set[str]:
    """The ids of every unit that exists in *project*'s DDD now (archives included):
    what a citation may name besides the units recalled for it (the run engine's and the
    hook bridge's known set, knowledge addressing §2.5)."""
    return {u.id for u in ddd_units(project).units}



# ── map ─────────────────────────────────────────────────────────────────────

def _k(n: int) -> str:
    return f"{n / 1024:.0f}K" if n >= 1024 else f"{n}B"


def _sections(text: str) -> list[tuple[int, str, int, list[tuple[int, str, int]]]]:
    """(line, ## heading, size, [(line, ### heading, size)]) for one doc."""
    lines = text.splitlines()
    heads: list[tuple[int, int, str]] = []        # (index, level, title)
    fence = ""
    for i, ln in enumerate(lines):
        mark = ln.lstrip()[:3]
        if mark in ("```", "~~~") and (not fence or fence == mark):
            fence = "" if fence else mark
            continue
        if not fence and (ln.startswith("## ") or ln.startswith("### ")):
            heads.append((i, 2 if ln.startswith("## ") else 3, ln.lstrip("#").strip()))

    def size(a: int, b: int) -> int:
        return sum(len(x) + 1 for x in lines[a:b])
    out = []
    h2 = [h for h in heads if h[1] == 2]
    for j, (i, _lvl, title) in enumerate(h2):
        end = h2[j + 1][0] if j + 1 < len(h2) else len(lines)
        subs = [h for h in heads if h[1] == 3 and i < h[0] < end]
        sub_rows = []
        for m, (si, _l, st) in enumerate(subs):
            send = subs[m + 1][0] if m + 1 < len(subs) else end
            sub_rows.append((si + 1, st, size(si, send)))
        out.append((i + 1, title, size(i, end), sub_rows))
    return out


def _how_to(project: str) -> list[str]:
    return [
        "How to read it: the knowledge you were given is a starting set, not everything.",
        f'- find: "$SWARM_BACKEND_BIN" cognition find --project {project} --query "<words of your solution>"',
        "  (whole entries with path:line and an id; add --doc TECH.md to search one doc)",
        f'- get: "$SWARM_BACKEND_BIN" cognition get --project {project} <id>|<path>:<line>',
        "- or Grep -n a word in one of the files above, then Read it at that line.",
        "Never read TECH / IMPROVEMENT whole. Cite what you used by its id.",
    ]


def ddd_map(project: str, size: str = "full", budget: Optional[int] = None) -> str:
    """What *project*'s DDD holds, as text. ``full``: every doc with its ## sections
    (line, size; ### under a ## over ``SUBHEAD_OVER``), archives, the corpus files,
    governed assets, gates, capabilities. ``brief``: the root, each doc's path and
    size, and how to read it. Whole lines within *budget* (default ``MAP_FULL_BUDGET``
    for full, none for brief); the lines left out are counted with where to get them.
    The first line, the how-to lines and that count are always shown, so a budget
    smaller than they are yields just them.
    Empty string for a project with no dir. Never raises."""
    root = brain_root(project)
    if root is None:
        return ""
    try:
        return _map(project, root, size, budget)
    except Exception:  # noqa: BLE001 -- a map that cannot be made is not a run failure
        logger.warning("addressing: map of %s failed", project, exc_info=True)
        return f"DDD of project {project}: {root} (map unavailable)"


def _map(project: str, root: Path, size: str, budget: Optional[int]) -> str:
    from core.ddd_paths import CAPABILITIES_DIR, GATES_DIR, ASSETS_DIR, ddd_path
    skipped: list[str] = []
    general = is_general(project)
    if general:
        from core.project_agent import GENERAL_BRAIN
        project = GENERAL_BRAIN
    head = [f"General Brain ({project}): {', '.join(map(str, general_folders(root)))}" if general else f"DDD of project {project}: {root}"]
    rows: list[str] = []
    docs = _general_docs(root) if general else _doc_files(root)
    if not docs:
        rows.append("(no DDD documents yet)")
    for store, doc, path in docs:
        try:
            text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            rows.append(f"{path} (unreadable)")
            continue
        if store == "archive":
            rows.append(f"{path} ({_k(len(text))}, archived: decayed entries, reference only)")
            continue
        rows.append(f"{path} ({_k(len(text))}, {len(text.splitlines())} lines)")
        if size != "full":
            continue
        for line, title, n, subs in _sections(text):
            rows.append(f"  L{line} ## {title} ({_k(n)})")
            if n > SUBHEAD_OVER:
                for sline, stitle, sn in subs:
                    rows.append(f"    L{sline} ### {stitle} ({_k(sn)})")
    if size == "full" and general:
        corpus = _general_corpus(root, skipped)
        if corpus:
            rows.append(f"subfolders of {', '.join(f'{d}/' for d in general_folders(root))} (reference, {len(corpus)} files)")
            for _s, rel, p in corpus:
                try:
                    rows.append(f"  {rel} ({_k(p.stat().st_size)})")
                except OSError:
                    continue
        rows += [f"(not read: {s})" for s in skipped]
    elif size == "full":
        corpus = _tree_files(root, ddd_path(root, "knowledge"), "corpus", skipped)
        if corpus:
            rows.append(f"{ddd_path(root, 'knowledge')}/ (deep reference, {len(corpus)} files)")
            for _s, rel, p in corpus:
                try:
                    rows.append(f"  {rel} ({_k(p.stat().st_size)})")
                except OSError:
                    continue
        assets = root / ASSETS_DIR
        if assets.is_dir() and _inside(assets, root):
            kinds = sorted(d.name for d in assets.iterdir() if d.is_dir() and not d.name.startswith("."))
            if kinds:
                rows.append(f"{assets}/ governed assets: " + ", ".join(kinds))
        for label, d in (("gates", GATES_DIR), ("capabilities", CAPABILITIES_DIR)):
            p = root / d
            if p.is_dir() and _inside(p, root):
                names = sorted(x.name for x in p.iterdir() if not x.name.startswith("."))
                if names:
                    rows.append(f"{p}/ {label}: " + ", ".join(names))
        present = [n for n in ("AGENTS.md", "bindings.yaml", "REFRESHER.md", "CONTEXT.md")
                   if (root / n).is_file()]
        if present:
            rows.append(f"{root}/: " + ", ".join(present))
        rows += [f"(not read: {s})" for s in skipped]
    tail = _how_to(project)
    limit = budget if budget is not None else (MAP_FULL_BUDGET if size == "full" else None)
    if limit is None:
        return "\n".join(head + rows + tail)
    def trailer(n: int) -> str:
        return (f"... {n} more lines not shown; the whole map: "
                f'"$SWARM_BACKEND_BIN" cognition map --project {project}')
    fixed = sum(len(x) + 1 for x in head + tail)
    if fixed + sum(len(r) + 1 for r in rows) <= limit:
        return "\n".join(head + rows + tail)
    shown: list[str] = []
    used = fixed + len(trailer(len(rows))) + 1
    for r in rows:
        if used + len(r) + 1 > limit:
            break
        shown.append(r)
        used += len(r) + 1
    shown.append(trailer(len(rows) - len(shown)))
    return "\n".join(head + shown + tail)


# ── find / get ──────────────────────────────────────────────────────────────

@dataclass
class Found:
    units: list[Unit]
    omitted: list[Unit]
    skipped: list[str]


def find(project: str, query: str, *, doc: Optional[str] = None, top: int = FIND_TOP,
         budget: int = FIND_BUDGET) -> Found:
    """The best *top* units of *project*'s DDD for *query*, whole, while they fit
    *budget* characters; the rest of the top are returned as ``omitted``. All units in
    scope are ranked in ONE BM25 corpus, so a strong match anywhere beats a weak one
    elsewhere (ranking each file on its own gave every file's best the same score and
    returned one weak hit per file). The query is the agent's own words, chosen for
    what it is looking for -- unlike push recall, which ranks the request's words per
    doc with a quota each. *doc* limits the search to one doc (``TECH.md``) and its
    archive, or one corpus file by its relative path."""
    from core import memory_index
    table = ddd_units(project)
    pool = list(table.units)          # every unit in a main file is in force
    if doc:
        stem = Path(doc).stem
        pool = [u for u in pool if u.doc == doc or u.rel == doc
                or (u.store == "archive" and u.doc.startswith(f"{stem}-archive"))]
    if not (query or "").strip() or not pool:
        return Found([], [], table.skipped)
    raw = memory_index._bm25_scores(query, {str(i): u.text for i, u in enumerate(pool)})
    scored = sorted(((s, pool[int(k)]) for k, s in raw.items() if s > 0),
                    key=lambda su: su[0], reverse=True)
    best = [u for _s, u in scored[:max(1, top)]]
    from core.recall_filter import take_whole
    shown, omitted = take_whole(best, budget, lambda u: len(u.text))
    return Found(shown, omitted, table.skipped)


#: how many recorded decisions a dispatch is shown beside its task
DECISIONS_TOP = 6


def decisions_about(project: str, queries: list[str], *, top: int = DECISIONS_TOP) -> list[list[Unit]]:
    """For each of *queries*, the *top* decisions in force of *project*'s DDD closest to it,
    whole: its ``[decision]`` entries and what its Non-Goals sections hold (the DDD is read
    once). A thing left out on purpose looks like a gap from the outside; the decision that
    left it out is what tells them apart, so whoever is about to start work on it is shown
    these first."""
    from core import memory_index
    pool = [u for u in ddd_units(project).units if u.store == "doc"
            and (u.text.lstrip().startswith("- [decision]")
                 or re.search(r"non[- ]?goal", u.section or "", re.IGNORECASE))]
    texts = {str(i): u.text for i, u in enumerate(pool)}
    out: list[list[Unit]] = []
    for query in queries:
        raw = memory_index._bm25_scores(query, texts) if (query or "").strip() and texts else {}
        ranked = sorted(((s, int(k)) for k, s in raw.items() if s > 0), key=lambda sk: (-sk[0], sk[1]))
        out.append([pool[i] for _s, i in ranked[:top]])
    return out


_LOC_RE = re.compile(r"^(?P<path>.+):(?P<line>\d+)$")
_STORE_RANK = {"doc": 0, "corpus": 1, "data-contract": 2, "archive": 3}


def _ranked(units: list[Unit]) -> list[Unit]:
    """Docs before corpus, data contract and archive."""
    return sorted(units, key=lambda u: (_STORE_RANK.get(u.store, 9), u.rel, u.line))


def matches(project: str, ref: str) -> list[Unit]:
    """Every unit *ref* names, best first. An id can name several units: the same lesson
    written twice, or an entry and its archived copy (``unit_id`` reduces both to the same
    text). A ``path:line`` (absolute, relative to the project dir, relative to the
    workspace, or a bare canonical doc name such as ``TECH.md:12``) names the unit whose
    lines include that line; a ``## `` heading line names the first unit of its section; a
    line between units names none. Only a unit of this Brain is ever returned."""
    table = ddd_units(project)
    ref = (ref or "").strip()
    if re.fullmatch(r"[0-9a-f]{8}", ref):
        return _ranked([u for u in table.units if u.id == ref])
    m = _LOC_RE.match(ref)
    if not m or table.root is None:
        return []
    raw = Path(m.group("path")).expanduser()
    if raw.is_absolute():
        path = raw
    else:
        from core.ddd_paths import ddd_path
        from core.project_registry import DDD_CANONICAL_DOCS
        path = ddd_path(table.root, raw.name) if str(raw) in DDD_CANONICAL_DOCS else table.root / raw
        if not path.exists():        # relative to the workspace, as a listing prints it
            from core.project_registry import get_swarmws
            path = get_swarmws() / raw
    try:
        path = path.resolve()
    except OSError:
        return []
    stable = stable_root(project)
    from core import brain_versions
    from core.project_agent import GENERAL_BRAIN
    from core.project_registry import get_swarmws
    kept = brain_versions.in_version(get_swarmws(), path)
    if stable is not None and kept is not None \
            and kept[0] == (GENERAL_BRAIN if is_general(project) else stable.name):
        # a path of a version a turn of this session read before (a citation made then)
        # names the same file of the version it reads now
        path = table.root.resolve() / kept[1]
    elif stable is not None and table.root != stable and _inside(path, stable):
        # a path under the stable dir names the same file of the version this session reads
        path = table.root.resolve() / path.relative_to(stable.resolve())
    line = int(m.group("line"))
    folders = general_folders(table.root) if is_general(project) else [table.root]
    if line < 1 or not any(_inside(path, d) for d in folders):
        return []
    mine = sorted((u for u in table.units if Path(u.path).resolve() == path), key=lambda u: u.line)
    for u in mine:
        if u.line <= line < u.line + len(u.text.splitlines()):
            return [u]
    try:
        text_line = path.read_text(encoding="utf-8").splitlines()[line - 1]
    except (OSError, UnicodeDecodeError, IndexError):
        return []
    h = _H2_RE.match(text_line)
    if h:
        name = section_name(h.group(1))
        after = [u for u in mine if u.line > line]
        return after[:1] if after and after[0].section == name else []
    return []


def get(project: str, ref: str) -> Optional[Unit]:
    """The best unit *ref* names (see ``matches``), or None."""
    found = matches(project, ref)
    return found[0] if found else None


def projects() -> list[tuple[str, Optional[Path], bool]]:
    """(name, dir, has documents): the General Brain first, then every project by name.
    A ``Projects/`` folder carrying the General Brain's name is not listed: that name
    always means the General Brain."""
    from core.project_agent import GENERAL_BRAIN
    from core.project_registry import get_projects_dir
    out = []
    lib = brain_root(GENERAL_BRAIN)
    out.append((GENERAL_BRAIN, lib, bool(lib is not None and _general_docs(lib))))
    root = get_projects_dir()
    if not root.is_dir():
        return out
    for d in sorted(root.iterdir()):
        if not d.is_dir() or d.name.startswith(".") or is_general(d.name):
            continue
        out.append((d.name, d, bool(_doc_files(d))))
    return out


_FENCE_TAG_RE = re.compile(r"</?\s*recalled\s*>", re.I)


def fence(text: str) -> str:
    """*text* as recalled data: any fence marker inside it removed, then fenced. Every
    piece of DDD or Library text the knowledge command prints goes through here."""
    body = text or ""
    while True:                      # until stable: "</reca</recalled>lled>" leaves no tag
        cleaned = _FENCE_TAG_RE.sub("", body)
        if cleaned == body:
            break
        body = cleaned
    return f"<recalled>\n{body.strip()}\n</recalled>"


def render_unit(u: Unit, others: int = 0) -> str:
    """One unit as an agent reads it: its id and location, then its section and whole
    text inside the fence (a heading is DDD text too)."""
    sec = f"§ {u.section}\n" if u.section else ""
    more = f" (+{others} more with this id: `cognition get` lists them)" if others else ""
    return f"- `{u.id}` · {u.path}:{u.line}{more}\n" + fence(sec + u.text)
