# # Inbox: a source that silently stopped pulling must reach the owner · Audit through DELIVER

Delivered: # Inbox: a source that silently stopped pulling must reach the owner Repository: swarmai (bound to this Brain). Read backend/core/inbox/runner.py (pull loop, health), backend/core/inbox/store.py (mark. Landing checks passed.

## Run Audit

| Dimension | Result | This run |
|---|---|---|
| Run Isolation | PASS | isolated · 1/1 repos · 0 contamination |
| Speed | N/A | 40m 54s wall · 40m 54s active · no baseline yet (0/5 runs) |
| Quality | WARN | 1/1 verification · 1 not run · 1 red at base · 2/4 findings closed (2 test-closed, confirmed by review) · 1 fail-to-pass |
| Autonomy | PASS | 0 answers · 0 rescues · 0 required approvals (approvals are oversight, not interventions) |
| Token Cost | N/A | 619k comparable · 480k input · 139k output · 31.4M cache reads, not counted · 32.0M billed · host-session responses in the run window · no baseline yet (0/5 runs) |

Project Agent: SwarmAI · code-change · 11 checks · 6 rules · 2 watches

Knowledge: requirement recalled · 6 · design recalled · 6 · cited 1 (+3 found on demand) · searched the DDD 3×

## Decisions

- D1 · Which end time does the stall count to? → the last attempt (last\_attempt\_at), falling back to now, clipped to the pull window. Why: only time the runner was actually trying counts: a laptop asleep or the app closed (Windows/Linux run the backend with the app) is not a stall of the source, and a source still failing has a last attempt within one interval of now (DESIGN\_SPEC, agent)
- D2 · Which health values count as stalled? → only error; auth\_failed keeps its existing item under the same id inbox:&lt;source id&gt;, and ok/read\_only (including a rate-limited source) never stall. Why: one item per source; a rate limit is not the person's to fix (runner rule 5) (DESIGN\_SPEC, agent)
- D3 · How is a Midway sign-in read from the MCP configuration? → the server's command, args or env (keys and values, never shown) name Midway/mwinit, or its command resolves inside a .toolbox directory while the machine has a \~/.midway directory. Why: the configuration is the server's own description of how it runs; .toolbox alone is a generic name (routers/system.py refuses it as an internal signal), so it counts only with a Midway sign-in present on the machine. Any other server gets a line naming its credential env key (key only) or signing the server in again, the same wording every user can act on (DESIGN\_SPEC, agent)
- D4 · Where does the likely-cause text live? → sources/common.py next to auth\_fix\_for and its mcp\_mwinit / mcp\_relogin texts, composing the existing mcp\_mwinit text. Why: one home for MCP sign-in wording; adds no new mwinit literal, so the reviewed P7 exception count stays exact (DESIGN\_SPEC, agent)
- D5 · Which part of the MCP command counts for Midway words? → only the command's file name (plus args and env), not its whole path. Why: a directory name on the path (a user's folder) is not the server's sign-in; measured: a test tmp dir named after the test matched (BUILD report · swarmai, agent)
- D6 · How does the collector stay testable without the live data.db? → split into \_collect\_inbox\_sources (read-only SQL) and the pure \_inbox\_source\_items(rows, at, window). Why: the runner tests' database is another file than get\_app\_data\_dir()/data.db; the pure builder lets a test drive real pulls into the item rule, and one test still covers the SQL path (BUILD report · swarmai, agent)

## Findings

Considered and not taken:

- A2 · Have the runner mark a new health value 'stalled' or a stall column when the threshold passes. Not taken: a new persisted state needs a schema bump and a writer that must also clear it; computed on read, the next successful pull clears the item with no extra state, and the row and Needs You can never disagree.
- A3 · Turn McpTimeout into SourceAuthError in the Slack/mail sources so the source becomes auth\_failed at once. Not taken: a timeout is not reliably a sign-in problem (a real hang or a network outage), the first single timeout would already raise Needs You, and stalls with other errors would still go unseen.
- A4 · Compute the fix line in the attention collector at read time from the MCP configuration. Not taken: the collector is read-only and sync and runs on every Needs You read; the configuration read belongs once per failing pull, on the Inbox pool, where the exception class is still known.

