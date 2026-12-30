#!/usr/bin/env python3
"""The backend program's entry point: the packaged ``SwarmAI-Agent`` binary and the dev
shim ``backend/bin/python-backend`` both run this file (design
docs/design/2026-10-24-swarmai-usable-by-anyone.md §3.2).

Subcommands are dispatched BEFORE FastAPI is imported, so they start fast and need no
system Python:

- ``daemon [--host H] [--port N]`` — the HTTP backend. Also started with no argument or
  when the first argument is one of the daemon's own flags (``DAEMON_FLAGS``: ``--host`` /
  ``--port``, also as ``--port=N``), which is how launchd, Tauri and the build probes start
  it. Any other first argument (``-c``, a typo of a subcommand) prints the usage and exits
  2 without starting anything; ``-h`` / ``--help`` prints it and exits 0.
- ``pipeline-v1 <args>`` — the pipeline CLI (``core/run_protocol/cli_main.py``). Not supported on
  Windows: it says so and exits 2.
- ``cognition map | find | get`` (also ``knowledge``) — read the whole brain on demand: a
  Brain (a project's DDD or the General Brain), Knowledge/, MEMORY, EVOLUTION, TIMELINE, the
  context files, sessions, code; whole units with ``path:line`` and an id
  (``core/knowledge_cli.py``, ``core/cognition.py``; cognition entrance design).
- ``hook <event> --host <host>`` — a coding agent host's hook (Claude Code, ...) hands
  its event JSON on stdin (``core/host_hooks.py``). Always exits 0: it never blocks
  the host.
- ``ingest submit --source S1 --evidence <event-id|last-user> --payload-json JSON`` —
  enqueue one or more ``contracts_v2`` units tied to the current user turn; optional
  ``--wait N`` polls the stored outcome. Prints one line per unit (a refused one with
  the reason) and exits 2 when any unit was refused. It never processes work.
- ``ingest wake [--wait N]`` — nudge the daemon's CDF worker and print the 24h Flow
  overview (s_memory-distill's manual trigger). It never processes work either.
- ``ingest events --kind K`` / ``ingest resolve --kind K --through N`` — list one kind's
  unresolved CDF events, or mark them handled up to event N once their cause is fixed
  (``core/ingestion/events.py``; a Needs You CDF item names both).
- ``aws-credentials`` — the ``credential_process`` of SwarmAI's ``swarmai`` AWS profile:
  asks the daemon for credentials pinned to the SwarmAI account (``core/aws_account.py``).
- ``api <METHOD> <path> [--json J | --json-file F] [--query k=v ...]`` — a skill's or
  job's call to the local daemon's ``/api/`` routes, carrying the session's or job's
  caller credential from ``SWARM_CALLER_KEY`` (``core/daemon_api.py``).
- ``ship now | hold | release | status [--repo P]`` — an owner's word to SHIP (the
  daemon's automatic push, core/ship_engine), sent with the session's caller credential
  (``core/ship_cli.py``).
- ``py <script.py> [args]`` / ``py -m <module> [args]`` / ``py -c <code> [args]`` — run
  Python with the interpreter and modules this program carries (``runpy``). Product code
  that used to spawn a system ``python`` (MCP scripts, the self-upgrader, scheduled jobs,
  skill scripts) uses this instead.

Public: ``main(argv)``, ``run_py(argv)``, ``run_pipeline_v1(argv)``, ``run_hook(argv)``,
``run_knowledge(argv)``, ``run_aws_credentials(argv)``, ``run_api(argv)``, ``run_ship(argv)``,
``reroute_hint(...)``,
``WINDOWS_PIPELINE_MESSAGE``.
"""
import json
import os
import platform
import sys
import traceback
from datetime import datetime
from pathlib import Path

WINDOWS_PIPELINE_MESSAGE = (
    "The pipeline is not supported on Windows. Do the change natively instead "
    "(edit, test and commit directly)."
)

_HERE = Path(__file__).resolve().parent
if not getattr(sys, "frozen", False) and str(_HERE) not in sys.path:
    sys.path.insert(0, str(_HERE))


