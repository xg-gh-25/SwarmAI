---
title: settings-and-switches-cleanup-inventory
created: 2026-12-16
updated: 2026-12-16
project: SwarmAI
status: inventory (input to docs/design/2026-12-16-swarmai-cleanup-decisions.md)
---

# SwarmAI cleanup inventory: settings and switches

**Area:** settings and switches across backend and frontend. That covers every `DEFAULT_CONFIG` key in `backend/core/app_config_manager.py`, the other config schemas (`config_settings.py`, `pipeline.toml`, the jobs YAMLs, `notify-channels.yaml`, MCP files, `bindings.yaml`), every `SWARM_*` and feature env var the backend reads, every field in Settings, Human settings and Swarm Out settings, and the per-agent and other settings-like DB columns.

**Repo state:** `swarmai` at `52940270fd09`, read-only. No code was changed in this task.

**Method.** The code graph was not available: `core.code_intel.impact … --project SwarmAI` returned *"SwarmAI: no code graph"*. All caller and reader evidence therefore comes from grep across the whole tree (`backend/`, `hive/`, `desktop/src`, `desktop/src-tauri`, `scripts/`, the launchers and unit files, skills and docs). Each search was run once with tests excluded and once over tests only. Counts below are exact grep results.

Every claim below was either checked directly or found by a background sweep and then re-checked for the strongest candidates: prewarm, JWT, `DATABASE_TYPE`, `SWARM_RESUME_VIA_QUERY`, `WorkspaceSettingsModal`, `AgentFormModal`, the system-prompt wipe, `users`, `max_daily_agent_tasks`, `review_path`/`auto_send`, `JOBS_FILE`, channel `enable_mcp`, and the evolution block.

**Out of scope, not inventoried** (another run is changing these): `security_hooks.py` `dangerous_command_gate` and its rules, `permission_manager.py`, `bot_change_gate.py`, `bots/policy.py`, `bots/ladder.py`, `bots/chat_change.py`, and the frontend permission card. Where a candidate touches one of them, the row says so.

**Rule applied throughout:** stored user data is never deleted. A removed key or column stays wherever it already exists on disk or in SQLite, and readers simply ignore it. "Delete" means delete code, schema references, UI and docs.

---

## Summary

| Criterion | Candidates | Approx. production lines removed | Approx. test lines removed |
|---|---|---|---|
| **D1 dead** (no caller or reader outside its own tests) | 18 (D1-18 is a keep; D1-19 is folded into D1-02) | ~3,400 (frontend ~2,200, backend ~1,200) | ~1,300 |
| **D2 constant** (value never changed by any code path or UI, so one branch is dead) | 12 (D2-13 and D2-14 are pointers) | ~330 | ~250 |
| **D3 duplicate** (two mechanisms for one job) | 10 | ~170 | ~60 |
| **D4 self-made rule** (cap, limit, mode or check nobody asked for) | 6 (D4-07 is folded into D1-04) | ~120 | ~80 |
| **Total** | **46** | **~4,000** | **~1,700** |

Then there is a short **Keep, with reason** list: items that look like candidates but are not. That list stops a later run from deleting something load-bearing.

**Biggest single deletions:**
1. The unreachable Workspace Settings modal stack (frontend and backend), about 1,600 lines.
2. The unreachable agent editor and the agent CRUD it alone used, about 1,200 lines.
3. The desktop prewarm pool, which every launcher ships switched off: about 260 lines plus a 454-line test file.

---

## D1 — dead

### D1-01 Workspace Settings modal and the `/api/workspaces/{id}/…` config router (never opened)

- **Where:**
  - `desktop/src/components/modals/WorkspaceSettingsModal.tsx` (65 lines)
  - `desktop/src/components/workspace-settings/SkillsTab.tsx` (191), `KnowledgebasesTab.tsx` (252), `MCPSettingsPanel.tsx` (412)
  - `desktop/src/services/workspaceConfig.ts` (212)
  - The mount at `desktop/src/components/layout/ThreeColumnLayout.tsx:1007-1011`
  - `ModalType 'workspace-settings'`, `openModal` and `workspaceSettingsId` at `desktop/src/contexts/LayoutContext.tsx:8, 59-64, 110, 132`
  - Backend: `backend/routers/workspace_config.py` (443 lines, 12 routes from `:82` to `:423`), mounted at `backend/main.py:2114`
  - The `required_mcps` and `required_skills` policy check at `backend/routers/tasks.py:76-110`, which reads `db.workspace_mcps`
- **Callers and readers:**
  - `openModal(` is called only in tests (`navOverlayContract.test.tsx:182`, `LayoutContext.test.tsx:72`). `setWorkspaceSettingsId` is also called only in tests (`LayoutContext.test.tsx:90`).
  - The only non-test place that consults `activeModal === 'workspace-settings'` is the mount itself.
  - `workspaceConfigService` is imported only by `SkillsTab` and `KnowledgebasesTab`. `MCPSettingsPanel` is imported only by the modal.
  - No skill, script or Hive file calls `api/workspaces/` (grep over `backend/skills backend/scripts hive scripts` found none).
  - The `workspace_skills` table the skills route serves is one `core/skill_migration.py:184` drops.
  - `workspace_mcps` has no writer except that router, and its only reader is the `tasks.py` check.
  - `workspace_knowledgebases` is read by nothing outside the router.
- **Action:** delete the frontend stack and the backend router. Also delete the `required_*` check in `tasks.py`: no frontend caller sends `required_mcps` or `required_skills`.
- **Must change with it:**
  - `routers/__init__.py:16, 42` and `main.py:22, 2114`.
  - The skill, MCP and knowledgebase models in `backend/schemas/workspace_config.py`. Keep the parts `core/audit_manager.py` and `routers/workspace_api.py` import.
  - Tests: `backend/tests/test_workspace_config_router.py`, plus the modal cases in `navOverlayContract.test.tsx`, `LayoutContext.test.tsx` and `TopBarBottomBar.test.tsx:87-93`.
  - The SQLite tables stay; readers ignore them.
- **Risk:** low. The live MCP toggles are in `CapabilitiesOverlay.tsx:348-350` and stay.

### D1-02 Agent editor (`AgentFormModal`) and the agent create/update/delete API it alone used

