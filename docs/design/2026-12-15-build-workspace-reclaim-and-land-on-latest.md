---
title: "构建 workspace 第三阶段：磁盘自动回收，以及落地前在最新代码上重新构建"
created: 2026-12-15
updated: 2026-12-15
status: 已定（r2；所有者 2026-12-15：§6 两点都按建议，1 选 A，2 接受）
related:
  - docs/design/2026-12-14-build-workspace-provider.md
  - docs/design/2026-12-14-build-workspace-on-ssh-hives.md
---

# 构建 workspace 第三阶段

## 0. 结论

第二阶段在 SSH 机器 Hive 上实测之后，还剩两个缺口。

1. **构建缓存把磁盘撑满，没人来清。** 构建工具的包缓存是所有构建 workspace 共用的，每次构建都会往里加。SSH 机器剩余空间低于 `MIN_FREE_GB` 后就不再接任务。产品只清得掉它自己的部分（Hive 的镜像和 docker 构建缓存），清不到包缓存。
   - 改法：code-host profile 的 `workspace` 增加一条可选的 `reclaim` 命令。产品在下面两个时机调用它：每轮 sweep 一次；Host 发现 SSH 机器磁盘不够时，再立即调一次。清什么、怎么清，由提供者自己决定，产品不解读任何构建系统的概念。
2. **构建过的代码，和最后交付出去的代码不是同一份。** 检查是在任务起点上构建的。等到落地时，上游往往已经往前走了：落地只把人的 checkout 快进到任务的起点，SHIP 再把提交 rebase 到 `origin` 上发出去，这次 rebase 之后没有任何构建。
   - 改法：本机的 pipeline run 落地时，以上游的最新提交为准（fetch 一次，之后这个 run 的各次落地尝试都钉在这个提交上）。上游的新提交碰到了 run 自己的文件时，已有的 LG-1 会要求在 rebase 之后的代码树上重新跑检查，构建也就随之重跑。
   - 上游的新提交没碰 run 的文件时，按已有的决定 E2，旧的 TEST 报告继续有效，不会重新构建（§2.2、§6.1）。
   - Hive 上的原生任务不在 Hive 上追上游（§2.3），由 SHIP 的交付记录写明"交付的 base 比构建时新"，并依靠代码托管方服务端的构建来拦（§2.4）。

## 1. 实测（2026-12-15）

**磁盘**（一台用作 SSH 机器 Hive 的 79 GB 机器）：
- 剩余空间只有 3 到 4 GB，低于 `MIN_FREE_GB = 5`（`hive/ssh_provisioner.py:404`），于是机器显示 `disk_full`，不接任务。
- 构建工具的包缓存占 6.8 GB，SwarmAI 自己（Hive 目录加镜像）约 3.6 GB，其余都是人自己的工具和缓存。
- 用构建工具自带的清理命令清一次，包缓存降到 244 MB，剩余空间回到 11 GB。默认保留 5 小时内用过的包。下一次健康检查（`HEALTH_RETRY_S = 60`，`core/carriers/ssh.py:791`）时，机器就解除了 `disk_full`。
- 现在 `disk_full` 提示的修法是"升级 Hive 会清构建缓存"（`core/carriers/ssh.py:839`）。这里说的是 docker 的构建缓存，对上面这种情况几乎没有用。按 Hive、docker 构建缓存、其他文件三部分说明磁盘占用的文字已经有了（`ssh.py:842-844`）。

**上游移动的频率**：一个团队的四个包，最近 14 天在 `origin` 主分支上分别有 80、16、50、119 个提交，相当于每个包每天 1 到 8 个。一个跑一两个小时的 run，从开始到落地，上游很可能已经变了。

