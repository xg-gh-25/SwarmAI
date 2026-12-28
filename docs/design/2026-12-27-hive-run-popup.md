---
title: Hive 任务弹窗重做，会话没动静时自动换 Swarm Out 会话接手
created: 2026-12-27
updated: 2026-12-28
project: SwarmAI
status: r2 design（XG 已看样稿并同意：按样稿实现；会话没动静时自动换会话接手；经一轮零上下文审查，10 条意见都已并入）
tags: [swarm-out, run-card, ui, wake]
related:
  - docs/design/2026-12-27-hive-run-popup-mock.html（样稿：布局、文案、六种状态，以它为准）
  - docs/design/2026-10-31-swarm-out-run-review.md（现在这张卡的命令和按键；本设计取代它 §2.2 的布局）
  - docs/design/2026-11-02-hive-run-decision-record.md（漏斗：没落地的结果从不交给人）
---

# Hive 任务弹窗重做

## 0. 一句话

点开一条 Hive 任务，第一眼看到「谁在处理、要不要我管」，接着是结果，最后才是记录。会话一直没动静时，后端把任务交给 Swarm Out 会话，不再变成人的事。

## 1. 为什么（2026-12-27 在本机量的）

| 观察 | 出处 |
|---|---|
| 735 条任务里 734 条已了结。人打开弹窗多半是看结果，不是做决定 | `GET /api/swarm-out/runs` 按 `stage` 计数 |
| 唯一「等人」的一条，是负责它的会话停了一天半后被标给人的；人打开时那个会话其实已经恢复，正在改同一份代码。弹窗却写「它没动，你来处理」，主按钮是合入修正前的版本 | `core/swarm_out.py:3530` `stamp_needs_person`；`RunOverlay.tsx:539` |
| 同一个状态在一屏里出现 6 处 | 标题标签、五站轨道、漏斗行、Now、why-not、stuck（`RunOverlay.tsx`、`runCard.tsx`） |
| Hive 的最终回复排在整张文件清单后面。最近 80 条里 79 条有回复，全部以一段结论开头 | `DeliverableTab`；各条 `result.report` |
| 点「接受」只是取回来看，却记成一次人的审查，介入次数因此变大 | `routers/swarm_out.py:356` 对任何调用者都 `_recorded(..., "return_prepare")` |
| 合入要点两次，旁边还有一个点不动的实心按钮；看一个文件的差异会关掉弹窗 | `RunOverlay.tsx:599` 的 land 面板；`onOpenVersions` |

## 2. 目标和非目标

**目标**
- G1 状态只说一次，并说清要不要人管。
- G2 结果在第一屏。
- G3 看改动、合入都不离开弹窗；合入一次点击。
- G4 会话没动静时自动换会话接手；没有任何任务因此变成人的事。
- G5 打开查看不算介入。

**非目标**：不改任务列表的布局、本机流水线的卡片（`layout/PipelineRunCard`）、命令的含义和后端给出的 `actions`。

## 3. 后端

### 3.1 换会话接手（`core/swarm_out_wake.py`）

现在：负责的会话每 3 小时再叫一次，最多 `MAX_REWAKES`（3）次；之后 `exhausted` → `stuck` + `needs_person`，再也没人叫它。改成：

1. **叫满 3 次以后不停**：同一状态叫满 `MAX_REWAKES` 次后，改成每 24 小时叫一次，直到了结或记录被清（记录有保留期，所以有尽头）。不论负责人是谁。「叫满」只看次数，不看离上次多久，状态不会每次叫完就闪一下。
2. **换人**：`wake_sessions` 每一轮，对叫满次数的每一条，同时满足下面全部条件时换给 Swarm Out 会话：
   - 离最后一次叫醒已过 `REWAKE_AFTER_S`；
   - 负责的会话确实没动静：`_idle`（不忙、没有排队消息、不在等重启续跑），**没有后台任务**，且最近 `REWAKE_AFTER_S` 内没有任何消息（读会话表的最后一条消息时间；读不到按「有动静」处理）。正在两轮之间干活的会话因此不会被换掉；
   - 负责的会话不是 Swarm Out 会话（`swarm_hub.find()`）；
   - 任务是本机主人的（`run_person(row) == ""`）。
