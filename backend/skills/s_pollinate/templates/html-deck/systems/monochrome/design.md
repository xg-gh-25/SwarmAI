---
version: alpha
name: Monochrome (Ivory Ledger)
register: professional
description: A literary editorial system rendered in black ink on cream paper. Ultra-light geometric sans (Jost at weight 200–300) carries every headline and the body; Lora serif sets pull-quote text (italic) and insight-card titles (roman); JetBrains Mono provides the labels, captions and structural chrome. There are no chromatic accents — every color in the palette is a graphite or cream tone, and "accent" simply means "darker ink." The aesthetic borrows from independent research reports, scholarly monographs, and the quietest end of contemporary editorial design — closer to a printed journal than a tech presentation.

colors:
  cream-paper: "#FAFADF"
  cream-paper-2: "#F2F2D2"
  cream-paper-3: "#F0F0D4"
  cream-warm: "#F5F0E4"
  ink-black: "#1A1A16"
  ink-graphite: "#5E5E54"
  ink-graphite-light: "#8A8A80"

color-aliases:
  c-bg: cream-paper
  c-bg-light: cream-paper
  c-bg-cream: cream-warm
  c-fg: ink-black
  c-fg-light: ink-black
  c-fg-2: ink-graphite
  c-fg-3: ink-graphite-light
  c-accent: ink-black
  c-border: ink-black
  c-border-light: ink-black

typography:
  display:
    fontFamily: "Jost, Noto Sans SC, system-ui, sans-serif"
    fontWeight: 200
    lineHeight: 0.96
    letterSpacing: -0.02em
  h1:
    fontFamily: "Jost, Noto Sans SC, system-ui, sans-serif"
    fontWeight: 200
    lineHeight: 1.1
    letterSpacing: -0.01em
  h2:
    fontFamily: "Jost, Noto Sans SC, system-ui, sans-serif"
    fontWeight: 300
    lineHeight: 1.2
  h3:
    fontFamily: "Jost, Noto Sans SC, system-ui, sans-serif"
    fontWeight: 400
    lineHeight: 1.3
  lead:
    fontFamily: "Jost, Noto Sans SC, system-ui, sans-serif"
    fontWeight: 300
    lineHeight: 1.65
  body:
    fontFamily: "Jost, Noto Sans SC, system-ui, sans-serif"
    fontWeight: 300
    lineHeight: 1.7
  caption:
    fontFamily: "Jost, Noto Sans SC, system-ui, sans-serif"
    fontWeight: 300
    lineHeight: 1.55
  label:
    fontFamily: "JetBrains Mono, monospace"
    fontWeight: 400
    letterSpacing: 0.12em
    textTransform: uppercase
  quote-serif:
    fontFamily: "Lora, Noto Serif SC, Georgia, serif"
    fontWeight: 400
    lineHeight: 1.35
  insight-serif:
    fontFamily: "Lora, Noto Serif SC, Georgia, serif"
    fontWeight: 400
    lineHeight: 1.15
  stat-value:
    fontFamily: "Jost, Noto Sans SC, system-ui, sans-serif"
    fontWeight: 200
    lineHeight: 1.0
    letterSpacing: -0.03em
  flow-num:
    fontFamily: "Jost, Noto Sans SC, system-ui, sans-serif"
    fontWeight: 200
    lineHeight: 1.0
    letterSpacing: -0.02em



components:
  rule:
    width: 36px
    height: 1px
    background: "{colors.ink-black}"
    description: "A 36-pixel hairline accent rule. The system's signature small punctuation mark — appears under chapter labels, beside kickers, above stat values."
  tag:
    border: "1px solid {colors.ink-black}"
    padding: "0.3em 0.8em"
    fontFamily: "{typography.label.fontFamily}"
    letterSpacing: 0.12em
    textTransform: uppercase
    description: "Bordered inline tag for version numbers, status labels."
  dash-list:
    content: "—"
    color: "{colors.ink-graphite-light}"
    fontFamily: "{typography.label.fontFamily}"
    description: "A list whose items each carry an em-dash marker in muted graphite JetBrains Mono. The standard list mark; never a dot, never a check."
  insight-card:
    background: "{colors.cream-warm}"
    borderRadius: 21px
    padding: 48px
    description: "Tall rounded-rectangle card in cream tone (one of three near-identical creams). Holds a Lora roman h3 title on top and a Jost body block at the bottom."
  stat-cell:
    borderTop: "1px solid {colors.ink-black}"
    padding: "32px 32px 32px 0"
    description: "Rule-topped vertical cell with a weight-200 numeral (.stat-value), a Jost label, and a mono source note."
