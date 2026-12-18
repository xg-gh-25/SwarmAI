---
title: "构建 workspace 的第二阶段：SSH 机器 Hive 上的 run 和任务，以及从最新代码开始"
created: 2026-12-14
updated: 2026-12-18
status: 已实现（r2；实现时的补充见 §5；Hive 任务 clone 的位置见 §6）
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

- **带什么**：`code-host-profiles/*.yaml`，以及每个 profile 的 `workspace` 命令所指向的程序文件。只带这些。`delivery` 在 Hive 上用不到，因为 SHIP 在 Hive 上是关的。`bin/` 里的其他程序也一概不带。（2026-12-18 起范围扩大：整个工具包都同步，profile 连同 `delivery` 一起带，SHIP 在这样的 Hive 上按 Host 同步过来的授权交付，见 `docs/design/2026-12-18-ssh-hive-parity.md` G3、G5。）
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
- **工具包同步单元里的 profile 去掉 `delivery` 和 `inplace_markers`。**（2026-12-18 起只去掉 `inplace_markers`：`delivery` 的程序随整个工具包一起过去，见 `docs/design/2026-12-18-ssh-hive-parity.md` G3。） `delivery` 的程序不带过去，留着会让整份 profile 在 Hive 上加载失败；`inplace_markers` 描述的是人自己机器上的目录布局。`workspace` 命令里指向工具包内文件的参数（比如解释器要运行的脚本）也一起带上，和程序一样设为 0755。
- **检查和 setup 行运行时 `PWD` 设为构建目录本身**（链接路径），等同于 `cd <构建目录>`，构建系统才能从这里往上找到 workspace。
- **`no_build_dir` 不阻止 agent 落地**（和 `not_seen` 一样），但卡片上算作没跑，s_swarm-out 要求在本机构建目录里跑过再落地。

## 6. Hive 任务 clone 的真实路径不再在隐藏目录下（2026-12-15）

### 6.1 问题

- Hive 上，一个任务的每个仓库 clone 在 `<SwarmWS>/Hive/work/<work_id>/repos/<name>`。Hive 的 SwarmWS 在它的 app data 里，而 app data 是隐藏目录（SSH 机器 Hive：`~/.swarmai-hive/data/SwarmWS`；EC2 和 Elastic：`~/.swarm-ai/SwarmWS`）。
- pyrefly 按真实路径判断：真实路径上有一级隐藏目录的 git 仓库，它一个文件都不查。
- 实测（2026-12-15，SSH 机器 Hive，一个带两个包的原生任务）：两个 clone 都拿到了构建目录（链接到 clone），依赖构建成功，第二个包的 640 个测试通过，类型检查却报 `No Python files matched patterns …/.swarmai-hive/data/SwarmWS/Hive/work/so_…/repos/<pkg>/**/*.py*`。
- 同一个包复制到 `/tmp/x` 能正常检查；放到 `/tmp/.hidden/repo` 就匹配不到文件。经由链接路径构建也没用。
- 原因：`2026-12-14-build-workspace-provider.md` §4.2 把 run 和 session worktree 移到了 `worktree_base` 下，Hive 任务的 clone 没有一起移。

### 6.2 方案取舍（对照代码读后）

