---
title: Caller inventory — where the daemon takes "the person" on trust
date: 2026-11-30
created: 2026-11-30
updated: 2026-12-29
project: SwarmAI
---

# Caller inventory: where the daemon takes "the person" on trust

The input for trust boundary step 2 (enforcement). Step 1, which adds this file, issues caller credentials and identifies every request without refusing any: `core/caller_identity.py` (person key per daemon start, in memory only; `agent:<session>` key per CLI session in `SWARM_CALLER_KEY`; `job:<id>` key per job run), `POST /api/caller/claim` (`routers/caller.py`, `core/caller_claim.py`: only the installed app binary outside the daemon's process tree gets the person key), `middleware/caller_identity.py` (`request.state.caller` on every request; the Hive login class from `middleware/hive_auth.py`: the Host's `host` / `host-b` key is `hive`, a person's web login `person`), and the counts per route, method and caller kind in `<data dir>/state/caller_counts.json`, printed by `"$SWARM_BACKEND_BIN" py -m scripts.caller_report` (the unsafe-method routes reached with no credential are listed last).

All paths are repo-relative. Every line number was read at `1be2d0cec` and then carried over the lines step 1 moved: a snapshot for step 2, so line numbers drift as the code changes; find each place by its symbol. Before step 1 the FastAPI daemon (`backend/`) had no per-request caller credential; still, nothing decides on one. Each HTTP request is treated as the person unless the request body says otherwise (`by`, `origin`, `answered_by`), or a default parameter fills in `"person"` / `"user"`. Today the narrower checks are these:

- `X-Swarm-User-Action`: a header that only has to be present, or carry a fixed value. It is listed in (c).
- Loopback checks: `routers/ingestion_redact.py:42-47`, `routers/cognition_health.py:254-262`.
- A process-tree peer check: `core/inbox/caller.py:109` `check_caller`, used by `routers/inbox.py:105,450` and `routers/bots.py:117`.
- Two real secrets: `X-Swarm-Credentials-Token` (`routers/aws_account.py:352-354`) and `X-Swarm-Wake` (`routers/ingestion_wake.py:17`).
- A Bash-side gate: `core/run_owner_gate.py:517` (`swarm_out_ops.person_only_match`) refuses agent shell commands that call person-only routes.

This document lists facts only. The "should become" column in (a) is the only judgment, and it is one word.

---

## (a) Functions and call sites that record a decision or actor with a `person` / `user` default

"Auto path passes person/user?" marks a daemon-internal, automatic, or agent-run path that ends up recorded as the person or user.

### (a1) Defaults and hardcoded values

| path:line | function | parameter (default) | what it records | called by | auto path passes person/user? | should become |
|---|---|---|---|---|---|---|
| backend/core/run_protocol/engine.py:1998 | `RunEngine.answer_decision` | `by="person"` (:1999) | `human_answer` event (else `host_answer`, :2016); `decision.answer(answered_by="user")` (:2012-2013) | pipeline_human.py:148, :167 | no | caller |
| backend/core/run_protocol/decision.py:116 | `answer` | `answered_by="user"` (:117) | `answered_by` of the bound answer | engine.py:2012; decision.py:145 (`"evidence"`) | no | caller |
| backend/core/pipeline_human.py:133 | `record_card_answer` | `by="person"` | pipeline decision pick → `answer_decision` | security_hooks.py:2729-2730 (passes `by` only when `answered_by=="host"`) | no | caller |
| backend/core/pipeline_human.py:158 | `answer_from_dashboard` | `by="person"` (:160) | pipeline decision pick → `answer_decision` | routers/pipelines.py:246 (POST `/api/pipelines/{run_id}/decision`, no `by`); swarm_out_decisions.py:162 lambda | no | caller |
| backend/core/swarm_out_decisions.py:162 | `DecisionMirror.__init__` (`_record` lambda) | `by="person"` | Hive decision answered off-card → `answer_from_dashboard(source="swarm_out")` | `_answer` :391 (`by` from :380 `self._by.get(key, "person")`, filled from the bridge file :288) | no | caller |
| backend/core/run_protocol/landing.py:207 | `approve_from_event` | `authorized_by="person"` (:208) | `auth` event (the person's has no `authorized_by` field, :220-221) | run_owner_gate.py:677 (`authorized_by=by`); engine.py:2476 (no arg) in `confirm_landed_by_person` (engine.py:2460) ← routers/pipelines.py:757 (POST `/api/pipelines/{run_id}/confirm-landed`) | no | caller |
| backend/core/run_owner_gate.py:525 | `_decide` | `approved_by="person"` (:527) | handed to `_record_approval` (:578) | run_owner_gate.py:797 (`_pipeline_decision`) | no | caller |
| backend/core/run_owner_gate.py:664 | `_record_approval` | `by="person"` | `landing.approve_from_event(authorized_by=by)` (:677-678) | run_owner_gate.py:578 | no | caller |
| backend/core/run_owner_gate.py:781 | `_pipeline_decision` (in `create_run_owner_gate`) | local `approved_by = "person"`; :790 `"host" if who == "host" else "person"` | who approved a v1 land request (from `consume_land_approval`) | gate hook | no | caller |
| backend/core/security_hooks.py:859 | `record_land_approval` | `by="person"`; stored as `"host"` or `"person"` (:867) | `_LAND_APPROVALS` entry consumed by run_owner_gate | security_hooks.py:3105 (`by="host"`, agent self-landing); :3207 (`by=decided_by`) | no | caller |
| backend/core/permission_manager.py:344 | `pop_decided_by` | returns `"person"` when no entry (:346) | who decided a permission prompt | security_hooks.py:3197, :3373 | any decision without `by="host"` reads as person | caller |
| backend/core/permission_manager.py:348 | `set_permission_decision` | `by="person"` | `_decided_by` (only `host` is stored, :355-358) | session_unit.py:5068 | no | caller |
| backend/core/permission_prompt.py:53 | `record_decision` | `by="person"` (:54) | `decided_by` on the stored prompt block (host only, :62) | session_unit.py:5078 | no | caller |
| backend/core/session_unit.py:5056 | `SessionUnit._deliver_permission_decision` | `by="person"` | → `set_permission_decision`, `record_decision` | session_unit.py:5113 | no | caller |
| backend/core/session_unit.py:5084 | `SessionUnit.continue_with_permission` | `by="person"` (:5085) | as above | session_router.py:6598 | no | caller |
| backend/core/session_router.py:6554 | `continue_with_cmd_permission` | `by="person"` (:6555) | as above | routers/chat.py:1744 (POST `/api/chat/cmd-permission-continue`, no `by`); swarm_out_bridge.py:371 (`by` from bridge file :363) | no | caller |
| backend/core/session_router.py:6578 | `_continue_with_cmd_permission_impl` | `by="person"` (:6580) | as above | session_router.py:6565, :6570 | no | caller |
| backend/core/session_router.py:6486 | `continue_with_answer` | `answered_by="person"` (:6488) | `question_prompt.record_answer` (:6536-6538), `set_answer` | routers/chat.py:729 (POST `/api/chat/answer-question`, no `answered_by`); task_manager.py:354 (POST `/api/tasks/{id}/message` → routers/tasks.py:161); swarm_out_decisions.py:383; swarm_out_bridge.py:365; channels/gateway.py:2182 (`"auto"`) | no | caller |
| backend/core/session_router.py:6511 | `_continue_with_answer_impl` | `answered_by="person"` (:6513) | as above | session_router.py:6497, :6502 | no | caller |
| backend/core/session_unit.py:4943 | `SessionUnit.continue_with_answer` | `answered_by="person"` (:4945) | `ask_question_manager.set_answer` (:4976-4977, :5046) | session_router.py:6546 | no | caller |
| backend/core/ask_question_manager.py:164 | `AskQuestionManager.set_answer` | `answered_by="person"` (:165); anything other than `auto`/`host` is stored as `person` (:172-173) | read by security_hooks.py:2657 `pop_answered_by`; decides pipeline `human_answer` (:2723), staged-file adoption (:2711), Hive forward (:2708) | session_unit.py:4976, :5046; swarm_out_wait_card.py:516 (`"host"`) | no | caller |
| backend/core/question_prompt.py:39 | `record_answer` | `answered_by=None` (:40) | `answered_by` on the stored question block (database/sqlite.py:962 keeps person/host only) | session_router.py:6538 | no | caller |
| backend/core/swarm_out.py:3375 | `answer` | `answered_by="person"` (:3378) | answer file on the Hive bridge; person → `_record_person_answer` (:3435-3436, :3470-3471) | routers/swarm_out.py:965 (POST `/api/swarm-out/asks/{hive}/{session}/{request}/answer`, no actor); swarm_out_wait_card.py:425 (`via="chat"`); :515 (`"host"`) | no | caller |
| backend/core/swarm_out.py:3513 | `_record_person_answer` | hardcoded `"person"` (:3518) | `answer_wait` entry of the run's decision record | swarm_out.py:3436, :3471 | no | caller |
| backend/core/swarm_out.py:1476-1478 | `dispatch_spec` path (decision-record first line) | `"agent" if _session_or_none(dispatched_from) else "person"` | `dispatch` entry `by` | POST `/api/swarm-out/dispatch`, `/dispatch/batch` (session from the request body) | a dispatch without `session` is recorded as person | caller |
| backend/routers/swarm_out_remote.py:176 | remote proxy handler | hardcoded `"person"` | `said` / `answer_wait` entry for every proxied POST `chat/stream`, `chat/answer-question`, `chat/cmd-permission-continue` (:166-168) | any HTTP caller of `/api/swarm-out/remote/...` | no | caller |
| backend/core/swarm_out_actor.py:107 | `actor` | `"person" if by == "person" else "agent"` (:113) | `Actor` used for checks (`check` :116) and the decision record (`record` :325-329) | routers/swarm_out.py:213-216 `_actor` | no | caller |
| backend/core/swarm_out_actor.py:309 | `hand_over` → `adopt(..., "person", HAND_OVER_WHY)` | hardcoded `"person"` | `adopt` entry by person | routers/swarm_out.py:633 (POST `/api/swarm-out/sessions/hand-over`) | no | caller |
| backend/core/swarm_out_plans.py:519 | `hand_over` → `swarm_run.set_owner(..., "person", ...)` | hardcoded `"person"` | plan owner change by person | swarm_out_actor.py:313 | no | caller |
| backend/core/swarm_out_record.py:411 | `answer_ask` | `entry("person", ...)` (:419) | the person's keep/revert | routers/swarm_out.py:840 (POST `/runs/{id}/ask-person/answer`) | no | caller |
| backend/core/escalation.py:281 | `resolve` | `resolved_by="user"` | escalation `resolved_by` | routers/escalations.py:105 (`body.resolved_by`, model default `"user"` :41); escalation.py:422 (`"timeout"`) | no | caller |
| backend/core/bots/executor.py:732 | `close_loop` | hardcoded `by="person"` (:738) | ledger `close` record | routers/bots.py:417 | no | caller |
| backend/core/bots/executor.py:956 | `approve_class` | hardcoded `by="person"` (:974) | `class_change` record | routers/bots.py:447 | no | caller |
| backend/core/bots/executor.py:979 | `demote_class` | `by` (required kw) | `class_change` record (:989) | routers/bots.py:463-464 (`by="person"` hardcoded); executor.py:1012-1014 (`by="bot"`) | no | caller |
| backend/core/context_staging.py:536 | `adopt` | `actor="person"` | `decided_by` (:573); governed-edit actor `f"user:{actor}:staged-change"` (:563-564) | routers/context_staging.py:52 (`actor="person"`, routes :88); context_staging.py:721 | no | caller |
| backend/core/context_staging.py:580 | `discard` | `actor="person"` | `decided_by` (:595) | routers/context_staging.py:52 (route :95); context_staging.py:724 | no | caller |
| backend/core/ingestion/governed_edit.py:243 | `apply_user_edit` | `actor="user"` (:244) | write-journal actor for a governed file edit | see call-site rows below | see below | caller |
| backend/core/ingestion/governed_edit.py:311 | `move_tree` | `actor="user"` | → `apply_user_tree_move` (:316) | swarm_workspace_manager.py:2877 (rename; ← routers/projects.py:171), :3008 (delete; ← routers/projects.py:197); neither passes an actor | no | caller |
| backend/core/ingestion/governed_edit.py:427 | `apply_user_tree_move` | `actor="user"` (:428) | journaled tree move | governed_edit.py:316; ingestion/api.py:252 | no | caller |
| backend/core/ingestion/governed_edit.py:545 | `_insert_redact_plan` | `actor="user"` (:546) | redact plan / relation actor (:553-556) | governed_edit withdraw path | no | caller |
| backend/core/ingestion/governed_edit.py:640 | `redact` | `actor` must be `"user"` (:642-644) | user-only withdrawal | routers/ingestion_redact.py:55 (`actor="user"`) | no | caller |
| backend/core/ingestion/api.py:232 | `apply_user_edit` (wrapper) | `actor="user"` (:233) | → governed_edit | routers/workspace*.py, library_health.py | no | caller |
| backend/core/ingestion/api.py:248 | `apply_user_tree_move` (wrapper) | `actor="user"` (:249) | → governed_edit | — | no | caller |
| backend/routers/workspace_api.py:1876, :1973, :2057, :2137, :2243, :2247 | PUT `/workspace/file` (:1823), POST `/workspace/file` (:1925), DELETE `/workspace/folders` (:2018), POST `/workspace/trash` (:2082), PUT `/workspace/rename` (:2176) | hardcoded `actor="user"` | governed edit actor | HTTP | no | caller |
| backend/routers/workspace.py:720, :812 | POST `/{agent_id}/upload` (:642), PUT `/{agent_id}/write` (:751) | hardcoded `actor="user"` | governed edit actor | HTTP | no | caller |
| backend/core/library_health.py:249-250 | `apply_action` (`delete_empty`) | hardcoded `actor="user"` | governed delete | only routers/library_api.py:427 (POST action, `confirm=True`). Correction to the lead: the weekly `auto_archive` (library_health.py:277, :286) runs `archive_old_logs`, which never calls `apply_user_edit` | no | caller |
| backend/core/swarm_workspace_manager.py:1652-1653 | `migrate_project_to_six_section` → `_migrate_layout_to_numbered` (:1616) | no actor → `"user"` | governed create+delete moves | no in-repo caller of `migrate_project_to_six_section` (:1505); skills/s_project-manager/SKILL.md:109 tells the agent to call it | yes (agent-run) | caller |
| backend/core/ddd_skeleton.py:145 | `align_project` | no actor → `"user"` | governed edit | backend/scripts/artifact_cli.py:733 (agent CLI `ddd-skeleton-align --apply`) | yes (agent-run) | caller |
| backend/core/ddd_format.py:418 | `apply_project` | no actor → `"user"` | governed edit | backend/scripts/artifact_cli.py:656 (agent CLI `ddd-format --apply`) | yes (agent-run) | caller |
| backend/core/evolution/governance_miner.py:340-341 | `mark_gc_decision` (:296) | `actor="user:governance"` | governed edit of EVOLUTION.md | eval_service.py:1576 ← routers/eval.py:762 | no | caller |
| backend/routers/workspace_config.py:125, :214, :275, :325, :351 | PUT skills (:103), PUT mcps (:166), POST/PUT/DELETE knowledgebases (:243, :288, :331) | hardcoded `changed_by="user"` (core/audit_manager.py:43 defaults to `"system"`) | audit log `changed_by` | HTTP | no | caller |
| backend/core/swarm_workspace_manager.py:2631 | `create_project` | `source="user"` (:2632) | project `update_history` source (:2704) | routers/projects.py:75 (no source); backend/scripts/probe_ddd.py:34, :49, :76 | yes (probe script) | caller |
| backend/core/swarm_workspace_manager.py:2745 | `update_project` | `source="user"` (:2749) | `update_history` source | routers/projects.py:171-172 (`source="user"`) | no | caller |
| backend/routers/chat.py:532 | `chat_stream` → `run_conversation` | `input_origin="host" if body.origin=="host" else "person"` | CDF provenance: `user_message` events (core/session_inputs.py:283-302); user-row metadata (session_router.py:2514) | any HTTP POST `/api/chat/stream`, including backend/jobs/handlers/brain_setup_resume.py:43-46 (the periodic `brain_setup_resume` job, no `origin`) | yes: the automatic job's prompt is recorded as the person's words | system (job) / caller |
| backend/core/session_router.py:5230 | `_run_conversation_impl` | `"person" if channel_context.get("is_owner") else "channel_peer"` | input origin of a channel message | channels/gateway.py (owner identity from the channel) | no | — |
| backend/scripts/cdf_rehearsal_replay.py:221 | replay | `origin="person"` | replays stored `role='user'` rows of a data.db copy (:210-212) as person inputs | offline maintenance script | yes (offline) | — |
| backend/skills/s_pollinate/scripts/work.py:1462, :1634 | version entries | hardcoded `"user"` | `versions[].by="user"` for an adopted or on-disk hand edit, read by core/pollinate_works.py:216 | agent-run skill script | yes (agent-run, inferred) | — |

### (a2) Readers that turn a missing or non-`host` actor into `person`

| path:line | what it does |
|---|---|
| backend/core/permission_manager.py:346 | `pop_decided_by` → `"person"` when nothing is recorded |
| backend/core/swarm_out.py:2108-2109 | wait summary `answered_by`: `"host"` only if the answer says so, else `"person"` |
| backend/core/swarm_out_settle.py:872 | `"stopped_by_person"` when the stop's `by` is `None` or `"person"` |
| backend/core/run_protocol/lifecycle.py:648 | `run["landed_by"] = "host" if auth.authorized_by == "host" else "person"` |
| backend/core/run_interventions.py:195 | `landed_by` missing → `"person"` |
| backend/core/hive_records.py:389, :393 | `answered_by` person/host only; `decided_by` → `"person"` unless `"host"` |
| backend/core/swarm_out_bridge.py:313, :363 | bridge answer `answered_by` missing → `"person"`; delivery `by` → `"person"` unless `"host"` |
| backend/core/swarm_out_decisions.py:288 | bridge decision `answered_by` missing → `"person"` |
| backend/database/sqlite.py:962 | stores `answered_by` only when it is `person` or `host` |
| backend/core/swarm_out_record.py:153 | `entry`: a `by` outside `agent`/`person`/`product` becomes `"agent"` (the one fail-to-agent reader) |

---

## (b) Identity fields in request bodies

"Trusted as identity?" means the field's value decides who the daemon thinks acted, or which session's authority applies, with no check on the caller.

| path:line | model / route | field | how it is used | trusted as identity? |
|---|---|---|---|---|
| backend/routers/swarm_out.py:71 | `ActorBody` (all run commands: verdict :429, manual-landed :453, landed-by-hand :473, rerun :501, stop :530, discard :541, settle-without-files :553, adopt :584, swarm-runs stop :749, return prepare/land :281/:319 via `ReturnBody` :206) | `by` | `swarm_out_actor.actor` (core/swarm_out_actor.py:113): `"person"` skips the agent checks (`_allowed` :233); sets the decision-record `by` (:325-329); `return_land` `allow_git_exec=not actor.agent` (:333) (person-only git paths); rerun origin (:514); swarm-run stop allowed only for person (:758); landed-by-hand refused for person (:482); `settle_without_files(by=actor.by)` (:578) | yes |
| backend/routers/swarm_out.py:72 | `ActorBody` | `session` | the agent's session: owner checks (`_allowed`), `adopt` to that session (:600), decision-record session | yes |
| backend/routers/swarm_out.py:33 | `DispatchBody` POST `/dispatch` (:128) | `origin` | label passed to `dispatch_spec` → dispatch log row `origin` (core/swarm_out.py:542) | no (label) |
| backend/routers/swarm_out.py:53 | `DispatchBody` | `session` | `dispatched_from` (:172): the run's owner session; decision record `agent` vs `person` (core/swarm_out.py:1476-1478) | yes |
| backend/routers/swarm_out.py:139 | `BatchBody` POST `/dispatch/batch` (:176) | `session` | copied into every item (:190) as above | yes |
| backend/routers/swarm_out.py:617-618 | `HandOverBody` POST `/sessions/hand-over` (:621) | `from_session`, `to_session` | moves the open runs and plans of `from_session` to `to_session` (core/swarm_out_actor.py:277-309), recorded as the person's `adopt` | yes |
| backend/routers/swarm_out.py:666 | `WatchBody` POST `/watch` (:670) | `session` | whose last-seen record is read (core/swarm_out_follow.py:265) | partly (state scope) |
| backend/routers/swarm_out.py:684 | `PlanBody` POST `/plans` (:693) | `session` | plan owner; the person is derived from it (`_person_of`, :704-705) | yes |
| backend/routers/swarm_out.py:795 | `AskPersonBody` POST `/runs/{id}/ask-person` (:823) | `session` | must equal the run owner (core/swarm_out_record.py:383) | yes |
| backend/routers/swarm_out.py:807 | `RevertedBody` POST `/runs/{id}/reverted` (:843) | `session` | must equal the run owner (core/swarm_out_record.py:450) | yes |
| backend/routers/swarm_out.py:896 | `HostAnswerBody` POST `/runs/{id}/waits/{rid}/answer-host` (:916) | `session` | must equal the run owner (core/swarm_out_wait_card.py:481); recorded as the host's answer | yes |
| backend/routers/swarm_out.py:912 | `EscalateBody` POST `/runs/{id}/waits/{rid}/escalate` (:948) | `session` | must equal the run owner (core/swarm_out_wait_card.py:581) | yes |
| backend/routers/swarm_out.py:101 | `AnswerBody` POST `/asks/{hive}/{session}/{request}/answer` (:962) | (no actor field) | `swarm_out.answer` defaults `answered_by="person"` (core/swarm_out.py:3378) | implicitly person |
| backend/schemas/message.py:176 | `ChatRequest` POST `/api/chat/stream` (routers/chat.py:389) | `origin` (`"host"` or `None`) | routers/chat.py:532: `None` → `input_origin="person"` | yes |
| backend/schemas/message.py:162 | `ChatRequest` | `session_id` | target session | no |
| backend/schemas/message.py:186 | `AnswerQuestionRequest` POST `/api/chat/answer-question` (routers/chat.py:659) | `session_id` | must own the prompt (routers/chat.py:715-716); the answer is recorded as the person's | partly (scope) |
| backend/schemas/permission.py:21 | `PermissionResponseRequest` POST `/api/chat/cmd-permission-continue` (routers/chat.py:1633) | `session_id` | must own the request (routers/chat.py:1715-1716); the decision is recorded as the person's | partly (scope) |
| backend/schemas/message.py:44 | `CanvasFileState` (in `ChatRequest` context, message.py:100) | `opened_by` (default `"user"`) | prompt text "opened by the user" / "by Canvas" (core/prompt_builder.py:391) | no (display) |
| backend/routers/escalations.py:41 | `ResolveRequest` POST `/api/escalations/{project}/{id}/resolve` | `resolved_by` (default `"user"`) | stored as `Escalation.resolved_by` (:105 → core/escalation.py:281) | yes |
| backend/routers/eval.py:113-114 | `CalibrationRequest` POST `/api/eval/calibration` (:168) | `session_id`, `human` | appended as the owner's judge label (core/eval_service.py:608-614) | yes (as the person's label) |
| backend/routers/bots.py:57 | `GoalIn` PUT goal (:337) | `session_id` | link stored with the goal | no |
| backend/routers/todos.py:312 | `DispatchTodoRequest` POST `/{todo_id}/dispatch` | `session_id` | `dispatched_session_id` link (:339) | no |
| backend/schemas/skill.py:75; backend/routers/skills.py:288 | `SkillGenerateWithAgentRequest` / `body.get("session_id")` | `session_id` | session to continue | no |
| backend/routers/pipelines.py:229 | `PipelineDecisionAnswer` | (no actor field) | `answer_from_dashboard` default `by="person"` | implicitly person |
| backend/routers/context_staging.py:86, :93 | POST adopt / discard | (no body actor) | `actor="person"` hardcoded (:52) | implicitly person |

Identity fields that arrive outside HTTP, through the Hive bridge files (S3) the Host writes:

| path:line | field | use |
|---|---|---|
| backend/core/swarm_out_bridge.py:313 | answer `answered_by` (person/host) | becomes `by` for delivery (:363) → `continue_with_answer` / `continue_with_cmd_permission` |
| backend/core/swarm_out_decisions.py:288 | decision answer `answered_by` | `_by[key]` → `answer_from_dashboard(by=...)` / card answer |

Frontend senders of these fields, for reference:

| path:line | sends |
|---|---|
| desktop/src/services/swarmOut.ts:639 | `const PERSON = 'person'` |
| desktop/src/services/swarmOut.ts:645, :656, :661, :665, :669, :678, :689, :720 | `by: PERSON` on return/prepare, return/land, verdict, manual-landed, rerun, stop, discard, swarm-runs stop |
| desktop/src/services/swarmOut.ts:684 | `from_session`, `to_session` (hand-over) |
| desktop/src/pages/eval/api.ts:360 | `session_id`, `human` (calibration) |

---

## (c) Calls to the daemon from skills, docs, scripts and backend code, and every use of `X-Swarm-User-Action`

### (c1) HTTP calls to the daemon (curl / wget / PowerShell / urllib / httpx / reqwest)

| path:line | who runs it | tool | method | endpoint |
|---|---|---|---|---|
| backend/skills/s_project-manager/SKILL.md:307 | agent (skill) | curl | POST | `http://127.0.0.1:${SWARM_BACKEND_PORT:-18321}/api/projects` |
| backend/skills/s_project-manager/SKILL.md:764-765 | agent (skill) | curl | DELETE | `/api/projects/$ID` |
| backend/skills/s_job-manager/INSTRUCTIONS.md:12 | agent (skill) | curl | GET | `http://localhost:PORT/api/jobs/` |
| backend/skills/s_job-manager/INSTRUCTIONS.md:15 | agent (skill) | curl | POST | `/api/jobs/run` |
| backend/skills/s_job-manager/INSTRUCTIONS.md:19 | agent (skill) | curl | GET | `/api/jobs/status` |
| backend/skills/s_system-health/INSTRUCTIONS.md:184-185 | agent (skill snippet) | urllib | GET | `/health` |
| backend/skills/s_system-health/INSTRUCTIONS.md:189-190 | agent (skill snippet) | urllib | GET | `/api/system/resources` |
| backend/skills/s_feature-map/INSTRUCTIONS.md:42 | replay sandbox (`{port.api}`) | curl | GET | `/health` |
| backend/skills/s_feature-map/INSTRUCTIONS.md:59 | replay sandbox | curl | PUT | `/api/system/onboarding-complete` |
| backend/skills/s_pollinate/scripts/recommend_systems.py:24-25, :185 | agent (skill script) | URL text only (not fetched) | GET (by the renderer) | `http://localhost:{SWARMAI_PORT}/api/workspace/file/raw?path=` |
| backend/context/AGENT.md:553 | agent instruction | (prose) | GET | `/health` on 18321 |
| AGENTS.md:363 | doc (developer) | curl | GET | `http://127.0.0.1:18321/health` |
| docs/design/2026-11-18-feature-map.md:120 | doc | curl | GET | `/health` (sandbox) |
| docs/design/2026-11-18-feature-map.md:201 | doc | curl | PUT | `/api/system/onboarding-complete` (sandbox) |
| docs/design/2026-10-27-new-brain-initial-ddd.md:41 | doc (flow) | curl | POST | `/api/projects` |
| backend/scripts/canary_check.py:3 | doc string | curl | POST | `http://127.0.0.1:<port>/api/eval/canary` |
| scripts/daemon-lib.sh:49 | operator script | curl | GET | `/health` |
| scripts/daemon-lib.sh:322 | operator script | curl | GET | `/api/chat/sessions/streaming-state` |
| scripts/daemon-lib.sh:383, :738 | operator script | curl | GET | `/health` |
| scripts/verify_installer.sh:190 | installer check | curl | GET | `/` |
| scripts/verify_installer.sh:492 | installer check | curl | GET | `/health` |
| scripts/smoke_e2e.py:119, :246, :254, :298, :332, :350, :360, :369, :388, :394, :415, :430, :446, :578 | dev smoke | httpx | GET | admission-state, streaming-state, messages, sessions, `/health`, workspace/tree, eval/health, agents/default |
| scripts/smoke_e2e.py:164, :490 | dev smoke | httpx stream | POST | `/api/chat/stream` |
| scripts/smoke_e2e.py:281, :306, :611 | dev smoke | httpx | DELETE | `/api/chat/sessions/{id}` |
| backend/scripts/newuser_smoke_e2e.sh:110, :161 | smoke | curl | GET | `/health` |
| backend/scripts/newuser_smoke_e2e.sh:184, :199 | smoke | curl | GET | `/api/system/status` |
| backend/scripts/newuser_smoke_e2e.sh:196 | smoke | curl | PUT | `/api/system/onboarding-complete` |
| backend/scripts/newuser_smoke_e2e.sh:215-217 | smoke | curl | POST | `/api/chat/stream` |
| backend/scripts/verify_build.py:316 | build probe | urllib | GET | `/health` |
| backend/scripts/verify_build.py:364, :383, :409 | build probe | urllib | GET | `/api/system/verify-import`, `verify-data`, `verify-native` |
| backend/scripts/migrate_followups_to_todos.py:344 | maintenance | urllib | GET | `/api/todos?status=...` |
| backend/scripts/migrate_followups_to_todos.py:358 | maintenance | urllib | POST | `/api/todos/{id}/suggest-done` |
| backend/scripts/migrate_followups_to_todos.py:361 | maintenance | urllib | POST | `/api/todos` |
| backend/scripts/swarm_out.py (see d) | agent CLI | urllib | GET/POST/PUT | `/api/swarm-out/*`, `/api/hive/*`, `/health` |
| backend/core/run_protocol/child_cli.py:67 (see d) | agent CLI | urllib | GET/POST | `/api/swarm-out/*` |
| backend/desktop_main.py:174-179 | `aws-credentials` (credential_process) | urllib | GET | `/api/aws-account/credentials` (+ `X-Swarm-Credentials-Token`) |
| backend/core/ingestion/wake.py:91-97 | `ingest wake` CLI and other processes | urllib | POST | `/api/ingestion/wake` (+ `X-Swarm-Wake`) |
| backend/jobs/handlers/brain_setup_resume.py:46 | periodic job (automatic) | httpx stream | POST | `/api/chat/stream` (body :43 `agent_id`, `message`; no `origin`) |
| backend/jobs/handlers/session_health_probe.py:49 | periodic job | urllib | GET | `/health` |
| backend/jobs/handlers/session_health_probe.py:65 | periodic job | urllib | GET | `/api/chat/sessions/streaming-state` |
| backend/jobs/handlers/eval_scheduled.py:141 | periodic job | urllib | POST | `/api/eval/reload` |
| backend/hive/user_data.py:240 | Hive boot script | curl | GET | `http://127.0.0.1:18321/health` |
| backend/hive/user_data.py:536, :538, :747, :1075 | Hive boot checks | curl | GET | `http://127.0.0.1$1` (Hive front door paths) |
| backend/hive/provisioner.py:427, :442 | Hive boot | curl | GET | `http://127.0.0.1/` |
| backend/hive/provisioner.py:1447 | Host via SSM | curl | GET | `http://127.0.0.1:18321/health` |
| backend/hive/provisioner.py:2253 | Hive update | curl | GET | `http://127.0.0.1:18321/health` |
| desktop/src-tauri/src/lib.rs:395 | desktop shell (every platform; was curl / PowerShell before step 1) | reqwest, natively | POST | `/shutdown` (+ `X-Swarm-User-Action: shutdown` :406, + `X-Swarm-Caller-Key` when the shell holds the person key) |
| desktop/src-tauri/src/lib.rs (`claim_person_key`) | desktop shell | reqwest | POST | `/api/caller/claim` (step 1) |
| desktop/src-tauri/src/lib.rs:1372, :1439, :1482, :2351 | desktop shell | reqwest | GET | `/health` |

The daemon port is handed to child processes by backend/main.py:1053 (`SWARM_BACKEND_PORT`), backend/core/service_manager.py:257-259 (`SWARM_BACKEND_PORT`, `SWARM_BACKEND_URL` for managed services), desktop/src-tauri/src/lib.rs:2231 and desktop/resources/daemon/swarmai_backend.sh:133 (`SWARMAI_PORT`).

### (c2) Backend checks of `X-Swarm-User-Action`

| path:line | route(s) | check |
|---|---|---|
| backend/main.py:2015 | all (CORS) | listed in `allow_headers` |
| backend/main.py:2503, :2524-2529 | POST `/shutdown` | header present (any value) |
| backend/routers/aws_account.py:29, :62-67, :72-74 | every POST of `/api/aws-account/*` (:87, :126, :133, :152, :166, :181, :200, :220, :305, :332, ...) | `_require_app`: header present |
| backend/routers/inbox.py:86, :93-96, :438-441 | inbox writes (:101, :192, :246, :337, :446, :469, :525, ...) | `_require_app` / `_require_app_source`: present; send routes also `caller.check_caller` (:105, :450) |
| backend/routers/bots.py:48, :109-121 | every Bot change (:287, :318, :332, :345, :358, :384, :399, :412, ...) | present + `caller.check_caller` (process tree) |
| backend/routers/ingestion_redact.py:39, :47 | POST `/api/ingestion/redact` | loopback + value `== "redact"` |
| backend/routers/context_staging.py:79-81, :86-87, :93-94 | POST adopt / discard | present |
| backend/routers/cognition_health.py:254-262, :276-278, :289-291 | POST recheck, PUT verdicts | loopback + value `recheck` / `verdict` |
| backend/routers/ddd_brain.py:1346-1350 | POST `/brains/{name}/local-roots/remove` (:1342) | JSON content type + header present |
| backend/routers/swarm_out_remote.py:49 | remote proxy writes | JSON content type + header present |

### (c3) Senders of `X-Swarm-User-Action`

| path:line | method | route | value |
|---|---|---|---|
| desktop/src/services/remoteSession.ts:53-55 | (constant) | `REMOTE_WRITE_HEADERS` | `'1'` |
| desktop/src/services/remoteSession.ts:94 | POST | remote relay | `'1'` |
| desktop/src/services/remoteSession.ts:103 | DELETE | remote relay | `'1'` |
| desktop/src/services/chat.ts:569 | POST (stream) | remote `/chat/*` | `'1'` |
| desktop/src/services/chat.ts:708 | DELETE | remote pending message | `'1'` |
| desktop/src/services/chat.ts:922, :935, :972, :983 | POST | remote stop, stop task, compact, refresh | `'1'` |
| desktop/src/services/ingestion.ts:296 | POST | `/ingestion/cognition-health/recheck` | `recheck` |
| desktop/src/services/ingestion.ts:302 | PUT | `/ingestion/cognition-health/verdicts/{id}` | `verdict` |
| desktop/src/services/ingestion.ts:307 | POST | `/ingestion/redact` | `redact` |
| desktop/src/services/inbox.ts:303-304 | (helper `ua`) | — | `inbox-<action>` |
| desktop/src/services/inbox.ts:386, :393, :398, :406, :410, :423, :426, :441, :452, :466, :469, :490, :500 | POST | inbox items/sends/sources/feeds | `inbox-*` |
| desktop/src/services/inbox.ts:446 | GET | `/inbox/sources/available` | `inbox-available` |
| desktop/src/services/inbox.ts:459 | PATCH | `/inbox/sources/{id}` | `inbox-update-source` |
| desktop/src/services/inbox.ts:493 | PUT | `/inbox/feeds/{id}` | `inbox-feeds` |
| desktop/src/services/inbox.ts:462, :496, :503 | DELETE | sources / feeds / feed members | `inbox-*` |
| desktop/src/services/ddd.ts:317 | POST | `/ddd/brains/{brain}/local-roots/remove` | `remove-local-root` |
| desktop/src/services/bots.ts:196 | (helper `ua`) | — | `bots-<action>` |
| desktop/src/services/bots.ts:207, :221, :226, :230, :234, :238, :242 | POST | pause/resume, accept, inputs, escalation close, loop close, approve class, demote class | `bots-*` |
| desktop/src/services/bots.ts:210, :213, :216, :250 | PUT | goal, policy, watch, brain-visibility | `bots-*` |
| desktop/src/services/awsAccount.ts:11 | (constant `USER_ACTION`) | — | `aws-account` |
| desktop/src/services/awsAccount.ts:187, :190, :197, :201, :205, :209, :212, :215, :222, :229, :247, :252, :259 | POST | `/aws-account/*`, `/hive/elastic*` | `aws-account` |
| desktop/src/services/awsAccount.ts:239 | PUT | `/aws-account/hive-fleet` | `aws-account` |
| desktop/src/services/awsAccount.ts:262 | DELETE | `/hive/elastic/{id}` | `aws-account` |
| desktop/src-tauri/src/lib.rs:406 | POST | `/shutdown` | `shutdown` (reqwest header, no command line) |

Nothing in backend, scripts or skills sends the header. No caller of `/api/context-staging` was found in `desktop/src`.

---

## (d) Agent-side CLIs and scripts: direct state writes vs HTTP

Entry points are in backend/desktop_main.py:562-571 (`_SUBCOMMANDS`, run as `"$SWARM_BACKEND_BIN" <cmd>`, dev shim backend/bin/python-backend).

| path:line | CLI / script | writes directly (files / sqlite / run.json) | calls the daemon over HTTP |
|---|---|---|---|
| backend/desktop_main.py:130 → backend/core/run_protocol/cli_main.py:104 → cli_commands.py:594 | `pipeline-v1` | yes. `RunEngine.create` (engine.py:465; dirs :514-535), `RunEngine.load` (cli_commands.py:111-112), `write_projection` → `run.json` (engine.py:1161, :1209-1210), `AuditStore.append_new` → `events.jsonl` (run_protocol/store.py:378, :67), knowledge file (cli_commands.py:299). Session from env `SWARM_APP_SESSION_ID` (cli_main.py:96) | only `child` subcommands, below |
| backend/core/run_protocol/child_cli.py:60-67 | `pipeline-v1 child ...` | the run's sent-packages file (child_cli.py:133-134) under the run oplock | `_http` → `http://127.0.0.1:$SWARMAI_PORT/api/swarm-out{path}`. GET `/runs` (:180); POST verdict (:352), rerun (:356), stop (:358), discard (:360), card (:366), answer-host (:376), escalate (:384), watch (:395); via `dispatch_plan.send_one` (core/dispatch_plan.py:521): POST `/spec` (:533), POST `/dispatch` (:539). Body actor `{"by": "agent", "session": ...}` (child_cli.py:348) |
| backend/desktop_main.py:141 → backend/core/knowledge_cli.py:406 | `knowledge` / `cognition` (map, find, get) | yes. `_record_use` (knowledge_cli.py:160-171) → core/ingestion/usage.py:41 `record_usage` → `connect_rw` (:56), `INSERT INTO unit_usage` (:60-61) in ingestion.db | no |
| backend/desktop_main.py:397-402 → core/ingestion/sources/s1_user.py:46 → core/ingestion/api_v2.py:188 → core/ingestion/provenance.py:486 | `ingest submit` | yes. `connect_rw` (provenance.py:517), `INSERT INTO ingestion_inbox` (:593). Session from env `SWARM_APP_SESSION_ID` (desktop_main.py:387); evidence `last-user` read (desktop_main.py:388-391) | wake only (next row) |
| backend/desktop_main.py:344-350 → core/ingestion/wake.py:81 | `ingest wake` (also after requeue, :312-314) | no | POST `/api/ingestion/wake` with `X-Swarm-Wake` (wake.py:91-97), when the local signal fails (:83-84) |
| backend/desktop_main.py:363-378 → core/ingestion/governed_edit.py:788 | `ingest sync-record` | yes. `apply_sync` journals and revises the baseline | no |
| backend/desktop_main.py:308-316 → core/ingestion/pipeline_v2.py:570 | `ingest requeue` | yes. `connect_rw` (pipeline_v2.py:576) | wake |
| backend/desktop_main.py:292-302, :321-342, :432-437 | `ingest status` / `eval-export` / submit `--wait` poll | read-only (`connect_ro`) | no |
| backend/desktop_main.py:146 → backend/core/inbox/submit.py:284 | `inbox submit [--sent]` | yes, data.db ("The CLI writes data.db directly", submit.py:17). `inbox_insert_items` (:170, :204), `inbox_insert_draft` (:177), `inbox_insert_send` (:216); `producer` is self-declared | no |
| backend/desktop_main.py:155 | `aws-credentials` | no | GET `/api/aws-account/credentials` (:174-179), token from `<data dir>/aws/daemon.json` (:166-168) |
| backend/desktop_main.py:205 → backend/core/host_hooks.py:57 | `hook pre-tool-use / subagent-stop --host claude` (run by the coding-agent host) | yes. `hook_bridge` loads the run (run_protocol/hook_bridge.py:91) and appends events with writer `hook` (:144, :168-169 `spawn`; `_write` :279 → :359) | no |
| backend/scripts/swarm_out.py:92-96, :134-139, :269-274, :623-625, :669-673 | `swarm_out` CLI (s_swarm-out) | none found | `_base` = `http://127.0.0.1:$SWARMAI_PORT/api/{swarm-out,hive}`. POST `/dispatch/batch` (:262), `/plans` (:338), run commands (:590-615), `/route` (:820), `/watch` (:835), card (:838), answer-host (:858), escalate (:860), ask-person (:863), landed-by-hand (:866), reverted (:869), `/spec` (:881), `/dispatch` (:893), hive instances (:707, :754, :791), `/elastic/standby` (:900); PUT idle-stop (:777); GET plans/result/diagnostics/waits/hives/runs (:344, :840-845, :898, :901), `/health` (:670-673). Actor body `{"by": "agent", "session": SWARM_APP_SESSION_ID, "why"}` (:113-115) |
| backend/scripts/artifact_cli.py | `artifact_cli` (s_project-manager, s_repo-to-ddd) | yes. Release-gate marker (:328-329); `bind` / `_bind_local` → `local_roots.declare(source="agent")` (:503), `local_binding.record` bindings.yaml (:525), `spawn_build` (:514), `sync_project` (:381, :531, :585), `refresh_draft` (:389, :535); `apply_entries` (:612); `write_entry_contract` (:637); `ddd_format.apply_project` (:656 → apply_user_edit actor `user`, ddd_format.py:418); `project_agent_draft.apply` (:696); `align_project` (:733 → apply_user_edit actor `user`, ddd_skeleton.py:145) | no |
| backend/skills/s_radar-todo/scripts/todo_db.py:42, :59 | radar-todo | yes, data.db directly (docstring :4). INSERT (:260), UPDATE (:381, :394), DELETE / soft delete (:408, :411) | no |
| backend/skills/s_library/scripts/library.py:62-63, :81, :83, :91 | library mount | yes, data.db via `core.library_mounts.LibraryMounts` (`INSERT INTO library_mounts`, core/library_mounts.py:458) and index writes | no |
| backend/jobs/job_manager.py:68-70 | job-manager (`py -m jobs.job_manager`) | yes, `user-jobs.yaml` (create :197, edit :244, resume :273, delete :296) | no (the skill's REST examples are in c1) |
| backend/skills/s_pollinate/scripts/work.py:160-168, :495-496 | pollinate `work.py` | yes. `work.json` (atomic write), registry `.pollinate/works.json`; version entries `by: "user"` (:1462, :1634) read by core/pollinate_works.py:216 | no |
| backend/skills/s_evaluate/SKILL.md:256-265, :277-293, :314-330 | s_evaluate (Python snippet) | yes. `core.escalation.save_escalation` (core/escalation.py:335) writes escalation files | no |
| backend/skills/s_project-manager/SKILL.md:109, :645 | s_project-manager (Python snippets) | yes. `migrate_project_to_six_section` (apply_user_edit actor `user`, swarm_workspace_manager.py:1652-1653); `core.ddd_bindings.sync_back` | also curl (c1) |
| backend/scripts/session_worktree.py:1-30 | `session_worktree` (native session worktree) | git worktrees under `<app data>/session-worktrees`; land record in git reflog | no |
| backend/scripts/eval_runner.py:176, :2264, :3278 | eval runner | eval gate inputs, run result JSON, HTML report | no |
| backend/scripts/meta_shape_migrate.py:198-203 | maintenance | `apply_user_edit(actor="agent:meta-shape-migration")`; plain `os.replace` for non-governed files | no |
| backend/scripts/brain_cleanup.py:113, :123 | maintenance | `withdraw`, `apply_user_edit(actor="cdf:cleanup")` | no |
| backend/scripts/cdf_unmark_inferred.py:118, :145 | maintenance | `connect_rw`, `apply_user_edit(actor="cdf-unmark-inferred")` | no |
| backend/scripts/cdf_backfill_user_words_timeline.py:254, :382, :426 | maintenance | `withdraw`, `apply_user_edit(actor="cdf-backfill")`, `connect_rw` | no |
| backend/scripts/cdf_rehearsal_replay.py:113, :174, :221 | maintenance (on a data-dir copy) | `connect_rw`; `record_user_input_parts(origin="person")` | no |
| backend/scripts/migrate_followups_to_todos.py:490-504, :553 | maintenance | `withdraw(actor="cdf:migration")`, todos JSON file | yes (c1: :344, :358, :361) |

Excluded as daemon-internal (they run inside the daemon process, not from an agent): backend/hooks/*.py (session lifecycle hooks loaded by core/session_hooks), the in-process PreToolUse gates (core/security_hooks.py, core/run_owner_gate.py, built by core/hook_builder.py).

---

## How this was gathered

The searches were run with `rg` on the repo at `1be2d0cec` (line numbers then carried over step 1's own edits). Every hit was then read in context with `sed -n` to confirm the function, its callers and the line numbers.

- Defaults: `'\w+\s*(:\s*[^=,()]+)?=\s*"person"'`, `'\w+\s*(:\s*[^=,()]+)?=\s*"(user|human|owner|you)"'` (excluding `==`, `role=`, `type=`); `'"person"'` counted per file, then read file by file.
- Call sites: `'record_card_answer|answer_from_dashboard|record_land_approval|approve_from_event'`, `'set_permission_decision|pop_decided_by'`, `'continue_with_answer\(|continue_with_cmd_permission\('`, `'set_answer\(|answered_by='`, `'\b(apply_user_edit|move_tree|apply_user_tree_move|redact|withdraw)\('`, `'close_loop|approve_class|demote_class'`, `'input_origin='`, `'changed_by'`, `'\.create_project\(|\.update_project\('`.
- Body fields: `'^\s+\w*(session|_by|origin|actor|human|owner|caller|dispatched|sender|author|who|opened)\w*\s*:\s'` over `backend/routers`, `backend/schemas`; `'(body|payload|data|raw)(\.get\(|\[)\s*"(by|session|session_id|origin|actor|...)"'`; `'Header\(|request\.headers\.get'`.
- Daemon calls: `'18321|SWARM_BACKEND_URL|SWARMAI_PORT|SWARM_BACKEND_PORT|backend\.json'`; `'\bcurl\b|\bwget\b|Invoke-WebRequest|Invoke-RestMethod|127\.0\.0\.1|localhost'` over backend/skills, backend/context, scripts, docs, AGENTS.md; `'urlopen|urllib\.request\.Request|httpx\.|requests\.'` over backend/scripts, backend/skills, backend/jobs, backend/core/run_protocol; `'reqwest|curl|Invoke-WebRequest'` in desktop/src-tauri/src.
- Header: `-i 'x-swarm-user-action|USER_ACTION_HEADER'` over backend, desktop, scripts, docs (tests excluded), plus `'\bua\(|USER_ACTION\b|REMOTE_WRITE|remoteWrite\('` in desktop/src.
- Agent CLIs: `_SUBCOMMANDS` in backend/desktop_main.py, then each module was traced for `sqlite3\.connect|connect_rw|db\.inbox_insert|INSERT|UPDATE|DELETE|write_text\(|os\.replace|append_new|write_projection`. Skill and context docs were searched for `scripts/[a-z_]+\.py`, `from core\.[a-z_.]+ import` and `save_escalation\(`.

## (e) What step 1 leaves as `none` on purpose

- Daemon-internal jobs that call the daemon over HTTP from inside its own process: `jobs/handlers/brain_setup_resume.py`, `jobs/handlers/session_health_probe.py`, `jobs/handlers/eval_scheduled.py`. `system` is a value passed in code, not an HTTP credential, so these show up as `none` in the counts until they call the code path directly.
- The skills' curl snippets in (c1) (`s_project-manager`, `s_job-manager`, `s_feature-map`): an agent following them sends no key. Putting the key on a curl command line would expose it in the process list, so they stay as they are for step 2 to replace with a CLI.
- Browser sub-resource loads and every webview GET: the key is sent on POST / PUT / PATCH / DELETE only (`desktop/src/services/callerKey.ts`), so a GET does not need a CORS preflight. Since then a few reads that answer only the person ask for the key (`callerKeyOnRead`), and a file read by its whole path always carries it (`isWholePathRead`): outside the home folder it opens for the person only. What the viewer loads by address still has no key; for such a file it has a ticket for that one file (`core/file_ticket.py`).
- `tauri dev` on macOS: the debug shell is not the installed app and the daemon runs under launchd, so the dev webview has no person key. A source run of the daemon (`backend/core/caller_claim.py` rule c) accepts the same checkout's debug shell; nothing switched by a setting or an environment variable does.
- Agent and job keys sit in their process's environment, which other processes of the same OS user can read (`/proc/<pid>/environ`): they tell agents and jobs from the person, not one agent from another (threat model tier 3).
- The Bedrock thinking gateway (`POST /bedrock-gw/model/{id}/...`, `backend/core/bedrock_thinking_gateway.py`): the Claude CLI itself calls it for every model request and cannot add `X-Swarm-Caller-Key`. It already authenticates each request by its SigV4 signature, so step 2 keeps it out of the "a write with no key is 401" rule and leaves that check in place (found in the live counts after step 1 landed: 8 such POSTs, all `none`).

## (f) What step 2 enforces

Step 2 turns the identification above into refusals. Each check sits in the function that makes the decision, or comes from a table that already existed; there is no per-route allowlist in the middleware.

- **A write needs a credential.** `middleware/caller_identity.refusal`: POST / PUT / PATCH / DELETE with caller `none` (no key, or a key this daemon did not issue) is answered 401 before routing. Two exemptions: `POST /api/caller/claim` (how the app gets its key) and `/bedrock-gw/...` (SigV4, checked by the gateway). A GET is still identified only.
- **A restricted agent stays off the owner's routes.** A non-owner channel session's key is issued `restricted` (`core/prompt_builder.with_caller_key`); the middleware answers 403 to it on `/api/swarm-out`, `/api/hive`, `/api/aws-account` and `/api/system/auth-method`, any method. A later spawn of the same session cannot lift the flag.
- **Person-only decisions accept only the person**, checked inside the deciding function with `caller_identity.require_person` (the person, or on a Hive the Host's login): question-card answers and action approvals (`SessionRouter.continue_with_answer` / `continue_with_cmd_permission`), pipeline decisions and confirm-landed, adopt / discard of a staged context change, knowledge withdrawal, governance decisions and judge labels, a task's question answer, settings / auth method / backup / agent definitions, Swarm Out hand-over and ask answers, the Hive and AWS account rows of `core/swarm_out_ops` (`core/caller_policy.ops_guard`). Paths that are not HTTP requests use separate entries that take an explicit decider (`answer_in_code`, `permission_in_code`, `pipeline_human.answer_from_host`, `context_staging._adopt` / `_discard`). Two decisions the person need not make themselves are kept: the classes in `approval_class.HOST_CLASSES` that the dispatching session answers on a Hive, and landing without tests, which the person or the dispatching session approves, never the run's own session (`land_skip_tests` left `AGENT_AUTHORIZED_ACTIONS`).
- **No default decides for the person.** Every `"person"` / `"user"` default in (a1) is gone; the decider is a required argument, and the stores that record one (`permission_manager`, `ask_question_manager`, `permission_prompt`, `question_prompt`, `security_hooks.record_land_approval`, `run_protocol.landing`) refuse a value other than `person` / `host` / `auto`. A missing record reads as "not the person". `tests/test_no_person_default.py` scans the source for any new default.
- **Identity fields come from the caller.** (b)'s `by`, `answered_by`, `resolved_by`, `origin`, `changed_by`, `dispatched_by` and session ids are taken from `request.state.caller`; a session id in a body is honoured only for the person (an agent naming another session gets 403). The journal records the person as `user`, everyone else by label (`caller_identity.journal_actor`).
- **A job cannot write through the daemon what its sandbox may not.** Workspace writes check `core/protected_paths.job_denied` for a job caller (`core/caller_policy.refuse_job_path`); the skill, MCP and plugin routers, the workspace skill / MCP settings and the Inbox feed routes (a feed is a job) refuse a job outright. Job definitions themselves live in `user-jobs.yaml`, which no caller may write through the workspace API and which the job deny list covers.
- **Hive credential split.** `middleware/hive_auth.login_caller_kind`: the Host's key is `hive`, a person's web login is `person`; a Host-only row of the ops table accepts only `hive`.
- **Webview CSP.** `desktop/src-tauri/tauri.conf.json` adds `script-src 'self'; object-src 'none'` and a `frame-src` for the local previews.
- **Removed, because the above replaces them:** `X-Swarm-User-Action` (senders and checks), the loopback checks and `_json_body`, the process-tree check outside the claim, `middleware/rate_limit.py`, the command-text person-only gates in `core/run_owner_gate.py` (the agent-limited redirect stays), `owner_command_denial`, `X-Swarm-Credentials-Token` and `X-Swarm-Wake`, and the JWT routes.
- **(e)'s keyless callers were migrated.** Skill curl snippets became `"$SWARM_BACKEND_BIN" api <METHOD> <path>` (`core/daemon_api.py`), which reads `SWARM_CALLER_KEY` from the environment; `brain_setup_resume` and `eval_scheduled` call the code path in process; the Feature Map replay backend is started with a person key of its own (`resource_monitor.replay_person_key`, honoured only in the replay backend).
- **The follow-ups of step 2.** A managed service (`Services/<name>/service.json`) gets a `job:service:<name>` key in its environment for each process `core/service_manager.py` starts, revoked when that process ends. `tauri dev` claims its key from the dev backend the debug webview talks to (`lib.rs person_key_port`, a compile-time choice), which hands it to the checkout's debug shell only in a source run (`caller_claim` rule c). The dev UI in a normal browser talks to its own vite origin, which proxies nothing, so it never writes to the daemon and holds no key. The smoke scripts send `SWARM_CALLER_KEY` from their environment or skip their writes (`scripts/smoke_e2e.py`), or start their own backend with its own key (`backend/scripts/newuser_smoke_e2e.sh`). The Feature Map sandbox no longer writes a `.curlrc`: only a curl line bound for the sandbox's own loopback ports gets the key, from a header file (`sandbox.curl_with_key`).
