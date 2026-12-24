"""mcp_declarations — what an MCP tool says it does, from every source but its name.

``core.tool_risk.decide`` asks whether an MCP tool call needs the person in a fixed
order (design ``docs/design/2026-12-16-mcp-tool-approval-by-declaration.md``):

1. the person's own override (``core.tool_risk.user_overrides``);
2. the declaration table: ``PRODUCT_DECLARATIONS`` below, for the MCP servers SwarmAI
   itself ships, plus ``mcp-declarations.json`` in the internal toolkit
   (``core.internal_toolkit``) for a deployment's own servers (``table_effect``);
3. the server's MCP tool annotations (``readOnlyHint`` / ``destructiveHint`` /
   ``openWorldHint``), as the CLI reports them in ``get_mcp_status()`` and
   ``record_status`` keeps (``annotations_for``);
4. nothing declared: the gate asks, and the person may answer "approve and remember"
   (``remember`` / ``remembered``).

A tool's name is never read for meaning here: no verb or word list decides anything.

**A server is its config, not its name.** A session's servers are described in its hook
session context (``note_session_servers``: a fingerprint of each config, whether it runs
here as a local process, whether it is the product server of that name). A recorded
annotation and a remembered answer are kept with the fingerprint of the server they came
from and count only for a session whose server of that name has the same fingerprint; a
product entry counts only for the server SwarmAI itself started. So a reconfigured
server, or another server that happens to share a name, is undeclared until its own
status is read. Toolkit entries are by name: the toolkit is the deployment's own package.

The stores, all in the app data dir and none of them an agent's to write
(``person_only_rules``: every chat session's file tools are denied them, a job may not
write them, the sandbox denies them to Bash, and ``dangerous_command_gate`` refuses a
command that names one as a path, ``names_person_only_store``):

- ``tool_risk_overrides.json`` — the person's overrides (``core.tool_risk``), edited by
  the person in their own editor;
- ``mcp_tool_answers.json`` — the person's remembered answers, written only by the
  person-only decision route (``routers/chat.py`` cmd-permission-continue), when the
  person chose "approve and remember" on the card of a tool nothing declares. On the
  person's private SSH machine Hive the Host's answers are read too, from the read-only
  copy core/host_sync installs (``remembered``); the Hive never writes them;
- ``mcp_tool_annotations.json`` — the annotations the backend last read from each server
  (``session_unit`` passes every MCP status it gets): what the hook reads, so the hook
  never starts a process or asks the CLI;
- ``computer_use_switch.json`` — the person's switch for Computer use (``core.computer_use``):
  written by the person's enable of its entry (``routers/mcp.py``), removed when the entry
  is turned off;
- ``computer_use_stopped/`` — one marker per session whose computer use the person stopped,
  there until they write in it (``core.computer_use.is_stopped``).

An annotation from a server that does not run on this machine as a local process (an
http / sse server, or a stdio command handed a URL anywhere in its arguments or
environment, i.e. a proxy) never makes a tool look safer: its read-only or closed-world
claim is ignored, while its claim to reach outside is kept (``core.tool_risk``).

Public: ``EFFECTS``, ``PRODUCT_DECLARATIONS``, ``TOOLKIT_FILE``, ``IDENTITY_KEY``,
``split_tool_name``, ``normalize``, ``fingerprint``, ``server_identity``,
``note_session_servers``, ``session_server``, ``table_effect``, ``Annotations``,
``record_status``, ``annotations_for``, ``annotations_path``, ``answers_path``,
``remembered``, ``remember``, ``PERSON_ONLY_FILES``, ``person_only_paths``,
``person_only_rules``, ``names_person_only_store``.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import tempfile
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Mapping, NamedTuple, Optional

logger = logging.getLogger(__name__)

#: what a declaration may say a tool does
EFFECTS = ("read", "write_local", "external")

#: SwarmAI's own MCP servers and what each tool does (server name as the tool name
#: carries it; ``"*"`` covers every tool of the server). A new tool on one of these
#: servers must be added here: ``tests/test_mcp_approval_by_declaration.py`` fails until it
#: is. An entry applies only to the server SwarmAI itself started under that name
#: (``_PRODUCT_SERVERS``), never to another server that happens to share it.
PRODUCT_DECLARATIONS: dict[str, dict[str, str]] = {
    # in-process (core/ui_actions.get_ui_mcp_server): drives this app's own UI
    "swarm_ui": {
        "ui_action": "write_local",       # opens or folds a panel, shows a workspace file
        "sense_attention": "read",        # reads the Need You queue
    },
    # in-process (core/computer_use/server.build_server): operates the person's Mac apps,
    # every action through core/computer_use/guards
    "swarm_computer": {
        "observe": "read",                # a window's screenshot and element table
        "act": "write_local",             # press / focus / set a value in a local app
        "type": "write_local",            # writes text into a local app's element
        "press": "write_local",           # key chords in a local app
        "stop": "write_local",            # gives the foreground back
        "act_confirmed": "external",      # sends, deletes, pays or signs in: the person approves
    },
    # mcp_servers/channel_file_sender.py, started for a channel session
    "channel-tools": {
        "send_file": "external",          # sends a workspace file into the channel
    },
}


def _kind(config: Any) -> Optional[str]:
    """A server config's transport: ``sdk``, ``stdio``, ``http``, ``sse``, … or None."""
    if not isinstance(config, Mapping):
        return None
    return config.get("type") or ("stdio" if config.get("command") else None)


