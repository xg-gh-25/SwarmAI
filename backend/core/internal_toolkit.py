"""The internal toolkit: one local directory a deployment's internal capabilities come from.

A person who works with an internal code host installs a toolkit package of their own (a
checkout of a private repository) in one local directory: ``internal_toolkit_dir`` in the
app config, set by the person in ``config.json`` (``PUT /api/settings`` refuses it), default
``<app data dir>/internal/``. With no such directory SwarmAI is a public install and nothing
here changes what it does. The toolkit holds data and skills only, never code the daemon
imports::

    <toolkit>/
      toolkit.toml              the manifest (below)
      code-host-profiles/*.yaml which hosts are internal and how they take delivery
                                (core.code_host_profiles): a profile's ``delivery`` is
                                SHIP's command delivery for its repositories (their grant
                                then defaults to auto), with no per-repository setting
      bin/                      the programs a profile's delivery names (any path inside
                                the toolkit; a path that leaves it is refused)
      skills/<name>/SKILL.md    skills sessions load (core.skill_manager) and an internal
                                Brain gets a copy of
      gates/<name>.py           Brain gates an internal Brain gets a copy of
                                (test_<name>.py beside it travels with it)
      terms.txt                 names the push scan holds back (scripts/ship_range_scan.py),
                                and the check of what is posted with gh (core/public_posts),
                                merged with the person's own list

The manifest says what an internal Brain (a Brain with a ``kind: internal`` binding,
``core.ddd_bindings.classify_project``) is given when it is bound::

    [internal_brain]
    skills = ["s_example-build"]
    gates = ["no_git_push"]

A gate is taken from ``<toolkit>/gates/`` first, else from the gate templates this product
ships (``core.gate_templates``). Skills and gates are still copied into the Brain: a Project
Agent definition is checked against the Brain's own skills and gates, a run's revision is
the hash of the Brain's skill directories, and a Hive receives the Brain's gates with the
Brain. A copy is not frozen at its first bind: every sync refreshes a copy still as it was
copied when its source has changed, keeps one edited in the Brain and reports it, and never
overwrites one with no record of what was copied (``core.internal_provisioning``). A missing or malformed manifest raises ``ToolkitError`` (the bind reports it). A
manifest skill's name must start with ``s_internal-`` (``PRIVATE_SKILL_PREFIX``): that prefix
alone decides that a skill never ships in an external package and never travels to a cloud
Hive (EC2, Elastic Workers) (``is_internal_skill``), whatever later happens to the toolkit, so
a host and a Hive always agree. It travels only to an SSH machine that reaches the private
network, the person's own machine inside their network: in a Brain's package only when the
Brain's Project Agent names it (``core.brain_sync``), and with the whole toolkit, every one
of its skills, gates, terms, ``bin/`` programs, profiles and MCP declarations
(``core.toolkit_sync``).

What protects the toolkit: its directory, installed or not, is a control file
(``core.protected_paths.toolkit_rules``). Every chat session's file tools are denied it, a
job may not write it, and a session with the sandbox on (and every non-owner session) cannot
write it from Bash either. The owner's own unsandboxed session is watched by the owner: its
Bash, like any of the owner's own commands, is not bounded by these rules, and nor is its
edit of ``config.json``, the one place that names the directory.

The manifest can also say how an SSH machine's own SSH certificate is renewed from this
computer's sign-in, so a machine whose certificate ended is renewed unattended
(``hive/ssh_provisioner.mint_due``) instead of waiting for the person on the machine::

    [ssh_machine]
    cert_mint = "example-cli renew --quiet"   # run on the machine, unattended
    forward_agent = "/tmp/example-agent.sock"  # this computer's agent, forwarded for that call
    session_check = "example-cli status -q"   # optional: run on the machine, exit 0 = signed in
    mounts = ["/var/run/example-agent"]       # optional: also shown in the Hive's container
    hosts = ["*.dev.example.test"]             # the machines it applies to

``session_check`` says whether the sign-in a private task needs on the machine (the one its
internal tools read, beside its SSH certificate) is still valid there: the machine's health
look runs it over SSH (``hive.ssh_provisioner.machine_health``, no agent forwarded), and a
machine where it exits non-zero takes no task that needs the private network or names it
(``signin_expired``, core/carriers/ssh). The check must not prompt and must exit 1-254 when
the sign-in has lapsed: exit 255 (ssh's own failure code) and a check still running after
``SIGNIN_CHECK_TIMEOUT_S`` say nothing, so a lapse reported that way blocks nothing.

``mounts`` names paths of the machine its Hive's container also shows, at the same path and
always read-only (``hive.ssh_provisioner``: added to the machine's own mounts at each install
and update, each checked on the machine first): the machine's own sign-in, the directory that
holds its agent's socket and its client, so the tools a task runs in the container sign in with
the machine's live session (the one ``cert_mint`` renews) rather than a copy in the home that
only the person renews. Name a socket's directory, never the socket: a bind mount keeps the file
it found, and a socket made again later would not be seen. A path is checked by the
provisioner's own mount rule (``hive.ssh_provisioner._mount_ok``: absolute, in its normal form,
never ``/``, ``/tmp``, a docker socket or a directory above them, nothing under /proc, /sys or
/dev); on the machine a path that is missing, or that the person could point elsewhere, is left
out.

Each of ``cert_mint``, ``session_check`` and ``mounts`` may be declared alone; the table is read
whole by every reader, so a value one of them cannot use makes all of them refuse it.

A toolkit may bring the company's people directory, asked who is a leader of the person before
an automatic reply is sent (``bot_plugins.inbox.auto_reply.directory`` has the contract)::

    [people_directory]
    lookup = "bin/people-lookup"

Public: ``CONFIG_KEY``, ``MANIFEST``, ``ToolkitError``, ``Manifest``, ``CertMint``,
``SessionCheck``, ``MachineMounts``, ``toolkit_dir()``, ``installed()``, ``profiles_dir()``,
``skills_dir()``, ``gates_dir()``, ``manifest()``, ``cert_mint()``, ``session_check()``,
``machine_mounts()``, ``people_directory()``, ``gate_source(name)``,
``is_internal_skill(name)``.
"""
from __future__ import annotations

