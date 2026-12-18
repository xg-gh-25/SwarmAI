---
title: "SSH 机器上的 Hive 是一个持久化的 host：自己照顾自己，Host 看得见它的真实状态"
date: 2026-12-14
created: 2026-12-14
updated: 2026-12-18
project: SwarmAI
status: r3（§6 三点 XG 2026-12-14 按建议定：自动拉起、15 分钟、提前 1 小时）；B-G 已实现（§7）
related:
  - docs/design/2026-11-24-swarm-out-ssh-machine.md
  - docs/design/2026-11-24-ssh-machine-roles-anywhere.md
---

> **2026-12-18 更新：** 文中的 `release_stale_updates`（按 `updated_at` 的年龄放回中断的认领）和更新时每分钟刷新 `updated_at` 的心跳已删除。认领（`updating` / `restarting` / `deleting`）在同一次写里记下认领它的进程的 boot id（`hive_instances.claim_boot`），daemon 启动时立即放回其他 boot 的认领（`backend/hive/claims.py`）；本进程的认领不按年龄放回，结束写失败时由下一轮 hive_idle 补写。EC2 更新脚本在 Hive 上持锁（`UPDATE_LOCK_SH`），旧进程留下仍在跑的 SSM 脚本时新的更新不会并行。

# SSH 机器上的 Hive 是一个持久化的 host

> **r1 → r2**：审查对照代码核实了 r1 的大部分说法，同时找出 4 个 HIGH。四个 HIGH 我都回到代码里核过了。按原因归成七组，本稿一次改完：
> 1. **C 重造了已有的东西。** `check_once` 本来就会探测 SSH 机器，结果也已经带时间存进了 `_LAST`（`core/carriers/ssh.py:258-267`）。只是在机器不需要更新时，这一轮会跳过它。改为：复用 `_LAST`，并且每轮无条件探测每台 running 的机器（§3 C）。
> 2. **r1 漏了只看 `status` 的三处读取方，事故里"一直显示 running"正是它们造成的。** 它们是 `swarm_out.hives()`（`core/swarm_out.py:376`）、给 agent 的派发提示 `_running_hives`（`core/run_protocol/cli_commands.py:309`）和 `private_reach()`（`core/carriers/ssh.py:224`）。改为：三处都读实时探测（§3 C）。
> 3. **更新本身也能把磁盘写满。** 更新会先构建新镜像、保留旧镜像，但 `update()` 跑完预检后从不检查剩余磁盘（`hive/ssh_provisioner.py:1104-1112`，只有安装时检查）。新增 §3 G。
> 4. **自动拉起容器会和 provisioner 的更新抢。** 更新时会换容器（SWAP），`release_stale_updates` 还会把一次中断的更新改回 running（`hive/provisioner.py:2060-2070`），那时机器上可能只剩一个停着的 `swarmai-hive-old`。改为：拉起做成 provisioner 的一个动作，先原子地认领状态；磁盘不够时不拉起；人自己停的不拉起（§3 F）。
> 5. 日志上限要显式指定日志驱动；证书"读不出"要有精确的规则；提醒要复用睡眠和断网的时钟规则，并分清是机器的问题还是本机 Mac 的问题；删巡检任务对 EC2 Hive 也生效（§3 B、D、E、F）。
> 6. §2 有几处事实写错了，已更正。
> 7. "Hive 挂了的时候也要能看出磁盘满"：Host 改为直接用 SSH 去机器上量（§3 D）。

## 0. 结论

SSH 机器（例如 Cloud Desktop）上的 Hive，是一个常年活着、会积累状态的 SwarmAI 实例：数据目录里有 `data.db`、`SwarmWS`、`backups`、`bindings`、`feature_map`，和 Mac 上的 daemon 是同一种东西。产品现在却把它当成一次性的执行器，缺口在两头：
- **它自己**：更新时不管磁盘，挂了以后起不来。
- **Host 这边**：好几个关键读取方只看数据库里存的状态字，而且没有任何提醒。

本设计补七项（§3），没有证据的不做（§4）。有一条边界：**我们只动自己放到那台机器上的东西**（`~/.swarmai-hive/`、我们的镜像、容器、构建缓存、容器日志），从不碰那个人自己的文件。

## 1. 事故（2026-12-14，测量所得）

