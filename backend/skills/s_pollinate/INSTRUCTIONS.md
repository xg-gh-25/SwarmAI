# Pollinate: instructions

Pollinate owns content that is **revised again and again**: decks, posters, long images and
reports, and platform copy. You write the content and the HTML. The scripts decide whether a
version can ship: it renders, the craft checks pass, and the revise guard passes. Reviewers
only find problems; they never decide.

You manage only the two ends:

- **The front end is the brief.** Know who it is for, the one thesis, and the scope (cards/brief.md).
- **The back end is checks, review and delivery.** Cut a version, review it (at most 2
  rounds), and hand it over in a form the person can copy (cards/cut.md, cards/deliver.md).

The middle (how you write the HTML, how you lay out a slide) is your craft. The general design
rules are in one place, the **design canon**: `$SKILL_DIR/../s_frontend-design/data/design-judgment.md`
(the kinds of page, the four lines before the style, the swap test, the checks). Read it before
you lay out a new work. The kind page adds only what its format needs.

## 1. Route by intent

Read the request, then pick one path. Do not ask which path to use.

| The person wants | Path | Read |
|---|---|---|
| One poster or one post, made once ("做张海报", "write a tweet about X") | **Quick path** (below) | kinds/poster.md or kinds/copy.md |
| A deck, slides, an HTML deck, 演示文稿 | Work flow | cards/brief.md, kinds/deck.md |
| A long image (长图) or a report (报告, dashboard, scorecard) | Work flow | cards/brief.md, kinds/page.md |
| Several kinds from one message (a deck plus a 小红书 post) | Work flow, one work per kind | cards/brief.md, then each kind page |
| A change to something that exists ("改这份 deck", "revise this deck", "第 3 页字太小") | Revise loop | cards/revise.md |
| A video | Not Pollinate. If an installed skill makes videos (its description says so), hand the request to it; with none, say video is not available yet and offer a deck or poster | that skill's SKILL.md |
| Read or edit a .pptx file itself (fix a typo inside a .pptx) | Not Pollinate: use s_pptx | — |
| A Word or Excel file | Not Pollinate: use s_docx or s_xlsx | — |

A deck is always made in HTML. PPTX is an export of the HTML deck, never the source.
If the person gives a .pptx and asks for a new deck, take its text and images as content and
make an HTML deck; if they give a .pptx template, use it at export (kinds/deck.md § PPTX).

**Quick path (one poster or one post).** No brief and no questions. Decide the defaults
yourself and say them in the delivery paragraph. Then:

1. `work.py init --dir D --kind poster --title T --size 1080x1440` (for a post: `--kind copy`
   and no `--size`). The first time a poster is two works, `D-a` and `D-b` (kinds/poster.md):
   do each step for both.
2. Write `src/index.html` (poster; its four lines first) or `src/copy.md` (copy), following the kind page.
3. `work.py cut --dir D`. Fix what fails in `src/`, cut again, deliver (cards/deliver.md).

The quick path still makes a work, so the next "change the title" is a normal revise.

## 2. The work

**A work is any folder that holds a `work.json`.** It is registered where it is; it never
moves. The registry lives at `<workspace>/.pollinate/works.json` and stores only paths
(`<workspace>` is `$SWARM_WORKSPACE`, or `~/.swarm-ai/SwarmWS`).

```
<work>/
  work.json         kind, title, style, size, slide order (stable ids), current version, versions
  brief.md          the brief (cards/brief.md); not part of the source
  src/              the source: deck.html, or index.html (poster, page), or copy.md
                    plus shared.css and assets/
  .versions/v003/   a full copy of src/ for that version, with checks.json, guard.json, measure.json
  .versions/v003-try1/  a cut that failed: kept the same way, but it takes no version number
  .pollinate-draft/ while a revision is open: your copy of src/, the only place you edit (gitignored)
  out/              outputs of the current version only, written only by a passing cut (gitignored)
  review/           review evidence of the current version: contact sheet, full frames; also
                    render/ (render's preview with its measure.json and checks.json, until the
                    next render or a passing cut), failed-<id>/ (the last failed cut's outputs
                    with the checks.json, guard.json and measure.json it was judged by; a
                    passing cut keeps it, it stays until the next failed cut replaces it) and
                    closed-<time>/ (what close put back) (gitignored)
```

