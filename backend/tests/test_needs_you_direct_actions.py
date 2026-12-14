"""Needs You: the person decides on the card (design 2026-12-14-needs-you-direct-actions).

- every write route a card calls refuses a caller that is not the person (403), checked
  before anything is read or changed;
- each does what its button says, on a temporary workspace: an escalation's option, a
  context file's new version (theirs to the Trash first), a kept skill copy let go to the
  Trash, a local repository kept, a held landing released, a stale ToDo kept or cancelled,
  an isolated database discarded to the Trash or recorded for recovery;
- recovering a database never touches the live one before a restart: the choice is
  recorded, and the swap runs at the next start, setting the store in use aside;
- the collectors put the decision data the cards need into ``dispatch.context``, and only
  the text the card shows.
"""
from __future__ import annotations

import json
import shutil
import sqlite3
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from core import attention_authority as aa
from tests.caller_helpers import NOT_PERSON, PERSON, with_caller


def _app(router, prefix: str = "", caller=PERSON):
    app = FastAPI()
    app.include_router(router, prefix=prefix)
    holder = with_caller(app, caller)
    return TestClient(app, raise_server_exceptions=False), holder


class _Trash:
    """A stand-in for send2trash: moves into a folder, so a test can see what went."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self.root.mkdir(parents=True, exist_ok=True)
        self.calls: list[str] = []

    def __call__(self, path: str) -> None:
        self.calls.append(path)
        shutil.move(path, self.root / Path(path).name)


# ── 403 for anyone but the person ────────────────────────────────────────────

def _routes():
    from routers import (context_template_drift, db_recovery, ddd_brain, escalations, pipelines,
                         ship_push, todos)
    return [
        (escalations.router, "", "post", "/api/escalations/P/esc_1/decide", {"option": "0"}),
        (pipelines.router, "/api/pipelines", "patch", "/api/pipelines/run_abc12345/cancel", None),
        (pipelines.router, "/api/pipelines", "patch", "/api/pipelines/run_abc12345/resume", None),
        (context_template_drift.router, "", "post", "/api/context-template-drift/SELF.md/apply", None),
        (context_template_drift.router, "", "post", "/api/context-template-drift/SELF.md/replace",
         {"template_sha256": "a" * 64}),
        (context_template_drift.router, "", "post", "/api/context-template-drift/SELF.md/resolve", None),
        (db_recovery.router, "", "post", "/api/db-recovery/recover", {"isolated_path": "/x/data.db.corrupt-1"}),
        (db_recovery.router, "", "post", "/api/db-recovery/discard", {"isolated_path": "/x/data.db.corrupt-1"}),
        (ddd_brain.router, "/api/ddd", "post", "/api/ddd/brains/Demo/local-roots/remove", {"path": "/x"}),
        (ddd_brain.router, "/api/ddd", "post", "/api/ddd/brains/Demo/local-roots/keep", {"path": "/x"}),
        (ddd_brain.router, "/api/ddd", "post", "/api/ddd/brains/Demo/kept-skill-copies/s_ddd-manager/keep", None),
        (ddd_brain.router, "/api/ddd", "post", "/api/ddd/brains/Demo/kept-skill-copies/s_ddd-manager/let-go", None),
        (ship_push.router, "", "post", "/api/ship/release/person", {"repo": "/r", "landing": "l1"}),
        (todos.router, "/api/todos", "post", "/api/todos/t1/keep", None),
        (todos.router, "/api/todos", "post", "/api/todos/t1/mark-cancelled", None),
    ]


@pytest.mark.parametrize("caller", NOT_PERSON, ids=lambda c: c.kind)
@pytest.mark.parametrize("route", range(15))
def test_every_card_write_refuses_anyone_but_the_person(route, caller, monkeypatch):
    router, prefix, method, url, body = _routes()[route]
    touched = []
    # anything a route would read or change records itself: a refusal reaches none of it
    for target in ("core.escalation.load_escalation", "routers.escalations.load_escalation",
                   "core.context_template_drift.apply", "core.context_template_drift.resolve",
                   "core.context_template_drift.replace_with_template",
                   "core.data_safety.find_pending", "core.data_safety.discard_isolated",
                   "core.code_intel.local_roots.remove", "core.code_intel.local_roots.keep",
                   "core.ddd_native_skills.resolve", "core.ddd_native_skills.let_go",
                   "core.ship_engine.owner_release"):
        monkeypatch.setattr(target, lambda *a, _t=target, **k: touched.append(_t))
    monkeypatch.setattr("routers.pipelines._load_v1_engine", lambda *a: touched.append("engine"))
    monkeypatch.setattr("core.todo_manager.todo_manager.keep", lambda *a: touched.append("keep"))
    monkeypatch.setattr("core.todo_manager.todo_manager.transition_status",
                        lambda *a, **k: touched.append("cancel"))
    client, _ = _app(router, prefix, caller)
    r = getattr(client, method)(url, **({"json": body} if body is not None else {}))
    assert r.status_code == 403, (url, r.status_code, r.text)
    assert touched == []


# ── escalation: one button per option ────────────────────────────────────────

@pytest.fixture
def esc_ws(tmp_path, monkeypatch):
    (tmp_path / "Projects" / "P" / ".artifacts" / "escalations").mkdir(parents=True)
    monkeypatch.setattr("routers.escalations._get_workspace_root", lambda: tmp_path)
    return tmp_path


def _esc(ws):
    from core.escalation import Option, block, save_escalation
    esc = block("Which store?", "Two stores fit.", [
        Option(label="SQLite", description="local file, no server"),
        Option(label="Postgres", description="a server", is_recommendation=True)],
        project="P", recommendation="Postgres")
    save_escalation(ws, esc)
    return esc


def test_decide_records_the_stored_label_of_the_picked_option(esc_ws):
    from core.escalation import load_escalation
    from routers import escalations
    esc = _esc(esc_ws)
    client, _ = _app(escalations.router)
    r = client.post(f"/api/escalations/P/{esc.id}/decide", json={"option": "1"})
    assert r.status_code == 200, r.text
    done = load_escalation(esc_ws, "P", esc.id)
    assert (done.status, done.resolution, done.resolved_by) == ("resolved", "Postgres", "user")
    again = client.post(f"/api/escalations/P/{esc.id}/decide", json={"option": "0"})
    assert again.status_code == 409


@pytest.mark.parametrize("option", ["2", "-1", "x", "01a", "²"])
def test_decide_refuses_an_option_the_question_does_not_have(esc_ws, option):
    from core.escalation import load_escalation
    from routers import escalations
    esc = _esc(esc_ws)
    client, _ = _app(escalations.router)
    assert client.post(f"/api/escalations/P/{esc.id}/decide", json={"option": option}).status_code == 422
    assert load_escalation(esc_ws, "P", esc.id).status == "open"


def test_the_escalation_item_carries_its_options_and_the_pick(esc_ws, monkeypatch):
    esc = _esc(esc_ws)
    monkeypatch.setattr("routers.ddd_brain._list_project_dirs", lambda: [esc_ws / "Projects" / "P"])
    (it,) = aa._collect_escalations(esc_ws)
    ctx = it.dispatch["context"]
    assert ctx["options"] == [{"id": "0", "label": "SQLite"}, {"id": "1", "label": "Postgres"}]
    assert ctx["recommended"] == "1"
    # only what the card shows: the labels, never the options' descriptions
    assert "local file" not in json.dumps(ctx)
    assert ctx["escalation_id"] == esc.id and ctx["project"] == "P"


# ── template drift: the new version, theirs to the Trash first ───────────────

OLD = "# SELF\n\nold product text\n"
NEW = "# SELF\n\nnew product text\n"


@pytest.fixture
def drift(tmp_path, monkeypatch):
    from core import context_template_drift as ctd
    from core.context_directory_loader import ContextDirectoryLoader
    ctx, tpl = tmp_path / "ws" / ".context", tmp_path / "templates"
    tpl.mkdir()
    (tpl / "SELF.md").write_text(OLD, encoding="utf-8")
    (tpl / "MEMORY.md").write_text("# Memory\n", encoding="utf-8")
    ContextDirectoryLoader(context_dir=ctx, templates_dir=tpl).ensure_directory()
    (tpl / "SELF.md").write_text(NEW, encoding="utf-8")
    monkeypatch.setattr(ctd, "default_templates_dir", lambda: tpl)
    monkeypatch.setattr(ctd, "_default_context_dir", lambda: ctx)
    trash = _Trash(tmp_path / "Trash")
    monkeypatch.setattr("send2trash.send2trash", trash)
    return ctx, tpl, trash


def test_drift_card_reads_the_diff_then_apply_takes_the_new_version(drift):
    from core import context_template_drift as ctd
    from routers import context_template_drift as r
    ctx, tpl, trash = drift
    ctd.check(ctx, tpl)
    client, _ = _app(r.router)
    view = client.get("/api/context-template-drift/SELF.md").json()
    assert view["kind"] == "untouched" and "+new product text" in view["diff"]
    assert client.post("/api/context-template-drift/SELF.md/apply").status_code == 200
    assert (ctx / "SELF.md").read_text(encoding="utf-8") == NEW
    assert client.get("/api/context-template-drift/SELF.md").status_code == 404


def test_replace_puts_their_edits_in_the_trash_then_writes_the_new_version(drift):
    from core import context_template_drift as ctd
    from routers import context_template_drift as r
    ctx, tpl, trash = drift
    (ctx / "SELF.md").write_text(OLD + "my own line\n", encoding="utf-8")
    ctd.check(ctx, tpl)
    sha = ctd.pending_drifts(ctx)[0]["template_sha256"]
    client, _ = _app(r.router)
    # apply never overwrites an edited file
    assert client.post("/api/context-template-drift/SELF.md/apply").status_code == 409
    # a card that showed another version writes nothing
    assert client.post("/api/context-template-drift/SELF.md/replace",
                       json={"template_sha256": "b" * 64}).status_code == 409
    assert "my own line" in (ctx / "SELF.md").read_text(encoding="utf-8") and trash.calls == []
    assert client.post("/api/context-template-drift/SELF.md/replace",
                       json={"template_sha256": sha}).status_code == 200
    assert (ctx / "SELF.md").read_text(encoding="utf-8") == NEW
    (trashed,) = trash.root.iterdir()
    assert trashed.read_text(encoding="utf-8") == OLD + "my own line\n"
    assert ctd.pending_drifts(ctx) == []


def test_replace_writes_nothing_when_the_trash_fails(drift, monkeypatch):
    from core import context_template_drift as ctd
    ctx, tpl, _trash = drift
    (ctx / "SELF.md").write_text(OLD + "mine\n", encoding="utf-8")
    ctd.check(ctx, tpl)
    sha = ctd.pending_drifts(ctx)[0]["template_sha256"]

    def broken(_path):
        raise OSError("no trash here")
    ok, _msg = ctd.replace_with_template(ctx, "SELF.md", sha, trash=broken)
    assert not ok and (ctx / "SELF.md").read_text(encoding="utf-8") == OLD + "mine\n"
    assert ctd.pending_drifts(ctx), "still pending"


@pytest.mark.parametrize("action", ["apply", "resolve", "replace"])
def test_an_unreadable_template_is_refused_without_naming_a_path(drift, action):
    """The card shows a refusal's message: it says what failed, never a file path."""
    from core import context_template_drift as ctd
    from routers import context_template_drift as r
    ctx, tpl, _trash = drift
    if action == "replace":
        (ctx / "SELF.md").write_text(OLD + "mine\n", encoding="utf-8")
    ctd.check(ctx, tpl)
    sha = ctd.pending_drifts(ctx)[0]["template_sha256"]
    (tpl / "SELF.md").unlink()
    client, _ = _app(r.router)
    res = client.post(f"/api/context-template-drift/SELF.md/{action}",
                      json={"template_sha256": sha} if action == "replace" else None)
    assert res.status_code == 409
    detail = res.json()["detail"]
    assert "could not be read" in detail and str(tpl) not in detail and "/" not in detail


