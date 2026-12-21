"""ship_policy — the person's grant to push a bound repository, ``ship: auto | off``
(design docs/design/2026-12-01-ship-loop.md §5.1, part D).

Push is an off-machine act, so the person grants it once per repository, as data: SHIP
(core/ship_engine) pushes a repository only while its grant is ``auto``. The default,
and the answer for a repository nobody granted, is ``off``, with one exception: a
repository whose origin matches a code host profile of the person's internal toolkit that
declares a ``delivery`` (core/code_host_profiles, ``toolkit_delivery``) and that the
person set no delivery for defaults to ``auto``, since that delivery is a code review its reviewers still approve (nothing merges
on its own) and the toolkit is the person's own, which no agent writes. The person's own
grant for such a repository, ``off`` included, still wins (``_person_grant``).

**Where it lives.** One JSON file, ``<app data>/ship-policy.json`` (``policy_path``),
keyed by the ship ledger's repository key (``ship_ledger.repo_key``: the normalized
``origin`` URL), so a session worktree and its main checkout read the same grant (an
entry under the key the repository had before its origin was read, ``ship_ledger.earlier_key``,
is read until the person's next write for it moves it):

```json
{"version": 1, "repos": {"<repo key>": {
    "ship": "auto", "repo": "/abs/main/checkout", "branch": "main",
    "url": "git@github.com:acme/widget.git", "at": 1796108047,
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
pushed because its setting broke. A repository with no delivery setting of the person's
(no ``delivery`` and no ``delivery_at`` in its entry) whose origin matches a toolkit
profile with a ``delivery`` is delivered by that profile's commands
(``"source": "toolkit"``); the person's own setting, ``push`` included, wins over the
profile until the person clears it (``set_delivery`` with ``CLEAR_DELIVERY``). A toolkit
whose profiles cannot be read makes every repository whose origin is
not on github.com (which no toolkit profile may cover) read as ``invalid``: whether it is
an internal one cannot be told, so nothing is pushed in place of a review.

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

**Who reads it.** ``ship_grant(repo)`` is ``auto`` for an entry that says so in a
file that parses, or for a repository the toolkit delivers that the person set no grant
for; anything else (no file, a malformed file, an unknown value) is ``off``. A Hive reads
no file of its own: on the person's private SSH machine Hive (an SSH machine that reaches
the private network, which alone receives them) the grants are the Host's, synced
read-only with the person's settings (core/host_sync ``ship_doc``, without the Host
checkout each was given for), so SHIP delivers there what the person granted on the Host
(design docs/design/2026-12-18-ssh-hive-parity.md D3, D4); every other Hive (EC2, Elastic Workers, an SSH
machine that received nothing) reads ``off`` and never pushes (design §4.5). The Hive that
holds synced grants writes none (``_update`` refuses): the person changes a grant on the
Host and the next dispatch syncs it. What SHIP pushes is decided by
``grants_push(repo, branch)``: the person's grant covers only the checkout (``repo``) and
branch it was given for. Both are recorded here by the person's route, while the binding that
names the checkout and branch SHIP passes over (``Projects/*/bindings.yaml``) is a file
agents edit: a binding moved to another branch or another checkout of the same origin is not
granted, and an entry that does not record both covers nothing. Where SHIP fetches from
and pushes to is ``ship_url``: the origin URL read once when the person granted (``url``),
never the checkout's remote as git would resolve it at push time (core/ship_git).

A toolkit default covers the checkout and branch SHIP passes over, and the review asks the
binding's reviewers (core/ship_engine ``_reviewers``): all three come from the binding, a
file agents edit, and the default trusts them by design. What it sends is a code review a
person approves on the code host (nothing merges on its own), an owner session that could
rewrite the binding can already run the toolkit's own commands from its shell, and the
person's ``off`` for the repository ends it.

Writes are a locked read-modify-write (an flock on the sibling ``.lock``, then a temp
file and rename). Blocking file I/O: async callers run it off the event loop.

Public: ``policy_path``, ``POLICY_NAME``, ``ship_grant``, ``grant_source``, ``grants_push``,
``ship_url``, ``grant_url``,
``any_auto``, ``granted_entry``,
``set_grant``, ``ci_command``, ``set_ci_command``, ``MAX_CI_COMMAND``, ``GRANTS``,
``delivery``, ``delivery_source``, ``set_delivery``, ``toolkit_delivery``, ``DELIVERY_METHODS``,
``CLEAR_DELIVERY``, ``PolicyError``.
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


def _synced_here() -> bool:
    """This daemon is the person's private SSH machine Hive holding their grants, synced
    read-only from the Host (core/host_sync ``active``)."""
    if not _hive():
        return False
    from core import host_sync
    return host_sync.active()


def _off_here() -> bool:
    """Nothing is granted on this daemon: a Hive that holds no synced grants (an EC2 Hive,
    Elastic Workers, an SSH machine that does not reach the private network or received
    nothing yet)."""
    return _hive() and not _synced_here()


def _writable_here() -> None:
    """PolicyError on the Hive that holds the person's synced grants: they are set on the
    Host, and that Hive holds a read-only copy (checked before any key is read)."""
    if _synced_here():
        raise PolicyError("the person's grants are set on the Host; a Hive holds a read-only copy")


def _key(repo: "str | Path") -> str:
    """*repo*'s grant key: its origin's (``ship_ledger.repo_key``). On a Hive holding synced
    grants, the key of the URL the work order recorded for the clone, never the clone's own
    origin (the agent's to change): a clone that is not a work order's has none."""
    from core import ship_ledger
    if _synced_here():
        key = ship_ledger.url_key(ship_ledger.hive_recorded_url(repo))
        if key is None:
            raise PolicyError("not a work order's clone on this Hive")
        return key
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
    """The policy as the readers take it: on a Hive the grants synced from the Host
    (core/host_sync ``ship_doc``), or None; elsewhere the file (``_read_file``)."""
    if _hive():
        return _synced_doc()
    return _read_file()


def _read_file() -> Optional[dict]:
    """The policy file as written; None when there is none or it is not a policy file."""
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


def _synced_doc() -> Optional[dict]:
    """The grants synced to this Hive, as a policy file reads; None when none were synced or
    they are not a version-1 policy."""
    from core import host_sync
    try:
        data = host_sync.ship_doc()
    except Exception as exc:  # noqa: BLE001 — unreadable synced grants grant nothing
        logger.warning("ship_policy: the synced grants cannot be read (%s): every repository "
                       "reads as off", type(exc).__name__)
        return None
    if (not isinstance(data, dict) or data.get("version") != SCHEMA_VERSION
            or not isinstance(data.get("repos"), dict)):
        return None
    return json.loads(json.dumps(data))


def _hive_checkout(repo: "str | Path", branch: str) -> bool:
    """On a Hive holding synced grants: *repo* is the checkout SHIP passes over for
    *branch* here, a work order's own writable clone of the repository
    (core/ship_ledger ``hive_bound_repos``), and where its git fetches from and pushes to
    now is the repository the order recorded (``_remote_is_recorded``). The checkout the
    person granted is the Host's, which does not exist here."""
    from core import ship_ledger
    real = os.path.realpath(str(repo))
    if not any(os.path.realpath(str(p)) == real and b == branch
               for p, b in ship_ledger.hive_bound_repos()):
        return False
    return _remote_is_recorded(real)


def _remote_is_recorded(real: str) -> bool:
    """The clone's own config names exactly the URL its work order recorded (core/ship_git
    ``same_url``: scheme, user, host, port and path; never only the ledger key, which drops
    them): every ``remote.origin.url`` and ``remote.origin.pushurl`` value as written in
    the clone's config (``checkout_config``: scopes local and worktree, no url rewrite
    applied, so the person's own global ``insteadOf`` rule, which SwarmAI applies itself,
    never makes a recorded https URL look like another), and no ``url.*`` rule of the
    clone's own. SHIP itself never uses the clone's remote: it fetches from and pushes to the
    recorded URL with SwarmAI's own git config (core/ship_git); a clone whose config points
    elsewhere is not granted, so the change is seen. Read on every call."""
    from core import ship_git, ship_ledger
    want = ship_git.usable_url(ship_ledger.hive_recorded_url(real))
    rows = ship_git.checkout_config(Path(real)) if want is not None else None
    if want is None or rows is None:
        return False
    # a key written with no value reads None: "" then matches no URL, so nothing is granted
    urls = [(v or "").strip() for _s, k, v in rows
            if k.lower() in ("remote.origin.url", "remote.origin.pushurl")]
    origin = [v for _s, k, v in rows if k.lower() == "remote.origin.url"]
    rules = [k for _s, k, _v in rows if k.lower().startswith("url.")]
    if not origin or rules or any(not ship_git.same_url(u, want) for u in urls):
        logger.warning("ship_policy: the clone's origin is not the repository its work order "
                       "recorded%s; nothing is granted for it",
                       f" (its own config has {rules[0]})" if rules else "")
        return False
    return True


def _stored_entry(repo: "str | Path") -> Optional[dict]:
    """*repo*'s entry as stored (``_entry``), or None (no file, no entry, a bad key)."""
    data = _read()
    if data is None:
        return None
    try:
        entry = _entry(data, repo)
    except PolicyError:
        return None
    return entry if isinstance(entry, dict) else None


def _person_grant(entry: Optional[dict]) -> Optional[str]:
    """The grant the person set in *entry*: ``"auto"`` for an entry that says so, ``"off"``
    for one ``set_grant`` wrote (it records ``at``), else None: nobody set a grant (an
    entry ``set_ci_command`` or ``set_delivery`` made says ``off`` without ``at``)."""
    if not isinstance(entry, dict):
        return None
    if entry.get("ship") == "auto":
        return "auto"
    if entry.get("ship") == "off" and entry.get("at") is not None:
        return "off"
    return None


def granted_entry(repo: "str | Path") -> Optional[dict]:
    """*repo*'s entry when the person's own grant is ``auto`` (a copy), else None."""
    if _off_here():
        return None
    entry = _stored_entry(repo)
    if _person_grant(entry) == "auto":
        return json.loads(json.dumps(entry))
    return None


def any_auto() -> bool:
    """Whether any repository's grant may be ``auto`` (file reads, no git): the ship gate's
    fast path, so a push on an install that granted nothing costs no git call. A toolkit
    profile that declares a delivery counts (its repositories default to ``auto``), and so
    does a toolkit whose profiles cannot be read."""
    if _off_here():
        return False
    data = _read()
    if bool(data) and any(isinstance(e, dict) and e.get("ship") == "auto"
                          for e in data["repos"].values()):
        return True
    from core import code_host_profiles as chp
    if not chp.internal_profiles_dir().is_dir():
        return False
    try:
        return any(p.delivery is not None for p in chp.load_profiles())
    except chp.ProfileError:
        return True


def grant_source(repo: "str | Path") -> str:
    """Where *repo*'s grant comes from: ``"person"`` (the person set it), ``"toolkit"``
    (nobody set one and a toolkit profile delivers it: ``auto``) or ``"default"`` (``off``)."""
    if _off_here():
        return "default"
    if _person_grant(_stored_entry(repo)) is not None:
        return "person"
    return "toolkit" if _toolkit_delivers(repo) else "default"


def ship_grant(repo: "str | Path") -> str:
    """``"auto"`` when the person granted automatic pushes for *repo*, or set no grant for a
    repository a toolkit profile delivers (``toolkit_delivery``); else ``"off"``."""
    if _off_here():
        return "off"
    person = _person_grant(_stored_entry(repo))
    if person is not None:
        return person
    return "auto" if _toolkit_delivers(repo) else "off"


def grants_push(repo: "str | Path", branch: str) -> bool:
    """Whether the grant lets SHIP push *repo*'s *branch*: an ``auto`` entry of the
    person's whose recorded checkout is *repo* (both resolved) and whose recorded branch is
    *branch*. The grant's key is the origin URL, which every checkout of it shares, and the
    checkout and branch SHIP passes over come from a file agents edit, so they are checked
    against what the person granted. Anything missing or different: no. A repository the
    person set no grant for whose origin a toolkit profile delivers (``ship_grant`` reads
    ``auto`` from the profile): yes, for the checkout and branch SHIP passes over, since
    what it sends there is a code review its reviewers approve.

    On the person's private SSH machine Hive (grants synced from the Host, ``_read``) the
    checkout is this Hive's own: the grant (the person's, or the toolkit default) covers
    *repo* only when it is a work order's writable clone of the repository on *branch*
    (``_hive_checkout``), and a person's grant only for the branch it was given for."""
    if _off_here() or not isinstance(branch, str):
        return False
    stored = _stored_entry(repo)
    if _hive() and not _hive_checkout(repo, branch):
        return False
    if _person_grant(stored) is None:
        return _toolkit_delivers(repo)
    entry = granted_entry(repo)
    if entry is None or entry.get("branch") != branch:
        return False
    if _hive():
        return True
    recorded = entry.get("repo")
    if not isinstance(recorded, str) or not recorded:
        return False
    return os.path.realpath(recorded) == os.path.realpath(str(repo))


_NO_URL = ("is not a URL SHIP fetches from and pushes to (none, a password or token in it, "
           "a query, or a transport SHIP does not use)")


def ship_url(repo: "str | Path") -> "tuple[Optional[str], Optional[str]]":
    """(the URL SHIP fetches from and pushes to for *repo*, None) or (None, why): the URL
    git is handed for floors 1 and 2 (core/ship_git), never a remote name the checkout's
    config resolves.

    - On the person's private SSH machine Hive: the URL the clone's work order recorded
      (``grants_push`` checked the clone's origin is exactly it).
    - A grant of the person's: the origin URL ``set_grant`` read when the person granted
      (``url``; the only URL that may name a local repository, which the person saw). A
      grant given before grants recorded one: the URL the first pass read, kept in the ship
      ledger from then on (core/ship_ledger ``pin_url``), only when it is an https or ssh URL
      whose host and path are the grant's key (``_legacy_url``); otherwise nothing ships
      until the person grants again to confirm it.
    - A repository a toolkit profile delivers with no grant of the person's: the origin URL
      the profile matched (it is delivered as a review by the toolkit's command; SHIP only
      fetches from it).

    On the desktop the checkout's origin must still be exactly that URL (core/ship_git
    ``same_url``): an origin changed since the grant ships nothing until the person grants
    again. A URL with a password or token, a query or a transport helper is none SHIP uses."""
    from core import ship_git, ship_ledger
    if _hive():
        url = ship_git.usable_url(ship_ledger.hive_recorded_url(repo))
        return (url, None) if url else (None, f"the URL the work order recorded {_NO_URL}")
    current = _origin_url(repo)
    entry = _stored_entry(repo)
    if _person_grant(entry) is not None and "url" in (entry or {}):
        # the person saw and granted this URL: a local repository is allowed here only
        url = ship_git.usable_url((entry or {}).get("url"), allow_local=True)
        if url is None:
            return None, (f"the origin the grant was given for {_NO_URL}: the person grants "
                          "again once origin is a plain URL")
    elif _person_grant(entry) is not None:
        url, why = _legacy_url(repo, current)
        if url is None:
            return None, why
    else:
        url = ship_git.usable_url(current)
    if url is None:
        return None, f"the checkout's origin {_NO_URL}"
    if not ship_git.same_url(current, url):
        return None, (f"the checkout's origin is no longer {url}, the URL the grant was given "
                      "for; SHIP fetches from and pushes to that URL only, so nothing ships "
                      "until the person grants again for the new origin")
    return url, None


def _pinnable(repo: "str | Path", url: str) -> bool:
    """Whether *url* may stand for a grant given before grants recorded their URL: an
    ``https`` or ssh URL (never a local path, ``file://``, ``git://`` or ``http``) whose
    host and path are the grant's own key (``ship_ledger.url_key``; a ``local-*`` key, which
    names a checkout rather than a remote, never matches)."""
    from core import ship_git, ship_ledger
    n = ship_git.normalize_url(url) or ""
    if not n.startswith(("https://", "ssh://", "scp:")):
        return False
    try:
        key = _key(repo)
    except PolicyError:
        return False
    return not key.startswith("local-") and ship_ledger.url_key(url) == key


def _legacy_url(repo: "str | Path", current: Optional[str]) -> "tuple[Optional[str], Optional[str]]":
    """The URL of a grant given before grants recorded one: the one this repository's
    ledger pinned, else the checkout's origin as read now, pinned (core/ship_ledger
    ``pin_url``), each only when ``_pinnable``. Anything else is not pinned silently: (None,
    why), the person grants again to confirm the URL (``set_grant`` records it)."""
    from core import ship_git, ship_ledger
    cand = ship_git.usable_url(current)
    confirm = (f"the grant was given before SHIP recorded the URL it fetches from and pushes "
               f"to; the person grants again to confirm {cand or current or 'the origin'}")
    try:
        kept = ship_ledger.load(repo).get("url")
        if isinstance(kept, str) and kept:
            return (kept, None) if _pinnable(repo, kept) else (None, confirm)
        if cand is None or not _pinnable(repo, cand):
            return None, confirm
        pinned = ship_ledger.pin_url(repo, cand)
    except ship_ledger.LedgerError as exc:
        return None, f"the URL SHIP pushes to could not be kept ({exc})"
    return (pinned, None) if pinned and _pinnable(repo, pinned) else (None, confirm)


def grant_url(repo: "str | Path") -> Optional[str]:
    """The URL the person's settings view shows next to *repo*'s grant (core/human_settings):
    where SHIP fetches from and pushes to while it holds. Read only, nothing is pinned.

    - On a Hive: the work order's URL.
    - A grant of the person's: the URL it recorded (``set_grant``); for a grant given before
      grants recorded one, the ledger's pin, else the origin a pass would pin, each only when
      ``_pinnable`` (None otherwise: the person grants again to confirm).
    - Not granted by the person (theirs is ``off``, or none): the URL a grant would record
      now (``set_grant`` refuses a grant for another URL than the one shown, ``expect``), or
      None when origin is none SHIP uses. Never the URL an ``off`` grant recorded: once
      origin moved, a grant sent with it would be refused at every try."""
    from core import ship_git, ship_ledger
    if _hive():
        return ship_ledger.hive_recorded_url(repo)
    entry = _stored_entry(repo)
    if _person_grant(entry) != "auto":
        return ship_git.usable_url(_origin_url(repo), allow_local=True)
    if "url" in (entry or {}):
        value = (entry or {}).get("url")
        return value if isinstance(value, str) and value else None
    try:
        kept = ship_ledger.load(repo).get("url")
    except ship_ledger.LedgerError:
        return None
    if isinstance(kept, str) and kept:
        return kept if _pinnable(repo, kept) else None
    cand = ship_git.usable_url(_origin_url(repo))
    return cand if cand and _pinnable(repo, cand) else None


@contextmanager
def _update() -> Iterator[dict]:
    """Locked read-modify-write of the policy file; the dict yielded is written. Refused
    on the person's private SSH machine Hive that holds their grants: they are set on the
    Host, and that Hive holds a read-only copy (core/host_sync)."""
    from core.run_lock import atomic_write_json
    from utils.file_lock import flock_exclusive_nb, flock_unlock
    if _synced_here():
        raise PolicyError("the person's grants are set on the Host; a Hive holds a read-only copy")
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
                if path.exists() and _read_file() is None:
                    # never overwrite a file we cannot read: set it aside, keep it
                    aside = path.with_name(f"{path.name}.corrupt-{time.strftime('%Y%m%dT%H%M%S')}")
                    os.replace(path, aside)
                    logger.warning("ship_policy: unreadable policy set aside as %s", aside.name)
                data = _read_file() or {"version": SCHEMA_VERSION, "repos": {}}
                yield data
                atomic_write_json(path, data)
            finally:
                flock_unlock(fd)
    finally:
        _GUARD.release()


def set_grant(caller: "caller_identity.Caller", repo: "str | Path", ship: str,
              branch: Optional[str] = None, expect: Optional[str] = None) -> dict:
    """The person grants (``auto``) or withdraws (``off``) automatic pushes for *repo*
    (its main checkout; *branch* the binding's branch: ``grants_push`` lets SHIP push only
    that checkout's that branch). *expect*: the URL the person was shown (``grant_url``),
    required for ``auto`` on this one path every grant takes: an ``auto`` grant without it,
    or for an origin that is another by now, is refused, so what is recorded is what they
    saw. Raises ``caller_identity.NotThePerson`` for any other caller, before anything is
    read or written; ``PolicyError`` for a value that is not one of ``GRANTS``, an ``auto``
    grant naming no URL or an origin other than *expect*."""
    caller_identity.require_person(caller, "granting automatic pushes")
    _writable_here()
    if ship not in GRANTS:
        raise PolicyError(f"ship must be one of {', '.join(GRANTS)}")
    key = _key(repo)
    from core import ship_git
    # the URL SHIP fetches from and pushes to while this grant holds (``ship_url``), read
    # once now, as the person grants: never again from the checkout at push time
    # the person sees this checkout when granting: its origin may be a local repository
    url = ship_git.usable_url(_origin_url(repo), allow_local=True)
    if ship == "auto" and not expect:
        # never a URL the person was not shown: a view with none (origin is not a URL SHIP
        # uses) grants nothing, and a request without one is refused, not recorded blind
        raise PolicyError("a grant names the URL SHIP will send to, as the person was shown "
                          "it; none was given: nothing was granted, look at it again")
    if ship == "auto" and not ship_git.same_url(url, expect):
        raise PolicyError(f"the checkout's origin is now {url or 'none SHIP uses'}, not "
                          f"{expect} as shown: nothing was granted; look at it again")
    with _update() as data:
        _carry(data, repo, key)
        entry = data["repos"].setdefault(key, {})
        entry.update({"ship": ship, "repo": str(Path(os.path.realpath(str(repo)))),
                      "branch": branch, "url": url, "at": int(time.time())})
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
    _writable_here()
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
#: ``set_delivery``'s method that clears the person's setting: the toolkit profile's delivery
#: applies again where one is declared, else git push
CLEAR_DELIVERY = "default"


#: (checkout, its .git/config's inode, mtime and size) -> its origin URL: a grant read asks
#: for it several times per repository (ship_grant, grant_source, delivery, ...), and git is
#: asked again only once the config file changed
_ORIGINS: "dict[tuple, str]" = {}
_ORIGINS_MAX = 256
#: where git says a value came from when it is the checkout's own config file
_OWN_CONFIG = "file:.git/config"


def _origin_url(repo: "str | Path") -> Optional[str]:
    """*repo*'s ``origin`` URL, or None (no origin, git cannot answer). Kept per checkout
    while its ``.git/config`` is unchanged, and only when git says the URL is written in that
    file itself, which then holds no include and has no ``config.worktree`` beside it: a URL
    from anywhere else (an included file, another config level) is asked again every time,
    as is a linked worktree's (its ``.git`` is a file)."""
    from core import ship_ledger
    real = ship_ledger._real(repo)
    cfg = real / ".git" / "config"
    try:
        st = cfg.stat()
        key: Optional[tuple] = (str(real), st.st_ino, st.st_mtime_ns, st.st_size)
    except OSError:
        key = None
    if key is not None and key in _ORIGINS:
        return _ORIGINS[key]
    try:
        rc, out = ship_ledger._git(real, "config", "--show-origin", "--get", "remote.origin.url",
                                   ok=(0, 1))
    except ship_ledger.LedgerError:
        return None
    where, _, url = out.strip().partition("\t") if rc == 0 else ("", "", "")
    value = url.strip() or None
    if key is not None and value is not None and where == _OWN_CONFIG and _plain(cfg):
        if len(_ORIGINS) >= _ORIGINS_MAX:
            _ORIGINS.clear()
        _ORIGINS[key] = value
    return value


def _plain(cfg: Path) -> bool:
    """Whether the config file *cfg* pulls in no other file (no ``[include`` /
    ``[includeIf`` section, no ``config.worktree`` beside it): then its own state is all
    that can change the origin it holds."""
    try:
        text = cfg.read_text(encoding="utf-8", errors="replace").lower()
    except OSError:
        return False
    return "[include" not in text.replace(" ", "") and not (cfg.parent / "config.worktree").exists()


def _toolkit_profile(repo: "str | Path") -> "tuple[Optional[object], Optional[str]]":
    """(the toolkit code host profile *repo*'s origin matches, or None; why the toolkit's
    profiles cannot be read, or None). No toolkit profiles directory: (None, None) with no
    git call. On a Hive holding synced grants, a matching profile that delivers counts only
    while the toolkit is the copy this daemon installed (core/toolkit_sync ``intact``; a
    copy changed there, or not installed since this daemon started, gives a reason, so
    nothing is delivered until the Host's next sync); a repository no profile delivers
    gets its plain push, as without a toolkit."""
    from core import code_host_profiles as chp
    if not chp.internal_profiles_dir().is_dir():
        return None, None
    synced = _synced_here()
    # on a Hive holding synced grants, the repository the work order recorded, never the
    # clone's own origin (the agent's to change)
    if synced:
        from core import ship_ledger
        origin = ship_ledger.hive_recorded_url(repo)
    else:
        origin = _origin_url(repo)
    if origin is None:
        return None, None
    try:
        prof = chp.for_origin(origin)
    except chp.ProfileError as exc:
        from core.task_spec import _clone_host, _private_host
        host = _clone_host(origin)
        if host and _private_host(host, ["github.com"]):
            return None, None          # no toolkit profile may cover github.com
        return None, str(exc)
    if synced and prof is not None and getattr(prof, "delivery", None) is not None:
        from core import toolkit_sync
        if not toolkit_sync.intact():
            # its delivery commands are not known to be the person's
            return None, "the toolkit on this Hive is not the copy the Host installed"
    return prof, None


def toolkit_delivery(repo: "str | Path") -> Optional[dict]:
    """The command delivery a toolkit code host profile gives *repo* (core/code_host_profiles
    ``delivery``): ``{"method": "command", "deliver_command", "readback_command",
    "source": "toolkit", "profile"}``; ``{"method": "invalid", "why", "source": "toolkit"}``
    when the toolkit's profiles cannot be read and *repo* may be one of its repositories;
    None when no toolkit profile delivers it. ``"multi_repo": True`` is added only when the
    profile takes several repositories in one review (core/ship_sets): every other
    delivery reads exactly as before."""
    prof, why = _toolkit_profile(repo)
    if why is not None:
        return {"method": "invalid", "source": "toolkit",
                "why": f"the internal toolkit's code host profiles cannot be read: {why}"}
    if prof is None or prof.delivery is None:
        return None
    out = {"method": "command", "deliver_command": prof.delivery.deliver,
           "readback_command": prof.delivery.readback, "source": "toolkit",
           "profile": prof.name}
    if prof.delivery.multi_repo:
        out["multi_repo"] = True
    return out


def _person_delivery(entry: Optional[dict]) -> bool:
    """Whether *entry* holds a delivery setting of the person's (``set_delivery`` writes
    ``delivery_at``; an older file may carry only ``delivery``)."""
    return isinstance(entry, dict) and ("delivery" in entry or "delivery_at" in entry)


def delivery_source(repo: "str | Path") -> str:
    """Where *repo*'s delivery comes from: ``"person"`` (``set_delivery``), ``"toolkit"`` (a
    toolkit profile, nothing of the person's) or ``"default"`` (git push)."""
    if _person_delivery(_stored_entry(repo)):
        return "person"
    return "toolkit" if toolkit_delivery(repo) is not None else "default"


def _toolkit_delivers(repo: "str | Path") -> bool:
    """Whether *repo*'s delivery is a toolkit profile's usable command delivery (no delivery
    setting of the person's overrides it): what makes its grant default to ``auto``. A
    toolkit whose profiles cannot be read grants nothing (its ``invalid`` delivery only
    stops a repository the person granted), and nor does a toolkit repository the person
    set a delivery for (``push`` or their own commands): that stored setting keeps the
    meaning it had, its grant the person's alone, and the default never grants a push."""
    d = delivery(repo)
    return d.get("source") == "toolkit" and d["method"] == "command"


def delivery(repo: "str | Path") -> dict:
    """How SHIP delivers *repo*'s landings, as the person set it (``set_delivery``):
    ``{"method": "push"}`` when nothing else is set (no file, no entry, no ``delivery``
    field, or ``"push"``); ``{"method": "command", "deliver_command", "readback_command"}``
    for a command delivery whose two commands are valid command lines; otherwise
    ``{"method": "invalid", "why"}``: SHIP then delivers nothing at all, by any method
    (a repository set to deliver by command is never pushed because its setting broke).
    When the person set nothing for *repo* (no ``delivery`` and no ``delivery_at``), a
    toolkit profile's delivery applies (``toolkit_delivery``)."""
    entry = _stored_entry(repo)      # the grant's entry, the earlier key included (``_entry``)
    if not _person_delivery(entry):
        return toolkit_delivery(repo) or {"method": "push"}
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
    cleared) or ``command`` with both commands (one command line each); or clears their
    setting with ``CLEAR_DELIVERY`` (``default``), so the toolkit profile's delivery
    applies again where one is declared, else git push. Raises
    ``caller_identity.NotThePerson`` for any other caller, before anything is read or
    written; ``PolicyError`` for an unknown method or a command delivery without two valid
    commands. The grant (``set_grant``) is separate: with it off nothing is delivered."""
    caller_identity.require_person(caller, "setting how a repository's landings are delivered")
    _writable_here()
    if method not in (*DELIVERY_METHODS, CLEAR_DELIVERY):
        raise PolicyError(f"delivery must be one of {', '.join((*DELIVERY_METHODS, CLEAR_DELIVERY))}")
    if method == "command":
        deliver = _command_value(deliver_command, "deliver command")
        readback = _command_value(readback_command, "readback command")
        if deliver is None or readback is None:
            raise PolicyError("a command delivery needs both a deliver command and a readback "
                              "command")
    if method == CLEAR_DELIVERY and not _person_delivery(_stored_entry(repo)):
        return {}                      # nothing of the person's to clear: no write
    key = _key(repo)
    with _update() as data:
        _carry(data, repo, key)
        if method == CLEAR_DELIVERY:
            entry = data["repos"].get(key)
            if not isinstance(entry, dict):
                return {}
            for k in ("delivery", "deliver_command", "readback_command", "delivery_at"):
                entry.pop(k, None)
            return json.loads(json.dumps(entry))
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
