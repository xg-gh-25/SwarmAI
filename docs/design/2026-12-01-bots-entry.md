---
title: "Bots 入口：Inbox 并进 Bots，Bot 列表 + 一层导航 + 共享 Sources"
created: 2026-12-01
updated: 2026-12-30
project: SwarmAI
status: implemented（2026-12-01：§1-§10 全部落地；收口见 2026-12-01-bots-entry-closeout.md：深链、折叠行摘要、历史周报、添加页的聊天创建；§11 三条都已定。r4：导航改成一层 + 面包屑，§5A；r3：受保护记录改为 B、草稿与启用契约、输入两层）
related:
  - docs/design/2026-11-27-bots.md
  - docs/design/2026-11-20-inbox.md
  - docs/design/2026-12-01-bot-weekly-report.md
  - docs/design/left-nav-backend-and-visual-system.md
---

# Bots 入口

> **代码位置（2026-12-30 起）：** 每个 Bot 的代码在自己的插件里（`backend/bot_plugins/<名>/`、`desktop/src/botPlugins/<名>/`，说明见 `docs/bot-plugins.md`），共用的收、存、发消息在 `backend/core/messages/`（原 `core/inbox`）。下文写的旧路径是当时的位置；`s_bot-builder` 的零件清单现在由 `GET /api/bots/inputs` 回答。

## 0. 结论

左侧导航的 **Inbox** 和 **Bots** 合成一个入口 **Bots**。打开后：

- **左边是唯一的一层导航**（§5A）：Bot 列表。选中的 Bot 展开它的页：**工作**（Inbox Bot 是它的各个 lane）、
  **周报**、**设置**；别的 Bot 收起成一行，写状态、等你处理的条数和主指标比基线（或上周）的变化
  （`attention_count`、`headline`，后端算，closeout §5.3）。列表下面是"＋ 添加 Bot"和 **Sources**。
- **右边**是选中的页，没有第二层 tab；顶上是面包屑 `Bots › Bot › 页面`。
- 默认选中 Inbox Bot 的工作（等你回复）：每天打开看到的还是消息，和今天一样。
- 导航图标上的角标照旧：Inbox 等你回复的条数。
- 新 Bot 有两条路：在入口里**从模板选**（§4），或在**聊天里用 `s_bot-builder` skill 一问一答地建**（§4A；
  添加页上"在聊天里创建"把一条固定的请求放进聊天输入框，不自动发送）。两条路建出来的都是**草稿**，
  你在 Bots 页上看过、点"启用"之后才开始跑。
- Bot 私信里的链接 `swarmai://bots/<bot>?page=...` 在装好的 App 里打开对应的 Bot、页面和 Inbox 条目
  （closeout §5.1、§5.2）。

## 1. 今天的样子（2026-12-01 读代码）

| 东西 | 在哪 |
|---|---|
| 两个导航项 | `ThreeColumnLayout.tsx` 的 `A10Card navId="inbox"`（带角标）和 `navId="bots"` |
| 两个 overlay | `overlaySurfaces.tsx` 注册的 `inbox`（`InboxContent`）和 `bots`（`BotsContent`）；都不在 `ALL_SHOW_EVENTS`，agent 打不开 |
| Inbox 页 | 4 个 lane：等你回复 / 需要知道 / 趋势 / 已发，另有"渠道"和"提议"两个视图（`InboxOverlay.tsx` 266 行 + `components/inbox/*`） |
| Bots 页 | 每个 Bot 一页：状态、目标、指标折线、等你决定、没闭环、最近醒来、设置（`BotsOverlay.tsx` 418 行） |
| 渠道配置 | Inbox 的"渠道"视图（`ChannelSettings`，后端 `/api/inbox/sources`、`/api/inbox/feeds`） |
| Bot 模板 | 只有 `backend/templates/bots/inbox`；`core/bots/templates.seed_inbox_bot` 在连上第一个对话来源时自动建 Inbox Bot |

问题：同一件事有两个入口。Inbox Bot 备的草稿在 Inbox 里有，等你决定的事在 Bots 页里有，
你得在两个页面之间来回切。渠道配置挂在 Inbox 下面，但日历这种输入不只给 Inbox 用。

## 2. 每个 Bot 的三页放什么

r1-r3 时这三页是右边的三个 tab；r4 起它们是左边列表里展开的页（§5A），内容不变。

### 2.1 工作：它替你干的活

- **最上面"等你决定"**：这个 Bot 所有要你拍板的事，例如权限阶梯的升级提议、escalation。
  今天它在 Bots 页的 `bot-waiting` 那一节，原样搬上来。没有待决定的事时，这一块不出现。
- **下面是这个 Bot 的工作区**。Inbox Bot 的工作区就是今天的 `InboxContent`，原样嵌进来：
  4 个 lane（等你回复 / 需要知道 / 趋势 / 已发）、草稿、发送、"拿到聊天里"都不变。
  Bots 页今天的"没闭环"（`BotOpenLoops`）挪进来，作为第 5 个 lane。
- 一个还没有专属工作区的 Bot，"工作"页只显示"等你决定"和它最近干的活（ledger 里的 `done` 记录）。

### 2.2 周报：它离目标有多远

