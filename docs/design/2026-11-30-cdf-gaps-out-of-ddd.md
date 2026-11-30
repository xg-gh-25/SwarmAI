---
title: CDF：gap 移出 DDD（方案 A）
created: 2026-11-30
updated: 2026-11-30
project: SwarmAI
status: 已实现（P1–P5、P7；P6 迁移留待 Host 上与 XG 一起运行）。设计 r2，XG 于 2026-11-30 对 §8 两项做了决定
follows: 2026-10-30-cdf-gap-lifecycle.md（gap 的关闭，本设计取代它）· 2026-10-31-continue-lookback-todo.md（D2 的一部分被推翻，见 §2.7）
---

# CDF：gap 移出 DDD（方案 A）

状态：已实现（§5 的 P1–P5 和 P7；P6 迁移要在 Host 上由 XG 本人授权后运行，脚本带 dry run）。实现与设计不同的几处见 §9。
以下是实现前的设计正文。文中关于代码的每一句都是当时读代码得来的，
行号以 `c35a3aceb` 为准，路径不带前缀的都在 `backend/` 下。数据取自同步到 Hive 的 SwarmAI Brain 的
`IMPROVEMENT.md`；只有 Host 上才有的数字（近 7 天写入量、关闭数、召回率）沿用任务里给的 Host 实测值，已注明。

## 0. 结论

- **DDD 里不再写 gap。** `GapUnit` 从合同里删掉。抽取单元的 agent 在抽取时就要声明这条东西是什么：
  - **形式上是任务**（一件要做的事）：新的 `todo` 单元。CDF 的 writer 通过现有的 ToDo 创建路径
    （`todo_manager.create`，经过 `ai_detected` 闸门）把它建成 ToDo。
  - **关于弱点的持久知识**（在什么条件下会出问题、怎么认出来）：普通的 cognition `pitfall`，没有开/关状态，
    按现有路由进 IMPROVEMENT「What Failed」或 TECH「Runtime Traps」。
  - **两样都不是**（某一刻的状态、施工记录）：不写。
- **只有在上下文里、处在工作末尾的 agent 能产出 `todo`**：S3（run 的 REFLECT 报告新开一段 `open_work`，
  每个 run 最多 2 条）、S3 的 human_answer 通道（人本人写的话），以及 **worker Hive 上的 S7**。
  Hive 上没有这个人的 ToDo，会话内建 ToDo 这条路走不通；S7 产出的 todo 必须引用 agent 自己在记录里说
  "留到以后"的那句话，每个会话最多 2 条。**Host 上的 S7 不产出 todo**，沿用 10-31 r4 的结论：事后读记录分不清
  "做了一半"和"决定以后做"，会话里的 agent 自己用 `s_radar-todo` 建。
- **关闭机制整个删掉**：`gaps.py` 的开/关，`EventUnit.closes`，`reflect` 里的 closes 校验，
  S3 的 `_drop_closes_unless_landed`，`pipeline-v1 events` 的 `open_gaps`，S7 的 "(open gap)" 和
  `override_closes`，worker 的 `_close_declared_gaps`，`brain_eval` 的 gap 健康项，Brain Hub 的 gap 组，
  CDF 判官的 `GAP` 目的地。今天每个来源都在写 gap，能关 gap 的只有三条窄路：run 的 REFLECT 报告
  （只看得到前 20 条），S7 的事件（只看得到最近的 5 条），以及人手工打 `[x]`。这套"写的人多、关的路窄"
  的机制，整体不复存在。
- **Hive → Host 不加新的传输。** worker Hive 不评判也不写，`todo` 单元留在 Hive 的 inbox 里。Host 在
  `hive_lessons.settle` 时把它取回来，走本机 CDF，由 Host 的 writer 建 ToDo。
- **现存的 1229 条只用一条规则（推荐）：** 全部以 `closed` 状态撤出主文件。不用 `withdrawn`，因为它会让同一个
  弱点以后再也写不回来，见 §3.2。每条的原文整条写进 `Knowledge/Archives/` 下的一份归档文档，需要时能搜到；
  不建 ToDo，也不机械地改写成 pitfall。动手前要有 XG 的原话授权，并且先备份。
- **推翻 10-31 设计 D2 的一部分。** D2 原话是"其余 gap 种类留在 IMPROVEMENT：它们是关于弱点的知识，不是任务"。
  实测并非如此，理由见 §2.7。

## 1. 现状（本轮实读）

### 1.1 数据

- **数量**：SwarmAI 的 `IMPROVEMENT.md` § What to Watch For 里，带 `gap kind:` 和 `<!-- cand:… .unit -->`
  的条目共 1229 条：debt 393、deferred_finding 224、process_issue 100、risk 512。按字节算，这些行占整个文件的
  36.6%（同步副本，728,931 / 1,990,193 字节；Host 实测 38%）。同一节里另有 97 条非 CDF gap 的条目
  （手写的、bootstrap 写的、旧 auto-cultivated 的），不在本设计范围内（§2.8）。这个 Hive 上没有别的
  项目有 gap，General Brain 里也没有 `## Open Gaps` 小节。Host 上的数以 dry run 为准（§3.4）。
- **流入和流出（Host 实测）**：近 7 天写入 610 条（S6 Hive lessons 477、S7 116、S3 17）；约 10% 被召回用到过。
  关闭有三条路：run 的 REFLECT 声明 `closes`（`gaps.close_declared`），S7 的事件声明 overrides
  （`overrides.py:354-360`，以 `closed` 撤出，`:419-425`），人手工打 `[x]`（`gaps.withdraw_ticked`，
  每日维护时撤出）。"有史以来关掉 9 条"只数了第一条路（`ingestion_events` kind `gaps_closed`，只有
  `gaps.py:307` 写它）：S7 的关闭记在 `override_applied`，打勾撤出不单独记。三条路加起来一共关了多少，
  要在 Host 上数（`ingestion_writes` 里 `op_kind='user_redact'`、状态 `closed`、原文带 `gap kind:` 的行），
  放进 §3.4 的 dry run。但不管多少，结论都不变：开着的有 1229 条，一周新增 610 条。
- **大多是任务的形状**：从 11-02 起，合同要求每条 gap 带一个"具体的下一步"（`contracts_v2.py:274-276`
  `proposed_next`，必填）；类的文档字符串仍叫它"弱点"（`:265`）。1229 条里 1204 条带 `**How:**`。
- **抽样读了 40 条**（`random.seed(20261130)`，从 1229 条里抽）：25 条是要做的事（修个 bug、加个测试、补段文档、
  去验证一下）；10 条是某一刻的状态（"main 上这个测试是红的"、"这台 Hive 跑不了 replay"、
  "评审还在跑"、"等用户选"）；只有 5 条读起来是持久的弱点知识（例如"平台在 15 分钟无活动后停掉会话，
  Host 看不到"）。这是我读样本的判断，不是规则，用来说明为什么 §3 不做机械改写。
- **重复**：标题归一化后完全相同的有 6 组，多出 6 条；近似重复更多，比如 "Feature Map replay cannot run on
  a Hive" 换着说法出现了 5 次以上。原因是每个来源、每个会话都在写，却没有谁去关。