| 方案 | 结论 |
|---|---|
| **A1（采用）**：每个工作单一个链接。`Hive/work/<work_id>` 是指向 `<worktree base>/hive-work/<work_id>` 的符号链接，那个目录里放 `repos/<name>`（clone）、`checks/`（记录、日志、task_checks 的 base clone）和 `build-dirs.json` | 一个工作单的所有文件都在同一个不隐藏的目录下；读取方只需认一种链接 |
| A2：每个仓库一个链接，`repos/<name>` 指向 worktree base 下的 clone | 否。task_checks 的 base clone 建在 `checks/base-*/<name>`，它会留在隐藏路径下。改动有真实错误时，检查在 clone 上失败；在 base 上又因为隐藏路径而失败，退出码相同，于是被判成 `pre_existing`，回归就藏起来了。要把 base clone 也挪走，就得有第二个物理位置，每个工作单还要校验 N 个链接 |
| A3：`Hive/work/<id>/repos` 整个放在一个链接后面 | 否。base clone 的问题和 A2 一样（`checks/` 仍是隐藏的），读取方要做的事和 A1 一样多，只是低了一层 |
| A4：把整个 `Hive/work` 放到一个链接后面，或者把 Hive 的 SwarmWS 移出 app data | 否。`Hive/work` 是一个真实目录，里面有旧布局下还活着的工作单，而活着的工作单不能迁移，所以这个链接要等所有旧工作单都释放（最长 30 天）才能生效。移动 SwarmWS 会移动现有 Hive 的所有 Brain、会话记录和交付物，还会改变 Host 和 Hive 之间交换的东西 |
| A5：物理根目录取 run 根目录的 base（`<run base>/hive-work`），不另设指针 | 否。实测：一台 Elastic Hive 上 run 根目录的指针还没切换（app data 里还有旧的 run worktree），clone 会继续留在隐藏目录下。以后 run base 一切换，根目录就会在活着的工作单底下被换掉 |

### 6.3 设计

- **物理根目录**：`core/worktree_base` 新增第三个根目录 `hive-work`（`HIVE_DIR`），有自己的指针 `<app data>/hive-work-base`，`hive_root()` 读它。
  - 规则和另外两个根目录完全一样：绝对路径；没有任何一级隐藏目录；不在 git 仓库、SwarmWS 或 app data 里；根目录不能有 SwarmAI 标记以外的东西；使用时路径上不能有链接。每次读指针都按这些规则校验。
  - 只在 daemon 启动时切换，而且只在 Hive 上（`SWARMAI_MODE=hive`）。只有 Hive 会准备工作单，所以桌面上不建这个目录，也不写这个指针。
  - 当前根目录里还有 `so_*` 目录时，指针不动，等它们都收掉再切换。
  - 没有回退位置：指针不存在、被拒，或者路径上有链接，`hive_root()` 就是 None，工作单照旧建在 workspace 里。回退到 app data 下的 `hive-work` 也同样是隐藏的。
  - 生效的根目录加进 `prompt_builder.worktree_roots()`，于是它也在 `additional_dirs()` 和 `owner_allowed_directories()` 里。
- **准备**：根目录生效时，`prepare` 建 `<root>/<work_id>/repos`，在 workspace 里放链接 `Hive/work/<work_id>`。
  - clone 仍在 daemon 的 staging 目录里建好再搬过去，搬完再核对一次。
  - 跨文件系统时 `os.rename` 报 EXDEV，就改为复制并保留链接，然后删掉 staging。
  - 工作单的 `dir`、任务文本、turn 记录、bundle 的 key、Host 一侧都不变，仍是 `Hive/work/<work_id>/repos/<name>`。
- **唯一的判定点**：`core/hive_workspace` 的 `order_dir` / `work_path` / `wire_rel`。
  - 只认一种链接：它的文本等于工作单文件里记下的 `home`，也就是 `prepare` 建目录的位置（这个值只存在 Hive 自己的工作单文件里，不回给 Host）。
  - 目标还要满足：名为 `<base>/hive-work/<work_id>`，解析到它自己，而且它的 base 能通过 `worktree_base.refusal` 对这个根目录的检查（包括根目录里有 SwarmAI 的标记）。
  - 判定不看当前的指针。指针是 session 能写的文件，审查指出：如果按当前指针判定，改一下指针就会让所有活着的工作单一下子读不到。
  - `Hive/work/<work_id>` 是真实目录，路径上也没有链接，就是旧布局。
  - 其他情况都当作没有工作单目录：链接被 agent 改指向别处，或者它下面还有链接。任何读取方都不跟随这样的链接。
  - `work_path` 返回真实路径，进程、git 和构建提供者看到的都是它。`checks_dir` 仍用链接路径，这样记录下的日志路径保持相对 workspace 的形式。
