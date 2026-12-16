---
title: "磁盘只增不减：每个写入方在写的同一步自己限住产出"
created: 2026-12-16
updated: 2026-12-16
status: 待定（r3：r1 是事后清理的补丁，被所有者否了；r2 一次零上下文审查后按原因改完）
related:
  - docs/design/2026-12-14-build-workspace-provider.md
  - docs/design/2026-12-15-build-workspace-reclaim-and-land-on-latest.md
---

# 磁盘只增不减：在写入处限住

## 0. 结论

一台 460 GB 的 Mac 用到了 98%，每小时一次的存储快照（`core/store_backup`）因为空间不够已经停了。占掉空间的是 SwarmAI 自己的三个写入方。它们的共同点是：写的时候不设上限，留下的东西也没有谁负责收回（§1）。

这次不再加清理器，也不做事后对账。每个写入方在写的那一步，就让自己的产出有一个固定的上限（§2）：
1. **工作区仓库**：超过上限的新文件在第一次被加入时，就写进本地的 `.git/info/exclude`。从那以后，git、preserve 门、备份看到的都是同一条规则，它不会再被任何一条暂存路径加进去，也就不会让 add 超时。
2. **Elastic 镜像构建**：推送成功之后，在同一步里删掉这次打在本机的标签。本机不再一次构建多留一份完整镜像。
3. **开发部署**：新的 daemon 启动成功之后，删掉 slot 布局之前留下的 `<版本>/` 目录。

另外定一条通用的审查规则，补进 `.swarmai/review.md`：**写磁盘的代码，必须在写的同一步给自己的产出设一个上限**（一个槽位、固定的标签、一份白名单、一个大小上限），并且有一个测试证明它不会长大。

构建 workspace 的用法也一起改正：从"每个任务新建一个"改为"每个 version set 一个长期的 workspace，按包借用、用完归还"。这部分在工具包的提供者里完成，产品只需要把文档里"删除"的说法改成"归还"（§2.4）。

## 1. 实测（2026-12-16）

| 写入方 | 占用 | 写的时候缺了什么 |
|---|---|---|
| 会话结束时的工作区自动提交（`hooks/auto_commit_hook.py:294`，`git add -A`） | 55.7 GB | 什么文件都加：一个视频作品的中间文件（404 MB 的 mp4、348 MB 的 wav 等，共约 1.3 GB）也在里面，10 秒内加不完；超时后进程被 SIGTERM，git 不会清理写到一半的松散对象临时文件（`tmp_obj_*`）；同一个对象每次会话结束都会重来一遍。日志里写的是"likely index.lock contention"，判断错了。 |
| Host 构建 Elastic 镜像（`hive/agentcore/build_image.sh:88-95`） | 35 GB（Finch 虚拟机的磁盘文件） | 每次构建都打一个唯一的 `<版本>-b<构建号>` 标签，推送之后本机标签没删，所以每次构建都留下一份完整镜像，现在有 15 份、每份约 2.5 GB；虚拟机的磁盘文件只会变大。之后的流程只向 ECR 查询（`host_artifacts._has_tag`，`:405-411`、`:494`），本机副本没有任何用处。 |
| 开发部署（`scripts/daemon-lib.sh:186-197`） | 4.6 GB | 每次部署都会删掉 `active.prev`。没人删的是 slot 布局之前的 `<版本>/` 目录（2.5.1 到 2.6.0，以及它们的 `.prev`）：daemon-lib 需要时会从 `runtime/<current>/` 复制一份，之后再也不删。app 的 `switch_current`（`runtime_deploy.rs:599`）只保留 `active` 和 `previous`。 |

这三处都已经手工清理过了（Mac 的剩余空间从 9.7 GB 回到 107 GB），并且已经确认，按现在的代码，它们还会再长回来。

## 2. 设计

### 2.1 工作区仓库：超大的新文件在第一次加入时就被排除

