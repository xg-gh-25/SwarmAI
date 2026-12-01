---
version: alpha
name: Playful
register: playful
description: "A warm, hand-crafted editorial system built on a peach-clay canvas with charcoal ink as the only \"color.\" Display type runs in Syne (weight 700–800, tight negative tracking); body type runs in Space Grotesk at weight 400–500. The aesthetic borrows from independent studio decks, risograph zines, and sketchbook spreads: organic blob frames, scribbled SVG doodles, slightly rotated cards, and double-stroke offset borders give every slide a hand-touched, unpolished warmth. The effect is creative-studio editorial, not corporate pitch — confident but human, structured but loose."

colors:
  bg: "#F0C8A0"
  bg-alt: "#E8B88E"
  light: "#F7DEC6"
  text: "#1A1A1A"

color-aliases:
  accent: text

typography:
  display-hero:
    fontFamily: "Syne, sans-serif"
    fontWeight: 800
    lineHeight: 0.9
    letterSpacing: -0.03em
  display:
    fontFamily: "Syne, sans-serif"
    fontWeight: 800
    lineHeight: 0.9
    letterSpacing: -0.02em
  headline:
    fontFamily: "Syne, sans-serif"
    fontWeight: 700
    lineHeight: 1.0
    letterSpacing: -0.01em
  statement:
    fontFamily: "Syne, sans-serif"
    fontWeight: 700
    lineHeight: 1.1
    letterSpacing: -0.01em
  title:
    fontFamily: "Syne, sans-serif"
    fontWeight: 700
    lineHeight: 1.1
    letterSpacing: -0.01em
  title-sm:
    fontFamily: "Syne, sans-serif"
    fontWeight: 700
    lineHeight: 1.2
  number-hero:
    fontFamily: "Syne, sans-serif"
    fontWeight: 800
    lineHeight: 1.0
  number-md:
    fontFamily: "Syne, sans-serif"
    fontWeight: 800
    lineHeight: 1.0
  number-sm:
    fontFamily: "Syne, sans-serif"
    fontWeight: 800
    lineHeight: 1.0
  body:
    fontFamily: "Space Grotesk, sans-serif"
    fontWeight: 400
    lineHeight: 1.7
  body-md:
    fontFamily: "Space Grotesk, sans-serif"
    fontWeight: 500
    lineHeight: 1.6
  label-eyebrow:
    fontFamily: "Space Grotesk, sans-serif"
    fontWeight: 600
    lineHeight: 1.2
    letterSpacing: 0.15em
    textTransform: uppercase
  caption:
    fontFamily: "Space Grotesk, sans-serif"
    fontWeight: 500
    lineHeight: 1.4
  tag:
    fontFamily: "Space Grotesk, sans-serif"
    fontWeight: 600
    lineHeight: 1.2



components:
  rough-box:
    border: "4px solid {colors.text}"
    background: "{colors.bg}"
    offsetShadowBorder: "3px solid {colors.text}"
    padding: 32px
    description: "Generic content card with a double-stroke effect: a 4px charcoal outline, and a ::before pseudo-element carrying a second 3px outline set down-and-right of it, to simulate a hand-drawn double outline. The card's own fill (::after) masks the ghost outline inside the card, so the ghost shows only where it runs past the bottom and right edges."
  filled-block:
    background: "{colors.text}"
    color: "{colors.bg}"
    description: "Inverted rough-box (`rough-box filled-block`): dark charcoal fill with peach text. Used as the visual counterpoint to outlined cards in a collage of mixed treatments."
  blob-frame-organic:
    border: "4px solid {colors.text}"
    borderRadius: "40% 60% 70% 30% / 40% 50% 60% 50%"
    description: "Organic outlined blob, asymmetric border-radius. Decorative wrapper that holds a smaller solid blob-fill inside it. The slide gives it its width and height."
  blob-fill:
    background: "{colors.text}"
    borderRadius: "60% 40% 30% 70% / 60% 30% 70% 40%"
    description: "Solid dark blob with asymmetric organic radius. Used inside an outlined blob-frame-organic or on its own as decorative mass. The slide gives it its width and height."
  scribble-svg:
    stroke: "{colors.text}"
    strokeWidth: 3
    fill: none
    strokeLinecap: round
    description: "Class on an inline SVG drawn as hand-drawn lines: wavy stub, scribbled circle, star outline, squiggle, arrow. 3px charcoal stroke, rounded caps and joins, no fill. Placed in corners and edges as decorative breath."
  tag-pill:
    background: "{colors.text}"
    color: "{colors.bg}"
    fontFamily: "Space Grotesk, sans-serif"
    fontWeight: 600
    description: "Small sharp-cornered charcoal tag with peach text, anchored to the bottom-left of an image frame as a category label."
