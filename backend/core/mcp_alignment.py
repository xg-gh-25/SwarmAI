"""mcp_alignment — a private SSH machine Hive gets the same MCP servers as the Host, by name
(design docs/design/2026-12-18-ssh-hive-parity.md G1, D2).

A session loads only the MCP servers in its workspace's ``.claude/mcps/`` list
(core/mcp_config_loader, ``strict_mcp_config``); the machine's own Claude Code config is
never read by a session. The Host's entries cannot be copied: their command lines are the
Host's (another operating system's paths). What is the same on both sides is the name. So:

- **Host** (``host_servers``): the names of the MCP servers enabled on the Host (its
  ``.claude/mcps/`` layers, every tier), each with the fingerprint of the Host's config
  (core/mcp_declarations ``fingerprint``, a hash: never a command line, an argument or an
  environment value). Only names and fingerprints leave the Host, and only to a Hive that
  receives the person's settings (core/host_sync).
- **Hive** (``align``): for each name, the entry of the same name in the machine user's
  own Claude Code user-level config (``~/.claude.json``, top-level ``mcpServers``, the
  public Claude Code format: ``{"<name>": {"type"?, "command", "args", "env"}}`` or
  ``{"type": "http" | "sse", "url"}``) is written into the Hive workspace's dev layer
  (``mcp-dev.json``) with tier ``always``: nobody clicks Enable on a Hive. Each written
  entry carries ``"source": "host-aligned"``; an entry of that source the Host no longer
  names is removed, every other entry of the list is left as it is (an entry of the
  Hive's own under the same name stays and is reported as ``kept``). A name the machine
  has no entry for is ``missing``; an entry that cannot be used here (not the format, an
  http server that needs headers the list cannot carry, an environment value pointing at
  SwarmAI's database) is ``unusable`` with why. Nothing is guessed: no other file, no
  similar name, no install tool, no program or company is recognised.
- **Remembered answers** (``aligned_fingerprint``): the person's "approve and remember"
  answers count for a server of the same fingerprint only (core/mcp_declarations). On such
  a Hive, an answer the Host synced for a tool of an aligned server counts for the
  entry the alignment writes from this machine's config, and only when the server a
  session started under that name is exactly that entry, environment included
  (``aligned_started``: an entry of another layer or environment under the same name gets
  nothing, whoever wrote it, so no MCP list needs a deny rule of its own), and as long as
  that entry, its environment included (``entry_digest``), is the one the Host pinned for
  this machine at the name's first sync (core/host_sync ``pins_for``: the first hash the
  Hive reported, kept in the Host's own data and sent with the settings; the callers pass
  ``host_sync.credited``). A name the machine had no entry for at its first sync is
  ``NOT_PINNED`` until the first sync that reads the machine's entry for it; the Host then
  pins it *late*, and the alignment writes it (``host_sync.pinned`` holds first and late
  pins) but it is credited with no synced answer or override: it may have been planted by
  a task there under a name the Host enables (its tools are decided as any unpinned
  server's). An entry changed on the machine afterwards (by a task there, say) is
  neither written by a later alignment nor credited with an answer (``CHANGED``); it is
  pinned again only after the Host withdraws the person's settings and sends them anew
  (the person turns the machine's private-network setting off and on). (The Host sends
  only the answers whose server still has the fingerprint they were given for.)

The machine's config is the person's own file, read as data: its shape is checked and
nothing of it is logged but names. The Hive's dev layer is written atomically with mode
0600 (its environment values may hold tokens, as they do in the machine's own config).

Public: ``SOURCE``, ``USER_CONFIG``, ``ERRORS``, ``CHANGED``, ``NOT_PINNED``, ``user_config_path``,
``host_servers``, ``machine_servers``, ``entry_for``, ``entry_digest``, ``snapshot``,
``align``, ``status``, ``layer_error``, ``aligned_fingerprint``, ``aligned_started``.
"""
from __future__ import annotations

import json
import logging
import os
import re
import tempfile
from pathlib import Path
from typing import Any, Iterable, Mapping, Optional

logger = logging.getLogger(__name__)

#: the ``source`` of an entry this module wrote into the Hive's dev layer
SOURCE = "host-aligned"
#: the Claude Code user-level config, in the home of the user the daemon runs as
USER_CONFIG = ".claude.json"

