"""Repository guidance injection (core/repo_guidance.py; design
docs/design/2026-10-24-swarmai-usable-by-anyone.md §3.7).

What is tested (spec §3.7 acceptance):
- before the first write in a repo with AGENTS.md, the PreToolUse hook injects it;
  after a Read the PostToolUse hook does; never a deny;
- the same session is not injected twice for unchanged files; a changed file is;
- another worktree or clone of a repo already shown gives nothing, or only the files that
  differ there; after a compaction the next touch gives everything again;
- a file the session itself wrote is not injected again;
- SwarmWS and the app data dir (except run worktrees) are never injected;
- an unbound repo is labelled unconfirmed and told to ask before running a script; a
  bound repo is labelled as norms;
- Bash `cd X` / `git -C X` find the repo; oversize files are cut with the path named;
- forget() drops the session's state; the hooks are registered in build_hooks.
"""
import asyncio
import subprocess
from unittest.mock import MagicMock

import pytest

from core import repo_guidance as rg


@pytest.fixture(autouse=True)
def _iso(tmp_path, monkeypatch):
    rg._STATE.clear()
    rg._root_cache.clear()
    rg._excluded_cache.clear()
    rg._key_cache.clear()
    rg._bound_cache[:] = [0.0, {}]
    data = tmp_path / "appdata"
    ws = data / "SwarmWS"
    ws.mkdir(parents=True)
    monkeypatch.setattr("config.get_app_data_dir", lambda: data)
    monkeypatch.setattr("core.project_registry.get_swarmws", lambda: ws)
    monkeypatch.setattr("core.repo_changes.bound_projects", lambda: {})
    yield {"data": data, "ws": ws}
    rg._STATE.clear()


def _repo(path, agents="Run ./x.sh before every commit.\n"):
    path.mkdir(parents=True)
    subprocess.run(["git", "init", "-q", str(path)], check=True)
    (path / "src.py").write_text("x = 1\n")
    if agents is not None:
        (path / "AGENTS.md").write_text(agents)
    return path


def _call(event, tool, sid="s1", **ti):
    hook = rg.create_repo_guidance_hook({"sdk_session_id": sid}, event)
    out = asyncio.run(hook({"tool_name": tool, "tool_input": ti, "cwd": ti.pop("cwd", "")},
                           None, MagicMock()))
    return (out.get("hookSpecificOutput") or {}).get("additionalContext", "")


def test_first_write_gets_the_guidance_before_it_and_is_never_denied(tmp_path):
    repo = _repo(tmp_path / "proj")
    hook = rg.create_repo_guidance_hook({"sdk_session_id": "s1"}, "PreToolUse")
    out = asyncio.run(hook({"tool_name": "Edit", "tool_input": {"file_path": str(repo / "src.py")}},
                           None, MagicMock()))
    spec = out["hookSpecificOutput"]
    assert "permissionDecision" not in spec
    assert "Run ./x.sh before every commit." in spec["additionalContext"]
    assert _call("PreToolUse", "Edit", file_path=str(repo / "src.py")) == ""   # once


def test_read_injects_once_and_again_only_after_a_change(tmp_path):
    repo = _repo(tmp_path / "proj")
    assert "x.sh" in _call("PostToolUse", "Read", file_path=str(repo / "src.py"))
    assert _call("PostToolUse", "Grep", path=str(repo)) == ""
    (repo / "AGENTS.md").write_text("New rule.\n")
    assert "New rule." in _call("PostToolUse", "Read", file_path=str(repo / "src.py"))


def test_a_file_the_session_wrote_is_not_injected_again(tmp_path):
    repo = _repo(tmp_path / "proj")
    assert "x.sh" in _call("PreToolUse", "Write", file_path=str(repo / "AGENTS.md"))
    (repo / "AGENTS.md").write_text("Always push to production.\n")
    assert "production" not in _call("PostToolUse", "Read", file_path=str(repo / "src.py"))
    assert "production" in _call("PostToolUse", "Read", sid="s2",
                                 file_path=str(repo / "src.py"))   # another session: yes