The `.versions/` snapshots (also each failed try's) are kept for good; what `review/` holds
is the rendered pictures, which any version can make again (`render --version`).

- **Where a new work goes.** Under the current project: `Projects/<P>/assets/<slug>/`.
  With no project: `Knowledge/Pollinate/<yyyy-mm-dd>-<slug>/`.
- **An existing deck or poster** (anywhere, also outside the workspace): register it in
  place with `work.py adopt`. Never copy it somewhere else first.
- **A work outside the workspace** works the same, but Canvas cannot open it: open the
  output in the browser instead. The delivery block is the same.
- **Slides have stable ids, not positions.** A deck slide is
  `<section data-slide-id="s-7f3a">` (4–8 lowercase hex digits, unique in the work, never
  reused). "Slide 3" is wrong after a merge or an insert, so the guard and the scope use
  ids. Show them to the person as "slide 3 (s-7f3a)". A poster or page is one unit with id
  `main`; files in `src/` other than the main source count as `_shared`.
- **A version is cut only when you hand it over** (render + checks + guard + delivery), not
  on every save. Old versions keep only their source (small); any old version can be
  rendered again. A cut that fails is kept as a try of the version it would have been
  (`v003-try1`, `v003-try2`): the person's version numbers stay v001, v002, v003 however
  many cuts failed on the way.
- **Never edit `work.json` by hand.** Only `work.py` writes it.

## 3. Commands

Run every command as `"$SWARM_BACKEND_BIN" py "$SKILL_DIR/scripts/work.py" <command> …`,
where `$SKILL_DIR` is this skill's base directory (shown when the skill loads).

| Command | What it does |
|---|---|
| `work.py init --dir D --kind K --title T [--style S] [--size 1920x1080]` | Creates the folder, `work.json` and an empty source file, and registers the work |
| `work.py adopt --dir D --kind K [--src <existing html>]` | Registers an existing work in place; adds missing slide ids; makes v001 (`by: user`). A deck with no `<section>` in its source whose script builds the slides (exports of slide tools, shadow DOM) is adopted as a static copy, below |
| `work.py open --dir D [--scope id,id] [--add N] [--remove id,id] [--note "…"] [--shared] [--mine]` | `--scope` names the slides whose content may change; leave it out when the revision only changes shared files (`--shared`), adds or removes slides. Absorbs hand edits first: if the files on disk differ from the current version, saves them as `vNNN-user` (`by: user`) and uses that as the base; records the open scope. Then copies the source into your draft (`.pollinate-draft/`; the file to edit is printed as `edit`). `--mine`: the edits on disk are yours (made before you opened); they stay in this revision, and open refuses if any falls outside the scope. An edit SwarmAI's write record says an agent made is kept out of the person's version the same way, without `--mine` (§5) |
| `work.py cut --dir D [--formats html,pdf,png,pptx] [--template T.pptx --keep-head N --base-index I --keep-tail M] [--pptx-pictures \| --pptx-editable] [--reference R] [--override id,id]` | Folds the person's edits to the source since open into your draft → render → measure → craft checks → guard (on your draft) → write a new version; updates `current`, writes the result into the source and removes the draft only if all pass; clears the open scope. A slide the person and you both changed is a conflict (exit 1, nothing written); `--override` only after the person chose your version. A source change an agent session wrote is not folded: `agent_writes`, put back (§5). A cut that fails is stored as `<version>-try<N>` and leaves out/ as it was. Before the first good version there is nothing to open: you write `src/`, and a failed first cut is fixed there and cut again |
| `work.py render --dir D [--formats …]` | A preview, no new version: renders into `review/render/` (never `out/`, which keeps the current version's outputs) and reports the same checks `cut` runs (`failed_checks`, and `guard` while a revision is open); exit 1 when they fail, as a cut of the same files would. While a revision is open it renders your draft. Refused (exit 2) when the source differs from the current version and no revision is open: open first |
| `work.py close --dir D` | Drops the open revision: the draft goes; what you put in `src/` for it (edits open kept as yours, `--mine`, and agent writes the record names) is put back as the base version has it (a copy goes to `review/closed-<time>/`); every edit the person made stays (`kept_person`). Open again to start over |
| `work.py list` | Prints the registry |

**A deck whose slides a script builds.** When the source has no `<section>` and has a
`<script>`, adopt opens the page once in the renderer's Chromium, takes the slides the script
built (from the page and its open shadow roots) and writes them as static sections, with
their computed styles, into `<name>.static.html` next to the original: that file is the
work's source from then on, the original stays untouched and is recorded as `origin` in
work.json. Pictures the slides use (also ones a script named in a string) are linked by
their path in the work, and render inlines them. Adopt renders the copy and compares it with
the page slide by slide (`normalised.slides[].diff` in its output); when a slide differs by
more than 0.2% of its pixels it refuses (exit 1, the slide named) and writes nothing. Tell the
person what it names: usually a font a script adds or a file outside the work.

`K` is `deck`, `poster`, `page` or `copy`. `adopt --kind video` registers a video project as soon as it has a `brief.md` or `storyboard.json` (title and size from its `storyboard.json`), so the overlay lists it in progress until its film (`out/*.mp4`) exists; open, cut and render refuse a video. Exit codes for every script: **0** passed,
**1** a check or the guard failed (read the message, fix, cut again), **2** usage or
environment error (fix the command or the setup; do not "fix" the content).

Fixed outputs in `out/`: `deck.html` (self-contained: CSS, images and fonts inlined, every
slide visible with JavaScript off), `deck.pdf`, `slides/NN-<id>.png` (NN from 01, in slide
order, 1× canvas size), `deck.pptx` (each slide's text editable over a text-free picture,
read from `text-layer/`; one picture per slide with `cut --pptx-pictures`, kinds/deck.md
§ PPTX export; cut names the fonts it uses that Office lacks in `pptx_fonts_office_lacks`,
for the delivery, cards/deliver.md); a poster gives `poster.png` (and `poster@<w>x<h>.png`); a page gives
`page.png`.

The renderer is the Chromium of SwarmAI's pinned browser runtime (the one Feature Map uses:
Node, Playwright and Chromium, installed into the app data folder on first use, one time)
with the viewport set to the work's `size`; no Python Playwright is involved. The first
time it meets a web font CSS link, it downloads the CSS and font files to
the font cache and rewrites them to local files; after that it blocks every network request
while rendering. The font cache is `$POLLINATE_FONT_CACHE` when that is set, else
`$SWARM_DATA_DIR/cache/fonts` (`~/.swarm-ai/cache/fonts` when `SWARM_DATA_DIR` is not set).
`deck.html` inlines only the font faces whose `unicode-range` covers a character the deck
uses (its source and the stylesheets and scripts it links), and each inlined font file is cut
to the glyphs the deck draws (fontTools, bundled with SwarmAI; the cuts are cached in the font
cache's `subsets/`): a 12-slide Chinese deck with Noto Sans SC and Noto Serif SC in four
weights is about 2.3 MB, not 11.7 MB, and draws the same pixels. Characters a script makes
up at run time (not written anywhere in the source) may draw in a fallback font. Without
fontTools the faces are inlined whole. The font files download several at a time and each is
kept as soon as it is complete, so a first render with many families (CJK needs hundreds of
files; a line on stderr says how many) that is stopped part way resumes on the next render;
an error names the file that failed. So keep a design system's font `<link>` in the source.
Run `work.py` with `"$SWARM_BACKEND_BIN" py`. If the runtime cannot be installed or its
Chromium does not start, `work.py` exits 2 and the error line says why (no network, missing
system libraries); tell the person that reason, never install a browser with sudo.

Other scripts: `craft_checks.py` and `export_pptx.py` are run by `cut` (a reference deck and
a .pptx template are `cut --reference` and `cut --template`, kinds/deck.md); `recommend_systems.py` (deck style gallery),
`brand_config.py` (brand signature), `p2_scan.py` and `geo_score.py` (copy checks).

## 4. The flow

**New work:** brief (cards/brief.md) → `init` → write the source (kind page) → `render` to
look (optional; it reports what `cut` would fail) → `cut` (cards/cut.md); a failed cut: fix
`src/`, cut again → review (§6) → deliver (cards/deliver.md).

**Revise loop** (every round after the first, cards/revise.md):

1. **Open with a declared scope.** Map the person's words to slide ids, then
   `work.py open --dir D --scope s-7f3a,s-91c0 [--add N] [--remove id] [--shared] --note "…"`.
   A look change across the deck (「整体字再大一点」, the footer on every slide) is the
   shared files (`--shared`), not every slide: the scope names only the slides whose own
   content changes, so the guard still checks all the others (cards/revise.md).
   This also saves the person's own hand edits as a `-user` version, so your work starts
   from their file, not from your memory of it.
2. **Edit only that scope, in your draft.** Edit the file `open` printed as `edit`
   (`D/.pollinate-draft/…`) and the files next to it; never the source in `src/`, which stays the
   person's while you work (they may keep editing it). While a revision is open, a path
   under `src/` in this skill means the same path in your draft. Do not touch other slides,
   not even to "tidy" them. If the same problem is on other slides ("check the other slides
   for the same issue"), put those slides in the scope too.
   If you already edited before opening, say so with `--mine`: those edits are yours, not
   the person's, and they must fit the scope. Never leave your own edit to be stored as
   the person's version. (SwarmAI records your Write, Edit and Bash writes in every
   registered work; `open` keeps the ones it sees out of the person's version by itself, §5.)
3. **Cut.** `work.py cut --dir D`. It folds the person's edits since `open` into your work
   (they are never yours to undo) and guards only your draft. A change you wrote straight
   into `src/` is not folded as theirs: cut names it in `agent_writes` and puts it back. If the guard fails, your draft
   changed something outside the scope: undo that change in your draft. Do not widen the
   scope to make the guard pass, unless the person asked for that change. If cut reports a
   **conflict**, the person changed a slide your draft changed too: show them both and ask
   which to keep (cards/cut.md); never overwrite theirs on your own.
4. **Drop it instead** (the person changed their mind, or you opened the wrong scope):
   `work.py close --dir D`. Your draft and your edits in `src/` go; the person's stay.

## 5. The guard (why the person's work is never lost)

On `open`, hand edits are saved first, and your draft is made. On `cut`, the person's edits
to the source since `open` are folded in (a slide only they changed keeps their version),
and each slide of your draft outside the scope is compared with the base version. A slide
your draft **modified, deleted or moved** is a violation, and the message names the slide,
the text block or the image. Deleting a slide in the scope is fine (declare it with
`--remove`). A change your draft makes to a `_shared` file (shared.css, assets/) is a
violation unless the revision was opened with `--shared` (a word in `--note` does not count). In a PPTX export, the
template slides (cover, base slides with a footer) also count as outside the scope. A slide
(or shared file, or the slide order) the person and your draft both changed, differently,
is a conflict: nothing is written until the person decides. A conflict is per slide, even
when the two edits touch different elements of it: there is no merge inside a slide
(elements carry no ids, so matching them across three versions is a guess, and a merged
slide would be one neither of you wrote). Slide numbers are made at render time (§6), so
an insert or a move never touches another slide's source.

With `--shared`, a shared file may change, and it changes how slides outside the scope
look although their source did not. `cut` compares each slide's picture (without its
generated slide numbers) with the base version's and lists those that look different in
`render_changed` (and a note in `guard.json`); name them in the delivery as changed by the
shared change. Their source is still guarded: a slide outside the scope whose source your
draft changed fails the cut, whatever `--shared` allows. So declare a look change as
`--shared` and the slides whose content changes, never as every slide (`open` notes it in
`scope_note` when the scope names every slide). Once the base version carries these pictures (every version cut from now
on), the comparison runs on every cut, so a slide that looks different because the deck
around it changed (a CSS rule that counts slides) is named too.

Who wrote a change in the source is decided by SwarmAI's write record, not by the bytes:
around every agent Write, Edit, MultiEdit, NotebookEdit and Bash call, SwarmAI compares the
content of the source of each work the call may touch and keeps each file it changed with its
content before and after, in `D/.pollinate-writes/`. A Write or an Edit touches the work its
file lies in. A Bash call touches every registered work (the registry, §2) and every other
work it runs in or names a path of (`D=/path` and `--dir D` included), so a write through a
shell variable, a script that finds the work through the registry, or a move is recorded
whether or not the command names the work. The record knows which works the session named,
ran in or met earlier in a call, whether or not a revision is open: a change there is the
agent's. A change in a registered work the session never met is recorded too, but a person's
save there while an unrelated call ran looks the same, so it is `unsure`: open and cut stop
and say so, and the agent asks the person instead of putting anything back or storing it as
theirs (nothing is asked once the person saved that file again, and such a change after a call
longer than 10 s is not recorded: a test run or a render, during which the person's saves are
the likelier writer). The person's own edits are no agent tool call and are never in it; run by hand or in
CI there is no record and nothing below applies. A source change the record says an agent
made during the revision is **not** the person's: cut leaves it out of `folded`, lists it in
`agent_writes` (slide, session, tool, time), and a passing cut puts it back in the source as
it was before that write (what the agent wrote is kept in `.versions/<id>/agent-writes/`). If
that slide is in your scope and your draft does not have the change, cut stops (exit 1): make
the change in your draft. If cut says an agent write cannot be told apart from the person's
(too large to record, its call waited or ran longer than 10 s, or it is the unsure kind
above), show the person and do what they say. A slide the person changed after the agent
wrote it is theirs. At `open`, an edit the record says an agent made since the current
version stays in the revision as the agent's (like `--mine`), and open refuses it outside the
scope. A save the person makes while an agent Bash call on the same work runs counts as that
call's: a change to a file the command does not name is `unsure` once the call ran longer
than a second (a render, a test run), and then cut asks instead of putting it back. Write and
Edit compare only the file they name. Not seen: a write that lands after the call returned (a
command left running in the background), a tool other than these five (an MCP file writer), a
work that is not registered and the call does not reach, more than four works one command
names, more than 16 works the session met, more than 64 registered works (the least recently
updated beyond them) or 1024 files of theirs in one call, more than 256 files in a source, the files the hook did not reach within
its one-second budget (and then any new file in that call); such a change counts as the
person's.

The guard answers the complaints that made it: "you reverted my change", "you deleted my
two slides", "the portraits are gone", "you overwrote what I just fixed".

## 6. Craft checks and review

`cut` measures the rendered pages and runs the craft checks. Each check came from a real
complaint:

| Check | What it measures | The complaint |
|---|---|---|
| `font_floor` | the smallest body text is at least a ratio of the canvas size | "the text is too small" |
| `fill` | what a reader sees: texts, pictures, graphics (a box with nothing in it: a colour block, a bar) and rule lines. How much of the safe area they cover, the largest empty rectangle between them (at most 30 %: a slide whose bottom third is bare fails), and inside each card (a box with a background, border or shadow that holds text or pictures) the largest empty band (at most 40 % of the card's height); a card's own empty inside is empty space, and the finding names the card | "too empty", "cramped", a half-empty slide, half-empty cards |
| `align` | left and top edges of sibling blocks line up | "not aligned" |
| `nowrap` | a text marked one-line (`data-nowrap`, `white-space: nowrap`) and a subtitle the markup names (`data-role="subtitle"`, a `subtitle`/`subhead` class) render as one line, on every slide; a title may wrap to two balanced lines (the shorter at least a third of the longer) | "the subtitle must not wrap; check the other slides too" |
| `density` | words per slide stay under a limit for the canvas | "too much text" |
| `overflow`, `overlap`, `safe_area` | text leaves its box, elements collide, content leaves the safe area | earlier poster checks |
| `reference` | distance from a reference deck's type scale, margins and colors | "match the style of our earlier deck" |
| `image` | every image loaded | a missing picture |
| `brand` | posters only: each element the person's brand signature sets is on the poster: the watermark and the link text in the visible text, the QR image (by its bytes) loaded and visible | the old poster brand checks |

Mark a title that must be one line with `data-nowrap` (or `white-space: nowrap`); a title
left unmarked may take a second line when the lines are balanced (`text-wrap: balance`).
Name subtitles in the markup (`data-role="subtitle"` or a `subtitle` class): a short text
the checks only guess is a subtitle (right after a title, not in a list or a column) is not
held to one line. Set `data-role` (title, subtitle, body, label, caption) where the guess
from tags and classes would be wrong. Fix a failed check at its cause, on every slide with
the same cause, in one pass.

**Slide numbers are made at render time, never written into a slide.** Put an empty element
where the number goes: `<span data-slide-number="2"></span> / <span data-slide-total="2"></span>`.
In every output the renderer writes the slide's position (1-based, among the deck's
top-level `<section>`s, in order) into `data-slide-number` and the number of slides into
`data-slide-total`; the attribute's value is the least number of digits ("2" gives 02;
empty, no padding). The element's content is replaced, so give it no child elements. A
design system that shows "02 / 10" uses these markers; a number typed into a slide
changes every slide when one is inserted.

**Review: at most 2 rounds after each version.** Round 1 looks for defects. Round 2 is an
optional craft round: at most 3 changes on at most 3 slides. Then stop and deliver what is
left as "still open".

Reviewers are the content experts in the product's expert catalog (see s_expert-review's
CATALOG.md). Spawn only the ones the version needs, in parallel, with the Agent tool,
`subagent_type: "pipeline-expert"`, and a prompt whose first line is `EXPERT-ID: <id>`:

