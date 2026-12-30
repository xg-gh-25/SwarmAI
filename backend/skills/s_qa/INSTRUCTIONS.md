# Structured QA

Diff-aware testing with atomic fixes. Works on any git repo
at L0 (no project needed). Gets smarter with run documents (L1) and DDD docs (L2).

## Workflow

Execute these steps in order. Skip steps that don't apply.

### Step 1: SCOPE

Determine what changed and what to test.

**L0 (always available):**
```bash
# Find changed files vs main branch (or master, or default)
git diff --name-only main...HEAD 2>/dev/null || git diff --name-only HEAD~5
```

Detect the test framework from project config files:
```bash
# Check for common test configs
ls pyproject.toml package.json Cargo.toml go.mod Makefile 2>/dev/null
```

| Config File | Test Command | Scope Flag |
|-------------|-------------|-----------|
| `pyproject.toml` | `pytest` | `-k <pattern>` |
| `package.json` + vitest | `npx vitest run` | `<test files>` |
| `package.json` + jest | `npx jest` | `--testPathPattern` |
| `Cargo.toml` | `cargo test` | `-- <pattern>` |
| `go.mod` | `go test` | `-run <pattern>` |

**L1 (inside a pipeline run, with its documents):**
- Use the run's changeset for the precise file list and branch base
- Use the run's design document for acceptance criteria
- Use the run's review findings for flagged issues to verify

**L2 (with DDD docs) — read these BEFORE auto-detection:**

From the project's TECH.md (look each up with `"$SWARM_BACKEND_BIN" cognition find --project <project> --doc TECH.md --query "<section words>"`, or `cognition map --project <project>` to see its sections; never read the whole file):
- **Conventions section** — understand naming patterns, file structure, commit format.

From the project's IMPROVEMENT.md (`cognition find --project <project> --doc IMPROVEMENT.md --query "<module or failure words>"`):
- **What Failed section** — identify historically buggy areas.
- **What Worked section** — reuse testing patterns that previously caught real bugs.

**Priority:** if DDD docs conflict with auto-detection, DDD wins.

### Step 2: PLAN

Map changes to what needs testing:

```
Changed backend router → run related pytest module
Changed React component → replay the features its target reaches (Step 4)
Changed CSS/Tailwind → replay too: the walks whose question is the window's size run in both windows
Changed database schema → run migration + integration tests
Changed config → verify startup still works
```

If the design document lists acceptance criteria, build a checklist from those.
Otherwise, derive test targets from the diff.

### Step 3: UNIT TEST

Run the detected test framework, scoped to changed files where possible.

Report results clearly:
- Total: X passed, Y failed, Z skipped
- For each failure: file, test name, error summary (one line)

### Step 4: FEATURE CHECKS (user-visible behaviour)

Replay the product's features the change reaches, from the user's side, with the Feature
Map (skill `s_feature-map`):

1. `"$SWARM_BACKEND_BIN" py -m scripts.feature_map affected` — which features the change
   reaches (by target; a path under no target is listed as unplaced, never "none").
2. `"$SWARM_BACKEND_BIN" py -m scripts.feature_map replay --affected` — replays them in a
   sandbox with no model; each result is recorded by the program, with screenshots. Once,
   after the last edit, and nothing beyond what it picks.
3. Report each reached feature's result (pass / fail / flaky / not run and why) and the
   screenshot paths. Exit 2 (not run: runtime, dependencies, target could not start) is
   an environment problem, reported as such, never as a product failure.
4. A user-visible change to something that has no feature yet: write its walk (see
   `s_feature-map`) and `verify` it before committing, so the next change is checked.

When the repo has no feature folder (`feature_map affected` says so), open the affected
screens with `s_browser-agent`, take screenshots and say that no walk checked them.

### Step 5: FIX LOOP

For each bug found in steps 3-4:

1. **Diagnose** — identify the root cause (not just the symptom)
2. **Fix** — make the minimal code change
3. **Verify** — run the specific test that caught it
4. **Commit** — in the repo's commit convention

### Step 6: REPORT

Summarize results:

```markdown
## QA Report

### Summary
- **Passed:** X tests
- **Failed:** Y tests (Z fixed by QA)
- **Skipped:** W tests

### Fixes Applied
1. <description> — <commit hash>
2. ...

### Remaining Issues
1. <issue description> — <file:line> — <diagnosis>
2. ...

### Feature Checks
- [feature · walk · viewport]: pass / fail / flaky / not run (reason), screenshot paths
```

**L1+:** Include this structured form with the report:
```json
{
  "passed": 45,
  "failed": 3,
  "fixed": 2,
  "skipped": 5,
  "bugs": [{"file": "...", "line": 42, "description": "...", "fixed": true}],
  "screenshots": []
}
```

## Anti-Rationalization

The agent will rationalize cutting corners. These rebuttals are non-negotiable:

| Agent Shortcut | Required Response |
|---|---|
| "Tests pass, so the code works" | Tests prove what they test. Walk the real user path to catch what they miss. |
| "This is a minor fix, the feature checks aren't needed" | Minor CSS changes cause major layout breaks. If the change reaches a target, replay its features. |
| "I'll fix this test failure by adjusting the test" | Fix the CODE, not the test. Changing a test = changing the spec. |
| "Running the full suite would take too long" | Do not widen by yourself: run the tests of the changed files and their callers. Only the project's written rules or the user ask for more. |
| "This regression is pre-existing, not from our changes" | Report it as pre-existing, with the evidence. Never silently ignore a failure. |

## Verification

Before marking QA complete, show evidence for each:

- [ ] **Test output pasted** — actual pytest/vitest output showing pass/fail counts
- [ ] **Zero silent skips** — every skipped test has an explicit reason
- [ ] **Fix commits listed** — each fix has its commit hash + one-line description
- [ ] **Feature check evidence** — the reached features' results and screenshots shown, or "no feature reached" / "no feature folder" stated
- [ ] **Remaining issues documented** — every unfixed issue has diagnosis + file:line
- [ ] **QA Report generated** — all subsections filled (Summary, Fixes, Remaining, Feature Checks)

## Rules

- **Never modify test files to make tests pass.** Fix the code, not the tests.
- **Never skip failing tests** unless they are pre-existing failures unrelated to the changeset.
- **Report everything** — even if you can't fix it, diagnose and document it.
- **L0 works without setup** — auto-detect everything. Never tell the user "I need TECH.md first."

## Inside a pipeline run

Stage progress is recorded by `"$SWARM_BACKEND_BIN" pipeline-v1`
(`stage-complete --project <PROJECT> --run-id <RUN_ID>`), never by this skill. Standalone,
the report shown to the user is the whole hand-off.
