# # Inbox fixes before Bots (B-1 of docs/design/2026-11-27-bots.md) · Audit through DELIVER

Delivered: # Inbox fixes before Bots (B-1 of docs/design/2026-11-27-bots.md) Repository: swarmai (bound to this Brain). Read docs/design/2026-11-27-bots.md §8.4, §8.5 and §10 row B-1, and docs/design/2026-11-20-. Landing checks passed.

## Run Audit

| Dimension | Result | This run |
|---|---|---|
| Run Isolation | PASS | isolated · 1/1 repos · 0 contamination |
| Speed | N/A | 45m 22s wall · 45m 22s active · no baseline yet (3/5 runs) |
| Quality | WARN | 1/1 verification · 2 not run · 5/5 findings closed (4 test-closed, confirmed by review) |
| Autonomy | PASS | 0 answers · 0 rescues · 0 required approvals (approvals are oversight, not interventions) |
| Token Cost | N/A | 734k comparable · 592k input · 142k output · 31.4M cache reads, not counted · 32.1M billed · $13.85 book cost · host-session responses in the run window · no baseline yet (3/5 runs) |

Project Agent: SwarmAI · code-change · 11 checks · 6 rules · 2 watches

Knowledge: requirement recalled · 7 · design recalled · 7 · cited 1 (+5 found on demand) · searched the DDD 2×

## Decisions

