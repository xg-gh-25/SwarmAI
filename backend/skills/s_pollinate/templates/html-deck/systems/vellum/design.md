---
version: alpha
name: Vellum
register: editorial
description: An essay-pinned-to-a-wall presentation system — a single monochromatic field of deep periwinkle (#2A3870) with warm chartreuse-yellow type (#E8D85C) floating centered on it, every slide. Italic Cormorant Garamond carries every headline at all sizes — the italic serif is the personality, against the bold colorfield. DM Sans handles body in a quiet supporting role. Courier Prime mono provides the typed annotation voice — appearing as a "pin-note" attribution sitting in the bottom-left corner of every slide. The mood is gallery exhibition wall meets archive folder — quiet, monochromatic, deeply still. One color, two warm typefaces, zero motion.

colors:
  navy: "#2A3870"
  navy-alt: "#343F80"
  navy-deep: "#1F2858"
  navy-mid: "#34407A"
  yellow: "#E8D85C"
  yellow-2: "rgba(232,216,92,0.62)"
  yellow-3: "rgba(232,216,92,0.32)"
  emphasis-yellow: "#F5E168"
  teal: "#3A7878"
  border: "rgba(232,216,92,0.20)"

color-aliases:
  c-bg: navy
  c-bg-alt: navy-alt
  c-bg-light: navy
  c-fg: yellow
  c-fg-2: yellow-2
  c-fg-3: yellow-3
  c-fg-light: yellow
  c-emphasis: emphasis-yellow
  c-accent: teal
  c-border: border

typography:
  display:
    fontFamily: "Cormorant Garamond, Noto Serif SC, Georgia, serif"
    fontWeight: 400
    fontStyle: italic
    lineHeight: 0.92
    letterSpacing: -0.01em
  h1:
    fontFamily: "Cormorant Garamond, Noto Serif SC, Georgia, serif"
    fontWeight: 400
    fontStyle: italic
    lineHeight: 0.95
    letterSpacing: -0.01em
  h2:
    fontFamily: "Cormorant Garamond, Noto Serif SC, Georgia, serif"
    fontWeight: 400
    fontStyle: italic
    lineHeight: 1.05
  h3:
    fontFamily: "Cormorant Garamond, Noto Serif SC, Georgia, serif"
    fontWeight: 500
    fontStyle: italic
    lineHeight: 1.15
  quote-text:
    fontFamily: "Cormorant Garamond, Noto Serif SC, Georgia, serif"
    fontWeight: 400
    fontStyle: italic
    lineHeight: 1.25
  quote-mark:
    fontFamily: "Cormorant Garamond, Noto Serif SC, Georgia, serif"
    fontWeight: 400
    fontStyle: italic
    lineHeight: 0.6
    color: "{colors.teal}"
  stat-value:
    fontFamily: "Cormorant Garamond, Noto Serif SC, Georgia, serif"
    fontWeight: 400
    fontStyle: italic
    lineHeight: 1
    letterSpacing: -0.02em
  lead:
    fontFamily: "DM Sans, Noto Sans SC, system-ui, sans-serif"
    fontWeight: 400
    lineHeight: 1.6
  body:
    fontFamily: "DM Sans, Noto Sans SC, system-ui, sans-serif"
    fontWeight: 400
    lineHeight: 1.65
  caption:
    fontFamily: "DM Sans, Noto Sans SC, system-ui, sans-serif"
    fontWeight: 400
    lineHeight: 1.5
  label:
    fontFamily: "Courier Prime, Courier New, monospace"
    fontWeight: 400
    letterSpacing: 0.06em
  pin-note:
    fontFamily: "Courier Prime, Courier New, monospace"
    fontWeight: 500
    lineHeight: 1.5
    color: "{colors.teal}"
    letterSpacing: 0.01em
  bar-val:
    fontFamily: "Courier Prime, Courier New, monospace"
    fontWeight: 400
    lineHeight: 1



components:
  pin-annotation:
    position: "absolute bottom-left: --pad-x from the left, 0.9 × --pad-y from the bottom, max-width 422px"
    typography: "{typography.pin-note}"
    color: "{colors.teal}"
    description: "The system's signature element — a small stack of Courier Prime mono lines in dusty teal, sitting in the bottom-left of every slide. Holds the slide counter (the `<span data-slide-counter><span data-slide-number='2'></span> / <span data-slide-total='2'></span></span>` marker), a short pinned label (.pin-note), and an optional second pin note. Functions as the 'tag stuck to the wall.'"
  kicker:
    typography: "{typography.label}"
    color: "{colors.teal}"
    description: "Small Courier Prime mono label in dusty teal, sits above a headline as a section marker."
  rule:
    width: 28px
    height: 2px
    background: "{colors.teal}"
    description: "A 28px hairline accent rule in dusty teal, used as a small kicker separator."
  quote-mark:
    typography: "{typography.quote-mark}"
    color: "{colors.teal}"
    description: "A large italic Cormorant Garamond opening quote glyph in dusty teal, sitting centered above a centered pull-quote. The teal color is the system's only large-graphic accent."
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
/* Vellum: Theme CSS for the 1920x1080 deck stage. Paste it whole into src/shared.css
   after shared/viewport-base.css (shared/html-template.md). */
:root {
    /* palette */
    --c-navy: #2A3870;
    --c-navy-alt: #343F80;
    --c-navy-deep: #1F2858;
    --c-navy-mid: #34407A;
    --c-yellow: #E8D85C;
    --c-yellow-2: rgba(232,216,92,0.62);
    --c-yellow-3: rgba(232,216,92,0.32);
    --c-emphasis-yellow: #F5E168;
    --c-teal: #3A7878;
    --c-border: rgba(232,216,92,0.20);
    /* roles read by viewport-base.css */
    --stage-bg: var(--c-navy-deep);
    --slide-bg: var(--c-navy);
    --ink: var(--c-yellow);
    --ink-muted: var(--c-yellow-2);
    --accent: var(--c-teal);
    --accent-ink: var(--c-emphasis-yellow);
    --rule: var(--c-border);
    /* fonts: Latin first, then Simplified Chinese, then generic */
    --font-display: 'Cormorant Garamond', 'LXGW WenKai', serif;
    --font-body: 'DM Sans', 'Noto Serif SC', sans-serif;
    --font-label: 'Courier Prime', 'Noto Sans SC', monospace;
    /* type scale, stage px */
    --size-display: 160px;
    --size-title: 88px;
    --size-subtitle: 44px;
    --size-body: 30px;
    --size-label: 24px;
    --size-caption: 24px;
    --size-hero: 200px;
    --weight-display: 400;
    --weight-title: 400;
    --weight-body: 400;
    --leading-display: 0.95;
    --leading-title: 1.05;
    --leading-body: 1.65;
    --tracking-display: -0.01em;
    --tracking-title: 0;
    --label-transform: none;
    --label-tracking: 0.06em;
}
deck-stage h1, deck-stage h2 { font-style: italic; }
deck-stage :is(h1, h2):lang(zh) { font-style: normal; }
deck-stage .pin-note { font-family: var(--font-label); font-size: var(--size-label); color: var(--accent); }
deck-stage [data-slide-counter] { color: var(--accent); }
deck-stage .stat { font-family: var(--font-display); font-size: var(--size-hero); line-height: 1; letter-spacing: -0.02em; }
/* the signature tag of every slide: <div class="pin-annotation"> holding the slide counter and 1-2 .pin-note lines, anywhere in the section */
deck-stage .pin-annotation { position: absolute; left: var(--pad-x); bottom: calc(var(--pad-y) * 0.9); max-width: 422px; display: flex; flex-direction: column; gap: 4px; font-family: var(--font-label); font-size: var(--size-label); font-weight: 400; line-height: 1.5; letter-spacing: 0.01em; color: var(--accent); }
deck-stage .quote-mark { font-family: var(--font-display); font-style: italic; font-weight: 400; font-size: 134px; line-height: 0.6; color: var(--accent); text-align: center; }
deck-stage h3 { font-style: italic; font-weight: 500; }
deck-stage blockquote, deck-stage .stat { font-style: italic; }
deck-stage :is(h3, blockquote, .stat):lang(zh) { font-style: normal; }
deck-stage :is(h1, h2) em { font-style: normal; font-weight: 600; color: var(--c-emphasis-yellow); }
deck-stage .kicker { font-family: var(--font-label); font-size: var(--size-label); letter-spacing: 0.1em; color: var(--accent); }
deck-stage .rule { width: 28px; height: 2px; background-color: var(--c-teal); }
deck-stage ol:not([class]) > li::marker { font-family: var(--font-label); font-size: var(--size-label); color: var(--accent); }
```


## Overview

Vellum is a **monochromatic essay-on-a-wall** presentation system. The visual premise is severe and tender at once: every slide is the same deep periwinkle navy field (`{colors.navy}` — #2A3870), with warm chartreuse-yellow type (`{colors.yellow}` — #E8D85C) floating on it. There is no alternate surface. There is no light/dark theme. There is no second background color. The field is the constant; the type and a single small annotation in the bottom-left corner are everything else.

The typographic premise is **italic serif as personality**. Cormorant Garamond runs every headline at every scale — h1 through h3, the quote, the stat — in italic at weight 400 (500 on h3). The italic serif at large scale against the bold periwinkle field reads as gallery wall text: personal, considered, slightly intimate. DM Sans steps in for body and lead paragraphs in a quiet supporting role; the body is meant to recede so the italic serif headlines lead the eye. Courier Prime monospace plays the most distinctive role: it carries the pin-note — a small stack of typed-attribution lines that sits in the bottom-left corner of every slide (`.pin-annotation`). The pin-note in dusty teal looks like a typewriter label pinned to the wall beside the framed essay; it's the system's signature.

The color philosophy is **one field, two accents**. The field is `{colors.navy}`. Type is `{colors.yellow}` at full opacity for primary, 62% for secondary, 32% for tertiary. The first accent is `{colors.emphasis-yellow}` (#F5E168) — a brighter yellow used only for `<em>` emphasis inside italic headlines and for small accent labels (`.eyebrow`, `.label`). The second accent is `{colors.teal}` (#3A7878) — a dusty desaturated teal used only for: the large quote-mark glyph, the pin-note text and the slide counter, kickers, the 28px accent rule, and list counter markers. The teal is the only non-yellow visible color in the system, and it appears in carefully limited contexts.

Depth is **flat and still**. There are no drop shadows. No rounded corners. No gradients. Borders are 2px rules at 20% yellow opacity (`--rule`) — barely visible, present mostly as faint structural marks rather than dividers. The system is, by design, completely still.

**Density philosophy: sparse and centered.** Vellum slides are pinned essays — each slide holds a small amount of content with significant breathing room above, below, and to the sides. A statement slide is one short headline on the field. A cover is a kicker, a display title, a lead sentence, and the pin-note in the corner — that's it. A list slide is a few numbered items in a narrow column. The system reads as broken when crowded; the empty navy field around the content is structural, not negative space. It's wall.

**Key Characteristics:**
- Single monochromatic field — `{colors.navy}` (deep periwinkle) — on every slide. No light theme, no inversion.
- Italic Cormorant Garamond for every headline, every numeral, every featured serif moment.
- DM Sans for body and lead paragraphs; Courier Prime mono for labels, captions and the pin-note signature.
- Yellow type (`{colors.yellow}`) is the primary; brighter `{colors.emphasis-yellow}` is the only `<em>` color inside headlines.
- Dusty teal (`{colors.teal}`) is the second accent — used only for the large quote-mark glyph, the pin-note text and counter, kickers, the 28px rule, and list counter markers.
- The `.pin-annotation` (Courier Prime mono lines in dusty teal in the bottom-left corner of every slide) is the system's signature element.
- The sparse slides (cover, statement, quote, closing) center their text; content layouts keep content to a narrow share of the canvas.
- Faint 2px rules at 20% yellow opacity; otherwise no borders, no shadows, no elevation.
- Zero motion: nothing on a slide animates. The system is meant to be still.
- Italic is structural, not decorative: serif italic at display scale is the system's identity, never the upright roman.

## Colors

### Palette

- **Navy** (`{colors.navy}` — #2A3870): Deep periwinkle field. The single surface across every slide. Slightly warmer than midnight, slightly cooler than ultramarine — sits in a contemplative blue register.
- **Navy Alt** (`{colors.navy-alt}` — #343F80): A slightly lifted navy for adjacent-surface differentiation. Rarely used in practice.
- **Navy Deep** (`{colors.navy-deep}` — #1F2858): The darker navy shade, and the stage around the slides. On a slide, used only for internal panel contrast.
- **Navy Mid** (`{colors.navy-mid}` — #34407A): The lighter navy shade, the partner of navy deep in a two-shade panel pair.
- **Yellow** (`{colors.yellow}` — #E8D85C): The warm chartreuse-yellow primary text color. Warm, slightly green-biased — reads as aged vellum or chartreuse silk against the navy field.
- **Yellow 2** (`{colors.yellow-2}` — rgba(232,216,92,0.62)): Secondary text — yellow at 62% opacity. Used for lead paragraphs, captions and descriptions.
- **Yellow 3** (`{colors.yellow-3}` — rgba(232,216,92,0.32)): Tertiary text — yellow at 32%. Used for muted notes, chart axis labels, default chart bars.
- **Emphasis Yellow** (`{colors.emphasis-yellow}` — #F5E168): Brighter yellow. Used only for `<em>` emphasis inside italic headlines (the `<em>` renders as roman non-italic in this brighter shade — see Signature Treatments) and for small accent labels.
- **Teal** (`{colors.teal}` — #3A7878): Dusty desaturated teal. The system's second accent. Used only for: the large quote-mark glyph, the pin-note text and the slide counter, kicker labels, the 28px accent rule, and list counter markers. The teal is the system's color signature beyond the yellow/navy binary.
- **Border** (`{colors.border}` — rgba(232,216,92,0.20)): Rule color — yellow at 20% opacity. Used on table and list rules, stat dividers, image slots.

### Defaults

- **Default surface**: `{colors.navy}` — every slide.
- **Default primary text color**: `{colors.yellow}`.
- **Default secondary text color**: `{colors.yellow-2}` (yellow at 62% opacity).
- **Default tertiary text color**: `{colors.yellow-3}` (yellow at 32%).
- **Default emphasis color (inside headlines)**: `{colors.emphasis-yellow}` — applied to `<em>` tags inside `h1` and `h2` (the emphasis renders roman non-italic in this brighter yellow, providing the system's `<em>` mechanism).
- **Default kicker / pin-note / accent rule color**: `{colors.teal}`.
- **Default large-graphic accent color**: `{colors.teal}` — used for the quote-mark glyph specifically.
- **Default border**: `{colors.border}` — yellow at 20% opacity.

There is no semantic mapping between colors. Teal is not "warning," yellow is not "highlight." Yellow is just the type; teal is the annotation voice; emphasis-yellow is just the emphasis flag. The palette is small enough that semantic roles aren't necessary.

## Typography

### Font Family

Vellum runs **three families** in carefully separated roles:

- **Cormorant Garamond** (`{typography.display.fontFamily}`) — an old-style serif with a beautifully expressive italic axis. Carries every headline (h1 through h3), every numeral (the `.stat`), every featured serif moment, the quote, and the quote-mark glyph. The Theme CSS sets them in italic — italic is the default presentation, not an emphasis variant. Weight is 400 (regular) on h1/h2/the quote; weight 500 on h3. Italic Cormorant Garamond at display scale against the periwinkle field is the system's defining visual moment.
- **DM Sans** (`{typography.body.fontFamily}`) — a clean humanist grotesque. Carries body, lead paragraphs, and list body text. DM Sans recedes behind the personality type — it's the substance, not the voice.
- **Courier Prime** (`{typography.label.fontFamily}`) — a typewriter-style monospace. Carries every label and caption, the slide counter, the pin-note in the bottom-left corner of every slide, list counter markers, and stat labels. Mono is the "typed-note voice" — it gives the system its archival/exhibition register.

The emotional split: italic serif for the personal essay voice (headlines, quotes); sans for the supporting substance (body); mono for the typed annotation (pin-notes, labels). The mix of italic-serif + typed-mono is unusual and is the system's most distinctive typographic combination.

### Type Scale

| Role | Size | Family | Weight | Style | Use |
|---|---|---|---|---|---|
| `.stat` | `--size-hero` (200px) | Cormorant Garamond | 400 | italic | Large italic serif stat numeral |
| `h1` | `--size-display` (160px) | Cormorant Garamond | 400 | italic | Cover hero; chapter or statement headline |
| `.quote-mark` | 134px | Cormorant Garamond | 400 | italic | Decorative opening quote glyph (in teal) |
| `h2` | `--size-title` (88px) | Cormorant Garamond | 400 | italic | Primary slide headline |
| `blockquote` | 1.45 × `--size-subtitle` (the quote layout) | Cormorant Garamond | 400 | italic | Pull-quote body |
| `h3` | `--size-subtitle` (44px) | Cormorant Garamond | 500 | italic | Sub-headline, panel title |
| `.lead` | `--size-subtitle` (44px) | DM Sans | 400 | upright | Lead paragraph, intro sentence, in `{colors.yellow-2}` |
| Body (`p`, `li`) | `--size-body` (30px) | DM Sans | 400 | upright | Default body paragraph |
| `.pin-annotation`, `.pin-note` | `--size-label` (24px) | Courier Prime | 400 | upright | Pin-annotation text (in teal) |
| `.kicker` | `--size-label` (24px) | Courier Prime | 400 | upright | Teal section marker above a headline |
| `.eyebrow`, `.label` | `--size-label` (24px) | Courier Prime | 400 | upright | Labels and stat labels, in `{colors.emphasis-yellow}` |
| `.caption`, counter | `--size-caption` (24px) | Courier Prime | 400 | upright | Caption, source; the slide counter (in teal) |

### Defaults

- **Default size for a primary section headline**: `h2` at `--size-title` (88px).
- **Default size for a chapter or statement headline**: `h1` at `--size-display` (160px).
- **Default size for a cover hero**: `h1` at `--size-display` (160px).
- **Default size for body paragraph**: `--size-body` (30px).
- **Default size for a lead sentence**: `.lead` at `--size-subtitle` (44px).
- **Default size for any label, kicker, or mono metadata**: `--size-label` (24px).
- **Default size for the pin-note**: `--size-label` (24px).
- **Default size for a statistical numeral**: `.stat` at `--size-hero` (200px, italic).
- **Default headline weight**: 400 italic.
- **Default headline color**: `{colors.yellow}`.

When unsure between sizes, lean larger. Vellum is sparse — the headline often is the slide, so it should be sized to anchor the empty field around it.

### Signature Treatments

These treatments are **non-optional whenever the corresponding element type is used**:

- **Every headline is italic Cormorant Garamond at weight 400** (h3 is the exception at weight 500, still italic). Roman (non-italic) serif at display scale does not exist in this system except as `<em>` emphasis.
- **An `<em>` tag inside an italic headline (`h1`, `h2`) renders as upright roman Cormorant Garamond at weight 600 in `{colors.emphasis-yellow}`.** This is the system's emphasis mechanism — the inversion of italic to roman, plus the color shift, is non-negotiable. It is opposite the conventional "italic for emphasis" pattern; here, italic is the default and roman is the emphasis.
- **Every slide carries a `.pin-annotation` in the bottom-left corner.** The pin-annotation is a stack of Courier Prime mono lines in `{colors.teal}` — typically a slide counter (the `<span data-slide-counter><span data-slide-number="2"></span> / <span data-slide-total="2"></span></span>` marker) plus 1–2 short `.pin-note` lines (label, attribution, or phrase). The Theme CSS positions it absolute at `--pad-x` from the left and 0.9 × `--pad-y` from the bottom, with max-width 422px. A slide without a pin-annotation reads as a different system.
- **The pin-note typography uses Courier Prime in `{colors.teal}`** with letter-spacing 0.01em. Substituting any other face or color breaks the annotation register.
- **Kickers (`.kicker`) use Courier Prime mono at `--size-label` (24px) in `{colors.teal}`.** Sans kickers, italic kickers, or yellow kickers break the kicker convention.
- **The large quote-mark glyph (`.quote-mark`, 134px italic Cormorant Garamond) renders in `{colors.teal}`, not yellow.** The teal quote mark is the only place a large-scale graphic is colored teal; everywhere else teal appears in small text (label size).
- **Lists are numbered lists (`<ol>`), whose numbers the Theme CSS renders in Courier Prime mono at `--size-label` (24px) in `{colors.teal}`** — never bullet dots, never em-dashes. The numbered convention is the system's list signature.
- **The sparse slides (cover, statement, quote, closing) center their text** (`text-align: center` in the slide's own CSS). Content layouts keep the base grid.

### Typography Principles

The face ladder is fixed: italic serif (Cormorant Garamond italic) for headlines, numerals, quotes, and any personality moment; sans (DM Sans) for body and lead; mono (Courier Prime) for labels, captions, pin-notes, kickers, and list counters. Crossing the rails (e.g., using italic serif for body, or sans for headlines) breaks the gallery-wall register.

Italic is structural, not emphatic. Headlines default to italic; emphasis is achieved by switching to roman at weight 600 in `{colors.emphasis-yellow}`. This inverted pattern is the system's most distinctive typographic move.

Line-height runs tight at display scale (0.95 on h1, 1.05 on h2) and opens to 1.65 on body. Letter-spacing on display is slightly negative (–0.01em); body is neutral. Mono labels carry 0.06em tracking, kickers 0.1em; pin-notes carry 0.01em (tighter than labels).

Bold within body is not used. Underline is not used. Emphasis inside body text is a brighter `{colors.emphasis-yellow}` phrase, upright like the body around it.

## Layout

### Canvas System

Vellum is laid out on the fixed 1920×1080 `<deck-stage>`. Each slide is a flex column inside the base padding — `--pad-y` (96px) top and bottom, `--pad-x` (120px) left and right — with `--gap` (32px) between its blocks. A content slide names its layout with `data-layout` and viewport-base.css arranges its parts; the Theme CSS restyles the parts, never the layout.

### Padding and Gap Scale

| Token | Value | Use |
|---|---|---|
| `--pad-x` | 120px | Horizontal slide padding; the pin-annotation's left inset |
| `--pad-y` | 96px | Vertical slide padding; the pin-annotation sits at 0.9 × it from the bottom |
| `--gap` | 32px | Between the blocks of a slide |

### Chrome Frame

Vellum carries no chrome bars. The system's universal chrome element is the **`.pin-annotation` in the bottom-left corner**, present on every slide. It holds the slide counter, so a slide with a pin-annotation leaves out the `.slide-foot` (the two would share the bottom-left corner); a source goes in a `.pin-note` line.

### Content Centering

The sparse slides center their content: cover and closing are already centered vertically by viewport-base.css, and their text is centered with `text-align: center` in the slide's own CSS; statement and quote slides do the same. List, stats and chart slides keep their content in a narrow column so the navy field shows around it.

Content rarely fills more than 70% of the canvas width or 60% of the canvas height. The remaining navy field is the pinned-wall context.

## Depth and Elevation

Vellum is **completely flat**. There are no drop shadows. No rounded corners. No gradients. No elevation system whatsoever.

What looks like differentiation comes from:
- **Color shifts within the navy family** — `{colors.navy-deep}` and `{colors.navy-mid}` as a subtle two-shade pairing, when a slide needs one.
- **Rules at 20% yellow opacity** — visible but quiet structural marks.
- **Opacity tiers in yellow** — the three opacity tiers (full, 62%, 32%) provide enough text-color contrast to create hierarchy without introducing additional colors.

The system is intentionally still. Slides are meant to be read like pages in a folio — one at a time.

## Shapes and Treatment

### Border Radius

| Value | Use |
|---|---|
| 0 | Everything on a slide |

Vellum has **no rounded chrome**. Panels, stat tiles, image slots — all strict rectangles.

### Border Weights

- **2px solid** in `{colors.border}` (yellow at 20% opacity, the theme's `--rule`) — the universal rule. Used between table rows, evidence items and stats.
- **2px dashed** in `{colors.border}` — used on an image slot's frame (the dashed border marks "this is a slot").

There are no heavier borders in the system.

### Decorative Element Types

**Italic display headline** — Cormorant Garamond italic at weight 400, from the 88px `h2` to the 160px `h1`, in `{colors.yellow}`. The headline is the dominant visual element of every content slide.

**Pin-annotation** — `.pin-annotation`, a stack of 1–3 Courier Prime mono lines in `{colors.teal}`, positioned absolute at the bottom-left corner of every slide. Lines typically include a slide counter (the `<span data-slide-counter><span data-slide-number="2"></span> / <span data-slide-total="2"></span></span>` marker), a short typed `.pin-note` label, and an optional second pin phrase. Lines stack 4px apart, max-width 422px. This is the system's signature.

**Teal quote-mark glyph** — `.quote-mark`, a 134px italic Cormorant Garamond `"` in `{colors.teal}`, centered above a centered pull-quote. The only large-scale teal element in the system.

**Kicker** — `.kicker`, Courier Prime mono at `--size-label` (24px) in `{colors.teal}`, with 0.1em letter-spacing. Sits above a headline.

**28px accent rule** — `.rule`, a 28px × 2px horizontal bar in `{colors.teal}`. Used as a small kicker separator or chapter accent.

**Numbered list** — a plain `<ol>`, whose numbers the Theme CSS renders in Courier Prime mono at `--size-label` (24px) in `{colors.teal}`, beside DM Sans body text.

**Stat row** — `.stat` numerals (200px italic serif) each above a mono `.label` in emphasis yellow, separated by single 2px rules at 20% yellow opacity drawn by the slide.

**Image slot** — a 2px-dashed rectangle in `{colors.border}` with a faint navy interior and a centered Courier Prime mono label, drawn by the slide. The dashed border is the "slot" indication.

**Chart bar** — a flat vertical rectangle in `{colors.yellow-3}` (default) or `{colors.yellow}` (accent), drawn by the slide. Bar values render in Courier Prime mono (`{typography.bar-val}`).

## Do's and Don'ts

### Do

- Fill every slide with `{colors.navy}` — the monochromatic field is the constant. There is no light alternate.
- Render every headline in italic Cormorant Garamond at weight 400, in `{colors.yellow}`. The italic serif at display scale is the system's identity.
- Place a `.pin-annotation` in the bottom-left corner of every slide — Courier Prime mono in `{colors.teal}` at `--size-label` (24px), max-width 422px. The pin-annotation is the system's persistent signature.
- Use `<em>` inside headlines as upright roman (non-italic) at weight 600 in `{colors.emphasis-yellow}`. This italic-to-roman emphasis pattern is non-negotiable.
- Color kickers, list counter markers, the 28px rule, and the large quote-mark glyph in `{colors.teal}`. Teal is the second accent and appears only in those specific contexts.
- Center the text of the sparse slides (cover, statement, quote, closing). The centered essay on the wall is the register.
- Use Courier Prime mono for labels, captions, slide counters, pin-notes, list counter markers, and bar values. Mono is the typed-annotation voice.
- Write lists as `<ol>`, numbered with Courier Prime mono counters in `{colors.teal}`. Bullet dots and em-dashes do not exist in this system.
- Leave generous empty navy field around every content block. Sparse is the correct register.
- Keep the base slide padding (`--pad-x` 120px, `--pad-y` 96px); give quote slides more air by keeping the quote short.

### Don't

- Don't introduce a second background color. The navy field is the single surface. Even a panel pair uses two near-identical navy shades, not contrasting backgrounds.
- Don't render headlines in upright roman. Italic at display scale is the default; roman appears only as the `<em>` emphasis mechanism.
- Don't add drop shadows, rounded corners, or gradients. The system is severely flat.
- Don't use yellow on the quote-mark glyph or as a kicker color. Those moments are teal; substituting yellow flattens the teal-as-accent role.
- Don't use bullet dots or em-dashes. Lists are numbered with Courier Prime mono counters in teal.
- Don't animate anything on a slide. The deck is intentionally still.
- Don't omit the pin-annotation. It is on every slide, and removing it breaks the system's signature.
- Don't introduce a third typeface. The three families (Cormorant Garamond italic, DM Sans, Courier Prime) are the entire stack.
- Don't render small text in italic serif. Italic is for display scale only; body and caption stay upright.
- Don't crowd slides edge-to-edge. The empty navy field is structural — sparse content with breathing room above and below is the register.

## Responsive Behavior

The deck stage scales, navigates and prints the slides; draw none of this.

## CJK & International Content

### Recommended Chinese Pairing

| Role | Latin face (default) | Chinese face | Weight | Notes |
|---|---|---|---|---|
| Display / h1 / h2 / quote-text / stat-value | Cormorant Garamond italic 400 | 霞鹜文楷 LXGW WenKai | 400 | LXGW WenKai's hand-written kaiti warmth mirrors Cormorant's italic personality — the only CJK face on CDN that carries an italic-like personal register. |
| h3 | Cormorant Garamond italic 500 | 霞鹜文楷 LXGW WenKai | 400 | Single-weight kaiti; the visual step from h2 to h3 must come from size, not weight. |
| Quote-mark glyph (134px, teal) | Cormorant Garamond italic 400 | LXGW WenKai 400 or `「`/`『` in NSC | 400 | For Chinese quotes, replace `"` with `「` (full-width corner bracket) in LXGW WenKai or NSC at the same teal color. |
| Body / lead | DM Sans 400 | 思源宋体 / Noto Serif SC | 400 | The system body switches from sans to serif in CJK to preserve the literary register — DM Sans beside kaiti reads as a textbook in Chinese. |
| Pin-note / kicker / chrome label / list counter | Courier Prime 400–500 | Courier Prime + Noto Sans SC fallback | 400–500 | Pin-notes are usually in Latin; if Chinese appears, fall back to Noto Sans SC. The teal color is preserved. |

### Mixed-Content Strategy

This template uses **Strategy C (literary)**: keep the Latin face for English glyphs and let the CJK fallback in only when a Chinese character appears, via a stacked `font-family`. Cormorant Garamond italic is Vellum's defining brand identity — replacing it with a kaiti for every headline strips the system of its italic-serif-against-periwinkle moment. Letting Latin stay in Cormorant italic while Chinese drops into LXGW WenKai preserves both registers.

```css
font-family: 'Cormorant Garamond', 'LXGW WenKai', 'Noto Serif SC', Georgia, serif;  /* headlines */
font-family: 'DM Sans', 'Noto Serif SC', system-ui, sans-serif;                         /* body */
font-family: 'Courier Prime', 'Noto Sans SC', 'Courier New', monospace;        /* pin-note / chrome */
```

**Warning — baseline mismatch at display sizes.** Cormorant Garamond italic's optical center sits below LXGW WenKai's optical center, especially at the 160px display and 88px title sizes. A phrase like `Vellum 羊皮纸` will show the Chinese characters floating slightly high relative to the italic Latin baseline. Mitigations:
- Add `font-feature-settings: "palt"` on the Chinese segment to tighten metrics.
- Wrap CJK in a `<span lang="zh">` with a `vertical-align: -0.05em` adjustment on display tokens (display, h1, h2, quote-text, stat-value). The italic Latin's slope makes the baseline mismatch more visible than in upright pairings, so the offset may need to be slightly larger than in non-italic systems.
- For pure-CJK headlines (no Latin), the issue disappears entirely.

### Loading

The font links of this system. Copy them into the deck's `<head>` unchanged
(`shared/html-template.md`); the renderer caches and inlines them. They load every Latin and
Simplified Chinese family the Theme CSS names.

```html
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link href="https://fonts.googleapis.com/css2?family=Cormorant+Garamond:ital,wght@0,400;0,500;0,600;1,400;1,500&family=DM+Sans:wght@400;500&family=Courier+Prime:wght@400;700&family=Noto+Serif+SC:wght@400;500;700&family=Noto+Sans+SC:wght@400;500;700;900&display=swap" rel="stylesheet">
<link href="https://cdn.jsdelivr.net/npm/lxgw-wenkai-webfont@1.7.0/lxgwwenkai-regular.css" rel="stylesheet">
```

### Universal CJK Adjustments

Apply on any element rendering Chinese content (typically scope via `:lang(zh)` or `<span lang="zh">`):

- **Line-height**: body 1.75–1.85 (Vellum's 1.65 DM Sans-default is close, but bump for CJK strokes); display 1.15–1.25 (looser than Latin 0.92–1.05 because CJK glyphs at 88-160px need vertical breathing).
- **Letter-spacing**: 0 on CJK. Vellum's negative tracking (-0.01 to -0.02em) on display Latin is wrong for Chinese — CJK glyphs are pre-spaced; negative tracking causes overlap.
- **Text-transform**: no uppercase on CJK. Vellum doesn't use uppercase on Latin either (italic serif is sentence case throughout), so this is just confirming no parent rule attempts it.
- **Full-width punctuation**: use `，。：；！？` (full-width) not `,.:;!?` (half-width). For Chinese quotes, replace `"…"` with `「…」` or `『…』` (full-width corner brackets) — these are the conventional Chinese quote glyphs and match the teal quote-mark treatment of the system.
- **No period on display headlines**: Chinese headlines drop the terminal `。` — the headline's visual closure is enough.
- **Pangu spacing (盘古之白)**: insert a thin space between CJK and adjacent Latin/numerals. Write `使用 Claude` not `使用Claude`; `2024 年` not `2024年`. This is editorial convention in good Chinese typography and matches Vellum's careful gallery-wall register.
- **One font per sentence**: don't mix LXGW WenKai and Noto Serif SC inside a single line. Use one or the other for the entire run; switching mid-sentence creates a metric jolt that's especially visible in this sparse, centered layout.

### Aesthetic Notes for This System

LXGW WenKai is an excellent match for Vellum's gallery-essay register. The kaiti's hand-written warmth is closely related to Cormorant Garamond italic's intimate personal voice — both faces read as personal, considered, slightly intimate. Against the deep periwinkle field in warm chartreuse-yellow, LXGW WenKai at 88-160px display reads as **handwritten chartreuse on a gallery wall** — arguably more poetic in Chinese than the original Cormorant treatment in English. The kaiti's stroke modulation pairs naturally with the yellow's warmth.

The `<em>` emphasis mechanism (italic → upright roman in `{colors.emphasis-yellow}` at weight 600) does not translate to CJK because LXGW WenKai has no separate italic/roman pair. The CJK equivalent for emphasis is to switch to **NSC 700 in `{colors.emphasis-yellow}`** — a heavier weight + brighter color creates the same "this is the moment" signal. Keep the upright-not-italic inversion logic by ensuring the emphasis weight differs visibly from the kaiti regular.

The pin-annotation (Courier Prime mono in teal, bottom-left corner) is the system's signature and works without modification in mixed-script decks. For pure-Chinese pin-notes, fall back to Noto Sans SC — the typewriter texture is partially preserved (mono spacing) but the typewriter character is lost. Consider keeping pin-notes in Latin (dates, slide counters, studio names) even on Chinese decks; this is conventional in Chinese gallery exhibition design and feels deliberate rather than incomplete.

The numbered-list convention (Courier Prime counters in teal) translates directly — use `01.` `02.` `03.` numerals from Courier Prime rather than Chinese numerals (`一、` `二、`) to preserve the typed-annotation register. The teal color and 2em column width are unchanged.

### Known CJK Gap

- LXGW WenKai has only a single weight (regular). The system's h3 (weight 500 italic) cannot step up in weight in CJK — the visual hierarchy step must come from size alone (h2 88px → h3 44px). For decks that need stronger sub-headline emphasis, consider NSC 500 as an h3 alternate.
- LXGW WenKai has no italic axis. Vellum's defining italic-as-default convention is impossible to reproduce in CJK — the upright kaiti is the closest analogue, which sacrifices the system's italic register for an alternate "handwritten warmth" register. This is the largest aesthetic loss in CJK adaptation.
- The italic-to-roman `<em>` emphasis mechanism does not exist in CJK. Substitute with NSC 700 in `{colors.emphasis-yellow}` for the equivalent "emphasis flag" effect.
- 霞鹜文楷 LXGW WenKai here is the Simplified cut, loaded from jsDelivr (`lxgw-wenkai-webfont`, § Loading), so 设 and 真 render in their Simplified forms; the cut Google Fonts serves is Traditional and draws 眞 for 真, so it is not used. For dense body text keep Noto Serif SC as the primary CJK face and reserve LXGW WenKai for accent moments (cover title, chapter titles).
- The teal quote-mark glyph (`"` at 134px in `{colors.teal}`) does not exist in CJK conventions. Use `「` or `『` (full-width corner bracket) at the same 134px size in teal — this is the correct Chinese equivalent and preserves the system's "teal quote moment" signal.
- Baseline mismatch at display sizes (see Mixed-Content Strategy) is more pronounced in italic-Latin + upright-CJK pairings than in upright-upright pairings. Per-deck tuning is required for mixed-script covers.

## Iteration Guide

1. Any new headline uses italic Cormorant Garamond at weight 400 in `{colors.yellow}`. Italic is the default, not the emphasis.
2. Any emphasized phrase inside a headline switches to upright roman at weight 600 in `{colors.emphasis-yellow}`. The italic-to-roman inversion is the system's `<em>` mechanism.
3. Every new slide must include a pin-annotation in the bottom-left corner. The pin-annotation contains 1–3 lines of Courier Prime mono in `{colors.teal}`: typically a slide counter plus one or two short typed phrases.
4. Any new kicker, list counter marker, or 28px accent rule uses `{colors.teal}`. Teal is the second accent and is reserved for these specific elements.
5. Any new list is an `<ol>`, numbered with Courier Prime mono counters in teal. Dot and dash bullets do not exist in this system.
6. Any new sparse slide centers its text. Content layouts keep content in a narrow column with the navy field around it.
7. Any new background introduces a system break — there is only one surface color, `{colors.navy}`. A panel pair uses slight navy variants but does not introduce a different hue.
8. Any new font is forbidden. Cormorant Garamond, DM Sans, Courier Prime are the entire stack.
9. Any new chart, table, or data display uses 2px rules at 20% yellow opacity. No heavier borders, no shadows, no rounded chrome.
10. Content density should be low. If a slide feels crowded, remove content rather than adjusting padding or shrinking text.

## Known Gaps

- The three font families (Cormorant Garamond, DM Sans, Courier Prime) load from Google Fonts. If fonts fail, fallbacks are serif (for the italic serif), sans-serif, and monospace. The system loses much of its character without Cormorant italic.
- The Chinese faces (LXGW WenKai, Noto Serif SC, Noto Sans SC) are wired into the stacks but have no true italic — Chinese headlines render upright (the Theme CSS sets them upright), losing the system's defining italic moment.
- The `.pin-annotation` sits at 0.9 × `--pad-y` from the bottom, inside the slide's bottom padding, in the bottom-left corner a `.slide-foot` would use; a slide with a pin-annotation leaves the foot out.
- The two navy panel shades (`{colors.navy-deep}` and `{colors.navy-mid}`) are near-identical — at low-contrast displays or in heavy ambient light, a panel split may be hard to perceive.
- The teal accent color (`{colors.teal}` — #3A7878) is desaturated and may read as a muted blue rather than a teal on some displays.
- The system has no light theme, no inversion, and no alternate surface. Decks that require a "reset" slide (a different color background to break a long sequence) must either accept the monochromatic limitation or step outside the design system.
