# # Three items the locked-install run found · Audit through DELIVER

Delivered: # Three items the locked-install run found 1. \*\*The Hive's project install still downloads its build tool unpinned.\*\* \`hive/install-backend.sh\` installs the locked requirement set with \`--require-hash. Landing checks passed (system-observed: the run's git trees and event log). Test results (agent-reported): read by a review expert, not rerun. Review answers (agent-reported): the experts' own words.

## Run Audit

| Dimension | Result | This run |
|---|---|---|
| Run Isolation | PASS | isolated · 1/1 repos · 0 contamination |
| Speed | PASS | 32m 49s wall · 32m 49s active · 15.4% budget |
| Quality | WARN | 1/1 verification · 1/4 findings closed (5 reported; within 10 lines of one file they count once) (1 test-closed, confirmed by review) · 2 fail-to-pass · 1 HIGH finding open |
| Autonomy | PASS | 0 answers · 0 rescues · 0 required approvals (approvals are oversight, not interventions) |
| Token Cost | PASS | 423k comparable · 336k input · 87k output · 16.6M cache reads, not counted · 17.0M billed · $7.74 book cost · host-session responses in the run window · 22.1% budget |

Project Agent: SwarmAI · code-change · 13 checks · 7 rules · 2 watches

Knowledge: requirement recalled · 6 · design recalled · 7 · cited 1 · searched the DDD 3×

## Decisions

- D1 · Item 3: is the test or the review diff wrong? → The test is wrong: it was written 2026-10-27, before trust boundary step 3 (2026-11-30) made a run's change what git was told (engine.review\_start -&gt; git\_tree.write\_tree: index copy + add -u). It is updated to the rule. The review input additionally names the untracked, non-ignored files (git\_tree.untracked\_files, the same source as next\_step's left\_out note and the REPORT) in a section 'untracked, will not land', names only, capped. Why: experts read the run's worktree, where those files exist, so without the list a change that needs a file the landing leaves out looks complete; names carry the signal without reviewing non-landing code (DESIGN\_SPEC, agent)
- D2 · Which build requirements does the build group lock? → Every \[build-system\] requires entry plus editables\~=0.3. Why: hatchling.build.get\_requires\_for\_build\_editable returns \[\*dependencies, 'editables\~=0.3'\] and build\_editable\_detection imports it; a prototype install with --no-index failed with ModuleNotFoundError editables until it was locked (DESIGN\_SPEC, agent)
- D3 · What about install\_backend's fallback for a package older than install-backend.sh? → Kept as is and named as an accepted exception. Why: such a package carries no lock at all, and refusing it would break rolling back to that version; every package built from this change takes the locked path (DESIGN\_SPEC, agent)
- D4 · The build group needs editables as well as hatchling → editables\~=0.3 is in the build group and the test pins the group to build-system requires plus editables. Why: a prototype offline install failed with ModuleNotFoundError editables: hatchling's editable build imports it, and an isolated build fetched it unpinned too (BUILD report · swarmai, agent)
- D5 · Move the replay config test's SimpleNamespace sandbox too? → yes, to unentered\_sandbox. Why: same hand-built shape as the failing test; it would break the same way the next time the sandbox gains an attribute \_config reads (BUILD report · swarmai, agent)

## Findings

Considered and not taken:

- A2 · Build a wheel of the project at package time in hive/release.sh and install that wheel on the Hive. Not taken: packages=\["."\] makes a non-editable wheel copy the whole backend into site-packages, so code would run from two places; the release machine's own wheel build would still fetch hatchling unpinned
- A3 · Ship a hand-written build-requirements file with pinned hatchling hashes next to install-backend.sh. Not taken: a second lock outside uv.lock that nothing re-resolves or checks (uv lock --check does not see it); it drifts
- A4 · Set dev-mode-dirs so hatchling's editable build needs no editables package. Not taken: changes how every developer's uv sync builds the editable install; hatchling still requests editables in get\_requires\_for\_build\_editable, so locking it is needed either way
- A5 · Item 3: put untracked files' content back into the review diff. Not taken: the review would judge code the landing leaves out (git\_tree.write\_tree takes what git was told), contradicting the trust boundary step 3 rule, and a worktree's build output could make the prompt unbounded

Requirements analysis:

- missing\_edge (R1.2): hatchling's editable build could ask for the editables package (only with dev-mode-exact); with --no-build-isolation pip does not fetch build requirements, and --no-index makes any attempt fail instead of fetching → rewritten
- missing\_edge (R3.1): a worktree can hold many untracked files (build output): only names are listed, capped, never their content → rewritten
- missing\_edge (R3.1): the incremental review (a reopened REVIEW) builds its own input; it names the left-out files the same way → rewritten
- missing\_edge (R1.2): Gate-0 round 1 named hive/update-hive.sh:81 and hive/setup.sh:102 as unlocked install paths. Both are deprecated and unreachable: each prints a deprecation error and runs \`exit 1\` at line 16, before any install line (tests/test\_hive\_locked\_install.py docstring records the same). The live install paths are the six that test\_every\_install\_path\_installs\_the\_locked\_set enumerates (EC2 first boot, provisioner update, update rollback, SSH-machine image, Elastic image, release smoke); all of them call hive/install-backend.sh install, so fixing that script covers every live Hive install. → confirmed
- missing\_edge (R1.2): backend/hive/user\_data.py install\_backend keeps its fallback \`pip install -e .\` for an install tree whose package predates hive/install-backend.sh (a rollback to an older version). Such a package carries no requirements.lock.txt and no build group, so no hash-checked install of it exists; refusing it would break rolling back to that version. It is an accepted exception, named here and in the report; every package built from this change onward takes the locked path. → confirmed

## Review coverage (from each expert's transcript)

- gate0-skeptic · evaluate r1: read 100% of its prompt · 4/25 tool calls
- gate0-skeptic · evaluate r1: read 100% of its prompt · 4/25 tool calls
- security · review r1: read 100% of its prompt · 3/25 tool calls
- correctness · review r1: read 100% of its prompt · 8/25 tool calls
- security · review r2: read 100% of its prompt · 2/25 tool calls

Full machine-readable audit is stored with this run.

## Tests (reported by the agent, not rerun by the pipeline; review experts read these reports)

- build · swarmai @ 59e69c257fa5: 5 pass, 0 fail, 0 not run
- test · swarmai @ 381aea97e05d: 13 pass, 0 fail, 0 not run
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
- ✓ first-run-setup-q8rx · setup wizard, then Configure later [compact] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_9003964f/artifacts/feature-checks/swarmai/0/0-0-test-finished-1.png
- ✓ first-run-setup-q8rx · setup wizard, then Configure later [regular] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_9003964f/artifacts/feature-checks/swarmai/1/0-0-test-finished-1.png
- ✓ pipeline-view-vmna · opens from the left nav and closes [compact] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_9003964f/artifacts/feature-checks/swarmai/2/0-0-test-finished-1.png
- ✓ pipeline-view-vmna · opens from the left nav and closes [regular] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_9003964f/artifacts/feature-checks/swarmai/3/0-0-test-finished-1.png
- ✓ todo-view-55s5 · opens from the left nav and closes [compact] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_9003964f/artifacts/feature-checks/swarmai/4/0-0-test-finished-1.png
- ✓ todo-view-55s5 · opens from the left nav and closes [regular] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_9003964f/artifacts/feature-checks/swarmai/5/0-0-test-finished-1.png
- ✓ jobs-view-k98s · opens from the left nav and closes [compact] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_9003964f/artifacts/feature-checks/swarmai/6/0-0-test-finished-1.png
- ✓ jobs-view-k98s · opens from the left nav and closes [regular] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_9003964f/artifacts/feature-checks/swarmai/7/0-0-test-finished-1.png
- ✓ settings-view-ze9a · opens with its sections, Escape closes [compact] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_9003964f/artifacts/feature-checks/swarmai/8/0-0-test-finished-1.png
- ✓ settings-view-ze9a · opens with its sections, Escape closes [regular] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_9003964f/artifacts/feature-checks/swarmai/9/0-0-test-finished-1.png
- ✓ brain-hub-bvcc · shows the built-in Brains [compact] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_9003964f/artifacts/feature-checks/swarmai/10/0-0-test-finished-1.png
- ✓ brain-hub-bvcc · shows the built-in Brains [regular] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_9003964f/artifacts/feature-checks/swarmai/11/0-0-test-finished-1.png
- ✓ capabilities-view-6qa4 · lists the apps, and the other views can be chosen [compact] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_9003964f/artifacts/feature-checks/swarmai/12/0-0-test-finished-1.png
- ✓ capabilities-view-6qa4 · lists the apps, and the other views can be chosen [regular] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_9003964f/artifacts/feature-checks/swarmai/13/0-0-test-finished-1.png
- ✓ chat-tab-draft-nfu9 · a new tab starts empty and the first keeps its draft [compact] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_9003964f/artifacts/feature-checks/swarmai/14/0-0-test-finished-1.png
- ✓ chat-tab-draft-nfu9 · a new tab starts empty and the first keeps its draft [regular] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_9003964f/artifacts/feature-checks/swarmai/15/0-0-test-finished-1.png
- ✓ no-account-banner-6atk · the banner opens Settings [compact] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_9003964f/artifacts/feature-checks/swarmai/16/0-0-test-finished-1.png
- ✓ no-account-banner-6atk · the banner opens Settings [regular] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_9003964f/artifacts/feature-checks/swarmai/17/0-0-test-finished-1.png
- ✓ api-health-q56c · The backend answers health checks [command] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_9003964f/artifacts/feature-checks/swarmai/18/0-0-app-walk-api-health-q56c.log
- ✓ chat-send-stream-h4kw · send, stream, survive a reload [compact] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_9003964f/artifacts/feature-checks/swarmai/19/0-0-test-finished-1.png
- ✓ chat-send-stream-h4kw · send, stream, survive a reload [regular] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_9003964f/artifacts/feature-checks/swarmai/20/0-0-test-finished-1.png
- ✓ chat-tool-card-m2rp · a Bash step, then the answer that quotes it [compact] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_9003964f/artifacts/feature-checks/swarmai/21/0-0-test-finished-1.png
- ✓ chat-tool-card-m2rp · a Bash step, then the answer that quotes it [regular] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_9003964f/artifacts/feature-checks/swarmai/22/0-0-test-finished-1.png
- ✓ chat-tabs-apart-x7tn · two tabs stream at once, each keeps its own reply [compact] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_9003964f/artifacts/feature-checks/swarmai/23/0-0-test-finished-1.png
- ✓ chat-tabs-apart-x7tn · two tabs stream at once, each keeps its own reply [regular] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_9003964f/artifacts/feature-checks/swarmai/24/0-0-test-finished-1.png
- ✓ chat-stop-p9ds · Stop ends the reply, adds nothing after, and the chat goes on [compact] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_9003964f/artifacts/feature-checks/swarmai/25/0-0-test-finished-1.png
- ✓ chat-stop-p9ds · Stop ends the reply, adds nothing after, and the chat goes on [regular] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_9003964f/artifacts/feature-checks/swarmai/26/0-0-test-finished-1.png
- ✓ chat-model-error-b3qz · one error, no spinner, the next message works [compact] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_9003964f/artifacts/feature-checks/swarmai/27/0-0-test-finished-1.png
- ✓ chat-model-error-b3qz · one error, no spinner, the next message works [regular] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_9003964f/artifacts/feature-checks/swarmai/28/0-0-test-finished-1.png
- ✓ chat-thinking-t5wq · a thought, its answer, and the turn after [compact] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_9003964f/artifacts/feature-checks/swarmai/29/0-0-test-finished-1.png
- ✓ chat-thinking-t5wq · a thought, its answer, and the turn after [regular] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_9003964f/artifacts/feature-checks/swarmai/30/0-0-test-finished-1.png
- ✓ runs-grouped-plan-g7k2 · the runs of one dispatch-many are one group in Canvas Runs, J walks them [compact] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_9003964f/artifacts/feature-checks/swarmai/31/0-0-test-finished-1.png
- ✓ runs-grouped-plan-g7k2 · the runs of one dispatch-many are one group in Canvas Runs, J walks them [regular] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_9003964f/artifacts/feature-checks/swarmai/32/0-0-test-finished-1.png
- ✓ plan-card-dag-p4c8 · a dispatch-many of two packages is one plan card in the chat, its nodes open their big cards [compact] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_9003964f/artifacts/feature-checks/swarmai/33/0-0-test-finished-1.png
- ✓ plan-card-dag-p4c8 · a dispatch-many of two packages is one plan card in the chat, its nodes open their big cards [regular] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_9003964f/artifacts/feature-checks/swarmai/34/0-0-test-finished-1.png
- changed paths under no target: hive/install-backend.sh
- changed paths the targets ignore: backend/tests/feature\_map\_fixtures.py, backend/tests/test\_feature\_map\_cli.py, backend/tests/test\_feature\_map\_replay.py, backend/tests/test\_hive\_locked\_install.py, backend/tests/test\_pipeline\_v1\_e2e\_sync.py, backend/tests/test\_pipeline\_v1\_untracked\_report.py


TEST · swarmai:
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_9003964fa090 backend-import-smoke --run run\_9003964f → pass (exit 0 on the run's worktree)
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_9003964fa090 backend-problem-values --run run\_9003964f → pass (exit 0 on the run's worktree)
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_9003964fa090 backend-security-scan --run run\_9003964f → pass (exit 0 on the run's worktree)
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_9003964fa090 skills-lint --run run\_9003964f → pass (exit 0 on the run's worktree)
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_9003964fa090 experts-lint --run run\_9003964f → pass (exit 0 on the run's worktree)
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_9003964fa090 version-check --run run\_9003964f → pass (exit 0 on the run's worktree)
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_9003964fa090 lint-terms-diff --run run\_9003964f → pass (exit 0 on the run's worktree)
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_9003964fa090 docs-frontmatter-diff --run run\_9003964f → pass (exit 0 on the run's worktree)
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_9003964fa090 backend-bvt --run run\_9003964f → pass (exit 0 on the run's worktree)
- "$SWARM\_BACKEND\_BIN" py -m scripts.feature\_map replay --affected --run run\_9003964f → pass (35 walks of the 18 reached features pass on this tree)
- 3 more in run_audit.json
