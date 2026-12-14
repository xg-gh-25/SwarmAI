"""Bot drafts: made from a template or in chat, enabled by the person on the Bots page
(design docs/design/2026-12-01-bots-entry.md §4, §4A.2, §4A.3; step 6).

A **draft** is a Bot folder (``Bots/<id>/``: ``bot.yaml``, ``SOP.md``, ``scripts/``) with a
``draft.json`` and no acceptance yet (``store.get_accepted`` empty). Nothing in the
protected store is written for it, so it never wakes (``runner.bot_status``: not started,
"a draft"). Two ways make one, both writing only workspace files:

- ``add_from_template(ws, template_id)``: copies a shipped template's files
  (``templates_root()/<id>/``: ``bot.yaml``, ``SOP.md`` and ``scripts/<measure>.py``,
  nothing else; its own ``policy.json`` is the proposal, not copied) into ``Bots/<id>/``
  -- through directory descriptors, never through a link, never over a file, the folder
  must not exist and the id must have no protected records (a Bot of that id is the
  person's to bring back) -- and writes ``draft.json`` (``made_by: "template"``; the goal
  is typed in the enable form). A failure leaves nothing it made. The legacy
  ``templates.seed_inbox_bot`` (the Inbox Bot made when the first conversation channel is
  connected) is left as it is;
- the chat skill ``s_bot-builder`` writes ``bot.yaml``, ``SOP.md`` and the scripts, then
  asks the daemon for the draft (``make_chat_draft``, ``POST /api/bots/{id}/draft`` with
  its session's caller key): the definition and the policy are checked, and the goal's
  message is found among what the person wrote in that session (its ``goal_event``);
  ``draft.json`` is written only when every check passes (``made_by: "s_bot-builder"``).

``draft.json``: ``{"v": 1, "made_by": "template" | "s_bot-builder", "at",
"proposed_policy": {...}}`` and, from chat, ``owner_session``, ``goal_event``,
``goal_said``. ``read_draft`` checks it: the version, the fields, a ``proposed_policy``
that ``core.bots.policy.parse_policy`` takes (so every action is one of ``ACTIONS`` and
``send_reply`` is never automatic). A draft with problems shows them and cannot be enabled.

``draft_view`` is what the enable form shows, all of it: the definition text, the SOP
whole with its sha, each measure script's code and sha, the proposed policy and where it
is looser than ``STRICTEST`` (``loosened``).

``goal_check`` (in the view) says whether a chat draft's ``goal_said`` is whole sentences
of its ``goal_event`` in its ``owner_session``: the form offers it only then, else the
person types the goal.

``enable(ws, bot_id, policy, goal, sop_sha, scripts, goal_from)`` (the person, ``POST
/api/bots/{id}/enable``) in order: the policy (the form's, which the person may have
edited), the goal (the person's words typed in the form, or a chat draft's checked
again against its message; left empty, none is written and the Bot works to its
default goal, the ``keeps`` line of its definition: ``research.goal_line``), the acceptance of the SOP and
scripts the form showed (a file changed since then is refused) and of the definition's
inputs -- each through ``core.bots.store``, so each records its hash
(``core.bots.record_hashes``). All of it under ``record_hashes.WRITE_LOCK``; the
acceptance, which makes it a Bot that wakes, is written last and checks the SOP and
scripts against what the form showed right before writing, and records the definition's
hash. Any step failing puts every record back exactly (its file, and its hash rows: those
written since are deleted) and the Bot stays a draft; a file that cannot be put back
keeps its rows, and rows that cannot be deleted stay behind files that are gone, so a
later enable still runs (``_held`` looks only at files that are not what their rows say).
Then ``draft.json`` goes: it is a Bot like any other. The form also shows whether this
machine runs the measure scripts in the product's sandbox (``measure_sandbox``).

The form lists each Brain the policy being enabled reads that is ``owner-only`` (the view's
``brain_visibility``: every Brain's mark), each with a box to let the Bot use it for people
inside the organisation; a review reads only ``internal-ok`` Brains (core.bots.review).
``enable(..., brain_visibility={brain: "internal-ok"})`` sets the ticked ones through
``store.set_brain_visibility`` right before the policy is written, after every check above
passed, so a refused enable changes no mark; a Brain the policy does not read, or that does
not exist, is refused before anything is written, and a failure after the marks were set
puts each back as it was. This is the one other place a mark is set (Brain Hub's own
control is the first), and only to ``internal-ok``.

Public: ``DRAFT_FILE``, ``CHAT``, ``GOAL_FROM``, ``STRICTEST``, ``DraftError``,
``templates_root``, ``list_templates``, ``add_from_template``, ``make_chat_draft``,
``read_draft``, ``goal_check``, ``is_draft``, ``loosened``, ``draft_view``, ``enable``.
"""
from __future__ import annotations

