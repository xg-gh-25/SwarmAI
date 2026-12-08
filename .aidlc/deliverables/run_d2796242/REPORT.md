# Build the "github" code-review source adapter of docs/design/2026-12-08-bots-re… · Audit through DELIVER

Delivered: Build the "github" code-review source adapter of docs/design/2026-12-08-bots-review.md in the swarmai repo (read §3.1, §3.7, §4, §8 contract), as backend/core/bots/review\_sources/github.py, registered. Landing checks passed (system-observed: the run's git trees and event log). Test results (agent-reported): read by a review expert, not rerun. Review answers (agent-reported): the experts' own words.

## Run Audit

| Dimension | Result | This run |
|---|---|---|
| Run Isolation | PASS | isolated · 1/1 repos · 0 contamination |
| Speed | N/A | 58m 32s wall · 58m 32s active · no baseline yet (0/5 runs) |
| Quality | WARN | 1/1 verification · 1 not run · 8/10 findings closed (17 reported; within 10 lines of one file they count once) (7 test-closed, confirmed by review) |
| Autonomy | PASS | 0 answers · 0 rescues · 0 required approvals (approvals are oversight, not interventions) |
| Token Cost | N/A | 944k comparable · 737k input · 206k output · 21.0M cache reads, not counted · 21.9M billed · host-session responses in the run window · no baseline yet (0/5 runs) |

Project Agent: SwarmAI · code-change · 13 checks · 20 policies

Knowledge: design recalled · 7 · cited 1

## Decisions

- D1 · How is the integer revision of a (PR, head sha) derived? → The adapter numbers each head sha the first time pending hands it out: one above the PR's highest number so far and above the caller's cursor; kept in app data (state/bots\_review/github-&lt;host&gt;.json). Why: GitHub has no revision number; the commit count repeats across a force-push, which would hide a new head behind an already-reviewed number (BUILD report · swarmai, agent)
- D2 · Which version of AGENTS.md and .kiro/steering does fetch read? → The pull request's base commit. Why: The head version is written by the PR's author, who could rewrite the standards the review applies; the head's own changes to them are in files/ anyway (BUILD report · swarmai, agent)
- D3 · What are 'tickets' on GitHub? → Same-repository #&lt;n&gt; issues in the title (at most 5); ABC-12 style ids are listed in change.json as tickets\_not\_read. Why: GitHub has no ticket store for \[A-Z\]+-\\d+ ids, and reading another repository would follow a link the author chose (BUILD report · swarmai, agent)
- D4 · What happens to a comment whose lines are outside the diff? → It goes into the pending review's body prefixed with its place, and its ref is the review's. Why: GitHub refuses the whole review when one inline comment is off the diff (BUILD report · swarmai, agent)
- D5 · §8 names missing on the base → Added ReviewComment and register\_review\_source to core/bots/inputs.py as minimal stubs; the code\_review kind, work\_of, report\_health and the multiplexer are left to the core (W1). Why: Only these two are needed by the adapter; adding more would collide with the parallel core work (BUILD report · swarmai, agent)
- D6 · R2's LOW: with the poll state lost, a head the person reviewed by hand keeps the cursor's revision, so the Bot does not review it → kept, stated in the module docstring. Why: a head the person already reviewed needs no second review under their name; GitHub's record cannot tell a Bot review from a hand review, and the alternative (cursor+1) reposts a review the Bot already wrote after any state loss (TEST report · swarmai, agent)

## Review coverage (from each expert's transcript)

- security · review r1: read 100% of its prompt · 4/26 tool calls
- correctness · review r1: read 100% of its prompt · 7/26 tool calls
- security · review r2: read 100% of its prompt · 8/26 tool calls
- correctness · review r2: read 100% of its prompt · 11/25 tool calls
- security · review r1: read 100% of its prompt · 3/25 tool calls
- correctness · review r1: read 100% of its prompt · 7/25 tool calls
- security · review r2: read 100% of its prompt · 4/25 tool calls
- correctness · review r2: read 100% of its prompt · 4/25 tool calls
- correctness · review r1: read 100% of its prompt · 2/25 tool calls
- security · review r1: read 100% of its prompt · 4/25 tool calls
- correctness · review r2: read 100% of its prompt · 3/25 tool calls
- security · review r2: read 100% of its prompt · 8/25 tool calls

Full machine-readable audit is stored with this run.

## Tests (reported by the agent, not rerun by the pipeline; review experts read these reports)

- build · swarmai @ 9740ee086f03: 3 pass, 0 fail, 0 not run
- test · swarmai @ dd7560a73915: 11 pass, 0 fail, 1 not run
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
- – bots-inbox-bot-goal-r4wk · \* [\*] not\_run: runtime unavailable
- changed paths the targets ignore: backend/tests/test\_bots\_review\_github.py


TEST · swarmai:
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_d2796242e6b6 backend-import-smoke --run run\_d2796242 → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_d2796242e6b6 backend-problem-values --run run\_d2796242 → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_d2796242e6b6 backend-security-scan --run run\_d2796242 → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_d2796242e6b6 skills-lint --run run\_d2796242 → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_d2796242e6b6 experts-lint --run run\_d2796242 → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_d2796242e6b6 version-check --run run\_d2796242 → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_d2796242e6b6 lint-terms-diff --run run\_d2796242 → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_d2796242e6b6 docs-frontmatter-diff --run run\_d2796242 → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_d2796242e6b6 backend-bvt --run run\_d2796242 → pass
- python -m pytest tests/test\_bots\_review\_github.py -q --timeout=60 -x -p no:cacheprovider → pass
- 2 more in run_audit.json

## Not run (the agent's reason, not checked)

- swarmai · "$SWARM\_BACKEND\_BIN" py -m scripts.feature\_map replay --affected --run run\_d2796242: environment: the reached walk bots-inbox-bot-goal-r4wk could not run on this Hive microVM (swarmai-replay-imds.service, the nftables rule that keeps replay off the instance metadata service, is not active here); the change adds two names to core/bots/inputs.py and touches no Bots page code
