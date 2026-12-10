---
name: ddd-persist
description: "Save knowledge into this DDD's docs with an admission gate, content-type routing and retire/move; additive, never overwrites. TRIGGER: \"persist to ddd\", \"remember in this ddd\", \"sediment this lesson\". NOT FOR: behavioral rules."
tier: lazy
---
# DDD Persist (s_ddd-persist) — sediment cognition into the DDD, with discipline

Route knowledge into the correct section of THIS DDD, additively, under a lock. This is
the WRITE side of the self-養成 loop: what a dev-loop's REFLECT stage learns (whatever
pipeline the host runtime runs over this DDD) gets sedimented here so the next run is
smarter. **But persisting is a judgment, not a reflex** — most passing facts should be
SKIPPED (see Step 0).

> **DDD-native decouple of SwarmAI's `s_persist`.** Same routing discipline + admission
> philosophy, re-homed to the DDD's own files. It runs in two places:
> - **Inside SwarmAI** (`$SWARM_BACKEND_BIN` is set): submit to Cognitive Distillation Flow
>   (below). CDF's writer is the only one that writes a DDD doc there, and
>   `scripts/locked_write.py` refuses to run.
> - **On a host without SwarmAI** (Kiro, Claude Code, an AIM package): there is no CDF,
>   so write with the bundled `scripts/locked_write.py` (pure-stdlib + fcntl lock).

## The Routing Decision Tree (3 steps — do them in order)

### Step 0: Should this be persisted AT ALL? (admission gate — default is SKIP)

Persisting is not free. A stored fact that drifts becomes a **liability**: stale → it
misleads; fresh → it costs upkeep; and if it never drove a judgment, it was worthless the
moment it was written. **Most passing facts should NOT be persisted.**

**REJECT (do not persist) — volatile, zero-decision-value data:**
- Counts that drift: LOC, file/test counts, line numbers, star/fork snapshots, token sizes,
  "N sessions / N commits", percentages-of-the-moment.
- A raw number whose only use is "to know the number." If it doesn't change a future
  *decision*, it's a measurement — take measurements live, don't store them.
- Status true only right now: "build is green", "3 tabs open".
- One-off transient context with no cross-session reuse.

**For a drifting-but-occasionally-needed metric:** store the **reproducible method** (the
command that regenerates it), NEVER the frozen output. Or describe it qualitatively.

**ADMIT (persist) only if BOTH hold:**
1. **Decision-relevant** — it will change how the agent or user judges/acts later.
2. **Stable** — it won't be wrong next week without anyone touching it (a convention, an
   architecture decision, a failure lesson, a principle — not a live metric).

When in doubt → **SKIP** and say so briefly. Under-persisting costs a re-derivation;
over-persisting poisons recall with stale noise. **If Step 0 says SKIP → stop here.**

### Step 1: Is this a behavioral RULE (governance), not knowledge?

If the content is a behavioral rule / standing rule / gate that would change how the agent
ACTS across all work — it's **governance, not knowledge**. Signals: "from now on always",
"add a rule", "behavioral gate".

**If YES → REDIRECT**, don't write it here: governance belongs in the DDD's ③ `gates/`
(an executable gate + knockout test) or the project's rule doc — promoted deliberately,
via the 养成 ladder, not dropped into a knowledge section. Only NON-rule knowledge continues.

### Step 2: Route by content type

| Content type | Destination (section) | Type |
|---|---|---|
| **Failure / bug / regression lesson** | ② `IMPROVEMENT.md` § What Failed | pitfall / correction |
| **Success / ROI / caught-a-bug lesson** | ② `IMPROVEMENT.md` § What Worked | guideline / principle / decision / model / process |
| **Risk / watch-for / gap with no evidence yet** | ② `IMPROVEMENT.md` § What to Watch For | guideline / pitfall |
| **Architecture decision or principle** | ② `TECH.md` § Architecture | decision / principle |
| **A load-bearing subsystem, what it owns** | ② `TECH.md` § Key Subsystems | model |
| **Technical convention / dev command** | ② `TECH.md` § Conventions | guideline / process |
| **Runtime trap / env issue** | ② `TECH.md` § Runtime Traps | pitfall / correction |
| **What it is, for whom, why** | ② `PRODUCT.md` § Vision | principle |
| **What it does that alternatives do not** | ② `PRODUCT.md` § What Makes It Different | model |
| **Strategic priority** | ② `PRODUCT.md` § Strategic Priorities | decision |
| **How anyone can tell it works** | ② `PRODUCT.md` § Success Criteria | guideline / process |
| **Non-goal / defer** | ② `PRODUCT.md` § Non-Goals | pitfall / correction |
| **Project decision (+ rejected alternative)** | ② `PROJECT.md` § Recent Decisions | any |
| **Deep reference material (tables, specs, long notes)** | `knowledge/<topic>.md` in the DDD's knowledge section | — |

