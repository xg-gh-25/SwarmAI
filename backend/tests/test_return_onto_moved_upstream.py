"""A Hive run's commits come back on the newest upstream, and a landing that conflicts goes
back to the worker (core/task_upstream on the Hive; core/hive_return and core/return_ways on
the host), end to end on real git: a bare remote, the host's checkout, and the clone the
Hive's own backend prepared (core/hive_workspace).

Questions:
- the upstream moves during the run, with and without an overlap: do the commits come back
  on its newest commit, does every record that lists files name the run's own only, and does
  the landing go on top of it;
- it moves again between the return and the landing, with a conflict: is the first way on a
  ``rerun`` command the CLI and the route take exactly as printed, and does the worker's
  resolution then land;
- a landing whose CI went red goes back the same way, and its fix lands on the landing;
- an upstream that cannot be fetched, a start that is not on it, a rebase left half way:
  what comes back is whole, and says so;
- does ``return-prepare`` print every ``--reviewed`` the landing then needs;
- where do waiting commits sit against the branch (the runs list)?
"""
from __future__ import annotations

import asyncio
import json
import os
import shlex
import shutil
import subprocess
from pathlib import Path

import pytest
import yaml

from core import hive_bundle, hive_return, hive_workspace as hw, return_ways, swarm_out as so
from core import swarm_out_results as sor, swarm_out_settle as st, task_repos, task_upstream

URL = "https://github.com/acme/lib.git"
DID = "so_" + "c" * 12
SID = "session-" + "2" * 8
OWNER = "sess-test-agent"                   # tests.caller_helpers.AGENT
DIR = f"Hive/work/{DID}/repos/lib"


def git(cwd, *args) -> str:
    return subprocess.run(["git", *args], cwd=str(cwd), check=True, capture_output=True, text=True,
                          env={**os.environ, "GIT_EDITOR": "true"}).stdout.strip()


def commit(repo: Path, files: dict[str, str], msg: str) -> str:
    for path, text in files.items():
        (repo / path).parent.mkdir(parents=True, exist_ok=True)
        (repo / path).write_text(text)
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", msg)
    return git(repo, "rev-parse", "HEAD")


class World:
    def __init__(self, tmp: Path, mp) -> None:
        self.tmp, self.mp = tmp, mp
        self.origin, self.host, self.other = tmp / "origin.git", tmp / "host", tmp / "other"
        self.hive_ws, self.ws = tmp / "hive", tmp / "ws"
        self.hive_ws.mkdir()
        self.record: dict | None = None
        self.row = {"dispatch_id": DID, "hive_id": "h", "hive": "explorer", "session_id": SID, "title": "a task",
                    "dispatched_from": OWNER, "sent_at": "2026-12-28T08:00:00Z", "state": "stopped",
                    "state_reason": "idle",
                    "project_agent": {"brain": "Lib", "mode": "code-change", "revision": "r", "delivery": "bundle",
                                      "returns": "commits", "acceptance": "a", "gates": [], "validations": []}}

    def start(self, sha: str | None = None) -> str:
        """The Host sends the task at *sha*; the Hive's backend prepares the clone."""
        sha = sha or git(self.host, "rev-parse", "main")
        self.order = hw.prepare(self.hive_ws, DID, [{"url": URL, "ref": "main", "sha": sha, "name": "lib",
                                                     "access": "write"}])
        self.row["repos"] = [{"url": URL, "ref": "main", "sha": sha, "dir": DIR, "name": "lib", "access": "write"}]
        self.clone = hw.work_path(self.hive_ws, DIR)
        return sha

    def upstream(self, files: dict[str, str], msg: str) -> str:
        """Someone else pushes to the remote."""
        git(self.other, "pull", "-q", "origin", "main")
        sha = commit(self.other, files, msg)
        git(self.other, "push", "-q", "origin", "main")
        return sha

    def bring(self, *args: str) -> int:
        """The worker runs the command its task names."""
        from scripts import task_upstream as cli
        self.mp.setattr(self.pr, "get_swarmws", lambda: self.hive_ws)
        try:
            return cli.main([DID, *args])
        finally:
            self.mp.setattr(self.pr, "get_swarmws", lambda: self.ws)

    def end_turn(self) -> dict:
        """The Hive's turn end: the facts and the bundle, as the host's record then holds them."""
        self.mp.setenv("SWARMAI_MODE", "hive")
        facts = task_repos.repo_facts(str(self.hive_ws), task_repos.parse(hw.task_repos_of(self.order)))
        facts = hive_bundle.seal_bundles(self.hive_ws, SID, hive_bundle.add_bundles(self.hive_ws, SID, facts))
        self.mp.delenv("SWARMAI_MODE")
        drops = sor._Drops()
        self.record = {"records": {"closed": True}, "result": {
            "ended": "completed", "provisional": False, "ended_at": f"t{len(git(self.clone, 'reflog'))}",
            "lessons": None, "work": {"repos": [sor._repo_fact(facts[0], drops)]}}}
        return self.record["result"]["work"]["repos"][0]

    def take_back(self) -> dict:
        return asyncio.run(hive_return.prepare(DID, URL))

    def listed(self) -> dict:
        """The run's row as ``/runs`` has it: its public result, its stage and actions."""
        r = {**self.row, "result": sor.public(self.record, self.row["repos"], self.row["project_agent"], None)}
        d = st.derive(r, self.record)
        return {**r, "stage": d["stage"], "actions": d["actions"], "why": d["why"],
                "settle": {"code": d["code"], "why_not": d["why_not"], "settled": d["settled"]}}


