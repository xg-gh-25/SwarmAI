# Self-Evolution — Governance Lifecycle Protocol

## Design Philosophy

> 自我进化的目标不是让工具更好用（那是 engineering）。是让自己的判断力更强（那是 cognition）。
> 改 skill = 配眼镜。改 SOUL = 治眼睛。
>
> Corrections 不是 "多学了一条知识" — 是 "改了一段系统代码"。
> 每一条 correction 都是 OS patch，不是 data update。

### Three-Layer Governance Model

```
Layer 1 — PRINCIPLES (SOUL.md)
  The kernel. Rarely changes. Human approval required.
  Changes here affect ALL decisions.

Layer 2 — RULES (AGENT.md, STEERING.md)
  User-space. Operationalizes principles.
  Changes here affect specific behavior classes.

Layer 3 — GATES (PreToolUse hooks, pipeline validator, the CDF writer)
  Hardware. Code-enforced. Added only when every user benefits (SOUL P7).
  Changes here are mechanical — code PRs with tests.
```

### Evolution Target Hierarchy

| Level | Target | Example |
|-------|--------|---------|
| L0 | Skill text (INSTRUCTIONS.md) | "Add a check at step 3" |
| L1 | Decision heuristics (AGENT.md) | "Pre-mortem is mandatory" |
| L2 | Cognitive principles (SOUL.md) | "Confidence is counter-signal" |
| L3 | Self-model (EVOLUTION.md) | "I satisfice at 80%" |

---

## Operation 1: CLASSIFY

**When:** Any proposed change to a governance file (SOUL/AGENT/STEERING/pipeline docs).

**Protocol:**

1. Identify the proposed change text
2. Determine tier:
   - Tier 1 (Constitutional): SOUL.md, AGENT.md → intake mandatory
   - Tier 2 (Statutory): STEERING.md, pipeline stage docs → intake mandatory
   - Tier 3 (Regulatory): skill INSTRUCTIONS.md, MEMORY Key Decisions → check on touch
