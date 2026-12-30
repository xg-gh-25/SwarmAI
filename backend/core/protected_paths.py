"""protected_paths — what an agent-run command or file tool may not write, and what an
unattended job may not read: one list, one path syntax, read by the chat settings
builder (``prompt_builder._chat_cli_settings``) and the job executor
(``jobs.executor._job_settings``).

Why deny rules: the CLI applies ``Edit(...)`` / ``Read(...)`` deny rules to the file
tools in every permission mode, ``bypassPermissions`` and subagents included, and when
its OS sandbox is on it merges the same rules into the sandbox's ``denyWrite`` /
``denyRead`` (CLI 2.1.301 settings schema). A command's text is never consulted:
however a write is phrased, the OS refuses it. A deny list is never complete, so where
a session or job nobody watches could write anywhere, the bound is an allowlist instead
(a job: no file-writing tool, and the sandbox's allowWrite for Bash); the lists here
mark what must stay out of reach inside that allowlist, plus a fixed second layer.

The lists:

- ``credential_rules()``: files holding secrets (cloud, SSH, GitHub CLI, netrc, SwarmAI's
  own secrets). Unattended jobs may neither read nor write them; a non-owner channel
  session adds its own extras (``prompt_builder.restricted_session_policy``).
- ``control_rules()``: SwarmAI's own control files (its runtime, startup script, config,
  dangerous-command list, the person's grant to push (``ship_policy_rule``), SHIP's
  ledgers (``ship_ledger_rule``), the person's database-recovery choices
  (``db_recovery_rule``), the person's approval stores for tools
  (``approval_store_rules``), the internal toolkit (``toolkit_rules``), CLI settings).
  ``startup_rules()``: the startup hooks a shell,
  ssh, git or launchd runs on their own. ``protected_write_rules()`` is both: unattended
  jobs and non-owner channel sessions never write them. The owner's own sessions are
  watched by the owner, who may edit their dotfiles: they get ``control_rules()`` only,
  and only with the sandbox on (``prompt_builder._chat_cli_settings``).
- ``runs_later_rules()``: what a later run executes or reads as instructions, inside
  the workspace: job definitions, the workspace's ``.claude`` (skills, hooks), every
  project's ``4-capabilities``, every repository's ``.git``, ``.context``, every Bot's
  ``SOP.md`` (``core.bots``). The internal toolkit
  (``core.internal_toolkit``: the code host profiles that decide how every repository
  bound later takes delivery, the skills sessions load, the gates and skills an internal
  Brain is given, the push scan's terms) sits outside the workspace: it is a control file
  (``toolkit_rules``), on a job's deny list through ``protected_write_rules``, and denied
  to every chat session's file tools like the grant to push.
  ``workspace_settings_rules()``: SwarmAI's config and secrets files when they sit in the
  workspace. An unattended job may not write them, so it cannot hand a later, wider run
  new code.

How a job's writes are bounded (``jobs.executor._job_settings``): it has no file-writing
tool, and its sandboxed Bash writes only the workspace and the temp dir, an allowlist
the OS enforces. Inside that allowlist the two lists above are denied; the fixed
credential and protected lists are denied too, as a second layer. Not bounded by any of
this: what an MCP server a job names does, since it runs outside the sandbox.
- ``CREDENTIAL_ENV_VARS``: variables a sandboxed job command must not see.

Not a secret boundary: measured on CLI 2.1.301, a sandboxed Bash on macOS still reads the
login keychain (``security find-generic-password``, ``gh auth token``). The sandbox hides
credential files and variables only; a job that reads text someone else wrote must not
declare Bash (``jobs.executor``).

Path syntax: ``~/…`` under the home directory and ``//…`` for any other absolute path.
A single leading ``/`` is read relative to the settings' project, and such a rule was
measured to deny nothing.

The daemon's own routes read the same list for a job caller (``job_denied``,
``core.caller_policy.refuse_job_path``): a job may not write through the daemon what its
sandbox may not write.

Public: ``rule_path``, ``credential_rules``, ``credential_paths``, ``control_rules``,
``ship_policy_rule``, ``ship_ledger_rule``, ``db_recovery_rule``, ``approval_store_rules``,
``startup_rules``,
``toolkit_rules``, ``protected_write_rules``, ``runs_later_rules``, ``workspace_settings_rules``,
``deny_rules``, ``job_write_denied_rules``, ``job_denied``, ``CREDENTIAL_ENV_VARS``.
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Iterable

#: environment variables a sandboxed job command must not see (the CLI's own model calls
#: are made by the CLI process itself, outside the sandbox, and keep them)
CREDENTIAL_ENV_VARS = (
    "AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY", "AWS_SESSION_TOKEN",
    "AWS_BEARER_TOKEN_BEDROCK", "GH_TOKEN", "GITHUB_TOKEN", "ANTHROPIC_API_KEY",
)

#: home-relative directories that hold credentials
_CREDENTIAL_DIRS = (".aws", ".ada", ".midway", ".ssh", ".config/gh")
#: home-relative files that hold credentials
_CREDENTIAL_FILES = (".netrc", ".git-credentials")
#: home-relative startup hooks a shell, ssh or git runs by itself
_STARTUP_FILES = (
    ".zshrc", ".zshenv", ".zprofile", ".zlogin", ".bashrc", ".bash_profile", ".profile",
    ".ssh/authorized_keys", ".ssh/config", ".ssh/rc", ".ssh/environment", ".gitconfig",
)
_STARTUP_DIRS = (".config/git", "Library/LaunchAgents")


def rule_path(path: Path) -> str:
    """*path* in Claude Code's permission-rule syntax: ``~/…`` under the home directory,
    ``//…`` for any other absolute path."""
    path = Path(path).expanduser()
    try:
        return "~/" + path.relative_to(Path.home()).as_posix()
    except ValueError:
        return "/" + path.as_posix()


