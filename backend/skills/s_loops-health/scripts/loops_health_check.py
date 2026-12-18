#!/usr/bin/env python3
"""Self-Loops Health Engine — diagnostics on the context files, MEMORY.md and
infrastructure, plus the P0 probe check.

Scans the context files, MEMORY.md, DailyActivity and Projects/, and reports what it
found. It changes nothing (``--auto-fix`` is accepted and ignored).

Usage:
    python loops_health_check.py                      # Markdown report to stdout
    python loops_health_check.py --json               # JSON for programmatic use
    python loops_health_check.py --output-dir DIR     # Write report to DIR
"""

import json
import os
import re
import subprocess
import sys
import time
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from pathlib import Path


# ─── Paths ───────────────────────────────────────────────────────────────────

def _swarmws() -> Path:
    """The SwarmWS root, resolved exactly as backend config.get_swarmws (a skill script
    cannot import backend config): SWARM_WORKSPACE, then $SWARM_DATA_DIR/SwarmWS, then
    ~/.swarm-ai/SwarmWS."""
    value = os.environ.get("SWARM_WORKSPACE", "").strip()
    if value:
        return Path(os.path.expanduser(value))
    return Path(os.environ.get("SWARM_DATA_DIR") or Path.home() / ".swarm-ai") / "SwarmWS"

WORKSPACE = _swarmws()
CONTEXT_DIR = WORKSPACE / ".context"
KNOWLEDGE_DIR = WORKSPACE / "Knowledge"
PROJECTS_DIR = WORKSPACE / "Projects"
HISTORY_FILE = WORKSPACE / ".loops-health-history.json"

# Subprocess timeout per check (PE-11)
CHECK_TIMEOUT = 10

# ─── MEMORY.md live structure ─────────────────────────────────────────────────
# The MEMORY.md sections the dedup check (M6) scans.
# Entries look like:  - [DEC01] ... | ..., 2026-06-25, ...
MEMORY_ENTRY_SECTIONS = ("Decisions", "Guidelines", "Pitfalls", "Corrections")

# Probe self-validation registry: (probe_id, file, anchor_substring). If an
# anchor is missing the corpus structure drifted out from under the probe →
# emit a P0 finding instead of silently false-passing/failing. Add a row when
# a check starts depending on a new section/marker.
PROBE_REGISTRY = [
    ("M6", "MEMORY.md", "## Decisions"),
]


# ─── Data Classes ────────────────────────────────────────────────────────────

@dataclass
class Finding:
    """A single health check result."""
    id: str
    name: str
    dimension: str
    status: str = "pass"  # pass | warn | fail | n/a
    detail: str = ""


@dataclass
class HealthReport:
    findings: list[Finding] = field(default_factory=list)
    timestamp: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())

    @property
    def scores(self) -> dict[str, int]:
        dims: dict[str, list[Finding]] = {}
        for f in self.findings:
            dims.setdefault(f.dimension, []).append(f)
        result = {}
        for dim, checks in dims.items():
            scorable = [c for c in checks if c.status != "n/a"]
            if not scorable:
                continue  # PE-5: exclude all-n/a dimensions
            passed = sum(1 for c in scorable if c.status == "pass")
            result[dim] = int(passed / len(scorable) * 100)
        return result

    @property
    def overall_score(self) -> int:
        scores = self.scores
        return min(scores.values()) if scores else 0

    @property
    def found_count(self) -> int:
        return sum(1 for f in self.findings if f.status != "pass")



# ─── Engine ──────────────────────────────────────────────────────────────────

