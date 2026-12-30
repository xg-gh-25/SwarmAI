"""The Bots' protected store: what only the person changes (design §3, §6).

Everything here sits under ``<app data>/state/pipeline_agent_audit/bots/``, inside the
directory the audit write gate already denies to every agent session's file-tool
writes (``security_hooks.create_audit_marker_write_gate``; Bash is not parsed), next to the retired
Brain rules' verification records. An unattended session cannot
write it either: it has no file-writing tool, and its Bash runs only the allowlist of
``core.unattended_gate``. A scheduled job's sandbox writes only the workspace and the
temp dir. The only writers are the routes in ``routers.bots``, which refuse any caller
but the person (``core.caller_identity.require_person``), for proposals and the ledger the
Bot executor, and, once, when a Bot is made from a product template
(``core.bots.templates``): the acceptance of the shipped SOP.

Per Bot (``<bots>/<id>/``):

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
- ``accepted.json`` ``{"sop": {"sha", "text", "at"}, "inputs": [kind], "at"}`` and what the plugins of its
  inputs keep with it (``contract.Definition.accept``) — the SOP text and inputs the person accepted (an older version's
  record also has ``scripts``, never read)
  (each acceptance also records the hash of ``bot.yaml`` as it is: from then on the
  definition is a protected record; a proposal's text is written into ``SOP.md`` only once
  every check passed); a
  wake uses this SOP text and reads only these inputs (a record without ``inputs``: ``inputs.LEGACY_ACCEPTED_INPUTS``). Accepting the
  SOP keeps the inputs accepted before; only ``add_input`` (the Bot page's "add
  calendar") adds one, to ``bot.yaml`` and to this list, leaving the SOP as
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
- a **choice** a plugin declares (``manifest.Choice``), one file each: ``{<kind>: bool, "at"}``, a yes or
  a no of the person's (``chosen``, ``set_choice``; one with a file of another form says what in it is a
  yes, ``Choice.yes``). While none was ever made here the answer is the
  person's own under an older version, when the manifest says where that one kept it, as that version
  recorded it (its hash row, ``record_hashes.standing``); else no;
- ``proposals/<id>.json`` an SOP change the Bot proposed (written by the executor),
  shown whole on the Bot page until the person accepts it; accepting names the hash of the
  text shown, and the SOP is written by a rename, never through a link;
- ``ledger.jsonl``  the Bot's ledger (``core.bots.ledger``).

A Bot has no permission settings of its own (core.bots.actions): a ``policy.json`` in a
Bot's folder and a ``brain_visibility.json`` here, written by earlier versions, are left as
they are and never read, but for a choice kept there (above).

**A Bot whose plugin did not start is left as it is** (``whole``): every write here but a pause and the
ledger's own is refused with ``plugins.NotStarted``, since what its records mean cannot be read.

Files are replaced whole (temp file + rename), so a reader never sees half of one.
Each write of ``goal.jsonl``, ``accepted.json``, ``state.json``, ``watch.json`` and
a choice here also records the file's sha256
(``core.bots.record_hashes.note``, under its ``WRITE_LOCK``), and so does every acceptance
and input change for the Bot's ``bot.yaml`` (through ``core.bots.definition_io``): a wake
that finds any other content does not run until the person confirms it on the Bots page
(design 2026-12-01-bots-entry §4A.2 B, closeout §5.6).

Public: ``bots_root``, ``bot_store_dir``, ``has_records``, ``get_goal``,
``set_goal``, ``check_goal``, ``GoalError``, ``get_accepted``, ``accept``, ``add_input``,
``remove_input``, ``AcceptError``,
``get_watch``, ``set_watch``, ``WatchError``, ``chosen``, ``set_choice``, ``changed``, ``not_started``, ``whole``,
``is_paused``, ``set_paused``, ``resumed_at``, ``add_proposal``, ``list_proposals``
(each with the ``sha`` of its text).
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import secrets
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Optional

from core.bots import plugins
from core.bots.definition import SOP_FILE, BotDefinition, bot_dir, load_bot, valid_bot_id

logger = logging.getLogger(__name__)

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


def not_started(bot_id: str, defn: Optional[BotDefinition] = None, kinds: Iterable[str] = ()) -> Optional[plugins.Failed]:
    """The plugin that failed of those the Bot needs for what it reads, as it is defined now (*defn*) or was
    accepted, and for *kinds*; None when it has them all. Blocking (file reads)."""
    if not plugins.any_failed():
        return None
    from config import get_swarmws
    from core.bots.inputs import accepted_inputs
    defn = defn or load_bot(Path(get_swarmws()), bot_id)
    return plugins.failure_of(bot_id, {*defn.inputs, *accepted_inputs(get_accepted(bot_id)), *kinds}, defn.has)


def whole(bot_id: str, kinds: Iterable[str] = ()) -> None:
    """Raise ``plugins.NotStarted`` when a plugin the Bot needs failed (module docstring)."""
    failed = not_started(bot_id, kinds=kinds)
    if failed is not None:
        raise plugins.NotStarted(failed)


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


#: the files of a Bot's protected store, any of which makes the Bot the person's (an
#: older version's ``policy.json`` too: core.bots.templates)
_RECORD_FILES = ("policy.json", "goal.jsonl", "accepted.json", "state.json", "watch.json",
                 *(c.file for c in plugins.choices().values() if c.stops))


def has_records(bot_id: str) -> bool:
    """Whether the Bot's protected store holds any of its records (``_RECORD_FILES``)."""
    folder = bot_store_dir(bot_id)
    return any((folder / name).exists() or (folder / name).is_symlink() for name in _RECORD_FILES)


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
    from core.person_words import MIN_CHARS, long_enough, whole_sentences
    said = (said or "").strip()
    if not long_enough(said):
        raise GoalError(f"a goal needs at least {MIN_CHARS} characters of your words "
                        f"({MIN_CHARS // 2} Chinese, Japanese or Korean ones)")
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
    whole(bot_id)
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


