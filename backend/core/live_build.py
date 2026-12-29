"""What is live: the commit the running backend was built from, the one the app window was
built from, and whether a given commit is in them.

A landed change does nothing until the app is rebuilt and restarted, the backend and the
window can come from two builds (a build can deploy the backend alone), and a deployed build
does nothing until the restart. Each knows its own commit, so nobody compares file times:

- the backend reads its build identity once at start (core/build_identity ``current``);
- the window's build carries its commit (desktop/vite.config.ts ``__APP_BUILD__``) and sends
  it with every message (``ChatRequest.app_build``, ``note_window``);
- a build deployed over the running one is the bundle's record read again now
  (``build_identity.on_disk``).

``status()`` (in the daemon; ``GET /api/system/status`` ``build``) says all three;
``SwarmAI-Agent live [<commit> ...] [--repo <checkout>] [--json]`` (``main``) asks it and
compares each commit with git in a checkout of SwarmAI; ``landing_note`` is the line a
landing's result carries when the repository it landed in is the one the app is built from.

A commit counts as in a build when it is an ancestor of the build's commit, or when a commit
with the same change is (one that was rebased before it landed). Which part a commit needs
follows from its files: ``desktop/`` the window, ``backend/`` (without its tests) and
``VERSION`` the backend; a commit that touches neither (docs, CI) needs no build.

CLI exit codes: 0 answered (live or not: read the answer), 2 the daemon cannot be reached or
no checkout holds the running commit, 64 a usage error.
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Optional

_COMMIT = re.compile(r"[0-9a-f]{40}")
GIT_TIMEOUT_S = 20      # hang guard: each is one short local read
DAEMON_TIMEOUT_S = 15   # hang guard: the status route answers at once

#: the commit the window that last sent a message was built from
_window: Optional[str] = None


def note_window(commit: Any) -> None:
    """Keep the build a window names. Anything but a full commit id is ignored (a window run
    by the dev server, an older one, a client that is no window)."""
    global _window
    if isinstance(commit, str) and _COMMIT.fullmatch(commit):
        _window = commit


def status() -> dict[str, Any]:
    """``{"version", "backend", "window", "waiting"}``: commits, or None where one is not
    known. ``waiting``: the commit of a build deployed over the running one, which starts
    with the next restart. Blocking (it may read files): call it off the loop."""
    from config import settings
    from core import build_identity
    running = build_identity.current() or {}
    deployed = build_identity.on_disk() or {}
    waiting = deployed.get("commit") if deployed.get("id") not in (None, running.get("id")) else None
    return {"version": running.get("version") or settings.app_version, "backend": running.get("commit"),
            "window": _window, "waiting": waiting}


def _git(repo: Path, *args: str) -> Optional[str]:
    try:
        p = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True,  # lifetime: a short local git command; starts no long-lived children
                           encoding="utf-8", errors="replace", timeout=GIT_TIMEOUT_S)
    except (OSError, subprocess.SubprocessError):
        return None
    return p.stdout if p.returncode == 0 else None


def _commit(repo: Path, name: Optional[str]) -> Optional[str]:
    if not name or name.startswith("-"):
        return None
    out = _git(repo, "rev-parse", "--verify", "--quiet", f"{name}^{{commit}}")
    return out.strip() if out else None


def _parts(repo: Path, commit: str) -> Optional[list[str]]:
    """The parts of the app *commit* changes: ``backend``, ``window``, both or none. A merge
    is judged by what it brought in against its first parent."""
    parent = _commit(repo, f"{commit}^1")
    against = [parent, commit] if parent else ["--root", "--no-commit-id", commit]
    out = _git(repo, "diff-tree", "-r", "--name-only", "-z", *against)
    if out is None:
        return None
    files = [f for f in out.split("\0") if f]
    backend = any(f == "VERSION" or (f.startswith("backend/") and not f.startswith("backend/tests/")) for f in files)
    window = any(f.startswith("desktop/") for f in files)
    return [name for name, touched in (("backend", backend), ("window", window)) if touched]


def _holds(repo: Path, build: str, commit: str) -> Optional[bool]:
    """Whether the build made from *build* has *commit*'s change; None when git cannot say."""
    if _commit(repo, build) is None:
        return None
    if _git(repo, "merge-base", "--is-ancestor", commit, build) is not None:
        return True
    # the same change under another id: `git cherry` marks it "-"
    out = _git(repo, "cherry", build, commit, f"{commit}^")
    return None if out is None else out.startswith("-")


