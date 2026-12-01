---
version: alpha
name: Creative Mode
register: expressive
description: A neo-brutalist editorial presentation system built for 1920x1080 slides. The deck anchors on a warm cream canvas with heavy 4px ink borders, hard offset drop-shadows, and a bold four-color accent palette (forest green, hot pink, burnt orange, sunshine yellow). Display headlines run Archivo Black in pure uppercase — aggressive, loud, zero letter-spacing softness. Monospace labels in JetBrains Mono echo a typesetting rule-sheet. Body copy sits in Space Grotesk. Every slide uses flat color-blocking with no gradients, no rounded cards, and no subtlety. The aesthetic is part Bauhaus grid, part punk zine, part Swiss editorial.

colors:
  cream: "#EFE9D9"
  cream-2: "#E4DCC4"
  ink: "#0F0F0F"
  ink-2: "#2A2A2A"
  green: "#1F8A4C"
  green-dark: "#136636"
  pink: "#F06CA8"
  pink-dark: "#D14E8B"
  orange: "#E85A1F"
  yellow: "#F5C518"

typography:
  display-jumbo:
    fontFamily: "Archivo Black, sans-serif"
    fontWeight: 400
    lineHeight: 0.92
    letterSpacing: -0.01em
    textTransform: uppercase
  display-hero:
    fontFamily: "Archivo Black, sans-serif"
    fontWeight: 400
    lineHeight: 0.92
    letterSpacing: -0.01em
    textTransform: uppercase
  display-xl:
    fontFamily: "Archivo Black, sans-serif"
    fontWeight: 400
    lineHeight: 0.92
    letterSpacing: -0.01em
    textTransform: uppercase
  display-lg:
    fontFamily: "Archivo Black, sans-serif"
    fontWeight: 400
    lineHeight: 0.92
    letterSpacing: -0.01em
    textTransform: uppercase
  display-md:
    fontFamily: "Archivo Black, sans-serif"
    fontWeight: 400
    lineHeight: 0.92
    letterSpacing: -0.01em
    textTransform: uppercase
  display-sm:
    fontFamily: "Archivo Black, sans-serif"
    fontWeight: 400
    lineHeight: 0.92
    letterSpacing: -0.01em
    textTransform: uppercase
  display-xs:
    fontFamily: "Archivo Black, sans-serif"
    fontWeight: 400
    lineHeight: 0.95
    letterSpacing: -0.01em
    textTransform: uppercase
  stat-num:
    fontFamily: "Archivo Black, sans-serif"
    fontWeight: 400
    lineHeight: 0.9
    letterSpacing: 0
  step-num:
    fontFamily: "Archivo Black, sans-serif"
    fontWeight: 400
    lineHeight: 0.85
    letterSpacing: 0
  step-title:
    fontFamily: "Archivo Black, sans-serif"
    fontWeight: 400
    lineHeight: 1.0
    letterSpacing: 0
    textTransform: uppercase
  stamp-num:
    fontFamily: "Archivo Black, sans-serif"
    fontWeight: 400
    lineHeight: 0.9
    letterSpacing: 0
  marker-label:
    fontFamily: "Archivo Black, sans-serif"
    fontWeight: 400
    lineHeight: 1.0
    letterSpacing: 0
    textTransform: uppercase
  badge-label:
    fontFamily: "Archivo Black, sans-serif"
    fontWeight: 400
    lineHeight: 1.0
    letterSpacing: 0
    textTransform: uppercase
  table-head:
    fontFamily: "Archivo Black, sans-serif"
    fontWeight: 400
    lineHeight: 1.0
    letterSpacing: 0
    textTransform: uppercase
  table-label:
    fontFamily: "Archivo Black, sans-serif"
    fontWeight: 400
    lineHeight: 1.0
    letterSpacing: 0
    textTransform: uppercase
  body-lg:
    fontFamily: "Space Grotesk, sans-serif"
    fontWeight: 400
    lineHeight: 1.4
    letterSpacing: 0
  body-md:
    fontFamily: "Space Grotesk, sans-serif"
    fontWeight: 400
    lineHeight: 1.3
    letterSpacing: 0
  mono-label:
    fontFamily: "JetBrains Mono, monospace"
    fontWeight: 400
    lineHeight: 1.0
    letterSpacing: 0.06em
    textTransform: uppercase
  mono-kicker:
    fontFamily: "JetBrains Mono, monospace"
    fontWeight: 400
    lineHeight: 1.0
    letterSpacing: 0.14em
    textTransform: uppercase
  mono-tag:
    fontFamily: "JetBrains Mono, monospace"
    fontWeight: 400
    lineHeight: 1.0
    letterSpacing: 0.1em
    textTransform: uppercase
  mono-chart:
    fontFamily: "JetBrains Mono, monospace"
    fontWeight: 400
    lineHeight: 1.0
    letterSpacing: 0.08em
    textTransform: uppercase