- 磁盘占用 100%（79G/79G）。其中 13.32GB 是 Hive 每次更新在本机构建镜像留下的 docker 构建缓存（91 条），全部可回收。
- 容器 `swarmai-hive` 因为 `No space left on device` 几分钟内重启了 5 次，然后停在 `exited`。磁盘腾出来之后，它也没有自己恢复，最后是人手动 `docker start` 的。
- 磁盘满的时候，在机器上续签 SSH 证书写出了一个 0 字节的 `~/.ssh/*-cert.pub`，用 ssh 访问内部 git 主机报 `Permission denied`。
- 机器先离线了一段（周末停机），证书 12-11 就过期了。
- 这期间 `swarm_out hives` 一直显示 `running`，Needs You 里没有一条相关提醒。

## 2. 现状（代码，2026-12-14 读，经审查核实）

- **探测本身是有的。** 有三个时机会探测：`check_once`（每 300 秒，`core/hive_idle.py:88,453`），读 fleet 的时候，读设置页的时候。每次的答复都带时间存进 `_LAST`（`core/carriers/ssh.py:258-267`）。但 `check_once` 是借 `follow_host` 探测的：机器不落后于 Host 的版本，或者已经试过一次，这一轮就跳过它（`core/carriers/ssh.py:484-499`）。另外，`_LAST` 只记下没有答复，不记为什么没有答复。
- **面板和派发用的是实时探测**：`fleet()`、`offers()/blocked()`、设置页的 `sshTone`。设置页已经会显示"不可达""证书过期""本机证书过期"。
- **有三处只看存下来的 `status`**：`swarm_out.hives()`（就是 `swarm_out hives` 打出来的内容）、给 agent 的派发提示 `_running_hives`、`private_reach()`。SSH 机器的 `status` 由 provisioner 和 `release_stale_updates` 写，机器掉线后不会有任何代码改它。
- **Needs You 不认识 SSH 机器**：不可达、证书过期、版本落后、出错、续期失败，没有一条会进 Needs You。`renew_error` 只显示在设置页的卡片上。
- **证书读坏了，就当作没有证书。** `cert_valid_until` 读不出任何一张证书时返回 `None`（`core/hive_ssh_mode.py:97-111`），而 `None` 不阻塞（`core/carriers/ssh.py:154-157`）。`_read_one` 在 `ssh-keygen` 超时（5 秒）时也返回 `None`。
- **证书没有提前提醒。** 只有本机 Mac 的证书会提前 1 小时提醒。
- **容器怎么跑**（`hive/ssh_provisioner.py:488-490`）：`--restart unless-stopped`；没有 `--log-driver` 和 `--log-opt`；没有 HEALTHCHECK。安装、启动、换容器之后，provisioner 会等 `/health` 通过（`:777-797,893,1140`）；docker 自己重启容器之后，没有人去等。
- **磁盘**：只有安装时检查剩余空间不少于 5GB（`:864-868`）；`update()` 量了剩余空间，但不检查。更新时，旧镜像和旧容器要留到 COMMIT 之后才删（`:516-539`）。
- **Hive 自己的清理**：
  - 任务工作目录、运行记录，30 天后清掉（`records-sweep`）。
  - 进来的 bundle，2 天后清掉。
  - 文件日志按 10MB×3 轮转（`main.py:107-110`，这不是一个定时任务）。
  - 存储快照（`store_backup.run_loop`），磁盘不够时会跳过。
  - stdout 进 docker 的 json-file 日志，没有上限。也没有任何代码去读 `docker logs`。
- **worker Hive 上的巡检任务**（`jobs/scheduler.py:94`，EC2 和 SSH 共用）：`log-patrol` 读的 `backend-daemon.log` 在 hive 模式下不存在，等于什么也没做；`session-health-probe` 发报警要 `notify-channels.yaml`，可 Hive 上没有这个文件，所以报警发不出去。它查的是卡住的流和内存，这两项在 admission-state 里已经有 `stalled_streaming` 和 `memory_pressure`，Host 能看到。

## 3. 要做的