# ── py ────────────────────────────────────────────────────────────────────────

def run_py(argv: "list[str]") -> int:
    """``py <script> [args]`` | ``py -m <module> [args]`` | ``py -c <code> [args]`` |
    ``py - [args]`` (program on stdin). Behaves like ``python`` for these forms: ``sys.argv``
    is set the same way, the script's directory goes first on ``sys.path``, ``SystemExit``
    keeps its code. A module this program does not carry is named on stderr (exit 1).

    One difference from ``python``: for ``-m``, ``-c`` and ``-`` the working directory goes
    LAST on ``sys.path``, not first, so a module this program carries always wins over one
    of the same name in the working directory (an agent often runs ``py -m scripts.<x>``
    inside a cloned repository that has its own ``scripts`` package). A module only the
    working directory has is still found."""
    try:
        return _run_py(argv)
    except ModuleNotFoundError as exc:
        if exc.name is None:
            raise
        print(f"py: module '{exc.name}' was not found: it is not in this SwarmAI build and not "
              "next to the script. A skill that needs a module SwarmAI does not bundle lists it "
              "under python-optional-deps in its SKILL.md; tell the user it is missing rather "
              "than retrying.", file=sys.stderr)
        return 1


def _append_cwd() -> None:
    """The working directory after this program's own modules (see ``run_py``)."""
    cwd = os.getcwd()
    if cwd not in sys.path:
        sys.path.append(cwd)


def _run_py(argv: "list[str]") -> int:
    import runpy
    if not argv:
        print("usage: SwarmAI-Agent py <script.py> [args] | -m <module> [args] | -c <code> [args]"
              " | - [args]", file=sys.stderr)
        return 64
    head, rest = argv[0], argv[1:]
    if head == "-":
        sys.argv = ["-", *rest]
        _append_cwd()
        exec(compile(sys.stdin.read(), "<stdin>", "exec"), {"__name__": "__main__"})  # noqa: S102 — `python -`
        return 0
    if head == "-m":
        if not rest:
            print("py -m: a module name is required", file=sys.stderr)
            return 64
        sys.argv = [rest[0], *rest[1:]]
        _append_cwd()
        runpy.run_module(rest[0], run_name="__main__", alter_sys=True)
        return 0
    if head == "-c":
        if not rest:
            print("py -c: code is required", file=sys.stderr)
            return 64
        sys.argv = ["-c", *rest[1:]]
        _append_cwd()
        exec(compile(rest[0], "<string>", "exec"), {"__name__": "__main__"})  # noqa: S102 — `python -c`
        return 0
    script = os.path.abspath(head)
    if not os.path.isfile(script):
        print(f"py: can't open file '{head}': no such file", file=sys.stderr)
        return 2
    sys.argv = [head, *rest]
    sys.path.insert(0, os.path.dirname(script))
    runpy.run_path(script, run_name="__main__")
    return 0


# ── pipeline-v1 ───────────────────────────────────────────────────────────────

def run_pipeline_v1(argv: "list[str]") -> int:
    if sys.platform == "win32":
        print(json.dumps({"ok": False, "error": "unsupported_platform",
                          "message": WINDOWS_PIPELINE_MESSAGE}))
        return 2
    from core.run_protocol.cli_main import main as pipeline_main
    return pipeline_main(argv)


# ── knowledge ─────────────────────────────────────────────────────────────────

def run_knowledge(argv: "list[str]", prog: str = "knowledge") -> int:
    from core.knowledge_cli import main as knowledge_main
    return knowledge_main(argv, prog=prog)


def run_inbox(argv: "list[str]") -> int:
    """``inbox submit``: jobs and skills hand the Inbox a proposed reply, or a record of
    one they sent; ``inbox draft``: a chat saves the reply it finished with the person
    (core/messages/submit.py). There is no HTTP route for either."""
    from core.messages.submit import main as inbox_main
    return inbox_main(argv)