spacing:
  slide-pad-x: 120px
  slide-pad-y: 96px
  grid-gap: 32px
  cell-pad: 28px 32px
  table-cell-pad: 18px 24px

canvas:
  width: 1920px
  height: 1080px

components:
  block:
    background: "{colors.yellow}"
    border: "4px solid {colors.ink}"
    padding: 36px
    hardShadow: "24px 24px 0 {colors.ink}"
    description: "Featured block with the large hard offset shadow. Yellow by default; .pink, .orange and .green fill it with another accent (cream text on green)."
  stat-cell:
    border: "4px solid {colors.ink}"
    padding: 28px 32px
    background: "{colors.cream}"
    description: "Grid cell of a stat or data grid: 4px ink border, no shadow. Cream by default; .green, .pink, .orange or .yellow fill it with an accent (cream text on green and orange)."
  step-card:
    border: "4px solid {colors.ink}"
    padding: 28px 32px
    background: "{colors.cream}"
    description: "Process-step card with the same border and accent modifiers as the stat cell; a sequence alternates cream with accents and ends on green."
  badge-rotated:
    background: "{colors.yellow}"
    border: "4px solid {colors.ink}"
    fontFamily: "Archivo Black, sans-serif"
    textTransform: uppercase
    transform: rotate(-4deg)
    description: "Rotated annotation badge."
  stamp:
    background: "{colors.pink}"
    border: "4px solid {colors.cream}"
    width: 340px
    height: 340px
    transform: rotate(-6deg)
    description: "Closing seal: a pink rotated square whose ::before draws a cream circular inner border; it holds an Archivo Black numeral or word."
---

## On the deck stage

This system is used on Pollinate's fixed 1920×1080 `<deck-stage>`: start from
`shared/html-template.md`. The **Theme CSS** below goes into `src/shared.css` right after
`shared/viewport-base.css`. It sets this system's palette (`--c-*`), the roles the base styles
read (`--slide-bg`, `--ink`, `--accent` …), its font stacks with their Simplified Chinese
faces, its type scale in stage pixels, and a few signature classes. Its font links are under
§ CJK & International Content › Loading.

Every size in this document is a stage pixel the Theme CSS sets. The deck stage scales,
navigates and prints the slides: draw no navigation, slide transitions, progress bars, nav
buttons or keyboard hints on a slide. Where it shows a slide number, write the empty
marker `<span data-slide-counter><span data-slide-number="2"></span> / <span data-slide-total="2"></span></span>`; the deck runtime fills in the number and the total
when the deck is rendered.

## Theme CSS