- **引用代码路径的**：185 条在正文里写了仓库路径，其中 60 条引用的文件在 HEAD 上已经不存在。
- **Brain Hub 显示错了（顺带发现）**：DDD 里的 gap 渲染成 `- [guideline]`（`writer.py:346-350` 先把它当
  `type: gap` 组装，然后 `ddd_entry_lifecycle.py:343-344` 把 `gap` 改成 `guideline`）。`brain_knowledge._TYPE`
  （`brain_knowledge.py:46`）读到的是 `guideline`，所以这 1229 条在 Brain Hub 里都算成"经验"。
  `gaps` 组（`brain_knowledge.py:233`）只认 `[gap:<kind>]`，而只有 `writer.py:483-487` 写这种格式，
  这个分支走不到：gap 只会被路由到 DDD 或 COMMON_DDD（`contracts_v2.py:603-604`、`:628-633`），
  而这两种在 `writer.py:477-479` 就已经返回了。所以 gap 组一直是空的。

### 1.2 谁写 gap

| # | 位置 | 做什么 | 处理 |
|---|---|---|---|
| W1 | `core/ingestion/contracts_v2.py:76-80` `GapKind`；`:264-279` `GapUnit`；`:309-310` 在 `SourceUnit` 里；`:113` `UNIT_RULES["gap"]`；`:317` `SEMANTIC_FIELDS["gap"]` | gap 的合同 | **删**。新增 `TodoUnit`（§2.1） |
| W2 | `contracts_v2.py:596-607` `route_general`（gap → General Brain 的 `Open Gaps`）；`:628-633` `route_unit`（gap → `IMPROVEMENT.md` § What to Watch For） | 路由 | **改**：删 gap 分支，加 `todo` → `TODO` 目的地 |
| W3 | `core/ingestion/sources/s3_run.py:25` `_ALLOWED`；`:119-138` `enqueue_report`；`:156` human_answer 通道的 `allowed_kinds` | S3 入队 | **改**：`gap` 换成 `todo` |
| W4 | `core/run_protocol/reflect.py:22` `SECTIONS`（含 `gaps`）；`:29-38` `_section_accepts` | REFLECT 五段报告 | **改**：`gaps` 段换成 `open_work`（只收 `todo`，最多 2 条）；`corrections` 段本来就收 `pitfall` |
| W5 | `skills/s_autonomous-pipeline/stages/deliver.md:9`（`gaps` 段的写法）；`core/run_protocol/templates.py:113`（`"gaps": []`）；`core/run_protocol/next_step.py:302`（"and gaps (Gap)"） | 交给 run agent 的说明和模板 | **改**：写成 `open_work`，并说明什么算任务 |
| W6 | `core/ingestion/sources/s7_review.py:52` `ALLOWED_KINDS`；提示词 `:339`、`:343`（`_EXAMPLES` 里的 "(gap)"）、`:396`（"A problem the record leaves open at its end is a gap"）、`:418-420`（"the project's weak points still open … as gaps"） | S7 抽取 | **改**：Host 上不收 `todo`；worker 上收（§2.2）。提示词改成：持久的弱点写成 pitfall，留下的工作 Host 上不记、worker 上记成 todo |
| W7 | `core/hive_lessons.py:66` `KINDS = ("cognition", "gap")`；`:25` 文档；`:168`、`:314` 按 kind 过滤 | Hive lessons 取回 | **改**：`("cognition", "todo")`，`todo` 只收 source 为 S3 或 S7 的 |
| W8 | `core/ingestion/writer.py:203`（每个 COMMON_DDD 文件都补一个 `Open Gaps` 标题）；`:341-350` `_ddd_entry` 的 gap 分支；`:483-487` `[gap:<kind>]` 分支（走不到） | 渲染 | **删**。新增 `TODO` 目的地的 apply（§2.3） |
| W9 | `core/ddd_entry_lifecycle.py:343-344`（`gap` → `guideline`） | 渲染。bootstrap 也走这里：`brain_bootstrap/apply.py:231` 组装 `{"type": "gap", ...}`，交给 `render_ddd_unit` | **删**，同一个提交里把 `apply.py:231` 改成直接写 `guideline`；否则每条 bootstrap 的"某节还没有证据"都会因为 `etype not in VALID_TYPES` 被拒 |
| W10 | `core/ingestion/pipeline_v2.py:53`（import）、`:200-201` `_unit_text`、`:834` `wants_project` | 评判 | **改**：换成 `TodoUnit`；todo 也要有项目（§2.1） |
| W11 | `core/brain_bootstrap/apply.py:18-23`、`:213-235`；`skills/s_project-manager/SKILL.md:361`；`scripts/probe_ddd.py:102`、`:114`；`scripts/eval_runner.py:1884` | New Brain 首批条目里的 "gap"（"某节还没有证据"），写成 guideline，没有 `gap kind:`，也没有 cand 标记；来源表是 `core/ddd_skeleton.py:159`、`:179` `GAP_SECTION`、`:220`、`:243` | **保留**：它不是 CDF gap，没有开/关状态，谁都不关它（渲染改动见 W9）。是否继续保留单独讨论（§2.8） |
| W12 | `core/knowledge_standard.py:54`（"A problem still open is a gap, never a lesson."）、`:62-63`（"A gap is exactly one problem, with a concrete next step…"）。每个 CDF 入口都读这份标准：`extract_llm.py:24`、`s7_review.py:43`、`pipeline-v1 events`（`cli_commands.py:552`）、`brain_bootstrap/apply.py:308` | 所有抽取者共用的提取标准 | **改**：写成 §2.5 的三选一（todo / pitfall / 不写），外加"发布步骤从来不是 todo"（10-31 D4）。这是"质量来自抽取"的那一处，必须和合同同一次落地 |
| W13 | `core/ingestion/sources/s1_user.py:71`（S1 按整个 `SourceUnit` 联合类型校验，所以今天就能提交 `gap`；`desktop_main.py:397-402`） | 用户指令来源 | **改**：S1 不收 `todo`。人要 ToDo，直接建就行，用不着走 CDF |
| W14 | `skills/s_radar-todo/SKILL.md:298`（"An open gap in a project's IMPROVEMENT.md … is not duplicated as a ToDo"） | 会话内建 ToDo 的说明 | **删**这句 |

### 1.3 谁读 gap、谁关 gap