#: a server name as it may travel and be written (also the name the tool names carry)
NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
MAX_NAMES = 200
MAX_ARGS = 200
MAX_ENV = 200
MAX_TEXT = 4096
MAX_CONFIG_BYTES = 16 * 1024 * 1024
_URL_RE = re.compile(r"^https?://\S{1,2000}$")


def user_config_path() -> Path:
    return Path.home() / USER_CONFIG


# ── Host ─────────────────────────────────────────────────────────────────────

def host_servers(workspace: Path) -> dict[str, Optional[str]]:
    """``{name: fingerprint}`` of the MCP servers enabled in *workspace*'s MCP list (every
    tier), as a session would start them (core/mcp_config_loader). A name that does not
    travel (``NAME_RE``) is left out."""
    from core.mcp_config_loader import (add_mcp_server_to_dict, get_mcp_file_paths,
                                        merge_layers, read_layer)
    from core.exceptions import ValidationException
    from core.mcp_declarations import fingerprint
    from utils.mcp_validation import validate_config_entry
    catalog, dev = get_mcp_file_paths(Path(workspace))
    out: dict[str, Optional[str]] = {}
    servers: dict = {}
    for entry in merge_layers(read_layer(catalog, default_enabled=False),
                              read_layer(dev, default_enabled=True)):
        try:
            if validate_config_entry(entry):
                continue
        except (ValidationException, TypeError, AttributeError):
            continue                     # an env value aims at SwarmAI's db, or is no text
        add_mcp_server_to_dict(entry, servers, [], set(servers))
    for name, cfg in servers.items():
        if isinstance(name, str) and NAME_RE.fullmatch(name) and len(out) < MAX_NAMES:
            out[name] = fingerprint(cfg)
    return out


# ── Hive ─────────────────────────────────────────────────────────────────────

_CACHE: dict[str, tuple[tuple, dict]] = {}


def machine_servers(path: Optional[Path] = None, strict: bool = False) -> Optional[dict[str, Any]]:
    """The top-level ``mcpServers`` of the machine user's Claude Code config (cached per
    mtime and size); ``{}`` when the file is missing, has no servers, or cannot be read
    (too large, being rewritten, not that format). With *strict*, None when it is missing
    or cannot be read: a config that is not there or could not be read is not a config
    without servers (the Host pins nothing from it, core/host_sync)."""
    p = Path(path) if path is not None else user_config_path()
    try:
        st = os.stat(p)
    except OSError:
        return None if strict else {}
    key = (st.st_mtime_ns, st.st_size)
    hit = _CACHE.get(str(p))
    if hit is None or hit[0] != key:
        servers: Optional[dict] = None
        if st.st_size <= MAX_CONFIG_BYTES:
            try:
                raw = json.loads(p.read_text(encoding="utf-8"))
            except (OSError, ValueError, UnicodeDecodeError):
                logger.warning("mcp_alignment: the machine's %s cannot be read as JSON", USER_CONFIG)
                raw = None
            if isinstance(raw, dict):
                got = raw.get("mcpServers", {})
                servers = got if isinstance(got, dict) else None
        _CACHE[str(p)] = hit = (key, servers)
    if hit[1] is None:
        return None if strict else {}
    return hit[1]


def _texts(value: Any, limit: int) -> Optional[list[str]]:
    if not isinstance(value, list) or len(value) > limit:
        return None
    if not all(isinstance(v, str) and len(v) <= MAX_TEXT and "\0" not in v for v in value):
        return None
    return list(value)