@pytest.mark.parametrize("action", ["apply", "replace"])
def test_an_unreadable_live_file_is_refused_without_naming_a_path(drift, action, monkeypatch):
    from core import context_template_drift as ctd
    from routers import context_template_drift as r
    ctx, tpl, trash = drift
    if action == "replace":
        (ctx / "SELF.md").write_text(OLD + "mine\n", encoding="utf-8")
    ctd.check(ctx, tpl)
    sha = ctd.pending_drifts(ctx)[0]["template_sha256"]
    live = ctx / "SELF.md"
    real = Path.read_bytes

    def refuse(self):
        if self == live:
            raise PermissionError(13, "Permission denied", str(live))
        return real(self)
    monkeypatch.setattr(Path, "read_bytes", refuse)
    client, _ = _app(r.router)
    res = client.post(f"/api/context-template-drift/SELF.md/{action}",
                      json={"template_sha256": sha} if action == "replace" else None)
    assert res.status_code == 409
    detail = res.json()["detail"]
    assert "your file could not be read" in detail and "/" not in detail
    assert trash.calls == []


def test_resolve_keeps_their_version(drift):
    from core import context_template_drift as ctd
    from routers import context_template_drift as r
    ctx, tpl, _trash = drift
    (ctx / "SELF.md").write_text(OLD + "mine\n", encoding="utf-8")
    ctd.check(ctx, tpl)
    client, _ = _app(r.router)
    assert client.post("/api/context-template-drift/SELF.md/resolve").status_code == 200
    assert (ctx / "SELF.md").read_text(encoding="utf-8") == OLD + "mine\n"
    assert ctd.pending_drifts(ctx) == []


