"""A session's own worktree, whole: the turn's card (core/turn_changes) and the "Not merged
yet" section of Canvas Changes (core/session_changes).

What is tested (real git repos in tmp_path, the real ``session_worktree`` create and land):
- a turn that writes its session worktree by program (python, sed -i, cp), names no file:
  every file is on the card; the same turn on a shared checkout lists only what was noted;
- what was there before the turn is not the turn's: an earlier commit, an edit, an
  untracked file (left alone, committed as it was, or changed again: its own lines only);
- a turn that reads: no card, no tree written; a turn without a tool call, and a session
  without a worktree: no git at all at the turn's end;
- a worktree created during the turn is whole too, also when no path was noted;
- the base moving under the branch (a rebase onto the upstream the main checkout is behind)
  is not the turn's work; another session's worktree is never read;
  also after a merge while the main checkout and its upstream each have commits of their own,
  and the turn's own push is; a rebase that runs while the tree is read is never half counted;
- too many new files: rows up to a cap, the rest counted in ``omitted``; one too large to
  read is a row without a diff; one that vanishes meanwhile costs no git call per file;
- Not merged yet: commits ahead and uncommitted files with diffs from the base to the
  working state, nothing cached; gone once landed (then under the landing, once), also when
  landed as a squash; another session's worktree never; the upstream's commits are not the
  branch's; a tree that cannot be read is said.
"""
from __future__ import annotations

import asyncio
import os
import shutil
import sqlite3
import subprocess
import sys
import time
from pathlib import Path

import pytest

from core import app_session_id as asi
from core import repo_changes as rc
from core import session_changes as sc
from core import session_landings as sl
from core import turn_changes as tc
from core.turn_changes import TurnChanges
from scripts import session_worktree as sw

SID = "11111111-2222-3333-4444-555555555555"
OTHER = "99999999-2222-3333-4444-555555555555"
TURN = "ab" * 16
PNG = b"\x89PNG\r\n\x1a\n\x00\x00\x00binary\x00"


def _g(cwd, *a):
    return subprocess.run(["git", "-C", str(cwd), "-c", "core.hooksPath=/dev/null", *a],
                          check=True, capture_output=True, text=True).stdout.strip()


@pytest.fixture
def repo(tmp_path, monkeypatch):
    """A bound main checkout with five tracked files, and a session-worktree root."""
    data = tmp_path / "appdata"
    (data / "SwarmWS").mkdir(parents=True)
    monkeypatch.setattr("config.get_app_data_dir", lambda: data)
    for k, v in {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t",
                 "GIT_COMMITTER_EMAIL": "t@t", "GIT_CONFIG_GLOBAL": "/dev/null",
                 "SWARM_SESSION_WORKTREE_ROOT": str(tmp_path / "sw"),
                 "SWARM_APP_SESSION_ID": SID}.items():
        monkeypatch.setenv(k, v)
    monkeypatch.delenv("SWARM_TURN_ID", raising=False)
    r = tmp_path / "repo"
    r.mkdir()
    subprocess.run(["git", "init", "-q", "-b", "main", str(r)], check=True)
    for n in ("a", "b", "c", "d", "e"):
        (r / f"{n}.txt").write_text(f"{n} one\n{n} two\n{n} three\n")
    (r / ".gitignore").write_text("build/\n")
    _g(r, "add", "-A")
    _g(r, "commit", "-qm", "init")
    r = Path(os.path.realpath(r))
    monkeypatch.setattr(sl, "_bound_checkouts", lambda: [str(r)])
    monkeypatch.setattr(tc, "code_roots", lambda: [str(r)])
    monkeypatch.setattr(rc, "allowed_roots", lambda: {str(r): "proj"})
    monkeypatch.setattr(sc, "_feature_checks", lambda *a: [])
    sc.clear_cache()
    rc._IDENT_CACHE = ((), [])
    yield r
    sc.clear_cache()