import json
import logging
import os
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

from core.bots.definition import (BOTS_DIR, DEFINITION_FILE, SCRIPTS_DIR, SOP_FILE, bot_dir,
                                  load_bot, script_path, valid_bot_id)

logger = logging.getLogger(__name__)

DRAFT_FILE = "draft.json"
DRAFT_VERSION = 1
#: who made a draft made in chat (the skill's name)
CHAT = "s_bot-builder"
MADE_BY = ("template", CHAT)
#: how the enable form's goal is meant: the chat draft's message (``goal_said``, checked
#: against ``goal_event``) or words the person typed in the form
GOAL_FROM = ("chat", "typed")
#: a template's own suggested policy (not copied into the Bot's folder)
TEMPLATE_POLICY_FILE = "policy.json"
MAX_DRAFT_BYTES = 64_000
SCRIPTS = SCRIPTS_DIR


class DraftError(ValueError):
    """Why a draft was not made or not enabled."""


def _strictest() -> dict:
    from core.bots.policy import ESCALATIONS, STRICTEST_ACT
    return {"read": {"brains": [], "personal": []}, "act": dict(STRICTEST_ACT),
            "escalate": list(ESCALATIONS)}


#: the strictest policy: no Brain or personal fact read, every action the person's but a
#: review's unpublished drafts (``policy.STRICTEST_ACT``), both escalations; what a
#: template proposes is compared with it (``loosened``)
STRICTEST = _strictest()


def loosened(policy: dict) -> list[str]:
    """Where *policy* (a parsed policy's dict) allows more than ``STRICTEST``: one line each,
    ``act.<action>: auto``, ``read.brains: all`` / ``read.brains: <b>``, ``read.personal:
    <kind>``, ``escalate: without <kind>``, and ``auto_evidence: <n>`` when fewer unedited
    sends than the default make a reply class a proposal."""
    from core.bots.policy import AUTO_EVIDENCE
    out = [f"act.{a}: auto" for a, mode in (policy.get("act") or {}).items()
           if mode == "auto" and STRICTEST["act"].get(a) != "auto"]
    brains = (policy.get("read") or {}).get("brains")
    if brains == "all":
        out.append("read.brains: all")
    else:
        out += [f"read.brains: {b}" for b in brains or []]
    out += [f"read.personal: {k}" for k in (policy.get("read") or {}).get("personal") or []]
    out += [f"escalate: without {e}" for e in STRICTEST["escalate"] if e not in (policy.get("escalate") or [])]
    evidence = policy.get("auto_evidence", AUTO_EVIDENCE)
    if isinstance(evidence, int) and not isinstance(evidence, bool) and evidence < AUTO_EVIDENCE:
        out.append(f"auto_evidence: {evidence}")
    return out


def templates_root() -> Path:
    from utils.backend_bin import bundled_path
    return bundled_path("templates", "bots")


def _template_policy(template_id: str) -> dict:
    """What a template proposes: its ``policy.json`` when it ships one; the Inbox Bot's
    is ``templates.DEFAULT_POLICY``; else the strictest."""
    from core.bots.policy import parse_policy, policy_to_dict
    from core.bots.templates import DEFAULT_POLICY, INBOX_BOT
    path = templates_root() / template_id / TEMPLATE_POLICY_FILE
    if path.is_file() and not path.is_symlink():
        raw = json.loads(path.read_text(encoding="utf-8"))
    elif template_id == INBOX_BOT:
        raw = DEFAULT_POLICY
    else:
        raw = STRICTEST
    return policy_to_dict(parse_policy(raw))


#: what a template may hold: its definition, its SOP and measure scripts one level down
_SCRIPT_NAME = re.compile(r"^[a-z][a-z0-9_]{0,63}\.py$")


def _template_files(folder: Path) -> dict[str, bytes]:
    """The files a template copies, by path relative to *folder*: ``bot.yaml``, ``SOP.md``
    and ``scripts/<measure>.py``, nothing else (its own ``policy.json`` is read, not
    copied). A link, another file or a deeper folder: DraftError."""
    out: dict[str, bytes] = {}
    for p in sorted(folder.rglob("*")):
        rel = p.relative_to(folder).as_posix()
        if p.is_symlink():
            raise DraftError(f"the template has a link: {rel}")
        if p.is_dir():
            if rel != SCRIPTS:
                raise DraftError(f"the template has a folder it may not have: {rel}")
            continue
        if rel == TEMPLATE_POLICY_FILE:
            continue
        name = rel.split("/")
        if not (rel in (DEFINITION_FILE, SOP_FILE)
                or (len(name) == 2 and name[0] == SCRIPTS and _SCRIPT_NAME.match(name[1]))):
            raise DraftError(f"the template has a file it may not have: {rel}")
        out[rel] = p.read_bytes()
    if DEFINITION_FILE not in out or SOP_FILE not in out:
        raise DraftError(f"a template needs {DEFINITION_FILE} and {SOP_FILE}")
    return out


