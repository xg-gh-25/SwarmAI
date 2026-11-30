"""core/work_write_record: the record of what agent calls wrote into Pollinate work folders.

What is tested (real hooks, real files in tmp_path, real shell for Bash):
- a Write / Edit of a work's source file appends one entry (session, tool, file, before and
  after hashes) and keeps both contents as blobs; the record folder ignores itself in git;
- a Bash redirect, a ``sed -i`` / ``perl -pi`` naming the file, and a glob naming it are
  recorded; a command that only names the work folder (work.py cut --dir D) is not;
- nothing is recorded outside a work folder, for dot paths, out/ and review/, or when the
  content did not change;
- the hooks never deny or add context, and fail open when the record cannot be written;
- the file work runs on the hook's own pool, and the newest entries are kept with their
  blobs when the log is compacted.
"""
from __future__ import annotations

import asyncio
import json
import subprocess
import sys
from pathlib import Path

import pytest

from core import work_write_record as wwr

SID = "sess-hook-1"


@pytest.fixture
def work(tmp_path):
    d = tmp_path / "deck"
    (d / "src").mkdir(parents=True)
    (d / "work.json").write_text(json.dumps({"schema": 1, "kind": "deck", "src": "src/deck.html"}),
                                 encoding="utf-8")
    (d / "src" / "deck.html").write_text("<section>one</section>\n", encoding="utf-8")
    (d / "src" / "shared.css").write_text("body{}\n", encoding="utf-8")
    return d


_n = [0]


def call(tool, tool_input, cwd, do, sid=SID, event="PostToolUse"):
    pre, post = wwr.create_work_write_hooks({"sdk_session_id": sid})
    post_fn = post if event == "PostToolUse" else post.for_event(event)
    _n[0] += 1
    use_id = f"toolu_{_n[0]}"
    data = {"tool_name": tool, "tool_input": tool_input, "cwd": str(cwd)}

    async def go():
        r1 = await pre(data, use_id, None)
        do()
        r2 = await post_fn(data, use_id, None)
        return r1, r2

    return asyncio.run(go())


def entries(d: Path) -> list:
    log = d / wwr.RECORD_DIR / wwr.LOG
    if not log.is_file():
        return []
    return [json.loads(x) for x in log.read_text(encoding="utf-8").splitlines() if x.strip()]


def bash(command, cwd, event="PostToolUse", check=True):
    return call("Bash", {"command": command}, cwd,
                lambda: subprocess.run(["bash", "-c", command], cwd=cwd, check=check), event=event)


def test_write_records_before_and_after_with_blobs(work):
    f = work / "src" / "deck.html"
    r = call("Write", {"file_path": str(f), "content": "<section>two</section>\n"}, work,
             lambda: f.write_text("<section>two</section>\n", encoding="utf-8"))
    assert r == ({}, {})
    [e] = entries(work)
    assert e["v"] == 1 and e["session"] == SID and e["tool"] == "Write" and e["file"] == "src/deck.html"
    blobs = work / wwr.RECORD_DIR / wwr.BLOBS
    assert (blobs / e["before"]).read_text(encoding="utf-8") == "<section>one</section>\n"
    assert (blobs / e["after"]).read_text(encoding="utf-8") == "<section>two</section>\n"
    assert e["before_kept"] and e["after_kept"]
    assert (work / wwr.RECORD_DIR / ".gitignore").read_text(encoding="utf-8") == "*\n"


def test_edit_of_a_relative_path_and_a_new_file(work):
    f = work / "src" / "new.css"
    call("Edit", {"file_path": "src/new.css"}, work, lambda: f.write_text("x{}", encoding="utf-8"))
    [e] = entries(work)
    assert e["file"] == "src/new.css" and e["before"] is None and e["after"]


@pytest.mark.parametrize("command", [
    "echo '<section>x</section>' > src/deck.html",
    # GNU sed takes ``-i`` alone, BSD sed (macOS) needs the empty backup suffix: each
    # platform runs the form its users write
    "sed -i '' 's/one/two/' src/deck.html" if sys.platform == "darwin"
    else "sed -i 's/one/two/' src/deck.html",
    "perl -pi -e 's/one/two/' src/deck.html",
    "perl -pi -e 's/one/two/' src/*.html",
    "python3 -c \"open('src/deck.html','a').write('more')\"",
])
def test_bash_naming_the_file_is_recorded(work, command):
    r = bash(command, work)
    assert r == ({}, {})
    [e] = entries(work)
    assert e["tool"] == "Bash" and e["file"] == "src/deck.html"


