"""The Swarm Out / Hive operation table and the gate generated from it
(core/swarm_out_ops.py; docs/design/2026-10-31-swarm-out-ops-registry.md §5, §8).

Questions answered (design §8 invariants 1-4):
1. is every route the app serves under /api/swarm-out, /api/hive and /api/aws-account, and every route
   the Host proxy forwards, a row of the table, and every row a real route?
2. is every command on a run the Swarm Out CLI gives (``agent_limited_match``) pointed at
   the CLI by the gate in its plain, query, encoded, ``..``, quote-split and trailing-slash
   spellings, called by curl, a variable, Python or Node, while the owner agent's other ops
   are not, and a command that only names a route (a search, a file being written) is not
   judged? (Who may call a person's op is the caller credential's: core/caller_policy.)
3. is every ``pipeline-v1 child`` subcommand refused in a non-owner channel without a
   daemon call?
4. do the ``scripts.swarm_out`` CLI and the ``pipeline-v1 child`` commands call only ops
   the owner agent may call, every subcommand of each covered?
"""
from __future__ import annotations

import json
import re

import pytest

from core import swarm_out_ops
from core.run_owner_gate import _decide, _user_only_deny
from core.swarm_out_ops import OWNER, PERSON

_SKIP_METHODS = {"HEAD", "OPTIONS"}
_PREFIXES = ("/api/swarm-out", "/api/hive", "/api/aws-account")


def _app_routes() -> "set[tuple[str, str]]":
    from main import app
    out = set()
    for r in app.routes:
        path = getattr(r, "path", "")
        if path.startswith(_PREFIXES):
            for m in sorted(getattr(r, "methods", None) or ()):
                if m not in _SKIP_METHODS:
                    out.add((m, path))
    return out


def test_every_route_is_a_row_and_every_row_a_route():
    routes = _app_routes()
    assert routes, "no routes found under the prefixes"
    rows = {(op.method, op.path) for op in swarm_out_ops.ops()}
    for method, path in routes:
        if path in swarm_out_ops.WILDCARD_ROUTES:
            prefix = swarm_out_ops.WILDCARD_ROUTES[path]
            assert any(op.name.startswith(prefix) and op.method == method
                       for op in swarm_out_ops.ops()), (method, path)
            continue
        assert (method, path) in rows, f"{method} {path} has no row in core/swarm_out_ops.py"
    # no stale rows: every hand-written row is served
    from core.swarm_out_remote import ROUTES
    proxied = {(r.method, f"/api/swarm-out/remote/{{sid}}/{r.template}") for r in ROUTES}
    for op in swarm_out_ops.ops():
        assert (op.method, op.path) in routes | proxied, f"stale row {op.name}"


def test_proxy_writes_are_the_persons_and_reads_the_owner_agents_too():
    from core.swarm_out_remote import ROUTES
    rows = {(op.method, op.path): op for op in swarm_out_ops.ops()}
    for r in ROUTES:
        op = rows[(r.method, f"/api/swarm-out/remote/{{sid}}/{r.template}")]
        want = {PERSON, OWNER} if r.method == "GET" else {PERSON}
        assert op.callers == want, op.name


def test_only_the_person_reads_what_the_owner_session_says():
    """``run.owner`` shows another session's title and last words: the route function has no
    check of its own, the row is what keeps an agent's or a job's key out."""
    from core import caller_policy
    from core.caller_identity import PERSON as THE_PERSON, Caller, NotThePerson
    path = "/api/swarm-out/runs/so_aaaaaaaaaaaa/owner"
    assert swarm_out_ops.match("GET", path).callers == {PERSON}
    for caller in (Caller("agent", "s-any00001"), Caller("job", "job-x")):
        with pytest.raises(NotThePerson):
            caller_policy._decide("GET", path, caller)
    caller_policy._decide("GET", path, THE_PERSON)


def test_names_are_unique_and_rows_well_formed():
    names = [op.name for op in swarm_out_ops.ops()]
    assert len(names) == len(set(names))
    for op in swarm_out_ops.ops():
        assert op.callers and "restricted_agent" not in op.callers, op.name
        assert op.weight in {"read", "change", "irreversible", "off_machine"}, op.name
        if op.weight in {"irreversible", "off_machine"} and op.name not in _AGENT_IRREVERSIBLE:
            # the design's rule: what is irreversible or leaves the machine is the person's
            # (dispatching a task is an owner-agent exception, design §5.1; the commands on
            # a run the agent dispatched are the others, each limited by
            # core/swarm_out_actor: design 2026-10-31-swarm-out-agent-owns-its-runs §2.1)
            assert OWNER not in op.callers, op.name


