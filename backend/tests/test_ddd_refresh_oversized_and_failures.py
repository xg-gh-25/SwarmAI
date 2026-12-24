"""The weekly S4 scan survives a commit larger than one extraction and a repository that
fails.

A commit's record is bounded without a cut: whole file diffs, smallest first, the rest
named with their size. One repository's failure leaves the others read, itself unmarked
and the job failed, naming it; an error every repository would meet stops the job. The
records come from real git repositories; the model and the evidence store are replaced.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
from types import SimpleNamespace

import pytest

from core.ingestion.sources import extract_llm, s4_code
from jobs.handlers import ddd_refresh

BOUND = s4_code.COMMIT_CHARS


def _git(repo, *args, stdin=None):
    env = {**os.environ, "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1",
           "GIT_AUTHOR_NAME": "o", "GIT_AUTHOR_EMAIL": "o@example.com",
           "GIT_COMMITTER_NAME": "o", "GIT_COMMITTER_EMAIL": "o@example.com"}
    return subprocess.run(["git", *args], cwd=repo, check=True, capture_output=True, env=env,
                          input=stdin).stdout.decode("utf-8", "replace")


def _repo(path):
    path.mkdir(parents=True)
    _git(path, "init", "-q", "-b", "main")
    return path


def _commit(repo, files, message="a change"):
    for name, body in files.items():
        (repo / name).parent.mkdir(parents=True, exist_ok=True)
        (repo / name).write_bytes(body if isinstance(body, bytes) else body.encode("utf-8"))
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-F", "-", stdin=message.encode("utf-8"))
    return _git(repo, "rev-parse", "HEAD").strip()


def _record(repo):
    """The record of the newest commit, as the job reads it."""
    return ddd_refresh._recent_commits(repo)[0]["record"]


def _diffs(record):
    """The per-file diffs of a ``git show`` record."""
    return re.split(r"(?m)^(?=diff --(?:git|cc) )", record)[1:]


# ── one commit's record is bounded, and nothing in it is cut ─────────────────────────

def test_a_huge_file_is_named_and_the_small_diffs_are_whole(tmp_path):
    repo = _repo(tmp_path / "r")
    _commit(repo, {"a.src": "one\ntwo\n", "dist/bundle.out": "line of a build\n" * 40_000,
                   "z.src": "three\n"}, "Ship the thing\n\nBecause the old one broke.")
    record = _record(repo)
    small_a, huge, small_z = _diffs(record)
    assert len(huge) > BOUND

    bounded = s4_code._bounded(record)

    assert len(bounded) <= BOUND
    header = record[:record.index("diff --git ")]
    assert "Because the old one broke." in header
    assert bounded.startswith(header + small_a + small_z)       # whole, in the commit's order
    assert f"- dist/bundle.out: {len(huge):,} characters\n" in bounded
    assert "1 of this commit's 3 file diffs" in bounded
    assert "line of a build" not in bounded                     # named, never cut


def test_a_record_within_the_bound_is_unchanged(tmp_path):
    repo = _repo(tmp_path / "r")
    _commit(repo, {"a.src": "one\n", "b.src": "two\n"})
    record = _record(repo)
    assert s4_code._bounded(record) == record
    exact = record + "x" * (BOUND - len(record))
    assert s4_code._bounded(exact) == exact
    row = {"sha": "s", "repository": "/r", "record": record}
    assert s4_code._bounded_row(row) is row


def test_the_smallest_diffs_are_kept_and_every_other_file_is_named(tmp_path):
    repo = _repo(tmp_path / "r")
    sizes = {f"f{n}.src": n * (BOUND * 7 // 100) for n in range(1, 9)}      # 2.5 times the bound in all
    _commit(repo, {name: "y" * size + "\n" for name, size in sizes.items()})
    record = _record(repo)
    bounded = s4_code._bounded(record)
    assert len(bounded) <= BOUND
    whole = [name for name, diff in zip(sizes, _diffs(record)) if diff in bounded]
    assert whole == ["f1.src", "f2.src", "f3.src", "f4.src"]
    named = re.findall(r"^- (\S+): ([\d,]+) characters$", bounded, re.MULTILINE)
    assert named == [(name, f"{len(diff):,}") for name, diff in zip(sizes, _diffs(record))
                     if name not in whole]


def test_a_message_longer_than_the_bound_is_named_and_the_diffs_stay(tmp_path):
    repo = _repo(tmp_path / "r")
    _commit(repo, {"a.src": "one\n", "b.src": "two\n"}, "Subject\n\n" + "a word " * 30_000)
    record = _record(repo)
    bounded = s4_code._bounded(record)
    header, message = record[:record.index("diff --git ")].split("\n\n", 1)
    assert len(bounded) <= BOUND
    assert bounded == (f"{header}\n\n[the commit message is left out: {len(message):,} "
                       f"characters]\n\n" + "".join(_diffs(record)))


@pytest.mark.parametrize("merge", [False, True], ids=["empty commit", "clean merge"])
def test_a_long_message_on_a_commit_with_no_diff_is_named(tmp_path, merge):
    repo = _repo(tmp_path / "r")
    _commit(repo, {"a.src": "one\n"})
    message = ("Subject\n\n" + "a word " * 30_000).encode()
    if merge:
        _git(repo, "checkout", "-q", "-b", "side")
        _commit(repo, {"b.src": "two\n"})
        _git(repo, "checkout", "-q", "main")
        (tmp_path / "message").write_bytes(message)
        _git(repo, "merge", "-q", "--no-ff", "-F", str(tmp_path / "message"), "side")
    else:
        _git(repo, "commit", "-q", "--allow-empty", "-F", "-", stdin=message)
    record = ddd_refresh._git_output(repo, "show", "--format=fuller", "HEAD")
    assert len(record) > BOUND and not _diffs(record)
    header, message = record.split("\n\n", 1)
    assert s4_code._bounded(record) == (f"{header}\n\n[the commit message is left out: "
                                        f"{len(message):,} characters]\n\n")


def test_files_are_counted_together_when_not_even_their_folders_fit():
    diffs = "".join(f"diff --git a/package-with-a-long-name-{n}/f.x b/package-with-a-long-name-{n}/f.x\n"
                    f"@@ -0,0 +1 @@\n+{'v' * 100}\n" for n in range(5_000))
    bounded = s4_code._bounded("commit abc\n\n    Vendor it\n\n" + diffs)
    shown = len(_diffs(bounded))
    assert len(bounded) <= BOUND and shown > 100
    assert re.findall(r"^- (.+): ([\d,]+) files, ", bounded, re.MULTILINE) == [
        ("in all folders", f"{5_000 - shown:,}")]


def test_too_many_files_to_name_each_are_named_by_folder():
    diffs = "".join(f"diff --git a/vendor/lib{n % 7}/deep/file{n}.x b/vendor/lib{n % 7}/deep/file{n}.x\n"
                    f"--- /dev/null\n+++ b/x\n@@ -0,0 +1 @@\n+{'v' * 200}\n" for n in range(9_000))
    own = "diff --git a/own.src b/own.src\n@@ -1 +1 @@\n-a\n+b\n"
    head = "commit abc\nAuthor: o\n\n    Vendor it\n\n"
    bounded = s4_code._bounded(head + diffs + own)
    assert len(bounded) <= BOUND
    assert bounded.startswith(head) and own in bounded          # a small source diff survives
    shown = len(_diffs(bounded))
    counted = [int(n.replace(",", "")) for n in re.findall(r"^- .+: ([\d,]+) files, ", bounded, re.MULTILINE)]
    assert shown > 10 and shown + sum(counted) == 9_001        # each file is shown or counted


@pytest.mark.parametrize("line, path", [
    ("diff --git a/x y/z b.c b/x y/z b.c", "x y/z b.c"),
    ('diff --git "a/\\344\\270\\255.md" "b/\\344\\270\\255.md"', '"\\344\\270\\255.md"'),
    ("diff --git src/a.c src/a.c", "src/a.c"),                  # diff.noprefix
    ("diff --cc src/merged.c", "src/merged.c"),
    ("diff --git a/old.c b/lib/new.c\nsimilarity index 90%\nrename from old.c\nrename to lib/new.c",
     "lib/new.c"),
])
def test_a_left_out_file_is_named_by_its_path(line, path):
    assert s4_code._path_of(line + "\n@@ -1 +1 @@\n+rename to nowhere\n") == path


def test_the_bounded_record_is_what_is_registered_and_what_is_read(tmp_path, monkeypatch):
    repo = _repo(tmp_path / "r")
    sha = _commit(repo, {"a.src": "one\n", "big.out": "b\n" * 200_000})
    registered, sent = [], []
    monkeypatch.setattr(s4_code.api_v2, "register_root",
                        lambda kind, locator, content, trust: registered.append(content) or "root")
    monkeypatch.setattr(s4_code.commit_origin, "record", lambda *a, **k: 0)
    monkeypatch.setattr(s4_code.common, "extract_and_enqueue",
                        lambda source, ref, text, *a, **k: sent.append(json.loads(text)) or [])
    s4_code.extract_commits(ddd_refresh._recent_commits(repo), run_landed_commits=set(),
                            covered_commits={})
    assert [row["sha"] for row in sent[0]] == [sha]
    assert registered == [sent[0][0]["record"]]
    assert len(registered[0]) <= BOUND and "- big.out: " in registered[0]


@pytest.mark.parametrize("character", ["\x01", '"', "\n", "中", "😀"])
def test_the_largest_batch_fits_the_model_window_whatever_its_text(character):
    """A token is at least one byte, so the prompt's bytes and the reply's tokens bound
    the call: JSON wrapping included, it stays inside the extractor's window."""
    from model_registry import context_window_for
    batch = [{"sha": "0" * 40, "repository": "/r", "record": character * BOUND}]
    prompt = extract_llm.build_prompt("S4", json.dumps(batch, ensure_ascii=False, default=str),
                                      ("commit:" + "0" * 40,), ("cognition",))
    schema = json.dumps(extract_llm.unit_schema(("cognition",)))
    most = len(prompt.encode()) + len(schema.encode()) + extract_llm.BedrockExtractor.max_tokens
    assert most < context_window_for("claude-sonnet-4-6")


