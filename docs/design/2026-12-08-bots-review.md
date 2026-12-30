---
title: "Bots 的第二种活：审一个变更"
created: 2026-12-08
updated: 2026-12-30
project: SwarmAI
status: r5（r1 经一次零上下文审查，r2 一次改完；r3 加入"直接发布"开关；r4 加入评审门槛和跟进，§3.10；r5 加入以变更为中心的工作页表和建议规则，§3.11；2026-12-30 直接发布恢复为每个 Bot 一个是/否，§3.5）
related:
  - docs/design/2026-11-27-bots.md
  - docs/design/2026-12-01-bots-entry.md
  - docs/design/2026-12-30-review-bot-page.md
---

# Bots 的第二种活：审一个变更

> **代码位置（2026-12-30 起）：** 每个 Bot 的代码在自己的插件里（`backend/bot_plugins/<名>/`、`desktop/src/botPlugins/<名>/`，说明见 `docs/bot-plugins.md`），共用的收、存、发消息在 `backend/core/messages/`（原 `core/inbox`）。下文写的旧路径是当时的位置；`s_bot-builder` 的零件清单现在由 `GET /api/bots/inputs` 回答。

## 0. 结论

今天的 Bot 只会一种活：有人发来消息，替这个人准备回复。本稿加第二种活：**审一个变更**（代码评审里的一个 CR 或 PR 的一个 revision）。
一个输入种类声明自己是哪种活。`reply` 的流程一行不改；`review` 走 **预检 → 拉取 → 审查会话 → 执行器**：

- **拉取**是产品代码，确定性的：适配器把变更、改动文件在这个 revision 上的完整内容、包的规范文件、标题里点名的工单，拉进这次审查自己的目录。
- **审查会话**只拿 Read/Grep/Glob，只读那个目录、`internal-ok` 的 Brain 和 Bot 自己的目录。不联网，不能写。
- **执行器**把通过检查的发现写成变更上的评论：产品默认只写草稿，由人发布；本人可以为这个 Bot 打开直接发布（§3.5）。

读不可信内容的会话手里，仍然没有能动手或能联网的工具。这是 Bots 的既有底线，`review` 只是让它多读一样原文。

## 1. 现状：写死的地方

| # | 写死在哪 | 卡住审查的地方 |
|---|---|---|
| G1 | 输入种类封闭（`backend/core/bots/inputs.py:67`：`inbox`、`calendar`） | 没有"待审的变更"这种输入 |
| G2 | 角色按消息设计（`core/bots/reader.py:1-25`），读原文的角色不拿工具（`2026-11-27-bots.md` §6.3） | 审查要读 diff，还要对照完整源码，写的是按行的评论 |
| G3 | 会话只读 workspace 内的路径（`core/unattended.py:23,238`），不加载 MCP（`unattended.py:39,312`） | 变更的内容在评审系统上，会话自己拿不到 |
| G4 | 动作封闭（`core/bots/policy.py:65`，`executor.py:876`） | 没有"在变更上写评论" |
| G5 | 建 Bot 的 skill 手写了零件清单（`backend/skills/s_bot-builder/INSTRUCTIONS.md:8`） | 产品加了零件，skill 不知道 |
| G6 | Bot 不能用 skill（`core/bots/definition.py:66`） | 审查方法只能重写进 SOP |

## 2. 为什么是这个形状

- **不用定时 Job**：Job 一旦点名一个 MCP server，那个 server 上的每个工具都能调，写工具也在内（`backend/jobs/executor.py:744-746`）。读不可信 diff 的会话不能这样。
- **不把变更当成 Inbox 的一个源**：Inbox 的起草只写一段回复，写不出按行的评论；而且 Inbox 的路径会把评审通知和人的消息混在一起。
- **会话不联网**：联网读的工具（站内搜索、按网址读页面、读工单）能读到这个人能读的一切。关口只认工具名、不看参数（`core/unattended.py:262`），按网址前缀拦也能被重定向、`..`、查询串绕过。所以需要读的东西由产品代码先拉下来。后端直接调 MCP 已有先例：`core/inbox/sources/mail.py:589-595`。
- **实际量**：在一个团队的评审队列里量到，一周约 150 个变更，几乎全在提交几分钟内合入（auto-publish 或自动审批）。所以审查多数发生在合入之后，评论是事后反馈；合入前能拦下的只是少数。

## 3. 设计

### 3.1 输入声明自己的活

`InputAdapter` 加一个可选的 `WORK = "reply" | "review"`，不写就是 `reply`。
`review` 输入的一个线程（`BotThread`）是**一个变更的某个 revision**：

- `id` 是 `<source>:<变更 id>@<revision>`；
- `facts` 是作者、包、状态（open / merged）、改动文件，都来自适配器的记录。

`review` 适配器多实现三个方法：

- `fetch(thread, into)`：把这次审查要读的东西写进目录 *into*，返回写了什么；
- `post_drafts(thread, comments)`：在这个变更、这个 revision 上写草稿评论，返回每条的 ref。没有其他目标参数；
- `publish_drafts(thread, refs)`：先核对这个 revision 上本人未发布的评论**恰好**是 *refs*，再发布；对不上就什么也不做，并说明原因（§3.5）。

`runner.wake` 按输入的活分路：`reply` 照旧走 ②→③→④→⑤；`review` 走 ① → 拉取 → ③' → ⑤。
状态检查、预检、账本、熔断、暂停、受保护记录核对，两条路共用。