---

## On the deck stage

This system is used on Pollinate's fixed 1920×1080 `<deck-stage>`: start from
`shared/html-template.md`. The **Theme CSS** below goes into `src/shared.css` right after
`shared/viewport-base.css`. It sets this system's palette (`--c-*`), the roles the base styles
read (`--slide-bg`, `--ink`, `--accent` …), its font stacks with their Simplified Chinese
faces, its type scale in stage pixels, and a few signature classes. Its font links are under
§ CJK & International Content › Loading.

The rest of this document describes the source template the system was drawn from. Every
size in this document is a stage pixel the Theme CSS sets. Navigation, slide transitions, progress bars,
nav buttons and keyboard hints it describes belong to that source template: the deck stage
navigates, so do not draw them on slides. Where it shows a slide number, write the empty
marker `<span data-slide-counter><span data-slide-number="2"></span> / <span data-slide-total="2"></span></span>`; the deck runtime fills in the number and the total
when the deck is rendered.

## Theme CSS

```css
/* Monochrome (Ivory Ledger): Theme CSS for the 1920x1080 deck stage. Paste it whole into src/shared.css
   after shared/viewport-base.css (shared/html-template.md). */
:root {
    /* palette */
    --c-cream-paper: #FAFADF;
    --c-cream-paper-2: #F2F2D2;
    --c-cream-paper-3: #F0F0D4;
    --c-cream-warm: #F5F0E4;
    --c-ink-black: #1A1A16;
    --c-ink-graphite: #5E5E54;
    --c-ink-graphite-light: #8A8A80;
    /* roles read by viewport-base.css */
    --stage-bg: var(--c-cream-paper);
    --slide-bg: var(--c-cream-paper);
    --ink: var(--c-ink-black);
    --ink-muted: var(--c-ink-graphite);
    --accent: var(--c-ink-black);
    --rule: rgba(26, 26, 22, 0.22);
    /* fonts: Latin first, then Simplified Chinese, then generic */
    --font-display: 'Jost', 'Noto Sans SC', sans-serif;
    --font-body: 'Jost', 'Noto Sans SC', sans-serif;
    --font-label: 'JetBrains Mono', 'Noto Sans SC', monospace;
    /* type scale, stage px */
    --size-display: 144px;
    --size-title: 80px;
    --size-subtitle: 44px;
    --size-body: 30px;
    --size-label: 24px;
    --size-caption: 24px;
    --weight-display: 200;
    --weight-title: 300;
    --weight-body: 300;
    --leading-display: 1.0;
    --leading-title: 1.2;
    --leading-body: 1.7;
    --tracking-display: -0.02em;
    --tracking-title: -0.01em;
    --label-transform: uppercase;
    --label-tracking: 0.12em;
}
:root:lang(zh) { --weight-display: 700; --weight-title: 500; --weight-body: 400; }
deck-stage .serif { font-family: 'Lora', 'Noto Serif SC', serif; }
deck-stage .ledger { border-top: 1px solid var(--ink); border-bottom: 1px solid var(--ink); padding: 20px 0; }
deck-stage .eyebrow { color: var(--ink-muted); }
/* insight card: an h3 title (Lora roman) on top, the Jost body block pushed to the bottom */
deck-stage .insight-card { display: flex; flex-direction: column; justify-content: space-between; gap: 32px; padding: 48px; background-color: var(--c-cream-warm); border-radius: 21px; color: var(--ink); }
deck-stage .insight-card h3 { font-family: 'Lora', 'Noto Serif SC', serif; font-size: var(--size-subtitle); font-style: normal; font-weight: 400; line-height: 1.2; }
/* the 36px short rule: the system's signature punctuation mark */
deck-stage .rule { display: block; width: 36px; height: 1px; background-color: var(--ink); }
/* bordered mono tag for a version number or a status */
deck-stage .tag { display: inline-block; border: 1px solid var(--ink); padding: 0.3em 0.8em; font-family: var(--font-label); font-size: var(--size-label); letter-spacing: var(--label-tracking); text-transform: var(--label-transform); }
/* em-dash list: a muted mono dash in a marker column, never a dot */
deck-stage .dash-list { list-style: none; padding-left: 0; }
deck-stage .dash-list > li { display: grid; grid-template-columns: 1.2em 1fr; }
deck-stage .dash-list > li::before { content: "\2014"; font-family: var(--font-label); color: var(--c-ink-graphite-light); }
/* stat cell: a rule-topped cell, its weight-200 numeral on top */
deck-stage .stat-cell { display: flex; flex-direction: column; gap: calc(var(--gap) / 2); border-top: 1px solid var(--ink); padding: 32px 32px 32px 0; }
deck-stage .stat-value { font-family: var(--font-display); font-size: var(--size-title); font-weight: var(--weight-display); line-height: 1.0; letter-spacing: -0.03em; }
```


