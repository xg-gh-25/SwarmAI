---
title: desktop-frontend-cleanup-inventory
created: 2026-12-16
updated: 2026-12-16
project: SwarmAI
status: inventory (input to docs/design/2026-12-16-swarmai-cleanup-decisions.md)
---

# Desktop frontend (desktop/src) cleanup inventory: candidates for deletion

**Repository:** swarmai at `52940270fd09`, read-only checkout. **Area:** `desktop/src`, plus three neighbouring files in `desktop/` that only it uses. **Phase:** inventory only. Nothing in the repository was changed.

About **7,200 lines of frontend source** (6,500 of them in D1 and D2), **about 2,750 lines of tests** and **715 locale keys** (about 1,430 JSON lines across en and zh) can be deleted. The biggest single finding is not ordinary dead imports. It is **four pieces of UI that are still mounted but can never open**, because nothing ever sets the state that opens them (D2):

- the agent-edit modal,
- the Workspace Settings modal with its three tabs,
- the file-preview modal,
- the task-session URL path.

The import graph alone does not catch these. On top of that come:

- 9 files that nothing mounts,
- about 70 exports and 62 service methods with no live caller,
- 15 duplicate mechanisms,
- 13 caps or cuts no product rule asked for. Most of them break R23 ("no unit is ever cut").

The frontend-to-backend URL contract is clean. No frontend call targets a backend route that no longer exists. The reverse is not clean: **63 backend routes lose their last desktop caller** once these deletions land. They are listed at the end for the backend run.

## Summary

| Criterion | Candidates | Approx. lines removed | Biggest items |
|---|---|---|---|
| **D2 constant** (state or flag never changed, so a branch is dead) | 6 main + 7 small | **~3,000 source**, ~760 test | WorkspaceSettingsModal chain (~1,265), AgentFormModal chain (~970), FilePreviewModal chain (~470), task URL path + `services/tasks.ts` (~190) |
| **D1 dead** (no caller or reader outside its own tests) | 9 files, ~70 exports, 62 service methods, 532 locale keys, ~25 CSS rules/tokens, 3 config/asset files | **~3,500 source**, ~2,000 test, ~1,060 JSON | `pages/SkillsPage.tsx` (1,080), `ExplorerToolbar.tsx` (360), `AttachedFileChips.tsx` (273), ~490 lines of service methods |
| **D3 duplicate** (two mechanisms for one job) | 15 | **~600 net** | MessageStore's own dead persistence copy (~140), 12 byte formatters, 6 "x ago" helpers, 7 token formatters, `getMaxTabs` twice, `OPEN_FILE_EVENT` ×3 |
| **D4 self-made rule** (cap, cut, confirm or "needs you" that no product rule asked for) | 13 (+1 examined and kept) | **~120**, plus test updates | 600-char cut of sub-agent results, 12-deliverable cap, 10,000-row CSV cap, 120-char next-step cut, "over budget, needs you" card |
| **Locale keys read only by deleted files** | 183 keys | ~370 JSON | Go in the same change as the file that reads them |

The counts do not overlap. Each line is counted under the one criterion where it is listed.

## How the evidence was made

- **Code graph.** The `core.code_intel.impact … --project SwarmAI` tool was tried first and answered `SwarmAI: no code graph`: this workspace has no indexed graph for the project. I wrote a deterministic resolver instead (Appendix B).
  - It parses every `import` / `export … from` / dynamic `import()` / CSS `@import` / `new URL(…, import.meta.url)` in `desktop/src`.
  - It follows **barrel re-exports by name**, so a file is live only if a live file uses a symbol that resolves into it.
  - It walks from `main.tsx`, the only entry in `index.html`. The barrels in `components/common/index.ts`, `hooks/index.ts` and `components/workspace-explorer/index.ts` were hiding 7 of the 9 dead files.
- **Cascades.** A second pass treats the never-opened modals as cut and recomputes, which is how the D2 chains were found.
- **Service methods.** A third script lists every member of every `export const xService = {…}` object with no caller in a live file. It checks `xService.m`, objects passed around as values (`chat: chatService` → `turnControls`), and the lazy accessor pattern `(await bots()).m` in `overlayQueries.ts`.
- **URL contract.** A fourth script builds the backend route table from `backend/main.py` include prefixes plus each router's decorators (486 routes). It matches all 374 URL literals in `desktop/src` against it. 3 misses were false positives: a factory router in `apps.py`, a nested template in `bots.ts:510`, and a comment.
- **Locale keys.** Every leaf key in `en.json` was searched for as a quoted literal or a template family prefix in live code, and in the backend and `src-tauri` for keys sent over the wire. Only `ingestion.health` was found there, and it is kept.
- **Grep cross-checks.** Every candidate was cross-checked by grep across `desktop/`, `backend/` and `docs/` for dynamic use, string dispatch, `readFileSync` source-guard tests and the `uiCommands` event table. Custom window/document events were matched dispatcher-to-listener: no orphan events.
- **Background readers.** Two zero-stake background readers did D2/D3 and D4 independently. I re-verified their file:line claims by grep. Their findings agree with the graph where they overlap.
- **Not run.** `node_modules` is absent, so `tsc`, `vitest` and `vite build` were not run here. The deletion run must run them (see "Order and checks for the deletion run").

**Out of scope, not judged:** `InlinePermissionRequest.tsx` and the permission approval UI, and everything about `dangerous_command_gate`, `permission_manager`, `bot_change_gate`, bot policy, ladder and chat_change. `AgentFormModal`'s `permissionMode` field goes with the modal (D2-1). It is the agent settings form, not the permission card.

**Stored user data:** no candidate deletes stored data. Where a localStorage key stops being read (`lastWorkspaceScope`), the old value stays and nothing reads it. No cleanup is added.

---

## D2: constant values with dead branches (biggest first)

### D2-1. Workspace Settings modal can never open (`openModal` has no caller): ~1,265 lines
- **Where:** `contexts/LayoutContext.tsx:8` (`ModalType = 'file-editor' | 'workspace-settings'`), `:58-64` (interface), `:107-110` (state), `:132-138` (`openModal`/`closeModal`). It is mounted at `components/layout/ThreeColumnLayout.tsx:1007-1011` with `isOpen={activeModal === 'workspace-settings'}`.
- **Evidence:**
  - `grep -rn "openModal("` in non-test sources returns 0 hits. The only call is `components/layout/navOverlayContract.test.tsx:182`.
  - `setWorkspaceSettingsId` has 0 production callers. The only one is `contexts/LayoutContext.test.tsx:88`.
  - `activeModal` is therefore always `null`, and `ThreeColumnLayout.tsx:181` `if (activeModal) closeModal();` never runs.
  - The comment at `ThreeColumnLayout.tsx:1000-1005` says Skills/MCP moved to other surfaces. Skills and MCP are managed in `CapabilitiesOverlay.tsx` (it uses `skillsService`/`mcpConfigService`), so no capability is lost.
- **Dead with it (cascade, re-computed by the graph):**
  - `components/modals/WorkspaceSettingsModal.tsx` (65), `components/modals/PrivilegedCapabilityModal.tsx` (58)
  - `components/workspace-settings/MCPSettingsPanel.tsx` (412), `KnowledgebasesTab.tsx` (252), `SkillsTab.tsx` (191)
  - `services/workspaceConfig.ts` (212)
  - in `types/workspace-config.ts`, `WorkspaceSkillConfig`/`WorkspaceMcpConfig`/`WorkspaceKnowledgebaseConfig`/`AuditLogEntry`/`PolicyViolation` (~50 lines). **Keep `DEFAULT_WORKSPACE_ID` (:5)**: `VirtualizedTree.tsx:34` and `SectionedExplorer.tsx:23` import it.
  - `mcpConfigService.listCatalog/listDev/createDevEntry/deleteDevEntry` (`services/mcpConfig.ts:102-132`), whose only caller was MCPSettingsPanel.
  - in LayoutContext, `activeModal`, `openModal`, `closeModal`, `workspaceSettingsId`, `setWorkspaceSettingsId` and `ModalType` (~25 lines). Also the `closeModal`/`activeModal` uses at `ThreeColumnLayout.tsx:168,181,809,1007-1011` and its import at `:29`.
- **Also a D4:** `SkillsTab.tsx:58-74` asks for confirmation before enabling a built-in skill, which is a reversible act. AGENT.md "How to Act" says reversible → proceed. It goes with the file.
- **Action:** delete all of the above.
- **Must change with it:**
  - tests: `components/workspace-settings/__tests__/WorkspaceSettings.test.tsx` (422, delete), `services/__tests__/workspaceConfig.test.ts` (231, delete), `contexts/LayoutContext.test.tsx:67-92` (modal and id cases), `components/layout/navOverlayContract.test.tsx:181-187` (`modalFirst` step), and the `useLayout` mock in `components/layout/TopBarBottomBar.test.tsx:86-93`.
  - `i18n/__tests__/locale-keys.test.ts:79-87`: the enumerations `settings.tabs.*`, `settings.knowledgebases.types.*` and `settings.privileged.type.*` exist only for these files.
  - Locale keys: `settings.knowledgebases.*`, `settings.privileged.*`, `settings.skills.*`, `settings.tabs.*`, `mcp.form.*`, `mcp.catalog.*`, `ui.MCPSettingsPanel.*` (Appendix A2).
- **Backend handoff:** the `backend/routers/workspace_config.py` routes and `/api/mcp/catalog`, `/api/mcp/dev*` lose their last desktop caller (table at the end).
- **Risk:** low. The code is unreachable today.

### D2-2. Agent-edit modal can never open (`isEditAgentOpen` is only ever set to false): ~970 lines
- **Where:** `pages/ChatPage.tsx:265` `useState(false)`. The only other use is `:3282` `onClose={() => setIsEditAgentOpen(false)}`.
- **Evidence:**
  - A scripted scan of every `useState` found that every setter call passes the initial value.
  - `grep -rn "setIsEditAgentOpen"` finds only those two lines.
  - The D2/D3 reader found the last `setIsEditAgentOpen(true)` removed in commit `1ff3f7408`.
- **Dead with it:**
  - `components/common/AgentFormModal.tsx` (436), `MultiSelect.tsx` (259) and `ToolSelector.tsx` (271). Their only JSX caller or importer is AgentFormModal.
  - `handleSaveAgent` at `ChatPage.tsx:2913-2918` and `agentsService.update`, whose only caller is that handler.
  - the `AgentFormModal` import at `ChatPage.tsx:34`.
  - re-exports at `components/common/index.ts:6,13,15,17`.
  - `Spinner`'s `color` prop at `SkeletonLoader.tsx:206+` loses its only caller.
  - `SettingsConfig.useBedrock` at `services/settings.ts:47` has no reader once AgentFormModal goes. The backend always forces it true (`core/claude_environment.py:204`), and the backend key stays because it is in stored config.json.
- **Action:** delete.
- **Must change with it:** locale `agents.form.*`, `ui.MultiSelect.*`, `ui.ToolSelector.*` (A2). No test references these three components.
- **Risk:** low. An "edit agent" entry, if wanted again, is a new design.

