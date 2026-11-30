---
title: Runs 按任务分组 — 一件事拆成几单，在面板上就是一组
created: 2026-11-30
updated: 2026-11-30
project: SwarmAI
status: r2 design（mock r2：保留运行中单子的可视化；待 XG 看过再派）
tags: [swarm-out, canvas-runs, plan, ui]
related:
  - docs/design/2026-11-30-session-dispatch-plan.md（派单计划：本设计的分组单位）
  - docs/design/2026-10-31-swarm-run.md（lead run 的子单）
  - docs/design/2026-11-30-runs-grouped-by-plan-mock.html（本设计的 mock）
---

# Runs 按任务分组

## 0. 一句话

一件事拆成几单派出去，Swarm Out 面板和 Canvas Runs 上就显示成**一组**：组头一行说这件事走到哪、卡在哪、要不要你，下面是这件事在跑的单，每单仍是今天的卡片和进度条。分组用的是已有的对象（会话计划 `pl_…`、Swarm Run），不新造"intent"，也不从标题去猜。为此 `dispatch-many` 改成"写一份计划再按包派"，多单派发从此都有组。

## 1. 为什么要做

| 观察（2026-11-30 量的） | 出处 |
|---|---|
| 过去 7 天派了 128 单：119 单零散，8 单在会话计划里，1 单是 Swarm Run 的子单 | `~/.swarm-ai/state/swarm-out/dispatches.jsonl`，按 `parent_run` / `plan` 是否为空分类 |
| 12 个派过单的会话里，9 个派过 2 单以上的零散单 | 同上，零散单按 `dispatched_from` 分组 |
| 多单派发有两条路：`dispatch-many`（没有组）和 `plan write` + `plan dispatch`（有组）；skill 明说"不互相等的任务不用计划，用 `dispatch-many`" | `backend/skills/s_swarm-out/SKILL.md:242-243`；`backend/scripts/swarm_out.py:186`（`_dispatch_many`）、`:341`（`_plan_dispatch`） |
| 重派一个包本来有路（`plan dispatch --again`，同一个包、计数共享），零散单重派只能丢弃再派一张新卡 | `backend/scripts/swarm_out.py:362-371`；`backend/core/swarm_out_plans.py:205`（`check_dispatch`） |
| Canvas Runs 里，计划一节和 Running 列表各显示一遍同一批单 | `desktop/src/components/swarm-out/RunBoard.tsx:428-475`（`so-plans` 之后 `so-running` 仍列全部 `live`） |
| Swarm Out 总面板不读计划：`usePlans` 只在 session 范围调用，`GET /plans` 只接受 `?session=` 或 `?run=` | `RunBoard.tsx:417`；`backend/routers/swarm_out.py:713-733` |

今天的实例：信任边界的第 0、1、3 步用 `dispatch-many` 派出，第 1 步会话停了以后丢弃重派，面板上就是 4 张互不相干的卡，看不出它们是一件事的 3 个包、其中一个试了两次。

## 2. 方案和取舍

| | A（推荐）按计划分组，多单派发一律带计划 | B 按派单会话分组 | C 按标题或模型推断 |
|---|---|---|---|
| 分组依据 | 派单时写下的 `plan` / `parent_run` id | `dispatched_from` | 单子的文字 |
| 对不对 | 对：组是派单的人定的 | 一个会话里常有几件事；单子被接手后会跑到另一个会话 | 按内容认身份，会归错 |
| 要改什么 | `dispatch-many` 走计划、`GET /plans` 加全局范围、RunBoard 分组 | 只改前端 | 前端 + 推断 |
| 已有的零散单 | 保持零散（不回填） | 都能分组 | 都能分组 |

选 A。B 和 C 不做：错的分组比不分组更难读。

## 3. 目标和非目标

**目标**
- G1 多单派发只有一条路：一份计划。`dispatch-many` 必须带标题，内部写计划、按包派出，派出的每单都带 `plan` 和 `wp`。
- G2 两个面板按组显示：一个计划或一个 Swarm Run 是一组，零散单各自一张卡。
- G3 一个包重派仍在原来的包里，面板只显示它最新的一单；以前的尝试在大卡里能看到。
- G4 同一单在一个面板上只出现一次（删掉 Canvas 里计划一节和 Running 的重复）。

