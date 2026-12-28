"""Getting a file back from the hourly backup (core/store_restore, GET and POST
/api/system/store-backup): questions answered here:

1. does the overview say what is true (off, on, last one, how many, low disk, failed), with no
   path in an error?
2. is one folder listed, bounded, with links shown and never entered?
3. does a snapshot name or a path that was not listed get nowhere (.., absolute, another
   store, a link, an unfinished snapshot)?
4. does a file come back with what was there kept beside it, and does a link or a file on the
   way stop it before anything changes?
5. are all three the person's only?
"""
from __future__ import annotations

import asyncio
import errno
import json
import os
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from core import store_backup as sb
from core import store_restore as sr
from tests.caller_helpers import NOT_PERSON, PERSON, with_caller

NOW = datetime(2026, 12, 28, 10, 0, tzinfo=timezone.utc)


@pytest.fixture
def env(tmp_path, monkeypatch):
    ws, root = tmp_path / "ws", tmp_path / "backups" / "stores"
    (ws / ".context").mkdir(parents=True)
    (ws / ".context" / "MEMORY.md").write_text("first")
    (ws / "Projects" / "Alpha" / "docs").mkdir(parents=True)
    (ws / "Projects" / "Alpha" / "docs" / "a.md").write_text("a")
    (ws / "Projects" / "Alpha" / "b.md").write_text("bb")
    (ws / "Knowledge" / "Library").mkdir(parents=True)
    (ws / "Knowledge" / "Library" / "card.md").write_text("card")
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "secret.md").write_text("secret")
    os.symlink(outside, ws / "Projects" / "Alpha" / "link")
    monkeypatch.setattr(sb, "stores_root", lambda: root)
    monkeypatch.setattr(sb, "workspace_root", lambda: ws)
    r = sb.take_snapshot(root=root, workspace=ws, now=NOW, bindings=tmp_path / "bindings", min_free=0)
    assert r.status == "complete", r
    return type("Env", (), {"ws": ws, "root": root, "snap": r.snapshot, "outside": outside, "tmp": tmp_path})


def refused(code, fn, *args):
    with pytest.raises(sr.BackupRefused) as e:
        fn(*args)
    assert e.value.code == code
    assert str(e.value) and "/" not in e.value.message       # says what to do, names no path
    return e.value


def test_overview_of_a_working_backup(env):
    o = sr.overview()
    assert (o["enabled"], o["last_ok"], o["last_error"], o["count"]) == (False, True, None, 1)
    assert o["last_at"] == o["oldest_at"] == NOW.isoformat()
    assert o["snapshots"] == [{"name": env.snap, "at": NOW.isoformat()}]
    assert o["path"] == str(env.root)


def test_overview_newest_first_and_enabled_while_the_loop_runs(env, monkeypatch):
    sb.take_snapshot(root=env.root, workspace=env.ws, now=NOW + timedelta(hours=1), min_free=0)
    assert [s["name"] for s in sr.overview()["snapshots"]] == sorted([s.name for s in sb.list_snapshots(env.root)], reverse=True)

    async def go():
        task = asyncio.create_task(sb.run_loop(first_delay=30))
        await asyncio.sleep(0)
        on = sr.overview()["enabled"]
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
        return on
    assert asyncio.run(go()) is True
    assert sr.overview()["enabled"] is False


@pytest.mark.parametrize("run,ok,error", [
    ({"status": "failed", "reason": "[Errno 13] Permission denied: '/Users/me/.swarm-ai/x'"}, False, "failed"),
    ({"status": "skipped", "reason": "low disk: 5 bytes free"}, False, "low_disk"),
    ({"status": "skipped", "reason": "another snapshot is running"}, True, None),
    ({"status": "running"}, None, None),
])
def test_the_last_run_in_words_without_its_paths(env, run, ok, error):
    (env.root / ".last-run.json").write_text(json.dumps(run))
    o = sr.overview()
    assert (o["last_ok"], o["last_error"]) == (ok, error)


def test_overview_before_the_first_one(tmp_path):
    o = sr.overview(tmp_path / "none")
    assert (o["last_at"], o["last_ok"], o["count"], o["snapshots"]) == (None, None, 0, [])