- 最上面：你用原话写的目标（今天 Bots 页的 `bot-goal`，在这里编辑）。
- 中间：周报表格，指标 | 基线 | 上周 | 本周 | 变化。右上角的周选择器列出最多 12 份已经发出的周报，
  选一份就显示它发出时的表格，不按今天的数据重算（closeout §5.4）。
  怎么算、怎么推送见 `2026-12-01-bot-weekly-report.md`。
- 下面：本周概况一句话（今天的 `bot-report`）。

### 2.3 设置：不常动的东西

- **运行**：在哪跑、什么时候醒、用哪些输入、暂停 / 恢复。
- **权限阶梯**：所有回复类别的记录和当前权限（今天的 `BotReplyClasses`）。
- **Policy 和 SOP**：能读什么、能做什么、什么要问你；改 policy、看 SOP。
- 今天 Bots 页"设置"那个折叠区（`bot-setup`）里的内容全部搬到这里。

## 3. Sources：所有 Bot 共用一层

页面上叫 **Sources**（§5A）；代码里仍叫 inputs（`INPUT_KINDS`、`/api/bots/inputs`）。

- 左边列表下面的 Sources 打开一页：每个来源的状态、上次拉取时间、**哪些 Bot 在用它**。
- 内容就是今天 Inbox 的"渠道"视图（`ChannelSettings`、`AddChannel`、feeds），挪过来，多一列"用它的 Bot"。
- **两层要分开**：**输入种类**是 Bot 用的（`inbox`、`calendar`，`INPUT_KINDS`）；**来源**是你连上的
  （Slack、Outlook、GitHub、feeds，在 `inbox_sources`）。一个输入种类背后是一个或几个来源：
  `inbox` 是所有对话来源，`calendar` 是 Outlook 邮件来源派生的日历（`has_outlook_source`）。
- 新接口 `GET /api/bots/inputs`：列出每个来源（状态、上次拉取），它供哪个输入种类，
  以及**哪些 Bot 已接受**这个输入种类。"已接受"以受保护区的接受记录为准（runner 只读那里，
  `core/bots/runner.py` 339-348 行），不读 `bot.yaml`（会话能改它，读它会显示错）。不新存任何东西。
- **每个 Bot 加、减自己的输入**：在它自己的"设置"里做。今天的 `POST /api/bots/{id}/inputs/{kind}`
  只能加 `calendar`、不能减（`routers/bots.py` 357-378 行）。新增 `DELETE /api/bots/{id}/inputs/{kind}`
  （检查调用方是你本人）：从接受记录和 `bot.yaml` 里去掉这个输入；以它为条件的 trigger 一起去掉；
  它在账本里的游标留着（以后再加回来时接着读，不重读）；SOP 和脚本的接受不变；写新的 hash 记录。
  一个 Bot 最后一个输入不能去掉（那就是停用，用"暂停"）。

**实现时的调整（第 4 步，2026-12-01）：**

- `GET /api/bots/inputs` 只返回"哪个来源供哪个输入种类、哪些 Bot 已接受"（`core/bots/input_sources.py`），
  不再带来源的状态和上次拉取：那些已经在 `/api/inbox/sources` 里，输入页直接复用 Inbox 的渠道页
  （`ChannelSettings`）显示，再返回一份就是第二个来源。没有接受记录的 Bot 什么都不用。
  "用它"按醒来实际读什么算：`bot.yaml` 写了**而且**接受记录里有（和 `runner.wake` 一样）。
  会话只往 `bot.yaml` 加一个输入不算；会话只从 `bot.yaml` 删掉一个输入，醒来就不读它了，也不算。
  `/inputs` 读不到时，渠道照样能管，页面上说"用它的 Bot"读不出来。
- Inbox 里的"修渠道"链接打开左边的 Sources 页，不再在 Inbox 里原地打开渠道页（齿轮在 §5A 后不显示）。
- 去掉输入时"写新的 hash 记录"留给第 5 步：hash 表要到第 5 步才有。
- 去掉输入时 `bot.yaml` 只按行改（输入列表和 `- input: <kind>` 那几行，带引号、带注释、CRLF 都行），
  **写之前**先在内存里加载改后的文本核对：除了这个输入和它的 trigger 之外有任何变化就拒绝，什么都不写；
  核对期间文件被会话改过，也拒绝，让你再点一次。先写接受记录（醒来读的就是它），再写 `bot.yaml`：
  后者写不成时，这个输入也已经不会被读。
- trigger 分发（`triggers.py`）、运行位置需要（`runtime.py`）还按 `bot.yaml` 的输入算，这次没改：
  只多算、不少算，醒来时 runner 照样跳过没接受的输入。

## 4. 添加 Bot：从模板选

- "＋ 添加 Bot"打开模板列表。每个模板一张卡：它做什么、需要哪些输入（连上了打 ✓，没连上标红）、
  默认权限、指标。
- 选一个模板 → 用你自己的话写目标 → 启用。权限默认最严，之后靠权限阶梯放开。
- 新接口：`GET /api/bots/templates`（列出 `backend/templates/bots/*`，带"需要的输入是否就绪"和
  "是否已添加"），`POST /api/bots/templates/{id}`（检查调用方是你本人）。
