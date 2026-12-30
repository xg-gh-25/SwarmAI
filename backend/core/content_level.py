"""content_level — where a thing is kept decides where it may go.

Three levels (``LEVELS``, lowest first). A level belongs to a place of the workspace, never to
one file:

- ``Projects/<name>/``: the ``level`` in its ``.project.json`` (a value that is none of the
  three reads as ``internal``). Never below ``internal`` when ``floor`` says so: it binds an
  internal repository, its ``bindings.yaml`` cannot be read, or its Project Agent names an
  internal toolchain skill.
- ``Knowledge/Library/``: public, the library a person curates; nothing automatic writes there
  (core/ingestion/contracts_v2). ``Knowledge/Internal/``: internal. ``Knowledge/Personal/``:
  private.
- A project with no level and every other place: nobody said, so it counts as ``public`` while
  the person's switch ``cloud_public_only`` is off and as ``internal`` while it is on.

Something may leave this computer only for a machine that takes its place's level
(``may_go``): the person's own SSH machine (``brain_sync_host.receives_internal``) takes every
level. An EC2 Hive, Elastic Workers and any other machine never take ``private``, and take
``internal`` only while the switch is off.

This module is the only reader of the field and of the switch. Who asks it: placement and
corrections (core/task_spec), Brain sync (core/brain_sync_host), the files a task names
(core/task_files), ``swarm_out exec`` (core/swarm_exec), knowledge on its way to a project
(core/ingestion/pipeline_v2), a package for the outside (core/ddd_packager), the Brain page
(routers/ddd_brain).

A Brain that still has a ``.hive-ignore`` (a list of files that stay home, no longer read) goes
to no such machine until the file is gone (``old_list``), whatever the switch: nothing it kept
home starts to leave unnoticed.

Public: ``LEVELS``, ``SETTING``, ``CLOUD``, ``public_only``, ``set_public_only``, ``floor``,
``floor_words``, ``of_dir``, ``of_project``, ``of_path``, ``place_of``, ``may_go``, ``old_list``,
``refusal``, ``holds_level``, ``lowers``, ``view``.
"""
from __future__ import annotations

import json
import logging
import os
from pathlib import Path
from typing import Any, Optional

logger = logging.getLogger(__name__)

LEVELS = ("public", "internal", "private")
#: the person's switch (written only by ``PUT /api/hive/cloud-public-only``)
SETTING = "cloud_public_only"
#: a machine that is not the person's own, for a question asked before one is chosen
CLOUD: dict[str, Any] = {}
#: the retired list of files that stay home
OLD_LIST = ".hive-ignore"
_KNOWLEDGE = {"Library": "public", "Internal": "internal", "Personal": "private"}


def public_only() -> bool:
    """Whether EC2 Hives and Elastic Workers take only public content. Settings that cannot be
    asked count as on. A damaged ``config.json`` is replaced with the defaults, this switch
    (off) among them, as every setting is."""
    try:
        from core.app_config_manager import AppConfigManager
        return bool(AppConfigManager.instance().get(SETTING, False))
    except Exception as exc:  # noqa: BLE001 -- unreadable: the stricter answer
        logger.warning("content level: %s not read (%s); taken as on", SETTING, type(exc).__name__)
        return True


def set_public_only(on: bool) -> None:
    """The person's choice (the route checks that it is theirs)."""
    from core.app_config_manager import AppConfigManager
    AppConfigManager.instance().update({SETTING: bool(on)})


def floor(d: Path) -> list[tuple[str, str]]:
    """Why the project at *d* is never below ``internal``: ``(kind, name)`` of each reason,
    ``repository``, ``bindings`` (the file cannot be read, so nothing says it binds none) or
    ``skill``. [] when nothing holds it there."""
    from core.ddd_bindings import load_bindings
    from core.project_agent import internal_skills
    d = Path(d)
    out: list[tuple[str, str]] = []
    p = d / "bindings.yaml"
    if os.path.lexists(p):
        try:
            out += [("repository", b.repo) for b in load_bindings(p).bindings if b.kind == "internal"]
        except Exception as exc:  # noqa: BLE001 -- whatever stops the read, it is not known to be public
            logger.warning("content level: %s cannot be read (%s)", p, type(exc).__name__)
            out.append(("bindings", p.name))
    return out + [("skill", s) for s in internal_skills(d)]


