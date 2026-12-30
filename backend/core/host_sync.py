"""host_sync — the person's own settings and skills, synced read-only to their private SSH
machine Hive (design docs/design/2026-12-18-ssh-hive-parity.md G1, G2, G4, G5; D1, D3).

A Hive on the person's own machine inside their network (carrier ``ssh``,
``reaches_private: true``) is the person's remote desktop: a task dispatched there may do
what it may do on the person's own daemon. What that needs beyond the Brain
(core/brain_sync) and the internal toolkit (core/toolkit_sync) is the person's own setup on
the Host. It travels as a sync unit of its own, with its own digest and install record:

- **What travels** (``collect``, the Host):
  - ``settings.json``: ``{"version": 1, "mcp": {name: fingerprint}, "mcp_answers": [tool],
    "tool_risk_overrides": {tool: class}, "ship": {"version": 1, "repos": {key: entry}},
    "mcp_pins": {name: entry hash}, "mcp_late_pins": {name: entry hash}}`` (the pins: below):
    the names of the MCP servers enabled on the Host with the fingerprint of each one's
    config (core/mcp_alignment ``host_servers``: never a command line); the tools whose
    "approve and remember" answer (core/mcp_declarations) was given for the server the
    Host has under that name now; the person's tool overrides (core/tool_risk); and the
    person's ship grants (core/ship_policy), each entry without the Host checkout path it
    was given for (that path is the Host's).
  - ``skills/user/<name>/…`` and ``skills/plugin/<name>/…``: the person's own skills and
    plugin skills (core/skill_manager's ``user`` and ``plugin`` tiers on the Host), every
    regular file with a plain name; hidden files, byte caches and links that leave a skill
    stay home, and so does a skill that does not fit the package's skill budget (named in
    the settings' ``skills_left_home``), so the settings always travel.
  Nothing private of the person's context (USER, MEMORY, STEERING, TOOLS, EVOLUTION,
  TIMELINE, DailyActivity) is part of it: a Hive session never gets those (D5).
- **Who receives it** (``sync``, the Host): only a Hive this Host's own record says is an
  SSH machine that reaches the private network (core/brain_sync_host ``receives_internal``,
  the one predicate the toolkit and internal skills follow). An EC2 Hive, Elastic Workers,
  a record that says nothing or cannot be read: nothing is sent. Pushed when the Hive's
  digest differs (``GET`` first), once per dispatch, never stopping it.
- **Install** (``install``, the Hive, ``PUT /api/hive/host-sync``): only on a Hive that is an
  SSH machine itself (core/hive_ssh_mode). Written whole into
  ``<app data>/host-sync-versions/<digest>-<n>/`` (files created exclusively, never
  through a link, the marker last), then ``<app data>/host-sync`` is pointed at it in one
  step, as core/toolkit_sync does. Then the MCP servers are aligned by name
  (core/mcp_alignment ``align``): the answer says which names were found, which this
  machine has no entry for and which it cannot use, and so does ``GET``.
- **Read-only on the Hive** (D3): nothing on the Hive writes these files but ``install``,
  which keeps the hash of each file it wrote in the daemon's own memory (``_VERIFIED``,
  never on disk). Every reader takes the installed copy only while its bytes are those
  (``settings``, ``skills_dir``, ``state``): a copy changed on the Hive, or one installed
  before the daemon restarted, grants, answers and overrides nothing and is resent by the
  Host's next sync, which always comes before a task. (A Hive's agent runs as the same OS
  user as its daemon, core/hive_workspace: what it cannot do is make a changed copy count;
  keeping it from changing files at all needs the agent under its own user.)
  the readers (``settings``) are core/ship_policy (grants), core/mcp_declarations
  (remembered answers), core/tool_risk (overrides), core/skill_manager (the two skill
  tiers) and core/mcp_alignment (the names). Every setter of those stores refuses on a
  Hive; the Host stays the source. The directory and its versions are control files
  (core/protected_paths ``host_sync_rules``): every chat session's file tools are denied
  them.

``active()`` is the Hive's own side of D1: an SSH machine Hive with a package installed
here; on any other daemon (the Host, an EC2 Hive, Elastic Workers) it is False and every
reader above behaves as before.

- **Kept in line** (``push_all``, the Host): after the person changes a ship grant, a
  delivery, a CI reader command, a remembered answer or the private-network setting, every
  SSH machine Hive is brought in line at once, not only at the next dispatch, each reached
  as a dispatch reaches it (its tunnel, ``_record_of``). A sync to an SSH machine that does
  not (any more) reach the private network asks it to drop its copy (``withdraw``,
  ``DELETE /api/hive/host-sync``); the Host's pins for it are dropped only once it
  answered, and until then it is marked pending (``WITHDRAWS``) and asked again by every
  probe round (``retry_withdraws``) and every dispatch to it, which places nothing there
  before it was done (core/swarm_out ``_sync_host``), so a machine taken off the private
  network keeps nothing of the person's once it is reached. A dispatch asks only a machine
  that may hold a copy (``may_hold``); one whose withdraw was done and that was sent
  nothing since (``WITHDRAWN``, ``note_sent``) is dispatched to without the request. A
  machine no record names, as one an older Host synced, may hold a copy: it is asked.
- **Pinned MCP entries** (``PINS``, kept on the Host): the Hive reports a hash of each MCP
  entry of the machine's own config (``machine_entries``: command, arguments, environment,
  URL, core/mcp_alignment ``entry_digest``; hashes only). The Host pins, per Hive and name,
  the hash it receives when the name first appears in its list for that Hive, or that the
  machine had none (``ABSENT``), and keeps it (``pins_for``); it sends the pins with the
  settings (``mcp_pins``). The Hive aligns and credits only an entry whose hash is the
  pinned one. A name pinned absent that the machine reports with a usable entry at a later
  sync (the person installed the server there afterwards) is pinned at that sync, from
  that hash, as a *late* pin (``mcp_late_pins``): the Hive aligns and loads it, but
  credits it with none of the person's synced remembered answers or overrides, because
  the entry may have been planted by a task there under a name the Host enables. Its
  tools are decided as those of any server not pinned for the person: by the declaration
  table and the server's own annotations, and a tool nothing declares asks (on an
  unattended Hive, it is refused). Loading a planted entry gives a task nothing new (it
  runs as the person on that machine, could run the program itself, and could add it to
  the Hive's own MCP list under that name); crediting the person's answers to it would.
  The person who wants their answers to count for it turns the machine's private-network
  setting off and on, which pins it anew as a first pin (below). A Hive of an older version, which
  does not read ``mcp_late_pins``, does not align a late pin at all.
  A later change of the machine's ``~/.claude.json`` (a task on the Hive could make one)
  to a pinned entry, late or not, is neither aligned nor credited (core/mcp_alignment
  ``CHANGED``), and is reported to the Host; nothing on the Hive can move a pin, as the
  pins live in the Host's data. A changed entry is pinned again only after the Host
  withdraws the person's settings from that machine (``drop_pins``): the person turns the
  machine's private-network setting off (routers/hive pushes at once, which withdraws) and
  on again (which sends anew and pins what the machine has then, as first pins). The
  Host's pins file is a control file (core/protected_paths ``host_sync_rules``); the
  machine's ``~/.claude.json`` and the Hive's MCP list stay editable as on the person's
  own computer, as a synced answer counts only for the aligned entry at its first pin.

Public: ``MARKER``, ``ROOT``, ``VERSIONS``, ``PINS``, ``HostSyncError``, ``collect``,
``unpack``, ``install``, ``withdraw``, ``state``, ``sync``, ``push_all``,
``push_all_soon``, ``retry_withdraws``, ``WITHDRAWS``, ``CONFIG_NOTES``, ``pins_for``, ``drop_pins``, ``note_sent``, ``may_hold``, ``WITHDRAWN``, ``settings``, ``active``, ``skills_dir``,
``mcp_names``, ``pinned``, ``credited``, ``machine_entries``, ``mcp_answers``, ``overrides``,
``ship_doc``, ``realign``.
"""
from __future__ import annotations