# ── a Brain's kept skill copy: keep, or let it go to the Trash ───────────────

@pytest.fixture
def kept_copy(tmp_path, monkeypatch):
    from core import ddd_native_skills as dns
    from core.swarm_workspace_manager import SwarmWorkspaceManager
    ws = tmp_path / "ws"
    caps = ws / "Projects" / "Alpha" / "4-capabilities"
    caps.mkdir(parents=True)
    copy = caps / "s_ddd-manager"
    shutil.copytree(dns.template_dir("s_ddd-manager"), copy)
    (copy / "SKILL.md").write_text("---\nname: s_ddd-manager\n---\nmy own rules\n", encoding="utf-8")
    SwarmWorkspaceManager._remove_shipped_native_copies(ws)
    trash = _Trash(tmp_path / "Trash")
    monkeypatch.setattr("send2trash.send2trash", trash)
    monkeypatch.setattr("routers.ddd_brain._resolve_brain_dir", lambda name: ws / "Projects" / name)
    return copy, trash


def test_the_card_reads_the_copys_diff_and_lets_it_go_to_the_trash(kept_copy):
    from core import ddd_native_skills as dns
    from routers import ddd_brain
    copy, trash = kept_copy
    client, _ = _app(ddd_brain.router, "/api/ddd")
    url = "/api/ddd/brains/Alpha/kept-skill-copies/s_ddd-manager"
    diff = client.get(url).json()
    (f,) = [x for x in diff["files"] if x["file"] == "SKILL.md"]
    assert "+my own rules" in f["diff"] and diff["changed_lines"] >= 1
    assert client.post(url + "/let-go").status_code == 200
    assert not copy.exists() and trash.calls == [str(copy)]
    assert (trash.root / "s_ddd-manager" / "SKILL.md").read_text(encoding="utf-8").endswith("my own rules\n")
    assert dns.pending() == [] and client.get(url).status_code == 404


