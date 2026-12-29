---
title: 派单计划 — 对话会话做 conductor 时，也有一份系统认得的计划和依赖图
created: 2026-11-30
updated: 2026-12-29
project: SwarmAI
status: r4 design。r3（方案 A、B1、B2、C）已实现并落地；r4（§14）是剩下的全部，按原因分组，用会话计划 pl_b009c299 执行
tags: [swarm-out, conductor, hive, dag, plan]
related:
  - docs/design/2026-10-31-swarm-run.md（lead run 的子单；本设计和它共用计划格式）
  - docs/design/2026-11-03-swarm-run-impl.md（`children.json`、`child plan` 的实现）
  - docs/design/2026-10-31-swarm-out-agent-owns-its-runs.md（派单会话跟单、`watch`、变化块、adopt）
  - docs/design/2026-11-02-hive-run-decision-record.md（叫醒派单会话）
  - AGENT.md R1 / R18（conductor 是默认做法：独立的部分同时跑）
---

# 派单计划

## 0. 一句话

一个对话会话把一件大事拆成几单派到 Hive 时，可以把"拆成哪几单、谁等谁"写成一份计划，存在 Host 上。人在这个会话的 Canvas Runs tab 里看到整张图（已派的、还没派的、谁等谁、最长一条链走到哪）；会话被压缩以后，下一条消息前的变化块里有计划的一行，不靠模型记。依赖是**提示**，不是拦截：没满足就派，照样派出，图上标出"先于上游派出"。计划格式、校验、画图和 lead run 的 `children.json` 共用一份代码。

另外两处跟计划无关、对所有派单都成立的修复一起做：人在面板上处理了一单（通过、丢弃、停止），派它的会话被叫醒一次；lead run 的计划加环检查，子单派出去以后依赖线留在 Swarm Run 卡上。

## 1. 为什么要做

| 观察（2026-11-30 量的） | 出处 |
|---|---|
| 有派单会话的 24 个会话里，21 个派过 2 单以上的普通单；Swarm Run 一共 5 次 | `state/swarm-out/dispatches.jsonl`：`parent_run` 为空、`dispatched_from` 不为空的行按会话分组 |
| 对话会话派多单只有 `dispatch-many`：一份 JSON 列表，没有包 id、没有依赖 | `scripts/swarm_out.py` `_MANY_KEYS`、`_dispatch_many`；`routers/swarm_out.py` `BatchBody` |
| 依赖只有 skill 里的一句话："A dependent task waits until the one it needs is done" | `skills/s_swarm-out/SKILL.md` 第 4 步 |
| 人在面板上通过一单，单子了结；`actionable` 对已了结的单返回 False，于是没有人被叫醒 | `core/swarm_out_record.py` `actionable`（第一个判断就是 `settled` → False）；`core/swarm_out_wake.py` |
| 会话的 Canvas Runs tab 只列已派的单 | `RunBoard.tsx`（`scope='session'`）；`runsPoll.ts` `sessionScope` |
| lead run 的计划：`_clean_plan` 只查 `after` 里的 id 存在，不查自依赖和环；`dispatch` 不读 `after`；`RunList` 的 `pending` 只画还没派的，派出后依赖线消失 | `core/run_protocol/child_cli.py` `_clean_plan`、`dispatch`；`RunList.tsx` |

**诚实地说证据到哪为止：** 派发记录只证明会话常派多单，**没有**证明出过"下游被忘、派早"的事（派发记录里没有依赖，量不出来）。已证实的只有两件：上游被人处理后没人被叫醒；整张图（尤其还没派的部分）在任何界面上都看不到。XG 的问题正是"任务的 DAG 有没有 print 出来"。所以这份设计的价值在**看得见**和**压缩后不丢**，不在拦住错派。

## 2. 两个方案

| | A（推荐）：轻量的会话计划 + 两处通用修复 | B：只做两处通用修复 |
|---|---|---|
| 内容 | §4 全部 | §4.4 人处理后叫醒、§4.5 环检查和 Swarm Run 卡的依赖线 |
| 对话会话里能看到整张图吗 | 能：已派、没派、谁等谁、最长链 | 不能：没有计划对象，还没派的部分无处可画 |
| 压缩后知道还剩什么吗 | 能：变化块里有计划一行，`plan show` 打印全图 | 只能靠模型记 |
| 工作量和风险 | 新模块一个、路由三条、派发记录多两个字段、前端一个组件 | 很小 |
| 删得掉吗 | 计划是可选的：不写计划，一切和今天一样 | — |

B 的部分全都包含在 A 里，而且不依赖 A 的其它部分，所以**不论选哪个，B 先做**（§10）。选 A，再接着做计划；选 B，就到此为止，等真出了依赖上的问题再说。我推荐 A，因为 B 回答不了 XG 问的"DAG 有没有打印出来"：对话会话里，还没派的那部分图只有计划对象才画得出来。

## 3. 目标和非目标（方案 A）

**目标**
- G1 对话会话可以写一份计划：几个工作包，每个有完整的任务、验收、交回什么、`after`、可选的 `base`。计划在 Host 上，压缩、重启、self-healing 都不丢。
- G2 人和 agent 都能看到同一张图：`plan show` 打印的文字图，Canvas Runs tab 的计划一节；Swarm Run 卡用同一个组件。图由后端从记录算出来。
- G3 一种格式、一个模块（`core/dispatch_plan.py`），两种归属：会话的计划，lead run 的计划。
- G4 人在面板上处理了任何一单，派它的会话被叫醒一次（对所有 agent 派的单成立，不只计划里的单）。