**非目标**
- 不回填历史零散单，不从标题、会话或时间猜分组。
- 单独 `dispatch` 一单不要求计划：一单就是一组，照今天的卡片显示。
- 不加新的"要你"判断：组的那一行要不要标琥珀色，只看组里有没有单 `waitsOnPerson`（`desktop/src/components/swarm-out/runReview.ts`），和今天一样。
- 不改计划的格式、校验、计数（`backend/core/dispatch_plan.py`）。

## 4. 设计

### 4.1 `dispatch-many` 走计划（后端 + CLI）

- `--file` 的两种写法都收：今天的列表（需要另给 `--title`），或 `{"title": "...", "items": [...]}`。没有标题就拒绝，说明"多单派发是一件事，给它一个名字"。
- 每一项变成一个包：`wp` 用项里给的，没给按顺序编 `W1`、`W2`…；`after` 可给可不给（不给就是互不等）；其余字段就是今天的派单字段（`backend/scripts/swarm_out.py:182` `_MANY_KEYS` 加 `task`、`base`）。不再要每项自带 `revision`：`plan dispatch` 会替每个包跑 `spec`（`SKILL.md:229-230`）。
- 内部就是 `plan write` 再 `plan dispatch <所有不等别人的包>`，两步都是现成的（`swarm_out_plans.write`、`_plan_dispatch` → `dispatch_plan.send_many`），所以并发、计数（每包最多 3 次、每份计划最多 40 次）、"可能已派出"的处理都和计划一致，不再有第二套。
- 输出：今天的 `results`（按文件顺序），外加计划 id 和 `plan show` 的文字图。
- `POST /dispatch/batch`（`backend/routers/swarm_out.py:176`）：仓库里只有 CLI 调它，实现时 grep 确认后删掉，派单只剩 `/dispatch` 一条路（计划派单也走它）。
- skill（`SKILL.md` 第 4 步）：删掉"不互相等的任务不用计划"那句；写明"一个包要重来用 `plan dispatch --again`，不要丢弃后另派一单"。

### 4.2 `GET /plans` 加全局范围（后端）

- `GET /plans?scope=all`：这台 Host 上所有打开的会话计划，加上最近完成的（和 `session_views` 同一个 `DONE_SHOWN_DAYS` 规则，`swarm_out_plans.py:378-399`），再加上还有子单在面板上的 Swarm Run 的计划（`run_view`，`:427`）。每份带 owner 会话 id。
- 读文件，放在线程里跑（和今天的两种查询一样）。

### 4.3 两个面板按组显示（前端）

一个面板只回答三件事：**有没有要我做的？每件事在往前走吗？卡在哪？**（`s_frontend-design/data/design-judgment.md`：卡片回答决定，不是查询。）

- **分组**：一单的组 = `plan`（会话计划）或 `parent_run`（Swarm Run）；两者都没有就是自己一组。分组只看这两个 id（`desktop/src/services/swarmOut.ts:96-100` 的字段，后端从派发记录带出）。
- **运行中单子的可视化一点不改**：今天的 RunningCard（`RunBoard.tsx:244-315`：呼吸的状态点、标题、时间，Brain · agent 和 carrier 标签，五站进度条和流动段、当前阶段 "REVIEW 4/7"，等宽字体的"现在在做"行，等你时的琥珀竖条和决定条）原样保留，组只是包在外面的一层。卡片标题前加包号（`W1`），重试过的加"第 N 次"。
- **Running 一节的每一项是一组**：
  - 组头：一行（计划名 · 一个进度数 `1/3 完成` · 最长链走了多久；总面板右边浅色写派单会话），下一行是那一句（要你的事标琥珀色；否则写卡在哪，如"W1 在 BUILD · W3 在 REVIEW"），再下面一行是包的依赖图（每包一个小节点，颜色同状态点；`∥` 互不等，`→` 等前一个）。依赖图的数据和 PlanView 一样来自 `GET /plans`。
  - 组身：一条竖线把这件事的单串起来。在跑或等你的包是完整的 RunningCard；做完的包收成一行（✓ · 包号 · 标题 · 已落地 · 用时）；还没派的包是虚线占位（包号 · 标题 · 等 W2）。点卡片或那一行打开大卡，J / K 在这一组派出的包之间走（大卡的 `runs` 走法，2921363dd）。
  - Swarm Run 组：同样的样子，标题是 lead run 的标题，数据来自 `GET /plans?run=`（SwarmRunCard 今天就这么读）。
  - 零散单：今天的 RunningCard 单独一张，不变。
  - 排序：有单要你的组在前，其余按最近有变化的在前。
  - 组和组之间用留白分开，组内靠竖线串起，不再套一层框（`design-judgment.md`：不用框做分隔）。
