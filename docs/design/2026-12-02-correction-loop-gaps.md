---
title: The correction loop — what the repeat number measures, and what to fix
created: 2026-12-02
updated: 2026-12-02
status: r4 (XG 2026-12-02: settled; P1 landed; P2 implemented, § 3.5; P2b runs on the person's machine)
tags: [cdf, evolution, north-star, governance]
---

# The correction loop: what the repeat number measures, and what to fix

## 0. Summary

On 2026-12-01 the north star read "repeats 65% of 37 recorded corrections". r1 of this design
read that number as "65% of corrected mistakes come back" and proposed three fixes. A
zero-context review, checked against the data, showed that reading was wrong in three places.
This r2 keeps only what the data supports.

**What the number is.** S7, the after-session review, is told to declare `repeats` per
**class**, not per incident (`sources/s7_review.py`, the relation rules: "the same particular
thing is the kind of judgment that went wrong, not the incident"). So "repeats" means **a new
correction fell into a class that already had one**. In the review's sample of about 60 pairs,
about 40% were the same mistake made again, about 40% only shared a broad class, and about 20%
were unrelated. The four-week figure also counts some corrections twice (§ 1).

**What still holds.** A few classes keep getting new corrections while their rule is in every
prompt. The largest is "hand back to the person what the agent could do". Nothing turns that
into a change.

**The three gaps from r1, after checking:**

| r1 gap | What the data shows | r2 decision |
|---|---|---|
| 1. A repeated class never becomes a change | True. No code writes a GC row, and the old capability-gap path has produced nothing | **Fix**, keyed on the EVOLUTION class, not on one anchor |
| 2. Corrections go where judgment does not read them | Mostly fixed on 2026-11-24 (`85c407d4d`): quoted corrections now reach EVOLUTION. 96 older ones were left in the SwarmAI DDD. The repeat way back (`_repeat_opens`) has never fired | **Re-admit the 96 through current rules; delete the dead way back** |
| 3. An open tab never sees new corrections | The one "confirmed" case was wrong: it used review time, not the time of the mistake. No case is known | **Defer.** Measure it first (§ 4) |

And the measure itself is fixed first, because everything else is judged by it.

## 1. The measure

### 1.1 What is wrong with it

- **Class, not incident.** By S7's instruction, a new correction in a known class declares
  `repeats`. That is useful (it tells which classes keep growing), but it is not "the same
  mistake came back".
- **Counted twice.** On 2026-11-24 S7 re-reviewed 28 sessions it had reviewed before. Over four
  weeks, 74 of 291 corrections repeat the same session and title as an earlier row, and 7 of the
  85 repeats name an anchor from the same session. `queries.corrections` counts all of them,
  although `governance_miner.computed_count` already counts one per conversation.
- **One week.** The headline shows the latest week (37 corrections). The four-week window is
  what the corrected share uses.

### 1.2 Fix

- `queries.corrections` counts each (session, title) once, and a repeat whose anchor was
  written by the same session is not a repeat. This is the rule `computed_count` already uses.
- The headline says what it measures, over the same four weeks as the corrected share: "new
  corrections in a known class: N% of M (4 weeks)".
- The detail lists the classes that grew, keyed on the EVOLUTION class entry (`### C<n>`, whose
  **Holds** line lists the corrections it holds). Each class shows its new corrections per week.
  An anchor to a withdrawn entry is mapped to its class through the withdrawal journal
  (`ingestion_writes.anchors_absent`). An anchor CDF has no record of is counted, but under "no
  class".
- A strict "same mistake again" measure is not added now. It would need a second judgment of
  each pair. The class view answers the question that matters: is a class still growing after
  we changed something for it?

## 2. A class that keeps growing becomes agent work

### 2.1 Root cause

- The intended path: a recurring correction becomes a row in EVOLUTION.md's Governance
  Candidates table; at three occurrences, with Checked filled, it is proposed to the person.
  `core/evolution/governance_miner.py` reads the table and computes counts
  (`computed_count`). It writes only the Count cell of a decided row (`mark_gc_decision`). No
  code **opens** a row; only an agent running `s_self-evolution` by hand does. The live table is
  empty.
- An older path exists beside it: the weekly `memory_health` job looks for "corrections that
  keep getting re-triggered" in DailyActivity (`capability_gaps`), and `skill_proposer` turns
  three or more of them into SKILL.md drafts under `.artifacts/skill-proposals/`. On this
  machine that folder does not exist: it has produced no proposal.
- And even a working GC writer would not help the largest classes. Their principle is already
  in SOUL and AGENT, in every prompt. A GC row could only propose the same sentence again.

| Growing class (4 weeks) | Conversations | Already in governance as |
|---|---|---|
| Hand back to the person what the agent could do | 8 | SOUL P10, AGENT § Escalation |
| Assert a state without a same-turn observation | 5 | SOUL P1, AGENT R16b |
| Reuse what exists; one home per object | 4 | AGENT R25, SOUL P9 |

### 2.2 Alternatives

**A. Open GC rows automatically.** Small. But the proposals repeat principles already in
governance, and they land in the person's Needs You as decisions with no real choice.

**B. A growing class becomes agent work at the point of the mistake. (Recommended.)**
- When an EVOLUTION class gets new corrections from three or more conversations since the last
  change recorded for it, the health pass opens an attention item of a new kind,
  `repeat_class`, in `attention_authority.AGENT_KINDS`. Swarm handles it; the person sees it only
  under "Swarm handles it".
- The item carries the class entry and its new corrections, whole. The ask: find where in the
  work these mistakes are made, and change that place. Smallest first: a step in the skill that
  runs at that moment, a check item for the review expert that sees that work, a product
  behaviour that makes the mistake impossible.
- Skill and expert-prompt changes are product source: the agent makes them natively, with
  tests (AGENT R1). Only a change to SOUL, AGENT or STEERING text goes to the person, as a GC row
  with Checked filled.
- The agent records the change: class id, date, commit or file, a one-line why, and how the
  changed text was tested before and after (`scripts.rule_replay`) or why not. It lives in
  `cdf_health.db` next to `rule_marks`. The item closes, and reopens only after three new
  conversations add to the class after that date.
- The north star detail shows each changed class: new corrections in the days since the change,
  and in as many days before. `accepted_outcomes` already does this for GC rows; it is
  generalised to a class with a recorded change.

**C. A model check at the end of each turn.** Rejected: a model's verdict cannot block (SOUL P5),
and as a reminder it is more prose at the wrong moment.

### 2.3 What "structural" means for a judgment class

No deterministic gate can tell whether a reply hands back work the agent could do. The lever is
**where** the check is read. A rule read every turn competes with everything else. A step read at
the moment of the decision does not. Example from the same day: when the agent sent a design that
depended on its own session's evidence to a Hive, the fix was a stop in step 2 of `s_swarm-out`,
read exactly when the task is written. The `repeat_class` work decides, per class, which decision
point gets the change.

### 2.4 What it deletes

- The `capability_gaps` section of `memory_health` and the `skill_proposer` job: the class view
  replaces their input, and the `repeat_class` work replaces their output. Their tests and the
  system-job entry go with them.
- The Candidate Queue instructions in `s_self-evolution` shrink to genuinely new rule text.

## 3. Corrections that were stored off-prompt

### 3.1 What happened

- The every-turn files take a correction only with the person's own words (a `user_quote` found
  verbatim in a cited user message, then `user_check`) or a measurement (`pipeline_v2._admitted`,
  AGENT R22). A unit that fails is rerouted by `pipeline_v2._home` to the session project's DDD
  or the General Brain, never dropped.
- Before 2026-11-24, quoted corrections did not pass: 96 of them, all with a real quote, were
  rerouted from EVOLUTION to `Projects/SwarmAI/2-understanding/IMPROVEMENT.md` without
  `user_check` ever running. Replaying the quote check on all 96 today finds every quote. From
  2026-11-24 (`85c407d4d`, "verified user words reach every-turn files") nearly every quoted
  correction is admitted: from 2026-11-25 on, 2 were rerouted and 55 admitted.
- Fixing the writer fixed the future, not the 96 already written. Some of their classes reached
  EVOLUTION later through new corrections; some did not.
- The way back, `pipeline_v2._repeat_opens`, needs a repeat from another conversation that cites
  nothing external. S7 corrections cite the session's own messages, so it has never fired: no
  decision of the 7,635 in the store has `admitted_by = repeat`.

### 3.2 Fix

- **Re-admit the 96 once, through today's rules.** A one-time script re-submits each with its
  original quote and evidence. CDF then decides as it would today (quote found, `user_check`,
  and `same` / `adds` against the class entries). P2 first confirms which submit path also runs
  the relation step that declares `same` / `adds`; without it, each re-admitted unit would be a
  new entry beside its class instead of joining it. It does
  not move or delete anything: the DDD entries stay, and their record says they were re-admitted.
  The script backs up `ingestion.db` and EVOLUTION.md first (AGENT § Safety), and runs with a
  dry-run that lists what would be written.
- **Delete `_repeat_opens`** and its branch in `run_unit_v2`. With quoted corrections admitted
  directly, its only remaining case is a correction with no quote that cites nothing, which S7
  does not produce. Its tests (`test_cdf_lesson_compounding.py`) are updated to say a repeat no
  longer opens EVOLUTION; the class view (§ 1.2) still counts it.

### 3.3 All the doors at this seam (SOUL P8)

| Store | Effect |
|---|---|
| EVOLUTION | gets the re-admitted corrections whose quote and check hold, as new entries or as `adds` to a class |
| MEMORY | the same script covers `scope: world` corrections rerouted before 2026-11-24, by the same rule |
| Project DDD / General Brain | unchanged; the old entries stay |
| TIMELINE, USER, TOOLS, STEERING | not affected |

### 3.4 Overlap with the person-words design

`docs/design/2026-12-02-person-words-provenance.md` (being implemented in parallel) re-judges,
in place, the basis of DDD entries that carry the person's quote (its G1), and changes the `same`
and override branches of `pipeline_v2` (G2, G3). Most of the 96 corrections here are among its
SwarmAI entries. Two consequences:

- **Order.** P2 touches `pipeline_v2.py` and the same rows, so it starts only after that
  implementation has landed on main, and reads the landed code first.
- **One home.** These 96 were declared `scope: agent`: lessons about how the agent works, not
  the SwarmAI Brain's requirements. If G1 raises their DDD copies to basis `user`, they become
  SwarmAI policies, sent to every session of that Brain, while P2b also writes them to
  EVOLUTION. P2 decides, from the landed code, how a re-admitted correction leaves the DDD's
  policy set (for example: an entry whose unit was rerouted from EVOLUTION is not a policy), so
  each lesson has one home that every session reads.

### 3.5 P2 as implemented (read against the landed person-words code)

- **One home.** The fact is the router's own record: `pipeline_v2._home` stamps
  `destination.rerouted_from` (the store the producing agent declared) on every rerouted
  decision, in `ingestion_units.destination`, since 2026-10-30 (the legacy `rerouted_from`
  column is the fallback). `basis_rejudge.rerouted_self` reads it for EVOLUTION / MEMORY;
  G1 (`_judge`) and G2 (`raise_restated`) skip such a unit before any model call, and
  `project_agent_ddd.policies` leaves it out whatever its basis, so a basis raised before
  this landed cannot make it a policy either. The `rerouted_from:` text in the entry's
  marker is not used: a file's text is not provenance. Reroutes from STEERING / USER /
  TOOLS keep today's rule: those are the person's standing requests.
- **Re-admission.** Only the session review's second turn declares `same` / `adds`
  (`extract_llm._NOT_EXTRACTED`); `run_unit_v2` only checks declarations. So
  `scripts/readmit_rerouted_corrections.py` sends `s7_review.relation_prompt` in a fresh
  conversation, shown the entries of the file the unit is declared for and never its own
  copy, keeps `same` / `adds` only (no `overrides`, no `repeats`), and decides the unit with
  `run_unit_v2` on a new candidate carrying the original inbox row. It writes only an
  EVOLUTION / MEMORY decision; a check that did not answer records nothing.
- **One door.** The unit part of `scripts/cdf_backfill_user_words_timeline.py` (B1), which
  re-decided the same rows and withdrew their DDD copies, is removed; its TIMELINE part
  stays, and units it decided are skipped by the re-admission.
- **The repeat door.** `_repeat_opens` and the `admitted_by` argument of `overrides.check`
  are gone; `health` C5 still reads `admitted_by` on stored decisions.

## 4. Open tabs and new corrections: deferred

The mechanism is real. The system prompt reaches the CLI once, at `SessionUnit._spawn`, and an
active tab can keep it for days (there is no age or turn limit; the idle TTL is 24 hours). But no
mistake is known to have happened because of it: r1's one case was a timing error.

So this design adds only the measure. For each repeat, compare the time the earlier entry was
written with the repeating session's spawn and with the time of **the person's correcting
message** (from `data.db`, not the review's time). A repeat whose earlier entry was written after
the spawn and before that message is a case. If the four-week count is above zero, a later design
builds the fix. The review's notes for that design are kept here so they are not lost:

- the baseline must come from the file hash the prompt was built from, carried through the L1
  cache (`context_directory_loader` keeps only text today);
- sessions that exclude context files (group channels, non-owner DMs, sealed Bot sessions) must
  get nothing;
- a compaction resets what was shown;
- a large change sends entry headings (location, length) rather than rebuilding the prompt
  through Refresh Context, which replaces the transcript with a summary.

## 5. Verification plan

Tests written first; each fails on today's code and goes red again when its fix is reverted
(`scripts.mutation_check`).

| Test | Asserts |
|---|---|
| `test_corrections_count_each_session_title_once` | a correction re-recorded by a second review of the same session counts once |
| `test_same_session_anchor_is_not_a_repeat` | a repeat naming an anchor its own session wrote is not counted |
| `test_headline_names_known_class_share_over_four_weeks` | the headline wording and window |
| `test_class_view_maps_withdrawn_anchor_to_its_class` | a repeat of a withdrawn entry is counted under its class |
| `test_growing_class_opens_one_agent_item` | three conversations adding to one class give one `repeat_class` item, handler `agent`; two do not |
| `test_item_waits_for_three_new_conversations_after_a_change` | after a recorded change, no item until three new ones |
| `test_changed_class_shows_before_and_after` | the north star detail line for a changed class |
| `test_readmit_dry_run_writes_nothing` | the re-admission dry run changes no file and no row |
| `test_readmit_backs_up_before_writing` | the run refuses to write when the backup is missing |
| `test_readmitted_quoted_correction_reaches_evolution` | a pre-11-24 quoted correction passes today's check and is written to EVOLUTION, its DDD entry kept |
| `test_repeat_no_longer_opens_evolution` | replaces the `_repeat_opens` tests |
| `test_open_tab_case_uses_message_time` | the § 4 measure counts a case only by the person's message time |

Invariants at the end: every-turn files still take only the person's words or a measurement; no
unit is cut; nothing is deleted from any store; the system prompt is unchanged.

## 6. Execution plan

| Part | Files | Waits for | Runs as |
|---|---|---|---|
| P1: measure, class view, `repeat_class`, change record, retire `capability_gaps`/`skill_proposer`, the § 4 measure | `core/ingestion/queries.py`, `cognition_level.py`, `core/north_star.py`, `core/attention_authority.py`, `core/evolution/governance_miner.py`, `jobs/handlers/memory_health.py`, `jobs/handlers/skill_proposer.py`, `jobs/system_jobs.py` | nothing | a Hive run, `pipeline:full` |
| P2: delete `_repeat_opens`; the re-admission script (dry run on the Hive's fixtures); one home for the 96 (§ 3.4) | `core/ingestion/pipeline_v2.py`, a new `scripts/readmit_rerouted_corrections.py` | the person-words implementation landed on main (§ 3.4) | a Hive run, `pipeline:full` |
| P2b: run the re-admission on this machine | — | P2 landed | here: it reads this machine's stores; dry run first, then the run |

P1 and P2 share no file, but P2 shares `pipeline_v2.py` and its data with the person-words run, so
P1 goes out now and P2 when that run has landed. P2b runs here because only this machine has the
96 corrections.

## 7. Attempts to break it

- **A weak change closes the item and the class keeps growing.** The item reopens after three new
  conversations; the before/after line shows it. Two failed changes for one class become a
  question to the person: whether the class needs a product change.
- **Re-admission lets in something today's rules would refuse.** It goes through the same quote
  check, `user_check` and review declarations as a new correction; it adds no new rule.
- **Deleting `_repeat_opens` loses a door.** It has never opened. A correction without a quote
  still lands in the DDD, and the class view still counts it.
- **The class key is wrong when the review names an unrelated anchor.** The class view counts it
  under that class anyway. It can make a class look larger than it is, never smaller; the
  `repeat_class` work reads the corrections themselves before changing anything.

## Changelog

- r4: P2 implemented (§ 3.5).
- r3 (2026-12-02): settled by XG. Adds § 3.4, the overlap with the person-words design; P2 waits
  for that implementation.

- r2 (2026-12-02): premise corrected after a zero-context review checked against the data.
  "Repeats" is a class measure and double-counts; gap 2's cause was fixed on 11-24, leaving 96
  old entries; gap 3's case was a timing error, so it is deferred. Gap 1 is keyed on the class and
  replaces the dead `skill_proposer` path.
- r1 (2026-12-02): first draft.