**非目标**
- 不拦截依赖没满足的派发。agent 可以改 `after`，也可以不用计划，所以硬拦挡不住什么，只会多一道手续；改成把"先于上游派出"算出来、标在图上，人和 agent 都看得见。
- Conductor 不自动派下游，也不为计划另做叫醒、重叫醒或 Needs You。下游什么时候派是派单 agent 的判断；它被叫醒的时机有两个：上游变化（今天就有），以及人处理了上游（G4）。
- 不要求人确认计划；不加并发、花费上限（STEERING #2）。轮次计数沿用（每个包最多 3 次，每份计划最多 40 次，SOUL P5）。
- 不保证下游拿得到上游的**内容**，除非上游交回 commits、并且和下游落在同一个 Brain 的同一个仓库（§4.2）。
- 不从 pipeline PLAN 阶段的任务图生成计划草稿（另一件事）。

## 4. 设计

### 4.1 计划格式（`core/dispatch_plan.py`）

- 字段就是今天 `children.json` 的（`wp title brief task acceptance execution why returns mode base after`）。会话计划多一个 `brain`（不同包可以属于不同 Brain）；lead run 的包不带它，用 run 的 project。
- 校验（写计划时，确定性）：今天 `_clean_plan` 的全部，加上**不能自依赖、不能有环**（拓扑排序排不完就拒绝，报出环上的包）。对 lead run 来说这是一处行为变化：今天能写进去的环，以后会被拒。
- 已派的包冻结的字段：今天的 `_SENT_KEYS`（`task acceptance execution returns mode base`），会话计划再加 `brain`。标题、`why`、`after` 可以改；没派的包可以随便增删改。
- 派发时，计划检查还核对这一单带的 `brain task acceptance execution returns mode base` 和计划里这个包的一致（`--again` 时任务后面可以带纠正说明）：不然一个包的计数可能盖住另一份活。
- 一个会话可以有几份计划，每份有 id（`pl_<hex>`）和标题。

**算出来的东西（只算，不存）：**

| 名字 | 怎么算 |
|---|---|
| 层 | 拓扑排序后，一个包的层 = 它所有 `after` 的最大层 + 1 |
| 完成 | 这个包最新一单的 `stage` 是 `accepted`（普通单：通过；子单：lead run 接走，`handled`）。`stage` 取 Swarm Out 快照里那一行的，快照里没有就取 settle 记录的 `closed_state`；完成、关闭的时间取 settle 记录（verdict / handled / landed / settled / abandoned 的时间） |
| 没派的包 | 上游都完成 → **可派**；有上游没完成 → **等 X**；有上游最新一单是 `closed`（丢弃、Hive 没了、过期、撤回）→ **上游关了** |
| 已派的包 | 最新一单的 `stage`；另外两个标记：**先于上游派出**（派出时某个上游还没有任何一单被接受：按它的 `sent_at` 看上游的每一单，上游后来重派不算）、**上游后来关了**（它派出以后某个上游变成 `closed`，比如被撤回） |
| 最长链 | 按层找最长的一条依赖链；每个包的用时 = 它最新一单从派出到完成（没完成的算到现在） |

### 4.2 依赖满足了，下游拿到什么

- **上游交回 commits，和下游同一个 Brain 同一个仓库：** 上游通过时落到本机主 checkout 当前所在的分支（`hive_return.land`，要和声明的分支一致），下游派发时默认从主 checkout 当前的 commit 开始（`dispatch_spec` → `task_spec._brain_repos`），里面就有上游的改动。
- **其它情况**（上游交回 answer / document，或者在另一个 Brain、另一个仓库）：下游拿不到上游的东西，除非 agent 在派发前把上游的结论写进下游的任务（下游还没派，任务可以改）。`plan show` 和 `plan dispatch` 的输出对这种包写一行"W1 交回的是 document：派 W6 前把它的结论写进 W6 的任务"；如果 W6 的任务在 W1 完成后没改过就派，输出再提醒一次（不拦）。skill 写明这条。
- **lead run 的子单：** 照今天，lead run 先 `child merge` 再 `child accept`，然后才算完成；`base: ["@worktree"]` 的下游从 worktree 的快照开始，上游铺没铺进 worktree（`child apply`）是 lead run 的事。本设计不对这一点做保证。

### 4.3 归属、存储和命令

- **计划由 daemon 写：** `POST /swarm-out/plans`（新建或改写）。计划文件在 `state/swarm-out/plans/<plan>.json`，"派到一半"的标记在 `<plan>.sent.json`；都在 daemon 的一把锁里写（`core/swarm_out_plans._LOCK`）。"派到一半"由 `dispatch_spec` 的计划检查在发出任何东西之前写上，只有这一单被明确拒绝、而且派发记录里没有它的行时才去掉（没答复、可能已派出的保留）。CLI 只调路由，不直接写文件（lead run 的 `children.json` 照旧由 CLI 在 run 的锁里写，不动）。
- **归属放在 `owners.json`：** 键是计划 id，值和今天单子的接手记录同一种格式；没有记录时 owner 是写计划的会话。读写都在 `_OWNERS_LOCK` 里。
- **移动：** `hand_over`（人在 Swarm Out tab 开新会话）把旧会话的**每一份**进行中的计划交给新会话，不管它的单子了没了结（单子全了结、剩下的包还没派的计划，正是最需要交过去的）；路由的回答多一个 `plans`（交过去的计划 id），`moved` 仍只列单子。`adopt`（原会话不在了，另一个会话接手某一单）：如果这一单属于一份计划、计划的 owner 会话也不在了，计划一起交过去；计划的 owner 还在，就只交这一单（和今天一样）。
- **派发记录多两个字段：** `plan`、`wp`。`DispatchBody` 加 `plan`。`dispatch_spec` 改成：有 `parent_run` 走今天的子单检查；有 `plan` 走计划检查（调用会话是计划的 owner、包在计划里、轮次计数、冻结字段、`wp` 不能重复派，除非 `again`）；只有 `wp` 没有前两个就拒绝。
- **轮次计数：** `swarm_run.check_child_dispatch` 里计数的那部分挪进 `dispatch_plan`，两边都调它。
- **CLI（`scripts.swarm_out plan …`）：**

