"""How many git processes a SHIP background pass starts when nothing changed (core/ship_ledger
``refresh_all``, the Swarm Out refresh loop's pass every 60 s, and core/attention_authority's
ship collectors), and that each answer kept between passes equals a fresh one.

Method: real git repositories in tmp_path with local bare origins, bound by a real
``bindings.yaml``; every process is counted where Python starts one (``subprocess.Popen``).
"""
from __future__ import annotations

import os
import subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from core import attention_authority as aa
from core import caller_identity, ship_engine, ship_git, ship_ledger, ship_policy

LAND = "swarm-land session/{k}-{n} session={k} turn=none onto={o}"
KEY = "0123456789ab"


def _g(cwd, *a, env=None, check=True):
    return subprocess.run(["git", "-C", str(cwd), "-c", "core.hooksPath=/dev/null", *a], check=check,
                          capture_output=True, text=True, env={**os.environ, **(env or {})}).stdout.strip()


@pytest.fixture(autouse=True)
def _iso(tmp_path, monkeypatch):
    data = tmp_path / "appdata"
    (data / "SwarmWS").mkdir(parents=True)
    (tmp_path / "home").mkdir()
    monkeypatch.setattr("config.get_app_data_dir", lambda: data)
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    for k in ("NAME", "EMAIL"):
        monkeypatch.setenv(f"GIT_AUTHOR_{k}", "t@t")
        monkeypatch.setenv(f"GIT_COMMITTER_{k}", "t@t")
    for k in ("SWARM_APP_SESSION_ID", "SWARM_TURN_ID", "GIT_REFLOG_ACTION", "SWARMAI_MODE",
              "SWARM_WORKSPACE"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setattr(ship_engine, "SETTLE_S", 0)
    monkeypatch.setattr(ship_git, "_PERSON", [None])
    monkeypatch.setattr(ship_git, "_CARRIED", {})


def _commit(repo, name) -> str:
    (repo / name).write_text(name + "\n")
    _g(repo, "add", "-A")
    _g(repo, "commit", "-qm", name)
    return _g(repo, "rev-parse", "HEAD")


def _repo(tmp_path, name) -> Path:
    """A checkout of a bare origin that holds its first commit."""
    origin = tmp_path / f"{name}.git"
    subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(origin)], check=True)
    r = (tmp_path / name).resolve()
    subprocess.run(["git", "clone", "-q", str(origin), str(r)], check=True, capture_output=True)
    _g(r, "checkout", "-q", "-B", "main")
    _commit(r, "init")
    _g(r, "push", "-q", "-u", "origin", "main")
    return r


def _land(repo, name) -> str:
    onto = _g(repo, "rev-parse", "main")
    _g(repo, "checkout", "-q", "-b", f"side-{name}")
    _commit(repo, name)
    _g(repo, "checkout", "-q", "main")
    _g(repo, "merge", "-q", "--ff-only", f"side-{name}",
       env={"GIT_REFLOG_ACTION": LAND.format(k=KEY, n=name, o=onto)})
    return _g(repo, "rev-parse", "main")


def _bind(repos) -> None:
    from config import get_swarmws
    d = get_swarmws() / "Projects" / "P"
    d.mkdir(parents=True, exist_ok=True)
    rows = "".join(f"- repo: {r.name}\n  kind: external\n  clone: {r}.git\n  worktree: {r}\n"
                   "  delivery_contract:\n    remote_kind: github-pr\n    branch: main\n"
                   "    review_path: pr\n    auto_send: never\n" for r in repos)
    (d / "bindings.yaml").write_text("bindings:\n" + rows)


def _grant(repo) -> None:
    ship_policy.set_grant(caller_identity.PERSON, repo, "auto", "main",
                          expect=ship_policy.grant_url(repo))


