# Make EC2, SSH and Elastic Hives follow the Host's exact build by one behind rul… · Audit through DELIVER

Delivered: Make EC2, SSH and Elastic Hives follow the Host's exact build by one behind rule, with the Host producing a missing package (hive/release.sh) and Elastic image (private ECR) itself when it can, record. Landing checks passed (system-observed: the run's git trees and event log). Test results (agent-reported): read by a review expert, not rerun. Review answers (agent-reported): the experts' own words.

## Run Audit

| Dimension | Result | This run |
|---|---|---|
| Run Isolation | PASS | isolated · 1/1 repos · 0 contamination |
| Speed | PASS | 1h 55m wall · 1h 55m active · 40.0% budget |
| Quality | WARN | 1/1 verification · 1 not run · 11/12 findings closed (14 reported; within 10 lines of one file they count once) (5 test-closed, confirmed by review) |
| Autonomy | PASS | 0 answers · 0 rescues · 0 required approvals (approvals are oversight, not interventions) |
| Token Cost | PASS | 1.3M comparable · 979k input · 291k output · 73.9M cache reads, not counted · 75.2M billed · $28.44 book cost · host-session responses in the run window · 31.2% budget |

Project Agent: SwarmAI · code-change · 11 checks · 7 rules · 2 watches

Knowledge: requirement none · 0 · design recalled · 7 · cited 2 (+5 found on demand) · searched the DDD 2×

## Decisions

- D1 · How does a Host running a desktop bundle find the checkout it was built from? → desktop/scripts/build-backend.sh writes BUILD\_SOURCE.json ({root}) into the bundle (empty under CI); core/build\_identity.source\_root() accepts it only when it is an existing git work tree holding hive/release.sh; a Host run from its checkout uses that checkout. Why: A bundle has no other link to its source; a CI-built release names no root, so a released Host never builds (DESIGN\_SPEC, agent)
- D2 · Build from a checkout that has moved on since the Host was built? → No: the producer computes the checkout's build identity and records 'the checkout is at build X now' when it is not the Host's. Why: release.sh would otherwise package another build under the Host's version, which no Hive should take as the Host's (DESIGN\_SPEC, agent)
- D3 · Same version, Host build cannot be produced: move the Hive to the published package of the version? → No: keep today's strict refusal (nothing sent) with the reason recorded once; only a Hive at another version follows the version's published package. Why: Never worse than today: a same-version Hive may be on a newer build than the published one (DESIGN\_SPEC, agent)
- D4 · Which Elastic image repository does the Host push to? → Only &lt;account&gt;.dkr.ecr.&lt;region&gt;.amazonaws.com/swarmai-hive in the Settings account, created when missing; hive\_agentcore\_image is set to it together with hive\_agentcore\_image\_managed (the marker that SwarmAI set it); a setting naming anything else is the person's and is used as is. Why: The person's choice is never replaced, and the marker lets a later released Host return to the released image (DESIGN\_SPEC, agent)
- D5 · Where is 'recorded once' kept? → A per-process memo in host\_artifacts keyed by (version, build id) for packages and (account, region, tag) for images; the reason is written to the Hive row's error\_message by the update that met it, and hive\_idle / ssh follow skip a same-version Hive whose target is memoised. Why: A new Host build or a restart is a new target and tries again; no hourly loop (DESIGN\_SPEC, agent)
- D6 · Does an EC2 update that ends on another build raise? → No: it records a note on the row and returns; update-hive reads on\_host\_build. Why: Raising would fail a dispatch's wake that today goes through (DESIGN\_SPEC, agent)
- D7 · An SSH machine's image tag was the version alone, so BUILD\_SH kept the old image for another build of the same version → Tag the image &lt;version&gt;-h&lt;helper&gt;-p&lt;package digest&gt; and record it in carrier\_config.image\_tag; renewal uses the recorded tag (a machine from before has none and keeps the old tag). Why: Without it the SSH follow of a same-version build swaps the container onto the same old image (BUILD report · swarmai, agent)
- D8 · The Host pushes with ECR permissions the template did not grant → A separate elastic\_image action list scoped to the account's swarmai-hive repository, not part of run\_elastic\_checks. Why: Without them nothing can be pushed; keeping them out of the Elastic turn-on check means an account without them still gets Elastic Workers on the released image (BUILD report · swarmai, agent)
- D9 · A GitHub release that does not answer → \_ReleaseUnread: not taken as 'none published', so no build is attempted and the refusal is not final. Why: A released Host with a flaky network must never be marked as unable to follow until restart (BUILD report · swarmai, agent)

