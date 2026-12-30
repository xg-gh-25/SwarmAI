"""How a Bot that comes with SwarmAI as a plugin is connected (docs/design/2026-12-30-bots-as-plugins.md):
the one place the shared code learns of it, by the names in ``bot_plugins.PLUGINS``.

A plugin is a folder ``backend/bot_plugins/<name>/`` with two modules read here:

``manifest.py``  data only, no import, so it is read whatever the rest does:
    ``IDS``           the ids of the Bots it brings: no Bot of the person's may take one;
    ``PRIVATE_DIRS``  ``{folder of the workspace: (temporary folders in it, "*" for one name)}``.
                      Each folder is ignored by the workspace's git, in the hourly backups
                      without its temporary folders, closed to jobs, and changed through the
                      file routes by the person only.
``plugin.py``    ``PLUGIN``, a ``Plugin``: its routes, its rows on the Bots page, and what runs.

**A manifest that cannot be read raises ``ManifestError`` and the backend does not start**: going
on without it would silently end the backup and the protection of a private folder.

**A plugin that fails takes nothing else with it.** Each is loaded, started, listed and stopped by
itself; an error is logged and the others go on. Its Bots are then listed as failed
(``core.bots.roster``), for a person who has used it (one of its private folders exists), with the
step and the kind of error, never the error's own words, which may hold what the folder does; the
log has them.

It is no security boundary: a plugin is SwarmAI's own code in SwarmAI's process.

``python -m core.bots.plugins [<module> …]`` loads every plugin, and the modules named (a plugin
imports some only when it needs them), and exits 1 when one cannot be loaded. The build runs it on
the packaged backend with every module of ``bot_plugins/``: one left out would else be seen by nobody.

Public: ``Plugin``, ``Row``, ``Failed``, ``ManifestError``, ``ids``, ``private_dirs``,
``temporary_dirs``, ``holds_private``, ``include_routes``, ``start_all``, ``stop_all``, ``standings``.
"""
from __future__ import annotations

import importlib
import json
import logging
import re
import sys
from dataclasses import asdict, dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import TYPE_CHECKING, Any, Awaitable, Callable, Mapping, Optional

from bot_plugins import PLUGINS

if TYPE_CHECKING:
    from fastapi import APIRouter, FastAPI

logger = logging.getLogger(__name__)

_ID = re.compile(r"[a-z0-9][a-z0-9-]*")
_PART = r"[A-Za-z0-9_-][A-Za-z0-9._-]*"
#: at least two names: a whole top folder of the workspace is never one Bot's
_DIR = re.compile(rf"{_PART}(/{_PART})+")
_TEMPORARY = re.compile(rf"(\*|{_PART})(/(\*|{_PART}))*")


STATUSES = ("online", "paused")


@dataclass(frozen=True)
class Row:
    """One Bot on the Bots page, as its plugin says it stands."""
    id: str
    #: where it is listed among the Bots of the outside, smallest first (``core.bots.roster.PLACES``)
    place: int
    status: str                                     # one of STATUSES
    params: Mapping[str, Any] = field(default_factory=dict)
    #: what waits for the person there
    waiting: int = 0
    last_wake_at: Optional[str] = None


@dataclass(frozen=True)
class Failed:
    """A Bot whose plugin failed."""
    id: str
    step: str                                       # load | start | list
    #: the kind of error, never its words (module docstring)
    error: str


@dataclass(frozen=True)
class Plugin:
    router: "APIRouter"
    #: its Bots that are set up; blocking
    rows: Callable[[], "list[Row]"]
    #: what runs by itself: on the event loop, on the one backend that acts for the person
    start: Callable[[], None]
    stop: Callable[[], Awaitable[None]]


class ManifestError(Exception):
    """A plugin's manifest is missing, cannot be read or says something it may not."""


@dataclass(frozen=True)
class _Manifest:
    ids: "tuple[str, ...]"
    private_dirs: "Mapping[str, tuple[str, ...]]"


# ── manifests: read whatever else a plugin does ──────────────────────────────

def _manifest(name: str) -> _Manifest:
    try:
        module = importlib.import_module(f"bot_plugins.{name}.manifest")
        found, dirs = module.IDS, module.PRIVATE_DIRS
    except Exception as exc:
        raise ManifestError(f"the manifest of the Bot plugin {name!r} cannot be read: "
                            f"{type(exc).__name__}: {exc}") from exc

    def texts(value: Any, form: "re.Pattern[str]") -> bool:      # a bare string is no tuple of its letters
        return isinstance(value, tuple) and all(isinstance(v, str) and form.fullmatch(v) for v in value)

    if not (found and texts(found, _ID)):
        raise ManifestError(f"the manifest of the Bot plugin {name!r}: IDS is a tuple of Bot ids")
    if not (isinstance(dirs, dict) and texts(tuple(dirs), _DIR) and all(texts(t, _TEMPORARY) for t in dirs.values())):
        raise ManifestError(f"the manifest of the Bot plugin {name!r}: PRIVATE_DIRS maps a folder of the "
                            "workspace to a tuple of the temporary folders in it")
    return _Manifest(found, dirs)


@lru_cache(maxsize=1)
def _manifests() -> "dict[str, _Manifest]":
    out = {name: _manifest(name) for name in PLUGINS}
    every = [i for m in out.values() for i in m.ids]
    if len(set(every)) != len(every):
        raise ManifestError(f"two Bot plugins bring a Bot of the same id: {', '.join(every)}")
    return out


def ids() -> "tuple[str, ...]":
    """The ids of the Bots the plugins bring."""
    return tuple(i for m in _manifests().values() for i in m.ids)


