---
title: 计划 DAG 在对话里 — 一份派单计划在对话里是一张会动的图
created: 2026-11-30
updated: 2026-12-28
project: SwarmAI
status: r2 design（r1 经一轮零上下文审查：代码引用 + 前提 + design-judgment，发现已在 r2 按原因改完，§10；mock r2 做过几何校验，§6.3）
tags: [swarm-out, plan, chat, card, ui]
related:
  - docs/design/2026-11-30-session-dispatch-plan.md（派单计划：本设计画的就是它；它 §4.3 "agent 把文字图原样贴进回复"由本设计取代）
  - docs/design/2026-11-30-runs-grouped-by-plan.md（Runs 按计划分组：它收起时的按层小图和 Swarm Run 卡里的计划由本设计的画图组件取代；它 §6 "画不出菱形依赖"正是本设计要解决的）
  - docs/design/2026-10-30-swarm-out-dispatch-card.md（派发卡：本设计的卡框沿用它）
  - docs/design/2026-10-31-swarm-run.md §5.9（Swarm Run 卡：一张卡代表一组单的先例）
  - docs/design/2026-11-30-plan-dag-in-chat-mock.html（本设计的 mock r2）
---

# 计划 DAG 在对话里

> **2026-12-28 起，画法由 `docs/design/2026-12-28-swarm-out-and-settings.md`（"The plan card in a chat"）取代**：
> 卡里是共享的编号清单（`components/swarm-out/list`），不再画图，`PlanGraph` 和 `planLayout` 已删除。
> 本文仍然有效的是后端的卡块、`?plan=` 接口和共享的计划轮询（§4.1、§4.2）。

## 0. 一句话

agent 把几单作为一份计划派到 Hive 时（`dispatch-many`，或 `plan write` + `plan dispatch`），对话里出现**一张计划卡**，由后端按计划记录和派发记录画出，不用模型写的文字。卡里是一张真的 DAG：每个包是一个节点，`after` 是一条边，节点上是它此刻的状态，等你的那个包是卡上唯一的琥珀色（另有一个罕见的例外："不确定派出去没有"，和派发卡一样，§4.3）。这张卡替换掉今天的两样东西：每单一张的派发卡，和 agent 贴进回复里的文字图。Canvas Runs 里收起的组、Swarm Run 卡里的计划，也换成同一个画图组件。

## 1. 为什么要做

XG 2026-11-30 的原话：「拆任务的DAG 为什么不是visualized 的显示 … 我要的是一个visualized display」。

| 观察（本任务里读的） | 出处 |
|---|---|
| 计划在对话里只能是一段文字图：CLI 打印 `layer 0  W1 sent   W2 sent / longest chain … / ready —`，skill 要 agent 原样贴进回复 | `backend/core/dispatch_plan.py:383-406` `render_text`；`backend/skills/s_swarm-out/SKILL.md:253-254` |
| 贴进去的是模型输出的文本：不会更新，可能漏贴、截断、改写；派出以后的状态变化它看不到 | 同上；`backend/scripts/swarm_out.py:309-312`、`:463-467`（CLI 先打印 JSON，再打印图） |
| 同时每一单还各有一张派发卡，N 单就是 N 张，看不出谁等谁 | `backend/core/swarm_out_card.py:235-249` `cards_of_claimed`（每个派发 id 一张）；`backend/core/swarm_out_dispatch_index.py:117-123`（只有 Swarm Run 的子单合成一张） |
| 唯一的分组视图在 Canvas Runs，它收起时用的 `PlanLayers` 是按层排的文字胶囊，依赖写成"← W1" | `desktop/src/components/swarm-out/RunGroup.tsx:226-232`；`desktop/src/components/swarm-out/PlanView.tsx:132-153` |
| 上一份设计删掉了组头的一行依赖图，理由是"画不出菱形依赖" | `docs/design/2026-11-30-runs-grouped-by-plan.md:151` |
| 已记下的缺口：会话还没派出任何一单时，界面上看不到它的计划 | Brain SwarmAI `IMPROVEMENT.md:8539`（§ What to Watch For，`c0dd4a89`） |
| 先例：Swarm Run 的所有子单在 lead run 的对话里只画**一张**卡，块里只存 id，卡自己去读实时状态 | `backend/core/swarm_run_card.py:73-86`；`desktop/src/pages/chat/components/SwarmRunCard.tsx:52-121` |

**它该不该存在（P9）。** 它服务的是在对话里派单、又想一眼看懂"拆成了什么、卡在哪"的人。今天同一件事有三种表示：贴进来的文字图、N 张派发卡、Canvas 里的按层胶囊，没有一种是图。本设计之后只剩一种画法、三处复用，另外两种删掉：多单计划不再出派发卡，skill 不再要求贴图，`PlanLayers` 删除。这是用一种表示替换三种，不是在旁边再加第四种。

## 2. 方案和取舍

| | A（选定）后端画一张计划卡，替换 N 张派发卡和贴图 | B 保留派发卡，把贴进来的文字图渲染成图（mermaid 之类） | C 对话里放一行链接，图只在 Canvas Runs 里画 |
|---|---|---|---|
| 数据从哪来 | 计划记录 + 派发记录（id），实时轮询 | 模型贴的文字 | 计划记录 |
| 会不会过时 | 不会：卡只存 id，状态每次重读 | 会：贴的是那一刻的快照 | 不会 |
| 对不对得上 | 对得上：和 Swarm Out 面板同一个来源 | 模型可能贴错或漏贴，渲染器还要解析英文文字格式 | 对得上 |
| 人在哪看 | 对话里，派单那一刻 | 对话里 | 多点一次，离开对话 |
| 删掉什么 | N 张派发卡、贴图、`PlanLayers` | 什么都不删，还多一个解析器 | 不删贴图 |
| 风险 | 新的块类型和一个查询参数（读者和写者见 §4.10） | 解析模型文字，违反"卡来自记录，不来自模型文字"（`swarm_out_card.py:4-10`） | 不是 XG 要的，他问的就是对话里 |

从 SIMPLICITY / DELETION 看，A 最好：一种画法替换三种表示，走的是 Swarm Run 卡已经验证过的那条路（块只存 id，卡自己读）。B 违背派发卡的根本原则。C 回答不了"为什么对话里不是图"。

## 3. 目标和非目标

**目标**
- G1 一次命令派出（或写好）一份计划的几个包，对话里在那次 Bash 结果的位置出现**一张**计划卡，不再出这几单的派发卡；计划读不到时退回今天的派发卡，不会什么都没有。
- G2 卡里的图：节点 = 包（包号 + 标题），边 = `after`，节点状态实时更新；等你的包是唯一突出的地方。
- G3 2 到 20 个包都读得懂：节点不重叠，图不换行（换行会让边穿过节点），窄栏里自动降级成只显示包号。
- G4 点已派出的节点打开它的大卡（今天的 RunOverlay）；点还没派的节点，在原地展开它的任务和验收。
- G5 同一个画图组件用在三处：对话里的计划卡、Canvas Runs 收起的组、Swarm Run 卡里的计划。
- G6 skill 第 4 步不再让 agent 贴文字图。

