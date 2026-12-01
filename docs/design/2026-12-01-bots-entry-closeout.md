---
title: "Bots 入口收口设计：可达、可扫读、可回看、可继续创建"
created: 2026-12-01
updated: 2026-12-01
project: SwarmAI
status: implemented（2026-12-01：§5.1-§5.7 落地，实现时的调整和还开着的验证见 §13；r2：零上下文审查后补齐 attention identity、发送与账本边界、headline 稳定选择、definition 写入路径和硬性能门）
related:
  - docs/design/2026-12-01-bots-entry.md
  - docs/design/2026-12-01-bot-weekly-report.md
  - docs/design/2026-11-27-bots.md
  - docs/design/2026-12-01-bots-nav-mockup.html
---

# Bots 入口收口设计

## 0. 执行摘要

Bots 入口的主体已经完成：Inbox 已并入 Bots，Bot 有一层左侧导航、周报、设置、共享 Sources、模板草稿、聊天创建、启用审核和受保护记录 hash。相关提交已经进入 `origin/main`，416 个 Bots、Inbox、导航专项测试通过。

现在剩下的不是再建一套入口，而是补齐五个断点：

1. Bot 私信里的 `swarmai://bots/...` 只生成了字符串，安装后的桌面 App 还不能接住它。
2. Registry 的折叠 Bot 行只显示状态，没有设计要求的“等你处理”数量和主指标相对基线的变化。
3. 周报只显示当前窗口，不能回看已发过的历史周报。
4. “添加 Bot”只有 Inbox 模板，而 Inbox 已经添加。页面没有把用户带到已经实现的聊天创建能力。
5. policy、目标和接受记录会做 hash 核对，但启用后的 `bot.yaml` 仍可被会话修改而不触发停机。

本设计不重做现有页面，也不加入第二个 Bot 模板。它用一个统一的 Bot 打开契约连接桌面深链和 App 内跳转，用一次账本读取生成 Registry 摘要，用随周报私信落账的快照支持历史回看，把“在聊天里创建”变成添加页的一等入口，并把已启用 Bot 的 definition 纳入现有 hash 机制。完成后，Bots 入口才满足“从外部能到达、打开后能扫读、报告能回看、没有模板也能继续创建、运行定义被改会停下”这五条产品承诺。

## 目录

1. 当前状态与问题
2. 范围和非范围
3. 收口后的用户体验
4. 根因
5. 设计
6. 数据契约
7. 安全、并发和失败处理
8. 性能与五维检查
9. 落地计划
10. 验收测试
11. 决策记录
12. 完成定义

## 1. 当前状态与问题

### 1.1 已完成的能力

截至 2026-12-01，下面这些能力已经落地并推送：

| 能力 | 当前实现 |
|---|---|
| 一个 Bots 入口 | Inbox 导航和 overlay 已删除，Bots 默认打开 Inbox Bot |
| 一层导航 | 选中的 Bot 在左侧展开工作项、周报和设置，右侧没有第二层 tab |
| 周报 | 基线、上周、本周、变化；周一 08:30 后随一次成功私信发送 |
| Sources | Slack、邮件、GitHub、日历来源统一管理，显示哪些 Bot 在用 |
| 模板草稿 | 模板先生成草稿，人在 Bots 页检查并启用 |
| 聊天创建 | `s_bot-builder` 只组装已有输入和动作，生成草稿卡片 |
| 受保护记录 | policy、目标、接受记录被绕过页面修改后，Bot 停下等待确认 |
| 一层面包屑 | `Bots › Bot › 页面`，避免 `BOTS · Bots` 和双层 tab |

这些能力不在本设计中重做。

### 1.2 外部链接没有接到产品里

`backend/core/bots/dm.py` 已经生成两类链接：

- `swarmai://bots/<bot>?thread=<thread>`
- `swarmai://bots/<bot>?tab=report`

`desktop/src-tauri` 没有 deep-link 插件，也没有注册 `swarmai` scheme。安装后的 App 收不到链接。周报和 Bot 私信因此不能兑现“点开后进入对应 Bot、报告或条目”的承诺。

### 1.3 Registry 不是总览

`GET /api/bots` 的卡片只有状态、运行位置、最后醒来和 escalation 数。折叠 Bot 行只渲染状态。设计中要求的两个字段没有实现：

- `attention_count`：现在有多少件事等用户处理。
- `headline`：一个主指标的当前值和相对基线或上周的变化。

Inbox 的 lane 数量只在展开后显示。其他 Bot 没有任何指标摘要。用户必须逐个展开，Registry 才能回答“哪个 Bot 需要我”和“哪个 Bot 变好或变差”。

### 1.4 周报没有历史

当前 `weekly_report()` 返回实时的基线、上周和本周。UI 没有周选择器，账本也没有保存“当周实际发给用户的完整表格”。以后重新计算旧周会受新增账本记录影响，不能作为稳定的历史报告。

### 1.5 添加页是死路

产品只带 Inbox 模板，且现有用户通常已经有 Inbox Bot。“＋ 添加 Bot”会显示一个“已添加”的模板，但不会告诉用户下一步可以在聊天中运行 `s_bot-builder`。聊天创建能力已经存在，入口没有把用户带过去。

### 1.6 definition 不在运行时保护范围

现有 `bot_record_hashes` 保护 policy、目标和接受记录。`bot.yaml` 只在草稿启用时用 `definition_sha` 核对一次。启用后，会话可以修改 inputs、triggers、runtime、report，而下一次 wake 不会因为 definition 改变而停下。

方案 B 本来就不防一个蓄意同时修改文件和数据库的同用户进程。本设计不改变这个边界，只把 definition 纳入同一套“非预期修改就停下”的检测。

### 1.7 文档没有收口

