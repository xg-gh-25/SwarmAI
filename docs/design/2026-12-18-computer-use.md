---
title: Computer use — SwarmAI 看屏幕、操作本机 app、语音入口，一等能力
date: 2026-12-18
created: 2026-12-18
updated: 2026-12-28
project: SwarmAI
status: v1 — 架构已认可（2026-12-18），待 pipeline 执行
related: SECURITY-BASELINE.md · core/tool_risk.py · core/mcp_declarations.py · core/ui_actions.py · core/voice_transcribe.py · core/media_tools.py
---

# Computer use：看屏幕、操作本机 app、语音入口

## 0. 目标与验收

把「看屏幕 + 操作本机 app + 语音」做成 SwarmAI 的一等能力（④Capabilities），而不是装一个第三方 MCP。

验收（全部成立才算完成）：

1. 用户在 Capabilities 里装上并授权「电脑操作」；非 macOS 用户看到清楚的「暂不支持」，不是坏掉的按钮。
2. 一句话（打字或按住快捷键说）就能完成「在 Notes 里新建一条，写 X」。
3. 模型只走 SwarmAI 现有的 Bedrock 路径，没有任何第二个模型提供方。
4. 任何按键都落不到目标 app 以外的地方；终端、系统设置、Keychain、SwarmAI 自己一律不能被操作。
5. 发送、删除、付款、登录这类动作，没有用户在审批卡片上点同意就不执行。
6. 操作结束，前台还给用户原来的 app。
7. 有本机 e2e 验证（macOS 真机），不只是单测。

## 1. 为什么是这个形态：实测结论

2026-12-17/18 在一台公司管理的 macOS（双屏）上实测了三条路线，结论决定了这份设计：

| 路线 | 结果 | 原因 |
|---|---|---|
| 独立驱动（每个窗口给元素表+截图，默认后台操作） | 不能运行 | 公司管理的 Mac 上终端安全软件按程序拦截，驱动一调用就被拦。所有受管设备的用户都会碰到 |
| 自带规划循环的语音 agent（截图 → 模型写指令 → 执行） | 6 轮内没完成「Notes 新建」 | 它只截一块屏幕；不预先选定目标 app 时只看整屏，目标 app 被挡住或在另一块屏幕上就看不见，于是反复「打开 Notes」。引导页也没有 Bedrock 选项，界面把我们的转接层显示成另一家提供方 |
| peekaboo（CLI，按 app 名找窗口） | 字打进了用户正在用的 chat 输入框 | `type` / `hotkey` 即使带 `--app X --no-auto-focus`，按键仍发给当前有键盘焦点的 app。提示里写的「不准碰 SwarmAI 窗口」没有任何代码拦，所以没挡住 |

由此得到三条设计原则：

- **不追求「完全后台」。** 能可靠工作的方式是明确地借用前台几秒：切到目标 app、操作、还回去。
- **安全规则只能写在工具层的代码里**，写在提示或 skill 里拦不住。
- **大脑是 SwarmAI。** 只有 SwarmAI 的会话有记忆和上下文（「把今天写给 Daniel 的那段贴进去」）；第三方 agent 自带的循环不知道这些。

## 2. 架构

```mermaid
flowchart LR
  subgraph IN["入口"]
    V["按住全局快捷键说话"]
    T["在任一 chat tab 打字"]
  end
  V --> ASR["语音转写<br/>可换引擎"]
  ASR --> S
  T --> S
  subgraph BRAIN["SwarmAI 大脑（Bedrock）"]
    S["主会话<br/>记忆 · skill · Brain"] --> R{"在哪做？"}
    R -->|本机 app| CU["电脑操作 sub-agent<br/>快模型 · 看 → 做 → 读回效果"]
    R -->|网页| WB["网页操作"]
  end
  subgraph GUARD["swarm_computer 工具层（规则在代码里）"]
    G1["① 目标检查"] --> G2["② 借前台"] --> G3["③ 按键前查前台"] --> G4["④ 会发出去的动作要审批"]
  end
  CU --> G1
  G4 --> PK["peekaboo（钉版本）"]
  WB --> PW["Playwright MCP --extension<br/>用户已登录的 Chrome"]
  PK --> APP["目标 app"]
  PW --> WEB["网页"]
  APP --> DONE["还回前台 · 浮条显示结果"]
  WEB --> DONE
```

