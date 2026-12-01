# # A work-order check also counts the paths it reads outside its own directory · Audit through DELIVER

Delivered: # A work-order check also counts the paths it reads outside its own directory ## The problem \`scripts/task\_checks.py\` (just landed, \`\_not\_affected\`) skips a check declared in a subdirectory (\`cwd\`) wh. Landing checks passed.

## Run Audit

| Dimension | Result | This run |
|---|---|---|
| Run Isolation | PASS | isolated · 1/1 repos · 0 contamination |
| Speed | N/A | 35m 34s wall · 35m 34s active · no baseline yet (0/5 runs) |
| Quality | WARN | 1/1 verification · 2 not run · 4/4 findings closed (5 reported; within 10 lines of one file they count once) (4 test-closed, confirmed by review) · CF-2790c23a: no mutation check (the fix is in the repository's own guard test (backend/tests/test\_check\_reads\_declared.py, a test file): its new fixture cases are the proof; taking \_mask out o) · +2 more |
| Autonomy | PASS | 0 answers · 0 rescues · 0 required approvals (approvals are oversight, not interventions) |
| Token Cost | N/A | 581k comparable · 444k input · 138k output · 19.7M cache reads, not counted · 20.2M billed · host-session responses in the run window · no baseline yet (0/5 runs) |

Project Agent: SwarmAI · code-change · 11 checks · 6 rules · 2 watches

Knowledge: requirement recalled · 5 · design recalled · 7 · cited 3 (+1 found on demand) · searched the DDD 3×

## Decisions

- D1 · Shape of the declaration → \[checks.reads\] table: key = a repo-relative check directory, value = list of repo-relative paths (files or directories). Why: Matches the order's cwd granularity; TOML-native; same path validation as \[worktree\] link (DESIGN\_SPEC, agent)
- D2 · Which declarations apply to a check in directory D → every key equal to D or an ancestor directory of D. Why: A check declared deeper (desktop/src) runs the same tests' reads; inheriting only ever makes more checks run (DESIGN\_SPEC, agent)
- D3 · What an invalid file or table does → check\_reads raises ConfigError and \_not\_affected returns None (the check runs); an absent file or table is an empty declaration. Why: A typo must never drop a declared read and skip an affected check, like hive\_return\_protected (DESIGN\_SPEC, agent)
- D4 · Where the declaration is read → the order's base of the repository (else its sha), the same commit the directory is compared against. Why: A change, including an earlier correction round of the same task, cannot change which of its checks run (DESIGN\_SPEC, agent)
- D5 · Does the record shape change → no: not\_affected stays {dir, base}; only the printed line names the declared reads. Why: Every Host reader (check\_line) keeps the same shape; the decision is reproducible from base and trees (DESIGN\_SPEC, agent)
- D6 · How the repository guards its declaration → a BVT test that statically resolves path expressions in desktop source files (string literals starting with ../, join/resolve calls on \_\_dirname, import.meta.url, process.cwd() and constants built from them) and fails on any path outside desktop/ the declaration does not cover, and on a declared path that does not exist. Why: Repo discipline lives in the repo (SOUL P7); a stale entry would make the check always run unnoticed (DESIGN\_SPEC, agent)
- D7 · The scan found a fourth cross-directory read the task did not name (desktop/src/services/\_\_tests\_\_/urlContract.test.ts reads .github/workflows/ci.yml) → declare it too. Why: It is a real read: a change only to ci.yml would otherwise skip that check; the repo test requires every read declared (BUILD report · swarmai, agent)
- D8 · Declare backend/schemas as a directory (the task's example) or the exact files → the exact files. Why: The repo test keeps the list complete, so the tighter list keeps the saving for other schema changes (BUILD report · swarmai, agent)
- D9 · What check\_reads does when git cannot read the revision → ConfigError (the check runs), proven by ls-tree that the file is absent before returning {}. Why: git show exits non-zero both for an absent file and an unreadable revision; only the first may mean no declaration. hive\_return\_protected keeps its own behaviour (BUILD report · swarmai, agent)

## Findings

Considered and not taken:

- A2 · Declare frontend-run-frontend-tests at the repository root in CI so it always runs. Not taken: Loses the saving for every desktop-unrelated change and is a repo-only workaround; other repositories with the same pattern still get a wrong not affected.
- A3 · Infer cross-directory reads in the product by scanning test sources for paths. Not taken: Language- and framework-specific (SOUL P7); the product must read only the repository's declaration. The scan belongs in this repository's own test.
- A4 · Read the declaration from the task's code tree. Not taken: A change could remove its own declaration and make its own checks skip.

Requirements analysis:

- missing\_edge (R2.1): a check declared in a subdirectory of a declared directory (desktop/src under desktop) reads what desktop's checks read → rewritten
- missing\_edge (R1.2, R2.4): an invalid declaration must not silently drop declared reads, which would skip affected checks → rewritten
- missing\_edge (R4.2): a stale declared path (file deleted) would make the check always run; the repo test also requires every declared path to exist → rewritten

## Review coverage (from each expert's transcript)

- security · review r1: read 100% of its prompt · 9/25 tool calls
- correctness · review r1: read 100% of its prompt · 14/26 tool calls
- security · review r2: read 100% of its prompt · 5/25 tool calls
- correctness · review r2: read 100% of its prompt · 5/25 tool calls
- security · review r1: read 100% of its prompt · 2/25 tool calls
- correctness · review r1: read 100% of its prompt · 8/25 tool calls
- correctness · review r2: read 100% of its prompt · 9/25 tool calls

Full machine-readable audit is stored with this run.

## Tests (reported by the agent, not rerun by the pipeline; review experts read these reports)

- build · swarmai @ 29fe6a8f600e: 6 pass, 0 fail, 0 not run
- test · swarmai @ 64d4a7eea49d: 11 pass, 0 fail, 2 not run
- the Brain's checks (code-change), as the TEST reports name them:
  - backend-import-smoke: pass
  - backend-problem-values: pass
  - backend-security-scan: pass
  - skills-lint: pass
  - experts-lint: pass
  - desktop-typecheck: pass
  - desktop-contract-lint: pass
  - desktop-build: not_run
  - version-check: pass
  - backend-bvt: pass
  - frontend-run-frontend-tests: pass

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
- changed paths under no target: .swarmai/pipeline.toml
- changed paths the targets ignore: backend/tests/bvt\_manifest.txt, backend/tests/test\_check\_reads\_declared.py, backend/tests/test\_repo\_pipeline\_config.py, backend/tests/test\_task\_checks\_affected.py


TEST · swarmai:
- python scripts/smoke\_import.py → pass (761 modules import)
- python scripts/lint\_problem\_values.py → pass (passes)
- python scripts/security\_scan.py → pass (no new HIGH findings, secrets or wildcard CORS)
- python scripts/lint\_skills.py → pass (43 SKILL.md, stage docs within size limits)
- python scripts/lint\_experts.py → pass (13 expert files pass)
- bash scripts/sync-version.sh check → pass (versions match)
- bash scripts/run\_bvt.sh → pass (1595 tests, includes the new test\_check\_reads\_declared.py)
- npx tsc --noEmit → pass (exit 0)
- npm run lint:contract → pass (exit 0)
- npm run build → not\_run (the change touches no file under desktop/ and none of the paths desktop declares it reads; typecheck and contract lint ran)
- 3 more in run_audit.json

## Not run (the agent's reason, not checked)

- swarmai · npm run build: the change touches no file under desktop/ and none of the paths desktop declares it reads; typecheck and contract lint ran
- swarmai · "$SWARM\_BACKEND\_BIN" py -m scripts.feature\_map replay --affected --run run\_7b8718c2: environment: 18 reached walks not run (the pinned Chromium lacks libnspr4/libnss3 on this Hive, and the replay IMDS rule is not in force); no walk failed

## Files delivered without being added to git

These files were untracked in the run's worktree (not ignored, never added to git), so they are in this delivery. Check that they belong before pushing: build or test output here usually means the repo's ignore rules do not cover it.

- swarmai: backend/tests/test\_check\_reads\_declared.py
