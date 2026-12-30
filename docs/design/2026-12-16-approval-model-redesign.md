---
title: 审批模型重设计 — 人只被问一张固定的小清单；其余由系统确定性地处理
created: 2026-12-16
updated: 2026-12-16
project: SwarmAI
status: 已定 r4（D1 接受；会话信任不做；补齐 P7：代码托管、受保护目录；Bot 不另设权限）
supersedes-direction-of: docs/design/2026-10-26-approval-prompt-false-positives.md, docs/design/2026-11-25-approval-prompt-false-positives-r2.md
---

# 审批模型重设计

## 0. 结论

`dangerous_command_gate` 的问题不在某几条规则，而在模型：它在命令**执行前**读 shell 文本，猜**运行时**会毁掉什么，
猜不出来就问人。8 周里真实会话被问了 216 次，216 次批准，0 次拒绝；近 14 天 59 次，同样全批。
同时它照样漏掉真正危险的形态（`/bin/rm -rf ~`、`eval 'rm -rf ~'`、`find ~ -delete`，见 IMPROVEMENT）。
两轮误报修复（10-26、11-25）各加了一层 shell 语义分析，这一轮又出现新的误报类。

新模型只有一条原则：**人只会被问一张固定的、可枚举的小清单（§3.1）。清单之外的一切，系统确定性地二选一：先存再放行，或拒绝并告诉 agent 怎么走。**
清单由动词和工具决定，不随运行时状态（快照新不新鲜、保存成没成功）变化，也不由统计数字调整。人能事先说出自己什么时候会被问。

| 层 | 防什么 | 怎么做 | 问人吗 |
|---|---|---|---|
| L1 边界 | 注入/越权：偷凭据、改控制文件、留持久化 | OS 强制：CLI deny 规则（文件工具已生效）+ owner 会话 Bash 的 OS sandbox（分阶段） | 不问，直接拒 |
| L2 本地失误 | 误删、丢掉未提交的改动、覆盖 store | 执行时的 `git` / `rm` 薄包装（看到真实仓库和展开后的参数）+ 覆盖前保存。能证明保存了 → 放行；不能 → 拒绝并指路 | 从不问 |
| L3 同意 | 只有人能做的决定 | §3.1 的固定清单 | 每次都问 |

## 1. 证据

数据源 `~/.swarm-ai/logs/gate_decisions.jsonl`（2026-10-20 至 2026-12-16，`prompted: true` 的行）。
280 行中的 64 次拒绝全部来自测试会话（`me` 52、`s-pa` 8、`probe` 4），而且是自动拒绝；扣除后：

| 规则 | 真实提示 | 批准 | 观察 |
|---|---|---|---|
| `rm_unresolved_target` | 76 | 76 | Brazil 工作区 `rm -rf build node_modules`、容器目录、worktree |
| `discard_unchecked` | 52 | 52 | worktree 里 `git checkout` / `reset --hard`，`$W` 解析不了 |
| `irreplaceable_store` | 38 | 38 | `cp /tmp/v11/in.md $D/<设计文档>.md`（截图那张）；同样的事用 Write 做是先存再放行，不问 |
| `discard_foreign_uncommitted` | 32 | 32 | 15 张把 SwarmWS（后台一直写、永远脏）当成目标，是错的；另 17 张点名了别的会话的 worktree 或 Brazil 工作区及文件，可能是对的 |
| `irreversible_external` | 13 | 13 | 约 7 次是 heredoc 正文被误认（此后已修）；其余是 `gh api` 写 |
| 其他（v1、sudo、bot、MCP） | 5 | 5 | |

证据的边界：12-07 之前不记录谁批准，早期批准不全是人；被取消的提示不写日志；0/216 的真实拒绝率上界约 1.4%。
数据证明提示很贵、人看卡片得不到新信息，不证明本地失误不需要防护，所以 L2 是"由系统确定性地防"，不是"不防"。

另外的事实：

- session 内"已批准"按精确命令文本 + cwd 哈希记（`permission_manager.py:103-123`），discard 类不记（`security_hooks.py:3418`），几乎命中不了。
- `store_backup` 自 12-15 11:17 起每小时跳过：预留取 `max(2 GB, 磁盘 5%)`（`store_backup.py:111-112,700-703`），
  460 GB 盘上是 24.7 GB，而一次快照只需拷 115 MB，可用 11.5 GB。它只覆盖 SwarmWS 里的 `.context`、`Projects`、`Knowledge/Library`。