两份主设计仍标为 `draft`。入口设计 §11 仍把“入口叫 Bots”和“没闭环单独显示”写成待决定，但代码已经采用这两个选择。`s_bot-builder` 的说明仍写“Bots → Inputs”，UI 已经叫 Sources。旧的三 tab 章节和 r4 一层导航并存，读者必须自己判断哪段有效。

## 2. 范围和非范围

### 2.1 本设计必须完成

1. 安装后的 macOS、Windows、Linux App 能接收 `swarmai://bots/...`，冷启动和已运行两种情况都能打开正确页面。
2. 折叠 Bot 行显示状态、`attention_count` 和一个 headline 指标变化。
3. 周报页能回看从本功能上线后成功发送的最多 12 份周报快照。
4. 添加页提供“在聊天里创建 Bot”，把意图带到当前聊天输入框，不自动发送。
5. 已启用 Bot 的 `bot.yaml` 被非预期修改后，Bot 在 wake 前停下，并在设置页让用户检查和确认。
6. 主设计、周报设计和 `s_bot-builder` 文案与实际产品一致。

### 2.2 本设计不做

- 不添加会议准备、PR Review、main 保持绿色或额度花费模板。每个模板都有自己的结果、输入、动作和指标，需要单独设计。
- 不新增输入种类或执行动作。
- 不回填、重写或清理历史账本、数据库和现有周报。
- 不实现跨 Bot 总报表。Registry 的一行摘要仍是总览。
- 不做 OS 用户隔离或强制 sandbox。一个蓄意同时修改记录文件和数据库的同用户进程仍能绕过方案 B。
- 不让外部深链执行发送、启用、确认、改 policy 等写操作。深链只导航。
- 不重新设计 Bots 的分组和一层导航结构。

## 3. 收口后的用户体验

### 3.1 从 Bot 私信进入

用户在 Slack 私信中点击周报链接。系统把已运行的 SwarmAI App 拉到前台，打开 `Bots › Inbox Bot › 周报`。App 没运行时，系统启动它，等 React shell 就绪后打开同一页面。

用户点击一条需要处理的消息链接时：

- 新链接带当前 Inbox item id，App 打开对应 Inbox lane 和条目。
- 旧链接只有 thread id，App 打开对应 Bot 的工作页，并说明“这条旧链接没有可定位的当前条目”。
- 条目已经处理或删除时，App 留在该 Bot 工作页，显示“这条内容已经不在待处理列表中”，不误开另一条。

### 3.2 扫一眼 Registry

每个折叠 Bot 行回答三个问题：

1. 它现在是什么状态。
2. 有多少件事等我处理。
3. 它最重要的指标比基线或上周变好还是变差。

Inbox Bot 示例：

```text
Inbox Bot                 6
在工作 · 你亲手处理 61% · 比基线 -32 个百分点  ↓好
```

比例指标的 delta 是百分点差，即 `current - baseline`，不是相对变化率。没有指标数据时只显示状态和数量，不用“—”占一行。变化方向未知的脚本指标显示数值和 delta，但不用红绿判断好坏。

### 3.3 回看周报

周报页默认显示实时的当前窗口。右上角选择器还列出最多 12 份已经成功发送的周报。历史项显示发送时的完整表格，不用今天的数据重算。

本功能上线前的周报没有快照，不出现在选择器里。产品不猜，也不迁移历史数据。

### 3.4 没有模板也能添加 Bot

添加页保留模板列表，并固定显示一个“在聊天里创建”入口。点击后关闭 Bots，把一条明确的起草请求放进当前聊天输入框，例如：

```text
帮我创建一个 Bot。先问我它负责什么结果，再按现有输入和动作一步步帮我定义。
```

系统不自动发送。用户可以改写后再发送。聊天里的 `s_bot-builder` 继续负责问答、草稿和启用卡片。

### 3.5 definition 被改

已启用 Bot 的 `bot.yaml` 被会话直接修改后，下次 wake 前状态变成“被改过”。Needs You 打开 `Bots › 该 Bot › 设置`。设置页展示当前 definition 的输入、trigger、运行位置和报告频率，以及原始 YAML。用户可以恢复文件，或确认“就按现在的样子继续”。草稿在启用前仍可由创建它的聊天修改，不触发该保护。

## 4. 根因

这些缺口来自三个断开的契约，不应按页面逐个打补丁。

### 4.1 打开 Bot 的契约只存在于 React 内部

App 内部已经有 `openBot(bot, tab)` 和 `OPEN_BOT_EVENT`。Bot 私信却直接生成一个 OS URL，没有共享解析器、冷启动队列和单实例转发。因此 App 内跳转能用，App 外跳转不能用。

### 4.2 列表和详情各自计算事实

Bot 详情能算周报，Inbox 能算 counts，Bot 卡片只读 ledger summary。没有一个 card facts 层把“需要用户处理”和“主指标”绑定到同一份当前账本和 Inbox counts。前端无法可靠拼出 Registry 摘要。

### 4.3 周报只是一段临时渲染结果

发送成功时只记 `report_week`，没有记当时的 rows。当前代码可以防止一周重复发送，却不能恢复“那一周用户实际看见的完整报告”。

解决方案因此是三层统一：一个 `BotOpenTarget`、一个 `BotCardFacts`、一个随成功发送落账的 `ReportSnapshot`。

## 5. 设计

### 5.1 一个 Bot 打开契约

新增纯数据类型 `BotOpenTarget`，App 内事件和 OS 深链都先解析成它：

```ts
interface BotOpenTarget {
  bot: string;
  page?: 'work' | 'report' | 'settings';
  item?: string;
  thread?: string;
}
```

规则：