def test_keeping_the_copy_leaves_it_and_ends_the_item(kept_copy):
    from core import ddd_native_skills as dns
    from routers import ddd_brain
    copy, trash = kept_copy
    client, _ = _app(ddd_brain.router, "/api/ddd")
    assert client.post("/api/ddd/brains/Alpha/kept-skill-copies/s_ddd-manager/keep").status_code == 200
    assert copy.is_dir() and trash.calls == [] and dns.pending() == []


# ── a newly read repository: keep it ─────────────────────────────────────────

def test_keeping_a_root_ends_its_notice_and_it_is_still_read(tmp_path, monkeypatch):
    import subprocess
    from core.code_intel import invalidate_cache, owned_repo_roots
    from core.code_intel.local_roots import declare
    from routers import ddd_brain
    home = tmp_path / "home"
    ws = home / ".swarm-ai" / "SwarmWS"
    (ws / "Projects" / "Demo").mkdir(parents=True)
    bindings = home / ".swarm-ai" / "bindings"
    bindings.mkdir(parents=True)
    monkeypatch.setattr(Path, "home", lambda: home)
    monkeypatch.setattr("config.get_swarmws", lambda: ws)
    monkeypatch.setattr("core.ddd_bindings._default_bindings_root", lambda: bindings)
    monkeypatch.setattr("jobs.paths.PROJECTS_DIR", ws / "Projects")
    monkeypatch.delenv("SWARMAI_MODE", raising=False)
    monkeypatch.setattr(ddd_brain, "_resolve_brain_dir", lambda name: ws / "Projects" / name)
    repo = home / "code" / "app"
    repo.mkdir(parents=True)
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    invalidate_cache()
    entry, _ = declare("Demo", repo)
    (item,) = aa._collect_local_roots()
    assert item.dispatch["context"]["paths"] == [entry["path"]]
    client, _ = _app(ddd_brain.router, "/api/ddd")
    r = client.post("/api/ddd/brains/Demo/local-roots/keep", json={"path": entry["path"]})
    assert r.status_code == 200, r.text
    assert aa._collect_local_roots() == []
    assert owned_repo_roots(ws / "Projects" / "Demo") == [entry["path"]]
    assert client.post("/api/ddd/brains/Demo/local-roots/keep",
                       json={"path": "/not/a/root"}).status_code == 404
    invalidate_cache()


# ── a held landing: released by the person ───────────────────────────────────

