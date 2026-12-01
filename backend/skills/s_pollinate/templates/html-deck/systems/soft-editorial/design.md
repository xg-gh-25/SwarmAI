---
version: alpha
name: Soft Editorial
register: editorial
description: A warm magazine spread aesthetic — the kind of layout a small print quarterly with field-notes pretensions would commission. Cormorant Garamond carries every headline and ornamental moment with mixed roman and italic; Work Sans recedes into supporting body. The palette is cream paper with a quartet of pastel candy accents (dusty pink, chartreuse lemon, soft peach blush, sage green, lilac) used as colored card backgrounds. Softly rounded cards float on translucent white over the cream field. The mood is editorial calm with a sprinkling of riso-print color — closer to a literary research notebook than a corporate deck.

colors:
  paper: "#F2EEDF"
  paper-2: "#ECE6D2"
  ink: "#2A241B"
  ink-soft: "#5C5345"
  pink: "#E1A4C2"
  lemon: "#D6DD63"
  blush: "#E8C9B6"
  sage: "#B7C7A8"
  lilac: "#C9BEDC"
  card-fill: "rgba(255,255,255,0.55)"
  rule-soft: "rgba(42,36,27,0.18)"
  rule-medium: "rgba(42,36,27,0.35)"

color-aliases:
  background: paper
  text-primary: ink
  text-secondary: ink-soft

typography:
  display:
    fontFamily: "Cormorant Garamond, Garamond, serif"
    fontWeight: 500
    lineHeight: 0.92
    letterSpacing: -0.02em
  title:
    fontFamily: "Cormorant Garamond, Garamond, serif"
    fontWeight: 500
    lineHeight: 0.95
    letterSpacing: -0.015em
  closer:
    fontFamily: "Cormorant Garamond, Garamond, serif"
    fontWeight: 500
    lineHeight: 0.95
    letterSpacing: -0.015em
  numeral-hero:
    fontFamily: "Cormorant Garamond, Garamond, serif"
    fontWeight: 500
    lineHeight: 0.9
    letterSpacing: -0.02em
  numeral-lg:
    fontFamily: "Cormorant Garamond, Garamond, serif"
    fontWeight: 500
    lineHeight: 0.9
    letterSpacing: -0.02em
  panel-headline:
    fontFamily: "Cormorant Garamond, Garamond, serif"
    fontWeight: 500
    lineHeight: 0.98
    letterSpacing: -0.01em
  section-headline:
    fontFamily: "Cormorant Garamond, Garamond, serif"
    fontWeight: 500
    lineHeight: 0.98
    letterSpacing: -0.01em
  page-headline:
    fontFamily: "Cormorant Garamond, Garamond, serif"
    fontWeight: 500
    lineHeight: 1
    letterSpacing: -0.01em
  quote-text:
    fontFamily: "Cormorant Garamond, Garamond, serif"
    fontWeight: 500
    lineHeight: 1.05
    letterSpacing: -0.01em
  quote-mark:
    fontFamily: "Cormorant Garamond, Garamond, serif"
    fontWeight: 500
    lineHeight: 0.7
    fontStyle: italic
  card-headline:
    fontFamily: "Cormorant Garamond, Garamond, serif"
    fontWeight: 500
    lineHeight: 1
    letterSpacing: -0.01em
  drop-cap:
    fontFamily: "Cormorant Garamond, Garamond, serif"
    fontWeight: 500
    lineHeight: 0.85
  opener:
    fontFamily: "Cormorant Garamond, Garamond, serif"
    fontWeight: 500
    fontStyle: italic
    lineHeight: 1.1
  numeral-step:
    fontFamily: "Cormorant Garamond, Garamond, serif"
    fontWeight: 500
    fontStyle: italic
    lineHeight: 0.9
  numeral-card:
    fontFamily: "Cormorant Garamond, Garamond, serif"
    fontWeight: 500
    fontStyle: italic
    lineHeight: 1
  subhead-lg:
    fontFamily: "Cormorant Garamond, Garamond, serif"
    fontWeight: 500
    fontStyle: italic
    lineHeight: 1.1
  subhead-md:
    fontFamily: "Cormorant Garamond, Garamond, serif"
    fontWeight: 500
    lineHeight: 1.05
  subhead-sm:
    fontFamily: "Cormorant Garamond, Garamond, serif"
    fontWeight: 500
    lineHeight: 1.05
  kicker:
    fontFamily: "Cormorant Garamond, Garamond, serif"
    fontWeight: 400
    fontStyle: italic
    lineHeight: 1.2
  marker:
    fontFamily: "Cormorant Garamond, Garamond, serif"
    fontWeight: 400
    fontStyle: italic
    lineHeight: 1.3
  card-sub:
    fontFamily: "Work Sans, sans-serif"
    fontWeight: 500
    lineHeight: 1.1
  eyebrow:
    fontFamily: "Work Sans, sans-serif"
    fontWeight: 400
    letterSpacing: -0.005em
  page-marker:
    fontFamily: "Cormorant Garamond, Garamond, serif"
    fontWeight: 400
    fontStyle: italic
  footer:
    fontFamily: "Cormorant Garamond, Garamond, serif"
    fontWeight: 400
    fontStyle: italic
  body:
    fontFamily: "Work Sans, sans-serif"
    fontWeight: 400
    lineHeight: 1.5
  body-md:
    fontFamily: "Work Sans, sans-serif"
    fontWeight: 400
    lineHeight: 1.5
  attr:
    fontFamily: "Work Sans, sans-serif"
    fontWeight: 500
    lineHeight: 1.3
  swatch-label:
    fontFamily: "Work Sans, sans-serif"
    fontWeight: 400
    letterSpacing: 0.06em
    textTransform: uppercase

