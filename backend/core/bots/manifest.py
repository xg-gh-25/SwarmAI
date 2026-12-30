"""What a Bot plugin's ``manifest.py`` may say, checked (docs/design/2026-12-30-all-bots-as-plugins.md §2.1).

A manifest is data: whose something is and what may go out hold also when the plugin's code does
not load. Every name below may be left out; one that is not among them is a mistake and refused.

``IDS``            the Bots it brings, which have no folder of the person's: no Bot of theirs may take
                   such an id.
``TEMPLATES``      ``{id: folder under the backend's}``: the Bots it ships as a template (``Bots/<id>/`` is
                   then the person's). A Bot of that id is drawn by this plugin.
``FORMER``         ``{id it had before: the id now}``: no Bot of the person's may take the old one either.
``PLACE``          where its own rows stand on the Bots page, smallest first (``IDS``, and a template's
                   id while the person has no such Bot).
``COUNTED``        what waits on those rows is the person's work: among the work Bots, and in the number
                   on the nav key. Left out: an external Bot, in no number.
``PRIVATE_DIRS``   ``{folder of the workspace: (temporary folders in it, "*" for one name)}``. Each is
                   ignored by the workspace's git, in the hourly backups without its temporary folders,
                   closed to jobs, and changed through the file routes by the person only.
``SCRATCH``        folders in the folder of a Bot of the person's (``Bots/<id>/``) that hold what it works on
                   and are removed after: ignored by the workspace's git.
``ROUTES``         words its routes use beside ``/api/bots/{id}``: no Bot id either.
``INPUTS``         ``{kind: Input fields}``: what a Bot can read through it.
``SOURCES``        ``{kind: Source fields}``: the message sources that are its (``core.messages.owners``).
``OTHER_SOURCES``  every message source nobody names is its. At most one plugin.
``ACTIONS``        ``{name: Action fields}``: what its Bots may do beside the actions every Bot has.
``CHOICES``        ``{kind: Choice fields}``: the choices only the person makes, each a file of the Bot's
                   protected records.
``SENDS``          ``{name: (Bot, choice)}``: what it sends by itself as origin ``auto:<name>``, and the
                   choice that allows it.
``RECORDS``        the kinds of record it writes into a Bot's ledger.
``OPENINGS``       how the prompts it sends by itself begin (``core.person_rows`` tells them from the
                   person's words).

Public: ``Manifest``, ``Input``, ``Source``, ``Action``, ``Choice``, ``ManifestError``, ``read``, ``check_all``.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field, fields
from types import ModuleType
from typing import Any, Iterable, Mapping, Optional

_ID = re.compile(r"[a-z0-9][a-z0-9-]*")
_NAME = re.compile(r"[a-z][a-z0-9_]*")
_WORD = re.compile(r"[a-z0-9][a-z0-9_-]*")
_ITEM_KIND = re.compile(r"[a-z][a-z0-9_]*:[a-z0-9_-]+")
_MODULE = re.compile(r"[a-z_][a-z0-9_]*(\.[a-z_][a-z0-9_]*)*")
_PART = r"[A-Za-z0-9_-][A-Za-z0-9._-]*"
#: at least two names: a whole top folder of the workspace is never one Bot's
_DIR = re.compile(rf"{_PART}(/{_PART})+")
_TEMPORARY = re.compile(rf"(\*|{_PART})(/(\*|{_PART}))*")
_SCRATCH = re.compile(r"\.[a-z][a-z0-9-]*")
_FILE = re.compile(r"[a-z][a-z0-9_]*\.json")


class ManifestError(Exception):
    """A plugin's manifest is missing, cannot be read or says something it may not."""


@dataclass(frozen=True)
class Input:
    """Something a Bot can read (``core.bots.inputs``)."""
    kind: str
    #: the page offers it with one click once its source is connected
    add: bool = False
    #: its own keys of ``bot.yaml``, read by the plugin's ``Definition``
    keys: "tuple[str, ...]" = ()
    #: the Bot that cannot be without it
    kept_by: str = ""
    #: the name of the work it brings (``contract.Work``); "" for messages to answer
    work: str = ""
    #: accepted by an acceptance of a version that did not record its inputs
    legacy: bool = False