- git 侧的"先存再丢弃"从 12-03 上线以来没在生产中发生过（0 行 `preserved`）：agent 的丢弃命令几乎都带 `$W` / `-C`，走不到"本目录直接保存"那条路。
- 15 张把 SwarmWS 当目标的卡里，命令是在代码仓库里跑的：hook 拿到的 `cwd` 不跟随 shell 的 `cd`。执行前推断连目录都不可靠。

## 2. 根因

1. **威胁模型错配。** 发生过的事故都是诚实的失误，但每轮 review 都把这个 gate 当对抗边界审，于是每轮都在补绕过。对抗归 OS sandbox，防失误不需要对抗级解析。
2. **用执行前的文本猜运行时的值**（目标、仓库、cwd）：不可判定，只能在误报和漏报之间挑。
3. **"猜不出来就问人"把人当兜底**，而人看到的是同一段文本。
4. **记忆粒度不对**：精确命令哈希，而人表达的是"这类事这个 session 可以做"。

## 3. 新设计

### 3.0 L1：OS 边界（不读命令文本）

`protected_paths` 的 deny 规则对文件工具在任何权限模式下都生效；owner 会话的 Bash 不在 OS sandbox 里（`sandbox_enabled_default: False`），
所以这些规则对 Bash 不生效。打开它的阻碍已记在 IMPROVEMENT：macOS sandbox 代理让 `curl https` 校验证书失败，`gh` / `git push` 走 Keychain 未测。
实测（CLI 2.1.302，`allowedDomains: ["*"]`）：`curl https`、`git ls-remote`、读 `/Volumes` 通过；`gh`（macOS 证书校验被挡，报成 keyring 登录失败）、Python 网络（代理变量指向 `localhost`，沙箱里解析不了；改成 `127.0.0.1` 即通）、`finch`（读不到 `~/.finch`）、写工作目录以外（含代码仓库）失败。
所以 L1 本期不打开；它是对抗边界，和 L2 / L3 解耦，后续单独处理这四类失败。

### 3.1 L3：问人的固定清单（全部按动词/工具识别）

| # | 动作 | 识别（已有代码） |
|---|---|---|
| 1 | 改写远端历史 | `git push` 带 `--force` / `-f`（含合写）/ `--force-with-lease` / `+refspec` / `--mirror` / `--prune`（`_segment_is_irreversible`） |
| 2 | 删除远端的东西 | `git push --delete` / `:ref`（tag 除外）；代码托管 CLI 的删除类动词 |
| 3 | 改仓库的归属与可见性 | 代码托管 CLI 的可见性 / 转移 / 协作者类动词 |
| 4 | 发布到外部 | `gh release create/upload/edit`、`npm/pnpm/yarn/bun/uv/poetry/hatch/cargo publish`、`twine upload`、`gem/docker/podman push`（`_PUBLISHERS`） |
| 5 | 以人的身份对外发送 / 改外部系统 | `external_approval_gate`，按工具声明决定（既有决定：声明表 → MCP 注解 → 无声明问一次并记住） |
| 6 | 删除或移走整个 Brain / store 根 | `rm` / `mv` 的字面目标是 `Projects/<Brain>`、`Projects`、`Knowledge`、`Knowledge/Library`、`.context` |
| 7 | 系统级危险命令 | 默认 pattern（`sudo`、`chmod 777`、`kill -9`、`curl\|sh`、`mkfs`、`dd if=`、`> /dev/<disk>`、fork bomb）+ 用户在 `dangerous_commands.json` 自加的 |
| 8 | 消耗一次 Pipeline v1 人工授权 | `v1_authorization`（不变） |

第 2、3 项的具体命令由**代码托管 profile 声明**（已有机制，声明一个仓库怎么交付）：每份 profile 列出它那个 CLI 的删除、可见性、转移、协作者动词。
产品自带 GitHub 那份（`gh <noun> delete` / `delete-asset`、`gh api -X DELETE`、`gh repo edit --visibility`、`gh api` 写 `visibility=` 或路径含 `collaborators` / `transfer`，即今天的代码），
GitLab、内部代码托管各自声明，不在 gate 里硬写。

这张表是**所有会问人的门的全集**：`dangerous_command_gate` 与 `external_approval_gate` 之外，不再有别的门弹审批卡。清单外不问人。

