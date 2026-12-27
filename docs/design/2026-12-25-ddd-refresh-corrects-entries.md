---
title: DDD 刷新用已合并的提交修正旧条目
created: 2026-12-25
updated: 2026-12-27
status: approved
---

# DDD 刷新用已合并的提交修正旧条目

日期 2026-12-25 · 状态：已批准（§7 选 A），实现中 · 代码引用为 717da3fd7，`backend/core/ingestion/` 下的路径省略前缀；此后的改动以当前代码为准

## 1. 问题

每周刷新（S4）只新增，从不修正旧条目：近 25 天写入 3,095 条，全部是“新增”。结果 DDD 里新旧规则并存，例如“列表最多显示 20 项”和“不设上限”。

| # | 原因（读代码确认） | 位置 |
|---|---|---|
| 1 | S4 提取时看不到已有条目，也没有声明关系的步骤 | `sources/s4_code.py:200-249` |
| 2 | 只有 S7（会话）和 S3（流水线）可以取代旧条目 | `contracts_v2.py:149` |
| 3 | 同事的提交记为“来源不明”，不能取代任何条目 | `commit_origin.py` `decide`，`overrides.py` `_origin_refusal` |
| 4 | 判断新旧用的是“读到的时间”，不是提交时间 | `sources/s4_code.py` 登记提交时没传时间 |
| 5 | 同一批里先读最新的提交，新旧顺序是反的 | `jobs/handlers/ddd_refresh.py:95` |

只把 S4 加进第 2 点的名单，会让旧规则取代新规则。

## 2. 试验（只读，同一组 24 批真实数据）

| 做法 | 结果 |
|---|---|
| A. 新条目整条取代旧条目 | 旧条目多半只有一句过时，整条删掉会丢内容 |
| B. 新条目合并重写旧条目 | 会丢内容：有一次把 6 条合成 1 条 |
| C. 逐句修正，Sonnet 4.6 | 独立审查读 42 处，约 14% 有错；提交依据只有约 2/3 能逐字找到 |
| **D. 逐句修正，规则收紧，依据必须逐字引用，Opus 5.6** | 175 条，依据全部能逐字找到；代码核对后接受 159 条（118 条改句子，41 条退场）。同样规则下 Sonnet 只有 83 条通过 |

**做法 D 的误判率：独立审查随机读 50 条，错 2 条（4%）。** 一条改后标题口径和“原因”对不上，一条退场时带走了仍有用的建议（另一条里还有同样的建议）。两者都不是代码能查出来的，所以在 §3.2 的提问里补上对应要求，清理前再抽查一次。

## 3. 设计

**一句话**：提取完新知识后，单独跑一遍“这些提交让哪些旧条目不再成立”；代码核对每处引文后，拼出改好的整条条目，作为一条新知识写入，旧条目同时退场。

### 3.1 修正是单独的一步

新增后台任务“DDD 修正”，和刷新分开：

- 每天看一次有没有“已提取、未修正”的提交，没有就立即结束，不花钱。
- 有自己的进度记录，每个仓库记到哪个提交。失败或中断后从原处继续，不影响新知识写入。
- 刷新的新知识还没写完时，这次跳过，下次再做。
- 按提交时间从旧到新，多个仓库合并排序。提交时间晚于读取时间的，按读取时间算。
- 整轮在内存里累积修改：前一批改过的条目，后一批看到的是改后的内容。结束时每条旧条目只产生一条修正，包含它的全部改动。
- 每批核对通过的修改立即存盘，中断后接着跑，不从头再花一遍钱；写入放在最后。

### 3.2 问模型什么

输入是一批提交，加上相关的旧条目。查找词用这批提交产生的新知识，再加每个提交的标题。模型只回答不再成立的条目：

- 哪一条；
- 依据：从提交说明或代码改动里逐字引用；
- 整条退场，或者逐句修改（错的那句逐字引用，加上改成什么；标题也算）。
- 改完后标题、正文和“原因”要一致；条目里只要还有一句建议成立，就逐句改，不整条退场。

### 3.3 代码核对（任何一项不过，这条就不改，并记下原因）