@dataclass(frozen=True)
class Source:
    """A kind of message source."""
    kind: str
    #: the module that registers it, imported by any process that reads messages
    module: str
    #: its name in English and in Chinese
    label: "tuple[str, str]"
    #: the kinds of its items under which several feeds are kept, told apart by their author
    by_author: "tuple[str, ...]" = ()


@dataclass(frozen=True)
class Action:
    """Something its Bots do (``core.bots.actions`` decides)."""
    name: str
    #: only on a thread of this work (``Input.work``), which no other action touches; so research,
    #: which reads messages, never proposes it
    work: str
    #: it goes out in the person's name: held for them, unless ``choice`` lets it go
    as_you: bool = False
    #: the choice (``CHOICES``) that lets it go, once the person made it on the Bot's page
    choice: str = ""
    #: said where it is held
    held: str = ""


@dataclass(frozen=True)
class Choice:
    """A choice only the person makes, in ``file`` of the Bot's protected records."""
    kind: str
    file: str
    #: changed outside the page: the Bot stops until the person confirms its records. False: it is no
    #: record a confirm keeps, and whoever reads it takes such a file as no choice
    #: (``record_hashes.standing``), so a confirm can never make it the person's
    stops: bool
    #: the key in ``file`` and the value of it that are a yes; left out: ``kind`` and true
    #: (``store.chosen``, ``store.set_choice``)
    yes: "tuple[str, ...]" = ()
    #: how the page names it
    words: str = ""
    #: a removed file is a change too (``stops`` only)
    missing_is_change: bool = False
    #: where an older version kept it: ``(file, the keys that lead to the value, the value that is a yes)``
    before: "Optional[tuple[str, tuple[str, ...], str]]" = None


@dataclass(frozen=True)
class Manifest:
    plugin: str
    ids: "tuple[str, ...]" = ()
    templates: Mapping[str, str] = field(default_factory=dict)
    former: Mapping[str, str] = field(default_factory=dict)
    place: int = 0
    counted: bool = False
    private_dirs: "Mapping[str, tuple[str, ...]]" = field(default_factory=dict)
    scratch: "tuple[str, ...]" = ()
    routes: "tuple[str, ...]" = ()
    inputs: Mapping[str, Input] = field(default_factory=dict)
    sources: Mapping[str, Source] = field(default_factory=dict)
    other_sources: bool = False
    actions: Mapping[str, Action] = field(default_factory=dict)
    choices: Mapping[str, Choice] = field(default_factory=dict)
    sends: "Mapping[str, tuple[str, str]]" = field(default_factory=dict)
    records: "tuple[str, ...]" = ()
    openings: "tuple[str, ...]" = ()

    @property
    def bots(self) -> "tuple[str, ...]":
        """The ids of every Bot that is this plugin's by name."""
        return (*self.ids, *self.templates)

    @property
    def owner(self) -> str:
        """The Bot its message sources belong to (its only one: checked)."""
        return self.bots[0] if self.sources or self.other_sources else ""


def _is(value: Any, like: Any) -> bool:
    """*value* is of the kind of *like*: a pattern (a text of that form), a type, or a tuple of one
    pattern (a tuple of such texts; a bare string is no tuple of its letters)."""
    if isinstance(like, tuple):
        return isinstance(value, tuple) and all(_is(v, like[0]) for v in value)
    if isinstance(like, re.Pattern):
        return isinstance(value, str) and like.fullmatch(value) is not None
    return type(value) is like


_ANY = re.compile(r".*", re.S)
_WORDS = re.compile(r".*\S.*", re.S)
#: a declared mapping's class and what each of its fields is
_DECLARED: "dict[str, tuple[type, dict[str, Any]]]" = {
    "INPUTS": (Input, {"add": bool, "keys": (_NAME,), "kept_by": _ID, "work": _NAME, "legacy": bool}),
    "SOURCES": (Source, {"module": _MODULE, "label": (_WORDS,), "by_author": (_ITEM_KIND,)}),
    "ACTIONS": (Action, {"work": _NAME, "as_you": bool, "choice": _NAME, "held": _WORDS}),
    "CHOICES": (Choice, {"file": _FILE, "stops": bool, "yes": (_NAME,), "words": _WORDS, "missing_is_change": bool, "before": tuple}),
}
_PLAIN: "dict[str, Any]" = {"IDS": (_ID,), "PLACE": int, "COUNTED": bool, "SCRATCH": (_SCRATCH,), "ROUTES": (_ID,), "OTHER_SOURCES": bool,
                           "RECORDS": (_NAME,), "OPENINGS": (_WORDS,)}


