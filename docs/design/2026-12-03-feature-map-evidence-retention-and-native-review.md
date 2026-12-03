---
title: Feature Map — how long replay evidence lives, and where native work shows it
date: 2026-12-03
created: 2026-12-03
updated: 2026-12-03
project: SwarmAI
status: v1 r1, for the owner's review (one zero-context review of the premise and code claims done; its 10 findings folded in, §10). Owner direction 2026-12-03: "这些 records 必须有清理机制，不然会无限增长"; "证据只活到验收结束" judged too aggressive, so the rule keeps the last good result per walk and a short window.
related: docs/design/2026-11-18-feature-map.md (§6.4, §7, §8); docs/design/canvas-changes-from-turns.md; core/feature_map/{ledger,replay,pipeline,notice}.py; scripts/feature_map.py; core/run_protocol/engine.py (_record_feature_checks); core/run_owner_gate.py; core/swarm_workspace_manager.py (GITIGNORE_CONTENT); desktop/src/components/file-viewer/CanvasChanges.tsx; desktop/src/components/layout/PipelineRunCard.tsx (FeatureChecks)
---

# Feature Map: evidence retention and native review

## 0. Summary

A Feature Map replay leaves three kinds of record: a ledger line per walk result, the
evidence files (screenshots, and a trace on failure), and, for a pipeline run, a copy of
that evidence in the run's folder. Today one of these grows without limit, one is
never cleaned, and one is swept into the workspace's git history by the auto-commit. And
only a pipeline run shows its evidence to the person; native work shows none.

This design does three things:

1. **One retention rule** for evidence and ledger lines: keep each walk's last good
   result and its current failure, keep everything younger than 7 days, delete the
   rest. Ledger lines get the same treatment with a 30-day window, without ever
   changing a walk's quarantine.
2. **Run evidence leaves the workspace's git**: a `.gitignore` rule and a one-time,
   verified untrack.
3. **A native review place**: the Canvas Changes tab lists the walks this session
   replayed, with their screenshots, using the same `FeatureChecks` view the pipeline
   run card uses.

No video. No new job. No gate.

## 1. What is there today (measured 2026-12-03, this install)

