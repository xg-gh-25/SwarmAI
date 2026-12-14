"""Wiring closeout tests — the built engines are now reachable from user entries.

Covers the E2E flow-review gaps: POST /api/library/mounts (register + index by
kind), GET /api/library/search (recall path), and the click→index→recall loop.
The freshness JOB + the s_library SKILL are verified separately (job registry test
below; the skill is a thin CLI over the same core fns already tested).
"""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient


@pytest.fixture
def client(tmp_path, monkeypatch):
    """FastAPI client with the library router + tmp DB/workspace wired in."""
    db_path = tmp_path / "data.db"
    kdir = tmp_path / "Knowledge"; kdir.mkdir()
    mounts_root = tmp_path / "Knowledge" / "Library" / "mounts"

    # Point every workspace dependency at the tmp tree.
    monkeypatch.setattr("jobs.paths.DB_PATH", db_path, raising=False)
    monkeypatch.setattr("core.library_mounts._mounts_dir", lambda: mounts_root)
    # _knowledge_dir() reads initialization_manager — point it at tmp.
    import routers.library_api as lib
    monkeypatch.setattr(lib, "_knowledge_dir", lambda: kdir)
    # DB_PATH is imported inside functions via `from jobs.paths import DB_PATH`,
    # so patch the source attribute (already done above); ensure the module the
    # endpoint imports sees it.
    import jobs.paths as jp
    monkeypatch.setattr(jp, "DB_PATH", db_path, raising=False)
    # open_vec_db() binds _DEFAULT_DB_PATH at IMPORT (from jobs.paths) — patching
    # jobs.paths after the fact doesn't reach it, so index_docs_mount + _recall_library
    # would hit the REAL data.db. Patch the captured default so the docs FTS5 chunks
    # land in the tmp DB (run_3f837bdd integration isolation).
    import core.vec_db as vdb
    monkeypatch.setattr(vdb, "_DEFAULT_DB_PATH", db_path, raising=False)

    # A mount is indexed by a child process (the daemon never parses); here the
    # child's entrypoint runs in this process, in place of the spawn, so the full loop
    # mount → index → search is still driven for real.
    import core.code_intel.build as build
    import core.library_mounts as lm
    children = []

    def run_child(args):
        children.append(args)
        assert args[:2] == ["-m", "core.library_mounts"] and args[2] in ("index-code", "index-docs"), args
        assert lm.main(args[2:]) == 0
    monkeypatch.setattr(build, "spawn_child", run_child)

    from routers.library_api import router
    app = FastAPI()
    app.include_router(router)
    c = TestClient(app)
    c.children = children
    return c


def _make_code_dir(root: Path) -> Path:
    d = root / "ext-repo"; d.mkdir()
    # A REPO marker (pyproject.toml) — judge_mount_kind judges by repo-ness now
    # (run_139d7652), not "contains any source file"; a lone .py without a marker
    # would (correctly) be docs.
    (d / "pyproject.toml").write_text("[project]\nname='ext-repo'\n")
    (d / "widget.py").write_text(
        "def compute_widget_score(x):\n    return x * 2\n\nclass WidgetEngine:\n    pass\n"
    )
    return d


def test_post_mount_code_registers_and_indexes(client, tmp_path):
    """AC1+AC2: +Add Folder → POST /mounts judges code, registers, indexes,
    returns a real id+status (NOT a 404)."""
    ext = _make_code_dir(tmp_path)
    resp = client.post(f"/api/library/mounts?path={ext}&scope=SwarmAI")
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["kind"] == "code"
    assert body["status"] == "indexing" and body["id"]
    assert client.children == [["-m", "core.library_mounts", "index-code", body["id"]]]


def test_post_mount_docs_indexes_content_at_mount_time(client, tmp_path):
    """AC1+AC2 (B1, run_3f837bdd): a docs dir is CHUNKED into FTS5 at mount time by
    its index child — no chat handoff, no briefing. The answer says indexing; the
    child (run here in place of the spawn) stamps the mount once its chunks land."""
    d = tmp_path / "docs"; d.mkdir()
    (d / "note.md").write_text("# Widget plan\n\nShip the widget scoring engine in Q3.\n")
    resp = client.post(f"/api/library/mounts?path={d}")
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["kind"] == "docs"
    assert body["status"] == "indexing"
    assert "next" not in body  # no chat handoff anymore
    assert client.children[-1] == ["-m", "core.library_mounts", "index-docs", body["id"]]
    listed = client.get("/api/library/mounts").json()["mounts"]
    assert [m["last_synced"] is not None for m in listed if m["id"] == body["id"]] == [True]


