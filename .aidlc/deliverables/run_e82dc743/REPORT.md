# Add the SHIP engine of the ship-loop design (part D): a person-only ship grant,… · Audit through DELIVER

Delivered: Add the SHIP engine of the ship-loop design (part D): a person-only ship grant, a SHIP pass with floors 1-5 under the ledger's per-repo lock on the ship\_ledger pool, a guard on \[ship\] changes, ship ho. Landing checks passed.

## Run Audit

| Dimension | Result | This run |
|---|---|---|
| Run Isolation | PASS | isolated · 1/1 repos · 0 contamination |
| Speed | N/A | 1h 54m wall · 1h 54m active · no baseline yet (0/5 runs) |
| Quality | WARN | 1/1 verification · 5 not run · 14/18 findings closed (28 reported; within 10 lines of one file they count once) (7 test-closed, confirmed by review) · 3 HIGH findings open · +2 more |
| Autonomy | PASS | 0 answers · 0 rescues · 0 required approvals (approvals are oversight, not interventions) |
| Token Cost | N/A | 1.6M comparable · 1.2M input · 417k output · 90.4M cache reads, not counted · 92.0M billed · host-session responses in the run window · no baseline yet (0/5 runs) |

Project Agent: SwarmAI · code-change · 11 checks · 7 rules · 2 watches

Knowledge: requirement none · 0 · design recalled · 7 · cited 2 (+2 found on demand) · searched the DDD 3×

## Decisions

