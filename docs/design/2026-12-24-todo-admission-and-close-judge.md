---
title: ToDo：准入、统一的关闭判断（close judge）和 AutoToDo Bot
created: 2026-12-24
updated: 2026-12-24
project: SwarmAI
status: 设计 r1，用户 2026-12-24 已定方向（§2 的 D1–D6），已实施（run_4befdf39）
follows: 2026-10-31-continue-lookback-todo.md（推翻其 r3「模型的判断永远不关闭人的工作」）· 2026-11-30-cdf-gaps-out-of-ddd.md（§2.1–2.2 的 todo 单元：Hive 不再直接写 ToDo）
---

# ToDo：准入、统一的关闭判断（close judge）和 AutoToDo Bot

## 1. 现在哪里不对（本机实测，2026-12-24）

- 共 413 条 ToDo，302 条（73%）由模型写入（`ai_detected`），其中 298 条没有优先级。模型写入的路径根本没有优先级字段：
  `contracts_v2.TodoUnit`（`backend/core/ingestion/contracts_v2.py` 的 `class TodoUnit`）、Bot 的 `_create_todo`
  （`backend/core/bots/executor.py`）都不传，`todo_db.py add` 默认 `none`。
- 已关闭的 253 条里，226 条（89%）是三次批量清理时一起关掉的。平时没有任何机制处理开着的 ToDo。
- 最近两周最大的来源是 Hive run 留下的事：报告的 `open_work`（`run_protocol/reflect.py` 的 `OPEN_WORK_TOP = 2`），加上 worker Hive 上的
  会话复盘（`sources/s7_review.py` 的 `WORKER_KINDS`）。它们经 `hive_lessons.py` 进入 CDF，由 `writer._apply_todo`
  写成 ToDo：97 个单元写入了 96 个，每周 10→5→34→48 条。
- 这 96 条「为什么没做」的原因（逐条按它们自己写的理由归类）：
  - 任务范围不许做：47 条。包括判官说超出任务范围、要改的包不在这次的 workspace 里、为了 diff 窄主动留下。
  - Hive 缺能力：29 条。没有内部登录、没有 review 工具、没有浏览器、写不了 Brain、读不到本机数据。
  - 在等一个事件：9 条。
  - 需要人决定：7 条。
  - 审查轮数到上限：4 条。
- 「顺手发现的问题不扩大 diff，落地后单独修」（AGENT § Fixing review findings）在本机会话里有下一步。对一次性的 Hive worker，
  run 结束后这个「之后」就没人负责了，只能变成 ToDo。
- 10-31 的设计让 ToDo 成为「所有未完成工作的唯一存放处」，并规定「只有人能关闭人的工作」（r3，`52f0f1bf7`、`30a9fda35`）。
  模型写的条目也被当成人的工作，Swarm 不能关，人又从没要过它们，于是一直堆着。
  会话摘要曾经写 ToDo，一天写了 72 条，11-01 停掉（`b99d0bdc4`），已经写进去的没人收拾。
- 拖进聊天后状态是 `in_discussion`，会话结束没有释放的机制，72 条停在这个状态。
  `contracts_v2.py` 里还在告诉事件提取「未完成的工作由会话摘要写成 ToDo」，这条路径 11-01 就停了，这句话是过时的。

## 2. 决定（用户 2026-12-24）

- **D1 统一。** 所有 ToDo 一个模型、一种关闭方式，不分「人的」和「Swarm 的」两套规则。
- **D2 做完的由 Swarm 关，每次关闭都过 close judge。** 任何 agent 声称一件 ToDo 做完了（包括人那一条：Swarm 替人做完的），
  都由一个独立的 close judge 对照这条 ToDo 的完成标准和证据判断；判定完成，就由 Swarm 关闭。可以 Reopen 撤回。
  只有确实需要人的，才等人关。这推翻 10-31 设计的 r3。
