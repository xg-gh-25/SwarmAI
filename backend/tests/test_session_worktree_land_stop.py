"""scripts/session_worktree land when its rebase stops (real git in a temporary repository).

Questions: does land name a conflict, with its unmerged files, only when the rebase left
unmerged files; does a rebase git stopped for another reason (no committer identity) say
so with git's reason instead of sending the person to resolve a conflict that is not
there; is nothing merged and no rebase left in progress either way?
"""
from __future__ import annotations

import contextlib
import io
import json
import os
import subprocess

import pytest


def _g(cwd, *a):
    return subprocess.run(["git", "-C", str(cwd), "-c", "core.hooksPath=/dev/null", "-c", "user.name=t",
                           "-c", "user.email=t@t", "-c", "commit.gpgsign=false", *a], check=True,
                          capture_output=True, text=True).stdout


@pytest.fixture(autouse=True)
def _iso(tmp_path, monkeypatch):
    data = tmp_path / "appdata"
    (data / "SwarmWS").mkdir(parents=True)
    monkeypatch.setattr("config.get_app_data_dir", lambda: data)
    monkeypatch.setattr("core.project_registry.get_swarmws", lambda: data / "SwarmWS")
    for k in ("GIT_AUTHOR_NAME", "GIT_AUTHOR_EMAIL", "GIT_COMMITTER_NAME", "GIT_COMMITTER_EMAIL", "EMAIL"):
        monkeypatch.delenv(k, raising=False)


def _cli(*args):
    from scripts import session_worktree as sw
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc = sw.main(list(args))
    return rc, json.loads(buf.getvalue())


def _setup(tmp_path, main_file: str):
    repo = tmp_path / "proj"
    repo.mkdir()
    subprocess.run(["git", "init", "-q", "-b", "main", str(repo)], check=True)
    for name in ("a.py", "b.py"):
        (repo / name).write_text(f"{name[0]} = 1\n")
    _g(repo, "add", "-A")
    _g(repo, "commit", "-qm", "init")
    rc, out = _cli("create", str(repo), "--name", "stop")
    assert rc == 0, out
    wt = out["path"]
    with open(os.path.join(wt, "a.py"), "w") as f:
        f.write("a = 'worktree'\n")
    _g(wt, "commit", "-qam", "worktree change")
    (repo / main_file).write_text(f"{main_file[0]} = 'main'\n")
    _g(repo, "commit", "-qam", "main moves")
    return repo, wt


@pytest.mark.parametrize("case", ["conflict", "no identity"])
def test_land_names_a_conflict_only_when_files_are_unmerged(tmp_path, case):
    repo, wt = _setup(tmp_path, "a.py" if case == "conflict" else "b.py")
    if case == "no identity":
        # the repository's own empty identity outranks any global or system one
        _g(repo, "config", "user.name", "")
        _g(repo, "config", "user.email", "")
    head = _g(repo, "rev-parse", "main").strip()
    rc, out = _cli("land", wt)
    assert rc != 0 and out["ok"] is False, out
    if case == "conflict":
        assert "stopped (conflict in a.py)" in out["error"], out
    else:
        assert "stopped without a conflict" in out["error"] and "ident" in out["error"], out
        assert "conflict in" not in out["error"] and "(conflict" not in out["error"]
    assert _g(repo, "rev-parse", "main").strip() == head          # nothing merged
    git_dir = _g(wt, "rev-parse", "--git-dir").strip()
    assert not any(os.path.exists(os.path.join(wt, git_dir, d)) for d in ("rebase-merge", "rebase-apply"))