def private_dirs() -> "tuple[str, ...]":
    """The plugins' private folders, each relative to the workspace."""
    return tuple(d for m in _manifests().values() for d in m.private_dirs)


def temporary_dirs() -> "tuple[str, ...]":
    """The folders in them that are removed when what made them ends; ``*`` stands for one name."""
    return tuple(f"{d}/{t}" for m in _manifests().values() for d, inner in m.private_dirs.items() for t in inner)


def _workspace() -> Path:
    from config import get_swarmws
    return Path(get_swarmws())


def holds_private(path: Path) -> bool:
    """*path* is in a plugin's private folder, or is a folder that holds one: what a route for any
    file of the workspace asks before it changes one, since a Bot reads its settings there as the
    person's words. Blocking."""
    from utils.disk_spelling import fold
    target = Path(fold(str(Path(path).resolve())))
    roots = [Path(fold(str((_workspace() / d).resolve()))) for d in private_dirs()]
    return any(target == root or root in target.parents or target in root.parents for root in roots)


# ── plugins: each by itself ──────────────────────────────────────────────────

#: the ones that failed for good: the step and the kind of error
_failed: "dict[str, tuple[str, str]]" = {}
_loaded: "dict[str, Plugin]" = {}
#: what the log last said of one that cannot be listed: the page asks every few seconds
_unlisted: "dict[str, tuple[str, str]]" = {}
#: the ones ``start_all`` began, also when that failed half way
_started: "list[str]" = []


def _fail(name: str, step: str, exc: Exception) -> "tuple[str, str]":
    logger.error("bots: the plugin %s failed at its %s; the rest goes on", name, step, exc_info=exc)
    return step, type(exc).__name__


def _load() -> "dict[str, Plugin]":
    """The plugins that load, by name; each is tried once."""
    _manifests()
    for name in PLUGINS:
        if name in _loaded or name in _failed:
            continue
        try:
            plugin = importlib.import_module(f"bot_plugins.{name}.plugin").PLUGIN
            if not isinstance(plugin, Plugin):
                raise TypeError("PLUGIN is no core.bots.plugins.Plugin")
            _loaded[name] = plugin
        except Exception as exc:  # noqa: BLE001: whatever its code does, the others load
            _failed[name] = _fail(name, "load", exc)
    return _loaded


def include_routes(app: "FastAPI") -> None:
    """Add every plugin's routes to *app*. Raises ``ManifestError`` only."""
    for name, plugin in list(_load().items()):
        try:
            app.include_router(plugin.router)
        except Exception as exc:  # noqa: BLE001
            del _loaded[name]
            _failed[name] = _fail(name, "load", exc)


def start_all() -> None:
    """Start what runs by itself, on the event loop."""
    for name, plugin in _load().items():
        _started.append(name)
        try:
            plugin.start()
        except Exception as exc:  # noqa: BLE001
            _failed[name] = _fail(name, "start", exc)


async def stop_all() -> None:
    """Stop every plugin that was started; one that fails holds up none of the others."""
    while _started:
        name = _started.pop()
        try:
            await _loaded[name].stop()
        except Exception as exc:  # noqa: BLE001
            _fail(name, "stop", exc)


def _rows(name: str) -> "list[Row]":
    rows = list(_loaded[name].rows())
    for row in rows:
        if not (isinstance(row, Row) and row.id in _manifests()[name].ids and isinstance(row.place, int)
                and isinstance(row.waiting, int) and isinstance(row.params, Mapping) and row.status in STATUSES):
            raise ValueError("no row of a Bot of its manifest, or a value of another kind in it")
    json.dumps([asdict(row) for row in rows], allow_nan=False)      # what cannot be sent fails here, not with the whole list
    return rows


def _used(name: str) -> bool:
    """Whether the person has set up one of its Bots: a private folder of it is there."""
    return any((_workspace() / d).is_dir() for d in _manifests()[name].private_dirs)


def standings() -> "tuple[list[Row], list[Failed]]":
    """Every plugin's Bots that are set up, and the ones of a plugin that failed (module
    docstring). Blocking; raises nothing a plugin does."""
    rows: "list[Row]" = []
    failed: "list[Failed]" = []
    _load()
    for name in PLUGINS:
        why = _failed.get(name)
        if why is None:
            try:
                rows += _rows(name)
                _unlisted.pop(name, None)
                continue
            except Exception as exc:  # noqa: BLE001: said on the page, asked again the next time
                why = ("list", type(exc).__name__)
                if _unlisted.get(name) != why:
                    _unlisted[name] = _fail(name, "list", exc)
        if _used(name):
            failed += [Failed(i, *why) for i in _manifests()[name].ids]
    return rows, failed


def main(modules: "list[str]") -> int:
    """Load every plugin and *modules* (module docstring); 0 when all of them do."""
    logging.basicConfig(level=logging.ERROR)
    _load()
    for name in PLUGINS:
        print(f"Bot plugin {name}: {'cannot be loaded (' + _failed[name][1] + ')' if name in _failed else 'loads'}")
    missing = []
    for module in modules:
        try:
            importlib.import_module(module)
        except Exception as exc:  # noqa: BLE001: each is said, then the exit code
            missing.append(module)
            print(f"{module}: cannot be loaded ({type(exc).__name__}: {exc})")
    if modules:
        print(f"{len(modules) - len(missing)} of {len(modules)} modules of the Bot plugins load")
    return 1 if _failed or missing else 0


if __name__ == "__main__":
    # under its own name, which is the module the plugins import ``Plugin`` from
    sys.exit(importlib.import_module("core.bots.plugins").main(sys.argv[1:]))
