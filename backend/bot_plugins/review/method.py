"""A review Bot's method and review scope (design docs/design/2026-12-08-bots-review.md §3.6).

**The method** is one file of a skill, named in ``bot.yaml`` (``method: <skill>/<file>``,
``core.bots.definition``): the review's dimensions, its confidence scale and the shape of
its ``REVIEW`` block, written for a session nobody watches. ``read_method`` reads it from
the skill as it is now: the skill folder is looked up in the product's built-in skills,
the internal toolkit's (whose copy of a private skill serves before a built-in one, as
for sessions), then the person's own and the installed plugins' (``skill_roots``, the
order ``core.skill_manager`` gives them), the file must be a plain file inside that folder (no
link, nothing outside it), at most ``MAX_METHOD_BYTES``. When the person accepts the Bot
its text is copied into the protected acceptance with its sha (``core.bots.store.accept``);
every wake runs that copy. A later change upstream shows on the Bots page as a newer
version (``drift``) and never changes what runs, nor makes the Bot ``changed``.

**The review scope** is the packages or repositories a review Bot looks at, recorded in the
acceptance too (``review_scope``): every repository the workspace's Brains bind (each
Brain's ``bindings.yaml``: ``bindings[].repo``, the ``owner/name`` of a GitHub clone URL,
and the ``name`` of each ``governed_assets`` entry of kind ``code-repo``). A package a
Brain binds later is not reviewed until the person accepts again, and one no Brain binds
any more is out at once (``review.reviewable`` narrows the accepted scope to what the
Brains bind at each wake). A change is reviewed, whole, when at least one of its packages is in
the scope (``in_scope``); on a source the definition's ``review.every_change_from`` names, every
change of the person's queue is, whatever its packages, once the person confirmed it
(``every_change_since``: those made since, and what is open and waits for the person whenever it
was made). A package no Brain binds is reviewed by the method and by the
package's own standards. ``brains_binding`` is the other direction: the Brains that bind one of a
change's packages, all a review whose comments go out unread may read (``bot_plugins.review.review``).

Public: ``MethodError``, ``MAX_METHOD_BYTES``, ``skill_roots``, ``read_method``, ``drift``,
``review_scope``, ``brains_binding``, ``in_scope``, ``every_change_since``.
"""
from __future__ import annotations

import hashlib
import logging
import os
import re
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

logger = logging.getLogger(__name__)

MAX_METHOD_BYTES = 64_000
_GITHUB = re.compile(r"github\.com[:/]+([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+?)(?:\.git)?/?$")


class MethodError(ValueError):
    """Why a method could not be read."""


def skill_roots() -> list[Path]:
    """Where skill folders are looked for, in order: the internal toolkit's (it holds only
    private skills, whose toolkit copy serves before an older built-in one:
    ``core.skill_manager``), built-in, the person's, plugins'."""
    from core.skill_manager import skill_manager
    return [Path(p) for p in (skill_manager.toolkit_skills_path, skill_manager.builtin_path,
                              skill_manager.user_skills_path, skill_manager.plugin_skills_path)]


def read_method(name: str) -> dict:
    """``{"name", "text", "sha"}`` of method *name* (``<skill>/<file>``) as the skill holds
    it now (module docstring). Raises MethodError."""
    skill, _, rel = str(name or "").partition("/")
    if not skill or not rel or any(p in ("", ".", "..") for p in rel.split("/")):
        raise MethodError(f"{name!r} is not <skill>/<file>")
    for root in skill_roots():
        folder = root / skill
        if folder.is_symlink() or not (folder / "SKILL.md").is_file():
            continue
        path = folder / rel
        try:
            base = os.path.realpath(folder)
            real = os.path.realpath(path)
            if not real.startswith(base.rstrip(os.sep) + os.sep) or path.is_symlink():
                raise MethodError(f"the method {name} is not a plain file of its skill")
            data = path.read_bytes()
        except FileNotFoundError:
            raise MethodError(f"the skill {skill} has no file {rel}") from None
        except OSError as exc:
            raise MethodError(f"the method {name} cannot be read ({type(exc).__name__})") from None
        if len(data) > MAX_METHOD_BYTES:
            raise MethodError(f"the method {name} is longer than {MAX_METHOD_BYTES} bytes")
        try:
            text = data.decode("utf-8")
        except UnicodeError:
            raise MethodError(f"the method {name} is not UTF-8 text") from None
        if not text.strip():
            raise MethodError(f"the method {name} is empty")
        return {"name": name, "text": text, "sha": hashlib.sha256(data).hexdigest()}
    raise MethodError(f"no skill {skill} is installed here")


