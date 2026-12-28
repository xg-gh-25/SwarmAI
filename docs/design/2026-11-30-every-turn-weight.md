---
title: 每轮必带的分量：EVOLUTION 按类沉淀、技能宁缺毋滥、pre_send 变慢的根因
created: 2026-11-30
updated: 2026-12-24
status: draft r2 (premise review applied); §1.3 ② rule for standalone corrections superseded 2026-12-24; what the prompt carries of EVOLUTION superseded by 2026-12-28-evolution-prompt-form.md
---

# 每轮必带的分量

XG 2026-11-30：「系统化的修 EVOLUTION 膨胀问题 不要一次次打补丁， 很多skills 对我们没用 该清理 删除的就删除 （宁缺毋滥）， 找到pre_send 变慢的原因, 你dive deep 清楚 出系统化解决方案」

三件事同一个病：**每轮都要背、却不在每轮产生价值的东西，在没人管的情况下单调增长。** 首字时间目前没有回归（11-30 中位数 5.5s，11 月初 7–15s），但体量在涨，靠人隔几周手工整理一次，这正是要去掉的补丁循环。

## 1. EVOLUTION：为什么整理两次还在涨

### 1.1 现象（11-30 实测）

- 每轮注入：7.7K token（11-23）→ 16.8K（11-30），一周翻倍多（`prompt_metrics`）。
- 11-24 第二次手工整理后，新增 25 个独立块 C212–C236，**没有一个进了已有的类**。其中至少两条（C224、C225，回复语言）明摆着属于 C081。
- 11-03 以来 CDF 写入 EVOLUTION 130 条：new 115、adds 15、**有效 overrides 0**（6 次尝试都因引用了外部内容被信任规则拒收）。

### 1.2 根因

**根因一：声明被一个解析 bug 静默吞掉（所有 store 都受影响）。**

- S7 第二轮给提取方看的候选，每行是 `- {id} | {首行}  ({路径})`，有时还带 ` (this session)` / ` (open gap)`（`core/ingestion/sources/s7_review.py` 拼 `entry_lines` 处）。
- 提取方照抄整行作为声明。`relations_v2.resolve`（`core/ingestion/relations_v2.py:263-277`）要求声明首行是条目首行的**前缀**，多出的后缀使它返回 `not_found`。
- 实测：`"b7804f18 | ### C081 | … language  (.context/EVOLUTION.md)"` → not_found；去掉后缀 → 解析成功。
- 规模：11 月共 54 次声明被拒，**48 次是这个后缀**（31 次路径、17 次标记），6 次是整理时已删掉的旧条目（拒得对）。被拒的有 22 个 same（本该加强，结果写成重复条目）、24 个 adds、8 个 repeats。
- 连带：北极星的"重犯率"只数解析成功的 `repeats`（11 月 81 次），这 8 次没算进去，**重犯率被低估**。
- 被拒的声明记在 `version_vector.relation_refused`，没有任何读者，所以一直没人发现。

**根因二：按类成形只是手工格式，写入器不认识它。**

- 11-02 的设计规定"一类判断一条"，维持手段是：提取方写出这一类的**整条当前教训**，并声明 overrides 旧条目（`2026-11-02-knowledge-reaches-judgment.md` ③）。
- 现实：0/130 次生效。让提取方每次重写一个 3K 字符的类条目，成本高、风险大，它就写 new。外部来源的单元按信任规则也不能覆盖条目，这条规则是对的。
- adds 的写法是在文件末尾**另起一个新的 `### C2xx` 块**，只在数据库记一条 `derived_from`（`writer.py:591-608` 和 `_render_block` 的 EVOLUTION 分支）。文件里看不出它属于哪一类。
- 结果：类条目只能靠人定期整理来维持（11-02 一次、11-24 一次）。两次整理都只清了存量，产生的地方没改，**这就是补丁循环**。

### 1.3 设计

**① 修 resolve，并把装饰挪出可抄的那一行。**

