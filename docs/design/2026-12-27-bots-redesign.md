---
title: The Bots page, and which Bot a message source belongs to
created: 2026-12-27
updated: 2026-12-28
status: active
---
# The Bots page, and which Bot a message source belongs to

Status: in force. Code: `backend/core/inbox/owners.py`, `backend/core/inbox/agenda.py`,
`backend/core/bots/roster.py`, `backend/core/bots/model_gate.py`,
`desktop/src/components/bots/`. It replaces the page layout of
`2026-12-01-bots-entry.md` §5A and the Inbox lanes as pages of `2026-11-20-inbox.md` §7.

## Why

Work messages, GitHub notifications and news feeds shared one list, one count and one Bot. In
one install 92 % of what was open was feed items; the threads waiting on a reply were the
smallest group. Work and settings were pages of the same menu, so opening a Bot meant reading
a navigation tree first. And a Bot that could not reach its model said "online" while every
wake failed.

## What it is

- **A source belongs to exactly one Bot**, computed from its kind (`owners.owner_of`), never
  stored: Slack and mail to the Inbox Bot, GitHub to GitHub Community, the feeds to External
  Signals. The Inbox Bot is made for a work channel only.
- **Two of them are channel Bots** (`roster`): there once a source is connected, with no
  definition, no wake and no message of their own.
- **A connected work channel is always listed.** Without an Inbox Bot (the person deleted it)
  the Inbox shows as a channel Bot does (`roster.inbox_alone`), and what waits there counts.
- **What is put away can be taken back** for a few seconds: it is hidden and uncounted at
  once, and written only when the way back is over (its line went, something else was put
  away, the page or the window was left). Taking it back therefore needs no reverse action on
  the server, and works the same for a reply, a notice, a comment left alone or a question
  answered. "Less like this" on a pick is the one mark kept and taken back on the server.
- **One press, one message**: Cmd/Ctrl+Enter sends the box it is pressed in; the page's own
  shortcut acts only on the item shown large. A send that was not confirmed is said to be
  unsure and stays on the page.
- **What is open changes only by the person**: not when a new message comes, nor when the
  answer to an earlier send does.
- **"Nothing waits" is said only when everything was read.**
- **A reply being written survives** a visit to another Bot or to the settings.
- **Only work counts.** The number on the nav card, on the overview and on each Bot is the
  same set of keys (`core/bots/cards`): replies someone waits for, things to do within seven
  days, changes to approve, problems merged unfixed. GitHub and the feeds never add to it.
- **The roster is always in sight**: every Bot with its mark, its name and one line of what it
  has; a quiet Bot takes one line. Groups: work, external, scheduled. The overview comes first.
- **One layout per kind of work**, not one list for all: the Inbox opens the first reply in
  full with the week's dates beside it; a review Bot shows what can be approved, then what was
  merged unfixed; GitHub shows the post and the comment side by side; External Signals is a
  front page of five; the jobs are one table.
- **What can wait is a row of tiles at the end**, each a name and a count, opened on demand.
- **The overview is by what there is to do, not by Bot**: who waits (the first one large, with
  its draft), what is due, what can be approved, what was merged unfixed. How the pages are
  drawn, and how what can be pressed is seen: `2026-12-28-page-look.md`.
- **Settings are behind the gear** in the bar: settings, wake log, weekly report.
- **A notice sent once per account is one thing to do** (`agenda.batch`).
- **A proposed comment is withdrawn when its thread is closed**; a repository's own build
  notices are kept out of sight.
- **When the model cannot be reached the Bots wait** (`model_gate`) and the page says why.

## Rejected

- Writing at once and reversing on the server: every action needs its own reverse, and a
  reverse can open what something else closed in between.
- Storing the owner on each source: a migration, and items that could end up with none.
- Making the channel Bots full Bots with a definition and wakes: nothing they do needs one.
- A Bot switcher in the bar, or a menu: with twenty Bots nobody sees which ones exist.
- A list and a detail pane for every Bot: every page then reads as a tree of rows.