3. **怎么换**：
   - 有 Swarm Out 会话：`swarm_out_actor.adopt(did, hub, previous, "product", STALLED_WHY)`，清掉 `rewake.json` 这一条。**不另发消息**：它对这条任务是「没见过」，现有的叫醒下一轮就会叫它。
   - 没有：用 `swarm_hub.send` 开一个（固定文本，`MARKER` 开头；给 `send` 加上 `row_metadata` 参数，聊天里照样显示成一行系统提示；`client_id` 由任务 id 和状态指纹得出，重试不重复），拿到会话 id 后再 `adopt`。
   - `OwnerChanged`：别人刚接手，跳过。
   - 这条任务属于一个派单计划、计划也由同一个旧会话负责：计划和它名下**所有未了结的任务一起换**，否则计划的下一批没人派。
4. **接手的人必须知道前情**：提醒从负责人记录得出（`owners.json` 里 `by: product` 且有 `from`），不靠某一条消息。只要还由接手者负责，`swarm_out_follow.digest` 的这一行和每次再叫都带上：先读原会话在这条任务上做过什么（写出可用的命令）；它若改过代码（工作树、分支），从那里接着做，**不要直接合入 Hive 交回的版本**；它若在等人回答，就在这里问。
5. **旧会话必须知道自己被换掉**：它下一次的 digest 里出现一次「这条任务已转给 Swarm Out 会话，不要再改它的代码；若人在这里要你继续，用 `adopt` 接回」。`adopt_blocker` 相应放行一种情况：当前负责人是 `by: product` 换上的，且 `from` 就是这个会话。
6. **谁算没有进展**（`stamp_needs_person`）：叫满次数，且负责人就是 Swarm Out 会话 → `stuck = True`，不标给人。叫满次数、但不能换（任务是另一个人的，或不知道是谁的）→ 照旧 `stuck` + `needs_person`，否则没人看得见。叫满次数且 `cleanup_soon`（3 天内清掉记录，没合入的提交会丢）→ 不论谁负责都标 `needs_person`。

### 3.2 `GET /api/swarm-out/runs/{id}/owner`

弹窗打开时每 5 秒读一次，只读内存和一次有界的数据库查询，不进 `/runs` 快照：

```json
{"owner": {"session_id": "…", "title": "…", "hub": false, "busy": true, "waiting_input": false,
           "said": "最后几个相关测试过了。", "said_at": "2026-12-27T04:58:57Z",
           "handed_over": {"at": "…", "from_session": "…"}}}
```

- 没有负责会话，或会话已不存在：`{"owner": null}`。
- `busy`：`SessionRouter.is_busy`，或有后台任务。`waiting_input`：会话正停在一个等人回答的提问或批准上（`WAITING_INPUT`；`is_busy` 也把它算忙，必须分开说）。
- `said`：该会话最近一条助手消息里的最后一段**文字**（不含思考、工具输入和输出），首行，最多 200 字；没有就 `null`。它可能在做别的事，所以界面只把它当「会话刚说」引用，不当成这条任务的进展。
- `handed_over`：负责人记录是 `by: product` 时的时间和原会话，否则 `null`。
- 只给桌面（`_require_desktop`），与同文件其他只读路由相同。

### 3.3 查看不是决定

- 人调用 `return/prepare` 不再写决定记录；代理的照旧。
- 已有的旧记录：`swarm_out_record.entries` 略过 `by == "person"` 且决定为 `review` 的条目，于是漏斗、介入次数、决定列表同时修正，不改文件。人真正合入时有 `land` 记录，漏斗的「已审查」仍由它得出。

### 3.4 需要细看的文件

`GET /runs/{id}/result` 增加 `reviews`：每个已取回过的仓库 `{url, key, tip, protected_files, status}`，读 `hive_return` 已有的状态文件；没取回过的不列。不为此去取回。

### 3.5 文档

`backend/skills/s_swarm-out/SKILL.md` 里「三次之后等人」的说明改成换会话接手；`swarm_out_wake` 模块说明同步。`SKILL.md` 另加一小段：接手别的会话的任务时怎么做，被换掉后怎么接回（3.1 第 4、5 点）。

## 4. 界面

样稿是准的。下面只写样稿看不出来的规则。

### 4.1 状态（一个纯函数，按顺序取第一个命中）

