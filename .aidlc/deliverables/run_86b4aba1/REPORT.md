# # 实现设计：Project Agent 由 DDD 生成（docs/design/2026-12-01-project-agent-from-ddd.md） · Audit through DELIVER

Delivered: # 实现设计：Project Agent 由 DDD 生成（docs/design/2026-12-01-project-agent-from-ddd.md） 先完整读设计文档 \`docs/design/2026-12-01-project-agent-from-ddd.md\`（r2，已经人确认方向，并过了一次零上下文前提审查）。这一单实现它的 §3–§5，按 §7 的测试验收。设计就是规格：实现. Landing checks passed (system-observed: the run's git trees and event log). Declared checks (system-observed: the exit status of the run's own Bash calls): desktop-contract-lint pass. Test results (agent-reported): read by a review expert, not rerun. Review answers (agent-reported): the experts' own words.

## Run Audit

| Dimension | Result | This run |
|---|---|---|
| Run Isolation | PASS | isolated · 1/1 repos · 0 contamination |
| Speed | N/A | 1h 19m wall · 1h 19m active · no baseline yet (0/5 runs) |
| Quality | WARN | 1/1 verification · 1 not run · 5/10 findings closed (14 reported; within 10 lines of one file they count once) (4 test-closed, confirmed by review) · 1 HIGH finding open · +1 more |
| Autonomy | PASS | 0 answers · 0 rescues · 0 required approvals (approvals are oversight, not interventions) |
| Token Cost | N/A | 1.4M comparable · 1.1M input · 312k output · 119.4M cache reads, not counted · 120.8M billed · host-session responses in the run window · no baseline yet (0/5 runs) |

Project Agent: SwarmAI · code-change · 13 checks · 7 rules · 2 watches

Knowledge: requirement recalled · 6 · design recalled · 7 · cited 2 · searched the DDD 3×

## Decisions

- D1 · what shape a policy has → policies() returns \[{text, path, line}\] (text: the whole entry, comments removed, one line); spec, pin and run contract carry the texts only. Why: the Hub needs the source, the prompts need only the words; one\_line keeps an entry from opening a prompt section (DESIGN\_SPEC, agent)
- D2 · how is\_skeleton reads identity, which lives outside the yaml → is\_skeleton(doc, project\_dir) with project\_dir required; verify\_ddd\_complete's portable fallback reads the AGENTS.md section the same way. Why: identity is a DDD read; the three users already have the Brain directory (DESIGN\_SPEC, agent)
- D3 · what an older Host's 'rules' or an older run contract's 'rules'/'watches' become → a Hive pin takes request 'policies', else 'rules'; a stored pin or run contract with 'rules' is read as policies; watches of an old contract still show to its reviewers. Why: mixed Host/Hive versions and runs created before the change must not error (design §4) (DESIGN\_SPEC, agent)
- D4 · which yaml keys retire → rules, identity, intake.handles, intake.repos, intake.placement, watches; kept: schema, intake.aliases, modes, default\_mode, gates. Why: the task's done-when lists only aliases/modes/default\_mode/gates.enforce; repos and placement are read from bindings.yaml / repo\_placement and nothing reads the copies (DESIGN\_SPEC, agent)
- D5 · whether the Hub list computes policies for every Brain → load\_project\_agent(project\_dir, policies=False) by default; only the Brain detail and the Runner Agent endpoints ask for policies. Why: the gallery calls project\_agent\_status for every Brain; a cold parse of SwarmAI's four files measured 0.19 s, cached 0.3 ms (DESIGN\_SPEC, agent)
- D6 · what limits the pin puts on policies → none beyond being non-empty strings. Why: the design sets no size limit and no truncation (R23); the old 50x2000 limits were the rule command's (DESIGN\_SPEC, agent)
- D1 · how a fresh desktop SwarmAI Brain gets an identity, since it has no AGENTS.md and the shipped yaml no longer carries a summary → \_ensure\_default\_project writes AGENTS.md (only when missing) whose What this DDD is is the former shipped sentence. Why: otherwise every new install's SwarmAI Brain would be not drafted and refuse Hive tasks (BUILD report · swarmai, agent)
- D2 · intake.placement is not named in design §3 → retired with intake.repos. Why: the done-when keeps only aliases/modes/default\_mode/gates.enforce, and nothing reads it (repo\_placement computes it at dispatch) (BUILD report · swarmai, agent)
- D3 · a redraft of a definition the migration has not cleaned would drop rules through ordered() → project\_agent\_draft.apply archives them with the migration's archive\_rules first and refuses to write if that fails. Why: the person's words are never lost, with one archive writer (BUILD report · swarmai, agent)
- D4 · a desktop backend had no AGENTS.md-less fixtures concern → test fixtures now write AGENTS.md identity where they need a drafted Brain. Why: is\_skeleton now depends on the DDD identity per design (BUILD report · swarmai, agent)

