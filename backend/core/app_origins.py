"""The App's own browser origins: one list for CORS and for the Origin guard.

Why one list: CORS decides which pages may READ the daemon's answers; the Origin guard
(``middleware/origin_guard.py``) decides which pages may make it CHANGE anything. Two
lists drift, and a page the guard trusts but CORS does not (or the reverse) is either a
hole or a broken App. ``backend/main.py`` computes this once and hands the same value to
both middlewares.

What is in it:
* ``configured`` — ``settings.cors_origins``: the Tauri webview's origins by default
  (``tauri://localhost`` on macOS/Linux, ``http(s)://tauri.localhost`` on Windows), or
  what ``CORS_ORIGINS`` sets (the Feature Map replay sets its own UI's origin).
* ``DEV_ORIGINS`` — the Vite dev server (``devUrl`` in tauri.conf.json, port 1420) and the
  usual dev ports, only in dev mode (``dev_mode``), and dropped from ``configured`` out of
  it. In production any process that holds one of those ports would otherwise be treated
  as the App.
* ``https://<HIVE_DOMAIN>`` when that variable is set.

Not in it, on purpose: the daemon's own origin (``http://127.0.0.1:<port>``) and the
content-origin listener's (port + 1, ``core/content_origin.py``): both serve pages an
agent wrote. ``null`` is never an App origin (sandboxed frames and ``file://`` pages
send it); the guard refuses it even when configured.

Public: ``DEV_ORIGINS``, ``dev_mode``, ``app_origins``.
"""
from __future__ import annotations

import os
from typing import Iterable, Mapping

#: browser origins of the dev UIs; trusted only in dev mode
DEV_ORIGINS: "tuple[str, ...]" = (
    "http://localhost:1420",   # Vite dev server = Tauri devUrl (npm run dev:full / tauri dev)
    "http://127.0.0.1:1420",
    "http://localhost:5173",   # Vite default
    "http://127.0.0.1:5173",
    "http://localhost:3000",   # CRA default
    "http://127.0.0.1:3000",
)


def dev_mode(debug: bool, env: "Mapping[str, str] | None" = None) -> bool:
    """True when the backend runs for development: ``SWARMAI_DEV_ORIGINS=1`` (set by
    ``desktop/scripts/dev-with-backend.sh``, ``npm run dev:full``; it changes nothing
    else), ``SWARMAI_MODE=dev`` (``./dev.sh``) or ``settings.debug`` (env ``DEBUG``)."""
    env = os.environ if env is None else env
    return (bool(debug) or env.get("SWARMAI_MODE") == "dev"
            or env.get("SWARMAI_DEV_ORIGINS") == "1")


def app_origins(configured: Iterable[str], *, dev: bool, hive_domain: str) -> "tuple[str, ...]":
    """The App's origins, in a stable order without duplicates (see the module docstring).

    Out of dev mode a dev origin is dropped even when ``configured`` names it: a
    ``backend/.env`` copied from an older ``.env.example`` set
    ``CORS_ORIGINS=["http://localhost:1420", ...]``, which would keep trusting whatever
    holds port 1420."""
    out: list[str] = []
    if not dev:
        dev_set = {o.rstrip("/").lower() for o in DEV_ORIGINS}
        configured = [o for o in configured if o.strip().rstrip("/").lower() not in dev_set]
    extra = list(DEV_ORIGINS) if dev else []
    domain = (hive_domain or "").strip()
    if domain:
        # HTTPS only: CloudFront terminates TLS; plain HTTP never reaches a Hive's UI
        extra.append(f"https://{domain}")
    for origin in [*configured, *extra]:
        if origin not in out:
            out.append(origin)
    return tuple(out)
