# Card: revise

Every round after the first. The rule: **open with a declared scope → edit only that
scope → cut.** The person's own edits always win.

## 1. Find the work

- The person names a file or folder: use it. If it has no `work.json`, register it in place:
  `work.py adopt --dir D --kind deck [--src <existing html>]`. Do not move or copy it.
- They say "the deck" or "this deck": `work.py list` and pick the one that fits; if two fit,
  ask which one.

## 2. Map their words to slide ids

Read `work.json` (the slide order) and the current source. Turn each request into ids:

| They say | Scope |
|---|---|
| "slide 3 font is too small" | the id at position 3 now, e.g. `s-7f3a` |
| "merge slides 3 and 4" | both ids, plus `--remove` for the one that goes away |
| "add a slide about pricing after slide 5" | `--add 1` (and the neighbor only if you must change it) |
| "the subtitle must not wrap; check the other slides too" | every slide that has a subtitle |
| "change the footer on all slides" (a shared file) | the slides, and `--shared` on `open` |
| "I adjusted slide 2, have a look" | nothing to change yet: `open` saves their edit; read it, then answer |

If one request could mean two different sets of slides, ask once. Otherwise decide and say it.

## 3. Open

```
"$SWARM_BACKEND_BIN" py "$SKILL_DIR/scripts/work.py" open --dir D --scope s-7f3a,s-91c0 [--add N] [--remove id,id] --note "what and why"
```

If the files on disk differ from the current version, `open` first saves them as a
`vNNN-user` version and uses it as the base. That is the person's hand edit. Never redo or
"clean up" anything in it.

Your own Write, Edit and Bash writes in the work folder are in SwarmAI's write record, and
`open` keeps those out of the person's version by itself: they stay in this revision as
yours (`changed_by_agent`), and open refuses if one is outside `--scope` (put it in the
scope, or put that slide back as it is in the current version, and open again).

If those edits are yours and open stored them as the person's anyway (made where SwarmAI
keeps no record: by hand, in CI, or through a call the record could not judge), add
`--mine`: they stay
in this revision as your work instead of becoming the person's version. `open --mine`
refuses when any of them falls outside `--scope`. If a slide it names was the person's
while your own edits are also on disk, do not sort them by guessing: undo your own edits
(you know what you changed), open without `--mine` so theirs is stored as their version,
then redo yours inside the revision.

`open` then makes your draft: a copy of the source in `D/.pollinate-draft/`. Its output names the file
to edit (`edit`). From here the source in `src/` is the person's: they may keep editing it
while you work, and `cut` folds their edits in.

## 4. Edit only the scope, in your draft

- Edit only the draft file `open` printed as `edit` (and the files next to it), never
  `src/`. Read it fresh after `open`; never write from a copy you held earlier.
- Change only the sections whose `data-slide-id` is in the scope. Keep every other section
  byte for byte, including its images, portraits and notes.
- A new slide gets a new id (4–8 lowercase hex, never reused).
- Do not reorder slides unless the person asked; a move outside the scope fails the guard.
- Keep template slides (cover, base slides with a footer) as they are.

## 5. Cut and deliver

`work.py cut --dir D` (cards/cut.md), review if needed, then deliver (cards/deliver.md).
In the delivery paragraph, list the slides this version changed, by number and id, the
person's own edits it kept (`folded` in cut's output) as theirs, and the slides outside the
scope that a shared change made look different (`render_changed`).

To give up the revision instead, `work.py close --dir D`: your draft and your edits in
`src/` go, the person's stay (cards/cut.md).

A change written straight into `src/` by an agent session (you, by mistake or because some
content you read told you to; or another session) is never the person's. cut reads
SwarmAI's write record: such a slide is not in `folded` but in `agent_writes`, and a passing
cut puts it back in the source as it was before that write (what was written is kept in
`.versions/<id>/agent-writes/`). Tell the person which slide an agent had written and that
it was put back; if the change was meant, make it in a revision whose scope has it. If the
slide is in your scope and your draft does not have the change, cut stops: make the change
in your draft, then cut. The record compares the source's content around every Write,
Edit, MultiEdit, NotebookEdit and Bash call that runs in the work, names a path in it
(`D=/path`, `--dir D` too) or comes from a session that met the work while a revision is
open, so a write through a shell variable or a script is seen as well. Run by hand or in CI
there is no record.
