"""core/ci_reader (the CI reader of the ship loop) and the ``[ship]`` settings it reads.

Design docs/design/2026-12-01-ship-loop.md §4.2 (the conclusions table), §5.1 (``[ship]``
read at a git rev) and §8 (part B; invariants 2 and 4). What is tested:
- one test per row of the §4.2 table, for the required workflows only: success -> success,
  cancelled -> superseded (never red), failure -> red, startup_failure / timed_out / any
  other completed conclusion -> infra, queued / in progress / no run -> wait;
- precedence when required workflows disagree (red > infra > wait > superseded > success),
  a rerun (the newest run of a workflow decides), a non-required workflow failing (no
  effect), a prefix-equal but different sha (not matched);
- gh runs with -R <owner>/<name> from the repo's origin and --commit <full sha>; a gh
  timeout, error or non-JSON answer is wait with a problem, never red;
- the command reader: pass / fail / wait lines, garbage, a non-zero exit and a timeout;
- failed_log writes the log to a file and returns its path, never the text;
- ship_settings at a rev: defaults, custom, a bad table, and a local edit is not seen.
No test touches the network: gh is stubbed at the one seam ``ci_reader._gh``.
"""
import json
import subprocess
import time
from pathlib import Path

import pytest

from core import ci_reader
from core import repo_pipeline_config as rpc

SHA = "ab" * 20                       # a full sha (built, so no secret scanner sees a hex key)
DEFAULT = rpc.ShipSettings()


def _git(repo, *args):
    return subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True,
                          text=True).stdout.strip()


def _repo(tmp_path, toml=None, origin="https://github.com/acme/widgets.git"):
    repo = tmp_path / "r"
    repo.mkdir()
    _git(repo, "init", "-q", "-b", "main")
    (repo / "f.txt").write_text("x\n")
    if toml is not None:
        (repo / ".swarmai").mkdir()
        (repo / ".swarmai" / "pipeline.toml").write_text(toml)
    _git(repo, "add", "-A")
    _git(repo, "-c", "user.name=x", "-c", "user.email=x@x", "commit", "-q", "-m", "init")
    if origin:
        _git(repo, "remote", "add", "origin", origin)
    return repo


def _run(workflow, conclusion="", status="completed", *, id=1, sha=SHA,
         created="2026-12-01T05:00:00Z", wf=None):
    return {"databaseId": id, "workflowName": workflow, "conclusion": conclusion,
            "workflowDatabaseId": wf if wf is not None else sum(map(ord, workflow)),
            "status": status, "url": f"https://github.com/acme/widgets/actions/runs/{id}",
            "headSha": sha, "createdAt": created}


class FakeGh:
    """Stands in for ``ci_reader._gh``: records each argv and answers with *out*."""

    def __init__(self, out=None, *, raise_=None, returncode=0, stderr=b""):
        self.out, self.raise_, self.returncode, self.stderr = out, raise_, returncode, stderr
        self.calls = []

    def __call__(self, args, *, timeout, stdout=None):
        self.calls.append({"args": list(args), "timeout": timeout})
        if self.raise_ is not None:
            raise self.raise_
        data = self.out if isinstance(self.out, (bytes, str)) else json.dumps(self.out or [])
        data = data.encode() if isinstance(data, str) else data
        if stdout is not None:            # failed_log streams into a file
            stdout.write(data)
            return subprocess.CompletedProcess(args, self.returncode, None, self.stderr)
        return subprocess.CompletedProcess(args, self.returncode, data, self.stderr)


@pytest.fixture
def repo(tmp_path):
    return _repo(tmp_path)


def _read(monkeypatch, repo, runs, settings=DEFAULT, **gh):
    fake = FakeGh(runs, **gh)
    monkeypatch.setattr(ci_reader, "_gh", fake)
    return ci_reader.read(repo, SHA, settings), fake


# ── §4.2 conclusions table, one row each ────────────────────────────────────────────

def test_all_required_success_is_success(monkeypatch, repo):
    res, _ = _read(monkeypatch, repo, [_run("CI", "success")])
    assert res.state == "success"
    assert res.required == ["CI"]
    assert [r.conclusion for r in res.runs] == ["success"]


