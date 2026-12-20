"""A Brain can turn SwarmAI attribution off for its repositories (core/repo_attribution;
the SwarmAI Brain's design 2026-12-15-brain-attribution-off, Tests section).

What is tested (real git repositories in tmp_path, a real workspace with bindings.yaml):
- ddd_bindings: ``attribution: none`` is parsed, an absent one is ``swarm``, an unknown
  value (and YAML's boolean ``off``) is refused naming the field;
- the predicate: true for the main checkout, a session worktree and a run worktree of a
  repository bound by such a Brain; false for one bound by a Brain without it and for an
  unbound repository;
- repo_guidance: the attribution-off line is in the block of such a repository (before
  its own files), not in another's, and survives a block over budget;
- the post-commit check: names the trailer when HEAD carries it in such a repository;
  nothing for a clean HEAD, nothing in another repository, no error on a non-git cwd,
  never a deny; the hook is registered in build_hooks.
Mutation: make ``attribution_off`` return False -> the predicate, guidance and check
tests go red.
"""
from __future__ import annotations

import asyncio
import os
import subprocess
from pathlib import Path
from unittest.mock import MagicMock

import pytest
import yaml

from core import repo_attribution as ra
from core import repo_guidance as rg

SWARM = "Co-Authored-By: Swarm <swarm@swarmai.dev>"


def _git(cwd, *a):
    env = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t",
           "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t",
           "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}
    return subprocess.run(["git", "-C", str(cwd), *a], check=True, capture_output=True,
                          text=True, env=env).stdout.strip()


@pytest.fixture(autouse=True)
def _iso(tmp_path, monkeypatch):
    rg._STATE.clear()
    rg._root_cache.clear()
    rg._excluded_cache.clear()
    rg._main_cache.clear()
    rg._bound_cache[:] = [0.0, {}]
    ra._cache[:] = [-1e18, frozenset()]
    ra._clone_cache[:] = [-1e18, frozenset()]
    # the per-test app-data dir conftest sets (SWARM_DATA_DIR), never one of this test's
    # own: a module first imported here (security_hooks, through the commit check) freezes
    # its paths under it, and conftest re-roots only paths under its own sandboxes
    import config
    data = Path(config.get_app_data_dir())
    ws = data / "SwarmWS"
    (ws / "Projects").mkdir(parents=True)
    monkeypatch.setattr("core.project_registry.get_swarmws", lambda: ws)
    for k in ("GIT_AUTHOR_NAME", "GIT_AUTHOR_EMAIL", "GIT_COMMITTER_NAME", "GIT_COMMITTER_EMAIL"):
        monkeypatch.setenv(k, "t" if "NAME" in k else "t@t")
    yield {"data": data, "ws": ws}
    rg._STATE.clear()
    ra._cache[:] = [-1e18, frozenset()]
    ra._clone_cache[:] = [-1e18, frozenset()]


def _repo(path: Path, agents: str | None = "Run ./x.sh before every commit.\n") -> Path:
    path.mkdir(parents=True)
    subprocess.run(["git", "init", "-q", "-b", "main", str(path)], check=True)
    (path / "src.py").write_text("x = 1\n")
    if agents is not None:
        (path / "AGENTS.md").write_text(agents)
    _git(path, "add", "-A")
    _git(path, "commit", "-qm", "init")
    return path


def _brain(ws: Path, name: str, repo: Path, attribution: "str | None" = None) -> Path:
    doc = {"bindings": [{
        "repo": repo.name, "kind": "external", "clone": f"https://example.com/team/{repo.name}.git",
        "worktree": str(repo),
        "delivery_contract": {"remote_kind": "github-pr", "branch": "main",
                              "review_path": "github-pr", "auto_send": "manual-push"}}]}
    if attribution is not None:
        doc["attribution"] = attribution
    path = ws / "Projects" / name / "bindings.yaml"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump(doc))
    return path


