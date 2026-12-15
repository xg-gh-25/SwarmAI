"""The Bots' protected store: what only the person changes (design §3, §6).

Everything here sits under ``<app data>/state/pipeline_agent_audit/bots/``, inside the
directory the audit write gate already denies to every agent session's file-tool
writes (``security_hooks.create_audit_marker_write_gate``; Bash is not parsed), next to the retired
Brain rules' verification records (``person_words.rules_dir``). An unattended session cannot
write it either: it has no file-writing tool, and its Bash runs only the allowlist of
``core.unattended_gate``. A scheduled job's sandbox writes only the workspace and the
temp dir. The only writers are the routes in ``routers.bots``, which refuse any caller
but the person (``core.caller_identity.require_person``), for proposals and the ledger the
Bot executor, and, once, when a Bot is made from a product template
(``core.bots.templates``): its default policy and the acceptance of the shipped SOP.

Per Bot (``<bots>/<id>/``):

- ``policy.json``   ``{"policy": {...}, "at"}`` — the policy (``core.bots.policy``). Its
  ``auto_classes`` (the reply classes the Bot sends itself, B5) change only through
  ``add_auto_class`` (called by the Bot page's approve route alone, after the person read
  the proposal) and ``remove_auto_class`` (a demotion: that route's demote, or the
  executor when a reply went wrong); ``set_policy`` keeps them as stored and refuses a
  body that names a class not stored (a body without one, or with fewer — say a class
  demoted while the editor was open — keeps the stored list: a class leaves only by a
  demotion, which records why). One lock orders these read-modify-writes in the process;
- ``goal.jsonl``    one line per goal set: ``{"said", "key", "source", "event", "at"}``.
  The words are verified once, when set (``set_goal``): they must be whole sentences
  (``person_words.whole_sentences``) of the person's own text — the latest user
  message of the owner session named, one named message of it (a chat draft's
  ``goal_event``: a ``user_message`` event of that session), or the text the person typed on the Bot page
  (the caller check proves the desktop UI sent it). ``key`` is
  ``person_words.quote_key(said)``; a line whose key does not match its words is
  never the goal. Without one the Bot works to its default goal, the ``keeps`` line of its
  definition (design 2026-12-14-bots-restart-reconcile D1: read when a prompt is built,
  ``core.bots.research.goal_line``, and never written here);
- ``accepted.json`` ``{"sop": {"sha", "text", "at"}, "scripts": {measure: sha}, "inputs":
  [kind], "at"}`` and, for a Bot whose definition names a review ``method``, ``"method":
  {"name", "sha", "text", "at"}`` (a copy of the method's text, ``core.bots.method``) and
  for one with the ``code_review`` input ``"review_scope": [package or repository]``
  (``method.review_scope``) — the SOP text, measure script hashes and inputs the person accepted
  (each acceptance also records the hash of ``bot.yaml`` as it is: from then on the
  definition is a protected record; a proposal's text is written into ``SOP.md`` only once
  every check passed); a
  wake uses this SOP text, runs a script only while its hash matches and reads only these
  inputs (a record without ``inputs``: ``inputs.LEGACY_ACCEPTED_INPUTS``). Accepting the
  SOP keeps the inputs accepted before; only ``add_input`` (the Bot page's "add
  calendar") adds one, to ``bot.yaml`` and to this list, leaving the SOP and scripts as
  accepted (and the product template's seed, for the definition it wrote); only
  ``remove_input`` (the person, from the Bot's settings) takes one out of both;
- ``state.json``    ``{"paused": bool, "at", "resumed_at"}`` — a Bot runs unless the person
  paused it (one whose last ``ledger.FAILURE_STREAK`` wakes since ``resumed_at`` failed
  has them named in its status and still wakes; a paused one stays paused through every
  start of the backend);
  every acceptance writes one when there is none (not paused, no resume), so a removed
  ``state.json`` is seen as a change;
- ``watch.json``    ``{"people": [...], "projects": [...], "at"}`` — the people (ids or
  names) and projects (Brain ids) the person wants to hear about (design §8.2 D), set on
  the Bot page;
- ``proposals/<id>.json`` an SOP change the Bot proposed (written by the executor),
  shown whole on the Bot page until the person accepts it; accepting names the hash of the
  text shown, and the SOP is written by a rename, never through a link;
- ``ledger.jsonl``  the Bot's ledger (``core.bots.ledger``);
- ``hosting.json``  where the Host pushed the Bot when its home is another machine
  (``core.bots.hosting``: the machine, the package digest, its lease).

And ``brain_visibility.json`` ``{brain: "internal-ok" | "owner-only"}`` for every Brain:
a Brain with no row is ``owner-only``; and ``brain_harness.json`` ``{brain: "shown" |
"hidden"}``: whether SwarmAI shows in the repositories a Brain binds (design
2026-12-15-brain-publication D2). A Brain with no row is ``shown`` (SwarmAI signs what it
writes there); an unknown value, or a file that cannot be read, reads as ``hidden``, with a
warning. ``hidden`` drives the attribution carriers (``core.repo_attribution``) and SHIP's
harness check (``core.ship_engine``). Its writes record its hash like the others
(``core.bots.record_hashes``, ``OTHER_GLOBAL_KINDS``), but its reader checks it, not a Bot
wake: content the person's route did not write reads as every Brain hidden. The General
Brain binds no repository and has no row.

Files are replaced whole (temp file + rename), so a reader never sees half of one.
Each write of ``policy.json``, ``goal.jsonl``, ``accepted.json``, ``state.json``,
``watch.json``, ``brain_visibility.json`` and ``brain_harness.json`` here also records the file's sha256
(``core.bots.record_hashes.note``, under its ``WRITE_LOCK``), and so does every acceptance
and input change for the Bot's ``bot.yaml`` (through ``core.bots.definition_io``): a wake
that finds any other content does not run until the person confirms it on the Bots page
(design 2026-12-01-bots-entry §4A.2 B, closeout §5.6); ``brain_harness.json`` is checked by
its own reader instead (above).

Public: ``bots_root``, ``bot_store_dir``, ``get_policy``, ``set_policy``, ``get_goal``,
``set_goal``, ``check_goal``, ``GoalError``, ``brain_visibility``, ``all_visibility``,
``set_brain_visibility``, ``VISIBILITIES``, ``brain_harness``, ``all_harness``,
``harness_of``, ``harness_brains``, ``set_brain_harness``, ``HARNESS_VALUES``, ``get_accepted``, ``accept``, ``add_input``,
``remove_input``, ``AcceptError``,
``get_watch``, ``set_watch``, ``WatchError``, ``add_auto_class``, ``remove_auto_class``,
``is_paused``, ``set_paused``, ``resumed_at``, ``add_proposal``, ``list_proposals``
(each with the ``sha`` of its text), ``sha256_file``.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import secrets
import tempfile
import threading
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

from core.bots.definition import (SOP_FILE, bot_dir, load_bot, script_path,
                                  valid_bot_id)
from core.bots.policy import (INTERNAL_OK, OWNER_ONLY, Policy, PolicyError, parse_auto_class,
                              parse_policy, policy_to_dict)

logger = logging.getLogger(__name__)

VISIBILITIES = (INTERNAL_OK, OWNER_ONLY)
VISIBILITY_FILE = "brain_visibility.json"
HARNESS_SHOWN, HARNESS_HIDDEN = "shown", "hidden"
HARNESS_VALUES = (HARNESS_SHOWN, HARNESS_HIDDEN)
HARNESS_FILE = "brain_harness.json"
MAX_GOAL_CHARS = 2000
MAX_PROPOSAL_CHARS = 20_000


class GoalError(ValueError):
    """Why a goal was not set."""


class AcceptError(ValueError):
    """Why an acceptance was not recorded."""


class RecordsChanged(AcceptError):
    """An acceptance refused because protected records of the Bot changed outside the
    Bots page (``core.bots.record_hashes.changed``): ``kinds`` names them. The person
    looks at them and confirms them on the Bots page first."""

    def __init__(self, kinds: list[str]):
        from core.bots.record_hashes import WORDS
        self.kinds = list(kinds)
        named = ", ".join(WORDS.get(k, k) for k in self.kinds)
        super().__init__(f"not accepted: {named} changed outside the Bots page. Look at the "
                         "change on the Bots page and confirm it first, then accept")


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def bots_root() -> Path:
    from config import get_app_data_dir
    return Path(get_app_data_dir()) / "state" / "pipeline_agent_audit" / "bots"


def bot_store_dir(bot_id: str) -> Path:
    if not valid_bot_id(bot_id):
        raise ValueError(f"not a Bot id: {bot_id!r}")
    return bots_root() / bot_id


def _read_json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    except (OSError, ValueError):
        logger.warning("bots store: %s unreadable", path)
        return None


def _write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=f".{path.name}.", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(value, fh, ensure_ascii=False, indent=1, sort_keys=True)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def sha256_file(path: Path) -> Optional[str]:
    try:
        return hashlib.sha256(Path(path).read_bytes()).hexdigest()
    except OSError:
        return None


# ── policy ───────────────────────────────────────────────────────────────────

def get_policy(bot_id: str) -> Optional[Policy]:
    """The Bot's policy, or None when none was set or the stored one cannot be read. An
    ``auto_classes`` entry that no longer parses (a class shape that changed) is dropped
    and logged: that class is not automatic, the rest of the policy stands."""
    data = _read_json(bot_store_dir(bot_id) / "policy.json")
    if not isinstance(data, dict):
        return None
    raw = data.get("policy")
    try:
        return parse_policy(raw)
    except ValueError:
        pass
    if isinstance(raw, dict) and isinstance(raw.get("auto_classes"), list):
        kept = []
        for entry in raw["auto_classes"]:
            try:
                kept.append(parse_auto_class(entry))
            except ValueError:
                logger.warning("bots store: an auto class of %s no longer parses; dropped", bot_id)
        try:
            return parse_policy({**raw, "auto_classes": kept})
        except ValueError:
            pass
    logger.warning("bots store: the policy of %s is not valid; treated as none", bot_id)
    return None


#: orders every read-modify-write of a policy.json in this process (the routes run on the
#: nav pool, a wake's demotion on the bots pool); always taken after
#: ``record_hashes.WRITE_LOCK`` (a draft's enable holds that one throughout)
_POLICY_LOCK = threading.Lock()


def _class_keys(classes) -> list[str]:
    return sorted(json.dumps(c, sort_keys=True) for c in classes)


def _write_policy(bot_id: str, policy: Policy) -> None:
    from core.bots import record_hashes
    with record_hashes.WRITE_LOCK:
        _write_json(bot_store_dir(bot_id) / "policy.json",
                    {"policy": policy_to_dict(policy), "at": _now()})
        record_hashes.note(bot_id, "policy")


def set_policy(bot_id: str, raw: Any) -> Policy:
    """Replace the Bot's policy, keeping its stored ``auto_classes`` (module docstring).
    Raises PolicyError (nothing written), also when *raw* names an auto class that is not
    stored."""
    from core.bots import record_hashes
    policy = parse_policy(raw)
    with record_hashes.WRITE_LOCK, _POLICY_LOCK:
        current = get_policy(bot_id)
        stored = current.auto_classes if current is not None else ()
        if set(_class_keys(policy.auto_classes)) - set(_class_keys(stored)):
            raise PolicyError("auto_classes change only by approving a proposal or demoting a "
                              "class on the Bot page")
        policy = replace(policy, auto_classes=tuple(stored))
        _write_policy(bot_id, policy)
    return policy


def add_auto_class(bot_id: str, entry: Any) -> Policy:
    """Add one approved reply class to the policy (module docstring: only the approve
    route calls this). Raises PolicyError when the entry is not a class or the Bot has no
    policy; adding one already there changes nothing."""
    from core.bots import record_hashes
    parsed = parse_auto_class(entry)
    with record_hashes.WRITE_LOCK, _POLICY_LOCK:
        current = get_policy(bot_id)
        if current is None:
            raise PolicyError("the Bot has no policy")
        if parsed in current.auto_classes:
            return current
        policy = parse_policy({**policy_to_dict(current),
                               "auto_classes": [*current.auto_classes, parsed]})
        _write_policy(bot_id, policy)
    return policy


def remove_auto_class(bot_id: str, class_id: str) -> Optional[dict]:
    """Take reply class *class_id* (``ladder.ReplyClass.id``) out of the policy: the
    removed entry, or None when it is not there (nothing written)."""
    from core.bots import record_hashes
    from core.bots.ladder import ReplyClass
    with record_hashes.WRITE_LOCK, _POLICY_LOCK:
        current = get_policy(bot_id)
        if current is None:
            return None
        keep, removed = [], None
        for entry in current.auto_classes:
            cls = ReplyClass.from_dict(entry)
            if removed is None and cls is not None and cls.id == class_id:
                removed = entry
            else:
                keep.append(entry)
        if removed is None:
            return None
        _write_policy(bot_id, replace(current, auto_classes=tuple(keep)))
    return dict(removed)


# ── goal ─────────────────────────────────────────────────────────────────────

def get_goal(bot_id: str) -> Optional[dict]:
    """The Bot's goal ``{said, source, at}``: the last line whose key matches its words.
    None: the person set none, and the Bot works to its default goal (module docstring)."""
    from core.person_words import quote_key
    try:
        lines = (bot_store_dir(bot_id) / "goal.jsonl").read_text(encoding="utf-8").splitlines()
    except OSError:
        return None
    for line in reversed(lines):
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if (isinstance(row, dict) and isinstance(row.get("said"), str) and row["said"].strip()
                and row.get("key") == quote_key(row["said"])):
            return {"said": row["said"], "source": row.get("source"), "at": row.get("at")}
    return None


def _session_text(session_id: str) -> tuple[str, str]:
    from core import session_inputs
    event = session_inputs.latest_user_event_id(session_id)
    if not event:
        raise GoalError("that session has no message of yours to take the goal from")
    text = session_inputs.user_authored_text(event)
    if not text:
        raise GoalError("your message in that session cannot be read back")
    return event, text


def _event_text(session_id: str, event_id: str) -> str:
    from core import session_inputs
    text = session_inputs.user_authored_text(event_id, session_id)
    if not text:
        raise GoalError("that message is not one you wrote in that chat, or it cannot be "
                        "read back")
    return text


def check_goal(said: str, *, session_id: Optional[str] = None,
               event_id: Optional[str] = None) -> tuple[str, str, str]:
    """``(said, event, source)`` when *said* may be the goal (module docstring): the
    person's typed words; the latest message of *session_id*; or, with *event_id* too,
    that message of *session_id* (a ``user_message`` event of that session, the person's
    own). Writes nothing. Raises GoalError."""
    from core.person_words import MIN_CHARS, _norm, whole_sentences
    said = (said or "").strip()
    if len(_norm(said)) < MIN_CHARS:
        raise GoalError(f"a goal needs at least {MIN_CHARS} characters of your words")
    if len(said) > MAX_GOAL_CHARS:
        raise GoalError(f"a goal is at most {MAX_GOAL_CHARS} characters")
    if event_id is not None and not session_id:
        raise GoalError("a message is checked only within its own chat")
    if session_id and event_id is not None:
        event, text, source = event_id, _event_text(session_id, event_id), "session"
    elif session_id:
        event, text = _session_text(session_id)
        source = "session"
    else:
        event, text, source = "", said, "typed"
    if not whole_sentences(said, text):
        raise GoalError("these words are not whole sentences of your message; a goal is "
                        "only what you said, whole sentences copied exactly")
    return said, event, source


def set_goal(bot_id: str, said: str, *, session_id: Optional[str] = None,
             event_id: Optional[str] = None) -> dict:
    """Set the Bot's goal to the person's words *said* (``check_goal``). Raises
    GoalError; then nothing is written."""
    from core.person_words import quote_key
    said, event, source = check_goal(said, session_id=session_id, event_id=event_id)
    row = {"said": said, "key": quote_key(said), "source": source, "event": event,
           "at": _now()}
    path = bot_store_dir(bot_id) / "goal.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    from core.bots import record_hashes
    with record_hashes.WRITE_LOCK:
        with path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(row, ensure_ascii=False) + "\n")
        record_hashes.note(bot_id, "goal")
    return {"said": said, "source": source, "at": row["at"]}


# ── Brain visibility ─────────────────────────────────────────────────────────

def all_visibility() -> dict[str, str]:
    """Every stored row; a Brain with none is owner-only (``brain_visibility``)."""
    data = _read_json(bots_root() / VISIBILITY_FILE)
    if not isinstance(data, dict):
        return {}
    return {str(k): v for k, v in data.items() if v in VISIBILITIES}


def brain_visibility(brain: str) -> str:
    return all_visibility().get(brain, OWNER_ONLY)


def set_brain_visibility(workspace: Path, brain: str, visibility: str) -> str:
    """Set a Brain's visibility: one read-modify-write of the global record under
    ``record_hashes.WRITE_LOCK``, its hash recorded. Raises ValueError for an unknown
    Brain or value."""
    from core.bots import record_hashes
    from core.project_agent_session import brain_dir
    if visibility not in VISIBILITIES:
        raise ValueError(f"visibility is one of {', '.join(VISIBILITIES)}")
    brain_dir(Path(workspace), brain)      # raises PinError (a ValueError) when no such Brain
    with record_hashes.WRITE_LOCK:
        rows = all_visibility()
        rows[brain] = visibility
        _write_json(bots_root() / VISIBILITY_FILE, rows)
        record_hashes.note(record_hashes.GLOBAL, "visibility")
    return visibility


# ── Brain harness: whether SwarmAI shows in a Brain's repositories ─────────────

def _harness_file() -> Path:
    return bots_root() / HARNESS_FILE


def _harness_value(brain: str, value: object) -> str:
    """A stored value as it reads: ``shown`` or ``hidden``; anything else is ``hidden``
    (the side that keeps SwarmAI out of sight), with a warning."""
    if value in HARNESS_VALUES:
        return str(value)
    logger.warning("bots store: the harness of Brain %s is not shown or hidden; it reads as "
                   "hidden", brain)
    return HARNESS_HIDDEN


def all_harness() -> "Optional[dict[str, str]]":
    """Every stored row, each value read as ``brain_harness`` reads it; ``{}`` when there
    is no file. None when every Brain reads as hidden, with a warning: the file is there but
    cannot be read as an object, or it is not what the person's route last wrote
    (``record_hashes.matches``: an edit outside the route, or a database that cannot be
    read), so an edit outside the route can only hide SwarmAI, never show it."""
    from core.bots import record_hashes
    path = _harness_file()
    with record_hashes.WRITE_LOCK:
        try:
            raw = path.read_bytes()
        except FileNotFoundError:
            return {}
        except OSError:
            logger.warning("bots store: %s unreadable; every Brain's harness reads as hidden", path)
            return None
        if record_hashes.matches("harness", hashlib.sha256(raw).hexdigest()) is not True:
            logger.warning("bots store: %s is not what the person last set; every Brain's "
                           "harness reads as hidden until the person sets one again", path)
            return None
    try:
        data = json.loads(raw.decode("utf-8"))
    except ValueError:
        logger.warning("bots store: %s unreadable; every Brain's harness reads as hidden", path)
        return None
    if not isinstance(data, dict):
        logger.warning("bots store: %s is not an object; every Brain's harness reads as "
                       "hidden", path)
        return None
    return {str(k): _harness_value(str(k), v) for k, v in data.items()}


def harness_of(rows: "Optional[dict[str, str]]", brain: str) -> str:
    """*brain*'s harness in a read of ``all_harness`` (*rows*; None: the record cannot be
    read, and every Brain reads as hidden)."""
    if rows is None:
        return HARNESS_HIDDEN
    return rows.get(brain, HARNESS_SHOWN)


def brain_harness(brain: str) -> str:
    """``shown`` (no row: SwarmAI signs what it writes, as it always did) or ``hidden``
    (the person turned SwarmAI out of sight in the repositories this Brain binds). An
    unknown stored value, or a record that cannot be read, reads as ``hidden``."""
    return harness_of(all_harness(), brain)


def harness_brains(workspace: Path) -> "list[str]":
    """The Brains a harness is set for: those under ``Projects/`` (the General Brain binds
    no repository, so it has none), sorted."""
    from core.project_agent import GENERAL_BRAIN
    from core.bots.research import brain_catalog
    return sorted(b for b in brain_catalog(Path(workspace)) if b != GENERAL_BRAIN)


def set_brain_harness(workspace: Path, brain: str, value: str) -> str:
    """Set whether SwarmAI shows in a Brain's repositories: one read-modify-write of the
    global record under ``record_hashes.WRITE_LOCK``, its hash recorded
    (``record_hashes.note``; ``all_harness`` reads any other content as every Brain
    hidden). Raises ValueError for an unknown Brain or value, and for the General Brain,
    which binds no repository. A record that reads as every Brain hidden (``all_harness``
    None) is copied beside the new one as ``.corrupt-<time>`` first, and the new one says
    ``hidden`` for every other Brain under ``Projects/``, so the write changes only the
    Brain it names; the new file replaces the old by a rename, so no reader ever finds
    none."""
    from core.bots import record_hashes
    from core.project_agent import GENERAL_BRAIN
    from core.project_agent_session import brain_dir
    if value not in HARNESS_VALUES:
        raise ValueError(f"harness is one of {', '.join(HARNESS_VALUES)}")
    if brain == GENERAL_BRAIN:
        raise ValueError("the General Brain binds no repository, so it has no harness setting")
    brain_dir(Path(workspace), brain)      # raises PinError (a ValueError) when no such Brain
    with record_hashes.WRITE_LOCK:
        rows = all_harness()
        if rows is None:
            import shutil
            path = _harness_file()
            if path.exists():
                keep = path.with_name(f"{path.name}.corrupt-{int(datetime.now().timestamp())}")
                shutil.copy2(path, keep)
                logger.warning("bots store: the harness record that read as all hidden was "
                               "kept as %s", keep.name)
            projects = Path(workspace) / "Projects"
            rows = {d.name: HARNESS_HIDDEN for d in projects.iterdir() if d.is_dir()}
        rows[brain] = value
        _write_json(_harness_file(), rows)
        record_hashes.note(record_hashes.GLOBAL, "harness")
    return value


# ── accepted SOP and scripts ─────────────────────────────────────────────────

def _write_accepted(bot_id: str, record: dict) -> None:
    """Write the acceptance and record its hash (``core.bots.record_hashes``)."""
    from core.bots import record_hashes
    with record_hashes.WRITE_LOCK:
        _write_json(bot_store_dir(bot_id) / "accepted.json", record)
        record_hashes.note(bot_id, "accepted")


def get_accepted(bot_id: str) -> dict:
    data = _read_json(bot_store_dir(bot_id) / "accepted.json")
    return data if isinstance(data, dict) else {}


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _bot_folder(workspace: Path, bot_id: str) -> Path:
    """``Bots/<id>`` when neither it nor ``Bots`` is a link and it resolves where it
    says; raises AcceptError otherwise (the backend must never write through a link)."""
    folder = bot_dir(Path(workspace), bot_id)
    root = folder.parent
    if root.is_symlink() or folder.is_symlink() or not folder.is_dir():
        raise AcceptError(f"{folder.name} is not a plain Bot folder")
    if folder.resolve() != Path(workspace).resolve() / root.name / folder.name:
        raise AcceptError(f"{folder.name} is not a plain Bot folder")
    return folder


def _write_sop(folder: Path, text: str) -> None:
    """Replace ``SOP.md`` in *folder* with *text*: a new file next to it, then a rename,
    so a link at ``SOP.md`` is replaced, never followed."""
    fd, tmp = tempfile.mkstemp(prefix=".SOP.", dir=str(folder))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(text)
        os.replace(tmp, folder / SOP_FILE)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def _review_parts(workspace: Path, defn, inputs: list[str], method_sha: Optional[str]) -> dict:
    """The review parts of an acceptance (module docstring): the method's copy and the
    review scope, for a definition that has them. Raises AcceptError."""
    from core.bots import method
    from core.bots.inputs import CODE_REVIEW
    out: dict = {}
    if defn.method:
        prior = get_accepted(defn.id).get("method")
        if method_sha is None:
            # nothing shown, nothing new accepted: the copy the person accepted before stays
            # (an SOP proposal accepted later never takes a method they did not see)
            if not (isinstance(prior, dict) and prior.get("name") == defn.method and prior.get("text")):
                raise AcceptError("the review method was not shown to you: open it and accept it")
            out["method"] = dict(prior)
        else:
            try:
                got = method.read_method(defn.method)
            except method.MethodError as exc:
                raise AcceptError(f"the method cannot be accepted: {exc}") from None
            if got["sha"] != method_sha:
                raise AcceptError("the method changed after you opened it: open it again")
            out["method"] = {**got, "at": _now()}
    if CODE_REVIEW in inputs:
        out["review_scope"] = method.review_scope(Path(workspace), get_policy(defn.id))
    return out


def accept(workspace: Path, bot_id: str, proposal_id: Optional[str] = None,
           proposal_sha: Optional[str] = None, *, inputs: Optional[list[str]] = None,
           expect: Optional[tuple[str, dict]] = None, method_sha: Optional[str] = None) -> dict:
    """The person accepts the Bot as it is: its SOP text and the hash of each measure
    script are recorded. With *proposal_id*, the proposed SOP is first written to
    ``Bots/<id>/SOP.md``, only when *proposal_sha* is the hash of the text the page showed.
    The accepted inputs stay the ones accepted before (those the definition still lists):
    an input a session wrote into ``bot.yaml`` is accepted only by ``add_input``, the
    page's own click for it. *inputs*: the inputs to accept, for the product template's
    seed only (the definition it wrote itself) and a draft's enable (``core.bots.drafts``).
    *expect*: ``(sop_sha, {measure: sha})`` the person was shown; anything else on disk
    is refused right before the record is written. A protected record of the Bot changed
    outside the Bots page (``record_hashes.changed``) is refused before anything is
    written (``RecordsChanged``, naming them): accepting would make a ``bot.yaml`` nobody
    looked at the protected one. A definition with a review ``method`` gets the copy of its
    text as the skill holds it now when *method_sha* is the sha the person was shown (any
    other is refused); without *method_sha* it keeps the copy accepted before, and with
    none before it is refused: a method is never accepted unseen. One with the
    ``code_review`` input gets the review scope its policy's Brains bind
    (``core.bots.method``). Raises AcceptError; then nothing is recorded."""
    from core.bots import record_hashes
    defn = load_bot(Path(workspace), bot_id)
    if defn.problems:
        raise AcceptError("the definition has problems: " + "; ".join(defn.problems))
    folder = _bot_folder(Path(workspace), bot_id)
    sop_path = folder / SOP_FILE
    proposal = None
    if proposal_id is not None:
        proposal = _proposal(bot_id, proposal_id)
        if proposal is None:
            raise AcceptError("no such proposal")
        if not proposal_sha or proposal_sha != _sha(proposal["text"]):
            raise AcceptError("this is not the proposal you were shown")
        sop = proposal["text"]
    else:
        sop = _read_sop(sop_path)
    if not sop.strip():
        raise AcceptError(f"{SOP_FILE} is empty")
    scripts = {}
    for measure in defn.measures:
        sha = sha256_file(script_path(Path(workspace), bot_id, measure))
        if sha is None:
            raise AcceptError(f"the script of measure {measure} cannot be read")
        scripts[measure] = sha
    from core.bots.inputs import accepted_inputs
    keep = set(inputs) if inputs is not None else accepted_inputs(get_accepted(bot_id))
    if expect is not None and (_sha(sop) != expect[0] or scripts != dict(expect[1])):
        raise AcceptError(f"{SOP_FILE} or a script changed after you opened it: open it again")
    with record_hashes.WRITE_LOCK:
        # a protected record written outside the Bots page (a bot.yaml a session rewrote)
        # is never made the protected one by an acceptance: the person confirms it first
        try:
            changed = record_hashes.changed(bot_id)
        except record_hashes.RecordsUnchecked:
            raise AcceptError("the Bot's records cannot be checked now: try again") from None
        if changed:
            raise RecordsChanged(changed)
        # every check passed: only now is a proposal written into SOP.md, and the file
        # read back is what is accepted
        if proposal is not None:
            _write_sop(folder, proposal["text"])
            if _read_sop(sop_path) != proposal["text"]:
                raise AcceptError(f"{SOP_FILE} changed while it was written: open it again")
        now = _now()
        accepted_kinds = [k for k in defn.inputs if k in keep]
        record = {"sop": {"sha": _sha(sop), "text": sop, "at": now}, "scripts": scripts,
                  "inputs": accepted_kinds, "at": now,
                  **_review_parts(Path(workspace), defn, accepted_kinds, method_sha)}
        _write_accepted(bot_id, record)
        # the person accepted the Bot as its definition is now: its bot.yaml is protected
        # from here on (core.bots.record_hashes, closeout §5.6)
        record_hashes.note(bot_id, "definition")
        state = bot_store_dir(bot_id) / "state.json"
        if not state.exists():
            # an accepted Bot always has its state, so a removed one is seen (it would
            # resume a paused Bot); not paused, and no resume (the streak is as it was)
            _write_json(state, {"paused": False, "at": now, "resumed_at": None})
            record_hashes.note(bot_id, "state")
    if proposal_id is not None:
        _mark_proposal(bot_id, proposal_id, now)
    return record


def _read_sop(sop_path: Path) -> str:
    try:
        if sop_path.is_symlink():
            raise OSError("a symlink")
        return sop_path.read_text(encoding="utf-8")
    except (OSError, UnicodeError):
        raise AcceptError(f"{SOP_FILE} cannot be read") from None


def add_input(workspace: Path, bot_id: str, kind: str) -> dict:
    """The person adds input *kind* to their Bot from the Bot page: ``bot.yaml`` gets it
    (``definition.with_input``; the file is replaced by a rename, never written through a
    link, and nothing else in it changes) and the acceptance lists it. The accepted SOP
    and scripts stay as they were: this click accepts the input, not a SOP a session may
    have changed meanwhile. Returns the acceptance record; raises AcceptError (then
    nothing is changed)."""
    from dataclasses import replace

    from core.bots import definition_io
    from core.bots.definition import DEFINITION_FILE, with_input
    from core.bots.inputs import INPUT_KINDS, accepted_inputs
    ws = Path(workspace)
    if kind not in INPUT_KINDS:
        raise AcceptError(f"unknown input {kind!r}")
    before = load_bot(ws, bot_id)
    if before.problems:
        raise AcceptError("the definition has problems: " + "; ".join(before.problems))
    folder = _bot_folder(ws, bot_id)
    path = folder / DEFINITION_FILE
    if kind not in before.inputs:
        try:
            if path.is_symlink():
                raise OSError("a symlink")
            raw = path.read_bytes()
            old = raw.decode("utf-8")            # line endings kept as they are
        except (OSError, UnicodeError):
            raise AcceptError(f"{DEFINITION_FILE} cannot be read") from None
        try:
            new = with_input(old, kind)
        except ValueError as exc:
            raise AcceptError(str(exc)) from None
        old_sha = hashlib.sha256(raw).hexdigest()
        try:
            definition_io.replace_enabled(ws, bot_id, new, expect_sha=old_sha)
        except definition_io.DefinitionChanged:
            raise AcceptError(f"{DEFINITION_FILE} changed meanwhile: try again") from None
        after = load_bot(ws, bot_id)
        if after.problems or replace(after, inputs=before.inputs) != before \
                or after.inputs != [*before.inputs, kind]:
            definition_io.replace_enabled(ws, bot_id, old,
                                          expect_sha=hashlib.sha256(new.encode("utf-8")).hexdigest())
            raise AcceptError(f"{kind} could not be added to {DEFINITION_FILE} on its own")
        before = after
    accepted = get_accepted(bot_id)
    have = accepted_inputs(accepted) | {kind}
    record = {**accepted, "inputs": [k for k in before.inputs if k in have], "inputs_at": _now()}
    from core.bots.inputs import CODE_REVIEW
    if kind == CODE_REVIEW:
        # the person's click adds the reviews of what the Bot's Brains bind now
        from core.bots import method
        record["review_scope"] = method.review_scope(ws, get_policy(bot_id))
    _write_accepted(bot_id, record)
    return record


def remove_input(workspace: Path, bot_id: str, kind: str) -> dict:
    """The person takes input *kind* away from their Bot (design 2026-12-01-bots-entry §3):
    ``bot.yaml`` loses it and the triggers on it (``definition.without_input``; replaced by
    a rename, nothing else in it changes) and the acceptance no longer lists it. The
    accepted SOP and scripts stay; the input's cursor stays in the ledger, so adding it
    back reads on from there. Its last input cannot be taken away (that is pausing it).
    Returns the acceptance record; raises AcceptError: nothing is changed, except when
    ``bot.yaml`` changed between its checks and its write (``definition_io``
    ``DefinitionChanged``): the acceptance, written first, no longer lists the input
    (so it is not read) and taking it away again edits ``bot.yaml`` only."""
    from dataclasses import replace

    from core.bots import definition_io
    from core.bots.definition import DEFINITION_FILE, without_input
    from core.bots.inputs import INPUT_KINDS, accepted_inputs
    ws = Path(workspace)
    if kind not in INPUT_KINDS:
        raise AcceptError(f"unknown input {kind!r}")
    before = load_bot(ws, bot_id)
    if before.problems:
        raise AcceptError("the definition has problems: " + "; ".join(before.problems))
    accepted = get_accepted(bot_id)
    have = accepted_inputs(accepted)
    if kind not in before.inputs and kind not in have:
        raise AcceptError(f"{kind} is not one of this Bot's inputs")
    if not [k for k in before.inputs if k != kind and k in have]:
        raise AcceptError("this is the Bot's last input: pause the Bot instead")
    folder = _bot_folder(ws, bot_id)
    path = folder / DEFINITION_FILE
    new = None
    raw = b""
    if kind in before.inputs:
        try:
            if path.is_symlink():
                raise OSError("a symlink")
            raw = path.read_bytes()
            old = raw.decode("utf-8")            # line endings kept as they are
        except (OSError, UnicodeError):
            raise AcceptError(f"{DEFINITION_FILE} cannot be read") from None
        try:
            new = without_input(old, kind)
        except ValueError as exc:
            raise AcceptError(str(exc)) from None
        # checked before anything is written: only this input and its triggers go
        after = load_bot(ws, bot_id, text=new)
        expected = replace(before, inputs=[k for k in before.inputs if k != kind],
                           triggers=[t for t in before.triggers if not (t.kind == "input" and t.value == kind)])
        if after.problems or after != expected:
            raise AcceptError(f"{kind} could not be taken out of {DEFINITION_FILE} on its own")
        try:
            unchanged = path.read_bytes() == raw
        except OSError:
            unchanged = False
        if not unchanged:
            raise AcceptError(f"{DEFINITION_FILE} changed meanwhile: try again")
    # the acceptance first: it is what a wake reads, so once it is written the input is no
    # longer read even if bot.yaml cannot be written after it (taking it away again then
    # edits bot.yaml only)
    record = {**accepted, "inputs": [k for k in before.inputs if k in have and k != kind],
              "inputs_at": _now()}
    _write_accepted(bot_id, record)
    if new is not None:
        try:
            definition_io.replace_enabled(ws, bot_id, new, expect_sha=hashlib.sha256(raw).hexdigest())
        except definition_io.DefinitionChanged:
            raise AcceptError(f"{DEFINITION_FILE} changed meanwhile: try again") from None
    return record


# ── watch list ───────────────────────────────────────────────────────────────

MAX_WATCH = 50
WATCH_CHARS = 100


class WatchError(ValueError):
    """Why a watch list was not accepted."""


def get_watch(bot_id: str) -> dict:
    """``{"people": [...], "projects": [...]}``; both empty when none was set."""
    data = _read_json(bot_store_dir(bot_id) / "watch.json")
    data = data if isinstance(data, dict) else {}
    return {k: [str(v) for v in data.get(k) or [] if isinstance(v, str) and v]
            for k in ("people", "projects")}


def set_watch(bot_id: str, raw: Any) -> dict:
    """Replace the watch list. Raises WatchError (nothing written)."""
    if not isinstance(raw, dict) or set(raw) - {"people", "projects"}:
        raise WatchError("a watch list holds people and projects")
    out: dict[str, list[str]] = {}
    for key in ("people", "projects"):
        values = raw.get(key) or []
        if not isinstance(values, list) or not all(isinstance(v, str) for v in values):
            raise WatchError(f"{key} is a list of names")
        clean = list(dict.fromkeys(" ".join(v.split()) for v in values if v.strip()))
        if len(clean) > MAX_WATCH:
            raise WatchError(f"at most {MAX_WATCH} {key}")
        if any(len(v) > WATCH_CHARS for v in clean):
            raise WatchError(f"a name is at most {WATCH_CHARS} characters")
        out[key] = clean
    from core.bots import record_hashes
    with record_hashes.WRITE_LOCK:
        _write_json(bot_store_dir(bot_id) / "watch.json", {**out, "at": _now()})
        record_hashes.note(bot_id, "watch")
    return out


# ── paused ───────────────────────────────────────────────────────────────────

def is_paused(bot_id: str) -> bool:
    data = _read_json(bot_store_dir(bot_id) / "state.json")
    return bool(data.get("paused")) if isinstance(data, dict) else False


def set_paused(bot_id: str, paused: bool) -> None:
    """Pause the Bot, or resume it: resuming also starts its failure streak again
    (``resumed_at``), so a Bot's failed wakes are no longer named until it fails again."""
    from core.bots import record_hashes
    with record_hashes.WRITE_LOCK:
        prev = _read_json(bot_store_dir(bot_id) / "state.json")
        prev = prev if isinstance(prev, dict) else {}
        now = _now()
        _write_json(bot_store_dir(bot_id) / "state.json",
                    {"paused": bool(paused), "at": now,
                     "resumed_at": prev.get("resumed_at") if paused else now})
        record_hashes.note(bot_id, "state")