#: how to recognise the config of each product server (``PRODUCT_DECLARATIONS``)
_PRODUCT_SERVERS = {
    "swarm_ui": lambda cfg: _kind(cfg) == "sdk",
    "swarm_computer": lambda cfg: _kind(cfg) == "sdk",
    "channel-tools": lambda cfg: _kind(cfg) == "stdio" and any(
        isinstance(a, str) and a.replace("\\", "/").endswith("mcp_servers/channel_file_sender.py")
        for a in (cfg.get("args") or [])),
}

#: the internal toolkit's declaration file: ``{"servers": {"<server>": {"<tool>|*": effect}}}``
TOOLKIT_FILE = "mcp-declarations.json"

#: where a session's MCP servers are described in its hook session context
#: (``note_session_servers``)
IDENTITY_KEY = "mcp_server_identity"

PERSON_ONLY_FILES = ("tool_risk_overrides.json", "mcp_tool_answers.json",
                     "mcp_tool_annotations.json", "computer_use_switch.json")
#: the directory of the person's Stops of computer use, as closed to agents as the files
COMPUTER_USE_STOPS = "computer_use_stopped"

_NAME_RE = re.compile(r"[^a-zA-Z0-9_-]")


def normalize(name: str) -> str:
    """A server or tool name as the CLI writes it into a tool name (``mcp__<s>__<t>``):
    every character other than a letter, digit, ``_`` or ``-`` becomes ``_``."""
    return _NAME_RE.sub("_", str(name))


def split_tool_name(tool_name: str) -> Optional[tuple[str, str]]:
    """``(server, tool)`` of an ``mcp__<server>__<tool>`` name, None for any other name."""
    if not tool_name.startswith("mcp__"):
        return None
    server, sep, tool = tool_name[len("mcp__"):].partition("__")
    if not sep or not server or not tool:
        return None
    return server, tool


def _data_dir() -> Path:
    from config import get_app_data_dir
    return Path(get_app_data_dir())


def annotations_path() -> Path:
    return _data_dir() / "mcp_tool_annotations.json"


def answers_path() -> Path:
    return _data_dir() / "mcp_tool_answers.json"


def person_only_paths() -> list[Path]:
    """The stores no agent may write (module doc), and the person's Computer use switch
    (``core.computer_use.switch_path``: written only by the person's enable of the entry,
    ``routers/mcp.update_catalog_entry``) and everything in the directory of their Stops
    of it."""
    from core.tool_risk import overrides_path
    return [overrides_path(), answers_path(), annotations_path(), _data_dir() / PERSON_ONLY_FILES[3],
            _data_dir() / COMPUTER_USE_STOPS / "**"]


def person_only_rules() -> list[str]:
    """Their deny-rule paths (``core.protected_paths`` syntax)."""
    from core.protected_paths import rule_path
    return [rule_path(p) for p in person_only_paths()]


#: a store's name used as a path: after a directory separator, a redirect or ``tee``
_STORE_PATH_RE = re.compile(
    r"(?:/|>>?\s*|\btee\s+(?:-a\s+)?)(" + "|".join(re.escape(n) for n in (*PERSON_ONLY_FILES, COMPUTER_USE_STOPS))
    + r")\b", re.IGNORECASE)


def names_person_only_store(command: str) -> Optional[str]:
    """The store a Bash command uses as a path (``…/tool_risk_overrides.json``, ``>
    mcp_tool_answers.json``, ``tee …``), or None. Such a command is refused whatever it
    does: no agent needs to read or write them, and what a command writes cannot be read
    from its text. A bare mention (a grep pattern, a commit message) is not a path and
    passes. A helper against mistakes, not a boundary (a name built at run time passes);
    the boundary is the deny rules and the sandbox."""
    m = _STORE_PATH_RE.search(command or "")
    return m.group(1) if m else None


