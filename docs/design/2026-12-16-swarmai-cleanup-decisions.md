---
title: SwarmAI 全面清理 — 删除这一波的分工与取舍
created: 2026-12-16
updated: 2026-12-16
project: SwarmAI
status: 已定（XG 2026-12-16：垃圾代码、垃圾设置全部清理，不再造新规则）
---

# SwarmAI 全面清理：删除这一波的分工与取舍

## 0. 依据

五份盘点（都在 SwarmAI Brain 的 `deliverables/hive/` 下）：

| 区域 | 文件 |
|---|---|
| 前端 | `2026-12-15-so_85a7841fa6bb/Outputs/so_85a7841fa6bb/desktop-frontend-cleanup-inventory.md` |
| 设置与开关 | `2026-12-15-so_39797cefd1da/Outputs/so_39797cefd1da/settings-and-switches-cleanup-inventory.md` |
| 技能与说明文字 | `2026-12-15-so_451048efe4ea/Outputs/so_451048efe4ea/skills-text-cleanup-inventory.md` |
| 规则与机制 | `2026-12-15-so_2fc440151fcf/Outputs/so_2fc440151fcf/rules-and-mechanisms-inventory.md` |
| 后端 | `backend-cleanup-inventory.md`（取回任务 `so_0e050dc1056d` 带回，在它的 `deliverables/hive/*so_0e050dc1056d*/` 下） |

每条候选已带 file:line、调用方证据和 D1-D4 判据。删除 run 删之前再 grep 一次确认，删后跑构建和受影响的测试。

## 1. 所有删除 run 共同遵守

1. **不新增任何规则、设置、模式或机制**来替代被删的东西。
2. **用户已存的数据一律不删、不改写**（config.json 键、数据库列与行、状态文件、Brain 条目）：读者忽略旧键，解析器继续接受旧键。
3. 同一候选出现在多份盘点里时，**按它主文件所在的区域**归属（§2），只删一次。
4. 删除让别处变死的代码，顺手一起删；描述被删机制的注释、文档同一提交里改掉。
5. 正在别的 run 里改的部分不碰（§3）。

## 2. 分工（按文件归属，互不重叠）

| 包 | 拥有的文件 | 等什么 |
|---|---|---|
| K1 前端 | `desktop/src/**`、`desktop/scripts/**`、`desktop/tailwind.config.js` | 不等 |
| K2 技能与说明文字 | 产品自带技能目录与工作区技能模板、`AGENTS.md`、`CLAUDE.md`、`backend/context/**`、`docs/` 中描述现状的文档 | 不等 |
| K3 后端（非 gate、非路由） | `backend/core/**`（§2 K5 的除外）、`backend/jobs/**`、`backend/scripts/**`、`backend/hooks/**`、`backend/database/**`、`backend/channels/**`、`backend/main.py` | 后端盘点文件取回 |
| K4 后端路由 | `backend/routers/**` 与只被死路由使用的模块 | K1、K3 |
| K5 规则与 gate | `core/hook_builder.py` 注册的 hook、各 guard / gate 文件、`core/run_protocol/**`、`core/tool_risk.py`、pipeline 技能里描述 gate 的文字 | 审批重设计（`so_e94f1e7dfb53`）与删 Bot 权限层（`so_54fbd57d61b8`）都落地 |

## 3. 不碰（别的 run 正在改）

`core/security_hooks.py` 的 `dangerous_command_gate` 及其规则、`core/permission_manager.py`、`core/bot_change_gate.py`、`core/bots/**`、前端审批卡与 Bot 页、Human settings 里 Bot 相关的项、
`AGENTS.md` 的 Security Architecture 一节、`backend/context/SELF.md` 的 "My Gates" 一段，以及 `docs/design/2026-12-16-approval-model-redesign.md` 列为它要改的一切（含 `sandbox_*` 设置、`core/preserve.py`）。

## 4. 盘点里"要人定"的项，已定

