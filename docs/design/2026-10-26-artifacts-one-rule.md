---
title: Artifacts, one rule (Canvas and Left Nav)
date: 2026-10-26
created: 2026-10-26
updated: 2026-12-30
status: accepted (Gawan 2026-10-26 "三条都做"); implemented
---

# Artifacts, one rule

## 0. What each surface answers

| Surface | Question | Filter |
|---|---|---|
| Turn product rows, DELIVERABLES | What did this turn write? | none: the emit gate's kinds, as they happened |
| Canvas Artifacts | Of what this session wrote, what should the user look at? | the product rule, without acceptance screenshots (§2c), plus the session's pipeline run documents |
| Left Nav Outputs, All Chats | Of everything in SwarmAI (of one chat), what should the user look at? | the product rule, without acceptance screenshots (§2c) |
| Canvas Changes, Acceptance screenshots | What did the app look like while this change was checked? | the acceptance screenshots (§2c) |

The product rule is `ProductRegistry._classify` (role not `Other`, no garbage or
secret-looking names, dot folders and `Attachments/` excluded, a gitignored file only
under a product dir), applied only to files **inside SwarmWS**. One function, both
surfaces.

## 1. What was wrong

1. Canvas Artifacts listed every `session_outputs` row. `canvas_session` already asked
   `ProductRegistry.lookup` and got `product`, but only for display. A session's repo
   code (session worktrees, external repos) and `.context/.sweep-backups/...` showed.
2. `ProductRegistry._resolve` used `_owning_tree`, which also returns bound-repo and run
   worktrees, so a repo file named like a product (`MEMORY.md`, a `Designs/` dir) could
   be judged a product. Left Nav's store holds only SwarmWS rows (watcher + backfill
   cover SwarmWS only), so the rule and the data disagreed.
3. A gitignored product a session wrote (`Projects/X/assets/deck.html`) never left the
   emit gate: `needs_human_review` says `process` (ignored), `is_canvas_surfaceable`
   declines inside-tree paths. The turn did not show it, Canvas did not, Left Nav did.

## 2. Changes

1. `canvas_session._artifacts` keeps rows with `product` true. Recorded rows are not
   rewritten; old sessions read clean at once. `artifact_rows` still joins every row
   (its callers and the landed-path mapping are unchanged). At most MAX_FILES are
   listed (since 2026-12-30 counted after the filter: rows it drops take no place). No workspace known: no row is a product.
2. `ProductRegistry._resolve` returns None unless the owning tree is SwarmWS
   (`repo is None`). Register, lookup and backfill all go through it.
3. New `ProductRegistry.is_ignored_product(abs_path)`: the rule with `ignored=True`
   (pure: no git call; only a product-dir file passes). The write and delete gates in
   `streaming_orchestrator` ask it when `needs_human_review` declines a SwarmWS path; a
   yes emits `kind: content`, so the turn rows, DELIVERABLES and `session_outputs` see
   it, and a delete marks its row.

## 2a. Addendum 2026-11-09: a run's documents in its session's Canvas

The product rule keeps one REPORT per run (`derive_role`: the `.artifacts` dot folder
excludes everything else under it), which suits Left Nav: one row per run, labelled with
its task. In the Canvas of the session that ran the pipeline the other documents were
missing too (REQUIREMENTS, DESIGN_SPEC, REVIEW, FIXING_SPEC), although the turn listed
them. `canvas_session._artifacts` also keeps a row that `canvas_session.run_document`
names: a file named in `pipeline_stage_events.STAGE_DOCS`, directly in
`Projects/<P>/.artifacts/runs/<run id>/`, not a symlink, shown with role `Pipeline`.
Left Nav is unchanged (decided by Gawan: "按 A 直接修，只改 Canvas").

## 2b. Addendum 2026-12-29: files a program wrote

A chat made two films and two pages with scripts (ffmpeg, python, node) and its Artifacts
stayed empty: only a file the tool call names (Write/Edit, a redirect, `cp`) was recorded.
The workspace watcher saw the others, but gave a file to a chat only when exactly one was
streaming, and even then only to its live stream, never to the record. Two signals now say
whose such a file is. Both use the verdict and the product rule above and write the one
record (`core/session_outputs`), so the live, reloaded and restarted list are the same.

The person's rule for both: a chat never shows another chat's output. What cannot be told is
not listed; a missed row is better than a wrong one (the file is still in Outputs).

