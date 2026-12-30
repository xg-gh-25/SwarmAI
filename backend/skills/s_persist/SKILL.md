---
name: persist
description: "Save knowledge to the right store (DDD docs, MEMORY.md, Knowledge/Internal, EVOLUTION.md) by content type. TRIGGER: \"remember\", \"persist\", \"沉淀\", \"record this\", \"save lessons\". NOT FOR: governance rules (s_self-evolution)."
tier: always
---
# Persist — Unified Knowledge Routing

Persist knowledge through Cognitive Distillation Flow: you submit a unit, CDF's writer
chooses the file and section.

## Before submitting

### Step 0: Should this be persisted AT ALL? (admission gate — default is SKIP)

Persisting is not free. A stored fact that drifts becomes a **liability**: stale → it
misleads; fresh → it costs upkeep; and if it never drove a judgment, it was worthless
the moment it was written. The best fix for a misleading stale entry is to never store
it. **Most passing facts should NOT be persisted.** (AGENT R30#4 / P6.)

> **This is JUDGMENT, not a gate.** No regex or hook can decide it — the same string
> (`91K`) is a liability as a *usage snapshot* and fine as a *budget cap*. It cannot be
> mechanically enforced, so it lives here as a norm you must **apply, not check off**.
> Reading this as a denylist is the failure mode: don't pattern-match the examples
> below, ask the one question.

**THE ONE QUESTION (apply to every number / status / fact before storing it):**

> **Is this value dynamic — AND does it change no future judgment?**
> If both → **REJECT.** A value earns a place ONLY if it's *decision-relevant* (it will
> change how the agent or user judges/acts later) AND *stable* (it won't be wrong next
> week without anyone touching it). Both must hold. The conjunction is the whole test:
> - *dynamic + drives-no-judgment* → REJECT (a token count, a star snapshot).
> - *dynamic + decision-relevant* → keep, but store the **method** not the frozen value
>   (a version bump matters, so record "run `X` to get it", never the number itself).
> - *stable + decision-relevant* → keep (a convention, an architecture decision, a
>   failure lesson, a principle).
> - *stable + drives-no-judgment* → still SKIP (trivia is not knowledge).

**Examples of REJECT (illustrations of the question, NOT a checklist to match):**
- Continuously-drifting counts: LOC, file/test/skill counts, line numbers, star/fork
  snapshots, token sizes, "N sessions / N commits", percentages-of-the-moment.
- A raw number whose only use is "to know the number" — that's a measurement, taken live.
- Status true only right now: "daemon is up", "CI is green", "3 tabs open".
- One-off transient context with no cross-session reuse.

**For a drifting-but-occasionally-needed metric:** store the **reproducible method**
(the command / query that regenerates it), NEVER the frozen output. Or describe it
qualitatively ("runs in production daily") instead of with a number. A number stored
with a "⚠️ don't trust, re-measure" warning next to it is STILL a liability — the
warning does not travel with the value when it's later read and quoted.

> **Live anchor (2026-07-19):** a `~91K token` snapshot sat in an injected context file next to its
> own "⚠️ do NOT trust as current" warning. The agent read it, ignored the warning, and
> quoted `91K` as current to the user (real value: 50K). The warning failed; only NOT
> STORING the number would have. This is why the norm is "don't let it in", not "label it".

When in doubt → **SKIP** and say so briefly. Under-persisting costs a re-derivation;
over-persisting poisons recall with stale noise. **If Step 0 says SKIP → stop here, do
not route.** Only content that passes Step 0 continues to Step 1.

### Step 1: Governance or knowledge? (which APPROVAL PATH)

Routing wrong here is the #1 mis-persist: a system-identity or product-level design
principle wrongly landed in a DDD's TECH.md (2026-08-15).

> **SSOT for file ownership = `SWARMAI.md` § "My 11 Context Files — Position & Ownership".**
> Key consequence encoded there: **SwarmAI product/system architecture goes to the
> SwarmAI DDD's TECH.md** (or SWARMAI.md for charter-level statements), never into a file
> read every turn.

**The axis is NOT "can I write it?" — it is "which APPROVAL PATH does it change through?"**
Everything is changeable (that is what cognitive self-evolution IS); nothing is "forbidden".
The paths differ only in WHO approves and WHERE the source lives. Two structural facts
drive this (SSOT: `context_directory_loader.py` `CONTEXT_FILES` + `user_customized` flag):

1. **Source vs projection.** SYSTEM-OWNED files (`user_customized=False`, chmod `0o444`)
   have their SOURCE in `backend/context/<f>.md` and their `.context/<f>.md` is a **read-only
   PROJECTION overwritten from the source every session** — hand-editing the projection is
   futile. Editing them = edit the `backend/context/` source **+ rebuild**.
2. **Governance never auto-writes.** SOUL/AGENT/STEERING change ONLY through
   `s_self-evolution` PROMOTE, which carries the human-approval gate (model proposes, OS
   gates, human approves). This is the promotion path, not a ban.

