---
title: 「What Swarm sees in this chat」面板重做
created: 2026-12-29
updated: 2026-12-29
status: active
---
# 「What Swarm sees in this chat」面板重做

样稿（可点，左下角切换今天的样子、各种情况、中英文和明暗）：`2026-12-29-context-files-in-canvas-mock.html`。内容是示例，
数字是真实量级。样稿是版面和文字的准绳；它里面 Canvas 自己的部分只是示意，以产品现有的 Canvas 为准。

## 为什么

输入框旁图层按钮打开的面板，第一屏是八步「Flow」教程，每次都一样，跟这个对话无关；真正随对话变化的（查到了什么、
带了哪个 Brain）要点进标签页才看见。五个彩色数字互相没有关系，「Budget 150K」没人知道意味着什么。

## 打开它的人要回答的问题，按顺序

1. 一共给了多少，要紧吗？ 2. 为我这句话查到了什么？ 3. 这个对话还有什么特别的？ 4. 每个对话都有什么？ 5. 某一份的原文是什么？

## 位置

面板的右下角贴在按钮正上方（右边缘对齐），一个小尖角指着按钮的中心，看得出它属于这个按钮。它始终在窗口里、左侧导航的
右边、对话标签栏的下面（两条边都在页面上现量，不写死数字），宽 470（对话更窄时跟着变窄），放不下时在里面滚动。

应用缩放（50%–200%）是 `<html>` 上的 CSS zoom：`getBoundingClientRect`、指针位置和 `innerWidth/innerHeight` 是窗口像素，
`left/width` 是缩放后的 CSS 像素，两者混用时，除了 100% 都会错位（120% 时面板顶出窗口）。换算只在
`desktop/src/utils/layoutViewport.ts` 里做；`npm run lint:contract` 不许别处读 `innerWidth/innerHeight`。`vh/vw` 也不能代替：
缩放 150% 时 `60vh` 是窗口高的 90%；浮层在 CSS 里要占窗口的几成时用 `--app-vh` / `--app-vw`（`index.css`）。

## 版面：左边一个目录，右边 Canvas 读

用户 2026-12-29 定的：只有**一个**窄面板，不再有第二个弹窗；点开的内容都在右边的 Canvas 里读，和「产出」「Brain」一致；目录里
每个上下文文件都写文件名。点开前后面板的宽、高和被点的那一行都不动，换的只有 Canvas。

### 面板（从上到下）

- **头**：标题、关闭。下面一行「Find in all of it」。
- **一个大数字**和一句话：全部内容的 token，占模型一次能读的百分之几，有没有删减，里面有没有密码或密钥（查完才写；没查成写没查成和
  「再试一次」）。原来的四段比例条去掉，每组的合计写在组名旁边。
- **目录**，四组，顺序：How Swarm works / You / What it learned / Only in this chat。一行一份：
  - 文件：`SOUL.md`（等宽，永远完整）、平实的名字、加载方式（Whole / Rules only / Month summaries / 只带你共享的部分）、大小；没有整份
    带进来的写 `10.0K of 24K`。放不下时先截平实的名字，不截文件名和大小。
  - 不是文件的（安全和基本信息、查到的、Brain、最近几天……）：只写平实的名字和大小，不用等宽。
  - 「为你这句话查到的」下面每条命中各一行（图标、标题）；没查到时那一行写没有查到。
  - Hive 上较旧的 SwarmAI 不说明加载方式，那一格就空着。
- **脚**：Copy all of it；How it is put together（在面板里展开四句说明，内容不变）。
- 开着的那一份在目录里有底色和左边一道色，鼠标停在上面也不变。焦点在目录里时 ↑↓ 换上一份、下一份，Canvas 跟着换。

点 Canvas 里面不关面板；点对话、按 Escape、点按钮关。Escape 先清搜索，再关面板；Canvas 里的文件留着。换对话时面板关闭。
Canvas 从收起到展开时对话变窄、面板跟着按钮左移，这时被点的那一行的高度不变。

### Canvas 里

走现有的打开方式（`swarm:open-file` → `useCanvasHost` → `FileViewer`），不建第二个阅读器。文件显示为「正在看的文件」，不进产出列表；
现有的目录、查找、编辑、改动、放大、固定、未保存提醒都照旧。只加两样：

1. **给 Swarm 的文字也能打开**（只读）。用在：只带了一部分的文件、放进对话之后又变过的文件、不是文件的部分、Hive 上的对话（那里不打开本机文件，
   但文字是接口给的，可以看）、有密钥的那份。来源是 `GET /chat/{id}/system-prompt` 里那一部分的 `text`（密钥值已遮盖）。它不是工作区里的
   文件：不去 `/workspace/file` 读，不能编辑、不能发出去，给 agent 的 Canvas 快照里写它的名字，不写假路径。