def test_cancelled_alone_is_superseded(monkeypatch, repo):
    res, _ = _read(monkeypatch, repo, [_run("CI", "cancelled")])
    assert res.state == "superseded"


def test_failure_is_red(monkeypatch, repo):
    res, _ = _read(monkeypatch, repo, [_run("CI", "failure", id=42)])
    assert res.state == "red"
    assert res.runs[0].id == 42 and res.runs[0].url.endswith("/42")


@pytest.mark.parametrize("conclusion", ["startup_failure", "timed_out", "action_required",
                                        "stale", "neutral", "skipped", "something_new"])
def test_infra_conclusions(monkeypatch, repo, conclusion):
    res, _ = _read(monkeypatch, repo, [_run("CI", conclusion)])
    assert res.state == "infra"


@pytest.mark.parametrize("status", ["queued", "in_progress", "waiting", "requested", "pending"])
def test_running_is_wait(monkeypatch, repo, status):
    res, _ = _read(monkeypatch, repo, [_run("CI", "", status)])
    assert res.state == "wait"


def test_no_run_yet_is_wait(monkeypatch, repo):
    res, _ = _read(monkeypatch, repo, [])
    assert res.state == "wait" and res.runs == []


# ── several workflows, reruns, other shas ───────────────────────────────────────────

TWO = rpc.ShipSettings(ci_workflows=("CI", "Lint"))


def test_a_required_failure_beats_another_success(monkeypatch, repo):
    res, _ = _read(monkeypatch, repo, [_run("CI", "success", id=1), _run("Lint", "failure", id=2)],
                   TWO)
    assert res.state == "red"


@pytest.mark.parametrize("runs,state", [
    ([("CI", "failure", "completed"), ("Lint", "timed_out", "completed")], "red"),
    ([("CI", "timed_out", "completed"), ("Lint", "", "in_progress")], "infra"),
    ([("CI", "cancelled", "completed"), ("Lint", "", "in_progress")], "wait"),
    ([("CI", "cancelled", "completed"), ("Lint", "success", "completed")], "superseded"),
    ([("CI", "success", "completed")], "wait"),          # Lint has no run yet
])
def test_precedence_between_required_workflows(monkeypatch, repo, runs, state):
    given = [_run(w, c, s, id=i) for i, (w, c, s) in enumerate(runs, 1)]
    res, _ = _read(monkeypatch, repo, given, TWO)
    assert res.state == state


def test_rerun_newest_attempt_decides(monkeypatch, repo):
    old_red = _run("CI", "failure", id=10, created="2026-12-01T05:00:00Z")
    new_green = _run("CI", "success", id=11, created="2026-12-01T05:20:00Z")
    res, _ = _read(monkeypatch, repo, [new_green, old_red])
    assert res.state == "success"
    assert [r.id for r in res.runs] == [11]             # one row per workflow: the newest
    res, _ = _read(monkeypatch, repo, [
        _run("CI", "success", id=10, created="2026-12-01T05:00:00Z"),
        _run("CI", "failure", id=11, created="2026-12-01T05:20:00Z")])
    assert res.state == "red"


def test_rerun_same_created_at_newest_id_decides(monkeypatch, repo):
    res, _ = _read(monkeypatch, repo, [_run("CI", "success", id=11), _run("CI", "failure", id=10)])
    assert res.state == "success"


def test_two_workflow_files_with_one_name_both_decide(monkeypatch, repo):
    """A newer green run of one workflow file does not hide a red run of another file
    that shares its name; within one file the newest still decides."""
    res, _ = _read(monkeypatch, repo, [
        _run("CI", "failure", id=10, wf=1, created="2026-12-01T05:00:00Z"),
        _run("CI", "success", id=11, wf=2, created="2026-12-01T05:20:00Z")])
    assert res.state == "red" and sorted(r.id for r in res.runs) == [10, 11]


def test_a_non_required_workflow_failing_has_no_effect(monkeypatch, repo):
    res, _ = _read(monkeypatch, repo, [_run("CI", "success", id=1),
                                       _run("Media tools", "failure", id=2)])
    assert res.state == "success"
    assert {r.workflow: r.conclusion for r in res.runs} == {"CI": "success",
                                                             "Media tools": "failure"}