- **一个包重派过**：组和依赖图只算它最新的一单（`dispatch_plan.derive` 已经这样算"完成"）；大卡里列出以前的尝试（第几次、结果、在哪台 Hive、时间），不再各占一张卡。
- **最近完成一节**：完成的计划是一行（今天的 `PlanDoneLine`），它的单不再一张张列；零散单照旧。
- **删掉重复**：Canvas 的"计划"一节和 Running 合成一个：计划组就在 Running 里，属于某个计划的单不再出现在 Running 的单卡里。
- **Swarm Out 总面板**：同样的分组（用 4.2 的全局查询），组的标题后面用浅色标出派单会话（本会话 / 其他会话；会话的 tab 标题拿得到就写标题）。
- **数字**：组的标题行只写一种进度（`3/5 完成`），不再另放计数徽章和进度条。

### 4.4 受影响的文件

| 层 | 文件 |
|---|---|
| CLI | `backend/scripts/swarm_out.py`（`_dispatch_many` 改走计划；参数 `--title`） |
| 后端 | `backend/core/swarm_out_plans.py`（全局视图）、`backend/routers/swarm_out.py`（`/plans?scope=all`；删 `/dispatch/batch`） |
| skill | `backend/skills/s_swarm-out/SKILL.md` 第 4 步 |
| 前端 | `desktop/src/components/swarm-out/RunBoard.tsx`（分组、去重）、`PlanView.tsx`（组标题行的进度、`usePlans` 支持 `scope: 'all'`）、`RunOverlay.tsx`（以前的尝试）、`services/swarmOut.ts`、i18n |

## 5. 验证计划和执行计划

**结束时必须成立的不变量（最终测试集）：**

1. `dispatch-many` 没有标题就拒绝，什么也不派；有标题时写出一份计划，派出的每一单都带这份计划的 `plan` 和各自的 `wp`。
2. `dispatch-many` 和 `plan dispatch` 走同一个计数：同一个包第 4 次被拒，一份计划第 41 次被拒（复用 `dispatch_plan.reserve`，测试只证明 `dispatch-many` 经过它）。
3. 两个面板上，同一单只出现一次：属于计划或 Swarm Run 的单不再有自己的 Running 卡。
4. 分组只看 `plan` / `parent_run`：两单标题一样但 id 不同，分在两组；没有 id 的单各自一组。
5. 一个包派了两次，组里只算最新一单；它的大卡列出前一次。
6. 组里有一单 `waitsOnPerson` 时，组的那一行是琥珀色，且排在最前；组里只有等 agent 或等 Hive 的，不变色。
7. 总面板用 `GET /plans?scope=all` 拿到其他会话的计划；Canvas 只显示本会话的。
8. `/dispatch/batch` 删掉后，仓库里没有调用方（grep 测试或删掉的路由返回 404）。

**每一部分谁先谁后：**

| 部分 | 内容 | 等谁 |
|---|---|---|
| P1 | 4.1 CLI 和 skill | 无 |
| P2 | 4.2 全局查询 | 无 |
| P3 | 4.3 前端分组、去重、大卡里的以前尝试 | P2（总面板）；Canvas 部分不等 |

一次 pipeline run（`full`），三部分是它的三个任务；P1、P2 互不等。评审：正确性专家（分组、去重、计数）；UI 按 `design-judgment.md` 的检查表过一遍 mock 和实现。Feature Map 加一条走查：一次 `dispatch-many` 派两单 → Canvas Runs 里是一组 → 点开一个包 → J 走到另一个包。
