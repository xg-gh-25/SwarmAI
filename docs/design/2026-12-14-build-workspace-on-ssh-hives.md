---
title: "构建 workspace 的第二阶段：SSH 机器 Hive 上的 run 和任务，以及从最新代码开始"
created: 2026-12-14
updated: 2026-12-14
status: 已实现（r2；实现时的补充见 §5）
related:
  - docs/design/2026-12-14-build-workspace-provider.md
  - docs/design/2026-12-14-persistent-ssh-machine-hive.md
---

# 构建 workspace 的第二阶段

## 0. 结论

第一阶段（`2026-12-14-build-workspace-provider.md`）在本机已经跑通：pipeline run 和 session worktree 都能拿到构建目录，构建通过，收尾也自动完成。

第二阶段要让同样的事在 **SSH 机器 Hive**（人自己的、位于内网中的机器）上成立，并顺带解决一个两边都会遇到的问题：**工作的起点落后于上游**。

一共四件事，全部在产品里，产品里不出现任何构建系统的名字：
1. **工作单自带 contract**：Host 把每个仓库的 binding `delivery_contract` 写进工作单。Hive 上的构建 workspace 直接用它，不再去 Hive 上找 binding。
2. **工具包单独同步到 SSH 机器**：工具包里的 profile，加上 `workspace` 用到的程序，作为一个独立的同步单元，带给内网中的 SSH 机器 Hive。程序保留可执行位。它不并进 Brain 包。
3. **Hive 上的检查也有构建目录**：原生任务的检查、它在 base 上的复跑、pipeline run 的检查，都在各自的构建目录里执行。用完由 sweep 收掉。
4. **从最新代码开始，但不动人的 checkout**：
   - 派任务：checkout 干净、没有本地独有的提交时，不再发本机的 HEAD，改发"远端的交付分支"，Hive 自己从远端拉最新的代码。这条路径已经存在。
   - 本机建 run 或 session worktree：起点取 upstream 的最新提交，而不是落后的本地 HEAD。
   - 落地时，人的 checkout 如果只是落后，先快进再落地。

## 1. 实测（2026-12-14）

**一台 SSH 机器上的 Hive 容器**（一次在那台机器上跑完的验证任务结束后，用 ssh 只读查看）：
- 容器以本人的 uid 运行，并挂载了本人的家目录，所以本人家目录下装的构建工具能用。但它不在容器的 PATH 里。
- `/workplace` 属于 root，而且是空的，用不了。验证任务的 agent 把 workspace 建在了家目录下，在那里两个互相依赖的包都构建通过，其中一个跑了 640 个测试。
- 这台机器上没有工具包。目前只有 skill 会随 Brain 带过去，`bin/` 和 `code-host-profiles/` 都没有。
- 磁盘使用率 88%，构建前到过 96%：构建工具的包缓存把它占满了。验证任务的 agent 先清了一部分缓存，才得以继续构建。

**起点落后：**
- 验证任务：Host 派出的一个仓库，起点是本机 checkout 的 HEAD，比它的 upstream 落后 45 个提交。agent 只能自己绕开。
- 本机：session worktree 也从同一个落后的 checkout 开始，第一次构建失败，因为旧代码对不上新数据。改到 upstream 之后通过。

**代码现状：**
- `core/build_workspace._contract_in` 只按 `repo_roots()` 的本机路径匹配 binding（`build_workspace.py:138-147`）。
- `repo_roots()` 只认在本机存在的 `worktree` 路径（`project_agent.py:147-162`）。

## 2. 设计

> r1 → r2：审查对照代码找出 4 个 HIGH，我都核实了。改动是：
> - r1 想把工具包塞进 Brain 包。但 Brain 包把每个文件写成 0644，而且只收 Brain 目录里的东西（`brain_sync.py:395,426,493`），程序带过去也跑不了。改为独立的同步单元（§2.2）。
> - `t-` owner 会被 reconcile 当成不认识的 owner 丢掉（`build_workspace.py:72`）。改为认 `t-`，活着的判断按 Hive 的工单来（§2.3）。
> - base 复跑没有构建目录，失败会被误判为 `pre_existing`，把真正的回归藏起来（`task_checks.py:886-935`）。改为 base 有自己的构建目录；没有构建目录就记成 `base_error`（§2.3）。
> - `--run` 的检查跑在 run worktree 里，用的应该是 run 的构建目录（§2.3）。
> - 在 Hive 上按 origin 找 binding 有歧义（两个 Brain 绑同一个仓库）。改为由 Host 把 contract 写进工作单（§2.1）。
> - 在 `spec` 里做 fetch 太慢，还可能弹出认证。派任务改为发"远端的交付分支"，这条路径本来就有。只在落地时，才按条件快进人的 checkout（§2.4）。

### 2.1 工作单自带 contract

