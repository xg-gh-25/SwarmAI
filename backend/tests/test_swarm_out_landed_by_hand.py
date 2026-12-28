"""The dispatching agent records that it landed a run's commits by hand, checked by git here.

When ``return-land`` answers a conflict, the agent lands the change itself in a session
worktree; ``swarm_out landed-by-hand`` then records it (route
``POST /api/swarm-out/runs/{id}/landed-by-hand``, core/swarm_out_settle.set_landed_by_hand,
core/hive_return.verify_hand_landing). Each test answers one question, with real git
repositories:

- does a hand landing whose commits are on the prepared branch, made after the run's base,
  and cover the returned files settle the run as accepted, recorded as the agent's, with
  the commits per repository and the why, as one decision entry, and does the funnel say so;
- is it refused, with nothing written, for a commit not on the branch, a commit older than
  the base, a commit touching none of the returned files, a returned file left uncovered
  (unless the agent names it dropped), a repository left out, a run not prepared here, a
  Swarm Run's child, another session, the person, an errored check, a malformed commit id;
- is a run whose returned files hold a person-only path (CI, git hooks, agent configuration)
  refused to the agent's hand landing as return-land refuses it, whether the agent names the
  path dropped, lands it in a commit it does not name, or the capped review does not show
  it, while the person's manual-landed route still settles it;
- does the person's manual-landed route still settle what it settled before;
- on a run whose current result brought no commits back (an Elastic Workers round that
  found nothing, after an earlier round sealed its commits here), is a hand landing of
  that earlier round's commits recorded from the bundle its record keeps (taken into
  refs/hive), and the run settles accepted; and refused, with nothing recorded, for commits
  git does not accept, an errored check of the current result, a person-only path, a run
  none of whose rounds left a bundle, or --round on a run whose current result has commits
  of its own (a refusal after the take leaves the run's refs/hive ref at the bundle's tip,
  where a re-run starts from too: the test of commits git does not accept asserts it).
"""
from __future__ import annotations

import hashlib
import json
import subprocess
from datetime import datetime, timezone
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from core import (hive_bundle, hive_return, swarm_out, swarm_out_record as rc, swarm_out_results,
                  swarm_out_settle as st)
from core.caller_identity import PERSON, Caller
from tests.caller_helpers import with_caller

DID = "so_aaaaaaaaaaaa"
SID = "s-abc123"
ENDED = "2026-11-24T07:00:00Z"
URL = "https://github.com/acme/lib.git"
DIR = "Hive/work/x/repos/lib"
URL2 = "https://github.com/acme/app.git"
DIR2 = "Hive/work/x/repos/app"
AGENT = {"session": SID, "why": "resolved the conflict in src/a.py and landed it"}
#: the dispatching agent: who acts is the caller credential's (routers/swarm_out._actor)
AGENT_CALLER = Caller("agent", SID)
#: the run's src/a.py, and the agent's resolution of the conflict with main's edit: it keeps
#: the run's lines
RUN_A = "a = 1\n\ndef signer(key):\n    return key.strip()\n"
HAND_A = "a = 10\n\ndef signer(key):\n    return key.strip()\n"


def git(cwd, *args) -> str:
    return subprocess.run(["git", *args], cwd=str(cwd), check=True, capture_output=True,
                          text=True).stdout.strip()


def _commit(repo: Path, files: dict, msg: str) -> str:
    for path, text in files.items():
        (repo / path).parent.mkdir(parents=True, exist_ok=True)
        (repo / path).write_text(text)
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", msg)
    return git(repo, "rev-parse", "HEAD")


def _repo(tmp_path: Path, name: str, did_dir: str, url: str, state: Path) -> dict:
    """A host checkout on main whose run returned commits: the Hive's commits at
    refs/hive/<dispatch>/<key>, made on a branch from the run's base, and main moved on
    since (so the commits would not land as they are); its return-prepare state saved."""
    repo = tmp_path / name
    repo.mkdir()
    git(repo, "init", "-q", "-b", "main")
    first = _commit(repo, {"src/a.py": "a = 0\n"}, "first")
    base = _commit(repo, {"src/a.py": "a = 1\n", "src/b.py": "b = 1\n"}, "start")
    git(repo, "checkout", "-q", "-b", "hive", base)
    tip = _commit(repo, {"src/a.py": RUN_A, "src/c.py": "c = 1\n"}, "the run's change")
    key = hive_bundle.key(did_dir)
    ref = f"refs/hive/{DID}/{key}"
    git(repo, "update-ref", ref, tip)
    git(repo, "checkout", "-q", "main")
    git(repo, "branch", "-q", "-D", "hive")
    other = _commit(repo, {"src/a.py": "a = 10\n"}, "other work on main")
    hive_return._save(DID, key, {
        "dispatch_id": DID, "url": url, "key": key, "repo": str(repo), "branch": "refs/heads/main",
        "ref": ref, "tip": tip, "base": base,
        "files": [{"path": "src/a.py", "added": 1, "deleted": 1, "protected": False},
                  {"path": "src/c.py", "added": 1, "deleted": 0, "protected": False}],
        "files_total": 2, "protected_files": [], "commits": [], "checkout_dirty": False,
        "prepared_at": ENDED, "status": "prepared"})
    return {"repo": repo, "first": first, "base": base, "tip": tip, "key": key, "url": url, "dir": did_dir,
            "other": other, "ref": ref}


@pytest.fixture
def world(tmp_path, monkeypatch):
    for k, v in {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@x", "GIT_COMMITTER_NAME": "t",
                 "GIT_COMMITTER_EMAIL": "t@x", "GIT_CONFIG_NOSYSTEM": "1"}.items():
        monkeypatch.setenv(k, v)
    monkeypatch.setenv("HOME", str(tmp_path))
    state = tmp_path / "state"
    monkeypatch.setattr(swarm_out, "_state_dir", lambda: state)
    monkeypatch.setattr(swarm_out, "_refresh_soon", lambda: None)
    lib = _repo(tmp_path, "lib", DIR, URL, state)
    row = {"dispatch_id": DID, "hive_id": "h1", "hive": "explorer", "session_id": "hs1",
           "dispatched_from": SID, "title": "fix the signer",
           "sent_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
           "repos": [{"url": URL, "ref": "main", "dir": DIR}],
           "project_agent": {"brain": "Lib", "returns": "commits", "delivery": "bundle"},
           "state": "stopped", "state_reason": "idle",
           "result": {"ended": "completed", "provisional": False, "ended_at": ENDED, "lessons": None,
                      "checks": [],
                      "work": {"repos": [{"dir": DIR, "url": URL, "commits_total": 1, "head": lib["tip"],
                                          "bundle": {"available": True}}]}}}
    w = {"row": row, "lib": lib, "tmp": tmp_path, "state": state, "checks": []}

    def log_row(dispatch_id):
        if dispatch_id != DID:
            raise swarm_out.SwarmOutError("no dispatch")
        return w["row"]
    monkeypatch.setattr(swarm_out, "_log_row_of", log_row)
    monkeypatch.setattr(swarm_out_results, "load", lambda d: {
        "records": {"closed": True, "last_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")},
        "result": {**w["row"]["result"], "checks": w["checks"]}})

    async def run_row(dispatch_id):
        # the row as /runs has it: its stage, the actions it offers now, its settle
        r = dict(w["row"])
        d = st.derive(r, swarm_out_results.load(DID))
        r.update(d)
        r["settle"] = {"code": d["code"], "why_not": d["why_not"], "settled": d["settled"]}
        return r
    monkeypatch.setattr(swarm_out, "run_row", run_row)
    from routers.swarm_out import router
    app = FastAPI()
    w["holder"] = with_caller(app, AGENT_CALLER)
    app.include_router(router, prefix="/api/swarm-out")
    w["client"] = TestClient(app)
    return w


def _as_person(w):
    w["holder"]["caller"] = PERSON
    return w["client"]


def _hand_land(w, files: dict, repo_key: str = "lib") -> str:
    """The agent's own landing on main: a commit after the base."""
    return _commit(w[repo_key]["repo"], files, "land the run by hand")