import fnmatch
import logging
import re
import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

logger = logging.getLogger(__name__)

#: the app config entry naming the toolkit directory
CONFIG_KEY = "internal_toolkit_dir"
#: the toolkit directory's name under the app data dir when the config names none
DEFAULT_NAME = "internal"
MANIFEST = "toolkit.toml"
#: the prefix every skill an internal Brain is given carries (the same convention the
#: repository's .gitignore and the push scan use): it alone marks a skill that stays home, on
#: an install with or without a toolkit
PRIVATE_SKILL_PREFIX = "s_internal-"

_SKILL_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,127}$")
_GATE_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,79}$")


class ToolkitError(ValueError):
    """The toolkit's manifest cannot be used: nothing is provisioned from it."""


#: ``[ssh_machine]`` values: a plain command (no shell syntax: it is sent as the command line),
#: an absolute socket path, host patterns
_MINT_COMMAND = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 ._/=:,-]{0,199}$")
_SOCKET_PATH = re.compile(r"^/[A-Za-z0-9._/-]{1,200}$")
_HOST_PATTERN = re.compile(r"^[A-Za-z0-9*?][A-Za-z0-9*?.-]{0,252}$")


@dataclass(frozen=True)
class CertMint:
    """How an SSH machine's SSH certificate is renewed from this computer's sign-in
    (``[ssh_machine]``): *command* runs on the machine, with this computer's agent at
    *forward_agent* forwarded for that one connection ('' forwards none: a renewal that needs
    no agent), on the machines whose SSH host matches one of *hosts*. The match is on the host
    as the person entered it for the machine (an alias of their ssh config is matched as
    written, not by the address it resolves to)."""

    command: str
    forward_agent: str
    hosts: tuple[str, ...]

    def covers(self, host: str) -> bool:
        h = str(host or "").lower()
        return any(fnmatch.fnmatchcase(h, p.lower()) for p in self.hosts)


@dataclass(frozen=True)
class SessionCheck:
    """How the sign-in a private task needs is checked on an SSH machine (``[ssh_machine]``
    ``session_check``): *command* runs on the machine, with no agent forwarded, on the
    machines whose SSH host matches one of *hosts* (matched as ``CertMint.covers``); exit 0
    means that sign-in is valid there, any other exit that it is not."""

    command: str
    hosts: tuple[str, ...]

    def covers(self, host: str) -> bool:
        h = str(host or "").lower()
        return any(fnmatch.fnmatchcase(h, p.lower()) for p in self.hosts)


@dataclass(frozen=True)
class MachineMounts:
    """Paths of an SSH machine its Hive's container shows too, read-only at the same path
    (``[ssh_machine]`` ``mounts``), on the machines whose SSH host matches one of *hosts*
    (matched as ``CertMint.covers``)."""

    paths: tuple[str, ...]
    hosts: tuple[str, ...]

    def covers(self, host: str) -> bool:
        h = str(host or "").lower()
        return any(fnmatch.fnmatchcase(h, p.lower()) for p in self.hosts)