def run_ship(argv: "list[str]") -> int:
    """``ship now | hold | release | status``: an owner's word to SHIP, sent to the
    local daemon with the session's caller credential (core/ship_cli.py)."""
    from core.ship_cli import main as ship_main
    return ship_main(argv)


def run_live(argv: "list[str]") -> int:
    """``live [<commit> ...]``: which build is running, and whether a commit is in it
    (core/live_build.py)."""
    from core.live_build import main as live_main
    return live_main(argv)


def run_api(argv: "list[str]") -> int:
    """``api <METHOD> <path> ...``: a skill's or job's call to the local daemon, carrying
    its caller credential from the environment (core/daemon_api.py)."""
    from core.daemon_api import main as api_main
    return api_main(argv)


# ── aws-credentials ───────────────────────────────────────────────────────────

def run_aws_credentials(argv: "list[str]") -> int:
    """``credential_process`` for SwarmAI's ``swarmai`` AWS profile.

    Asks the running daemon (its port in ``<data dir>/aws/daemon.json``; an older file's
    ``token`` key is ignored) for short-term credentials pinned to the SwarmAI account and
    prints them in the ``credential_process`` JSON format. The daemon answers only a caller
    credential: the ``SWARM_CALLER_KEY`` of the SwarmAI agent session or job this runs in,
    sent as the caller header (``core.caller_identity.client_headers``); without one it says
    so and exits 1 without calling. Holds no credentials itself and refreshes nothing: the
    daemon is the only place that resolves (design 2026-10-31-swarmai-aws-account §5.3).
    Exit 1 with a one-line reason on stderr."""
    import urllib.error
    import urllib.request

    data_dir = os.environ.get("SWARM_DATA_DIR") or str(Path.home() / ".swarm-ai")
    try:
        endpoint = json.loads((Path(data_dir) / "aws" / "daemon.json").read_text(encoding="utf-8"))
        port = int(endpoint["port"])
    except (OSError, ValueError, KeyError, TypeError):
        print("SwarmAI: the daemon is not running (no aws/daemon.json)", file=sys.stderr)
        return 1
    from core.caller_identity import client_headers
    headers = client_headers()
    if not headers:
        print("SwarmAI: no caller credential (SWARM_CALLER_KEY); run this from a SwarmAI "
              "session", file=sys.stderr)
        return 1
    req = urllib.request.Request(f"http://127.0.0.1:{port}/api/aws-account/credentials",
                                 headers=headers)
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        # hang guard: the daemon may run ada (seconds) and STS; it never takes minutes
        with opener.open(req, timeout=120) as resp:
            body = resp.read()
    except urllib.error.HTTPError as exc:
        try:
            msg = json.loads(exc.read() or b"{}").get("message") or exc.reason
        except ValueError:
            msg = exc.reason
        print(f"SwarmAI AWS account: {msg}", file=sys.stderr)
        return 1
    except (urllib.error.URLError, OSError) as exc:
        print(f"SwarmAI: cannot reach the daemon on port {port} ({exc})", file=sys.stderr)
        return 1
    try:
        creds = json.loads(body)
        if creds.get("Version") != 1 or not creds.get("AccessKeyId"):
            raise ValueError
    except ValueError:
        print("SwarmAI: the daemon answered something that is not credentials", file=sys.stderr)
        return 1
    sys.stdout.write(json.dumps(creds))
    sys.stdout.flush()
    return 0


# ── hook ──────────────────────────────────────────────────────────────────────

def run_hook(argv: "list[str]") -> int:
    from core.host_hooks import main as hook_main
    return hook_main(argv)


# ── daemon ────────────────────────────────────────────────────────────────────

def get_log_dir() -> Path:
    """Get the log directory based on platform."""
    if platform.system() == "Darwin":
        log_dir = Path.home() / "Library" / "Application Support" / "SwarmAI" / "logs"
    elif platform.system() == "Windows":
        log_dir = Path.home() / "AppData" / "Local" / "SwarmAI" / "logs"
    else:
        log_dir = Path.home() / ".local" / "share" / "swarmai" / "logs"
    log_dir.mkdir(parents=True, exist_ok=True)
    return log_dir