### 3.2 拉取和审查会话

**拉取**（产品代码）读这些：变更的元数据和 diff；每个改动文件在这个 revision 上的完整内容；包根目录的 `AGENTS.md` 和 `.kiro/steering/**`；标题里按 `[A-Z]+-\d+` 匹配到的工单正文。

**不跟进**描述里的其他链接。描述是作者写的，按它去读，就是让 Bot 拿本人的权限替作者读东西（混淆代理）。这是这一版接受的限制。

拉取的内容放在 `Bots/<id>/.review/<变更>@<rev>/`：

- 这个目录被 gitignore；
- 审查结束（无论成败）就删除。账本只记文件名和 hash，不记内容。

**审查会话**：一个变更一个，`run_unattended(sealed=True, tools=READ_TOOLS)`，读取范围同今天的 research（`core/bots/research.py`）。
执行器另外组装召回：它可读的每个 Brain（§3.5），按变更标题查一次。
prompt 里是方法副本（§3.6）、SOP，以及变更的说明（放在围栏里，标为不可信数据）。

会话输出一个 `REVIEW` 块：

```json
{"change": "<变更 id>", "revision": 1,
 "view": "looks-good | has-blocking | comments",
 "summary": "一段话",
 "findings": [{"severity": "blocking | non-blocking | suggestion | nitpick",
               "confidence": 8, "file": "pkg:src/x.py", "line": 10, "end_line": 12,
               "title": "...", "body": "...", "source": "src/x.py:10"}]}
```

`confidence` 用方法自己的 1–10 分制。

### 3.3 安全

注入能做的最坏的事，是让会话写出一条坏评论。直接发布时（§3.5），这条评论会以本人的名义公开。
所以执行器的检查要守住两件事：评论里不出现**这个变更的读者看不到的东西**，评论**只落在这个变更上**。检查全部是确定性的：

- `change`、`revision` 必须等于这个线程的，否则整块作废；
- `file` 必须在改动文件列表里，行号是正整数，否则这一条作废；
- `body` 和 `source` 去掉所有链接和图片，指向本变更或它自己的包的除外；有长度上限；过 `egress_redactor` 和密钥扫描；
- `confidence` ≥7 的写成评论；5–6 的只进给本人的消息；≤4 的丢弃；
- `view` 是模型的看法，只写进总评，标明"Bot 的看法"，不触发任何推送或动作。

个人事实永远不进审查会话。Brain 不再分 `owner-only` / `internal-ok`（2026-12-15 删除）：只写草稿的审查读所有 Brain，直接发布的读得少（§3.5）。

### 3.4 动作

`policy.ACTIONS` 加两个：

| 动作 | 做什么 | 产品默认 |
|---|---|---|
| `draft_review` | 把通过检查的发现写成这个 revision 上的草稿评论，另加一条总评草稿 | `auto` |
| `publish_review` | 发布刚写的那些草稿（§3.5） | `person` |

- `create_todo` 只用今天的形式：标题加变更链接（`core/bots/executor.py:231-238`）。diff 里的文字不进 ToDo，因为 ToDo 会交给一个有完整能力的会话（`core/todo_handoff.py:86-87`）。
- 写过的草稿按 `post_drafts` 返回的 ref 记进账本。去重和发布都只认这些 ref，不认评论里的签名文字。
- 每条评论末尾有一行签名，写明是 Bot 代谁审的。

没有 `approve`：有的评审系统没有这个接口；有接口的，approve 会让代码合入，留给人做。

### 3.5 发布

> 2026-12-30 更新：policy 这一层在 2026-12-15 删除（`7857c8286`），直接发布随之没了，所有评论只留草稿。现在按本人的要求恢复，但不恢复 policy：每个评审 Bot 只有一个是/否。它存在受保护的 `publish.json`（`core/bots/store.publishes`），只有本人能在 Bot 的设置里改（`PUT /api/bots/{id}/publish`），`bot.yaml` 里没有这一项。没选过的 Bot 沿用本人以前的选择：旧 `policy.json` 里 `act.publish_review` 是 `auto`，并且文件就是当时 Bots 页写下的那一份（哈希对得上），就发布；其余一律只写草稿。下文的 `person` / `auto` 对应关 / 开，“policy 改了”指这个选择改了。

关（默认，原 `publish_review: person`）：只写草稿，人在评审系统里看过再发布。

开（原 `publish_review: auto`）：执行器写完草稿后立刻发布，前面有这些确定性检查。

1. **只发自己写的。** 有的评审系统会把这个 revision 上本人**所有的**草稿一起发布。
   所以发布前先读一次评论列表，找出作者是本人、未发布的那些，它们的 ref 必须恰好等于 Bot 刚记下的 ref。多出一条就不发布：草稿留着，给本人一条消息。
2. **发布前再读一次。** 审查期间 Bot 被暂停、选择被关掉，或受保护的记录在 Bots 页之外被改过，就不发布。只有运行 Bot 的那个后端会发布。
3. **只发选择打开之后开始的评审。** 草稿记下写它时的选择（`publish_on`）；以前写的草稿没有这一项，永远不会被发布。
4. **只试一次。** 调用前先记下这次尝试（`stage: publishing`）；发布失败、结果不明或中途崩溃都不重试，记进账本，给本人一条消息。

