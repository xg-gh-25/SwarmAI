---
title: The Bots page, and which Bot a message source belongs to
created: 2026-12-27
updated: 2026-12-28
status: active
---
# The Bots page, and which Bot a message source belongs to

Status: in force. Code: `backend/core/inbox/owners.py`, `backend/core/inbox/agenda.py`,
`backend/core/inbox/trends.py`, `backend/core/inbox/heat.py`, `backend/core/bots/roster.py`, `backend/core/bots/model_gate.py`,
`backend/core/bots/review_table.py`, `backend/core/bots/review_live.py`,
`backend/core/bots/review_after_merge.py`,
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
- **An item follows what happens after it arrived** (`core/inbox/follow_up.py`,
  `2026-11-20-inbox.md` §11.6): answered in another place or with a reaction it goes, and stands
  in "You already answered" with where, when and "Still open", which is written at once and never
  undone by the same answer. When others wrote on, its sentence, date and draft are made again;
  a draft from before is never offered. It says when it was last checked, or that its channel
  cannot be read.
- **A group is no person waiting.** Only a message that names the person can wait for a reply.
  What a group said is one row in "Groups lately", after what waits and what is due: who, how
  many messages, a few lines, "Seen". It is in no number, here or on the overview.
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
- **A page opens at once, whatever else the app is asking.** A web view opens six connections to
  one host name, and a page used to wait behind every poll that held one. All reads of the app
  go through one place (`services/reads`): what the page on screen shows is sent at once; what
  is read whether or not anybody looks (the runs, the plans, the fleet, the counts, what the nav
  reads ahead) has two connections and waits while the page loads; a read whose page was left
  is given up. The streams of chats being written go to the backend's other loopback name
  (`services/streams`), so they never take a read's connection.
- **An answer carries what is shown.** A Bot's detail has its state and what waits; its wakes
  come a page at a time (`/wakes`) and its weekly report with the report (`/report`). A quiet
  item comes without its text, which is read when it is opened. The runs list carries what a row
  shows, as a table the desktop asks for (`?table=1`; the CLI gets whole rows); the rest of a run
  is read with its page (`core/swarm_out_answer`). The Brain list is answered from its last
  result and read again behind it; after the person changed an entry it is read anew.
- **Who a reply goes to never holds the page up**: the recipient the draft was written for shows
  with the draft; the channel is asked when the person starts to write, and again as it is sent.
  Someone else than was shown is shown first: that press sends nothing (`2026-11-20-inbox.md` §8).
- **A page that stands still leaves one line in the app's log** (`services/pageWatch`): which
  page, what blocked it or which reads it waited for, how long, how many connections were held.
- **A reply being written survives** a visit to another Bot or to the settings.
- **Only work counts.** The number on the nav card, on the overview and on each Bot is the
  same set of keys (`core/bots/cards`): replies someone waits for, things to do within seven
  days, changes to approve, problems merged unfixed. GitHub and the feeds never add to it.
- **The roster is always in sight**: every Bot with its mark, its name and one line of what it
  has; a quiet Bot takes one line. Groups: work, external, scheduled. The overview comes first.
- **One layout per kind of work**, not one list for all: the Inbox opens the first reply in
  full with the week's dates beside it; a review Bot shows what can be approved, then what was
  merged unfixed; GitHub shows the post and the comment side by side; External Signals is a
  front page (below); the jobs are one table.
- **What can wait is a row of tiles at the end**, each a name and a count, opened on demand.
- **The overview is by what there is to do, not by Bot**: who waits (the first one large, with
  its draft), what is due, what can be approved, what was merged unfixed. How the pages are
  drawn, and how what can be pressed is seen: `2026-12-28-page-look.md`.
- **Settings are behind the gear** in the bar: settings, wake log, weekly report.
- **A notice sent once per account is one thing to do** (`agenda.batch`).
- **A proposed comment is withdrawn when its thread is closed**; a repository's own build
  notices are kept out of sight.
- **When the model cannot be reached the Bots wait** (`model_gate`) and the page says why.

## External Signals: what is moving, what is rising, what is new

The page answers three questions each morning, in this order: which trends are moving (3 to 5
picks, chosen once a day by one model call), which repositories are rising and which models are
new (two lists of at most eight rows over the last 7 days, made without a model). Nothing on it
is counted as new.

- **A pick is a trend, not a headline.** It cites 1 to 5 items that show the same movement,
  the strongest first; a single item is a pick only when it matters by itself. An item counts
  for one pick. A pick that cites several lists each as its own link and its title leads
  nowhere; a pick that is one item is that item.
