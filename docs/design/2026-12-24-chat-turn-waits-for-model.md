---
title: "A chat turn that cannot reach the model waits, and continues by itself once"
date: 2026-12-24
created: 2026-12-24
updated: 2026-12-24
project: SwarmAI
status: built 2026-12-24
related: backend/core/model_wait.py; backend/core/ingestion/unreachable.py; docs/design/chat-turn-liveness.md; docs/design/2026-11-20-feature-map-fake-model.md
---

# A chat turn that cannot reach the model waits, and continues by itself once

## 1. Why

On one person's machine 111 of about 2,470 chat turns in 14 days ended in an error. 62 were
Bedrock's refusal of requests from the network's location, 14 the local thinking gateway not
reaching Bedrock, a few a refused connection or credentials that were not loaded. The card
showed the raw API error, and the person typed "continue" by hand, often several times.
Sending again at once fails again: the refusal lasts as long as the network's way out does.

## 2. What the person sees

A card instead of the raw error, in the UI language: what is wrong, what to check, and that
the conversation is saved and continues by itself when the model can be reached. **Try now**
asks at once; **Stop waiting** ends it (the card then offers Continue). Missing credentials
have the existing Fix the sign-in button. The raw error is under Details. When the model is
reachable the reply goes on in the same bubble, after one quiet line.

## 3. Design

| Part | Where | What |
|---|---|---|
| Which errors | `core/ingestion/unreachable.py` | One expression for the CLI's own error result, read by CDF (behind its prefix) and by chat (bare). Kinds: region, connection, credentials. The gateway's "upstream unreachable" was added, so CDF postpones on it too |
| Code and text | `session_utils.MODEL_BLOCKED_CODES` | Three codes on the turn's `error` event and `turn_outcome`, the raw text as `detail` |
| The wait | `core/model_wait.py`, table `model_waits` (schema v39) | One row per session |
| The probe | `model_wait.probe_model` | One call with one output token, for all waits together, 15 s, 30 s, 60 s, then every 2 minutes; the loop ends when nothing waits. It asks where the CLI asks: Bedrock, or the person's `ANTHROPIC_BEDROCK_BASE_URL` |
| The continuation | `run_conversation(resume_wait=)` | A turn with source `resume` and no user row. The CLI resumes its transcript, tool results included, and gets a system prompt to go on and not repeat a finished tool call |
| The card | `ModelBlockedCard`, `modelWaitStore` | The session state carries `model_wait` with the failed outcome's time, so the wait shows on that turn's card only |

**Who waits.** A turn the person started, and an answer or a background report that follows
one. Bots, jobs, channels and tasks dispatched to a Hive keep their own behaviour. (2026-12-30: a wake about a run
or a red line waits too; its own next try came three hours later, so finished work stood still.)

**Never twice.** The continuation claims the session's turn (the hub's one-turn claim), gets a
slot, and only then deletes the row; it runs only if its delete removed it. The person's
message, Stop, Stop waiting and a deleted session delete the same row. So of these exactly one
wins, in one process or across a restart. A process that dies after the delete loses the
automatic continuation, never doubles it: the card then offers Continue.

A Stop that comes while a refused turn is still closing finds no row yet: it is remembered
for that turn, which then stores none.

**A wait is kept** when the session is busy or no slot is free.

**The probe passes, the CLI is refused.** They can take different paths. After a continuation
in which the model wrote nothing the session pauses 1 minute, then 5; after three in a row it
stops waiting. A continuation whose CLI transcript was gone counts as one of these: the next
starts from the stored history.

## 4. Rejected

- **The desktop waits and sends "continue".** A closed tab never continues, two windows send
  twice, and the text shows as typed by the person.
- **A hidden queued message.** The drain merges all queued rows into one user turn, so it would
  mix with the person's own words.
- **Retry inside the running turn.** It holds a process and a slot for hours, is lost at a
  restart, and blocks the person's next message.
- **Send the last message again.** It repeats tool calls that already ran.
- **Waits read from the last `turn_outcome`, with no row.** Nothing can be taken atomically, a
  Stop leaves no trace, and every start scans all sessions.
- **An expired sign-in waits too.** It has its own card and code; only errors that say the model
  could not be reached wait.

## 5. Checked, and not

Every error text was read off the bundled CLI against a local server. The whole path (the
real app, the bundled CLI, the scripted model refusing in the middle of a turn) continued once
in the same message, ran the command once and stored no user message, also after a restart. The
walk `chat-model-blocked-v8kd` covers the UI. Not checked: a real refusal by Bedrock, which
needs a network it refuses.