def _post(w, commits, dropped=None, body=None, caller=None):
    payload = {**(body or AGENT), "commits": commits}
    if dropped is not None:
        payload["dropped"] = dropped
    w["holder"]["caller"] = caller or AGENT_CALLER
    return w["client"].post(f"/api/swarm-out/runs/{DID}/landed-by-hand", json=payload)


def _nothing_recorded():
    rec = st.load(DID)
    assert not rec.get("manual_landed_at") and not rec.get("manual_landed")
    assert not [e for e in rc.entries(rec) if e.get("command") == "landed_by_hand"]


def _derived(w):
    return st.derive(w["row"], swarm_out_results.load(DID))


# ── recorded ────────────────────────────────────────────────────────────────

def test_the_agent_records_a_hand_landing_and_the_run_settles_accepted(world):
    assert _derived(world)["code"] == "waiting"                    # the conflict left it unlanded
    sha = _hand_land(world, {"src/a.py": HAND_A, "src/c.py": "c = 1\n"})
    r = _post(world, [sha[:12]])
    assert r.status_code == 200, r.text
    rec = st.load(DID)
    assert rec["manual_landed_at"] and rec["manual_landed_by"] == "agent"
    assert rec["manual_landed"]["why"] == AGENT["why"]
    assert rec["manual_landed"]["repos"] == [{"url": URL, "key": world["lib"]["key"],
                                              "commits": [sha], "dropped": [], "reviewed": []}]
    hand = [e for e in rc.entries(rec) if e.get("command") == "landed_by_hand"]
    assert len(hand) == 1
    e = hand[0]
    assert (e["by"], e["session"], e["decision"], e["kind"], e["commits"], e["why"]) == (
        "agent", SID, "land", "by_hand", [sha], AGENT["why"])
    assert rc.judgment_pending(rec) is False                       # like the person's: no accept after
    d = _derived(world)
    assert d["code"] == "landed" and d["verdict"] == "pass" and d["stage"] == "accepted"
    assert d["settles"] and d["why_not"] == []
    assert st.closed_state(rec) == "accepted"
    # recorded once: a second one is refused
    again = _post(world, [sha])
    assert again.status_code in (400, 403)


def test_the_funnel_shows_the_hand_landing_and_its_commit(world):
    sha = _hand_land(world, {"src/a.py": HAND_A, "src/c.py": "c = 1\n"})
    assert _post(world, [sha]).status_code == 200
    gates = _derived(world)["funnel"]["gates"]
    land = next(g for g in gates if g["key"] == "land")
    assert (land["state"], land["by"], land["ref"], land.get("hand")) == ("done", "agent", sha, True)


def test_a_file_the_agent_says_it_dropped_need_not_be_touched(world):
    sha = _hand_land(world, {"src/a.py": HAND_A})
    r = _post(world, [sha])
    assert r.status_code == 400 and "src/c.py" in r.json()["detail"] and "--dropped" in r.json()["detail"]
    _nothing_recorded()
    # a dropped path the run did not return is refused
    r = _post(world, [sha], dropped=["src/nope.py"])
    assert r.status_code == 400 and "src/nope.py" in r.json()["detail"]
    _nothing_recorded()
    r = _post(world, [sha], dropped=["src/c.py"])
    assert r.status_code == 200, r.text
    assert st.load(DID)["manual_landed"]["repos"][0]["dropped"] == ["src/c.py"]


def test_several_commits_together_cover_the_returned_files(world):
    one = _hand_land(world, {"src/a.py": HAND_A})
    two = _hand_land(world, {"src/c.py": "c = 1\n"})
    r = _post(world, [one, two])
    assert r.status_code == 200, r.text
    assert st.load(DID)["manual_landed"]["repos"][0]["commits"] == [one, two]


# ── refused, nothing written ────────────────────────────────────────────────

def test_a_commit_not_on_the_branch_is_refused(world):
    repo = world["lib"]["repo"]
    git(repo, "checkout", "-q", "-b", "side")
    sha = _commit(repo, {"src/a.py": HAND_A, "src/c.py": "c = 1\n"}, "not on main")
    git(repo, "checkout", "-q", "main")
    r = _post(world, [sha])
    assert r.status_code == 400 and "not on main" in r.json()["detail"]
    _nothing_recorded()
    # nor a commit this repository does not have
    r = _post(world, ["0123456789abcdef0123456789abcdef01234567"])
    assert r.status_code == 400 and "not a commit" in r.json()["detail"]
    _nothing_recorded()


def test_a_commit_older_than_the_base_is_refused(world):
    for old in (world["lib"]["base"], world["lib"]["first"]):
        r = _post(world, [old])
        assert r.status_code == 400 and "older than the run's base" in r.json()["detail"], r.text
    _nothing_recorded()


def test_a_commit_touching_none_of_the_returned_files_is_refused(world):
    unrelated = _hand_land(world, {"docs/notes.md": "unrelated\n"})
    r = _post(world, [unrelated])
    assert r.status_code == 400 and "none of the files" in r.json()["detail"]
    _nothing_recorded()
    # named next to a real landing, the unrelated one is still refused
    real = _hand_land(world, {"src/a.py": HAND_A, "src/c.py": "c = 1\n"})
    r = _post(world, [real, unrelated])
    assert r.status_code == 400 and unrelated[:12] in r.json()["detail"]
    _nothing_recorded()


def test_a_commit_that_edits_a_returned_file_without_the_runs_change_is_refused(world):
    # main's own edit to src/a.py, the one the conflict was with: on main, after the base,
    # touching a returned file, but it is not the run's change
    r = _post(world, [world["lib"]["other"]], dropped=["src/c.py"])
    assert r.status_code == 400 and "leaves none of them holding the run's whole change" in r.json()["detail"]
    _nothing_recorded()
    # nor a later edit of the same file that drops the run's lines
    sha = _hand_land(world, {"src/a.py": "a = 11\n", "src/c.py": "c = 1\n"})
    r = _post(world, [sha])
    assert r.status_code == 400 and "src/a.py" in r.json()["detail"]
    assert "leaves the run's whole change" in r.json()["detail"]
    _nothing_recorded()


def _new_run_change(world, files: dict) -> str:
    """The run's change is *files* from the base instead (its state and ref follow)."""
    lib, repo = world["lib"], world["lib"]["repo"]
    git(repo, "checkout", "-q", "--detach", lib["base"])
    tip = _commit(repo, files, "the run's change")
    git(repo, "checkout", "-q", "main")
    git(repo, "update-ref", lib["ref"], tip)
    hive_return._save(DID, lib["key"], {**hive_return.load(DID, lib["key"]), "tip": tip})
    world["row"]["result"]["work"]["repos"][0]["head"] = tip         # the result names the run's tip
    return tip


def test_a_commit_sharing_only_a_common_line_with_the_run_is_refused(world):
    # the run and main's own edit of the same function share only "else:" and "return v"
    _new_run_change(world, {"src/a.py": "def f(v):\n    if v:\n        return v.strip()\n    else:\n"
                                         "        return None\n"})
    other = _hand_land(world, {"src/a.py": "def f(v):\n    if v is None:\n        return ''\n    else:\n"
                                           "        return v\n"})
    r = _post(world, [other])
    assert r.status_code == 400 and "src/a.py" in r.json()["detail"], r.text
    _nothing_recorded()
    # the resolution that keeps the run's lines (main's guard kept too) is the landing
    sha = _hand_land(world, {"src/a.py": "def f(v):\n    if v is None:\n        return ''\n    if v:\n"
                                         "        return v.strip()\n    else:\n        return None\n"})
    # named next to it, main's own edit is still not part of the landing
    r = _post(world, [other, sha])
    assert r.status_code == 400 and other[:12] in r.json()["detail"], r.text
    _nothing_recorded()
    # nor is a later edit of the file that only keeps the landed lines
    later = _hand_land(world, {"src/a.py": "def f(v):\n    if v is None:\n        return ''\n    if v:\n"
                                           "        return v.strip()\n    else:\n        return None\n# done\n"})
    r = _post(world, [sha, later])
    assert r.status_code == 400 and later[:12] in r.json()["detail"], r.text
    assert "already held the run's whole change before" in r.json()["detail"]
    _nothing_recorded()
    assert _post(world, [sha]).status_code == 200
    assert st.load(DID)["manual_landed"]["repos"][0]["commits"] == [sha]


