# Kind: deck

A deck is always HTML: one file, one `<section>` per slide, on a fixed 1920×1080 stage that
scales to any screen. `cut` turns it into a self-contained `deck.html`, a `deck.pdf`, one PNG
per slide, and on request a `deck.pptx`.

```
"$SWARM_BACKEND_BIN" py "$SKILL_DIR/scripts/work.py" init --dir D --kind deck --title T --style <system id> --size 1920x1080
```

## Pick the idea and its design system

The person chooses between **three ideas**, not three skins. Each idea says in one sentence how
this deck makes its point and how its slides are organised (the answer first, then the evidence;
one comparison carried through; a route in stages; one day, hour by hour). The three differ in
that structure: the same slides in the same order with other colours are one idea. Each comes
with the one design system that suits it and that system's picture. The pick is part of the
brief's one question (cards/brief.md, INSTRUCTIONS.md § 8 "Ask at most once"), never a second
round.

`templates/html-deck/systems/` holds 34 design systems. Each `systems/<id>/design.md` has the
system's Theme CSS (its palette, font stacks and type scale as CSS variables, plus a few
signature classes), its font links (§ Loading) and the design itself in prose: palette, type
roles, layouts, do's and don'ts. It has no ready-made slides; you write those.

1. Write the three ideas: one sentence each, and the order of the slides in one line.
2. Map the brief to the recommender's values and run it (`--lang zh` when the brief is
   Chinese: the thumbnails then carry a line of Chinese in each system's own Chinese face):
   ```
   "$SWARM_BACKEND_BIN" py "$SKILL_DIR/scripts/recommend_systems.py" --audience <a> --outcome <o> --context <c> --tone <t> --top 3 --offset 0 [--lang zh] --json
   ```
   - audience: `leadership`, `customer`, `team`, `developer_community`, `social_followers`
   - outcome: `awareness`, `alignment`, `action`, `data_decision`, `education`
   - context: `meeting`, `email`, `social_media`, `search_learn`, `commute`, `analysis`
   - tone: `serious`, `professional`, `playful`, `bold`, `elegant`, `technical`, `warm`,
     `dramatic`, `quiet`, `creative`
3. Give each idea the result that suits it, one system per idea. When none of the three suits
   an idea, look at the next batch (`--offset 3`).
4. For each idea show its sentence, its slide order, `![<slug>](<thumbnail_url>)` (use the
   `thumbnail_url` field as it is) and one line on why that system suits it. A fresh workspace
   has no thumbnails yet: then the results say `thumbnail_missing: true` with
   `thumbnail_url: null`, and the output's `make_thumbnails` is the command that draws exactly
   those. Run it once, then run the recommender again.
5. **When the brief has questions to ask**, the three ideas go in that one message, with
   the questions; the person's answer picks the idea and its system. **When the brief has nothing
   to ask** (the person gave the audience, the formats and the look, as 「风格简洁专业」 does),
   do not stop: take the first idea, say so, and name the other two with their pictures in the
   same message as what you decided, so the person can pick another one. Either way
   there is no second question. A later "use the orange one" is an ordinary change of system (with
   no version cut yet, switch the Theme CSS in `src/shared.css` and cut again); a later "take the
   second idea" changes the slides too.
6. "Show more" → other systems for the same ideas: the same command with the next `--offset` you
   have not shown, then 3 further each time (the order is stable, so batches never repeat). "See
   all" → batches of 6. Neither is a question you ask.
7. Load only the chosen system's `design.md`.

A reference deck the person names overrides the gallery: match it (§ Reference deck).

## Write the source: `src/deck.html`

Start from `templates/html-deck/shared/html-template.md`: it has the `src/deck.html` and
`src/shared.css` to copy. Then:

1. **Slides.** Each slide is a direct child `<section>` of
   `<deck-stage width="1920" height="1080">`, with `data-slide-id="s-xxxx"` (4–8 lowercase
   hex, unique, never reused) and `data-label="…"`. Do not add your own show/hide CSS for
   slides; the deck stage does that.
