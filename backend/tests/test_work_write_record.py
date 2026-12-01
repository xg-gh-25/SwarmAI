"""core/work_write_record: the record of what agent calls wrote into Pollinate work folders.

What is tested (real hooks, real files in tmp_path, real shell for Bash):
- a Write / Edit of a work's source file appends one entry (session, tool, file, before and
  after hashes) and keeps both contents as blobs; the record folder ignores itself in git;
- a Bash redirect, a ``sed -i`` / ``perl -pi`` naming the file, and a glob naming it are
  recorded; so is a write the command does not name (a shell variable, a script that
  builds or holds the path, a move), found by comparing the source's content: the call
  runs in the work, names a path in it, or the session met the work and it is open;
- nothing is recorded outside a work folder, for dot paths, out/ and review/, or when the
  content did not change;
- the hooks never deny or add context, and fail open when the record cannot be written;
- the file work runs on the hook's own pool, and the newest entries are kept with their
  blobs when the log is compacted.
"""
from __future__ import annotations

import asyncio
import json
import os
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


def test_a_change_during_a_call_naming_the_work_folder_is_the_calls(work, tmp_path, monkeypatch):
    """Content is compared, the command is not read: a call that names the work folder
    (work.py cut --dir D) is snapshotted, and what changed in src/ while it ran is
    recorded as its write. A person's save in that window cannot be told apart, so a call
    that ran long marks the entry unsure (work.py then asks instead of putting it back)."""
    f = work / "src" / "deck.html"
    call("Bash", {"command": f"python3 work.py cut --dir {work}"}, tmp_path,
         lambda: f.write_text("changed", encoding="utf-8"))
    [e] = entries(work)
    assert e["file"] == "src/deck.html" and "unsure" not in e
    monkeypatch.setattr(wwr, "UNSURE_UNNAMED_S", 0.0)     # a render takes seconds
    call("Bash", {"command": f"python3 work.py render --dir {work}"}, tmp_path,
         lambda: f.write_text("changed again", encoding="utf-8"))
    assert entries(work)[-1]["unsure"] is True


def test_an_unnamed_write_is_unsure_sooner_than_a_named_one(work, tmp_path, monkeypatch):
    """A file the command names keeps the long window; one seen by content only is unsure
    after UNSURE_UNNAMED_S, so cut asks the person instead of putting it back."""
    monkeypatch.setattr(wwr, "UNSURE_UNNAMED_S", 0.0)
    sed = "sed -i ''" if sys.platform == "darwin" else "sed -i"
    bash(f"{sed} 's/one/two/' src/deck.html", work)
    bash(f"D={work}; {sed} 's/two/three/' $D/src/deck.html", tmp_path)
    named, unnamed = entries(work)
    assert "unsure" not in named and unnamed["unsure"] is True


def test_an_edit_of_the_draft_does_not_take_a_persons_save(work):
    """Write and Edit change only the file they name: the person saving src/ while the
    agent edits its draft is not recorded."""
    draft = work / ".pollinate-draft" / "deck.html"
    draft.parent.mkdir()
    draft.write_text("<section>one</section>\n", encoding="utf-8")
    src = work / "src" / "deck.html"

    def both():
        draft.write_text("<section>draft</section>\n", encoding="utf-8")
        src.write_text("<section>the person</section>\n", encoding="utf-8")
    call("Edit", {"file_path": str(draft)}, work, both)
    assert entries(work) == []


def test_a_walk_stopped_at_a_bound_takes_no_file_as_new(work, tmp_path, monkeypatch):
    """A file the walk did not reach before the call must not look made by it: here the
    bound is one file, and removing deck.html brings shared.css into the second walk."""
    monkeypatch.setattr(wwr, "MAX_TREE_FILES", 1)
    bash(f"D={work}/src; rm $D/deck.html", tmp_path)
    [e] = entries(work)
    assert e["file"] == "src/deck.html" and e["after"] is None


