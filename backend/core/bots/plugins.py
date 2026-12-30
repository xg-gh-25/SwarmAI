"""How a Bot that comes with SwarmAI as a plugin is connected (docs/design/2026-12-30-bots-as-plugins.md,
2026-12-30-all-bots-as-plugins.md): the one place the shared code learns of it, by the names in
``bot_plugins.PLUGINS``.

A plugin is a folder ``backend/bot_plugins/<name>/`` with two modules read here:

``manifest.py``  data only, no import, so it is read whatever the rest does: whose something is and
                 what may go out (``core.bots.manifest``).
``plugin.py``    ``PLUGIN``, a ``core.bots.contract.Plugin``: its routes, its rows on the Bots page, what
                 runs, and how what its Bots read is worked on.

**A manifest that cannot be read raises ``ManifestError`` and the backend does not start**: going
on without it would silently end the backup and the protection of a private folder, give a source's
messages to another Bot, or let go what waits for the person.

**A plugin that fails takes nothing else with it.** Each is loaded, started, listed and stopped by
itself; an error is logged and the others go on. Its Bots are then listed as failed, for a person who
has used it (one of its private folders exists, or a message source of its is connected; a Bot with a
folder of its own is always listed), with the step and the kind of error, never the error's own
words, which may hold what the folder does; the log has them. Nothing of a failed plugin is asked again
until the backend starts again, but for one that only could not say how its Bots stand.

**A Bot needs every plugin of what it reads** (``failure_of``): with one of them missing the whole Bot
stops, and nothing but a pause writes its records (``core.bots.store``), since what its keys mean
cannot be read.

It is no security boundary: a plugin is SwarmAI's own code in SwarmAI's process.

``python -m core.bots.plugins [<module> …]`` loads every plugin, and the modules named (a plugin
imports some only when it needs them), and exits 1 when one cannot be loaded. The build runs it on
the packaged backend with every module of ``bot_plugins/``: one left out would else be seen by nobody.

Public: ``FAILED``, ``Failed``, ``NotStarted``, ``Listed``, ``ManifestError``, ``ids``, ``templates``, ``routes``, ``private_dirs``,
``temporary_dirs``, ``scratch_dirs``, ``holds_private``, ``inputs``, ``sources``, ``owners``, ``rest_owner``, ``actions``,
``choices``, ``sends``, ``records``, ``openings``, ``drawn_by``; ``loaded``, ``having``, ``of_owner``, ``work_on``,
``any_failed``, ``failure_of``, ``whole_bot``, ``include_routes``, ``start_all``, ``stop_all``, ``standings``.
"""
from __future__ import annotations

import importlib
import json
import logging
import sys
from dataclasses import asdict, dataclass
from functools import lru_cache
from pathlib import Path
from typing import TYPE_CHECKING, Any, Iterable, Iterator, Optional

from fastapi import Depends, HTTPException, Request

from bot_plugins import PLUGINS
from core.bots import manifest as manifests
from core.bots.contract import STATUSES, Plugin, Row, Work
from core.bots.manifest import Action, Choice, Input, Manifest, ManifestError, Source

if TYPE_CHECKING:
    from fastapi import FastAPI

logger = logging.getLogger(__name__)

#: the ``status_code`` of a Bot whose plugin failed
FAILED = "failed_to_load"
_FAILED_AT = {"load": "Its code could not be loaded", "start": "It could not be started",
              "list": "It could not say how it stands"}


@dataclass(frozen=True)
class Failed:
    """A Bot whose plugin failed."""
    id: str
    step: str                                       # load | start | list
    #: the kind of error, never its words (module docstring)
    error: str

    @property
    def reason(self) -> str:
        return f"{_FAILED_AT[self.step]} ({self.error}). SwarmAI's log has the details."


class NotStarted(RuntimeError):
    """A write of a Bot's records was refused: ``failed`` is the plugin of what it reads that failed."""

    def __init__(self, failed: Failed) -> None:
        super().__init__(f"nothing was changed: {failed.reason[0].lower()}{failed.reason[1:]}")
        self.failed = failed

    def answer(self) -> HTTPException:
        """What a route says of it: 409 ``failed_to_load``."""
        return HTTPException(status_code=409, detail={"code": FAILED, "message": self.failed.reason,
                                                      "step": self.failed.step, "error": self.failed.error})


