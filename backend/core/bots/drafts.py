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
- the chat skill ``s_bot-builder`` (step 7).

``draft.json``: ``{"v": 1, "made_by": "template" | "s_bot-builder", "at",
"proposed_policy": {...}}`` and, from chat, ``owner_session``, ``goal_event``,
``goal_said``. ``read_draft`` checks it: the version, the fields, a ``proposed_policy``
that ``core.bots.policy.parse_policy`` takes (so every action is one of ``ACTIONS`` and
``send_reply`` is never automatic). A draft with problems shows them and cannot be enabled.

``draft_view`` is what the enable form shows, all of it: the definition text, the SOP
whole with its sha, each measure script's code and sha, the proposed policy and where it
is looser than ``STRICTEST`` (``loosened``).

``enable(ws, bot_id, policy, goal, sop_sha, scripts)`` (the person, ``POST
/api/bots/{id}/enable``) in order: the policy (the form's, which the person may have
edited), the goal (the person's words typed in the form), the acceptance of the SOP and
scripts the form showed (a file changed since then is refused) and of the definition's
inputs -- each through ``core.bots.store``, so each records its hash
(``core.bots.record_hashes``). All of it under ``record_hashes.WRITE_LOCK``; the
acceptance, which makes it a Bot that wakes, is written last and checks the SOP and
scripts against what the form showed right before writing. Any step failing puts every
record back exactly (its file, and its hash rows: those written since are deleted) and
the Bot stays a draft. Then ``draft.json`` goes: it is a Bot like any other.

Public: ``DRAFT_FILE``, ``STRICTEST``, ``DraftError``, ``templates_root``,
``list_templates``, ``add_from_template``, ``read_draft``, ``is_draft``, ``loosened``,
``draft_view``, ``enable``.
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
MADE_BY = ("template", "s_bot-builder")
#: a template's own suggested policy (not copied into the Bot's folder)
TEMPLATE_POLICY_FILE = "policy.json"
MAX_DRAFT_BYTES = 64_000
SCRIPTS = SCRIPTS_DIR


class DraftError(ValueError):
    """Why a draft was not made or not enabled."""


def _strictest() -> dict:
    from core.bots.policy import ACT_KEYS, ESCALATIONS
    return {"read": {"brains": [], "personal": []}, "act": {a: "person" for a in ACT_KEYS},
            "escalate": list(ESCALATIONS)}


#: the strictest policy: no Brain or personal fact read, every action the person's, both
#: escalations; what a template proposes is compared with it (``loosened``)
STRICTEST = _strictest()


def loosened(policy: dict) -> list[str]:
    """Where *policy* (a parsed policy's dict) allows more than ``STRICTEST``: one line each,
    ``act.<action>: auto``, ``read.brains: all`` / ``read.brains: <b>``, ``read.personal:
    <kind>``, ``escalate: without <kind>``."""
    out = [f"act.{a}: auto" for a, mode in (policy.get("act") or {}).items() if mode == "auto"]
    brains = (policy.get("read") or {}).get("brains")
    if brains == "all":
        out.append("read.brains: all")
    else:
        out += [f"read.brains: {b}" for b in brains or []]
    out += [f"read.personal: {k}" for k in (policy.get("read") or {}).get("personal") or []]
    out += [f"escalate: without {e}" for e in STRICTEST["escalate"] if e not in (policy.get("escalate") or [])]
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
    if doc.get("made_by") == "s_bot-builder":
        for key in ("owner_session", "goal_event", "goal_said"):
            if not isinstance(doc.get(key), str) or not doc[key].strip():
                problems.append(f"{key} is required for a draft made in chat")
    try:
        parse_policy(doc.get("proposed_policy"))
    except PolicyError as exc:
        problems.append(f"proposed_policy: {exc}")
    return doc, problems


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
    definition, _ = text(folder / DEFINITION_FILE)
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
    return {"draft": draft, "problems": problems, "definition": definition,
            "inputs": defn.inputs,
            "triggers": [{"kind": t.kind, "value": t.value} for t in defn.triggers],
            "sop": {"text": sop, "sha": sop_sha}, "scripts": scripts,
            "proposed_policy": proposed, "strictest": STRICTEST,
            "loosened": loosened(proposed) if proposed else []}


def _snapshot(bot_id: str) -> dict[str, tuple[Optional[bytes], int]]:
    """Each protected record's bytes (None: no file) and its latest hash version (0: none)."""
    from core.bots import record_hashes
    conn = record_hashes._connect()
    try:
        versions = dict(conn.execute(
            "SELECT kind, MAX(version) FROM bot_record_hashes WHERE bot_id = ? GROUP BY kind",
            (bot_id,)).fetchall())
    finally:
        conn.close()
    out = {}
    for kind in record_hashes.KINDS:
        try:
            data: Optional[bytes] = record_hashes.record_path(bot_id, kind).read_bytes()
        except FileNotFoundError:
            data = None
        out[kind] = (data, int(versions.get(kind) or 0))
    return out


def _put_back(bot_id: str, before: dict[str, tuple[Optional[bytes], int]]) -> None:
    """Every protected record exactly as it was before ``enable`` began: its file, and its
    hash rows (those written since are deleted, none is added). Called under
    ``record_hashes.WRITE_LOCK``. A row that cannot be deleted leaves the record "changed"
    (the safe side); a file that cannot be put back is logged."""
    import tempfile
    from core.bots import record_hashes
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
        except OSError:
            logger.warning("bots: the %s of %s could not be put back after a failed enable", kind, bot_id)
    try:
        conn = record_hashes._connect()
        try:
            with conn:
                for kind, (_data, version) in before.items():
                    conn.execute("DELETE FROM bot_record_hashes WHERE bot_id = ? AND kind = ? AND version > ?",
                                 (bot_id, kind, version))
        finally:
            conn.close()
    except Exception:  # noqa: BLE001 — rows newer than the files: the Bot shows "changed"
        logger.warning("bots: the hash rows of %s could not be put back after a failed enable", bot_id)


def enable(workspace: Path, bot_id: str, policy: Any, goal: str, sop_sha: str,
           scripts: dict[str, str]) -> dict:
    """Enable draft *bot_id* (module docstring). Returns ``{"enabled": bot_id}``. Raises
    DraftError; then every record is as it was and the Bot is still a draft. Holds
    ``record_hashes.WRITE_LOCK`` throughout, so no other write of a protected record
    through the store interleaves; the acceptance is written last, after checking the SOP
    and scripts against what the form showed (``store.accept(expect=...)``), so the Bot is
    enabled at that one write or not at all."""
    from core.bots import record_hashes, store
    from core.bots.policy import PolicyError, parse_policy
    ws = Path(workspace)
    with record_hashes.WRITE_LOCK:
        if not is_draft(ws, bot_id):
            raise DraftError("this Bot is not a draft")
        view = draft_view(ws, bot_id)
        if view["problems"]:
            raise DraftError("the draft has problems: " + "; ".join(view["problems"]))
        if not (goal or "").strip():
            raise DraftError("a Bot needs its goal in your words before it is enabled")
        try:
            parse_policy(policy)
        except PolicyError as exc:
            raise DraftError(f"policy: {exc}") from None
        shown = {s["measure"]: s["sha"] for s in view["scripts"]}
        if sop_sha != view["sop"]["sha"]:
            raise DraftError(f"{SOP_FILE} changed after you opened the draft: open it again")
        if dict(scripts or {}) != shown:
            raise DraftError("a measure script changed after you opened the draft: open it again")
        try:
            before = _snapshot(bot_id)
        except Exception as exc:  # noqa: BLE001 — nothing written yet
            raise DraftError("the records cannot be read now: try again") from exc
        try:
            store.set_policy(bot_id, policy)
            store.set_goal(bot_id, goal)
            store.accept(ws, bot_id, inputs=view["inputs"], expect=(sop_sha, shown))
        except BaseException as exc:
            _put_back(bot_id, before)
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