def test_a_snapshot_over_its_time_budget_takes_no_file_as_new(work, tmp_path, monkeypatch):
    monkeypatch.setattr(wwr, "SNAPSHOT_BUDGET_S", -1.0)     # no file read before the call
    bash("D=src; echo x >> $D/deck.html", work)
    assert entries(work) == []


def test_at_most_max_works_per_call(work, tmp_path, monkeypatch):
    other = tmp_path / "other"
    (other / "src").mkdir(parents=True)
    (other / "work.json").write_text((work / "work.json").read_text(encoding="utf-8"), encoding="utf-8")
    (other / "src" / "deck.html").write_text("<section>o</section>\n", encoding="utf-8")
    monkeypatch.setattr(wwr, "MAX_WORKS_PER_CALL", 1)
    bash(f"A={work}; B={other}; echo x >> $A/src/deck.html; echo y >> $B/src/deck.html", tmp_path)
    assert [e["file"] for e in entries(work)] == ["src/deck.html"] and entries(other) == []


# ── content, not the command (writes the path parser never saw) ────────────

def test_bash_write_through_a_variable_is_recorded(work, tmp_path):
    """The trial's agent: D=/path; sed -i ... $D/src/deck.html, run from elsewhere."""
    sed = "sed -i ''" if sys.platform == "darwin" else "sed -i"
    bash(f"D={work}; {sed} 's/one/two/' $D/src/deck.html", tmp_path)
    [e] = entries(work)
    assert e["tool"] == "Bash" and e["file"] == "src/deck.html"
    blobs = work / wwr.RECORD_DIR / wwr.BLOBS
    assert (blobs / e["before"]).read_text(encoding="utf-8") == "<section>one</section>\n"
    assert (blobs / e["after"]).read_text(encoding="utf-8") == "<section>two</section>\n"


def test_a_script_run_inside_the_work_is_recorded(work):
    """A script that builds the path at run time, run from the work folder."""
    (work / "gen.py").write_text("import pathlib\np = pathlib.Path('s' + 'rc') / ('deck' + '.html')\n"
                                 "p.write_text('<section>built</section>')\n", encoding="utf-8")
    bash("python3 gen.py", work)
    assert [e["file"] for e in entries(work)] == ["src/deck.html"]


def test_files_made_and_removed_through_a_variable_are_recorded(work, tmp_path):
    bash(f"D={work}/src; mv $D/shared.css $D/theme.css", tmp_path)
    got = {e["file"]: e for e in entries(work)}
    assert set(got) == {"src/shared.css", "src/theme.css"}
    assert got["src/shared.css"]["after"] is None and got["src/theme.css"]["before"] is None


def _session_hooks():
    pre, post = wwr.create_work_write_hooks({"sdk_session_id": SID})

    def one(tool, tool_input, cwd, do):
        _n[0] += 1
        use_id = f"toolu_{_n[0]}"
        data = {"tool_name": tool, "tool_input": tool_input, "cwd": str(cwd)}

        async def go():
            await pre(data, use_id, None)
            do()
            await post(data, use_id, None)
        asyncio.run(go())
    return one


def test_a_work_the_session_met_is_watched_open_or_not(work, tmp_path):
    """A script that holds the path, run far from the work: seen once the session met the
    work (here: work.py list --dir W), whether or not a revision is open (the third trial's
    script wrote slide 2 with no revision open and open stored it as the person's edit)."""
    one = _session_hooks()
    script = tmp_path / "edit.py"
    script.write_text(f"open({str(work / 'src' / 'deck.html')!r}, 'a').write('x')\n", encoding="utf-8")
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    run_script = lambda: subprocess.run([sys.executable, str(script)], check=True)  # noqa: E731
    one("Bash", {"command": f"python3 work.py list --dir {work}"}, elsewhere, lambda: None)
    one("Bash", {"command": "python3 ../edit.py"}, elsewhere, run_script)
    [e] = entries(work)                   # no revision open, the call names nothing of it
    assert e["file"] == "src/deck.html" and "unmet" not in e and "unsure" not in e
    wj = json.loads((work / "work.json").read_text(encoding="utf-8"))
    (work / "work.json").write_text(json.dumps(dict(wj, open={"scope": []})), encoding="utf-8")
    one("Bash", {"command": "python3 ../edit.py"}, elsewhere, run_script)
    assert [e["file"] for e in entries(work)] == ["src/deck.html", "src/deck.html"]