@pytest.fixture
def db(tmp_path):
    from database.sqlite import _TRANSCRIPT_REV_DDL
    path = tmp_path / "data.db"
    conn = sqlite3.connect(path)
    conn.execute("CREATE TABLE messages (id TEXT PRIMARY KEY, session_id TEXT, role TEXT, content TEXT, "
                 "sent INTEGER NOT NULL DEFAULT 1, metadata TEXT DEFAULT '{}', created_at TEXT)")
    conn.execute("CREATE TABLE compactions (id TEXT PRIMARY KEY, session_id TEXT, summary TEXT)")
    for stmt in _TRANSCRIPT_REV_DDL:
        conn.execute(stmt)
    conn.commit()
    conn.close()
    return str(path)


def _create(repo, name, sid=SID):
    old = os.environ["SWARM_APP_SESSION_ID"]
    os.environ["SWARM_APP_SESSION_ID"] = sid
    try:
        return Path(os.path.realpath(sw.create(str(repo), name)["path"]))
    finally:
        os.environ["SWARM_APP_SESSION_ID"] = old


def _commit(tree, msg="work"):
    _g(tree, "add", "-A")
    _g(tree, "commit", "-qm", msg)


def _bash(t, tree, command):
    """What a turn does with a Bash call that names no file it writes: the tool call is seen
    (note_tool), no ``file_changed`` follows."""
    t.note_tool({"type": "tool_use", "name": "Bash", "input": {"command": command}})
    subprocess.run(["bash", "-c", command], cwd=str(tree), check=True)


FIVE = (f"{sys.executable} -c \"import pathlib; [pathlib.Path(n + '.txt').write_text(n + ' new\\n') for n in 'abc']\""
        " && sed -i.bak 's/two/TWO/' d.txt && rm d.txt.bak && cp ../../../pic.png pic.png")


async def _turn(ctx=None, sid=SID):
    t = TurnChanges.start(session_id=sid, turn_id=TURN, context=ctx if ctx is not None else {"_turn_sw": False})
    await t.ready()
    return t


def _run(work, ctx=None, sid=SID):
    async def go():
        t = await _turn(ctx, sid)
        work(t)
        return await t.finish()
    return asyncio.run(go())


def _rows(block):
    return {f["path"]: (f["status"], f["added"], f["deleted"]) for f in (block or {}).get("files", [])}


def _diff(f):
    return sc.tree_diff(f["gitRoot"], f["start"], f["end"], f["path"])


# ── A: the turn's card ──────────────────────────────────────────────────────

def test_a_turn_that_writes_its_session_worktree_by_program_gets_every_file(repo, tmp_path):
    (tmp_path / "pic.png").write_bytes(PNG)
    wt = _create(repo, "w1")
    block = _run(lambda t: _bash(t, wt, FIVE))
    assert _rows(block) == {"a.txt": ("modified", 1, 3), "b.txt": ("modified", 1, 3), "c.txt": ("modified", 1, 3),
                            "d.txt": ("modified", 1, 1), "pic.png": ("added", None, None)}
    d = next(f for f in block["files"] if f["path"] == "d.txt")
    assert "+d TWO" in _diff(d) and d["gitRoot"] == str(repo) and d["absolutePath"] == str(wt / "d.txt")


def test_the_same_turn_on_a_shared_checkout_lists_only_what_was_noted(repo, tmp_path):
    (tmp_path / "pic.png").write_bytes(PNG)
    sub = FIVE.replace("../../../pic.png", "../pic.png")
    assert _run(lambda t: _bash(t, repo, sub)) is None
    _g(repo, "checkout", "-q", "--", ".")

    def work(t):
        _bash(t, repo, sub)
        t.note({"absolutePath": str(repo / "a.txt")})
    assert set(_rows(_run(work))) == {"a.txt"}


def test_what_was_there_before_the_turn_is_not_the_turns(repo):
    wt = _create(repo, "w2")
    (wt / "a.txt").write_text("earlier commit\n")
    _commit(wt)
    (wt / "b.txt").write_text("b one\nb two\nb three\nearlier edit\n")
    for n in ("kept", "changed", "committed", "gone"):
        (wt / f"{n}.md").write_text("earlier\n")

    def work(t):
        _bash(t, wt, "echo now >> b.txt; echo now >> changed.md; rm gone.md; echo x > c.txt; "
                     "git add committed.md c.txt && git -c core.hooksPath=/dev/null commit -qm c")
    assert _rows(_run(work)) == {"b.txt": ("modified", 1, 0), "changed.md": ("modified", 1, 0),
                                 "gone.md": ("deleted", 0, 1), "c.txt": ("modified", 1, 3)}


