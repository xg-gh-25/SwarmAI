---
title: The correction loop — why corrected mistakes repeat, and three fixes
created: 2026-12-02
updated: 2026-12-02
status: r1 (draft for XG)
tags: [cdf, evolution, north-star, governance, session, recall]
---

# The correction loop: why corrected mistakes repeat

## 0. Summary

The north star's second measure is **repeats**: of the corrections the after-session review
(S7) recorded, the share it declared a repeat of an earlier one. The target is none. On
2026-12-01 the headline read "repeats 65% of 37 recorded corrections".

Every repeat was traced to the earlier entry it names and to the session it happened in. Three
separate causes explain them. Each sits at a different place in the loop:

| # | Gap | Share of this week's repeats | Where it breaks |
|---|---|---|---|
| 1 | The rule was in every prompt and still did not hold | about 15 of 24 | nothing turns a repeated class into a change at the point where the mistake is made |
| 2 | The first correction was stored where judgment does not read it | 8 of 24 | the every-turn admission rule sends a correction without the person's words to an on-demand store, and only some repeats can bring it back |
| 3 | An open session never sees corrections written after it started | 1 confirmed, likely more | the system prompt reaches the CLI once, at spawn; a tab can live for days |

The three fixes, one per gap:

1. **A repeated class becomes work for the agent, at the decision point.** When one recorded
   correction is repeated in three or more conversations, the health pass opens an item Swarm
   handles itself. The agent finds where in the work the mistake is made and changes that
   place (a skill step, an expert's checklist, a product behaviour). Only a change to governance
   text goes to the person. The north star then shows the class's repeats before and after the
   change.
2. **Keep the admission rule; widen the way back.** A correction without the person's words
   still stays out of the every-turn files. A repeat of it from another conversation brings it
   back into EVOLUTION, wherever the first one was stored.
3. **An open session gets the entries written since its prompt was built**, once, in the
   per-turn prefix. The system prompt does not change, so the prefix cache is safe.

Plus one measurement fix: the headline shows the four-week repeat share, not one week's.

## 1. The problem, measured

Source: the owner's machine on 2026-12-01. `ingestion.db` (CDF's store) and `data.db` (the
sessions' messages), read only.

**What the number means.** `core/ingestion/queries.py::corrections` reads every S7 unit of type
`correction`. `repeats` is true when its declaration named one earlier correction
(`version_vector.repeats`, set by `pipeline_v2._with_relations`). `cognition_level.series`
counts them per week; the headline shows the latest rated week (`level()["latest"]`).

**This week (two days, 16 sessions):** 37 corrections, 24 declared repeats.

**Four weeks:** 291 corrections, 85 repeats: **29%**. The one-week figure is a small sample.

**Repeat clusters over four weeks.** Only three earlier entries were repeated in three or more
conversations. All three are the head entries of EVOLUTION's largest correction classes:

| Class | Distinct conversations | Repeats | Already in governance as |
|---|---|---|---|
| Hand back to the person what the agent could do | 8 | 11 | SOUL P10, AGENT § Escalation |
| Assert a state without a same-turn observation | 5 | 5 | SOUL P1, AGENT R16b |
| Reuse what exists; one home per object | 4 | 5 | AGENT R25, SOUL P9 |

**The 24 repeats by cause:**

- **About 15: the earlier entry was in EVOLUTION** before the session started, so it was in the
  prompt. 7 of them belong to the first class above. 5 of the 15 name entries that were
  withdrawn later (`withdrawn:user-redact:<id>`), so their class is read from their text only.
- **8: the earlier entry was in an on-demand store**: `Knowledge/Library/agent-self-knowledge.md`
  (What Failed), `Knowledge/Library/swarm-out.md` (What Failed), or the SwarmAI project's
  `IMPROVEMENT.md`. Most were declared `scope: agent` with no `user_quote` and rerouted from
  EVOLUTION (`destination.rerouted_from = "EVOLUTION"`). One was declared for the subject
  "Swarm Out".
- **1 (confirmed by time): a long-lived tab.** One tab recorded "a push is not done until its
  CI runs are green" at 16:06 UTC. At 17:09 UTC the same mistake was corrected in a tab open
  since four days earlier. That tab's prompt was built before the entry existed.

**Measurement caveats.** Some declarations name the right class but the wrong instance. The
monthly mistake audit (October, before the class structure of EVOLUTION) found most mistakes
were "knowledge missing", not "delivered and still wrong". This week points the other way. One
week is not a trend; the four-week view in § 5 is what to watch.

## 2. Gap 1: a repeated class never becomes a change

### 2.1 Root cause

The intended path is: a recurring correction becomes a row in EVOLUTION.md's **Governance
Candidates** table; at three occurrences, with its Checked cell filled, it is proposed to the
person; the person's approval promotes it.

- `core/evolution/governance_miner.py` only **reads** the table. For a row with correction
  anchors it computes the count from `queries.repeats_of` (`computed_count`), and
  `generate_governance_proposals` returns rows at the threshold.
- Nothing in the code **writes** a row. Rows come only from an agent running the
  `s_self-evolution` skill by hand (its § Candidate Queue). The live table is empty.

So the repeat record exists and feeds nothing that acts.

A missing writer is not the whole story. Suppose a writer opened rows for the three clusters
above. Each would propose rule text for a principle that is **already** in SOUL and AGENT, and
already in every prompt. Approving it adds a duplicate sentence and dilutes the set. The GC path
promotes text into governance; these classes need something that is not more text.

### 2.2 Alternatives

**A. Auto-open GC rows.** The health pass writes a row (anchors, Since) when an anchor reaches
three conversations; an agent fills the rule and Checked.
- Effort: small.
- Risk: the proposals duplicate existing principles. They reach the person's Needs You
  (`attention_authority._collect_governance`) as decisions with no real choice in them.
- Tradeoff: fixes the missing writer, not the missing change.

**B. A repeated class becomes agent work at the decision point. (Recommended.)**
- When one recorded correction is repeated in three or more distinct conversations since the
  last change recorded for it, the health pass opens an attention item of a new kind,
  `repeat_class`, added to `attention_authority.AGENT_KINDS`. Swarm handles it; the person sees
  it only under "Swarm handles it".
- The item's message carries the anchor, the corrections that repeat it (whole), and the ask:
  find **where in the work** these mistakes are made, and change that place.
- Possible changes, smallest first:
  - a step in the skill that runs at that moment (L0);
  - a check item in the review expert that sees that kind of work;
  - a product behaviour, when one exists that makes the mistake impossible.
- Skill and expert-prompt changes are product source: the agent makes them natively (AGENT
  R1), with tests. A change to SOUL/AGENT/STEERING text is the only part that goes to the
  person, as a GC row with Checked filled.
- The agent records the change against the anchor (§ 2.4). The item closes. It reopens only
  after three new conversations repeat the class after the change.
- Effort: medium.
- Risk: the agent may choose a weak change. The before/after measure (§ 2.4) shows that.
- Tradeoff: no new store; it uses the attention lane that `job_digest` and `stalled` already
  use.

**C. A turn-end check by a model** that asks whether a reply hands back something the agent
could do. Rejected: a model's verdict cannot block (SOUL P5). As a reminder it is one more
piece of prose read at the wrong moment.

### 2.3 What "structural" means for a judgment class

No deterministic gate can tell whether a reply hands back work the agent could do. So for
these classes the lever is **where** the check is read, not whether it exists. A rule read
every turn competes with everything else in the prompt. A step read at the moment of the
decision does not.

Example from the same day. The agent sent a design that depended on its own session's
evidence to a Hive. The fix was not a new rule in AGENT. It was a stop in step 2 of the
`s_swarm-out` skill, which the agent reads exactly when it writes the task.

For the first class above, the decision points seen this week were:
- writing next-step chips;
- adding a step that waits on the person in a design;
- meeting a blocked step.

The `repeat_class` work decides per class which of these gets the change. This design does not
prescribe them.

### 2.4 Recording the change and measuring it

- Today `accepted_outcomes` measures repeats before and after acceptance, but only for GC
  rows. It is generalised to any anchor with a recorded change.
- The change record holds the anchor, the date, what changed (commit or file), and the
  agent's one-line why. It lives in `cdf_health.db`, next to `rule_marks`.
- The north star detail lists each changed class: its repeats in the days since the change,
  and in as many days before.

### 2.5 What it lets us delete

- The hand-run GC writer becomes rare: GC rows open only for genuinely new rule text.
- The skill's Candidate Queue instructions shrink to that case.

## 3. Gap 2: the first correction goes where judgment does not read it

### 3.1 Root cause

This is mostly a **deliberate** rule (AGENT R22, design 2026-10-30-cdf-agent-decides). The files
read every turn take only what the person's own words or a measurement show.

- S7's prompt asks the reviewer to copy the person's correcting words into `user_quote`
  (`sources/s7_review.py`, item 5). A correction of "one document, tool or subject only" is
  declared for that subject.
- `contracts_v2.route_unit`: `scope: agent` goes to EVOLUTION "Corrections Captured";
  `project:<P>` goes to the DDD (`DDD_MATRIX`, default IMPROVEMENT.md "What Failed"); a
  subject that is no project goes to the General Brain (`route_general`).
- `pipeline_v2._admitted`: EVOLUTION and MEMORY take a unit only when the person's words hold
  (`_quote_found`, then `user_check.grounds`) or a measurement is cited.
- A unit that fails is **rerouted, never dropped**. `pipeline_v2._home` sends it to:
  - `Knowledge/Library/agent-self-knowledge.md` when it cites nothing external;
  - the session project's DDD when it cites external content (the agent's own words, tool
    output);
  - `Knowledge/Library/general.md` when there is no session project.