import hashlib
import io
import json
import logging
import os
import re
import shutil
import tarfile
import threading
import time
import zlib
from pathlib import Path
from typing import Any, Optional

logger = logging.getLogger(__name__)

MARKER = ".swarmai-host-sync.json"
ROOT = "host-sync"
VERSIONS = "host-sync-versions"
SETTINGS = "settings.json"
SKILL_KINDS = ("user", "plugin")
SCHEMA_VERSION = 1
MAX_PACKAGE_BYTES = 20 * 1024 * 1024
MAX_UNPACKED_BYTES = 64 * 1024 * 1024
MAX_MEMBERS = 5000
MAX_SETTINGS_BYTES = 4 * 1024 * 1024
#: what the person's skills may take of a package, so it always fits ``MAX_PACKAGE_BYTES``
#: packed with the settings (``_skill_files`` leaves a skill that does not fit home)
MAX_SKILL_BYTES = 12 * 1024 * 1024
MAX_SKILL_MEMBERS = 3000
#: the Host's pins, ``{hive id: {name: core/mcp_alignment entry_digest, or ABSENT, or
#: LATE + entry_digest}}``, in the Host's app data dir (``pins_for``, ``drop_pins``)
PINS = "host-sync-pins.json"
SYNC_TIMEOUT_S = 120.0
_PART = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9._+-]{0,127}$")
_SKILL = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,127}$")
_HEX64 = re.compile(r"^[0-9a-f]{64}$")
_SKIP_PARTS = frozenset({"__pycache__", "node_modules"})


class HostSyncError(ValueError):
    """The package cannot be made or installed; ``status`` is the HTTP answer."""

    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


def _member_ok(rel: str) -> bool:
    """``settings.json``, or ``skills/<user|plugin>/<skill>/<plain path>``."""
    if rel == SETTINGS:
        return True
    parts = rel.split("/")
    return (4 <= len(parts) <= 12 and parts[0] == "skills" and parts[1] in SKILL_KINDS
            and bool(_SKILL.fullmatch(parts[2])) and all(_PART.fullmatch(p) for p in parts[3:]))


# ── Host: what travels ───────────────────────────────────────────────────────

def _ambiguous(host: "dict[str, Optional[str]] | list[str]") -> set[str]:
    """The tool-name forms (core/mcp_declarations ``normalize``) more than one of the Host's
    MCP names map to (``a.b`` and ``a_b``): the Host and the Hive could each take another
    of them for it, so nothing is synced for such a form."""
    from core.mcp_declarations import normalize
    seen: dict[str, int] = {}
    for n in host:
        seen[normalize(n)] = seen.get(normalize(n), 0) + 1
    return {k for k, c in seen.items() if c > 1}


def _host_answers(host: dict[str, Optional[str]]) -> list[str]:
    """The remembered answers whose server the Host has now under that name, with the
    fingerprint the answer was given for (none for a tool-name form two names share)."""
    from core import mcp_declarations as md
    raw = md._read_json(md.answers_path())
    tools = raw.get("tools") if isinstance(raw, dict) else None
    shared = _ambiguous(host)
    by_norm = {md.normalize(n): fp for n, fp in host.items() if fp}
    out = []
    for tool, entry in (tools or {}).items() if isinstance(tools, dict) else ():
        parts = md.split_tool_name(tool) if isinstance(tool, str) else None
        if parts is None or not isinstance(entry, dict) or entry.get("answer") != "approve":
            continue
        if parts[0] in shared:
            continue
        if entry.get("fp") and by_norm.get(parts[0]) == entry.get("fp"):
            out.append(tool)
    return sorted(out)


def _host_overrides(host: "dict[str, Optional[str]] | None" = None) -> dict[str, str]:
    """The person's tool overrides, but none for a tool-name form two Host names share."""
    from core import tool_risk
    from core.mcp_declarations import split_tool_name
    try:
        raw = json.loads(tool_risk.overrides_path().read_text(encoding="utf-8"))
    except (OSError, ValueError, UnicodeDecodeError):
        return {}
    shared = _ambiguous(host or {})
    return {str(k): str(v) for k, v in raw.items()
            if not ((parts := split_tool_name(str(k))) and parts[0] in shared)} \
        if isinstance(raw, dict) else {}


def _host_ship() -> dict:
    """The person's grants as stored, each entry without its Host checkout path, keyed by
    its checkout's origin (``ship_ledger.repo_key``), the key a Hive reads."""
    from core import ship_ledger, ship_policy
    data = ship_policy._read()
    repos: dict = {}
    for key, entry in ((data or {}).get("repos") or {}).items():
        if not isinstance(key, str) or not isinstance(entry, dict):
            continue
        # an entry kept under the key its checkout had before its origin was read (a path
        # key, ship_ledger.earlier_key) goes under the key the Hive reads: its origin's.
        # Every other entry keeps its key: the grant was given for that origin, and a
        # checkout whose origin changed since does not carry it over to the new one
        new = key
        checkout = entry.get("repo")
        if key.startswith("local-") and isinstance(checkout, str) and checkout:
            try:
                cur = ship_ledger.repo_key(checkout)
                if ship_ledger.earlier_key(checkout, cur) == key:
                    new = cur
            except (ship_ledger.LedgerError, OSError):
                new = key
        if new in repos and new != key:
            continue                      # the entry under the current key wins
        repos[new] = {k: v for k, v in entry.items() if k != "repo"}
    return {"version": ship_policy.SCHEMA_VERSION, "repos": repos}


def _skill_files(base: Path, kind: str, out: dict[str, tuple[bytes, int]], left_home: list[str]) -> None:
    """Every travelling file of each skill directory in *base* (a skill directory may be
    a link; inside it, a link is followed only to a regular file within the skill). A
    skill that does not fit what is left of ``MAX_SKILL_BYTES`` / ``MAX_SKILL_MEMBERS``
    stays home whole and is named in *left_home*: one large skill never stops the
    person's settings or the other skills from travelling."""
    if not base.is_dir():
        return
    for top in sorted(base.iterdir()):
        if not _SKILL.fullmatch(top.name) or not top.is_dir():
            continue
        root = os.path.realpath(str(top))
        if not os.path.isfile(os.path.join(root, "SKILL.md")):
            continue
        used = sum(len(b) for r, (b, _m) in out.items() if r.startswith("skills/"))
        count = sum(1 for r in out if r.startswith("skills/"))
        one = _one_skill(root, f"skills/{kind}/{top.name}/", MAX_SKILL_BYTES - used,
                         MAX_SKILL_MEMBERS - count)
        if one is None:
            left_home.append(f"{kind}/{top.name}")
        else:
            out.update(one)


