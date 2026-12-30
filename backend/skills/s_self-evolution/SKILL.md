---
name: self-evolution
description: "Manage governance (SOUL principles, AGENT/STEERING rules, gates): classify, capture, promote, refine, retire, compress. TRIGGER: \"add rule\", \"promote this correction\", \"steeringify\", \"加条规则\". NOT FOR: one-off file edits."
tier: always
platform: all
---
# Self-Evolution — Governance Lifecycle Manager

Manages the Three-Layer Governance OS: Principles → Rules → Gates.
Read INSTRUCTIONS.md for the full protocol.

## Six Operations

| Operation | Trigger | What It Does |
|-----------|---------|-------------|
| **CLASSIFY** | Any governance change proposed | Classify layer, parent principle, check overlap and size delta |
| **CAPTURE** | User correction detected | Submit the correction through CDF |
| **PROMOTE** | A Governance Candidate row at 3/3 OR user request | Elevate from EVOLUTION → AGENT/STEERING (absorbs steeringify) |
| **REFINE** | Principle not precise enough | Sharpen existing principle/rule wording |
| **RETIRE** | Rule covered by gate, or user request | Remove from active rules, record in EVOLUTION |
| **COMPRESS** | 3+ rules share same root | Merge into single rule with broader coverage |

## Admission, not a count budget (enforced on PROMOTE/REFINE)

There is no count cap (AGENT.md § Intake Gate): the real risk is attention dilution, which no
count measures. Every new rule passes three questions — a NO blocks it: (1) a genuinely new
axis? overlap → fold into the existing rule; (2) load-bearing — can I name the failure it
prevents? (3) belongs here — principle → SOUL, one-off → EVOLUTION, better as a mechanism →
SOUL P7. Before drafting, ask whether a clearer skill, a better tool result, a mechanism or an
edit to an existing rule fixes it: a new sentence in the prompt is the last resort. An addition
that would dilute the set must REPLACE an existing rule or not land.
Then its form: plain text only if it changes what you do in any session; what one kind of work
needs is an on-demand part of the same file (the standard: `"$SWARM_BACKEND_BIN" cognition get
AGENT.md#governance-intake`).

## Intake Classification (on every governance change)

Before writing to SOUL/AGENT/STEERING:
1. **Layer:** principle / rule / gate / knowledge?
2. **Parent:** which SOUL principle?
3. **Overlap:** `"$SWARM_BACKEND_BIN" cognition find --in context,evolution --query "<proposed text>"` (SOUL / AGENT /
   STEERING / SELF are context files), entry by entry; list the top matches and say fold-into or new-axis.
4. **Delta:** what the change removes, and the file's size before → after.
5. **Source:** user / correction / pipeline / self-detect
6. **Tested:** the moments replayed with today's text and with the new one (INSTRUCTIONS.md
   § Before and after): the numbers, or why it was not tested

Output brief → the user approves. Governance is never auto-written; 3× evidence only makes a
proposal eligible.

## Writing to EVOLUTION.md

Never edit EVOLUTION.md: Cognitive Distillation Flow's writer is its only writer.
- A correction the user just made (CAPTURE), or a status change the user just approved
  (promoted / retired), is submitted as one complete unit bound to that user message:
  `"$SWARM_BACKEND_BIN" ingest submit --source S1 --evidence last-user
  --payload-json -` with `"kind":"cognition"`, `"scope":"agent"` and `"type":"correction"`. A status change is a new unit that names the entry it updates;
  CDF links it with `supersedes`, the old text stays.
- Corrections you notice yourself, with no user message to bind, are not submitted: CDF
  extracts them from the session after it ends.
- Relay the CLI echo to the user unchanged.

STEERING.md is a user file: change it only through the workspace editor API with the
`expected_revision` of its latest GET, after the user approves the text.

## Verification

- [ ] **Correction submitted** — one `ingest submit --source S1` unit
- [ ] **Classification brief output** — before any governance file write
- [ ] **Admission passed** — overlap listed, fold-or-new-axis stated, size delta shown
- [ ] **Tested line in the brief** — before and after per moment, or not tested and why
- [ ] **EVOLUTION.md not edited directly** — every change went through `ingest submit`
