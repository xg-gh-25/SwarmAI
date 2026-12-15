# Bug: two SwarmAI Hosts on one AWS account and region fight over the one Elastic… · Audit through DELIVER

Delivered: Bug: two SwarmAI Hosts on one AWS account and region fight over the one Elastic Workers AgentCore runtime, and one deletes the other's; afterwards the victim's Hive record still says \`ready\` while eve. Landing checks passed (system-observed: the run's git trees and event log). Test results (agent-reported): read by a review expert, not rerun. Review answers (agent-reported): the experts' own words.

## Run Audit

| Dimension | Result | This run |
|---|---|---|
| Run Isolation | PASS | isolated · 1/1 repos · 0 contamination |
| Speed | N/A | 1h 59m wall · 1h 59m active · no baseline yet (1/5 runs) |
| Quality | WARN | 1/1 verification · 1 not run · 13/16 findings closed (18 reported; within 10 lines of one file they count once) (9 test-closed, confirmed by review) · 1 fail-to-pass · 1 HIGH finding open · +1 more |
| Autonomy | PASS | 0 answers · 0 rescues · 0 required approvals (approvals are oversight, not interventions) |
| Token Cost | N/A | 1.2M comparable · 948k input · 231k output · 43.3M cache reads, not counted · 44.5M billed · host-session responses in the run window · no baseline yet (1/5 runs) |

Project Agent: SwarmAI · code-change · 13 checks · 25 policies

Knowledge: requirement recalled · 6 · design recalled · 7 · cited 1 (+2 found on demand) · searched the DDD 3×

## Decisions

- D1 · Which stable Host identity → hive/ssh\_identity.host\_id (8 hex in &lt;data dir&gt;/state/hive-ca/host-id). Why: It already exists to tell two Hosts of one account apart, lives in the data directory beside the database (survives a lost row, differs for a probe with its own data dir), and needs no new state (DESIGN\_SPEC, agent)
- D2 · What the no-ARN turn-off may delete → Only a managed runtime carrying this Host's id and this row's id; an adopted runtime has its ARN recorded before it is tagged, so this path only meets runtimes this row created. Why: Never trust a tag this Host just wrote; a legacy runtime with only a row tag may be the old retag, so it is left (named in the design note) (DESIGN\_SPEC, agent)
- D3 · What a turn-off does with a recorded runtime another Host owns → Remove only this Host's row. Why: The person turned Elastic Workers off on this Host; the other Host still uses the runtime (DESIGN\_SPEC, agent)
- D4 · What the standby does for a row whose runtime another Host owns → Fail the row with the owned-elsewhere message and spend no repair. Why: Nothing this Host may change would help; the person decides on the other Host (DESIGN\_SPEC, agent)
- D5 · Legacy runtimes in the field → The owning Host's standby round tags a legacy runtime its ready row uses; turn-on and update tag it too. Why: Without it no existing install is protected until its runtime is recreated; the remaining window is until that Host's next round (DESIGN\_SPEC, agent)
- D6 · Close the race of two Hosts adopting one legacy runtime at once with a read-back after tagging → No read-back; the next standby round's owner read fails the losing Host's row. Why: AWS tags have no conditional write, so a read-back cannot close the race either; the per-round read already resolves it within one round (stated in the design note) (BUILD report · swarmai, agent)
- D7 · How \_keep writes the failed status it derives from AWS → A compare-and-set on the status it read (\_set\_if). Why: A person's turn-off claimed meanwhile must never be overwritten (BUILD report · swarmai, agent)

## Findings

Considered and not taken:

- A2 · Keep the row tag as the only signal and never adopt a managed runtime whose row tag names a row this database does not hold. Not taken: A Host whose row was lost (the case \_create\_or\_reuse exists for) has no row either: it cannot be told from another Host's row, so adoption would be lost.
- A3 · Name the runtime per Host (swarmai\_elastic\_hive\_&lt;host id&gt;) so two Hosts never meet. Not taken: The design is one runtime per account (role trust and permission template scope runtime/swarmai\_elastic\_hive-\*); two Hosts would double the runtimes and quota, and existing runtimes would be orphaned.

Requirements analysis:

- missing\_edge (R1.7): Every runtime in the field today has no Host tag; without stamping, the fix would protect no existing install until its runtime is recreated. → rewritten
- missing\_edge (R1.5): A runtime made by an older SwarmAI whose turn-on stopped before recording its ARN has the row tag but no Host tag; it is not deleted by the no-ARN path (it may also be the old retag), and is left for the person. → rewritten
- missing\_edge (R1.3): Recording the ARN before tagging an adopted runtime means the no-ARN delete path never meets a runtime this row adopted, only one it created. → rewritten
- missing\_edge (R1.8): The execution role SwarmAI-ElasticHive-&lt;region&gt; is one per account and region and its policy names the image repository, so a second Host rewriting it would break the first Host's runtime even with the runtime refused; the owner check runs before \_ensure\_role. → rewritten

## Review coverage (from each expert's transcript)

- gate0-skeptic · evaluate r1: read 100% of its prompt · 5/25 tool calls
- gate0-skeptic · evaluate r1: read 100% of its prompt · 4/25 tool calls
- security · review r1: read 100% of its prompt · 7/26 tool calls
- correctness · review r1: read 100% of its prompt · 10/26 tool calls
- security · review r2: read 100% of its prompt · 4/25 tool calls
- correctness · review r2: read 100% of its prompt · 9/25 tool calls
- correctness · review r1: read 100% of its prompt · 4/25 tool calls
- security · review r1: read 100% of its prompt · 14/25 tool calls
- correctness · review r2: read 100% of its prompt · 6/25 tool calls
- security · review r2: read 100% of its prompt · 5/25 tool calls
- correctness · review r1: read 100% of its prompt · 4/25 tool calls
- security · review r1: read 100% of its prompt · 4/25 tool calls
- correctness · review r2: read 100% of its prompt · 8/25 tool calls
- security · review r2: read 100% of its prompt · 5/25 tool calls

Full machine-readable audit is stored with this run.

## Tests (reported by the agent, not rerun by the pipeline; review experts read these reports)

- build · swarmai @ 4a441afde806: 4 pass, 0 fail, 0 not run
- test · swarmai @ d9ebabed668f: 11 pass, 0 fail, 1 not run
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
- changed paths under no target: docs/design/2026-12-15-elastic-runtime-host-owner.md
- changed paths the targets ignore: backend/tests/test\_elastic\_hive\_owner.py, backend/tests/test\_elastic\_hive\_provisioning.py, backend/tests/test\_swarm\_out\_single\_entry.py


TEST · swarmai:
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_b6ca489c2536 backend-import-smoke --run run\_b6ca489c → pass (exit 0)
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_b6ca489c2536 backend-problem-values --run run\_b6ca489c → pass (exit 0)
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_b6ca489c2536 backend-security-scan --run run\_b6ca489c → pass (exit 0)
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_b6ca489c2536 skills-lint --run run\_b6ca489c → pass (exit 0)
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_b6ca489c2536 experts-lint --run run\_b6ca489c → pass (exit 0)
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_b6ca489c2536 version-check --run run\_b6ca489c → pass (exit 0)
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_b6ca489c2536 lint-terms-diff --run run\_b6ca489c → pass (exit 0)
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_b6ca489c2536 docs-frontmatter-diff --run run\_b6ca489c → pass (exit 0)
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_b6ca489c2536 backend-bvt --run run\_b6ca489c → pass (exit 0)
- .venv/bin/python -m pytest tests/test\_elastic\_hive\_owner.py -x -q -p no:cacheprovider --timeout=50 → pass (25 owner tests; mutation checks on this tree: mut10 9/9, mut7 3/3 caught (earlier batches on this change: 19/19 and 1/1))
- 2 more in run_audit.json

## Not run (the agent's reason, not checked)

- swarmai · scripts.feature\_map replay --affected --run run\_b6ca489c: environment: the pinned Chromium lacks system libraries (libX11 and others) and this machine has no swarm-replay user; the 4 reached features are listed not\_run (runtime unavailable)