2. **Styles.** Put the theme and layout CSS in `src/shared.css`: `shared/viewport-base.css`
   whole, then the design system's Theme CSS block whole, then your slide CSS and what you
   need from `shared/animation-patterns.md`. Use stage pixels and the theme's variables, never
   `vw`, `vh` or `clamp()`. Style one slide inside its own section. Keep the
   `<head>` small: the font link and the link to `shared.css`. A change in `shared.css`
   touches every slide, so in a revise it needs `--shared` on `open`.
3. **Fonts.** Keep the design system's own font links (§ Loading; they carry the real italic
   and Simplified Chinese faces); the renderer caches them locally. Check that every Latin family the CSS names
   is in the link; if one is missing, add `&family=<Name+With+Plus>:wght@<weights>` to it,
   or it silently falls back to a system font. System fonts some systems use on purpose
   (MS Sans Serif, Geneva, Helvetica Neue, Menlo) stay as they are.
4. **Background.** A dark system sets `--stage-bg` and `--slide-bg`. A layered background
   uses `background-color` plus `background-image`, never the `background` shorthand.
5. **Script.** At the end of `<body>`, inline the full `shared/deck-stage.js` in a
   `<script>` (no external `src`).
6. **Brand.** Only for the person's own public content (a public talk, a deck shared as a
   post): add the configured signature (INSTRUCTIONS.md § 8), link text and QR on the
   closing slide, the watermark small at the bottom, `light_on_dark` QR on dark slides and
   `dark_on_light` on light ones. A deck for work, a customer or another team carries no
   signature. `cut` does not check it on a deck.

## Layouts

Pick each slide's layout from what the slide has to say, and name it on the `<section>` in
`data-layout`. `shared/html-template.md` shows each one with real content, and
`shared/viewport-base.css` § 5 holds its CSS; a design system restyles the parts, not the layout.
Mix them: a deck where every slide is a grid of cards looks like a template, and a split
of two boxes with two lines each looks empty.

- `statement`: one claim the room must remember, with the one line that backs it (a finding,
  a turning point, a decision). Sparse.
- `split`: a claim and the evidence for it: the claim and its context on the left, three to
  five facts or figures on the right, each with its source in the caption.
- `steps`: a sequence (a process, a rollout, a timeline) of three to five steps, each with
  its number, its name, what happens and what it hands on to the next.
- `compare`: two or three options judged on the same criteria; the table makes the choice
  visible, and the recommended column is `.pick`.
- `quote`: a person's own words that carry the point (a customer, a user, an expert), who
  said them, and why they matter here. Sparse.
- `metric`: one number that is the point, what it measures, and the breakdown behind it.
- `cards`: two to four parallel items of equal weight (asks, options without criteria,
  pillars), each with its figure, a heading, a sentence and a last line (an owner, a source).
- `cover`, `section`, `closing`: the deck's first slide, a divider, the last slide. Sparse.

A sparse layout is meant to have space: the fill check skips it. Every other layout fills its
slide with its own text, not with boxes: a card or panel whose inside is empty is empty space.

## Slide craft

- One idea per slide. The title says the point, not the topic ("Costs fell 30%", not "Costs").
- Big text. Body text on a 1920×1080 slide starts around 28 px; captions are not smaller
  than the craft check allows. When a slide is too full, split it; do not shrink the text.
- Use the space: content should fill the safe area, not float in the middle of it.
- A slide that is meant to be sparse carries one of the sparse layout names in `data-layout`:
  `cover`, `section`, `chapter`, `statement`, `quote`, `stat`, `hero`, `manifesto`, `closing`,
  `end`, `colophon` (`craft_checks.py` DEFAULTS `sparse_layouts`). The fill check skips only
  those; an unmarked cover or divider fails it as "too empty".
- Mark one-line titles and subtitles with `data-nowrap`; give a block `data-role` when
  the guess from its tag would be wrong.