| 命令 | 做什么 |
|---|---|
| `plan write --file F [--plan P]` | 校验并保存；回复里有计划 id 和按层排好的文字图 |
| `plan show [--plan P]` | 同一张图，每个包带状态；不带 `--plan` 列出这个会话进行中的计划 |
| `plan dispatch [--plan P] W1 W2 …` | 每个包先 `/spec` 拿 revision，再**一次** `POST /dispatch/batch`，每一项带 `plan` 和 `wp`（`dispatch_plan.send_batch`，`dispatch-many` 和 `child_cli.dispatch` 也走它；`docs/design/2026-11-30-runs-grouped-by-plan.md` §4.1 取代了原来的逐单 `/dispatch`）；结果逐项返回；没满足依赖的照样派，结果里写明；不带 `--plan` 时用这个会话唯一一份进行中的计划 |
| `plan dispatch --again W --note-file F` | 重派一个包（新的一单，计入 3 次） |

文字图（`plan write` / `plan show` / `plan dispatch` 打印。agent 原样贴进回复：这是命令的输出，不是模型自己写的。**已被取代**：agent 不再贴图，对话里由后端画一张计划卡，见 `docs/design/2026-11-30-plan-dag-in-chat.md` §4.1、§4.9）：

```
plan pl_3f9a1c2e · Elastic Hive dispatch chain · 8 packages
layer 0  W1 ✓   W2 ✓   W3 ✓   W4 ✓   W5 ✓
layer 1  W6 running [sent before W1 was done]   W7 ✓
layer 2  W8 waits for W6
longest chain  W1 35m → W6 1h12m… → W8    elapsed 1h47m
ready  —
```

（CLI 的输出和其它 Swarm Out 命令一样是英文。没派的包的上游交回 answer / document 或在另一个 Brain 时，图下面多一行 `note  …`，§4.2。）

- 单独一单的 `dispatch` 不要求计划。~~不写计划的 `dispatch-many` 完全不变~~：已被 `docs/design/2026-11-30-runs-grouped-by-plan.md` §4.1 取代，`dispatch-many` 要标题，写一份计划，再把它的包一次批量派出；多单派发从此都有计划，skill 第 4 步照此写。
- 操作登记表加两行：`plan.write`（`POST /plans`，owner_agent）、`plan.view`（`GET /plans`，person、owner_agent；read）。包的派发走已有的 `task.spec`、`task.dispatch`（body 里带 `plan`），没有自己的路由；登记表的每一行都必须是一条真的路由（`tests/test_swarm_out_ops.py`），所以 r2 写的第三行 `plan.dispatch` 去掉了。两行都不在 `AGENT_LIMITED` 里（2026-12-29 去掉，`plan.finish` 也是）：计划归谁由路由定，agent 的会话取自它自己的调用方凭证，请求里写别的会话就是 403（`routers/swarm_out._session_of`），没有凭证的写请求是 401；gate 不管计划。

### 4.4 人处理了一单，派它的会话被叫醒一次（通用，A、B 都做）

- 今天：人在面板上通过、丢弃或停止一单，单子了结或停下；`actionable` 对已了结的单返回 False，没人被叫醒，下一条消息前的变化块才会说。
- 改：`actionable` 加一条：**这一单最近一条决定是人做的，而 owner 会话还没看过这个状态** → True。只在这时成立一次：会话被叫醒以后，变化块把这个状态记为已看过（今天的"已看过"记录，键还是 dispatch id，不加新键），之后不再叫醒。沿用今天的空闲规则、固定开头、`client_id` 去重和重叫醒上限，不新加开头文字。
- 这对计划正好够用：人通过了上游，会话被叫醒，变化块里那一单的后面跟着计划那一行（§4.5），agent 看到"W6 可派"。

### 4.5 变化块里的计划一行；lead run 的两处

- **变化块：** 列出的单子里只要有一单属于某份计划，就在它后面加计划一行："计划 <标题>：W6 可派；W8 等 W6"（只有 Host 字段：标题是本机 agent 写的）。这一行不需要单独的"已看过"记录：它跟着单子的变化出现。会话没被叫醒、也没有单子变化时，`plan show` 随时能看。
- **lead run 的计划加环检查**（§4.1）。
- **Swarm Run 卡用计划组件**（§4.6），替换今天"还没派"的平铺列表，子单派出去以后依赖线还在（已派的包标 `← W1`）。计划放在子单列表上面（和 Canvas Runs tab 里放在 Running 上面一致）。`swarm_run.view` 不再返回 `not_dispatched`，数据来自 `GET /plans?run=`。

### 4.6 人看到的：Canvas Runs tab 的计划一节

先读了 `s_frontend-design/data/design-judgment.md`。人在这里只判断两件事：**事情在往前走吗？有没有要我做的？** 所以这一节只回答"还剩什么、卡在哪"，不把每个包的字段铺成一墙格子。