def test_a_second_edit_of_an_already_changed_file_is_seen(repo):
    """``git status`` reads the same before and after (`` M a.txt``), HEAD too."""
    wt = _create(repo, "w3")
    (wt / "a.txt").write_text("a one\na two\nearlier\n")
    block = _run(lambda t: _bash(t, wt, "sed -i.bak s/earlier/laterer/ a.txt && rm a.txt.bak"))
    assert _rows(block) == {"a.txt": ("modified", 1, 1)}


def test_a_turn_that_only_reads_has_no_card_and_writes_no_tree(repo, monkeypatch):
    wt = _create(repo, "w4")
    (wt / "a.txt").write_text("earlier edit\n")
    (wt / "n.md").write_text("earlier\n")
    calls = []

    async def go():
        t = await _turn()
        real = tc._git
        monkeypatch.setattr(tc, "_git", lambda top, *a, **k: calls.append(a[0]) or real(top, *a, **k))
        _bash(t, wt, "cat a.txt > /dev/null; git status --porcelain > /dev/null")
        return await t.finish()
    assert asyncio.run(go()) is None
    assert calls and not {"add", "write-tree", "diff"} & set(calls), calls


@pytest.mark.parametrize("has_worktree, tool", [(False, True), (True, False)])
def test_no_worktree_or_no_tool_call_costs_no_git_at_the_turns_end(repo, monkeypatch, has_worktree, tool):
    if has_worktree:
        _create(repo, "w5")
    _create(repo, "o5", sid=OTHER)
    calls = []

    async def go():
        t = await _turn()
        monkeypatch.setattr(tc, "_git", lambda top, *a, **k: calls.append(a))
        if tool:
            t.note_tool({"type": "tool_use", "name": "Bash", "input": {"command": "ls"}})
        return await t.finish()
    assert asyncio.run(go()) is None and calls == []


def test_a_start_that_is_not_there_yet_does_not_hold_the_turns_end(repo, monkeypatch):
    """The trees still being looked for when the turn ends (a slow disk): their snapshot would
    come after the turn's first tool call, so there is nothing to wait for."""
    import threading
    gate = threading.Event()
    monkeypatch.setattr(tc, "code_roots", lambda: gate.wait(20) and [])

    async def go():
        t = TurnChanges.start(session_id=SID, turn_id=TURN, context={"_turn_sw": False})
        t.note_tool({"type": "tool_use", "name": "Bash", "input": {"command": "ls"}})
        try:
            return await asyncio.wait_for(t.finish(), 5)
        finally:
            gate.set()
            await t.ready()
    assert asyncio.run(go()) is None


def test_a_worktree_created_in_the_turn_is_whole_without_a_noted_path(repo, tmp_path):
    (tmp_path / "pic.png").write_bytes(PNG)
    ctx = {"_turn_sw": False}

    def work(t):
        wt = _create(repo, "w6")
        ctx["_turn_worktree"] = True        # run_owner_gate, on the create command
        _bash(t, wt, FIVE)
        _commit(wt)
    assert set(_rows(_run(work, ctx))) == {"a.txt", "b.txt", "c.txt", "d.txt", "pic.png"}


def test_the_gate_marks_a_session_worktree_command_also_of_a_sub_agent():
    from core.run_owner_gate import create_run_owner_gate
    line = '"$SWARM_BACKEND_BIN" py -m scripts.session_worktree create /r'
    for agent, command, marked in ((None, line, True), ("sub1", line, True), (None, "ls /r", False)):
        ctx = {"sdk_session_id": SID, "_turn_id": TURN, "_turn_sw": False, "_turn_worktree": False}
        data = {"tool_name": "Bash", "tool_input": {"command": command}, **({"agent_id": agent} if agent else {})}
        asyncio.run(create_run_owner_gate(ctx, "check")(data, "tu1", None))
        assert ctx["_turn_worktree"] is marked, (agent, command)
        assert ctx["_turn_sw"] is (marked and agent is None)


