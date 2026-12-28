"""project_agent_ddd — what a Brain's Project Agent reads from the Brain's DDD (design
docs/design/2026-12-01-project-agent-from-ddd.md §3, §4).

CDF is the only writer of a Brain's knowledge, and it writes only the DDD;
``project-agent.yaml`` holds how the work runs, no knowledge. What the contract says the
Brain is and what the person requires of it is read here, at the moment it is rendered:

- ``identity(project_dir)``: what the Brain is, one line: the ``## What this DDD is``
  section of its ``AGENTS.md`` with every ``<!-- … -->`` comment removed; "" when there is
  no such file or section. The generic paragraph the new-Brain template writes there is
  left out (``without_template``): the same words for every Brain say what a DDD is, not
  what this one is, so a Brain whose section holds only that paragraph counts as not
  drafted until it says, and a sentence the person added next to it is its identity. The General Brain (``Knowledge/Library``, no AGENTS.md) has the
  product's own sentence, ``GENERAL_IDENTITY``. Every reader of a Brain's identity (the
  Hub, the Brain choices and the task text of ``task_spec``, the Bots' catalog, the Hub's
  General Brain, ``render_contract``) uses this one function.
- ``policies(project_dir)``: the Brain's standing requirements, the entries of its four
  main files (PRODUCT, TECH, IMPROVEMENT, PROJECT) that CDF recorded as resting on the
  person's words (``unit_basis`` = ``user`` in ``ingestion.db``, looked up by the entry's
  own ``<!-- cand:… -->`` marker). An entry whose unit the router moved out of EVOLUTION
  or MEMORY (``basis_rejudge.rerouted_self``: a lesson about the agent or the world, whose
  home is that file) is no policy, whatever its basis. Each whole (its text without comments, on one line),
  with the file and line it starts at, in file then line order. An entry with no marker,
  or no record, or another basis is no policy: the store decides, never a comment in the
  file. A policy CDF overrides, or the person withdraws, leaves its main file and so leaves
  the next rendering; nothing is redrafted.
- ``policy_texts(project_dir)``: what every prompt carries of them (a chat's contract, a
  spec, a pin, a run's reviewers): the title of each, at most ``POLICIES_SHOWN``. Carried
  whole they grew with the DDD (26 entries, then 64 a month later: 17K tokens in every
  chat, every Hive task and every reviewer), and most are decisions about one screen or
  one mechanism. A title states the requirement; the whole entry is recalled with a
  message about its subject, or read with ``cognition find`` (design
  docs/design/2026-12-28-evolution-prompt-form.md §3).

Neither value enters ``project_agent.revision``: a CDF write never makes a dispatched spec
stale (design §4). Both never raise: what cannot be read gives "" or [].
"""
from __future__ import annotations

import bisect
import json
import logging
import re
import sqlite3
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

#: the General Brain's identity: it is no ``Projects/`` DDD and has no AGENTS.md
GENERAL_IDENTITY = "Not part of any Brain: the Runner Agent, with the general Knowledge"
IDENTITY_HEADING = "What this DDD is"

_COMMENT = re.compile(r"<!--.*?-->", re.S)
_BULLET = re.compile(r"\A[-*]\s+")
_warned: set[str] = set()


def _one_line(text: str) -> str:
    return " ".join(str(text or "").split())


def _is_general(project_dir: Path) -> bool:
    from core.project_agent import _is_general_dir
    return _is_general_dir(Path(project_dir))