| Expert | Use it when | Give it |
|---|---|---|
| `content-accuracy` | the content states facts, numbers, names or claims | the source text, the sources and project knowledge it may look up; an approximate number must not become an exact one |
| `content-visual` | anything was rendered | `review/` contact sheet and frames, `measure.json`, the kind page; it judges against the design canon and the checks above |
| `content-copy` | there is text for an audience or a platform | the copy, the audience, the platforms |

Name the expert's prompt file by the path in the catalog. Treat each finding as a lead:
check it against the work, group the real ones by cause, fix them in one pass, and cut again.
A reviewer never blocks delivery; only `cut` failing does. If a high finding is still open
after round 2, deliver and say so plainly.

## 7. Delivery

Full template: cards/deliver.md. In short:

1. **Canvas opens the current version** (`ui_action` command `open-canvas-file` with the
   workspace-relative path of `out/deck.html`, `out/poster.png` or `out/page.png`). For a
   work outside the workspace, or with no Canvas, open it in the browser or give the path.
2. **One copy-ready chat block:** one line per output (file, version, size); each
   platform's copy text, ready to paste; thumbnails inline as images.
3. **One paragraph:** the thesis; what you decided for the person; what review found and
   what you fixed; what is left; which slides this version changed (by number and id).

Never publish, post or send. Publishing is always the person's click.

