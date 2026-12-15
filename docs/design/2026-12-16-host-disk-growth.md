---
title: "Host 磁盘被 SwarmAI 自己撑满：三个只增不减的机制"
created: 2026-12-16
updated: 2026-12-16
status: 待实现（bugfix；根因已在一台用了两个月的 Mac 上实测）
related:
  - docs/design/2026-12-15-build-workspace-reclaim-and-land-on-latest.md
---

# Host 磁盘被 SwarmAI 自己撑满

## 0. 结论

一台 460 GB 的 Mac 占用到了 98%，只剩 9.7 GB。每小时一次的存储快照（`core/store_backup`）因为空间不够，已经停了：它要求至少留 24 GB 空闲。

按 SwarmAI 自己的三个机制清理之后，剩余空间回到 107 GB。这三个机制都只增不减，没有任何东西回收：

| 机制 | 占用 | 怎么长出来的 |
|---|---|---|
| 会话结束时的工作区自动提交 | 55.7 GB | `git add -A` 想把几个大视频文件加进工作区仓库，10 秒超时被杀，留下写到一半的对象文件，每次 100 到 300 MB，每个会话结束都来一次 |
| Host 构建 Elastic 镜像 | 35 GB（容器 VM 的磁盘文件） | 每次构建打一个新的约 2.5 GB 的镜像，旧镜像和构建缓存从不删除；VM 的磁盘文件只会变大 |
| daemon 运行时 | 4.6 GB | 开发部署每次把旧版本改名留着，旧版本目录从不删除 |

## 1. 实测（2026-12-16）

**自动提交（`hooks/auto_commit_hook.py`）**
- 工作区仓库的 `.git` 有 59 GB，其中 55.7 GB 是 380 个 `tmp_obj_*` 文件（`git count-objects -v` 的 `garbage`），而真正的对象只有 1.8 GB。
- 临时文件的生成时间和日志里的 `Git operation timed out after 10s (likely index.lock contention)` 逐个对得上，大约每 4 分钟一次；当前这份日志里就有 52 次。
- 原因：一个视频作品的构建目录在工作区里，没有被忽略，里面有 404 MB 的 mp4、359 MB 的 mp4、348 MB 的 wav、173 MB 的 wav。`git add -A` 在 10 秒内压缩不完这些文件，于是被 SIGTERM。git 在 SIGTERM 时会删掉自己的锁文件，但不会删掉正在写的松散对象临时文件。
- 日志里"likely index.lock contention"的判断是错的：卡住的是对大文件的 add。之前那次修复（改成 SIGTERM，好让 git 自己删锁）治的也是同一个根因留下的症状。
- 临时文件里写的总是同一个对象（都在同一个对象前缀目录下），所以这个 add 永远不会成功，每个会话结束都会重来一次。

**Elastic 镜像（`hive/host_artifacts.py`，`scripts/build_image.sh`）**
- 容器工具里有 15 个 `swarmai-hive` 镜像，每个约 2.5 GB，从 8 天前到 15 小时前都有，只有最新的一个还在用。
- 删掉旧镜像、清掉构建缓存之后，VM 里释放了 9.8 GB。但 VM 的磁盘文件（raw，稀疏文件）仍然是 49 GB。在 VM 里执行 `fstrim` 之后，它才降到 14 GB。

**运行时（`scripts/daemon-lib.sh`）**
- `~/.swarm-ai/runtime` 下留着 2.5.1 到 2.6.0 的版本目录和它们的 `.prev`，共 11 个，每个约 470 MB。
- app 自己的部署（`runtime_deploy.rs` 的 `switch_current`）会删掉 `active/` 和 `previous/` 之外的目录。但开发部署（`daemon-lib.sh`）只轮换 `active` 和 `active.prev`，从不删除旧的版本目录。

## 2. 修法

**2.1 自动提交不再碰大文件，也不再留下临时文件**
- 工作区默认的 `.gitignore`（`core/swarm_workspace_manager.GITIGNORE_CONTENT`）忽略媒体文件（`*.mp4 *.mov *.wav *.m4a`）和视频构建目录。已有的工作区，在 `verify_integrity` 里补上这几条，做法和 `_PRIVACY_GITIGNORE_RULES` 一样。
- 自动提交在 `git add` 之前，先把超过 `AUTO_COMMIT_MAX_FILE_MB`（10 MB）的未跟踪文件和被修改的文件排除在外。工作区仓库记录的是文字形态的认知，不是二进制产物。被排除的文件每个只记一次日志，写明路径和大小。阈值是一个大小判断，不是时间上限，不会截断任何真实的工作。
- 一次 git 命令因超时被结束之后，删除这条命令运行期间在 `.git/objects/??/` 下新出现的 `tmp_obj_*`，即修改时间晚于命令开始、而且不属于正在运行的其他 git 进程的那些。每轮 sweep 也删除工作区仓库里修改时间早于 1 小时的 `tmp_obj_*`：git 写松散对象时，临时文件只在写的那几秒里存在，一小时前的一定是已经结束的进程留下的。
- 超时日志写明是哪条命令超时、处理的是哪些大文件，不再猜成锁冲突。

**2.2 Host 构建 Elastic 镜像之后，收掉自己的旧镜像**
- 推送成功之后，删除本机由 SwarmAI 构建、标签不是这次构建的 `swarmai-hive` 镜像，再清掉构建缓存。只删这个仓库名下的镜像，其他镜像一律不碰。
- 容器工具运行在 VM 里时（macOS 上的 Finch），之后再对 VM 的数据盘执行一次 `fstrim`，把空间还给宿主机。做不到时只记日志。
- 删除失败不影响这次构建的结果。

**2.3 开发部署和 app 部署用同一条保留规则**
- `daemon-lib.sh` 在部署成功、写好 `current` 之后，按 `switch_current` 的规则删掉 `runtime/` 下的旧版本目录：保留 `active/`、`previous/`、`active.prev` 和点开头的目录，以及 `previous` 文件指向的那一个版本，其余全部删除。

## 3. 验证

- 2.1：
  - 一个 50 MB 的未跟踪文件和一个 50 MB 的被修改文件，都不进自动提交，并且各记一次日志；
  - 一个被超时结束的 add，不留下 `tmp_obj_*`；
  - sweep 删除一小时前的 `tmp_obj_*`，刚写的保留；
  - 新工作区和已有工作区的 `.gitignore` 都包含媒体规则。
- 2.2：用一个假的容器工具验证：推送成功后，旧标签被删除，这次的标签保留，其他仓库名下的镜像不受影响；删除失败时构建结果照旧成功。
- 2.3：部署之后，旧版本目录被删除，保留下来的目录正好是 2.3 里列的那些。
- 每条新测试都做一次 mutation check。现有的 auto_commit、swarm_workspace_manager、host_artifacts、daemon-lib 测试保持全绿。