- D1 · Which timestamp says the owner replied within 30 days? → an item of that author in state replied whose updated\_at is within 30 days (the write that closed it), or an inbox\_sends row with status sent for an item of that author whose sent\_at (else created\_at) is within 30 days; author\_id compared case-insensitively, same source\_id. Why: updated\_at is stamped when the pull that saw the owner's own message closes the item; received\_at would miss a late reply to an older message (DESIGN\_SPEC, agent)
- D2 · Backoff numbers without Retry-After → 300 s doubling per consecutive rate limit, capped at 1800 s; with Retry-After N: N, capped at 3600 s; due time = max(last attempt + interval, retry\_at). Why: the first headerless backoff must be longer than the 150 s interval to have any effect; 30 min keeps a rate-limited source from going quiet for long (DESIGN\_SPEC, agent)
- D3 · Does the person's refresh (pull\_now) respect the backoff? → no: the click pulls now as before (decision 69163727); a new rate limit just extends the backoff. Why: the refresh is the person's explicit ask and the existing contract says it ignores the schedule (DESIGN\_SPEC, agent)
- D4 · Default intervals → conversation 150 s, mail 900 s, feed 21600 s, for new rows only; SourcePatchRequest lower bound 300 -&gt; 60 and the channel settings list offers 150 s. Why: the task keeps mail at 900 unless shown cheap; without the bound change the person could not choose 150 (DESIGN\_SPEC, agent)
- D5 · Health on a rate limit → health is left as it was (a partial pull is ok); last\_error says it was rate limited and when the next pull is. Why: a rate limit is transient and must not reach Needs You (the person's rule against misusing Needs You) (DESIGN\_SPEC, agent)
- D6 · Arrival -&gt; draft when drafts are made on first open → measure the first inbox\_drafts row of each pulled item as it is; report that until Bots draft ahead it measures when the person opened the item. Why: the task names inbox\_drafts as the source; the baseline is what exists (DESIGN\_SPEC, agent)
- D7 · Where the backoff is kept → in the runner's memory, not a new inbox\_sources column. Why: no schema bump while B0 may add one in parallel (renumber-at-landing risk); a restart costs at most one more rate-limited call (BUILD report · swarmai, agent)
- D8 · MCP rate-limit detection → the tool error text: rate limit / ratelimited / too many requests / 429, Retry-After seconds read from 'retry after N' in the text. Why: the live slack-mcp server's exact wording is not reachable from here; the patterns cover Slack's own error code and common wrappers; verified live by the owner after landing (BUILD report · swarmai, agent)

## Findings

Considered and not taken:

- A2 · Persist the backoff in two new inbox\_sources columns (schema v26: retry\_at, backoff\_s). Not taken: A schema bump while B0 (parallel, same repo) may also add a migration is the renumber-at-landing collision the DDD records (21a4c19a); Retry-After values are seconds to minutes and the cap is 30 min, so a backend restart losing the in-memory backoff costs at most one extra rate-limited call, after which the backoff is re-established.
- A3 · Pass the reply-history set into triage.rule\_lane at ingest so the stored floor column becomes reply. Not taken: The stored floor would freeze the history at ingest (a row left untriaged keeps a floor computed before the 30-day window moved), items stored before the change would never get it, and the floor column is not in the item update set; computing it per batch covers new and re-offered candidates alike from the same query.
- A4 · Store latency per item at ingest/draft time in meta. Not taken: Both figures are derivable from columns already written (received\_at, created\_at, inbox\_drafts.created\_at); a stored copy could drift and adds writes on the ingest and draft paths.

Requirements analysis:

- missing\_edge (R1.1): an item left untriaged by a rejected batch is re-offered from its row; its is\_direct / mentions\_me come from meta, so the floor applies there too → rewritten
- missing\_edge (R2.1): a rate limit hit mid-pull would throw away what the pull already read; the Slack pull ends like a spent budget (keeps its position, returns what it has) and reports the rate limit on the source object → rewritten
- missing\_edge (R3.3): SourcePatchRequest refuses interval\_s below 300 today, so the person could not choose 150; the lower bound becomes 60 → rewritten
- missing\_edge (R4.1): drafts are made today when the person first opens an item, so arrival -&gt; draft measures the open time until Bots make drafts ahead; R4.1 says which draft (the first) is measured → rewritten

## Review coverage (from each expert's transcript)

- security · review r1: read 100% of its prompt · 5/26 tool calls
- correctness · review r1: read 100% of its prompt · 15/26 tool calls
- security · review r2: read 100% of its prompt · 10/25 tool calls
- correctness · review r2: read 100% of its prompt · 12/25 tool calls

Full machine-readable audit is stored with this run.

## Tests (reported by the agent, not rerun by the pipeline; review experts read these reports)

- build · swarmai @ 2927d5c1b6a4: 8 pass, 0 fail, 0 not run
- test · swarmai @ 1604d56d0db3: 8 pass, 0 fail, 2 not run
- the Brain's checks (code-change), as the TEST reports name them:
  - backend-import-smoke: not run
  - backend-problem-values: not run
  - backend-security-scan: not run
  - skills-lint: not run
  - experts-lint: not run
  - desktop-typecheck: not run
  - desktop-contract-lint: not run
  - desktop-build: not run
  - version-check: not run
  - backend-bvt: not run
  - frontend-run-frontend-tests: not run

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
- changed paths the targets ignore: backend/tests/test\_inbox\_connect.py, backend/tests/test\_inbox\_pull\_pacing.py, backend/tests/test\_inbox\_reply\_history.py, desktop/src/components/inbox/ChannelSettings.test.tsx


TEST · swarmai:
- /home/gawan/.swarmai-hive/data/SwarmWS/Hive/work/so\_41eb7295af81/repos/swarmai/backend/.venv/bin/python -m pytest tests/test\_inbox\_reply\_history.py tests/test\_inbox\_pull\_pacing.py -q --timeout=60 -p n → pass (21 passed on the reviewed tree)
- python -m pytest tests/test\_inbox\*.py tests/test\_library\_inbox.py tests/test\_ui\_language\_text.py -q --timeout=60 (two runs) → pass (236 + 209 passed on the reviewed tree (every backend/tests/test\_inbox\*.py; there is no separate core/inbox test directory))
- python scripts/smoke\_import.py → pass (712 modules import)
- python scripts/lint\_problem\_values.py → pass (clean)
- python scripts/security\_scan.py → pass (no new HIGH findings, secrets or wildcard CORS)
- npx vitest run src/components/inbox src/components/layout/InboxOverlay.test.tsx src/services/\_\_tests\_\_/inbox.test.ts → pass (87 passed; desktop/ is unchanged since (the review fixes touched backend only))
- npx tsc --noEmit → pass (clean; desktop/ unchanged since)
- npm run lint:contract → pass (clean; desktop/ unchanged since)
- npm run build, scripts/run\_bvt.sh, full vitest suite → not\_run (recorded through scripts.task\_checks on the landed branch after DELIVER (the task's card checks), not duplicated here)
- "$SWARM\_BACKEND\_BIN" py -m scripts.feature\_map replay --affected --run run\_41eb7295 → not\_run (all 16 reached walks: runtime unavailable on this Hive (exit 2, nothing could be judged); the owner's machine replays them)

## Not run (the agent's reason, not checked)

- swarmai · npm run build, scripts/run\_bvt.sh, full vitest suite: recorded through scripts.task\_checks on the landed branch after DELIVER (the task's card checks), not duplicated here
- swarmai · "$SWARM\_BACKEND\_BIN" py -m scripts.feature\_map replay --affected --run run\_41eb7295: all 16 reached walks: runtime unavailable on this Hive (exit 2, nothing could be judged); the owner's machine replays them

## Files delivered without being added to git

These files were untracked in the run's worktree (not ignored, never added to git), so they are in this delivery. Check that they belong before pushing: build or test output here usually means the repo's ignore rules do not cover it.

- swarmai: backend/tests/test\_inbox\_pull\_pacing.py
- swarmai: backend/tests/test\_inbox\_reply\_history.py
