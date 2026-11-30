"""``python-backend api``: a skill's or job's call to the local daemon's HTTP API.

Usage::

    "$SWARM_BACKEND_BIN" api <METHOD> <path> [--json '<json>' | --json-file <file|->]
                             [--query k=v ...]

The daemon refuses a write that carries no caller credential (``middleware/caller_identity.py``).
An agent session's or job's processes hold theirs in the environment (``SWARM_CALLER_KEY``),
never on a command line; this command adds it as the header (``core.caller_identity.client_headers``),
so a skill never builds the header itself and the key never appears in a process list, a
log or this command's output.

Rules: ``METHOD`` is one of GET/POST/PUT/PATCH/DELETE; ``path`` starts with ``/api/`` (or
is ``/health``) and names no scheme or host: the target is always
``http://127.0.0.1:<port>``, port = env ``SWARM_BACKEND_PORT``, else ``SWARMAI_PORT``, else
``<data dir>/backend.json`` ``"port"``, else 18321. No proxy. Prints a 2xx response body to
stdout; exit 0 on 2xx, 1 on another status (``HTTP <status>: <detail>`` on stderr;
redirects are not followed), 2 when the daemon cannot be reached, 64 on a usage error.

Import-light on purpose (stdlib + ``core.caller_identity``): it runs as a CLI subcommand.

Public: ``main(argv)``, ``resolve_port(env)``, ``METHODS``, ``DEFAULT_PORT``.
"""
from __future__ import annotations

import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Mapping, Optional

METHODS = ("GET", "POST", "PUT", "PATCH", "DELETE")
DEFAULT_PORT = 18321
TIMEOUT_S = 120  # hang guard: no daemon route takes minutes to answer

USAGE = (
    "usage: python-backend api <METHOD> <path> [--json '<json>' | --json-file <file|->] "
    "[--query k=v ...]\n"
    "  METHOD: GET POST PUT PATCH DELETE; path: /api/... or /health (no scheme or host)\n"
)


def _port(value: object) -> Optional[int]:
    try:
        port = int(str(value).strip())
    except (TypeError, ValueError):
        return None
    return port if 0 < port < 65536 else None


def resolve_port(env: Optional[Mapping[str, str]] = None) -> int:
    """The daemon's port: ``SWARM_BACKEND_PORT``, else ``SWARMAI_PORT`` (from *env*), else
    ``<data dir>/backend.json`` ``port`` (``config.get_app_data_dir``), else
    :data:`DEFAULT_PORT`."""
    env = os.environ if env is None else env
    for name in ("SWARM_BACKEND_PORT", "SWARMAI_PORT"):
        port = _port(env.get(name)) if env.get(name) else None
        if port:
            return port
    try:
        from config import get_app_data_dir   # the one resolver of the data dir
        info = json.loads((get_app_data_dir() / "backend.json").read_text(encoding="utf-8"))
        port = _port(info.get("port")) if isinstance(info, dict) else None
        if port:
            return port
    except (OSError, ValueError):
        pass
    return DEFAULT_PORT


def _check_path(path: str) -> Optional[str]:
    """Why ``path`` is refused, or None. Only a local path under /api/ (or /health)."""
    if not path.startswith("/") or path.startswith("//"):
        return "the path must start with /api/ (no scheme or host)"
    parts = urllib.parse.urlsplit(path)
    if parts.scheme or parts.netloc:
        return "the path must not name a scheme or host"
    if "\\" in path or any(ord(c) < 0x21 for c in path):
        return "the path contains a backslash, a space or a control character"
    if parts.query or parts.fragment:
        return "pass query parameters with --query k=v"
    if path != "/health" and not path.startswith("/api/"):
        return "the path must start with /api/ (or be /health)"
    if any(seg in (".", "..") for seg in parts.path.split("/")):
        return "the path must not contain . or .. segments"
    return None


def _parse(argv: "list[str]"):
    """(method, path, body bytes or None, query pairs) or a usage error string."""
    if len(argv) < 2:
        return "a METHOD and a path are required"
    method, path, rest = argv[0].upper(), argv[1], list(argv[2:])
    if method not in METHODS:
        return f"unknown METHOD {argv[0]!r} (one of {' '.join(METHODS)})"
    why = _check_path(path)
    if why:
        return why
    body: Optional[bytes] = None
    query: "list[tuple[str, str]]" = []
    i = 0
    while i < len(rest):
        flag = rest[i]
        if flag in ("--json", "--json-file", "--query"):
            if i + 1 >= len(rest):
                return f"{flag} needs a value"
            value = rest[i + 1]
            i += 2
        else:
            return f"unknown argument {flag!r}"
        if flag == "--query":
            if "=" not in value or value.startswith("="):
                return f"--query takes k=v, got {value!r}"
            k, v = value.split("=", 1)
            query.append((k, v))
            continue
        if body is not None:
            return "give one body: --json or --json-file"
        if flag == "--json":
            text = value
        else:
            try:
                text = sys.stdin.read() if value == "-" else Path(value).read_text(encoding="utf-8")
            except OSError as exc:
                return f"cannot read {value}: {exc.strerror or exc}"
        try:
            json.loads(text)
        except ValueError as exc:
            return f"the body is not valid JSON ({exc})"
        body = text.encode("utf-8")
    return method, path, body, query


def _detail(raw: bytes, fallback: str) -> str:
    try:
        data = json.loads(raw or b"{}")
    except ValueError:
        text = raw.decode("utf-8", "replace").strip()
        return text[:500] or fallback
    if isinstance(data, dict):
        for name in ("detail", "message", "error"):
            value = data.get(name)
            if value:
                return value if isinstance(value, str) else json.dumps(value)[:500]
    return fallback


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """Never follow a redirect: it would carry the caller key to another URL."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):  # noqa: D401
        return None


def main(argv: "list[str]") -> int:
    """Run one call; see the module docstring for the exit codes."""
    argv = list(argv)
    if argv and argv[0] in ("-h", "--help", "help"):
        sys.stdout.write(USAGE)
        return 0
    parsed = _parse(argv)
    if isinstance(parsed, str):
        sys.stderr.write(f"api: {parsed}\n{USAGE}")
        return 64
    method, path, body, query = parsed
    from core.caller_identity import client_headers

    port = resolve_port()
    url = f"http://127.0.0.1:{port}{path}"
    if query:
        url += "?" + urllib.parse.urlencode(query)
    headers = dict(client_headers())
    if body is not None:
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=body, method=method, headers=headers)
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect())
    try:
        with opener.open(req, timeout=TIMEOUT_S) as resp:
            status, raw = resp.status, resp.read()
    except urllib.error.HTTPError as exc:
        try:
            raw = exc.read() or b""
        except OSError:
            raw = b""
        sys.stderr.write(f"HTTP {exc.code}: {_detail(raw, str(exc.reason))}\n")
        return 1
    except (urllib.error.URLError, OSError) as exc:
        reason = getattr(exc, "reason", exc)
        sys.stderr.write(f"api: cannot reach the daemon on 127.0.0.1:{port} ({reason})\n")
        return 2
    sys.stdout.write(raw.decode("utf-8", "replace"))
    sys.stdout.flush()
    if 200 <= status < 300:
        return 0
    sys.stderr.write(f"HTTP {status}: {_detail(raw, 'unexpected status')}\n")
    return 1
