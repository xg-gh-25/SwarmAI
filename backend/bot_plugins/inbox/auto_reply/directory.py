"""Who is a leader of the person, asked of the company's people directory at that moment.

The product knows no company. An internal toolkit may bring a directory as one command, declared
in its ``toolkit.toml``::

    [people_directory]
    lookup = "bin/people-lookup"

It is resolved like a code host profile's commands (``core.code_host_profiles``: a relative
program is one of the toolkit's own) and run without a shell with one or more workspace user
names as arguments. It answers on stdout, exit 0::

    {"people": {"<name>": {"found": true, "level": 7, "chain": ["<manager>", "<their manager>"]}}}

``level`` is a whole number, higher is more senior. ``chain`` is the person's managers from the
nearest up. A name it does not know has ``"found": false``. What it cannot tell it leaves out:
nothing is guessed from an answer that is missing, malformed or late.

**The rule** (``held_by``): a sender in the person's own chain at any height, or of a higher
level than the person, always gets a draft. So does everyone when the directory does not answer,
does not know one of the two, gives no level, or gives the person no manager.

``held_now`` is for the page: the last answers of today, asked again after a day. A send never
uses them.

Public: ``installed``, ``lookup``, ``held_by``, ``held_now``, ``Entry``, ``Leader``,
``DirectoryError``.
"""
from __future__ import annotations

import json
import logging
import re
import shlex
import subprocess
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Optional

logger = logging.getLogger(__name__)

TIMEOUT_S = 30.0
MAX_ASKED = 60
PAGE_AGE = timedelta(days=1)
#: a user name that may be an argument: never an option, never a path
_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}")


class DirectoryError(RuntimeError):
    """The directory did not answer in a way that can be used."""


@dataclass(frozen=True)
class Entry:
    found: bool = False
    level: Optional[int] = None
    chain: Optional[tuple[str, ...]] = None


@dataclass(frozen=True)
class Leader:
    """Why a sender is held. ``rule``: chain (``height`` 1 is the person's manager), level,
    directory_you, directory_sender."""

    rule: str
    height: int = 0


def _command() -> Optional[str]:
    from core import internal_toolkit
    from core.code_host_profiles import ProfileError, _toolkit_command
    try:
        line = internal_toolkit.people_directory()
        return None if line is None else _toolkit_command(
            line, "people directory lookup", internal_toolkit.toolkit_dir(), internal_toolkit.MANIFEST)
    except (internal_toolkit.ToolkitError, ProfileError) as exc:
        raise DirectoryError(str(exc)) from None


def installed() -> bool:
    """Whether this install has a directory. One that is declared wrongly counts: it then holds
    everybody, it never silently gives way to the person's list."""
    try:
        return _command() is not None
    except DirectoryError:
        return True


def lookup(names: list[str]) -> dict[str, Entry]:
    """Ask for *names* now. Blocking. Raises ``DirectoryError``; a name that was not answered is
    an ``Entry`` not found."""
    from core import process_group
    from core.internal_toolkit import toolkit_dir
    command = _command()
    if command is None:
        raise DirectoryError("no people directory is installed")
    asked = list(dict.fromkeys(n.lower() for n in names if _NAME.fullmatch(n)))[:MAX_ASKED]
    if not asked:
        return {}
    try:
        done = process_group.run([*shlex.split(command), *asked], capture_output=True, text=True,
                                 cwd=str(toolkit_dir()), timeout=TIMEOUT_S, grace=0)
    except subprocess.TimeoutExpired:
        raise DirectoryError(f"no answer within {int(TIMEOUT_S)} s") from None
    except (OSError, ValueError) as exc:
        raise DirectoryError(f"could not start ({type(exc).__name__})") from None
    if done.returncode != 0:
        raise DirectoryError(f"exit {done.returncode}")
    try:
        people = json.loads(done.stdout)["people"]
    except (ValueError, KeyError, TypeError):
        raise DirectoryError("the answer is not the JSON the contract gives") from None
    if not isinstance(people, dict):
        raise DirectoryError("the answer is not the JSON the contract gives")
    given = {str(k).lower(): v for k, v in people.items()}
    return {name: _entry(given.get(name)) for name in asked}


def _entry(raw: object) -> Entry:
    if not isinstance(raw, dict) or raw.get("found") is not True:
        return Entry()
    level, chain = raw.get("level"), raw.get("chain")
    good = isinstance(chain, list) and all(isinstance(c, str) and c.strip() for c in chain)
    return Entry(found=True, level=level if isinstance(level, int) and not isinstance(level, bool) else None,
                 chain=tuple(c.strip().lower() for c in chain) if good else None)


def held_by(me: str, sender: str, people: dict[str, Entry]) -> Optional[Leader]:
    """The rule (module docstring); None: *sender* is no leader of *me*."""
    mine, theirs = people.get(me.lower(), Entry()), people.get(sender.lower(), Entry())
    if not mine.found or mine.level is None or not mine.chain:
        return Leader("directory_you")
    if sender.lower() in mine.chain:
        return Leader("chain", mine.chain.index(sender.lower()) + 1)
    if not theirs.found or theirs.level is None:
        return Leader("directory_sender")
    return Leader("level") if theirs.level > mine.level else None


#: the page's last answers: (when, who was asked, the answers) (this process)
_page: Optional[tuple[datetime, frozenset[str], dict[str, Entry]]] = None


def held_now(me: str, senders: list[str], *, again: bool = False) -> dict:
    """For the page: ``{at, people: [{name, rule, height}]}``: the person's chain and those of
    *senders* the rule holds (``directory_sender``: not known, or no level), from an answer at most a day old. Blocking."""
    global _page
    from core.messages import store
    asked = frozenset(n.lower() for n in [me, *senders])
    if again or _page is None or store.now() - _page[0] >= PAGE_AGE or not asked <= _page[1]:
        _page = (store.now(), asked, lookup([me, *senders]))
    at, _, people = _page
    mine = people.get(me.lower(), Entry())
    if not mine.found or mine.level is None or not mine.chain:
        raise DirectoryError("the directory does not know you, or gives you no level or manager")
    out = [{"name": name, "rule": "chain", "height": n} for n, name in enumerate(mine.chain, 1)]
    for sender in sorted(set(senders)):
        leader = held_by(me, sender, people)
        if leader is not None and leader.rule != "chain":
            out.append({"name": sender, "rule": leader.rule, "height": 0})
    return {"at": store.ts(at), "people": out}