- Line up sibling blocks on the same left and top edges.
- Keep the person's images, portraits and logos. Never drop one to make a layout fit.

## Revise an existing deck

`work.py adopt --dir D --kind deck [--src <existing html>]` registers it in place and adds
missing slide ids without changing anything else. Then follow cards/revise.md.

A .pptx the person wants "turned into a web deck": read its text, images and notes (s_pptx
can read it), and write a new HTML deck with that content in the chosen design system. Keep
the images; drop decoration (page numbers, empty shapes). The .pptx is never the source.

## PPTX export

What the PPTX gives: every slide's text as native PowerPoint text the person can edit (a
word, a number, a typo), placed and styled as the HTML renders it, over a picture of
everything that is not text (backgrounds, boxes, images, charts, bullets). The renderer
measures the text in the rendered page (`out/text-layer/`), so a bold or coloured word
inside a sentence stays its own run, and right-aligned or rotated text stays so. A one-line
text never wraps differently; a paragraph wraps at its HTML width, so with another font its
lines may break elsewhere. Text a text box cannot reproduce stays in the picture and is not
editable: gradient or transparent text, SVG text (charts), text in form controls, skewed or
mirrored text, vertical writing, text cut off by its box or a parent box, and a paragraph that
wraps around an inline picture or box; `cut`'s export notes it. A one-line text with a pill
or an icon in the middle becomes one text box per piece, each where the page draws it. Fonts:
each run names the deck's own font (PowerPoint uses it when it is installed, else a font it
has) and a CJK font for Chinese, Japanese and Korean (the deck's, else Microsoft YaHei, or
SimSun for serif), so Chinese never falls back to a Latin font.

- **No template:** `work.py cut --dir D --formats html,pdf,png,pptx`. Each slide is its
  background picture with the text boxes over it.
- **Pictures only:** `cut ... --pptx-pictures` makes each slide one full-size picture with
  no editable text, as the export did before. Use it when the person wants the slides to
  look exactly like the HTML and will not edit them, or when the look depends on text
  effects a text box cannot reproduce (text over a photo with blend modes, text-shadow
  stacks, animated or masked text). The choice is stored in `work.json`; `--pptx-editable`
  goes back. Run by hand, `export_pptx.py --pictures` does the same.
- **With the person's template** (cover slides, base slides with a footer): give the template
  to `cut`, so the template slides stay exactly as they are:
  ```
  "$SWARM_BACKEND_BIN" py "$SKILL_DIR/scripts/work.py" cut --dir D --formats html,pdf,png,pptx --template T.pptx --keep-head N --base-index I --keep-tail M
  ```
  `--keep-head N`: the first N template slides stay as they are (for example the cover).
  `--keep-tail M`: the last M template slides stay. `--base-index I`: the template slide
  (counted from 1) that each content slide is built on; its footer and logo stay, and the
  slide picture goes into its content area with the text boxes over it, scaled with the
  picture. Never replace or restyle a template slide.
  The choice is stored in `work.json`; later cuts reuse it without the flags.

PDF pages and PPTX slides must equal the number of source slides (head + content + tail with
a template); `cut` and `export_pptx.py` check this, and that every measured text block is a
text frame with the same text at its place on its slide.

## Reference deck

When the person says "match the style of <deck>": register that deck as a work too
(`adopt`) and cut it once, so it has a `measure.json`. Then cut this deck against it:

```
"$SWARM_BACKEND_BIN" py "$SKILL_DIR/scripts/work.py" cut --dir D --reference R
```

`R` is the reference work's folder (or a `measure.json`). It is copied into this work and
kept for later cuts. The `reference` check lists where this deck's type scale, margins or
colors move too far from it. Fix those, then cut again.

## Delivery

Canvas opens `out/deck.html`. Thumbnails: the cover and the changed slides from
`out/slides/`. In the output lines give slides, pages and file sizes (cards/deliver.md).
