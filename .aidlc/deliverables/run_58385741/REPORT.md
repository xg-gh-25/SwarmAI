# Nine independent changes make existing gates and CDF read only system records (… · Audit through DELIVER

Delivered: Nine independent changes make existing gates and CDF read only system records (Bash exit status from tool\_result metadata, the provenance store, git objects, the approval store) and delete two Bash co. Landing checks passed.

## Run Audit

| Dimension | Result | This run |
|---|---|---|
| Run Isolation | PASS | isolated · 1/1 repos · 0 contamination |
| Speed | WARN | 2h 41m wall · 2h 41m active · 146.5% budget |
| Quality | WARN | 1/1 verification · 5 not run · 4/12 findings closed (13 reported; within 10 lines of one file they count once) (2 test-closed, confirmed by review) · 1 HIGH finding open · +1 more |
| Autonomy | PASS | 0 answers · 0 rescues · 0 required approvals (approvals are oversight, not interventions) |
| Token Cost | WARN | 2.2M comparable · 1.7M input · 485k output · 149.4M cache reads, not counted · 151.6M billed · $53.38 book cost · host-session responses in the run window · 131.0% budget |

Project Agent: SwarmAI · code-change · 11 checks · 6 rules · 2 watches

Knowledge: requirement none · 0 · design recalled · 7 · cited 0 (+2 found on demand) · searched the DDD 3×

## Decisions

- D1 · Which declared checks count for a measurement when a tool result does not carry its session's project? → The validations of every Brain's project-agent.yaml on this machine (all modes), cached by file mtime. Why: Session-to-project detection is fail-closed and not available on the tool-result path; a declared check of any Brain is still a command the person declared, never an echo or a third-party result (DESIGN\_SPEC, agent)
- D2 · What is the exit status of a Bash call? → The SDK's is\_error flag of its tool\_result (success or failure), never a number printed in the output. Why: The daemon records no numeric exit code; is\_error is set by the CLI from the process exit (DESIGN\_SPEC, agent)
- D3 · How are eval reports ordered once triggered\_at is not trusted? → They are not: on the current code tree any red report blocks and one green full run is required; reports on other trees are ignored. Why: No report field can be verified, and a red cannot then be hidden behind a report claiming a later time (DESIGN\_SPEC, agent)
- D4 · What is 'the paths this run changed'? → What git was told: HEAD, tracked changes (add -u) and paths in the worktree's own index; file-tool writes in a run worktree are added with add -N by a PostToolUse hook; other untracked files are left out and named in the REPORT. Why: Recorded decision d1a4c471 of the project; git is a system record, a write log was rejected there (DESIGN\_SPEC, agent)
- D5 · Where does the external marker live and how is it matched? → unit\_basis (basis external), keyed by the unit's cand id; a one-time migration copies in-file taint:external markers of cand units into it; units without a cand id are not fenced. Why: unit\_basis already is the provenance store the writer fills; nearly all in-file markers carry a cand id (DESIGN\_SPEC, agent)
- D6 · Which entries of unknown origin lose trust? → Baseline units without a cand id get trust inferred and origin unknown unless a person's governed edit introduced them (origin person); corpus roots already registered as user without that origin are downgraded once in a CDF schema step that takes the store's backup first. Why: A marker in an agent-writable file cannot establish a person source; overrides keep treating unknown as strongest (never retire on a guess) (DESIGN\_SPEC, agent)
- D7 · How does an approval decision stay final? → Decided records stay in the durable store (bounded), update\_pending\_request never changes a decided status, get\_pending\_request returns only pending ones, and the gate approves only on a stored approve and denies on deny or expired. Why: The restart path then reads the decision itself, not 'resolved' (DESIGN\_SPEC, agent)
- D8 · How is the secret scan kept from refusing test fixtures? → Only added lines of the diff to land are scanned, with the credential\_patterns set (private key, AWS key id, provider tokens, credential URL); a line with 'pragma: allowlist secret' is skipped. Why: Lines already at the base are not this run's; the pragma is the detect-secrets convention any repo can use (DESIGN\_SPEC, agent)
- D9 · Commits in small steps on the run's branch? → Not possible: the worktree gate refuses commits in a run worktree (the landing makes the one commit). The work was staged and a cumulative patch saved to Outputs/so\_583857412d9e/patches after each part. Why: the gate's rule; the patch keeps a stopped session from losing finished parts (BUILD report · swarmai, agent)
- D10 · Where to tell agents that new files need git? → INSTRUCTIONS.md 'Tests and landing' (the BUILD card is at its 5000-character limit); the Write tool's new files are added automatically by the run\_intent hook. Why: the stage-card size lint (BUILD report · swarmai, agent)
- D11 · Which person edits are a 'person source'? → Only a governed edit whose actor names a person (user:&lt;who&gt;:..., e.g. adopting a staged change); the bare default actor 'user' (formatters, workspace moves, the HTTP door) is unknown origin. Why: who is calling at the HTTP door depends on caller credentials, another run (BUILD report · swarmai, agent)

## Findings

Considered and not taken:

- A2 · A new daemon-side ledger of every tool call (tool, command, exit code, written paths) that all nine parts read. Not taken: A second store of what the transcript and git already record; it needs its own writer on every tool call (a hot path) and its own migration, and still could not give a numeric exit code the CLI does not report.
- A3 · Keep the parsers and harden them (cp DIR, rsync, dd, $VAR, scripts). Not taken: Command text cannot be parsed to completeness; the task decides deletion, and git plus review diffs cover the protected repo files.