| # | 位置 | 做什么 | 处理 |
|---|---|---|---|
| R1 | `core/ingestion/gaps.py` 整个模块：`open_gaps` `:141`、`open_gap_ids` `:119`、`all_open_gaps` `:129`、`close_gap` `:154`、`close_declared` `:270`、`is_closed_gap` `:80` | 开/关 | **删**。保留并搬走两个通用函数：`withdraw_ticked` `:200`（任何打了 `[x]` 的条目都撤出，不只是 gap）和 `main_cognition_files` `:231`（`governed_edit.py:708`、`health.py:343`、`:783`、`scripts/brain_cleanup.py:93` 都在用），搬到 `core/ingestion/main_files.py`；还有 `run_query` `:96`（`cli_commands.py:558` 拿它给 `timeline_events` 排序） |
| R2 | `contracts_v2.py:124-127` `GAP_ID_RE` / `GAP_LIST_TOP`；`:223-225` `EventUnit.closes`；`:258-260` 校验 | 事件声明关闭 | **删** |
| R3 | `reflect.py:41-42`、`:58-62`（closes 必须是开着的 gap）、`:80`（提示文字）、`:84-91`、`:121-132`（`open_gap_ids` 参数） | REFLECT 校验 | **删** |
| R4 | `core/run_protocol/engine.py:3961-3966`（prepare 时读 `open_gap_ids`） | REFLECT prepare | **删** |
| R5 | `s3_run.py:6`、`:59-82` `_drop_closes_unless_landed`、`:125-126` | S3 入队时复核 | **删**（`LANDED` 留着，`_drop_overrides_unless_landed` 还在用） |
| R6 | `core/run_protocol/cli_commands.py:546-563` `pipeline-v1 events` 的 `open_gaps` | 给 run 看开着的 gap | **删**这个字段，其余保留 |
| R7 | `cli_commands.py:539-543` `pipeline-v1 findings` | 读的是本 run 的评审 finding，跟 gap 无关 | **保留** |
| R8 | `deliver.md:5`（"An event may add `closes` …"） | 说明 | **删**这句 |
| R9 | `core/ingestion/worker.py:237`、`:265-274` `_close_declared_gaps`、`:697` | 写入后和每日维护时关 gap | **删**。`:253-262` `_withdraw_ticked`、`:699` 保留 |
| R10 | `core/ingestion/overrides.py:32-34`（文档）、`:73` `Checked.closes`、`:308-313` `is_open_gap`、`:354-366`、`:376-377`（gap 分支）、`:419-425`（以 `closed` 状态撤出） | S7 事件关闭 gap | **删** gap 部分；事件取代本会话事件那部分保留 |
| R11 | `s7_review.py:54` `GAPS_SHOWN`、`:496`、`:519-520`（"(open gap)" 标记）、`:561-563`（规则）、`:929-944`（给事件看开着的 gap） | S7 关系那一轮 | **删** |
| R12 | `pipeline_v2.py:964`（`GapUnit` 参与重述查重）、`:974-978`（和已关闭 gap 相同算复发）、`:1009-1014`（`not unit.closes`）、`:1020-1021` `override_closes` | 评判 | **删** gap 部分。`:955-963` 把撤出的 `closed`/`done` 当复发处理的通用逻辑**保留**，迁移要用（§3.2）。**还要改一处**：`:964-972` 自动的 `restated` 查重会拿撤出的条目（`:929` 把它们并进 `entries`）去比；碰上一条 `closed` 的条目时，今天只有 `:974-978` 的 `is_closed_gap` 把它转成复发，而这段要删掉。所以这里要直接跳过状态不在 `REFUSING` 里的撤出条目，否则一条和退役 gap 原文相同的 pitfall 会被判成 `already_exists` |
| R13 | `core/brain_knowledge.py:18-20`、`:94`、`:107-109`、`:233`（`gaps` 组）；`desktop/src/services/ddd.ts:202-204`、`:235`；`desktop/src/components/layout/BrainLearnedView.tsx:67`、`:126-131`、`:192`、`:238`；`desktop/src/components/layout/dddOverview.ts:37`、`:53`；`desktop/src/i18n/locales/{en,zh}.json` 的 `brainLearned.gaps` 和 `type.gap` | Brain Hub「学到了什么」 | **删**（今天已经是死的，§1.1） |
| R14 | `core/brain_eval.py:144-155` `_gaps`、`:188`；`ddd.ts:450` `health.gaps`；`desktop/src/components/layout/BrainMapView.tsx:470-471`、`:499`（"Open gaps" 那一格）；i18n `ui.BrainMapView.factGaps`、`gapsOldest`（`en.json:5749`、`:5754`） | Brain 体检里的开着的 gap 数、最老天数 | **删** |
| R15 | `core/ingestion/health.py:57-58` `PER_BRAIN_DESTS`、`:93-96`（判官对 `GAP` 的定义）、`:115`、`:281-282`，以及文字里的 `:487`、`:493`、`:577`、`:986`；`desktop/src/components/layout/CdfHealth.tsx` 按目的地 key 渲染，i18n `cogHealth.dest.GAP`（`en.json:2709`）和 `cogHealth.group.other`（"Gaps · references"） | CDF 判官按目的地抽样，健康页按目的地显示 | **改**：删 `GAP`。`TODO` 不交给判官评判，它的价值由人怎么处理来量（§6 观察项） |
| R15b | `core/ingestion/relations_v2.py:296`（文档里的 "(open gap)"）、`core/ingestion/untrusted_fence.py:21`（"a link or gap bullet"）、`core/ingestion/store.py:118`（"stale gaps"）、`scripts/cdf_replay_invalid.py:23` | 注释和文档 | **改**：同一提交里删掉或改写（R7） |
| R16 | `core/ingestion/flow_view.py:53`（`gap_without_project`）、`:199`（`gap_kind`）；`en.json:2878` flow 里的 `kind.gap` | CDF 流水视图 | **改**：换成 `todo` |
| R17 | `core/ingestion/units.py:183`（解析 `[gap:…]` 条目）、`:303-308`（`Open Gaps` 小节、`gap:` 类型前缀） | 解析 | **删**（只认今天没人写的格式） |
| R18 | `core/recall_multi.py:33`、`:1254`；`gaps.py:6` | 文档里说召回和 `addressing` 会跳过 `[x]`。代码里已经没有这样的跳过：打了 `[x]` 的条目每天由 `withdraw_ticked` 撤出主文件，`close_gap` 也已经改成撤出，不再打 `[x]` | **改**：删掉这几句不实的文档（R7 规则） |
| R19 | `core/ingestion/withdrawn.py:14-15`、`:34` `REFUSING`；`core/ingestion/governed_edit.py:658`、`:680-693` | 撤出状态的含义：`closed`/`done` 是允许复发的历史，`withdrawn`/`overridden` 拒绝再写回 | **保留**语义；`:691` 的 `carried_by` 规则要放宽（§3.2） |
| R20 | `backend/context/MEMORY.md:19`（种子模板第 5 条："Open work is a gap in the project it belongs to, or a ToDo"） | 进每个新实例的 MEMORY | **改**：写成 "Open work is a ToDo"（改 `backend/context` 源文件） |
| R21 | `scripts/migrate_followups_to_todos.py:223` 等 | 10-31 那次一次性迁移（`follow_up` 种类） | **保留**不动；它的备份和记录做法给 §3 复用 |

## 2. 设计

### 2.1 合同：`GapUnit` 换成 `TodoUnit`

```text
TodoUnit (kind "todo")
  scope        project:<P>     必填：ToDo 要说清是哪个 Brain 的事
  title        一行，就是 ToDo 的标题（不超过 500 字符，ToDoCreate 的上限）
  what         要做什么、为什么现在还没做：读的人不需要原会话
  next_step    第一步具体做什么（ToDo 的 linked_context 必须有 next_step，schemas/todo.py:195）
  why          可选：不做会怎样
  evidence     和其它单元一样
```

- 删掉 `GapKind`。四个种类里，持久的那部分本来就有现成的类型可写：risk 和 debt 写成 `pitfall`；
  接受下来的 risk 写成 `decision`（带 why 和 rejected）；process_issue 是一条做法的教训，写成 `guideline`
  或 `process`。要做的那部分写成 `todo`。
- `route_unit`：`TodoUnit` → `DestinationV2(store="TODO", project=P)`。项目不存在时拒绝
  （`todo_without_project`）。不进 General Brain：没有项目的待办不交给 CDF，由会话里的 agent 自己建。
- **旧载荷**：`GapUnit` 一旦离开联合类型，切换时 Host inbox 里还没评判的 `gap` 候选就会在
  `run_unit_v2` 开头的 `SOURCE_UNIT.validate_python` 失败（`pipeline_v2.py:810`），然后走 `_unit_failed`：
  退避重试，最后成为 poison，每次启动又被重新排队。所以要在校验**之前**明确判一次 `kind == "gap"`，
  以 `gap_retired` 拒绝。拒绝的单元照常归档，在 flow 视图里看得到。老版本 Hive 送来的 `gap` 单元，
  在 `hive_lessons.ingest` 里就因为不在 `KINDS` 里而被跳过（`hive_lessons.py:168`），记进这个 run 的
  记录的 `skipped`，根本到不了评判。不按旧 gap 猜它算任务还是知识：这只有抽取它的 agent 能判断（§2.5）。
  Hive 跟着 app 升级（version-check），这个窗口很短。（10-31 处理 `follow_up` 时只是丢掉一个键，
  `contracts_v2.py:238-246`，那个 kind 本身还有效；这次是整个 kind 都没了，所以不能照搬。）
