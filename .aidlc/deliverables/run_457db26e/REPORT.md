# Make the Elastic Workers standby treat an unreadable account as 'cannot tell no… · Audit through DELIVER

Delivered: Make the Elastic Workers standby treat an unreadable account as 'cannot tell now', keep a row out of failed on pre-change transient errors without spending the repair, repair only to confirmed images,. Landing checks passed (system-observed: the run's git trees and event log). Test results (agent-reported): read by a review expert, not rerun. Review answers (agent-reported): the experts' own words.

## Run Audit

| Dimension | Result | This run |
|---|---|---|
| Run Isolation | PASS | isolated · 1/1 repos · 0 contamination |
| Speed | BLOCK | 34m 3s wall · 34m 3s active · no baseline yet (0/5 runs) |
| Quality | WARN | 1/1 verification · 1 not run · 3/5 findings closed (2 test-closed, confirmed by review) · 1 fail-to-pass |
| Autonomy | PASS | 0 answers · 0 rescues · 0 required approvals (approvals are oversight, not interventions) |
| Token Cost | BLOCK | 688k comparable · 550k input · 138k output · 21.5M cache reads, not counted · 22.2M billed · host-session responses in the run window · no baseline yet (0/5 runs) |

Project Agent: SwarmAI · code-change · 13 checks · 17 policies

Knowledge: requirement none · 0 · design recalled · 7 · cited 1 (+5 found on demand) · searched the DDD 2×

## Decisions

- Q1 · Is there a reason in the code or design that a Host must never run the released image of a different build of its version? → No: carriers/agentcore.image\_behind compares display versions, \_target already falls back to the bare version, and the Brain decision 1e43034d says the runtime uses the version's image when no image of the Host's build exists (REQUIREMENTS, agent)
- D1 · Which errors count as 'AWS could not be reached now'? → core.aws\_account.AccountError (NeedsLogin included), aws\_account.credentials\_unavailable / endpoint\_unreachable, ClientError codes ExpiredToken / ExpiredTokenException / RequestExpired, httpx.TransportError, and ElasticUnreachable itself, on the exception or any exception in its \_\_cause\_\_ / \_\_context\_\_ chain. Why: These are the classes core/aws\_account already names for missing credentials and unreachable endpoints; everything else (a refusal, a missing tag) is a real outcome and keeps today's failed + repair-once path (DESIGN\_SPEC, agent)
- D2 · How does run\_update learn the status to go back to? → \_claim returns the row with claimed\_from (the status it moved from); update() and the route POST /elastic/{id}/update pass it to run\_update(prior=...). Without it run\_update keeps today's behaviour (failed). Why: Only the claim knows the prior status; a default would invent one (DESIGN\_SPEC, agent)
- D3 · Only errors before the change call, or any transient error? → Only before UpdateAgentRuntime / DeleteAgentRuntime is sent. Why: An endpoint error on the change call itself may mean AWS received it, so the runtime may be changing; failed is the honest state then (DESIGN\_SPEC, agent)
- D4 · What does a repair target when no image is confirmed? → The tag the image choice confirmed (the same \_image\_for the READY branch uses, including \_own\_image), else the row's current version, which run\_update pins again. Why: A repair never moves to a tag nobody verified; re-applying the image the runtime last ran is what the person did by hand (DESIGN\_SPEC, agent)
- D5 · provision's pre-create transient error → The new row stays failed (it has no runtime); only the repair count is spared. Why: A row without a runtime is not ready; the no-runtime repair path already turns it on again (DESIGN\_SPEC, agent)
- D6 · When does \_own\_image fall back to the released bare version? → Only when SwarmAI's managed private repository is configured and its own build cannot be had now (a cached or fresh reason); the released full build tag is checked before the cached reason. A building image keeps the wait; the person's repository is never touched. Why: The Host's own build stays preferred when it can be made; with IMAGE\_SETTING unset \_target already checked the released bare version (DESIGN\_SPEC, agent)
- D7 · Existing fakes of claim\_disable / run\_disable in test\_swarm\_out\_single\_entry.py follow the old contract → Updated the two fakes: claim\_disable returns the claimed row with claimed\_from, run\_disable takes prior. Why: R27: every consumer of the changed contract migrated, tests included; no existing assertion changed (BUILD report · swarmai, agent)
- D8 · Also the design doc? → One sentence added to §6.8's standby paragraph of docs/design/2026-11-20-swarm-out-multi-carrier.md (and its updated date). Why: The doc describes the repair-once rule; it now says an unreachable account is not a failure and the released-version fallback (BUILD report · swarmai, agent)

## Findings

Considered and not taken:

- A2 · Keep marking rows failed and let the repair retry on a timer (drop \_try\_once for transient errors only). Not taken: The row would still read failed while the runtime is READY, so Swarm Out skips a working carrier for every offline period; the task requires the row to stay as it was.
- A3 · Make \_read\_session raise instead of returning None, so every caller fails the round. Not taken: A public configured repository needs no session to check its tags, and claim's provision path relies on its own pin when the manage session is missing; failing in \_image\_published only where the answer depends on the session keeps those meanings.

Requirements analysis:

- missing\_edge (R2.1): run\_update does not know the status the row had before claim\_update moved it to upgrading; claim\_update must hand it over (the route calls run\_update itself) → rewritten
- missing\_edge (R1.1): a read session may be made (boto3 sessions are lazy) and credentials then fail at describe\_images; that is the same 'cannot tell now', not 'not published' → rewritten
- missing\_edge (R2.4): an endpoint error raised by UpdateAgentRuntime itself may mean the request reached AWS; only errors before the call are kept as not-a-failure → rewritten
- missing\_edge (R2.5): provision's new row has no prior status and no runtime: it stays failed (the honest state, and the one the no-runtime repair path turns on again), and only the repair count is spared → rewritten

## Review coverage (from each expert's transcript)

- gate0-skeptic · evaluate r1: read 100% of its prompt · 7/25 tool calls
- gate0-skeptic · evaluate r1: read 100% of its prompt · 4/25 tool calls
- security · review r1: read 100% of its prompt · 9/26 tool calls
- correctness · review r1: read 100% of its prompt · 11/26 tool calls
- security · review r2: read 100% of its prompt · 5/25 tool calls
- correctness · review r2: read 100% of its prompt · 6/25 tool calls

Full machine-readable audit is stored with this run.

## Tests (reported by the agent, not rerun by the pipeline; review experts read these reports)

- build · swarmai @ 4a36764da9af: 3 pass, 0 fail, 0 not run
- test · swarmai @ c348256f015f: 10 pass, 0 fail, 1 not run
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
- – settings-view-ze9a · \* [\*] not\_run: runtime unavailable
- – no-account-banner-6atk · \* [\*] not\_run: runtime unavailable
- – api-health-q56c · The backend answers health checks [command] not\_run: runtime unavailable
- changed paths under no target: docs/design/2026-11-20-swarm-out-multi-carrier.md
- changed paths the targets ignore: backend/tests/test\_elastic\_hive\_provisioning.py, backend/tests/test\_swarm\_out\_single\_entry.py


TEST · swarmai:
- $SWARM\_BACKEND\_BIN py -m scripts.task\_checks run so\_457db26e6b94 backend-import-smoke --run run\_457db26e → pass
- $SWARM\_BACKEND\_BIN py -m scripts.task\_checks run so\_457db26e6b94 backend-problem-values --run run\_457db26e → pass
- $SWARM\_BACKEND\_BIN py -m scripts.task\_checks run so\_457db26e6b94 backend-security-scan --run run\_457db26e → pass
- $SWARM\_BACKEND\_BIN py -m scripts.task\_checks run so\_457db26e6b94 skills-lint --run run\_457db26e → pass
- $SWARM\_BACKEND\_BIN py -m scripts.task\_checks run so\_457db26e6b94 experts-lint --run run\_457db26e → pass
- $SWARM\_BACKEND\_BIN py -m scripts.task\_checks run so\_457db26e6b94 version-check --run run\_457db26e → pass
- $SWARM\_BACKEND\_BIN py -m scripts.task\_checks run so\_457db26e6b94 lint-terms-diff --run run\_457db26e → pass
- $SWARM\_BACKEND\_BIN py -m scripts.task\_checks run so\_457db26e6b94 docs-frontmatter-diff --run run\_457db26e → pass
- $SWARM\_BACKEND\_BIN py -m scripts.task\_checks run so\_457db26e6b94 backend-bvt --run run\_457db26e → pass
- perl -e 'alarm 115; exec @ARGV' .venv/bin/python -m pytest tests/test\_elastic\_hive\_provisioning.py tests/test\_hive\_follow\_host\_build.py tests/test\_swarm\_out\_single\_entry.py tests/test\_elastic\_round\_li → pass (227 tests: the provisioner's file (new fail-to-pass tests included) and every test file importing the module)
- 1 more in run_audit.json

## Not run (the agent's reason, not checked)

- swarmai · $SWARM\_BACKEND\_BIN py -m scripts.feature\_map replay --affected --run run\_457db26e: environment: the 4 reached walks were not run because this machine lacks the network rule that keeps swarm-replay off the instance metadata service (swarmai-replay-imds.service inactive); no walk failed
