---
title: "Project Agent 由 DDD 生成：CDF 只写 DDD，合同从 DDD 渲染"
created: 2026-12-01
updated: 2026-12-01
project: SwarmAI
status: r2（XG 2026-12-01 确认方向：「Project Agent 标准 from DDD, CDF update DDD 不直接 update Project Agent; Project Agent rules, policies from DDD」；r2 按一次零上下文前提审查修订）
supersedes: docs/design/2026-11-09-project-agent-contract.md §4（rules）以及定义里的 identity.summary、intake.handles、watches
related:
  - docs/design/2026-11-09-project-agent-contract.md
  - docs/design/2026-11-27-bots.md
---

# Project Agent 由 DDD 生成

> **r1 → r2**：前提审查（零上下文，逐条核对代码）推翻了 r1 的政策来源。r1 把 PRODUCT.md 的 Vision、Strategic
> Priorities、Non-Goals 整节当政策送，有三处错：(1) CDF 接收任何依据的单元进 DDD（`pipeline_v2._admitted` 对 DDD
> 返回 True），整节送就把 agent 推断的、读网页得来的内容当成政策送进每个会话，违反 R22，也打开注入口；(2) 人的长期
> 要求实际落在 PROJECT.md 的 Recent Decisions（`contracts.DDD_MATRIX` 的 decision 行；抽取提示要求不从单个会话写
> principle），不在这三节，r1 自己的证据里 5 条就落在 PROJECT.md / IMPROVEMENT.md；(3) 已有一处"固定送的产品节"
> 定义（`recall_multi.DDD_PURPOSES["requirement"]`），r1 是第二处。r2 改为**按依据选**：这个 Brain 的 DDD 里、CDF
> 记录依据为"人的原话"的现行条目，不看在哪一节。审查的另外几处（skeleton 判定、identity 的其他读者、revision 与老
> Hive、专家拿不到政策、迁移的写入者）也都修进了正文。

## 0. 一页结论

Project Agent 定义（`project-agent.yaml`）今天混着三种东西：这个 Brain 的活怎么跑（modes、检查、技能、gates）；
起草器写的 DDD 知识副本（`identity.summary`、`intake.handles`、`watches`）；人的原话（`rules`）。后两种绕开了 CDF，
不声明类型、范围和与已有条目的关系，不能被覆盖，会和源头漂移。结果是合同里出现"你是怎么看"这样的原话、离开上下文
读不懂的句子、一次性的功能需求，以及和产品规则重复的内容。

本设计的链路：

```
人的话 / 会话 / run ──► CDF（唯一写入者；给每条记下依据：user / measured / inferred / external）──► DDD
                                                                                                │
   ① AGENTS.md「What this DDD is」──► 身份                                                      │
   ② DDD 里依据为 user 的现行条目（任何一节）──► 这个 Brain 的政策（每条整条）◄──────────────────┘
   ② 其余 DDD 条目 ──► 按改动召回（现有召回），不进合同
   ③ 3-gates、④ 技能、⑤ bindings + 仓库 CI ──► project-agent.yaml：只剩"怎么跑"（aliases、modes、gates.enforce）
                                    │
     Host 渲染合同（身份 + 政策 + 怎么跑），派单时把政策的文字放进 spec 和 pin
                                    ▼
             本机聊天约定块 · 审查专家（contract_for_run）· Hive 任务文本（task_spec）
```

- CDF 只写 DDD，没有任何路径写 `project-agent.yaml`。yaml 不存任何知识。
- 政策 = 这个 Brain 的 DDD 主文件（PRODUCT / TECH / IMPROVEMENT / PROJECT）里，`unit_basis` 记为 `user` 的现行条目。
  这是 CDF 已有的事实：原话在被引用的人的消息里原文找到，且（会话引用了外部内容时）一次只看人的消息的核对确认这句话
  说的就是这条内容（`pipeline_v2.Facts.words_hold`）。和 STEERING 收条目是同一个标准（R22），所以政策进每个会话
  不打开注入口。条目被新决定覆盖或被撤回，就不再是政策。
