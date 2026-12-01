---
version: alpha
name: People's Platform
register: expressive
description: "A WPA-poster-meets-political-campaign presentation system built on three typefaces and a five-color palette that reduces to three functional roles. Alfa Slab One — a compressed slab serif — does all the heavy lifting at extreme sizes in pure uppercase. Caveat Brush drops in as a handwritten human interrupt: lowercase, slightly rotated, emotionally warm. DM Mono carries all metadata at tight uppercase tracking. The palette is electric cobalt blue, amber orange, and hot red — with red functioning exclusively as a shadow/depth color, never as a surface fill. Every slide gets a paper grain overlay that makes the whole deck feel screen-printed. The aesthetic is loud, confident, and populist — the kind of visual language that belongs on a protest placard, a union newsletter, or a campaign bus."

colors:
  blue: "#2C2CDC"
  blue-deep: "#1B1BB0"
  orange: "#F2A03A"
  orange-deep: "#E89321"
  red: "#E83A2A"
  red-deep: "#B7281C"
  cream: "#F4E9D6"
  paper: "#F5F2EA"
  ink: "#0E0E14"

typography:
  display-jumbo:
    fontFamily: "Alfa Slab One, serif"
    fontWeight: 400
    lineHeight: 0.82
    letterSpacing: -0.02em
    textTransform: uppercase
  display-hero:
    fontFamily: "Alfa Slab One, serif"
    fontWeight: 400
    lineHeight: 0.86
    letterSpacing: 0.005em
    textTransform: uppercase
  display-title:
    fontFamily: "Alfa Slab One, serif"
    fontWeight: 400
    lineHeight: 0.86
    letterSpacing: 0.005em
    textTransform: uppercase
  display-xl:
    fontFamily: "Alfa Slab One, serif"
    fontWeight: 400
    lineHeight: 0.88
    letterSpacing: 0.005em
    textTransform: uppercase
  display-lg:
    fontFamily: "Alfa Slab One, serif"
    fontWeight: 400
    lineHeight: 0.88
    letterSpacing: 0.005em
    textTransform: uppercase
  display-md:
    fontFamily: "Alfa Slab One, serif"
    fontWeight: 400
    lineHeight: 0.88
    letterSpacing: 0.005em
    textTransform: uppercase
  display-sm:
    fontFamily: "Alfa Slab One, serif"
    fontWeight: 400
    lineHeight: 1.04
    letterSpacing: 0.005em
    textTransform: uppercase
  stat-unit:
    fontFamily: "Alfa Slab One, serif"
    fontWeight: 400
    lineHeight: 1.0
    letterSpacing: 0
    textTransform: uppercase
  section-num:
    fontFamily: "Alfa Slab One, serif"
    fontWeight: 400
    lineHeight: 1.0
    textTransform: uppercase
  card-title:
    fontFamily: "Alfa Slab One, serif"
    fontWeight: 400
    lineHeight: 1.0
    textTransform: uppercase
  kpi-value:
    fontFamily: "Alfa Slab One, serif"
    fontWeight: 400
    lineHeight: 0.9
    textTransform: uppercase
  quote-mark:
    fontFamily: "Alfa Slab One, serif"
    fontWeight: 400
    lineHeight: 0.7
    textTransform: uppercase
  quote-body:
    fontFamily: "Alfa Slab One, serif"
    fontWeight: 400
    lineHeight: 1.08
    textTransform: uppercase
  item-title:
    fontFamily: "Alfa Slab One, serif"
    fontWeight: 400
    lineHeight: 1.0
    textTransform: uppercase
  item-title-sm:
    fontFamily: "Alfa Slab One, serif"
    fontWeight: 400
    lineHeight: 1.0
    textTransform: uppercase
  toc-entry:
    fontFamily: "Alfa Slab One, serif"
    fontWeight: 400
    lineHeight: 1.0
    textTransform: uppercase
  subtitle:
    fontFamily: "Alfa Slab One, serif"
    fontWeight: 400
    lineHeight: 1.0
    letterSpacing: 0.01em
    textTransform: uppercase
  cta:
    fontFamily: "Alfa Slab One, serif"
    fontWeight: 400
    letterSpacing: 0.02em
    textTransform: uppercase
  stamp:
    fontFamily: "Alfa Slab One, serif"
    fontWeight: 400
    letterSpacing: 0.04em
    textTransform: uppercase
  url:
    fontFamily: "Alfa Slab One, serif"
    fontWeight: 400
    letterSpacing: 0.02em
    textTransform: uppercase
  script-lg:
    fontFamily: "Caveat Brush, cursive"
    fontWeight: 400
    textTransform: lowercase
  script-md:
    fontFamily: "Caveat Brush, cursive"
    fontWeight: 400
    textTransform: lowercase
  body-lg:
    fontFamily: "Archivo Narrow, sans-serif"
    fontWeight: 500
    lineHeight: 1.4
    letterSpacing: 0
  body-md:
    fontFamily: "Archivo Narrow, sans-serif"
    fontWeight: 500
    lineHeight: 1.35
    letterSpacing: 0
  body-sm:
    fontFamily: "Archivo Narrow, sans-serif"
    fontWeight: 500
    lineHeight: 1.4
    letterSpacing: 0
  body-xs:
    fontFamily: "Archivo Narrow, sans-serif"
    fontWeight: 400
    lineHeight: 1.4
    letterSpacing: 0
  label:
    fontFamily: "DM Mono, monospace"
    fontWeight: 400
    lineHeight: 1.0
    letterSpacing: 0.18em
    textTransform: uppercase
  label-wide:
    fontFamily: "DM Mono, monospace"
    fontWeight: 400
    lineHeight: 1.0
    letterSpacing: 0.22em
    textTransform: uppercase
  label-accent:
    fontFamily: "DM Mono, monospace"
    fontWeight: 600
    lineHeight: 1.0
    letterSpacing: 0.16em
    textTransform: uppercase
  signoff:
    fontFamily: "DM Mono, monospace"
    fontWeight: 400
    lineHeight: 1.4
    letterSpacing: 0.20em
    textTransform: uppercase