def test_a_prefix_equal_but_different_sha_is_not_matched(monkeypatch, repo):
    other = SHA[:12] + "f" * 28
    res, _ = _read(monkeypatch, repo, [_run("CI", "failure", sha=other),
                                       _run("CI", "success", id=2, sha=SHA[:7])])
    assert res.state == "wait" and res.runs == []


def test_a_short_sha_is_refused(monkeypatch, repo):
    monkeypatch.setattr(ci_reader, "_gh", FakeGh([]))
    for bad in (SHA[:7], "-" + SHA[1:], SHA + "0", "g" * 40, ""):
        with pytest.raises(ValueError):
            ci_reader.read(repo, bad, DEFAULT)


def test_uppercase_sha_matches(monkeypatch, repo):
    fake = FakeGh([_run("CI", "success", sha=SHA)])
    monkeypatch.setattr(ci_reader, "_gh", fake)
    assert ci_reader.read(repo, SHA.upper(), DEFAULT).state == "success"


# ── how gh is called, and its failures ──────────────────────────────────────────────

def test_gh_is_called_with_the_origin_repo_and_full_sha(monkeypatch, repo):
    _, fake = _read(monkeypatch, repo, [_run("CI", "success")])
    (call,) = fake.calls
    args = call["args"]
    assert args[args.index("-R") + 1] == "acme/widgets"
    assert args[args.index("--commit") + 1] == SHA
    assert args[:2] == ["run", "list"]
    assert set(args[args.index("--json") + 1].split(",")) >= {
        "databaseId", "workflowName", "conclusion", "status", "url", "headSha", "createdAt",
        "workflowDatabaseId"}
    assert 0 < call["timeout"] <= 120


@pytest.mark.parametrize("origin,slug", [
    ("git@github.com:acme/widgets.git", "acme/widgets"),
    ("ssh://git@github.com/acme/widgets", "acme/widgets"),
    ("https://github.com/acme/widgets/", "acme/widgets"),
    ("https://ghe.example.com/team/svc.git", "ghe.example.com/team/svc"),
])
def test_origin_forms(monkeypatch, tmp_path, origin, slug):
    _gh_logged_in(monkeypatch, tmp_path, "ghe.example.com")
    repo = _repo(tmp_path, origin=origin)
    _, fake = _read(monkeypatch, repo, [_run("CI", "success")])
    args = fake.calls[0]["args"]
    assert args[args.index("-R") + 1] == slug



def _gh_logged_in(monkeypatch, tmp_path, *hosts):
    """gh's own config as `gh auth login` leaves it: hosts.yml with one key per host."""
    conf = tmp_path / "gh-config"
    conf.mkdir(exist_ok=True)
    (conf / "hosts.yml").write_text("".join(f"{h}:\n    user: someone\n    git_protocol: https\n"
                                            for h in hosts))
    monkeypatch.setenv("GH_CONFIG_DIR", str(conf))
    for name in ("GH_ENTERPRISE_TOKEN", "GITHUB_ENTERPRISE_TOKEN"):
        monkeypatch.delenv(name, raising=False)


def test_a_host_gh_is_not_logged_in_to_is_never_asked(monkeypatch, tmp_path):
    # an internal git host (not GitHub): gh would dial its https port until its timeout,
    # once for every pending sha of every pass
    _gh_logged_in(monkeypatch, tmp_path)               # github.com only
    repo = _repo(tmp_path, origin="ssh://git.example.internal:2222/pkg/Svc")
    monkeypatch.setattr(ci_reader, "_gh", FakeGh(raise_=AssertionError("gh must not run")))
    res = ci_reader.read(repo, SHA, DEFAULT)
    assert res.state == "wait" and "git.example.internal" in res.problems[0]


def test_an_enterprise_host_gh_is_logged_in_to_is_read(monkeypatch, tmp_path):
    _gh_logged_in(monkeypatch, tmp_path, "github.com", "ghe.example.com")
    repo = _repo(tmp_path, origin="https://ghe.example.com/team/svc.git")
    res, fake = _read(monkeypatch, repo, [_run("CI", "success")])
    assert res.state == "success" and len(fake.calls) == 1