**Governance signals** ("new rule for STEERING", "from now on always", "add to AGENT.md",
"behavioral gate", a P-level principle, a system/product design principle): the content is
governance/identity, not agent-writable knowledge → route it to its approval path
(`s_self-evolution` for SOUL/AGENT/STEERING; `backend/context` source-edit+rebuild for
SWARMAI/IDENTITY), tell the user which path + why, do NOT hand-write the file. Anything else
is submitted (§ How to submit).

## RETIRE / MOVE

Do not invoke a legacy mutator. User-directed retirement and moves go through the
workspace editor APIs, which require the revision returned by the latest read and use
`governed_edit`. If a directory contains governed files, edit the files individually;
only project tree moves are supported atomically.

## How to submit

S1 is for what the person said themself. The content of a file or document (a design
doc, a wiki page, a document pasted into the chat) never goes through S1, which would
record it as the person's own words, without its source, and S1 takes at most three units
per message. It goes through `ingest document` (§ From a file or a document): with
`--project <P>` and scope `project:<P>` for a project, with `--project General` and scope
`world` for knowledge that belongs to no project.

### From a file or a document: `ingest document`

`<P>` is the Brain the knowledge goes to. For the General Brain use `--project General`
and scope `world` wherever this says `--project <P>` and `project:<P>`.

1. **Put the document in the workspace.** The CLI reads only files inside the workspace,
   never content you hand it. A file already in the workspace is used where it is. A URL
   document (one behind a login is fetched with whatever tool can reach it), a file
   outside the workspace or a document pasted into the chat (its original is wherever the
   person says it came from) is first saved whole, never summarised, as a reference copy at
   `Projects/<P>/2-understanding/knowledge/<name>.md`, starting with a header like:

   ```markdown
   > Reference copy of <original URL or path>, saved <YYYY-MM-DD>. The original wins where the two differ.
   ```

   A document you cannot reach is reported as not reached, and nothing is written for it.
2. **Read it whole**, every section, table and appendix, before writing any unit.
3. **Check each candidate against what the Brain holds.** For each one, run
   `"$SWARM_BACKEND_BIN" cognition find --project <P> --query "<the unit's topic words>"`
   and declare what it is:
   - already there: `"same": "<id> | <first line>"`. Submit it with the declaration;
     CDF does not write it again.
   - the same subject with something new: `"adds": "<id> | <first line>"`.
   - neither: leave both out, and it is a new entry.

   Declare only against a hit in `PRODUCT.md`, `TECH.md`, `IMPROVEMENT.md` or
   `PROJECT.md`: those are the entries a declaration is checked against. A hit under
   `2-understanding/knowledge/` (the reference copy you just saved shows up there) or in
   a `*-archive*` file is not one. Each hit starts with a line
   `` - `<id>` · <path>:<line> ``; the id is the 8 characters in backticks, and the
   entry's first line is the line after `§ <section>`, not that heading. Copy at least its
   first 12 characters; the whole line is safest. Code checks only that the two name one
   entry, and a declaration that names none is dropped, so the unit is written as new.
4. **Write each unit to the standard the readers of a new Brain use**:
   - Only what passes Step 0 and is about this Brain's domain.
   - A `decision` carries `why` and `rejected_alternatives` (write `none` when the
     document names none); a `process` carries `how`.
   - A principle, a model, a pitfall and a guideline each go in their own type. One unit
     holds one thing.
   - Never change what the document means: do not strengthen, soften or merge its claims,
     and keep its terms.
   - When the document and the code disagree, write a `pitfall` that states both sides
     (what the document says, what the code does, and where) and leaves the choice to the
     person or a later conversation. A document never replaces an entry, including one
     read from the code.
   - Every unit is `"kind": "cognition"` with `scope` `project:<P>`, a `topic`
     (`decision`, `product`, `architecture` or `lesson`: the document it belongs in),
     `type`, `title`, `what` and `applicability` (when it applies; required), plus `how`,
     `why` and `rejected_alternatives` as its type needs. Leave out `evidence`,
     `user_quote` and `overrides`: the CLI sets the evidence to the document itself and
     drops the other two. A document gives cognition only, never a ToDo or an event.
5. **Run the CLI** with the units in one JSON file (or `--units-file -` for stdin). Each
   item names the `--source` it came from, written exactly as passed:

   ```bash
   "$SWARM_BACKEND_BIN" ingest document --project <P> \
     --source Projects/<P>/2-understanding/knowledge/<name>.md --units-file <units.json>
   ```

   ```json
   [
     {"source": "Projects/<P>/2-understanding/knowledge/<name>.md",
      "unit": {"kind": "cognition", "type": "decision", "scope": "project:<P>", "topic": "decision",
               "title": "<complete title>", "what": "<the decision>", "why": "<why>",
               "rejected_alternatives": "<what was rejected and why>", "applicability": "<when it applies>"}},
     {"source": "Projects/<P>/2-understanding/knowledge/<name>.md",
      "unit": {"kind": "cognition", "type": "pitfall", "scope": "project:<P>", "topic": "lesson",
               "title": "<complete title>", "what": "<the new point>", "applicability": "<when it applies>",
               "adds": "<8-char id> | <first line of the entry it adds to>"}}
   ]
   ```

   Several documents go in one call with one `--source` each. The CLI checks every unit
   before it writes any, so one invalid unit means nothing is written. Read the result of
   every unit: fix each refused one by the field or reason it names, and run again with
   only the units not yet written (a written unit sent again is reported as already
   there). On a Brain still being set up, the units wait and are written when it is ready.
   Tell the person, from the CLI's result and not from your declarations, what was
   written where, what was already there, and what was skipped and why.