# ── small JSON stores, re-read when their mtime changes ──────────────────────────────

_CACHE: dict[str, tuple[float, Any]] = {}
_WRITE_LOCK = threading.Lock()


def _read_json(path: Path) -> Any:
    """The parsed file (cached per mtime), None when it is missing or unreadable."""
    try:
        mtime = os.stat(path).st_mtime
    except OSError:
        return None
    hit = _CACHE.get(str(path))
    if hit is not None and hit[0] == mtime:
        return hit[1]
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        logger.warning("mcp_declarations: %s unreadable — ignored", path)
        value = None
    _CACHE[str(path)] = (mtime, value)
    return value


def _write_json(path: Path, value: Any) -> None:
    """Replace *path* atomically (a reader sees the old file or the new one)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=f".{path.name}.", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(value, fh, indent=2, sort_keys=True)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
    _CACHE.pop(str(path), None)


# ── which server a session has under a name ──────────────────────────────────────────

_URL_RE = re.compile(r"[a-z][a-z0-9+.-]*://", re.IGNORECASE)


def _is_local(config: Any) -> bool:
    """A server config that runs here as a local process: an in-process SDK server, or a
    stdio command with no URL anywhere in its arguments or environment (a URL makes it a
    proxy for a server elsewhere). Anything else, or nothing known, is not local."""
    kind = _kind(config)
    if kind == "sdk":
        return True
    if kind != "stdio":
        return False
    env = config.get("env")
    values = [*(config.get("args") or []), *(env.values() if isinstance(env, Mapping) else [])]
    return not any(isinstance(v, str) and _URL_RE.search(v) for v in values)


def fingerprint(config: Any) -> Optional[str]:
    """A short hash of what a server config starts: its transport and command and
    arguments, or its URL, or the in-process server's name (the environment is left out,
    so a rotated token keeps the server the same). None for a config that names nothing."""
    kind = _kind(config)
    if kind is None:
        return None
    if kind == "sdk":
        what: Any = {"type": "sdk", "name": config.get("name")}
    elif kind == "stdio":
        what = {"type": "stdio", "command": config.get("command"),
                "args": [str(a) for a in (config.get("args") or [])]}
    else:
        what = {"type": kind, "url": config.get("url")}
    raw = json.dumps(what, sort_keys=True, default=str).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()[:24]


def started_digest(config: Any) -> Optional[str]:
    """A hash of everything a server config starts, its environment included (unlike
    ``fingerprint``, which leaves it out so a rotated token keeps a server the same): what
    tells the very entry a session started from another of the same command."""
    kind = _kind(config)
    if kind is None:
        return None
    env = config.get("env") if isinstance(config.get("env"), Mapping) else {}
    what = {"type": kind, "command": config.get("command"),
            "args": [str(a) for a in (config.get("args") or [])],
            "env": {str(k): str(v) for k, v in env.items()}, "url": config.get("url"),
            "name": config.get("name") if kind == "sdk" else None}
    return hashlib.sha256(json.dumps(what, sort_keys=True, default=str).encode("utf-8")).hexdigest()


def server_identity(name: str, config: Any) -> Optional[dict]:
    """``{"fp", "sd", "local", "product"}`` for the server *name* started with *config*
    (``sd``: ``started_digest``), or None when the config names nothing."""
    fp = fingerprint(config)
    if fp is None:
        return None
    match = _PRODUCT_SERVERS.get(name)
    return {"fp": fp, "sd": started_digest(config), "local": _is_local(config),
            "product": bool(match and match(config))}


def note_session_servers(session_context: Optional[dict],
                         mcp_servers: Optional[Mapping[str, Any]]) -> None:
    """Describe the session's MCP servers (name → config, as passed to the CLI, which
    loads only these: ``strict_mcp_config``) in its hook session context, for the gate."""
    if session_context is None:
        return
    out: dict[str, dict] = {}
    for name, cfg in (mcp_servers or {}).items():
        ident = server_identity(str(name), cfg)
        if ident is not None:
            out[normalize(name)] = ident
    session_context[IDENTITY_KEY] = out


def session_server(session_context: Optional[Mapping], server: str) -> Optional[dict]:
    """The session's server under the tool-name form *server*, or None (no such server, or
    the session's servers were never described)."""
    table = (session_context or {}).get(IDENTITY_KEY)
    entry = table.get(server) if isinstance(table, Mapping) else None
    return entry if isinstance(entry, dict) and entry.get("fp") else None