### D2-3. File-preview modal can never open (`previewFile` is never set): ~470 lines
- **Where:** `pages/ChatPage.tsx:268` `useState<…|null>(null)`, used only at `:3281` (`onClose={() => setPreviewFile(null)}`).
- **Dead with it:**
  - `components/workspace/FilePreviewModal.tsx` (269) and `components/workspace/CodePreview.tsx` (199). CodePreview's only caller is FilePreviewModal, and its `getLanguageFromExtension` duplicates the live `FileEditorModal.detectLanguage`.
  - the import at `ChatPage.tsx:43`.
  - FilePreviewModal also holds one of the 12 byte formatters (D3-2) and a native `alert()`.
- **Must change with it:** delete `components/workspace/__tests__/FilePreviewModal.htmlpreview.test.tsx` (82). Locale `ui.FilePreviewModal.*` (A2).
- **Risk:** low.

### D2-4. The task-session URL path: `?taskId=` / `?agentId=` are never put in the URL: ~190 lines
- **Where:**
  - `pages/ChatPage.tsx:24` (`useSearchParams`), `:176`, `:302-307` (task query), `:2054-2058` (clears `agentId`) and `:2060-2070` ("Load task session")
  - `App.tsx:13` and `:320-330`: a `BrowserRouter` with one `<Route path="/">`.
- **Evidence:**
  - `grep -rnE "[?&](taskId|agentId)="` across `desktop/src`, `desktop/src-tauri/src` and `backend` returns nothing.
  - The only `Link` (`components/common/Breadcrumb.tsx:14`, to `/dashboard`) is itself dead (D1-1).
  - The Tauri webview loads `index.html` with no query, so `taskId` is always null.
- **Dead with it:**
  - `tasksService.get`, and then the whole `services/tasks.ts` (151). Its other methods have no callers either: `list`, `create`, `delete`, `cancel`, `sendMessage`, `getRunningCount` (only from the dead `useRunningTaskCount`) and `getStreamUrl`. `PolicyViolationError` there has 0 importers.
  - `react-router-dom` (App and ChatPage are its only users once Breadcrumb goes). Removing it is optional: the dependency in `package.json` and 8 tests that wrap renders in a router.
- **Action:** delete the task query and effects, the agentId clearing, and `services/tasks.ts`. Replace `BrowserRouter`/`Routes` with the element itself, or keep the router as the one remaining dependency, but say why.
- **Must change with it:** tests that mount with a router (8 files use `react-router`). The `tasks.*` locale keys are already unread (A1).
- **Risk:** low to medium. Confirm that no external launcher (a deep link or a notification click) opens `/?taskId=`. Nothing in the repo does.

### D2-5. Workspace scope is always `'all'`: ~45 lines (plus ExplorerToolbar, D1-2)
- **Where:** `contexts/LayoutContext.tsx:11` (`WorkspaceScope`), `:50-55` (interface), `:81-83` (`STORAGE_KEYS`, also exported at `:214`, where nothing reads it), `:101-104` (state seeded from localStorage `lastWorkspaceScope`), `:126-129` (`setSelectedWorkspaceScope`) and `:142-153` (`validateWorkspaceScope`).
- **Evidence:** a context-member scan found `setSelectedWorkspaceScope` and `validateWorkspaceScope` with 0 production readers. `selectedWorkspaceScope`'s only reader is `components/workspace-explorer/ExplorerToolbar.tsx:43,57,210`, which is never mounted.
- **Action:** delete the slice together with ExplorerToolbar.
- **Stored data:** `lastWorkspaceScope` stays in users' localStorage, unread. Add no cleanup.
- **Must change with it:** `contexts/LayoutContext.test.tsx:42-65`, and the mock fields in `TopBarBottomBar.test.tsx:86-93`.
- **Risk:** low.

### D2-6. Small constant props and fields (~50 lines total)
- **LibraryTree `showAllFiles`:** `components/layout/LibraryTree.tsx:219`. Neither production caller passes it (`LibraryOverlay.tsx:348`, `BrainHub.tsx:771`). So `dimmed` (:104, :107, :168) and `forceDim` in `components/workspace-explorer/TreeNodeRow.tsx:70,209,334` are always false. Must change: `LibraryTree.test.tsx:92-155` (the AC1 "infra dimmed" cases).
- **Dropdown `loading`/`error`:** `components/common/Dropdown.tsx:17-18,29-30,131-137`. None of the 8 production callers passes them.
- **CodeGraph `inline`/`onClose`:** `components/code-intel/CodeGraph.tsx:81,87,204,213,227-229`. The only caller (`BrainHub.tsx:812`) always passes `inline` and never `onClose`. Must change: `CodeGraph.test.tsx:43`.
- **eval `Spark` `big`:** `pages/eval/ui.tsx:205`, branches at `:212,:244,:246`. The only caller, `OverviewTab.tsx:334`, never passes it.
- **OverlayDrawer `stopPropagation`:** `components/layout/overlayShell.tsx:79,89,96`. None of the 5 callers passes it.
- **Unread typed settings fields:** `anthropicBaseUrl` and `awsCredentialsConfigured` (`services/settings.ts:62-63`) have 0 readers.
- **ShipChip `landed`:** `components/ship/ShipChip.tsx:23` and `shipState.ts:142`. Always true at both callers. Optional; `shipState.test.ts:127` pins the pure function.

---

## D1: dead code (no caller or reader outside its own tests)

### D1-1. Files nothing mounts or imports: 9 files, 2,103 lines
Each is reachable only through a barrel re-export that no live file uses by name.