- **D3 必须需要人的才给人。** 一条 ToDo 归人，只能出于固定的理由之一（§3.2）；其余全部归 Swarm。
- **D4 创建时必须有优先级**（high / medium / low），所有来源都一样，`none` 不再允许写入。
- **D5 Hive 遗留不再直接写成 ToDo。** 「任务范围不许做」「缺能力」「审查轮数到上限」这三类，自动派后续 run 去修，
  链条最多 2 层；「等事件」写成带开始条件的 ToDo；「需要人决定」写成归人的 ToDo；Brain 的纠正走 CDF。
- **D6 一个 AutoToDo Bot** 持续照看开着的 ToDo（§5），不再靠批量清理。

## 3. 准入

### 3.1 字段（`todo_manager.create` 里的确定性检查，只看字段，所有来源都过）

- `priority` ∈ {high, medium, low}，必填。模型写入的还要带 `priority_reason`，一句话。
- `owner` ∈ {person, swarm}，必填。
- 模型写入的，`next_step` 和 `acceptance`（做到什么算完）必填，放在工作包（`linked_context`）里。`acceptance` 是 close judge 判断时对照的标准。
  人在表单里自己建的不要求这两项（表单没有 acceptance 字段；judge 这时对照标题和描述）。
- 谁算"模型写入"按调用方定，不按 `source_type`：`POST /api/todos` 的调用方是本人（`caller_identity.speaks_for_person`）才算人写的，
  其余（radar CLI、CDF、Bot、Swarm 自己的分流）一律按模型写入检查。
- 有外部对象的，带 `source_ref`（已有：同一对象只开一条）。
- `owner=person` 必须带 `person_reason`，取 §3.2 的固定值之一；邮件、消息里有截止日期的，写进 `due_date`。
- `owner=swarm` 必须带 `start_when`：一个现在还不成立、机器能检查的条件（已有的 `done_when` 条件种类：run 被接受、日期、
  工具包声明的 CR/工单状态，等等；形状同 `done_when`，没有 `then`/`by`，可带一句 `note` 写机器检查不了的部分）。
  已经成立的（Swarm Out run 已被接受、日期已过）和没有机器能检查的种类，一样拒绝。没有开始条件的 Swarm 工作不能写成 ToDo：拒绝时提示「现在就能做，就交给 Swarm Out；
  不值得做，就丢掉」。
- 人在 UI 表单里新建的，优先级是必选项（不再有 none 选项）。表单固定传 `owner=person`；`person_reason` 可以不填，人建的就是人要的，但仍然可以由 Swarm 做完后关闭（D2）。
- radar CLI（`todo_db.py add`）不再直接写 data.db，而是经守护进程的 `POST /api/todos` 创建，所以同一套检查对它生效；CLI 不能写 `manual`（人的表单）和 `ai_detected`。

### 3.2 归人的理由（固定的列表，和 AGENT § Escalation 的 Needs You 准入一致）

`intent`：只有本人知道的意图（他要什么、他自己的文字、给 OS 的规则）；
`irreversible`：产品留给人的不可逆或离开本机的动作（生产环境写入、以本人名义发出去）；
`privacy`：本人的数据或隐私会到别人手里；
`account`：本人的登录、账号或钱（报销、培训、请假、设备更新、接受邀请）。

### 3.3 写入方自己判断的标准（写进各写入方的提示词和 `s_radar-todo`）

1. Swarm 现在就能做的，不建，交给 Swarm Out。
2. 说不出「永远不做会坏在哪里」的，不建。
3. 同一个对象已经有一条开着的，不建，合并进去。
4. 发版步骤和状态描述，不建。
5. Brain 里某条 entry 过时了，不建 ToDo，走 CDF 的 override / withdraw。

## 4. 关闭：close judge

- **谁触发：** 任何 agent 声称一件 ToDo 做完了，包括 `suggest-done`、Swarm Out 那边交回的结果、AutoToDo Bot 发现「其实已经做完了」，
  都调用 close judge，而不是直接关闭，也不是送去让人确认。