- D1 · Where the scans run → in a throwaway git clone --shared --no-checkout of the checkout, detached at the candidate tip, so the person's checkout and its .git get no write; python/python3 as argv\[0\] is the backend's own interpreter (utils.backend\_bin.python\_argv); the environment is ci\_reader's allowlist. Why: security\_scan.py scans the tree its script sits in and lint\_terms.py --diff diffs against HEAD: both need a git tree at the tip; a worktree would write .git/worktrees of the shared checkout (DESIGN\_SPEC, agent)
- D2 · How a scan failure is attributed → binary search over the prefix's landings for the first landing whose range fails; that landing is held (by scan, exit codes and a log file path as the why); the passing landings below it may ship; results are cached per (tip, origin, scans) so a failing tip is not rescanned every pass. Why: the owner of the leak is told, and unrelated landings below it are not stuck (DESIGN\_SPEC, agent)
- D3 · Which holds are sticky → an owner's hold (by owner) stays until ship release or the person; holds the engine raised (by scan, by ship\_change) are re-evaluated each pass and released when their condition no longer holds. Why: a fix landing above a scan hold must be able to ship the range; a ship\_change hold is recomputed from git, never trusted from the ledger (DESIGN\_SPEC, agent)
- D4 · What the \[ship\]-change guard compares → the parsed \[ship\] table (canonical JSON, or the bytes' digest when the file is invalid) at each prefix landing's new against the one at origin/&lt;branch&gt;; a landing whose table differs and is not in the policy file's confirmed digests is held by ship\_change; the person's confirm route adds the digest. Why: deterministic, content-based: the person confirms the table that will decide, not a landing id an agent could reuse (DESIGN\_SPEC, agent)
- D5 · What 'the latest pushed sha is red' means → walking origin/&lt;branch&gt; on --first-parent, the newest sha with a concluded CI record in the ledger (shipped or red) is red; a fix is a landing recorded with ship fix for a sha in the red stretch (last green, red\], or a commit 'This reverts commit &lt;sha&gt;' of a commit in that stretch. Why: a push on top of a red without CI yet must not reopen the line (DESIGN\_SPEC, agent)
- D6 · The race between a landing and its owner's hold → the automatic pass does not ship a landing younger than SETTLE\_S (60 s); ship now ships its caller's own landings at once. Why: an owner that holds right after landing must not lose the race to an irreversible push (DESIGN\_SPEC, agent)
- D7 · Fetch refspec → git fetch --no-tags origin refs/heads/&lt;b&gt;:refs/remotes/origin/&lt;b&gt; without a + (a rewritten origin is refused by the fetch and recorded as diverged). Why: nothing anywhere carries a +; the tracking ref is read after the fetch, not FETCH\_HEAD, which concurrent session fetches overwrite (DESIGN\_SPEC, agent)
- D8 · Origin has no such branch → nothing is pushed and the fact is recorded. Why: SHIP never creates a remote branch (DESIGN\_SPEC, agent)
- D9 · Where the ship gate sits in the Bash chain → right before session\_link\_gate. Why: test\_session\_link\_gate pins session\_link\_gate right before the commit gates; the ship gate still runs before the commit and dangerous-command gates, so nobody is asked to approve a push it then refuses (BUILD report · swarmai, agent)
- D10 · A push that failed (a pre-push hook, a rejected push) → the automatic pass does not repeat it while origin and the tip are unchanged; ship now tries again. Why: a refusing hook would otherwise run against the remote every 60 s (BUILD report · swarmai, agent)
- D11 · Which landings a push may end at → descendants of origin (rev-list --ancestry-path origin..local); a hold on a landing below them still stops the prefix. Why: after a merge landing integrates a diverged origin (floor 2's remedy), the landings below the merge are not fast-forwards of origin (BUILD report · swarmai, agent)
- D12 · Bash writes to the grant without the OS sandbox → the ship gate refuses a Bash command naming the file; a write that does not name it (a variable, a script) is the stated residual. Why: only the sandbox refuses a Bash write at the OS level; the CLI's Edit deny covers the file tools in every mode (BUILD report · swarmai, agent)

## Findings

Considered and not taken:

- A2 · Grant in the Brain's Project Agent definition (project-agent.yaml). Not taken: its edits are not person-gated: core/project\_agent.py says the agent keeps it current and nothing is confirmed, so an agent could switch pushing on (design §5.1, DDD 0fe37761).
- A3 · Grant in bindings.yaml delivery\_contract.auto\_send. Not taken: bindings.yaml is not protected; a plain agent edit switches it (DDD 0fe37761).
- A4 · SHIP pass takes a separate ship lock and calls the ledger API with its own lock per write. Not taken: an owner's hold could land between the prefix decision and the push; the task asks for the ledger's per-repo lock across the pass, and the thread lock is not re-entrant today, so it is made re-entrant for the thread that holds it instead.

Requirements analysis:

- missing\_edge (R3.2): a pass running between a landing and the owner's ship hold could push what the owner meant to hold; handled: landings younger than a settle window (60 s) are not shipped by the automatic pass; ship now ships its caller's own landings at once → rewritten
- missing\_edge (R5.1): scan holds and \[ship\]-change holds would block a later fix landing for ever if they were sticky; handled: holds the engine raised (by scan / ship\_change) are re-evaluated each pass; only the owner's holds are sticky until released → rewritten
- missing\_edge (R2.1): origin has no such branch yet; handled: nothing is pushed and the fact is recorded: SHIP never creates a remote branch → rewritten
- missing\_edge (R1.3): an owner session without the OS sandbox has no OS-level refusal for a Bash write; handled: the ship gate also denies a Bash command naming the policy file; the residual (an obfuscated write without sandbox) is stated in the REPORT → rewritten

## Review coverage (from each expert's transcript)

- security · review r1: read 100% of its prompt · 9/27 tool calls
- correctness · review r1: read 100% of its prompt · 9/27 tool calls
- correctness · review r2: read 100% of its prompt · 12/25 tool calls
- security · review r2: read 100% of its prompt · 13/26 tool calls
- security · review r1: read 100% of its prompt · 10/25 tool calls
- correctness · review r1: read 100% of its prompt · 9/25 tool calls
- security · review r2: read 100% of its prompt · 6/25 tool calls
- correctness · review r2: read 100% of its prompt · 7/25 tool calls
- security · review r1: read 100% of its prompt · 9/25 tool calls
- correctness · review r1: read 100% of its prompt · 14/25 tool calls
- security · review r2: read 100% of its prompt · 13/25 tool calls

Full machine-readable audit is stored with this run.

## Tests (reported by the agent, not rerun by the pipeline; review experts read these reports)

- build · swarmai @ 08769688d3e7: 10 pass, 0 fail, 0 not run
- test · swarmai @ ec22b10a62ba: 11 pass, 0 fail, 5 not run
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
- – plan-card-dag-p4c8 · \* [\*] not\_run: runtime unavailable
- changed paths under no target: .swarmai/pipeline.toml, docs/design/2026-12-01-ship-ledger-interface.md, docs/design/2026-12-01-ship-loop.md, scripts/security\_scan.py
- changed paths the targets ignore: backend/tests/test\_ci\_reader.py, backend/tests/test\_native\_not\_blocked.py, backend/tests/test\_protected\_paths.py, backend/tests/test\_security\_scan.py, backend/tests/test\_ship\_engine.py, backend/tests/test\_ship\_gate.py, backend/tests/test\_ship\_policy.py


TEST · swarmai:
- perl -e 'alarm 115; exec @ARGV' .venv/bin/python -m pytest tests/test\_ship\_engine.py tests/test\_ship\_gate.py tests/test\_ship\_policy.py tests/test\_security\_scan.py tests/test\_tscc\_security\_scan.py test → pass (the change's tests and its neighbours on the final reviewed tree (498))
- perl -e 'alarm 100; exec @ARGV' .venv/bin/python -m pytest tests/test\_caller\_enforcement.py tests/test\_inbox\_submit.py tests/test\_repo\_pipeline\_config.py tests/test\_executors.py -q --timeout=60 -p no: → pass (routes 401 without a credential, the CLI table, the settings parser, the pools (54))
- perl -e 'alarm 280; exec @ARGV' .venv/bin/python -m scripts.mutation\_check &lt;specs&gt; -- .venv/bin/python -m pytest tests/test\_ship\_engine.py tests/test\_ship\_gate.py tests/test\_ship\_policy.py tests/test\_ → pass (every floor (15/15 on the floors spec) and every review fix (suppressions, unanswered git read, unknown push directory, environment retarget, per-file suppression list, bandit --ini, the rest of round)
- perl -e 'alarm 590; exec @ARGV' .venv/bin/python -m scripts.mutation\_check mutations.json --timeout 120 -- .venv/bin/python -m pytest tests/test\_ship\_engine.py tests/test\_ship\_gate.py tests/test\_ship\_ → pass (15 of 15 caught on the final tree: each floor, the \[ship\] guard, grant off, settle, Hive off, person-only grant, the deny rules, the session push gate, release by the holder; plus the TEST-visit fixes)
- python scripts/smoke\_import.py → pass (771 modules)
- python scripts/lint\_problem\_values.py → pass (clean)
- python scripts/security\_scan.py → pass (PASS on the final tree (bandit now with --ini os.devnull))
- python scripts/lint\_skills.py → pass (clean)
- python scripts/lint\_experts.py → pass (clean)
- bash scripts/sync-version.sh check → pass (2.6.0 everywhere)
- 6 more in run_audit.json

## Not run (the agent's reason, not checked)

- swarmai · npx tsc --noEmit: the change touches no desktop file nor any path desktop's \[checks.reads\] declares
- swarmai · npm run lint:contract: no desktop file changed
- swarmai · npm run build: no desktop file changed
- swarmai · npx vitest run --reporter=verbose: no desktop file changed
- swarmai · "$SWARM\_BACKEND\_BIN" py -m scripts.feature\_map replay --affected --run run\_e82dc743: environment: all 18 reached walks not run (the pinned Chromium lacks libnspr4/libnss3 on this Hive, and the replay IMDS network rule is not active here)
