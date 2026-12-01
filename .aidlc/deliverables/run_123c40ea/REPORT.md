# # Hive runs verify less than they should: the Hive's own environment is incompl… · Audit through DELIVER

Delivered: # Hive runs verify less than they should: the Hive's own environment is incomplete Every Hive run today reported the same environment gaps on the EC2 Hive (xg-swarm-remote-demo), so checks that matter. Landing checks passed (system-observed: the run's git trees and event log). Test results (agent-reported): read by a review expert, not rerun. Review answers (agent-reported): the experts' own words.

## Run Audit

| Dimension | Result | This run |
|---|---|---|
| Run Isolation | PASS | isolated · 1/1 repos · 0 contamination |
| Speed | PASS | 1h 35m wall · 1h 35m active · 33.2% budget |
| Quality | WARN | 1/1 verification · 7/8 findings closed (9 reported; within 10 lines of one file they count once) (4 test-closed, confirmed by review) |
| Autonomy | PASS | 0 answers · 0 rescues · 0 required approvals (approvals are oversight, not interventions) |
| Token Cost | PASS | 890k comparable · 678k input · 212k output · 64.5M cache reads, not counted · 65.4M billed · $22.57 book cost · host-session responses in the run window · 21.9% budget |

Project Agent: SwarmAI · code-change · 11 checks · 7 rules · 2 watches

Knowledge: requirement recalled · 5 · design recalled · 7 · cited 2 (+4 found on demand) · searched the DDD 3×

## Decisions

- D1 · Which uv, from where, checked how? → uv 0.13.10 (the version backend/uv.lock pins as the dev tool), the static musl release archives for aarch64 and x86\_64 from GitHub, their sha256 pinned in the script (verified against the release's .sha256 files on 2026-12-01), installed only when /usr/local/bin/uv is missing or older. Why: A static binary runs on Amazon Linux 2023 and inside the AL2023 images alike; a pinned checksum is how task-tools pins mise; never downgrading leaves a newer uv someone installed in place (DESIGN\_SPEC, agent)
- D2 · Where do the two new steps run in the script's order? → After the firewall step in setup mode, after sudoers in image mode, alone in tools mode. Why: The firewall is the security boundary and must not lose its share of the 240 s step deadline to a download; the tool steps are warn-only and retried by the next update (DESIGN\_SPEC, agent)
- D3 · Grammars: who runs the bundle for tests? → backend/tests/conftest.py at session start (controller only, under a file lock, the script's own no-op check, \~0.1 s when up to date), and scripts/run\_bvt.sh's own copy of that step is removed. Why: One caller for the test path; the script stays the only fetcher (decision af4ced7e) and runs as its own process (DESIGN\_SPEC, agent)
- D4 · The two undiagnosed failures → test\_the\_join\_line\_carries\_the\_reports\_breaks: no grammars, so code intel's regex path computes no breaks (passes once grammars are on disk); test\_host\_hook\_binding's full run: the landing's repo\_ident refuses a repo whose git has no identity (passes once git can name one). Both are environment, fixed by R4 and R3; the products are right. Why: Measured: both pass on this Hive with grammars on disk / an identity in a config file git reads by default, and fail without (DESIGN\_SPEC, agent)
- D5 · R4.2 says no process starts when the stamp names the installed version → The session always runs the bundle script, which is itself the no-op (0.1 s measured when complete). Why: A stamp-only check in the session would skip a rebuild when code intel gains a language; the script checks the stamp and the language list (BUILD report · swarmai, agent)
- D6 · test\_tree\_sitter\_grammars' empty-home test skipped wherever generated grammars exist, which after this change is every checkout → Its child process sets grammars.grammar\_dir to None instead, and the skip is removed. Why: Keeps the 'never downloads on an empty cache' check running everywhere (BUILD report · swarmai, agent)

## Findings

Considered and not taken:

- A2 · Let the replay user reach the tool folders inside the Hive user's home (an ACL on \~/.local/bin or on the clone's .venv). Not taken: The home is 0700 with no way in for the replay user by design (replay-host.sh: an older traverse ACL exposed everything world-readable below it); opening any path under it reopens that boundary, and a clone's venv moves per task.
- A3 · Install uv as the Hive user into the shared replay location (/var/lib/swarmai/replay/bin) and add that folder to the replay PATH. Not taken: The Hive user writes that folder, so root installing there could be redirected by a link; the Hive user doing it needs another setup hook; /usr/local/bin is root-owned, already where the Hive's node/npm links live (ensure-node.sh), and on every PATH.
- A4 · Have the Hive setup bundle tree-sitter grammars into the library's default cache so task clones find them. Not taken: Measured on this Hive: the install tree runs tree-sitter-language-pack 1.25.2 (pip install -e . takes the newest) while a task clone's uv.lock pins 1.8.1, and grammar folders are per library version and layout; only a process running the test venv knows the version it needs.
- A5 · Write the identity into the Hive user's global \~/.gitconfig. Not taken: Tests and tools that run git with another HOME lose it, and the pipeline's own git() drops GIT\_CONFIG\_\* variables; git's system config is read in both cases and ranks below any global or repository identity, so it never overrides a person.

Requirements analysis:

- missing\_edge (R4.1): The task asks the Hive's setup to install the grammars the code-intel tests load. Measured: a task clone's venv has tree-sitter-language-pack 1.8.1 (uv.lock) while the Hive's install tree has 1.25.2 (pip install -e . resolves the newest), and grammars are per library version, so no Hive-level setup can know the version a later clone or worktree needs. The test session is the only point that runs with that venv; run\_bvt.sh already bundles there. → rewritten
- missing\_edge (R3.1): A global identity in the Hive user's \~/.gitconfig is lost by every test or tool that runs git with another HOME, and the pipeline's own git() drops GIT\_CONFIG\_\* variables; git's system config is read in both cases and ranks below every global or repository identity, so it is the fallback that never overrides a person. → rewritten
- vague (R2.1): 'Fix the sandbox PATH rule so a tool the Hive installed is found without opening HOME': the replay user cannot enter the 0700 home at all, so a tool inside it can never run as that user; the rule keeps the home out, guarantees the system tool folders the Hive's root setup writes, and says why a home-only tool was not used. → rewritten
- missing\_edge (R6.2): test\_pipeline\_v1\_base\_moved fails without an identity too, but through the sync's rebase (it needs a committer identity, and run\_worktree.git drops GIT\_CONFIG\_\* so only git's own config files count); it then reports the stopped rebase as a merge conflict. The identity of R3 fixes the test; the misleading conflict label for a rebase that stopped for another reason is a separate product defect, left for its own change. → confirmed

