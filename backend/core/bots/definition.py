"""A Bot's definition: ``Bots/<id>/bot.yaml`` in the workspace (design §3).

    name: Inbox Bot
    keeps: what the Bot answers for, in one line
    inputs: [inbox]
    triggers:
      - input: inbox          # wake when the input stores new items
      - timer: "08:00"        # wake at this local time every day
    measures: [misrouted]     # optional: the measures the weekly report lists first
    report: weekly            # weekly | none

The person drafts it with Swarm in an owner session. ``load_bot`` never raises: what
is wrong is listed in ``problems``, and a Bot with a problem is never woken
(``runner.bot_status``). A ``runtime`` key (an older version's: where the Bot ran) is
accepted and ignored, whatever it holds: a Bot runs where the Bot runtime does
(``core.bots.triggers``).

The goal is not here: it is the person's words, kept in the protected store
(``core.bots.store``). The SOP (``SOP.md``) sits next to this file and is in
``protected_paths.runs_later_rules``; a wake uses only the SOP text the person accepted.

``with_input(text, kind)`` adds an input to a definition's text, keeping the rest of it
(``store.add_input``, the Bot page's "add" of an input); ``without_input(text, kind)`` takes
one out with its triggers (``store.remove_input``).

``measures`` name measures the product computes (an input's own, ``report.known``). Any
other id (an older version's measure script) is ignored, and so is an older file's ``headline``.

A key that belongs to an input (``manifest.Input.keys``) is read by the plugin that brings the input
(``contract.Definition.read``) and is ``defn.<key>``, for every Bot: its default where the file has
none. When that plugin failed the file has no meaning here: ``core.bots.store.not_started`` names it,
the Bot does not wake, and the definition has none of those keys.

Public: ``BOTS_DIR``, ``BotDefinition``, ``load_bot``, ``list_bots``, ``bot_dir``,
``valid_bot_id`` (never one of ``RESERVED_IDS``), ``with_input``, ``without_input``.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

import yaml

from core.bots import plugins
from core.bots.report import known

BOTS_DIR = "Bots"
DEFINITION_FILE = "bot.yaml"
SOP_FILE = "SOP.md"

_ID_RE = re.compile(r"[a-z0-9][a-z0-9-]{0,40}")
_MEASURE_RE = re.compile(r"[a-z0-9][a-z0-9_]{0,40}")
_TIME_RE = re.compile(r"([01]\d|2[0-3]):([0-5]\d)")
REPORTS = ("weekly", "none")
#: the keys of ``bot.yaml``; ``runtime`` and ``headline`` are ignored (module docstring)
_KEYS = {"name", "keeps", "inputs", "triggers", "runtime", "measures", "headline", "report",
         *(k for i in plugins.inputs().values() for k in i.keys)}


@dataclass(frozen=True)
class Trigger:
    kind: str           # input | timer
    value: str          # the input kind, or HH:MM local time


@dataclass
class BotDefinition:
    id: str
    name: str = ""
    keeps: str = ""
    inputs: list[str] = field(default_factory=list)
    triggers: list[Trigger] = field(default_factory=list)
    measures: list[str] = field(default_factory=list)
    report: str = "weekly"
    #: the keys an input's plugin reads (module docstring), each also an attribute
    own: dict[str, Any] = field(default_factory=dict)
    #: which of those keys the file has
    has: frozenset[str] = frozenset()
    problems: list[str] = field(default_factory=list)

    def __getattr__(self, name: str) -> Any:
        try:
            return self.__dict__["own"][name]
        except KeyError:
            raise AttributeError(name) from None

    @property
    def timers(self) -> list[str]:
        return [t.value for t in self.triggers if t.kind == "timer"]

    def wakes_on_input(self, kind: str) -> bool:
        return any(t.kind == "input" and t.value == kind for t in self.triggers)


#: words the Bots API uses as routes beside ``/api/bots/{id}`` (routers/bots.py and the
#: plugins' own), so a Bot with one of these ids could never be opened, and the ids of the
#: Bots the plugins bring, and had before
RESERVED_IDS = frozenset({"inputs", "templates", "attention-count", "roster", *plugins.routes(), *plugins.ids(),
                          *plugins.former()})


def valid_bot_id(bot_id: Any) -> bool:
    return (isinstance(bot_id, str) and bool(_ID_RE.fullmatch(bot_id))
            and bot_id not in RESERVED_IDS)


def bots_root(workspace: Path) -> Path:
    return Path(workspace) / BOTS_DIR


def bot_dir(workspace: Path, bot_id: str) -> Path:
    """``Bots/<id>``; raises ValueError for an id that is not a Bot id."""
    if not valid_bot_id(bot_id):
        raise ValueError(f"not a Bot id: {bot_id!r}")
    return bots_root(workspace) / bot_id


def _text(doc: dict, key: str, problems: list[str]) -> str:
    value = doc.get(key)
    if not isinstance(value, str) or not value.strip():
        problems.append(f"{key} is required (text)")
        return ""
    return " ".join(value.split())


def _own_keys(out: BotDefinition, doc: dict) -> None:
    """The keys the plugins read (module docstring) into *out*."""
    out.has = frozenset(k for i in plugins.inputs().values() for k in i.keys if k in doc)
    for name, definition in plugins.having("definition"):
        try:
            out.own.update(definition.read(doc, out.problems))
        except Exception as exc:  # noqa: BLE001: never raises (load_bot); the Bot does not run on a guess
            out.problems.append(f"its keys of the {name} plugin cannot be read ({type(exc).__name__})")


def load_bot(workspace: Path, bot_id: str, text: Optional[str] = None) -> BotDefinition:
    """The definition of Bot *bot_id*, with every problem listed. Never raises. With
    *text*, that text is checked as its ``bot.yaml`` instead of the file (a change is
    checked before it is written: ``store.remove_input``)."""
    from core.bots.inputs import INPUT_KINDS
    out = BotDefinition(id=str(bot_id))
    _own_keys(out, {})          # also one that cannot be read has them, at their defaults
    if not valid_bot_id(bot_id):
        out.problems.append("the folder name is not a Bot id (a-z, 0-9 and -)")
        return out
    path = bot_dir(workspace, bot_id) / DEFINITION_FILE
    try:
        if text is None and (path.is_symlink() or not path.is_file()):
            raise FileNotFoundError(path)
        doc = yaml.safe_load(path.read_text(encoding="utf-8") if text is None else text)
    except (OSError, UnicodeError, yaml.YAMLError):
        out.problems.append(f"{BOTS_DIR}/{bot_id}/{DEFINITION_FILE} cannot be read")
        return out
    if not isinstance(doc, dict):
        out.problems.append(f"{DEFINITION_FILE} is not a mapping")
        return out
    problems = out.problems
    for key in sorted(set(doc) - _KEYS):
        problems.append(f"unknown key {key}")
    out.name = _text(doc, "name", problems)
    out.keeps = _text(doc, "keeps", problems)

    inputs = doc.get("inputs")
    if not isinstance(inputs, list) or not inputs:
        problems.append("inputs is required (a list of input kinds)")
        inputs = []
    for kind in inputs:
        if not isinstance(kind, str) or kind not in INPUT_KINDS:
            problems.append(f"unknown input {kind!r} (known: {', '.join(sorted(INPUT_KINDS))})")
        elif kind not in out.inputs:
            out.inputs.append(kind)

    triggers = doc.get("triggers")
    if not isinstance(triggers, list) or not triggers:
        problems.append("triggers is required (input and/or timer entries)")
        triggers = []
    for entry in triggers:
        if not isinstance(entry, dict) or len(entry) != 1:
            problems.append(f"a trigger is one of {{input: <kind>}} or {{timer: HH:MM}}: {entry!r}")
            continue
        (kind, value), = entry.items()
        if kind == "input":
            if value not in out.inputs:
                problems.append(f"trigger input {value!r} is not one of the Bot's inputs")
                continue
        elif kind == "timer":
            if not isinstance(value, str) or not _TIME_RE.fullmatch(value):
                problems.append(f"timer {value!r} is not a local time HH:MM")
                continue
        else:
            problems.append(f"unknown trigger {kind!r}")
            continue
        out.triggers.append(Trigger(kind, str(value)))

    measures = doc.get("measures", [])
    if not isinstance(measures, list):
        problems.append("measures is a list of measure ids")
        measures = []
    for measure in measures:
        if not isinstance(measure, str) or not _MEASURE_RE.fullmatch(measure):
            problems.append(f"measure {measure!r} is not a measure id (a-z, 0-9 and _)")
        elif known(measure) and measure not in out.measures:
            out.measures.append(measure)

    report = doc.get("report", "weekly")
    if report == "daily":
        report = "weekly"     # offered by an older version, which sent the weekly one for it
    if report not in REPORTS:
        problems.append(f"report is one of {', '.join(REPORTS)}")
    else:
        out.report = report

    _own_keys(out, doc)
    return out


_FLOW_INPUTS = re.compile(r"^(inputs:[ \t]*\[)([^\]\n]*)(\][ \t]*(?:#[^\r\n]*)?)(?=\r?$)", re.M)
_BLOCK_INPUTS = re.compile(r"^inputs:[ \t]*(?:#[^\n]*)?\r?\n((?:[ \t]+-[^\n]*\n?)+)", re.M)


def with_input(text: str, kind: str) -> str:
    """*text* (a ``bot.yaml``) with *kind* added to its ``inputs`` list, everything else
    as it was (comments and layout kept). Raises ValueError when the list is in a shape
    this cannot edit on its own."""
    flow = _FLOW_INPUTS.search(text)
    if flow:
        items = flow.group(2).strip()
        joined = f"{items}, {kind}" if items else kind
        return text[:flow.start()] + flow.group(1) + joined + flow.group(3) + text[flow.end():]
    block = _BLOCK_INPUTS.search(text)
    if block:
        lines = block.group(1)
        last = lines.rstrip("\n").split("\n")[-1]
        indent = last[:len(last) - len(last.lstrip())]
        added = lines if lines.endswith("\n") else lines + "\n"
        added += f"{indent}- {kind}\n"
        return text[:block.start(1)] + added + text[block.end(1):]
    raise ValueError(f"the inputs of {DEFINITION_FILE} are not a list this can add to")


#: one ``- input: <kind>`` trigger line (the kind plain or quoted, a comment after it,
#: LF or CRLF); the kind must end where the value ends
_INPUT_TRIGGER = r"^[ \t]+-[ \t]*input:[ \t]*(['\"]?){kind}\1[ \t]*(?:#[^\r\n]*)?\r?(?:\n|\Z)"
#: one ``- <kind>`` line of a block list
_INPUT_ITEM = r"^[ \t]+-[ \t]*(['\"]?){kind}\1[ \t]*(?:#[^\r\n]*)?\r?(?:\n|\Z)"


def without_input(text: str, kind: str) -> str:
    """*text* (a ``bot.yaml``) with *kind* taken out of its ``inputs`` list and every
    ``- input: <kind>`` trigger line removed, everything else as it was. Raises ValueError
    when *kind* is not in the list or the list is in a shape this cannot edit on its own
    (the caller checks the result by loading it: ``store.remove_input``)."""
    word = re.escape(kind)
    flow = _FLOW_INPUTS.search(text)
    if flow:
        items = [x.strip() for x in flow.group(2).split(",") if x.strip()]
        if kind not in [x.strip("'\"") for x in items]:
            raise ValueError(f"{kind} is not one of the inputs of {DEFINITION_FILE}")
        kept = ", ".join(x for x in items if x.strip("'\"") != kind)
        text = text[:flow.start()] + flow.group(1) + kept + flow.group(3) + text[flow.end():]
    else:
        block = _BLOCK_INPUTS.search(text)
        line = re.compile(_INPUT_ITEM.format(kind=word), re.M)
        found = line.search(block.group(1)) if block else None
        if not found:
            raise ValueError(f"the inputs of {DEFINITION_FILE} are not a list this can take {kind} out of")
        start = block.start(1) + found.start()
        text = text[:start] + text[block.start(1) + found.end():]
    return re.sub(_INPUT_TRIGGER.format(kind=word), "", text, flags=re.M)


def list_bots(workspace: Path) -> list[str]:
    """The ids of the Bots under ``Bots/`` that have a definition file, sorted."""
    root = bots_root(workspace)
    try:
        entries = sorted(root.iterdir())
    except OSError:
        return []
    return [d.name for d in entries
            if valid_bot_id(d.name) and d.is_dir() and not d.is_symlink()
            and (d / DEFINITION_FILE).is_file()]