def resumed_at(bot_id: str) -> Optional[str]:
    data = _read_json(bot_store_dir(bot_id) / "state.json")
    value = data.get("resumed_at") if isinstance(data, dict) else None
    return value if isinstance(value, str) else None


# ── proposals (the executor writes, the person accepts) ──────────────────────

def add_proposal(bot_id: str, text: str, *, wake: str = "") -> str:
    """Record an SOP the Bot proposes; returns its id. Called by the executor only."""
    pid = secrets.token_hex(6)
    _write_json(bot_store_dir(bot_id) / "proposals" / f"{pid}.json",
                {"id": pid, "kind": "sop", "text": str(text)[:MAX_PROPOSAL_CHARS],
                 "wake": wake, "at": _now(), "accepted_at": None})
    return pid


def _proposal(bot_id: str, proposal_id: str) -> Optional[dict]:
    if not isinstance(proposal_id, str) or not proposal_id.isalnum():
        return None
    data = _read_json(bot_store_dir(bot_id) / "proposals" / f"{proposal_id}.json")
    return data if isinstance(data, dict) and isinstance(data.get("text"), str) else None


def _mark_proposal(bot_id: str, proposal_id: str, when: str) -> None:
    data = _proposal(bot_id, proposal_id)
    if data is not None:
        data["accepted_at"] = when
        _write_json(bot_store_dir(bot_id) / "proposals" / f"{proposal_id}.json", data)


def list_proposals(bot_id: str) -> list[dict]:
    """The Bot's proposals not yet accepted, oldest first."""
    folder = bot_store_dir(bot_id) / "proposals"
    try:
        files = sorted(folder.glob("*.json"))
    except OSError:
        return []
    out = [{**d, "sha": _sha(d["text"])} for d in (_read_json(f) for f in files)
           if isinstance(d, dict) and isinstance(d.get("text"), str) and not d.get("accepted_at")]
    return sorted(out, key=lambda d: str(d.get("at") or ""))


def decline_proposal(bot_id: str, proposal_id: str) -> bool:
    """The person declines SOP proposal *proposal_id* on the Bot page (the decline route
    of ``routers.bots``): it gets ``declined_at`` and ``SOP.md`` stays as it is. False when
    there is no such proposal or it is decided already (accepted or declined), and then
    nothing is written. ``list_proposals`` still returns a declined one (with its
    ``declined_at``); the Bot page lists only those still waiting."""
    data = _proposal(bot_id, proposal_id)
    if data is None or data.get("accepted_at") or data.get("declined_at"):
        return False
    data["declined_at"] = _now()
    _write_json(bot_store_dir(bot_id) / "proposals" / f"{proposal_id}.json", data)
    return True