#: the irreversible ops an owner agent may call, and only these
_AGENT_IRREVERSIBLE = {"task.dispatch", "task.dispatch_batch", "run.accept", "run.return_land",
                       "run.discard",
                       # the agent's record of a landing it made by hand, checked by git
                       # here before the run settles
                       "run.landed_by_hand",
                       # settling a run held back only by files that never came back: a
                       # recorded decision of the agent that answers for the run
                       "run.settle_without_files",
                       # the dispatching agent's own answer to a wait it answers for (design
                       # 2026-10-31-hive-approvals): the Hive takes it only for those classes
                       "ask.answer_host", "hive.start",
                       # the ship loop: rerunning a red's failed jobs once (a counter),
                       # given by the owner of a landing in the red or its steward
                       "ship.rerun",
                       # one command on a Hive (core/swarm_exec): what a dispatch may do, less
                       "exec.start",
                       # a standby round of the elastic Hive (turn on, update, repair): the
                       # Host's own standby, which never passes the person's turn-off
                       "hive.elastic.standby_round"}


def test_the_agents_irreversible_ops_are_exactly_the_listed_ones():
    got = {op.name for op in swarm_out_ops.ops()
           if OWNER in op.callers and op.weight in {"irreversible", "off_machine"}}
    assert got == _AGENT_IRREVERSIBLE


def test_only_restart_widens_the_agents_hive_rights():
    """The owner agent restarts a Hive only through restart-hive (agent-limited, so a direct
    call stays refused, and the refusal names the command); stopping, creating, deleting,
    making a Hive login key and rotating the Host's stay the person's (revoking a key may be the agent's), and the person keeps Stop and Start."""
    by_name = {op.name: op for op in swarm_out_ops.ops()}
    restart = by_name["hive.restart"]
    assert OWNER in restart.callers and "hive.restart" in swarm_out_ops.AGENT_LIMITED
    for name in ("hive.stop", "hive.create", "hive.delete",
                 "hive.access.add", "hive.access.rotate_host_key",
                 "hive.account.create", "hive.account.delete"):
        assert by_name[name].callers == {PERSON}, name
    assert PERSON in by_name["hive.start"].callers
    # beyond reads, the owner agent's Hive rights are exactly these: restart, start, and
    # keeping a Hive up to date (an EC2 Hive's update, an SSH machine's update to this
    # Host's build, the elastic Hive's image update), revoking a login key and replacing
    # the origin secret (neither grants anyone access), and a machine's alias (a label only)
    hive_agent = {op.name for op in swarm_out_ops.ops()
                  if op.name.startswith("hive.") and OWNER in op.callers and op.weight != "read"}
    assert hive_agent == {"hive.restart", "hive.start", "hive.update", "hive.ssh.update", "hive.elastic.update",
                          "hive.elastic.standby_round", "hive.idle_stop", "hive.alias",
                          "hive.access.revoke", "hive.origin_secret.rotate"}, hive_agent
    # who may log in: the agent may revoke a key (it only takes access away); making a key,
    # listing (same path as making one) and rotating the Host's stay the person's
    assert OWNER in by_name["hive.access.revoke"].callers
    for name in ("hive.access.add", "hive.access.list", "hive.access.rotate_host_key"):
        assert by_name[name].callers == {PERSON}, name
    # one Hive's idle stop is a setting (it starts and stops nothing), set only through idle-stop
    assert "hive.idle_stop" in swarm_out_ops.AGENT_LIMITED
    by_name = {op.name: op for op in swarm_out_ops.ops()}
    for name in ("hive.elastic.enable", "hive.elastic.disable"):          # costs money / deletes
        assert by_name[name].callers == {PERSON}, name
    # its status read: as the Hive list (GET /api/hive/instances), the person's
    assert by_name["hive.elastic.status"].callers == by_name["hive.instance.list"].callers == {PERSON}
    # an AgentCore Hive's busy answer is served by a Hive, called by no agent
    assert by_name["hive.serve.busy"].callers == by_name["hive.serve.usage"].callers
    d = _user_only_deny("curl -s -X POST http://127.0.0.1:18321/api/hive/instances/i1/restart")
    assert d is not None and "scripts.swarm_out restart-hive --hive" in d["hookSpecificOutput"]["permissionDecisionReason"]


_SAMPLE = {"dispatch_id": "so_0123456789ab", "exec_id": "ex_0123456789ab", "run_id": "run_0123456789ab", "sid": "s-abc123", "hive_id": "hv1",
           "session_id": "s-abc123", "request_id": "req1", "account_id": "acc1",
           "instance_id": "inst1", "location_id": "loc1", "machine_id": "m1", "brain": "SwarmAI", "work_id": "w1", "key": "k1",
           "seq": "3", "client_id": "c1", "task_id": "t1", "user": "alice", "bot_id": "inbox-bot",
           "plan_id": "pl_0123abcd"}


def _concrete(template: str) -> str:
    return re.sub(r"\{([^}:]+)(?::[^}]+)?\}", lambda m: _SAMPLE[m.group(1)], template)