## Findings

Considered and not taken:

- A2 · Build the Hive package (and image) at Host build time: ./prod.sh build also runs hive/release.sh and build\_image.sh. Not taken: Covers only Hosts built with prod.sh (not a Host run from its checkout by dev.sh), costs minutes on every dev build whether or not any Hive follows, needs docker and the AWS account at build time, and when it fails nobody is told at the moment a Hive needs it; the follow would still need its own fallback
- A3 · Let each Hive build the Host's source itself from a git bundle the Host sends. Not taken: A Hive has no build toolchain contract for the frontend and the image, Elastic has no shell at all, and it moves the Host's private checkout onto every Hive; far larger change with a worse trust boundary
- A4 · Build the package from the Host build's commit in a temporary git worktree when the checkout has moved on. Not taken: The build id covers uncommitted edits, so the commit often does not reproduce the build; a fresh worktree also needs npm ci and a frontend build. The checkout's dist/ (where an earlier production left the package) already covers the common case; a moved checkout is recorded as the reason

Requirements analysis:

- missing\_edge (R2.1): The checkout may have moved on since the Host was built: release.sh would package another build. The producer computes the checkout's identity first and records 'checkout moved on' instead of building the wrong package. → rewritten
- missing\_edge (R4.5): Once SwarmAI points hive\_agentcore\_image at its private repository, a later released Host would look there and find no released tag; the setting is cleared back to the released image when the released repository has the tag. → rewritten
- missing\_edge (R3.3): At the same version with no package of the Host's build, the update keeps today's refusal (nothing sent) rather than moving the Hive to whatever published build exists; at another version it follows the version's published package. → rewritten
- missing\_edge (R6.1): hive/release.sh uploads with the local aws CLI's default credentials; the Host's own run passes --no-upload and uploads through the Settings session. → rewritten

## Review coverage (from each expert's transcript)

- security · review r1: read 100% of its prompt · 8/27 tool calls
- correctness · review r1: read 100% of its prompt · 17/27 tool calls
- correctness · review r2: read 100% of its prompt · 8/25 tool calls
- security · review r2: read 100% of its prompt · 11/26 tool calls
- security · review r1: read 100% of its prompt · 3/25 tool calls
- correctness · review r1: read 100% of its prompt · 11/25 tool calls
- correctness · review r2: read 100% of its prompt · 5/25 tool calls
- security · review r2: read 100% of its prompt · 6/25 tool calls

Full machine-readable audit is stored with this run.

## Tests (reported by the agent, not rerun by the pipeline; review experts read these reports)

- build · swarmai @ c97512fb1ae7: 7 pass, 0 fail, 0 not run
- test · swarmai @ 12a56f32b2c7: 12 pass, 0 fail, 1 not run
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
  - frontend-run-frontend-tests: not_run

## Feature checks