def _behind_upstream(repo, tmp_path):
    """*repo* tracks origin/main, which then gains a commit *repo*'s main does not have."""
    origin = tmp_path / "origin.git"
    subprocess.run(["git", "clone", "-q", "--bare", str(repo), str(origin)], check=True)
    _g(repo, "remote", "add", "origin", str(origin))
    _g(repo, "fetch", "-q", "origin")
    _g(repo, "branch", "-q", "--set-upstream-to=origin/main", "main")
    side = tmp_path / "side"
    subprocess.run(["git", "clone", "-q", str(origin), str(side)], check=True)
    (side / "e.txt").write_text("someone else\n")
    (side / "theirs.txt").write_text("someone else\n")
    _commit(side, "theirs")
    _g(side, "push", "-q", "origin", "main")


def test_a_rebase_onto_a_newer_upstream_is_not_the_turns_work(repo, tmp_path):
    wt = _create(repo, "w7")
    (wt / "a.txt").write_text("earlier\n")
    _commit(wt)
    _behind_upstream(repo, tmp_path)

    def work(t):
        _bash(t, wt, "git fetch -q origin && git -c core.hooksPath=/dev/null rebase -q origin/main && echo mine >> b.txt")
    block = _run(work)
    assert (wt / "theirs.txt").exists()
    assert _rows(block) == {"b.txt": ("modified", 1, 0)}


def _diverged(repo, tmp_path):
    """main has a commit its upstream lacks (another session's landing), the upstream one main
    lacks; a worktree started from main, whose turn merges the upstream in."""
    _behind_upstream(repo, tmp_path)
    (repo / "local.txt").write_text("another session\n")
    _commit(repo, "local")
    return "git fetch -q origin && git -c core.hooksPath=/dev/null merge -q -m m origin/main"


def test_a_merge_of_a_diverged_upstream_is_not_the_turns_work(repo, db, tmp_path):
    merge = _diverged(repo, tmp_path)
    wt = _create(repo, "w7b")
    (wt / "a.txt").write_text("mine\n")
    _commit(wt, "mine")
    block = _run(lambda t: _bash(t, wt, f"{merge} && echo now >> b.txt"))
    assert (wt / "theirs.txt").exists() and (wt / "local.txt").exists()
    assert _rows(block) == {"b.txt": ("modified", 1, 0)}
    [g] = sc.read(SID, db)["unmerged"]
    assert {f["path"] for f in g["files"]} == {"a.txt", "b.txt"}


def test_a_turn_that_pushes_its_own_commit_keeps_its_card(repo, db, tmp_path):
    _behind_upstream(repo, tmp_path)
    wt = _create(repo, "w7c")
    block = _run(lambda t: _bash(t, wt, "echo mine >> b.txt && git -c core.hooksPath=/dev/null commit -qam mine"
                                        " && git fetch -q origin && git -c core.hooksPath=/dev/null rebase -q origin/main"
                                        " && git push -q origin HEAD:main && echo more >> c.txt"
                                        " && git -c core.hooksPath=/dev/null commit -qam more && git push -q origin HEAD:main"))
    assert _rows(block) == {"b.txt": ("modified", 1, 0), "c.txt": ("modified", 1, 0)}
    assert sc.read(SID, db)["unmerged"] == []        # it is merged: the upstream has it


GIT = "git -c core.hooksPath=/dev/null"


def _someone_pushes(tmp_path, name):
    """A shell line: another clone pushes a commit to the upstream's main."""
    return (f"(cd {tmp_path / 'side'} && git pull -q --rebase && echo x > {name} && git add -A"
            f" && {GIT} commit -qm {name} && git push -q origin HEAD:main)")