def floor_words(reasons: list[tuple[str, str]]) -> list[str]:
    """``floor``'s reasons as the sentences a refusal shows."""
    said = {"repository": "{} is an internal repository",
            "bindings": "its {} cannot be read, so nothing says it is no internal project",
            "skill": "skill {} is an internal toolchain skill, which only an SSH machine that reaches "
                     "the private network receives"}
    return [said[kind].format(name) for kind, name in reasons]


def _written(d: Path) -> Optional[str]:
    """The level written in the project's ``.project.json``, or None when none is."""
    try:
        meta = json.loads((d / ".project.json").read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    except (OSError, ValueError):
        return "internal"
    if isinstance(meta, dict) and "level" not in meta:
        return None
    level = meta.get("level") if isinstance(meta, dict) else None
    return level if level in LEVELS else "internal"


def _nobody_said() -> str:
    """What a place counts as that has no level."""
    return "internal" if public_only() else "public"


def of_dir(d: Path) -> str:
    """The level of the project at *d*."""
    level = _written(Path(d)) or _nobody_said()
    return "internal" if level == "public" and floor(d) else level


def of_project(ws: Path, name: str) -> str:
    """The level of ``Projects/<name>/``."""
    return of_dir(Path(ws) / "Projects" / name)


def place_of(rel: str) -> str:
    """The place the workspace path *rel* is in: its first two parts (``Projects/<name>``,
    ``Knowledge/<folder>``)."""
    return "/".join(Path(rel).parts[:2])


def of_path(ws: Path, rel: str) -> str:
    """The level of the place *rel* (a path relative to the workspace) is in."""
    parts = Path(rel).parts
    if ".." in parts:
        return "private"
    if len(parts) > 1 and parts[0] == "Projects":
        return of_project(ws, parts[1])
    said = _KNOWLEDGE.get(parts[1]) if len(parts) > 1 and parts[0] == "Knowledge" else None
    return said or _nobody_said()


def may_go(level: str, inst: dict[str, Any]) -> bool:
    """Whether the machine *inst* (a Hive's record, a run's connection, or ``CLOUD``) takes
    content of *level*."""
    from core.brain_sync_host import receives_internal
    return level == "public" or receives_internal(inst) or (level == "internal" and not public_only())


def old_list(ws: Path, rel: str) -> Optional[str]:
    """What to do about the ``.hive-ignore`` the Brain *rel* is in still has, or None."""
    place = place_of(rel)
    if not (place.startswith("Projects/") or place == "Knowledge/Library") \
            or not os.path.lexists(Path(ws) / place / OLD_LIST):
        return None
    return (f"{place} still has a {OLD_LIST}, which is no longer read: move what it lists to "
            "Knowledge/Internal or Knowledge/Personal, then delete the file")


def refusal(ws: Path, rel: str, inst: dict[str, Any]) -> Optional[str]:
    """Why what is kept at *rel* does not go to *inst*, or None when it may."""
    from core.brain_sync_host import receives_internal
    if receives_internal(inst):
        return None
    level = of_path(ws, rel)
    if not may_go(level, inst):
        return (f"{place_of(rel)} is {level}, and "
                + ("that goes only to your own machine" if level == "private" else "this machine takes only public content"))
    return old_list(ws, rel)


def holds_level(path: Path) -> bool:
    """Whether *path* is a project's ``.project.json``, where its level is written: the routes
    that write a file by its path leave it to the person, as ``lowers`` cannot be asked there."""
    return path.name == ".project.json" and path.parent.parent.name == "Projects"


def lowers(ws: Path, name: str, level: str) -> bool:
    """Whether writing *level* brings the project closer to public: the person's only. One with
    no level written counts as ``internal`` here also while the switch is off, so nobody else
    can mark it public ahead of the day the person turns the switch on."""
    now = _written(Path(ws) / "Projects" / name) or "internal"
    return LEVELS.index(level) < LEVELS.index(now)


def view(ws: Path, name: str) -> dict[str, Any]:
    """What the Brain page shows: the level, whether one is written (else it is what a project
    with none counts as now), what holds it up (its tasks then run only on the person's own
    machine), whether EC2 Hives and Elastic Workers take what it holds, and whether an old list
    still keeps it from them."""
    d = Path(ws) / "Projects" / name
    held = floor(d)
    level = of_project(ws, name)
    old = old_list(ws, f"Projects/{name}") is not None
    return {"level": level, "written": _written(d) is not None,
            "floor": [{"kind": k, "name": n} for k, n in held],
            # an internal toolchain skill keeps the whole Brain home (brain_sync_host.refusal)
            "cloud": may_go(level, CLOUD) and not old and not any(k == "skill" for k, _ in held), "oldList": old}