def _dir(path: Path) -> str:
    return rule_path(path) + "/**"


def _data_dir() -> Path:
    from config import get_app_data_dir
    return Path(get_app_data_dir())


def _workspace() -> Path:
    from config import get_swarmws
    return Path(get_swarmws())


def _config_file() -> Path:
    from core.app_config_manager import AppConfigManager
    return Path(AppConfigManager.instance()._config_path)  # noqa: SLF001


def _secrets_file() -> Path:
    from core.app_config_manager import AppConfigManager
    return Path(AppConfigManager.instance()._secret_path)  # noqa: SLF001


def credential_rules() -> list[str]:
    """Rule paths of the credential stores."""
    home = Path.home()
    data = _data_dir()
    return [
        *(_dir(home / d) for d in _CREDENTIAL_DIRS),
        *(rule_path(home / f) for f in _CREDENTIAL_FILES),
        _dir(data / "aws"),
        rule_path(data / ".env"),
        rule_path(_secrets_file()),
        rule_path(data / "background_credentials.json"),
    ]


def credential_paths() -> list[Path]:
    """The credential stores of ``credential_rules()`` and the config and secrets files
    of ``workspace_settings_rules()`` as paths (a directory rule without its ``/**``),
    for a check made in code rather than by the CLI (``core.unattended``)."""
    out: list[Path] = []
    for rule in (*credential_rules(), *workspace_settings_rules()):
        text = rule[:-3] if rule.endswith("/**") else rule
        if text.startswith("~/"):
            out.append(Path.home() / text[2:])
        elif text.startswith("//"):
            out.append(Path(text[1:]))
    return out


def toolkit_rules() -> list[str]:
    """Rule paths of the internal toolkit directory (``core.internal_toolkit``), whether
    it is installed or not (so no agent can create one either): its code host profiles
    decide each new binding's kind and delivery rule, its skills are loaded into sessions,
    its gates and skills are copied into internal Brains and its terms decide what the push
    scan holds back, so agents are kept from writing it (what bounds which session:
    ``core.internal_toolkit``'s module doc). The directory as configured and, when that is a
    link, where it leads. A control file (``control_rules``), so a job's deny list has it
    too, and every chat session denies it to its file tools
    (``prompt_builder._chat_cli_settings``)."""
    from core.internal_toolkit import toolkit_dir
    given = Path(toolkit_dir())
    out = [_dir(given)]
    try:
        real = given.resolve()
    except OSError:
        real = given
    if _dir(real) not in out:
        out.append(_dir(real))
    return out


