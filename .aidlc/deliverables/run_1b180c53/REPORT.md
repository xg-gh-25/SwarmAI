# The previous attempt ended its first turn while a background explorer sub-agent… · Audit through DELIVER

Delivered: The previous attempt ended its first turn while a background explorer sub-agent was still mapping the desktop surfaces. On this Hive the round closed when the turn ended, so the sub-agent's work was l. Landing checks passed.

## Run Audit

| Dimension | Result | This run |
|---|---|---|
| Run Isolation | PASS | isolated · 1/1 repos · 0 contamination |
| Speed | N/A | 40m 29s wall · 40m 29s active · no baseline yet (0/5 runs) |
| Quality | WARN | 1/1 verification · 2 not run · 6/7 findings closed (9 reported; within 10 lines of one file they count once) (4 test-closed, confirmed by review) |
| Autonomy | PASS | 0 answers · 0 rescues · 0 required approvals (approvals are oversight, not interventions) |
| Token Cost | N/A | 785k comparable · 613k input · 172k output · 38.5M cache reads, not counted · 39.3M billed · host-session responses in the run window · no baseline yet (0/5 runs) |

Project Agent: SwarmAI · code-change · 13 checks · 7 rules · 2 watches

Knowledge: requirement recalled · 6 · design recalled · 7 · cited 0 (+3 found on demand) · searched the DDD 3×

## Decisions

- D1 · How do the status reads, which refuse a caller with no credential, reach the routes from the webview? → callerKeyHeader takes a read flag; the shared api instance passes it from a request option callerKeyOnRead that only services/ship.ts sets. Why: The routes answer only the person or an agent (ship\_engine.\_person\_or\_agent, routers/ship.\_who); the key stays in memory and goes only to the daemon's own origin, as on writes (DESIGN\_SPEC, agent)
- D2 · How is an unanswered binding told apart from one the person turned off, when GET /api/ship/status returns off for both? → The desktop records in localStorage, per bound checkout path, that the person answered the question; a repository with grant off, a known origin branch and no such record shows the question. Why: The contract adds no answered field; asking again on another desktop is harmless, writing a grant without a click is not (DESIGN\_SPEC, agent)
- D3 · How is shipped shown when both status routes drop shipped landings? → Shipped is shown only when the run landed, none of its landings is unshipped in any ledger, and the matching repository's last SHIP pass is newer than the landing; otherwise the chip says landed. Why: Absence alone also fits a landing the ledger has not read yet; the pass time makes it a fact the ledger saw (DESIGN\_SPEC, agent)
- D4 · Which repository of the ledger is a run's? → The one holding a landing owned by the run (owner kind run, id = run id) or the dispatch (owner kind dispatch, id = dispatch id); for shipped, a repository whose checkout folder name or ledger key's origin name equals one of the run's repository names, or the only bound repository when the run names none. Why: The owner is recorded by the ledger from the Agent-Run and Hive-Dispatch trailers; names are only needed once the landing has left the unshipped lists (DESIGN\_SPEC, agent)
- D5 · Where does the ship\_settings confirmation open? → In place, under the Needs You row (the Welcome card and the Need You overlay), as an exported opensShipConfirm(item) beside opensBot and opensSettingsTab; the row's send arrow is hidden for it as for other openers. Why: No overlay is replaced, so the close-after-opener trap (DDD abcc02c1) cannot occur, and an agent cannot confirm, so sending the prompt to chat would not help (DESIGN\_SPEC, agent)
- D6 · Where does a run's ship chip go on the cards? → The local run card: in the Landed commits box of What came back; the Hive run card: under the dispatch track in DispatchHero. Both use the existing StatusBadge. Why: Those are where each card already shows that the change landed; no new zone or card (DDD 442692ba) (DESIGN\_SPEC, agent)
- D7 · Feature-map walk for switch on, see state, confirm a held change? → Not written in this run. Why: No Playwright browser is installed on this Hive, and the walk needs a bound repository with a push remote, a ledger and a held ship\_change landing plus E4's route, none of which a fresh replay sandbox has; an unreplayed spec would ship unverified (BUILD report · swarmai, agent)
- D8 · What does the person's 'Not now' write? → PUT /api/ship/grant off, then the question is marked answered. Why: The answer is the person's decision and is recorded where the grant lives; off is already the default, so nothing pushes (BUILD report · swarmai, agent)

## Findings

Considered and not taken:

- A2 · A new Shipping panel listing every bound repository from GET /api/swarm-out/ship/status, in Settings or Pipelines. Not taken: The task puts the switch where a Brain's bound repositories are already shown; a separate panel is a new surface, and the status route names no Brain, so the rows could not be grouped by Brain either.
- A3 · Read Projects/&lt;Brain&gt;/bindings.yaml through the workspace file API and parse each binding's worktree in the webview to find the Brain's repositories. Not taken: The desktop has no YAML parser, a hand-written binding may spell the path with \~ or a symlink while the routes return real paths, and the ship routes already accept any checkout of a bound repository, which the Brain's local repositories are (bind --local and bind --url both declare one).
- A4 · Send the caller key on every GET. Not taken: Rejected before (DDD decision 17703b8e): a preflight per read on every poll; only the reads that must be identified as the person opt in.

