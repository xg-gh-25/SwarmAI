---
title: 审批模型重设计 — 本地操作在执行时检查、可恢复时不问人；人只决定离开这台机器的事
created: 2026-12-16
updated: 2026-12-16
project: SwarmAI
status: 草案 r1（已过一轮零上下文前提审查；待 XG 定 §5 三个决定）
supersedes-direction-of: docs/design/2026-10-26-approval-prompt-false-positives.md, docs/design/2026-11-25-approval-prompt-false-positives-r2.md
---

# 审批模型重设计

## 0. 结论

`dangerous_command_gate` 的问题不在某几条规则，而在模型：它在命令**执行前**读 shell 文本，猜**运行时**会毁掉什么，
猜不出来就问人。8 周里真实会话被问了 216 次，216 次批准，0 次拒绝；近 14 天 59 次，同样全批。
同时它照样漏掉真正危险的形态（`/bin/rm -rf ~`、`eval 'rm -rf ~'`、`find ~ -delete`，见 IMPROVEMENT）。
两轮误报修复（10-26、11-25）各加了一层 shell 语义分析，这一轮又出现新的误报类：这就是"越堆越多"。

改法是把检查从"执行前猜文本"挪到"执行时看真实参数"，并且只在**确实能恢复**时才不问人：

| 层 | 防什么 | 怎么做 | 问人吗 |
|---|---|---|---|
| L1 边界 | 注入/越权：偷凭据、改控制文件、留持久化 | OS 强制：CLI deny 规则（文件工具已生效）+ owner 会话 Bash 的 OS sandbox（分阶段） | 不问，直接拒 |
| L2 执行时检查 + 可恢复 | 诚实的失误毁掉本地数据 | `git` / `rm` 执行时薄包装（看到真实仓库和展开后的参数）+ 每小时 store 快照 + 覆盖前保存。**只有当恢复手段此刻确实在工作时才不问** | 恢复可用时不问；不可用时退回今天的提示 |
| L3 同意 | 只有人能做的决定：离开这台机器且不可逆、以人的身份对外 | force push、可见性/协作者/删除类 `gh api`、MCP 对外发送、保留动作、v1 授权 | 问；可"本 session 信任"（D2） |
| L4 度量 | 规则自己腐烂、安全网悄悄停 | 每条规则真实批准率；快照停摆；保存从未发生 | 进 Needs You |

前提审查最重要的一条结论：**今天 L2 不是一张能用的网**（§1 后三条）。所以顺序是先让 L2 活起来并被证明，再撤提示；
撤掉的提示也不是删除，而是"恢复可用 → 不问；不可用 → 照旧问"。

## 1. 证据

数据源 `~/.swarm-ai/logs/gate_decisions.jsonl`（2026-10-20 至 2026-12-16，`prompted: true` 的行）。
280 行中的 64 次拒绝全部来自测试会话（`me` 52、`s-pa` 8、`probe` 4），而且是自动拒绝，不是人；扣除后：

| 规则 | 真实提示 | 批准 | 观察 |
|---|---|---|---|
| `rm_unresolved_target` | 76 | 76 | Brazil 工作区 `rm -rf build node_modules`、容器目录、worktree |
| `discard_unchecked` | 52 | 52 | worktree 里 `git checkout` / `reset --hard`，`$W` 解析不了 |
| `irreplaceable_store` | 38 | 38 | `cp /tmp/v11/in.md $D/<设计文档>.md`（截图那张）；同样的事用 Write 做是先存再放行，不问 |
| `discard_foreign_uncommitted` | 32 | 32 | 15 张卡把 SwarmWS（后台一直写、永远脏）当成目标，是错的；**另 17 张点名了别的会话的 worktree 或 Brazil 工作区及文件，可能是对的**：这是全部数据里最接近"真保护"的一类 |
| `irreversible_external` | 13 | 13 | 约 7 次是 heredoc 正文被误认（10-27、11-01，此后已修）；其余是真需要人的 `gh api` 写 |
| 其他（v1、sudo、bot、MCP） | 5 | 5 | |

证据的边界（不夸大）：12-07 之前不记录是谁批准的，11-01 起派发方 agent 也能答 Hive 上的部分提示，所以早期的批准不全是人；
被取消的提示不写日志（`permission_manager.py:321`）；0/216 按三分之一法则，真实拒绝率上界约 1.4%。
也就是说：数据证明提示**很贵**，但不证明"本地失误不需要任何防护"。

另外三条事实：

- **session 内"已批准"按精确命令文本 + cwd 哈希记**（`permission_manager.py:103-123`），discard 类不记（`security_hooks.py:3418`）。
  agent 每次的命令都略有不同（截图两张卡只差 `head -4` / `head -3`），这份记忆几乎命中不了。
