---
title: "session worktree 自动清理：每小时的 sweep 也收 session worktree"
created: 2026-12-14
updated: 2026-12-14
status: 已定（所有者 2026-12-14：自动清理，不留给人判断）
related:
  - docs/design/pipeline-run-worktree.md
  - docs/design/2026-12-14-build-workspace-provider.md
---

# session worktree 自动清理

## 0. 结论

pipeline run 的 worktree 有每小时一次的 sweep（`jobs/handlers/worktree_sweep.py` → `run_worktree.sweep`），session worktree（`scripts/session_worktree.py`）却没有任何东西会去清理，只能靠 agent 记得执行 `session_worktree remove`。

本设计把同一个每小时 sweep 扩展到 session 根目录，做四件事：
- 已经落地的 session worktree：先存档，再删除。
- 落地证明不了、闲置满 7 天的：同样先存档，再删除，存档留得更久。
- 不是 worktree 的东西：隔离起来，到期删除。
- 存档和隔离区：都有明确的保留期限，到期由 sweep 自己清掉，不交给人判断。

**判断"已落地"换一种方式**：现在 `remove` 用三方合并结果是否等于 main 来判断，main 后来只要改过同几行，这个判断就永远失败。新的判断不受这个影响（§3.2）。

## 1. 现状与测量（2026-12-14，一台用了两个月的安装）

- **代码现状**
  - 每小时的 sweep 只走 run 根目录。`jobs/` 下没有任何任务会去碰 session 根目录。
  - `land` 有意保留 worktree，因为落地之后 session 可能还要接着改。删除是另外一步，必须由 agent 显式执行。
  - `remove` 的判断是：分支是 main 的祖先就删；不是祖先，就做 `_content_in_base` 检查，要求 `merge-tree --write-tree base branch` 的结果正好等于 `base^{tree}`（`session_worktree.py:236-260`）。一个分支换了 SHA 落地之后（Hive 回来的 squash、改写后重新落地），只要 main 后来又改了同几行，这个合并就会冲突，于是永远判成"未合并"。
  - run 根目录的 `.quarantine/` 只进不出，没有任何清理。
- **测量**：session 根目录下当时有 79 项。
  - 23 个：已合并、干净，但一直没删，最早的是 10 月 26 日的。
  - 11 个：干净，提交不在 main 的历史里。逐个对内容后，10 个已经换了 SHA 落地，1 个是被放弃的 WIP。`remove` 对这 11 个全部拒绝。
  - 44 项：不是 worktree，是 session 写进去的测试日志、mutation 记录、一个 616 MB 的 venv。
  - 同一时间，run 根目录是空的，因为 sweep 管着它。
- **影响**：除了占磁盘以外，worktree 根目录切换（`core/worktree_base`）要求旧根目录为空，这些残留会让它一直切不过去。

## 2. 不做

- 不在 `land` 时自动删除 worktree：落地之后 session 常常还要接着改。
- 不把"该不该删"交给人：人看到的也只是同一条分支和几个提交标题，判断不出比代码更多的东西（所有者 2026-12-14）。删除可以挽回，靠的是存档引用，而不是人工确认。
- 有未提交改动的 worktree 不会在没有快照的情况下删除：它们闲置更久才收（§3.1），而且删除前，未提交的改动会先连同分支一起做成快照提交，写进存档引用。

## 3. 设计

### 3.1 哪些 session worktree 会被删

每轮 sweep，对 session 根目录下每个 `<name>/<repo>` 逐个判断。

**一个都不能缺的条件：**
1. 它是一个已登记的 git worktree：`git worktree list --porcelain` 里有它，`.git` 文件指向的主仓库存在。分支是 `session/*`，或者分支已被删、处于 detached HEAD（这种情况的 `<tip>` 取 HEAD）。
2. 它是干净的：`git status --porcelain --untracked-files=all` 只列出被忽略的文件和 `[worktree] link` 声明的依赖链接，与 `remove` 里已有的判断一致。
3. 它的属主不在线：分支名里的 session key（`session/<key>-<name>`）不等于 router 当前持有的任何 session 的 `session_key(id)`，不论那个 session 处于什么状态。router 不可用时，视为在线，即保留。
4. 最近 24 小时内没有活动：`index` 和 HEAD reflog 的 mtime 都早于 24 小时之前。这条防的是刚落地、还没被 router 登记的情况。
5. 已落地（§3.2）。

五条都满足，才删（§3.3）。

**未提交的改动**：只有第 2 条不满足（有未提交改动，或有未跟踪的非忽略文件），属主不在线，并且已经闲置 30 天以上的，也收。用 run worktree 已有的快照做法（`run_worktree.snapshot_to_ledger` 的临时 index：`add -A`、`write-tree`、`commit-tree -p tip`），把工作区做成一个快照提交，存档写在 `unlanded/` 下，指向这个快照提交，并且先验证它的树和工作区一致，再删除。快照失败就保留这个 worktree，下一轮再试。

只满足前 4 条、§3.2 证明不了已落地，并且已经闲置 7 天以上的，也删（§3.3），只是存档放在 `unlanded/` 下，保留得更久（§3.5）。worktree 干净，说明它的全部内容都在提交里，存档引用就能完整保住它们；删掉的只有被忽略的文件（日志、venv 一类）。

