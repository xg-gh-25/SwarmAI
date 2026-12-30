# Context Hygiene — Clean & Compress the Context Files

The methodology for cleaning / 瘦身 SwarmAI's context files, so the next session
doesn't re-derive "which source file, edit where, cut what." Codified from the
2026-08-11 session that compressed them all.

Two modes: **manual** (§1-§6 — a human-directed semantic sweep of a named file) and
**audit** (§7 — re-read the governed files for contradictions, duplicates and
instructions written for an older model). Both share the same red line (§4).

> **What this is NOT (scope-away — read first, avoid the trap):**
> - **NOT `s_persist`** — that routes NEW knowledge by content-type to the right section.
>   This skill cleans what's ALREADY there and knows which SOURCE FILE to edit + whether a
>   rebuild is needed. Orthogonal.
> - **NOT a scheduled job.** A batch judge over a curated store finds ~0 and mis-deletes
>   load-bearing content; a weekly report nobody reads is noise. Both modes run when a
>   person or the governance-audit hint asks for them.

---

## 1. Source-Routing Table — WHERE to edit + does it need a rebuild

**⚠️ Do NOT trust a frozen copy of this table — DERIVE IT LIVE.** The authoritative
routing is the `CONTEXT_FILES` list in `backend/core/context_directory_loader.py`
(the `user_customized` field drives it). Re-verify against source every time (R30#1):

```bash
"$SWARM_BACKEND_BIN" py <skill>/scripts/scan.py --routing            # prints the live table
"$SWARM_BACKEND_BIN" py <skill>/scripts/scan.py --routing --file MEMORY.md
```

The four classes (read out of `user_customized` and `template_owned`):

| Class | Files | Source of truth | Edit where → effect |
|-------|-------|-----------------|---------------------|
| **System** (`user_customized=False`) | SWARMAI · IDENTITY · SOUL · AGENT | `backend/context/<F>.md` | Startup **always-overwrites** `.context/` from source + `chmod 0444`. **Edit the SOURCE in `backend/context/`, then BUILD + RESTART.** Editing `.context/` is silently overwritten. |
| **Product** (`template_owned=True`) | SELF | `backend/context/<F>.md` | Startup writes the new version over a `.context/` copy nobody edited. **Edit the SOURCE, then BUILD + RESTART.** A copy edited by hand stops taking new versions and raises a Needs You item. |
| **Runtime** (`user_customized=True`) | USER · STEERING · TOOLS | `.context/<F>.md` (copy-if-missing) | The `.context/` copy IS the real store. **Edit it with the Edit tool: the change is staged and takes effect when the person adopts it; no build.** |
| **Runtime, CDF-written** (`user_customized=True`) | MEMORY · EVOLUTION | `.context/<F>.md` (copy-if-missing) | CDF's writer is their only writer: never edit an entry in place. An entry leaves only by an override its deciding context declares, or by a withdrawal the person asks for in this turn's message: `"$SWARM_BACKEND_BIN" py -m scripts.knowledge_withdraw --at <path>:<line> --said "<their words>"` (AGENT R24). |

**Discriminator code (cite, re-verify — do not memorize a frozen list):**
- `backend/core/context_directory_loader.py` seeding block (~L490-526): `spec.user_customized`
  True → copy-if-missing + `chmod 0644`; False → always-overwrite + `chmod 0444`.
- `backend/core/context_brain.py` tier map: `system` / `auto`.

**Gotchas that bit me:**
- `SELF.md` is `user_customized=True` too, but `template_owned` decides: its source is edited,
  never the `.context/` copy; don't auto-cultivate it.
- A system-file edit is NOT live until rebuild+restart (binary mtime > source mtime). Restart is
  destructive → **needs the user's approval** (AGENT R12).

---

## 2. Cleaning Rules — WHAT to cut

Cut these (each is drift or noise, git-recoverable):

1. **Drift numbers (AGENT R30#4)** — volatile, decision-inert figures: LOC / file / test
   counts, sizes (KB/MB/GB), token counts, %-utilization, star snapshots, "N skills", line
   numbers in prose, commit hashes as data. Stale → they mislead; fresh → upkeep for nothing.
   **Fix:** replace with the *reproducible method* (`run git ls-files | …`) or a qualitative
   fact ("runs in production daily"), OR delete. Never store the frozen output.
2. **CJK-in-system-prose** — in the 4 always-injected SYSTEM files (SWARMAI/IDENTITY/SOUL/AGENT),
   prefer English for cognition text. **KEEP:** the user's verbatim quotes (they're evidence),
   detection-term lists, and direct-mode triggers ("直接做" / "just do it") — those are
   load-bearing, not decoration.
3. **Blow-by-blow incident re-tellings → pattern + tell.** A correction that narrates the whole
   incident play-by-play compresses to its **pattern** (what class of error) + **durable tell**
   (the reusable reflex). Cut the narration, keep the judgment.
4. **Historical reframe / before-after narration** once the principle is already sedimented into
   SOUL/AGENT — the "we used to do X, now we do Y" table is history; the live principle is enough.

`scan.py` surfaces class 1 mechanically; classes 2-4 are pure human judgment.
**Scanner's drift-number detector is deliberately conservative** — it flags sized/counted
figures (LOC/tests/KB/MB/%/`~NK`) but NOT bare "line 4521" / commit hashes / "45000 tokens".
It is a lead-surfacer, not exhaustive: treat a clean scan as "no *obvious* drift," then still
read for the subtler forms in Rule 1 by hand. (Under-catching is safe here — you judge every hit.)

---

## 3. The Method — mechanical surface, then READ-and-JUDGE

**Cleaning a curated store is a READ-and-JUDGE job for the agent, NOT a batch auto pass**
(sedimented MEMORY principle). The scanner is a *candidate surfacer*, not a decider:

```
1. SCAN   "$SWARM_BACKEND_BIN" py <skill>/scripts/scan.py --root .context [--file F] [--json]
          → a candidate list (drift-number + line #s)
2. READ   open the file, read each flagged region IN CONTEXT
3. JUDGE  for each candidate ask: is this genuinely noise/drift, or load-bearing?
          (a "2MB data:-URL limit" figure in a lesson is a domain FACT, not drift —
           the scanner can't tell; you can. False-positives are EXPECTED and fine.)
4. DELETE on sight, in-place, no archive — git history is the recovery net
          (CLEANUP-TIMIDITY tell: archiving noise just relocates the graveyard).
          MEMORY / EVOLUTION entries: override or withdrawal only (§1).
5. For classes 2-4 (CJK / blow-by-blow / historical) there's no scanner — read
   the section and compress by hand, diffing by SECTION (see §4).
```

Route every edit through §1 (system or product file → edit source + flag rebuild; runtime →
edit `.context/`, staged for the person; MEMORY / EVOLUTION → override or withdrawal).

---

## 4. 🔴 THE RED LINE — never gut judgment

Compression must cut NARRATION, never JUDGMENT. Non-negotiable:

- **NEVER cut a correction's `pattern` + `durable tell`** — that pair IS the reusable
  judgment; the incident narration around it is what compresses.
- **NEVER cut a principle/rule kernel** — the imperative + its one-line why.
- **Diff by SECTION, not by line count.** Every philosophy/pattern section must either
  map to the compressed version OR be re-homed with a documented reason. A large
  line-count drop is itself the SIGNATURE of the gut-and-summarize bug — re-verify it,
  don't celebrate it. (206→44 line drop = the tell I'd deleted the value.)