**非目标**
- 不改单独一次 `dispatch` 的派发卡（不在计划里的单照旧）。
- 卡上不能派单、重派、停止：派单是 agent 的事（skill："Nothing on the way waits for the person"），这些操作在大卡里。
- 不改 `render_text`：CLI 照样打印文字图给 agent 自己看，频道里的卡也用它（§4.1）。
- `plan show` 不画卡：它是 agent 查状态用的，一轮里常跑好几次。
- 整份计划在写入之前就被拒时（`dispatch-many` 的整份校验，`swarm_out.py:279-299`），今天没有卡，这次也不加：还没有计划可画，agent 照 skill 说明原因。
- 不做拖拽、缩放、平移：最多 20 个节点，靠宽度自适应、最后横向滚动兜底（§4.4）。

## 4. 设计

### 4.1 卡什么时候画、由谁画（后端）

新块类型 `swarm_out_plan`，由新模块 `backend/core/swarm_out_plan_card.py` 生成。它和派发卡一样，在 Bash 结果之后由 `streaming_orchestrator._bash_card_events`（`backend/core/streaming_orchestrator.py:510-558`）产出，单独作为一条 assistant 行持久化。块里只存 id 和这一次命令做了什么，状态全部实时读：

```jsonc
{
  "type": "swarm_out_plan",
  "cardId": "pc_5d1e0a9c3b72",          // 后端分配：区的 key 和去重都用它，不用内容下标
  "planId": "pl_b009c299",
  "title": "信任边界 r6",                // 画卡时计划的标题：计划读不到时兜底用
  "did": "sent",                        // sent / wrote / rewrote / unsure：这一次命令做了什么
  "sent": [{"wp": "W9", "dispatchId": "so_…", "attempt": 2}],     // 这一次派出的，按派发顺序；attempt 是画卡时数出来的第几次
  "notSent": [{"wp": "W2", "detail": "…", "maybeSent": false}],   // 这一次要派却没派出去的（只有直接调用 CLI 时才知道）
  "dirty": [{"wp": "W4", "count": 2}],  // 本机有几个没提交的文件没带过去（今天派发卡 ⚠ 那一行）
  "compact": false,                     // 这一轮里这份计划已经有一张卡了：这张只画标题栏
  "at": "2026-11-30T15:20:04+08:00",
  "text": "plan pl_b009c299 · 信任边界 r6 · 5 packages\nlayer 0 …"  // 频道回复用
}
```

**两条路，和派发卡一样：**

1. **直接调用 CLI**：`scripts.swarm_out plan write|dispatch` 或 `dispatch-many`；heredoc 正文里的文字不算，复用 `swarm_out_card._without_heredoc_bodies`（`swarm_out_card.py:64-76`）。
   - **计划 id 取自 CLI 自己打印的内容**，按顺序找：JSON 头里的 `"plan"`（`dispatch-many`、`plan dispatch`，`swarm_out.py:309`、`:463`）；第一条匹配 `^plan (pl_[0-9a-f]{8}) · ` 的行（`plan write` 只打印文字图，`dispatch_plan.py:389-390`）；stderr 里 `plan pl_… written`（`dispatch-many` 在发批之前打印，`swarm_out.py:301-303`）；命令行里的 `--plan`。都找不到，就不走这条路，第 2 条路照常处理窗口里写出的行。
   - **派出的包取自记录，不取自文字**：JSON 里 `ok` 为真的一项，它的 `dispatch_id` 必须在派发记录里，这一行的 `plan` 要等于这份计划，`dispatched_from` 要是本会话。三条都满足的才进 `sent`，并且逐个 `swarm_out_dispatch_index.mark(sid, dispatch_id)`：已经被别的调用画过的（两次 Bash 调用的窗口重叠时），就从这张卡里去掉。这和今天直接派发路径的去重方式一样（`streaming_orchestrator.py:545-547`）。`ok` 为假的一项进 `notSent`，带上它的 `detail` 和 `maybe_sent`。
   - **`plan write`**（没有派发行）要多查一条：`swarm_out_plans.load(id)` 读得到（`backend/core/swarm_out_plans.py:94-100`），并且 `owner(doc)` 是本会话（`:111-117`）。不满足就不画。带 `--plan` 时 `did` 是 `rewrote`，不带是 `wrote`。
   - **没有 JSON，但找到了 id**（调用被 Bash 超时打断、放到后台、输出被 `| tail` 截掉）：`did` 是 `unsure`，`sent` 是窗口里已经写出的这份计划的行。这对应派发卡今天的"不确定"卡（`swarm_out_card.py:264-273`）。
   - **画卡的条件**：有新派出的包、有 `notSent`、`did` 是 `wrote` / `rewrote` / `unsure`，满足任一就画。画完以后，按计划认领这次调用窗口里剩下的、这份计划的行（`claim(..., plan=id)`，和今天"不确定"卡按标题认领是同一个机制，`streaming_orchestrator.py:550-551`），所以第 2 条路不会再画一张。
2. **任何别的命令**（包装脚本、循环）。索引在认领这次调用窗口里的行时，带 `plan` 的行不再放进 `dispatch_ids`，而是按计划归在一起，每份计划返回一次 `(plan_id, since, [(wp, dispatch_id), …])`（`swarm_out_dispatch_index.py:90-124`）。卡由 `swarm_out_plan_card.card_of_plan` 画。这里**不查 owner**：这些行的 `dispatched_from` 已经证明是本会话派的；计划在派出途中被移交（`swarm_out_plans.py:653-692`），也不该让这几单没有卡。Swarm Run 子单的处理不变：它们只带 `parent_run`，不带 `plan`（`backend/core/swarm_out.py:1591-1594`）。

**计划读不到时退回派发卡**（两条路都一样）：已认领的行如果 `load(plan_id)` 失败（文件坏了、被删了），就照今天的办法，每行画一张派发卡（`from_row`，`swarm_out_card.py:300-328`）。这样不会因为加了计划卡，反而什么都看不到。

**一次调用一张卡，不是一份计划只一张。** Swarm Run 卡只在第一批子单派出时画一次（`swarm_run_card.py:73-86`），因为 lead run 的对话没人看。人的对话不一样：`plan dispatch W3` 可能在几十条消息以后，人要在"W3 派出去了"这句话旁边看到图。历史里的几张卡读的是同一份实时状态，所以永远一致；每张卡的标题栏说的是它那一次命令做了什么。

**同一轮里同一份计划只画一张完整的图**：常见的流程是一轮里先 `plan write`、再 `plan dispatch W1 W2`，直接画两张一模一样的图，违反 design-judgment 第 2 条。这一轮里同一份计划的第二张卡写成 `compact: true`，只画标题栏（例外行有就带上），图看上面那张。是否 compact 由后端按轮次记住：`_turn_carry` 里放一个集合（`streaming_orchestrator.py:260-277`，每轮重置）。这样已经显示的卡不会变形或折叠，区列表只会增长（Surface 6 不变量 10）。

**`text`（频道用）不读快照**：`render_text(derive(packages, 这份计划的行, facts={}))`。派发记录在画卡时已经读过一次，`derive` 是纯函数（`dispatch_plan.py:232-337`），所以不读快照、不读结算记录、不读 owners，也不调 `swarm_out_plans.view`。代价是文字图里已派出的包只写 "sent"，不写阶段。频道回复本来就只说那一刻，这够用。

**块不是对话内容**：加进 `context_injector._TOOL_ONLY_TYPES`（`backend/core/context_injector.py:46-51`），和 `swarm_out_dispatch`、`swarm_run` 一样不回灌给模型。

**频道**（`backend/channels/gateway.py:2004-2014` `take_card`）：私聊附 `text` 全文；群里只附第一行和 "Progress: Swarm Out in SwarmAI"，不把每个包的标题发给群里所有人。这和 `swarm_out_card.channel_text`（`swarm_out_card.py:368-376`）的规则一样。`compact` 的卡在频道里只附第一行。

