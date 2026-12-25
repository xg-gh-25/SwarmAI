"""The daemon ends the process groups it started (core/process_group) and, after a crash, the
groups a stopped SwarmAI left: main.py's lifespan sweeps the ledger of an owner that is gone and
enables its own before anything spawns, and its teardown ends every group still registered once
the sessions are gone.
"""
from __future__ import annotations

from pathlib import Path


def test_the_daemon_ends_its_groups_at_shutdown_and_sweeps_a_dead_owners_at_start():
    """main.py's lifespan: the ledger is swept and enabled before anything spawns, and the
    teardown ends every group still registered (end_all) after the sessions are gone."""
    import ast
    src = (Path(__file__).resolve().parents[1] / "main.py").read_text(encoding="utf-8")
    tree = ast.parse(src)
    life = next(n for n in ast.walk(tree)
                if isinstance(n, ast.AsyncFunctionDef) and n.name == "lifespan")
    teardown = next(n for n in ast.walk(life)
                    if isinstance(n, ast.AsyncFunctionDef) and n.name == "_lifespan_teardown")
    body = ast.get_source_segment(src, life)
    down = ast.get_source_segment(src, teardown)
    assert "process_group.enable_ledger" in body and "process_group.sweep_ledgers" in body
    assert body.index("process_group.sweep_ledgers") < body.index("kill_all_claude_processes")
    assert "_end_child_groups()" in down
    assert down.index("disconnect_all()") < down.index("_end_child_groups()")
    assert down.index("_end_child_groups()") < down.index("remove_backend_json(")
    # the job system hears of the shutdown before any step takes something away from a
    # running job: that job then leaves no record (jobs/executor.stop_jobs)
    assert down.index('_tell_jobs("stop_jobs")') < down.index("await ")


def test_a_failing_end_of_the_groups_does_not_stop_the_teardown(monkeypatch):
    """end_all raising (or the ledger's removal) is logged and the teardown goes on to
    remove backend.json. When ending the groups failed the ledger is kept: the next start
    sweeps the groups from it."""
    import asyncio
    import main
    calls = []

    def broken(*a, **k):
        calls.append("end_all")
        raise RuntimeError("boom")
    monkeypatch.setattr(main.process_group, "end_all", broken)
    monkeypatch.setattr(main.process_group, "disable_ledger", lambda: calls.append("disable"))
    asyncio.run(main._end_child_groups())
    assert calls == ["end_all"]

    def broken_disable():
        raise OSError("read-only")
    monkeypatch.setattr(main.process_group, "end_all", lambda *a, **k: 0)
    monkeypatch.setattr(main.process_group, "disable_ledger", broken_disable)
    asyncio.run(main._end_child_groups())