- **The model reads every feed.** Of the day's items it gets up to 200: one of each feed in
  turn until there is no room, so a loud feed gets only what the others leave. Inside a feed
  the hottest come first, then the newest. The several RSS feeds are each a feed; a list that
  covers many platforms is one. The prompt says how many items were not shown.
- **Heat compares inside one unit only** (`extra["heat"]`: points, stars a day, stars today,
  trending score, upvotes). Where two units meet, in a feed or in a list, they take turns rank by
  rank. An item without a heat comes after those with one, newest first, and everything works
  with no heat at all.
- **The last 7 days are those an entry was first found in.** The Inbox keeps one item per
  address, with the date and the heat it had then: a repository that comes back after that is
  not listed again, and its stars of one day are called that, never "today".
- **A repository is one row**, whichever feed found it and however its address is written.
  A list with nothing in it is not shown.
- **"Less like this" is about all of a pick's items**: each is marked, and the pick shows as
  marked once all are, so pressing again after a failure does the rest.
- **A stored pick** keeps its items in `sources`; `item_id`, `url` and `source_label` are the
  first one's. A pick stored before that has only those, and is read as a pick of one item.

## A reviewed change shows its state now

- **One classification.** `review_table._classify` puts each change, comment and kept item in
  its group. The page, the overview, the line and number in the roster and the nav count only
  read it; the page adds nothing but what was just put away.
- **A status word is never guessed.** The site's word is compared in any case. Cancelled,
  discarded or withdrawn: the change leaves everything that waits at the next read and is
  listed as cancelled. A word a source does not know is "state not known": logged once, never
  open, never offered for approval, never counted.
- **A review speaks of one version.** A newer one is named on the row ("Version 3 is out,
  reviewed: 2") and approval is not offered until the Bot has reviewed it, by its own rule.
- **What changed since the last visit** has a section of its own, and the last thing that
  happened stands on the row (merged, approved by whom, cancelled, a new version, fixed). The
  last visit is kept on this device (coming back within half an hour is the same one); on the
  first one nothing is called new.
- **A state read more than two rounds ago says when it was read.** After three it is not
  offered for approval.

### A problem merged unfixed

Nobody resolves a comment after the merge, so the review site calls it open for good.

- The Bot looks at the file as it is on the branch the change went to: gone, still there, or it
  cannot tell. It reads with the calls the source already has, a few per round, only for the
  days the page shows, and not while the Bot is paused.
- The model is asked once per text of the file: never when the file is what the review read,
  nor when it is what the last look read. A look comes at
  once when a change that touched the file was merged or someone replied, else every two hours.
  It judges the comment and the file only: a reply, which anyone can write, names changes and
  no more.
- **Gone** takes it off the list and names the change, only one merged since: the one a reply
  names, else the ones the Bot reviewed that touched the file, else the version that was merged.
  With several it says "one of". **Still there** and **cannot tell** keep it, with the time.
- It is the Bot's finding, shown as one, and the person has the last word both ways ("Mark
  as fixed", "Still not fixed") until the file changes again.
- It changes only this page. The Bot never resolves a blocking comment on the review site.

## Answering by itself

Off until the person turns it on, for Slack only: `2026-12-28-inbox-auto-reply.md`. On the page it
is one block above the rest, there only when something is about to go out or went out, and a
section of its own in the Bot's settings.

## Rejected

- Heat normalised to one scale across units: 800 points and 300 stars a day have no exchange
  rate, and any made-up one decides the page.
- The newest 200 items for the pick: general hot-search lists are more than half of a day and
  crowd out the rest.
- One list for repositories and models, or a model writing them: they are facts, sorted.

- Writing at once and reversing on the server: every action needs its own reverse, and a
  reverse can open what something else closed in between.
- Storing the owner on each source: a migration, and items that could end up with none.
- Asking the model at every round whether a problem is gone, or trusting a later change's title:
  the first costs without news, the second says fixed when only the file was touched.
- Reading the Inbox again by itself while its page is open: the reply being written could move
  away under the person. It is read when the page opens and after each action.
- Making the channel Bots full Bots with a definition and wakes: nothing they do needs one.
- A Bot switcher in the bar, or a menu: with twenty Bots nobody sees which ones exist.
- A list and a detail pane for every Bot: every page then reads as a tree of rows.
- Making the background reads faster only: they are many, they share one backend, and one of
  them slow is enough to hold a page up.
- One shared stream for every chat: a larger change to how a chat is sent, for the same six
  connections the second name gives back.
- Fewer runs in the runs list, or a page of them: the search, the history and a chat's cards
  find any run by its id.