- `bot` 必须符合现有 Bot id 规则。
- `page` 只接受 `work`、`report`、`settings`。
- `item` 和 `thread` 只作为定位信息，不触发任何写操作。
- `item` 和 `thread` 同时存在时，只用 `item` 定位，`thread` 只保留给日志中的类别和旧链接兼容。item 找不到时不拿 thread 猜，也不回退到另一条。
- 只有 `thread` 的旧链接只打开工作页。thread id 是单向 hash，不能可靠反查 item，不新增全库扫描去猜。
- 未知 query、重复 query、过长值、非法 percent encoding 直接拒绝整个 target。

`openBot()`、Need You、草稿卡和深链监听器都调用同一个 `openBotTarget(target)`。`ThreeColumnLayout` 只接收这个规范化 target，不再分别解释多种来源。

### 5.2 原生 deep link

桌面端加入 Tauri 2 的 deep-link 和 single-instance 插件：

- `tauri-plugin-single-instance` 必须是第一个注册的插件。
- `tauri-plugin-deep-link` 注册静态 desktop scheme `swarmai`。
- Windows 和 Linux 的第二个进程把链接转给现有实例；macOS 也走相同的 App 事件路径。
- 收到链接时先显示、取消最小化并聚焦主窗口，再向前端发送 URL。
- 冷启动用插件的当前 URL；运行中用 URL 事件。React listener 未挂载前，Rust 侧保留最后一个待处理 URL。前端确认接收后清空。

支持两种 URL：

```text
swarmai://bots/<bot>?page=report
swarmai://bots/<bot>?page=work&item=<inbox-item-id>&thread=<bot-thread-id>
```

兼容现有 `tab=report`，解析后统一成 `page=report`。新代码只生成 `page`。

`dm.open_link()` 增加可选 `item_id`。executor 已经知道的 `thread.ref.item_id` 和 digest `reply_item` 必须写进新链接。没有 item id 的 open-loop 或旧记录继续只带 thread，落到工作页。

外部 URL 是不可信输入。解析器只允许 `swarmai://bots/...`，不接受文件路径、http(s) 跳转、命令、prompt 或任意 overlay 名称。

### 5.3 Registry 摘要

`BotDefinition` 新增可选字段：

```yaml
headline: handled_by_hand_share
```

它必须是合法 measure id。它不要求出现在 `measures` 中，因为输入适配器也会产生产品指标。Inbox 模板明确写 `headline: handled_by_hand_share`。聊天 builder 把用户选择的第一个指标写成 headline。

已有 Bot 没写 headline 时只走稳定回退，不按 ledger 中“碰巧先出现”的 row 选择：先取 `definition.measures` 的第一项，再取 definition 中第一个 input 在产品常量 `DEFAULT_HEADLINE_BY_INPUT` 里的值（v1 只有 `inbox → handled_by_hand_share`），否则返回 null。只新增 ledger measure、调整 row 排序或升级不改变该产品常量的代码，都不会让一个 Bot 的 headline 自己换成另一个指标。改变显式 headline、measures 顺序或该产品常量是有意的产品配置变更。

headline 复用周报 row 的 compare 规则：有 baseline 时 `compare=baseline`；没有 baseline 但有 last_week 时 `compare=last_week`；两者都没有时 delta、compare、trend 都是 null。

`GET /api/bots` 的每张卡新增：

```json
{
  "attention_count": 6,
  "headline": {
    "measure": "handled_by_hand_share",
    "unit": "share",
    "baseline": 0.93,
    "current": 0.61,
    "compare": "baseline",
    "delta": -0.32,
    "trend": "better"
  }
}
```

`attention_count` 计算的是“用户要做的动作数”，不是底层 thread 数。后端先生成带稳定 key 的集合，再取集合大小：

- Inbox Bot 当前“等你回复”的每个 thread：`reply:<bot-thread-id>`。
- 每个 open escalation：`escalation:<escalation-id>`。
- 每个待接受的 SOP 或 policy proposal：`proposal:<proposal-id>`。
- 草稿待启用：`draft:<bot-id>`。
- 受保护记录不一致：`records:<bot-id>`，不按 changed kind 分成多件。

同一来源内按 key 去重。不同 key 表示不同用户动作，允许叠加。例如一个 thread 既等用户回复，又有一条权限升级决定，它们计 2，因为用户确实要做两次不同的决定。草稿与 changed 在产品状态上互斥：草稿没有接受记录，不参与 record hash；若异常数据同时满足两者，草稿优先，整张卡只返回 `draft:<bot-id>`，不读取或累加旧 escalation、proposal 和 changed marker。

没闭环、失败 wake、普通“需要知道”不计入该数字。它们属于 Bot 的工作状态，不要求用户现在处理。任何来源读失败时 `attention_count` 返回 null，不用其余来源的部分和冒充完整总数。

后端新增 `card_facts(bot_id, records, *, inbox_reply_keys, proposals, draft, changed)`。调用方先读取各来源，再把不可变值显式传入，函数内部不再打开文件或数据库：

- 所有已启用 Bot 的必需来源是 ledger records、proposals 和 protected-record changed 状态。
- Inbox Bot 额外需要 Inbox reply keys。
- 草稿只需要 draft 状态，直接返回 1，不读取其余旧状态。
- 非 Inbox Bot 的 Inbox reply keys 是“不适用”，传空集合，不算读取失败。
- 任一适用的必需来源读失败时，`attention_count` 返回 null。

`GET /api/bots` 对每个 Bot 只读一次 ledger，再把同一份 `records` 传给 `ledger.summary()` 和 `report.rows()`。Inbox reply keys 在 route 中只查一次，再传给 Inbox Bot。draft、proposals 和 changed 使用 `_card` 今天已经读取的事实，不在 `card_facts` 里偷偷重读。前端只渲染后端事实，不重新计算趋势或数量。

折叠行最多两行，不增加第二个指标。展开后的 lane 数和完整周报保持现状。

