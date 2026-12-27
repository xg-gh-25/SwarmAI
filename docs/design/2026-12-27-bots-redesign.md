---
title: The Bots page, and which Bot a message source belongs to
created: 2026-12-27
updated: 2026-12-27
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
- **Only work counts.** The number on the nav card, on the overview and on each Bot is the
  same set of keys (`core/bots/cards`): replies someone waits for, things to do within seven
  days, changes to approve, problems merged unfixed. GitHub and the feeds never add to it.
- **The roster is always in sight**: every Bot with its mark, its name and one line of what it
  has; a quiet Bot takes one line. Groups: work, external, scheduled. The overview comes first.
- **One layout per kind of work**, not one list for all: the Inbox opens the first reply in
  full with the week's dates beside it; a review Bot shows what can be approved, then what was
  merged unfixed; GitHub shows the post and the comment side by side; External Signals is a
  front page of five; the jobs are one table.
- **What is quiet is one line of counts at the end**, opened on demand.
- **Settings are behind the gear** in the bar: settings, wake log, weekly report.
- **A notice sent once per account is one thing to do** (`agenda.batch`).
- **A proposed comment is withdrawn when its thread is closed**; a repository's own build
  notices are kept out of sight.
- **When the model cannot be reached the Bots wait** (`model_gate`) and the page says why.

## Rejected

- Storing the owner on each source: a migration, and items that could end up with none.
- Making the channel Bots full Bots with a definition and wakes: nothing they do needs one.
- A Bot switcher in the bar, or a menu: with twenty Bots nobody sees which ones exist.
- A list and a detail pane for every Bot: every page then reads as a tree of rows.