- 候选列表把 `({路径})` 和标记写到条目下一行，不再跟在 `id | 首行` 后面（`s7_review.py:526`）：从源头去掉被抄进声明的尾巴。
- `resolve` 同时放宽：id 相同、且声明首行与条目首行**互为前缀**即算对上（已存在的提示词、已排队的单元仍可能带尾巴）。反向这一支要求条目首行规范化后不短于 `MIN_HEAD`：撤回记录的首行可能是空串，空串是任何字符串的前缀。
- 类条目的 id 会因为 ② 的并入而变化（id 是内容哈希）。同一次复盘里第二个单元带着旧 id 声明同一类，会再次 not_found。所以对**带 `**Holds:**` 行的条目**，再认一种写法：声明首行与条目首行规范化后完全相等（类标题以 `### C<编号>` 开头，在文件里唯一），不看 id。
- 测试：三种尾巴都能解析；id 对、首行不对仍判 not_found；空首行的撤回记录不会被任意声明匹配；类条目并入一条之后，用旧 id 加完整首行仍能解析。不改实现时这些测试必须是红的。

**② 写入器把 adds 并进类条目：类条目就是带 `**Holds:**` 行的条目。**

只处理 **adds**（这一类多了新的一面）。same 和 repeats 不变：它们本来就不进写入器，走加强或拒收，重犯率已经按现有逻辑计数（`pipeline_v2.py:909-918`、`queries.py:409-412`）。

- **一个单元一个 op，不拆成两个。** op id 按单元唯一（`writer.py:612`，`INSERT OR IGNORE`）：第二个 op 会被静默忽略；而且恢复时只要有一个 plan 完成，单元就被记为已写（`writer.py:1012-1019`），两步之间崩溃会永久丢掉并入。所以分片追加做这个 op 的 archive 步骤（`planned → archive_applied`，`writer.py:854-872`），后置条件改为"分片里有这个单元的 `cand:` 标记"；类条目的改写是 target 步骤。
- **主文件写什么：** 在类条目里加一行 `- C<编号> (<日期>): <单元标题> <!-- cand:<id> -->`。标记在这一行上，所以 target 的后置条件 `anchors_present`（`writer.py:616`、`:747`）不用改。`Holds` 行追加编号。
- **分片写什么：** 这个单元按现在的 `### C<编号> | 日期` 格式、逐字写进当月 `.context/EVOLUTION-archive-YYYY-MM.md`。`cognition find --in evolution` 已经读所有分片（`cognition.py:114`）。不截断任何单元（AGENT R23）。
- **编号不能复用：** `_next_evolution_id`（`writer.py:521-533`）现在只数主文件里的标题和撤回文本。改为同时数分片里的标题和各类条目 `Holds` 行里的编号。
- **撤回一条并入的单元：** `withdraw` 现在只删一整个单元（`governed_edit.py:658-660`）。扩展为：目标标记在类条目内的一行上时，只删那一行和 `Holds` 里的编号，并在分片里给它的条目标上已撤回。
- **信任：** 单元的依据弱于类条目的依据时（例如类条目依据用户原话，单元只依据推断），不并入，照旧另起一块。覆盖规则对每轮注入的条目已经是这个要求（`overrides.py:261-262`）。
- 目标不是类条目（普通的 `### C<n>` 或 MEMORY 的一行条目）：行为逐字节不变。
  > **2026-12-24 取代（人已批准）：** 目标是独立的纠正块（EVOLUTION 纠正小节里的 `### C<n> |` 块，最后一行是它自己的标记）时也并入：第一次并入时它得到 `**Holds:** C<自己的编号>, C<新编号>`，成为类条目，其余走同一条路径（分片原文、编号、撤回、恢复、信任检查）。**原因：** 新一类的第一条纠正从来没有 `Holds` 行，所以按旧规则新的类永远形不成；并入上线后有 61 条正确声明 `adds` 到独立纠正的单元仍各写了一整块，EVOLUTION 一周从 34K 涨到 60K token。标记不在最后一行的块、K 条目、MEMORY 的一行条目仍按旧规则。成为类条目之后它就是一个条目：撤回或覆盖它本身，会连同并入的各行一起离开主文件（原文仍在分片里，编号不复用），与原有类条目相同；而按并入之前的列表声明的 overrides 会因 id 已变被拒收并记录，因为覆盖会移走整个条目，只对声明者看过的文本有效。同时，纠正的复盘会看到 EVOLUTION 的全部纠正条目（不再按相似度截取），`adds` 只用于带来新征兆的单元。