@pytest.fixture
def w(tmp_path, monkeypatch):
    for k, v in {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@x", "GIT_COMMITTER_NAME": "t",
                 "GIT_COMMITTER_EMAIL": "t@x", "GIT_CONFIG_NOSYSTEM": "1", "HOME": str(tmp_path)}.items():
        monkeypatch.setenv(k, v)
    monkeypatch.delenv("SWARMAI_MODE", raising=False)
    w = World(tmp_path, monkeypatch)
    # the repository's URL, reached at the local remote: by the daemon's git and by the agent's
    cfg = tmp_path / "gitconfig"
    cfg.write_text(f'[url "{w.origin}"]\n\tinsteadOf = {URL}\n[init]\n\tdefaultBranch = main\n'
                   "[maintenance]\n\tauto = false\n[gc]\n\tauto = 0\n[core]\n\tfsync = none\n")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(cfg))
    monkeypatch.setattr(hw, "GLOBAL_CONFIG", str(cfg))
    git(tmp_path, "init", "-q", "--bare", str(w.origin))
    git(tmp_path, "clone", "-q", URL, str(w.host))
    commit(w.host, {"a.txt": "1\n2\n3\n", "b.txt": "b\n", "AGENTS.md": "rules\n"}, "start")
    git(w.host, "push", "-q", "-u", "origin", "main")
    git(tmp_path, "clone", "-q", URL, str(w.other))
    brain = w.ws / "Projects" / "Lib"
    brain.mkdir(parents=True)
    (brain / "bindings.yaml").write_text(yaml.safe_dump({"bindings": [{
        "repo": "lib", "kind": "external", "clone": URL, "worktree": str(w.host),
        "delivery_contract": {"remote_kind": "github-pr", "branch": "main", "review_path": "github-pr",
                              "auto_send": "manual-push"}}]}))
    import core.project_registry as pr
    w.pr = pr
    monkeypatch.setattr(pr, "get_swarmws", lambda: w.ws)
    monkeypatch.setattr(so, "_state_dir", lambda: tmp_path / "state")
    monkeypatch.setattr(so, "_read_log", lambda: [w.row])
    monkeypatch.setattr(sor, "load", lambda did: w.record)

    async def download(row, b, dest):
        from core import hive_records
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(hive_records.latest_bundle(w.hive_ws, SID, b["key"]), dest)
    monkeypatch.setattr(hive_return, "_download", download)
    return_ways._KEPT.clear()
    return_ways._FETCHED.clear()
    return w


# ── the upstream moves during the run ────────────────────────────────────────

def test_an_upstream_that_moved_without_overlap_gets_the_commits_on_top_and_lands(w, capsys):
    w.start()
    mine = commit(w.clone, {"a.txt": "1\n2\nmine\n"}, "the run's change")
    tip = w.upstream({"b.txt": "theirs\n", "c.txt": "c\n"}, "someone else")
    assert w.bring() == 0
    said = capsys.readouterr().out
    assert tip[:12] in said and "no file changed on both sides" in said
    fact = w.end_turn()
    # the run's own change only, in the result ...
    assert fact["base"] == tip and fact["commits_total"] == 1 and fact["head"] != mine
    assert [f["path"] for f in fact["files"]] == ["a.txt"]
    # ... and in the take-back
    state = w.take_back()
    assert state["base"] == tip and [f["path"] for f in state["files"]] == ["a.txt"] and len(state["commits"]) == 1
    assert state["standing"]["behind"] == 0
    out = hive_return.land(DID, state["key"], state["tip"])
    assert out["since"] == {"commits": 0, "lacks": 0, "common": [], "tests": "the branch had not moved: nothing to rerun here"}
    assert git(w.host, "rev-parse", "main^") == tip == git(w.host, "rev-parse", "origin/main")
    assert git(w.host, "diff", "--name-only", "main^", "main") == "a.txt"


