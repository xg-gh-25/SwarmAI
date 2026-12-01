---
version: alpha
name: Stencil & Tablet
register: editorial
description: A West Coast skate-poster meets municipal stencil signage system. Stardos Stencil carries every headline, numeral, and chunky display moment with its characteristic ink-break gaps; Barlow Condensed runs all metadata and uppercase chrome at extra-heavy weights; Inter handles body. The palette is bone (#E2DCC9) and black, energized by a saturated retro-print accent set — sienna, magenta, orange, teal, blue, mustard, olive. Soft rounded "tablet" cards (26px radius) tile across slides in colored blocks. Type runs huge and uppercase, numerals dominate at 240–540px, and color blocks act as the layout. The mood is industrial poster, vintage workshop sign, and music festival lineup all at once.

colors:
  bone: "#E2DCC9"
  black: "#000000"
  ink: "#0A0A0A"
  paper: "#F4EFE0"
  sienna: "#A06A3C"
  magenta: "#C73B7A"
  orange: "#EE7A2E"
  teal: "#2D7E73"
  blue: "#3F73B7"
  mustard: "#D8A93B"
  olive: "#6F7A2E"

typography:
  cover-hero:
    fontFamily: "Stardos Stencil, serif"
    fontWeight: 700
    lineHeight: 0.82
    letterSpacing: -0.015em
    textTransform: uppercase
  numeral-mega:
    fontFamily: "Stardos Stencil, serif"
    fontWeight: 700
    lineHeight: 0.8
  numeral-card-xl:
    fontFamily: "Stardos Stencil, serif"
    fontWeight: 700
    lineHeight: 0.85
    letterSpacing: -0.02em
  numeral-tablet:
    fontFamily: "Stardos Stencil, serif"
    fontWeight: 700
    lineHeight: 0.9
    letterSpacing: -0.02em
  numeral-stat:
    fontFamily: "Stardos Stencil, serif"
    fontWeight: 700
    lineHeight: 0.85
    letterSpacing: -0.02em
  section-headline:
    fontFamily: "Stardos Stencil, serif"
    fontWeight: 700
    lineHeight: 0.92
    letterSpacing: -0.005em
    textTransform: uppercase
  chart-headline:
    fontFamily: "Stardos Stencil, serif"
    fontWeight: 700
    lineHeight: 0.92
    letterSpacing: -0.01em
    textTransform: uppercase
  page-headline:
    fontFamily: "Stardos Stencil, serif"
    fontWeight: 700
    lineHeight: 0.92
    letterSpacing: -0.01em
    textTransform: uppercase
  quote-text:
    fontFamily: "Stardos Stencil, serif"
    fontWeight: 400
    lineHeight: 1.05
    letterSpacing: -0.005em
  quote-mark:
    fontFamily: "Bowlby One, Stardos Stencil, serif"
    fontWeight: 700
    lineHeight: 0.8
  numeral-process:
    fontFamily: "Stardos Stencil, serif"
    fontWeight: 700
    lineHeight: 0.9
  date-mark:
    fontFamily: "Stardos Stencil, serif"
    fontWeight: 700
    textTransform: uppercase
  card-headline:
    fontFamily: "Stardos Stencil, serif"
    fontWeight: 700
    lineHeight: 1.15
    textTransform: uppercase
    letterSpacing: -0.005em
  meta-headline:
    fontFamily: "Stardos Stencil, serif"
    fontWeight: 700
    lineHeight: 1.1
  card-h3:
    fontFamily: "Stardos Stencil, serif"
    fontWeight: 700
    lineHeight: 1.05
    textTransform: uppercase
    letterSpacing: 0.02em
  matrix-row:
    fontFamily: "Stardos Stencil, serif"
    fontWeight: 700
    lineHeight: 1.1
    textTransform: uppercase
    letterSpacing: 0.01em
  matrix-head:
    fontFamily: "Stardos Stencil, serif"
    fontWeight: 700
    textTransform: uppercase
    letterSpacing: 0.02em
  topbar:
    fontFamily: "Barlow Condensed, sans-serif"
    fontWeight: 800
    letterSpacing: 0.04em
    textTransform: uppercase
    lineHeight: 1
  super:
    fontFamily: "Barlow Condensed, sans-serif"
    fontWeight: 800
    letterSpacing: 0.12em
    textTransform: uppercase
  who-name:
    fontFamily: "Barlow Condensed, sans-serif"
    fontWeight: 700
    letterSpacing: 0.04em
    textTransform: uppercase
  attribution:
    fontFamily: "Barlow Condensed, sans-serif"
    fontWeight: 800
    letterSpacing: 0.08em
    textTransform: uppercase
  meta:
    fontFamily: "Barlow Condensed, sans-serif"
    fontWeight: 600
    letterSpacing: 0.06em
  section-eyebrow:
    fontFamily: "Barlow Condensed, sans-serif"
    fontWeight: 800
    letterSpacing: 0.14em
    textTransform: uppercase
  footer:
    fontFamily: "Barlow Condensed, sans-serif"
    fontWeight: 600
    letterSpacing: 0.08em
    textTransform: uppercase
  process-sub:
    fontFamily: "Barlow Condensed, sans-serif"
    fontWeight: 600
    letterSpacing: 0.06em
    textTransform: uppercase
  timeline-marker:
    fontFamily: "Barlow Condensed, sans-serif"
    fontWeight: 700
    letterSpacing: 0.08em
    textTransform: uppercase
  legend:
    fontFamily: "Barlow Condensed, sans-serif"
    fontWeight: 700
    letterSpacing: 0.06em
    textTransform: uppercase
  pill:
    fontFamily: "Barlow Condensed, sans-serif"
    fontWeight: 700
    letterSpacing: 0.08em
    textTransform: uppercase
  chart-axis:
    fontFamily: "Barlow Condensed, sans-serif"
    fontWeight: 600
    letterSpacing: 0.06em
  body-lg:
    fontFamily: "Inter, sans-serif"
    fontWeight: 400
    lineHeight: 1.4
  body:
    fontFamily: "Inter, sans-serif"
    fontWeight: 400
    lineHeight: 1.4
  body-sm:
    fontFamily: "Inter, sans-serif"
    fontWeight: 400
    lineHeight: 1.45
  body-xs:
    fontFamily: "Inter, sans-serif"
    fontWeight: 400
    lineHeight: 1.4

spacing:
  pad-x: 120px
  pad-y: 96px
  gap: 32px
  tablet-pad: 36px
  radius-tablet: 26px
  radius-pill: 999px

canvas:
  width: 1920px
  height: 1080px

components:
  tablet:
    borderRadius: 26px
    padding: "{spacing.tablet-pad}"
    background: "{colors.sienna} by default; .magenta, .teal or .mustard for the other fills"
    color: "{colors.paper} on sienna, magenta and teal; {colors.ink} on mustard"
    description: "The system's namesake container — a rounded rectangle holding a giant stencil numeral (.numeral, 240px) above a stencil headline and Inter body."
  pill-status:
    borderRadius: "{spacing.radius-pill}"
    padding: "4px 18px"
    typography: "{typography.pill}"
    description: "Uppercase Barlow Condensed pill used as a matrix cell value: teal=yes (the default), .mustard=partial, .magenta=no."
  num-mega:
    typography: "{typography.numeral-mega}"
    color: "{colors.orange}"
    description: "Giant 540px stencil numeral used as a section divider on a black field — the number IS the layout, with the section headline beside it."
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
/* Stencil & Tablet: Theme CSS for the 1920x1080 deck stage. Paste it whole into src/shared.css
   after shared/viewport-base.css (shared/html-template.md). */
:root {
    /* palette */
    --c-bone: #E2DCC9;
    --c-black: #000000;
    --c-ink: #0A0A0A;
    --c-paper: #F4EFE0;
    --c-sienna: #A06A3C;
    --c-magenta: #C73B7A;
    --c-orange: #EE7A2E;
    --c-teal: #2D7E73;
    --c-blue: #3F73B7;
    --c-mustard: #D8A93B;
    --c-olive: #6F7A2E;
    /* roles read by viewport-base.css */
    --stage-bg: var(--c-bone);
    --slide-bg: var(--c-bone);
    --ink: var(--c-ink);
    --ink-muted: rgba(10, 10, 10, 0.70);
    --accent: var(--c-sienna);
    --rule: var(--c-ink);
    /* fonts: Latin first, then Simplified Chinese, then generic */
    --font-display: 'Stardos Stencil', 'Noto Serif SC', serif;
    --font-body: 'Inter', 'Noto Serif SC', sans-serif;
    --font-label: 'Barlow Condensed', 'Noto Sans SC', sans-serif;
    /* type scale, stage px */
    --size-display: 168px;
    --size-title: 92px;
    --size-subtitle: 44px;
    --size-body: 30px;
    --size-label: 26px;
    --size-caption: 26px;
    --size-hero: 240px;
    --weight-display: 700;
    --weight-title: 700;
    --weight-body: 400;
    --leading-display: 0.85;
    --leading-title: 0.92;
    --leading-body: 1.5;
    --tracking-display: -0.015em;
    --tracking-title: -0.01em;
    --label-transform: uppercase;
    --label-tracking: 0.12em;
}
deck-stage h1, deck-stage h2 { text-transform: uppercase; }
:root:lang(zh) { --weight-display: 900; --weight-title: 900; }
deck-stage .eyebrow { font-weight: 800; }
deck-stage .tablet { padding: 36px; background-color: var(--accent); color: var(--c-paper); }
deck-stage .tablet.magenta { background-color: var(--c-magenta); }
deck-stage .tablet.teal { background-color: var(--c-teal); }
deck-stage .tablet.mustard { background-color: var(--c-mustard); color: var(--ink); }
deck-stage .numeral { font-family: var(--font-display); font-size: var(--size-hero); font-weight: 700; line-height: 0.85; }
deck-stage h3 { text-transform: uppercase; }
deck-stage .tablet { border-radius: 26px; }
deck-stage .pill-status { display: inline-block; padding: 4px 18px; border-radius: 999px; font-family: var(--font-label); font-size: var(--size-label); font-weight: 700; line-height: 1.2; letter-spacing: 0.08em; text-transform: uppercase; color: var(--c-bone); background-color: var(--c-teal); }
deck-stage .pill-status.mustard { color: var(--c-ink); background-color: var(--c-mustard); }
deck-stage .pill-status.magenta { background-color: var(--c-magenta); }
deck-stage .num-mega { font-family: var(--font-display); font-size: 540px; font-weight: 700; line-height: 0.8; letter-spacing: -0.02em; color: var(--c-orange); }
```


## Overview

Stencil & Tablet is a **poster-loud, type-led** presentation system. The premise is a single display face — Stardos Stencil — handling every headline, every numeral, every featured moment, with characteristic stencil ink-breaks giving each glyph a slightly-distressed industrial register. The supporting cast is Barlow Condensed (extra-heavy 600–900, uppercase, generous tracking) running eyebrows, labels, pills and the slide foot — and Inter handling the small set of body paragraphs that exist mostly to caption the loud type above them.

The visual logic is **color blocks as layout**. The bone-cream field (`{colors.bone}` — #E2DCC9) is the default page; on top of it sit rounded "tablet" cards in saturated retro-print colors — sienna brown, magenta pink, orange, teal, deep blue, mustard yellow, olive green. The accents are not pastels — they read as printed ink, slightly muted but unmistakably saturated. The cards do the work of dividing the canvas; you can identify a slide's structure from across the room because the color blocks tile geometrically. A dark-bone alternate (`{colors.black}` field with bone-colored type) appears on agenda-style and bold-statement slides.

The typographic register is **huge and uppercase**. Cover titles run at `--size-display` (168px). Numerals inside tablets at `--size-hero` (240px). Section dividers at 540px (yes, half the canvas in single-character height). Content headlines at `--size-title` (92px). The system's identity depends on running type at sizes that would be impossible on most decks — Stencil & Tablet uses scale as the primary expressive tool, with color as the secondary tool, and body text only as the supporting cast.

Depth is **flat with rounded chrome**. There are no drop shadows. No gradients. Tablets have a generous 26px radius and saturated fills, and that's the entire depth system. Inside cards and tables, dividers are 2px solid rules in ink — heavier than Soft Editorial's whisper-dashed rules because the system overall has more visual weight.

**Density philosophy: high and confident.** Stencil & Tablet is meant to feel filled. A typical slide covers most of its canvas in color blocks — tablets tile across, section numerals fill half the slide. The bone field is visible mostly as the 32px gaps between cards (`--gap`) and as the slide padding (`--pad-x` 120px, `--pad-y` 96px). A slide that feels broken in this system is one that's mostly empty bone — the design needs the color blocks to hold its identity. The exception is the section-divider slide, where a single 540px numeral against a dark field IS the design and the empty space is intentional.

**Key Characteristics:**
- Bone (`{colors.bone}`) field on most slides; black field with bone type on agenda-style and bold-divider slides.
- Stardos Stencil for every headline, every numeral, every featured stencil moment — the ink-break stencil glyphs are the system's identity.
- Barlow Condensed extra-heavy uppercase for eyebrows, labels and pills. Generous letter-spacing (0.08–0.12em).
- Inter for body — small role, supporting the loud type above.
- Seven-color accent palette (`{colors.sienna}`, `{colors.magenta}`, `{colors.orange}`, `{colors.teal}`, `{colors.blue}`, `{colors.mustard}`, `{colors.olive}`) plus paper (`{colors.paper}`) — used as full card fills.
- Tablet cards (`.tablet`, 26px radius, 36px padding) hold a giant stencil numeral above a stencil headline above Inter body. The numeral usually fills more than half the card height.
- Numerals run massive — section dividers at 540px (`.num-mega`), tablet numerals at 240px (`.numeral`).
- All headlines uppercase. All labels uppercase. Sentence case appears only in Inter body.
- No drop shadows, no gradients — flat blocks of color with rounded corners.

## Colors

### Palette

- **Bone** (`{colors.bone}` — #E2DCC9): The default page field. A warm cream with a slight green-grey undertone — reads as canvas, kraft paper, or a slightly-aged poster.
- **Black** (`{colors.black}` — #000000): The dark field. True black, used for agenda-style and section-divider slides where the type inverts to bone.
- **Ink** (`{colors.ink}` — #0A0A0A): Near-black for text on light surfaces. Slightly softer than pure black to read as ink rather than digital.
- **Paper** (`{colors.paper}` — #F4EFE0): A lighter cream than bone, used for cards that need to sit "lighter" against the bone field (comparison tables, chart frames) and for the text on sienna, magenta and teal tablets.
- **Sienna** (`{colors.sienna}` — #A06A3C): Warm brown-orange. The earthiest of the accents and the default tablet fill — process steps, principle cards.
- **Magenta** (`{colors.magenta}` — #C73B7A): Saturated retro pink-red. The loudest warm accent — covers, quotes, statements, matrix "no" pills.
- **Orange** (`{colors.orange}` — #EE7A2E): Bright orange. The system's most-used accent — section dividers, principle cards, stat cards.
- **Teal** (`{colors.teal}` — #2D7E73): Deep blue-green. The cool counterpart to orange — process cards, matrix "yes" pills, chart accents.
- **Blue** (`{colors.blue}` — #3F73B7): Mid-tone process blue. Used for fifth-step process cards and cool variety.
- **Mustard** (`{colors.mustard}` — #D8A93B): Saturated yellow-orange. Callout tablets, stat cards, matrix "partial" pills.
- **Olive** (`{colors.olive}` — #6F7A2E): Muted yellow-green. The least-used accent, reserved for variety in seven-up palettes or sixth-position cards.

### Defaults

- **Default page field**: `{colors.bone}` for content slides; `{colors.black}` for agenda-style, section-divider, stats-headline and quote slides.
- **Default primary text color**: `{colors.ink}` on bone/paper/light-accent surfaces; `{colors.bone}` on black/teal/blue/dark accent surfaces.
- **Default text color on each tablet**: the `.tablet` sets `{colors.paper}` text on its sienna default and on `.tablet.magenta` and `.tablet.teal`, and `{colors.ink}` on `.tablet.mustard`.
- **Default accent for sections (single-color moments)**: `{colors.orange}` — the system's loudest, most-used accent.
- **Default accent for warm color moments**: `{colors.magenta}` or `{colors.orange}`.
- **Default accent for cool color moments**: `{colors.teal}`.
- **Default accent for a callout**: `{colors.mustard}`.
- **Default text-on-fill rule**: text never inverts to white. Light text on dark fills is always `{colors.bone}` or `{colors.paper}`, never white.

### Matrix Pill Color Conventions

Inside comparison matrices, status pills (`.pill-status`) follow a fixed convention:
- `{colors.teal}` fill with bone text = yes / affirmative (the plain `.pill-status`)
- `{colors.mustard}` fill with ink text = partial / qualified (`.pill-status.mustard`)
- `{colors.magenta}` fill with bone text = no / negative (`.pill-status.magenta`)

Outside the matrix, accents are interchangeable. A process card can be magenta or teal without conveying yes/no — color is decorative there, not semantic.

## Typography

### Font Family

Stencil & Tablet runs **three families** plus one display-only specialist:

- **Stardos Stencil** (`{typography.cover-hero.fontFamily}`) — a single-weight (700, with a 400 for quotes) stencil display face. The ink-break gaps in every glyph are the system's identity. Used for every headline, every numeral, every featured stencil moment from the 44px card headline all the way up to the 540px section numeral.
- **Bowlby One** — a single-purpose extra-heavy display face used only for the quote-mark glyph of the quote slide. The face has a different visual register (fatter, more solid) than Stardos Stencil and is reserved for that one element.
- **Barlow Condensed** (`{typography.topbar.fontFamily}`) — a tall narrow grotesque at weights 500–900. Carries every eyebrow, every label, every pill, the slide foot and its counter. The condensed width and heavy weights let it pack tight uppercase rows at `--size-label` (26px).
- **Inter** (`{typography.body.fontFamily}`) — a humanist grotesque at weights 400–600. Reserved for body paragraphs and card body copy at `--size-body` (30px). Inter is the system's "quiet" voice — used for sentence-case prose where Barlow would be too loud.

The emotional split is: Stardos = scale and signage; Barlow = metadata and labels; Inter = body; Bowlby = the quote-mark glyph only.

### Type Scale

| Role | Size | Family | Weight | Use |
|---|---|---|---|---|
| `.num-mega` | 540px | Stardos Stencil | 700 | Section-divider numeral that fills half the slide |
| `.numeral` | `--size-hero` (240px) | Stardos Stencil | 700 | The numeral inside a tablet card |
| Quote mark | `--size-hero` (240px) | Bowlby One | 400 | Opening quote glyph on the quote slide |
| `h1` | `--size-display` (168px) | Stardos Stencil uppercase | 700 | Cover title; section-divider headline |
| `.step-num` | `--size-display` (168px) | Stardos Stencil | 700 | Step ordinal at the top of each step |
| `h2` | `--size-title` (92px) | Stardos Stencil uppercase | 700 | Standard slide headline; chart headline |
| `.card-figure` | `--size-title` (92px) | Stardos Stencil | 700 | Statistical figure at the head of a card |
| `h3` | `--size-subtitle` (44px) | Stardos Stencil uppercase | 700 | Headline inside a tablet or card |
| `.lead`, `.subtitle` | `--size-subtitle` (44px) | Inter | 400 | Standfirst under a headline |
| Body (`p`, `li`) | `--size-body` (30px) | Inter | 400 | Every body paragraph, on the slide and inside tablets and cards |
| `.eyebrow` | `--size-label` (26px) | Barlow Condensed uppercase | 800 | Section name above a headline; the superscript label above a cover title |
| `.label`, `.attribution` | `--size-label` (26px) | Barlow Condensed uppercase | 400 | Meta labels, legends, quote attribution |
| `.pill-status` | `--size-label` (26px) | Barlow Condensed uppercase | 700 | Pill label inside a matrix cell |
| `.slide-foot`, `.caption`, counter | `--size-caption` (26px) | Barlow Condensed | 400 | The slide's foot line (date, deck name, source) and the slide counter |

The metric layout's `.big-number` is 1.6 × `--size-display` and the quote layout's blockquote is 1.45 × `--size-subtitle`, both in Stardos Stencil.

### Defaults

- **Default size for a primary section headline**: `h2` at `--size-title` (92px) on standard and chart slides; `h1` at `--size-display` (168px) on section-divider slides.
- **Default size for a cover hero**: `h1` at `--size-display` (168px).
- **Default size for a featured numeral inside a tablet**: `.numeral` at `--size-hero` (240px); `.num-mega` (540px) for section dividers.
- **Default size for a statistical numeral**: the metric layout's `.big-number`, or a `.card-figure` (`--size-title`, 92px) inside a card.
- **Default size for body**: `--size-body` (30px), inside cards and on the open slide alike.
- **Default size for any label, pill, or legend**: `--size-label` (26px); the slide foot and counter at `--size-caption` (26px).
- **Default headline color**: `{colors.ink}` on light fills, `{colors.bone}` on dark fills.

When unsure of a headline size, pick `h2` at `--size-title` (92px) — the workhorse size for content slides.

### Signature Treatments

These treatments are **non-optional whenever the corresponding element type is used**:

- **Every headline is uppercase.** The Theme CSS uppercases `h1`, `h2` and `h3`; Stardos Stencil at any size, in any context, runs uppercase. Sentence-case stencil text does not exist in this system.
- **Every eyebrow, label and pill is uppercase Barlow Condensed with open letter-spacing** (the theme's 0.12em on eyebrows and labels, 0.08em on pills). Barlow Condensed without tracking reads as broken.
- **Numerals are always Stardos Stencil at weight 700** — never weight 400, never a different face. Even small numerals in a comparison table follow the convention.
- **The 540px section-divider numeral (`.num-mega`) always renders in a saturated accent on a dark (`{colors.black}` or near-black) field**, typically `{colors.orange}` or `{colors.magenta}`. A 540px numeral on a light field breaks the section-divider register.
- **Tablet cards always carry a numeral above their headline.** A tablet without a numeral is not a tablet — it's a generic card. The numeral is the tablet's defining feature.
- **Stat numerals carry their unit (% sign, ×, K, M) as a smaller Barlow Condensed suffix at vertical-align top.**
- **Body in Inter is always sentence case.** Uppercasing Inter breaks the contrast that lets it read as the "quiet voice."
- **The quote slide always uses Bowlby One for the quote-mark glyph (not Stardos Stencil).** The chunkier face is non-negotiable for that one element.

### Typography Principles

The face ladder is fixed: Stardos for stencil display and numerals; Barlow for uppercase labels and pills; Inter for sentence-case body; Bowlby for the single quote-mark application. Crossing the rails — e.g., using Stardos for body, or using Inter uppercase for labels — breaks the typographic register.

Line-height runs tight at display scale (0.85 on `h1` and numerals, 0.92 on `h2`, 0.8 on `.num-mega`) and opens to 1.5 on body. Letter-spacing on stencil headlines is slightly negative (–0.01 to –0.015em) at large sizes; labels run with generous positive tracking (0.08–0.12em). The section numeral uses –0.02em.

Bold within body is not used. Strong tags inside Inter remain at weight 400; emphasis is achieved by switching to Barlow Condensed uppercase, not by bolding Inter.

## Layout

### Canvas System

Stencil & Tablet is laid out on the fixed 1920×1080 `<deck-stage>`. Each slide is a flex column inside the base padding — `--pad-y` (96px) top and bottom, `--pad-x` (120px) left and right — with `--gap` (32px) between its blocks and between cards. A content slide names its layout with `data-layout` and viewport-base.css arranges its parts; the Theme CSS restyles the parts, never the layout.

### Padding and Gap Scale

| Token | Value | Use |
|---|---|---|
| `--pad-x` | 120px | Slide left/right inset |
| `--pad-y` | 96px | Slide top/bottom inset |
| `--gap` | 32px | Gap between blocks and between cards in a row or grid |
| `.tablet` padding | 36px | Padding inside a tablet card |

### Chrome Frame

A standard slide carries two pieces of chrome, both in its flow:

- **Eyebrow** — the section name as an `.eyebrow` above the headline: uppercase Barlow Condensed 800 at `--size-label` (26px), in sienna.
- **Slide foot** — a `.slide-foot` at the bottom: the date or deck name on the left, the slide counter marker on the right, Barlow Condensed at `--size-caption` (26px) in 70% ink.

The cover, agenda, section-divider, quote and CTA slides typically omit the eyebrow — those layouts carry their own top labels (the cover's superscript eyebrow, the section-divider's numeral).

## Depth and Elevation

Stencil & Tablet is **flat by design**. There are no drop shadows. No box-shadows. No gradients. Depth comes entirely from:

- **Color blocks** — saturated accent fills against the bone field. A magenta tablet next to a teal tablet reads as two distinct surfaces because the colors carry the separation.
- **Rounded chrome** — the 26px radius of every tablet softens the form and lets the eye read "tablet" rather than "rectangle."
- **Tablet stack order** — tablets are flat siblings, never stacked. No card sits on top of another card.

## Shapes and Treatment

### Border Radius

| Value | Use |
|---|---|
| 999px (pill) | Status pills (`.pill-status`: yes / partial / no) |
| 26px | Tablet cards (`.tablet`) |
| 12px | Plain cards (`.card`, from viewport-base.css) |
| 0 (square) | Chart plot box edges (the 2px solid black plot frame) and comparison table rules |

Cards are rounded. Square corners appear only on chart plot frames, where the geometry of the axis lines demands it.

### Border Weights

- **2px solid `{colors.ink}`** — the theme's `--rule`: the rules between the rows of the comparison table and the split layout's evidence, chart plot frames (left and bottom edges of the chart area), column h3 underlines.
- **4px solid sienna** — the top rule of each step in the steps layout (viewport-base.css, in `--accent`).

### Decorative Element Types

**Tablet card** — the system's namesake container, `.tablet`: a 26px rounded card with 36px padding holding a `.numeral` (240px) above a stencil `h3` above Inter body. The numeral fills the upper half of the card; the headline and body sit at the bottom via `margin-top: auto`. Its fill is sienna, or `.tablet.magenta`, `.tablet.teal`, `.tablet.mustard`; its text is paper, ink on mustard.

**Section-divider numeral** — `.num-mega`, a 540px stencil numeral in `{colors.orange}` (or magenta) on a black field, paired with a Barlow eyebrow and an `h1` stencil headline. The numeral IS the layout.

**Status pill** — `.pill-status`, a fully rounded (999px) pill with uppercase Barlow text at `--size-label` (26px), 4px 18px padding. Color-coded for matrix status (teal / `.mustard` / `.magenta`).

**Comparison table** — the compare layout's table: 2px ink rules between rows, the head row in stencil type, row labels in Barlow Condensed. Status cells contain pills.

**Process steps** — the steps layout: each step opens with a stencil `.step-num` under a 4px sienna rule, then an uppercase stencil `h3` and Inter body.

**Quote slide** — a magenta-filled slide whose quote layout sets a Bowlby One quote mark at `--size-hero` (240px) above the stencil quote text.

**Stat suffix** — a smaller Barlow Condensed 800 superscript, vertical-align top, sitting beside a stencil figure. Standard units (% sign, ×, K, M).

## Do's and Don'ts

### Do

- Set every headline in Stardos Stencil uppercase at weight 700, regardless of size. The stencil ink-break glyphs are the system's identity.
- Use Barlow Condensed extra-heavy (600–900) uppercase for every eyebrow, label and pill — with open letter-spacing.
- Render numerals huge — tablets at 240px, section dividers at 540px. Scale is the system's primary expressive tool.
- Tile cards in saturated accents (sienna, magenta, orange, teal, blue, mustard, olive) across the bone field. Color blocks ARE the layout.
- Keep the tablet's 26px radius. Square corners on cards break the tablet register.
- Pair stencil headlines and numerals with Inter body — the loud/quiet contrast is the typographic rhythm.
- Use `{colors.bone}` or `{colors.paper}` (not white) for text on dark fills. The light-on-dark inversion is the system's only color inversion and white would clash.
- Apply the matrix pill convention (teal / mustard / magenta) consistently — yes / partial / no. The convention earns its weight by appearing repeatedly.
- Use Bowlby One for the quote-mark glyph on the quote slide. It's the only place that face appears.
- Open a standard slide with its `.eyebrow` and close it with its `.slide-foot`, in the slide's own flow.

### Don't

- Don't lowercase a stencil headline. Stardos Stencil at any scale is uppercase only.
- Don't render labels or pills in sentence case. Barlow Condensed in this system is always uppercase.
- Don't add drop shadows or gradients. The system is flat blocks of saturated color.
- Don't square the corners on tablets or pills. Tablets are 26px; pills are 999px.
- Don't invert text to pure white on dark fills. Use `{colors.bone}` or `{colors.paper}` — the off-white keeps the system tied to its bone/paper register.
- Don't use Inter for headlines or labels. Inter is the body voice; it never leads.
- Don't use Stardos Stencil for body paragraphs. The stencil face at body scale (`--size-body`, 30px) becomes hard to read — Inter is the body voice for a reason.
- Don't introduce an eighth accent color. The seven-accent palette plus bone/black/paper is closed.
- Don't use the section-divider 540px numeral on a light field. The mega-numeral pattern lives on dark fields only.
- Don't crowd cards closer than the 32px `--gap`. The bone field visible between cards is structural.

## Responsive Behavior

The deck stage scales, navigates and prints the slides; draw none of this.

## CJK & International Content

### Recommended Chinese Pairing

| Role | Latin face (default) | Chinese face | Weight | Notes |
|---|---|---|---|---|
| Display / Cover hero / Section divider | Stardos Stencil 700 uppercase | 思源宋体 / Noto Serif SC | 900 | Stardos Stencil's industrial signage register translates best to Noto Serif SC at the heaviest weight (900) — Song-style strokes carry equivalent visual mass at 120–540px scale. |
| Numerals (tablet, stat, mega) | Stardos Stencil 700 | 思源宋体 / Noto Serif SC | 900 | Chinese numerals (一二三四五 or 〇一二三四) rendered in NSC 900 hold their weight against accent fills. Latin/Arabic digits inside Chinese decks should stay in Stardos for the stencil break. |
| Chrome / metadata / pill | Barlow Condensed 800 uppercase | 思源黑体 / Noto Sans SC | 700–900 | Barlow Condensed has no condensed CJK equivalent on CDN — fall back to Noto Sans SC heavy. Use tighter `font-stretch` is not available; rely on shorter labels. |
| Body | Inter 400 | 思源宋体 / Noto Serif SC | 400 | NSC body matches the loud/quiet contrast; the serif body softens the industrial register slightly but stays legible. |

### Mixed-Content Strategy

This template uses **Strategy A**: replace the Latin display face entirely with the CJK display face for any element rendering Chinese characters. Stardos Stencil's ink-break gaps are physically tied to the Latin alphabet's stroke topology — there is no Chinese stencil face on CDN that reproduces the effect, and forcing Stardos to display CJK either fails (no glyph coverage) or renders an ugly fallback. Replace the entire `font-family` with Noto Serif SC 900 for any Chinese-content element.

```css
font-family: 'Noto Serif SC', 'Stardos Stencil', serif;  /* display / headlines — CJK first */
font-family: 'Noto Sans SC', 'Barlow Condensed', sans-serif;  /* chrome / pills — heavy weights only */
font-family: 'Noto Serif SC', 'Inter', sans-serif;  /* body */
```

Putting NSC first in the stack means Chinese characters render in NSC and any Latin/numeric content mixed inside the same element also gets NSC, which loses the stencil register for mixed lines. **Recommendation**: for cover slides with mixed-script headlines (e.g., `STUDIO 工作室`), split into two `<span>` elements — one in Stardos for the Latin word, one in NSC 900 for the Chinese phrase, sized so the visual weight matches (NSC 900 at the same px renders slightly heavier than Stardos 700).

### Loading

The font links of this system. Copy them into the deck's `<head>` unchanged
(`shared/html-template.md`); the renderer caches and inlines them. They load every Latin and
Simplified Chinese family the Theme CSS names.

```html
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link href="https://fonts.googleapis.com/css2?family=Stardos+Stencil:wght@400;700&family=Bowlby+One&family=Barlow+Condensed:wght@500;600;700;800;900&family=Inter:wght@400;500;600&family=Noto+Serif+SC:wght@400;500;700;900&family=Noto+Sans+SC:wght@400;500;700;900&display=swap" rel="stylesheet">
```

### Universal CJK Adjustments

Apply on any element rendering Chinese content (typically scope via `:lang(zh)` or `<span lang="zh">`):

- **Line-height**: body 1.75–1.85 (Stencil & Tablet's 1.4 Inter-default is too tight for CJK strokes); display 1.15–1.25 (looser than Latin 0.8–0.92 because CJK glyphs at 240–540px need vertical breathing room or strokes collide).
- **Letter-spacing**: 0 on CJK. Stencil & Tablet's negative tracking on Latin display (-0.005 to -0.02em) and positive tracking on Barlow chrome (0.04–0.14em) are both wrong for Chinese — CJK glyphs are pre-spaced; tracking creates either overlap or unnatural gaps.
- **Text-transform**: no uppercase on CJK. Stencil & Tablet uppercases nearly everything in Latin; on Chinese this is a no-op but ensure no parent rule attempts it (some browsers may render unpredictably).
- **Full-width punctuation**: use `，。：；！？` (full-width) not `,.:;!?` (half-width). The full-width forms include their own surrounding whitespace and align to the CJK em-box.
- **No period on display headlines**: Chinese headlines drop the terminal `。` — the headline's visual closure is enough.
- **Pangu spacing (盘古之白)**: insert a thin space between CJK and adjacent Latin/numerals. Write `使用 Claude` not `使用Claude`; `2024 年` not `2024年`. Especially important in this system since Stardos numerals frequently sit beside Chinese labels.
- **One font per sentence**: don't mix NSC and Noto Sans SC inside a single line. The serif/sans switch should happen at element boundaries, not mid-phrase.

### Aesthetic Notes for This System

Noto Serif SC 900 against a saturated accent fill (magenta, orange, teal) reproduces the poster-loud register of the system well — the heavy Song strokes have similar visual mass to Stardos Stencil's chunky stencil glyphs. The system's identity (industrial signage / municipal stencil) shifts slightly toward "Chinese newspaper headline" in CJK, which is a related but distinct register; for projects where the industrial stencil feel is essential, lean on Stardos for Latin words and accept that pure-Chinese headlines will read as authoritative newspaper-poster type rather than skate-deck stencil.

The matrix pill convention (teal=yes, mustard=partial, magenta=no) translates directly — replace the uppercase Barlow text inside pills with NSC 700 sentence-case Chinese labels (`是` / `部分` / `否`). Pill width may grow to accommodate Chinese (single-character labels are tightest); keep the 999px radius and accept slightly wider pills.

The 540px section-divider numeral pattern is one of the system's strongest moments and works beautifully with Chinese — `一` `二` `三` rendered at 540px NSC 900 against the black field carries equal visual authority to Stardos at the same size. For two-digit numerals, NSC 900 will be narrower than Stardos at the same px, so consider setting them a little larger to maintain the "numeral fills the canvas" register.

### Known CJK Gap

- Barlow Condensed has no condensed CJK equivalent. The system's uppercase-heavy-condensed-tracked chrome aesthetic cannot be reproduced; Noto Sans SC 900 is the closest fallback but lacks the condensed proportion. Accept that Chinese chrome will feel slightly wider than Latin chrome.
- Bowlby One is Latin-only and lives in a single place (the quote mark of the quote slide, at `--size-hero`, 240px). For Chinese quote panels, replace with `「` (full-width left corner bracket) or `『` rendered in NSC 900 at `--size-hero` (240px) in the original `{colors.magenta}` or `{colors.teal}` — this is the conventional Chinese quote-opening glyph and reads correctly without the Bowlby weight.
- Stardos Stencil is a single weight (700). NSC ships with 400, 500, 700, 900; the system specifies weight 700 for everything in Stardos, but for CJK you should use NSC 900 to match visual mass — the spec's "weight 700" is a Latin convention that doesn't apply.
- The pill convention's `letter-spacing: 0.04–0.14em` is meaningless on CJK and should be zeroed for any Chinese pill content.

## Iteration Guide

1. Any new headline uses Stardos Stencil uppercase at weight 700. The stencil ink-break is the system's most recognizable trait.
2. Any new card is a `.tablet` (26px radius) in a saturated accent fill from the seven-color palette. The tablet form factor is the default container.
3. Any new tablet must include a stencil numeral above its headline. A tablet without a numeral is just a card.
4. Any new label, pill, or legend uses uppercase Barlow Condensed at weight 600–900 with open letter-spacing.
5. Any new body paragraph uses Inter at `--size-body` (30px). Inter is the system's only sentence-case face.
6. Status pills inside matrix layouts follow the fixed color convention (teal / mustard / magenta). Don't invent new statuses with new colors — extend by reusing the existing palette.
7. Numerals always run weight 700. Smaller weight stencil numerals break the system.
8. Cool fills (teal, blue, black) flip text to `{colors.bone}` or `{colors.paper}`. Mustard, paper and bone stay with `{colors.ink}`.
9. Section-divider slides use the `.num-mega` numeral + `h1` headline + black-field pattern. Don't compress section dividers into smaller frames — the scale IS the divider.
10. The bone field visible between and around cards is structural. Don't shrink it to fit more content; if content doesn't fit, reduce content.

## Known Gaps

- All four font families (Stardos Stencil, Bowlby One, Barlow Condensed, Inter) load from Google Fonts. If fonts fail, fallbacks (serif, sans-serif, Helvetica, Arial) lose the stencil and condensed personality entirely.
- Stardos Stencil is a single-weight typeface — there is no weight axis. The system uses font-weight: 700 as a label but the face actually has only one weight; specifying 400 in the quote-text token renders nearly identically.
- Bowlby One appears in exactly one place (the quote mark). It is a heavyweight asset for a single glyph; if the quote slide is unused, Bowlby One is dead weight in the font load.
- Charts are drawn by the slide itself (inline SVG); data updates require recomputing point positions.
- The seven-accent palette doesn't strictly map colors to semantic roles outside the matrix. Decks may follow loose conventions (orange = primary, teal = secondary) but the system doesn't enforce them.
- The Theme CSS styles three tablet fills besides the sienna default (magenta, teal, mustard); a tablet in orange, blue or olive sets its fill and text color in the slide's own CSS.
