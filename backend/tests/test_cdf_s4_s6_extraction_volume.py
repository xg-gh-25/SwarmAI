"""S4 extracts only what no session or run covers, and S4 / S6 read the one shared
knowledge standard (core/knowledge_standard) that S3 and S7 extract to.

Coverage is read from real git repositories built in tmp_path (trailers, the reflog, a
landing stamp); the model and every api_v2 side effect are replaced.
"""
from __future__ import annotations

import os
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from core import knowledge_standard as ks
from core.ingestion import api_v2
from core.ingestion.sources import commit_coverage, extract_llm, s4_code, s6_external

SWARM = "Co-Authored-By: Swarm <swarm@swarmai.dev>"
DISPATCH = "so_0123456789ab"


def _git(repo: Path, *args: str, env: dict | None = None) -> str:
    base = {**os.environ, "GIT_AUTHOR_NAME": "Owner", "GIT_AUTHOR_EMAIL": "o@example.com",
            "GIT_COMMITTER_NAME": "Owner", "GIT_COMMITTER_EMAIL": "o@example.com",
            "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}
    return subprocess.run(["git", *args], cwd=repo, check=True, capture_output=True, text=True,
                          env={**base, **(env or {})}).stdout.strip()


def _repo(path: Path) -> Path:
    path.mkdir(parents=True)
    _git(path, "init", "-q", "-b", "main")
    _git(path, "config", "core.logAllRefUpdates", "true")
    return _commit(path, "base.txt", "base", "base")


def _commit(repo: Path, name: str, body: str, subject: str, trailer: str | None = None) -> Path:
    (repo / name).write_text(body, encoding="utf-8")
    _git(repo, "add", name)
    message = subject + (f"\n\n{trailer}" if trailer else "")
    _git(repo, "commit", "-q", "-m", message)
    return repo


def _head(repo: Path) -> str:
    return _git(repo, "rev-parse", "HEAD")


@pytest.fixture
def quiet(monkeypatch):
    """Every api_v2 side effect replaced; returns (extraction calls, attempts)."""
    calls, attempts = [], []
    monkeypatch.setattr(api_v2, "register_root", lambda *a, **k: "root:commit")
    monkeypatch.setattr(api_v2, "record_extraction_attempt",
                        lambda attempt, **k: attempts.append((attempt, k)) or "a")
    monkeypatch.setattr(s4_code.common, "extract_and_enqueue",
                        lambda *a, **k: calls.append((a, k)) or [])
    monkeypatch.setattr(commit_coverage, "_project_agent_dispatches", lambda: {})
    return calls, attempts


def _rows(repo: Path, *shas: str) -> list[dict]:
    return [{"sha": sha, "repository": str(repo), "record": f"patch {sha}"} for sha in shas]


# ── R1: a commit a session or run covers makes no extraction call ────────────────────

def test_a_commit_made_in_a_session_here_makes_no_extraction_call(tmp_path, quiet):
    calls, attempts = quiet
    repo = _repo(tmp_path / "r")
    session = _head(_commit(repo, "a.py", "a", "a session's change", SWARM))
    person = _head(_commit(repo, "b.py", "b", "the person's own change"))

    s4_code.extract_commits(_rows(repo, session), run_landed_commits=set(), project_hint="P")
    assert calls == []                              # covered: no extraction call at all
    assert attempts[0][1]["status"] == "no_unit"
    assert attempts[0][0].evidence_range["skipped"] == {session: "session"}

    s4_code.extract_commits(_rows(repo, session, person), run_landed_commits=set())
    assert len(calls) == 1
    assert calls[0][0][1] == person                 # only the uncovered commit is read


def test_an_amended_and_a_rebased_session_commit_stay_covered(tmp_path, quiet):
    repo = _repo(tmp_path / "r")
    _commit(repo, "a.py", "a", "first", SWARM)
    (repo / "a.py").write_text("a2", encoding="utf-8")
    _git(repo, "commit", "-q", "-a", "--amend", "-m", f"first, amended\n\n{SWARM}")
    amended = _head(repo)
    _git(repo, "checkout", "-q", "-b", "side", "HEAD~1")
    _commit(repo, "c.txt", "c", "side work")
    _git(repo, "checkout", "-q", "main")
    _git(repo, "rebase", "-q", "side")
    rebased = _head(repo)
    assert rebased != amended
    got = commit_coverage.covered(repo, [amended, rebased])
    assert got == {amended: "session", rebased: "session"}


def test_a_session_commit_with_two_co_authors_is_covered(tmp_path, quiet):
    """Several values of one trailer are joined with \x1e: records are split on NUL, so
    the commit is not cut in half (str.splitlines breaks on \x1e)."""
    repo = _repo(tmp_path / "r")
    sha = _head(_commit(repo, "a.py", "a", "a paired change",
                        f"Co-Authored-By: Someone <someone@example.com>\n{SWARM}"))
    assert commit_coverage.covered(repo, [sha]) == {sha: "session"}


def test_a_session_commit_rebased_through_a_conflict_stays_covered(tmp_path, quiet):
    repo = _repo(tmp_path / "r")
    _commit(repo, "a.py", "mine", "a session's change", SWARM)
    _git(repo, "checkout", "-q", "-b", "side", "HEAD~1")
    _commit(repo, "a.py", "theirs", "a conflicting change")
    _git(repo, "checkout", "-q", "main")
    done = subprocess.run(["git", "rebase", "-q", "side"], cwd=repo, capture_output=True,
                          env={**os.environ, "GIT_CONFIG_GLOBAL": os.devnull,
                               "GIT_CONFIG_NOSYSTEM": "1", "GIT_COMMITTER_NAME": "Owner",
                               "GIT_COMMITTER_EMAIL": "o@example.com"})
    assert done.returncode != 0                        # the pick stopped on the conflict
    (repo / "a.py").write_text("resolved", encoding="utf-8")
    _git(repo, "add", "a.py")
    _git(repo, "rebase", "--continue", env={"GIT_EDITOR": "true"})
    rebased = _head(repo)
    # the rewritten commit's only reflog entry names the continue, not a pick
    assert "rebase (continue)" in _git(repo, "log", "-g", "--format=%gs", "HEAD")
    assert commit_coverage.covered(repo, [rebased]) == {rebased: "session"}


def _land(repo: Path, branch: str, stamp: bool) -> str:
    """A session worktree's commit landed onto main and its worktree removed (the
    branch and its reflog are gone), with or without the landing stamp."""
    wt = repo.parent / f"wt-{branch.replace('/', '-')}"
    _git(repo, "worktree", "add", "-q", "-b", branch, str(wt))
    tip = _head(_commit(wt, "w.py", "w", "worktree change", SWARM))
    onto = _head(repo)
    env = ({"GIT_REFLOG_ACTION": f"swarm-land {branch} session=0123456789ab "
                                 f"turn=none onto={onto}"} if stamp else None)
    _git(repo, "merge", "--ff-only", "-q", tip, env=env)
    _git(repo, "worktree", "remove", str(wt))
    _git(repo, "branch", "-D", branch)
    return tip


def test_a_commit_a_session_landed_is_covered(tmp_path, quiet):
    stamped = _repo(tmp_path / "stamped")
    tip = _land(stamped, "session/0123456789ab-fix", stamp=True)
    assert commit_coverage.covered(stamped, [tip]) == {tip: "session"}
    # the same landing without the stamp: nothing on this machine says a session made it
    plain = _repo(tmp_path / "plain")
    other = _land(plain, "session/0123456789ab-fix", stamp=False)
    assert commit_coverage.covered(plain, [other]) == {}


def test_a_landing_that_pulled_first_covers_only_the_sessions_own_commit(tmp_path, quiet):
    """A session worktree that pulled before landing brings a collaborator's commit
    (with the same trailer) into the stamp's range; what the remote-tracking ref had
    fetched by the landing is not the session's."""
    upstream = _repo(tmp_path / "upstream")
    clone = tmp_path / "clone"
    _git(tmp_path, "clone", "-q", str(upstream), str(clone))
    _git(clone, "config", "core.logAllRefUpdates", "true")
    branch = "session/0123456789ab-pull"
    wt = tmp_path / "wt"
    _git(clone, "worktree", "add", "-q", "-b", branch, str(wt))
    own = _commit(wt, "s.py", "s", "the session's change", SWARM)
    theirs = _head(_commit(upstream, "t.py", "t", "a collaborator's change", SWARM))
    _git(wt, "pull", "-q", "--rebase", "origin", "main")
    tip = _head(wt)
    onto = _head(clone)
    _git(clone, "merge", "--ff-only", "-q", tip, env={
        "GIT_REFLOG_ACTION": f"swarm-land {branch} session=0123456789ab turn=none onto={onto}"})
    _git(clone, "worktree", "remove", str(wt))
    _git(clone, "branch", "-D", branch)
    assert own and theirs != tip
    assert commit_coverage.covered(clone, [theirs, tip]) == {tip: "session"}


def test_a_hive_landing_is_covered_only_when_its_lessons_return(tmp_path, monkeypatch):
    from core import swarm_out
    calls = []                               # the real dispatch-log reader, a fake log
    monkeypatch.setattr(api_v2, "register_root", lambda *a, **k: "root:commit")
    monkeypatch.setattr(api_v2, "record_extraction_attempt", lambda *a, **k: "a")
    monkeypatch.setattr(s4_code.common, "extract_and_enqueue",
                        lambda *a, **k: calls.append((a, k)) or [])
    repo = _repo(tmp_path / "r")
    # a Hive landing is built by commit-tree: no `commit` reflog entry vouches for it
    tree = _git(repo, "rev-parse", "HEAD^{tree}")
    sha = _git(repo, "commit-tree", tree, "-p", "HEAD", "-m",
               f"hive: a Hive run\n\n{SWARM}\nHive-Dispatch: {DISPATCH}")
    _git(repo, "merge", "--ff-only", "-q", sha)
    log = [{"dispatch_id": DISPATCH, "project_agent": {"brain": "SwarmAI"}}]
    monkeypatch.setattr(swarm_out, "_read_log", lambda: log)
    assert commit_coverage.covered(repo, [sha]) == {sha: "hive"}
    s4_code.extract_commits(_rows(repo, sha), run_landed_commits=set(), project_hint="SwarmAI")
    assert calls == []
    # its lessons went to another Brain: S4 still reads the landing for this one
    assert commit_coverage.covered(repo, [sha], "OtherBrain") == {}
    s4_code.extract_commits(_rows(repo, sha), run_landed_commits=set(), project_hint="OtherBrain")
    assert len(calls) == 1
    calls.clear()
    # no Project Agent: its lessons stay on the Hive, so S4 still reads the landing
    monkeypatch.setattr(swarm_out, "_read_log", lambda: [{"dispatch_id": DISPATCH}])
    assert commit_coverage.covered(repo, [sha]) == {}
    # a dispatch this machine never made, and an unreadable log
    monkeypatch.setattr(swarm_out, "_read_log", lambda: [])
    assert commit_coverage.covered(repo, [sha]) == {}

    def broken():
        raise OSError("unreadable")
    monkeypatch.setattr(swarm_out, "_read_log", broken)
    assert commit_coverage.covered(repo, [sha]) == {}


def test_pulled_cherry_picked_and_untrailered_commits_are_still_extracted(tmp_path, quiet):
    calls, _attempts = quiet
    upstream = _repo(tmp_path / "upstream")
    clone = tmp_path / "clone"
    _git(tmp_path, "clone", "-q", str(upstream), str(clone))
    # a collaborator's SwarmAI session commit, pulled: the trailer alone does not cover it
    pulled = _head(_commit(upstream, "p.py", "p", "a collaborator's change", SWARM))
    _git(clone, "pull", "-q", "--ff-only")
    # a cherry-pick copies another commit's text
    _git(upstream, "checkout", "-q", "-b", "topic")
    picked_from = _head(_commit(upstream, "q.py", "q", "their topic change", SWARM))
    _git(clone, "fetch", "-q", "origin", "topic")
    _git(clone, "cherry-pick", picked_from)
    picked = _head(clone)
    plain = _head(_commit(clone, "o.py", "o", "the person's own change"))
    shas = [pulled, picked, plain]
    assert commit_coverage.covered(clone, shas) == {}
    s4_code.extract_commits(_rows(clone, *shas), run_landed_commits=set())
    assert [call[0][1] for call in calls] == [",".join(shas)]


def test_an_unreadable_repository_covers_nothing(tmp_path, quiet):
    calls, _attempts = quiet
    not_git = tmp_path / "not-git"
    not_git.mkdir()
    sha = "a" * 40
    assert commit_coverage.covered(not_git, [sha]) == {}
    assert commit_coverage.covered(tmp_path / "missing", [sha]) == {}
    repo = _repo(tmp_path / "r")
    unknown = "b" * 40                             # git refuses the batch: nothing covered
    session = _head(_commit(repo, "a.py", "a", "a session's change", SWARM))
    assert commit_coverage.covered(repo, [session, unknown]) == {}
    s4_code.extract_commits(_rows(not_git, sha), run_landed_commits=set())
    assert len(calls) == 1


# ── R2: one shared standard in every extract_llm door ────────────────────────────────

class PromptLLM:
    def __init__(self):
        self.prompts: list[str] = []

    def extract(self, prompt):
        self.prompts.append(prompt)
        return SimpleNamespace(value=[], raw="[]")


def test_s4_and_s6_prompts_carry_the_one_shared_standard(monkeypatch):
    monkeypatch.setattr(api_v2, "register_root", lambda *a, **k: "root:commit")
    monkeypatch.setattr(api_v2, "record_extraction_attempt", lambda *a, **k: "a")
    s4, s6 = PromptLLM(), PromptLLM()
    s4_code.extract_commits([{"sha": "manual", "repository": "demo", "record": "patch"}],
                            run_landed_commits=set(), covered_commits={}, llm=s4)
    s6_external.extract_external("doc-1", "an external document", evidence_anchor="doc:1",
                                 llm=s6)
    standard = ks.block()
    # one rendering of the constants S7 and a new Brain's entry contract read
    assert extract_llm.knowledge_standard is ks
    assert all(sentence in standard for sentence in ks.sentences())
    assert standard in s4.prompts[0] and standard in s6.prompts[0]
    # S4 alone is told the repository's own files are not restated
    note = extract_llm.SOURCE_NOTES["S4"]
    assert note in s4.prompts[0] and note not in s6.prompts[0]
    for words in ("design document item by item", "recording nothing is a valid answer"):
        assert words in note, words


def test_the_run_report_reads_the_same_standard(tmp_path, monkeypatch):
    from tests.pipeline_v1_rig import Rig
    rig = Rig(tmp_path, monkeypatch, profile="direct")
    (rig.ws / ".context").mkdir(parents=True, exist_ok=True)
    rig.create(requirement="Tighten what S4 extracts")
    out = rig.v1("events")
    assert out["knowledge_standard"] == ks.sentences()
    card = (Path(__file__).resolve().parents[1] / "skills" / "s_autonomous-pipeline"
            / "stages" / "deliver.md").read_text(encoding="utf-8")
    assert "`knowledge_standard` of `pipeline-v1 events`" in card
    assert len(card) <= 5_000


def test_every_uncovered_commit_reaches_the_extractor_whole(tmp_path, quiet):
    """R2.4: volume falls because extraction asks for less, never because something
    cuts: every commit no door covers is read in full, up to the most one commit may
    hold (a larger one: test_ddd_refresh_oversized_and_failures)."""
    calls, _attempts = quiet
    repo = _repo(tmp_path / "r")
    shas = [_head(_commit(repo, f"f{n}.py", str(n), f"the person's change {n}"))
            for n in range(3)]
    rows = [{"sha": sha, "repository": str(repo), "record": f"{sha} " + "x" * (s4_code.COMMIT_CHARS - 100)}
            for sha in shas]
    s4_code.extract_commits(rows, run_landed_commits=set())
    sent = "".join(call[0][2] for call in calls)
    assert all(row["record"] in sent for row in rows)


# ── a Brain that turned attribution off (core/repo_attribution) ───────────────────────

def _quiet_brain(tmp_path, monkeypatch, repo: Path) -> None:
    """A workspace whose Brain binds *repo* with ``attribution: none``."""
    import yaml
    ws = tmp_path / "ws"
    (ws / "Projects" / "Quiet").mkdir(parents=True)
    (ws / "Projects" / "Quiet" / "bindings.yaml").write_text(yaml.safe_dump({
        "attribution": "none",
        "bindings": [{"repo": repo.name, "kind": "external", "clone": "https://example.com/r.git",
                      "worktree": str(repo),
                      "delivery_contract": {"remote_kind": "github-pr", "branch": "main",
                                            "review_path": "github-pr", "auto_send": "manual-push"}}]}))
    monkeypatch.setattr("core.project_registry.get_swarmws", lambda: ws)


def test_attribution_off_covers_a_commit_made_here_without_the_trailer(tmp_path, quiet, monkeypatch):
    quiet_repo = _repo(tmp_path / "quiet")
    made = _head(_commit(quiet_repo, "a.py", "a", "a session's change, no trailer"))
    other = _repo(tmp_path / "other")
    elsewhere = _head(_commit(other, "a.py", "a", "a change, no trailer"))
    _quiet_brain(tmp_path, monkeypatch, quiet_repo)
    assert commit_coverage.covered(quiet_repo, [made]) == {made: "session"}
    # another repository keeps the existing rule: no trailer, not covered
    assert commit_coverage.covered(other, [elsewhere]) == {}
    # a commit only pulled in (no commit entry here) is still not covered
    upstream = _repo(tmp_path / "upstream")
    theirs = _head(_commit(upstream, "t.py", "t", "a collaborator's change"))
    _git(quiet_repo, "fetch", "-q", str(upstream), "main")
    _git(quiet_repo, "merge", "-q", "--no-edit", "--allow-unrelated-histories", "FETCH_HEAD")
    assert commit_coverage.covered(quiet_repo, [theirs]) == {}


def test_hive_coverage_from_the_landing_stamp(tmp_path, monkeypatch):
    from core import swarm_out
    repo = _repo(tmp_path / "r")
    # a Hive landing in such a repository: commit-tree, no Hive-Dispatch trailer, and
    # the return-land's reflog stamp naming the dispatch
    tree = _git(repo, "rev-parse", "HEAD^{tree}")
    onto = _head(repo)
    sha = _git(repo, "commit-tree", tree, "-p", "HEAD", "-m", "fix the signer")
    _git(repo, "merge", "--ff-only", "-q", sha, env={
        "GIT_REFLOG_ACTION": f"swarm-land hive/{DISPATCH} session=none turn=none onto={onto}"})
    monkeypatch.setattr(swarm_out, "_read_log",
                        lambda: [{"dispatch_id": DISPATCH, "project_agent": {"brain": "Quiet"}}])
    # attribution back on (no Brain says none): the landing made without the trailer
    # is still covered from its stamp
    assert commit_coverage.covered(repo, [sha], "Quiet") == {sha: "hive"}
    _quiet_brain(tmp_path, monkeypatch, repo)
    assert commit_coverage.covered(repo, [sha], "Quiet") == {sha: "hive"}
    assert commit_coverage.covered(repo, [sha], "OtherBrain") == {}