def test_an_overlap_the_worker_resolved_lands_the_same_way(w, capsys):
    w.start()
    commit(w.clone, {"a.txt": "1\n2\nmine\n"}, "the run's change")
    commit(w.clone, {"d.txt": "d\n"}, "and more of it")
    tip = w.upstream({"a.txt": "1\n2\ntheirs\n"}, "the same line")
    assert w.bring() == 1
    said = capsys.readouterr().out
    assert "conflict in a.txt" in said and "the same line" in said and "git rebase --continue" in said
    assert w.bring() == 1                                  # nothing resolved yet: it says so again
    (w.clone / "a.txt").write_text("1\n2\ntheirs and mine\n")
    git(w.clone, "add", "a.txt")
    git(w.clone, "rebase", "--continue")
    assert w.bring() == 0
    fact = w.end_turn()
    assert fact["base"] == tip and sorted(f["path"] for f in fact["files"]) == ["a.txt", "d.txt"]
    state = w.take_back()
    hive_return.land(DID, state["key"], state["tip"])
    assert git(w.host, "rev-parse", "main^") == tip and (w.host / "a.txt").read_text() == "1\n2\ntheirs and mine\n"


def test_a_landing_says_which_files_both_sides_changed_since(w):
    w.start()
    commit(w.clone, {"a.txt": "mine\n1\n2\n3\n", "d.txt": "d\n"}, "the run's change")
    w.bring()
    w.end_turn()
    w.upstream({"a.txt": "1\n2\n3\ntheirs\n", "b.txt": "x\n"}, "another part of the same file")
    state = w.take_back()
    git(w.host, "pull", "-q", "origin", "main")
    r = w.listed()
    return_ways.attach_standing([r])
    assert [(s["behind"], s["common"]) for s in r["standing"]] == [(1, ["a.txt"])]
    out = hive_return.land(DID, state["key"], state["tip"])
    assert out["since"]["commits"] == 1 and out["since"]["common"] == ["a.txt"]
    assert "run the tests" in out["since"]["tests"]
    assert (w.host / "a.txt").read_text() == "mine\n1\n2\n3\ntheirs\n"


@pytest.mark.parametrize("why", ["a file in the way", "a commit of its own"])
def test_a_landing_that_lacks_what_the_run_was_tested_on_says_its_tests_are_due(w, why):
    """main could not be brought to the upstream the run sits on: the change lands alone, on
    code its worker never ran, so "nothing to rerun" would be false."""
    w.start()
    commit(w.clone, {"a.txt": "mine\n"}, "the run's change")
    w.upstream({"b.txt": "theirs\n"}, "someone else")
    w.bring()
    w.end_turn()
    if why == "a file in the way":
        (w.host / "b.txt").write_text("the person's edit\n")
    else:
        commit(w.host, {"c.txt": "local\n"}, "not on the remote")
    before = git(w.host, "rev-parse", "main")
    state = w.take_back()
    out = hive_return.land(DID, state["key"], state["tip"])
    assert git(w.host, "rev-parse", "main^") == before and out["since"]["lacks"] == 1
    assert "lacks 1 upstream commit" in out["since"]["tests"] and "nothing to rerun" not in out["since"]["tests"]


def test_a_task_sent_from_a_lagging_checkout_lands_though_main_then_got_a_commit(w):
    """The run started at the upstream's commit (main lagged); main then got a commit of its
    own. main never had the run's start, so it did not rewrite it: the change lands alone."""
    start = w.upstream({"b.txt": "theirs\n"}, "someone else")
    git(w.host, "fetch", "-q", "origin")
    w.start(start)
    commit(w.clone, {"a.txt": "mine\n"}, "the run's change")
    w.end_turn()
    local = commit(w.host, {"c.txt": "local\n"}, "not on the remote")
    state = w.take_back()
    assert state["status"] == "prepared" and state["base"] == start
    hive_return.land(DID, state["key"], state["tip"])
    assert git(w.host, "rev-parse", "main^") == local
    assert git(w.host, "diff", "--name-only", local, "main") == "a.txt"


# ── it moves again before the landing, with a conflict ───────────────────────

class _Answer:
    def __init__(self, r):
        self.r, self.status = r, r.status_code

    def read(self, *a):
        return self.r.content

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