**③ S7 提示词：对纠正，不再要求"整条重写再覆盖"。**

- 现在的说法是：类已存在、说得更多，就写这一类的整条当前教训并声明 overrides（`s7_review.py:549-552`）。
- 改为：类已存在时，说得更多就声明 **adds**（写入器会并进去），什么都没多就声明 **same**，又犯了再加 **repeats**。只有当这一类的规则本身错了，才写整条并 overrides。
- 和 ② 一起，提取方的负担从"重写 3K 字符"降到"选一类、写一句"。

**④ 存量：25 个独立块用 ② 的路径并进去，不手工改文件。**

- 由我按类逐条声明（类是含义判断，由带上下文的 agent 做），再走写入器的 fold。属于新类的（例如 C215"限时任务不凭猜测停手"、C229"新实体默认一对一"）保留为独立块，它们本来就是新的一类。
- 先备份 `.context/` 和 `ingestion.db` 并确认备份能打开；核对每个编号整理后都能找到，原文和分片逐字一致。

**⑤ 删除两段死代码（P9）。**

- `hooks/data_point_folding.py` 和它的两个测试：没有任何调用者，它处理的 `DATA-POINT` 标记在文件里一个也没有了。
- `hooks/evolution_maintenance_hook.py`：只读，会话结束时数"闲置超过 30 天的条目"并写一行 info 日志，没有读者。它的前提（条目按闲置衰减）和"条目不因时间离开"相反；docstring 里的"§12 injection selector"也已不存在。一起改的：`session_hooks.py:623` 的注册、`scripts/verify_build.py:101` 的检查、`tests/test_evolution_maintenance_hook.py`、`tests/test_evolution_quality_gate.py:13` 的 import，以及提到它的注释 `main.py:1336`、`core/skill_health.py:40`、`core/context_directory_loader.py:1198, 1263`。

### 1.4 预期与验证

- 25 个独立块约占 9K token。并类后，每条纠正给主文件的增量从约 150–250 token（一个块）降到约 20 token（一个编号加一句）。新类照常增长，这是正当的增长。
- **度量不新增**：北极星已经每轮显示 EVOLUTION 的 token 数和 7 天前的值。验收看它：两周内的增长只来自新类。
- 不变式测试（实现前写好）：
  - I1 带尾巴的声明能解析；空首行的条目不被任意匹配；并入后用旧 id 加完整首行能解析（①）。
  - I2 adds 到类条目：主文件只多一行（带标记）和一个编号，分片里有逐字原文，`cognition find --in evolution` 能用原文里的词找到它（②）。
  - I3 写入在 archive 步骤之后、target 步骤之前崩溃，恢复后两边都在，且不重复（②，R28：强制走一遍恢复路径）。
  - I4 下一条纠正的编号大于分片和 `Holds` 里出现过的所有编号（②）。
  - I5 撤回一条并入的单元，只去掉它那一行和编号，类条目其余部分逐字不变（②）。
  - I6 依据弱于类条目的单元不并入，另起一块（②）。
  - I7 目标不是类条目：输出与现在逐字节相同（②）。（2026-12-24 起独立的纠正块除外，见 ② 的取代说明。）

## 2. pre_send：发送前那 1–2 秒花在哪

### 2.1 区间和现象

- 区间：从 `session_router.py:5018` 的 `_ttft_t0` 到 `:5748` 的 `_ttft_presend_ms`（`unit.send()` 之前）。冷启动的 CLI 拉起与它并行，不算在内；UserPromptSubmit hook 在 CLI 内、发送之后，也不算在内。
- 11 月上中旬 p90 约 1.0–1.3s，11-23 起约 1.6–1.85s。今天抽到的一个热轮次（pre_send 1252ms）：入口和写行 23ms，build_options 8ms，**DDD 一步 552ms**，契约约 38ms，**后续 recall 628ms**，发送 3ms。

