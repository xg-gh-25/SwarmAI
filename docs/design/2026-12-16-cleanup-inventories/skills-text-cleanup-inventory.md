---
title: skills-text-cleanup-inventory
created: 2026-12-16
updated: 2026-12-16
project: SwarmAI
status: inventory (input to docs/design/2026-12-16-swarmai-cleanup-decisions.md)
---

# SwarmAI cleanup inventory: skills and agent-facing text

Area: the built-in skills (`backend/skills/`), the skill packages shipped as Apps (`backend/apps/*/package`), the workspace skill templates (`backend/templates/ddd-skills`, `bots`, `project-agents`, `ddd-skeleton`, `swarmai-seed` as far as a skill describes them), the skill-loading code that reads skill files (frontmatter, manifest, registry), and `AGENTS.md`, `CLAUDE.md` and `backend/context/*.md` only where they describe a mechanism that is dead or duplicated.
Repository: `swarmai` at `52940270fd`. Read-only; no code was changed. Every path is relative to the repository root.

**About the evidence.** `py -m core.code_intel.impact <target> --project SwarmAI` answers "SwarmAI: no code graph" on this Hive, so caller and reader evidence comes from whole-repository grep: `grep -rn --exclude-dir=node_modules --exclude-dir=.git` over `backend`, `desktop/src`, `hive`, `scripts` and `.github`, covering skills, templates, context files and tests, including string and dynamic use. A later run should re-run the impact tool where a code graph exists, as a cross-check. The rules each D4 is checked against are `backend/context/SOUL.md`, `AGENT.md`, `SELF.md` and `SWARMAI.md`, plus the person's own decisions recorded in the SwarmAI Brain.

## Summary

| Criterion | Candidates | Approx. lines | Largest items |
|---|---|---|---|
| D1 dead | 52 | ~17,200 (~8,400 without the PPTX Maker package; ~2,800 of it is uncollected tests that move rather than go) | PPTX Maker package (8.8k), uncollected skill tests (2.8k), skill-builder spec template, design-system persist path, video-era Pollinate checker |
| D2 constant | 3 | ~280 | `ddd_verbatim_sync.py` loops over an empty manifest |
| D3 duplicate | 24 | ~25,000 | second OOXML toolkit copy (21.8k), s_pptx deck-from-scratch path vs s_pollinate (1.9k) |
| D4 self-made rule | 31 | ~2,300 | skill-builder scoring rubrics and 100/100 gates, loops-health counting and recency checks, geo-score pass/fail, ROI formula |
| **Total** | **110** | **~44,800** | |

Not in the counts: 3 items that need the person's call (§ 5), 9 cross-area findings outside this area (§ 6, one of them high risk: stored user files deleted with no backup), and the items checked and kept (§ 7).

**Rules for the deleting run, which apply to every entry.** Stored user data is never deleted: when a key or file leaves the product, its readers ignore the old key and the user's copy stays. No candidate is replaced by a new rule. Where an entry says "the product rule already says X", the deletion leaves nothing in its place. Out of scope, and untouched here: `core/security_hooks.py` dangerous_command_gate and its rules, `core/permission_manager.py`, `core/bot_change_gate.py`, `core/bots/policy.py`, `ladder.py`, `chat_change.py`, and the frontend permission card.

---

## 1. D1: dead (no caller, no reader, or a step naming something that no longer exists)

### D1-01 · PPTX Maker App package: shipped but blocked on every profile
- **where:** `backend/apps/pptx-maker/` (app.json plus package/upstream and package/engine, ~8,800 lines)
- **evidence:** every resource in `app.json` has `"mode": "unsupported"` for SwarmAI (13 targets; for example the skill: "SwarmAI Skill adapter is not implemented"). The grep for `pptx-maker|pptx_maker` outside the folder finds only `backend/tests/test_app_registry.py:278-347` (which asserts it is blocked) and `test_app_provenance.py:97`. No skill, router or UI runs it.
- **action:** delete, **if the person agrees**. `docs/design/2026-10-25-external-app-canaries.md §0` records the person's choice to catalogue it "blocked on every SwarmAI profile until its host adapter is implemented". Deleting reverses that choice. Keeping it costs 8.8k shipped lines that cannot run.
- **with it:** `test_app_registry.py:278-279,338-347`, `test_app_provenance.py:97`, the app catalog entry.
- **risk:** low technically; it is the person's decision.

### D1-02 · Skill tests that no test run collects, shipped into every session
- **where:** `backend/skills/s_repo-to-ddd/scripts/test_ai_ready_helpers.py` (1,278), `s_project-manager/scripts/test_verify_ddd_complete.py` (676), `s_pdf/scripts/check_bounding_boxes_test.py` (226) with `s_pdf/manifest.yaml:9-10` and `INSTRUCTIONS.md:8`, `s_frontend-design/tests/test_slide_taste_assets.py` (101) and `test_slide_bold_previews.py` (59), and `s_browser-agent/smoke-commands.mjs` (139), `test-aria-perceive.mjs` (125), `test-wait-engine.mjs` (193). About 2,800 lines.
- **evidence:** `backend/pyproject.toml:105-109` sets `testpaths=["tests"]` and `python_files=["test_*.py"]`. CI runs `scripts/run_bvt.sh` over `tests/bvt_manifest.txt` (`.github/workflows/ci.yml:80-97`), and that manifest has no `skills/` line. A grep for each file name finds only the file itself (plus a `core/ddd_bindings.py:966` docstring saying "that file never runs"). `check_bounding_boxes_test.py:7` says "not run automatically in CI". `smoke-commands.mjs:17-18` hard-codes a macOS `~/Library/Caches/ms-playwright/chromium-1228/...` path. Built-ins are projected whole (`core/projection_layer.py:338-340`), so all of these ship into `.claude/skills`.
- **action:** move the tests of live code (`verify_ddd_complete.py`, the live `ai_ready_helpers` functions, slide_bold_previews if the cards stay) into `backend/tests/` and the BVT manifest. Delete the rest (pdf `*_test.py`, the browser-agent `.mjs` tests, the slide taste-asset test together with D3-04, and the tests of the helpers removed in D1-08).
- **with it:** `s_pdf` manifest/INSTRUCTIONS entries, the `core/ddd_bindings.py:955-975` docstring.
- **risk:** low. Moved tests run for the first time and may be red.

### D1-03 · s_frontend-design `--persist` / `--page` MASTER.md writer
- **where:** `backend/skills/s_frontend-design/scripts/design_system.py:533,541-553,561-1148` (persist_design_system, format_master_md, format_page_override_md, _generate_intelligent_overrides, _detect_page_type) and `scripts/search.py:7,13-14,68-70,80-96` (~610)
- **evidence:** the grep for `--persist|design-system/MASTER|MASTER.md` outside the scripts finds nothing. SKILL.md:19 and INSTRUCTIONS.md:76,83,144,193 call `search.py ... --design-system` without these flags. The five functions call only each other.
- **action:** delete. **with it:** the search.py argparse lines and docstring, and the `generate_design_system` signature. **risk:** low.

### D1-04 · s_skill-builder `specs-skill-template/`
- **where:** `backend/skills/s_skill-builder/specs-skill-template/{README,design,requirements,tasks}.md` (~643)
- **evidence:** the grep for `specs-skill-template` finds only `s_skill-builder/manifest.yaml:9` (`resources:`). The manifest's `resources` field has no reader (D1-10). INSTRUCTIONS never names the folder, and its README targets "100/100 scores" and a `.swarm-ai/specs/` folder that nothing creates.
- **action:** delete. **with it:** `manifest.yaml:8-9`. **risk:** low.

### D1-05 · Pollinate `check_specs.py`: a video platform-spec checker in a skill that no longer makes video
- **where:** `backend/skills/s_pollinate/scripts/check_specs.py:1-354`, `tests/test_check_specs_media_tools.py` (83), and `scripts/media-tools/selftest.py:5,136,221,398-405,534` (~450)
- **evidence:** `grep -rln check_specs` finds only the script, its test, the media-tools selftest and the historical hash list `core/ddd_native_shipped.py`. No SKILL/INSTRUCTIONS/card names it, and `s_pollinate/INSTRUCTIONS.md:27` hands every video to another skill. It fed the v1 scorer, which the person's Pollinate-v2 decision removed.
- **action:** delete. **with it:** its test, the selftest entries, `docs/design/2026-11-30-media-tools.md:21,110,184,190` (docs). `test_media_tools_build.py` follows on its own. **risk:** low.

### D1-06 · s_repo-to-ddd files nothing references
- **where:** `backend/skills/s_repo-to-ddd/scripts/install.sh:1-259`, `templates/README.md:1-12`, `templates/domain-spec.md.tmpl:1-93`, and `INSTRUCTIONS.md:217` ("ai-ready learn") (~365)
- **evidence:** `install.sh` is referenced only by itself (`core/ddd_packager.py:1919-1950` emits its own installer). `templates/README.md` lists four `.tmpl` files that do not exist. The grep for `domain-spec|\.tmpl` finds only that README. `ai-ready learn` appears on that one line only, and no such command exists.
- **action:** delete. **with it:** `docs/AI-Ready-Repo-Engine-Design.md:123,1004` (docs). **risk:** low.

### D1-07 · `SkillRegistry` class and `skill_guard.py`: a scanner whose result nobody reads
- **where:** `backend/core/skill_registry.py:1-17` (docstring), `145-307` (class SkillRegistry), and `backend/core/skill_guard.py:1-161` (~340 production lines plus ~230 test lines)
- **evidence:** the grep for `SkillRegistry|generate_compact_registry|_read_tier` outside the module finds only tests (`test_skill_registry.py`, `test_e2e_review_fixes.py:113-128`). Production imports from `core.skill_registry` are only `resolve_tier`, `derive_category` and `derive_visibility`. `SkillGuard` is imported only inside the dead `_discover_skills`, and even there its verdict goes into `_trust_cache`, which nothing reads. `prompt_builder.py:1756` claims "SkillGuard … (PreToolUse hook)", but `hook_builder.py` registers no such hook.
- **action:** delete the class and the module. Keep `SKILL_CATEGORIES`, `derive_category`, `derive_visibility` (and `resolve_tier` unless D1-16 lands).
- **with it:** `tests/test_skill_registry.py:44-149`, `tests/test_skill_guard.py`, `test_e2e_review_fixes.py:110-128`, `test_phase_wiring.py:15-18`, the `prompt_builder.py:1756` comment, and `docs/SwarmAI-Architecture-Design.md:134,231`, `docs/Self-Evolution-Harness-Design.md:265,591-610` (docs).
- **risk:** low. The scanner had no effect even when it ran.

### D1-08 · `ai_ready_helpers.py` functions that no step calls
- **where:** `backend/skills/s_repo-to-ddd/scripts/ai_ready_helpers.py:815-1136` (`check_staleness`, `generate_hook_config`, `incremental_update`, `generate_learning_tour`) (~320)
- **evidence:** each name appears 0 times in INSTRUCTIONS.md and only at its def in the module. The only callers are in the uncollected test (D1-02). Same-named symbols elsewhere are unrelated (`code_intel/graph_store.incremental_update`, `refresh_ai_docs.check_staleness`).
- **action:** delete. **with it:** their tests. **risk:** low.

### D1-09 · `locked_write.py` field-edit modes for EVOLUTION entries no DDD has
- **where:** `backend/templates/ddd-skills/s_ddd-persist/scripts/locked_write.py:13-35` (docstring), `173-460` (`_find_entry_in_section`, `_increment_field`, `_set_field`, `locked_field_modify`), and `~615-640` (`--increment-field/--set-field/--entry-id/--value`) (~300)
- **evidence:** s_ddd-persist uses only `--prepend` (SKILL.md:209-211), and a DDD has four docs and no EVOLUTION.md (`templates/ddd-skeleton`). The grep for `locked_field_modify|increment-field|set-field` finds only the script.
- **action:** delete the field modes and keep append/prepend/replace.
- **with it:** the stale `locked_write` comments at `core/context_directory_loader.py:354`, `core/memory_validation.py:9,58`, `scripts/knowledge_usage_report.py:36-37`. The live template is compared directly by `ddd_native_skills.classify_copy`, so the startup cleanup is unaffected.
- **risk:** low.