def test_lists_the_stores_then_one_folder_folders_first(env):
    top = sr.list_files(env.snap)
    assert [e["path"] for e in top["entries"]] == [".context", "Projects", "Knowledge/Library"]
    (env.ws / "Projects" / "Alpha" / "b.md").unlink()
    got = sr.list_files(env.snap, "Projects/Alpha")
    assert [(e["name"], e["kind"], e["size"], e["exists"]) for e in got["entries"]] == [
        ("docs", "folder", None, True), ("b.md", "file", 2, False), ("link", "link", None, True)]
    assert (got["total"], got["cut"]) == (3, False)


def test_a_large_folder_is_cut_and_says_so(env, monkeypatch):
    monkeypatch.setattr(sr, "LIST_LIMIT", 2)
    got = sr.list_files(env.snap, "Projects/Alpha")
    assert (len(got["entries"]), got["total"], got["cut"]) == (2, 3, True)


@pytest.mark.parametrize("path", ["..", "Projects/../../outside", "/etc", "Projects//Alpha", "Projects/./Alpha",
                                  "Projects/", "Knowledge", "Knowledge/Notes", "Projects\0", "ProjectsX", "data"])
def test_a_path_outside_the_stores_gets_nowhere(env, path):
    refused("bad_path", sr.list_files, env.snap, path)
    refused("bad_path", sr.get_back, env.snap, path)


def test_a_link_is_never_followed_in_the_snapshot(env):
    refused("bad_path", sr.list_files, env.snap, "Projects/Alpha/link")
    refused("not_in_backup", sr.list_files, env.snap, "Projects/Alpha/link/secret.md")
    refused("not_in_backup", sr.get_back, env.snap, "Projects/Alpha/link/secret.md")


@pytest.mark.parametrize("name", ["", "..", "../stores", "20200101T000000Z", "x"])
def test_only_a_listed_complete_snapshot(env, name):
    refused("no_backup", sr.list_files, name)
    refused("no_backup", sr.get_back, name, ".context/MEMORY.md")
    half = env.root / "20261228T110000Z"
    (half / "data" / ".context").mkdir(parents=True)          # no COMPLETE marker
    refused("no_backup", sr.list_files, half.name)


def test_a_file_comes_back_and_what_was_there_is_kept_beside_it(env):
    memory = env.ws / ".context" / "MEMORY.md"
    memory.write_text("second")
    got = sr.get_back(env.snap, ".context/MEMORY.md", now=NOW)
    assert memory.read_text() == "first"
    assert got == {"snapshot": env.snap, "restored": ".context/MEMORY.md",
                   "kept_as": [".context/MEMORY.md.before-restore-20261228T100000Z"]}
    assert (env.ws / got["kept_as"][0]).read_text() == "second"


def test_a_deleted_folder_comes_back_with_nothing_to_keep(env):
    import shutil
    shutil.rmtree(env.ws / "Projects" / "Alpha")
    got = sr.get_back(env.snap, "Projects/Alpha/docs")
    assert got["kept_as"] == []
    assert (env.ws / "Projects" / "Alpha" / "docs" / "a.md").read_text() == "a"


def test_a_whole_store_is_not_put_back(env):
    for store in sb.SOURCES:
        refused("whole_store", sr.get_back, env.snap, store)
    assert (env.ws / ".context" / "MEMORY.md").exists()


def test_a_folder_that_is_a_link_now_does_not_send_the_copy_elsewhere(env):
    docs = env.ws / "Projects" / "Alpha" / "docs"
    docs.rename(env.tmp / "moved")
    os.symlink(env.outside, docs)
    refused("in_the_way", sr.get_back, env.snap, "Projects/Alpha/docs/a.md")
    assert sorted(p.name for p in env.outside.iterdir()) == ["secret.md"]
    docs.unlink()
    docs.write_text("a file now")
    refused("in_the_way", sr.get_back, env.snap, "Projects/Alpha/docs/a.md")
    assert docs.read_text() == "a file now"


def test_a_store_on_another_disk_is_followed(env):
    (env.ws / "Projects").rename(env.tmp / "disk2")
    os.symlink(env.tmp / "disk2", env.ws / "Projects")
    (env.tmp / "disk2" / "Alpha" / "b.md").unlink()
    sr.get_back(env.snap, "Projects/Alpha/b.md")
    assert (env.tmp / "disk2" / "Alpha" / "b.md").read_text() == "bb"