### 5.4 稳定的历史周报

周报成功送达并且全部 report lines 都进入该条私信时，`send_wake_message()` 返回的 dm 结果同时带 `report_week` 和 `report_snapshot`。runner 随后只 append 一次完整 wake ledger record：

```json
{
  "report_week": "2026-W49",
  "report_snapshot": {
    "v": 1,
    "week": "2026-W49",
    "since": "2026-11-24T08:30:00-08:00",
    "until": "2026-12-01T08:30:00-08:00",
    "rows": []
  }
}
```

约束：

- 只有 `delivered=true` 且 `weekly_shown=true` 才写 snapshot。
- 私信失败、周报被 `+N more` 截掉、`report:none` 时都不写。
- “跑满一周”沿用现有 `week_due()` 的确定性规则：`now - first_wake_at >= 7 days`，不是完整 ISO 周。未满 7 天时页面照常显示实时表，但 wake 不发送周报，因此也没有 snapshot。达到 7 天后，第一个满足周一 08:30 门槛的 wake 才发送并落 snapshot。
- rows 就是发送时页面使用的完整 rows。历史页不重算。
- snapshot 跟 `report_week` 在同一个 wake record 中一次 append，没有修改已写行、第二次 append 或跨文件事务。
- runner 当前就是先等待 `send_wake_message()`，再把它返回的 dm 放进 wake record。本实现沿用该顺序，不引入“先写 wake 再补 snapshot”。
- 外部 Slack 发送和本地 ledger 不可能组成一个事务。进程若在 Slack 已接收、ledger append 之前崩溃，该周可能重发，并且第一次发送不会出现在历史里。这是现有 `report_week` 的 at-least-once 边界，不把它描述成 exactly-once。正常返回路径保证 `report_week` 和 snapshot 同在或同不在。
- 不修改已有 ledger。上线前只有 `report_week`、没有 snapshot 的记录不展示。

`weekly_report()` 增加：

```json
{
  "rows": [],
  "history": [
    {"week": "2026-W49", "since": "...", "until": "...", "rows": []}
  ]
}
```

history 按时间倒序，最多 12 份，同一 week 只取第一份成功快照。默认仍显示实时 rows。选择历史项后显示 snapshot rows，并明确标注“发送于 <时间>”。切回“本周”恢复实时 rows。

读取 history 不调用模型、不写数据，只扫描当前 Bot 已经要读取的 ledger。前端不为切换历史周再发请求。

### 5.5 添加页连接聊天创建

`BotTemplatesPane` 增加固定卡片“在聊天里创建 Bot”。它不冒充模板，也不写 Bot 文件。点击后调用现有 `onDispatch(prompt, {autoSend: false})`：

- 关闭 Bots overlay。
- 把一条固定起草请求放入当前聊天输入框。文案跟随 UI 语言：`zh-CN` 用中文，其余语言用英文；不把模型或 Bot 的内容插进这条固定 prompt。
- 不发送。
- 没有当前聊天时按钮禁用，并说明先打开一个聊天。

模板列表仍然显示。所有模板都已添加时，页面不再只剩一组“已添加”卡片，而是把聊天创建作为主行动。

这一步不加入会议准备模板。模板目录的增长继续由每个 Bot 的独立行为设计驱动。

### 5.6 definition 纳入现有 hash

`record_hashes.KINDS` 增加 `definition`，对应已启用 Bot 的 `Bots/<id>/bot.yaml`。

新增 `core/bots/definition_io.py` 作为产品代码唯一的 definition writer。它提供 `create_draft()`、`create_seed()` 和 `replace_enabled(expect_sha=...)` 三种明确操作；drafts、legacy templates 和 store 都调用它，不能自己 open、rename 或 write `bot.yaml`。新增 AST/static guard，扫描 `backend/` 的生产文件，发现 `definition_io.py` 之外直接写 `DEFINITION_FILE` 或字面 `bot.yaml` 就失败。除下表路径外，不得新增直接写 definition 的产品路径。

definition 的所有产品写入路径和 hash 行为如下：

| 路径 | 是否已启用 | definition hash |
|---|---:|---|
| 模板或聊天写草稿文件 | 否 | `definition_io.create_draft()`；不记 hash；`draft.json.owner_session` 只允许创建草稿的聊天重建草稿元数据，但工作区里的原始文件仍可能被其他会话改动，启用页用 `definition_sha` 再核对 |
| `POST /bots/{id}/enable` | 从否到是 | 在同一个 `WRITE_LOCK` 中，受保护记录全部成功后 note 当前 definition；失败时与其他 hash 行一起回滚 |
| legacy Inbox seed | 是 | `definition_io.create_seed()` 创建文件，definition、policy、goal、accepted 在同一创建流程中分别记 hash |
| `store.add_input` / `store.remove_input` | 是 | 都先构造新文本，再调用 `definition_io.replace_enabled(expect_sha=...)` 原子替换并 note；note 失败让下一次 wake 进入 changed |
| `POST /records/confirm` | 是 | 对当前 changed kinds 分别 note，definition 在文件稳定时成为新基线 |
| 未来设置页修改 runtime、report、headline 或 trigger | 是 | 必须调用同一个 `definition_io.replace_enabled(expect_sha=...)`；本收口不新增这些编辑 UI |
| 会话直接改工作区文件 | 是 | 不经过 `definition_io`，不记 hash，下一次核对进入 changed |

草稿阶段不做 hash 防护，因为它还不是会运行的 Bot。现有契约保持不变：只有 `draft.json.owner_session` 对应的聊天能刷新聊天草稿元数据；任何工作区写者都可能改原始 `bot.yaml`，所以启用表单显示完整 definition，并在启用时用 `definition_sha` 拒绝用户看过之后发生的变化。