- **快照停了 13 小时，没人知道。** `store_backup` 自 12-15 11:17 起每小时跳过（11.5 GB 可用 < 24.7 GB 预留，只为 115 MB 的拷贝），
  只写一行 WARNING。它覆盖的也只有 SwarmWS 里的 `.context`、`Projects`、`Knowledge/Library`（`store_backup.py:81`，跳过 `.git`）；
  代码仓库、session worktree、Brazil 工作区除了 git 本身没有任何恢复手段。
- **git 侧的"先存再丢弃"从未在生产中发生过。** 12-03 上线以来 `gate_decisions.jsonl` 里 0 行 `preserved`，`~/.swarm-ai/preserved/` 的 58 条全是文件级。
  原因正是本文的根因：agent 的丢弃命令几乎都带 `$W` / `-C`，走不到"本目录直接保存"那条路。
- 附带发现：15 张把 SwarmWS 当目标的卡里，命令明显是在代码仓库里跑的，说明 hook 拿到的 `cwd` 不跟随 shell 里的 `cd`：执行前推断连"在哪个目录"都不可靠。

## 2. 根因

1. **威胁模型错配。** 发生过的事故都是诚实的失误，但每轮 review 都把这个 gate 当对抗边界审（zsh `(#q:h)`、`printf -v HOME`），于是每轮都在补绕过。
   对抗者文本 gate 拦不住，那是 OS sandbox 的事；防失误不需要对抗级的解析。
2. **用执行前的文本猜运行时的值**（目标、仓库、甚至 cwd）。这不可判定，只能在误报和漏报之间挑，现在两样都有。
3. **"猜不出来就问人"把人当兜底**，而人看到的是同一段文本，没有多出的信息。
4. **记忆粒度不对**：精确命令哈希，而人表达的是"这类事这个 session 可以做"。
5. **兜底没有监控**：快照停了、保存从没发生、规则只问不拦，三件事都没人知道。

## 3. 新设计

### L1 边界（OS 强制，不读命令文本）

已有 `protected_paths` 的 deny 规则对文件工具在任何权限模式下生效；owner 会话的 Bash 不在 OS sandbox 里（`sandbox_enabled_default: False`），
所以这些规则对 Bash 不生效。打开它的阻碍已在 IMPROVEMENT 里：macOS sandbox 代理让 `curl https` 校验证书失败，`gh`/`git push` 走 Keychain 未测。
单独实测（§7 P5）：网络 `allowedDomains: ["*"]`，写权限放宽到整个 home（deny 列表除外），实测会坏的命令进 `excludedCommands`。
它是对抗边界，和 L2/L3 解耦。

### L2 执行时检查 + 可恢复

**机制：执行时的薄包装。** agent Bash 的 `PATH` 最前面放 SwarmAI 的 shim 目录，`git` 和 `rm` 两个 POSIX `sh` 脚本（不起 Python，几毫秒）。
注入方式不用 settings `env`：CLI 的 shell snapshot 最后会 `export PATH=…` 把它盖掉。用 `CLAUDE_ENV_FILE`（每条 Bash 命令前执行；Hive 已在用，
`hive_workspace.py:761-814`）：做成一个总的 env 文件，先 source Hive 工作单原有的那份，再前置 shim 目录，避免两者只能二选一。

- **只管 agent 直接调用的那一层。** shim 设一个标记变量；看到父进程是 git（`GIT_INDEX_FILE` / `GIT_DIR` 由父 git 设置，pre-commit、hook、`gh pr checkout`、Brazil sync 内部的 git 调用）
  或标记已在，就直接 `exec` 真 git，不做任何事。
- **`git` shim**：子命令是丢弃类（`reset --hard`、`checkout -- <path>` / `checkout <path>`、`restore`、`clean -f`、`stash drop` / `clear`、`worktree remove --force`）时，用同样的 `-C` / `GIT_DIR` / cwd 让 git 自己 `rev-parse --show-toplevel` 得到真实仓库，然后：
  1. 该仓库有**另一个活着的会话**写过且未提交的文件（`shared_checkout` 的事实）→ **拒绝**，说明是哪个会话、哪些文件，指明出路（给那个会话发消息，或在自己的 worktree 里做）。
     不问人：这件事 agent 有路可走，人的批准从来不带新信息。
  2. 丢弃的东西现有保存覆盖不了（`clean -x` / `-ff`、`--recurse-submodules`、嵌套仓库、超过 200 MB 的未跟踪文件：`security_hooks.py:2544-2549`、`preserve.py:394-396`）→ 退回今天的人工提示。
  3. 否则对真实仓库做 `_preserve_before_discard`（存到 `refs/swarm-preserved/`），告诉 agent 恢复命令，然后 `exec` 真 git；保存失败 → 退回人工提示。