| # | 条件（全部来自后端） | 语气 | 第一句（中文；英文同义） |
|---|---|---|---|
| 1 | `waitsOnPerson` 且 `cleanup_soon` | 琥珀 | 3 天内会清掉这条任务的记录，没合入的提交会丢（没有提交时：…交回的内容会丢） |
| 2 | `stage` 为 `accepted` / `closed` | 绿 / 灰 | 已完成，已合入本机 main ／ 已完成 ／ 已丢弃 ／ 已撤回 ／ 已过期 ／ Hive 已不在；还在等文件或经验时副句说明 |
| 3 | `funnel.ask.state == open` | 琥珀 | 等你决定：已经合入的改动留着，还是撤回 |
| 4 | 等人，且有 `phase == waiting` 或被拒绝要重答的提问 | 琥珀 | 等你回答一个问题，答完它会接着做 |
| 5 | 等人的其他情况（`waitsOnPerson`） | 琥珀 | 按主命令说：等你合入／等你验收／已停止，等你决定 |
| 6 | `stuck` | 紫，不呼吸 | Swarm 试过多次，还没有进展；副句：每天会再试一次，你也可以在这里处理 |
| 7 | `state == unknown` | 灰 | 暂时读不到这台 Hive；副句：上次读到的状态，负责的会话会检查 |
| 8 | `running` | 蓝，呼吸 | Hive 正在{阶段}，第 n 步，共 m 步；没有阶段时「Hive 正在运行」；副句是 `live_now.text` 和读取时间 |
| 9 | `owner.waiting_input` | 琥珀 | 派出它的会话在等你回答；右侧按钮打开它 |
| 10 | 没有会话负责（`needs_person` 不是布尔值） | 灰 | 没有会话在跟进这条任务；副句：你可以在这里处理 |
| 11 | 其他（会话负责） | 紫；`owner.busy` 时呼吸 | 忙：不用你处理：派出它的会话正在工作，接下来由它{审查／合入／判断／撤回／回答／决定怎么继续}。闲：不用你处理：接下来由派出它的会话{…}，SwarmAI 会叫它。换过会话：不用你处理：原来的会话没有动静，已转给 Swarm Out 会话接手 |

- 「派出它的会话」：`owner.hub` 时说「Swarm Out 会话」。
- 第 11 行副句：有 `said` 时「会话刚说：“…” · 2 分钟前」，否则等了多久。
- 第 11 行右侧按钮打开那个会话：`overlayRegistry` 的 `resumeSession`（`NeedYouOverlay` 的用法），`owner.hub` 时用 `showSwarmOut`。打不开就不画按钮。
- 为什么停（`why`）、怎么结束的（非正常结束）、还差什么（`why_not`）、「已回答，等 Hive 接收」、后台任务还在跑，都并进副句，不另起一行。发回修改正在发送时，副句换成现有的发送步骤和失败原因（`rerunSending`）。

### 4.2 结果

- **结果** = `report` 开头到第一个空行（遇到标题、列表、表格、代码块也停），用现有的 Hive 内容渲染（`RemoteContentContext` + `MarkdownRenderer`）。「展开完整回复」就地显示全文；全文里收尾的 `left`、`next-steps` 块不重复显示。
- **还没解决** = 回复结尾的 `left` 块，用 `pages/chat/turnView.ts` 里已有的解析。没有就不画这一栏。
- **为什么算完成** = 已完成时，最近一条 `accept` / `keep` 决定的 `why`；没有就不画。
- **完成标准**：按 `;`、`；`、换行拆，不按逗号拆。
- 交回的文件（`work.files`）仍用聊天的文件行，放在「改动」前面，点开进 Canvas。
- 没有结果、读取失败、结果出错：保留现有文案和重试。

### 4.3 改动

- 概览：`reviews[].protected_files` 列在最前，标「需要细看」；其余按「代码」「测试」折叠，各带总行数。是不是测试只看路径，要适用于任何语言（`tests/`、`test/`、`__tests__/`、`spec/` 目录；`test_*`、`*_test.*`、`*.test.*`、`*.spec.*`、`*Test.*`、`*Tests.*` 文件名）。
- 「逐个查看」或点任一文件，弹窗主体换成左文件、右差异。进入时先 `returnFile` 读差异；只有回 409（还没取回），或取回的版本落后于结果且后端给了 `accept: land` 时，才 `returnPrepare` 再读。已合入的任务取回会被拒绝，所以绝不先取回；它的文件清单用 `work.repos[].files`。二进制、太大、读取失败显示在右侧。多个仓库按仓库分段。
- 差异复用 `FileEditorCore` 的行差异渲染（只读），只显示改动处前后各 3 行，中间折叠可展开。
- 合入在这一页的底部，一次点击：依次合入每个可合入的仓库，全部成功即完成；失败的显示原因和「重新取回」「我已手工合入」。只有等人时是实心按钮；会话忙时旁边写「会话正在工作，现在合入的是 Hive 交回的版本」。基线被改写、检出有未提交改动等提示（`ReturnPanel` 现有的五种）都保留。
- 弹窗不再打开 Canvas 的「版本文档」。它没有别的来源（`utils/fileVersions.ts`），连同 `FileViewer` 里的 `versions` 分支、`useCanvasHost.ts` 的监听和它们的测试一起删掉。

