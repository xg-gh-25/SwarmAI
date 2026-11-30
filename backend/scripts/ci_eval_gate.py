#!/usr/bin/env python3
"""ci_eval_gate.py — the git-bound eval gate (run_69b1c644 Cycle 4).

A PURE CHECK: it does NOT run eval. It reads every eval report and keeps the ones on
the CURRENT code: their code_digest matches the current product code tree (git tree,
docs/ left out) + golden sets (eval_runner.compute_code_digest). Reports are never
ordered by a field they carry about themselves (``triggered_at`` is written by whoever
wrote the file), so no report can outrank another: any report on the current code that
saw a red line or a red BVT blocks, and the gate passes only when one of them ran the
probes' negative checks and is RELEASABLE — its release decision (core/eval_release:
red line, then gate cases per dimension, then the denominator) says release, and its
bvt block is green. A report on other code is stale and is not read.
Exit 0 = pass (safe to push/build), exit 1 = blocked (stale, a failing check, or
red), exit 2 = no report / cannot verify (also a report written before the release
decision existed). There is no score and no score drift: a regression in a gate case
already fails the release decision, and a watch case never blocks.

Mounts:
- locally / CI: `python backend/scripts/ci_eval_gate.py` before push
- s_swarm-build Stage 1 (deferred — needs XG sign-off, touches deploy path)

Push gate (STEERING #5 — "Push 门禁是质量不是审批"): `git push origin main` is the
normal flow and needs no per-push user sign-off, BUT push is only allowed when the
working tree is fully green on THREE checks — any one unrun or red blocks the push:
  1. Build — `./prod.sh build` (backend changes) and/or
             `cd desktop && npm run build:all` (frontend changes), per what changed.
  2. Tests — at least the affected suites (pytest / vitest), wrapped per AGENT R9
             (`perl -e 'alarm'` / `gtimeout`).
  3. Eval  — THIS script: `cd backend && python scripts/ci_eval_gate.py`.
This module is gate #3. The gate is QUALITY, not approval: it does not ask "did the
user okay it?" but "did eval run against this exact code and pass?"

Why a CHECK not a RUN: zero Bedrock cost, runs anywhere, and the report is a
committed artifact (lock-file pattern). The freshness binding (code_digest over
INPUTS, not HEAD) is what makes "developer ran eval against THIS code" verifiable.
"""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from scripts.eval_runner import (  # noqa: E402
    _eval_history_dir,
    _find_workspace_root,
    compute_code_digest,
)

def _reports(root: Path) -> list[dict]:
    """Every parseable report, in no meaningful order (none is trusted to say when it
    was made)."""
    hist = _eval_history_dir(root)
    reports: list[dict] = []
    for p in sorted(hist.glob("*.json")):
        try:
            report = json.loads(p.read_text())
        except Exception:
            continue
        if isinstance(report, dict):
            report["_file"] = p.name
            reports.append(report)
    return reports


# A red report on this code is never outranked by another (none can be ordered), so it
# blocks until the code changes; how to clear one that was a flake is said with it.
_CLEAR = ("No report outranks another by the time it claims, so this one blocks until the "
          "code changes or the person removes Eval/EvalHistory/{file} (a run that was a flake).")


def _veto(report: dict) -> str | None:
    """Why a report on the current code blocks the gate whatever the others say: a red
    line or a red BVT it saw."""
    redline = report.get("redline")
    if isinstance(redline, dict) and redline.get("violated"):
        ids = ", ".join(v.get("id", "?") for v in redline.get("violations", []))
        return (f"GATE BLOCKED (RED-LINE): a run ({report.get('triggered_by', '?')}) on this "
                f"code saw {len(redline.get('violations', []))} zero-tolerance case(s) fail "
                f"[{ids}] — a red-line failure is NO-GO whatever the other cases do. Fix before "
                f"push/build; red-line cases cannot be waived. "
                + _CLEAR.format(file=report.get("_file", "?")))
    bvt = report.get("bvt")
    if isinstance(bvt, dict) and bvt.get("green") is False:
        return (f"GATE BLOCKED (red): a run ({report.get('triggered_by', '?')}) on this code has "
                f"a red BVT: total={bvt.get('total')} passed={bvt.get('passed')} "
                f"failed={bvt.get('failed')} error={bvt.get('error')} "
                f"timeout={bvt.get('timeout')} — fix failing cases before push/build. "
                + _CLEAR.format(file=report.get("_file", "?")))
    return None


