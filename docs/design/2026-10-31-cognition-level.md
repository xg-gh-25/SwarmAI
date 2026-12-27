---
title: "Swarm's cognition level: is it needing the person less"
created: 2026-10-31
updated: 2026-12-25
project: SwarmAI
status: "implemented (r5: beside the share, corrections and repeats per 100 messages)"
---

# Swarm's cognition level

Mockup: `Knowledge/Mockups/2026-10-31-needs-you-cognition.html` (approved by XG 2026-10-31,
"按这版做，回补 4 周"). Companion of `2026-10-31-cdf-health.md`.

r2 (XG: "先不考虑cost 我们先保证这个东西有用"): r1 measured back-filled weeks with a judge
and recorded weeks with the review's record. The two instruments differ (the review records
every small correction), so the curve could not show a trend: this week read 28% against
33-61% before, an artifact of the switch. Now every shown week is judged the same way, the
review's record checks the judge (of 14 conversations it recorded a correction in, the judge
found 13), and the curve's line and the headline pool four weeks (single weeks swing by
20-40 points), weighted by conversations.

r4 (2026-12-24): two faults made the headline read "corrected 8% of 842, was 36%: better"
when it was not. (a) Every `role='user'` row counted as the person's, and SwarmAI stores its
own prompts as user rows: over 700 of the 842 sessions were Bot and automatic runs nobody
corrected. With the same verdicts, the sessions the person wrote in gave 35 of 96, then 59
of 108. (b) A session is corrected or not as a whole, so a longer one is likelier to be, and
the two windows' sessions differed in length. § 2 and § 3 describe what is counted now.

r5 (2026-12-25): the share of conversations stopped telling better from worse. In 2026-W45
to W48 and in W51 and W52 every conversation of ten or more messages held a correction, before and
after alike, so the share followed how many long conversations a week had. Labelling the
person's messages one by one showed what the share hid: corrections per 100 messages about
the same (25.4, then 27.5), having to say it again up from 2.0 to 5.3. § 4.1 adds both.

## 1. What it answers

Under the queue in the first Needs You tab: is Swarm needing the person less? The first tab
holds what the person cares about: what needs them now, and whether the system as a whole is
getting better. It measures outcomes only. How much is stored, or how many corrections were
logged, rises whatever happens and says nothing about judgment.

## 2. What is shown

1. One sentence and the share of this week's conversations the person did not have to
   correct; below it, how many of this week's corrections repeat one made before.