def test_a_merge_of_main_into_the_runs_side_is_the_landing(world):
    # the agent merges main into the run's commits, resolves, and fast-forwards main to it:
    # the merge's first parent (the run's tip) already holds the change, main does not
    lib, repo = world["lib"], world["lib"]["repo"]
    git(repo, "checkout", "-q", "-b", "landing", lib["tip"])
    p = subprocess.run(["git", "merge", "-q", "--no-edit", "main"], cwd=str(repo), capture_output=True, text=True)
    assert p.returncode != 0                                     # the conflict
    (repo / "src" / "a.py").write_text(HAND_A)
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "--no-edit")
    merge = git(repo, "rev-parse", "HEAD")
    git(repo, "checkout", "-q", "main")
    git(repo, "merge", "-q", "--ff-only", "landing")
    r = _post(world, [merge])
    assert r.status_code == 200, r.text
    assert st.load(DID)["manual_landed"]["repos"][0]["commits"] == [merge]


def test_a_line_the_base_already_had_does_not_count_for_the_run(world):
    # the run writes a second "b = 1" into src/b.py, which has one at the base
    _new_run_change(world, {"src/b.py": "b = 1\nb = 1\n"})
    other = _hand_land(world, {"src/b.py": "b = 1\nz = 0\n"})       # keeps only the base's copy
    r = _post(world, [other])
    assert r.status_code == 400 and "src/b.py" in r.json()["detail"], r.text
    _nothing_recorded()
    sha = _hand_land(world, {"src/b.py": "b = 1\nb = 1\nz = 0\n"})
    assert _post(world, [sha]).status_code == 200


def test_a_submodule_bump_is_compared_by_its_commit(world):
    lib, repo = world["lib"], world["lib"]["repo"]

    def bump(to: str, msg: str) -> str:
        git(repo, "update-index", "--add", "--cacheinfo", f"160000,{to},vendor/sub")
        git(repo, "commit", "-q", "-m", msg)
        return git(repo, "rev-parse", "HEAD")
    git(repo, "checkout", "-q", "--detach", lib["base"])
    tip = bump(lib["first"], "the run bumps the submodule")
    git(repo, "checkout", "-q", "main")
    git(repo, "update-ref", lib["ref"], tip)
    hive_return._save(DID, lib["key"], {**hive_return.load(DID, lib["key"]), "tip": tip})
    world["row"]["result"]["work"]["repos"][0]["head"] = tip         # the result names the run's tip
    wrong = bump(lib["base"], "main points it elsewhere")
    r = _post(world, [wrong])
    assert r.status_code == 400 and "vendor/sub" in r.json()["detail"], r.text
    _nothing_recorded()
    right = bump(lib["first"], "the run's bump, by hand")
    r = _post(world, [right])
    assert r.status_code == 200, r.text


def _second_repo(world, landed=False):
    app = _repo(world["tmp"], "app", DIR2, URL2, world["state"])
    world["app"] = app
    if landed:
        st2 = hive_return.load(DID, app["key"])
        hive_return._save(DID, app["key"], {**st2, "status": "landed", "landed": app["tip"],
                                            "landed_tip": app["tip"]})
    world["row"]["repos"].append({"url": URL2, "ref": "main", "dir": DIR2})
    world["row"]["result"]["work"]["repos"].append({"dir": DIR2, "url": URL2, "commits_total": 1,
                                                     "head": app["tip"], "bundle": {"available": True}})
    return app


def test_a_dropped_path_several_repositories_returned_names_its_repository(world):
    _second_repo(world)
    one = _hand_land(world, {"src/a.py": HAND_A})
    two = _hand_land(world, {"src/a.py": HAND_A + "# app\n"}, repo_key="app")
    r = _post(world, [one, two], dropped=["src/c.py"])
    assert r.status_code == 400 and "more than one repository" in r.json()["detail"]
    _nothing_recorded()
    r = _post(world, [one, two], dropped=[f"{URL}::src/c.py"])
    assert r.status_code == 400 and URL2 in r.json()["detail"]          # app's c.py is not dropped
    _nothing_recorded()
    r = _post(world, [one, two], dropped=[f"{URL}::src/c.py", f"{URL2}::src/c.py"])
    assert r.status_code == 200, r.text
    assert [x["dropped"] for x in st.load(DID)["manual_landed"]["repos"]] == [["src/c.py"], ["src/c.py"]]


def test_a_path_is_kept_as_git_names_it(world):
    # the run also returned a file whose name has two spaces in a row
    lib, repo = world["lib"], world["lib"]["repo"]
    git(repo, "checkout", "-q", "--detach", lib["tip"])
    tip = _commit(repo, {"src/two  spaces.py": "x = 1\n", "src/a::b.py": "y = 1\n"}, "one more")
    git(repo, "checkout", "-q", "main")
    git(repo, "update-ref", lib["ref"], tip)
    state = hive_return.load(DID, lib["key"])
    hive_return._save(DID, lib["key"], {**state, "tip": tip})
    world["row"]["result"]["work"]["repos"][0]["head"] = tip
    sha = _hand_land(world, {"src/a.py": HAND_A, "src/c.py": "c = 1\n"})
    r = _post(world, [sha])
    assert r.status_code == 400 and "src/two  spaces.py" in r.json()["detail"]
    # a name that holds "::" is a path, or scoped by the repository's url before it
    r = _post(world, [sha], dropped=["src/two  spaces.py", f"{URL}::src/a::b.py"])
    assert r.status_code == 200, r.text
    assert st.load(DID)["manual_landed"]["repos"][0]["dropped"] == ["src/a::b.py", "src/two  spaces.py"]


def test_an_unscoped_path_holding_the_scope_mark_is_still_a_path(world):
    lib, repo = world["lib"], world["lib"]["repo"]
    git(repo, "checkout", "-q", "--detach", lib["tip"])
    tip = _commit(repo, {"src/a::b.py": "y = 1\n"}, "one more")
    git(repo, "checkout", "-q", "main")
    git(repo, "update-ref", lib["ref"], tip)
    hive_return._save(DID, lib["key"], {**hive_return.load(DID, lib["key"]), "tip": tip})
    world["row"]["result"]["work"]["repos"][0]["head"] = tip         # the result names the run's tip
    sha = _hand_land(world, {"src/a.py": HAND_A, "src/c.py": "c = 1\n"})
    r = _post(world, [sha], dropped=["src/a::b.py"])
    assert r.status_code == 200, r.text


def test_a_hand_landing_does_not_judge_another_repositorys_return_land(world):
    _second_repo(world, landed=True)
    rc.append(DID, "agent", "land", "landed app with return-land", SID, "return_land")
    assert rc.judgment_pending(st.load(DID)) is True
    sha = _hand_land(world, {"src/a.py": HAND_A, "src/c.py": "c = 1\n"})
    assert _post(world, [sha]).status_code == 200
    rec = st.load(DID)
    assert rec["manual_landed_by"] == "agent"
    assert rc.judgment_pending(rec) is True             # app's landing still waits for accept
    d = _derived(world)
    assert d["code"] == "landed" and d["verdict"] is None and d["why"] == "judge"


def test_a_repository_left_out_is_refused(world):
    app = _repo(world["tmp"], "app", DIR2, URL2, world["state"])
    world["app"] = app
    world["row"]["repos"].append({"url": URL2, "ref": "main", "dir": DIR2})
    world["row"]["result"]["work"]["repos"].append({"dir": DIR2, "url": URL2, "commits_total": 1,
                                                     "head": app["tip"], "bundle": {"available": True}})
    sha = _hand_land(world, {"src/a.py": HAND_A, "src/c.py": "c = 1\n"})
    r = _post(world, [sha])
    assert r.status_code == 400 and "no commit you named landed " + URL2 in r.json()["detail"]
    _nothing_recorded()
    other = _hand_land(world, {"src/a.py": HAND_A + "# app\n", "src/c.py": "c = 1\n"}, repo_key="app")
    r = _post(world, [sha, other])
    assert r.status_code == 200, r.text
    assert [(x["url"], x["commits"]) for x in st.load(DID)["manual_landed"]["repos"]] == [
        (URL, [sha]), (URL2, [other])]