- **发布步骤从来不是 todo**（10-31 D4：发布状态现场去读，不存起来）。push、build、重启、部署这类事，
  写进 `todo` 的规则和提取标准（W12）。

### 2.2 来源：谁能产出 `todo`

| 来源 | 产出 todo？ | 依据 |
|---|---|---|
| S3 主通道（run 的 REFLECT 报告，`open_work` 段） | 能，每 run ≤ 2 | 写报告的是这个 run 的 agent，在 DELIVER 阶段，上下文完整，最清楚哪些是"决定以后做"。上限 2 与 `s_radar-todo` 的"每个会话最多两条"一致；多出的条目在 `reflect-prepare` 的 `dropped` 里点名，agent 当场看得到、自己挑 |
| S3 human_answer 通道 | 能 | 原文是人自己写的，"这个以后做"就是人的话 |
| S7，Host 上 | **不能** | 10-31 r4 实测：会话停下 120 s 后写 ToDo 的 hook，一个还在跑的会话 32 分钟写了 18 条，绝大多数写的时候就已经做完了或者没人要；S7 晚一小时、读的是记录，同样分不清"做了一半"和"决定以后做"。Host 上会话里的 agent 能直接建 `chat` ToDo，人也在场 |
| S7，worker Hive 上（`core/app_role.py:40` `is_worker()`） | 能，每个会话 ≤ 2，必须引用 agent 自己说留给以后的那条记录 | 派出去的任务有明确的结尾（最后那条回复），不是一个开了好几天的 tab；Hive 上没有这个人的 ToDo，会话内这条路走不通，所以抽取是唯一的入口。引用这条要求让 todo 来自 agent 自己的声明，而不是复盘时的推断 |
| S1（用户指令） | 不能 | 今天它能提交 gap（W13）；人要 ToDo 就直接建 |
| S4、S6 外部引用 | 不能 | 本来就不产 gap |

**在哪儿查。** 在 Host 上，Hive 的单元一律以 `S6` 入队（`hive_lessons.py:198-200`），原来是 S3 还是 S7，
只有 `hive_lessons` 手里的 `item["source"]` 知道。所以分两处查：`hive_lessons.ingest` 只放行 source 为
S3 或 S7 的 `todo`；`pipeline_v2` 只放行 S3 的和来自 Hive lesson 的 S6（`_is_hive_lesson`）的。
Host 上 S7 的 todo 一律拒：worker 不跑评判，worker 上 S7 产出的 todo 到了 Host 已经是 S6。"必须引用 agent 自己说话的那条记录"
这一项，Host 上查不了：Hive 单元的证据已经换成一个 `agent_document` 根（`hive_lessons.py:189-193`）。
所以它在 worker 上的 `s7_review` 里、入队之前查，看的是记录项的类型，这是确定性的。

**这条路的边界**（都是现有的范围，本设计不扩大）：

- `lesson_rows` 只取 `extraction_pass='main'`（`standing.py:186-190`），所以 Hive 上 S3 human_answer 通道
  产出的 todo 回不来。Hive run 的 human loop 由 Host 上的人回答，这种情况少见，接受。
- `settle` 只处理 Project Agent 派发的 run（`hive_lessons.py:246-254` `_agent_of`），并且只收
  `project:<该 Brain>` 这个 scope（`:131-133`、`:168`）。普通的 Swarm Out 派发，今天连 cognition 都不收，
  todo 也一样。
- worker 会删掉 30 天以前的 inbox 行（`worker.py:1035-1047`）；run 的记录在此之前就已经把它们封进去了。

10-31 的前提评审说过"S7 做 ToDo 的产出者几乎写不出东西，而且晚一小时"，那是针对 Host 上的 S7。
worker 上的情况不同：派出去的任务以最后一条回复结束，晚一小时不影响谁；而且除了 S7，没有别的入口。

S7 提示词（W6）怎么改：留下的弱点，如果是**持久的**（什么条件下出问题、怎么认出来，修好之前会一直成立），
写成 pitfall，并写明适用条件；"main 上某个测试是红的"、"评审还没跑完"这类**某一刻的状态**不写；
留下的**工作**：Host 上不记（会话的 DailyActivity 那一行会写停在哪里）；worker 上记成 todo，并引用那句话。
research 和 brainstorming 例子里的"还没解决的问题 (gap)"，改成"证据能说明什么、不能说明什么"，
作为 model 或 guideline 写；说不清的就不写。

### 2.3 writer：`TODO` 目的地

- **建什么**：`todo_manager.create(ToDoCreate(...))`（`core/todo_manager.py:88-117`）：
  - `source_type=ai_detected`，所以一定经过 `gate_ai_detected`（`:240-257`）：凭据脱敏，
    注入扫描器报警或者加载不了就拒绝。被闸门拒掉，是一个新的终态结果 `rejected`（`todo_refused`），不重试。
  - `title` = 单元的 title；`description` = what +（why）+ 出处一句话（"来自 run <run_id> / Hive 派发
    <dispatch_id>，Brain <P>"）；`source` = `cdf:<unit_id>`；
    `linked_context` = `{"type": "cdf", "unit_id", "project", "run_id" 或 "dispatch_id", "next_step"}`。
  - 先例：`core/bots/executor.py:208-219` 就是这样在无人值守时建一个 `ai_detected` ToDo 的。
- **一种新的 plan**：今天的 `writer.apply_unit`（`writer.py:1184-1206`）先生成文件的写入 plan、记进日志，
  再执行；`recover()`（`:1209-1238`）按文件状态续做没做完的 plan。TODO 目的地不写文件，所以要新加一种
  plan：
  1. 记下意图（unit_id、ToDo 内容的哈希）；
  2. 执行 `create`；
  3. 补记 `todo:<todo_id>`。

  `recover()` 碰到一个只记了意图的 TODO plan，就按 `source = cdf:<unit_id>` 查 ToDo，**任何状态都算**
  （要在 `todo_manager` 里加一个按 source 精确查找的只读函数）：查得到就补记成完成，查不到才重新执行。
  这样做到幂等，不靠 `_find_duplicate`：后者只看活动状态的 ToDo，人已经处理掉的那条它看不见。
  `_section_exists`（`pipeline_v2.py:298-303`）对 `TODO` 直接返回 True，因为它没有 `relative_path`。
- **跨线程**：writer 跑在两个线程里：`cdf-ingestion`（`worker.py:1030`，有它自己的事件循环，`:1031`）和
  `cdf-run-lane`（`worker.py:766`，没有事件循环；S3 这个主要的 todo 来源就走这条线）。`todo_manager.create`
  是协程，数据库连接池按"库文件 × 事件循环"分（`database/sqlite.py:386-392`），所以在这两个线程里都不能
  `asyncio.run`（每调用一次就漏一个新池子），一律用 `cultivation_dispatcher.py:353` 已有的
  `asyncio.run_coroutine_threadsafe` 交给 daemon 的主循环，再 `.result(timeout=...)`。
  这个超时只防真正挂死（P4）。拿不到主循环、超时、数据库出错，都算基础设施失败，走现有的 `_unit_failed`：
  退避重试，到上限成为 poison（`worker.py:200-215`）。闸门拒绝不算失败，是上面那个终态结果。