## 3. 组件

### 3.1 `swarm_computer`：受保护的工具层（新，`backend/core/computer_use/`）

进程内 SDK MCP server，做法与 `core/ui_actions.get_ui_mcp_server` 相同；在 `prompt_builder` 里与 `swarm_ui` 同一处注册，条件 = `offers_ui_tool(...)` 为真 **且** 运行在 macOS 桌面后端（不在 Hive、Elastic Workers、channel 会话、无人值守的自动运行里注册：那里没有人在屏幕前，也没有用户的 app）。

工具（名字是 MCP 工具名，参数都显式带目标 app）：

| 工具 | 作用 | 声明（`PRODUCT_DECLARATIONS`） |
|---|---|---|
| `observe(app)` | 目标 app 窗口截图 + 带编号的辅助功能元素表；记下这张元素表供后续检查用 | read |
| `act(app, element, action)` | 对元素做 press / focus / set_value（优先走辅助功能，不模拟按键） | write_local |
| `type(app, element, text)` | 往元素里写字：能设值就设值，不能才模拟按键 | write_local |
| `press(app, keys)` | 快捷键 | write_local |
| `act_confirmed(app, element, action, why)` | 对「会发出去」的元素做动作；只能走这个 | **external**（走现有 `external_approval_gate` 审批卡片） |
| `stop()` | 结束借用、还回前台 | write_local |

`_PRODUCT_SERVERS` 加 `swarm_computer` 的识别规则（`type == "sdk"`，与 `swarm_ui` 相同）。`tests/test_mcp_approval_by_declaration.py` 要求每个新工具都在声明表里。

**四道检查（`guards.py`，确定性，每个动作都过）：**

1. **目标检查。** 目标 app 的 bundle id 在拒绝名单里就拒绝：终端类（Terminal、iTerm2 等）、系统设置、Keychain Access、密码管理器、SwarmAI 自己。名单是数据文件，按 bundle id 判断，不按显示名。
2. **借前台（lease）。** 一次任务的第一个写操作开始借用：记下当前前台 app → 激活目标 app → 发 `computer_lease` 事件（`{state: "active", app, session_id}`，走现有 SSE / ui_command 通道）让桌面端显示浮条和停止键。`stop()`、任务结束、出错、或用户按停止，都会结束借用：重新激活原来的 app，发 `{state: "ended"}`。借用有最长时限（真挂死才触发的保护，不是业务上限）。
3. **按键前查前台。** `type` / `press` / 模拟点击之前，读一次当前前台 app 的 bundle id；不等于目标就拒绝，并结束借用。能用辅助功能设值（`set_value`）或按（`press`）时不模拟按键。
4. **会发出去的动作。** `act` 收到的元素，用最近一次 `observe` 的元素表解析出角色和名字，过一张规则表（多语言：send / submit / post / reply / delete / remove / pay / purchase / buy / sign in / log in / 发送 / 提交 / 回复 / 删除 / 付款 / 购买 / 登录……；数据文件）。命中就拒绝，并告诉模型改用 `act_confirmed`；`act_confirmed` 声明为 external，由现有审批卡片问用户，卡片上带 app、元素名、动作、`why`。元素表里找不到这个元素（不能确定它是什么）、元素没有名字（只有图标字体的图形或看不见的字符也算没有），也按命中处理。
   - **读不懂的名字也算命中。** 名字里只要有一个字母属于「规则表里一个词都没有」的文字系统（例如希腊文、阿拉伯文、高棉文），就没人能说清它是做什么的，按命中处理；拒绝信息和审批卡片会直说「SwarmAI cannot read the name …」。哪些文字系统算读得懂，由规则表里的词本身推出，不另外维护名单；数字、符号不算字母。文本输入框照旧不算。
   - **匹配方式。** 中、日、韩、泰、老挝、高棉、缅甸文的词在名字的任意位置匹配（「ลบ」能匹配「ลบไฟล์」），除非后面紧跟元音或声调符号、使词尾字母属于下一个音节（「อัลบั้ม」是「相册」，不算），其他文字按整词匹配。含有规则词的日常标签（印尼语收件箱「Kotak Masuk」里的「masuk」是「登录」）列在数据文件的 `ordinary_phrases`，匹配前先从名字里去掉。
   - **词表覆盖的语言：** 英、中、日、韩、西、法、德、葡、意、俄、越南、印尼、马来、土耳其、波兰、荷兰、乌克兰、泰、印地。
   - **仍然存在的限制。** 没列出、但与已列语言共用字母的语言（瑞典语、捷克语、塞尔维亚语、马拉地语……）看起来就是一个普通名字，会直接放行；只能靠把它的词加进表里解决。

