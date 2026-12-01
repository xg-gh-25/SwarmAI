---
title: Runs 按任务分组 — 一件事拆成几单，在面板上就是一组
created: 2026-11-30
updated: 2026-12-01
project: SwarmAI
status: r3 design（r2 经一轮零上下文审查：正确性 + UX，§7；XG 已同意按此实现）
tags: [swarm-out, canvas-runs, plan, ui]
related:
  - docs/design/2026-11-30-session-dispatch-plan.md（派单计划：本设计的分组单位；本设计取代它 §4.3"不互相等的任务用 dispatch-many"和 §4.6"计划一节放在 Running 上面"两条决定）
  - docs/design/2026-10-31-swarm-run.md（lead run 的子单）
  - docs/design/2026-11-30-runs-grouped-by-plan-mock.html（本设计的 mock r3）
---

# Runs 按任务分组

## 0. 一句话

一件事拆成几单派出去，Swarm Out 面板和 Canvas Runs 上就显示成**一组**：组头一行说这件事卡在哪，下面是这件事的单，在跑的单仍是今天的卡片和进度条。分组只看派单时写下的 id（会话计划 `pl_…` 的 `plan`、Swarm Run 的 `parent_run`），不新造"intent"，也不从标题去猜。为此 `dispatch-many` 改成"写一份计划，再把它的包一次批量派出"，多单派发从此都有组。

## 1. 为什么要做

| 观察（2026-11-30 量的） | 出处 |
|---|---|
| 过去 7 天派了 128 单：119 单零散，8 单在会话计划里，1 单是 Swarm Run 的子单 | `~/.swarm-ai/state/swarm-out/dispatches.jsonl`，按 `parent_run` / `plan` 是否为空分类 |
| 12 个派过单的会话里，9 个派过 2 单以上的零散单 | 同上，零散单按 `dispatched_from` 分组 |
| 多单派发有两条路：`dispatch-many`（没有组）和 `plan write` + `plan dispatch`（有组）；skill 明说"不互相等的任务不用计划，用 `dispatch-many`" | `backend/skills/s_swarm-out/SKILL.md:242-243`；`backend/scripts/swarm_out.py:186`、`:341` |
| 零散单重派只能丢弃再派一张新卡；计划的包有 `plan dispatch --again`（同一个包、计数共享） | `backend/scripts/swarm_out.py:362-371`；`backend/core/swarm_out_plans.py:205` |
| Canvas Runs 里，计划一节和 Running 列表各显示一遍同一批单 | `desktop/src/components/swarm-out/RunBoard.tsx:428-475` |
| Swarm Out 总面板不读计划：`GET /plans` 只接受 `?session=` 或 `?run=` | `RunBoard.tsx:417`；`backend/routers/swarm_out.py:713-733` |

今天的实例：信任边界的第 0、1、3 步用 `dispatch-many` 派出，第 1、3 步在 Elastic 上丢了结果后又各重派一次，面板上是 6 张互不相干的卡。

## 2. 方案和取舍

| | A（选定）按计划分组，多单派发一律带计划 | B 按派单会话分组 | C 按标题或模型推断 |
|---|---|---|---|
| 分组依据 | 派单时写下的 `plan` / `parent_run` | `dispatched_from` | 单子的文字 |
| 对不对 | 对：组是派单的人定的 | 一个会话里常有几件事；单子被接手后会跑到另一个会话 | 按内容认身份，会归错 |
| 已有的零散单 | 保持零散（不回填） | 都能分组 | 都能分组 |

## 3. 目标和非目标

**目标**
- G1 多单派发只有一条路：一份计划，经 `/dispatch/batch` 一次派出。派出的每一单都带 `plan` 和 `wp`。
- G2 两个面板按组显示：一个计划或一个 Swarm Run 是一组，零散单各自一组。
- G3 一个包重派仍在原来的包里，面板只显示它最新的一单；以前的尝试在大卡里列出。
- G4 同一单在一个面板上只出现一次。

**非目标**
- 不回填历史零散单，不从标题、会话或时间猜分组。
- 单独 `dispatch` 一单不要求计划。
- 不加新的"要你"判断：只看 `waitsOnPerson`（`desktop/src/components/swarm-out/runReview.ts`）。
- 运行中单子的卡片不改（§4.3）。

## 4. 设计

