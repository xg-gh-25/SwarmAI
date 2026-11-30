# Card: cut a version

A version is what you hand over. Cut one when you are ready to show the person, not after
every edit. While a revision is open (or before the first version), `work.py render --dir D`
gives you outputs to look at without making a version. With no revision open, render
refuses a source that differs from the current version: open first (`--mine` if you made
the edits).

## Run it

```
"$SWARM_BACKEND_BIN" py "$SKILL_DIR/scripts/work.py" cut --dir D [--formats html,pdf,png,pptx]
```

`cut` does, in order: fold the person's edits to the source since `open` into your draft →
render → measure → craft checks → guard (on your draft) → write the new version. `current`
moves to the new version, the result is written into the source and the draft is removed
only when all of them pass. The open scope is cleared.
Leave out `--formats` to get the kind's usual outputs; ask for `pptx` only when the person
wants a PPTX. The PPTX has every slide's text as editable text over a picture of the rest
(kinds/deck.md § PPTX export); `--pptx-pictures` makes it one picture per slide instead,
and later cuts keep that choice until `--pptx-editable`.

## Read the result

| Exit | Meaning | What you do |
|---|---|---|
| 0 | The version is cut | review it (INSTRUCTIONS.md § 6), then deliver (cards/deliver.md) |
| 1 | A craft check or the guard failed | read `.versions/<id>/checks.json` and `guard.json`; fix in your draft; cut again |
| 1, `status: conflict` | The person changed a slide (or shared file, or the slide order) your draft changed too | ask the person (below); no version was made |
| 2 | Usage or environment error | fix the command or install what is missing; the content is not the problem |

**A craft check failed.** Each finding names the slide, the check and where. Group the
findings by cause (one too-small caption style on six slides is one cause), fix each cause
once, on every slide it touches, and cut again. A fix outside the open scope needs the
slide in the scope: open again with it, or ask if the person did not want that slide
touched.

**The guard failed.** Your draft changed a slide, a shared file or the slide order outside
the scope. Undo that change in your draft. Do not widen the scope only to make the guard
pass. The guard looks only at your draft: the person's edits to the source are never a
violation, so there is never a reason to undo them.

**A conflict.** The person edited, in the source, a slide your draft also changed (each
`conflicts` entry names it). Show them both, theirs in the source and yours in the draft,
and ask which to keep. Theirs: copy their slide into your draft, then cut. Yours, or a mix
they agreed to: put it in your draft and `cut --override <ids>`; the version records
`overrode`. Never use `--override` without their answer. A conflict on `order` whose detail
says the order cannot be merged into the deck's frame: make the person's slide move in your
draft too, then cut.

**It fails again and again.** After three cuts that fail on the same check, stop. Deliver
the best passing version (or none), name the check and why it still fails, and ask the
person one clear question.

## Look at it yourself

Before review, open `review/` (contact sheet first, then single frames for the slides you
changed) and look once at each image. Check what no script measures: does each slide say
one thing, does the deck tell the thesis, does it look like the chosen design system.
Read a PNG only to judge it; to show it to the person, link it in the chat instead.