@pytest.fixture()
def started(monkeypatch):
    """Every git process started from here on: (checkout, subcommand and its first options)."""
    calls: "list[tuple[str, tuple]]" = []
    real = subprocess.Popen

    class Popen(real):
        def __init__(self, args, *a, **k):
            argv = [str(x) for x in args] if isinstance(args, (list, tuple)) else [str(args)]
            if os.path.basename(argv[0]) == "git":
                where = argv[argv.index("-C") + 1] if "-C" in argv else ""
                rest = argv[1:]
                while rest and rest[0] in ("-C", "-c"):
                    rest = rest[2:]
                calls.append((where, tuple(rest)))
            super().__init__(args, *a, **k)
    monkeypatch.setattr(subprocess, "Popen", Popen)
    return calls


def _bound_repositories(tmp_path) -> "list[Path]":
    """The states a bound repository is in between landings: not granted with landings above
    origin; granted and everything on origin; granted with a landing its owner holds."""
    plain, shipped, held = (_repo(tmp_path, n) for n in ("plain", "shipped", "held"))
    _bind([plain, shipped, held])
    assert [r for r, _b in ship_ledger.bound_repos()] == [plain, shipped, held]
    _land(plain, "one")
    _land(plain, "two")
    _grant(shipped)
    _land(shipped, "one")
    _grant(held)
    _land(held, "one")
    new = _land(held, "two")
    led = ship_ledger.refresh(held, "main")
    ship_ledger.hold(held, next(x["id"] for x in led["landings"] if x["new"] == new), "wait")
    return [plain, shipped, held]


def _asks(started, *words, repo=None) -> list:
    return [c for w, c in started if c[:len(words)] == words and (repo is None or w == str(repo))]


#: the git processes one unchanged pass starts in a checkout, per state (before the origin
#: and containment answers were kept: 27, 52 and 82)
CEILING = {"plain": 7, "shipped": 13, "held": 28}


def test_an_unchanged_pass_asks_git_nothing_it_already_knows(tmp_path, started):
    repos = _bound_repositories(tmp_path)
    assert [r.get("ship") for r in ship_ledger.refresh_all()] == [None, "pushed", "pushed"]
    settled = ship_ledger.refresh_all()
    assert [r.get("ship") for r in settled] == [None, "up_to_date", "held"]
    started.clear()
    again = ship_ledger.refresh_all()
    assert [r.get("ship") for r in again] == [None, "up_to_date", "held"]
    assert not any("error" in r for r in again)
    assert _asks(started, "config") == []
    assert _asks(started, "rev-list", "--stdin") == [] and _asks(started, "cat-file") == []
    assert _asks(started, "rev-parse", "--git-path") == []
    counts = {r.name: sum(w == str(r) for w, _c in started) for r in repos}
    assert all(0 < counts[n] <= CEILING[n] for n in CEILING), counts


def test_the_attention_collectors_ask_no_origin_twice(tmp_path, started):
    repos = _bound_repositories(tmp_path)
    ship_ledger._ORIGINS.clear()
    started.clear()
    assert len(aa._collect_ship_holds()) == 1 and aa._collect_ship_deliveries() == []
    assert [len(_asks(started, "config", repo=r)) for r in repos] == [1, 1, 1]
    started.clear()
    assert len(aa._collect_ship_holds()) == 1 and aa._collect_ship_deliveries() == []
    assert _asks(started, "config") == []


# ── the origin URL ──────────────────────────────────────────────────────────

URL = "https://github.com/acme/{}.git"


def _key(name) -> str:
    return ship_ledger.url_key(URL.format(name))


def _checkout(tmp_path, name="r", origin="aaaa") -> Path:
    r = (tmp_path / name).resolve()
    subprocess.run(["git", "init", "-q", "-b", "main", str(r)], check=True)
    _commit(r, "init")
    if origin:
        _g(r, "remote", "add", "origin", URL.format(origin))
    return r


def test_a_changed_origin_is_the_new_key_at_once(tmp_path, started):
    r = _checkout(tmp_path)
    assert ship_ledger.repo_key(r) == ship_ledger.repo_key(r) == _key("aaaa")
    assert ship_policy._origin_url(r) == URL.format("aaaa")
    assert len(_asks(started, "config")) == 1           # one store, both modules
    for name in ("bbbb", "cccc", "aaaa"):               # as long as the one before
        _g(r, "remote", "set-url", "origin", URL.format(name))
        assert ship_ledger.repo_key(r) == _key(name)
        assert ship_policy._origin_url(r) == URL.format(name)
    _g(r, "remote", "remove", "origin")
    assert ship_ledger.repo_key(r) == ship_ledger._local_key(r)


