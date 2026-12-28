"""``swarm_out exec``: run one command on a Hive, on this checkout as it is now.

    swarm_out exec [--hive <name>] [--repo <checkout>] [--minutes N] [--fetch <path> ...] -- <argv...>
    swarm_out exec --attach <id>
    swarm_out exec --stop <id>

The command runs in the directory this one is run in (``--repo``: in that one), in a copy of
the checkout on the Hive. Its output (stdout and stderr together) is printed as it comes: the
first HEAD_BYTES of it and, at the end, the last TAIL_BYTES; the whole of it is in the log
file that is named. Everything ``exec`` itself says is on stderr and starts with ``exec:``.

The exit code is the command's own. The four that say something about exec instead come with a
last ``exec:`` line that does not read ``exit <n>``:

- 125: exec could not run it, or could not see it to its end (the line says why)
- 124: ended at its cap (``--minutes``)
- 123: stopped (``--stop``)
- 122: this command stopped waiting (Ctrl-C, or FOLLOW_S, below a shell call's limit); the
  command goes on, and ``--attach <id>`` shows all of it from the start
"""
from __future__ import annotations

import argparse
import base64
import json
import os
import sys
import time
import urllib.error
import urllib.request

from core import exec_wire as wire

EXIT_SELF, EXIT_CAP, EXIT_STOPPED, EXIT_WAITING = 125, 124, 123, 122
HEAD_BYTES = 12_000
TAIL_BYTES = 12_000
#: how long one call takes in all, the sending included: under the agent's Bash ceiling
#: (10 minutes)
FOLLOW_S = 570
#: how long the daemon may be away (a restart) before this gives up asking it
DAEMON_AWAY_S = 60


def _say(text: str) -> None:
    sys.stdout.flush()
    print(f"exec: {text}", file=sys.stderr, flush=True)


def _ask(method: str, path: str, body: "dict | None" = None, timeout: float = 60) -> dict:
    """The daemon's answer, or its refusal as ``{"ok": False, "detail": ...}``. URLError or
    TimeoutError when it does not answer."""
    from scripts.swarm_out import _base, _caller, _http_error
    req = urllib.request.Request(_base() + path, method=method,
                                 data=json.dumps(body).encode() if body is not None else None,
                                 headers={"Content-Type": "application/json", **_caller()})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        return _http_error(e)


class _Screen:
    """The output, bounded: its start as it comes, then its end."""

    def __init__(self, log: str):
        self.log, self.shown, self.held, self.dropped, self.full = log, 0, bytearray(), 0, False

    def write(self, data: bytes) -> None:
        if not self.full:
            room = HEAD_BYTES - self.shown
            now = data[:room]
            if len(data) > room:
                now = now[:now.rfind(b"\n") + 1] or now      # whole lines when there is one
                self.full = True
            sys.stdout.buffer.write(now)
            sys.stdout.buffer.flush()
            self.shown += len(now)
            data = data[len(now):]
            if self.full:
                _say(f"… the output goes on in {self.log}; its end is shown when the command ends")
        self.held += data
        if len(self.held) > 2 * TAIL_BYTES:
            self.dropped += len(self.held) - TAIL_BYTES
            del self.held[:-TAIL_BYTES]

    def end(self) -> None:
        if len(self.held) > TAIL_BYTES:
            self.dropped += len(self.held) - TAIL_BYTES
            del self.held[:-TAIL_BYTES]
        if self.dropped:
            cut = self.held.find(b"\n") + 1
            self.dropped += cut
            del self.held[:cut]
            _say(f"… {self.dropped} bytes left out here; all of it is in {self.log}")
        sys.stdout.buffer.write(bytes(self.held))
        sys.stdout.buffer.flush()
        self.held.clear()


def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="swarm_out exec", description="Run one command on a Hive, on this checkout "
                                "as it is now. Give the command after --.")
    p.add_argument("--hive", help="the machine, by name or alias (default: placed)")
    p.add_argument("--repo", help="the checkout, or a directory in it to run in (default: the current directory)")
    p.add_argument("--minutes", type=int, default=wire.DEFAULT_MINUTES,
                   help=f"the command is ended after this long (default {wire.DEFAULT_MINUTES}, "
                        f"at most {wire.MAX_MINUTES})")
    p.add_argument("--fetch", action="append", default=[], metavar="PATH",
                   help="a file the command leaves, from the directory it runs in, to copy back here")
    p.add_argument("--attach", metavar="ID", help="go on showing a command that runs, from its start")
    p.add_argument("--stop", metavar="ID", help="end a command that runs")
    return p