**代码现状**：
- `ProfileWorkspace` 只有 `prepare`、`list`、`remove` 三个字段，并且是 `extra="forbid"`（`core/code_host_profiles.py:139-152`）。`lines()` 只列出这三条，`_programs()` 和工具包同步都是按 `lines()` 收集的。
- 落地前，`engine._sync_moved_bases`（`core/run_protocol/engine.py:4184`）以"run 的起点"对比"主 checkout 的 HEAD"。主 checkout 落后于起点时，`run_worktree.sync` 直接返回 `noop`、`main_behind`（`core/run_worktree.py:795-798`），`land` 再把主 checkout 快进到起点（`core/run_worktree.py:1133-1150`）。整个过程中没有任何一步去看上游此刻的状态。
- 落地前 sync 移动过的代码树，LG-1 只在一种情况下要求重新提交 TEST 报告：主 checkout 的新提交碰到了 run 自己的文件。没碰的话，旧报告继续有效（`_carried_test_trees`，`engine.py:4315-4323`、`:4445-4449`）。（2026-12-31 起改为：run 的改动还是同一个改动，报告就继续有效，两边改了同一个文件不算，见 2026-11-01-pipeline-delivery-friction E2。）这是有意的决定（设计 2026-11-01-pipeline-delivery-friction E2：DELIVER 要顺畅）。因为主 checkout 落后，被移动的次数还会计入 `BASE_MOVED_CAP = 10`（`run_protocol/lifecycle.py:46`）。
- sync 的目标是主 checkout 的本地分支，"主 checkout 落后"这个判断也是在 `sync` 里面做的（`run_worktree.py:789-798`），而不是在 `_sync_moved_bases` 里。Hive 上永远不 fetch（`upstream_start.start_point`，`upstream_start.py:203`），Hive 的 agent 也不做 clone、fetch 或 checkout（`hive_workspace.py:10-12`）。
- Hive 上的原生任务：检查在 clone 里跑（`scripts/task_checks.py`）。Host 落地时只把人的 checkout 追到任务的起点（`core/hive_return.py:556 _catch_up`），不会重新跑检查。
- SHIP 交付时，会在一个临时 worktree 里把落地的提交 rebase 到 `origin/<b>` 上，再调交付命令（`core/ship_engine.py:144-150`）。这里没有构建，第一阶段（§5）已经定了这一点：DELIVER 要保持顺畅。

## 2. 设计

### 2.1 `reclaim`：回收构建工具的磁盘

**契约**
```yaml
workspace:
  prepare: "bin/ws-provider prepare"
  list:    "bin/ws-provider list"
  remove:  "bin/ws-provider remove"
  reclaim: "bin/ws-provider reclaim"     # 可选
```
- stdin 传入 JSON `{"min_free_gb": N}`。提供者自己检查它管的磁盘（构建 workspace 的根目录，以及构建工具缓存所在的盘），剩余空间不低于 N 时什么都不做。
- stdout 返回 JSON `{"free_gb_before": x, "free_gb_after": y}`，两个值都是非负数。输出不是合法 JSON、数值不合法、或者退出码不为 0，都算失败。失败只记日志，不报 Needs You。磁盘不够这件事本身已经由 `disk_full` 报出来了。
- **只能删可以再生成的东西**：构建工具的包缓存、构建产物，以及已经没有 owner 的构建 workspace（这部分本来就由 `reconcile` 负责）。人的源码、人自己的 workspace、人的工具目录，一律不碰。这一条写进契约，由提供者遵守。产品没法替提供者验证这一点，因为 profile 和工具包本来就是本人自己的代码，交付命令一直也是这样执行的。
- 带一个防挂死的上限 900 秒（和 `prepare` 一样）：清理本身会结束，这个上限不会截断真正的工作。
- **先后约束**：和第一阶段的 `workspace` 一样，旧版产品读到不认识的 `reclaim`，会把整份 profile 拒掉。所以要先发这一版产品，工具包之后才能写 `reclaim`。
- `lines()` 把 `reclaim` 也列进去，这样 `_programs()` 的变化检测和工具包同步都会带上它。

**产品什么时候调**
1. **每轮 sweep**（`jobs/handlers/worktree_sweep.py`），排在 `reconcile` 之后，不持有任何锁。本机 daemon 和每个 Hive 都跑这一步。`N = RECLAIM_TARGET_GB = 2 × MIN_FREE_GB`（10 GB）。目标定得比"不接任务"的下限高，这样一次回收之后不会马上又跌回下限。
   - 提供者只在剩余空间低于 N 时清，并且只清到 N 为止（按最久没用的先删，最近用过的保留），所以平时缓存是热的，不会每轮都清空。
2. **SSH 机器显示 `disk_full` 时**，Host 立即请那台机器的 Hive 回收一次。新增一个 Hive 操作 `hive.serve.reclaim`，只有 Host 能调用，照已有的 `hive.serve.toolkit_state`（`swarm_out_ops.py:269`）的样子做。每台机器每 30 分钟最多请一次，用计数器限住，不是超时。回收之后，下一次健康检查（60 秒内）自然会看到新的剩余空间。
   - 这样，一台机器被占满后，几分钟内就能恢复接任务，不用等下一轮 sweep，也不用人去清。