- **怎么判断：** close judge 是一个独立的无人值守会话（`core/unattended.run_unattended`，`sealed=True`，只读工具）。
  它不带做事那个会话的上下文，只拿到：这条 ToDo（标题、`acceptance`、`next_step`）、做事一方给的证据（commit、CR、run id、文件位置），
  以及读这些证据所需的只读权限。它的回答只有三种：`close`（对照 `acceptance` 完成了，引用核实过的证据）、
  `not_done`（还缺什么）、`needs_person`（§3.2 的哪一个理由）。
- **证据（`core/todo_close_judge.parse_evidence`）：** `commit:<sha>[@<仓库路径>]`（在该仓库或任一 Brain 绑定的仓库里 `git cat-file` 能找到）、
  `run:so_<id>`（本机的 settle 记录是 accepted）、`file:<路径>`（在 workspace 或绑定仓库里存在）、`todo:<id>`（另一条开着的 ToDo，用于合并重复项）。
  声称做完时证据必须先全部能解析，否则直接拒绝，不启动 judge。judge 在自己的任务里跑（几分钟），`suggest-done` 立即返回 `{"judging": true}`，
  做事一方用 `GET /api/todos/{id}/close-judge` 或 CLI 的 `--wait` 读结论。judge 拿到的证据是外壳解析后的事实（commit 的 `git show --stat` 等），
  因为它只有 Read/Grep/Glob，且只能读 workspace。
- **确定性的外壳：** Swarm 关闭一条 ToDo，必须有一条 judge 记录：结论是 `close`，judge 会话是 sealed 的（`unattended.is_sealed`），
  且它引用的证据此刻仍能解析（commit 在仓库里、run 存在且已接受，等等）。检查的只是这条记录和证据，不是模型的意见；缺一项就按 `not_done` 计。关闭写进 `closed_by`（已有字段）：
  `{"by": "close_judge", "verdict", "evidence", "judge_session", "at"}`。ToDo 详情里显示出来，可以 Reopen。
- **不需要 judge 的关闭：** 由一个事实触发的关闭（`done_when` 条件成立：CR 合入、run 被派单方接受、日期到期），
  不是某个 agent 的说法，照现在的方式关闭（`todo_conditions`）。这条路径谁来关仍按"谁建的"（`owner_is_person`：`manual` 的进人的待确认），
  不按新的 `owner` 字段：这样 Bot 写的带过期日的提醒照旧到期自己失效。
- **人确认：** 只剩 `needs_person` 的情况（judge 判定这件事要人确认，或这条 ToDo 归人、本人还没做）。
  现在的「待确认」（`review_state='completed'`）只用于这种情况。
- `not_done` 回到做事那一方，同一条 ToDo 最多重判 2 次，计数器卡住；第 3 次仍是 `not_done`，ToDo 回到 open（`pending`，派单清空），记下 judge 说缺什么。
  之后再声称做完一律拒绝，直到一次新的交出（hand-off）或人 Reopen 把计数清零。judge 自己出错、被问问题或超时（15 分钟）不关也不计数。
- `todo_db.py` 的 `status` / `delete` 原来直接写 data.db，不检查调用者（`cmd_status`、`cmd_delete`）。
  现在：`status handled` 一律拒绝（用 `suggest-done --evidence …` 走 close judge）；`status cancelled|deleted` 和 `delete` 必须带 `--said`，
  由守护进程的 `POST /api/todos/{id}/close-on-words` 对照调用会话里本人这一轮的话（`core.person_words`，整句）核对后才执行；
  在 open 状态之间移动（pending / overdue / in_discussion）仍直接写。`DELETE /api/todos/{id}` 改成只有本人能调。

## 5. AutoToDo Bot

基于现有的 Bots 产品（`backend/core/bots/`），用一份 SOP，不另建权限层（Bots 不带自己的权限规则）。
实现：模板 `backend/templates/bots/autotodo/`（bot.yaml + SOP.md），本人机器上的后端启动时安装输入 `todos`（`core/todo_bot_input`）并种下这个 Bot；
Bot 的动作是 `close_todo`（声称做完，走 close judge）、`hand_off_todo`（交给 Swarm Out 中枢）、`update_todo`（改优先级、归属、开始条件，必须写理由），
只能作用在 ToDo 线程（`todo:<id>`）上。合并重复项就是对多余那条 `close_todo`，证据 `todo:<保留的那条>`。

