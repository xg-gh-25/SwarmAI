---
title: Artifacts, one rule (Canvas and Left Nav)
date: 2026-10-26
created: 2026-10-26
updated: 2026-12-29
status: accepted (Gawan 2026-10-26 "三条都做"); implemented
---

# Artifacts, one rule

## 0. What each surface answers

| Surface | Question | Filter |
|---|---|---|
| Turn product rows, DELIVERABLES | What did this turn write? | none: the emit gate's kinds, as they happened |
| Canvas Artifacts | Of what this session wrote, what should the user look at? | the product rule, plus the session's pipeline run documents |
| Left Nav Artifacts | Of everything in SwarmAI, what should the user look at? | the product rule |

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
   (its callers and the landed-path mapping are unchanged). Rows past MAX_FILES are left
   off before the filter, as before. No workspace known: no row is a product.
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

- **A. The folder a command works in** (`core/surface_injection`, fed by
  `core/open_commands`). Candidates: the chats with a call of their own that ran when the file
  changed (its time is compared with the call's, so a slow watcher, a Stop or a crash changes
  nothing), background sub-agents and background commands included. A chat matches when its
  Bash command names or cds into a folder that holds the file (a named file stands for its
  folder), deeper than the workspace root, `Projects/<name>`, `Knowledge` and
  `Knowledge/<folder>`; or when its Write/Edit call writes exactly that file, so a file
  another chat writes with its own tool never goes to the one whose command works around it.
  A program that only reads (`ls`, `cat`, `git status`) names nothing: looking into a folder
  is no claim. The most specific match gets it, a tie nobody, a channel session's file no chat;
  a call that only came near the change (within 2 s) can make it nobody's, never win it.
  When no chat matches, the single streaming chat still gets it, but only when no other
  session ran something that may have written it: that row is kept now, where it used to be a
  live hint.
- **B. The files an answer hands over** (`core/answer_outputs`). At a turn's end the workspace
  files the final answer names as the chat links them (inline code, link targets) are recorded
  when the product rule keeps them, they were modified since the chat was created, and the
  change is not another chat's (its record holds it, or its command alone worked there when
  the file changed). A row an answer made, or one won over another chat that worked there too,
  is marked `unproven` and never keeps the other chat from listing the file by its answer.
  A new row goes out as a `file_changed` before the turn's result, as for any written file: the
  page refreshes its list on that, and can miss the end of a short first turn.

Neither lists a file git ignores whose name looks like a secret's, as the scan of old files
already did not.

Limits. A command that relies on a `cd` of an earlier call names no folder: its file goes to
nobody while other chats work, until the answer names it; and to another chat whose own program
works in that folder at that moment. A command left running in one chat (a dev server) keeps
the single-chat rule from giving another chat a file no folder tells the owner of. A file two
chats had the same claim to goes to whichever answer names it, also when that answer only
mentions it.

The product rule gains one case: a document directly in a work's own `out/`
(`Projects/X/assets/film/out/page.html`) is a product, as a film there already was. The scan
of old files still takes only films from `out/`: with no chat to vouch for it, a page there is
as likely an exported site's.

## 3. Cost

Change 3 runs only for paths `needs_human_review` declined, on the `io` pool like the
verdict it follows: one `products.json`-free classification (path rules only). Nothing
on send or per token.

§2b: a dict entry per Bash / file tool call; per watcher batch, off the event loop, the words
of the running commands are looked up on disk; at a turn's end, only when the answer names
something in code or a link, at most 100 look-ups and one git check, which hold the result for
at most 3 s.
