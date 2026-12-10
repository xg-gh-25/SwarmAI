"""ship_policy — the person's grant to push a bound repository, ``ship: auto | off``
(design docs/design/2026-12-01-ship-loop.md §5.1, part D).

Push is an off-machine act, so the person grants it once per repository, as data: SHIP
(core/ship_engine) pushes a repository only while its grant is ``auto``. The default,
and the answer for a repository nobody granted, is ``off``.

**Where it lives.** One JSON file, ``<app data>/ship-policy.json`` (``policy_path``),
keyed by the ship ledger's repository key (``ship_ledger.repo_key``: the normalized
``origin`` URL), so a session worktree and its main checkout read the same grant (an
entry under the key the repository had before its origin was read, ``ship_ledger.earlier_key``,
is read until the person's next write for it moves it):

```json
{"version": 1, "repos": {"<repo key>": {
    "ship": "auto", "repo": "/abs/main/checkout", "branch": "main", "at": 1796108047,
    "ci_command": "ci-read --repo widget", "ci_command_at": 1796108047}}}
```

``ci_command`` is the repository's CI reader command, the person's setting: core/ship_ci
reads each pushed sha with it (core/ci_reader's command reader, the sha as its last
argument). A command in ``[ship] ci`` is never run: it comes with whatever was pushed
last, so such a repository waits until the person sets this one (design §8 "Open for D").

**How a granted repository's landings leave the machine** is the person's setting too,
in the same entry (``set_delivery``, ``delivery``): ``"delivery": "push"`` (the default,
also when the field is absent) is SHIP's ``git push``; ``"delivery": "command"`` hands the
landed range to two commands the person sets, ``deliver_command`` (creates or updates a
code review from a description file and a range) and ``readback_command`` (reads the
review back), so a repository whose code host takes no push is delivered as a review
(core/ship_engine ``_deliver``). Neither the repository nor an agent chooses either:
a command read from a repository would run whatever was pushed last. A stored value
SHIP cannot use (an unknown method, a command delivery missing a valid command) reads
as ``invalid``, never as ``push``: a repository set to deliver by command is never
pushed because its setting broke.

No change to a repository's push rules (``[ship]``) waits for the person: the grant is
the one thing in SHIP's push path that is theirs. A file an older daemon wrote may still
carry ``confirmed_ship_tables`` (the person's confirmations of such changes, a floor that
was removed): it loads as before, and the field is ignored.

**Who writes it.** Only the person: ``set_grant`` and ``set_ci_command`` take the caller (never a default) and call
``caller_identity.require_person`` before anything is written, and the daemon's routes (routers/ship_push.py) pass the request's caller. An agent's
own write is refused where it is made: the file is on ``protected_paths.control_rules``
(a sandboxed session's Edit and Bash, a non-owner channel session, an unattended job),
every chat session carries an Edit deny rule for it (``prompt_builder``), and the ship
gate (core/security_hooks ``create_ship_gate``) refuses a Bash command naming it. Known
limit: an owner session without the OS sandbox can still write it with a command that
does not name it (a variable, a script); the person's own editor is not refused either,
by design (it is the person's file).

**Who reads it.** ``ship_grant(repo)`` is ``auto`` only for an entry that says so in a
file that parses; anything else (no file, a malformed file, an unknown value, a Hive) is
``off``: a Hive never pushes (design §4.5). What SHIP pushes is decided by
``grants_push(repo, branch)``: the grant covers only the checkout (``repo``) and branch it
was given for. Both are recorded here by the person's route, while the binding that names
the checkout and branch SHIP passes over (``Projects/*/bindings.yaml``) is a file agents
edit: a binding moved to another branch or another checkout of the same origin is not
granted, and an entry that does not record both covers nothing.

Writes are a locked read-modify-write (an flock on the sibling ``.lock``, then a temp
file and rename). Blocking file I/O: async callers run it off the event loop.

Public: ``policy_path``, ``POLICY_NAME``, ``ship_grant``, ``grants_push``, ``any_auto``,
``granted_entry``,
``set_grant``, ``ci_command``, ``set_ci_command``, ``MAX_CI_COMMAND``, ``GRANTS``,
``delivery``, ``set_delivery``, ``DELIVERY_METHODS``, ``PolicyError``.
"""
from __future__ import annotations