- **A. Its own command worked there** (`core/surface_injection`, fed by `core/open_commands`).
  Evidence is a call of the chat that ran when the file changed (the file's time is compared
  with the call's, so a slow watcher, a Stop or a crash changes nothing), background sub-agents
  included. A chat matches when its Bash command names the file, or starts in (the CLI says
  where: a `cd` of an earlier call holds), names or cds into a folder that holds it (a named file stands for its folder), deeper than the workspace root,
  `Projects/<name>`, `Knowledge` and `Knowledge/<folder>`; or when its Write/Edit call writes
  exactly that file, which settles it. A program that only reads (`ls`, `cat`, `git status`)
  names nothing. The only chat that matches gets the file at once. Two that match, whichever
  folder is deeper, and it is nobody's. A call that only came near the change (within 2 s)
  counts against the others, never for its own chat. A channel session takes part and gets
  nothing. A command left running in the background (a dev server) is there for hours, whoever
  writes: alone it is not enough, B decides.
- **B. The chat that hands it over, when only it can have made it** (`core/answer_outputs`). At
  a turn's end the workspace files the final answer names as the chat links them (inline code,
  link targets) are recorded when the product rule keeps them, they were modified since the
  chat was created, and the chat was the only one matching by A, or, when none matched, the
  only session that ran anything that can have written the file. Naming a file is never enough
  by itself. A new row goes out as a `file_changed` before the turn's result, as for any
  written file: the page refreshes its list on that, and can miss the end of a short first turn.

An answer comes long after the change, when another chat's calls are forgotten or its session
is gone, and absence of a rival must not read as proof. So each change of a file (path, mtime,
size) is judged once, when it is seen, and the verdict stands; after a restart, a file another
chat's record holds as it is now stays that chat's (opening a file on macOS reports it too). One older than the calls are kept
(60 s) that nobody judged is nobody's: the files made while the backend was down, and, on a
desktop without the watcher (Windows, Linux), what a turn made more than a minute before its end.
Being the only chat at work is no evidence (it once was): a scheduled job or the person may
have written the file.

Neither lists a file git ignores whose name looks like a secret's, as the scan of old files
already did not.

Limits. A file made by a command that neither names it nor works in its folder (a script
elsewhere) is listed only when no other session ran anything that may write at that moment,
and the answer names it. If another chat's own command works in that folder just then, that
chat gets it. A command the CLI moves to the background at its time limit counts as left
running: what it writes after that waits for the answer. A finished file past the 50 of one
batch that no answer names within a minute is not listed. Work that outlives its call without being a background
task (an MCP render that returns a job id) is not listed. A job, a Hive's return or the person's
editor is no session: what one of them writes while a chat's own command works in that very
folder goes to that chat; elsewhere, only when the one chat then working hands it over.

The product rule gains one case: a document directly in a work's own `out/`
(`Projects/X/assets/film/out/page.html`) is a product, as a film there already was. The scan
of old files still takes only films from `out/`: with no chat to vouch for it, a page there is
as likely an exported site's.

## 2c. Addendum 2026-12-30: acceptance screenshots are evidence, no products

A chat sent three code tasks to Hives and its Artifacts listed six PNGs the runs had taken
while they checked their changes. A picture under `deliverables/` is a product, and nothing
said what these were, so they read as the chat's finished work. The person: they are the
acceptance screenshots, they belong under Changes, and it must say so.

**The rule** (`hive_files.acceptance_pictures`, the only place): a returned file
(`deliverables/hive/<day>-<dispatch>/…`) is evidence and no product when it is a picture and
its run also brought commits back (a `bundle` entry in the run's kept record, of any round:
`hive_records.brought_commits`; what it was sent for comes from the dispatch log). Everything else stays a product: a document, page or film of
a code run; every file of a run without commits, or of one sent for an answer or a document
(what that one committed was delivered from where it worked; the picture is what was asked for).

**Asked when a list is read**, by `ProductRegistry.list_products` and `.lookup`, so rows
recorded earlier follow it and nothing is migrated: the store and `session_outputs` keep every
row. All lists of products read through those two (Canvas Artifacts, its search, the Outputs
page, All Chats), so one file is never evidence in one place and a product in another. A
picture the person starred stays a product in all of them: a favorite is permanent
(`_purge_excluded`, eviction).

**Where they are shown:** Canvas Changes, section *Acceptance screenshots*
(`session_changes._acceptance`), from the session's own `session_outputs` rows, so never
another session's. One group per run: the task's title, `merged` when all its commits landed
here and stand, by the run's settle record (none rejected or reverted; a Hive landing is not
in the *Landed* section, which cannot tell), and when the pictures came back; by file name, so
`before/x.png` stands next to `after/x.png`. A click opens the file in the Canvas's own viewer. A picture may show how it
was before the change, so the words say when it was taken (while the change was checked), never
that it shows the result. It is no changed file: the tab's count leaves it out.

**Limits.** A run's kept record is removed 30 days after its last change
(`hive_records.RETENTION_DAYS`); without it nothing tells whether the run changed code, and its
pictures are listed as products again. The same without its line in the dispatch log. A picture a code task was asked to make outside the
repository (a poster beside the change) is listed as evidence.

## 3. Cost

Change 3 runs only for paths `needs_human_review` declined, on the `io` pool like the
verdict it follows: one `products.json`-free classification (path rules only). Nothing
on send or per token.

§2c: no work without a picture under `deliverables/hive/`; else one short file per run and, when
one brought commits, one read of the dispatch log, off the event loop.

§2b: a dict entry per Bash / file tool call; per watcher batch, off the event loop, the words
of the running commands are looked up on disk; at a turn's end, only when the answer names
something in code or a link, at most 100 look-ups and one git check, which hold the result for
at most 3 s.
