# # W1 · SwarmAI reads its internal capabilities from one private toolkit package… · Audit through DELIVER

Delivered: # W1 · SwarmAI reads its internal capabilities from one private toolkit package (design §4.2, §5 step 1, public part) Design: Projects/SwarmAI/2-understanding/knowledge/designs/2026-12-10-internal-ove. Landing checks passed (system-observed: the run's git trees and event log). Test results (agent-reported): read by a review expert, not rerun. Review answers (agent-reported): the experts' own words.

## Run Audit

| Dimension | Result | This run |
|---|---|---|
| Run Isolation | PASS | isolated · 1/1 repos · 0 contamination |
| Speed | N/A | 1h 24m wall · 1h 24m active · no baseline yet (0/5 runs) |
| Quality | WARN | 1/1 verification · 1 not run · 10/15 findings closed (25 reported; within 10 lines of one file they count once) (6 test-closed, confirmed by review) · 3 HIGH findings open · +2 more |
| Autonomy | PASS | 0 answers · 0 rescues · 0 required approvals (approvals are oversight, not interventions) |
| Token Cost | N/A | 1.3M comparable · 1.0M input · 287k output · 55.6M cache reads, not counted · 56.9M billed · host-session responses in the run window · no baseline yet (0/5 runs) |

Project Agent: SwarmAI · code-change · 13 checks · 21 policies

Knowledge: design recalled · 7 · cited 0

## Decisions

- D1 · Where do toolkit skills rank against the person's own skills? → Toolkit skills are scanned before the person's \~/.swarm-ai/skills. Why: the design makes the toolkit the one copy; an older personal copy must not shadow it (BUILD report · swarmai, agent)
- D2 · Where does a manifest gate come from? → A gate named in the manifest is taken from &lt;toolkit&gt;/gates/ first, else the shipped template. Why: the toolkit can list no\_git\_push without carrying a copy (BUILD report · swarmai, agent)
- D3 · Does the s\_internal- prefix still mark an internal skill? → s\_internal- prefix still counts as an internal skill for stays\_home and package exclusion. Why: a Hive has no toolkit; without the prefix it could no longer drop internal skills an older host sends (BUILD report · swarmai, agent)
- D4 · Regenerate the shipped-hash table for the edited s\_ddd-manager template? → The s\_ddd-manager template text was updated; the shipped-hash table was not regenerated. Why: Brains no longer store copies of s\_ddd-\* (precondition change), so the new version never appears in a Brain; the table only recognises old copies (BUILD report · swarmai, agent)
- D1 · What is the no\_git\_push gate's scope? → A guard against pushing by habit or mistake, aligned with core.security\_hooks.\_is\_reserved\_action, failing closed on forms it cannot read; documented as not a security boundary. Why: a text gate over a shell line cannot see a program that pushes by itself or a config-file alias; the product's own push check takes the same stance and names credentials as the control. Each concrete bypass a reviewer named is a refused test case (TEST report · swarmai, agent)

## Review coverage (from each expert's transcript)

- security · review r1: read 100% of its prompt · 6/26 tool calls
- correctness · review r1: read 100% of its prompt · 13/27 tool calls
- correctness · review r2: read 100% of its prompt · 7/25 tool calls
- security · review r2: read 100% of its prompt · 7/25 tool calls
- security · review r1: read 100% of its prompt · 6/25 tool calls
- correctness · review r1: read 100% of its prompt · 12/25 tool calls
- security · review r2: read 100% of its prompt · 8/26 tool calls
- security · review r2: read 100% of its prompt · 6/26 tool calls
- correctness · review r1: read 100% of its prompt · 3/25 tool calls
- security · review r1: read 100% of its prompt · 5/25 tool calls
- security · review r2: read 100% of its prompt · 8/27 tool calls

Full machine-readable audit is stored with this run.

## Tests (reported by the agent, not rerun by the pipeline; review experts read these reports)

- build · swarmai @ 2818696ec33f: 6 pass, 0 fail, 0 not run
- test · swarmai @ 7add04b86f45: 10 pass, 0 fail, 1 not run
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
- changed paths under no target: .gitignore, scripts/ship\_range\_scan.py
- changed paths the targets ignore: backend/tests/cdf\_materializer\_allowlist.txt, backend/tests/conftest.py, backend/tests/test\_bind\_code\_host\_profiles.py, backend/tests/test\_internal\_toolkit.py, backend/tests/test\_project\_crud\_properties.py, backend/tests/test\_protected\_paths.py, backend/tests/test\_range\_exposure\_scan.py, backend/tests/test\_ship\_engine.py


TEST · swarmai:
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_010116db20f5 backend-import-smoke --run run\_010116db → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_010116db20f5 backend-problem-values --run run\_010116db → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_010116db20f5 backend-security-scan --run run\_010116db → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_010116db20f5 skills-lint --run run\_010116db → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_010116db20f5 experts-lint --run run\_010116db → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_010116db20f5 version-check --run run\_010116db → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_010116db20f5 lint-terms-diff --run run\_010116db → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_010116db20f5 docs-frontmatter-diff --run run\_010116db → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_010116db20f5 backend-bvt --run run\_010116db → pass
- /home/swarm/.swarm-ai/SwarmWS/Hive/work/so\_010116db20f5/repos/swarmai/backend/.venv/bin/python -m pytest tests/test\_internal\_toolkit.py tests/test\_bind\_code\_host\_profiles.py templates/gate-templates/t → pass (the change's own tests (toolkit, provisioning, gate template); no work-order check runs the template's tests)
- 1 more in run_audit.json

## Not run (the agent's reason, not checked)

- swarmai · "$SWARM\_BACKEND\_BIN" py -m scripts.feature\_map replay --affected --run run\_010116db: environment: every reached walk reports 'runtime unavailable' (the replay sandbox's metadata-service network rule is not active on this machine); 22 walks listed not\_run, none failed