# ── reading a commit: a failure is a failure, a byte that is not UTF-8 is not ────────

def test_a_file_that_is_not_utf8_does_not_fail_its_repository(tmp_path):
    repo = _repo(tmp_path / "r")
    _commit(repo, {"latin.txt": "caf\xe9 cr\xe8me\n".encode("latin-1")})
    assert "+caf\ufffd cr\ufffdme" in _record(repo)


def test_a_subject_that_is_not_utf8_does_not_fail_its_repository(tmp_path, monkeypatch):
    """Git copies the subject's bytes into the reflog, which the coverage check reads."""
    repo = _repo(tmp_path / "r")
    (repo / "a.src").write_text("one\n")
    _git(repo, "add", "-A")
    _git(repo, "-c", "i18n.commitEncoding=UTF-8", "commit", "-q", "-F", "-", stdin=b"caf\xe9 subject\n")
    sent = []
    monkeypatch.setattr(s4_code.api_v2, "register_root", lambda *a: "root")
    monkeypatch.setattr(s4_code.commit_origin, "record", lambda *a, **k: 0)
    monkeypatch.setattr(s4_code.common, "extract_and_enqueue", lambda *a, **k: sent.append(a[1]) or [])
    s4_code.extract_commits(ddd_refresh._recent_commits(repo), run_landed_commits=set())
    assert sent == [_git(repo, "rev-parse", "HEAD").strip()]


