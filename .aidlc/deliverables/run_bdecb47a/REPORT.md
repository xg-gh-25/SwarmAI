# Add the Bots v1 core (definition, protected policy/goal/visibility store with c… · Audit through DELIVER

Delivered: Add the Bots v1 core (definition, protected policy/goal/visibility store with caller-checked routes, ledger, runner with deterministic pre-check, tool-less reader, sealed read-only research through a. Landing checks passed.

## Run Audit

| Dimension | Result | This run |
|---|---|---|
| Run Isolation | PASS | isolated · 1/1 repos · 0 contamination |
| Speed | WARN | 1h 40m wall · 1h 40m active · 193.1% budget |
| Quality | WARN | 1/1 verification · 10/11 findings closed (12 reported; within 10 lines of one file they count once) (5 test-closed, confirmed by review) · a requirement not covered by the design · +2 more |
| Autonomy | PASS | 0 answers · 0 rescues · 0 required approvals (approvals are oversight, not interventions) |
| Token Cost | WARN | 1.4M comparable · 1.1M input · 342k output · 108.8M cache reads, not counted · 110.3M billed · $37.17 book cost · host-session responses in the run window · 136.3% budget |

Project Agent: SwarmAI · code-change · 11 checks · 6 rules · 2 watches

Knowledge: requirement none · 0 · design recalled · 7 · cited 2 (+4 found on demand) · searched the DDD 2×

## Decisions

- D1 · Where is the protected Bot store? → &lt;app data&gt;/state/pipeline\_agent\_audit/bots/: &lt;id&gt;/policy.json, goal.jsonl, accepted.json, state.json, proposals/, ledger.jsonl, and brain\_visibility.json at its root. Why: the same directory the audit write gate already protects (project\_agent\_rules records sit beside it); the ledger there gets the same protection from agent writes (DESIGN\_SPEC, agent)
- D2 · What context does a sealed research session get? → only the product-owned context files (SWARMAI, IDENTITY, SOUL, SELF, AGENT); USER, MEMORY, EVOLUTION, TOOLS, STEERING, TIMELINE, DailyActivity, the sibling digest, north star, recall and the DDD block are left out. Why: every user- or agent-owned file can carry personal facts; the executor then knows exactly what the context held (invariant 4) (DESIGN\_SPEC, agent)
- D3 · How is research's read scope enforced? → a PreToolUse hook with matcher None that passes only the listed tools, and Read/Grep/Glob only when the resolved path (symlinks followed) is inside one read root, inside the workspace and outside every credential path; Glob/Grep patterns may not be absolute, \~ or contain ..; plus Read() deny rules for credential\_rules in the CLI settings. Why: in bypassPermissions only PreToolUse hooks and deny rules are enforced (TECH.md 87552d4b); can\_use\_tool never runs (DESIGN\_SPEC, agent)
- D4 · What are the read roots? → the directories of the chosen Brains (Projects/&lt;P&gt;, Knowledge/Library for General) and the Bot's own Bots/&lt;id&gt;. Why: reading all of the workspace would let an external-recipient run read an owner-only Brain or Knowledge/Notes, breaking invariant 3 (DESIGN\_SPEC, agent)
- D5 · How is a goal verified? → whole\_sentences(said, text) against the cited person text: the latest user message of a named owner session, or the text the person typed on the Bot page (the caller check proves the desktop UI); the record keeps quote\_key(said), the source and the time. Why: reuses project\_agent\_rules' verification; a page-typed goal has no session message (DESIGN\_SPEC, agent)
- D6 · Where does runtime live? → bot.yaml runtime.home only; the policy has no runtime key. Why: one home for one decision; design §6.1 also lists runtime in the policy sketch, §3 and the task put it in bot.yaml (DESIGN\_SPEC, agent)
- D7 · How are inputs and actions shaped so B3 only adds a definition, SOP, inputs hookup and delivery? → core.bots.inputs registry of InputAdapter (pending threads since a cursor, personal facts, draft\_reply, close\_item) and core.bots.dm delivery hook; actions are a registry of backend functions; B3 registers the inbox adapter and the Slack delivery. Why: the runner, reader, research, executor, ledger, triggers and Needs You stay input-neutral (DESIGN\_SPEC, agent)
- D8 · How are measures run? → bot.yaml measures are script ids naming Bots/&lt;id&gt;/scripts/&lt;id&gt;.py; a script runs (off the event loop, 60 s cap, credential variables removed) only when its sha256 equals the one the person accepted through the acceptance route; its last stdout line is a JSON number. Why: design §0 keeps hash-bound scripts; an edited script never runs unaccepted (DESIGN\_SPEC, agent)
- D9 · Which SOP text does a wake use? → the accepted SOP text kept in the protected store; SOP.md in the workspace is what the page shows and what the acceptance route writes. Why: a SOP.md edited by a session never reaches the Bot without the person's acceptance (DESIGN\_SPEC, agent)
- D10 · How many research runs per wake? → one per group of threads that share the same allowed Brain set (an external/public group and an internal group at most per chosen set). Why: scope follows the recipient (invariant 3) without one CLI process per thread (DESIGN\_SPEC, agent)
- D11 · How does research cite what it used? → the final ACTIONS block carries actions \[{action, thread, args}\] and notes \[{thread, text, brain, unit}\]; a note's brain/unit is kept only when it is in the wake's context record. Why: the drafter shows each note's source, and a forged source is dropped (DESIGN\_SPEC, agent)
- D12 · Where does the Bots card sit in the Work zone? → after ToDo (Inbox, ToDo, Bots, Pipeline, Pollinate, Workspace). Why: Inbox first and ToDo second is the person's pinned order (InboxNav test); Bots sits with the other doing surfaces (BUILD report · swarmai, agent)
- D13 · The page is read-only in the task, but goal/policy/accept routes accept only the desktop UI → minimal setting controls on the page (goal when none, policy JSON, accept SOP and scripts, accept a proposed SOP) besides pause/resume. Why: without them no Bot can ever start, and B3 would have to add UI (BUILD report · swarmai, agent)
- D14 · Which context files does a sealed session keep? → only the product-owned SWARMAI/IDENTITY/SOUL/SELF/AGENT. Why: every user- or agent-owned file can carry personal facts; the completeness gate requires only SWARMAI/IDENTITY/SOUL/AGENT (BUILD report · swarmai, agent)
- D15 · A 'bots' executor pool → one thread for wake file reads, recall and measure scripts. Why: measure scripts run up to a minute; nothing on the chat path may wait behind them (BUILD report · swarmai, agent)

## Findings

Considered and not taken:

- A2 · Research as a tool-less structured Bedrock call fed by executor recall only (no CLI session). Not taken: The owner's design and the task make research a run\_unattended session with Read/Grep/Glob so it can follow a Brain's links; a tool-less call cannot look further than what the executor guessed to recall, and attention\_auto would not share the core.
- A3 · Reuse the job executor (headless --bare CLI) for research. Not taken: --bare jobs load no SwarmAI hooks (protected\_paths docstring, PROJECT.md 9b4b84f8), so no read allowlist could be enforced; it also runs from the hourly scheduler, which the task excludes.
- A4 · Keep policy, goal and visibility in Bots/&lt;id&gt;/policy.yaml in the workspace, guarded by a new deny rule. Not taken: A chat session can write the workspace; the design's r2 review moved them to the audit-gated app data dir behind caller-checked routes for this reason.

Requirements analysis:

- missing\_edge (R9.1): Grep and Glob with no path default to the session cwd; a relative pattern with .. or an absolute pattern could name a path of its own; handled: the gate resolves a missing path to the cwd (the Bot's own read root) and refuses absolute, \~ or .. patterns, like restricted\_tool\_gate → rewritten
- missing\_edge (R9.2): a research session's transcript would reach DailyActivity and CDF through the session-end hooks, carrying facts derived from personal messages into knowledge; handled: a sealed session is skipped by LifecycleManager.enqueue\_hooks → rewritten
- missing\_edge (R2.3): a goal typed on the Bot page has no session message to check against; handled: the typed text is the person's own words, proven by the caller check; with a session id the words must be whole sentences of that session's latest user message → rewritten
- missing\_edge (R7.1): measure scripts run in the pre-check; a script whose hash was not accepted must not run; handled: measures run only when the script's sha256 equals the accepted one in the protected store → rewritten
- missing\_edge (R15.2): several escalations may be open at once; handled: the REVIEW item shows the oldest open one and counts the rest → rewritten

## Review coverage (from each expert's transcript)

- security · review r1: read 58% of its prompt · 24/29 tool calls
- correctness · review r1: read 64% of its prompt · 25/29 tool calls
- security · review r2: read 100% of its prompt · 14/25 tool calls
- correctness · review r2: read 100% of its prompt · 12/25 tool calls
- security · review r1: read 100% of its prompt · 5/25 tool calls
- correctness · review r1: read 100% of its prompt · 12/25 tool calls
- correctness · review r2: read 100% of its prompt · 3/25 tool calls

Full machine-readable audit is stored with this run.

## Tests (reported by the agent, not rerun by the pipeline; review experts read these reports)

- build · swarmai @ be906fdf1ec7: 9 pass, 0 fail, 0 not run
- test · swarmai @ b1808facf92d: 13 pass, 0 fail, 0 not run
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

## Feature checks

**swarmai**:
- ✓ first-run-setup-q8rx · setup wizard, then Configure later [compact] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_bdecb47a/artifacts/feature-checks/swarmai/0/0-0-test-finished-1.png
- ✓ first-run-setup-q8rx · setup wizard, then Configure later [regular] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_bdecb47a/artifacts/feature-checks/swarmai/1/0-0-test-finished-1.png
- ✓ pipeline-view-vmna · opens from the left nav and closes [compact] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_bdecb47a/artifacts/feature-checks/swarmai/2/0-0-test-finished-1.png
- ✓ pipeline-view-vmna · opens from the left nav and closes [regular] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_bdecb47a/artifacts/feature-checks/swarmai/3/0-0-test-finished-1.png
- ✓ todo-view-55s5 · opens from the left nav and closes [compact] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_bdecb47a/artifacts/feature-checks/swarmai/4/0-0-test-finished-1.png
- ✓ todo-view-55s5 · opens from the left nav and closes [regular] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_bdecb47a/artifacts/feature-checks/swarmai/5/0-0-test-finished-1.png
- ✓ jobs-view-k98s · opens from the left nav and closes [compact] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_bdecb47a/artifacts/feature-checks/swarmai/6/0-0-test-finished-1.png
- ✓ jobs-view-k98s · opens from the left nav and closes [regular] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_bdecb47a/artifacts/feature-checks/swarmai/7/0-0-test-finished-1.png
- ✓ settings-view-ze9a · opens with its sections, Escape closes [compact] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_bdecb47a/artifacts/feature-checks/swarmai/8/0-0-test-finished-1.png
- ✓ settings-view-ze9a · opens with its sections, Escape closes [regular] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_bdecb47a/artifacts/feature-checks/swarmai/9/0-0-test-finished-1.png
- ✓ brain-hub-bvcc · shows the built-in Brains [compact] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_bdecb47a/artifacts/feature-checks/swarmai/10/0-0-test-finished-1.png
- ✓ brain-hub-bvcc · shows the built-in Brains [regular] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_bdecb47a/artifacts/feature-checks/swarmai/11/0-0-test-finished-1.png
- ✓ capabilities-view-6qa4 · lists the apps, and the other views can be chosen [compact] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_bdecb47a/artifacts/feature-checks/swarmai/12/0-0-test-finished-1.png
- ✓ capabilities-view-6qa4 · lists the apps, and the other views can be chosen [regular] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_bdecb47a/artifacts/feature-checks/swarmai/13/0-0-test-finished-1.png
- ✓ chat-tab-draft-nfu9 · a new tab starts empty and the first keeps its draft [compact] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_bdecb47a/artifacts/feature-checks/swarmai/14/0-0-test-finished-1.png
- ✓ chat-tab-draft-nfu9 · a new tab starts empty and the first keeps its draft [regular] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_bdecb47a/artifacts/feature-checks/swarmai/15/0-0-test-finished-1.png
- ✓ no-account-banner-6atk · the banner opens Settings [compact] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_bdecb47a/artifacts/feature-checks/swarmai/16/0-0-test-finished-1.png
- ✓ no-account-banner-6atk · the banner opens Settings [regular] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_bdecb47a/artifacts/feature-checks/swarmai/17/0-0-test-finished-1.png
- ✓ api-health-q56c · The backend answers health checks [command] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_bdecb47a/artifacts/feature-checks/swarmai/18/0-0-app-walk-api-health-q56c.log
- ✓ chat-send-stream-h4kw · send, stream, survive a reload [compact] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_bdecb47a/artifacts/feature-checks/swarmai/19/0-0-test-finished-1.png
- ✓ chat-send-stream-h4kw · send, stream, survive a reload [regular] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_bdecb47a/artifacts/feature-checks/swarmai/20/0-0-test-finished-1.png
- ✓ chat-tool-card-m2rp · a Bash step, then the answer that quotes it [compact] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_bdecb47a/artifacts/feature-checks/swarmai/21/0-0-test-finished-1.png
- ✓ chat-tool-card-m2rp · a Bash step, then the answer that quotes it [regular] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_bdecb47a/artifacts/feature-checks/swarmai/22/0-0-test-finished-1.png
- ✓ chat-tabs-apart-x7tn · two tabs stream at once, each keeps its own reply [compact] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_bdecb47a/artifacts/feature-checks/swarmai/23/0-0-test-finished-1.png
- ✓ chat-tabs-apart-x7tn · two tabs stream at once, each keeps its own reply [regular] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_bdecb47a/artifacts/feature-checks/swarmai/24/0-0-test-finished-1.png
- ✓ chat-stop-p9ds · Stop ends the reply, adds nothing after, and the chat goes on [compact] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_bdecb47a/artifacts/feature-checks/swarmai/25/0-0-test-finished-1.png
- ✓ chat-stop-p9ds · Stop ends the reply, adds nothing after, and the chat goes on [regular] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_bdecb47a/artifacts/feature-checks/swarmai/26/0-0-test-finished-1.png
- ✓ chat-model-error-b3qz · one error, no spinner, the next message works [compact] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_bdecb47a/artifacts/feature-checks/swarmai/27/0-0-test-finished-1.png
- ✓ chat-model-error-b3qz · one error, no spinner, the next message works [regular] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_bdecb47a/artifacts/feature-checks/swarmai/28/0-0-test-finished-1.png
- ✓ chat-thinking-t5wq · a thought, its answer, and the turn after [compact] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_bdecb47a/artifacts/feature-checks/swarmai/29/0-0-test-finished-1.png
- ✓ chat-thinking-t5wq · a thought, its answer, and the turn after [regular] pass
  - /home/swarm/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_bdecb47a/artifacts/feature-checks/swarmai/30/0-0-test-finished-1.png
- changed paths under no target: docs/design/2026-11-27-bots.md
- changed paths the targets ignore: backend/tests/bots\_fixtures.py, backend/tests/bvt\_manifest.txt, backend/tests/cdf\_materializer\_allowlist.txt, backend/tests/fixtures/bots/ledger.jsonl, backend/tests/test\_bots\_attention.py, backend/tests/test\_bots\_definition.py, backend/tests/test\_bots\_dm.py, backend/tests/test\_bots\_drafts\_notes.py, backend/tests/test\_bots\_ledger.py, backend/tests/test\_bots\_policy.py


TEST · swarmai:
- PATH=/home/swarm/.swarm-ai/SwarmWS/Hive/work/so\_bdecb47a779f/repos/swarmai/backend/.venv/bin:$PATH python scripts/smoke\_import.py → pass (backend import smoke)
- PATH=/home/swarm/.swarm-ai/SwarmWS/Hive/work/so\_bdecb47a779f/repos/swarmai/backend/.venv/bin:$PATH python scripts/lint\_problem\_values.py → pass (problem-value lint)
- PATH=/home/swarm/.swarm-ai/SwarmWS/Hive/work/so\_bdecb47a779f/repos/swarmai/backend/.venv/bin:$PATH python scripts/security\_scan.py → pass (security scan)
- PATH=/home/swarm/.swarm-ai/SwarmWS/Hive/work/so\_bdecb47a779f/repos/swarmai/backend/.venv/bin:$PATH python scripts/lint\_skills.py → pass (skills lint)
- PATH=/home/swarm/.swarm-ai/SwarmWS/Hive/work/so\_bdecb47a779f/repos/swarmai/backend/.venv/bin:$PATH python scripts/lint\_experts.py → pass (experts lint)
- ./node\_modules/.bin/tsc --noEmit → pass (desktop typecheck)
- npm run lint:contract → pass (desktop contract lint)
- npm run build → pass (desktop build; main chunk 3,805 kB under its 3,832 kB cap)
- bash scripts/sync-version.sh check → pass (version check)
- PATH=/home/swarm/.swarm-ai/SwarmWS/Hive/work/so\_bdecb47a779f/repos/swarmai/backend/.venv/bin:$PATH bash scripts/run\_bvt.sh → pass (BVT, 1511 tests, with the two new Bots files; its first run found the CDF write-scan inventory and the silent-except baseline, both fixed in TEST)
- 3 more in run_audit.json

## Files delivered without being added to git

These files were untracked in the run's worktree (not ignored, never added to git), so they are in this delivery. Check that they belong before pushing: build or test output here usually means the repo's ignore rules do not cover it.

- swarmai: backend/core/bots/\_\_init\_\_.py
- swarmai: backend/core/bots/definition.py
- swarmai: backend/core/bots/dm.py
- swarmai: backend/core/bots/executor.py
- swarmai: backend/core/bots/inputs.py
- swarmai: backend/core/bots/ledger.py
- swarmai: backend/core/bots/policy.py
- swarmai: backend/core/bots/reader.py
- swarmai: backend/core/bots/research.py
- swarmai: backend/core/bots/runner.py
- swarmai: backend/core/bots/store.py
- swarmai: backend/core/bots/triggers.py
- swarmai: backend/core/unattended.py
- swarmai: backend/routers/bots.py
- swarmai: backend/tests/bots\_fixtures.py
- swarmai: backend/tests/fixtures/bots/ledger.jsonl
- swarmai: backend/tests/test\_bots\_attention.py
- swarmai: backend/tests/test\_bots\_definition.py
- swarmai: backend/tests/test\_bots\_dm.py
- swarmai: backend/tests/test\_bots\_drafts\_notes.py
- swarmai: 12 more in run_audit.json
