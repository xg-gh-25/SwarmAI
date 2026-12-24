"""hive_alias — the short name the person gives one of their machines (an EC2 Hive or an SSH
machine), shown wherever the machine is named.

The alias is a label only, never a key: ``hive_instances.name`` stays what dispatch's
``--hive``, run records, Hive roles and IAM names use. ``alias`` (database/sqlite v37) is
NULL when the machine has none.

The rules (``check``): trimmed, 1 to ``MAX_CHARS`` characters in any language, no control or
format character and no line break; unique among this Host's machines regardless of case, and
never another machine's ``name`` regardless of case (so ``--hive <alias>`` can never mean two
machines). Empty or None clears it. Elastic Workers keeps its fixed label and takes none, and
no alias takes its name. The other direction holds too: a new machine's name is never an
existing alias (``name_taken``, asked by every path that adds one).

Readers: routers/hive ``set_alias`` (the write), core/swarm_out ``hives`` / ``fleet`` / the
runs answer (each machine and each run carry it), routers/hive's EC2 and SSH lists (the Swarm
Out settings rows), scripts/swarm_out ``_hive_id`` (``--hive`` takes an alias too: ``resolve``)
and core/attention_authority's SSH machine items (``shown``).

Public: ``MAX_CHARS``, ``RESERVED``, ``AliasError``, ``normalize``, ``check``, ``name_taken``,
``rows_of``, ``shown``, ``resolve``, ``column``.
"""
from __future__ import annotations

import unicodedata
from typing import Any, Iterable, Optional

#: the longest alias, in characters (code points); a pill and a run card show it whole
MAX_CHARS = 24


class AliasError(ValueError):
    """An alias the rules refuse; ``conflict`` True when another machine already has it as
    its alias or name (the route answers 409), else the text itself is wrong (422)."""

    def __init__(self, message: str, conflict: bool = False) -> None:
        super().__init__(message)
        self.conflict = conflict


def _bad_char(ch: str) -> bool:
    # C*: control, format (zero-width, bidi overrides), surrogate, private use, unassigned;
    # Zl / Zp: line and paragraph separators
    return unicodedata.category(ch)[0] == "C" or unicodedata.category(ch) in ("Zl", "Zp")


def normalize(value: Optional[str]) -> Optional[str]:
    """The alias to store: the value trimmed, None for an empty or missing one (clears it).
    Raises AliasError for a value that is too long or holds a control character or a line
    break."""
    if value is None:
        return None
    if not isinstance(value, str):
        raise AliasError("alias must be text or null")
    text = value.strip()
    if not text:
        return None
    if any(_bad_char(ch) for ch in text):
        raise AliasError("alias cannot contain control characters or line breaks")
    if len(text) > MAX_CHARS:
        raise AliasError(f"alias is at most {MAX_CHARS} characters")
    return text


#: names no alias may take, whether or not the machine exists yet: Elastic Workers' row name
#: (hive/agentcore_provisioner ELASTIC_NAME, pinned by tests/test_hive_alias.py) and its label
RESERVED = ("elastic", "Elastic Workers")


def _key(text: str) -> str:
    """How two names are compared: NFKC (full-width and compatibility forms fold to one) and
    case-insensitive."""
    return unicodedata.normalize("NFKC", text).casefold()


def check(value: Optional[str], machine_id: str, rows: Iterable[dict[str, Any]]) -> Optional[str]:
    """The alias to store for *machine_id*, checked against every machine of this Host
    (*rows*: each with ``id``, ``name`` and ``alias``). Raises AliasError: the text is wrong,
    or (``conflict``) another machine has it as its alias or as its name, regardless of case,
    or it is a ``RESERVED`` name."""
    text = normalize(value)
    if text is None:
        return None
    key = _key(text)
    if key in {_key(r) for r in RESERVED}:
        raise AliasError(f"{text!r} is the name of Elastic Workers", conflict=True)
    for r in rows:
        if str(r.get("id")) == str(machine_id):
            continue
        if _key(str(r.get("name") or "")) == key:
            raise AliasError(f"{text!r} is the name of another machine", conflict=True)
        if _key(str(r.get("alias") or "")) == key:
            raise AliasError(f"another machine is already called {text!r}", conflict=True)
    return text


def name_taken(name: str, rows: Iterable[dict[str, Any]]) -> Optional[str]:
    """Why a new machine may not be called *name*: another machine has it as its name or its
    alias (regardless of case, ``_key``), so ``--hive`` would mean two machines; None when it
    is free. Every path that adds a machine asks it (routers/hive ``create_instance``,
    hive/ssh_provisioner ``add``, hive/fleet ``_free_name``)."""
    key = _key(name)
    for r in rows:
        if _key(str(r.get("name") or "")) == key:
            return f"a Hive named {name} already exists"
        if _key(str(r.get("alias") or "")) == key:
            return f"another machine is called {name} (its alias): choose another name or change that alias"
    return None


async def rows_of(conn) -> list[dict[str, Any]]:
    """Every machine's ``id``, ``name`` and ``alias`` on an open aiosqlite connection to the
    store (``alias`` None on a store from before v37)."""
    cols = {r[1] for r in await (await conn.execute("PRAGMA table_info(hive_instances)")).fetchall()}
    if not cols:                                     # no table yet: no machine
        return []
    cur = await conn.execute(f"SELECT id, name, {column(cols)} FROM hive_instances")
    return [{"id": r[0], "name": r[1], "alias": r[2]} for r in await cur.fetchall()]


def shown(row: dict[str, Any]) -> str:
    """The name a machine is shown by: its alias when it has one, else its name."""
    alias = row.get("alias")
    return alias if isinstance(alias, str) and alias.strip() else str(row.get("name") or "")


def resolve(value: str, rows: Iterable[dict[str, Any]]) -> Optional[dict[str, Any]]:
    """The machine *value* names: the one with that exact name, else the one whose alias is
    *value* regardless of case; None when none (or, for an alias, more than one) does."""
    rows = [r for r in rows if isinstance(r, dict)]
    exact = [r for r in rows if r.get("name") == value]
    if len(exact) == 1:
        return exact[0]
    if exact:
        return None
    key = _key(value.strip())
    if not key:
        return None
    by_alias = [r for r in rows if isinstance(r.get("alias"), str) and _key(r["alias"]) == key]
    return by_alias[0] if len(by_alias) == 1 else None


def column(cols: Iterable[str]) -> str:
    """The SQL for the alias in a SELECT on ``hive_instances``: the column, or NULL on a store
    from before v37 (a test store, a database not migrated yet)."""
    return "alias" if "alias" in set(cols) else "NULL"