**Bot 不另设权限（XG 2026-12-16）。** Bot 是 SwarmAI 内置的、代表人做事的会话，直接继承这张清单和 L1/L2，不再有自己的一套。唯一和人工会话不同的事实是没人看着：它碰到清单项时没人能点卡片，于是像今天任何无人值守的会话一样被拒绝，或把那一步留成草稿给人。（2026-12-30：唯一的例外是评审评论，本人可以事先为某个评审 Bot 选“审完直接把评论发给作者”，见 2026-12-08-bots-review §3.5。）这不是 Bot 的规则，是无人值守会话的既有行为。和今天相比，`gh api -X PUT/PATCH` 的其余路径（环境配置、告警状态等）不再问：它们改的是可再改回的配置。
命令解析不了时，只有字面出现上面某个签名才按命中处理（今天 `_IRREVERSIBLE_FALLBACK_RE` 的做法）。

卡片说人话：做什么、对哪个目标、能不能撤回。按钮只有"拒绝 / 批准"，每次都问：清单项一周不到一次（8 周回放约 6 次），记忆和会话信任不值得它们的机制。
精确命令哈希的 session 记忆删除。

### 3.2 L2：本地失误，系统确定性地处理，从不问人

**执行时的薄包装。** agent Bash 的 `PATH` 最前面放 SwarmAI 的 shim 目录，`git` 和 `rm` 两个 POSIX `sh` 脚本（不起 Python）。
注入用 `CLAUDE_ENV_FILE`（每条 Bash 命令前执行，最后执行，所以它前置的目录在最前；CLI 2.1.302 实测：主会话、子 agent 都命中 shim，settings `env.PATH` 在它之下）。
Hive 工作单已在用这个变量（`hive_workspace.py:761-814`）：做成一个总的 env 文件，先 source 工作单原有的那份，再前置 shim 目录。
shim 只管 agent 直接调用的那一层。实测：git 跑 hook 时把自己的 `libexec/git-core`（内有真 git）放在 PATH 最前，hook 里的 `git` 天然到不了 shim；
`rm` shim 仍会被 hook 调到，看到 `GIT_INDEX_FILE` 或 `GIT_EXEC_PATH`（hook 里一定有；`GIT_DIR` 在普通仓库里没有，不能用）就直接 `exec` 真 `rm`。
开销实测：每次调用多约 19 ms（只用 shell 内建做 PATH 处理，不起其他进程）。

- **`git` shim**，子命令是丢弃类（`reset --hard`、`checkout -- <path>` / `checkout <path>`、`restore`、`clean -f`、`stash drop` / `clear`、`worktree remove --force`）时，
  用同样的 `-C` / `GIT_DIR` / cwd 让 git 自己 `rev-parse --show-toplevel` 得到真实仓库，按顺序：
  1. 另一个活着的会话在该仓库有未提交文件（`shared_checkout` 的事实）→ **拒绝**，点名会话和文件，指路：给那个会话发消息，或在自己的 worktree 里做。
  2. 丢弃的东西现有保存覆盖不了（`clean -x` / `-ff`、`--recurse-submodules`、嵌套仓库、超过 200 MB 的未跟踪文件：`security_hooks.py:2544-2549`、`preserve.py:394-396`）→ **拒绝**，指路：按路径逐个删，或先提交。
  3. 对真实仓库做 `_preserve_before_discard`（存到 `refs/swarm-preserved/`）。成功 → 告诉 agent 恢复命令，`exec` 真 git；失败 → **拒绝**，原因原样告诉 agent。
- **`rm` shim**（参数已展开、目标是真实路径）：任何一个 realpath 是下面之一 → **拒绝**并说明；其余 `exec` 真 `rm`。
  受保护目录由后端在会话启动时按平台算好，写进一个列表文件，shim 只读这个文件，不自己判断平台：
  `/`、home、home 的直接子目录、所有真实挂载点（`os.path.ismount`：macOS 的 `/Volumes/*`、Linux 的 `/mnt` `/media` 下、Windows 的盘符根）、工作区根、它们的祖先、store 根与 Brain 目录（这两类走 §3.1 第 6 项）、
  有未提交改动或未推送提交的 git 顶层目录（`rm -rf <repo>` 会连 `refs/swarm-preserved` 一起删）。build、`node_modules`、容器目录、干净已推送的 worktree 照常删。
- **注入只有一个入口**：shim 目录和 env 文件由一个所有 agent 会话共用的环境构造函数加入。实测列出的起 CLI 处：`prompt_builder.py:2522`（`gateway_env_for_session`）与 2895/2964、`with_task_env`（598，`hive_workspace.task_session_env` 已占用 `CLAUDE_ENV_FILE`，合并为一个文件）、`session_unit.py:206-208,2626-2631`、`jobs/executor.py` 的 `_build_cli_env`（1602，job 与 `s7_review` 共用）。预热、`--version`、`doctor`、`expert_bench` 不跑 agent 的 Bash，不注入。
- **Windows**：Claude Code 的 Bash 跑在 Git Bash 里，同一个 `sh` shim 可用；纳入 P2a 实测，不排除。
- **定位**：防失误的帮手，不是安全边界。`/usr/bin/git`、`env -i`、自己指定 PATH 的子进程会绕过；对这些，今天的文本 gate 保留作后备，
  但后备的结论同样只有"放行 / 拒绝并指路"，不再问人。