| # | 缺口（证据） | 做法 |
|---|---|---|
| A | 构建缓存只增不减（13.3GB） | **W3 已在做**（`so_f5654dff4895`）：每次更新后清掉自己的构建缓存；把崩溃循环、磁盘将满列为阻塞原因 |
| B | 容器日志没有上限 | `docker run` 加 `--log-driver json-file --log-opt max-size=10m --log-opt max-file=3`。显式写出驱动，是为了防止机器的 `daemon.json` 把默认驱动设成 journald，那样 `--log-opt` 会让启动失败。下次更新重建容器时生效 |
| C | 三处读取方只看 `status`；`check_once` 只在机器需要更新时才探测 | ① `check_once` 每轮并发探测每台 `running` 的 SSH 机器（和 `fleet()` 一样用 `asyncio.gather`），结果仍然存进 `_LAST`，并补记"为什么没答复"：通道断了、通道通但 Hive 没响应、以及阻塞原因和它开始的时间。② `hives()`、`_running_hives`、`private_reach()` 都改读 `_LAST` 的结果：被挡住的机器在 `hives` 里显示原因，派发提示和 `private_reach` 不再算上它。`status` 字段的含义不变 |
| D | Needs You 不认识 SSH 机器；Hive 挂了的时候，从它那里读不到磁盘满 | ① 新增一条提醒来源：机器被某个阻塞原因挡住，按 `swarm_out_silence` 的时钟规则计时（15 分钟，本机睡眠或离线的时间不算，`core/swarm_out_silence.py:20-31`），到点就出一条提醒，写明原因和该做的事。状态不是 `running` 的时候（例如正在更新）暂停计时。② 文案要分情况：本机 Mac 的证书过期了（登录被拒，并且本机证书已过期），提示的是续本机证书，不是"请确认机器开着"。③ 通道通但 Hive 不响应时，Host 通过 SSH 只读地量一次 `df` 和 `docker system df`，在 Host 这边得出"磁盘将满"，并分出 Hive 占多少、其他占多少 |
| E | 证书读坏当作没有；没有提前提醒 | ① 新阻塞原因 `cert_unreadable`，条件是：存在 `*-cert.pub`，其中至少一个**解析失败**（空文件或内容坏），并且**没有任何一张可读又没过期的证书**。`ssh-keygen` 超时或跑不起来不算解析失败，避免机器负载高时把自己挡住。这需要 admission-state 新增一个字段；旧版本的 Hive 不发这个字段，就照旧不阻塞。② 剩余不到 1 小时时，面板提前提醒；如果有任务在等这台机器，同时进 Needs You |
| F | 容器停了起不来；两项巡检任务没起作用 | ① 拉起做成 provisioner 的一个动作 `restart`。先原子地认领 `running → restarting`（和 `claim_update` 同一种做法），这样它和更新互斥。触发条件：通道通，但 admission 连不上。动作前先通过 SSH 查两件事：剩余磁盘够不够（不够就不拉起，交给 D 去提醒）；容器是不是人自己停的（只有 `.State.Error` 非空，或退出码不是 0/143 时才拉起）。只剩 `swarmai-hive-old`、没有 `swarmai-hive` 时，走 `ROLLBACK_SH`。启动后等 `/health`，次数记在 `carrier_config` 里（每小时最多 3 次，Host 重启不清零），超过就停手，交给 D。② `log-patrol` 从所有 worker Hive（EC2 也一样）的巡检任务里删掉。`session-health-probe` 也删掉：它报的信号已经在 admission-state 里，由 C 和 D 负责 |
| G | 更新本身就能把磁盘写满 | `update()` 用和安装时一样的剩余磁盘检查：不够就放回认领，记下阻塞原因，交给 D 提醒，不开始构建 |

**和 W3 的分工**（W3 已落地，commit 1b25347b9：`disk_full`、`crash_loop` 两个阻塞原因由 Host 经 SSH 读出，见 `core/carriers/ssh.py` 的 `last_health` / `health_reason`；D③ 的测量已有，只补提醒文案里的占用拆分）：W3 从 Hive 的 admission-state 里得出"崩溃循环、磁盘将满"。本设计在 Hive 不响应的时候，补上 Host 这边的测量（D③）。阻塞原因只有一套名字，由 `blocked()` 统一给出。W3 落地后，先对齐它用的名字，再开工。

## 4. 不做的（这次测过，没有问题）

- **repo 镜像** `hive/mirrors/`：292MB。等一个绑了 22 个内部仓库的 Brain 都进来以后再测一次。超过 5GB 再加清理。
- **Claude CLI 会话记录**写在那个人真实的 `~/.claude/projects` 下：36MB。
- **`~/.aws/config.swarmai-bak.*`**：1 份。
- **空闲停机**：机器是那个人的，常开，不是我们来开关。
- **那个人自己的文件**：journal 3.9G、`.toolbox` 13G、`.kiro` 8.4G。我们一律不删，D③ 只把它们的占用报出来。
- **存储快照**：已经在跑，磁盘不够时会自己跳过。

## 5. 验证计划和执行计划

