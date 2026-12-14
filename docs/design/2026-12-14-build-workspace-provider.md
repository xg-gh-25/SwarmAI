---
title: "构建 workspace 提供者，以及不在隐藏目录下的 worktree 根目录"
created: 2026-12-14
updated: 2026-12-14
status: 已定（两轮零上下文审查；§7 由所有者 2026-12-14 按建议定）
related:
  - docs/design/pipeline-run-worktree.md
  - docs/design/2026-12-14-persistent-ssh-machine-hive.md
---

# 构建 workspace 提供者，以及不在隐藏目录下的 worktree 根目录

## 0. 结论

这份设计有两部分，在同一个 pipeline run 里做。

**P0：worktree 的根目录不再放在隐藏目录下（每个用户都受影响）。**
- 现在 run 的 worktree 都在 `<app data>/worktrees`，session worktree 都在 `<app data>/session-worktrees`。app data 默认是 `~/.swarm-ai`，是一个隐藏目录。
- 实测：只要 git 仓库所在路径里有一级隐藏目录，pyrefly 就会把整个仓库当成被忽略，一个文件都不查（§2）。
- 这次它报了错，是因为那个仓库把"没有文件"当成错误；换一个配置，它就会"0 个文件、0 个错误"地静默通过，TS-1 的判定也就没了意义。
- 改成：默认的 worktree 根目录换到一个不带隐藏目录的位置 `~/SwarmAI`，也可以在设置里另选。切换经由一个指针文件完成，旧根目录下的 worktree 全部收掉之后才生效，不会让现有的 worktree 从读取方眼里消失（§4.2）。

**P1：code-host profile 可以声明一个构建 workspace 提供者（只对声明了它的仓库生效）。**
- 有些构建系统要求包放在一个 workspace 目录的 `src/<包>` 下面，并且要先登记，才能构建。run 的 worktree 不在任何这样的 workspace 里，所以构建跑不了。
- 改成：profile 可以声明三条提供者命令（`prepare`、`list`、`remove`），写法和已有的 `delivery` 一样，相对工具包解析。
- worktree 原地不动。提供者另建一个临时 workspace，`src/<包>` 用符号链接指回 worktree，再把每个包的"构建目录"告诉产品。
- agent 在构建目录里跑检查；判定照旧按 TS-1。
- 产品不解读构建系统的任何概念。binding 的 `delivery_contract` 原样转交给提供者，分组、在哪建、怎么登记，都由提供者决定。
- 没有声明 `workspace` 的 profile，行为完全不变。

## 1. 现状（代码 2026-12-14 读，审查核实）

| 环节 | 现在怎样 |
|---|---|
| worktree 路径 | 一律由 run id 推出：`WT_ROOT/<run_id>/<repo_name>`（`core/run_worktree.py:6-7,149`），`wt_root()` 是 `<app data>/worktrees`（`:93-96`）。写入关口、land、validate、sweep、agent 的目录放行都依赖这一点（`run_for_path` `:179`；`worktree_write_gate.py`；`prompt_builder.py:2643`） |
| session worktree | `scripts/session_worktree.py:60-62`：`<app data>/session-worktrees` |
| 目录放行 | `prompt_builder.additional_dirs()` 只放行 app data 加上 `sandbox_additional_write_paths`（`:63-81`）；`allowed_directories` 只加了 `wt_root()`（`:2643`） |
| 检查 | `project_agent.mode_checks` 只保留 `id`、`command`，`repo`、`cwd` 被丢掉（`core/project_agent.py:650-651`）。本机 run 由 agent 自己跑；报告里失败的命令把 run 留在 TEST（TS-1，`stages/test.md`），没跑的只列出来 |
| profile schema | `extra="forbid"`（`core/code_host_profiles.py:106,120,129,150`）；文件解析失败时整份拒绝（`:236-242`）；`_programs()` 只记录 `delivery` 用到的程序的状态（`:191-203`） |
| sweep | 遍历 `WT_ROOT/<run>/` 下的每一项，除了 `.workspace` 戳，不是 git worktree 的一律隔离（`run_worktree.py:2117-2122`） |
| 建 worktree 的路径 | 有三条：`engine.ensure_worktrees`（worktree 都在时直接返回，`engine.py:842-843`，并持有操作锁 `@_one_operation`，`ENGINE_LOCK_TIMEOUT = 60.0`）；`resume`（`engine.py:2243`）；`retention.restore_snapshot → run_worktree.create` |