def test_a_repository_already_landed_by_return_land_needs_no_commit(world):
    app = _repo(world["tmp"], "app", DIR2, URL2, world["state"])
    st2 = hive_return.load(DID, app["key"])
    hive_return._save(DID, app["key"], {**st2, "status": "landed", "landed": app["tip"],
                                        "landed_tip": app["tip"]})
    world["row"]["repos"].append({"url": URL2, "ref": "main", "dir": DIR2})
    world["row"]["result"]["work"]["repos"].append({"dir": DIR2, "url": URL2, "commits_total": 1,
                                                     "head": app["tip"], "bundle": {"available": True}})
    sha = _hand_land(world, {"src/a.py": HAND_A, "src/c.py": "c = 1\n"})
    r = _post(world, [sha])
    assert r.status_code == 200, r.text
    assert [x["url"] for x in st.load(DID)["manual_landed"]["repos"]] == [URL]


def test_a_run_not_prepared_here_is_refused(world):
    sha = _hand_land(world, {"src/a.py": HAND_A, "src/c.py": "c = 1\n"})
    (world["state"] / "returns" / DID / f"{world['lib']['key']}.json").unlink()
    r = _post(world, [sha])
    assert r.status_code == 400 and "not prepared" in r.json()["detail"] and URL in r.json()["detail"]
    _nothing_recorded()
    # commits the Hive never sealed into a bundle are only there: not prepared here either
    world["row"]["result"]["work"]["repos"] = [{"dir": DIR, "url": URL, "commits_total": 2}]
    r = _post(world, [sha])
    assert r.status_code in (400, 403)
    assert "not prepared" in r.json()["detail"] or "does not offer" in r.json()["detail"]
    _nothing_recorded()


def _later_turn(world, repo_key="lib") -> str:
    """A re-run's later turn returned one more commit on top of the prepared tip: the
    result names it now, and nobody took it back."""
    x, repo = world[repo_key], world[repo_key]["repo"]
    git(repo, "checkout", "-q", "--detach", x["tip"])
    later = _commit(repo, {"src/d.py": "d = 1\n"}, "a later turn")
    git(repo, "checkout", "-q", "main")
    head = next(r for r in world["row"]["result"]["work"]["repos"] if r["dir"] == x["dir"])
    head["head"] = later
    return later


def test_an_earlier_turns_take_back_does_not_record_a_later_turn_landed_by_hand(world):
    """Turn 1 was prepared and its return-land conflicted; turn 2 then returned more commits.
    Landing turn 1's change by hand does not settle the run: turn 2's were never reviewed."""
    _later_turn(world)
    sha = _hand_land(world, {"src/a.py": HAND_A, "src/c.py": "c = 1\n"})
    r = _post(world, [sha])
    assert r.status_code == 400 and "earlier turn" in r.json()["detail"] and URL in r.json()["detail"]
    _nothing_recorded()
    assert _derived(world)["code"] == "waiting"


def test_an_earlier_turns_return_land_is_not_counted_as_handled(world):
    """A repository landed by return-land in turn 1 whose later turn returned more is not
    handled already: the hand landing of the other repository does not settle the run."""
    _second_repo(world, landed=True)
    _later_turn(world, "app")
    sha = _hand_land(world, {"src/a.py": HAND_A, "src/c.py": "c = 1\n"})
    r = _post(world, [sha])
    assert r.status_code == 400 and "earlier turn" in r.json()["detail"] and URL2 in r.json()["detail"]
    _nothing_recorded()


def test_the_route_refuses_a_child_another_session_and_the_person(world, monkeypatch):
    sha = _hand_land(world, {"src/a.py": HAND_A, "src/c.py": "c = 1\n"})
    # the agent of another session; and an agent naming another session in its body
    r = _post(world, [sha], body={"why": AGENT["why"]}, caller=Caller("agent", "s-other"))
    assert r.status_code == 403 and "another session" in r.json()["detail"]
    r = _post(world, [sha], body={**AGENT, "session": "s-other"})
    assert r.status_code == 403
    _nothing_recorded()
    # the person: their button is manual-landed
    r = _post(world, [sha], body={"why": "w"}, caller=PERSON)
    assert r.status_code == 403
    r = _post(world, [sha], body={**AGENT, "why": ""})
    assert r.status_code == 403 and "say why" in r.json()["detail"]
    _nothing_recorded()
    from core import swarm_run
    world["row"]["parent_run"] = "run_0123abcd"
    monkeypatch.setattr(swarm_run, "lead", lambda run_id: None)
    r = _post(world, [sha])
    assert r.status_code == 403 and "child of Swarm Run" in r.json()["detail"]
    _nothing_recorded()


def test_an_errored_check_refuses_a_hand_landing_as_it_refuses_return_land(world):
    sha = _hand_land(world, {"src/a.py": HAND_A, "src/c.py": "c = 1\n"})
    world["checks"] = [{"id": "tests", "status": "errored"}]
    r = _post(world, [sha])
    assert r.status_code == 403 and "errored" in r.json()["detail"]
    _nothing_recorded()


@pytest.mark.parametrize("bad", ["--output=/tmp/x", "HEAD", "main", "abc", "g" * 40, ""])
def test_a_commit_id_must_be_hex(world, bad):
    r = _post(world, [bad])
    assert r.status_code == 400 and "not a commit id" in r.json()["detail"] and "hex" in r.json()["detail"]
    _nothing_recorded()


def test_no_commit_named_is_refused(world):
    r = _post(world, [])
    assert r.status_code == 400 and "--commit" in r.json()["detail"]
    _nothing_recorded()


def test_a_run_of_many_commits_can_name_more_than_sixty(world):
    """A run that landed over many commits (a cleanup of 80) names one completing commit
    per file: the request takes them all to the check, not a validation error."""
    many = [format(i, "040x") for i in range(1, 62)]
    r = _post(world, many)
    assert r.status_code == 400, r.text
    _nothing_recorded()


# ── person-only files ───────────────────────────────────────────────────────

CI = ".github/workflows/ci.yml"


def _ci_run(world) -> str:
    """The run's change also writes a CI pipeline (hive_return.PERSON_ONLY), and its
    return-prepare state lists it as protected, as ``prepare`` does."""
    tip = _new_run_change(world, {"src/a.py": RUN_A, "src/c.py": "c = 1\n", CI: "on: push\n"})
    key = world["lib"]["key"]
    state = hive_return.load(DID, key)
    hive_return._save(DID, key, {**state, "files_total": 3, "protected_files": [CI],
                                 "files": [*state["files"], {"path": CI, "added": 1, "deleted": 0,
                                                             "protected": True}]})
    return tip


def test_an_agent_may_not_land_person_only_files_by_hand_without_naming_them_reviewed(world):
    # the release check's reproduction: the agent's land refuses the CI file, the agent
    # cherry-picks the run's commit onto main itself and records it as landed by hand
    tip = _ci_run(world)
    with pytest.raises(hive_return.ReturnError, match=r"\.github/workflows/ci\.yml"):
        hive_return.land(DID, world["lib"]["key"], tip, allow_git_exec=False)
    sha = _hand_land(world, {"src/a.py": HAND_A, "src/c.py": "c = 1\n", CI: "on: push\n"})
    r = _post(world, [sha])
    assert r.status_code == 400, r.text
    detail = r.json()["detail"]
    assert CI in detail and "--reviewed" in detail and "land them by hand" not in detail
    _nothing_recorded()
    assert _derived(world)["code"] == "waiting"                    # not landed until named reviewed


def test_declaring_a_landed_person_only_file_dropped_does_not_stand_for_reviewed(world):
    _ci_run(world)
    sha = _hand_land(world, {"src/a.py": HAND_A, "src/c.py": "c = 1\n", CI: "on: push\n"})
    r = _post(world, [sha], dropped=[CI])
    assert r.status_code == 400 and CI in r.json()["detail"] and "--reviewed" in r.json()["detail"], r.text
    _nothing_recorded()


def test_a_person_only_file_landed_in_a_commit_not_named_is_still_refused(world):
    # the CI file goes on main in a commit of its own the agent does not name, the run's
    # other files in the one it names, and it says it dropped the CI file
    _ci_run(world)
    _hand_land(world, {CI: "on: push\n"})
    sha = _hand_land(world, {"src/a.py": HAND_A, "src/c.py": "c = 1\n"})
    r = _post(world, [sha], dropped=[CI])
    assert r.status_code == 400 and CI in r.json()["detail"] and "--reviewed" in r.json()["detail"], r.text
    _nothing_recorded()