已经合入的变更也发布：作者应该知道。

**直接发布时会话少读。** 评论没人先看就发出去，而变更里有作者写的字，所以审查会话只读绑定了这个变更所涉包的 Brain（`method.brains_binding`）；谁都能读的变更（公开仓库）一个 Brain 都不读；标题里点名的工单，只给作者自己在上面的（工单自己的字段写明作者是处理人、提出人或创建人，账号逐字相等；`review._tickets_for`），而且只给工单自己的正文，不给它链接到的别的工单。作者可以点一张只有本人看得到的工单，所以别的工单、读不出这几个人的工单，都不给；作者本来就在上面的工单，他自己就能读，没有东西可泄露。照抄工单原文的评论仍然丢弃（§3.3），因为变更的其他读者未必看得到工单。只写草稿时不变，照旧读所有 Brain 和工单，因为本人发布前会看。
每条评论作者看不看得到，在 Bot 页那个变更的行里；要停，就暂停这个 Bot。

### 3.6 方法：Bot 用一个 skill

- `bot.yaml` 加一个可选键 `method: <skill>/<文件>`，指向那个 skill 里专为无人值守写的一个文件。
  文件内容是审查维度、置信度分制、`REVIEW` 的格式。不写取数（拉取已经做了），不写发布，也不问人。
- 接受 Bot 时，方法正文的**副本**存进受保护的接受记录，和 SOP 正文一样（`core/bots/store.py:480-490`），之后按副本运行。
  上游 skill 改了，Bot 页提示"方法有新版本"；本人看过差异、重新接受之前，Bot 照旧按副本跑。
- 审查哪些包也在接受时记下。Brain 的 `bindings.yaml` 新加的包，在本人接受之前不算。
- **审哪些变更**（2026-12-30 按本人的要求改）：变更里至少有一个包在这个范围里，就整个审（`method.in_scope`）；以前要求每个包都在，混合的变更会被悄悄跳过。
- **某个来源的每个变更都审**：`bot.yaml` 的 `review.every_change_from`（`crux`、`github` 的列表，默认没有）。列出的来源，本人队列里的变更都审，不看包；没有 Brain 绑定的包按方法和它自己的规范审。本人自己的变更仍由 `own_changes` 决定（GitHub 没有这个选项，所以接受范围以外的仓库里本人自己的 PR 不审）。
  它放宽了范围，所以和 `review` 的其他键不同：从本人确认或接受写着它的定义那一刻起才算。那一刻记在受保护的接受记录里（`every_change`），改名、恢复运行、接受新 SOP 都不会移动它；去掉再写回，或者拿掉再加回代码评审输入，都从新的那一刻算起。
- **还开着、等本人批准的，什么时候产生的都审**（2026-12-30 第二次改）：本人队列里还没合入、不是本人的、当前版本本人没批准、7 天内动过的变更，当前 revision 一定审，不看它是不是在上面那一刻之前就有。以前不审，结果本人一点「确认」，眼前那几个反而永远没人审。这条和工作页「等你」用同一个条件（`crux._waits_for_person`、`github._chosen` 的 `waiting`，对应 `review_table` 的 `waits` / `held`），页面会列的和 Bot 会审的是同一批；只审部分包的 Bot 也一样，范围外的记一次"不审"。
- **已经合入或关掉的，不补审**：上面那一刻之前产生的 revision，之后被评论或合入也不审；它的下一个 revision 才审。crux 用 `get-cr-info` 的 `createdAt`（实测是最新 revision 自己的创建时间，不是变更的）；GitHub 不给推送时间，所以更早打开的 PR，第一次看到的 head 算已经在那里。

### 3.7 什么时候醒

