---
title: rules-and-mechanisms-inventory
created: 2026-12-16
updated: 2026-12-16
project: SwarmAI
status: inventory (input to docs/design/2026-12-16-swarmai-cleanup-decisions.md)
---

# SwarmAI cleanup inventory — area: rules and mechanisms

Scope: every hook `backend/core/hook_builder.py` and `backend/core/runtime_hooks.py` register (except `dangerous_command_gate`), and every guard, gate, validator, budget, cap, timeout, retry, cooldown, counter and mode in `backend/core`, `backend/jobs`, the pipeline protocol (`backend/core/run_protocol`) and the pipeline skills (`s_autonomous-pipeline`, `s_expert-review`).
Repository: swarmai at `52940270fd` (read-only). Nothing was changed and no test was run. This document is the candidate list a later run deletes from.

Paths are relative to `backend/` unless they start with `desktop/`, `docs/`, `hive/` or `Projects/`. "Brain `xxxxxxxx`" is a unit id in the SwarmAI Brain (`Projects/SwarmAI/`), readable with `"$SWARM_BACKEND_BIN" cognition get --project SwarmAI <id>`.

## Summary

| Criterion | Candidates | Approx. production lines deleted or changed | Largest items |
|---|---:|---:|---|
| **D1 dead** (no caller or reader outside its own tests) | 70 | ~5,010 | cultivation event path (~950), knowledge_graph + recall graph leg (~470), SubagentStop marker files (~370), pre_tool_logger + SEL (~330), CompactionGuard Layer 2 (~290) |
| **D2 constant** (a setting or flag no code path or UI changes) | 24 | ~1,030 | desktop prewarm pool (~248), `pipeline_clean_build` (~230), psutil-absent fallbacks (~150) |
| **D3 duplicate** (two mechanisms for one job) | 30 | ~2,670 | self-heal path (~600), post-compaction activity enrichment + ObservationRing (~525), recovery checkpoint (~330), session↔run `.map` file (~255) |
| **D4 self-made rule** (a check, cap, budget, timeout or mode no product rule or the person asked for, or one that blocks where the rules say not to) | 50 | ~2,930 | `session_link_gate` (~750), worktree_write_gate "other repo → new run" + in-place markers (~650), aim.json distribution ceiling (~170), adversarial_meta (~133), resume-context text cuts (~120) |
| **Total** | **174** | **~11,600** | plus several thousand test lines that go with them |

The line counts are estimates from line ranges (`sed -n`, `wc -l`). They cover production code and shipped text (skills, docs that describe behaviour), not tests. D4 counts include lines that change rather than disappear.

**What the gate log says (2026-10-20..2026-12-16, upper bounds):**

| Gate | Denies | Verdict |
|---|---:|---|
| run_owner_gate | 127 | KEEP: integrity of a run the user started. Three dead pieces go (D1-34w). False deny seen in samples: `<mutation> --help` is refused for lacking `--project` (5 of 14 sampled denies; see Bugs). The bare `pipeline-v1 --help` denies predate `_help_only` and are fixed |
| background_command_guard | 71 | KEEP: SOUL P7 names it ("the session itself"); the allowlist is the way through. Precision bug: a quoted word "nohup" in a read-only command was denied |
| worktree_write_gate | 60 | SPLIT: rules 1–3 KEEP; the "other repo → create a new run" rule is D4-02; rule-3 "strict everywhere" is D4-25v; dead parts are D1-34g. Bug: the hard-link check denies every directory (`st_nlink > 1`), 4 of 35 sampled denies |
| expert_budget_gate | 60 | D4-06, needs the person (recorded decisions behind it) |
| pipeline_test_gate | 47 | already removed; leftovers are D1-25 |
| bash_syntax_guard | 45 | KEEP: P7 "the session itself" (a parse-incomplete command hangs on stdin) |
| audit_marker_write_gate | 21 | KEEP: protects every run's event log under `state/pipeline_agent_audit`; its "review markers" justification text goes with D1-03 |
| image_read_dedup_guard | 19 | KEEP: P7 names it; the 2026-10-24 design said to delete it if it stayed at 0, and it did not |
| session_link_gate | 12 | D4-01 |
| ship_gate | 12 | KEEP: off-machine push behind the person's grant; `ship now` is the way through |
| disk_scan_guard | 7 | KEEP: a scan of `/` or `~` runs for minutes and raises macOS privacy prompts; fail-open, forceable |
| governance_file_gate | 4 | KEEP (the approval redesign keeps it); its Tier-2 "statutory" reminder is D4-12 |
| unattended_bash_gate | 4 | KEEP: nobody watches, off-machine data |
| pytest_command_guard | 3 | already removed; leftovers are D1-25 |
| active_run_commit_gate | 3 | KEEP; its inner timeouts are D2-15 and its wrapper `compose_gates` is D3-14 |
| unattended_tool_scope_gate | 2 | KEEP |
| review_round_gate | 1 | already removed; leftovers are D1-25 |
| adversarial_commit_gate | 1 | already removed; its marker chain is D1-03 |

## How the evidence was gathered

