# # SSH machine row: flips between "Unreachable" and "this computer's certificate… · Audit through DELIVER

Delivered: # SSH machine row: flips between "Unreachable" and "this computer's certificate expired"; the renew button does nothing without a command ## Evidence (owner's Mac, 2026-12-01; screenshots in the Swarm. Landing checks passed.

## Run Audit

| Dimension | Result | This run |
|---|---|---|
| Run Isolation | PASS | isolated · 1/1 repos · 0 contamination |
| Speed | PASS | 38m 48s wall · 38m 48s active · 18.2% budget |
| Quality | WARN | 1/1 verification · 2 not run · 3/5 findings closed (3 test-closed, confirmed by review) · 2 fail-to-pass |
| Autonomy | PASS | 0 answers · 0 rescues · 0 required approvals (approvals are oversight, not interventions) |
| Token Cost | PASS | 384k comparable · 302k input · 82k output · 11.7M cache reads, not counted · 12.1M billed · $6.39 book cost · host-session responses in the run window · 20.1% budget |

Project Agent: SwarmAI · code-change · 11 checks · 6 rules · 2 watches

Knowledge: requirement recalled · 6 · design recalled · 7 · cited 3 (+2 found on demand) · searched the DDD 2×

## Decisions

- D1 · Which failure lines are preferred → ssh's own forms only: \_CONNECT\_PHASE plus 'Permission denied (' anywhere, '^Host key verification failed', '^ssh: Could not resolve hostname', '^ssh: connect to host'. Why: names the connect/login reasons the task lists without hijacking a remote command's own error lines (DESIGN\_SPEC, agent)
- D2 · What the row shows while a rebuild has truncated the log → last\_error falls back to the previous build's error (kept by \_start before truncating), forgotten when a tunnel comes up or is stopped. Why: otherwise the row still flips to 'Unreachable' with no line for the window between truncation and the new refusal (DESIGN\_SPEC, agent)
- D3 · cert\_renew\_hint empty → unchanged: its button opens a shell on the machine. Why: it does something; the task keeps it (DESIGN\_SPEC, agent)
- D4 · the 'Set the command that renews it' link → removed with its i18n key: with no command the editor is already open; the 'Change the renew command' link stays when a command is set. Why: a link that opens what is already open does nothing (BUILD report · swarmai, agent)

## Findings

Considered and not taken:

- A2 · Match LOGIN\_REFUSED on the frontend against every line of the log (send the whole log). Not taken: moves ssh parsing into the UI and leaves the provisioner and the shown error line wrong; the row would still display the advisory as the error
- A3 · Prefer generic 'Connection refused' / 'timed out' anywhere in a line. Not taken: the provisioner's text also carries a remote command's own stderr (curl: ... Connection refused), which would be preferred over the command's real last error; ssh's own forms already cover these reasons

Requirements analysis:

- missing\_edge (R1.5): Besides line order, a background rebuild truncates the log; until the new ssh writes its refusal the log holds nothing or only the advisory block, so the row would still flip to 'Unreachable' for that window. → rewritten
- missing\_edge (R1.4): hive/ssh\_provisioner.\_run has its own substring filter for the PQ block (post-quantum / store now / pq.html); it becomes a second picker that drifts from the tunnel's. → rewritten
- missing\_edge (R2.3): cert\_renew\_hint empty already falls back to a shell on the machine: not the same gap, kept. → rewritten

## Review coverage (from each expert's transcript)

- gate0-skeptic · evaluate r1: read 100% of its prompt · 6/25 tool calls
- security · review r1: read 100% of its prompt · 3/25 tool calls
- correctness · review r1: read 100% of its prompt · 3/25 tool calls
- correctness · review r2: read 100% of its prompt · 9/25 tool calls

Full machine-readable audit is stored with this run.

## Tests (reported by the agent, not rerun by the pipeline; review experts read these reports)

- build · swarmai @ 3df165407e6d: 4 pass, 0 fail, 0 not run
- test · swarmai @ 817f27594ee9: 12 pass, 0 fail, 2 not run
- the Brain's checks (code-change), as the TEST reports name them:
  - backend-import-smoke: pass
  - backend-problem-values: pass
  - backend-security-scan: pass
  - skills-lint: not run
  - experts-lint: not run
  - desktop-typecheck: pass
  - desktop-contract-lint: pass
  - desktop-build: pass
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
- – runs-grouped-plan-g7k2 · \* [\*] not\_run: needs uv
- – plan-card-dag-p4c8 · \* [\*] not\_run: needs uv
- changed paths the targets ignore: backend/tests/test\_ssh\_error\_line.py, desktop/src/components/swarm-out/\_\_tests\_\_/SshHostCert.test.tsx


TEST · swarmai:
- perl -e 'alarm 110; exec @ARGV' .venv/bin/python -m pytest tests/test\_ssh\_error\_line.py tests/test\_ssh\_connect\_retry.py tests/test\_ssh\_tunnel.py tests/test\_ssh\_cert\_and\_tunnel\_state.py tests/test\_ssh\_ → pass (80 passed; the new list/log tests fail on the base (tunnel\_error was the pq.html advisory for refusal-then-advisory))
- npx vitest run src/components/swarm-out/\_\_tests\_\_/SshHostCert.test.tsx src/components/swarm-out/\_\_tests\_\_/SshMachines.test.tsx → pass (17 passed; the editor test fails on the base source)
- python scripts/smoke\_import.py → pass (761 modules imported)
- python scripts/lint\_problem\_values.py → pass (exit 0)
- python scripts/security\_scan.py → pass (no new HIGH findings)
- npx tsc --noEmit → pass (exit 0)
- npm run lint:contract → pass (exit 0)
- npm run build → pass (built; bundle size under its caps)
- npx vitest run --shard=1/4 --reporter=dot → pass (125 files, 1387 tests (the full suite in four shards: one unsharded run exceeded a 570 s cap on this loaded Hive))
- npx vitest run --shard=2/4 --reporter=dot → pass (124 files, 1243 tests)
- 4 more in run_audit.json

## Not run (the agent's reason, not checked)

- swarmai · "$SWARM\_BACKEND\_BIN" py -m scripts.feature\_map replay --affected --run run\_a6322bd7: environment: the replay sandbox reports 'uv is not on PATH' on this Hive (uv is in \~/.local/bin; adding it to PATH did not reach the sandbox); all 18 walks not\_run, none of them owns SwarmOutSettings.tsx
- swarmai · bash scripts/run\_bvt.sh: no BVT manifest file is touched by this change; it runs as the recorded task check after landing

## Files delivered without being added to git

These files were untracked in the run's worktree (not ignored, never added to git), so they are in this delivery. Check that they belong before pushing: build or test output here usually means the repo's ignore rules do not cover it.

- swarmai: backend/tests/test\_ssh\_error\_line.py