### 2.2 根因（实测）

**根因一：DDD 那一步每次都把整个 DDD 重新读、切、算一遍，成本随文档大小线性增长。**

- SwarmAI DDD 三份主文档：1.49MB（11-01）→ 2.20（11-16）→ 3.16（11-23）→ 3.93MB（11-30）。11-23 是增长最猛的一天，和 pre_send 变慢的时间对得上。
- 单独计时，解析加 BM25 的核心部分：11-16 大小时 69ms，现在 125ms，随大小线性增长。整步 cProfile 约 277ms：`_recall_ddd` 151ms（读四份文档、切 section、对 section 和约 7.2K 条目跑 BM25），`_best_entry_of_section` 72ms（`addressing._file_units` 每次重算所有条目的 id），然后同一批文档在 `session_router.py:2117-2118` 又读又切一遍（约 33ms），项目 `Knowledge/` 下最多 60 个文件也每次重读。
- 线上 `session_ddd` 耗时 p50：219 → 352 → 504 → 544ms；p90：419 → 1205ms。
- DDD 文档本身没有按文件缓存：文本、section 切分、条目单元每轮重算。已有的缓存不覆盖它：`relations_v2._GENERAL_CACHE`（`relations_v2.py:84-118`，按 `st_mtime_ns` 和大小）只管 General Brain；`memory_index._DOC_TOKEN_CACHE`（`memory_index.py:376-451`，按内容哈希、带锁）已经缓存了 BM25 分词，日志里没有它打满的警告，所以分词不是瓶颈。剩下的是每次查询的打分本身：对每个文档算 blake2b、复制词表、建 `set`、逐词统计词频（`memory_index.py:430-433`、`:499-525`），随语料线性增长。
- `recall_multi.py:443-464` 的 PERF 注释已经测过：这些步骤是 CPU 密集，开线程只有 1.14 倍，**该做的是少算，不是多开线程**，并点名了"按 mtime 缓存解析结果"。这件事一直没做。

**根因二：读坏了的 run 日志不进缓存，于是每轮都重读（11-20 到 11-26 每轮多 100–250ms）。**

- `swarm_run.lead`（`swarm_run.py:103-128`）只缓存读成功的结果。读失败就返回 None，下次再读。两份坏日志每轮被重读 6 次，日志里每天留下 5–11K 条警告。
- 11-26 晚这两份日志不再被扫到之后，这部分降到约 1ms，但代码没改：再出一份坏日志，问题就回来，后台轮询也一样。

**其余（不是主因）：** 后续 recall 单独跑 150–200ms，线上 p50 却是 563–682ms，多出的时间主要花在等同进程里的其他工作（线程池和 GIL）。11-23 到 11-26 的后台重建索引高峰可以解释那几天的抬高（推测，没有 11-23 之前的数据库快照可对比），11-27 之后已回落。另外 11 月初几天 p50 只有 50ms，是因为那几天只有 11–44% 的轮次触发 recall，现在是 64–82%：一部分"变慢"是轮次构成变了，不是代码变慢。

### 2.3 设计

**① 每个 DDD 文件一份"已备好的检索语料"，所有读者共用。**