- **从模板建出来的也是草稿**：`POST /api/bots/templates/{id}` 只把模板文件抄进 `Bots/<id>/`，
  再写一份 `draft.json`（`made_by: "template"`，没有 `owner_session`，目标由你在启用表单里打），
  **不写**受保护区。启用走和聊天草稿同一个 `POST /api/bots/{id}/enable`。
  这需要一个只抄文件的新函数；今天的 `seed_inbox_bot` 会顺手设 policy、接受 SOP
  （`core/bots/templates.py` 80-125 行），它只留给"连上第一个对话来源时自动建 Inbox Bot"这一条老路，不改。
  抄文件沿用它的规矩：不经过链接、不覆盖已有文件。
- **今天只有 Inbox 一个模板，而且已经添加了**，所以添加页上的模板只有"Inbox Bot · 已添加"；
  添加页最上面固定有"在聊天里创建"，模板都已添加时它是页面的主行动（closeout §5.5），添加页不再是死路。
  会议准备、PR review、额度花费这些模板，每个都是一个新 Bot 的行为，各自要单独设计，不在这份里。
  mockup 里画的四张模板卡是示意。

**实现时的调整（第 6 步，2026-12-01，`core/bots/drafts.py`）：**

- 草稿 = `Bots/<id>/` 里有 `draft.json` **而且**还没有接受记录。已经启用的 Bot 文件夹里被会话放一份
  `draft.json`，什么都不变（不会让在跑的 Bot 停下）。启用成功后 `draft.json` 删掉。
- 模板可以带一份自己的 `policy.json`，作为建议 policy，不抄进 Bot 文件夹；没有就用最严默认；
  Inbox 模板用 `templates.DEFAULT_POLICY`。"放宽的地方"按最严默认逐行列出（`act.<动作>: auto`、
  `read.brains`、`read.personal`、少了哪个 escalation）。
- 模板只能是一层：`bot.yaml`、`SOP.md`，加一层 `scripts/`；模板里有链接或更深的目录就拒绝，什么都不留。
- 启用时目标是你在表单里打的字（`set_goal` 的 typed 路）；聊天草稿按 `goal_event` 核对见 §4A.5，
  聊天草稿缺 `owner_session` / `goal_event` / `goal_said` 就是"草稿有问题"，不给启用。
- SOP 和脚本在启用前核对一次 sha，接受之后再核对一次：中间被改，整个启用撤回。
- 草稿的页面就是启用表单，没有三个 tab；左边列表里显示"草稿 · 待你启用"。

## 4A. 在聊天里建 Bot：`s_bot-builder` skill

你在任何一个聊天 tab 里说"帮我建个 Bot，每次开会前给我准备一下"，agent 加载 `s_bot-builder`，
一问一答把 Bot 定下来，最后在 Bots 里留下一个**草稿**，等你去启用。

### 4A.1 skill 问什么

按这个顺序，一次问一件事，你没说清楚的才问：

1. **它负责什么结果**：用你的原话。这句话之后就是目标的候选。
2. **它看什么**：从**今天已有的输入种类**里选（`core.bots.inputs.INPUT_KINDS`：`inbox`、`calendar`），
   并检查这个来源你连上了没有。
3. **什么时候醒**：输入有新内容时，和 / 或每天某个时间（今天的两种 trigger）。
4. **它能做什么**：从**今天已有的动作**里选（`core.bots.policy.ACTIONS`：备草稿、建 ToDo、关掉"需要知道"、
   发私信给你、跟进事项、关掉事项、找你），每个动作是"自动"还是"问你"。默认全部"问你"。
   `send_reply` 永远不自动（`NEVER_RUN`）。
5. **怎么算干得好**：一到两个指标。产品现有的指标直接用；要自己算的，skill 写一个指标脚本，
   并把脚本的代码给你看。
6. **它怎么干**：skill 按上面几条写 SOP，整段给你看，你改到满意为止。

### 4A.2 skill 写什么、不写什么

- **写**：工作区里的 `Bots/<id>/bot.yaml`、`SOP.md`、`scripts/<指标>.py`，和一份草稿说明
  `Bots/<id>/draft.json`。这些都在工作区，agent 本来就能写。
- **`draft.json` 的格式**（启用表单只靠它渲染和核对，写不对就不算草稿）：
  ```json
  {"v": 1, "made_by": "s_bot-builder", "at": "<ISO 时间>",
   "owner_session": "<聊天会话 id>", "goal_event": "<你说目标那句话的消息 id>",
   "goal_said": "<那句话的原文>",
   "proposed_policy": {"read": {...}, "act": {...}, "escalate": [...]}}
  ```
  后端校验：版本、字段齐全；`proposed_policy` 能被 `core.bots.policy` 解析；动作都在 `ACTIONS` 里；
  `send_reply` 不是"自动"。校验不过，Bot 页显示"草稿有问题"和原因，不给"启用"按钮。
- **新的只读接口** `GET /api/bots/{id}/draft`：返回 `bot.yaml`、SOP 全文、每个指标脚本的代码和 sha、
  `draft.json`、建议 policy 和最严默认 policy 的差别。今天的 Bot 详情接口不带这些（`routers/bots.py` 215-253 行）。