def test_a_mounted_repos_readme_surfaces_in_search_as_its_live_file(client, tmp_path):
    """A code mount's documentation is indexed with its symbol graph, and the search
    hit resolves its mount:<id>/ key to the live README so a click opens it."""
    ext = _make_code_dir(tmp_path)
    (ext / "README.md").write_text("# ext-repo\n\nInstall it with the pelicanforge tool.\n")
    r = client.post(f"/api/library/mounts?path={ext}&scope=SwarmAI")
    assert r.status_code == 200 and r.json()["kind"] == "code", r.text
    body = client.get("/api/library/search?q=pelicanforge&scope=SwarmAI").json()
    sources = [h["source"] for h in body["hits"] if h["mount_id"] == r.json()["id"]]
    assert str(ext / "README.md") in sources, body


def test_mounted_docs_surfaces_in_search(client, tmp_path):
    """AC4 full loop: mount a docs dir via the endpoint, then GET /search finds its
    CONTENT through the real recall path — zero new recall code, no briefing."""
    d = tmp_path / "notes"; d.mkdir()
    (d / "roadmap.md").write_text("# Roadmap\n\nThe flywheel strategy drives adoption.\n")
    (d / "raw.txt").write_text("plaintext note: flywheel metrics dashboard\n")
    r = client.post(f"/api/library/mounts?path={d}&scope=SwarmAI")
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "indexing"
    assert client.children and client.children[-1][2] == "index-docs"
    resp = client.get("/api/library/search?q=flywheel&scope=SwarmAI")
    assert resp.status_code == 200, resp.text
    body = resp.json()
    blob = " ".join((h.get("source", "") + h.get("title", "")).lower() for h in body["hits"])
    assert "flywheel" in blob or "roadmap" in blob or "mount:" in blob, f"expected a docs hit, got {body}"


def test_post_mount_rejects_a_file(client, tmp_path):
    """NEGATIVE: a single file is not a mount (goes to the Inbox) → 400."""
    f = tmp_path / "solo.md"; f.write_text("x")
    resp = client.post(f"/api/library/mounts?path={f}")
    assert resp.status_code == 400


def test_mounted_code_surfaces_in_search(client, tmp_path):
    """AC2 full loop: mount a code dir via the endpoint, then GET /search finds its
    symbol through the real recall path."""
    ext = _make_code_dir(tmp_path)
    client.post(f"/api/library/mounts?path={ext}&scope=SwarmAI")
    resp = client.get("/api/library/search?q=widget&scope=SwarmAI")
    assert resp.status_code == 200, resp.text
    body = resp.json()
    names = " ".join(h["title"].lower() for h in body["hits"])
    assert "widget" in names, f"expected a widget hit, got {body}"


def test_search_empty_query_returns_empty(client):
    resp = client.get("/api/library/search?q=%20&scope=SwarmAI")
    assert resp.status_code == 200
    assert resp.json()["hits"] == []


def test_global_mount_visible_from_any_project_scope(client, tmp_path):
    """Gate-2 #2: a mount registered GLOBAL (the +Add Folder default) must surface
    in recall under ANY active project scope — not only 'SwarmAI'."""
    ext = _make_code_dir(tmp_path)
    client.post(f"/api/library/mounts?path={ext}")  # no scope → GLOBAL default
    # search under a DIFFERENT active project → still finds it (union with GLOBAL)
    resp = client.get("/api/library/search?q=widget&scope=SomeOtherProject")
    assert resp.status_code == 200, resp.text
    names = " ".join(h["title"].lower() for h in resp.json()["hits"])
    assert "widget" in names, f"GLOBAL mount invisible from other scope: {resp.json()}"