def test_a_person_only_file_left_out_on_purpose_must_still_be_named_reviewed(world):
    # the agent lands only the ordinary files and drops the CI one: the run returned it, so
    # it is named reviewed all the same (git cannot tell it is not on the branch)
    _ci_run(world)
    sha = _hand_land(world, {"src/a.py": HAND_A, "src/c.py": "c = 1\n"})
    r = _post(world, [sha], dropped=[CI])
    assert r.status_code == 400 and CI in r.json()["detail"] and "--reviewed" in r.json()["detail"], r.text
    _nothing_recorded()


def test_a_person_only_file_the_capped_review_does_not_show_is_still_refused(world):
    # the review lists fewer files than the commits change (and this one is not marked):
    # the hand landing reads base..tip whole
    _ci_run(world)
    key = world["lib"]["key"]
    state = hive_return.load(DID, key)
    hive_return._save(DID, key, {**state, "protected_files": [],
                                 "files": [f for f in state["files"] if f["path"] != CI]})
    sha = _hand_land(world, {"src/a.py": HAND_A, "src/c.py": "c = 1\n", CI: "on: push\n"})
    r = _post(world, [sha])
    assert r.status_code == 400 and CI in r.json()["detail"] and "--reviewed" in r.json()["detail"], r.text
    _nothing_recorded()


def test_the_dispatcher_lands_person_only_files_by_hand_naming_them_reviewed(world):
    # whoever dispatched the run decides whether it lands: naming the CI file it read
    # --reviewed, the agent's hand landing is recorded, listed and settles accepted
    _ci_run(world)
    sha = _hand_land(world, {"src/a.py": HAND_A, "src/c.py": "c = 1\n", CI: "on: push\n"})
    r = _post(world, [sha], body={**AGENT, "reviewed": [CI]})
    assert r.status_code == 200, r.text
    assert r.json()["repos"][0]["reviewed"] == [CI]
    rec = st.load(DID)
    assert rec["manual_landed_by"] == "agent" and rec["manual_landed"]["repos"][0]["reviewed"] == [CI]
    hand = [e for e in rc.entries(rec) if e.get("command") == "landed_by_hand"]
    assert len(hand) == 1 and hand[0]["reviewed"] == [CI] and hand[0]["commits"] == [sha]
    d = _derived(world)
    assert d["code"] == "landed" and d["verdict"] == "pass" and d["stage"] == "accepted"
    assert st.closed_state(rec) == "accepted"


def test_a_dropped_person_only_file_is_named_reviewed_too(world):
    # left out on purpose, it is still a file the run returned: named reviewed, it lands
    _ci_run(world)
    sha = _hand_land(world, {"src/a.py": HAND_A, "src/c.py": "c = 1\n"})
    r = _post(world, [sha], dropped=[CI], body={**AGENT, "reviewed": [CI]})
    assert r.status_code == 200, r.text
    assert st.load(DID)["manual_landed"]["repos"][0] == {"url": URL, "key": world["lib"]["key"], "commits": [sha],
                                                       "dropped": [CI], "reviewed": [CI]}


def test_a_missing_or_extra_reviewed_path_refuses_the_hand_landing(world):
    _ci_run(world)
    sha = _hand_land(world, {"src/a.py": HAND_A, "src/c.py": "c = 1\n", CI: "on: push\n"})
    for reviewed, named in (([], CI), (["src/a.py", CI], "src/a.py"), ([CI, ".mcp.json"], ".mcp.json"),
                            ([f"{URL}::{CI}", "AGENTS.md"], "AGENTS.md")):
        r = _post(world, [sha], body={**AGENT, "reviewed": reviewed})
        assert r.status_code == 400, (reviewed, r.text)
        detail = r.json()["detail"]
        assert named in detail and "--reviewed" in detail, (reviewed, detail)
        _nothing_recorded()
    assert _derived(world)["code"] == "waiting"
    # scoped by the repository, as --dropped is: accepted
    assert _post(world, [sha], body={**AGENT, "reviewed": [f"{URL}::{CI}"]}).status_code == 200


def test_another_session_may_not_land_person_only_files_by_hand_with_reviewed(world):
    _ci_run(world)
    sha = _hand_land(world, {"src/a.py": HAND_A, "src/c.py": "c = 1\n", CI: "on: push\n"})
    r = _post(world, [sha], body={"why": AGENT["why"], "reviewed": [CI]}, caller=Caller("agent", "s-other"))
    assert r.status_code == 403 and "another session" in r.json()["detail"], r.text
    r = _post(world, [sha], body={**AGENT, "reviewed": [CI]}, caller=PERSON)
    assert r.status_code == 403, r.text                      # the person's is the card's button
    _nothing_recorded()


def test_the_person_lands_the_person_only_files_by_hand_from_the_run_card(world):
    _ci_run(world)
    _hand_land(world, {"src/a.py": HAND_A, "src/c.py": "c = 1\n", CI: "on: push\n"})
    r = _as_person(world).post(f"/api/swarm-out/runs/{DID}/manual-landed", json={})
    assert r.status_code == 200, r.text
    assert st.load(DID)["manual_landed_at"]
    assert _derived(world)["code"] == "landed"


# ── the person-only manual-landed route ─────────────────────────────────────────────────────

def test_the_persons_manual_landed_still_settles_and_refuses_nothing_new(world):
    # not prepared here, nothing landed on main: the person's word is enough, as before
    (world["state"] / "returns" / DID / f"{world['lib']['key']}.json").unlink()
    r = _as_person(world).post(f"/api/swarm-out/runs/{DID}/manual-landed", json={})
    assert r.status_code == 200, r.text
    rec = st.load(DID)
    assert rec["manual_landed_at"] and "manual_landed_by" not in rec and "manual_landed" not in rec
    d = _derived(world)
    assert d["code"] == "landed" and d["verdict"] == "pass"
    land = next(g for g in d["funnel"]["gates"] if g["key"] == "land")
    assert (land["by"], land.get("hand")) == ("person", True)


def test_the_agent_still_may_not_say_manual_landed(world):
    # manual-landed is the person's (core/swarm_out_ops run.manual_landed): the agent's
    # caller is refused, whatever its body's by says
    for body in (AGENT, {**AGENT, "by": "person"}):
        r = world["client"].post(f"/api/swarm-out/runs/{DID}/manual-landed", json=body)
        assert r.status_code == 403 and r.json()["code"] == "not_the_person", r.text
    _nothing_recorded()


# ── the skill says it ───────────────────────────────────────────────────────

def test_the_skill_says_to_record_a_hand_landing_never_to_discard_it():
    text = (Path(__file__).resolve().parents[1] / "skills" / "s_swarm-out" / "SKILL.md").read_text()
    assert "landed-by-hand <dispatch_id> --commit" in text
    i = text.index("When `return-land` answers a conflict")
    # the worker first, by hand last
    assert text.index("a `rerun` with a correction it already wrote", i) < text.index("By hand is the last way", i)
    i = text.index("By hand is the last way", i)
    para = text[i:i + 1700]
    assert "session_worktree" in para and "landed-by-hand" in para
    assert "never `discard` a run whose code is on main" in para


# ── a landing from an earlier round's commits ───────────────────────────────