def _one_skill(root: str, prefix: str, bytes_left: int, members_left: int
               ) -> Optional[dict[str, tuple[bytes, int]]]:
    """The files of the skill at *root* under *prefix*, or None when they exceed what is
    left (read as they are walked, so a large skill is never read whole)."""
    files: dict[str, tuple[bytes, int]] = {}
    size = 0
    for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
        rel_dir = os.path.relpath(dirpath, root).replace(os.sep, "/")
        rel_dir = "" if rel_dir == "." else rel_dir
        dirnames[:] = sorted(d for d in dirnames if not d.startswith(".") and d not in _SKIP_PARTS
                             and not os.path.islink(os.path.join(dirpath, d)))
        for f in sorted(filenames):
            if f.startswith(".") or f.endswith((".pyc", ".pyo")):
                continue
            full = os.path.realpath(os.path.join(dirpath, f))
            if not full.startswith(root + os.sep) or not os.path.isfile(full):
                continue
            rel = prefix + (f"{rel_dir}/{f}" if rel_dir else f)
            if not _member_ok(rel):
                continue
            st = os.stat(full)
            size += st.st_size
            if size > bytes_left or len(files) + 1 > members_left:
                return None
            files[rel] = (Path(full).read_bytes(), 0o755 if st.st_mode & 0o111 else 0o644)
    return files


def _pins_path() -> Path:
    return _data_dir() / PINS


def _host_pins() -> dict[str, dict[str, str]]:
    """``{hive id: {name: entry_digest}}`` (``PINS``, the Host's store)."""
    try:
        raw = json.loads(_pins_path().read_text(encoding="utf-8"))
    except (OSError, ValueError, UnicodeDecodeError):
        return {}
    return {h: {n: d for n, d in v.items() if isinstance(n, str) and isinstance(d, str)}
            for h, v in raw.items() if isinstance(h, str) and isinstance(v, dict)} \
        if isinstance(raw, dict) else {}


def _write_host_pins(pins: dict[str, dict[str, str]]) -> None:
    from core.run_lock import atomic_write_json
    atomic_write_json(_pins_path(), pins)


#: a pin that records the machine had no usable entry of the name when it was taken
ABSENT = "absent"
#: the prefix of a pin taken after the name's first sync (``pins_for``), before its hash
LATE = "late:"
_PINS_LOCK = threading.Lock()


def pins_for(hive: str, names: "list[str]", reported: Any,
             add: bool = True) -> tuple[dict[str, str], dict[str, str]]:
    """The Host's pins for Hive *hive* and the Host's MCP *names*: (first pins, late pins),
    each ``{name: hash}`` (the names with an entry). A name's pin is taken when the name
    first appears in the Host's list for that Hive (the person enabled it on the Host, or
    this is the first sync to it), from the hash the Hive *reported* for it
    (``machine_entries``, each checked for its shape), or ``ABSENT`` when the machine had
    no usable entry: a first pin. A name pinned ``ABSENT`` that the Hive now reports with a
    usable entry is pinned at this sync from that hash: a late pin, which the Hive aligns
    but credits with none of the person's synced answers or overrides (module doc). Every
    pin taken with a hash is then kept: an entry changed on the machine later is never
    pinned again. Names the Host no longer has are dropped (enabling one again is the
    person's act). The store is the Host's; only ``drop_pins`` (the Host withdrawing the
    person's settings) resets a Hive's pins. *add* False (the Hive's report was not read,
    or is not complete): no name is pinned now, the pins already taken are returned as
    they are."""
    from core.mcp_alignment import NAME_RE
    got = {n: d for n, d in (reported or {}).items()
           if isinstance(n, str) and NAME_RE.fullmatch(n) and isinstance(d, str) and _HEX64.fullmatch(d)} \
        if isinstance(reported, dict) else {}
    with _PINS_LOCK:
        store = _host_pins()
        old = store.get(hive, {})
        new: dict[str, str] = {}
        for n in names:
            if n in old:
                late = add and old[n] == ABSENT and n in got
                new[n] = LATE + got[n] if late else old[n]
            elif add:
                new[n] = got.get(n, ABSENT)
        if add and new != old:
            store[hive] = new
            _write_host_pins(store)
    first = {n: d for n, d in new.items() if _HEX64.fullmatch(d)}
    late = {n: d[len(LATE):] for n, d in new.items()
            if d.startswith(LATE) and _HEX64.fullmatch(d[len(LATE):])}
    return first, late


#: the SSH machines whose withdraw was done and that were sent nothing since
#: (``{"withdrawn": [hive key]}``), in the Host's data dir (``may_hold``)
WITHDRAWN = "host-sync-withdrawn.json"


def _withdrawn() -> "set[str]":
    """The keys ``WITHDRAWN`` names; empty when the file is missing or cannot be read (so
    every machine then counts as one that may hold the person's settings)."""
    try:
        raw = json.loads((_data_dir() / WITHDRAWN).read_text(encoding="utf-8"))
    except (OSError, ValueError, UnicodeDecodeError):
        return set()
    got = raw.get("withdrawn") if isinstance(raw, dict) else None
    return {h for h in got if isinstance(h, str) and h} if isinstance(got, list) else set()


def _mark_withdrawn(hive: str, done: bool) -> None:
    from core.run_lock import atomic_write_json
    with _PINS_LOCK:
        now = _withdrawn()
        new = (now | {hive}) if done else (now - {hive})
        if new != now or not (_data_dir() / WITHDRAWN).is_file():
            atomic_write_json(_data_dir() / WITHDRAWN, {"withdrawn": sorted(new)})


def note_sent(hive: str) -> None:
    """Record that Hive *hive* may hold the person's settings again (a package is being
    installed there, or it reported it already had this one): it is no longer one whose
    withdraw was done (``WITHDRAWN``). Called before the package is sent and again once the
    request ended, whatever its outcome (it may have been installed even when the answer
    never came), so a withdraw that ended while the package was on its way does not leave
    the machine counted as holding nothing."""
    if hive:
        _mark_withdrawn(hive, False)


def may_hold(inst: Any) -> bool:
    """Whether the SSH machine Hive *inst* may hold the person's settings, so a dispatch to
    it while it does not reach the private network must have them withdrawn first. Fails
    closed: only a machine whose withdraw was done (``WITHDRAWN``, written by
    ``_withdraw_from`` once the machine answered) and that is not pending again, and was
    sent nothing since (``note_sent``), holds nothing. A machine no record names (synced
    by an older Host, or the record cannot be read) may hold them. A record with no key:
    False (nothing is ever sent to one, ``sync``)."""
    hive = _hive_key(inst)
    return bool(hive) and (hive in _pending() or hive not in _withdrawn())


