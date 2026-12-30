"""A task names the repositories it needs (core/task_spec ``repos``), so a Brain that
binds many repositories can dispatch at all.

Questions: does a task for a 22-repository Brain that names one carry only that one, with
only its setup and checks sent (the others' checks reported as not carried, never failed);
is the default (no list) every bound repository, unchanged; is an unknown name, or a base on
a repository the task does not carry, refused naming the choices; is the cap a smoke alarm
that says how to narrow the task; do the Host and an older Hive agree on it (refused on the
Host, nothing sent); does a run's result list every repository it carried, or name how many
more there were; do the CLI, the routes and plan packages carry the list.
"""
from __future__ import annotations

import asyncio
import json

import httpx
import pytest

from tests import opened_dispatch
from core import dispatch_plan, swarm_out_results as res, task_repos
from core import task_spec as ts
from tests import _hive_work_fake as _work
from tests.test_task_spec import DEF, _brain, _build, _fake_hive, ws  # noqa: F401 — the fixture

N = 22
NAMES = [f"pkg{i:02d}" for i in range(1, N + 1)]


def _big_brain(ws, n: int = N, name: str = "Big"):
    """A Brain binding *n* repositories; its code-change mode works on 20 of them, with a
    setup line and a check in pkg01 and pkg05, and installs tools."""
    names = [f"pkg{i:02d}" for i in range(1, n + 1)]
    doc = json.loads(json.dumps(DEF))
    code = doc["modes"][0]
    code["repos"] = names[:20]
    code["tools"] = [{"tool": "python@3.11", "source": "ci.yml"}]
    code["setup"] = [{"command": "uv sync", "source": "ci.yml", "repo": "pkg01"},
                     {"command": "npm ci", "source": "ci.yml", "repo": "pkg05"}]
    code["validations"] = [{"id": "pkg01-tests", "command": "pytest -q", "source": "ci.yml", "repo": "pkg01"},
                           {"id": "pkg05-tests", "command": "npm test", "source": "ci.yml", "repo": "pkg05"}]
    b = _brain(ws, name, doc)
    rows = "".join(
        f"  - repo: {r}\n    kind: external\n    clone: \"https://github.com/acme/{r}.git\"\n"
        "    delivery_contract: {remote_kind: github-pr, branch: main, review_path: github-pr, "
        "auto_send: manual-push}\n" for r in names)
    (b / "bindings.yaml").write_text("bindings:\n" + rows)
    return b


# ── the spec ─────────────────────────────────────────────────────────────────

def test_a_task_that_names_one_repository_carries_only_it_and_its_checks(ws):
    _big_brain(ws)
    s = _build(ws, "Big", "fix pkg05", "its tests pass", repos=["pkg05"])
    assert [r["name"] for r in s["repos"]] == ["pkg05"] and s["repos"][0]["access"] == "write"
    assert ts.admit(s) == []
    assert s["repos_chosen"] == "named" and s["repos_bound"] == NAMES
    # only the carried repository's checks and setup are sent (a Hive refuses a work order
    # naming a repository it does not carry); the tools line runs in a carried one
    assert [v["id"] for v in s["validations"]] == ["pkg05-tests"]
    assert s["validations_not_carried"] == [{"id": "pkg01-tests", "repo": "pkg01"}]
    assert [(x["command"], x["repo"]) for x in s["setup"]] == [("task-tools python@3.11", "pkg05"),
                                                               ("npm ci", "pkg05")]
    seg = ts.segment(s, work_id="so_aaaaaaaaaaaa")
    assert "this task carries pkg05, named when it was dispatched, of the 22 the Brain binds" in seg
    assert "pkg01-tests (pkg01)" in seg and "pkg01-tests: `" not in seg
    # a task with no repository named still carries every bound one: the default
    every = _build(ws, "Big", "fix it", "tests pass")
    assert [r["name"] for r in every["repos"]] == NAMES and every["repos_chosen"] == "every bound repository"
    assert every["validations_not_carried"] == [] and "Repositories:" not in ts.segment(every)