def _spellings(path: str) -> "list[str]":
    url = f"http://127.0.0.1:18321{path}"
    half = len(url) // 2
    return [
        f"curl -s -X POST {url}",
        f"curl -s '{url}?x=1'",
        f"curl -s {url}/",
        f'curl -s "{url}"',
        f"curl -s {url.replace('/api/', '/%61pi/', 1)}",
        f"curl -s {url.replace('/api/', '/api/zz/../', 1)}",
        f"curl -s {url.replace('/api/', '/api/./', 1)}",
        f"curl -s \"{url[:half]}\"'{url[half:]}'",
        f"curl -sL {url}//",
        f"curl -sL {url}%2F%2F",
        f"curl -s {url.replace('/api/', '//api//', 1)}",
        f"curl -s {url.replace('/api/swarm-out/remote/s-abc123/', '/api/swarm-out/remote/s-abc123//', 1)}",
        f"for u in {url},x; do curl $u; done",
        f"curl -s {url}.",
        f"curl -s {url}:",
        f"X=({url}]; curl $X",
        f"curl -s {{u:{url}}}",
        f"C=curl; $C {url}",
        f"cu\\rl -s {url}",
        f"python3 - <<'EOF'\nimport urllib.request as u\nu.urlopen('{url}')\nEOF",
        f"node -e \"fetch('{url}', {{method: 'POST'}})\"",
        f"python3 -c \"import urllib.request as u; u.urlopen('{url}')\"",
    ]


@pytest.mark.parametrize("op", [o for o in swarm_out_ops.ops()
                                if o.name in swarm_out_ops.AGENT_LIMITED],
                         ids=lambda o: o.name)
def test_agent_limited_ops_are_pointed_at_the_cli_in_every_spelling(op):
    """The commands on a run the agent gives through the CLI only: the CLI checks what
    the route does not (design 2026-10-31-swarm-out-agent-owns-its-runs §9)."""
    path = _concrete(op.path)
    for cmd in _spellings(path):
        d = _user_only_deny(cmd)
        assert d is not None, cmd
        assert d["hookSpecificOutput"]["permissionDecision"] == "deny"


@pytest.mark.parametrize("op", [o for o in swarm_out_ops.ops()
                                if OWNER in o.callers and o.name not in swarm_out_ops.AGENT_LIMITED],
                         ids=lambda o: o.name)
def test_owner_agent_ops_are_not_denied(op):
    url = f"http://127.0.0.1:18321{_concrete(op.path)}"
    # an id written as a shell variable, a Python f-string field, or with a dot
    as_var = re.sub(r"\{([^}:]+)(?::[^}]+)?\}", lambda m: "${" + m.group(1).upper() + "}", op.path)
    as_field = re.sub(r"\{([^}:]+)(?::[^}]+)?\}", lambda m: "{" + m.group(1) + "}", op.path)
    as_dot = re.sub(r"\{([^}:]+)(?::[^}]+)?\}", "i.1", op.path)
    for cmd in (f"curl -s {url}", f"curl -s '{url}?x=1'", f'curl -s -X {op.method} "{url}"',
                f'curl -s "http://127.0.0.1:18321{as_var}"',
                f"python3 -c \"import requests; requests.get(f'{{B}}{as_field}')\"",
                f"curl -s http://127.0.0.1:18321{as_dot}"):
        assert _user_only_deny(cmd) is None, cmd


def test_the_deny_names_the_op_and_reaches_the_hook_decision():
    cmd = "curl -s -X POST http://127.0.0.1:18321/api/swarm-out/runs/so_0123456789ab/" + "discard"
    d = _decide("sess-1", cmd, {"command": cmd})
    assert d is not None
    assert "run.discard" in d["hookSpecificOutput"]["permissionDecisionReason"]


@pytest.mark.parametrize("cmd", [
    "rg -n '/api/hive/instances' desktop/src",
    "grep -rn /api/swarm-out/runs/x/discard docs/",
    "cat docs/design/x.md | grep /api/ingestion/redact",
    "sed -n 1,40p core/x.py  # /api/pipelines/run_1/decision",
    # a file being written whose text names the route and even a curl line
    "cat > /tmp/notes.md <<'EOF'\nrun: curl -X POST http://127.0.0.1:18321/api/swarm-out/runs/so_1/discard\nEOF",
    "python3 - <<'EOF'\np='t.py'; s=open(p).read(); s=s.replace('a', 'curl http://h/api/hive/instances/i/credentials'); open(p,'w').write(s)\nEOF",
])
def test_naming_a_route_without_calling_it_is_not_judged(cmd):
    assert _user_only_deny(cmd) is None, cmd


def test_a_path_continuing_past_the_op_is_not_the_op():
    assert _user_only_deny("curl http://127.0.0.1:18321/api/swarm-out/runs/x/stop-all") is None
    assert _user_only_deny("curl http://127.0.0.1:18321/api/swarm-out/runs/x/stopx") is None
    assert _user_only_deny("curl http://127.0.0.1:18321/api/hive/instances//i1/brains") is None


def test_the_proxy_routes_only_canonical_paths():
    from core.swarm_out_remote import RemoteError, match_route
    assert match_route("POST", "chat/stop/s1", "s1")[1] == "/api/chat/stop/s1"
    for bad in ("/chat/stop/s1", "chat/stop/s1/", "chat//stop/s1", "chat/stop/s1//"):
        with pytest.raises(RemoteError):
            match_route("POST", bad, "s1")


