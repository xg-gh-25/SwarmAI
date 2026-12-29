---
title: One look for every turn card, and the code-changes card after native coding
date: 2026-10-26
created: 2026-10-26
updated: 2026-12-29
status: v4.2 implemented (steps 1-4: 446c0c526, f4c9fc3d0, 1104a6aa6, f45cc31c7, 1c5c2f082, d1afcb8ad, 8a133c475; step 6 residuals: 3df346e60); awaiting Gawan's visual check
owner: Gawan
---

# One look for every turn card, and the code-changes card after native coding

## 0. Goal and the hard constraint

Gawan, 2026-10-26, after a gallery of every chat card rendered from the real
components: the cards look like different products; "not ready to push" style cards
must go; pipeline deliverables must look like every other deliverable; a file is one
line and its name is never cut; and a native coding turn ends with no card for its
file changes and commits, which is a bug.

**Hard constraint: chat performance does not change.** Nothing is added to the send
path, to each streamed token, or before any tool call runs. New work runs in the
existing `turn_changes` pool. At turn end it stays inside the existing
`FINISH_BUDGET_S` (10 s), measured in §4.

Kept as they are (Gawan's earlier lines): the in-progress call and thought, the 2 s
fold delay, scroll-up freeze, the zone layers, the failure card (H) and the
background-agent card (I), the header dot.

## 1. What changes

| # | Surface | Today | After |
|---|---|---|---|
| A | Product rows (in turn + end card) | v3 box, a long name may wrap | same box; name `nowrap`, never cut; only the grey folder shrinks (middle cut) |
| B | Pipeline run: `RunResult`, `AttentionCard` ("Not ready to push", "Needs your judgement") | own cards, amber | **not rendered**; one grey run line (§5). Backend blocks unchanged, history untouched |
| C | Pipeline docs: `DocCard` under a stage, `SummaryDocRow` on the end card | own looks (Show full text / Open, purpose, REVIEW stats, skipped rows) | the product row under the stage row; the run's present docs join the one DELIVERABLES box. Skipped docs and stats are not shown |
| D | Act cards: AskUserQuestion, permission, escalation | three looks; "Claude needs your input" | one frame (border, primary left bar, header line, body, buttons right); "Swarm needs your decision"; once answered, one grey line |
| E | Code-changes card look | KiroCrew card (full width, ▸ diff, five-square bar, +/- on the right) | **unchanged**: it keeps its KiroCrew look. (Step 2 first moved it into the product box; Gawan 2026-10-26 rejected that: what changed in code and what files a turn produced are different questions. Reverted in 07f93fcd8.) |
| F | Code-changes card data after native coding | empty: lands are stamped `turn=none`; session worktrees are not code trees | the gate exports the turn id to the whole command; exact reflog search by turn id; session worktrees are code trees (§3) |

Not changed: which file goes on which card (a file is on one card only), the
`turn_product` model, the stamp format (`session_landings` builds the landing facts as
today).

## 2. One row, one box (A, C)

One component family in `ItemRows.tsx`: `ItemBox` (border, radius 10, `w-full`: the
content column's width; it was `w-fit` until 07f93fcd8, which made cards narrow; optional
header line) and `ItemRow` (badge · name · folder · tail · actions). Products and run
documents use it:

- product file: tail empty, action Copy path; the row and the name open the Canvas
- remote product: name = action, folder = target, action ↗ when a URL is known
- pipeline doc: same as a product file (name = `REVIEW.md`, folder = run dir)
- the code-changes card is NOT part of this family: it keeps its KiroCrew look (§1 E)

Name: `whitespace-nowrap shrink-0`. Folder: `shortFolder` (middle cut), `truncate
shrink-[100]`, full path on hover. If the name alone is wider than the column, the
box scrolls horizontally inside itself (`overflow-x-auto`); the name is still whole.

## 3. Code changes after native coding (F)

### 3.1 Root cause (verified 2026-10-26)

- **Commits.** A landing is attributed to a turn by the turn id in its `swarm-land`
  stamp. The id reaches `session_worktree land` only through `run_owner_gate`'s
  rewrite, which prefixes `SWARM_TURN_ID=<id>` only when the land is its line's first
  simple command (`2026-10-25-turn-result-card.md` §3.2). All 33 `swarm-land` stamps on
  main say `turn=none`; `cd <wt> && … land` and `W=$(…); … land $W` get no id
  (checked by calling `_session_worktree_rewrite`).
- **File rows.** `code_roots()` is bound checkouts + run worktrees; a session worktree
  is neither.

The stamp, the hook context that owns the turn id, and the git read are right. Only
two narrow pieces are wrong: the **shape** of the hand-off (a prefix that binds to one
simple command) and the **set of trees** the rows look at.

### 3.2 Hand-off: export, not prefix

`run_owner_gate` already sees every Bash call of the main agent and already holds the
turn id in its per-unit hook context (`ctx["_turn_id"]`, set at turn admission). The
only change: when a main-agent Bash command mentions `scripts.session_worktree` (the
gate's existing cheap substring prefilter), the gate prepends

```
export SWARM_APP_SESSION_ID=<id> SWARM_TURN_ID=<turn id>;
```

to the **whole** command line instead of putting `VAR=… ` before its first segment.
`export` applies to every later segment and to every subshell (`cd && land`, `$(…)`,
a pipe, `bash -c '…'`, heredocs, `set -e`; reproduced in bash and zsh by review 4), so
the shape of a command **that names `scripts.session_worktree`** no longer matters.
A wrapper script whose outer command does not name it (`./land.sh`) is not detected
and lands with `turn=none` (§9); AGENT.md already says to call the tool directly.
Claude Code runs each Bash call in its own shell, so the export never reaches a later
call. Unchanged:

- the per-unit context is the source (two units with one session id each hand their
  own id; no shared file, no restart overlap);
- a call carrying an `agent_id` (a sub-agent, which can outlive the turn) gets only
  `SWARM_APP_SESSION_ID`, so its land is on Canvas, not on a turn card (existing R1);
- a command that sets either variable itself is not rewritten;
- the gate stays the one Bash hook that returns `updatedInput`. Hooks do not feed each
  other's `updatedInput` (`hook_builder` merges output dicts), so when the pipeline
  path also rewrites the same line the gate composes both into ONE `updatedInput`
  (export in front of the pipeline result). Syntax and dangerous-command checks keep
  seeing the original command, as they do today for the pipeline rewrite;
- the gate sets `ctx["_turn_sw"] = True` (any session_worktree mention this turn).

Cost: string work in a hook that already runs; nothing on send, per token, or per
other tool call.

### 3.3 Read: exact search by turn id, only when this turn could have landed

`_turn_lands` and `expect` go. At turn end, **only when `ctx["_turn_sw"]`**,
`TurnChanges` asks git for every reflog entry stamped with this turn:

```
git log -g --all --format=%H%x00%gs%x00%gd --fixed-strings --grep-reflog=turn=<turn id>
```

per bound repo, on the `turn_changes` pool, under the existing deadline. One land
updates both the destination branch's reflog and the checkout's `HEAD` reflog, so it
is returned twice (`main@{N}` and `HEAD@{N}`, checked on this repo): hits are
**deduplicated by (repo, new sha, full stamp) before** any check or cap. Each distinct
hit is then checked exactly as `session_landings` checks a stamp today (session key,
`onto..new` ancestry, row cap) and becomes one `landed` entry. Through git, so files
and reftable both work (review 4 reproduced reftable); `--all` covers every branch and
linked-worktree `HEAD`, so a branch switch does not matter; no entry cap, so a busy
reflog cannot hide it and no `truncated` block appears for a turn that landed nothing.
Measured: 55-61 ms (this session), 91-140 ms over 4,134 entries (review 4); it grows
with the reflogs and stays deadline-bounded. A turn without a session_worktree
command runs no git.

A file that has both an in-place row (§3.4) and a row under a verified landing of the
same `(gitRoot, path)` is shown once, under the landing.

A reflog expired between the land and the turn's end (seconds) is the only way to lose
it; that repo is then simply absent, as today.

### 3.4 Session worktrees are code trees

At turn start, inside the existing async start job (`turn_snapshot` pool), `git
worktree list --porcelain` per bound repo (15-25 ms measured) finds worktrees on
`refs/heads/session/<key>-…`; each gets today's start snapshot and today's rule (a
snapshot finished after the turn's first tool call is not used). A worktree created
during the turn: start = the commit of the branch reflog's `branch: Created from` entry
(`git reflog show refs/heads/<branch>`, through git). No such entry → left off. Rows
were limited to the files the turn wrote (`note` / `note_tool`); since 2026-12-29 every file
that changed there is a row (`canvas-changes-from-turns.md`, addendum 2026-12-29). A detached
session worktree and a rebase of an unlanded one: §3.6.

### 3.5 Pipeline runs

A pipeline landing writes no stamp. A run can land several repos; the engine keeps
`landed_shas` (one per repo, `pipeline_stage_events`) but the summary keeps only the
last as `landedSha`. `pipeline_summary` gains `commits: [{repo, sha}]` from
`landed_shas` (additive; old blocks keep `landedSha`, read as one commit). COMMITS lists
each as `<sha> · pipeline run <run id>`.

### 3.6 Residuals closed (step 6, Gawan 2026-10-26)

**Detached session worktree.** `session_trees` found a worktree only by its branch line
in `git worktree list`, so a detached one (a rebase stopped on a conflict, a checkout of
a sha) had no rows. `create` names the worktree `<root>/<name>/<repo>` and its branch
`session/<key>-<name>`, so a detached worktree under the session-worktree root is this
session's when `refs/heads/session/<key>-<name>` exists for its `<name>` (one `git
for-each-ref` per bound repo, in the same start job). Not a guess: the name is unique per
create, and the branch must exist.

**Rebase of an unlanded session worktree.** The row diffs the turn's start tree S with
the end tree E, so after `git rebase <base>` it also held what the base gained (other
sessions' lines in the same files). For a session tree, the start is moved onto the new
base first: B_s = merge-base(HEAD at start, base), B_e = merge-base(HEAD at end, base),
where base is the main checkout's branch and, since 2026-12-29, its upstream (`base_refs`). If B_s =
B_e nothing moved and S is used as today. Otherwise S' = `git merge-tree --write-tree
--merge-base=B_s B_e <S as a commit>` (S is committed with `commit-tree`, unreferenced),
and the row diffs S'..E: exactly this turn's edits on the new base. A conflict (exit 1) or
an older git leaves that tree's rows off; never S..E. A worktree created in the turn has
S = the `Created from` tree, so S' is B_e's tree. The start snapshot of a session tree
also records its HEAD (one `rev-parse`). Cost: at turn end, two `merge-base` per touched
session tree; `commit-tree` + `merge-tree` only when a rebase happened.

**Wrapper scripts.** Not changed. Handing the turn id to every Bash line would make
`run_owner_gate` return `updatedInput` (an allow) on every call and read landings at
every turn end. Measured: of the 11 lands on 2026-10-26 after 12:00, the 7 with
`turn=none` all came before 446c0c526 (15:19); none since. AGENT.md says to call the
tool directly; a wrapper's land stays on Canvas.

## 4. Cost (measured 2026-10-26 on this repo)

| Step | Where | Cost |
|---|---|---|
| send, each token | — | 0 |
| each Bash call mentioning session_worktree | existing gate | string concat |
| turn start | existing async start job | `git worktree list` 15-25 ms per bound repo + today's snapshot per session worktree |
| turn end, only if the turn ran session_worktree | `turn_changes` pool, deadline-bounded | 60-140 ms per bound repo, grows with reflog size |

## 5. The pipeline run line (B)

`RunResult` and `AttentionCard` are not rendered (Gawan, 2026-10-26: the agent says it
in its answer). One grey line from `pipeline_summary`: `run_8f2a · <completed |
abandoned | failed> · landed c063b99 | not landed · N documents`. History unchanged;
`pipeline_summary` only gains `commits` (§3.5). (Commit `d1ebb11b5`, another session,
already removed the push verdict from pipeline output.)

### 5.1 Run details under the line (review 4 M4, Gawan 2026-10-26)

What the backend really carries (checked in `pipeline_stage_events.summary_block`):

| Item | Source | Shown |
|---|---|---|
| intent | `state.requirement`, clipped to 200 | yes: "Asked" |
| not-landed reason | `notLandedReason` | yes, only when not landed |
| five-dimension audit | `audit.render(fmt="card")` text | yes, as rows (below) |
| missing required docs | `docs[].absolutePath == null` and `required` | yes: names + "not written by this run" (the backend has no finer reason; none is invented) |
| solved (before/now) | hard-coded `None` | no: never produced; the frontend branch is dead and is deleted |
| REVIEW stats (`stat`) | not produced by the backend (fixtures only) | no: dead, deleted |

**Shape.** Under the grey run line, a two-column detail list (no frame, no card):
Asked · Not landed (if any) · Audit · Missing documents (if any) · Full report
(`REPORT.md`, a link that opens it in the Canvas). The line has a chevron and
toggles the list.

**Expanded by default** (Gawan, 2026-10-26: "我建议默认展开"), every run, every
outcome. The user can collapse it; that choice is per message, in memory, not
persisted. Nothing is moved or recoloured when it collapses, so the stream-order and
liveReload properties are unaffected (the list is part of the same row).

**Audit rows.** One row per dimension: name, verdict word, one-line detail (the name
and verdict never truncate; the detail truncates with the full text on hover). PASS
and "—" (not measured) are dim; WARN uses `--color-status-warning`, BLOCK
`--color-status-error`, on the verdict word only. A dimension the audit could not
measure shows "—" and the audit's own detail, never a made-up 0.

**Backend change (zero cost).** `summary_block` gains `audit: [{dim, verdict,
detail}]`: the five rows `audit.render` already builds, handed over before they are
joined into text (`state.audit_rows`, written beside `audit_card`). No recomputation.
A block without `audit` (old runs) shows its `auditCard` text as before; history is
not touched.

## 6. Removed

Frontend: `RunResult` (its verdict, intent and audit move to the run line's detail
list, §5.1; its dead `solved` branch is deleted), `AttentionCard`, `SummaryDocRow`
(and its dead REVIEW `stat`), `DocCard` excerpt and buttons,
the amber styles, the separate answered/decided cards. Backend: the first-segment
`VAR=` prefix for session_worktree, `_turn_lands`, `read_session(turn_id=, expect=)`
in `TurnChanges` (Canvas and ToDo keep `read_session` without a turn). Tests rewritten
to the new rules, reasons in the commit message.

## 7. Acceptance tests (written first, red on today's code)

Frontend
1. A long file name renders whole on one line in product, pipeline-doc and changed-file
   rows (box `scrollWidth > clientWidth` when narrow); only the folder truncates.
2. Those rows and the commit row share one `ItemRow`.
3. `pipeline_summary` + `pipeline_attention` → no run-result / attention card; one grey
   run line; present docs are rows in the DELIVERABLES box.
3a. The run line's detail list is expanded on first render for landed, not-landed and
   abandoned runs; it shows Asked, the not-landed reason only when not landed, five
   audit rows from `audit` (WARN/BLOCK coloured on the verdict word, PASS dim),
   missing required docs, and a REPORT.md link; no solved and no REVIEW stat. A block
   without `audit` shows the `auditCard` text. Clicking the line collapses it.
3b. Backend: `summary_block.audit` equals the rows `audit.render(fmt="card")` prints,
   in order, for a measured run and for one with unmeasured dimensions.
4. AskUserQuestion / permission / escalation: one frame; header says Swarm. Answered →
   one grey line that still carries the decision: each question with its selected
   value (multi-select and custom answers too), the command with Approved / Denied /
   Expired, the escalation's resolution. Pending permission keeps its timeout; History
   (read-only) shows no buttons.

Backend (real repos in tmp, the real `session_worktree` script, the real gate)
5. `cd <wt> && … land`, `W=$(…); … land $W`, `bash -c '… land'` from the main agent →
   stamp carries the turn id; the card lists commits and files.
6. The same from a sub-agent → `turn=none`, not on the card.
7. Another session's land and this session's previous-turn land → not on the card.
8. Land into a branch, then switch the checkout's branch → still on the card.
9. A reflog with > 200 newer entries → still found; a turn without session_worktree
   runs no git at its end and gets no block; one land → exactly one `landed` entry
   (branch + HEAD reflog hits deduplicated).
9a. A file edited in a session worktree and landed in the same turn → one row.
9b. The session_worktree export and the pipeline rewrite on one command → one
   `updatedInput` carrying both.
10. Session worktree present at start, edited, not landed → rows; created in the turn →
    rows from its creation commit; another session's worktree → none.
11. Two units with one session id hand different turn ids.
12. A pipeline run landing two repos → both commits in COMMITS; an old block with only
    `landedSha` → one.
13. `note_tool()` and the token path start no subprocess; stream-order and liveReload
    properties stay green.

Each fix gets a mutation check.

## 8. Steps (one ff-merged commit each, no push)

1. Backend §3 + tests 5-12 (incl. 9a, 9b; `pipeline_summary.commits`).
2. `ItemBox` / `ItemRow`; product rows (A); tests 1-2. (The changes card stays KiroCrew-style.)
3. Pipeline (B, C, §5, §5.1, `summary_block.audit`); tests 3, 3a, 3b.
4. Act cards (D); test 4.
5. Gawan checks light and dark; then spec v6 §8 and `2026-10-25-turn-result-card.md`
   §3.2 are synced.

## 9. Residuals

- A CLI-initiated turn: if its first tool call is a land that runs before
  `begin_injected_turn` sets the new id, it carries the previous turn's id and is on no
  card (Canvas shows it).
- A sub-agent's land is on Canvas only (unchanged).
- A hand-written `merge --ff-only` has no stamp; AGENT.md forbids it.
- A reflog expired within the turn loses that landing from the card.
- Uncommitted edits in a worktree removed during the turn are not shown.
- Stamps are unauthenticated (prior R2): display only.
- A wrapper script that calls session_worktree without the outer command naming it
  lands with `turn=none` and is on Canvas only.
- A detached session worktree whose `<name>` no longer has its branch (deleted by
  hand) is not found.
- A rebase whose replay of the turn's start conflicts leaves that tree's rows off (§3.6).
- The injected-turn window (first entry) is not measured; review 4: unbounded while
  the unit is busy, and only a land started inside it is affected.

## 10. Review history

- v1: worktree registry + per-tool HEAD tracking; replaced once the root cause was found.
- v2: no turn id, branch-reflog byte offsets. REDESIGN (async race, reftable, branch
  switch, gc, creation line location).
- v3: turn id via a session-keyed file. REDESIGN: injected turns and prewarm compound
  commands not covered; one file shared by two units; removing `expect` with the
  200-entry cap misses lands and makes `truncated` blocks on every busy repo
  (`_block` keeps them, checked).
- v4 (this): after three redesigns, back to the root: the existing turn id, stamp and
  per-unit hook context were right. Two narrow changes: an `export` hand-off that
  any command shape inherits, and an exact `--grep-reflog=turn=<id>` search over all
  reflogs, run only when the turn used session_worktree.
- v4 review (2026-10-26): FIX FIRST, not redesign. Applied (v4.1): dedupe branch +
  HEAD reflog hits (B1, checked on this repo); `pipeline_summary.commits` for
  multi-repo runs (B2); the export guarantee narrowed to commands naming the tool
  (M1); one row for a file both in place and landed (M2); detached / rebase cases
  listed as residuals (M3); answered act lines keep the decision (M5); one composed
  `updatedInput` (N2); measured cost range corrected (N1). M4 (machine facts of a run)
  kept as Gawan decided.