@pytest.fixture
def cli(w, monkeypatch):
    """``scripts.swarm_out`` of the dispatching session, answered by the real routes; what a
    re-run would send to the Hive is kept in ``cli.sent``."""
    import io
    import urllib.error
    import urllib.request
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from routers.swarm_out import router
    from scripts import swarm_out as mod
    from tests.caller_helpers import AGENT, with_caller
    app = FastAPI()
    with_caller(app, AGENT)
    app.include_router(router, prefix="/api/swarm-out")
    client, sent = TestClient(app), []

    async def run_row(did):
        return w.listed()

    async def send(did, text, origin, deadline):
        await so._not_closed(did, correcting=True)
        sent.append(text)
        return {"sent": True}
    monkeypatch.setattr(so, "run_row", run_row)
    monkeypatch.setattr(so, "_rerun", send)
    monkeypatch.setattr(so, "_refresh_soon", lambda: None)
    monkeypatch.setattr(mod, "_base", lambda api="swarm-out": "http://x/api/swarm-out")
    from core import swarm_run
    monkeypatch.setattr(swarm_run, "owner_of", lambda row: OWNER)

    def urlopen(req, timeout=None):
        r = client.request(req.get_method(), req.full_url.removeprefix("http://x"), content=req.data,
                           headers={"Content-Type": "application/json"})
        if r.status_code >= 400:
            raise urllib.error.HTTPError(req.full_url, r.status_code, "", {}, io.BytesIO(r.content))
        return _Answer(r)
    monkeypatch.setattr(urllib.request, "urlopen", urlopen)

    def run(line: str) -> int:
        words = shlex.split(line)
        assert words[:4] == ["$SWARM_BACKEND_BIN", "py", "-m", "scripts.swarm_out"]
        return mod.main(words[4:])
    run.sent = sent
    return run


def _land_line(w, state) -> str:
    summary = w.tmp / "summary.md"
    summary.write_text("what it does\n")
    return state["land_command"].replace("<file>", str(summary)).replace("<why>", "reviewed")


def test_a_conflict_answers_with_a_rerun_that_is_accepted_as_printed_and_then_lands(w, cli, capsys):
    start = w.start()
    commit(w.clone, {"a.txt": "1\n2\nmine\n"}, "the run's change")
    assert w.bring() == 0
    w.end_turn()
    state = w.take_back()
    tip = w.upstream({"a.txt": "1\n2\nlater\n"}, "a later change of that line")
    git(w.host, "pull", "-q", "origin", "main")
    capsys.readouterr()
    assert cli(_land_line(w, state)) == 1
    got = capsys.readouterr()
    answer = json.loads(got.out)
    assert "a conflict in a.txt" in answer["detail"] and git(w.host, "rev-parse", "main") == tip
    assert [x["way"] for x in answer["next"]] == ["rerun", "by_hand"]
    # the command as the terminal shows it, not as JSON escapes it
    first = answer["next"][0]["command"]
    assert got.err.strip() == f"next: {first}"
    assert cli(first) == 0
    text, = cli.sent
    assert "Conflicting files: a.txt" in text and tip in text and "a later change of that line" in text
    assert task_repos.upstream_command(DID) in text and start != tip
    # the worker does what it says
    assert w.bring() == 1
    (w.clone / "a.txt").write_text("1\n2\nlater and mine\n")
    git(w.clone, "add", "a.txt")
    git(w.clone, "rebase", "--continue")
    assert w.bring() == 0
    assert w.end_turn()["base"] == tip
    assert cli(_land_line(w, w.take_back())) == 0
    assert git(w.host, "rev-parse", "main^") == tip and (w.host / "a.txt").read_text() == "1\n2\nlater and mine\n"


def test_a_rerun_is_not_offered_when_it_would_be_refused(w, cli):
    w.start()
    commit(w.clone, {"a.txt": "1\n2\nmine\n"}, "the run's change")
    w.bring()
    w.end_turn()
    state = w.take_back()
    local = commit(w.host, {"a.txt": "1\n2\nnot pushed\n"}, "only on this machine")
    c = _conflict_of(state)
    assert c.unpushed == [local]
    assert "first push" in return_ways.after_conflict(DID, c, w.listed())[0]["note"]
    # its Hive is gone: no action offers a re-run
    gone = {**w.listed(), "actions": []}
    ways = return_ways.after_conflict(DID, c, gone)
    assert [x["way"] for x in ways] == ["by_hand"] and "no longer keeps the run" in ways[0]["note"]
    # used up
    from core import swarm_out_actor as act
    a = act.Actor("agent", OWNER, "again")
    for _ in range(act.MAX_AGENT_RERUNS):
        act.reserve_rerun(DID, a)
    assert [x["way"] for x in return_ways.after_conflict(DID, c, w.listed())] == ["by_hand"]