- **不写**：受保护区里的东西（`<app data>/state/pipeline_agent_audit/bots/<id>/` 下的 policy、目标、
  接受记录）。这些只应该由 Bots 页上检查调用方的路由来写。skill 不新开任何口子。
- **已知缺口（2026-12-01 读代码核实）**：审计写保护 gate（`audit_marker_write_gate`）只拦文件工具
  （`Write|Edit|MultiEdit|NotebookEdit`），**不解析 Bash**（`hook_builder.py` 430-440 行写明这是
  已接受的已知限制，`AGENTS.md` 272-278 行写的也是这样；r1 说 AGENTS.md 写错了，是 r1 错了）。
  所以一个聊天会话用 Bash 往受保护区写一份 policy、目标或接受记录，今天拦不住。
  这个缺口今天就存在，聊天建 Bot 没有让它更大，但会让它更容易被碰到：
  agent 为了"把 Bot 建完"，可能顺手用 Bash 把 policy 也写了。
- **怎么处理（r2，见 §11 第 1 条）**：r1 时 XG 选了 A（签名）。审查核实 **A 在今天的架构下立不住**：
  聊天 CLI 和后端是同一个系统用户，Bash 能跑任意代码，登录钥匙串、0600 文件、DB、`deniedPaths`
  都挡不住同一个用户（`claude_environment.py` 67 行、`session_unit.py` 4245 行、
  默认 `bypassPermissions` 不调用 `can_use_tool`、sandbox 默认关）。S6-3 删掉 pipeline 签名
  也是这个原因（`2026-10-24-swarmai-usable-by-anyone.md` 224-230 行）。
  r2 改为 **B：路由写入时记 hash，runner 每次醒来前比对，不一致就停下这个 Bot 并在 Needs You 告诉你**：
  - 每条受保护记录（policy、目标、接受记录）由路由写入后，同时把规范化内容的 sha256 和一个递增版本号
    写进 `data.db` 的一张表（`bot_record_hashes`：`bot_id, kind, version, sha256, at`）。
    模板 seed 也是合法写入方，同样记。
  - runner 醒来前，读文件、算 hash、和表里最新版本比。不一致，或文件版本比表里旧（回滚到一份更宽松的旧 policy），
    这个 Bot **不跑**，状态为"被改过"，Needs You 出一条："Inbox Bot 的 policy 不是经 Bots 页改的，已停下"。
    你在 Bots 页上看过当前内容、点"确认"，路由重写记录和 hash，Bot 恢复。
  - **它挡什么、不挡什么，要写清楚**：它挡得住 agent 手误或被诱导"顺手改一下文件"，
    因为同时改对 DB 里的 hash 不是碰巧能做到的。它**挡不住**一个蓄意的、会读这份设计的会话
    （它可以连 DB 一起改）。真要挡住，只能把 agent 放进另一个系统用户或强制 sandbox，是另一个大设计。
  - **为什么这样够用**：能改这些文件的只有交互式聊天会话。Bot 自己醒来时没有写文件的工具，
    Bash 只能跑白名单（`core.unattended_gate`）。而交互式聊天会话本来就有你的全部权限：
    它能直接调 Slack、邮件的 MCP 工具发消息，用不着先改 Bot 的 policy。
    所以 Bot 的 policy 防的是"Bot 自己越权"和"别人不小心改了它"，B 对这两件事都够用。
  - 不选"只存在后端内存、重启就失效"（审查推荐的 B-memory）：每次后端重启（部署、崩溃、launchd 拉起）
    所有 Bot 都会停下等你重新确认，代价太大，换来的也只是对蓄意会话多一点难度。
- **实现时的调整（第 5 步，2026-12-01，`core/bots/record_hashes.py`，schema v31）：**
  - 记 hash 的是 `core.bots.store` 里每一处写 `policy.json`、`goal.jsonl`、`accepted.json` 的地方，
    所以路由、模板 seed、Bot 自己降级一个回复类别（executor 经 `store.remove_auto_class`）都会记。
    hash 是文件原样字节的 sha256，不另做规范化。
  - 回滚不用单独比版本号：放回的旧文件和最新一行的 hash 一定不同，照样算"被改过"。版本号留着做记录。
  - 表建好之前就有的 Bot（今天在跑的 Inbox Bot）：数据库升到 v31 那一次，把当时的文件记成第一行，
    不让它们全停下。之后运行时**不会**自动把一个没记过的文件当成对的：有文件没行（行没写成、数据库从旧备份恢复、
    受保护区搬了家），一样算"被改过"，等你确认。（审查指出：最初"第一次醒来自动补行"会把这些情况悄悄放过。）
  - 醒来先读 policy、目标、接受记录，再核对 hash：两步之间有人改了文件，核对会看到，这次就不醒。
  - 同一条记录的"写文件、记 hash"在一把锁里做（`record_hashes.WRITE_LOCK`），路由和醒来时的降级同时写，
    版本号的先后和文件写入的先后一致。
  - 文件不存在不算"被改过"：没有 policy、目标或接受记录的 Bot 本来就是"未启动"，原因写得更清楚。
  - 数据库读不了：这次不醒，状态是"未启动 · 现在核对不了"，Needs You 不说它被改过（不知道的事不说）。
  - 被改过的 Bot 如果住在别的机器上，Host 的同步会把它从那台机器撤下来（`hosting.sync` 只给能跑的 Bot 推包）。
  - 确认接口 `POST /api/bots/{id}/records/confirm`（只认你本人）；被改过的 Bot 打开就是"设置"页，
    最上面一块说哪条记录被改了；目标被改了就把现在的目标摊开、旁边能重新设，接受记录被改了就把 SOP 全文、
    脚本和输入摊开（policy 本来就在下面）。按钮是"就按现在的样子，让 Bot 继续跑"。不对就在页面上重新设。
  - Bot 列表每张卡、Needs You 每个 Bot 各开一次 SQLite 连接核对：实测一次约 1 毫秒（连接 + 查询 +
    三个 4KB 文件的 sha256，每种记录 199 个版本），Bot 只有几个，没做批量；都在 nav 池和 Bot 自己的线程上，
    不碰聊天路径。