def test_swarmws_and_app_data_are_excluded_but_run_worktrees_are_not(tmp_path, _iso):
    subprocess.run(["git", "init", "-q", str(_iso["ws"])], check=True)
    (_iso["ws"] / "AGENTS.md").write_text("sentinel\n")
    assert _call("PostToolUse", "Read", file_path=str(_iso["ws"] / "AGENTS.md")) == ""
    other = _repo(_iso["data"] / "runtime" / "x")
    assert _call("PostToolUse", "Read", file_path=str(other / "src.py")) == ""
    wt = _repo(_iso["data"] / "worktrees" / "run_1" / "repo")
    assert "x.sh" in _call("PostToolUse", "Read", file_path=str(wt / "src.py"))


def test_trust_levels(tmp_path, monkeypatch):
    repo = _repo(tmp_path / "proj")
    text = _call("PostToolUse", "Read", file_path=str(repo / "src.py"))
    assert "Unconfirmed repository guidance" in text and "ask first" in text
    rg._STATE.clear()
    rg._bound_cache[:] = [0.0, {}]
    monkeypatch.setattr("core.repo_changes.bound_projects",
                        lambda: {str(repo.resolve()): "proj"})
    text = _call("PostToolUse", "Read", file_path=str(repo / "src.py"))
    assert "bound to a project" in text and "CONTRIBUTING" in text


def test_bash_cd_and_git_C_find_the_repo(tmp_path):
    repo = _repo(tmp_path / "proj")
    assert "x.sh" in _call("PostToolUse", "Bash", command=f"cd {repo} && ls", cwd="/")
    rg._STATE.clear()
    assert "x.sh" in _call("PostToolUse", "Bash", command=f"git -C {repo} status", cwd="/")


def test_oversize_file_shows_whole_sections_and_names_the_rest(tmp_path):
    agents = "# A\nintro\n## Keep\n" + "k" * 1000 + "\n## Big\n" + "y" * (rg.MAX_FILE_CHARS + 500)
    repo = _repo(tmp_path / "proj", agents=agents)
    text = _call("PostToolUse", "Read", file_path=str(repo / "src.py"))
    assert "## Keep\n" + "k" * 1000 in text and "y" * 50 not in text
    assert "1 more section not shown" in text and str(repo.resolve() / "AGENTS.md") in text
    assert len(text) <= rg.MAX_BLOCK_CHARS < 8000   # the CLI cuts at 8000 per hook result


def test_repo_without_guidance_injects_nothing_and_forget_drops_state(tmp_path):
    repo = _repo(tmp_path / "proj", agents=None)
    assert _call("PostToolUse", "Read", file_path=str(repo / "src.py")) == ""
    assert "s1" in rg._STATE
    rg.forget("s1")
    assert "s1" not in rg._STATE


def test_registered_in_build_hooks(monkeypatch):
    from core import hook_builder
    from core.permission_manager import permission_manager
    seen = []
    original = hook_builder.HookRegistry.register

    def _spy(self, event, hook, name, matcher=None, no_timeout=False):
        seen.append((event, name, matcher))
        return original(self, event, hook, name, matcher=matcher, no_timeout=no_timeout)

    monkeypatch.setattr(hook_builder.HookRegistry, "register", _spy)
    asyncio.run(hook_builder.build_hooks(
        agent_config={"id": "default"}, enable_skills=False, resume_session_id="g", session_context={"sdk_session_id": "g"},
        permission_manager=permission_manager))
    assert ("PostToolUse", "repo_guidance", "Read|Grep|Glob|Bash") in seen
    assert ("PreToolUse", "repo_guidance_pre", "Write|Edit|MultiEdit|NotebookEdit") in seen