**swarmai**:
- ✓ first-run-setup-q8rx · setup wizard, then Configure later [compact] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_4da165a0/artifacts/feature-checks/swarmai/0/0-0-test-finished-1.png
- ✓ first-run-setup-q8rx · setup wizard, then Configure later [regular] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_4da165a0/artifacts/feature-checks/swarmai/1/0-0-test-finished-1.png
- ✓ pipeline-view-vmna · opens from the left nav and closes [compact] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_4da165a0/artifacts/feature-checks/swarmai/2/0-0-test-finished-1.png
- ✓ pipeline-view-vmna · opens from the left nav and closes [regular] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_4da165a0/artifacts/feature-checks/swarmai/3/0-0-test-finished-1.png
- ✓ todo-view-55s5 · opens from the left nav and closes [compact] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_4da165a0/artifacts/feature-checks/swarmai/4/0-0-test-finished-1.png
- ✓ todo-view-55s5 · opens from the left nav and closes [regular] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_4da165a0/artifacts/feature-checks/swarmai/5/0-0-test-finished-1.png
- ✓ jobs-view-k98s · opens from the left nav and closes [compact] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_4da165a0/artifacts/feature-checks/swarmai/6/0-0-test-finished-1.png
- ✓ jobs-view-k98s · opens from the left nav and closes [regular] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_4da165a0/artifacts/feature-checks/swarmai/7/0-0-test-finished-1.png
- ✓ settings-view-ze9a · opens with its sections, Escape closes [compact] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_4da165a0/artifacts/feature-checks/swarmai/8/0-0-test-finished-1.png
- ✓ settings-view-ze9a · opens with its sections, Escape closes [regular] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_4da165a0/artifacts/feature-checks/swarmai/9/0-0-test-finished-1.png
- ✓ brain-hub-bvcc · shows the built-in Brains [compact] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_4da165a0/artifacts/feature-checks/swarmai/10/0-0-test-finished-1.png
- ✓ brain-hub-bvcc · shows the built-in Brains [regular] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_4da165a0/artifacts/feature-checks/swarmai/11/0-0-test-finished-1.png
- ✓ capabilities-view-6qa4 · lists the apps, and the other views can be chosen [compact] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_4da165a0/artifacts/feature-checks/swarmai/12/0-0-test-finished-1.png
- ✓ capabilities-view-6qa4 · lists the apps, and the other views can be chosen [regular] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_4da165a0/artifacts/feature-checks/swarmai/13/0-0-test-finished-1.png
- ✓ chat-tab-draft-nfu9 · a new tab starts empty and the first keeps its draft [compact] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_4da165a0/artifacts/feature-checks/swarmai/14/0-0-test-finished-1.png
- ✓ chat-tab-draft-nfu9 · a new tab starts empty and the first keeps its draft [regular] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_4da165a0/artifacts/feature-checks/swarmai/15/0-0-test-finished-1.png
- ✓ no-account-banner-6atk · the banner opens Settings [compact] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_4da165a0/artifacts/feature-checks/swarmai/16/0-0-test-finished-1.png
- ✓ no-account-banner-6atk · the banner opens Settings [regular] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_4da165a0/artifacts/feature-checks/swarmai/17/0-0-test-finished-1.png
- ✓ api-health-q56c · The backend answers health checks [command] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_4da165a0/artifacts/feature-checks/swarmai/18/0-0-app-walk-api-health-q56c.log
- – chat-send-stream-h4kw · \* [\*] not\_run: launch failed
- ✓ chat-send-stream-h4kw · send, stream, survive a reload [compact] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_4da165a0/artifacts/feature-checks/swarmai/20/0-0-test-finished-1.png
- ✓ chat-send-stream-h4kw · send, stream, survive a reload [regular] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_4da165a0/artifacts/feature-checks/swarmai/21/0-0-test-finished-1.png
- – chat-tool-card-m2rp · \* [\*] not\_run: launch failed
- ✓ chat-tool-card-m2rp · a Bash step, then the answer that quotes it [compact] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_4da165a0/artifacts/feature-checks/swarmai/23/0-0-test-finished-1.png
- ✓ chat-tool-card-m2rp · a Bash step, then the answer that quotes it [regular] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_4da165a0/artifacts/feature-checks/swarmai/24/0-0-test-finished-1.png
- – chat-tabs-apart-x7tn · \* [\*] not\_run: launch failed
- ✓ chat-tabs-apart-x7tn · two tabs stream at once, each keeps its own reply [compact] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_4da165a0/artifacts/feature-checks/swarmai/26/0-0-test-finished-1.png
- ✓ chat-tabs-apart-x7tn · two tabs stream at once, each keeps its own reply [regular] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_4da165a0/artifacts/feature-checks/swarmai/27/0-0-test-finished-1.png
- – chat-stop-p9ds · \* [\*] not\_run: launch failed
- ✓ chat-stop-p9ds · Stop ends the reply, adds nothing after, and the chat goes on [compact] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_4da165a0/artifacts/feature-checks/swarmai/29/0-0-test-finished-1.png
- ✓ chat-stop-p9ds · Stop ends the reply, adds nothing after, and the chat goes on [regular] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_4da165a0/artifacts/feature-checks/swarmai/30/0-0-test-finished-1.png
- – chat-model-error-b3qz · \* [\*] not\_run: launch failed
- ✓ chat-model-error-b3qz · one error, no spinner, the next message works [compact] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_4da165a0/artifacts/feature-checks/swarmai/32/0-0-test-finished-1.png
- ✓ chat-model-error-b3qz · one error, no spinner, the next message works [regular] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_4da165a0/artifacts/feature-checks/swarmai/33/0-0-test-finished-1.png
- – chat-thinking-t5wq · \* [\*] not\_run: launch failed
- ✓ chat-thinking-t5wq · a thought, its answer, and the turn after [compact] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_4da165a0/artifacts/feature-checks/swarmai/35/0-0-test-finished-1.png
- ✓ chat-thinking-t5wq · a thought, its answer, and the turn after [regular] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_4da165a0/artifacts/feature-checks/swarmai/36/0-0-test-finished-1.png
- – runs-grouped-plan-g7k2 · \* [\*] not\_run: launch failed
- ✓ runs-grouped-plan-g7k2 · the runs of one dispatch-many are one group in Canvas Runs, J walks them [compact] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_4da165a0/artifacts/feature-checks/swarmai/38/0-0-test-finished-1.png
- ✓ runs-grouped-plan-g7k2 · the runs of one dispatch-many are one group in Canvas Runs, J walks them [regular] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_4da165a0/artifacts/feature-checks/swarmai/39/0-0-test-finished-1.png
- – plan-card-dag-p4c8 · \* [\*] not\_run: launch failed
- ✓ plan-card-dag-p4c8 · a dispatch-many of two packages is one plan card in the chat, its nodes open their big cards [compact] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_4da165a0/artifacts/feature-checks/swarmai/41/0-0-test-finished-1.png
- ✓ plan-card-dag-p4c8 · a dispatch-many of two packages is one plan card in the chat, its nodes open their big cards [regular] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_4da165a0/artifacts/feature-checks/swarmai/42/0-0-test-finished-1.png
- changed paths under no target: hive/release.sh
- changed paths the targets ignore: backend/tests/conftest.py, backend/tests/test\_aws\_permissions.py, backend/tests/test\_hive\_follow\_host\_build.py, backend/tests/test\_ssh\_provisioner.py, backend/tests/test\_swarm\_out\_host.py, backend/tests/test\_zero\_touch.py


