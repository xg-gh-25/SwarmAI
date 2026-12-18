---
title: "CDF 的来源只在一个函数里判：cited_external 由来源算出、每次读都重算，下游不再各自补判"
created: 2026-12-18
updated: 2026-12-18
project: SwarmAI
status: r1（按一次零上下文前提审查修订：r0 的「改登记时的 trust」前提只对了一半，见 §8）（XG 2026-12-18：「你给我系统化的解决 不要打补丁方式搞」）
related:
  - docs/design/2026-10-30-cdf-fixing-spec.md
  - docs/design/2026-12-02-person-words-provenance.md
  - docs/design/2026-10-30-cdf-agent-decides.md
---

# CDF 的来源只在一个函数里判

## 1. 问题

一条知识引用的证据是不是"外部内容"，决定了：能不能退掉旧条目、`unit_basis` 与
`taint:external`、recall 与提示里的 UNTRUSTED 围栏、能不能进 General Brain、TIMELINE 事件
是否进月度总结、人的原话是否要过 user check。这些判断读的是 `ResolvedEvidence.cited_external`，
它由证据根的 `trust` 算出（`provenance.resolve`：`"external" in all_trusts`）。

而自己的工作在多处被登记成 `external`：session 的工具结果与我自己的消息
（`session_inputs._record_one`）、pipeline run 的发现、提交与文档
（`run_protocol/provenance.py`）、绑定仓库的提交（`s4_code`）、引用的 Brain 条目
（`corpus_unit`，按条目的依据登记）。本机：`tool_text` 根 210,720 条全部 `external`；
`unit_basis` 88% `external`。后果：声明的覆盖几乎全被拒、我的 Brain 被当成不可信数据交给我、
通用经验进不了 General Brain。

今天已在三个下游各补了一次"按来源"（覆盖 `_cited_third_party`、依据 `Facts.third_party` /
`basis_rederive`、TIMELINE `lineage_third_party`），第四处（`_home`）派出又撤回；
`basis_rejudge` 也各自调用。每个读者各写一遍来源判断，同一个缺陷四个症状。

## 2. 决定

**"引用了外部内容"只有一个定义，在一个函数里：**

```
cited_external := provenance.lineage_third_party(lineage) is not False
```

即引用链里有明确的第三方内容，或有来源判断不了的根，才算 external。
`lineage_third_party` 已经知道每种根的来源：会话账本的工具结果与消息种类
（`session_inputs.input_origins`）、run 自己的发现/提交/文档、CDF 写的条目（递归看它自己的证据）、
未记为本人或 Swarm 所作的绑定仓库提交（unknown，见下）、网页 / MCP / 同伴消息 / Hive lesson（第三方）。

- `provenance.resolve` 用它算 `cited_external`，不再用 `"external" in all_trusts`。
- `pipeline_v2._resolved` **每次都从 lineage 重算**，不读 envelope 里入队时存的旧值
  （否则已入队与延后的 unit 永远是旧判断）。
- 绑定仓库的提交（S4 登记的 `repo:` 根）：作者邮箱等于该仓库登记时的 `git config user.email`，
  或作者 / `Co-Authored-By` 是产品的署名身份（`SWARM_ATTRIBUTION`），算自己的工作；在登记时判定，
  记在按根 id 的旁表 `commit_origin` 里（不改 `evidence_roots`），读时只查这张表、不跑 git；
  其他人的提交与读不到的仓库仍为来源不明。已有的根由存量回填一次，早先规则判为来源不明而定稿的，
  在新规则下再判一次（规则名 `provenance.ORIGIN_RULE`）。
- 根的 `trust` 不动：它继续只决定**强度**（`measured` 要求引用链只有 user/measured），
  不改不可变的 `evidence_roots`，不迁移根，不碰重新登记的冲突。

所有读者只读 `cited_external`，下面这些按来源的特判全部删除：
`pipeline_v2._cited_third_party` 与 `Facts.third_party`、`overrides.check` /
`check_session_own` 的 `third_party` 参数（拒绝理由保留 `third_party` / `origin_unknown`
两个，不复用旧的 `cited_external`，以免被 `override_replay` 当作待重放的旧拒绝）、
TIMELINE 放置里单独调用的 `lineage_third_party`、`basis_rejudge` 里的调用、`basis_rederive`
里自带的来源判断（改为调用同一个 resolve）。`_home` 不加任何判断，读 `cited_external` 即对。
`read_external` 没有任何决策读它，删除字段与计算（并改 `api_v2` 里说它守护用户文件的错误文档）。

## 3. 收紧随之暴露的口子（审查 M2、M4）

`cited_external` 对自己的工作变为假之后，有两处原来靠它"顺便"挡住的，需要显式规则：

1. **人的原话当依据，必须过 user check**：今天 `words_hold = user_words and (confirmed or
   not cited_external)`。改后只要引用链里有人的原话以外的任何根（工具输出、我的消息），
   `user` 依据就要求 user check 确认；只引用人的消息时不需要。否则 COMMON_DDD / TIMELINE /
   KNOWLEDGE 这些不问 user check 的地方，会因为"一句真实但无关的原话 + 自己的输出"变成
   `user` 依据（`pipeline_v2.py` ~617 处已警告过这种配对）。