import json
import logging
import os
import threading
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator, Optional

from core import caller_identity

logger = logging.getLogger(__name__)

POLICY_NAME = "ship-policy.json"
SCHEMA_VERSION = 1
GRANTS = ("auto", "off")
LOCK_TIMEOUT_S = 10.0

_GUARD = threading.Lock()


class PolicyError(Exception):
    """The grant could not be written; the message is safe to show."""


def policy_path() -> Path:
    from config import get_app_data_dir
    return Path(get_app_data_dir()) / POLICY_NAME


def _hive() -> bool:
    return os.environ.get("SWARMAI_MODE", "daemon") == "hive"


def _key(repo: "str | Path") -> str:
    from core import ship_ledger
    try:
        return ship_ledger.repo_key(repo)
    except ship_ledger.LedgerError as exc:
        raise PolicyError(str(exc)) from None


def _entry(data: dict, repo: "str | Path") -> Optional[dict]:
    """*repo*'s entry: under its key, else under the key it had before its origin was
    read as a repository (``ship_ledger.earlier_key``: an ``ssh://`` origin was keyed by
    its checkout's path), which the person's next write for it moves (``_carry``)."""
    from core import ship_ledger
    key = _key(repo)
    entry = data["repos"].get(key)
    if entry is None:
        ek = ship_ledger.earlier_key(repo, key)
        entry = data["repos"].get(ek) if ek else None
    return entry


def _carry(data: dict, repo: "str | Path", key: str) -> None:
    """In the person's own write: the entry kept under the earlier key moves to *key*."""
    from core import ship_ledger
    ek = ship_ledger.earlier_key(repo, key)
    if ek and key not in data["repos"] and isinstance(data["repos"].get(ek), dict):
        data["repos"][key] = data["repos"].pop(ek)