**停止。** 后端提供 `POST /api/computer/stop`（带调用方凭证），结束当前借用并让正在执行的工具调用立即返回「用户已停止」。桌面端的停止键和浮条上的 Stop 按钮调它。

**执行后端（`backends/peekaboo.py`）。** 只有这一个实现，接口留给以后的平台：`observe / press / set_value / type_keys / hotkey / activate / frontmost`。peekaboo 钉版本，首次启用时下载、校验 SHA-256，装到 `<app data>/computer_use/<pin>/`，模式照 `core/media_tools`（pins、`ready.json` 最后写、整目录 rename）。不依赖用户自己装的 peekaboo。

### 3.2 命令拦截（`dangerous_command_gate`）

Bash 里直接让 peekaboo 发输入的命令一律拒绝：`peekaboo` 的 `click / type / press / hotkey / paste / drag / scroll / swipe / move / menu / dialog / dock / space / app / window / run / agent`，不论路径写法（`peekaboo`、`/opt/homebrew/bin/peekaboo`、SwarmAI 自己装的路径）。只读的 `see / image / list / permissions / capture` 放行。依据是解析出的命令，不看模型说法。这条对所有用户都成立：它防的是按键打进错误的 app、清掉用户正在写的东西。

### 3.3 `s_computer-use` skill（新）并删除 `s_peekaboo`

- 什么时候用：要操作本机 app 时；一次性截图也在这里（`observe`）。
- 怎么用：派一个快模型 sub-agent 跑「observe → act/type → observe 读回」循环，步数有上限，到上限停下来说明卡在哪。
- 路由表：本机 app → `swarm_computer`；网页 → `s_browser-agent`（3.4）；文件/数据 → 直接用工具，不走 UI。
- 只在本机：这类任务不派到 Hive（Hive 上没有用户的 app，也不注册这个工具）。
- 删除 `backend/skills/s_peekaboo/`，grep 并改掉所有引用（`s_browser-agent` 的 NOT FOR、TOOLS 指引等）。

### 3.4 网页：`s_browser-agent` 两种模式

- **登录态模式**：Playwright MCP `--extension`（接管用户自己的 Chrome，用户在扩展里选可操作的标签页，`--background` 不抢焦点）。catalog 的 Playwright 条目加这个预设。只在本机。
- **独立浏览器模式**：现有的 Playwright 脚本（新开浏览器、无登录态），本机和 Hive 都能用。
- 判断规则写进 skill：要用户登录态 → 登录态模式，且这个任务不能派到 Hive；不需要 → 独立浏览器。**Hive 上的 Chrome 不是用户的 Chrome，没有用户的 cookie 和 SSO 会话。**

### 3.5 语音入口（桌面 + 后端）