def test_a_call_far_from_any_work_reads_no_file(work, tmp_path, monkeypatch):
    reads = []
    real = wwr._read
    monkeypatch.setattr(wwr, "_read", lambda p, b: reads.append(p) or real(p, b))
    plain = tmp_path / "plain"
    plain.mkdir()
    bash("echo hi > notes.txt", plain)
    assert reads == [] and entries(work) == []


def test_an_unchanged_file_is_not_read_again(work, monkeypatch):
    """The hashes are kept with the file's stat: a source file the call did not touch is
    stat-ed, not read, once its last change is old enough to trust the stat."""
    monkeypatch.setattr(wwr, "RACY_NS", 0)
    bash("true", work)                    # first sight: read once
    reads = []
    real = wwr._read
    monkeypatch.setattr(wwr, "_read", lambda p, b: reads.append(p) or real(p, b))
    bash("true", work)
    assert reads == [] and entries(work) == []
    bash("echo more >> src/shared.css", work)
    assert reads == [str(work / "src" / "shared.css")]
    assert [e["file"] for e in entries(work)] == ["src/shared.css"]


def test_a_same_size_rewrite_in_the_same_clock_tick_is_seen(work):
    """File times come from a coarse clock: a rewrite of the same size right after the
    snapshot leaves the stat as it was, so a file changed just before is compared by
    content (the racy window), never trusted by its stat."""
    f = work / "src" / "deck.html"
    call("Bash", {"command": "true"}, work,
         lambda: f.write_text("<section>two</section>\n", encoding="utf-8"))   # same size, at once
    [e] = entries(work)
    assert e["file"] == "src/deck.html"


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


# ── registered works: a write the command never names ─────────────────────

def _register(ws: Path, *works: Path, monkeypatch=None) -> None:
    reg = ws / ".pollinate" / "works.json"
    reg.parent.mkdir(parents=True, exist_ok=True)
    reg.write_text(json.dumps({"schema": 1, "works": [
        {"path": str(w), "kind": "deck", "title": w.name, "updated": f"2026-12-01T10:0{i}:00"}
        for i, w in enumerate(works)]}), encoding="utf-8")


def _registry_script(tmp_path: Path) -> Path:
    """A script that finds the work through the registry: no path of the work in the command."""
    script = tmp_path / "bin" / "touch_deck.py"
    script.parent.mkdir(exist_ok=True)
    script.write_text(
        "import json, os, pathlib\n"
        "reg = pathlib.Path(os.environ['SWARM_WORKSPACE']) / '.pollinate' / 'works.json'\n"
        "w = pathlib.Path(json.loads(reg.read_text())['works'][0]['path'])\n"
        "(w / 'src' / 'deck.html').write_text('<section>by script</section>\\n')\n", encoding="utf-8")
    return script


def test_a_change_in_an_unmet_registered_work_is_unsure(work, tmp_path, monkeypatch):
    """A registered work the call neither names, runs in nor met: its change is recorded, and
    unsure (a person's save there during an unrelated call looks the same), so work.py asks."""
    ws = tmp_path / "ws"
    monkeypatch.setenv("SWARM_WORKSPACE", str(ws))
    _register(ws, work)
    script = _registry_script(tmp_path)
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    call("Bash", {"command": "python3 ../bin/touch_deck.py"}, elsewhere,
         lambda: subprocess.run([sys.executable, str(script)], check=True), sid="sess-fresh")
    [e] = entries(work)
    assert e["file"] == "src/deck.html" and e["unsure"] is True and e["unmet"] is True
    assert e["before_kept"] is False          # only hashed: an unsure entry is never taken apart