2. **正文上面一条说明**，只有从这个面板打开的才有：
   - 整份：`Swarm gets all of it, 6.4K tokens.`，正文就是文件本身（能不能编辑按现有规则：SOUL / AGENT / SWARMAI / IDENTITY 只读）；
   - 一部分：两段切换「What Swarm gets 10.0K / The whole file 24K」和一句这部分是什么；
   - 变过：「What this chat has / The file now」和一句「This file changed after it went into this chat. New chats get the new text.」；
   - 不是文件：一句「随这条消息给的 / 每个对话都有，不是文件」；
   - 右边：Copy；You 和 What it learned 组的文件还有「Change it in Brain / See it in Brain」。
   - 有密钥而看的是文件那一边：写这个文件里有密钥；变过的文件不写（可能已经删掉了）；
   「查到的」每条命中的标题旁有「Open the chat / Open the file」（本机的对话才有），点命中那一行时滚到它。
   命中的文字谁都可能写过，所以一条不能冒充或改动另一条：它自己的标题排在它的名字之下；没有收尾的代码块、会影响别条的链接地址和脚注，
   整条按原文显示。
3. 密码和密钥还没查完、或没查成时，点文件打开的是给 Swarm 的文字（值已遮盖），不是文件本身。「去 Brain 里改 / 看」打开 Brain 的「上下文文件」。

### 在全部内容里找

打字时大数字和加载方式让位，目录每份写命中数，没有的变淡。开着的那份没有命中时换到第一份有的。Canvas 的查找条带着同样的词打开，写「第几处 / 全部几处」；
↑↓ 和 Enter / Shift+Enter 走到这一份的头尾时进到下一份、上一份。清掉搜索，查找条一起收起。数的和标的是同一份文字：给 Swarm 的文字，
不是文件里没带进来的部分。

## 各种情况

| 情况 | 样子 |
|---|---|
| 没查到 | 「为你这句话查到的」那一行写 Nothing found，点开是搜索词和已让 Swarm 换词再找 |
| 核心文件没进去（`degraded`） | 大数字下面一张红色卡，写哪一份，按钮「Restart this chat」（现有的刷新动作）；目录里那一行保留，标「did not go in」，不能点；合计只算真进去的 |
| 查到密钥 | 红色卡，写遮盖后的开头和在哪个文件；「Show me where」在 Canvas 打开那一份给 Swarm 的文字，滚到那一行并标出，上面的说明条写在标出的那一行 |
| 模型小（占比 ≥ 40%） | 大数字变琥珀色，说明不会删减，但长对话会更早被总结 |
| 还没有数据 / 没读到 | 照旧：一句话；读失败有「再试一次」 |
| Canvas 里有没保存的编辑 | 照 Canvas 现有的规则：先问，不丢编辑 |

同一份东西在目录和 Canvas 里是同一个名字。中英文都写。

## 后端

面板现在只拿到文件清单和一整段 `full_text`，前端不能靠标题去切它（标题可能出现在正文里）。由拼装的一方给出部分：

- `SystemPromptMetadata.parts`：`[{id, group: chat|works|you|learned, name_key, file?, tokens, text}]`，加 `window`（模型一次能读多少 token）。
  固定部分来自 `ContextDirectoryLoader`（每个文件 `render_section` + `section_text`，提示词开头的框架是 `frame`）；
  本对话部分来自每个注入点（session context 的各节、DDD、Project Agent、recall、UI state、dispatched runs），在**注入时**登记，
  不事后解析文本。`total_tokens` = 各部分之和。
- 上下文文件的部分带 `facts`：`load`（`whole` / `rules` / `summaries`；`shared` = 频道里的他人只得到你共享的那部分）、
  `titles`（带了几条标题，最多 `EVOLUTION_ONCE_SHOWN` = 12）、`file_tokens`（没有整份带进来的文件本身多大）、`version`（放进去时文件的
  修改时间和字节数）。`GET /chat/{id}/system-prompt` 读的时候拿它和现在的文件比，不同就带 `changed`；读不到文件时不说变过。由决定形式的地方记录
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
- 保留现有保证：打开面板不触发 recall；每个数据只取一次；会话切换关闭面板。
- 给 Swarm 的文字来自任何地方：在 Canvas 里显示它时不执行、不自动请求任何外部地址（链接要人点，远程图片不自动载入）。

## 不做

不做第二套样式：用 `components/look` 的零件和 `index.css` 的变量，去掉现在写死的颜色和 emoji。旧的 Flow / Files / Looked up / Security / Prompt
标签页和它们的文案一起删掉。原来的阅读窗（`SeesReader`）和只有它用的样式、文案、测试也删掉，不留两条路。