| File | Lines | Only references | Delete with it |
|---|---|---|---|
| `pages/SkillsPage.tsx` | 1,080 | none (no route, no lazy import) | `__tests__/stopOnce.guard.test.ts` (25, reads this file's source), the entry at `__tests__/no-hardcoded-ui-text.test.ts:78`, locale `ui.SkillsPage.*` / `skills.create.*` / `skills.table.*` (A2), and the now-pointless `invalidateQueries(['apiConfig'])` in `components/settings/AIModelsTab.tsx:151,167` (the only reader of that query key was SkillsPage:338) |
| `components/workspace-explorer/ExplorerToolbar.tsx` | 360 | barrel `workspace-explorer/index.ts:2` | `ExplorerToolbar.property.test.tsx` (561), the path list at `__tests__/navVisualSystem.test.ts:84`, `ui.ExplorerToolbar.*` (21 keys), D2-5 |
| `components/chat/AttachedFileChips.tsx` | 273 | none | `components/chat/AttachedFileChips.test.tsx` (1,066), `ui.AttachedFileChips.*`, the stale comment at `FileTreeNode.tsx:8` |
| `components/common/TodoWriteWidget.tsx` | 142 | barrel `common/index.ts:12` | `ui.TodoWriteWidget.*`; its local `TodoItem` type duplicates `types/index.ts:346` |
| `components/common/ResizableTable.tsx` | 120 | barrel `:29`, only SkillsPage | — |
| `components/common/StatusBadge.tsx` | 56 | barrel `:2` | `ui.StatusBadge.*`. Note: the live `StatusBadge` is a different component in `components/overlay` |
| `components/common/SearchBar.tsx` | 30 | barrel `:1`, only SkillsPage | `FileEditorCore.tsx` has its own local `SearchBar` (live, different) |
| `components/common/Breadcrumb.tsx` | 24 | barrel `:14`, only SkillsPage | links to a `/dashboard` route that does not exist |
| `hooks/useRunningTaskCount.ts` | 18 | barrel `hooks/index.ts:1` | `tasksService.getRunningCount` (D2-4) |

**Risk:** low. **Must change:** the barrel lines named above.

### D1-2. Service methods with no live caller: 62 methods, ~490 lines
"Tests" means only tests call it. "Dead user" means its only caller is a file deleted above. `workspaceConfig.ts` and `tasks.ts` are counted under D2.

| file:line | method | lines | URL | only callers |
|---|---|---|---|---|
| `services/skills.ts:93` | `skillsService.streamGenerateWithAgent` | 84 | `/api/skills/generate-with-agent` | SkillsPage |
| `services/workspace.ts:421-471` | **whole `projectService`** (listProjects, createProject, getProject, updateProject, deleteProject, getProjectByName, getHistory) | 53 | `/api/projects*` | `services/__tests__/projects.test.ts` (230, delete) |
| `services/chat.ts:777` | `chatService.getSessionMessagesPaginated` (+ `_pageEtags` :815) | 34+ | variable | `chatReconcileTail.test.ts`, `remoteSession.test.ts` |
| `services/chat.ts:752` | `chatService.getSessionMessages` (+ `_messageEtags` :737) | 23+ | variable | `remoteSession.test.ts`, `useChatStreamingLifecycle.test.ts` |
| `services/workspace.ts:348` / `:283` / `:376` | `workspaceService.uploadFile` / `listFiles` / `writeFile` | 19 / 12 / 18 | `/api/workspace/{agent_id}/upload|list|write` | `writeFile`: `workspace.test.ts` |
| `services/workspace.ts:400-414` | **whole `workspaceConfigApiService`** (getConfig, updateConfig) | 17 | `/api/workspace` | `workspace.test.ts` |
| `services/search.ts:67` / `:84` | `searchService.search` / `searchThreads` | 15 / 8 | `/api/search`, `/api/search/threads` | `services/__tests__/search.test.ts` (130, whole file tests only these, delete) |
| `services/plugins.ts:82-162` | `getMarketplace`, `createMarketplace`, `syncMarketplace`, `deleteMarketplace`, `getPlugin`, `disablePlugin`, `enablePlugin` | 48 | `/api/plugins/*` | none. The live four (`listPlugins`, `listMarketplaces`, `installPlugin`, `uninstallPlugin`) serve ChatPage's `/plugin` command |
| `services/todos.ts:215` / `:198` / `:90` / `:113` | `historyStats` / `review` / `get` / `convertToTask` | 12 / 5 / 4 / 4 | `/api/todos/history/stats`, `…/review`, `/api/todos/{id}`, `…/convert-to-task` | `get`, `convertToTask`: `todos.test.ts` |
| `services/channels.ts:101-173` | `get`, `listTypes`, `getStatus`, `test`, `listSessions` | 31 | `/api/channels/*` | none |
| `services/radar.ts:62` | `radarService.fetchRecentArtifacts` | 10 | `/api/artifacts/recent` | `radar.test.ts` |
| `services/skills.ts:50,65,76,82,88` | `get`, `create`, `update`, `rescan`, `delete` | 24 | `/api/skills*` | SkillsPage (get, rescan, delete); none (create, update) |
| `services/pipelines.ts:355` / `:419` | `fetchAllPipelines` / `fetchRunDetail` | 7 / 8 | `/api/pipelines`, `/api/pipelines/{id}` | none |
| `services/agents.ts:63,69,81,92` | `get`, `create`, `delete`, `listModels` (+ `update` via D2-2) | 15 | `/api/agents*` | none |
| `services/tauri.ts:89,97,104,108,147` | `stopBackend`, `getBackendPortFromTauri`, `onBackendLog`, `onBackendError`, `onBackendMode` | 17 | Tauri commands/events | none. Check `src-tauri` for event emitters before deleting the listeners' Rust side (a separate decision) |
| `services/jobs.ts:127` | `jobsService.fetchJobs` | 5 | `/api/jobs/` | none (the module doc at :10 still names it) |
| `services/swarmOut.ts:777` | `swarmOutService.hives` | 4 | `/api/swarm-out/hives` | none |
| `services/awsAccount.ts:243,247,258` | `enableElastic`, `updateElastic`, `disableElastic` | 10 | `/api/hive/elastic*` | none (Elastic is managed elsewhere through `setElasticStandby`/`elasticStatus`) |
| `services/workspace.ts:519` | `folderService.deleteFolder` | 3 | `DELETE /api/workspace/folders` | none (`trashItem` is live) |
| `services/ingestion.ts:307,312` | `ingestionService.items`, `bootstrapProgress` | 4 | `/ingestion/items`, `/ingestion/bootstrap-progress` | none |
| `services/mcpConfig.ts:102-132` | 4 dev/catalog methods | 15 | `/api/mcp/catalog|dev` | MCPSettingsPanel (D2-1) |

**Action:** delete each method and the types only it uses. **Risk:** low. Each is a plain HTTP wrapper with no side effect at import.

### D1-3. Exports in live files with no live user and no use in their own file: ~70 symbols, ~800 lines
Line numbers are from the original source. "Tests" means the only importer is a test, and that test case goes too, or is re-pointed at the live function it wraps.

| file:line | symbol | ~lines | only importers | note |
|---|---|---|---|---|
| `components/common/SkeletonLoader.tsx:81,121,169,250,276` | `SkeletonTable`, `SkeletonCard`, `SkeletonList`, `LoadingOverlay`, `PageLoading` (+ `export default Skeleton` :285) | 128 | barrel `common/index.ts:20-27` only | `SkeletonTable` was used only by SkillsPage |
| `components/common/ErrorBoundary.tsx:190` | `ApiError` component (+ its props type) | 85 | barrel `:18` only | the **class** `ApiError` in `services/api.ts` is a different, live symbol |
| `components/common/FileEditorModal.tsx:181` (+ `FileEditorState` :51, `FileEditorModalProps` :23) | the `FileEditorModal` component | ~90 | none | **Keep** the live helpers `detectLanguage`, `isDirtyState`, `findAllMatches`, `SearchMatch` (imported by `FileEditorCore.tsx:38-39`); move them to `fileEditorUtils.ts` or leave them. `FileEditorModal.property.test.tsx` tests only the helpers, so it stays. Also `ModalType 'file-editor'` (D2-1) |
| `components/settings/hiveComponents.tsx:69` / `:125` | `HiveSection` / `resetLatestHiveVersion` | 50 / 2 | none | — |
| `components/swarm-out/LiveDispatches.tsx:151` | `RunCard` | 45 | `runResult.test.tsx` | `PipelineLine.tsx:164` has an unrelated local `RunCard` |
| `pages/chat/components/RightSidebar/types.ts:56` / `:91` | `AttentionItem` / `RunningPipeline` types | 34 / 7 | none | — |
| `hooks/useReferencedFiles.ts:106` / `:149` / `:197` | `FileChangedDetail` / `countOutputs` / `countStoredOutputs` | 29 / 4 / 4 | `countStoredOutputs`: `useCanvasHost.sendSnapshot.test.ts` | — |
| `hooks/useChatStreamingLifecycle.ts:237` / `:405` / `:421` | `blockKey` / `appendTextDelta` / `appendThinkingDelta` | 24 / 9 / 9 | `chat-experience-cleanup/{multi-turn-text-dedup,fix-checking-turn-text-once,preservation-cross-turn-text}.test.ts` | wrappers production never calls. Re-point those tests at the live `applyTextDelta` and then delete the wrappers |
| `utils/terminalAttachment.ts:116` | `mergeTerminalAttachments` | 16 | `terminalAttachment.test.ts` | — |
| `pages/chat/constants.ts:16-27,54,85` | `USER_MESSAGE_MAX_LINES`, 9 sidebar/radar width constants, `SLASH_COMMANDS`, `createWorkspaceChangeMessage` | ~30 | `constants.test.ts` (last two) | — |
| `types/chat-thread.ts:7,19` | `ChatThread`, `ChatMessage` (the whole file) | 21 | none | a different live `ChatMessage` exists in `types/index.ts:200` |
| `contexts/ExplorerContext.tsx:762` / `:773` | `useSearchSafe` / `useExplorerContext` | 4 / 12 | none | + `highlightedPaths` in `SelectionContextValue` (:164) has no consumer |
| `hooks/streaming-machine.ts:322` / `:333` | `isActivelyStreaming` / `isInputBlocked` | 10 / 10 | `streaming-machine.test.ts` | — |
| `hooks/railSsot.ts:69` / `:88` | `matchesPath` / `samePath` | 9 / 8 | `railSsot.test.ts` | — |
| `pages/chat/components/StageDocs.tsx:24` / `:15` | `readRunDoc` / `OPEN_FILE_EVENT` | 11 / 4 | none | see D3-6 |
| `pages/chat/components/TurnCards.tsx:96` | `middleEllipsis` | 11 | `AssistantMessageView.turnCards.test.tsx` | — |
| `services/voice.ts:54` | `getVoices` | 11 | none | — |
| `services/api.ts:219-233` | `ApiError.isNotFoundError/isRateLimitError/isServerError/isPolicyViolation` | 16 | none | the test's `isNotFoundError` is a different function, in `useChatStreamingLifecycle` |
| `stores/MessageStore.ts:155` / `:159` | getters `initialLoadComplete` / `streamingMessageId` | 8 | `MessageStore.test.ts` (first) | — |
| `services/ddd.ts:270` | `getBrains` | 5 | `NewBrainOverlay.interaction.test.tsx` | — |
| `stores/thinkingProgressStore.ts:35` | `clearThinking` | 5 | `StreamingBee.test.tsx` | — |
| `pages/eval/ui.tsx:164,168,186` / `pages/eval/derive.ts:88` | `LayerTag`, `StatusDot`, `day` / `ONLINE_BY_DIM` | 12 / 5 | `cases.test.tsx` | — |
| `services/hive.ts:31` | `countedHives` | 4 | `HiveBrains.test.tsx`, `AwsAccountTab.test.tsx`, `HiveAccess.test.tsx` | also a copy of a backend rule (`hive/accounts.py`), see D3-15 |
| `services/pty.ts:231`, `components/layout/navTable.ts:88`, `components/workspace-explorer/VirtualizedTree.tsx:59`, `pages/chat/components/ItemRows.tsx:55`, `pages/chat/components/TurnPhaseLine.tsx:25`, `pages/chat/turnView.ts:1270`, `hooks/useUnifiedTabState.ts:385`, `components/overlay/index.tsx:20-21`, `generated/appBindings.ts:14-15` | `getAllPids`, `navTint`, `SEMANTIC_ZONES`, `ItemSection`, `turnPhaseLabel`, `NoteUnit`, `SerializableTab`, `ROW_1`/`ROW_2`, `BuiltinAppSurface`/`BuiltinAppClient` | ~35 | none | `generated/appBindings.ts` is generated: fix the generator, not the file |
| `types/index.ts:464,467` | the `reasonCodes` field on landing outcomes | 2 | none | its locale family is in D1-5 |

**Kept (test seams for live code, not dead):** `_resetDispatchPoll` (`DispatchCard.tsx:61`), `forgetSettingsForTests` (`SwarmOutSettings.tsx:73`), `__brokerListenerCount` (`fileChangedBroker.ts:79`), `__resetOverlayDraftsForTest` (`useOverlayDraft.ts:32`), `_setCallerKeyForTest`/`_resetFetchForTest` (`callerKey.ts:201,206`), `resetCanvasSession` (`canvasSession.ts:327`), `resetZoneMemory` (`TurnZones.tsx:134`, used by `test-setup.ts`), `resetHiveBrainsAutoSync` (`HiveBrains.tsx:33`), `relayClientId` (`remoteSession.ts:67`), `isOverlayId`/`registeredOverlayIds` (`overlayIds.ts:63`, `overlayRegistry.tsx:124`: the registry-completeness contract test). They reset module state of live code between tests. Aliases kept only for tests are listed as D3-14.

**Not a candidate:** 681 more exports are used inside their own file but by no other file. Removing the `export` keyword deletes no code, so they are not listed.

### D1-4. Tests that test only dead code: whole files ~2,010 lines (D1) + ~735 (D2)
Whole files to delete:
- **D1:** `components/chat/AttachedFileChips.test.tsx` (1,066), `components/workspace-explorer/ExplorerToolbar.property.test.tsx` (561), `services/__tests__/projects.test.ts` (230), `services/__tests__/search.test.ts` (130), `__tests__/stopOnce.guard.test.ts` (25).
- **D2:** `components/workspace-settings/__tests__/WorkspaceSettings.test.tsx` (422), `services/__tests__/workspaceConfig.test.ts` (231), `components/workspace/__tests__/FilePreviewModal.htmlpreview.test.tsx` (82).

Cases inside live test files, to delete or re-point (each named in the tables above):
- `todos.test.ts` (`get`, `convertToTask`), `radar.test.ts` (`fetchRecentArtifacts`), `workspace.test.ts` (`workspaceConfigApiService`, `writeFile`), `remoteSession.test.ts` and `chatReconcileTail.test.ts` (`getSessionMessages*`)
- `streaming-machine.test.ts`, `railSsot.test.ts`, `terminalAttachment.test.ts`, `constants.test.ts`, `cases.test.tsx`, `runResult.test.tsx`, `StreamingBee.test.tsx`, `useCanvasHost.sendSnapshot.test.ts`, `AssistantMessageView.turnCards.test.tsx`, `NewBrainOverlay.interaction.test.tsx`, the three `chat-experience-cleanup` tests, and `MessageStore.test.ts` (`initialLoadComplete`)
- Context/layout mocks: `LayoutContext.test.tsx`, `TopBarBottomBar.test.tsx`, `navOverlayContract.test.tsx`, `navVisualSystem.test.ts:84`, `no-hardcoded-ui-text.test.ts:78`.
- **Test-enforced dead keys:** `i18n/__tests__/locale-keys.test.ts:96` exempts `chat.turn.subAgentStatus.*` and `chat.turn.attention.reasonCode.*` from the dead-key check, and `:104` *requires* `subAgentStatus.failed/stopped` to exist. Nothing reads either family (D1-5). Delete those lines with the keys.

### D1-5. Locale keys no live code reads: 532 keys (~1,064 JSON lines), plus 183 read only by deleted files
- **Evidence:** a full-key literal or template-family search over live (reachable, non-test) source, and over backend and Tauri sources for keys sent on the wire. The full list is in **Appendix A**. The largest groups:
  - `settings.apiConfig.*` (22), `agents.form.*` (21 more beyond A2), `channels.form.*` (20), `chat.*` top-level (25: the old agent picker and work-folder UI), `chat.turn.attention.reasonCode.*` (15), `chat.turn.subAgentStatus.*` (2)
  - `workspaces.form.*` (15), `mcp.catalog.*` (15), `mcp.form.*` (14), `dashboard.*` (~30), `chat.memory.*` (12), `startup.*` (16)
  - `nav.*` for pages that no longer exist (8), `tasks.*` (~25), `plugins.*` (~25), `hiveFleet.status.*` (9), `swarmOut.setup|local|ask|plan|…` (~50)
- **Why the existing guard missed them:**
  - `i18n/__tests__/ui-keys-used.test.ts` checks only the `ui.*` namespace, and it counts a key as read when **any** non-test file names it, including dead files such as SkillsPage.
  - `locale-keys.test.ts` checks only `chat.turn`/`chat.file`, with the two dead families exempted.
- **Action:** delete each listed key from both `en.json` and `zh.json` (the key-parity test requires both). Delete A2 keys in the same commit as their file.
- **Risk:** low. Re-run both locale tests after.

### D1-6. CSS nothing uses: ~110 lines
- `index.css:628-631` + `:1088` `.glass-effect` (and its light-theme override).
- `index.css:1276-1297` `@keyframes slide-in-left` / `slide-in-top` + `:1307-1314` `.animate-slide-in-left` / `.animate-slide-in-top`.
- `pages/chat/components/swarm-animations.css` (21 lines, `.swarm-icon-streaming` + `@keyframes swarm-pulse`) and its import at `pages/chat/components/AssistantHeader.tsx:20`: the class is no longer applied anywhere.
- `@theme` alias tokens with no generated utility in use and no `var()` reader: `--color-primary-light` (:278), the 15 `--color-theme-*` aliases (:281-295), `--color-dark-bg/-card/-hover` (:308-310).
  - `--color-dark-border` (:311) is read only by `scrollbar-thumb-dark-border` in `components/chat/FileAttachmentPreview.tsx:37`. That class and `scrollbar-thin` come from a Tailwind scrollbar plugin that is not installed, so they do nothing: delete them too.
- Color variables with no reader, each defined in both themes:
  - `--color-channel-slack/-mail/-github/-feed` (:33-36, :154-157)
  - `--color-chart-1`, `--color-chart-1-prev` (:38-39, :158-159)
  - `--color-explorer-system-badge`, `--color-explorer-focus-indicator` (:62-63, :179-180)
  - `--color-icon-json` (:89, :206), `--color-context-ring` (:104, :221)
- **Kept:** the `hljs-*` rules (highlight.js emits these classes at runtime), `file-badge-xs/md` and `streaming-bee--still/--flying` (built by template strings).

### D1-7. Config and assets in `desktop/` used only by the frontend
- **`desktop/tailwind.config.js` (37 lines) is not loaded.** The project is Tailwind v4 (`@import "tailwindcss"` at `index.css:1`, `@tailwindcss/postcss`). v4 reads a JS config only through an `@config` directive, and there is none. The theme lives in `index.css`'s `@theme`.
  - **Action:** delete the file.
  - **Verify first:** compare the built CSS before and after. It should be byte-identical.
  - **Side effect found:** its `darkMode: 'class'` never applied, so the `dark:` utilities in 5 files follow the OS colour scheme, not the app's theme toggle. That is a live bug. The fix is one `@custom-variant dark (&:where(.dark, .dark *));` line or removing those `dark:` classes, and it is not a deletion.
- **`desktop/public/vite.svg`, `desktop/public/tauri.svg`:** Vite/Tauri template leftovers. Neither `index.html` nor `src` references them; `index.html:5` uses `swarm-avatar.svg`. Delete.

---

## D3: duplicate mechanisms (name both, say which stays)

### D3-1. MessageStore's own sessionStorage persistence duplicates the live one: ~140 lines
- **Dead copy:** `stores/MessageStore.ts:1197-1335`: `persist()` :1213, `static restore()` :1239, `static removePersisted()` :1271, `static cleanup()` :1282, `_prepareForStorage()` :1312, prefix `swarm_store_`.
  - `grep -rnE "\.persist\(|MessageStore\.(restore|removePersisted|cleanup)\("` returns nothing, and no test references them.
- **Stays:** `hooks/useChatStreamingLifecycle.ts:587-741` (`swarm_chat_pending_`, `prepareMessagesForStorage` :630). `_prepareForStorage` is a line-for-line copy of it, including the 80-tool / 200-char cut (see D4-7).
- **Stored data:** `persist()` never ran, so no `swarm_store_*` keys exist.
- **Risk:** low.

### D3-2. Byte-size formatter written 12 times
- **The copies:**
  - `FileViewerStatusBar.tsx:35`, `UnsupportedRenderer.tsx:46`, `HtmlRenderer.tsx:61`
  - `AttachmentPreviewCard.tsx:16`, `FileAttachmentPreview.tsx:19`
  - `ToDoOverlay.tsx:939`, `LibraryOverlay.tsx:86` (SI 1000-based; the others are 1024), `PollinateWorkCard.tsx:43`
  - `NeedsYouFileDecisions.tsx:148` `sizeText`, `cdfText.ts:22` `bytes`, `services/updater.ts:103` `formatBytes`
  - `FilePreviewModal.tsx:37`, which goes with D2-3
- **Stays:** `sizeText`, the most complete; it has an exact-string test at `NeedsYouDecisions.test.tsx:426`. Move it to `utils/` and replace the other 10 live copies (~60 lines removed).
- **Must change:** the size-string tests. LibraryOverlay's text switches from SI to binary.
- **Risk:** low to medium (visible text).

### D3-3. "x ago" relative time written 6 times
- **The copies:** `needYouParts.tsx:98` `agoText` (7 callers, i18n `needYou.ago.*`), `swarm-out/runReview.ts:125` `ago` (9 callers, i18n `swarmOut.review.ago.*`), `ship/shipState.ts:157` `agoParts` (i18n `ship.ago*`), `workspace-explorer/workspaceParts.tsx:18` (**hardcoded English inside a translated sentence**: a real bug in zh), `ArtifactsOverlay.tsx:137` and `PollinateOverlay.tsx:64`.
- **Stays:** one helper, either `runReview.ago` or `agoText`, with one key family. Delete the two other key families from both locales. ArtifactsOverlay's compact "5m/3h then date" can stay as an option.
- **Risk:** medium (text and tests).

### D3-4. Token-count (K/M) formatter, about 7 copies
- **The copies:** `usage/format.ts:15`, `swarm-out/live.ts:285`, `swarm-out/CostSection.tsx:35`, `layout/ThreeColumnLayout.tsx:75`, `layout/CMBrainOverlay.tsx:120-122`, `pages/chat/compaction.ts:63`, `pages/chat/components/TSCCModules.tsx:80`.
- **Stays:** `live.ts tokenCount`. `ThreeColumnLayout.tsx:88 formatTokens` takes millions and is a different unit, so it stays separate.
- **Size:** ~25 lines.
- **Risk:** low to medium. The CompactNotice and TSCC tests assert exact strings.

### D3-5. `/system/max-tabs` mapping written twice
- **Dead:** `services/system.ts:146` (`MaxTabsInfo`) and `:220-233` `systemService.getMaxTabs()` (fallback 2, 0 callers).
- **Stays:** `hooks/useUnifiedTabState.ts:76` + `:588-610` `fetchMaxTabs` (fallback 3). The fallbacks have already drifted apart.
- **Size:** ~25 lines.

### D3-6. `OPEN_FILE_EVENT = 'swarm:open-file'` defined 3 times + 1 local copy + 31 bare literals
- **The copies:** `components/common/MarkdownRenderer.tsx:700` (7 importers), `components/layout/ArtifactsOverlay.tsx:36` (own use only), `pages/chat/components/StageDocs.tsx:15` (0 importers), and `pages/chat/components/ItemRows.tsx:30`.
- **Why the copies exist:** importing from MarkdownRenderer pulls in a heavy module.
- **Stays:** one constant in a leaf module (the existing `constants/explorerEvents.ts`).
- **Same pattern, smaller:** `FileViewer.tsx:702` dispatches the literal `'swarm:attach-file'` although `EXPLORER_ATTACH_FILE` exists, and `ThreeColumnLayout.tsx:229` dispatches the literal behind `BACK_TO_CHAT_EVENT`.

### D3-7. Three spinner components
- **Stays:** `SkeletonLoader.Spinner` (:206, 13 callers). Change its hardcoded `#2b6cee` to `var(--color-primary)`.
- **Delete:** `components/common/LoadingSpinner.tsx` (24 lines; only caller `Button.tsx:45`; barrel `:3`) and the local `Spinner` in `BackendStartupOverlay.tsx:84`.
- **Size:** ~30 lines.

### D3-8. Two file-type classifiers for preview routing
- **Dead:** `utils/fileUtils.ts:115-165` `classifyFileForPreview` + its own `IMAGE_EXTENSIONS`/`NON_TEXT_BINARY` (0 callers; `fileViewTypes.ts:4,85` says it was replaced).
- **Stays:** `components/file-viewer/utils/fileViewTypes.ts:87` `classifyFileForViewer`.
- **Size:** ~50 lines.

### D3-9. Duplicate wire types
- `TodoItem`: `TodoWriteWidget.tsx:6` vs `types/index.ts:346`. Goes with D1-1.
- `ChangedFile` (`services/canvasSession.ts:59`) vs `TurnChangeFile` (`types/index.ts:555`).
- `SessionLanding` (`canvasSession.ts:86`) vs `TurnLanding` (`types/index.ts:577`).
- **Stays:** the `types/index.ts` copies. Make `binary`/`diffable` optional there if the canvas endpoint can omit them.
- **Size:** ~35 lines.

### D3-10. Duplicated validation constants, one of which has already diverged
- `BOT_ID` in `components/common/botLink.ts:40` vs `components/common/BotDraftLink.tsx:20`. **The copy skips the `RESERVED` id check** (botLink :41, which mirrors backend `RESERVED_IDS`), so `#swarm-bot=templates` passes in BotDraftLink. **Stays:** one `isBotId()` exported from botLink.
- Also: `REGION_RE` (`HiveFleet.tsx:26` / `ConnectAccount.tsx:36`), `DEFAULT_TYPE = 'm7g.xlarge'` (`HiveFleet.tsx:27` / `SwarmOutSettings.tsx:61`), `EVERY_TURN` (`cdfText.ts:34` / `CdfUnitFeed.tsx:43`) and `STAGES` (`PollinateOverlay.tsx:168` / `services/pollinate.ts:199`). Keep one of each.

### D3-11. Native `confirm()`/`alert()` beside ConfirmDialog and toasts
- **Where:** `components/settings/hiveComponents.tsx:240,252,650` (`window.confirm`) and `components/common/MarkdownRenderer.tsx:469` (`alert`).
- **Stays:** `ConfirmDialog` / `addToast`. The destructive Hive actions keep a confirmation either way.
- **Risk:** medium-low. Check how native dialogs behave in the Tauri webview first.

### D3-12. Small duplicates
- **Duration format:** `formatDuration` in `file-viewer/renderers/AudioRenderer.tsx:25` and `VideoRenderer.tsx:25` is byte-identical. Keep one.
- **App-version lookup:** written twice, in `layout/BottomBar.tsx:40-52` and `settings/AboutTab.tsx:38-50`. Use one `useAppVersion()`.
- **Diagnostic flag:** `useChatStreamingLifecycle.ts:3264-3274` reads `localStorage 'swarm_diag_result'` on every `result` event. `utils/diagFlags.ts` exists for exactly this. Add it there, or delete the block if unused.

### D3-13. Barrels that hid dead code and have one or two importers
- `hooks/index.ts` (10 re-exports, 1 importer using 2 names: `ChatPage.tsx:46`)
- `components/workspace-explorer/index.ts` (1 importer)
- `pages/chat/components/index.ts` (1 importer), `components/chat/index.ts` (2 importers)
- **Action:** import directly and delete these four barrels. For `components/common/index.ts` (7 importers), keep it but drop the dead re-exports named in D1/D2.
- **Why:** the barrels are a second import path to the same modules, and they are how 7 of the 9 dead files stayed invisible.

### D3-14. Aliases kept only for tests
- `components/swarm-out/live.ts:24` `LIVE_POLL_MS = POLL_MS` (only tests import it; they can import `POLL_MS` from `runsPoll`).
- `hooks/useUnifiedTabState.ts:69` `MAX_OPEN_TABS = MAX_TABS_HARD_CEILING` (only tests).
- Delete the aliases and point the tests at the original names.

### D3-15. Frontend copies of backend-decided values
The values themselves are legitimate. Only the second copy goes.
- **Hive cap:** the user decided it in `backend/hive/accounts.py:51`. It is copied twice in the frontend: `components/awsAccount/HiveFleet.tsx:25` `MAX = 8` (used :185, :235, :254, :278) and `services/hive.ts:27` `MAX_HIVES` (used by `hiveComponents.tsx:23,78,90`), plus `countedHives` (`hive.ts:31`, D1-3). The backend already sends `max` (`backend/hive/fleet.py:167`; frontend type `services/awsAccount.ts:30`). **Stays:** the backend `max`, read from fleet status.
- **`MIN_SCORED = 10`:** `components/layout/CdfHealth.tsx:43` (:156, :242) duplicates `backend/core/ingestion/health.py:60`, whose `_rate` already returns `None` under 10. **Stays:** `rate != null`.
- **Evidence lines:** `NeedsYouDecisions.tsx:125` `.slice(0, 3)` re-cuts evidence the backend already cut to 3 (`core/attention_authority.py:720-721`). Delete the frontend slice. The backend cut is a D4/R23 question for the backend run.

---

## D4: self-made rules (cap, cut, confirm or "needs you" no product rule asked for)

The product rules cited:
- **AGENT.md R23:** "No unit is ever cut, on a read path or a write path … shown whole or named … a budget decides WHICH units, never how much of one".
- **R22:** "no injection budget … the agent consolidates the file by declaration".
- **R18:** "If the action cannot be made self-contained in one short line, omit it".
- **"How to Act":** reversible → proceed.
- **SOUL P6:** never cut working work to hit a number.
- **SOUL P10:** don't hand back a decision I could make.

**Each action below is a deletion.** None adds a replacement rule. Where deleting would leave a backend limit enforced, that is said.

| # | file:line | Rule it encodes | Contradicts | Action | Must change with it | Risk |
|---|---|---|---|---|---|---|
| D4-1 | `pages/chat/components/TurnZones.tsx:503`, `:603` | A sub-agent's result is cut at 600 chars **even in the expanded view**, with no way to see the rest | R23 | Delete the cut; the block is already `whitespace-pre-wrap` | — (no test pins 600) | low |
| D4-2 | `pages/chat/components/TurnCards.tsx:258`, `:281-282` | A turn's output card lists at most 12 files; the rest are only counted and cannot be opened. The backend already allows 200 (`core/session_router.py:57`) | R23 | Delete `MAX_SHOWN_DELIVERABLES` and list every file the block carries. Only the backend's own `omitted` count stays a count | `pages/chat/components/__tests__/AssistantMessageView.products.test.tsx:139-155`; the doc line in `docs/design/2026-10-28-swarm-out-run-results.md:51` | low |
| D4-3 | `components/file-viewer/renderers/CsvRenderer.tsx:27`, `:81-86`, `:119`, `:234` | A CSV is shown only to row 10,000 although the whole file is already parsed and the table is virtualized. **Sorting also sees only the first 10k rows**, which is wrong output | R23 | Delete the clamp, `isTruncated` and the "showing X of Y" label | `ui.CsvRenderer.showingRows`; the doc comment at :9 | low |
| D4-4 | `pages/chat/turnView.ts:1159`, `:1216` | A next-step chip over 120 chars is cut to 119+"…", and **the cut text is what a click sends** (`NextSteps.tsx:55`) | R18 (omit, not cut), R23 | Drop a line that is not short instead of cutting it (R18's own instruction) | `turnView.test.ts:382-387` | low |
| D4-5 | `components/layout/BotReviewTable.tsx:55`, `:254` | A ToDo made from a Bot review comment silently keeps 4,000 chars. The backend accepts 10,000 (`schemas/todo.py:82`), so the number is made up | R23 (write path) | Delete the slice | — | low |
| D4-6 | `components/layout/CMBrainOverlay.tsx:217-220`, `:417-431` | An "over the budget, needs you, consolidate them" card for the injected context files | R22, P10 | Delete the card and its "needs you" framing. Keep the measured size bar, worded as a size | `CMBrainOverlay.test.tsx:171,337`; `ui.CMBrainOverlay.overBudget*`/`ofBudget`/`budgetNotAvailable`. The backend `over_budget` flag (`core/context_brain.py:228-235`) then has no reader: handoff | low-med |
| D4-7 | `hooks/useChatStreamingLifecycle.ts:596-599`, `:630-655` | In a session with 80+ tool calls, restored pending state shows every tool result cut to 200 chars | R23 | Delete the cut and persist whole; on a quota error the existing catch already persists nothing. The dead MessageStore copy goes in D3-1 | `chat-experience-cleanup/persistence.property.test.ts` (truncation properties) | medium (replay the pending-question-across-remount case) |
| D4-8 | `utils/sentenceSplitter.ts:40`, `:210` | Voice mode never speaks a final reply under 10 chars ("Done.", "好的。") | R23 | Delete the minimum in `flushRemaining` (it exists only to avoid mid-stream fragments) | `__tests__/sentenceSplitter.test.ts:202-205` | low |
| D4-9 | `utils/sentenceSplitter.ts:43`, `:179-180`, `:212-213` | A sentence over 3,000 chars loses everything past 3,000. The 3,000 is Polly's real limit, and the backend also cuts (`core/voice_synthesize.py:53`, `:397`), so it is a duplicated cut (D3 too) | R23 | Split at the limit instead of `substring`. Then the backend cut at :397 has no input to cut: backend handoff | a new test for a 6,000-char sentence | low |
| D4-10 | `components/file-viewer/hooks/useFileViewerTabs.ts:21`, `:77-84` | At most 10 file tabs: the 11th silently closes the oldest, and if all 10 are dirty the open is refused with only a console warning | blocks without saying so (P7 scope) | Delete the cap; the tab bar scrolls | — | low |
| D4-11 | `types/index.ts:892` (`MAX_ATTACHMENTS = 10`), used at `hooks/useUnifiedAttachments.ts:190-192,323-325,412` | At most 10 attachments per message. The backend has no count limit (`schemas/message.py`) | self-made | Delete the count cap. Keep the per-type size limits that trace to the model API (image 20 MB, pdf 23 MB). Drop the size limits for `path_hint`-only types (audio/video), whose file stays local (`fileClassification.ts:212-217`) | `ui.useUnifiedAttachments.maxAttachments`; the comment at `types/index.ts:871-890`; attachment tests | medium (measure large inline sends first) |
| D4-12 | `pages/eval/CasesTab.tsx:424`, `:429`, `:431` | The eval drill-down hides steps after 12 ("… N more steps" does not expand) and cuts a failing step's error at 240 chars | R23 | Delete both slices | — | low |
| D4-13 | `utils/terminalAttachment.ts:27`, `:62-73` | Attached terminal output is cut to 16,000 chars. The backend enforces the same cut twice (`schemas/message.py:147`, `core/session_pending.py:206`), with an injection-budget reason R22 retired | R23, R22 | **Cannot be a frontend-only deletion:** the backend schema rejects longer input. Delete it together with the backend cut in the backend run | `terminalAttachment.test.ts` (asserts FE and BE agree) | medium (cross-module) |
| kept | `components/workspace-explorer/FileContextMenu.tsx:231-238` | Confirm before moving a file to the Trash | weak | **Keep.** The Trash is recoverable only where the OS has one | — | — |

**Examined and rejected as legitimate.** About 60 items, each with its reason:
- hang detection gated on liveness, transport-retry bounds
- confirms before irreversible or off-machine acts
- folds that have "show more", recency windows that name *which* units
- labels shortened with the full text in `title`
- performance bounds that fall back instead of cutting
- poll intervals, layout sizes
- `maxLength` inputs that mirror backend schemas
- settings the person controls, the user-decided Hive cap
- the startup-bundle allowlist (`desktop/scripts/startup-budget.mjs`, which the user asked for)

The user decisions in the policies are respected: a failing Bot is only *shown* as failing, never paused, by the frontend. `desktop/src` contains no MCP approval logic.

---

## Order and checks for the deletion run

**Order:**
1. **D2-1 … D2-5 together with D1-1** (pure unreachable UI, ~5,100 lines, plus their tests and A2 keys). After each removal, re-run Appendix B's `graph3.py` with the removed files as cuts, because each deletion can expose the next layer.
2. **D1-2, D1-3, D1-6, D1-7, D3-1, D3-5, D3-8, D3-13, D3-14** (zero callers, zero behaviour change).
3. **D1-5** (locale keys A1), as one commit per namespace.
4. **D4-1 … D4-12** (behaviour changes; each has its test named).
5. **D3-2 … D3-4, D3-6, D3-7, D3-9 … D3-12, D3-15** (merges that change visible text).

**Checks for every step:**
- **Build:** `npm run build` (`tsc -b && vite build`, which also runs the startup-budget check).
- **Tests:** the named test files, both locale tests (`i18n/__tests__/ui-keys-used.test.ts`, `i18n/__tests__/locale-keys.test.ts`), and `__tests__/no-hardcoded-ui-text.test.ts`.
- **Re-run Appendix B:** the dead-file and dead-method lists must shrink to empty for the deleted items.

**Found in passing (bugs, not deletions):**
- the `dark:` variants ignore the app theme (D1-7)
- `BotDraftLink` accepts reserved Bot ids (D3-10)
- `workspaceParts` shows English in zh (D3-3)
- CSV sorting covers only the first 10k rows (D4-3)

## Backend handoff: routes that lose their last desktop caller
Matched from the dead frontend call sites to `backend/routers/*` by the route table. The backend run must still check other consumers (skills, CLI, Hive, channels, tests) before deleting any.

| Router | Routes (method path, router:line) |
|---|---|
| `workspace_config.py` | GET/PUT `/api/workspaces/{id}/skills` (:82, :110); GET/PUT `…/mcps` (:147, :177); GET/POST `…/knowledgebases` (:243, :258); PUT/DELETE `…/knowledgebases/{kb_id}` (:303, :347); GET/PUT `…/context` (:379, :392); POST `…/context/compress` (:405) |
| `tasks.py` | POST `/api/tasks` (:64); GET `/api/tasks/running/count` (:48); DELETE `/api/tasks/{id}` (:140); POST `…/cancel` (:149); POST `…/message` (:158); GET `…/stream` (:174) |
| `projects.py` | GET/POST `/api/projects` (:99, :74); GET/PUT/DELETE `/api/projects/{id}` (:130, :150, :197); GET `…/history` (:217) |
| `plugins.py` | GET/DELETE `/api/plugins/marketplaces/{id}` (:39, :167); POST `/api/plugins/marketplaces` (:50); POST `…/sync` (:98); GET `/api/plugins/plugins/{id}` (:189); POST `…/disable` (:311); POST `…/enable` (:324) |
| `skills.py` | POST `/api/skills` (:194); POST `/api/skills/rescan` (:213); POST `/api/skills/generate-with-agent` (:276); PUT/DELETE `/api/skills/{folder_name}` (:402, :420) |
| `channels.py` | GET `/api/channels/types` (:91); GET `/api/channels/{id}` (:97); GET `…/status` (:381); POST `…/test` (:401); GET `…/sessions` (:452) |
| `agents.py` | POST `/api/agents` (:125); DELETE `/api/agents/{id}` (:278); GET `/api/agents/models` (:38) |
| `mcp.py` | GET `/api/mcp/catalog` (:127); GET/POST `/api/mcp/dev` (:136, :188); DELETE `/api/mcp/dev/{id}` (:259) |
| `todos.py` | GET `/api/todos/history/stats` (:122); GET `/api/todos/{id}` (:136); POST `…/convert-to-task` (:192); POST `…/review` (:266) |
| `workspace.py` / `workspace_api.py` | POST `/api/workspace/{agent_id}/list` (:274); POST `…/upload` (:530); PUT `…/write` (:643); PUT `/api/workspace` (api:224); DELETE `/api/workspace/folders` (api:2057) |
| `hive.py` | POST `/api/hive/elastic` (:1257); POST `…/{id}/update` (:1322); DELETE `…/{id}` (:1339) |
| others | GET `/api/search` (search:34); GET `/api/search/threads` (search:62); GET `/api/artifacts/recent` (artifacts:194); GET `/api/swarm-out/hives` (swarm_out:425) |

The backend flags that lose their only frontend reader are `over_budget` (D4-6) and the voice cut (D4-9).

---

## Appendix A: locale keys to delete (both `en.json` and `zh.json`)

**A1. Read by no live source file (532 keys, each present in en.json and zh.json).**

- `chat.*` (25): `attachFile`, `changeDirectory`, `chooseAgent`, `clearContext`, `clearWorkDir`, `createAgentFirst`, `editAgent`, `editAgentSettings`, `newChat`, `noAgent`, `noAgentsAvailable`, `placeholder`, `runAsTask`, `runAsTaskDescription`, `selectAgent`, `selectThisFolder`, `selectWorkFolder`, `selectedFolder`, `sending`, `streamingPlaceholder`, `taskCreateFailed`, `taskCreated`, `title`, `workingDirectory`, `workingIn`
- `settings.apiConfig.*` (22): `akSkCredentials`, `apiKey`, `apiKeyConfigured`, `apiKeyHelp`, `apiKeyPlaceholder`, `authMethod`, `awsAccessKeyId`, `awsBearerToken`, `awsBearerTokenHelp`, `awsRegion`, `awsSecretAccessKey`, `awsSessionToken`, `awsSessionTokenHelp`, `bearerToken`, `customBaseUrl`, `customBaseUrlHelp`, `customBaseUrlPlaceholder`, `saveConfig`, `selectRegion`, `title`, `useBedrock`, `useBedrockDesc`
- `agents.form.*` (21): `advancedOptions`, `basicInfo`, `enableBashTool`, `enableFileAccessControl`, `enableFileTools`, `enableSafetyChecks`, `enableToolLogging`, `enableWebTools`, `globalUserModeHelp`, `maxTurns`, `maxTurnsHelp`, `mcpSection`, `nameRequired`, `permissionMode`, `sandboxEnabled`, `sandboxEnabledDescription`, `securityOptions`, `selectMcps`, `selectModel`, `skillsSection`, `toolOptions`
- `channels.form.*` (20): `accessAllowlist`, `accessBlocklist`, `accessMode`, `accessOpen`, `agent`, `allowedSenders`, `allowedSendersHelp`, `allowedSendersPlaceholder`, `blockedSenders`, `blockedSendersHelp`, `blockedSendersPlaceholder`, `channelType`, `enableMcp`, `enableSkills`, `name`, `namePlaceholder`, `notInstalled`, `rateLimit`, `rateLimitHelp`, `selectAgent`
- `chat.turn.*` (17): `attention.reasonCode.continued_tests`, `attention.reasonCode.design_states`, `attention.reasonCode.finding_open`, `attention.reasonCode.gate_on_reason`, `attention.reasonCode.no_exit_contract`, `attention.reasonCode.no_smoke`, `attention.reasonCode.no_test_run`, `attention.reasonCode.no_test_selected`, `attention.reasonCode.not_reviewed`, `attention.reasonCode.records_incomplete`, `attention.reasonCode.repo_not_tested`, `attention.reasonCode.review_not_converged`, `attention.reasonCode.tests_failed`, `attention.reasonCode.tests_not_final`, `attention.reasonCode.tests_scope_partial`, `subAgentStatus.failed`, `subAgentStatus.stopped`
- `startup.*` (16): `agentInitFailed`, `agentNotReady`, `channelGatewayNotRunning`, `channelGatewayStarted`, `databaseError`, `databaseInitialized`, `initializationFailed`, `swarmAgentReady`, `swarmWorkspaceInitialized`, `swarmWorkspaceNotReady`, `swarmWorkspacePath`, `systemMcpServersBound`, `systemSkillsBound`, `waitingForAgent`, `waitingForWorkspace`, `workspaceInitFailed`
- `workspaces.*` (16): `cannotDeleteDefault`, `createWorkspace`, `default`, `deleteConfirm`, `deleteConfirmMessage`, `deleteConfirmTitle`, `deleteConfirmWarning`, `deleteError`, `deleteWorkspace`, `editWorkspace`, `loadError`, `noResults`, `noWorkspaces`, `searchPlaceholder`, `subtitle`, `title`
- `mcp.catalog.*` (15): `alreadyInstalled`, `back`, `configure`, `install`, `installFailed`, `installSuccess`, `installed`, `installing`, `optionalFields`, `presetNone`, `requiredFields`, `selectPreset`, `setupDocs`, `setupHint`, `subtitle`
- `workspaces.form.*` (15): `browse`, `context`, `contextPlaceholder`, `contextRequired`, `filePath`, `filePathPlaceholder`, `filePathReadOnly`, `filePathRequired`, `icon`, `iconHint`, `iconPlaceholder`, `name`, `namePlaceholder`, `nameRequired`, `nameTooLong`
- `channels.*` (14): `addChannel`, `createChannel`, `deleteChannel`, `editChannel`, `noChannels`, `restart`, `searchPlaceholder`, `start`, `stop`, `subtitle`, `testConfig`, `testFailed`, `testSuccess`, `title`
- `mcp.form.*` (14): `addEnvVar`, `argsPlaceholder`, `commandPlaceholder`, `descriptionPlaceholder`, `endpoint`, `endpointPlaceholder`, `env`, `envHelp`, `envKeyPlaceholder`, `envValuePlaceholder`, `namePlaceholder`, `sse`, `stdio`, `urlPlaceholder`
- `chat.memory.*` (12): `context`, `decisions_one`, `decisions_other`, `failed`, `lessons_one`, `lessons_other`, `nothingNew`, `queued`, `saved`, `separator`, `threads_one`, `threads_other`
- `dashboard.action.*` (12): `manageAgents`, `manageAgentsDesc`, `mcpServers`, `mcpServersDesc`, `plugins`, `pluginsDesc`, `startChat`, `startChatDesc`, `tasks`, `tasksDesc`, `viewSkills`, `viewSkillsDesc`
- `dashboard.stats.*` (12): `active`, `availableSkills`, `configured`, `installed`, `mcpServers`, `plugins`, `running`, `skillsBreakdown`, `systemCustom`, `tasks`, `totalAgents`, `totalTasks`
- `swarmOut.setup.*` (12): `account`, `accountId`, `canDo`, `capElastic`, `capHive`, `change`, `elasticOff`, `noHives`, `region`, `regionNote`, `rules`, `rulesLead`
- `hiveFleet.*` (11): `createMissing`, `lastOnlyReplace`, `later`, `monthly`, `movedToSwarmOut`, `noHiveYet`, `openSwarmOutSettings`, `over`, `section`, `short`, `summary`
- `agents.*` (10): `addAgent`, `allSkills`, `cannotDeleteDefault`, `deleteAgent`, `deleteConfirm`, `noAgents`, `searchPlaceholder`, `startChat`, `subtitle`, `title`
- `plugins.*` (10): `addMarketplace`, `confirmUninstallPlugins`, `noMarketplaces`, `noPlugins`, `searchPlaceholder`, `subtitle`, `syncAll`, `title`, `uninstallPlugin`, `uninstallPlugins`
- `plugins.install.*` (10): `branch`, `branchPlaceholder`, `gitUrl`, `gitUrlHelp`, `gitUrlPlaceholder`, `installButton`, `installFailed`, `installing`, `noPluginsFound`, `title`
- `skills.upload.*` (10): `dropzone`, `selectFile`, `skillName`, `skillNamePlaceholder`, `title`, `uploadProcess`, `uploadProcessDesc`, `uploading`, `zipFile`, `zipOnly`
- `hiveFleet.status.*` (9): `deleting`, `error`, `pending`, `provisioning`, `running`, `starting`, `stopped`, `stopping`, `updating`
- `skills.sync.*` (9): `added`, `allInSync`, `database`, `errors`, `fromPlugins`, `local`, `orphanedDesc`, `orphanedRecords`, `updated`
- `swarmOut.local.*` (9): `chatTab`, `notLanded`, `notLandedBare`, `open`, `state.failed`, `state.landed`, `state.needs`, `state.running`, `state.stopped`
- `common.status.*` (8): `active`, `configured`, `inactive`, `installed`, `running`, `saving`, `stopped`, `success`
- `nav.*` (8): `agents`, `chat`, `mcp`, `plugins`, `settings`, `skills`, `tasks`, `workspaces`
- `settings.backup.*` (8): `toast.disabled`, `toast.failed`, `toast.noChanges`, `toast.ok`, `toast.refused.destinationMismatch`, `toast.refused.fallback`, `toast.refused.noConfiguredDestination`, `toast.refused.noRemote`
- `common.label.*` (7): `custom`, `model`, `no`, `none`, `user`, `version`, `yes`
- `dashboard.*` (7): `createAgent`, `noAgents`, `overview`, `quickActions`, `recentAgents`, `subtitle`, `title`
- `plugins.marketplace.*` (7): `branch`, `branchPlaceholder`, `name`, `namePlaceholder`, `title`, `url`, `urlPlaceholder`
- `swarmOut.ask.*` (7): `answerFor`, `notDelivered`, `ownAnswer`, `refused`, `submit`, `waiting`, `yourAnswer`
- `swarmOut.plan.*` (7): `state.done`, `state.ready`, `state.sent`, `state.upstream_closed`, `state.waiting`, `upstreamClosed`, `waitsFor`
- `tasks.*` (7): `confirmCancel`, `confirmDelete`, `empty`, `newTask`, `search`, `subtitle`, `title`
- `tasks.columns.*` (7): `actions`, `agent`, `duration`, `model`, `name`, `started`, `status`
- `agents.table.*` (6): `actions`, `mcps`, `model`, `name`, `skills`, `status`
- `channels.table.*` (6): `accessMode`, `actions`, `agent`, `name`, `status`, `type`
- `common.button.*` (6): `download`, `install`, `search`, `send`, `stop`, `uninstall`
- `mcp.*` (6): `createMcp`, `deleteConfirm`, `deleteMcp`, `editMcp`, `searchPlaceholder`, `title`
- `settings.about.*` (6): `checkingUpdates`, `latestVersion`, `tryAgain`, `updateAvailable`, `updateFailed`, `updateReady`
- `swarmOut.detail.*` (6): `collapse`, `commitsOnly`, `fileHere`, `fileNotPlaced`, `filesWritten`, `lastReply`
- `common.message.*` (5): `confirmDelete`, `deleteFailed`, `deleteSuccess`, `loadFailed`, `noData`
- `plugins.table.*` (5): `actions`, `marketplace`, `name`, `status`, `version`
- `settings.claudeAgentSdk.*` (5): `bundled`, `description`, `status`, `title`, `version`
- `settings.systemDependencies.*` (5): `description`, `gitBash`, `nodejs`, `notFound`, `python`
- `tasks.filter.*` (5): `all`, `cancelled`, `completed`, `failed`, `running`
- `mcp.table.*` (4): `actions`, `name`, `status`, `type`
- `settings.awsAccount.*` (4): `state.account_mismatch`, `state.needs_login`, `state.unconnected`, `state.unverified`
- `settings.modelConfig.*` (4): `cannotDeleteDefault`, `cannotDeleteLast`, `defaultModelDesc`, `duplicateModel`
- `signals.convertToTask.*` (4): `convert`, `taskTitle`, `title`, `workspace`
- `skills.*` (4): `addSkill`, `refreshSkills`, `subtitle`, `uploadSkill`
- `swarmOut.groups.*` (4): `running`, `stopped`, `stoppedEmpty`, `unknown`
- `swarmOut.settings.*` (4): `addOne`, `elasticLead`, `residentLead`, `state`
- `swarmOut.stats.*` (4): `humanLocalTitle`, `notRecorded`, `rework`, `reworkTitle`
- `tasks.status.*` (4): `cancelled`, `completed`, `pending`, `running`
- `tasks.time.*` (4): `daysAgo`, `hoursAgo`, `justNow`, `minutesAgo`
- `workspaces.table.*` (4): `actions`, `context`, `filePath`, `name`
- `tasks.actions.*` (3): `cancel`, `delete`, `viewChat`
- `awsConnect.chat.*` (2): `bedrock_api_key.desc`, `bedrock_api_key.title`
- `chat.message.*` (2): `interrupted`, `saving`
- `common.copy.*` (2): `absolutePath`, `filePath`
- `ingestion.*` (2): `redact`, `redactReason`
- `plugins.tabs.*` (2): `available`, `installed`
- `settings.storage.*` (2): `logsDirectory`, `skillsDirectory`
- `skills.source.*` (2): `pluginManaged`, `system`
- `swarmOut.card.*` (2): `collapse`, `details`
- `swarmOut.review.*` (2): `openHive`, `tab.now`
- `swarmOut.ssh.*` (2): `lead`, `title`
- `swarmOut.waiting.*` (2): `settle`, `title`
- `tasks.error.*` (2): `cancelFailed`, `deleteFailed`
- `cdf.*` (1): `feedTitle`
- `chat.escalation.*` (1): `resolved`
- `chat.permission.*` (1): `flagged`
- `signals.error.*` (1): `convertFailed`
- `swarmOut.board.*` (1): `waiting`
- `swarmOut.wait.*` (1): `takenAt`

**A2. Read only by files this inventory deletes (183 keys).** They go in the same change as the file that reads them.

- `agents.form.*` (28): `allSkillsEnabled`, `allSkillsEnabledGlobal`, `allowAllSkills`, `allowAllSkillsDescription`, `allowAllSkillsRequiredDescription`, `description`, `descriptionPlaceholder`, `enableHumanApproval`, `enableHumanApprovalDescription`, `enabledMCPs`, `enabledPlugins`, `enabledSkills`, `globalUserMode`, `globalUserModeDescription`, `mcpServersOptional`, `model`, `modelPlaceholder`, `name`, `namePlaceholder`, `pluginsOptional`, `selectMCPServers`, `selectPlugins`, `selectSkills`, `skillsOptional`, `systemAgentNameReadonly`, `systemPrompt`, `systemPromptPlaceholder`, `thirdPartyModelsNote`
- `ui.ExplorerToolbar.*` (21): `createFileFailed`, `createFolderFailed`, `createNewFile`, `createNewFileTip`, `createNewFolder`, `createNewFolderTip`, `fileName`, `filePlaceholder`, `folderName`, `folderPlaceholder`, `nameEmpty`, `nameInvalid`, `nameReserved`, `newFile`, `newFolder`, `noTargetDir`, `selectSpecificWorkspace`, `selectUpload`, `selectWorkspace`, `unknownError`, `uploadFilesTip`
- `ui.ToolSelector.*` (19): `advancedCategoryDesc`, `bashCategoryDesc`, `bashToolDesc`, `builtInTools`, `editToolDesc`, `enterPlanModeToolDesc`, `fileCategoryDesc`, `globToolDesc`, `grepToolDesc`, `killShellToolDesc`, `readToolDesc`, `skillToolDesc`, `taskOutputToolDesc`, `taskToolDesc`, `todoWriteToolDesc`, `webCategoryDesc`, `webFetchToolDesc`, `webSearchToolDesc`, `writeToolDesc`
- `skills.create.*` (15): `creating`, `descriptionLabel`, `descriptionPlaceholder`, `howItWorks`, `howItWorksDesc`, `model`, `nameHelp`, `nameLabel`, `namePlaceholder`, `saveSkill`, `saving`, `selectModel`, `skillCreator`, `startCreating`, `title`
- `settings.knowledgebases.*` (13): `add`, `description`, `displayName`, `displayNamePlaceholder`, `empty`, `sourcePath`, `sourcePathPlaceholder`, `sourceType`, `types.context_file`, `types.indexed_document`, `types.local_file`, `types.url`, `types.vector_index`
- `ui.SkillsPage.*` (12): `agentWorking`, `creationComplete`, `featuredPipeline`, `featuredPollinate`, `finalizeFailed`, `generating`, `noSkillName`, `requestChanges`, `sendAMessage`, `sendMessage`, `signatureSkill`, `stopGeneration`
- `ui.FilePreviewModal.*` (9): `binaryContent`, `cannotLoad`, `loadFailed`, `loading`, `loadingFile`, `loadingPdf`, `reveal`, `revealUnavailable`, `title`
- `skills.*` (7): `createSkill`, `deleteConfirm`, `deleteSkill`, `noSkills`, `rescan`, `searchPlaceholder`, `title`
- `mcp.form.*` (6): `args`, `command`, `connectionType`, `description`, `name`, `url`
- `settings.privileged.*` (6): `confirm`, `explanation`, `title`, `type.mcp`, `type.skill`, `warning`
- `skills.table.*` (5): `actions`, `description`, `name`, `source`, `version`
- `ui.StatusBadge.*` (5): `active`, `error`, `inactive`, `offline`, `online`
- `ui.TodoWriteWidget.*` (5): `completedCount`, `hideRawJson`, `noTasks`, `toolCall`, `viewRawJson`
- `common.button.*` (4): `create`, `creating`, `saveChanges`, `upload`
- `settings.skills.*` (4): `description`, `disableWarning`, `empty`, `privileged`
- `ui.MultiSelect.*` (4): `clearAll`, `noItems`, `selectItems`, `selectedCount`
- `mcp.*` (3): `addMcp`, `noMcps`, `subtitle`
- `settings.tabs.*` (3): `knowledgebases`, `mcps`, `skills`
- `ui.AttachedFileChips.*` (3): `attachedFiles`, `remove`, `removeFromContext`
- `agents.*` (2): `createAgent`, `editAgent`
- `mcp.catalog.*` (2): `empty`, `title`
- `skills.source.*` (2): `plugin`, `user`
- `ui.MCPSettingsPanel.*` (2): `defaultValue`, `saveEnv`
- `common.message.*` (1): `cannotUndo`
- `mcp.dev.*` (1): `title`
- `nav.*` (1): `swarmcore`

## Appendix B: scripts that produced the lists (re-run them after each deletion)

Run from `desktop/` with `python3 -I <script> …`, keeping the scripts outside the repository. They read only; they write their JSON where told.

1. `graph3.py . out.json [cut files, relative to src/ …]`: symbol-level reachability from `src/main.tsx`, following barrel re-exports; files given as cuts are treated as deleted (that is how the D2 cascades were computed). Output: `dead_files`, `dead_exports` (with `local_refs` and test users).
2. `svc2.py . out.json-from-graph3`: members of `export const xService = {…}` with no caller in a live file (checks `svc.m`, objects passed as values, lazy `(await x()).m`). Writes `/tmp/fe_audit/svc2.json`.
3. `i18n.py . graph.json out.json [extra dead files, relative to desktop/ …]`: locale leaf keys no live file reads (`unread`) and keys only dead files read (`only_dead`).

<details><summary>graph3.py</summary>

```python
"""Symbol-level reachability for desktop/src, following barrel re-exports.
Usage: python graph2.py <desktop_dir> <out_json>"""
import json, os, re, sys
D = os.path.abspath(sys.argv[1]); SRC = os.path.join(D, 'src')
EXTS = ['.ts', '.tsx', '.js', '.jsx', '.mjs', '.d.ts']
CODE = ('.ts', '.tsx', '.js', '.jsx', '.mjs')
files = [os.path.join(r, f) for r, _, fs in os.walk(SRC) for f in fs]
def is_test(p):
    rp = os.path.relpath(p, SRC)
    return bool(re.search(r'\.(test|spec|pbt)\.|(^|/)__tests__/|(^|/)test-utils/|(^|/)__mocks__/|test-setup\.ts$|fixtures__?/', rp))
def resolve(frm, spec):
    spec = spec.split('?')[0]
    if not spec.startswith('.'): return None
    base = os.path.normpath(os.path.join(os.path.dirname(frm), spec))
    cands = [base] + [base + e for e in EXTS] + [os.path.join(base, 'index' + e) for e in EXTS]
    for c in cands:
        if os.path.isfile(c): return c
    return None
text = {p: open(p, encoding='utf-8', errors='replace').read() for p in files if p.endswith(CODE) or p.endswith('.css')}
def strip_comments(t):
    t = re.sub(r'/\*.*?\*/', lambda m: '\n' * m.group(0).count('\n'), t, flags=re.S)
    return re.sub(r'(?m)^\s*//.*$', '', t)
code = {p: strip_comments(t) for p, t in text.items()}
IMP = re.compile(r"""\b(import|export)\s+(type\s+)?([\w*{}\s,$]*?)\s*from\s+['"]([^'"]+)['"]""", re.S)
SIDE = re.compile(r"""\bimport\s+['"]([^'"]+)['"]|@import\s+(?:url\()?['"]([^'"]+)['"]|new URL\(\s*['"]([^'"]+)['"]\s*,\s*import\.meta\.url""")
DYN = re.compile(r"""\bimport\(\s*['"]([^'"]+)['"]\s*\)""")
def parse(p):
    """returns (named_imports[(tgt,name)], whole[tgt], reexports{name:(tgt,srcname)}, star_reexports[tgt])"""
    t = code[p]; named = []; whole = []; rex = {}; srex = []
    for m in IMP.finditer(t):
        tgt = resolve(p, m.group(4))
        if not tgt: continue
        kind, clause = m.group(1), m.group(3).strip()
        if kind == 'export':
            if clause.startswith('*'):
                if ' as ' in clause: rex[clause.split(' as ')[1].strip()] = (tgt, '*')
                else: srex.append(tgt)
                continue
            br = re.search(r'\{([^}]*)\}', clause)
            for part in (br.group(1).split(',') if br else []):
                part = part.strip().replace('type ', '')
                if not part: continue
                bits = re.split(r'\s+as\s+', part)
                rex[bits[-1].strip()] = (tgt, bits[0].strip())
            continue
        if '* as' in clause: whole.append(tgt)
        br = re.search(r'\{([^}]*)\}', clause)
        for part in (br.group(1).split(',') if br else []):
            part = part.strip().replace('type ', '')
            if part: named.append((tgt, re.split(r'\s+as\s+', part)[0].strip()))
        rest = re.sub(r'\{[^}]*\}', '', clause).replace(',', ' ').split()
        if rest and rest[0] != '*' and not rest[0] == 'as': named.append((tgt, 'default'))
    for m in SIDE.finditer(t):
        s = next(g for g in m.groups() if g); tgt = resolve(p, s)
        if tgt: whole.append(tgt)
    for m in DYN.finditer(t):
        tgt = resolve(p, m.group(1))
        if tgt: whole.append(tgt)
    for m in re.finditer(r"""vi\.mock\(\s*['"]([^'"]+)['"]""", t):
        pass
    return named, whole, rex, srex
P = {p: parse(p) for p in code}
def resolve_sym(f, n, depth=0):
    """follow barrels: return list of (file,name) that the symbol lands on"""
    if depth > 10 or f not in P: return [(f, n)]
    _, _, rex, srex = P[f]
    if n in rex:
        tgt, sn = rex[n]
        if sn == '*': return [(tgt, '*')]
        return [(f, n)] + resolve_sym(tgt, sn, depth + 1)
    if re.search(r'(?m)^export\s+(?:declare\s+)?(?:default\s+)?(?:async\s+)?(?:function\*?|const|let|var|class|interface|type|enum|abstract\s+class)\s+' + re.escape(n) + r'\b', code.get(f, '')) or n == 'default':
        return [(f, n)]
    out = [(f, n)]
    for s in srex: out += resolve_sym(s, n, depth + 1)
    return out
def compute(entries, include_tests):
    live = set(); used = {}; st = list(entries)
    while st:
        f = st.pop()
        if f in live: continue
        live.add(f)
        if f not in P: continue
        named, whole, rex, srex = P[f]
        for tgt in whole:
            used.setdefault(tgt, {}).setdefault('*', set()).add(f)
            if include_tests or not is_test(tgt): st.append(tgt)
            for s in P.get(tgt, ([], [], {}, []))[3]:
                used.setdefault(s, {}).setdefault('*', set()).add(f); st.append(s)
            for n, (t2, sn) in P.get(tgt, ([], [], {}, []))[2].items():
                for (ff, nn) in resolve_sym(t2, sn):
                    used.setdefault(ff, {}).setdefault(nn, set()).add(f); st.append(ff)
        for tgt, n in named:
            for (ff, nn) in resolve_sym(tgt, n):
                used.setdefault(ff, {}).setdefault(nn, set()).add(f)
                if nn == '*': used[ff].setdefault('*', set()).add(f)
                if include_tests or not is_test(ff): st.append(ff)
    return live, used
main = os.path.join(SRC, 'main.tsx')
CUT = {os.path.join(SRC, c) for c in sys.argv[3:]}
_orig_parse = dict(P)
for c in CUT: P[c] = ([], [], {}, [])
live, used = compute([main], False)
live -= CUT
tests = [p for p in code if is_test(p)]
live_t, used_t = compute(tests, True)
rel = lambda p: os.path.relpath(p, D)
EXPORT_DECL = re.compile(r'^export\s+(?:declare\s+)?(default\s+)?(?:async\s+)?(?:function\*?|const|let|var|class|interface|type|enum|abstract\s+class)\s+([A-Za-z_$][\w$]*)', re.M)
dead_files = []
for p in sorted(code):
    if p in live or is_test(p) or p.endswith('.d.ts'): continue
    dead_files.append({'file': rel(p), 'lines': text[p].count('\n') + 1,
                       'test_users': sorted(rel(x) for n, s in used_t.get(p, {}).items() for x in s)})
dead_exports = []
for p in sorted(live):
    if p not in code or is_test(p) or p == main: continue
    u = used.get(p, {})
    if '*' in u: continue
    t = code[p]
    for m in EXPORT_DECL.finditer(t):
        isdef, n = m.group(1), m.group(2)
        if n in u or (isdef and 'default' in u): continue
        # used if re-exported default alias
        refs = len(re.findall(r'(?<![\w$.])' + re.escape(n) + r'(?![\w$])', t))
        ln = t.count('\n', 0, m.start()) + 1
        tu = sorted({rel(x) for x in used_t.get(p, {}).get(n, set()) | used_t.get(p, {}).get('*', set())})
        dead_exports.append({'file': rel(p), 'line': ln, 'name': n, 'local_refs': refs, 'test_users': tu})
json.dump({'live': len(live), 'dead_files': dead_files, 'dead_exports': dead_exports}, open(sys.argv[2], 'w'), indent=1)
print('live', len(live), 'dead_files', len(dead_files), 'dead_exports', len(dead_exports), 'of which no local use', sum(1 for x in dead_exports if x['local_refs'] <= 1))
```

</details>

<details><summary>svc2.py</summary>

```python
"""Service-object methods with no caller in LIVE production files.
Usage: python svc2.py <desktop_dir> <graph_json>"""
import json, os, re, sys
D = os.path.abspath(sys.argv[1]); S = os.path.join(D, 'src')
g = json.load(open(sys.argv[2])); dead = {os.path.join(D, x['file']) for x in g['dead_files']}
def is_test(p): return bool(re.search(r'\.(test|spec|pbt)\.|__tests__|test-utils|__mocks__|test-setup|fixtures', p))
files = {}
for r, _, fs in os.walk(S):
    for f in fs:
        if f.endswith(('.ts', '.tsx')): files[os.path.join(r, f)] = open(os.path.join(r, f), encoding='utf-8').read()
live = {p: t for p, t in files.items() if not is_test(p) and p not in dead}
tests = {p: t for p, t in files.items() if is_test(p)}
def keys_of(t, start):
    i = t.index('{', start); depth = 0; j = i; keys = []
    while j < len(t):
        c = t[j]
        if c in '{([': depth += 1
        elif c in '})]':
            depth -= 1
            if depth == 0: break
        elif depth == 1 and c in ',{\n':
            m = re.match(r'[,{\n]\s*(?://[^\n]*\n\s*)*(?:async\s+)?([A-Za-z_$][\w$]*)\s*(\(|:|<)', t[j:j+300])
            if m and m.group(1) not in ('async', 'return', 'const', 'let', 'if', 'Promise'): keys.append((m.group(1), t.count('\n', 0, j + 1) + 1 + t[j+1:j+1+m.start(1)].count('\n')))
        j += 1
    return keys, t.count('\n', 0, j) + 1
out = []
for p, t in files.items():
    if '/services/' not in p or is_test(p): continue
    for m in re.finditer(r'^export const (\w+Service)\s*=\s*\{', t, re.M):
        svc = m.group(1); keys, endl = keys_of(t, m.start())
        holders = [q for q, tt in live.items() if q != p and re.search(r'\b' + svc + r'\b(?!\s*\??\.)', re.sub(r'import[^;]*?from[^;]*;', '', tt))]
        for k, ln in dict((k, l) for k, l in keys).items():
            dot = re.compile(r'\b' + svc + r'\s*\??\.\s*' + re.escape(k) + r'\b')
            users = [q for q, tt in live.items() if q != p and svc in tt and dot.search(tt)]
            if users: continue
            via_holder = [q for q in holders if re.search(r'\.\s*' + re.escape(k) + r'\b', live[q])]
            if via_holder: continue
            # lazy accessor (await x()).k
            lazy = [q for q, tt in live.items() if re.search(r'\)\)\s*\.\s*' + re.escape(k) + r'\s*\(', tt)]
            selfu = bool(re.search(r'(?:this|' + svc + r')\s*\.\s*' + re.escape(k) + r'\b', t))
            tu = sorted(os.path.relpath(q, S) for q, tt in tests.items() if dot.search(tt))
            du = sorted(os.path.relpath(q, S) for q in dead if q in files and dot.search(files[q]))
            out.append({'svc': svc, 'file': os.path.relpath(p, S), 'line': ln, 'method': k, 'self': selfu, 'tests': tu, 'dead_users': du, 'lazy_maybe': [os.path.relpath(q, S) for q in lazy][:3]})
for o in out: print(f"{o['file']}:{o['line']} {o['svc']}.{o['method']}{' [self]' if o['self'] else ''} tests={len(o['tests'])} dead_users={','.join(x.split('/')[-1] for x in o['dead_users'])} lazy?={o['lazy_maybe']}")
print(len(out))
json.dump(out, open('/tmp/fe_audit/svc2.json', 'w'), indent=1)
```

</details>

<details><summary>i18n.py</summary>

```python
"""Locale keys never read by live code. Usage: python i18n.py <desktop_dir> <graph2.json> <out_json>"""
import json, os, re, sys
D = os.path.abspath(sys.argv[1]); S = os.path.join(D, 'src')
g = json.load(open(sys.argv[2]))
dead_files = {os.path.join(D, x['file']) for x in g['dead_files']}
extra_dead = {os.path.join(D, f) for f in sys.argv[4:]}
dead_files |= extra_dead
def is_test(p): return bool(re.search(r'\.(test|spec|pbt)\.|__tests__|test-utils|__mocks__|test-setup|fixtures', p))
live, dead = [], []
for r, _, fs in os.walk(S):
    for f in fs:
        p = os.path.join(r, f)
        if not p.endswith(('.ts', '.tsx')) or is_test(p) or '/locales/' in p: continue
        (dead if p in dead_files else live).append(open(p, encoding='utf-8').read())
L = '\n'.join(live); X = '\n'.join(dead)
en = json.load(open(os.path.join(S, 'i18n/locales/en.json')))
def leaves(o, pre):
    for k, v in o.items():
        if isinstance(v, dict): yield from leaves(v, pre + k + '.')
        else: yield pre + k
keys = list(leaves(en, ''))
def fams(code):
    return set(m.group(1) for m in re.finditer(r'[`\'"]([A-Za-z][\w.]*[.\w])\$\{', code))