def test_an_unregistered_work_far_from_the_call_is_not_read(work, tmp_path, monkeypatch):
    ws = tmp_path / "ws"
    monkeypatch.setenv("SWARM_WORKSPACE", str(ws))
    other = tmp_path / "other"
    (other / "src").mkdir(parents=True)
    (other / "work.json").write_text((work / "work.json").read_text(encoding="utf-8"), encoding="utf-8")
    (other / "src" / "deck.html").write_text("<section>o</section>\n", encoding="utf-8")
    _register(ws, other)
    reads = []
    real = wwr._read
    monkeypatch.setattr(wwr, "_read", lambda p, b: reads.append(p) or real(p, b))
    plain = tmp_path / "plain"
    plain.mkdir()
    bash("echo hi > notes.txt", plain)
    assert not any(str(work) in r for r in reads)
    assert any(str(other) in r for r in reads)            # the registered one is hashed


def test_an_invalid_registry_adds_no_work(work, tmp_path, monkeypatch):
    ws = tmp_path / "ws"
    monkeypatch.setenv("SWARM_WORKSPACE", str(ws))
    (ws / ".pollinate").mkdir(parents=True)
    (ws / ".pollinate" / "works.json").write_text("{not json", encoding="utf-8")
    assert wwr.registry_works() == []
    (ws / ".pollinate" / "works.json").write_text(json.dumps({"works": [{"path": "relative/deck"},
                                                                         {"path": str(tmp_path / "gone")},
                                                                         {"path": str(work)}]}), encoding="utf-8")
    assert wwr.registry_works() == [str(work.resolve())]
    # the call is recorded as before
    bash("echo x >> src/deck.html", work)
    assert [e["file"] for e in entries(work)] == ["src/deck.html"]


def test_at_most_max_registered_works_newest_first(work, tmp_path, monkeypatch):
    ws = tmp_path / "ws"
    monkeypatch.setenv("SWARM_WORKSPACE", str(ws))
    others = []
    for i in range(3):
        o = tmp_path / f"w{i}"
        (o / "src").mkdir(parents=True)
        (o / "work.json").write_text((work / "work.json").read_text(encoding="utf-8"), encoding="utf-8")
        others.append(o)
    _register(ws, *others)
    monkeypatch.setattr(wwr, "MAX_REGISTERED_WORKS", 2)
    assert wwr.registry_works() == [str(others[2].resolve()), str(others[1].resolve())]


def test_a_cached_walk_still_sees_a_new_file(work, tmp_path, monkeypatch):
    """The source walk is reused while its folders' stat is unchanged; a file made in a folder
    changes that folder, so it is still found as new."""
    monkeypatch.setattr(wwr, "RACY_NS", 0)
    old = 1_000_000_000
    for f in [work, *work.rglob("*")]:                   # a settled work: its last change long ago,
        os.utime(f, (old, old))                          # so a new file always moves its folder's mtime
    bash("true", work)                                   # walk cached
    listed = []
    real = os.listdir
    monkeypatch.setattr(wwr.os, "listdir", lambda p: listed.append(p) or real(p))
    bash("true", work)
    assert listed == []                                  # nothing changed: no folder listed
    bash("D=src/assets; mkdir -p $D && echo x > $D/new.txt", work)
    assert [e["file"] for e in entries(work)] == ["src/assets/new.txt"]


def test_a_symlinked_or_oversized_registry_adds_no_work(work, tmp_path, monkeypatch):
    ws = tmp_path / "ws"
    monkeypatch.setenv("SWARM_WORKSPACE", str(ws))
    real = tmp_path / "elsewhere.json"
    real.write_text(json.dumps({"works": [{"path": str(work)}]}), encoding="utf-8")
    (ws / ".pollinate").mkdir(parents=True)
    (ws / ".pollinate" / "works.json").symlink_to(real)
    assert wwr.registry_works() == []
    (ws / ".pollinate" / "works.json").unlink()
    (ws / ".pollinate" / "works.json").write_text(real.read_text(encoding="utf-8"), encoding="utf-8")
    assert wwr.registry_works() == [str(work.resolve())]
    monkeypatch.setattr(wwr, "MAX_REGISTRY_BYTES", 8)
    assert wwr.registry_works() == []