def drop_pins(hive: str) -> None:
    """Forget the Host's pins for Hive *hive* (its settings were withdrawn): the next
    package to it pins its machine's entries anew."""
    with _PINS_LOCK:
        store = _host_pins()
        if store.pop(hive, None) is not None:
            _write_host_pins(store)


def collect(workspace: Path, pins: Optional[dict[str, str]] = None,
            late: Optional[dict[str, str]] = None) -> dict[str, tuple[bytes, int]]:
    """``{path: (bytes, mode)}`` of the sync unit (module doc), on the Host; *pins* and
    *late*: the Host's first and late pins for the Hive it goes to (``pins_for``)."""
    from core import mcp_alignment
    from core.skill_manager import SkillManager
    host = mcp_alignment.host_servers(workspace)
    settings = {"version": SCHEMA_VERSION, "mcp": host, "mcp_answers": _host_answers(host),
                "tool_risk_overrides": _host_overrides(host), "ship": _host_ship(),
                "mcp_pins": dict(pins or {}), "mcp_late_pins": dict(late or {})}
    sm = SkillManager()
    skills: dict[str, tuple[bytes, int]] = {}
    left_home: list[str] = []
    _skill_files(Path(sm.user_skills_path), "user", skills, left_home)
    _skill_files(Path(sm.plugin_skills_path), "plugin", skills, left_home)
    settings["skills_left_home"] = sorted(left_home)
    body = json.dumps(settings, indent=1, sort_keys=True).encode("utf-8")
    if len(body) > MAX_SETTINGS_BYTES:
        raise HostSyncError("the person's settings are larger than a Hive accepts", 413)
    return {SETTINGS: (body, 0o644), **skills}


# ── Hive: unpack, install, read ──────────────────────────────────────────────

def unpack(data: bytes, want: str) -> dict[str, tuple[bytes, int]]:
    """The files of a package after every check (size, regular files only, the member
    shapes ``_member_ok`` accepts, a settings file that is a version-1 object, the digest
    *want*). Raises HostSyncError."""
    from core import toolkit_sync
    if not _HEX64.fullmatch(want or ""):
        raise HostSyncError("the package names no digest")
    if len(data) > MAX_PACKAGE_BYTES:
        raise HostSyncError("the package is larger than 20 MB", 413)
    try:
        d = zlib.decompressobj(16 + zlib.MAX_WBITS)
        raw = d.decompress(data, MAX_UNPACKED_BYTES + MAX_MEMBERS * 1536)
        if d.unconsumed_tail or not d.eof:
            raise HostSyncError("the package unpacks to more than a Hive accepts", 413)
    except zlib.error:
        raise HostSyncError("the package is not a tar.gz") from None
    files: dict[str, tuple[bytes, int]] = {}
    try:
        with tarfile.open(fileobj=io.BytesIO(raw), mode="r:") as tar:
            for i, m in enumerate(tar):
                if i >= MAX_MEMBERS:
                    raise HostSyncError("the package has too many files", 413)
                rel = m.name
                if not m.isreg() or not _member_ok(rel) or rel in files:
                    raise HostSyncError(f"the package has a member that is not accepted: {rel[:120]!r}")
                f = tar.extractfile(m)
                body = f.read() if f is not None else b""
                if len(body) != m.size:
                    raise HostSyncError(f"the package member {rel!r} is malformed")
                files[rel] = (body, 0o755 if m.mode & 0o111 and rel != SETTINGS else 0o644)
    except (tarfile.TarError, EOFError, OSError, zlib.error):
        raise HostSyncError("the package is not a tar.gz") from None
    if SETTINGS not in files or _parse_settings(files[SETTINGS][0]) is None:
        raise HostSyncError("the package has no settings the Hive can read")
    if toolkit_sync.digest(files) != want:
        raise HostSyncError("the package does not match its digest")
    return files


def _parse_settings(body: bytes) -> Optional[dict]:
    """The settings as the readers take them, every part checked for its shape (a part
    that is not its shape reads as empty); None when it is not a version-1 object."""
    if len(body) > MAX_SETTINGS_BYTES:
        return None
    try:
        doc = json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        return None
    if not isinstance(doc, dict) or doc.get("version") != SCHEMA_VERSION:
        return None
    from core.mcp_alignment import MAX_NAMES, NAME_RE
    mcp = doc.get("mcp") if isinstance(doc.get("mcp"), dict) else {}
    answers = doc.get("mcp_answers") if isinstance(doc.get("mcp_answers"), list) else []
    over = doc.get("tool_risk_overrides") if isinstance(doc.get("tool_risk_overrides"), dict) else {}
    ship = doc.get("ship") if isinstance(doc.get("ship"), dict) else {}
    repos = ship.get("repos") if isinstance(ship.get("repos"), dict) else {}
    def hashes(field: str) -> dict[str, str]:
        got = doc.get(field) if isinstance(doc.get(field), dict) else {}
        return {k: v for k, v in got.items()
                if isinstance(k, str) and NAME_RE.fullmatch(k) and isinstance(v, str) and _HEX64.fullmatch(v)}
    pins = hashes("mcp_pins")
    return {"mcp_pins": pins,
            # a name with a first pin is never also a late one
            "mcp_late_pins": {k: v for k, v in hashes("mcp_late_pins").items() if k not in pins},
            "mcp": {k: v for k, v in list(mcp.items())[:MAX_NAMES]
                    if isinstance(k, str) and NAME_RE.fullmatch(k) and (v is None or isinstance(v, str))},
            "mcp_answers": sorted({a for a in answers if isinstance(a, str) and a.startswith("mcp__")}),
            "tool_risk_overrides": {k: v for k, v in over.items() if isinstance(k, str) and isinstance(v, str)},
            "ship": {"version": ship.get("version"),
                     "repos": {k: {f: x for f, x in v.items() if f != "repo"}
                               for k, v in repos.items() if isinstance(k, str) and isinstance(v, dict)}}}


def _data_dir() -> Path:
    from config import get_app_data_dir
    return Path(get_app_data_dir())


def _target() -> Path:
    return _data_dir() / ROOT


def _store() -> Path:
    return _data_dir() / VERSIONS


def _ours(target: Path) -> Optional[Path]:
    """The version dir *target* points to when it is SwarmAI's (a link into the versions
    store, where only ``install`` writes); else None."""
    if not target.is_symlink():
        return None
    real = Path(os.path.realpath(str(target)))
    store = Path(os.path.realpath(str(_store())))
    return real if real.parent == store else None


#: the Hive's reasons for not taking the package, the only text of its answer the Host shows
REASONS = ("only an SSH machine Hive takes the person's settings",
           "this Hive has a host-sync directory SwarmAI did not install; it is not overwritten")


def _refusal() -> Optional[str]:
    from core import hive_ssh_mode
    if not hive_ssh_mode.active():
        return REASONS[0]
    t = _target()
    if os.path.lexists(t) and _ours(t) is None:
        return REASONS[1]
    return None