Requirements analysis:

- missing\_edge (R1.1): a source that never pulled successfully has no last\_pull\_at; its created\_at is the start of the stall, and an unparseable time gives no item rather than an error → rewritten
- missing\_edge (R1.1): an auth\_failed source already has its own BLOCKING item inbox:&lt;id&gt;; the stall item uses the same id and only covers health error, so one source never gives two items → rewritten
- missing\_edge (R1.6): a rate-limited source keeps ok/read\_only health; a rate limit is not the person's to fix (runner docstring), so stall only counts health error → rewritten
- missing\_edge (R2.1): reading the MCP configuration is a file read; it runs on the Inbox pool (store.run\_blocking) inside the failing pull, never on the event loop and never in the attention collector → rewritten
- missing\_edge (R1.1): the pull interval, the 30 s call timeout and retry behaviour are not changed: the stall rule only reads what pulls already record → rewritten

## Review coverage (from each expert's transcript)

- gate0-skeptic · evaluate r1: read 100% of its prompt · 4/25 tool calls
- correctness · review r1: read 100% of its prompt · 7/26 tool calls
- security · review r1: read 100% of its prompt · 9/26 tool calls
- correctness · review r2: read 100% of its prompt · 7/25 tool calls
- security · review r1: read 100% of its prompt · 4/25 tool calls
- correctness · review r1: read 100% of its prompt · 5/25 tool calls

Full machine-readable audit is stored with this run.

## Tests (reported by the agent, not rerun by the pipeline; review experts read these reports)

- build · swarmai @ ad93bc4872aa: 7 pass, 0 fail, 0 not run
- test · swarmai @ 7266e7853eea: 11 pass, 0 fail, 1 not run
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
  - backend-bvt: pre_existing
  - frontend-run-frontend-tests: pass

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
- changed paths under no target: docs/design/2026-11-20-inbox.md
- changed paths the targets ignore: backend/tests/bvt\_manifest.txt, backend/tests/test\_inbox\_stall.py, desktop/src/components/inbox/ChannelSettings.test.tsx


TEST · swarmai:
- .venv/bin/python -m pytest tests/test\_inbox\_stall.py -q --timeout=60 -p no:cacheprovider → pass (17 passed (fail-to-pass: the module and tests are new; 11 mutations of the fix all caught))
- python scripts/smoke\_import.py → pass (729 modules import)
- python scripts/lint\_problem\_values.py → pass (clean)
- python scripts/security\_scan.py → pass (no new findings (a fake token in the new test was rebuilt so it is neither a keyword nor high entropy))
- python scripts/lint\_skills.py → pass (clean)
- python scripts/lint\_experts.py → pass (clean)
- npx tsc --noEmit → pass (clean)
- npm run lint:contract → pass (clean)
- npm run build → pass (built; bundle within caps)
- bash scripts/sync-version.sh check → pass (versions match)
- 3 more in run_audit.json

## Red at the run's base too (the agent's report, not checked)

- swarmai · bash scripts/run\_bvt.sh: only tests/test\_precommit\_uv\_lock.py fails: uv is not on this shell's PATH (shutil.which('uv') is None -&gt; TypeError); the same file fails the same way on the run's base tree. Every other BVT file, incl. the new test\_inbox\_stall.py, ran with --maxfail=1000: 1525 passed

## Not run (the agent's reason, not checked)

- swarmai · "$SWARM\_BACKEND\_BIN" py -m scripts.feature\_map replay --affected --run run\_f6381be7: 16 reached walks not run for an environment reason on this Hive: the pinned Chromium lacks libnspr4/libnss3, and the replay IMDS network rule is not active
