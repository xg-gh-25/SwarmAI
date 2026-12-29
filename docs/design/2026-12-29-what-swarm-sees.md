---
title: 「What Swarm sees in this chat」面板重做
created: 2026-12-29
updated: 2026-12-29
status: active
---
# 「What Swarm sees in this chat」面板重做

样稿（可点，左下角切换各种情况和明暗）：`2026-12-29-what-swarm-sees-mock.html`。内容是示例，数字是真实量级。
样稿里「每个对话都有」的三个小网格已由下面的「上下文文件」列表取代，以本文为准。

## 为什么

输入框旁图层按钮打开的面板，第一屏是八步「Flow」教程，每次都一样，跟这个对话无关；真正随对话变化的（查到了什么、
带了哪个 Brain）要点进标签页才看见。五个彩色数字互相没有关系，「Budget 150K」没人知道意味着什么。

## 打开它的人要回答的问题，按顺序

1. 一共给了多少，要紧吗？ 2. 为我这句话查到了什么？ 3. 这个对话还有什么特别的？ 4. 每个对话都有什么？ 5. 某一份的原文是什么？

## 位置

面板的右下角贴在按钮正上方（右边缘对齐），一个小尖角指着按钮的中心，看得出它属于这个按钮。它始终在窗口里、左侧导航的
右边、对话标签栏的下面（两条边都在页面上现量，不写死数字），最宽 880，放不下时在里面滚动。

应用缩放（50%–200%）是 `<html>` 上的 CSS zoom：`getBoundingClientRect`、指针位置和 `innerWidth/innerHeight` 是窗口像素，
`left/width` 是缩放后的 CSS 像素，两者混用时，除了 100% 都会错位（120% 时面板顶出窗口）。换算只在
`desktop/src/utils/layoutViewport.ts` 里做；`npm run lint:contract` 不许别处读 `innerWidth/innerHeight`。`vh/vw` 也不能代替：
缩放 150% 时 `60vh` 是窗口高的 90%；浮层在 CSS 里要占窗口的几成时用 `--app-vh` / `--app-vw`（`index.css`）。

## 版面（一页，没有标签页）

- **头**：标题、`Read it all`、关闭。
- **一个大数字**（全部内容的 token）和一句话：占模型一次能读的百分之几；输入框旁的百分比还包括对话和工具。
  下面一条四段的条：This chat / How Swarm works / You / What it learned，段上写名字和大小，点了滚到那一段。
  最窄的一段也要写得下名字（最小宽度，不截断）。
- **安全一行**：打开就查（`security-scan` 实测约 60ms），写结论；旁边 `How it is put together` 展开四句说明（取代 Flow）。
- **Looked up for your message**（唯一的着色卡 `lk-focus`）：搜索词用逗号隔开的普通文字；每条命中一行，标题、来源、日期。
- **Also only in this chat**：小块：Brain、最近几天、可开启的工具、派到 Hive 的任务、其他对话、Swarm 的近况、此刻的屏幕。
  只显示这个对话真有的。
- **Context files（上下文文件）**：一张整宽的列表，一个文件一行，仍分三组（颜色和去 Brain 的入口不变）。三列：
  - 文件：`SOUL.md`，等宽字体，永远完整显示，旁边是平实的名字；
  - 加载方式：整份 / 只带规则：反复犯的错给全文，其余给最近 12 条标题 / 只带月度摘要；
  - 大小：这个对话里的 token；没有整份带进来的还写文件本身多大（`850 of 179K`，`850 / 全文 179K`）。

  标题旁写个数和合计（`11 files, 78.6K tokens in every chat`），等于各行写出来的数之和（按显示的十分之一 K 相加，照着加
  就能对上）；有文件没放进去时，旁边用红字写几个。阅读窗里同一份文件写同样的大小和加载方式。「安全和基本信息」不是文件：放在列表下面，
  不计入个数和合计。点一行打开阅读窗。窄的时候（旁边开着 Canvas）加载方式放到名字下面。
  这种对话里本来就不带的文件不列出；Hive 上较旧的 SwarmAI 不说明加载方式，那一行就不写。