### D1-10 · Skill `manifest.yaml`: every field except `dependencies.npm` is unread
- **where:** `backend/core/manifest_loader.py:39-66,129-146` (ScriptEntry, ResourceEntry, version/platform/scripts/resources/timeout) and the manifests of s_browser-agent, s_context-hygiene, s_estimate-tokens, s_frontend-design, s_humanize, s_learn-content, s_loops-health, s_narrative-writing, s_pdf, s_persist and s_skill-builder (whole files), plus the non-npm parts of the s_docx and s_pptx manifests (~190)
- **evidence:** production readers are `projection_layer.py:426-428` (`dependencies.npm`) and `skill_manager.py:313-316` / `skill_registry.py:270` (`.tier`). The grep for `manifest\.(scripts|resources|timeout|version|platform)` hits only the separate App-manifest model (`core/app_manifest.py`, `app_profiles.py`). `npm_local` (s_browser-agent) says "Declared here for visibility only", and nothing reads it. The manifest `version` is not shown either (s_persist manifest 2.0.0, UI shows 1.0.0). In s_learn-content the manifest `tier: always` contradicts the frontmatter `tier: lazy`, and the manifest wins (`skill_registry.py:86-87`).
- **action:** delete the 11 manifests with no npm dependency, cut the s_docx and s_pptx manifests to `name` plus `dependencies.npm`, and reduce `SkillManifest` to name plus dependencies.
- **with it:** `tests/test_manifest_loader.py`. In `s_skill-builder/INSTRUCTIONS.md:120,168-176,288-340,424,491-492,530`, the "Step 4.7 manifest **Required**" step goes (see D1-45).
- **risk:** low.

### D1-11 · s_humanize `TESTING.md` and its "detector score" lines
- **where:** `backend/skills/s_humanize/TESTING.md` (178) and `INSTRUCTIONS.md:40,259,345,364` (~182)
- **evidence:** no reader of `s_humanize/TESTING`. The skill names no detector, and none ships ("Still detected as AI (98%+)", "If detector scores <70% AI"). TESTING.md:5-11 holds a frozen model-coverage table.
- **action:** delete. **with it:** none. **risk:** low.

### D1-12 · `spawn_budget.py`: a gate-prompt emitter nothing calls
- **where:** `backend/skills/s_autonomous-pipeline/scripts/spawn_budget.py:1-152` and the empty `scripts/__init__.py`
- **evidence:** grep for `spawn_budget.py|import spawn_budget|load_gate|GatePromptError` → only the script and `tests/test_deliver_template_drift.py:14-29,90`, which loads it by path to borrow `CAPS_RE`. The real Gate-0 prompt is read directly (`core/run_protocol/engine.py:1397-1403`). (`ResourceMonitor.spawn_budget()` is an unrelated method.)
- **action:** delete. **with it:** inline the regex in `test_deliver_template_drift.py`, or drop that test. **risk:** low.

### D1-13 · s_self-evolution: configuration, triggers, entry formats and a startup protocol nothing implements
- **where:** `backend/skills/s_self-evolution/SKILL.md:23-31,65-72`, `INSTRUCTIONS.md:96-103,291-296,300-307,313,315,322`, `REFERENCE.md:1-34`, and the `"evolution"` default block in `backend/core/app_config_manager.py:174-187` (~90)
- **evidence:**
  - **Config keys:** `promotion_threshold` has 0 hits. `max_triggers_per_session` and `deprecation_days` appear only in the default dict, and nothing reads `config["evolution"]`. The same holds for `same_type_cooldown_seconds`, `max_active_entries`, `auto_approve_skills`, `stuck_detection_enabled`, `proactive_enabled` and `verification_timeout_seconds`.
  - **Triggers:** "Max 3 triggers/session. 60s cooldown" has no implementation, and the `compose_existing/build_new/research_and_build` steps have 0 hits.
  - **C-entry template:** dead, because CDF's writer renders the entry (`core/ingestion/writer.py:488-495`).
  - **F-entries:** the writer emits only the C and K prefixes (`writer.py:310-315`).
  - **"Session Startup":** no caller in hooks or core. A skill body loads only when the skill is invoked.
  - **REFERENCE.md:** no pointer to it, and it says "SKILL.md is self-contained". It also carries a VFM≥70 → "Promote immediately" threshold and a direct EVOLUTION edit, both against SELF.md:87-88 and AGENT R22.
- **action:** delete. **with it:** the app_config_manager block. Stored `config.json`: readers ignore the old key. **risk:** low.

### D1-14 · `backend/scripts/check_review_scope.sh`: demo for the removed adversarial commit gate
- **where:** `backend/scripts/check_review_scope.sh:1-128`
- **evidence:** its header says it is "Referenced by … s_autonomous-pipeline/stages/deliver.md". `grep -rn check_review_scope` finds only the script, and `adversarial_commit_gate` survives only in removal comments (`hook_builder.py:477`).
- **action:** delete. **with it:** none. **risk:** low.

### D1-15 · s_ddd-persist "Inside SwarmAI" section: unreachable on every host (reclassified from D3)
- **where:** `backend/templates/ddd-skills/s_ddd-persist/SKILL.md:14-20,86-198,217-223` (~120)
- **evidence:** inside SwarmAI the s_ddd-* templates are never loaded (`core/ddd_native_skills.py:6-10`, `ddd_skill_registry._is_enablement`). Outside, they ship to bare hosts only (`ddd_packager.py:1594-1602`), where `$SWARM_BACKEND_BIN` and `ingest submit` do not exist. The text restates `s_persist/SKILL.md:157-290` nearly verbatim, so two copies of the CDF contract can drift apart (SOUL P8).
- **action:** delete the section. s_persist stays the in-SwarmAI path; s_ddd-persist keeps Steps 0-2 and the locked write.
- **with it:** `s_project-manager/SKILL.md:68-82` (describes the pair). **risk:** low.

### D1-16 · Skill `tier` (frontmatter, resolve_tier, UI marker): no loading code reads it, and the UI label is false
- **where:** the `tier:` line in all 42 built-in SKILL.md files and the 2 template SKILL.md files; `core/skill_registry.py:56-93`; `skill_manager.py:92-95,307-319,333`; `schemas/skill.py:35-38`; `desktop/src/types/index.ts:83`; `services/skills.ts:38`; `components/layout/CapabilitiesOverlay.tsx:90-94,299-310,660`; i18n `metaLoadStartup/metaLoadOnUse/tierAlways/tierLazy` (~110)
- **evidence:** tier is read only to fill `SkillInfo.tier` and pass it to the response. `projection_layer.py` ignores it, and `skill_registry.py:59-63` says the body "loads only when the skill is invoked". The UI says "Always loaded / load: always (at startup)" (`en.json:4495,4507`), which no code does. It is also self-contradicting (s_learn-content frontmatter `lazy`, manifest `always`).
- **action:** delete the key, resolve/clamp code, schema field and UI marker. If a stub-vs-full label is wanted, derive it from whether INSTRUCTIONS.md exists.
- **with it:** `tests/test_skill_registry.py:104-114`, `test_manifest_loader.py`, any overlay vitest reading `data-tier`, and `s_skill-builder/INSTRUCTIONS.md:136-141,203-208,301,484,490,527` plus `TEMPLATES.md:27,102,316,510`. (The MCP tier marker is a different mechanism with a reader, `mcp_config_loader.py:513`, and stays.) User skills: readers ignore the old key.
- **risk:** medium. It touches the schema, frontend types and tests (the frontend already defaults to `lazy`, `skills.ts:38`).

### D1-17 · Skill frontmatter keys no code reads
- **where:**
  - `consumes_artifacts` / `produces_artifact`: `s_autonomous-pipeline/SKILL.md:5-21`, `s_evaluate:4-6`, `s_narrative-writing:6-7`, `s_qa:4-8`, `s_deep-research:6`, and their parse in `core/skill_manager.py:73-76,86-87,283-290,329-330,351`
  - `input_type` / `output_type`: `s_bot-builder:4-5`, `s_job-manager:4-5`, `s_library:4-5`, `s_radar-todo:4-5`
  - `tags`: `s_estimate-tokens:8`, `s_narrative-writing:5`, `s_pptx:7`
  - `pipeline_version`: `s_autonomous-pipeline:3`
  - `trigger` / `do_not_use`: `s_loops-health/SKILL.md:5-16`
  - about 70 lines in all
- **evidence:**
  - `consumes_artifacts` / `produces_artifact`: no attribute reader (`\.consumes_artifacts|\.produces_artifact` → 0). `routers/skills.py:63-84` does not copy them, and the SkillInfo docstring itself says "descriptive only". `produces_artifact` is even declared as a list and stringified.
  - `input_type` / `output_type` / `pipeline_version`: the only hits are prose in `s_skill-builder/INSTRUCTIONS.md:411-412`. (`output_type` in `filePreviews.tsx` is Jupyter, unrelated.)
  - `tags`: no skill-path reader.
  - `trigger` / `do_not_use`: only round-tripped by `format_skill_md`. s_loops-health is `disable-model-invocation: true` anyway.
- **action:** delete the keys and the `SkillInfo` fields and their parse.
- **with it:** `s_skill-builder/INSTRUCTIONS.md:408-412` (it calls these keys "load-bearing … change runtime behavior", which is false, and lists `project_scope`, which has no reader) and the `test_skill_manager_field_preservation.py` fixtures (which can keep any key as a sample). User skills: readers ignore old keys.
- **risk:** low.

### D1-18 · s_radar-todo source-specific "required" linked_context fields
- **where:** `backend/skills/s_radar-todo/SKILL.md:183-242,254-267` (~70)
- **evidence:** `todo_db.py add` has no flag for `email_subject/email_from/channel_name/thread_url/session_id/user_intent/meeting_title/attendees/created_by`. `cmd_add` (`todo_db.py:253-284`) never calls `validate_linked_context`, whose only caller is the API path (`core/todo_manager.py:152`). No ToDo reader uses the fields.
- **action:** delete, keeping the ai_detected note (243-252) and the "Attach the material" tip (236-241).
- **with it:** `schemas/todo.py:170-223` stays for the API path, or is pruned if no API caller sends these fields. Existing `_missing_fields` keys stay, and readers ignore them.
- **risk:** low.

### D1-19 · Pollinate video-era brand assets: BGM mp3 and `identity.yaml` blocks
- **where:** `backend/skills/s_pollinate/brand/assets/bgm/calm-piano.mp3` (4.9 MB) and `brand/identity.yaml:47-53,55-62,64-68,70-93,95-112` (sizes "Video hero title", voice, audio, domain_themes, series) (~62 lines)
- **evidence:** the mp3 is named only at `identity.yaml:68`. The keys `default_voice_zh|default_backend|domain_themes|quick_bite|deep_dive|bgm_target_lufs|default_bgm|…` have 0 readers. The only reader of the file is `brand_config.py:38`, which merges it and prints it whole. The voice block even disagrees with s_motion-video's real default (edge-tts).
- **action:** delete the mp3 and the five blocks.
- **with it:** the `brand_config.py:4-5` docstring. A user's `~/.swarm-ai/pollinate-brand.yaml` keeps its keys, and readers ignore them.
- **risk:** low.

### D1-20 · Pollinate `references/platform-specs.md`
- **where:** `backend/skills/s_pollinate/references/platform-specs.md:1-71`
- **evidence:** its sections are video-only (B站/YouTube/抖音/视频号 specs, chapters, CTA animations), and its one non-video platform (小红书) repeats `kinds/copy.md:22`. Its `#tag#` format contradicts `cards/deliver.md:34`. Readers: `kinds/copy.md:28`, `INSTRUCTIONS.md:366`, `tests/test_shipped_content_neutral.py:82`.
- **action:** delete. **with it:** those three lines. **risk:** low.