| 候选 | 决定 | 理由 |
|---|---|---|
| 桌面预热池（D2-01） | 删 | 所有启动方式都关着，记录是"净负收益" |
| `feature_checks_block`（D2-22） | 删开关，行为保持现状 | 值从不变 |
| worktree_write_gate"别的仓库 → 开新 run"与 in-place markers（D4-02） | 删规则和 marker 机制，保留 `_origin_from_config` 和 `[worktree] link` | P7、R1：不得为推进 pipeline 而拦原生工作；原地编辑本就是那几条决定想要的默认 |
| aim.json 分发上限（D4-03） | 删预先声明的上限，保留两道过滤 | 发布按需、按目的地规则（SWARMAI.md § My Brain） |
| `expert_budget_gate` 与工具调用上限（D4-06） | 删，`maxTurns` 作为唯一计数器 | P5 要一个计数器，不要两个；这个上限截断真实的审查工作 |
| brain_eval 待审列表（D4-13） | 删 | "没有人工审核队列" |
| 1 小时 CPU 无关的工具强杀（D4-16） | 删；只保留真正判断"无任何进展"的挂起保护 | STEERING #2：超时只用于真挂起，慢是正常的 |
| 聊天消息 90 天 TTL（D4-19） | 删删除逻辑，数据保留 | 按时间删除用户数据（STEERING #20） |
| CDF 每条消息 3 单元上限（D4-21） | 保留 | 注入通道的安全限制 |
| DDD 整文件召回上限（D4-25g） | 只选单元、不截断单元的保留；截断单元的删 | R23 |
| CDF 正则准入（D4-25k） | 保留 | 安全层 |
| 无检查命令的派发拒绝（D4-25l） | 保留 | 已有决定 |
| 渠道 effort 上限（D4-25p） | 删 | STEERING #2：不得有成本上限 |
| 20 MiB 交付物上限（D4-25y） | 删 | 截断真实交付 |
| Inbox 07:00-22:00 拉取时间窗、渠道会话 100 轮上限、`max_daily_agent_tasks` | 删 | 自造规则 / 成本上限 |
| 渠道默认 `enable_mcp=0` | 删这个默认，渠道和其他会话一样带工具 | 自造规则；非 owner 渠道的限制由 `restricted_session_policy` 负责，不变 |
| 推送前要求 eval 全绿（AGENTS.md / CLAUDE.md） | 从推送条件删掉，发版时照旧 | AGENT：eval 不在编码任务里手动跑；STEERING #5 已把验证放到发版 |
| skill-builder 满分门槛、s_evaluate 的 ROI 公式与"永不自动 GO"、loops-health 计数、geo-score 通过线 | 删 | 自造规则 |
| PPTX Maker App、Research App 的 `s_research` | 保留 | XG 选定的 App；要删须他另说 |
| 一次性迁移 `meta_shape_migrate.py`、`brain_cleanup.py`、`migrate_gaps_out_of_ddd.py` | 保留 | 本机还有旧格式数据；先在本机备份后跑完，再另行删除 |
| 老版本安装的迁移代码 | 保留 | 保护升级时的用户数据 |
| `SWARM_RESUME_VIA_QUERY` 合并 | 本波不动 | Windows/Linux 走旧路径，这里无法冒烟测试 |
| `core/tool_risk.py` 的 MCP 动词表 | K5 删（已有决定：MCP 审批按声明） | |

盘点里"需在本机核对"的项（手工设过的 config.json 值、`user-jobs.yaml` 的 `retryable`、旧 ship hold 等）：本波**不删**，留给本机核对后单独处理。

## 5. 顺带发现的 bug

各包修自己区域里的（盘点的 "Bugs seen in passing" 一节），每个单独提交：例如 `jobs.scheduler --enable/--disable` 崩溃、设置接口两个字段不校验、暗色样式跟系统主题而不跟 app 开关、`run_owner_gate` 拒绝 `--help`、`worktree_write_gate` 硬链接检查误拦目录。