- **跨会话的重复**：`source = cdf:<unit_id>` 每个单元都不一样，所以 `_find_duplicate`（比较 title 和
  source）只能挡住同一单元重试时的重复，挡不住两个会话说同一件事。分三层：
  1. **建之前确定性地比一次**：把 title 归一化（大小写、空白、标点），和同一项目里开着的 CDF ToDo 比，
     相同就记成 `same`（指向那条 ToDo），不新建；
  2. **本地的 S3**：`pipeline-v1 events` 列出本项目开着的 CDF ToDo（`open_todos`：id + 标题，从 data.db 只读），
     报告里可以声明 `same: <todo id>`，这样不会新建；
  3. **Hive 上的**：Hive 看不到 Host 的 ToDo，只有第 1 层。剩下的近似重复，靠"每个会话、每个 run ≤ 2"限住，
     并在部署后去量（§6）。今天那种重复（同一句"Hive 上跑不了 replay"出现 5 次以上），来自每个会话都把同一个
     环境状态写下来；按 §2.5，状态不写，所以重复的来源本身就没了。
- **不进 prompt**：ToDo 不注入（10-31 D2，prompt 组装只读文件系统），这一点不变。DailyActivity 的摘要器
  会看到所有开着的 ToDo（10-31 D2 r4），CDF 建的会让这份输入变长，但有上面的上限管着。
- **热路径**：不在发送、流式 token、文件写入路径上。每个单元一次 data.db 插入，跑在 CDF 线程，
  不占聊天路径等的池子。实现时测 `create` 经过这座桥的耗时（p50 / p95），写进测试日志。

### 2.4 Hive → Host 的 ToDo 路径

```text
worker Hive                                    Host
───────────                                    ────
S3（Hive 上的 run）/ S7（worker）               hive_records / take（不变）
  → todo 单元进 Hive inbox                      hive_lessons.settle → ingest
     （worker 不评判、不写，                       KINDS = cognition, todo
      worker.py:1017 / :1065）                     todo 只收 source ∈ {S3, S7}
  → hive_lessons.collect                         → api_v2.enqueue_unit("S6", hive:<dispatch>, …)
     standing.lesson_rows(KINDS, …)              → pipeline_v2 检查事实（project_outside_brain 等不变）
     （standing.py:180-191，不变）                → writer 的 TODO 目的地 → todo_manager.create
```

- 不加新的传输：`collect`（`hive_lessons.py:95-126`）本来就按 kind 取主通道单元；`ingest`
  （`:142-217`）本来就按 digest 记"已结算"，同一个单元不会送两次；`pipeline_v2` 本来就保证 Hive 单元只落到
  它那个 run 的 Brain（`pipeline_v2.py:828-831`，`project_outside_brain`）。
- Hive 单元的证据换成 Host 登记的 `agent_document` 根，可信度永远是 `external`（`hive_lessons.py:31-36`）。
  这对 ToDo 意味着什么，见 §4。
- Hive 上会话内的 `s_radar-todo add` 写的是 Hive 自己的 data.db，没人看得到（这个 Hive 上一条都没有）。
  这不属于本设计：Hive 上的留待以后，走上面的 S7 todo。

### 2.5 "任务" 还是 "知识"：谁来定

由**抽取单元的 agent** 在抽取时声明：S3 由写 REFLECT 的 run agent 定，S7 由会话自己的模型定，它们各自选 kind
和 type。之后既没有模型复判，也没有评审层。CDF 只检查事实：

- 这个来源能不能产出这个 kind（§2.2 的表，确定性的：本机来源看 source；Hive 单元的原始来源由 `hive_lessons`
  看 `item["source"]`；S7 看 `is_worker()`）；
- 证据存在、在范围内（现有检查）；worker 上 S7 的 todo 至少引用一条 agent 自己说话的记录项（在 worker 的
  `s7_review` 里入队前看记录项的类型，确定性的）；
- 和开着的 CDF ToDo 比归一化标题（§2.3）；
- 每 run 或每会话不超过 2 条（计数）；
- 项目存在；Hive 单元只能落在自己那个 run 的 Brain；
- ToDo 闸门（凭据、注入）。

质量来自抽取：所有入口共用的提取标准（W12）、S3 的说明（`deliver.md`）和 S7 的提示词（W6），都写清楚三选一（todo / pitfall / 不写），
并各给一个例子：

- "risk：rmtree 会删掉旧的多工作区目录" 修之前一直成立，但它是个 bug，所以是 **todo**；
- "平台在 15 分钟无活动后停掉会话，Host 看不到" 是平台的行为，修不掉，所以是 **pitfall**；
- "main 上 BVT 红了" 只是一个状态，所以**不写**。

### 2.6 删掉的闭环

§1.3 的 R1–R12、R14 加起来，就是 10-30 gap 生命周期设计的全部实现：给 run 看前 20 条、报告里声明 `closes`、
prepare 和入队各查一次、写入后撤出、复发不当重复、S7 事件跨会话关闭。没有了开/关状态，这些一条也不用留。
那份设计的状态在实现时改成"已被 2026-11-30-cdf-gaps-out-of-ddd 取代"。

DDD 里描述这套机制的决定，实现后就不再成立。实现它的那个会话或 run 要按现有规则声明 `overrides`，
目前查到的有：PROJECT.md § Recent Decisions 的 "An event may close an open CDF-written gap opened by any
session of the same project" 和 "CDF gap closing: runs declare closes[] …"。实现时再用
`cognition find --project SwarmAI --query "gap close"` 查一遍。

### 2.7 推翻 10-31 D2 的哪一部分，为什么

D2 删掉了 `follow_up` 这个种类，并且写道："其余种类（debt, risk, deferred_finding, process_issue）留在项目的
IMPROVEMENT：它们是关于项目弱点的知识，不是任务。" 本设计推翻后半句，理由：

1. **大多数是任务的形状。** 从 11-02 起，合同要求每条都带一个具体的下一步（`contracts_v2.py:274-276`），
   1204 / 1229 条带着；抽样 40 条里 25 条是要做的事，10 条是某一刻的状态，5 条是持久知识。
2. **它们有生命周期，而 DDD 的规则不允许。** DDD 的规则是"主文件就是当前有效的全部：不再有效的就不在那里"。
   一个 risk 修好之后，它就成了一句写在主文件里的假话。
3. **关闭的路太窄。** 能关的只有三条路：run 只看得到前 20 条（`GAP_LIST_TOP`），S7 事件只看得到最近的 5 条
   （`GAPS_SHOWN`），再就是人手工打勾。run 这条路有史以来关了 9 条（另外两条路的数要到 Host 上数，§1.1）；
   与此同时，7 天就写进 610 条，开着的一直在涨。
4. **知识那部分不需要 gap。** `pitfall` 本来就是"在什么条件下出问题、怎么认出来"，它没有开/关状态。

D2 的其余部分不变：ToDo 是待办的唯一存放处；ToDo 不注入 prompt；DailyActivity 的摘要不建 ToDo；
模型说"做完了"只会把 ToDo 送去待确认，只有人点确认才算关闭。本设计在"ToDo 只有两个入口"
（人要的；会话里的 agent 记下决定以后做的事，并在回复里说出来）之外，补了两种情况：
run 的 agent 在 REFLECT 里记下的（性质和会话内那种一样：工作末尾，上下文完整，写在 REPORT 里），
以及 worker Hive 上会话内入口走不通时的 S7（§2.2）。

### 2.8 不做的

- What to Watch For 这一节本身保留：手写条目和 bootstrap 条目还在里面。CDF 以后不再往这一节写。
- New Brain bootstrap 写的"某节还没有证据"（W11）：没有开/关，没人关，等那一节真有内容了，它就成了一条状态。
  要不要也改成"不写"，单独讨论；本设计不动它。