def main(argv: "list[str]") -> int:
    from core.knowledge_cli import RESTRICTED_ENV
    if os.environ.get(RESTRICTED_ENV):
        # a non-owner channel session: Swarm Out is the owner's (their Hives, their code)
        _say("Swarm Out is only available to the owner")
        return EXIT_SELF
    cut = argv.index("--") if "--" in argv else len(argv)
    own, command = argv[:cut], argv[cut + 1:]
    p = _parser()
    try:
        args = p.parse_args(own)
        if (args.attach or args.stop) and command or args.attach and args.stop:
            p.error("--attach and --stop take only an id")
        if not (args.attach or args.stop or command):
            p.error("give the command after --")
        if not 1 <= args.minutes <= wire.MAX_MINUTES:
            p.error(f"--minutes takes 1 to {wire.MAX_MINUTES}")
        for i in (args.attach, args.stop):
            if i and not wire.EXEC_ID_RE.fullmatch(i):
                p.error(f"{i} is not an exec id")
    except SystemExit as e:
        # argparse's 2 could be a command's own
        return EXIT_SELF if e.code else 0
    end = time.monotonic() + FOLLOW_S
    try:
        if args.stop:
            return _stop(args.stop)
        return _follow(args.attach, end) if args.attach else _start(args, command, end)
    except KeyboardInterrupt:
        _say("interrupted before the command was known to run; `swarm_out hives` shows the machines")
        return EXIT_SELF
    except (urllib.error.URLError, TimeoutError, ConnectionError):
        _say("the SwarmAI daemon on this machine is not reachable")
        return EXIT_SELF


def _start(args: argparse.Namespace, command: "list[str]", end: float) -> int:
    from scripts.swarm_out import DISPATCH_TIMEOUT_S, _session
    row = _ask("POST", "/exec", {"repo": os.path.abspath(args.repo or os.getcwd()), "argv": command,
                                 "hive": args.hive, "minutes": args.minutes, "fetch": args.fetch,
                                 "session": _session()}, timeout=DISPATCH_TIMEOUT_S)
    if row.get("ok") is False:
        _say(str(row.get("detail") or "refused"))
        return EXIT_SELF
    _say(f"{row['id']} on {row.get('alias') or row['hive']}, log {row['log']}")
    if row.get("left_out"):
        names = row["left_out"]
        _say("not sent (new files that are named like a credential, ignored, or another repository): "
             + ", ".join(names[:10]) + (f" and {len(names) - 10} more" if len(names) > 10 else ""))
    return _follow(row["id"], end)


def _stop(exec_id: str) -> int:
    row = _ask("POST", f"/exec/{exec_id}/stop")
    if row.get("ok") is False:
        _say(str(row.get("detail") or "refused"))
        return EXIT_SELF
    _say(f"{exec_id} had ended already" if row.get("state") == "ended" else f"{exec_id} is being ended")
    return 0


def _follow(exec_id: str, end: float) -> int:
    offset, away, screen, noted = 0, None, None, False
    try:
        while True:
            left = end - time.monotonic()
            if left <= 0:
                return _still(exec_id, "it still runs")
            try:
                row = _ask("GET", f"/exec/{exec_id}?offset={offset}&wait={min(wire.MAX_WAIT_S, max(left, 0.1)):.1f}",
                           timeout=wire.MAX_WAIT_S + 20)
            except (urllib.error.URLError, TimeoutError, ConnectionError):
                away = away or time.monotonic()
                if time.monotonic() - away > DAEMON_AWAY_S:
                    return _still(exec_id, "the SwarmAI daemon on this machine does not answer")
                time.sleep(1)
                continue
            if row.get("ok") is False:
                _say(str(row.get("detail") or "refused"))
                return EXIT_SELF
            away = None
            screen = screen or _Screen(row["log"])
            if row.get("note") and not noted:
                noted = True
                _say(f"note: {row['note']}")
            data = base64.b64decode(row["data"])
            offset += len(data)
            if data:
                screen.write(data)
            if row["state"] == "ended" and offset >= row["size"]:
                screen.end()
                return _report(row)
    except KeyboardInterrupt:
        return _still(exec_id, "this command stopped waiting")


def _still(exec_id: str, why: str) -> int:
    _say(f"{why}; the command goes on on its Hive. All of its output and its exit code: "
         f"swarm_out exec --attach {exec_id}; to end it: swarm_out exec --stop {exec_id}")
    return EXIT_WAITING


def _report(row: dict) -> int:
    for f in row.get("files") or []:
        _say(f"{f['path']}: {f['saved']}" if f.get("saved") else f"{f['path']} was not brought back: {f.get('error')}")
    where = f"on {row.get('alias') or row['hive']}, log {row['log']}"
    ran = f"{row['seconds']:g} s " if isinstance(row.get("seconds"), (int, float)) else ""
    what, code = {
        wire.EXITED: (f"exit {row.get('exit_code')}", row.get("exit_code")),
        wire.TIMEOUT: (f"ended at its cap of {row['cap_s'] / 60:g} minutes (--minutes)", EXIT_CAP),
        wire.STOPPED: ("stopped", EXIT_STOPPED),
        wire.LOG_LIMIT: (f"ended: it wrote more than {wire.MAX_LOG_BYTES // (1024 * 1024)} MB", EXIT_SELF),
        wire.REFUSED: (f"not run, a Hive refuses it as it does for a task there: {row.get('reason')}", EXIT_SELF),
    }.get(row.get("outcome"), (f"could not be run to its end: {row.get('reason')}", EXIT_SELF))
    _say(f"{what} · {ran}{where}")
    return int(code)
