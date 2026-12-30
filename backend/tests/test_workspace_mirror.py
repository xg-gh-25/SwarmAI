"""core/workspace_mirror and the two rules it serves: the person's own machine holds the documents of
their workspace and may do what their computer may; an internal project never runs anywhere else.

Questions: does a real rsync bring every document of the person's and nothing else, keep a running task's newer file, leave a Brain's synced files to the Brain sync, and
put the mark last? Does only the person's own
machine get a copy, and does the machine stop being theirs when the person says so? Is the machine then no longer refused what a cloud Hive is? Does an internal
project, or a task or correction that names its files, need such a machine whatever it carries?
"""
from __future__ import annotations

import asyncio
import json
import os
import shutil
import subprocess
import threading
import time
from pathlib import Path

import pytest

from core import app_role, workspace_mirror as wm

SSH = {"name": "desk", "carrier": "ssh", "id": "m1",
       "carrier_config": json.dumps({"ssh_host": "desk.example.com", "remote_port": 18321, "local_port": 28400,
                                     "reaches_private": True})}


def _write(root: Path, *rels: str, text: str = "mine"):
    for rel in rels:
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_text(text)


@pytest.mark.skipif(shutil.which("rsync") is None, reason="no rsync on this computer")
def test_everything_of_the_persons_comes_and_nothing_of_the_machines_goes(tmp_path):
    ws, dest = tmp_path / "mac", tmp_path / "desk"
    persons = ("Projects/P/deliverables/mock/a b.md", "Projects/Q/.project.json", "Knowledge/Reports/r.md",
               "Knowledge/DailyActivity/2026-12-30.jsonl",
               ".context/MEMORY.md", ".context/USER.md", ".context/EVOLUTION-archive-2026-12.md", ".context/Archives/old.md")
    not_persons = ("Projects/P/deliverables/mock/page.html", "Knowledge/Pollinate/v.mp4", "Projects/P/.env", "Projects/P/aws-credentials.txt", ".agents/skills/s/x.md",
                   "Services/x/y.py", "Projects/.trash/Old/d.md", ".git/config", "Projects/P/x.db", "Projects/P/bindings.yaml", ".claude/mcps/mcp-dev.json",
                   ".context/SELF.md", "Projects/P/.artifacts/runs/r/run.json", "Hive/work/x")
    _write(ws, *persons, *not_persons)
    _write(dest, "Projects/P/running.md", "Projects/P/deliverables/mock/a b.md", ".context/MEMORY.md",
           "Outputs/so_1/out.md", ".context/SELF.md", text="the machine's")
    later = os.stat(ws / "Knowledge/Reports/r.md").st_mtime + 100
    for rel in ("Projects/P/deliverables/mock/a b.md", ".context/MEMORY.md"):
        os.utime(dest / rel, (later, later))
    mark, synced = tmp_path / "mark", tmp_path / "synced"
    mark.write_text("now")
    # a Brain's synced files are the Brain sync's; what its .hive-ignore keeps from other Hives comes
    _write(ws, "Projects/P/2-understanding/TECH.md", "Projects/P/3-gates/g [1].py", "Projects/P/3-gates/g 1.txt~",
           "Projects/P/2-understanding/mine.md")
    _write(ws, "Projects/P/.hive-ignore", text="2-understanding/mine.md\n")
    synced.write_text("\n".join(wm._brain_files(ws, ["P"])))
    persons += ("Projects/P/2-understanding/mine.md",)
    not_persons += ("Projects/P/2-understanding/TECH.md", "Projects/P/3-gates/g [1].py")
    commands = wm._commands(ws, f"{dest}/", mark, synced)
    assert commands[-1][-1].endswith(app_role.COPY_MARK.as_posix())
    for cmd in commands:
        subprocess.run(cmd, check=True, capture_output=True, timeout=60)
    for rel in persons:
        want = "the machine's" if rel.endswith("a b.md") else "mine"       # newer there: a running task's
        assert (dest / rel).read_text() == want, rel
    # what the copy is said to bring is what it brought (core/task_files asks before it sends one)
    assert all(wm.carries(r) for r in persons if not r.startswith(".context"))
    assert not any(wm.carries(r) for r in not_persons if "TECH.md" not in r)
    for rel in not_persons:
        assert not (dest / rel).exists() or (dest / rel).read_text() == "the machine's", rel
    assert (dest / "Projects/P/running.md").is_file() and (dest / "Outputs/so_1/out.md").is_file()
    assert (dest / app_role.COPY_MARK).is_file()