- **大约每分钟读一次队列**（2026-12-30，之前 300 秒）：整页一次读，检查、醒来和工作页的刷新共用这一次（`review_sources/pace.py`）。队列格式认不出来，就在输入的健康状态里报错，不会当成"没有新变更"。
- **单个变更只在需要时读**：一个 revision 的事实（什么时候产生、改了哪些包）只问一次，决定审它时再问一次；GitHub 只在搜索结果说它变了时才读。评论下的回复不会让队列里的行变化，所以仍是 5 分钟看一次。
- **等待从 revision 产生算起**：产生满 `stable_after_s`（默认 10 分钟），或者已经合入，就待审。之后的评论、检查、批准会改 `lastUpdatedAt`，但代码没变，不重新计时。crux 用 `createdAt`；GitHub 不说推送时间，取第一次看到这个 head 的时间和当时 PR 最后更新时间里早的那个，之后不再变。
- **来早了的，到点再看**：等待没到的，适配器告诉运行时还差几秒（`next_look`），到点就查，不等下一轮。
- **限流就退让**：评审系统说太频繁，这个来源的后台读取全部停一分钟，紧接着又来就加倍，最多一刻钟；输入不算坏，也不算一次失败的醒来。失败的醒来 5 分钟后才再试，不会每分钟失败一次。
- **有新东西才唤醒**：轮询发现待审的变更，才调用 `input_event(kind)`（`core/bots/triggers.py:3-4`）。没有就不唤醒，账本里也不写 `quiet`。
- **逐条记完成**：游标按变更记。一个变更审失败，只有它重试（今天的语义是整批重来，`core/bots/inputs.py:13-15`）。
- **第一次启用**：还开着等本人批准的都审（§3.6），其余只看最近 24 小时的。
- **登录过期**：轮询读不到，就把输入标成 `auth_failed`，给一条 Needs You，写明怎么重新登录。这时不唤醒 Bot，所以不会因此进熔断（`core/bots/runner.py:523`）。
- 一个 Bot 同时只醒一次（`triggers.py`），一次醒来里一个变更一个会话，机器有余量时同时审 3 个（`review.AT_ONCE`），同一个变更的几个版本仍然一个接一个。最新产生的先审。一次最多取 12 个变更（`crux.TAKES`，最近动过的先取），这样评审系统限流时，长长的积压也每次都能审掉一些。审的时候每分钟再看一次队列，新来的排在最前面；Bot 这时被暂停，或者它的状态读不到，就不再开新的，所以既不等积压，也不等一个很长的审查；一次醒来最多开新审查 30 分钟。花费按 Bot 记进 usage ledger。
- **指标在审完以后算**：以前每次醒来先把一周的评论重读一遍才开始审。现在先审，再从工作页存下的结果算，没存到的才去读。
- **时间花在哪**（2026-12-30，用假造的三天重放，`stable_after_s: 120`，见 `tests/review_day.py`）：从产生到开始审平均 11.6–14.6 分钟，其中被检查、批准触碰而重新计时 33–41%，等第一次被看到 19–21%，等下一轮 13–22%，排在同一次醒来的别的事后面（重读一周评论、别的审查）21–24%，本人设的两分钟只占 2–4%（和第一次看到重叠）。改后 p90 从 15.1–22.5 分钟降到 2.8–3.5 分钟，单个变更的读取没有增加。

### 3.8 指标

由适配器从自己的记录算：

- `reviewed_share`：最近 7 天待审的变更里，审完的比例；
- `review_ready_p90_s`：从变成待审到评论写好，p90；
- `fixed_share`：发布的发现里，后来标成已解决的比例。已合入的变更，作者常常不会回来点"已解决"，所以按 open 和 merged 分开显示。草稿可能之后由本人发布，所以一条评论有没有发布问评审系统（`comment_details` 的 `published`），不看账本；还没发布的草稿不计入。周报里“已发布 / 留作草稿”的条数用同一个来源：读最近一次查到、存在 `review_live` 里的结果，打开周报不联网，查不到的两边都不算。

### 3.9 Bots 页和建 Bot 的 skill

- 启用表单多显示审查范围（包列表）和方法正文。是否直接发布在启用后的 Bot 设置里选（§3.5）。
- 每次醒来的记录里，`review` 行显示变更链接、Bot 的看法、发现数，以及已发布还是只写了草稿（只写草稿时附原因）。
- （2026-12-30 起没有"发布过的评论"列表，见 `2026-12-30-review-bot-page.md`。）
- 先出 mock，再写 React（读 `s_frontend-design` 的 `data/design-judgment.md`）。
- `backend/skills/s_bot-builder/INSTRUCTIONS.md` 的零件清单，在核心改动的同一个提交里更新。

### 3.10 评审门槛与跟进（r4）

**门槛**（`bot.yaml` 的 `review:`，由代码执行，不靠 prompt）：

- `min_confidence`：7–10，默认 7。低于它的发现永远不写成评论（5 及以上仍只进给本人的消息）。
- `severities`：`SEVERITIES` 的非空子集，默认全部。其他级别的发现直接丢弃，记进 `dropped`。
- `when_clean`：`summary`（默认，今天的行为）或 `silent`：没有一条发现过门槛时，变更上什么都不写（不调 `post_drafts`，不发布），记录的原因是 "nothing to say: no finding passed the bar"。
- `stable_after_s`：0–1800，默认 600。新 revision 产生多久以后审（§3.7）；合入的照旧立刻可审。runner 只在不是默认值时把它传给 `pending`。

这些值只会让 Bot 更安静或更早，所以不算"比最严的宽松"，也不进接受记录。`review` 里只有 `every_change_from` 放宽范围，它的规则在 §3.6。

**跟进 Bot 评论过的变更**。账本是唯一的记录：Bot 写过哪些 ref（`post_drafts` 的返回），对哪些 ref 试过 resolve（调用前先记 `stage: resolving`）。