### 4.1 多单派发：写计划，再批量派出（后端 + CLI）

- **一条派发路径，保留 `/dispatch/batch`。** `dispatch-many` 和 `plan dispatch` 都是：写（或读）计划 → 每个要派的包跑 `/spec` 拿 revision → **一次** `POST /dispatch/batch`，每一项带 `plan` 和 `wp`（`_dispatch_args` 已经把 `plan`、`wp`、`again` 传给 `dispatch_spec`，`backend/routers/swarm_out.py:158-173`）。这样保住今天批量派发的两样好处：整批一个截止时间（不会超出 Bash 的 10 分钟上限），共用一份 Brain 包和每个仓库一份 bundle（`backend/core/swarm_out.py` `_BatchCache`）。`dispatch_plan.send_many`（4 线程、每单 540 s）不再用于会话计划；lead run 的子单如果也走同一条路，一并改。
- **`dispatch-many` 的输入**：今天的列表加 `--title`，或 `{"title": "...", "items": [...]}`；没有标题就拒绝。每项变成一个包：`wp` 用项里给的，没给按顺序编 `W1`…；`after` 可给可不给。不再要每项带 `revision`。
- **包字段补两项**：`hive`、`needs_private` 加进会话计划的包（`backend/core/dispatch_plan.py:35-38` `SESSION_KEYS`，今天没有，`validate` 会拒绝），并随派发请求带上。`needs_private` 冻结（加进 `SESSION_SENT_KEYS`，改它就是另一份活）；`hive` 不冻结（`--again` 可以换一台）。
- **会变的行为，写进 skill**：
  - 一份计划最多 20 个包（`MAX_PACKAGES`），一份计划总共最多派 40 次（`MAX_PLAN_DISPATCHES`）；今天一批最多 100 项。超过 20 项就拆成两份计划。
  - 计划整份校验：一项不合格（任务超 20000 字、缺 `acceptance` / `execution` / `returns`、base 不对），整份拒绝，什么也不派，并按文件里的序号指出是哪一项。`acceptance`、`execution`、`returns` 从此必填。
  - 输出按文件顺序给出每项的结果（`index`、`wp`、`dispatch_id` 或原因），外加计划 id 和 `plan show` 的文字图。
- **包号**：派发时标题已经存成 `W1 · 标题`（`dispatch_plan.py:536`）。界面从 `r.wp` 取包号，显示时去掉标题里的前缀，不重复。
- **skill（`backend/skills/s_swarm-out/SKILL.md` 第 4 步）**：删掉"不互相等的任务不用计划，用 dispatch-many"；写明一个包要重来用 `plan dispatch --again`，不要丢弃后另派一单；写明上面几条会变的行为。
- **另一份设计里要同步的文字**：`docs/design/2026-11-30-session-dispatch-plan.md` §4.3、§14.3 指向本设计。
- **`backend/scripts/plan_metrics.py`**：它量的"派过 2 单以上的会话里用了计划的比例"在多单派发一律写计划后会接近 100%，没有意义。换成两个量：有 `after` 边的计划占几成；包重派里用 `--again` 的占几成（对比"丢弃后另派"）。其他三个量不变。

### 4.2 计划的查询（后端）

- **每个包的尝试**：`swarm_out_plans._derived` 的每个包加上 `attempts: [{dispatch_id, sent_at, hive, stage, ended}]`，按派发记录里 `plan == pid && wp == W`（或 `parent_run == run && wp == W`）的行、按记录顺序。这是包和它所有派发之间唯一可靠的连接，不靠标题。今天 `derive` 只返回最新一单和计数（`dispatch_plan.py:211-300`）。
- **`GET /plans?scope=all`**：这台 Host 上这个人的计划（计划里存的 `person`，`swarm_out_plans.py:108-115`；Hive 上按登录的人，桌面就是本人），打开的加上 `DONE_SHOWN_DAYS` 内完成的；再加上快照里还有子单的 Swarm Run 的计划（`run_view`）。
  - 成本：计划文件从不删除。先按文件 mtime / `updated_at` 跳过早于 `DONE_SHOWN_DAYS` 的，再算 `view`；派发记录每次请求只读一次；结果按派发记录和快照的 mtime 缓存。
  - Swarm Run 只算快照里有活子单的 lead run。

### 4.3 两个面板按组显示（前端）