- **全局按住说话**：桌面壳用 Tauri global-shortcut 插件注册一个快捷键（设置里可改），任何 app 在前台时都能按住说话。录音复用现有语音对话的采集，送 `POST /api/chat/transcribe`。
- **固定的「语音」会话**：转写出的文字送进一个固定会话（没有就建），所有语音任务的过程都在这里回看，不占用户正在用的 tab。
- **浮条窗口**：透明、置顶、不抢焦点的小窗口，显示 听到 → 识别出的文字 → 正在操作 X（来自 `computer_lease`）→ 结果，带 Stop 按钮；借用期间桌面壳另外注册一个停止快捷键（只在借用期间注册，不常驻占键；系统不让注册时浮条直说这个键用不了，用按钮停）。
- **转写引擎可换**：`core/voice_transcribe` 抽出引擎接口，现有 Amazon Transcribe 为一个实现；新增本机离线实现（sherpa-onnx + SenseVoice-Small，模型首次使用时按钉版本下载并校验）。默认引擎由实测决定（用户录的中英混说命令，比较英文词错误率和松开到出字的时间），附 `scripts/stt_bakeoff.py`（读一个 wav + 期望文本的目录，输出每个引擎的结果）。

### 3.6 Capabilities 条目

- 「电脑操作」卡片：macOS 才显示安装；安装 = 下载钉版本 peekaboo + 打开系统设置对应页面让用户授权（屏幕录制、辅助功能）+ 自检（往一个测试窗口写字再读回，确认前台被还回）。
- catalog 加 `platforms` 字段（所有条目都能用）；当前平台不在列表里时显示「暂不支持你的系统」，不显示安装按钮。

## 4. 验证计划

**必须成立的不变量（收尾时跑这一组）：**

1. 前台不是目标 app 时，`type` / `press` 一个按键都不发（单测：伪造 frontmost 返回别的 bundle id）。
2. 拒绝名单里的 app，任何写工具都拒绝。
3. 命中「会发出去」的元素（包括名字读不懂的），`act` 拒绝；`act_confirmed` 被声明为 external（`tool_risk.decide` 返回 EXTERNAL）。
4. 借用结束（正常、出错、停止、超时四条路径）都会激活原 app 并发 `ended` 事件（每条路径一个强制执行的测试）。
5. Bash 里的 peekaboo 输入类命令被拒、只读命令放行（各种路径写法）。
6. 非 macOS 或 Hive 会话不注册 `swarm_computer`。
7. 转写引擎接口：两个引擎都能被选中，选不中的引擎不加载。

**本机 e2e（macOS 真机，有人在场）：**

- Notes 新建一条再用 AppleScript 读回；结束后前台是开始时的 app。
- 泄漏测试：TextEdit 里开一个有内容的文档在前台，目标是 Notes，执行 `type` —— TextEdit 文档内容不变。
- Slack 给自己私信：出现审批卡片，拒绝则不发。
- 按住快捷键说一句 → 浮条状态依次出现 → 语音会话里有记录。
- 登录态网页：装上 Playwright 扩展后，读一条只有登录才看得到的内容。

## 5. 执行计划

| 部分 | 内容 | 等谁 | 在哪跑 |
|---|---|---|---|
| R1 | 3.1 + 3.2 + 3.3 + 3.4 + 3.6（后端、skill、catalog、命令拦截） | 不等 | Hive pipeline（不变量 1–6 用伪造后端在 Linux 上可测） |
| R2 | 3.5 语音入口（桌面壳、浮条、固定会话、可换转写引擎、bakeoff 脚本） | 不等；与 R1 共享的只有 `computer_lease` 事件和 `/api/computer/stop` 的形状（本文 3.1 已定） | Hive pipeline |
| L1 | 本机 e2e（第 4 节）+ 用户录音选默认转写引擎 | R1、R2 落地并重建 | 本机，用户在场 |

R1 与 R2 改的文件不重叠：R1 在 `core/computer_use/`、`core/security_hooks.py`、`core/mcp_declarations.py`、`prompt_builder.py`、`skills/`、`desktop/resources/mcp-catalog.json`、Capabilities 前端；R2 在 `core/voice_transcribe.py`、`routers/`（语音会话）、`desktop/src-tauri/`、桌面浮条组件。浮条显示 `computer_lease` 事件的部分在 R2，事件的发送在 R1。

## 6. 不做什么

- 不集成自带规划循环的第三方 agent，不做模型转接层。
- 不追求目标 app 不在前台时的操作。
- 不把电脑操作或登录态网页任务派到 Hive。
- Windows / Linux 第一版不提供执行后端，只显示不可用。