FL, FX = fams(L), fams(X)
def read_in(code, fam, key):
    base = re.sub(r'_(one|other|zero|two|few|many)$', '', key)
    for q in ("'", '"', '`'):
        if q + key + q in code or q + base + q in code: return True
    if any(key.startswith(f) for f in fam): return True
    return False
unread, only_dead = [], []
for k in keys:
    if read_in(L, FL, k): continue
    (only_dead if read_in(X, FX, k) else unread).append(k)
# group by top two segments
def grp(ks):
    out = {}
    for k in ks:
        parts = k.split('.'); gk = '.'.join(parts[:2]) if parts[0] != 'ui' else '.'.join(parts[:2])
        out.setdefault(gk, []).append(k)
    return dict(sorted(out.items(), key=lambda x: -len(x[1])))
json.dump({'n_keys': len(keys), 'unread': grp(unread), 'only_dead': grp(only_dead), 'families_live': sorted(FL)}, open(sys.argv[3], 'w'), indent=1, ensure_ascii=False)
print('keys', len(keys), 'unread', len(unread), 'only_dead', len(only_dead))
for gk, ks in list(grp(unread).items())[:80]: print('  U', len(ks), gk, ks[:3])
for gk, ks in grp(only_dead).items(): print('  DEADONLY', len(ks), gk)
```

</details>