#: every version of the generic "What this DDD is" paragraph the new-Brain AGENTS.md
#: template has shipped (core/swarm_workspace_manager SECTION_SCAFFOLD; the last is the
#: current one, which a test keeps equal to the template), ``{project_name}`` the Brain's name
TEMPLATE_PARAGRAPHS: tuple[str, ...] = (
    "{project_name}'s domain **brain / control plane** — it OWNs cognition (①-④) and GOVERNs the "
    "physical repo (⑤-⑥). It never contains source code and never runs a pipeline (指+治, 不含+不跑).",
    "{project_name}'s domain **brain / control plane** — it OWNs cognition (①-④) and GOVERNs the "
    "physical repo (⑤-⑥). It never contains source code and never runs a deploy pipeline (指+治, 不含+不跑).",
    "{project_name}'s domain **brain / control plane** — a UNIVERSAL brain with the same six-section "
    "structure for every product and domain. It **OWNs cognition** (①-④) and **GOVERNs its `0..N` "
    "governed assets** (⑤-⑥) — each asset an open `kind` (`code-repo`, `data-source`, `skill-set`, "
    "`document-corpus`, `external-service`, `process`, …). It never contains the asset itself and never "
    "runs its pipeline (指+治, 不含+不跑). A brain with **zero** governed assets (pure knowledge) is "
    "complete, not degraded; ⑤⑥ are asset-derived, so they are no-ops until an asset is bound. "
    "(Paradigm: SwarmAI SWARMAI.md § \"SwarmAI & DDD\" + spec §3.6.)",
    "{project_name}'s domain **brain / control plane** — a UNIVERSAL brain with the same six-section "
    "structure for every product and domain. It **OWNs cognition** (①-④) and **GOVERNs its `0..N` "
    "governed assets** (⑤-⑥) — each asset an open `kind` (`code-repo`, `data-source`, `skill-set`, "
    "`document-corpus`, `external-service`, `process`, …). It never contains the asset itself and never "
    "runs its pipeline: it directs and governs them. A brain with **zero** governed assets (pure "
    "knowledge) is complete, not degraded; ⑤⑥ are asset-derived, so they are no-ops until an asset is "
    "bound. (Paradigm: SwarmAI SWARMAI.md § \"SwarmAI & DDD\" + spec §3.6.)",
)


def without_template(text: str, name: str) -> str:
    """*text* (a "What this DDD is" body, one line) without any shipped version of the
    new-Brain template's generic paragraph, written for the Brain *name* (its directory
    name, the one the template was filled in with): "" when that paragraph is all it holds."""
    out = _one_line(text)
    for version in TEMPLATE_PARAGRAPHS:
        out = out.replace(_one_line(version.replace("{project_name}", name)), " ")
    return _one_line(out)


def section_text(text: str) -> str | None:
    """The body of the ``## What this DDD is`` section of an AGENTS.md *text* (comments
    removed, one line), or None when it has no such section."""
    m = re.search(rf"^##\s+{re.escape(IDENTITY_HEADING)}\s*$", text, re.M)
    if not m:
        return None
    rest = text[m.end():]
    end = re.search(r"^#{1,2}\s", rest, re.M)
    return _one_line(_COMMENT.sub(" ", rest[:end.start()] if end else rest))


def identity(project_dir: Path) -> str:
    """What the Brain at *project_dir* is, on one line (module doc)."""
    project_dir = Path(project_dir)
    if _is_general(project_dir):
        return GENERAL_IDENTITY
    p = project_dir / "AGENTS.md"
    try:
        if not p.is_file() or p.is_symlink():
            return ""
        text = p.read_text(encoding="utf-8")
    except (OSError, UnicodeError):
        logger.debug("identity: AGENTS.md of %s unreadable", project_dir, exc_info=True)
        return ""
    return without_template(section_text(text) or "", project_dir.name)


def _warn_once(kind: str, exc: BaseException) -> None:
    if kind in _warned:
        logger.debug("policies: %s: %s", kind, exc)
        return
    _warned.add(kind)
    logger.warning("policies: the CDF store cannot be read (%s: %s); no entry is a policy until it can",
                   kind, exc)