def test_a_push_then_a_fetch_of_others_commits_keeps_the_turns_own(repo, tmp_path):
    """The fetched upstream holds the turn's commit and others' around it: only the turn's
    own are its work, whatever the order."""
    _behind_upstream(repo, tmp_path)
    wt = _create(repo, "w7f")
    sync = f"git fetch -q origin && {GIT} rebase -q origin/main"
    block = _run(lambda t: _bash(t, wt, " && ".join([
        "echo mine >> b.txt", f"{GIT} commit -qam one", sync, "git push -q origin HEAD:main",
        _someone_pushes(tmp_path, "theirs2.txt"), sync,
        "echo more >> c.txt", f"{GIT} commit -qam two", "git push -q origin HEAD:main",
        _someone_pushes(tmp_path, "theirs3.txt"), sync])))
    assert (wt / "theirs3.txt").exists()
    assert _rows(block) == {"b.txt": ("modified", 1, 0), "c.txt": ("modified", 1, 0)}


def test_another_sessions_push_from_this_machine_is_not_the_turns(repo, tmp_path):
    _behind_upstream(repo, tmp_path)
    wt, theirs = _create(repo, "w7g"), _create(repo, "o7g", sid=OTHER)

    def work(t):
        _bash(t, theirs, f"git fetch -q origin && git reset -q --hard origin/main && echo x > other.txt && git add -A"
                         f" && {GIT} commit -qm other && git push -q origin HEAD:main")
        _bash(t, wt, f"{GIT} rebase -q origin/main && echo mine >> b.txt && {GIT} commit -qam mine && git push -q origin HEAD:main")
    block = _run(work)
    assert (wt / "other.txt").exists()
    assert _rows(block) == {"b.txt": ("modified", 1, 0)}


def test_earlier_work_merged_by_hand_is_not_this_turns_but_its_own_is(repo):
    wt = _create(repo, "w7h")
    (wt / "a.txt").write_text("earlier\n")
    _commit(wt, "earlier")
    (repo / "e.txt").write_text("someone else\n")
    _commit(repo, "theirs")
    block = _run(lambda t: _bash(t, wt, f"echo now >> b.txt && {GIT} commit -qam now && {GIT} rebase -q main"
                                        f" && git -C {repo} merge -q --ff-only $(git rev-parse HEAD)"))
    assert _rows(block) == {"b.txt": ("modified", 1, 0)}


@pytest.mark.parametrize("moves, seen", [(1, True), (9, False)])
def test_a_rebase_during_the_read_is_never_half_counted(repo, db, tmp_path, monkeypatch, moves, seen):
    """HEAD moves between the look at the base and the look at the files: read again; when it
    moves each time, the tree is left off the card and said in Not merged yet."""
    wt = _create(repo, "w7d")
    (wt / "b.txt").write_text("mine\n")
    _commit(wt, "mine")
    real, left, made = tc._tree, [], []

    def moving(top, add=()):
        if top == str(wt) and left:
            left.pop()
            made.append(1)
            (repo / f"theirs{len(made)}.txt").write_text("someone else\n")
            _commit(repo, "theirs")
            _g(wt, "rebase", "-q", "--autostash", "main")
        return real(top, add)

    def work(t):
        _bash(t, wt, "echo now > c.txt")
        left.extend(range(moves))
        monkeypatch.setattr(tc, "_tree", moving)
    assert set(_rows(_run(work))) == ({"c.txt"} if seen else set())
    left[:] = range(moves)
    out = sc.read(SID, db)
    assert [{f["path"] for f in g["files"]} for g in out["unmerged"]] == ([{"b.txt", "c.txt"}] if seen else [])
    assert len(out["unmergedUnknown"]) == (0 if seen else 1)


@pytest.mark.parametrize("ends", [False, True], ids=["git still writes", "git done, HEAD not yet moved"])
def test_a_checkout_that_wrote_its_files_and_not_yet_HEAD_shows_nobody_elses(repo, db, monkeypatch, ends):
    """A rebase writes the incoming files first and moves HEAD last. Between the two, HEAD says
    nothing: other people's files must not be taken for this session's."""
    wt = _create(repo, "w7e")
    index = os.path.join(str(wt), tc._git(str(wt), "rev-parse", "--git-path", "index").strip())
    real, on = tc._tree, []

    def halfway(top, add=()):
        if top == str(wt) and on:
            (wt / "theirs.txt").write_text(f"someone else {len(on)}\n")
            on.append(1)
            if ends:
                shutil.copy2(index, index + ".new")
                os.replace(index + ".new", index)
            else:
                open(index + ".lock", "w").close()
        return real(top, [*add, "theirs.txt"] if on and top == str(wt) else add)

    def work(t):
        _bash(t, wt, "echo now > c.txt")
        on.append(1)
        monkeypatch.setattr(tc, "_tree", halfway)
    assert _run(work) is None
    out = sc.read(SID, db)
    assert out["unmerged"] == [] and len(out["unmergedUnknown"]) == 1


