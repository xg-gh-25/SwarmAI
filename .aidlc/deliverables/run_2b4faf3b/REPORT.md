# # Part A — repository kind decided when a binding is written; internal toolchai… · Audit through DELIVER

Delivered: # Part A — repository kind decided when a binding is written; internal toolchain installed by code (design §3.1) Goal: \`bind --local\` and \`bind --url\` write each new binding's \`kind\` and \`delivery\_con. Landing checks passed (system-observed: the run's git trees and event log). Test results (agent-reported): read by a review expert, not rerun. Review answers (agent-reported): the experts' own words.

## Run Audit

| Dimension | Result | This run |
|---|---|---|
| Run Isolation | PASS | isolated · 1/1 repos · 0 contamination |
| Speed | N/A | 34m 12s wall · 34m 12s active · no baseline yet (0/5 runs) |
| Quality | WARN | 1/1 verification · 1 not run · 3/7 findings closed (3 test-closed, confirmed by review) |
| Autonomy | PASS | 0 answers · 0 rescues · 0 required approvals (approvals are oversight, not interventions) |
| Token Cost | N/A | 688k comparable · 558k input · 129k output · 23.7M cache reads, not counted · 24.3M billed · host-session responses in the run window · no baseline yet (0/5 runs) |

Project Agent: SwarmAI · code-change · 13 checks · 20 policies

Knowledge: design recalled · 7 · cited 2

## Decisions

- D1 · Where is the profiles directory protected from agents? → protected\_paths.control\_rules (new profiles\_rule), not runs\_later\_rules. Why: runs\_later\_rules is contractually workspace-only (test\_protected\_paths asserts it) and the profiles live in the backend install; control\_rules is part of protected\_write\_rules, which job\_write\_denied\_rules includes, so jobs are denied it, and it also covers non-owner channel sessions and the owner's sandboxed sessions, which runs\_later\_rules never reached (design intent: agents cannot change it) (BUILD report · swarmai, agent)
- D2 · Which packages may carry the internal toolchain skills? → The internal AIM package keeps them unless visibility is external; an open plugin never carries them. Why: AIM is the internal package format whose consumers have the internal sign-in; an open plugin or an externally visible package is the outflow the design forbids (BUILD report · swarmai, agent)
- D3 · What happens when a profile file cannot be used? → The bind fails (fail-closed); no fallback to the default profile. Why: falling back would silently re-create the original bug (an internal repo recorded external with push-to-main delivery) (BUILD report · swarmai, agent)
- D4 · When is build\_system written into a new binding? → Only when the profile's value is not the default 'none'. Why: keeps a new public-profile binding byte-identical to what binding\_for wrote before (BUILD report · swarmai, agent)

## Review coverage (from each expert's transcript)

- security · review r1: read 100% of its prompt · 7/26 tool calls
- correctness · review r1: read 100% of its prompt · 11/26 tool calls
- security · review r2: read 100% of its prompt · 5/25 tool calls
- correctness · review r2: read 100% of its prompt · 6/25 tool calls
- security · review r1: read 100% of its prompt · 4/25 tool calls
- correctness · review r1: read 100% of its prompt · 5/25 tool calls

Full machine-readable audit is stored with this run.

## Tests (reported by the agent, not rerun by the pipeline; review experts read these reports)

- build · swarmai @ 5f3fd90cefaf: 4 pass, 0 fail, 0 not run
- test · swarmai @ 24f05da41c80: 9 pass, 0 fail, 1 not run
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
- – canvas-feature-checks-w3nq · \* [\*] not\_run: runtime unavailable
- – plan-card-dag-p4c8 · \* [\*] not\_run: runtime unavailable
- – bots-inbox-bot-goal-r4wk · \* [\*] not\_run: runtime unavailable
- – bots-inbox-while-slow-m8qd · \* [\*] not\_run: runtime unavailable
- – bots-reply-survives-sources-h2tc · \* [\*] not\_run: runtime unavailable
- changed paths under no target: .gitignore
- changed paths the targets ignore: backend/tests/test\_bind\_code\_host\_profiles.py


TEST · swarmai:
- python scripts/smoke\_import.py → pass (work-order check via task\_checks run --run run\_2b4faf3b)
- python scripts/lint\_problem\_values.py → pass (work-order check via task\_checks run --run run\_2b4faf3b)
- python scripts/security\_scan.py → pass (work-order check via task\_checks run --run run\_2b4faf3b)
- python scripts/lint\_skills.py → pass (work-order check via task\_checks run --run run\_2b4faf3b)
- python scripts/lint\_experts.py → pass (work-order check via task\_checks run --run run\_2b4faf3b)
- bash scripts/sync-version.sh check → pass (work-order check via task\_checks run --run run\_2b4faf3b)
- python scripts/lint\_terms.py --diff "$BASE" → pass (work-order check via task\_checks run --run run\_2b4faf3b)
- python scripts/lint\_doc\_frontmatter.py --diff "$BASE" → pass (work-order check via task\_checks run --run run\_2b4faf3b)
- bash scripts/run\_bvt.sh → pass (work-order check via task\_checks run --run run\_2b4faf3b)
- py -m scripts.feature\_map replay --affected --run run\_2b4faf3b → not\_run (environment: all 22 reached walks not\_run, 'runtime unavailable' (the replay IMDS network rule swarmai-replay-imds.service is not active on this Hive microVM))

## Not run (the agent's reason, not checked)

- swarmai · py -m scripts.feature\_map replay --affected --run run\_2b4faf3b: environment: all 22 reached walks not\_run, 'runtime unavailable' (the replay IMDS network rule swarmai-replay-imds.service is not active on this Hive microVM)