def _user_ids(ids: list[str]) -> set[str]:
    """Of *ids* (CDF unit ids), those ``unit_basis`` records as ``user``, less those the
    router moved out of EVOLUTION or MEMORY (``basis_rejudge.rerouted_self``). Empty when
    there is no store, or it cannot be read (logged once)."""
    if not ids:
        return set()
    from core.ingestion.store import connect_ro
    try:
        conn = connect_ro()
    except FileNotFoundError:
        return set()
    except (OSError, sqlite3.Error) as exc:
        _warn_once("connect", exc)
        return set()
    from core.ingestion.basis_rejudge import rerouted_self
    try:
        rows = conn.execute("SELECT unit_id FROM unit_basis WHERE basis='user' "
                            "AND unit_id IN (SELECT value FROM json_each(?))",
                            (json.dumps(sorted(set(ids))),)).fetchall()
        user = {str(r[0]) for r in rows}
        # a lesson the router moved out of EVOLUTION / MEMORY has its home there, never here
        user -= rerouted_self(conn, user)
    except sqlite3.Error as exc:
        _warn_once("query", exc)
        return set()
    finally:
        conn.close()
    return user


def _entry_text(raw: str) -> str:
    return _BULLET.sub("", _one_line(_COMMENT.sub(" ", raw)))


def policies(project_dir: Path) -> list[dict[str, Any]]:
    """``[{"text", "path", "line"}]``: the Brain's policies (module doc). ``path`` is the
    file relative to the Brain, ``line`` the entry's first line (1-based)."""
    project_dir = Path(project_dir)
    if _is_general(project_dir) or not project_dir.is_dir():
        return []
    from core.ddd_paths import ddd_path
    from core.ingestion.units import parse_units
    from core.project_registry import DDD_CANONICAL_DOCS      # the four main files, in order
    found: list[tuple[str, int, str, str]] = []          # (path, line, unit id, text)
    seen: dict[str, int] = {}                            # unit id -> how many entries carry it
    for name in DDD_CANONICAL_DOCS:
        f = ddd_path(project_dir, name)
        try:
            if not f.is_file() or f.is_symlink():
                continue
            raw = f.read_bytes()
            units = parse_units(f)
        except (OSError, UnicodeError, ValueError):
            logger.debug("policies: %s unreadable", f, exc_info=True)
            continue
        try:
            rel = f.relative_to(project_dir).as_posix()
        except ValueError:
            rel = name
        # the line of each entry from one scan of the file (a prefix count per entry was
        # quadratic: seconds on a multi-MB DDD)
        newlines = [m.start() for m in re.finditer(b"\n", raw)]
        for u in units:
            if not str(u.identity).startswith("cand:"):
                continue
            uid = u.identity[len("cand:"):]
            seen[uid] = seen.get(uid, 0) + 1
            text = _entry_text(u.text)
            if text:
                found.append((rel, bisect.bisect_left(newlines, u.byte_start) + 1, uid, text))
    user = _user_ids([uid for _p, _l, uid, _t in found])
    # a marker on more than one entry is no proof for either: CDF writes each unit once,
    # so a second entry carrying the id was copied there, and neither is delivered
    return [{"text": text, "path": path, "line": line} for path, line, uid, text in found
            if uid in user and seen[uid] == 1]


#: how many policies a prompt names; the rest are found with ``cognition find``
POLICIES_SHOWN = 40
_TITLED = re.compile(r"\A(?:\[(\w+)\]\s*)?\*\*(.+?)\*\*")


def policy_texts(project_dir: Path) -> list[str]:
    """The policies as a prompt carries them, one line each: ``[type] title``, or the whole
    text of an entry with no title. First how the person wants the work done (every type
    but ``decision``), then the decisions, the last written first (a file is appended to),
    ``POLICIES_SHOWN`` in all: a decision is about one part of the product and is recalled
    with it, so it is what a long list leaves out."""
    how, decided = [], []
    for policy in policies(project_dir):
        titled = _TITLED.match(policy["text"])
        kind = titled.group(1) if titled else None
        line = policy["text"] if titled is None else (f"[{kind}] " if kind else "") + titled.group(2).strip()
        (decided if kind == "decision" else how).append(line)
    return (how[::-1] + decided[::-1])[:POLICIES_SHOWN]