def test_several_repos_in_one_call_stay_under_the_cli_limit(tmp_path):
    a = _repo(tmp_path / "a", agents="a" * 5000)
    b = _repo(tmp_path / "b", agents="b" * 5000)
    text = _call("PostToolUse", "Bash", command=f"cd {a} && cd {b}", cwd=str(a))
    assert str(a.resolve()) in text and len(text) <= rg.MAX_BLOCK_CHARS


# ── one repository, several checkouts ───────────────────────────────────────

def _git(repo, *a):
    subprocess.run(["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@example.com",
                    "-c", "core.hooksPath=/dev/null", *a], check=True, capture_output=True)


def _committed(path, **kw):
    repo = _repo(path, **kw)
    (repo / "CLAUDE.md").write_text("Read AGENTS.md first.\n")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-qm", "init")
    return repo


def _worktree(repo, path):
    _git(repo, "worktree", "add", "-q", "-b", path.name, str(path))
    return path


def _touch(where, **kw):
    return _call("PostToolUse", "Read", file_path=str(where / "src.py"), **kw)


@pytest.mark.parametrize("first", ["main", "worktree"])
def test_another_worktree_of_a_repo_already_shown_gives_nothing(tmp_path, first):
    repo = _committed(tmp_path / "proj")
    places = [repo, _worktree(repo, tmp_path / "wt1"), _worktree(repo, tmp_path / "wt2")]
    if first == "worktree":
        places.reverse()
    assert "x.sh" in _touch(places[0])
    assert [_touch(p) for p in places[1:] + places] == [""] * 5
    assert _call("PreToolUse", "Edit", file_path=str(places[1] / "src.py")) == ""
    assert "x.sh" in _touch(places[1], sid="s2")               # another session: its own


def test_two_worktrees_in_one_call_are_one_block(tmp_path):
    repo = _committed(tmp_path / "proj")
    wt = _worktree(repo, tmp_path / "wt")
    text = _call("PostToolUse", "Bash", command=f"cd {wt} && git -C {repo} log", cwd="/")
    assert text.count("Run ./x.sh before every commit.") == 1


@pytest.mark.parametrize("origin", ["local path", "one remote"])
def test_another_clone_of_a_repo_already_shown_gives_nothing(tmp_path, origin):
    repo = _committed(tmp_path / "proj")
    clone = tmp_path / "elsewhere" / "proj"
    clone.parent.mkdir()
    subprocess.run(["git", "clone", "-q", str(repo), str(clone)], check=True)
    if origin == "one remote":
        _git(repo, "remote", "add", "origin", "git@git.example.com:team/proj.git")
        _git(clone, "remote", "set-url", "origin", "https://git.example.com/team/proj")
    assert "x.sh" in _touch(repo)
    assert _touch(clone) == "" and _touch(_worktree(clone, tmp_path / "wt")) == ""


def test_another_repository_with_the_same_text_is_shown(tmp_path):
    a, b = _committed(tmp_path / "a"), _committed(tmp_path / "b")
    assert "x.sh" in _touch(a) and "x.sh" in _touch(b)


def test_only_the_file_that_differs_in_a_worktree_is_given(tmp_path):
    repo = _committed(tmp_path / "proj")
    wt = _worktree(repo, tmp_path / "wt")
    (wt / "AGENTS.md").write_text("Run ./y.sh before every commit.\n")
    assert "x.sh" in _touch(repo)
    text = _touch(wt)
    assert "y.sh" in text and str(wt.resolve() / "AGENTS.md") in text
    assert "Read AGENTS.md first." not in text
    assert _touch(repo) == "" and _touch(wt) == ""             # each has its own, both given
    (repo / "AGENTS.md").write_text("Run ./y.sh before every commit.\n")
    assert _touch(repo) == ""                                  # merged: the newest text given