# ── ingest ────────────────────────────────────────────────────────────────────

def reroute_hint(destination: dict, decision: "str | None", payload: object) -> str:
    """Why a unit declared for a file read every turn was kept on demand instead, and what
    the submitting agent can do about it (design 2026-10-30-cdf-agent-decides §2).

    Three causes keep a unit out, and each needs a different next move, so the hint names
    the one that fired, read from the unit's recorded decision: the isolated user check
    found the cited message does not say what the unit claims (re-quoting the same message
    cannot change that); the unit cites external content; or the user_quote is missing or
    not in the cited message word for word."""
    target = destination.get("rerouted_from")
    where = (f"so this went to {destination.get('relative_path')} (recalled when needed) "
             f"instead of {target}, which is read every turn.")
    try:
        recorded = json.loads(decision or "{}")
    except (TypeError, ValueError):
        recorded = {}
    vector = recorded.get("version_vector") if isinstance(recorded, dict) else None
    vector = vector if isinstance(vector, dict) else {}
    check = vector.get("user_check")
    if isinstance(check, dict) and check.get("holds") is False:
        return (f"The user check found that the person's message you cited does not say "
                f"this: {check.get('reason') or 'no reason given'} {where} Quoting the same "
                "message again will not change it. A point the person made in an earlier "
                "turn is read by the after-session review, which sees every message of the "
                "conversation.")
    if vector.get("basis") == "external":
        return (f"This unit cites external content, which never goes into a file read every "
                f"turn, {where}")
    quote = payload.get("user_quote") if isinstance(payload, dict) else None
    if not quote:
        return (f"No user_quote was given, {where} To put it in {target}, copy the person's "
                "own words from this turn's message into user_quote.")
    return (f"The user_quote was not found word for word in your message, {where} To put "
            f"it in {target}, quote the person's own words exactly in user_quote.")