- 人对一个 Brain 的长期要求，照常作为 CDF 单元提交（`scope: project:<B>`，带 `user_quote`），落在 CDF 认为它该在的
  那一节；它是不是政策，只看依据，不看位置。

## 1. 为什么（对照产品规则）

| 产品规则 | `rules` / 副本字段违反了什么 |
|---|---|
| CDF 是 MEMORY / EVOLUTION / TIMELINE / DDD 的唯一写入者，产出知识的 agent 声明类型、范围、关系（SELF "Memory management"，AGENT R22） | `rules` 由 `scripts.project_agent_rule` 直接写；summary、handles、watches 由起草器写；都不声明关系，不能被覆盖 |
| 项目是什么、定了什么都在它的 DDD；主文件只放现在有效的（SWARMAI "What a DDD is for"） | 同一件事在 DDD 和 yaml 各存一份，yaml 那份不随 DDD 的覆盖而变 |
| 一个 Brain 多扇门，标准一致（SOUL P8） | `rules` 这扇门只核对"字和人说的一样"，类型、范围、关系都不看 |
| 复用已有机制（C094） | 原话核对 CDF 已有（`user_quote`、`user_check`）；按范围分流 CDF 已有（`pipeline_v2.run_unit_v2`）；每条的依据 CDF 已记（`unit_basis`） |

证据（2026-12-01 本机）：SwarmAI Brain 的 7 条 rules 里 5 条 CDF 早已写进 DDD，写得更完整（PROJECT.md 的
"The elastic Hive's standby is the Host's…"、"One SwarmAI AWS account…"、"Whoever dispatches a run answers for it…"、
"All Hive settings live in Swarm Out settings…"，IMPROVEMENT.md 的 "Default Hive idle selector offers Never…"）。
CDF 为了让两边不打架加了 `is_brain_rule_quote` 去重。其他 8 个 Brain 的 rules 为空，但 summary、handles、watches
同样是起草器改写的副本（例：IVTHub 的 summary 是一串术语，SecDLC 的 research 与 review 两个 mode 技能几乎相同）。

## 2. 政策按依据选，为什么

| 选法 | 问题 |
|---|---|
| 固定几节整节送（r1） | 节里的条目依据各异（DDD 收任何依据）；人的要求实际不落在这几节；和 `DDD_PURPOSES["requirement"]` 的固定节重复 |
| 召回挑"像政策的" | 挑选不确定，保证不了送到 |
| **依据为 user 的现行条目（r2）** | 确定（一张表的一列）；标准和 STEERING 一样；与位置无关 |

实测（2026-12-01，`ingestion.db` 的 `unit_basis` 对四个主文件的 `<!-- cand:… -->` 标记）：SwarmAI 有 26 条依据为
user 的现行条目，约 21k 字（PROJECT 21 条、IMPROVEMENT 3 条、PRODUCT 2 条）；其余 8 个 Brain 为 0。上面那 5 条的依据
记为 external 或 inferred，因为 fence 之前写入的条目被整体补记为 external（`untrusted_fence`），且现在 DDD 单元只要
引用过外部内容，就不跑 `user_check`（`pipeline_v2.run_unit_v2` 只对每轮注入的文件跑）。

所以本设计在 CDF 里改一处：**带 `user_quote` 的项目单元也跑 `user_check`**（与 MEMORY / EVOLUTION 用同一个
`grounds` 问法）。确认了，依据记为 user；没确认，照旧按其他事实记。这只增加带原话的项目单元的一次模型调用，和
每轮注入的文件同一个标准。政策通道由此成为第四扇"只收人的话"的门，P8 下与 STEERING、MEMORY、EVOLUTION 一致。

政策的大小在渲染时记录，不设上限、不截断（R23）；变大时由 CDF 的覆盖声明保持精简。

## 3. 逐字段