def entry_for(name: str, cfg: Any) -> tuple[Optional[dict], Optional[str]]:
    """(the MCP list entry for the machine's server *name* with config *cfg*, None) or
    (None, why it cannot be used here)."""
    from core.exceptions import ValidationException
    from utils.mcp_validation import validate_config_entry
    if not isinstance(cfg, Mapping):
        return None, "its entry is not an object"
    kind = cfg.get("type") or ("stdio" if cfg.get("command") else None)
    if kind == "stdio":
        command = cfg.get("command")
        args = _texts(cfg.get("args", []) or [], MAX_ARGS)
        env = cfg.get("env", {}) or {}
        if not isinstance(command, str) or not command.strip() or len(command) > MAX_TEXT \
                or "\0" in command:
            return None, "its command is not a program"
        if args is None:
            return None, "its args are not a list of strings"
        if not isinstance(env, Mapping) or len(env) > MAX_ENV or not all(
                isinstance(k, str) and isinstance(v, str) and len(v) <= MAX_TEXT
                for k, v in env.items()):
            return None, "its env is not a table of strings"
        config: dict = {"command": command, "args": args}
        if env:
            config["env"] = dict(env)
    elif kind in ("http", "sse"):
        url = cfg.get("url")
        if not isinstance(url, str) or not _URL_RE.fullmatch(url):
            return None, "its url is not an http(s) address"
        if cfg.get("headers"):
            return None, "it needs request headers, which the Hive's MCP list does not carry"
        config = {"url": url}
    else:
        return None, "its type is not stdio, http or sse"
    entry = {"id": name, "name": name, "connection_type": kind, "config": config,
             "enabled": True, "tier": "always", "source": SOURCE,
             "description": "the machine's own server of the name the Host enables"}
    try:
        errors = validate_config_entry(entry)
    except ValidationException:
        return None, "an environment value points at SwarmAI's own database"
    if errors:
        return None, "; ".join(str(e) for e in errors)[:200]
    return entry, None


#: why an alignment wrote nothing at all (the only error texts that travel to the Host)
ERRORS = ("the Hive's mcp-dev.json is not a JSON list; it was left alone",
          "the Hive's MCP list could not be written")
#: why a machine entry changed since the Host pinned it is not taken
CHANGED = "its entry on this machine changed since the last sync from the Host"
#: why an entry of a name the Host pinned as absent (or not at all) is not taken yet
NOT_PINNED = ("it was not on this machine at the last sync from the Host; it is aligned at the "
              "next sync that reads it here, without the person's remembered answers or "
              "overrides, as it was added after the name's first sync")


def _fp_of(name: str, entry: dict) -> Optional[str]:
    """The fingerprint of *entry* as a session starts it (core/mcp_declarations)."""
    from core.mcp_config_loader import add_mcp_server_to_dict
    from core.mcp_declarations import fingerprint
    built: dict = {}
    add_mcp_server_to_dict(entry, built, [], set())
    return fingerprint(built.get(name))


#: the per-install key ``entry_digest`` is keyed with, in the daemon's data dir (0600)
HMAC_FILE = "host-sync-hmac"
_SECRET: dict[str, bytes] = {}


def _secret_path() -> Path:
    from config import get_app_data_dir
    return Path(get_app_data_dir()) / HMAC_FILE


def _install_secret() -> Optional[bytes]:
    """This install's own random key (32 bytes, mode 0600), so the hashes the Hive reports
    and the Host keeps (``entry_digest``) say nothing about the environment values they
    cover to whoever reads them where they are kept. None while it has not been made: it is
    made only by ``snapshot`` (``_make_secret``), what the Host pins from, so the paths that
    compare an entry with its pin (a gate's, ``aligned_started``) never write a file."""
    path = _secret_path()
    hit = _SECRET.get(str(path))
    if hit is not None:
        return hit
    try:
        key = path.read_bytes()
    except FileNotFoundError:
        return None
    if len(key) != 32:
        raise OSError("the install's key is not a 32-byte file; it is not replaced")
    _SECRET[str(path)] = key
    return key


def _make_secret() -> bytes:
    """``_install_secret``, made first when there is none (``O_EXCL``: one made by another
    thread meanwhile is the one that counts)."""
    import secrets
    key = _install_secret()
    if key is not None:
        return key
    path = _secret_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        fd = os.open(str(path), os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0), 0o600)
    except FileExistsError:
        pass
    else:
        try:
            os.write(fd, secrets.token_bytes(32))
        finally:
            os.close(fd)
    key = _install_secret()
    if key is None:
        raise OSError("the install's key could not be made")
    return key