def run_ingest(argv: "list[str]") -> int:
    """CDF from the command line: ``submit`` enqueues S1 units resting on the person's
    current message (and optionally polls their outcome); ``document`` enqueues the
    cognition units an agent extracted from workspace documents as S6, resting on the
    documents themselves (sources/s6_document); the rest report on or nudge the worker."""
    import argparse
    import time

    parser = argparse.ArgumentParser(prog="SwarmAI-Agent ingest")
    commands = parser.add_subparsers(dest="command", required=True)
    submit = commands.add_parser("submit")
    submit.add_argument("--source", choices=("S1",), default="S1")
    submit.add_argument("--ref", dest="source_ref")
    submit.add_argument("--payload-json", required=True)
    submit.add_argument("--evidence", required=True)
    submit.add_argument("--wait", type=float, default=0.0)
    document = commands.add_parser(
        "document", help="queue cognition units extracted from workspace documents (S6)")
    document.add_argument("--project", required=True,
                          help="the Brain the units go to (General for the General Brain)")
    document.add_argument("--source", action="append", required=True, dest="sources",
                          help="a document in the workspace the units come from, as a path "
                               "from the current directory or absolute (repeatable)")
    document.add_argument("--units-file", required=True,
                          help='JSON list of {"source": <a --source value>, "unit": {...}}, or - for stdin')
    sync_record = commands.add_parser("sync-record")
    sync_record.add_argument("--origin", required=True)
    sync_record.add_argument("--paths", nargs="+", required=True)
    wake_cmd = commands.add_parser("wake")
    wake_cmd.add_argument("--wait", type=float, default=0.0)
    status_cmd = commands.add_parser("status")
    status_cmd.add_argument("--json", action="store_true")
    requeue_cmd = commands.add_parser("requeue")
    requeue_cmd.add_argument("--reason", required=True)
    events_cmd = commands.add_parser("events", help="list the unresolved CDF events of one kind")
    events_cmd.add_argument("--kind", required=True)
    resolve_cmd = commands.add_parser(
        "resolve", help="mark a kind's CDF events handled, up to an event id, once their cause is fixed")
    resolve_cmd.add_argument("--kind", required=True)
    resolve_cmd.add_argument("--through", type=int, required=True,
                             help="the newest event id to resolve (the one the Needs You item names)")
    eval_cmd = commands.add_parser("eval-export")
    eval_cmd.add_argument("--since", required=True)
    eval_cmd.add_argument("--until")
    eval_cmd.add_argument("--out", required=True)
    args = parser.parse_args(argv)

    if args.command == "status":
        # How CDF is doing and whether what it writes is used (core/ingestion/status).
        # Read-only on ingestion.db; works with or without a running daemon.
        import sqlite3
        from core.ingestion.api import connect_ro
        from core.ingestion.status import render, status
        try:
            conn = connect_ro()
        except (FileNotFoundError, sqlite3.OperationalError):
            print("CDF has no store yet (ingestion.db not created)")
            return 0
        try:
            snapshot = status(conn)
        finally:
            conn.close()
        print(json.dumps(snapshot, ensure_ascii=False, indent=1) if args.json else render(snapshot))
        return 1 if snapshot["stalls"] else 0

    if args.command == "requeue":
        # After the cause of a poison or a deferral is fixed: give those units a fresh start.
        from core.ingestion.api_v2 import requeue_units
        count = requeue_units(args.reason)
        print(f"requeued {count} unit(s) with reason {args.reason}")
        if count:
            from core.ingestion.api import wake
            wake()
        return 0

    if args.command == "events":
        # The unresolved events of one kind, newest first (core/ingestion/events).
        from core.ingestion.events import LISTED, listing, unresolved
        if args.kind not in LISTED:
            print(f"unknown event kind {args.kind}; one of: {', '.join(sorted(LISTED))}")
            return 2
        found = unresolved(args.kind)
        if found is None:
            print("CDF's store cannot be read (ingestion.db missing or unreadable)", file=sys.stderr)
            return 1
        print(listing(args.kind, found))
        return 0

    if args.command == "resolve":
        # After the cause of a kind's events is fixed: mark them handled (core/ingestion/events).
        import sqlite3
        from core.ingestion.events import resolve
        try:
            count = resolve(args.kind, args.through)
        except ValueError as exc:
            print(str(exc))
            return 2
        except (OSError, sqlite3.Error) as exc:
            print(f"CDF's store could not be written ({type(exc).__name__}); try again", file=sys.stderr)
            return 1
        print(f"resolved {count} {args.kind} event(s) through {args.through}")
        return 0

    if args.command == "eval-export":
        # Design §14.2: every CDF outcome (judge stage live + archived, extractor
        # rejects) as JSONL for batch evaluation. Read-only on ingestion.db.
        import sqlite3
        from collections import Counter
        from core.ingestion.api import connect_ro
        from core.ingestion.eval_log import export
        try:
            conn = connect_ro()
        except (FileNotFoundError, sqlite3.OperationalError):
            print(json.dumps({"status": "empty", "detail": "no ingestion store yet"}))
            return 0
        counts: Counter = Counter()
        out = Path(args.out).expanduser()
        try:
            with out.open("w", encoding="utf-8") as handle:
                for item in export(conn, args.since, args.until):
                    counts[(item["stage"], item["state"])] += 1
                    handle.write(json.dumps(item, ensure_ascii=False, sort_keys=True) + "\n")
        finally:
            conn.close()
        print(json.dumps({"status": "exported", "out": str(out), "records": sum(counts.values()),
                          "by_stage_state": {f"{k[0]}:{k[1]}": v for k, v in sorted(counts.items())}},
                         ensure_ascii=False))
        return 0

    if args.command == "wake":
        # s_memory-distill's manual trigger: nudge the daemon's worker (it owns the
        # lanes and the writer; this process never processes work), then print the
        # Flow overview so the skill can summarise what was audited.
        from core.ingestion import queries
        from core.ingestion.wake import wake
        wake()
        if args.wait > 0:
            time.sleep(min(args.wait, 60.0))
        try:
            flow = queries.flow_overview("24h")
        except FileNotFoundError:   # a fresh install: the worker has not created its store yet
            print(json.dumps({"status": "woken", "flow": None,
                              "detail": "no ingestion store yet"}, ensure_ascii=False))
            return 0
        print(json.dumps({"status": "woken", "flow": flow}, ensure_ascii=False, default=str))
        return 0

    if args.command == "document":
        # every unit and source is checked before anything is written: one refusal
        # refuses the call (sources/s6_document)
        from core.ingestion.sources.s6_document import DocumentRefused, ingest_document
        try:
            raw = (sys.stdin.read() if args.units_file == "-"
                   else Path(args.units_file).expanduser().read_text(encoding="utf-8"))
            items = json.loads(raw)
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
            print(json.dumps({"status": "refused", "refusals": [
                {"index": None, "reason": f"units file unreadable: {exc}"}]}, ensure_ascii=False))
            return 2
        try:
            result = ingest_document(args.project, args.sources, items)
        except DocumentRefused as exc:
            print(json.dumps({"status": "refused", "refusals": exc.refusals}, ensure_ascii=False))
            return 2
        print(json.dumps(result, ensure_ascii=False))
        return 2 if result["status"] != "done" or any(
            u["status"] not in ("queued", "duplicate") for u in result["units"]) else 0

    if args.command == "sync-record":
        from core.ingestion.governed_edit import (
            apply_sync, sync_baseline_revision, sync_revision_of,
        )
        from core.ingestion.writer import _relative, ensure_baseline

        baseline = ensure_baseline()
        paths = [Path(value).expanduser().resolve(strict=False) for value in args.paths]
        before = {_relative(path): sync_baseline_revision(path, baseline) for path in paths}
        after = {_relative(path): sync_revision_of(path) for path in paths}
        try:
            operations = apply_sync(paths, before, after, args.origin)
        except (OSError, PermissionError, ValueError) as exc:
            print(json.dumps({"status": "rejected", "detail": str(exc)}, ensure_ascii=False))
            return 2
        print(json.dumps({"status": "recorded", "operations": operations}, ensure_ascii=False))
        return 0

    raw = sys.stdin.read() if args.payload_json == "-" else args.payload_json
    try:
        payload = json.loads(raw)
    except json.JSONDecodeError as exc:
        print(json.dumps({"status": "rejected", "detail": f"invalid JSON: {exc}"}, ensure_ascii=False))
        return 2

    session_id = os.environ.get("SWARM_APP_SESSION_ID", "").strip()
    evidence = args.evidence
    if evidence == "last-user":
        from core.session_inputs import latest_user_event_id
        evidence = latest_user_event_id(session_id) or ""
    if not session_id or not evidence:
        print(json.dumps({"status": "rejected", "detail": "current user evidence is required"},
                         ensure_ascii=False))
        return 2

    from core.ingestion.sources.s1_user import submit_units
    payloads = payload if isinstance(payload, list) else [payload]
    try:
        results = submit_units(
            payloads, session_id=session_id, evidence=evidence,
            turn_kind="user" if os.environ.get("SWARM_LAST_USER_EVENT_ID") else "non_user",
            source_ref=args.source_ref)
    except (TypeError, ValueError) as exc:
        print(json.dumps({"status": "rejected", "detail": str(exc)}, ensure_ascii=False))
        return 2
    # one line per given unit, in order: what happened to it, and why when refused
    for i, result in enumerate(results):
        if result.status == "rejected":
            raw = payloads[i] if i < len(payloads) and isinstance(payloads[i], dict) else {}
            title = raw.get("title")
            print(json.dumps({"status": "rejected", "unit": i + 1,
                              "title": title if isinstance(title, str) else None,
                              "detail": result.detail or "refused"}, ensure_ascii=False))
        elif result.detail:
            print(result.detail)
        else:
            print(json.dumps(result.__dict__, ensure_ascii=False))
    if not results:
        print(json.dumps({"status": "rejected", "detail": "no unit in the payload"}, ensure_ascii=False))
        return 2
    refused = any(r.status == "rejected" for r in results)
    queued = [(i, r) for i, r in enumerate(results)
              if r.status in {"queued", "duplicate"} and r.candidate_id]
    if not args.wait or not queued:
        return 2 if refused else (0 if queued else 1)

    deadline = time.monotonic() + max(0.0, args.wait)
    from core.ingestion.store import connect_ro
    pending = list(queued)
    while pending and time.monotonic() < deadline:
        i, result = pending[0]
        try:
            conn = connect_ro()
            try:
                candidate = conn.execute(
                    "SELECT state, versions FROM ingestion_inbox WHERE id=?", (result.candidate_id,)
                ).fetchone()
                units = conn.execute(
                    "SELECT state, destination, reason, decision FROM ingestion_units "
                    "WHERE candidate_id=? ORDER BY unit_id",
                    (result.candidate_id,),
                ).fetchall()
            finally:
                conn.close()
            if candidate and candidate["state"] == "done":
                rendered_units = []
                for unit_row in units:
                    item = dict(unit_row)
                    decision = item.pop("decision", None)
                    destination = json.loads(item["destination"] or "{}")
                    item["destination"] = destination
                    item["text"] = payloads[i] if i < len(payloads) else None
                    if isinstance(destination, dict) and destination.get("rerouted_from"):
                        item["hint"] = reroute_hint(destination, decision, item["text"])
                    rendered_units.append(item)
                print(json.dumps({
                    "status": "done", "candidate_id": result.candidate_id,
                    "units": rendered_units,
                }, ensure_ascii=False))
                pending.pop(0)
                continue
        except (FileNotFoundError, OSError):
            pass
        time.sleep(0.3)
    if pending:
        print("Received. See the result in Cognitive Distillation Flow.")
    return 2 if refused else 0