- **阅读窗**（取代原来的整段大窗）：左边是全部部分的目录和大小，按组分；右边是那一份的原文（渲染 markdown）。
  上方「Find in all of it」：目录显示每份的命中数，没有命中的变淡，原文高亮。Copy / Copy all。
  点「查到的」某条：每条是自己的一块，标题和列表里一致，点的那条有标记，带「打开对话 / 打开文件」。

## 各种情况

| 情况 | 样子 |
|---|---|
| 没查到 | 那张卡写「Nothing found」、搜索词、已让 Swarm 换词再找 |
| 核心文件没进去（`degraded`） | 红色卡在最前，写哪一份，按钮「Restart this chat」（现有的刷新动作）；那一行保留，标「did not go in」；数字只算真进去的 |
| 查到密钥 | 红色卡，写遮盖后的开头和在哪一份；「Show me where」打开阅读窗、滚到那一行并标出（遮盖显示） |
| 模型小（占比 ≥ 40%） | 大数字变琥珀色，说明不会删减，但长对话会更早被总结 |
| 还没有数据 | 一句话：下一条消息会拼好它 |

同一份东西在块、目录、标题里是同一个名字。中英文都写。

## 后端

面板现在只拿到文件清单和一整段 `full_text`，前端不能靠标题去切它（标题可能出现在正文里）。由拼装的一方给出部分：

- `SystemPromptMetadata.parts`：`[{id, group: chat|works|you|learned, name_key, file?, tokens, text}]`，加 `window`（模型一次能读多少 token）。
  固定部分来自 `ContextDirectoryLoader`（每个文件 `render_section` + `section_text`，提示词开头的框架是 `frame`）；
  本对话部分来自每个注入点（session context 的各节、DDD、Project Agent、recall、UI state、dispatched runs），在**注入时**登记，
  不事后解析文本。`total_tokens` = 各部分之和。
- 上下文文件的部分带 `facts`：`load`（`whole` / `rules` / `summaries`；`shared` = 频道里的他人只得到你共享的那部分）、
  `titles`（带了几条标题，最多 `EVOLUTION_ONCE_SHOWN` = 12）、`file_tokens`（没有整份带进来的文件本身多大）。由决定形式的地方记录
  （`ContextDirectoryLoader.render_section`），界面不按文件名猜。整份文件的大小按版本（修改时间和字节数）只估一次：
  700 KB 的 TIMELINE.md 估一次要 10–40ms。
- 会话上下文只在第一次发送时带入，但模型一直看得到：之后的轮次不能让它从面板消失。每个 id 保留最近一次送到的那份。
- 事件流里的 `system_prompt_metadata` 已经带 `full_text`，不要再带一份 `parts` 的文本：事件给 id / 名字 / 大小，文本由
  `GET /chat/{id}/system-prompt` 打开时取。先量现在这个事件多大；`full_text` 若只有这个面板在用，也从事件里拿掉。
- `security-scan` 每条命中带上所在部分的 `part` 和行号，值照旧遮盖。
- AWS Secrets Manager 里一个密钥的**名字**不是密钥：`arn:aws:secretsmanager:…:secret:<名字>` 整段不报；单独的名字
  （`team/db/orders-main-Ab3dEf`：用 `/` 分开的普通词，末尾 `-` 加六位）写在 `secret` / `credentials` 后面时也不报。
  base64 里没有 `-`、它的 URL 写法里没有 `/`，所以真的 AWS 密钥不会是这个形状。只有「正好是名字，加上收尾的标点」才不报：
  后面还接着别的东西（`?password=…`、`=…`）就整个照报；同样形状的值写在 `password`、`--password`、`token` 等后面也照报。
- 保留现有保证：打开面板不触发 recall；每个数据只取一次；会话切换关闭面板；Escape 先关阅读窗再关面板。

## 不做

不做第二套样式：用 `components/look` 的零件和 `index.css` 的变量，去掉现在写死的颜色和 emoji。旧的 Flow / Files / Looked up / Security / Prompt
标签页和它们的文案一起删掉。