**提示文字**：`disk_full` 已有的占用说明后面，补一句最后一次回收释放了多少空间。回收之后仍然不够时，人看得出剩下的是"其他文件"，比如他自己的工具目录。

### 2.2 本机 pipeline run：落地时以最新的上游为准

- `run_worktree.sync` 增加一个参数 `onto`，用来指定 rebase 的目标。不给的话，照旧以主 checkout 的本地分支为目标。
- `_sync_moved_bases` 在一个 run 第一次准备落地时，满足下面的条件就 fetch 一次上游，并把这个上游提交记进 run 的状态，作为这个 run 之后每次落地尝试的 `onto`：
  - 主 checkout 满足 `upstream_start` 已有的条件（在它的分支上、不在任何操作中，即 `follow_refusal`）；
  - 主 checkout 只是落后于它的上游（`behind_only`）；
  - fetch 成功了（`GIT_TERMINAL_PROMPT=0`，ssh 用 `BatchMode=yes`，`FETCH_TIMEOUT_S` 防挂死）；
  - 不在 Hive 上：Hive 的上游是它的镜像，只在准备工作单时更新，而且 Hive 从不替工作单做 fetch。
- 之后的各次落地尝试不再 fetch，都钉在记下的这个提交上。这样上游一直在动，也不会让 run 一轮接一轮地重新 rebase，把 `BASE_MOVED_CAP` 用完。
- rebase 之后：
  - 上游的新提交碰到了 run 自己的文件时，LG-1 照现有规则要求在新代码树上重跑检查，构建目录里的构建也就重跑。
  - 没碰的话，旧报告按 E2 继续有效，交付的代码在本地没构建过（§6.1）。
- `land` 已经会把主 checkout 快进到 run 的起点，所以人的 checkout 只在落地时才动，并且只是快进。
- fetch 失败、主 checkout 有上游没有的提交、或者不满足条件时，照现在的做法以主 checkout 的 HEAD 为准，并在 `next` 里说明原因。rebase 冲突时走已有的 `merge_conflict` 路径。
- 实现时要先核对：在已有的"主 checkout 落后"路径上，LG-4 的 `landing_bases` 和 `run_bases`（`checks.py:653-663`）是怎么对上的；新的 `onto` 也要按同一个规则对上。

### 2.5 本机原生改动（session worktree）：落地时同样以最新的上游为准（所有者 2026-12-15 追加）

本机的原生改动是最常用的一条路径，规则和 §2.2 一致，但不设关口：
- `session_worktree land` 在检查完没有未提交改动之后，调用 `upstream_start.landing_point`：fetch 一次，判断能不能用上游的最新提交。条件和 §2.2 相同：
  - 主 checkout 在它的分支上，不在任何操作中；
  - 主 checkout 只是落后，没有上游没有的提交；
  - fetch 成功；
  - 不在 Hive 上。
- 能用时，rebase 的目标就是上游的最新提交，而不是落后的本地 main。分支已经包含这个提交时，不做 rebase。之后 `merge --ff-only` 一步就把人的 checkout 快进到落地后的提交。revert 检查用这个目标。"main 在落地过程中被移动过"的检查，比的是开始时记下的本地 main，而不是这个目标。
- 不能用时，行为和现在一样，输出里写明原因（`upstream`）。
- **重新构建的提示**（不拦截）：rebase 带进来的上游提交如果改到了这次改动自己的文件，并且这个 session worktree 有构建目录，`land` 的输出里就写明这些文件和构建目录，并说明"SHIP 发 CR 之前，在这里重新构建"。没有改到，就按 E2 不要求。
- 冲突时照现在的做法中止 rebase，说明冲突的文件，main 不动。

测试（每条都做 mutation check）：
- 上游改的是别的文件：落地到上游的最新提交之上，人的 checkout 停在落地后的提交，没有重建提示。
- 上游改了这次改动的文件、但没有冲突，并且有构建目录：有重建提示，列出那些文件。
- 下面这些情况，行为和现在一样，并写明原因：fetch 失败；main 有自己的提交；在 Hive 上。
- 冲突：main 不动，worktree 回到原样。
- 现有的 session_worktree 测试全绿。

### 2.3 Hive 原生任务：这一版不追上游