def test_the_person_release_route_releases_as_the_person(monkeypatch):
    from core import caller_identity
    from routers import ship_push
    seen = []
    monkeypatch.setattr(ship_push.ship_engine, "owner_release",
                        lambda caller, repo, landing: seen.append((caller.kind, repo, landing)) or {"id": landing})
    client, _ = _app(ship_push.router)
    r = client.post("/api/ship/release/person", json={"repo": "/r", "landing": "l1"})
    assert r.status_code == 200 and seen == [("person", "/r", "l1")]
    assert caller_identity.speaks_for_person(PERSON)


# ── stale ToDos: keep or cancel each ─────────────────────────────────────────

def test_keep_touches_an_open_todo_and_cancel_closes_it(client):
    from core import caller_identity
    from tests.conftest import _test_db
    conn = sqlite3.connect(str(_test_db.db_path))
    try:
        conn.execute("INSERT OR IGNORE INTO workspace_config (id, name, file_path, context) "
                     "VALUES (?, ?, ?, ?)", ("swarmws", "SwarmWS", "/tmp/test-swarm-workspaces/SwarmWS", ""))
        conn.commit()
    finally:
        conn.close()
    a = client.post("/api/todos", json={"workspace_id": "swarmws", "title": "Old thing A",
                                        "source": "needs-you-test-a", "source_type": "manual"}).json()
    b = client.post("/api/todos", json={"workspace_id": "swarmws", "title": "Old thing B",
                                        "source": "needs-you-test-b", "source_type": "manual"}).json()
    # untouched for long: what the stale-ToDo card lists
    conn = sqlite3.connect(str(_test_db.db_path))
    try:
        conn.execute("UPDATE todos SET updated_at = ? WHERE id = ?", ("2020-01-01T00:00:00", a["id"]))
        conn.commit()
    finally:
        conn.close()
    assert client.get(f"/api/todos/{a['id']}").json()["updated_at"].startswith("2020-01-01")
    assert client.post(f"/api/todos/{a['id']}/keep").status_code == 200
    after = client.get(f"/api/todos/{a['id']}").json()
    assert after["status"] == "pending" and after["updated_at"] > "2020-01-02"
    agent = {caller_identity.HEADER: caller_identity.agent_key("sess-needs-you")}
    assert client.post(f"/api/todos/{b['id']}/mark-cancelled", headers=agent).status_code == 403
    assert client.get(f"/api/todos/{b['id']}").json()["status"] == "pending"
    assert client.post(f"/api/todos/{b['id']}/mark-cancelled").status_code == 200
    assert client.get(f"/api/todos/{b['id']}").json()["status"] == "cancelled"
    assert client.post(f"/api/todos/{b['id']}/keep").status_code == 409


def test_the_stale_todo_item_lists_each_todo_by_id(tmp_path, monkeypatch):
    db = tmp_path / "data.db"
    conn = sqlite3.connect(db)
    conn.execute("CREATE TABLE todos (id TEXT, title TEXT, description TEXT, status TEXT, "
                 "review_state TEXT, created_at TEXT, updated_at TEXT)")
    conn.execute("INSERT INTO todos VALUES ('t1', 'Write the report', 'private notes', 'pending', "
                 "NULL, '2020-01-01T00:00:00', '2020-01-02T00:00:00')")
    conn.commit()
    conn.close()
    monkeypatch.setattr(aa, "get_app_data_dir", lambda: tmp_path)
    (it,) = aa._collect_stale_todos()
    ctx = it.dispatch["context"]
    assert ctx["kind"] == "todo_stale" and ctx["status"] == "pending"
    assert ctx["todos"] == [{"id": "t1", "title": "Write the report", "since": "2020-01-02T00:00:00"}]
    assert "private notes" not in json.dumps(ctx)
    assert aa.handler_of(it) == aa.HANDLER_PERSON


# ── db_recovery: discard to the Trash; recover at the next start ─────────────

def _db(path: Path, rows: list[str]) -> None:
    conn = sqlite3.connect(path)
    conn.execute("CREATE TABLE t (v TEXT)")
    conn.executemany("INSERT INTO t VALUES (?)", [(r,) for r in rows])
    conn.commit()
    conn.close()


def _rows(path: Path) -> list[str]:
    conn = sqlite3.connect(path)
    try:
        return [r[0] for r in conn.execute("SELECT v FROM t")]
    finally:
        conn.close()