def _read() -> Optional[dict]:
    """The policy as written; None when there is none or it is not a policy file."""
    try:
        data = json.loads(policy_path().read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    except (OSError, ValueError, UnicodeDecodeError) as exc:
        logger.warning("ship_policy: %s unreadable (%s): every repository reads as off",
                       POLICY_NAME, type(exc).__name__)
        return None
    if (not isinstance(data, dict) or data.get("version") != SCHEMA_VERSION
            or not isinstance(data.get("repos"), dict)):
        logger.warning("ship_policy: %s is not a version %d policy: every repository reads "
                       "as off", POLICY_NAME, SCHEMA_VERSION)
        return None
    return data


def granted_entry(repo: "str | Path") -> Optional[dict]:
    """*repo*'s entry when its grant is ``auto`` (a copy), else None."""
    if _hive():
        return None
    data = _read()
    if data is None:
        return None
    try:
        entry = _entry(data, repo)
    except PolicyError:
        return None
    if isinstance(entry, dict) and entry.get("ship") == "auto":
        return json.loads(json.dumps(entry))
    return None


def any_auto() -> bool:
    """Whether any repository's grant is ``auto`` (one file read, no git): the ship gate's
    fast path, so a push on an install that granted nothing costs no git call."""
    if _hive():
        return False
    data = _read()
    return bool(data) and any(isinstance(e, dict) and e.get("ship") == "auto"
                              for e in data["repos"].values())


def ship_grant(repo: "str | Path") -> str:
    """``"auto"`` when the person granted automatic pushes for *repo*, else ``"off"``."""
    return "auto" if granted_entry(repo) is not None else "off"


def grants_push(repo: "str | Path", branch: str) -> bool:
    """Whether the person's grant lets SHIP push *repo*'s *branch*: an ``auto`` entry whose
    recorded checkout is *repo* (both resolved) and whose recorded branch is *branch*. The
    grant's key is the origin URL, which every checkout of it shares, and the checkout and
    branch SHIP passes over come from a file agents edit, so they are checked against what
    the person granted. Anything missing or different: no."""
    entry = granted_entry(repo)
    if entry is None or not isinstance(branch, str) or entry.get("branch") != branch:
        return False
    recorded = entry.get("repo")
    if not isinstance(recorded, str) or not recorded:
        return False
    return os.path.realpath(recorded) == os.path.realpath(str(repo))


@contextmanager
def _update() -> Iterator[dict]:
    """Locked read-modify-write of the policy file; the dict yielded is written."""
    from core.run_lock import atomic_write_json
    from utils.file_lock import flock_exclusive_nb, flock_unlock
    path = policy_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    if not _GUARD.acquire(timeout=LOCK_TIMEOUT_S):
        raise PolicyError("the ship policy is busy")
    try:
        with open(path.with_name(path.name + ".lock"), "a+") as fd:
            end = time.monotonic() + LOCK_TIMEOUT_S
            while True:
                try:
                    flock_exclusive_nb(fd)
                    break
                except (BlockingIOError, OSError):
                    if time.monotonic() > end:
                        raise PolicyError("the ship policy is busy") from None
                    time.sleep(0.05)
            try:
                if path.exists() and _read() is None:
                    # never overwrite a file we cannot read: set it aside, keep it
                    aside = path.with_name(f"{path.name}.corrupt-{time.strftime('%Y%m%dT%H%M%S')}")
                    os.replace(path, aside)
                    logger.warning("ship_policy: unreadable policy set aside as %s", aside.name)
                data = _read() or {"version": SCHEMA_VERSION, "repos": {}}
                yield data
                atomic_write_json(path, data)
            finally:
                flock_unlock(fd)
    finally:
        _GUARD.release()


def set_grant(caller: "caller_identity.Caller", repo: "str | Path", ship: str,
              branch: Optional[str] = None) -> dict:
    """The person grants (``auto``) or withdraws (``off``) automatic pushes for *repo*
    (its main checkout; *branch* the binding's branch: ``grants_push`` lets SHIP push only
    that checkout's that branch). Raises
    ``caller_identity.NotThePerson`` for any other caller, before anything is read or
    written; ``PolicyError`` for a value that is not one of ``GRANTS``."""
    caller_identity.require_person(caller, "granting automatic pushes")
    if ship not in GRANTS:
        raise PolicyError(f"ship must be one of {', '.join(GRANTS)}")
    key = _key(repo)
    with _update() as data:
        _carry(data, repo, key)
        entry = data["repos"].setdefault(key, {})
        entry.update({"ship": ship, "repo": str(Path(os.path.realpath(str(repo)))),
                      "branch": branch, "at": int(time.time())})
        return json.loads(json.dumps(entry))


#: the longest CI reader command the person may set
MAX_CI_COMMAND = 1000


def _command_value(command: Optional[str], what: str) -> Optional[str]:
    """*command* as stored: None (or blank) clears it; otherwise one line of at most
    ``MAX_CI_COMMAND`` characters that splits like a shell line into at least one word.
    PolicyError (naming *what*) for anything else."""
    import shlex
    if command is None:
        return None
    if not isinstance(command, str):
        raise PolicyError(f"the {what} is a string, or null to clear it")
    text = command.strip()
    if not text:
        return None
    if len(text) > MAX_CI_COMMAND or any(ord(ch) < 32 or ord(ch) == 127 for ch in text):
        raise PolicyError(f"the {what} is one line of at most {MAX_CI_COMMAND} characters")
    try:
        words = shlex.split(text)
    except ValueError:
        words = []
    if not words:
        raise PolicyError(f"the {what} is not a command line (unbalanced quotes?)")
    return text


def _ci_command_value(command: Optional[str]) -> Optional[str]:
    """*command* as stored: None (or blank) clears it; otherwise one line that splits like
    a shell line into at least one word. PolicyError for anything else."""
    from core.repo_pipeline_config import GITHUB_ACTIONS
    if isinstance(command, str) and command.strip() == GITHUB_ACTIONS:
        raise PolicyError(f"{GITHUB_ACTIONS} is not a command: clear the setting to read GitHub "
                          "Actions as the repository's [ship] says")
    return _command_value(command, "CI reader command")


def ci_command(repo: "str | Path") -> Optional[str]:
    """The CI reader command the person set for *repo* (``set_ci_command``), else None.
    core/ship_ci reads each pushed sha with it (core/ci_reader's command reader); a
    ``[ship] ci`` command is never run in its place. A value that is not a valid command
    (a hand edit) reads as None."""
    data = _read()
    if data is None:
        return None
    try:
        entry = _entry(data, repo)
    except PolicyError:
        return None
    value = entry.get("ci_command") if isinstance(entry, dict) else None
    try:
        return _ci_command_value(value) if isinstance(value, str) else None
    except PolicyError:
        logger.warning("ship_policy: the stored CI reader command of a repository is not a "
                       "command line; it is not used")
        return None


def set_ci_command(caller: "caller_identity.Caller", repo: "str | Path",
                   command: Optional[str]) -> dict:
    """The person sets (a command) or clears (None) *repo*'s CI reader command. Raises
    ``caller_identity.NotThePerson`` for any other caller, before anything is read or
    written; ``PolicyError`` for a value that is not one command line."""
    caller_identity.require_person(caller, "setting a repository's CI reader command")
    value = _ci_command_value(command)
    key = _key(repo)
    with _update() as data:
        _carry(data, repo, key)
        entry = data["repos"].setdefault(key, {"ship": "off",
                                               "repo": str(Path(os.path.realpath(str(repo))))})
        if value is None:
            entry.pop("ci_command", None)
            entry.pop("ci_command_at", None)
        else:
            entry.update(ci_command=value, ci_command_at=int(time.time()))
        return json.loads(json.dumps(entry))


#: how a granted repository's landings leave the machine (``set_delivery``)
DELIVERY_METHODS = ("push", "command")


def delivery(repo: "str | Path") -> dict:
    """How SHIP delivers *repo*'s landings, as the person set it (``set_delivery``):
    ``{"method": "push"}`` when nothing else is set (no file, no entry, no ``delivery``
    field, or ``"push"``); ``{"method": "command", "deliver_command", "readback_command"}``
    for a command delivery whose two commands are valid command lines; otherwise
    ``{"method": "invalid", "why"}``: SHIP then delivers nothing at all, by any method
    (a repository set to deliver by command is never pushed because its setting broke)."""
    data = _read()
    if data is None:
        return {"method": "push"}
    try:
        entry = data["repos"].get(_key(repo))
    except PolicyError:
        return {"method": "push"}
    if not isinstance(entry, dict):
        return {"method": "push"}
    method = entry.get("delivery", "push")
    if method == "push":
        return {"method": "push"}
    if method != "command":
        return {"method": "invalid", "why": "the stored delivery method is not one of "
                                            + ", ".join(DELIVERY_METHODS)}
    try:
        deliver = _command_value(entry.get("deliver_command"), "deliver command") \
            if isinstance(entry.get("deliver_command"), str) else None
        readback = _command_value(entry.get("readback_command"), "readback command") \
            if isinstance(entry.get("readback_command"), str) else None
    except PolicyError as exc:
        return {"method": "invalid", "why": str(exc)}
    if deliver is None or readback is None:
        return {"method": "invalid", "why": "a command delivery needs both a deliver command "
                                            "and a readback command"}
    return {"method": "command", "deliver_command": deliver, "readback_command": readback}


def set_delivery(caller: "caller_identity.Caller", repo: "str | Path", method: str,
                 deliver_command: Optional[str] = None,
                 readback_command: Optional[str] = None) -> dict:
    """The person sets how *repo*'s landings are delivered: ``push`` (the commands are
    cleared) or ``command`` with both commands (one command line each). Raises
    ``caller_identity.NotThePerson`` for any other caller, before anything is read or
    written; ``PolicyError`` for an unknown method or a command delivery without two valid
    commands. The grant (``set_grant``) is separate: with it off nothing is delivered."""
    caller_identity.require_person(caller, "setting how a repository's landings are delivered")
    if method not in DELIVERY_METHODS:
        raise PolicyError(f"delivery must be one of {', '.join(DELIVERY_METHODS)}")
    if method == "command":
        deliver = _command_value(deliver_command, "deliver command")
        readback = _command_value(readback_command, "readback command")
        if deliver is None or readback is None:
            raise PolicyError("a command delivery needs both a deliver command and a readback "
                              "command")
    key = _key(repo)
    with _update() as data:
        entry = data["repos"].setdefault(key, {"ship": "off",
                                               "repo": str(Path(os.path.realpath(str(repo))))})
        if method == "push":
            for k in ("delivery", "deliver_command", "readback_command"):
                entry.pop(k, None)
        else:
            entry.update(delivery="command", deliver_command=deliver,
                         readback_command=readback)
        entry["delivery_at"] = int(time.time())
        return json.loads(json.dumps(entry))