def _conflict_of(state) -> hive_return.ReturnConflict:
    with pytest.raises(hive_return.ReturnConflict) as e:
        hive_return.land(DID, state["key"], state["tip"])
    return e.value


def test_the_worker_goes_onto_what_the_remote_has(w):
    """main also has a commit only this machine has, which is no part of the conflict: the
    worker is sent to the upstream's newest commit, never to one it cannot fetch."""
    w.start()
    commit(w.clone, {"a.txt": "1\n2\nmine\n"}, "the run's change")
    w.end_turn()
    state = w.take_back()
    tip = w.upstream({"a.txt": "1\n2\nlater\n"}, "that line")
    git(w.host, "pull", "-q", "origin", "main")
    local = commit(w.host, {"b.txt": "local\n"}, "not pushed")
    c = _conflict_of(state)
    text = return_ways.conflict_text(DID, c)
    assert c.unpushed == [] and f"Go onto: {tip}" in text and local not in text


def test_a_correction_that_may_have_been_sent_opens_the_landing_again(w, monkeypatch):
    opened = []
    monkeypatch.setattr(st, "reopen_landing", opened.append)
    for error, want in ((so.SwarmOutMaybeSent("it may be running there"), [DID]), (so.SwarmOutError("refused"), [])):
        async def send(*a, _e=error):
            raise _e
        monkeypatch.setattr(so, "_rerun", send)
        with pytest.raises(so.SwarmOutError):
            asyncio.run(so.rerun(DID, "fix it"))
        assert opened == want
        opened.clear()


def test_a_conflict_because_this_machine_is_behind_is_not_the_workers(w, cli, capsys):
    """The run sits on upstream commits this checkout does not have and cannot be brought to
    (a commit of its own): the worker has nothing to resolve."""
    w.start()
    w.upstream({"a.txt": "1\n2\ntheirs\n"}, "that line, upstream")
    w.bring()                                          # nothing of its own yet: it starts from there
    commit(w.clone, {"a.txt": "1\n2\ntheirs, then mine\n"}, "the run's change")
    w.end_turn()
    commit(w.host, {"b.txt": "local\n"}, "not pushed")
    state = w.take_back()
    assert cli(_land_line(w, state)) == 1
    # the plain line is the first way, never the hand landing that is the last
    said = capsys.readouterr().err
    assert said.startswith("next: main here lacks 1 upstream commit") and "landed-by-hand" not in said
    c = _conflict_of(state)
    assert c.lacks == 1
    ways = return_ways.after_conflict(DID, c, w.listed())
    assert [x["way"] for x in ways] == ["update_branch", "by_hand"]


# ── a landing whose CI went red ──────────────────────────────────────────────

def test_a_red_landing_goes_back_to_its_worker_and_the_fix_lands_on_it(w, cli, tmp_path, capsys):
    from core import swarm_out_wake as wake
    w.start()
    commit(w.clone, {"a.txt": "1\n2\nmine\n"}, "one")
    commit(w.clone, {"a.txt": "1\n2\nmine again\n"}, "two, the same line")
    w.bring()
    w.end_turn()
    assert cli(_land_line(w, w.take_back())) == 0
    landed = git(w.host, "rev-parse", "main")
    git(w.host, "push", "-q", "origin", "main")
    log = tmp_path / "job.log"
    token = "ghp_" + "Ab1" * 12
    log.write_text(f"```\nusing token {token}\nAssertionError: 2 != 3\n")
    red = {"repo": str(w.host), "branch": "main", "sha": landed, "state": "red", "failed": ["ci"], "runs": [],
           "logs": [str(log)], "last_green": None,
           "landings": [{"id": "l_1", "owner": {"kind": "dispatch", "id": DID, "session": OWNER}, "commits": 1,
                         "first": landed, "last": landed}]}
    w.mp.setattr(so, "snapshot", lambda: {"runs": [w.listed()]})
    text = wake.ship_wake_text(red, OWNER, "owners")
    command, = return_ways.after_red(red, OWNER, [w.listed()])
    assert f"`{command}`" in text
    assert return_ways.after_red(red, "someone-else", [w.listed()]) == []
    assert cli(command) == 0
    sent = cli.sent[-1]
    assert token not in sent and "using token" in sent          # it goes to another machine
    assert "AssertionError: 2 != 3" in sent and landed in sent and sent.count("```") == 2
    # not accepted any more, and nothing new keeps the landing
    assert st.closed_state(st.load(DID)) is None
    # the worker: its landed commits stay behind, the fix goes on the landing
    hive_tip = git(w.clone, "rev-parse", "HEAD")
    assert f"--landed {hive_tip}" in sent
    assert w.bring("--landed", hive_tip) == 0
    assert git(w.clone, "rev-parse", "HEAD") == landed
    w.end_turn()
    assert w.listed()["settle"]["code"] == "landed"        # it changed nothing: the landing stands
    commit(w.clone, {"a.txt": "1\n2\nfixed\n"}, "the fix")
    fact = w.end_turn()
    assert fact["base"] == landed and fact["commits_total"] == 1 and w.listed()["settle"]["code"] == "waiting"
    state = w.take_back()
    assert state["base"] == landed and cli(_land_line(w, state)) == 0
    assert git(w.host, "rev-parse", "main^") == landed and (w.host / "a.txt").read_text() == "1\n2\nfixed\n"