- 往工作区仓库暂存东西的路径有三条：会话结束的自动提交（`hooks/auto_commit_hook.py:294`）、备份（`core/git_sync_engine.git_add_all`，`:369`，由 `backup_manager.py:482` 调用）、第一次提交（`swarm_workspace_manager.py:1772`）。三条都改为先调用同一个函数 `core/workspace_git.exclude_large_new(ws)`，再做各自的 `git add -A`。
- `exclude_large_new`：
  1. 取未跟踪、未忽略的文件（`git ls-files -o --exclude-standard -z`）；
  2. 把大于 `NEW_FILE_MAX_MB = 20` 的文件逐个写进 `.git/info/exclude`（这是本地规则，不进版本，用户看得到，也可以自己删）；
  3. 每个文件记一行日志，写明路径和大小。

  只看"新文件"：已经跟踪的文件不受影响，修改照常提交（审查 M4：上限只在第一次加入时适用）。jpg、png、pdf、docx 这些交付物都在上限以下，照常进入版本（审查 H3）。
- 单个文件都在上限以下，加起来也可能很大（2026-12-16 实测：一个视频作品的 build 目录里有 52 个分镜片段和音轨，每个 5 到 20 MB，合计 335 MB）。所以一次暂存要加进去的新文件，合计最多 `NEW_PASS_MAX_MB = 50`；超过时，从最大的开始写进 exclude 的第二个标记块，直到剩下的不超过这个量。这些行只要文件还在就一直保留，不论大小，下一次暂存也不会再加。小文件（文档、图片）留在里面。
- 写进 exclude 之后，git status、preserve 门（`core/preserve.py:378`，`--exclude-standard`）和备份都看不到它们，"没有改动"的判断也重新成立（审查 H2）。
- 有了这一步，add 永远不会去压缩几百 MB 的文件，10 秒的超时只剩防挂死这一个用途。超时日志写明是哪一条命令，不再猜测是锁冲突。
- 工作区 `.gitignore` 里临时加的媒体规则（2026-12-16）删掉，之后由这个函数负责。

### 2.2 Elastic 镜像：推送成功就删掉这次打在本机的标签

- `build_image.sh --push` 推送成功之后，在同一个脚本里 `rmi` 这次打的三个标签：本机标签、`<版本>`、`<版本>-b<构建号>`。推送失败时保留，方便重试。删除失败只记日志，不影响这次构建的结果。
- 构建缓存不动：它让下一次构建可以复用 dnf 和 pip 的层，不必冷启动（审查 M5）。它也属于容器工具自己的回收范围；用 docker 时，那还是别的项目共用的缓存。
- 跑的是 Hive 包里带的那份脚本（`host_artifacts.py:455-464`），所以这个修改从第一个新构建的包开始生效。

### 2.3 开发部署：新 daemon 启动成功后，删掉 slot 之前的版本目录

- `daemon-lib.sh` 在重启之后、新 daemon 确认从 `runtime/active/` 运行时，删除 `runtime/` 下所有形如 `<x.y.z>` 和 `<x.y.z>.prev` 的目录。在 slot 布局下，这些目录不再有任何读取方：macOS 上回滚用的是 `previous/` 目录。
- 不在写完 `current` 时就删：那时旧的 daemon 可能还在从 `runtime/<current>/` 运行（审查 M6；`runtime_deploy.rs:47` 也提醒过这一点）。

### 2.4 构建 workspace：长期存在，按包借用（工具包；产品只改说法）

- 提供者给每台机器、每个 version set（以及是否 sandbox）维护长期的 workspace，像人一样用：依赖、环境和构建产物都留着，下一次构建是增量的。
- **按包借用，而不是独占整个 workspace**：workspace 里记录每个包借给了哪个 owner。
  - 一个 owner 借到的，是这样一个 workspace：它要的包，都没有被别的 owner 占着。
  - 只有两个 owner 同时要同一个包时，才会用到第二个 workspace。比如 Hive 任务 `t-<id>` 和它的 base 复跑 `t-<id>-b<n>` 同时在跑。
  - 每个 version set 最多 4 个 workspace，再多就返回 `reason`，写明忙。

  session worktree 这类长期存在的 owner，只占自己的那几个包，不会把整个池子占满（审查 M7）。