```css
/* Creative Mode: Theme CSS for the 1920x1080 deck stage. Paste it whole into src/shared.css
   after shared/viewport-base.css (shared/html-template.md). */
:root {
    /* palette */
    --c-cream: #EFE9D9;
    --c-cream-2: #E4DCC4;
    --c-ink: #0F0F0F;
    --c-ink-2: #2A2A2A;
    --c-green: #1F8A4C;
    --c-green-dark: #136636;
    --c-pink: #F06CA8;
    --c-pink-dark: #D14E8B;
    --c-orange: #E85A1F;
    --c-yellow: #F5C518;
    /* roles read by viewport-base.css */
    --stage-bg: var(--c-cream);
    --slide-bg: var(--c-cream);
    --ink: var(--c-ink);
    --ink-muted: rgba(15, 15, 15, 0.72);
    --accent: var(--c-green);
    --rule: var(--c-ink);
    /* fonts: Latin first, then Simplified Chinese, then generic */
    --font-display: 'Archivo Black', 'Noto Serif SC', sans-serif;
    --font-body: 'Space Grotesk', 'Noto Serif SC', sans-serif;
    --font-label: 'JetBrains Mono', 'Noto Serif SC', monospace;
    /* type scale, stage px */
    --size-display: 160px;
    --size-title: 80px;      /* not 96: uppercase Archivo Black is wide, and at 96px a content title wrapped to three lines */
    --size-subtitle: 40px;
    --size-body: 30px;
    --size-label: 24px;
    --size-caption: 24px;
    --size-hero: 220px;
    --weight-display: 400;
    --weight-title: 400;
    --weight-body: 400;
    --leading-display: 0.92;
    --leading-title: 0.95;
    --leading-body: 1.5;
    --tracking-display: -0.01em;
    --tracking-title: -0.01em;
    --label-transform: uppercase;
    --label-tracking: 0.1em;
}
deck-stage h1, deck-stage h2 { text-transform: uppercase; }
:root:lang(zh) { --weight-display: 900; --weight-title: 900; }
deck-stage .block { padding: 36px; border: 4px solid var(--ink); background-color: var(--c-yellow); box-shadow: 24px 24px 0 var(--ink); }
deck-stage .block.pink { background-color: var(--c-pink); }
deck-stage .block.orange { background-color: var(--c-orange); }
deck-stage .block.green { background-color: var(--c-green); color: var(--c-cream); }
deck-stage :is(.stat-cell, .step-card) { padding: 28px 32px; border: 4px solid var(--ink); background-color: var(--c-cream); }
deck-stage :is(.stat-cell, .step-card).pink { background-color: var(--c-pink); }
deck-stage :is(.stat-cell, .step-card).yellow { background-color: var(--c-yellow); }
deck-stage :is(.stat-cell, .step-card).orange { background-color: var(--c-orange); color: var(--c-cream); --ink-muted: var(--c-cream); }
deck-stage :is(.stat-cell, .step-card).green { background-color: var(--c-green); color: var(--c-cream); --ink-muted: var(--c-cream); }
deck-stage .badge-rotated { align-self: flex-start; padding: 12px 24px; border: 4px solid var(--ink); background-color: var(--c-yellow); font-family: var(--font-display); font-size: var(--size-label); text-transform: uppercase; transform: rotate(-4deg); }
deck-stage .stamp { position: relative; display: flex; align-items: center; justify-content: center; flex: none; width: 340px; height: 340px; border: 4px solid var(--c-cream); background-color: var(--c-pink); color: var(--c-cream); font-family: var(--font-display); font-size: var(--size-title); transform: rotate(-6deg); }
deck-stage .stamp::before { content: ""; position: absolute; inset: 36px; border: 4px solid var(--c-cream); border-radius: 50%; }
```


## Overview

Creative Mode is a **neo-brutalist editorial slide system** for 1920x1080 presentations. The foundational aesthetic choice is restraint of technique paired with aggression of expression: no rounded cards, no gradients, no shadows that suggest light sources — only flat color-blocking and hard offset drop-shadows (the "Risograph" or "screen-print" kind where the shadow is a sold same-color offset).

