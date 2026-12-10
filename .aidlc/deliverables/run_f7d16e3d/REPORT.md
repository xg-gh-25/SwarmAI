# # W0 · Push-scan hardening and removing what already leaked (design §4.1, §5 st… · Audit through DELIVER

Delivered: # W0 · Push-scan hardening and removing what already leaked (design §4.1, §5 step 0) Design: Projects/SwarmAI/2-understanding/knowledge/designs/2026-12-10-internal-overlay.md in the SwarmAI Brain (rea. Landing checks passed (system-observed: the run's git trees and event log). Test results (agent-reported): read by a review expert, not rerun. Review answers (agent-reported): the experts' own words.

## Run Audit

| Dimension | Result | This run |
|---|---|---|
| Run Isolation | PASS | isolated · 1/1 repos · 0 contamination |
| Speed | N/A | 1h 2m wall · 1h 2m active · no baseline yet (0/5 runs) |
| Quality | WARN | 1/1 verification · 1 not run · 9/10 findings closed (11 reported; within 10 lines of one file they count once) (7 test-closed, confirmed by review) |
| Autonomy | PASS | 0 answers · 0 rescues · 0 required approvals (approvals are oversight, not interventions) |
| Token Cost | N/A | 894k comparable · 706k input · 188k output · 45.3M cache reads, not counted · 46.2M billed · host-session responses in the run window · no baseline yet (0/5 runs) |

Project Agent: SwarmAI · code-change · 13 checks · 21 policies

Knowledge: design recalled · 7 · cited 0

## Decisions

- D1 · The packager's tuple also holds two tool-name patterns; do they move? → Only the four internal code-host patterns and the 12-digit pattern move into backend/core/exposure\_rules.py; the packager keeps its tool-name patterns. Why: Tool names are tolerated where they already appear; a built-in tool-name rule would refuse ordinary pushes. The packager's tuple is unchanged in content and order (BUILD report · swarmai, agent)
- D2 · The bare 12-digit pattern hits about 300 made-up test ids and UUID tails in the tree → The scan's rule exempts made-up shapes (two or fewer distinct digits, a repeated unit, a counting run, groups of repeated digits) and a UUID's last group, and adds the grouped 4-4-4 form; the packager keeps the bare pattern. Why: Without the exemption every test that writes 123456789012 would be refused at push; the exempt shapes are not real account ids. A real one was found written as 4-4-4 groups in the UI tests (BUILD report · swarmai, agent)
- D3 · How the range scan gets origin's rules → backend/core/exposure\_rules.py is loaded by path and listed in \[ship\] rules. Why: SHIP sets \[ship\] rules paths to origin's copy, so a landing cannot loosen the rules that scan it (test\_a\_landing\_cannot\_loosen\_the\_built\_in\_rules\_that\_scan\_it) (BUILD report · swarmai, agent)
- D4 · False positives of the existing rules found by --tree → AWS's own private DNS suffixes (ec2.internal, compute.internal) and CI/system home accounts (the list lint\_skills already exempts) are excepted; tests that must contain a flagged value assemble it at run time with fictional names. Why: These are the same for every user and not an organisation's internal names (BUILD report · swarmai, agent)
- D5 · Functional internal skill names in INTERNAL\_DDD\_SKILLS → Three fingerprints in .swarmai/range-scan-allowlist.txt with a reason. Why: The core still provisions them until the internal skills ship as a separate package; renaming them now breaks internal provisioning (BUILD report · swarmai, agent)

## Review coverage (from each expert's transcript)

- security · review r1: read 100% of its prompt · 9/27 tool calls
- correctness · review r1: read 100% of its prompt · 18/27 tool calls
- security · review r2: read 100% of its prompt · 5/25 tool calls
- correctness · review r2: read 100% of its prompt · 5/25 tool calls
- security · review r1: read 100% of its prompt · 2/25 tool calls
- correctness · review r1: read 100% of its prompt · 8/25 tool calls
- correctness · review r2: read 100% of its prompt · 6/25 tool calls

Full machine-readable audit is stored with this run.

## Tests (reported by the agent, not rerun by the pipeline; review experts read these reports)

- build · swarmai @ f004f4beefff: 5 pass, 1 fail, 0 not run
- test · swarmai @ 324f71c5313d: 14 pass, 0 fail, 1 not run
- the Brain's checks (code-change), as the TEST reports name them:
  - backend-import-smoke: pass
  - backend-problem-values: pass
  - backend-security-scan: pass
  - skills-lint: pass
  - experts-lint: pass
  - desktop-typecheck: pass
  - desktop-contract-lint: pass
  - desktop-build: pass
  - version-check: pass
  - backend-bvt: pass
  - frontend-run-frontend-tests: pass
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
- – canvas-feature-checks-w3nq · \* [\*] not\_run: runtime unavailable
- – plan-card-dag-p4c8 · \* [\*] not\_run: runtime unavailable
- – bots-inbox-bot-goal-r4wk · \* [\*] not\_run: runtime unavailable
- – bots-inbox-while-slow-m8qd · \* [\*] not\_run: runtime unavailable
- – bots-reply-survives-sources-h2tc · \* [\*] not\_run: runtime unavailable
- changed paths under no target: .swarmai/pipeline.toml, .swarmai/range-scan-allowlist.txt, docs/design/2026-10-25-skill-listing-recall-and-cleanup.md, docs/design/2026-10-27-swarm-out.md, docs/design/2026-10-28-knowledge-addressing.md, docs/design/2026-10-28-project-agent-flow.md, docs/design/2026-10-29-cdf-session-review.md, docs/design/2026-10-30-dispatch-center.md, docs/design/2026-10-31-swarmai-aws-account.md, docs/design/2026-11-20-swarm-out-multi-carrier.md
- changed paths the targets ignore: backend/tests/test\_code\_intel\_bound\_graph.py, backend/tests/test\_code\_intel\_build.py, backend/tests/test\_context\_directory\_loader.py, backend/tests/test\_ddd\_bind\_orchestration.py, backend/tests/test\_ddd\_bindings.py, backend/tests/test\_ddd\_bindings\_sync\_back.py, backend/tests/test\_ddd\_packager.py, backend/tests/test\_ddd\_skill\_registry.py, backend/tests/test\_ddd\_tier\_mount.py, backend/tests/test\_elastic\_hive\_provisioning.py


TEST · swarmai:
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_f7d16e3df6f7 backend-import-smoke --run run\_f7d16e3d → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_f7d16e3df6f7 backend-problem-values --run run\_f7d16e3d → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_f7d16e3df6f7 backend-security-scan --run run\_f7d16e3d → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_f7d16e3df6f7 skills-lint --run run\_f7d16e3d → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_f7d16e3df6f7 experts-lint --run run\_f7d16e3d → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_f7d16e3df6f7 desktop-typecheck --run run\_f7d16e3d → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_f7d16e3df6f7 desktop-contract-lint --run run\_f7d16e3d → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_f7d16e3df6f7 desktop-build --run run\_f7d16e3d → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_f7d16e3df6f7 version-check --run run\_f7d16e3d → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_f7d16e3df6f7 backend-bvt --run run\_f7d16e3d → pass
- 5 more in run_audit.json

## Not run (the agent's reason, not checked)

- swarmai · "$SWARM\_BACKEND\_BIN" py -m scripts.feature\_map replay --affected --run run\_f7d16e3d: all 22 reached walks were not run for an environment reason: the replay sandbox's network rule that keeps it off the instance metadata service is not in force on this machine (runtime unavailable). The desktop change is comments and test fixtures only (where.ts and AccountConnectedNotice.tsx comment