一个面板只回答三件事：**有没有要我做的？每件事在往前走吗？卡在哪？**（`s_frontend-design/data/design-judgment.md`：卡片回答决定，不是查询。）

**分组从单子本身来。** 一单的组 = 它行上的 `plan` 或 `parent_run`；都没有就是自己一组。组由 runs 快照里的单子建出来，计划文档只用来补依赖和还没派的包。**一份计划就是一件事，跨波次延续**（2026-12-01）：派单的 agent 派同一件事的下一波（设计之后的实现、下一轮修复、跟进）时用 `--plan <pl_id>` 把新任务加成这份计划的新包（`dispatch-many --plan`、`dispatch --plan`；`plan write --plan` 整份重写时把新包写进去），`W` 编号接着排；只有另一件事才用 `--new` 开新计划。会话已经负责一份打开的、或 `DONE_SHOWN_DAYS` 内完成的计划，却两个都没给，命令在派出任何东西之前被拒绝，并列出这些计划（id、标题、打开还是完成）。往完成的计划里加包会让它重新打开（`done` 变回 false，`updated_at` 更新），面板把它移回 Running，一组里就是这件事所有波次的单。只能加到本会话负责的计划；从别的会话接过来的工作开新计划。上限不变（20 个包、40 次派发），超了提示用 `--new`。所以：
- 计划还没读到、读失败、或者这份计划不归这个会话（单子被另一个会话接手，计划还在原会话），组照样建出来，只是少了还没派的包；单子永远不会因为"它属于某个计划"而从面板上消失。
- 一单只在它的组被画出来时才不单独出现。

**运行中单子的卡片一点不改。** 今天的 RunningCard（`RunBoard.tsx:244-315`：呼吸的状态点、标题、时间文字（等你时是"干了 N 分钟 · 等你 M"）、Brain · agent 和 carrier 标签、五站进度条和当前阶段、"现在在做"行、`EndLine`、等你时的琥珀竖条和决定条、悬停时的停止和打开会话按钮）原样放进组里。进度条当前站后面那段是静止的部分填充（`.so-flow`），不动。唯一的加法：重试过的单，在当前站下面的阶段文字后面加"· 第 N 次"（如"BUILD 4/7 · 第 3 次"），不放在标题里（窄栏里标题会被截断）。

**组的样子**（mock r3）：
- **组头**：一个 `h3` 标题（计划名；Swarm Run 前面加一个浅色的"Swarm Run"字样），后面一个进度数（`1/3 完成`），最长链走了多久；总面板右边浅色写派单会话。
- **组头下面那一句，只说组身里看不出来的事**：卡在哪个上游（"W3 等 W2"）、哪个包可以派了却没派（"W4 可以派了 · 等 agent 派出"）、哪个包关掉了（"W2 已关闭 · 等 agent 处理"）。没有要补充的就不写。这一句不用琥珀色：要你的事由卡片自己的琥珀竖条和决定条说，组框保持安静。
- **组身**：`role=list`，左边一条细竖线把这件事的单串起来，按依赖图的顺序排（层，再按包号），要你的那一单拉到最前。
  - 在跑的包：完整的 RunningCard。
  - 做完的包：一行（✓ · 包号 · 标题 · `用了 42 分钟 · 40 分钟前`），是按钮，点开大卡（同 DoneRow 的行为和悬停底色）。
  - 关掉的包：同样一行，红色 `–` 和原因（"会话停了，没有交回结果"）。
  - 还没派的包：虚线占位（包号 · 标题 · `等 W2`，或 `上游 W2 已关闭`），点开在原地展开任务和验收。
  - 依赖：每一项在包号后面写它等的包（`← W1`）；"先于上游派出""上游后来关了"用 PlanView 今天的 `!` 记号，悬停看说明。组头不再画一行依赖图。
- **包多的时候**：做完的包超过 2 个收成一行（"✓ 5 个已落地 · W0、W1、W2…"，点开展开）；还没派的超过 2 个收成一行（"4 个等上游 · W7–W10"）；在跑的卡片最多显示 3 张，要你的优先，其余收成"再 2 单在跑"。没有要你的组可以整组收起，只剩组头和那一句，加一行 PlanView 式的按层依赖图；收起状态按组记住。
- **零散单**：今天的 RunningCard 单独一张，排序时它自己算一组。
- **排序**：有单要你的组（包括要你的零散单）在前，其余按最近有变化的在前。
- **间距**：组和组之间 32px，组内 10px；不套框，不加图标。

