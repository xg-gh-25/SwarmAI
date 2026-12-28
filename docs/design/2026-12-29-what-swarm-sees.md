---
title: 「What Swarm sees in this chat」面板重做
created: 2026-12-29
updated: 2026-12-29
status: active
---
# 「What Swarm sees in this chat」面板重做

样稿（可点，左下角切换各种情况和明暗）：`2026-12-29-what-swarm-sees-mock.html`。内容是示例，数字是真实量级。

## 为什么

输入框旁图层按钮打开的面板，第一屏是八步「Flow」教程，每次都一样，跟这个对话无关；真正随对话变化的（查到了什么、
带了哪个 Brain）要点进标签页才看见。五个彩色数字互相没有关系，「Budget 150K」没人知道意味着什么。

## 打开它的人要回答的问题，按顺序

1. 一共给了多少，要紧吗？ 2. 为我这句话查到了什么？ 3. 这个对话还有什么特别的？ 4. 每个对话都有什么？ 5. 某一份的原文是什么？

## 版面（一页，没有标签页）

- **头**：标题、`Read it all`、关闭。
- **一个大数字**（全部内容的 token）和一句话：占模型一次能读的百分之几；输入框旁的百分比还包括对话和工具。
  下面一条四段的条：This chat / How Swarm works / You / What it learned，段上写名字和大小，点了滚到那一段。
  最窄的一段也要写得下名字（最小宽度，不截断）。
- **安全一行**：打开就查（`security-scan` 实测约 60ms），写结论；旁边 `How it is put together` 展开四句说明（取代 Flow）。
- **Looked up for your message**（唯一的着色卡 `lk-focus`）：搜索词用逗号隔开的普通文字；每条命中一行，标题、来源、日期。
- **Also only in this chat**：小块：Brain、最近几天、可开启的工具、派到 Hive 的任务、其他对话、Swarm 的近况、此刻的屏幕。
  只显示这个对话真有的。
- **In every chat**：三组整宽叠放，左边组名，右边一行三个文件：平实的名字、文件名、大小。放不下时文件名整个不显示，不截断。
  「You」「What it learned」各有一个去 Brain「What every reply carries」的入口。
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
- 会话上下文只在第一次发送时带入，但模型一直看得到：之后的轮次不能让它从面板消失。每个 id 保留最近一次送到的那份。
- 事件流里的 `system_prompt_metadata` 已经带 `full_text`，不要再带一份 `parts` 的文本：事件给 id / 名字 / 大小，文本由
  `GET /chat/{id}/system-prompt` 打开时取。先量现在这个事件多大；`full_text` 若只有这个面板在用，也从事件里拿掉。
- `security-scan` 每条命中带上所在部分的 `part` 和行号，值照旧遮盖。
- 保留现有保证：打开面板不触发 recall；每个数据只取一次；会话切换关闭面板；Escape 先关阅读窗再关面板。

## 不做

不做第二套样式：用 `components/look` 的零件和 `index.css` 的变量，去掉现在写死的颜色和 emoji。旧的 Flow / Files / Looked up / Security / Prompt
标签页和它们的文案一起删掉。