- 所以草稿**不会自己跑**：没有 policy、SOP 没被接受的 Bot，runner 直接判为"未启动"
  （`core/bots/runner.py`：`it has no policy yet` / `its SOP is not accepted yet`）。
- 写完后 skill 在聊天里给一张卡："Bot 草稿 · 会议准备 · 去启用"，点了打开 Bots → 这个 Bot。

### 4A.3 你在 Bots 页上启用

草稿在左边列表里显示"草稿 · 待你启用"。打开后是一页启用表单，**全部内容摊开给你看**：

- 目标：`draft.json` 里的 `goal_said`。今天的 `set_goal` 只核对那个会话**最新一条**用户消息
  （`core/bots/store.py` 261-290 行），而你说目标的那句话通常在问答的开头，不是最新一条。
  所以 `set_goal` 加一种来源：按 `goal_event`（消息 id）核对。规则：这条消息属于 `owner_session`，
  是你本人发的用户消息，`goal_said` 是它里面的整句话。核对不过，页面让你在框里重打目标（今天就有的那条路）。
- 输入、trigger、动作和每个动作的权限：显示 skill 建议的值，**比最严默认放宽的地方标出来**。
- SOP 全文、每个指标脚本的代码。
- 一个"启用"按钮：一个新路由 `POST /api/bots/{id}/enable`（检查调用方是你本人），在后端依次做：
  设 policy（用表单上的值，你可以先改）、设目标（按上面的规则核对）、接受 SOP 和脚本（按草稿接口返回的 sha，
  文件在你看过之后变了就拒绝）、接受输入、写 hash 记录（§4A.2）。任何一步失败，前面写的都撤回，
  Bot 还是草稿。之后它和模板建出来的 Bot 完全一样。

### 4A.4 建不了的情况

- 要的输入种类今天没有（比如 CI 状态、GitHub Actions）：skill 直接说明"这个需要先写一个输入适配器"，
  不硬造，不拿别的输入凑。可以把需求记成一条 ToDo。
- 要的动作今天没有（比如开修复 run、往外发帖）：同样说明需要先在执行器里加这个动作。
- 也就是说：**聊天建 Bot 只是把现有的零件组装起来；缺零件的，要先写代码。**

### 4A.5 实现时的调整（第 7 步，2026-12-01）

- **`draft.json` 不由 skill 自己写**，改成 skill 写完 `bot.yaml`、`SOP.md`、脚本之后调
  `POST /api/bots/{id}/draft`（`"$SWARM_BACKEND_BIN" api`，带它这个聊天会话的 caller key；
  `core.bots.drafts.make_chat_draft`）。原因：agent 拿不到"你说目标那句话"的消息 id
  （`SWARM_LAST_USER_EVENT_ID` 在子进程启动时就定了），`owner_session` 也不该由它自己填。
  这个接口只认聊天会话自己的 key（不是你本人、不是 job、不是频道里别人的会话），
  `owner_session` 就是那个会话，body 里写别的不算；它在这个会话里你写的消息中（新的在前）
  找 `goal_said` 是其整句话的那条，作为 `goal_event`。检查都过了才写 `draft.json`：
  `bot.yaml` 没有问题（输入都在 `INPUT_KINDS` 里）、`SOP.md` 不空、policy 能解析
  （动作都在 `ACTIONS` 里，`send_reply` 不是自动）、这个 id 在受保护区没有记录、目标找得到。
  任何一条不过就 422 说明缺什么，`draft.json` 不写（§8 第 17 条）。它只写工作区，不碰受保护区。
- **核对目标**：`store.check_goal(said, session_id=, event_id=)`：这条事件属于那个会话、
  类型是 `user_message`（你本人发的，`session_inputs.user_authored_text` 按 hash 读回原文），
  `said` 是它里面的整句话。草稿接口返回 `goal_check`；核对过了，启用表单把这句话填好并说明
  "已核对"，改了就算你自己打的；核对不过（比如 `draft.json` 之后被改成别的会话的消息），
  框是空的、写明原因，你自己打。启用时 `goal_from: "chat"` 在锁里再核对一次，不过就拒绝；
  `"typed"` 走今天的路。