def read(name: str, module: ModuleType) -> Manifest:
    """The manifest of plugin *name* from its module. Raises ``ManifestError``."""
    def wrong(what: str) -> ManifestError:
        return ManifestError(f"the manifest of the Bot plugin {name!r}: {what}")

    said = {k: v for k, v in vars(module).items() if k.isupper()}
    known = {*_DECLARED, *_PLAIN, "TEMPLATES", "FORMER", "PRIVATE_DIRS", "SENDS"}
    if set(said) - known:
        raise wrong(f"{', '.join(sorted(set(said) - known))} is not a name of a manifest (core/bots/manifest.py)")
    out: "dict[str, Any]" = {}
    for key, like in _PLAIN.items():
        if key in said:
            if not _is(said[key], like):
                raise wrong(f"{key} is not of the form core/bots/manifest.py gives it")
            out[key.lower()] = said[key]
    for key, of, to in (("TEMPLATES", _ID, _DIR), ("FORMER", _ID, _ID), ("PRIVATE_DIRS", _DIR, (_TEMPORARY,)), ("SENDS", _WORD, (_WORD,))):
        value = said.get(key, {})
        if not (isinstance(value, dict) and all(_is(k, of) and _is(v, to) for k, v in value.items())):
            raise wrong(f"{key} is not of the form core/bots/manifest.py gives it")
        out[key.lower()] = value
    for key, (cls, kinds) in _DECLARED.items():
        rows, made = said.get(key, {}), {}
        needed = {f.name for f in fields(cls)[1:] if f.default is f.default_factory}      # neither: MISSING
        if not isinstance(rows, dict):
            raise wrong(f"{key} is a mapping")
        for kind, given in rows.items():
            if not (_is(kind, _NAME) and isinstance(given, dict) and needed <= set(given) <= set(kinds)
                    and all(_is(v, kinds[k]) for k, v in given.items())):
                raise wrong(f"{key}[{kind!r}] is not a {cls.__name__} (core/bots/manifest.py)")
            made[kind] = cls(kind, **given)
        out[key.lower()] = made
    got = Manifest(plugin=name, **out)
    if not set(got.former.values()) <= set(got.bots):
        raise wrong("FORMER names a Bot it does not bring")
    if (got.sources or got.other_sources) and len(got.bots) != 1:
        raise wrong("message sources belong to one Bot: it brings exactly one")
    for s in got.sources.values():
        if len(s.label) != 2:
            raise wrong(f"SOURCES[{s.kind!r}]: its label is in English and in Chinese")
    for a in got.actions.values():
        if a.choice not in ("", *got.choices) or a.as_you and not a.held:
            raise wrong(f"ACTIONS[{a.name!r}]: its choice is not in CHOICES, or it says nothing where it is held")
    for c in got.choices.values():
        if len(c.yes) not in (0, 2) or c.stops and not c.words or c.missing_is_change and not c.stops or not (
                c.before is None or len(c.before) == 3 and _is(c.before[0], _FILE) and _is(c.before[1], (_ANY,)) and _is(c.before[2], _ANY)):
            raise wrong(f"CHOICES[{c.kind!r}] is not a Choice (core/bots/manifest.py)")
    for origin, to in got.sends.items():
        if len(to) != 2 or to[0] not in got.bots or to[1] not in got.choices:
            raise wrong(f"SENDS[{origin!r}] names no Bot and choice of its own")
    return got


def check_all(manifests: "Iterable[Manifest]") -> None:
    """Refuse two plugins that say the same thing is theirs. Raises ``ManifestError``."""
    every = list(manifests)
    for what in ("bots", "private_dirs", "routes", "inputs", "sources", "actions", "choices", "sends", "records"):
        names = [n for m in every for n in getattr(m, what)]
        twice = sorted({n for n in names if names.count(n) > 1})
        if twice:
            raise ManifestError(f"two Bot plugins bring the same {what}: {', '.join(twice)}")
    ids = [n for m in every for n in (*m.bots, *m.former)]
    if len(ids) != len(set(ids)):
        raise ManifestError("a former id is a Bot's, or two Bots had it")
    if sum(m.other_sources for m in every) > 1:
        raise ManifestError("two Bot plugins take the message sources nobody names")