def test_match_finds_the_op_of_a_concrete_request():
    assert swarm_out_ops.match("POST", "/api/swarm-out/runs/so_0123456789ab/discard").name == "run.discard"
    assert swarm_out_ops.match("GET", "/api/swarm-out/runs/so_0123456789ab/discard") is None
    assert swarm_out_ops.match("GET", "/api/hive/instances/i1/access").name == "hive.access.list"
    assert swarm_out_ops.match("DELETE", "/api/hive/instances/i1/access/alice").name == "hive.access.revoke"
    assert swarm_out_ops.match("GET", "/api/hive/instances/i1/credentials") is None


# ── invariant 4: the CLI calls only the owner agent's ops ──

_CLI_ARGS = {
    "route": ["--task", "x"],
    "spec": ["--task", "x", "--brain", "B", "--acceptance", "a", "--execution", "native",
             "--returns", "answer"],
    "dispatch": ["--task", "x", "--brain", "B", "--acceptance", "a", "--execution", "native",
                 "--returns", "answer", "--title", "t", "--revision", "r"],
    "runs": [],
    "hives": [], "elastic-standby": [],
    "stay": ["--why", "local", "--here", "h", "--rest", "r", "--note", "n"],
    "update-hive": ["--hive", "h1"],
    "read": ["so_0123456789ab"],
    "diagnose": ["so_0123456789ab"],
    "watch": ["so_0123456789ab", "--since", "e30="],
    "card": ["so_0123456789ab", "req1"],
    "wait": ["so_0123456789ab", "req1"],
    "answer": ["so_0123456789ab", "req1", "--pick", "A", "--why", "w"],
    "escalate": ["so_0123456789ab", "req1", "--why", "w"],
    "start-hive": ["--hive", "h1"],
    "restart-hive": ["--hive", "h1"],
    "idle-stop": ["--hive", "h1", "--minutes", "always"],
    "alias": ["--hive", "h1", "--alias", "Dev A"],
    "accept": ["so_0123456789ab", "--why", "w", "--ended-at", "2026-10-31T00:00:00Z"],
    "stop": ["so_0123456789ab", "--why", "w"],
    "return-prepare": ["so_0123456789ab", "--why", "w", "--url", "https://x/y.git"],
    "return-land": ["so_0123456789ab", "--why", "w", "--key", "k", "--tip", "t", "--summary-file", __file__],
    "rerun": ["so_0123456789ab", "--why", "w", "--text-file", __file__],
    "discard": ["so_0123456789ab", "--why", "w"],
    "settle-without-files": ["so_0123456789ab", "--why", "w"],
    "adopt": ["so_0123456789ab", "--why", "w"],
    "ask-person": ["so_0123456789ab", "--decide", "keep it?", "--judgment", "fine", "--why", "a preference"],
    "reverted": ["so_0123456789ab", "--commit", "abc123", "--why", "reverted it"],
    "landed-by-hand": ["so_0123456789ab", "--commit", "abc1234", "--why", "resolved the conflict"],
    # writes a plan and sends one batch (its calls go through _json): driven in
    # test_plan_commands_call_only_owner_agent_ops
    "dispatch-many": ["--title", "t", "--file", "<specs>"],
    # one call for show; write and dispatch are driven in test_plan_commands_call_only_owner_agent_ops
    "plan": ["show"],
    # one call for status; rerun, fixed and reverted are driven in test_ship_commands_call_only_owner_agent_ops
    "ship": ["status"],
    # a scheduled job's command, not an agent's: test_job_message_is_a_jobs_call_not_an_agents
    "job-message": ["--job", "j", "--text-file", __file__],
    # a command of its own (scripts/swarm_exec_cli): test_exec_calls_only_owner_agent_ops
    "exec": ["--", "true"],
}
#: the CLI commands a scheduled job gives, never the owner agent
_JOB_CLI = {"job-message"}


def test_job_message_is_a_jobs_call_not_an_agents():
    """``job-message`` calls the one op a job run and the person may call, and an agent
    may not: the agent in the Swarm Out session dispatches the work, the job only hands it in."""
    op = swarm_out_ops.match("POST", "/api/swarm-out/hub/job-message")
    assert op.name == "hub.job_message"
    assert op.callers == {PERSON, swarm_out_ops.JOB}
    assert {o.name for o in swarm_out_ops.ops() if swarm_out_ops.JOB in o.callers} == {"hub.job_message"}


def test_exec_calls_only_owner_agent_ops(monkeypatch, tmp_path):
    from core.knowledge_cli import RESTRICTED_ENV
    from scripts import swarm_exec_cli, swarm_out as cli
    monkeypatch.delenv(RESTRICTED_ENV, raising=False)
    calls: list = []
    row = {"id": "ex_0123456789ab", "hive": "h1", "log": "/l", "state": "ended", "outcome": "exited", "exit_code": 0,
           "seconds": 1.0, "cap_s": 60, "data": "", "size": 0}
    monkeypatch.setattr(swarm_exec_cli, "_ask", lambda m, path, *a, **k: calls.append((m, path)) or row)
    for args in (["--", "true"], ["--attach", row["id"]], ["--stop", row["id"]]):
        assert cli.main(["exec", *args]) == 0
    ops = [swarm_out_ops.match(m, "/api/swarm-out" + path.split("?")[0]) for m, path in calls]
    assert [op.name for op in ops] == ["exec.start", "exec.output", "exec.output", "exec.stop"]
    assert all(OWNER in op.callers for op in ops)