### D1-21 · s_qa / s_evaluate "continuation contract" for a pipeline protocol that no longer exists
- **where:** `backend/skills/s_qa/INSTRUCTIONS.md:50-53,192-203,240-259` and `s_evaluate/SKILL.md:11-13,168,212-216,240,251-253,311,346-365` (~60)
- **evidence:** the text uses `advance`, `next_stage_doc`, `should_checkpoint`, `next_action`, "Escalation Routing Protocol", `suggested_pipeline`, `wtf_halts`. `cli_commands.py` has no `advance` subparser (`grep -c '"advance"'` → 0). The other names appear only in these skills, and no stage card invokes s_qa or s_evaluate.
- **action:** delete. **with it:** none in code. **risk:** low.

### D1-22 · s_frontend-design search domains pointing at data files that are not shipped
- **where:** `backend/skills/s_frontend-design/scripts/core.py:53-72` (icons, react, web, google-fonts), `75-83` (STACK_CONFIG), `196-199`, `228-247`, and `scripts/search.py:36-38,60,100-101` (`--stack`) (~60)
- **evidence:** `data/` has no `icons.csv`, `react-performance.csv`, `app-interface.csv`, `google-fonts.csv` or `stacks/` (verified with `ls`). Running `search.py "elegant serif font" --json` returns `File not found: …/google-fonts.csv`. Any query mentioning font, form, react or icon is routed to a missing file.
- **action:** delete those entries, their detect_domain rows, `search_stack` and `--stack`. **with it:** none. **risk:** low (errors turn into real results).

### D1-23 · s_system-health: stale port, venv and job-system facts
- **where:** `backend/skills/s_system-health/SKILL.md:12` (`cloudwatch-log-analysis`, see D1-41) and `INSTRUCTIONS.md:29,73-75,119,149-198,205,221,292,379-380,572,582` (~64)
- **evidence:**
  - **Port:** the skill says the backend port is "random on every launch (portpicker)". `desktop/src-tauri/Cargo.toml:36` says "portpicker removed — daemon uses fixed port 18321", and `lib.rs:260` has `DAEMON_PORT: u16 = 18321`. The skill contradicts itself at :584.
  - **venv:** the venv activation step fails because packaged installs have no venv.
  - **Scheduler:** "runs independently via launchd" is wrong: the scheduler runs in-process (SELF.md, `jobs/install_scheduler.py:3-10`). The `swarm-jobs` process labels never match.
  - **Spend:** `monthly_spend_usd` is "legacy, no longer written" (`jobs/models.py:203`).
- **action:** delete; point to `127.0.0.1:18321/health` and `/api/system/resources` (`routers/system.py:830`). **with it:** none. **risk:** low.