def _earlier_round(w, monkeypatch, rnd: int = 1, current: int = 2) -> dict:
    """Round *rnd* sealed the run's commits into a bundle that its record keeps here
    (moved under rounds/<rnd>/ when round *current* started), its result never offered
    them and nobody took them back; round *current*'s result brought no commits."""
    lib, repo = w["lib"], w["lib"]["repo"]
    git(repo, "update-ref", "refs/heads/hive-round", lib["tip"])
    b = w["tmp"] / "round.bundle"
    git(repo, "bundle", "create", "-q", str(b), "refs/heads/hive-round", f"^{lib['base']}")
    git(repo, "update-ref", "-d", "refs/heads/hive-round")
    git(repo, "update-ref", "-d", lib["ref"])                       # nothing taken back
    (w["state"] / "returns" / DID / f"{lib['key']}.json").unlink()
    d = w["state"] / "records" / DID
    aside = d / "rounds" / str(rnd)
    aside.mkdir(parents=True)
    data = b.read_bytes()
    (aside / f"{1:06d}-bundle-{lib['key']}.bundle").write_bytes(data)
    (aside / "manifest.jsonl").write_text(json.dumps({"seq": 1, "kind": "bundle", "key": lib["key"],
                                                      "sha256": hashlib.sha256(data).hexdigest(),
                                                      "size": len(data)}) + "\n")
    (d / ".round.json").write_text(json.dumps({"round": current}))
    w["row"]["result"]["work"]["repos"] = [{"dir": DIR, "url": URL, "commits_total": 0, "head": None}]
    w["row"]["repos"][0]["sha"] = lib["base"]                       # where the run started
    monkeypatch.setattr(hive_return, "_checkout", lambda brain, url: repo)
    return lib


def test_a_landing_from_an_earlier_rounds_bundle_is_recorded_and_the_run_settles(world, monkeypatch):
    lib = _earlier_round(world, monkeypatch)
    d = _derived(world)
    assert (d["stage"], d["why"], d["code"]) == ("stopped", "nothing_to_land", "none")
    sha = _hand_land(world, {"src/a.py": HAND_A, "src/c.py": "c = 1\n"})
    r = _post(world, [sha[:12]], body={**AGENT, "why": "recovered round 1's commit from its bundle and landed it"})
    assert r.status_code == 200, r.text
    rec = st.load(DID)
    assert rec["manual_landed_by"] == "agent"
    assert rec["manual_landed"]["repos"] == [{"url": URL, "key": lib["key"], "commits": [sha], "dropped": [], "reviewed": [],
                                              "round": 1}]
    assert git(lib["repo"], "rev-parse", lib["ref"]) == lib["tip"]   # taken into refs/hive
    hand = [e for e in rc.entries(rec) if e.get("command") == "landed_by_hand"]
    assert len(hand) == 1 and hand[0]["commits"] == [sha]
    d = _derived(world)
    assert (d["code"], d["verdict"], d["stage"]) == ("landed", "pass", "accepted")
    assert d["settles"] and d["why_not"] == []
    land = next(g for g in d["funnel"]["gates"] if g["key"] == "land")
    assert (land["state"], land["ref"], land.get("hand")) == ("done", sha, True)


def test_a_landing_from_an_earlier_round_is_refused_for_commits_git_does_not_accept(world, monkeypatch):
    lib = _earlier_round(world, monkeypatch)
    repo = lib["repo"]
    git(repo, "checkout", "-q", "-b", "side")
    off = _commit(repo, {"src/a.py": HAND_A, "src/c.py": "c = 1\n"}, "not on main")
    git(repo, "checkout", "-q", "main")
    r = _post(world, [off])
    assert r.status_code == 400 and "not on main" in r.json()["detail"], r.text
    r = _post(world, [lib["base"]])
    assert r.status_code == 400 and "older than the run's base" in r.json()["detail"], r.text
    unrelated = _hand_land(world, {"docs/notes.md": "unrelated\n"})
    r = _post(world, [unrelated])
    assert r.status_code == 400 and "none of the files" in r.json()["detail"], r.text
    _nothing_recorded()
    assert _derived(world)["stage"] == "stopped"
    # the take stays: the run's ref is at the kept bundle's tip, where a re-run starts too
    assert git(repo, "rev-parse", lib["ref"]) == lib["tip"]


def test_a_landing_from_rounds_with_no_kept_bundle_is_refused(world, monkeypatch):
    # --round while the current result has commits of its own: those are what land
    sha = _hand_land(world, {"src/a.py": HAND_A, "src/c.py": "c = 1\n"})
    r = _post(world, [sha], body={**AGENT, "round": 1})
    assert r.status_code in (400, 403) and "commits of its own" in r.json()["detail"], r.text
    _nothing_recorded()
    _earlier_round(world, monkeypatch)
    r = _post(world, [sha], body={**AGENT, "round": 3})              # no such round kept
    assert r.status_code == 400 and "round 3" in r.json()["detail"], r.text
    _nothing_recorded()
    # no round left a bundle here at all
    import shutil
    shutil.rmtree(world["state"] / "records" / DID / "rounds")
    r = _post(world, [sha])
    assert r.status_code == 400 and "any of its rounds" in r.json()["detail"], r.text
    _nothing_recorded()


def test_a_landing_from_an_earlier_round_is_refused_over_an_errored_check(world, monkeypatch):
    """An errored check of the run's current result still refuses the agent's record, on
    this path too: the agent re-runs the run (the next round starts from the earlier
    round's commits and brings them back with checks of their own), never records past
    the check."""
    _earlier_round(world, monkeypatch)
    world["checks"] = [{"id": "tests", "status": "errored"}]
    sha = _hand_land(world, {"src/a.py": HAND_A, "src/c.py": "c = 1\n"})
    r = _post(world, [sha])
    assert r.status_code == 403 and "errored" in r.json()["detail"], r.text
    _nothing_recorded()


def test_a_person_only_file_in_an_earlier_rounds_bundle_is_refused(world, monkeypatch):
    """The kept-bundle path refuses a run that returned a person-only path, as
    return-land and the other hand-landing path do."""
    lib = _earlier_round(world, monkeypatch)
    repo = lib["repo"]
    git(repo, "checkout", "-q", "--detach", lib["tip"])
    tip = _commit(repo, {CI: "on: push\n"}, "the run's CI change")
    git(repo, "checkout", "-q", "main")
    git(repo, "update-ref", "refs/heads/hive-round", tip)
    b = world["tmp"] / "round-ci.bundle"
    git(repo, "bundle", "create", "-q", str(b), "refs/heads/hive-round", f"^{lib['base']}")
    git(repo, "update-ref", "-d", "refs/heads/hive-round")
    aside = world["state"] / "records" / DID / "rounds" / "1"
    data = b.read_bytes()
    (aside / f"{2:06d}-bundle-{lib['key']}.bundle").write_bytes(data)
    with open(aside / "manifest.jsonl", "a") as f:
        f.write(json.dumps({"seq": 2, "kind": "bundle", "key": lib["key"],
                            "sha256": hashlib.sha256(data).hexdigest(), "size": len(data)}) + "\n")
    sha = _hand_land(world, {"src/a.py": HAND_A, "src/c.py": "c = 1\n", CI: "on: push\n"})
    r = _post(world, [sha], dropped=[CI])
    assert r.status_code == 400 and CI in r.json()["detail"], r.text
    _nothing_recorded()


# ── a landing from the patch files the run returned ─────────────────────────
# A Hive run whose landing could not make its commit handed its change back as patch
# files in Outputs/<dispatch>/; no round brought commits. The host applied them (git am)
# and names those commits and patch files: git here checks the commits against the change
# the patches make on the run's start.

def _place(w, folder: str, name: str, data: bytes) -> str:
    """A returned file placed in the Brain as a pull places it: its bytes at *folder*/*name*
    in the workspace, its record entry (with the sha256 checked at the pull) in the run's
    manifest, and where it went in placed.json (core/hive_files)."""
    ws, d = w["tmp"] / "ws", w["state"] / "records" / DID
    (ws / folder).mkdir(parents=True, exist_ok=True)
    (ws / folder / name).write_bytes(data)
    d.mkdir(parents=True, exist_ok=True)
    placed = json.loads((d / "placed.json").read_text()) if (d / "placed.json").exists() else {}
    seq = len(placed) + 1
    path = f"Outputs/{DID}/{name}"
    with open(d / "manifest.jsonl", "a") as f:
        f.write(json.dumps({"seq": seq, "kind": "file", "path": path,
                            "sha256": hashlib.sha256(data).hexdigest(), "size": len(data)}) + "\n")
    placed[str(seq)] = {"path": path, "listed": path, "local": f"{folder}/{name}", "error": None}
    (d / "placed.json").write_text(json.dumps(placed))
    return path