| Record | Where | How it is cleaned | Measured |
|---|---|---|---|
| Replay sandbox | temp dir | removed after the replay (`--keep` keeps it) | fine |
| Ledger lines | `<app data>/feature_map/<brain>/<repo>/ledger.jsonl` | never | 4361 lines, 3.4 MB in 13 days; 137 walk-key × content-hash pairs for 58 walk keys |
| Evidence | `<app data>/feature_map/<brain>/<repo>/evidence/<line id>/` | last 20 per walk key, plus a current failure (`ledger.prune_evidence`, called from the CLI's `_record`) | 724 folders, 179 MB |
| Run copies | `Projects/<P>/.artifacts/runs/<run>/artifacts/feature-checks/<repo>/` | never | 192 MB over 25 runs |
| Same, in git | SwarmWS history, via `hooks/auto_commit_hook.py` (`git add -A`) | never | 791 tracked files, 743 of them PNG; `.git` is 1.0 GB |

What a replay saves (`core/feature_map/replay.py` `_config`): `screenshot: 'on'` (one
picture at the end of each test, plus one at failure) and `trace: 'retain-on-failure'`.
Average sizes: a screenshot 176 KB, a trace 1.7 MB.

What is shown to the person:

- **Pipeline run**: the run card's Deliverable section has a *Feature checks · <repo>*
  box (`PipelineRunCard.tsx` `FeatureChecks`, fed by `routers/pipelines.py`
  `_feature_checks` from `artifacts/feature-checks.json`); each screenshot opens in the
  Canvas. The REPORT has the same section.
- **Native work**: nothing. The CLI prints JSON to the agent; the person sees only the
  agent's sentence. 69% of ledger lines (3005) come from native work.

## 2. Who uses the evidence, and when

The retention rule follows these uses; anything outside them is not kept.

| Who | When | What they need |
|---|---|---|
| The agent | right after the replay | the result and the failure's error (in the CLI output; no file needed) |
| Pipeline TEST | after the head replay and the base replay, same run | the head lines and their evidence, to copy into the run (`engine._copy_feature_evidence`) |
| The person, pipeline run | when they judge the run, usually the same day | the run's screenshots, on the run card |
| The person, native work | when they judge the session's work | the session's latest screenshot of each walk it replayed |
| The person or agent, later | between landing and release (recent releases came 4 to 10 days apart) | the screenshots of recent work |
| Whoever debugs a regression | when a walk that used to pass fails, any time later | the walk's **last passing** screenshot, to compare |
| The quarantine rule | at every replay and TEST | the walk's results for its current content hash (lines only) |

## 3. The retention rule

### 3.1 Evidence (app data)

The evidence of a ledger line is kept when **any** of these holds, and deleted otherwise.
"Latest" never counts a base replay (`trigger: base`), so a run's base replay never
pushes its head failure out (r1 finding 1):

- **(a) last good**: it is the latest non-base `pass` of its walk key (any content hash);
- **(b) current failure**: it is the latest non-base line of its walk key for its current
  content hash, and its result is `fail` or `flaky`;
- **(c) recent**: it is younger than 7 days.

(a) and (b) are bounded by the number of walk keys (58 here). (c) is bounded by a week of
replays: measured, 2405 files in the last 7 days, about 420 MB at the average size plus
failure traces. A finer (c) (only the latest per walk within each session or run) was
measured at 1524 files and dropped: the bookkeeping it needs is what produced the r1
finding above, for a saving the person does not need (§8).

### 3.2 Ledger lines

A line is kept when **any** of these holds:

- it is younger than 30 days;
- it belongs to its walk key's **latest content hash** and is among that hash's last 30
  results (non-base lines; the latest hash is the hash of the key's latest non-base line;
  an edited walk's old hashes then age out with the 30 days, r1 finding 5);
- its evidence is kept (§3.1).

Then one check, so pruning never changes a quarantine in either direction (r1 finding 4:
dropping old lines can lose a release point and turn a walk quarantined): for each walk
key and hash, `ledger.quarantined` is computed on all lines and on the kept lines; where
the two differ, every line of that key and hash is kept. The check is of the quarantine as it
stands now: a walk edited back to an old hash whose lines were pruned starts from the
shorter history (implementation note; rare, accepted).

Lines are small (about 0.8 KB each). A paused pipeline run older than 30 days may lose its
own lines; its TEST then lists the features as not replayed on this tree, and replaying
them again is the agent's next step. That cost is accepted.

### 3.3 Pipeline run copies

The engine copies a run's evidence into its folder (`_copy_feature_evidence`), so the
run card keeps it after the app-data sweep. The copy is deleted **7 days after the run's
`finished_at`, once its status is terminal** (`lifecycle.TERMINAL`: completed, abandoned,
failed). An open run keeps its copy however old it is; a run whose `run.json` cannot be
read keeps it. `feature-checks.json` stays (it is small and holds the results);
`routers/pipelines.py` `_feature_checks` drops file paths that no longer exist and sets
`cleared: true` on the row, and the card shows "screenshots cleared" under the result.

### 3.4 Where the sweep runs, and the lock

At the two writers, never on a timer: evidence only grows when a replay is recorded, so a
sweep at write time is enough to bound it.

- `scripts/feature_map.py` `_record`: `ledger.sweep(brain, repo)` replaces the current
  `ledger.prune_evidence` call.
- `core/run_protocol/engine.py` `_record_feature_checks`: after copying this run's
  evidence, it sweeps the copies of the project's other terminal runs (§3.3).

Today `ledger.append` takes no lock (`ledger.py:65-80`), and replays from several sessions
run as separate processes. A rewrite would lose a line another process appends to the old
file. So both `append` and `sweep` take an exclusive lock on `<ledger dir>/ledger.lock`
with `utils/file_lock.flock_exclusive` (the lock `core/hive_records.py` already uses).
The sweep reads, decides and rewrites the ledger (temp file, atomic rename) while holding
it (r1 finding 2), and deletes the folders after releasing it, so a slow delete never holds
up another replay's append (a new line only ever names a new folder). A sweep that fails
is reported on stderr and never fails the replay it follows: the lines are recorded, and
the next write sweeps again. A ledger line is split on `\n` only (a JSON string may hold
U+2028 or NEL), and a line whose fields are not text is kept as it is.

If nobody replays for a month, a week's worth of files stays on disk. That is bounded, and
the next replay clears it. A scheduled job was considered and not built (§8).

### 3.5 Deletion safety

What is deleted is replay output that a replay recreates. The person chose the rule (owner
direction above), so no backup is taken: a backup would only move the growth somewhere
else. The sweep deletes only:

- the evidence folders **named by the lines whose evidence it drops** (`line.evidence`,
  a folder directly in the evidence root, symlinks not followed nor removed); a folder a
  kept line also names stays. A line whose evidence is dropped may itself stay (it is
  younger than 30 days): lines are never edited, so it still names its paths and a reader
  checks they exist (implementation note: §3.1's 7 days would otherwise be 30). It never
  lists the evidence folder to find what to delete by rule, because another process may
  have copied a folder whose line is not appended yet (r1 finding 8). An orphan folder (no
  line names it) is deleted only when it is older than 1 day, past any replay in flight;
- `artifacts/feature-checks/` under a run folder whose `run.json` reads terminal and
  finished more than 7 days ago (a symlinked run, `artifacts` or copy folder is skipped).

Nothing is deleted when the Brain, repo or evidence folder is a symlink or the evidence
root resolves outside `<app data>/feature_map`, and a Brain or repo name made of dots
never names a folder (implementation note: the orphan scan lists a folder, so its root
must be the ledger's own). An orphan is protected by its name wherever a line's path
points, so a line written before app data moved still keeps its folder.

A ledger line that cannot be parsed is kept as it is in the rewrite, never dropped.

## 4. Run evidence leaves the workspace's git

`Projects/*` is ignored except `Projects/SwarmAI/` (`_PRIVACY_GITIGNORE_RULES`). Every
install has that seeded Brain, and its pipeline runs keep their evidence copy inside it,
so the auto-commit adds every screenshot to git. A sweep (§3.3) deletes the working
files, but git keeps them forever.

- Add `Projects/*/.artifacts/runs/*/artifacts/feature-checks/` to `GITIGNORE_CONTENT`
  and to the existing-workspace append list in `verify_integrity`, appended once like the
  other rules there (`git check-ignore` confirms the rule matches).
- A one-time untrack, the same shape as `_untrack_projections`, with the pathspec
  `:(glob)Projects/*/.artifacts/runs/*/artifacts/feature-checks/**`. The form without `/**`
  matches nothing and still exits 0 (r1 finding 3, reproduced), so the marker is written
  only after `git ls-files` on that pathspec comes back empty; otherwise the untrack is
  tried again at the next start. `:(glob)` makes `*` stop at `/` as it does in the
  ignore rule (a plain pathspec `*` crosses `/`), so both name the same files. The
  untrack runs only while every tracked file under the pathspec is ignored
  (`git check-ignore --no-index`); without the rule the next auto-commit would add the
  files back, so no marker is written and it is tried again. Working files stay; the
  next auto-commit records the removal.
- History is not rewritten. Removing the 743 PNGs already in history (`git filter-repo`)
  is irreversible and changes every later commit id. It is the person's separate decision,
  so it is not part of this change.

## 5. Native review in the Canvas Changes tab

### 5.1 The ledger line says which session wrote it

`_record` adds `session`: the session key from `core.session_landings.attribution()`,
which is `app_session_id.session_key(SWARM_APP_SESSION_ID)`, a 12-hex hash, not the raw
id (r1 finding 7); `null` when the variable is absent or invalid.

The variable is not set for every session: a prewarmed unit's env is fixed at spawn, so it
is left unset there (`prompt_builder.with_app_session_id`), and `run_owner_gate` puts the
real id into the command only for a few modules (pipeline, `session_worktree`, Swarm Out,
`knowledge_withdraw`). So `scripts.feature_map` joins that list in `core/run_owner_gate.py`
(the `session_worktree` export shape: an `export` of the session's id before the command,
no ownership rule, never a deny) (r1 finding 6). A line still written with `session: null`
(a replay run by hand outside SwarmAI) is not shown in any session's tab.

### 5.2 What the tab reads

`core/feature_map/session_view.py` `for_session(session_id)` hashes the id with
`app_session_id.session_key` and returns a list in the shape `FeatureChecks` already takes
(`FeatureCheckRepo`: repo, rows, missing, blocking, changedExpectations, error):

- **rows**: for each ledger (Brain, repo), the latest non-base line per walk key with that
  session key, as `{feature, walk, project, result, preExisting: false, files, cleared}`
  plus two native facts: `commit` (short sha, 9 characters as the run card shows commits)
  and `dirty` (the replay ran with uncommitted changes). Only files that still exist inside
  the ledger's own evidence folder are listed (the engine's copy rule); a row whose files
  were swept says `cleared`. Rows are sorted by feature, walk and viewport.
- **missing**: the features the session's commits reached and that it did not replay
  since, read from the commit notice's state (`core/feature_map/notice.py` `_state`,
  keyed by the raw session id, through a new read-only accessor `pending(session_id, created_at=...)`,
  which returns them per repo root). A root is matched to a ledger by the checkout the
  session's lines ran in (symlinks resolved), else by the repo folder's name when only one
  ledger of all has that name; a reached repo the session did
  not replay in gets its own entry with no rows, but only when the session replayed
  somewhere (no replay at all: no section). The notice hooks and the Canvas API run in the
  same daemon process. The state is in-process, and its existence proves nothing (a replay
  after a restart creates it, and so does any command with the word "commit"), so it is
  known only for a session created after this process started (the `sessions` row's
  `created_at`, read by `session_changes`, against the process start plus a 2-second
  margin for the start time's whole-second rounding) whose state the notice never dropped
  (`notice.forget` runs on a TTL kill or a crash, not only on a restart). Otherwise the
  entry says so with `missingKnown: false` (the tab: "not all of its commits were watched
  (the app or this session restarted)") instead of an empty list that reads as "all
  replayed"; a session watched from its start that committed nothing has `missing: []`,
  known. `created_at` is naive local time (`core/session_manager`), so a time-zone change
  between a session's creation and a restart can still misjudge it; storing it in UTC is a
  separate change to the sessions store.
- `blocking: false` (native work is never blocked), `changedExpectations: []` (no run
  diff; the commit message lists them, as the Feature Map design §8 says).

`session_changes.read` adds it to the existing Changes payload as `featureChecks` (same
`canvas_changes` pool, same request); a read that fails is one entry whose `error` says
so, and the rest of Changes still comes back. When two Brains have a repo of the same
name, the entry's `repo` is `<brain> · <repo>`. The parsed ledgers are cached on each file's mtime
and size, as `session_changes` caches its other reads (r1 finding 9). The screenshots
are under `$HOME`, which `GET /workspace/file` already renders (`workspace_api.py`, the
home-only guard).

### 5.3 What the person sees

- `ChangesNav` gets a third section, **Feature checks**, under *Files changed* and
  *Landed*: one row per repo, with counts (✓ 29 ✗ 1 ~ 0, "2 not replayed").
- Selecting it, `ChangesDetail` renders `<FeatureChecks fc={...} />`: the component the
  run card uses, unchanged except for an optional `commit · uncommitted changes` text in
  the row's folder line and the `cleared` note. A screenshot opens in the Canvas as it
  does from the run card. The component moved from `PipelineRunCard.tsx` into its own
  module, `components/layout/FeatureChecks.tsx`, which `PipelineRunCard` re-exports: the
  run card loads with the Pipelines overlay's lazy chunk, while the Canvas loads at
  startup, and importing the run card would pull it into the startup chunk.
- When what was not replayed is not known (`missingKnown: false`), the nav row has a
  "not replayed: not known" chip and the detail a note above the block; an entry whose
  read failed says "not read" instead.
- Two of the block's lines are a run's, so the Canvas renders it with `native`: no
  "Blocking is off" line (no gate reads a session's checks), and a missing feature reads
  "reached by this session's commits, not replayed since" (a session has no final tree).
  The run card is unchanged. The detail header shows the counts; the Changes tab's badge
  is followed by "✗ N" when walks failed, since the section is the nav's last.
- A session with no replay shows no section (not an empty box).

The person reads the screenshots and judges; nothing in this view blocks or approves.

## 6. Video: not added

A trace on failure already holds a screenshot before and after every action, the DOM, the
network and the console, and `npx playwright show-trace` opens it. A video of a passing
walk adds about as much disk as a trace and answers no question the end screenshot does
not. `video` stays off; `trace` stays `retain-on-failure`.

## 7. Tests (written first) and invariants

| # | Invariant | Test |
|---|---|---|
| T1 | Evidence kept exactly per (a)(b)(c); a base line never makes a head line "not latest"; each rule removed turns one case red | `test_feature_map_ledger.py`: fixture with old and new lines, a run with a head fail followed by a base line, a flaky walk, a fixed failure |
| T2 | Sweep never changes `quarantined()` for any key and hash, either direction | the same file, on an old hash: `[F,F,F,P×5,F,F]` with the first two older than 30 days (dropping them would quarantine it), a long quarantine with steady fails (dropping the old flakes would release it), and `[F,F,F,F,P×5,F,F]` with the first four old (no change, so they are pruned) |
| T3 | An edited walk's old hashes age out; the latest hash keeps its last 30 | the same file |
| T4 | No line lost when a second **process** appends during a sweep; an unparsable line survives | `multiprocessing` writer racing `sweep` |
| T5 | The sweep deletes only folders named by dropped lines (and orphans older than 1 day); nothing outside the evidence root; no symlink followed | fixture with a fresh orphan folder, a symlink pointing out |
| T6 | Run copies: open run kept; unreadable `run.json` kept; terminal + 7 days deleted; json kept; API marks `cleared` | `test_feature_map_pipeline.py` (it holds the `routers/pipelines` `_feature_checks` tests too); the card's note in `PipelineRunCard.featureChecks.test.tsx` |
| T7 | `.gitignore` rule present on a fresh workspace, appended once on an old one; untrack **shrinks the index** and leaves working files; the marker is written only when the pathspec lists nothing | `test_swarm_workspace_manager` cases next to the projection-untrack ones |
| T8 | `_record` writes the hashed `session` key; absent → null; `run_owner_gate` exports the id for a `scripts.feature_map` command | `test_feature_map_cli.py`, `test_session_worktree_rewrite.py` (where the gate's export tests live) |
| T9 | Session view: latest non-base line per key for this session only; other sessions excluded; missing from notice state; "unknown after restart" with no state; cache refreshes on a new line | new `test_feature_map_session_view.py` |
| T10 | Changes tab: section only with replays; detail renders `FeatureChecks`; cleared note | `CanvasChanges` vitest |
| T11 | A Feature Map walk: a native session's replay shows in the Changes tab | a new walk, `canvas-feature-checks-w3nq` (no Canvas Changes feature existed, so it is its own feature): a replay cannot run inside a replay sandbox, so the walk writes the session's ledger line and screenshot into the sandbox's app data itself, as the CLI would, and checks the rest end to end |

Every test is checked by `scripts/mutation_check` (revert the rule, the test goes red).

## 8. Alternatives considered

| Alternative | Why not |
|---|---|
| Keep evidence until acceptance ends (the first proposal) | Native work has no clear "accepted" moment, and the last good screenshot is what a regression needs (owner: too aggressive) |
| Keep everything, for audit | Grows without limit; the uses in §2 do not need it |
| Keep the last 20 per walk (today) | Keeps superseded replays nobody opens and still drops a walk's last good screenshot once 20 later replays exist |
| Within 7 days, keep only the latest per walk in each session or run | Saves about 37% (1524 vs 2405 files a week), but needs owner bookkeeping, and that bookkeeping let a base replay push out a head failure before TEST copied it (r1 finding 1) |
| Dedup the same walk on the same commit | 37 of 2092 clean-tree lines; not worth the code |
| A scheduled sweep job | Growth only happens at write time; a job adds a schedule, a handler and a failure mode for nothing |
| A separate Feature Map page for native work | A second home for the same object; the Changes tab already is "what this session did" |
| Record video | §6 |

## 9. Execution plan

| Part | What | Files | Waits for | Review |
|---|---|---|---|---|
| A | Retention: the ledger lock, `ledger.sweep`, `_record` calls it and writes `session`, `run_owner_gate` exports the id for `scripts.feature_map`, the engine sweeps run copies, `_feature_checks` marks `cleared` | `core/feature_map/ledger.py`, `scripts/feature_map.py`, `core/run_owner_gate.py`, `core/run_protocol/engine.py`, `routers/pipelines.py`, `PipelineRunCard.tsx` (cleared note) | nothing | correctness, concurrency, security (deletion paths) |
| B | `.gitignore` rule + verified one-time untrack | `core/swarm_workspace_manager.py` | nothing | correctness |
| C | Session view + Changes tab section | `core/feature_map/session_view.py`, `core/feature_map/notice.py` (accessor), `core/session_changes.py`, `services/canvasSession.ts`, `CanvasChanges.tsx`, `FeatureChecks.tsx` (moved out of `PipelineRunCard.tsx`; optional row fields) | A's `session` field (C starts on a fixture ledger and lands after A); shares `PipelineRunCard.tsx` with A, so C rebases on A | ux, api-contract |

A and B share no file and start at the same time; C starts with them on a fixture and
lands after A. Each part carries its tests from §7. At the end, one final run of T1–T11
and the Feature Map replay of the features they reach.

Not in this change: rewriting SwarmWS history (§4), and the same review place for a
Swarm Out run's evidence.

## 10. Review r1 (zero-context, premise and code claims)

The code claims were confirmed at their lines. Ten findings, all folded in above: (1) a
base replay made the head failure "not latest" and its evidence was swept before TEST
copied it → base lines never count as latest, and (c) became a plain 7-day window; (2)
`append` has no lock → a shared `flock` for append and sweep; (3) the untrack pathspec
without `/**` is a silent no-op → `/**`, and the marker only after the index is verified
empty; (4) pruning can flip a quarantine on → the before/after check per key and hash; (5)
old hashes never aged out → last-30 only for the latest hash; (6) `SWARM_APP_SESSION_ID`
is unset for prewarmed units → `run_owner_gate` exports it for `scripts.feature_map`; (7)
the ledger's session is a hashed key → the view hashes the id; (8) a sweep that lists the
folder can delete an in-flight copy → delete only folders named by dropped lines; (9) the
Changes request re-parsed every ledger → mtime and size cache; (10) the per-owner window
was over-design → removed.