def _installed() -> Optional[Path]:
    """The installed version's directory on an SSH machine Hive, else None."""
    from core import hive_ssh_mode
    if not hive_ssh_mode.active():
        return None
    return _ours(_target())


_CACHE: dict[str, tuple[tuple, Optional[dict]]] = {}
#: what this daemon installed: version dir (realpath) -> {file: sha256}. In the daemon's
#: memory only, never on disk, so nothing a task on the Hive writes can vouch for a copy:
#: every reader takes the installed files only while their bytes are these, and after a
#: restart nothing until the Host's next install (it always comes before a task does)
_VERIFIED: dict[str, dict[str, str]] = {}
#: and the package digest of that version
_VERIFIED_DIGEST: dict[str, str] = {}


def _sha(body: bytes) -> str:
    return hashlib.sha256(body).hexdigest()


def settings() -> Optional[dict]:
    """The installed settings (``_parse_settings``) on an SSH machine Hive that received
    them, while their bytes are the ones this daemon installed (``_VERIFIED``); None
    anywhere else (the Host, any other Hive, nothing installed, a copy changed on the Hive
    or not installed by this run of the daemon)."""
    real = _installed()
    if real is None:
        return None
    want = _VERIFIED.get(str(real), {}).get(SETTINGS)
    if want is None:
        return None
    path = real / SETTINGS
    try:
        st = os.stat(path)
    except OSError:
        return None
    key = (want, st.st_mtime_ns, st.st_size, st.st_ino)
    hit = _CACHE.get(str(path))
    if hit is not None and hit[0] == key:
        return hit[1]
    try:
        body = path.read_bytes()
    except OSError:
        return None
    value = _parse_settings(body) if _sha(body) == want else None
    if value is None:
        logger.warning("host_sync: the installed settings are not the ones installed; none are read")
    _CACHE[str(path)] = (key, value)
    return value


def active() -> bool:
    """This daemon is an SSH machine Hive that received the person's settings (D1's Hive
    side; the Host sends them only to a Hive that reaches the private network)."""
    return settings() is not None


def skills_dir(kind: str) -> Optional[Path]:
    """The installed ``skills/<kind>`` (``user`` or ``plugin``), through the link (so a
    later install is read by the next scan); None when nothing is installed or the
    installed copy is not the one this daemon installed (``_intact``)."""
    real = _installed()
    if kind not in SKILL_KINDS or real is None or not _intact(real):
        return None
    return _target() / "skills" / kind


def mcp_names() -> list[str]:
    s = settings()
    return list((s or {}).get("mcp") or {})


def pinned() -> dict[str, Optional[str]]:
    """``{name: entry_digest}`` the Host pinned for this machine and sent in the settings,
    first and late pins (``mcp_pins``, ``mcp_late_pins``): what the alignment writes; {}
    when nothing is installed (then no name is taken)."""
    s = settings() or {}
    return {**(s.get("mcp_late_pins") or {}), **(s.get("mcp_pins") or {})}


def credited() -> dict[str, Optional[str]]:
    """The first pins only (``mcp_pins``): the entries the person's synced remembered
    answers and overrides count for (core/mcp_declarations, core/tool_risk). A late pin is
    aligned but credited with nothing (module doc)."""
    s = settings()
    return dict((s or {}).get("mcp_pins") or {})


#: the most machine entries a report carries; a config with more is not reported
MAX_REPORTED = 1000


def machine_entries() -> Optional[dict[str, Optional[str]]]:
    """``{name: entry_digest of the machine's usable entry, or None}`` for every server of
    the machine's own Claude Code config (core/mcp_alignment ``snapshot``): hashes only,
    what the Host pins from (``sync``). None when the config cannot be read whole now (a
    file being rewritten, too many servers): the Host pins nothing from such a report. {}
    on any daemon that is not an SSH machine Hive."""
    from core import hive_ssh_mode, mcp_alignment
    if not hive_ssh_mode.active():
        return {}
    servers = mcp_alignment.machine_servers(strict=True)
    if servers is None or len(servers) > MAX_REPORTED:
        return None
    return mcp_alignment.snapshot([n for n in servers if isinstance(n, str)])


#: why a machine's report carries no hashes (``state``'s ``mcp_config``), the only text of
#: it the Host shows
CONFIG_NOTES = ("the machine has no ~/.claude.json", "the machine's ~/.claude.json cannot be read now",
                "the machine's ~/.claude.json has more servers than a report carries")


def _config_note() -> Optional[str]:
    from core import mcp_alignment
    path = mcp_alignment.user_config_path()
    if not path.exists():
        return CONFIG_NOTES[0]
    servers = mcp_alignment.machine_servers(strict=True)
    if servers is None:
        return CONFIG_NOTES[1]
    return CONFIG_NOTES[2] if len(servers) > MAX_REPORTED else None


def mcp_answers() -> frozenset[str]:
    s = settings()
    return frozenset((s or {}).get("mcp_answers") or ())


def overrides() -> dict[str, str]:
    s = settings()
    return dict((s or {}).get("tool_risk_overrides") or {})


def ship_doc() -> Optional[dict]:
    """The person's grants as synced (core/ship_policy's file shape, without checkout
    paths), or None when this daemon received none."""
    s = settings()
    return (s or {}).get("ship")


def _mcp_status(workspace: Optional[Path]) -> dict:
    from core import mcp_alignment
    names = mcp_names()
    out = mcp_alignment.status(names, pinned=pinned()) if names else {"found": [], "missing": [], "unusable": {}}
    why = mcp_alignment.layer_error(workspace) if workspace is not None else None
    if why:
        out["error"] = why
    return out