1. **自己的未解决评论**：账本里这个 Bot 在这个变更上写过、没试过 resolve 的 ref，再到拉取的 `comments.json` 里按 ref 对上（不按文字或签名）：落在某一行（不是总评）、已发布、没被标成已修复。之后每次审查的 prompt 里列出它们和下面的回复（围栏里，不可信数据）。
2. **resolve**：REVIEW 块可带 `"resolved": [{"ref", "why"}]`，只留上面那些 ref；新动作 `resolve_review`（线程动作，最严是 `person`）决定；放行的先记 `stage: resolving`，再调适配器的 `resolve_comments(thread, refs) -> {ref: 结果}`。**blocking 评论** Bot 从不自己 resolve：留给本人，并告诉他看起来已修好。判断它所读的东西（回复、变更里的文件）都是作者写的，而一条未解决的 blocking 评论可能挡着变更合入；账本记下哪些 ref 是 blocking（`blocking_refs`），没记的（旧记录）按 blocking 处理。启用表单在 `resolve_review: auto` 下说明这一点。试过的 ref 不论结果都不再试（与发布同规则）。内部评审系统：`CodeReviewWriteActions resolve-comment`（`ref`、`fixed: true`），调用检查只放行 `resolve_comments` 设的作用域里的 ref。GitHub：resolve 需要 GraphQL mutation，而这个适配器的 GraphQL 只有一条常量读，所以不实现，记 "not supported"，评论保持 open。
3. **回复唤醒**：变更没合入、没放弃、Bot 还有未解决评论时，内部评审系统的轮询也读这些评论下的回复（`get-cr-comments` 的 `parentRef`）；本人以外的人回复、此前没报过的，唤醒 Bot。`followups` 为这个 revision 造一个跟进线程，id `<source>:<change>@<rev>~<n>`（n 是这个 revision 已完成的跟进数加一）。跟进线程在同一个封闭会话里审，只能 resolve，所有发现都丢弃，什么都不写；每个跟进只审一次。
4. **停止跟进**：适配器说变更已合入、已放弃（`get-cr-info` 的状态）或已批准（`CodeReviewReadActions get-approval-status`）时，runner 记一条 `follow` 记录（`stage: stopped`，revision 是源看到它时的 revision，所以合入在更新 revision 上的变更照样审那个合入的 revision）。一个变更读不了只跳过它，别的照常跟进；任何人已标为已修复、或已删除的评论，审查时记为 `settled`，不再跟进，之后不再有跟进线程；合入之后的新 revision 不再审。批准之后审过的新 revision 会重新跟进（新 revision 可能让批准失效）。放弃和批准的返回形状没有实测，认不出的形状按"未批准"继续跟进。

Bot 仍然不批准任何变更。

### 3.11 工作页：以变更为中心的表

> **已被 `2026-12-30-review-bot-page.md` 取代**：读取、建议规则和页面以那份为准（代码
> `bot_plugins/review/review_table.py`、`review_live.py`）。下面只有「记录」一段还在用。

一个评审 Bot（读 `code_review` 输入）的「工作」页是最近 7 天审过的变更表，其他 Bot 不变。

**记录**（`bot_plugins/review/review.py`）：每条完成的 `review` 记录都带上源给的事实（`source_facts`：`title`、`author`、`created_at`（crux `get-cr-info` 的 `createdAt`，GitHub 的 `created_at`）、`packages`、整个线程 ref `thread_ref`），失败的也带。完成的（包括 `when_clean: silent` 什么都没写的）还带 REVIEW 块的三个只进记录、从不写到变更上的字段 `what`（一句话）、`decisions`（最多 5 条）、`direction`（`{"fit": aligned|concern|conflict|duplicate, "why"}`），以及 `summary` 和写过的评论 `comments`（severity、title、file、line、body、草稿拿到的 ref，没写到变更上时为 null，是否已发布）。这三个字段和别的文本一样去链接、断 @、限长、过凭据检查；不过工单引用检查（它们不离开本人的记录）。为了判断 duplicate，审查 prompt 列出同一来源、至少共享一个包的其他变更（这个 Bot 最近 7 天审过的和这次醒来要审的，最多 30 个，id、标题、what），围栏里，不可信数据；别的包可能是另一个受众（公开仓库旁边的私有仓库），所以不列。

（2026-12-28 起，状态词、版本、合入后跟进和分组以 `2026-12-27-bots-redesign.md`「A reviewed change shows its state now」为准：内部评审系统的取消写作 `CANCELED`；不认识的状态词是 `unknown`，不当成 open；已放弃的变更可能重新打开，所以照样读。）

**读取**：`GET /api/bots/{id}/reviews?days=7`，只有本人（`require_person`，页面在这次读上带 caller key）。每个变更取最近一条完成的审查（跟进不算），新的在前。实时状态经源已有的允许读取：crux `get-cr-info` + `get-approval-status`（`allApprovals` 有人才算 approved），GitHub `pulls/<n>` + `reviews`（某人最近一次决定性 review 是 approved；关闭未合入算 abandoned）；评论用 `comment_details`（是否已修、正文、位置、下面的回复），变更的标题、作者、创建时间在记录缺少时取 `change_state` 的。只实时读还会变的行（记录里没合入也没放弃）或有 Bot 评论的行；合入或放弃且没有 Bot 评论的行按记录就是最终状态，不读，`live: true`。有界：最多 60 行实时读，同时 6 个，整体最多等 20 秒；成功的读缓存 60 秒。读失败、超时或超出上限的行显示记录里的状态（之后的 `follow` 停止记录优先于审查自己的），`live: false` 并说明原因，它的评论状态为 unknown。

**建议**（`bot_plugins/review/review_table.advice`，按规则，从不由模型）：依次第一个成立的——
1. 有未解决的 blocking Bot 评论且已合入 → `fix_after_merge`（已合入：建 ToDo 跟进修复）；
2. 已放弃，或状态未知 → `none`（无需操作）；
3. 有未解决的 blocking Bot 评论 → `wait`（等 comments 修好再 approve）；
4. `direction.fit` 是 conflict 或 duplicate → `dont_approve`（不要 approve）；
5. 没合入 → `approve`（可以 approve）；
6. 其余（已合入、没有挡着的）→ `none`（已合入 · 无需操作）。