def test_cli_calls_only_owner_agent_ops(monkeypatch, tmp_path):
    from scripts import swarm_out as cli
    specs = tmp_path / "specs.json"
    specs.write_text(json.dumps([{"title": "t", "brain": "B", "task": "x", "acceptance": "a",
                                  "execution": "native", "returns": "answer", "revision": "r"}]))
    monkeypatch.setitem(_CLI_ARGS, "dispatch-many", ["--file", str(specs)])
    from core.knowledge_cli import RESTRICTED_ENV
    monkeypatch.delenv(RESTRICTED_ENV, raising=False)
    sub = next(a for a in cli._parser()._actions if a.dest == "cmd")
    assert set(sub.choices) == set(_CLI_ARGS), "a new CLI subcommand: add it here"
    calls: list = []
    fetched: list = []
    monkeypatch.setenv("SWARM_APP_SESSION_ID", "s-abc123")
    monkeypatch.setattr(cli, "UPDATE_EVERY_S", 0)
    monkeypatch.setattr(cli, "RESTART_EVERY_S", 0)
    monkeypatch.setattr(cli, "_host_version", lambda: "2.4.0")
    # /fleet: h1 takes this Host's runs once updated (capable) and is not running now,
    # so start-hive may start it (restart-hive needs it running and idle); /hives: it runs
    # again after the update
    fleet_status = {"now": "stopped"}
    monkeypatch.setattr(cli, "_fetch", lambda path: fetched.append(path) or {
        # ``version``: the Host's (2.4.0), what update-hive checks it reached
        "hives": [{"id": "inst1", "name": "h1", "open_runs": 0, "capable": True, "streaming": 0, "version": "2.4.0",
                   "status": fleet_status["now"] if path == "/fleet" else "running"}],
        "runs": [{"dispatch_id": "so_0123456789ab", "hive_id": "inst1", "session_id": "s1"}], "asks": []})
    monkeypatch.setattr(cli, "_call", lambda method, path, *a, api="swarm-out", **k:
                        calls.append((method, f"/api/{api}{path}")) or 0)
    # a dispatch first asks which plans this session answers for (it has none); any
    # other call through _json would bypass the op-row check below
    asked: list = []

    def plans_only(method, path, *a, **k):
        assert (method, path) == ("GET", "/plans?session=s-abc123"), (method, path)
        asked.append((method, f"/api/swarm-out{path}"))
        return {"plans": []}
    monkeypatch.setattr(cli, "_json", plans_only)
    for name, args in _CLI_ARGS.items():
        if name in ("dispatch-many", "exec") or name in _JOB_CLI:
            continue
        fleet_status["now"] = "running" if name == "restart-hive" else "stopped"
        before = len(calls)
        assert cli.main([name, *args]) == 0
        assert len(calls) == before + 1, name
        for method, path in calls[before:]:
            op = swarm_out_ops.match(method, path.split("?")[0])
            assert op is not None, (name, method, path)
            assert OWNER in op.callers, (name, op.name)
    assert asked == [("GET", "/api/swarm-out/plans?session=s-abc123")]
    assert OWNER in swarm_out_ops.match("GET", "/api/swarm-out/plans").callers


def test_ship_commands_call_only_owner_agent_ops(monkeypatch):
    """Every ``swarm_out ship`` subcommand calls one op the owner agent may call."""
    from scripts import swarm_out as cli
    from core.knowledge_cli import RESTRICTED_ENV
    monkeypatch.delenv(RESTRICTED_ENV, raising=False)
    calls: list = []
    monkeypatch.setattr(cli, "_call", lambda method, path, *a, api="swarm-out", **k:
                        calls.append((method, f"/api/{api}{path}", a[0] if a else k.get("body"))) or 0)
    red = "a" * 40
    for argv in (["status", "--repo", "rel/dir"], ["rerun", "--red", red, "--repo", "rel/dir"],
                 ["fixed", "--red", red, "--landing", "l_0123456789abcdef", "--why", "w"],
                 ["reverted", "--red", red, "--commit", "b" * 40, "--why", "w"]):
        before = len(calls)
        assert cli.main(["ship", *argv]) == 0
        assert len(calls) == before + 1, argv
        method, path, _body = calls[-1]
        op = swarm_out_ops.match(method, path.split("?")[0])
        assert op is not None and op.name == f"ship.{argv[0]}" and OWNER in op.callers, argv
    # a relative --repo is this command's: sent absolute (the daemon's cwd is not the caller's)
    import os
    import urllib.parse
    want = os.path.abspath("rel/dir")
    assert calls[0][1].endswith("?repo=" + urllib.parse.quote(want))
    assert calls[1][2]["repo"] == want