def test_a_judged_or_settled_landing_is_not_sent_back(w, cli):
    w.start()
    commit(w.clone, {"a.txt": "x\n"}, "one")
    w.end_turn()
    assert cli(_land_line(w, w.take_back())) == 0
    rec = st.load(DID)
    assert st.correctable_landing(rec)
    for more in ({"settled": {"at": "t"}}, {"manual_landed_at": "t"}, {"abandoned_at": "t"},
                 {"ask_person": {"state": "open"}}):
        assert not st.correctable_landing({**rec, **more})
    from core import swarm_out_actor as act
    act.record(DID, act.Actor("agent", OWNER, "good"), "accept")
    assert not st.correctable_landing(st.load(DID))
    with pytest.raises(so.SwarmOutError, match="accepted"):
        asyncio.run(so._not_closed(DID, correcting=True))


# ── what cannot be brought onto the upstream ─────────────────────────────────

def test_a_repository_the_hive_cannot_fetch_comes_back_as_it_is_and_says_so(w, capsys):
    start = w.start()
    mine = commit(w.clone, {"a.txt": "1\n2\nmine\n"}, "the run's change")
    w.upstream({"b.txt": "theirs\n"}, "someone else")
    (w.tmp / "gitconfig").write_text("")               # no way to the remote from this machine
    git(w.clone, "remote", "set-url", "origin", str(w.tmp / "nowhere"))
    assert w.bring() == 0
    said = capsys.readouterr().out
    assert "could not be fetched" in said and start[:12] in said and "Say so in your report" in said
    git(w.clone, "remote", "set-url", "origin", URL)
    fact = w.end_turn()
    assert (fact["base"], fact["head"], fact["commits_total"]) == (start, mine, 1)
    assert fact["upstream_error"]
    shown = w.listed()["result"]["work"]["repos"][0]
    assert shown["upstream_unreached"] is True and "upstream_error" not in shown      # no Hive text in the list


def test_a_start_the_upstream_does_not_have_keeps_the_commits_where_they_are(w, capsys):
    """The Host sent a commit it had not pushed: on the upstream without it the run's work
    would lose what it was written on, and with it that commit would read as the run's."""
    local = commit(w.host, {"d.txt": "not pushed\n"}, "the person's own")
    from core import hive_repo_inbox as hi, repo_ship
    path, _base, _ = repo_ship.pack(w.host, URL, "main", local)
    inbox = hi.Inbox(w.hive_ws, local)
    inbox.write(path.read_bytes())
    inbox.commit()
    w.start(local)
    mine = commit(w.clone, {"a.txt": "1\n2\nmine\n"}, "the run's change")
    w.upstream({"b.txt": "theirs\n"}, "someone else")
    assert w.bring() == 0 and "does not have" in capsys.readouterr().out
    fact = w.end_turn()
    assert (fact["base"], fact["head"]) == (local, mine) and [f["path"] for f in fact["files"]] == ["a.txt"]
    state = w.take_back()
    hive_return.land(DID, state["key"], state["tip"])
    assert git(w.host, "diff", "--name-only", local, "main") == "a.txt"


def test_a_rebase_left_half_way_brings_back_the_whole_change_from_before_it(w):
    start = w.start()
    commit(w.clone, {"d.txt": "d\n"}, "first")
    whole = commit(w.clone, {"a.txt": "1\n2\nmine\n"}, "second")
    w.upstream({"a.txt": "1\n2\ntheirs\n"}, "the same line")
    assert w.bring() == 1                              # the first commit is replayed, the second conflicts
    fact = w.end_turn()
    assert (fact["base"], fact["head"], fact["commits_total"]) == (start, whole, 2)
    state = w.take_back()
    assert state["tip"] == whole and sorted(f["path"] for f in state["files"]) == ["a.txt", "d.txt"]