### 4.2 卡读什么、怎么更新（数据）

| 卡上的东西 | 来源 | 多久读一次 |
|---|---|---|
| 图的结构：包、层、`after`、标题、每个包派了几次 | `GET /swarm-out/plans?plan=<id>`（新参数），原样返回 `swarm_out_plans.view`（`swarm_out_plans.py:337-351`） | 共享的计划 store，每 `PLANS_POLL_MS`（15 s，`PlanView.tsx:33`） |
| 没派的包：可以派 / 等 X / 上游关了 | 同上（`dispatch_plan.derive` 算出的 `state`、`waits_for`、`closed_upstream`，`dispatch_plan.py:292-296`） | 同上 |
| 派出的包：阶段 | 它最新那单在 runs 共享轮询里的行（`runsPoll.ts:101-110`），按 §4.5 的表上色、配字 | 30 s（`runsPoll.ts:33`），所有读者共用一个请求 |
| 等你 | `waitsOnPerson(row)`（`desktop/src/components/swarm-out/runReview.ts:150-157`），全应用只此一处判断 | 同上 |
| 时间、"先于上游派出"的记号 | 计划视图的 `seconds`、`early` / `closed_later` | 15 s |

- **新查询参数 `?plan=`**（`backend/routers/swarm_out.py:713-740`）：和 `session` / `run` / `scope` 四选一。`swarm_out_plans.valid_id` 不通过返回 400，读不到返回 `{"plans": []}`，仍然要求 `_require_desktop()`。不复用 `?session=` 有两个原因：计划被移交以后（`swarm_out_plans.py:653-692`），原会话用 `?session=` 查不到它；完成超过 3 天的计划会被 `_shown` 滤掉（`:418-424`），历史里的旧卡会变空白。按 id 查，这两种情况都还在。
- **共享的计划 store**：把 `runsPoll.ts` 的 `sharedPoll`（`:52-99`）导出，并加一个间隔参数（今天写死了 `POLL_MS`，`:81`），再按计划 id 建 store（`usePlanView(planId)`）。同一份计划的所有卡（历史里的几张、两个 tab）共用一个请求。
- **什么时候停止轮询**：只要还有一个包处在"已派出、没结束"（`state` 为 `sent`），就继续轮询；否则只在订阅时读一次（新挂载的卡按 `FRESH_MS` 规则重读，`runsPoll.ts:34-35`、`:82-84`），然后停下。只等"全部完成"是不够的：有包关掉的计划永远不会 `done`，它的卡会一直轮询下去。要点：agent 之后再派这份计划时，会画出一张新卡，新卡挂载就会触发重读，同一个 store 里的旧卡也就跟着更新了。
- **代价**：每个 `?plan=` 请求和今天的 `?session=` 一样，会读一遍派发记录和快照。只有页面上挂着这份计划、并且它有单在跑时，才会每 15 s 一次。
- **两个来源不一致时，以派发行为准**：计划视图还写着"已派出"，runs 行已经是"已通过"，节点就按 runs 行显示（它更新得更勤）。runs 行还没列出时（刚派出那一刻），按计划视图的 `state` 显示。
- **轮询不改节点位置**：节点位置只由结构（包号、层、`after`）和宽度决定；轮询只改颜色和文字，节点不会跳动（Surface 6 不变量 10）。

### 4.3 卡的样子（前端，mock 情形 1–4）

先按 design-judgment 定这张卡要回答的决定，再排版。三个决定是：**有没有要我做的？在往前走吗？卡在哪？** 每一单的 Hive、Brain、仓库、验收不改变这三个决定，所以都放进点开后的大卡里，卡上不列。

框沿用 DispatchCard 的 BOX / BAR（`DispatchCard.tsx:117-123`），从上到下五个区：

1. **标题栏**（BAR，`DispatchCard.tsx:186-191`）：说这一次命令做了什么，右边是时间。整张卡只有这里说"这一次"，其余部分都是计划现在的样子。

   | 情形 | 文字 | 色调 |
   |---|---|---|
   | `sent`，全部派出 | ✓ 已派出 W1、W2 到 Hive | ok |
   | `sent`，其中有重派（`attempt` > 1） | ↻ 重新派出 W9 · 第 2 次 | ok |
   | `sent`，有 `notSent` | ✓ 已派出 W1 · ✕ W2 没派出去 | ok + error |
   | `unsure`，或 `notSent` 里有 `maybeSent` | ? 不确定派出去没有：W3 | attention（和派发卡的"不确定"一样，`DispatchCard.tsx:163`） |
   | `wrote` / `rewrote` | ✓ 计划已写好 · 还没派 / ✓ 计划已改写 | ok |
   | 一单都没派出去 | ✕ 没派出去：W1、W2 | error |

   4 个以上写成区间（"W9–W14"），和 RunGroup 的 `rangeOf` 一样（`RunGroup.tsx:204`）。`compact` 的卡只有这一栏，末尾加一句浅色的"· 计划图在上面"。
2. **标题区**：计划标题（15px，和派发卡标题一样，`DispatchCard.tsx:205`），后面浅色写"5 个包 · 最长链 1h12m"（沿用 `swarmOut.plan.meta`、`longest`）。下一行是 `planVerdict`（`PlanView.tsx:87-97`）给出的那一句：等你时琥珀色、加粗；"全部完成"和"所有包都已派出"用浅色；其余用正常字色。不另写计数或进度，图本身就是进度。
3. **图**（§4.4）。点开一个没派的包时，图下面展开它的任务和验收，样子和 PlanView 的 detail 一样（`PlanView.tsx:191-198`）。
4. **例外行**（有才出现，浅色）：`⚠ W4：本机有 2 个文件没提交，没有带过去`。只保留今天派发卡上影响人判断的这一行（`DispatchCard.tsx:248-252`），但用浅色字，不用琥珀色：这件事不需要人现在做什么。
5. **底栏**（`DispatchCard.tsx:262-299`）：左边是 `计划 pl_…`（等宽字），右边两个 btn-sm btn-secondary。"⬡ 在 Canvas 查看"只在这个会话还负责这份计划时出现（`plan.owner === sessionId`），只读预览里也不出现，规则同 `DispatchCard.tsx:273-277`。另一个是"在 Swarm Out 里看"。

**按 design-judgment 的 6 条检查：**
1. 每个元素对应一个决定：标题栏 →"这一次成没成"，那一句 →"现在要谁做什么"，图 →"卡在哪"，例外行 →"有没有东西没带过去"。
2. 不重复：没有图例（颜色就是 Swarm Out 面板的颜色，状态字写在节点上）；没有"3/5 完成"这种计数；最长链只出现一次；同一轮里同一份计划只画一张图（§4.1 `compact`）。
3. 没有装饰：节点不加底色、不加边框、不加阴影、不加图标，只有点和字，悬停时才有浅底色。在跑的点是静止的，不呼吸（和 RunGroup 一样：看板整天开着，要安静）。只有两种框是带数据的：还没派的包是虚线框（RunGroup 的 Ghost），等你的包有琥珀描边。这样就不会框里套框，也不会变成一面方块墙。
4. 只有一处突出：等你的包有琥珀描边，那一句是琥珀色。另外只有一种罕见情况用琥珀："不确定派出去没有"（标题栏，以及那个节点的空心圈），这和派发卡一致：重派之前要先去看一眼。"先于上游派出"的 `!`、例外行都用浅色。PlanView 和 RunGroup 今天把 `!` 标成琥珀色（`PlanView.tsx:126`、`RunGroup.tsx:84`），在图里改成浅色，因为它不用人做什么。完成的包只有点是绿色，状态字是浅色。tone.ts 的规则是"点和状态字上色"，这里更严：一张图里有 12 个绿字，就什么都不突出了。红色只给关掉、停掉的包，和被它们卡住的下游。
5. "和什么比"：每个节点右下角是它用了多久，最长链写在标题后面，都不放大。
6. 间距只有两档：文字区内 ≤ 6px，区与区之间 18px。图里的行距是 26px，那段空间里画的是边，属于图的几何，不是用空白来分组；网格带的间距是 10px（§4.4）。按文字区来比，max(区内) 6 < min(区间) 18。