@dataclass(frozen=True)
class Listed:
    """One of the plugins' own rows (``standings``)."""
    row: "Row | Failed"
    place: int
    counted: bool
    plugin: str


# ── manifests: read whatever else a plugin does ──────────────────────────────

def _manifest(name: str) -> Manifest:
    try:
        module = importlib.import_module(f"bot_plugins.{name}.manifest")
    except Exception as exc:
        raise ManifestError(f"the manifest of the Bot plugin {name!r} cannot be read: "
                            f"{type(exc).__name__}: {exc}") from exc
    return manifests.read(name, module)


@lru_cache(maxsize=1)
def _manifests() -> "dict[str, Manifest]":
    out = {name: _manifest(name) for name in PLUGINS}
    manifests.check_all(out.values())
    return out


def _every(what: str) -> "dict[str, Any]":
    return {k: v for m in _manifests().values() for k, v in getattr(m, what).items()}


def ids() -> "tuple[str, ...]":
    """The ids of the Bots the plugins bring without a folder of the person's."""
    return tuple(i for m in _manifests().values() for i in m.ids)


def former() -> "dict[str, str]":
    """The ids Bots of theirs had before, each with the id it has now."""
    return _every("former")


def templates() -> "dict[str, str]":
    """The Bots that ship as a template: ``{id: its folder under the backend's}``."""
    return _every("templates")


def routes() -> "tuple[str, ...]":
    """The words their routes use beside ``/api/bots/{id}``."""
    return tuple(r for m in _manifests().values() for r in m.routes)


def private_dirs() -> "tuple[str, ...]":
    """The plugins' private folders, each relative to the workspace."""
    return tuple(d for m in _manifests().values() for d in m.private_dirs)


def temporary_dirs() -> "tuple[str, ...]":
    """The folders in them that are removed when what made them ends; ``*`` stands for one name."""
    return tuple(f"{d}/{t}" for m in _manifests().values() for d, inner in m.private_dirs.items() for t in inner)


def scratch_dirs() -> "tuple[str, ...]":
    """The folders in a Bot's own folder that hold what it works on, removed after."""
    return tuple(d for m in _manifests().values() for d in m.scratch)


def inputs() -> "dict[str, Input]":
    """What a Bot can read, by kind, in the plugins' order."""
    return _every("inputs")


def sources() -> "dict[str, Source]":
    """The message sources that are a plugin's by name, by kind."""
    return _every("sources")


def owners() -> "dict[str, tuple[str, ...]]":
    """The Bots message sources belong to, each with the kinds that are its by name."""
    return {m.owner: tuple(m.sources) for m in _manifests().values() if m.owner}


def rest_owner() -> str:
    """The Bot every message source nobody names belongs to."""
    return next((m.owner for m in _manifests().values() if m.other_sources), "")


def actions() -> "dict[str, Action]":
    return _every("actions")


def choices() -> "dict[str, Choice]":
    return _every("choices")


def sends() -> "dict[str, tuple[str, str]]":
    """What is sent without the person's click: ``{name: (Bot, the choice that allows it)}``."""
    return _every("sends")


def records() -> "tuple[str, ...]":
    """The kinds of record the plugins write into a Bot's ledger."""
    return tuple(r for m in _manifests().values() for r in m.records)


def openings() -> "tuple[str, ...]":
    """How the prompts the plugins send by themselves begin."""
    return tuple(o for m in _manifests().values() for o in m.openings)


def _needed(bot_id: str, kinds: Iterable[str] = (), keys: Iterable[str] = ()) -> "list[str]":
    """The plugins Bot *bot_id* cannot be without: the one whose Bot it is, those of the inputs
    *kinds* it reads and of the *keys* its ``bot.yaml`` has."""
    kinds, keys = set(kinds), set(keys)
    return [name for name, m in _manifests().items()
            if bot_id in m.bots or kinds & set(m.inputs) or any(keys & set(i.keys) for i in m.inputs.values())]


