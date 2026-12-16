"""A Hive task's clone gets its code graph without anyone asking.

Every work order on a Hive (any carrier: Elastic Workers, EC2, an SSH machine) is a new
clone of each repository, and the graph a Brain reads for it is keyed by the clone's path
(``local_roots.hive_db_path``), so it never exists when the task starts. The Brain sync
never carries graphs. So the Hive asks for the clone's graph when it prepares the order
(routers/hive_brains ``prepare_work``), every reader that finds an owned graph with no
database asks for it (``build.request_missing``) and says it is being built, and an
order's release removes the graph of its removed clone (``local_roots.prune_hive_graphs``).

Real git clones in Hive mode and real parses; only the detached build child is replaced
by a recorder (it is the same ``ensure_graph`` the tests then run in this process).
"""
from __future__ import annotations

import asyncio
import subprocess
from pathlib import Path

import pytest


def _git(repo, *args):
    return subprocess.run(["git", "-C", str(repo), "-c", "user.email=a@b.c", "-c", "user.name=T",
                           *args], check=True, capture_output=True, text=True).stdout.strip()


@pytest.fixture
def hive(tmp_path, monkeypatch):
    """A Hive workspace whose Brain P binds acme/app, with the task clone of it."""
    ws = tmp_path / "ws"
    proj = ws / "Projects" / "P"
    proj.mkdir(parents=True)
    (proj / "bindings.yaml").write_text(
        "bindings:\n  - repo: app\n    kind: external\n    clone: https://github.com/acme/app.git\n"
        "    delivery_contract:\n      remote_kind: self-hosted-main\n      build_system: local-script\n"
        "      branch: main\n      review_path: none\n      auto_send: manual-push\n")
    clone = ws / "Hive" / "repos" / "github.com" / "acme" / "app"
    clone.mkdir(parents=True)
    _git(clone, "init", "-q")
    (clone / "a.py").write_text("def f():\n    return 1\n")
    (clone / "b.py").write_text("from a import f\n\n\ndef g():\n    return f()\n")
    _git(clone, "add", "-A")
    _git(clone, "commit", "-qm", "base")
    _git(clone, "remote", "add", "origin", "https://github.com/acme/app.git")
    _git(clone, "update-ref", "refs/remotes/origin/main", "HEAD")     # what a clone has
    monkeypatch.setenv("SWARMAI_MODE", "hive")
    monkeypatch.setattr("config.get_swarmws", lambda: ws)
    monkeypatch.setattr("jobs.paths.PROJECTS_DIR", ws / "Projects")
    monkeypatch.setattr("core.code_intel.build._sync_docs", lambda *a: None)
    from core.code_intel import invalidate_cache
    invalidate_cache()
    yield proj, clone.resolve()
    invalidate_cache()


@pytest.fixture
def asked(monkeypatch):
    """The builds asked for (``request_rebuild``), instead of a detached child."""
    import core.code_intel.build as build
    calls: list[tuple[str, str, Path]] = []

    def _record(project, ref):
        calls.append((project, ref.repo, Path(ref.repo_root)))
        return True
    monkeypatch.setattr(build, "request_rebuild", _record)
    return calls


def test_impact_requests_the_build_of_a_task_clone_with_no_graph(hive, asked, capsys):
    from core.code_intel import impact
    proj, clone = hive
    assert impact.main(["a.py", "--project", "P"]) == 1
    err = capsys.readouterr().err
    assert "being built" in err and "or grep" in err and "no code graph" not in err
    assert asked == [("P", "app", clone)]


def test_after_the_build_impact_answers_from_the_task_clone(hive, asked, capsys):
    """What the requested child runs (``ensure_graph``), then the same question: the answer
    comes from the graph of the task clone, and a current graph asks for nothing."""
    from core.code_intel import impact, load_project_graphs
    from core.code_intel.build import ensure_graph
    proj, clone = hive
    # the binding's own bind-managed clone is not on this Hive: skipped
    assert [(r["repo"], r["action"]) for r in ensure_graph(proj)][0] == ("app", "built")
    ((ref, graph),) = load_project_graphs("P")
    assert Path(ref.repo_root) == clone and graph.get_meta("repo_root") == str(clone)
    assert impact.main(["a.py", "--project", "P"]) == 0
    out = capsys.readouterr().out
    assert "b.py: g" in out
    assert asked == []