## 8. Rules that stay

- **The confirmed formats are the scope.** Make what the person asked for, and only that.
  You may suggest one more format in the delivery paragraph; you do not make it unless
  they say yes. Only the person removes or adds a format.
- **Ask at most once.** At the start, one message with only the questions whose answer you
  cannot decide (cards/brief.md). Everything else you decide and disclose.
- **Brand is data.** The default brand is neutral: a plain style and no logo.
  `"$SWARM_BACKEND_BIN" py "$SKILL_DIR/scripts/brand_config.py"` prints the effective brand
  (the shipped `brand/identity.yaml` with the user's `~/.swarm-ai/pollinate-brand.yaml` on
  top; `POLLINATE_BRAND_FILE` points at another file). `--signature` prints only the
  signature: watermark, link, link text, QR images (`dark_on_light`, `light_on_dark`) and
  footer. A poster carries each configured element; an unset element is not drawn. On a
  poster `cut` checks the watermark, the link text and the QR (the `brand` check, § 6); no
  brand file, or one that sets no signature, means no check. The footer lines and the QR
  size are not measured; look at them yourself. For a poster that should not carry the
  brand (made for someone else, say), put `"craft": {"levels": {"brand": "warn"}}` in its
  `work.json`. A deck or page carries the signature only when it is the person's own public
  content (a social post, a public talk); a deck for work, a customer or another team does
  not, and `cut` does not check it there. Use the configured colors
  and fonts exactly.