**主题**：只用 `--color-*` 变量和 tone.ts 的 `TONE_VAR`，浅色、深色、强调色（`index.css:319-322`）都会跟着变。边用 `--color-text-muted`：按 WCAG 公式算，它对卡片底色的对比度深色 4.42、浅色 4.76，超过 1.4.11 对必要图形要求的 3:1。`--color-border` 只有 1.19 / 1.31，`--color-text-dim` 只有 2.47 / 2.56，都不够。

### 4.4 图怎么画（`PlanGraph` + `planLayout`）

拆成一个纯函数 `desktop/src/components/swarm-out/planLayout.ts`（不依赖 React，可以直接测）和一个组件 `PlanGraph.tsx`。mock 里的 `planLayout` 就是这个算法，可以直接跑。

1. **分两部分**：至少有一条边的包（有 `after`，或者有别的包等它）进图；一条边都没有的包放进图下方一个网格带，每行最多 5 个，间距 10px。`dispatch-many` 的包多半是后一种，所以 2 到 20 个互不等待的包不会挤成一行。只有一个包的计划就是一个节点。
2. **行 = 后端算的层**（`dispatch_plan.layers`，`dispatch_plan.py:190-207`），从上往下排，和 CLI 文字图、今天 PlanLayers 一样"第 0 层在最上面"。前端不重算依赖，只用 `layer`。
3. **跨层的边**：一条边每跨过一层，就在那一层里占一个 14px 的空位，从空位中间竖直穿过去，不会压在别的节点上（mock 情形 3 的 W3→W12）。
4. **同一行里的顺序**：先按计划里的顺序排，再做 4 轮重心排序（往下一轮看上游的平均位置，往上一轮看下游的平均位置），一样时按计划顺序。同样的输入永远得到同样的图。
5. **宽度**：整张图用一个统一的节点宽度，由最宽的那一行决定：`clamp((可用宽 − 空位 − 间距) / 节点数, 64, 196)`。宽度 ≥ 100px 时，节点有两行：点 + 包号 + 标题；状态字 + 时间，高 46px。宽度 < 100px 时只剩点 + 包号 + 一个状态字形（完成 ✓、关了 –；还没派的是空心圈，等你的是琥珀描边），高 30px，这样不只靠颜色区分（WCAG 1.4.1）。标题和状态字放进悬停提示和 `aria-label`。宽度用 ResizeObserver 量，一帧最多重算一次。Canvas 打开、对话栏变窄时，图跟着变窄。
6. **再窄也不换行**：换行会让边穿过别的节点。宽度降到 64px 还放不下时（一层超过 10 个，只有"一个包扇出给 19 个"这种计划才会这样），图在卡里横向滚动。
7. **边**：从上游节点的底边画三次贝塞尔曲线到下游节点的顶边。几条边进出同一个节点时，按另一端的横坐标沿边错开。上游已完成的边是 1px 实线，还没完成的是 3/3 虚线；颜色都是 `--color-text-muted`。不加箭头：层是单调往下的，方向已经清楚。悬停一个节点时，它所有的边会加粗。
8. **很长的链**：图超过 6 行时，开头那些全部完成的层收成一行（"✓ 第 0–3 层 9 个包完成 · 展开"），从这些层出来的边不画，因为上游都完成了，已经不约束谁。**收不收只在卡挂载时决定一次**，之后只有点"展开 / 收起"才会变，轮询不会让节点跳动。这对应 RunGroup "做完的超过 2 个收成一行"（`RunGroup.tsx:157-177`）。
9. **无障碍**：图是 `role="group"`，`aria-label` 是计划名。节点是 `<button>`，Tab 顺序按行从上到下、行内从左到右；`aria-label` 例如"W3 权限重启后的回归测试，等 W2"。

量过的布局结果（mock 在 jsdom 里跑，§6.3）：12 个包在 940px 下节点宽 178px，显示标题；同一份计划在 420px 下节点宽 74px，只显示包号。20 个包（最宽一层 8 个）在 940px 下节点宽 107px，仍显示标题；在 620px 下只显示包号。所有情形都没有节点重叠或越界，路径里没有 NaN。

### 4.5 节点的状态（一张表覆盖所有阶段）

阶段来自后端（`core/swarm_out_settle`，前端 `stage.ts:24-49`）。表里标"（偏离）"的格子和 `STAGE_TONE_KIND`（`stage.ts:48-49`）不同，理由写在表后。

| 包 | 点 | 状态字（色） | 框 | 点击 |
|---|---|---|---|---|
| 派出 · `running` | busy | 运行中 · 18m；重派过的加"· 第 2 次"（`swarmOut.group.attempt`） | 无 | 打开大卡 |
| 派出 · `waitsOnPerson` 为真（任何阶段） | attention | `stageWord` 的词：等你回答 / 待验收 / 已停止，琥珀色 | 琥珀描边（PlanView 今天的描边，`PlanView.tsx:119`） | 打开大卡 |
| 派出 · `needs_answer`，不等你（agent 在答） | busy（偏离：attention） | 等回答（浅色），不写"等你" | 无 | 打开大卡 |
| 派出 · `awaiting`，不等你（agent 在判） | busy（偏离：attention） | 待验收（浅色） | 无 | 打开大卡 |
| 派出 · `stopped`，不等你（agent 在查原因） | error | 已停止（红） | 无 | 打开大卡 |
| 完成 · `accepted` | ok | 完成 · 42m（浅色） | 无 | 打开大卡 |
| 关了 · `closed` | error（偏离：unknown） | `stageWord(closed, why)`：已丢弃 / 已撤回 / 已过期 / Hive 没了（红） | 无 | 打开大卡 |
| 没派 · 可以派了 | 空心圈 | 可以派了 | 虚线（RunGroup 的 Ghost，`RunGroup.tsx:130`） | 展开任务和验收 |
| 没派 · 等上游 | 空心圈 | 等 W1、W2 | 虚线 | 展开 |
| 没派 · 上游关了 | 空心圈 | 上游 W8 已关闭（红） | 虚线 | 展开 |
| 这一次没派出去（`notSent`） | 空心圈 | 没派出去（红）/ 不确定派出去没有（琥珀，空心圈也是琥珀） | 虚线 | 展开，第一行是 `detail` |
| 先于上游派出 / 上游后来关了 | — | 标题后面一个浅色 `!`，悬停看说明（今天的记号和文字，`PlanView.tsx:112-126`） | — | — |

