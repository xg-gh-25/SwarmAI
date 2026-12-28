---
title: Swarm Out, a run's page and its session, the plan card, Hive Runs in the Canvas, and Settings
created: 2026-12-28
updated: 2026-12-28
status: active
---
# Swarm Out, a run's page, the plan card, Hive Runs and Settings

Status: in force. The person accepted a clickable mockup; its styles and script are
quoted in the Brain (`2-understanding/knowledge/designs/2026-12-28-swarm-out-mockup.md`): the
reference for layout, order, sizes and Chinese wording. Where it and this document differ, this
document wins. The rules and shared parts of `2026-12-27-places.md` hold here too: the first line is
the answer, one thing is large, a file never takes the page away.

## Words

A **task** is one piece of work sent out (a dispatch plan, a Swarm Run, or one run of neither). A
**run** is one part of it (a package). A run sent again is the same run, "2nd try". The page never
shows a package id (W7), a plan id, or "package": runs are named, and numbered 1, 2, 3 in the
plan's own order, so a number stays with its run when more are added.

## One task, many runs: the shared list (`components/swarm-out/list`)

Drawn the same in three places: the Swarm Out page, the Canvas's Hive Runs, the plan card in a chat.

- The task's title, how many runs, and one line that counts them by state in words with a dot. No
  bar of coloured segments: nobody could tell what a segment was.
- **Order.** When some run waits for another, the list is in steps: "Step 1 · 5 at the same time",
  "Step 2 · starts by itself once run 5 is merged" (once it is: "after run 5"). No order: no steps.
  Steps come from the plan's `layer` and `after`; nothing is computed again.
- **One run, one row**: number, name, state (icon and word), time.
- **Drawn or not depends on the state only.** Running, being reviewed, waiting for an answer: the
  row has its way under it (Sent · On Hive · Back · Review · Merge; without Merge for
  work that returns an answer or a document). Merged or done, waiting for others, discarded: one
  line. A running one also says what it does now.
- A run that waits for the person has its question (`SwarmOutWaitCard`) under its row.
- Narrow (a container under 520 px): names wrap, the time is not shown.
- **Motion** only when something changes; at rest only the bee on the current step, the light on
  that step and the clock move. A step done: the bee flies on, the step fills. A state changed: the
  row flashes once. A row moved: it slides. A run that starts because another ended, or that was
  just sent: a bee flies to it. Transform and opacity only; still with reduced motion, and while
  the page is not on screen.

## Swarm Out

Two views in the bar, at the left beside the title: **Runs** and **Settings**. No entry at the right.
The old views' ids keep working: `history` opens Runs with "last 7 days" open, `pipelines` opens Runs
showing pipelines only (`openOverlay('pipeline')` and links to one run or a Brain's runs still land
on what they name).

Runs, top to bottom:

1. The first line: how many run and whether the person has to do anything. "1 waits for you" when
   one does. Under it: how many on Hives, how many in chats on this machine (a link to that card),
   how many finished and are being reviewed, how many wait for others.
2. What waits for the person, its question and options, first and large.
3. A task per card (the shared list). The first task with something moving is whole; the others
   show what moves and "N more that do not move, in order".
4. **In your chats**: a pipeline that runs in a chat on this machine: which chat, its eight stages,
   what it does now; "Go to this chat". It counts in the first line and in the nav.
5. Last 7 days in one line of numbers; it opens to the days, by Brain, and the pipeline evaluation.
   What History and Pipelines had stays reachable here: time ranges, cost, runs that need a look,
   every run, the comparison.
6. What was done, by day, a task per row that opens to its list; a search; "pipelines only".

Nothing runs: the honeycomb of the machines stays (each says free or stopped, and opens Settings),
beside it the task that finished last: how many merged, how many discarded, its list on demand. The
three numbers it had go: the 7 days line says them.

Settings: the machines, each opening in place; the AWS account in one line with the way to change
it. Everything today's settings view has stays.

## A run's page, and its session beside it