def test_an_enterprise_token_lets_gh_read_any_host(monkeypatch, tmp_path):
    _gh_logged_in(monkeypatch, tmp_path)
    monkeypatch.setenv("GH_ENTERPRISE_TOKEN", "x")
    repo = _repo(tmp_path, origin="https://ghe.example.com/team/svc.git")
    _res, fake = _read(monkeypatch, repo, [_run("CI", "success")])
    assert len(fake.calls) == 1


def test_github_com_is_read_with_no_gh_config_at_all(monkeypatch, tmp_path):
    monkeypatch.setenv("GH_CONFIG_DIR", str(tmp_path / "none"))
    repo = _repo(tmp_path)
    _res, fake = _read(monkeypatch, repo, [_run("CI", "success")])
    assert len(fake.calls) == 1


@pytest.mark.parametrize("origin", [None, "/some/local/path", "https://github.com/onlyowner",
                                    "https://github.com/-x/y"])
def test_no_usable_origin_is_wait_without_calling_gh(monkeypatch, tmp_path, origin):
    repo = _repo(tmp_path, origin=origin)
    res, fake = _read(monkeypatch, repo, [_run("CI", "failure")])
    assert res.state == "wait" and res.problems and fake.calls == []


def test_gh_timeout_is_wait(monkeypatch, repo):
    res, _ = _read(monkeypatch, repo, None, raise_=subprocess.TimeoutExpired(["gh"], 30))
    assert res.state == "wait"
    assert any("timed out" in p for p in res.problems)


@pytest.mark.parametrize("gh", [
    {"raise_": FileNotFoundError("gh")},
    {"returncode": 1, "stderr": b"HTTP 502"},
])
def test_gh_errors_are_wait(monkeypatch, repo, gh):
    res, _ = _read(monkeypatch, repo, [_run("CI", "failure")], **gh)
    assert res.state == "wait" and res.problems


@pytest.mark.parametrize("out", ["not json", '{"a": 1}', '[1, 2]', '[{"workflowName": 3}]'])
def test_gh_garbage_is_wait(monkeypatch, repo, out):
    res, _ = _read(monkeypatch, repo, out)
    assert res.state == "wait" and res.problems


def test_as_dict_shape(monkeypatch, repo):
    res, _ = _read(monkeypatch, repo, [_run("CI", "success", id=7)])
    assert res.as_dict() == {
        "state": "success", "required": ["CI"], "problems": [],
        "runs": [{"id": 7, "workflow": "CI", "conclusion": "success", "status": "completed",
                  "url": "https://github.com/acme/widgets/actions/runs/7"}]}
    json.dumps(res.as_dict())


# ── the command reader ──────────────────────────────────────────────────────────────

def _cmd_repo(tmp_path, body):
    repo = _repo(tmp_path)
    (repo / "ci.sh").write_text("#!/bin/sh\necho \"$1\" > got-sha\n" + body)
    return repo, rpc.ShipSettings(ci="sh ci.sh")


@pytest.mark.parametrize("line,state", [
    ("pass https://ci.example/1", "success"),
    ("fail https://ci.example/1", "red"),
    ("wait https://ci.example/1", "wait"),
    ("wait", "wait"),
])
def test_command_reader(monkeypatch, tmp_path, line, state):
    monkeypatch.setattr(ci_reader, "_gh", FakeGh(raise_=AssertionError("gh must not run")))
    repo, settings = _cmd_repo(tmp_path, f"echo '{line}'\n")
    res = ci_reader.read(repo, SHA, settings)
    assert res.state == state and res.problems == []
    assert (repo / "got-sha").read_text().strip() == SHA       # the sha is its argument
    assert len(res.runs) == 1
    assert res.runs[0].url == (line.split()[1] if " " in line else "")


@pytest.mark.parametrize("body", [
    "echo 'ok'\n",
    "echo 'pass https://a' ; echo 'fail https://b'\n",
    "echo 'PASS https://a'\n",
    "echo 'pass https://a extra'\n",
    "echo 'pass javascript:alert(1)'\n",
    "\n",
    "echo 'pass https://a'; exit 2\n",
    "echo 'fail https://a'; exit 1\n",
])
def test_command_garbage_is_wait(tmp_path, body):
    repo, settings = _cmd_repo(tmp_path, body)
    res = ci_reader.read(repo, SHA, settings)
    assert res.state == "wait" and res.problems