def test_an_origin_another_file_can_change_is_asked_each_time(tmp_path, started):
    inc = _checkout(tmp_path, "inc")
    other = tmp_path / "other.cfg"
    _g(inc, "config", "include.path", str(other))
    wt_cfg = _checkout(tmp_path, "wt_cfg")
    _g(wt_cfg, "config", "extensions.worktreeConfig", "true")
    assert ship_ledger.repo_key(wt_cfg) == _key("aaaa")  # kept: no config.worktree yet
    main = _checkout(tmp_path, "main")
    linked = tmp_path / "linked"
    _g(main, "worktree", "add", "-q", str(linked))
    none = _checkout(tmp_path, "none", origin=None)
    for r in (inc, main, linked):
        assert ship_ledger.repo_key(r) == _key("aaaa")
    assert ship_ledger.repo_key(none) == ship_ledger._local_key(none)
    # each changes with the checkout's own .git/config untouched
    other.write_text(f'[remote "origin"]\n\turl = {URL.format("bbbb")}\n')
    _g(wt_cfg, "config", "--worktree", "remote.origin.url", URL.format("bbbb"))
    (Path(os.environ["HOME"]) / ".gitconfig").write_text(
        f'[remote "origin"]\n\turl = {URL.format("bbbb")}\n')
    for r in (inc, wt_cfg, none):
        assert ship_ledger.repo_key(r) == _key("bbbb"), r.name
    _g(main, "remote", "set-url", "origin", URL.format("bbbb"))
    assert ship_ledger.repo_key(linked) == _key("bbbb")
    started.clear()
    for r in (inc, wt_cfg, none, linked):
        ship_ledger.repo_key(r)
        ship_ledger.repo_key(r)
        assert len(_asks(started, "config", repo=r)) == 2, r.name


@pytest.mark.parametrize("origin", ["aaaa", None])
def test_a_git_that_cannot_answer_is_never_no_origin(tmp_path, monkeypatch, origin):
    r = _checkout(tmp_path, origin=origin)
    want = _key("aaaa") if origin else ship_ledger._local_key(r)
    real = subprocess.run
    for failure in (subprocess.TimeoutExpired("git", 1), OSError("no process")):
        def fail(*a, **k):
            raise failure
        monkeypatch.setattr(subprocess, "run", fail)
        with pytest.raises(ship_ledger.LedgerError):
            ship_ledger.repo_key(r)
        assert ship_policy._origin_url(r) is None
        with pytest.raises(ship_policy.PolicyError):
            ship_policy._key(r)
    monkeypatch.setattr(subprocess, "run", real)
    assert ship_ledger.repo_key(r) == want              # and the failure was not kept


# ── containment ─────────────────────────────────────────────────────────────

def _check(repo, tip, cands) -> "set[str]":
    """``_contained`` twice (the second from what the first kept) equals git asked for each
    candidate on its own."""
    want = {c for c in cands if subprocess.run(
        ["git", "-C", str(repo), "merge-base", "--is-ancestor", c, tip],
        capture_output=True).returncode == 0}
    assert ship_ledger._contained(repo, cands, tip) == want
    assert ship_ledger._contained(repo, cands, tip) == want
    return want


def _silent(repo, tip, cands, started) -> bool:
    """Whether the answer is a kept one."""
    started.clear()
    ship_ledger._contained(repo, cands, tip)
    return started == []