- Opening a run on the Swarm Out page puts its page in place of the list: back to all tasks, the
  task it belongs to, "run 6 of 7" with previous and next, its way, what it does now or its result,
  what came back, how it was made, every try with why it was sent back. Everything the pop-up can do
  is here (answer, add a word, stop, send back, discard, accept, see the changes). A file or the
  changes open beside it (the tab's Canvas), and the dispatch chat folds to a strip meanwhile.
- The pop-up stays everywhere else (a chat, the Canvas, a Brain's page) with the same content: one
  body, two frames.
- **Its Hive session opens at the right**, where the dispatch chat was; the page stays at the left.
  Its head says which run, which machine, running or read only, and leads back to the dispatch chat.
  It is still the one Hive tab of `2026-10-29-swarm-out-hive-session-tab.md`: one at a time, never
  replaced while it holds a draft. Previous and next change both sides. From a chat or the Canvas,
  "Open Hive session" lands here too.
- A session that cannot be read says why, never the chat's welcome page.

## The plan card in a chat

- The head says what this call sent, by name. Under it the task's list, live.
- A task sent in several calls has one full card, the newest; the earlier ones are one line each.
- While this chat's Canvas shows Hive Runs, the card is its title and counts, and says where the
  list is. All done: the same, and the list on demand.
- Every notice of today's card stays, with names for ids: did not go out and why, not sure it went
  out, files here that were not sent; a run not sent shows its task and acceptance.
- `PlanGraph` and `planLayout` go once nothing draws them.

## Hive Runs in the Canvas

The shared list of the runs this chat answers for. No headline, no 7 days, no search, no honeycomb
(one line when nothing runs), no pipelines of this chat; what was done, by day; at the end the way to
all of it in Swarm Out. A run opens in the pop-up.

## Settings

Eight pages, the list at the left in the look of the Bots roster (icon, name, a second line where
there is a state to say):

| Page | From |
|---|---|
| Everyday (`general`) | General. A change is saved when it is made; no save button |
| Who may do what (`human-settings`) | as it is, without the two groups that only lead elsewhere (AWS account, machines) |
| Channels (`channels`) | Channels |
| Account and model (`account`) | LLM Models and Swarm AWS Account: first whether it works now, checked in place |
| Capabilities, Quality, Usage | their content as it is, in the new frame |
| This app (`app`) | Backup, System, About. New: the hourly backup on this machine (last one, how many), and getting a file back from it |

Every old page id and deep link opens where its content went, at that part. Everything a page has
today is on the new one, or in the report's list of what went and why. On a Hive's web UI the pages
that differ today still differ.

## The look

All of it is drawn from `components/look` by the rules of `2026-12-28-page-look.md`. The person
accepted a second clickable mockup for these places; its styles and script are in the Brain
(`2-understanding/knowledge/designs/2026-12-28-swarm-out-look-mockup.md`, with a script that draws it). It is
the reference for layout, order and the Chinese wording; where it and the older mockup differ, it wins.

- **The list, everywhere the same.** A row: number, name, state as a tag in its hue (`run`, `judge`,
  `good`, `soon`, `off`) with its icon, time, chevron, because the row opens the run. Tags end at one
  line whatever the time says. A row that opens nothing (not sent, nothing to read) has no chevron
  and is no button. The way stays under a run that moves.
- **One tinted card a page.** Swarm Out: what waits for the person (`soon`); nothing waits: the first
  task that moves (`run`, `TaskCard focus`); nothing moves: the machines beside what finished last
  (`good`). When something waits, the tasks stand in plain cards below. A run's page: who has it now
  and what can be done about it, state and commands in one card (`soon` yours, `judge` Swarm's, `run`
  running, `good` done, `error` failed); the way to its session is the page's one main button. The
  plan card in a chat and the Canvas are never tinted: they stand among other things.
- **No row of totals** on Swarm Out: its first line and a task's own tally say those numbers.
- The last 7 days: a section with the four numbers large and one button that opens the rest. What was
  done: a section whose heading carries the switch (all, pipelines only) and the search; days in one
  card, a row per task.
- Swarm Out's settings: a row per machine that opens in place, its state a tag, the rest under it in
  one line; opened, `Fact`s and its commands as buttons. Elastic Workers is the tinted card.
- Settings: sections with a mark; a card of `Setting` rows, the control at the right. What leads to
  another page is a row or a tile with a chevron; what is changed elsewhere is said once, at the end.
  A page has a tinted card only when one thing comes first (does the account work, may it be released,
  where the money goes, the backup).
- Every coloured word that did something becomes an `Act` with an icon, or a `Go` when it only leads
  on. Nothing a page does today goes away for the look.

## Type

The app's six steps and nothing between them: `--text-meta`, `-small`, `-body`, `-heading`, `-title`,
`-display` (11 / 12 / 13 / 14 / 16 / 20 px, each with its line height), `--text-figure` for a big number;
weights 400 and 600. A page's first line is display, a task's name title, a run's name body, what
stands beside or under it small, the steps of its way meta. The mockup's larger sizes do not apply.

## What must hold

1. The number in the nav, in the first line and the runs listed agree, pipelines in chats included.
2. The three places say the same about the same run at the same time.
3. A run's number does not change when the plan gets more runs.
4. A file or a session opened from a run's page leaves the page there, at its scroll.
5. Everything the views, the pop-up, the plan card and the settings pages do today can be reached.
6. Every old id, event and `ui_action` still lands on what it names.
7. Right at 300, 560, 820 and 1200 px of its own width, light and dark, English and Chinese.