def test_a_start_marks_what_the_turn_ran_even_if_the_next_turn_began(repo, monkeypatch):
    """Stop finishes the turn while the next one resets the shared hook context."""
    ctx, seen = {"_turn_sw": True, "_turn_worktree": True}, []
    _create(repo, "w7e")
    monkeypatch.setattr(sl, "read_turn", lambda *a, **k: seen.append(1) or {
        "landed": [], "unverified": 0, "truncated": False, "unknown": []})
    real = tc._group
    monkeypatch.setattr(tc, "_group", lambda *a, **k: ctx.update(_turn_sw=False, _turn_worktree=False) or real(*a, **k))
    _run(lambda t: None, ctx)
    assert seen == [1]


def test_another_sessions_worktree_has_no_rows(repo, tmp_path):
    (tmp_path / "pic.png").write_bytes(PNG)
    mine, theirs = _create(repo, "w8"), _create(repo, "o8", sid=OTHER)

    def work(t):
        _bash(t, theirs, FIVE)
        _bash(t, mine, "echo mine > e.txt")
    assert set(_rows(_run(work))) == {"e.txt"}


def test_bookkeeping_and_ignored_files_are_left_off(repo):
    wt = _create(repo, "w9")
    block = _run(lambda t: _bash(t, wt, "mkdir -p build .context && echo x > build/o && echo x > .context/M.md && echo x > n.txt"))
    assert set(_rows(block)) == {"n.txt"}


def test_a_flood_of_new_files_is_capped_and_counted(repo, monkeypatch):
    monkeypatch.setattr(tc, "MAX_NEW_FILES", 10)
    wt = _create(repo, "w10")
    (wt / "old.md").write_text("earlier\n")
    added = []
    real = tc._tree
    monkeypatch.setattr(tc, "_tree", lambda top, add=(): added.append(list(add)) or real(top, add))
    block = _run(lambda t: _bash(t, wt, "echo x > a.txt; for i in $(seq 100); do echo $i > n$i.txt; done"))
    assert len(block["files"]) == tc.MAX_FILES and "old.md" not in _rows(block)
    assert len(block["files"]) + block["omitted"] == 101
    assert len(added[-1]) <= tc.MAX_FILES + 1        # what is only counted is not read


def test_a_file_too_large_to_read_is_a_row_without_a_diff(repo, db, monkeypatch):
    monkeypatch.setattr(tc, "MAX_NEW_BYTES", 100)
    wt = _create(repo, "w12")
    block = _run(lambda t: _bash(t, wt, "head -c 500 /dev/zero > film.mp4"))
    [f] = block["files"]
    assert (f["path"], f["status"], f["added"], f["diffable"], f["binary"]) == ("film.mp4", "added", None, False, False)
    assert "omitted" not in block
    [g] = sc.read(SID, db)["unmerged"]
    assert [(f["path"], f["uncommitted"]) for f in g["files"]] == [("film.mp4", True)] and g["omitted"] == 0


def test_a_tracked_file_taken_out_of_git_is_one_row(repo, db, monkeypatch):
    monkeypatch.setattr(tc, "MAX_NEW_BYTES", 10)
    wt = _create(repo, "w14")
    block = _run(lambda t: _bash(t, wt, "git rm -q --cached a.txt"))
    assert [(f["path"], f["status"], f["diffable"]) for f in block["files"]] == [("a.txt", "modified", False)]


def test_files_that_become_ignored_are_not_deleted(repo):
    wt = _create(repo, "w15")
    for n in ("one.log", "two.log"):
        (wt / n).write_text("earlier\n")
    block = _run(lambda t: _bash(t, wt, "echo '*.log' >> .gitignore; rm two.log"))
    assert _rows(block) == {".gitignore": ("modified", 1, 0), "two.log": ("deleted", 0, 1)}


