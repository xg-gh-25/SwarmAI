# # Swarm Out 叫醒机制：Hive 失联或 run 长时间没有动静时，也要叫醒派发它的 session · Audit through DELIVER

Delivered: # Swarm Out 叫醒机制：Hive 失联或 run 长时间没有动静时，也要叫醒派发它的 session ## 背景 skill \`s\_swarm-out\` 第 5 步已经改成：派完就结束这一轮，由 Host 的叫醒机制把 run 带回来（本仓库 commit bcd0a4dac，\`backend/skills/s\_swarm-out/SKILL.md\`）。以前 agent 在前台反复跑 \`. Landing checks passed (system-observed: the run's git trees and event log). Test results (agent-reported): read by a review expert, not rerun. Review answers (agent-reported): the experts' own words.

## Run Audit

| Dimension | Result | This run |
|---|---|---|
| Run Isolation | PASS | isolated · 1/1 repos · 0 contamination |
| Speed | N/A | 32m 38s wall · 32m 38s active · no baseline yet (0/5 runs) |
| Quality | WARN | 1/1 verification · 1 not run · 4/5 findings closed (3 test-closed, confirmed by review) |
| Autonomy | PASS | 0 answers · 0 rescues · 0 required approvals (approvals are oversight, not interventions) |
| Token Cost | N/A | 614k comparable · 492k input · 122k output · 22.9M cache reads, not counted · 23.5M billed · host-session responses in the run window · no baseline yet (0/5 runs) |

Project Agent: SwarmAI · code-change · 13 checks · 18 policies

Knowledge: requirement recalled · 6 · design recalled · 7 · cited 0 (+6 found on demand) · searched the DDD 2×

## Decisions

- D1 · Silence threshold → SILENT\_AFTER\_S = 15 minutes. Why: the skill told the following agent to diagnose after about fifteen minutes of no answer; it is 15 refreshes (REFRESH\_EVERY\_S 60), far past one slow probe, and short enough that a stuck Elastic Worker is looked at within the quarter hour (DESIGN\_SPEC, agent)
- D2 · The no-activity wake (request part 2) → not implemented; reported. Why: the Hive probe keeps only streaming / waiting\_input / activity / background\_work (core/swarm\_out.py \_session\_states), activity\_seq moves only on a phase change (core/session\_state.py refresh\_activity), a turn record is sealed only at turn end (core/hive\_records.py), and the elastic heartbeat is liveness while busy (core/carriers/agentcore.py \_alive\_at): none moves with each event, so no reliable signal exists (DESIGN\_SPEC, agent)
- D3 · What restarts the silence clock → any refresh that reads the run as anything other than counted unknown, a settled run, or the run leaving the list; a daemon restart does not. Why: the request asks for continuous silence measured from the Host's first unknown read, kept across restarts (DESIGN\_SPEC, agent)
- D4 · Wake marker for the new text → the existing \[Swarm Out auto-continue\] marker with metadata kind hive\_silent. Why: is\_wake\_text already recognises it, so run\_interventions and the result attribution count it as a wake; a new marker would need every reader updated with no gain (DESIGN\_SPEC, agent)
- D5 · Should the chat's wake line say why → WakeLine shows a hive\_silent-specific line (en/zh). Why: the generic line says the runs changed, which is false for a silence wake (DESIGN\_SPEC, agent)
- D6 · Does the chat's wake line need a kind of its own → yes: WakeLine shows sessionRuns.wakeSilent for kind hive\_silent. Why: the generic line says the runs changed, which is false for a silence wake (BUILD report · swarmai, agent)

## Findings

Considered and not taken:

- A2 · Keep the first-unknown time in memory inside swarm\_out\_wake and decide silence in the wake pass only. Not taken: lost on every daemon restart (the request forbids resetting it) and invisible to actionable, exhausted and the digest, so the re-wake and Needs You rules could not reuse it.
- A3 · Measure silence from the open round's start (\_waiting since) or from the result's turn\_spans. Not taken: that is how long the round has run, not how long the Hive has been silent; a healthy full pipeline runs for hours (the request rules it out).
- A4 · Change the fingerprint to always carry a silent field (true/false). Not taken: every run's fingerprint hash would change at deploy, so every seen record turns unseen and every owner is woken or shown a digest once (the Slack fingerprint pitfall); the key is added only when true.