Requirements analysis:

- missing\_edge (R1.3): The daemon records a Bash call's success or failure (is\_error), not the numeric exit code; the measurement is that exit status. → rewritten
- undefined\_term (R1.3, R7.3): 'the project declares': a tool result does not reliably carry its session's project; the declared checks are the validations of every Brain's project-agent.yaml on this machine. → rewritten
- missing\_edge (R4.3): No field of a report can order it verifiably, so on the current tree any red report blocks and a green full run is required; a flaky red on an unchanged tree blocks until the code changes or the report is removed. → rewritten
- missing\_edge (R6.1): A new file the agent wrote but never git-added is left out of the landing; the BUILD card and the REPORT say to git add new files. → rewritten
- missing\_edge (R2.1): Corpus roots already registered with trust user for entries of unknown origin are downgraded once, so old installs do not keep raised evidence. → rewritten

## Review coverage (from each expert's transcript)

- security · review r1: read 17% of its prompt · 23/29 tool calls
- correctness · review r1: read 34% of its prompt · 21/30 tool calls
- security · review r2: read 100% of its prompt · 9/25 tool calls
- correctness · review r2: read 100% of its prompt · 13/25 tool calls
- security · review r1: read 100% of its prompt · 4/25 tool calls
- correctness · review r1: read 100% of its prompt · 6/25 tool calls

Full machine-readable audit is stored with this run.

## Tests (reported by the agent, not rerun by the pipeline; review experts read these reports)

- build · swarmai @ 46d664f4a296: 13 pass, 0 fail, 1 not run
- test · swarmai @ c5c1ed15943f: 9 pass, 0 fail, 5 not run
- the Brain's checks (code-change), as the TEST reports name them:
  - backend-import-smoke: pass
  - backend-problem-values: pass
  - backend-security-scan: pass
  - skills-lint: pass
  - experts-lint: pass
  - desktop-typecheck: not_run
  - desktop-contract-lint: not_run
  - desktop-build: not_run
  - version-check: pass
  - backend-bvt: pass
  - frontend-run-frontend-tests: not_run

## Feature checks

**swarmai**:
- – first-run-setup-q8rx · \* [\*] not\_run: needs uv
- – pipeline-view-vmna · \* [\*] not\_run: needs uv
- – todo-view-55s5 · \* [\*] not\_run: needs uv
- – jobs-view-k98s · \* [\*] not\_run: needs uv
- – settings-view-ze9a · \* [\*] not\_run: needs uv
- – brain-hub-bvcc · \* [\*] not\_run: needs uv
- – capabilities-view-6qa4 · \* [\*] not\_run: needs uv
- – chat-tab-draft-nfu9 · \* [\*] not\_run: needs uv
- – no-account-banner-6atk · \* [\*] not\_run: needs uv
- – api-health-q56c · The backend answers health checks [command] not\_run: needs uv
- – chat-send-stream-h4kw · \* [\*] not\_run: needs uv
- – chat-tool-card-m2rp · \* [\*] not\_run: needs uv
- – chat-tabs-apart-x7tn · \* [\*] not\_run: needs uv
- – chat-stop-p9ds · \* [\*] not\_run: needs uv
- – chat-model-error-b3qz · \* [\*] not\_run: needs uv
- – chat-thinking-t5wq · \* [\*] not\_run: needs uv
- changed paths under no target: .github/workflows/eval-gate.yml, AGENTS.md
- changed paths the targets ignore: backend/tests/cdf\_materializer\_allowlist.txt, backend/tests/pipeline\_v1\_rig.py, backend/tests/test\_approval\_prompt\_false\_positives\_r2.py, backend/tests/test\_audit\_marker\_write\_gate.py, backend/tests/test\_bash\_misuse\_report.py, backend/tests/test\_bash\_write\_tracking.py, backend/tests/test\_bots\_store.py, backend/tests/test\_cdf\_agent\_decides\_review\_fixes.py, backend/tests/test\_cdf\_c1\_split.py, backend/tests/test\_cdf\_s7\_review.py


TEST · swarmai:
- python -m pytest tests/test\_trust\_measured\_checks.py tests/test\_trust\_repeat\_provenance.py tests/test\_trust\_external\_fence.py tests/test\_eval\_gate\_tree\_binding.py tests/test\_permission\_restart\_decisio → pass
- python -m pytest tests/test\_silent\_except\_baseline.py tests/test\_landing\_changed\_paths.py → pass
- python scripts/smoke\_import.py → pass
- python scripts/lint\_problem\_values.py → pass
- python scripts/security\_scan.py → pass
- python scripts/lint\_skills.py → pass
- python scripts/lint\_experts.py → pass
- bash scripts/sync-version.sh check → pass
- bash scripts/run\_bvt.sh → pass
- npx tsc --noEmit → not\_run (no desktop file changed; the task's checks run it on the landed branch)
- 4 more in run_audit.json

## Not run (the agent's reason, not checked)

- swarmai · npx tsc --noEmit: no desktop file changed; the task's checks run it on the landed branch
- swarmai · npm run lint:contract: no desktop file changed; the task's checks run it on the landed branch
- swarmai · npm run build: no desktop file changed; the task's checks run it on the landed branch
- swarmai · npx vitest run --reporter=verbose: no desktop file changed; the task's checks run it on the landed branch
- swarmai · "$SWARM\_BACKEND\_BIN" py -m scripts.feature\_map replay --affected --run run\_58385741: all 16 reached walks not run for an environment reason: the replay sandbox has no uv on its PATH (needs uv)