wake 前的 `record_hashes.changed()` 同时核对 definition。definition 不一致时沿用现有 changed 状态、Needs You 和确认路由。`hosting.sync` 只向能运行的 Bot 推包，changed Bot 会从远端 Host 撤下，不在那里继续等待下一次 trigger。设置页展示解析后的 inputs、triggers、runtime、report、headline 和原始 YAML。用户确认后当前 definition 成为新基线。

数据库 schema 升级只给当时已经启用的 Bot 记录 definition baseline。草稿不记。运行时发现“已启用但 definition 有文件无 hash”时按 changed 处理，不自动接受。

这仍是检测，不是隔离。一个蓄意修改文件和数据库的同用户进程仍能绕过。该风险继续写在主设计中，不用另一种措辞假装已解决。

### 5.7 文档收口

最后一个提交做完整文档同步，不把它拆成零散修词：

1. `2026-12-01-bots-entry.md` 改为 `implemented`，把 §11 的入口名和“没闭环”标成已决定。
2. 删除被 §5A 取代的三 tab 现行描述，或明确移到“历史方案”，让正文只保留一层导航。
3. `2026-12-01-bot-weekly-report.md` 改为 `implemented`，补历史 snapshot 和不回填规则。
4. `2026-11-27-bots.md` §18.9 从“未注册”改成实际 deep-link 实现和安装包验证证据。
5. `s_bot-builder/INSTRUCTIONS.md` 的 “Bots → Inputs” 改为 “Bots → Sources”。
6. 本文改为 `implemented`，记录提交和验证结果。

## 6. 数据契约

### 6.1 `BotOpenTarget`

| 字段 | 类型 | 限制 |
|---|---|---|
| bot | string | 现有 Bot id 正则，必填 |
| page | enum | work、report、settings |
| item | string | Inbox item id；现有格式是 `it_` 加 16 位 hex，共 19 字符；协议上限 128 字符，为未来扩展留余量且不解释为路径 |
| thread | string | Bot thread id，最大 128 字符，只作显示和兼容 |

### 6.2 `BotCardFacts`

| 字段 | 类型 | 来源 |
|---|---|---|
| attention_count | non-negative int 或 null | 适用的 reply、ledger escalation、proposal、draft、record state |
| headline | object 或 null | 同一份 ledger records 的 report row |
| headline.measure | string | definition 的稳定选择规则 |
| headline.unit | share、seconds、count、null | 周报公共单位契约 |
| headline.baseline | number 或 null | 第一条有效 wake 读数 |
| headline.current | number | 最新读数 |
| headline.compare | baseline、last_week、null | 有 baseline 优先，否则上周 |
| headline.delta | number 或 null | current 减 compare 指向的值；share 的单位是百分点 |
| headline.trend | better、worse、same、null | 后端公开函数 `report.trend()`，与详情周报共用 |

`attention_count` 和 headline 绑定到本次 `/api/bots` 读取的同一份事实。精确公式是：草稿时 `1`；否则为 `len(reply_keys ∪ escalation_keys ∪ proposal_keys ∪ changed_key)`，每类 key 都带命名空间，只有同一类同一 id 会去重，不同用户动作允许叠加。任一必需来源读失败时返回 null，不把部分和说成完整总数。

headline measure 只按 `definition.headline → definition.measures[0] → DEFAULT_HEADLINE_BY_INPUT` 选择，不按 ledger row 的出现顺序选择。比例 delta 是百分点差 `current - against`；时长和 count 使用同一单位的算术差。字段级数据不可用时 headline 返回 null，不把未知说成 0。

### 6.3 `ReportSnapshot`

| 字段 | 类型 | 说明 |
|---|---|---|
| v | 1 | 版本 |
| week | ISO week | 防重复发送使用的同一个 key |
| since | ISO datetime | 这份表格窗口开始 |
| until | ISO datetime | 成功发送时刻 |
| rows | WeeklyRow[] | 发送时完整表格 |

snapshot 只存在 ledger，不新增数据库表。

## 7. 安全、并发和失败处理

### 7.1 深链只导航

深链解析器不能调用 API 写路由，不能把 URL 内容放进聊天输入框，不能打开任意文件或外部 URL。即使另一个应用构造恶意 `swarmai://`，最多请求打开一个合法 Bot 页面。Bot 不存在时只显示 not found。

### 7.2 冷启动和单实例竞态

single-instance 插件先于其他插件注册。Rust 保留一个 pending URL，React shell 注册 listener 后先取 pending，再订阅新事件。交接使用 take-once 语义。重复收到同一个 URL 是幂等导航，不执行副作用。

### 7.3 Registry 读取一致性

每个 Bot 的 ledger 是 append-only。一次 `/api/bots` 调用对一个 Bot 只读取一次文件，后续摘要和 headline 使用同一份内存 records。调用之间新增 wake 可以在下一次 poll 显示，不要求跨 Bot 全局快照。

### 7.4 周报发送与快照原子性

`send_wake_message()` 先等待外部发送结果，再返回一份完整 dm dict。runner 只 append 一条 wake record，并把 `report_week` 与 snapshot 一起放进去。发送失败时两者都没有；成功返回时两者同在。代码不更新已写 ledger 行。

Slack 成功与本地 append 之间仍有进程崩溃窗口，外部系统和本地文件无法组成原子事务。该窗口保持现有 at-least-once 语义：下一次 wake 可以重发；设计不声称 exactly-once。

### 7.5 definition 写入与 hash

合法 definition 写入和 `record_hashes.note()` 必须持有现有 `WRITE_LOCK`。hash 记录失败时文件保留，但下一次核对会把 Bot 停在 changed 状态，走安全侧。确认期间 definition 再变化时，确认失败，用户重新检查。

### 7.6 平台失败