2. **我的消息何时算自己的工作**：`agent_message` 只在同一回合里此前没有第三方或来源不明的
   工具结果时算自己的工作；否则按来源不明。只用账本已有的顺序与种类，不解析命令、不新增规则源。
   这收紧的是"我转述刚读到的网页"这一种情况。

## 4. 存量（一次，可预演，先备份）

1. **备份**：先用 SQLite backup API 备份 `ingestion.db`，校验能打开、行数一致；工作区文件由
   每小时的 store snapshot 覆盖，迁移前再显式做一次 snapshot。任一失败则不跑。
2. **依据**：`unit_basis` 中 `external` 的行用 §2 的 resolve 重算；只降为 `inferred`，
   `user` / `measured` 不动，什么都不升。文件里的 `taint:external` 由 writer 按 `unit_basis`
   重渲（沿用"只改标记"校验）。这就是现有 `basis_rederive`，改为调用同一个 resolve。
3. **覆盖**：历史拒绝（旧 `cited_external`、`third_party`、`origin_unknown`）交给现有
   `override_replay` 重判一次，它同样调用同一个 resolve。
4. **改道的通用经验**：被改道进项目 DDD、按新判断应进 General Brain 的 agent/world 经验
   （约 236 条）由一个一次性的"重新安家"过程处理：writer 把条目写到新位置（同一 cand 标识），
   旧位置用 `governed_edit.withdraw` 以状态 `moved` 撤下，记一条事件；先预演。原来设想的
   `scripts/memory_relocate.py` 已删除，不依赖它。

三项都由每日维护在首启时各跑一次（一次性标记），都带 `--dry-run`。

## 5. 不变的（用测试钉住）

- 每回合文件门槛：`_admitted` 不动；`measured` 仍要求引用链只有 user/measured。
- General Brain 全局 floor（`_global_refusal`）、`weaker_than_target`、覆盖的其余规则。
- 只退本 session 自己的事件（`check_session_own`）。
- `system_prompt` / `quote` / `fenced_content` / `message` 的来源归类保持今天的
  `_OWN_KINDS`，不变严也不变松。

## 6. 接受的残余（与今天相同，现在只在一处定义）

来源只看工具名、读取路径和账本种类，不解析 shell 命令：Bash 里的 `curl`、`gh issue view`、
读克隆的外部仓库算自己的工作。改后它决定的范围包括 General Brain 路由（会被所有项目召回、
不包围栏），这一点比今天多，列明在此；要收紧只改 `third_party_tool` 一处。

## 7. 覆盖声明在部分出口被丢：出口统一收口

`run_unit_v2` 有十几个 return。在出口加一个包装：unit 声明了覆盖、决策是终态
（写入、加强、拒绝），且决策里既无 `overrides` 也无 `override_refused` 时，把每条声明记为拒绝，
理由 `unit_<决策理由>`。例外：defer（`missing_section`、`brain_setting_up` 等，会重判）与
merge 不记；`older_than_existing` 出口改为带上已有的 `checked` 逐条理由；写入出口上
`_check_overrides` 已运行过的不重复记。C11 的 `unchecked` 因此对终态恒为 0。

## 8. r0 → r1 改了什么（前提审查的发现）

r0 打算在登记时改 `trust`。审查指出：自己的工作被登记成 external 的地方有六处以上（会话、
run 发现/提交/文档、S4 提交、条目根）；envelope 存着入队时的旧值，重算读不到新 trust；
`evidence_roots.trust` 不可变，改它会让 run 在重新登记时抛 `IntegrityError`；文件与 manifest
也要备份；`memory_relocate.py` 已不存在；把 `agent_message` 一律当自己的工作，会让人的原话
无需 user check 就成为 `user` 依据。r1 改为在 resolve 处用已有的来源函数统一计算，根不动，
并补上 §3 的两条显式规则。

## 9. 考虑过的其他做法

- **继续在每个下游补判**（今天的做法）：每加一个读者再写一遍，已漏过两次。否决。
- **在登记时改 trust**（r0）：见 §8。否决。
- **把所有 Bash 输出当来源未知**：git/gh/测试都走 Bash，等于不修。否决。

## 10. 验证计划

- 单测先红后绿、变异检查：resolve 的 `cited_external` 只在第三方/未知时为真（每种根种类各一例）；
  `_resolved` 不读 envelope 旧值；每个读者（覆盖、依据/标记/围栏、TIMELINE、General Brain 路由、
  basis_rejudge）在只读 `cited_external` 时行为正确；§3 两条规则；§5 不变量；出口收口
  （每种终态出口都记录覆盖去向，defer/merge 不记）；三项存量的预演不写、一次性、只降不升、
  备份失败不跑。
- 本机数据预演：依据降级数、重放与重新安家的计划，抽样核对。
- 上线后：C11 转绿；`unit_basis` 中 external 占比降到第三方+未知的实际份额；C5 没有由
  inferred 证据进来的每回合写入。