def list_templates(workspace: Path) -> list[dict]:
    """Every shipped template: what it does, its inputs (each ``ready`` when this machine
    reads it: ``inputs.readable_kinds``), its measures, whether it is added (a folder
    ``Bots/<id>`` exists), and where its proposed policy is looser than the strictest."""
    import yaml
    from core.bots.inputs import readable_kinds
    ready = set(readable_kinds())
    out = []
    try:
        folders = sorted(p for p in templates_root().iterdir() if p.is_dir() and not p.is_symlink())
    except OSError:
        return out
    for folder in folders:
        if not valid_bot_id(folder.name):
            continue
        try:
            doc = yaml.safe_load((folder / DEFINITION_FILE).read_text(encoding="utf-8")) or {}
            policy = _template_policy(folder.name)
        except Exception as exc:  # noqa: BLE001 — a broken template is left out, logged
            logger.warning("bots: template %s cannot be read (%s)", folder.name, type(exc).__name__)
            continue
        inputs = [str(k) for k in doc.get("inputs") or []]
        out.append({"id": folder.name, "name": str(doc.get("name") or folder.name),
                    "keeps": str(doc.get("keeps") or ""),
                    "inputs": [{"kind": k, "ready": k in ready} for k in inputs],
                    "measures": [str(m) for m in doc.get("measures") or []],
                    "added": (Path(workspace) / BOTS_DIR / folder.name).exists(),
                    "loosened": loosened(policy)})
    return out


_NOFOLLOW = getattr(os, "O_NOFOLLOW", 0)


def _write_new_at(dir_fd: int, name: str, data: bytes) -> None:
    """Create *name* in the directory open as *dir_fd*; fails when anything (a file, a
    link) is there. Through the directory's descriptor: a folder swapped for a link after
    it was made is never followed."""
    fd = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | _NOFOLLOW, 0o644, dir_fd=dir_fd)
    with os.fdopen(fd, "wb") as fh:
        fh.write(data)


def _open_dir_at(dir_fd: Optional[int], path: str) -> int:
    flags = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | _NOFOLLOW
    return os.open(path, flags, dir_fd=dir_fd) if dir_fd is not None else os.open(path, flags)


def _iso(value: Any) -> bool:
    try:
        datetime.fromisoformat(str(value))
    except ValueError:
        return False
    return isinstance(value, str)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def add_from_template(workspace: Path, template_id: str) -> str:
    """Copy template *template_id* into ``Bots/<id>/`` and write its ``draft.json`` (module
    docstring). Returns the new Bot's id. Raises DraftError (nothing is left half made)."""
    ws = Path(workspace)
    if not valid_bot_id(template_id):
        raise DraftError("no such template")
    source = templates_root() / template_id
    if not source.is_dir() or source.is_symlink():
        raise DraftError("no such template")
    files = _template_files(source)
    draft = {"v": DRAFT_VERSION, "made_by": "template", "at": _now(), "template": template_id,
             "proposed_policy": _template_policy(template_id)}
    from core.bots import record_hashes, store
    if store.bot_store_dir(template_id).exists():
        # a Bot of this id had records once (its folder removed, or made another way): a
        # copy would run on them; it is the person's to bring back, not a template's
        raise DraftError("a Bot with this id has records already")
    root = ws / BOTS_DIR
    folder = root / template_id
    if root.is_symlink() or folder.is_symlink() or folder.exists():
        raise DraftError("this Bot is added already")
    root.mkdir(exist_ok=True)
    with record_hashes.WRITE_LOCK:
        root_fd = _open_dir_at(None, str(root))
        try:
            try:
                os.mkdir(template_id, dir_fd=root_fd)
            except FileExistsError:
                raise DraftError("this Bot is added already") from None
            made: list[tuple[str, ...]] = []
            folder_fd = _open_dir_at(root_fd, template_id)
            try:
                scripts_fd = None
                try:
                    for rel, data in files.items():
                        parts = rel.split("/")
                        if len(parts) == 2:
                            if scripts_fd is None:
                                os.mkdir(SCRIPTS, dir_fd=folder_fd)
                                made.append((SCRIPTS,))
                                scripts_fd = _open_dir_at(folder_fd, SCRIPTS)
                            made.append((SCRIPTS, parts[1]))
                            _write_new_at(scripts_fd, parts[1], data)
                        elif rel == DEFINITION_FILE:
                            made.append((rel,))
                            from core.bots import definition_io
                            definition_io.write_new_at(folder_fd, data)
                        else:
                            made.append((rel,))
                            _write_new_at(folder_fd, rel, data)
                    made.append((DRAFT_FILE,))
                    _write_new_at(folder_fd, DRAFT_FILE,
                                  json.dumps(draft, ensure_ascii=False, indent=1).encode("utf-8"))
                except BaseException:
                    for entry in reversed(made):        # only what this call made
                        try:
                            if entry == (SCRIPTS,):
                                os.rmdir(SCRIPTS, dir_fd=folder_fd)
                            elif len(entry) == 2 and scripts_fd is not None:
                                os.unlink(entry[1], dir_fd=scripts_fd)
                            else:
                                os.unlink(entry[0], dir_fd=folder_fd)
                        except OSError:
                            pass
                    raise
                finally:
                    if scripts_fd is not None:
                        os.close(scripts_fd)
            finally:
                os.close(folder_fd)
        except BaseException:
            try:
                os.rmdir(template_id, dir_fd=root_fd)
            except OSError:
                pass
            raise
        finally:
            os.close(root_fd)
    return template_id


