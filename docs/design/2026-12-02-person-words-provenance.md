---
title: "人的话在 CDF 里有一个一致的依据：旧条目按现行规则重判、重述抬高原条目、DDD 条目被覆盖时守住人的话"
created: 2026-12-02
updated: 2026-12-02
project: SwarmAI
status: r2（XG 2026-12-02：「你得系统化的修复 从根上解决 不然你的认知系统会被污染」；r2 按一次零上下文前提审查修订）
related:
  - docs/design/2026-12-01-project-agent-from-ddd.md
---

# 人的话在 CDF 里有一个一致的依据

> **r1 → r2**：前提审查对照代码和 `ingestion.db` 推翻了 r1 的三处前提。(1) R1 的根因不是 fence 的补记：61 条带原话、
> 依据不是 user 的条目，判定时记下的依据（`ingestion_units.decision` 的 `version_vector.basis`）就等于今天的依据。真正的
> 原因是 DDD 单元在 967b4395f 之前从不跑 `user_check`，引用过外部内容的单元因此到不了 user；反过来，25 条依据为 user 的
> 条目也从没过检查。所以修法是"按现行规则双向重判"，不是"只升不降"。(2) r1 的 F2（按覆盖替换）对观察到的情形不起作用：
> 覆盖在单元引用外部内容时一律拒绝（`overrides.check`），而且比目标早说的单元整个被拒（`older_than_existing`）。改为在
> `same` 分支里对**目标的文字**问一次检查，过了就抬高目标的依据，不替换。(3) 审查发现一个已有的洞：DDD 条目作为覆盖目标时，
> 不检查目标的依据，也不问人的话（`overrides.py` 的 local 分支），一个推断就能撤掉一条依据为 user 的政策。另外 r1 的 F4
> 前提错了（那条缺陷是经 product × pitfall 进 Non-Goals 的，那一格是对的），F3（回收旧规则）没有单条消息的抽取入口，
> 且只服务这一台机器，按 P7 不做成产品机制。

## 0. 一页结论

政策 = DDD 里依据为 user 的现行条目（设计 2026-12-01）。这要求 "user" 在 DDD 里只有一个意思：原话在人的消息里原文找到，
且 `user_check.grounds` 确认条目的内容出自人的话。今天这个意思只对 967b4395f 之后写入的单元成立。本设计做三件事：

| 原因 | 修法 |
|---|---|
| C1 "user" 在 967b4395f 前后意思不同：之前 DDD 单元不跑 `user_check` | G1 旧条目按现行规则重判一次，双向：过了记 user，不过或无从核对记它的其他依据 |
| C2 人的话重述一条已有条目时只加固它，原条目的依据不变 | G2 `same` 分支：单元依据为 user、目标更弱时，对**目标的当前文字**问 `grounds`，过了把目标的依据抬为 user |
| C3 DDD 条目作为覆盖目标时，不守人的话 | G3 DDD 目标与每轮注入文件的目标用同一套检查：`weaker_than_target` 与 `ask_user` |

另有一处抽取说明修正（G4），以及两件这台机器的一次性数据事（§4），不做成产品机制。

## 1. 证据（2026-12-02，本机 `ingestion.db` 只读查询，前提审查复核）

- 四个主文件带 `cand` 标记的现行条目：SwarmAI 依据 user 26 条，其中 13 条是 11-01 至 11-09 的 S7 条目、未引用外部内容、
  从没过 `user_check`，12 条已没有候选记录；带原话而依据不是 user 的 61 条（SwarmAI 54、其余 7），判定时记下的依据与今天
  相同。
- 61 条里：5 条已有一次否定的检查结论，1 条原话核对没过，5 条是 S6 条目（原话是主机文字、只引用 `doc:` 证据、不引用人的
  消息）。
- 观察到的 8 次"带原话的单元加固一条更弱的 DDD 条目"，全部引用了外部内容；约 175 个带原话的 S7 DDD 单元里约 150 个
  引用外部内容。覆盖路径对它们一律拒绝（`overrides.py` 的 `cited_external`）。
- `overrides.check` 的 local（DDD）分支不做 `weaker_than_target`、不加 `ask_user`（每轮注入文件与 General Brain 分支做）。

## 2. 修法

### G1 旧条目按现行规则重判（修 C1）

- 对象：四个主文件里 967b4395f 之前写入的现行 CDF 条目，满足其一：依据为 user；或候选 payload 带 `user_quote`。
- 规则：与实时路径相同（`pipeline_v2._facts` 与 `run_unit_v2` 的 POLICY_STORES 分支）。原话在它引用的**人的消息**里原文
  找到（只认 `event:` 证据里 trust 为 user 的消息；只引用 `doc:` 的不算），并且 `user_check.grounds` 对条目的当前文字成立
  → user；引用外部内容与否不影响这一判。否则记为它的其他事实给出的依据（引用外部内容 external，否则 measured / inferred）。
- 无从核对（没有候选记录、消息已过保留期、没有人的消息证据）→ 不是 user：不能证明出自人的话，就不作为人的要求送进每个
  会话。条目本身留在 DDD，照常被召回。
- 已有检查结论的单元不再问（不重问到"是"为止）；每个单元最多问一次，结论记在 CDF 库的一张重判表里（单元、结论、原因、
  `user_check.CHECK_VERSION`、时间）。
- 不写任何 DDD 文件，只改 `unit_basis` 并在重判表留痕；不是审查层，是把现行规则对旧数据执行一次（K007：质量来自抽取时的
  标准，这里补的是当时没执行的那条标准）。
