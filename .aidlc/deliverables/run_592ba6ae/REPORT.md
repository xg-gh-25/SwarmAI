# SHIP's pre-push checks are narrower than the person's rule: the secret scan see… · Audit through DELIVER

Delivered: SHIP's pre-push checks are narrower than the person's rule: the secret scan sees only backend/ at the tip tree, there is no internal-terms scan, the grant is checked only before the lock, passing scan. Landing checks passed (system-observed: the run's git trees and event log). Test results (agent-reported): read by a review expert, not rerun. Review answers (agent-reported): the experts' own words.

## Run Audit

| Dimension | Result | This run |
|---|---|---|
| Run Isolation | PASS | isolated · 1/1 repos · 0 contamination |
| Speed | N/A | 1h 11m wall · 1h 11m active · no baseline yet (0/5 runs) |
| Quality | WARN | 1/1 verification · 1 not run · 7/10 findings closed (18 reported; within 10 lines of one file they count once) (3 test-closed, confirmed by review) · 2 fail-to-pass · 2 HIGH findings open |
| Autonomy | PASS | 0 answers · 0 rescues · 0 required approvals (approvals are oversight, not interventions) |
| Token Cost | N/A | 1.0M comparable · 781k input · 253k output · 47.5M cache reads, not counted · 48.5M billed · host-session responses in the run window · no baseline yet (0/5 runs) |

Project Agent: SwarmAI · code-change · 13 checks · 7 rules · 2 watches

Knowledge: requirement none · 0 · design recalled · 7 · cited 0 (+3 found on demand) · searched the DDD 3×

## Decisions

- D1 · Where does the person's terms file live under SHIP, whose scans run with HOME a throwaway dir and an allowlisted env? → $SWARM\_INTERNAL\_TERMS\_FILE when set, else $SWARM\_DATA\_DIR/internal-terms.txt; SHIP sets SWARM\_DATA\_DIR to the app data dir for every scan. Why: SWARM\_DATA\_DIR is the product's existing name for the data dir; the engine stays repo-neutral (DESIGN\_SPEC, agent)
- D2 · How is a false positive that sits in an unpushed commit cleared, when a later landing cannot remove it from history? → .swarmai/range-scan-allowlist.txt lists finding fingerprints (no value, no term); it is in \[ship\] guarded, so adding one waits for the person like an inline pragma. Why: Rewriting shared local main is unsafe; the guard already routes suppressions to the person (DESIGN\_SPEC, agent)
- D3 · Which hex values are not secrets? → a 64-hex value right after a key naming sha/digest/hash/checksum. Why: Measured over 300 commits: 22 of 28 findings were such public digests (apps\_index.json, pinned installer hashes) (DESIGN\_SPEC, agent)
- D4 · A grant entry without the branch or checkout it was given for → reads as off for the pass. Why: fail closed; the person's grant route always records both (DESIGN\_SPEC, agent)
- D5 · Script name → scripts/ship\_range\_scan.py (the plan's working name was range\_exposure\_scan.py; the test file keeps the plan's name). Why: a scratch copy under the old name was left untracked in the work order's clone during measurement; a different name keeps the landing from colliding with it (BUILD report · swarmai, agent)
- D6 · How long is a failing scan result reused from memory? → RESCAN\_FAILED\_S = 600 s, and never by ship now; a pass is reused for good. Why: a scan whose environment was fixed (the terms file created) must be seen again without a new landing; the old ledger cache kept a failure until the tip moved (BUILD report · swarmai, agent)
- D7 · What does status report as the grant? → auto only when a pass would act on it (granted(repo, branch)). Why: one truth for the toggle and the pass (BUILD report · swarmai, agent)

## Findings

Considered and not taken:

- A2 · Protect state/ship/ and Projects/\*/bindings.yaml in protected\_paths instead of recomputing/binding. Not taken: Deny rules bind only sandboxed and non-owner sessions; an owner session without the sandbox still writes both, and bindings.yaml is edited by agents legitimately (binding a repo). Recomputing the cache and binding the grant to what the person granted cannot be forged by any session.
- A3 · Widen security\_scan.py's SCAN\_SUBDIR to the whole repo. Not taken: detect-secrets over the full tree hangs for minutes, and it still reads only the tip tree: a secret added and removed inside the range and commit messages stay unseen.
- A4 · Count reverts on the existing 'fix' counter. Not taken: The design (floor 6) prescribes a revert once the fix rounds are used up; sharing the counter would refuse exactly that revert.

Requirements analysis:

- missing\_edge (R6.1): Counting reverts on the existing fix counter would refuse the revert that the design (floor 6) prescribes once the fix rounds are used up. → rewritten
- missing\_edge (R1.2, R2.1): A merge commit's diff against its first parent repeats the other side's lines; already-public origin lines would be reported. → rewritten
- missing\_edge (R2.4): Scans run with HOME set to a throwaway directory and an allowlisted environment, so the default under the data directory needs the data directory passed in. → rewritten
- missing\_edge (R5.1): A grant entry with no recorded branch or checkout can not prove which target was granted. → rewritten
- missing\_edge (R2.1): lint\_terms.py --diff {origin} compares only the end trees; it stays as the wording lint, and the exposure terms (hosts, home paths, private names) are checked per commit by the new range scan. → rewritten

## Review coverage (from each expert's transcript)

- gate0-skeptic · evaluate r1: read 100% of its prompt · 4/25 tool calls
- security · review r1: read 100% of its prompt · 5/26 tool calls
- correctness · review r1: read 100% of its prompt · 11/26 tool calls
- security · review r2: read 100% of its prompt · 6/25 tool calls
- correctness · review r2: read 100% of its prompt · 8/25 tool calls
- security · review r1: read 100% of its prompt · 3/25 tool calls
- correctness · review r1: read 100% of its prompt · 7/25 tool calls
- security · review r2: read 100% of its prompt · 3/25 tool calls
- correctness · review r1: read 100% of its prompt · 8/25 tool calls
- security · review r1: read 100% of its prompt · 6/25 tool calls
- security · review r2: read 100% of its prompt · 10/25 tool calls

Full machine-readable audit is stored with this run.

## Tests (reported by the agent, not rerun by the pipeline; review experts read these reports)

- build · swarmai @ 2d4ca9923267: 7 pass, 0 fail, 0 not run
- test · swarmai @ ddc3055ceedc: 12 pass, 0 fail, 1 not run
- the Brain's checks (code-change), as the TEST reports name them:
  - backend-import-smoke: pass
  - backend-problem-values: pass
  - backend-security-scan: pass
  - skills-lint: pass
  - experts-lint: pass
  - desktop-typecheck: not run
  - desktop-contract-lint: not run
  - desktop-build: not run
  - version-check: pass
  - backend-bvt: pass
  - frontend-run-frontend-tests: not run
  - lint-terms-diff: pass
  - docs-frontmatter-diff: pass

## Feature checks

**swarmai**:
- – first-run-setup-q8rx · \* [\*] not\_run: runtime unavailable
- – pipeline-view-vmna · \* [\*] not\_run: runtime unavailable
- – todo-view-55s5 · \* [\*] not\_run: runtime unavailable
- – jobs-view-k98s · \* [\*] not\_run: runtime unavailable
- – settings-view-ze9a · \* [\*] not\_run: runtime unavailable
- – brain-hub-bvcc · \* [\*] not\_run: runtime unavailable
- – capabilities-view-6qa4 · \* [\*] not\_run: runtime unavailable
- – chat-tab-draft-nfu9 · \* [\*] not\_run: runtime unavailable
- – no-account-banner-6atk · \* [\*] not\_run: runtime unavailable
- – api-health-q56c · The backend answers health checks [command] not\_run: runtime unavailable
- – chat-send-stream-h4kw · \* [\*] not\_run: runtime unavailable
- – chat-tool-card-m2rp · \* [\*] not\_run: runtime unavailable
- – chat-tabs-apart-x7tn · \* [\*] not\_run: runtime unavailable
- – chat-stop-p9ds · \* [\*] not\_run: runtime unavailable
- – chat-model-error-b3qz · \* [\*] not\_run: runtime unavailable
- – chat-thinking-t5wq · \* [\*] not\_run: runtime unavailable
- – runs-grouped-plan-g7k2 · \* [\*] not\_run: runtime unavailable
- – plan-card-dag-p4c8 · \* [\*] not\_run: runtime unavailable
- changed paths under no target: .swarmai/pipeline.toml, docs/design/2026-12-01-ship-loop.md, scripts/ship\_range\_scan.py
- changed paths the targets ignore: backend/tests/test\_range\_exposure\_scan.py, backend/tests/test\_ship\_engine.py, backend/tests/test\_ship\_ledger.py


TEST · swarmai:
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_592ba6ae38c7 backend-import-smoke --run run\_592ba6ae → pass (exit 0)
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_592ba6ae38c7 backend-problem-values --run run\_592ba6ae → pass (exit 0)
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_592ba6ae38c7 backend-security-scan --run run\_592ba6ae → pass (exit 0)
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_592ba6ae38c7 skills-lint --run run\_592ba6ae → pass (exit 0)
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_592ba6ae38c7 experts-lint --run run\_592ba6ae → pass (exit 0)
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_592ba6ae38c7 version-check --run run\_592ba6ae → pass (exit 0)
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_592ba6ae38c7 backend-bvt --run run\_592ba6ae → pass (exit 0)
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_592ba6ae38c7 lint-terms-diff --run run\_592ba6ae → pass (exit 0)
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_592ba6ae38c7 docs-frontmatter-diff --run run\_592ba6ae → pass (exit 0)
- perl -e 'alarm 115; exec @ARGV' .venv/bin/python -m pytest tests/test\_range\_exposure\_scan.py tests/test\_ship\_engine.py -q -p no:cacheprovider --timeout=100 --maxfail=1000 → pass (83 passed: every range-scan and engine test, the six defects' fail-to-pass tests among them (all red on the base))
- 3 more in run_audit.json

## Not run (the agent's reason, not checked)

- swarmai · "$SWARM\_BACKEND\_BIN" py -m scripts.feature\_map replay --affected --run run\_592ba6ae: environment: the replay sandbox's network rule (swarmai-replay-imds.service) is not active on this Hive, so all 18 reached walks report not\_run (runtime unavailable); the change touches no desktop file, the walks are reached only through the backend tree