- **借出**：
  - workspace 上没有任何人在借时，先 `ws sync --md`；有人在借时不 sync，避免在别人的 run 中途换掉 version set。
  - 然后把 `src/<包>` 指向这个 owner 的 worktree，并登记这个包。
  - 同一个 owner 再次借出时，只补上缺的包，不再 sync。
- **归还（`remove`）**：先摘掉这个 owner 的链接，再取消这些包的登记（`ws remove -p`，在链接摘掉之后做，实测不会碰到 worktree），最后从记录里删掉这个 owner。workspace 和构建产物都保留。
- **`list`**：返回此刻借着包的 owner。产品的 reconcile（`build_workspace.py:744-770`）照样按"owner 不在了就 remove"来做，语义不变，只把文档里的"删除"改成"归还"。
- **有上限**：一个 workspace 没人借、并且 14 天没被借过，就在下一次 `prepare` 时被删掉（审查 L8）。旧布局中按 owner 命名的 workspace，`remove` 照旧直接删除。

### 2.5 Hive 任务的临时文件放进工作单（2026-12-16 追加，真机发现）

- SSH 机器上的 Hive 容器跨任务一直存在，任务的临时文件写在容器的 `/tmp` 里，没有任何东西负责删除：pytest 的 base temp（被超时杀掉的进程留下的，pytest 自己也不会再收）、agent 的草稿目录。实测 `/tmp` 涨到了 6.6 GB，其中 pytest 占 5.5 GB。
- 工作单 session 的环境（`hive_workspace.task_session_env`）加上 `TMPDIR=<工作单目录>/tmp`，session 启动的每个进程都会继承它。这个目录在工作单目录里，`release` 删除工作单时会一起删掉。上限就是工作单本身的生命周期。

## 3. 不做

- 不建存储登记表，不做统一的清理器，也不做事后对账。上限放在写入处。
- 不把视频的中间文件搬出工作区：它们是作品目录里的工作文件，只要不进 git 就不成问题（§2.1）。
- 不清理构建缓存（§2.2），也不做文件类型白名单（§2.1）。
- 不动人自己的工具和缓存（toolbox 的旧版本、uv 缓存等）。

## 4. 验证

**最终测试集**（每条都做一次 mutation check）：
1. 工作区仓库：一个 50 MB 的未跟踪 mp4 被写进 `info/exclude`，三条暂存路径都不加它，并记一次日志；一个 2 MB 的 png、一个小 md 照常加入；一个已经跟踪、修改后变成 30 MB 的文件照常提交；写进 exclude 之后，preserve 门统计的未跟踪字节数里不再有它。
2. 镜像：用一个假的容器工具验证：推送成功后三个标签被删除；推送失败时保留；删除失败时构建仍然成功；不执行任何 prune。
3. 部署：daemon 从 `active/` 运行之后，`<x.y.z>` 和 `<x.y.z>.prev` 被删除；`active/`、`previous/`、`active.prev`、`current` 保留；daemon 还在从 `<current>/` 运行时一个都不删。
4. 现有的 auto_commit、backup、swarm_workspace_manager、preserve、host_artifacts、daemon-lib 测试保持全绿。

**真机**：
- Mac：会话结束后，自动提交在 1 秒内完成，`.git` 里不新增 `tmp_obj_*`。
- 下一次 Host 构建之后，Finch 里只剩一个 `swarmai-hive` 镜像。
- cloud desktop（§2.4，工具包）：同一个 version set 连续借出两次，第二次构建明显更快；归还之后 workspace 还在，登记的包正好是借出的包；两个 owner 借不同的包，用的是同一个 workspace。

**审查**：correctness；security（暂存范围、删除镜像）；concurrency（两个会话同时自动提交；同一个 workspace 被两个 owner 借用）。