Requirements analysis:

- missing\_edge (R7.2): Both status routes refuse a caller with no credential (ship\_engine.\_person\_or\_agent, routers/ship.\_who), and the desktop sends its caller key on writes only (services/callerKey.ts), so a plain GET from the app would be refused with 403. → rewritten
- missing\_edge (R4.1): GET /api/ship/status returns off both for a repository nobody answered and for one the person turned off, so the daemon cannot tell an unanswered binding apart; the desktop records that it asked. → rewritten
- missing\_edge (R5.2): Both status routes drop shipped landings, so shipped is known only as an absence after a SHIP pass that came after the landing; before such a pass the chip says landed. → rewritten
- missing\_edge (R1.1): The ship routes take any checkout of a bound repository; the Brain's local repositories (bind --local and bind --url both record one) are the bound repositories this machine shows per Brain. → rewritten

## Review coverage (from each expert's transcript)

- security · review r1: read 100% of its prompt · 7/26 tool calls
- correctness · review r1: read 100% of its prompt · 15/26 tool calls
- security · review r2: read 100% of its prompt · 7/25 tool calls
- correctness · review r2: read 100% of its prompt · 8/25 tool calls
- security · review r1: read 100% of its prompt · 5/25 tool calls
- correctness · review r1: read 100% of its prompt · 5/25 tool calls
- correctness · review r2: read 100% of its prompt · 8/25 tool calls

Full machine-readable audit is stored with this run.

## Tests (reported by the agent, not rerun by the pipeline; review experts read these reports)

- build · swarmai @ d05134843e8b: 6 pass, 0 fail, 0 not run
- test · swarmai @ bad89ee797e6: 8 pass, 0 fail, 2 not run
- the Brain's checks (code-change), as the TEST reports name them:
  - backend-import-smoke: not run
  - backend-problem-values: not run
  - backend-security-scan: pass
  - skills-lint: not run
  - experts-lint: not run
  - desktop-typecheck: pass
  - desktop-contract-lint: pass
  - desktop-build: pass
  - version-check: pass
  - backend-bvt: not run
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
- – plan-card-dag-p4c8 · \* [\*] not\_run: runtime unavailable
- changed paths the targets ignore: desktop/src/components/ship/\_\_tests\_\_/RepoShip.test.tsx, desktop/src/components/ship/\_\_tests\_\_/ShipChip.test.tsx, desktop/src/components/ship/\_\_tests\_\_/ShipConfirmPanel.test.tsx, desktop/src/components/ship/\_\_tests\_\_/shipState.test.ts, desktop/src/services/\_\_tests\_\_/ship.test.ts


TEST · swarmai:
- npx tsc --noEmit → pass
- npm run lint:contract → pass
- npm run build → pass (main chunk under its cap (the base had 1.6 kB headroom; the ship panel and chip load lazily))
- npx vitest run → pass (508 files, 5522 tests)
- python scripts/lint\_terms.py --diff 6000190a7de3 → pass
- python scripts/lint\_doc\_frontmatter.py --diff 6000190a7de3 → pass
- python scripts/security\_scan.py → pass
- bash scripts/sync-version.sh check → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.feature\_map replay --affected --run run\_1b180c53 → not\_run (environment: all 18 reached walks report 'runtime unavailable' on this Hive (no Playwright browser or app runtime))
- python scripts/smoke\_import.py; python scripts/lint\_problem\_values.py; python scripts/lint\_skills.py; python scripts/lint\_experts.py; bash scripts/run\_bvt.sh → not\_run (the change touches no backend/, skills or experts file; these task checks run on the landed clone through task\_checks, which records them as not affected or runs them)

## Not run (the agent's reason, not checked)

- swarmai · "$SWARM\_BACKEND\_BIN" py -m scripts.feature\_map replay --affected --run run\_1b180c53: environment: all 18 reached walks report 'runtime unavailable' on this Hive (no Playwright browser or app runtime)
- swarmai · python scripts/smoke\_import.py; python scripts/lint\_problem\_values.py; python scripts/lint\_skills.py; python scripts/lint\_experts.py; bash scripts/run\_bvt.sh: the change touches no backend/, skills or experts file; these task checks run on the landed clone through task\_checks, which records them as not affected or runs them

## Files delivered without being added to git

These files were untracked in the run's worktree (not ignored, never added to git), so they are in this delivery. Check that they belong before pushing: build or test output here usually means the repo's ignore rules do not cover it.

- swarmai: desktop/src/components/ship/RepoShip.tsx
- swarmai: desktop/src/components/ship/ShipChip.tsx
- swarmai: desktop/src/components/ship/ShipConfirmPanel.tsx
- swarmai: desktop/src/components/ship/\_\_tests\_\_/RepoShip.test.tsx
- swarmai: desktop/src/components/ship/\_\_tests\_\_/ShipChip.test.tsx
- swarmai: desktop/src/components/ship/\_\_tests\_\_/ShipConfirmPanel.test.tsx
- swarmai: desktop/src/components/ship/\_\_tests\_\_/shipState.test.ts
- swarmai: desktop/src/components/ship/shipState.ts
- swarmai: desktop/src/services/\_\_tests\_\_/ship.test.ts
- swarmai: desktop/src/services/ship.ts