def test_the_default_is_unchanged_for_a_small_brain(ws):
    _brain(ws)
    s = _build(ws, "Lib", "fix it", "the signer test passes")
    named = _build(ws, "Lib", "fix it", "the signer test passes", repos=["lib"])
    assert s["repos"] == named["repos"] and s["validations"] == named["validations"]
    assert [v["id"] for v in s["validations"]] == [v["id"] for v in DEF["modes"][0]["validations"]]
    assert s["setup"] == named["setup"] and s["validations_not_carried"] == []
    assert ts.admit(s) == [] and "Repositories:" not in ts.segment(s)


@pytest.mark.parametrize("repos,base,match", [
    (["pkg05", "nope"], None, r"'nope' is not a repository this Brain binds \(it binds: pkg01, pkg02"),
    (["a", "b"], None, r"'a', 'b' are not repositories this Brain binds"),
    ([], None, "name at least one repository"),
    ([" "], None, "is not a repository name"),
    (["pkg05"], ["pkg01=main"], r"'pkg01' is not a repository this task carries \(it carries: pkg05\)"),
    (["pkg05"], ["other=main"], r"'other' is not a repository this Brain binds \(it binds: pkg01"),
    (["pkg05", "pkg06"], ["main"], r"several repositories; say <repository>=<ref> \(it carries: pkg05, pkg06\)"),
])
def test_an_unknown_name_or_a_base_off_the_task_is_refused_naming_the_choices(ws, repos, base, match):
    _big_brain(ws)
    with pytest.raises(ts.SpecError, match=match):
        _build(ws, "Big", "x", "done", repos=repos, base=base)


