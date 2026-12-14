# Implement the design "Needs You: decide on the card" in the SwarmAI repo. · Audit through DELIVER

Delivered: Implement the design "Needs You: decide on the card" in the SwarmAI repo. The design is settled and accepted by the person: read the SwarmAI Brain's 2-understanding/knowledge/designs/2026-12-14-needs-. Landing checks passed (system-observed: the run's git trees and event log). Declared checks (system-observed: the exit status of the run's own Bash calls): desktop-typecheck pass. Test results (agent-reported): read by a review expert, not rerun. Review answers (agent-reported): the experts' own words.

## Run Audit

| Dimension | Result | This run |
|---|---|---|
| Run Isolation | PASS | isolated · 1/1 repos · 0 contamination |
| Speed | N/A | 1h 13m wall · 1h 13m active · no baseline yet (0/5 runs) |
| Quality | WARN | 1/1 verification · 2 not run · 8/8 findings closed (9 reported; within 10 lines of one file they count once) (6 test-closed, confirmed by review) · review coverage: security r1 read 51% of its prompt |
| Autonomy | PASS | 0 answers · 0 rescues · 0 required approvals (approvals are oversight, not interventions) |
| Token Cost | N/A | 1.1M comparable · 870k input · 238k output · 73.5M cache reads, not counted · 74.6M billed · host-session responses in the run window · no baseline yet (0/5 runs) |

Project Agent: SwarmAI · code-change · 13 checks · 25 policies

Knowledge: design recalled · 7 · cited 0

## Decisions

- D1 · Add the person check to /api/escalations/{p}/{id}/resolve? → No: a new person-only /decide route for the card; /resolve unchanged. Why: test\_person\_only\_decisions records an agent resolving it (the agent relays the person's chat answer); rule 7 says add a separate route then (BUILD report · swarmai, agent)
- D2 · ship\_hold release: change /api/ship/release? → New person-only /api/ship/release/person. Why: /release is the holding session's CLI path (ship\_cli), so it stays person-or-owner (BUILD report · swarmai, agent)
- D3 · Person check on pipelines cancel/resume, local-roots remove, todos mark-cancelled? → Added in place. Why: grep found only the frontend (and tests already sending the person key) calling them; agents use the pipeline CLI and todo\_db.py (BUILD report · swarmai, agent)
- D4 · template\_drift buttons for an untouched copy → Use the new version (apply) / Keep my version; the three listed buttons only for an edited copy. Why: an untouched copy has no edits to merge or drop, so 'merge' and 'drop my changes' would be false (BUILD report · swarmai, agent)
- D5 · idle run's Resume → opens the run's own session with its continue prompt, no PATCH. Why: resume refuses an active run (409); an idle run only needs its session to drive it, as the dashboard's continue does (BUILD report · swarmai, agent)
- D6 · After answering or resuming a run → open its owner session with the continue prompt (as PipelineRunCard does), else say where to continue. Why: nothing drives a run until its session continues it (BUILD report · swarmai, agent)
- D7 · db\_recovery recover of a still-damaged copy → read-check a scratch copy (PRAGMA quick\_check) before recording; refuse with the reason. Why: swapping in a damaged copy would be isolated again at the next start and leave the person on an empty store (BUILD report · swarmai, agent)
- D8 · db\_recovery for preserved settings files and files left in place → settings file: discard only (recover is a JSON repair, asked in chat); left in place: chat only. Why: moving an unparseable file back would only be isolated again; a file left in place is the live file (BUILD report · swarmai, agent)
- D9 · Where the trash goes → send2trash (the OS Trash) for the person's own files: a context file's previous version, a kept skill copy, an isolated store. Why: the design asks for the Trash; it is where the person looks to restore, as the workspace explorer's trash does (BUILD report · swarmai, agent)
- D10 · job\_auth's place to sign in → Settings → Swarm AWS Account (context.settings\_tab); the Welcome row opens it directly. Why: a job runs the model through that account; for a non-AWS sign-in (mwinit, an MCP token) the app has no page, so Ask Swarm in chat stays on the card (BUILD report · swarmai, agent)
- D11 · Welcome card rows of decided kinds → open Needs You (as staged changes already did). Why: the decision lives on the card; filling the chat would bring back the three-step path (BUILD report · swarmai, agent)

## Review coverage (from each expert's transcript)

- security · review r1: read 51% of its prompt · 13/28 tool calls
- correctness · review r1: read 100% of its prompt · 19/28 tool calls
- correctness · review r2: read 100% of its prompt · 4/25 tool calls
- security · review r2: read 100% of its prompt · 5/26 tool calls
- security · review r1: read 100% of its prompt · 4/25 tool calls
- correctness · review r1: read 100% of its prompt · 4/25 tool calls
- security · review r2: read 100% of its prompt · 3/25 tool calls

Full machine-readable audit is stored with this run.

## Tests (reported by the agent, not rerun by the pipeline; review experts read these reports)

- build · swarmai @ 0fe2b5d2138c: 7 pass, 0 fail, 1 not run
- test · swarmai @ 755cc58baa70: 14 pass, 0 fail, 2 not run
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
- changed paths the targets ignore: backend/tests/cdf\_materializer\_allowlist.txt, backend/tests/test\_code\_intel\_auto\_ownership.py, backend/tests/test\_needs\_you\_direct\_actions.py, backend/tests/test\_person\_only\_decisions.py, backend/tests/test\_protected\_paths.py, desktop/src/components/layout/NeedsYouDecisions.test.tsx


TEST · swarmai:
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_00d0640823af backend-import-smoke --run run\_00d06408 → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_00d0640823af backend-problem-values --run run\_00d06408 → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_00d0640823af backend-security-scan --run run\_00d06408 → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_00d0640823af skills-lint --run run\_00d06408 → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_00d0640823af experts-lint --run run\_00d06408 → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_00d0640823af desktop-typecheck --run run\_00d06408 → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_00d0640823af desktop-contract-lint --run run\_00d06408 → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_00d0640823af desktop-build --run run\_00d06408 → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_00d0640823af version-check --run run\_00d06408 → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_00d0640823af backend-bvt --run run\_00d06408 → pass
- 6 more in run_audit.json

## Not run (the agent's reason, not checked)

- swarmai · "$SWARM\_BACKEND\_BIN" py -m scripts.feature\_map replay --affected --run run\_00d06408: all 22 reached walks were not run for an environment reason: this Hive has no replay runtime (swarmai-replay-imds.service, the nftables rule that keeps replays off the instance metadata service, is not active)
- swarmai · visual comparison of each kind with the mockup (dev server, screenshots): the mockup file the design names is not in the Brain's designs folder, and this Hive has no browser to render with