**最后必须成立的（最终测试集）：**
1. 一台不需要更新的 `running` 机器，也会每 5 分钟被探测一次，结果带原因存进 `_LAST`。
2. 机器被挡住时，`hives`、派发提示、`private_reach` 都不再把它当作可用。
3. 被挡住 15 分钟后进 Needs You；本机睡眠的时间不计入；正在更新时不计时；恢复后提醒消失；本机证书过期时文案不同。
4. 0 字节的证书会让机器被挡住（`cert_unreadable`）；`ssh-keygen` 超时不会；旧版本的 Hive 不会被挡住。
5. `restart` 和 `update` 互斥；磁盘不够、或者是人手动停的，都不拉起；只剩 `-old` 时走回滚；每小时第 4 次不拉起，改成提醒；计数在 Host 重启后还在。
6. `update()` 在磁盘不够时不开始构建。
7. 新建的容器带上显式的日志驱动和日志上限。
8. 所有 worker Hive 的巡检任务里都没有 `log-patrol`、`session-health-probe`。

**每部分由谁审**：C、D、E 用 correctness 专家；F、G 会在那个人的机器上执行命令，加 security、operational 和 concurrency 专家。

**执行：**
- 一个 run，走 pipeline `direct`，任务清单是 B 到 G。**要等 W3 落地**，因为它们改同一组文件。派到 Elastic 上跑。
- 落地后在本机 Host 上做一次真机验证，三项做完都恢复原状：
  - 用 `docker kill` 模拟崩溃，看能不能拉起。
  - 用 `docker stop` 模拟人自己停，看是不是不拉起。
  - 把证书文件换成一个空文件，看会不会被挡住。

## 6. 已定（XG 2026-12-14：三点都按建议）

> 自动拉起（磁盘够且不是人手动停的，每小时最多 3 次）；提醒门槛 15 分钟（`swarm_out_silence` 时钟）；证书提前 1 小时提醒。下面保留当时的问题原文。


1. **F① 自动拉起容器**：只在"磁盘够、而且不是你自己停的"这两个条件下，自动拉起，每小时最多 3 次，超过就提醒你。还是每次都先提醒你、等你点？我建议自动拉起：这是我们自己的容器，EC2 那边 systemd 也是这么做的。
2. **D 的提醒门槛**：被挡住 15 分钟才提醒（和"运行无动静"的提醒用同一套时钟），还是一被挡住就提醒？我建议 15 分钟。
3. **E 的提前量**：证书剩 1 小时时提醒（和本机证书一样），还是更早？

## 7. 落地（2026-12-14）

B-G 按 §3 实现，§5 的 8 条各有一个测试（`backend/tests/test_ssh_machine_persistent.py`，前端 `SshMachineCertAndRestart.test.tsx`），每条都做过回退检查：把修复去掉，测试变红。实现时定下的几处，§3 没写到：

- **阻塞原因只有一套**：`core/carriers/ssh.fault()` 给出机器自身的原因，`blocked()` 在它前后加上 `not_general`、`saturated`；`machine_reason()` 是 `hives()`、`_running_hives`、`private_reach()` 和 Needs You 读的那一个。`_running_hives` 读的就是 `hives()` 的 `blocked`。
- **15 分钟怎么数**：只累加 Host 自己连续看到的被挡时间。两次读之间隔了超过 `BLOCKED_GAP_S`（600 秒，`check_once` 两轮）就不算，所以本机睡眠的时间不计入，醒来后要重新看满 15 分钟；状态不是 running 时暂停。时钟放在内存里，Host 重启后从头数（最多晚 15 分钟提醒）；拉起次数照 §6 记在 `carrier_config`。
- **G 先清自己的缓存**：剩余空间不够时，`update()` 先删 Hive 自己的构建缓存和没有容器在用的 Hive 镜像（`ROOM_SH`），再量一次；还不够才放回认领、不构建，并返回 False，下一轮再试。不然 W3 面板上给磁盘满开的"立即更新"就没用了。
- **提醒放在 Swarm Out 名下**：Needs You 条目的 `source` 是 `swarm_out`，点开去 Swarm Out 设置；有任务在那台机器上时是 blocking，否则 review。证书 1 小时内到期的面板提示总是显示，Needs You 只在有任务在跑或正在派过去时出现。
- **顺带修掉 W3 的一处遮蔽**：W3 给健康查看加的 `HEALTH_TIMEOUT_S = 30` 盖掉了 `/health` 等待用的 120 秒，安装和更新只等 30 秒。查看的上限改名 `LOOK_TIMEOUT_S`。