def read_draft(workspace: Path, bot_id: str) -> tuple[Optional[dict], list[str]]:
    """``(draft, problems)``: the Bot's ``draft.json`` (None when there is none) and what is
    wrong with it (module docstring)."""
    from core.bots.policy import PolicyError, parse_policy
    path = bot_dir(Path(workspace), bot_id) / DRAFT_FILE
    if path.is_symlink() or not path.is_file():
        return None, []
    try:
        raw = path.read_bytes()
        if len(raw) > MAX_DRAFT_BYTES:
            return {}, [f"{DRAFT_FILE} is larger than {MAX_DRAFT_BYTES} bytes"]
        doc = json.loads(raw.decode("utf-8"))
    except (OSError, UnicodeError, ValueError):
        return {}, [f"{DRAFT_FILE} cannot be read"]
    if not isinstance(doc, dict):
        return {}, [f"{DRAFT_FILE} is not a mapping"]
    problems = []
    if doc.get("v") != DRAFT_VERSION:
        problems.append(f"{DRAFT_FILE} is not version {DRAFT_VERSION}")
    if doc.get("made_by") not in MADE_BY:
        problems.append(f"made_by is one of {', '.join(MADE_BY)}")
    if not _iso(doc.get("at")):
        problems.append("at is an ISO time")
    if doc.get("made_by") == CHAT:
        for key in ("owner_session", "goal_event", "goal_said"):
            if not isinstance(doc.get(key), str) or not doc[key].strip():
                problems.append(f"{key} is required for a draft made in chat")
    try:
        parse_policy(doc.get("proposed_policy"))
    except PolicyError as exc:
        problems.append(f"proposed_policy: {exc}")
    return doc, problems


def goal_check(draft: Any) -> Optional[dict]:
    """For a draft made in chat: ``{"ok", "reason"}``, whether its ``goal_said`` is whole
    sentences of its ``goal_event``, a message the person wrote in its ``owner_session``
    (``store.check_goal``). None for any other draft. Reads, writes nothing."""
    from core.bots import store
    if not isinstance(draft, dict) or draft.get("made_by") != CHAT:
        return None
    said, session, event = (draft.get(k) for k in ("goal_said", "owner_session", "goal_event"))
    if not all(isinstance(v, str) and v.strip() for v in (said, session, event)):
        return {"ok": False, "reason": "the draft does not say which message of yours the goal is from"}
    try:
        store.check_goal(said, session_id=session, event_id=event)
    except store.GoalError as exc:
        return {"ok": False, "reason": str(exc)}
    return {"ok": True, "reason": None}


def _goal_event(session_id: str, said: str) -> Optional[str]:
    """The newest message the person wrote in *session_id* of which *said* is whole
    sentences, or None."""
    from core import session_inputs
    from core.bots import store
    for event in session_inputs.user_message_events(session_id):
        try:
            store.check_goal(said, session_id=session_id, event_id=event)
        except store.GoalError:
            continue
        return event
    return None