spacing:
  pad-x: 120px
  pad-y: 96px
  gap: 32px
  card-pad: 40px

canvas:
  width: 1920px
  height: 1080px

components:
  card:
    background: "{colors.card-fill}"
    borderRadius: "4px"
    padding: "{spacing.card-pad}"
    description: "Translucent white card floating on the cream field. The system's default container, used for stats, columns, panels and content blocks. Add sage, blush, lemon, lilac or pink to the class for a saturated pastel card; text stays ink/ink-soft on every accent fill, never inverted."
  pill:
    borderRadius: "999px"
    padding: "4px 18px"
    fontWeight: 500
    description: "Status pill in a pastel fill: lemon by default (yes), blush for partial, pink for no."
  swatch-dot:
    width: 56px
    height: 56px
    borderRadius: "50%"
    description: "Circular accent disc shown in a row of three (pink, lemon, sage) on cover slides, the visual signature of the system's colour palette."
  drop-cap:
    typography: "{typography.drop-cap}"
    float: "left"
    description: "First letter of an opener paragraph floats left at 132px, line-height 0.85, with 8px 14px 0 0 padding. The visible signature of editorial reads."
---

## On the deck stage

This system is used on Pollinate's fixed 1920×1080 `<deck-stage>`: start from
`shared/html-template.md`. The **Theme CSS** below goes into `src/shared.css` right after
`shared/viewport-base.css`. It sets this system's palette (`--c-*`), the roles the base styles
read (`--slide-bg`, `--ink`, `--accent` …), its font stacks with their Simplified Chinese
faces, its type scale in stage pixels, and a few signature classes. Its font links are under
§ CJK & International Content › Loading.

The rest of this document describes the source template the system was drawn from. Every size in this document is a stage pixel the Theme CSS sets. Navigation, slide transitions, progress bars,
nav buttons and keyboard hints it describes belong to that source template: the deck stage
navigates, so do not draw them on slides. Where it shows a slide number, write the empty
marker `<span data-slide-counter><span data-slide-number="2"></span> / <span data-slide-total="2"></span></span>`; the deck runtime fills in the number and the total
when the deck is rendered.

## Theme CSS

```css
/* Soft Editorial: Theme CSS for the 1920x1080 deck stage. Paste it whole into src/shared.css
   after shared/viewport-base.css (shared/html-template.md). */
:root {
    /* palette */
    --c-paper: #F2EEDF;
    --c-paper-2: #ECE6D2;
    --c-ink: #2A241B;
    --c-ink-soft: #5C5345;
    --c-pink: #E1A4C2;
    --c-lemon: #D6DD63;
    --c-blush: #E8C9B6;
    --c-sage: #B7C7A8;
    --c-lilac: #C9BEDC;
    --c-card-fill: rgba(255,255,255,0.55);
    --c-rule-soft: rgba(42,36,27,0.18);
    --c-rule-medium: rgba(42,36,27,0.35);
    /* roles read by viewport-base.css */
    --stage-bg: var(--c-paper);
    --slide-bg: var(--c-paper);
    --ink: var(--c-ink);
    --ink-muted: var(--c-ink-soft);
    --accent: var(--c-pink);
    --accent-ink: var(--c-ink-soft);
    --rule: var(--c-rule-soft);
    /* fonts: Latin first, then Simplified Chinese, then generic */
    --font-display: 'Cormorant Garamond', 'LXGW WenKai', serif;
    --font-body: 'Work Sans', 'Noto Serif SC', sans-serif;
    --font-label: 'Work Sans', 'Noto Serif SC', sans-serif;
    /* type scale, stage px */
    --size-display: 168px;
    --size-title: 96px;
    --size-subtitle: 44px;
    --size-body: 30px;
    --size-label: 26px;
    --size-caption: 26px;
    --size-hero: 320px;
    --weight-display: 500;
    --weight-title: 500;
    --weight-body: 400;
    --leading-display: 0.95;
    --leading-title: 1.0;
    --leading-body: 1.55;
    --tracking-display: -0.02em;
    --tracking-title: -0.01em;
    --label-transform: uppercase;
    --label-tracking: 0.14em;
}
deck-stage .eyebrow { font-weight: 500; }
deck-stage .kicker { font-family: var(--font-display); font-style: italic; font-size: 40px; color: var(--c-ink-soft); }
deck-stage .card { padding: 40px; border-radius: 4px; background-color: var(--c-card-fill); }
deck-stage .card.sage { background-color: var(--c-sage); }
deck-stage .card.blush { background-color: var(--c-blush); }
deck-stage .card.lemon { background-color: var(--c-lemon); }
deck-stage .card.lilac { background-color: var(--c-lilac); }
deck-stage .numeral { font-family: var(--font-display); font-size: var(--size-hero); line-height: 0.9; letter-spacing: -0.02em; }
deck-stage .card.pink { background-color: var(--c-pink); }
deck-stage .pill { display: inline-block; padding: 4px 18px; border-radius: 999px; font-family: var(--font-label); font-size: var(--size-label); font-weight: 500; line-height: 1.3; color: var(--c-ink); background-color: var(--c-lemon); }
deck-stage .pill.blush { background-color: var(--c-blush); }
deck-stage .pill.pink { background-color: var(--c-pink); }
deck-stage .swatch-dot { display: inline-block; width: 56px; height: 56px; margin-right: 18px; border-radius: 50%; background-color: var(--c-pink); }
deck-stage .swatch-dot + .swatch-dot { background-color: var(--c-lemon); }
deck-stage .swatch-dot + .swatch-dot + .swatch-dot { background-color: var(--c-sage); }
deck-stage .drop-cap::first-letter { float: left; padding: 8px 14px 0 0; font-family: var(--font-display); font-size: 132px; font-weight: 500; line-height: 0.85; }
deck-stage .step-num, deck-stage .card-figure, deck-stage .slide-foot, deck-stage [data-slide-counter] { font-family: var(--font-display); font-style: italic; }
```