def entry_digest(entry: Mapping[str, Any], key: Optional[bytes] = None) -> Optional[str]:
    """A keyed hash (HMAC-SHA256 with this install's own key, ``_install_secret``, or
    *key*) of everything an aligned entry starts: its transport, command, arguments,
    environment (names and values: an added ``NODE_OPTIONS`` or ``LD_PRELOAD`` runs code)
    and URL. What ``snapshot`` pins (the fingerprint core/mcp_declarations keeps leaves the
    environment out, so a rotated token keeps a server the same; a pin must not). Computed
    on the Hive only: the Host keeps and compares these values, never recomputes one. None
    while this install has no key (nothing was pinned from it: no entry is at a pin)."""
    import hashlib
    import hmac
    key = key if key is not None else _install_secret()
    if key is None:
        return None
    what = {"type": entry.get("connection_type"), "config": entry.get("config")}
    return hmac.new(key, json.dumps(what, sort_keys=True, default=str).encode("utf-8"),
                    hashlib.sha256).hexdigest()


def _at_pin(name: str, entry: Mapping[str, Any], pinned: Mapping[str, Optional[str]]) -> bool:
    """*entry* is the one the Host pinned for *name* (``entry_digest`` equals its pin; an
    entry with no pin, or an install with no key, is at none)."""
    want = pinned.get(name)
    return want is not None and entry_digest(entry) == want


def _plan(names: Iterable[str], servers: Mapping[str, Any],
          pinned: Optional[Mapping[str, Optional[str]]] = None) -> tuple[dict, list, dict]:
    """(``{name: entry}`` to write, missing names, ``{name: why}`` unusable). With
    *pinned* (``{name: entry_digest}``, core/host_sync ``pinned``), an entry that is not the
    pinned one is unusable (``CHANGED``)."""
    entries: dict[str, dict] = {}
    missing: list[str] = []
    unusable: dict[str, str] = {}
    for name in names:
        if not isinstance(name, str) or not NAME_RE.fullmatch(name) or name in entries:
            continue
        if name not in servers:
            missing.append(name)
            continue
        entry, why = entry_for(name, servers[name])
        if entry is None:
            unusable[name] = why or "it cannot be used"
        elif pinned is not None and pinned.get(name) is None:
            unusable[name] = NOT_PINNED
        elif pinned is not None and not _at_pin(name, entry, pinned):
            unusable[name] = CHANGED
        else:
            entries[name] = entry
    return entries, missing, unusable


def snapshot(names: Iterable[str], config_path: Optional[Path] = None) -> dict[str, Optional[str]]:
    """``{name: entry_digest of the machine's usable entry, or None}`` for *names* now:
    what the Hive reports and the Host pins (core/host_sync ``machine_entries``)."""
    servers = machine_servers(config_path)
    key = _make_secret()
    out: dict[str, Optional[str]] = {}
    for name in names:
        if not isinstance(name, str) or not NAME_RE.fullmatch(name):
            continue
        entry, _why = entry_for(name, servers[name]) if name in servers else (None, None)
        out[name] = entry_digest(entry, key) if entry is not None else None
    return out


def layer_error(workspace: Path) -> Optional[str]:
    """One of ``ERRORS`` when *workspace*'s dev layer cannot be aligned into, else None."""
    from core.mcp_config_loader import get_mcp_file_paths
    _catalog, dev = get_mcp_file_paths(Path(workspace))
    if not dev.exists():
        parent = next((p for p in (dev.parent, *dev.parent.parents) if p.exists()), None)
        return None if parent is not None and os.access(parent, os.W_OK) else ERRORS[1]
    try:
        current = json.loads(dev.read_text(encoding="utf-8"))
    except (OSError, ValueError, UnicodeDecodeError):
        current = None
    if not isinstance(current, list):
        return ERRORS[0]
    return None if os.access(dev.parent, os.W_OK) else ERRORS[1]