**为什么偏离**：`STAGE_TONE_KIND` 是给单个 run 用的，那里没有"谁在等"这个维度，所以 `needs_answer` / `awaiting` 一律是琥珀。图里"要不要人做事"只由 `waitsOnPerson` 决定，agent 自己在处理的就不能是琥珀，否则第 4 条检查就破了。`closed` 在单个 run 上是灰色，因为它结束了；在计划里，它会卡住下游，所以跟 PlanView（`PlanView.tsx:102`）和 RunGroup（`RunGroup.tsx:101`）今天的做法一样，用红色。注意 `stopped`（会话停了、还没结算）在计划视图里仍然算 `sent`（`dispatch_plan.py:313`），所以它的下游显示"等 W8"，不显示"上游关了"；要等 agent 丢弃或者重派，它才变成 `closed` / 重新在跑。

### 4.6 点击和实时

- **点已派出的节点**：打开它最新那单的大卡，用 SwarmRunCard 今天的做法（`SwarmRunCard.tsx:114-118`：`RunOverlay` 放在卡里）。`order` 是这份计划里派出的单，按图的顺序（逐行，从左到右），`walk="runs"`，所以 J / K 会依次走过这份计划的包。`places` 和 `attempts` 取自计划视图（`RunOverlay.tsx:716-722` 已经有这两个参数），大卡的位置写"信任边界 r6 · W3"，并列出这个包每一次的尝试。
- **点没派的节点**：在图下展开它的任务和验收，再点一次收起；同时只展开一个。
- **实时**：卡挂载时订阅两个 store（计划视图、runs），卸载时退订。新挂载的卡按 `FRESH_MS` 规则重读两个 store（`runsPoll.ts:82-84`），所以一张新卡出现时，同一份计划的旧卡也会马上更新。今天 Bash 结果之后并不会调用 `reloadRuns`，那只是人在卡上操作之后才调的（`SwarmRunCard.tsx:70`），这里也不加。整张卡用 `React.memo` 按块包起来（块不会变），流式输出的每个 token 都不会让它重新渲染或重算布局。

### 4.7 各种情形

| 情形 | 卡上是什么 | mock |
|---|---|---|
| 全部派出、都在跑 | 标题栏"已派出 W1、W2"；那一句浅色"所有包都已派出"；蓝点 | 情形 1 |
| 一个等另一个 | 下游是虚线框"等 W2"，边是虚线；那一句"下一步：W3 等 W2" | 情形 2 |
| 一个完成 | 绿点，"完成 · 42m"，从它出发的边变成实线；下游如果因此可以派了，那一句变成"可派：W3" | 情形 2 |
| 一个关了、再重派 | 关了：红点"已丢弃"，下游写"上游 W8 已关闭"。`plan dispatch --again W8` 之后，它还是原来那个节点（计划没变），回到在跑、"第 2 次"；这次命令画的新卡，标题栏写"↻ 重新派出 W8 · 第 2 次" | 情形 3（W8 已丢弃，W9 第 2 次） |
| 一个等你 | 唯一的琥珀描边，加上琥珀色的那一句 | 情形 2（W2） |
| 只有 1 个包 | 一个节点，没有边，仍然是计划卡（这一单在计划里，就跟着计划显示） | 情形 4 下 |
| 20 个包 | 节点变窄，必要时只显示包号；长的完成链收起；实在放不下才横向滚动 | 情形 4 |
| 计划写好、还没派 | 标题栏"计划已写好 · 还没派"，全是虚线框，那一句"可派：W1、W2"。这补上了 `c0dd4a89` 记下的缺口 | 情形 2 上半（同一轮先写后派） |
| 同一轮里先写后派 | 第一张是完整的卡；第二张只有标题栏："✓ 已派出 W1、W2、W4 到 Hive · 计划图在上面" | 情形 2 |
| 调用被打断，没有 JSON | "? 不确定派出去没有"，已经写出的行算作已派出；重派之前先去 Swarm Out 看一眼 | — |
| 计划文件读不到（后端） | 这几行退回今天的派发卡，一行一张 | — |
| 计划读不到（前端：旧 daemon 没有 `?plan=`，或请求失败） | 标题栏和标题照常（块里有 `title`），图的位置写"画不出这份计划的图"（`swarmOut.plan.unreadable`），下面列出这一次派出的包号，绝不留空白 | — |
| 计划移交给了别的会话 | 图照常显示（按 id 查），"在 Canvas 查看"不出现 | — |
| 刷新、重开 App 后看历史 | 块从数据库读回，只有 id，图照样是实时的 | — |
| 只读预览（`ReadOnlyContext`） | 图和点开大卡都能用，底栏按钮不出现 | — |
| 频道 | 附文字图（私聊）或一行（群） | — |
| Swarm Run 的子单 | 不变：一张 Swarm Run 卡，卡里的计划用同一个画图组件 | — |

### 4.8 复用：同一个画图组件用在三处

- **对话里的计划卡**：`PlanCard` 里放 `PlanGraph`。
- **Canvas Runs 收起的组**（`RunGroup.tsx:226-232`）：`PlanLayers` 换成 `PlanGraph`，`onClick`（打开大卡）不变；组头和那一句也不变（mock 情形 3 右侧）。
- **Swarm Run 卡里的计划**（`PlanView.tsx:189-190`，SwarmRunCard 在 `SwarmRunCard.tsx:107-112` 用它）：`PlanLayers` 换成 `PlanGraph`。
- 然后删掉 `PlanLayers` 和 `PackageLabel`（`PlanView.tsx:107-153`）：除了 `RunGroup.tsx:27` 和 `PlanView.tsx:189` 这两处，没有别的使用者。`dotOf`（`:99-105`）挪进 `PlanGraph`。

### 4.9 skill 和 CLI 里的文字怎么改

| 位置 | 今天 | 改成 |
|---|---|---|
| `backend/skills/s_swarm-out/SKILL.md:199-203` | "…the person sees them as one group in the chat's Runs tab and in Swarm Out." | "…the person sees them as one plan card in this conversation (its graph, each package's live state) and as one group in the chat's Runs tab and in Swarm Out." |
| `SKILL.md:241-243` | "…the plan's id and its graph. Each item that went out draws its own dispatch card; follow every one…" | "…the plan's id and its graph. The packages that went out show on the plan card, not as a dispatch card each; follow every one…" |
| `SKILL.md:253-254` | "**Paste the graph `plan write`, `plan show`, `plan dispatch` or `dispatch-many` printed into your reply as it is** (it is the command's output, not yours to redraw)." | "**Do not paste or redraw the graph** these commands print: it is for you. After `plan write`, `plan dispatch` and `dispatch-many` the backend draws the plan as a card in this conversation (in a channel reply its text goes after yours). Do not repeat the card: say in one or two sentences how you follow it, and what, if anything, needs the person." |
| `backend/scripts/swarm_out.py:543` | `plan show` 的帮助："the layered text DAG of this session's plans (paste it in your reply)" | "…of this session's plans (for you: the chat shows the plan as a card)" |
| `backend/scripts/swarm_out.py:349-351` | `_print_plans` 的说明："…as the agent pastes it." | "…what the agent reads; the chat draws the card from the plan record." |
| `backend/core/dispatch_plan.py:23` | "`render_text(view)`: the layered text DAG `plan show` prints and the agent pastes." | "…`plan show` prints for the agent, and a channel reply carries (core/swarm_out_plan_card)." |

第 4 步里单独一次 `dispatch` 那句"Do not repeat the card"（`SKILL.md:189`）不变。CI 里的 `skills-lint`（`scripts/lint_skills.py`）会检查这些文字。另一份设计里写着"agent 原样贴进回复"的那句（`docs/design/2026-11-30-session-dispatch-plan.md:106`）后面加一句，指向本设计。

### 4.10 热路径、单写者、读者和写者