def drift(accepted: dict, name: str) -> Optional[dict]:
    """What the Bots page says of method *name* against the accepted copy:
    ``{"name", "upstream_sha", "newer", "why"}``; None when the Bot has no
    method. ``newer``: the skill's file differs from the copy that runs. Never raises."""
    if not name:
        return None
    copy = (accepted or {}).get("method") if isinstance(accepted, dict) else None
    copy = copy if isinstance(copy, dict) and copy.get("name") == name else {}
    try:
        upstream: Optional[str] = read_method(name)["sha"]
        why = ""
    except MethodError as exc:
        upstream, why = None, str(exc)
    return {"name": name, "upstream_sha": upstream,
            "newer": bool(copy.get("sha") and upstream and upstream != copy.get("sha")),
            "why": why}


def _names_of(doc: Any) -> list[str]:
    out: list[str] = []
    if not isinstance(doc, dict):
        return out
    for b in doc.get("bindings") or []:
        if not isinstance(b, dict):
            continue
        if isinstance(b.get("repo"), str) and b["repo"].strip():
            out.append(b["repo"].strip())
        found = _GITHUB.search(str(b.get("clone") or "").strip())
        if found:
            out.append(found.group(1))
    for a in doc.get("governed_assets") or []:
        if isinstance(a, dict) and a.get("kind") == "code-repo" and \
                isinstance(a.get("name"), str) and a["name"].strip():
            out.append(a["name"].strip())
    return out


def _bound(workspace: Path) -> dict[str, list[str]]:
    """``{Brain: the packages or repositories it binds}``. Blocking (file reads)."""
    import yaml
    from core.bots.research import brain_catalog
    from core.project_agent_session import brain_dir
    out: dict[str, list[str]] = {}
    for brain in sorted(brain_catalog(Path(workspace))):
        try:
            path = brain_dir(Path(workspace), brain) / "bindings.yaml"
            if path.is_symlink() or not path.is_file():
                continue
            doc = yaml.safe_load(path.read_text(encoding="utf-8"))
        except Exception as exc:  # noqa: BLE001 — a Brain whose bindings cannot be read binds nothing
            logger.warning("bots: bindings of %s unreadable (%s)", brain, type(exc).__name__)
            continue
        out[brain] = _names_of(doc)
    return out


def review_scope(workspace: Path) -> list[str]:
    """The packages or repositories the workspace's Brains bind (module docstring), sorted,
    each once. Blocking (file reads)."""
    return sorted({n for names in _bound(workspace).values() for n in names}, key=str.casefold)


def brains_binding(workspace: Path, packages: Any) -> list[str]:
    """The Brains that bind at least one of *packages* (case-insensitive), sorted. Blocking."""
    wanted = {str(p).casefold() for p in packages or ()}
    return sorted(b for b, names in _bound(workspace).items() if wanted & {n.casefold() for n in names})


def in_scope(packages: Any, scope: Any) -> bool:
    """Whether at least one package of a change is in the accepted *scope* (case-insensitive)."""
    pkgs = [str(p) for p in packages or [] if str(p).strip()] if isinstance(packages, (list, tuple)) else []
    allowed = {str(s).casefold() for s in scope or []} if isinstance(scope, (list, tuple)) else set()
    return any(p.casefold() in allowed for p in pkgs)


def every_change_since(accepted: Any, sources: Any) -> dict[str, str]:
    """``{source: when the person confirmed it}`` of the review sources of which the Bot reviews
    every change: those the definition names now (*sources*, ``ReviewBar.every_change_from``)
    and the acceptance holds a time for (``store``, ``every_change``). A source named with no
    time (its definition was confirmed by a version that did not know the key) is not one yet."""
    kept = accepted.get("every_change") if isinstance(accepted, dict) else None
    out: dict[str, str] = {}
    for source in sources or ():
        at = kept.get(source) if isinstance(kept, dict) else None
        try:
            if isinstance(at, str) and datetime.fromisoformat(at).tzinfo is not None:
                out[source] = at
        except ValueError:
            continue
    return out