**数字只用一种单位**：一件事 = 一个组或一个零散单。区块标题的计数（RUNNING 3）和顶部那一句（"1 件事要你决定 · 另外 2 件在跑"）都按件数，要你的不重复算。

**顶部那一句（Verdict）**：今天只在会话范围显示（`RunBoard.tsx:427`），总面板改成也显示，同时去掉总面板区块标题里的"N 个等你"。整句沿用今天的样式。

**大卡**：标题前是包号，后面浅色写计划名；位置写"信任边界 r6 · W1 · 4 / 7"。J / K 按面板上看到的顺序走（各组按上面的排序展开，再到零散单），做完的包不在走法里。大卡里加一节"这个包的尝试"（第几次、结果、哪台 Hive、时间，来自 4.2 的 `attempts`），只读，不可展开。

**最近完成**：一张列表，一种行，按结束时间最新的在前，完成的计划和零散单混在一起排（`runGroups.boardPieces` 的 `done`）。一单的结束时间是它在 Hive 上的结束（`result.ended_at`），没有就用记录的会话结束、结算时间、派出时间；一份计划的结束时间是它的单里最晚的那个，面板上没有它的单时用包的完成时间，再没有用计划的 `updated_at`。
- 零散单：今天的完成行（DoneRow），点开大卡。
- 只有一个包的完成计划：就是那一单的完成行（和零散单同一种行，带 Hive、结果和时间，点开大卡）；那一单不在面板上时，退成一行，仍写结束时间。
- 两个包以上的完成计划：一行 `✓ <计划名> · N 单 · <结束时间>`（和组里完成包的行同样的浅色），是按钮，点开在原地展开它各包的行（组里同样的 ✓/– · 包号 · 标题 · 用时 · 多久前，各自点开大卡）；展开状态按计划记在内存里。计数有单复数（`doneLine_one` / `_other`，"1 run"）。
- 计数照旧按件数：一份计划算一件，一个零散单算一件。
- 被丢弃的单（`closed` 且原因 `discarded`，`stage.isDiscarded`）的完成行只写"已丢弃"，不再写会话的结束方式（以前"已丢弃"下面还写"结束：完成"，自相矛盾）。

**删掉**：Canvas 里"计划"一节（`RunBoard.tsx:428-436`），它的内容已经在组里。

### 4.4 受影响的文件

| 层 | 文件 |
|---|---|
| CLI | `backend/scripts/swarm_out.py`（`_dispatch_many`、`_plan_dispatch` 走批量派发；`--title`） |
| 后端 | `backend/core/dispatch_plan.py`（`SESSION_KEYS` / `SESSION_SENT_KEYS`）、`backend/core/swarm_out_plans.py`（`attempts`、全局视图）、`backend/routers/swarm_out.py`（`/plans?scope=all`） |
| 量 | `backend/scripts/plan_metrics.py` |
| 文字 | `backend/skills/s_swarm-out/SKILL.md` 第 4 步；`docs/design/2026-11-30-session-dispatch-plan.md` §4.3、§14.3 |
| 前端 | `desktop/src/components/swarm-out/RunBoard.tsx`（分组、去重、排序、计数、Verdict）、`PlanView.tsx`（收起时的依赖图、`usePlans` 支持 `scope: 'all'`）、`RunOverlay.tsx`（尝试一节、位置文字、J/K 顺序）、`services/swarmOut.ts`、i18n |

## 5. 验证计划和执行计划

**结束时必须成立的不变量（最终测试集）：**