The canvas is warm cream (`{colors.cream}` — #EFE9D9) with near-black ink (`{colors.ink}` — #0F0F0F) for borders, text, and rules. Four accent colors fire at full saturation: forest green, hot pink, burnt orange, and sunshine yellow. These never blend — they collide on the slide and the collision is the design.

Headlines run **Archivo Black** (weight 400 due to the display face being intrinsically heavy) in strict uppercase with tight line-height (0.92). Font sizes are extreme: 220px for closing slides, 160px for titles. **JetBrains Mono** carries all metadata, section labels and axis labels — reinforcing a "designed artifact" or "technical manual" register. **Space Grotesk** handles all body paragraphs.

Each slide follows the same frame: a JetBrains Mono `.eyebrow` section label at the top, and a JetBrains Mono `.slide-foot` at the bottom (descriptor left, the slide counter right). Content lives inside the slide padding: 120px side gutters (`--pad-x`), 96px top and bottom (`--pad-y`).

**Key Characteristics:**
- Cream canvas (`{colors.cream}` — #EFE9D9) as the universal background; green (`{colors.green}` — #1F8A4C) used for the closing slide only.
- 4px solid ink borders on every structural element — cards, panels, table cells, chart axes.
- Hard offset box-shadows in place of blurred drops: `24px 24px 0` in ink on a featured `.block`.
- Archivo Black display type in uppercase with 0.92 line-height for extreme tightness.
- Four accent colors used as flat fills; each slide uses two or three of the four, never all simultaneously.
- Square corners everywhere; the only round shapes are decorative circles and the `.stamp`'s inner ring.

## Colors

### Canvas and Ink
- **Cream** (`{colors.cream}` — #EFE9D9): The universal slide background. Warm, not white. Distinguishes the deck from sterile white-background slides.
- **Cream 2** (`{colors.cream-2}` — #E4DCC4): One step darker cream. A subtle recessed surface: the fill of a comparison table or of a stacked block.
- **Ink** (`{colors.ink}` — #0F0F0F): Near-black used for all borders, body text, rules and chrome text. Not pure #000000 — slightly softened.
- **Ink 2** (`{colors.ink-2}` — #2A2A2A): Softer near-black for secondary body text, descriptions inside stat cells, chart footnotes.

### Accent Colors
- **Green** (`{colors.green}` — #1F8A4C): Forest green. The dominant accent. Works on stat cells, diagram panels, process steps, and as a full-slide background for maximum visual impact.
- **Green Dark** (`{colors.green-dark}` — #136636): Darker green variant — available for lever/depth decorative effects. Not used as a primary surface fill.
- **Pink** (`{colors.pink}` — #F06CA8): Hot pink. High energy. Works on toggle switch illustrations, section markers, stat cells, process steps, and stamp elements.
- **Pink Dark** (`{colors.pink-dark}` — #D14E8B): Darker pink for depth on decorative lever elements. Available for shadow-side accents.
- **Orange** (`{colors.orange}` — #E85A1F): Burnt orange. The hard drop-shadow color on featured blocks; also works as a stat cell fill, bar chart color, and table column background.
- **Yellow** (`{colors.yellow}` — #F5C518): Sunshine yellow. Works on decorative circles, process steps, rotated badges, and bar chart bars. A warm punctuation color.


## Typography

### Font Families
The system uses three typefaces, each in a strict register:
- **Archivo Black** — display headlines, step numbers, stat numbers, table labels, all uppercase presentation text. Intrinsically heavy, no additional font-weight needed.
- **JetBrains Mono** — all metadata: section labels, the slide foot, kicker labels, chart axes, legend rows, layer tags, figure notes. Carries the "technical spec" voice.
- **Space Grotesk** — body copy only: body column text (slide 2), stat cell descriptors, diagram subtext, step descriptions, closing strap.

### Display Scale
The slide is the 1920x1080 stage, so font sizes are far larger than web norms.

| Token | Size | Use |
|---|---|---|
| `{typography.display-jumbo}` | `--size-hero` (220px) | Jumbo title or closing headline |
| `{typography.display-hero}` | `--size-display` (160px) | Primary deck title or hero name (h1) |
| `{typography.display-xl}` | `--size-display` (160px) | Section-opening display headline |
| `{typography.display-lg}` | `--size-title` (80px) | Section headline alongside a panel (h2) |
| `{typography.display-md}` | `--size-title` (80px) | Mid-weight section headline |
| `{typography.display-sm}` | `--size-title` (80px) | Section headline for data-heavy layouts |
| `{typography.display-xs}` | `--size-title` (80px) | Section headline for grid layouts |
| `{typography.step-num}` | `--size-display` (160px), the steps layout's `.step-num` | Large ordinal numerals in stepped layouts |
| `{typography.stat-num}` | `--size-title` (80px) | Large numerals in stat or data cells |
| `{typography.stamp-num}` | `--size-title` (80px) | Numeral inside the `.stamp` |
| `{typography.marker-label}` | `--size-subtitle` (40px) | Featured marker or callout block label |
| `{typography.step-title}` | `--size-subtitle` (40px) | Card or step title (h3) |
| `{typography.table-head}` | `--size-subtitle` (40px) | Table header or label row text |
| `{typography.badge-label}` | `--size-label` (24px) | Text of the `.badge-rotated` |

### Monospace Scale
All JetBrains Mono text sits at `--size-label` (24px). Letter-spacing varies by use:
- Section labels: 0.1em (`--label-tracking`)
- Slide foot: 0.06em
- Kicker labels (inverted): 0.14em
- Chart axes: 0.08em (via `{typography.mono-chart}`)
- Legend rows: 0.06em
- Layer tags: 0.1em

### Body Scale
- `{typography.body-lg}` at `--size-body` (30px): Body copy for wide column layouts or lede paragraphs.
- `{typography.body-md}` at `--size-body` (30px): Body text in stat cells, diagram annotations and step descriptions; footnotes and strap lines at `--size-caption` (24px).

### Principles
Archivo Black has a line-height of 0.92 — headlines overlap their own cap-height, which is intentional. Uppercase lock is non-negotiable for the display face; lowercase Archivo Black breaks the editorial register. The monospace face uses generous letter-spacing (0.06–0.16em) to feel like a typewritten label. Never use letter-spacing on Archivo Black or Space Grotesk.

## Layout

### Canvas
The deck stage scales, navigates and prints the slides; draw none of this.

### Gutter System
- **Slide padding**: 120px left/right (`--pad-x`), 96px top/bottom (`--pad-y`). All content — headlines, body, grids, the section label and the slide foot — sits inside it.
- **Grid gap**: 32px (`--gap`) between cells and cards.
- Headlines occasionally run to the right padding edge, or are held to the left half of the slide to coexist with a right-panel diagram.

### Frame (All Slides)
Each slide opens with its section label (an `.eyebrow` in JetBrains Mono) and ends on the `.slide-foot`: a descriptor label on the left and the slide counter on the right, both in JetBrains Mono.

## Depth and Elevation

The system uses **zero blurred shadows**. Depth is expressed through two techniques:

### Hard Offset Shadow
The signature treatment: a second solid shape offset by a fixed amount in both X and Y. Two values are used:
- **Large offset** (24px 24px): A featured `.block` — `box-shadow: 24px 24px 0` in ink. A marker block may colour its offset orange with an ink ring around it in the slide's own CSS.
- **Medium offset** (18px 18px): Stacked blocks in a diagram, drawn by the slide — `box-shadow: 18px 18px 0 {colors.ink}`. Pure ink shadow only.

### Color-Block Contrast
Depth perception comes from juxtaposing surfaces: cream on cream-2 (table), ink on cream (kicker label), green on cream (a `.block.green` diagram panel). No shadow needed when contrast does the work.

### Flat Elements
Section label, slide foot, chart axis lines, legend swatches: flat, no shadow, no border-radius.

## Shapes and Treatment

### Border Radius
- **0 (square)**: All structural elements — stat cells, step cards, table cells, chart bars, diagram panels, stacked blocks. No rounding.
- **50% (circle)**: Decorative circles within a diagram (the yellow circle) and the `.stamp`'s inner ring.
- **Rotated elements**: The `.badge-rotated` rotates -4deg; the closing `.stamp` rotates -6deg. These are the system's only non-orthogonal placements.

### Borders
- **4px solid `{colors.ink}`**: All structural borders — `.stat-cell`, `.step-card`, `.block`, `.badge-rotated`, diagram panels, the outer table border.
- **4px solid `{colors.cream}`**: The `.stamp` and its inner ring.
- **2px solid `{colors.ink}`**: All internal structural lines — the compare layout's table rows (drawn in `--rule`, which is ink here), chart axes, bar outlines.

### Decorative Elements
- **Toggle switch**: Pink square with a lever shape (skewed div) and thick/dark underside, offset shadow in orange with ink border.
- **Stacked blocks**: Four overlapping absolute-positioned rectangles in pink, yellow, orange, cream-2 with 18px ink hard shadows.
- **Circle overlay**: Yellow circle centered in a green square — shape contrast acting as decorative figure.
- **Stamp**: The `.stamp` — a pink rotated square with a cream circular inner border — acts as a seal or approval mark.

## Do's and Don'ts

### Do
- Use 4px ink borders on every structural element. Thinner looks soft; thicker looks like a web component.
- Use hard offset shadows in exactly two sizes: 24px for featured hero blocks, 18px for diagram stacked blocks. Don't mix sizes.
- Stay uppercase on all Archivo Black usage. The font in sentence case reads as a different brand.
- Use the four accents in groups of two or three per slide. Every accent on one slide is noise.
- Reserve the green background for a single dominant slide. Its rarity is what gives it impact.
- Use JetBrains Mono for all labels, metadata, indices, figure notes, and axis text. Never use it for body or headlines.
- Keep line-height at 0.92 for all display text. Looser leading breaks the tight editorial register.
- Keep every slide's content inside the slide padding (`--pad-x` 120px, `--pad-y` 96px).

### Don't
- Don't round card corners. Rounding signals "friendly SaaS"; sharp corners signal "editorial precision."
- Don't use gradients, drop shadows with blur, or glow effects. All depth must come from hard offset or color contrast.
- Don't use Archivo Black in sentence case. Never lowercase the display face.
- Don't apply letter-spacing to Archivo Black (except at -0.01em which is already encoded). Extra tracking breaks its density.
- Don't introduce a fifth accent color. The four-color palette is the brand constraint.
- Don't use pure white (#ffffff) as a background. Cream is the canvas; white reads as blank.
- Don't use Space Grotesk for labels or metadata. That role belongs to JetBrains Mono.
- Don't add multiple typefaces. The three-family stack is complete.
- Don't center-align body text. All body copy is left-aligned; centered text breaks the grid discipline.
- Don't soften the stamp or badge rotation. The -4deg and -6deg angles are deliberate imperfection signals.

## Stage Behavior

The deck stage scales, navigates and prints the slides; draw none of this.

## CJK & International Content

### Recommended Chinese Pairing

| Role | Latin font | Recommended Chinese pairing | Source |
|---|---|---|---|
| Display / Headline (Archivo Black uppercase 400) | Archivo Black | 思源宋体 Noto Serif SC 900 | Google Fonts |
| Body (Space Grotesk 400) | Space Grotesk | 思源宋体 Noto Serif SC 400 | Google Fonts |
| Mono / Label (JetBrains Mono uppercase) | JetBrains Mono | JetBrains Mono (Latin/digit only — keep mono chrome in Latin) | Google Fonts |

### Mixed-Content Strategy

Use **Strategy A — single-font-stack with fallback**: declare Noto Serif SC *after* the Latin face in the same `font-family` stack so Latin glyphs render in Archivo Black / Space Grotesk and CJK glyphs fall through to NSC automatically. JetBrains Mono chrome stays Latin/digit-only — section labels, the slide foot, axis ticks, and figure notes do not need a CJK fallback (and JetBrains Mono has no CJK glyphs by design).

### Loading

The font links of this system. Copy them into the deck's `<head>` unchanged
(`shared/html-template.md`); the renderer caches and inlines them. They load every Latin and
Simplified Chinese family the Theme CSS names.

```html
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link href="https://fonts.googleapis.com/css2?family=Archivo+Black&family=Space+Grotesk:wght@300..700&family=JetBrains+Mono:wght@400..500&family=Noto+Serif+SC:wght@400;900&display=swap" rel="stylesheet">
```

### Universal CJK Adjustments

- **Line-height**: bump CJK body line-height to ~1.55 (from 1.4) — Hanzi need more vertical breathing than Latin lowercase. For display NSC 900 at 160–220px, keep line-height tight at ~1.0 (NSC heavy weight at display size needs less leading than Archivo Black).
- **Letter-spacing**: zero out `letter-spacing` on Hanzi runs (negative tracking that flatters Archivo Black caps jams Hanzi strokes together). Keep tight tracking only on Latin spans.
- **Text-transform**: drop `text-transform: uppercase` on any display/label/mono when content is Hanzi — Chinese has no case; forcing uppercase does nothing for Hanzi but breaks the rendering of any mixed Latin acronyms inside.
- **Punctuation**: use Chinese full-width punctuation (，。：；「」) for Chinese sentences, half-width (`,.:;""`) for Latin. Never mix half-width punctuation into a Chinese sentence.
- **No period on headlines**: Chinese headline convention omits the terminal 。 — strip it from display strings.
- **Pangu spacing**: insert a thin space (or a regular space) between adjacent Hanzi and Latin/digit runs (e.g. `2026 年`, `AI 产品`). Improves readability of mixed runs.
- **One font per sentence**: don't switch CJK families mid-sentence. Pick a single weight of Noto Serif SC for a given text run, never two inside one phrase.

### Aesthetic Notes

Creative Mode's neo-brutalist register depends on Archivo Black's extreme density at 160–220px — there is no Hanzi face that matches this exact mass, so Noto Serif SC at weight 900 is the closest available substitute. NSC 900's modulated serif strokes will read as more literary than the punk-zine Archivo Black voice, but the four-color block palette, 4px ink borders, and hard 24px offset shadows do most of the brutalist work — the typography becomes one component of a louder system rather than the system itself. The "uppercase always" rule for Archivo Black is meaningless for Hanzi (no case), so drop both `text-transform: uppercase` and the -0.01em tracking when content switches to Chinese — NSC 900 stands on size and color alone. JetBrains Mono chrome (section label, slide foot, axis ticks, kicker label) intentionally stays Latin/digit-only: render the `<span data-slide-counter><span data-slide-number="2"></span> / <span data-slide-total="2"></span></span>` counter in mono, but render any Chinese descriptor label in NSC 400 inside the slide foot. The four accents (green / pink / orange / yellow), stat-cell color blocks, table treatment, and decorative geometry (stamp, badge, stacked blocks) are all content-agnostic.

### Known CJK Gap

**Heavy Latin display has no exact CJK equivalent.** Archivo Black's brutalist density at 220px is the system's signature — Noto Serif SC 900 is the heaviest commonly available Hanzi weight, but it reads as a literary serif rather than a poster-grotesk. Chinese decks built with Creative Mode will feel ~30% less "punk-zine" than the Latin original; compensate by leaning harder on the accent color blocks, the hard offset shadows, and the rotated badge / stamp elements. Avoid the alternative of `Smiley Sans Oblique` for display — its oblique cut conflicts with the system's strict orthogonal rectangle geometry. NSC has no italic axis, but the system doesn't use italic anywhere — no loss. The mono chrome's "technical spec" voice is best preserved by keeping all JetBrains Mono content in Latin/digit and reserving NSC for headline and body roles only.

## Iteration Guide

1. New slide layouts keep the frame: an `.eyebrow` section label at the top, the `.slide-foot` at the bottom.
2. Content begins 120px from each side edge (`--pad-x`).
3. When adding a data section (chart, table, grid), pair a display headline above with JetBrains Mono labels inside.
4. Pick two or three accent fills per slide. Never mix all four on a single slide.
5. Hard shadows go on featured single elements only (a marker, a featured `.block`). Grid cells do not get individual shadows.
6. New step/stat cards follow the existing color-sequence pattern: alternate cream with accents, end the sequence on green.
7. All borders are 4px solid ink. Internal sub-borders within a table or axis are 2px solid ink.
8. Rotated elements (badge, stamp) use single fixed angles (-4deg, -6deg). Do not introduce other angles.
9. Icons and illustrations are CSS-only geometric shapes (divs, borders, pseudo-elements). No external images or SVGs needed.

## Known Gaps

- Animation and transition between slides is not in scope for this template; all slides are static.
- The title slide poster contains a decorative toggle switch illustration built from nested divs; it has no functional state.
- Chart data (bar heights, values, labels) is hardcoded as inline styles and placeholder content — there is no data-binding layer.
- Table data is all placeholder; no dynamic population is supported.
- The `--rule` CSS variable is ink (#0F0F0F), so the base layouts' 2px rules (compare rows, split evidence) draw in ink.
- Font fallback for Archivo Black is `sans-serif` — the font must be loaded from Google Fonts for the design to render correctly.