def drawn_by(bot_id: str, kinds: Iterable[str] = ()) -> str:
    """The plugin that draws Bot *bot_id*, which reads *kinds*: the one whose Bot it is, else the one
    of its first input that brings work of its own; "" for the page every Bot has."""
    for name, m in _manifests().items():
        if bot_id in m.bots:
            return name
    by = {k: name for name, m in _manifests().items() for k, i in m.inputs.items() if i.work}
    return next((by[k] for k in kinds if k in by), "")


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


def _whole(m: Manifest, plugin: Plugin) -> None:
    """Raise ``TypeError`` for a plugin that leaves out what its manifest names."""
    missing = {i.work for i in m.inputs.values() if i.work} - set(plugin.work)
    if missing:
        raise TypeError(f"its manifest names work it does not bring: {', '.join(sorted(missing))}")
    if plugin.definition is None and any(i.keys for i in m.inputs.values()):
        raise TypeError("its manifest names keys of bot.yaml, and it has no Definition to read them")
    if set(plugin.about) != set(m.inputs):
        raise TypeError("ABOUT says what each input of its manifest is, and no other")
    for kind, about in plugin.about.items():
        of, named = m.inputs[kind], {a.name for a in m.actions.values() if a.work == m.inputs[kind].work}
        from core.bots.actions import EVERY_BOTS        # it reads the manifests here as it loads
        if set(about.keys) != set(of.keys) or (set(about.actions) != named if of.work else not set(about.actions) <= set(EVERY_BOTS)) or not set(about.measures) <= set(plugin.measures):
            raise TypeError(f"ABOUT[{kind!r}] says what each of its keys of bot.yaml, its actions and its measures is, and no other's")


def loaded(name: str) -> Optional[Plugin]:
    """Plugin *name*, None when it failed. Its code is loaded the first time, tried once."""
    if name in _failed:
        return None
    if name not in _loaded:
        try:
            plugin = importlib.import_module(f"bot_plugins.{name}.plugin").PLUGIN
            if not isinstance(plugin, Plugin):
                raise TypeError("PLUGIN is no core.bots.contract.Plugin")
            _whole(_manifests()[name], plugin)
            _loaded[name] = plugin
        except Exception as exc:  # noqa: BLE001: whatever its code does, the others load
            _failed[name] = _fail(name, "load", exc)
            return None
    return _loaded[name]


def _load() -> "dict[str, Plugin]":
    """The plugins that load, by name."""
    return {name: plugin for name in _manifests() if (plugin := loaded(name)) is not None}


def having(part: str) -> "Iterator[tuple[str, Any]]":
    """``(plugin, its part)`` of each plugin that has *part* (a field of ``contract.Plugin``, or
    ``messages.<field>``). The caller sees that one that fails harms no other."""
    for name, plugin in _load().items():
        value: Any = plugin
        for field in part.split("."):
            value = getattr(value, field)
        if value:
            yield name, value


def of_owner(bot_id: str) -> Optional[Plugin]:
    """The plugin whose Bot *bot_id* owns message sources; None when it failed."""
    return next((loaded(name) for name, m in _manifests().items() if m.owner and m.owner == bot_id), None)


def work_on(kind: str) -> "Optional[tuple[str, Work]]":
    """``(its name, how it is done)`` of the work input *kind* brings, None when that is messages to
    answer. Raises ``LookupError`` when its plugin failed."""
    for name, m in _manifests().items():
        given = m.inputs.get(kind)
        if given is not None and given.work:
            plugin = loaded(name)
            if plugin is None:
                raise LookupError(f"the plugin of the input {kind} did not start")
            return given.work, plugin.work[given.work]
    return None


def any_failed() -> bool:
    return len(_load()) < len(_manifests())


def failure_of(bot_id: str, kinds: Iterable[str] = (), keys: Iterable[str] = ()) -> Optional[Failed]:
    """What stops Bot *bot_id*, which reads *kinds* and whose ``bot.yaml`` has *keys*: a plugin it needs
    that failed; None when it has them all."""
    for name in _needed(bot_id, kinds, keys):
        if loaded(name) is None:
            return Failed(bot_id, *_failed[name])
    return None


async def whole_bot(request: Request) -> None:
    """A dependency of every route that names a Bot (``bot_id``): while a plugin the Bot needs failed, only a
    pause changes it (409 ``failed_to_load``)."""
    bot_id = request.path_params.get("bot_id")
    if not bot_id or request.method in ("GET", "HEAD") or request.url.path.endswith("/pause"):
        return
    from core import executors
    from core.bots import store
    failed = await executors.run_in("nav", store.not_started, bot_id)
    if failed is not None:
        raise NotStarted(failed).answer()


