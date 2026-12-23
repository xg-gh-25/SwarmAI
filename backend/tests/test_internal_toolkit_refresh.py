"""An internal toolkit update reaches the next session (core.internal_toolkit_refresh).

1. A toolkit changed since the last refresh: every internal Brain's unmodified copy is
   refreshed, the workspace projection is rebuilt, the digest is recorded.
2. Unchanged: nothing runs again.
3. Another change: it runs again.
4. A Brain that is not internal is left alone.
5. On a Hive, or with no toolkit, nothing runs.
6. A provisioning failure never stops the session and is not retried for the same toolkit.
7. Every process start runs it first, the early spawn included.

A temp toolkit (the test's own data dir) and a temp workspace, made-up names only.
"""
import asyncio
import json
from pathlib import Path

import pytest

from core import internal_toolkit as tk
from core import internal_toolkit_refresh as itr

SKILL = tk.PRIVATE_SKILL_PREFIX + "example-build"
BINDING = ("bindings:\n  - repo: Pkg\n    kind: internal\n    clone: 'git://x'\n"
           "    delivery_contract:\n      remote_kind: code-amazon-cr\n      build_system: none\n"
           "      branch: mainline\n")


def _skill(text: str) -> None:
    d = tk.skills_dir() / SKILL
    d.mkdir(parents=True, exist_ok=True)
    (d / "SKILL.md").write_text(f"---\nname: {SKILL}\n---\n{text}\n", encoding="utf-8")


def _toolkit(text: str = "v1") -> None:
    _skill(text)
    (tk.toolkit_dir() / "gates").mkdir(parents=True, exist_ok=True)
    (tk.toolkit_dir() / "toolkit.toml").write_text(
        "[internal_brain]\n" f"skills = {json.dumps([SKILL])}\n" "gates = []\n", encoding="utf-8")


def _brain(ws: Path, name: str, internal: bool = True) -> Path:
    d = ws / "Projects" / name
    (d / "4-capabilities").mkdir(parents=True)
    (d / "3-gates").mkdir()
    if internal:
        (d / "bindings.yaml").write_text(BINDING, encoding="utf-8")
    return d


def _copy(d: Path) -> str:
    return (d / "4-capabilities" / SKILL / "SKILL.md").read_text(encoding="utf-8")


@pytest.fixture
def world(tmp_path, monkeypatch):
    ws = tmp_path / "ws"
    ws.mkdir()
    projected = []

    async def fake_refresh(workspace, why=""):
        projected.append((Path(workspace), why))
    import core.projection_layer as pl
    monkeypatch.setattr(pl, "refresh_workspace_skills", fake_refresh)
    monkeypatch.setattr(itr, "_lock", None)
    return ws, projected


def test_a_changed_toolkit_refreshes_internal_brains_and_the_projection_once(world):
    ws, projected = world
    _toolkit("v1")
    corp = _brain(ws, "Corp")
    assert asyncio.run(itr.ensure_current(ws)) is True       # first sight: copies it
    assert "v1" in _copy(corp) and len(projected) == 1
    assert asyncio.run(itr.ensure_current(ws)) is False      # unchanged: nothing
    assert len(projected) == 1
    _skill("v2")                                              # the toolkit is updated
    assert asyncio.run(itr.ensure_current(ws)) is True
    assert "v2" in _copy(corp) and len(projected) == 2
    assert projected[-1] == (ws, "internal toolkit update")


def test_a_brain_that_is_not_internal_is_left_alone(world):
    ws, _ = world
    _toolkit()
    other = _brain(ws, "Open", internal=False)
    assert asyncio.run(itr.ensure_current(ws)) is True
    assert not (other / "4-capabilities" / SKILL).exists()


def test_nothing_runs_on_a_hive_or_without_a_toolkit(world, monkeypatch):
    ws, projected = world
    assert asyncio.run(itr.ensure_current(ws)) is False      # no toolkit installed
    _toolkit()
    monkeypatch.setenv("SWARMAI_MODE", "hive")
    assert asyncio.run(itr.ensure_current(ws)) is False
    assert projected == []


def test_a_provisioning_failure_never_stops_the_session_and_is_not_retried(world, monkeypatch):
    ws, projected = world
    _toolkit()
    _brain(ws, "Corp")
    import core.internal_provisioning as ip

    def boom(*a, **k):
        raise RuntimeError("manifest cannot be used")
    monkeypatch.setattr(ip, "provision", boom)
    assert asyncio.run(itr.ensure_current(ws)) is True       # ran, logged, projection rebuilt
    assert asyncio.run(itr.ensure_current(ws)) is False      # same toolkit: not again
    assert len(projected) == 1


@pytest.mark.parametrize("entry", ["spawn", "early_spawn"])
def test_every_process_start_refreshes_before_the_process_starts(world, monkeypatch, entry):
    """A session's process starts through SessionUnit._spawn_client, from _spawn and from the
    early spawn alike; the refresh runs in it, before the spawn budget check and the CLI."""
    from core import session_unit as su
    order = []

    class Stop(Exception):
        pass

    async def fake_ensure(workspace):
        order.append("refresh")
        return False

    async def fake_budget(self):
        order.append("budget")
        raise Stop()

    async def no_preflight(self):
        return False
    monkeypatch.setattr(itr, "ensure_current", fake_ensure)
    monkeypatch.setattr(su.SessionUnit, "_check_spawn_budget", fake_budget)
    monkeypatch.setattr(su.SessionUnit, "_credential_preflight", no_preflight)
    unit = su.SessionUnit.__new__(su.SessionUnit)
    run = (su.SessionUnit._spawn(unit, options=None) if entry == "spawn"
           else su.SessionUnit._early_spawn_job(unit, None, None))
    with pytest.raises(Stop):
        asyncio.run(run)
    assert order == ["refresh", "budget"]