- **何时醒：** 新 ToDo 写入时（`todo_manager.create` 写完调 `bots.triggers.check_now("todos")`，和 Inbox 的入库提示一样；代码里没有 `input_event` 这个名字），加每天一次
  （输入的游标记创建时间和日期：只有新建的 ToDo 和每天第一次看会唤醒，Bot 自己的修改不会再唤醒它；bot.yaml 另有 07:30 的定时）。
- **每次做什么，对每条开着的 ToDo：**
  1. 查它是不是其实已经做完了（git、CR、run 记录、文件现状）。是的话，带证据调 close judge。
  2. 按意思合并重复项：标题不同、事情相同的，留一条。
  3. `owner=swarm` 的，开始条件里机器检查不了的部分由它判断；条件满足了，就交给 Swarm Out（`POST /api/todos/{id}/hand-off`）。
  4. 优先级和归属明显不合理的，改过来并写明理由；归人但给不出 §3.2 理由的，改成归 Swarm。
- **上限：** 每次醒来最多交出去 N 件（计数器卡住，默认 5，`executor.HANDOFF_CAP`），剩下的等下一次。
- **在哪看：** 它的状态在 Bots 卡片上，不进 Needs You（一个对象一个家）。
- `attention_authority._collect_stale_todos` 只对归人的 ToDo 生效：归 Swarm 的 ToDo 搁久了，是 Swarm 自己的事。

## 6. Hive 遗留（D5）

- 报告的 `open_work` 单元加一个必填字段 `left_because` ∈ {`scope`, `capability`, `review_cap`, `waits_on`, `needs_person`}，
  再加 `priority`。Brain 的纠正不进 `open_work`，用 cognition 单元的 `overrides`，或在报告里写明，由 Host 处理。
  worker 上的会话复盘（S7）也照这个形状写。
- Host 收到后（`hive_lessons.settle` 之后，写 ToDo 之前），按 `left_because` 分流：
  - `scope` / `capability` / `review_cap`：作为后续任务，交给 Swarm Out 中枢（和 hand-off 同一个入口）。中枢按 R1 选机器派出去。
    链条层数记在派单上，第 3 层不再自动派，写成归 Swarm 的 ToDo，开始条件 `date` = 次日，由 AutoToDo Bot 接手判断
    （不交给人：链条长是 Swarm 自己的事）。实现：分流在 CDF writer 的 `_make_todo` 里（`core/todo_followups.route`），对所有 todo 单元都一样；
    后续任务有自己的 id（`fu_…`），中枢派单时带 `swarm_out dispatch --followup fu_…`，这个 run 的层数就记在后续任务记录上，
    它再留下的事层数加一（同一后续任务再派一次也记上；在本机跑成 pipeline run 的，按 `pipeline_run_ids` 找回它的派单）。
    第 3 层的 ToDo 自己也是一条后续任务记录：它被交给中枢时（人点 hand-off 或 AutoToDo Bot），消息的系统头写明 `--followup fu_…`，
    这个 id 从本机记录读出（`todo_followups.of_todo`，记录的 source 必须是这条 ToDo 的），不从工作包文本里读。在 `left_because` 之前写的 todo 单元（老 Hive 送来的）被契约拒绝，不再变成 ToDo。
  - `waits_on`：归 Swarm 的 ToDo，带 `start_when`。
  - `needs_person`：归人的 ToDo，带 `person_reason`。
- **派单前先对能力（减少 `capability`）：** 任务声明它需要什么（`--needs internal_login,review_tool,browser,local_data,repo:<名字>`），
  `swarm_out spec` 显示哪些需要此刻没有机器能满足（`needs_check`），派单时 placement 不选不满足的机器（`capability:<缺什么>`）。
  机器的能力按载体声明：能连私网的 SSH 机器有 internal_login 和 review_tool，没有 Hive 声明浏览器和本机数据；`local_data` 直接拒绝（留在本机做），
  要改的 repo 必须都在 `--repos` 里。`route` 只决定 Brain，不看机器，所以这一步在 spec 和派单里，不在 route 里。