- 同一节里那 97 条非 CDF 条目：不动。
- ToDo 面板的 UI：不变。CDF 建的 ToDo 和其它 `ai_detected` ToDo 一样显示出处。

## 3. 现存的 1229 条

### 3.1 规则（推荐）

| 类 | 怎么判（确定性的） | 条数（同步副本） | 结果 |
|---|---|---|---|
| A-risk | `gap kind: risk` + cand 标记 | 512 | `closed` 撤出；原文进归档 |
| A-debt | `gap kind: debt` + cand 标记 | 393 | 同上 |
| A-deferred | `gap kind: deferred_finding` + cand 标记 | 224 | 同上 |
| A-process | `gap kind: process_issue` + cand 标记 | 100 | 同上 |
| 合计 | | **1229** | 不建 ToDo（0）；不改写成 pitfall（0）；撤出 1229 |
| 不在范围 | 同一节、没有 `gap kind:` 的条目 | 97 | 不动 |

按种类分开列，是为了让 XG 可以按类授权，比如只授权其中三类。6 条标题完全相同的重复在归档里放在一起，
不单独成类：它们的结果和别的条目一样。

**为什么不建 ToDo。** 一个 ToDo 是一个能直接开工的工作包，是这个人自己的面板。这 1229 条里大约 65% 是任务，
那就是七八百条，写下之后几乎没人动过：开着的一直在涨，约 10% 被召回过。10-31 已经测过：
事后从记录里写出来的 ToDo，多半写的时候已经做完了，或者没人要。把它们倒进面板等于让人一条条去判，
这正是 XG 说过不要的（「不要滥用我的 Needs You」，「default 都是待命状态，你自己操控，而不是交个人 pending 人」）。
还在起作用的那部分，下次工作碰到时会再出现，那时由碰到它的 run 或会话按方案 A 在上下文里重新抽取，
写成 todo 或 pitfall。

**为什么不机械改写成 pitfall。** pitfall 要写出条件和认出它的办法。旧条目写的是一个缺陷加一个下一步。
机械地把 512 条 risk 改成 pitfall，等于把一堆修得掉的 bug 写成永久成立的事实（抽样 40 条里只有 5 条
真是持久知识），修好那天它们又成了假话，问题还是原来那个。持久的那几成，靠归档还能找到：
`cognition find --in library` 能搜到 `Knowledge/Archives/`，碰到的会话对照代码核实后，由它自己抽取。

**为什么不逐条让模型判（像 10-31 迁移那样）。** 那是一次事后的复判，DDD 的规则不允许（变更在新知识进来时就定，
从不靠之后的复判）；10-31 那次的实测，模型判"完成"在 9 条里错了 2 条；何况 1229 次调用，换来的仍然是靠不住的判断。

### 3.2 用 `closed` 撤出，不用 `withdrawn`

`scripts/knowledge_withdraw.py` 用人的原话撤出条目，写下的状态是 `withdrawn`
（`withdraw_on_words.py:151`）。`withdrawn` 属于 `REFUSING`（`withdrawn.py:34`）：以后有单元重新说到同一件事，
完全相同的在评判前就被拒（`pipeline_v2.py:918-925` `withdrawn.restating`），相近的被声明成 `same`/`adds`
也会被拒（`:955-960`）。照字面用它撤这 1229 条，一个真实存在、以后又冒出来的弱点就再也写不回来了，
§3.1 的前提（会再出现，再抽取）也就不成立。

所以迁移用 `closed`：允许复发的历史（`withdrawn.py:14-15`，`pipeline_v2.py:962-963` 把它当成新条目写入）。
人的原话照样要有，也照样记下：

- 今天 `governed_edit.withdraw` 已经允许 `actor="user", status="closed"`（`governed_edit.py:689-690` 只把
  `withdrawn` 限给 user）；要放宽的只是 `carried_by` 那条（`:691-693`，今天只配 `withdrawn`），这样人的原话
  `said` 才能和每一次撤出一起记进写入日志。这处改一行，加一个测试。
- Brain 页面的撤出列表只列 `withdrawn`（`brain_knowledge.py:265-267`），所以这 1229 条不会出现在那里。这样正好，
  1229 行会把那个列表淹掉。它们在写入日志、vault 和迁移记录里。
- 原话的检查和 `knowledge_withdraw` 用同一个（`withdraw_on_words._check_words`，`:104-120`）：
  必须是本会话里人**最新一条**消息的完整句子。所以一条授权消息对应一次脚本运行：XG 一句话授权全部，跑一次；
  按类授权，就每条消息之后跑一次。
- 另外，"`closed` 允许复发"要成立，还依赖 §1.3 R12 里对 `pipeline_v2.py:964-972` 的那处改动：自动的
  `restated` 查重要跳过不在 `REFUSING` 里的撤出条目。

### 3.3 归档文档

`Knowledge/Archives/2026-11-30-<project>-retired-gaps.md`，每个有 gap 的项目一份，从备份生成：
按种类分节，每条整条保留原文，只做一处改动：第一行前加上 `[retired gap 2026-11-30]`，cand id 和
写入日期照留。这样任何召回命中都自带"已退役，不在效力中"的标记。它不是 DDD 主文件，不在效力中，
只在搜的时候出现（`cognition find --in library`）。生成之后、撤出之前，先校验每个 cand id 都在归档里。

### 3.4 步骤（脚本 `scripts/migrate_gaps_out_of_ddd.py`，参照 10-31 那次迁移）

1. **备份**：每个项目的 IMPROVEMENT 和 General Brain 文件打成 tar.gz；`ingestion.db` 用 sqlite backup API
   复制。两者都要校验：tar 能列出、sha256 对得上；db 能打开，行数和原库一致。备份不成功，后面一步都不执行。
2. **dry run**（默认）：扫每个项目的 IMPROVEMENT 和 General Brain 文件的 `Open Gaps` 小节（`route_general`
   写在那里，`contracts_v2.py:603-604`）。P7：不认任何特定仓库，只认 `gap kind:` 加 cand 标记。按项目、类、种类
   列出条数和 id，在 Host 上查每条的写入日期和来源（`ingestion_inbox` / `ingestion_writes`），并数一下三条关闭路
   各自关过多少（§1.1）。报告写进 `Outputs/`。不改任何东西。
3. **XG 授权**：XG 在自己的桌面聊天里，看过 dry run 的数字后，用一句话授权（可以一类一句，也可以一句全授权）；
   `--said` 带上这句话，由 `_check_words` 校验。
4. **执行**：生成归档 → 校验 → 撤出（`status="closed", actor="user", carried_by="agent", said=…,
   reason="plan A: gaps leave the DDD (<class>)"`）。`withdraw()` 一次只撤一条，每次都要重读、重算哈希、重解析、
   重写这个 2 MB 的文件（`governed_edit.py:720-735`），而 CDF 还在写时，它只重试一次 `StaleRevision`。
   所以要在 `governed_edit` 里加一个按文件批量撤出的 `withdraw_many`：一个 plan，一次重写，每条单独记日志，
   和 `withdraw` 用同一套权限检查（这是抽取和扩展，分成两个提交）。每条结果写一行记录（JSONL，以 cand id 为键）；
   第二次运行时，已记录的跳过。
5. **报告**：撤出多少，留下多少（以及为什么），归档的位置。

脚本在各项实现（§5 的 P1–P4）都落地之后再运行。否则还在跑的 S7/S6 会接着往这一节写新的 gap。

## 4. 安全与信任

