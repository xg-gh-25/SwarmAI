"""The Social Bot from a chat (docs/design/2026-12-31-social-bot.md): read a post, change its words, see
or add topics, and ask the person for a change of the settings, over the daemon's ``/api/social`` routes.

    "$SWARM_BACKEND_BIN" py -m bot_plugins.social.cli note show <post id> --channel <channel>
    "$SWARM_BACKEND_BIN" py -m bot_plugins.social.cli note edit <post id> --channel <channel> --file <json|-> --edited-at <the post's edited_at, or none>
    "$SWARM_BACKEND_BIN" py -m bot_plugins.social.cli topics
    "$SWARM_BACKEND_BIN" py -m bot_plugins.social.cli topic add --file <json|->
    "$SWARM_BACKEND_BIN" py -m bot_plugins.social.cli settings show
    "$SWARM_BACKEND_BIN" py -m bot_plugins.social.cli settings change --file <json|->

``note edit`` takes ``{"title"?, "body"?, "tags"?, "cards"?, "posts"?}``, what its form has; new cards are drawn
again, and another field is refused. ``--edited-at`` is the value ``note show`` printed: when the post was changed
since, nothing is written and it has to be read again. ``topic add`` takes ``{"line", "title", "claim",
"sources"}``; the lines are in what ``topics`` prints, a source is ``<source id>:<path in its folder>``.

``settings change`` takes ``{"shared"?: {…}, "channels"?: {"<channel>": {…}}}`` with only the fields that change, named
as ``settings show`` prints them; a list (``lines``, ``sources``, ``banned``, ``links``, ``days``) is given whole; a line or
folder that stays keeps the ``id`` it is printed with, which is what makes a new name of a line a new name and not
another line. It writes nothing: it prints the one command that shows the person the change on a card and writes it, all of it or
nothing, once they approve. It is refused in a turn the person did not send. Every other change is the person's, on the
Bot's page.

Prints JSON, without the readers' comments: they are strangers' text, and the page shows them. Exit 0; 1 when the
daemon refuses (its reason on stderr), 2 when it does not answer, 64 on a usage error.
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
    req = urllib.request.Request(f"http://127.0.0.1:{resolve_port()}/api/social{path}", data=data, method=method,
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
    """A post or topic without what readers wrote (strangers' text is no part of a chat), without the key of its
    pictures and without the addresses, which are the person's to open."""
    return {k: v for k, v in answer.items() if k not in ("comments", "question", "media", "addresses")}


def _json(file: str) -> dict:
    value = json.loads(sys.stdin.read() if file == "-" else Path(file).read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ValueError("the file holds no JSON object")
    return value


def _parser() -> argparse.ArgumentParser:
    from bot_plugins.social.channels import CHANNELS
    ap = argparse.ArgumentParser(prog="bot_plugins.social.cli")
    what = ap.add_subparsers(dest="what", required=True)
    note = what.add_parser("note").add_subparsers(dest="do", required=True)
    show, edit = note.add_parser("show"), note.add_parser("edit")
    for one in (show, edit):
        one.add_argument("id")
        one.add_argument("--channel", choices=sorted(CHANNELS), required=True)
    edit.add_argument("--file", required=True)
    edit.add_argument("--edited-at", required=True)
    topic = what.add_parser("topic").add_subparsers(dest="do", required=True)
    topic.add_parser("add").add_argument("--file", required=True)
    what.add_parser("topics")
    settings = what.add_parser("settings").add_subparsers(dest="do", required=True)
    settings.add_parser("show")
    settings.add_parser("change").add_argument("--file", required=True)
    return ap


def _run(a: argparse.Namespace) -> Any:
    if a.what == "topics":
        got = _call("GET", "")
        return {"lines": (got["settings"] or {}).get("lines", []), "topics": [_ours(t) for t in got["topics"]]}
    if a.what == "settings":
        if a.do == "change":
            return _call("POST", "/settings/change", _json(a.file))
        got = _call("GET", "")
        return {"shared": got["settings"], "channels": {c["id"]: c["settings"] for c in got["channels"]}}
    if a.what == "topic":
        return _ours(_call("POST", "/topics", _json(a.file)))
    path = f"/{a.channel}/notes/{urllib.parse.quote(a.id, safe='')}"
    if a.do == "show":
        return _ours(_call("GET", path))
    seen = None if a.edited_at in ("none", "null", "") else a.edited_at
    return _ours(_call("PUT", path, {**_json(a.file), "edited_at": seen}))


def main(argv: Optional["list[str]"] = None) -> int:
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
