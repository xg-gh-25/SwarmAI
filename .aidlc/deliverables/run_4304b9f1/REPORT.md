# Implement the design in the SwarmAI Brain at Projects/SwarmAI/2-understanding/k… · Audit through DELIVER

Delivered: Implement the design in the SwarmAI Brain at Projects/SwarmAI/2-understanding/knowledge/designs/2026-12-14-human-settings.md, in full: Part A first, then Part B, in this one run. Read it whole before. Landing checks passed (system-observed: the run's git trees and event log). Declared checks (system-observed: the exit status of the run's own Bash calls): desktop-typecheck pass. Test results (agent-reported): read by a review expert, not rerun. Review answers (agent-reported): the experts' own words.

## Run Audit

| Dimension | Result | This run |
|---|---|---|
| Run Isolation | PASS | isolated · 1/1 repos · 0 contamination |
| Speed | N/A | 1h 8m wall · 1h 8m active · no baseline yet (0/5 runs) |
| Quality | WARN | 1/1 verification · 1 not run · 14/14 findings closed (17 reported; within 10 lines of one file they count once) (7 test-closed, confirmed by review) · review coverage: security r1 read 82% of its prompt; correctness r1 read 49% of its prompt |
| Autonomy | PASS | 0 answers · 0 rescues · 0 required approvals (approvals are oversight, not interventions) |
| Token Cost | N/A | 1.5M comparable · 1.2M input · 317k output · 97.3M cache reads, not counted · 98.8M billed · host-session responses in the run window · no baseline yet (0/5 runs) |

Project Agent: SwarmAI · code-change · 13 checks · 21 policies

Knowledge: design recalled · 7 · cited 0

## Decisions

- D1 · Does a person-set delivery keep the toolkit's default grant? → No: the default grant applies only while the toolkit's own command delivery is in effect; a person-set delivery (push or other commands) keeps its pre-toolkit meaning, grant the person's alone. Why: The default grants a code review, never a push; and the design says nothing stored today changes meaning (BUILD report · swarmai, agent)
- D2 · What does a broken toolkit profile file do? → Grants nothing by default; a repository the person granted, whose origin is not github.com, reads delivery invalid and nothing is sent. Why: Whether the repository is internal cannot be told, so a push in place of a review is refused (fail closed); github.com can never be covered by a toolkit profile (BUILD report · swarmai, agent)
- D3 · Which absolute or bare first words may a profile command use? → A first word with a '/' that is not absolute is toolkit-relative and confined (realpath, so a symlink out is refused too); an absolute path or a bare program name is used as written, as a person-set command is. Why: The design asks to resolve and confine toolkit-relative paths; the toolkit is the person's and protected, so its absolute commands carry the same authority as the person's own (BUILD report · swarmai, agent)
- D4 · Brain visibility: edit in Human settings or link to Brain Hub? → Inline select in Human settings; Brain Hub's control read-only with the link. Why: The person said they cannot find per-Brain settings in Brain Hub; one editor per setting, no duplicate (BUILD report · swarmai, agent)
- D5 · The in-place markers editor removed from General → Moved into Human settings (InplaceMarkersEditor), its tests ported into HumanSettingsTab.test.tsx; GeneralTab.inplace.test.tsx deleted; the marker placeholder no longer names an internal build-system file. Why: The app-config key keeps working (design A.4), so it needs an editor, and Part B puts it with the other person-only settings (BUILD report · swarmai, agent)
- D6 · The code-review source setting under /api/bots/review-sources → Not listed in Human settings; its existing editor stays. Why: Its route and reader carry an internal tool's name, and nothing added may name one (BUILD report · swarmai, agent)

## Review coverage (from each expert's transcript)

- security · review r1: read 82% of its prompt · 12/28 tool calls
- correctness · review r1: read 49% of its prompt · 24/28 tool calls
- security · review r2: read 100% of its prompt · 4/25 tool calls
- correctness · review r2: read 100% of its prompt · 9/25 tool calls
- correctness · review r1: read 100% of its prompt · 5/25 tool calls
- security · review r1: read 100% of its prompt · 5/25 tool calls
- correctness · review r2: read 100% of its prompt · 7/25 tool calls
- security · review r2: read 100% of its prompt · 3/25 tool calls
- security · review r1: read 100% of its prompt · 2/25 tool calls
- correctness · review r1: read 100% of its prompt · 3/25 tool calls
- correctness · review r2: read 100% of its prompt · 3/25 tool calls

Full machine-readable audit is stored with this run.

## Tests (reported by the agent, not rerun by the pipeline; review experts read these reports)

- build · swarmai @ 7955848c2092: 9 pass, 0 fail, 0 not run
- test · swarmai @ d7c5cbe100de: 14 pass, 0 fail, 1 not run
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
- changed paths under no target: docs/design/2026-12-01-ship-loop.md
- changed paths the targets ignore: backend/tests/test\_human\_settings.py, backend/tests/test\_toolkit\_delivery.py, desktop/src/components/layout/BotsOverlay.test.tsx, desktop/src/components/layout/BrainVisibilityControl.test.tsx, desktop/src/components/settings/\_\_tests\_\_/GeneralTab.inplace.test.tsx, desktop/src/components/settings/\_\_tests\_\_/HumanSettingsTab.test.tsx, desktop/src/components/settings/\_\_tests\_\_/SettingsTabs.test.tsx, desktop/src/components/ship/\_\_tests\_\_/RepoShip.test.tsx, desktop/src/services/\_\_tests\_\_/ship.test.ts


TEST · swarmai:
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_4304b9f1fda0 backend-import-smoke --run run\_4304b9f1 → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_4304b9f1fda0 backend-problem-values --run run\_4304b9f1 → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_4304b9f1fda0 backend-security-scan --run run\_4304b9f1 → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_4304b9f1fda0 skills-lint --run run\_4304b9f1 → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_4304b9f1fda0 experts-lint --run run\_4304b9f1 → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_4304b9f1fda0 desktop-typecheck --run run\_4304b9f1 → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_4304b9f1fda0 desktop-contract-lint --run run\_4304b9f1 → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_4304b9f1fda0 desktop-build --run run\_4304b9f1 → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_4304b9f1fda0 version-check --run run\_4304b9f1 → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_4304b9f1fda0 backend-bvt --run run\_4304b9f1 → pass
- 5 more in run_audit.json

## Not run (the agent's reason, not checked)

- swarmai · "$SWARM\_BACKEND\_BIN" py -m scripts.feature\_map replay --affected --run run\_4304b9f1: 22 reached walks not run for an environment reason: this machine does not enforce the replay sandbox's metadata-service network rule (swarmai-replay-imds.service inactive; needs root + nftables), so swarm-replay refuses to start