- 内容：文本、section 切分、条目单元（含 id）、每个单元的词频和一个倒排索引（词 → 出现的单元）。打分从"遍历全部 7.2K 个单元"变成"只看查询词出现的单元"，这才是随语料增长的那一块。`_recall_ddd`、`session_router.py:2117` 的第二次读取、`_best_entry_of_section` / `addressing._file_units`、项目 `Knowledge/` 的读取都从这里取。
- 键：`(路径, st_mtime_ns, 大小)` 先比；不一致再读文件，按内容哈希确认（读 4MB 加哈希只要几毫秒），防住 mtime 和大小都不变的替换（`cp -p`、`rsync -t`、Hive 装版本）。沿用 `_GENERAL_CACHE` 的做法，不另起一套。
- 范围：Hive 上按 `brain_versions.view` 选出的版本路径作键（`recall_multi.py:936`）。文件消失就删掉对应条目；项目和版本按最近使用保留少量，不无限增长。
- 并发：放在一把锁后面，值是只读结构（tuple 或冻结数据类），与 `_DOC_TOKEN_CACHE` 同样的理由：读者在 io 线程池和 `to_thread` 里并发。
- 预期：去掉 `_best_entry_of_section` 的 72ms 和第二次读取的 33ms，`_recall_ddd` 的 151ms 降到倒排查询的量级。实现后用同一个 cProfile 复测，数字以复测为准。

**② `swarm_run.lead` 把读失败也缓存起来，键沿用现有的 stamp。**

- 两条失败路径都缓存：抛异常的，以及 `load_engine` 返回 None 的（`swarm_run.py:117`）。坏日志只在文件本身变化时才重读，警告每份文件每个 stamp 只打一次。

**③ recall 的用量记录移到发送之后。**

- `record_recalled_result`（`session_router.py:1141`）把命中映射到 CDF 单元，源文件变了时要 21–111ms，现在算在计时之内。它不影响这一轮要发出去的内容，改为发送后放到 io 线程池里做。

**不做：** 把 DDD 和 recall 改成并行。理由同上面引用的 PERF 注释（实测只快 1.14 倍，还有线程池饿死的风险）。

### 2.4 验证

- I8 DDD 文件没变时，第二次调用不读盘、不重建索引（计数断言）；改一个文件只重建那一个。
- I9 mtime 和大小都不变、内容变了的替换，下一次调用能读到新内容。
- I10 CDF 写入一条 DDD 条目后，下一次 recall 能命中它。
- I11 同一份坏 run 日志被连续查询只解析一次（异常和 None 两条路径各一条测试）；文件改动后会重读。
- I12 用量记录在发送之后仍然写入（R28：强制走一遍这条路径）。
- 验收看 DDD 这一步自己的耗时（`recall_metrics` 的 `session_ddd`）：p50 回到 250ms 以内。整体 pre_send 照常在 `prompt_metrics` 里看，但不设目标：线上 552ms 和单独测的 277ms 之间那一半是同进程争用，缓存降低 CPU 会减少争用，但减多少要上线后量，不预先承诺。

### 2.5 留给另一份设计的问题：DDD 自身的增长速度

缓存只省掉解析成本，语料本身还在涨：11-24 以来 CDF 每天往 DDD 写约 160 条（6 天 1084 条），SwarmAI 一个 DDD 就有 3.9MB。BM25 打分、召回的准确率、人和 agent 读文档的成本，都会随它线性变差。按 K007，知识质量在抽取时决定，这是抽取标准的问题（每次会话写进多少、写的是不是值得长期留下的判断），不是再加一道审查能解决的。这一点超出本次范围，单独评估。

## 3. 技能：宁缺毋滥

### 3.1 现象和根因

- 每次开会话都报"203 个技能，约 53K 字符，超出 40K 预算"。实际清单约 44K（`skill_listing.py` 的计数有两个 bug，下文说明），超出的部分被 CLI 砍成只剩名字。
- **一半来自不该出现的地方：** 用户为 plain Claude Code 用 AIM 装的 6 个插件（AWSBuilder、AmazonBuilder 共 4 个，加上 local-SecDLC-all 和 aim-usage-telemetry），在 SwarmAI 会话里贡献了 80 个技能（约 22.7K 字符）和 4 种子代理类型。它们在 CLI 用量、SwarmAI 指标、全部会话记录这三个来源里都是 0 次使用。
- **根因：** `prompt_builder.py` 的注释称 `setting_sources=["project"]` 能挡住 `~/.claude/settings.json` 的 `enabledPlugins`，实际挡不住。CLI 2.1.301 仍会加载这些插件的技能和代理，只有插件自带的 MCP 被 `strict_mcp_config` 挡住了。产品本来就声明过这类东西属于"SwarmAI 不管的配置漏进会话"（`tests/test_mcp_isolation.py`），这一半一直没堵上。
- 另有 5 个 CLI 自带技能只对终端版 Claude Code 有用：init、update-config、fewer-permission-prompts、keybindings-help、plugin-authoring。