| 现在的字段 | 是什么 | 改成 |
|---|---|---|
| `rules` | 人的原话，绕开 CDF | 删除。见 §2、§5 |
| `identity.summary` | PRODUCT.md / AGENTS.md 的改写副本 | 删除。一个读取函数 `identity(project_dir)` 给所有读者：AGENTS.md 的 `## What this DDD is` 段（去掉 `<!-- … -->` 注释）；General Brain（`Knowledge/Library`，没有 AGENTS.md）用产品自带的一句身份（`task_spec` 已有的那句） |
| `intake.handles` | 起草器写的"接什么活" | 删除。选 Brain 用身份和各 mode 的 `when` |
| `intake.aliases` | 人给 Brain 起的别名 | 保留（Bots 的 `research.brain_catalog` 和 `_merge` 都在用） |
| `intake.repos` | ⑤ 绑定的副本 | 读时从 `bindings.yaml` 取 |
| `watches` | TECH.md 约束与坑的副本 | 删除。审查专家拿政策（§4）；改动相关的 TECH / IMPROVEMENT 条目照旧由现有召回送给 correctness 专家，其余专家照旧拿 DDD 简图（`engine.py` 经 `addressing.ddd_map(…, "brief")`），本设计不扩召回 |
| `modes`、`default_mode` | 怎么跑 | 保留，起草器生成；setup / validations 照旧标出处，派单时核对仓库 |
| `gates.enforce` | 从 ③ 的脚本里选强制哪些 | 保留，名字照旧对 `3-gates/` 核对 |

"还没起草"（`project_agent_standard.is_skeleton`）改为：没有身份（`identity()` 为空）或没有一个带 `when` 的 mode。
它的三个使用者同步：`project_agent.dispatch_problems`、准入 / P6、`scripts/verify_ddd_complete.py`。

## 4. 三个入口与每扇门

- **合同渲染**：`project_agent.render_contract`（本机聊天）、`contract_for_run`（pipeline 审查专家，经
  `engine._brain_contract_block`）、`task_spec`（Hive 任务文本）都从同一个函数取 `identity()` 和 `policies()`。
  `contract_for_run` 记录 `{"policies": [...]}` 代替 `rules` / `watches`，`run_protocol/contract.py` 与 `audit.py`
  的计数随之改。Hive 任务文本的 `Rules:` 改为 `Policies:`，注明"这个 Brain 的人的要求，出自 DDD，排在产品规则之后"。
- **revision 与老 Hive**：`project_agent.revision` 的算法不变（定义文件 + 技能目录 + 3-gates）。政策和身份不进
  revision：Host 渲染出文字，放进 spec 和 pin，Hive 只用 pin 里的文字，不自己去 DDD 取，也不哈希它们。所以 CDF 写
  DDD 不会让 spec 过期、不会挡住冻结后的子单，老 Hive 收到多出的 `policies` 字段照旧可用；新 Hive 收到老 Host 的
  `rules`，按政策同样渲染，不报错。
- **CDF 抽取**（`ingestion/sources/s7_review.py` 的 `_WHERE`）：删掉"用 `scripts.project_agent_rule add` 记"，改成：
  人对一个 Brain 的长期要求，按 `scope: project:<B>` 提交，带人的原话作 `user_quote`。
- **CDF 核对**：带 `user_quote` 的项目单元跑 `user_check`（§2）。删掉 `is_brain_rule_quote` 去重；`flow_view._KNOWN`
  保留 `brain_rule` 原因码，只为读老账本行。
- **会话上下文**：删掉 "When the person states a standing requirement for this Brain, record it with … project_agent_rule add"。
- **原话核对搬家**：`whole_sentences`、`quote_key`、`_norm`、`MIN_CHARS`、`persons_words`、`RuleError`、`rules_dir`
  搬到中性模块 `core/person_words.py`，核实记录目录不动；知识撤回（`withdraw_on_words`、`knowledge_withdraw`）和
  Bot 目标（`bots/store.py`）改为引用它，行为与已有记录不变。
- **删除**：`scripts/project_agent_rule.py`；`run_owner_gate` 针对它的部分；`project_agent_session` pin 里的规则；
  `project_agent_draft._merge` 对 `rules` 的保留；Hub 的规则区（`ProjectAgentView.tsx`、`ddd.ts`、i18n
  `ui.ProjectAgentView.rules*`），改为显示身份、政策（注明出处文件与行）、modes；`s_project-manager` SKILL.md 与
  `templates/project-agents/STANDARD.md` 里 rules、summary、handles、watches 的起草说明。