- ~~位置：Running 上面，每份进行中的计划一块~~（已被 `docs/design/2026-11-30-runs-grouped-by-plan.md` §4.3 取代：计划不再单独一节，它的单在 Running 里按组显示）；全部完成后收进最近完成。
- 一块：一行标题（计划名 · N 个包 · 最长链已走多久），下面一层一行，每个包一个小标签（`W6 · 标题前几个字 · 状态点`）；等上游的写"等 W1"；"先于上游派出""上游后来关了"用一个小记号，悬停看说明。点已派的包打开今天的大卡片（`RunOverlay`），点没派的包看它的任务和验收。
- 只突出一样东西：有包等人时用今天的琥珀色规则（只有人的等待才算），否则是"下一步：W8 等 W6"或"可派：W7"，其余都是灰色。
- 已派的包在 Running / 最近完成里照旧有自己的卡片，计划一节不重复它们的详细状态。
- 数据：`GET /swarm-out/plans?session=<id>`（Swarm Run 卡用 `?run=<id>`）；层、状态、标记、最长链都由后端算好，前端只画。按计划的 owner 查（`owners.json`），不按 `dispatched_from`。
- 动手之前先出 HTML mock 给 XG 看。

**顺带发现、另做的一处：** 今天会话的 Runs tab 按 `dispatched_from` 过滤单子（`runsPoll.ts` `sessionScope`），被 `hand_over` / `adopt` 交到新会话的单子不出现在新会话的 tab 里。它和本设计无关，作为一个单独的小修复（按当前 owner 过滤）。

## 5. 状态（一个包，从计划看；全部是算出来的）

```mermaid
stateDiagram-v2
  [*] --> waiting: 有上游没完成
  [*] --> ready: 上游都完成（或没有上游）
  waiting --> ready: 上游都完成
  waiting --> upstream_closed: 有上游关了
  upstream_closed --> waiting: 改计划 / 上游重派
  ready --> sent: plan dispatch
  waiting --> sent: plan dispatch（标"先于上游派出"）
  sent --> done: 最新一单 accepted
  sent --> closed: 最新一单 closed
  closed --> sent: --again（新的一单，计入 3 次）
  done --> [*]
```

计划文件里只存计划本身和"派到一半"的标记；状态都从计划、派发记录和 Swarm Out 快照算。

## 6. 每个事实只有一个来源

| 事实 | 来源 | 谁写 | 谁读 |
|---|---|---|---|
| 会话计划 | `state/swarm-out/plans/<plan>.json` | daemon（`POST /plans`） | `/plans`、派发检查、变化块 |
| lead run 计划 | run 目录的 `children.json` | CLI（`child plan`，run 的锁） | 同上 |
| 计划归谁 | `owners.json`（键是计划 id；没有记录 = 写它的会话） | `hand_over`、`adopt`（`_OWNERS_LOCK`） | 所有归属检查、`/plans` |
| 哪个包派了哪一单 | 派发记录的 `plan` / `parent_run` 和 `wp` | 派单中心 | 状态、图 |
| 派到一半 | `<plan>.sent.json` / `children.sent.json` | daemon / CLI | 改写计划、派发 |
| 一单的状态 | `refresh_runs` 快照、`derive` 的 `stage` | 派单中心 | 包的状态 |
| 会话看过哪些变化 | `seen/<session>.json`（今天的，键是 dispatch id） | 变化块、`watch` | 叫醒 |

## 7. 失败和恢复

- **派发没答复（`maybe_sent`）：** 包留在"派到一半"里，不能改、不能重派，按 work id 核实后再说（和子单一样）。
- **daemon 重启：** 计划是文件，状态重新算。
- **会话被压缩或 self-healing：** 计划在 Host 上；单子一变，变化块就带出计划那一行；`plan show` 随时可看。
- **会话不在了：** 单子照今天的规则。没派的包不产生 Needs You（没有东西在等人）；人开新会话（`hand_over`）或别的会话接手（`adopt`）时，计划跟过去（§4.3）。
- **上游被丢弃或撤回：** 没派的下游变成"上游关了"，已派的标"上游后来关了"，下一次变化块和图里都看得到；怎么办由派单 agent 定。

## 8. 风险和局限

| 风险 | 怎么兜 | 剩下的 |
|---|---|---|
| 计划没人用（agent 照旧 `dispatch-many`） | skill 里一句话；`plan dispatch` 替它跑 `spec`，比手写带 revision 的 JSON 省事 | 用不用取决于模型；§11 先量 |
| 依赖写错或不遵守 | 不拦，但图上标"先于上游派出"，人和 agent 都看得到 | 判断质量取决于模型 |
| 下游拿不到上游的内容 | §4.2：只保证同仓库的 commits；其它情况输出里提醒 | 提醒不是保证 |
| 人处理后的叫醒多一轮 turn | 每个状态只叫醒一次；只在空闲时 | 和今天的叫醒一样 |

**局限：** 计划不跨会话合并；不支持"等任意一个上游"这种或的依赖。

## 9. 验证计划（最后跑的不变量）

| # | 不变量 | 测试 |
|---|---|---|
| P1 | 自依赖、环在写计划时被拒（会话计划和 `child plan` 都是），报出环上的包；合法的图通过 | `test_dispatch_plan.py`；`test_swarm_run_cli.py` 加一条（`child plan` 的测试在这个文件里） |
| P2 | 人在面板上通过 / 丢弃 / 停止一单后，空闲的 owner 会话被叫醒一次；同一状态不叫醒第二次；会话忙时不叫醒；agent 自己做的决定不触发 | `test_swarm_out_wake.py` 加 |
| P3 | 只带 `wp`、不带 `parent_run` 和 `plan` 的派发被拒；带 `plan` 时只有计划的 owner 能派，轮次 3 / 40 照算 | `test_swarm_out_plans.py`、`test_dispatch_plan.py` |
| P4 | 已派的包，冻结字段（含会话计划的 `brain`）不能改；派到一半改计划被拒 | `test_swarm_out_plans.py`（`child_cli` 的已有测试照旧） |
| P5 | 层、状态、"先于上游派出""上游后来关了"、最长链只从计划、派发记录和快照算 | `test_dispatch_plan.py` |
| P6 | `hand_over` 把旧会话的每份进行中计划交给新会话，单子全了结的计划也交；`adopt` 只在计划 owner 不在时带走计划 | `test_swarm_out_actor.py` 加 |
| P7 | 变化块里，属于某份计划的单子后面有计划一行，没有新的"已看过"键 | `test_swarm_out_follow.py` 加 |
| P8 | 不写计划的 `dispatch` / `dispatch-many` 行为不变；计划派发的行带 `plan`、`wp`，没满足依赖照样派出 | 已有的 Swarm Out 测试（受影响的文件）、`test_swarm_out_plans.py` |
| P9 | Canvas Runs tab 和 Swarm Run 卡用同一个计划组件；子单派出后依赖线还在；只有人的等待用琥珀色 | `planView.test.tsx` |