- 在哪跑：CDF worker 就绪之后（`worker.on_ready` 之后的一次性任务），不在 `_maintain` 里，不挡 run 车道；单次模型调用的超时
  沿用 `user_check` 自己的。本机约 75 次调用，一次性。

### G2 重述抬高原条目（修 C2）

- 位置：`run_unit_v2` 的 `same` 分支（声明的 `same`，或 `relations_v2.restated` 找到的相同文字）。
- 单元依据为 user、目标依据更弱时：用单元自己引用的人的消息，对**目标条目的当前文字**问 `user_check.grounds`
  （`_ask_user_about_targets` 的做法）。成立 → 目标的 `unit_basis` 记为 user（重判表留痕）；不成立 → 照旧加固，依据不变。
- 不替换、不撤掉任何条目，所以不碰覆盖路径的 `cited_external` 和 `older_than_existing`。
- 安全：检查的是目标自己的文字，所以拿一句真实但无关的原话配一条恶意条目声明 `same`，`grounds` 不成立，恶意条目的依据
  不变、不成为政策。

### G3 DDD 目标守住人的话（修 C3）

- `overrides.check` 的 local 分支对 DDD 目标做与每轮注入文件相同的两步：目标依据为 user 而单元不是 → 拒绝
  （`weaker_than_target`）；目标依据为 user 或单元依据为 user → 加入 `ask_user`，由 `_ask_user_about_targets` 问人的话是否
  替换了它。
- 这是已有的洞：今天一个只靠推断、不引用外部内容的 S3 / S7 单元就能撤掉一条依据为 user 的 DDD 条目。

### G4 抽取说明

- `contracts_v2.TOPIC_RULE` 的 product 一句补上："a defect, a bug or something that went wrong while building it is a lesson,
  never product"。`DDD_MATRIX` 不改（product × pitfall → Non-Goals 是对的：Non-Goals 按惯例写成 pitfall）。

## 3. 不做的

- **不按粒度筛政策**。依据为 user 的条目有原则级的，也有"新会话按钮放在输入框右上角"这样的具体决定；后者在别的 agent 改
  那个界面时同样必须遵守。按粒度筛要么加一个声明字段、让模型回头逐条判断（K007 说的靠审查补抽取），要么由代码判断条目
  说的是什么（CDF 的原则：代码只核对事实，不判断内容）。所以不筛；政策总字数在 Hub 的 Project Agent 页显示，变大时由 CDF
  的覆盖声明合并。R23 允许预算决定送哪些整条单元，将来如果测到政策的大小确实伤到首 token 时间或判断，再按这条设计。
- **不给政策加文字指纹**：见 2026-12-01 设计 §9 的决定（与 STEERING、MEMORY、EVOLUTION 一致）。
- **不做"回收旧 Brain 规则"的产品机制**：只有这台机器有旧规则，S7 也没有单条消息的抽取入口；按 P7 的剥离测试，它不是
  产品能力。这台机器的处理见 §4。

## 4. 这台机器的一次性数据事（不进代码）

- **7 条旧规则**：本会话第一条人的消息里有全部 7 条原话；本会话结束后的回顾按当时部署的代码抽取。上线后核对政策里有没有
  它们；缺的列给人，请人在聊天里说一句（S1 只认这一轮的话）。审计记录里还有第 8 条（11-30「还有派Hive 不需要我点头
  你自主决定」），不在 yaml 里，一并列出。
- **Non-Goals 里那条缺陷**（SwarmAI PRODUCT.md "Pipeline run result card omits the code-changes display card"，候选记录与
  依据都已不在）：用已有的撤回命令撤掉，按 R24 需要人这一轮的话。

## 5. 验证

最后必须成立的测试（先写，红后变绿）：

1. G1：967b4395f 之前写入、依据 user、无检查记录、`grounds` 否认 → 依据不再是 user；带原话、依据 external、原话在人的
   消息里、`grounds` 确认 → user；只引用 `doc:` → 不是 user；没有候选记录 → 不是 user；已有否定结论 → 不再调用模型；
   第二次运行不调用模型；没有 DDD 文件被写；`policies()` 随之变化。
2. G2：依据 user 的单元与一条 external 条目相同，`grounds` 对目标文字成立 → 目标依据为 user、仍是原条目、没有新条目；
   不成立 → 依据不变；无关原话配恶意条目 → 恶意条目依据不变。
3. G3：一个依据 inferred、不引用外部内容的单元声明覆盖一条依据 user 的 DDD 条目 → 拒绝（`weaker_than_target`）；依据 user
   的单元覆盖 DDD 条目 → 走 `ask_user`。
4. G4：`TOPIC_RULE` 含新句。
5. 回归：CDF 各来源（S1、S3、S4、S6、S7）对每轮注入文件的路由与依据不变；G1 只在 worker 就绪后运行，不挡 run 车道。

本机上线后核对：G1 的重判表与 `policies()` 的变化（数量和被降的条目）；7 + 1 条旧规则的去向。

审查：实现走 pipeline full；REVIEW 阶段 correctness、security（G1–G3 都改"谁的话算人的话"，是注入面）、state-machine
（重判表与 `same` 分支）。

## 6. 执行

| 部分 | 在哪跑 | 等什么 |
|---|---|---|
| G1–G4 的实现 | Hive，pipeline full | 本设计合入 main |
| §4 的核对与列给人 | 本机 | 实现合入、build 重启 |
