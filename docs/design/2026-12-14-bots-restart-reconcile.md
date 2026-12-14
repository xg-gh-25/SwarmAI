---
title: "Bots are online from app start, and come back on their own after a restart"
created: 2026-12-14
updated: 2026-12-14
project: SwarmAI
status: accepted; implemented (core/bots/triggers, inputs, runner, ledger)
related:
  - docs/design/2026-11-27-bots.md
  - docs/design/2026-12-08-bots-review.md
---

# Bots are online from app start, and come back on their own after a restart

Status: proposal, 2026-12-14. Asked for by the person: "怎么才能每次 App 重启很快 back to normal … 系统化的考虑这问题，而不是一次次补丁", and "Bots 是 App 启动, App restart 都在线啊 它们先在线 才能去干它们的事啊", and for the Inbox Bot: "我的 Inbox 的 default 的 setting 为什么都没了 你都给我设上 别再让我搞一次".

## What happened today (observed in the backend log and the Bot's ledger)

| When (local) | What the review Bot did | Why it was not normal |
|---|---|---|
| 15:00–15:28 | 3 wakes failed: one change's page was too large to read and failed the whole input | an item fault failed the whole input (fixed 16:12) |
| 15:28–22:17 | not woken at all; status "failing" | the old build stopped waking a failing Bot; its source had already marked the changes of that window as reported |
| 22:17 restart | not woken for 39 minutes | wakes fire only on a change the source has not reported yet |
| 22:56–23:08 | woke on a new change, reviewed 8 changes | restart at 23:08 killed the wake in the middle: no wake record, status still "failing" |
| 23:08 restart | woke again at 23:16 | first poll 5–8 minutes after start, then the retry added tonight |

Each row was answered with its own fix. They are one design fault, in three places.

## The fault: the Bots run on edges, and keep their truth in the last event

1. **Edge-triggered wakes.** A source's poll wakes a Bot only for what it has not reported before, and it marks a change reported when it wakes the Bot, not when the Bot finished it. A wake that fails, is skipped or is killed by a restart leaves that change reported and not done: nothing wakes the Bot for it again until some other new change arrives.
2. **Status from the last finished wake.** "Failing" is read from the newest wake record. A wake that is running, or was killed, or ended with nothing to do and wrote no record, does not change it.
3. **A cold start waits.** After a start the first poll comes only after the sources registered and one interval passed, so for minutes nothing is known and the status shows the past.

A restart is a normal event (several a day here). The state that matters must therefore never depend on "the next event" to become true.

## Design, part 0: online first (Bots start with the app)

A Bot is a resident of the app, not a job that waits for an event. On every backend start,
in the background (chat never waits for it):

**O1. Bring every source online.** Each source an accepted Bot reads is connected at once:
its MCP server started (or its API client built), signed-in identity read (`whoami`), and
one read made. A source whose connection drops later is reconnected (server restarted)
before it is called unhealthy; only a sign-in or setup the person must fix is reported,
once, with its fix.

**O2. One status model, computed when read.** Per Bot: `connecting` (its sources are being
brought online since start), `online` (every source it reads answers; nothing to do),
`working` (a wake is running: how many items are left), `offline` (a source it needs does
not answer, with the fix), `paused` (the person paused it), `not set up` (a setting it
cannot run without is missing, with where to set it). "Failing" becomes a reason under
`offline` or `working`, never the steady state of a Bot whose sources are fine.

**O3. Then reconcile** (R1–R3 below): only an online Bot is woken, and every online Bot is
checked once right after its sources come online.

## Design, part 0b: a Bot is never switched off by missing settings

The Inbox Bot here has been `not started` since 2026-12-01 with all four channels healthy
and its policy and SOP accepted (2026-11-29). Nothing was deleted: on 2026-12-01 a goal in
the person's own words became required, and existing Bots, which had none, were switched
off by the upgrade.