def _mount_path_ok(path: object) -> bool:
    """A declared mount path the container may show: the provisioner's own mount rule
    (``hive.ssh_provisioner._mount_ok``) for a read-only mount of it, so the two never
    disagree about a path."""
    from hive.ssh_provisioner import _mount_ok
    return isinstance(path, str) and not path.endswith(":ro") and _mount_ok(f"{path}:ro")


@dataclass(frozen=True)
class Manifest:
    """What an internal Brain is given: skill directory names and gate names."""

    skills: tuple[str, ...] = ()
    gates: tuple[str, ...] = ()


def _configured_from(config) -> str:
    """The ``internal_toolkit_dir`` value of *config* (an ``AppConfigManager``), stripped."""
    value = config.get(CONFIG_KEY)
    return value.strip() if isinstance(value, str) else ""


def _configured() -> str:
    try:
        from core.app_config_manager import AppConfigManager
        return _configured_from(AppConfigManager.instance())
    except Exception as exc:  # noqa: BLE001 — no config (a script, a test): the default
        logger.debug("internal_toolkit: app config unreadable: %s", exc)
        return ""


def toolkit_dir() -> Path:
    """The toolkit directory: the person's ``internal_toolkit_dir``, else
    ``<app data dir>/internal``. A value that is not an absolute path (``~`` allowed) is
    not used: the default is."""
    from config import get_app_data_dir
    text = _configured()
    if text:
        p = Path(text).expanduser()
        if p.is_absolute():
            return p
        logger.warning("internal_toolkit: %s %r is not an absolute path; using the default",
                       CONFIG_KEY, text)
    return Path(get_app_data_dir()) / DEFAULT_NAME


def installed() -> bool:
    """True when the toolkit directory exists."""
    return toolkit_dir().is_dir()


def profiles_dir() -> Path:
    return toolkit_dir() / "code-host-profiles"


def skills_dir() -> Path:
    return toolkit_dir() / "skills"


def gates_dir() -> Path:
    return toolkit_dir() / "gates"


def _names(table: dict, key: str, rule: re.Pattern[str], what: str) -> tuple[str, ...]:
    value = table.get(key, [])
    if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
        raise ToolkitError(f"{MANIFEST}: [internal_brain] {key} must be a list of names")
    bad = [v for v in value if not rule.match(v) or (what == "gate" and v.startswith("test_"))]
    if bad:
        raise ToolkitError(f"{MANIFEST}: {bad[0]!r} is not a valid {what} name")
    public = [v for v in value if what == "skill" and not v.startswith(PRIVATE_SKILL_PREFIX)]
    if public:
        raise ToolkitError(f"{MANIFEST}: skill {public[0]!r} must be named "
                           f"{PRIVATE_SKILL_PREFIX}*, so its copy in a Brain stays home")
    return tuple(dict.fromkeys(value))


def _manifest_data() -> Optional[dict]:
    """The installed toolkit's manifest as read; None when no toolkit is installed. Raises
    ``ToolkitError`` when it has no readable, valid manifest."""
    root = toolkit_dir()
    if not root.is_dir():
        return None
    path = root / MANIFEST
    try:
        return tomllib.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise ToolkitError(f"the internal toolkit at {root} has no {MANIFEST}") from None
    except (OSError, UnicodeDecodeError) as exc:
        raise ToolkitError(f"{path} cannot be read ({type(exc).__name__})") from None
    except tomllib.TOMLDecodeError as exc:
        raise ToolkitError(f"{path} is not valid TOML: {exc}") from None


def manifest() -> Optional[Manifest]:
    """The manifest of the installed toolkit; None when no toolkit is installed. Raises
    ``ToolkitError`` when the toolkit has no readable, valid manifest."""
    data = _manifest_data()
    if data is None:
        return None
    table = data.get("internal_brain", {})
    if not isinstance(table, dict):
        raise ToolkitError(f"{MANIFEST}: [internal_brain] must be a table")
    unknown = sorted(set(table) - {"skills", "gates"})
    if unknown:
        raise ToolkitError(f"{MANIFEST}: [internal_brain] has unknown keys {unknown}")
    return Manifest(skills=_names(table, "skills", _SKILL_NAME, "skill"),
                    gates=_names(table, "gates", _GATE_NAME, "gate"))