### From what the person said: S1

Sources never choose a file or edit governed content. Build one complete
`contracts_v2` unit and bind it to the user message that asked for persistence.
Pass `--evidence last-user`: the CLI resolves this turn's user message from the
session. (Never pass `$SWARM_LAST_USER_EVENT_ID`: a reused CLI keeps the id of the turn
it was started on, which is stale from the second turn on.)

```bash
printf %s '{"kind":"cognition","type":"guideline","scope":"<scope>","title":"<complete title>","what":"<complete claim>","how":"<action when applicable>","why":"<why it matters>","applicability":"<trigger>","evidence":[]}' | \
  "$SWARM_BACKEND_BIN" ingest submit --source S1 \
  --evidence last-user --payload-json - --wait 10
```

The CLI validates that the evidence is the latest user event of this turn and
allows at most three units for it. A unit that does not fit the contract comes back as
its own `{"status": "rejected", "unit": N, "detail": "<field>: <why>"}` line and the CLI
exits 2: fix the field it names and submit that unit again. A cron, auto-nudge, or injected turn has no
eligible user event and must not call S1. Relay the CLI echo to the user
**unchanged**, including its complete text, actual destination, and hint. A timeout
means the candidate is visible in Cognitive Distillation Flow, not that it failed.

### Files read every turn need the person's own words (`user_quote`)

STEERING, USER and TOOLS take a unit only on the person's own words; MEMORY and
EVOLUTION take it on the person's words or on a measured result. For S1 the words are
`user_quote`: copy part of **this turn's** user message exactly (spacing and quote marks
do not count). Two checks follow, and both must pass:

1. the quote is found in this turn's message;
2. an isolated check, shown only the person's own messages and the unit, finds that the
   quoted words actually say what the unit claims. A short "save this" or "do better"
   says nothing about the claim, so it fails here even though it is found in step 1.

A unit that fails either check is not lost: it goes to the project's DDD or the General
Brain (recalled when needed). The `--wait` echo's `hint` names which check failed.

```bash
printf %s '{"kind":"cognition","type":"correction","scope":"agent","title":"<complete title>","what":"<complete claim>","how":"<action>","why":"<why>","applicability":"<trigger>","user_quote":"<the person'"'"'s words from this turn, copied exactly>","evidence":[]}' | \
  "$SWARM_BACKEND_BIN" ingest submit --source S1 \
  --evidence last-user --payload-json - --wait 10
```

When the point was said in an **earlier** turn and this turn only says "save it", do not
submit it through S1: S1 cites only this turn, so the isolated check refuses it. The
after-session review reads every message of the conversation and takes it from the
earlier words. Tell the person it will be recorded when the session ends, and stop.
Never submit the same unit again after a refusal: the same evidence gets the same result,
and every resubmission writes one more copy where the first one landed.

## Rules

- **Never edit a governed destination directly** — only run `ingest submit`.
- **Complete claim** — include the conclusion, applicability, and why/how needed to understand it later.
- **Current evidence** — pass `--evidence last-user`; never cite an older turn.
- **Every-turn files need `user_quote`** — this turn's own words, saying what the unit
  claims (§ Files read every turn); without it the unit is kept on demand.
- **No pre-routing** — scope and project context are hints; CDF owns the final destination.
- **Governance detection** — behavioral governance still follows its explicit promotion path.
- **Reach decides the scope** — `"agent"` and `"world"` are read in every future session:
  use them only for what changes how the agent judges in most tasks (a principle, a
  decision, a model, a correction, a broad lesson). A fact that matters only when one tool,
  library, API or subject comes up, however reliable, is `"project:<that project or
  subject>"` (a subject that is no project goes to the General Brain under its name);
  the user's own rule or preference is `"user"`.
- **Project context** — a unit about one project says so in its scope: `"scope":"project:<name>"`
  plus `"topic"` (`decision` / `product` / `architecture` / `lesson`); there is no separate
  project field (an unknown field refuses the unit). Do not invent a project.

## Verification

- [ ] Payload is complete and self-contained.
- [ ] What the person said: `--source S1` and `--evidence last-user` were supplied.
- [ ] A file or document: it was read whole from a workspace file (a reference copy for a
      URL), each unit was checked with `cognition find` and declares `same` / `adds` where
      one applies, and `ingest document` reported every unit written, already there, or
      fixed and run again.
- [ ] The CLI echo was relayed to the user unchanged.
- [ ] No governed file was written directly.