### 3.2 已做（本次提交）

- `_chat_cli_settings` 读取用户 `settings.json` 里已启用的插件，在 `--settings` 里逐个设为 `false`（`_user_plugins_off`）。只对 SwarmAI 会话生效，用户自己的 Claude Code、Codex、Kiro 不受影响。已用真实 CLI 验证：6 个插件都报告 `enabled: false`。
- 上述 5 个 CLI 自带技能加入 `CLI_SKILL_OVERRIDES`。
- `skill_listing` 不再统计插件（它们已关掉），并跳过 `disable-model-invocation: true` 的技能（CLI 本来就不列它们）。原来按 `installed_plugins.json` 里过期的 `installPath` 统计，aws-builder 被多算成 72 个，SecDLC 被算成 0 个，这个错误也随之消失。
- 删除 `s_workspace-git`：重复 Bash 里的原生 git，三个来源都是 0 次使用，只有分类表引用它。
- 删除 `scripts/migrate_skills.py`：8 月就跑完的一次性迁移，里面的名单大多是早已删掉的技能。
- `SKILL_CATEGORIES` 去掉已删技能的名字（code-review、save-activity、summarize、deliver、workspace-git）；`s_deep-research` 的 NOT FOR 不再指向已删的 consulting-report。
- 结果：清单 18.5K 字符（75 个技能），约为预算的 46%，所有技能都带描述。

### 3.3 留着的，以及为什么

- **用户技能、DDD 技能（客户项目、IVT、SecDLC 等）全部保留：** 每个都有 bindings 或 project-agent 引用，或者有明确的安装用途。用量统计只覆盖几周，不能单独作为删除依据（SwarmAI DDD IMPROVEMENT 中已记录的教训）。
- **s_research 和 s_deep-research 的触发词重叠：** s_research 是外部 App 机制的金丝雀（设计 2026-10-25-external-app-canaries），删掉就等于撤销那个决定，所以暂不处理。
- **零或接近零使用、但没有硬理由删的：** s_humanize、s_qa、s_estimate-tokens、s_weather，保留。
- **200K 上下文的会话预算只有 8K：** 用 18.5K 仍然超。真正的解法是 2026-10-25 设计里的 S3（按需召回技能描述），还没做。

## 4. 执行计划

| 部分 | 内容 | 等什么 | 在哪跑 | 审查 |
|---|---|---|---|---|
| A | 1.3 ① resolve 和候选列表的装饰 | 无 | 并行 | correctness |
| B | 1.3 ② ③ 写入器并入 adds、S7 提示词 | 与 A 同改 `relations_v2`，排在 A 之后 | 跟 A 同一条线 | correctness + state-machine（写入器的 plan 步骤和恢复） |
| C | 1.3 ⑤ 删两段死代码 | 无 | 并行 | 不需要（纯删除，测试和 import 冒烟兜底） |
| D | 2.3 ① ② ③ DDD 检索语料缓存、run 日志失败缓存、用量记录后移 | 无（与 A/B 不共享文件） | 并行 | correctness + concurrency + performance |
| E | 1.3 ④ 存量 25 块并入 | B 落地并 build 重启之后（要用新写入器） | 本机，会话里做 | 无；按 ④ 的核对清单逐条核 |

- A+B 和 D 都是跨模块改动（写入器的数据形态、热路径），按 AGENT R1 走 pipeline；C 很小，本机直接做。
- 收尾时跑的测试就是 I1–I12，加上被改函数的现有测试；不扩大成目录级的全量运行。
- 上线后看两个数：北极星每轮显示的 EVOLUTION token 数（两周内只因新类增长），`recall_metrics` 的 `session_ddd` p50（回到 250ms 以内）。