def host_sync_rules() -> list[str]:
    """Rule paths of the person's settings and skills synced to their private SSH machine
    Hive (core/host_sync: the link and the versions it names). Read-only there: the Host is
    the source of the ship grants, remembered answers and overrides it holds, so no agent
    may write it. A control file (``control_rules``), denied to every chat session's file
    tools (``prompt_builder._chat_cli_settings``). The Host's pins of each Hive's MCP
    entries (``host-sync-pins.json``) too, its record of which machines dropped the person's
settings (``host-sync-withdraw.json``, ``host-sync-withdrawn.json``: a forged entry would
skip a withdraw), and the Hive's work orders (core/hive_workspace
    ``hive/orders``): SHIP there trusts the repository an order recorded for its clone
    (core/ship_ledger ``hive_recorded_url``), so only the daemon writes them. The machine's
    ``~/.claude.json`` and the Hive's
    MCP list are not: they stay as editable as on the person's own computer, since an
    entry changed there is not at its pin and gets none of the person's answers
    (core/mcp_alignment)."""
    from core.host_sync import PINS, ROOT, VERSIONS, WITHDRAWN, WITHDRAWS
    from core.mcp_alignment import HMAC_FILE
    data = _data_dir()
    return [_dir(data / ROOT), _dir(data / VERSIONS), rule_path(data / PINS),
            rule_path(data / WITHDRAWS), rule_path(data / WITHDRAWN), rule_path(data / HMAC_FILE),
            _dir(data / "hive" / "orders")]


def control_rules() -> list[str]:
    """Rule paths of SwarmAI's own control files: its runtime, startup script, config,
    dangerous-command list, the person's grant to push, SHIP's ledgers, the person's
    database-recovery choices, the person's approval stores for tools, the internal toolkit,
    the person's settings synced to a Hive and the CLI settings it is started with."""
    home = Path.home()
    data = _data_dir()
    ws = _workspace()
    return [
        _dir(data / "runtime"),
        _dir(data / "daemon"),
        rule_path(data / "swarmai_backend.sh"),
        rule_path(data / "dangerous_commands.json"),
        ship_policy_rule(),
        ship_ledger_rule(),
        db_recovery_rule(),
        *approval_store_rules(),
        *toolkit_rules(),
        *host_sync_rules(),
        rule_path(_config_file()),
        rule_path(ws / ".claude" / "settings.json"),
        rule_path(ws / ".claude" / "settings.local.json"),
        rule_path(home / ".claude" / "settings.json"),
        rule_path(home / ".claude" / "settings.local.json"),
    ]


def approval_store_rules() -> list[str]:
    """Rule paths of the person's approval stores for tools (``core.mcp_declarations``:
    the overrides, the remembered answers, the MCP annotations the backend recorded).
    Written only by the person (their own editor, or their answer on an approval card) and
    by the backend; one an agent wrote could exempt any tool from approval. A control file,
    and every chat session carries an Edit deny rule for them, sandbox or not
    (``prompt_builder._chat_cli_settings``)."""
    from core.mcp_declarations import person_only_rules
    return person_only_rules()


def ship_policy_rule() -> str:
    """Rule path of the person's grant to push (core/ship_policy): written only by a
    person-only route, so it is a control file, and every chat session also carries an
    Edit deny rule for it, sandbox or not (``prompt_builder._chat_cli_settings``)."""
    from core.ship_policy import policy_path
    return rule_path(policy_path())


def ship_ledger_rule() -> str:
    """Rule path of SHIP's ledgers (core/ship_ledger ``state_dir``: the landings, their
    holds, what a command delivery delivered or stopped on): the daemon is their only
    writer, and a forged hold release or delivery record changes what SHIP pushes or
    delivers, so they are a control file, and every chat session carries an Edit deny rule
    for them too."""
    from config import get_app_data_dir
    return _dir(Path(get_app_data_dir()) / "state" / "ship")


def db_recovery_rule() -> str:
    """Rule path of the person's recorded RECOVER choices for an isolated data.db
    (core/data_safety ``decisions_path``): written only by a person-only route, and the
    next backend start swaps the chosen copy in from it, so a forged choice would put
    agent-chosen data in place of the person's store. A control file, and every chat
    session carries an Edit deny rule for it, as for SHIP's ledgers."""
    from config import get_app_data_dir
    return _dir(Path(get_app_data_dir()) / "state" / "db-recovery")


def startup_rules() -> list[str]:
    """Rule paths of the startup hooks a shell, ssh, git or launchd runs by itself."""
    home = Path.home()
    return [*(rule_path(home / f) for f in _STARTUP_FILES),
            *(_dir(home / d) for d in _STARTUP_DIRS)]


