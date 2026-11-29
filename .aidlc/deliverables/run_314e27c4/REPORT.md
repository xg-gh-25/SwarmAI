# Fix one verified security defect in SwarmAI's backend: the agent can write the … · Audit through DELIVER

Delivered: Fix one verified security defect in SwarmAI's backend: the agent can write the context files that are injected whole into every future system prompt, bypassing CDF. Protected files: .context/MEMORY.md. Landing checks passed.

## Run Audit

| Dimension | Result | This run |
|---|---|---|
| Run Isolation | PASS | isolated · 1/1 repos · 0 contamination |
| Speed | BLOCK | 1h 35m wall · 1h 35m active · 44.7% budget |
| Quality | WARN | 1/1 verification · 2 not run · 12/15 findings closed (27 reported; within 10 lines of one file they count once) (4 test-closed, confirmed by review) · 1 fail-to-pass · 2 HIGH findings open |
| Autonomy | PASS | 0 answers · 0 rescues · 0 required approvals (approvals are oversight, not interventions) |
| Token Cost | BLOCK | 1.5M comparable · 1.1M input · 313k output · 75.4M cache reads, not counted · 76.8M billed · $30.46 book cost · host-session responses in the run window · 76.0% budget |

Project Agent: SwarmAI · code-change · 11 checks · 6 rules · 2 watches

Knowledge: requirement recalled · 7 · design recalled · 7 · cited 3 (+5 found on demand) · searched the DDD 2×

## Decisions

- D1 · Which files are protected? → Every CONTEXT\_FILES name under any .context/ directory, plus backend/context/&lt;name&gt; for each system file (user\_customized False: SWARMAI, IDENTITY, SOUL, AGENT). Matched case-insensitively on the realpath and on the path as written joined to the hook cwd. Why: Gate-0 round 2: a hand list missed SELF.md, TIMELINE.md and two system templates; deriving keeps a new context file protected without touching the gate. Case-insensitive because macOS volumes are (DESIGN\_SPEC, agent)
- D2 · What does a Bash write stage? → Exact write/delete targets (redirect, tee, cp/mv, sed -i, rm, mv source) are denied and recorded as kind bash (shown, discard only, never replayed). Interpreter heredoc and inline -c/-e script candidates are denied without a record. Why: The result of a shell command is unknown without running it and the backend never runs an agent's command; a script candidate may be a read, so recording it would put noise into Needs You (DESIGN\_SPEC, agent)
- D3 · How does an infrastructure error behave? → A total, string-only screen runs first: the tool input mentions a protected basename (or the staging module). Only then does parsing/staging run; an exception there denies. A call whose input names no protected file is approved before any fallible code runs. Why: Fail closed only where an injected write could pass; never block unrelated work (requirement R7) (DESIGN\_SPEC, agent)
- D4 · How is the adopt bound to the person? → ask\_question\_gate calls context\_staging.record\_card\_answer only for answered\_by == person; the record applies only when a question's text equals card\_question(record) for the id in its marker, and the label is Adopt or Discard. Why: The agent cannot answer its own card, and cannot alter what the person was shown (the text is regenerated from the stored record). Hive host answers and unattended auto answers record nothing (DESIGN\_SPEC, agent)
- D5 · What happens to memory\_edit\_guard and the persist-skill tracker? → Removed with their registration and tests; the GATE\_CLASS entry of governance\_file\_gate becomes SAFETY. Why: An Edit/Write to the injected MEMORY/EVOLUTION never applies now, so the PostToolUse warning can never fire for them; for any other file named \*MEMORY.md its 'now in the system prompt' text is false. The tracker's only reader was the guard (DESIGN\_SPEC, agent)
- D6 · The runtime\_hooks allowlist entries of the CDF write inventory → Removed three entries. Why: runtime\_hooks no longer names a governed file once memory\_edit\_guard is gone, so its writers are no longer marker hits (test\_cdf\_materializer\_static reported them stale) (BUILD report · swarmai, agent)
- D7 · Repo docs that described the gate as advisory → Updated AGENTS.md (Security Architecture point 4) and docs/SwarmAI-Architecture-Design.md; backend/context/\*.md and historical design docs left for follow-up. Why: The task forbids editing backend/context/\*.md; design docs record past decisions (BUILD report · swarmai, agent)

## Findings

Considered and not taken:

- A2 · OS-level deny rules (protected\_paths Edit(...) rules merged into the CLI sandbox denyWrite) for the context files. Not taken: Deny only: nothing is staged, so the person can never adopt a wanted change; the sandbox is off in many owner sessions, so Bash would stay open; and it cannot route the agent to CDF with a message.
- A3 · Keep the advisory gate and scan the injected files at prompt-build time (quarantine suspicious lines). Not taken: An injected rule worded innocently passes any scan, and nothing records which change came from the agent; content already written stays trusted.
- A4 · Adopt by an agent-run CLI after the person says yes in chat (the template\_drift pattern). Not taken: The threat is an agent following injected instructions; an agent-run adopt is exactly what the injection would ask for. The adopt must be decided where only the person can act: their AskUserQuestion pick, recorded in the daemon.

Requirements analysis:

- missing\_edge (R2.1, R2.2): A heredoc or inline script candidate may be a path the script only reads; recording it would put a harmless read in Needs You. Such matches are denied (fail closed for protected files) but not recorded. → rewritten
- missing\_edge (R4.4): .context/SOUL.md and AGENT.md are read-only projections overwritten from backend/context at each session start, and are not governed corpus files, so apply\_user\_edit refuses them; adopting them has no lasting effect. → rewritten
- missing\_edge (R4.8): The daemon has no person-vs-agent authentication: an agent could reach the adopt endpoint or CLI itself. The gate refuses Bash commands that name them; a call assembled at runtime remains a residual risk reported in DELIVER. → rewritten
- missing\_edge (R5.1): The staged content is untrusted; inlining it into a Needs You dispatch message (sent in the person's voice) would launder the injection. The item names the file, count and the show command only. → rewritten
- undefined\_term (R2.1): A bash record cannot be adopted: its result is unknown without executing it, and the backend never replays an agent command. It is shown for discard; the deny message tells the agent to use Edit/Write (staged) or s\_persist. → rewritten
- missing\_edge (R1.6): Gate-0 round 2 found that SELF.md and TIMELINE.md (injected) and the backend/context SWARMAI/IDENTITY templates were missing from the hand-written list. Decision (cap reached, decided by evidence): derive the set from CONTEXT\_FILES. Consequence reported in DELIVER: an agent edit of backend/context/SWARMAI.md or IDENTITY.md in a repo checkout is staged too. → rewritten

## Review coverage (from each expert's transcript)

- gate0-skeptic · evaluate r1: read 100% of its prompt · 4/25 tool calls
- gate0-skeptic · evaluate r1: read 100% of its prompt · 5/25 tool calls
- security · review r1: read 100% of its prompt · 7/26 tool calls
- correctness · review r1: read 100% of its prompt · 12/27 tool calls
- correctness · review r2: read 100% of its prompt · 7/25 tool calls
- security · review r2: read 100% of its prompt · 10/25 tool calls
- correctness · review r2: read 100% of its prompt · 8/25 tool calls
- correctness · review r1: read 100% of its prompt · 7/25 tool calls
- security · review r1: read 100% of its prompt · 8/25 tool calls
- correctness · review r2: read 100% of its prompt · 4/25 tool calls
- security · review r2: read 100% of its prompt · 3/26 tool calls
- correctness · review r1: read 100% of its prompt · 7/25 tool calls
- security · review r1: read 100% of its prompt · 4/25 tool calls
- correctness · review r2: read 100% of its prompt · 6/25 tool calls
- security · review r2: read 100% of its prompt · 8/25 tool calls

Full machine-readable audit is stored with this run.

## Tests (reported by the agent, not rerun by the pipeline; review experts read these reports)

- build · swarmai @ 497395e66848: 5 pass, 0 fail, 0 not run
- test · swarmai @ 1b7aadb06332: 7 pass, 0 fail, 2 not run
- the Brain's checks (code-change), as the TEST reports name them:
  - backend-import-smoke: pass
  - backend-problem-values: pass
  - backend-security-scan: pass
  - skills-lint: not run
  - experts-lint: not run
  - desktop-typecheck: pass
  - desktop-contract-lint: not run
  - desktop-build: not run
  - version-check: not run
  - backend-bvt: not_run
  - frontend-run-frontend-tests: not run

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
- changed paths under no target: AGENTS.md, docs/SwarmAI-Architecture-Design.md
- changed paths the targets ignore: backend/tests/cdf\_materializer\_allowlist.txt, backend/tests/test\_bash\_write\_tracking.py, backend/tests/test\_context\_staging.py, backend/tests/test\_native\_not\_blocked.py, backend/tests/test\_runtime\_hooks.py, backend/tests/test\_security\_hooks.py, desktop/src/pages/chat/components/\_\_tests\_\_/ActCards.test.tsx


TEST · swarmai:
- perl -e 'alarm 150; exec @ARGV' .venv/bin/python -m pytest tests/test\_context\_staging.py -k 'edit\_write\_multiedit or bash\_write\_to\_protected or interpreter\_scripts' --maxfail=1000 -q --timeout=60 → pass (fail-to-pass: red on the base (the gate approved every protected write), green on this tree)
- perl -e 'alarm 290; exec @ARGV' .venv/bin/python -m pytest tests/test\_context\_staging.py tests/test\_security\_hooks.py tests/test\_bash\_write\_tracking.py tests/test\_runtime\_hooks.py tests/test\_native\_no → pass (661 tests: the new tests and the existing tests of the changed functions and their direct callers)
- npx vitest run src/pages/chat/components/\_\_tests\_\_/ActCards.test.tsx src/pages/chat/components/\_\_tests\_\_/ContentBlockRenderer.askUserQuestion.test.tsx → pass (19 tests: the card frame and AskUserQuestion rendering incl. the multi-line question)
- npx tsc --noEmit → pass
- python scripts/smoke\_import.py → pass
- python scripts/security\_scan.py → pass
- python scripts/lint\_problem\_values.py → pass
- bash scripts/run\_bvt.sh → not\_run (passed (1496 tests) on the BUILD-time tree; this final tree changed only core/context\_staging.py, its tests and one desktop class since; it runs again through task\_checks on the landed branch)
- "$SWARM\_BACKEND\_BIN" py -m scripts.feature\_map replay --affected --run run\_314e27c4 → not\_run (every reached walk was not\_run for an environment reason (the replay sandbox: 'uv is not on PATH'))

## Not run (the agent's reason, not checked)

- swarmai · bash scripts/run\_bvt.sh: passed (1496 tests) on the BUILD-time tree; this final tree changed only core/context\_staging.py, its tests and one desktop class since; it runs again through task\_checks on the landed branch
- swarmai · "$SWARM\_BACKEND\_BIN" py -m scripts.feature\_map replay --affected --run run\_314e27c4: every reached walk was not\_run for an environment reason (the replay sandbox: 'uv is not on PATH')

## Files delivered without being added to git

These files were untracked in the run's worktree (not ignored, never added to git), so they are in this delivery. Check that they belong before pushing: build or test output here usually means the repo's ignore rules do not cover it.

- swarmai: backend/core/context\_staging.py
- swarmai: backend/routers/context\_staging.py
- swarmai: backend/tests/test\_context\_staging.py
