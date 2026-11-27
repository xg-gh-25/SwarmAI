"""A Bot's definition: ``Bots/<id>/bot.yaml`` in the workspace (design §3).

    name: Inbox Bot
    keeps: what the Bot answers for, in one line
    inputs: [inbox]
    triggers:
      - input: inbox          # wake when the input stores new items
      - timer: "08:00"        # wake at this local time every day
    runtime:
      home: local             # local | elastic | cloud-desktop:<name> | hive:<name>
    measures: [handled_share] # script ids: Bots/<id>/scripts/<id>.py
    report: weekly            # weekly | daily | none

The person drafts it with Swarm in an owner session. ``load_bot`` never raises: what
is wrong is listed in ``problems``, and a Bot with a problem is never woken
(``runner.bot_status``). A runtime other than ``local`` is a valid definition that v1
does not start (§7): ``runtime_refusal`` says why.

The goal is not here: it is the person's words, kept in the protected store
(``core.bots.store``). The SOP (``SOP.md``) and the scripts sit next to this file and
are in ``protected_paths.runs_later_rules``; a wake uses only the SOP text and the
script hashes the person accepted.

Public: ``BOTS_DIR``, ``BotDefinition``, ``load_bot``, ``list_bots``, ``bot_dir``,
``valid_bot_id``, ``runtime_refusal``, ``RUNTIME_HOMES``.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

import yaml

BOTS_DIR = "Bots"
DEFINITION_FILE = "bot.yaml"
SOP_FILE = "SOP.md"
SCRIPTS_DIR = "scripts"

_ID_RE = re.compile(r"[a-z0-9][a-z0-9-]{0,40}")
_MEASURE_RE = re.compile(r"[a-z0-9][a-z0-9_]{0,40}")
_TIME_RE = re.compile(r"([01]\d|2[0-3]):([0-5]\d)")
REPORTS = ("weekly", "daily", "none")
#: the runtime homes a definition may name (design §7); v1 starts only ``local``
RUNTIME_HOMES = ("local", "elastic", "cloud-desktop:", "hive:")
_KEYS = {"name", "keeps", "inputs", "triggers", "runtime", "measures", "report"}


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
    runtime_home: str = ""
    measures: list[str] = field(default_factory=list)
    report: str = "weekly"
    problems: list[str] = field(default_factory=list)

    @property
    def timers(self) -> list[str]:
        return [t.value for t in self.triggers if t.kind == "timer"]

    def wakes_on_input(self, kind: str) -> bool:
        return any(t.kind == "input" and t.value == kind for t in self.triggers)


def valid_bot_id(bot_id: Any) -> bool:
    return isinstance(bot_id, str) and bool(_ID_RE.fullmatch(bot_id))


def bots_root(workspace: Path) -> Path:
    return Path(workspace) / BOTS_DIR


def bot_dir(workspace: Path, bot_id: str) -> Path:
    """``Bots/<id>``; raises ValueError for an id that is not a Bot id."""
    if not valid_bot_id(bot_id):
        raise ValueError(f"not a Bot id: {bot_id!r}")
    return bots_root(workspace) / bot_id


def script_path(workspace: Path, bot_id: str, measure: str) -> Path:
    return bot_dir(workspace, bot_id) / SCRIPTS_DIR / f"{measure}.py"


def runtime_refusal(home: str) -> Optional[str]:
    """Why a Bot with this ``runtime.home`` does not start in v1, or None for ``local``."""
    if home == "local":
        return None
    return (f"runtime.home is {home or '(empty)'}: v1 runs a Bot only on this machine "
            "(local). Its inputs are this machine's own sign-ins, and no other place can "
            "meet its policy yet.")


def _known_runtime(home: str) -> bool:
    if home in ("local", "elastic"):
        return True
    for prefix in ("cloud-desktop:", "hive:"):
        if home.startswith(prefix) and len(home) > len(prefix):
            return True
    return False


def _text(doc: dict, key: str, problems: list[str]) -> str:
    value = doc.get(key)
    if not isinstance(value, str) or not value.strip():
        problems.append(f"{key} is required (text)")
        return ""
    return " ".join(value.split())


def load_bot(workspace: Path, bot_id: str) -> BotDefinition:
    """The definition of Bot *bot_id*, with every problem listed. Never raises."""
    from core.bots.inputs import INPUT_KINDS
    out = BotDefinition(id=str(bot_id))
    if not valid_bot_id(bot_id):
        out.problems.append("the folder name is not a Bot id (a-z, 0-9 and -)")
        return out
    path = bot_dir(workspace, bot_id) / DEFINITION_FILE
    try:
        if path.is_symlink() or not path.is_file():
            raise FileNotFoundError(path)
        doc = yaml.safe_load(path.read_text(encoding="utf-8"))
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

    runtime = doc.get("runtime")
    home = runtime.get("home") if isinstance(runtime, dict) else None
    if not isinstance(home, str) or not home:
        problems.append("runtime.home is required (local)")
    elif not _known_runtime(home):
        problems.append(f"unknown runtime.home {home!r} (local, elastic, cloud-desktop:<name>, hive:<name>)")
    else:
        out.runtime_home = home

    measures = doc.get("measures", [])
    if not isinstance(measures, list):
        problems.append("measures is a list of script ids")
        measures = []
    for measure in measures:
        if not isinstance(measure, str) or not _MEASURE_RE.fullmatch(measure):
            problems.append(f"measure {measure!r} is not a script id (a-z, 0-9 and _)")
            continue
        script = script_path(workspace, bot_id, measure)
        if script.is_symlink() or not script.is_file():
            problems.append(f"measure {measure} has no script {SCRIPTS_DIR}/{measure}.py")
            continue
        if measure not in out.measures:
            out.measures.append(measure)

    report = doc.get("report", "weekly")
    if report not in REPORTS:
        problems.append(f"report is one of {', '.join(REPORTS)}")
    else:
        out.report = report
    return out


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