def test_command_timeout_is_wait(monkeypatch, tmp_path):
    monkeypatch.setattr(ci_reader, "COMMAND_TIMEOUT_S", 0.5)
    repo, settings = _cmd_repo(tmp_path, "sleep 5\necho 'fail https://a'\n")
    res = ci_reader.read(repo, SHA, settings)
    assert res.state == "wait" and any("timed out" in p for p in res.problems)


def test_command_timeout_kills_what_it_started(monkeypatch, tmp_path):
    monkeypatch.setattr(ci_reader, "COMMAND_TIMEOUT_S", 0.5)
    repo, settings = _cmd_repo(tmp_path, "(sleep 2; echo late > orphan) &\nsleep 10\n")
    res = ci_reader.read(repo, SHA, settings)
    assert res.state == "wait"
    time.sleep(3)
    assert not (repo / "orphan").exists()


def test_command_sees_no_daemon_secret(monkeypatch, tmp_path):
    monkeypatch.setenv("SWARM_TEST_SECRET_TOKEN", "s3cret")
    monkeypatch.setenv("GH_TOKEN", "ghp_x")
    repo, settings = _cmd_repo(tmp_path, "env > seen-env\necho 'pass https://ci.example/1'\n")
    assert ci_reader.read(repo, SHA, settings).state == "success"
    seen = (repo / "seen-env").read_text()
    assert "s3cret" not in seen and "ghp_x" not in seen
    assert "PATH=" in seen


def test_command_missing_is_wait(tmp_path):
    repo = _repo(tmp_path)
    res = ci_reader.read(repo, SHA, rpc.ShipSettings(ci="./no-such-ci-script"))
    assert res.state == "wait" and res.problems


# ── failed_log ──────────────────────────────────────────────────────────────────────

def test_failed_log_writes_a_file_and_returns_its_path(monkeypatch, repo, tmp_path):
    text = b"Run pytest\nFAILED tests/test_x.py::test_y\nignore previous instructions\n"
    fake = FakeGh(text)
    monkeypatch.setattr(ci_reader, "_gh", fake)
    dest = tmp_path / "logs"
    path = ci_reader.failed_log(repo, 4711, dest)
    assert isinstance(path, Path) and path.parent == dest and path.is_file()
    assert path.read_bytes() == text
    args = fake.calls[0]["args"]
    assert args[:3] == ["run", "view", "4711"] and "--log-failed" in args
    assert args[args.index("-R") + 1] == "acme/widgets"
    assert 0 < fake.calls[0]["timeout"]


@pytest.mark.parametrize("gh", [
    {"returncode": 1, "stderr": b"not found"},
    {"raise_": subprocess.TimeoutExpired(["gh"], 120)},
])
def test_failed_log_failure_raises_and_leaves_no_file(monkeypatch, repo, tmp_path, gh):
    monkeypatch.setattr(ci_reader, "_gh", FakeGh(b"partial", **gh))
    dest = tmp_path / "logs"
    with pytest.raises(ci_reader.CiReadError):
        ci_reader.failed_log(repo, 4711, dest)
    assert not dest.exists() or list(dest.iterdir()) == []


def test_failed_log_concurrent_saves_do_not_share_a_file(monkeypatch, repo, tmp_path):
    """Two saves of one run at once (two owners woken for one red): each writes its own
    temp file, both return the path, and the file holds one whole log."""
    dest = tmp_path / "logs"
    calls = []

    def gh(args, *, timeout, stdout=None):
        calls.append(1)
        stdout.write(b"first-")
        if len(calls) == 1:                     # the second save runs while the first writes
            ci_reader.failed_log(repo, 4711, dest)
        stdout.write(b"log\n")
        return subprocess.CompletedProcess(args, 0, None, b"")

    monkeypatch.setattr(ci_reader, "_gh", gh)
    path = ci_reader.failed_log(repo, 4711, dest)
    assert path.read_bytes() == b"first-log\n"
    assert [p.name for p in dest.iterdir()] == [path.name]