def include_routes(app: "FastAPI") -> None:
    """Add every plugin's routes to *app* (``whole_bot``). Raises ``ManifestError`` only."""
    for name, plugin in _load().items():
        try:
            if plugin.router is not None:
                app.include_router(plugin.router, dependencies=[Depends(whole_bot)])
        except Exception as exc:  # noqa: BLE001
            _failed[name] = _fail(name, "load", exc)


def start_all() -> None:
    """Start what runs by itself, on the event loop."""
    for name, plugin in _load().items():
        _started.append(name)
        try:
            if plugin.start is not None:
                plugin.start()
        except Exception as exc:  # noqa: BLE001
            _failed[name] = _fail(name, "start", exc)


async def stop_all() -> None:
    """Stop every plugin that was started; one that fails holds up none of the others."""
    while _started:
        name = _started.pop()
        try:
            stop = _loaded[name].stop
            if stop is not None:
                await stop()
        except Exception as exc:  # noqa: BLE001
            _fail(name, "stop", exc)


async def _rows(name: str, plugin: Plugin) -> "list[Row]":
    rows = list(await plugin.rows()) if plugin.rows is not None else []
    for row in rows:
        if not (isinstance(row, Row) and row.id in _manifests()[name].bots and isinstance(row.waiting, (int, type(None)))
                and isinstance(row.fresh, int) and isinstance(row.params, dict) and isinstance(row.waits, dict)
                and row.status in STATUSES):
            raise ValueError("no row of a Bot of its manifest, or a value of another kind in it")
    json.dumps([asdict(row) for row in rows], allow_nan=False)      # what cannot be sent fails here, not with the whole list
    return rows


async def _used(m: Manifest) -> bool:
    """Whether the person uses it: a private folder of it is there, or a message source of its Bot is
    connected. Raises when the sources cannot be read."""
    from core import executors
    if await executors.run_in("nav", lambda: any((_workspace() / d).is_dir() for d in m.private_dirs)):
        return True
    if not m.owner:
        return False
    from core.messages.owners import owner_of
    from database import db
    return any(owner_of(r["kind"]) == m.owner for r in await db.inbox_list_sources())


async def standings(mine: Iterable[str], *, counted: bool = False) -> "tuple[list[Listed], bool]":
    """The plugins' own rows in the page's order: their Bots that are set up, and those of a plugin that
    failed (module docstring); *mine*: the Bots that have a folder, and so a card of their own; *counted*: only
    the plugins whose waiting is the person's work. The second
    value is False when a row is missing because the message sources could not be read. Raises nothing a
    plugin does."""
    from core import executors
    mine, out, readable = set(mine), [], True
    await executors.run_in("nav", _load)
    for name, m in _manifests().items():
        listed = set(m.bots) - mine
        if not listed or counted and not m.counted:
            continue
        why, plugin = _failed.get(name), loaded(name)
        if plugin is not None:
            try:
                rows = await _rows(name, plugin)
                _unlisted.pop(name, None)
                out += [Listed(r, m.place, m.counted, name) for r in rows if r.id in listed]
                continue
            except Exception as exc:  # noqa: BLE001: said on the page, asked again the next time
                why = ("list", type(exc).__name__)
                if _unlisted.get(name) != why:
                    _unlisted[name] = _fail(name, "list", exc)
        try:
            if await _used(m):
                out += [Listed(Failed(i, *why), m.place, m.counted, name) for i in m.bots if i in listed]
        except Exception as exc:  # noqa: BLE001: not known whether it is used: the page says the sources cannot be read
            logger.warning("bots: the message sources of %s cannot be read (%s)", name, type(exc).__name__)
            readable = False
    return sorted(out, key=lambda x: x.place), readable


def main(modules: "list[str]") -> int:
    """Load every plugin and *modules* (module docstring); 0 when all of them do."""
    logging.basicConfig(level=logging.ERROR)
    _load()
    for name in _manifests():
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
    # under its own name, which is the module everything else reads it from
    sys.exit(importlib.import_module("core.bots.plugins").main(sys.argv[1:]))