def test_failing_bash_that_wrote_is_recorded(work):
    bash("echo hi >> src/shared.css; false", work, event="PostToolUseFailure", check=False)
    [e] = entries(work)
    assert e["file"] == "src/shared.css"


def test_bash_naming_only_the_work_folder_is_not_recorded(work, tmp_path):
    f = work / "src" / "deck.html"
    # the command names the folder, and the file changes while it runs (a person's save
    # during a render): not the command's write
    call("Bash", {"command": f"python3 work.py cut --dir {work}"}, tmp_path,
         lambda: f.write_text("person", encoding="utf-8"))
    assert entries(work) == []


def test_hook_records_nothing_outside_a_work(tmp_path, work):
    plain = tmp_path / "plain"
    plain.mkdir()
    f = plain / "notes.html"
    f.write_text("a", encoding="utf-8")
    assert call("Write", {"file_path": str(f)}, plain, lambda: f.write_text("b", encoding="utf-8")) == ({}, {})
    assert not (plain / wwr.RECORD_DIR).exists()
    for rel in ("out/deck.html", "review/sheet.html", ".pollinate-draft/deck.html", ".versions/v1/x"):
        g = work / rel
        g.parent.mkdir(parents=True, exist_ok=True)
        call("Write", {"file_path": str(g)}, work, lambda g=g: g.write_text("z", encoding="utf-8"))
    src = work / "src" / "deck.html"
    call("Edit", {"file_path": str(src)}, work, lambda: None)          # nothing changed
    assert entries(work) == []


def test_not_a_work_without_a_schema_1_work_json(tmp_path):
    d = tmp_path / "other"
    d.mkdir()
    (d / "work.json").write_text('{"name": "something else"}', encoding="utf-8")
    f = d / "a.html"
    call("Write", {"file_path": str(f)}, d, lambda: f.write_text("x", encoding="utf-8"))
    assert not (d / wwr.RECORD_DIR).exists()


def test_hook_fails_open_when_record_unwritable(work):
    (work / wwr.RECORD_DIR).write_text("not a folder", encoding="utf-8")
    f = work / "src" / "deck.html"
    r = call("Write", {"file_path": str(f)}, work, lambda: f.write_text("two", encoding="utf-8"))
    assert r == ({}, {})
    assert f.read_text(encoding="utf-8") == "two"


def test_hook_fails_open_when_the_folder_is_read_only(work):
    rdir = work / wwr.RECORD_DIR
    rdir.mkdir()
    rdir.chmod(0o500)
    try:
        f = work / "src" / "deck.html"
        r = call("Write", {"file_path": str(f)}, work, lambda: f.write_text("two", encoding="utf-8"))
        assert r == ({}, {})
    finally:
        rdir.chmod(0o700)


def test_symlinked_record_folder_is_never_written(work, tmp_path):
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    (work / wwr.RECORD_DIR).symlink_to(elsewhere)
    f = work / "src" / "deck.html"
    call("Write", {"file_path": str(f)}, work, lambda: f.write_text("two", encoding="utf-8"))
    assert list(elsewhere.iterdir()) == []


def test_file_work_runs_on_the_hooks_own_pool(work, monkeypatch):
    from core import executors
    pools = []
    real = executors.run_in

    async def spy(name, fn, *args):
        pools.append(name)
        return await real(name, fn, *args)

    monkeypatch.setattr(executors, "run_in", spy)
    f = work / "src" / "deck.html"
    call("Write", {"file_path": str(f)}, work, lambda: f.write_text("two", encoding="utf-8"))
    assert pools and set(pools) == {wwr.POOL}
    assert executors._POOL_SPECS[wwr.POOL] == 2


def test_compaction_keeps_the_newest_entries_and_their_blobs(work, monkeypatch):
    monkeypatch.setattr(wwr, "KEEP_ENTRIES", 2)
    monkeypatch.setattr(wwr, "COMPACT_AT", 3)
    f = work / "src" / "deck.html"
    for i in range(4):
        call("Write", {"file_path": str(f)}, work, lambda i=i: f.write_text(f"v{i}", encoding="utf-8"))
    es = entries(work)
    assert len(es) == 2
    named = {x for e in es for x in (e["before"], e["after"])}
    assert set(p.name for p in (work / wwr.RECORD_DIR / wwr.BLOBS).iterdir()) == named