**D1. Every Bot has a default goal from the moment it is made; the person's own goal
replaces it.** The default is the Bot's own outcome, the `keeps` line of its definition
(a template Bot's from its template, a Bot built in chat from what was built). The goal a
Bot works to is read when needed: the person's goal when they set one, else that default.
Nothing is copied or backfilled, so an upgrade has nothing to fill in, and a Bot is never
`not set up` for lack of a goal. Setting their own goal works as today (their words).

**D2. Now:** the Inbox Bot runs to its default goal at the next start; its channels,
policy and SOP stay as they are.

## Design: reconcile on level, like a controller

**R1. One Bot runtime for every Bot; it wakes a Bot on outstanding work, never on news.**
Every Bot (the Inbox Bot, the review Bot, any Bot added later) runs on the same engine, and
an input is a plug-in with one contract (`core.bots.inputs.InputAdapter`):

| The adapter provides | Used for |
|---|---|
| `connect()` and health: start its server or client, read who it is signed in as | O1, O2 |
| `outstanding(bot_id, cursor) -> int`: how many items are past this Bot's cursor, from the source's list only (ids and versions: no content, no model call, cheap) | the wake decision |
| `pending(bot_id, cursor)`: those items with their content | the wake's own work |

The **cursor is the Bot's**, kept in its ledger and moved only after an item was handled
(the review runner's per-change cursor already works this way; the inbox and calendar
cursors move the same way). No adapter or source keeps state of its own about what it
already woke a Bot for (today the review source's "reported" set and the inbox runner's
`input_event`, both edges, go away as triggers; an inbox store that just saved new items
may still ask the runtime to check now, as a hint, never as the record).

On every start and every tick the runtime asks, for each online Bot: does any input have
`outstanding > 0`, is a timer of today due and not recorded, is an open loop's reminder due?
Any yes wakes the Bot. All three are read from the source's list and the Bot's own ledger,
so a wake that failed, was skipped or was killed leaves its work outstanding and the next
tick wakes the Bot again; nothing an adapter must remember can be lost. Tonight's
`_failed_on_input` retry is deleted: this rule covers it for every input.

A new kind of Bot or input implements only the adapter contract and gets online-first,
restart resume, the status model and default goal (O1-O3, D1, R2, R3) without code of its own.

**R2. Reconcile at start.** On every backend start, before the first timer tick: each source is polled at once (no interval wait), and each Bot whose last wake was started but has no end record is woken with `{"kind": "resume"}`. A wake writes a `started` record first, so "killed mid-wake" is a fact the ledger holds, not a guess. Reviews already done in that wake stay done (they have their own records), so a resumed wake only does the rest.

**R3. Status from facts at read time.** A Bot's status is computed when it is read: a wake running now → "working" (with how many changes are left); a source not polled yet since start → "connecting", never "failing"; otherwise the last finished wake. The failure streak counts finished wakes only; a wake killed by a restart is neither a failure nor a success.

**What it buys, measurably:** after any start or restart, every Bot is `online` (or `offline` with a fix) within a minute, shows its true status from then on, a killed review resumes without a new change arriving, and no change in the review window is skipped. The check is a test that kills a wake in the middle (cancels the task after two reviews), starts again and asserts the other changes get reviewed and the status never says failing; plus a Feature Map walk of the Bots page right after a start.

## Alternatives

| | What | Cost | Why not chosen |
|---|---|---|---|
| A | Keep fixing each symptom (tonight's retry, the quiet record) | small each time | each restart path finds a new hole; the person asked for the opposite |
| **B** | **R1–R3 above** | **one change in triggers, runner and status; delete the reported set and the retry** | **chosen: nothing is lost by construction; mostly deletes code** |
| C | A durable job queue: every wake a job with a lease, re-run on restart | larger: a new store, leases, retries | B gets the same result from the ledger the Bot already writes |

## Not in scope

The review page that is too large to read (fixed: it is skipped and listed), and the Bots page layout (fixed tonight).


## Implementation notes

How the code carries the design, where the design left a choice open:

- **The contract** is `core.bots.inputs.InputAdapter`: `connect()`, `outstanding(bot_id,
  cursor)`, `pending(bot_id, cursor)`. The Bot's cursor is read in one place,
  `inputs.cursor_for` (the newest cursor its wakes saved, or what an adapter's optional
  `cursor_of(view)` builds from the Bot's ledger: the review input's per-change cursor,
  `review.handled`). The runner's wake and the runtime's wake decision both read it there.
- **A review input's cursor** counts as handled what a wake finished, the revisions whose
  tries ran out, and the revisions a wake left on purpose (out of the accepted scope, newer
  than their change's merge), recorded as the wake record's `review_left`. So what wakes a
  review Bot is exactly what a wake would review, and nothing wakes it forever.
- **Per input, not per Bot.** A Bot is woken for an input only while that input answers; an
  input that cannot be read wakes nobody for it, and its Bot shows `offline` with the fix.
  Another input of the same Bot still wakes it.
- **Only the inputs a Bot wakes on** (a `{input: <kind>}` trigger) are asked what is
  outstanding; an input it only reads (the Inbox Bot's calendar) is read by its wakes.
- **The open loops** (activity of the Bot's threads, a reminder due) are asked only when no
  input already woke the Bot: every wake does the loop work.
- **How often**: each input's `POLL_EVERY_S`, else `inputs.CHECK_EVERY_S` (300 s); the
  Inbox's ingest asks for a check at once (`triggers.check_now`), as does a resume.
  A failed wake is woken again at the next check, with no spacing of its own.
- **Connect at start** waits at most `CONNECT_TIMEOUT_S` (45 s) per input, so each Bot is
  `online` or `offline` within a minute; an input that never answers is reported as not
  answering, and connected again at each check until it does.
- **A killed wake.** The wake writes `started` first; a cancellation writes nothing more.
  The ledger's summary names the newest `started` with no end record after it
  (`interrupted`), the start sequence wakes that Bot with `{"kind": "resume", "of": <its
  trigger>}`, and the streak skips it. A wake record an earlier build wrote for a cancelled
  wake (`ledger.KILLED_REASON`) is skipped by the streak too. On a Hive the `started`
  records stay in the outbox (the Host does not take them). A wake running now is never
  taken for a killed one, and the runtime never checks a Bot while its wake runs.
- **A wake that may stop the backend.** A wake killed `RESUME_LIMIT` (2) times in a row
  (its resume was killed too) is not resumed again: it gets a `failed` record, which counts
  in the streak and reaches Needs You, and the Bot is held for one interval: no automatic
  wake of it starts then (the start's check, a hint, a timer, a made-up timer; no timer
  fires before the holds are applied, and timers do not wait for the start's check of
  slow inputs). The hold is read from the ledger (the give-up record is marked
  `gave_up`), so a restart during it keeps it. The person resuming it ends the hold; on a
  Hive the Host's package carries when the person last resumed the Bot (`resumed_at`),
  and a newer one ends it there. The Bot is not stopped (only the person's pause stops
  a Bot), but its work never wakes it right at a start. The timers missed before the start
  are made up after the resume, so a made-up timer is never taken for a killed wake.
- **Cost.** A check reads a Bot's definition first and its state and ledger only when one
  of its checks is due; a due check of a Bot that cannot wake now is made again 60 s later
  (it may be set up meanwhile), not at every tick.
- **The default goal** is never written. A prompt says the person's goal in their words
  when they set one; else it says the Bot works to its definition's `keeps` line, which the
  prompt shows as data (`research.goal_line`): a workspace file's words never get the
  person's authority. A draft can be enabled with the goal left empty.
- **The calendar** keeps its rule that an Outlook outage is the mail source's to report: it
  answers 0 outstanding while Outlook cannot be read, and never makes the Bot offline.