def _write_layer(path: Path, entries: list) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=f".{path.name}.", dir=str(path.parent))
    try:
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(entries, fh, indent=2, ensure_ascii=False)
            fh.write("\n")
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def align(workspace: Path, names: Iterable[str], config_path: Optional[Path] = None,
          pinned: Optional[Mapping[str, Optional[str]]] = None) -> dict:
    """Write the machine's servers of *names* into *workspace*'s dev layer (module doc);
    ``{"aligned", "missing", "unusable", "kept"}`` (names; ``unusable``: name → why). With
    *pinned*, only an entry unchanged since the install is written. A dev layer that is not
    a JSON list is left alone (``error``), so nothing of the Hive's own is lost."""
    from core.mcp_config_loader import get_mcp_file_paths
    names = list(dict.fromkeys(n for n in names if isinstance(n, str)))[:MAX_NAMES]
    entries, missing, unusable = _plan(names, machine_servers(config_path), pinned)
    _catalog, dev = get_mcp_file_paths(Path(workspace))
    current: list = []
    if dev.exists():
        try:
            current = json.loads(dev.read_text(encoding="utf-8"))
        except (OSError, ValueError, UnicodeDecodeError):
            current = None
        if not isinstance(current, list):
            return {"aligned": [], "missing": missing, "unusable": unusable, "kept": [],
                    "error": ERRORS[0]}
    own = [e for e in current if not (isinstance(e, dict) and e.get("source") == SOURCE)]
    taken = {v for e in own if isinstance(e, dict) for v in (e.get("id"), e.get("name")) if v}
    kept = sorted(n for n in entries if n in taken)
    new = own + [entries[n] for n in entries if n not in taken]
    if new != current:
        _write_layer(dev, new)
    aligned = sorted(n for n in entries if n not in taken)
    if aligned or missing or unusable:
        logger.info("mcp_alignment: %d aligned, %d not on this machine, %d unusable",
                    len(aligned), len(missing), len(unusable))
    return {"aligned": aligned, "missing": sorted(missing), "unusable": dict(sorted(unusable.items())),
            "kept": kept}


def status(names: Iterable[str], config_path: Optional[Path] = None,
           pinned: Optional[Mapping[str, Optional[str]]] = None) -> dict:
    """What ``align`` would find for *names* now, without writing anything:
    ``{"found", "missing", "unusable"}``."""
    entries, missing, unusable = _plan(list(names), machine_servers(config_path), pinned)
    return {"found": sorted(entries), "missing": sorted(missing),
            "unusable": dict(sorted(unusable.items()))}


def aligned_started(server: str, names: Iterable[str],
                    pinned: Mapping[str, Optional[str]],
                    config_path: Optional[Path] = None) -> Optional[tuple[str, str]]:
    """(``fingerprint``, ``started_digest``) of the config a session starts from the
    aligned entry of the Host's name whose tool-name form is *server*, while that entry is
    at its pin in *pinned* (``aligned_fingerprint``; the callers that credit answers pass
    the first pins only, core/host_sync ``credited``); None otherwise. A session's server under that
    name gets the person's synced answers only when its own pair is this one
    (core/mcp_declarations ``remembered``)."""
    from core.mcp_config_loader import add_mcp_server_to_dict
    from core.mcp_declarations import fingerprint, normalize, started_digest
    names = list(names)
    if sum(1 for n in names if isinstance(n, str) and normalize(n) == server) > 1:
        return None                     # two Host names share this form: neither is credited
    servers = machine_servers(config_path)
    for name in names:
        if not isinstance(name, str) or normalize(name) != server or name not in servers:
            continue
        entry, _why = entry_for(name, servers[name])
        if entry is None or not _at_pin(name, entry, pinned):
            return None
        built: dict = {}
        add_mcp_server_to_dict(entry, built, [], set())
        fp, sd = fingerprint(built.get(name)), started_digest(built.get(name))
        return (fp, sd) if fp and sd else None
    return None


def aligned_fingerprint(server: str, names: Iterable[str],
                        pinned: Mapping[str, Optional[str]],
                        config_path: Optional[Path] = None) -> Optional[str]:
    """The fingerprint of the server this machine's config gives the Host's name whose
    tool-name form is *server* (core/mcp_declarations ``normalize``), as a session starts
    it, when it is still the one the install pinned (*pinned*); None when *server* is not
    one of *names*, the machine has no usable entry, or the entry changed since."""
    from core.mcp_declarations import normalize
    servers = machine_servers(config_path)
    for name in names:
        if not isinstance(name, str) or normalize(name) != server or name not in servers:
            continue
        entry, _why = entry_for(name, servers[name])
        if entry is None or not _at_pin(name, entry, pinned):
            return None
        return _fp_of(name, entry)
    return None