def test_no_owned_graph_on_disk_keeps_the_no_code_graph_answer(hive, asked, capsys, tmp_path):
    from core.code_intel import impact
    proj, clone = hive
    clone.rename(tmp_path / "gone")                      # the binding's clone is not here
    assert impact.main(["a.py", "--project", "P"]) == 1
    assert "no code graph" in capsys.readouterr().err
    assert asked == []


def test_changed_analysis_and_recall_request_a_missing_graph(hive, asked, capsys):
    from core.code_intel import analysis, changed
    from core.recall_multi import _project_codeintel_recall
    proj, clone = hive
    (clone / "a.py").write_text("def f(x):\n    return x\n")
    rep = changed.report(clone, project="P")
    assert "being built" in rep.note and "not read by any Brain" not in rep.note
    assert asked == [("P", "app", clone)]
    assert analysis.main(["P"]) == 1
    assert "being built" in capsys.readouterr().err
    assert len(asked) == 2
    assert _project_codeintel_recall("f", "P", refresh=False) == []    # the daemon: nothing
    assert len(asked) == 2
    assert _project_codeintel_recall("f", "P", refresh=True) == []
    assert len(asked) == 3


def test_prepare_work_requests_the_clone_graph_and_survives_a_failure(hive, asked, monkeypatch):
    import core.code_intel.build as build
    from core import hive_workspace
    from routers import hive_brains
    proj, clone = hive
    ws = proj.parent.parent
    order = {"work_id": "so_000000000001", "repos": [{"name": "app", "dir": "Hive/repos/github.com/acme/app"}]}
    monkeypatch.setattr(hive_workspace, "prepare", lambda *a, **k: order)
    monkeypatch.setattr(hive_brains, "_workspace", lambda: ws)
    body = hive_brains.WorkBody(work_id="so_000000000001", repos=[])
    assert asyncio.run(hive_brains.prepare_work(body)) == order
    assert asked == [("P", "app", clone)]

    def _boom(roots):
        raise RuntimeError("no")
    monkeypatch.setattr(build, "prepare_clone_graphs", _boom)
    assert asyncio.run(hive_brains.prepare_work(body)) == order


def test_release_prunes_the_graph_of_a_removed_clone_only(hive, tmp_path, monkeypatch):
    """A released order's clone is gone, so its graph is deleted (with its open store and
    files beside it); a live clone's graph and one being written stay."""
    from core import hive_workspace
    from core.code_intel import load_project_graphs
    from core.code_intel.build import ensure_graph, write_lock
    from core.code_intel.local_roots import hive_db_path, prune_hive_graphs
    proj, clone = hive
    ensure_graph(proj)
    live = hive_db_path(clone)
    assert live.is_file() and load_project_graphs("P")          # open in this process
    other = tmp_path / "other"
    other.mkdir()
    _git(other, "init", "-q")
    (other / "c.py").write_text("def h():\n    return 3\n")
    _git(other, "add", "-A")
    _git(other, "commit", "-qm", "c")
    from core.code_intel import CodeIntelDb
    from core.code_intel.build import build_graph
    gone = CodeIntelDb(db_path=hive_db_path(other), repo="other", repo_root=other)
    build_graph(gone)
    import core.code_intel.build as build
    monkeypatch.setattr(build, "spawn_build", lambda *a, **k: None)
    assert build.request_rebuild("P", gone)                     # its marker and lock file
    assert Path(str(gone.db_path) + ".rebuild-requested.lock").exists()
    assert Path(str(gone.db_path) + ".rebuild-requested").exists()
    import core.code_intel as ci
    from core.code_intel.graph_store import GraphStore
    st = gone.db_path.stat()
    ci._db_graph_cache[str(gone.db_path)] = (GraphStore(gone.db_path), (st.st_dev, st.st_ino))
    subprocess.run(["rm", "-rf", str(other)], check=True)       # the order's clone, released
    with write_lock(gone.db_path, wait=False) as held:          # a build still writing it
        assert held and prune_hive_graphs() == [] and gone.db_path.is_file()
    hive_workspace._remove(proj.parent.parent, "so_000000000002")   # a release
    assert not gone.db_path.exists()
    assert not Path(str(gone.db_path) + ".rebuild-requested").exists()
    assert str(gone.db_path) not in ci._db_graph_cache          # its open store closed
    assert Path(str(gone.db_path) + ".write.lock").exists()     # lock files stay (a waiter)
    assert Path(str(gone.db_path) + ".rebuild-requested.lock").exists()
    assert live.is_file() and load_project_graphs("P")