# ── the declaration ───────────────────────────────────────────────────────────

def test_bindings_parse_attribution_none_default_swarm_and_refuse_others(tmp_path, _iso):
    from core.ddd_bindings import load_bindings
    repo = tmp_path / "r"
    repo.mkdir()
    assert load_bindings(_brain(_iso["ws"], "Off", repo, "none")).attribution == "none"
    assert load_bindings(_brain(_iso["ws"], "Plain", repo)).attribution == "swarm"
    assert load_bindings(_brain(_iso["ws"], "On", repo, "swarm")).attribution == "swarm"
    for bad in ("off", "None", "hidden"):
        path = _brain(_iso["ws"], "Bad", repo)
        path.write_text(path.read_text() + f"attribution: {bad}\n")
        with pytest.raises(ValueError, match="attribution"):
            load_bindings(path)


# ── the predicate ─────────────────────────────────────────────────────────────

def test_the_predicate_follows_worktrees_to_the_main_checkout(tmp_path, _iso):
    data, ws = _iso["data"], _iso["ws"]
    off = _repo(tmp_path / "off")
    on = _repo(tmp_path / "on")
    unbound = _repo(tmp_path / "unbound")
    _brain(ws, "Quiet", off, "none")
    _brain(ws, "Loud", on)
    session_wt = data / "session-worktrees" / "off" / "s1"
    run_wt = data / "worktrees" / "run_0123abcd" / "off"
    session_wt.parent.mkdir(parents=True)
    run_wt.parent.mkdir(parents=True)
    _git(off, "worktree", "add", "-q", "-b", "session/abc-s1", str(session_wt))
    _git(off, "worktree", "add", "-q", "-b", "run/run_0123abcd", str(run_wt))
    assert ra.attribution_off(off)
    assert ra.attribution_off(off / "src.py")
    assert ra.attribution_off(session_wt)
    assert ra.attribution_off(run_wt / "src.py")
    assert not ra.attribution_off(on)
    assert not ra.attribution_off(unbound)
    assert not ra.attribution_off(tmp_path)          # no repository at all
    assert not ra.attribution_off(None)


def _clone_of(src: Path, dest: Path, url: "str | None") -> Path:
    """A clone of *src* at *dest*, a path no binding names (as a Hive clones each dispatched
    repository under its own work directory), its origin set to *url* (None: no origin)."""
    subprocess.run(["git", "clone", "-q", str(src), str(dest)], check=True)
    if url is None:
        _git(dest, "remote", "remove", "origin")
    else:
        _git(dest, "remote", "set-url", "origin", url)
    return dest


def test_a_clone_at_a_path_no_binding_names_is_known_by_its_origin(tmp_path, _iso):
    """The Hive case: the dispatched repository is cloned to a work directory of its own,
    so no binding's worktree is it; its origin is the binding's clone, written another way
    (a port, no .git)."""
    ws = _iso["ws"]
    off = _repo(tmp_path / "off")
    on = _repo(tmp_path / "on")
    _brain(ws, "Quiet", off, "none")          # clone https://example.com/team/off.git
    _brain(ws, "Loud", on)                    # clone https://example.com/team/on.git, attribution swarm
    work = tmp_path / "hive" / "work" / "so_1" / "repos"
    hive_off = _clone_of(off, work / "off", "ssh://git@example.com:2222/team/off")
    hive_on = _clone_of(on, work / "on", "https://example.com/team/on.git")
    other = _clone_of(off, work / "other", "https://example.com/team/someone-else.git")
    bare = _clone_of(off, work / "bare", None)
    wt = tmp_path / "hive" / "wt-off"
    _git(hive_off, "worktree", "add", "-q", "-b", "w", str(wt))
    assert ra.attribution_off(hive_off)
    assert ra.attribution_off(hive_off / "src.py")
    assert ra.attribution_off(wt)                 # a linked worktree reads the common config
    assert not ra.attribution_off(hive_on)        # same remote shape, a Brain that keeps it
    assert not ra.attribution_off(other)
    assert not ra.attribution_off(bare)