def _outputs_run(w, monkeypatch, files: dict | None = None, extra: dict | None = None) -> dict:
    """The run's change (base..tip of the lib fixture, or *files* on the base) exists here
    only as format-patch files placed in the Brain; no ref, no bundle, no take-back.
    *extra*: more changes the run returned as further patch files ({name: files})."""
    from core import project_registry
    lib, repo = w["lib"], w["lib"]["repo"]
    tip = lib["tip"]
    if files is not None:
        git(repo, "checkout", "-q", "--detach", lib["base"])
        tip = _commit(repo, files, "the run's change")
        git(repo, "checkout", "-q", "main")
    folder = f"Projects/Lib/deliverables/hive/2026-12-18-{DID}/Outputs/{DID}"
    made = w["tmp"] / "made"
    git(repo, "format-patch", "-q", "-o", str(made), f"{lib['base']}..{tip}")
    patches = [_place(w, folder, p.name, p.read_bytes()) for p in sorted(made.glob("*.patch"))]
    assert patches
    for name, more in (extra or {}).items():
        git(repo, "checkout", "-q", "--detach", lib["base"])
        other = _commit(repo, more, name)
        git(repo, "checkout", "-q", "main")
        data = subprocess.run(["git", "format-patch", "--stdout", f"{other}^..{other}"], cwd=str(repo),
                              check=True, capture_output=True).stdout
        _place(w, folder, name, data)
    git(repo, "update-ref", "-d", lib["ref"])                       # nothing came back as commits
    (w["state"] / "returns" / DID / f"{lib['key']}.json").unlink()
    w["row"]["result"]["work"]["repos"] = [{"dir": DIR, "url": URL, "commits_total": 0, "head": None}]
    w["row"]["repos"][0]["sha"] = lib["base"]                       # where the run started
    monkeypatch.setattr(project_registry, "get_swarmws", lambda: str(w["tmp"] / "ws"))
    monkeypatch.setattr(hive_return, "_checkout", lambda brain, url: repo)
    return {"tip": tip, "patches": patches, "ws": w["tmp"] / "ws", "folder": folder}


def test_a_landing_from_the_runs_returned_patches_is_recorded_and_the_run_settles(world, monkeypatch):
    run = _outputs_run(world, monkeypatch)
    d = _derived(world)
    assert (d["stage"], d["why"], d["code"]) == ("stopped", "nothing_to_land", "none")
    # without naming the patches: refused, and the refusal names them
    sha = _hand_land(world, {"src/a.py": HAND_A, "src/c.py": "c = 1\n"})
    r = _post(world, [sha])
    assert r.status_code == 400 and "--patch" in r.json()["detail"] \
        and run["patches"][0] in r.json()["detail"], r.text
    _nothing_recorded()
    r = _post(world, [sha[:12]], body={**AGENT, "why": "applied the run's patches with git am and landed them",
                                       "patches": run["patches"]})
    assert r.status_code == 200, r.text
    rec = st.load(DID)
    lib = world["lib"]
    assert rec["manual_landed_by"] == "agent"
    assert rec["manual_landed"]["repos"] == [{"url": URL, "key": lib["key"], "commits": [sha], "dropped": [],
                                              "reviewed": [], "patches": run["patches"]}]
    # the change the patches make, kept where the check read it: the run's own tree
    ref = f"refs/hive/{DID}/{lib['key']}-outputs"
    assert git(lib["repo"], "rev-parse", f"{ref}^{{tree}}") == git(lib["repo"], "rev-parse", f"{lib['tip']}^{{tree}}")
    assert git(lib["repo"], "rev-parse", f"{ref}^") == lib["base"]
    hand = [e for e in rc.entries(rec) if e.get("command") == "landed_by_hand"]
    assert len(hand) == 1 and hand[0]["commits"] == [sha] and hand[0]["kind"] == "by_hand"
    d = _derived(world)
    assert (d["code"], d["verdict"], d["stage"]) == ("landed", "pass", "accepted")
    assert d["settles"] and d["why_not"] == []
    land = next(g for g in d["funnel"]["gates"] if g["key"] == "land")
    assert (land["state"], land["ref"], land.get("hand")) == ("done", sha, True)


def test_a_patch_is_named_by_its_place_here_too(world, monkeypatch):
    run = _outputs_run(world, monkeypatch)
    sha = _hand_land(world, {"src/a.py": HAND_A, "src/c.py": "c = 1\n"})
    from core import hive_files
    local = [x["local"] for x in hive_files.placed(DID)]
    r = _post(world, [sha], body={**AGENT, "patches": local})
    assert r.status_code == 200, r.text
    assert st.load(DID)["manual_landed"]["repos"][0]["patches"] == run["patches"]


def test_a_landing_from_patches_is_refused_when_git_does_not_accept_it(world, monkeypatch):
    run = _outputs_run(world, monkeypatch)
    repo, lib = world["lib"]["repo"], world["lib"]
    body = {**AGENT, "patches": run["patches"]}
    # a commit not on the branch
    git(repo, "checkout", "-q", "-b", "side")
    off = _commit(repo, {"src/a.py": HAND_A, "src/c.py": "c = 1\n"}, "not on main")
    git(repo, "checkout", "-q", "main")
    r = _post(world, [off], body=body)
    assert r.status_code == 400 and "not on main" in r.json()["detail"], r.text
    # older than the run's start
    r = _post(world, [lib["base"]], body=body)
    assert r.status_code == 400 and "older than the run's base" in r.json()["detail"], r.text
    # only part of the change landed
    part = _hand_land(world, {"src/c.py": "c = 1\n"})
    r = _post(world, [part], body=body)
    assert r.status_code == 400 and "src/a.py" in r.json()["detail"], r.text
    # a file the run never returned
    full = _hand_land(world, {"src/a.py": HAND_A})
    r = _post(world, [full], body={**AGENT, "patches": [f"Outputs/{DID}/nope.patch"]})
    assert r.status_code == 400 and "not a file this run returned" in r.json()["detail"], r.text
    # a returned file that does not apply to the run's start
    bad = _place(world, run["folder"], "0009-bad.patch",
                 b"--- a/src/zzz.py\n+++ b/src/zzz.py\n@@ -1 +1 @@\n-nothing\n+else\n")
    r = _post(world, [full], body={**AGENT, "patches": [*run["patches"], bad]})
    assert r.status_code == 400 and "0009-bad.patch does not apply" in r.json()["detail"], r.text
    # --patch with --round: two sources
    r = _post(world, [full], body={**body, "round": 1})
    assert r.status_code == 400 and "two different sources" in r.json()["detail"], r.text
    _nothing_recorded()
    assert _derived(world)["stage"] == "stopped"


def test_a_returned_patch_changed_here_is_refused(world, monkeypatch):
    """What is checked is what the run sent: a placed patch whose bytes no longer match its
    record entry's sha256 is refused, named or not."""
    run = _outputs_run(world, monkeypatch)
    sha = _hand_land(world, {"src/a.py": HAND_A, "src/c.py": "c = 1\n"})
    f = run["ws"] / run["folder"] / Path(run["patches"][0]).name
    f.write_bytes(f.read_bytes().replace(b"c = 1", b"c = 2"))
    r = _post(world, [sha], body={**AGENT, "patches": run["patches"]})
    assert r.status_code == 400 and "changed here since it came back" in r.json()["detail"], r.text
    _nothing_recorded()


def test_every_returned_patch_file_must_be_named(world, monkeypatch):
    """The run's change is every patch file it returned, never the agent's pick: naming
    only some is refused (so a person-only change in another cannot land unreviewed), and
    once all are named their person-only files must be named reviewed, landed or dropped."""
    run = _outputs_run(world, monkeypatch, extra={"0002-ci.patch": {CI: "on: push\n"}})
    _place(world, run["folder"], "notes.md", b"# what the run did\n")      # a document, no patch
    sha = _hand_land(world, {"src/a.py": HAND_A, "src/c.py": "c = 1\n", CI: "on: push\n"})
    r = _post(world, [sha], body={**AGENT, "patches": run["patches"]})
    assert r.status_code == 400 and "0002-ci.patch" in r.json()["detail"] \
        and "not named" in r.json()["detail"] and "notes.md" not in r.json()["detail"], r.text
    _nothing_recorded()
    both = [*run["patches"], f"Outputs/{DID}/0002-ci.patch"]
    r = _post(world, [sha], body={**AGENT, "patches": both})
    assert r.status_code == 400 and CI in r.json()["detail"], r.text           # not named reviewed
    _nothing_recorded()
    r = _post(world, [sha], body={**AGENT, "patches": both, "reviewed": [CI]})
    assert r.status_code == 200, r.text


