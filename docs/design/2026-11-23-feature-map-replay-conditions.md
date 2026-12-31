---
title: Feature Map — when a change is replayed
date: 2026-11-23
created: 2026-11-23
updated: 2026-12-31
project: SwarmAI
---

# Feature Map: when a change is replayed

Status: draft, reviewed once (2026-11-23). Extends `2026-11-18-feature-map.md` §5 (Reach)
and §8 (Where it plugs in). Product capability: every rule here works the same for every
user, repo, language and platform, and is decided only from what a repo declares in its
feature folder and from git.

## 1. Problem

Replay is the costly step of Feature Map: it builds the app in a sandbox, starts it, and
runs every selected walk in two viewports. Which changes replay which walks decides whether
the loop is affordable after every change.

Today (`backend/core/feature_map/reach.py:39-100`) the only unit of reach is the target:

- a changed path under a target's `root` or `paths` selects **every** feature of that
  target;
- a path under no target reaches every target rooted at the repo root;
- nothing a repo writes can say "this part of the tree does not change what a user sees",
  or "this feature only depends on this part".

A target is how the app is started (prepare, services, start states, §4.5), so a repo
cannot split its features across several targets without starting the same app several
times. In practice a repo has one target per app, and every code change replays the whole
app.

One sample shows the shape (SwarmAI's own map: one target over `desktop/` and `backend/`,
16 features, 31 walks): 248 of the last 300 commits reach the target and so replay all 31
walks; the walks alone took 168 s in one replay, before the build. This is one repo's map;
it shows the shape of the problem, not its size elsewhere.