# ── 2. the declaration table ─────────────────────────────────────────────────────────

def _normalized(servers: Mapping[str, Any]) -> dict[str, dict[str, str]]:
    """A ``{server: {tool | "*": effect}}`` table with names as tool names carry them and
    every entry whose effect is not one of ``EFFECTS`` dropped."""
    out: dict[str, dict[str, str]] = {}
    for server, tools in servers.items():
        if not isinstance(server, str) or not isinstance(tools, Mapping):
            continue
        kept: dict[str, str] = {}
        for tool, effect in tools.items():
            effect = str(effect).lower()
            if isinstance(tool, str) and tool and effect in EFFECTS:
                kept["*" if tool == "*" else normalize(tool)] = effect
        if kept:
            out[normalize(server)] = kept
    return out


#: the toolkit errors already reported (``_toolkit_table`` runs on every MCP tool call)
_TOOLKIT_ERRORS_SEEN: set[str] = set()


def _toolkit_table() -> dict[str, dict[str, str]]:
    try:
        from core.internal_toolkit import toolkit_dir
        raw = _read_json(Path(toolkit_dir()) / TOOLKIT_FILE)
    except Exception as exc:  # noqa: BLE001 — a broken toolkit config (a missing toolkit
        # or file never raises here): no toolkit declarations, reported once per error kind
        kind = type(exc).__name__
        if kind not in _TOOLKIT_ERRORS_SEEN:
            _TOOLKIT_ERRORS_SEEN.add(kind)
            logger.warning("mcp_declarations: the toolkit's declarations cannot be read (%s)",
                           kind)
        return {}
    servers = raw.get("servers") if isinstance(raw, dict) else None
    return _normalized(servers) if isinstance(servers, Mapping) else {}


def table_effect(tool_name: str, session_context: Optional[Mapping] = None) -> Optional[str]:
    """What the declaration table says *tool_name* does (one of ``EFFECTS``), or None.

    The product's entries come first and apply only to the server SwarmAI started under
    that name: when *session_context* describes its servers, only if that server is the
    product's (a context that describes none, such as a direct call, reads them by name);
    then the toolkit's. Within each, a tool's own entry wins over its server's ``"*"``."""
    parts = split_tool_name(tool_name)
    if parts is None:
        return None
    server, tool = parts
    tables = []
    described = isinstance((session_context or {}).get(IDENTITY_KEY), Mapping)
    ident = session_server(session_context, server)
    if not described or (ident is not None and ident.get("product")):
        tables.append(_normalized(PRODUCT_DECLARATIONS))
    tables.append(_toolkit_table())
    for table in tables:
        entries = table.get(server, {})
        for key in (tool, "*"):
            if key in entries:
                return entries[key]
    return None


# ── 3. the servers' own annotations ──────────────────────────────────────────────────

class Annotations(NamedTuple):
    """A tool's annotations as its server reported them: ``hints`` maps ``readOnly`` /
    ``destructive`` / ``openWorld`` to the booleans the server set (absent: not set);
    ``local``: the server runs here as a local process, so a claim of being safer counts."""
    hints: dict
    local: bool


_HINT_KEYS = {"readOnly": ("readOnly", "readOnlyHint", "read_only_hint"),
              "destructive": ("destructive", "destructiveHint", "destructive_hint"),
              "openWorld": ("openWorld", "openWorldHint", "open_world_hint")}


def _hints(raw: Any) -> dict:
    out: dict = {}
    if not isinstance(raw, Mapping):
        return out
    for key, names in _HINT_KEYS.items():
        for n in names:
            if isinstance(raw.get(n), bool):
                out[key] = raw[n]
                break
    return out