@pytest.mark.parametrize("exc,code", [(OSError(errno.ENOSPC, "x", "/p/q"), "no_space"),
                                      (PermissionError(errno.EACCES, "x", "/p/q"), "failed"),
                                      (ValueError("/p/q is not in snapshot"), "not_in_backup")])
def test_a_failed_copy_says_what_to_do_and_names_no_path(env, monkeypatch, exc, code):
    def fail(*_a, **_k):
        raise exc
    monkeypatch.setattr(sb, "restore", fail)
    refused(code, sr.get_back, env.snap, ".context/MEMORY.md")


def test_a_full_disk_is_named_for_a_folder_too(env, monkeypatch):
    def full(*_a, **_k):
        raise OSError(errno.ENOSPC, "No space left on device")
    (env.ws / "Projects" / "Alpha" / "docs" / "a.md").write_text("a now")
    monkeypatch.setattr(sb.shutil, "copy2", full)
    refused("no_space", sr.get_back, env.snap, "Projects/Alpha/docs")
    assert (env.ws / "Projects" / "Alpha" / "docs" / "a.md").read_text() == "a now"


def test_what_stays_beside_its_place_is_said(env, monkeypatch):
    """The last rename fails, and so does putting the original back: something did change."""
    real, calls = sb._rename, []

    def rename(a, b):
        calls.append(b)
        if len(calls) > 1:
            raise PermissionError(errno.EACCES, "x", "/p/q")
        real(a, b)
    monkeypatch.setattr(sb, "_rename", rename)
    refused("set_aside", sr.get_back, env.snap, ".context/MEMORY.md")
    assert [p.read_text() for p in (env.ws / ".context").glob("MEMORY.md.before-restore-*")] == ["first"]


def test_two_at_once_keep_both_versions(env, monkeypatch):
    """The same file asked for twice in the same second: each keeps what it found."""
    real = sb._aside_name

    def slow(*a):                     # long enough for another request to pick the same name
        name = real(*a)
        time.sleep(0.05)
        return name
    monkeypatch.setattr(sb, "_aside_name", slow)
    f = env.ws / ".context" / "MEMORY.md"
    f.write_text("mine")
    with ThreadPoolExecutor(4) as pool:
        got = list(pool.map(lambda _: sr.get_back(env.snap, ".context/MEMORY.md", now=NOW), range(4)))
    kept = [env.ws / k for g in got for k in g["kept_as"]]
    assert len(set(kept)) == 4 and sorted(k.read_text() for k in kept) == ["first", "first", "first", "mine"]


def _client(caller):
    from routers.system import router
    app = FastAPI()
    app.include_router(router, prefix="/api/system")
    with_caller(app, caller)
    return TestClient(app)


@pytest.mark.parametrize("caller", NOT_PERSON, ids=lambda c: c.kind)
def test_only_the_person_reads_or_restores(env, caller):
    c = _client(caller)
    (env.ws / ".context" / "MEMORY.md").write_text("second")
    assert c.get("/api/system/store-backup").status_code == 403
    assert c.get("/api/system/store-backup/files", params={"snapshot": env.snap}).status_code == 403
    r = c.post("/api/system/store-backup/restore", json={"snapshot": env.snap, "path": ".context/MEMORY.md"})
    assert r.status_code == 403
    assert (env.ws / ".context" / "MEMORY.md").read_text() == "second"


def test_the_person_does_it_over_http(env):
    c = _client(PERSON)
    assert c.get("/api/system/store-backup").json()["count"] == 1
    files = c.get("/api/system/store-backup/files", params={"snapshot": env.snap, "path": ".context"}).json()
    assert files["entries"][0]["path"] == ".context/MEMORY.md"
    r = c.post("/api/system/store-backup/restore", json={"snapshot": env.snap, "path": ".context/MEMORY.md"})
    assert r.status_code == 200 and r.json()["restored"] == ".context/MEMORY.md"
    r = c.get("/api/system/store-backup/files", params={"snapshot": env.snap, "path": "../x"})
    assert (r.status_code, r.json()["detail"]["code"]) == (400, "bad_path")