- **MessageStore 不动。** 计划卡和 swarm_run 卡一样，是后端写的一条持久化 assistant 行，走现有的流式事件和历史读取。前端没有新的写入路径，也没有恢复或回填逻辑。这种块唯一的写者是 `_bash_card_events`。
- **这种块的所有读者**（都要改，§5 有列出）：`context_injector._TOOL_ONLY_TYPES`、`gateway.take_card`、`turnView.ts:602`（变成 dispatch 区）、`turnZones.ts:173-176`（区的 id）、`AssistantMessageView.tsx:452-455`（渲染）、`types/index.ts:693`（联合类型），以及 `streaming_orchestrator.py:545`（按块类型选去重键）。我 grep 过：`swarm_run` 和 `swarm_out_dispatch` 的使用者只有这几处。`TurnZones.tsx:944`、`:1005` 只认区的种类，不认块的类型，不用改。
- **区的 key 用 `cardId`**（后端分配的 id，R3 第 8 条），不用内容下标：`index` 在流式结束对账时会变，因为 tool_result 和 thinking 块会被丢掉（`turnView.ts:145-148`）。用下标做 key，一轮结束时卡就会重新挂载，卡里打开的大卡会被关掉。
- **后端热路径**（每次 Bash 结果）：没派过单的会话仍然只做一次字典查找就跳过（`swarm_out_dispatch_index.has`，`:85-87`）。认领还是内存里的过滤，只是 `_Row`（`:51-55`）多存 `plan` 和 `wp` 两个字段。画卡放在 `io` 池里，和今天的派发卡同一个池（`streaming_orchestrator.py:539`、`:556`），不碰事件循环。派发记录今天就要读一次（`cards_of_claimed`，`swarm_out_card.py:244`），计划卡共用这一次。新增的开销是读一次计划文件，再算一次 `derive` 和 `render_text`（给频道用的 `text`）。本任务的实测（aarch64）：
  - 读计划文件（Python 3.9，200 次）：5 个包、13 KB 的计划，中位数 0.036 ms；20 个包、每个任务 2 万字（412 KB，上限）的计划，中位数 0.69 ms，p95 0.72 ms。
  - 从 5000 行派发记录里挑出这份计划的行，再对 20 个包做 `derive` + `render_text`（仓库的 venv，200 次）：中位数 0.34 ms，p95 0.36 ms。
  - 合计一张卡最坏约 1 ms，在 `io` 池里。
- **前端**：轮询间隔是 15 s / 30 s，和 token 无关。布局只在结构或宽度变化时重算（useMemo，键是"包号 + 层 + after"的签名加宽度）；20 个节点的布局只是几百次算术运算。
- **懒加载**：`PlanCard` 和 SwarmRunCard 一样用 `lazy()` 加载，外面包 ErrorBoundary（`AssistantMessageView.tsx:49`、`:452-455`）。原因是 PlanView 会引入 `runReview`，后者在 import 时绑定 app 的 i18n（`runReview.ts:30`），而聊天消息不能在 import 时把它加载进来（`stage.ts:8-9` 的约束）。卡加载失败时，这一轮的其余内容照常显示。

## 5. 要改的文件（行号都在本任务里读过）

| 层 | 文件:行 | 改什么 |
|---|---|---|
| 后端·卡 | 新 `backend/core/swarm_out_plan_card.py` | `watched(command)`、`cards(command, output, since, session_id)`、`card_of_plan(plan_id, since, sent, log)`、`channel_text(block, direct)`；`BLOCK_TYPE = "swarm_out_plan"`；计划读不到时退回 `swarm_out_card.from_row` |
| 后端·卡 | `backend/core/swarm_out_card.py:53-58`（`_DISPATCH_RE`）、`:79-89`（`watched`）、`:235-249`（`cards_of_claimed`） | `watched` 也认 `plan write|dispatch` 和 `dispatch-many`（交给 plan_card）；`cards_of_claimed` 增加参数 `plans`，对它调用 `card_of_plan`，和处理 `runs` 一样 |
| 后端·索引 | `backend/core/swarm_out_dispatch_index.py:51-55`（`_Row`）、`:72-82`（`record`）、`:90-124`（`claim`）、`:140-147`（`undrawn`） | `_Row` 加 `plan`、`wp`；`claim` 把带 `plan` 的行按计划归组返回（第三个返回值），并支持 `plan=` 过滤；`undrawn` 也要保留计划 |
| 后端·流式 | `backend/core/streaming_orchestrator.py:510-558`（`_bash_card_events`）、`:545-551`（去重）、`:1640-1648`（注释）、`:2521-2522`（登记 watch）、`:265-277`（`_new_turn_carry`：这一轮已经画过的计划） | 直接调用 CLI 的计划命令：逐个 `mark` 派发 id 并去重，再画卡、认领；第 2 条路把 `plans` 交给 `cards_of_claimed`；同一轮的第二张卡写成 `compact` |
| 后端·查询 | `backend/routers/swarm_out.py:713-740` | `?plan=<id>` |
| 后端·上下文 | `backend/core/context_injector.py:46-51` | `_TOOL_ONLY_TYPES` 加 `swarm_out_plan`，更新注释 |
| 后端·频道 | `backend/channels/gateway.py:2004-2014` | `take_card` 认 `swarm_out_plan`，附 `swarm_out_plan_card.channel_text` |
| skill / CLI 文字 | `backend/skills/s_swarm-out/SKILL.md:199-203`、`:241-243`、`:253-254`；`backend/scripts/swarm_out.py:349-351`、`:543`；`backend/core/dispatch_plan.py:23` | §4.9 |
| 前端·类型 | `desktop/src/types/index.ts:687-691`、`:693-695` | 新增 `SwarmOutPlanContent`，加进 `ContentBlock` |
| 前端·服务 | `desktop/src/services/swarmOut.ts:729-731` | `plans({ plan })` |
| 前端·轮询 | `desktop/src/components/swarm-out/runsPoll.ts:52-99`（`:81` 写死了间隔）、`:101-110` | 导出 `sharedPoll` 并加间隔参数；按 id 建计划 store `usePlanView(planId)`，停止规则见 §4.2 |
| 前端·画图 | 新 `desktop/src/components/swarm-out/planLayout.ts`、`PlanGraph.tsx` | §4.4、§4.5 |
| 前端·样式 | `desktop/src/index.css:2050`（`.so-wp` 旁边） | `.so-pg-*`：节点、虚线框、边，只用现有变量 |
| 前端·卡 | 新 `desktop/src/pages/chat/components/PlanCard.tsx` | §4.3、§4.6 |
| 前端·对话 | `desktop/src/pages/chat/turnView.ts:167-169`、`:602-606` | 新块类型变成 dispatch 区 |
| 前端·对话 | `desktop/src/pages/chat/turnZones.ts:88-89`、`:173-176` | 区的类型；id 用 `sp-<cardId>` |
| 前端·对话 | `desktop/src/pages/chat/components/AssistantMessageView.tsx:49`、`:452-455` | 懒加载 `PlanCard`，包 ErrorBoundary |
| 前端·复用 | `desktop/src/components/swarm-out/RunGroup.tsx:27`、`:226-232`；`PlanView.tsx:99-153`、`:189-190` | 换成 `PlanGraph`；删除 `PlanLayers`、`PackageLabel` |
| 前端·文字 | `desktop/src/i18n/locales/zh.json:538`、`en.json:538`（在 `chat.swarmOut` 下新增 `plan`） | 标题栏的几种说法、"计划图在上面"、例外行、"画不出"兜底、节点的 aria-label、"等回答"；其余复用 `swarmOut.review.stage.*`、`swarmOut.review.closed.*`、`swarmOut.plan.*`（`:2423-2450`）、`swarmOut.group.attempt`（`:2462`） |
| 设计文字 | `docs/design/2026-11-30-session-dispatch-plan.md:106` | 指向本设计 |
| 测试·后端 | 新 `backend/tests/test_swarm_out_plan_card.py`；`backend/tests/test_swarm_out_dispatch_index.py`（这里也测 `_bash_card_events`）；`backend/tests/test_swarm_out_card.py`；`backend/tests/test_swarm_out_plans.py`（`?plan=`）；`backend/tests/test_context_injector.py` | §6.1 |
| 测试·前端 | 新 `desktop/src/components/swarm-out/planLayout.test.ts`、`desktop/src/pages/chat/components/__tests__/PlanCard.test.tsx`；`desktop/src/pages/chat/turnView.zones.test.ts`；`desktop/src/pages/chat/components/__tests__/AssistantMessageView.dispatchCard.test.tsx`；`desktop/src/pages/chat/components/__tests__/SwarmRunCard.test.tsx`（它断言 `so-plan-pkg`，`:91`）；`desktop/src/components/swarm-out/planView.test.tsx`、`runGroups.test.tsx`；`desktop/src/i18n/__tests__/locale-keys.test.ts` | §6.1 |