# ── accepted SOP ─────────────────────────────────────────────────────────────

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


def confirm_kept(bot_id: str, *, trust: bool) -> None:
    """The person confirmed the Bot's records as they are (``record_hashes.confirm``, under its
    lock, before it records them): what the plugins keep with the acceptance follows the definition
    as it is now (``contract.Definition.confirm``). *trust* False: the acceptance itself was changed
    around the Bots page."""
    from config import get_swarmws
    accepted = get_accepted(bot_id)
    if not accepted:
        return
    defn, record = load_bot(Path(get_swarmws()), bot_id), accepted
    for _name, definition in plugins.having("definition"):
        record = definition.confirm(defn, record, trust, _now())
    if record != accepted:
        _write_accepted(bot_id, record)


def _kept(defn: BotDefinition, of: str, *args: Any) -> dict:
    """What the plugins keep with an acceptance (``contract.Definition``, its method *of*). Raises
    AcceptError with a plugin's reason to refuse."""
    out: dict = {}
    for _name, definition in plugins.having("definition"):
        try:
            out.update(getattr(definition, of)(*args))
        except ValueError as exc:
            raise AcceptError(str(exc)) from None
    return out


def accept(workspace: Path, bot_id: str, proposal_id: Optional[str] = None,
           proposal_sha: Optional[str] = None, *, inputs: Optional[list[str]] = None,
           expect: Optional[str] = None, **shown: Any) -> dict:
    """The person accepts the Bot as it is: its SOP text is recorded. With *proposal_id*, the proposed SOP is first written to
    ``Bots/<id>/SOP.md``, only when *proposal_sha* is the hash of the text the page showed.
    The accepted inputs stay the ones accepted before (those the definition still lists):
    an input a session wrote into ``bot.yaml`` is accepted only by ``add_input``, the
    page's own click for it. *inputs*: the inputs to accept, for the product template's
    seed only (the definition it wrote itself) and a draft's enable (``core.bots.drafts``).
    *expect*: the sha of the SOP text the person was shown; any other text is refused
    right before the record is written. A protected record of the Bot changed
    outside the Bots page (``record_hashes.changed``) is refused before anything is
    written (``RecordsChanged``, naming them): accepting would make a ``bot.yaml`` nobody
    looked at the protected one. *shown*: what the page showed of the parts the plugins keep
    (``contract.Definition.accept``: nothing of them is accepted unseen). Raises AcceptError; then nothing is recorded."""
    from core.bots import record_hashes
    whole(bot_id)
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
    from core.bots.inputs import accepted_inputs
    keep = set(inputs) if inputs is not None else accepted_inputs(get_accepted(bot_id))
    if expect is not None and _sha(sop) != expect:
        raise AcceptError(f"{SOP_FILE} changed after you opened it: open it again")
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
        record = {"sop": {"sha": _sha(sop), "text": sop, "at": now}, "inputs": accepted_kinds, "at": now,
                  **_kept(defn, "accept", Path(workspace), defn, accepted_kinds, get_accepted(bot_id), shown, now)}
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
    stays as it was: this click accepts the input, not a SOP a session may
    have changed meanwhile. Returns the acceptance record; raises AcceptError (then
    nothing is changed)."""
    from dataclasses import replace

    from core.bots import definition_io
    from core.bots.definition import DEFINITION_FILE, with_input
    from core.bots.inputs import INPUT_KINDS, accepted_inputs
    ws = Path(workspace)
    if kind not in INPUT_KINDS:
        raise AcceptError(f"unknown input {kind!r}")
    whole(bot_id, [kind])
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
    record.update(_kept(before, "add", ws, before, kind, record, record["inputs_at"]))
    _write_accepted(bot_id, record)
    return record


def remove_input(workspace: Path, bot_id: str, kind: str) -> dict:
    """The person takes input *kind* away from their Bot (design 2026-12-01-bots-entry §3):
    ``bot.yaml`` loses it and the triggers on it (``definition.without_input``; replaced by
    a rename, nothing else in it changes) and the acceptance no longer lists it. The
    accepted SOP stays; the input's cursor stays in the ledger, so adding it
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
    whole(bot_id, [kind])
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
    whole(bot_id)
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