`task_spec._brain_repos` 给每个仓库条目加上 `contract`：binding 的 `delivery_contract`，原样写入。Hive 上的 `ensure_task` 直接用它。

Hive 上的 pipeline run（run worktree）也用工作单里的 contract：run 由任务创建，它的仓库就是任务带去的那些。`_contract_in` 在本机不变，仍按路径匹配。

### 2.2 工具包单独同步到 SSH 机器

- **带什么**：`code-host-profiles/*.yaml`，以及每个 profile 的 `workspace` 命令所指向的程序文件。只带这些。`delivery` 在 Hive 上用不到，因为 SHIP 在 Hive 上是关的。`bin/` 里的其他程序也一概不带。
- **怎么带**：一个独立的同步单元，有自己的 digest 和记录，与 Brain 包分开，推送规则沿用内部工具 skill 那一套：只推给 Host 侧记录为 SSH 机器、并且 `reaches_private` 明确为 true 的 Hive，判断失败一律不推。digest 变了就重推。
- **Hive 怎么装**：
  - 装到 `<Hive app data>/internal`，这是 `toolkit_dir()` 的默认位置。
  - 目录已经存在、但没有 SwarmAI 的标记文件（说明是人自己装的工具包），就不覆盖，并记下原因。
  - 先写一个新目录，再原子地替换一个符号链接，让它指向新目录。
  - 程序文件设为 0755，其他文件 0644。
- **执行时的环境**：在 Hive 上，`build_workspace._exec` 只把最小的环境传给提供者：`PATH`、`HOME`、`LANG`，不带 daemon 自己的变量。
- **说明**：Hive 上的 agent 能改这个目录，而 sweep 会执行里面的程序。两者以同一个用户、在同一个容器里运行，所以不会因此多出任何权限。

### 2.3 Hive 上的检查

- **原生任务**：
  - `task_checks setup` 先于 setup 的第一行，对带 `contract`、并且 origin 命中带 `workspace` 的 profile 的仓库调用 `ensure_task`。owner 是 `t-<work_id>`，worktree 是这个仓库的 clone。
  - 结果写进工单检查目录里的 `build-dirs.json`。
  - setup 行和检查都在 `<构建目录>/<cwd>` 下执行。
- **base 复跑**：`_Base._make` 建好 base clone 后，用 owner `t-<work_id>-b<n>` 调用 ensure；`remove()` 先移除这个 owner 的 workspace，再删 clone。base 拿不到构建目录时，记 `base_error`，不记 `base_exit`。
- **`--run`**：在 run worktree 里跑的检查，用 `build_workspace.run_build_dirs(engine)` 得到的、该 run 的构建目录。
- **拿不到构建目录时**：检查记录新增字段 `no_build_dir`，写明原因。Host 把它显示成一个独立的状态，不和已有的 `not_run`（`swarm_out_results.py:187,312`）混用。
- **收尾**：`OWNER_RE` 改为认 `[rst]-`。`t-` owner 的工单还在（`hive_workspace` 的工单列表），就算活着。工单的工作目录会在任务结束时由 `release` 删除，或者 30 天没变化后由 `records-sweep` 删除。两个 sweep 在 Hive 上都会跑，删掉之后下一轮 reconcile 就会收掉对应的 workspace。

### 2.4 从最新代码开始，但不动人的 checkout

- **派任务**：在 `task_spec._brain_repos` 里，checkout 干净（`dirty == 0`）、HEAD 是它 upstream（`@{u}`，没有就用 `origin/<branch>`）的祖先、并且没有给 `--base` 时，`sha` 发 `None`，与"没有 checkout"时一样，发远端的交付分支。Hive 的镜像本来就会 fetch（`hive_workspace.py:300,313`）。checkout 有本地独有的提交时，仍按现在的做法发 HEAD。
- **本机建 run 或 session worktree**：`run_worktree.create` 和 `session_worktree create` 选起点时，满足同样的条件（干净、没有本地独有的提交、不在 rebase/merge/cherry-pick/revert/bisect 的中途，复用 `run_worktree._STATE_FILES`），就先做一次 `git fetch`（`GIT_TERMINAL_PROMPT=0`，ssh 用 `BatchMode=yes`，带防挂死上限），再取 upstream 的最新提交作为起点。fetch 失败就照旧用 HEAD。人的 checkout 一律不动。
- **落地**：`hive_return` 遇到"只是落后上游"的情况（`_behind_upstream`，`hive_return.py:535`），在同样的条件下先对主 checkout 做一次 `merge --ff-only @{u}`，再落地，不再把它退回给人。run 和 session worktree 的 land 也一样：它们本来就是在主 checkout 里执行 `merge --ff-only`，起点就是 upstream 的提交，所以快进本身就把人的 checkout 带到了最新。

## 3. 不做