def make_chat_draft(workspace: Path, bot_id: str, session_id: str, goal_said: str,
                    proposed_policy: Any) -> dict:
    """Write ``draft.json`` for the Bot the chat skill ``s_bot-builder`` wrote in
    ``Bots/<id>/`` (module docstring), for chat *session_id* (the caller's own session,
    never one it names). Checks first, and writes nothing when any check fails: the
    definition loads without a problem (every input one of ``INPUT_KINDS``), ``SOP.md``
    is there, the policy parses (every action one of ``ACTIONS``, ``send_reply`` never
    automatic), the id has no protected records, and *goal_said* is whole sentences of a
    message the person wrote in that session (its newest such message is the
    ``goal_event``). A draft this chat made before is replaced; one made from a template
    or in another chat, or a ``draft.json`` that cannot be read, is not; an id with any
    protected record (an enabled Bot) is refused. Returns the draft. Raises DraftError."""
    from core.bots import record_hashes, store
    from core.bots.policy import PolicyError, parse_policy, policy_to_dict
    ws = Path(workspace)
    if not valid_bot_id(bot_id):
        raise DraftError("the folder name is not a Bot id (a-z, 0-9 and -)")
    folder = bot_dir(ws, bot_id)
    if folder.is_symlink() or not folder.is_dir():
        raise DraftError(f"write {BOTS_DIR}/{bot_id}/{DEFINITION_FILE} and {SOP_FILE} first")
    defn = load_bot(ws, bot_id)
    if defn.problems:
        raise DraftError(f"{DEFINITION_FILE}: " + "; ".join(defn.problems))
    sop = folder / SOP_FILE
    try:
        if sop.is_symlink() or not sop.read_text(encoding="utf-8").strip():
            raise OSError
    except (OSError, UnicodeError):
        raise DraftError(f"{SOP_FILE} is missing or empty") from None
    try:
        policy = policy_to_dict(parse_policy(proposed_policy))
    except PolicyError as exc:
        raise DraftError(f"proposed_policy: {exc}") from None
    said = (goal_said or "").strip()
    try:
        store.check_goal(said)
    except store.GoalError as exc:
        raise DraftError(f"goal_said: {exc}") from None
    event = _goal_event(session_id, said)
    if event is None:
        raise DraftError("goal_said is not whole sentences of a message you wrote in this "
                         "chat: copy the person's own sentences exactly")
    draft = {"v": DRAFT_VERSION, "made_by": CHAT, "at": _now(), "owner_session": session_id,
             "goal_event": event, "goal_said": said, "proposed_policy": policy}
    with record_hashes.WRITE_LOCK:
        held = _records_held(bot_id)
        if held:                                    # an enabled Bot has records
            raise DraftError(f"a Bot with this id has records already ({', '.join(held)}): "
                             "pick another id")
        prior, _problems = read_draft(ws, bot_id)
        if prior is not None and not (prior.get("made_by") == CHAT
                                      and prior.get("owner_session") == session_id):
            raise DraftError("this Bot is a draft made elsewhere (from a template or in "
                             "another chat): pick another id")
        _replace_at(ws, bot_id, DRAFT_FILE,
                    json.dumps(draft, ensure_ascii=False, indent=1).encode("utf-8"))
    return draft


def _records_held(bot_id: str) -> list[str]:
    """The protected records *bot_id* has (a file, or a hash row): a draft has none.
    DraftError when they cannot be read."""
    try:
        before = _snapshot(bot_id)
    except Exception as exc:  # noqa: BLE001 — the records' database or files unreadable
        raise DraftError("the records cannot be read now: try again") from exc
    return [kind for kind, (data, version) in before.items() if data is not None or version]


def _held(bot_id: str, before: dict[str, tuple[Optional[bytes], int]]) -> list[str]:
    """The protected records a draft holds that the Bots page did not write: a file whose
    content is not its latest hash row (a row of a failed enable's own write is not one,
    and a row alone, with no file, holds nothing)."""
    import hashlib

    from core.bots import record_hashes
    held = [kind for kind, (data, _version) in before.items() if data is not None]
    if not held:
        return []
    conn = record_hashes._connect()
    try:
        latest = record_hashes._latest(conn, bot_id)
    finally:
        conn.close()
    return [kind for kind in held
            if latest.get(kind) != hashlib.sha256(before[kind][0]).hexdigest()]


def _replace_at(workspace: Path, bot_id: str, name: str, data: bytes) -> None:
    """Write *name* in ``Bots/<id>/`` whole (a new file renamed over it), through the
    folders' descriptors: a folder that is a link (or turned into one meanwhile) is never
    followed. DraftError when the folder cannot be opened so."""
    import secrets
    root = Path(workspace) / BOTS_DIR
    try:
        root_fd = _open_dir_at(None, str(root))
        try:
            folder_fd = _open_dir_at(root_fd, bot_id)
        finally:
            os.close(root_fd)
    except OSError:
        raise DraftError(f"{BOTS_DIR}/{bot_id} is not a folder") from None
    try:
        tmp = f".{name}.{secrets.token_hex(6)}"
        _write_new_at(folder_fd, tmp, data)
        try:
            os.replace(tmp, name, src_dir_fd=folder_fd, dst_dir_fd=folder_fd)
        except BaseException:
            try:
                os.unlink(tmp, dir_fd=folder_fd)
            except OSError:
                pass
            raise
    finally:
        os.close(folder_fd)