def test_only_the_persons_own_machine_gets_a_copy():
    assert wm._host_of(SSH) == "desk.example.com"
    cloud = {**SSH, "carrier_config": json.dumps({**json.loads(SSH["carrier_config"]), "reaches_private": False})}
    for other in (cloud, {**SSH, "carrier": "ec2"}, {"name": "elastic", "carrier": "agentcore"}):
        assert wm._host_of(other) is None and asyncio.run(wm.sync(other)) is False


def test_a_long_first_copy_goes_on_and_the_next_task_joins_it(monkeypatch):
    done: list = []

    async def slow(_ws, host, _inst):
        await asyncio.sleep(0.2)
        done.append(host)
        return True
    monkeypatch.setattr(wm, "_copy", slow)
    monkeypatch.setattr(wm.shutil, "which", lambda _n: "/usr/bin/rsync")

    async def go():
        wm._RUNNING.clear()
        assert await wm.sync(SSH, wait=0.05) is False and not done
        # joined, then one more look: what changed while it ran is there too
        assert await wm.sync(SSH, wait=5) is True and len(done) == 2
        # one that has run for long is a first copy: no task waits for it
        wm.start(SSH)
        wm._LAST["desk.example.com"] -= wm.WAIT_S + 1
        assert await asyncio.wait_for(wm.sync(SSH, wait=5), 0.1) is False
        running = wm._RUNNING["desk.example.com"]
        # the person ends it: the task that waited on it starts no other
        wm._LAST["desk.example.com"] = time.monotonic()
        waits = asyncio.ensure_future(wm.sync(SSH, wait=5))
        await asyncio.sleep(0.01)
        await wm.stop({**SSH, "carrier_config": SSH["carrier_config"].replace("true", "false")})
        assert await waits is False and running.cancelled() and len(done) == 2 and not wm._RUNNING
    asyncio.run(go())


def test_a_brain_the_machine_has_is_never_copied_over(tmp_path, monkeypatch):
    from core import brain_sync_host, host_sync, swarm_out, swarm_run
    pushed: list = []
    monkeypatch.setattr(swarm_out, "_read_log", lambda: [])
    monkeypatch.setattr(swarm_run, "held_hives", lambda _r, brain, *_a: {"m1"} if brain == "Frozen" else set())

    async def record(inst):
        return inst

    async def there(_rec):
        return {"brains": {b: {"digest": "1", "current_digest": "1"} for b in ("Same", "Old", "Busy", "Frozen")}}

    async def push(_rec, brain, _ws):
        pushed.append(brain)
        if brain in ("Busy", "NoAgent"):
            raise brain_sync_host.SyncRefused("not now")
    monkeypatch.setattr(host_sync, "_record_of", record)
    monkeypatch.setattr(brain_sync_host, "hive_brains", there)
    monkeypatch.setattr(brain_sync_host, "sync", push)
    monkeypatch.setattr(brain_sync_host, "local_brains", lambda _ws: [
        {"brain": b, "digest": d} for b, d in (("Same", "1"), ("Old", "2"), ("Busy", None), ("New", "3"), ("NoAgent", "4"),
                                                   ("Frozen", "5"))])
    assert asyncio.run(wm._sync_brains(tmp_path, SSH)) == (["Same", "Old", "Busy", "New", "Frozen"], ["Busy", "Frozen"])
    assert pushed == ["Old", "Busy", "New", "NoAgent"]           # a Swarm Run holds Frozen: left as it is
    ended = {**SSH, "carrier_config": SSH["carrier_config"].replace("true", "false")}
    with pytest.raises(OSError):
        asyncio.run(wm._still_theirs(ended))


def test_a_named_picture_goes_to_the_persons_machine_and_a_named_document_is_there(tmp_path):
    from core import task_files
    _write(tmp_path, "Knowledge/Reports/r.md", "Knowledge/Designs/shot.png", "Projects/P/x.md")
    text = "read `Knowledge/Reports/r.md` and `Knowledge/Designs/shot.png`"
    both, _ = task_files.select(text, tmp_path, tmp_path / "Projects/P")
    assert both == ["Knowledge/Reports/r.md", "Knowledge/Designs/shot.png"]
    assert task_files.select(text, tmp_path, tmp_path / "Projects/P", mirrored=True) == (["Knowledge/Designs/shot.png"], [])