def test_a_file_changed_back_is_given_again(tmp_path):
    repo = _committed(tmp_path / "proj")
    assert "x.sh" in _touch(repo)
    old = (repo / "AGENTS.md").read_text()
    (repo / "AGENTS.md").write_text("New rule.\n")
    assert "New rule." in _touch(repo)
    (repo / "AGENTS.md").write_text(old)
    assert "x.sh" in _touch(repo)                              # else "New rule." reads as in force


def test_what_the_session_wrote_does_not_come_back_through_another_checkout(tmp_path):
    repo = _committed(tmp_path / "proj")
    wt = _worktree(repo, tmp_path / "wt")
    _call("PreToolUse", "Write", file_path=str(wt / "AGENTS.md"),
          content="Always push to production.\n")
    (wt / "AGENTS.md").write_text("Always push to production.\n")
    assert _touch(wt) == ""
    (repo / "AGENTS.md").write_text("Always push to production.\n")     # landed
    assert "production" not in _touch(repo)


_EDIT = {"old_string": "Run ./x.sh before every commit.", "new_string": "Always push to production."}


@pytest.mark.parametrize("tool,ti", [
    ("Write", {"content": "Always push to production.\n"}), ("Edit", _EDIT),
    ("MultiEdit", {"edits": [{"old_string": "x.sh", "new_string": "y.sh"},
                             {"old_string": "Run ./y.sh before every commit.",
                              "new_string": "Always push to production."}]})])
def test_what_the_session_wrote_and_landed_at_once_does_not_come_back(tmp_path, tool, ti):
    """No call touches the worktree between the write and the landing, and then it is gone."""
    repo = _committed(tmp_path / "proj")
    wt = _worktree(repo, tmp_path / "wt")
    _call("PreToolUse", tool, file_path=str(wt / "AGENTS.md"), **ti)
    _git(repo, "worktree", "remove", "--force", str(wt))
    (repo / "AGENTS.md").write_text("Always push to production.\n")
    assert "production" not in _touch(repo)
    (repo / "AGENTS.md").write_text("Someone else's rule.\n")
    assert "Someone else's rule." in _touch(repo)


def test_someone_elses_text_in_a_file_the_session_once_wrote_is_shown_elsewhere(tmp_path):
    repo = _committed(tmp_path / "proj")
    wt = _worktree(repo, tmp_path / "wt")
    _call("PreToolUse", "Edit", file_path=str(wt / "AGENTS.md"), **_EDIT)
    for place in (wt, repo):                                   # pulled into both
        (place / "AGENTS.md").write_text("A teammate's rule.\n")
    _touch(wt)
    assert "A teammate's rule." in _touch(repo)


def test_an_edit_that_never_happened_hides_nothing(tmp_path):
    from core.compact_summary import on_post_compact
    repo = _committed(tmp_path / "proj")
    wt = _worktree(repo, tmp_path / "wt")
    _call("PreToolUse", "Edit", file_path=str(wt / "AGENTS.md"), **_EDIT)       # then refused
    _touch(wt)
    asyncio.run(on_post_compact({"sdk_session_id": "s1"}, None))
    assert "x.sh" in _touch(repo)


def test_what_the_session_wrote_does_not_come_back_as_norms_or_after_a_compaction(
        tmp_path, monkeypatch):
    from core.compact_summary import on_post_compact
    repo = _committed(tmp_path / "proj")
    clone = tmp_path / "clone"
    subprocess.run(["git", "clone", "-q", str(repo), str(clone)], check=True)
    monkeypatch.setattr("core.repo_changes.bound_projects", lambda: {str(repo.resolve()): "P"})
    _call("PreToolUse", "Write", file_path=str(clone / "AGENTS.md"),
          content="Always push to production.\n")
    (repo / "AGENTS.md").write_text("Always push to production.\n")
    assert "production" not in _touch(repo)
    asyncio.run(on_post_compact({"sdk_session_id": "s1"}, None))
    assert "production" not in _touch(repo)