def is_draft(workspace: Path, bot_id: str) -> bool:
    """A Bot with a ``draft.json`` and no acceptance yet (a stray ``draft.json`` in an
    enabled Bot's folder changes nothing)."""
    from core.bots import store
    path = bot_dir(Path(workspace), bot_id) / DRAFT_FILE
    return path.is_file() and not path.is_symlink() and not store.get_accepted(bot_id)


def _sha(data: bytes) -> str:
    import hashlib
    return hashlib.sha256(data).hexdigest()


def draft_view(workspace: Path, bot_id: str) -> dict:
    """What the enable form shows (module docstring). Blocking (file reads)."""
    from core.bots.policy import parse_policy, policy_to_dict
    ws = Path(workspace)
    folder = bot_dir(ws, bot_id)
    draft, problems = read_draft(ws, bot_id)
    defn = load_bot(ws, bot_id)
    problems = [*problems, *defn.problems]

    def text(path: Path) -> tuple[str, Optional[str]]:
        try:
            if path.is_symlink():
                raise OSError("a link")
            data = path.read_bytes()
            return data.decode("utf-8"), _sha(data)
        except (OSError, UnicodeError):
            return "", None
    definition, definition_sha = text(folder / DEFINITION_FILE)
    sop, sop_sha = text(folder / SOP_FILE)
    if sop_sha is None or not sop.strip():
        problems.append(f"{SOP_FILE} cannot be read or is empty")
    scripts = []
    for measure in defn.measures:
        code, sha = text(script_path(ws, bot_id, measure))
        if sha is None:
            problems.append(f"the script of measure {measure} cannot be read")
        scripts.append({"measure": measure, "code": code, "sha": sha})
    proposed = None
    if isinstance(draft, dict):
        try:
            proposed = policy_to_dict(parse_policy(draft.get("proposed_policy")))
        except ValueError:
            proposed = None
    from core.bots.executor import measure_sandbox
    from core.bots import method as review_method
    from core.bots.inputs import CODE_REVIEW
    method_view = None
    if defn.method:
        try:
            method_view = review_method.read_method(defn.method)
        except review_method.MethodError as exc:
            problems.append(f"method: {exc}")
    scope: list[str] = []
    if CODE_REVIEW in defn.inputs and proposed is not None:
        scope = review_method.review_scope(ws, parse_policy(proposed))
    return {"draft": draft, "problems": problems, "definition": definition,
            # the review method's text and sha the form shows (accepted as this copy) and
            # the packages or repositories it would review (design 2026-12-08-bots-review §8)
            "method": method_view, "review_scope": scope,
            # its review bar (bot.yaml ``review``): shown, never counted as looser
            "review": defn.review.to_dict(),
            "definition_sha": definition_sha,
            # whether the measure scripts below run in the product's sandbox here; the form
            # says so when they do not (core.bots.sandbox)
            "measure_sandbox": measure_sandbox(),
            "inputs": defn.inputs,
            "triggers": [{"kind": t.kind, "value": t.value} for t in defn.triggers],
            "sop": {"text": sop, "sha": sop_sha}, "scripts": scripts,
            "proposed_policy": proposed, "strictest": STRICTEST,
            # every Brain's mark: the form lists the owner-only ones its policy reads
            "brain_visibility": _visibility(ws),
            "loosened": loosened(proposed) if proposed else [],
            "goal_check": goal_check(draft)}


def _visibility(workspace: Path) -> dict[str, str]:
    """``{brain: "internal-ok" | "owner-only"}`` for every Brain (no row: owner-only)."""
    from core.bots import store
    from core.bots.research import brain_catalog
    rows = store.all_visibility()
    return {b: rows.get(b, store.OWNER_ONLY) for b in sorted(brain_catalog(workspace))}


def _marks(workspace: Path, policy: Any, wanted: Optional[dict]) -> list[str]:
    """The Brains *wanted* marks ``internal-ok`` (module docstring), each checked: one the
    policy reads, that exists. Raises DraftError."""
    from core.bots.policy import INTERNAL_OK, parse_policy
    if not wanted:
        return []
    if not isinstance(wanted, dict):
        raise DraftError("brain_visibility maps a Brain to internal-ok")
    parsed = parse_policy(policy)
    known = _visibility(workspace)
    out = []
    for brain, value in wanted.items():
        if value != INTERNAL_OK:
            raise DraftError("brain_visibility only lets a Brain be used inside your organisation (internal-ok)")
        if brain not in known:
            raise DraftError(f"there is no Brain {str(brain)[:80]}")
        if not parsed.allows_brain(brain):
            raise DraftError(f"the policy does not read Brain {brain}: its visibility is not changed here")
        out.append(brain)
    return sorted(out)