def test_a_carriage_return_inside_a_file_starts_no_new_diff(tmp_path):
    repo = _repo(tmp_path / "r")
    _commit(repo, {"log.txt": b"start\rdiff --git a/fake b/fake\rend\n" + b"x\n" * BOUND,
                   "dos.txt": b"one\r\n"})
    record = _record(repo)
    assert "+one\n" in record                                   # a line ending reads as before
    bounded = s4_code._bounded(record)
    assert "- log.txt: " in bounded and "fake" not in bounded


def test_a_head_git_cannot_read_fails_its_repository_and_an_empty_one_does_not(tmp_path):
    repo = _repo(tmp_path / "r")
    assert ddd_refresh._new_commits(repo, None) == ([], None)   # no commit yet
    _commit(repo, {"a.src": "one\n"})
    (repo / ".git" / "refs" / "heads" / "main").write_text("garbage\n")
    with pytest.raises(RuntimeError, match="cannot read HEAD"):
        ddd_refresh._new_commits(repo, None)


def test_a_commit_git_cannot_show_fails_its_repository(tmp_path, monkeypatch):
    repo = _repo(tmp_path / "r")
    _commit(repo, {"a.src": "one\n"})
    real = ddd_refresh._git

    def broken(where, *args):
        if args[0] == "show":
            return SimpleNamespace(returncode=128, stdout="", stderr="fatal: bad object")
        return real(where, *args)
    monkeypatch.setattr(ddd_refresh, "_git", broken)
    with pytest.raises(RuntimeError, match="git show failed .*bad object"):
        ddd_refresh._recent_commits(repo)


def test_colour_in_the_git_config_does_not_hide_the_file_diffs(tmp_path):
    repo = _repo(tmp_path / "r")
    _git(repo, "config", "color.ui", "always")
    _commit(repo, {"a.src": "one\n"})
    assert len(_diffs(_record(repo))) == 1