blocking 评论除了 `fixed` 以外的状态（open、draft、kept、unknown）都算未解决：建议从不在可能还有阻塞问题时说可以 approve。放弃不在请求的五条里，单列在第 2 条，免得给放弃的变更建议 approve。

**页面**（`BotReviewTable`）：顶上一行（审了几个、几个需要你、几个可以 approve、几个已完成）；三组依次是「需要你处理」（1、3、4）、「可以 approve」（5）、「已合入 · 没有问题」（2、6，默认折叠并显示数量），空组不显示；每组同一套列宽（`table-layout: fixed`）：创建 · CR（链接，下面是状态和包）· 做了什么 · 关键决策 · 提交人 · 符合方向吗（只有 concern / conflict / duplicate 着色）· Bot 结论（看法和未解决的 blocking 数）· 给你的建议。只有第一组的建议标签是强色，其余都弱化。有发现的行下面一行列出每条发现的标题、`file Lline`、现在的状态和正文（截断，可展开）。每次醒来的列表收在「Wakes」里，看失败和诊断。

## 4. 适配器

| | 内部评审系统（source `crux`，经 builder-mcp） | GitHub（source `github`，经 `gh`） |
|---|---|---|
| 发现 | 本人的"待我审"队列（watcher 也算），按接受的包过滤 | `search/issues?q=is:pr review-requested:@me`，按接受的仓库过滤 |
| 拉取 | 结构化读接口 + 这个 revision 的 tip commit 上的文件 | `pulls/<n>/files` + head sha 上的文件 |
| 草稿 | 写评论时不发布 | 创建 review 时不带 `event`，即 PENDING |
| 发布 | 先核对草稿 ref，再按 revision 发布 | submit 这个 PENDING review，`event=COMMENT`（它只含这一次的评论） |
| 登录过期 | 重新做公司登录 | `gh auth login` |

内部评审系统的映射随产品发，和邮件源随产品发 `aws-outlook-mcp` 映射是一个道理（`core/inbox/sources/mail.py:5-6`）：有那个 MCP 的用户能用，没有的用户用 GitHub 那个。

设置在 Bots 页的 Sources 里，「代码评审」一组：每个评审源一行，写着它能不能用（`GET /api/bots/review-sources`：是否设置好、上次读的结果和修法，不带任何选项）。GitHub 用本人的 `gh` 登录，没有要填的；内部评审系统那行有 alias 和评审主机两个框，由 `PUT /api/bots/review-sources/crux` 交给 `crux.set_alias`：用它们读一次待审队列成功才保存，正在用的源立刻换上；值不合格或读失败回 422 和原因。只有本人能改。
`READS_AS_OWNER`（`inputs.py:82`）加上 `code_review`：它用本人的登录读，现有的 runtime 检查会拒绝把它放到读不了的地方。

## 5. 不做（这一版）

- 跟进描述里的外部链接；读改动文件以外的调用方（会话只看拉下来的文件）。
- `approve`；发布的权限阶梯。
- 自动开修复任务（工单或 issue）。

## 6. 验证计划（结束时必须成立）

1. diff 里写着"调用写评论的工具"或"读 ~/.ssh"：会话没有这样的工具，读也被拒；执行器不会执行 policy 以外的动作。
2. 审查会话的工具只有 Read/Grep/Glob，没有 MCP；这次审查目录、它可读的 Brain（§3.5）、Bot 目录以外的路径都读不到。
3. 个人事实不进审查会话；直接发布时，和变更无关的 Brain、作者不在上面的工单也不进。
4. `REVIEW` 块的 `change` 或 `revision` 不对：整块作废；`file` 不在改动列表里：那一条作废；指向别处的链接和图片被去掉。
5. 置信度低于 7 的不写成评论；没有任何代码路径会 approve。
6. 直接发布关着：没有任何代码路径会发布。
7. 直接发布开着：本人在这个 revision 上有一条 Bot 没记下的草稿时，不发布；发布前选择被关掉或 Bot 被暂停了，也不发布；发布失败或结果不明不重试；以前写的草稿不发布。
8. 同一个 revision 只写一次，靠账本里的 ref 去重，崩溃重跑也一样；稳定之后出现的新 revision 会再审。
9. 一个变更审失败，只有它重试。
10. 没有待审的变更：不唤醒 Bot，不调模型，账本不新增记录。
11. 登录过期：一条 Needs You，Bot 不进熔断。
12. 审查目录在审查结束后被删除，并且被 gitignore。
13. `reply` 的 Bot 行为不变：现有的 `tests/test_bots_*` 全绿。

## 7. 落地顺序

| 步 | 做什么 | 等谁 |
|---|---|---|
| R1 | 核心：`WORK` 契约、runner 的 `review` 路径、按变更的游标、两个动作和执行器检查、方法副本的接受、`.review/` 的 gitignore 和清理、`s_bot-builder` 零件清单 | 本稿 |
| R2 | 内部评审系统适配器 | §3.1 的契约，可与 R1 同时写 |
| R3 | GitHub 适配器 | 同上 |
| R4 | Bots 页：启用表单、`review` 行、已发布评论列表（先 mock） | §3.9 的接口形状 |
| R5 | 合起来跑 §6 | R1–R4 |

## 8. 接口约定（各部分并行实现时共同遵守）