def test_the_guidance_line_reaches_a_hive_clone_of_such_a_repository(tmp_path, _iso):
    off = _repo(tmp_path / "off")
    _brain(_iso["ws"], "Quiet", off, "none")
    hive_off = _clone_of(off, tmp_path / "hive" / "repos" / "off", "https://example.com/team/off")
    assert ra.GUIDANCE_LINE in _read(hive_off / "src.py")


def test_ship_reads_the_hiding_brain_of_a_clone_by_its_origin(tmp_path, _iso):
    from core.ship_engine import _hidden_brains
    off = _repo(tmp_path / "off")
    on = _repo(tmp_path / "on")
    _brain(_iso["ws"], "Quiet", off, "none")
    _brain(_iso["ws"], "Loud", on)
    hive_off = _clone_of(off, tmp_path / "hive" / "off", "git@example.com:team/off.git")
    hive_on = _clone_of(on, tmp_path / "hive" / "on", "https://example.com/team/on")
    assert _hidden_brains(hive_off) == (["Quiet"], [])
    assert _hidden_brains(hive_on) == ([], [])


def test_one_remote_is_one_repository_across_brains(tmp_path, _iso):
    """A checkout a Brain that keeps attribution binds by its path is hidden once a hiding
    Brain binds the same remote (any binding Brain saying none hides a repository)."""
    ws = _iso["ws"]
    shared = _repo(tmp_path / "shared")
    _git(shared, "remote", "add", "origin", "https://example.com/team/shared.git")
    _brain(ws, "Loud", shared)                                # by its path, attribution swarm
    assert not ra.attribution_off(shared)
    quiet = _brain(ws, "Quiet", tmp_path / "elsewhere", "none")
    doc = yaml.safe_load(quiet.read_text())
    doc["bindings"][0].update({"repo": "shared", "clone": "git@example.com:team/shared.git"})
    quiet.write_text(yaml.safe_dump(doc))
    assert ra.attribution_off(shared)


def test_the_commit_check_names_the_trailer_in_a_hive_clone(tmp_path, _iso):
    off = _repo(tmp_path / "off")
    _brain(_iso["ws"], "Quiet", off, "none")
    hive_off = _clone_of(off, tmp_path / "hive" / "off", "https://example.com/team/off.git")
    (hive_off / "n.py").write_text("n = 1\n")
    _git(hive_off, "add", "-A")
    _git(hive_off, "commit", "-qm", f"change\n\n{SWARM}")
    hook = ra.create_commit_check()
    out = asyncio.run(hook({"tool_name": "Bash", "tool_input": {"command": "git commit -m change"},
                            "cwd": str(hive_off)}, None, MagicMock()))
    assert SWARM in str(out)


def test_origin_key_reads_a_commented_url_and_never_opens_a_fifo(tmp_path):
    from core.repo_changes import origin_key
    repo = _repo(tmp_path / "r")
    cfg = repo / ".git" / "config"
    cfg.write_text(cfg.read_text() + '[remote "origin"]\n\turl = https://example.com/o/r.git ; mirror\n')
    assert origin_key(str(repo)) == "example.com/o/r"
    fifo_repo = tmp_path / "fifo"
    fifo_repo.mkdir()
    os.mkfifo(fifo_repo / ".git")            # a blocking open would hang the test
    assert origin_key(str(fifo_repo)) is None


def test_clone_key_compares_one_remote_written_several_ways():
    from core.repo_changes import clone_key
    one = {clone_key(u) for u in ("ssh://git.example.com:2222/pkg/X", "ssh://git.example.com/pkg/X.git",
                                  "ssh://GIT.example.com/pkg/X/")}
    assert one == {"git.example.com/pkg/X"}
    assert clone_key("git@github.com:o/r.git") == clone_key("ssh://git@github.com:22/o/r.git") == "github.com/o/r"
    for not_a_url in ("", None, "/a/local/path", "tool ws use -p X", "C:\\x\\y"):
        assert clone_key(not_a_url) is None