- 依据能在所引提交里逐字找到；
- 要改的句子在条目里恰好出现一次；
- 不是原样重复；全部修改都只是在原句上补充的，不算修正（有一句真改了，其余的补充一起保留）；
- 只改了文档的提交，单独不能改正来自代码或会话的条目（文档常落后于代码；首次全量清理抽查的 3 处错里有 2 处是这样来的），只能改正同样来自文档的条目；
- 提交在绑定仓库上游的主分支上；
- 条目属于本项目 DDD，由机器写入（带 `cand:` 或 `source:bootstrap`），写入后没被人改过；
- 条目不是依据用户原话；内容写明是某个人决定的，只有用户自己的提交能改（是不是，由模型随修正一起回答；写有用户名字、引用用户原话的一律算。实现时先用过一张“user、owner、用户……”的词表，约三成条目只是提到人就被锁住，所以改掉）；
- **所引的那个提交**晚于条目时间（不是同批里最晚的提交）。条目时间查不到就不改（先查 `evidence_roots`，再查保留 180 天的 `ingestion_eval_log`）；
- 新文字压成一行，不含标记，通过现有的密钥和注入检查。

### 3.4 写入：复用“新条目 + 旧条目退场”

不新增原地改文件的能力。代码把旧条目拆成字段，替换那几句，得到一条普通的知识单元：

- **证据** = 所引的提交 + 旧条目本身。新条目的来源标记按两者中较弱的算，外部内容不会借修正变成“自己的结论”。
- **能不能改，只看提交**：用提交的来源判断权限，不受旧条目来源影响。
- **取代** = 旧条目，走 S7 已用过 250 多次的 `overrides` 路径。只写一次、崩溃恢复、归档、日志都是现成的。
- **整条退场**没有新条目，由任务在同样的核对之后直接调用现有的 `withdraw(status="closed")`。

**对现有代码的改动**

| 改什么 | 为什么 |
|---|---|
| `overrides.check`：S4 的修正可以取代，条件是证据为主分支提交 | 现在只允许 S7、S3 |
| 取代没获准，这条修正整个作废 | 现在除“更旧”外，其他拒绝仍会写入，结果新旧各一条。线上已有 191 条是这样写进去的 |
| 退场前比对旧条目文字；被人改过就保留旧条目，撤掉新条目 | 现在只按编号找，人在中间改的内容会被删掉 |
| 修正的时间只看提交 | 现在取全部证据里最晚的，旧条目的登记时间会让旧提交显得很新 |
| 状态用 `closed`，并允许初始化条目 | `overridden` 会拒绝同样的内容以后再写入，也不能用于初始化条目 |
| 和自己要取代的条目比时，不判为“重复” | 只改了“原因”的修正会被当成重复而丢掉 |
| 修正允许没有“适用场景”字段；不编造 | 不少旧条目本来就没有，否则改不了 |
| 写入位置沿用旧条目所在的文件和章节 | 条目文字里没有主题字段，否则可能换地方 |
| 引用旧条目前先补登记（`register_file_roots`） | 约四分之一的条目没有登记，引用会失败 |

拆字段是可靠的：审查者逐条比对了仍有记录的 S4、S6、S7 条目，拆出来的字段与当初写入的一致（1,850 条 S4 里有 2 条未核实）。

### 3.5 看得见

每轮结果写明：改了几条、退场几条、被拒几条和原因，以及“代码与用户说过的话不一致”的条目位置。不进 Needs You。每处改动都能在 Brain 的变更记录里看到原文、依据和提交，可以恢复。

## 4. 清理现有矛盾

用同一个任务，把起点设到最早的 S4 提交，补跑一次。

- **范围**：有 S4 条目的每个项目（实测两个项目，1,850 条和 667 条）。S6、S7 写的条目也会被修正。
- **和“不做全量重审”不冲突**：那条决定反对的是没有原始依据的事后重判。这里拿着原始提交补上漏掉的一步，只做一次。
- **步骤**：试跑出清单 → 抽查 50 条，错 2 条以上先改规则 → 快照 → 执行 → 复查已知矛盾。
- **费用**：实测规模约 100 美元、约 3 小时，在后台跑。

## 5. 每周的额外代价

每批约 0.41 美元。平常一周 30–50 批，多 12–20 美元。

## 6. 不做

- 不定期重审整个 DDD，不要求人工逐条确认。
- 不改 S7。它也有“整条取代丢内容”的问题，但手里有整段会话，影响较小。S4 跑稳两周后再用数据决定。
- S6（Hive 带回的经验）几乎也只新增，来源可信度是另一个问题，单独处理。
- 不在这一步判断“重复”和“补充”，它们不解决矛盾。
- 不限制一个提交最多改几条。试验里有提交正当地改了 15 条；设上限会拦住这类改动，被拦下的又得有人处理。

## 7. 决定

**同事合入主分支的提交，能不能修正机器写的条目？** 用户决定：能（A），2026-12-25。