## Overview

Soft Editorial is a **warm magazine spread** presentation system that takes its visual cues from small-press literary quarterlies and design-research notebooks. The premise is a single typeface (Cormorant Garamond) doing nearly all the talking, supported by a sober humanist sans (Work Sans) only where the serif would tire. The cream paper field is the constant — every slide sits on `{colors.paper}` (#F2EEDF), a warm aged-cream that reads as physical paper, not screen white. On top of the field, softly rounded cards float in two registers: translucent white softness for default content, and saturated pastel candy for accent moments.

The typography system is **single-family with mixed style**. Headlines are Cormorant Garamond medium (weight 500), but a roman headline often carries an `<em>` mid-sentence that switches to italic at weight 400 — the italic phrase is a lighter weight of the same family, which gives the system its characteristic "gentle emphasis" tone. Italic also runs the small ornamental text (kickers, the slide foot and its counter, sign-offs, step numerals). Work Sans steps in only for body paragraphs, eyebrows, labels and pills, where the serif's personality would be too much.

The color philosophy is **cream plus five pastels**. The pastels — dusty pink (`{colors.pink}`), chartreuse lemon (`{colors.lemon}`), soft peach blush (`{colors.blush}`), sage green (`{colors.sage}`), and lilac (`{colors.lilac}`) — are interchangeable card fills. None of them carries a fixed semantic role (lemon is not "warning," pink is not "error"). They are color paints — the deck cycles through them for variety, often with three or four visible on a single slide. Text on every pastel surface stays in `{colors.ink}` (a warm near-black, #2A241B). The system never inverts text color on accent surfaces.

Depth comes from **soft cards**: translucent white fills that sit slightly above the cream field, with the gently rounded corners of the Theme CSS `.card` (4px) and fully rounded pills (999px). There are no drop shadows — depth is implied by the translucency and the soft form. Hairlines inside cards are dashed in a warm ink with low opacity, which reinforces the "notebook" feel.

**Density philosophy: medium-high inside cards, generous between cards.** The cards themselves can hold substantial content — multi-column matrices, dense step grids, lengthy quoted text. But the slide leaves comfortable air around them: 120px side padding (`--pad-x`), 96px top and bottom (`--pad-y`), 32px gaps between cards (`--gap`), plenty of cream field showing through. A slide that feels broken in this system is either (a) cards crammed together with no breathing field, or (b) a slide so sparse that the paper field reads as empty rather than as a deliberate margin. The target is "a generously laid-out magazine page where the cards group, breathe, and lead the eye."

**Key Characteristics:**
- Single warm cream surface (`{colors.paper}`) across every slide; pastels appear only as card fills, never as the slide background (except the full-bleed closer slide which fills with `{colors.pink}`).
- Cormorant Garamond carries every display, headline, kicker, and ornamental moment; Work Sans is reserved for body, eyebrows, labels and pills.
- Mixed roman + italic inside headlines is the system's typographic signal — italic phrases drop to weight 400 from the headline's weight 500.
- Saturated pastels (`{colors.pink}`, `{colors.lemon}`, `{colors.blush}`, `{colors.sage}`, `{colors.lilac}`) are interchangeable card fills with no fixed semantic meaning.
- The soft `.card` (translucent white `{colors.card-fill}`, 40px padding, 4px radius) is the default container; pills are fully rounded (999px).
- No drop shadows. Depth comes from translucency on top of the cream field and from the cards' soft form.
- The slide foot and its counter are italic serif; eyebrows and labels are Work Sans set uppercase with open tracking — never mono.
- Drop caps open long-form opener paragraphs at 132px Cormorant Garamond medium (`.drop-cap`).

## Colors

### Palette

- **Paper** (`{colors.paper}` — #F2EEDF): The cream page. The default slide background, the constant across the deck. Warm and aged, never bright.
- **Paper Alt** (`{colors.paper-2}` — #ECE6D2): A slightly cooler cream reserved for adjacent-surface separation. Used sparingly; many decks never reach for it.
- **Ink** (`{colors.ink}` — #2A241B): Warm near-black with a brown bias. Primary text color on every surface — never pure black.
- **Ink Soft** (`{colors.ink-soft}` — #5C5345): A muted warm grey-brown. Secondary text — captions, leads, descriptions, eyebrows, the slide foot, sign-offs.
- **Pink** (`{colors.pink}` — #E1A4C2): Dusty rose pastel. The most-used accent fill — appears on cover swatches, step cards, full-bleed closer slides, status pills (where it reads as "no" in matrices).
- **Lemon** (`{colors.lemon}` — #D6DD63): Chartreuse yellow-green. The brightest accent — used on hero numeral cards, callout cards, "yes" pills.
- **Blush** (`{colors.blush}` — #E8C9B6): Soft peach. The most neutral of the pastels — used on step cards, "partial" pills, and any slot needing warm neutrality.
- **Sage** (`{colors.sage}` — #B7C7A8): Muted green. The "extra" accent that joins for variety — process diagrams, design-system grids, secondary step cards.
- **Lilac** (`{colors.lilac}` — #C9BEDC): Soft violet-grey. The cool counterpart to sage — appears mostly in five-step process flows where all five pastels rotate.
- **Card Fill** (`{colors.card-fill}` — rgba(255,255,255,0.55)): Translucent white. The default card background — sits on the cream field as a "lifted" surface without committing to a saturated color.
- **Rule Soft** (`{colors.rule-soft}` — rgba(42,36,27,0.18)): Low-opacity warm ink for dashed internal hairlines.
- **Rule Medium** (`{colors.rule-medium}` — rgba(42,36,27,0.35)): Slightly heavier hairline for major dividers inside cards.

### Defaults

- **Default slide background**: `{colors.paper}` — every standard slide.
- **Default primary text color**: `{colors.ink}` — on every surface, including all pastel cards. Text is never inverted to white on pastel fills.
- **Default secondary text color**: `{colors.ink-soft}` — for descriptions, lead paragraphs, captions, eyebrows, the slide foot, sign-offs.
- **Default card fill**: `{colors.card-fill}` — translucent white, the plain `.card`. Reach for this whenever a content container doesn't need a saturated color.
- **Default accent card fill (when one is needed)**: `.card.pink` for the warmest moment, `.card.lemon` for the brightest, `.card.blush` for neutral warmth, `.card.sage` for cool variety, `.card.lilac` for the fifth slot in a five-up grid.
- **Default headline color**: `{colors.ink}`.
- **Default eyebrow color**: `{colors.ink-soft}` (the theme's `--accent-ink`, which the base `.eyebrow` reads).
- **Default footer color**: `{colors.ink-soft}`.

Pastels do not carry semantic meaning. In matrix layouts, the convention is lemon = positive / yes; blush = partial; pink = negative / no — the `.pill`, `.pill.blush` and `.pill.pink` fills. Outside the matrix, any pastel can fill any card without conveying status.

## Typography

### Font Family

Soft Editorial runs **two families** in carefully separated roles:

- **Cormorant Garamond** (`{typography.display.fontFamily}`) — a refined old-style serif with a beautifully expressive italic axis. Carries every headline at every scale (display, title, closer, card headline, all subheads), every numeral, every quote, every kicker, every ornamental marker, the slide foot and its counter, every drop cap. The italic of this face is delicate and personal, and the system uses it generously — italic carries kickers, the slide foot, step numerals, card figures, sign-offs, and any `<em>` inside a headline.
- **Work Sans** (`{typography.body.fontFamily}`) — a humanist grotesque. Reserved for body paragraphs, eyebrows, labels, attributions and pills. Work Sans never carries a headline.

The system's typographic signal is **mixed weight inside the same headline**: a serif headline at weight 500 carries an `<em>` that drops to weight 400 (italic). The weight difference is gentle — it reads as a softening, not as bold emphasis. This is opposite the magazine convention of italic-for-bold; here italic is the lighter, more intimate tone.

### Type Scale

| Role | Size | Family | Weight | Use |
|---|---|---|---|---|
| `.numeral` | `--size-hero` (320px) | Cormorant Garamond | 500 | Featured hero numeral in a span-two stat card, when one stat dominates a layout |
| `h1` (display, closer) | `--size-display` (168px) | Cormorant Garamond | 500 | Cover, section and closing headline; the closer on a full-bleed pink slide |
| `.step-num` | `--size-display` (168px) | Cormorant Garamond italic | 500 | Italic Roman ordinal (i., ii., iii.) heading each step of the steps layout |
| `.drop-cap` first letter | 132px | Cormorant Garamond | 500 | Drop cap at the start of a long-form opener paragraph |
| `h2` (title) | `--size-title` (96px) | Cormorant Garamond | 500 | The headline of a content slide: chart, comparison, analysis, process |
| `.card-figure` | `--size-title` (96px) | Cormorant Garamond italic | 500 | The italic numeral or figure at the head of a card |
| `h3` (subtitle) | `--size-subtitle` (44px) | Cormorant Garamond | 500 | Card or column heading; item headlines in lists |
| `.lead`, `.subtitle` | `--size-subtitle` (44px) | Work Sans | 400 | Opener or standfirst under a headline, in `{colors.ink-soft}` |
| `.kicker` | 40px | Cormorant Garamond italic | 400 | Italic kicker above a cover headline; ornamental notes, edition labels ("vol. iii") |
| Body (`p`, `li`) | `--size-body` (30px) | Work Sans | 400 | Every paragraph and list, on the open slide and inside cards |
| `.eyebrow`, `.label` | `--size-label` (26px) | Work Sans uppercase | 500 / 400 | Section name at the top of a standard slide; sub-labels beneath a card head |
| `.attribution`, `.pill` | `--size-label` (26px) | Work Sans | 500 | Quote attribution name; status pills |
| `.slide-foot`, counter | `--size-caption` (26px) | Cormorant Garamond italic | 400 | The foot line (date, publication, source) and the slide counter |
| `.caption` | `--size-caption` (26px) | Work Sans | 400 | Sources and notes under a figure |

The metric layout's `.big-number` is 1.6 × `--size-display` and the quote layout's blockquote is 1.45 × `--size-subtitle`; viewport-base.css sets both in Cormorant Garamond.

### Defaults

- **Default size for a primary section headline**: `h2` at `--size-title` (96px).
- **Default size for a cover or chapter headline**: `h1` at `--size-display` (168px).
- **Default size for a paragraph body**: `--size-body` (30px), on the open slide and inside cards alike.
- **Default size for a kicker or marker**: `.kicker` (40px) for cover kickers and ornamental notes.
- **Default size for a featured statistical numeral**: the metric layout's `.big-number`; reach for `.numeral` (`--size-hero`, 320px) only when one stat dominates a layout.
- **Default size for a step or item numeral**: `.step-num` (`--size-display`, 168px) in the steps layout, `.card-figure` (`--size-title`, 96px) on cards.
- **Default headline weight**: 500 (medium). Italic `<em>` inside drops to 400.
- **Default headline color**: `{colors.ink}`.

When unsure between sizes for a slide's primary moment, reach for `h2` at `--size-title` (96px) — it is the workhorse size for editorial reads.

### Signature Treatments

These treatments are **non-optional whenever the corresponding element type is used**:

- **Every headline that includes an emphasized phrase renders the `<em>` in italic Cormorant Garamond at weight 400** (the surrounding headline runs at weight 500). The italic weight drop is the system's primary typographic signal.
- **Each standard slide opens with its `.eyebrow` and closes with its `.slide-foot`.** They sit in the slide's own flow, inside its padding, never at absolute offsets.
- **Eyebrows are Work Sans 500 at `--size-label` (26px)**, uppercase and tracked 0.14em, in `{colors.ink-soft}`, never italic.
- **The slide foot and its counter are italic serif at `--size-caption` (26px) in `{colors.ink-soft}`.** They are never sans, never uppercase, never bold.
- **Step numerals are italic serif lowercase Roman numerals (i., ii., iii., iv., v.)** — never arabic, never uppercase. The roman numeral is part of the editorial register.
- **Drop caps in opener paragraphs are the `.drop-cap` paragraph: its first letter is Cormorant Garamond at weight 500, 132px, with line-height 0.85 and padding `8px 14px 0 0`.** A drop cap that isn't this exact spec reads as a different system.
- **Cards keep the soft corners of the Theme CSS `.card` (4px)**, and pills are fully rounded (999px). Sharp square boxes do not exist in this system.

### Typography Principles

The serif/sans split is structural: Cormorant Garamond carries personality (every headline, every numeral, every ornament), Work Sans carries substance (every paragraph, every eyebrow, every label). Crossing those rails breaks the editorial calm.

Italic is generous, not reserved. Italic serif appears on kickers, the slide foot, step numerals, card figures, headline `<em>` phrases, and any small ornamental moment. Sans never italic — Work Sans should always render upright.

Line-height runs tight at display scale (0.95 on `h1`, 1.0 on `h2`) and opens to 1.55 on body. Letter-spacing is slightly negative on the largest sizes (–0.01 to –0.02em) and zero on body. Eyebrows and labels are the only uppercase text in the system, and they carry an open 0.14em tracking.

## Layout

### Canvas System

Soft Editorial is laid out on the fixed 1920×1080 `<deck-stage>`. Each slide is a flex column inside the base padding: `--pad-y` (96px) top and bottom, `--pad-x` (120px) left and right, with `--gap` (32px) between its blocks. A content slide names its layout with `data-layout` (statement, split, steps, compare, quote, metric, cards) and viewport-base.css arranges its parts; the Theme CSS restyles the parts, never the layout.

### Padding and Gap Scale

| Token | Value | Use |
|---|---|---|
| `--pad-x` | 120px | Left and right inset of every slide |
| `--pad-y` | 96px | Top and bottom inset of every slide |
| `--gap` | 32px | Gap between the blocks of a slide and between cards in a row |
| `.card` padding | 40px | Inner padding of every card, soft or pastel |

### Chrome Frame

A standard slide carries two pieces of chrome, both in its flow:

- **Eyebrow** — the section name as an `.eyebrow` at the top of the slide: Work Sans 500 at `--size-label` (26px), uppercase, in `{colors.ink-soft}`.
- **Slide foot** — a `.slide-foot` at the bottom: the date or publication name on the left, the slide counter marker on the right, both italic Cormorant Garamond at `--size-caption` (26px) in `{colors.ink-soft}`.

The cover slide opens with a row of three `.swatch-dot` discs (pink, lemon, sage) above its kicker instead of an eyebrow — the visual signature of the deck's palette. Full-bleed accent slides (the closer) keep the same chrome in dark ink on the colored field.

## Depth and Elevation

Soft Editorial uses **no drop shadows**. Depth comes entirely from translucency and soft form:

- **Translucent white cards** — `{colors.card-fill}` (rgba 255,255,255,0.55) — sit on top of the cream field. The translucency lets the warm paper bleed through and makes the card feel "lifted" without any shadow.
- **Saturated pastel cards** — `.card.pink`, `.card.lemon`, `.card.blush`, `.card.sage`, `.card.lilac` — sit on the cream field at full opacity. The visual difference between card and field is the color, not the elevation.
- **Soft corners** — every card keeps the 4px radius of the Theme CSS `.card`, which softens the form and reads as "physical card" rather than "screen rectangle."

There is no second tier of elevation. Cards do not stack on cards. If a layout needs visual hierarchy, it uses size and color, not z-stacking.

## Shapes and Treatment

### Border Radius

| Value | Use |
|---|---|
| 999px (pill) | Status pills (`.pill`: yes / partial / no) |
| 4px | Every card, soft or pastel (`.card`) |
| 50% (circle) | Cover swatch dots (`.swatch-dot`) |

### Border Weights

- **No solid borders on cards**. The card's background and soft form provide its definition.
- **2px dashed** in `{colors.rule-soft}` (rgba 42,36,27,0.18) — internal hairlines a slide draws for table cells, matrix dividers, source-line markers.
- **2px solid** in `{colors.rule-medium}` (rgba 42,36,27,0.35) — heavier dividers for matrix head-row underlines and column header rules.

### Decorative Element Types

**Soft card** — the default content container, `.card`: a translucent white card with 40px padding and soft 4px corners. Sits on the cream field as a lifted region.

**Color card** — a saturated pastel card (`.card.pink`, `.card.lemon`, `.card.blush`, `.card.sage`, `.card.lilac`). Used for stats, step cards, insight cards, and any moment that wants color. Text inside stays ink/ink-soft — never inverted.

**Status pill** — `.pill`, a fully rounded 999px pill of Work Sans 500 at `--size-label` (26px) with 4px 18px padding: lemon for affirmative, `.pill.blush` for partial, `.pill.pink` for negative.

**Cover swatch row** — three `.swatch-dot` discs (56px circles) in a row on the cover slide, filled pink, lemon and sage in turn. The visual signature of the system's color philosophy.

**Drop cap** — the `.drop-cap` paragraph: its 132px Cormorant Garamond medium first letter floats left with 8px 14px 0 0 padding. The single most editorial typographic moment in the system.

**Italic step numeral** — an italic Cormorant Garamond Roman numeral (i., ii., iii.) as the `.step-num` of a step (`--size-display`, 168px) or the `.card-figure` of a card (`--size-title`, 96px), above a serif headline and sans body. The Roman numeral is non-negotiable for steps.

**Quote mark** — a single italic Cormorant Garamond `"` in `{colors.blush}`, sitting above the pull-quote of the quote layout. The quote mark's color is its own signal — soft peach, not ink.

**Source line** — a dashed-top-rule italic serif line at the bottom of a column or panel, marking a source attribution or sign-off.

## Do's and Don'ts

### Do

- Use Cormorant Garamond at weight 500 for every headline, and drop italic `<em>` phrases to weight 400 inside. The weight drop is the system's voice.
- Set the slide background to `{colors.paper}` on every standard slide — the warm cream field is the constant.
- Default cards to translucent white (the plain `.card`). Reach for pastel fills when a card needs color or status, not by default.
- Keep text in `{colors.ink}` on every surface, including all pastel cards. The system never inverts to white on pastels.
- Use italic serif (Cormorant Garamond italic) for kickers, the slide foot, step numerals, sign-offs, and any small ornamental moment.
- Apply a drop cap to opener paragraphs in long-form reads — the `.drop-cap` paragraph, whose first letter is 132px Cormorant Garamond medium, line-height 0.85, padding 8px 14px 0 0.
- Use Roman numerals (lowercase italic: i., ii., iii.) for step ordinals. Arabic step numbers break the editorial register.
- Write the slide counter marker in the `.slide-foot`, where it renders italic Cormorant Garamond at `--size-caption` (26px) in `{colors.ink-soft}`.
- Use Work Sans only for body, eyebrows, labels, attributions and pills. Work Sans never carries a headline.
- Keep the slide's 120px side padding and the 32px gaps between cards. The cream field breathing around cards is part of the design.

### Don't

- Don't fill the slide background with a pastel — the pastels are card fills (with one exception: the full-bleed closer slide can take a full pink field for a single "moment"). Default slides stay on cream.
- Don't invert text to white on pastel cards. Text always reads ink-on-color.
- Don't square off a card or container: cards keep the soft 4px corners of `.card`, pills are fully rounded.
- Don't add drop shadows. The system's depth comes from translucency and form, not from elevation.
- Don't use a third typeface. Cormorant Garamond and Work Sans are the only families. Adding a display font or a mono breaks the editorial register.
- Don't bold inside body. If body needs emphasis, switch to italic serif or use a strong tag at weight 500 inside Work Sans (rare).
- Don't render kickers, markers, or the slide foot in roman serif. The ornamental small text is always italic.
- Don't use uppercase outside eyebrows and labels. Headlines and body are sentence case throughout.
- Don't use mono. There is no monospace in this system — every label is sans or italic serif.
- Don't crowd cards edge-to-edge. The 32px gaps and the cream field around cards are load-bearing.

## Responsive Behavior

The deck stage scales, navigates and prints the slides; draw none of this.

## CJK & International Content

### Recommended Chinese Pairing

| Role | Latin face (default) | Chinese face | Weight | Notes |
|---|---|---|---|---|
| Display / Headline | Cormorant Garamond 500 | 霞鹜文楷 LXGW WenKai | 400 | LXGW WenKai is a hand-written-feel kaiti that mirrors Cormorant's literary register. The single regular weight matches Cormorant's gentle medium. |
| Italic emphasis (`<em>`) | Cormorant Garamond italic 400 | 霞鹜文楷 LXGW WenKai | 400 | LXGW WenKai has no true italic — emphasis instead drops to `{colors.ink-soft}` or a faint underline. Do not synthesize italic. |
| Body | Work Sans 400 | 思源宋体 / Noto Serif SC | 400 | The system body switches from sans to serif in CJK to preserve the literary register; Work Sans loses its editorial calm beside a kaiti headline. |
| Body — alt sans (optional) | Work Sans 400 | Noto Sans SC | 400 | Only use if the deck has very dense data; default to Noto Serif SC. |
| Kicker / marker / page numeral | Cormorant Garamond italic 400 | 霞鹜文楷 LXGW WenKai 400 | 400 | Italic ornament becomes upright kaiti; rely on `{colors.ink-soft}` color shift instead of italic for the same "soft ornament" feel. |

### Mixed-Content Strategy

This template uses **Strategy C (literary)**: keep the Latin face for English glyphs and let the CJK fallback in only when a Chinese character appears, via a stacked `font-family`. Cormorant Garamond is part of Soft Editorial's brand identity — replacing it with a kaiti for every headline strips the system of its old-style serif personality. Letting Latin stay in Cormorant while Chinese drops into LXGW WenKai preserves both registers.

```css
font-family: 'Cormorant Garamond', 'LXGW WenKai', 'Noto Serif SC', serif;  /* headlines */
font-family: 'Work Sans', 'Noto Serif SC', sans-serif;                          /* body */
```

**Warning — baseline mismatch at display sizes.** Cormorant Garamond's x-height sits noticeably lower than LXGW WenKai's optical center. At 96px+ headlines, a phrase like `Soft Editorial 软编辑` will show the Chinese characters floating slightly above the Latin baseline. Mitigations:
- Add `font-feature-settings: "palt"` on the Chinese segment to tighten metrics.
- Wrap CJK in a `<span lang="zh">` with a small `vertical-align: -0.04em` adjustment on display tokens (display, title, closer, numeral-hero, panel-headline).
- For pure-CJK headlines (no Latin), the issue disappears — the mismatch only surfaces in mixed-script lines.

### Loading

The font links of this system. Copy them into the deck's `<head>` unchanged
(`shared/html-template.md`); the renderer caches and inlines them. They load every Latin and
Simplified Chinese family the Theme CSS names.

```html
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link href="https://fonts.googleapis.com/css2?family=Cormorant+Garamond:ital,wght@0,400;0,500;1,400;1,500&family=Work+Sans:wght@400;500&family=Noto+Serif+SC:wght@400;500;700&display=swap" rel="stylesheet">
<link href="https://cdn.jsdelivr.net/npm/lxgw-wenkai-webfont@1.7.0/lxgwwenkai-regular.css" rel="stylesheet">
```

### Universal CJK Adjustments

Apply on any element rendering Chinese content (typically scope via `:lang(zh)` or `<span lang="zh">`):

- **Line-height**: body 1.75–1.85 (Soft Editorial's 1.5 sans-default needs more air for CJK strokes); display 1.15–1.25 (tighter than Latin 0.92–1 because CJK glyphs already include intrinsic spacing).
- **Letter-spacing**: 0 on CJK. The system's negative tracking (-0.01 to -0.02em) on display Latin is wrong for Chinese — CJK glyphs are pre-spaced; negative tracking causes overlap.
- **Text-transform**: no uppercase on CJK. Chinese has no case, and CSS `text-transform: uppercase` is a no-op on Han characters anyway, but make sure no parent rule attempts it.
- **Full-width punctuation**: use `，。：；！？` (full-width) not `,.:;!?` (half-width). The full-width forms include their own surrounding whitespace and align to the CJK em-box.
- **No period on display headlines**: Chinese headlines drop the terminal `。` — the headline's visual closure is enough. (Latin headlines in this system already drop periods; the rule extends to CJK.)
- **Pangu spacing (盘古之白)**: insert a thin space between CJK and adjacent Latin/numerals. Write `使用 Claude` not `使用Claude`; `2024 年` not `2024年`. This is editorial convention in good Chinese typography and matches Soft Editorial's literary care.
- **One font per sentence**: don't mix LXGW WenKai and Noto Serif SC inside a single line. Use one or the other for the entire run; switching mid-sentence creates a metric jolt.

### Aesthetic Notes for This System

LXGW WenKai is exceptionally well-matched to Soft Editorial's register. The kaiti's slight hand-written warmth picks up where Cormorant Garamond's old-style italic leaves off — both faces read as personal, considered, slightly intimate against the cream paper field. On a pastel card (pink, lemon, blush, sage, lilac), LXGW WenKai at headline scale reads as a calligraphic moment, which strengthens rather than weakens the editorial calm. The drop cap treatment (132px Cormorant Garamond medium) does not translate to CJK — kaiti drop caps look severed rather than ornamental; for Chinese opener paragraphs, drop the drop cap entirely and rely on the italic kicker above the paragraph for the "essay opening" cue.

The serif body switch (Work Sans → Noto Serif SC) is the most consequential change. Work Sans's humanist grotesque feels paired with Cormorant in Latin, but a sans body beside a kaiti headline reads as a cheap textbook in Chinese. Noto Serif SC's Song-style strokes resonate with both the cream field and the literary headline face, preserving the small-press literary quarterly mood across languages. Keep eyebrows (`--size-label`, 26px) in Noto Sans SC if you want a small register shift from the body, mirroring the Latin sans-vs-serif distinction.

### Known CJK Gap

- LXGW WenKai has only a single weight (regular). The system's signature "weight drop" inside headlines (Cormorant 500 → italic 400) cannot be reproduced in CJK. Substitute with a color shift to `{colors.ink-soft}` for emphasis, or accept that Chinese headlines read as one consistent weight.
- 霞鹜文楷 LXGW WenKai here is the Simplified cut, loaded from jsDelivr (`lxgw-wenkai-webfont`, § Loading), so 设 and 真 render in their Simplified forms; the cut Google Fonts serves is Traditional and draws 眞 for 真, so it is not used. For dense body text keep Noto Serif SC as the primary CJK face and reserve LXGW WenKai for accent moments (cover title, chapter titles).
- The italic ornament moments (kickers, page numerals, footers, sign-offs) lose their italic in CJK because no CJK face carries true italic. Compensate by using `{colors.ink-soft}` and slightly smaller sizes to keep the "ornamental whisper" register.
- Baseline mismatch at display sizes (see Mixed-Content Strategy) requires per-deck tuning if covers carry mixed-script headlines.

## Iteration Guide

1. Any new headline uses Cormorant Garamond at weight 500, with italic `<em>` phrases dropping to weight 400. The weight drop is the editorial signal.
2. Any new card defaults to the translucent white `.card` (`{colors.card-fill}`, soft 4px corners). Pastel fills are for moments that need color, not for every card.
3. Any new step ordinal is an italic lowercase Roman numeral (i., ii., iii.) in Cormorant Garamond italic, as a `.step-num` (168px) or a `.card-figure` (96px).
4. Any new kicker, marker, foot line, or sign-off is italic Cormorant Garamond at 26-40px (`--size-caption` to the `.kicker`) in `{colors.ink-soft}` or `{colors.ink}`.
5. Any new pastel introduction (a sixth color) breaks the system. The five-pastel palette (pink, lemon, blush, sage, lilac) is closed.
6. Any new pill is a `.pill` (999px radius; lemon, `.pill.blush` or `.pill.pink`). Pills are sub-headline emphasis units, not chrome.
7. The cover swatch row (three `.swatch-dot` discs) is the system's identity mark. Preserve it on cover slides.
8. A standard slide opens with its `.eyebrow` and closes with its `.slide-foot`, in the slide's own flow.
9. Long-form paragraph reads should open with a `.drop-cap` paragraph (a 132px Cormorant Garamond medium first letter) — this is the system's most distinctive editorial moment.
10. The cream field around and between cards is load-bearing. If a layout needs to be denser, increase card content rather than shrinking the field.

## Known Gaps

- Cormorant Garamond and Work Sans both load from Google Fonts. If fonts fail, the serif falls back to Garamond/serif and the sans falls back to Helvetica/sans-serif; the editorial character degrades significantly without Cormorant.
- The full-bleed closer slide is the only place where a pastel covers the entire canvas. The pattern is intentional but should be used sparingly — every closer at full pink would diminish the cream-as-default identity.
- The five pastels (`{colors.pink}`, `{colors.lemon}`, `{colors.blush}`, `{colors.sage}`, `{colors.lilac}`) are listed as semantically interchangeable, but the source template uses lemon = yes / blush = partial / pink = no inside the matrix layout. New decks may follow or ignore this convention.
- The drop cap treatment depends on CSS `:first-letter` rendering, which has slight cross-browser variation in metric handling. Padding and line-height values are tuned for Cormorant Garamond and may need adjustment if the font fails to load.
- The translucent white card fill (`rgba(255,255,255,0.55)`) depends on the cream paper showing through. On a different background color, the card would read differently — the spec assumes `{colors.paper}` is the surface.
- The Theme CSS gives every card the same 40px padding; a denser card holds more content rather than tighter padding.