## Review coverage (from each expert's transcript)

- security · review r1: read 100% of its prompt · 6/25 tool calls
- correctness · review r1: read 100% of its prompt · 5/26 tool calls
- correctness · review r2: read 100% of its prompt · 9/25 tool calls
- security · review r1: read 100% of its prompt · 2/25 tool calls
- correctness · review r1: read 100% of its prompt · 7/25 tool calls
- security · review r2: read 100% of its prompt · 3/25 tool calls
- correctness · review r2: read 100% of its prompt · 4/25 tool calls

Full machine-readable audit is stored with this run.

## Tests (reported by the agent, not rerun by the pipeline; review experts read these reports)

- build · swarmai @ 74aaf3630f43: 7 pass, 0 fail, 0 not run
- test · swarmai @ e52266bfab10: 12 pass, 0 fail, 0 not run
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

## Feature checks

**swarmai**:
- ✓ first-run-setup-q8rx · setup wizard, then Configure later [compact] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_123c40ea/artifacts/feature-checks/swarmai/0/0-0-test-finished-1.png
- ✓ first-run-setup-q8rx · setup wizard, then Configure later [regular] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_123c40ea/artifacts/feature-checks/swarmai/1/0-0-test-finished-1.png
- ✓ pipeline-view-vmna · opens from the left nav and closes [compact] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_123c40ea/artifacts/feature-checks/swarmai/2/0-0-test-finished-1.png
- ✓ pipeline-view-vmna · opens from the left nav and closes [regular] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_123c40ea/artifacts/feature-checks/swarmai/3/0-0-test-finished-1.png
- ✓ settings-view-ze9a · opens with its sections, Escape closes [compact] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_123c40ea/artifacts/feature-checks/swarmai/4/0-0-test-finished-1.png
- ✓ settings-view-ze9a · opens with its sections, Escape closes [regular] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_123c40ea/artifacts/feature-checks/swarmai/5/0-0-test-finished-1.png
- ✓ chat-tab-draft-nfu9 · a new tab starts empty and the first keeps its draft [compact] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_123c40ea/artifacts/feature-checks/swarmai/6/0-0-test-finished-1.png
- ✓ chat-tab-draft-nfu9 · a new tab starts empty and the first keeps its draft [regular] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_123c40ea/artifacts/feature-checks/swarmai/7/0-0-test-finished-1.png
- ✓ no-account-banner-6atk · the banner opens Settings [compact] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_123c40ea/artifacts/feature-checks/swarmai/8/0-0-test-finished-1.png
- ✓ no-account-banner-6atk · the banner opens Settings [regular] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_123c40ea/artifacts/feature-checks/swarmai/9/0-0-test-finished-1.png
- ✓ api-health-q56c · The backend answers health checks [command] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_123c40ea/artifacts/feature-checks/swarmai/10/0-0-app-walk-api-health-q56c.log
- ✓ chat-send-stream-h4kw · send, stream, survive a reload [compact] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_123c40ea/artifacts/feature-checks/swarmai/11/0-0-test-finished-1.png
- ✓ chat-send-stream-h4kw · send, stream, survive a reload [regular] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_123c40ea/artifacts/feature-checks/swarmai/12/0-0-test-finished-1.png
- ✓ chat-tool-card-m2rp · a Bash step, then the answer that quotes it [compact] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_123c40ea/artifacts/feature-checks/swarmai/13/0-0-test-finished-1.png
- ✓ chat-tool-card-m2rp · a Bash step, then the answer that quotes it [regular] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_123c40ea/artifacts/feature-checks/swarmai/14/0-0-test-finished-1.png
- ✓ chat-tabs-apart-x7tn · two tabs stream at once, each keeps its own reply [compact] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_123c40ea/artifacts/feature-checks/swarmai/15/0-0-test-finished-1.png
- ✓ chat-tabs-apart-x7tn · two tabs stream at once, each keeps its own reply [regular] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_123c40ea/artifacts/feature-checks/swarmai/16/0-0-test-finished-1.png
- ✓ chat-stop-p9ds · Stop ends the reply, adds nothing after, and the chat goes on [compact] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_123c40ea/artifacts/feature-checks/swarmai/17/0-0-test-finished-1.png
- ✓ chat-stop-p9ds · Stop ends the reply, adds nothing after, and the chat goes on [regular] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_123c40ea/artifacts/feature-checks/swarmai/18/0-0-test-finished-1.png
- ✓ chat-model-error-b3qz · one error, no spinner, the next message works [compact] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_123c40ea/artifacts/feature-checks/swarmai/19/0-0-test-finished-1.png
- ✓ chat-model-error-b3qz · one error, no spinner, the next message works [regular] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_123c40ea/artifacts/feature-checks/swarmai/20/0-0-test-finished-1.png
- ✓ chat-thinking-t5wq · a thought, its answer, and the turn after [compact] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_123c40ea/artifacts/feature-checks/swarmai/21/0-0-test-finished-1.png
- ✓ chat-thinking-t5wq · a thought, its answer, and the turn after [regular] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_123c40ea/artifacts/feature-checks/swarmai/22/0-0-test-finished-1.png
- changed paths under no target: hive/agentcore/Dockerfile, hive/release.sh, hive/replay-host.sh, scripts/run\_bvt.sh
- changed paths the targets ignore: backend/tests/\_grammar\_setup.py, backend/tests/conftest.py, backend/tests/test\_deploy\_hardening.py, backend/tests/test\_feature\_map\_replay\_user.py, backend/tests/test\_hive\_package\_publish.py, backend/tests/test\_hive\_replay\_host.py, backend/tests/test\_installer\_bundles\_backend.py, backend/tests/test\_release\_targets.py, backend/tests/test\_test\_session\_grammars.py, backend/tests/test\_tree\_sitter\_grammars.py