- **读取方**：下面这些都改为经过上面三个函数：
  - `order_for_repo` 和 `contract_of_clone`：既认链接路径，也认真实路径。
  - `task_repos._one`：在工作单真实的 `repos` 目录里核对，路径不对就是 `ERR_OUTSIDE`。
  - `hive_bundle.make`。
  - `code_intel.local_roots.hive_task_clones`。
  - `latest_worktree`、`_last_change`、`task_session_env`、`checks_record`、`base_clone`。
  - `scripts/task_checks`：`_dir`、`_setup_roots`、`_task_repos`、`_checks_dir`（工作单目录不是 Hive 建的就拒绝）、`_Base._make`（base clone 因此也不在隐藏目录下）、`_run_roots`、`_is_run_worktree`、`_link_into_runs`、`_trees`、`_not_affected`。
  - `build_workspace._task_entries`：把 clone 的真实路径交给提供者，构建目录也按真实路径校验。
  - worktree 写入关口不用改：它按真实路径找 run 的主 checkout，而那个主 checkout 正是 clone 的真实路径。
- **收尾**：`release` 和 `sweep`（records-sweep 任务）的删除顺序如下：
  1. 删工作单记下的 `home`（要满足上面的条件），以及当前根目录下的 `<root>/<work_id>`，从不经由链接。当前根目录里这一项本身是链接时，删掉链接本身。工作单的链接指向哪里，从不跟随。
  2. 删链接本身，不跟随它（旧布局则删 workspace 里的真实目录）。
  3. 删 Outputs 和工作单文件。
  - 先删物理目录，所以中途停下只会留下一个指向空处的链接，下次 `release` 会把它删掉。
  - 只剩物理目录时，`release` 也认这个工作单。
  - 记下的 `home` 删不掉时，工作单文件保留，下次 `release` 或 `sweep` 再试。
  - 指针中途被改了，或者被拒，已有的工作单照样按它记下的 `home` 读取、检查、释放。
  - `sweep` 还会删 hive-work 根目录里没有工作单文件、30 天没变化的目录（`prepare` 中途被杀留下的）。否则这个根目录永远切换不了。
- **旧布局**：根目录生效以前准备好的工作单，`Hive/work/<id>` 仍是真实目录，一直这样用到释放，不做迁移。根目录生效之后准备的工作单和它并存。

### 6.4 测试

- 新增的测试在 `backend/tests/test_hive_work_root.py`，app data 和 workspace 都放在隐藏目录下：
  1. 新工作单的 clone、检查目录和 base clone，真实路径都没有隐藏目录，名字仍是 wire 名字。跨文件系统时复制过去。
  2. 指针只在 Hive 上切换；根目录里有工作单时等待；不在 Hive 上时什么都不建。
  3. 没有根目录时（没有指针、指针被拒、base 经由链接），工作单建在 workspace 里。
  4. 根目录在 agent 可以访问的目录里。
  5. 读取方经由 wire 名字和真实路径都能读到：order_for_repo、contract_of_clone、repo_facts、bundle、latest_worktree、local_roots、会话环境、检查记录、写入关口。
  6. 被改指向的链接、它下面的链接都不跟随，`release` 也不跟随。
  7. `release` 和 records-sweep 会删掉链接和物理目录，也删孤儿目录、指向空处的链接、只剩物理目录的工作单。
  8. 旧布局的工作单仍能加载、检查、生成 bundle、释放。
  9. task_checks 的 setup、检查、base 复跑、复用、`not_affected`、`--run` 都在没有隐藏目录的真实路径下进行。
  10. 提供者拿到的是 clone 和 base clone 的真实路径，构建目录按它校验。
  11. 工作单活着的时候指针被改（改成另一个有效的 base，或者被拒），它照样能读取、检查、释放；`home` 删不掉时工作单保留。
  - 第 6 条还覆盖：链接指向一个外形相同、但不是记下的 `home` 的目录；工作单文件里的 `home` 被改成没有标记的、在隐藏目录下的或者随便哪个目录时，都不认，`release` 也不删。
- 每处修复都做了 mutation check（撤掉修复后对应测试必须变红），共 43 处。
- 现有的 hive_workspace、task_repos、task_checks、build_workspace、swarm_out_settle、worktree_base 测试全部通过。