class SelfLoopsHealthEngine:
    """Main health check engine. Scans and reports; changes nothing."""

    def __init__(self):
        self.report = HealthReport()

    def run(self) -> HealthReport:
        self._validate_probes()
        self._check_context()
        self._check_memory()
        self._check_infrastructure()

        self._record_history()
        return self.report

    # ─── Dimension 0: Probe Self-Validation ──────────────────────────────────

    def _validate_probes(self):
        """Q0-style guardrail: before trusting any memory probe,
        assert its anchor section/marker still exists in the live corpus.

        A drifted anchor (corpus restructured) makes downstream greps return
        empty → false-pass. This check converts that
        silent failure into a loud P0 finding naming the drifted target, so the
        skill's own probes are validated before the skill validates the system."""
        drifted = []
        cache = {}
        for probe_id, fname, anchor in PROBE_REGISTRY:
            content = cache.get(fname)
            if content is None:
                content = self._read_safe(CONTEXT_DIR / fname)
                cache[fname] = content
            if anchor not in content:
                drifted.append(f"{probe_id}: '{anchor}' missing in {fname}")
        self.report.findings.append(Finding(
            id="P0", name="Probe self-validation", dimension="meta",
            status="pass" if not drifted else "fail",
            detail="All probe anchors present" if not drifted
            else "DRIFTED — probes target stale structure: " + "; ".join(drifted),
        ))

    # ─── Dimension 1: Self-Context ───────────────────────────────────────────

    def _check_context(self):
        # C1: All context files present (count derived from `expected` below)
        # PROJECTS.md removed 2026-08-14 (in-prompt index deleted) — no longer a context file.
        expected = [
            "SWARMAI.md", "IDENTITY.md", "SOUL.md", "AGENT.md", "USER.md",
            "STEERING.md", "TOOLS.md", "MEMORY.md", "EVOLUTION.md",
        ]
        missing = [f for f in expected if not (CONTEXT_DIR / f).exists()]
        self.report.findings.append(Finding(
            id="C1", name="Context files present", dimension="context",
            status="pass" if not missing else "fail",
            detail=f"{len(expected) - len(missing)}/{len(expected)}" + (f", missing: {missing}" if missing else ""),
        ))

        # C4: Uncommitted context
        uncommitted = self._git_cmd(["git", "status", "--porcelain", ".context/"], WORKSPACE)
        uncommitted_files = [l.strip() for l in uncommitted.split("\n") if l.strip()]
        self.report.findings.append(Finding(
            id="C4", name="Uncommitted context", dimension="context",
            status="pass" if not uncommitted_files else "warn",
            detail=f"{len(uncommitted_files)} files" + (f": {uncommitted_files[:2]}" if uncommitted_files else ""),
        ))

    # ─── Dimension 2: Self-Memory ────────────────────────────────────────────

    def _check_memory(self):
        memory = self._read_safe(CONTEXT_DIR / "MEMORY.md")

        # M6: Content dedup — detect duplicate entries in MEMORY.md body.
        # Live 7-type entries are "- [<TYPE><nn>] <title> | ..." — a bracketed type
        # code plus a zero-padded ordinal;
        # a repeated entry id OR repeated leading title indicates distillation
        # promoted the same item twice. (Legacy bold-title scan over Lessons
        # Learned/Key Decisions no longer applies — those sections were removed.)
        dupes_found: list[str] = []
        for section_name in MEMORY_ENTRY_SECTIONS:
            section = self._extract_section(memory, f"## {section_name}", "## ")
            ids_seen: dict[str, int] = {}
            for line in section.split("\n"):
                m = re.match(r"\s*- \[([A-Z]+\d+)\]\s*(.+?)(?:\s*\||$)", line)
                if m:
                    key = m.group(1).strip().lower()  # entry id, e.g. dec01
                    if key in ids_seen:
                        dupes_found.append(f"{section_name}: '[{m.group(1)}]'")
                    else:
                        ids_seen[key] = 1
        self.report.findings.append(Finding(
            id="M6", name="Content dedup", dimension="memory",
            status="pass" if not dupes_found else "warn",
            detail=", ".join(dupes_found[:3]) if dupes_found else "No duplicates",
        ))

    # ─── Infrastructure ──────────────────────────────────────────────────────

    def _check_infrastructure(self):
        # I2: DailyActivity today
        da_today = KNOWLEDGE_DIR / "DailyActivity" / f"{date.today().isoformat()}.md"
        self.report.findings.append(Finding(
            id="I2", name="DailyActivity today", dimension="infrastructure",
            status="pass" if da_today.exists() else "warn",
            detail="Exists" if da_today.exists() else "Not yet created (created on session close)",
        ))

        # I5: Stale locks
        lock_files = list(WORKSPACE.glob(".*.lock")) + list(CONTEXT_DIR.glob("*.lock"))
        stale_locks = [
            lf for lf in lock_files
            if lf.exists() and (time.time() - lf.stat().st_mtime) > 3600
        ]
        self.report.findings.append(Finding(
            id="I5", name="Stale locks", dimension="infrastructure",
            status="pass" if not stale_locks else "warn",
            detail=f"{len(stale_locks)} stale lock files" if stale_locks else "No stale locks",
        ))

        # I6: Stale paused pipelines — paused >14d with feature already shipped in git
        stale_pipelines = self._find_stale_pipelines()
        self.report.findings.append(Finding(
            id="I6", name="Stale pipelines", dimension="infrastructure",
            status="pass" if not stale_pipelines else "warn",
            detail=f"{len(stale_pipelines)} paused pipelines with shipped features" if stale_pipelines else "No stale pipelines",
        ))

    def _find_stale_pipelines(self) -> list[dict]:
        """Find paused pipelines >14d old where the feature appears shipped in git.

        Scans ALL projects (not just SwarmAI) for stale paused runs.
        """
        stale = []
        if not PROJECTS_DIR.is_dir():
            return stale
        cutoff = (date.today() - timedelta(days=14)).isoformat()
        for project_dir in PROJECTS_DIR.iterdir():
            artifacts_dir = project_dir / ".artifacts" / "runs"
            if not artifacts_dir.is_dir():
                continue
            for run_dir in artifacts_dir.iterdir():
                run_file = run_dir / "run.json"
                if not run_file.exists():
                    continue
                try:
                    run_data = json.loads(run_file.read_text())
                except (json.JSONDecodeError, OSError):
                    continue
                if run_data.get("status") != "paused":
                    continue
                # Check age
                updated = run_data.get("updated_at", "")[:10]
                if updated and updated > cutoff:
                    continue  # Too recent, skip
                # Check if feature shipped — extract keywords from requirement
                req = run_data.get("requirement", "")
                # Take first 3 significant words as git search terms
                words = re.findall(r"[A-Za-z][A-Za-z0-9-]{3,}", req)[:3]
                if not words:
                    continue
                # git log --grep doesn't support | natively; use multiple --grep (implicit OR)
                grep_args = []
                for w in words:
                    grep_args.extend(["--grep", w])
                # the project's own repos (its bindings.yaml), not a SwarmAI checkout (P7)
                from core.ddd_bindings import governed_repo_roots
                shipped = any(
                    self._git_cmd(["git", "log", "--oneline", "--since", updated,
                                   *grep_args, "-1"], repo).strip()
                    for repo in governed_repo_roots(project_dir))
                if shipped:
                    stale.append({"id": run_data.get("id", run_dir.name), "requirement": req[:80]})
        return stale

    # ─── History & Growth ────────────────────────────────────────────────────

    def _record_history(self):
        """Append current run to history (read by the report's Trend table)."""
        history = []
        if HISTORY_FILE.exists():
            try:
                history = json.loads(HISTORY_FILE.read_text())
            except (json.JSONDecodeError, OSError):
                pass

        history.append({
            "date": date.today().isoformat(),
            "score": self.report.overall_score,
            "found": self.report.found_count,
        })

        # Keep last 52 weeks
        history = history[-52:]
        HISTORY_FILE.write_text(json.dumps(history, indent=2))

    # ─── Utilities ───────────────────────────────────────────────────────────

    @staticmethod
    def _read_safe(path: Path) -> str:
        try:
            return path.read_text(encoding="utf-8", errors="ignore")
        except (OSError, UnicodeDecodeError):
            return ""

    @staticmethod
    def _extract_section(text: str, start_marker: str, end_marker: str) -> str:
        """Extract text between two ## markers.

        If end_marker is empty string, returns everything from start_marker to EOF.
        """
        start = text.find(start_marker)
        if start < 0:
            return ""
        after_start = start + len(start_marker)
        if not end_marker:
            return text[after_start:]
        # Find next section header (## ) after this one
        end = text.find(f"\n{end_marker}", after_start)
        if end < 0:
            end = len(text)
        return text[after_start:end]

    @staticmethod
    def _git_cmd(cmd: list[str], cwd: Path) -> str:
        try:
            # GIT_TERMINAL_PROMPT=0 prevents credential prompts from blocking
            # (e.g., push --dry-run with expired HTTPS token)
            env = {**os.environ, "GIT_TERMINAL_PROMPT": "0"}
            result = subprocess.run(  # lifetime: a short local git command; starts no long-lived children
                cmd, cwd=str(cwd), capture_output=True, text=True,
                timeout=CHECK_TIMEOUT, env=env,
            )
            if result.returncode != 0:
                return ""
            return result.stdout + result.stderr
        except (subprocess.TimeoutExpired, OSError):
            return ""

    # ─── Output ──────────────────────────────────────────────────────────────

    def to_markdown(self) -> str:
        scores = self.report.scores
        overall = self.report.overall_score
        emoji = "\U0001f7e2" if overall >= 90 else "\U0001f7e1" if overall >= 70 else "\U0001f7e0" if overall >= 50 else "\U0001f534"

        found = self.report.found_count

        lines = [
            f"---",
            f"job_id: loops-health",
            f"status: {'healthy' if overall >= 70 else 'degraded' if overall >= 50 else 'at_risk' if overall >= 30 else 'critical'}",
            f"score: {overall}",
            f"date: {date.today().isoformat()}",
            f"found: {found}",
            f"---",
            f"",
            f"# Self-Loops Maintenance Report — {date.today().isoformat()}",
            f"",
            f"## Summary: Found {found}",
            f"",
            f"| Dimension | Score | Found |",
            f"|-----------|-------|-------|",
        ]

        dim_names = {
            "context": "Self-Context", "memory": "Self-Memory",
            "infrastructure": "Infrastructure",
        }
        for dim, score in scores.items():
            dim_findings = [f for f in self.report.findings if f.dimension == dim]
            dim_found = sum(1 for f in dim_findings if f.status != "pass")
            e = "\U0001f7e2" if score >= 90 else "\U0001f7e1" if score >= 70 else "\U0001f7e0" if score >= 50 else "\U0001f534"
            lines.append(f"| {dim_names.get(dim, dim)} | {e} {score} | {dim_found} |")

        # Findings
        not_passing = [f for f in self.report.findings if f.status != "pass"]
        if not_passing:
            lines.append("")
            lines.append("## Needs Attention")
            lines.append("")
            for f in not_passing:
                icon = "\U0001f534" if f.status == "fail" else "\U0001f7e1"
                lines.append(f"- {icon} **{f.id} {f.name}** — {f.detail}")

        # Trend
        if HISTORY_FILE.exists():
            try:
                history = json.loads(HISTORY_FILE.read_text())[-4:]
                if len(history) > 1:
                    lines.append("")
                    lines.append("## Trend")
                    lines.append("")
                    lines.append("| Date | Score | Found |")
                    lines.append("|------|-------|-------|")
                    for h in history:
                        lines.append(f"| {h['date']} | {h.get('score', '?')} | {h.get('found', '?')} |")
            except (json.JSONDecodeError, OSError):
                pass

        return "\n".join(lines) + "\n"

    def to_json(self) -> str:
        return json.dumps({
            "timestamp": self.report.timestamp,
            "overall_score": self.report.overall_score,
            "scores": self.report.scores,
            "found": self.report.found_count,
            "findings": [
                {"id": f.id, "name": f.name, "dimension": f.dimension,
                 "status": f.status, "detail": f.detail}
                for f in self.report.findings
            ],
        }, indent=2)


# ─── CLI ─────────────────────────────────────────────────────────────────────

def main():
    import argparse
    parser = argparse.ArgumentParser(description="Self-Loops Health Engine")
    parser.add_argument("--json", action="store_true", help="JSON output")
    parser.add_argument("--auto-fix", action="store_true", help="Accepted and ignored (retired; diagnostics only)")
    parser.add_argument("--output-dir", type=str, help="Write report to directory")
    args = parser.parse_args()

    engine = SelfLoopsHealthEngine()
    engine.run()

    if args.json:
        print(engine.to_json())
    else:
        md = engine.to_markdown()
        print(md)

        if args.output_dir:
            out_dir = Path(args.output_dir)
            out_dir.mkdir(parents=True, exist_ok=True)
            out_path = out_dir / f"{date.today().isoformat()}-loops-health.md"
            out_path.write_text(md)


if __name__ == "__main__":
    main()