## Overview

Monochrome (Ivory Ledger) is a **literary editorial system** built on a single material constraint: black ink on cream paper, and nothing else. The palette has eight tokens, but seven of them are tonal variations of cream or graphite. There is no chromatic accent — the "accent" color is just darker ink. The result is a system that reads as a carefully typeset research report or a quiet contemporary monograph, not a presentation.

The typeface stack is a three-voice editorial pairing. **Jost** at weights 200 and 300 carries every display, headline and body line (`--font-display` and `--font-body`) — its geometric sans construction stays calm at ultra-light weights and the contrast between weight 200 (display) and weight 300 (body) is the system's primary typographic rhythm. **Lora** serif (the Theme CSS's `.serif` class and the insight-card title) is reserved for two specific moments: the body text of a pull-quote, set italic, and the title of an insight card, set roman. The serif provides the only typographic warmth in the system — wherever it appears, it signals "this is the human voice." **JetBrains Mono** at weight 400 (`--font-label`) carries every structural marker: chrome labels, eyebrows, tags, version numbers, captions, footer text, bullet dashes, axis labels, dates. Mono is uppercase and tracked at 0.12em or wider.

The palette functions in three roles. **Cream paper** (`{colors.cream-paper}` and its three near-identical sibling tones) is the canvas — slides are never white, always a warm off-yellow cream. **Black ink** (`{colors.ink-black}` — actually #1A1A16, a very dark olive-black) is every text moment, every border, every divider, every shape fill that isn't decorative cream. **Graphite** in two tones (`{colors.ink-graphite}` for secondary text, `{colors.ink-graphite-light}` for tertiary) handles muted copy. That's the whole color system.

Depth is achieved entirely through **1px hairline rules** and **generous whitespace**. There are no drop shadows, no gradients, no elevation, no atmospheric effects. When two regions need separation, a 1px black line divides them. When a region needs visual weight, it gets more padding, not a fill change. The insight-card surfaces are nearly indistinguishable from the page itself — the cards are defined by their corner radius and padding, not by a contrast jump.

**Density philosophy: sparse.** Ivory Ledger reads as elegant when generous whitespace dominates and a single typographic moment anchors the slide. The slide padding is `--pad-x` (120px) left and right and `--pad-y` (96px) top and bottom, and content typically uses only the middle 60–70% of the slide. A slide that fills 80% of its area with type reads as cramped and breaks the editorial reading. The system is asking the agent to leave space — to let a single Jost-200 headline carry an otherwise nearly-empty slide. When density is required (a research timeline, a two-column dense-text spread, a 12-row table), the system holds together only because the type is so light and the rules so thin that even dense content reads as airy.

**Key Characteristics:**
- Cream paper background (`{colors.cream-paper}`) on every slide — never white, never dark by default. The cream is the surface, not a stylistic choice.
- Ultra-light Jost (weight 200 for display, weight 300 for body) is the dominant typographic voice.
- Lora serif appears in two specific moments: pull-quote bodies (italic) and insight-card titles (roman). Nowhere else.
- JetBrains Mono uppercase with 0.12em+ tracking handles every structural label, chrome tag, caption, axis, and bullet marker.
- The system has no chromatic accent. The accent color is `{colors.ink-black}` — slightly darker ink.
- All structural separation is 1px hairline rules in black, plus the signature 36px short rule (`{components.rule}`) used as a small punctuation mark.
- The bullet list marker is an em-dash in muted graphite via JetBrains Mono (`{components.dash-list}`).
- Generous whitespace inside the 120px side padding; content never runs to the edges.

## Colors

### Palette

- **Cream Paper** (`{colors.cream-paper}` — #FAFADF): The default surface. Warm off-yellow, never pure white. Every slide background is this color or a near-identical variant.
- **Cream Paper Alt** (`{colors.cream-paper-2}` — #F2F2D2): A slightly deeper cream for inset surfaces. Used sparingly — the difference from the default cream is barely perceptible.
- **Cream Paper Deep** (`{colors.cream-paper-3}` — #F0F0D4): The image-placeholder fill. Slightly more saturated cream that distinguishes a void rectangle from the slide surface.
- **Cream Warm** (`{colors.cream-warm}` — #F5F0E4): The insight / timeline slide background, a warmer tone that signals these slides as related sub-aesthetic moments within the deck.
- **Ink Black** (`{colors.ink-black}` — #1A1A16): Every text moment, every rule, every divider, every border. A very dark olive-black, not pure black — chosen for warmth against the cream paper.
- **Ink Graphite** (`{colors.ink-graphite}` — #5E5E54): Secondary text color. Used for muted lead copy, body paragraphs in dense slides, and labels that need to step back from headline weight.
- **Ink Graphite Light** (`{colors.ink-graphite-light}` — #8A8A80): Tertiary text. Used for kickers, axis labels, source notes, bullet markers, footer chrome — anything that should read as barely-present structural metadata.

### Defaults

- **Default surface background**: `{colors.cream-paper}`. The system is single-surface by default.
- **Default primary headline color**: `{colors.ink-black}`. Headlines never appear in graphite or any other tone.
- **Default body text color**: `{colors.ink-black}` for primary copy on light slides; `{colors.ink-graphite}` for muted lead paragraphs.
- **Default kicker / label color**: `{colors.ink-graphite-light}` — the most muted graphite. Labels should sit back, not lead.
- **Default border / divider color**: `{colors.ink-black}` — every divider is solid black. There is no muted border tone.
- **Default rule weight**: 1px. The system never uses thicker rules.
- **Default "accent" color**: `{colors.ink-black}` — the same as the primary text color. Accent in this system means darker emphasis ink, not a chromatic switch.
- **Default warmer-surface treatment for insight or timeline groups**: `{colors.cream-warm}` — used to tonally identify a group of slides without breaking the monochrome palette.

The system has no warm/cool pairing, no semantic color (no red for warning, no green for success), no chromatic emphasis. Every emphasis comes from typography (size, weight, italic switch) or from a rule, never from color.

## Colors (continued)

The three "insight card surfaces" (`--c-card-a`, `--c-card-b`, `--c-card-c`) are all near-identical cream tones (#FAFADF, #F5F0E4, #FAFADF). They are intentionally collapsed — the card distinction is meant to come from padding and serif title, not surface color. Treat the three card-surface tokens as effectively one surface.

## Typography

### Font Family

The system loads five faces: **Jost** (weights 200, 300, 400, 500, 600) carries all sans display and body; **Lora** (italic and roman, weights 400, 500, 600) carries only the pull-quote text and the insight-card title; **JetBrains Mono** (weights 300, 400, 500) carries every structural label and caption; **Noto Serif SC** is the CJK fallback for Lora; **Noto Sans SC** is the CJK fallback for Jost and for the mono labels.

The emotional register is deliberate:
- Jost reads as **quiet, geometric, almost mathematical** at weight 200. It is the system's editorial voice.
- Lora italic reads as **literary, personal, hand-set**. It signals "this is the voice of a human or a quote" — wherever it appears, the tone shifts from analytical to lyrical.
- JetBrains Mono reads as **archival, indexical, structural**. It is the system's catalog-card voice — version numbers, dates, axis labels, anything that's metadata rather than message.

### Type Scale

| Token | Size | Family | Weight | Use |
|---|---|---|---|---|
| `{typography.display}` | `--size-display` (144px) | Jost | 200 | Cover or opening hero display (the h1) — generous and airy |
| `{typography.h1}` | `--size-display` (144px) | Jost | 200 | Chapter-opening or section-break headline (the h1 of a sparse slide) |
| `{typography.h2}` | `--size-title` (80px) | Jost | 300 | Primary content-slide headline |
| `{typography.stat-value}` | `--size-title` (80px) | Jost | 200 | Numeral inside a stat cell (`.stat-value`); the metric layout's `.big-number` is set larger by the base |
| `{typography.quote-serif}` | the quote layout's blockquote size (the base sets it from `--size-subtitle`) | Lora italic (`.serif`) | 400 | Pull-quote body text |
| `{typography.insight-serif}` | `--size-subtitle` (44px) | Lora | 400 | Insight-card title (`.insight-card h3`) |
| `{typography.h3}` | `--size-subtitle` (44px) | Jost | 300 | Sub-headline, region heading, flow-step title |
| `{typography.lead}` | `--size-subtitle` (44px) | Jost | 300 | Lead paragraph (`.lead`) under a headline |
| `{typography.body}` | `--size-body` (30px) | Jost | 300 | Body paragraph and list item |
| `{typography.caption}` | `--size-caption` (24px) | JetBrains Mono | 400 | Image caption, source note, fine print (`.caption`) |
| `{typography.label}` | `--size-label` (24px) | JetBrains Mono | 400 | Kicker (`.eyebrow`), chrome label (`.label`), axis label, version tag (`{components.tag}`) |
| `{typography.flow-num}` | `--size-display` (144px) | Jost | 200 | Large step numeral in the steps layout (`.step-num`) |

### Defaults

- **Default primary section headline**: `{typography.h2}` (`--size-title`, 80px, at weight 300). Don't reach for `{typography.h1}` for a standard content slide — that size is for chapter breaks.
- **Default opening or cover display**: `{typography.display}` (`--size-display`, 144px, at weight 200).
- **Default body paragraph size**: `{typography.body}` (`--size-body`, 30px, at weight 300).
- **Default lead paragraph size**: `{typography.lead}` (`--size-subtitle`, 44px, at weight 300) when a paragraph is the single supporting block under a headline.
- **Default label / kicker size**: `{typography.label}` (`--size-label`, 24px).
- **Default weight for any display element**: 200. Jost at 200 is the system's display voice.
- **Default weight for body**: 300.

When unsure, the canonical pairing is `{typography.h2}` (weight 300) for the headline + one paragraph at `{typography.lead}` (weight 300) for the supporting block. The narrow weight gap (300 vs. 300, distinguished only by size) is correct — Ivory Ledger does not lean on heavy weight contrast.

### Signature Treatments

These treatments are **non-optional whenever the corresponding element type is used**:

- **Every Jost display, h1, h2, h3 element is mixed case** — never uppercase. Uppercase is reserved exclusively for JetBrains Mono labels.
- **Every label, kicker, chrome tag, footer, axis label, and source note uses JetBrains Mono uppercase with at least 0.12em positive tracking** (most are 0.14–0.18em). Mono in sentence case does not exist here.
- **The pull-quote body is always Lora italic.** Put the Theme CSS's `.serif` class on the blockquote and set it italic in the slide CSS; without it the base sets the blockquote in Jost, which reads as a different design system.
- **The insight-card title is always Lora roman (not italic).** The `.insight-card h3` rule sets it; the serif face is the card's defining visual signal.
- **The bullet-list marker is always an em-dash in JetBrains Mono colored `{colors.ink-graphite-light}` (`.dash-list`).** Never a dot, never a check, never a numeral.
- **Stat values, display headlines, and flow numerals all use Jost weight 200 with negative letter-spacing.** The combination of ultra-light weight and tight tracking is the system's display signature.
- **Headlines and body text are colored `{colors.ink-black}`; muted lead is `{colors.ink-graphite}`; labels are `{colors.ink-graphite-light}`.** Headlines never carry the graphite tones.

### Typography Principles

The rhythm of Ivory Ledger is **ultra-light Jost + Lora in two specific moments + tracked mono labels**. Switching Jost to a heavier weight (500+) for a headline reads as a different system. Setting body text in Lora reads as a different system. Setting a label in Jost rather than JetBrains Mono reads as a different system. The role of each face is narrow and unmoving.

Italic is used exclusively in Lora (pull-quote body) and not in Jost. Underline is not used anywhere. Bold is not used to emphasize body text — emphasis inside a paragraph is achieved either by Lora italic switch (rare) or by isolation through whitespace.

## Layout

### Canvas System

The deck stage scales, navigates and prints the slides; draw none of this.

### Padding and Gap Scale

| Token | Value | Use |
|---|---|---|
| `--pad-x` | 120px | Slide left and right padding |
| `--pad-y` | 96px | Slide top and bottom padding |
| `--gap` × 2 | twice `--gap` | Between major content sections |
| `--gap` | 32px | Between related elements (the slide's own flex gap) |
| `--gap` ÷ 2 | half `--gap` | Between tightly related elements |

Content sits inside this padding; leave the space empty rather than widening the content to fill it.

### Chrome Frame

Most content slides carry a **chrome header** and **chrome foot**: the header is a `flex space-between` row of two JetBrains Mono `.label`s, the foot is the base `.slide-foot` (a source on the left, the slide counter on the right), each separated from the slide body by a 1px solid `{colors.ink-black}` rule; the `.ledger` class draws a band with a 1px rule above and below. Cover-style, chapter-break, quote, and closing slide types suppress chrome and foot entirely.

## Depth and Elevation

### No Shadows, Hairline Rules Only

The system uses **zero box-shadow declarations** on any structural element. Depth is created through three mechanisms:

1. **1px hairline rules in solid `{colors.ink-black}`** — under chrome bands, above foot bands, between compare panels, above stat cells, across timeline tracks, across chart baselines. The rule is the divider, the separator, the structural mark.
2. **The 36px short rule** (`{components.rule}`) — a small punctuation mark used under chapter labels, beside kickers, or as a delicate accent break.
3. **Generous whitespace** — the primary depth signal is the 120px side padding and the space around each typographic moment.

### No Atmospheric Effects

There are no gradients, no glows, no textures, no grain overlays. Even the donut chart center cutout is just a same-color circle laid over the conic ring — there is no contrast jump.

## Shapes and Treatment

### Border Radius

| Value | Use |
|---|---|
| none (square) | Every structural element — image placeholders, stat cells, compare panels, tables, chart areas |
| 21px | Insight cards only (`{components.insight-card}`) |
| 50% (circle) | Pie/donut chart shape, timeline dots, vertical-timeline dots |
| pill | None — pills are not used |

The system is dominantly square-cornered. The 21px rounded radius on insight cards is the only structural soft edge and is the visual signal that distinguishes a card from a region.

### Border Weights

- **1px solid `{colors.ink-black}`** — the universal structural rule weight. Used for every divider, every chrome rule, every chart axis, every cell border.
- **2px solid `{colors.ink-black}`** — used only on the left edge of a pyramid-chart bar as a slightly stronger left-anchor for that specific chart type.

There is no thicker border weight, no dashed border (except a `1px dashed` graphite hint inside dense charts), no colored border.

### Decorative Element Types

**36px short rule** — A small 36px-wide × 1px-tall solid black horizontal accent rule (`{components.rule}`). The system's signature punctuation mark. Used under a chapter number, beside a kicker, or as a delicate section break.

**Kicker / mono eyebrow** — The base `.eyebrow`: a muted JetBrains Mono uppercase label at `--size-label` (24px) placed above a headline. The eyebrow is barely-there by design.

**Bordered tag** — A small inline element (`{components.tag}`) with a 1px black border and 0.3em × 0.8em padding, containing a mono uppercase string at `--size-label` (24px). Used for version tags or status labels.

**Bullet em-dash** — A `—` glyph in JetBrains Mono colored `{colors.ink-graphite-light}`, prepended to each item of a `{components.dash-list}` through a marker column (`grid-template-columns: 1.2em 1fr`).

**Insight card** — A 21px-rounded rectangle (`{components.insight-card}`) on a slightly warmer cream surface with 48px padding. Carries a Lora roman h3 title (`--size-subtitle`, 44px, weight 400) and a Jost body block (weight 300) pushed to the bottom of the card. The card is identified by its rounded corners and its serif title, not by a color contrast.

**Stat cell** — A vertical region with a 1px solid black top rule (`{components.stat-cell}`), containing a Jost-200 numeral (`.stat-value`, `--size-title`, 80px), a Jost label, and a mono source note at `--size-caption` (24px). Three stat cells side by side is the canonical arrangement.

**Timeline dot** — A small solid black circle with a 2px cream-warm border ring that punches through the horizontal connector rule, drawn in the slide's own CSS. The ring color matches the warm-cream slide surface so the dot reads as floating on the rule, not crossing it.

**Vertical timeline spine** — A 1px-wide vertical solid black line with a small solid black dot at the top of each entry, drawn in the slide's own CSS. Used in long chronological lists.

**Pie / donut chart** — A circle sized in stage pixels in the slide's own CSS, with a same-color circular cutout via `::after` to create the donut ring. The chart sits beside a legend column.

**Pyramid bar** — A horizontal bar with a 2px solid black left edge and a tonal cream-to-graphite fill computed via `color-mix(in srgb, ink-black N%, cream-paper)` where N ranges from 4% to 55% across the five levels. Widths step from 36% (top, darkest) to 100% (bottom, lightest).

**Vertical bar chart** — A muted graphite (`{colors.ink-graphite-light}`) bar at 50% opacity for default bars; a solid black bar at full opacity for the highlighted bar. The chart has a 1px black left axis and a 1px black baseline.

**Image placeholder** — A 1px-bordered `{colors.cream-paper-3}` rectangle with a centered mono label. Used until photography arrives.

**Process flow with no arrows** — Flow diagrams in this system are explicit about not using arrows between steps. Whitespace between steps implies sequence; the system declares this with a comment in the CSS.

## Do's and Don'ts

### Do
- Use the cream paper background (`{colors.cream-paper}`) on every slide. The single-surface canvas is the system's foundation.
- Set every headline in `{colors.ink-black}` and let the weight (Jost 200) and size do the work. Headlines never need a chromatic shift.
- Use Jost at weight 200 for any display moment. The ultra-light weight is the system's defining typographic voice.
- Reach for Lora italic only when the text is a pull-quote body; reach for Lora roman only when it's an insight-card title. The serif's two roles are non-overlapping.
- Use JetBrains Mono uppercase with at least 0.12em tracking for every structural label, axis tag, footer, and bullet marker. Mono is the catalog-card voice.
- Render every structural divider as a 1px solid black rule. There is no thicker, no muted, no dashed border in the system.
- Apply the em-dash marker in muted graphite via JetBrains Mono for every bullet list (`.dash-list`).
- Leave generous whitespace. Content should sit comfortably in the middle 60–70% of the slide; cramming content to the edges breaks the editorial reading.

### Don't
- Don't introduce a chromatic color. Red, blue, green, yellow do not exist in this system. The accent is darker ink.
- Don't use heavy weights (Jost 500, 600, 700) for headlines. The system reads as broken if display type weighs more than 300.
- Don't put a pull-quote in Jost. The Lora italic body is the quote's identity — switching to sans collapses the typographic distinction.
- Don't use box-shadow on any element. The system has no elevation.
- Don't use a card surface with chromatic contrast. Insight cards are identified by corner radius and serif title; a colored fill breaks the monochrome reading.
- Don't crowd a slide. The 120px side padding is the minimum margin, not space to fill — content needs to breathe.
- Don't use bold to emphasize body text. Inline emphasis is rare; when used, switch to Lora italic, not weight increase.
- Don't substitute the em-dash bullet marker with a dot, check, arrow, or numeral. The em-dash is the system's only list mark.
- Don't add a sidebar of rotated labels in the left gutter. The source dropped it as visual noise.
- Don't round any element other than insight cards (21px) or true circles (dots, donut). Square corners are the structural default.

## CJK & International Content

### Recommended Chinese Pairing

| Role | Latin face | Chinese face | Weight |
|---|---|---|---|
| Display / headline (Jost 200) | Jost | Noto Sans SC (思源黑体) | 700 (heaviest available; CJK at 200 reads as broken — see Aesthetic Notes) |
| Body / lead (Jost 300) | Jost | Noto Sans SC (思源黑体) | 400 |
| Pull quote / insight title (Lora italic / roman) | Lora | Noto Serif SC (思源宋体) | 400 |
| Label / mono chrome (JetBrains Mono) | JetBrains Mono | Noto Sans SC | 400 (do not force monospace on CJK; see Aesthetic Notes) |

### Mixed-Content Strategy

Strategy A — same `font-family` stack, Latin-first fallback. Each typographic token already lists `"Jost, Noto Sans SC, system-ui, sans-serif"` (or the Lora equivalent). Latin glyphs render in Jost / Lora; CJK glyphs automatically fall through to Noto Sans SC / Noto Serif SC. No per-language class needed. Mixed sentences like `使用 Claude 思考` render in one logical run with the correct face per script.

### Loading

The font links of this system. Copy them into the deck's `<head>` unchanged
(`shared/html-template.md`); the renderer caches and inlines them. They load every Latin and
Simplified Chinese family the Theme CSS names.

```html
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link href="https://fonts.googleapis.com/css2?family=Jost:wght@200;300;400;500;600&family=Lora:ital,wght@0,400;0,500;0,600;1,400;1,500&family=JetBrains+Mono:wght@300;400;500&family=Noto+Sans+SC:wght@300;400;500;700;900&family=Noto+Serif+SC:wght@400;500;700&display=swap" rel="stylesheet">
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

Ivory Ledger's defining trait is Jost at weight 200 — paper-thin geometric strokes against cream. **Noto Sans SC does not have a usable weight 200.** Its lightest weight (300) still reads heavier than Jost 200 because Chinese glyphs carry far more strokes per character. Set Chinese display in **Noto Sans SC 700** to match the *visual presence* of Jost 200 on the cream paper (counterintuitive, but Chinese readers perceive lighter weights as anemic at large sizes). For body, Noto Sans SC 400 against Jost 300 is the correct match — the cream-paper-and-graphite ink moment carries across scripts.

Lora italic is the system's "human voice" in pull-quote bodies. **Noto Serif SC has no italic.** Drop italic entirely for Chinese pull quotes; the serif face itself carries the editorial warmth. Don't try to fake italic with `font-style: italic` — Noto Serif SC will render an auto-slanted glyph that looks broken.

JetBrains Mono's uppercase tracked labels (0.12–0.18em) do not transfer to CJK. **Set Chinese labels in Noto Sans SC 400, mixed case, with letter-spacing reset to 0.** The "catalog-card" voice in Chinese is achieved through the small size and the cream-paper-light color, not through monospace + tracking. If a label is pure Latin (a version number, a date), keep it in JetBrains Mono uppercase as originally designed.

The em-dash bullet marker (`—`) works perfectly in Chinese — the Chinese em-dash is also `—` and renders the same width. Keep the marker as-is.

### Known CJK Gap

The 120px side padding and the light display were tuned for Latin's narrower glyph widths. Chinese characters are roughly square and consume more horizontal space at the same point size. Long Chinese headlines that would fit on one line in English may wrap to two. Set a pure-Chinese display headline about 15% smaller than `--size-display` in the slide CSS, or accept the wrap as part of the editorial rhythm.

## Iteration Guide

1. Any new slide background is `{colors.cream-paper}` (or `{colors.cream-warm}` for the insight/timeline sub-aesthetic). Never introduce a dark or chromatic background.
2. Any new headline uses Jost in mixed case at weight 200 (display, h1) or 300 (h2). Never reach for heavier weights.
3. Any new label, eyebrow, tag, or metadata text uses JetBrains Mono uppercase with at least 0.12em tracking colored `{colors.ink-graphite-light}`.
4. Any new structural divider is a 1px solid black rule. Use `{components.rule}` (36px short) for decorative accents and a full-width 1px `{colors.ink-black}` border (or the `.ledger` band) for region separation.
5. Any new pull-quote uses Lora italic at `{typography.quote-serif}` size. Quotes never appear in sans.
6. Any new card moment is an `{components.insight-card}`: 21px rounded corners and a Lora roman title. Don't introduce square cards or sans-titled cards.
7. Any new bullet list is a `{components.dash-list}`: the em-dash in muted graphite via JetBrains Mono.
8. Generous whitespace is a feature, not a missing layout. Don't fill space because it's available.
9. If you need to emphasize a moment, increase size or wrap a span in Lora italic. Do not introduce color.
10. Color tokens that look chromatic (e.g. `--c-accent`) are aliased to `{colors.ink-black}` — they exist for token compatibility but resolve to black. Don't add a chromatic value to them.

## Known Gaps

- The three insight-card surface tokens (`--c-card-a`, `--c-card-b`, `--c-card-c`) resolve to two near-identical values (#FAFADF, #F5F0E4). The card "color variation" is effectively cosmetic — cards are distinguished by serif title and padding, not surface tone.
- The pie/donut chart uses a `::after` pseudo cutout that requires the chart background to match the slide surface. Slides with a different background (e.g., the cream-warm variant) need the `--c-bg-light` token adjusted for the cutout to disappear correctly.
- The pyramid chart uses `color-mix(in srgb, ...)` which requires a modern browser. Older browsers will render the bars as solid `{colors.cream-paper}`.
- Lora italic at large sizes (the quote layout's blockquote) has noticeably wider stroke contrast than the surrounding Jost — this is intentional but creates a perceived weight jump. Don't compensate by making the surrounding text heavier.
- The bar chart's bars take inline `style="height: XX%"` declarations — there's no data-binding layer. Heights are computed manually.
- The system was originally named "Ivory Ledger" in the source comments. The template is exposed in the library as "Monochrome"; both names refer to the same design system.
