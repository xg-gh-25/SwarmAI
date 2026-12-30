---
title: "A review Bot's page: what waits for my approval, and everything it reviewed"
created: 2026-12-30
updated: 2026-12-30
status: accepted, built; what waits is only what the Bot reviewed, and timely (same day, second change)
---
# A review Bot's page: what waits for my approval, and everything it reviewed

Accepted by the person, 2026-12-30, after four rounds on a mockup. It replaces the page of
the first review page (`2026-12-08-bots-review.md` §3.11) and the review part of
`2026-12-27-bots-redesign.md`. It was accepted with a mockup of invented data
(`2026-12-30-review-bot-page-mock.html`); where the two differ, this text holds.

Code: `backend/bot_plugins/review/review_table.py` (the rules), `review_live.py` (what is kept and read),
`review_sources/`, `desktop/src/botPlugins/review/ReviewPage.tsx`, `reviewText.ts`.

Who comes here: the person whose name is on the comments and who approves changes. They ask: what
waits for my approval, and what does the Bot advise? What was reviewed, what did we say, can the
author see it, was it fixed, where is the change now?

**Second change, 2026-12-30.** The person: "Bot 没review 过的 别让我看", and that reviews and the
state of a change must be timely. What this changed is marked in the sections below; the reasons
the page gives for what is not reviewed are in "Still to be reviewed", the times in "Timely".

## The window and the numbers
Everything is the last 7 days (a change that moved on the review site in them). Four numbers in one
row (`Tally`), the number itself underlined, each a button:

| Number | Counts | Pressed |
|---|---|---|
| 等你 Review & Approve | the rows of the first section | goes to it |
| Review 过 | changes with a finished review; note: how many are the person's own | the table shows all |
| 给过 Comments | changes with a comment in the person's name on a line or a problem, the Bot's or their own; note: on how many the author cannot see one | the table shows only these |
| 你 Approve 过 | changes the person approved, any version; note: how many were merged | the table shows only these |

The same number pressed again shows all. The number beside the Bot in the list, the nav and the
overview counts the first section only: a merged problem that is not fixed is told in the table and
counted nowhere. A change opened, merged or cancelled moves between them at the next read.

## 等你 Review & Approve
Every open change with the person in its reviewer list, not their own, whose current version they
have not approved **and the Bot has reviewed**. First what the Bot advises to approve, then
by last update. Per change: title, one line of what it does, the
author, who approved the current version (or: the person approved version n and the author updated
since, approve again), and four labelled facts:

| Fact | Says |
|---|---|
| CR 状态 | below it: version n and how long ago it was updated |
| Bot 看过没有 | 看过第 n 版 (the current one, always) |
| Comments | how many problems, how many not fixed; 没有 |
| Bot 建议 | see below |

Advice, by rule, first match (the existing `advice`, made whole for this page): a problem not fixed → 先别 Approve，等作者修; the review
says it conflicts with a decision or repeats another change → 不要 Approve，方向不对; a required check
failed → 先别 Approve，〈check〉没过; a required check could not run → 先去看看，〈check〉没跑成; else 直接
Approve. So a failed required check is never "直接 Approve"; one still running holds nothing back.
Only 直接 Approve has the filled main button 去 CRUX 批准; else 去 CRUX 看 (for another review site
its own name). The person approves there; nothing approves for them.

## Still to be reviewed
A change that would wait for the person but whose current version the Bot has not reviewed is in no
list, no number, not on the overview and not in the count beside the Bot. One quiet line under the
list tells of them, and opens to their titles with the reason each:

- 还有 2 个，Bot 审完就会列在这里 · 1 个 Bot 审不了 ("2 more: they show here once the Bot has
  reviewed them · 1 the Bot does not review");
- when the Bot itself is what holds them up: 〈why〉，还有 2 个没审, with the button to where the
  person puts it right (the Bot's settings; the model's, when that cannot be reached).

The reason, first match (`review_table`, ``held``; the first three are final):

| Code | 中文 | English |
|---|---|---|
| `too_large` | 这个 CR 太大，Bot 读不全 | This change is too large for the Bot to read whole |
| `failed` | Bot 试过几次都没审成，不再试了 | The Bot tried and could not review it; it does not try again |
| `scope` | 它改的包都不在这个 Bot 审的范围里 | It changes no package this Bot reviews |
| `paused` | Bot 暂停了 | The Bot is paused |
| `confirm` | Bot 的设置改过，等你确认 | The Bot's settings were changed and it waits for your confirmation |
| `sign_in` | Bot 没登录 CRUX | The Bot is not signed in to CRUX |
| `offline` | 现在读不到 CRUX | CRUX cannot be read right now |
| `no_model` | 现在连不上模型 | The model cannot be reached right now |
| `not_started` | Bot 还没启动，设置没做完 | The Bot's setup is not finished, so it has not started |
| `retry` | 上次没审成，Bot 会自动再试 | The last try did not work out; the Bot tries again by itself |
| `new` | 刚更新，Bot 等一会儿再审，作者可能还在改 | Just updated: the Bot waits a moment in case the author is not done |
| `next` | 马上轮到它 | Its turn comes next |
| `unknown` | Bot 还没审，也没有记下原因 | The Bot has not reviewed it yet; no reason was recorded |

`unknown` is left for a change whose wait has been over for half an hour while the Bot is online and
reviews nothing: then no reason is known, and that is what it says. A change that is no longer open
shows its reason in the table only, with two more: 你确认审查范围之前就有了，不补审 (it was closed before
the person confirmed what the Bot reviews) and 它已经取消了，不用审. What is still to come here is
what the Bot takes up: the rule of the page and of the review are one (`2026-12-08-bots-review.md`
§3.6).

**CR 状态**, first match: 已合入 · 已取消 · a required check failed: 〈check〉没过 · approval rules met:
已批准，等合入 · a required check still runs or waits: 〈check〉还在跑 · 等批准. A state that could not
be read says so; it is never guessed. CRUX `get-approval-status` (measured 2026-12-30 on 57
revisions): `approved`; `analyzers[]` with `partner_id`, `required`, `status` one of PASS, SKIPPED,
BLOCKED (waits for another check), WORKING, FAIL, FAULT (it could not run, e.g. the build cancelled
by a newer version: 没跑成); "Dry Run Build" is 构建 to the reader. An approval belongs to one version: asked with an older `revision` it still names who approved that one.

## Review 过的
One table, newest review first, 10 rows, "See more · 还有 n 个" adds 20. No filter but the numbers.
Columns: CR (title; author, or 你自己的 CR, and the id) · Review 时间 · CR 状态 (same words as above)
· Comments (n 条, under it 已发给作者 / 作者看不到 / 不确定发没发出) · 修了没有 (问题还在 / 不确定修没修 /
已修好 / 你说了不跟进, the worst of its problems; — with none) · 谁 Approve 的 (你 first; when it was an
older version, which). A row opens in place: each problem's title, place, text, what the Bot found
in today's code, the author's replies, with 让 Swarm 跟进 / 已经修了 / 不跟进 as today; with none, what
the change does. Then the link to the change (for a draft: 去 CRUX 发给作者). On a narrow page the
columns stand labelled under the title. When the page shows only the approved ones, one the Bot did
not read is there too and says Bot 没看过.

## Gone from the page
Since you last looked, and the folded groups at the end (for you to see, still in review, fixed, no
problem, cancelled, kept in 30 days, tracked). Their code, routes, strings and tests go with them
where nothing else reads them, and so does the folded list of published comments in the settings.
Open questions the Bot asks (escalations, SOP proposals, changed records) stay on top as today.

## Keeps
The page answers from stored records and the background's reads only: opening it waits for no review
site. The background reads stay bounded; a merged or cancelled change with nothing open is
not read again. The head always says when the site was last read, also while it is read again.

## Timely
- **The review.** From a revision being made to its review starting: `stable_after_s`, then at most
  a tick of the runtime. How: `2026-12-08-bots-review.md` §3.7.
- **The state of a change.** The list is read about once a minute, one read for the check and the
  page, so status, version and approvals are about a minute old. A single change is read
  when its row changed, else every 5 minutes, as before (its checks, whether a comment was fixed).
- **Looking at the page** (`POST /{id}/reviews/refresh?look=true`): opening it, and coming back to
  the window (also from the review site after "go and approve"), start a read at once when the last
  is older than a minute. What is shown stays, with what is open in it, until the answer is there;
  the number beside the Bot follows the list.
- **A rate limit** makes every background read of that site quiet for a minute, twice as long each
  time it comes again soon, at most a quarter of an hour (`review_sources/pace.py`).
- **Measured** on made-up hours (`tests/test_bots_review_timing.py`: the real runtime, source and
  store on a clock that jumps; three days of 47 to 66 revisions after a week of 170 reviewed changes, `stable_after_s:
  120`): start of the review p90 15.1 / 19.5 / 22.5 minutes before, 2.8 / 3.0 / 3.5 after; single reads a
  minute 45 / 45 / 48 before, 39 / 38 / 40 after; the list 0.5 times a minute before, 1.5 after.

## As built
- The state of every change comes from one read of the review queue per round, with the cancelled
  ones (`canceled=true`; measured 2026-12-30: status word, version, "Approved by", last update). A
  single change is read only for what the queue does not tell: its checks and rules while it is
  open, the Bot's comments, and once per version who approved it and what the person wrote by hand.
- A comment moves nothing the site tells (its last-update time stays, measured). A comment written
  by hand is seen at the next version, approval or merge, or when the person presses refresh; one
  that has to be fixed is read again every round while it is open.
- A queue that could not be read is said at the head of the page (a new change may be missing); a
  site that is not signed in or limits the calls is left alone for the rest of the round. A
  once-per-version read that failed waits a quarter of an hour, then is tried again.
- Why the Bot did not review a change: "Still to be reviewed". In the table of the approved ones a
  merged or closed change it never read says the same, or, on a source of which it reviews every
  change, that it was there before the person confirmed that (你确认审查范围之前就有了，不补审).
- What the person wrote by hand counts wherever it stands, also at the top of the change; only the
  Bot's own review-level comment is a summary, and an answer under a comment is none. On GitHub
  this is the line comments, a review's own text and the conversation.
- 修了没有 of a row without a problem: 已修好 once the site says so of every comment, else —.
- "A problem" is a comment that has to be fixed (blocking). A change with other comments only says
  how many, and that none has to be fixed; they never hold back 直接 Approve.
- A change last seen open whose state could not be read for three rounds stays in the list, says
  so with the time, and is advised 先去看看 instead of 直接 Approve: a newer version may be out.
- Checks that could not be read do not undo one that failed: the last answer for that version stands
  for three rounds; after that, and on a version whose checks were never read, 先去看看，检查结果没读到
  (not on GitHub, which tells none here).
- 先去看看 also stands, with its reason, where the person's own comments were not all read (a
  blocking one may stand) and where the site did not tell which version is the newest. So 直接
  Approve is said only of what was really read.
- GitHub tells no checks and no approvals of an older head: the page says the checks are not known.
  An approval there holds until it is dismissed, as on the site.
- 让 Swarm 跟进, 已经修了 and 不跟进 are written at once and taken back in the same place (其实没修好);
  they stand on a problem that was merged, as before.