def write_startup_log(message: str):
    """Write a startup log message before main logging is initialized."""
    try:
        log_file = get_log_dir() / "startup.log"
        # a daemon that cannot start is started again for as long as it takes: two files at most
        if log_file.exists() and log_file.stat().st_size > 1_000_000:
            log_file.replace(log_file.with_name("startup.log.1"))
        timestamp = datetime.now().isoformat()
        with open(log_file, "a", encoding="utf-8") as f:
            f.write(f"[{timestamp}] {message}\n")
        # Also print to stdout for Tauri to capture
        print(f"[STARTUP] {message}", flush=True)
    except Exception as e:
        print(f"[STARTUP ERROR] Failed to write log: {e}", flush=True)


def run_daemon(argv: "list[str]") -> int:
    write_startup_log("Desktop backend starting...")
    write_startup_log(f"Python version: {sys.version}")
    write_startup_log(f"Platform: {platform.system()} {platform.machine()}")
    write_startup_log(f"Executable: {sys.executable}")
    write_startup_log(f"Working directory: {os.getcwd()}")

    try:
        import asyncio
        import uvicorn
        write_startup_log("Importing main app...")
        from main import app
        write_startup_log("All imports successful!")
    except Exception as e:
        write_startup_log(f"Import error: {type(e).__name__}: {e}\n{traceback.format_exc()}")
        return 1

    # parse_known_args: ignore unknown flags AFTER a daemon invocation (main() has
    # already checked the first argument), so the binary never crash-loops if the
    # daemon script or Tauri passes an unexpected extra flag (a --log-level crash loop
    # once took the daemon down this way).
    args, unknown = _daemon_parser().parse_known_args(argv)
    if unknown:
        write_startup_log(f"Ignoring unknown arguments: {unknown}")

    write_startup_log(f"Starting server on {args.host}:{args.port}")
    print(f"Starting backend server on {args.host}:{args.port}", flush=True)
    try:
        config = uvicorn.Config(
            app, host=args.host, port=args.port, log_level="info",
            loop="asyncio",   # Use asyncio loop explicitly
            reload=False,     # Disable reload in bundled app
            workers=1,        # Single worker for bundled app
        )
        server = uvicorn.Server(config)
        asyncio.run(server.serve())
        if not server.started:
            # serve() returns, without raising, when the app's startup failed: launchd and
            # the desktop app must see a failure (uvicorn's own command exits with this code)
            from main import STARTUP_FAILURE
            write_startup_log("Application startup failed (see the backend log)")
            return STARTUP_FAILURE
        write_startup_log("Server stopped normally")
    except Exception as e:
        write_startup_log(f"Server error: {type(e).__name__}: {e}\n{traceback.format_exc()}")
        return 1
    return 0