---

## On the deck stage

This system is used on Pollinate's fixed 1920×1080 `<deck-stage>`: start from
`shared/html-template.md`. The **Theme CSS** below goes into `src/shared.css` right after
`shared/viewport-base.css`. It sets this system's palette (`--c-*`), the roles the base styles
read (`--slide-bg`, `--ink`, `--accent` …), its font stacks with their Simplified Chinese
faces, its type scale in stage pixels, and a few signature classes. Its font links are under
§ CJK & International Content › Loading.

The rest of this document describes how the system looks on the stage. Every size in this
document is a stage pixel the Theme CSS sets. The deck stage scales, navigates and prints the
slides; draw none of this (no nav buttons, progress bars or keyboard hints). Where it shows a slide number, write the empty
marker `<span data-slide-counter><span data-slide-number="2"></span> / <span data-slide-total="2"></span></span>`; the deck runtime fills in the number and the total
when the deck is rendered.

## Theme CSS

```css
/* Playful: Theme CSS for the 1920x1080 deck stage. Paste it whole into src/shared.css
   after shared/viewport-base.css (shared/html-template.md). */
:root {
    /* palette */
    --c-bg: #F0C8A0;
    --c-bg-alt: #E8B88E;
    --c-light: #F7DEC6;
    --c-text: #1A1A1A;
    /* roles read by viewport-base.css */
    --stage-bg: var(--c-bg);
    --slide-bg: var(--c-bg);
    --ink: var(--c-text);
    --ink-muted: rgba(26, 26, 26, 0.70);
    --accent: var(--c-text);
    --rule: rgba(26, 26, 26, 0.2);
    /* fonts: Latin first, then Simplified Chinese, then generic */
    --font-display: 'Syne', 'ZCOOL KuaiLe', sans-serif;
    --font-body: 'Space Grotesk', 'Noto Sans SC', sans-serif;
    --font-label: 'Space Grotesk', 'Noto Sans SC', sans-serif;
    /* type scale, stage px */
    --size-display: 144px;
    --size-title: 88px;
    --size-subtitle: 44px;
    --size-body: 30px;
    --size-label: 24px;
    --size-caption: 24px;
    --weight-display: 800;
    --weight-title: 700;
    --weight-body: 400;
    --leading-display: 0.92;
    --leading-title: 1.05;
    --leading-body: 1.7;
    --tracking-display: -0.02em;
    --tracking-title: -0.01em;
    --label-transform: uppercase;
    --label-tracking: 0.15em;
}
deck-stage .eyebrow { font-weight: 600; }
deck-stage > section.alt { background-color: var(--c-bg-alt); }
deck-stage .card { padding: 36px; border-radius: 24px; background-color: var(--c-light); }
deck-stage .number { font-family: var(--font-display); font-size: 140px; font-weight: 800; line-height: 1; }
/* rough-box: 4px charcoal outline, a 3px ghost outline 10px down-right (::before), the card fill (::after) masking the ghost inside the card */
deck-stage .rough-box { --rough-fill: var(--c-bg); position: relative; isolation: isolate; padding: 32px; border: 4px solid var(--c-text); background-color: transparent; color: var(--c-text); }
deck-stage .rough-box::before { content: ""; position: absolute; top: 6px; left: 6px; right: -14px; bottom: -14px; z-index: -1; border: 3px solid var(--c-text); pointer-events: none; }
deck-stage .rough-box::after { content: ""; position: absolute; inset: 0; z-index: -1; background-color: var(--rough-fill); pointer-events: none; }
deck-stage .rough-box.filled-block { --rough-fill: var(--c-text); color: var(--c-bg); }
/* organic blobs: an outlined frame and a solid mass; the slide sets their width and height */
deck-stage .blob-frame-organic { border: 4px solid var(--c-text); border-radius: 40% 60% 70% 30% / 40% 50% 60% 50%; }
deck-stage .blob-fill { background-color: var(--c-text); border-radius: 60% 40% 30% 70% / 60% 30% 70% 40%; }
/* hand-drawn marks: an inline <svg class="scribble-svg">; its paths inherit the stroke */
deck-stage .scribble-svg { fill: none; stroke: var(--c-text); stroke-width: 3px; stroke-linecap: round; stroke-linejoin: round; }
deck-stage .tag-pill { display: inline-block; padding: 8px 20px; background-color: var(--c-text); color: var(--c-bg); font-family: var(--font-label); font-size: var(--size-label); font-weight: 600; line-height: 1.2; }
```