def test_a_noted_file_of_a_submodule_costs_no_call_per_file(repo, monkeypatch):
    wt = _create(repo, "w16")
    sub = wt / "sub"
    subprocess.run(["git", "init", "-q", str(sub)], check=True)
    (sub / "s.txt").write_text("s\n")
    _commit(sub)
    _commit(wt, "a repository inside")               # a gitlink
    for i in range(50):
        (wt / f"n{i}.txt").write_text("earlier\n")
    calls, real = [], tc._git

    def work(t):
        _bash(t, wt, "echo now > a.txt; echo x > sub/s.txt")
        t.note({"absolutePath": str(sub / "s.txt")})
        monkeypatch.setattr(tc, "_git", lambda top, *a, **k: calls.append(a[0]) or real(top, *a, **k))
    assert set(_rows(_run(work))) == {"a.txt"} and calls.count("add") <= 3


def test_a_file_that_vanishes_during_the_read_costs_no_call_per_file(repo, monkeypatch):
    wt = _create(repo, "w13")
    names = [f"n{i}.txt" for i in range(50)]
    for n in names:
        (wt / n).write_text(n)
    real, calls = tc._git, []

    def git(top, *a, **k):
        if a[:2] == ("add", "--ignore-errors") and (wt / "n7.txt").exists():
            (wt / "n7.txt").unlink()
        calls.append(a)
        return real(top, *a, **k)
    monkeypatch.setattr(tc, "_git", git)
    tree = tc._tree(str(wt), add=names)
    assert len(calls) < 8
    listed = _g(wt, "ls-tree", "--name-only", tree).split()
    assert "n7.txt" not in listed and "n8.txt" in listed


def test_a_worktree_removed_during_the_turn_is_no_error(repo):
    wt = _create(repo, "w11")

    def work(t):
        _bash(t, repo, f"git worktree remove --force {wt}")
    assert _run(work) is None


# ── B: Not merged yet ───────────────────────────────────────────────────────

def _two_ahead(repo, name="u1", sid=SID):
    wt = _create(repo, name, sid=sid)
    (wt / "a.txt").write_text("a one\na TWO\na three\n")
    _commit(wt, "feat: first")
    (wt / "new.md").write_text("new\n")
    _commit(wt, "docs: second")
    (wt / "b.txt").write_text("b one\nb two\nb three\nopen\n")
    return wt


def test_commits_ahead_and_uncommitted_files_are_listed_with_diffs_and_nothing_is_kept(repo, db):
    wt = _two_ahead(repo)
    (wt / "draft.md").write_text("draft\n")
    for _ in range(2):
        out = sc.read(SID, db)
        [g] = out["unmerged"]
        assert (g["branch"], g["dest"], g["count"], g["repo"]) == (f"session/{asi.session_key(SID)}-u1", "main", 2, "repo")
        assert [s["subject"] for s in g["subjects"]] == ["docs: second", "feat: first"]
        assert {f["path"]: f["uncommitted"] for f in g["files"]} == {
            "a.txt": False, "new.md": False, "b.txt": True, "draft.md": True}
        files = {f["path"]: f for f in g["files"]}
        assert "+a TWO" in _diff(files["a.txt"]) and "+open" in _diff(files["b.txt"]) and "+draft" in _diff(files["draft.md"])
        assert files["a.txt"]["absolutePath"] == str(wt / "a.txt")
        assert out["unmergedUnknown"] == [] and out["landed"] == [] and out["turns"] == []
        sc.clear_cache()                     # an app restart: only git is left
    (wt / "b.txt").write_text("b one\nb two\nb three\nopen\nmore\n")
    [g] = sc.read(SID, db)["unmerged"]       # read again, not remembered
    assert next(f for f in g["files"] if f["path"] == "b.txt")["added"] == 2