# The daemon's own flags: a first argument that is one of these (or ``<flag>=<value>``)
# starts the daemon, as the launchd wrapper, Tauri and the build probes call it.
DAEMON_FLAGS = ("--host", "--port")

USAGE = """usage: SwarmAI-Agent <command> [args]

commands:
  daemon [--host H] [--port N]   the HTTP backend (also: no argument, or --host/--port first)
  py <script.py> | -m <module> | -c <code> [args]
                                 run Python with the interpreter this program carries
  pipeline-v1 <args>             the pipeline CLI
  cognition | knowledge <args>   read the brain: map, find, get
  hook <event> --host <host>     a coding agent host's hook (event JSON on stdin)
  ingest submit | wake <args>    hand a CDF candidate to the daemon, or wake its worker
  ingest status | requeue | events | resolve <args>
                                 read CDF's state, requeue units, list or resolve its events
  aws-credentials                credential_process of the swarmai AWS profile
  inbox submit [--sent] --json F hand a proposed reply, or a record of a sent one, to the Inbox
  inbox draft --item ID --file F save a finished reply as an Inbox item's draft (never sends)
  api <METHOD> <path> [--json J | --json-file F] [--query k=v ...]
                                 call the local daemon's API with this session's credential
  ship now | hold | release | status [--repo P]
                                 push landed work now, or hold / release a landing
  live [<commit> ...] [--repo P] the build that is running, and whether a commit is in it
"""


