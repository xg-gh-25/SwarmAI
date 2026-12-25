"""The weekly S4 scan reads what the team merged, not only what this machine pulled.

Each test works on real git repositories: a bare one as the remote, a teammate's clone that
pushes to it, and the person's checkout the job reads. Only the extraction is replaced; it
records the subject of every commit it is handed.
"""
from __future__ import annotations

import os
import shutil
import socket
import subprocess
import threading
import time
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from core import upstream_start
from jobs.handlers import ddd_refresh


@pytest.fixture(autouse=True)
def _own_git_config(monkeypatch):
    for key, value in {"GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}.items():
        monkeypatch.setenv(key, value)
        monkeypatch.setitem(ddd_refresh._GIT_ENV, key, value)
    monkeypatch.delenv("GIT_SSH_COMMAND", raising=False)


def _git(where, *args, date=None):
    env = {**os.environ, "GIT_EDITOR": "true",
           **{f"GIT_{who}_{what}": value for who in ("AUTHOR", "COMMITTER")
              for what, value in (("NAME", "o"), ("EMAIL", "o@example.com"))}}
    if date:
        env.update(GIT_AUTHOR_DATE=date, GIT_COMMITTER_DATE=date)
    return subprocess.run(["git", *args], cwd=where, check=True, capture_output=True, env=env,
                          text=True).stdout.strip()


def _commit(where, name, date=None):
    (where / f"{name}.txt").write_text(name, encoding="utf-8")
    _git(where, "add", "-A")
    _git(where, "commit", "-q", "-m", name, date=date)
    return _git(where, "rev-parse", "HEAD")


def _days_ago(days):
    return (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()


def _team(root, name="app"):
    """A remote with one commit ("base"), a teammate's clone and the person's checkout."""
    root.mkdir(parents=True, exist_ok=True)
    remote, mate, mine = root / f"{name}.git", root / f"{name}-mate", root / name
    _git(root, "init", "-q", "--bare", "-b", "main", str(remote))
    _git(root, "clone", "-q", str(remote), str(mate))
    _git(mate, "checkout", "-q", "-B", "main")
    _commit(mate, "base")
    _git(mate, "push", "-q", "-u", "origin", "main")
    _git(root, "clone", "-q", str(remote), str(mine))
    return SimpleNamespace(remote=remote, mate=mate, mine=mine)


def _push(team, name, date=None):
    sha = _commit(team.mate, name, date)
    _git(team.mate, "push", "-q", "origin", "main")
    return sha


@pytest.fixture
def job(tmp_path, monkeypatch):
    """The job over the repositories in ``bound`` ({project: [checkout]}); ``run()`` returns
    its result, with the subjects read (sorted) as ``read``."""
    bound, read = {}, []
    monkeypatch.setattr(ddd_refresh, "PROJECTS_DIR", tmp_path / "Projects")
    monkeypatch.setattr(ddd_refresh, "SWARMWS", tmp_path)
    monkeypatch.setattr(ddd_refresh, "governed_repo_roots", lambda p: bound[p.name])
    monkeypatch.setattr(ddd_refresh, "_state_path", lambda: tmp_path / "state" / "s4_scanned.json")

    def extract(rows, *, project_hint, **_):
        read.extend(row["record"].split("\n\n")[1].split("\n")[0].strip() for row in rows)
        return []
    monkeypatch.setattr(ddd_refresh, "extract_commits", extract)

    def run():
        for project in bound:
            (tmp_path / "Projects" / project).mkdir(parents=True, exist_ok=True)
        read.clear()
        return {**ddd_refresh.run_ddd_refresh(), "read": sorted(read)}
    return SimpleNamespace(bound=bound, run=run, root=tmp_path / "code")


@pytest.fixture
def team(job):
    """One team whose repository was scanned once: "base" is read."""
    team = _team(job.root)
    job.bound["P"] = [team.mine]
    first = job.run()
    assert (first["status"], first["read"]) == ("success", ["base"])
    return team


# ── both histories, each commit once ─────────────────────────────────────────────────

def test_what_a_teammate_merged_is_read_without_moving_the_checkout(job, team):
    (team.mine / "draft.txt").write_text("not committed")
    (team.mine / "base.txt").write_text("edited")
    def checkout():
        return (_git(team.mine, "rev-parse", "HEAD"), _git(team.mine, "symbolic-ref", "HEAD"),
                _git(team.mine, "status", "--porcelain"), _git(team.mine, "for-each-ref", "refs/heads"),
                {p.name: p.read_text() for p in team.mine.glob("*.txt")})
    before = checkout()
    tip = _push(team, "merged")

    result = job.run()
    assert (result["status"], result["read"]) == ("success", ["merged"])
    assert checkout() == before
    assert _git(team.mine, "rev-parse", "origin/main") == tip
    assert job.run()["read"] == []

    _git(team.mine, "checkout", "-q", "base.txt")
    _git(team.mine, "pull", "-q", "--ff-only")
    assert job.run()["read"] == []


def test_a_local_commit_is_read_once_also_after_its_push(job, team):
    _commit(team.mine, "local")
    assert job.run()["read"] == ["local"]
    _git(team.mine, "push", "-q", "origin", "main")
    assert job.run()["read"] == []


def test_a_diverged_branch_is_read_on_both_sides_and_a_rebase_reads_only_the_new_ids(job, team):
    _commit(team.mine, "local")
    _push(team, "merged")
    assert job.run()["read"] == ["local", "merged"]
    assert job.run()["read"] == []
    _push(team, "later")
    _git(team.mine, "pull", "-q", "--rebase")          # "local" has a new id now
    assert job.run()["read"] == ["later", "local"]
    _git(team.mine, "push", "-q", "origin", "main")
    assert job.run()["read"] == []


def test_a_merge_of_the_upstream_reads_only_the_merge(job, team):
    _commit(team.mine, "local")
    _push(team, "merged")
    job.run()
    _git(team.mine, "merge", "-q", "--no-edit", "-m", "join", "origin/main")
    assert job.run()["read"] == ["join"]


def test_a_rewritten_upstream_reads_only_its_new_commits(job, team):
    _push(team, "kept")
    _push(team, "reworded")
    job.run()
    # an old date: only the ids tell that it was never read
    _git(team.mate, "commit", "-q", "--amend", "-m", "rewritten", date="2020-01-01T00:00:00+00:00")
    _git(team.mate, "push", "-q", "--force", "origin", "main")
    assert job.run()["read"] == ["rewritten"]
    _git(team.mine, "reset", "-q", "--hard", "origin/main")
    assert job.run()["read"] == []


def test_a_branch_left_for_another_stays_read(job, team):
    _push(team, "on main")
    job.run()
    _git(team.mine, "checkout", "-q", "-b", "topic")   # from "base", with no upstream
    _commit(team.mine, "on topic")
    assert job.run()["read"] == ["on topic"]
    _git(team.mine, "checkout", "-q", "main")
    assert job.run()["read"] == []


def test_the_tips_kept_are_bounded_and_a_branch_left_long_ago_stays_read(job, team, monkeypatch):
    monkeypatch.setattr(ddd_refresh, "KEPT_TIPS", 2)
    _git(team.mine, "checkout", "-q", "-b", "topic")
    _commit(team.mine, "on topic")
    job.run()
    _git(team.mine, "checkout", "-q", "main")
    for number in range(4):
        _push(team, f"merged {number}")
        assert job.run()["read"] == [f"merged {number}"]
    assert len(ddd_refresh._scanned()[str(team.mine)]["read"]) == 3
    _git(team.mine, "checkout", "-q", "topic")
    assert job.run()["read"] == []


# ── state written before upstreams were read ─────────────────────────────────────────

def test_an_old_state_reads_what_its_scans_missed_once(job, team):
    """The checkout was behind; what it missed is older than the last scan."""
    _push(team, "missed 1", date="2020-01-01T00:00:00+00:00")
    _push(team, "missed 2", date="2021-01-01T00:00:00+00:00")
    old = {str(team.mine): {"head": _git(team.mine, "rev-parse", "HEAD"), "at": _days_ago(0)}}
    ddd_refresh._write_state(ddd_refresh._state_path(), old)
    assert job.run()["read"] == ["missed 1", "missed 2"]
    assert job.run()["read"] == []


# ── nothing to fetch ─────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("shape", ["no remote", "no upstream", "detached"])
def test_a_checkout_that_follows_nothing_is_read_from_its_head(job, team, monkeypatch, shape):
    if shape == "no remote":
        _git(team.mine, "remote", "remove", "origin")
    elif shape == "no upstream":
        _git(team.mine, "checkout", "-q", "-b", "topic")
    else:
        _git(team.mine, "checkout", "-q", "--detach")
    _push(team, "merged")
    _commit(team.mine, "local")
    result = job.run()
    assert (result["status"], result["read"]) == ("success", ["local"])
    assert "summary" not in result                     # nothing to say about it
    assert job.run()["read"] == []


def test_a_branch_deleted_at_the_remote_is_no_failure_and_is_named(job, team):
    _git(team.mine, "checkout", "-q", "-b", "topic")
    _git(team.mine, "push", "-q", "-u", "origin", "topic")
    _git(team.remote, "branch", "-D", "topic")
    _commit(team.mine, "local")
    result = job.run()
    assert (result["status"], result["read"]) == ("success", ["local"])
    assert f"{team.mine} (origin has no branch topic any more)" in result["summary"]


def test_a_branch_that_follows_an_address_is_read_alone_and_the_address_stays_out(job, team, caplog, monkeypatch):
    _git(team.mine, "config", "branch.main.remote", "https://hunter2secret@127.0.0.1:1/x.git")
    _commit(team.mine, "local")
    result = job.run()
    assert (result["status"], result["read"]) == ("success", ["local"])
    assert "hunter2secret" not in repr(result) + caplog.text
    asked = []
    real = ddd_refresh._git
    monkeypatch.setattr(ddd_refresh, "_git", lambda repo, *args: asked.append(args) or real(repo, *args))
    job.run()
    assert asked and "hunter2secret" not in repr(asked)     # a timeout quotes the command


def test_a_mirror_refspec_moves_no_local_branch(job, team):
    _git(team.mine, "checkout", "-q", "-b", "topic", "--track", "origin/main")
    _git(team.mine, "config", "remote.origin.fetch", "+refs/heads/*:refs/heads/*")
    _git(team.mine, "config", "--add", "remote.origin.fetch", "+refs/heads/*:refs/remotes/origin/*")
    before = _git(team.mine, "for-each-ref", "refs/heads")
    _push(team, "merged")
    assert job.run()["read"] == ["merged"]
    assert _git(team.mine, "for-each-ref", "refs/heads") == before


def test_a_clone_of_an_empty_repository_reads_what_was_pushed_since(job):
    root = job.root
    root.mkdir()
    _git(root, "init", "-q", "--bare", "-b", "main", "app.git")
    for clone in ("mate", "mine"):
        _git(root, "-c", "init.defaultBranch=main", "clone", "-q", "app.git", clone)
    job.bound["P"] = [root / "mine"]
    assert job.run()["read"] == []
    _commit(root / "mate", "first")
    _git(root / "mate", "push", "-q", "origin", "main")
    result = job.run()
    assert (result["status"], result["read"]) == ("success", ["first"])
    assert job.run()["read"] == []


# ── the first scan ───────────────────────────────────────────────────────────────────

def test_a_first_scan_starts_at_the_same_day_for_both_histories(job):
    team = _team(job.root)
    _push(team, "long ago", date=_days_ago(30))
    _push(team, "this week", date=_days_ago(2))
    job.bound["P"] = [team.mine]
    assert job.run()["read"] == ["base", "this week"]
    assert job.run()["read"] == []
    _push(team, "written long ago, merged now", date=_days_ago(30))
    assert job.run()["read"] == ["written long ago, merged now"]


def test_a_first_scan_that_cannot_fetch_keeps_its_start_for_the_upstream(job):
    team = _team(job.root)
    _push(team, "long ago", date=_days_ago(30))
    _push(team, "this week", date=_days_ago(2))
    job.bound["P"] = [team.mine]
    away = team.remote.rename(team.remote.with_suffix(".away"))
    for expected in (["base"], []):                    # two runs that reach nothing
        result = job.run()
        assert (result["status"], result["read"]) == ("failed", expected)
    away.rename(team.remote)
    result = job.run()
    assert (result["status"], result["read"]) == ("success", ["this week"])
    _push(team, "written long ago, merged now", date=_days_ago(30))
    assert job.run()["read"] == ["written long ago, merged now"]


def test_what_was_pulled_is_read_though_no_scan_could_fetch_yet(job):
    """The start of the first scan bounds the upstream's past, not what reached the checkout."""
    team = _team(job.root)
    job.bound["P"] = [team.mine]
    here = str(team.remote)
    _git(team.mine, "remote", "set-url", "origin", str(job.root / "unreachable"))
    assert job.run()["read"] == ["base"]
    _push(team, "written long ago, merged now", date=_days_ago(30))
    _git(team.mine, "pull", "-q", "--ff-only", here, "main")
    assert job.run()["read"] == ["written long ago, merged now"]


def test_the_upstream_s_past_stays_out_until_it_was_fetched_once(job):
    """A first scan on a local branch, or a week on one after a failed fetch, fetches nothing."""
    team = _team(job.root)
    _push(team, "long ago", date=_days_ago(300))
    _push(team, "this week", date=_days_ago(2))
    job.bound["P"] = [team.mine]
    _git(team.mine, "checkout", "-q", "-b", "topic")
    for expected in (["base"], []):
        assert job.run()["read"] == expected
    _git(team.mine, "checkout", "-q", "main")
    assert job.run()["read"] == ["this week"]


@pytest.mark.parametrize("branch", ["main", "topic"])
def test_a_new_clone_in_the_same_place_reads_on_from_the_upstream(job, team, branch):
    """Its unpushed commit is gone; the upstream it stood on still tells what was read."""
    _git(team.mine, "checkout", "-q", "-B", branch)    # "topic" has no upstream
    _commit(team.mine, "never pushed")
    job.run()
    _push(team, "merged", date=_days_ago(3))
    shutil.rmtree(team.mine)
    _git(job.root, "clone", "-q", str(team.remote), str(team.mine))
    assert job.run()["read"] == ["merged"]


def test_a_commit_is_held_no_longer_than_one_extraction_reads(job, team):
    from core.ingestion.sources.s4_code import COMMIT_CHARS
    (team.mate / "bundle.out").write_text("line of a build\n" * COMMIT_CHARS)
    _push(team, "merged")
    for where in ("upstream", "checkout"):
        _git(team.mine, *(["fetch", "-q"] if where == "upstream" else ["pull", "-q"]))
        rows, _tips = ddd_refresh._new_commits(team.mine, None)
        assert len(rows) == 2 and all(len(row["record"]) <= COMMIT_CHARS for row in rows)


# ── a fetch that fails ───────────────────────────────────────────────────────────────

def test_a_failed_fetch_reads_what_is_here_and_the_rest_at_the_next_run(job, team):
    other = _team(job.root, "other")
    job.bound["Q"] = [other.mine]
    job.run()
    _commit(team.mine, "local")
    _push(team, "missed", date=_days_ago(3))
    _push(other, "of the other")
    away = team.remote.rename(team.remote.with_suffix(".away"))

    result = job.run()
    assert (result["status"], result["read"]) == ("failed", ["local", "of the other"])
    assert result["failures"] == []
    (row,) = result["unsynced"]
    assert row["repository"] == str(team.mine)
    assert row["reason"].startswith("origin/main: ") and "does not appear to be a git repository" in row["reason"]
    assert result["summary"].startswith("1 of 2 repositories could not be synced: app. ")
    assert "read at the next run that can reach them" in result["summary"]
    assert row["reason"] in result["summary"]

    away.rename(team.remote)
    result = job.run()
    assert (result["status"], result["read"]) == ("success", ["missed"])
    assert "unsynced" not in result
    assert job.run()["read"] == []


def test_a_failed_and_an_unsynced_repository_are_both_named_at_the_start(job, team, monkeypatch):
    other = _team(job.root, "other")
    job.bound["Q"] = [other.mine]
    team.remote.rename(team.remote.with_suffix(".away"))
    real = ddd_refresh.extract_commits

    def extract(rows, *, project_hint, **kw):
        if project_hint == "Q":
            raise ValueError("bad record")
        return real(rows, project_hint=project_hint, **kw)
    monkeypatch.setattr(ddd_refresh, "extract_commits", extract)
    summary = job.run()["summary"]
    assert summary.startswith("1 of 2 repositories failed: other. "
                              "1 of 2 repositories could not be synced: app. ")
    assert "bad record" in summary


def test_an_account_error_still_names_what_could_not_be_synced(job, team, monkeypatch):
    from botocore.exceptions import ClientError
    team.remote.rename(team.remote.with_suffix(".away"))

    def extract(rows, **_):
        raise ClientError({"Error": {"Code": "ExpiredTokenException", "Message": "expired"}}, "Converse")
    monkeypatch.setattr(ddd_refresh, "extract_commits", extract)
    with pytest.raises(RuntimeError, match="^1 of 1 repositories could not be synced: app. "
                                           "Then the job stopped: .*ExpiredTokenException"):
        job.run()


def test_a_repository_whose_sync_raises_does_not_stop_the_others(job, team, monkeypatch):
    other = _team(job.root, "other")
    job.bound["Q"] = [other.mine]
    job.run()
    _push(other, "of the other")
    real = ddd_refresh.upstream_start.upstream
    calls = []

    def upstream(repo, branch):
        if repo == team.mine and not calls:            # the sync's own question, not the read's
            calls.append(1)
            raise subprocess.TimeoutExpired("git", 30)
        return real(repo, branch)
    monkeypatch.setattr(upstream_start, "upstream", upstream)
    result = job.run()
    assert result["read"] == ["of the other"]
    assert [row["repository"] for row in result["unsynced"]] == [str(team.mine)]


def test_projects_that_share_a_repository_read_up_to_the_same_commit(job, team, monkeypatch):
    job.bound["Q"] = [team.mine]
    _commit(team.mine, "before")
    real, fetches = ddd_refresh.extract_commits, []

    def extract(rows, *, project_hint, **kw):
        if project_hint == "P" and rows:
            monkeypatch.setattr(ddd_refresh, "extract_commits", real)
            _commit(team.mine, "during")
        return real(rows, project_hint=project_hint, **kw)
    monkeypatch.setattr(ddd_refresh, "extract_commits", extract)
    fetch = upstream_start.fetch_error
    monkeypatch.setattr(upstream_start, "fetch_error", lambda *a, **k: fetches.append(1) or fetch(*a, **k))
    assert job.run()["read"] == ["before", "before"]
    assert fetches == [1]
    assert job.run()["read"] == ["during", "during"]


# ── bounded, and nobody is asked ─────────────────────────────────────────────────────

@pytest.fixture
def silent_host():
    """A host that takes connections and never answers; ``.port``."""
    server = socket.create_server(("127.0.0.1", 0))
    kept = []
    closing = threading.Event()

    def accept():
        while not closing.is_set():
            kept.append(server.accept()[0])
    thread = threading.Thread(target=accept, daemon=True)
    thread.start()
    yield SimpleNamespace(port=server.getsockname()[1])
    # One more connection ends the wait in accept: shutting a listening socket down fails on macOS.
    closing.set()
    kept.append(socket.create_connection(server.getsockname()))
    thread.join(5)
    server.close()
    for connection in kept:
        connection.close()


def test_a_host_that_does_not_answer_costs_the_full_wait_once(job, silent_host, monkeypatch):
    monkeypatch.setattr(ddd_refresh, "FETCH_S", 4.0)
    monkeypatch.setattr(ddd_refresh, "ANSWER_S", 0.5)
    for name in ("one", "two", "three"):
        repo = _team(job.root, name)
        job.bound[name] = [repo.mine]
        _git(repo.mine, "remote", "set-url", "origin", f"http://127.0.0.1:{silent_host.port}/{name}.git")
    waited = []
    for ask in ("fetch_error", "answer_error"):
        real = getattr(upstream_start, ask)
        monkeypatch.setattr(upstream_start, ask, lambda repo, up, limit, env, real=real:
                            waited.append(limit) or real(repo, up, limit, env))
    result = job.run()
    assert waited == [4.0, 0.5, 0.5]
    assert {row["repository"] for row in result["unsynced"]} == {str(r) for (r,) in job.bound.values()}
    assert all("no answer within" in row["reason"] for row in result["unsynced"])
    assert result["read"] == ["base"] * 3


def _fake_ssh(path, body):
    """An ssh that runs the asked git command here: a host with real git behind it."""
    path.write_text(f'#!/bin/sh\nfor last; do :; done\n{body}\neval "$last"\n')
    path.chmod(0o755)
    return str(path)


def test_a_host_that_refused_one_repository_still_serves_the_others(job, tmp_path, monkeypatch):
    monkeypatch.setattr(ddd_refresh.random, "sample", lambda repos, _n: repos)     # the refused one first
    ssh = _fake_ssh(tmp_path / "ssh", 'case "$last" in */locked.git*) echo "Permission denied (publickey)." >&2; exit 255;; esac')
    teams = [_team(job.root, name) for name in ("locked", "served")]
    for number, team in enumerate(teams):
        job.bound[f"P{number}"] = [team.mine]
        _git(team.mine, "remote", "set-url", "origin", f"git@code.example.com:{team.remote}")
        _git(team.mine, "config", "core.sshCommand", ssh)
        _push(team, f"merged {number}")
    result = job.run()
    assert result["read"] == ["base", "base", "merged 1"]
    (row,) = result["unsynced"]
    assert row == {"repository": str(teams[0].mine), "reason": "origin/main: Permission denied (publickey)."}


def test_all_fetches_together_are_bounded_and_what_was_not_tried_is_named(job, team, monkeypatch):
    monkeypatch.setattr(ddd_refresh, "SYNC_S", 0.0)
    _push(team, "merged")
    result = job.run()
    assert result["status"] == "failed" and "not tried" in result["unsynced"][0]["reason"]


def test_the_end_of_a_fetch_ends_what_it_started(job, team, tmp_path, monkeypatch):
    monkeypatch.setattr(ddd_refresh, "FETCH_S", 1.0)
    monkeypatch.setattr(ddd_refresh, "ANSWER_S", 0.5)
    pid = tmp_path / "pid"
    _git(team.mine, "remote", "set-url", "origin", "git@code.example.com:x.git")
    _git(team.mine, "config", "core.sshCommand", _fake_ssh(tmp_path / "ssh", f"sleep 60 & echo $! > '{pid}'; wait"))
    assert "no answer within 1 s" in job.run()["unsynced"][0]["reason"]
    child = int(pid.read_text())
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        try:
            os.kill(child, 0)
        except ProcessLookupError:
            return
        if os.path.exists(f"/proc/{child}/stat") and open(f"/proc/{child}/stat").read().split()[2] == "Z":
            return
        time.sleep(0.05)
    pytest.fail("the fetch's child still runs")


@pytest.fixture
def sign_in_host():
    """An HTTP host that refuses every request with 401; ``.port``."""
    from http.server import BaseHTTPRequestHandler, HTTPServer

    class Refuse(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(401)
            self.send_header("WWW-Authenticate", 'Basic realm="code"')
            self.send_header("Content-Length", "0")
            self.end_headers()

        def log_message(self, *_):
            pass
    server = HTTPServer(("127.0.0.1", 0), Refuse)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield SimpleNamespace(port=server.server_port)
    server.shutdown()
    server.server_close()
    thread.join(5)


def test_a_refused_sign_in_opens_no_password_dialog(job, team, sign_in_host, tmp_path):
    asked = tmp_path / "asked"
    dialog = tmp_path / "dialog"
    dialog.write_text(f"#!/bin/sh\necho \"$1\" >> '{asked}'\necho secret\n")
    dialog.chmod(0o755)
    _git(team.mine, "config", "core.askPass", str(dialog))
    _git(team.mine, "remote", "set-url", "origin", f"http://127.0.0.1:{sign_in_host.port}/app.git")
    assert "could not read Username" in job.run()["unsynced"][0]["reason"]
    assert not asked.exists()


@pytest.mark.parametrize("userinfo", ["bob:hunter2secret", "hunter2secret", "bob:p@hunter2secret"])
def test_no_credential_of_a_remote_reaches_the_result(job, team, sign_in_host, caplog, userinfo):
    url = f"http://{userinfo}@127.0.0.1:{sign_in_host.port}/app.git?access_token=hunter2secret"
    _git(team.mine, "remote", "set-url", "origin", url)
    result = job.run()
    assert len(result["unsynced"]) == 1
    assert "hunter2secret" not in repr(result) + caplog.text


@pytest.mark.parametrize("userinfo", ["hunter2secret", "bob:hunter2secret", "bob:p@hunter2secret"])
@pytest.mark.parametrize("said", ["Authentication failed for '{}'", "unable to access '{}': 403"])
def test_what_git_says_of_a_remote_loses_its_credentials_and_keeps_its_host(said, userinfo):
    clean = upstream_start.without_credentials(said.format(f"https://{userinfo}@code.example.com/x.git/"))
    assert clean == said.format("https://code.example.com/x.git/")


def test_a_token_in_the_query_of_a_remote_is_masked():
    clean = upstream_start.without_credentials(
        "repository 'https://code.example.com/x.git?private_token=hunter2secret' not found")
    assert "hunter2secret" not in clean and "code.example.com" in clean