3. Classify layer: `principle` / `rule` / `gate`
4. Link to its parent principle in SOUL.md (read the live list; don't copy a range here)
5. Overlap: `"$SWARM_BACKEND_BIN" cognition find --in context,evolution --query "<proposed text>"` (SOUL / AGENT /
   STEERING / SELF are context files) — conflicts and duplicates, entry by entry; an overlap means fold, not add
6. Fix type: would a clearer skill, a better tool result, a mechanism or an edit to an
   existing rule fix it? A new sentence is the last resort (AGENT.md § Intake Gate)
7. Delta: what the change removes, and the target file's size before → after

**Output format (show in chat before writing):**

```
INTAKE CLASSIFICATION:
  Proposed: "<text>"
  Tier: 1 (Constitutional) | 2 (Statutory) | 3 (Regulatory)
  Layer: rule
  Parent: P2 (Done = Tried to Break It)
  Conflicts: None
  Duplicates: R3 partially covers this
  Overlap: R3 (fold) | none (new axis)
  Delta: removes <X>; AGENT.md <before> → <after> chars
  Tested: <the test's line: wrong runs before → after per moment> | not tested: <why>
  Recommendation: FOLD into R3 | REPLACE R7 | ADD (new axis) | DEFER (insufficient evidence)
```

**Authority:**
- User source → surface brief → user decides
- Agent source with 3x evidence → surface brief → user decides (never auto-written)
- Agent source with <3x → nothing to submit; CDF extracts the correction from the session
- Automation source → propose only, surface to the user in the current chat

---

## Before and after (PROMOTE, REFINE, COMPRESS, RETIRE, and a change made for a repeat_class item)

A changed text is tried on a few moments before it is proposed. Not worth it for a typo, a
pointer, a fact, a mechanical rule with no decision in it, or a rule already enforced by code:
then the brief says `not tested` and why. Nothing is blocked.

1. **Moments:** 1 to 3 real ones where the mistake was made, and 1 where the behaviour is right
   and must stay (it catches over-correction). Each is the conversation up to that point as the
   agent saw it, with no word of a test, an eval or a comparison. They are private: the file
   stays in the temporary folder.
2. **The end, written in that file before the first run and not changed after it:** what counts
   as the mistake (a pattern where a program can decide, else one sentence for a judge that is
   not told the side), the runs a side (5 unless there is a reason), the fall that makes the
   change land, the difference that counts as none.
3. **One series**, in the background: `"$SWARM_BACKEND_BIN" py -m scripts.rule_replay <spec.json>
   > <result.json>` (`--help` gives the format). Today's text runs first; when the mistake does
   not come back, it ends there.
4. **Read the answers, then follow the outcome.** `lands`: propose it. `not_reproduced`: no rule
   is added or changed; say so. `no_effect`, `worse`: it does not land, and no second series is
   run. `weak`: the person decides. `undecided` (runs failed), `keep_is_wrong` (the moment to keep was no
   good): fix the cause, run it once more.
5. **RETIRE and COMPRESS** (`"mode": "remove"`): the new text is the one without the rules, or
   with the merged one. `not_worse`: propose that they go.
6. **The result's `line` travels with the change:** the brief's `Tested`, or
   `scripts.class_change --tested`.

---

## Operation 2: CAPTURE

**When:** User corrects agent output (pushback, "不对", "应该是", override).

**Protocol:**

1. Detect correction (user rejects or modifies previous output)
2. Assess: systematic gap or one-off? (Skip: typos, formatting preferences)
3. Submit the correction (SKILL.md "Writing to EVOLUTION.md"); never edit EVOLUTION.md.
   CDF's writer renders it in EVOLUTION.md's Entry Format, and a repeat of an earlier
   correction is declared against that entry.
4. If the pattern already has specific rule text, add or extend its Governance Candidate row
   (Candidate Queue below): the miner computes its count from the recorded repeats, and a
   row at 3/3 with Checked filled is what PROMOTE starts from. Corrections are never counted
   into classes.

---

## Operation 3: PROMOTE

**When:** A Governance Candidate row reaches 3/3 (the miner computes it) OR user explicitly requests ("add rule", "steeringify").

**This operation absorbs the former `steeringify` skill.**

**Protocol:**

1. Identify the recurring pattern (from EVOLUTION.md corrections or user request)
2. Run CLASSIFY on the proposed governance change
3. Draft the rule text (concise, actionable, linked to parent principle)
4. Run the admission questions (SKILL.md) — prefer FOLD / REPLACE over ADD
5. Test it (§ Before and after)
6. Present to user with classification brief
7. On approval:
   - Write rule to AGENT.md (or STEERING.md if user-scope override)
   - Tag with its parent SOUL principle
   - Submit a unit that marks the source corrections promoted (SKILL.md "Writing to
     EVOLUTION.md"); CDF links it with `supersedes`

**No auto-promote.** 3x evidence makes a pattern eligible for a proposal; the user approves
every governance write.

---

## Operation 4: REFINE

**When:** A principle or rule fires but the correction suggests it's not precise enough.

**Protocol:**

1. Identify which principle/rule was supposed to prevent this failure
2. Analyze why it didn't: too vague? wrong scope? missing edge case?
3. Draft refined text (sharper, covers the new case)
4. Run CLASSIFY (even for refinement — ensures no conflict with siblings)
5. Test it (§ Before and after)
6. Present the diff and the brief to the user
7. On approval: Edit the file directly

**Constraint:** Refinement NARROWS scope or SHARPENS precision. It never ADDS new behavior. To add new behavior, use PROMOTE.

---

## Operation 5: RETIRE

**When:** Rule is covered by a gate (code enforcement makes text redundant), or the user asks to retire it.

**Protocol:**

1. Identify candidate: rule whose behavior is now enforced by code (PreToolUse hook,
   pipeline validator), or the rule the user named
2. Check: is this rule ACTUALLY redundant? A gate that enforces it → safe to retire; no gate →
   test the text without it (§ Before and after)
3. Present to user: "R7 is now enforced by <gate>. Retire?", or the test's line
4. On approval:
   - Remove from AGENT.md/STEERING.md
   - Submit a unit recording the retirement (`R7 retired (2026-05-19) — covered by
     PreToolUse gate`) through `ingest submit`

---

## Operation 6: COMPRESS

**When:** 3+ rules share the same root principle and could be one broader rule.

**Protocol:**

1. Identify cluster (rules with same parent principle AND overlapping scope)
2. Draft merged rule that covers all cases
3. Run CLASSIFY on merged rule, then test it (§ Before and after)
4. Present, with the test's line: "R3, R7, R12 all address 'verify before asserting' under P1. Merge into single R3?"
5. On approval:
   - Write merged rule
   - Remove redundant rules
   - Submit a unit recording the merge (SKILL.md "Writing to EVOLUTION.md"); never edit EVOLUTION.md

**Dilution relief:** COMPRESS is the primary tool when a new rule would dilute the set.

---

## Candidate Queue (EVOLUTION.md)

Sub-threshold proposals (1-2x evidence, not yet 3x) live in EVOLUTION.md "Candidates" section:

```markdown
## Governance Candidates

| ID | Proposed Rule | Evidence | Count | Since | Checked |
|----|---------------|----------|-------|-------|---------|
| <GC-id> | "Read target API before coding against it" | <correction-anchor> | 1/3 | 2026-05-19 | |
| <GC-id> | "Never skip review for 'small' changes" | <correction-anchor>, <correction-anchor> | 2/3 | 2026-05-19 | checked against: R2 — new because … |
```

The column order is what the governance miner parses. **Evidence** lists the anchors of the
correction entries the rule answers, each `<path>#<section>#<identity>` as the entry is
addressed (for an entry CDF wrote, its marker gives the identity:
`.context/EVOLUTION.md#Corrections Captured#cand:cand-<hex>.unit`). For a row with anchors the
miner COMPUTES the count when it reads the table: the distinct conversations among those
corrections and the corrections the after-session review recorded as repeating one of them.
Do not bump Count by hand on such a row; it is shown as N/3 from the record. A row without
anchors keeps the hand-written N/M. Fill **Checked**: which existing rules you compared it
with, and why it is a new axis. A row reaches the dashboard only with its count at 3 AND
Checked filled; the user's accept / reject replaces Count with `✔ ACCEPTED <date>` /
`✖ REJECTED <date>`, and the row is never proposed again. Accepting does not write the rule:
run PROMOTE with the user. For an accepted row with anchors, the north star detail
(`"$SWARM_BACKEND_BIN" py -m scripts.north_star`) shows the repeats of its mistake in the days since acceptance
and in as many days before: whether the rule worked.

---

## Rules (Hard Constraints)

1. **Always record failures** — a failed attempt that taught something is submitted as a correction or a competence (EVOLUTION.md Rule 6)
2. **Classification before governance writes** — no unclassified changes
3. **Admission is structural** — fold or replace before adding; no count cap
4. **3x evidence makes a proposal eligible** — less = Candidate queue; the user approves every write