- **No code graph.** `"$SWARM_BACKEND_BIN" py -m core.code_intel.impact <file> --project SwarmAI` answers "no code graph" on this machine. So every caller and reader claim is from `grep -rn --exclude-dir=node_modules --exclude-dir=.git` over `backend/` (core, routers, scripts, skills, jobs, hooks, channels, apps, templates, tests), `desktop/src`, `desktop/resources`, `hive/` and `docs/`. Each "0 callers" claim was checked twice: by the symbol and by its string name (dict keys, `getattr`, config keys, env vars, gate_force names, frontend JSON keys).
- **Spot-checked by hand in this session:** the session_link_gate registration and its no-bypass text; `enable_tool_logging` defaulting to False (`core/agent_defaults.py:184`); `repo_for_write`'s single caller (`core/worktree_write_gate.py:138`); no reader of the SubagentStop `.marker` files; `_stop_info` only written and popped; `ObservationRing.snapshot` returning dicts while the reader uses `getattr`; the job circuit breaker (`jobs/scheduler.py:423-452`); the 90-day TTL (`database/sqlite.py:676`); `pipeline_clean_build` not in `DEFAULT_CONFIG`; the Gate-0 verdict branch (`core/run_protocol/engine.py:1460-1469`); the ToDo auto-confirm sweep (`core/lifecycle_manager.py:1444-1468`); no frontend reader of `compactionGuard`; the agent-job timeout defaults; the expert caps; no writer of the knowledge graph; no reader of the SEL file; `skill_guard`'s only import; the cultivation consumer logging only. All held. The rest comes from seven read-only investigators working to one evidence standard, and each "0 callers" in their reports is double-grepped.
- **Deny samples:** the person's gate log is not on this machine. Where a candidate cites individual denies, they come from this Hive's own `~/.swarm-ai/logs/gate_decisions.jsonl` (about 110 rows, 2026-11-24..12-15).
- **Rules judged against:** `backend/context/SOUL.md` P4 (timeouts only for a genuine hang; recovery hides the root), P5 (the OS disposes deterministically; reviewers find, they do not decide; a counter ends the rounds, not the work), P6 (a cap is a smoke alarm, not a wall), P7 (a gate only when every user benefits and normal work keeps a way through; never blocks native coding, testing or committing; never branches on one repo, machine or language), P10 (no handing back decisions the agent can make); `AGENT.md` R1/R2 (native by default, review chosen by the agent), R22/R23 (no unit cut; memory injected whole); `SELF.md` and `SWARMAI.md` (CDF checks facts only, no daily write budget, nothing decays, no human-review queue); `docs/design/2026-10-24-swarmai-usable-by-anyone.md` §1 P3 and §3.4 (the person's gate decisions) as precedent.
- **Out of scope and not listed:** `dangerous_command_gate` and its rules, `core/permission_manager.py`, `core/bot_change_gate.py`, `core/bots/policy.py`, `core/bots/ladder.py`, `core/bots/chat_change.py`, the frontend permission card. Mechanisms that `docs/design/2026-12-16-approval-model-redesign.md` is rewriting are listed under "Deferred" at the end, not as candidates.
- **Stored data rule for every candidate:** stored user data (config.json keys, DB columns, state files, run logs, Brain entries) is never deleted. Readers ignore old keys; parsers keep accepting them.

---

## D1 — dead (no caller or reader outside its own tests)

### D1-01 · Cultivation event path and the `ddd_staleness` channel — ~950 lines
- **Where:** `core/cultivation_dispatcher.py` (359 lines, whole file); `core/ddd_orchestrator.py` (310 lines, whole file: `_CHANNEL_BUDGETS` :131-134, `_ch_ddd_staleness` :184-310, the never-written source anchor `_read_source_anchor`/`.refresh_state.json` :43-116); emitters and consumer `core/lifecycle_manager.py:128-136, 312-327, 1474-1535` (incl. `ChannelExecutor(total_budget=10.0)` :1504); `core/observation_hooks.py:19-53, 115-152` (a GIT_COMMIT event emitted on every Edit/Write); `hooks/auto_commit_hook.py:335-347`; `hooks/context_health_hook.py:707-746`; `routers/eval.py:398-403, 709` (`staleness` payload).
- **Evidence:** the only consumer logs a count (`lifecycle_manager.py:1520-1530`, read in this session: `logger.info(... %d findings)` and a warning only for CHANNEL_ERROR/TIMEOUT). No channel subscribes to SESSION_CLOSE (`ddd_orchestrator.py:139-141`). The desktop calls only `/eval/context-health/lite` (`desktop/src/components/layout/overlayQueries.ts:163`), so the `staleness` payload has no UI reader. Its one non-cultivation reader is `jobs/handlers/brain_setup_resume.py:43-44`, which borrows `get_dispatcher().loop` as the daemon loop handle.
- **Criterion:** D1, because the output has no reader beyond a log line. It is also D4: flagging DDD docs "stale" by age goes against SWARMAI.md ("nothing leaves on a timer", "never by a later re-judging pass"). The sibling `knowledge_staleness` channel was already deleted by the 2026-10-24 design (line 331). It is also P7: `observation_hooks.py:142` tests `"/swarmai/" in f`, i.e. it recognises SwarmAI's own repo.
- **Action:** delete both modules, the emitters, the observation-hook emit and the eval staleness block. Move the daemon-loop handle `brain_setup_resume` uses to a neutral home (e.g. `core/executors.py`).
- **With it:** `tests/test_cultivation_dispatcher.py` (395), `tests/test_ddd_orchestrator.py` (388), `tests/test_brain_setup_resume_inprocess.py:41,95`, `tests/test_recall_skill_ownership.py:122`, `silent_except_baseline.json:13`; `routers/eval.py` `_parse_staleness_finding`; `docs/Session-Observation-Layer-Design.md`.
- **Risk:** medium, only because of the loop-handle move. Check: `test_brain_setup_resume_inprocess.py` passes and `grep -rn "cultivation_dispatcher\|DddCultivationOrchestrator\|DDD-STALE" backend --include=*.py` finds nothing outside tests.

### D1-02 · `knowledge_graph` relation layer and the recall graph leg — ~470 lines
- **Where:** `core/knowledge_graph.py` (417 lines; includes `DEFAULT_STALE_THRESHOLD_DAYS=180`, `is_stale`, `expire_relation`); `core/session_router.py` `_graph_enrich_recall` and its two call sites (:1009-1014, :1225-1226, :1243-1288, about 55 lines) and the `graph_context` parameter of `render_recall_body`.
- **Evidence:** writers `add_relation`/`save_graph`/`touch_relation` have no caller outside the module (grep in this session: none). They were removed by `9e9f316fcf` (2026-10-30) and `a20be568b3` (2026-11-30). The only reader is the session_router leg, which on a new install returns "" at `graph_path.exists()` and on an old one reads a frozen file. Tests patch the leg to "" (`test_recall_shared_detection.py:64,96`, `test_recall_usage_after_send.py:64`).
- **Criterion:** D1. It also contradicts SELF.md ("no vector, no graph") and "nothing decays".
- **Action:** delete the module, the leg and the parameter.
- **With it:** `tests/test_knowledge_graph.py` (253), `tests/cdf_materializer_allowlist.txt:74-75`, the three test patches. An old `.context/.knowledge-graph.yaml` stays on disk, unread.
- **Risk:** low.

### D1-03 · SubagentStop audit marker files and everything that only builds them — ~370 lines
- **Where:** `core/runtime_hooks.py` marker writes inside `create_agent_tool_audit_hook` (:757-835), `_subagent_started_at` (:865-886), `_PROMPT_CAT_RE`/`_prompt_reads` (:889-975), `_HANDOUT_PATH_RE`/`_projects_root`/`_handout_attribution`/`_resolve_attribution` (:977-1061), `_REPORTED_MAX`…`_expert_answer` (:1063-1170), the comment block :468-472 and the registration comment "Gate 2 Agent Tool Audit: write marker file" (:1705).
- **Evidence:** it writes `session_<sid>_<ts>.marker` and `<run>.marker` into `state/pipeline_agent_audit/` after every sub-agent. The readers named in its comments (`pipeline_validator Check 9b`, `_session_has_subagent_evidence`, artifact_cli `_gate2_findings_errors`, the D7 expert check, the Red Team marker check) do not exist. grep of `.marker`, `reported_state`, `recheck_answers`, `attributed_by`, `prompt_reads` outside runtime_hooks finds no reader (the `markers_in` hit in `core/ingestion/flow_view.py:507` is an unrelated entry-marker function). 365 marker files sit on this Hive with no pruning.
- **Criterion:** D1, written and never read. It is the leftover of the removed `adversarial_commit_gate`.
- **Action:** delete the writes and helpers. Keep the hook as a thin SubagentStop handler that calls `hook_bridge.on_subagent_stop(...)` (:836-845, live v1 answer binding) and keep `_extract_expert_id` (used by `expert_type_gate`, `core/pipeline_expert_agent.py:105`).
- **With it:** marker tests in `tests/test_runtime_hooks.py` (:864-1185), `test_spec_audit_chain_e2e.py:41`, `test_run_protocol_runtime_bridge.py`, `test_run_session_link.py`, `test_audit_marker_write_gate.py`, `conftest.py`, `pipeline_v1_rig.py`; the audit_marker_write_gate comment and deny text "To produce a review marker, spawn the reviewer" (`core/security_hooks.py:6439-6444, 6534-6536`); `AGENTS.md:295-296`. Existing marker files are left on disk.
- **Risk:** low. Check: a v1 rig run still records `answer` events (`test_run_protocol_runtime_bridge`, `test_run_protocol_hook_bridge`).

### D1-04 · `pre_tool_logger`, `core/sel.py` and the `enable_tool_logging` field — ~330 lines
- **Where:** `core/security_hooks.py:58-119` and docstring :9; registration `core/hook_builder.py:376-381`; `core/sel.py` (255 lines); the field at `core/agent_defaults.py:184`, `core/skill_creator.py:113`, `routers/agents.py:154`, `schemas/agent.py:61,131,183`, `scripts/generate_seed_db.py:136`, `desktop/src/services/agents.ts:43`.
- **Evidence:** it logs one line per tool call and appends an always-`allow` `tool_invocation` event to `~/.swarm-ai/security_events.jsonl`. `sel.read_events` has no production caller (every `read_events` hit belongs to the run-protocol store, checked in this session). The hook is not even registered for the default agent: `agent_defaults.py:184` defaults `enable_tool_logging` to False and `desktop/resources/default-agent.json` has no such key. It runs only for skill_creator sessions and old non-default DB agent rows. Brain `1546855d` records that the post-mortem it was built for (C050) was solved from DailyActivity and DB timestamps.
- **Criterion:** D1, the durable output has no reader.
- **Action:** delete the hook, `sel.py` and the field. `gate_decisions.jsonl` stays the durable record of every deny and ask.
- **With it:** `tests/test_sel.py` (223); `tests/cdf_materializer_allowlist.txt:95`; hook-list asserts in `test_native_not_blocked.py`, `test_session_link_gate.py`; `AGENTS.md:220` (its claim "logs every tool invocation" is false today); the desktop field and its two tests. The DB column and any existing `security_events.jsonl` stay.
- **Risk:** low. The 2026-10-24 design (line 350) lists "工具日志和审计" ("tool logging and audit") among kept mechanisms, so the later run should state plainly that it was already off by default.

### D1-05 · CompactionGuard Layer 2 (post-compaction loop detection) and its frontend state — ~290 lines
- **Where:** `core/compaction_guard.py` GuardPhase :72-75, constants :102-118, Layer-2 fields :230-249, `phase`/`context_pct` :274-287, `_compute_activation_pct` :394-404, `update_context_usage` :529-579, `activate` :583-606, `_resolved`/`_pre_index`/`_detect_loop` :619-697, the ACTIVE block of `check()` :878-918, resets :1033-1071; dead pieces `_classify_tool` :291-295, `_context_tokens`, `_CONTEXT_ACTIVATION_PCT` :102 (never read; :401 hard-codes 85). Frontend: `desktop/src/types/index.ts:942-950,1047-1050`, `desktop/src/hooks/useChatStreamingLifecycle.ts:52,903-907,1511-1512,3687-3711,4773`, `desktop/src/hooks/useUnifiedTabState.ts:28,193,464,515,864`.
- **Evidence:** its only output is a SOFT_WARN SSE event (`streaming_orchestrator.py:2654-2656`). The orchestrator acts only on HARD_WARN/KILL (:2657-2683). In the frontend `compactionGuard` is declared, assigned and returned but never read by a component (grep in this session). Its own comment (:885-892) records that escalating it "made the orchestrator interrupt() the self-continuing turn". It also delays Layers 0/1 by up to 3 calls (`_grace_calls_remaining=3`, :915).
- **Criterion:** D1.
- **Action:** delete Layer 2 and the frontend state. Keep Layers 0/1, `work_summary` (minus D4-25r) and the `setLocalSending(false)` on hard_warn/kill.
- **With it:** Layer-2 parts of `test_compaction_guard*.py`, `test_compaction_live_events.py`, `test_client_io_serialization.py:247-250`; `session_unit.py:3991-4002, 5518-5519`; `streaming_orchestrator.py:1036-1040, 1066-1070`; i18n `ui.useChatStreamingLifecycle.guardEvent`; desktop `streamingTestUtils.ts`.
- **Risk:** low to medium; `tsc` proves there is no frontend reader.

### D1-06 · `scripts/bash_misuse_report.py` — ~228 lines
- **Where:** `scripts/bash_misuse_report.py` (228), `tests/test_bash_misuse_report.py` (141), `swarm_select_tests.py:331`.
- **Evidence:** nothing invokes it (no code, skill, job, CI or AGENTS.md entry). Its gate counts repeat `scripts/gate_audit.py` over `gate_decisions.jsonl` (AGENTS.md:365-369). Its pattern "Matches dangerous command pattern" matches no current text.
- **Criterion:** D1 (and D3 with `gate_audit.py`, which stays).
- **Action:** delete the script and its test. `docs/metrics/bash-misuse-baseline-2026-10-21.json` is history and stays.
- **Risk:** low (manual tool).

### D1-07 · `core/skill_guard.py` and SkillRegistry's trust scan — ~185 lines
- **Where:** `core/skill_guard.py` (161); `core/skill_registry.py:152-153, 221, 224-245`.
- **Evidence:** the only import is `core/skill_registry.py:234`, inside `_scan_skill_trust`, reached only from `generate_compact_registry` ("test/debug use only", skill_registry.py:11). `SkillRegistry` is not instantiated in production. The one call passes `TrustLevel.BUILTIN`, so `allowed` is always True. `prompt_builder.py:1756` claims a "PreToolUse hook" for it; none exists.
- **Criterion:** D1.
- **Action:** delete `skill_guard.py` and the trust scan. Keep `resolve_tier` (`core/skill_manager.py:311`).
- **With it:** `tests/test_skill_guard.py` (181), `test_phase_wiring.py:14-18`, `test_e2e_review_fixes.py` `TestF6SkillGuardAtDiscovery`; the comment at `prompt_builder.py:1756`; `docs/SwarmAI-Architecture-Design.md:134,231` and other design-doc mentions.
- **Risk:** low.

### D1-08 · `jobs/estimation_learner.py` (write-only) — ~180 lines
- **Where:** `jobs/estimation_learner.py` (146); `jobs/executor.py:165-177, 993-999, 1012-1019`; `jobs/paths.py:37`; `core/backup_manager.py:117`; `scripts/verify_build.py:102`.
- **Evidence:** only `record`/`flush` are called. `predict()` has no production caller and `confidence` no reader. It was planned for the Swarm Out card's time estimate (`docs/design/2026-10-27-swarm-out.md:154`), which was never wired.
- **Criterion:** D1.
- **Action:** delete the module, the singleton, the two record calls, the paths constant and the verify_build entry. Keeping the file name in backup_manager's list is harmless.
- **With it:** `tests/test_estimation_learner.py` (152); the "for the learner" comments at `jobs/system_jobs.py:88`, `jobs/executor.py:1013`.
- **Risk:** none at run time.

### D1-09 · Old model-judge decision shapes in CDF contracts — ~175 lines
- **Where:** `core/ingestion/contracts.py:35-164` (`QualityAnswers` … `Card3bAnswer`, `Card1Answer`/`CARD1_ADAPTER`), :182-211 (`RuleAnswer`, `RetrievalHit`, `RetrievalResult`), the `UnitDecision` fields :222-228; `core/ingestion/pipeline_v2.py:311-316`.
- **Evidence:** no v2 producer sets `card1`/`card3`/`hit_judgments`/`card3b`/`rules` (every `_decision(...)` in `pipeline_v2.py:918-1135` passes only vectors/card0/destination). Only old stored rows are read, as plain JSON, by `core/ingestion/writer.py:117,409,414-416,804,830` and `jobs/handlers/brain_mistake_audit.py:481`. SELF.md: "no model second-guesses it".
- **Criterion:** D1.
- **Action:** delete the models and the six fields. The writer and brain_mistake_audit keep reading the old JSON keys and ignore them.
- **With it:** `test_cdf_contracts_v2.py`, `test_cdf_v2_reinforce.py`, `test_cdf_writer_core.py`, `test_cdf_flow_queries.py`. `CONTRACT_VERSION`/`PROMPT_VERSION` stay (`llm.py:21`).
- **Risk:** medium: a unit still `judged`/`writing` from before v2 is judged again on recovery (`writer.py:1472-1477`). Check the writer recovery tests.

### D1-10 · `s_autonomous-pipeline/scripts/spawn_budget.py` — ~152 lines
- **Where:** `skills/s_autonomous-pipeline/scripts/spawn_budget.py` (152), `scripts/__init__.py`; `tests/test_deliver_template_drift.py` (154); `bvt_manifest.txt:39`.
- **Evidence:** it calls itself "the ONE place" that checks a gate prompt states a numeric cap, "read by the orchestrator at spawn time". The orchestrator reads `gate0-skeptic.md` directly (`core/run_protocol/engine.py:1397-1404`) and never calls `load_gate`/`has_numeric_cap`. grep of those names finds only the script and the test.
- **Criterion:** D1.
- **Action:** delete the script, the empty package file, the test and its manifest entry. The prompt may keep its budget sentence as guidance.
- **Risk:** low.

### D1-11 · Recall: inert parameters, unused constants and unreachable purposes — ~111 lines
- **Where:** `allow_embed` (`core/context_recall.py:193`; `core/recall_multi.py:404,489,498,888,927,1838`), `embed_fn` (`core/recall_engine.py:60,68-74`), `additional_stores` (`recall_engine.py:46-55,88`); `VALID_ENTRY_TYPES` (`context_recall.py:37-43`); `EXTERNAL_SOURCE_SEGMENTS` (`recall_multi.py:642`); `_ddd_section_scores` (`recall_multi.py:160-180`); DDD_PURPOSES `review`/`reflect`/`chat` and `_pooled` (`recall_multi.py:1032-1050, 1251-1275, 1296-1297`).
- **Evidence:** the docstrings say "INERT" and every production caller passes False or nothing (`session_router.py:1218`, `main.py:1027`, `context_recall_cli.py:107`). The constants and the single-doc scorer are read only by tests. The only production caller of the purposes (`core/run_protocol/run_knowledge.py:108`) can pass only `requirement`/`design` (`build` raises otherwise, :57, 227-228).
- **Criterion:** D1.
- **Action:** delete.
- **With it:** `test_recall_multi.py:19-55,87-95`, `test_recall_engine.py:77-125,199`, `test_prewarm_recall.py:48`, `test_recall_ddd_purpose.py:52,192-206`; i18n `flow5Desc` mentions `allow_embed=False`.
- **Risk:** low (a missed caller raises TypeError).

### D1-12 · `ddd_bindings.describe_project_ddd_line` / `_compute_ddd_freshness` — ~98 lines
- **Where:** `core/ddd_bindings.py:935-1032`. Its own docstring says "NO production caller"; grep finds only the two definitions.
- **Action:** delete. **Risk:** low.

### D1-13 · `ingestion/standing.Standing` / `unit_standing` (the old injection-ranking input) — ~85 lines
- **Where:** `core/ingestion/standing.py:38-122` and docstring :10-11.
- **Evidence:** `unit_standing`, `Standing(` and `_standing(` have no caller anywhere. Its docstring (:41) calls it "what the injection ranking reads", but SELF.md says MEMORY/EVOLUTION are injected whole with "no budget, no score". The rest of standing.py stays (`latest_selection`, `record_selection`, `recent_run_refs`, `lesson_rows`, `unit_states`, `llm_usage_rows` have readers).
- **Action:** delete lines 38-122. **Risk:** low.

### D1-14 · Write-only counters in the session spine — ~80 lines
- **Where:** `core/session_unit.py:210-235` + :3542 (`_resume_degrade_count`, `get_/reset_resume_degrade_count`); `core/context_injector.py:1187-1229` plus 9 increments (`_resume_stats`, `get_resume_stats`, `reset_resume_stats`); `core/prompt_metrics.py:72,78` (`_Writer.dropped`).
- **Evidence:** no endpoint, UI or code reads them; only tests and comments. The WARNING/ERROR log lines at the same sites carry the signal.
- **Action:** delete the counters, keep the log lines.
- **With it:** `tests/test_context_injector_resume_stats.py` (185); counter asserts in `test_resume_not_found_fallback.py`.
- **Risk:** low.

### D1-15 · `prompt_builder.compute_watchdog_timeout` and `merge_user_local_mcp_servers` — ~75 lines
- **Where:** `core/prompt_builder.py:826-830, 1188-1240` and doc :26; `:1084-1099` and doc :22 (self-declared "DEPRECATED … no-op").
- **Evidence:** called only by themselves, a docstring (`mcp_config_loader.py:4`) and `tests/test_prompt_builder_properties.py`. If the watchdog formula were wired it would be a P4 violation (a 600 s cap on a slow turn).
- **Action:** delete both. **With it:** `TestWatchdogTimeoutFormula`, `TestMCPServerMerge`; reword `mcp_config_loader.py:4`. **Risk:** low.

### D1-16 · Registered pipeline checks that nothing evaluates — ~65 lines
- **Where:** `core/run_protocol/checks.py` registry entries DS-3 (:135), RV-1b (:145), RV-1c (:146), DC-1 (:147), FX-1 (:154), TS-3 (:165), RF-5 (:177); evaluator branches :545-555, 580-596, 611-614, 615-629, 666-667; exemption branch :200-201; the "recorded only" line in `review.py:1205-1211`; the DS-3 issue id in `schemas.py:659-671`.
- **Evidence:** all have effect `""`, so `stage_checks`/`land_checks`/`audit_checks` (:211-299) never select them. Every `evaluate()` call site (`landing.py:35`, `engine.py:2795/3285/3994/4562/4644`, `documents.py:541`, `next_step.py:56/386`) takes ids from those three rosters. DS-3 issues are raised and discarded (`documents.py:31-37`); DC-1's real validation runs at `decision-request`.
- **Action:** delete the entries and branches. Stage rosters are unchanged, so `ROSTER_VERSION` needs no bump.
- **With it:** `test_run_protocol_checks.py`, `fixtures/pipeline_v1_trivial_profile.json`, `test_pipeline_v1_direct_profile.py`, `test_run_protocol_lifecycle.py`, `test_run_evidence_findings_decisions.py`; `stages/plan.md:5` ("DS-3 blocks nothing"), `stages/reflect.md:5` ("RF-5 is recorded only").
- **Risk:** low. Check: `checks.coverage_errors()` stays empty and `test_pipeline_v1_roster_versions` passes.

### D1-17 · Small dead items in the session spine — ~65 lines
- **Where and evidence:**
  - `SessionUnit.STREAMING_TIMEOUT_SECONDS` (`session_unit.py:2220`): nothing reads the unit's attribute (lifecycle has its own).
  - `_last_error_type` (`session_unit.py:1122`): written at `retry_manager.py:475`, never read.
  - `SessionUnit._inject_abandon_continuation` stub (`session_unit.py:3739-3747`): RetryManager calls its own at `retry_manager.py:578`.
  - Duplicate unused imports in `RetryManager._retry_with_resume` (`retry_manager.py:403-415`).
  - `ContextFileSpec.truncate_from` and the `TOKEN_CAP_PER_DAILY_FILE` alias (`context_directory_loader.py:151-153, 315, 332, 352-390, 1171-1183`): the direction metadata of a truncator deleted 2026-08-14; every consumer discards it.
  - No-op caps in the resume collectors (`context_injector.py:967, 992-999, 607`): `max_turns=500` never binds, the legacy `size_limit` arm never runs, `text[:300]` follows a `len > 300` skip.
  - `ResourceMonitor._HEADROOM_MB` (`resource_monitor.py:240`); the `daemon_guard ancestry-check` subcommand (`daemon_guard.py:31,356,361-363` and its copy in `desktop/resources/daemon/`); `os.environ.setdefault("BASH_DEFAULT_TIMEOUT_MS", "120000")` (`claude_environment.py:337-344`), which writes the CLI's own default.
  - D2 inside: `CooldownThresholdPolicy(cooldown_s=0.0)` default (`session_healing.py:555-561`), the only caller passes 180.
- **Action:** delete each. **With it:** repoint `test_session_unit_recovery_paths.py:428-478`; `test_context_directory_loader.py:10,23,522-532`; the daemon_guard drift test `test_backend_daemon.py:239-244`. Fix stale text in `session_health_probe.py:13,36,52` (names a non-existent `_tool_hang_probe`).
- **Risk:** low.

### D1-18 · `run_protocol/reflect_library.py` write side — ~60 lines
- **Where:** `core/run_protocol/reflect_library.py:51-66` (`_dir_fd`), 94-104 (`file_for`), 129-134 (`_fresh`), 137-166 (`_insert`), 168-171 (`write`, "Retired compatibility API", returns None).
- **Evidence:** REFLECT now goes to CDF. Only `find`, `LESSONS` and `PENDING` are read (`repo_guidance.py:197,236`; `run_knowledge.py:145-152`). The five symbols have no production caller.
- **Action:** delete; `test_repo_guidance_lessons.py:54-61` writes its fixture file directly. **Risk:** low.

### D1-19 · `core/eval_hooks.py` and `EvalService.get_affected_cases` — ~58 lines
- **Where:** `core/eval_hooks.py` (30, whole file); `core/eval_service.py:1130-1157`.
- **Evidence:** `eval_hooks`/`post_run_promotion` are imported nowhere, tests included. `get_affected_cases` served the removed per-edit eval hook (tombstone at `runtime_hooks.py:1701-1703`); only tests call it.
- **Action:** delete both. Keep the `affected_by` case field (stored golden cases).
- **With it:** its cases in `test_eval_crud.py`, `test_eval_hooks.py`; the comment at `scripts/eval_runner.py:2165-2175`.
- **Risk:** none.

### D1-20 · `session_unit._OOM_PATTERNS` / `_is_oom_signal` — ~58 lines
- **Where:** `core/session_unit.py:536-593`.
- **Evidence:** no production caller; retry classification uses `session_utils.classify_failure` (`retry_manager.py:470`, `session_unit.py:3586`), which holds the same strings.
- **Action:** delete. **With it:** `tests/test_oom_detection.py`. **Risk:** low.

### D1-21 · `ddd_entry_lifecycle.route_lesson_type` / `_KEEP_TYPES` / `_DECLARED_TYPE_RE` — ~52 lines
- **Where:** `core/ddd_entry_lifecycle.py:143-146, 826-874`. It auto-routed MEMORY lessons "decay-reclaimable"; no production caller.
- **Action:** delete. Keep `MEMORY_TYPE_TO_SECTION` (`writer.py:257`, `contracts_v2.py:631`). **With it:** `tests/test_run2_type_wiring.py` (144). **Risk:** low.

### D1-22 · `library_mounts` mount-ownership helpers — ~51 lines
- **Where:** `core/library_mounts.py:651-675, 837-866` (`is_registered`, `_norm_path`, `mount_path_is_registered`, `is_mount_indexable`). No production caller; the `is_registered` hits in `bots/inputs.py` and `run_worktree.py` are unrelated methods.
- **Action:** delete. **With it:** `tests/test_mount_ownership.py` (83). **Risk:** low.

### D1-23 · `escalation.TRIGGER_TYPES` — ~51 lines
- **Where:** `core/escalation.py:55-105` and the docstring at :211.
- **Evidence:** nothing validates a trigger against it, and no SKILL.md has `escalation_triggers`. It also lists `COST_THRESHOLD` and `RESOURCE_CONTENTION`, cost-cap and concurrency-cap escalations that nothing raises.
- **Action:** delete; `trigger` stays a free string. **Risk:** none.

### D1-24 · `s_autonomous-pipeline/OPERATIONAL_PATTERNS.md` — ~49 lines
- **Evidence:** it says "REVIEW checks these" (OP1-OP8), but no stage card, INSTRUCTIONS, engine prompt or expert prompt names it. The 2026-10-24 design (line 497) already noted "这个文件没有被任何代码读取" ("no code reads this file"). Every example is SwarmAI's own Hive (P7).
- **Action:** delete. **With it:** stale mentions in `docs/Autonomous-Pipeline-Design.md:69,524,804`. **Risk:** low.

### D1-25 · Leftovers of the removed gates (pytest_command_guard, adversarial_commit_gate, pipeline_test_gate, review_round_gate, direct_commit_gate, inclusive_term_guard, design_lint_guard) — ~46 lines
- **Where:**
  - `core/security_hooks.py:3865-3872`: a "pytest command recognition" section header with no code under it.
  - `security_hooks.py:3876-3881`: adversarial_commit_gate history (keep one line explaining `_AGENT_AUDIT_DIR`).
  - `security_hooks.py:5028-5030, 5042-5060`: pipeline_test_gate history and an "ACCEPTED RESIDUAL" block about test-command recognition.
  - `security_hooks.py:6426-6427`: **deny text the agent sees** says "so the pipeline test gate and the direct-commit gate stop applying to it". Both are gone. This goes with D4-01, or gets fixed if that gate stays.
  - `security_hooks.py:6441-6443`: the audit gate comment cites readers that do not exist.
  - `hook_builder.py:332`: the admission docstring gives "adversarial-review before commit" as an example of a universal hook, which contradicts SOUL P7.
  - `hook_builder.py:477-478, 551-553`: tombstone comments.
  - `core/executors.py:94-95`: the "gate" pool comment names the review-round and pipeline-test gates.
  - `scripts/pytest-full-suite-guard.sh:8-9`: claims "The wall-clock cap is checked by the backend's pytest_command_guard".
- **Tests that only serve removed names:** `test_native_not_blocked.py:22-23,113-118` (REMOVED list), `test_context_templates_native_default.py:26`, `test_lint_terms.py:92`, `test_pipeline_v1_cutover.py:44`, `test_gate_decision_log.py:111,164-173` (uses removed names as force names), comments in `conftest.py:931,998`, `test_security_hooks.py:846`, `test_hook_builder.py:641`; history sentences in `AGENTS.md:228-232, 285-287`.
- **Evidence:** `grep -rn` of each name over backend, hive, scripts and desktop finds only these comments, texts and tests; no definition or registration exists.
- **Action:** delete the comments and stale sentences and fix the deny text. Drop the absence-only tests; keep `test_native_not_blocked`'s live checks. Swap the removed names in `test_gate_decision_log` for existing gate names.
- **Risk:** low (comments, text, tests). `docs/design/*` are history and stay.

### D1-26 · `swarm_out.pick_hive` — ~45 lines
- **Where:** `core/swarm_out.py:1057-1101`. Its docstring says "Not on the dispatch path … kept with its tests until they move"; `core/carriers/placement.place` does the job (with the elastic and cold tiers it lacks).
- **Evidence:** no production caller (grep plus a def-reference scan of the seven swarm_out files).
- **Action:** delete; keep `placement.place`. **With it:** port or delete the test blocks in `test_swarm_out_card.py:39-79`, `test_zero_touch.py:194-200`, `test_swarm_out_start_then_dispatch.py:243-250`, `test_swarm_run_children.py:355-362` (check the placement tests cover "waiting run counts as busy", "held by name", "capable only"); reword the comments at `desktop/src/pages/chat/components/DispatchCard.tsx:67` and `desktop/src/types/index.ts:516`. **Risk:** low.

### D1-27 · `ddd_entry_lifecycle._ENTRY_RE_PROSE` / `include_prose` — ~45 lines
- **Where:** `core/ddd_entry_lifecycle.py:167-208, 712, 729`. No production caller opts in (its own comment at :175).
- **Action:** delete; `_match_entry_line` becomes `_ENTRY_RE.match`. **With it:** `test_ddd_entry_lifecycle.py:131-201`. **Risk:** low.

### D1-28 · `core/inbox/caller.py` `check_caller` / `find_peer_pid` / `_tcp_connections` — ~45 lines
- **Where:** `core/inbox/caller.py:59-118` and the docstring "Public:" line :20. Superseded by `core/caller_claim.py` (`find_peer_pids`, `check_claim`); `grep -rn check_caller backend/routers` finds nothing.
- **Action:** delete the three functions; keep the helpers `caller_claim` imports. **With it:** `tests/test_inbox_caller.py` (trim), `test_caller_claim.py:112-113`, the stale text at `core/inbox/slack_button.py:4-5`. **Risk:** low.

### D1-29 · `core/inbox/feeds/web_search.py` (stub that returns nothing) — ~42 lines
- **Where:** the whole file; registration `core/inbox/feeds/__init__.py:27,37`; offered as a feed type in `desktop/src/components/inbox/FeedEditor.tsx:347`.
- **Evidence:** `fetch_web_search` returns `[]` on every path; `jobs/models.py:76-80` says so itself ("UNIMPLEMENTED").
- **Action:** delete the file, the adapter entry and the editor option. Keep `FeedType.WEB_SEARCH` (or skip unknown types) so a stored config.yaml entry still parses.
- **Risk:** low; check `sources/feeds.py:145` and `test_member_key_covers_every_feed_type`.

### D1-30 · `project_agent_migrate` confirm-trace cleanup — ~40 lines (conditional)
- **Where:** `core/project_agent_migrate.py:49, 57-66, 190-192, 205-229, 247-248`, run on every workspace start (`core/swarm_workspace_manager.py:1244-1250`).
- **Evidence:** it removes traces of a confirmation step retired on 2026-11-01. This workspace is clean and its backup shows the migration ran. **The person's own workspace was not readable here.**
- **Action:** delete only if, on the person's machine, `find Projects Knowledge/Library -maxdepth 2 -name .project-agent-check.json` and `grep -l "takes effect only once" Projects/*/AGENTS.md` both return nothing.
- **With it:** `test_zero_touch.py:243-275,442,512`, `test_project_agent_v2.py:169`. **Risk:** cosmetic (nothing reads the old file).

### D1-31 · Dead pipeline CLI flags and contract fields — ~40 lines
- **Where and evidence:** `create --transcript-id` (`core/run_protocol/cli_commands.py:149,374`, 0 callers incl. tests); `run-land --request-id` (`cli_commands.py:222,615`, `engine.py:2292-2295`, 0 callers); the `stage-complete --expect-stage` CLI flag (`cli_commands.py:246-247,552`, only `test_pipeline_v1_handoff.py:142`; keep the engine parameter used by `scripts/probe_pipeline.py:100`); `child wait` and `WATCH_TIMEOUT_S` (`core/run_protocol/child_cli.py:46,406-415,439-440,507-508`, 0 callers, and `build.md:19` tells the agent to end the turn instead); `child stop` (`child_cli.py:375-376,441`, tests only); contract `"stage_attempt_cap": 3` (`engine.py:633`, never read; lifecycle hard-codes 3); `pipeline_command` `--stage`/`--status` (`core/pipeline_command.py:34,89-90,96-97`, v0 options); SKILL.md frontmatter `pipeline_version` (no reader).
- **Action:** delete each. Old contracts keep the stored field. **Risk:** low (an agent that learned a flag from `--help` gets an argparse error).

### D1-32 · The `queued` SSE event and stale spine docstrings — ~35 lines
- **Where:** `core/session_router.py:5370-5395` (`yield {"type":"queued", …, "estimatedWaitMs"}`), `:2609` (`_queue`), tombstone :6877-6878; stale numbers in docstrings `session_router.py:3431,3502`, `lifecycle_manager.py:4, 871-873, 1271-1273`.
- **Evidence:** the desktop has no `queued` event handler; Brain `2679b31e` already records "the backend `queued` SSE event has no frontend consumer". The QUEUE_TIMEOUT error event stays.
- **Action:** delete. **Risk:** low.

### D1-33 · Retired `ship_change` hold release and `confirmed_ship_tables` notes — ~30 lines (conditional)
- **Where:** `core/ship_ledger.py:829-839, 851-853, 724-732`, docstrings :68, :83, :668-670; `core/ship_engine.py:44-48`; `core/ship_policy.py:50-52`.
- **Evidence:** the floor that raised `ship_change` holds was removed 2026-12-02 (ship-loop r7, after the person asked 「为什么还得need you 确认」, "why does this still need me to confirm"), and every refresh since then releases what remains. `confirmed_ship_tables` has no code reader.
- **Action:** delete after `grep -l ship_change <app data>/state/ship/*.json` on the person's machine returns nothing. A leftover hold is cosmetic (floor 4 ships past non-owner holds).
- **With it:** `test_ship_engine.py:505-557`, `test_ship_policy.py:100-115`. **Risk:** low.

### D1-34 · Small dead items (each under 30 lines) — ~421 lines

| Id | Item | Where | Evidence | Action / with it | ~lines |
|---|---|---|---|---|---:|
| D1-34a | `ddd_packager` import fallback | `core/ddd_packager.py:52-80` | lines 37-46 import backend modules unconditionally, so the `except` can never run; duplicates `ddd_skill_registry.py:55-63` | delete; import `_is_enablement` | 27 |
| D1-34b | `_run_activity_time`, `_SOURCE_REPO_ROOT` | `core/security_hooks.py:5078-5092, 5064-5069` | replaced by `_signed_activity_time`; the root has one test reader (`test_gate_suggestions.py:32`) | delete; fix the :5115 docstring | 21 |
| D1-34c | Stop hook `stop_capture` (`_stop_info`) | `core/hook_builder.py:948-962`; `core/retry_manager.py:641` | written and popped, never read (grep in this session) | delete; `test_failure_classification.py:373-400`, `test_native_not_blocked.py:68` | 16 |
| D1-34d | `ToDoManager._check_workspace_not_archived` | `core/todo_manager.py:94-107, 131-132`; comment `task_manager.py:144` | body is `pass`; one call | delete method, call, comment | 16 |
| D1-34e | `core/pipeline_profiles.py` | whole file | no production reader; `SKILL.md:42` points at it | delete; point SKILL.md and `test_pipeline_run_checklist.py` at `run_protocol/lifecycle.PROFILE_STAGES`; delete `test_pipeline_profiles.py` | 16 |
| D1-34f | `task_version`/`todo_version` remnants | `core/task_manager.py:3-5,201,217-218,559,574-576`; `core/todo_manager.py:8-10,176,360,448,471` | comments describe a counter that does not exist; `if result: pass` | delete text and empty `if` | 15 |
| D1-34g | worktree_write_gate rule-4 dead parts | `core/worktree_write_gate.py:250-255, 350-359, 609, 635-636, 675-678` | `_NoRun.run` never read; the file branch of `_no_run_verdict` is unreachable because `_file_verdict` already denies (:221-224); the per-call run scan only fills the unread field | delete; `test_native_not_blocked.py:146,155` | 15 |
| D1-34h | Hosted Bot `failing` flag and `hosted._streak` | `core/bots/hosting.py:25-26,113`; `core/bots/hosted.py:11,153-155,164,346-354,381-384` | the Hive never reads a hosted status's params; the Host computes failure from its own ledger | delete; keep accepting `failing` from an older Host; `test_bots_hosting.py:348-366` | 15 |
| D1-34i | `DECISION_PATTERNS_STRICT`, `LESSON_PATTERNS` | `core/extraction_patterns.py:14-15,21-23,39-44,56-61` | detectors of the deleted "stage 2" distillation; tests only | delete; `test_summarization.py` cases | 15 |
| D1-34j | JWT settings, `rate_limit_per_minute`, `database_type` | `config_settings.py:56-57,65-69,83-84,102-103`; `main.py:1073`; `desktop_main.py:566-567`; `dev.sh:136`; `scripts/verify_build.py:299`; `.env.example` | no JWT is signed or verified anywhere; the rate field has no reader (the channel column of that name is separate); `database_type` is always "sqlite" and only logged | delete. **Startup risk:** pydantic-settings refuses unknown keys in an env file by default and `config_settings.py:13-14` records one making every command fail, so remove the lines from dev `.env` files in the same change or set `extra="ignore"` | 15 |
| D1-34k | governance_miner `threshold`, `DEFAULT_TARGET`/`.target`/`.count_source`, duplicate `"target"` key | `core/evolution/governance_miner.py:65,127-137,157-158,168,174-175,208,297,309` | `threshold` never passed; `"target"` at :168 overwritten at :174; no reader of `target`/`count_source` (D2/D1) | delete; keep the 3× evidence constant (SELF.md); `test_governance_miner.py:179` | 15 |
| D1-34l | `run_lock.is_held`, `acquire_for_process` | `core/run_lock.py:95-98,125-131` | only `test_run_worktree.py:675-682` | delete | 14 |
| D1-34m | `evolution` config block | `core/app_config_manager.py:174-187`; doc table `skills/s_self-evolution/SKILL.md:64-72` | 12 knobs incl. a "Kill switch"; no sub-key is read anywhere | delete the defaults entry; delete or rewrite the SKILL.md "Config" table | 14 |
| D1-34n | `EVOLUTION_EVERGREEN_SECTIONS`, `ReclaimReport.kept_protected` | `core/ddd_entry_lifecycle.py:63-75, 427` | decay leftovers, 0 readers | delete | 14 |
| D1-34o | `ingestion_quota` table and "budget today" line | `core/ingestion/api.py:116-124`; `core/ingestion/status.py:210-212,240` | the deleted daily write quota (SELF.md "no daily write budget"); no writer, so it always prints "none used" | delete the CREATE and the line; `test_cdf_launch_cognition.py:34-49` | 13 |
| D1-34p | Legacy monthly counters in SchedulerState | `jobs/models.py:202-204`; `jobs/executor.py:1172-1180`; `jobs/scheduler.py:671` | `monthly_tokens_used` is only reset to 0 and printed; the budget was removed (usage-accounting §11c) | delete; `test_jobs.py:32,51-56`, `test_executor_ram_gate.py:27` | 12 |
| D1-34q | `trending.cancel_trending` | `core/inbox/feeds/trending.py:36-45,67,71-73,124-129` | never called; `_cancel` is only cleared, so its `break` branches cannot run | delete; plain sleep | 12 |
| D1-34r | Stale text of the old Bot stop rule and of removed cost caps | `core/bots/review.py:267-270,290-293`; `core/bots/executor.py:374-375,383`; `skills/s_job-manager/INSTRUCTIONS.md:51,94,168` (teaches `max_budget_usd` and "$5.00 per run", a field that is ignored); `jobs/executor.py:225,2068`; `jobs/system_jobs.py:37`; `docs/Goal-Loop-Design.md:155` | describe mechanisms that no longer exist (the person's decision 8c547bf7: failing Bots keep waking) | rewrite or delete; mark Brain units 719dea33 and d89aa743 superseded through the Brain path | 12 |
| D1-34s | `common.extract_and_enqueue(unit_filter=)` | `core/ingestion/sources/common.py:37,49-58` | 0 callers incl. tests | delete | 11 |
| D1-34t | `enable_safety_checks`, `enable_file_access_control` agent fields | `schemas/agent.py:62-63,106`; `routers/agents.py:155-156`; `core/skill_creator.py:114`; `scripts/generate_seed_db.py:137-138` | written, never read by any hook, builder or frontend | delete from schemas and writers; DB columns stay | 10 |
| D1-34u | `JobSafety(timeout_seconds=…)` on in-process system jobs | `jobs/system_jobs.py:101,117,131,145,161,177,193,207` | the comment at :86-88 says the value does not bound an in-process handler; read only for agent_task/script (`executor.py:912,1064`) | drop the argument there | 10 |
| D1-34v | gate_force `UNFORCEABLE` and the inert `run_amend_gate` group member | `core/gate_force.py:7,11-12,18,35,39,59-61` | no gate calls `force_enabled("session_link_gate")` and `run_amend_gate` has no force check, so both entries do nothing; contradicts `hook_builder.py:478` and `AGENTS.md:372-373` | delete (adding a force check would be new behaviour); `test_gate_decision_log.py:164-173` | 9 |
| D1-34w | run_owner_gate `_opt`, `_APPROVED_ACTIONS`, unreachable "belongs to session" deny | `core/run_owner_gate.py:96-101, 597, 361-362` | `_opt` and `_APPROVED_ACTIONS` have no reader; the deny needs a set that is empty by :85 | delete; fix the misplaced comment at :88 | 9 |
| D1-34x | `ANTHROPIC_API_KEY` stale env pop | `core/claude_environment.py:218-226` | nothing injects that variable any more (weak) | delete | 9 |
| D1-34y | SchedulerDefaults dead fields | `jobs/models.py:211-214`; seed `core/swarm_workspace_manager.py:387-390` | `max_age_hours`, `dedup_window_days`, `relevance_threshold`, `max_active_feeds` have no reader | delete; old config keys are ignored | 8 |
| D1-34z | `person_words.rules_dir` | `core/person_words.py:20-21,49-54` | its docstring says "nothing writes it any more"; test reader only | delete | 8 |
| D1-34aa | Lessons `truncated` field | `core/hive_lessons.py:105,113,133,298-307,344-350,408`; `core/swarm_out_results.py:1655`; `desktop/src/services/swarmOut.ts:486` | always False on current Hives; no UI or CLI reads it | delete; tests in `test_hive_lessons.py` | 8 |
| D1-34ab | session_checkpoint leftovers | `core/runtime_hooks.py:393,400-401,412,416-417,1691-1693` | `_session_start_ts` never read; `workspace_dir` passed only by tests; the comment wrongly says it "upserts DailyActivity" | delete; 3 test calls | 7 |
| D1-34ac | `DELIVERY_DIR`, `REFRESHER_DIR` | `core/ddd_paths.py:50-56` | 0 readers (string names also searched) | delete | 7 |
| D1-34ad | enforcement_injector "direct-mode adversarial guard (R1)" comments and a stale log list | `core/runtime_hooks.py:1273-1274, 1720-1722, 1747-1752` | the signal was removed (2026-10-24 §3.4); only the comments remain | reword | 6 |
| D1-34ae | `COEState.reports` / `.first` | `core/coe_threads.py:56-58,88-91,153-154` | test reader only | delete | 6 |
| D1-34af | Stale extract_llm comments | `core/ingestion/sources/extract_llm.py:41-43,81-82` | contradict `contracts_v2.py:88-90` ("nothing refuses a unit for its length") | delete | 5 |
| D1-34ag | `Carrier.max_run_s` | `core/carriers/base.py:8-10,228`; set in agentcore/ec2/ssh carriers | no reader; agentcore uses its module constant | delete member and attributes; test tuple asserts | 5 |
| D1-34ah | `s3_run.extract_run`; `s2_session.PAGE_SIZE` and the `WINDOW_CHARS` default | `core/ingestion/sources/s3_run.py:140-143`; `s2_session.py:29-35` | tests only | delete; make `limit` required | 8 |
| D1-34ai | `AppConfigManager.reload` | `core/app_config_manager.py:491-494` | only a test calls it | delete | 4 |
| D1-34aj | `tool_risk.RiskOverrides` alias, `tool_risk.is_external` | `core/tool_risk.py:83-86, 245-247` | 0 callers incl. tests (`is_external(` hits are another module's function) | delete | 7 |
| D1-34ak | `WAIT_PHASES`, `EXECUTION_DIFFS` | `core/swarm_out.py:2199-2200`; `core/swarm_out_results.py:1367-1368` | never read | delete | 4 |
| D1-34al | `SummarizationPipeline._extract_files` alias; `s7_review.build_prompt` unused `sig` | `core/summarization.py:522-523`; `core/ingestion/sources/s7_review.py:411` | 0 callers; unused parameter (14 test files pass it) | delete | 3 |

---

## D2 — constant (a flag or setting no code path or UI changes, so one branch is dead)

### D2-01 · Desktop prewarm pool (`SWARM_DESKTOP_PREWARM`) — ~248 lines (+454 test lines) — **needs the person**
- **Where:** `core/session_router.py:2636-2651, 3174-3368, 3873-3875, 5174-5194`; `main.py:1406-1418`.
- **Evidence:** read only at `session_router.py:3218` (default off). Forced "0" in `desktop/resources/daemon/swarmai_backend.sh:153` and `scripts/verify_installer.sh:222,247`; set "1" only in tests.
- **Why the person decides:** Brain `4b4107ae` records "net-negative … ~405MB/unit leak … DEFERRED, not deleted", and the deferred v3 design has a different (self-replenishing) shape.
- **Action:** delete; keep channel prewarm (`prewarm_channel_session`, `adopt_prewarmed_unit`, `PREWARM_SESSION_PREFIX`, used by `channels/gateway.py:784,822`).
- **With it:** `tests/test_desktop_prewarm.py`, `test_task_session_env.py:259-275`, `test_unattended_gate.py:220+`, the launcher lines, `conftest.py:54`. **Risk:** low technically.

### D2-02 · `pipeline_clean_build` (clean-context BUILD handoff) — ~230 lines (+183 test lines)
- **Where:** `core/run_protocol/build_handoff.py` (whole file); `cli_commands.py:185-188, 516-524, 455, 488`; `next_step.py:441, 475-488`; the builder check in `core/run_owner_gate.py:40-41, 757-769`.
- **Evidence:** `enabled()` is True only when `AppConfigManager.get("pipeline_clean_build") is True` (read in this session). The key is not in `DEFAULT_CONFIG`, so `PUT /api/settings` discards it (`routers/settings.py:347`); `desktop/src` has 0 hits. Only a hand edit of config.json turns it on. Its docstring (:22-30) says it stays off "until paired runs on more changes say otherwise", and no paired run has been made since `93bc2276ef` (2026-11-16).
- **Action:** delete. If the person wants to keep the experiment, list it as their call.
- **With it:** `tests/test_build_handoff.py`; the run_owner_gate builder refusal. **Risk:** low.

### D2-03 · `resource_monitor` psutil-absent fallbacks — ~150 lines
- **Where:** `core/resource_monitor.py:119-128, 313-314, 324-386, 548-549, 570-603, 614-615, 636-637, 670-671, 689-725`.
- **Evidence:** psutil is a declared dependency (`pyproject.toml:30`) and a PyInstaller hidden import, and the daemon cannot start without it (`core/caller_claim.py:57` imports it unguarded). `_HAS_PSUTIL` is set False only in tests. The fallbacks are macOS-only (`vm_stat`, `sysctl`), so they would not help Linux either (P7).
- **Action:** import unconditionally; delete the fallbacks. **Risk:** low.

### D2-04 · Small-window (<64K) prompt path and the `context_token_budget` key — ~81 lines
- **Where:** `core/context_directory_loader.py:17-19, 107-111, 862-865, 1478-1529` (`_load_l0`), 1572-1576; `core/prompt_builder.py:1560-1563, 2026-2034`; `core/agent_defaults.py:190-195`.
- **Evidence:** the window comes only from `model_registry.context_window_for`, which returns 1,000,000 or 200,000. `context_token_budget` has no writer and only feeds a dead field. Nothing writes `L0_SYSTEM_PROMPTS.md`.
- **Action:** delete the L0 branch, the `<64K` arms and the key.
- **With it:** `scripts/probe_context.py:131` (drives 32K on purpose), `test_system_prompt_e2e.py:655-670`, `test_channel_section_filter.py:149`, `test_model_registry.py:295-302`.
- **Risk:** medium: after deletion every window goes through `_assemble_from_sources(exclude_filenames=...)`, which already applies the channel privacy exclusion. Re-run probe_context at 200K and the channel tests.

### D2-05 · `_SDK_SUPPORTS_MULTIMODAL` True branch — ~55 lines
- **Where:** `core/session_router.py:69-73, 2317-2323, 2332-2366, 5669-5671, 5917-5925`. A constant False, written True only by `test_session_drain.py:873`.
- **Action:** delete the flag, the True branch and the MIME set. **Risk:** low.

### D2-06 · `JobSafety.retryable` opt-in retry — ~55 lines
- **Where:** `jobs/models.py:145-152`; `jobs/executor.py:254-285, 2056-2075`.
- **Evidence:** no code, UI, skill, template or shipped yaml sets it; the unattended gate forbids the key (`core/unattended_gate.py:111`). Its stated reason, "two community jobs hit ONE timeout each" (`executor.py:2061`), is the too-tight timeout of D4-25q: a retry that hides a root cause (P4).
- **Action:** delete (once D4-25q lands, a timeout means a hang). Check the person's `user-jobs.yaml` for a hand-set `retryable` first.
- **With it:** `test_job_system_fixes.py:603-700`. **Risk:** low.

### D2-07 · Run contract `mode` / projected `worktree_mode` (always "isolated") — ~35 lines
- **Where:** the only writer is the literal at `core/run_protocol/engine.py:620`. Readers that branch on it: `core/run_worktree.py:1606,1643,1765`, `core/main_dirty_scan.py:197`, `core/worktree_write_gate.py:274`, `run_protocol/audit.py:513-519`, `engine.py:2306,3806-3807`, `cli_commands.py:494`, `core/pipeline_stage_events.py:201,313-316`; stale "worktree mode on/off" text in `worktree_write_gate.py:7,26,252,261,603` and `hook_builder.py:490-491`.
- **Evidence:** the `worktree_mode` setting was removed by the person's 2026-10-24 design (§1 P7.5). Tests pin that it is not a setting (`test_settings_router.py:552`, `test_app_config_manager.py:691`); 51/51 local runs are "isolated"; only a test forges "shared".
- **Action:** drop the comparisons and the shared branch; keep writing the field. In `run_worktree.active_entries` (:1643) use the existing `_unreadable` flag, because a None mode there doubles as "unreadable contract".
- **Risk:** low. Check: an unreadable-run fixture still claims nothing (`test_worktree_signed_authority`).

### D2-08 · `steer_busy_send` setting — ~20 lines
- **Where:** `core/app_config_manager.py:135-138`; `core/session_router.py:4880-4891, 4935, 5338`; `core/session_state.py:184-186`.
- **Evidence:** default True; no backend code or UI writes it. The person said "no way back, problems are fixed forward" (comment at `app_config_manager.py:137`). The design's own plan is to delete the switch (`docs/design/2026-10-24-chat-steer.md:7,717`, "P3 删开关未做" = step P3, removing the switch, not done yet). Its unreadable-config branch silently turns steer off.
- **Action:** delete; steer always on.
- **With it:** `test_steer_send.py:48,133,375`, `test_live_reload_scenarios.py:617`; the `docs/releases/v2.4.0.md:275` sentence; Brain 3df50643's "the setting can be changed". **Risk:** low.

### D2-09 · Inbox `inbox_pull_window` setting — ~20 lines (weak)
- **Where:** `core/inbox/runner.py:93, 136-155`.
- **Evidence:** the key is not in `DEFAULT_CONFIG`, so the settings API drops it, and there is no UI. The design said "(可改)" ("changeable"; `docs/design/2026-11-20-inbox.md:366`).
- **Action:** either drop the read and keep the 07:00-22:00 default, or add the key to `DEFAULT_CONFIG` as the design said. Check the person's config.json first. **Risk:** low.

### D2-10 · `_has_tool_summarizer` ImportError fallback — ~18 lines
- **Where:** `core/streaming_orchestrator.py:1512-1516, 2605-2618, 2694-2698`. `core/tool_summarizer.py` is in-repo and imported unconditionally at :1101-1103. The dead else branch would persist unredacted `[:2000]` output.
- **Action:** plain import; delete the else branches. **Risk:** none.

### D2-11 · `swarm_out_private_hosts` — ~15 lines (also D3)
- **Where:** `core/app_config_manager.py:139-143`; `core/task_spec.py:125-134, 170, 180-183`.
- **Evidence:** no writer and no UI, although the design (`docs/design/2026-10-30-dispatch-center.md:109`) placed it in Swarm Out settings. The internal toolkit's code-host profiles already mark internal hosts (`code_host_profiles.py:397-403`), and `private_needs` already treats `kind == "internal"` as private (`task_spec.py:176-178`).
- **Action:** delete the key and `private_hosts()`; the toolkit profile stays. If the person's config.json has a non-empty value, move it into a toolkit profile first.
- **With it:** monkeypatches in `test_swarm_out_intake.py:41-80`, `test_bind_code_host_profiles.py:234`, `test_swarm_out_private_placement.py:28`. **Risk:** low.

### D2-12 · Lifecycle `STREAMING_TIMEOUT_SECONDS` fallback and `SWARMAI_MEMORY_*_PCT` env reads — ~14 lines
- **Where:** `core/lifecycle_manager.py:76, 704-709, 790-794` (used only when a unit lacks `_compute_message_timeout`; every SessionUnit has it); `:93-101` (`SWARMAI_MEMORY_EVICT_PCT`/`_CIRCUIT_BREAKER_PCT` set nowhere).
- **Action:** delete. **Risk:** low.

### D2-13 · `use_bedrock` — ~12 lines
- **Where:** `core/app_config_manager.py:78`; log fields `core/agent_defaults.py:269`, `core/session_unit.py:3374`; `routers/system.py:324,337`; frontend `AgentFormModal.tsx:69,316`, `services/settings.ts:47`.
- **Evidence:** chat is always Bedrock (`core/claude_environment.py:204-206` sets `CLAUDE_CODE_USE_BEDROCK=true` unconditionally). Every writer writes True, and the startup migration `retire_anthropic_direct` (`core/aws_account.py:1249,1278`) rewrites False to True.
- **Action:** drop the key, the log fields, the system.py entry and the frontend writes. **Keep** `retire_anthropic_direct` reading an old stored `false`.
- **With it:** the 21 backend test files that mention it, `AuthConfigPanel.test.tsx:132`. **Risk:** low.

### D2-14 · `anthropic_base_url` — ~12 lines
- **Where:** `core/app_config_manager.py:96`; `routers/settings.py:359-361`; `core/claude_environment.py:252-257`; `routers/system.py:328,341,347`; `desktop/src/services/settings.ts:62` (type only).
- **Evidence:** nothing writes it; Anthropic-direct chat is no longer supported.
- **Action:** delete; keep at most the `os.environ.pop("ANTHROPIC_BASE_URL", None)`. **Risk:** low.

### D2-15 · `_GATE_COVERAGE_TIMEOUT` (15 s / 30 s) inside active_run_commit_gate — ~12 lines
- **Where:** `core/security_hooks.py:4223-4231`; `timeout=` at :4931, 4954, 4971.
- **Evidence:** in production the gate runs only inside `compose_gates`, which bounds each member at 5 s (`hook_builder.py:287-288`). The inner 15 s/30 s bounds can never fire. The per-subprocess `_GATE_GIT_TIMEOUT` = 3 s is what bounds the worker.
- **Action:** drop the three inner timeouts and the constant; keep `_GATE_GIT_TIMEOUT` and the fail-open `except`. **Risk:** low.

### D2-16 · `causal_text_is_inferred` — ~12 lines
- **Where:** `core/ingestion/sources/extract_llm.py:236,249-253,277,310-323`; `sources/common.py:36,47`. It served the deleted S5 metrics source; only `test_cdf_v2_e2e.py:162` passes True.
- **Action:** delete. **Risk:** low.

### D2-17 · `s7_review` fork path (`fork=True`, `Unresumable`) — ~10 lines
- **Where:** `core/ingestion/sources/s7_review.py:89-90, 784, 800, 833-836`. Every production call passes `fork=False` (:880, :1138); the module doc says "Not a fork of the session".
- **Action:** delete the parameter, the class and the branch. **With it:** `test_cdf_s7_review.py:232-264`, `test_cdf_agent_decides_review_fixes.py`, `test_usage_accounting.py:413`. **Risk:** low.

### D2-18 · `_validate_title` `topics` argument and `distilled: False` frontmatter — ~8 lines
- **Where:** `core/daily_activity_writer.py:126,134-135,142-144,322,346`; `scripts/da_resummarize.py:17,418`. The only caller passes `[]`; nothing writes `distilled: true`.
- **Action:** delete; `coe_threads.py:125` keeps its `.get` for old day files. **Risk:** low.

### D2-19 · `RECALL_THRESHOLD` and `RecallEngine.search(threshold=)` — ~6 lines
- **Where:** `core/recall_engine.py:14,24,62,76,127-128`. Every score is ≥ 0.3 (:118) and no caller passes `threshold`, so `score < 0.05` never holds.
- **Action:** delete. **Risk:** low.

### D2-20 · `bedrock_thinking_gateway` config switch — ~5 lines
- **Where:** `core/app_config_manager.py:93-95`; `core/bedrock_thinking_gateway.py:33-34, 100-101`. Default True, never written. The module's own exit plan is to delete the module and the route, so the switch is never needed separately.
- **Action:** delete the switch; keep the gateway. Check the person's config.json first. **Risk:** low.

### D2-21 · `sandbox_additional_write_paths` — ~4 lines
- **Where:** `core/app_config_manager.py:107`; `core/prompt_builder.py:97-99`. The default `"~/.swarm-ai/"` only repeats the app data dir, which code always adds (:89-92). No writer.
- **Action:** delete the key and the loop; check the person's config.json for a hand-added path. **Risk:** low.

### D2-22 · `feature_checks_block` (`FEATURE_CHECKS_BLOCK`) — ~4 lines — **needs the person**
- **Where:** `config_settings.py:51-54`; `core/run_protocol/engine.py:2892`.
- **Evidence:** D2 (no writer, not in `.env.example`, no script or UI). But `docs/design/2026-11-18-feature-map` §13 D2 (:507-511) records "a single switch reverts it to 'listed only'" as part of the owner's go-ahead.
- **Action:** ask. If it is not wanted, hard-code `blocking=True`.

### D2-23 · `MAX_BUFFER_SIZE` env and the `thinking_budget_tokens` config key — ~2 lines
- **Where:** `core/prompt_builder.py:2767` (env set nowhere); `:2164` (key not in defaults, written by no router or UI). **Action:** literals.

### D2-24 · Env overrides nothing sets: `SWARMAI_HIVE_BUCKET_FILE`, `SWARMAI_HEALTH_BASE` — ~2 lines
- **Where:** `core/swarm_out_bridge.py:82`; `jobs/handlers/session_health_probe.py:24`. Whole-repo grep finds only the definitions. **Action:** plain constants.

**D2 evidence handed to other runs (not candidates here):** `global_user_mode` is False only on the `generate-with-agent` path, whose only UI (`desktop/src/pages/SkillsPage.tsx`) has no route, and the AgentFormModal toggle can never be opened (`isEditAgentOpen` is never set true, `ChatPage.tsx:265`). If the frontend run removes those, `hook_builder.py:704-742` and `create_skill_access_checker` become D2/D1. `enable_human_approval` is never False from any UI or code path (only `scripts/probe_safety.py:39` and tests); that is D2 evidence for the approval-redesign run.

---

## D3 — duplicate (two mechanisms doing the same job)

### D3-01 · Self-heal path (HealthSensor + HealingLoop + AttemptBreakerPolicy + `recovery_exhausted`) — ~600 lines (also D4)
- **Where:** `core/session_unit.py:67-68, 1205-1228, 3134-3236, 3140-3148, 5928-5929, 5945-5982`; `core/session_healing.py:42-236 (except MAX_TURNS), 313-407, 500-545, 774-839` and the self-heal parts of `RecoveryCoordinator`; `core/streaming_orchestrator.py:762-764, 1995-2004, 3363-3375`; the plist key `desktop/resources/daemon/com.swarmai.backend.plist.template:51-53`; frontend `recovery_exhausted` handling (`useChatStreamingLifecycle.ts` ~957, 2466, 2523-2545, 2983; `ChatPage.tsx:377,2617`; `resetTab.ts`; `types/index.ts:966`); `core/swarm_out_remote.py:45`.
- **Evidence:**
  - The `SWARMAI_SELF_HEAL` off/canary modes are D2: the env is read only at `session_healing.py:815` with default "1", and the only setter is the plist (value 1).
  - The `error_cascade` signal is D2: the single `record_turn(..., had_error=False)` passes a literal False (`streaming_orchestrator.py:3371-3375`).
  - `hang_detected` cannot hold in practice (it runs right after a stream whose every event recorded activity). Check the desktop log for `self_heal trigger=hang_detected`.
  - What is left is `memory_growth` (CLI RSS grew >400 MB over 10 turns). That failure class is owned by the RSS proactive restart, the 7 GB streaming kill and pressure eviction, and `session_healing.py:186` itself names "memory -> RSS proactive restart" as the owner.
  - D4 too: 400 MB over 10 turns is normal context growth (`session_unit.py:5233-5236` measures 600-1500 MB for an 800K context), and the respawn resumes the same transcript at the same size, so the kill fixes nothing. That is the class the code already removed for `latency_degradation` (`session_healing.py:179-189`: "force-killed healthy IDLE sessions"). P4.
- **Action:** delete. Keep `RecoveryCoordinator.decide_rss`, `decide_bare` and `decide_graceful`.
- **With it:** `test_session_healing*.py`, `test_healing_loop_properties.py`, `test_self_heal_checkpoint_enrichment.py`, the AttemptBreaker parts of `test_recovery_coordinator*.py`, `test_recovery_exhausted_event.py`, the frontend lifecycle tests; `SWARMAI.md:43` and `SELF.md:117` describe self-healing as a feature, so they change too (product context, via the s_self-evolution path).
- **Risk:** medium (behaviour change). Check the person's desktop log for `session_unit.self_heal trigger=memory_growth` frequency first.

### D3-02 · Post-compaction "Recent activity / has run tests" enrichment, ObservationRing and the test-command parser — ~525 lines
- **Where:** `core/runtime_hooks.py:1209-1234` (ring stats, "Most recent steps", `_ran_tests` lines), `is_test_command` and its tables :138-290, the `_ran_tests` write :344-346, ring cleanup in the checkpoint :429-436, observation registration :1738-1745; `core/observation_hooks.py` (176); `core/observation_ring.py` (150).
- **Evidence:**
  - After a compaction it adds "Recent activity: N tool calls, dominant=Bash (n)" and "This session has run tests". To do that it fills a 200-slot ring on every tool call and parses every Bash command for a test runner.
  - The compaction summary already asks for "Current Work" split Done/In progress/Blocked/Next, with "Each Done item names its evidence (a commit, a test run)" (`core/compact_summary.py:47-58`). Brain `40e6f544`/`342a4244` note that the ring holds tool counts, not task state.
  - The "Most recent steps" branch is also dead: `ring.snapshot()` returns dicts (`observation_ring.py:78-82`, read in this session) while the reader does `getattr(o, "intent", "")` (`runtime_hooks.py:1225`), which is always empty. The test fake returns objects (`test_compaction_tuning.py:150-165`), which hides it.
- **Action:** delete the enrichment lines, `is_test_command`, `_ran_tests`, both observation modules, the registration and the ring cleanup. Keep in post_compact_injection: the files line, the active-run line, the kept session context and the Project Agent block. (D1-01 removes the observation hook's cultivation emit either way.)
- **With it:** `tests/test_observation_ring.py` (353), `TestIsTestCommand` in `test_runtime_hooks.py` (~100), parts of `test_compaction_tuning.py:150-215`, `test_native_not_blocked.py:72`; `docs/Session-Observation-Layer-Design.md`. No stored data.
- **Risk:** low to medium: only the after-compaction note loses two lines.

### D3-03 · TaskCheckpoint "rich recovery checkpoint" continuation — ~330 lines (with D1 and D4 evidence)
- **Where:** `core/session_healing.py:238-311, 841-942`; `core/session_unit.py:3105-3116, 5984-6029, 6142-6215` and 11 call lines (2961, 4870, 5382, 5579, 6092, 6125, 6384, 6402, 6428; `lifecycle_manager.py:616, 1719-1728`).
- **Evidence:**
  - D1: `send()` sets `self._heal_checkpoint = None` at `session_unit.py:2730` on every call, and the only consumer is :3111 later in the same call. Every checkpoint armed outside `send()` (self-heal, the user's Stop recycle, RSS proactive, watchdog, streaming RSS, `force_unstick_*`) is discarded before use.
  - D3: where it is consumed, the respawn uses `--resume`, so the CLI already has the full transcript; the cold path has `build_resume_context`; Stop has `turn_stop.continuation_note`.
  - D2: `_last_user_query` is never set, so `original_request` is always "".
  - D4: it cuts the user message to 500 characters twice, `git status` to 500, files and decisions to fixed counts (R23), and a 3 s `wait_for` silently drops the enrichment (P4).
- **Action:** delete; keep the `_recycle_kill_pending` tagging (set inside `_arm_recovery_checkpoint` at :6166-6174) in a small helper, because retry classification reads it (`retry_manager.py:356,465-469`).
- **With it:** `test_recovery_checkpoint_unified.py`, `test_self_heal_checkpoint_enrichment.py`, `test_session_unit_recovery_paths.py`, `test_session_unit_cleanliness.py`, `test_session_unit_dead_resume.py:51`, `test_resource_hardening.py:224-238`; `retry_manager.py:891-898`.
- **Risk:** medium. Check that poison-guard, media-shed and glitch-clean resumes still continue.

### D3-04 · `session_<sid>_run.map` rendezvous, the `pipeline_run_mapping` hook and `_rehydrate_pipeline_run_id` — ~255 lines
- **Where:** `core/runtime_hooks.py:476-644` (`_session_run_map_path`, `write_/read_session_run_map`, `_extract_pipeline_id`, `create_pipeline_run_mapping_hook`), registration :1671-1677; `core/session_router.py:136-147, 173-222, 5576-5582`; `core/run_owner_gate.py:254-255`.
- **Evidence:** the stated consumer is "the future D7 commit-gate" (`runtime_hooks.py:479, 1672-1673`), which never existed. The run's event log is the authority for "which session drives this run" (`RunEngine.owner_session()`, `engine.py:706-717`; `pipeline_human.owned_runs(session_id)`, `pipeline_human.py:65-82`). The map is never invalidated when a run ends (`session_router.py:200-205` says so), so it can name a finished run. Its remaining readers are the marker writer (D1-03) and one compaction-briefing line (`runtime_hooks.py:1236-1241`).
- **Action:** delete the map, the hook, the rehydration and the takeover's map write. The briefing line reads `pipeline_human.owned_runs(sid)` off the event loop.
- **With it:** `test_pipeline_run_mapping.py`, `test_pipeline_run_rehydration.py`, `test_compaction_tuning.py`, `test_runtime_hooks.py`, `test_pipeline_v1_owner.py`, `test_run_session_link.py`, `test_worktree_gates.py`, `test_landed_path.py`, `test_native_not_blocked.py`, `test_spec_audit_chain_e2e.py`, `test_run_protocol_runtime_bridge.py`. Old `.map` files are ignored.
- **Risk:** low. Check: the post-compaction briefing still names a live run.

### D3-05 · Legacy recall fallback (`_recall_for_query` + `RecallEngine.recall_knowledge`) — ~165 lines
- **Where:** `core/session_router.py:101-104, 949-1022, 1786-1798`; `core/recall_engine.py:29-30, 146-212`.
- **Evidence:** when the unified path raises, an older engine injects library hits with no relevance gate, no "already in prompt" check and no `is_no_inject` (so signals and daily briefs can be auto-injected), and omitted hits are not named (R23). Its docstring calls it a fallback so that "recall NEVER degrades to empty because the new path broke" (`session_router.py:1189-1193`), i.e. it exists to hide a broken primary (P4). The unified path already has a WARNING, a `unified_exception:*` metric and a context-health alarm.
- **Action:** delete; repoint the tests that patch `_recall_for_query` to `_unified_recall_body`.
- **With it:** `test_recall_engine.py:133-185`, `test_recall_filter.py:126-128`, `test_recall_injection.py`, `test_recall_shared_detection.py`, `test_channel_recall.py:50`, `test_memory_v2_wiring.py:108-111`, `scripts/probe_recall.py:48`.
- **Risk:** medium (test churn). Check how often `unified_failed_fallback_legacy` fires in recall metrics.

### D3-06 · Two startup reapers of leftover claude CLIs — ~113 lines
- **Where:** `core/session_registry.py:178-290` (`kill_all_claude_processes`, with `main.py:1470-1496` guards) and the startup `_reap_orphans` (`core/lifecycle_manager.py:146-153 → 2103-2106`).
- **Evidence:** both kill bundled claude processes whose owner pid is dead. The startup sweep tree-kills and carries the F6 guards.
- **Action:** keep one implementation with both properties (tree-kill and the F6 guards).
- **With it:** `test_daemon_plist_reload.py`, `test_deploy_hardening.py`, `test_kill_audit.py`, `test_windows_process_kill.py`, `test_session_kill_recovery.py`.
- **Risk:** medium: process-kill code with a past incident that killed a live daemon (`session_registry.py:248-256`).

### D3-07 · RSS proactive restart implemented twice — ~95 lines
- **Where:** `SessionUnit._check_rss_and_proactive_restart` (`core/session_unit.py:5285-5383`) and `LifecycleManager._proactive_rss_restart` (`core/lifecycle_manager.py:450-544`).
- **Evidence:** same 3.5 GB threshold, same 180 s cooldown, same compact → kill → lazy-resume sequence. The unit's docstring says lifecycle calls it, but lifecycle re-implements it; the copies drift (one uses `decide_rss`, the other hand-rolls the cooldown; a stale "> 1.2GB" docstring).
- **Action:** keep the lifecycle copy (concurrent gather, fires idle hooks) and route the post-turn trigger (`streaming_orchestrator.py:3412`) to it.
- **With it:** `test_proactive_restart.py`, `test_progress_stall_clock.py`, `test_tool_call_leak_guard.py`.
- **Risk:** low to medium. P4 note on both: `compact()` is cut at 30 s and the kill proceeds anyway.

### D3-08 · `context_injector` legacy raw-history resume builder — ~95 lines
- **Where:** `core/context_injector.py:78-94, 197-222` (`_apply_token_budget`), 1136-1174 (`_assemble_context`, `_build_legacy_context`), 1445-1462.
- **Evidence:** two builders of the resume block from the same `raw_messages`; the legacy one runs only when the enriched path raises, and that exception is already logged (:1369-1372).
- **Action:** keep the enriched builder and let the exception reach the existing outer `except` (:1463-1477).
- **With it:** `test_context_injector.py` (`_apply_token_budget` ×8, legacy asserts). **Risk:** medium; check daemon logs for "Structured checkpoint extraction failed".

### D3-09 · Lifecycle `_check_streaming_timeout`, the third tool-free silence killer — ~72 lines (up to 227) — high risk
- **Where:** `core/lifecycle_manager.py:632-858`; the plain-duplicate adaptive branch and CPU gate is :787-858; the circuit-break skip is :796-811.
- **Evidence:** its own comment (:806-807): "THIRD tool-free kill path (orchestrator wait_for + the in-session _pid_watchdog backstop are the other two)". All three use `_compute_message_timeout` + `_tool_free_hang_verdict`. The skip is a second breaker on `_consecutive_unstick_timeouts`, which `force_unstick_streaming` already breaks (`session_unit.py:6372-6391`).
- **Action:** delete the adaptive branch and the circuit-break skip. Do this **only after** proving that a STREAMING unit whose orchestrator generator is suspended is caught by the PID watchdog. Keep the resume early-wedged strike logic (:723-784), which has no twin.
- **With it:** `test_lifecycle_watchdog.py`, `test_lifecycle_streaming_cpu_gate.py`, `test_streaming_timeout_fix.py`, `test_review_findings_f1_f2_f3.py`.
- **Risk:** high (liveness recovery). Check: kill an SSE client mid-turn with a wedged CLI and confirm the unit leaves STREAMING.

### D3-10 · `_ensure_spawned` spawn-retry loop next to `RetryManager._retry_loop` — ~65 lines
- **Where:** `core/session_unit.py:3569-3633`.
- **Evidence:** both retry `_spawn` on `_is_retriable_error` with `classify_failure` + `compute_backoff` and share `_retry_count`/`MAX_RETRY_ATTEMPTS`. The copy lacks the consecutive-OOM counter, the global OOM cooldown, the post-backoff `spawn_budget` re-check and the superseded check, and uses a different base backoff (15 s vs 5 s).
- **Action:** merge into RetryManager. **With it:** `test_session_kill_recovery.py`, `test_swarm_out_wake_quiet.py`. **Risk:** medium (hot path).

### D3-11 · Three near-identical restart handlers in RetryManager — ~60 lines net
- **Where:** `core/retry_manager.py:64-165, 167-251, 253-350` repeat crash_to_cold → options → spawn → stream → recovered/fallthrough; only the prompt or transcript edit differs.
- **Action:** one helper. **Risk:** low.

### D3-12 · Two injection-pattern authorities: `memory_guard` vs `injection_patterns` — ~58 lines
- **Where:** `core/memory_guard.py:175-232` (used by CDF provenance, governed edits, context staging, bootstrap docs); `core/injection_patterns.py` (used by DailyActivity and ToDos).
- **Evidence:** both claim to be the single source of truth and they disagree. memory_guard matches anywhere in the text; injection_patterns needs a line start and measured 26 false positives for unanchored matching against 0 anchored (`injection_patterns.py:17-22`).
- **Action:** one module; `injection_patterns` stays (measured precision). memory_guard keeps redaction and invisible-character stripping and delegates instruction patterns.
- **Risk:** medium (security layer). Run both test suites on one pattern set and the governed-edit refusal tests. See also D4-25k.

### D3-13 · Battery probed twice per stall — ~48 lines
- **Where:** `core/heartbeat.py:279-327` and `core/stall_diagnosis.py:96-107` both run `pmset -g batt` in the same writer thread during one starvation.
- **Action:** keep stall_diagnosis (it feeds the UI) and add heartbeat's Linux read to it. **Risk:** low.

### D3-14 · `compose_gates` duplicates `_build_chain` — ~40 lines
- **Where:** `core/hook_builder.py:269-307` and its one use at :481-488.
- **Evidence:** `_build_chain` already gives each member a 5 s `wait_for` (:196-199), skips on timeout or exception (:240-246), lets the first terminal verdict win (:215-217) and accumulates additionalContext (`_merge_specific`). `register` already wraps each hook in `with_decision_log` under its own name. The `commit_gate` operator group lives in `gate_force.GROUPS` and does not need the composite.
- **Action:** register `run_amend_gate` and `active_run_commit_gate` directly (same position, before `dangerous_command_gate`) and delete `compose_gates`. This also removes the reason for D2-15.
- **With it:** compose tests in `test_gate_decision_log.py:117-160`, `test_hook_builder.py:702`, `test_session_link_gate.py:252`; `AGENTS.md:276-279`; hook_timing's `commit_gate` line becomes two names.
- **Risk:** low to medium: the order inside the Bash chain must stay before `dangerous_command_gate`.

### D3-15 · Turn-end repo outer timeouts over per-git timeouts — ~25 lines (P4)
- **Where:** `core/session_router.py:4706-4709, 4734-4757` (`TASK_REPO_FACTS_TIMEOUT_S=30`, `TASK_REPO_BUNDLES_TIMEOUT_S=120`; copied at `core/hive_boot.py:77-78`).
- **Evidence:** every git call inside already has a hang bound (`task_repos.py:69`, `hive_bundle.py:37`). The outer total cannot cancel the thread and fires only on slow-but-progressing multi-repo work (the comment at :4743-4744 names slowness).
- **Action:** keep the per-git timeouts; delete the outer totals. **With it:** `test_hive_records.py:612-617`, `test_hive_return.py:607-608`, `test_hive_boot_close_turns.py:104-105`. **Risk:** medium.

### D3-16 · Swarm Out constants defined two or three times — ~20 lines
- **Where:** `core/dispatch_plan.py:56-57` (`MAX_TASK_CHARS`, `MAX_TITLE_CHARS`) copy `core/swarm_out.py:64-65`; `routers/swarm_out.py:732` hard-codes `max_length=20` for `swarm_out_follow.MAX_WATCHED`; `core/swarm_run.py:52,55,56` copy `MAX_WP_DISPATCHES`, `MAX_RUN_DISPATCHES` and `WP_RE`, and `swarm_run._open` (:305-308) only calls `dispatch_plan.is_open`; `SKEW_S = 5.0` three times (`swarm_out_dispatch_index.py:48`, `swarm_out_card.py:199`, `swarm_run_card.py:28`); `MAX_TITLE_CHARS = 120` three times; `MAX_ANSWER_CHARS = 4000` in `swarm_out.py:66` and `swarm_out_bridge.py:78`.
- **Action:** import the one that stays: `swarm_out`/`swarm_out_follow` for request bounds, `dispatch_plan` for counters and `WP_RE`, `swarm_out_dispatch_index.SKEW_S`, `swarm_out_bridge.MAX_ANSWER_CHARS`. Use lazy imports where a cycle threatens.
- **With it:** `test_swarm_run_children.py:127`, `test_dispatch_plan.py:93`, `test_runs_grouped_by_plan.py:207`, `test_swarm_out_plan_card.py:223-226`. **Risk:** low.

### D3-17 · Two secret-shape authorities: `memory_guard._SECRET_PATTERNS` vs `credential_patterns` — ~16 lines
- **Where:** `core/memory_guard.py:158-173` (narrower: misses ASIA keys and JWTs, yet guards the every-turn stores); `core/credential_patterns.py` ("the one authority shared by every display and egress path").
- **Action:** memory_guard redacts through `credential_patterns.redact_credentials`; delete `_SECRET_PATTERNS`.
- **Risk:** medium. CDF compares sanitized vs canonical (`provenance.py:524`), so a broader set rejects more units as `unsafe` (intended). Replay the CDF provenance tests; `test_memory_guard.py` replacement text changes.

### D3-18 · Two OOM backoff formulas — ~15 lines
- **Where:** `core/session_utils.py:243-245` and `core/retry_manager.py:550-562, 594-606` use the same constants with a second counter; the larger wins. **Action:** keep the global cooldown. **Risk:** low.

### D3-19 · Two resume-injection paths split by platform (`SWARM_RESUME_VIA_QUERY`) — ~12 lines plus flag readers (also P7)
- **Where:** the OFF arm at `core/prompt_builder.py:1936-1968`; flag readers `session_router.py:774,5616-5620,5790,5843`, `session_unit.py:802-816,5895`, `retry_manager.py:877-885`.
- **Evidence:** set "true" by the macOS daemon launcher, the Hive service, the AgentCore supervisor and the SSH provisioner, but **not** by the Tauri Windows/Linux spawn (`desktop/src-tauri/src/lib.rs:2284-2290`). So one mechanism splits by platform. The code comment (:1938-1945) calls the query path "the root fix".
- **Action:** keep the query path; delete the OFF arm, the flag and the `export` lines.
- **With it:** `test_cold_start_resume.py:187-303`, `test_system_prompt_cache_reuse.py:186-215`, `test_session_unit_abandon_continuation.py:588-611`, `test_hive_hardening.py:673`, `conftest.py:54-58`, `test_agentcore_supervisor.py:148`.
- **Risk:** medium; test Windows/Linux resume.

### D3-20 · `_confirm_steer` retry loop over the DB layer's retry — ~10 lines
- **Where:** `core/session_router.py:5037-5047` retries 5× (non-transient errors included) around `session_pending.confirm_steer`, which already has `_with_retry` + `busy_timeout 5000`. The router comment itself says "the DB layer already retries". **Action:** keep the DB retry. **Risk:** low.

### D3-21 · Bot session 30-minute wall clocks vs the 2-hour unattended hang guard — ~10 lines (also P4)
- **Where:** `core/bots/research.py:64,427-434`, `core/bots/review.py:157,1237-1243`, `core/bots/delegate.py:59,196-215`.
- **Evidence:** a whole sealed session or delegated Swarm Out task is cancelled at 30 min. The other unattended runner draws the hang line at 2 h (`core/attention_auto.py:79`; Brain `c36bad2d`: "only a run that never finishes reaches the 2-hour guard"). A review of a large change or a delegated research that must start a cold Hive can be slow and real. No incident is recorded.
- **Action:** use the one hang guard (`attention_auto.HANG_GUARD_S`). Check the person's Bot ledgers for "did not finish in 30 minutes" first. **Risk:** low.

### D3-22 · Small duplicates — ~36 lines

| Id | Item | Where | Which stays | ~lines |
|---|---|---|---|---:|
| D3-22a | `SWARMWS` env var vs `SWARM_WORKSPACE` | `config.py:193` and the same loop in 6 skill scripts | `SWARM_WORKSPACE`; low value (25 test files set `SWARMWS` alone) | 7 |
| D3-22b | `runner.TRIAGE_BATCH` vs `triage.MAX_BATCH` (both 40) | `core/inbox/runner.py:94,592-600`; `core/inbox/triage.py:56,134-143` | the runner's loop, using `triage.MAX_BATCH` (do not drop the runner loop: a backlog would then fail all-or-nothing) | 6 |
| D3-22c | `attention_authority._JOB_CIRCUIT_BREAKER_THRESHOLD` | `core/attention_authority.py:66-71` vs `jobs/scheduler.py:423`, `jobs/executor.py:2053` | import the scheduler's (moot if D4-08 deletes the breaker) | 6 |
| D3-22d | The 90% memory line in three places | `core/resource_monitor.py:179,264`; `core/lifecycle_manager.py:98` | `resource_monitor._MEMORY_THRESHOLD_PCT` | 5 |
| D3-22e | `session_health_probe` copies of CPU and RSS constants; a "dumb-spawn-kill" marker with no emitter | `core/session_health_probe.py:34-36,57` | import from `session_unit`. Bug seen in passing: markers "SIGKILL" and "streaming_timeout" match routine INFO lines, so the probe reports healthy behaviour as failure | 4 |
| D3-22f | One 100 MiB bundle limit in three constants | `core/hive_bundle.py:36`, `core/hive_records.py:89`, `core/repo_ship.py:42` | alias the two Hive→Host ones to `hive_records.MAX_BYTES["bundle"]` | 3 |
| D3-22g | Doubled recall caps on one count | `core/recall_multi.py:800` (repeats :328), :1867, :1872 | the first cap | 3 |
| D3-22h | `placement._TIERS` (the last warm-first ordering) vs `_RANK`; tier ids used as order in docstrings | `core/carriers/placement.py:16,66-67`; `carriers/ec2.py:438,440`; `carriers/agentcore.py:1512` | `_RANK` (Elastic, Warm, Cold); reword the docstrings to tier names; Brain unit `dbda5731` (TECH.md:2770) still states running EC2 first and contradicts `dfe90d6c`, so correct it through the Brain path | 1 |
| D3-22i | `LAND_CHECKS` alias "for cycle-1 tests" | `core/run_protocol/lifecycle.py:107,627,746-747` | `NORMAL_LAND_CHECKS` | 1 |

---

## D4 — self-made rule (a check, cap, budget, limit, timeout or mode no product rule or the person asked for, or one that blocks or asks where the rules say not to)

### D4-01 · `session_link_gate` — ~750 lines (+~650 test lines)
- **Where:** `core/security_hooks.py:5655-6436` (comment, classifier, factory). Keep `_HERESTRING_RE`/`_stdin_bodies` (:6082-6111), which the dangerous-gate region uses at :1952. Registration `core/hook_builder.py:456-469`.
- **What it does:** always on and unforceable, it denies any Bash command that removes, overrides or might override `SWARM_APP_SESSION_ID` or `SWARM_TURN_ID`: `env -i`, `sudo` without -E, `VAR=x` prefixes, export/declare/unset, eval, `bash -c`, up to depth 3. Its deny text says "This gate has no bypass" (read in this session).
- **Evidence it blocks normal work:** all 5 sampled denies on this Hive were ordinary work: an `env -i` pytest run, `sudo -u` python for Feature Map replay maintenance, a sandboxed `pipeline-v1 status`. Brain `23e2411f` records the workaround ("run the file in a clean env (env -u, not env -i, which the session gate refuses)"), and Brain `73b226dc` records the cost as a standing pitfall.
- **Is the failure real:** it is meant to stop a run being created with a foreign or empty session id. The empty case is already refused by `pipeline-v1 create` itself (:5703-5706). What is left is deliberate spoofing, and no incident is cited.
- **Criterion:** SOUL P7: "A gate never blocks native coding, testing or committing" and must leave normal work a way through; this one has no bypass. The person's 2026-10-24 design §3.4 (line 352) decided "session_link_gate（收窄为只管 pipeline 命令）" ("narrowed to cover only pipeline commands") and "只在 pipeline run 里生效" ("in effect only inside a pipeline run"). The code still says "ALWAYS (not only during a run)" (`hook_builder.py:457`), so the person's decision never landed.
- **Action:** delete the always-on classifier. `run_owner_gate` already recognises pipeline commands and stamps them with the session id (`run_owner_gate.py:577-594, 638-655`) and refuses a self-set id for knowledge_withdraw (:35). That covers the person's "pipeline commands only" scope without a new rule.
- **With it:** delete `test_session_link_gate.py` (285), `test_session_link_hardening.py` (302), `test_session_link_turn_id.py` (64); drop the session-link cases from `test_backend_exe_name.py:158-161`, `test_pipeline_command.py:79-82`, `test_deny_text_commands.py:31-32,49`; D1-34v (UNFORCEABLE); `AGENTS.md:289-291,373-374`; the `run_owner_gate.py:582` docstring; comments at `security_hooks.py:5035-5037,5115-5118,5702-5707`, `hook_builder.py:461-463`.
- **Risk:** medium. Check with a test: `SWARM_APP_SESSION_ID=x pipeline-v1 <mutating cmd>` from a session is still overridden by run_owner_gate's stamp (the later assignment wins in a shell).

### D4-02 · worktree_write_gate "repo the run has no worktree for → create a new run", and the in-place marker machinery only it reads — ~650 lines — **needs the person**
- **Where:** `core/worktree_write_gate.py:109-145, 174-184, 244-246, 288-296, 409-420, 552-554, 671-672`; `core/run_worktree.py:1827-2134` (`repo_for_write`, `_isolates`, `_marker_hit`, `INPLACE_MARKERS_KEY`, `parse_inplace_markers`, …; keep `_origin_from_config` :1931-1953, used by `build_workspace.py:175`); `core/repo_pipeline_config.py:16,40-49,95-96,131-146,165-212` (`[worktree] isolate`); `core/code_host_profiles.py:23,39-42,176-177,311-315`; `core/app_config_manager.py:144-153`; `routers/settings.py:384-392`; `core/human_settings.py:88,223-248`; `desktop/src/components/settings/InplaceMarkersEditor.tsx` (188) and its row in `HumanSettingsTab.tsx`.
- **What it does:** while a session owns a live run, a write (file tools, parsable Bash, index-changing git) into **any other** git repository is denied with "this change belongs in a new run … Run: pipeline-v1 create …". The in-place markers exist only to exempt repos from that deny.
- **Evidence:** `repo_for_write` has exactly one production caller, `worktree_write_gate.py:138` (grep in this session). The write it stops touches no repo the run lands, so the run's worktrees, review and landing are unaffected. V1 has no repo-add command (`worktree_write_gate.py:396-397`). Both sampled denies were native test-writing.
- **Criterion:** SOUL P7 ("never exists to push work into the pipeline") and AGENT R1 ("Nothing about the pipeline may block native work"). The deny's only way through is `pipeline-v1 create`.
- **Why the person decides:** the Brain records decisions behind the markers. `f2090302`, `e8b24691` and `35d19482` say internal build-workspace repos must be editable in place without committing a `pipeline.toml` in every package, and the person's Human-settings decision lists "in-place markers" as a setting edited there. Deleting the rule makes in-place editing of every unnamed repo the default, which is what those decisions wanted. It also removes a setting the person placed. A repo a run names with `--repo` still gets its worktree (`35d19482`).
- **Action:** delete the rule and the marker/isolate machinery; keep `_origin_from_config` and `[worktree] link`.
- **With it:** `test_run_worktree.py`, `test_worktree_gates.py`, `test_native_not_blocked.py`, `test_human_settings.py`, `test_settings_router.py`, `test_toolkit_delivery.py`, `HumanSettingsTab.test.tsx`; `AGENTS.md:327-329`; `own_isolated_runs(with_empty=True)` loses its only caller. Stored config `worktree_inplace_markers`, profile `inplace_markers` and pipeline.toml `[worktree] isolate` are ignored, and the parser keeps accepting `isolate` without a warning.
- **Risk:** medium. Before plan, a write to the run's own listed repo is no longer denied; nothing writes code before plan, and the ff-only landing still refuses an overlapping main edit. Check: rule-1 cases still pass, and a native edit in repo B during a run in repo A is allowed.

### D4-03 · aim.json distribution ceiling (pre-declared targets, fail-closed) — ~170 lines — **needs the person**
- **Where:** `core/ddd_distribution_policy.py:47-170` (`permits()` is test-only); enforcement `core/ddd_packager.py:1979-1994`, `skills/s_ddd-distribute/scripts/distribute.py:112-120`; UI `routers/ddd_brain.py:1081-1190`, `desktop/src/.../BrainHub.tsx:1166-1222`.
- **Evidence:** it refuses a package target not declared in advance in `aim.json distribution.targets`, and refuses `--publish` unless `visibility: external`; the skill forbids the agent from filling the block (`SKILL.md:86`). The person's decision recorded in SWARMAI.md § My Brain says every publication is on demand to a destination the person names, under that destination's rules, with exactly two filters. The filters stay (the packager scans).
- **Action:** delete the ceiling and the fail-closed default; target and visibility come from the person's request. Stored blocks stay, unread.
- **With it:** the s_ddd-distribute reach-model section; the Distribute tab fields; `test_ddd_packager.py:189-229`, `test_ddd_brain_distribution.py`, `test_r6a_ceiling_decouple.py`.
- **Risk:** medium (publish path). The person may want the declaration; confirm.

### D4-04 · `core/adversarial_meta.py` ("3 zero-finding runs = degraded review") — ~133 lines
- **Where:** `core/adversarial_meta.py:1-118`; `hooks/context_health_hook.py:748-762`; writes `Projects/SwarmAI/.artifacts/adversarial_stats.json`.
- **Evidence:** it adds "[gap/high] Adversarial review may be degraded … Consider rotating adversarial prompt" when the 3 latest reviewed runs had 0 findings. No product rule states that. It reads only `Projects/<DEFAULT_PROJECT_NAME="SwarmAI">/.artifacts` (`context_health_hook.py:751`; `project_registry.py:42`), so it looks at SwarmAI's own Brain only (P7). The "adversarial prompt" is the retired red team. `adversarial_stats.json` has no reader.
- **Action:** delete the module and the hook block.
- **With it:** `test_adversarial_meta.py` (132), the adversarial part of `test_pipeline_v1_measured_fixes.py`, `cdf_materializer_allowlist.txt`. **Risk:** low.

### D4-05 · Resume-context text cuts in `context_injector` — ~120 lines changed (AGENT R23)
- **Where:**
  - `_find_last_user_text` `text[:4000]` (`core/context_injector.py:253-254`): it silently cuts the person's last request.
  - `_format_recent_turns` `text[:3997] + "..."` (:1010-1012).
  - `_extract_assistant_conclusions` `block_trunc=1500` (:518,524,548).
  - `_extract_key_tool_results` item cuts (:716,732-733,774-776,1070-1076,1102-1107,1355).
  - Label cuts (:123-126, 291-304, 409, 444, 474).
  - `_run_git_command` `out[:4000]` (:634-636), which cuts `git status` mid-line with no marker.
  - `_trim_to_budget` partial-section keep (:842-849), which keeps the oldest part.
  - `_hard_clamp` + `_CLAMP_MARKER` (:1111-1131, 1419-1431), which cuts the tail (the newest turns).
- **Evidence:** the oversize the cuts guard against happens only on the retry path (`retry_manager.py:833-842`: `token_budget=min(window*0.1, 30000)`). The normal path measures 42-47K with zero clamps (docstring :1337-1340).
- **Criterion:** R23: "a unit … is shown whole or named … a budget decides WHICH units, never how much of one". Brain `bf23414d` says the same.
- **Action:** delete the per-message and per-item slices. The two whole-block trimmers become whole-message removal from the oldest end, with the omitted messages named (id, role, length). The layer budgets stay as "which messages" selectors. No new cap.
- **With it:** the matching cases in `tests/test_context_injector.py`; `scripts/recall_chain_probe.py:163-221`; module docstrings.
- **Risk:** medium: on the 30K retry path a single message larger than the budget must be named, not shown.

### D4-06 · `expert_budget_gate` and its tool-call cap (`EXPERT_TOOL_CAP` 24, up to 64) — ~95 lines — **needs the person**
- **Where:** `core/pipeline_expert_agent.py:45-56, 59, 70-75, 143-213`; registration `core/hook_builder.py:514-523` (outside `if session_context`, so it also caps native `s_expert-review` experts).
- **What it does:** inside any `pipeline-expert` sub-agent, every Read/Grep/Glob/Bash past the cap is denied, and the expert is told to write its report now.
- **Evidence:** its docstring justifies it by latency and cost ("the slow tail (10-12 min) took 40-72 tool calls … a parallel batch waits for its slowest member"), not a hang or a wrong result. The same loop already has a counter, `EXPERT_MAX_TURNS = 32` passed as `maxTurns` (:58, :89). That makes this a second budget on one loop (D3) and a cost cap the person bans (D4). The person's log shows 60 denies, each an expert stopped mid-check. Brain `0830173b` records that the fixed cap made "an incomplete review look complete" on a 27k-line diff.
- **Why the person decides:** two recorded decisions chose to scale the cap rather than remove it (`0830173b`, `97e571e0`); slice D judged the gate a P5 counter and KEEP. The deciding question: is `maxTurns` enough as the one counter (P5), with RV-6 coverage auditing what was read?
- **Action (if the person agrees):** delete the budget gate, the caps, `expert_cap`, `is_prompt_blob` and the cap sentence in the system prompt. Keep `PIPELINE_EXPERT`, `EXPERT_TOOLS`, `EXPERT_EFFORT`, `EXPERT_MAX_TURNS` and `expert_type_gate`.
- **With it:** `run_protocol/hook_bridge.py:480-492` (`coverage.cap`), `review.py:525-531` (`budget_hit`), `checks.py:566-569` (RV-6 text keeps "read its whole prompt"); `core/expert_bench/harness.py:175-179,270,372`; `gate_force.GROUPS["expert_gate"]`; the `expert_type_gate` deny text naming the cap (`pipeline_expert_agent.py:133-136`); `AGENTS.md:337-339`; `test_pipeline_expert_agent.py`, `test_expert_bench_runner.py`. Stored `coverage.cap` keys are ignored.
- **Risk:** low to medium: experts run longer, bounded by maxTurns. Compare an expert_bench run's wall time and `prompt_lines_read` before and after.

### D4-07 · ToDo auto-complete on any AI reply and 7-day auto-confirm — ~90 lines
- **Where:** `core/lifecycle_manager.py:1366-1381, 1400-1438` (`_sweep_auto_complete_todos`), 1444-1472 (`_sweep_auto_confirm_todos`).
- **Evidence (read in this session):** any assistant message in the dispatched session after dispatch sets `review_state='completed'`, and the docstring admits "an UNRELATED later assistant reply … also trips this". Seven days later it becomes `confirmed`, `review_kind='auto'`, with no person.
- **Criterion:** the person's decisions: Brain `d270b47c` ("Only a person closes an open ToDo: model verdicts become suggestions, and timers remind instead of cancelling") and the ToDo-dispatch decision in this Brain's policies ("The hub writes the result back with todo_db.py suggest-done, and the user confirms"). Brain `8f40c461` shows the rule already caused an early false completion.
- **Action:** delete both sweeps; keep `check_overdue`. Rows with `review_kind='auto'` stay.
- **With it:** `test_todo_sweep_review.py`, `test_todo_handoff.py`, `test_daily_activity_day_window.py`. **Risk:** medium: dispatched ToDos stay In Progress until the person confirms, which is the decision.

### D4-08 · Job scheduler circuit breaker — ~80 lines
- **Where:** `jobs/scheduler.py:423-494` (`_BREAKER_THRESHOLD`, backoff, `check_circuit_breaker`), called at :559, 570, 574, 589, 607; related text in `core/attention_authority.py:66-71, 869-899`, `routers/autonomous_jobs.py:33-45`, `jobs/executor.py:2196-2197`.
- **Evidence:** after 3 consecutive failures a job is skipped, retried after 1 h, 2 h, 4 h … up to 24 h, and then the counter and `last_error` are reset, so the alarm disappears without a fix. Needs You says "SwarmAI stopped running it". Brain `983a45a5`: it stopped the GitHub Community job, which was only slow (see D4-25q). Brain `b30f2abc` had to defend Needs You against the 24 h reset; `attention_auto.STALE_JOB_DONE_S = 26h` exists only because of it (Brain `7c7e7d82`).
- **Criterion:** the same shape as the Bot rule the person rejected (`8c547bf7`: "A failing Bot keeps waking; only the person's pause stops a Bot"); SOUL P4 (a cooldown that hides the root cause).
- **Action:** delete the breaker; a failed job runs again at its next cron time. Keep `consecutive_failures`, `last_error`, the alerts at 1 and 3 and the Needs You item, reworded from "stopped running it" to "keeps failing".
- **With it:** the 5 conjuncts; `attention_authority.py:66-71, 891-893`; revisit `STALE_JOB_DONE_S`; `test_jobs.py:333-342`, `test_job_system_fixes.py:125-168,388,480`, `test_attention_authority.py:20,237`. state.json keeps its keys.
- **Risk:** a deterministic failure in a `*/15` or `*/30` job repeats at every tick (the loop is hourly, so at most 24 a day). Those jobs are in-process or no-LLM.

### D4-09 · `error_pattern_detector` + `failure_tracker_reset` ("2 failures → consider a different approach") — ~85 lines
- **Where:** `core/runtime_hooks.py:16, 45-46, 66-135, 1650-1662`.
- **Evidence:** it counts PostToolUseFailure per **tool name** (`tracker[tool] += 1`). On the 2nd failure in a row it injects "[System: Bash has failed 2 consecutive times … Consider a different approach.]". A non-zero Bash exit arrives as PostToolUseFailure and grep exits 1 on no match, so two empty searches in a row trigger it. No failure it prevents is documented (Brain `be1f2704` only describes it).
- **Criterion:** no product rule says "two failures, change approach"; the only "twice" in AGENT.md is about test scope.
- **Action:** delete both hooks and the threshold.
- **With it:** `test_runtime_hooks.py:25-180,202`, `test_native_not_blocked.py:69-70`. **Risk:** low (inject-only).

### D4-10 · Gate-0 skeptic's verdict ends the run, and a missing answer holds EVALUATE — ~60 lines
- **Where:** `core/run_protocol/engine.py:1418-1474` (`_gate0_ended_at_cap`, `gate0_status`, `_gate0_disposition`), 2671-2697; `next_step.py:339-354`; `stages/evaluate.md:9,11`.
- **Evidence (read in this session):** one parsed ALREADY-SATISFIED, or two WRONG-FRAME/UNSUPPORTED answers, returns `already_satisfied`/`framing_rejected`, which writes `gate0_exhausted`. The run then goes to DELIVER on the not-landed path. While a handout is unanswered, EVALUATE returns `awaiting_answer` with no exit. Real effects: run `run_112a24ea` (2026-12-01) ended with no code after two WRONG-FRAME answers. Brain `1595e7cf`: "A lost skeptic stalls the run without any visible error".
- **Criterion:** SOUL P5: "Skeptics, reviewers and experts … find, they do not decide. Neither whether a review ran nor what it said stops the local landing."
- **Action:** delete the verdict-to-outcome branch and the `awaiting_answer` block. The skeptic's answer stays a recorded finding that shows in the REPORT and the attention card. The 2-round counter stays. `evaluate.md:9` loses its "fix every acceptance id it names" mandate. Old logs with `gate0_exhausted` must still fold (keep the lifecycle handler and the event spec).
- **With it:** `test_pipeline_v1_e2e_human.py`, `test_pipeline_v1_recovery_review_landing.py`, `test_run_protocol_lifecycle.py` (keep the fold cases), `test_run_protocol_audit.py`, `test_run_protocol_events.py`; `INSTRUCTIONS.md:23`.
- **Risk:** medium. Check: a run whose skeptic says WRONG-FRAME twice reaches PLAN, and an old fixture with `gate0_exhausted` still folds.

### D4-11 · Recall 8-second "disaster" timeout — ~60 lines changed (P4)
- **Where:** `core/session_router.py:84-99`; `wait_for` at :1375-1384, 1396-1405, 1452-1453, 1550-1555, 1585-1590, 1777-1785, 1794-1796; handler :1928-1951; deadline into `recall_all` (`recall_multi.py:408,477-484`).
- **Evidence:** the code's own notes: "Every observed case (7, 2026-10-12..22) was process contention, not a hang", and its log line says "answer proceeds WITHOUT recall". The only genuine hang source (an sqlite lock) is bounded by `_RECALL_DB_BUSY_TIMEOUT_MS=5000`. A firing also drops the DDD leg and the Project Agent contract for that turn.
- **Criterion:** SOUL P4: "A timeout is only for a genuine HANG … SLOW is normal".
- **Action:** delete the wrappers and the recall deadline; keep the busy timeout.
- **With it:** `test_recall_injection.py` (the hang side effect at :316, `disaster_timeout` asserts); `_RECALL_TRUE_FAILURE_REASONS`.
- **Risk:** medium (a non-sqlite code hang would hold the turn). Check recall p99 and the "RECALL TIMEOUT" log frequency.

### D4-12 · governance_file_gate Tier-2 "statutory" reminder — ~57 lines
- **Where:** `core/security_hooks.py:6903-6926` (`GOVERNANCE_TIER2_PATTERNS`), 6931-6947 (`_match_governance_tier`), 7099-7118 (the reminder), docstring :19.
- **Evidence:** it fires only on writes to `backend/context/{SOUL,AGENT,SWARMAI,IDENTITY,STEERING}.md` and the pipeline's stage and gate-prompt files, i.e. SwarmAI's own source repo. Workspace `.context` files are handled by context_staging (deny + stage); `_match_governance_tier("/…/.context/SOUL.md") == 0` (`test_security_hooks.py:463`).
- **Criterion:** SOUL P7 (no gate to suit one repo) and the hook-admission rule in `hook_builder.py:327-334`. Precedent: inclusive_term_guard and design_lint_guard left for the same reason. The 2026-10-24 design kept governance_file_gate as a whole, so the later run states that this removes only its SwarmAI-repo reminder.
- **Action:** delete; the SwarmAI repo can carry the checklist in its own AGENTS.md (AGENT.md § Intake Gate already holds it).
- **With it:** `test_security_hooks.py:455-480`. **Risk:** low (approve-only path).

### D4-13 · `brain_eval` judge-flagged review list — ~55 lines — **needs the person**
- **Where:** `core/brain_eval.py:48, 92-127, 145-170`; `desktop/src/services/ddd.ts:440-453`, `BrainMapView.tsx`.
- **Evidence:** it lists in-force entries a separate model judge (`core/ingestion/health.py`) called weak or withdraw, for the person to act on. SWARMAI.md says "no per-entry review or stacked model judgment" and SELF.md "There is no human-review queue". But the North Star asks for "the share of new entries a judge finds useful".
- **Action:** keep the rate (the North Star measure); the person decides the flagged list together with health.py's per-entry verdicts. The deterministic `_duplicates`/`used` halves stay.

### D4-14 · `_comment_only_diff` branches on programming language — ~50 lines (P7)
- **Where:** `core/run_protocol/engine.py:180-183` (`_LINE_COMMENT` for .sh/.ts/.tsx/.js/.jsx), 258-306 (`_python_ast` and the rest); callers :1633, 1956.
- **Evidence:** a docs finding's diff assertion closes `closed_asserted` for a comment-only change in Python or TS, but `closed_unproven` in every other language.
- **Criterion:** P7: the product "never branches on a language or framework".
- **Action:** delete the table and the AST compare. Every non-doc file then counts as executable the same way, which keeps the existing fail-closed branch.
- **With it:** `test_run_protocol_review.py`, `test_pipeline_v1_k6.py`. **Risk:** low (audit state only).

### D4-15 · Eval `promote_stable_cases` (automatic tier rewrite after 10 passes) — ~46 lines
- **Where:** `core/eval_service.py:1159-1225`, the call at :1486-1490, the route `routers/eval.py:297-302` (no desktop caller).
- **Evidence:** after every dashboard run it rewrites a private case's tier from `active` to `stable` in the user's `golden_set.private.yaml`. Both tiers gate the same way (`eval_release.py:54`), so the write changes a label only. SELF.md: "nothing creates cases automatically"; this edits them. Its stated purpose ("quarterly cadence") no longer exists.
- **Action:** delete the method, the call and the route. Cases already marked `stable` stay.
- **With it:** `test_eval_no_silent_green.py:317-361`, `test_eval_fresh_install.py:128`. **Risk:** low.

### D4-16 · `TOOL_HANG_HARD_CEILING_S` (1 h, CPU-blind tool kill) — ~40 lines — **needs the person**
- **Where:** `core/session_unit.py:2244-2249, 2322-2346`, calls :2106-2117, 2376-2380; `core/streaming_orchestrator.py:1310-1330`; `core/swarm_out_silence.py:68` (doc).
- **Evidence:** it force-kills any tool open more than 1 h whatever its CPU use, a foreground `Agent` sub-agent included (`_LONG_TOOLS`). The CPU-gated tier (`_maybe_escape_wedged_tool`) already handles a 0-CPU wedged tool, so this only adds kills of CPU-busy tools. The code's own discriminator calls those "working" (:2356-2360).
- **Criterion:** P4 ("SLOW is normal") and the person's ban on timeouts that cut real work; Brain `dc204939` rejected "a hard wall-clock timeout that kills children".
- **Action:** delete the CPU-blind kill. For "the warm interrupt returned but the tool never ended", clear the `_tool_hang_interrupted` latch after `TOOL_HANG_INTERRUPT_GRACE_S` so the existing CPU-gated tier acts again.
- **Same question:** `TOOL_FREE_HARD_CEILING_S` = 1800 (`session_unit.py:2274`) kills a CPU-busy silent tool-free turn at 30 min; less clear, because CPU there includes MCP children.
- **With it:** `test_tool_hang_escape.py`, `test_orchestrator_tool_free_extend.py`, `test_swarm_out_wake_quiet.py`.
- **Risk:** medium to high: a tool in a CPU-pegged infinite loop would then run until the person stops it.

### D4-17 · `library_health` `delete_empty` (`TINY_FILE_BYTES=100`) — ~30 lines
- **Where:** `core/library_health.py:57, 164-187, 249-254`; `routers/library_api.py:415-424`.
- **Evidence:** it proposes deleting any file under 100 bytes under `Knowledge/`, General Brain main files included. A byte count stands in for "carries no knowledge" (the P6 tell). SELF.md: an entry leaves a main file only by an override or a withdrawal.
- **Action:** delete the finding and the action; keep `archive_old_logs`. **With it:** `test_library_health.py:99-269`. **Risk:** low.

### D4-18 · DS-6 failure-edge word list — ~30 lines (P7)
- **Where:** `core/run_protocol/schemas.py:771-797, 847-850`; `stages/plan.md:12`.
- **Evidence:** a full DESIGN_SPEC is refused unless `design.flow` has a `cond -> outcome` step whose condition uses fail/error/invalid/reject/deny or 失败/错误/拒绝/无效 ("fail/error/reject/invalid"). The spec already requires `failure_modes` (same check, DS-6). A Japanese or German design fails it. `plan.md:11` says both measured runs had their first PLAN refused on these shapes. The pipeline's own precedent moved acceptance wording to "in any language (no word list)" (`evaluate.md:9`).
- **Action:** delete the word check; keep `failure_modes` and the rest of DS-6.
- **With it:** `test_pipeline_v1_measured_fixes.py`, `test_pipeline_v1_plan_refused.py`. **Risk:** low.

### D4-19 · 90-day TTL that deletes the person's chat messages — ~30 lines — **needs the person**
- **Where:** `core/lifecycle_manager.py:1306-1335` (called from :309); `database/sqlite.py:676` (`TTL_SECONDS = 90 days`, read in this session), :687, :1200-1214 (`DELETE FROM messages WHERE expires_at < ?`).
- **Evidence:** it permanently deletes messages and their compaction summaries 90 days after the last write. These rows feed session recall and resume, and Brain `ea1b8015` shows the corpus is "genuine data under the 90-day TTL".
- **Criterion:** no product rule asks for message retention. SOUL P4 forbids deleting an irreplaceable session store without the person's OK ("guard the CLASS"). R23 applies on a write path.
- **Action:** stop the age sweep; keep `send_requests.prune()` (idempotency ledger). `expires_at` stays written and unread.
- **With it:** `test_compact_summary.py`, `test_lifecycle_watchdog.py`. **Risk:** medium (data.db grows). This is a person-facing data policy.

### D4-20 · Brain bootstrap and Library mount caps — ~22 lines
- **Where and evidence:**
  - Bootstrap `MAX_ENTRIES=500` (`core/brain_bootstrap/apply.py:91,361,694-695`) refuses a new Brain's whole first-entries run above 500 entries.
  - `_DOC_CAP=5000` (`brain_bootstrap/docs.py:61,227`; `doc_index.py:46-51`): documents past the 5,000th silently miss the survey and the recall index.
  - Mount `_DOCS_SCAN_CAP=5000` (`core/library_mounts.py:1207,1241,1317-1319`) silently stops indexing, "so a huge dir can't hang".
  - `_PDF_MAX_PAGES=500` (`library_mounts.py:229,358`) drops later pages, although `_DOCUMENT_MAX_BYTES` (200 MB) and the 60 s isolated subprocess already bound a hostile file.
  - `MAX_REVIEWERS=50` (`core/ddd_bindings.py:68,87-88`): a 51st reviewer makes `load_bindings` raise, and the repo then reads as "none".
- **Criterion:** P6 (a cap is a smoke alarm), R23 (shown whole or named), P4 (slow is normal). No doc states any of the numbers.
- **Action:** delete each.
- **With it:** `test_brain_bootstrap_apply.py:705-709`, `test_code_mount_docs.py:177`, `test_mount_document_text.py:152`.
- **Risk:** medium for the indexing ones (time on large repos); low for the rest.

### D4-21 · CDF `S1_MAX_UNITS_PER_MESSAGE=3` — ~22 lines — **needs the person**
- **Where:** `core/ingestion/contracts_v2.py:19,565`; `provenance.py:609-616`; `sources/s1_user.py:8-11,51,82-91`; `api_v2.py:201-202`.
- **Evidence:** the 4th and later S1 unit citing one user message is refused (`s1_unit_cap`) with "send the rest after the next message". S1 accepts only the latest user message as evidence (`provenance.py:592-608`), so the extra units can never cite their own message and are lost. The real threat (a unit claimed from a turn the person did not write) is closed by that evidence check and, for every-turn files, by the verbatim `user_quote` plus `user_check`.
- **Why the person decides:** it was introduced as an injection-channel limit (`docs/design/2026-10-26-swarm-cognitive-distillation-flow.md:442`).
- **Action:** delete the cap in both places. If kept, keep only the provenance count (the pre-count duplicates it).
- **With it:** `skills/s_persist/SKILL.md:156,257`, `templates/ddd-skills/s_ddd-persist/SKILL.md:99`; `test_cdf_contracts_v2.py:95`, `test_cdf_v2_provenance.py:274`, `test_cdf_v2_e2e.py:640`, `test_cdf_v2_sources_s1.py:86,129`.

### D4-22 · Daily agent task limit — ~20 lines
- **Where:** `jobs/executor.py:1566-1578` (`_check_daily_agent_limit`), calls :238-251, 269-271; `jobs/models.py:215` (20); seed `core/swarm_workspace_manager.py:391` (50).
- **Evidence:** it refuses agent jobs once the count of distinct jobs of **any** type that ran today reaches the cap, so the 15+ system jobs alone can reach it. The usage-accounting design (§11c) removed every spend budget ("不由一个数去停工作": no number may stop work) and only noted that this one remained.
- **Action:** delete; RAM admission stays as the real protection.
- **With it:** the field (old keys ignored), the seed line, `test_job_retired_config_keys.py:53`, docstrings at `executor.py:225,2067`. **Risk:** low.

### D4-23 · Swarm Out `MAX_PACKAGES` (20 per plan) and `MAX_PLAN_DISPATCHES` for session plans — ~20 lines
- **Where:** `core/dispatch_plan.py:55,74,104-105,510-512`; `core/swarm_out_plans.py:174-176`; `scripts/swarm_out.py:340-347,396,457`; `skills/s_swarm-out/SKILL.md:301-303,325-326`.
- **Evidence:** the only stated reason is "one batch always holds them (the route takes 100)", which does not need 20. The person rejected "a cap on the number of tasks (forbidden)" (Brain `cef3ca78`). The skill says one piece of work stays in one plan, but the cap forces `--new`, and since `--new` is the refusal's own way through, the cap bounds nothing.
- **Action:** delete `MAX_PACKAGES` and the session-plan dispatch cap. Keep the per-package 3-dispatch counter (a P5 loop budget) and `MAX_RUN_DISPATCHES` for lead runs.
- **With it:** `test_dispatch_plan.py:91-93`, `test_swarm_out_plans.py:89`, `test_runs_grouped_by_plan.py:195`. Check the plan layout above 20 packages (`desktop/src/components/swarm-out/planLayout.ts:39`). **Risk:** low.

### D4-24 · `context_template_drift` asks the person to apply an untouched SELF.md update — ~20 lines
- **Where:** `core/context_template_drift.py:30-44, 88` (`KIND_UNTOUCHED`) and its item in `core/attention_authority.py:1307-…`.
- **Evidence:** when the product's SELF.md template changes and the live copy is byte-equal to what was copied, it raises a Needs You item and writes only on the person's yes. The write is lossless by construction (hash check). SOUL/AGENT/SWARMAI are force-reset every start without asking.
- **Criterion:** P10 (handing back a decision the agent can make).
- **Action:** apply `untouched` drift at startup with the same `apply` and hash check, and record it. Raise items only for `edited`/`unrecorded`. **Risk:** low to medium.

### D4-25 · Smaller self-made rules — ~192 lines

| Id | Rule | Where | Evidence and criterion | Action / with it | ~lines |
|---|---|---|---|---|---:|
| D4-25a | Recall legs turn exceptions into "no match" | `core/context_recall.py:279-283`; `core/recall_multi.py:928,1857-1859,1875-1877,1911-1913,1927-1929` | a crashing leg is indistinguishable from nothing found, the bug `recall_engine.py:91-95` describes; the loud handler exists (`session_router.py:1236-1239`). P4 | delete the per-leg catches; `test_reversible_context_recall.py` | 16 |
| D4-25b | `REQUIREMENT_MAX = 4000` | `core/run_protocol/engine.py:389,560-565`; `core/swarm_out.py:1012-1016,1047-1049`; `core/task_spec.py:514-519` | refuses the person's requirement, or gives a Hive non-direct run **no** requirement; the contract has no size limit and `build_handoff` promises "the requirement whole". P6 | delete; display clips (`pipeline_stage_events`, 400) stay. Check `run_knowledge` with a 6000-char requirement | 15 |
| D4-25c | `REVIEW_REOPEN_CAP` forces TEST red | `core/run_protocol/engine.py:2708-2730`; `lifecycle.py:522-523`; `checks.py:462-477`; `stages/test.md:3` | past 2 TEST→REVIEW reopens a further code change fails TS-1 on every attempt and the work cannot land, while DELIVER in the same case lands with "landed without review of"; P5 says the counter ends the rounds, not the work (also D3) | key LG-1's UNREVIEWED_MARK on either cap; `test_pipeline_v1_base_moved.py`, `test_pipeline_v1_doc_only_test_change.py` | 15 |
| D4-25d | `_RECALL_KEYWORD_MISS_CAP = 5` | `core/session_router.py:106-110,1742-1752` | the stated reason (stop re-running the extractor) does not hold, since every message still runs it at :1537; the only effect is stricter follow-up rules from the 6th message | delete; `test_recall_injection.py` fixtures | 15 |
| D4-25e | send() Case 3: a 180 s stall → `force_unstick_streaming` with no tool or CPU check | `core/session_unit.py:2825-2836` | a 4th stuck-stream kill path; the other three skip open tools and spare CPU-busy processes. P4 | Case 3 raises `SessionBusyError` like Case 2 (the message queues); `test_chat_admission.py`, `test_chat_scenarios_e2e.py`, `test_sse_disconnect_chain.py` | 12 |
| D4-25f | Summarization timeout demoted to INFO "to stop the recurring WARNING noise (×7/day)" | `core/summarization.py:787-801` | hides a recurring failure by its log level. P4 | log every enrichment failure at WARNING; the 150 s hang guard stays | 12 |
| D4-25g | Whole-file DDD recall leg caps (60/20 files by name, 64/32 KB) — **person** | `core/recall_multi.py:1375-1381,1400-1424,1530,1556-1557`; `core/ddd_corpus.py:660-665`; `session_router.py:2232` | files past the 60th by name or over 64 KB can never surface, not even named; the choice is by name and size, not relevance; hits are pointers, so prompt size is not at stake | delete the constants and the cuts; the corpus LRU stays; measure `session_ddd` latency | 10 |
| D4-25h | Golden-set `TOTAL_CAP=80` refuses a user's own new case | `core/eval_service.py:916,926-930,940-944` | the person's set already exceeds 80 (`docs/design/2026-10-26-eval-as-product.md:445`); the follow-up alarm exists (`eval_followups.py:394-402`). P6 | delete the refusal; keep `TOTAL_CAP` for the alarm; `test_eval_case_admission.py:61-62`, `test_eval_case_management.py:226`, `s_golden-case/INSTRUCTIONS.md:16` | 10 |
| D4-25i | `TOOL_FREE_MAX_EXTENSIONS = 4` per attempt | `core/session_unit.py:1109-1112,1907,2267`; `streaming_orchestrator.py:1938-1957` | the same silence is bounded by `TOOL_FREE_HARD_CEILING_S`; the counter resets only on entering STREAMING, so a long turn with five CPU-busy silent phases is killed on the 5th (also D3) | delete; `test_orchestrator_tool_free_extend.py`, `test_steer_continue.py` | 8 |
| D4-25j | Orphan-reaper patterns `python main.py` and `pytest` | `core/lifecycle_manager.py:2117-2124` | every agent Bash inherits `SWARMAI_OWNER_PID`, so any user's detached `python main.py` server or long pytest run is killed; these are SwarmAI's own dev backend and test runner (P7) | delete the two patterns; keep claude, detached-child and MCP; `test_lifecycle_watchdog.py:220-240`, `test_process_resource_management.py:675-700` | 8 |
| D4-25k | CDF regex injection scan in `check_unit` (→ `unsafe`) — **person, security** | `core/ingestion/provenance.py:519-525` | design invariant I6 ("no regex or keyword decides a unit's admission", `docs/design/2026-10-30-cdf-agent-decides.md:130`) and SELF.md's list of CDF fact checks do not include it; the I6 tripwire test does not see the imported MemoryGuard | (a) delete the injection/role/exfil half and keep secret redaction, or (b) keep it and add it to SELF.md's list. Not a deletion without the person's word | 7 |
| D4-25l | `dispatch_problems`: a code-change mode with no check command refuses Hive dispatch — **person** | `core/project_agent.py:690-692,699,726-729`; docstring of `skills/s_project-manager/scripts/verify_ddd_complete.py:648-649` | an agent-written rule (zero-touch §2 item 14) that blocks real work: Brain `0e918af5`/`905fd31f` (another Brain, ai_ready_repo cannot dispatch code tasks); AGENT.md makes tests "a habit, not a gate". Brain decision `a290f410` names this condition inside the single P6/admission predicate | delete the condition (or make it a Hub note); keep the shared predicate; `test_zero_touch.py:171-189` | 6 |
| D4-25m | `OVERRIDES_TOP = 10` | `core/ingestion/contracts_v2.py:130-132,181,233`; `sources/s7_review.py:638` | S7 silently drops the 11th declared override, leaving a stale entry in force; other sources fail the whole unit; each override is checked one by one anyway | delete; `test_cdf_brain_stays_current.py:39` | 6 |
| D4-25n | `MAX_TOOLS = 20` | `core/project_agent.py:80-81,88,390-391`; `core/project_agent_draft.py:48,667` | refuses dispatch and silently cuts the tool list; no reason, no Hive counterpart | delete | 6 |
| D4-25o | hive_return `SUMMARY_MAX` 4000 and `MAX_HAND_COMMITS` 50 | `core/hive_return.py:1317-1318,1375-1377,1510,1678-1679` | refuse a landing over a number; no failure documented (contrast `MAX_REPLAY_COMMITS`, kept, Brain `bc0cd2b3`) | delete; keep `_BAD_CHARS` and the commit-id regex; `test_swarm_out_found_issues.py:353` | 6 |
| D4-25p | Channel sessions: thinking forced adaptive and effort capped at "high" "for cost/latency" — **person** | `core/prompt_builder.py:2153-2159,2211-2213` | overrides the person's own setting for cost; the person bans cost caps | delete; keep `_guard_thinking_for_model` | 6 |
| D4-25q | Agent and script job timeout defaults (300 in the model, 180 in job_manager and the skill doc) | `jobs/models.py:142`; `jobs/job_manager.py:188`; `skills/s_job-manager/INSTRUCTIONS.md:52,169`; enforced `jobs/executor.py:908-913,1021-1027,1064-1137` | the docstring says the timeout "bounds a hang", but Brain `983a45a5`, `794b8937`, `c11dc6d7` show real runs of 450-465 s cut three times in a row. P4 | set the default where only a hang reaches it, reusing an existing value (`unattended_gate.MAX_TIMEOUT_S` 4 h or `attention_auto.HANG_GUARD_S` 2 h); stored per-job values stay | 5 |
| D4-25r | CompactionGuard `work_summary()` tells the agent to stop and ask | `core/compaction_guard.py:968-973` | "ask the user for instruction … DO NOT start new tool calls without user confirmation" is appended to every SwarmAI-initiated `/compact`; P10, and the guard's own comment says re-running after compaction "is EXPECTED" | delete the 4 lines, keep the factual list; `test_compaction_guard.py:420-470` | 4 |
| D4-25s | `MAX_ROUND_REPORT_CHARS = 6000` | `core/swarm_out.py:3397-3398,3406-3407` | cuts the last round's report handed to a new Elastic round, which has no other copy; no reason recorded; no downstream size limit on the message. R23/P6 | carry it whole; check AgentCore start payload limits first | 4 |
| D4-25t | ship_ci rerun/fix caps also refuse the person | `core/ship_ci.py:122-124,874-876,946-950` | after 1 rerun or 2 fix rounds `rerun`/`fixed` refuse `role == "person"` too; P5 says what is open goes to the human, and while red only a recorded fix ships | skip both checks for the person; add a test | 4 |
| D4-25u | UI-state value cuts `_ui_code` 160 / `_ui_plain` 80 | `core/prompt_builder.py:376,385-398` | the injection defence is the character stripping, not the length; the cut makes a long path wrong | keep sanitizing, drop the length cuts | 4 |
| D4-25v | worktree_write_gate rule 3 "strict" in every repo once the session owns any run | `core/worktree_write_gate.py:500-508,518-545` | `strict = in_wt is not None or own is not None` denies `git config`, `tag`, `branch`… in unrelated repos; all 3 sampled denies were scratch repos under /tmp; the design judges by the git common dir, not by "owns a run" | drop the `own is not None` trigger; keep strict for run worktrees and owned main checkouts; `test_worktree_gates.py` | 3 |
| D4-25w | `_run_git_command` 3 s timeout drops the uncommitted-changes layer with no log | `core/context_injector.py:621,637,657,664` | `git status` on a large or cold repo is slow, not hung. P4 | at minimum log it; the later run decides whether the tool-level hang protection suffices | 3 |
| D4-25x | `research.MAX_ACTIONS = 20` silent truncation | `core/bots/research.py:67,359` | actions past 20 are dropped with no record while the cursor advances; review's `MAX_FINDINGS` at least records "over the limit" | delete the slice | 2 |
| D4-25y | Per-deliverable 20 MiB file cap — **person** | `core/hive_records.py:89-90,874`; `core/hive_files.py:235` | a Hive deliverable over 20 MiB never comes back; the security reason covers only the per-run budget (300 MiB, 2000 entries), which stays; precedent: the person removed a similar Canvas media cap (Brain `eb3d19bb`) | drop the per-file cap; change Host and Hive together | 2 |
| D4-25z | Recall `_signature_line` cut to 160 characters; startup unprocessed-session scan `limit=50`; machine-specific "Wrote Brazil environment variables" noise signature | `core/recall_multi.py:343`; `core/lifecycle_manager.py:1770`; `core/extraction_patterns.py:110` | R23; the comment at `lifecycle_manager.py:1790-1793` already removed a cap of 5 for leaving sessions "unsummarized for good" and the 24 h cutoff bounds the scan; one employer's build tool (P7) | delete each; `test_structural_noise.py:56` | 3 |

Not proposed as a plain delete: the GitHub (500) and Outlook (250) page caps that skip the overflow and move the cursor (`core/inbox/sources/github.py:164,288-308`; `core/inbox/sources/mail.py:547-548,659-670`). They cut results (P6), but the obvious fix (hold the cursor) can repeat the newest pages forever if the API is newest-first. The later run checks each API's sort order first.

---

## Needs the person before deletion

These are candidates where the code evidence is clear but a recorded decision or person-facing policy stands behind the mechanism:

| Candidate | What the person decides |
|---|---|
| D2-01 desktop prewarm pool | Brain `4b4107ae` says "deferred, not deleted" |
| D2-22 `feature_checks_block` | the recorded revert switch of the Feature Map go-ahead |
| D4-02 worktree "other repo → new run" + in-place markers | removes a setting the person placed in Human settings; its purpose (edit internal repos in place) becomes the default |
| D4-03 aim.json distribution ceiling | whether a pre-declaration is wanted on top of on-demand publishing |
| D4-06 expert_budget_gate | recorded decisions chose to scale the cap; is `maxTurns` enough as the one counter? |
| D4-13 brain_eval flagged list | per-entry judge list vs "no human-review queue" |
| D4-16 1 h tool ceiling (and the 30 min tool-free ceiling) | whether a CPU-busy tool may run until stopped |
| D4-19 90-day message TTL | data retention |
| D4-21 S1 three-units cap | an injection-channel limit by design |
| D4-25g DDD whole-file recall caps | latency vs reach |
| D4-25k CDF regex admission | security layer: delete or document |
| D4-25l no-check-command dispatch refusal | named in decision `a290f410` |
| D4-25p channel effort cap | cost vs the person's own setting |
| D4-25y 20 MiB deliverable cap | return of large deliverables |

**Checks on the person's machine before a delete** (not readable from this Hive): D1-30 (`.project-agent-check.json`, confirm header), D1-33 (`ship_change` in `state/ship/*.json`), D2-06 (`retryable` in `user-jobs.yaml`), D2-09/D2-11/D2-20/D2-21 (hand-set config.json values), D3-01 (`self_heal trigger=` frequency in the desktop log), D3-05 (`unified_failed_fallback_legacy` count), D3-21 (Bot ledgers with "did not finish in 30 minutes").

## Deferred to the approval redesign (`docs/design/2026-12-16-approval-model-redesign.md`)

Not candidates in this run, because that redesign is rewriting them: `external_approval_gate` (kept unchanged there) and the `enable_human_approval` flag (D2 evidence above); `core/preserve.py` caps (the redesign builds its git/rm shims on it); `context_staging.KIND_BASH`; the five `sandbox_*` keys and `build_sandbox_config`; the `tool_risk_overrides.json` file and the tool-metadata check; `approval_class` `HIVE_LOCAL` and the rm/discard rule classes; the Bot policy and Brain visibility rows in Human settings; the permission-wait paths (`continue_with_permission`, `reap_dead_waiting_input`, `force_unstick_waiting_input`); the pipeline's human authorizations (run-land, accept-finding, discard-snapshot, landed-as, `AUTH_TTL_SECONDS`); Swarm Out wait answerability (`HOST_CLASSES`) and the bridge's refusal of host answers outside the host's classes.

## Documentation that contradicts the code (fix with the change that touches it)

- `SELF.md:85` and `:216` ("Nothing classifies or counts corrections into buckets"; "No tally is kept per class") contradict `core/ingestion/repeat_classes.py` and `core/north_star.py:324-329`, which the person settled on 2026-12-02 (`docs/design/2026-12-02-correction-loop-gaps.md:5`). Keep the code; reword SELF.md (product context, via its approval path).
- `AGENTS.md:220` says pre_tool_logger logs every tool call (it is off by default, D1-04). `AGENTS.md:97` misdescribes `config.py`.
- `SWARMAI.md:43` and `SELF.md:117` describe self-healing as a feature (changes with D3-01).
- `core/ingestion/summary_lane.py:18-19` says DailyActivity shows "all seven days"; the code and SELF.md say today plus yesterday whole, then summaries.
- Brain unit `dbda5731` states the superseded warm-first Hive order (D3-22h).

## Bugs seen in passing (not cleanup: each is its own small fix)

- `run_owner_gate` denies `<mutation> --help` for lacking `--project` (5 of 14 sampled denies).
- `worktree_write_gate`'s hard-link check denies every directory (`st_nlink > 1`; 4 of 35 sampled denies).
- `background_command_guard` denied a read-only command because a quoted search string contained "nohup" (Brain `29536ec5` records the same in a heredoc).
- `run_amend_gate` denied a python heredoc that only contained the text `--amend`. Its original premise (an amend parked a run on an approval prompt) is gone: ref moves are never asked any more (`security_hooks.py:3240-3241`).
- `session_health_probe` markers "SIGKILL" and "streaming_timeout" match routine INFO lines (D3-22e).
- `ddd_setup_state._read_record` drops a `setup.json` above 8192 bytes, though 20 assets × 1000 characters is legal (`core/ddd_setup_state.py:57,98,120`).
- A document that times out in `library_mounts` is recorded as "no text" and never retried while unchanged (`:231,245`).
- The Hive session viewer refuses a 5th live session with a 429 that the frontend only logs.
- Unverified: the Swarm Out release check sees only the first 50 returned files (`MAX_DELIVERABLES`); a later run confirms whether another condition covers the rest.

---

## Appendix A — every hook registration and its verdict

`core/hook_builder.py` (lines are the registration sites) and `core/runtime_hooks.py:1641-1752`.

| Hook | Event / matcher | Prevents | Verdict |
|---|---|---|---|
| pre_tool_logger | Pre, all (only if `enable_tool_logging`) | lost "which tool ran when" | **D1-04** |
| unattended_tool_scope_gate | Pre, all (read-only unattended sessions only) | an unwatched Bot review using any tool or reading outside its roots | KEEP (P7: nobody watches) |
| unattended_bash_gate | Pre, Bash (unattended only) | an automatic Needs You run sending data off the machine | KEEP |
| background_command_guard | Pre, Bash | a backgrounded command escaping its timeout | KEEP (P7 names it); precision bug noted |
| disk_scan_guard | Pre, Bash | a minutes-long scan of `/` or `~`, macOS privacy prompts | KEEP (AGENT.md names it) |
| audit_marker_write_gate | Pre, file tools | a hand edit of run event logs and Bot stores | KEEP; marker text goes with D1-03 |
| ship_gate | Pre, Bash | a shell push past SHIP on an auto-shipped branch | KEEP (off-machine) |
| session_link_gate | Pre, Bash | session-id override | **D4-01** |
| commit_gate = run_amend_gate + active_run_commit_gate | Pre, Bash | an amend or hand commit splitting a run's landing | KEEP both (2026-10-24 design); wrapper **D3-14**, inner timeouts **D2-15** |
| run_owner_gate (check phase) | Pre, Bash (app sessions) | two sessions driving one run; a crashed owner stranding its run | KEEP; dead pieces **D1-34w**; builder check goes with D2-02 |
| expert_type_gate | Pre, Agent\|Task | a review expert spawned with write tools | KEEP |
| expert_budget_gate | Pre, Read\|Grep\|Glob\|Bash | slow expert tail | **D4-06** (person) |
| bash_syntax_guard | Pre, Bash | a parse-incomplete command hanging on stdin | KEEP |
| symlink_target_guard | Pre, Bash | `ln -s` into an already-linked directory (real incident, twice in a day) | KEEP; 0 denies since it was added 2026-10-29, so a later measurement may weigh cost |
| image_read_dedup_guard | Pre, Read | re-reading an unchanged image | KEEP (P7 names it) |
| dangerous_command_gate | Pre, Bash | — | out of scope |
| brain_gate | Pre, Bash + file tools | runs the Brain owner's own `3-gates/` | KEEP (the owner's means, P7) |
| run_owner_gate_approved | Pre, Bash | an approved landing without its auth event | KEEP |
| bot_change_gate | Pre, Bash | — | out of scope |
| ask_question_gate | Pre, AskUserQuestion | headless self-resolution of a question | KEEP |
| external_approval_gate | Pre, all | off-machine MCP actions | deferred: approval redesign |
| governance_file_gate | Pre, file tools | an injected instruction riding into every prompt | KEEP; Tier-2 reminder **D4-12** |
| overwrite_preserve_hook | Pre, file tools | losing a DDD/Library/.context file to an overwrite | KEEP (AGENT.md Safety; reused by the redesign) |
| worktree_write_gate | Pre, own matcher | writes outside a run's worktree | rules 1–3 KEEP; **D4-02**, **D4-25v**, **D1-34g**; bug noted |
| skill_access_checker | Pre, Skill (restricted agents) | a restricted agent using other skills | KEEP (D2 pending the frontend run) |
| v1_reflect_trigger | Post, Bash | a run stuck in `reflecting` after its CLI died | KEEP |
| main_dirty_reporter | Post, Bash | an interpreter write into the main checkout going unnoticed | KEEP (report only) |
| cdf_usage_observer | Post, Read\|Grep\|Bash | — (CDF usage bookkeeping, read by status/standing/mistake audit) | KEEP |
| repo_guidance / repo_guidance_pre | Post / Pre | the agent missing a repo's own AGENTS.md | KEEP (AGENT R2 relies on it) |
| attribution_commit_check | Post, Bash | attribution lines in a repo whose Brain set them hidden | KEEP (the person's switch) |
| shared_checkout / shared_checkout_pre | Post / Pre | one session's edit landing in another's commit | KEEP (AGENT.md names the note) |
| feature_map_notice (pre/post/failure) | Bash | — (names features a commit reached) | KEEP |
| work_write_record (pre/post/failure) | own matcher | Pollinate taking an agent's edit for the person's | KEEP |
| run_intent | Post, Write | a new file left out of a run's landing | KEEP |
| parallel_nudge | Post, all | one call per model round trip | KEEP (AGENT.md names it) |
| rerun_nudge / rerun_nudge_failure | Post, Bash | re-running a slow test because its output went through a filter | KEEP (AGENT.md names it) |
| post_compact_summary | PostCompact | lost compaction summary | KEEP |
| pre_compact_flag | PreCompact | — (flags read by injection and the UI notice) | KEEP |
| notification_capture | Notification | a rate limit misread as a crash | KEEP (`session_utils.py:150`) |
| stop_capture | Stop | — | **D1-34c** |
| error_pattern_detector / failure_tracker_reset | PostFailure / Post | — | **D4-09** |
| file_tracker | Post, all | sibling sessions sweeping each other's files | KEEP; its `_ran_tests` part is **D3-02** |
| pipeline_run_mapping | Post, all | — | **D3-04** |
| v1_review_handout_tracker | Pre, Agent\|Task | binds a handed-out review to its spawn | KEEP |
| session_checkpoint | Post, all (not on worker Hives) | the crash-resume note | KEEP; leftovers **D1-34ab** |
| agent_tool_audit | SubagentStop | binds a v1 answer | KEEP the `hook_bridge` call; markers **D1-03** |
| post_compact_injection | UserPromptSubmit | losing session context and the run thread across compaction | KEEP core; enrichment **D3-02** |
| enforcement_injector | UserPromptSubmit | replying in the wrong language (R19) | KEEP; stale comments **D1-34ad** |
| reply_language_check | Stop | a CJK turn ending in English (Brain `38a3a8ab`: 69/1474) | KEEP (deterministic, one hold at most) |
| doc_rewrite_snapshot / doc_rewrite_check | Pre / Post, Write | a markdown rewrite silently dropping sections (Brain `e7d9d1cc`) | KEEP |
| observation_recorder / observation_completer | Pre / Post | — | **D3-02**; the completer's cultivation emit **D1-01** |
| HookRegistry chain timeout (5 s), `no_timeout` | — | a hung fast hook stalling every tool call; a 4 h human prompt cut at 5 s | KEEP (genuine hang guard, fails open) |

## Appendix B — mechanisms reviewed and kept (outside the hooks)

These look like caps or timeouts but end model rounds without ending the work (P5), bound only a genuine hang (P4), check a deterministic fact, or were asked for by the person.

- **Pipeline protocol:** the stage attempt cap of 3 with run-land as the way through; `CONTINUE_ON_EXHAUSTED {plan}`; the land attempt cap; `BASE_MOVED_CAP = 10`; `DELIVER_REOPEN_CAP = 1` (lands with a note); the decision cap DC-2 (the agent decides after it); the Gate-0 2-round counter; review visit rounds (R1, one fix pass, R2, one more only for an open HIGH, then "residual"); one re-ask for an unreadable answer; the RV-1a/RV-2/RV-6/DC-2 audit-only checks; RV-4/RV-5 (satisfied by a dispatch, not by an answer); deterministic BX-3/TS-1/TS-4/LG-1/LG-3/LG-4/DV-1/FM-1; the closure table with mutation proof; `refuse_staged_secrets` (with a pragma way through); `PREPARED_WITH_REPORT` (the person's 2026-12-15 REPORT decision is already implemented in `c7b8bfcebc`); the oplock and engine lock waits; git hang timeouts; the feature-copy 7-day sweep; baselines (references, not limits); `run_knowledge` caps (choose which units, never cut one); all five profiles (named in AGENT.md); old-log readers (`REMOVED_PROFILES`, `_pre_n1_exhausted`, `UNSTAMPED_ROSTER_VERSIONS`, `_RETIRED`); `scripts/expert_verdicts.py` (the person's commit, no reader yet).
- **Session spine:** stream admission under memory pressure; `spawn_budget` (90% RAM); the backend tab ceiling; `MAX_RETRY_ATTEMPTS = 3` with a visible give-up; the consecutive-OOM and unstick counters; the resume early-wedged strike logic; the CPU-gated wedged-tool tier; `_compute_message_timeout`/`_compute_init_timeout` (every kill path using them is CPU-gated); the poison-guard recycle; the 7 GB streaming RSS kill (machine-sized smoke alarm); `memory_guard.py` (the secret and injection scanner R22 asks for, not a second RAM guard); the prompt loader's token budget (measures and warns, never cuts); MEMORY/EVOLUTION/STEERING/USER/TOOLS injected whole.
- **Cognition:** CDF fact checks (empty unit, credentialed URL, evidence, declared relations and overrides); `user_check`; `basis_rejudge` (changes only `unit_basis`, never removes or edits); `repeat_classes` (person-settled); the governance miner's 3× evidence; `ingestion/health.py` (the North Star's judge measure).
- **Work and ops:** Swarm Out dispatch and batch deadlines (the person's, Brain `7e66a6c5`, `cef3ca78`, `18af08f6`; they run before anything is sent); `MAX_REWAKES` (a P5 budget that goes to Needs You); silence and quiet detectors (wake only); settle retries (back off, never give up); `MAX_AGENT_RERUNS = 2` and 3 dispatches per package (loop counters); the 40 s spec budget; the 5-minute orphan rule for Swarm Run children (fires only when the lead is unreadable); the model-capability dispatch refusal (Brain `8e6cc226`); task_spec admission refusals (each checks a fact); placement tier order Elastic → Warm → Cold (`core/carriers/placement.py:26`, matches the person's correction); idle stop (never stops a Hive with work; an unreadable signal counts as busy); `machine_cost` (records only, no dollar cap anywhere); `MAX_REPLAY_COMMITS` and `PERSON_ONLY` review rules (security, Brain `bc0cd2b3`, `e0afbea7`); the egress proxy's public-only rule; per-run record budgets (300 MiB, 2000 entries); Inbox send gates (person-only send, fresh recipient check, credential redactor, single send, Slack button checks); `attention_auto`'s 2 h hang guard (Brain `c36bad2d`); the escalation 24 h auto-accept (closes only the override window); the ship grant and floors, the 60 s settle, no automatic push retry; the Bot `RESUME_LIMIT` hold after two killed wakes (Brain `06f6b2c0`); `caller_policy.py`; `internal_toolkit_dir` (deliberately hand-edit only).
- **Watch, no change proposed:** total wall-clock timeouts that are hang guards with no evidence of cutting slow work: `hive_workspace NET_TIMEOUT_S` 900 (clone/fetch), `hive_bundle GIT_TIMEOUT_S` 40, egress idle 300, `daemon_api TIMEOUT_S` 120. If one shows up in a failure, it is the place to look.

## Appendix C — coverage

- **Hooks:** every registration in `core/hook_builder.py:376-972` and `core/runtime_hooks.py:1641-1752` (Appendix A).
- **security_hooks.py:** every gate factory and guard outside the dangerous-command region; `gate_force.py`, `gate_decision_log.py`, `gate_templates.py`, `hook_timing.py`.
- **Pipeline-run modules outside run_protocol:** `run_owner_gate.py`, `worktree_write_gate.py`, `run_worktree.py`, `pipeline_expert_agent.py`, `main_dirty_scan.py`, `run_intent.py`, `run_lock.py`, `run_interventions.py`, `session_worktree_sweep.py`, `scripts/session_worktree.py`, `project_agent_session.py`.
- **Hook modules:** `disk_scan_guard`, `symlink_target_guard`, `unattended`, `unattended_gate`, `overwrite_preserve_hook`, `preserve`, `repo_guidance`, `shared_checkout`, `repo_attribution`, `feature_map/notice`, `work_write_record`, `parallel_nudge`, `rerun_nudge`, `ingestion/usage`, `compact_summary`, `runtime_hooks`, `observation_hooks`, `observation_ring`, `session_hooks`, `host_hooks`, `eval_hooks`.
- **Pipeline protocol:** all of `core/run_protocol` (read in full or by mechanism region, the rest by grep of callers and constants); `pipeline_profiles`, `pipeline_command`, `pipeline_human`, `pipeline_metrics`, `pipeline_stage_events`, `review_order`, `repo_pipeline_config`, `declared_checks`, `verdict`, `adversarial_meta`, `needs_human_review`; the skills `s_autonomous-pipeline` (SKILL, INSTRUCTIONS, OPERATIONAL_PATTERNS, stages, gate prompts, scripts) and `s_expert-review`; `docs/design/pipeline-run-budget.md` (its "IMPLEMENTED" status is stale: `over_budget_reasons` and the pipeline test runner have no code) and `pipeline-gate-expert-simplification.md`.
- **Session spine (39 files):** `session_unit`, `retry_manager`, `session_healing`, `heartbeat`, `stall_diagnosis`, `session_health_probe`, `turn_*`, `streaming_orchestrator`, `lifecycle_manager`, `session_registry`, `session_router`, `session_manager`, `compaction_guard`, `memory_guard`, `daemon_guard`, `resource_monitor`, `readiness_sampler`, `output_degeneration`, `stream_rate`, `skill_guard`, `background_agents`, `cli_stream_reader`, `claude_environment`, `prompt_builder`, `context_directory_loader`, `prompt_metrics`, `context_injector`, `context_recall`, `recall_engine`, `recall_filter`, `recall_multi`, `session_recall`, `memory_injection`, `surface_injection`, `injected_blocks`, `bedrock_thinking_gateway`, `model_access_warmer`.
- **Cognition:** `core/ingestion/*` (incl. sources), `core/evolution/*`, `memory_index`, `memory_validation`, `knowledge_*`, `cognition`, `context_staging`, `context_template_drift`, `context_brain`, `ddd_*`, `brain_*`, `brain_bootstrap/*`, `library_*`, `extraction_patterns`, `credential_patterns`, `injection_patterns`, `content_origin`, `person_words`, `north_star`, `eval_*`, `golden_set_store`, `governance_audit`, `cultivation_dispatcher`, `daily_activity_writer`, `summarization`, `cdf_todos`, `coe_threads`. There is no `learned/` module in `backend/core`.
- **Work and ops:** `swarm_out*`, `swarm_run*`, `hive_*`, `carriers/*`, `executors`, `dispatch_plan`, `repo_placement`, `task_spec`, `task_repos`, `inbox/*`, `attention_auto`, `attention_authority`, `escalation`, `todo_*`, `task_manager`, `ship_*`, `repo_ship`, `project_agent*`, `app_config_manager`, `config_settings.py`, `config.py`, `human_settings`, `caller_policy`, `tool_risk`, `approval_class`, `background_credentials`, `awake_clock`, `machine_cost`, `usage_*`, `egress_proxy`, `daemon_api`, `core/bots/*` (except the out-of-scope files), `backend/jobs/*`.