def test_uncommitted_work_is_never_touched(w, capsys):
    w.start()
    w.upstream({"b.txt": "theirs\n"}, "someone else")
    (w.clone / "a.txt").write_text("not committed\n")
    before = git(w.clone, "rev-parse", "HEAD")
    assert w.bring() == 1 and "uncommitted" in capsys.readouterr().out
    assert git(w.clone, "rev-parse", "HEAD") == before and (w.clone / "a.txt").read_text() == "not committed\n"


def test_upstream_commits_alone_are_no_change_of_the_run(w):
    """A pipeline task brings its branch there before its run lands: until then nothing is
    the run's. A change the task delivered upstream itself still counts as its own."""
    start = w.start()
    tip = w.upstream({"b.txt": "theirs\n"}, "someone else")
    assert w.bring() == 0 and git(w.clone, "rev-parse", "HEAD") == tip
    assert w.end_turn()["commits_total"] == 0
    mine = commit(w.clone, {"a.txt": "mine\n"}, "the run's change")
    git(w.clone, "push", "-q", "origin", "HEAD:main")
    fact = w.end_turn()
    assert fact["base"] == start and fact["head"] == mine


def test_part_of_the_work_delivered_upstream_is_still_listed(w):
    start = w.start()
    commit(w.clone, {"AGENTS.md": "rules the run changed\n"}, "first")
    git(w.clone, "push", "-q", "origin", "HEAD:main")
    commit(w.clone, {"a.txt": "mine\n"}, "second")
    fact = w.end_turn()
    assert fact["base"] == start and sorted(f["path"] for f in fact["files"]) == ["AGENTS.md", "a.txt"]


def test_a_signature_program_the_clone_names_never_runs(w):
    """The agent writes its clone's config; the daemon reads the reflog of that clone."""
    w.start()
    marker, program = w.tmp / "ran", w.tmp / "gpg"
    program.write_text(f"#!/bin/sh\ntouch {marker}\nexit 1\n")
    program.chmod(0o755)
    raw = subprocess.run(["git", "cat-file", "commit", "HEAD"], cwd=w.clone, capture_output=True, text=True).stdout
    head, _, msg = raw.partition("\n\n")
    signed = f"{head}\ngpgsig -----BEGIN PGP SIGNATURE-----\n \n AAAA\n -----END PGP SIGNATURE-----\n\n{msg}"
    sha = subprocess.run(["git", "hash-object", "-t", "commit", "-w", "--stdin"], cwd=w.clone, input=signed,
                         capture_output=True, text=True, check=True).stdout.strip()
    git(w.clone, "config", "gpg.program", str(program))
    git(w.clone, "config", "log.showSignature", "true")
    child = git(w.clone, "commit-tree", f"{sha}^{{tree}}", "-p", git(w.clone, "rev-parse", "HEAD"), "-m", "x")
    git(w.clone, "checkout", "-q", "-B", f"hive/{DID}", sha)
    git(w.clone, "checkout", "-q", "-B", f"hive/{DID}", child)
    git(w.clone, "update-ref", "refs/remotes/origin/main", child)
    subprocess.run(["git", "log", "-g", "--format=%H", "HEAD"], cwd=w.clone, capture_output=True)
    assert marker.exists()                             # git does run it, unless told not to
    marker.unlink()
    w.end_turn()
    task_repos._git(str(w.clone), "log", "-g", "--format=%H", "HEAD")      # any later log, too
    assert not marker.exists()


# ── the checks count from there too ──────────────────────────────────────────

def test_the_checks_task_base_is_where_the_commits_sit(w):
    from scripts import task_checks
    start = w.start()
    commit(w.clone, {"a.txt": "mine\n"}, "the run's change")
    assert task_checks._task_base(w.hive_ws, w.order, {}, "lib") == start
    tip = w.upstream({"b.txt": "theirs\n"}, "someone else")
    w.bring()
    assert task_checks._task_base(w.hive_ws, w.order, {}, "lib") == tip
    target = w.tmp / "base"
    hw.base_clone(w.hive_ws, w.order, "lib", target, tip)
    assert git(target, "rev-parse", "HEAD") == tip


# ── what prepare prints ──────────────────────────────────────────────────────