spacing:
  pad-x: 120px
  pad-y: 96px
  gap: 32px
  section-border: 6px
  card-border: 5px
  inner-border: 3px
  frame-inset: 48px

canvas:
  width: 1920px
  height: 1080px

components:
  letterpress:
    textShadow: "0.04em 0.04em 0 {colors.red}, 0.08em 0.08em 0 {colors.red-deep}"
  inset-frame:
    border: "6px solid {colors.cream}"
    position: absolute
    inset: 48px
  kpi-card:
    border: "5px solid {colors.ink}"
    borderRadius: 0
    background: "{colors.paper}"
    color: "{colors.ink}"
    boxShadow: "6px 6px 0 {colors.red}"
  diamond-bullet:
    width: 24px
    height: 24px
    background: "{colors.red}"
    borderRadius: 4px
    transform: rotate(45deg)
  circular-stamp:
    width: 200px
    height: 200px
    borderRadius: 50%
    background: "{colors.cream}"
    color: "{colors.blue}"
    border: "6px solid {colors.orange}"
    transform: rotate(-9deg)
    boxShadow: "8px 8px 0 {colors.red}"
  grain:
    position: absolute
    inset: 0
    pointerEvents: none
    backgroundImage: "radial-gradient(rgba(0,0,0,.06) 1px, transparent 1px), radial-gradient(rgba(255,255,255,.05) 1px, transparent 1px)"
    backgroundSize: "3px 3px, 5px 5px"
    backgroundPosition: "0 0, 1px 2px"
    mixBlendMode: multiply
    opacity: 0.5
---

## On the deck stage

This system is used on Pollinate's fixed 1920×1080 `<deck-stage>`: start from
`shared/html-template.md`. The **Theme CSS** below goes into `src/shared.css` right after
`shared/viewport-base.css`. It sets this system's palette (`--c-*`), the roles the base styles
read (`--slide-bg`, `--ink`, `--accent` …), its font stacks with their Simplified Chinese
faces, its type scale in stage pixels, and a few signature classes. Its font links are under
§ CJK & International Content › Loading.

The rest of this document describes the system as drawn from its source template. Every size
in this document is a stage pixel the Theme CSS sets. The deck stage navigates, so draw no
navigation, slide transitions, progress bars, nav buttons or keyboard hints on slides. Where it shows a slide number, write the empty
marker `<span data-slide-counter><span data-slide-number="2"></span> / <span data-slide-total="2"></span></span>`; the deck runtime fills in the number and the total
when the deck is rendered.

## Theme CSS