def test_an_unmet_empty_file_keeps_no_content(work, tmp_path, monkeypatch):
    """An unmet registered work is only hashed: an empty file is no exception."""
    ws = tmp_path / "ws"
    monkeypatch.setenv("SWARM_WORKSPACE", str(ws))
    _register(ws, work)
    empty = work / "src" / "notes.md"
    empty.write_text("", encoding="utf-8")
    snaps = wwr.snapshot("Bash", {"command": "true"}, str(tmp_path))
    held = [s for s in snaps["files"] if s["path"] == str(empty.resolve())]
    assert held and held[0]["data"] is None and held[0]["unmet"] is True


def test_an_unmet_change_after_a_long_call_is_not_recorded(work, tmp_path, monkeypatch):
    """A long unrelated call (a test run) is when the person's saves land: not recorded."""
    ws = tmp_path / "ws"
    monkeypatch.setenv("SWARM_WORKSPACE", str(ws))
    _register(ws, work)
    monkeypatch.setattr(wwr, "UNMET_MAX_S", -1.0)
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    f = work / "src" / "deck.html"
    call("Bash", {"command": "pytest"}, elsewhere, lambda: f.write_text("<section>saved</section>\n"),
         sid="sess-fresh")
    assert entries(work) == []


def test_registered_works_hash_at_most_max_registered_files(work, tmp_path, monkeypatch):
    ws = tmp_path / "ws"
    monkeypatch.setenv("SWARM_WORKSPACE", str(ws))
    _register(ws, work)
    monkeypatch.setattr(wwr, "MAX_REGISTERED_FILES", 1)
    snaps = wwr.snapshot("Bash", {"command": "true"}, str(tmp_path))
    assert len(snaps["files"]) == 1 and snaps["works"][str(work.resolve())] is False


def test_registry_works_stops_after_max_registered_works(work, tmp_path, monkeypatch):
    """Past MAX_REGISTERED_WORKS valid works the rest of the registry is not even looked at
    (each look is a stat and, past the work.json cache, a parse)."""
    ws = tmp_path / "ws"
    monkeypatch.setenv("SWARM_WORKSPACE", str(ws))
    others = []
    for i in range(5):
        o = tmp_path / f"r{i}"
        (o / "src").mkdir(parents=True)
        (o / "work.json").write_text((work / "work.json").read_text(encoding="utf-8"), encoding="utf-8")
        others.append(o)
    _register(ws, *others)
    monkeypatch.setattr(wwr, "MAX_REGISTERED_WORKS", 2)
    looked = []
    real = wwr._is_work
    monkeypatch.setattr(wwr, "_is_work", lambda w: looked.append(w) or real(w))
    assert len(wwr.registry_works()) == 2 and len(looked) == 2


def test_a_bad_registry_row_never_costs_the_calls_own_works(work, tmp_path, monkeypatch):
    """A planted registry row that is no usable path (a NUL byte) is skipped; a call that
    names its own work is still recorded."""
    ws = tmp_path / "ws"
    monkeypatch.setenv("SWARM_WORKSPACE", str(ws))
    (ws / ".pollinate").mkdir(parents=True)
    (ws / ".pollinate" / "works.json").write_text(json.dumps({"works": [{"path": "/x\u0000y"},
                                                                         {"path": str(work)}]}), encoding="utf-8")
    assert wwr.registry_works() == [str(work.resolve())]
    monkeypatch.setattr(wwr, "registry_works", lambda: 1 / 0)
    bash("echo x >> src/deck.html", work)
    assert [e["file"] for e in entries(work)] == ["src/deck.html"]


def test_no_home_folder_means_no_registry(monkeypatch):
    import config

    def no_home():
        raise RuntimeError("Could not determine home directory.")
    monkeypatch.setattr(config, "get_swarmws", no_home)
    assert wwr.registry_works() == []