- **`rm` shim**（参数已展开、目标已是真实路径）：任何一个 realpath 是下面之一 → 拒绝并说明；其余 `exec /bin/rm`：
  `/`、home、home 的顶层目录、**任何受保护根的祖先**（`/Users`、`/Volumes/*` 挂载点、工作区根）、store 根、Brain 目录、
  以及**有未提交改动或未推送提交的 git 顶层目录**（`rm -rf <repo>` 会连同 `refs/swarm-preserved` 一起删掉）。干净且已推送的仓库、build、`node_modules`、容器目录照常删。
- **定位**：这是防失误的帮手，不是安全边界。`/usr/bin/git`、`env -i`、自己指定 PATH 的子进程、另起的 CLI（`project_agent_session.py:369`）都会绕过。
  对这些情况，**保留今天的文本 gate 作后备**，只是它不再负责"猜出所有形态"。Windows 第一期不装 shim，行为与今天相同。

**store 文件（Bash 写 `Projects/`、`Knowledge/Library/`、`.context/`）：**

- 治理文件（`governance_file_gate` 管的、每轮注入的 context 文件）→ Bash 写**拒绝**，提示用 Edit（Edit 会被暂存给人采纳）。今天这里只有一个人工提示在拦，而文件工具那扇门是"暂存"；两扇门对齐到同一规则。
- 其余 store 文件：目标是字面路径或命令里钉死的变量 → `core.preserve` 先存再放行（和 `overwrite_preserve_hook` 同一函数）；
  目标确定不了 → **快照新鲜（≤2 小时）时**放行并明说"这次没有先存，靠每小时快照"；**快照不新鲜时照旧问人**。
- 删除/移走整个 store 根或 Brain 目录 → L3 灾难类，问人。

这一条**推翻了 XG 之前的一个决定**（PROJECT.md：系统不能证明保存的副本就是将被毁掉的那份时，保留人工批准）。是否推翻见 D3。

### L3 同意（问人，但只问人能决定的）

- 离开这台机器：`irreversible_external`、`external_approval_gate`、保留动作、v1 授权。
- 本地灾难类：删除/移走 store 根或 Brain、`sudo`、`curl|sh` 类远程代码、用户自己加的 pattern、L2 的"保存覆盖不了 / 保存失败 / 快照不新鲜"三种退回。
- 识别仍是文本匹配（heredoc 正文已排除），但对象是动词和工具，不是运行时的值，可判定得多。
- 卡片说人话：做什么、对哪个目标、能不能撤回。按钮："拒绝 / 批准 / 本 session 都批准这一类"。
- session 记忆的键从"精确命令哈希"改为"(规则, 目标)"，比如 `(gh_api_write, xg-gh-25/SwarmAI)`。

### L4 度量

- 快照连续 2 次跳过、或最新快照超过 2 小时 → Needs You（"工作区快照已停 N 小时：磁盘只剩 X"）。这同时是 L2 "快照新鲜"判断的读者。
- 每条规则真实提示数与批准率进 `scripts.north_star` 明细；4 周 ≥10 次且 100% 批准 → Needs You："规则 X 只问不拦，建议降级"。
- git 保存的 `preserved` 行数：shim 上线后一周仍为 0 → 说明 shim 没生效，Needs You。
- 被取消的提示也写日志；测试与探针统一设 `SWARM_GATE_LOG`，不写生产日志。

## 4. 现有规则的去向

| 规则 | 今天 | 之后 |
|---|---|---|
| `rm_unresolved_target` | 问 | `rm` shim 执行时判断；绕过 shim 的路径仍由文本 gate 后备问 |
| `discard_unchecked` | 问 | `git` shim 对真实仓库先存再放行；覆盖不了或存失败 → 问 |
| `discard_foreign_uncommitted` | 问 | `git` shim 在真实仓库上判断，命中活会话的未提交文件 → 拒绝并指路（不问人） |
| `irreplaceable_store` 文件级 | 问 | 治理文件：拒绝并指向 Edit；其余：先存再放行 / 快照新鲜时放行 / 否则问 |
| `irreplaceable_store` store 根 / Brain | 问 | 问 |
| `irreversible_external`、v1、保留动作、`external_approval_gate` | 问 | 问，可 session 信任（D2） |
| 默认 pattern | 问 | 不变 |
| 只拒绝 agent 的 gate（`run_owner_gate` 等） | 拒 | 不动；L4 同样统计 |

**Hive**：`rm_unresolved_target` 与两条 discard 规则属于 `hive_local` 类（`approval_class.py:63-66`），今天由派发方 agent 回答。
Hive 上同样装 shim，这些提示随之消失；这是有意的：派发方 agent 回答时看到的也是同一段文本。退回提示的三种情况照旧交给派发方。

