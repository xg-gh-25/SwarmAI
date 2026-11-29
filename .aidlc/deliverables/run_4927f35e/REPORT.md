# # Inbox Bot: a Send button on the Slack DM only for a draft the person has seen… · Audit through DELIVER

Delivered: # Inbox Bot: a Send button on the Slack DM only for a draft the person has seen in the app Repository: swarmai (bound to this Brain). Read docs/design/2026-11-27-bots.md §18 (the Slack Send button, es. Landing checks passed.

## Run Audit

| Dimension | Result | This run |
|---|---|---|
| Run Isolation | PASS | isolated · 1/1 repos · 0 contamination |
| Speed | N/A | 28m 8s wall · 28m 8s active · no baseline yet (0/5 runs) |
| Quality | WARN | 1/1 verification · 1 not run · 1/1 findings closed (1 test-closed, confirmed by review) |
| Autonomy | PASS | 0 answers · 0 rescues · 0 required approvals (approvals are oversight, not interventions) |
| Token Cost | N/A | 489k comparable · 401k input · 88k output · 18.8M cache reads, not counted · 19.3M billed · host-session responses in the run window · no baseline yet (0/5 runs) |

Project Agent: SwarmAI · code-change · 11 checks · 6 rules · 2 watches

Knowledge: requirement recalled · 6 · design recalled · 7 · cited 4 (+1 found on demand) · searched the DDD 2×

## Decisions

- D1 · Which text does the app report when the editor shows a local edit? → Report only when the editor displays exactly the stored draft text (no edit, or an edit equal to the draft, as right after a redraft); never hash an edit. Why: the route refuses a sha that is not the draft's text, and an edited text is not what the Slack button would send (DESIGN\_SPEC, agent)
- D2 · What does a refused body answer? → 404 for an unknown item; 409 SendRefusalOut code draft\_mismatch for a draft that is not the item's, text\_mismatch for a wrong sha; 403 forbidden from the caller check. Why: matches the other item routes and the send refusal shape the app already parses (DESIGN\_SPEC, agent)
- D3 · Shown again later → UPDATE keeps the first shown\_at (COALESCE) and writes shown\_sha. Why: the task asks to keep the first time; shown\_sha equals the verified current text sha (DESIGN\_SPEC, agent)
- D4 · Order of the click checks → not\_owner, draft\_changed, not\_seen, in\_flight, then send\_item. Why: draft\_changed already explains a replaced draft; not\_seen covers the same draft never shown or shown with other text (DESIGN\_SPEC, agent)
- D5 · Where the sha is computed in the app → inboxService.markShown(itemId, draftId, text) hashes with crypto.subtle (UTF-8, hex), matching Python hashlib.sha256(text.encode('utf-8')). Why: keeps ReplyLane free of crypto and lets the service test pin the hash (DESIGN\_SPEC, agent)
- D6 · Existing Slack-button tests build drafts directly in the DB → their \_draft helper now also records the draft shown by default (shown=False for the new negative tests), and one test goes through the real route. Why: keeps each existing test about what it tested; the shown requirement has its own tests (BUILD report · swarmai, agent)
- D7 · When can not\_seen fire at a click, given draft\_changed already covers a changed text sha? → a button issued before v30 (draft never shown) or a draft whose shown sha is not its current text; tested both ways. Why: these are the real cases a click can meet after this change (BUILD report · swarmai, agent)

## Findings

Considered and not taken:

- A2 · Infer 'seen' from GET /items/{id}/draft. Not taken: GET /draft has no caller check and the first read makes the draft, so any local process (an agent session) would mark a draft seen; ruled out by the task
- A3 · A separate inbox\_draft\_views table keyed by draft id. Not taken: one row per draft already exists and a draft row is never edited in the product (a redraft is a new row), so two columns on it carry the same fact with no join and are deleted with the item's drafts
- A4 · Server puts text\_sha in DraftOut and the app echoes it back. Not taken: an echo proves only that the app received a response, not what it rendered; the app hashing the text it displays binds the record to the displayed text

Requirements analysis:

- missing\_edge (R4.1): the editor shows the person's local edit when one exists, not the stored draft; a sha of an edit would be refused → rewritten
- missing\_edge (R3.4): a click refused as not\_seen uses the single-use token; after viewing in the app the person sends there or waits for the next DM → rewritten
- missing\_edge (R1.3): an unknown item is 404 like the other item routes; a draft of another item or a wrong sha is 409 with SendRefusalOut code draft\_mismatch → rewritten

## Review coverage (from each expert's transcript)

- security · review r1: read 100% of its prompt · 6/26 tool calls
- correctness · review r1: read 100% of its prompt · 8/26 tool calls
- correctness · review r2: read 100% of its prompt · 5/25 tool calls

Full machine-readable audit is stored with this run.

## Tests (reported by the agent, not rerun by the pipeline; review experts read these reports)

- build · swarmai @ 8df2e570268c: 9 pass, 0 fail, 0 not run
- test · swarmai @ 43e290bb893e: 13 pass, 0 fail, 1 not run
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
- changed paths under no target: docs/design/2026-11-27-bots.md
- changed paths the targets ignore: backend/tests/test\_inbox\_draft\_shown.py, backend/tests/test\_inbox\_parallel\_migrations.py, backend/tests/test\_inbox\_slack\_button.py, desktop/src/components/layout/InboxOverlay.test.tsx, desktop/src/services/\_\_tests\_\_/inbox.test.ts


TEST · swarmai:
- python -m pytest tests/test\_inbox\_draft\_shown.py tests/test\_inbox\_parallel\_migrations.py tests/test\_inbox\_slack\_button.py tests/test\_inbox\_api.py -q --timeout=60 → pass (52 passed on the reviewed tree)
- python -m pytest tests/test\_chat\_scenarios\_e2e.py -n 0 → pass (s\_chat-brain-check Q1 backend: 24 passed (the change does not touch chat; its frontend streaming tests are inside the full vitest run))
- python scripts/smoke\_import.py → pass (745 modules)
- python scripts/lint\_problem\_values.py → pass (exit 0)
- python scripts/security\_scan.py → pass (PASS)
- python scripts/lint\_skills.py → pass (exit 0)
- python scripts/lint\_experts.py → pass (exit 0)
- bash scripts/sync-version.sh check → pass (2.6.0 everywhere)
- bash scripts/run\_bvt.sh → pass (1591 passed (uv on PATH from the task setup; without it test\_precommit\_uv\_lock cannot find uv, an environment issue))
- npx tsc --noEmit → pass (exit 0)
- 4 more in run_audit.json

## Not run (the agent's reason, not checked)

- swarmai · scripts.feature\_map replay --affected --run run\_4927f35e: environment: the pinned Chromium cannot load libnspr4/libnss3 on this Hive and the replay IMDS network rule is not active; all 16 reached walks reported not\_run (runtime unavailable)

## Files delivered without being added to git

These files were untracked in the run's worktree (not ignored, never added to git), so they are in this delivery. Check that they belong before pushing: build or test output here usually means the repo's ignore rules do not cover it.

- swarmai: backend/tests/test\_inbox\_draft\_shown.py