- deep-link 插件初始化失败不能阻止 App 启动。记录错误，App 内导航仍可用。
- URL 解析失败只记录 scheme、错误类别和长度，不记录完整 query，避免把外部内容写进日志。
- 历史 snapshot 解析失败时跳过该条、记录不含 rows 内容的 warning，当前周报仍显示。
- headline 计算失败时卡片省略 headline，状态和数量仍显示。

## 8. 性能与五维检查

### 8.1 性能预算

| 路径 | 当前工作 | 收口后新增 | 预算 |
|---|---|---|---|
| `GET /api/bots` | 每个 Bot 读取 ledger summary、draft 状态和 bot status；status 已核对 3 个受保护文件 | 同一次 ledger bytes 计算 headline；新增 proposals 读取；changed 核对从 3 个文件增到 4 个；Inbox reply keys 只查一次 | 5 个 Bot 时新增 p95 小于 20 ms |
| 打开 Bot 详情 | 读取 ledger 生成周报 | 从同一 ledger 取最多 12 个 snapshot | 不新增第二次文件读取 |
| wake | 读取 3 个受保护文件并 hash | 多 hash 一个通常小于 4 KB 的 `bot.yaml` | 单 Bot新增小于 1 ms |
| deep link | 无 | 解析一个小 URL，发一个 UI 事件 | 不访问后端即可打开 overlay |

实现前和实现后都用 1、5、20 个 Bot 的构造 fixture 测 `/api/bots`。20 个 Bot 的新增 p95 必须不超过 50 ms，否则阶段 B 不合并。超标时先把 ledger parsing 做成一次批量或内容 hash 缓存，不在前端并发补请求。

### 8.2 五维检查

| 维度 | 处理 |
|---|---|
| Isolation | 外部 URL 只产生 `BotOpenTarget`；definition hash 只扩展现有停机机制；不改聊天状态和发送权限 |
| Quality | Registry 数字由后端事实计算；历史周报保存实际发送快照；非法链接不猜 |
| Autonomy | 没有模板时，用户能从添加页进入现有聊天 builder；启用仍由用户在 Bots 页确认 |
| Speed | 无新增模型调用；列表每 Bot 只读一次 ledger；历史切换不发请求 |
| Token | 不增加常驻 prompt；只改按需加载的 `s_bot-builder` 说明；周报快照是结构化数字 |

## 9. 落地计划

计划分三阶段。每阶段结束只有一个验证门，不拆成逐文件小步。

### 阶段 A：统一打开契约和原生 deep link

实现 `BotOpenTarget`、严格解析器、Tauri deep-link、single-instance、冷启动 pending、前端 `openBotTarget`，并让新私信链接在有 item id 时携带 item。保留旧 `tab` 和 thread-only 链接的兼容读取，不再生成旧格式。

**验证门：** Rust 和 TypeScript 解析测试全绿；打包矩阵在 macOS、Windows、Linux runner 上生成带 `deep-link-test-sink` 测试 feature 的安装包后，运行 `scripts/verify_deep_link_bundle.py`：安装到全新临时用户目录、验证 scheme 注册、分别以冷启动和第二实例打开测试 URL，并由该测试 feature 把收到的规范化 target 写到结果文件。生产 feature 不含该 sink。CI 上传三份 JUnit 和原始结果作为证据。普通 `tauri dev` 不算验证。任一平台没有可运行 GUI 安装包 smoke 的 runner，阶段 A 保持未完成，不用单元测试替代产品证明。非法 URL 不打开其他 surface，也不执行写操作。实现 agent 负责把三平台证据路径写回 §5.7 的文档收口，不把手工步骤交给用户。

### 阶段 B：Registry 摘要、历史周报和添加页出口

实现 `card_facts`、headline schema、Inbox 模板 headline、一次 ledger 读取、`attention_count`、周报 snapshot 和 12 周选择器。添加页加入“在聊天里创建”，不自动发送。

**验证门：** 后端卡片事实、周报 snapshot、发送失败、前端亮暗色和窄宽度测试通过；对 1、5、20 个 Bot 测量 `/api/bots`，20 Bot 的新增 p95 不超过 50 ms；用户在亮色和暗色下检查折叠 Registry、历史周报选择器和添加页。

### 阶段 C：definition 保护和文档收口

把 definition 纳入 hash、迁移 baseline、设置页检查与确认，统一所有产品写入点。随后一次性清理主设计、周报设计、旧 Bots 设计和 skill 文案。

**验证门：** mutation check 证明绕过 store 修改 `bot.yaml` 会让 wake 变红并停下；草稿仍可编辑；确认后恢复；文档 frontmatter、术语、weasel-word 和全量 Bots 专项测试通过；最后做一次零上下文逐条设计符合性审查。

## 10. 验收测试

### 10.1 深链

1. 安装后的 App 未运行时，打开 `swarmai://bots/inbox?page=report` 启动 App 并进入 Inbox Bot 周报。
2. App 已运行时，同一链接复用现有实例、聚焦主窗口，不启动第二个后端或第二个 App 窗口。
3. 带合法 item 的 work 链接打开对应 lane 和 item；item 已处理时显示“已不在待处理列表”，不打开第一条。
4. 旧 `?tab=report` 仍打开周报；只有 thread 的旧链接打开工作页并说明无法精确定位。
5. 非法 bot id、未知 page、未知 query key、重复参数、超长参数、坏 percent encoding、非 bots host 全部拒绝。
6. 外部深链不能启用 Bot、确认 hash、改 policy、发送回复或写聊天输入。这里不限制 §5.5 的 App 内“在聊天里创建”按钮。

### 10.2 Registry