def check(repo: Path, name: str, build: dict[str, Any]) -> dict[str, Any]:
    """One commit's answer: ``{"commit", "subject", "live": True | False | None, "why"}``."""
    commit = _commit(repo, name)
    if commit is None:
        return {"commit": name, "subject": "", "live": None, "why": f"{repo} has no such commit"}
    subject = (_git(repo, "log", "-1", "--format=%s", commit) or "").strip()
    parts = _parts(repo, commit)
    if parts is None:
        return {"commit": commit, "subject": subject, "live": None, "why": "git could not read its files"}
    if not parts:
        return {"commit": commit, "subject": subject, "live": True,
                "why": "it changes nothing the app runs, so it needs no build"}
    live, whys = True, []
    for part in parts:
        built = build.get(part)
        has = _holds(repo, built, commit) if built else None
        if has:
            whys.append(f"the running {part} has it")
            continue
        live = False if has is False or live is False else None
        if has is None:
            whys.append("the window has not said which build it is: send a message from it, then ask again"
                        if part == "window" and not built else f"the build of the running {part} is not known here")
        elif part == "backend" and build.get("waiting") and _holds(repo, build["waiting"], commit):
            whys.append("the running backend does not have it; the deployed build does: restart to use it")
        else:
            whys.append(f"the running {part} does not have it: rebuild and restart"
                        if part == "backend" else "the running window does not have it: install the new app and reopen it")
    return {"commit": commit, "subject": subject, "live": live, "why": "; ".join(whys)}


def landing_note(main_checkout: Path, head: str) -> dict[str, str]:
    """``{"live": <line>}`` for a landing in the repository the running app is built from;
    {} for every other repository, and when this program has no build identity."""
    from core import build_identity
    running = (build_identity.current() or {}).get("commit")
    if not running or _commit(main_checkout, running) is None:
        return {}
    return {"live": f"Not live yet: the running app was built from {running[:9]}. After a rebuild and "
                    f"restart, `\"$SWARM_BACKEND_BIN\" live {head[:12]}` says whether it is."}


def _ask() -> dict[str, Any]:
    from core.caller_identity import client_headers
    from core.daemon_api import _NoRedirect, resolve_port
    req = urllib.request.Request(f"http://127.0.0.1:{resolve_port()}/api/system/status", headers=dict(client_headers()))
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect())
    with opener.open(req, timeout=DAEMON_TIMEOUT_S) as resp:
        body = json.loads(resp.read())
    return body["build"]


def _checkout(asked: Optional[str], build: dict[str, Any]) -> Optional[Path]:
    """The checkout to compare in: the one named, else the current directory's, else the one
    this build came from; only one that holds the running backend's commit."""
    from core import build_identity
    top = _git(Path(asked or "."), "rev-parse", "--show-toplevel")
    places = [Path(top.strip())] if top and top.strip() else []
    if not asked and (source := build_identity.source_root()):
        places.append(source)
    return next((p for p in places if _commit(p, build.get("backend"))), None)


def _say(build: dict[str, Any]) -> str:
    def short(c: Optional[str]) -> str:
        return c[:9] if c else "not known"
    line = (f"Running: SwarmAI {build.get('version') or ''}, backend built from {short(build.get('backend'))}, "
            f"window built from {short(build.get('window'))}.")
    if build.get("waiting"):
        line += f" A newer backend build ({short(build['waiting'])}) is deployed and starts with the next restart."
    return line


def main(argv: "list[str]") -> int:
    ap = argparse.ArgumentParser(prog="SwarmAI-Agent live",
                                 description="Which build is running, and whether a commit is in it.")
    ap.add_argument("commits", nargs="*", metavar="commit", help="a commit to look for in the running build")
    ap.add_argument("--repo", default=None, help="a checkout of SwarmAI (default: here, else the build's own)")
    ap.add_argument("--json", action="store_true", help="print the answer as JSON")
    try:
        args = ap.parse_args(argv)
    except SystemExit as exc:
        return 0 if exc.code == 0 else 64
    try:
        build = _ask()
    except KeyError:
        print("live: the running backend is older than this command, so it has nothing that landed "
              "after it: rebuild and restart", file=sys.stderr)
        return 2
    except (OSError, ValueError, urllib.error.URLError) as exc:
        print(f"live: the backend did not answer ({type(exc).__name__})", file=sys.stderr)
        return 2
    found: list[dict[str, Any]] = []
    if args.commits:
        repo = _checkout(args.repo, build)
        if repo is None:
            print(f"live: {_say(build)} No checkout here holds that commit; name one with --repo "
                  "(fetch it first when it is behind)", file=sys.stderr)
            return 2
        found = [check(repo, name, build) for name in args.commits]
    if args.json:
        print(json.dumps({"build": build, "commits": found}, ensure_ascii=False, indent=1))
        return 0
    print(_say(build))
    for c in found:
        word = {True: "live", False: "NOT live", None: "unknown"}[c["live"]]
        print(f"- {c['commit'][:9]} {c['subject']}: {word} ({c['why']})")
    return 0