2. A weekly curve of both. Back-filled weeks are dashed. Vertical marks show where the rules
   the agent reads changed.
   The trend is computed once, in the backend (`cognition_level.trend`, r3 2026-11-15): the
   last four weeks pooled against the four before, **compared at equal session length** (r4).
   Session-weeks are put in bands by the person's messages in them (1, 2-3, 4-7, 8-15, 16 or
   more: `LENGTH_BANDS`), the shares are compared band by band, and the differences are
   averaged with one mix for both windows: a band weighs `n1 * n2 / (n1 + n2)` of its two
   session counts (Mantel-Haenszel), so a length only one window has weighs nothing. The 95%
   interval takes the variance of that average when a band's two shares are one
   (Cochran-Mantel-Haenszel: it holds with few sessions in a band; one corrected and one
   clean session added, so 0% or 100% still has a width). In a simulation with no change at
   any length, corrected shares of 10% to 85% and 12 to 100 sessions a window, it called a
   direction in at most 5.5% of draws, whether or not the length mix moved; the plain
   comparison of r3 did in 97% when the mix moved (100 sessions a window). What is left: lengths within one band, above all the open one, can
   still differ. It says "better" or "worse" only when the interval excludes zero, otherwise
   "no visible change (±X points)" with X the interval's half-width; a window with fewer than
   10 judged sessions in the bands both have gives no direction ("too few sessions for a
   trend"). The share shown first is the plain one; the two shares the verdict is about are
   named "at equal session length" beside it. The prompt headline (`core.north_star`)
   and this tab both read that one result and word it the same way
   (`backend/tests/fixtures/north_star_trend_wording.json` holds both sides to it). Before
   r3 the headline compared one week with the mean of the earlier weeks within ±5 points and
   the tab four weeks with four at ±5 points; at about 36 sessions a week the noise is about
   ±16 points for one week and ±11 for four, so both called noise a trend.
3. "Where its mistakes come from": the newest monthly brain mistake audit as one chain
   (learned and kept → put in front of it → used right → still true), each link with the
   mistakes it leaked and what to improve; the largest link is red.
4. Whether written knowledge gets used (`status.north_star`), and a link to the Health tab.

## 3. Sources (no new measurement except the back-fill)

| What | From |
|---|---|
| corrected sessions | the judge's verdicts (§ 4), one instrument for every week (r2); `queries.read_corrections` (the corrections the after-session review recorded, and from when the record covers, `covered_from`) checks them |
| sessions per week | `data.db` user rows the person wrote (§ 3.1), by local ISO week (stored local, no offset) |
| back-fill | `cdf_health.db` `correction_backfill`: one judge verdict per session-week of the weeks shown |
| repeats | the review's `repeats` declaration on a recorded correction |
| marks | `cdf_health.db` `rule_marks`: each health pass records the hash of `.context/{SOUL,AGENT,SELF,STEERING}.md` and the product version; a change is a mark; the first pass's are `:first` and not shown. Plus the day the record began |
| mistakes | the newest `Knowledge/JobResults/<YYYY-MM>-brain-mistake-audit.json`, else a baseline report |
| used | `status.north_star` |

### 3.1 Whose message a user row is (r4)

Decided per row in `core/person_rows.py`, never by the session or its title; the count of
interventions in a pipeline run (`core/run_interventions`) reads the same rule.

1. The provenance ledger (`session_inputs`, whose `ref` is the row's id) records whose words
   every send is, from the router's `input_origin`. `user_message` is the person's; `system_prompt` is SwarmAI's or a Host
   agent's; `channel_message` is somebody else's in a channel. The text is not looked at, with
   one exception: the prompts a button sends for the person (continue a run, a decision note,
   continue a Brain's setup, a ToDo dispatched from an empty Swarm Out tab, a task
   dispatched to a Hive) are recorded as theirs, though
   they did not write them, and do not count.
2. A row with no such record (from before the ledger, 2026-10-28; whose record failed to be
   written; or a message that is only a quote, a fenced block or an attachment, recorded in
   parts): its `metadata.origin` `host` or `wake` says it is not the person's.
3. Neither: the opening words of the prompts SwarmAI sends, read from the constants that send
   them. Anything else is taken as the person's.

Undecidable, and counted as the person's: a row with neither record nor mark whose text opens
like no known prompt (a prompt reworded since, a channel peer's old message); what an agent or
a job posted to the chat route before callers were identified (2026-12-01); a button's prompt
outside the list (the Brain Hub's "Create" and "Add knowledge", Needs You's "send now": text
built from a form or an item and sent at once, with nothing on the row that tells it from
typed text). The other way round, words the person added to one of those prompts do not
count.

What this changes in the measures of the report:

| Measure | Counted SwarmAI's own sessions | Now |
|---|---|---|
| corrected share, sessions per week | yes | the person's messages only |
| known-class share, corrections per week, correction classes and `repeat_class` items | yes: the review also reads sessions SwarmAI started | a correction of a session the person never wrote in is left out (`persons_corrections`); one whose session the chat store no longer holds is kept |
| sessions the review knows corrected or clean, agreement | yes | only sessions the person wrote in; "clean" is measured from the person's last message |
| where mistakes come from (audit) | no: its unit is a mistake of the agent, pipeline findings included, not a session | unchanged |
| accepted rules before and after | no: whether a mistake came back, whoever noticed it | unchanged |
| knowledge used, CDF health, cost, marks, file sizes | no: no session of the person's in them | unchanged |

A recorded correction belongs to the week of the session's last message from the person at
or before the review recorded it (a review can run the next week). A session not judged yet
is not counted (`judged`). A week with fewer than 3 judged sessions has no rate.

## 4. The back-fill

Run by each health pass (job or re-check), once per session-week: a Bedrock call
(`feature=cdf.health`) given only the person's own messages of that session and week, each an
escaped JSON string inside its tag, asking whether the person corrected the agent at least
once (a new request, a next step, approval or refining their own request is not). A week still
running is judged again when it has more messages of the person. A verdict keeps the digest
of the text it was made on (`text_digest`); one from before that stands when the user rows it
counted are the person's messages and nothing else, and is judged again otherwise (until
then it is still read, but not once the judge has given up on the person's messages). No
verdict is deleted: one of a session the person never wrote in is
left out when read. A failed call leaves the session-week
for the next pass, up to 3 attempts on the same messages. Marks are a plain log (a change back is a mark too). Cost on this instance: 143 session-weeks,
about 8 minutes, a few dollars, once.

### 4.1 Per 100 messages (r5)

`core/ingestion/message_rate.py`. The same pass labels every message the person wrote, 40 a
call with the newest earlier ones of that session and week as context: does it correct the agent,
and does it say something the person had to say before (counted only on a correction). Kept
per session-week in `message_marks` with the positions, so a label can be looked up; labelled
again only when the messages change, given up after 3 failed attempts on the same ones. An
answer without exactly one label per message is a failure: half the labels would read as
fewer corrections.

The two rates pool the same four weeks against the four before. Messages of one session are
alike, so the 95% interval treats sessions as clusters, a session of several weeks once per
window (the variance of a ratio estimator; none at all still has the width 3 / n); on this instance's data it gave the same intervals as resampling the sessions. Shown in the
headline, in `scripts.north_star` and as two numbers in the tab; "worse" only outside the
interval. The session share stays as it was, judged by its own instrument.

The judge names what was wrong with each correction (`FAULTS`, not kept): asked only yes or no
it called plain requests corrections and missed "in Chinese!".

Limits. A hand check of 22 labels of the first wording found about 7 in 10 right, so read the
change, not the level; a bare link with "merge failed" is mostly read as a status note. The kind of work moves the rates too (defining a metric is corrected far more often
than running a deploy). A click on a suggested next step counts as a message (about one in
five, before and after).

## 5. Not in this change

- An attention item when the curve falls: later, once there are several recorded weeks.
- Product-source rule changes (SOUL/AGENT edits ship as a version) are marked only through
  the projected `.context` copies and the version, not by commit.

## 6. Verification

Tests `backend/tests/test_cognition_level.py` and `desktop/.../places/brain/__tests__/BetterView.test.tsx`:
week composition (record, covered, back-fill, minimum), back-fill scope (only uncovered,
once, failure left, only the person's messages, escaped), back-fill horizon, marks only for
changes, audit selection (newest month, previous, baseline), route model, placement under the
queue. Each guard mutation-checked. The trend
(r3): `test_the_trend_is_called_only_outside_its_interval` (the interval, its width at 0%,
the 10-judged minimum), and the shared wording in `test_north_star.py` and
`cognitionLevelText.test.ts` over one case file. r4: `test_person_rows.py` (every prompt SwarmAI
sends, from what builds it; the record over the text; the button prompts; the mark), and in
`test_cognition_level.py` a Bot-only session, a mixed session, old verdicts, a change in
length alone in both directions, and the stored rows to the headline end to end.