### 4.4 底部按钮

只画后端 `actions` 里有的，位置固定：左边丢弃；右边依次打开 Hive 会话、停止、发回 Hive 修改、接受类。最多一个实心，且只在等人时出现。

- `accept`：`land` 变成概览里的「逐个查看」和改动页的「合入本机 main」；等人时底部另有实心「查看并合入…」。`verdict` →「接受」；`manual` →「我已手工合入…」（先确认）。
- `answer`（hint）不是按钮：有卡片时 W 键跳到卡片；没有卡片时写「它的问题在 Swarm Out 里回答」和打开按钮。`open_session` 的 `read_only` 变体写「打开 Hive 会话（只读）」。
- `keep` 一次点击，旁边的「补一句」展开可选的说明；`revert`、`rerun`、`discard` 在底部就地展开输入或确认，不弹窗，写了一半时不被 J/K、点外面或 Esc 之外的操作丢掉（现有规则）。
- 提问用现有的 `SwarmOutWaitCard`，提交按钮在卡片里，底部不重复。
- 按键不变：A R S O W ⇧D J K Esc ⌘↩。A 在 `land` 时先进改动页，在改动页再按才合入。

### 4.5 右侧

- **进度**：派出、Hive 上、带回本机、审查和修正、合入本机、判定；答复或文档类任务没有「合入本机」。时间取自 `sent_at`、`result.ended_at`、漏斗各关；没有时间就不写。同一个包的多次尝试、已合入后的推送和 CI（`ShipChip`）放在这一栏。
- **自动检查**：各状态计数；`errored`、`not_seen`、`unknown`、`no_build_dir`、`pre_existing` 用琥珀色并列出名字。「已跑」不写成「通过」。
- **记录**：决定、过程、花费、经验、派发过程，只列有内容的；点开在主区显示现有标签页的内容。

### 4.6 不能丢的

标题旁的 J/K 位置和刷新；所属 Swarm Run（`parent_run`）；计划名只在和任务标题不同时显示；`source_ref`；机器别名（原名在悬停）；弹窗的焦点、层级、Esc、关闭规则；历史、Canvas Runs、Pipelines、Brain 页打开的是同一张弹窗。

「0 turns」和 `mode`、`profile` 不再显示在标题行。

### 4.7 代码形状

`RunOverlay.tsx` 只留外壳；内容和数据读取在 `run/RunBody.tsx`，弹窗和 run 自己的页共用（`2026-12-28-swarm-out-and-settings.md`），拆成：状态（纯函数 + 状态条）、结果列、改动页、右侧栏、底部操作。被取代的 `DispatchHero`、`NowLine`、`CommandPanel`、`ReturnPanel`、`FunnelLine` 等没有其他使用者就删，不留旧路径。文案进 `en.json` / `zh.json` 两份；只用主题变量和现有按钮类，浅色深色都要对。任务板和 Pipelines 里 `stuck` 的文案同步改（`RunBoard.tsx:385`、`layout/pipelineRows.ts:131`）。

## 5. 验证

| 不变量 | 怎么证明 |
|---|---|
| I1 忙着的、有后台任务的、3 小时内有过消息的会话不会被换掉；真没动静且叫满 3 次的会换，只换一次 | 后端测试，假路由器控制忙闲 |
| I2 换会话后：负责人、计划和它的未了结任务、计数、决定记录都对；接手者每次被叫都看到前情；旧会话看到一次通知，并能接回 | 后端测试 |
| I3 Swarm Out 会话也没动静时不标给人，且仍每天叫一次；不能换的、记录快清掉的标给人；叫完那 3 小时里标记不闪 | 后端测试 |
| I4 人打开、看改动不增加介入次数；旧记录也被修正；人合入仍算 | 后端测试 |
| I5 4.1 每一行一个用例，且每种状态只有一处说状态 | 前端测试 |
| I6 最多一个实心按钮，只在等人时出现 | 前端测试，遍历所有状态 |
| I7 看差异、合入都不关弹窗；已合入的任务也能看改动；多仓库部分失败时说得清 | 前端测试 |
| I8 右侧和主区在 1240、900、600 宽都不溢出 | 本机用真实数据看 |

每个测试撤掉对应实现要变红。功能回放（`.swarmai/features`）补一条「打开一条已完成的任务 → 看结果 → 看改动 → 返回 → 关闭」。

## 6. 执行

两部分同时做，文件不重叠，互不等待：**后端**（§3，`backend/`）和**界面**（§4，`desktop/`、`.swarmai/features/`；按 §3 的接口写，测试用假数据）。都合入后在本机构建，用真实数据验收。