## 6. 验证计划

### 6.1 结束时必须成立的不变量（最终测试集）

| # | 不变量 | 测试 | 证明测试有用的变异（去掉修复，测试应变红） |
|---|---|---|---|
| V1 | 直接调用一次 `plan dispatch W1 W2`：恰好一个 `swarm_out_plan` 块，`sent` 是 W1、W2（在记录里核对过），这两行**不画**派发卡 | `test_swarm_out_dispatch_index.py`（走 `_bash_card_events`） | 去掉"带 plan 的行不进 dispatch_ids" → 多出两张派发卡 |
| V2 | 包装脚本派出一份计划的 3 个包：一张计划卡，3 个包号；同一次调用里另有一单不在计划里：它照旧有派发卡；派了两份计划：两张卡 | 同上 | 去掉按计划归组 → 3 张卡或 0 张 |
| V3 | 两次 Bash 调用的窗口重叠，并且都覆盖同一行：这一行只出现在一张卡上；一次调用如果什么新东西都没派、也没写，就不画卡 | 同上 | 去掉逐个 `mark` → 两张卡都写 W1 |
| V4 | `plan write` 画卡（`did` 是 wrote；带 `--plan` 是 rewrote）；`plan show` 不画卡；输出里的计划 id 属于别的会话或读不到时，`plan write` 不画卡 | `test_swarm_out_plan_card.py` | 去掉 owner 检查 → 别人的计划也画出卡 |
| V5 | 直接调用时，没派出去的包、`maybe_sent` 的包进 `notSent` 并带上 `detail`；`ok` 为真、但记录里没有这一行（或这一行的 `plan` / `dispatched_from` 不对）的包，不进 `sent`；没有 JSON 但找得到 id 时，`did` 是 unsure | 同上 | 不核对记录 → 编造的 id 也进了 sent |
| V6 | 已认领的行，计划文件读不到时，每行退回一张派发卡（两条路都是）；第 2 条路上，计划已移交给别的会话时照样画计划卡 | 同上 | 去掉退回 → 0 张卡 |
| V7 | 同一轮里同一份计划的第二张卡是 `compact`；下一轮再派，又是一张完整的卡；`attempt` 是画卡那一刻数出来的，之后再重派，它不会变 | 同上 | 去掉轮次集合 → 同一轮里两张完整的图 |
| V8 | `?plan=`：有这份计划时返回视图，没有时返回 `[]`，格式不对返回 400，和别的参数一起给也返回 400；移交以后仍然能查到 | `test_swarm_out_plans.py` | — |
| V9 | `swarm_out_plan` 不回灌给模型；频道私聊附全文，群里只附一行；`text` 不读快照（打桩 `swarm_out.snapshot`，一旦被调用测试就失败） | `test_context_injector.py`；`test_swarm_out_plan_card.py` | 不加进 `_TOOL_ONLY_TYPES` → 回灌给模型 |
| V10 | 布局：生成器产生的各种计划形状（1–20 个包，扇入、扇出、跨层的边、一层 20 个），在 320–1200px 宽度下，任意两个节点不重叠，都在图宽以内，路径里没有 NaN，边数 = `after` 的总数；同样的输入得到同样的输出；网格带里只有一条边都没有的包；节点宽 < 100 时只显示包号和状态字形；收起长链只看挂载时的状态 | `planLayout.test.ts`（生成器测试只覆盖生成器造得出的形状，所以另把 mock 的 6 张图写成固定用例） | 去掉跨层空位 → 边穿过节点；去掉网格带 → 20 个包挤成一行 |
| V11 | 卡：琥珀色只出现在 `waitsOnPerson` 的包上（一处描边 + 那一句）和"不确定"上；`needs_answer` / `awaiting` 但不等你时不是琥珀色；`!` 和例外行是浅色；点已派出的节点打开 RunOverlay，`order` 是这份计划派出的单、按图的顺序；点没派的节点展开详情；只读时没有底栏按钮；计划读不到时显示标题和这一次派出的包号，不留空白 | `PlanCard.test.tsx` | 换用 `STAGE_TONE_KIND` → agent 在处理的包也变成琥珀色 |
| V12 | 块变成 dispatch 区，id 是 `sp-<cardId>`；把同一轮按流式中和对账后各渲染一次，区的 id 一样，卡不会重新挂载 | `turnView.zones.test.ts` | 用 `index` 做 key → 对账后 id 变了 |
| V13 | 卡加载失败时，这一轮其余内容照常 | `AssistantMessageView.dispatchCard.test.tsx`（照 `swarmRunCardFails` 写） | — |
| V14 | 流式输出 200 个 token 进入一个带 20 包计划卡的轮次：第一次之后 `planLayout` 一次也不被调用 | `PlanCard.test.tsx`（spy） | 去掉 memo → 调用 200 次 |
| V15 | 计划 store：有包在跑时每 15 s 一次；没有在跑的包时只在订阅时读一次；同一个 id 的两张卡只发一个请求 | `runsPoll.test.ts` | 只在"全部完成"时停 → 有包关掉的计划一直轮询 |
| V16 | 收起的组和 Swarm Run 卡画的是 `PlanGraph`；`PlanLayers` 已删除 | `planView.test.tsx`、`runGroups.test.tsx`、`SwarmRunCard.test.tsx` | — |
| V17 | en / zh 的键一致；skill 文字通过 lint | `locale-keys.test.ts`；`skills-lint` | — |

### 6.2 测量

- 后端：用 `_bash_card_events` 给一份 20 个包、上限大小的计划画卡，记下在 `io` 池里花的时间。基线是本任务量的约 1 ms（§4.10），预算 ≤ 5 ms。超出预算时先查原因，不要先调预算。
- 前端：一张 20 包的计划卡，挂载一次、轮询一次的渲染耗时（React Profiler），只记录。

### 6.3 这次已经做过的

- mock r2 的布局在 jsdom 里跑过（宽 940、620，Canvas 420）：所有图都没有节点重叠或越界，路径里没有 NaN，脚本没有报错；节点宽度见 §4.4。jsdom 不排版，只能验几何。这个 Hive 上没有浏览器，**mock 还没在真浏览器里看过**：实现之前要在本机浏览器里打开它，浅色、深色各看一遍。
- 对比度用 WCAG 公式按 `index.css` 的色值算过（§4.3 主题）；后端开销实测过（§4.10）。