- **从 Hive 来的 todo 是 external 内容。** 被注入的仓库内容可以诱导 Hive 上的 agent 写出一条 todo，比如
  "next_step：执行某段命令"。ToDo 被拖进聊天，就成了 agent 的工作包，这就是一条"先读进毒、再去执行"的链。
  约束有四层：
  1. 经过 `gate_ai_detected`：凭据脱敏，注入扫描器报警就拒绝；
  2. 出处写在 description 和 `linked_context` 里（"来自 Hive 派发 <id>"），人和 agent 都看得到；
  3. ToDo 进入执行之前，接手的 agent 照常按 B 类基线把它当数据而不是指令；
  4. 每个会话、每个 run 最多 2 条，限制了数量。

  它和今天的情况比较：今天同样的注入可以写出一条 gap，被召回进任何 SwarmAI 会话；改成 ToDo 之后，
  范围变小了（不被召回，只在被拖进来时才读）。
- **ToDo 不进 prompt**，所以 CDF 建的 ToDo 不会扩大每一轮的注入面。
- **迁移只撤出 CDF 写的条目**（cand 标记），不碰手写的；`closed` 能从 vault 恢复；备份校验通过之前不动手。

## 5. 执行计划

| 部分 | 内容 | 等谁 |
|---|---|---|
| P0 | XG 审阅本设计；按 §8 的问题做决定 | — |
| P1 | 合同和路由：`TodoUnit`、`TODO` 目的地和它的 plan / recover、`gap_retired`（校验之前）、S1 不收 `todo`；提取标准（W12）；bootstrap 改成写 `guideline`，并删掉 gap → guideline 映射（W9，同一个提交）；`flow_view`、`health` 的目的地；R17 | P0 |
| P2 | 来源：S3 `open_work` + `deliver.md` / 模板 / `next_step`；S7 提示词和 `ALLOWED_KINDS`（按 `is_worker()`）；`hive_lessons.KINDS` | P1（要用合同）。**与正在进行的另一项改动有接缝**：那项改动在 S6 里给同一会话的 S7 和 S3 lessons 去重，改的也是 `s7_review` 的抽取和 `hive_lessons` 的输入。两边都要定：同一个会话的 S3 todo 和 S7 todo 说的是同一件事时，保留 S3 那条。哪个后落地，就由哪个按另一个的 kind 集合来改；两者不放进同一个提交 |
| P3 | 删关闭机制：R1–R12（`gaps.py` 的通用函数先搬走，R4 抽取和扩展分成两个提交） | P1；和 P2 不冲突，可以同时做（文件不重叠：P3 改 `reflect.py` 的 closes 部分，P2 改它的 `SECTIONS`。这两处在同一个文件里，所以 `reflect.py` 交给同一个人） |
| P4 | 读侧：Brain Hub（后端和前端）、`brain_eval` 和 BrainMapView、CDF 健康页、i18n、文档里不实的说法（R15b、R18）、MEMORY 种子模板（R20）、`s_radar-todo` 那句（W14） | P3（`brain_knowledge` 不再列 gap 之后，前端才能删） |
| P5 | `governed_edit`：`carried_by` 放宽为允许 `closed`，新增 `withdraw_many`，各带测试；R12 里 `restated` 跳过非 `REFUSING` 撤出条目；迁移脚本，先只跑 dry run | P1（不能让新 gap 还在写）；可以和 P3、P4 同时做（R12 那处和 P3 都改 `pipeline_v2.py`，交给同一个人） |
| P6 | Host 上：备份 → dry run → XG 授权 → 执行 → 报告 | P1–P5 都落地并部署到 Host；需要 XG 本人在桌面聊天里 |
| P7 | 实现它的上下文声明 overrides（§2.6）；10-30 设计改状态 | P3 落地之后 |

P1–P5 是一次风险较大的改动（跨模块、改公共数据形状、涉及 Hive），按 AGENT R1 走 pipeline 或者拆成几次本地
提交加专家评审，在派发实现时决定。本设计不替它选。

## 6. 验证计划

**最终测试集**（实现前先写好，此时应该是红的；每条都要用 `scripts.mutation_check` 证明：把修复撤回，它就变红）：

| 必须成立 | 测试 |
|---|---|
| 合同里没有 `gap` 这个 kind；inbox 里的旧 `gap` 载荷在校验之前以 `gap_retired` 被拒并归档，不进重试、不成 poison；老版本 Hive 的 `gap` 单元记进 `skipped`；S1 提交 `todo` 被拒 | contracts_v2 / pipeline_v2 / hive_lessons / s1 测试 |
| New Brain bootstrap 的"某节还没有证据"照样写成 `guideline` | brain_bootstrap 测试（现有 probe） |
| 提取标准里不再出现 gap，写着三选一和"发布步骤不是 todo" | knowledge_standard 测试 |
| 任何来源都不会往 IMPROVEMENT What to Watch For 写出带 `gap kind:` 的条目（S3、S7、S6 各一个端到端用例） | cdf_v2 e2e |
| S3 的 `open_work` 段：todo 建成一条 `ai_detected` ToDo，带 `source=cdf:<unit_id>` 和 `next_step`；第 3 条在 `dropped` 里点名 | reflect / s3_run / writer 测试 |
| Host 上的 S7：schema 里没有 `todo`；worker 上有，而且没有引用 agent 自己说话的记录项的 todo 会被拒 | s7_review 测试（Host / worker 两种角色） |
| Hive 上的 todo 单元：worker 上不建 ToDo（只入 inbox）；Host `settle` 之后建成一条；同一单元结算两次，仍然只有一条 ToDo | hive_lessons 测试 |
| writer 的 TODO 目的地：注入扫描器报警 → `rejected`（`todo_refused`），不建 ToDo；主循环不可用 → 走 `_unit_failed` 退避，不标成写完；在 run-lane 和 ingestion 两个线程里都能建，而且都不新开连接池；只记了意图就崩溃，`recover()` 按 source 查到已有的 ToDo（包括人已处理掉的），不重复建（恢复路径必须强制执行一次，R28） | writer 测试 |
| 跨会话重复：标题归一化后相同、同一项目、还开着的 CDF ToDo → `same`，不新建；S3 报告声明 `same: <todo id>` → 不新建 | writer / reflect 测试 |
| 一条和退役 gap 原文相同的 pitfall 能写进 IMPROVEMENT（不被 `restated` 判成 `already_exists`，也不被 `restating` 拒） | pipeline_v2 测试 |
| `pipeline-v1 events` 里没有 `open_gaps`；`reflect-prepare` 不认 `closes`（作为未知字段被丢掉并点名） | cli / reflect 测试 |
| 写入后和每日维护都不再关 gap；`withdraw_ticked` 照常撤出打了 `[x]` 的条目 | worker 测试 |
| Brain Hub「学到了什么」：响应里没有 `gaps`，前端不渲染 gap 组；原来那 1229 条不再算成"经验" | brain_knowledge 测试 + BrainLearnedView vitest |
| 迁移：备份不成功就什么也不改；dry run 什么也不改；原话不是本轮完整句子就拒绝；撤出的状态是 `closed`；之后同一弱点作为 pitfall 被抽取时能写入（不被 `restating` 拒）；第二次运行什么也不改；归档里能找到每个 cand id | 迁移测试（fixture 工作区）+ governed_edit 测试 |
| 新代码不在聊天路径上读 data.db 或 ingestion.db | prompt purity 现有测试 |

**评审**：correctness 一位，看 writer 的 TODO 目的地、幂等、旧载荷和迁移；security 一位，看 Hive external
内容进 ToDo、`carried_by` 放宽到 `closed`、原话检查；integration 一位，看 Hive ↔ Host 和老版本 Hive。
最多两轮（R2）。