def test_a_file_a_hive_ignore_keeps_home_is_no_change_of_the_synced_brain(tmp_path, monkeypatch):
    from core import brain_sync
    monkeypatch.setenv("SWARMAI_MODE", "hive")
    _write(tmp_path, "Projects/P/2-understanding/mine.md", "Projects/P/2-understanding/gone.md")
    _write(tmp_path, "Projects/P/.hive-ignore", text="2-understanding/mine.md\n")
    files = {"2-understanding/TECH.md": b"tech"}
    digest = brain_sync.content_digest(files)
    brain_sync.install(tmp_path, "P", files, digest)
    assert brain_sync.installed_state(tmp_path, "P")["current_digest"] == digest
    assert (tmp_path / "Projects/P/2-understanding/mine.md").is_file()
    assert not (tmp_path / "Projects/P/2-understanding/gone.md").exists()


def test_the_copied_knowledge_is_indexed_once_per_copy(tmp_path, monkeypatch):
    from core import project_registry
    from hooks.context_health_hook import ContextHealthHook
    seen: list = []
    monkeypatch.setattr(ContextHealthHook, "_sync_knowledge_library", lambda _s, root: seen.append(root))
    monkeypatch.setattr(project_registry, "get_swarmws", lambda: tmp_path)
    monkeypatch.setattr(wm, "_INDEXED", None)

    def index():
        wm.index_soon()
        for t in threading.enumerate():
            if t.name == "workspace-mirror-index":
                t.join(5)
    index()
    assert not seen                                     # this computer has its own hook for it
    monkeypatch.setattr(app_role, "is_persons_copy", lambda: True)
    _write(tmp_path, app_role.COPY_MARK.as_posix())
    index()
    index()
    assert seen == [tmp_path]


@pytest.mark.parametrize("text,refused", [
    ("make it like `Projects/In/deliverables/mock.html`", True), ("look at every project in `Projects/`", True),
    ("make it like `Projects/Out/deliverables/mock.html`", False)])
def test_a_correction_takes_no_internal_project_to_a_machine_that_is_not_the_persons(tmp_path, monkeypatch, text, refused):
    from core import project_registry, swarm_out, task_spec
    monkeypatch.setattr(project_registry, "get_swarmws", lambda: tmp_path)
    monkeypatch.setattr(task_spec, "is_internal", lambda d: d.name == "In")
    _write(tmp_path, "Projects/In/deliverables/mock.html", "Projects/Out/deliverables/mock.html")
    row = {"project_agent": {"brain": "Out"}}
    if refused:                                          # sent with the first round: sent again with the next
        with pytest.raises(swarm_out.SwarmOutError):
            asyncio.run(swarm_out._internal_stays_home({}, {**row, "task_files": {
                "sent": ["Projects/In/deliverables/mock.html"]}}, "go on"))
    asyncio.run(swarm_out._internal_stays_home(SSH, row, text))
    if not refused:
        return asyncio.run(swarm_out._internal_stays_home({}, row, text))
    with pytest.raises(swarm_out.SwarmOutError, match="In, an internal project"):
        asyncio.run(swarm_out._internal_stays_home({}, row, text))


def test_bindings_nobody_can_read_are_an_internal_projects(tmp_path):
    from core import task_spec
    assert not task_spec.is_internal(tmp_path)
    _write(tmp_path, "bindings.yaml", text="bindings: [\n")
    assert task_spec.is_internal(tmp_path) and task_spec.private_needs(tmp_path, {"skills": []})


def test_the_persons_machine_reads_their_memory_and_refuses_nothing(tmp_path, monkeypatch):
    from core import cognition, project_registry
    monkeypatch.setattr(project_registry, "get_swarmws", lambda: tmp_path)
    monkeypatch.setenv("SWARMAI_MODE", "hive")
    monkeypatch.setenv("SWARMAI_CARRIER", "ssh")
    assert not app_role.is_persons_copy() and cognition.worker_refusal("memory")
    _write(tmp_path, app_role.COPY_MARK.as_posix())
    assert app_role.is_persons_copy() and app_role.is_worker()       # it writes no cognition still
    assert not cognition.worker_refusal("memory") and cognition.worker_refusal("session")
    assert cognition.worker_library([{"source": "Reports/r.md"}])
    from core import host_sync, mcp_alignment
    monkeypatch.setattr(mcp_alignment, "align", lambda *_a: None)
    monkeypatch.setattr(host_sync, "_target", lambda: tmp_path / "none")
    host_sync.withdraw(tmp_path)                                     # the private-network setting turned off
    assert not app_role.is_persons_copy()
    _write(tmp_path, app_role.COPY_MARK.as_posix())
    monkeypatch.setenv("SWARMAI_CARRIER", "agentcore")               # the mark alone makes no machine the person's
    assert not app_role.is_persons_copy() and cognition.worker_refusal("memory")