**Bash 写 store 文件（`Projects/`、`Knowledge/Library/`、`.context/`）：**

- 治理文件（`governance_file_gate` 管的、每轮注入的 context 文件）→ 拒绝，指路：用 Edit（会被暂存给人采纳）。和文件工具那扇门同一规则。
- 其余 store 文件：目标是字面路径或命令里钉死的变量 → `core.preserve` 先存再放行（和 `overwrite_preserve_hook` 同一函数）；
  目标确定不了 → **拒绝**，指路：写成字面路径，或用 Write / Edit。
  这与既有决定一致：系统不能证明保存的副本就是将被毁的那份时，不放行；只是不再把这件事交给人，而是交给 agent 换个写法。

**快照（预防，不是告警）。** 预留从 `max(2 GB, 磁盘 5%)` 改为固定 2 GB 加本次要拷贝的字节数：预留的目的是不把盘写满，
一次 115 MB 的快照在 11 GB 可用时不会写满盘。这样它不会再因为比例预留而整夜停掉，也就不需要任何提醒。不进 Needs You。

### 3.3 不做的事

- 不按统计数字自动调整清单，不往 Needs You 里放规则健康度、快照状态、保存计数。日志照写（`gate_decisions.jsonl`），要看时查日志。
- 不按运行时状态决定问不问人（快照新不新鲜、保存成不成功都不改变"问不问"）。

## 4. 现有规则的去向

| 规则 | 今天 | 之后 |
|---|---|---|
| `rm_unresolved_target` | 问 | `rm` shim 执行时判断：拒绝或放行；绕过 shim 时文本 gate 后备：拒绝或放行 |
| `discard_unchecked` | 问 | `git` shim：先存再放行，存不了就拒绝 |
| `discard_foreign_uncommitted` | 问 | `git` shim 在真实仓库上判断，命中活会话的未提交文件 → 拒绝并指路 |
| `irreplaceable_store` 文件级 | 问 | 治理文件：拒绝指向 Edit；其余：先存再放行，确定不了目标就拒绝 |
| `irreplaceable_store` store 根 / Brain | 问 | 问（§3.1 第 6 项） |
| `irreversible_external` | 问 | 问，按 §3.1 第 1-3 项收窄（其余 `gh api` PUT/PATCH 不再问） |
| 发布类 | 只对派发任务保留 | 对所有会话问（§3.1 第 4 项） |
| `external_approval_gate`、默认 pattern、v1 | 问 | 不变 |
| 只拒绝 agent 的 gate（`run_owner_gate` 等） | 拒 | 不动 |
| Bot 权限层：policy 的 `read` / `act` / `escalate`、权限阶梯 `auto_classes`、Brain 对 Bot 的可见性、`own_changes`、`bot_change_gate` 与 `bots change` | 问 / 由人在 Bot 页设置 | 删除；Bot 用同一张清单（§3.1） |

**Hive**：`rm_unresolved_target` 与两条 discard 规则属于 `hive_local` 类（`approval_class.py:63-66`），今天由派发方 agent 回答。
Hive 上同样装 shim，这些等待随之消失，结论变成确定的"放行 / 拒绝"。§3.1 清单在 pinned 会话上照旧立刻拒绝。

## 5. 已定

**D1（XG 2026-12-16 接受）：§3.1 这张清单就是全部。** 清单外的本地操作，系统只做"先存再放行"或"拒绝并指路"，从不问人。剩余风险：agent 绕过 shim
（绝对路径、另起进程），文本后备也没认出，删掉一个不在保护列表里、也不是 git 仓库的目录。今天的人工审批对此同样无效。

**会话信任不做（XG 2026-12-16）。** D1 之后清单项约一周不到一次，会话开关、按类记忆的状态与规则不值得。

## 6. 删除的东西

- "猜不出来就问人"这条默认原则，以及 rm / discard / store 文件级三条规则的问人路径。
- 精确命令哈希的 session 记忆。
- 只为减少 rm/discard 误报而存在的文本解析：P3 完成后用 `core.code_intel.impact` 核实无调用方再删。
  不能整体删：`_known_vars` 仍服务 store 规则（`security_hooks.py:1616`），`_gate_shell_segments`、`_cd_segment_target`、`_unwrap_program`
  被 `worktree_write_gate`、`symlink_target_guard`、`disk_scan_guard`、`run_owner_gate`、`pipeline_command` 共用。