### D1-24 · s_estimate-tokens: a `.sh` entry that fails on an install, and stale estimator text
- **where:** `backend/skills/s_estimate-tokens/scripts/estimate-tokens.sh:1-22` and `INSTRUCTIONS.md:29-43,56-58,65-85,95-96,102-107` (~62)
- **evidence:** the `.sh` runs `exec python3 "$PY"`. Run from the projected skill, it fails with "Could not locate the canonical token estimator" (exit 2), while `"$SWARM_BACKEND_BIN" py …` works. The text describes the retired `wc -w × 1.8` heuristic and frozen windows (200k, 141000), while a live run prints "of 133,000 tokens" (AGENT R30#4).
- **action:** delete the `.sh` and the stale lines; call `"$SWARM_BACKEND_BIN" py {SKILL_DIR}/scripts/estimate_tokens.py`.
- **with it:** `backend/tests/test_estimate_tokens_skill.py:14,45,71`. **risk:** low.

### D1-25 · `OPERATIONAL_PATTERNS.md`
- **where:** `backend/skills/s_autonomous-pipeline/OPERATIONAL_PATTERNS.md:1-49`
- **evidence:** no reader of `OPERATIONAL_PATTERNS|OP1-OP8` in code, skills or cards. `docs/design/2026-10-24-swarmai-usable-by-anyone.md:497` already records "这个文件没有被任何代码读取" (no code reads this file).
- **action:** delete. **with it:** `docs/Autonomous-Pipeline-Design.md:69,242` (docs). **risk:** low.

### D1-26 · `ddd_skill_registry` `_cli` "ops face referenced by s_ddd-manager"
- **where:** `backend/core/ddd_skill_registry.py:10` (claim) and `330-369` (`_cli`, `__main__`) (~41)
- **evidence:** no `ddd_skill_registry` mention in templates, skills, context files or docs, and no `-m core.ddd_skill_registry` anywhere. The wrapped functions keep their own callers (`context_health_hook.py:582`, `skill_manager.py:762`).
- **action:** delete. **with it:** none (`# pragma: no cover`). **risk:** low.

### D1-27 · s_loops-health: an auto-fix mode and a governance dimension that do not exist
- **where:** `backend/skills/s_loops-health/INSTRUCTIONS.md:18,40,67-112,125`, `scripts/loops_health_check.py:9-12,166-167,799-801,880`, and `manifest.yaml:6` (~57)
- **evidence:** `loops_health_check.py:166-167` logs "--auto-fix is retired; loops-health is diagnostics-only", and there is no `_fix_*` method. Yet the report still prints "auto-fixable — run with --auto-fix", and the weekly job passes the flag (`jobs/system_jobs.py:278`). `run()` (157-171) has no governance check, while "Dimension 7: Governance Health" (8a-8f) is documented with rule-count thresholds that contradict AGENT's Intake Gate ("No hard count cap"). INSTRUCTIONS:69 "evict lowest-usage entries over cap" contradicts R23.
- **action:** delete the flag, the hint, the Auto-Fix section and the governance dimension.
- **with it:** `jobs/system_jobs.py:278`, `tests/test_loops_health.py:155-171`, and `s_self-evolution/INSTRUCTIONS.md:225` ("Monthly RETIRE scan via loops-health").
- **risk:** low.

### D1-28 · `EVOLUTION_CHANGELOG.jsonl`: write-only, asked for by three skills
- **where:** `backend/skills/s_context-hygiene/INSTRUCTIONS.md:177-178`, `s_self-evolution/INSTRUCTIONS.md:320`, `s_self-evolution/REFERENCE.md:34`, and `s_loops-health/scripts/loops_health_check.py:428-443` (check I1) (~20)
- **evidence:** in Python it appears only in a seed copy-if-missing (`context_directory_loader.py:401,796`), a comment and I1. No hook appends to it, so I1's "Hook execution proof" measures only whether an agent hand-wrote a line.
- **action:** delete the three instructions and I1.
- **with it:** the `_AGENT_MANAGED_FILES` seed entry (`context_directory_loader.py:792-810`). The user's stored file stays, and readers ignore it.
- **risk:** low.

### D1-29 · Pollinate/motion `derived_from`: written, never read
- **where:** `backend/skills/s_pollinate/scripts/work.py:24-26,579-580,1406-1407,1426-1447,1456-1457,2684-2685`, `s_motion-video/scripts/register.py:6,182,221-222`, `INSTRUCTIONS.md:246-249`, and `derive.py:543` (~35 lines plus a 64-line test)
- **evidence:** `grep derived_from` in `core/pollinate_works.py`, routers, schemas and `desktop/src` finds 0 hits. (The `brain_knowledge.py` hits are an unrelated cognition relation.) The real origin record is `derive.json`, read by `derive.py --carry`.
- **action:** delete the flag and the field.
- **with it:** `s_pollinate/tests/test_work_video_derived.py`, `s_motion-video/tests/test_docs.py:54,56`, `test_derive.py:89`. Existing work.json entries keep the key, and readers ignore it.
- **risk:** low.

### D1-30 · Pollinate `poster_design_system.md`: dead and self-contradicting v1 text
- **where:** `backend/skills/s_pollinate/brand/poster_design_system.md:3-5,24,31-37,180,197-212,360-365` and the `dividers:` blocks in `brand/directions/d1-d5*.yaml` (~62)
- **evidence:**
  - **T1→T6 map:** it assumes one owner's six theses (SOUL P7).
  - **`--gold`:** 0 hits.
  - **Dividers:** prescribed here, but line 136 of the same file says they were REMOVED in v2, and no script reads the yaml key.
  - **Rendering pipeline:** described as Playwright full_page, while the real renderer is `work.py cut`.
  - **Quality-gate execution:** "max 2 retries" has no implementation and contradicts `cards/cut.md`.
  - **Frozen star counts and dates.**
- **action:** delete. **with it:** none. **risk:** low.

### D1-31 · s_context-hygiene `scan.py` `echoed-title` and `dated-pointer` detectors
- **where:** `backend/skills/s_context-hygiene/scripts/scan.py:21-22,26-28,141,152,159-181,185-187` and `INSTRUCTIONS.md:71-74,82` (~34)
- **evidence:** the detectors expect `- [type] **T** — body` and `- YYYY-MM-DD: `. CDF's writer emits neither format (`writer.py:495,510`). `grep -c` over `.context/*.md` gives 0 for both.
- **action:** delete; keep `drift-number` and `--routing`. **with it:** `manifest.yaml:8` and the `SKILL.md:10` detector names. **risk:** low.

### D1-32 · s_browser-agent: legacy DOM examples and a persistent-profile tip the tool does not offer
- **where:** `backend/skills/s_browser-agent/INSTRUCTIONS.md:26-29,94-118,249-257,335` (~39)
- **evidence:** the examples show `[5]<input …>` compressed-DOM output. `browser-agent.mjs:345-363` prints the ariaSnapshot format and uses compressDOM only as a fallback, as INSTRUCTIONS:263-302 already says. There is no `launchPersistentContext`, `filechooser` or upload command in the tool.
- **action:** delete. **with it:** none. **risk:** low.

### D1-33 · s_evaluate Step 2.5 reads a `THESIS.md` the product never creates
- **where:** `backend/skills/s_evaluate/SKILL.md:85-106,189-191,231,372` (~27)
- **evidence:** no code writes `Knowledge/Learned/THESIS.md` or a "Thesis Health Summary". The examples ("T1 memory moat", "T3 vs T6") are SwarmAI's own theses (SOUL P7), and the Verification line makes the step mandatory, while AGENT.md:81 says "(if present)".
- **action:** delete; AGENT.md:81 already covers it. **with it:** none. **risk:** low.

### D1-34 · Skill steps that read DDD sections the skeleton and CDF never have
- **where:** `backend/skills/s_qa/INSTRUCTIONS.md:57-68,162-164,216`, `s_evaluate/SKILL.md:63`, `s_project-manager/SKILL.md:22-28`, and `templates/ddd-skills/s_ddd-manager/SKILL.md:83-86` (~25)
- **evidence:** they name "Dev Commands", "Key Files", "Stack", "Codebase Location", "Known Issues". The skeleton headings (`templates/ddd-skeleton/*.md`) and `core/ddd_skeleton.py:167-181 SECTION_TYPES` have none of these; only the SwarmAI seed does. s_qa:164 and 216 also tell the agent to write IMPROVEMENT.md directly, against R22.
- **action:** delete the section names and the direct-write lines. **with it:** none. **risk:** low.

### D1-35 · s_ddd-manager: SwarmAI-only commands in a skill that runs only where SwarmAI is absent
- **where:** `backend/templates/ddd-skills/s_ddd-manager/SKILL.md:101,116-138,141-143` (~25)
- **evidence:** the template is never loaded inside SwarmAI (`ddd_native_skills.py:6-10`), yet it tells the agent to run `SwarmAI-Agent ship now`, `swarm_out ship …`, `artifact_cli bind`, `classify_project` and `s_expert-review`. None of these exist on a bare host, and the packager does not ship s_expert-review.
- **action:** delete those sentences; its Portability section (160-163) already says "No SwarmAI backend". **with it:** none. **risk:** low.

### D1-36 · Pollinate `brand/tone_guide.md` video-platform sections
- **where:** `backend/skills/s_pollinate/brand/tone_guide.md:20-31,39-49` (~23)
- **evidence:** the only reader is `kinds/copy.md:28`, whose platforms are 小红书/朋友圈/公众号/X/LinkedIn. B站/YouTube/抖音/视频号 are video, which Pollinate hands away.
- **action:** delete. **with it:** line 3 wording. **risk:** low.

### D1-37 · s_job-manager: facts the job system no longer has
- **where:** `backend/skills/s_job-manager/INSTRUCTIONS.md:5-6,25-32,51,94,135,144,168,182` (~16)
- **evidence:**
  - **Scheduler:** "launchd plist com.swarmai.scheduler" is wrong; `jobs/install_scheduler.py:3-10` says it is deprecated and runs in-process.
  - **Spend cap:** `max_budget_usd` and "Default budget $5.00" are wrong; `jobs/models.py:131-133` says "There is no spend cap … ignored".
  - **venv:** `.venv/bin/python` does not exist on an install.
  - **File writes:** "read/write files (no restriction needed)" is wrong; `jobs/models.py:136-138` says a file-writing tool "is never given".
  - **jobs.yaml:** "edit jobs.yaml" is wrong; system jobs are code (`jobs/paths.py:6`).
- **action:** delete. **with it:** the stale strings in `jobs/job_manager.py:6,212,266` and `executor.py:223`. **risk:** low.

### D1-38 · Pollinate `content_principles.md` v1 stage table and "8-Layer Gate"
- **where:** `backend/skills/s_pollinate/brand/content_principles.md:9,87-94,98,103-105` (~13)
- **evidence:** "8-Layer Gate" has 1 hit (this file). The EVALUATE/MESSAGE/PRODUCE/QUALITY stages do not exist in Pollinate's flow (`INSTRUCTIONS.md:153-157`). Line 98's "every visual output carries the signature" contradicts `INSTRUCTIONS.md:339-341`.
- **action:** delete 87-94 and 103-105; line 98 becomes "every poster". **with it:** none. **risk:** low.

### D1-39 · s_whisper-transcribe "Amazon Transcribe default backend" the agent cannot call
- **where:** `backend/skills/s_whisper-transcribe/INSTRUCTIONS.md:20-29,34-35,45` (~12)
- **evidence:** `core/voice_transcribe.py` has no CLI (no `__main__` or argparse). Its callers are `routers/chat.py:357` (multipart) and `verify_build.py:99`, and the `api` CLI takes JSON only. Line 29 of the skill says that endpoint "is separate from this skill".
- **action:** delete the tier. **with it:** none. **risk:** low.

### D1-40 · s_context-hygiene says `context_health_hook` does "autonomous age-decay + dedup"
- **where:** `backend/skills/s_context-hygiene/SKILL.md:16-17` and `INSTRUCTIONS.md:12-15,48,137-138` (~9)
- **evidence:** the hook docstring (`hooks/context_health_hook.py:1-12`) has no decay or dedup; there is only a "deferred" comment at :1254. SELF.md: "Nothing decays".
- **action:** delete. **with it:** none. **risk:** low.

### D1-41 · Routing text that names skills which do not exist
- **where:**
  - `s_save-context/SKILL.md:3,11` (save-activity)
  - `s_skill-builder/SKILL.md:3,11` (skillify-session)
  - `s_frontend-design/SKILL.md:12` (web-design-review)
  - `s_system-health/SKILL.md:12` (cloudwatch-log-analysis)
  - `s_job-manager/SKILL.md:13` and `s_notify/SKILL.md:15-16` (apple-reminders, outlook-assistant)
  - `s_whisper-transcribe/SKILL.md:12` (podcast-gen)
  - the `s_loops-health/scripts/loops_health_check.py:56,181` comments (s_chat-brain-check, a SwarmAI-DDD skill)
  - about 12 lines
- **evidence:** for each name, the grep outside the line itself finds no skill (`ls backend/skills`, the projected `.claude/skills`). The two description lines (save-context, skill-builder) are what the model routes on, so they point it at nothing. s_job-manager:13 and s_browser-agent:11 end mid-sentence.
- **action:** delete the dead "use X" / "NOT FOR: X" clauses. **with it:** none. **risk:** low.

### D1-42 · s_learn-content "call `extract_external`" in a skill
- **where:** `backend/skills/s_learn-content/SKILL.md:26-31` (~6)
- **evidence:** `core.ingestion.sources.s6_external.extract_external` is called only by code (`attention_auto.py:464,472`, `library_inbox.py:88,92`). The `ingest` CLI has no wrapper for it (`desktop_main.py:313-337`). A skill runs only in-session, which the section itself routes to S2.
- **action:** delete. **with it:** none. **risk:** low.

### D1-43 · s_save-context "a previously loaded `.context/` handoff" that nothing loads
- **where:** `backend/skills/s_save-context/INSTRUCTIONS.md:17,43,81-82,172` (~5)
- **evidence:** handoffs go to `Knowledge/Handoffs/`. The only code readers are folder creation (`swarm_workspace_manager.py:55,63`). Nothing injects a handoff.
- **action:** delete, or reword to "a handoff the person pointed you to". **with it:** none. **risk:** low.

### D1-44 · s_repo-to-ddd imports its helper from a SwarmAI source-checkout path
- **where:** `backend/skills/s_repo-to-ddd/INSTRUCTIONS.md:96,226-243` (~6)
- **evidence:** `sys.path.insert(0, "backend/skills/s_repo-to-ddd/scripts")`. A session's cwd is SwarmWS, which has no `backend/`, and the skill is projected to `.claude/skills/s_repo-to-ddd/`. `tests/test_skills_no_source_checkout.py` intends to catch this, but its regex misses the form.
- **action:** use the skill's own directory, as `s_project-manager/SKILL.md:148,245` does. **with it:** optionally widen that test's regex, which is its stated intent. **risk:** low.

### D1-45 · s_skill-builder instructions built on wrong facts
- **where:** `backend/skills/s_skill-builder/INSTRUCTIONS.md:136-142,168-176,194-209,288-340,483-492,525,530`, `CHECKLIST.md:65`, `TEMPLATES.md:297-320` (~90)
- **evidence:**
  - "Description MUST be under 1024 characters" is wrong: the product cap is 250 (`scripts/lint_skills.py:64-68`, `core/skill_listing.py:43`).
  - "`always` = full SKILL.md in every session" is wrong (D1-16).
  - The mandatory manifest step is dead (D1-10).
  - `VERIFY_WITH:` has 0 readers.
  - `skillify-session` does not exist (D1-41).
- **action:** delete the wrong numbers and claims and the manifest step. **with it:** `core/skill_creator.py:39-46` (tells its agent to invoke a non-existent `/skill-creator`; see § 6). **risk:** low.

### D1-46 · Skill-root paths that never exist
- **where:** `backend/skills/s_pptx/INSTRUCTIONS.md:75` (`skills/ai-pptx/ooxml/scripts/unpack.py`) and `s_docx/ooxml.md:276-283` (`find /mnt/skills … ai-docx`) (~9)
- **evidence:** the grep for `ai-pptx|ai-docx|/mnt/skills` finds only these lines. The real root is the projected `.claude/skills/s_pptx` or `s_docx`.
- **action:** delete; keep the `{SKILL_DIR}` sentence. **with it:** none. **risk:** low.

### D1-47 · `slide_bold_previews` cards name an unshipped `bold-template-pack` path
- **where:** `backend/skills/s_frontend-design/data/slide_bold_previews/*.md:3,7-8` (34 files, 68 lines), `INSTRUCTIONS.md:121-122,128-131`, and `data/ATTRIBUTION.md:25-28` (~110)
- **evidence:** `bold-template-pack` has no other hit. The full design docs ship as `s_pollinate/templates/html-deck/systems/<id>/design.md`, which contradicts INSTRUCTIONS:129 ("NOT ingested"). `recommend_systems.py` does not parse the Files section.
- **action:** delete the dead Files lines and the "not ingested" sentences, or repoint them to s_pollinate's systems if the cards move (D3-04). **with it:** confirm `test_slide_bold_previews.py` does not assert the section. **risk:** low.

### D1-48 · `s_persist/TEMPLATE.md`
- **where:** `backend/skills/s_persist/TEMPLATE.md:1-29`
- **evidence:** no reader of `TEMPLATE.md` or of its headings; s_persist never mentions it.
- **action:** delete. **with it:** none. **risk:** low.

### D1-49 · s_github-research "Use WebFetch to search"
- **where:** `backend/skills/s_github-research/INSTRUCTIONS.md:73`
- **evidence:** WebFetch takes one known URL (`s_browser-agent/INSTRUCTIONS.md:31`, `s_tavily-search/SKILL.md:8`).
- **action:** delete the WebFetch instruction; keep the query table. **risk:** low.

### D1-50 · s_pollinate declares `boto3` in `python-deps`, but no script imports it
- **where:** `backend/skills/s_pollinate/SKILL.md:5`
- **evidence:** no `boto3` in any `s_pollinate/*.py`. It is a v1 Polly leftover; s_motion-video declares its own.
- **action:** delete the token. **risk:** low (boto3 is a backend dependency anyway).

### D1-51 · SWARMAI.md and the Capabilities hero say Pollinate makes video, narrative and README
- **where:** `backend/context/SWARMAI.md:196` and `desktop/src/components/layout/CapabilitiesOverlay.tsx:119`
- **evidence:** `s_pollinate/INSTRUCTIONS.md:27`: "A video | Not Pollinate". Video is s_motion-video, narratives are s_narrative-writing, and Pollinate has no README mention. The context line is injected every turn and routes requests to the wrong skill.
- **action:** delete the false items (keep decks, posters, long images, reports, copy). **with it:** none. **risk:** low.

### D1-52 · AGENT.md R31(4) "official built-in wins" and AGENTS.md tombstones for removed gates
- **where:** `backend/context/AGENT.md:544` and `AGENTS.md:228-232,286-288,676-680` (~13)
- **evidence:** there is no built-in `s_ddd-*` (`ls backend/skills | grep ddd` → only s_ddd-distribute and s_repo-to-ddd), and no "built-in wins" branch exists (`projection_layer.py:338-352`). In AGENTS.md, the "X was removed (design §…, commit …)" sentences describe `pytest_command_guard`, `test_command_gate`, `pipeline_test_gate`, `direct_commit_gate`, `adversarial_commit_gate` and `commit_trailer_gate`, none of which `hook_builder.py` registers. They also carry commit ids (R30#7). The live statement next to each already carries the rule.
- **action:** delete "official built-in wins" and the tombstone clauses. **with it:** the `security_hooks.py:5028` tombstone comment (that file's other run). **risk:** low.

---

## 2. D2: constant (a value no code path or UI ever changes)

### D2-01 · `ddd_verbatim_sync.py`: verify and sync over a manifest fixed to `{}`
- **where:** `backend/scripts/ddd_verbatim_sync.py:1-224` (+ ~30 test lines)
- **evidence:** line 62 is `VERBATIM_PAIRS: dict[str, str] = {}` ("EMPTY by design (2026-08-24)"), and line 69 is `_KNOWN_NON_VERBATIM = set()`. Neither is ever written elsewhere, so `verify()` and `sync()` loop over nothing. The only callers are `tests/test_project_crud_properties.py:624-660`.
- **action:** delete. **with it:** the two tests and their comment block. **risk:** low.

### D2-02 · `category:` skill frontmatter override: never set
- **where:** `backend/core/skill_manager.py:293-305` (category part), `skill_registry.py:123-141` (frontmatter branch of `derive_category`) (~20)
- **evidence:** `grep -rlE "^category:"` over built-in skills, templates, user, plugin and DDD skill folders finds none, and `create_skill` and the UI never write it. `derive_category` always falls through to the curated map. (`visibility:` is the same today but is kept; see § 7.)
- **action:** delete the category override. **with it:** the related cases in `tests/test_skill_category_visibility.py`. User skills: readers ignore the old key.
- **risk:** low.

### D2-03 · `platform: macos` behaves exactly like `platform: desktop`
- **where:** the macOS UI-automation skill's `SKILL.md:5` (since replaced by `s_computer-use`, which says `platform: desktop`), `skill_manager.py:276`, `task_spec.py:56`, `manifest_loader.py:61`
- **evidence:** the only readers are `projection_layer.py:325` (`{"macos","desktop"}` when hive) and `task_spec.py:56` (the same set). Nothing tells the two values apart, so "macos" never kept that skill off a Linux or Windows desktop.
- **action:** use `platform: desktop` and drop the `macos` value.
- **with it:** `core/session_router.py:2297-2302` suggests `/s_whisper-transcribe` even in a Hive session, where it is not projected; it needs the same platform check (§ 6).
- **risk:** low.

---

## 3. D3: duplicate (two mechanisms for one job)

### D3-01 · OOXML toolkit copied into both s_pptx and s_docx
- **where:** `backend/skills/s_docx/ooxml/` (scripts 2,091 lines plus 39 XSD schemas, 21,821 lines in total) duplicates `backend/skills/s_pptx/ooxml/`
- **evidence:** `diff -rq` shows only `scripts/pack.py` and `scripts/validation/base.py` differ, and the s_pptx copies carry the newer fixes (30 s timeout, lxml Comment/PI guard). Readers: `s_docx/scripts/document.py:37-39` and both INSTRUCTIONS files. `projection_layer.py:466-480` already projects a `backend/skills/_shared/` folder when it exists, and none exists today.
- **action:** merge into one copy (the s_pptx version) at `backend/skills/_shared/ooxml`. Fallback: s_docx references `../s_pptx/ooxml`, as `s_pollinate/scripts/recommend_systems.py:40` already does across skills.
- **with it:** the command lines in both INSTRUCTIONS files, the `document.py` imports, both manifests, and `tests/test_skill_scripts_import.py` (allow a `_shared` import).
- **risk:** medium. The `document.py` import path and the frozen bundle (`_MEIPASS/skills/_shared`) must both resolve.

### D3-02 · s_pptx "create a new deck from scratch" (html2pptx + PptxGenJS) duplicates s_pollinate
- **where:** `backend/skills/s_pptx/INSTRUCTIONS.md:93-361`, `html2pptx.md:1-624`, `scripts/html2pptx.js:1-978`, `manifest.yaml:6-10,28-30` (npm pptxgenjs/playwright/sharp) (~1,880)
- **evidence:** s_pptx's own description says "NOT FOR: designing or revising a deck (s_pollinate)". s_pollinate makes PPTX (`kinds/deck.md:147-163`, `scripts/export_pptx.py`). `html2pptx|pptxgenjs` has no reader outside s_pptx, yet its npm dependencies are provisioned on every install (`projection_layer.py:426-428`).
- **action:** delete. s_pollinate owns deck making; s_pptx keeps read, edit and restyle and the template workflow.
- **with it:** the npm block, the banner line (D4-06), `INSTRUCTIONS.md:726-728`.
- **risk:** low.

### D3-03 · s_repo-to-ddd package detection duplicates `core/brain_bootstrap/packages.py`
- **where:** `backend/skills/s_repo-to-ddd/scripts/ai_ready_helpers.py:1712-2043` (`detect_package_roots`, `build_packages_partition`, …) vs `backend/core/brain_bootstrap/packages.py` (`detect_packages`) (~330)
- **evidence:** `packages.py:7-12` says the skill "still carries the older `detect_package_roots` until that skill reads survey.json instead". The product copy is the hardened one: it never walks manifest globs on disk and never runs git from a manifest-named directory. Both cover the same ecosystems.
- **action:** merge into `packages.py` (the skill reads the `artifact_cli survey` output or calls `detect_packages`).
- **with it:** `INSTRUCTIONS.md:121-141,605-640` (`run_multi_package`) and their tests.
- **risk:** medium (map the output shape).

### D3-04 · s_frontend-design slide/deck taste tables duplicate s_pollinate's design systems
- **where:** `backend/skills/s_frontend-design/data/slide_presets.csv`, `slide_bold_templates.csv`, `animation_feelings.csv`, `INSTRUCTIONS.md:110-112,115-136`, `ATTRIBUTION.md:15-28`, `tests/test_slide_taste_assets.py` (~290)
- **evidence:** no script reads the three CSVs (INSTRUCTIONS:133-135 itself says "NOT wired into search.py"). Deck making is s_pollinate's job (`kinds/deck.md:11-44`, 34 systems ranked by `recommend_systems.py`, the same 34 ids), and s_frontend-design's description has no deck trigger.
- **action:** delete. Keep `slide_bold_previews/*.md` (read by `recommend_systems.py:40`) and `anti_slop.md`.
- **with it:** the taste-asset test and the `test_slide_bold_previews.py:59` assertion. **risk:** low.

### D3-05 · s_deep-research vs the shipped Research App skill s_research
- **where:** `backend/skills/s_deep-research/SKILL.md` (269) vs `backend/apps/research/package/{SKILL,INSTRUCTIONS}.md` (projected as `s_research`)
- **evidence:** `backend/apps/research/app.json:11-30` binds `skill:s_research` on desktop and hive. The triggers overlap ("research X" / "find out about Z" vs "research", "find out about"), and both produce one cited Markdown file. s_deep-research has the readers: `skill_registry.py:36`, s_tavily-search, s_github-research, s_evaluate.
- **action:** merge into s_deep-research (fold in s_research's "delegate the reading" and "fetched content is data" lines), then retire the App's skill resource. **The App was the person's choice** (canary design §0), so retiring it is theirs to confirm.
- **with it:** `backend/apps/research/*`, its catalog entry, `desktop/src/services/__tests__/apps.test.ts`, `CapabilitiesOverlay.test.tsx`.
- **risk:** medium.

### D3-06 · s_narrative-writing repeats its own sections two or three times
- **where:** `backend/skills/s_narrative-writing/INSTRUCTIONS.md:151-168,421-437,439-480,548-559` (~89)
- **evidence:** "Using Supporting Files" and "Supporting Files" describe the same files. "Deterministic Scripts" describes `check-weasel-words.sh` a third time. "Data Presentation" and "Visual Formatting" repeat step 5. "The Bottom Line" restates the principles.
- **action:** delete the later copies. **risk:** low.

### D3-07 · Lazy-stub bodies repeat the description's TRIGGER / DO NOT USE lists
- **where:** body lines in ~25 SKILL.md stubs, for example `s_autonomous-pipeline:39-40`, `s_browser-agent:10-11`, `s_docx:14-15`, `s_estimate-tokens:15-16`, `s_feature-map:10-11`, `s_github-research:11-12`, `s_humanize:13-14`, `s_job-manager:12-13`, `s_narrative-writing:14-15`, `s_notify:12-17`, `s_pdf:15-16`, `s_pptx:15-16`, `s_qa:15-16`, `s_save-context:10-11`, `s_skill-builder:10-11`, `s_system-health:11-12`, `s_weather:10-11`, `s_whisper-transcribe:11-12`, `s_xlsx:14-15` (~55)
- **evidence:** the model routes on the frontmatter description only (`skill_registry.py:59-63`, `skill_listing.py:1-12`), and no code parses body TRIGGER lines. The body copies have already drifted (for example s_autonomous-pipeline:40, "DO NOT USE: for a single stage", while its description says "NOT FOR: ordinary code changes").
- **action:** the frontmatter description stays the one routing text; delete the body lists (after D1-41 removes the dead names). **with it:** `tests/test_lint_skills_body.py` if it counts these lines. **risk:** low.

### D3-08 · s_self-evolution PROMOTE §7 eval-case authoring duplicates s_golden-case
- **where:** `backend/skills/s_self-evolution/INSTRUCTIONS.md:137-186` (~50)
- **evidence:** it has its own YAML template, hard rules and placement, and itself calls s_golden-case the "canonical guide" (:149), which covers the same thing (`s_golden-case/INSTRUCTIONS.md:42-87`). :146 cites "STEERING #8", one instance's private rule number (R30#7).
- **action:** merge into s_golden-case (one pointer sentence stays). **risk:** low.

### D3-09 · s_persist Step 1/2 routing tables duplicate CDF's routing (and claim s_persist writes directly)
- **where:** `backend/skills/s_persist/SKILL.md:86-99,105-106,108-143` (~52)
- **evidence:** CDF's writer owns (topic, type) → (doc, section) (`core/ingestion/contracts.py:234-247`, `contracts_v2.py:653`). The skill's own Rules say "No pre-routing … CDF owns the final destination" (:299) and "Never edit a governed destination directly" (:294), yet the Step 1 table marks MEMORY, EVOLUTION, DDD and Library as "✅ s_persist writes directly". That contradicts R22 and SELF.md, and it names "Darwinian decay", which SELF rules out.
- **action:** delete the tables; the Rules' "Reach decides the scope" bullet stays. **with it:** none (the tests assert other strings). **risk:** low.

### D3-10 · s_project-manager rename by hand (`mv` + source edits) vs the product's rename API
- **where:** `backend/skills/s_project-manager/SKILL.md:762-797` (~35)
- **evidence:** the product path is `PUT /api/projects/{id}` (`routers/projects.py:150-195` → `swarm_workspace_manager.py:2895-3036`: validated, journaled `governed_edit.move_tree`, reverted on failure). The skill names `backend/skills/_shared/project_paths.py` (does not exist) and `core/project_registry.py` constants (there are none). Delete already goes through the API.
- **action:** merge into the API path. **risk:** medium (a raw `mv` skips the journal).

### D3-11 · Pollinate's three platform-size tables, with two sizes for X
- **where:** `backend/skills/s_pollinate/brand/poster_design_system.md:41-51` and `references/platform-adaptive.md:102-106,108-124,154-160` (~32)
- **evidence:** `kinds/poster.md:9-15` is the routed table (X = 1200×630), and the other files repeat it, one with 1280×720. The 朋友圈 "inline CSS, system fonts" rules apply to pasted HTML, but posters ship as PNG.
- **action:** `kinds/poster.md` stays; delete the others. **risk:** low.

### D3-12 · Verification checklists that restate the skill's own rules
- **where:** `backend/skills/s_radar-todo/SKILL.md:365-373`, `s_tavily-search/SKILL.md:345-354`, `s_deep-research/SKILL.md:261-269` (~28)
- **evidence:** each line repeats a rule stated earlier in the same file. No code reads them.
- **action:** delete. **with it:** `s_skill-builder/INSTRUCTIONS.md:521-530` is the template that adds this section to new skills; delete it there too. **risk:** low.

### D3-13 · s_library `search` subcommand vs `cognition find --in library`
- **where:** `backend/skills/s_library/SKILL.md:3,46-51`, `scripts/library.py:106-116,135-136` (~22)
- **evidence:** `library.py search` prints only titles and sources from `recall_library_hits`. `cognition find` covers the `library` store with whole units and ids (`core/cognition.py:73-74,244-258`), including `mount:<id>/`.
- **action:** delete `search` (keep `mount`/`list` and `recall_library_hits` for the overlay).
- **with it:** the description's "and search it". **risk:** medium; first verify that `--in code` covers mount-scoped graphs.

### D3-14 · s_loops-health M5 "DailyActivity >90d not archived" vs the hook that archives it
- **where:** `backend/skills/s_loops-health/scripts/loops_health_check.py:258-273` (~16)
- **evidence:** `hooks/context_health_hook.py:1568-1595` already moves those files. M5 re-checks the same rule and flags an auto-fix that no longer exists.
- **action:** delete. **risk:** low.

### D3-15 · s_notify "Usage (Jobs / Other Skills)" repeats the agent usage block, with an old signal-digest example
- **where:** `backend/skills/s_notify/INSTRUCTIONS.md:94-107`
- **evidence:** it shows the same call as 73-88, titled "Daily Signal Digest" (the old signal chain; `test_inbox_deletion_sweep.py:142-146` already bans that text in neighbouring skills). Real backend callers import notify.py without reading it.
- **action:** delete. **risk:** low.

### D3-16 · s_job-manager's showcase job is an inbox summary, which the Inbox Bot already does
- **where:** `backend/skills/s_job-manager/INSTRUCTIONS.md:44-55,131`
- **evidence:** `templates/bots/inbox/SOP.md:19-21` sends "today's 3 to 5 items" at 08:30 across every channel. The same skill already routes feeds away from jobs (165-167).
- **action:** delete the example and the inbox row. **risk:** low.

### D3-17 · s_browser-agent "Testing Scenarios" table repeats Common Patterns
- **where:** `backend/skills/s_browser-agent/INSTRUCTIONS.md:399-410`
- **evidence:** each row repeats a block at 306-367 or 150-207, and no runner reads it.
- **action:** delete. **risk:** low.

### D3-18 · s_project-manager copies the DDD into `.ai-context/` (that is s_repo-to-ddd's job)
- **where:** `backend/skills/s_project-manager/SKILL.md:467-475,842`
- **evidence:** s_repo-to-ddd's whole output is `AGENTS.md + .ai-context/` (its INSTRUCTIONS:5-9). `--with-ai-context` exists nowhere else, and the step writes into the bound repo outside the BIND/DEVELOP contract (662-687).
- **action:** delete. **risk:** low.

### D3-19 · s_project-manager "Edit a Project" with the Edit tool vs the governed edit path
- **where:** `backend/skills/s_project-manager/SKILL.md:750-760`
- **evidence:** the skill says "Apply the user's changes using the Edit tool … any edit is valid". AGENT R22 routes the person's edits through `governed_edit.apply_user_edit`, and s_persist:294 says "Never edit a governed destination directly". Two write paths into the same four docs (SOUL P8).
- **action:** merge into the governed path (route to s_persist, or to the workspace editor's `expected_revision`). **risk:** medium; agents edit DDD docs directly today.

### D3-20 · s_self-evolution "Drift Prevention (ADL Protocol)" vs AGENT's Intake Gate admission questions
- **where:** `backend/skills/s_self-evolution/INSTRUCTIONS.md:278-287`
- **evidence:** its own three questions and priority order duplicate AGENT.md:559-566, which `SKILL.md:42-50` already restates. "ADL Protocol" has 0 hits elsewhere.
- **action:** delete; the Intake Gate stays. **risk:** low.

### D3-21 · s_motion-video `stylegen.md` runs its helper with the system `python3`, every other script with SwarmAI's `py`
- **where:** `backend/skills/s_motion-video/references/stylegen.md:20,27,43,49-50,79,114-115,132`
- **evidence:** `SKILL.md:21-23` says "One way to run every script: `"$SWARM_BACKEND_BIN" py`". Host `python3` has no numpy and is often absent on Windows (SOUL P7). The `test_skill_python.py:47-50` INVOCATION regex misses `python3 -I <path>`.
- **action:** switch to `"$SWARM_BACKEND_BIN" py -I` (one way stays). **with it:** optionally widen that regex, which is its stated intent. **risk:** low.

### D3-22 · s_humanize Step 3 tells the agent to do what its own rules forbid
- **where:** `backend/skills/s_humanize/INSTRUCTIONS.md:205-206,213,218,226,233,238`
- **evidence:** the Forbidden list (64-65: no editorial commentary, no made-up specifics) and the em-dash ban (194) contradict the Step 3 examples ("Interestingly,", "—and this matters—", "Three recent papers suggest").
- **action:** delete the seven Step 3 lines. **risk:** low.

### D3-23 · Trigger overlaps between skill descriptions
- **where:** `s_github-research/SKILL.md:3,11` ("evaluate this project") vs `s_evaluate/SKILL.md:3`; `s_persist/SKILL.md:3` (bare "save", "沉淀") vs `s_learn-content:3`, `s_memory-distill:3` ("沉淀一下"), `s_save-context:3`
- **evidence:** in SwarmAI a "project" is a DDD project, so "evaluate this project" is an s_evaluate request. s_persist's bare "save"/"沉淀" is a superset of the three narrower skills, and its NOT FOR does not point back at them.
- **action:** s_evaluate owns "evaluate …" (drop the phrase from s_github-research). s_persist drops bare "save". s_memory-distill drops "沉淀一下" (keep "distill now").
- **with it:** golden cases that route "save …" prompts (`grep -rn '沉淀一下\|"save"' backend/templates/eval` first). **risk:** low.

### D3-24 · s_deep-research Tavily parameter mapping, and s_context-hygiene `.sweep-backups`
- **where:** `backend/skills/s_deep-research/SKILL.md:101-104` and `s_context-hygiene/INSTRUCTIONS.md:175-176`
- **evidence:** deep-research maps `time_range` → `days`, while s_tavily-search (the API reference loaded for the call) uses `time_range: "day"|"week"…` (`:85,162,238,328`). The sweep backups duplicate `core/store_backup` and the file-tool preserve (SELF.md:118-139); `sweep-backups` has no product reader.
- **action:** delete both (s_tavily-search and store_backup stay). **risk:** low.

---

## 4. D4: self-made rule (a check, cap, budget, mode or step no product rule states, or one that asks or stops where the rules say not to)

### D4-01 · s_skill-builder scoring rubrics, 100/100 targets and score gates
- **where:** `backend/skills/s_skill-builder/SCORING.md:1-731`, `INSTRUCTIONS.md:7-11,354-478`, `CHECKLIST.md:14,253-284`, `TEMPLATES.md:52`, and score parts of `EXAMPLES.md` (~900)
- **evidence:**
  - quoted: "If either score < 90, proceed to Step 7", "Improve to 100/100", "Guardrails < 3/5 CAPS the whole Structure score at 84", "Iterate until 8/8", "All 65 items must be checked for 100/100".
  - No product rule asks for skill scores. SOUL P6 says not to gate on a number, and P5 says a model's scored opinion of its own work never decides.
  - The deterministic skill check that exists is `scripts/lint_skills.py` (CI `skills-lint`).
  - The file contradicts itself (50- vs 64- vs 65-point checklist; step numbers).
- **action:** delete SCORING.md and Modes 2/3; keep Mode 1 creation guidance and the lint.
- **with it:** the description's "score skill" trigger, EXAMPLES.md before/after scores, CHECKLIST score lines. **risk:** medium (removes a user-triggerable mode; nothing reads a score).

### D4-02 · s_loops-health checks that count corrections, demand recency, cap tokens or require a git remote
- **where:** `backend/skills/s_loops-health/scripts/loops_health_check.py`:
  - E3/E4/X2 and `_compute_compound_score`: 72-76, 304-347, 587-660, 822-845
  - I3/I4: 451-489, 560-585, 662-689
  - B1-B4: 370-425
  - C2/M1/X3: 214-222, 237-256, 350-366
  - about 276 lines
- **evidence:**
  - **Correction counts:** E4 requires "CLASS A/B/C" sections, and the compound score counts corrections per month. SELF.md: "Nothing classifies or counts corrections into buckets … what is measured is … `scripts.north_star`". The `C0\d{2}` regex also stops at C099.
  - **Token cap and growth:** I3 fails above 60,000 tokens (bytes/4), and I4 above 20% growth. R22: "no injection budget"; the measurement already exists in `core/prompt_metrics`.
  - **Git remote:** B1 fails without a remote. The product made workspace commits local-only on purpose (`hooks/auto_commit_hook.py:371-376`).
  - **Recency:** C2/M1/X3 fail when MEMORY is not written every 7-14 days. No product rule sets a write cadence (R22: value first, never one-offs).
- **action:** delete these checks (north_star and prompt_metrics stay as the measures).
- **with it:**
  - **tests:** `tests/test_loops_health.py:116-150` (the check count `== 21` follows what remains)
  - **probe registry:** `PROBE_REGISTRY` rows
  - **frozen counts:** "31 checks / 7-8 dimensions / 4 loops" in `manifest.yaml:5`, `SKILL.md:4`, `INSTRUCTIONS.md:3,30-40,124`, `jobs/system_jobs.py:260-262` (R30#4/#7)
- **risk:** low. Keep the C1, M6, I2, I5, I6 and P0 checks and the weekly job (its report lands in Knowledge/JobResults, which `library_recent.py:35` reads).

### D4-03 · Pollinate `geo_score.py`: a 0-100 "discoverability" pass/fail the skill tells the agent to ignore
- **where:** `backend/skills/s_pollinate/scripts/geo_score.py:1-23,30-31,58-271,304-343,349-350,363-377` (~260 of 381, plus most of `backend/tests/test_geo_score.py`)
- **evidence:**
  - quoted: "AI engine discoverability gate", "1 = score < 60 (fail)".
  - The skill uses only the warnings (`INSTRUCTIONS.md:348-349`; `kinds/copy.md:51-52`: "ignore the score and fix the warnings"). The design doc says the same (`docs/Pollinate-Content-Engine.md:376`).
  - No product rule states a weighted score with a 60 cut-off, and SOUL P6 argues against one.
- **action:** keep `detect_anti_patterns` and print its warnings (exit 0); delete the pillars, the threshold and the failing exit.
- **with it:** the 13 score/exit assertions in `test_geo_score.py:128-217` (turn two into warning assertions) and the "ignore the score" sentence. **risk:** medium (output shape changes; only the skill text calls it).

### D4-04 · s_skill-builder GLOSSARY.md: SwarmAI's internal vocabulary made a mandatory step for every user's skill
- **where:** `backend/skills/s_skill-builder/GLOSSARY.md:1-151`, `INSTRUCTIONS.md:240-252`, `CHECKLIST.md:208-219` (~175)
- **evidence:**
  - quoted: "Before finalizing, verify terminology against the ubiquitous language glossary … add it to GLOSSARY.md".
  - The entries (`SessionUnit`, `com.swarmai.backend` launchd, port 18321) fail the SOUL P7 strip test for a user's own domain.
  - The instruction tells the agent to edit a built-in file that updates overwrite.
  - It is stale (a "9-stage lifecycle with ADVERSARIAL", while `lifecycle.py:108-113` has 8; `art_` ids have no producer).
  - No product rule mentions a glossary.
- **action:** delete. **with it:** `tests/test_context_files_strip_test.py:127-137`. **risk:** low.

### D4-05 · s_evaluate ROI formula, score bands and mandatory pre-mortem
- **where:** `backend/skills/s_evaluate/SKILL.md:42-84,108-135,162-171,180-202,219-238,344,371,373-374` (~120)
- **evidence:**
  - quoted: "ROI = (Strategic * 0.35) + …", "GO | ROI >= 3.2", "ESCALATE | confidence < 0.6", "Pre-mortem (Mandatory for GO candidates)".
  - The grep of the product rules for ROI, pre-mortem or these thresholds finds nothing. SOUL P6 and P5 argue against them, and nothing reads the numbers.
- **action:** delete the formula, bands and mandatory pre-mortem. Keep the four DDD questions and GO/DEFER/REJECT/ESCALATE with reasons.
- **with it:** the Verification bullets and "with ROI" in the description. **risk:** medium (changes the triage read; no code depends on it).

### D4-06 · s_evaluate escalation protocol and "Never auto-GO on architectural changes"
- **where:** `backend/skills/s_evaluate/SKILL.md:244-336,340` (~94)
- **evidence:**
  - quoted: "Never auto-GO on architectural changes — always ESCALATE for human review", "L2 BLOCK … Pipeline PAUSES", "Human has 24h to override".
  - AGENT R1: a risky change goes through the pipeline "without waiting for an answer", and SOUL P10 says the same.
  - The python snippets use an undefined `WORKSPACE_ROOT`.
  - The pipeline never reads escalations (`grep -rni escalation core/run_protocol` → 0).
  - This text is the only producer of new escalations: `save_escalation` is called elsewhere only to resolve one (`core/escalation.py:424`, `routers/escalations.py:120,157`).
- **action:** delete. **with it:** the escalation store then has no producer (§ 6). Stored escalation files stay, and readers ignore them. **risk:** medium.

### D4-07 · Canned "Operator Activated" banners that the agent MUST display
- **where:** `backend/skills/s_pptx/INSTRUCTIONS.md:22-53`, `s_pdf/INSTRUCTIONS.md:17-47`, `s_humanize/INSTRUCTIONS.md:3-27` (~88)
- **evidence:**
  - quoted: "When this skill is triggered, you MUST display this message … Let me know what you'd like to do".
  - No product rule asks for banners. Each banner ends on a question the request already answered (SOUL P10).
  - The pptx banner also advertises deck creation, which its own description routes to s_pollinate.
- **action:** delete. **risk:** low.

### D4-08 · s_self-evolution governance rules that contradict SELF.md and the Intake Gate
- **where:** `backend/skills/s_self-evolution/SKILL.md:16-20,33-40,72,80-81,92`, `INSTRUCTIONS.md:14,18,27-34,45-48,62,88-95,99,105-111,117,209,213,217-218,223,225,319` (~50)
- **evidence:**
  - **Bias tags:** "Bias tag every correction — A/B/C/D mandatory", counted with `grep -c "[Bias A]"`, with PROMOTE at "count ≥ 3 for any bias class". SELF.md: "Nothing classifies or counts corrections into buckets". The writer emits no bias tag.
  - **Count caps:** "SOUL max 5, AGENT max 25, STEERING max 15". The Intake Gate says "No hard count cap", and SOUL already has P1-P10.
  - **Retire by age:** "idle 30+ days → retire". R24 and SELF say an entry leaves "never by age", and no trigger data exists.
  - **Auto-promotion:** "Pattern seen 3x OR user approves" and "L0 Auto-deploy (confidence-gated)". SELF: "the human gate is the only promotion path", and P5 forbids a confidence gate.
  - **STEERING advisory:** STEERING is marked "intake advisory", while the Intake Gate applies to STEERING too.
- **action:** delete; PROMOTE = an eligible 3× GC row plus the person's approval, as the skill's own :134 says. Coverage-by-gate retirement stays.
- **with it:** the D1-27 governance dimension. **risk:** low.

### D4-09 · s_qa "WTF Gate", 20-fix cap and [BLOCK] escalations
- **where:** `backend/skills/s_qa/INSTRUCTIONS.md:128-165,178,201,213,217,226,236` (~46)
- **evidence:**
  - quoted: "If score >= 5: HALT immediately … [BLOCK] escalation — the pipeline pauses", "Hard cap: 20 fixes per session", "[BLOCK] Unexpected regression … I need direction: 1. … 2. … 3.".
  - No product rule states a fix score or fix cap. These conflict with SOUL P10 ("which fix — is mine to decide") and P5 (a stop decided by the model scoring its own fixes).
  - `core/escalation.py:86` `WTF_GATE_TRIGGERED` has no reader.
- **action:** delete. **with it:** the report line and the Verification and Rules bullets. **risk:** low.

### D4-10 · s_pptx "Visual QA (MANDATORY — use subagents)" loop with no budget
- **where:** `backend/skills/s_pptx/INSTRUCTIONS.md:221-262` (removed with D3-02 if that lands)
- **evidence:**
  - quoted: "Repeat until a full pass reveals no new issues", "Do not declare success until you've completed at least one fix-and-verify cycle".
  - The loop ends only on a model's opinion, with no counter (SOUL P5: "Every model loop has a budget held by a counter"). P10 calls more review rounds to feel safe anxious ceremony.
  - It claims thumbnail.py is "always available", but the script needs `soffice` and `pdftoppm`.
- **action:** delete. **risk:** low.

### D4-11 · s_tavily-search ships one person's account plan and key-file path as product facts
- **where:** `backend/skills/s_tavily-search/SKILL.md:22-53,306,321,324,334-335,352-353` (~40)
- **evidence:**
  - quoted: "This account is on the free Researcher plan (1,000 credits/month)", "On a 432 … STOP and tell the user; wait for the monthly reset", "The key lives in `~/.swarm-ai/SwarmWS/.claude/settings.local.json`".
  - No product code writes `TAVILY_API_KEY` there. This fails the R30#3 strip test and SOUL P7.
- **action:** delete (keep the generic `$TAVILY_API_KEY` usage and the credit table). **risk:** low.

### D4-12 · s_frontend-design "MANDATORY: Generate Design System Before Coding … NOT optional"
- **where:** `backend/skills/s_frontend-design/SKILL.md:14-22`, `INSTRUCTIONS.md:144-145,188-190` (~14)
- **evidence:**
  - The step is required "Before writing ANY frontend code", and only the user, not the repo, can exempt it. That contradicts the skill's own `INSTRUCTIONS.md:14-16` (the repo's design system is authoritative).
  - The product-mandated read is only AGENT R15 (`data/design-judgment.md`), which stays.
- **action:** delete the MANDATORY / NOT optional / "commit fully" wording; the generator stays as a tool. **risk:** low.

### D4-13 · s_job-manager asks before creating, editing or deleting a job the person just asked for
- **where:** `backend/skills/s_job-manager/INSTRUCTIONS.md:143-146,148,159,164,170-171`
- **evidence:**
  - quoted: "Confirm with user before creating … (don't auto-create — this is an external action)", "Always confirm before create/edit/delete", "Jobs are disabled by default if user says 'set up'".
  - A user job is a local YAML row (`jobs/paths.py:22`), created `enabled: True` by default (`job_manager.py:179`).
  - AGENT keeps approval prompts for dangerous or external actions, and P10 counts "do you approve …?" as a failure.
- **action:** delete; disclose what was scheduled in one line. **risk:** medium (a job runs agent tasks later, unattended; its tools are limited by `jobs/models.py:136-138`).

### D4-14 · s_narrative-writing approval loops and MUSTs it cannot meet
- **where:** `backend/skills/s_narrative-writing/INSTRUCTIONS.md:70-75,89-90,130,135,148,173-175,237,257-260,433-435`, and `reference/templates/*.md:~11-14` (~25)
- **evidence:**
  - **Approvals:** "Review with user — Iterate until user approves — Move to next section", plus a confirmation pass even when nothing is `[TBD]`. P10 and AGENT § Escalation: ask only for an intent that cannot be read one way.
  - **Print rules:** "MUST use minimum 10pt body text", "MUST verify six-page limit" (while the file itself says page count is not measurable in markdown), "Meetings MUST start with silent reading". These are rules for print and human teams that the agent can neither meet nor check.
- **action:** delete; the confirmation applies only when open `[TBD]`s remain. **risk:** medium (changes when the person sees the draft).

### D4-15 · Hard output-location rules
- **where:** `backend/skills/s_xlsx/INSTRUCTIONS.md:59-67` and `s_frontend-design/INSTRUCTIONS.md:51-63` (~20)
- **evidence:** quoted: "All generated .xlsx files should be saved to `~/.swarm-ai/SwarmWS/Knowledge/Notes/`" and "Entry file must always be named `index.html`". No product rule routes outputs, and the literal path is wrong when the workspace moves (`config.py:82-90` reads `SWARM_WORKSPACE`).
- **action:** delete. **risk:** low.

### D4-16 · Frozen counts in shipped skill text
- **where:** `backend/skills/s_frontend-design/SKILL.md:22`, `INSTRUCTIONS.md:67,102-115,150-152,167`, `manifest.yaml:9` (~12; the loops-health ones are in D4-02)
- **evidence:** AGENT R30#4/#7. They are already wrong: styles.csv has 84 rows (docs say 67), typography 73 (57), landing 27 (24).
- **action:** delete the numbers. **risk:** low.

### D4-17 · s_github-trending ranks repos by "SwarmAI interests"
- **where:** `backend/skills/s_github-trending/INSTRUCTIONS.md:40-58` (~19)
- **evidence:** quoted: "Tag each repo by relevance to SwarmAI interests", "Any repos relevant to current SwarmAI work?". SOUL P7. The description already says "your interests".
- **action:** delete the fixed tag table and the two bullets. **risk:** low.

### D4-18 · s_radar-todo caps proactive ToDos at 2 per session
- **where:** `backend/skills/s_radar-todo/SKILL.md:276-285,310-311,373` (~16)
- **evidence:** quoted: "Max 2 proactive todos per session … the 3rd one isn't important enough. Save it for next session or don't create it". AGENT § Planning with ToDos: capture deferred work "proactively … when real deferred work exists", with no cap. The skill itself says no ToDo is written after the session, so "save it" drops the work.
- **action:** delete (the announce rule stays). **risk:** low.

### D4-19 · s_radar-todo lifecycle table says ToDos are auto-cancelled
- **where:** `backend/skills/s_radar-todo/SKILL.md:328-351` (~24)
- **evidence:** "Soft expire >30 days → cancelled" and `soft_expire_days`/`overdue_cancel_days` have 0 code hits. `schemas/todo.py:226-230`: "shown in Needs You (never closed on a timer)". This is a rule stated nowhere and implemented nowhere.
- **action:** delete. **risk:** low.

### D4-20 · s_qa test instructions that contradict § Coding Execution Safety and R9, plus a mandatory `fix(qa):` commit convention
- **where:** `backend/skills/s_qa/INSTRUCTIONS.md:42-48,64,87-95,126,181,215,225,235`, and `s_repo-to-ddd/INSTRUCTIONS.md:378-382` (~22)
- **evidence:**
  - **Wider runs:** "If a module has failed before, test it more thoroughly even if it's not in the changeset", and `go test ./...`. That conflicts with "every run answers a question", R9 and P10's "wider runs".
  - **Uncapped commands:** pytest and vitest commands with no wall-clock cap, and `| tail -10`. That conflicts with AGENT § Tests.
  - **Commit convention:** "Atomic commits only — one fix per commit, with `fix(qa):` prefix". R6 says branches and commits follow the repo's convention, and SOUL P7 says the same.
- **action:** delete the widening line, the uncapped examples and the commit convention; the product rule already says how to run tests. **risk:** low.

### D4-21 · s_context-hygiene tells the agent to edit and delete MEMORY/EVOLUTION entries in place
- **where:** `backend/skills/s_context-hygiene/INSTRUCTIONS.md:41,102,131-132` and `scripts/scan.py:101-104,121` (~8)
- **evidence:** "Edit `.context/` directly", "DELETE on sight, in-place" for runtime files including MEMORY and EVOLUTION. R22 routes the person's edits through `governed_edit.apply_user_edit`. R24 says an entry leaves only by override or by withdrawal (`scripts.knowledge_withdraw`, on the person's words).
- **action:** delete for MEMORY/EVOLUTION (route to override or withdrawal); keep the hand-edit path for STEERING, USER, TOOLS and SELF. **risk:** medium (this is the path the person uses to slim files).

### D4-22 · s_save-context "Handoff files older than 14 days can be safely deleted"
- **where:** `backend/skills/s_save-context/INSTRUCTIONS.md:146-149`
- **evidence:** it claims their content "should have been absorbed into MEMORY.md", but no CDF source reads Handoffs (`grep Handoffs core/ingestion` → 0). This tells the agent to delete stored user files on a false premise (SOUL P4).
- **action:** delete. **risk:** low.

### D4-23 · Pollinate cut card: "after three failing cuts, stop and ask the person"
- **where:** `backend/skills/s_pollinate/cards/cut.md:70-72`
- **evidence:** AGENT § Escalation: "A mechanical dead end (… retries exhausted) is mine to resolve or report, never a question." The three-cut counter itself is the loop budget SOUL P5 requires.
- **action:** **keep the counter, delete the ask.** At three failures on one check, deliver the best passing version and name the failing check in the delivery paragraph (`INSTRUCTIONS.md:354-355` already covers this). Deleting the whole line would leave the loop unbudgeted.
- **risk:** low.

### D4-24 · Motion video: rubric "mean ≥ 0.75, no zero" as the done gate, a 6-issue defect cap, and a stop for films over 2 minutes
- **where:** `backend/skills/s_motion-video/SKILL.md:71`, `references/craft-rubric.md:7-8,42-43,207,215,229,235`, `INSTRUCTIONS.md:125-126,195` (~11)
- **evidence:**
  - **Rubric gate:** the score is the agent's own judgment of its own cut. SOUL P5: a gate never decides from "a model's opinion of its own work".
  - **6-issue cap:** it drops real findings. SOUL P6 ("never cut working work to hit a number") and AGENT § Fixing review findings ("Collect the whole round").
  - **2-minute stop:** this length-based stop conflicts with P10 and with the skill's own "ask at most once … do not stop again" (`INSTRUCTIONS.md:56-61`).
  - No product rule states any of them.
- **action:** delete the threshold (scores stay as findings), the "at most 6", and "or the film is longer than 2 minutes". **risk:** medium for the threshold (it changes when "done" may be said).

### D4-25 · s_project-manager "Always confirm before renaming" and s_skill-builder "Get user approval before making changes"
- **where:** `backend/skills/s_project-manager/SKILL.md:767-769` and `s_skill-builder/INSTRUCTIONS.md:386-389`
- **evidence:** the person's request already names the change, and both acts are local and reversible. SOUL P10 counts "do you approve …?" as a failure; AGENT keeps approvals for dangerous, irreversible or off-machine acts. (s_project-manager's delete confirmation stays: it guards an irreplaceable store, SOUL P4.)
- **action:** delete. **risk:** low.

### D4-26 · s_ddd-distribute's mandatory "which targets?" question
- **where:** `backend/skills/s_ddd-distribute/SKILL.md:13-16,38-45`
- **evidence:** quoted: "Confirm the subset — ask the human WHICH declared target(s) to emit now". Emitting writes a local tree, and the ceiling is enforced in code (`core/ddd_distribution_policy.py`). Publishing and pushing keep their own approval.
- **action:** delete; emit the declared set or the named one, and say which. **risk:** low.

### D4-27 · s_deep-research "The user is bilingual (EN/CN)"
- **where:** `backend/skills/s_deep-research/SKILL.md:75-85`
- **evidence:** a fact about one user in shipped text (R30#3, SOUL P7). The user's languages belong in USER.md.
- **action:** delete. **risk:** low.

### D4-28 · `md2pdf.sh --preset pe-review`
- **where:** `backend/skills/s_pdf/scripts/md2pdf.sh:22,34,52-53,106-113,121,167,171,182` and `INSTRUCTIONS.md:88-89` (~14)
- **evidence:** a preset named for one organisation's review role (SOUL P7). Its options are reachable with `--toc --page letter` and pandoc variables.
- **action:** delete. **risk:** low.

### D4-29 · s_docx "Legal, academic, business, or government docs → Redlining workflow (required)"
- **where:** `backend/skills/s_docx/INSTRUCTIONS.md:31-35`
- **evidence:** this forces tracked changes on almost every document, including when the person asks for a direct edit. No product rule states it. "Someone else's document → Redlining (recommended)" already covers the case.
- **action:** delete the required category. **risk:** low.

### D4-30 · s_library shipped example with the author's path and SwarmAI's own project
- **where:** `backend/skills/s_library/SKILL.md:36`
- **evidence:** `mount --path ~/Desktop/AI-Native/some-repo --scope SwarmAI` (R30#7, SOUL P7).
- **action:** use `<path> --scope <project>`. **risk:** low.

### D4-31 · `SKILL_CATEGORIES` names SwarmAI's own DDD skills
- **where:** `backend/core/skill_registry.py:40` (`"health-check"`, `"chat-brain-check"`)
- **evidence:** neither is a built-in. AGENTS.md:704-707 says they "belong to the SwarmAI DDD". A product map that matches only SwarmAI's own Brain fails SOUL P7.
- **action:** delete the two names (they fall to Utilities like any DDD skill). **with it:** `tests/test_skill_registry.py:72-81` if it asserts them. **risk:** low.

---

## 5. Needs the person's call (not counted above)

1. **The eval check in the push gate (`CLAUDE.md:17-18`, `AGENTS.md:710-713,758-761`, `backend/scripts/ci_eval_gate.py:21-30,160-162`).** These say: no push unless `ci_eval_gate.py` is green. That gate blocks after any code change until someone runs `eval_runner.py run` (`ci_eval_gate.py:106-136`). The product rule (AGENT § Coding Execution Safety, Eval) says never run OS Eval "by hand from a coding task", and SELF.md says "Eval and commit trailers have NO gate". It is **not** self-made: the docstring cites the person's own STEERING #5 ("Push 门禁是质量不是审批", i.e. the push gate is about quality, not approval), and `prod.sh:146-149` quotes "本地必须跑完 Eval 才放行" (eval must run to completion locally before anything is let through), then moves that check to the release boundary (`cmd_release`). Options: **A** drop check 3 from the push gate and keep the eval gate at release, where prod.sh already runs it (I lean A, because it matches both the product rule and prod.sh's own move). **B** keep it at push and amend the product rule for this repo. With A, the unused `--project` argument (`ci_eval_gate.py:172`) goes too.
2. **PPTX Maker App (D1-01)** and **retiring the Research App's skill (D3-05).** Both reverse Apps the person chose in the canary decision.
3. **The research profile versus `s_expert-review:36`.** "In a pipeline run do NOT use this skill" contradicts `stages/think.research.md:18`, which sends claims to s_expert-review, because the research profile has no REVIEW stage (`lifecycle.py:113`). Neither line is junk; one sentence needs to name the exception. It is a fix, not a deletion.

## 6. Found outside this area (passed on to the run that owns it)

- **High risk: `backend/hooks/context_health_hook.py:1571,1598-1611` deletes `Knowledge/Archives/*.md` older than 365 days** (archived DailyActivity session logs), with no backup and no approval (`f.unlink()`). SOUL P4 and the Safety section forbid destroying user stores without a human OK and a backup, and SWARMAI.md describes Archives as "retired, still keyword-recallable". This is a candidate for deletion of the delete step, not a new rule.
- `core/escalation.py` (inform/consult/block, `TRIGGER_TYPES` with no reader), `routers/escalations.py` and the attention collector: after D4-06, nothing produces escalations. The owning run decides whether to delete the store.
- `core/backup_manager.py:114-116` still backs up the v1 files `pollinate-prefs.json`, `pollinate-accounts.yaml` and `pollinate-backlog.json`, which have no other reader or writer.
- `core/skill_creator.py:39-46` tells its agent to invoke `/skill-creator`, which does not exist.
- The stale `locked_write` comments in `core/context_directory_loader.py:354`, `core/memory_validation.py:9,58`, `scripts/knowledge_usage_report.py:36-37`.
- The `jobs/job_manager.py:6,212,266` and `executor.py:223` "edit jobs.yaml" strings.
- `core/session_router.py:2297-2302` suggests `/s_whisper-transcribe` in Hive sessions, where the skill is not projected.
- `security_hooks.py:5028,3876` tombstone comments for removed gates (that file is being changed by another run).
- `backend/core/ddd_bindings.py:955-975`: `describe_project_ddd_line`'s only caller is the uncollected test in D1-02.

## 7. Checked and kept (looked suspicious, has a reader or an owner)

- **S1 "at most 3 units per message" cap** (`s_persist/SKILL.md:156-157,256-257`; `core/ingestion/contracts_v2.py:565`). The CDF design adds it on purpose to narrow the S1 injection channel (`docs/design/2026-10-26-swarm-cognitive-distillation-flow.md:442,1156`). It is a security control, and R32 says never to weaken one.
- **`visibility:` skill frontmatter and the owner-only filter** (`skill_registry.py:106-121`, `routers/skills.py:86-113`). No shipped skill sets it, but it is the chosen replacement for the reserved name prefixes (all-user fix list E1: "a skill declares owner-only in its SKILL.md frontmatter instead"). Before ever deleting it, the internal toolkit (not on this machine) must be checked.
- **Built-in `_shared` branch** in `projection_layer.py:466-480`: inert today, used by D3-01.
- **s_frontend-design `data/design-judgment.md`**: mandated by AGENT R15. The modern-web-guidance tree and `web_guidance.py` are tested in BVT. `slide_bold_previews/*.md` is read by `recommend_systems.py:40`.
- **OOXML schemas**: read by `validation/base.py`; only the second copy is a candidate.
- **Pollinate**:
  - the review cap "2 rounds, 3 changes on 3 slides", "two variants the first time", and "restyle keeps ≥90% of sections": all from the person's design doc or guarding the person's content.
  - "ask at most once", and the cut-conflict question: only the person knows whose edit wins.
- **Motion-video**: the per-scene and craft-round budgets are loop counters (SOUL P5). Its NOTICE references all exist, and the content is the person's decision.
- **s_swarm-out**: every CLI command it names exists. Its placement text ("Elastic Workers first") matches `core/carriers/placement.py:23-26` and the person's correction that Elastic Workers come first. (The Brain still holds an older decision entry with a warm-EC2-first order, but code and skill agree with the correction.)
- **s_bot-builder**: endpoints and `bots change` flags exist, and nothing contradicts "a failing Bot keeps waking".
- **s_radar-todo**: `todo_db.py` subcommands, including `suggest-done`, and the hand-off route exist.
- **s_notify `notify.py`**: real backend callers (log_patrol, session_health_probe, eval_scheduled, executor). Not a duplicate of Inbox or Needs You.
- **s_job-manager vs Bots**: different jobs; only the inbox example overlapped (D3-16).
- **s_github-trending vs the Inbox trend lane**: the feed reads the keys the skill documents, and the skill also works with the feed off.
- **s_golden-case PRODUCT_CAP 50 / TOTAL_CAP 80**: the person asked (`docs/design/2026-10-26-eval-as-product.md:25,32`).
- **s_memory-distill** (`ingest wake` exists), **s_learn-content / s_library / s_persist** (distinct outcomes), **s_save-context vs s_persist**, **s_system-health vs s_loops-health** (different axes).
- **s_autonomous-pipeline**:
  - every `pipeline-v1` subcommand, check id and profile it names exists.
  - `deliver.md:15` already keeps REPORT out of the repo, matching the person's 2026-12-15 decision.
  - its caps are engine constants (`lifecycle.py:41-69`).
  - the Gate-0 scope budget is backed by `EXPERT_TOOL_CAP`.
- **s_expert-review**: the two-round cap is AGENT R2, and `expert_verdicts record` is an owner-decided benchmark that is "not a gate".
- **s_feature-map**: every command exists.
- **s_project-manager**: the delete confirmation (an irreplaceable store), "SwarmAI cannot be renamed" (enforced in code), and `verify_ddd_complete.py` (live).
- **`ddd_native_shipped_hashes.py`**: no caller, but it is the named generator of the `ddd_native_shipped.py` table that `classify_copy` reads.
- **`templates/project-agents` runner.yaml / swarmai.yaml**: identical bodies, but each is seeded and hash-checked per Brain. `templates/bots/inbox` is byte-compared at seed time.
- **CLAUDE.md "commits land on main, never push a branch", worktree, and expert review here**: the repo's own convention, allowed by R6, SOUL P7 and SELF.md.
- **BOOTSTRAP.md "delete this file"**: no code deletes it, so the instruction is load-bearing.
- **The AGENTS.md CAPABILITIES block and AI_CONTEXT.md evidence paths**: all exist.
- **Frontmatter `platform`, `version`, `python-deps`, `disable-model-invocation`, and manifest `dependencies.npm`**: real readers.

## Coverage

All 42 built-in skills under `backend/skills/` were covered by one of five sweeps. Each sweep's per-file read/grep log is summarised here.
- **Pollinate and motion-video**: SKILL, INSTRUCTIONS, cards, kinds and brand read; scripts and tests by grep.
- **pptx, docx, pdf, xlsx and frontend-design**: SKILL, manifest and INSTRUCTIONS read; vendored trees diffed and checked for readers.
- **The 11 cognition skills**: read whole, with `loops_health_check.py` read whole.
- **The 9 coding and DDD skills plus `templates/ddd-skills`**: SKILL, INSTRUCTIONS and stage cards read; large helpers by def list and targeted ranges.
- **The 15 work/ops skills plus `templates/bots` and `project-agents`**: read whole.
- **Cross-cutting**: frontmatter keys of all 42 skills, all 13 skill manifests, `skill_manager`, `skill_registry`, `manifest_loader`, `skill_listing`, `ddd_skill_registry`, `routers/skills.py`, the Capabilities overlay, `backend/apps/*` (app.json and package sizes), `CLAUDE.md`, the referenced parts of `AGENTS.md` and `AI_CONTEXT.md`, `backend/context/*.md` (whole for BOOTSTRAP/TOOLS/STEERING/EVOLUTION/MEMORY; grep and targeted ranges for the rest), and `backend/experts/*` frontmatter and references.

Re-verified by hand in this session:
- the OOXML diff (2 files differ, 21,821 lines)
- the missing frontend-design CSVs
- the `web-design-review` and `ai-pptx` dead names
- `check_specs` callers, `derived_from` readers, the calm-piano reader, the cut.md text
- the loops-health retired `--auto-fix` and the job still passing it
- the unread `evolution` config keys, the S1 cap provenance, the Bias A lines, the `.sh` `python3` call
- `spawn_budget` callers, the missing `advance` subcommand, `check_review_scope` callers, the empty `VERBATIM_PAIRS`, the escalation producers
- the s_research App binding, the SkillGuard callers, the PPTX Maker targets and readers
- the eval push-gate provenance, the Archives deletion in the health hook