def test_plan_commands_call_only_owner_agent_ops(monkeypatch, tmp_path):
    """``plan write`` (one POST /plans), ``plan dispatch`` (the plans, then each
    package's /spec and one /dispatch/batch naming the plan) and ``dispatch-many`` (each
    /spec, POST /plans, one /dispatch/batch, the plans) call only the owner agent's ops."""
    from scripts import swarm_out as cli
    from core.knowledge_cli import RESTRICTED_ENV
    monkeypatch.delenv(RESTRICTED_ENV, raising=False)
    monkeypatch.setenv("SWARM_APP_SESSION_ID", "s-abc123")
    plan = tmp_path / "plan.json"
    plan.write_text(json.dumps({"title": "t", "packages": [
        {"wp": "W1", "title": "a", "brain": "B", "task": "x", "acceptance": "a", "execution": "native",
         "returns": "answer"}]}))
    calls: list = []
    monkeypatch.setattr(cli, "_call", lambda method, path, *a, api="swarm-out", **k:
                        calls.append((method, f"/api/{api}{path}")) or 0)
    view = {"plan": "pl_0123abcd", "done": False, "text": "plan pl_0123abcd",
            "packages": [{"wp": "W1", "title": "a", "brain": "B", "task": "x", "acceptance": "a",
                          "execution": "native", "returns": "answer", "state": "ready"}]}

    def fake(method, path, body=None, timeout=120):
        calls.append((method, f"/api/swarm-out{path}"))
        if path.startswith("/plans") and method == "GET":
            return {"plans": [view]}
        if path == "/spec":
            return {"spec": {"revision": "r"}, "refusals": []}
        if path.startswith("/plans"):
            return {"ok": True, "plan": view} if method == "POST" else {"plans": [view]}
        assert path == "/dispatch/batch"
        assert all(i["plan"] == "pl_0123abcd" and i["wp"] == "W1" for i in body["items"])
        return {"results": [{"index": k, "ok": True, "dispatch_id": "so_0123456789ab", "hive": "h1"}
                            for k, _i in enumerate(body["items"])]}
    monkeypatch.setattr(cli, "_json", fake)
    assert cli.main(["plan", "write", "--new", "--file", str(plan)]) == 0
    # --again on a package that never went out says so, before any spec or dispatch
    note = tmp_path / "note.txt"
    note.write_text("do it better")
    assert cli.main(["plan", "dispatch", "--again", "W1", "--note-file", str(note)]) == 1
    assert [m for m, _p in calls].count("POST") == 1
    assert cli.main(["plan", "dispatch", "W1"]) == 0
    assert [m for m, _p in calls].count("POST") == 3          # /plans, /spec, /dispatch/batch
    many = tmp_path / "many.json"
    many.write_text(json.dumps([{"title": "a", "brain": "B", "task": "x", "acceptance": "a",
                                 "execution": "native", "returns": "answer"}]))
    assert cli.main(["dispatch-many", "--title", "t", "--new", "--file", str(many)]) == 0
    assert [m for m, _p in calls].count("POST") == 6          # + /spec, /plans, /dispatch/batch
    for method, path in calls:
        op = swarm_out_ops.match(method, path.split("?")[0])
        assert op is not None and OWNER in op.callers, (method, path)


# ── invariant 4 for the second caller: a Swarm Run's ``pipeline-v1 child`` commands ──

_DID = "{did}"          # the child the run dispatched (filled in when it is known)
#: every child subcommand, in the order they are driven (plan and dispatch first: the
#: others act on the child dispatch sent)
_CHILD_ARGS = {
    "plan": ["--file", "-"],
    "dispatch": ["W1"],
    "status": [],
    "card": [_DID, "req1"],
    "answer": [_DID, "req1", "--pick", "A", "--why", "w"],
    "escalate": [_DID, "req1", "--why", "w"],
    "accept": [_DID, "--why", "w", "--ended-at", "t1"],
    "rerun": [_DID, "--why", "w", "--text-file", __file__],
    "stop": [_DID, "--why", "w"],
    "discard": [_DID, "--why", "w"],
    "merge": [_DID],
    "apply": [],
}
#: the child subcommands that call no daemon route (apply lays the merged chain in, locally)
_CHILD_NO_DAEMON = {"apply"}
#: those that end in a refusal here: merge's prepare is refused by the fake, so nothing
#: is merged and apply has nothing to lay in (each route was still called and checked)
_CHILD_REFUSED = {"merge", "apply"}


def _child_subcommands() -> "set[str]":
    from core.run_protocol import cli_commands
    top = next(a for a in cli_commands.parser()._actions if getattr(a, "choices", None)
               and "child" in a.choices)
    child = top.choices["child"]
    sub = next(a for a in child._actions if a.dest == "child_command")
    return set(sub.choices)


@pytest.fixture
def child_run(tmp_path, monkeypatch):
    from core.run_protocol import child_cli
    from core.knowledge_cli import RESTRICTED_ENV
    from tests.pipeline_v1_rig import Rig
    from tests.test_swarm_run_cli import FakeDaemon
    monkeypatch.delenv(RESTRICTED_ENV, raising=False)
    rig = Rig(tmp_path, monkeypatch, profile="direct")
    rig.create()
    fake = FakeDaemon()
    monkeypatch.setattr(child_cli, "_http", fake)
    return rig, fake