def _clone_of(ws: Path, name: str) -> Path:
    clone = ws / "Hive" / "repos" / "github.com" / "acme" / name
    clone.mkdir(parents=True)
    _git(clone, "init", "-q")
    (clone / "m.py").write_text("def k():\n    return 4\n")
    _git(clone, "add", "-A")
    _git(clone, "commit", "-qm", "base")
    _git(clone, "remote", "add", "origin", f"https://github.com/acme/{name}.git")
    _git(clone, "update-ref", "refs/remotes/origin/main", "HEAD")
    return clone.resolve()


def test_impact_asks_for_a_missing_graph_while_another_answers(hive, asked, capsys, monkeypatch):
    """A Brain binding two repos, one graph built and the other not: the built one
    answers, and the missing one is asked for and named."""
    from core.code_intel import impact
    from core.code_intel.build import ensure_graph
    proj, clone = hive
    ensure_graph(proj, repo="app")
    f = proj / "bindings.yaml"
    f.write_text(f.read_text() + "  - repo: lib\n    kind: external\n    clone: https://github.com/acme/lib.git\n"
                 "    delivery_contract:\n      remote_kind: self-hosted-main\n      build_system: local-script\n"
                 "      branch: main\n      review_path: none\n      auto_send: manual-push\n")
    lib = _clone_of(proj.parent.parent, "lib")
    assert impact.main(["a.py", "--project", "P"]) == 0
    captured = capsys.readouterr()
    assert "b.py: g" in captured.out and "graph of lib is being built" in captured.err
    assert asked == [("P", "lib", lib)]
    from core.recall_multi import _project_codeintel_recall
    _project_codeintel_recall("g", "P", refresh=True)          # cognition find's code leg
    assert asked == [("P", "lib", lib)] * 2
    def _boom(*a, **k):
        raise RuntimeError("no")
    monkeypatch.setattr("core.code_intel.build.request_missing", _boom)
    hits = _project_codeintel_recall("g", "P", refresh=True)  # asking fails: app still answers
    assert any(h.get("repo") == "app" for h in hits)


def test_prepare_work_asks_nothing_for_a_clone_no_brain_binds(hive, asked, monkeypatch):
    from core import hive_workspace
    from routers import hive_brains
    proj, clone = hive
    ws = proj.parent.parent
    _clone_of(ws, "other")
    order = {"work_id": "so_000000000003", "repos": [{"name": "other", "dir": "Hive/repos/github.com/acme/other"}]}
    monkeypatch.setattr(hive_workspace, "prepare", lambda *a, **k: order)
    monkeypatch.setattr(hive_brains, "_workspace", lambda: ws)
    body = hive_brains.WorkBody(work_id="so_000000000003", repos=[])
    assert asyncio.run(hive_brains.prepare_work(body)) == order
    assert asked == []


def test_prune_takes_a_dead_build_and_never_follows_a_link(hive, tmp_path, monkeypatch):
    """A graph file that records no repo_root: kept while another process writes it (a
    first build running), removed once nobody does (a build that died). A link, as the
    folder or as a graph file in it, is never followed or removed."""
    import sqlite3
    from core.code_intel.build import write_lock
    from core.code_intel.local_roots import _bindings_root, prune_hive_graphs
    folder = _bindings_root() / "hive"
    folder.mkdir(parents=True, exist_ok=True)
    dead = folder / "0000000000000001.code_intel.db"
    conn = sqlite3.connect(dead)
    conn.execute("CREATE TABLE graph_meta (key TEXT PRIMARY KEY, value TEXT)")
    conn.commit()
    conn.close()
    with write_lock(dead, wait=False) as held:                 # its build is running
        assert held and prune_hive_graphs() == [] and dead.is_file()
    assert prune_hive_graphs() == [dead] and not dead.exists()  # it died
    # a graph file that is a link to a file elsewhere: neither it nor its target goes
    target = tmp_path / "target.code_intel.db"
    target.write_bytes(b"")
    link = folder / "0000000000000002.code_intel.db"
    link.symlink_to(target)
    assert prune_hive_graphs() == [] and link.is_symlink() and target.is_file()
    # the folder itself a link: nothing in it is read
    link.unlink()
    elsewhere = tmp_path / "elsewhere"
    folder.rename(elsewhere)
    folder.symlink_to(elsewhere)
    orphan = elsewhere / "0000000000000003.code_intel.db"
    conn = sqlite3.connect(orphan)
    conn.execute("CREATE TABLE graph_meta (key TEXT PRIMARY KEY, value TEXT)")
    conn.commit()
    conn.close()
    assert prune_hive_graphs() == [] and orphan.is_file()
