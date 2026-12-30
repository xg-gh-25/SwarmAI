"""The publishing Bot from a chat (docs/design/2026-12-29-publishing-bot.md): read a note,
change its words, and see or add topics, over the daemon's ``/api/social`` routes.

    "$SWARM_BACKEND_BIN" py -m bot_plugins.publishing.cli note show <note id>
    "$SWARM_BACKEND_BIN" py -m bot_plugins.publishing.cli note edit <note id> --file <json|-> --edited-at <the note's edited_at, or none>
    "$SWARM_BACKEND_BIN" py -m bot_plugins.publishing.cli topics
    "$SWARM_BACKEND_BIN" py -m bot_plugins.publishing.cli topic add --file <json|->

``note edit`` takes ``{"title"?, "body"?, "tags"?, "cards"?}``; new cards are drawn again.
``--edited-at`` is the value ``note show`` printed: when the note was changed since, nothing is
written and the note has to be read again. ``topic add`` takes ``{"line", "title", "claim",
"sources"}``; the lines are in what ``topics`` prints, a source is ``<source id>:<path in its
folder>``. Every other change is the person's, on the Bot's page. ``--platform`` names the
platform when there is more than one.

Prints JSON, without the readers' comments: they are strangers' text, and the page shows them.
Exit 0; 1 when the daemon refuses (its reason on stderr), 2 when it does not answer, 64 on a
usage error.
"""
from __future__ import annotations

import argparse
import json
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Optional

class Unreachable(Exception):
    """No answer from the backend."""


TIMEOUT_S = 300     # a hang guard: an edit with new cards waits for the browser that draws them


def _call(method: str, path: str, body: Optional[dict] = None) -> Any:
    from core.caller_identity import client_headers
    from core.daemon_api import resolve_port
    data = None if body is None else json.dumps(body).encode("utf-8")
    req = urllib.request.Request(f"http://127.0.0.1:{resolve_port()}/api/social/{path}", data=data, method=method,
                                 headers={"Content-Type": "application/json", **client_headers()})
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(req, timeout=TIMEOUT_S) as resp:
            return json.loads(resp.read())
    except urllib.error.HTTPError:
        raise
    except OSError as exc:      # also a time out while it answers: what was asked may be done
        raise Unreachable(getattr(exc, "reason", None) or exc) from None


def _ours(answer: dict) -> dict:
    """A note or topic without what readers wrote (strangers' text is no part of a chat) and
    without the key of its pictures."""
    return {k: v for k, v in answer.items() if k not in ("comments", "question", "media")}


def _json(file: str) -> dict:
    value = json.loads(sys.stdin.read() if file == "-" else Path(file).read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ValueError("the file holds no JSON object")
    return value


def _parser() -> argparse.ArgumentParser:
    from bot_plugins.publishing.platforms import PLATFORMS
    ap = argparse.ArgumentParser(prog="bot_plugins.publishing.cli")
    ap.add_argument("--platform", choices=sorted(PLATFORMS), default=next(iter(PLATFORMS)))
    what = ap.add_subparsers(dest="what", required=True)
    note = what.add_parser("note").add_subparsers(dest="do", required=True)
    note.add_parser("show").add_argument("id")
    edit = note.add_parser("edit")
    edit.add_argument("id")
    edit.add_argument("--file", required=True)
    edit.add_argument("--edited-at", required=True)
    topic = what.add_parser("topic").add_subparsers(dest="do", required=True)
    topic.add_parser("add").add_argument("--file", required=True)
    what.add_parser("topics")
    return ap


def _run(a: argparse.Namespace) -> Any:
    if a.what == "topics":
        got = _call("GET", a.platform)
        return {"lines": (got["settings"] or {}).get("lines", []), "topics": [_ours(t) for t in got["topics"]]}
    if a.what == "topic":
        return _ours(_call("POST", f"{a.platform}/topics", _json(a.file)))
    path = f"{a.platform}/notes/{urllib.parse.quote(a.id, safe='')}"
    if a.do == "show":
        return _ours(_call("GET", path))
    seen = None if a.edited_at in ("none", "null", "") else a.edited_at
    return _ours(_call("PUT", path, {**_json(a.file), "edited_at": seen}))


def main(argv: Optional[list[str]] = None) -> int:
    try:
        a = _parser().parse_args(argv)
    except SystemExit as exc:
        return 64 if exc.code else 0
    try:
        print(json.dumps(_run(a), ensure_ascii=False, indent=1))
        return 0
    except urllib.error.HTTPError as exc:
        print(f"HTTP {exc.code}: {exc.read().decode('utf-8', 'replace')[:2000]}", file=sys.stderr)
        return 1
    except Unreachable as exc:
        print(f"no answer from SwarmAI's backend ({exc}); read it again before you repeat a change", file=sys.stderr)
        return 2
    except (OSError, ValueError) as exc:
        print(f"the file cannot be used: {exc}", file=sys.stderr)
        return 64


if __name__ == "__main__":
    sys.exit(main())