def _child_argv(name: str, did: str) -> "list[str]":
    return [name, *(did if a == _DID else a for a in _CHILD_ARGS[name])]


def test_child_commands_call_only_owner_agent_ops(child_run):
    """Every route a ``pipeline-v1 child`` subcommand sends through ``child_cli._http`` is
    a registry row the owner agent may call; a new subcommand must be added here."""
    import json
    from tests.test_swarm_run_cli import PLAN, _exec
    assert _child_subcommands() == set(_CHILD_ARGS), "a new child subcommand: add it here"
    rig, fake = child_run
    did = "so_0123456789ab"
    for name in _CHILD_ARGS:
        if name == "merge":
            fake.prepared[did] = {"ok": False, "detail": "not prepared in this test"}
        before = len(fake.calls)
        out = _exec(rig, *_child_argv(name, did), stdin=json.dumps(PLAN) if name == "plan" else None)
        assert (out.get("ok") is False) == (name in _CHILD_REFUSED), (name, out)
        if name == "dispatch":
            did = out["dispatched"][0]["dispatch_id"]
        sent = fake.calls[before:]
        assert bool(sent) == (name not in _CHILD_NO_DAEMON), (name, sent)
        for method, path, _body in sent:
            op = swarm_out_ops.match(method, f"/api/swarm-out{path}")
            assert op is not None, (name, method, path)
            assert OWNER in op.callers, (name, op.name)


def test_child_commands_refuse_a_non_owner_channel_session(child_run, monkeypatch):
    """Like ``scripts.swarm_out``: a channel session that owns the lead run still never
    reaches the owner's Hives, and nothing is written (the plan included)."""
    import json
    from core.knowledge_cli import RESTRICTED_ENV
    from tests.test_swarm_run_cli import PLAN, _exec
    rig, fake = child_run
    monkeypatch.setenv(RESTRICTED_ENV, "1")
    for name in sorted(_child_subcommands()):
        out = _exec(rig, *_child_argv(name, "so_0123456789ab"),
                    stdin=json.dumps(PLAN) if name == "plan" else None)
        assert out["ok"] is False and "only available to the owner" in out["error"], (name, out)
    assert fake.calls == []
    assert not (rig.engine().run_dir / "children.json").exists()
    assert not (rig.engine().run_dir / "children.sent.json").exists()
    # an emptied variable is still a restricted session (`VAR= pipeline-v1 child ...`)
    monkeypatch.setenv(RESTRICTED_ENV, "")
    assert _exec(rig, "status")["ok"] is False and fake.calls == []


# ── a plain file write is the one heredoc whose body is never run ─────────────
_URL = "http://127.0.0.1:18321/api/swarm-out/runs/so_0123456789ab/" + "discard"
_CODE = "import httpx\nhttpx.post('" + _URL + "')\n"


@pytest.mark.parametrize("cmd", [
    # the command this check refused while code naming the route was appended to a test
    "cat >> tests/t.py <<'EOF'\nasync with httpx.AsyncClient() as c:\n    await c.post('/api/swarm-out/runs/so_1/discard')\nEOF",
    "cat > /tmp/x.py <<'EOF'\n" + _CODE + "EOF",
    "cat <<'EOF' > /tmp/x.py\n" + _CODE + "EOF",
    "cat > /tmp/x.py <<\"EOF\"\n" + _CODE + "EOF",
    "tee -a /tmp/x.py <<'EOF' > /dev/null\n" + _CODE + "EOF",
])
def test_a_plain_file_write_of_code_naming_a_route_is_not_a_call(cmd):
    assert _user_only_deny(cmd) is None, cmd


@pytest.mark.parametrize("cmd", [
    "cat > /tmp/x.py <<'EOF'\n" + _CODE + "EOF\npython3 /tmp/x.py",                 # written, then run
    "cat > /tmp/x.py <<'EOF' && python3 /tmp/x.py\n" + _CODE + "EOF",
    "tee /tmp/x.py <<'EOF' >/dev/null && python3 /tmp/x.py\n" + _CODE + "EOF",
    "cat > /tmp/x <<EOF\n$(python3 -c \"import httpx; httpx.post('" + _URL + "')\")\nEOF",   # unquoted: expanded
    "cat <<'EOF' | python3 -\n" + _CODE + "EOF",                                     # piped into code
    "cat <<'EOF' > >(python3 -)\n" + _CODE + "EOF",
    "tee >(python3 -) <<'EOF'\n" + _CODE + "EOF",
    "cat <<'EOF' \\\n| python3 -\n" + _CODE + "EOF",                                # a continuation
    "cat > /tmp/x <<'EOF'\nx\nEOF\npython3 -c \"import httpx; httpx.post('" + _URL + "')\"\nEOF",
    "cat > $(python3 -c \"import httpx; httpx.post('" + _URL + "')\") <<'EOF'\nx\nEOF",
    "python3 - <<'EOF'\nold = \"httpx.post('/api/swarm-out/runs/so_1/discard')\"\nEOF",             # an edit script: use Write
    "bash -c \"$(cat <<'EOF'\n" + _CODE + "EOF\n)\"",
    "true; cat > /tmp/x.py <<'EOF'\n" + _CODE + "EOF",
])
def test_anything_but_the_plain_file_write_still_reads_its_heredoc(cmd):
    assert _user_only_deny(cmd) is not None, cmd