- The way back is `pipeline_v2._repeat_opens`. A repeat from **another conversation** opens
  EVOLUTION, but only when:
  - the earlier entry is a captured correction as `relations_v2.corrections` defines it
    (EVOLUTION's Corrections Captured, or a Library `- [correction]` line);
  - the new unit cites nothing external.

Two holes in that way back match this week's data:

- **(a) Anchors in a project DDD never qualify.** A correction rerouted to IMPROVEMENT.md
  (because it cited tool output) is not one of `relations_v2.corrections`. A later repeat of it
  never reopens EVOLUTION.
- **(b) Anchors of type `guideline` or `pitfall` never qualify.** The reviewer sometimes
  records the person's correction as a guideline or pitfall. Two of this week's anchors were
  that ("check dispatched background tasks after a restart"; "reporting a push as done while
  CI runs hides failures").

When the second occurrence carries the person's words, it reaches EVOLUTION anyway. When it does
not, it stays off-prompt and the class repeats a third time.

### 3.2 Alternatives

**A. Keep the admission rule; let any repeat of an agent-scoped lesson reopen EVOLUTION.
(Recommended.)**
- Change `_repeat_opens` so the earlier entry qualifies when it is a lesson the reviewer first
  declared for EVOLUTION and CDF rerouted (`destination.rerouted_from == "EVOLUTION"`, read
  from CDF's record of that unit). Its file (Library or DDD) and its type (correction,
  pitfall, guideline) no longer matter.
- The other conditions stay: another conversation, nothing external cited.
- Effort: small.
- Risk: low. The rule still needs two conversations, and the origin is read from CDF's own
  records, as today.

**B. Send a correction about a tool or procedure to the skill that runs it.** The lesson would be
read at the decision point (see § 2.3). But CDF cannot write product skills (AGENT R30). This
would become a proposal each time. Covered better by gap 1's `repeat_class` work, which may
change a skill.

**C. Admit corrections without the person's words to EVOLUTION.** Rejected. It breaks R22 and
opens every-turn files to the agent's own unverified claims (memory poisoning, AGENT R32 B-class).

### 3.3 All the doors at this seam (SOUL P8)

| Store | What it does at the reopen seam after the change |
|---|---|
| EVOLUTION | reopened by a repeat of a rerouted agent-scoped lesson (new: any file, any lesson type) |
| MEMORY | `scope: world` units fall back through the same `_home`. A repeat reopens MEMORY by the same rule when the first was declared for MEMORY (`rerouted_from == "MEMORY"`). Otherwise MEMORY and EVOLUTION would disagree about the same mistake |
| TIMELINE | not affected: events, not lessons |
| Project DDD | unchanged: still where an external-citing lesson lands first; the entry stays there after a reopen, as today (a reopen adds the EVOLUTION entry, it does not move the old one) |
| General Brain | unchanged, as for the DDD |
| USER / TOOLS / STEERING | not affected: staged for the person, never reopened by a repeat |

## 4. Gap 3: an open session never sees new corrections

### 4.1 Root cause

- The system prompt reaches the Claude CLI in one place: `SessionUnit._spawn`
  (`core/session_unit.py`, "This is the ONLY place options.system_prompt reaches the CLI").
- A warm turn never sends it again. `_cached_system_prompt` only saves rebuilding a prompt the
  CLI would not take.
- A new prompt is built only when the subprocess is replaced. That happens on eviction, the
  24-hour idle TTL (`lifecycle_manager.TTL_SECONDS`), an orphan reap, a memory or RSS kill, a
  crash or poison recycle, or a resume or Refresh Context.
- There is no age or turn limit. An active tab keeps one prompt for days. On the owner's
  machine two tabs ran four days with over 2000 messages each.
- Nothing tells an open session that EVOLUTION.md or MEMORY.md changed.
- The nearest thing is recall's `context_files` leg (`recall_multi.py`). It has three limits:
  - It covers MEMORY only.
  - It needs keywords, and runs only on the first recall or on a topic change.
  - Its check of what the prompt already holds (`_memory_outside_prompt` →
    `memory_injection.recorded_selection`) is per file version, not per session. Once any newer
    build recorded the new version, a stale session thinks it already has the new entries.

How much is missed: CDF wrote 3 to 17 EVOLUTION entries a day in the last week (105 on one
consolidation day). A tab open four days missed about 40.

### 4.2 Alternatives

**A. A per-turn block of entries written since this session's prompt was built. (Recommended.)**
- Baseline: at `_spawn`, record which EVOLUTION and MEMORY entries the delivered prompt holds,
  by their entry ids (the anchors the writer assigns), never by text.
- Each turn, in `_with_turn_prefixes` (`core/session_router.py`), modelled on
  `_dispatch_digest`: entries written after the baseline and not yet shown to this session
  become one block, each entry whole (AGENT R23). Then they are marked as shown.
- An entry another entry overrides is shown as overridden, with the new text.
- The block has its own header in `core/injected_blocks.py`, so hooks strip it from the
  person's words.
- It is sent once per entry, because a warm turn's prefix stays in the CLI's history. A
  respawned session has a fresh prompt and a fresh baseline, so it gets nothing.
- Size: whole entries, never cut. The block cannot shrink an entry, so when the new entries
  would pass about 20K tokens (a consolidation day), it sends no entries. It says how many
  changed, and the session rebuilds its prompt on its next turn through the existing resume
  path (the Refresh Context mechanism). A fresh prompt is then cheaper than the block.
- Effort: medium.
- Risk: the hot path of every send. The block is read from memory per session and from the
  writer's records; it needs measured timings (the Brain's hot-path watch).

**B. Respawn the subprocess when EVOLUTION or MEMORY changes.** Rejected as the normal path. CDF
writes several times a day, so every open tab would cold-start several times a day and lose
its warm state. Kept only as A's fallback for the rare large change.

**C. Widen recall's `context_files` leg to EVOLUTION.** Rejected as the fix: recall needs
keywords and runs rarely, so a new correction is shown only by luck.

### 4.3 What it lets us delete

`_memory_outside_prompt`'s use of the global `recorded_selection` can read the per-session
baseline from A instead, and its stale-session bug goes away.

## 5. Measurement

- **Headline.** Show the repeat share over the same four weeks as the corrected share ("repeats
  29% of 291 in 4 weeks"). Keep the latest week in the detail lines. `north_star._cognition`
  reads it from `cognition_level.trend`'s window.
- **Withdrawn anchors.** Keep counting them as repeats: the mistake still happened. Report how
  many there are, because they cannot be grouped by class.
- **Wrong-instance anchors.** Not fixed in code. The reviewer is shown the existing
  corrections (`relation_prompt`), and a class is the unit that gap 1 acts on, so a declaration
  that names the class head or one of its members still counts for the class.
- **Per fix:**
  - Gap 1: before and after per changed class (§ 2.4).
  - Gap 2: the share of repeats whose anchor is not in EVOLUTION. It should fall to about zero
    for lessons first declared for EVOLUTION.
  - Gap 3: repeats whose anchor was written after the repeating session's spawn. The writer's
    time and the session's spawn time are both recorded. It should fall to zero.

## 6. Verification plan

Tests are written first and fail on today's code. Each is checked by reverting its fix
(`scripts.mutation_check`).

| Test | Asserts |
|---|---|
| `test_repeat_cluster_opens_agent_item` | three corrections from three conversations repeating one anchor give exactly one `repeat_class` item with handler `agent`. Three in one conversation, or two conversations, give none |
| `test_repeat_class_item_waits_for_new_repeats_after_a_change` | after a change is recorded for the anchor, no item until three new conversations repeat it after that date |
| `test_changed_class_shows_before_and_after` | the north star detail lists a changed class with its repeats before and after the change |
| `test_repeat_of_rerouted_ddd_lesson_reopens_evolution` | a lesson declared for EVOLUTION, rerouted to a project DDD, then repeated in another conversation without the person's words, is written to EVOLUTION (`admitted_by = repeat`) |
| `test_repeat_of_rerouted_pitfall_reopens_evolution` | the same for a lesson of type `pitfall` rerouted to the General Brain |
| `test_repeat_in_same_conversation_does_not_reopen` | unchanged rule, kept as a guard |
| `test_world_lesson_reopens_memory_by_the_same_rule` | the MEMORY door agrees with EVOLUTION |
| `test_open_session_gets_entries_written_after_spawn_once` | an entry written after a unit's spawn is in the next turn's prefix, whole, and not in the one after |
| `test_respawned_session_gets_no_new_entries_block` | a unit whose prompt was built after the entry gets no block |
| `test_large_change_asks_for_a_prompt_rebuild` | over the size limit, no entries are listed and the next turn takes the resume build |
| `test_new_entries_block_is_stripped_from_person_words` | `injected_blocks` strips the block's header |
| `test_headline_repeat_share_is_four_weeks` | the headline's repeat share and count are the four-week window's |

The invariants that must hold at the end:
- every-turn files still take only the person's words or a measurement;
- the system prompt bytes do not change for an open session;
- no unit is cut;
- the prefix cache tests (`test_prompt_cache_stability.py`, `test_system_prompt_cache_reuse.py`)
  stay green.

## 7. Execution plan

Three parts. Once this design is settled, each stands alone (AGENT R1):

| Part | Files | Waits for | Runs as |
|---|---|---|---|
| P1: repeat class → agent work, change record, before/after, headline | `core/ingestion/cognition_level.py`, `core/north_star.py`, `core/attention_authority.py`, `core/evolution/governance_miner.py`, `cdf_health.db` schema | nothing | a Hive run, `pipeline:full` |
| P2: the reopen path | `core/ingestion/pipeline_v2.py`, `core/ingestion/relations_v2.py` | nothing | a Hive run, `pipeline:full` (CDF routing) |
| P3: entries since spawn | `core/session_unit.py`, `core/session_router.py`, `core/injected_blocks.py`, `core/recall_multi.py` | nothing | a Hive run, `pipeline:full` (session hot path; timings on this machine before landing) |

The three share no file, so they go out together as one plan. The session that dispatches them
lands and judges each. P3 is also measured on this machine's own data before it lands, because
a Hive's sessions are smaller.

## 8. Attempts to break it

- **A weak change closes the item and the class keeps repeating.** The item reopens after three
  new conversations, and the before/after line shows the change did nothing. Two changes that
  fail for the same class are surfaced to the person as a question: whether the class needs a
  product change.
- **A burst of repeats in one long conversation.** Counted once per conversation (as
  `computed_count` does today).
- **The reopen path lets the agent's own claim into EVOLUTION.** It still needs a second
  conversation and nothing external cited. The origin of the first entry is read from CDF's
  records, never from a marker in the file.
- **The per-turn block grows the CLI history.** Each entry is sent once. The large-change case
  rebuilds instead.
- **Prefix cache.** The block is in the user turn, not the system prompt.

## Changelog

- r1 (2026-12-02): first draft.