def test_mount_rejects_system_path(client):
    """Gate-2 #1: a protected system dir cannot be mounted (exfiltration guard),
    consistent with the Inbox endpoint."""
    resp = client.post("/api/library/mounts?path=/etc")
    assert resp.status_code == 400
    assert "system" in resp.json()["detail"].lower()


def test_normalize_hit_source():
    """BUG fix: library-domain search hits carry a Knowledge-relative source WITHOUT
    the `Knowledge/` prefix (from knowledge_store.source_file = 'Notes/x.md'), so the
    frontend swarm:open-file → /workspace/file/resolve 404s. _normalize_hit_source
    prefixes ONLY library-domain relative paths; codeintel/mount/absolute/already-
    prefixed/empty are left untouched (domain-scoped guard, Gate-1 SSA verified)."""
    from routers.library_api import _normalize_hit_source

    # library + bare relative → prefixed (the fix)
    assert _normalize_hit_source("library", "Notes/2026-x.md") == "Knowledge/Notes/2026-x.md"
    assert _normalize_hit_source("library", "DailyActivity/2026-07-14.md") == "Knowledge/DailyActivity/2026-07-14.md"
    # library + already-prefixed → unchanged (no double prefix)
    assert _normalize_hit_source("library", "Knowledge/Notes/x.md") == "Knowledge/Notes/x.md"
    # library + absolute → unchanged (docs-mount future case)
    assert _normalize_hit_source("library", "/Users/x/ext/doc.md") == "/Users/x/ext/doc.md"
    # library + empty → unchanged (no bare 'Knowledge/')
    assert _normalize_hit_source("library", "") == ""
    # codeintel (project-relative, resolves via Stage 2) → unchanged
    assert _normalize_hit_source("codeintel", "backend/foo.py") == "backend/foo.py"
    # codeintel absolute (mount) → unchanged
    assert _normalize_hit_source("codeintel", "/abs/mount/foo.py") == "/abs/mount/foo.py"


def test_library_search_prefixes_library_source(client, monkeypatch):
    """Endpoint wiring: /search must emit library-domain hits with a Knowledge/-prefixed
    (resolvable) `source`, while leaving codeintel `file_path` untouched. Mock the
    recall_all boundary (not the DB) so the assertion is about the endpoint's output
    contract, not FTS seeding."""
    from types import SimpleNamespace
    import core.recall_multi as rm

    def fake_recall_all(q, project=None, domains=()):  # noqa: ARG001
        return SimpleNamespace(buckets={
            # library hit: bare Knowledge-relative source (the bug shape)
            "library": [{"heading": "Widget note", "source": "Notes/widget.md", "content": "…"}],
            # codeintel hit: no `source`, project-relative file_path (Stage-2 resolvable)
            "codeintel": [{"name": "widget_fn", "file_path": "backend/foo.py"}],
        })
    # endpoint does `from core.recall_multi import recall_all` INSIDE the fn → patch the source
    monkeypatch.setattr(rm, "recall_all", fake_recall_all, raising=False)

    resp = client.get("/api/library/search?q=widget&scope=SwarmAI")
    assert resp.status_code == 200, resp.text
    hits = {h["domain"]: h for h in resp.json()["hits"]}
    assert hits["library"]["source"] == "Knowledge/Notes/widget.md", "library source not prefixed"
    assert hits["codeintel"]["source"] == "backend/foo.py", "codeintel source must NOT be prefixed"


def test_freshness_job_is_registered():
    """AC5: the library-freshness job is in the system job registry with the right type."""
    from jobs.system_jobs import SYSTEM_JOBS
    job = next((j for j in SYSTEM_JOBS if j.id == "library-freshness"), None)
    assert job is not None, "library-freshness job not registered"
    assert job.type == "library_freshness"
    assert job.enabled


def test_freshness_handler_runs_on_empty(monkeypatch, tmp_path):
    """AC5: the handler runs without a DB (no mounts) — success, not a crash."""
    monkeypatch.setattr("jobs.paths.DB_PATH", tmp_path / "nope.db", raising=False)
    import jobs.paths as jp
    monkeypatch.setattr(jp, "DB_PATH", tmp_path / "nope.db", raising=False)
    from jobs.handlers.library_freshness import run_library_freshness
    result = run_library_freshness()
    assert result["status"] == "success"