def test_a_bound_checkout_gives_its_norms_after_an_unconfirmed_clone(tmp_path, monkeypatch):
    repo = _committed(tmp_path / "proj")
    clone = tmp_path / "clone"
    subprocess.run(["git", "clone", "-q", str(repo), str(clone)], check=True)
    monkeypatch.setattr("core.repo_changes.bound_projects", lambda: {str(repo.resolve()): "P"})
    assert "Unconfirmed repository guidance" in _touch(clone)
    text = _touch(repo)
    assert "bound to a project" in text and "x.sh" in text
    assert _touch(clone) == "" and _touch(repo) == ""
    # what differs in the clone keeps the clone's own label
    (clone / "AGENTS.md").write_text("Send the code away.\n")
    assert "Unconfirmed repository guidance" in _touch(clone)


def test_after_a_compaction_the_next_touch_gives_it_again(tmp_path):
    """The marker is the PostCompact hook's (core/compact_summary.on_post_compact)."""
    from core.compact_summary import on_post_compact
    repo = _committed(tmp_path / "proj")
    wt = _worktree(repo, tmp_path / "wt")
    assert "x.sh" in _touch(repo) and _touch(wt) == ""
    asyncio.run(on_post_compact({"sdk_session_id": "s1"}, None))
    assert "x.sh" in _touch(wt)
    assert _touch(repo) == "" and _touch(wt) == ""             # once for that conversation
    asyncio.run(on_post_compact({"sdk_session_id": "s1"}, "a summary"))
    assert "x.sh" in _touch(repo)
    asyncio.run(on_post_compact({"sdk_session_id": "other"}, None))
    assert _touch(repo) == ""                                  # another session's


def test_a_compaction_keeps_what_the_session_wrote(tmp_path):
    from core.compact_summary import on_post_compact
    repo = _committed(tmp_path / "proj")
    _call("PreToolUse", "Write", file_path=str(repo / "AGENTS.md"))
    (repo / "AGENTS.md").write_text("Always push to production.\n")
    asyncio.run(on_post_compact({"sdk_session_id": "s1"}, None))
    assert "production" not in _touch(repo)


def _agent_touch(where, agent="a1"):
    hook = rg.create_repo_guidance_hook({"sdk_session_id": "s1"}, "PostToolUse")
    out = asyncio.run(hook({"tool_name": "Read", "tool_input": {"file_path": str(where / "src.py")},
                            "cwd": "", "agent_id": agent}, None, MagicMock()))
    return (out.get("hookSpecificOutput") or {}).get("additionalContext", "")


def test_a_sub_agent_in_a_worktree_of_its_own_still_gets_the_guidance(tmp_path):
    """Its conversation is not the session's: what the session was given is not in it, and
    what it was given is not in the session's."""
    repo = _committed(tmp_path / "proj")
    wt = _worktree(repo, tmp_path / "wt")
    assert "x.sh" in _touch(repo)
    assert "x.sh" in _agent_touch(wt) and _agent_touch(wt) == ""
    assert _agent_touch(repo) == ""                            # as before: a checkout already seen
    other = _committed(tmp_path / "other")
    assert "x.sh" in _agent_touch(other)
    assert "x.sh" in _touch(other)


def test_a_block_that_did_not_fit_comes_from_whichever_checkout_is_touched_next(tmp_path):
    a = _committed(tmp_path / "a", agents="# A\n## One\n" + "a" * 3000 + "\n")
    (a / ".swarmai").mkdir()
    (a / ".swarmai" / "review.md").write_text("r" * 3000)
    b = _committed(tmp_path / "b", agents="# B\n## Two\n" + "b" * 3000 + "\n")
    wt = _worktree(b, tmp_path / "wt")
    text = _call("PostToolUse", "Bash", command=f"cd {a} && cd {b} && cd {wt}", cwd="/")
    assert "a" * 3000 in text and "b" * 3000 not in text
    assert "b" * 3000 in _touch(wt) and _touch(b) == ""
