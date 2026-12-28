"""``SwarmAI-Agent ship``: an owner's word to SHIP (core/ship_engine, routers/ship_push.py).

Usage::

    "$SWARM_BACKEND_BIN" ship now     [--repo <path>]
    "$SWARM_BACKEND_BIN" ship hold    --landing <id> --why "<the question>" [--repo <path>]
    "$SWARM_BACKEND_BIN" ship release --landing <id> [--repo <path>]
    "$SWARM_BACKEND_BIN" ship status  [--repo <path>]
    "$SWARM_BACKEND_BIN" ship delivered --landing <id> [--landing <id> ...] [--review <ref>] [--repo <path>]
    "$SWARM_BACKEND_BIN" ship delivered --undo --landing <id> [--repo <path>]

- ``now``: one SHIP pass at once, in the daemon (the push always happens there, with the
  person's git config and hooks). A session's ``git push`` to the branch of a repository
  whose ship grant is ``auto`` is refused and pointed here (core/security_hooks
  ``create_ship_gate``). It prints what was pushed, or why nothing was, when the pass
  ends within ``TIMEOUT_S``. A longer pass (a slow scan or pre-push hook, or a pass it
  queued behind) is not cut short: it goes on in the daemon, the CLI says so and exits 2,
  and ``ship status`` shows it: ``pass.queued`` above 0 or a ``pass.running_since``
  while it waits or runs, then ``last_ended`` / ``last_explicit`` / ``last_error`` and
  the outcome in ``last_pass``. Do not run it again meanwhile: it is still coming.
  Either way it then says on stderr who watches CI on the push (``AFTER_NOW``): SHIP
  does, and a red wakes the landing's owner session once that session is idle
  (core/swarm_out_wake, a red line), so the session reports and ends its turn instead
  of polling CI or scheduling checks of it.
- ``hold``: the owner is not sure: its landing and everything above it wait, and the
  person gets one Needs You item with the question. ``release`` undoes it.
- A fix of a red line is recorded with ``swarm_out ship fixed --red <sha> --landing <id>``
  (core/ship_ci, the CI station's command, which counts the fix round): while the line is
  red, only a push carrying a fix or a revert ships.
- ``delivered``: the owner delivered these landings itself, in a review it made (a
  repository SHIP delivers as a code review): SHIP marks them delivered and never sends
  them again, and a landing above one waits until origin holds its change. Name every
  landing the review carries. Run it as soon as the review is made: a landing older than
  the settle window may be delivered by SHIP's next pass. ``--undo`` withdraws the record
  (a mistaken one, or a review that was abandoned): SHIP delivers those landings again.
- ``status``: the grant, the last pass, the passes in the daemon (``pass``: the ``ship
  now`` requests waiting, since when one runs, when the last one ended, whether it was a
  ``ship now``, the error it raised) and the landings not on origin yet (ids for the
  commands above).

Every command waits at most ``TIMEOUT_S`` (100 s), under an agent's 120 s tool-call
limit: a hold or release queues behind a running pass on the daemon's one ship thread.

``--repo`` defaults to the git checkout of the current directory (a worktree works: the
repository is matched by its origin). The call carries the session's caller credential
(``SWARM_CALLER_KEY``, ``core.caller_identity.client_headers``), never on a command line.
Prints the daemon's JSON answer; exit 0 on success, 1 when the daemon refused (``HTTP
<status>: <reason>`` on stderr), 2 when it cannot be reached or did not answer in time
(the request may still be carried out), 64 on a usage error.
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request
from typing import Optional

#: Every command waits at most this long, so an agent's 120 s tool call always gets an
#: answer: ``now`` for its pass (the scans and the push, a pre-push hook included), a
#: hold or release for the pass it queues behind. The work is not tied to this call: it
#: runs on the daemon's ``ship_ledger`` pool to its end, and ``ship status`` (its own
#: pool) shows it (core/ship_engine ``_PASSES``, ``_done``).
TIMEOUT_S = 100


def _toplevel(path: str) -> Optional[str]:
    try:
        p = subprocess.run(["git", "-C", path, "rev-parse", "--show-toplevel"],  # lifetime: a short local git command; starts no long-lived children
                           capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return None
    return p.stdout.strip() if p.returncode == 0 and p.stdout.strip() else None


def _parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="SwarmAI-Agent ship", description="Tell SHIP an owner's word.")
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("now", "hold", "release", "status", "delivered", "close"):
        sp = sub.add_parser(name)
        sp.add_argument("--repo", default=None, help="a checkout of the repository (default: here)")
        if name in ("hold", "release", "close"):
            sp.add_argument("--landing", required=True, help="the landing id (ship status lists them)")
        if name == "hold":
            sp.add_argument("--why", required=True, help="the question the person is asked")
        if name == "close":
            sp.add_argument("--as", dest="commits", required=True, action="append",
                            help="an origin commit its change reached origin as (repeat)")
        if name == "delivered":
            sp.add_argument("--landing", required=True, action="append",
                            help="a landing the review carries (repeat for each)")
            sp.add_argument("--review", default=None, help="the review's reference (shown only)")
            sp.add_argument("--undo", action="store_true",
                            help="withdraw the record: SHIP delivers these landings again")
    return ap


def _call(method: str, path: str, body: Optional[dict], query: Optional[dict],
          timeout: float) -> int:
    from core.caller_identity import client_headers
    from core.daemon_api import _NoRedirect, _detail, resolve_port
    port = resolve_port()
    url = f"http://127.0.0.1:{port}{path}"
    if query:
        url += "?" + urllib.parse.urlencode(query)
    headers = dict(client_headers())
    data = None
    if body is not None:
        data = json.dumps(body).encode("utf-8")
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, method=method, headers=headers)
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect())
    try:
        with opener.open(req, timeout=timeout) as resp:
            raw = resp.read()
    except urllib.error.HTTPError as exc:
        try:
            raw = exc.read() or b""
        except OSError:
            raw = b""
        sys.stderr.write(f"HTTP {exc.code}: {_detail(raw, str(exc.reason))}\n")
        return 1
    except (urllib.error.URLError, OSError) as exc:
        reason = getattr(exc, "reason", exc)
        if isinstance(exc, TimeoutError) or isinstance(reason, TimeoutError):
            sys.stderr.write(f"ship: the daemon did not answer within {int(timeout)}s; it may "
                             "still carry the request out (`ship status` shows it)\n")
        else:
            sys.stderr.write(f"ship: cannot reach the daemon on 127.0.0.1:{port} ({reason})\n")
        return 2
    sys.stdout.write(raw.decode("utf-8", "replace") + "\n")
    return 0


#: what ``now`` says after its answer: who watches CI on the push. A session that polls CI
#: itself (a sleep loop, a scheduled check) holds the person's tab and is never idle, which
#: is when the red wake reaches it.
#: ``scripts.session_worktree land`` says the same of a landing SHIP will push.
WATCHES_CI = ("SHIP watches CI on what it pushes. A red wakes each live owner of the landings it "
              "covers once that session is idle (a job no runner picked up is not a red). Do not "
              "poll CI or schedule a check of it: report and end the turn.")
AFTER_NOW = f"ship: {WATCHES_CI}\n"


def main(argv: "list[str]") -> int:
    ap = _parser()
    try:
        args = ap.parse_args(list(argv))
    except SystemExit as exc:
        return 0 if exc.code == 0 else 64
    repo = args.repo or _toplevel(os.getcwd())
    if not repo:
        sys.stderr.write("ship: not in a git checkout; pass --repo <path>\n")
        return 64
    repo = os.path.realpath(os.path.expanduser(repo))
    if args.cmd == "status":
        return _call("GET", "/api/ship/status", None, {"repo": repo}, TIMEOUT_S)
    body: dict = {"repo": repo}
    if args.cmd == "delivered":
        body["landings"] = list(args.landing)
        if args.review:
            body["review"] = args.review
        if args.undo:
            body["undo"] = True
        return _call("POST", "/api/ship/delivered", body, None, TIMEOUT_S)
    if args.cmd in ("hold", "release", "close"):
        body["landing"] = args.landing
    if args.cmd == "close":
        body["commits"] = list(args.commits)
    if args.cmd == "hold":
        body["why"] = args.why
    rc = _call("POST", f"/api/ship/{args.cmd}", body, None, TIMEOUT_S)
    if args.cmd == "now" and rc in (0, 2):
        sys.stderr.write(AFTER_NOW)
    return rc