TEST · swarmai:
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_123c40ea4f01 backend-import-smoke --run run\_123c40ea → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_123c40ea4f01 backend-problem-values --run run\_123c40ea → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_123c40ea4f01 backend-security-scan --run run\_123c40ea → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_123c40ea4f01 skills-lint --run run\_123c40ea → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_123c40ea4f01 experts-lint --run run\_123c40ea → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_123c40ea4f01 version-check --run run\_123c40ea → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_123c40ea4f01 backend-bvt --run run\_123c40ea → pass
- perl -e 'alarm 115; exec @ARGV' .venv/bin/python -m pytest tests/test\_hive\_replay\_host.py tests/test\_feature\_map\_replay\_user.py tests/test\_test\_session\_grammars.py tests/test\_pipeline\_review\_callers.p → pass
- GIT\_CONFIG\_SYSTEM=&lt;file written by replay-host.sh tools&gt; perl -e 'alarm 115; exec @ARGV' .venv/bin/python -m pytest tests/test\_host\_hook\_binding.py -q --maxfail=1000 --timeout=100 -p no:cacheprovider → pass
- HOME=&lt;a home whose .gitconfig names an identity&gt; perl -e 'alarm 115; exec @ARGV' .venv/bin/python -m pytest tests/test\_pipeline\_v1\_base\_moved.py -k three\_times / -k 'not three\_times' -q --maxfail=1000 → pass (the sync rebase reads git's own config files (run\_worktree.git drops GIT\_CONFIG\_\* variables, so GIT\_CONFIG\_SYSTEM cannot stand in for /etc/gitconfig here); split in two to stay under the wall-clock ca)
- 2 more in run_audit.json
