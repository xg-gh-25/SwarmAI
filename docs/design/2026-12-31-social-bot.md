---
title: The Social Bot, one topic for many channels
created: 2026-12-31
updated: 2026-12-31
status: active
---
# The Social Bot: one topic, each channel in its own words

It replaced the publishing Bot of `2026-12-29-publishing-bot.md`, whose engine it keeps: that document stays in force for what this one does not change (the store's rules, checks, drawing, the window, the read side). Code: `backend/bot_plugins/social/`, `desktop/src/botPlugins/social/`.

A Bot for a person who publishes on several platforms. It keeps **one** pool of topics with their evidence, and writes for each channel a post of its own, by that channel's handbook. The person picks the channels, answers what only they know, and publishes.

## What must hold

1. **The evidence is shared, the text never is.** A topic has one core: the claim and blocks of evidence. Each channel's post is written from the core alone, never from another channel's post, and never by shortening one.
2. **A channel that does not fit is left out**, with the reason. No post is forced.
3. **No first-hand material, no post.** A core needs at least one block that only this person could have: a number, a story or steps from their documents, or their answer. Without one the topic waits with at most three questions, and the run takes the next topic.
4. **The person publishes, everywhere.** No code presses publish, likes, follows, or writes a reply. For a reader's comment the Bot gives points and their sources, no text to paste.
5. **No program touches a platform's website unless the person turned that on for that channel.** The way out is by hand, or the platform's own prefilled post window. Filling Xiaohongshu's form in a Chrome window and reading its numbers page stay as they are but are **off** until turned on, also for an installation that has them today; the switch says why (people reported a post hidden as "AI hosting" though they pressed publish themselves).
6. **A platform's rule carries its source and the day it was checked.** It says whether it stops a post or is advice. The writer's text and the checks read the same rule.
7. **Numbers are recorded, not obeyed.** Nothing learned changes the writing without the person's yes. Groups of posts are not compared at all for now: with the few posts of the first months a rule finds differences where there are none (simulated: 18 to 45 % of comparisons of two equal groups).
8. One channel's trouble (a failed run, a refused text, a file that is no JSON) stops no other channel.
9. It serves any person: no name, topic, account or link of one installation in code, tests or texts.

## One Bot

Id `social`, one row in the roster, one page. The row `xiaohongshu` goes; `xiaohongshu`, `x` … are **channels**. `manifest.IDS` is `("social",)`, and a new manifest field `FORMER = {"xiaohongshu": "social"}` keeps the old id reserved (`core.bots.definition`) and is given to the page, so `swarmai://bots/xiaohongshu` opens `social` with that channel: the link takes a `channel` key (`botLink.ts`), and a plugin's page gets it as a prop.

## What is kept

```
Services/social/
  shared/ settings.json  topics.json  run.json       new: what all channels share
  <channel>/ channel.json                             new: the channel's own settings
  <channel>/ comments.json findings.json notes/<id>/  as today
  <channel>/ settings.json topics.json run.json       from before the move: never read again for these, never written
```

- `shared/settings.json`: `lines, sources, use_signals, banned, stance, links, at, enabled, notify, min_score, language` (`language`: the person's own, for topics, questions and messages; `min_score`: 7 in a new installation, a person's own is moved as it is). `stance`: what holds in anything published. `links`: the person's own addresses, the only ones a post may carry. 
- `<channel>/channel.json`: `on, days` (weekdays 0-6 it gets a post), `reader, voice, language, account, window` (false: by hand).
- **The move**, once, at start, when `shared/` is not there and one channel has the old shape: a checked backup first, everything new written under another name and renamed in one step, the old files left as they are.
  - To shared: `lines, sources, use_signals, banned, at, enabled, notify, min_score, language`, and the day the timer last took its turn, so an update on a day that had its post makes no second one. To the channel: `reader, voice, language, account`, `on: true`, every day, `window: false`.
  - Topics: their order and `next` stay. Put away by the person (dropped without a `reason`) → `out` for all channels, never written anywhere by surprise. Dropped by a run (with a `reason`), written, writing → that channel's.
  - Findings: what the person decided stays; comparisons made by code go.
  - `moved` is `null`, `"moving"` or `"failed"`. While old files stand without `shared/`, the Bot is in the roster, its page says what happened and offers "Try again", makes nothing, and set-up answers 409 `not_moved`: a set-up then would hide the old topics for good.

### Shapes

```jsonc
// shared/topics.json, in the order they are written in
{"id": "…", "line": "…", "title": "…", "claim": "…", "sources": ["<source ref>"],
 "from": "sources|person|comments", "comment_ids": [], "created_at": "…",
 "next": false, "out": false,                    // one is next; out: not for any channel any more
 "not_before": null,                             // "not today": a date
 "channels": null,                               // null: every channel that is on; else the person's pick
 "core": null,                                   // or:
   // {"version": 1, "made_at": "…", "blocks": [{"id": "b1", "kind": "number|story|steps|fact|quote|limit",
   //   "text": "…", "holds_when": "…", "from": "<source ref>|signal:<url>|answer:<question id>|person", "own": true}]}   // own: always computed by the server
 "questions": [{"id": "q1", "text": "…", "why": "…", "answer": null, "read": null}],     // at most 3; read: the answer as evidence was taken from it
 "at": {"<channel>": {"state": "writing|written|skipped|dropped", "why": {"code","params"}|null, "note_id": null}}}   // absent: open
// computed for the page: "waits": true when a question is unanswered and no block is `own`; the timer passes such a topic by

// a post is the note of 2026-12-29 with these beside its fields. `form` {cover, title} there stays what it is
{"kind": "pages|posts|film",                      // `posts` is new
 "posts": ["…"],                                  // of `posts`: one text each, 1..6; `title` is then only its name in lists
 "core_version": 1, "blocks": [ {…the blocks it was written from, whole…} ], "template": "<id>", "angle": "…",
 "remark": null,                                  // what the person asked for when it was written again
 "alike": null,                                   // the channel whose post it is too close to
 "sent": [{"n": 0, "url": "https://x.com/…/status/…"|null, "at": "…"}]}
// computed, never stored: "stale": the topic's core has a newer version than the one it was written from;
// "addresses": {"publish": "…", "home": "…", "intent": ["…"|null]}: what the person's browser opens; `intent` has one a text, null for
// one that is out, that a problem stops, or that answers a text whose link nobody pasted

// shared/run.json: the day's work, one at a time
{"id": "…", "by": "timer|person", "topic_id": "…", "timer_day": "2026-12-31", "step": "material|core|plan|channels|done",
 "channels": {"<channel>": {"step": "writing|review|pages|done", "result": "ready|rejected|skipped|failed|null", "reason": {"code","params"}, "note_id": null}},
 "started_at": "…", "ended_at": null, "result": "made|asked|nothing|failed|waiting|null", "reason": null,
 "installing": false, "asked": null}              // the drawing program is being installed; what the person asked for, of one that waits for the model or failed
```

Notes made before stay readable: the new fields are absent, `core_version` null (never stale).

**A post is checked against its blocks.** Its sources are the `from` of the blocks it names, its numbers must stand in their text; the blocks are kept in the note, as a signal's text is today, so an answer of the person or a block they typed is a source like a document (`checks.py`, `Store.resolve` know no such source today and would refuse it). A post without a named block is refused.
A person's change of a core (a block edited, added or taken out, an answer) raises `version`; a post from an older one says "its evidence changed since". Nothing is rewritten by itself. A block that came from an answer follows it: with other words the block says those until the next run reads them, without an answer it goes; one the person edited is theirs and stays, and an answer that was read once is not read again, so what they took out does not come back.

## A channel is a handbook

`bot_plugins/social/handbooks/<channel>/`:

- `handbook.json`: `{"names": {"en","zh"}, "language": "en", "kinds": ["posts"], "ways": ["intent","by_hand"], "count": "each|x", "limits": {"<limit>": {"value": 280, "stops": true, "source": "https://…", "checked": "2026-12-31"}}, "ai_label": {"must": true, "say": {"en","zh"}, "source", "checked"}, "links": "none|own", "publish_url", "home_url", "numbers": ["shown","likes",…], "red_lines": [{"text": {"en","zh"}, "source", "checked"}]}`
- `guide.md`: who reads here and why they stop, how it is said, what is disliked; what is measured and what is only believed stand apart.
- `templates.md`: 3 to 5 templates, each with an id, when to use it, its structure line by line or page by page, how it opens and ends, what makes it fail.

A window (Chrome profile, hosts, driver) stays a declaration in code. Adding a platform: this folder and, only if new, a kind or a way. A test reads every handbook: complete, each limit and red line with a source and a day. The page shows the oldest day a handbook was checked.

The first two are `xiaohongshu` and `x`. `linkedin` and `wechat` (long text) and the video platforms come later; nothing here is built for them beyond the seam, proved by a made-up channel in a test (kind `film`, by hand).

**Kinds.** `pages`: as today. `posts`: 1 to 6 texts, each counted the platform's way (X: a link 23, CJK and emoji 2, else 1), first one stands alone. `film`: a finished film added, as today.
**Ways.** Every address that is opened comes from one function (`channels.address`), which a walk's server replaces, so no walk ever reaches a real platform. `by_hand`: the pictures' folder opened, each text copied by one click, the platform's page opened in the person's own browser, what to tick (the AI label), "It is out" with the post's link if they want. `intent`: X's official window `https://x.com/intent/tweet?text=…&in_reply_to=…`, built by code to that one host; a thread goes out one after another, each next one replying to the link they pasted; without a link the rest is copied. `window`: as today, only when `window` is on; the server refuses upload, open, front and read with 409 `window_off` otherwise, whatever the page shows. The intent carries no picture: a post for X is text in this version, and the page says a picture can be added in X's window.

## The day (`making.py`)

At `at`, once a day, by the rules of today (late start, model unreachable, one at a time). Channels **due**: on, today in `days`, no post made for it today, fewer than three waiting. None due: nothing, and why.

1. **Topic**: `next`, else the first that is not `out`, does not wait for an answer, is past `not_before` and is open for a due channel. New ones are proposed when fewer than five are open, as today, once for all channels.
2. **Core**: a sealed read-only session takes blocks from the topic's documents. Code checks each block: its source was given, its numbers stand there. `own` is decided by code: the block comes from the person's documents or their answer and is a number, a story or steps. None: at most three questions, and the next topic is taken; the run ends `asked` when none is left to take (three are tried). An answer is saved at once and, once every question has one or the person says "write with this", starts a run by the person for the channels due today, after the one that is running.
3. **Plan**: one session sees the core, the due channels' handbooks and what each channel said before, and gives for each channel: write or leave out and why, the template, the angle, the blocks. Two channels get different openings and, where the core has them, different lead blocks.
4. **Each channel**, two at once: writer (its handbook, `stance`, `voice`, only the planned blocks) → reviewer (did not write it) → code checks → pages when the form has them. As today's writer and reviewer, whose shared rules on truth stay one text.
5. **Too alike?** one call without tools reads the posts side by side: same opening, same order of thought, or one the other shortened → `alike` on the later one, said on the page. Nothing is written again by itself.

One message to the person at the end: what is ready where, or the questions.
By hand the person may start it for a topic and for chosen channels, also one that was left out. **Write again**: for one channel, with a remark in their words ("start with the failure"), which goes to the writer above the plan; the new post takes the place of the one that is ready (which goes to "put away"), and a published one is never replaced. One the person sent or changed meanwhile stays, and the new one is what is put away. The rule that a claim is made once counts per channel and leaves out the topic's own posts that were put away.

## Numbers and learning

Reads are stored as today, per channel. The comparison of groups (`learning.refresh`: `MIN_NOTES`, `FACTOR`) goes, with its codes and texts. What stays: questions several readers asked, and the judgment of one post, both `suggested`; a `decided_at` of the person is never overwritten by a later refresh (today `{**was, **f}` does). Only what they said yes to reaches a brief.
A reader's comment gets `points: [{"text", "source"}]` in place of `draft`: what could be said and where it stands. Old drafts are not shown. The page has no button that copies a reply.

## Routes

Everything of one post stays `/api/social/{channel}/…` as today. New, same guards (`_person`, `_reads`, chat where today chat may):

| route | does |
|---|---|
| `GET /api/social` | `{set_up, here, settings, moved, channels: [{id, names, kinds, ways, way, language, limits, count, links, numbers, ai_label, red_lines, checked, set_up, settings, window_state, due}], run, topics: [topic with "stale" where computed], posts: [note row with `channel`: every ready one, those published in the last 30 days, and what the last run's review sent back], questions_open, can_notify, set_aside}` |
| `GET /api/social/{channel}` | one channel in full, as today without topics, run and settings: all its notes (also rejected and put away), comments, findings, totals, `window_state` |
| `POST /api/social/move` | try the move again |
| `POST /api/social/setup` · `PUT /api/social/settings` | the shared settings; setup also `{channels: {<id>: its settings}}` |
| `PUT /api/social/{channel}/settings` | the channel's own; turning a new channel on is this |
| `POST /api/social/settings/change` **chat only** | `{shared?: {…}, channels?: {<id>: {…}}}`, only what changes: checked and kept for the person's approval, nothing written, see "Who changes the settings" |
| `POST /api/social/topics` **chat** · `PATCH /api/social/topics/{id}` | `{line,title,claim,sources}` · `{next?, before?, out?, not_before?, channels?, at?: {<channel>: "open"\|"dropped"}}` |
| `PUT /api/social/topics/{id}/answers` | `{answers: {<question id>: "…"}, write?: true}`; answers at once, see The day |
| `PUT /api/social/topics/{id}/core` | `{version, blocks}`: 409 when `version` is not the stored one; a new or changed block is `from: "person"` |
| `POST /api/social/make` | `{topic_id?, channels?, remark?}`: `remark` with exactly one channel; 409 `published` when its post is out |
| `PUT /api/social/{channel}/notes/{id}` | as today, and `posts`; an unknown field is refused, never dropped |
| `POST /api/social/{channel}/notes/{id}/sent` | `{n, url?}`: this text is out (ways `by_hand` and `intent`; `n` 0 for a form with one text); after the last the note is published. From the first one on the note cannot be dropped, and what is out cannot be edited. `…/state {to: "published"}` is only for `window`, and "take back" as today |
| `POST /api/social/{channel}/notes/{id}/reveal` | opens the folder of its pictures |

`/api/social/{channel}/{setup,settings,topics,make}` of today go, except `PUT …/settings` above. The CLI keeps its commands and has `settings show` and `settings change`; what is about a post takes `--channel`, which the page's prompts always name.

## Who changes the settings

The person decides every one of them. They save on the page, or let a chat type it and approve that change on a card in the chat.

1. The chat runs `settings change` (`settings show` says what stands there). The route checks all of it as a save is checked: what cannot be, a field nobody knows among it, is refused at once with its field and no card. It answers with the one command that asks.
2. That command shows the card: each setting by the page's name for it (`asked.py`, held to `ui.Social` by a test), what stands there now and what will, whole; for the Chrome window also what the page says about it. The card is made in the backend from what was kept, never from what the chat sends beside it.
3. Approved, all of it is written at once or none of it (`Social.save_ahead`), only while each settings file it changes is still as the card said, in every field: a change on the page meanwhile refuses it. One approval writes once, for the chat it was asked in; five minutes unused or a restart end it.

Only a chat in a turn the person sent may ask. A job, a session in a message channel, a turn SwarmAI sent by itself and a task on a Hive get the 403 of the page's routes, which names the command to a chat. A list a chat gives without ids keeps those of the same names and folders: posts and topics hang on them. A platform that was never set up stays off unless the change turns it on.

The general part is `core/approved_change.py`; no other decision of the person's is opened to a chat.

## The page

Three views and the settings: **Today**, **Topics**, **Published**. In the look of the Bots pages.

- **Today** answers: what can I publish now, and what does Swarm need from me. One card a topic: its title, then a row a channel: the channel, what it is ("10 pages", "a thread of 3", "left out: …"), and one button by its way ("Publish" opens the steps; X: "Open in X"), and "write again…", "not for this channel", "not today". The row picked shows its post beside it as readers will see it, edited in place, each text with its count. Open questions come first, answered right there. A run shows which channel is at which step. A post the review sent back stands there with its score and the reviewer's sentence, is read there and can be taken all the same. Nothing today: why, and what comes next.
- **Topics**: the pool in order; a topic opened shows its claim, its evidence with sources, the channels to write for (ticked), where it was already written, "Write now".
- **Published**: per topic, its posts across channels with their numbers and dates; a dash is unknown. Numbers by screenshot or typed; by window only when it is on. The list goes back 30 days; what is out for longer, suggestions, comments worth answering, and what was rejected or put away ("publish anyway", "take back") are on the channel picked here.
- **Settings**: what is shared, then a row a channel: on or off, days, language, reader, voice, account, how it goes out, its red lines with their sources and the day they were checked.

First set-up: the shared part, then the first channel. An installation that was moved sees its Bot as before, one notice: which Bot this is and where another platform is turned on, and that Xiaohongshu now goes out by hand and why.

## What it touches outside the plugin

`core/bots/manifest.py` and `definition.py` (`FORMER`), the roster route, `botLink.ts` and `BotsContent.tsx` (channel in the link and the props), `test_bot_plugins.py`; `core/protected_paths.py`, `core/store_backup.py` and the workspace's ignore list work on `Services/social/` as a whole and stay; the feature walks: `.swarmai/features/fixtures/publish_bot/{seed,serve}.py`, `publish-helpers.ts` and the two publishing specs are rewritten for the new row, the new shapes and the way by hand; the two READMEs' sentence on the publishing Bot. A fresh design page of the window's mechanics is not needed: the old document keeps it.

## Not built now

Replies and finding posts to join (X can only be read through its paid API), LinkedIn and WeChat, films made by the Bot, a post made with Pollinate and handed back, publishing by an API, one approval step apart from publishing (the person's own publish is the approval), "follow up on what does well" and comparing groups of posts (both need more posts than the first months have), pictures for X.

## Parts

| part | files (`backend/bot_plugins/social/`) |
|---|---|
| what all channels share | `store.py` (`Social`: settings, topics, the core, the run), `topics.py`, `move.py` |
| one channel | `channels.py` and `handbooks/`, `notes.py` (`ChannelStore`: posts, comments, findings), `platforms.py` (a window and what a handbook leaves to code) |
| a run | `making.py`, with `evidence.py`, `plan.py`, `writing.py`, `alike.py`; `steps.py` (a sealed session and its answer), `sources.py`, `templates/` |
| one post | `posts.py`, `checks.py`, `cards.py`, `window.py` and `driver/`, `read.py`, `screenshot.py`, `comments.py`, `learning.py` |
| from outside | `service.py` (the timer, one run at a time, the message), `routes.py`, `cli.py`, `asked.py` (a chat's change of the settings and its card), `codes.py`, `plugin.py`, `manifest.py` |

`service.py` alone calls `making.make`; an address is made in `channels.address` alone; what is stored is written by `store.py`, `notes.py` and `move.py` alone.
