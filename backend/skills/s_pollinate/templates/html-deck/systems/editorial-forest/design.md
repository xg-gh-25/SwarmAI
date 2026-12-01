---
version: alpha
name: Editorial Forest
register: editorial
description: A serif-led editorial presentation system in the register of a literary quarterly or art-book monograph. Display type runs in Source Serif 4 at weight 500 with optical-size axis engaged, scaling up to 220px for cover and stat moments. The palette pairs a deep forest green (#2e4a2a) with a dusty rose pink (#e89cb1) over an oat-cream paper ground (#efe7d4), with JetBrains Mono as the editorial chrome (labels, captions, axis ticks). The aesthetic is closer to a Penguin classic, Apartamento spread, or quiet annual report than a tech keynote — confident, paper-feeling, and committed to a small color vocabulary.

colors:
  green: "#2e4a2a"
  green-deep: "#243a21"
  green-lite: "#3a5a36"
  pink: "#e89cb1"
  pink-deep: "#d27e96"
  cream: "#efe7d4"
  cream-2: "#e6dcc4"
  ink: "#1a1a17"

typography:
  display-hero:
    fontFamily: "'Source Serif 4', 'Source Serif Pro', Georgia, serif"
    fontWeight: 500
    lineHeight: 0.92
    letterSpacing: -0.02em
  display:
    fontFamily: "'Source Serif 4', 'Source Serif Pro', Georgia, serif"
    fontWeight: 500
    lineHeight: 1.02
    letterSpacing: -0.02em
  headline-xl:
    fontFamily: "'Source Serif 4', 'Source Serif Pro', Georgia, serif"
    fontWeight: 500
    lineHeight: 0.96
    letterSpacing: -0.02em
  headline:
    fontFamily: "'Source Serif 4', 'Source Serif Pro', Georgia, serif"
    fontWeight: 500
    lineHeight: 1.0
    letterSpacing: -0.02em
  headline-sm:
    fontFamily: "'Source Serif 4', 'Source Serif Pro', Georgia, serif"
    fontWeight: 500
    lineHeight: 0.98
    letterSpacing: -0.02em
  title-card-lg:
    fontFamily: "'Source Serif 4', 'Source Serif Pro', Georgia, serif"
    fontWeight: 500
    lineHeight: 0.98
    letterSpacing: -0.01em
  title-card:
    fontFamily: "'Source Serif 4', 'Source Serif Pro', Georgia, serif"
    fontWeight: 500
    lineHeight: 0.96
    letterSpacing: -0.01em
  title-card-sm:
    fontFamily: "'Source Serif 4', 'Source Serif Pro', Georgia, serif"
    fontWeight: 500
    lineHeight: 0.98
    letterSpacing: -0.01em
  figure-caption-serif:
    fontFamily: "'Source Serif 4', 'Source Serif Pro', Georgia, serif"
    fontWeight: 500
    lineHeight: 1.05
  name:
    fontFamily: "'Source Serif 4', 'Source Serif Pro', Georgia, serif"
    fontWeight: 600
    lineHeight: 1.0
  meta-value:
    fontFamily: "'Source Serif 4', 'Source Serif Pro', Georgia, serif"
    fontWeight: 500
  body-lg:
    fontFamily: "'Source Serif 4', 'Source Serif Pro', Georgia, serif"
    fontWeight: 400
    lineHeight: 1.32
  body:
    fontFamily: "'Source Serif 4', 'Source Serif Pro', Georgia, serif"
    fontWeight: 400
    lineHeight: 1.38
  body-card:
    fontFamily: "'Source Serif 4', 'Source Serif Pro', Georgia, serif"
    fontWeight: 400
    lineHeight: 1.34
  label:
    fontFamily: "'JetBrains Mono', ui-monospace, Menlo, monospace"
    fontWeight: 500
    letterSpacing: 0.18em
    textTransform: uppercase
  label-tight:
    fontFamily: "'JetBrains Mono', ui-monospace, Menlo, monospace"
    fontWeight: 500
    letterSpacing: 0.14em
    textTransform: uppercase
  caption-mono:
    fontFamily: "'JetBrains Mono', ui-monospace, Menlo, monospace"
    fontWeight: 500
    letterSpacing: 0.14em
    textTransform: uppercase
  axis-mono:
    fontFamily: "'JetBrains Mono', ui-monospace, Menlo, monospace"
    fontWeight: 500
    letterSpacing: 0.08em
  stat-figure:
    fontFamily: "'Source Serif 4', 'Source Serif Pro', Georgia, serif"
    fontWeight: 500
    lineHeight: 0.92
    letterSpacing: -0.03em
  stat-figure-unit:
    fontFamily: "'Source Serif 4', 'Source Serif Pro', Georgia, serif"
    fontWeight: 500
    lineHeight: 0.92

spacing:
  slide-pad-default: "96px 120px"
  grid-gap-cards: 28
  grid-gap-topics: 24
  grid-gap-kpi: 60
  rule-weight: "2px"
  rule-weight-card: "2.5px"
  radius-card: "6px"
  radius-card-step: "8px"
  radius-bar-top: "3px 3px 0 0"
  radius-mark-circle: "50%"

canvas:
  width: 1920px
  height: 1080px

components:
  topic-tile:
    description: "Bordered or filled rectangular region holding a mono ordinal, a serif title, optional body, and a mono foot. Background may be green / green-lite / pink / cream-2-with-green-border. Corner radius 6px."
    borderRadius: "{spacing.radius-card}"
    padding: "40px 40px 36px"
  step-tile:
    description: "Vertical card carrying a mono ordinal, a serif title, body paragraph, and a mono marker row separated by a top rule. Background fills: cream-with-green-border, solid green, or solid pink."
    borderRadius: "{spacing.radius-card-step}"
    padding: "40px 32px 32px"
    border: "2.5px solid currentColor-region"
  monogram-circle:
    width: "130px"
    height: "130px"
    borderRadius: "{spacing.radius-mark-circle}"
    border: "2px solid {colors.pink}"
    fontFamily: "JetBrains Mono"
    letterSpacing: 0.1em
    fontWeight: 500
    description: "Outlined round mark holding a short mono monogram. The system's signature identity stamp."
  topbar:
    placement: "top edge of slide"
    layout: "flex space-between, baseline-aligned"
    content: "{components.label} on the left, monogram-circle or counter on the right"
  bar:
    width: "56px"
    borderRadius: "{spacing.radius-bar-top}"
    description: "Vertical chart bar in pink, cream, or green. Value label printed above bar in mono."
  hairline:
    description: "Hairline 2px rule, used as section separator above kpi rows and summary grids. Color follows region (green on cream, pink on green)."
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
/* Editorial Forest: Theme CSS for the 1920x1080 deck stage. Paste it whole into src/shared.css
   after shared/viewport-base.css (shared/html-template.md). */
:root {
    /* palette */
    --c-green: #2e4a2a;
    --c-green-deep: #243a21;
    --c-green-lite: #3a5a36;
    --c-pink: #e89cb1;
    --c-pink-deep: #d27e96;
    --c-cream: #efe7d4;
    --c-cream-2: #e6dcc4;
    --c-ink: #1a1a17;
    /* roles read by viewport-base.css */
    --stage-bg: var(--c-cream);
    --slide-bg: var(--c-cream);
    --ink: var(--c-ink);
    --ink-muted: rgba(26, 26, 23, 0.70);
    --accent: var(--c-green);
    --rule: rgba(26, 26, 23, 0.28);
    /* fonts: Latin first, then Simplified Chinese, then generic */
    --font-display: 'Source Serif 4', 'LXGW WenKai', 'Noto Serif SC', serif;
    --font-body: 'Source Serif 4', 'Noto Serif SC', serif;
    --font-label: 'JetBrains Mono', 'Noto Sans SC', monospace;
    /* type scale, stage px */
    --size-display: 168px;
    --size-title: 96px;
    --size-subtitle: 44px;
    --size-body: 30px;
    --size-label: 26px;
    --size-caption: 26px;
    --size-hero: 220px;
    --weight-display: 500;
    --weight-title: 500;
    --weight-body: 400;
    --leading-display: 0.95;
    --leading-title: 0.98;
    --leading-body: 1.38;
    --tracking-display: -0.02em;
    --tracking-title: -0.02em;
    --label-transform: uppercase;
    --label-tracking: 0.14em;
}
deck-stage .eyebrow { font-weight: 500; color: var(--ink); }
deck-stage > section.green { background-color: var(--c-green); color: var(--c-cream); --ink: var(--c-cream); --ink-muted: rgba(239, 231, 212, 0.72); --accent: var(--c-pink); }
deck-stage > section.pink { background-color: var(--c-pink); --accent: var(--c-green-deep); }
deck-stage .hairline { border-top: 2px solid currentColor; }
deck-stage .figure { font-family: var(--font-display); font-size: var(--size-hero); font-weight: 500; line-height: 0.92; letter-spacing: -0.02em; }
/* every slide's first child: mono label on one edge, a monogram circle or counter / location on the other */
deck-stage .topbar { display: flex; justify-content: space-between; align-items: baseline; gap: var(--gap); font-family: var(--font-label); font-size: var(--size-label); font-weight: 500; text-transform: var(--label-transform); letter-spacing: var(--label-tracking); color: var(--accent); }
deck-stage .monogram-circle { display: inline-flex; flex: none; align-items: center; justify-content: center; width: 130px; height: 130px; border-radius: 50%; border: 2px solid var(--c-pink); font-family: var(--font-label); font-size: var(--size-label); font-weight: 500; letter-spacing: 0.1em; }
/* agenda tile and process tile: cream-2 with a green border by default; .fill-green / .fill-pink for the solid fills */
deck-stage .topic-tile { display: flex; flex-direction: column; gap: calc(var(--gap) / 2); padding: 40px 40px 36px; border-radius: 6px; border: 2px solid var(--c-green); background-color: var(--c-cream-2); color: var(--c-green); }
deck-stage .step-tile { display: flex; flex-direction: column; gap: calc(var(--gap) / 2); padding: 40px 32px 32px; border-radius: 8px; border: 2.5px solid var(--c-green); background-color: var(--c-cream); color: var(--c-green); }
deck-stage :is(.topic-tile, .step-tile).fill-green { background-color: var(--c-green); border-color: var(--c-green); color: var(--c-pink); }
deck-stage :is(.topic-tile, .step-tile).fill-pink { background-color: var(--c-pink); border-color: var(--c-pink-deep); color: var(--c-green-deep); }
/* a chart bar: the slide sets its height */
deck-stage .bar { width: 56px; border-radius: 3px 3px 0 0; background-color: var(--c-pink); }
```


## Overview

Editorial Forest is a **serif-led editorial presentation system** in the tonal register of a Penguin classic, a quiet annual report, or an art-book spread. The system's foundational premise is a single, confident typographic voice — Source Serif 4 — used at extreme scale (up to 220px) for headlines and stat figures, with JetBrains Mono playing the supporting role of editorial chrome (labels, captions, axis ticks, page footlines).

The serif is run at **weight 500** for nearly every display moment — never the more familiar 400 or 700. The 500 weight is the system's most distinctive typographic choice: heavy enough to feel authored, light enough to keep the page calm. Optical-size axis is engaged (`opsz` 8..60), which means the same Source Serif 4 face renders with subtly different letterforms at 26px caption sizes versus 220px display sizes — the small sizes pick up extra contrast and finer details automatically. JetBrains Mono runs at 500 in uppercase with 0.14em–0.18em letter-spacing, used for every label, tag, caption, axis tick, and footer line. The system never mixes a third typeface.

The palette is a tight five-color editorial set built around three primary surfaces: a **deep forest green** (`{colors.green}` — #2e4a2a), a **dusty rose pink** (`{colors.pink}` — #e89cb1), and an **oat cream paper** (`{colors.cream}` — #efe7d4). Two near-duplicates round out the set: `{colors.green-deep}` for green-on-pink text contrast, `{colors.green-lite}` for tile fills that need a second green shade, `{colors.pink-deep}` for pink-on-pink borders, and `{colors.cream-2}` for tiles that sit on the main cream surface. Body text everywhere is `{colors.ink}` (#1a1a17) — a warm near-black — except when sat on a green or pink surface, where it switches to the surface's complementary color (cream or pink on green; green-deep or cream on pink).

Depth is **flat and paper-based**. There are no drop shadows, no glows, no gradients, no overlays. Elevation is communicated entirely through color-block contrast, 2px hairline rules, and the difference between a filled region and a bordered region. The 6px and 8px card radii are the only roundness in the system besides the monogram circle. The page feels printed, not glassy.

**Density philosophy: spacious and committed.** Each slide carries one strong subject — a headline, a quote, a chart, a stat row, a card grid — surrounded by deep negative space. The stage padding of 96px top and bottom and 120px at the sides is generous; the top of the slide carries a mono topbar (label + monogram or counter), the bottom carries a mono footline, and the middle holds the main subject at scale. A slide that crams two competing content blocks reads as broken; a slide with one display headline + supporting cards + breathing room reads as authoritative. Reach for fewer elements at larger sizes rather than more elements at smaller sizes.

**Key Characteristics:**
- Three-color editorial palette: deep forest green, dusty rose pink, oat cream paper. Two surface tones per slide is typical; three is loud.
- Source Serif 4 at weight 500 for every headline, body, and display moment. Optical-size axis engaged for size-aware letterforms.
- JetBrains Mono at weight 500 uppercase with wide tracking (0.14em–0.18em) for every label, caption, axis tick, and footline.
- Display type scales to `--size-hero` (220px) for cover and stat-figure moments; `--size-title` (96px) for primary headlines; `--size-subtitle` (44px) for card titles.
- 2px hairline rules separate stacked sections — never thicker, never colored beyond region context.
- Card radius is 6px for topic tiles and 8px for step tiles. The monogram circle is the only fully round shape.
- Every slide carries a topbar (label + monogram or counter) and most carry a footline (mono caption row). The chrome anchors the editorial feel.
- No shadows, no gradients, no glows. Elevation is color-block + rule.

## Colors

### Palette
- **Green** (`{colors.green}` — #2e4a2a): The deep forest primary. Used as a slide surface, a tile fill, a card border, a meta-dl rule color, and a primary text color on cream surfaces. The most distinctive surface in the system.
- **Green Deep** (`{colors.green-deep}` — #243a21): A darker green used almost exclusively as text color on pink surfaces, where pure green would lack contrast. Also used as text color on pink tiles.
- **Green Lite** (`{colors.green-lite}` — #3a5a36): A lighter green used as a tile fill when two greens need to sit beside each other (e.g., a primary green tile next to a secondary green-lite tile in the same grid). Carries pink text.
- **Pink** (`{colors.pink}` — #e89cb1): A dusty rose. Used as a slide surface, a tile fill, the on-green text color, a bar-chart series color, and the monogram circle border color. The system's primary accent.
- **Pink Deep** (`{colors.pink-deep}` — #d27e96): A slightly darker rose used only as a border color on pink-filled tiles where the same-color border needs to differentiate from the fill.
- **Cream** (`{colors.cream}` — #efe7d4): The oat paper surface. The default slide background on non-cover slides, the on-green body text color, and the cream bar-chart series color.
- **Cream 2** (`{colors.cream-2}` — #e6dcc4): A subtly darker cream used as a tile fill on the cream slide surface. Pairs with a 2px green border so the tile reads as distinct from the slide ground.
- **Ink** (`{colors.ink}` — #1a1a17): The body text color on cream surfaces. A warm near-black; never pure #000.

### Defaults
- **Default slide background**: `{colors.cream}` for content-heavy slides; `{colors.green}` for cover, statement-data, summary, and any moment that needs gravity.
- **Default headline color on `{colors.cream}` surface**: `{colors.green}`.
- **Default headline color on `{colors.green}` surface**: `{colors.cream}` for primary headlines, `{colors.pink}` for hero / cover-scale headlines.
- **Default headline color on `{colors.pink}` surface**: `{colors.green-deep}`.
- **Default body color on `{colors.cream}` surface**: `{colors.ink}`.
- **Default body color on `{colors.green}` surface**: `{colors.cream}`.
- **Default body color on `{colors.pink}` surface**: `{colors.green-deep}`.
- **Default label / caption color**: matches the region's accent (label is pink on green, green on cream, green-deep on pink).
- **Default tile fill on a cream slide**: choose from the rotation — solid green (with pink text), solid pink (with green-deep text), green-lite (with pink text), or cream-2 with a 2px green border (with green text). A single grid typically mixes 3 of these 4.
- **Default rule color**: green on cream, pink on green, green-deep on pink. The 2px hairline always picks up the region's accent.

The palette is intentionally tight. Introducing a fourth chromatic family (a yellow, a blue, an additional rose) breaks the editorial discipline. Stick to the green / pink / cream triad and let the contrast between filled and bordered tiles do the variation work.

## Typography

### Font Family
The system loads exactly two web fonts: **Source Serif 4** (with the full optical-size axis 8..60 and weights 300–800) and **JetBrains Mono** (weights 400, 500, 700). Source Serif 4 carries every editorial moment — headlines, body, captions in serif, names, figures. JetBrains Mono carries every piece of chrome — labels, taglines, axis ticks, footlines, ordinals on tiles.

The mono / serif pairing is the system's typographic identity. Mono never tries to be the headline; serif never tries to be the caption. The roles are inverted from a typical "sans for chrome, serif for body" stack — here it's "mono for chrome, serif for body and display."

Source Serif 4 is run at **weight 500** for nearly every moment. Weight 400 appears only for body paragraphs (where the lighter weight reads better at small scale). Weight 600 appears once, for the attribution name on the statement slide — its slightly heavier set distinguishes a proper name from surrounding mono labels. Weight 700 is not used.

### Display, Body, and Chrome Scale

| Token | Size | Family | Weight | Use |
|---|---|---|---|---|
| `{typography.display-hero}` | `--size-hero` (220px) | Source Serif 4 | 500 | Cover-scale or closing-scale headline |
| `{typography.display}` | `--size-display` (168px) | Source Serif 4 | 500 | Pull-quote / big-idea statement |
| `{typography.headline-xl}` | `--size-title` (96px) | Source Serif 4 | 500 | Primary section headline on cream |
| `{typography.headline}` | `--size-title` (96px) | Source Serif 4 | 500 | Primary section headline on green |
| `{typography.headline-sm}` | `--size-title` (96px) | Source Serif 4 | 500 | Stat-row introductory headline |
| `{typography.title-card-lg}` | `--size-title` (96px) | Source Serif 4 | 500 | Title inside a hero topic tile (largest tile in a grid) |
| `{typography.title-card}` | `--size-subtitle` (44px) | Source Serif 4 | 500 | Title inside a step tile |
| `{typography.title-card-sm}` | `--size-subtitle` (44px) | Source Serif 4 | 500 | Title inside a standard topic tile |
| `{typography.figure-caption-serif}` | `--size-subtitle` (44px) | Source Serif 4 | 500 | Centered figure / image-placeholder caption |
| `{typography.stat-figure}` | `--size-hero` (220px) | Source Serif 4 | 500 | KPI numeral (the `.figure` class) |
| `{typography.stat-figure-unit}` | `--size-title` (96px) | Source Serif 4 | 500 | Unit suffix on a KPI numeral (e.g. "%") |
| `{typography.name}` | `--size-subtitle` (44px) | Source Serif 4 | 600 | Personal name in an attribution row |
| `{typography.meta-value}` | `--size-body` (30px) | Source Serif 4 | 500 | Value in a credits / details row |
| `{typography.body-lg}` | `--size-body` (30px) | Source Serif 4 | 400 | Primary body paragraph in a summary or stat description |
| `{typography.body}` | `--size-body` (30px) | Source Serif 4 | 400 | Standard body paragraph |
| `{typography.body-card}` | `--size-body` (30px) | Source Serif 4 | 400 | Body inside a card or tile |
| `{typography.label}` | `--size-label` (26px) | JetBrains Mono | 500 / 0.18em | Eyebrow or section label in topbar |
| `{typography.label-tight}` | `--size-label` (26px) | JetBrains Mono | 500 / 0.14em | Caption row, foot line, attribution row, tile ordinal |
| `{typography.caption-mono}` | `--size-caption` (26px) | JetBrains Mono | 500 / 0.12–0.16em | Tile foot, tile marker, kpi tag, details-row term |
| `{typography.axis-mono}` | `--size-label` (26px) | JetBrains Mono | 500 / 0.08em | Chart axis ticks and labels |

### Defaults
- **Default size for a primary section headline**: `--size-title` (96px), on cream and on green surfaces alike.
- **Default size for a cover-scale or closing-scale moment**: `--size-hero` (220px).
- **Default size for a quote / big-idea statement**: `--size-display` (168px).
- **Default size for a body paragraph**: `--size-body` (30px) in serif weight 400.
- **Default size for a body paragraph inside a card / tile**: `--size-body` (30px) as well.
- **Default size for a tile ordinal or a details-row term**: `--size-caption` (26px) in JetBrains Mono uppercase.
- **Default size for a topbar label / eyebrow**: `--size-label` (26px) in JetBrains Mono uppercase with 0.18em tracking.
- **Default weight for any serif moment**: 500. (400 is reserved for body paragraphs; 600 only for a proper name in attribution.)
- **Default weight for any mono moment**: 500.

When unsure, reach for `--size-title` (96px) for the slide's primary headline, not the larger display sizes. The 168–220px tier is reserved for statement, stat-figure, and hero/closing moments — using it for routine headlines flattens the system's hierarchy.

### Signature Treatments
These treatments are **non-optional whenever the corresponding element type is used**:

- **Every JetBrains Mono element is UPPERCASE with letter-spacing of at least 0.08em.** Mono in sentence case or without tracking reads as code, not editorial chrome. The wide tracking is what makes mono feel like a caption row in a magazine, not a terminal.
- **Every Source Serif 4 display element uses negative letter-spacing (-0.01em to -0.03em).** Tighter tracking pulls the large serif glyphs into a single mass and is essential for the 96–220px sizes. Display serif at default tracking reads loose and untreated.
- **Display headlines use line-height between 0.92 and 1.02.** Tight line-height is part of the system's display voice. Larger headlines run tighter (0.92 at 220px); `--size-title` headlines (96px) run at 0.96–1.0.
- **Body paragraphs use serif weight 400, not 500.** The weight drop from headline to body is the system's reading rhythm. Body at 500 reads heavy.
- **Every slide carries a topbar (mono label + monogram or counter on the opposite edge).** The topbar is the system's universal chrome anchor.
- **Hairline rules between sections are always 2px solid (`.hairline`).** Never thinner (reads as web app), never heavier (reads as poster).

### Typography Principles
The weight 500 + optical-size + tight tracking combination is the system's display voice — switching any of those three properties (e.g., serif weight 700, or default tracking, or no opsz) reads as a different design system. The serif/mono role split is strict: mono never appears at headline scale, serif never appears at axis-tick scale.

Italics are not used anywhere in the system. Underline is not used. Emphasis is communicated through size and color contrast, not type variants.

## Layout

### Canvas System
The system targets the fixed **1920×1080** deck stage. The canvas is paper, not a viewport — designed for projector, printer, or PDF export.

### Slide Padding
| Token | Value | Use |
|---|---|---|
| `--pad-y` / `--pad-x` | 96px 120px | Every slide's padding (`{spacing.slide-pad-default}`) |
| `--gap` | 32px | The space between a slide's blocks |

Every slide keeps this padding. Statement-class moments get their air from fewer elements, not from wider padding.

### Chrome Anatomy
Every slide carries (at minimum) a **topbar** at the top edge — a flex-row with a JetBrains Mono `{typography.label}` on one side and either a `{components.monogram-circle}` or a mono counter / location string on the other. Heavier slides (cover, data, summary) also carry a **footline** at the bottom: the base's `.slide-foot` row, holding mono `.caption` strings across the slide width.

The topbar is the system's spine. Without it, a slide reads as untreated.

### Card Radii
| Value | Use |
|---|---|
| 3px 3px 0 0 | Top corners of bar-chart bars (`.bar`) |
| 6px | Topic tile (`.topic-tile`, agenda-style grid) |
| 8px | Step tile (`.step-tile`, framework-style grid) |
| 50% | Monogram circle |

Cards are subtly rounded — never sharp-cornered, never heavily-rounded. The 6–8px radius gives the system its paper-not-plastic feel.

## Depth and Elevation

### Flat, No Shadows
There are **no shadows in this system**. Not on cards, not on tiles, not on text, not on the monogram circle. Elevation is communicated entirely through:

1. **Color-block contrast** — a green tile on a cream slide reads as elevated because the dark green block separates from the paper ground.
2. **2px hairline rules** — section separators (above kpi rows and summary grids) sit on a 2px line in the region's accent color.
3. **Border vs fill** — a cream-2 tile with a 2px green border reads as a different elevation than a solid-fill tile beside it.

The absence of shadow is itself the elevation language. Adding `box-shadow: 0 4px 12px rgba(0,0,0,0.1)` would shatter the editorial feel.

### Paper-Surface Rule
Every surface in the system reads as paper, not as a digital pane. The cream tones (`{colors.cream}`, `{colors.cream-2}`) carry that quality literally. The green and pink surfaces inherit it by association — used at full saturation, surrounded by cream chrome, never with shadow or glow, they read as printed ink on stock.

## Shapes and Treatment

### Border Weight and Style
- **2px solid** — the universal hairline. Section separator rules above kpi rows / summary grids / chart axes; the border on cream-2 tiles; the border on the monogram circle.
- **2.5px solid** — step-tile borders. Slightly heavier so the tile reads as a separate object from a hairline rule.

Borders take the region's accent color (`{colors.green}` on cream, `{colors.pink}` on green, `{colors.green-deep}` or `{colors.pink-deep}` on pink).

### Decorative Element Types

**Monogram Circle** (`{components.monogram-circle}`) — A 130px outlined circle with a 2px pink border, holding a 2–3-character JetBrains Mono monogram at `--size-label` (26px). Lives in the top-right of cover and summary slides. The system's identity stamp.

**Topbar** (`{components.topbar}`) — A flex row spanning the top of every slide. A JetBrains Mono label on one side, a monogram or counter or location string on the other. The topbar establishes which surface family the slide belongs to (label color tells you).

**Footline** — The base's `.slide-foot` row at the bottom of the slide, spanning it between the padding. Two mono caption strings (e.g., a section name on the left, a page number on the right). Used on cover, data, summary, and any slide that wants to feel like a printed page.

**Topic Tile** (`{components.topic-tile}`) — A 6px-radius rectangular region (`.topic-tile`) holding a mono ordinal, a serif title, optional body, and a mono foot string. Background fills rotate through green (`.fill-green`), pink (`.fill-pink`), or the default cream-2-with-green-border; set green-lite inline from `--c-green-lite`. A grid of these tiles is the agenda / table-of-contents pattern.

**Step Tile** (`{components.step-tile}`) — An 8px-radius vertical card (`.step-tile`) with 2.5px border, holding a mono ordinal, a serif title at `--size-subtitle` (44px), a body paragraph, and a mono marker row separated by a top `.hairline`. Background fills: the default cream-with-green-border, solid green (`.fill-green`), or solid pink (`.fill-pink`). A row of 3–4 step tiles is the framework / process pattern.

**KPI Block** — A vertical stack: mono tag at `--size-label` (26px) on top, the oversized serif `.figure` at `--size-hero` (220px) with an optional unit at `--size-title` (96px), then a serif description paragraph at `--size-body` (30px). Sits inside a row separated above by a 2px pink rule on green surfaces.

**Bar (chart)** (`{components.bar}`) — A 56px-wide rectangle with top corners rounded at 3px, pink by default, or cream or green set on the bar. The slide sets each bar's height. The value label is mono at `--size-label` (26px), printed just above the bar.

**Legend Row** — A horizontal flex of mono uppercase items, each preceded by a small filled square swatch in the series colour. Used in chart and data contexts.

## Do's and Don'ts

### Do
- Run every display headline in Source Serif 4 at weight 500 with negative letter-spacing (-0.01em to -0.03em) and tight line-height (0.92–1.0). The combination is the system's voice.
- Run every label, caption, tag, axis tick, and footline in JetBrains Mono at weight 500 uppercase with 0.08em–0.18em letter-spacing.
- Place a topbar (mono label + monogram or counter) on every slide. The topbar is the system's spine.
- Pick a single dominant surface per slide (green, pink, or cream) and let it carry the whole canvas. Two surface colors per slide is the maximum.
- Pair tile fills in a grid: rotate through green + pink + green-lite + cream-2-with-green-border rather than reusing one fill across all tiles.
- Use 2px solid hairline rules to separate stacked sections (kpi rows, summary grids). The hairline is the system's separator language.
- Scale display type aggressively when content allows — `--size-display` (168px) to `--size-hero` (220px) for statement, hero, and closing moments. The system rewards bigness when there's room.
- Keep the generous stage padding (96px top and bottom, 120px at the sides). Negative space is part of the editorial register; cramped padding reads as broken.
- Reserve the monogram circle for cover and summary moments. Using it on every slide dilutes its function as an identity stamp.

### Don't
- Don't add box-shadow to any element. The system is shadow-free; adding shadow shatters the paper feel.
- Don't introduce a third typeface. Only Source Serif 4 and JetBrains Mono. No Inter, no system stack.
- Don't run serif text in italic or underline. Emphasis is size and color, not type variant.
- Don't render JetBrains Mono in sentence case or without letter-spacing. Mono without uppercase + tracking reads as code, not chrome.
- Don't introduce a fourth chromatic family (yellow, blue, lavender). The green / pink / cream triad is the entire palette.
- Don't use heavy borders (4px or more) or hairlines thinner than 2px. The system has 2px and 2.5px — pick one.
- Don't pile two competing content blocks on one slide. One subject per slide; expand or split.
- Don't use rgba transparency for surface colors. Each surface is solid ink-on-paper.
- Don't run serif body text at weight 500 — it reads heavy. Body is weight 400; display is weight 500.
- Don't omit the topbar. A slide without the mono label at the top loses its editorial spine.

## Responsive Behavior

The deck stage scales, navigates and prints the slides; draw none of this.

## CJK & International Content

### Recommended Chinese Pairing

| Role | Chinese Face | Weight | Why |
|---|---|---|---|
| Display headline (`--size-hero` 220px down to `--size-title` 96px) | 霞鹜文楷 LXGW WenKai (Noto Serif SC fallback) | 400 | Literary, handwritten-ish brushwork; matches the Penguin-classic register of Source Serif 4 |
| Body paragraph (`--size-body`, 30px) | 思源宋体 Noto Serif SC | 400 | Reads as the printed body voice of a literary quarterly |
| Stat figure (220px) | 思源宋体 Noto Serif SC | 700 | Mincho weight 700 gives the numeric mass that Source Serif 4 weight 500 provides in Latin |
| Mono label / caption / footline (24–26px) | 思源黑体 Noto Sans SC | 500 | JetBrains Mono has no CJK glyphs; Noto Sans SC preserves the typewriter-chrome quality |

### Mixed-Content Strategy

Use **Strategy C** — keep Source Serif 4 as the Latin face and fall back to LXGW WenKai (for headlines / display) or Noto Serif SC (for body / stats) for CJK glyphs. This is the right call for Editorial Forest because the Source Serif 4 optical-size axis is a signature of the system; replacing it wholesale with a Mincho would flatten the Penguin-classic register that defines the deck. The font-family stack puts the Latin face first, then the CJK fallback, then the generic serif:

```css
font-family: 'Source Serif 4', 'Source Serif Pro', 'LXGW WenKai', 'Noto Serif SC', Georgia, serif;
```

Browsers per-glyph fall back: Latin characters render in Source Serif 4 at weight 500 with opsz engaged, Chinese characters render in LXGW WenKai (display) or Noto Serif SC (body). The baseline mismatch at display sizes (96–220px) is the main thing to watch — LXGW WenKai sits slightly higher than Source Serif 4 in optical baseline, so a mixed-script line like "Designed in 北京" may show a slight vertical wobble. Acceptable for slide content; for printed export, prefer all-CJK or all-Latin lines.

### Loading

The font links of this system. Copy them into the deck's `<head>` unchanged
(`shared/html-template.md`); the renderer caches and inlines them. They load every Latin and
Simplified Chinese family the Theme CSS names.

```html
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link href="https://fonts.googleapis.com/css2?family=Noto+Serif+SC:wght@400;500;700&family=Source+Serif+4:ital,opsz,wght@0,8..60,400;0,8..60,600;1,8..60,400&family=Source+Serif+Pro:ital,wght@0,400;0,600;0,700;1,400&family=JetBrains+Mono:wght@400;500;700&family=Noto+Sans+SC:wght@400;500;700;900&display=swap" rel="stylesheet">
<link href="https://cdn.jsdelivr.net/npm/lxgw-wenkai-webfont@1.7.0/lxgwwenkai-regular.css" rel="stylesheet">
```

### Universal CJK Adjustments

These adjustments apply to **every CJK block** in this system, regardless of size or role:

- **Loosen line-height by 0.05–0.08.** CJK glyphs are full-width squares with more visual weight than Latin letterforms; line-heights tuned for Latin (0.92–1.0 on display, 1.32–1.38 on body) read as cramped in Chinese. Bump display to 1.0–1.1 and body to 1.5–1.6.
- **Remove negative letter-spacing on CJK headlines.** Source Serif 4 display uses -0.01em to -0.03em tracking, which collides Chinese glyphs into each other. For CJK runs, set `letter-spacing: 0` — or a tiny positive `0.02em` if the headline feels visually packed.
- **Never `text-transform: uppercase` on CJK text.** Chinese has no case; the CSS property does nothing on Han glyphs but will silently break any mixed-script line where the Latin portion was meant to be capitalized.
- **Use Chinese full-width punctuation** (`，。：；！？「」『』（）`) inside Chinese sentences, not the Latin equivalents (`,.:;!?""''()`). Mixing punctuation systems within one sentence reads as a typesetting error.
- **No period (。) at the end of CJK headlines.** Chinese headlines follow the same rule as Latin — title-style lines drop terminal punctuation. Body paragraphs keep their 。
- **Apply Pangu spacing (盘古之白) at the boundary between CJK and Latin runs.** A space (or 0.25em margin) belongs between a Chinese character and an adjacent Latin word or digit, e.g. `2026 年 5 月` not `2026年5月`. Either type the spaces manually or use a `pangu.js`-style auto-spacer.
- **One font per sentence.** Don't switch between LXGW WenKai and Noto Serif SC inside the same sentence — pick the face that matches the size tier (display = LXGW WenKai, body = Noto Serif SC) and commit to it for the whole run.

### Aesthetic Notes for This System

Editorial Forest's whole voice is "Penguin classic / quiet annual report" — a serif at weight 500 with the optical-size axis doing the size-aware letterform work. The Chinese equivalent of that register is **LXGW WenKai for display moments** (it has the same hand-set, slightly informal warmth as Source Serif 4 at 500) and **Noto Serif SC at 400 for body** (the calm Mincho voice that reads like a literary journal). Avoid Noto Sans SC for body — the sans face flips the system into "tech report" rather than "monograph spread."

The system's mono / serif role split (JetBrains Mono for chrome, Source Serif 4 for everything else) maps cleanly onto Chinese. Use Noto Sans SC for the topbar label, footline strings, tile ordinals, and axis ticks — keep them uppercase-equivalent (i.e., 0.14em–0.18em letter-spacing on Latin labels, and for Chinese, Noto Sans SC at weight 500 with letter-spacing 0; no CJK monospace face is served, and CJK glyphs are already on a square grid). Do not run Chinese labels in LXGW WenKai or Noto Serif SC; the editorial chrome would lose its typewriter feel.

### Known CJK Gap

LXGW WenKai's brushwork warmth is its strength at large display sizes, but at body scale (`--size-body`, 30px) the same brushwork reads slightly noisy. The system bumps body to Noto Serif SC (a cleaner Mincho) to avoid this, but the visual handoff between a 96px LXGW WenKai headline and a 30px Noto Serif SC paragraph below it is the system's biggest CJK seam — the two faces have different stroke contrast profiles. If the seam reads loud, use Noto Serif SC for both display and body (sacrifices warmth for consistency), or use LXGW WenKai for both (sacrifices body legibility for consistency). The default split is the right trade-off for most decks, but worth a manual check on cover and statement slides.

## Iteration Guide

1. Any new headline is Source Serif 4 weight 500 with negative letter-spacing. Pick the size from the display ladder (`--size-hero` 220px, `--size-display` 168px, `--size-title` 96px, `--size-subtitle` 44px) — do not invent a new size.
2. Any new label, caption, or tag is JetBrains Mono weight 500 uppercase with 0.08em–0.18em letter-spacing. Set it at `--size-label` (26px) or `--size-caption` (26px).
3. Any new slide carries a topbar at the top. The mono label color follows the surface (pink-on-green, green-on-cream, green-deep-on-pink).
4. Any new card is a `.topic-tile` (6px radius) or a `.step-tile` (8px radius). The monogram circle is the only fully round shape; do not introduce a fourth radius.
5. Any new section separator is a 2px hairline rule in the region's accent color. Never thinner, never heavier.
6. Any new fill color must come from the existing palette (`{colors.green}`, `{colors.green-lite}`, `{colors.pink}`, `{colors.cream}`, `{colors.cream-2}`). Do not introduce a yellow, blue, or third pink.
7. Any new body paragraph is serif weight 400 at `--size-body` (30px). Do not run body at weight 500.
8. Any new KPI figure is `{typography.stat-figure}`, the `.figure` class at `--size-hero` (220px). Smaller KPI sizes are not in the system — if the layout can't accommodate 220px, restructure the slide.
9. Any new chart uses the bar treatment (pink / cream / green fills, mono axes, 2px axis rules) on a green surface. The data composition is part of the system identity.
10. When in doubt, reach for fewer elements at larger sizes. The system's editorial register collapses when crowded.

## Known Gaps

- Source Serif 4 and JetBrains Mono are loaded from Google Fonts via `<link>`. Offline rendering will fall back to Georgia serif and Menlo mono respectively, which will preserve the rough character but lose the optical-size axis and the JetBrains Mono identity. Self-hosting recommended for offline / print reliability.
- The Source Serif 4 optical-size axis (`opsz` 8..60) is critical to the system's quality — using a non-opsz fallback face flattens the size-aware letterform contrast.
- The bar chart uses hand-set bar heights (`%` of a fixed plot region). There is no data-binding — extending the chart requires manually computing heights.
- The monogram circle, footline strings, and tile counters carry hardcoded text in the source. Replacing them with a deck's actual identity is required per-deck.
- The green-on-pink and pink-on-green text contrast ratios are sufficient at the display sizes used (`--size-title`, 96px, and up) but would fail WCAG AA at body-text sizes. Do not put body text in pink-on-green or green-on-pink — keep small text in cream-on-green or ink-on-cream.