def test_containment_follows_landings_fetches_and_rewrites(tmp_path, started):
    r = _repo(tmp_path, "r")
    init = _g(r, "rev-parse", "main")
    a, b = _land(r, "a"), _land(r, "b")
    assert _check(r, init, [init, a, b]) == {init}
    assert _check(r, b, [init, a, b]) == {init, a, b}
    assert _silent(r, b, [init, a, b], started) and _silent(r, init, [a], started)
    c = _land(r, "c")
    assert _check(r, b, [init, a, b, c]) == {init, a, b}        # one candidate more
    assert _check(r, c, [init, a, b, c]) == {init, a, b, c}
    # the branch rewritten: b and c are on no branch any more
    _g(r, "reset", "-q", "--hard", a)
    d = _land(r, "d")
    assert _check(r, d, [init, a, b, c, d]) == {init, a, d}
    # another clone pushes a commit this one does not have yet: as candidate, then as tip
    other = tmp_path / "other"
    subprocess.run(["git", "clone", "-q", f"{r}.git", str(other)], check=True, capture_output=True)
    e = _commit(other, "e")
    _g(other, "push", "-q", "origin", "main")
    assert _check(r, d, [a, e]) == {a}
    assert _check(r, e, [init, a]) == set()
    assert not _silent(r, d, [e], started) and not _silent(r, e, [a], started)
    _g(r, "fetch", "-q", "origin")
    assert _check(r, e, [init, a, e]) == {init, e}
    assert _check(r, d, [a, e]) == {a}
    _g(r, "merge", "-q", "--no-edit", "origin/main")
    assert _check(r, _g(r, "rev-parse", "main"), [a, b, d, e]) == {a, d, e}
    _g(r, "gc", "-q")                                           # packed: asked once more, then kept
    assert _check(r, d, [init, a, e]) == {init, a} and _silent(r, d, [init, a, e], started)


@pytest.mark.parametrize("packed", [False, True])
def test_a_pruned_tip_contains_nothing(tmp_path, packed):
    r = _checkout(tmp_path)
    init = _g(r, "rev-parse", "main")
    a = _commit(r, "a")
    if packed:
        _g(r, "gc", "-q")
    assert _check(r, a, [init, a]) == {init, a}
    _g(r, "reset", "-q", "--hard", init)
    _g(r, "reflog", "expire", "--expire=now", "--all")
    _g(r, "gc", "-q", "--prune=now")
    assert _check(r, a, [init, a]) == set()
    assert _check(r, init, [init, a]) == {init}


def _graft(r, a, b):
    (r / ".git" / "info").mkdir(exist_ok=True)
    (r / ".git" / "info" / "grafts").write_text(f"{b}\n")


def _replace(r, a, b):
    _g(r, "replace", "--graft", b)


def _replace_packed(r, a, b):
    _replace(r, a, b)
    _g(r, "pack-refs", "--all", "--prune")
    assert not os.path.exists(r / ".git" / "refs" / "replace" / b)


def _shallow(r, a, b):
    _g(r, "fetch", "-q", "--depth=1", "origin", "main")
    assert (r / ".git" / "shallow").is_file()


@pytest.mark.parametrize("change", [_graft, _replace, _replace_packed, _shallow])
def test_a_history_that_can_change_is_asked_each_time(tmp_path, started, change):
    r = _repo(tmp_path, "r")
    _g(r, "remote", "set-url", "origin", f"file://{r}.git")     # --depth is ignored for a path
    a, b = _commit(r, "a"), _commit(r, "b")
    _g(r, "push", "-q", "origin", "main")
    assert _check(r, b, [a]) == {a} and _silent(r, b, [a], started)
    change(r, a, b)                                             # b loses its parent
    assert _check(r, b, [a]) == set()
    assert not _silent(r, b, [a], started)
    if change is _shallow:
        _g(r, "fetch", "-q", "--unshallow", "origin", "main")
        assert _check(r, b, [a]) == {a}


@pytest.mark.parametrize("name", ["GIT_GRAFT_FILE", "GIT_SHALLOW_FILE", "GIT_REPLACE_REF_BASE",
                                  "GIT_ALTERNATE_OBJECT_DIRECTORIES"])