@pytest.fixture
def recovery(tmp_path, monkeypatch):
    from core.data_safety import write_recovery_marker
    from routers import db_recovery
    app_dir = tmp_path / "app"
    app_dir.mkdir()
    isolated = app_dir / "data.db.corrupt-20261214-000000-abcdef"
    _db(isolated, ["my old data"])
    live = app_dir / "data.db"
    _db(live, ["fresh since"])
    write_recovery_marker(app_dir, isolated_path=isolated, reason="corrupt at boot")
    monkeypatch.setattr(db_recovery, "get_app_data_dir", lambda: app_dir)
    monkeypatch.setattr(aa, "get_app_data_dir", lambda: app_dir)
    trash = _Trash(tmp_path / "Trash")
    monkeypatch.setattr("send2trash.send2trash", trash)
    client, _ = _app(db_recovery.router)
    return app_dir, isolated, live, trash, client


def test_the_db_recovery_item_carries_what_the_card_shows(recovery):
    app_dir, isolated, _live, _trash, _client = recovery
    (it,) = aa._collect_db_recovery()
    ctx = it.dispatch["context"]
    assert ctx["variant"] == "db" and ctx["store"] == "data.db"
    assert ctx["isolated_path"] == str(isolated) and ctx["size"] == isolated.stat().st_size
    assert ctx["modified_at"] and ctx["decision"] is None and ctx["recover_error"] is None


def test_discard_moves_the_isolated_file_to_the_trash(recovery):
    app_dir, isolated, live, trash, client = recovery
    (Path(str(isolated) + "-wal")).write_bytes(b"")
    r = client.post("/api/db-recovery/discard", json={"isolated_path": str(isolated)})
    assert r.status_code == 200, r.text
    assert not isolated.exists() and (trash.root / isolated.name).exists()
    assert (trash.root / (isolated.name + "-wal")).exists()
    assert _rows(trash.root / isolated.name) == ["my old data"]
    assert _rows(live) == ["fresh since"]
    assert aa._collect_db_recovery() == []


def test_discard_and_recover_act_only_on_a_pending_entry(recovery, tmp_path):
    _app_dir, _isolated, live, trash, client = recovery
    other = tmp_path / "data.db.corrupt-other"
    _db(other, ["x"])
    for path in (str(live), str(other)):
        for action in ("discard", "recover"):
            r = client.post(f"/api/db-recovery/{action}", json={"isolated_path": path})
            assert r.status_code == 404, (action, path, r.status_code)
    assert trash.calls == [] and live.exists() and other.exists()


def test_recover_records_the_choice_and_never_touches_the_live_store(recovery):
    from core.data_safety import apply_recovery_choices, recovery_choice
    app_dir, isolated, live, _trash, client = recovery
    live_before = live.read_bytes()
    r = client.post("/api/db-recovery/recover", json={"isolated_path": str(isolated)})
    assert r.status_code == 200 and r.json()["takes_effect"] == "next_start"
    assert live.read_bytes() == live_before and isolated.exists()
    assert recovery_choice(app_dir, str(isolated))["decision"] == "recover"
    (it,) = aa._collect_db_recovery()
    assert it.dispatch["context"]["decision"] == "recover"
    # the next start, before the store opens: swapped in, the store in use set aside
    assert apply_recovery_choices(app_dir, live) == [str(isolated)]
    assert _rows(live) == ["my old data"] and not isolated.exists()
    (aside,) = [p for p in app_dir.iterdir() if ".replaced-" in p.name and not p.name.endswith(("-wal", "-shm"))]
    assert _rows(aside) == ["fresh since"]
    (left,) = aa._collect_db_recovery()
    assert left.dispatch["context"]["isolated_path"] == str(aside)
    assert left.dispatch["context"]["decision"] is None
    assert apply_recovery_choices(app_dir, live) == []


def test_a_still_damaged_copy_is_not_recorded_for_recovery(recovery):
    from core.data_safety import recovery_choice
    app_dir, isolated, live, _trash, client = recovery
    isolated.write_bytes(b"this is not a database at all" * 100)
    r = client.post("/api/db-recovery/recover", json={"isolated_path": str(isolated)})
    assert r.status_code == 409 and "damaged" in r.json()["detail"]
    assert recovery_choice(app_dir, str(isolated))["decision"] is None


def test_a_recover_choice_planted_in_the_marker_is_never_acted_on(recovery):
    """The marker is a file an agent can write: a "recover" written into it is not the
    person's choice, so the next start swaps nothing."""
    from core.data_safety import apply_recovery_choices
    app_dir, isolated, live, _trash, _client = recovery
    marker = app_dir / ".db-recovery-pending.json"
    data = json.loads(marker.read_text())
    for e in data["pending"]:
        e["decision"] = "recover"
    marker.write_text(json.dumps(data))
    assert apply_recovery_choices(app_dir, live) == []
    assert _rows(live) == ["fresh since"] and isolated.exists()
    (it,) = aa._collect_db_recovery()
    assert it.dispatch["context"]["decision"] is None