# ── one repository's failure ─────────────────────────────────────────────────────────

@pytest.fixture
def job(tmp_path, monkeypatch):
    """Three projects, each binding one repository with one commit; ``fail`` maps a
    repository's name to the error its extraction raises."""
    repos = {name: _repo(tmp_path / "code" / name) for name in ("first", "second", "third")}
    bound = {}
    for project, (name, repo) in zip(("A", "B", "C"), repos.items()):
        (tmp_path / "Projects" / project).mkdir(parents=True)
        _commit(repo, {f"{name}.src": name})
        bound[project] = [repo]
    fail, read = {}, []

    def extract(rows, *, project_hint, project_snapshot, **_):
        name = os.path.basename(project_snapshot["repo"])
        read.append((project_hint, name, len(rows)))
        if (project_hint, name) in fail or name in fail:
            raise fail.get((project_hint, name)) or fail[name]
        return ["unit"]
    monkeypatch.setattr(ddd_refresh, "PROJECTS_DIR", tmp_path / "Projects")
    monkeypatch.setattr(ddd_refresh, "SWARMWS", tmp_path)
    monkeypatch.setattr(ddd_refresh, "governed_repo_roots", lambda p: bound[p.name])
    monkeypatch.setattr(ddd_refresh, "_state_path", lambda: tmp_path / "state" / "s4.json")
    monkeypatch.setattr(ddd_refresh, "extract_commits", extract)
    return SimpleNamespace(repos=repos, bound=bound, fail=fail, read=read)


def _marked():
    return {os.path.basename(path) for path in ddd_refresh._scanned()}


def test_a_failing_repository_leaves_the_others_read_and_itself_unmarked(job):
    job.fail["second"] = ValueError("prompt is too long")
    result = ddd_refresh.run_ddd_refresh()
    assert [name for _p, name, _n in job.read] == ["first", "second", "third"]
    assert _marked() == {"first", "third"}
    assert result["status"] == "failed" and result["units_queued"] == 2
    assert result["failures"] == [{"project": "B", "repository": str(job.repos["second"]),
                                   "reason": "ValueError: prompt is too long"}]
    assert result["summary"].startswith("1 of 3 repositories failed: second. ")
    assert "prompt is too long" in result["summary"]

    job.fail.clear()
    job.read.clear()
    assert ddd_refresh.run_ddd_refresh()["status"] == "success"
    assert job.read == [("A", "first", 0), ("B", "second", 1), ("C", "third", 0)]   # read next time


def test_a_first_scan_that_fails_is_read_again_from_the_same_start(job, monkeypatch):
    """The retry a week later still reads the commits the failed scan covered."""
    from datetime import datetime, timedelta, timezone
    repo = job.repos["second"]
    made = (datetime.now(timezone.utc) - timedelta(days=10)).isoformat()
    monkeypatch.setenv("GIT_COMMITTER_DATE", made)
    _git(repo, "commit", "-q", "--amend", "--no-edit")
    monkeypatch.delenv("GIT_COMMITTER_DATE")
    started = (datetime.now(timezone.utc) - timedelta(days=7 + 8)).isoformat()  # tried a week ago
    ddd_refresh._write_state(ddd_refresh._state_path().with_name("s4_first_scan.json"),
                             {str(repo): {"at": started}})
    ddd_refresh.run_ddd_refresh()
    assert ("B", "second", 1) in job.read


def test_a_failed_first_scan_keeps_its_start_until_it_is_read(job):
    path = ddd_refresh._state_path().with_name("s4_first_scan.json")
    job.fail["second"] = ValueError("no")
    ddd_refresh.run_ddd_refresh()
    start = ddd_refresh._read_state(path)[str(job.repos["second"])]
    ddd_refresh.run_ddd_refresh()
    assert ddd_refresh._read_state(path) == {str(job.repos["second"]): start}
    job.fail.clear()
    ddd_refresh.run_ddd_refresh()
    ddd_refresh.run_ddd_refresh()
    assert ddd_refresh._read_state(path) == {}


@pytest.mark.parametrize("failing", ["A", "B"])
def test_a_repository_two_projects_bind_is_marked_only_when_both_read_it(job, failing):
    shared = job.repos["first"]
    job.bound.update(A=[shared], B=[shared], C=[])
    job.fail[(failing, "first")] = ValueError("no")
    assert ddd_refresh.run_ddd_refresh()["status"] == "failed"
    assert _marked() == set()
    job.fail.clear()
    ddd_refresh.run_ddd_refresh()
    assert _marked() == {"first"}