每条修法写先红后绿的测试，并做变异检查（`scripts.mutation_check`）。

## 10. 执行计划

| 部分 | 内容 | 等谁 | 在哪跑 | 审查 |
|---|---|---|---|---|
| B1 | §4.4 人处理后叫醒一次 | 无 | Hive | concurrency + state-machine |
| B2 | §4.1 的环检查进 `child_cli._clean_plan`；Swarm Run 卡的依赖线（先在 `RunList` 里给已派的子单保留 `after`） | 无 | Hive | correctness + ux |
| — | 下面只在选 A 时做 | | | |
| A1 | `core/dispatch_plan.py`：格式、校验、算出来的东西、轮次计数；`child_cli` / `swarm_run` 改成调它（含 B2 的环检查） | B2 | 本机或 Hive | correctness |
| A2 | 会话计划：`/plans` 路由、`owners.json` 归属、`DispatchBody.plan`、`dispatch_spec` 分支、`hand_over` / `adopt`、CLI、操作登记 | A1 | Hive | security + api-contract |
| A3 | 变化块里的计划一行 | A1 | Hive | concurrency |
| A4 | 计划组件的 HTML mock | 无 | 本机（XG 看） | XG |
| A5 | 前端：计划组件、放进 Canvas Runs tab，替换 B2 在 Swarm Run 卡上的临时做法 | A2 的路由形状、A4 通过 | 本机或 Hive | ux |
| A6 | `s_swarm-out` SKILL、BUILD / THINK.research 卡 | A2 | 本机 | skills-lint |
| C | Runs tab 按当前 owner 过滤（§4.6 顺带发现的） | 无 | 本机或 Hive | correctness |

B1、B2、C、A4 互不依赖，同时开始。A 作为一个 pipeline run（跨模块，改了派发记录的形状和公开命令），A1–A6 是它的任务；A2、A3 不改同一批文件，可以作为这个 run 的子单派到 Hive。B1、B2、C 各是一个小改动，native 做，审查按上表。

上一轮建议里的"pipeline：after 校验 + DAG 卡"已经并进这里（B2、A1、A5），不另起。

## 11. 先量的（不设阈值）

- 选 A 以后：有依赖的多单派发里，用计划的占多少；"先于上游派出"出现几次；人处理上游后，下游隔多久派出。
- B1 以后：人处理一单后的叫醒次数，以及叫醒后 agent 做了什么。

## 12. 已定和待定

**已定（本稿定的，XG 可以推翻）：** 依赖是提示，不拦；计划由 daemon 写，归属放在 `owners.json`；不为计划另做叫醒，靠 §4.4 的通用叫醒和变化块；计划一节放在 Running 上面；不论选 A 还是 B，B 先做。

**待定（XG）：** 选 A 还是 B。


## 14. r4：剩下的全部（2026-11-30）

r3 落地以后，用一份真实的会话计划走完整流程时，发现了下面这些还没做的事。按原因分成四组；每组写清楚它的读者、谁等谁、在哪跑、怎么证明做完了。

### 14.1 拆分入口：四处里还有两处没接到计划上

| 入口 | 现在 | 改成 |
|---|---|---|
| ① EVALUATE 的 `split.decision = separate` | `next_step._note_split_at_evaluate` 在 THINK 和 PLAN 的回复里给出 `split_advice`（几组需求 id）和一段文字"放弃这个 run，每组开一个"；开哪些、怎么派，全靠模型 | 同一处再给一份**计划草稿** `split_plan`（只在 Host 上给：`SWARMAI_MODE=hive` 时 Swarm Out 不可用，照旧在本机开 run）。每组一个包：`wp` = `P1…`；`title` = `P<n> · ` 加这组第一条需求的 story 开头；任务 = 一段固定的说明"只做这一组需求（R…）；其它组在别的 run 里做，不要动它们"，加这个 run 已有的 `understanding` 和 `clarifications`（人答过的不再问），加这组需求的全文（用已有的 `documents.render_requirements` 渲染，不另写）；验收 = 一句固定的话"任务里列出的 R… 的每一条验收都成立"（完整的验收行在任务里，验收字段不截断、不超过派发收的 2000 字）；`execution` = `pipeline:<这个 run 的 profile>`；`returns` = 这个 profile 落代码就是 `commits`，research 是 `document`；`brain` = run 的 project；`after` 留空，`next` 的文字说：按 `reason` 里写的依赖补上 `after`（`evaluate.md` 也允许"人要分开落地"的拆分，那种各组之间可能有依赖）。`evaluate.md` 写：有能用的 Hive 时 `plan write` 这份草稿、`plan dispatch` 全部包，**每个包都派出去以后**再放弃本 run；有包没派出去，本 run 不放弃，把没派出的那组留在本地做或照旧开本地 run，并在回复里说明；没有 Hive 时照旧在本机每组开一个 run |
| ② PLAN 的 `split_hint`（`split_groups()` 的分组） | 只在 `next` 里提示；到 BUILD 写子单计划时从头手写 `children.json` | `pipeline-v1 child plan --draft` 打印一份子单计划草稿：每组一个包，`wp` = `G1…`，`title` = 这组第一个任务的 `symbol` 和文件；任务 = 这组每个任务的 `file`、`symbol`、`change`、`creates_test_files`，它们引用的需求全文，以及 design 里引用这些需求的 `properties` / `failure_modes`；验收 = "这组任务的 `creates_test_files` 都在、都通过，任务里列出的需求验收都成立"；`base` = `["@worktree"]`，`execution` = `native`，`returns` = `commits`，`after` 为空。草稿的说明写明两件事：先在 worktree 里写好各组共用的契约（接口、桩、先红的测试）再派，`@worktree` 才有内容；各组互不依赖只是按声明的 `depends_on` 和共享文件算的，跨组用到同一个符号而没声明的，派之前合并或补 `after`。lead run 改完再 `child plan --file -`。`build.md` 第 1 步写这个命令（这张卡离 5000 字的上限只差 8 字，加的同时删掉同样多的字） |