- **其他 identity 读者**：Bots 的 `research.brain_catalog`、`routers/ddd_brain.py` 的 General Brain 描述、
  `task_spec` 的 Brain choices，全部改用 `identity()`。

## 5. 已有数据

- **唯一写入者是启动迁移**：`project_agent_migrate`（每次启动按 `std.ordered` 重写）。把 `rules` 加进退役键之前，
  迁移先把整段 `rules` 原样追加到 `<Brain>/.artifacts/project-agent/rules-archive.md`（原话、日期），确认写成功再去掉；
  写失败就保留这个文件不动。迁移已有的、按字节核对的 `BACKUP_DIR` 备份照旧。核实记录不删。归档不进 DDD（不是 CDF
  的写入），程序也不替人判断每条该归哪一类。summary、handles、watches 是副本，直接退役。
- **本机 SwarmAI 的 7 条**：会话结束后的回顾会读到本会话里人贴出的 7 条原话，作为带原话的 CDF 单元抽取；新代码上线
  后它们的依据按 §2 核对。上线后检查政策里有没有它们，缺的在聊天里请人说一句，而不是由程序代写。

## 6. 代价与被拒的方案

- **代价**：一条新要求要等 CDF 写进 DDD 才成为政策（会话安静 60 分钟后的回顾）。当前会话本身已有这句话；马上要
  派单时，派单的会话把它写进任务文本。带原话的项目单元多一次 `user_check` 调用。
- **被拒：固定节整节送（r1）**。见 §2。
- **被拒：给每条规则加一个 agent 写的"规则正文"字段**。仍是第二个写入者。
- **被拒：长期要求放回 STEERING**。STEERING 不随 Brain 走，且进每个 Brain 的会话。
- **被拒：政策进 revision**。CDF 写 DDD 会让每张 spec 过期、挡住冻结后的子单、让老 Hive 全部拒单。
- **被拒：扩召回给所有专家**。每位专家多一次召回、提示变大，这一单不需要。

## 7. 验证

最后必须成立的测试（实现时先写，红后变绿）：

1. `policies()` 恰好返回这个 Brain 四个主文件里 `unit_basis = user` 的现行条目，每条整条，按文件和行序；依据为
   external / inferred / measured 的条目一条都不出现。
2. 一条政策被 CDF 覆盖或撤回后，下一次渲染里没有它；不重新起草。
3. 带 `user_quote`、引用了外部内容的项目单元：`user_check` 确认则依据为 user，否认则不是。
4. 没有任何代码路径写 `project-agent.yaml` 的知识字段；CDF 的写入路径不触碰该文件。
5. 启动迁移：带 `rules` 的定义被改写后，原话在归档文件里；归档写失败时文件保持原样。
6. 知识撤回和 Bot 目标的原话核对行为不变，旧核实记录仍可读。
7. revision 算法不变；pin 带政策文字；老 pin 的 `rules`、新 pin 的 `policies` 在新老 Hive 上都不报错。
8. `is_skeleton`：有身份和带 `when` 的 mode 即不是 skeleton；dispatch_problems、verify_ddd_complete 一致。
9. 所有 identity 读者（Hub、task_spec、Bots、General Brain）拿到同一个 `identity()`；General Brain 有身份。

审查：实现走 pipeline full，REVIEW 阶段 correctness、security、api-contract 三位专家。

## 8. 执行

| 部分 | 在哪跑 | 等什么 |
|---|---|---|
| 本设计的实现（§3–§5） | Hive，pipeline full | 本设计合入 main |
| 本机 7 条的去向检查（§5） | 本机 | 实现上线后 |
| SwarmAI PRODUCT.md § Non-Goals 里放错的缺陷条目（"Pipeline run result card omits the code-changes display card"） | 会话结束后的回顾，CDF 覆盖声明 | 不等 |