These are the sections and types CDF writes; nothing else goes in the four docs. Every
entry is `- [type] **Title** what …` followed by its metadata line.

> **The key question when unsure which doc:** *"这条经验，对这个 DDD 的未来判断还有用吗？"*
> A DDD's four docs ARE its cross-run memory — there is no separate MEMORY.md here. Route
> by *which kind of judgment* it informs (product / technical / lesson / decision), per the
> table above. If it's not about THIS DDD's domain at all → it probably fails Step 0.

## Inside SwarmAI: submit to Cognitive Distillation Flow

Use this whenever `$SWARM_BACKEND_BIN` is set. Do not write a DDD document or proposal
file: CDF's writer is the only one that writes there. The door depends on where the
knowledge comes from:

| It comes from | Door |
|---|---|
| A file or a document: a DISTILL item, a design doc, a wiki page or shared document (Confluence, Quip, Google Docs), a document pasted into the chat | `ingest document` (§ From a file or a document) |
| What the person said themself in this conversation | `ingest submit --source S1` (§ From what the person said) |

Never submit a document's content through S1. S1's evidence is the person's message, so
the content would be recorded as the person's own words, without its source, and S1
takes at most three units per message.

### From a file or a document: `ingest document`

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
   `PROJECT.md`: those are the entries a declaration is checked against. A hit in the
   Brain's `knowledge/` folder (the reference copy you just saved shows up there) or in
   a `*-archive*` file is not one. Each hit starts with a line
   `` - `<id>` · <path>:<line> ``; the id is the 8 characters in backticks, and the
   entry's first line is the line after `§ <section>`, not that heading. Copy at least its
   first 12 characters; the whole line is safest. Code checks only that the two name one
   entry, and a declaration that names none is dropped, so the unit is written as new.
4. **Write each unit to the standard the readers of a new Brain use**:
   - Only what passes Step 0 and is about this Brain's domain.
   - A `decision` carries `why` and `rejected_alternatives` (write `none` when the
     document names none); a `process` carries `how`.
   - A principle, a model, a pitfall and a guideline each go in their own type (Step 2's
     table). One unit holds one thing.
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

Build one complete project-scoped `contracts_v2` unit and bind it to this turn's user
message with `--evidence last-user` (the CLI resolves the message from the session; a
stored event id goes stale from the second turn on):

```bash
printf %s '{"kind":"cognition","type":"guideline","scope":"project:<project>","title":"<complete title>","what":"<complete claim>","how":"<reusable method>","why":"<why it compounds>","applicability":"<trigger>","evidence":[]}' | \
  "$SWARM_BACKEND_BIN" ingest submit --source S1 \
  --evidence last-user --payload-json - --wait 10
```

A cron, auto-nudge, or injected turn has no eligible user event and must not call
S1. Relay the CLI echo to the user **unchanged**, including the complete text,
actual destination, and hint. No human approval queue is created.

User edits, retirements and moves go through the workspace editor API with the
`expected_revision` returned by its latest GET. A stale revision returns 409 and must be
reloaded. Directory operations containing governed files are refused; project
rename/delete use the governed tree-move operation.

## On a host without SwarmAI: locked write

When `$SWARM_BACKEND_BIN` is not set, append the entry to the section Step 2 chose with
the bundled writer. It holds an advisory lock for the read-modify-write, so two writers
cannot lose each other's entry. It only adds; it never rewrites an existing entry.
`--file` is the path of the DDD's doc wherever this host keeps it (in a DDD's own tree
the four docs are in its understanding section; in an installed package, its `context/`).

```bash
python3 scripts/locked_write.py --file <path to the DDD's TECH.md> --section "Runtime Traps" \
  --prepend "- [pitfall] **<complete title>** <claim> **Why:** <why>.
  <!-- source:manual -->"
```

## Verification

- [ ] The entry is decision-relevant, stable, self-contained, and includes why.
- [ ] Inside SwarmAI, a file or document: it was read whole from a workspace file (a
      reference copy for a URL), each unit was checked with `cognition find` and declares
      `same` / `adds` where one applies, and `ingest document` reported every unit written,
      already there, or fixed and run again.
- [ ] Inside SwarmAI, the person's own words: `ingest submit --source S1 --evidence last-user`
      was used and the CLI echo was relayed unchanged.
- [ ] Inside SwarmAI: no DDD file was written directly.
- [ ] Outside SwarmAI: the entry went through `scripts/locked_write.py` into the section
      Step 2 chose.