## 2. 实测（2026-12-14，本机，已全部清理）

- **符号链接可行。** 一个要求包放在 `src/<包>` 下的构建系统：新建 workspace，在 `src/<包>` 放一个指向普通路径上 git worktree 的符号链接，登记后两个包都构建成功。
  - 构建产物都落在 workspace 自己的目录里。
  - worktree 里只多出一个被 `.gitignore` 忽略的 `build` 链接；Python 构建还会留下 `.hatch_venv/` 等被忽略的目录。`git status` 是干净的，`git worktree remove` 能正常删除。
- **删掉 workspace 不丢工作。** 删除 workspace 之后，链接指向的 worktree 和里面的文件都还在（用哨兵文件验证过）。
- **链接路径必须是 cwd。** 构建要在链接路径下运行，即 `cd <workspace>/src/<包>`，构建系统才能往上找到 workspace。
- **隐藏目录让 pyrefly 一个文件都不查。** 同一个提交的 worktree，带着它自己的 `.gitignore`：
  - 放在 `~/.swarm-ai/...` 或 `~/x/.dotdir/...` 下：pyrefly 报 "No Python files matched … matched by project-excludes or an ignore file"。
  - 放在 `~/x/...` 或 `/private/tmp/...` 下：`0 errors`。
  - 经由一个不含隐藏目录的链接路径去跑，结果一样，因为它按真实路径判断。
  - 不在 git 仓库里的工程，放在隐藏目录下不受影响。
  - 这个问题没法靠 pyrefly 的配置来修，那就得去改每个用户的仓库。有没有别的工具也这样，没测过。

## 3. 方案取舍

| 方案 | 结论 |
|---|---|
| **A2（采用）**：worktree 不动，构建 workspace 里放符号链接 | worktree 机制完全不变；已实测 |
| A：把 worktree 挪进构建 workspace 的 `src/` | 否：打破"路径由 run id 推出"，所有读取方都要改 |
| B：提供者自己拉一整套工作副本 | 否：另起一套工作副本，写入关口和落地都要重做 |
| C：在人自己的 checkout 上原地构建 | 否：没有隔离；构建会把那个包的 `build` 链接改指到新 workspace，破坏人自己的 workspace |

## 4. 设计

### 4.1 P1：提供者契约

```yaml
profiles:
  - name: example-host
    hosts: [...]
    kind: internal
    workspace:                 # 可选；命令的解析方式和 delivery 相同（相对工具包）
      prepare: "bin/ws-provider prepare"
      list:    "bin/ws-provider list"
      remove:  "bin/ws-provider remove"
```

- **`prepare`**：
  - stdin 收一个 JSON：`{"owner": "...", "repos": [{"name": "...", "worktree": "<绝对路径>", "contract": {...}}]}`。`contract` 是 binding 的 `delivery_contract`，原样转交，产品不解读。
  - stdout 回一个 JSON：`{"repos": [{"name", "build_dir"} 或 {"name", "reason"}], "roots": ["<workspace 根>"...]}`。
  - **owner** 带前缀：run 是 `r-<run_id>`；session worktree 是 `s-<name>-<repo key>`，每个仓库一个。
  - **幂等**：同一个 owner 再调一次，已有且有效的保留，缺的补上。
  - **产品对每一项都要验**：
    - `build_dir` 是一个符号链接（`os.path.islink`）。
    - 它的 `realpath` 等于该仓库 worktree 的 `realpath`，不能是 worktree 本身或它的子目录。
    - 每个仓库的 `build_dir` 各不相同。
    - 不满足就丢弃这一项，按"没有构建目录"处理。
    - `reason` 截到 200 个字符，只留一行可打印字符。
    - 输出不是合法 JSON、退出码不是 0，就当作整次失败。