两处的草稿都从已有的结构化文档确定性地生成，不调模型；写不写、怎么改、要不要补 `after`，是 agent 的事。两份草稿都写齐计划要的每个必填字段（`wp`、`title`、`task`、`acceptance`、`execution`、`returns`），原样写进计划能通过校验。

第三处：**会话写了计划、还没派出一单时，Canvas 里没有 Runs tab**（`CanvasRuns.tsx` 的 `CanvasRunsTab` 只看 `sessionRuns` 的 mark，mark 只数这个会话负责的单）。①的草稿会让"先写计划再派"更常见，所以改成：这个会话有进行中的计划时，Runs tab 也出现。"Runs tab 该不该在"的判断（按钮出不出现、`gone` 时退回 Artifacts）用同一个条件：有单子或有进行中的计划，否则只有计划的会话一打开就被退回。计划的数据给按钮和面板共用一份缓存（今天 `usePlans` 每个组件各有一份），不多发请求；tab 栏的计数不变，不给每个 tab 加请求。

### 14.2 Hive 交回以后落不顺

| 问题 | 证据 | 怎么做 |
|---|---|---|
| 生成文件过时：今天三单交回，`backend/generated/apps_index.json` 每次都和 main 冲突，都是手工绕开 | `so_3c5f1ed99b9f`、`so_4928c72cc7b4`、`so_9275646a3d06` 的 `return-land` 都 409 | W3 的结论（查 main 最近 200 个提交）：只有一个仓库的一个易变文件。`apps_index.json` 给每个 App 存一个 `package_release_digest`，是对 App 声明的每个源文件算的 sha256，所以改到其中任何一个文件它就过时；提交时没有东西重新生成它，rebase、merge 也保不住新鲜度。200 个提交里有 39 个之后它是过时的（10 段，共 213 分钟），10 个提交只是重新生成它，每次碰到它的 Hive 落地都冲突。W8 的修法：这个文件**不再提交**，在用它的地方生成（后端构建 `desktop/scripts/build-backend.sh`、Hive 包 `hive/release.sh`、从源码启动时 `generate_app_registry.py --index-only`），缺了就大声失败，不回退；另外四个生成文件照旧提交、照旧查新鲜度。`s_swarm-out` 第 5 步加一条对所有仓库成立的落地规则：交回不带生成文件，落地时保留 Host 的版本，在 Host 上用仓库自己的生成器重新生成，作为落地验收的一部分提交；`return-land` 里不跑生成器（它从 git 对象拼提交，验收前不让 Hive 写的东西在这里执行）；锁文件不算生成文件，照常带回。**原先提的产品级声明（由仓库声明哪些是生成文件、怎么重新生成）暂不做**：一个仓库的一个文件、而且这次已经去掉，撑不起一个产品机制；出现第二个仓库或第二类会和落地冲突的生成文件时再提 |
| 功能回放在 Hive 上跑不了（`not_run: runtime unavailable`） | 派单计划那一单的 REPORT：Chromium 加载不了 libnspr4 / libnss3，回放的 IMDS 网络规则没生效 | 两个原因（本机调查，代码已核对）。**缺库**：`hive/replay-host.sh` 的 `BROWSER_LIBRARIES` 今天才加上 `nss nspr`（`a3b99a555`，在本机 main，未发布）；EC2 Hive 下次更新会重跑这个脚本装上，Elastic Worker 的镜像在构建时装库，要用新包重建并推送镜像。两者**随发布解决**，发布由 XG 决定。**IMDS 规则**：Hive 上回放一律以回放用户运行，并要 `swarmai-replay-imds` 规则在（`feature_map/replay_user.py` `needs_replay_user`、`network_rule_loaded`）；Elastic Worker 的容器没有 systemd 和 root，所以那里的回放**按已记录的安全决定跳过**（`hive/agentcore/Dockerfile` 的注释：不管平台怎么发凭证，都不在没有这条规则时跑）。本设计**不放宽它**：回放用户还挡着回放代码碰人的数据，换成探测元数据服务的判断，探测一失败就会放开。W9 只补 CI 的缺口：发布时的冒烟在 Ubuntu 上先 `playwright install-deps`，从来没测 Amazon Linux 2023 的库列表；`hive/agentcore/build_image.sh` 没有启动检查。W9 在镜像构建里跑一次 `core.feature_map.runtime --launch`、在 Amazon Linux 2023 上按 `replay-host.sh image` 装库后冒烟，并确认发布流程会用新包重建、推送 Elastic 镜像（没有就补上）。这次的缺库会被这些检查挡住。**2026-12-28 更新**：没有 systemd 的机器（Elastic Workers、SSH 机器上的 Hive 容器）不再跳过：每次回放用 bubblewrap 在私有的网络、进程和文件视图里跑，元数据服务和人的数据在里面都不存在，先探测证明再运行（`2026-11-18-feature-map.md` §6.3）；EC2 Hive 照旧用回放用户 |
| `tests/test_hive_return.py` 本机超过 115 秒 | 2026-11-30 本机跑这个文件被 115 秒的上限打断 | W1 量出慢在哪，W2 改快、不减覆盖。**已在计划里** |