def test_prepare_prints_every_reviewed_flag_and_the_landing_takes_it_as_printed(w, cli, capsys):
    w.start()
    commit(w.clone, {"AGENTS.md": "new rules\n", ".github/workflows/ci it.yml": "on: push\n", "a.txt": "x\n"}, "three")
    w.end_turn()
    assert cli(f'"$SWARM_BACKEND_BIN" py -m scripts.swarm_out return-prepare {DID} --url {URL} --why read') == 0
    got = capsys.readouterr()
    out = json.loads(got.out)
    assert sorted(out["reviewed"]) == [".github/workflows/ci it.yml", "AGENTS.md"]
    assert got.err.strip() == f"next: {out['land_command']}"
    words = shlex.split(out["by_hand_command"])
    assert [words[i + 1] for i, x in enumerate(words) if x == "--reviewed"] == out["reviewed"]
    # kept nowhere: it is of this moment
    assert "land_command" not in hive_return.load(DID, out["key"])
    assert cli(_land_line(w, out)) == 0
    assert hive_return.load(DID, out["key"])["reviewed"] == out["reviewed"]


# ── where waiting commits sit ────────────────────────────────────────────────

def test_the_runs_list_says_where_the_commits_sit(w):
    w.start()
    commit(w.clone, {"a.txt": "mine\n"}, "the run's change")
    w.upstream({"b.txt": "theirs\n"}, "someone else")
    w.bring()
    w.end_turn()
    r = w.listed()
    # this machine has not fetched that upstream commit yet: unknown, then fetched once
    due = return_ways.attach_standing([r])
    assert r["standing"][0]["behind"] is None and len(due) == 1
    assert return_ways.fetch_upstreams(due) is True and return_ways.fetch_upstreams(due) is False
    r = w.listed()
    assert return_ways.attach_standing([r]) == []
    s, = r["standing"]
    assert (s["url"], s["branch"], s["behind"], s["common"]) == (URL, "main", 0, [])
    w.upstream({"a.txt": "theirs\n"}, "that file")
    w.upstream({"c.txt": "c\n"}, "another")
    git(w.host, "fetch", "-q", "origin")
    r = w.listed()
    return_ways.attach_standing([r])
    assert (r["standing"][0]["behind"], r["standing"][0]["common"]) == (2, ["a.txt"])
    # a run with nothing waiting to land says nothing
    # a fetch that failed is tried again, not at once and not never
    from core import upstream_start
    asked = []
    w.mp.setattr(upstream_start, "fetch", lambda repo, up, **k: bool(asked.append(1)))
    return_ways._FETCHED.clear()
    return_ways.fetch_upstreams(due), return_ways.fetch_upstreams(due)
    assert len(asked) == 1
    w.mp.setattr(return_ways, "FETCH_AGAIN_S", 0)
    return_ways.fetch_upstreams(due)
    assert len(asked) == 2
    settled = {**w.listed(), "settle": {"code": "landed", "settled": None}}
    return_ways.attach_standing([settled])
    assert "standing" not in settled


# ── what the task is told ────────────────────────────────────────────────────

def test_the_task_names_the_command_only_where_it_exists_and_commits_come_back(w):
    w.start()
    told = task_repos.task_text(w.order, "commits")
    assert task_repos.upstream_command(DID) in told and "not run here" in told and "Do not clone, fetch" not in told
    older = {k: v for k, v in w.order.items() if k != "upstream_command"}
    read = {**w.order, "repos": [{**w.order["repos"][0], "access": "read"}]}
    for order, returns in ((older, "commits"), (read, "commits"), (w.order, "answer")):
        text = task_repos.task_text(order, returns)
        assert "task_upstream" not in text and "Do not clone, fetch, pull or check out anything" in text


def test_the_prepared_order_reaches_the_task_text(w):
    """The flag the Hive answers with is what the Host writes the text from."""
    class Client:
        async def post(self, path, json=None, timeout=None):
            class R:
                status_code = 200

                @staticmethod
                def json():
                    return hw.prepare(w.hive_ws, DID, json_repos)
            json_repos = json["repos"]
            return R()
    order = asyncio.run(so._prepare_work(Client(), {"name": "explorer"}, DID, [
        {"url": URL, "ref": "main", "sha": git(w.host, "rev-parse", "main"), "name": "lib", "access": "write"}]))
    assert task_repos.upstream_command(DID) in so.task_message("do it", order, "commits")


def test_the_state_file_is_never_read_through_a_link(w):
    w.start()
    (w.tmp / "secret.json").write_text(json.dumps({"lib": {"error": "a secret"}}))
    d = hw.work_path(w.hive_ws, f"Hive/work/{DID}") / hw.CHECKS_DIR
    d.mkdir(exist_ok=True)
    (d / task_upstream.STATE_FILE).symlink_to(w.tmp / "secret.json")
    assert task_upstream.last_error(w.hive_ws, DIR) is None