def record_status(servers: Iterable[Any],
                  configs: Optional[Mapping[str, Any]] = None) -> int:
    """Keep the annotations of every connected server in *servers* (the ``mcpServers`` list
    of ``get_mcp_status()``), under the fingerprint of the config it runs with, replacing
    what was kept for that config before. *configs*: the session's MCP server configs by
    name (what SwarmAI started; preferred over the config the status reports). A tool is
    kept under ``mcp__<its server>__<its name>`` whatever name it reports, so one server
    can never write another's record. Returns how many tools were recorded. The backend
    is this store's only writer."""
    fresh: dict[str, dict] = {}
    for server in servers or ():
        if not isinstance(server, Mapping) or server.get("status") != "connected":
            continue
        name = server.get("name")
        tools = server.get("tools")
        if not isinstance(name, str) or not name or not isinstance(tools, list):
            continue
        cfg = (configs or {}).get(name)
        ident = server_identity(name, cfg if cfg is not None else server.get("config"))
        if ident is None:
            continue
        norm = normalize(name)
        kept: dict[str, dict] = {}
        for tool in tools:
            tname = tool.get("name") if isinstance(tool, Mapping) else None
            if isinstance(tname, str) and tname:
                kept[f"mcp__{norm}__{normalize(tname)}"] = _hints(tool.get("annotations"))
        fresh[ident["fp"]] = {"server": norm, "local": ident["local"], "tools": kept}
    if not fresh:
        return 0
    path = annotations_path()
    with _WRITE_LOCK:
        current = _read_json(path)
        now = dict(current.get("servers") or {}) if isinstance(current, dict) else {}
        merged = {**now, **fresh}
        if merged != now:
            _write_json(path, {"version": 2, "servers": merged})
    return sum(len(v["tools"]) for v in fresh.values())


def annotations_for(tool_name: str, fp: Optional[str]) -> Optional[Annotations]:
    """The annotations last recorded for *tool_name* from the server whose config has the
    fingerprint *fp*, None when none was recorded (or *fp* is None)."""
    parts = split_tool_name(tool_name)
    if not fp or parts is None:
        return None
    raw = _read_json(annotations_path())
    entry = (raw.get("servers") or {}).get(fp) if isinstance(raw, dict) else None
    if not isinstance(entry, dict) or entry.get("server") != parts[0]:
        return None
    hints = (entry.get("tools") or {}).get(tool_name)
    if not isinstance(hints, dict):
        return None
    return Annotations(_hints(hints), entry.get("local") is True)


# ── 4. the person's remembered answers ───────────────────────────────────────────────

def remembered(tool_name: str, fp: Optional[str], started: Optional[str] = None) -> bool:
    """The person answered "approve and remember" for *tool_name* of the server whose
    config has the fingerprint *fp*. On the person's private SSH machine Hive, an answer
    the Host synced (core/host_sync, read-only there) counts too, only for the very entry
    the alignment wrote from the machine's own config, still at the pin the Host took at
    the name's first sync (core/mcp_alignment ``aligned_started``, core/host_sync
    ``credited``: a late pin gets nothing): *fp* and *started* (``started_digest`` of the
    config the session started, environment included) must both be that entry's, so an
    entry of another layer or another environment under the same name gets nothing,
    whoever wrote it."""
    if not fp:
        return False
    raw = _read_json(answers_path())
    entry = (raw.get("tools") or {}).get(tool_name) if isinstance(raw, dict) else None
    if isinstance(entry, dict) and entry.get("answer") == "approve" and entry.get("fp") == fp:
        return True
    return bool(started) and _synced_answer(tool_name, fp, started)


def _synced_answer(tool_name: str, fp: str, started: str) -> bool:
    """The Host's synced answer for *tool_name*, on a Hive that received one, for the
    aligned entry whose started config has fingerprint *fp* and digest *started*."""
    try:
        from core import host_sync, mcp_alignment
        if tool_name not in host_sync.mcp_answers():
            return False
        parts = split_tool_name(tool_name)
        return parts is not None and mcp_alignment.aligned_started(
            parts[0], host_sync.mcp_names(), host_sync.credited()) == (fp, started)
    except Exception as exc:  # noqa: BLE001 — an unreadable sync counts no answer
        logger.warning("mcp_declarations: the synced answers cannot be read (%s)",
                       type(exc).__name__)
        return False


def remember(tool_name: str, *, fp: Optional[str], decided_by: str) -> None:
    """Record the person's "approve and remember" for *tool_name* of the server with the
    fingerprint *fp*. *decided_by* must be ``person`` (the decision came through the
    person-only route); anything else, a missing *fp* or a name that is not an MCP tool is
    a ValueError, so no other path can write an answer."""
    if decided_by != "person":
        raise ValueError(f"only the person's answer is remembered, not {decided_by!r}")
    if split_tool_name(tool_name) is None:
        raise ValueError(f"not an MCP tool: {tool_name!r}")
    if not isinstance(fp, str) or not fp:
        raise ValueError("an answer is remembered only for a known server")
    path = answers_path()
    with _WRITE_LOCK:
        current = _read_json(path)
        tools = dict(current.get("tools") or {}) if isinstance(current, dict) else {}
        tools[tool_name] = {"answer": "approve", "fp": fp,
                            "at": datetime.now(timezone.utc).isoformat(timespec="seconds")}
        _write_json(path, {"version": 1, "tools": tools})