| 选项 | 效果 |
|---|---|
| **A. 能（已选）** | 覆盖全部修正。合入主分支的提交已通过仓库的权限和评审，代表代码现在的行为。用户说过的话、写明是用户决定的条目，同事的提交都改不了 |
| B. 只有用户自己的提交能 | 更保守，但试验中约四分之三的修正来自以同事提交为主的批次，大部分矛盾会留下 |

**接受的风险**：有人在合入的提交说明里写了假话，会改错机器写的条目。每处都有记录、可恢复，但系统不会自动发现。

## 8. 验证计划

每条一个测试，撤掉实现时测试要变红：

1. 旧提交后读到，改不了更新的条目；跨仓库也按时间处理。
2. §3.3 的每一项不满足时都不改，并记下原因。
3. 改后的条目除被替换的句子外逐字不变，位置不变；同一条目的多处修改一次写入；只改“原因”的修正也能写入。
4. 任一步被打断，重启后不丢、不重复，已付费的批次不重跑；旧条目被别人改过时保留别人的版本；取代被拒时不留下新条目。
5. 同事的提交修正后，条目带外部标记，也不能再去取代别的条目；用户自己的提交能修正 Hive 经验和初始化条目。
6. 退场的内容以后能重新写入。
7. 模型调用失败：新知识不受影响，进度不前移。

上线后看两个数：抽查 50 条的误判数；已知矛盾是否消失。

## 9. 执行顺序

| 部分 | 等什么 | 在哪做 |
|---|---|---|
| 1. 实现 §3 | §7 的决定 | Hive，并发 + 正确性 + 安全评审 |
| 2. 清理试跑和抽查 | 第 1 部分合入 | 本机（要用真实数据） |
| 3. 正式清理 | 第 2 部分通过；用户 build 并重启 | 本机 |

## 附录：试验 D 的提问原文（Opus，175 条里 159 条通过代码核对）

一批 10 条新知识一次调用；先给这批提交的说明和改动（`s4_code._bounded` 截过的，放在 `<source-data>` 里），再给相关旧条目（`relations_v2.candidates` 找出，写成 `- <id> | <首行>`、`(recorded from <日期>)`、其余正文），最后是下面的规则。`temperature` 不传（Opus 不接受），`max_tokens` 12000，读超时 300 秒（正式清理时有一批被截断，实现已放宽到 32000 和 600 秒）。最后两句“Why 要一致”和“还有一句成立就不整条退场”是独立审查之后补的，`decided_by_person` 是实现验收时补的，试验时都没有。

```text
You keep a knowledge base true. The commits above were merged; every entry below is older than them. Find the entries that these commits made false, and correct each so that, read whole, it is true now. Most entries need nothing: answer only those.

For each such entry, one item:
- entry: "<id> | <first line>" copied exactly as shown.
- because: one to three passages copied word for word from the commits' messages or diffs (each a contiguous run of at least six words, without the diff's leading + or -) that together show it is false now. If the commits do not say it in so many words, leave the entry out.
- gone: true when the thing the entry is about no longer exists or can no longer happen (a removed mechanism, a pitfall that a change made impossible), so that a reader would be misled by keeping it. Then give no edits.
- edits: otherwise, every statement of the entry that is false now, its title included. quote: the shortest whole clause or sentence, copied word for word from the entry. now: what is true instead, saying only what the passages in because show, no more; empty to drop it. After all edits the title, the text and the reason (Why) must agree with each other. As long as one piece of the entry's advice still holds, use edits, never gone.
- decided_by_person: true when the entry itself says that a person or group of people (the user, an owner, a customer, a manager, someone by name) decided, asked for, required, preferred or forbade what it says. False when it only mentions people, for example what a user sees or clicks.

Leave the entry out when it is merely less detailed or less complete than the commits, when it still holds beside a new case, when it speaks of another component, repository, page, version or older system than the one changed, when it tells the past or the reason a decision was taken then, or when the commit only plans or intends the change. When unsure, leave it out: a wrong correction costs more than a missed one.
```

返回结构：`corrections[]`，每项 `entry`（`<id> | <首行>`）、`because[]`、`gone`、`edits[]`（`quote`、`now`）、`decided_by_person`（没回答按“是”处理）。
代码核对时，引文比较先去掉空白和标点（`re.sub(r"[\W_]+", "", s.lower())`），diff 每行开头的 `+`、`-` 也先去掉；`because` 每段去掉后不足 20 个字符的不算依据。