Requirements analysis:

- missing\_edge (R1.5): the daemon was down for hours while the run stayed silent: the kept first-unknown time is older than the threshold, so the first pass after the restart wakes the owner at once. The request says the time must not be reset, so this is intended. → confirmed
- missing\_edge (R1.6): a Hive that answers one probe between silent ones (flapping) restarts the count; only continuous silence counts, as the request says 连续超过. → rewritten
- missing\_edge (R1.1, R1.4): the digest leaves unknown rows out (swarm\_out\_follow.digest), so a silent run past the threshold would never be shown, never marked seen and only reached by the 3-hour re-wake. The digest must show a silent run past the threshold, and the fingerprint must change when the threshold is crossed (a key added only then, so no other run's fingerprint changes). → rewritten
- missing\_edge (R1.1): a settled run whose Hive goes silent is not woken: actionable returns False for settled runs before any other rule, and no time is recorded for it. → rewritten
- undefined\_term (R2.1, R2.2): a reliable last-activity signal means a time or counter that moves whenever the Hive session produces an event or message; the session phase seq moves only on phase changes and a run record is sealed only at a turn end, so neither qualifies. → rewritten

## Review coverage (from each expert's transcript)

- security · review r1: read 100% of its prompt · 5/26 tool calls
- correctness · review r1: read 100% of its prompt · 15/26 tool calls
- correctness · review r2: read 100% of its prompt · 4/25 tool calls
- security · review r1: read 100% of its prompt · 2/25 tool calls
- correctness · review r1: read 100% of its prompt · 6/25 tool calls
- correctness · review r2: read 100% of its prompt · 6/25 tool calls

Full machine-readable audit is stored with this run.

## Tests (reported by the agent, not rerun by the pipeline; review experts read these reports)

- build · swarmai @ 53076f9ac554: 4 pass, 0 fail, 0 not run
- test · swarmai @ 2b548f4ee1a2: 14 pass, 0 fail, 1 not run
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
  - lint-terms-diff: pass
  - docs-frontmatter-diff: pass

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
- – bots-inbox-bot-goal-r4wk · \* [\*] not\_run: runtime unavailable
- – bots-inbox-while-slow-m8qd · \* [\*] not\_run: runtime unavailable
- – bots-reply-survives-sources-h2tc · \* [\*] not\_run: runtime unavailable
- changed paths the targets ignore: backend/tests/test\_swarm\_out\_wake\_silent.py, desktop/src/pages/chat/components/\_\_tests\_\_/WakeLine.test.tsx


TEST · swarmai:
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_f6ffbe6f737e backend-import-smoke --run run\_f6ffbe6f → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_f6ffbe6f737e backend-problem-values --run run\_f6ffbe6f → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_f6ffbe6f737e backend-security-scan --run run\_f6ffbe6f → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_f6ffbe6f737e skills-lint --run run\_f6ffbe6f → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_f6ffbe6f737e experts-lint --run run\_f6ffbe6f → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_f6ffbe6f737e desktop-typecheck --run run\_f6ffbe6f → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_f6ffbe6f737e desktop-contract-lint --run run\_f6ffbe6f → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_f6ffbe6f737e desktop-build --run run\_f6ffbe6f → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_f6ffbe6f737e version-check --run run\_f6ffbe6f → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_f6ffbe6f737e backend-bvt --run run\_f6ffbe6f → pass
- 5 more in run_audit.json

## Not run (the agent's reason, not checked)

- swarmai · "$SWARM\_BACKEND\_BIN" py -m scripts.feature\_map replay --affected --run run\_f6ffbe6f: all 21 reached walks not run, runtime unavailable: this Elastic Worker has no replay sandbox (the swarmai-replay-imds network rule is not in force); an environment reason, not a failed walk