## 5. 要 XG 决定的三件事

**D1. 本地失误由"执行时检查 + 可恢复"处理，恢复可用时不再问人。** 剩余风险：agent 绕过 shim（绝对路径、另起进程）且文本 gate 后备也没认出，
删掉一个不在保护列表里、也不是 git 仓库的目录。今天的人工审批对此同样无效（216/216，且它本来就漏这些形态）。建议：接受。

**D2. "本 session 信任"覆盖到哪。** 建议：输入框旁一个会话级开关，打开后本 session 的 L3 提示自动批准，**除了**不可信任的小集合：
force push、仓库可见性、删除仓库、加/删协作者（C041：一次可见性切换清掉 209 个 star）。自动批准照样记日志（`source: session_trust`）。
备选：只给每张卡"本 session 都批准这一类"，不设总开关。

**D3. 推翻"不能证明保存的就是将被毁的，就问人"这个旧决定**，改为：能证明 → 先存再放行；不能证明但快照新鲜 → 放行并明说没先存；快照不新鲜 → 问。
建议：推翻，理由是旧决定的保护依赖一个会细看卡片的人，而实测这个人不存在。

## 6. 删除的东西

- 精确命令哈希的 session 记忆。
- "猜不出来就问人"作为默认原则：改为"执行时去看；能恢复就不问；不能恢复才问"。
- 文本 gate 里只为减少 rm/discard 误报而存在的代码：**P3 完成后用 `core.code_intel.impact` 核实无调用方再删**。
  不能整体删：`_known_vars` 还服务 store 规则（`security_hooks.py:1616`），`_gate_shell_segments`、`_cd_segment_target`、`_unwrap_program`
  被 `worktree_write_gate`、`symlink_target_guard`、`disk_scan_guard`、`run_owner_gate`、`pipeline_command` 共用。

## 7. 验证计划与执行计划

| 部分 | 内容 | 等什么 | 在哪跑 |
|---|---|---|---|
| P0 | 快照停摆进 Needs You，并提供"快照新鲜"判断；XG 腾磁盘（98% 满，剩 9.8 GB） | 不等 | 本机原生（小改动） |
| P1 | L4 其余：规则批准率、`preserved` 计数、取消的提示记日志、测试不写生产日志 | 不等 | Hive |
| P2a | 实测 `CLAUDE_ENV_FILE` 前置 PATH 在 owner 会话、子 agent、Hive 上都生效；与 Hive 工作单的 env 文件合并 | 不等 | 本机（要真 CLI） |
| P2 | `git` / `rm` shim + 测试（含父进程是 git 时不介入） | P2a | Hive，pipeline `direct`（安全相关） |
| P3 | gate 改造：discard/rm 改为后备；store 规则按 §3；治理文件 Bash 写拒绝 | P0、P2，且 P1 的 `preserved` 计数证明 shim 在生产生效 | 同一 run 的后续 task |
| P4 | L3 卡片：(规则, 目标) 记忆、session 信任、说人话 | D2 | Hive（前后端） |
| P5 | owner 会话 OS sandbox 试运行（curl / Keychain / brazil / finch） | 不等，但最长 | 本机 |

P0、P1、P2a、P5 可以同时开始；P4 只等 D2。

最终必须成立的不变量：

1. 经过 shim 的丢弃命令，无论写成 `$W`、`-C` 还是 `GIT_DIR=`：可保存时执行后 `refs/swarm-preserved/` 里有真实仓库的改动；`clean -x`/子模块等覆盖不了的情况会弹出人工提示。
2. 另一个活会话在该仓库有未提交文件时，丢弃被拒绝，且拒绝信息点名会话与文件。
3. `rm` shim 拒绝 `/`、home、`/Users`、`/Volumes/<挂载点>`、home 顶层目录、工作区根、store 根、有未提交或未推送内容的仓库根；`rm -rf build`、`node_modules`、干净已推送的 worktree 正常执行。
4. pre-commit 里的 `git checkout -- .` 不产生保存，也不拖慢。
5. Bash `cp` 覆盖普通 DDD 文件与 Write 覆盖同一文件，留下同样的已保存副本；Bash 写治理文件被拒绝。
6. 快照超过 2 小时时，目标确定不了的 store 写入会问人；快照新鲜时不问，并说明没有先存。
7. force push、可见性切换在 session 信任打开时仍然问人；"本 session 都批准这一类"之后，同一仓库的 `gh api` 写不再问。
8. 回放近 8 周日志：每条真实提示归到"仍问 / 不再问"，逐条列出，"仍问"一栏由 XG 过目。