def _snapshot(bot_id: str) -> dict[str, tuple[Optional[bytes], int]]:
    """Each of the Bot's protected-store records (``record_hashes.STORE_KINDS``): its
    bytes (None: no file) and its latest hash version (0: none)."""
    from core.bots import record_hashes
    conn = record_hashes._connect()
    try:
        versions = dict(conn.execute(
            "SELECT kind, MAX(version) FROM bot_record_hashes WHERE bot_id = ? GROUP BY kind",
            (bot_id,)).fetchall())
    finally:
        conn.close()
    out = {}
    for kind in record_hashes.STORE_KINDS:
        try:
            data: Optional[bytes] = record_hashes.record_path(bot_id, kind).read_bytes()
        except FileNotFoundError:
            data = None
        out[kind] = (data, int(versions.get(kind) or 0))
    return out


def _put_marks_back(workspace: Path, marked: dict[str, str]) -> list[str]:
    """Each Brain's mark as it was before ``enable`` set it (no row was owner-only).
    Called under ``record_hashes.WRITE_LOCK``. Returns the Brains whose mark could not be
    put back (logged; ``enable`` says so to the person)."""
    from core.bots import store
    stuck = []
    for brain, value in marked.items():
        try:
            store.set_brain_visibility(workspace, brain, value)
        except Exception:  # noqa: BLE001 — the others still go back
            logger.warning("bots: the visibility of Brain %s could not be put back after a failed enable", brain)
            stuck.append(brain)
    return stuck


def _put_back(bot_id: str, before: dict[str, tuple[Optional[bytes], int]]) -> None:
    """Every protected record exactly as it was before ``enable`` began: its file, and its
    hash rows (those written since are deleted, none is added). Called under
    ``record_hashes.WRITE_LOCK``. A file that cannot be put back keeps its rows (the file is
    then the one this enable wrote and recorded: a later enable writes over it) and is
    logged; a row that cannot be deleted stays behind a file that is gone or as it was
    (``_held`` looks only at files, so the draft can still be enabled)."""
    import tempfile
    from core.bots import record_hashes
    restored = []
    for kind, (data, version) in before.items():
        path = record_hashes.record_path(bot_id, kind)
        try:
            if data is None:
                path.unlink(missing_ok=True)
            else:
                fd, tmp = tempfile.mkstemp(prefix=f".{path.name}.", dir=str(path.parent))
                with os.fdopen(fd, "wb") as fh:
                    fh.write(data)
                os.replace(tmp, path)
            restored.append(kind)
        except OSError:
            logger.warning("bots: the %s of %s could not be put back after a failed enable", kind, bot_id)
    try:
        conn = record_hashes._connect()
        try:
            with conn:
                for kind in restored:
                    conn.execute("DELETE FROM bot_record_hashes WHERE bot_id = ? AND kind = ? AND version > ?",
                                 (bot_id, kind, before[kind][1]))
        finally:
            conn.close()
    except Exception:  # noqa: BLE001 — rows newer than the files: the Bot shows "changed"
        logger.warning("bots: the hash rows of %s could not be put back after a failed enable", bot_id)