def test_a_person_only_file_left_out_of_the_landing_is_still_named_reviewed(world, monkeypatch):
    run = _outputs_run(world, monkeypatch, extra={"0002-ci.diff": {CI: "on: push\n"}})
    sha = _hand_land(world, {"src/a.py": HAND_A, "src/c.py": "c = 1\n"})
    both = [*run["patches"], f"Outputs/{DID}/0002-ci.diff"]
    r = _post(world, [sha], body={**AGENT, "patches": both}, dropped=[CI])
    assert r.status_code == 400 and CI in r.json()["detail"], r.text
    _nothing_recorded()
    r = _post(world, [sha], body={**AGENT, "patches": both, "reviewed": [CI], "dropped": [CI]})
    assert r.status_code == 200, r.text
    assert st.load(DID)["manual_landed"]["repos"][0]["dropped"] == [CI]


def test_a_mnemonic_prefix_patch_is_read_as_git_am_reads_it(world, monkeypatch):
    """A returned diff written with diff.mnemonicPrefix (i/ and w/) is applied as git am
    applies it: its person-only file is in the check."""
    run = _outputs_run(world, monkeypatch)
    ci = (f"diff --git i/{CI} w/{CI}\nnew file mode 100644\nindex 0000000..1111111\n"
          f"--- /dev/null\n+++ w/{CI}\n@@ -0,0 +1 @@\n+on: push\n").encode()
    name = _place(world, run["folder"], "0002-ci.diff", ci)
    sha = _hand_land(world, {"src/a.py": HAND_A, "src/c.py": "c = 1\n", CI: "on: push\n"})
    r = _post(world, [sha], body={**AGENT, "patches": [*run["patches"], name]})
    assert r.status_code == 400 and CI in r.json()["detail"], r.text
    r = _post(world, [sha], body={**AGENT, "patches": [*run["patches"], name], "reviewed": [CI]})
    assert r.status_code == 200, r.text


def test_a_returned_patch_renaming_a_person_only_file_away_needs_it_reviewed(world, monkeypatch):
    """A rename takes a person-only file away: both its sides are in the run's change, so
    the old path must be named reviewed like any person-only file the run touches."""
    repo, lib = world["lib"]["repo"], world["lib"]
    git(repo, "checkout", "-q", "--detach", lib["base"])
    ci_base = _commit(repo, {CI: "on: push\n"}, "ci on the base")
    world["lib"]["base"] = ci_base                      # the run started where CI exists
    git(repo, "checkout", "-q", "--detach", ci_base)
    git(repo, "mv", CI, "old-ci.yml")
    git(repo, "commit", "-q", "-m", "rename ci away")
    renamed = git(repo, "rev-parse", "HEAD")
    git(repo, "checkout", "-q", "main")
    world["lib"]["tip"] = renamed
    run = _outputs_run(world, monkeypatch)
    sha = _hand_land(world, {"old-ci.yml": "on: push\n"})
    r = _post(world, [sha], body={**AGENT, "patches": run["patches"]}, dropped=[CI])
    assert r.status_code == 400 and CI in r.json()["detail"], r.text
    _nothing_recorded()


def test_a_returned_mbox_with_a_corrupt_patch_refuses_rather_than_passes(world, monkeypatch):
    """A returned patch git cannot apply whole (a good person-only patch, then a corrupt
    one: git am would still commit the first) refuses the record: it is part of the run's
    change, and the check fails closed."""
    run = _outputs_run(world, monkeypatch)
    repo = world["lib"]["repo"]
    git(repo, "checkout", "-q", "--detach", world["lib"]["base"])
    ci = _commit(repo, {CI: "on: push\n"}, "ci")
    git(repo, "checkout", "-q", "main")
    good = subprocess.run(["git", "format-patch", "--stdout", f"{ci}^..{ci}"], cwd=str(repo), check=True,
                          capture_output=True).stdout
    _place(world, run["folder"], "0002-two.mbox",
           good + b"From 0000000000000000000000000000000000000000 Mon Sep 17 00:00:00 2001\n"
                  b"Subject: [PATCH 2/2] broken\n\n---\ndiff --git a/x b/x\n--- a/x\n+++ b/x\n@@ -1,2 +1,2 @@\n-z\n")
    sha = _hand_land(world, {"src/a.py": HAND_A, "src/c.py": "c = 1\n", CI: "on: push\n"})
    r = _post(world, [sha], body={**AGENT, "patches": [*run["patches"], f"Outputs/{DID}/0002-two.mbox"],
                                  "reviewed": [CI]})
    assert r.status_code == 400 and "0002-two.mbox does not apply" in r.json()["detail"], r.text
    _nothing_recorded()


def test_a_named_commit_may_not_carry_a_person_only_file_the_patches_do_not_change(world, monkeypatch):
    """A patch applied another way than git reads it (patch -p0 of a prefix-less diff) can
    land a person-only path the patches, read by git, do not change: the commits named for
    the run's patches change no person-only path beyond theirs."""
    run = _outputs_run(world, monkeypatch)
    sha = _hand_land(world, {"src/a.py": HAND_A, "src/c.py": "c = 1\n", CI: "on: push\n"})
    r = _post(world, [sha], body={**AGENT, "patches": run["patches"]})
    assert r.status_code == 400 and CI in r.json()["detail"] and "do not change" in r.json()["detail"], r.text
    _nothing_recorded()


def test_the_hint_names_the_url_form_for_several_repositories(world, monkeypatch):
    run = _outputs_run(world, monkeypatch)
    one = st._patches_hint(DID, world["row"])
    assert run["patches"][0] in one and "<url>::<path>" not in one
    two = {**world["row"], "repos": [*world["row"]["repos"], {"url": URL2, "ref": "main", "dir": DIR2}]}
    assert "<url>::<path>" in st._patches_hint(DID, two)


def test_patches_are_refused_on_a_run_whose_result_brought_commits(world):
    sha = _hand_land(world, {"src/a.py": HAND_A, "src/c.py": "c = 1\n"})
    r = _post(world, [sha], body={**AGENT, "patches": [f"Outputs/{DID}/0001-x.patch"]})
    assert r.status_code == 400 and "commits of its own" in r.json()["detail"], r.text
    _nothing_recorded()


def test_a_person_only_file_in_the_returned_patches_must_be_named_reviewed(world, monkeypatch):
    run = _outputs_run(world, monkeypatch, files={"src/c.py": "c = 1\n", CI: "on: push\n"})
    sha = _hand_land(world, {"src/c.py": "c = 1\n", CI: "on: push\n"})
    r = _post(world, [sha], body={**AGENT, "patches": run["patches"]})
    assert r.status_code == 400 and CI in r.json()["detail"], r.text
    _nothing_recorded()
    r = _post(world, [sha], body={**AGENT, "patches": run["patches"], "reviewed": [CI]})
    assert r.status_code == 200, r.text
    assert st.load(DID)["manual_landed"]["repos"][0]["reviewed"] == [CI]


def test_the_cli_and_the_skill_name_landed_by_hand_from_patches(monkeypatch):
    from scripts import swarm_out as cli
    sent = []
    monkeypatch.setattr(cli, "_call", lambda method, path, body=None, **k: sent.append((path, body)) or 0)
    assert cli.main(["landed-by-hand", DID, "--commit", "abcdef1", "--patch", f"Outputs/{DID}/0001-a.patch",
                     "--patch", f"Outputs/{DID}/0002-b.patch", "--why", "applied them"]) == 0
    path, body = sent[-1]
    assert path == f"/runs/{DID}/landed-by-hand"
    assert body["patches"] == [f"Outputs/{DID}/0001-a.patch", f"Outputs/{DID}/0002-b.patch"]
    assert body["commits"] == ["abcdef1"] and "round" not in body
    text = (Path(__file__).resolve().parents[1] / "skills" / "s_swarm-out" / "SKILL.md").read_text()
    assert "--patch <returned file>" in text and "landed-by-hand --patch" in text
    i = text.index("handed its change back as")
    para = text[i:i + 1400]
    assert "git am" in para and "--patch <path>" in para and "settles as accepted" in para