### 3.2 "已落地"的判断（任一成立即可）

记 `base` 为主仓库当前的分支，`mb` 为 `git merge-base base tip`。

1. `tip` 是 `base` 的祖先（`merge-base --is-ancestor`）。
2. 现有的 `_content_in_base` 成立：合并结果等于 `base^{tree}`。
3. `git cherry base tip` 给出的每一行都是 `-`，即每个提交的补丁都已经以别的 SHA 出现在 `base` 里。这对应改写或 rebase 后落地的情况。
4. 反向补丁能打上：把 `git diff mb tip` 反向应用到 `base` 的树上（在临时 index 里执行 `read-tree base` 后 `apply --cached -R --check`），能干净应用，说明 `base` 已经包含了整个改动。这对应 squash 成一个提交落地、之后别处又有改动的情况。

1 和 2 是现在就有的判断。3 和 4 是新加的。四个都失败时，返回"证明不了"。

`session_worktree remove` 也改用这个判断。这样手动 `remove` 和 sweep 用的是同一个判断，只写在一处。

### 3.3 删除：先存档，再删

1. 在主仓库写存档引用，指向 `tip`：已落地的写 `refs/swarm-preserved/session-worktrees/landed/<UTC 日期>/<name>-<repo key>`，证明不了的写 `refs/swarm-preserved/session-worktrees/unlanded/<UTC 日期>/<name>-<repo key>`。
2. 执行与 `remove` 相同的删除路径：先摘掉依赖链接，再 `worktree remove`，最后删除分支。分支在判断之后被移动过（来了新提交），就放弃这一项，与 `remove` 现有的检查一致。
3. 记一行日志，并在 sweep 的报告里计数。

`session_worktree remove` 删除"不是祖先"的分支时，也先写这个存档引用。这样手动删和 sweep 删，都能找回。

### 3.4 不是 worktree 的东西

session 根目录下，凡是不满足 §3.1 第 1 条的条目，比如一个 session 留下的日志目录，都和 run 根目录一样移进 `<session 根目录>/.quarantine/<name>-<时间戳>`，前提是它最后修改时间早于 24 小时之前。目录名以 `.` 开头的不动。

### 3.5 保留期限

- **存档引用**：`landed/` 下早于 30 天的由 sweep 删掉，这时内容早已在 main 里。`unlanded/` 下早于 90 天的也删掉：三个月里没有人回头找过的提交，就当作是放弃了。
- **隔离区（run 和 session 两个根目录）**：条目进隔离区超过 30 天，由 sweep 删掉。进隔离区的时间按目录名里的时间戳算。worktree 根目录是 SwarmAI 自己的目录（`core/worktree_base` 只接受空的，或者带 SwarmAI 标记的），里面不是 worktree 的东西只能是 session 留下的草稿。

### 3.6 锁和开销

- session worktree 的检查在 run sweep 之后进行，不持有 run 的锁。
- 每个 worktree 调用的 git 命令都带超时；一次超时只跳过这一项，下一轮再来。
- 每轮最多处理 50 个，其余留给下一轮。

## 4. 验证

**最终测试集：**
1. 删除条件：干净、已落地、属主不在线、闲置超过 24 小时的 worktree 会被删，删之前存档引用已经写好，指向 `tip`。下面每一种都会被保留：
   - 有未提交改动或未跟踪的非忽略文件，而且闲置不足 30 天；
   - 属主在线；
   - router 不可用；
   - 24 小时内有过活动；
   - 判断之后分支又来了新提交。
2. §3.2 的四种证明，各有一个只能被它证明的分支，都能判成已落地：
   - 祖先关系；
   - 合并结果等于 main；
   - 改写后落地，之后 main 又改了同几行；
   - squash 落地，之后 main 在别的文件有改动。
   一个真没合并的分支判成"证明不了"。
3. 有未提交改动、闲置 30 天以上的 worktree：先做快照提交，快照的树与工作区（包括未跟踪文件）一致，再删除；快照失败时保留。证明不了已落地、闲置 7 天以上的 worktree 会被删除，存档引用写在 `unlanded/` 下、指向 `tip`；闲置不足 7 天的保留。整个过程不产生 Needs You 条目。
4. 不是 worktree、超过 24 小时的条目被移进 `.quarantine/`；24 小时内的、以 `.` 开头的都不动。
5. `landed/` 下超过 30 天、`unlanded/` 下超过 90 天的存档引用被删掉，较新的保留；隔离区里超过 30 天的条目被删掉，较新的保留。
6. `session_worktree remove` 用同一个判断：之前被拒的"改写后落地"分支现在能删，并且留下存档引用。
7. 现有的 run sweep、`session_worktree` 测试全部保持通过。

每条新测试都要做一次 mutation check：撤掉对应的修复，测试必须变红。

**审查：**
- correctness；
- security：自动删除，以及路径来自磁盘；
- concurrency：sweep 与 `land`、`remove`、`create` 同时进行的情况。

## 5. 执行

一个 pipeline `direct` run，派到 Elastic。改动集中在 `jobs/handlers/worktree_sweep.py`、`scripts/session_worktree.py`，可能再加一个新模块 `core/session_worktree_sweep.py`、`core/run_worktree.py`（只涉及隔离区的保留期限）以及隔离区的清理。不需要新的 Needs You 来源。