def test_a_copy_changed_after_the_choice_is_not_swapped_in(recovery):
    from core.data_safety import apply_recovery_choices, recovery_choice
    app_dir, isolated, live, _trash, client = recovery
    assert client.post("/api/db-recovery/recover", json={"isolated_path": str(isolated)}).status_code == 200
    _db(isolated.with_name("other.db"), ["swapped in by someone else"])
    isolated.with_name("other.db").replace(isolated)
    assert apply_recovery_choices(app_dir, live) == []
    assert _rows(live) == ["fresh since"]
    choice = recovery_choice(app_dir, str(isolated))
    assert choice["decision"] is None and "changed" in choice["recover_error"]
    (it,) = aa._collect_db_recovery()
    assert "changed" in it.dispatch["context"]["recover_error"]


def test_an_empty_store_in_use_and_its_wal_are_set_aside_too(recovery):
    from core.data_safety import apply_recovery_choices
    app_dir, isolated, live, _trash, client = recovery
    assert client.post("/api/db-recovery/recover", json={"isolated_path": str(isolated)}).status_code == 200
    live.write_bytes(b"")
    Path(str(live) + "-wal").write_bytes(b"leftover frames")
    assert apply_recovery_choices(app_dir, live) == [str(isolated)]
    assert _rows(live) == ["my old data"] and not Path(str(live) + "-wal").exists()
    assert any(p.name.endswith("-wal") and ".replaced-" in p.name for p in app_dir.iterdir())


def test_the_marker_writer_holds_the_markers_lock(tmp_path, monkeypatch):
    """write_recovery_marker shares the card's lock, so neither drops the other's entry."""
    import contextlib
    from core import data_safety
    from utils import file_lock
    held = []
    real = file_lock.md_lock

    @contextlib.contextmanager
    def spy(path, **k):
        with real(path, **k) as got:
            held.append(Path(path).name)
            yield got
    monkeypatch.setattr(file_lock, "md_lock", spy)
    iso = tmp_path / "data.db.corrupt-1"
    _db(iso, ["x"])
    data_safety.write_recovery_marker(tmp_path, isolated_path=iso, reason="r")
    assert held == [data_safety.RECOVERY_MARKER_NAME]


def test_a_settings_file_left_in_place_is_never_discarded(tmp_path, monkeypatch):
    from core.data_safety import write_recovery_marker
    from routers import db_recovery
    app_dir = tmp_path / "app"
    app_dir.mkdir()
    cfg = app_dir / "config.json"
    cfg.write_text("{broken", encoding="utf-8")
    write_recovery_marker(app_dir, isolated_path=cfg, reason="could not isolate")
    monkeypatch.setattr(db_recovery, "get_app_data_dir", lambda: app_dir)
    trash = _Trash(tmp_path / "Trash")
    monkeypatch.setattr("send2trash.send2trash", trash)
    client, _ = _app(db_recovery.router)
    for action in ("discard", "recover"):
        assert client.post(f"/api/db-recovery/{action}", json={"isolated_path": str(cfg)}).status_code == 409
    assert cfg.exists() and trash.calls == []
    monkeypatch.setattr(aa, "get_app_data_dir", lambda: app_dir)
    (it,) = aa._collect_db_recovery()
    assert it.dispatch["context"]["variant"] == "in_place"


# ── the other collectors' context ────────────────────────────────────────────

def test_governance_carries_the_rule_checked_and_three_evidence_lines(monkeypatch):
    class _Svc:
        def get_pending_governance(self):
            return {"proposals": [{"id": "GC1", "proposed_rule": "Read before writing",
                                   "checked": "AGENT R15", "occurrence_count": 4,
                                   "evidence": ["e1", "e2", "e3", "e4"]}]}
    monkeypatch.setattr("core.eval_service.get_eval_service", lambda: _Svc())
    (it,) = aa._collect_governance()
    ctx = it.dispatch["context"]
    assert ctx == {"kind": "governance", "proposal_id": "GC1", "rule": "Read before writing",
                   "checked": "AGENT R15", "evidence": ["e1", "e2", "e3"]}


