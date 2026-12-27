"""A Bot's definition: ``Bots/<id>/bot.yaml`` in the workspace (design §3).

    name: Inbox Bot
    keeps: what the Bot answers for, in one line
    inputs: [inbox]
    triggers:
      - input: inbox          # wake when the input stores new items
      - timer: "08:00"        # wake at this local time every day
    runtime:
      home: local             # local | elastic | cloud-desktop:<name> | hive:<name> | auto
      always_on: false        # a trigger needs a machine that is up while this one is off
      needs_private: ""       # why it needs a private network (internal resources), or empty
      delegate:               # steps of a wake that may run elsewhere (design §7, B4)
        research: [elastic]   # places tried in order: elastic | cloud-desktop:<name> |
                              # hive:<name> | auto
    measures: [handled_share] # script ids: Bots/<id>/scripts/<id>.py
    headline: handled_share   # optional: the measure the Bots list shows beside the Bot
    report: weekly            # weekly | daily | none
    method: s_some-review/references/bot-mode.md   # optional: <skill>/<file>, a review's method
    review:                   # optional, a Bot that reviews a change: its review bar
      min_confidence: 7       # 7-10: a finding below it is never a comment
      severities: [blocking, non-blocking, suggestion, nitpick]  # the ones that may be comments
      when_clean: summary     # summary | silent: nothing at all is written on a clean change
      stable_after_s: 600     # 0-1800: how long a new revision stays unchanged before review

The person drafts it with Swarm in an owner session. ``load_bot`` never raises: what
is wrong is listed in ``problems``, and a Bot with a problem is never woken
(``runner.bot_status``). Whether its home can run it is not decided here: the place is
checked against the Bot's needs (``core.bots.runtime``), and a Bot whose home cannot meet
them does not start.

The goal is not here: it is the person's words, kept in the protected store
(``core.bots.store``). The SOP (``SOP.md``) and the scripts sit next to this file and
are in ``protected_paths.runs_later_rules``; a wake uses only the SOP text and the
script hashes the person accepted.

``with_input(text, kind)`` adds an input to a definition's text, keeping the rest of it
(``store.add_input``, the Bot page's "add" of an input); ``without_input(text, kind)`` takes
one out with its triggers (``store.remove_input``).

``headline`` names the one measure the Bots list shows on the Bot's row (core/bots/cards):
any measure id, a script's or one an input computes itself (the Inbox's
``handled_by_hand_share``), so it need not be in ``measures``.

``method`` (design 2026-12-08-bots-review §3.6) names one file of a skill written for a
Bot that reviews a change: ``<skill folder>/<path in it>`` (a relative path of ``.md`` file,
no ``..``). What a wake uses is the copy of its text the person accepted
(``store.accept``, ``core.bots.method``), never the file.

``review`` (design 2026-12-08-bots-review §3.10) is a review Bot's bar, enforced by code
(``core.bots.review.parse_review`` and ``_one``), never by a prompt: ``min_confidence``
(7-10, default ``review.COMMENT_MIN``), ``severities`` (a non-empty subset of
``review.SEVERITIES``, default all), ``when_clean`` (``summary``, default, or ``silent``: a
review where no finding passes the bar writes nothing on the change) and
``stable_after_s`` (0-1800, default ``review.STABLE_S``: how long a new revision stays
unchanged before it is reviewed; a merged one is reviewable at once). Each key may be left
out. Every value only makes the Bot quieter or earlier, never looser than the product's
floor, so it is not part of what the person accepts.

Public: ``BOTS_DIR``, ``BotDefinition``, ``ReviewBar``, ``REVIEW_KEYS``, ``WHEN_CLEAN``, ``load_bot``, ``list_bots``, ``bot_dir``,
``valid_bot_id`` (never one of ``RESERVED_IDS``), ``valid_place``, ``RUNTIME_HOMES``,
``DELEGABLE_STEPS``, ``with_input``, ``without_input``.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

import yaml

from core.bots.review import COMMENT_MIN, SEVERITIES, STABLE_S

BOTS_DIR = "Bots"
DEFINITION_FILE = "bot.yaml"
SOP_FILE = "SOP.md"
SCRIPTS_DIR = "scripts"

_ID_RE = re.compile(r"[a-z0-9][a-z0-9-]{0,40}")
_MEASURE_RE = re.compile(r"[a-z0-9][a-z0-9_]{0,40}")
_TIME_RE = re.compile(r"([01]\d|2[0-3]):([0-5]\d)")
REPORTS = ("weekly", "daily", "none")
#: the runtime homes a definition may name (design §7): a ``:`` ends a prefix a machine's
#: name follows
RUNTIME_HOMES = ("local", "elastic", "cloud-desktop:", "hive:", "auto")
#: the steps of a wake that may be sent to another place (``runtime.delegate``)
DELEGABLE_STEPS = ("research",)
_KEYS = {"name", "keeps", "inputs", "triggers", "runtime", "measures", "headline", "report",
         "method", "review"}
#: the keys of ``review`` (module docstring)
REVIEW_KEYS = ("min_confidence", "severities", "when_clean", "stable_after_s")
#: what a review with no finding past the bar writes on the change
WHEN_CLEAN = ("summary", "silent")
MIN_CONFIDENCE_RANGE = (7, 10)
STABLE_AFTER_RANGE = (0, 1800)
#: ``method``: a skill folder name, then a relative path of a ``.md`` file inside it
_METHOD_RE = re.compile(r"([A-Za-z0-9][A-Za-z0-9_-]{0,80})/((?:[A-Za-z0-9_][A-Za-z0-9_.-]{0,80}/){0,4}"
                        r"[A-Za-z0-9_][A-Za-z0-9_.-]{0,80}\.md)")
_RUNTIME_KEYS = {"home", "always_on", "needs_private", "delegate"}
#: a machine name as Swarm Out keeps it (core/swarm_out.NAME_RE)
_NAME_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,62}")
NEEDS_PRIVATE_CHARS = 300


@dataclass(frozen=True)
class Trigger:
    kind: str           # input | timer
    value: str          # the input kind, or HH:MM local time


@dataclass(frozen=True)
class ReviewBar:
    """A review Bot's bar (module docstring, ``review``); the defaults are the product's."""
    min_confidence: int = COMMENT_MIN
    severities: tuple[str, ...] = tuple(SEVERITIES)
    when_clean: str = "summary"
    stable_after_s: int = STABLE_S

    def to_dict(self) -> dict:
        return {"min_confidence": self.min_confidence, "severities": list(self.severities),
                "when_clean": self.when_clean, "stable_after_s": self.stable_after_s}


@dataclass
class BotDefinition:
    id: str
    name: str = ""
    keeps: str = ""
    inputs: list[str] = field(default_factory=list)
    triggers: list[Trigger] = field(default_factory=list)
    runtime_home: str = ""
    runtime_always_on: bool = False
    runtime_needs_private: str = ""
    #: step -> the places it may run, in order (``DELEGABLE_STEPS``)
    delegate: dict[str, list[str]] = field(default_factory=dict)
    measures: list[str] = field(default_factory=list)
    #: the measure the Bots list shows on the Bot's row ('' for none named, module docstring)
    headline: str = ""
    report: str = "weekly"
    #: ``<skill>/<file>`` of the review method ('' for none, module docstring)
    method: str = ""
    #: the review bar (module docstring); the product's defaults when bot.yaml has none
    review: ReviewBar = field(default_factory=ReviewBar)
    problems: list[str] = field(default_factory=list)

    @property
    def timers(self) -> list[str]:
        return [t.value for t in self.triggers if t.kind == "timer"]

    def wakes_on_input(self, kind: str) -> bool:
        return any(t.kind == "input" and t.value == kind for t in self.triggers)


#: words the Bots API uses as routes beside ``/api/bots/{id}`` (routers/bots.py): a Bot
#: with one of these ids could never be opened, so none is a Bot id
#: (``github`` and ``signals`` name the channel Bots of core/bots/roster beside them)
RESERVED_IDS = frozenset({"inputs", "templates", "review-sources", "attention-count", "roster",
                          "github", "signals"})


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


def script_path(workspace: Path, bot_id: str, measure: str) -> Path:
    return bot_dir(workspace, bot_id) / SCRIPTS_DIR / f"{measure}.py"


def valid_place(place: Any, *, home: bool = True) -> bool:
    """A place a definition may name: ``local`` (only as a home), ``elastic``, ``auto``,
    ``cloud-desktop:<name>``, ``hive:<name>`` (a machine's name as Swarm Out lists it)."""
    if not isinstance(place, str):
        return False
    if place in ("elastic", "auto") or (home and place == "local"):
        return True
    for prefix in ("cloud-desktop:", "hive:"):
        if place.startswith(prefix) and _NAME_RE.fullmatch(place[len(prefix):]):
            return True
    return False


def _runtime(runtime: Any, out: BotDefinition, problems: list[str]) -> None:
    if not isinstance(runtime, dict):
        problems.append("runtime.home is required (local)")
        return
    for key in sorted(set(runtime) - _RUNTIME_KEYS):
        problems.append(f"unknown key runtime.{key}")
    home = runtime.get("home")
    if not isinstance(home, str) or not home:
        problems.append("runtime.home is required (local)")
    elif not valid_place(home):
        problems.append(f"unknown runtime.home {home!r} (local, elastic, cloud-desktop:<name>, "
                        "hive:<name>, auto)")
    else:
        out.runtime_home = home
    always_on = runtime.get("always_on", False)
    if not isinstance(always_on, bool):
        problems.append("runtime.always_on is true or false")
    else:
        out.runtime_always_on = always_on
    why = runtime.get("needs_private", "")
    if why is None:
        why = ""
    if not isinstance(why, str) or len(why) > NEEDS_PRIVATE_CHARS:
        problems.append(f"runtime.needs_private is one line of text (at most {NEEDS_PRIVATE_CHARS} characters)")
    else:
        out.runtime_needs_private = " ".join(why.split())
    delegate = runtime.get("delegate", {})
    if delegate is None:
        delegate = {}
    if not isinstance(delegate, dict):
        problems.append("runtime.delegate maps a step (research) to a list of places")
        return
    for step, places in delegate.items():
        if step not in DELEGABLE_STEPS:
            problems.append(f"runtime.delegate: unknown step {step!r} (known: {', '.join(DELEGABLE_STEPS)})")
            continue
        if not isinstance(places, list) or not places:
            problems.append(f"runtime.delegate.{step} is a list of places")
            continue
        bad = [p for p in places if not valid_place(p, home=False)]
        if bad:
            problems.append(f"runtime.delegate.{step}: unknown place {bad[0]!r} (elastic, "
                            "cloud-desktop:<name>, hive:<name>, auto)")
            continue
        out.delegate[step] = list(dict.fromkeys(places))


def _whole(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _review(raw: Any, out: BotDefinition, problems: list[str]) -> None:
    """``review`` into ``out.review`` (module docstring); each wrong value is a problem and
    leaves the bar at the product's default."""
    if raw is None:
        return
    if not isinstance(raw, dict):
        problems.append(f"review is a mapping of {', '.join(REVIEW_KEYS)}")
        return
    for key in sorted(set(map(str, raw)) - set(REVIEW_KEYS)):
        problems.append(f"unknown key review.{key}")
    confidence, severities, when_clean, stable = COMMENT_MIN, tuple(SEVERITIES), "summary", STABLE_S
    low, high = MIN_CONFIDENCE_RANGE
    value = raw.get("min_confidence", COMMENT_MIN)
    if not _whole(value) or not low <= value <= high:
        problems.append(f"review.min_confidence is a whole number from {low} to {high}")
    else:
        confidence = value
    value = raw.get("severities", list(SEVERITIES))
    if not isinstance(value, list) or not value or not all(isinstance(v, str) for v in value) \
            or any(v not in SEVERITIES for v in value):
        problems.append(f"review.severities is a non-empty list of {', '.join(SEVERITIES)}")
    else:
        severities = tuple(s for s in SEVERITIES if s in value)
    value = raw.get("when_clean", "summary")
    if value not in WHEN_CLEAN:
        problems.append(f"review.when_clean is one of {', '.join(WHEN_CLEAN)}")
    else:
        when_clean = value
    low, high = STABLE_AFTER_RANGE
    value = raw.get("stable_after_s", STABLE_S)
    if not _whole(value) or not low <= value <= high:
        problems.append(f"review.stable_after_s is a whole number of seconds from {low} to {high}")
    else:
        stable = value
    out.review = ReviewBar(min_confidence=confidence, severities=severities,
                           when_clean=when_clean, stable_after_s=stable)


def _text(doc: dict, key: str, problems: list[str]) -> str:
    value = doc.get(key)
    if not isinstance(value, str) or not value.strip():
        problems.append(f"{key} is required (text)")
        return ""
    return " ".join(value.split())


def load_bot(workspace: Path, bot_id: str, text: Optional[str] = None) -> BotDefinition:
    """The definition of Bot *bot_id*, with every problem listed. Never raises. With
    *text*, that text is checked as its ``bot.yaml`` instead of the file (a change is
    checked before it is written: ``store.remove_input``)."""
    from core.bots.inputs import INPUT_KINDS
    out = BotDefinition(id=str(bot_id))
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

    _runtime(doc.get("runtime"), out, problems)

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

    headline = doc.get("headline")
    if headline is not None:
        if not isinstance(headline, str) or not _MEASURE_RE.fullmatch(headline):
            problems.append(f"headline {headline!r} is not a measure id (a-z, 0-9 and _)")
        else:
            out.headline = headline

    report = doc.get("report", "weekly")
    if report not in REPORTS:
        problems.append(f"report is one of {', '.join(REPORTS)}")
    else:
        out.report = report

    method = doc.get("method")
    if method is not None:
        if not isinstance(method, str) or not _METHOD_RE.fullmatch(method) \
                or any(part in ("", ".", "..") for part in method.split("/")):
            problems.append(f"method {method!r} is not <skill>/<file>.md (a skill folder, then a "
                            "file inside it)")
        else:
            out.method = method
    _review(doc.get("review"), out, problems)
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