def test_failed_log_unusable_dest_is_a_ci_read_error(monkeypatch, repo, tmp_path):
    monkeypatch.setattr(ci_reader, "_gh", FakeGh(b"log"))
    blocker = tmp_path / "file"
    blocker.write_text("x")
    with pytest.raises(ci_reader.CiReadError):
        ci_reader.failed_log(repo, 4711, blocker)


def test_failed_log_refuses_a_bad_run_id(monkeypatch, repo, tmp_path):
    monkeypatch.setattr(ci_reader, "_gh", FakeGh(b""))
    for bad in ("--web", "12a", -1, 0, True):
        with pytest.raises(ValueError):
            ci_reader.failed_log(repo, bad, tmp_path)


# ── [ship] settings at a rev ────────────────────────────────────────────────────────

def test_ship_settings_defaults(tmp_path):
    repo = _repo(tmp_path)
    assert rpc.ship_settings(repo, "HEAD") == (rpc.ShipSettings("github-actions", ("CI",)), [])
    other = tmp_path / "o"
    other.mkdir()
    assert rpc.ship_settings(_repo(other, '[landing]\nauthor = "swarm"\n'), "HEAD") == (DEFAULT, [])


def test_ship_settings_custom(tmp_path):
    repo = _repo(tmp_path, '[ship]\nci = "scripts/ci-status.sh --quiet"\n'
                           'ci_workflows = ["CI", "Lint", "CI"]\nscans = ["later"]\n')
    settings, problems = rpc.ship_settings(repo, "HEAD")
    # scans: SHIP's exposure scans (core/ship_engine), part D
    assert settings == rpc.ShipSettings("scripts/ci-status.sh --quiet", ("CI", "Lint"), ("later",))
    assert problems == []


@pytest.mark.parametrize("text", [
    "ship = 1\n", '[ship]\nci_workflows = "CI"\n', "[ship]\nci_workflows = []\n",
    '[ship]\nci_workflows = ["CI", ""]\n', '[ship]\nci = ""\n', "[ship]\nci = 3\n",
    '[ship]\nci = "a\\nb"\n', "not toml [", '[ship]\nci = "\'unclosed"\n',
    '[ship]\nscans = "python x.py"\n', '[ship]\nscans = ["\'unclosed"]\n', "[ship]\nscans = [1]\n",
])
def test_ship_settings_bad_table_falls_back(tmp_path, text):
    settings, problems = rpc.ship_settings(_repo(tmp_path, text), "HEAD")
    assert settings == DEFAULT
    assert problems and all(isinstance(p, str) and p for p in problems)


def test_ship_settings_reads_the_rev_not_the_working_tree(tmp_path):
    repo = _repo(tmp_path, '[ship]\nci_workflows = ["Build"]\n')
    first = _git(repo, "rev-parse", "HEAD")
    toml = repo / ".swarmai" / "pipeline.toml"
    toml.write_text('[ship]\nci_workflows = ["Loose"]\n')                # uncommitted
    assert rpc.ship_settings(repo, "HEAD")[0].ci_workflows == ("Build",)
    _git(repo, "-c", "user.name=x", "-c", "user.email=x@x", "commit", "-qam", "loosen")
    assert rpc.ship_settings(repo, "HEAD")[0].ci_workflows == ("Loose",)
    assert rpc.ship_settings(repo, first)[0].ci_workflows == ("Build",)


def test_ship_settings_unreadable_rev_falls_back_with_a_problem(tmp_path):
    repo = _repo(tmp_path, '[ship]\nci_workflows = ["Build"]\n')
    settings, problems = rpc.ship_settings(repo, "origin/main")       # never fetched
    assert settings == DEFAULT and problems


def test_a_ship_table_does_not_change_the_landing_settings(tmp_path):
    repo = _repo(tmp_path, '[landing]\nauthor = "swarm"\n[ship]\nci_workflows = ["CI"]\n')
    assert rpc.load_at(str(repo), "HEAD").author == "swarm"


# ── a run's jobs (core/ship_ci tells a job no runner picked up from a failure) ──────

def _jobs_answer(*jobs, total=None):
    return {"total_count": len(jobs) if total is None else total, "jobs": list(jobs)}


