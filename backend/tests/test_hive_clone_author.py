"""A Hive's writable clone commits as the person whose Host sent the task.

Real git in temporary repositories and a real work order (core/hive_workspace). One
question per test:

1. Does ``checkout_identity`` read the pair the Host's checkout commits with, and give
   none when the pair is incomplete or the repository's ``[landing] author`` is ``swarm``?
2. Does the Task Spec row carry it, and do ``_work_repos`` and a new round's work order
   keep it for a writable repository only?
3. Does the Hive refuse an ``author`` that is not a git name and e-mail, and give a
   writable clone the order's author (SwarmAI's own identity when the order names none,
   none at all on a read-only clone)?
"""
from __future__ import annotations

import subprocess

import pytest
import yaml

from core import hive_workspace as hw
from core import task_repos
from core.git_identity import checkout_identity
from core.repo_pipeline_config import SWARM_IDENTITY
from tests.test_hive_workspace import URL, URL2, W1, W2, _g, _repo, world  # noqa: F401 — the fixture

PERSON = {"name": "Ada Lovelace", "email": "ada@example.com"}


@pytest.fixture(autouse=True)
def _no_system_config(monkeypatch):
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")


def _config(repo, key) -> str:
    return subprocess.run(["git", "-C", str(repo), "config", "--get", key],
                          capture_output=True, text=True).stdout.strip()


def _person(repo) -> None:
    _g(repo, "config", "user.name", PERSON["name"])
    _g(repo, "config", "user.email", PERSON["email"])


# ── 1 ────────────────────────────────────────────────────────────────────────
def test_checkout_identity_is_the_pair_the_checkout_commits_with(world):  # noqa: F811
    host = world["host"]
    assert checkout_identity(host) is None                 # no user.* anywhere: git's guess is never sent
    _g(host, "config", "user.email", PERSON["email"])
    assert checkout_identity(host) is None                 # half a pair
    _g(host, "config", "user.name", PERSON["name"])
    assert checkout_identity(host) == PERSON
    (host / ".swarmai").mkdir()
    (host / ".swarmai" / "pipeline.toml").write_text('[landing]\nauthor = "swarm"\n')
    _g(host, "add", ".swarmai")
    _g(host, "commit", "-qm", "swarm lands")
    assert checkout_identity(host) is None                 # the repository asks for the product's
    _g(host, "config", "user.name", "Bad <name>")
    assert checkout_identity(host) is None


def test_author_value_keeps_only_a_git_name_and_email():
    assert task_repos.author_value(None) is None
    assert task_repos.author_value(dict(PERSON)) == PERSON
    for bad in ({"name": "x"}, {**PERSON, "extra": 1}, {**PERSON, "name": "a\nb"},
                {**PERSON, "name": "a <b>"}, {**PERSON, "email": "no-at"}, {**PERSON, "email": "a b@c"},
                {**PERSON, "name": " padded"}, {**PERSON, "name": ""}, {**PERSON, "name": "x" * 201},
                {**PERSON, "email": 7}, ["a list"], {**PERSON, "name": "-c x"},
                {**PERSON, "name": "Ada\u202eecalvol"}, {**PERSON, "name": "Ada\u2028L"},
                {**PERSON, "name": "Ada\x85L"}):
        with pytest.raises(task_repos.TaskRepoError):
            task_repos.author_value(bad)


# ── 2 ────────────────────────────────────────────────────────────────────────
def test_the_task_spec_row_and_the_work_order_carry_the_checkouts_author(world, tmp_path, monkeypatch):  # noqa: F811
    from core import swarm_out, task_spec
    import core.project_registry as pr
    ws = tmp_path / "brainws"
    d = ws / "Projects" / "Lib"
    d.mkdir(parents=True)
    monkeypatch.setattr(pr, "get_swarmws", lambda: ws)
    (d / "bindings.yaml").write_text(yaml.safe_dump({"bindings": [{
        "repo": "lib", "kind": "external", "clone": URL, "worktree": str(world["host"]),
        "delivery_contract": {"remote_kind": "github-pr", "branch": "main", "review_path": "github-pr",
                              "auto_send": "manual-push"}}]}))
    assert "author" not in task_spec._brain_repos(d, "code-change", ["lib"])[0]
    _person(world["host"])
    row = task_spec._brain_repos(d, "code-change", ["lib"])[0]
    assert row["author"] == PERSON
    entry = {"url": row["url"], "ref": "main", "name": "lib", "author": row["author"]}
    assert swarm_out._work_repos(task_repos.parse([{**entry, "access": "write"}]))[0]["author"] == PERSON
    assert "author" not in swarm_out._work_repos(task_repos.parse([{**entry, "access": "read"}]))[0]

def test_a_new_round_keeps_the_author_of_the_dispatch_row(world):  # noqa: F811
    """The dispatch row's repos are the prepared order's (``task_repos_of``, as
    core/swarm_out ``dispatch`` writes them): a new round (Elastic Workers) reads the
    author from there."""
    from core import swarm_out
    order = hw.prepare(world["ws"], W1, [{**_repo(world["a"]), "author": PERSON},
                                         {**_repo(world["a"], access="read", name="ro", url=URL2),
                                          "author": PERSON}])
    row = {"repos": task_repos.parse(hw.task_repos_of(order))}
    assert [r.get("author") for r in row["repos"]] == [PERSON, None]
    starts = [{"url": URL, "ref": "main", "sha": world["a"]}, {"url": URL2, "ref": "main", "sha": world["a"]}]
    assert [r.get("author") for r in swarm_out._new_round_work(row, starts)] == [PERSON, None]


# ── 3 ────────────────────────────────────────────────────────────────────────
def test_a_writable_clone_commits_as_the_orders_author(world):  # noqa: F811
    order = hw.prepare(world["ws"], W1, [{**_repo(world["a"]), "author": PERSON}])
    clone = world["ws"] / order["repos"][0]["dir"]
    assert (_config(clone, "user.name"), _config(clone, "user.email")) == (PERSON["name"], PERSON["email"])
    assert hw.load(world["ws"], W1)["repos"][0]["author"] == PERSON
    (clone / "work").write_text("work")
    for args in (["add", "work"], ["commit", "-qm", "work"]):      # plain git: the clone's own config
        subprocess.run(["git", "-C", str(clone), *args], check=True, capture_output=True)
    assert subprocess.run(["git", "-C", str(clone), "log", "-1", "--format=%an <%ae>|%cn <%ce>"],
                          capture_output=True, text=True, check=True).stdout.strip() == \
        f"{PERSON['name']} <{PERSON['email']}>|{PERSON['name']} <{PERSON['email']}>"


def test_without_an_author_a_writable_clone_keeps_the_products_identity(world):  # noqa: F811
    order = hw.prepare(world["ws"], W1, [_repo(world["a"])])
    clone = world["ws"] / order["repos"][0]["dir"]
    assert (_config(clone, "user.name"), _config(clone, "user.email")) == SWARM_IDENTITY
    assert "author" not in hw.load(world["ws"], W1)["repos"][0]


def test_a_read_only_clone_gets_no_identity_and_a_bad_author_is_refused(world):  # noqa: F811
    order = hw.prepare(world["ws"], W1, [{**_repo(world["a"], access="read"), "author": PERSON}])
    clone = world["ws"] / order["repos"][0]["dir"]
    assert _config(clone, "user.email") == "" and "author" not in hw.load(world["ws"], W1)["repos"][0]
    with pytest.raises(hw.WorkError):
        hw.prepare(world["ws"], W2, [{**_repo(world["a"]), "author": {**PERSON, "name": "a\nb"}}])
