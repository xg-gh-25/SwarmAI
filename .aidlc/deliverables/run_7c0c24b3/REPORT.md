# Correction for landing: the Host refuses an agent landing of files under \`.swar… · Audit through DELIVER

Delivered: Correction for landing: the Host refuses an agent landing of files under \`.swarmai/\` (agent configuration: only the person lands those). Leave these three files out of the commits and change nothing e. Landing checks passed.

## Run Audit

| Dimension | Result | This run |
|---|---|---|
| Run Isolation | PASS | isolated · 1/1 repos · 0 contamination |
| Speed | N/A | 6m 9s wall · 6m 9s active · no baseline yet (0/5 runs) |
| Quality | WARN | 1/1 verification · 1 not run · 0/1 findings closed |
| Autonomy | PASS | 0 answers · 0 rescues · 0 required approvals (approvals are oversight, not interventions) |
| Token Cost | N/A | 150k comparable · 125k input · 25k output · 3.8M cache reads, not counted · 3.9M billed · host-session responses in the run window · no baseline yet (0/5 runs) |

Project Agent: SwarmAI · code-change · 11 checks · 6 rules · 2 watches

Knowledge: requirement recalled · 6 · design recalled · 7 · cited 1 · searched the DDD 1×

## Decisions

- D1 · Which checks to re-run? → None of the 11 task checks is re-run as a gate; the plan-card unit tests and the hive\_return person-only test run once as the run's BUILD/TEST evidence. Why: No rebase happened and the only change is under .swarmai/features, which no task check reads (import smoke, problem values, security scan, skills/experts lint, typecheck, contract lint, build, version, BVT, vitest); the correction says re-run only what the rebase touches (DESIGN\_SPEC, agent)
- D2 · Edit the last round's .aidlc REPORT.md that mentions the walk? → No. Why: The correction says change nothing else; the new commit's message states the walk is left to the Host (DESIGN\_SPEC, agent)
- D3 · Keep the last round's .aidlc/deliverables/run\_4960bfad/REPORT.md, which names the removed walk files? → Keep it unchanged. Why: It is that round's record of what it did; the correction says change nothing else (BUILD report · swarmai, agent)

## Findings

Considered and not taken:

- A2 · Rewrite e790d605b without the three files (amend / interactive rebase). Not taken: The task forbids resetting the branch, and the Host's landing review reads the net diff base..tip (core/hive\_return.\_review), so a rewrite buys nothing a follow-up commit does not.
- A3 · Rebase onto main first. Not taken: main == origin/main == 3a4e40f3d, an ancestor of the branch: main has not moved, so there is nothing to rebase.

Requirements analysis:

- missing\_edge (R1.1): The branch must not be reset (task rule), so the files cannot be taken out of commit e790d605b by rewriting it. The Host's landing review (core/hive\_return.\_review) lists files from git diff base..tip, the net change, so a commit on top that restores features.yaml to main's blob and deletes the two new files takes them out of what lands. → rewritten
- missing\_edge (R2.1): The commit message and the .aidlc REPORT of the last round mention the walk; the correction says change nothing else, so the REPORT stays as is and the new commit's message says the walk was left to the Host. → rewritten

## Review coverage (from each expert's transcript)

- correctness · review r1: read 100% of its prompt · 10/25 tool calls

Full machine-readable audit is stored with this run.

## Tests (reported by the agent, not rerun by the pipeline; review experts read these reports)

- build · swarmai @ 232c04b1fb31: 4 pass, 0 fail, 0 not run
- test · swarmai @ 232c04b1fb31: 3 pass, 0 fail, 1 not run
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
- – runs-grouped-plan-g7k2 · \* [\*] not\_run: runtime unavailable
- expected results changed by this run:
  - .swarmai/features/features.yaml: - reach: In a chat tab, the agent dispatches two tasks with one dispatch-many
  - .swarmai/features/features.yaml: - expect: One plan card (no dispatch card) with both packages as nodes, still there after a reload; a node opens its big card saying the plan, the package and 1 / 2; J goes to the other package
  - .swarmai/features/specs/plan-card-dag-p4c8.spec.ts: - await expect(view(page)('turn-answer').last()).toContainText('Both packages went out as one plan', { timeout: 60\_000 });
  - .swarmai/features/specs/plan-card-dag-p4c8.spec.ts: - expect(sid).toBeTruthy();
  - .swarmai/features/specs/plan-card-dag-p4c8.spec.ts: - await expect(cards).toHaveCount(1);
  - .swarmai/features/specs/plan-card-dag-p4c8.spec.ts: - await expect(view(page)('dispatch-card')).toHaveCount(0);
  - .swarmai/features/specs/plan-card-dag-p4c8.spec.ts: - await expect(card.getByTestId('plan-card-bar')).toContainText('Dispatched W1, W2 to Hives');
  - .swarmai/features/specs/plan-card-dag-p4c8.spec.ts: - await expect(card.getByTestId('plan-card-title')).toHaveText(TITLE);
  - .swarmai/features/specs/plan-card-dag-p4c8.spec.ts: - await expect(graph.getByTestId('so-plan-pkg')).toHaveCount(2);
  - .swarmai/features/specs/plan-card-dag-p4c8.spec.ts: - await expect(mine).toHaveAttribute('aria-selected', 'true');
  - .swarmai/features/specs/plan-card-dag-p4c8.spec.ts: - await expect(again.getByTestId('so-plan-pkg')).toHaveCount(2);
  - .swarmai/features/specs/plan-card-dag-p4c8.spec.ts: - await expect(big).toBeVisible();
  - .swarmai/features/specs/plan-card-dag-p4c8.spec.ts: - await expect(big.getByTestId('swarm-out-review-position')).toHaveText(\`${TITLE} · W1 · 1 / 2\`);
  - .swarmai/features/specs/plan-card-dag-p4c8.spec.ts: - await expect(big.getByTestId('swarm-out-review-position')).toHaveText(\`${TITLE} · W2 · 2 / 2\`);
  - .swarmai/features/specs/plan-card-dag-p4c8.spec.ts: - await expect(big).toHaveCount(0);


TEST · swarmai:
- git diff --stat main -- .swarmai → pass (empty on the reviewed tree)
- git diff --stat e790d605b8fe -- . ':\!.swarmai' → pass (empty on the reviewed tree)
- perl -e 'alarm 110; exec @ARGV' python -m pytest tests/test\_swarm\_out\_plan\_card.py tests/test\_hive\_return.py::test\_the\_person\_only\_set\_matches\_ci\_and\_agent\_files\_only -q --timeout=60 → pass (17 passed; run in BUILD on this same code tree, unchanged since)
- "$SWARM\_BACKEND\_BIN" py -m scripts.feature\_map replay --affected --run run\_7c0c24b3 → not\_run (runtime unavailable on this Hive: the pinned Chromium cannot load libnspr4.so/libnss3.so/libnssutil3.so, and the replay IMDS network rule is not active; all 17 reached features (reached only because f)

## Not run (the agent's reason, not checked)

- swarmai · "$SWARM\_BACKEND\_BIN" py -m scripts.feature\_map replay --affected --run run\_7c0c24b3: runtime unavailable on this Hive: the pinned Chromium cannot load libnspr4.so/libnss3.so/libnssutil3.so, and the replay IMDS network rule is not active; all 17 reached features (reached only because features.yaml changed) recorded not\_run