TEST · swarmai:
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_4da165a069b3 backend-import-smoke --run run\_4da165a0 → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_4da165a069b3 backend-problem-values --run run\_4da165a0 → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_4da165a069b3 backend-security-scan --run run\_4da165a0 → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_4da165a069b3 skills-lint --run run\_4da165a0 → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_4da165a069b3 experts-lint --run run\_4da165a0 → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_4da165a069b3 version-check --run run\_4da165a0 → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_4da165a069b3 desktop-typecheck --run run\_4da165a0 → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_4da165a069b3 desktop-contract-lint --run run\_4da165a0 → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_4da165a069b3 desktop-build --run run\_4da165a0 → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_4da165a069b3 backend-bvt --run run\_4da165a0 → pass (passed on its second run; the first stopped at a pytest-timeout in an unrelated TestClient shutdown while two other work orders ran BVT and vitest on this machine)
- 3 more in run_audit.json

## Not run (the agent's reason, not checked)

- swarmai · "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_4da165a069b3 frontend-run-frontend-tests --run run\_4da165a0: the whole vitest suite runs longer than this session's 600 s foreground ceiling (stopped by its wall-clock cap after about 10 minutes with 5299 tests passed and none failed), and a background run is refused here; the change touches no desktop/src file (only desktop/scripts/build-backend.sh, which vi