def _ssh_machine() -> Optional[dict]:
    """The toolkit's ``[ssh_machine]`` table, every value checked; None with no toolkit or no
    such table. Raises ``ToolkitError`` when the manifest or the table cannot be used: an
    unknown key, a command that is not plain, a relative socket, a mount the container may not
    show, no host, or none of cert_mint, session_check and mounts declared."""
    data = _manifest_data()
    if data is None or "ssh_machine" not in data:
        return None
    table = data["ssh_machine"]
    if not isinstance(table, dict):
        raise ToolkitError(f"{MANIFEST}: [ssh_machine] must be a table")
    unknown = sorted(set(table) - {"cert_mint", "forward_agent", "session_check", "mounts", "hosts"})
    if unknown:
        raise ToolkitError(f"{MANIFEST}: [ssh_machine] has unknown keys {unknown}")
    if not {"cert_mint", "session_check", "mounts"} & set(table):
        raise ToolkitError(f"{MANIFEST}: [ssh_machine] declares none of cert_mint, session_check and mounts")
    for key in ("cert_mint", "session_check"):
        command = table.get(key)
        if key in table and (not isinstance(command, str) or not _MINT_COMMAND.fullmatch(command)):
            raise ToolkitError(f"{MANIFEST}: [ssh_machine] {key} must be a plain command "
                               "(letters, digits, spaces and . _ / = : , -)")
    sock, hosts = table.get("forward_agent", ""), table.get("hosts")
    if not isinstance(sock, str) or (sock and not _SOCKET_PATH.fullmatch(sock)):
        raise ToolkitError(f"{MANIFEST}: [ssh_machine] forward_agent must be an absolute path")
    if (not isinstance(hosts, list) or not hosts
            or not all(isinstance(h, str) and _HOST_PATTERN.fullmatch(h) for h in hosts)):
        raise ToolkitError(f"{MANIFEST}: [ssh_machine] hosts must be a list of host patterns")
    mounts = table.get("mounts", [])
    if not isinstance(mounts, list) or not all(_mount_path_ok(m) for m in mounts):
        raise ToolkitError(f"{MANIFEST}: [ssh_machine] mounts must be a list of absolute paths in "
                           "their normal form (letters, digits and . _ / -), never /, /tmp, a "
                           "docker socket or a directory above them, nor under /proc, /sys or /dev")
    paths = tuple(dict.fromkeys(mounts))
    return {**table, "forward_agent": sock, "hosts": tuple(dict.fromkeys(hosts)), "mounts": paths}


def cert_mint() -> Optional[CertMint]:
    """The toolkit's ``[ssh_machine]`` certificate renewal; None with no toolkit, no such
    table, or a table that declares only ``session_check``. Raises ``ToolkitError`` when the
    manifest or the table cannot be used."""
    table = _ssh_machine()
    if table is None or "cert_mint" not in table:
        return None
    return CertMint(command=table["cert_mint"], forward_agent=table["forward_agent"], hosts=table["hosts"])


def session_check() -> Optional[SessionCheck]:
    """The toolkit's ``[ssh_machine]`` sign-in check (``SessionCheck``); None with no toolkit,
    no such table or no ``session_check`` in it. Raises ``ToolkitError`` as ``cert_mint``."""
    table = _ssh_machine()
    if table is None or "session_check" not in table:
        return None
    return SessionCheck(command=table["session_check"], hosts=table["hosts"])


def machine_mounts() -> Optional[MachineMounts]:
    """The toolkit's ``[ssh_machine]`` mounts (``MachineMounts``); None with no toolkit, no
    such table or no ``mounts`` in it. Raises ``ToolkitError`` as ``cert_mint``."""
    table = _ssh_machine()
    if table is None or not table["mounts"]:
        return None
    return MachineMounts(paths=table["mounts"], hosts=table["hosts"])


def people_directory() -> Optional[str]:
    """The command line of the toolkit's people directory as written; None with no toolkit or no
    such table. Raises ``ToolkitError`` when the manifest or the table cannot be used."""
    data = _manifest_data()
    if data is None or "people_directory" not in data:
        return None
    table = data["people_directory"]
    if not isinstance(table, dict) or set(table) != {"lookup"} or not isinstance(table["lookup"], str) \
            or not table["lookup"].strip():
        raise ToolkitError(f"{MANIFEST}: [people_directory] must be a table with one key, lookup, a command line")
    return table["lookup"]


def gate_source(name: str) -> Optional[Path]:
    """Where gate *name* is copied from: ``<toolkit>/gates/<name>.py``, else the shipped
    template of that name (``core.gate_templates``); None when neither exists."""
    own = gates_dir() / f"{name}.py"
    if own.is_file() and not own.is_symlink():
        return own
    from core.gate_templates import template
    return template(name)


def is_internal_skill(name: str) -> bool:
    """True for a skill that needs the private network and the person's own sign-in: a
    name with the private prefix (every skill a toolkit's manifest gives a Brain has it).
    It leaves this machine only for an SSH machine that reaches the private network
    (``core.brain_sync.stays_home``)."""
    return name.startswith(PRIVATE_SKILL_PREFIX)