def test_build_hooks_registers_the_record(monkeypatch):
    """The hooks are in the session's roster on their own matcher group."""
    from core import hook_builder
    from core.permission_manager import permission_manager
    seen = []
    original = hook_builder.HookRegistry.register

    def spy(self, event, hook, name, matcher=None, no_timeout=False):
        seen.append((event, name, matcher, no_timeout))
        return original(self, event, hook, name, matcher=matcher, no_timeout=no_timeout)

    monkeypatch.setattr(hook_builder.HookRegistry, "register", spy)
    asyncio.run(hook_builder.build_hooks(
        agent_config={"id": "default"}, enable_skills=False, enable_mcp=False,
        resume_session_id="native-sess", session_context={"sdk_session_id": "native-sess"},
        permission_manager=permission_manager))
    mine = {(e, n, m, t) for e, n, m, t in seen if n.startswith("work_write_record")}
    assert mine == {("PreToolUse", "work_write_record_pre", wwr.MATCHER, False),
                    ("PostToolUse", "work_write_record", wwr.MATCHER, False),
                    ("PostToolUseFailure", "work_write_record_failure", wwr.MATCHER, False)}
    others = {m for e, n, m, t in seen if not n.startswith("work_write_record")}
    assert wwr.MATCHER not in others


# ── review round 1 ─────────────────────────────────────────────────────────

def test_a_call_that_waited_is_marked_unsure(work, monkeypatch):
    """PreToolUse runs before an approval wait: a long gap between the before-read and
    the after-read may hold a person's save, so the entry says so."""
    monkeypatch.setattr(wwr, "UNSURE_AFTER_S", 0.0)
    f = work / "src" / "deck.html"
    call("Write", {"file_path": str(f)}, work, lambda: f.write_text("two", encoding="utf-8"))
    [e] = entries(work)
    assert e["unsure"] is True and "waited_s" in e


def test_a_quick_call_is_not_unsure(work):
    f = work / "src" / "deck.html"
    call("Write", {"file_path": str(f)}, work, lambda: f.write_text("two", encoding="utf-8"))
    [e] = entries(work)
    assert "unsure" not in e


def test_blobs_are_written_under_the_lock(work, monkeypatch):
    import utils.file_lock as fl
    held = {"on": False, "seen": []}
    real_lock, real_unlock, real_blob = fl.flock_exclusive, fl.flock_unlock, wwr._write_blob

    def lock(fd):
        real_lock(fd)
        held["on"] = True

    def unlock(fd):
        held["on"] = False
        real_unlock(fd)

    def blob(*a):
        held["seen"].append(held["on"])
        return real_blob(*a)

    monkeypatch.setattr(fl, "flock_exclusive", lock)
    monkeypatch.setattr(fl, "flock_unlock", unlock)
    monkeypatch.setattr(wwr, "_write_blob", blob)
    f = work / "src" / "deck.html"
    call("Write", {"file_path": str(f)}, work, lambda: f.write_text("two", encoding="utf-8"))
    assert held["seen"] and all(held["seen"])


@pytest.mark.parametrize("name", [wwr.LOG, ".lock", ".gitignore"])
def test_no_write_through_a_symlink_in_the_record_folder(work, tmp_path, name):
    victim = tmp_path / "victim.txt"
    victim.write_text("keep\n", encoding="utf-8")
    rdir = work / wwr.RECORD_DIR
    (rdir / wwr.BLOBS).mkdir(parents=True)
    if name != ".gitignore":
        (rdir / ".gitignore").write_text("*\n", encoding="utf-8")
    (rdir / name).symlink_to(victim)
    f = work / "src" / "deck.html"
    r = call("Write", {"file_path": str(f)}, work, lambda: f.write_text("two", encoding="utf-8"))
    assert r == ({}, {})
    assert victim.read_text(encoding="utf-8") == "keep\n"


def test_a_dangling_gitignore_link_creates_nothing(work, tmp_path):
    target = tmp_path / "made-by-link"
    rdir = work / wwr.RECORD_DIR
    (rdir / wwr.BLOBS).mkdir(parents=True)
    (rdir / ".gitignore").symlink_to(target)
    f = work / "src" / "deck.html"
    call("Write", {"file_path": str(f)}, work, lambda: f.write_text("two", encoding="utf-8"))
    assert not target.exists()


def test_a_broad_glob_outside_any_work_is_never_expanded(work, monkeypatch):
    import glob as globmod
    expanded = []
    real = globmod.iglob

    def spy(pattern, *a, **k):
        expanded.append(pattern)
        return real(pattern, *a, **k)

    monkeypatch.setattr(globmod, "iglob", spy)
    assert wwr.bash_paths("ls /*/*/*/* | wc -l", str(work)) == []
    assert expanded == []
    assert str((work / "src" / "deck.html").resolve()) in wwr.bash_paths(
        "perl -pi -e 's/a/b/' src/*.html", str(work))
    assert expanded == [str((work / "src").resolve()) + "/*.html"]