def _daemon_parser():
    """The daemon's argument parser (``run_daemon``); its options are ``DAEMON_FLAGS``."""
    import argparse
    parser = argparse.ArgumentParser(description="SwarmAI backend")
    parser.add_argument("--port", type=int, default=8000, help="Port to run on")
    parser.add_argument("--host", type=str, default="127.0.0.1", help="Host to bind to")
    return parser


def _is_daemon_flag(arg: str) -> bool:
    return arg.split("=", 1)[0] in DAEMON_FLAGS


_SUBCOMMANDS = {
    "py": lambda rest: run_py(rest),
    "pipeline-v1": lambda rest: run_pipeline_v1(rest),
    "hook": lambda rest: run_hook(rest),
    "cognition": lambda rest: run_knowledge(rest, prog="cognition"),
    "knowledge": lambda rest: run_knowledge(rest, prog="knowledge"),
    "ingest": lambda rest: run_ingest(rest),
    "aws-credentials": lambda rest: run_aws_credentials(rest),
    "inbox": lambda rest: run_inbox(rest),
    "api": lambda rest: run_api(rest),
    "ship": lambda rest: run_ship(rest),
    "live": lambda rest: run_live(rest),
}


def main(argv: "list[str] | None" = None) -> int:
    """Dispatch a subcommand. The daemon starts only for an explicit daemon invocation
    (no argument, ``daemon``, or a ``DAEMON_FLAGS`` first argument): any other first
    argument prints ``USAGE`` and returns 2, so a mistaken call (``-c "..."`` expecting
    an interpreter) never starts a second backend."""
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or _is_daemon_flag(argv[0]):
        return run_daemon(argv)
    head, rest = argv[0], argv[1:]
    if head == "daemon":
        return run_daemon(rest)
    if head in _SUBCOMMANDS:
        return _SUBCOMMANDS[head](rest)
    if head in ("-h", "--help", "help"):
        print(USAGE, end="")
        return 0
    print(f"SwarmAI-Agent: unknown command {head!r}\n\n{USAGE}", end="", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