def _client_error(code, message):
    from botocore.exceptions import ClientError
    return ClientError({"Error": {"Code": code, "Message": message}}, "Converse")


@pytest.mark.parametrize("error", [
    _client_error("ExpiredTokenException", "The security token included in the request is expired"),
    _client_error("ValidationException", "Access to Anthropic models is not allowed from "
                                         "unsupported countries, regions, or territories."),
    _client_error("AccessDeniedException", "You don't have access to the model with the "
                                           "specified model ID."),
    _client_error("ResourceNotFoundException", "Model use case details have not been submitted "
                                               "for this account."),
    _client_error("ValidationException", "The provided model identifier is invalid."),
    _client_error("ValidationException", "Invocation of model ID m with on-demand throughput isn\u2019t supported."),
], ids=["credentials", "region", "model", "use case", "model id", "no profile"])
def test_an_account_error_stops_the_job(job, error):
    job.fail.update(first=error, second=error, third=error)
    with pytest.raises(type(error)):
        ddd_refresh.run_ddd_refresh()
    assert [name for _p, name, _n in job.read] == ["first"]     # not once per repository
    assert _marked() == set()


def test_an_account_error_after_a_failure_still_names_the_failed_repository(job):
    job.fail.update(first=ValueError("bad record"),
                    second=_client_error("ExpiredTokenException", "expired"))
    with pytest.raises(RuntimeError, match="(?s)^1 of 3 repositories failed: first. .*stopped: .*ExpiredTokenException.*bad record"):
        ddd_refresh.run_ddd_refresh()
    assert [name for _p, name, _n in job.read] == ["first", "second"]


def test_a_throttled_repository_does_not_stop_the_others(job):
    job.fail["first"] = _client_error("ThrottlingException", "Too many requests")
    assert ddd_refresh.run_ddd_refresh()["status"] == "failed"
    assert _marked() == {"second", "third"}


def test_a_mark_that_cannot_be_written_is_a_failure_that_is_named(job, monkeypatch):
    def full(repo, *_):
        raise OSError("no space left")
    monkeypatch.setattr(ddd_refresh, "_mark_scanned", full)
    job.fail["first"] = ValueError("bad record")
    result = ddd_refresh.run_ddd_refresh()
    assert result["status"] == "failed"
    assert result["summary"].startswith("3 of 3 repositories failed: first, second, third. ")


def test_a_history_that_cannot_be_written_keeps_the_names(job, monkeypatch):
    from jobs import executor
    from jobs.models import Job, SchedulerState

    def full(*_a, **_k):
        raise OSError("no space left")
    monkeypatch.setattr(executor, "_write_job_result", full)
    monkeypatch.setattr(executor, "_write_failure_streak_alert", lambda *a, **k: None)
    job.fail["second"] = ValueError("prompt is too long")
    result = executor.execute_job(
        Job(id="ddd-refresh", name="DDD", type="ddd_refresh", schedule="30 5 * * 1"), SchedulerState())
    assert result.status == "failed" and "failed: second" in result.summary


def test_the_job_result_is_failed_names_the_repository_and_alerts(job, tmp_path, monkeypatch):
    from jobs import executor
    from jobs.models import Job, SchedulerState
    monkeypatch.setattr(executor, "JOB_RESULTS_DIR", tmp_path / "JobResults")
    monkeypatch.setattr(executor, "JOB_RESULTS_JSONL", tmp_path / "JobResults" / "r.jsonl")
    job.fail["second"] = ValueError("prompt is too long")
    state = SchedulerState()
    result = executor.execute_job(
        Job(id="ddd-refresh", name="DDD", type="ddd_refresh", schedule="30 5 * * 1"), state)
    assert result.status == "failed" and "second" in result.summary
    assert state.jobs["ddd-refresh"].consecutive_failures == 1
    assert "second" in state.jobs["ddd-refresh"].last_error
    rows = [json.loads(line) for line in (tmp_path / "JobResults" / "r.jsonl").read_text().splitlines()]
    alert = [r for r in rows if "ALERT" in r["job_name"]]
    history = [r for r in rows if "ALERT" not in r["job_name"]]
    assert len(alert) == 1 and "failed: second" in alert[0]["summary"]
    assert len(history) == 1 and history[0]["status"] == "failed" and "second" in history[0]["summary"]
    assert str(job.repos["second"]) in open(result.output_path, encoding="utf-8").read()