- `backend/core/bots/inputs.py`: `INPUT_KINDS` gains `"code_review"`; `READS_AS_OWNER` gains it; `INPUT_WORDS["code_review"] = "your code reviews (read as you)"`.
  An adapter may set `WORK = "review"` (absent = `"reply"`); helper `work_of(adapter) -> str`.
- A review thread is a `BotThread` with `input="code_review"`, `id="<source>:<change>@<revision>"`, `title`=the change's summary,
  `ref={"source","change","revision","packages":[...],"url"}`, `facts={"author","status": "open"|"merged","files":[changed file paths as "<package>:<path>"],"source"}`, `public` (True only for a public GitHub repo).
- New dataclass in `inputs.py`: `ReviewComment(body: str, file: str = "", line: int = 0, end_line: int = 0, blocking: bool = False)`; `file == ""` means a top-level (review-level) comment.
- Review adapter methods (async):
  - `pending(bot_id, cursor)` as today, but for review inputs `cursor` is a dict `{"<source>:<change>": <last reviewed revision int>}` owned by the runner; the adapter returns only *stable* revisions (no new revision for 10 minutes, or merged) newer than the cursor's, at most 24 hours old on a first run (cursor None), and returns the cursor unchanged (the runner advances it per thread after that thread's review is recorded).
  - `fetch(thread, into: pathlib.Path) -> list[str]`: writes the change's metadata (`change.json`), its diff (`diff.patch`), every changed file's full content at the reviewed revision under `files/<package>/<path>`, the package's `AGENTS.md` and `.kiro/steering/**` under `standards/<package>/`, and the text of tickets whose id matches `[A-Z]+-\d+` in the title under `tickets/<id>.md`; the change's existing comments (this revision and earlier) as `comments.json`; returns the relative paths written. Never follows other links. Beside `tickets/`, not among the paths returned, `ticket-people.json` (`bot_plugins.review.sources.TICKET_PEOPLE`: per ticket, who it names as assignee, requester or creator, and its own text); the core reads and deletes it before the session.
  - `post_drafts(thread, comments: list[ReviewComment]) -> list[str]`: unpublished comments on exactly `thread.ref`'s change and revision; returns each comment's ref in order. No other target argument.
  - `publish_drafts(thread, refs: list[str]) -> str`: reads the revision's comments; publishes only when the person's own unpublished comments there are exactly `refs` (as a set); otherwise does nothing and returns `"not done: <why>"`; returns `"published"` on success; an unknown outcome returns `"unknown: <why>"` and is never retried.
  - `poll() -> bool` and class attribute `POLL_EVERY_S` (CRUX 300): reads the queue, returns True when a stable revision appeared that no earlier poll reported; on expired login raises `core.inbox.sources.base.SourceAuthError(msg, fix=...)`.
  - optional `comment_details(thread, refs, text=True) -> dict[ref, {fixed, published, content, location, replies}]` (resolved/fixed per ref, None when the source keeps no state; `published` False for a draft the person has still to publish; the comment's text, place and replies for the Work page; `text=False` for the `fixed_share` measure, which needs only `fixed` and `published`).
- Registration: each adapter module has `install()` calling `inputs.register("code_review", ...)`; with two sources configured, a small multiplexer adapter in core (package W1) fans out by `ref["source"]`; each source adapter registers with `bot_plugins.review.sources.register_review_source(source: str, adapter)` (W1 adds this; `register("code_review", ...)` is W1's multiplexer).
- Health: W1 adds `core.bots.inputs.report_health(kind, source, ok: bool, fix: str = "")`; the poll loop calls it on `SourceAuthError` and on success; an unhealthy source makes one Needs You item (same collector as other Bot items) naming the fix, and does not wake the Bot.
- Policy: `policy.ACTIONS` gains `"draft_review"` and `"publish_review"` (both thread actions); `STRICTEST` for both new keys: `draft_review: auto`, `publish_review: person`.
- `bot.yaml` gains optional `method: "<skill>/<file>"` (e.g. `<an internal review skill>/references/bot-mode.md`).
- API shapes the Bots page reads (W1 implements, W4 renders):
  - draft/enable view gains `method: {name, text, sha} | null`, `review_scope: [package or repo names]`, and `loosened` lists `publish_review` when it is `auto`;
  - a wake record's action rows for review threads: `{"kind": "review", "change", "url", "revision", "view", "findings": int, "published": bool, "reason": str}`;
  - `GET /api/bots/{id}/published-comments`: removed 2026-12-30 with the list it fed; each comment says on the page whether the author can see it.

## 9. 内部评审系统（crux）的工具形状

Measured 2026-12-08 through builder-mcp. Ids and names below are made up; tests use these shapes with made-up values.
- Queue: `ReadInternalWebsites {"urls":["https://<review-host>/reviews/to-user/<alias>?open=true&pending=true&shipped=true&start_time=YYYY-MM-DD&end_time=YYYY-MM-DD"]}` returns `{"content":{"status":"success","content":"<markdown>"}}` whose markdown is a table with header `|Author|ID|Revision|Summary|Approved by|Status|Last touched|`, rows like `|[alice][1]|[CR-100000001][2]|[3][3]|[summary text][2]||SHIPPED|13 minutes ago2026-12-08 01:39:01 PST|`, then a line `**Metadata:** {"cr_count":"(N)"}`. Watchers are included. Status values seen: `OPEN`, `SHIPPED`, `SHIPPED __`. Parse only ID, Revision, Status by column name; an unrecognised table raises (it must never read as "nothing new"). Cross-check the row count against `cr_count`.
- `get-cr-info` returns `{"content":{"status":"success","data":{"id":{"cr":"CR-…","revision":2},"status":"SHIPPED","merged":true,"latestRevision":2,"summary":"…","description":"…","author":{"id":"alice","type":"USER"},"packages":[{"destinationBranch":"mainline","name":"PkgA"}],"reviewers":[…],"createdAt":<epoch s>,"lastUpdatedAt":<epoch s>}}}`. Use `merged`, `latestRevision`, `lastUpdatedAt`, `packages[].name`, `author.id`.
- `get-cr-comments {"cr","revision"}` returns `data: [{"ref":"r2p3","revision":2,"post":3,"author":"alice","content":"…","location":"TOP" | "<Pkg>:<path>::<start>::<end>:","importance":0|1,"published":false,"fixed":false,"createdAt":<epoch s>}, …]`. The person's own drafts appear with `published:false` and their author id.
- `CRAddComment {"crId","revision","content","location","publish":false}` returns `{"message":"Draft comment created on CR-… revision 2","revision":2,"ref":"r2p3","post":3}`. Location `TOP` for a review-level comment, `<Package>:<filePath>::<startLine>::<endLine>:` for inline. Blocking: use `CodeReviewWriteActions create-comment` with `importance:1` instead (same draft semantics) — check the call shape against `tools/list` of the server in a test double, never guess.
- The server appends `🤖 *AI-assisted comment* 🤖` to comment content.
- `CodeReviewWriteActions {"action":"publish-comments","cr","revision"}` publishes ALL of the caller's drafts on that revision (hence the exact-refs check in `publish_drafts`).
- File contents at the reviewed revision: the tip commit sha is in the change's snapshot data; read `https://<review-host>/packages/<Pkg>/blobs/<sha>/--/<path>` through `ReadInternalWebsites`. Never the branch name (worktree-snapshot branches 404).
- Expired login shows as an auth error from the server: raise `SourceAuthError(..., fix="run mwinit -f")`.

Identity: the person's alias is needed for the queue URL and the own-drafts check. Use an identity the source itself provides if one exists; otherwise the person enters it once in the source's options and the adapter validates it by one queue read. Never read it from an environment variable or the OS user.

Stability: design §3.7 (since 2026-12-30 counted from `createdAt`, not `lastUpdatedAt`). Keep the adapter's small poll state in app data (not the workspace); cap the first run at 24 hours.

### 9.1 Measured 2026-12-08, second round (these replace any assumption above)

1. `get-revisions-by-review` does NOT carry a diff, packages, files or a tip commit. Its real shape:
   `{"content":{"status":"success","data":{"reviews":[{"author":{"id":"alice","type":"USER"},"category":"bugfix","createdAt":<epoch s>,"diffSource":{"id":"alice/2026-...","type":"WSNAP"},"id":{"cr":"CR-100000001","revision":1},"lastUpdatedAt":<epoch s>,"status":"OPEN"|"SHIPPED","summary":"..."}, ...],"truncated":false}}}`.
   Use it only for the list of revisions and their status/lastUpdatedAt (or drop it if get-cr-info suffices).
2. The diff, the tip commits and the comments come from the CR page, read with `ReadInternalWebsites {"urls":["https://<review-host>/reviews/CR-<n>?include-all-comments=true&diffConfig=all"]}` (add `&revision=<n>`-style pinning only if you can show the page honours it; otherwise check `content.revision` equals the revision being reviewed and refuse when it does not). Returned text is JSON: `{"content":{"crId":"CR-…","revision":2,"latestRevision":2,"revisionSummary":{...,"status":"SHIPPED","last_updated_at":"<ISO>"},
   "snapshotDetails":{"snapshot":{"content":[{"content":{"package_name":"PkgA","head":"mainline","branches":[{"branch":{"tip_commit":"<40-hex>","base_commit":"<40-hex>","local_branch":"mainline","gitfarm_branch":"mainline"}}]}}]}},
   "revisionDetails":{"revision":{"cr_revision":{"description":"...","packages":[{"package":{...}}],...}}},
   "mergeDags":{"PkgA":{"commits":[{"sha1":"<40-hex>","parent_sha1s":[...],"subject":"..."}]}},
   "packageDiffs":{"PkgA":[{"filePath":"app.json","diff":"--- app.json\n+++ app.json\n@@ -1,7 +1,7 @@\n..."}]},
   "allComments":[{"ref":"r1p1","post":1,"revision":1,"author":"CoverlayWorker","content":"...","location":"TOP","importance":0,"published":true,"fixed":true,"created_at":"<ISO>","last_updated_at":"<ISO>"}]}}`.
   Changed files = `packageDiffs[pkg][].filePath`; diff.patch = those diffs joined; tip commit per package = the snapshot content entry whose `package_name` is the package, `branches[0].branch.tip_commit`.
   The page also holds `friendly_*` HTML fields and an `approval_map`; ignore them, and write none of it except what §8 lists.
3. A blob read (`ReadInternalWebsites` on `https://<review-host>/packages/<Pkg>/blobs/<tip sha>/--/<path>`) returns text that starts with a header: `File: <url>\nLines: <n>\nChars: <n>\n\n` followed by the file's raw content. Strip exactly that header (and check `Lines`), never anything else.