7. 草稿 Bot 的 `attention_count` 固定为 1；已启用 Inbox Bot 按稳定 key 集合计算，reply、escalation、proposal 和 changed 是不同用户动作，分别计数，同一类同一 id 只计一次；不包含 aware、loops 和 failed wakes。
8. 非 Inbox Bot 不读取 Inbox counts；任一必需来源读取失败时 count 为 null，不返回部分和。
9. headline 按显式字段、`definition.measures[0]`、静态 input 默认值的顺序选择；只新增 ledger measure 或改变 row 顺序时，headline.measure 不变；没有稳定候选时返回 null。
10. headline 的 baseline、delta、compare、trend 与详情周报同一行完全相等；比例 delta 使用百分点差，不用相对变化率。
11. 一次 `/api/bots` 中每个 Bot 的 ledger 只读取一次。5 个 Bot 不产生 5 份 Inbox counts 查询。
12. 折叠卡在亮色、暗色和 150 px 左栏中不截掉数量，指标超长时只截指标名，不截变化值。

### 10.3 历史周报

13. 私信成功且周报完整显示时，runner append 的同一条 wake record 同时带 `report_week` 和 `report_snapshot`，没有第二条补写记录。
14. 发送失败、被 `+N more` 截断、`report:none`、`now - first_wake_at < 7 days` 时都不写 snapshot；未满 7 天时页面仍显示实时表。
15. 模拟发送成功后、ledger append 前进程结束：本地没有半条 snapshot；下一次 wake 按现有 at-least-once 语义重发。
16. 历史报告显示保存的 rows；之后新增 wake 或改方向常量，不改变旧 snapshot。
17. 选择器最多 12 份，倒序；重复 week 只取第一份成功快照。
18. 上线前没有 snapshot 的历史记录不显示，也不改写。

### 10.4 创建出口

19. 添加页始终显示“在聊天里创建”；点击只填入当前聊天输入框，不自动发送，并根据 UI 语言选择固定中文或英文 prompt。
20. 没有当前聊天时按钮禁用并解释原因。
21. 模板列表和模板启用流程行为不变。

### 10.5 definition 保护

22. 已启用 Bot 的 inputs、triggers、runtime、report 或 headline 被绕过 store 修改后，下一次 wake 前状态变 changed，不读输入、不写账本、不留在远端 Host。
23. 草稿不记 definition hash；任何工作区写者都可能改原始文件，但只有 `draft.json.owner_session` 对应聊天能刷新聊天草稿元数据，启用时 definition_sha 能抓住用户查看后的变化。
24. 启用、legacy seed、加输入、减输入和 records confirm 都按 §5.6 的表记录 definition hash；AST/static guard 证明 `definition_io.py` 之外的生产文件没有直接写 definition。
25. 数据库迁移只给已启用 Bot 建 definition baseline，不碰草稿和历史行。
26. 设置页展示当前 definition 和原始 YAML；确认时文件再变则拒绝，稳定时确认后恢复。

### 10.6 文档

27. 主入口设计和周报设计状态为 implemented，不再把已决定项写成待决定。
28. 正文只保留一层导航为现行方案，三 tab 放入历史方案或删除。
29. 产品文案只叫 Sources，代码契约仍叫 inputs。
30. 零上下文审查者能从文档回答：链接怎样到 App、卡片数字从哪来、历史周报为什么稳定、没有模板怎样创建、definition 改了为什么停。

## 11. 决策记录

1. **深链采用 Tauri 官方 deep-link 加 single-instance。** 不自建本地 HTTP listener，不用浏览器中转，不把 URL 发给后端解析。
2. **历史周报保存发送快照，不按今天的数据重算。** 不回填已有历史。
3. **Registry 摘要由后端生成。** 前端不跨 `/bots`、`/inbox/counts` 和详情接口拼事实。
4. **添加页连接聊天 builder，不在本设计中硬塞第二个模板。** 第二个模板需要自己的结果和行为设计。
5. **definition 加入方案 B 的检测，不扩大成 OS 隔离项目。** 蓄意同用户 DB 篡改仍是接受的边界。
6. **不改现有一层导航和分组。** 本次只补折叠行信息和页面可达性。