- **`list`**：stdout 是 JSON `{"owners": [...]}`，列出这个提供者建过、现在还在的 owner。
- **`remove --owner <owner>`**：删掉这个 owner 的全部构建 workspace。提供者必须只删自己按 owner 命名建出来的 workspace；`src/` 下只要有一个不是符号链接的东西，就拒绝删除，退出码非 0。
- **信任边界**：工具包是本人自己的代码，交付命令本来就会执行它。真正跨过的边界是绑定里的值：agent 能改 `bindings.yaml`。所以合同值只走 stdin，绝不进 argv；提供者负责在交给构建工具之前按白名单格式校验它们。
- **schema**：`Profile` 新增可选的 `workspace` 模型，同样是 `extra="forbid"`。`_programs()` 把 `workspace` 的三条程序也纳入，程序被替换后会重新检查。**有一个先后约束**：旧版本读到不认识的字段，会把整份 profile 连同 `delivery` 一起拒绝。所以要先发这一版产品，工具包才能在 profile 里写 `workspace`。
- 提供者命令一律用列表形式执行，不经过 shell。每条带一个防挂死的上限（命令本身会结束，不截断真实工作）：`prepare` 900 秒，`list`、`remove` 120 秒。超过上限按失败处理。

### 4.2 P0：worktree 根目录

- 新增设置 `worktree_base`，默认是 `~/SwarmAI`。run 的 worktree 放在 `<base>/worktrees`，session worktree 放在 `<base>/session-worktrees`。
- **真正生效的根目录记在 app data 下的指针文件里，两个根目录各一个**：run 的是 `<app data>/worktree-base`，session 的是 `<app data>/session-worktree-base`。`wt_root()` 和 `session_worktree.root()` 各读自己的指针；指针不存在时用旧位置，也就是 app data。读取方不用改。
- **切换只在 daemon 启动时做，两个根目录各自判断**：设置里的值和某个根目录的指针不同，并且这个根目录的旧位置已经空了（run 根目录下没有 run 目录；session 根目录下没有 git worktree），才把这个根目录的指针改到新位置。
  - 两个根目录分开切换，是因为 session worktree 没有任何东西会去清理：只要有一个没收掉，就只让 session 根目录留在原处，不连累 run 根目录。session 根目录下不是 git worktree 的文件夹（比如某个 session 留下的日志）不算占用。
  - 所以，不管是手工改 `config.json`、改设置时正好有 worktree 在建，还是有人忘了收的 session worktree，都不会让现有的 worktree 消失，只是新位置晚一点生效。
  - 新安装没有旧 worktree，第一次启动两个根目录就都切到默认位置。
  - 设置页显示当前生效的根目录；还没全部换过去时，显示"等旧 worktree 都收掉后生效"，并列出还剩哪些。
- **校验 base**，在设置写入时和切换时各校验一次：
  - 必须是绝对路径，每一级都不是隐藏目录，不含空白和控制字符。
  - 不在任何 git 仓库、SwarmWS 或 app data 之内。
  - 默认位置 `~/SwarmAI` 不存在时由产品创建；用户自选的位置必须已经存在、所在的卷已挂载，产品不替它创建上级目录。
  - 校验不过就不切换，并在设置页说明原因。
- **目录放行**：生效的两个根目录都加进 `additional_dirs()` 和 `allowed_directories`。
- **Hive** 照样适用：各个 Hive 有自己的 app data 和默认位置，规则相同。

### 4.3 P1：什么时候调提供者

- **只有一个入口**：`"$SWARM_BACKEND_BIN" py -m scripts.build_workspace ensure --run <R> --project <P>`，或者 `ensure --session-worktree <path>`。
  - 它先找出 owner 下命中 `workspace` 的仓库，再调 `prepare`。
  - run 的结果写进 run 的 `artifacts/build-dirs.json`；session worktree 的结果写进 `<app data>/build-dirs/<owner>.json`。
  - 这些文件只给 agent 看，不参与任何判断。**绝不写进 `WT_ROOT/<run>/` 下面**：sweep 会把它当成"不是 worktree"隔离掉，而且那个目录会因此留着，写入关口就一直处于启用状态。
  - `ensure` 不持有任何 run 锁。
- **谁来调**：
  - `next` 在取 run 锁之前先调一次，条件是这个 run 有命中的仓库、worktree 已经在了、还没有有效的构建目录。新建、`resume`、`restore` 来的 worktree 都走同一个入口；上次中途崩了或失败了，下次 `next` 自动重试。
  - `session_worktree create` 建完以后调一次。
  - agent 也可以随时手动调。
- **失败不挡 run**：`next` 写明"<仓库> 没有构建目录：<原因>"，对应的检查就是"没跑，原因是 X"。
- **原生原地编辑不调提供者。** 原生改动需要构建时，用 `session_worktree create`。

### 4.4 P1：检查

