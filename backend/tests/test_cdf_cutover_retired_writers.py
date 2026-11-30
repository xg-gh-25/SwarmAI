"""CDF cutover: the retired writers stay retired, and what they also did still runs.

Tests:
- distillation_hook, user_observer_hook, evolution_maintenance_hook and
  data_point_folding are gone, and nothing registers them (EVOLUTION.md has one
  writer, CDF).
- memory_health reports MEMORY size against the injection budget, not a valve.
- context_health's write-governance check keeps the orphan-section alarm, no caps.
- s_ddd-persist's bundled writer refuses inside SwarmAI and appends elsewhere.
"""
from __future__ import annotations

import importlib.util
from pathlib import Path


BACKEND = Path(__file__).resolve().parents[1]


def test_retired_hook_modules_are_gone_and_unregistered():
    for mod in ("hooks.distillation_hook", "hooks.user_observer_hook",
                "hooks.evolution_maintenance_hook", "hooks.data_point_folding"):
        assert importlib.util.find_spec(mod) is None, mod
    main = (BACKEND / "main.py").read_text(encoding="utf-8")
    assert "DistillationTriggerHook" not in main
    assert "UserObserverHook" not in main
    hooks = (BACKEND / "core" / "session_hooks.py").read_text(encoding="utf-8")
    assert "EvolutionMaintenanceHook" not in hooks


def _day(daily: Path, stem: str, sessions: int, delivered: list[str]) -> None:
    body = "\n".join(f"- {d}" for d in delivered)
    (daily / f"{stem}.md").write_text(
        f"---\nsessions_count: {sessions}\n---\n\n**Delivered:**\n{body}\n", encoding="utf-8")


def test_memory_health_reports_the_size_and_caps_nothing():
    from jobs.handlers.memory_health import _run_integrity_checks

    findings = _run_integrity_checks("## Decisions\n" + "- [DEC01] entry with words\n" * 20000)
    size = next(f for f in findings if f["check"] == "body_size")
    assert size["status"] == "pass" and "injected whole" in size["detail"]


def test_write_governance_keeps_orphan_alarm_without_caps(tmp_path: Path):
    from hooks.context_health_hook import ContextHealthHook

    ctx = tmp_path / ".context"
    ctx.mkdir()
    many = "\n".join(f"- [GL{i:02d}] entry {i}" for i in range(400))
    (ctx / "MEMORY.md").write_text(
        f"# MEMORY\n\n## Guidelines\n{many}\n\n## Distilled\n- stray\n", encoding="utf-8")
    findings = ContextHealthHook()._check_write_governance(ctx)
    assert len(findings) == 1
    assert "orphan '## Distilled'" in findings[0]


def test_ddd_persist_writer_runs_only_outside_swarmai(tmp_path: Path):
    """The locked writer s_ddd-persist ships appends on a host without SwarmAI and
    refuses where SWARM_BACKEND_BIN is set (CDF writes DDD docs there)."""
    import os
    import subprocess
    import sys

    script = BACKEND / "templates" / "ddd-skills" / "s_ddd-persist" / "scripts" / "locked_write.py"
    doc = tmp_path / "TECH.md"
    doc.write_text("# T\n\n## Runtime Traps\n", encoding="utf-8")
    env = {k: v for k, v in os.environ.items() if k != "SWARM_BACKEND_BIN"}
    args = [sys.executable, str(script), "--file", str(doc), "--section", "Runtime Traps",
            "--prepend"]
    outside = subprocess.run(args + ["- **outside** x"], env=env, capture_output=True,
                             text=True, timeout=60)
    assert outside.returncode == 0, outside.stderr
    inside = subprocess.run(args + ["- **inside** y"], env={**env, "SWARM_BACKEND_BIN": "/x"},
                            capture_output=True, text=True, timeout=60)
    assert inside.returncode != 0 and "ingest submit" in inside.stderr
    text = doc.read_text(encoding="utf-8")
    assert "**outside**" in text and "**inside**" not in text