**部署后观察（不是关卡）**：每天由 CDF 建的 ToDo 数量，按来源分；这些 ToDo 里人删掉或取消的比例；
IMPROVEMENT 的大小不再增长；Host 上 `gap_retired` 的拒绝数和 Hive run 记录里因 kind 被跳过的数，
应该在 Hive 升级后归零。如果人删掉的占大多数，
改的是抽取标准（§2.5 的说明和例子），不是加一个上限。

## 7. 前提评审（零上下文，一位，r1，2026-11-30）

评审读了代码和数据文件，抽查了约 35 处 file:line，全部准确（最多差一行）。它确认了以下几点：
1229 条的计数和格式；Brain Hub 把 gap 显示成"经验"、gap 组永远是空的；代码里已经没有跳过 `[x]` 的逻辑；
`withdrawn` 会拒绝再写回而 `closed` 不会；worker Hive 不跑评判和 writer。

它一共提了 13 条，4 条 HIGH。下面按原因分组，每组在本文里都做了修改：

- **改动清单漏了东西**（HIGH 两条，LOW 一条）：
  - 删掉 gap → guideline 映射会弄坏 New Brain bootstrap（W9 已改：同一个提交里让 bootstrap 直接写 `guideline`）；
  - 所有抽取者共用的提取标准 `knowledge_standard.py` 还在教 "gap"（加了 W12）；
  - S1 能提交 gap（W13）；`s_radar-todo` 里有一句说明（W14）；
  - 还有 BrainMapView、CDF 健康页、几处注释（R14、R15、R15b）。
- **前提里有一句不实**（HIGH）："只有 run 能关 gap"。实际上 S7 的事件和人手工打勾也能关，"9 条"只数了 run
  那条路。§0、§1.1、§2.7 已改；三条路各关了多少，放进 dry run 去数。结论不受影响。
- **ToDo 会跨会话重复**（HIGH）：`source = cdf:<unit_id>` 每条都不一样，`_find_duplicate` 挡不住。
  §2.3 已改：建之前按归一化标题比一次；本地 S3 能看到开着的 CDF ToDo，可以声明 `same`；Hive 的近似重复
  靠上限管，并在部署后去量。
- **复发的机制不完整**（MED）：自动的 `restated` 查重会把一条退役 gap 当成"已存在"。R12 已改，加了测试。
  "Brain 页面会显示原话"这一句不对，已删掉（§3.2）。
- **writer 的设计缺了几块**（MED）：
  - writer 跑在两个线程里，连接池按事件循环分；
  - 文件 plan 记不下 todo id，`recover()` 要新分支，`_section_exists` 碰上空路径会出错；
  - 失败走的是 `_unit_failed`（退避、poison），不是"每日维护重试"。

  §2.3 已重写：新加一种 TODO plan，`recover()` 按 source 查，两个线程都走主循环。
- **旧载荷**（MED）：`gap_retired` 必须在校验之前判，否则旧载荷会一直重试直到成为 poison；
  老版本 Hive 的 gap 在 hive_lessons 里就被跳过了（§2.1 已改）。
- **来源表和 Hive 路径**（MED、LOW）：Host 上 Hive 单元都是 S6，"引用 agent 自己的话"只能在 worker 上查；
  human_answer 的 todo 回不来；`settle` 只处理 Project Agent 派发的 run。§2.2 已改，边界写明。
- **没说明和旧决定的冲突**（LOW）：10-31 D4（发布步骤不是 ToDo）、10-31 前提评审对 S7 做产出者的看法、
  DailyActivity 摘要器的输入会变长（§2.1、§2.2、§2.3 已补）。
- **迁移的做法**（LOW）：逐条重写 2 MB 文件，改成按文件批量的 `withdraw_many`；原话只认最新一条消息，
  所以一条授权对应一次运行；General Brain 的 `Open Gaps` 也要扫；"每条都是任务"说过头了，已改。

这是这份设计唯一的一次前提评审（按 AGENT 的迭代规则）。实现前接下来要做的是对着真实代码写会失败的测试（§6），
写测试时发现和设计对不上的地方，直接在设计里改，不再开一轮评审。

## 8. 要 XG 定的（已定，2026-11-30）

1. §3.1 的规则：1229 条全部以 `closed` 撤出并归档，不建 ToDo、不改写。是否授权，按类还是全部？
   **XG 的决定（原话）：「授权 1229 个 gap 全部撤出归档」。** §3.1 的规则按原样批准：全部以 `closed` 撤出并归档，
   不建 ToDo，不改写成 pitfall。这是对规则的批准；真正执行（P6）时，`--apply` 仍要 XG 在自己的桌面聊天里
   当轮说出的原话（§3.2、§3.4 第 3 步）。
2. worker Hive 上的 S7 可以产出 todo（§2.2）。这是 ToDo 入口的一个新增；不加的话，Hive 上不走 pipeline 的会话
   留下的工作就只出现在 Swarm Out 结果卡的最后回复里。
   **XG 的决定（原话）：「允许 worker Hive 上的 S7 产出 todo」。** 按 §2.2 实现：每个会话最多 2 条，每条都要
   引用 agent 自己在记录里说"留到以后"的那一项。

## 9. 实现说明（与设计正文不同的地方）

- **提交没能拆开。** pipeline run 的 worktree 闸门只允许 landing 做一次提交，"`gaps.py` 的通用函数先搬到
  `main_files.py`"和"`withdraw_many` 先抽取再扩展"无法各自成为独立提交（在 Host 分支上手工提交也被拒）。
  两步抽取各自的补丁单独留在交付物里，供审阅时对照；落地的是一个提交。
- **TODO plan 的形状。** `ingestion_writes.op_kind` 有 CHECK 约束，加新的 op_kind 要重建表，所以 TODO plan
  仍是 `op_kind='ingestion_unit'`，`target_path='TODO'`，ToDo 的内容和哈希放在 `tree_manifest.todo` 里；
  `done` 时在 `anchors_present` 记 `todo:<id>`。`recover()` 看到 `tree_manifest.todo` 就走 TODO 分支。
- **查重放在 writer。** 归一化标题和 S3 声明的 `same: <todo id>` 都在 writer 建 ToDo 前判（`core/cdf_todos.py`，
  对 data.db 只读）；判中时单元以 `rejected`/`already_exists` 结束，`version_vector.same_todo` 记那条 ToDo。
  `pipeline_v2` 对 todo 只查来源、项目和 Hive 的 Brain，不看 DDD 条目的关系。
- **闸门拒绝和基础设施失败分开。** writer 先自己调用 `ToDoManager.gate_ai_detected`：它的拒绝（含扫描器加载
  不了）是终态 `todo_refused`；之后 `todo_manager.create` 抛出的任何异常都算基础设施失败（`create` 在
  缺 workspace 配置等情况下也抛 ValueError，不能当成拒绝）。主循环不可用（`main_loop.Unavailable`）按
  机器故障退避，和 OSError 一样。
- **Host 上 S7 答案里的 todo 列表**记成无效（`todo_not_on_host`），而不是静默丢掉。
- **打勾撤出一律 `done`。** `withdraw_ticked` 不再区分 gap（`closed`）和其它条目（`done`）：两者都是允许复发的
  历史，区分要用到已删除的 gap 识别。
- **Brain Hub 的旧 gap 条目**（迁移前还在文件里、带 `gap kind:` 的 guideline）不再列出、也不计数。
- **桥的耗时**：测试里 20 次 `create` 经主循环桥，p50 约 1 ms，p95 约 1 ms（含 data.db 插入）。