## Overview

Playful is a **hand-crafted editorial system** anchored by a single warm canvas — a peach-clay `{colors.bg}` (#F0C8A0) — with charcoal `{colors.text}` (#1A1A1A) as the only meaningful "color." Everything reads as ink-on-clay-paper. There are no secondary brand colors, no gradients, no chromatic accents. The system commits fully to a one-color discipline and finds its expressiveness in shape, weight, rotation, and hand-drawn marks rather than in palette variety.

The typeface stack is **Syne for display, Space Grotesk for body**. Syne is the personality — a high-contrast display sans with quirky humanist proportions that reads as a contemporary independent studio voice, not a corporate sans. It is used at weights 700 and 800 with tight negative letter-spacing (-0.01em to -0.03em) for every headline, statement, statistic, and number. Space Grotesk is the workhorse — a steady, neutral geometric sans at weight 400–500 for body and 500–600 for labels. The pairing reads as "expressive editorial built on a reliable grid."

The color philosophy is **monochrome warmth**: a single ink color on a single warm surface, plus two tonal siblings of the canvas (`{colors.bg-alt}` slightly darker for image placeholders, `{colors.light}` slightly lighter for gentle layering). The peach is saturated enough to read as a deliberate aesthetic choice, not a neutral. The ink is slightly softened from pure black (#1A1A1A) to sit comfortably on the warm paper. The system's emotional register is "studio sketchbook" — confident but warm, structured but unpolished.

Depth is **double-stroke offset borders** and **hand-drawn marks**, not blurred shadows. The signature treatment, `{components.rough-box}`: a 4px charcoal outline on a card, plus a `::before` pseudo-element set down-and-right of it carrying a second 3px outline — the visual effect is a hand-drawn double outline that suggests imperfect tracing. Combined with small rotations (±0.5deg to ±3deg on cards) and scribbled SVG paths placed in slide corners, the system reads as crafted-by-hand rather than rendered-by-software.

**Density philosophy: medium-low.** Each slide is anchored by a single dominant element — a statement, a chart, a roster — surrounded by deliberate breathing room and one or two decorative scribbles. Crowding the canvas with simultaneous cards, doodles, and copy collapses the hand-touched feeling into clutter. The correct density is one substantive moment per slide with one or two SVG scribbles or organic blobs serving as visual punctuation in the negative space.

**Key Characteristics:**
- Peach-clay canvas (`{colors.bg}`) with charcoal ink (`{colors.text}`) as the only color. No secondary brand palette.
- Syne at weight 700–800 with negative letter-spacing for every display and numeric moment; Space Grotesk at 400–500 for body.
- Double-stroke offset borders on cards — `.rough-box`: a 4px outline plus a 3px ghost outline set down-and-right via `::before`.
- Small ±0.5deg to ±3deg rotations on cards, blocks, and statistics for a hand-placed feel.
- Organic blob shapes with asymmetric border-radius act as decorative frames and fills.
- Inline 2px-stroke SVG scribbles (squiggles, stars, circles, arrows) live in slide corners as hand-drawn punctuation.
- No web shadows. Depth comes from double borders, rotation, and ink-density contrast.
- One dominant element per slide with generous negative space — never wall-to-wall content.

## Colors

### Palette
- **Background** (`{colors.bg}` — #F0C8A0): The peach-clay canvas. The default surface for every slide. Saturated enough to be the system's signature; warm enough that charcoal ink reads softly rather than starkly.
- **Background Alt** (`{colors.bg-alt}` — #E8B88E): A slightly darker tonal sibling of the canvas. Used as a fill for image placeholder regions and for subtle surface differentiation when one card needs to read as "behind" another without committing to a new color.
- **Light** (`{colors.light}` — #F7DEC6): A slightly lighter tonal sibling of the canvas. Available for gentle layering when a region needs to lift off the background by a single tonal step without introducing white.
- **Text/Ink** (`{colors.text}` — #1A1A1A): Charcoal ink — the single non-canvas color in the system. Softened from pure black so it sits as warm ink on warm paper. Used for all body text, all display text, all borders, all SVG strokes, all filled blocks, all dark fills.

The `accent` alias resolves to `{colors.text}` — the system has no separate accent color. The "accent" in Playful is contrast against the canvas, not a third hue.

### Defaults
- **Default surface background**: `{colors.bg}` — every slide opens on peach-clay.
- **Default headline color**: `{colors.text}` — always. Headlines are never tinted or recolored.
- **Default body text color**: `{colors.text}` — sometimes at opacity 0.7–0.9 for de-emphasis, but the underlying color remains charcoal.
- **Default border color**: `{colors.text}` — every outlined card, blob, doodle, and chart axis is charcoal.
- **Default text color on filled charcoal blocks**: `{colors.bg}` — peach text on dark surfaces is the only color inversion.
- **Default image-placeholder fill**: `{colors.bg-alt}` — slightly darker than the canvas so the placeholder reads as a distinct region without using white.
- **Default decorative-blob fill**: `{colors.text}` at full opacity (`.blob-fill`).

The system has no concept of "primary vs secondary color." Every visual decision is a binary between canvas (peach) and ink (charcoal), modulated by opacity, scale, and shape.

## Typography

### Font Family
The system pairs two carefully chosen Google Fonts:

- **Syne** (display): A contemporary humanist display sans with quirky letterforms, narrow apertures, and slightly compressed proportions. Used at weight 700 and 800 for every display moment — headlines, statements, titles, numerals, vertical labels. Its character is what distinguishes Playful from a generic warm-toned deck: Syne reads as an independent studio voice, not a corporate header.
- **Space Grotesk** (body): A clean, slightly geometric sans-serif with a friendly humanist warmth. Used at weight 400–500 for body paragraphs, 500–600 for labels and captions. Provides a steady, legible counterweight to Syne's expressiveness.

There is no third face. Italic and underline are not used. Emphasis comes from weight (700 → 800), size, and the Syne-vs-Space-Grotesk contrast itself.

### Type Scale

| Token | Size on the stage | Family | Weight | Use |
|---|---|---|---|---|
| `{typography.display-hero}` | `--size-display` (144px), the `h1` | Syne | 800 | Oversized cover or opening date/title |
| `{typography.display}` | `--size-display` (144px), the `h1` | Syne | 800 | Closing or major declarative headline |
| `{typography.headline}` | `--size-title` (88px), the `h2` | Syne | 700 | Primary section headline |
| `{typography.statement}` | `--size-title` (88px), the `h2` | Syne | 700 | Long-form quoted statement or manifesto line |
| `{typography.title}` | `--size-subtitle` (44px), the `h3` | Syne | 700 | Region or section title |
| `{typography.number-hero}` | `.number` (140px); `.big-number` on a metric slide | Syne | 800 | Hero statistic numeral |
| `{typography.number-md}` | `--size-title` (88px), as `.card-figure` | Syne | 800 | Mid-scale stat numeral in a card |
| `{typography.number-sm}` | `--size-subtitle` (44px) | Syne | 800 | Inline ordinal |
| `{typography.title-sm}` | `--size-subtitle` (44px), the `h3` | Syne | 700 | Card title within a small block |
| `{typography.body-md}` | `--size-subtitle` (44px), as `.lead` or `.subtitle` | Space Grotesk | 500 | Subtitle or emphasized body |
| `{typography.body}` | `--size-body` (30px) | Space Grotesk | 400 | Paragraph body |
| `{typography.label-eyebrow}` | `--size-label` (24px), as `.eyebrow` | Space Grotesk | 600 | Section eyebrow above a headline, uppercase tracked |
| `{typography.caption}` | `--size-caption` (24px), as `.caption` | Space Grotesk | 500 | Fine print, footnote, source line |
| `{typography.tag}` | `--size-label` (24px), as `.tag-pill` | Space Grotesk | 600 | Tag text inside a charcoal label |

### Defaults
- **Default size for a primary section headline**: `{typography.headline}`, the `h2` at `--size-title` (88px).
- **Default size for a cover or major opening moment**: `{typography.display-hero}`, the `h1` at `--size-display` (144px).
- **Default size for paragraph body**: `{typography.body}` at `--size-body` (30px).
- **Default size for a subtitle or emphasized lead body**: `{typography.body-md}` at `--size-subtitle` (44px).
- **Default size for any inline caption, footnote, or fine print**: `{typography.caption}` at `--size-caption` (24px).
- **Default size for a hero numerical figure**: `{typography.number-hero}`, `.number` at 140px.
- **Default size for a stat tile numeral**: `{typography.number-md}`, `.card-figure` at `--size-title` (88px).
- **Default weight for any display element (headline, statement, title, numeral)**: 700 or 800 — never lower.
- **Default weight for any body element**: 400 or 500.

When unsure between `{typography.title}` and `{typography.headline}` for the primary text on a slide, reach for `{typography.headline}` — `{typography.title}` is for sub-regions within a slide.

### Signature Treatments
These treatments are **non-optional whenever the corresponding element type is used**:

- **Every display element is set in Syne.** Headlines, statements, titles, numerals, vertical labels, decorative single-character marks — all Syne. Using Space Grotesk at large sizes is the wrong system signal.
- **Every Syne element uses negative letter-spacing**: -0.01em to -0.03em depending on size. Syne at default tracking reads as untreated; the negative tracking is what gives display type its tight, compressed personality.
- **Every body and label element is set in Space Grotesk.** Syne for body paragraphs reads as overwrought.
- **Eyebrow labels are uppercase with 0.15em letter-spacing.** A label without uppercase + tracked spacing reads as a body fragment, not a label.
- **Statistics and numerals are always weight 800.** Even inline numerals at `--size-subtitle` (44px) follow the display-weight convention. A weight-500 numeral reads as inventory, not a brag.
- **Numerals and statistics may carry a small rotation (±0.5deg to ±1deg)** when they sit as standalone stat-items rather than inside a chart or table. The rotation reinforces the hand-placed feeling.

### Typography Principles
The system's typographic rhythm comes from the **Syne-vs-Space-Grotesk contrast**, not from mixing weights within a face. A slide that uses only Syne at varying weights reads as monotonous; a slide that uses only Space Grotesk reads as understated to the point of corporate. The correct rhythm is Syne headline + Space Grotesk body, repeated with discipline.

Line-height: tight on display (0.85–1.1), generous on body (1.5–1.7). Never use tight line-height on body or generous line-height on display — both inversions break the rhythm.

Italic does not exist in this system. Underline does not exist. Emphasis is achieved by switching face (body → display) or weight (400 → 700), never by italicizing.

## Layout

### Canvas
Every slide is a 1920x1080 section on the deck stage. The deck stage scales, navigates and prints the slides; draw none of this.

### Spacing
| Token | Value | Use |
|---|---|---|
| Slide padding | `--pad-y` (96px) top and bottom, `--pad-x` (120px) left and right | Every slide, from viewport-base.css |
| Gap | `--gap` (32px) | Between the regions of a slide and between cards |
| `.rough-box` padding | 32px | The signature card's interior |
| `.card` padding | 36px | The plain card's interior |

Generous negative space comes from leaving regions empty, not from larger padding.

### Chrome
Slides carry no top bar and no presenter chrome. A slide that needs a source line or a slide number puts it in `.slide-foot`, in `--size-caption` (24px).

## Depth and Elevation

### Double-Stroke Offset Border (Primary Technique)
The signature depth treatment is a **double-stroke offset border**. A `.rough-box` carries a 4px solid charcoal outline, and a `::before` pseudo-element behind it carries a second 3px outline that starts 6px inside the top-left corner and runs 14px past the bottom-right one. The card's own fill (`::after`, the canvas peach by default) masks the ghost inside the card, so it shows only past the bottom and right edges. The visual effect is a hand-drawn double outline that suggests imperfect tracing, like a pen pulled twice along an edge. This is the system's elevation device; it replaces what most systems would do with a `box-shadow`.

### Rotation (Secondary Technique)
Small rotations (±0.5deg to ±3deg) on cards, blocks, statistics, and decorative shapes provide a hand-placed feeling. Rotation directions alternate across adjacent elements — never two cards rotated the same direction next to each other — to suggest someone laid each piece down by hand rather than via a snapped grid.

### No Web Shadows
The system uses **no `box-shadow` blur values, no `drop-shadow`, no rgba shadows**. All apparent depth comes from the double-stroke offset border, rotation, and ink-density contrast. A blurred shadow on any element breaks the hand-crafted aesthetic — the marks should look drawn, not rendered.

## Shapes and Treatment

### Border Radius Scale
| Value | Use |
|---|---|
| Sharp (no radius) | `.rough-box` cards and inverted blocks, `.tag-pill`, image frames, table cells |
| 24px | The plain `.card`, a soft `{colors.light}` panel (the Theme CSS sets it) |
| 50% | Round marks, scribbled circles |
| Asymmetric organic (e.g. `40% 60% 70% 30% / 40% 50% 60% 50%`) | `.blob-frame-organic` and `.blob-fill` only |

The signature shapes are sharp, perfectly round, or organically blob-shaped. The plain `.card` is the one soft-cornered surface; use it for quiet supporting content and keep the `.rough-box` for the cards the slide is about.

### Border Weights
- **4px solid `{colors.text}`** — the outline of `.rough-box` and `.blob-frame-organic`.
- **3px solid `{colors.text}`** — the ghost outline on the rough-box's `::before` (slightly thinner than the main outline).
- **3px solid `{colors.text}`** — chart axes (X and Y axes on bar charts).
- **3px stroke** — the `.scribble-svg` stroke, with rounded caps and joins.

### Decorative Element Types

**Rough-box card** (`{components.rough-box}`) — A rectangular content card with the signature double-stroke offset border, 32px padding, canvas peach fill. Add `filled-block` (`class="rough-box filled-block"`, `{components.filled-block}`) for the inverted charcoal card with peach text. Optional small rotation (±0.5–3deg) as an inline `transform`.

**Organic blob frame** (`{components.blob-frame-organic}`) — A decorative 4px outlined wrapper with asymmetric border-radius. Used as a portrait frame or decorative anchor; often holds a smaller `.blob-fill` inside. The slide sets its width and height.

**Solid blob fill** (`{components.blob-fill}`) — A charcoal organic shape with asymmetric border-radius. Used either inside a `.blob-frame-organic` (creating a frame-and-mass pairing) or alone as a decorative mass. The slide sets its width and height.

**Scribble SVG** (`{components.scribble-svg}`) — An inline `<svg class="scribble-svg">` whose paths draw single charcoal lines with round caps; the class gives them the 3px stroke and no fill. The vocabulary: wavy stub, star outline, scribbled circle, squiggle waveform, arrow, concentric circles. Placed in slide corners or edges as decorative breath. Every slide gets at least one scribble; the most populated slides carry two or three.

**Steps** — A process slide uses the steps layout; its `.step-num` numerals are Syne 800 in charcoal, from viewport-base.css.

**Tag pill** (`{components.tag-pill}`) — A small sharp-cornered charcoal tag with peach text in Space Grotesk 600 at `--size-label` (24px), padded 8px by 20px. Anchored to the bottom-left of an image frame as a category label. The only inverted text-on-charcoal element that is not a full card.

**Connector arrow doodle** — A small `.scribble-svg` arrow (one line with a chevron head) used to suggest "next" or "see also" in the negative space of a slide.

## Do's and Don'ts

### Do
- Use Syne for every display moment (headline, statement, title, number, vertical label) and Space Grotesk for every body and label. The two-face contrast is the system's typographic rhythm.
- Apply negative letter-spacing (-0.01em to -0.03em) to every Syne element. Default tracking on Syne reads as untreated.
- Make every primary content card a `.rough-box` — the 4px main outline plus the 3px ghost outline via `::before`. This is the system's signature elevation device.
- Place a scribbled SVG mark (squiggle, star, circle, arrow) in at least one corner of every slide as hand-drawn breath. The marks are punctuation, not content.
- Give cards, blocks, and statistics a small ±0.5–3deg rotation. Alternate rotation direction across adjacent elements so nothing reads as snapped to a grid.
- Use `{colors.text}` (charcoal) as the only ink color. Headlines, body, borders, scribbles, fills — all the same color.
- Reach for `{colors.bg-alt}` when a region needs to read as a distinct surface without introducing white or a new color.
- Let negative space breathe. One dominant element per slide plus one or two scribbles is the correct density.
- Pair a `.blob-frame-organic` with a smaller `.blob-fill` inside it when you need a portrait-like decorative anchor.

### Don't
- Don't introduce a third color. The system is peach-canvas + charcoal-ink only. No blues, no reds, no chart-segment palettes — chart bars are solid charcoal or outlined charcoal, never colored.
- Don't use blurred `box-shadow`. All depth comes from double borders and rotation. A blurred shadow breaks the hand-drawn aesthetic immediately.
- Don't give the signature pieces small rounded corners. Rough-boxes, tags and frames are sharp; marks are fully round or organically blob-shaped. The plain `.card`'s 24px radius is the one soft corner.
- Don't use Space Grotesk for headlines or display moments. Syne is the personality face; substituting Space Grotesk loses the studio voice.
- Don't use Syne for body paragraphs. It reads as overwrought at small sizes and at low weights.
- Don't rotate elements more than 3deg. Beyond ±3deg the hand-placed feeling tips into wonky and amateur.
- Don't rotate every element in the same direction. Alternate ±directions across adjacent elements; uniformity reads as a tilted canvas, not as hand-placement.
- Don't crowd a slide with simultaneous cards, statistics, and doodles. The system reads as expensive when sparse and broken when dense.
- Don't use italic or underline for emphasis. Switch face or weight instead.
- Don't put display-weight text at default tracking. Always tighten Syne with negative letter-spacing.

## On the Stage

The deck stage scales, navigates and prints the slides; draw none of this.

## CJK & International Content

### Recommended Chinese Pairing

| Role | Latin face | Chinese face | Weight |
|---|---|---|---|
| Display / headline / numeral (Syne 700–800) | Syne | 站酷快乐体 ZCOOL KuaiLe | 400 (only weight available) |
| Body / label (Space Grotesk 400–600) | Space Grotesk | 思源黑体 Noto Sans SC | 400 |

### Mixed-Content Strategy

Strategy A — extend each token's `fontFamily` to include the Chinese face after the Latin face. Syne tokens become `"Syne, ZCOOL KuaiLe, sans-serif"`; Space Grotesk tokens become `"Space Grotesk, Noto Sans SC, sans-serif"`. Latin glyphs render in the original face; CJK characters fall through automatically.

### Loading

The font links of this system. Copy them into the deck's `<head>` unchanged
(`shared/html-template.md`); the renderer caches and inlines them. They load every Latin and
Simplified Chinese family the Theme CSS names.

```html
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link href="https://fonts.googleapis.com/css2?family=Syne:wght@700;800&family=Space+Grotesk:wght@400;500;600;700&family=ZCOOL+KuaiLe&family=Noto+Sans+SC:wght@400;500;700;900&display=swap" rel="stylesheet">
```

### Universal CJK Adjustments

- Line-height: body 1.75–1.85, display 1.15–1.25
- Letter-spacing: 0 on CJK
- Text-transform: no uppercase on CJK
- Full-width punctuation （，。：；！？「」（））
- No period on display headlines (Chinese typography convention)
- Pangu spacing 盘古之白 (space between CJK and Latin: `使用 Claude` not `使用Claude`)
- One font per sentence

### Aesthetic Notes for This System

Playful is a hand-crafted editorial system built on Syne (quirky humanist display) plus Space Grotesk (warm geometric body) on a peach-clay canvas. The Chinese transfer is exceptionally strong because both Chinese faces selected here carry the same "warm, hand-touched, independent studio" register as the Latin pairing.

**站酷快乐体 ZCOOL KuaiLe** is a rounded, friendly Chinese display face with quirky humanist proportions — the closest CDN-available equivalent to Syne's expressive studio voice. At display sizes (`--size-title`, 88px, to `--size-display`, 144px), KuaiLe reads as a contemporary independent Chinese studio voice, not a corporate or formal one. It pairs naturally with the peach canvas and charcoal ink. **Drop the negative letter-spacing (-0.01em to -0.03em) for Chinese display** — KuaiLe is designed on a square em-box and tightening causes glyph collision. The face's intrinsic warmth replaces what negative tracking does for Syne.

**思源黑体 Noto Sans SC** is a clear, neutral Chinese sans-serif for body reading; the peach canvas and KuaiLe display carry the warmth. Set every Chinese body paragraph and label in Noto Sans SC 400. The eyebrow label treatment (0.15em letter-spacing + uppercase in Latin) does not transfer to CJK; for Chinese eyebrows, use Noto Sans SC at the same `--size-label` (24px) with letter-spacing 0 and no uppercase — small size alone reads as label.

The double-stroke offset border, the small ±3deg rotations, the organic blob shapes, the SVG scribbles — all script-agnostic. The single-color discipline (peach + charcoal) and the hand-crafted aesthetic survive the script switch fully.

The system's typographic rhythm (Syne-vs-Space-Grotesk contrast) becomes (KuaiLe-vs-Noto Sans SC contrast) in pure Chinese — both pairs carry the same "expressive editorial built on a reliable grid" rhythm. Statistics and numerals are pure digits and transfer unchanged in Syne 800; only when a stat carries a Chinese unit suffix (`亿`, `万`) does the suffix glyph fall through to KuaiLe.

### Known CJK Gap

ZCOOL KuaiLe is a single-weight face (400); Noto Sans SC has weights but the body stays at 400. The system's reliance on weight contrast (Syne 700 vs 800 for sub-display hierarchy; Space Grotesk 400 vs 500 vs 600 for label hierarchy) collapses to size-only hierarchy in pure Chinese. This is not a meaningful loss — Playful's hierarchy is primarily size-driven anyway, and the missing weight steps don't change the visual rhythm enough to matter. The rotation, scribble, and double-border treatments carry the system's character regardless of weight availability.

## Iteration Guide

1. Any new card uses `.rough-box`: the 4px charcoal outline, peach fill (or `rough-box filled-block` if inverted), 32px padding, and the 3px `::before` ghost outline down-and-right.
2. Any new card carries a small rotation (±0.5–3deg). Alternate rotation direction with neighboring cards; never align all cards to the same angle.
3. Any new headline uses Syne at weight 700–800 with negative letter-spacing. If the headline is the primary slide moment, reach for `{typography.headline}` or `{typography.display}` — not `{typography.title}` (which is sub-region scale).
4. Any new body or label uses Space Grotesk at weight 400–600. Use `{typography.label-eyebrow}` (`.eyebrow`, `--size-label` 24px, weight 600, uppercase, 0.15em tracking) for the small label above a headline.
5. Any new statistic or numeral uses Syne at weight 800 with negative letter-spacing. Even inline numerals at `--size-subtitle` (44px) follow the display-weight convention.
6. Any new slide gets at least one `.scribble-svg` mark in a corner — squiggle, star, circle, arrow. The class gives it the 3px `{colors.text}` stroke with rounded caps.
7. Any decorative shape uses asymmetric organic border-radius (blob), sharp corners (rectangle) or 50% (round). Avoid small rounded corners on the signature pieces.
8. If the slide negative space feels heavy, add a `.blob-fill` or a `.blob-frame-organic` anchored to a corner the content does not occupy.
9. Charts (bar, donut, line) use only `{colors.text}` and `{colors.bg-alt}` as fills. Do not introduce chromatic chart palettes.
10. Cards may be either outlined (default — canvas fill, charcoal border, charcoal text) or inverted (charcoal fill, peach text). Inverted cards are the system's emphasis device; reserve them for the cell you want to anchor the slide's attention.

## Known Gaps

- The system loads two Google Fonts (Syne, Space Grotesk) over the network. If fonts fail to load, the fallback sans-serif will render but the system's voice will be lost. Self-hosting is recommended for production.
- The rough-box's ghost outline runs 14px past the card's bottom and right edges. Cards set against the slide's bottom or right edge may have their ghost outline clipped; keep them inside the slide padding.
- The peach canvas (#F0C8A0) has a strong cultural register (earthy, warm, slightly rustic). It does not pair well with cool-toned brand palettes and is not interchangeable with a neutral cream or white — the warmth is foundational.
- Image placeholders (`{colors.bg-alt}` fills with a centered "IMG 01" label) are stubs only. Production decks need real images that respect the warm palette; cool-toned photos will fight the canvas.
- There is no defined dark-mode variant. The system is single-mode (warm peach canvas only).