def test_after_the_landing_the_work_stands_once_under_it(repo, db):
    wt = _two_ahead(repo)
    _commit(wt, "chore: third")
    assert len(sc.read(SID, db)["unmerged"]) == 1
    assert sw.land(str(wt))["landed"]
    out = sc.read(SID, db)
    assert out["unmerged"] == []
    [land] = out["landed"]
    assert land["count"] == 3 and {f["path"] for f in land["files"]} == {"a.txt", "new.md", "b.txt"}
    (wt / "c.txt").write_text("next\n")      # work goes on in the same worktree
    [g] = sc.read(SID, db)["unmerged"]
    assert g["count"] == 0 and [f["path"] for f in g["files"]] == ["c.txt"]


def test_work_merged_as_a_squash_is_not_listed(repo, db):
    wt = _two_ahead(repo)
    _commit(wt, "chore: third")
    _g(repo, "merge", "-q", "--squash", _g(wt, "rev-parse", "HEAD"))
    _g(repo, "commit", "-qm", "squash")
    (repo / "e.txt").write_text("someone else\n")
    _commit(repo, "later")
    assert sc.read(SID, db)["unmerged"] == []


def test_another_sessions_worktree_and_a_clean_one_are_not_listed(repo, db):
    _two_ahead(repo, "o1", sid=OTHER)
    _create(repo, "clean")
    inner = _create(repo, "inner") / "sub"          # a repository of its own inside: not this one's
    subprocess.run(["git", "init", "-q", str(inner)], check=True)
    out = sc.read(SID, db)
    assert out["unmerged"] == [] and out["unmergedUnknown"] == []


def test_the_upstreams_commits_are_not_the_branchs(repo, db, tmp_path):
    """The main checkout is behind its upstream; the branch sits on the upstream's tip."""
    _behind_upstream(repo, tmp_path)
    _g(repo, "fetch", "-q", "origin")
    wt = _create(repo, "u2")
    _g(wt, "reset", "-q", "--hard", "origin/main")
    (wt / "a.txt").write_text("mine\n")
    _commit(wt, "mine")
    [g] = sc.read(SID, db)["unmerged"]
    assert g["count"] == 1 and [f["path"] for f in g["files"]] == ["a.txt"]


def test_a_tree_that_cannot_be_read_is_said_and_the_rest_still_comes(repo, db, monkeypatch):
    _two_ahead(repo, "u3")
    bad = _two_ahead(repo, "u4")
    real = tc._state
    monkeypatch.setattr(tc, "_state", lambda top: (_ for _ in ()).throw(RuntimeError("x"))
                        if top == str(bad) else real(top))
    out = sc.read(SID, db)
    assert [g["branch"].rsplit("-", 1)[1] for g in out["unmerged"]] == ["u3"]
    assert out["unmergedUnknown"] == [{"repo": "repo", "branch": f"session/{asi.session_key(SID)}-u4",
                                       "reason": "unreadable"}]


def test_the_landed_judgment_is_made_once_per_commit(repo, tmp_path, monkeypatch):
    _behind_upstream(repo, tmp_path)
    _g(repo, "pull", "-q", "--ff-only")
    wt = _two_ahead(repo, "u5")
    asked = []
    monkeypatch.setattr(sw, "landed", lambda main, tip, base: asked.append(base))
    assert sw.landed_on(repo, _g(wt, "rev-parse", "HEAD"), "refs/heads/main") is None
    assert asked == [_g(repo, "rev-parse", "main")]


def test_the_budget_holds_inside_a_worktree_too(repo, db, monkeypatch):
    _two_ahead(repo, "u6")
    real = tc._state
    monkeypatch.setattr(sc, "UNMERGED_BUDGET_S", 0.5)
    monkeypatch.setattr(tc, "_state", lambda top: time.sleep(0.6) or real(top))
    out = sc.read(SID, db)
    assert out["unmerged"] == [] and [u["reason"] for u in out["unmergedUnknown"]] == ["timeout"]


def test_reading_leaves_the_worktree_and_its_index_alone(repo, db):
    wt = _two_ahead(repo)
    (wt / "draft.md").write_text("draft\n")
    index = Path(_g(wt, "rev-parse", "--path-format=absolute", "--git-path", "index"))
    status = _g(wt, "status", "--porcelain")
    before = index.read_bytes()
    assert sc.read(SID, db)["unmerged"]
    assert index.read_bytes() == before and _g(wt, "status", "--porcelain") == status