- The goal is "same judgment, fewer tokens" — if a future session couldn't make the
  same decision from the compressed text, you cut too much.

---

## 5. Boundaries

**Always:** derive routing live (§1); read-and-judge each candidate (§3); preserve
pattern+tell / principle kernel (§4); git is the recovery net (delete noise, don't archive).

**Ask first:** touching a SYSTEM file (needs build+restart — get the user's approval, AGENT R12);
deleting anything borderline (not clearly noise/drift).

**Never:** auto-fix / batch-delete (scan.py is read-only by iron law); cut a pattern+tell or principle kernel; the irreversible-destructive-op gate still applies (this is about noise in git-tracked
files — recoverable; it does NOT relax the gate on repo-visibility/force-push/deleting
non-gitignored user data).

---

## 6. Scanner reference

`scripts/scan.py` — read-only. `--routing` (live table) · `--root DIR` · `--file NAME` ·
`--detector drift-number` · `--json`. It has NO `--fix`/`--apply`
mode and MUST never grow one (§3 + §4). Every hit is a lead for human judgment, not a verdict.

---

## 7. Audit Mode — re-read the governed files for the current model

**When:** the system prompt's Governance Audit line says the default model or the bundled CLI
changed (CLI only: do the mechanism part below, then step 3); the user asks for a prompt
audit; or a batch of governance changes is about to land.

**Scope:** SWARMAI, SOUL, AGENT, SELF (edit the `backend/context/` source), STEERING, TOOLS (`.context/`).
MEMORY / EVOLUTION are knowledge stores — use §1-§6 for them. **And the mechanisms**: every
gate, reminder, limit and wrapper the product puts around the agent (`core/hook_builder.py`
registers them), because they rest on what a model or the CLI did when they were made.

**The mechanism part.** For each one, three answers from facts, not from its docstring:
1. *Does it still catch anything?* `"$SWARM_BACKEND_BIN" py -m scripts.gate_audit --since <3 months
   ago> --samples 5`: how often it fired, and whether the samples were mistakes or ordinary work.
2. *Does the fact it rests on still hold?* Run that fact once on this CLI and this model without
   the mechanism (does the CLI end a background command at its timeout? does the model batch its
   calls unasked?).
3. *Did it grow by one more spelling at a time?* `git log --oneline -- <file>`: a chain of fixes
   that each cover one more way to write a command means it sits at the wrong place.
No to 1 or 2: propose deleting it with its tests and every sentence that names it. Yes to 3:
propose moving it to where the act happens, or cutting it back to the plain form.

**First, the form.** Read every sentence with the one question of the standard (`"$SWARM_BACKEND_BIN"
cognition get AGENT.md#governance-intake`): does it change what I do in ANY session? What only one
kind of work needs becomes an on-demand part of the same file: that frees more than any rewording,
and loses nothing.

**Look for three classes. Each candidate carries the file, the section and the evidence:**
1. **Contradiction** — two instructions that cannot both be followed. Quote both.
2. **Duplicate** — the same rule in two or more places. Keep it in the file that owns it
   (SWARMAI.md § "My 11 Context Files"); elsewhere it becomes a one-line pointer or goes.
3. **Written for an older model or an older architecture** — it compensates for something the
   current model does on its own (narrating progress, checking its work, "read the files that are
   already in your prompt"), or it describes a mechanism that no longer exists. Grep the code
   before keeping a sentence about a mechanism.

**Delete by default.** When behaviour is off, the fix is rarely one more sentence: prefer a clearer
skill, a better tool result or an edit to the rule that already covers it.

**Procedure:**
1. List the candidates (one table: file · section · class · evidence · proposed edit · tokens).
   The user picks.
2. Edit through the routing in §1; re-read each whole file afterwards (AGENT R30 (6)).
3. Record the audit: `"$SWARM_BACKEND_BIN" py -m core.governance_audit mark` (clears the
   Governance Audit line until the default model or the bundled CLI changes again).
4. System files are live only after rebuild + restart (needs the user's approval). After that,
   the deploy-triggered eval runs the golden cases whose `affected_by` names a changed file plus
   every behavior case, twice (`eval_runner run --affected-by <file> --with-behavior --repeat 2`),
   and compares each case with its two newest results before the change. Judge the change by
   the **definite regressions** (passed twice before, failed twice after), not the total score;
   a **possible regression** (one failure after) is for you to decide whether to run again, and a
   case whose two baseline results disagree judges nothing. A case with fewer than two results
   before the change is listed, not judged: run the same command once before the deploy.

The red line (§4) applies unchanged: cut narration and duplication, never a principle kernel or a
correction's pattern + tell.