- **"草稿 · 去启用"卡片**：skill 在回答末尾写一行 `[<名字>](#swarm-bot=<id>)`，聊天里渲染成卡片
  （`BotDraftLink`），你点"去启用"才打开 Bots → 这个 Bot（`openBot`）。agent 自己仍然打不开 Bots
  （§8 第 10 条）。名字是回答里的字，只当数据显示；id 不是 Bot id 的不渲染成卡片；
  Hive 会话的内容里只显示文字（那个 Bot 不在这台机器上）。
- **只有建草稿的那个聊天能改它**：已有的 `draft.json` 是模板的、别的聊天的、或读不了，草稿接口拒绝，
  不覆盖。`draft.json` 经文件夹的描述符写（不跟随链接），`Bots/<id>` 中途被换成链接也写不到别处。
- **启用时也核对 `bot.yaml`**（审查指出）：草稿接口返回 `definition_sha`，启用时带回来，你打开之后
  `bot.yaml`（输入、trigger、在哪跑）被改过就拒绝，和 SOP、脚本一样。启用之后 trigger 和 runtime
  仍然只在 `bot.yaml` 里、会话能改，这是今天就有的情况（§4A.2 只保护 policy、目标、接受记录），不在这一步。
- **草稿在受保护区不该有任何记录**：启用前发现有（比如有人用 Bash 先写了一份带自动回复类别的
  `policy.json`），拒绝启用：否则 `set_policy` 会把那些类别保留下来，你在表单上看不到。
  启用失败撤回后记录回到零，可以再启用。
- 被拒时 skill 写下的 `Bots/<id>/` 文件夹还在（没有 `draft.json`，所以不是草稿，列表里是
  "未启动"，一次也不会醒）。skill 说明缺什么，并问你要不要删掉；它在问答第 2、4 步就先检查零件，
  缺零件的不写任何文件（§4A.4）。

## 5. 导航和 overlay 的改法

（r3 的改法，已落地；其中"工作 tab"在 r4 改成左边列表里的页，见 §5A。）

- **一个导航项**：`navId="bots"`，图标和名字是 Bots，角标是今天 Inbox 的角标（等你回复的条数）。
  `navId="inbox"` 删掉。
- **一个 overlay**：保留 `bots`，删掉 `inbox` 的注册。`InboxContent` 不再是 overlay，
  变成 Inbox Bot 工作页里的一个组件。要改的地方不只注册那一处：
  `overlayIds.ts`（37-51 行）、`navTable.ts`（67-70 行）、`overlayChunks.ts`（17-31 行）、
  `NAV_PREFETCH` 里的 `inbox`、`ThreeColumnLayout.tsx` 的 `A10Card` 和 546 行的 `case 'inbox'`，
  以及 `navOverlayContract.test.tsx`、`InboxNav.test.tsx`、`navVisualSystem.test.ts` 等导航测试。
  实现时先 `git grep "'inbox'"` 列全，一次改完。
- 查询缓存的 key 不改：Inbox 的查询仍然在 `['overlay', 'inbox', …]` 下，
  所有 `invalidateOverlay(qc, 'inbox')` 照样生效，角标照样更新（`overlayQueries.ts` 181-234 行）。
- **Bots overlay 要接上 `dispatchPrompt`**：今天 `bots` 的注册只传 `close`，`InboxContent` 的"拿到聊天里"
  需要 `dispatchPrompt`（今天 `inbox` 的注册才传）。
- **默认选中 Inbox Bot**：今天 Bots 页默认选排序后的第一个 Bot（`BotsOverlay.tsx` 382-388 行），
  改成：有 Inbox Bot 就选它，否则选第一个。
- **切页不丢草稿编辑**：从 Inbox 的 lane 切走时 `InboxContent` 不卸载，只隐藏（`hidden`），
  否则你改到一半的草稿会丢，回来还会重新拉数据。
- `InboxContent` 按它自己容器的宽度判断窄屏（`ResizeObserver`，720px），嵌进 Bot 的页里照样工作。
- 两个入口都不在 `ALL_SHOW_EVENTS`，合并后也不在：agent 打不开它。
- **Needs You**：今天没有"打开 Inbox"的链接（Inbox 来源的条目是把内容放进聊天；Bot 条目带了
  `bot_review` 但前端没有对应的打开动作，`attention_authority.py` 1407-1450、1514-1522 行，
  `NeedsYouRow.tsx` 74-94 行）。这次给 Bot 条目接上：点了打开 Bots → 那个 Bot → 对应的页
  （待决定的事去"工作"，"被改过"去"设置"）。Inbox 来源的条目不变。
- **左边卡片上的指标**（已实现，closeout §5.3）：列表接口每张卡多两个字段。`attention_count` 是等你做的事的件数：
  Inbox Bot 等你回复的每个 thread、每个打开的 escalation（问一份 SOP 提议的那条算在提议里，同一件事只算一次）、
  每份待你接受的提议、受保护记录被改过算一件；草稿是 1；有一项读不出来就是 null，不给部分和。
  `headline` 是一个主指标：`bot.yaml` 可选字段 `headline: <指标名>`，没写就取 `measures` 的第一个，
  再没有就按第一个输入的产品默认（`inbox` 是 `handled_by_hand_share`），都没有就不显示；它的值就是周报里
  这个指标那一行（基线、本周、比谁、变化、好坏）。折叠的行显示这两样，展开的行显示各页的数字。