def _release_of(root: Path, report: dict) -> dict:
    """The release decision, recomputed over EVERY red-line and gate case of the
    current golden set against this report's results: a run limited to some cases
    (--cases / --tags) cannot stand in for the rest, because a case it did not run
    counts as missing in the denominator. (Freshness guarantees the golden set is the
    one the report ran.)"""
    from core.eval_release import decide_release, tier_of
    from scripts.eval_runner import load_merged_golden_set

    gating = [c for c in load_merged_golden_set(root).get("cases", [])
              if tier_of(c) in ("red", "gate")]
    return decide_release(gating, report.get("cases") or []) if gating else report["release"]


def check_gate(root: Path) -> tuple[int, str]:
    """Returns (exit_code, message). 0=pass, 1=blocked, 2=cannot-verify."""
    reports = _reports(root)
    if not reports:
        return 2, "GATE: no eval report found — run `eval_runner.py run` locally first."
    current_digest = compute_code_digest(root)
    fresh = [r for r in reports if r.get("code_digest") == current_digest]

    # Any report on this code that saw a red line or a red BVT blocks: none can be
    # outranked by another claiming a later time.
    for report in fresh:
        reason = _veto(report)
        if reason:
            return 1, reason

    # Only a report whose probes' negatives ran can pass the gate: only such a report
    # shows each probe can fail (a probe that passes whatever the code does would pass
    # here too). Run Canary and the post-deploy check skip negatives (the sync route is
    # deadline-bound), so they never pass it.
    if not any(r.get("negatives_ran") is True for r in reports):
        return 2, ("GATE: no report ran the probes' negative checks (Run Canary and the "
                   "post-deploy check skip them) — run `eval_runner.py run` (negatives on "
                   "by default) or a full run.")
    strong = [r for r in fresh if r.get("negatives_ran") is True]
    if not strong:
        digests = sorted({str(r.get("code_digest") or "none") for r in reports
                          if r.get("negatives_ran") is True})
        return 1, (f"GATE BLOCKED (stale): no full report is on the current code "
                   f"(report code_digest {', '.join(digests[:3])}{' ...' if len(digests) > 3 else ''} "
                   f"!= current={current_digest}). Product code or golden_set changed since "
                   f"the last eval — re-run `eval_runner.py run`.")
    gated = [r for r in strong if r.get("bvt")]
    if not gated:
        return 2, ("GATE: the reports on this code predate the gate (no bvt block) — "
                   "re-run eval to produce a gate-readable report.")
    green = [r for r in gated if r["bvt"].get("green")]
    if not green:
        bvt = gated[0]["bvt"]
        return 1, (f"GATE BLOCKED (red): bvt total={bvt.get('total')} "
                   f"passed={bvt.get('passed')} failed={bvt.get('failed')} "
                   f"error={bvt.get('error')} — fix failing cases before push/build.")
    # A report written before the release decision existed cannot be read for one.
    readable = [r for r in green
                if isinstance(r.get("release"), dict) and r["release"].get("verdict")]
    if not readable:
        return 2, ("GATE: the reports on this code predate the release gate (no release "
                   "block) — re-run eval to produce a report with a release decision.")
    from core.eval_release import failing_check

    refusal = None
    for report in readable:
        release = _release_of(root, report)
        if release.get("verdict") == "release":
            bvt = report["bvt"]
            return 0, (f"GATE PASS (eval = push-gate #3/3): fresh (digest={current_digest}) "
                       f"+ release ({release.get('reason', '')}) "
                       f"+ green (bvt {bvt.get('passed')}/{bvt.get('total')}). "
                       f"Confirm Build + Tests green too before `git push origin main`.")
        if refusal is None:
            ck = failing_check(release) or {}
            refusal = (f"GATE BLOCKED (release {release.get('verdict')} at check "
                       f"{ck.get('id', '?')}): {release.get('reason', '')}")
    return 1, refusal or "GATE BLOCKED: no report on this code says release."


def main() -> int:
    ap = argparse.ArgumentParser(description="Git-bound eval gate (pure check).")
    ap.add_argument("--project", default="SwarmAI")  # reserved; single-project today
    args = ap.parse_args()
    try:
        root = _find_workspace_root()
    except Exception as e:
        print(f"GATE: cannot locate workspace: {e}", file=sys.stderr)
        return 2
    code, msg = check_gate(root)
    stream = sys.stderr if code else sys.stdout
    print(msg, file=stream)
    return code


if __name__ == "__main__":
    sys.exit(main())