- `mode_checks` 保留 `repo` 和 `cwd`。
- `next` 列出 `brain_checks` 时，每条带上仓库名；有构建目录的，还要写明"在 <构建目录> 下运行"，`cwd` 是相对构建目录而言的。
- 判定不改：失败的命令把 run 留在 TEST（TS-1）；没跑的照旧列出来。不新建执行器，不加超时。
- `stages/test.md` 的 "Any other run" 那一段要补一句："有构建目录的检查，在构建目录下运行。"

### 4.5 P1：收尾

- **只有一处**：daemon 的 sweep 每轮在所有锁之外，对每个声明了 `workspace` 的 profile 调一次 `list`。owner 不再对应活着的 run 或 session worktree，就调 `remove`，并删掉对应的 `build-dirs` 文件。
  - 活着的 run：有 run 记录，而且 `WT_ROOT/<run>/` 下还有 worktree。
  - 活着的 session worktree：路径还在。
- `release` 和 session 的 `remove` 都不直接调提供者。所以落地、放弃、崩溃、run 被删，结果都一样：下一轮 sweep 时收掉。
- 删构建 workspace 只会删链接和构建产物，所以晚一轮再删也没关系。
- session 的 `land` 不删：`land` 之后 worktree 还在。
- `remove` 失败，记一条 Needs You，写明 owner 和提供者的输出。产品自己从不去删那个目录。

## 5. 不做

- 产品里不写任何构建系统的知识。
- 不在 SHIP 上加"构建检查没跑就不自动发"的关口。DELIVER 要保持顺畅；没构建过的改动，交给代码托管方的服务端构建去拦。
- 这一版不处理 Hive 上的构建 workspace，等 SSH 机器 Hive 的端到端实测之后另起设计。

## 6. 验证

**最终测试集**（测试里用一个假的提供者脚本，`tests/fixtures/` 下的小 Python 程序，按 stdin 的 JSON 建链接）：
1. 一个 run 点名两个命中的仓库：`next` 先调 `ensure` 再取锁；只调一次 `prepare`，两个仓库都带上；结果写进 `artifacts/build-dirs.json`，`next` 能看到构建目录；`WT_ROOT/<run>/` 下没有多出任何东西。
2. 构建目录的校验：不是符号链接、指向别处、指向 worktree 的子目录、等于 worktree 本身、两个仓库返回同一个构建目录、输出不是 JSON、退出码非 0、`reason` 有换行或过长，每一种都会被丢弃或截断。合同值不出现在提供者的 argv 里。
3. `prepare` 失败时 run 照常进行，`next` 写明原因；下一次 `next` 自动重试并成功。`resume`、`restore` 回来的 worktree 也能拿到构建目录。
4. `prepare` 很慢的时候，另一个进程对这个 run 做 Cancel，不会被卡住。
5. sweep：活着的 run 留着；已经结束的 run，它的 owner 被 `remove`；session `land` 之后构建目录还在，`remove` 之后下一轮被收掉；同一个 session 名下有两个仓库时，只删其中一个，另一个不受影响；`remove` 失败时出 Needs You。
6. `worktree_base`：
   - 每一条路径校验规则，都能拒掉对应的坏路径。
   - 旧根目录下还有 worktree 时，指针不动，手工改 `config.json` 也一样。
   - 旧根目录空了以后，下次 daemon 启动就切换过去。
   - 新安装第一次启动就用 `~/SwarmAI`。
   - 切换后，`wt_path()` 和 `session_worktree.root()` 推出的路径里没有任何一级隐藏目录，两个根目录都在 `additional_dirs()` 和 `allowed_directories` 里。
7. profile：没有 `workspace` 的照常加载；带 `workspace` 的能加载；换掉 `workspace` 用的程序以后会重新检查。
8. 没有命中 `workspace` 的仓库，run 和 session worktree 的行为完全不变（现有的 run_worktree、session_worktree、engine 测试全绿）。

**每一条新测试都要做一次 mutation check**：把对应的修复撤掉，测试必须变红。

**审查**：correctness、security（执行工具包命令，外部给的路径和 JSON）、concurrency（`ensure` 与 Cancel、sweep 与 `ensure` 同时进行）。

## 7. 已定（所有者 2026-12-14，三点都按建议）

1. 默认的 worktree 根目录改到不带隐藏目录的 `~/SwarmAI`，适用于所有用户，经由指针文件安全切换。
2. 原生 session 改代码需要构建时，用 session worktree，不在人自己的 checkout 上构建。
3. 这一版不做 Hive 一侧。