def test_a_refusal_says_how_to_write_text_that_names_a_route():
    d = _user_only_deny("curl -X POST " + _URL)
    assert "Write or Edit tool" in d["hookSpecificOutput"]["permissionDecisionReason"]


@pytest.mark.parametrize("cmd", [
    # each of these makes bash or zsh end the heredoc early, or read it otherwise, and run
    # the next line; checked against both shells with a harmless command in its place
    "cat > /tmp/x <<'EOF'\r\nx\r\nEOF\r\ncurl -X POST " + _URL + "\r\nEOF\n",
    "cat > /tmp/x <<'EOF'\nx\nEOF\r\ncurl -X POST " + _URL + "\nEOF\n",
    "cat > /tmp/x <<-'EOF'\nx\n\tEOF\ncurl -X POST " + _URL + "\nEOF\n",
    "cat > /tmp/x <<'EOF'\nx\\\nEOF\ncurl -X POST " + _URL + "\nEOF\n",
    "cat > /tmp/x <<'EOF' <<'E2'\nx\nEOF\ncurl -X POST " + _URL + "\nE2\n",
    "cat > /tmp/x <<'EOF\"\nx\nEOF\n",
])
def test_a_heredoc_the_shell_may_end_elsewhere_is_not_a_plain_write(cmd):
    from core.run_owner_gate import _only_writes_a_file
    assert not _only_writes_a_file(cmd), cmd


def test_the_agent_may_read_the_elastic_hive_state():
    """The Host keeps the elastic Hive on standby by itself; the dispatching agent reads it
    in the Hive list it already reads (hive.list: core/swarm_out.hives). GET /api/hive/elastic
    stays the person's with turning on and off (no agent overrides the turn-off)."""
    by_name = {op.name: op for op in swarm_out_ops.ops()}
    assert OWNER in by_name["hive.list"].callers
    for name in ("hive.elastic.status", "hive.elastic.enable", "hive.elastic.disable"):
        assert by_name[name].callers == {PERSON}, name
    assert _user_only_deny("curl -s http://127.0.0.1:18321/api/swarm-out/hives") is None
    # the agent runs a standby round itself (turn on, update, repair), never past the turn-off
    assert by_name["hive.elastic.standby_round"].callers == {PERSON, OWNER}
    assert _user_only_deny("curl -s -X POST http://127.0.0.1:18321/api/swarm-out/elastic/standby") is None
    # nor through the settings route
    from routers.settings import WRITABLE_KEYS
    assert "hive_elastic_standby" not in WRITABLE_KEYS


def test_idle_stop_sends_the_policy_the_person_asked_for(monkeypatch):
    """idle-stop maps always -> 0, default -> null, a number -> itself, and PUTs it to the
    one Hive's idle-stop route (an owner-agent op)."""
    from scripts import swarm_out as cli
    from core.knowledge_cli import RESTRICTED_ENV
    monkeypatch.delenv(RESTRICTED_ENV, raising=False)
    monkeypatch.setattr(cli, "_fetch", lambda path: {"hives": [{"id": "inst1", "name": "h1"}]})
    sent: list = []
    monkeypatch.setattr(cli, "_call", lambda method, path, body=None, *a, api="swarm-out", **k:
                        sent.append((method, f"/api/{api}{path}", body)) or 0)
    for word, want in (("always", 0), ("default", None), ("90", 90)):
        assert cli.main(["idle-stop", "--hive", "h1", "--minutes", word]) == 0
        assert sent[-1] == ("PUT", "/api/hive/instances/inst1/idle-stop", {"minutes": want})
    op = swarm_out_ops.match("PUT", "/api/hive/instances/inst1/idle-stop")
    assert op is not None and OWNER in op.callers
    import pytest
    with pytest.raises(SystemExit):
        cli.main(["idle-stop", "--hive", "h1", "--minutes", "forever"])


def test_a_plan_is_written_only_through_the_cli():
    """A plan's owner is the session its request names: a direct call could name another
    session's plan, so the gate refuses it and points at `plan write` (only the CLI names
    this session); a read goes through `plan show`."""
    for cmd in ("curl -X POST http://127.0.0.1:18321/api/swarm-out/plans -d @p.json",
                "curl 'http://127.0.0.1:18321/api/swarm-out/plans?session=s-other'"):
        op = swarm_out_ops.agent_limited_match(cmd)
        assert op is not None and op.name in ("plan.write", "plan.view")
        out = _decide("s-abc123", cmd, {"command": cmd})
        assert out is not None and "plan write" in json.dumps(out)
    assert swarm_out_ops.agent_limited_match('"$SWARM_BACKEND_BIN" py -m scripts.swarm_out plan write --file p.json') is None