### 14.3 量：这个功能有没有用（§11 落地）

`"$SWARM_BACKEND_BIN" py -m scripts.plan_metrics [--days N]` 从派发记录、计划和 settle 记录算（只读，不存新东西；状态、"先于上游派出"、最长链都调 `dispatch_plan` 里已有的推导，不重算）：
- ~~有多单派发的会话里，用了计划的占多少~~：多单派发一律写计划以后这个比例接近 100%，没有意义，换成两个量（`docs/design/2026-11-30-runs-grouped-by-plan.md` §4.1）：有 `after` 边的计划占几成；包重派里用 `--again` 的占几成（对比丢弃后另派一单）；
- 计划里的包有多少"先于上游派出"、多少"上游后来关了"；
- 上游完成到下游派出的间隔（中位数和最大值）；
- 每份计划从第一单派出到最后一单完成的墙钟时间，和最长链的用时。

按代码定下的口径（`backend/scripts/plan_metrics.py`，r4.2；第一个量的新口径见 `docs/design/2026-11-30-runs-grouped-by-plan.md` §4.1 和该脚本的说明）：只读会话计划，lead run 的 `children.json` 是 pipeline 的，不算。间隔 = 一个包的上游全部完成（每个上游取它第一次被接受的时间，和 `derive` 判"先于上游派出"一样：上游后来重派，对之前派出的下游仍算完成；再取各上游里最晚的）到这个包在那之后派出的第一单；之后的纠正重派不算等待，"先于上游派出"的包、有上游的接受时间读不出的包都不计。墙钟：计划没完成时算到现在，一单没派的计划没有墙钟。`--days N` 只看最近 N 天派出的单，和这段时间里派过单（一单没派的：这段时间里写过）的计划。Swarm Out 快照只在 daemon 的内存里，命令拿不到，所以状态和时间都取 settle 记录：还在跑的单子在那里没有 `stage`，算作已派。

只是一个命令，不加界面、不设阈值（§11）。读者：REFLECT 时的 agent 和 XG。现在只有一份真实计划，数字先不说明什么，攒够了再看。

### 14.4 上线

前端只有重新构建、重装 App 以后才在界面上生效（2026-11-30 那次 build 只更新了 daemon，App 还是 10:29 的）。全部落地以后：本机 `cd desktop && npm run build:all`，再由 XG 重装、重开 App（重开 App 要他点头）。验收：Canvas 的 Runs tab 里看到 pl_b009c299 的图，和 `plan show` 打印的一致。

### 14.4a 撤掉的三项（2026-11-30，XG 同意）

W4（EVALUATE 拆开 → `split_plan` 草稿）、W5（`child plan --draft`）、W6（只有计划时也显示 Runs tab）撤掉，没有落地：
- **W4 服务的那条路没人走过：** 本机 54 个有需求文档的 pipeline run，24 个写了 `split`，没有一个选 `separate`（`Projects/*/.artifacts/runs/*/artifacts/requirements.json`）。
- **W5 的收益太小：** Swarm Run 一共只派过 5 次子单（`children.json` 的个数），手写 `children.json` 不是瓶颈。
- **W6 的理由依赖 W4：** "让先写计划再派更常见"不成立以后，只有计划、没有单子的会话很少见。

这是按"四个入口都要接上"去补齐，而没有先量真实用量（SOUL P9）。以后要重开，先用 `scripts.plan_metrics` 和上面的量法看用量有没有变。

### 14.5 执行计划（用会话计划 pl_b009c299 本身来跑）

| 包 | 内容 | 等谁 | 在哪 | 审查 |
|---|---|---|---|---|
| W1 | `test_hive_return.py` 慢在哪（文档） | — | Hive | — |
| W2 | 改快 | W1 | Hive | correctness |
| W3 | 生成文件为什么过时（文档） | — | Hive | — |
| W4 | ① EVALUATE 拆开 → `split_plan` 草稿；`evaluate.md`；`next` 的文字 | — | Hive | correctness + api-contract |
| W5 | ② `child plan --draft`；`build.md`；`_note_split` 的文字指向它 | W4（共用需求渲染和 `next_step.py`） | Hive | correctness |
| W6 | 有进行中的计划时 Runs tab 也出现；计划数据共用一份缓存 | — | Hive | ux |
| W7 | `scripts.plan_metrics` | — | Hive | correctness |
| W8 | 生成文件：按 W3 的结论修 | W3 | Hive | correctness + security（落地规则） |
| W9 | 镜像构建里的浏览器启动检查、Amazon Linux 2023 的库冒烟、发布时重建 Elastic 镜像 | — | Hive | operational |
| 上线 | build 前端、重装 App、对照 Runs tab | 全部 | 本机 + XG | — |

W4、W6、W7、W9 互不碰同一个文件，同时派；W5 和 W4 都要改 `next_step.py`、都要渲染需求，所以 W5 等 W4 落地。

**最后跑的不变量：** EVALUATE 选 separate 时 `next` 里有 `split_plan`，草稿原样 `plan write` 能通过校验；`child plan --draft` 的草稿原样 `child plan --file -` 能通过；有计划没单子的会话，Canvas 有 Runs tab；`plan_metrics` 在真实数据上算出 pl_b009c299 的数字；Hive 交回时生成文件不再冲突；发布后 EC2 Hive 上功能回放不再是 `runtime unavailable`（Elastic Worker 上照旧按安全决定跳过）；镜像构建时浏览器启动检查在跑；`test_hive_return.py` 本机 90 秒内跑完。