def test_later_puts_a_proposal_off_until_it_is_seen_again(monkeypatch, tmp_path):
    from core import eval_service
    from core.caller_identity import PERSON as P
    monkeypatch.setattr(eval_service, "_governance_defer_path", lambda: tmp_path / "deferred.json")
    count = {"n": 3}

    class _Svc(eval_service.EvalService):
        def __init__(self):
            pass

        def _read_governance_proposals(self):
            return [{"id": "GC1", "gc_id": "GC1", "proposed_rule": "R", "occurrence_count": count["n"]}]
    svc = _Svc()
    monkeypatch.setattr("core.eval_service.get_eval_service", lambda: svc)
    assert [it.id for it in aa._collect_governance()] == ["governance:GC1"]
    assert svc.decide_governance("GC1", "defer", caller=P)["status"] == "deferred"
    assert aa._collect_governance() == []
    count["n"] = 4                     # seen again: asked again
    assert [it.id for it in aa._collect_governance()] == ["governance:GC1"]


def test_a_paused_decision_carries_its_options_and_the_continue_prompt(monkeypatch):
    raw = {"id": "run_dec00001", "_project": "P", "status": "awaiting_human", "profile": "direct",
           "requirement": "do X", "session_id": "sess-1", "pending_decision": "req1",
           "updated_at": "2026-12-14T00:00:00+00:00"}
    monkeypatch.setattr("core.pipeline_metrics.needs_you", lambda *a, **k: True)
    monkeypatch.setattr("core.pipeline_metrics.pause_kind", lambda raw: "decision")
    monkeypatch.setattr(aa, "_run_decision", lambda run_id: {
        "request_id": "req1", "question": "Ship A or B?",
        "options": [{"id": "A", "label": "ship A"}, {"id": "B", "label": "ship B"}]})
    (it,) = aa._collect_paused_runs(pipeline_runs=[raw])
    ctx = it.dispatch["context"]
    assert ctx["state"] == "decision" and ctx["request_id"] == "req1"
    assert [o["id"] for o in ctx["options"]] == ["A", "B"]
    assert "run_dec00001" in ctx["continue_prompt"] and ctx["owner_session_id"] == "sess-1"


def test_a_job_sign_in_item_names_where_the_sign_in_is_renewed(monkeypatch):
    import jobs.scheduler as sch

    class _JS:
        consecutive_failures = 0
        consecutive_auth_failures = 3
        last_error = "ExpiredToken"
        last_run = None

    class _State:
        jobs = {"j1": _JS()}

    monkeypatch.setattr(sch, "load_state", lambda: _State())
    monkeypatch.setattr(sch, "load_jobs", lambda: [])
    (it,) = aa._collect_jobs()
    assert it.dispatch["context"]["kind"] == "job_auth"
    assert it.dispatch["context"]["settings_tab"] == "aws-account"


def test_the_recovery_choices_are_a_control_file_agents_cannot_edit():
    from core import protected_paths
    from core.data_safety import decisions_path
    from config import get_app_data_dir
    rule = protected_paths.db_recovery_rule()
    assert rule in protected_paths.control_rules()
    assert Path(get_app_data_dir()).name in rule
    assert decisions_path(get_app_data_dir()).parent.name in rule


def test_a_planted_marker_entry_never_moves_another_file(recovery, tmp_path):
    """The marker sits in a folder an agent can write: an entry naming a file that is not
    an isolated store beside the stores is never trashed, recovered or swapped in."""
    from core.data_safety import apply_recovery_choices, write_recovery_marker
    app_dir, _isolated, live, trash, client = recovery
    elsewhere = tmp_path / "Documents"
    elsewhere.mkdir()
    planted = [elsewhere / "data.db.corrupt-1", app_dir / "notes.txt.corrupt-1"]
    for p in planted:
        _db(p, ["not yours to move"])
        write_recovery_marker(app_dir, isolated_path=p, reason="planted")
    for p in planted:
        for action in ("discard", "recover"):
            assert client.post(f"/api/db-recovery/{action}", json={"isolated_path": str(p)}).status_code == 404
    marker = app_dir / ".db-recovery-pending.json"
    data = json.loads(marker.read_text())
    for e in data["pending"]:
        e["decision"] = "recover"            # planted straight into the file
    marker.write_text(json.dumps(data))
    apply_recovery_choices(app_dir, live)
    assert all(p.exists() for p in planted) and trash.calls == []


def test_a_planted_skill_copy_record_outside_the_brain_is_never_trashed(kept_copy, tmp_path):
    from core import ddd_native_skills as dns
    copy, trash = kept_copy
    outside = tmp_path / "elsewhere" / "s_ddd-manager"
    shutil.copytree(copy, outside)
    state = json.loads(dns._state_path().read_text())
    rec = dict(next(iter(state["kept"].values())))
    rec["path"] = str(outside)
    state["kept"] = {str(outside): rec}
    dns._state_path().write_text(json.dumps(state))
    assert dns.let_go("Alpha", "s_ddd-manager", copy.parent.parent.parent) == 0
    assert outside.is_dir() and trash.calls == []