1. `dispatch-many` 没有标题就拒绝，什么也不派；有标题时写出一份计划，派出的每一单都带这份计划的 `plan` 和各自的 `wp`，并且只发了一次 `/dispatch/batch`。
2. `dispatch-many` 和 `plan dispatch` 经同一个计数：同一个包第 4 次被拒，一份计划第 41 次被拒。
3. 一项不合格时整份计划被拒，结果按文件序号指出那一项，什么也没派。
4. 包里的 `hive` 和 `needs_private` 到达 `/dispatch`；改一个已派包的 `needs_private` 被拒。
5. 两个面板上，同一单只出现一次；一单带 `plan` 但读不到计划文档（未加载、读失败、计划归别的会话）时，它仍然出现在由单子建出的组里。
6. 分组只看 `plan` / `parent_run`：两单标题一样但 id 不同，分在两组；没有 id 的单各自一组。
7. 一个包派了两次，组里只显示最新一单，阶段文字带"第 2 次"；大卡的尝试一节列出两次。
8. 组里有一单 `waitsOnPerson` 时，这一组排在最前；组框本身（组头、那一句、竖线）不用琥珀色。只有等 agent 或等 Hive 的组不排到前面。
9. 计数按件：一个组和一个零散单各算一件；要你的不重复算。
10. 总面板用 `GET /plans?scope=all` 拿到其他会话的计划，只拿这个人的；Canvas 只显示本会话的。
11. `plan_metrics` 报出新的两个量，旧的"用了计划的比例"不再出现。

**每一部分谁先谁后：**

| 部分 | 内容 | 等谁 |
|---|---|---|
| P1 | 4.1 CLI、包字段、skill、两处文字、`plan_metrics` | 无 |
| P2 | 4.2 `attempts` 和全局查询 | 无 |
| P3 | 4.3 前端 | P2（尝试一节、总面板）；分组、去重、排序不等 |

一次 pipeline run（`full`），三部分是它的三个任务。评审：正确性专家（派发路径、计数、分组、去重）、UX 专家（对照 mock r3 和 `design-judgment.md`）。Feature Map 加一条走查：一次 `dispatch-many` 派两单 → Canvas Runs 里是一组 → 点开一个包 → J 走到下一个。

## 6. 不做的

- 删除 `/dispatch/batch`（r2 的打算）：它的整批截止时间和共用缓存是现有路径里最好的部分，也有别的使用者（`backend/core/swarm_out_ops.py:97` 的 `task.dispatch_batch`、`backend/tests/test_swarm_out_batch.py`）。
- 组头的一行依赖图（r2）：重复了组身里的信息，也画不出菱形依赖。
- 进度条的流动动画（mock r2 误加）：今天是静止的，看板整天开着要安静。

## 7. 审查记录

r2 经一轮零上下文审查（正确性 + UX），全部发现已在 r3 按原因改完：

| 原因 | 发现 | r3 怎么改 |
|---|---|---|
| 派发路径换掉了批量派发 | `send_many` 每单 540 s，5 单以上会超出 Bash 上限；丢了共用缓存（HIGH）；`/dispatch/batch` 另有使用者，"只有 CLI 调它"不实（HIGH） | 保留 `/dispatch/batch`，计划的包经它一次派出（§4.1） |
| 包字段不全 | `hive`、`needs_private` 不在 `SESSION_KEYS`，带上就整份被拒，去掉就悄悄换了地方（HIGH） | 补进包字段并随派发带上（§4.1） |
| 分组依赖计划文档 | 单子被另一个会话接手、或计划没读到时，单子会从面板上消失（HIGH） | 组从单子本身建，计划只补依赖和未派的包（§4.3） |
| 尝试没有数据 | `derive` 只给最新一单 | `_derived` 加 `attempts`（§4.2） |
| 全局查询成本 | 计划文件从不删除，每 15 秒全读一遍 | 先按 mtime 跳过、只读一次记录、缓存；按人过滤（§4.2） |
| 限制和失败方式没说 | 20 个包的上限、整份校验 | 写进 §4.1 和 skill |
| mock 改了卡片 | 进度条加了流动动画（HIGH）；"第 N 次"放标题被截断；等你的卡时间文字不对、缺 `EndLine` | 卡片按今天原样，"第 N 次"放阶段文字（§4.3，mock r3） |
| 组框太吵 | 一件事要你，说了五遍，组框又加了四处琥珀色（HIGH）；进度说了三遍、一行依赖图画不出菱形（HIGH）；组头那一句重复卡片 | 组框不用琥珀色；去掉组头依赖图；那一句只说组身看不出来的事（§4.3） |
| 顺序、高度、计数 | 组身按状态排；包多时组太高；件数和单数混用 | 按依赖图排；收起规则；按件计数（§4.3） |
| 没画出的状态 | 全在等上游、关掉的包、先于上游派出、等 agent 的组、要你的零散单 | mock r3 画出这些状态 |
| 交互 | 做完的行和占位能不能点；J/K 顺序；总面板加了 Verdict 却没说 | 写清（§4.3） |