## 5A. 导航改版：一层导航 + 面包屑（r4，2026-12-01）

XG 看过第 1–7 步做出来的样子："双层 tab 体验太差"，"Bots → Bots 不 make sense"。
定下的版本是 mockup `docs/design/2026-12-01-bots-nav-mockup.html`，它替代 §2 的"三个 tab"和 §5 的
"工作 tab 里嵌 Inbox"。

- **顶上是面包屑**：`Bots › 选中的 Bot › 当前页`。Bots 页不显示 "BOTS" 徽章（和标题说同一个词两遍）。
  点 Bot 那一级回到它的默认页。Sources、添加 Bot 不属于某个 Bot：`Bots › Sources`、`Bots › 添加 Bot`；
  草稿：`Bots › <名字> › 启用`。机制：`OverlayHost` 给内容一个设置面包屑的 context
  （`overlayCrumbs`），只有 Bots 用；别的 overlay 不设，标题栏和今天一样。面包屑记着是哪个 overlay 设的，
  换 overlay 时不会带到下一个上（旧的清理在新的画出来之后才跑）。Bots 在 `navTable` 里不再有 mode 徽章，
  所以冷启动等列表时也不会先闪一下 "BOTS"。
- **只有一层导航：左边列表**。选中的 Bot 展开它的各项，别的收起成一行；右边没有 tab。
  - Inbox Bot：等你回复（打开时的页）· 需要知道 · 没闭环 · 已发 · 趋势 · `等你决定`（只在有等你决定的事时出现，排在各 lane 之后：它是 Bot 问它自己的事，不是 Inbox 的第一页；2026-12-16 用户要求），
    分隔线，周报 · 设置。各项右边是数字（Inbox 的 counts 查询，和导航角标同一个）。
  - 别的 Bot：工作 · 周报 · 设置。草稿不展开。还没有 Inbox Bot 时的 Inbox：展开 4 个 lane（没有"没闭环"：那是 Bot 的记录）。
- **状态条**：只在 Bot 不是"在工作"时出现，写状态和原因，带"去设置 →"。暂停 / 恢复、在哪跑挪进"设置"。
- **Inbox 的 lane 由左边列表决定**（`InboxContent` 的 `lane` / `onLane`），它自己不再画 tab；
  lane 内部的跳转（"去需要知道"、已发 → 有回复、去批准）照旧，经 `onLane` 改左边的选中项。
  它的齿轮不显示，"修复"去 Sources。更新时间和刷新留在列表上方那一行。
  在左边（或面包屑）每选一次都会让 Inbox 回到那个 lane 本身：在"待你批准"里再点"已发"，回到已发列表（`navSeq`）。
  `InboxContent` 不传 `lane` 时还是今天的样子（它自己的测试照旧）。
- 切到周报 / 设置时 Inbox 不卸载（§5），草稿编辑和已拉的数据都在。
- Needs You 打开 Bot 的页映射：`work` → Inbox Bot 的"等你决定"（没有就"等你回复"），别的 Bot 的"工作"；
  `settings`、`report` 不变。
- 页面文案"输入"改叫 **Sources**；代码里的 `inputs`（`INPUT_KINDS`、`/api/bots/inputs`）不改名。

## 6. 不影响聊天

- 前端：Bots overlay 是独立的 overlay，不读写 `ChatPage` 的任何状态。
- 后端：新的读接口（`/api/bots/inputs`、`/api/bots/templates`、`/api/bots/{id}/draft`）都是读文件和读 DB，
  新的写接口（`POST /api/bots/templates/{id}`、`POST /api/bots/{id}/enable`、`DELETE /api/bots/{id}/inputs/{kind}`）
  写 `Bots/<id>/` 和受保护区。全部跑在 `nav` 线程池（`executors.run_nav`），和今天 `routers/bots.py` 一样，
  不碰聊天等的默认池。
- runner 每次醒来前多算一次受保护记录的 sha256（三个小文件），在 Bot 自己的后台任务里，不在聊天路径上。
- 打开入口时只取左边列表和当前选中 Bot 的数据；切到别的 Bot 才取那个 Bot 的。
  Inbox 的数据只在 Inbox Bot 的工作页打开时取。

## 7. 落地顺序（每步一个提交，先写测试；已全部完成，第 2、3 步的三个 tab 后来按 §5A 改成一层导航）

1. **周报**：按 `2026-12-01-bot-weekly-report.md` 做完，成为"周报"页的内容。
2. **三个 tab**：Bots 页改成工作 / 周报 / 设置，内容从今天的 Bots 页搬，不加新东西。
3. **并入 Inbox**：`InboxContent` 嵌进 Inbox Bot 的"工作"tab，"没闭环"成为第 5 个 lane；
   导航合成一个，删 `inbox` overlay 注册，Needs You 改链接。
4. **共享输入**：渠道视图挪到"输入"页，加 `/api/bots/inputs`。
5. **受保护记录的 hash**（§4A.2 的 B）：路由写入记 hash，runner 比对，"被改过"的状态和 Needs You 条目。
   这一步不依赖新页面，越早上越好，它也保护今天已经在跑的 Inbox Bot。
6. **添加 Bot**：`draft.json`、草稿接口、启用路由和启用表单、模板列表和"只抄文件"的模板接口。
   模板和聊天两条路共用草稿和启用。