def protected_write_rules() -> list[str]:
    """Rule paths a session or job nobody (or someone else) watches may not write:
    ``control_rules()`` and ``startup_rules()``."""
    return [*control_rules(), *startup_rules()]


def runs_later_rules() -> list[str]:
    """Rule paths inside the workspace of what a later run executes or reads as
    instructions, which an unattended job may not write: job definitions, skills and
    hooks, capability scripts, git hooks and config of every repository in the workspace
    (the workspace sync runs git outside any sandbox), and the context files put into
    every later prompt. Only workspace paths: a job's Bash can write nothing outside the
    workspace and the temp dir (the sandbox's allowWrite), and a job has no file-writing
    tool at all (``jobs.executor``)."""
    from core.bots import plugins
    ws = _workspace()
    return [
        _dir(ws / "Services" / "swarm-jobs"),
        # a Bot plugin's private folder: its settings are the person's words to every later session
        *(_dir(ws / d) for d in plugins.private_dirs()),
        _dir(ws / ".claude"),
        rule_path(ws / "Projects") + "/*/4-capabilities/**",
        rule_path(ws) + "/**/.git/**",
        _dir(ws / ".context"),
        # a Bot's SOP (core.bots): read as instructions by every later wake
        rule_path(ws / "Bots") + "/*/SOP.md",
        # a managed service (core.service_manager): its command runs at the next start
        rule_path(ws / "Services") + "/*/service.json",
    ]


def workspace_settings_rules() -> list[str]:
    """Rule paths of SwarmAI's config and secrets files when they sit in the workspace
    (they do by default): inside a job's writable area, so they need a rule of their own."""
    ws = _workspace().resolve()
    out = []
    for path in (_config_file(), _secrets_file()):
        try:
            inside = ws in path.resolve().parents
        except OSError:
            inside = True  # cannot tell: protect it
        if inside:
            out.append(rule_path(path))
    return out


def deny_rules(*, read: Iterable[str] = (), edit: Iterable[str] = ()) -> list[str]:
    """``Read(...)`` and ``Edit(...)`` deny rules for rule paths, each once, in order."""
    out: list[str] = []
    for kind, paths in (("Read", read), ("Edit", edit)):
        for p in paths:
            rule = f"{kind}({p})"
            if rule not in out:
                out.append(rule)
    return out


def job_write_denied_rules() -> list[str]:
    """The rule paths an unattended job may not write (``jobs.executor._job_settings``'s
    ``Edit`` deny list): what runs later, SwarmAI's settings in the workspace, credential
    stores and the protected writes."""
    return [*runs_later_rules(), *workspace_settings_rules(), *credential_rules(),
            *protected_write_rules()]


def _rule_regex(rule: str) -> "re.Pattern[str] | None":
    """A rule path (``~/…`` or ``//…``, ``*`` one segment, ``**`` any depth) as a regex over
    an absolute POSIX path, in capitals or not (macOS and Windows open ``projects`` for
    ``Projects``; elsewhere it refuses a name nobody uses besides); None for a rule that is neither form."""
    if rule.startswith("~/"):
        base = Path.home().as_posix().rstrip("/") + "/" + rule[2:]
    elif rule.startswith("//"):
        base = rule[1:]
    else:
        return None
    parts = base.split("/")
    out = []
    for i, part in enumerate(parts):
        last = i == len(parts) - 1
        if part == "**":
            out.append(".*" if last else "(?:[^/]+/)*")
            continue
        seg = "".join("[^/]*" if ch == "*" else re.escape(ch) for ch in part)
        out.append(seg if last else seg + "/")
    rx = "".join(out)
    if rx.endswith("/.*"):
        rx = rx[:-3] + "(?:/.*)?"   # ``dir/**`` covers the directory itself too
    return re.compile("^" + rx + "$", re.I)


def job_denied(path: Path) -> bool:
    """Whether an unattended job may not write *path* (``job_write_denied_rules``), checked on
    the path as given (made absolute) and on its resolved form (a link into a denied
    place is denied)."""
    import os
    candidates = {Path(os.path.abspath(path)).as_posix()}
    try:
        candidates.add(Path(path).resolve().as_posix())
    except OSError:
        pass
    for rule in job_write_denied_rules():
        rx = _rule_regex(rule)
        if rx is not None and any(rx.match(c) for c in candidates):
            return True
    return False