## Findings

Considered and not taken:

- A2 · Keep the knowledge fields in project-agent.yaml and have CDF write them. Not taken: a second writer of DDD knowledge in another file, which the design rejects (CDF writes only the DDD; the yaml holds no knowledge)
- A3 · Put policies into project\_agent.revision so the Hive recomputes them from its Brain copy. Not taken: every CDF write to the DDD would invalidate specs, block frozen child dispatches and make older Hives refuse tasks (design §6)

Requirements analysis:

- missing\_edge (R1.1): a fresh Brain's AGENTS.md carries the template's generic 'What this DDD is' paragraph, so identity() is non-empty and is\_skeleton is false from creation; the design accepts this (code-change still needs a check) → confirmed
- missing\_edge (R7.1): shipped runner.yaml / swarmai.yaml carry identity.summary and handles; if kept, seed and migration would rewrite each other on every start → rewritten
- missing\_edge (R2.1): ingestion.db missing or unreadable: policies() returns \[\] (nothing is a policy without a record), never raises → rewritten
- missing\_edge (R4.3): policy entries can be longer than the old 2000-char rule limit; the pin keeps them whole (no cap, R23) but bounds the count and total size only against a malformed request → rewritten

## Review coverage (from each expert's transcript)

- security · review r1: read 48% of its prompt · 23/29 tool calls
- correctness · review r1: read 67% of its prompt · 28/29 tool calls
- security · review r2: read 100% of its prompt · 4/25 tool calls
- correctness · review r2: read 100% of its prompt · 9/25 tool calls
- security · review r1: read 100% of its prompt · 6/25 tool calls
- correctness · review r1: read 100% of its prompt · 7/25 tool calls
- correctness · review r2: read 100% of its prompt · 7/25 tool calls
- security · review r2: read 100% of its prompt · 9/25 tool calls
- security · review r1: read 100% of its prompt · 4/25 tool calls
- correctness · review r1: read 100% of its prompt · 7/25 tool calls
- security · review r2: read 100% of its prompt · 7/25 tool calls

Full machine-readable audit is stored with this run.

## Tests (reported by the agent, not rerun by the pipeline; review experts read these reports)

- build · swarmai @ 911cdfbeef06: 10 pass, 0 fail, 0 not run
- test · swarmai @ 9f5fda124e65: 15 pass, 0 fail, 1 not run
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
- changed paths under no target: docs/design/2026-11-09-project-agent-contract.md, docs/design/2026-11-27-bots.md, docs/design/2026-12-01-project-agent-from-ddd.md
- changed paths the targets ignore: backend/tests/cdf\_materializer\_allowlist.txt, backend/tests/test\_backend\_exe\_name.py, backend/tests/test\_knowledge\_withdraw.py, backend/tests/test\_pipeline\_agent\_mode.py, backend/tests/test\_project\_agent.py, backend/tests/test\_project\_agent\_delivery.py, backend/tests/test\_project\_agent\_draft.py, backend/tests/test\_project\_agent\_from\_ddd.py, backend/tests/test\_project\_agent\_rules.py, backend/tests/test\_project\_agent\_standard.py


TEST · swarmai:
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_86b4aba1b28e backend-import-smoke --run run\_86b4aba1 → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_86b4aba1b28e backend-problem-values --run run\_86b4aba1 → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_86b4aba1b28e backend-security-scan --run run\_86b4aba1 → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_86b4aba1b28e skills-lint --run run\_86b4aba1 → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_86b4aba1b28e experts-lint --run run\_86b4aba1 → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_86b4aba1b28e desktop-typecheck --run run\_86b4aba1 → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_86b4aba1b28e desktop-contract-lint --run run\_86b4aba1 → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_86b4aba1b28e desktop-build --run run\_86b4aba1 → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_86b4aba1b28e version-check --run run\_86b4aba1 → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.task\_checks run so\_86b4aba1b28e backend-bvt --run run\_86b4aba1 → pass
- 6 more in run_audit.json

## Not run (the agent's reason, not checked)

- swarmai · "$SWARM\_BACKEND\_BIN" py -m scripts.feature\_map replay --affected --run run\_86b4aba1: all 18 reached walks not run: runtime unavailable on this Hive (swarmai-replay-imds.service is not active, so swarm-replay cannot be kept off the instance metadata service)