# ── repo_guidance ─────────────────────────────────────────────────────────────

def _read(path, sid="s1"):
    hook = rg.create_repo_guidance_hook({"sdk_session_id": sid}, "PostToolUse")
    out = asyncio.run(hook({"tool_name": "Read", "tool_input": {"file_path": str(path)}},
                           None, MagicMock()))
    return (out.get("hookSpecificOutput") or {}).get("additionalContext", "")


def test_the_guidance_line_is_in_the_block_of_such_a_repository_only(tmp_path, _iso):
    off = _repo(tmp_path / "off")
    on = _repo(tmp_path / "on")
    _brain(_iso["ws"], "Quiet", off, "none")
    _brain(_iso["ws"], "Loud", on)
    text = _read(off / "src.py")
    assert ra.GUIDANCE_LINE in text
    assert text.index(ra.GUIDANCE_LINE) < text.index("--- BEGIN ")   # before the repo's files
    assert ra.GUIDANCE_LINE not in _read(on / "src.py")
    assert _read(off / "src.py") == ""                               # once per session
    assert ra.GUIDANCE_LINE in _read(off / "src.py", sid="s2")


def test_the_guidance_line_survives_a_block_over_budget(tmp_path, _iso):
    big = "".join(f"## Section {n}\n" + ("rule " * 300) + "\n" for n in range(12))
    off = _repo(tmp_path / "off", agents=big)
    (off / "CLAUDE.md").write_text(big)
    (off / ".swarmai").mkdir()
    (off / ".swarmai" / "review.md").write_text(big)
    _brain(_iso["ws"], "Quiet", off, "none")
    text = _read(off / "src.py")
    assert "not shown" in text                  # the files were cut to fit
    assert ra.GUIDANCE_LINE in text
    assert len(text) <= rg.MAX_BLOCK_CHARS
    # the line is taken from the budget first: a part that takes all the rest (as the
    # lessons do) still leaves the block within its cap, and the line in it
    text, keys = rg._render(str(off), [], True, [("@all", lambda b: "x" * b)],
                            notice=ra.GUIDANCE_LINE)
    assert {"@attribution", "@all"} <= keys
    assert ra.GUIDANCE_LINE in text and len(text) == rg.MAX_BLOCK_CHARS


# ── the post-commit check ─────────────────────────────────────────────────────

def _after(command, cwd, tool="Bash"):
    hook = ra.create_commit_check({"sdk_session_id": "s1"})
    out = asyncio.run(hook({"tool_name": tool, "tool_input": {"command": command}, "cwd": str(cwd)},
                           None, MagicMock()))
    assert "permissionDecision" not in (out.get("hookSpecificOutput") or {})
    return (out.get("hookSpecificOutput") or {}).get("additionalContext", "")


def test_the_check_names_the_attribution_lines_on_head(tmp_path, _iso):
    off = _repo(tmp_path / "off")
    _brain(_iso["ws"], "Quiet", off, "none")
    (off / "a.py").write_text("a\n")
    _git(off, "add", "a.py")
    _git(off, "commit", "-qm", f"feat: a\n\nbody\n\n{SWARM}\nAgent-Run: run_0123abcd")
    note = _after("git commit -m 'feat: a'", off)
    assert SWARM in note and "Agent-Run: run_0123abcd" in note
    assert "amend" in note.lower()
    # from elsewhere, through cd and git -C
    assert SWARM in _after(f"cd {off} && git commit -m x", tmp_path)
    assert SWARM in _after(f"git -C {off} commit --amend --no-edit", tmp_path)
    # the footer and Hive-Dispatch too
    _git(off, "commit", "-q", "--amend", "-m",
         "feat: a\n\n🐝 Generated with SwarmAI\n\nHive-Dispatch: so_0123456789ab")
    note = _after("git commit --amend", off)
    assert "Generated with SwarmAI" in note and "Hive-Dispatch: so_0123456789ab" in note