def test_a_bare_base_names_the_one_repository_the_task_carries(ws, tmp_path):
    import subprocess
    repo = tmp_path / "pkg05"
    subprocess.run(["git", "init", "-q", "-b", "main", str(repo)], check=True)
    (repo / "a.txt").write_text("a")
    subprocess.run(["git", "-C", str(repo), "add", "."], check=True)
    subprocess.run(["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "a"],
                   check=True)
    sha = subprocess.run(["git", "-C", str(repo), "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
    b = _big_brain(ws)
    text = (b / "bindings.yaml").read_text().replace(
        'clone: "https://github.com/acme/pkg05.git"\n',
        f'clone: "https://github.com/acme/pkg05.git"\n    worktree: {repo}\n')
    (b / "bindings.yaml").write_text(text)
    s = _build(ws, "Big", "x", "done", repos=["pkg05"], base=[sha])
    assert (s["repos"][0]["name"], s["repos"][0]["sha"], s["repos"][0]["base"]) == ("pkg05", sha, sha)


def test_the_cap_is_a_smoke_alarm_that_says_how_to_narrow(ws):
    _big_brain(ws, n=task_repos.MAX_REPOS + 3, name="Huge")
    s = _build(ws, "Huge", "x", "done")
    assert len(s["repos"]) == task_repos.MAX_REPOS + 3
    (refusal,) = [x for x in ts.admit(s) if "repositories and a task carries at most" in x]
    assert "--repos" in refusal and "pkg35" in refusal
    assert ts.admit(_build(ws, "Huge", "x", "done", repos=["pkg33"])) == []
    with pytest.raises(task_repos.TaskRepoError, match="--repos"):
        task_repos.parse([{"url": f"https://github.com/a/r{i}"} for i in range(task_repos.MAX_REPOS + 1)])
    # the 22-repository Brain fits under the cap with no list at all
    assert task_repos.parse([{"url": f"https://github.com/a/r{i}"} for i in range(N)])


def test_an_internal_repository_the_brain_binds_decides_whatever_the_task_carries(ws):
    b = _big_brain(ws)
    text = (b / "bindings.yaml").read_text().replace("  - repo: pkg01\n    kind: external\n",
                                                     "  - repo: pkg01\n    kind: internal\n")
    (b / "bindings.yaml").write_text(text)
    assert _build(ws, "Big", "x", "done")["private"] == ["pkg01 is an internal repository"]
    assert _build(ws, "Big", "x", "done", repos=["pkg05"])["private"] == [
        "pkg01 is an internal repository"]


# ── the dispatch ─────────────────────────────────────────────────────────────

def test_a_named_dispatch_sends_only_that_repository_and_its_checks(ws, monkeypatch):
    import core.swarm_out as so
    from core.project_agent import revision
    rev = revision(_big_brain(ws))
    calls = _fake_hive(monkeypatch, "0" * 64)
    calls["caps"]["task_checks"] = True
    seen_needs = []
    real_place = so._place

    async def place(needs, deadline):
        seen_needs.append(needs)
        return await real_place(needs, deadline)
    monkeypatch.setattr(so, "_place", place)
    asyncio.run(so.dispatch_spec("hive3", "t", "Big", "fix pkg05", "its tests pass", execution="native",
                                 returns="commits", seen_revision=rev, repos=["pkg05"], dispatched_by="person"))
    d = calls["dispatch"][-1]
    # the binding's delivery contract goes with it, for the Hive's build workspace provider
    assert d["repos"] == [{"url": "https://github.com/acme/pkg05.git", "ref": "main", "name": "pkg05",
                           "access": "write", "contract": {"remote_kind": "github-pr", "branch": "main",
                                        "review_path": "github-pr", "auto_send": "manual-push"}}]
    assert d["agent"]["validations"] == [{"id": "pkg05-tests", "command": "npm test"}]
    assert d["agent"]["validations_not_carried"] == [{"id": "pkg01-tests", "repo": "pkg01"}]
    assert [c["repo"] for c in d["checks"]["validations"]] == ["pkg05"]
    assert {c["repo"] for c in d["checks"]["setup"]} == {"pkg05"}
    assert [r["name"] for r in d["extra"]["repo_notes"]] == ["pkg05"]
    assert seen_needs and seen_needs[-1].repos == 1
    # an unknown name is refused before anything is sent
    with pytest.raises(so.SwarmOutError, match="'nope' is not a repository this Brain binds"):
        asyncio.run(so.dispatch_spec("hive3", "t", "Big", "x", "y", execution="native", returns="commits",
                                     seen_revision=rev, repos=["nope"], dispatched_by="person"))
    assert len(calls["dispatch"]) == 1


# ── the Host and the Hive agree on the cap ───────────────────────────────────

def test_the_hive_says_how_many_repositories_it_takes():
    import inspect

    import routers.chat as chat
    import routers.hive_brains as hb
    assert "\"max_repos\": _MAX_TASK_REPOS" in inspect.getsource(chat.get_admission_state_endpoint)
    assert chat._MAX_TASK_REPOS == task_repos.MAX_REPOS
    meta = hb.WorkBody.model_fields["repos"].metadata
    assert any(getattr(m, "max_length", None) == task_repos.MAX_REPOS for m in meta)
    assert dispatch_plan.MAX_PACKAGE_REPOS == task_repos.MAX_REPOS
    # what each Hive takes: an older one (no max_repos) 10, never more than this Host's own
    assert task_repos.hive_max_repos({}) == task_repos.LEGACY_MAX_REPOS == 10
    assert task_repos.hive_max_repos({"max_repos": 999}) == task_repos.MAX_REPOS
    assert task_repos.hive_max_repos({"max_repos": True}) == 10
    assert task_repos.too_many_for_hive("h", {}, 10) is None
    assert task_repos.too_many_for_hive("h", {"max_repos": 32}, 22) is None
    why = task_repos.too_many_for_hive("h", {}, 22)
    assert "at most 10" in why and "carries 22" in why and "--repos" in why and "nothing was sent" in why


def _hive_with(monkeypatch, tmp_path, admission):
    import core.swarm_out as so
    seen: list[httpx.Request] = []

    def handler(request):
        seen.append(request)
        if request.url.path == "/api/chat/sessions/admission-state":
            return httpx.Response(200, json=admission)
        return _work.answer(request) or httpx.Response(500)
    from tests.test_swarm_out_results import INST as inst         # the results tests' Hive record

    async def fake_instance(ref):
        return so._validate_instance(inst, {"id": "a1"})
    monkeypatch.setattr(so, "_instance", fake_instance)
    monkeypatch.setattr(so, "_client", lambda i, timeout=None: httpx.AsyncClient(
        base_url=so._base(i), headers=so._auth(i), transport=httpx.MockTransport(handler)))
    monkeypatch.setattr(so, "_state_dir", lambda: tmp_path)
    return seen


@pytest.mark.asyncio
async def test_an_older_hive_is_refused_a_task_with_more_than_ten_repositories(monkeypatch, tmp_path):
    import core.swarm_out as so
    from core.carriers.base import Needs
    seen = _hive_with(monkeypatch, tmp_path, _work.ADMISSION)          # an older Hive: no max_repos
    inst = await so._instance("worker-1")
    await so._require_work_orders(inst, Needs(repos=10))                # ten it takes
    with pytest.raises(so.HiveUnavailable, match="takes at most 10 repositories in a task and this one carries 11") as e:
        await so._require_work_orders(inst, Needs(repos=11))
    assert e.value.why == so.TOO_MANY_REPOS                             # not remembered as out of date
    _hive_with(monkeypatch, tmp_path, {**_work.ADMISSION, "max_repos": task_repos.MAX_REPOS})
    await so._require_work_orders(inst, Needs(repos=22))                # a current Hive takes them
    # the dispatch itself refuses it too, before the work order: nothing is written
    seen = _hive_with(monkeypatch, tmp_path, _work.ADMISSION)
    repos = [{"url": f"https://github.com/acme/r{i}", "ref": "main", "name": f"r{i}", "access": "read"}
             for i in range(11)]
    with pytest.raises(so.SwarmOutError, match="takes at most 10 repositories"):
        await opened_dispatch.dispatch("worker-1", "t", "task", "swarm-out", repos)
    assert [r.url.path for r in seen] == ["/api/chat/sessions/admission-state"]


# ── the result ───────────────────────────────────────────────────────────────

def _fact(i):
    return {"url": f"https://github.com/a/r{i}", "ref": "main", "dir": f"Hive/repos/github.com/a/r{i}",
            "present": True, "origin_matches": True, "commits": [], "commits_total": 0, "files": [],
            "files_total": 0, "pushed": "nothing_to_push"}


def _rows(facts):
    return [{"role": "user", "content": [{"type": "text", "text": "go"}], "created_at": "2026-10-28T01:00:00"},
            {"role": "assistant", "created_at": "2026-10-28T01:05:00",
             "content": [{"type": "turn_outcome", "ended": "completed", "at": "2026-10-28T01:05:00+00:00",
                          "repos": facts}]}]


def test_a_result_lists_every_repository_the_task_carried():
    # summarize derives more than before (every repository, repos_omitted, not_carried):
    # kept results are summarised again
    assert res.SUMMARY_VERSION >= 18
    r = res.summarize(_rows([_fact(i) for i in range(N)]))
    assert len(r["work"]["repos"]) == N and r["work"]["repos_omitted"] == 0
    declared = [{"url": f"https://github.com/a/r{i}", "ref": "main"} for i in range(N)]
    pub = res.public({"result": r}, declared)
    assert len(pub["work"]["repos"]) == N and pub["work"]["repos_omitted"] == 0
    # a longer list than a task carries is kept to it, and the rest is counted, never dropped unsaid
    more = res.summarize(_rows([_fact(i) for i in range(task_repos.MAX_REPOS + 4)]))
    assert len(more["work"]["repos"]) == task_repos.MAX_REPOS and more["work"]["repos_omitted"] == 4


def test_a_check_of_a_repository_not_carried_is_reported_as_not_carried():
    agent = {"brain": "Big", "validations": [{"id": "pkg05-tests", "command": "npm test"}],
             "validations_not_carried": [{"id": "pkg01-tests", "repo": "pkg01"}]}
    r = res.summarize(_rows([_fact(0)]), agent=agent, check_records=[{"id": "pkg05-tests", "exit": 0}])
    assert r["checks"] == [{"id": "pkg05-tests", "status": "ran"}, {"id": "pkg01-tests", "status": "not_carried"}]
    pub = res._public_agent(r, agent)
    assert {c["id"]: c["status"] for c in pub["checks"]} == {"pkg05-tests": "ran", "pkg01-tests": "not_carried"}
    assert res.check_status("not_carried") == "not_carried"


# ── the CLI, the route and plan packages carry the list ──────────────────────

def test_the_cli_sends_the_named_repositories(monkeypatch):
    import scripts.swarm_out as cli
    seen = []
    monkeypatch.setenv("SWARM_APP_SESSION_ID", "s-abc123")
    monkeypatch.setattr(cli, "_call", lambda m, p, b=None, timeout=120, **_: seen.append((m, p, b)) or 0)
    monkeypatch.setattr(cli, "_json", lambda *a, **k: {"plans": []})
    base = ["--brain", "Big", "--task", "x", "--acceptance", "done", "--execution", "native",
            "--returns", "commits"]
    assert cli.main(["spec", *base, "--repos", "pkg05, pkg06"]) == 0
    assert seen[-1][:2] == ("POST", "/spec") and seen[-1][2]["repos"] == ["pkg05", "pkg06"]
    assert cli.main(["dispatch", "--title", "t", "--revision", "r", *base, "--repos", "pkg05"]) == 0
    assert seen[-1][:2] == ("POST", "/dispatch") and seen[-1][2]["repos"] == ["pkg05"]
    assert cli.main(["spec", *base]) == 0 and "repos" not in seen[-1][2]          # default: every one
    pkgs, err = cli._many_packages([{"title": "t", "task": "x", "acceptance": "a", "execution": "native",
                                     "returns": "commits", "repos": "pkg05,pkg06"},
                                    {"title": "u", "task": "y", "acceptance": "a", "execution": "native",
                                     "returns": "commits", "repos": ["pkg07"]}], "Big")
    assert err is None and [p["repos"] for p in pkgs] == [["pkg05", "pkg06"], ["pkg07"]]


def test_a_plan_package_carries_its_repositories_to_spec_and_dispatch():
    pkg = {"wp": "W1", "title": "t", "brain": "Big", "task": "x", "acceptance": "a", "execution": "native",
           "returns": "commits", "repos": ["pkg05"]}
    (checked,) = dispatch_plan.validate({"packages": [pkg]}, session=True)
    assert checked["repos"] == ["pkg05"] and dispatch_plan._body(checked, "Big", "")["repos"] == ["pkg05"]
    assert "repos" in dispatch_plan.SESSION_SENT_KEYS          # what went out keeps its repositories
    for bad in ([], "pkg05", [""], [1]):
        with pytest.raises(dispatch_plan.PlanError, match="repos is a list of repository names"):
            dispatch_plan.validate({"packages": [{**pkg, "repos": bad}]}, session=True)
    assert "repos" not in dispatch_plan._body({**pkg, "repos": None}, "Big", "")


def test_the_routes_take_the_list():
    from routers import swarm_out as r
    assert r.DispatchBody(title="t", task="x", repos=["pkg05"]).repos == ["pkg05"]
    assert r.SpecBody(brain="Big", task="x", repos=["pkg05"]).repos == ["pkg05"]


def test_a_childs_worktree_base_keeps_only_its_repositories():
    from core.run_protocol.child_cli import _carried_base
    base = ["pkg01=refs/swarm/snapshots/run_x/b1-pkg01", "pkg05=refs/swarm/snapshots/run_x/b1-pkg05"]
    assert _carried_base(base, ["pkg05"], ["pkg01", "pkg05"]) == ["pkg05=refs/swarm/snapshots/run_x/b1-pkg05"]
    assert _carried_base(base, None, ["pkg01", "pkg05"]) == base
    # a bare ref is the start of the run's one repository, named for the child that carries it
    bare = ["refs/swarm/snapshots/run_x/b1-pkg01"]
    assert _carried_base(bare, ["pkg01", "pkg05"], ["pkg01"]) == ["pkg01=refs/swarm/snapshots/run_x/b1-pkg01"]
    # ... and never the start of another repository the child carries
    assert _carried_base(bare, ["pkg05"], ["pkg01"]) == []
    assert _carried_base(bare, None, ["pkg01"]) == bare


def test_the_skill_says_a_task_can_name_its_repositories():
    from pathlib import Path
    text = (Path(__file__).resolve().parents[1] / "skills" / "s_swarm-out" / "SKILL.md").read_text()
    assert "--repos A,B" in text and "unless you name the" in text