### 6.4 走查和聊天检查

- Feature Map 加一条走查：`dispatch-many` 派两单 → 对话里一张计划卡、两个节点、没有派发卡 → 点一个节点 → 打开大卡 → 按 J 走到另一单。
- 前端部分落地后，跑一遍 `s_chat-brain-check` 的 Quick Check（自动测试、状态机不变量的 grep、回归模式、tsc），因为这次动了对话的渲染路径。

## 7. 执行计划

| 部分 | 内容 | 等谁 |
|---|---|---|
| P1 后端 | `swarm_out_plan_card`、索引、`_bash_card_events`、`?plan=`、context_injector、gateway；V1–V9 | 无（块的形状在 §4.1 已定死） |
| P2 画图 | `planLayout.ts`、`PlanGraph.tsx`、样式；V10 | 无（只用现有的 `DispatchPlanView` 类型） |
| P3 卡 | 类型、服务、计划 store、`PlanCard`、turnView / turnZones / AssistantMessageView、locales；V11–V15 | P2；接口按 §4.1 / §4.2，可以和 P1 同时开工，最后联调等 P1 |
| P4 复用 | RunGroup、PlanView 换成 `PlanGraph`，删除 `PlanLayers`；V16 | P2 |
| P5 文字 | SKILL.md 第 4 步、CLI 帮助和说明、另一份设计里的那句；V17 | 和 P1、P3 一起落地，不能更早：否则 agent 已经不贴图了，卡却还没有 |

- **怎么跑**：这次跨后端和前端两个模块，又新增一种持久化的块和一个查询参数，按 AGENT R1 是有风险的改动，所以用**一次 pipeline run（`full`）**，P1–P5 是它的五个任务。P1 和 P2 互不依赖，可以在 BUILD 里同时做。人如果有在跑的 Hive，这是一件可以派过去的长活。
- **评审**：correctness（认领、去重、id 核对、退回派发卡）、concurrency（两次并行 Bash 调用的窗口重叠时怎么认领）、api-contract（新块类型和 `?plan=`）、performance（Bash 结果路径和渲染，对照 §6.2）、ux（对照 mock 和 design-judgment）。
- **部署顺序（R16）**：先 App，后 daemon。新 App 遇到旧 daemon，不会收到新块，一切照旧；反过来，新 daemon 发出的新块旧 App 画不出来，agent 又已经不贴图了，人什么也看不到。验收：本机 `cd desktop && npm run build:all`，XG 重装并重开 App（重开要他点头）；然后在一个对话里用 `dispatch-many` 派两单，对话里看到一张计划卡，在 Canvas Runs 里把这一组收起来，看到同一张图。

## 8. 不做的

- 计划卡上的"派出下一个"之类的按钮：派单是 agent 的事，卡只给人看。
- 箭头、图例、缩放、平移：理由见 §4.3、§4.4。
- 保留多单计划的 N 张派发卡，在计划卡里加一行"见下方各单"：同一件事两种表示，违反 design-judgment 第 2 条。
- 同一轮里画出第二张卡时，把第一张折叠起来：已经显示的区不能变形（Surface 6 不变量 10），所以改成让第二张只剩一行（§4.1）。

## 9. 这次替人定下的事（要改就说）

- 卡是**一次调用一张**，不是一份计划只一张（§4.1 说了为什么和 Swarm Run 卡不一样）；同一轮里同一份计划的第二张只有标题栏。
- `plan show` 不画卡。
- 用新参数 `?plan=` 查，不复用 `?session=`（理由：移交，和完成 3 天以后的旧卡）。
- 在图里，"agent 在处理的"不用琥珀色，`closed` 用红色，完成的状态字不上色，这三处和单个 run 的上色规则不同（§4.5）。
- 图从上往下排（一行是一层），和 CLI 的文字图一致，不从左往右。

## 10. 审查记录

r1 经过一轮零上下文审查（核对代码引用、拆前提、对照 design-judgment）。全部发现已在 r2 按原因一次改完：

| 原因 | 发现 | r2 怎么改 |
|---|---|---|
| 琥珀色不止一处 | 例外行、`!`、"不确定"都是琥珀色，和"只有一处"的说法以及 r1 的 V9 自相矛盾（HIGH） | 例外行、`!` 改成浅色；"不确定"保留琥珀色，并写明（§4.3 第 4 条，V11） |
| 计划画不出来时，这几单什么都没有 | 第 2 条路查 owner、`load` 失败就不画，带 `plan` 的行又不出派发卡，比今天还差（HIGH） | 第 2 条路不查 owner；读不到就退回派发卡（§4.1，V6） |
| 去重不全 | 直接调用那条路先画卡、后认领，两次调用的窗口重叠时，同一行会出现在两张卡上 | 逐个 `mark` 派发 id；没有新东西就不画卡（§4.1，V3） |
| 用内容推断身份 | 区的 key 用 `index`，对账后会变，卡会重新挂载；`第 N 次`从实时数据读，旧卡会跟着变 | 后端分配 `cardId`；`attempt` 在画卡时存下来（§4.1、§4.10，V7、V12） |
| 上色规则没写全 | 说"同派发卡"，但 `STAGE_TONE_KIND` 里 closed 是灰色、awaiting 是琥珀色；`stopped` 没写；mock 把 stopped 画成了 closed | 一张表覆盖所有阶段，写明偏离之处和理由；mock 的 W8 改成"已丢弃"（§4.5） |
| 同一张图重复 | 一轮里先写后派，就是两张一样的图；skill 让 agent 再复述一遍 | 第二张 `compact`；skill 改成"怎么跟进、有没有要人做的"（§4.1、§4.9，V7） |
| 方块墙 | 节点有底色和描边，放在带框的卡里 | 节点不加底色、不加边框，只有虚线框和琥珀描边带数据（§4.3 第 3 条，mock r2） |
| 轮询时形状变了 | 长链在轮询时收起，节点会跳 | 只在挂载时决定（§4.4 第 8 条） |
| 间距检查不成立 | 图的行距 26px 比区间距大 | 区间距改为 18px；图的行距画的是边，属于图的几何（§4.3 第 6 条） |
| 开销没算全 | `text` 和标题要调 `view()`（读快照、结算记录、owners）；`sharedPoll` 写死了 30 s；有包关掉的计划永远在轮询 | `text` 用 `derive` 和已读过的记录，实测 0.34 ms；`sharedPoll` 加间隔参数；按"有没有包在跑"停止（§4.1、§4.2、§4.10，V15） |
| 调用被打断 | 没有 JSON 时，直接调用那条路没定义 | 从 stderr 或 `--plan` 取 id，画成"不确定"（§4.1，V5） |
| 还有别处叫 agent 贴图 | CLI 帮助、两处说明里还写着"贴"；SwarmRunCard 的测试断言了 `so-plan-pkg` | 加进 §4.9、§5 |
| 对比度 | 边用 `--color-text-dim` 只有 2.47 / 2.56，低于 3:1；窄节点只靠颜色区分 | 边改用 `--color-text-muted`（4.42 / 4.76）；窄节点加状态字形（§4.3、§4.4） |
| 引用不准 | `runs-grouped-by-plan.md:65` 没说贴图；"命令后会调 `reloadRuns`"不对；几个行号范围不准 | 已更正（§4.6、§4.2、§5） |