## 7. 其它写入方

- **我在聊天里**（`s_radar-todo`）：过同一套字段检查；Swarm 现在能做的，交给 Swarm Out，不建 ToDo。
- **Inbox Bot**（`_create_todo`）：必须给 `priority`、`owner`、`person_reason`，邮件里的截止日期写进 `due_date`。
  属于 Swarm 的活（CI 红了、调查一个告警），交给 Swarm Out，不写成 ToDo。
- **会话摘要**：保持 11-01 的状态，只做「会话做完了一条 ToDo → 调 close judge」，不写入；证据取这个会话自己的记录（落地的 commit、写出的文件），
  会话什么都没记录就不声称。
- **`in_discussion`**：绑定的会话结束时，那条 ToDo 回到 `pending`；会话有记录下来的结果（落地的 commit、写出的文件），就以它们为证据调 close judge。
  原来按文件名把未绑定的 ToDo 移到 `in_discussion` 的隐式匹配删掉了：那样的 ToDo 没有会话结束来释放它。
- 删掉 `contracts_v2.py` 里那句过时的「未完成的工作由会话摘要写成 ToDo」。

## 8. 已有数据

- 现有约 150 条开着的 ToDo 先在本机分诊一次（2026-12-24，只读 agent 逐条核对证据），结果写在本机，用作 close judge 和准入检查的测试样本。
  分诊结论里的「已做完」同样先过一次独立核对，再关闭。
- 实施落地后，旧条目缺 `owner` / `priority` 的：读的时候按来源给默认值（`todo_admission.effective_owner`：manual、email、slack、meeting
  和 Bot 写的 → person；chat、integration、CDF/Hive 写的 ai_detected → swarm），不做数据迁移，由 AutoToDo Bot 第一次醒来时补齐。

## 9. 验证计划

最后要成立的不变式（每条一个会因缺陷变红的测试）：
1. `create` 拒绝 `priority=none` 和缺 `owner` 的写入，所有 `source_type` 一样；人的 UI 表单不选优先级就提交不了。
2. `owner=swarm` 没有 `start_when` 的写入被拒绝；`owner=person` 的模型写入没有合法 `person_reason` 的被拒绝。
3. agent 关闭一条 ToDo，没有结论为 `close` 的 judge 记录、或证据解析不了，就关不掉（CLI、API、Bot 三条路径都测）。
4. judge 的会话是 sealed 的，看不到做事会话的上下文；它的结论写进 `closed_by`，Reopen 后清掉。
5. `done_when` 事实触发的关闭仍然不经过 judge。
6. Hive 的 `open_work` 不再不经分流直接产生 `ai_detected` ToDo；`scope` / `capability` / `review_cap` 变成交给 Swarm Out 的后续任务，层数到 3 停止自动派。
7. 绑定会话结束后，`in_discussion` 回到 `pending`。
8. `_collect_stale_todos` 不再统计归 Swarm 的 ToDo。
9. AutoToDo Bot 每次醒来交出去的件数不超过上限。

## 10. 执行计划

一个需求，一个 pipeline run（full）。PLAN 的任务和依赖：

- **T1 ToDo 核心：** schema 加 `owner`、`person_reason`、`start_when`、`priority_reason`，`create` 加检查，close judge 加确定性外壳，
  CLI 走新路径，`in_discussion` 的释放，`_collect_stale_todos` 的范围，UI 表单把优先级改成必选。不依赖其它任务。
- **T2 Hive 遗留分流：** `reflect` / `s7_review` 的 `open_work` 形状，`hive_lessons` 之后的分流，派单前的能力匹配。等 T1 的字段。
- **T3 其它写入方：** Inbox Bot、`s_radar-todo`、删掉过时的提示句。等 T1。
- **T4 AutoToDo Bot：** SOP、触发点、上限。等 T1 的 close judge。
- T2、T3、T4 之间不共享文件，T1 落地后可以同时做。