7. **聊天建 Bot**：写 `s_bot-builder` skill（问答流程、写草稿、建不了时怎么说），`set_goal` 按消息 id 核对，
   加"草稿 · 去启用"卡片。

第 3 步是视觉检查点：做完先停，你在亮色和暗色下看过，再做 4–7。

## 8. 验收测试

1. 导航只有一个 Bots 项，角标等于 Inbox 等你回复的条数；发送一条后角标更新。
2. 打开 Bots，默认选中 Inbox Bot 的工作（等你回复），看到的 lane 和今天的 Inbox 一样，多一个"没闭环"。
3. Inbox 的发送、改草稿、"拿到聊天里"在 Inbox Bot 的 lane 里都能用（沿用今天的 Inbox 测试，改挂载点）。
4. 有升级提议时，左边多出"等你决定"；批准后它消失，"设置"里的权限阶梯跟着变。
5. 在 lane、周报、设置之间切换不重新拉 Inbox 的数据。
6. `/api/bots/inputs` 按接受记录列出用每个输入的 Bot；只改 `bot.yaml` 加一个输入，列表不变；
   `DELETE /api/bots/{id}/inputs/calendar` 之后那一行少一个 Bot，以日历为条件的 trigger 没了，账本游标还在；
   去掉最后一个输入被拒。
7. `/api/bots/templates` 对 Inbox 模板返回"已添加"；对缺输入的模板，标出缺哪个。
8. `POST /api/bots/templates/{id}` 不覆盖已有的 `Bots/<id>/`，不写受保护区；建出的 Bot 是草稿、未启动。
   `POST /api/bots/{id}/enable` 没有目标就拒绝；SOP 在你打开草稿之后被改过（sha 不同）就拒绝；
   中途一步失败，前面写的全部撤回。
9. 两个新的读接口跑在 `nav` 池（`test_nav_pool_and_git_locks` 的 NAV_ONLY 加上 bots 路由）。
10. agent 打不开 Bots overlay。
11. `s_bot-builder` 写完草稿后，那个 Bot 的状态是"未启动"，一次醒来都不会发生。
12. 绕过路由直接改了受保护区的 policy / 目标 / 接受记录（模拟 Bash 写文件）：下一次醒来前 runner 发现 hash 不一致，
    Bot 不跑，状态"被改过"，Needs You 出一条；在 Bots 页确认后恢复。换回一份旧的、hash 曾经对过的 policy
    同样被拒（版本号比表里旧）。用文件工具写，照旧被审计写保护 gate 拒绝。
13. 启用表单里，比最严默认放宽的动作被标出来；`send_reply` 在任何草稿里都不能是"自动"。
14. 按 `goal_event` 核对目标：消息不属于 `owner_session`、不是你发的、或 `goal_said` 不是它里面的整句话，
    启用被拒，页面让你重打。是问答开头那条消息（不是最新一条）时，核对通过。
15. 切到"周报"或 Sources 再切回来，正在改的草稿还在，Inbox 没有重新拉数据（Feature Map 走查
    `bots-reply-survives-sources-h2tc`）。
16. Needs You 里 Bot 的条目点了打开 Bots 里对应的 Bot 和页。
17. 草稿要求一个不存在的输入种类或动作时，`bot.yaml` 校验不通过，skill 说明缺什么，不写草稿。

## 9. 和 mockup 不一样的地方

- mockup 里 Inbox 只有 4 个 lane（等你回复 / 需要知道 / 没闭环 / 已发），漏了今天就有的"趋势"。
  实现保留"趋势"，所以一共 5 个 lane。
- mockup 里的数字（本周、上周、模板卡）是示意，基线那一列来自 §8.5 的实测。
- mockup 里的会议准备等模板今天不存在，见 §4。

## 10. 不做

- 不在入口里做"空白创建"表单。不用模板的新 Bot 走聊天里的 `s_bot-builder`（§4A），那里能一问一答地把事情问清楚。
- 聊天建 Bot 不新增输入种类，也不新增动作。缺什么零件，单独设计、单独写代码。
- 不做跨 Bot 的总报表。左边每张卡上的指标变化就是总览。
- 不改 Inbox 的分类、草稿、发送逻辑。这份只改它放在哪。

## 11. 决定（三条都已定）

1. **受保护区的 Bash 缺口**（§4A.2）。r1：XG 选了 A（签名）。r2：审查核实 A 立不住
   （同一个系统用户下没有聊天会话读不到的密钥位置），改推荐 **B：路由记 hash，runner 比对，不一致就停下并告诉你**。
   **XG 2026-12-01 确认 B。** 另两个选择：真正挡住蓄意会话的 OS 级隔离（另立设计）；或 C，只在 skill 里写"不准写"。
2. **入口名：Bots（已定）。** 导航只有一个 Bots 项，Inbox 是 Inbox Bot 的工作页；代码已经这样做（§5、§5A）。
3. **"没闭环"是 Inbox Bot 的一个 lane（已定）。** 它在左边列表里，和等你回复、需要知道、已发、趋势并列；
   Bot 记着要跟进、又不是 open loop 的事（`track_item`）也在这一页，能关掉（closeout 的 K 包交接）。