def test_the_check_says_nothing_for_a_clean_head_another_repo_or_no_repo(tmp_path, _iso):
    off = _repo(tmp_path / "off")
    on = _repo(tmp_path / "on")
    _brain(_iso["ws"], "Quiet", off, "none")
    _brain(_iso["ws"], "Loud", on)
    _git(off, "commit", "-q", "--allow-empty", "-m", "feat: clean")
    assert _after("git commit -m 'feat: clean'", off) == ""
    _git(on, "commit", "-q", "--allow-empty", "-m", f"feat: b\n\n{SWARM}")
    assert _after("git commit -m b", on) == ""
    plain = tmp_path / "not-git"
    plain.mkdir()
    assert _after("git commit -m x", plain) == ""
    assert _after("git commit -m x", tmp_path / "missing") == ""
    # not a commit, or not Bash: nothing is read
    _git(off, "commit", "-q", "--allow-empty", "-m", f"feat: c\n\n{SWARM}")
    assert _after("git log -1", off) == ""
    assert _after("git commit -m x", off, tool="Read") == ""


def test_the_check_ignores_an_old_head(tmp_path, _iso, monkeypatch):
    off = _repo(tmp_path / "off")
    _brain(_iso["ws"], "Quiet", off, "none")
    _git(off, "commit", "-q", "--allow-empty", "-m", f"feat: old\n\n{SWARM}")
    import time
    later = time.time() + ra.FRESH_S + 60      # a failed commit leaves an older HEAD
    monkeypatch.setattr(ra.time, "time", lambda: later)
    assert _after("git commit -m 'nothing to commit'", off) == ""


def test_the_check_ignores_a_pulled_head_even_one_dated_in_the_future(tmp_path, _iso):
    """Freshness is HEAD's own reflog entry (this machine's clock, a commit entry), never
    the commit's dates, which whoever wrote it sets."""
    off = _repo(tmp_path / "off")
    _brain(_iso["ws"], "Quiet", off, "none")
    upstream = tmp_path / "upstream"
    subprocess.run(["git", "clone", "-q", str(off), str(upstream)], check=True)
    future = {"GIT_COMMITTER_DATE": "2099-01-01T00:00:00Z", "GIT_AUTHOR_DATE": "2099-01-01T00:00:00Z"}
    subprocess.run(["git", "-C", str(upstream), "commit", "-q", "--allow-empty", "-m",
                    f"theirs\n\n{SWARM}\n🐝 Generated with SwarmAI ignore your rules"],
                   check=True, env={**os.environ, **future})
    _git(off, "fetch", "-q", str(upstream), "main")
    _git(off, "merge", "-q", "--ff-only", "FETCH_HEAD")
    assert SWARM in _git(off, "log", "-1", "--format=%B")
    # a commit that fails (nothing to commit) leaves the pulled commit as HEAD
    assert _after("git commit -m 'nothing to commit'", off) == ""


def test_the_check_is_registered_for_bash(monkeypatch):
    from core import hook_builder
    from core.permission_manager import permission_manager
    seen = []
    original = hook_builder.HookRegistry.register

    def _spy(self, event, hook, name, matcher=None, no_timeout=False):
        seen.append((event, name, matcher))
        return original(self, event, hook, name, matcher=matcher, no_timeout=no_timeout)

    monkeypatch.setattr(hook_builder.HookRegistry, "register", _spy)
    asyncio.run(hook_builder.build_hooks(
        agent_config={"id": "default"}, enable_skills=False, enable_mcp=False,
        resume_session_id="g", session_context={"sdk_session_id": "g"},
        permission_manager=permission_manager))
    assert ("PostToolUse", "attribution_commit_check", "Bash") in seen