def state(workspace: Optional[Path] = None) -> dict[str, Any]:
    """``{"accepts", "reason", "digest", "installed_at", "mcp", "mcp_entries"}``: whether
    this daemon takes the package, the one installed, what the alignment of its MCP names
    finds now (with ``error`` when *workspace*'s MCP list cannot be written), and the hash
    of each MCP entry of the machine's own config (``machine_entries``), which the Host
    pins."""
    why = _refusal()
    real = _installed()
    rec: dict[str, Any] = {}
    if real is not None:
        try:
            rec = json.loads((real / MARKER).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            rec = {}
    # the digest this daemon installed (its memory), never the record's: a record changed
    # here cannot make the Host take an old copy for a new package
    d = _VERIFIED_DIGEST.get(str(real)) if real is not None else None
    if real is not None and isinstance(d, str) and not _intact(real):
        d = None                       # changed here, or installed before a restart: resent
    return {"accepts": why is None, "reason": why,
            "digest": d if isinstance(d, str) and _HEX64.fullmatch(d) else None,
            "installed_at": rec.get("installed_at") if isinstance(rec, dict) else None,
            "mcp": _mcp_status(workspace) if real is not None else None,
            "mcp_entries": machine_entries() if why is None else {},
            "mcp_config": _config_note() if why is None else None}


_INTACT: dict[str, tuple[tuple, bool]] = {}


#: how near the check a file's change time may be for ``_intact`` to cache what it read: a
#: file system keeps times at a coarse tick (a few ms, up to 2 s), so a rewrite in the same
#: tick as the check leaves every time as it was; a file changed this near it is read again
#: (a change time ahead of the clock is no such risk: a later rewrite sets an earlier one)
_RACY_NS = 2_000_000_000


def _intact(real: Path) -> bool:
    """Every file this daemon installed in version *real* (``_VERIFIED``) still has its
    bytes, and no other file is there: else the copy reads as not installed, so the Host's
    next sync sends it again (as a Brain's changed copy is restored). Cached on the files'
    sizes, times (the change time too, which no user can set) and inodes, only once every
    change time is more than ``_RACY_NS`` before the check (a later rewrite then moves
    one) or after it (a clock set back)."""
    want = _VERIFIED.get(str(real))
    if not want:
        return False
    try:
        now = time.time_ns()
        paths = sorted(p for p in real.rglob("*") if p.is_file() or p.is_symlink())
        # ctime too: a same-size rewrite in place with its old mtime put back still moves it
        sig = tuple((str(p), (st := p.lstat()).st_size, st.st_mtime_ns, st.st_ctime_ns, st.st_ino)
                    for p in paths)
        hit = _INTACT.get(str(real))
        if hit is not None and hit[0] == sig:
            return hit[1]
        have = {str(p.relative_to(real)).replace(os.sep, "/") for p in paths} - {MARKER}
        ok = have == set(want) and all(not (real / rel).is_symlink() and _sha((real / rel).read_bytes()) == h
                                       for rel, h in want.items())
    except OSError:
        return False
    if not any(now - _RACY_NS <= s[3] <= now + _RACY_NS for s in sig):
        _INTACT[str(real)] = (sig, ok)
    else:
        _INTACT.pop(str(real), None)
    return ok


def realign(workspace: Path) -> Optional[dict]:
    """Align the installed MCP names into *workspace*'s MCP list again (the machine's own
    config may have changed since the install); None when nothing is installed here."""
    if not active():
        return None
    from core import mcp_alignment
    try:
        return mcp_alignment.align(workspace, mcp_names(), pinned=pinned())
    except OSError as exc:
        logger.warning("host_sync: the MCP list could not be written (%s)", type(exc).__name__)
        return {"error": mcp_alignment.ERRORS[1]}


def install(files: dict[str, tuple[bytes, int]], want: str, workspace: Path) -> dict[str, Any]:
    """Install the unpacked *files* of digest *want* (module doc), then align the MCP
    names into *workspace*'s list; the record with ``mcp``. The route re-projects the
    skills after it (routers/hive_brains). Raises HostSyncError (409 when this daemon does
    not take it)."""
    from core.toolkit_sync import _write_new
    from utils.file_lock import flock_exclusive_nb, flock_unlock
    why = _refusal()
    if why:
        raise HostSyncError(why, 409)
    store = _store()
    store.mkdir(parents=True, exist_ok=True)
    with open(store / ".lock", "a+", encoding="utf-8") as handle:
        try:
            flock_exclusive_nb(handle)
        except OSError:
            raise HostSyncError("another install of the person's settings is running; sync "
                                "again in a moment", 423) from None
        try:
            why = _refusal()
            if why:
                raise HostSyncError(why, 409)
            target = _target()
            before = _ours(target)
            now = state()
            if now["digest"] == want:
                out = {"digest": want, "installed_at": now["installed_at"], "files": len(files),
                       "unchanged": True}
                new = None
            else:
                new = store / f"{want[:16]}-{time.time_ns()}"
                new.mkdir(mode=0o755)
                try:
                    _write_new(new, files)
                    at = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
                    record = {"digest": want, "installed_at": at,
                              "files": {rel: hashlib.sha256(b).hexdigest() for rel, (b, _m) in sorted(files.items())}}
                    _write_new(new, {MARKER: (json.dumps(record, indent=1).encode("utf-8"), 0o644)})
                    # known to this daemon before the link names it: no reader sees the new
                    # version unverified (the one before stays known until the swap is done)
                    real_new = os.path.realpath(str(new))
                    _VERIFIED[real_new] = {rel: _sha(b) for rel, (b, _m) in files.items()}
                    _VERIFIED_DIGEST[real_new] = want
                    link = target.parent / f".{target.name}.{os.getpid()}.{time.time_ns()}.tmp"
                    os.symlink(str(new), str(link))
                    try:
                        os.replace(str(link), str(target))
                    finally:
                        if os.path.lexists(link):
                            os.unlink(link)
                except BaseException:
                    _VERIFIED.pop(os.path.realpath(str(new)), None)
                    _VERIFIED_DIGEST.pop(os.path.realpath(str(new)), None)
                    shutil.rmtree(new, ignore_errors=True)
                    raise
                for old in store.iterdir():
                    if old.is_dir() and not old.is_symlink() and old != new and (before is None or old != before):
                        shutil.rmtree(old, ignore_errors=True)
                logger.info("host sync: installed %s (%d files)", want[:12], len(files))
                out = {"digest": want, "installed_at": at, "files": len(files)}
            if new is not None:              # only the installed version stays known
                keep = os.path.realpath(str(new))
                for d in (_VERIFIED, _VERIFIED_DIGEST):
                    for k in [k for k in d if k != keep]:
                        d.pop(k, None)
        finally:
            flock_unlock(handle)
    out["mcp"] = realign(workspace)
    out["mcp_config"] = _config_note()
    return out


def withdraw(workspace: Path) -> dict[str, Any]:
    """Remove the installed package (the link; its versions are swept) and the MCP entries
    its alignment wrote, on an SSH machine Hive: the Host no longer sends this machine the
    person's settings (its settings stopped saying it reaches the private network). Then
    nothing here is granted, answered or overridden from the Host. ``{"withdrawn": bool}``."""
    from core import hive_ssh_mode, mcp_alignment
    if not hive_ssh_mode.active():
        raise HostSyncError(REASONS[0], 409)
    # it is the person's second computer no more: its sessions stop reading their memory
    # (core/workspace_mirror); the files themselves are the person's to delete
    from core.app_role import COPY_MARK
    (Path(workspace) / COPY_MARK).unlink(missing_ok=True)
    target = _target()
    gone = False
    if _ours(target) is not None:
        os.unlink(target)
        gone = True
        shutil.rmtree(_store(), ignore_errors=True)
    _VERIFIED.clear()
    _VERIFIED_DIGEST.clear()
    try:
        mcp_alignment.align(workspace, [])
    except OSError as exc:
        logger.warning("host_sync: the aligned MCP entries could not be removed (%s)", type(exc).__name__)
    if gone:
        logger.info("host sync: withdrawn by the Host")
    return {"withdrawn": gone}


# ── Host: push ───────────────────────────────────────────────────────────────

def _ssh_record(inst: Any) -> bool:
    """*inst* is this Host's record of an SSH machine Hive (not an elastic round)."""
    from core.carriers.base import RunHandle
    from core.carriers.ssh import SSH
    return (isinstance(inst, dict) and inst.get("carrier") == SSH
            and not isinstance(inst.get("_handle"), RunHandle))


def _hive_key(inst: Any) -> str:
    """The key a Hive's pins and pending withdraw are kept under: its id, else its name;
    '' for a record with neither (nothing is kept or sent for it)."""
    return str(inst.get("id") or inst.get("name") or "") if isinstance(inst, dict) else ""


#: the SSH machines whose withdraw has not reached them yet (``{"pending": [hive key]}``),
#: in the Host's data dir, retried by every probe round (core/carriers/ssh) and dispatch
WITHDRAWS = "host-sync-withdraw.json"


def _pending() -> list[str]:
    try:
        raw = json.loads((_data_dir() / WITHDRAWS).read_text(encoding="utf-8"))
    except (OSError, ValueError, UnicodeDecodeError):
        return []
    got = raw.get("pending") if isinstance(raw, dict) else None
    return sorted({h for h in got if isinstance(h, str) and h}) if isinstance(got, list) else []


def _mark_withdraw(hive: str, pending: bool) -> None:
    from core.run_lock import atomic_write_json
    with _PINS_LOCK:
        now = set(_pending())
        new = (now | {hive}) if pending else (now - {hive})
        if new != now:
            atomic_write_json(_data_dir() / WITHDRAWS, {"pending": sorted(new)})


async def _withdraw_from(inst: dict[str, Any]) -> bool:
    """Ask an SSH machine Hive that no longer receives the person's settings to drop the
    copy it holds (``withdraw``). Only once it answered (200; 404 from a Hive too old to
    hold any, 409 from one that takes none) are the Host's pins for it dropped
    (``drop_pins``); it is marked pending (``WITHDRAWS``) before it is asked, and stays so
    until then, asked again by the next probe round (``retry_withdraws``) or dispatch to
    it. True when it was done. Never raises."""
    import asyncio
    from core.carriers import registry
    hive = _hive_key(inst)
    if not hive:
        return False
    from core import workspace_mirror
    await workspace_mirror.stop(inst)
    try:
        # pending before it is asked: a request cancelled midway (a dispatch's time
        # budget) is still asked again
        await asyncio.to_thread(_mark_withdraw, hive, True)
    except OSError as exc:
        logger.warning("host sync: a pending withdraw could not be recorded (%s)", type(exc).__name__)
    try:
        async with registry.client_for(inst, SYNC_TIMEOUT_S) as client:
            r = await client.delete("/api/hive/host-sync")
        done = r.status_code in (200, 404, 409)
        if not done:
            logger.warning("host sync: Hive %s did not withdraw the settings (HTTP %s); asked "
                           "again later", inst.get("name"), r.status_code)
    except Exception as exc:  # noqa: BLE001 — pending: asked again at the next probe round or dispatch
        logger.info("host sync: Hive %s not reached to withdraw the settings (%s); asked "
                    "again later", inst.get("name"), type(exc).__name__)
        done = False
    try:
        if done:
            await asyncio.to_thread(drop_pins, hive)
            await asyncio.to_thread(_mark_withdraw, hive, False)
            await asyncio.to_thread(_mark_withdrawn, hive, True)
    except OSError as exc:
        logger.warning("host sync: the withdraw of Hive %s could not be recorded (%s)",
                       inst.get("name"), type(exc).__name__)
    return done


async def _record_of(row: dict[str, Any]) -> Optional[dict[str, Any]]:
    """The record a request to the SSH machine of the stored *row* goes through, as a
    dispatch builds it (its tunnel up: core/carriers/ssh ``SshLocation.hive``); None for a
    machine not running or not reached (a stored row has no address of its own)."""
    from core.carriers import ssh
    if not _hive_key(row) or row.get("status") != "running" or not row.get("id"):
        return None
    try:
        return await ssh.SshLocation(str(row["id"]), str(row.get("name") or row["id"])).hive()
    except Exception as exc:  # noqa: BLE001 — not reached now: reached again at the next push, probe round or dispatch
        logger.info("host sync: SSH machine %s not reached (%s)", row.get("name"), type(exc).__name__)
        return None


async def push_all() -> dict[str, str]:
    """Bring every SSH machine Hive of this Host in line with the person's settings now
    (``sync``: pushed to each that reaches the private network, withdrawn from each that
    does not), after the person changed one of them (a ship grant, a delivery, a CI reader,
    a remembered answer, the private-network setting). Each machine is reached as a
    dispatch reaches it (``_record_of``); a machine that should drop its copy and is not
    reached is marked pending. ``{hive name: status}``; never raises."""
    from core.brain_sync_host import receives_internal
    from core.carriers import ssh
    try:
        rows = await ssh._rows()
    except Exception as exc:  # noqa: BLE001 — no Hive table yet: nothing to push to
        logger.debug("host sync: no SSH machines read (%s)", type(exc).__name__)
        return {}
    out: dict[str, str] = {}
    for row in rows:
        hive = _hive_key(row)
        if not hive:
            continue
        rec = await _record_of(row)
        if rec is None:
            if not receives_internal(row):
                await _mark_withdraw_async(hive)
                out[str(row.get("name") or hive)] = "withdraw pending"
            else:
                out[str(row.get("name") or hive)] = "not reached"
            continue
        got = await sync(rec)
        out[str(row.get("name") or hive)] = str(got.get("status"))
    return out


async def _mark_withdraw_async(hive: str) -> None:
    import asyncio
    try:
        await asyncio.to_thread(_mark_withdraw, hive, True)
    except OSError as exc:
        logger.warning("host sync: a pending withdraw could not be recorded (%s)", type(exc).__name__)


async def retry_withdraws() -> list[str]:
    """Ask again each SSH machine whose withdraw has not reached it (``WITHDRAWS``): done
    for one reached now, dropped from the list for one that reaches the private network
    again (its next sync sends anew) or is gone. The hive keys still pending; never raises.
    Started by every probe round in the background (``retry_withdraws_soon``)."""
    from core.brain_sync_host import receives_internal
    from core.carriers import ssh
    pending = _pending()
    if not pending:
        return []
    try:
        rows = {_hive_key(r): r for r in await ssh._rows()}
    except Exception as exc:  # noqa: BLE001 — next round
        logger.debug("host sync: no SSH machines read (%s)", type(exc).__name__)
        return pending
    for hive in pending:
        row = rows.get(hive)
        if row is None or receives_internal(row):
            await _clear_withdraw(hive)
            continue
        rec = await _record_of(row)
        if rec is not None:
            await _withdraw_from(rec)
    return _pending()


async def _clear_withdraw(hive: str) -> None:
    import asyncio
    try:
        await asyncio.to_thread(_mark_withdraw, hive, False)
    except OSError as exc:
        logger.warning("host sync: a pending withdraw could not be cleared (%s)", type(exc).__name__)


_RETRIES: set = set()


def retry_withdraws_soon() -> None:
    """``retry_withdraws`` in the background, one at a time (a machine behind a tunnel
    that is slow to answer never holds up the probe round that started it); a no-op with
    no running event loop or one already running."""
    import asyncio
    if _RETRIES:
        return
    try:
        task = asyncio.get_running_loop().create_task(retry_withdraws(), name="host-sync-withdraw")
    except RuntimeError:
        return
    _RETRIES.add(task)
    task.add_done_callback(_RETRIES.discard)


_PUSHES: set = set()


def push_all_soon() -> None:
    """``push_all`` in the background (the person's change is answered at once); a no-op
    with no running event loop."""
    import asyncio
    try:
        task = asyncio.get_running_loop().create_task(push_all(), name="host-sync-push")
    except RuntimeError:
        return
    _PUSHES.add(task)
    task.add_done_callback(_PUSHES.discard)


def _mcp_line(mcp: Any, config: Any = None, late: Any = ()) -> Optional[str]:
    """One line of what the Hive's alignment found, from the Hive's answer (names only,
    each checked for its shape), with why a name was not taken (changed on the machine,
    not pinned), which aligned names are late pins (*late*, the Host's own: their tools
    ask) and why the machine reported no hashes (*config*, one of ``CONFIG_NOTES``)."""
    from core.mcp_alignment import CHANGED, NAME_RE, NOT_PINNED
    note = config if config in CONFIG_NOTES else None
    if not isinstance(mcp, dict):
        return f"nothing pinned yet: {note}" if note else None

    def names(v: Any) -> list[str]:
        items = v.keys() if isinstance(v, dict) else (v if isinstance(v, list) else [])
        return sorted(n for n in items if isinstance(n, str) and NAME_RE.fullmatch(n))[:50]
    found = names(mcp.get("found", mcp.get("aligned")))
    kept = names(mcp.get("kept"))
    missing, unusable = names(mcp.get("missing")), names(mcp.get("unusable"))
    parts = [f"{len(found) + len(kept)} MCP server(s) aligned"]
    from core.mcp_alignment import ERRORS
    if mcp.get("error") in ERRORS:
        parts = [f"MCP servers not aligned: {mcp['error']}"]
    if missing:
        parts.append("not on the machine: " + ", ".join(missing))
    later = [n for n in found + kept if n in set(late or ())]
    if later:
        parts.append("aligned after their first sync, without your remembered answers or overrides "
                     "(turn the machine's private-network setting off and on to have them count): "
                     + ", ".join(sorted(later)))
    whys = mcp.get("unusable") if isinstance(mcp.get("unusable"), dict) else {}
    changed = [n for n in unusable if whys.get(n) == CHANGED]
    unpinned = [n for n in unusable if whys.get(n) == NOT_PINNED]
    other = [n for n in unusable if n not in changed and n not in unpinned]
    if changed:
        parts.append("changed on the machine since pinned: " + ", ".join(changed))
    if unpinned:
        parts.append("not on the machine at the last sync, aligned at the next sync that reads it there: "
                     + ", ".join(unpinned))
    if other:
        parts.append("not usable there: " + ", ".join(other))
    if note:
        parts.append(f"nothing pinned yet: {note}")
    return "; ".join(parts)


async def sync(inst: dict[str, Any]) -> dict[str, Any]:
    """Push the person's settings and skills to the Hive *inst* when it is an SSH machine
    that reaches the private network and its copy differs (module doc). Never raises:
    ``{"status": "synced" | "up to date" | "skipped", "reason"?, "digest"?, "mcp"?,
    "skills_left_home"?}`` (``mcp``: one line of what the Hive's MCP alignment found;
    ``skills_left_home``: the skills too large to travel). To an SSH machine that does not
    reach the private network it sends only the request to drop its copy (``withdraw``),
    and says whether it was done (``withdrawn``)."""
    import asyncio
    from core.brain_sync_host import receives_internal
    from core.project_registry import get_swarmws
    from core.toolkit_sync import digest, pack
    if not _hive_key(inst):
        return {"status": "skipped", "reason": "the Hive's record names no id"}
    if not receives_internal(inst):
        if _ssh_record(inst):
            # a dispatch places nothing on a machine that may still hold the person's
            # settings (core/swarm_out ``_sync_host``)
            return {"status": "skipped", "reason": "not an SSH machine that reaches the private network",
                    "withdrawn": await _withdraw_from(inst)}
        return {"status": "skipped", "reason": "not an SSH machine that reaches the private network"}
    from core import mcp_alignment
    from core.carriers import registry
    try:
        async with registry.client_for(inst, SYNC_TIMEOUT_S) as client:
            r = await client.get("/api/hive/host-sync")
            if r.status_code == 404:
                return {"status": "skipped", "reason": "this Hive's version cannot receive the person's settings"}
            have = r.json() if r.status_code == 200 else {}
            if not isinstance(have, dict):
                have = {}
            if have.get("accepts") is False:
                why = have.get("reason")
                return {"status": "skipped", "reason": why if why in REASONS else "the Hive does not take it"}
            ws = get_swarmws()
            # a name is pinned only from a report the Hive gave whole (``machine_entries``)
            report = have.get("mcp_entries") if r.status_code == 200 else None
            try:
                names = list(await asyncio.to_thread(mcp_alignment.host_servers, ws))
                pins, late = await asyncio.to_thread(pins_for, _hive_key(inst), names, report,
                                                     isinstance(report, dict))
                files = await asyncio.to_thread(collect, ws, pins, late)
            except Exception as exc:  # noqa: BLE001 — a setting that cannot be packed skips the sync
                logger.warning("host sync: the person's settings could not be packed (%s)", type(exc).__name__)
                return {"status": "skipped", "reason": f"the person's settings could not be packed ({type(exc).__name__})"}
            want = digest(files)
            left = json.loads(files[SETTINGS][0]).get("skills_left_home") or []
            data = await asyncio.to_thread(pack, files)
            if len(data) > MAX_PACKAGE_BYTES:
                return {"status": "skipped", "reason": "the person's settings and skills are larger than a Hive accepts"}
            if have.get("digest") == want:
                await asyncio.to_thread(note_sent, _hive_key(inst))
                return {"status": "up to date", "digest": want,
                        "mcp": _mcp_line(have.get("mcp"), have.get("mcp_config"), late),
                        **({"skills_left_home": left} if left else {})}
            # recorded before it is sent: a request that ends midway may still have installed it
            await asyncio.to_thread(note_sent, _hive_key(inst))
            try:
                r = await client.put("/api/hive/host-sync", content=data,
                                     headers={"X-Host-Sync-Digest": want, "Content-Type": "application/gzip"})
            finally:
                # and again once it ended, however: a withdraw answered meanwhile must not
                # leave a machine the package reached counted as holding nothing
                await asyncio.to_thread(note_sent, _hive_key(inst))
            body = r.json() if r.headers.get("content-type", "").startswith("application/json") else {}
    except Exception as exc:  # noqa: BLE001 — a failed push never stops the dispatch
        return {"status": "skipped", "reason": f"the Hive did not answer ({type(exc).__name__})"}
    if r.status_code != 200 or not isinstance(body, dict) or body.get("digest") != want:
        return {"status": "skipped", "reason": f"the Hive did not install it (HTTP {r.status_code})"}
    return {"status": "synced", "digest": want,
            "mcp": _mcp_line(body.get("mcp"), body.get("mcp_config", have.get("mcp_config")), late),
            **({"skills_left_home": left} if left else {})}
