"""The eval gate binds freshness to the product code tree and trusts no report's own
claim about when it ran.

Before: the digest covered only the eval machinery (a product change outside it left a
green report fresh), and the deciding report was the newest by its own ``triggered_at``,
so a report claiming a later time outranked a red one on the same code.
"""
from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

import scripts.ci_eval_gate as gate
from scripts import eval_runner as er


def _git(root: Path, *args: str) -> None:
    subprocess.run(["git", "-C", str(root), *args], check=True, capture_output=True)


@pytest.fixture
def repo(tmp_path):
    root = tmp_path / "repo"
    (root / "backend" / "core").mkdir(parents=True)
    (root / "backend" / "core" / "session_router.py").write_text("ROUTE = 1\n")
    (root / "desktop" / "src").mkdir(parents=True)
    (root / "desktop" / "src" / "App.tsx").write_text("export const x = 1\n")
    (root / "docs").mkdir()
    (root / "docs" / "design.md").write_text("# design\n")
    _git(root, "init", "-q")
    _git(root, "add", ".")
    return root


def test_product_change_makes_report_stale(tmp_path, repo):
    ws = tmp_path / "ws"
    ws.mkdir()
    before = er.compute_code_digest(ws, code_root=repo)
    (repo / "docs" / "design.md").write_text("# design, revised\n")
    assert er.compute_code_digest(ws, code_root=repo) == before, "a docs edit keeps it fresh"
    (repo / "backend" / "core" / "session_router.py").write_text("ROUTE = 2\n")
    after_backend = er.compute_code_digest(ws, code_root=repo)
    assert after_backend != before, "a product change outside the eval code makes it stale"
    (repo / "desktop" / "src" / "App.tsx").write_text("export const x = 2\n")
    assert er.compute_code_digest(ws, code_root=repo) != after_backend


def test_digest_outside_a_checkout_never_matches(tmp_path):
    ws = tmp_path / "ws"
    ws.mkdir()
    plain = tmp_path / "plain"
    plain.mkdir()
    assert er.compute_code_digest(ws, code_root=plain) != er.compute_code_digest(ws, code_root=plain)


def _report(hist: Path, name: str, **kw) -> None:
    rep = {"code_digest": "NOW", "negatives_ran": True, "cases": [],
           "bvt": {"green": True, "total": 3, "passed": 3, "failed": 0, "error": 0},
           "redline": {"violated": False}, "release": {"verdict": "release", "reason": "ok"},
           "triggered_by": "manual", "triggered_at": "2026-11-01T00:00:00+00:00"}
    rep.update(kw)
    (hist / name).write_text(json.dumps(rep))


@pytest.fixture
def hist(tmp_path, monkeypatch):
    monkeypatch.setattr(gate, "compute_code_digest", lambda root: "NOW")
    monkeypatch.setattr(er, "load_merged_golden_set", lambda root: {"cases": []})
    h = er._eval_history_dir(tmp_path)
    return tmp_path, h


def test_red_on_current_tree_blocks_whatever_its_time(hist):
    root, h = hist
    _report(h, "red.json", triggered_at="2026-11-01T00:00:00+00:00",
            bvt={"green": False, "total": 3, "passed": 2, "failed": 1, "error": 0})
    _report(h, "green.json", triggered_at="2099-01-01T00:00:00+00:00")
    code, msg = gate.check_gate(root)
    assert code == 1 and "Eval/EvalHistory/red.json" in msg, msg     # how to clear a flake
    _report(h, "red.json", triggered_at="2026-11-01T00:00:00+00:00",
            redline={"violated": True, "violations": [{"id": "RL1"}]})
    code, msg = gate.check_gate(root)
    assert code == 1 and "RL1" in msg


def test_green_reports_on_current_tree_pass(hist):
    root, h = hist
    _report(h, "a.json")
    _report(h, "canary.json", negatives_ran=False, triggered_by="canary")
    _report(h, "stale-red.json", code_digest="OLD",
            bvt={"green": False, "total": 3, "passed": 0, "failed": 3, "error": 0})
    code, msg = gate.check_gate(root)
    assert code == 0, msg


def test_only_stale_full_reports_block_as_stale(hist):
    root, h = hist
    _report(h, "old.json", code_digest="OLD", triggered_at="2099-01-01T00:00:00+00:00")
    code, msg = gate.check_gate(root)
    assert code == 1 and "stale" in msg