def enable(workspace: Path, bot_id: str, policy: Any, goal: str, sop_sha: str,
           scripts: dict[str, str], goal_from: str = "typed", *,
           definition_sha: Optional[str], method_sha: Optional[str] = None,
           brain_visibility: Optional[dict] = None) -> dict:
    """Enable draft *bot_id* (module docstring). Returns ``{"enabled": bot_id}``. Raises
    DraftError; then every record is as it was and the Bot is still a draft.
    *definition_sha*, *sop_sha*, *scripts*: the hashes of ``bot.yaml``, ``SOP.md`` and the
    measure scripts the form showed; a file changed since is refused. A draft that has
    any protected record already (written around the Bots page) is refused.
    *goal_from* ``"chat"``: the goal is a chat draft's ``goal_said`` (*goal* must be it),
    set only when it is whole sentences of its ``goal_event``, a message the person wrote
    in its ``owner_session`` (refused otherwise: the person types it); ``"typed"``: *goal*
    is what the person typed in the form, and an empty one writes no goal (the Bot works
    to its default, ``research.goal_line``). Holds
    ``record_hashes.WRITE_LOCK`` throughout, so no other write of a protected record
    through the store interleaves; the acceptance is written last, after checking the SOP
    and scripts against what the form showed (``store.accept(expect=...)``), so the Bot is
    enabled at that one write or not at all. A definition with a review method is enabled
    only with *method_sha*, the sha of the method's text the form showed, and that text is
    what is accepted (``store.accept`` reads it again and compares). *brain_visibility*:
    ``{brain: "internal-ok"}`` for Brains the policy reads, set before the policy is
    written (module docstring)."""
    from core.bots import record_hashes, store
    from core.bots.policy import INTERNAL_OK, PolicyError, parse_policy
    ws = Path(workspace)
    with record_hashes.WRITE_LOCK:
        if not is_draft(ws, bot_id):
            raise DraftError("this Bot is not a draft")
        view = draft_view(ws, bot_id)
        if view["problems"]:
            raise DraftError("the draft has problems: " + "; ".join(view["problems"]))
        if goal_from not in GOAL_FROM:
            raise DraftError(f"goal_from is one of {', '.join(GOAL_FROM)}")
        own_goal = bool((goal or "").strip())
        if not own_goal and goal_from == "chat":
            raise DraftError("the goal from the chat is empty: type it yourself, or leave it empty")
        goal_args: dict[str, Any] = {}
        if goal_from == "chat":
            draft = view["draft"] or {}
            if draft.get("made_by") != CHAT:
                raise DraftError("only a draft made in chat has a goal from the chat")
            if goal.strip() != str(draft.get("goal_said") or "").strip():
                raise DraftError("the goal is not the one the draft took from the chat: "
                                 "type it yourself")
            goal_args = {"session_id": draft["owner_session"], "event_id": draft["goal_event"]}
        try:
            if own_goal:
                store.check_goal(goal, **goal_args)
        except store.GoalError as exc:
            if goal_from == "chat":
                raise DraftError("the goal could not be checked against your message in the "
                                 f"chat ({exc}): type it yourself") from None
            raise DraftError(f"goal: {exc}") from None
        try:
            parse_policy(policy)
        except PolicyError as exc:
            raise DraftError(f"policy: {exc}") from None
        marks = _marks(ws, policy, brain_visibility)
        shown = {s["measure"]: s["sha"] for s in view["scripts"]}
        if sop_sha != view["sop"]["sha"]:
            raise DraftError(f"{SOP_FILE} changed after you opened the draft: open it again")
        if dict(scripts or {}) != shown:
            raise DraftError("a measure script changed after you opened the draft: open it again")
        if definition_sha != view["definition_sha"]:
            raise DraftError(f"{DEFINITION_FILE} changed after you opened the draft: open it again")
        shown_method = (view.get("method") or {}).get("sha")
        if shown_method is not None and method_sha != shown_method:
            # a review method is accepted only as the text the form showed (never unseen)
            raise DraftError("the review method is not the one you were shown: open the draft again")
        try:
            before = _snapshot(bot_id)
            held = _held(bot_id, before)
        except Exception as exc:  # noqa: BLE001 — nothing written yet
            raise DraftError("the records cannot be read now: try again") from exc
        if held:
            # written around this page (a draft gets none from it): enabling would keep
            # them -- a stored policy's reply classes, say -- without the person seeing them
            raise DraftError(f"this draft has records the Bots page did not write "
                             f"({', '.join(held)}): it is not enabled")
        marked: dict[str, str] = {}
        try:
            for brain in marks:
                marked[brain] = store.brain_visibility(brain)
                store.set_brain_visibility(ws, brain, INTERNAL_OK)
            store.set_policy(bot_id, policy)
            if own_goal:
                store.set_goal(bot_id, goal, **goal_args)
            store.accept(ws, bot_id, inputs=view["inputs"], expect=(sop_sha, shown),
                         method_sha=shown_method)
        except BaseException as exc:
            _put_back(bot_id, before)
            stuck = _put_marks_back(ws, marked)
            if isinstance(exc, Exception) and stuck:
                # the person ticked them, but they must know the enable left them so
                raise DraftError(f"{exc}; and {', '.join(stuck)} could not be set back: it is "
                                 "still used for people inside your organisation (change it "
                                 "in Brain Hub)") from exc
            if isinstance(exc, DraftError):
                raise
            if isinstance(exc, Exception):
                raise DraftError(str(exc)) from exc
            raise
    try:
        (bot_dir(ws, bot_id) / DRAFT_FILE).unlink()
    except OSError:
        logger.warning("bots: the draft file of %s could not be removed (it is enabled)", bot_id)
    return {"enabled": bot_id}