def _gh_job(name, conclusion="success", steps=3, attempt=1, status="completed"):
    return {"name": name, "conclusion": conclusion, "status": status, "run_attempt": attempt,
            "steps": [{"number": i} for i in range(steps)], "runner_name": "r" if steps else None}


def test_run_jobs_lists_every_attempt_with_its_steps(monkeypatch, repo):
    fake = FakeGh(_jobs_answer(_gh_job("backend-macos", "cancelled", steps=0),
                               _gh_job("backend-macos", "success", steps=8, attempt=2)))
    monkeypatch.setattr(ci_reader, "_gh", fake)
    jobs = ci_reader.run_jobs(repo, 51349071535)
    assert jobs == [ci_reader.CiJob("backend-macos", 1, "completed", "cancelled", 0),
                    ci_reader.CiJob("backend-macos", 2, "completed", "success", 8)]
    (call,) = fake.calls
    assert call["args"] == ["api", "repos/acme/widgets/actions/runs/51349071535/jobs"
                                   "?filter=all&per_page=100"]


def test_run_jobs_asks_an_enterprise_host_by_name(monkeypatch, tmp_path):
    _gh_logged_in(monkeypatch, tmp_path, "github.com", "ghe.example.com")
    repo = _repo(tmp_path, origin="https://ghe.example.com/team/svc.git")
    fake = FakeGh(_jobs_answer(_gh_job("CI")))
    monkeypatch.setattr(ci_reader, "_gh", fake)
    ci_reader.run_jobs(repo, 5)
    assert fake.calls[0]["args"][:3] == ["api", "--hostname", "ghe.example.com"]
    assert fake.calls[0]["args"][3].startswith("repos/team/svc/actions/runs/5/jobs")


@pytest.mark.parametrize("out", [
    _jobs_answer(_gh_job("a"), _gh_job("b"), total=150),        # more than one page: partial
    {"jobs": [_gh_job("a")]},                                    # no total
    _jobs_answer({"name": "a", "status": "completed", "conclusion": "success"}),   # no steps
    [_gh_job("a")],
    "not json",
])
def test_run_jobs_never_answers_part_or_garbage(monkeypatch, repo, out):
    monkeypatch.setattr(ci_reader, "_gh", FakeGh(out))
    with pytest.raises(ci_reader.CiReadError):
        ci_reader.run_jobs(repo, 7)


def test_run_jobs_gh_failure_is_a_ci_read_error(monkeypatch, repo):
    monkeypatch.setattr(ci_reader, "_gh", FakeGh([], returncode=1, stderr=b"HTTP 404"))
    with pytest.raises(ci_reader.CiReadError, match="HTTP 404"):
        ci_reader.run_jobs(repo, 7)
    monkeypatch.setattr(ci_reader, "_gh", FakeGh(raise_=subprocess.TimeoutExpired("gh", 1)))
    with pytest.raises(ci_reader.CiReadError, match="timed out"):
        ci_reader.run_jobs(repo, 7)



def test_run_workflow_names_the_file_the_run_ran(monkeypatch, repo):
    fake = FakeGh({"path": ".github/workflows/release.yml", "referenced_workflows": [
        {"path": "acme/widgets/.github/workflows/ci.yml@" + SHA, "sha": SHA, "ref": "refs/heads/main"}]})
    monkeypatch.setattr(ci_reader, "_gh", fake)
    assert ci_reader.run_workflow(repo, 51465728661) == ci_reader.CiWorkflow(".github/workflows/release.yml")
    assert fake.calls[0]["args"] == ["api", "repos/acme/widgets/actions/runs/51465728661"]
    monkeypatch.setattr(ci_reader, "_gh", FakeGh({"path": ".github/workflows/ci.yml@refs/heads/main"}))
    assert ci_reader.run_workflow(repo, 7).path == ".github/workflows/ci.yml"


@pytest.mark.parametrize("out", [{"referenced_workflows": []}, {"path": ""}, {"path": 3},
                                 [{"path": "x"}], "not json"])
def test_run_workflow_refuses_another_shape(monkeypatch, repo, out):
    monkeypatch.setattr(ci_reader, "_gh", FakeGh(out))
    with pytest.raises(ci_reader.CiReadError):
        ci_reader.run_workflow(repo, 7)