def test_an_environment_that_names_another_history_is_asked_each_time(tmp_path, monkeypatch,
                                                                      started, name):
    r = _checkout(tmp_path)
    a, b = _commit(r, "a"), _commit(r, "b")
    assert _check(r, b, [a]) == {a} and _silent(r, b, [a], started)
    value = tmp_path / "elsewhere"
    if name in ("GIT_GRAFT_FILE", "GIT_SHALLOW_FILE"):
        value.write_text(f"{b}\n")                               # b without its parent
    monkeypatch.setenv(name, "refs/other/" if name == "GIT_REPLACE_REF_BASE" else str(value))
    assert _check(r, b, [a]) == ({a} if not value.exists() else set())
    assert not _silent(r, b, [a], started)


def test_a_reftable_checkout_is_asked_each_time(tmp_path, started):
    r = tmp_path / "r"
    if subprocess.run(["git", "init", "-q", "-b", "main", "--ref-format=reftable", str(r)],
                      capture_output=True).returncode != 0:
        pytest.skip("this git has no reftable")
    a, b = _commit(r, "a"), _commit(r, "b")
    assert _check(r, b, [a]) == {a} and not _silent(r, b, [a], started)
    _replace(r, a, b)                                           # in no file _history could read
    assert _check(r, b, [a]) == set()


def test_an_answer_the_history_changed_under_is_not_kept(tmp_path, monkeypatch):
    r = _checkout(tmp_path)
    a, b = _commit(r, "a"), _commit(r, "b")
    real = ship_ledger._ask_contained

    def meanwhile(*args):
        _graft(r, a, b)                                         # as git is being asked
        return real(*args)
    monkeypatch.setattr(ship_ledger, "_ask_contained", meanwhile)
    assert ship_ledger._contained(r, [a], b) == set()
    monkeypatch.setattr(ship_ledger, "_ask_contained", real)
    (r / ".git" / "info" / "grafts").unlink()
    assert _check(r, b, [a]) == {a}


def test_a_checkout_that_takes_its_objects_from_another_is_asked_each_time(tmp_path, started):
    r = _checkout(tmp_path)
    init, a = _g(r, "rev-parse", "main"), _commit(r, "a")
    shared, linked = tmp_path / "shared", tmp_path / "linked"
    subprocess.run(["git", "clone", "-q", "--shared", str(r), str(shared)], check=True)
    _g(r, "worktree", "add", "-q", str(linked))
    for repo in (shared, linked):
        assert _check(repo, init, [init, a]) == {init}
        assert not _silent(repo, init, [init, a], started), repo.name


def test_a_failed_containment_question_is_not_kept(tmp_path, monkeypatch):
    r = _checkout(tmp_path)
    a = _commit(r, "a")
    real = ship_ledger._git
    monkeypatch.setattr(ship_ledger, "_git", lambda p, *x, **k: (128, "") if x[0] == "rev-list"
                        else real(p, *x, **k))
    with pytest.raises(ship_ledger.LedgerError):
        ship_ledger._contained(r, [a], a)
    monkeypatch.setattr(ship_ledger, "_git", real)
    assert _check(r, a, [a]) == {a}


def test_threads_read_the_kept_answers_while_they_are_dropped(tmp_path, monkeypatch):
    repos = [_checkout(tmp_path, f"r{i}", origin=f"o{i}") for i in range(3)]
    tips = {r: [_commit(r, n) for n in "abc"] for r in repos}
    monkeypatch.setattr(ship_ledger, "_ORIGINS_MAX", 1)
    monkeypatch.setattr(ship_ledger, "_ANSWERS_MAX", 6)
    monkeypatch.setattr(ship_ledger, "_ANSWERS", type(ship_ledger._ANSWERS)())
    monkeypatch.setattr(ship_ledger, "_ANSWERS_COUNT", [0])

    def read(n):
        i = n % 3
        r, (a, b, c) = repos[i], tips[repos[i]]
        return (ship_ledger.repo_key(r) == _key(f"o{i}")
                and ship_ledger._contained(r, [a, b, c], b) == {a, b}
                and ship_ledger._contained(r, [a, b, c], c) == {a, b, c})
    with ThreadPoolExecutor(8) as pool:
        assert all(pool.map(read, range(60)))
    kept = ship_ledger._ANSWERS
    assert ship_ledger._ANSWERS_COUNT[0] == sum(1 + len(e[1]) for e in kept.values()) <= 6