# ── the choices plugins declare (manifest.Choice) ────────────────────────────

def chosen(bot_id: str, kind: str) -> bool:
    """Whether the person said yes to choice *kind* (module docstring). False for anything that cannot
    be read as a yes, and for one that stops no Bot (``Choice.stops``) when it is not the file the person's
    route wrote. Blocking."""
    from core.bots import record_hashes
    choice = plugins.choices()[kind]
    if not choice.stops:
        with record_hashes.WRITE_LOCK:
            return _says_yes(bot_id, choice) and record_hashes.standing(bot_id, kind) == "ours"
    return _says_yes(bot_id, choice)


def _says_yes(bot_id: str, choice: plugins.Choice) -> bool:
    try:
        data = json.loads((bot_store_dir(bot_id) / choice.file).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return _chosen_before(bot_id, choice)
    except (OSError, ValueError):
        logger.warning("bots store: the choice %s of %s is unreadable: no", choice.kind, bot_id)
        return False
    key, yes = choice.yes or (choice.kind, True)
    said = data.get(key) if isinstance(data, dict) else None
    return type(said) is type(yes) and said == yes


def _chosen_before(bot_id: str, choice: plugins.Choice) -> bool:
    """The choice the person made under an older version: its file says so and is the file that version
    recorded (a copy written or edited around it is nobody's choice), and they made none since (a
    removed file of now never brings this one back). Nothing else of the file is read."""
    from core.bots import record_hashes
    if choice.before is None or record_hashes.ever_noted(bot_id, choice.kind):
        return False
    file, keys, yes = choice.before
    value = _read_json(bot_store_dir(bot_id) / file)
    for key in keys:
        value = value.get(key) if isinstance(value, dict) else None
    return value == yes and record_hashes.standing(bot_id, Path(file).stem) == "ours"


def set_choice(bot_id: str, kind: str, yes: bool) -> bool:
    """The person's choice (``chosen``), written whole. Called by its route only."""
    from core.bots import record_hashes
    whole(bot_id)
    with record_hashes.WRITE_LOCK:
        _write_json(bot_store_dir(bot_id) / plugins.choices()[kind].file, {kind: yes is True, "at": _now()})
        record_hashes.note(bot_id, kind)
    return yes is True


# ── paused ───────────────────────────────────────────────────────────────────

def changed(bot_id: str) -> list[str]:
    """``record_hashes.changed``, for a plugin about to send: it may ask, never confirm."""
    from core.bots import record_hashes
    return record_hashes.changed(bot_id)


def is_paused(bot_id: str) -> bool:
    data = _read_json(bot_store_dir(bot_id) / "state.json")
    return bool(data.get("paused")) if isinstance(data, dict) else False


def set_paused(bot_id: str, paused: bool) -> None:
    """Pause the Bot, or resume it: resuming also starts its failure streak again
    (``resumed_at``), so a Bot's failed wakes are no longer named until it fails again. A pause
    is always written; a Bot whose plugin did not start is not resumed (``whole``)."""
    from core.bots import record_hashes
    if not paused:
        whole(bot_id)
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


def proposal_text(bot_id: str, proposal_id: str) -> Optional[str]:
    """The text of the Bot's proposal *proposal_id*, None when there is none (blocking: a
    file read)."""
    data = _proposal(bot_id, proposal_id)
    return data["text"] if data is not None else None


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
    whole(bot_id)
    data = _proposal(bot_id, proposal_id)
    if data is None or data.get("accepted_at") or data.get("declined_at"):
        return False
    data["declined_at"] = _now()
    _write_json(bot_store_dir(bot_id) / "proposals" / f"{proposal_id}.json", data)
    return True