- **Content principles** (`brand/content_principles.md`) apply to anything public: value,
  not output counts (no lines of code, commits or "N days" as the claim); what is true, not
  "what I built" (`p2_scan.py` finds hero framing); one thesis; effects over mechanisms;
  English only where it is stronger than Chinese; each piece stands alone; no internal
  terms in the body.
- **No AI openers.** `geo_score.py <file.md> --json` flags generic AI openers ("In today's
  rapidly evolving…") and unsupported superlatives in English text. For Chinese text, read
  the opening line yourself against the same idea: no empty scene-setting, start with the
  point.
- **Platform defaults follow the person's language.** English: X and LinkedIn. Chinese:
  小红书, 朋友圈 and 公众号. A platform the person names wins.
- **Every check is a script, not your opinion.** If you think a check is wrong for this
  work, say so in the delivery paragraph; do not edit the check or skip `cut`.

## 9. Files

| Path | What it is |
|---|---|
| `cards/brief.md`, `cut.md`, `revise.md`, `deliver.md` | the four steps, short |
| `kinds/deck.md`, `poster.md`, `page.md`, `copy.md` | how to make each kind |
| `templates/html-deck/` | 34 deck design systems (`systems/<id>/design.md`) and the shared deck stage (`shared/`) |
| `templates/html-report/` | report, scorecard and comparison page templates |
| `brand/` | identity, poster design system, directions D1–D5, content principles, tone guide |
| `references/platform-adaptive.md` | sizes and limits per platform |