- **Where:**
  - `desktop/src/components/common/AgentFormModal.tsx` (436 lines), `ToolSelector.tsx` (271), `MultiSelect.tsx` (259)
  - Their exports at `components/common/index.ts:6, 13, 15, 17`
  - In `ChatPage.tsx`: state at `:265`, `handleSaveAgent` at `:2912-2918` and the mount at `:3282`
  - In `services/agents.ts`: `create`, `update`, `delete` and `listModels` (`:69-96`)
  - Backend: `POST /api/agents`, `PUT /api/agents/{id}` and `DELETE /api/agents/{id}` (`backend/routers/agents.py:125-317`), and `GET /api/agents/models` (`:38-44`)
- **Callers and readers:**
  - `setIsEditAgentOpen` is never called with `true`: `ChatPage.tsx:265` declares it and `:3282` only passes the close handler. So the modal can never open.
  - `MultiSelect`, `ToolSelector` and `getDefaultEnabledTools` have no importer outside `AgentFormModal` and the barrel.
  - `agentsService.update` is called only from `handleSaveAgent`. `create`, `delete` and `listModels` have no caller.
  - No non-test caller of the three write routes exists. `/api/agents/default` (GET) is still used by `ChatPage.tsx:2043` and `scripts/smoke_e2e.py:456`.
- **Action:** delete the frontend files and the three write routes. Keep `GET /api/agents`, `GET /default`, `GET /{id}` and `GET /{id}/working-directory`.
  - With `GET /models` gone, `ANTHROPIC_TO_BEDROCK_MODEL_MAP` (`backend/config.py:122-128`) is used only by `get_bedrock_model_id` (`config.py:166`). It can read `MODEL_REGISTRY` directly, which closes D3 of the registry copy too.
- **Must change with it:**
  - `backend/tests/test_agents.py`, `test_person_only_decisions.py` (the agent cases) and `test_default_agent_properties.py` (the PUT cases).
  - The i18n `agents.form.*` keys.
  - Every per-agent column then loses its last editor; see D1-05.
- **Risk:** medium-low. An install that created custom agents through the raw API keeps them, because the DB rows and runtime readers stay. They just cannot be edited from the product, which matches today: there is no UI.

### D1-03 Desktop prewarm pool (`SWARM_DESKTOP_PREWARM`), shipped off everywhere

- **Where:**
  - `backend/core/session_router.py`:
    - pool dicts at `:2633-2651`
    - `_now_monotonic`, `_desktop_ctx_hash`, `_desktop_prewarm_enabled`, `warm_desktop_pool` and `_try_adopt_desktop_pool` at `:3176-3367`
    - pool cleanup at `:3873-3875`
    - the adopt-intercept at `:5172-5195`
  - `backend/main.py:1405-1418`
- **Writers:** the only product writer sets it to off: `desktop/resources/daemon/swarmai_backend.sh:153` `export SWARM_DESKTOP_PREWARM="0"`, with the comment at `:137-152`: *"DISABLED (run_824c437e) … fill-once pool was net-negative … leaking ~405MB/unit … ROI didn't justify"*. `scripts/verify_installer.sh:222, 247` also writes `0`. Only tests set it on.
- **Action:** delete the mechanism. **Keep** `adopt_prewarmed_unit` (`session_router.py:3125`) and `PREWARM_SESSION_PREFIX`: `channels/gateway.py:822` uses them for the channel prewarm.
- **Must change with it:**
  - `swarmai_backend.sh:137-153`: keep `:154`, the `SWARM_RESUME_VIA_QUERY` line, until D2-01.
  - `verify_installer.sh:222, 247`.
  - `backend/tests/test_desktop_prewarm.py` (454 lines), `test_task_session_env.py:261`, `test_unattended_gate.py:227` and the `conftest.py:54` mention.