```css
/* People's Platform: Theme CSS for the 1920x1080 deck stage. Paste it whole into src/shared.css
   after shared/viewport-base.css (shared/html-template.md). */
:root {
    /* palette */
    --c-blue: #2C2CDC;
    --c-blue-deep: #1B1BB0;
    --c-orange: #F2A03A;
    --c-orange-deep: #E89321;
    --c-red: #E83A2A;
    --c-red-deep: #B7281C;
    --c-cream: #F4E9D6;
    --c-paper: #F5F2EA;
    --c-ink: #0E0E14;
    /* roles read by viewport-base.css */
    --stage-bg: var(--c-cream);
    --slide-bg: var(--c-cream);
    --ink: var(--c-ink);
    --ink-muted: rgba(14, 14, 20, 0.72);
    --accent: var(--c-blue);
    --rule: var(--c-ink);
    /* fonts: Latin first, then Simplified Chinese, then generic */
    --font-display: 'Alfa Slab One', 'Noto Serif SC', serif;
    --font-body: 'Archivo Narrow', 'Noto Sans SC', sans-serif;
    --font-label: 'DM Mono', 'Noto Sans SC', monospace;
    /* type scale, stage px */
    --size-display: 168px;
    --size-title: 80px;      /* not 108: uppercase Alfa Slab One is wide, and at 108px a content title wrapped to three lines */
    --size-subtitle: 44px;
    --size-body: 30px;
    --size-label: 26px;
    --size-caption: 26px;
    --size-hero: 260px;
    --weight-display: 400;
    --weight-title: 400;
    --weight-body: 500;
    --leading-display: 0.88;
    --leading-title: 1.04;
    --leading-body: 1.45;
    --tracking-display: 0.005em;
    --tracking-title: 0.005em;
    --label-transform: uppercase;
    --label-tracking: 0.12em;
}
deck-stage h1, deck-stage h2 { text-transform: uppercase; }
:root:lang(zh) { --weight-display: 900; --weight-title: 900; }
deck-stage .script { font-family: 'Caveat Brush', cursive; color: var(--c-red); transform: rotate(-4deg); }
deck-stage > section.blue { background-color: var(--accent); color: var(--c-cream); --ink: var(--c-cream); --ink-muted: rgba(244, 233, 214, 0.8); --accent: var(--c-orange); }
deck-stage > section.orange { background-color: var(--c-orange); --accent: var(--c-blue-deep); }
deck-stage .col + .col { border-left: 6px solid var(--ink); padding-left: 36px; }
/* on the <section>: class="grain" (every slide), the screen-print halftone texture */
deck-stage > section.grain::after { content: ""; position: absolute; inset: 0; pointer-events: none; background-image: radial-gradient(rgba(0, 0, 0, 0.06) 1px, transparent 1px), radial-gradient(rgba(255, 255, 255, 0.05) 1px, transparent 1px); background-size: 3px 3px, 5px 5px; background-position: 0 0, 1px 2px; mix-blend-mode: multiply; opacity: 0.5; }
/* on the <section>: class="inset-frame" (blue slides), a 6px cream frame 48px inside the slide edge */
deck-stage > section.inset-frame::before { content: ""; position: absolute; inset: 48px; border: 6px solid var(--c-cream); pointer-events: none; }
/* class="letterpress" on orange or cream display text: the stacked offset shadow, scaled to the type */
deck-stage .letterpress { text-shadow: 0.04em 0.04em 0 var(--c-red), 0.08em 0.08em 0 var(--c-red-deep); }
/* cards are square, with a heavy ink border */
deck-stage .card { border: 5px solid var(--ink); border-radius: 0; }
/* class="card kpi-card": a KPI card on paper, ink text, the red offset shadow */
deck-stage .kpi-card { --ink: var(--c-ink); --ink-muted: rgba(14, 14, 20, 0.72); --accent: var(--c-blue); background-color: var(--c-paper); color: var(--ink); box-shadow: 6px 6px 0 var(--c-red); }
/* <ul class="diamond-bullet">: each item marked with a rotated red diamond (orange on a blue slide) */
deck-stage .diamond-bullet { list-style: none; padding-left: 48px; }
deck-stage .diamond-bullet > li { position: relative; }
deck-stage .diamond-bullet > li::before { content: ""; position: absolute; left: -48px; top: 10px; width: 24px; height: 24px; border-radius: 4px; background-color: var(--c-red); transform: rotate(45deg); }
deck-stage > section.blue .diamond-bullet > li::before { background-color: var(--c-orange); }
/* class="circular-stamp": the seal, a short uppercase word or two in a rotated cream circle */
deck-stage .circular-stamp { display: flex; flex: none; align-items: center; justify-content: center; width: 200px; height: 200px; padding: 24px; border-radius: 50%; border: 6px solid var(--c-orange); background-color: var(--c-cream); color: var(--c-blue); box-shadow: 8px 8px 0 var(--c-red); transform: rotate(-9deg); font-family: var(--font-display); font-size: var(--size-label); line-height: 1.1; text-align: center; text-transform: uppercase; }
```


## Overview

People's Platform is a **WPA-poster-meets-political-campaign slide system** — the visual language of conviction, the graphic register of public address. The slide surface is warm cream (`{colors.cream}` — #F4E9D6, the Theme CSS `--slide-bg`), and every slide gets a grain texture applied via a CSS pseudo-element (`.grain` on the `<section>`) that makes the whole deck feel screen-printed rather than rendered.