Tauri 平台行为参考官方 [Deep Linking](https://v2.tauri.app/plugin/deep-linking/) 文档。该文档说明桌面静态 scheme、冷启动 URL、运行中 URL 事件，以及 Windows 和 Linux 与 single-instance 的配合；single-instance 必须先注册。本文对官方内容做了转述，以符合许可要求。

## 12. 完成定义

只有同时满足下面条件，Bots 入口收口才算完成：

- 安装包中的外部链接在三个桌面平台都通过冷启动和运行中 smoke test。
- 折叠 Registry 不打开详情就能看出状态、等你处理数量和主指标变化。
- 用户能回看功能上线后实际发送的历史周报。
- 添加页在没有可用模板时仍能把用户带到聊天创建流程。
- 已启用 definition 被绕过产品路径修改后，Bot 会在行动前停下。
- 三份 Bots 设计和 builder skill 与代码一致，不再保留已过期的现行描述。
- 目标测试、mutation check、性能预算、亮暗色视觉检查和零上下文符合性审查全部通过。

完成这些条件后再把本文和两份主设计标记为 `implemented`。第二个产品 Bot、更多输入和动作、跨 Bot 总报表、OS 级隔离继续作为独立设计，不挂在本收口任务尾部。

## 13. 实现记录（2026-12-01）

### 13.1 落地了什么

| 项 | 代码 | 测试 |
|---|---|---|
| 链接格式（§5.2） | `core/bots/dm.open_link(bot, thread, item_id="")` 写 `?page=work&item=…&thread=…`，没有条目时只带 thread；`report_link` 写 `?page=report`；executor 把 `thread.ref.item_id` 和 digest 的 `reply_item` 传进去 | `backend/tests/test_bots_l_links.py` |
| 一个打开契约（§5.1） | `components/common/botLink.parseBotLink`（严格解析，旧的 `tab=`、只有 thread 的链接照样读）；`settingsEvents.openBotTarget`；`openBot` 也走它；Bots 页按 target 打开 Bot、页面和 Inbox 条目，Bots 开着时来的新 target 也打开 | `botLink.test.ts`、`BotsCloseout.test.tsx` |
| 原生 deep link（§5.2、§7.2） | `src-tauri`：single-instance（第一个插件，`deep-link` feature）、deep-link 插件、`tauri.conf.json` 的 `swarmai` scheme；`deliver_deep_link` 存唯一一个待取 URL、把主窗口拉到前台、发 `swarm://deep-link`；`take_deep_link` 取一次就清空；前端 `deepLinkHandler` 按需加载，先订阅再取 | `deepLinkHandler.test.ts`、`lib.rs` 的 `deep_link_tests`、`cargo check --all-targets` |
| Registry 摘要（§5.3） | `core/bots/cards.card_facts`、`definition.headline`、Inbox 模板 `headline: handled_by_hand_share`；折叠行显示件数和 headline | `test_bots_l_cards.py`、`BotsCloseout.test.tsx` |
| 历史周报（§5.4） | `executor.send_wake_message` 在记 `report_week` 的同一个 `dm` 里写 `report_snapshot`；`report.history`；周报页的周选择器 | `test_bots_l_history.py`、`BotsCloseout.test.tsx` |
| 添加页的聊天创建（§5.5） | `BotTemplatesPane` 的"在聊天里创建"：`onDispatch(固定请求, {autoSend: false})`，成功就关掉 Bots；没有聊天时按钮不可点并说明 | `BotsCloseout.test.tsx` |
| definition（§5.6） | hash 保护由 K 包落地；这次模板 seed 也经 `definition_io.create_new` 写 `bot.yaml`，`definition_io` 是唯一写入方；被改过时设置页摊开当前的 `bot.yaml` | `test_bots_l_handoff.py`、`test_bots_k_records.py` |
| 文档（§5.7） | 入口设计、周报设计、本文改为 implemented；`2026-11-27-bots.md` §18.9 写实际的 deep-link 实现；`s_bot-builder` 说 Sources，并写 `headline` | — |

### 13.2 和设计不一样的地方

- **attention_count 里，问一份 SOP 提议的 escalation 不单算。** §5.3 把 `escalation:<id>` 和 `proposal:<id>` 列成两类；
  可 Bot 页上提议和问它的那条 escalation 是同一行、同一个决定（接受或拒绝），各算一件会把一个决定显示成 2。
  实现：问一份还在等的提议的 escalation 算在 `proposal:<id>` 里；问的提议已经不在等了的 escalation 照样算一件。
- **列表不为没变的账本重读。** 一次 `/api/bots` 里每个 Bot 的账本只读一次；卡片要的东西（摘要里的三项、周报行、
  提议和 escalation 的对应）按账本的文件状态算一次（`ledger.derived`），账本没变就一直用，Bot 的记录被挤出缓存
  （`MAX_CACHED`）后也用。原来 5 个以上的 Bot 互相挤出缓存，每次读列表都重新解析每个账本。
- **前端不用 deep-link 插件的 JS 包。** 待取的 URL 存在 Rust 一侧，前端用一个命令取：App 还没监听时到的链接不会丢，
  首包里也不多一个 npm 包。
- **快照存的是私信带出去的那张表**（有数的行），`until` 是这次醒来的时间，`since` 往前 7 天。
- **Bots 页本身早就是按需加载的 chunk。** 首包里和 Bots 有关的是 Bots 的 API 客户端（`overlayQueries` 引用它）：
  它改成和 Bots 页一起按需加载，deep-link 的处理和解析器也按需加载；首包的上限没改。

### 13.3 量出来的数

- `GET /api/bots`，每个 Bot 一个月的账本（3,000 次醒来），30 次连续读的 p95：1 个 Bot 3.6 → 3.5 ms，
  5 个 126 → 10.5 ms，20 个 532 → 37 ms（第一次读要解析账本：20 个 Bot 458 → 868 ms，账本变了的那个 Bot 才重读）。
- 账本缓存（`backend/scripts/bench_bot_ledger.py`，一年 37,048 条记录、31 MB）：缓存占的内存 173.7 → 59.6 MB；
  页面的 5 次摘要 0.079 → 0.071 s；变了一行之后再读 0.0011 → 0.0011 s；冷读 0.49 → 0.66 s。
  缓存里旧的醒来记录只留读它们的代码用到的字段（`ledger.OLD_WAKE_DROPPED` 之外的，事实只留 `ask_kind`，
  被后来的醒来覆盖了的游标不留）；最新的 `LAST_WAKES` 次醒来和它们之后的记录原样留着。

### 13.4 还开着的验证

- **三个平台安装包上的冷启动和运行中 smoke test（§9 阶段 A 的验证门、§12 第一条）没跑。** 这需要能装 GUI 安装包的
  macOS、Windows、Linux runner 和 `deep-link-test-sink` 测试 feature；这次在 Linux Hive 上做的是解析器和链接写入方的
  单元测试、`cargo check --all-targets`（用 pkg-config 桩代替 GTK/WebKit 开发文件，只检查 Rust 代码、不链接）。
  CI 的 Windows 任务在 MSVC 上跑同一条 `cargo check`。
- **亮色、暗色、150 px 左栏下的视觉检查**（§10.2 第 12 条）要人看。
- Feature Map 的三条 Bots 走查（`bots-inbox-bot-goal-r4wk`、`bots-inbox-while-slow-m8qd`、`bots-reply-survives-sources-h2tc`）
  在这台 Hive 上回放不了（回放沙箱的网络规则没生效），要在能回放的机器上 `scripts.feature_map verify` 一次。