**与已记录决定的冲突（以本次为准，旧决定撤销）：** Bots 设计 2026-11-27 的 policy 与权限阶梯（§6）；"每个只有人能改的设置只有一个编辑处"里的 Brain 对 Bot 可见性一项；bot-builder 技能里"提议 Brain 可见性、policy、own_changes 变更由人在卡片上批准"。Bot 量度脚本的沙箱（`bots/sandbox.py`）不在此列：它复用的是系统对无人值守代码的同一套隔离。

## 7. 验证计划与执行计划

| 部分 | 内容 | 等什么 | 在哪跑 |
|---|---|---|---|
| P0 | 快照预留改为固定 2 GB + 本次拷贝量 | 不等 | 本机原生（小改动） |
| P2a | 已完成：主会话、子 agent 生效，settings env 在其下，hook 不经 git shim，+19 ms；起 CLI 处已列（§3.2）。Windows Git Bash 未测，并入 P2 | — | — |
| P2 | `git` / `rm` shim + 测试（含父进程是 git 时不介入） | P2a | Hive，pipeline `direct`（安全相关） |
| P3 | gate 改造：§4 的去向；治理文件 Bash 写拒绝；清单收窄 | P2 | 同一 run 的后续 task |
| P4 | 卡片说人话；删精确命令哈希记忆 | 不等 | 并入 P3 |
| P5 | 已实测（§3.0）：本期不打开 sandbox | — | — |
| P6 | 测试与探针不写生产日志（统一设 `SWARM_GATE_LOG`）；被取消的提示写日志 | 不等 | 并入 P3 |
| P7 | Bot 权限层并入系统规则：删 §4 所列，Bot 页与 Human settings 去掉对应设置，改 bot-builder 技能 | 不等 | Hive（前后端，单独一个 run） |

P0、P2a、P5 可以同时开始。

最终必须成立的不变量：

1. 回放近 8 周日志：每条真实提示归到 §3.1 的某一项或"不再问"，逐条列出；被归到"不再问"的，逐条说明 L2 对它的确定结论（放行 / 拒绝）。
2. 经过 shim 的丢弃命令，无论写成 `$W`、`-C` 还是 `GIT_DIR=`：执行后 `refs/swarm-preserved/` 里有真实仓库的改动；存不了时命令被拒绝，没有任何提示弹出。
3. 另一个活会话在该仓库有未提交文件时，丢弃被拒绝，拒绝信息点名会话与文件。
4. `rm` shim 拒绝 `/`、home、home 直接子目录、受保护列表里的每个挂载点、工作区根、有未提交或未推送内容的仓库根（macOS、Linux 各测一次）；`rm -rf build`、`node_modules`、干净已推送的 worktree 正常执行。
5. pre-commit 里的 `git checkout -- .` 不产生保存，也不拖慢。
6. Bash `cp` 覆盖普通 DDD 文件与 Write 覆盖同一文件，留下同样的已保存副本，不问人；目标确定不了时被拒绝；Bash 写治理文件被拒绝。
7. 磁盘可用 11 GB、快照拷贝 115 MB 时快照照常完成。
8. 清单每一项各给一个输入，都产生一张卡；GitLab 等代码托管只要在 profile 里声明动词就被覆盖，gate 代码不改。
9. 清单外的任何命令都不会产生人工提示（对 §4 表里每条旧规则各给一个输入，断言没有 `prompted: true` 行）。

## 8. 实施要点（给实施方）

- 范围：P2、P3、P4、P6。不含 P7（Bot 权限层）、P0（已落地）、L1 sandbox。
- 非丢弃的 git 调用直接 `exec` 真 git，不调用后端；只有丢弃类子命令才调一个后端小工具做 §3.2 的 (1)(2)(3)。
- 删除 `permission_manager.approve_command` / `is_command_approved` 及全部调用方（R27：读路径也查）。
- 不删 `_known_vars`、`_gate_shell_segments`、`_cd_segment_target`、`_unwrap_program`；其余变成无调用方的代码用 `core.code_intel.impact` 核实后删。
- 同一提交里改掉描述旧行为的注释与文档：`AGENTS.md` 的 Security Architecture、`backend/context/SELF.md` "My Gates" 里"Bash rm/cp/mv 保留审批提示"那句。
- 不变量 1 的回放：用 §1 各类别的代表性真实命令做测试夹具，断言哪些仍然提示；Windows Git Bash 的 shim 路径只做单元测试。