The 2026-11-18 design chose target-level reach on purpose (§5: "Measured replay time, not
anticipation, decides whether a finer join is ever added"). Since then the person asked
that quality be guarded after every code change (「你把精力放在 改代码后守质量上」), so changes
outside a pipeline run are replayed too (§4), which multiplies the number of replays; and
that replay be conditional (「重放是有条件的 不能什么changes 都做」).

Not in scope, by the person's decision (2026-11-23): nightly replay and any Needs You item
for a red walk. A red walk is the changing agent's to fix in its own work.

## 2. Who meets it

| Who | Moment | What they get |
|---|---|---|
| The agent writing a map for any repo | Writes `features.yaml` and targets | Two optional fields, `ignore` on a target and `owns` on a feature, and the writing standard for them in the `feature_map` skill |
| The agent after a commit outside a pipeline run | `git commit` in a repo with a feature folder in the repo | One line in its context: which features the commit reaches and why (or none), and the command to replay them |
| A pipeline run (local or Hive) | TEST | The same reach, so fewer walks; FM-1 unchanged |
| The person | Judging the result | The same Feature checks section; nothing new to answer |

## 3. The rules

Each rule narrows only when the repo declared something; with nothing declared, the answer
is what it is today.

### 3.1 When: two moments only

1. **Pipeline TEST**, as today (design §8).
2. **A commit outside a pipeline run** (§4).

Nothing replays on a timer, on bind, or in a background job.

### 3.2 What counts as a change: a target's `ignore`

```yaml
# targets/app.yaml
root: desktop/
paths: [backend/]
ignore: ["desktop/src/**/__tests__/**", "backend/tests/**"]   # optional, glob, repo-relative
```

A changed path matching a target's `ignore` does not reach that target. Every answer
(`affected`, the notice, the run's Feature checks) lists the ignored paths by name, so a
wrong pattern shows on the next change that matches it. The product writes no pattern
itself: what is a test or a doc differs by language and by repo, so the repo declares it.

`ignore` is the one declaration that can hide a real change (a pattern that also matches
shipped files). The writing standard therefore allows only files that are not part of what
the target builds or serves: test files and test folders, and docs the app does not read.
§7 asks the person to accept this.

### 3.3 Which features: a feature's `owns`

```yaml
- id: chat-send-stream-h4kw
  target: app
  owns: [desktop/src/pages/chat/, backend/routers/chat.py]   # optional, repo-relative prefixes
```

Within a reached target, each changed path that reached it selects:

- every feature whose `owns` contains it;
- every feature with no `owns`;
- **every feature of the target, when no feature owns it.**

So a change narrows only when each of its paths is owned by some feature. A shared file
(an app shell, an API client) that no feature owns replays the whole target: it can break
any of them. A target reached only through `needs` (no changed path under it) selects all
its features. A change to the feature folder selects as today.

**Rot falls back to safe.** A declared prefix that matches no file in the checkout is listed
in the answer as `stale`, and is treated as not declared. A moved directory therefore
replays more, never less.

**`owns` is not part of a walk's identity.** The content hash (`files.py:326-340`) hashes the
feature entry; `owns` is left out of it, because it changes when a walk is selected, not
what the walk does. Tuning `owns` keeps every walk's history and quarantine.

**Schema.** A folder that uses `ignore` or `owns` declares `schema: 2`. A SwarmAI that reads
only schema 1 then refuses it with the existing "newer than this SwarmAI reads" message
(`files.py:176-180`) instead of "unknown key". Schema 1 folders read as today.

**The risk this accepts.** A feature that depends on a file another feature owns is not
replayed when only that file changes. Example: chat owns `desktop/src/pages/chat/`, and
another view renders a component from there. The writing standard says to own only what is
the feature's alone (its page, its route), never shared code; this is a rule for the
author, not a guarantee. §7 asks the person to accept this.

## 4. The moment outside a pipeline run

Today no code runs a replay outside an explicit CLI call: the pipeline engine names the
command at TEST (`core/run_protocol/next_step.py:363`) and reads the ledger
(`core/feature_map/pipeline.py:118-124`); outside a run, replay happens only if the agent
remembers the skills (`s_feature-map/INSTRUCTIONS.md:107-109`, `s_qa/INSTRUCTIONS.md:90-92`).

**Mechanism.** A PostToolUse hook on Bash, inject-only like the repository guidance hook
(`core/hook_builder.py:702-707`):

- **Trigger:** the parsed command is a `git commit` (also `git -C <dir> commit`), and that
  repo's HEAD moved during the call. A pull, checkout, reset or rebase is not a commit and
  gives no notice. A commit an agent's script makes without a `git commit` in its command
  is not seen; that is accepted (such a script lands work already committed elsewhere).
- **Reach:** the paths changed between HEAD before and after the call (`HEAD@{1}..HEAD`,
  so an amend reports what the amend changed), through the same `affected` with §3's rules.
  Never a merge-base with a remote: that would report other people's commits, and with no
  remote it would report nothing.
- **Within the task:** the hook keeps, in the session's memory, the features reached by
  this session's commits in that repo since its last `feature_map replay` or `verify`
  command there, and the notice names them all, so one replay at the end covers the task.
- **Line:** `Feature Map: this commit reaches 3 features (chat-send-stream-h4kw:
  desktop/src/pages/chat/ChatPage.tsx owned by it; …); 2 paths ignored (backend/tests/…).
  Replay before you report this work done: <command>` — or `reaches no feature (…)`.
- **Bounds:** two git calls and one YAML read; bounded to 3 s. On the bound or an error it
  says so in one line (`Feature Map: reach not computed (<reason>); run affected`), never
  silent, never blocks.
- **Not covered:** a feature folder that lives in the Brain (§4.4 of the 2026-11-18 design)
  changes without a commit, so it gets no notice; editing a walk is covered by `verify`, as
  today.

It never blocks a command or a commit (AGENT P7) and never starts a replay itself: the agent
replays once per task (AGENT § Tests). Rejected: replaying in a detached process on every
commit (several replays at once on a loaded machine, results nobody reads); refusing to
land a change with a red walk (a gate on native committing); reusing an earlier pass at the
same tree (it would need FM-1 to accept lines from outside the run, and the tree plus the
walk's hash do not cover the target file, its fixtures or the pinned runtime, so a stale
pass could be reused).

## 5. What changes, by file

| Part | Files | Waits for |
|---|---|---|
| P1. `ignore`, `owns`, schema 2, the selection rule, `stale` and `ignored` in the answer; `owns` out of the content hash | `core/feature_map/files.py`, `core/feature_map/reach.py` (`affected` gets the checkout root to test prefixes), its two call sites `scripts/feature_map.py:333` and `core/feature_map/pipeline.py:115`, tests | nothing |
| P2. The commit notice hook | new `core/feature_map/notice.py`, `core/hook_builder.py`, tests | P1 |
| P3. The writing standard for `ignore` and `owns` | `s_feature-map` skill | P1 |
| P4. SwarmAI's own map declares them (repo content, its own commit) | `.swarmai/features/` | P1 |

P2, P3 and P4 run at the same time once P1 lands. FM-1 and the engine are unchanged: they
read through `affected`.

The 2026-11-18 design is updated in place: §4.1 gets `owns`, §4.5 gets `ignore`, §5 states
the selection rule and points here, §8 "Native work" points to §4 here.

## 6. Verification

**Invariants (the final test set, written with P1-P2):**

1. A changed path owned by no feature selects every feature of its target (since
   2026-12-29: of a target without a core, §8).
2. A change narrows only when every one of its paths is owned.
3. A path matching a target's `ignore` does not reach it, and is listed as `ignored`.
4. A declared prefix that matches nothing is listed as `stale` and treated as not declared.
5. Changing `owns` does not change a walk's content hash; changing the walk does.
6. A schema-1 reader refuses a folder using `ignore` or `owns` with the newer-schema
   message.
7. The notice fires on `git commit` (and `git -C`), not on pull, checkout, reset or rebase;
   reports what the commit changed, accumulated until the next replay in that repo; never
   denies; says so in one line when it cannot compute.
8. The same map gives the same answer on a fixture repo with a non-web layout (a `cli`
   target over a Go-style tree): nothing depends on a language.
9. The existing Feature Map and FM-1 tests stay green unchanged.

Each fix gets a mutation check (remove it, its test goes red).

**Measured on more than one repo before P4 is accepted:** on SwarmAI's last 300 commits and
on the fixture repo's history, how many commits reach no feature and the mean walks per
commit, before and after the declarations. Whether the notice fires for a subagent's
commits is checked, not assumed.

**Reviews:** correctness on P1 (the selection may only narrow on a declaration); api-contract
on the schema change; integration on P2 (the hook chain and its bound).

**How it is built:** P1-P3 change one product module, its CLI, its skill and a hook every
session runs, so they go through one pipeline run (`full`), parts as its tasks. P4 is a
native change in the SwarmAI repo after it.

## 7. Decisions for the person

Both narrowing declarations trade certainty for fewer replays, and both are written by the
agent that writes the map:

- `owns`: a feature that depends on a file another feature owns is not replayed when only
  that file changes.
- `ignore`: a pattern that also matches a shipped file hides that change, though every
  answer lists it by name.

The alternative is computing each feature's dependencies from the code graph; the
2026-11-18 design rejected that (the graph does not see JSX or test ids, and lags a run's
worktree) and it is not proposed again. Recommended: accept both, with the fail-safe rules
above and the writing standard.

## 8. The core (2026-12-29)

**What was found.** The map grew from a few features to 51, and "a path no feature owns
replays every feature" became the normal case: about half of the desktop and backend files
have no owner, so of the 686 commits since 2026-12-15, 395 reached 40 features or more. A
pipeline run's TEST demands every reached walk, so its replay was a full one. Adding owners
file by file (twice, on one day) does not end: every new file starts unowned.

**The rule.** A feature may own `"**"`: whatever no other feature of the target owns. Those
features are the target's core. A path without an owner replays the core instead of
everything; so does a changed target file, and a changed file several walks share, with the
walks that name it. A target without a core behaves as before, so no other map changes.

A feature that owns nothing still runs for every change; the check that every page keeps its
content inside itself was one (62 walks, two fifths of all the walking time since
2026-12-15, also for backend changes) and now owns the pages. On those 686 commits the
walks a commit asks for fall from a median of 187 (18 minutes, one after another) to about
fifteen (about a minute).

- *Why a value of `owns` and not a new key:* a reader refuses a folder with a key it does not
  know, so a new key would stop every walk on each install and Hive not updated yet. An
  older version reads `"**"` as a prefix that is not there: listed as stale, and all walks
  replayed as before.
- *A walk that looks at every page* must not count as those pages' only owner: a broken shell
  would then replay the look at the pages and no message. In SwarmAI's map the message walk and
  the walk that opens a file beside a page own the shell, the shared page parts and the style
  sheet beside it (a test holds this).
- *A shared file of the folder* reaches the walks that use it: by import, by the start state
  its script fills, or by name.
- *Before a release* the step reads the replay's answer: a walk that did not run is not a pass.
- *What it gives up:* a walk that breaks through an unowned file is no longer found by the
  change that broke it. It is found by the replay of every walk before a release
  (`./prod.sh walks`, part of `./prod.sh release`).
- *Rejected:* a line in `owns` for each file that replays too much (never done); dropping
  unowned files altogether (a broken start would pass); a full replay every night (nobody
  needs it between releases).

## 9. The smallest set (2026-12-29)

Section 8 narrowed which features a change reaches. This is how much of a reached feature is
run, and how often. The person: 「你的走查应该基于处理的任务 到底要走什么 BVT 或者最小集合来规范
不是无脑都做或者大范围做」. What set it off: one panel's change walked in two windows, light and
dark and at 120 %, with 68 pictures.

**What was found** (the person's machine: 9749 results, 17.8 hours of walking).

- Every walk ran in both windows. Of 4863 pairs, 26 failed in the small window alone, and three
  of those were real layout faults (Bots; a run's changes out of view; a starter card cut off).
  The small window took 8.4 of the 17.8 hours.
- One walk looked at every page (31 views, two windows, and each again in a third, wide one).
  It took 5.2 hours, failed in 7 replays, and a change to one page replayed all of it.

**The rules.**

1. *One window for a change.* `replay` with features named or `--affected` runs a walk in the
   first window. A walk whose question is the window's size carries the Playwright tag `@small`
   and runs in the small one too. `replay` with nothing named (before a release) and `verify` (a
   new or edited walk) run both. It is a tag and not a key, because a released version refuses a
   folder with a key it does not know and ignores a tag. A map without tags runs one window for a
   change and both before a release.
2. *What reads the results agrees.* A run's TEST counts a feature as replayed by its lines at the
   tree, whichever windows they are for. A quarantine in the small window no longer excuses a
   feature that was not replayed at all: a change may never run that window, so the quarantine
   would never end. `status` says of an older result there that it is no missed replay. The look
   at the pictures compares only the windows run now, and what it found in a window that was not
   run again stays open. A failure in the small window that nobody ran again is named in the
   replay's output and a run's REPORT (`open_failures`; it blocks nothing), so a pass in one
   window does not hide it. A walk that failed is compared with a run's base in the window it failed in. The
   ledger's format is unchanged.
3. *A place's pages, not every page.* The walk of every page is seven, one a place, each owning
   its place's folder and sharing one helper (`page-fit-*`). Swarm Out's own folder and By
   folder's, which the old walk showed but did not own, are owned now.
4. *A walk goes the main way once*, with no loop over theme, zoom, language or window. The third,
   wide window is gone: at 1440 px a page is about 1040 px wide even beside the Bots list, and no
   page changes its layout above 960 px (Swarm Out's list, which is narrower, sets a run's time on
   one line instead of two above 820 px). `chat-what-swarm-sees` still loops over themes; it is
   rewritten in a change of its own.
5. *A task says what to look at.* A task sent to a Hive that changes a repository is told: the
   walks the replay picks, once, after the last edit; pictures only of what changed, at most four;
   each further variation needs the question it answers. Whoever dispatches it names one or two
   cases, never a table.

**What every page stands on** (the shell, `look/`, `places/kit.tsx`, the style sheets) reaches the
message walk, the walk that opens a file beside a page and, of the seven, only Bots. The small window's fault was there, and
for a reason that holds for shared parts: Bots alone has a list beside its page, so its page is the
narrowest one, and it draws the most kinds of shared rows with the longest data. All seven would
add 44 walks and 125 s to each such change, to find in six more places what mostly shows in this one.
`places/place.css` was owned by the walk of every page alone, so a change to it replayed no message;
those two walks own it now.

**Tagged:** the seven, the two walks that found the other two faults, and one menu that opens
upwards from the bottom bar (`canvas-send-out`). Not tagged: walks that only assert that their page
or pop-up is in view; they have not failed there for a reason of size.

**Measured** as in section 8: today's maps over the 705 commits from 2026-12-15 on, a walk in a
window counted as one, seconds one after another, from the medians of this machine's ledger (the
seven from their first `verify`).

| | before | after |
|---|---|---|
| walks a commit asks for, median / mean | 15 / 27 | 8 / 13 |
| seconds, median / mean | 51 / 111 | 27 / 52 |
| all 705 commits | 21.8 h | 10.2 h |
| a change to Bots' home | 66 walks, 237 s | 20 walks, 64 s |
| a change to Outputs' cards | 70 walks, 234 s | 10 walks, 26 s |
| a change to the shell | 72 walks, 242 s | 23 walks, 66 s |
| a change to the backend's `main.py` | 15 walks, 51 s | 8 walks, 27 s |
| everything, before a release | 195 walks, 876 s | 195 walks, 840 s |

**What it gives up.** Until the replay before a release nobody finds: a fault that shows only in the
small window, in a walk without the tag; and a fault of a shared part that shows in a place other
than Bots. By the ledger the first was three real faults in 4863 pairs, all three in walks that
are tagged now.

*Rejected:* a key in `features.yaml` (older versions stop reading the folder); running again by
itself what failed in the small window (a second rule for what the tag says); a tag per theme or
zoom (each is a unit test's question).

## 10. One walk in the core, start states at once (2026-12-31)

**What was found.** A replay of 13 walks took four minutes for two minutes of walking, and the
rest was waiting: each start state in turn stopped every service, started them again and, when
signed in, slept 11 seconds. And of those walks five were the core's, replayed for a file nobody
owned whatever the change was about; no replay for a change was found where one of them had
caught a page the change broke.

**The rules.**

1. *The core is one walk*: a message is sent and answered. The app starts, the page loads, the
   backend and the model are reached; what a second core walk adds is time. The four that were
   in it with this one own what they open: the tab strip and its drafts, stopping a reply, the
   backend's start, a page with a file beside it. A path a message goes through too (the chat
   page, the turn's route) names both.
2. *Start states run at once*, each on services, ports, a state folder and a `HOME` of its own
   (design 2026-11-18 §6.2).
3. *A state waits for what it needs by asking*, not for a time: the signed-in states end when the
   backend's `/health` says it sees the key.

**Measured** on a cloud desktop with 64 cores: one change of the Social Bot and the chat, on the
same base, before (two runs) and after (five in a row, the same results).

| | before | after |
|---|---|---|
| the walks the change reaches | 13 | 8 |
| the replay | 235 to 238 s | 88 to 103 s |
| one short walk | 32 s | 32 s |

Every walk has its result after 76 s: 25 to prepare, 8 to start the apps, 10 until the backend's
next sample sees the key, 33 for the longest walk. The rest is the look at the changed pages'
pictures, as long as the model takes to answer (12 to 27 s). Ten groups instead of six changed
nothing for this change and took a replay of 56 walks from 146 s to 127 s, so the limit stays.

*Rejected: the next replay of the same app uses what `prepare` made.* Built and measured. Keeping
the checkout as the walks left it took a repeated short walk from 32 to 11 s, but a walk then
passes on what an earlier walk changed, on code the checkout does not have. Keeping a copy taken
right after `prepare` is sound there, but copying 1.5 GB of files just installed takes 20 s: the
first replay of a change went from 84 to 106 s to save 19 s on the next one, and it must also know
what a repository's `prepare` reads and writes in the feature folder.

**What it gives up.** A fault in one of the four walks' ground through a file nobody owns is found
before a release, not by the change that made it.