r1 让 `task_checks run` 在 clone 都已提交干净时自己 fetch 并 rebase。审查对照代码，否定了这个做法：
- 回来的 bundle 是"工作单的 base 到 HEAD"（`hive_bundle.py:97`），rebase 之后会把上游别人的提交也带回来。Host 的 `_catch_up` 按 bundle 的前置提交工作（`hive_return.py:556-587`、`:955-961`），会把这些提交当成任务自己的改动，用 Host 的名义落地。
- Hive 的 agent 不做 fetch（`hive_workspace.py:10-12`），镜像也只在准备工作单时更新。
- 检查的复用、`not_affected` 和 base 复跑，用的都是工作单的 base（`task_checks.py:62-68`、`:345`）。

所以 Hive 原生任务这一版只靠 §2.4 记录下来，由服务端构建来拦。

### 2.4 SHIP：剩下的窗口

SHIP 的 rebase 仍然不重新构建，交给代码托管方的服务端构建去拦。三种情况会落到这里：本机 run 落地之后上游又前进了（通常只有几分钟）；按 E2 带过来的旧报告；Hive 原生任务（§2.3）。交付记录里多记一项 `rebased_past_build: true/false`，表示交付时的 base 是否比最后一次检查用的 base 新。只记录，不拦截。

## 3. 不做

- 产品里不写任何构建系统的知识，清什么由提供者决定。
- 不清人的工具目录，也不清 docker 里不属于 Hive 的镜像。
- 不在 SHIP 上加构建关口。
- 原生 session worktree 不加自动重建。原生工作由 agent 自己负责验证，`land` 的输出里加一句"上游在你构建之后又前进了 N 个提交"作为提示。

## 4. 验证

**最终测试集**（提供者用假的程序，git 用临时仓库）：
1. profile：带 `reclaim` 的能加载；不带的照常加载；`lines()` 和 `_programs()` 都包括 `reclaim`；工具包同步会带上 `reclaim` 指向的程序。
2. `reclaim`：sweep 以 `min_free_gb = 10` 调用它，并且排在 `reconcile` 之后；输出不合法、退出码不为 0、超过上限时，都只记日志，sweep 照常继续。
3. SSH 机器第一次被判 `disk_full` 时，Host 调一次 `hive.serve.reclaim`，30 分钟内不再调；这个操作只接受 Host 的调用。
4. §2.2：主 checkout 只是落后、fetch 成功时，worktree 被 rebase 到 fetch 到的提交上；上游的新提交碰到 run 的文件时，LG-1 要求新的 TEST 报告，没碰时报告按 E2 继续有效；之后的落地尝试不再 fetch；落地后人的 checkout 停在这个提交上；fetch 失败、主 checkout 有自己的提交、处于某个操作中、或者在 Hive 上时，行为和现在一样，`next` 写明原因；rebase 冲突时走 `merge_conflict`。
5. §2.4：交付记录在 base 被 rebase 过时记 `rebased_past_build: true`，没有时记 false。
6. 现有的 build_workspace、run_worktree、engine 落地、ship_engine 测试保持全绿。

每条新测试都要做一次 mutation check。

**真机**：在 SSH 机器 Hive 上，盘被占满后几分钟内能恢复接任务；一个 run 落地前上游前进了，会在新代码上重新构建，然后才落地和发 CR。

**审查**：correctness；security（自动删除磁盘内容、fetch、在人的 checkout 上快进）；concurrency（回收和正在进行的构建同时发生；落地和人在用这个 checkout 同时发生）。

## 5. 执行

- **产品**：一个 pipeline run，§2.1、§2.2、§2.4 是它的三个任务。Elastic Workers 恢复后派到那里，否则派到 EC2 Hive。
- **工具包**：`reclaim` 的实现在产品发版之后再写进 profile（§2.1 的先后约束）。

## 6. 已定（所有者 2026-12-15，两点都按建议）

> 下面保留当时的问题原文。

1. **E2 和"rebase 之后重新构建"冲突。** E2 规定：上游的新提交没碰 run 的文件时，旧的 TEST 报告继续有效。可是对用构建系统的包来说，别处的接口一改，合起来的代码就可能编不过。
   - A（建议）：保留 E2。重叠时重建，不重叠时交给服务端构建去拦，交付记录里写明。DELIVER 保持顺畅，代价是偶尔一次 CR 要改一轮。
   - B：用构建 workspace 的仓库不适用 E2，只要 rebase 过就重跑检查。交付出去的都是本地构建过的代码，代价是上游一动，就多一轮构建（Java 包一次要几分钟）。
2. **Hive 原生任务不在 Hive 上追上游（§2.3）**，是否接受这一版只记录。要追的话，需要由 Hive 的 daemon 先更新镜像，再由 Host 重新生成任务的 base，那是另一份设计。