## 13. 修订记录

- r1（2026-11-30）：初稿。
- r2（2026-11-30）：零上下文前提审查的 13 条发现，按原因合并改完：
  ① 前提（审查：证据只说明会话常派多单，没证明出过依赖问题；已证实的空当只有"人处理后没人醒"）→ §1 写清证据到哪为止，新增 §2 方案 A / B，B 先做。
  ② 硬拦依赖挡不住什么（`after` 可改、可以不用计划）→ 改成提示加算出来的"先于上游派出"，去掉 `--ignore-after`。
  ③ 计划专用的叫醒和 Needs You 前后矛盾，"已看过"的键会被 `mark_seen(keep=…)` 清掉 → 去掉计划专用叫醒，改为通用的"人处理后叫醒一次"（§4.4）加跟着单子出现的计划一行（§4.5）。
  ④ 归属：`hand_over` 跳过已了结的单，`adopt` 一单一单地移，CLI 的文件锁和 daemon 的 `_OWNERS_LOCK` 不是一把 → 计划由 daemon 写、归属进 `owners.json`，`hand_over` 按计划移动（§4.3）。
  ⑤ 下游拿不到 answer / document 上游的内容，跨 Brain 也拿不到 → 只保证同仓库的 commits，其它情况写进输出提醒（§4.2）。
  ⑥ 改正对代码的说法：`_send_one` 是逐单 `/dispatch`，不是 `/dispatch/batch`；只带 `wp` 会被 `dispatch_spec` 当成子单拒绝，要加 `plan` 分支；"落到本机 main"改成"落到主 checkout 当前所在的分支"；子单的 `handled` 不保证上游已铺进 worktree；环检查对 lead run 是行为变化；会话计划的冻结字段加 `brain`；会话数改成 24 / 21；不新加叫醒开头。
  ⑦ 新加"上游后来关了"标记（被撤回的上游）。
  ⑧ 顺带发现：Runs tab 按 `dispatched_from` 过滤，接手的单子不出现 → 单列为 C。
- r3（2026-11-30）：XG 选了 A，A1–A6 和 B2 在一个 pipeline run 里实现。对照代码改正的地方：
  ① 操作登记表只加两行（`plan.write`、`plan.view`）：包的派发走 `task.spec` / `task.dispatch`，登记表的每一行必须是一条真路由（§4.3）。
  ② "派到一半"由 daemon 在 `dispatch_spec` 的计划检查里写，派发明确被拒才去掉（§4.3）；计划检查还核对派发带的字段和计划里的包一致（§4.1）。
  ③ 完成 / 关闭的判断和时间从哪来写明：快照的 `stage`，没有就看 settle 记录（§4.1 表）。
  ④ 文字图是英文（CLI 的输出语言），格式按实现改（§4.3）。
  ⑤ Swarm Run 卡的计划放在子单列表上面，`swarm_run.view` 去掉 `not_dispatched`（§4.5）；B2 的"先在 `RunList` 里给已派子单保留 `after`"这一临时步骤不需要了：A5 在同一个改动里直接换成计划组件。
  ⑥ P1、P3、P4 的测试文件按实际位置改（§9）。
  ⑦ 计数挪进 `dispatch_plan.reserve` 后，原来测 `swarm_run._INFLIGHT` / `_DISPATCH_LOCK` 的测试改指 `dispatch_plan`（不然它们在测一个没人读的名字）。
  ⑧ 审查后：~~`plan.write` / `plan.view` 进 `AGENT_LIMITED`（只走 CLI）~~（2026-12-29 去掉，见 §4.3）；"派到一半"在除 `SwarmOutMaybeSent` 以外的任何结束后都按"派发记录里有没有这一行"决定去留；"先于上游派出"按派出时上游的每一单判断；包的字段长度和一单派发能带的一样（写计划时就拒）。
- r4（2026-11-30）：§14，剩下的全部：EVALUATE 拆开和 PLAN 分组生成计划草稿、有计划没单子时也有 Runs tab、Hive 交回的生成文件和功能回放、`test_hive_return.py` 提速、`plan_metrics`、前端上线；用 pl_b009c299 执行。
- r4.2（2026-11-30）：W7 实现 `scripts.plan_metrics` 时把 §14.3 四个量的口径按代码写明（会话怎么分组、间隔从哪到哪、墙钟、`--days`、为什么只读 settle 记录）。
- r4.1（2026-11-30）：§14 经一次零上下文审查，按原因合并改完：Elastic Worker 不放宽回放隔离（去掉 W9/W10 的“沿用桌面判断”，只补 CI 检查）；`split_plan` 每组只做自己的需求、带上已有的理解和人答过的澄清、验收写成一句、`after` 按 `reason` 补、只在 Host 给、全部派出后才放弃本 run；`child plan --draft` 带上测试文件、相关的性质和失败模式，说明先写契约；两份草稿写齐必填字段；Runs tab 的出现和退回用同一个条件、计划数据共用缓存；生成文件的声明只从 Host 的分支读；W5 等 W4。另修了一个已落地的 bug：计划收的验收比派发收的长（4000 对 2000），改成一致并用测试锁住。
- r4.2（2026-11-30）：§14.2 生成文件一行按 W3 的结论改写：`apps_index.json` 不再提交、在用它的地方生成，落地规则写进 `s_swarm-out`；产品级的生成文件声明暂不做。
- r4.3（2026-11-30）：撤掉 W4、W5、W6（§14.4a，附用量数字）；W1–W3、W7–W9 落地，W8 按 W3 的结论改为不提交 `apps_index.json`（不做产品级的生成文件声明）。