The typeface stack is a three-way class system. **Alfa Slab One** (`--font-display`) owns the stage at extreme sizes — compressed, slab-heavy, all caps, intrinsically authoritative. It is the voice that shouts. **Caveat Brush** (the `.script` class) is the human interrupt — handwritten, lowercase, slightly rotated, emotionally present. It is the voice that whispers. **DM Mono** (`--font-label`) is the bureaucratic record-keeper — monospace, tracked uppercase, at `--size-label` (26px) — the voice that accounts for things. **Archivo Narrow** (`--font-body`) is the workhorse body face: never used at display sizes, always condensed, weight 500 for readability.

The palette has five named colors but three functional roles. **Blue** (`{colors.blue}` — #2C2CDC) is the primary structural color: backgrounds for high-emphasis surfaces, the accent (`--accent`) on cream slides, text color on non-blue backgrounds. **Orange** (`{colors.orange}` — #F2A03A) is the energy color: stat figures, column numerals, accent text within blue surfaces. **Red** (`{colors.red}` — #E83A2A) is the depth color — it never appears as a surface fill, only as the first layer of a stacked text-shadow or box-shadow, the small diamond bullet and the `.script` annotation. Blue-deep and red-deep are the outer shadow layers in the double-stacked shadow system.

The signature depth technique is the **stacked offset text-shadow** (`.letterpress`): orange text casts a red shadow, which casts a red-deep shadow at twice the offset. This creates a three-layer quasi-3D letterpress effect that is the system's most recognisable trait. Box-shadows on decorative elements mirror the same treatment: `6px 6px 0 {colors.red}`.

**Key Characteristics:**
- Cream slide surface (`{colors.cream}` — #F4E9D6) with grain overlay via CSS pseudo-element on every slide.
- Stacked double text-shadow (`.letterpress`): `0.04em 0.04em 0 {colors.red}, 0.08em 0.08em 0 {colors.red-deep}`. The shadow scales with the font size.
- Alfa Slab One for all display and structural type — uppercase, line-height 0.88 (`--leading-display`) to 1.04 (`--leading-title`), letter-spacing 0.005em.
- Red (`{colors.red}`) functions as a shadow color — never a surface background.
- Heavy 6px ink borders for the major structural divisions (column separators, the inset frame); cards carry a 5px ink border.
- DM Mono labels at `--size-label` (26px), uppercase, tracked 0.12em, across all slides.
- Caveat Brush (`.script`) appears at `--size-subtitle` (44px) or larger, always lowercase, rotated -4deg — a deliberate roughness signal.
- Inset decorative frame (`.inset-frame`: 6px solid cream, 48px inside the slide edge) used on blue-background slides.

## Colors

### Primary Palette
- **Blue** (`{colors.blue}` — #2C2CDC): Electric cobalt. The dominant surface color for high-emphasis slides and structural elements. Used as full-slide background (`.blue` on the `<section>`), the accent on cream slides, and text on cream/paper surfaces.
- **Blue Deep** (`{colors.blue-deep}` — #1B1BB0): A darker blue. Used as the outermost layer of stacked text-shadows, and as the accent on orange slides. Never a surface fill.
- **Orange** (`{colors.orange}` — #F2A03A): Warm amber. The energy accent. Used for oversized stat numerals, column ordinals, the `.orange` slide surface, accent text within blue surfaces, and the circular stamp's border.
- **Orange Deep** (`{colors.orange-deep}` — #E89321): Darker amber. Reserved for the deepest shadow layer on orange elements. Not used as a surface fill.
- **Red** (`{colors.red}` — #E83A2A): Hot red. The depth color. Used in text-shadows and box-shadows — the first offset layer on display text, cards and stamps — and for the diamond bullet and the `.script` annotation. Never appears as a background or as headline or body text.
- **Red Deep** (`{colors.red-deep}` — #B7281C): Dark red. The outermost layer of the double text-shadow on display elements. Never a surface fill.

### Surface Palette
- **Cream** (`{colors.cream}` — #F4E9D6): Warm cream. The default slide surface (`--slide-bg`) and the stage around it; the text and border color on blue surfaces (inverted mode), and the inset frame border.
- **Paper** (`{colors.paper}` — #F5F2EA): Off-white with a warm cast, slightly warmer and less stark than #fff. The surface of the KPI card (`.kpi-card`).
- **Ink** (`{colors.ink}` — #0E0E14): Near-black with a barely-perceptible blue undertone. Used for all structural borders, body text, column dividers and card borders.

### Color Roles Summary
- **Blue surfaces** = high-emphasis, conclusive, authoritative moments
- **Paper/cream surfaces** = content-first, readable, subordinate moments
- **Orange** = the number, the energy, the thing that matters most on a given slide
- **Red** = never a color you see as a surface — a shadow you feel

## Typography

### Font Families
Three typefaces carry the system and each occupies a non-overlapping register; Caveat Brush adds the script interrupt:

**Alfa Slab One** (`--font-display`) is the primary voice. A compressed, heavy slab serif with strong verticals and blocky serifs. Used at weight 400 (the only weight available, which is intrinsically bold) in strict uppercase for all display type, from stamp text at `--size-label` (26px) to the metric layout's `.big-number`. Its compressed letterform means even massive sizes don't feel wide — they feel tall and column-like. The slight positive letter-spacing (0.005em) keeps glyphs from touching at large sizes.

**Caveat Brush** (the `.script` class) is the human voice. A rough handwritten script face used only at large sizes (`--size-subtitle`, 44px, or larger), always lowercase, always with a small rotation (the class sets -4deg). It appears at moments of warmth, transition, or informality — a script annotation in an otherwise rigidly structured deck. It is never used for body copy or labels.

**DM Mono** (`--font-label`) is the accounting voice. Monospace, `--size-label` (26px), tracked 0.12em, uppercase. It sets eyebrows and kicker labels (`.eyebrow`, `.label`), captions and source citations (`.caption`), and the slide counter. It is always a supporting element — the technical spec printed at the bottom of a poster, not the headline.

**Archivo Narrow** (`--font-body`) is the body voice. A condensed sans used for all running body copy: column descriptions, list item paragraphs, compare table cells, stat annotations, and the `.lead` and `.subtitle` lines. Weight 500 (`--weight-body`). Never used at display sizes.

### Display Scale

| Token | Size on the stage | Family | Use |
|---|---|---|---|
| `{typography.display-hero}`, `{typography.quote-mark}` | `--size-hero` (260px) | Alfa Slab One | Dominant closing or opening headline; decorative oversized quotation mark |
| `{typography.display-jumbo}` | the metric layout's `.big-number`, 1.6 × `--size-display` | Alfa Slab One | Oversized stat numeral |
| `{typography.display-title}`, `{typography.display-xl}` | `--size-display` (168px) | Alfa Slab One | Cover and section title (h1); column ordinal (`.step-num`) |
| `{typography.display-lg}`, `{typography.display-md}`, `{typography.display-sm}`, `{typography.stat-unit}` | `--size-title` (80px) | Alfa Slab One | Content slide title (h2); unit beside a stat |
| `{typography.kpi-value}` | `--size-title` (80px) | Alfa Slab One | KPI or card value (`.card-figure`) |
| `{typography.quote-body}` | the quote layout's blockquote, 1.45 × `--size-subtitle` | Alfa Slab One | Pull quote body text |
| `{typography.card-title}`, `{typography.section-num}`, `{typography.item-title}`, `{typography.cta}`, `{typography.url}` | `--size-subtitle` (44px) | Alfa Slab One | Card or column heading (h3), item ordinal, list item heading, call to action, URL |
| `{typography.item-title-sm}`, `{typography.toc-entry}` | `--size-body` (30px) | Alfa Slab One | Dense list item heading, contents entry |
| `{typography.stamp}` | `--size-label` (26px) | Alfa Slab One | Stamp or badge label (`.circular-stamp`) |

### Script Scale

| Token | Size on the stage | Use |
|---|---|---|
| `{typography.script-lg}` | `--size-title` (80px) | Prominent handwritten accent — transition word, emotional opener |
| `{typography.script-md}` | `--size-subtitle` (44px) | Smaller handwritten annotation — subtitle callout, sub-label |

Both script tokens are always lowercase and set with the `.script` class, which rotates them -4deg. Never use Caveat Brush without rotation.

### Body and Label Scale

| Token | Size on the stage | Family | Weight | Use |
|---|---|---|---|---|
| `{typography.subtitle}` | `--size-subtitle` (44px) | Archivo Narrow | 500 | Subtitle alongside a headline (`.subtitle`), lede (`.lead`) |
| `{typography.body-lg}`, `{typography.body-md}`, `{typography.body-sm}`, `{typography.body-xs}` | `--size-body` (30px) | Archivo Narrow | 500 | Paragraphs, column body, list items, compare cells |
| `{typography.label}`, `{typography.label-wide}` | `--size-label` (26px) | DM Mono | 400 | Metadata label, eyebrow, kicker (0.12em tracking) |
| `{typography.label-accent}` | `--size-body` (30px) | DM Mono | 500 | Highlighted metadata (e.g. section count) |
| `{typography.signoff}` | `--size-caption` (26px) | DM Mono | 400 | Captions, sources, footer sign-off, the slide counter |

### Typography Principles
Alfa Slab One is always uppercase — never use it in sentence case or lowercase; the Theme CSS sets h1 and h2 uppercase. Line-height at display sizes is tight: 0.88 (`--leading-display`) for large headlines, 1.04 (`--leading-title`) for content titles and multi-line text where line collision would occur. The 0.005em letter-spacing is nearly invisible but prevents glyph collision at large sizes.

The stacked text-shadow is the styling rule for orange and cream display text: add `.letterpress`, which casts `{colors.red}` at 0.04em and `{colors.red-deep}` at 0.08em, so the offset grows with the type.

DM Mono labels are always `--size-label` (26px), tracked 0.12em (`--label-tracking`). Never reduce the tracking on DM Mono — untracked, it reads as utilitarian rather than editorial.

Archivo Narrow is always weight 400 or 500. Never use it at display sizes. It is a supporting voice, not a headline voice.

## Layout

### Canvas System
Every slide is a 1920×1080 `<section>` on the deck stage, laid out with the base layouts (`data-layout` on the section). The deck stage scales, navigates and prints the slides; draw none of this.

### Spacing
- **Slide padding**: `--pad-x` (120px) left and right, `--pad-y` (96px) top and bottom.
- **Gap**: `--gap` (32px) between the blocks of a slide.
- **Frame inset** (48px): the distance from the slide edge to the decorative inset frame on blue-background slides.

### Structure
Columns side by side (`.col`) are divided by a 6px solid ink rule: every column after the first carries it on its left edge, 36px from its text. On a blue slide the rule is cream. The 6px rule is the dividing element of the system; there is no persistent bar across the top or bottom of a slide.

## Depth and Elevation

### Stacked Text-Shadow (Primary Technique)
The system's signature. Display text casts layered offset shadows in the same direction (bottom-right), creating a quasi-3D letterpress effect. The `.letterpress` class sets both layers in em, so one class serves every size: `0.04em 0.04em 0 {colors.red}, 0.08em 0.08em 0 {colors.red-deep}`.

The orange display text is the "face" layer; red is the "body"; red-deep is the "foot." The illusion is of a letterform with physical thickness.

### Box-Shadow (Secondary Technique)
Decorative elements use the same offset logic in box-shadow form: the KPI card casts `6px 6px 0 {colors.red}`, the circular stamp `8px 8px 0 {colors.red}`. This unifies the depth system: all elements in the deck cast shadows in the same direction at the same apparent light angle.

### Grain Texture (Atmospheric Depth)
Every slide carries the `.grain` class on its `<section>`, drawn on its `::after` pseudo-element: two overlapping radial-gradient dot grids at 3px and 5px pitch, with `mix-blend-mode: multiply` and 50% opacity. This simulates screen-print halftone texture, giving the flat digital surfaces a physical, printed quality. It is not elevation but atmosphere — the entire deck reads as produced rather than rendered.

### Flat Elements
DM Mono labels, ink column rules, body text, and grid lines are completely flat. No shadows on structural dividers.

## Shapes and Treatment

### Border Radius Scale
| Value | Use |
|---|---|
| 50% (circle) | The circular stamp |
| 4px | The diamond bullet (rotated 45deg to form a diamond) |
| 0 (square) | All structural elements: columns, cards, KPI cards, frames |

The system is almost entirely square. The only soft shapes are the circle of the stamp and the diamond bullet. The squareness of structural elements reinforces the printed/constructed aesthetic.

### Border Weights
- **6px solid `{colors.ink}`** — Primary structural borders: column separators.
- **6px solid `{colors.cream}`** — Inverted structural borders on blue surfaces: the inset frame, column separators on a blue slide.
- **6px solid `{colors.orange}`** — The circular stamp's ring.
- **5px solid `{colors.ink}`** — Cards and KPI cards.
- **3px solid `{colors.ink}`** — Fine structural lines a slide may draw itself: row separators, stat source dividers.

### Decorative Elements

**Inset frame** — `.inset-frame` on the `<section>`: a 6px solid cream border 48px inside the slide edge creates a second inner rectangle on blue-background slides. It reinforces the poster/placard aesthetic — the design within a design.

**Diamond bullet** — `<ul class="diamond-bullet">`: each item's `::before` is a 24px × 24px square in `{colors.red}` with a 4px radius, rotated 45deg, 48px left of the text. On a blue slide the diamond is `{colors.orange}`.

**Circular stamp** — A 200px circle (`{components.circular-stamp}`) rotated -9deg with a 6px orange border and an 8px red box-shadow, holding a word or two of Alfa Slab One at `--size-label` (26px). Functions as a seal — the physical-world approval mark on a bureaucratic document.

**Script annotation** — `.script`: Caveat Brush at `--size-subtitle` (44px) or larger, lowercase, rotated -4deg. Always appears adjacent to an Alfa Slab One headline it qualifies or interrupts — never alone.

**Column ordinal** — A large orange Alfa Slab One numeral with the letterpress shadow, followed by a DM Mono `.label` tag below it; in the steps layout it is the `.step-num` at `--size-display` (168px). This pairing (large orange numeral + small mono tag) is the system's standard way of labelling columns or sections.

**Grain overlay** — The `.grain` class on the `<section>` adds `::after` pseudo-element texture to every slide. It cannot be removed from a slide in this system — it is structural to the aesthetic.

## Do's and Don'ts

### Do
- Apply the grain overlay (`.grain` on the `<section>`) to every slide. It is not decorative — it is the surface that everything else is printed on.
- Use the stacked text-shadow (`.letterpress`) on all orange and cream display text. Shadowless Alfa Slab One reads flat and loses the letterpress character.
- Keep red a shadow color. The moment red appears as a headline or body text color or a background fill, the depth system collapses.
- Use Caveat Brush only at large sizes (`--size-subtitle`, 44px, or larger), always lowercase, always slightly rotated. Never for body text.
- Keep DM Mono labels at `--size-label` (26px) with the theme's 0.12em letter-spacing. The monospace face at body size with normal tracking reads as code, not editorial.
- Use the 6px border weight for major structural divisions. Thinner reads as SaaS; thicker looks like a design mistake.
- When a slide uses a blue background, use the inset frame (`class="blue inset-frame grain"`) — it distinguishes blue-background slides as "framed" rather than merely filled.
- Apply `{colors.orange}` as the numerals, values, and accent text on blue surfaces. Blue-on-orange or cream-on-blue are the only other permitted text combinations on dark surfaces.

### Don't
- Don't use red as a background or as headline or body text. It is a shadow material, not a surface material.
- Don't use Caveat Brush at body sizes or without rotation. Flat, small handwriting reads as untidy, not intentional.
- Don't apply Alfa Slab One in mixed case. The uppercase lock is essential to the slab's authority.
- Don't soften the border weights. 1px or 2px borders on structural elements break the printed-matter aesthetic.
- Don't round card or container corners. The Theme CSS sets cards and KPI cards strictly square.
- Don't use Archivo Narrow for headlines. It is a body and lede face only — it lacks the visual weight for display use.
- Don't use blue-deep or red-deep as surface colors. They are shadow values — their role is depth, not fill.
- Don't omit the diamond bullet (`.diamond-bullet`) rotation on list items. A 45deg-rotated square is a diamond; an upright square is a box — the shape signals hand-crafted, not generic.
- Don't vary the DM Mono font size. `--size-label` (26px) is the single size for monospace label text — increasing it for emphasis breaks the system; use `{typography.label-accent}` (`--size-body`, 30px, weight 500) as the sole exception.

## Responsive Behavior

The deck stage scales, navigates and prints the slides; draw none of this.

## CJK & International Content

### Recommended Chinese Pairing

| Role | Latin face | Chinese face | Weight |
|---|---|---|---|
| Display / title / quote (Alfa Slab One UPPERCASE) | Alfa Slab One | Noto Serif SC (思源宋体) | 900 |
| Script interrupt (Caveat Brush lowercase rotated) | Caveat Brush | — (no good equivalent; see Aesthetic Notes) | — |
| Body (Archivo Narrow 500) | Archivo Narrow | Noto Sans SC (思源黑体) | 500 |
| Label / mono (DM Mono UPPERCASE tracked) | DM Mono | Noto Sans SC | 400 (do not force monospace on CJK) |

### Mixed-Content Strategy

Strategy A — extend each token's `fontFamily` to include the Chinese face after the Latin face. Alfa Slab tokens become `"Alfa Slab One, Noto Serif SC, serif"`; Archivo Narrow tokens become `"Archivo Narrow, Noto Sans SC, sans-serif"`; DM Mono tokens become `"DM Mono, Noto Sans SC, monospace"`. Latin glyphs render in their original face; CJK falls through to the SC fallback automatically.

### Loading

The font links of this system. Copy them into the deck's `<head>` unchanged
(`shared/html-template.md`); the renderer caches and inlines them. They load every Latin and
Simplified Chinese family the Theme CSS names.

```html
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link href="https://fonts.googleapis.com/css2?family=Alfa+Slab+One&family=Caveat+Brush&family=Archivo+Narrow:wght@400;500;600;700&family=DM+Mono:wght@300;400;500&family=Noto+Serif+SC:wght@400;500;700;900&family=Noto+Sans+SC:wght@400;500;700;900&display=swap" rel="stylesheet">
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

People's Platform is a WPA-poster system built on three load-bearing typefaces, and **none of the three has a clean Chinese transfer**.

**Alfa Slab One** is a compressed slab serif at extreme sizes (up to `--size-hero`, 260px) in uppercase. There is no Chinese slab serif of equivalent weight and authority available on CDN. **Noto Serif SC at weight 900** is the closest match — it carries the slab-like heaviness and the structural authority — but it reads as more "literary monument" than "protest placard." Accept this register shift: Chinese versions of this system feel closer to a heritage-era public-notice board (think 大字报 or museum signage) than to a 1930s WPA poster. The stacked red text-shadow still applies and still carries the system's letterpress depth signature.

**Caveat Brush** is the "human interrupt" voice — lowercase, rotated, emotionally warm. **This does not transfer to Chinese.** Chinese brush calligraphy (Ma Shan Zheng / 马善政) carries cultural and traditional weight — it reads as ceremonial, formal, even bureaucratic, NOT the casual personal voice of Latin Caveat. **Recommended approach: leave the brush moment out entirely on pure-CJK slides.** A second option: use a short Latin word in Caveat Brush as the interrupt even within Chinese content (e.g., a script `yes!` annotation beside a Chinese headline) — this preserves the casual interrupt energy and signals "voice break" without invoking Chinese calligraphic tradition.

**DM Mono** uppercase tracked labels do not transfer to CJK. Set Chinese metadata in **Noto Sans SC 400** with letter-spacing reset to 0 and no uppercase. Pure-Latin tags (URLs, dates, edition numbers) keep DM Mono.

**Archivo Narrow** is condensed at weight 500. **Noto Sans SC has no condensed variant.** Use Noto Sans SC 500 at the original Archivo size and accept that Chinese body type sits slightly wider than Latin body type. The single-color paper canvas and the grain overlay absorb the width difference.

The stacked text-shadow (orange → red → red-deep) is the system's most recognizable trait. **It transfers perfectly to Chinese.** Apply it to every Chinese display headline in orange and the letterpress depth survives the script switch. The blue-and-orange-and-red palette is also fully script-agnostic.

The diamond bullet marker, the rotated rubber stamp, the inset cream frame, the 6px ink borders — all work unchanged in Chinese.

### Known CJK Gap

**Caveat Brush has no acceptable Chinese equivalent.** The "human interrupt" voice is structurally absent in a pure-CJK People's Platform deck. The two workarounds (drop the interrupt entirely; use Latin-in-Chinese for the script moments) are both visible aesthetic compromises — the populist-poster system loses one of its three voices when forced into pure Chinese. Mixed-content decks (English-led with Chinese accents, or vice versa) are the strongest fit for this template.

## Iteration Guide

1. The stacked shadow is a hard invariant — any new display element in orange or cream must carry it: add `.letterpress`, whose offsets scale with the type.
2. Any new slide with a blue background gets the inset frame (`.inset-frame` on the `<section>`: 6px cream, 48px inside the slide edge).
3. New columns or side-by-side panels follow the 6px ink separator convention (`.col`). Asymmetric layouts (e.g. 60/40 split) are fine as long as the separator border remains 6px.
4. New KPI or data cards use the `{components.kpi-card}` pattern (`class="card kpi-card"`): 5px ink border, paper background, red offset shadow. The number inside is the `.card-figure`, in Alfa Slab One.
5. New list items always use the diamond bullet (`.diamond-bullet` on the list): red on cream and orange slides, orange on blue slides.
6. If a new decorative stamp or badge is needed, use the `.circular-stamp`: Alfa Slab One, a box-shadow in `{colors.red}`, a -9deg rotation.
7. The grain overlay is a CSS pseudo-element on the `section` element — it must be present on every new slide via the `.grain` class.
8. Script (`.script`, Caveat Brush) text is an interrupt, not a default. Use it once per slide maximum, and only at `--size-subtitle` (44px) or larger.

## Known Gaps

- The grain overlay uses `mix-blend-mode: multiply`. This requires a semi-transparent background or a parent with a visible fill to produce the texture effect — on pure white or pure black surfaces the effect may be invisible.
- Archivo Narrow is loaded as a web font; the body stack falls back to Noto Sans SC and then `sans-serif`. Neither is condensed, so a fallback face sets body text noticeably wider than Archivo Narrow and may break layouts at tight grid configurations.