- 不在产品里写构建系统的知识。提供者在 Linux 上把 workspace 放在哪里、到哪里找构建工具，都由工具包自己决定。
- 不自动清理构建工具的包缓存。那是人的机器上、人的缓存。磁盘将满，已经由持久化 Hive 设计里的 `disk_full` 阻塞原因来报。
- 不把工具包带给云上的 Hive。内部仓库只在 SSH 机器上跑，这是已经定下的边界。

## 4. 验证

**最终测试集：**
1. 工作单里每个仓库都带 `contract`；Hive 上的 `ensure_task` 用它，不再去查 binding。
2. 工具包同步：
   - 推给 `reaches_private` 为 true 的 SSH 机器时，带上 profile 和 `workspace` 的程序，并且程序可以执行；推给 EC2、Elastic，或者 `reaches_private` 不是 true 时，一律不推。
   - digest 变了就重推。
   - 目标目录是人自己的工具包（没有标记）时，不覆盖。
   - 替换通过符号链接完成，换到一半时，读取方看到的仍是完整的旧版本。
   - Hive 上的提供者只收到最小的环境。
3. `task_checks`：
   - 命中的仓库，ensure 先于 setup；setup 和检查都在构建目录里执行。
   - base 复跑有自己的构建目录，用完删掉；base 拿不到构建目录时记 `base_error`。
   - `--run` 的检查用 run 的构建目录。
   - 拿不到构建目录时记 `no_build_dir`。
   - 工单结束后，reconcile 收掉 `t-` 和 `t-…-b<n>` 的 workspace。
4. 起点：
   - 干净、只是落后的 checkout，派出去的是远端的交付分支；有本地独有提交时，派出去的仍是 HEAD。
   - 本机 run 和 session worktree 的起点是 upstream 的最新提交，人的 checkout 没动；处在 rebase/merge/cherry-pick 中途的 checkout 不受影响；fetch 失败时用 HEAD。
   - `hive_return` 遇到只是落后的 checkout，先快进再落地。
5. 现有的 build_workspace、task_checks、task_spec、brain_sync、hive_return、session_worktree、run_worktree 测试全部保持通过。

每条新测试都要做一次 mutation check。

**真机验证**（第二阶段落地并发版之后）：
- 在 SSH 机器上派一个带两个互相依赖的内部包的任务：它在构建目录里构建，workspace 在任务结束后被清理掉。
- 本机：从一个落后的 checkout 建 session worktree，起点是 upstream 的最新提交，checkout 本身没动。

**审查**：correctness；security（工具包的程序会被带到另一台机器上执行；fetch；落地时的快进）；concurrency（同步替换工具包时有 sweep 正在执行；快进时人恰好在用这个 checkout）。

## 5. 实现时的补充（2026-12-14）

实现时对照代码，发现 r2 有几处没写到，按下面的方式补上：

- **run 从 upstream 起步，落地链路也要认它。** `facts.resolve_base` 原来按"worktree 和主 checkout 分支的 merge-base"找 run 的起点；主 checkout 落后时，这会把 upstream 的提交算进 run 自己的改动。改为：worktree 在分支的 upstream 上分叉得更晚时，以那个分叉点为起点。`run_worktree.sync` 遇到主 checkout 只是落后于起点时什么都不做；`land` 先把主 checkout 快进到起点（`upstream_start.fast_forward`，要求在该分支上、不在任何操作中；未提交的改动由 git 的快进自己保护，写到它们就拒绝），再照常落地。主 checkout 有了 upstream 没有的提交时，`sync` 说明原因并请人先 `git pull --rebase`。
- **session worktree 的 land 不再对已经包含主分支的分支做 rebase。** 否则 upstream 里的 merge 会被拍平；`check_no_revert` 在主分支落后于分支起点时不适用（主分支在起点之后什么都没改）。主分支有了自己的提交、分支又从 upstream 起步时，拒绝并说明，避免把 upstream 的提交复制进主分支。
- **派任务发远端分支的条件**再加两条：upstream 的分支名和本地分支相同，且 upstream 的 remote 就是 binding 的 clone 地址；否则仍发 HEAD。Hive 取的是 `<url>` 上同名的分支，落地时也只认同名分支。
- **工具包同步单元里的 profile 去掉 `delivery` 和 `inplace_markers`。** `delivery` 的程序不带过去，留着会让整份 profile 在 Hive 上加载失败；`inplace_markers` 描述的是人自己机器上的目录布局。`workspace` 命令里指向工具包内文件的参数（比如解释器要运行的脚本）也一起带上，和程序一样设为 0755。
- **检查和 setup 行运行时 `PWD` 设为构建目录本身**（链接路径），等同于 `cd <构建目录>`，构建系统才能从这里往上找到 workspace。
- **`no_build_dir` 不阻止 agent 落地**（和 `not_seen` 一样），但卡片上算作没跑，s_swarm-out 要求在本机构建目录里跑过再落地。