- **Risk:** low. With the flag at 0, the code is already byte-identical to cold start (the comment's own claim; the gate is `session_router.py:3218`).

### D1-04 `evolution` block in `DEFAULT_CONFIG` (12 keys, no reader)

- **Where:** `backend/core/app_config_manager.py:174-187`. The keys are `enabled`, `max_retries`, `verification_timeout_seconds`, `auto_approve_skills`, `auto_approve_scripts`, `auto_approve_installs`, `proactive_enabled`, `stuck_detection_enabled`, `max_triggers_per_session`, `same_type_cooldown_seconds`, `max_active_entries` and `deprecation_days`.
- **Readers:** none. `get("evolution"` and `["evolution"]` on a config have 0 non-test hits. Each subkey occurs once in the tree, here; `max_retries` hits elsewhere are unrelated locals. The last reader was removed by `14e6933fb` (2026-10-17, *"Remove the override and the config keys"*), which left this block behind. `PUT /api/settings` still accepts `evolution`, because writable keys are derived from `DEFAULT_CONFIG` (`routers/settings.py:56-62`), so the dead block is writable.
- **Action:** delete the block.
- **Must change with it:**
  - `backend/skills/s_self-evolution/SKILL.md:64-72` documents a "Config" table: `enabled` "Kill switch", `max_triggers_per_session`, `promotion_threshold` (not even in `DEFAULT_CONFIG`), `deprecation_days` "Days idle before retirement candidate". None of it is real. `deprecation_days` also contradicts AGENT R24: a correction never ages out. Delete the section.
  - The comment at `desktop/src/services/settings.ts:33`.
  - An install's `config.json` may still hold `"evolution"`. It is merged in on load (`app_config_manager.py:296`) and returned by GET. That is harmless, and readers ignore it.
- **Risk:** none.

### D1-05 Per-agent DB columns with no runtime effect

- **Where:** the `agents` table at `backend/database/sqlite.py:2285-2316`, the schema at `backend/schemas/agent.py`, and the frontend types at `desktop/src/types/index.ts` and `services/agents.ts`.

| Column | Evidence | Action |
|---|---|---|
| `system_prompt` | `prompt_builder.py:1525` sets `agent_config["system_prompt"] = ""` before every build, so the stored value never reaches the model | Drop from schema, API and types |
| `mcp_ids` | only read for a count at `routers/system.py:205`; MCPs come from files (`mcp_config_loader`) | Drop (and the count) |
| `working_directory` | create writes `None` (`routers/agents.py:151`); 0 agent readers (the workspace comes from `initialization_manager`) | Drop |
| `enable_safety_checks` | create forces True; only `skill_creator.py:114` writes it; 0 readers | Drop |
| `enable_file_access_control` | 0 runtime readers | Drop |
| `sandbox_enabled` | `prompt_builder.py:1144` says *"legacy no-op (kept for migration safety, never read)"*; written only by the migration at `sqlite.py:4025-4030` | Drop from schema |
| `sandbox` | written only by `scripts/generate_seed_db.py`; `schemas/agent.py:68` marks it DEPRECATED | Drop |
| `is_default` | returned in responses only; deletion is keyed on `id == 'default'` (`agents.py:281`) | Drop |
| `status`, `user_id` | 0 behaviour readers (`user_id` is only indexed) | Drop |

- **Must change with it:** `scripts/generate_seed_db.py:120-144` (the seed), the corresponding test assertions, and the frontend `Agent` type. Columns stay in SQLite, and readers ignore them.
- **Risk:** low, given that D1-02 removes the only editor.

### D1-06 Unread `Settings` fields in `backend/config_settings.py`

- **Where:**
  - `jwt_secret_key`, `jwt_algorithm`, `access_token_expire_minutes`, `refresh_token_expire_days` (`:65-69`), plus the JWT secret generation in `get_settings` (`:101-103`)
  - `rate_limit_per_minute` (`:83-84`)
  - `database_type` (`:56-57`)
- **Readers:**
  - The JWT fields have 0 readers outside `config_settings.py`.
  - `rate_limit_per_minute` has 0 readers as a `Settings` field. The live per-channel column of the same name is a different thing (D4-02).
  - `database_type` is read only by the log line at `main.py:1073`; `database/__init__.py:24` always builds SQLite.
- **Action:** delete all seven fields and the log line.
- **Must change with it:**
  - Drop `DATABASE_TYPE=sqlite` from `backend/desktop_main.py:566-567`, `dev.sh:136`, `desktop/scripts/dev-with-backend.sh:57`, `desktop/scripts/build-backend.sh:194` and `backend/scripts/verify_build.py:299`.
  - Drop the JWT, RATE_LIMIT and DATABASE_TYPE lines from `backend/.env.example`. Its comment *"still used for session tokens"* is false.
- **Risk:** none.

### D1-07 `users` table references

- **Where:** `backend/database/sqlite.py:2401-2411` (DDL), `:2756` (table object), `:4593-4595` (property); `backend/database/base.py:70-72`.
- **Readers:** `db.users` has 0 callers, and nothing inserts into `users`.
- **Action:** delete the table object, the property and the base declaration. Keep the `CREATE TABLE IF NOT EXISTS` (or drop it for new DBs only); an existing table stays.
- **Risk:** none.

### D1-08 `channels.api_keys` column

- **Where:** `sqlite.py:2508`.
- **Readers:** none.
- **Action:** drop from the schema models and the API. The column stays.
- **Risk:** none.

### D1-09 `hive_instances` columns only ever written as NULL, and `hive_type`

- **Where:** `ssh_key_name`, `seed_data` and `shared_content`, written as `None` at `routers/hive.py:630-635` and `hive/fleet.py:74-76`. `hive_type` is written (`'shared'` by the UI default, `'my'` by the fleet) and copied at `fleet.py:337`.
- **Readers:** 0 branches on any of the four.
- **Action:** remove the writes and the request fields; the columns stay. `owner_name` is display-only but shown (`hiveComponents.tsx:266`), so keep it.
- **Risk:** low.

### D1-10 Unread scheduler defaults and state counters (plus one live crash)

- **Where:**
  - `SchedulerDefaults.max_age_hours`, `dedup_window_days`, `relevance_threshold` and `max_active_feeds` (`backend/jobs/models.py:211-214`), seeded at `core/swarm_workspace_manager.py:386-391`. None has a reader. The feeds use `_DEFAULT_AGE_H` and `_MAX_AGE_H` (`core/inbox/sources/feeds.py:35-36`), which also makes `max_age_hours` a D3 copy.
  - The seed and the model disagree on `max_active_feeds` (20 vs 15).
  - `SchedulerState.monthly_tokens_used`, `monthly_spend_usd` and `monthly_reset_date` (`models.py:202-204`) are only reset or printed (`executor.py:1175-1178`, `scheduler.py:671`). `routers/jobs.py:196` builds spend from the usage ledger instead.
  - `load_feeds` (`scheduler.py:46-60`) is used only by `validate_config` (`:733-750`).
- **Live defect found in passing:** `toggle_job` (`jobs/scheduler.py:712-730`) iterates `(JOBS_FILE, USER_JOBS_FILE)`, and `JOBS_FILE` is defined nowhere: `jobs/paths.py` defines only `USER_JOBS_FILE`. So `python -m jobs.scheduler --enable/--disable` (`:792-805`) raises `NameError`.
- **Action:**
  - Delete the four defaults (keep `max_daily_agent_tasks` until D4-01 decides it), the three state counters with their reset code, and `load_feeds`.
  - Fix `toggle_job` to use `USER_JOBS_FILE` only, or delete the `--enable/--disable` CLI if nothing documents it.
- **Must change with it:** the seed block, and the `state.json` readers (old keys are ignored).
- **Risk:** low.

### D1-11 Unread `bindings.yaml` delivery-contract fields

- **Where:** `backend/core/ddd_bindings.py:143-147`.
  - `version_set`, `deploy_pipeline` and `refresh_policy` are optional and have 0 readers. They appear only in a doc table at `swarm_workspace_manager.py:479`.
  - `review_path` and `auto_send` are **required** and also have 0 behaviour readers. They are only templated by `code_host_profiles.py:18-19, 128-129, 198-202` and `local_binding.py:62`.
- **Action:**
  - Delete the three optional fields.
  - Make `review_path` and `auto_send` optional, then delete them in the same change. `extra="allow"` (`ddd_bindings.py:139`) means old files that carry them still load.
- **Must change with it:**
  - `ContractTemplate` in `code_host_profiles.py:128-129`. Because profiles use `extra` forbidden, a toolkit profile that still sets these keys would then be refused. Either keep them accepted-and-ignored in the profile model or announce the change to toolkit owners.
  - `s_project-manager/SKILL.md:578`, which describes "auto-send if clean", a feature that does not exist.
- **Risk:** low-medium, because of the profile parse.

### D1-12 Backup `schedule`

- **Where:** stored at `backend/core/backup_manager.py:366, 671, 676-686`; shown at `desktop/src/components/settings/BackupTab.tsx:102-103`; accepted by `system.ts:310-315` `updateBackupConfig`, but never passed.
- **Readers:** the backup loop at `core/lifecycle_manager.py:1550-1562` uses a fixed 24 h and never reads `schedule`.
- **Action:** delete the field, the display and the parameter. Stored `backup_state.json` values are ignored.
- **Risk:** none.

### D1-13 `lastWorkspaceScope` persistence

- **Where:** `desktop/src/contexts/LayoutContext.tsx:81-93, 102-104, 126-129, 140-152`.
- **Readers and writers:** read at `:103` and passed to `ExplorerToolbar.tsx:43-57, 210`. The setter fires only from `validateWorkspaceScope`, which has no caller, so the stored value can only be a leftover.
- **Action:** delete the persistence and `validateWorkspaceScope`, and use the default scope.
- **Risk:** low.

### D1-14 `anthropic_base_url` (Anthropic-direct is retired)

- **Where:**
  - `app_config_manager.py:96`
  - reader `core/claude_environment.py:252-257`, which sets or pops `ANTHROPIC_BASE_URL`
  - `routers/system.py:328, 341, 347-351` (the verify-auth override)
  - `routers/settings.py:359-361`
  - the frontend type `services/settings.ts:62`
- **Writers:** no UI sends it: the frontend grep finds only the type.
- **Effect:** Brain decision `fe250501` says *"Anthropic-direct API keys dropped; chat always runs on Bedrock"*. `claude_environment.py:206` always sets `CLAUDE_CODE_USE_BEDROCK=true`, and the Bedrock route is redirected through `ANTHROPIC_BEDROCK_BASE_URL` (`bedrock_thinking_gateway.py:109`). It is likely, but not verified against the CLI here, that `ANTHROPIC_BASE_URL` has no effect on a Bedrock session.
- **Action:** delete the key, the override, the empty-string handling and the type. Keep the unconditional `os.environ.pop("ANTHROPIC_BASE_URL", None)`, so a stray value from the user's shell still does not reach the CLI. Also delete the unused typed field `awsCredentialsConfigured` (`settings.ts:63`).
- **Risk:** low.

### D1-15 `ada_account` / `ada_role` in PUT `/api/settings` payloads

- **Where:** `desktop/src/components/settings/AuthConfigPanel.tsx:98-101`.
- **Readers:** none. The keys are not in `DEFAULT_CONFIG`, so `settings.py:348` drops them, and the verify override list (`system.py:346-351`) ignores them too.
- **Action:** stop sending them. Keep the inputs, which build the command text at `:367-369`.
- **Risk:** none.

### D1-16 `voice_transcribe.DEFAULT_REGION`

- **Where:** `backend/core/voice_transcribe.py:48-49`.
- **Readers:** none. The live copy is `voice_synthesize.py:57` `voice_region()`.
- **Action:** delete.
- **Risk:** none.

### D1-17 Orphan i18n keys for a sandbox toggle that no longer exists

- **Where:** `sandboxEnabled` and `sandboxEnabledDescription` in the en/zh locales (`:752-753`).
- **Readers:** no component.
- **Action:** delete.

### D1-18 `aws_bearer_token` in `SECRET_KEYS` — **keep** (listed so it is not deleted by mistake)

- **Where:** `app_config_manager.py:61`. It has no reader, but its presence keeps any value an old version stored out of `GET /api/settings`. Same reasoning as the commented `anthropic_api_key` at `:68-70`.
- **Action:** keep, with that reason in the comment.

### D1-19 `GET /api/agents/models` and `listModels`

Folded into D1-02.

### D1-21 `SchedulerDefaults` / `Job.category`

- **Where:** `user-jobs.yaml` `category`.
- **Values:** always `"user"`, so this is D2-level. It is too small to act on; delete it with D1-10 if convenient.

---

## D2 — constant (one branch is dead)

### D2-01 `SWARM_RESUME_VIA_QUERY` — hard-wire ON

- **Readers:** `backend/core/prompt_builder.py:1938-1968` (ON: the resume block rides the query; OFF: the legacy append to `system_prompt`) and `core/retry_manager.py:877-885`.
- **Writers:** always `"true"`: `swarmai_backend.sh:154` (macOS), `hive/swarmai-hive.service:37`, `backend/hive/ssh_provisioner.py:1065` and `hive/agentcore/supervisor.py:245`. No writer sets it off.
- **Finding:** the Windows/Linux desktop backend (Tauri `spawn_subprocess`, `desktop/src-tauri/src/lib.rs:2286-2288`) and `dev.sh` do **not** set it. So those installs run the legacy path the strangler was meant to retire. The flag is both constant and a cross-platform divergence.
- **Action:** delete the flag and the legacy `else` branch, and keep the ON body.
- **Must change with it:**
  - The four writers.
  - The docstrings at `session_unit.py:802`, `session_router.py:774, 5616` and `prompt_builder.py:1477`.
  - Tests that set or unset the variable.
- **Risk:** medium. This changes behaviour on Windows, Linux and dev: they move to the path macOS and Hives already run. It needs a resume smoke test on one of them.

### D2-02 `use_bedrock`

- **Where:** `app_config_manager.py:78`.
- **Writers:** every UI writer sends `true`: `services/awsAccount.ts:231`, `ConnectAccount.tsx:938` and `AuthConfigPanel.tsx:91`. `aws_account.retire_anthropic_direct` (`core/aws_account.py:1239-1256`) rewrites an old `false` to `true` at startup.
- **Readers:**
  - `claude_environment.py:204-206` ignores it: it always sets Bedrock.
  - `session_unit.py:3374, 3383` and `agent_defaults.py:269` use it in log lines only.
  - `routers/system.py:324, 337` puts it in the verify config.
  - `AgentFormModal.tsx:69` reads it, and that component is dead (D1-02).
- **Action:**
  - Delete the key, the writers' `use_bedrock: true`, the log mentions and the verify field.
  - Keep `retire_anthropic_direct`'s read of the stored value: it is the migration for old installs.
- **Risk:** low.

### D2-03 `steer_busy_send`

- **Where:** `app_config_manager.py:135-138`, read at `core/session_router.py:4880-4890`.
- **Writers:** no UI and no code writes it.
- **Person's decision:** recorded in the key's own comment: *"XG 2026-10-26: no way back, problems are fixed forward."*
- **Finding:** besides being dead as a switch, `_steer_enabled` turns steer **off** whenever config is unreadable (`except … return False`). That is a fallback that hides a fault.
- **Action:** delete the key and `_steer_enabled`, and treat steer as always on.
- **Must change with it:** the HLD flowchart node "steer 开关开着？" in Brain design `2026-10-27-human-agent-supervision-hld.md` §13 (Brain doc, not repo); the repo design doc `chat-steer` if it mentions the switch.
- **Risk:** low.

### D2-04 `bedrock_thinking_gateway` switch (keep the module)

- **Where:** `app_config_manager.py:93-95`, read at `core/bedrock_thinking_gateway.py:100`.
- **Writers:** none. The module's EXIT note (`:33-34`) says *"set `bedrock_thinking_gateway: false` and delete this module + route"*. In other words, the switch exists only for a moment at which the right move is deletion anyway.
- **Action:** delete the key and the check, and reword EXIT as "delete this module and route once the CLI sends `display` on Bedrock". The module stays: the upstream bug (anthropics/claude-code#63358) is the reason it exists.
- **Must change with it:** `prompt_builder.py:2143` mentions the switch; tests that set it false.
- **Risk:** none.

### D2-05 Sandbox tunables

- **Where:** `sandbox_auto_allow_bash`, `sandbox_excluded_commands`, `sandbox_allow_unsandboxed` and `sandbox_allowed_hosts` (`app_config_manager.py:125-128`), read only inside `get_sandbox_settings` (`prompt_builder.py:1162-1168`), which runs only when `sandbox_enabled_default` is true.
- **Writers:** no UI. The frontend grep finds 0 hits for every sandbox key, and only the orphan i18n of D1-17 remains.
- **Finding:** `sandbox_enabled_default` is `False` and nothing changes it, so the whole function is dead today. However, the approval redesign another run is carrying (`docs/design/2026-12-16-approval-model-redesign.md` lines 24, 64-65, 176, 196) names owner-session Bash under the OS sandbox as the future L1 boundary, explicitly *"not opened this phase"*.
- **Action:**
  - Fold the four tunables into module constants at their current defaults (D2).
  - Leave `sandbox_enabled_default` and `get_sandbox_settings` to that redesign, which owns whether the sandbox turns on. If it decides "never", delete both.
- **Must change with it:** `backend/tests/test_sandbox_defaults.py` and `test_prompt_builder_properties.py` (the tunable cases), and the comment at `config_settings.py:91-92`.
- **Risk:** low. Coordinate with the approval-redesign run before touching `sandbox_enabled_default`.

### D2-06 `sandbox_additional_write_paths`

- **Where:** `app_config_manager.py:107`, read by `prompt_builder.additional_dirs` (`:85-110`).
- **Writers:** no UI.
- **Finding:** the default `"~/.swarm-ai/"` only repeats the app data dir, which code always adds first (the function's own docstring says so). The name says "sandbox", but the value is used for `add_dirs` in every session.
- **Action:** delete the key; `additional_dirs` becomes app data dir plus worktree roots.
- **Risk:** medium-low. A person who hand-added extra paths to `config.json` would lose them. Before deleting, check the person's `config.json` (not reachable from this Hive). If it holds anything beyond `~/.swarm-ai/`, keep the key under an honest name (`additional_dirs`), with the old key read once as a migration.

### D2-07 `inbox_pull_window` (hidden key; see also D4-04)

- **Where:** read at `core/inbox/runner.py:146-153`, defaulting to `DEFAULT_WINDOW = (07:00, 22:00)` (`:93`).
- **Writers:** none. It is not in `DEFAULT_CONFIG`, so `PUT /api/settings` drops it (`WRITABLE_KEYS` comes from `DEFAULT_CONFIG`). No UI and no code writes it; only a hand edit could.
- **Action:** delete the key read, and decide the window under D4-04.
- **Risk:** none.

### D2-08 `SWARMAI_SELF_HEAL`

- **Where:** `core/session_healing.py:778-830`: `parse_self_heal_mode` and the `"0"` and `"canary"` modes, with `_canary_session_id`. Gated at `session_unit.py:3144-3150`.
- **Writers:** only `com.swarmai.backend.plist.template:52-53`, which sets `"1"`, the default. Nothing sets `0` or `canary`.
- **Action:** delete the env read, the canary mode and the plist entry; self-heal is always on.
- **Must change with it:** 7 test references.
- **Risk:** low.

### D2-09 `FEATURE_CHECKS_BLOCK` / `Settings.feature_checks_block`

- **Where:** `config_settings.py:51-54`, read at `core/run_protocol/engine.py:2892`.
- **Writers:** none; the one other occurrence is the comment.
- **Action:** hard-wire blocking. Readers of the recorded `blocking` field in stored run events (`run_protocol/events.py:210`, `feature_map/pipeline.py:20`) keep reading old records unchanged.
- **Risk:** low.

### D2-10 `SWARMAI_ROLE=reference`

- **Where:** `core/app_role.py:24-38`.
- **Writers:** no provisioner writes `SWARMAI_ROLE`, although two design docs say one does. Only tests set it (11 references).
- **Action:** `is_worker()` becomes `SWARMAI_MODE == "hive"`; delete `REFERENCE`.
- **Risk:** medium-low. Confirm with the person that no hand-run "reference" showcase Hive exists.

### D2-11 Env tunables nobody sets (keep the constant, drop the `os.environ.get`)

Each name occurs exactly once in the repo (the memory pair 3 and 2 times, all in one file), with 0 tests:

| Variable | Location |
|---|---|
| `SWARMAI_MEMORY_EVICT_PCT`, `SWARMAI_MEMORY_CIRCUIT_BREAKER_PCT` | `lifecycle_manager.py:93-101` |
| `TOOL_RESULT_TRUNCATION_LIMIT` | `tool_summarizer.py:46-53` |
| `MAX_BUFFER_SIZE` | `prompt_builder.py:2767` |
| `SWARMAI_HIVE_BUCKET_FILE` | `swarm_out_bridge.py:82` |
| `SWARMAI_GITHUB_REPO` | `backend/hive/provisioner.py:47` |
| `CLAUDE_AGENT_SDK_VERSION` | `main.py:222`, tests only |
| `SWARM_PRESERVE_DIR` | `preserve.py:96`, tests only, which can monkeypatch the constant |

**Action:** replace each with a constant. **Risk:** none.

### D2-12 Per-request `enable_mcp` / `enable_skills` on desktop chat

- **Where:**
  - `desktop/src/pages/ChatPage.tsx:596` `const enableMCP = true;`
  - `:592` `enableSkills` derived from the selected agent
  - sent at `turnControls.ts:152-157, 349-354, 450-462, 518-522`
  - consumed at `routers/chat.py:544-545`, then `prompt_builder.py:2529-2548`, `hook_builder.py:726` and `mcp_config_loader.py:571`
- **Finding:**
  - `enable_mcp` is always `true` from the desktop.
  - `enable_skills` changes nothing for the default agent. `hook_builder.py:726` checks it only when `allow_all_skills` is false, and `global_user_mode` (default True, `:707-712`) forces `allow_all_skills=True`.
- **Action:** remove both request fields and their schema entries. Desktop always loads MCP; skill access follows the agent's own flags. Channels pass their own value; see D4-03.
- **Risk:** low.

### D2-13 Default-agent values of per-agent flags

For the only agent the product uses (`default`), the following are fixed by `agent_defaults.py` and `desktop/resources/default-agent.json`: `permission_mode` (bypassPermissions), `enable_tool_logging` (False, `:184`), `global_user_mode` and `enable_human_approval` (True), and `plugin_ids`/`allowed_skills` (emptied by `global_user_mode`). They are kept only for custom agents created through the raw API (D1-02).

**Action:** none beyond D1-02/D1-05. Listed so a later run does not mistake them for live per-agent choices.

### D2-14 `deployment_context` and `auth_method` are writable through PUT `/api/settings` without value checks

The UI writes them only through the checked `POST /system/auth-method`. See D3-05.

---

## D3 — duplicate (name both, say which stays)

### D3-01 `SWARM_COGNITION_OFF` vs `SWARM_KNOWLEDGE_RESTRICTED`

- **Where:**
  - Both are refused by the same command: `core/knowledge_cli.py:45-54, 412-419` (exit 3, different messages) and `scripts/swarm_out.py:1152-1156`.
  - `SWARM_KNOWLEDGE_RESTRICTED` is set for non-owner channel sessions (`prompt_builder.py:2827-2831`).
  - `SWARM_COGNITION_OFF` is set for any channel conversation where recall is not allowed (`prompt_builder.py:560-575`), which covers every non-owner case.
- **Keep:** `SWARM_COGNITION_OFF` (the broader and newer judgment).
- **Delete:** `RESTRICTED_ENV` and its set-site.
- **Risk:** low. Check that `_channel_recall_allowed` is false for every session that has `_channel_sender_dir`; the recall rule says only the owner's private chat recalls.

### D3-02 `SWARMWS` vs `SWARM_WORKSPACE` (env)

- **Where:** `config.py:86` and six skill-script copies loop over both names.
- **Writers:** only eval and probe scripts (`eval_runner.py:686`, `probe_pipeline.py:63`) and 18 test sets in 14 files.
- **Keep:** `SWARM_WORKSPACE`.
- **Must change with it:** the loops, those writers and the test fixtures.
- **Risk:** low.

### D3-03 `SWARMAI_PORT`-only readers vs `SWARM_BACKEND_PORT` / `daemon_api.resolve_port()`

- **Readers:** `todo_db.py:418`, `scripts/swarm_out.py:107, 1005`, `recommend_systems.py:45`, `run_protocol/child_cli.py:64` and `migrate_followups_to_todos.py:660` read `SWARMAI_PORT` alone, defaulting to 18321.
- **Finding:** `dev.sh` does not set `SWARMAI_PORT`, so on dev (port 8000) these talk to the wrong port. `jobs/handlers/session_health_probe.py:24` (`SWARMAI_HEALTH_BASE`, hard-coded 18321 at import) has the same defect.
- **Keep:** `resolve_port()`. Replace these reads with it.
- **Risk:** low. This is a fix as well as a deletion.

### D3-04 `SWARMAI_BACKEND` vs `SWARM_REPO_ROOT`

- **Where:** `SWARMAI_BACKEND` at `s_ddd-distribute/distribute.py:33-36`; `SWARM_REPO_ROOT` at `s_estimate-tokens estimate_tokens.py:54, 98` and `s_library library.py:33`. Neither is set by the product.
- **Keep:** `SWARM_REPO_ROOT`. Or delete both, since `"$SWARM_BACKEND_BIN" py` already locates the backend.
- **Risk:** none.

### D3-05 `auth_method` written twice per sign-in

- **Where:**
  - Unchecked: through PUT `/api/settings` (`AuthConfigPanel.tsx:91-97, 119`, `ConnectAccount.tsx:938, 947`, `services/awsAccount.ts:231`).
  - Checked, and re-deriving the account: immediately after, through `POST /system/auth-method` (`routers/system.py:423-440`).
  - `deployment_context` is likewise PUT-writable with no check (`settings.py` derives writable keys from `DEFAULT_CONFIG`), though nothing sends it there.
- **Keep:** `POST /system/auth-method`.
- **Action:** drop `auth_method` (and `use_bedrock`, per D2-02) from the three PUT payloads, and add `auth_method` and `deployment_context` to a protected key set next to `_PERSON_ONLY_KEYS` (`settings.py:53-62`).
- **Must change with it:** `test_settings_router.py` cases that PUT `auth_method`.
- **Risk:** low.

### D3-06 `swarm_out_private_hosts` vs the binding's `kind: internal` and toolkit code-host profiles

- **Where:** `app_config_manager.py:139-143`, read at `core/task_spec.py:125-134, 170-183`.
- **Writers:** no UI, no tests, not in Human settings; hand edit or raw PUT only.
- **The same job is done by:**
  - A binding's `kind: internal` (`task_spec.py:177-179`), which is already a reason in `private_needs`.
  - The internal toolkit's code-host profiles (`core/code_host_profiles.py:58-62, 395-405`). These match clone hosts with the very same `_private_host` rule and set `kind: internal` for matching repositories.
- **Keep:** binding `kind` plus profiles.
- **Delete:** the key, `private_hosts()`, and the `_private_host` call in `private_needs`. Keep `_private_host` itself: profiles and `ship_policy.py:474-476` use it.
- **Risk:** low-medium. A public user without a toolkit then marks a private repository by `kind: internal` in its binding, which `bind` already supports. If the person does use this key today (check their `config.json`), migrate each pattern into a toolkit profile.

### D3-07 `allow_all_skills` vs `global_user_mode`

- **Where:** `hook_builder.py:704-712` (`global_user_mode` forces `allow_all_skills=True` and empties the lists); `routers/agents.py:120-124, 236-240` (PUT forces the same).
- **Keep:** `allow_all_skills` as the one flag, with `global_user_mode` folded into it. Or, if D1-02 lands, both become constants for the default agent and the per-agent pair can go together.
- **Risk:** low.

### D3-08 Agent `model` column vs `config.json` `default_model`

- **Where:** for the default agent, PUT moves `model` into `default_model` (`routers/agents.py:130-133, 248-251`), and the column is ignored (`agent_defaults.py:203-206` does not layer it).
- **Keep:** `default_model` (the Settings › AI & Models editor).
- **Action:** goes with D1-02.

### D3-09 `enable_web_tools` / `enable_bash_tool` / `enable_file_tools` defaults disagree

- **Where:** schema web=False (`sqlite.py` `agents` DDL), runtime default True (`prompt_builder.py:1010-1014`), frontend `?? false` (`services/agents.ts:42`).
- **Action:** goes with D1-02/D1-05. If custom agents stay, one default is defined in one place.

### D3-10 `aws_region` editors

- **Where:** three editors.
  - Desktop: `AwsAccountTab.tsx:125-137`.
  - Hive web UI only: `AuthConfigPanel.tsx:342-346`.
  - `ConnectAccount.tsx:938`, the Bedrock key form, which re-sends the region it was opened with on every key save.
  - Account connect also writes it (`aws_account.py:636`).
- **Keep:** `AwsAccountTab` on desktop and `AuthConfigPanel` on the Hive web UI (one each by platform).
- **Action:** stop the Bedrock key form from re-sending `aws_region`.
- **Risk:** none.

Duplicates **checked and not counted**, so they are not deleted by mistake:
- `backend/core/daemon_guard.py` vs `desktop/resources/daemon/daemon_guard.py` is a deliberate copy made by `desktop/scripts/sync-guardian-assets.sh:25`.
- `worktree_inplace_markers` in config vs the toolkit profile's in-place markers: both are live, and the person decided the Human settings tab edits the config list inline.
- `ConnectAccount` opened from three places (AwsAccountTab, SwarmOutSettings, HiveGuide) is one editor, not three.
- Bot policy switches vs JSON editor in `BotSettingsPanel.tsx:190, 483` touch out-of-scope `bots/policy.py`, so they are left to that run.

---

## D4 — self-made rule

None of these is asked for by `backend/context` SOUL/AGENT or by a recorded decision of the person (Brain searched for each; results below).

### D4-01 `max_daily_agent_tasks` (20 in the model, 50 in the seed)

- **Where:** `backend/jobs/executor.py:1566-1578`, used at `:239, 269`; `jobs/models.py:215`; seed at `swarm_workspace_manager.py:391`.
- **What it blocks:** after N jobs of **any** type finished today, every `agent_task` job is refused. Its own comment says *"rough count — includes all job types"*. The two defaults disagree, and no UI shows or changes it.
- **Action:** delete the check and the field. Cost protection for agent jobs already exists where it is measured (the usage ledger, `routers/jobs.py:196`).
- **Risk:** low-medium. A runaway job schedule is then bounded only by the schedule itself, which the person writes.

### D4-02 Channel `rate_limit_per_minute` (10/min, schema range 1–100)

- **Where:** `channels/gateway.py:1452-1471`; `schemas/channel.py:14, 32`; `routers/channels.py:65, 135, 236-237`.
- **What it blocks:** a non-owner sender's 11th message in a minute gets "You are sending messages too quickly". The owner is exempt.
- **Who changes it:** API only. `ChannelConfigForm` sends only tokens; `services/channels.ts:47, 65` passes the field through.
- **Recommendation:** **keep**. It is an abuse and cost guard on a surface strangers can reach, which fits P7 (*a gate guards … an off-machine side effect … and leaves normal work a way through*). Listed because it is a limit with no editor. If kept, drop the API field and make it a constant, which also removes D2-level configurability nobody uses.

### D4-03 Channel `enable_skills` / `enable_mcp` default off, no editor

- **Where:** `channels/gateway.py:1796-1797` (DB default 0, `schemas/channel.py:15-16`), then `mcp_config_loader.py:571-572`. With `enable_mcp=False` the loader returns **no MCP servers at all**, including the `channel` tier (`channel_file_sender`, `send_file`) that exists only for channel sessions.
- **Who changes it:** API only; no UI.
- **Finding:** `enable_skills` changes nothing for the default agent (D2-12). `enable_mcp=False` silently disables the channel's own tools. The tiering (`always` / `channel` / `ondemand`, `mcp_config_loader.py:508-537`) and `restricted_session_policy` already decide what a non-owner channel session may use.
- **Action:** delete both columns' effect: channels load MCPs by tier like any session, and keep the columns in SQLite.
- **Risk:** medium. This changes what a channel session can call. It needs a check that `share_with_trusted` and the tier rules keep non-owner sessions to the intended set (`mcp_config_loader.py:524-537`), and a channel smoke test.

### D4-04 Inbox pull window 07:00–22:00

- **Where:** `core/inbox/runner.py:93, 146-153, 242, 285, 444`.
- **What it blocks:** no channel pull outside 07:00–22:00 local time. Night mail is pulled at 07:00.
- **Brain:** `6fe4b662` records the behaviour as a model ("expected behaviour, not a fault"); no decision of the person asks for it.
- **Action:** delete the window, so sources pull at their own interval. The stall measure (`inbox_sources.failing_s`, Brain decisions `106f0467` / `0967c2ae`) is defined as *window time* covered by failures. With no window it becomes wall time: the same function with a 24 h window.
- **Must change with it:** `source_health.streak_seconds` (`runner.py:444`) and `next_delay`. Tests: `test_inbox_runner.py:191-199`.
- **Risk:** medium-low. There are more pulls per day, which rate-limited sources such as Slack absorb through their existing backoff. Since the Brain has no stated reason for the window, ask the person in one line before deleting.

### D4-05 `review_path` / `auto_send` required by `bindings.yaml`

- **Where:** `ddd_bindings.py:146-147`. A binding missing either fails `load_bindings`, yet nothing reads them (D1-11).
- **Action:** make them optional, then delete them (as D1-11).

### D4-06 Turn caps: `DESKTOP_MAX_TURNS = 5000`, `CHANNEL_MAX_TURNS = 100`

- **Where:** `core/session_healing.py:88-89`, applied at `prompt_builder.py:2860-2879`. The comment at `agent_defaults.py:165` says "500", which is stale.
- **Finding:**
  - The desktop value is a fallback nobody reaches: the turn ends when the work ends.
  - The channel cap ends a channel turn mid-work at 100 tool rounds. No product rule or recorded decision asks for either. AGENT/SOUL say a budget belongs to model *review loops* (P5), not to a user's turn.
- **Action:**
  - Delete the desktop fallback: pass no `max_turns`.
  - Keep or delete the channel cap on the person's word. It bounds an unattended stranger-reachable session, a P7-type reason, but it is unstated.
  - Fix the stale "500" comment either way.
- **Risk:** low for desktop, and the person's decision for channel.

### D4-07 `deprecation_days` / `max_triggers_per_session` in the s_self-evolution skill doc

Documented as live rules ("Days idle before retirement candidate", "Per-session cap") but read by nothing (D1-04). The first contradicts R24. Deleting the doc section is D1-04's change.

**Checked and not self-made** (keep):
- `MAX_HIVES = 8` (`backend/hive/accounts.py:51`, "XG-decided guard").
- `hive_idle_stop_minutes` (person-visible in Swarm Out settings).
- The channel empty-allowlist-denies rule (`gateway.py:2802-2808`, an access boundary).
- The `pipeline.toml` `_MAX_TRAILER` 200 chars (input validation).
- Job file-write tools always stripped (`scheduler.py:84-90`, the protected-paths boundary of commit `29ffb4943`).

---

## Keep, with reason (look like candidates, are not)

| Item | Where | Why it stays |
|---|---|---|
| `SWARM_GATE_FORCE` | `core/gate_force.py:43, 63` | Product-documented operator bypass (SELF.md, AGENTS.md:228, 372) |
| `internal_toolkit_dir`, `hive_agentcore_image` | `app_config_manager.py:115-120, 158-161` | Person-only by design (`_PERSON_ONLY_KEYS`, `_ELASTIC_HIVE_KEYS`); shown read-only in Human settings per the person's "one editor" decision |
| `hive_agentcore_image_managed` | `:162-166`, `hive/agentcore_provisioner.py:101` | Written by the Host to tell its own image from the person's choice; live |
| `hive_elastic_standby`, `hive_elastic_account` | `:167-173` | Swarm Out settings edits them (`SwarmOutSettings.tsx:827-851`); live |
| `thinking_mode` `enabled`/`disabled` | `app_config_manager.py:91`, `prompt_builder.py:2153-2223` | Older models in `available_models` accept them; downgraded per model |
| `deployment_context` | `aws_account.py:759`, `system.py:437` | Live; only its PUT writability is a defect (D3-05) |
| `ui_language` (two stores) | `GeneralTab.tsx:25`, `syncUiLanguage.ts:11-17` | localStorage is the source, config mirrors it for the Inbox's own sentences; deliberate |
| `SECRET_KEYS` `anthropic_api_key` / `aws_bearer_token` | `app_config_manager.py:61, 70` | Keep old stored secrets out of GET responses |
| `_run_legacy_migrations`, `core/mcp_migration.py`, `skill_migration.py`, `mcp_servers` table | `sqlite.py:3973-4335`; `mcp_migration.py` (137 lines) | Carry old installs forward without deleting stored data. They can go only once no DB older than `user_version` 1 (before 2026-04-09) can exist; that cut-off needs the person's word, not grep |
| `channels.blocked_senders` / `access_mode` | `gateway.py:2802-2813` | Access control, API-set; no UI but load-bearing |
| `SWARMAI_MODE`, `SWARMAI_CARRIER`, `SWARM_APP_SESSION_ID`, `SWARM_CALLER_KEY`, `SWARM_BACKEND_BIN`, `SWARM_BACKEND_PORT`, `SWARM_DATA_DIR`, test seams `SWARM_WORKTREE_ROOT` / `_LEDGER`, `SWARM_SESSION_WORKTREE_ROOT`, `SWARM_FEATURE_MAP_RUNTIME`, `FEATURE_MAP_*`, `SWARM_MEDIA_TOOLS` | various | Internal plumbing set by the product for its own children, or documented test seams (full table in the env sweep below) |
| Every `.swarmai/pipeline.toml` key | `core/repo_pipeline_config.py` | All read (`landing.*`, `worktree.*`, `hive_return.protected`, `checks.reads`, `ship.*`); `ship.guarded`/`suppressions` are already ignored |
| `notify-channels.yaml` keys, MCP file keys | `s_notify/notify.py:61-343`, `mcp_config_loader.py` | All read |

### Env sweep reference (all `SWARM_*` / feature env names, condensed)

Plumbing and documented seams are kept as above. The candidates are in D1-03, D2-01, D2-08 to D2-11, and D3-01 to D3-04. Variables only read by tests or by vendored upstream code (`MV_*`, `POLLINATE_*`, `KIROCREW_*`, `HYPOTHESIS_PROFILE`) are skill- or test-local and out of this area. `CLAUDE_CODE_*` and `ENABLE_PROMPT_CACHING_1H*` are seeded for the CLI with `setdefault` (`claude_environment.py:262-344`); they are the CLI's contract, not ours.

---

## Order for the deleting run (what waits for what)

1. **Independent, any order, each its own commit:** D1-01, D1-03, D1-04, D1-06 to D1-17, D2-03, D2-04, D2-07, D2-08, D2-09, D2-11, D3-02, D3-03, D3-04, D3-10.
2. **D1-02 first, then D1-05, D2-12, D2-13, D3-07, D3-08, D3-09** (they lose their last editor with D1-02).
3. **D2-02 together with D3-05** (both touch the same three PUT payloads).
4. **Need a smoke test on a real platform:** D2-01 (Windows, Linux or dev resume), D4-03 (channel session).
5. **Need the person's one-line answer before deleting:**
   - D2-06 and D3-06 (does their `config.json` hold values?)
   - D2-10 (any hand-run reference Hive?)
   - D4-04 (pull window)
   - D4-06 (channel cap)
   - the legacy-migration cut-off.
6. **Coordinate with the approval-redesign run:** D2-05 (`sandbox_enabled_default`).

No new rule, check or setting is proposed anywhere in this list. Every action removes one, or folds two into one.
