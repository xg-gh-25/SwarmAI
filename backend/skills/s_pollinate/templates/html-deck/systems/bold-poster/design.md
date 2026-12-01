---
version: alpha
name: Bold Poster
register: expressive
description: "A populist editorial poster system that mashes vintage Italian sports-magazine display lettering with classical serif body and tight monospace metadata. The display face is Shrikhand — a heavy slab/script hybrid with playful italic personality — rendered at poster scale (160-260px on the stage) and routinely tilted off-axis. Body runs Libre Baskerville for a literary editorial register; Space Grotesk handles tiny uppercase labels and chrome. The palette is uncompromising: white canvas, deep brown-black ink (#1C1410), single saturated tomato red (#D8000F), and a warm off-white (#F5F2EF) for alternating panels. Borders are bold 1.5-3px ink rules; the only shadow is a single stacked offset behind red display text. The aesthetic is loud, confident, and unmistakably print-poster — closer to a 1970s European brand annual report or a wine merchant's catalogue than a contemporary slide deck."

colors:
  bg: "#FFFFFF"
  dark: "#1C1410"
  red: "#D8000F"
  light: "#F5F2EF"

typography:
  hero-title:
    fontFamily: "'Shrikhand', cursive"
    fontWeight: 400
    lineHeight: 0.88
    letterSpacing: 1px
    color: "{colors.dark}"
  hero-title-red:
    fontFamily: "'Shrikhand', cursive"
    fontWeight: 400
    lineHeight: 0.85
    color: "{colors.red}"
    transform: "rotate(-4deg)"
  hero-title-bottom:
    fontFamily: "'Shrikhand', cursive"
    fontWeight: 400
    lineHeight: 0.9
    color: "{colors.dark}"
    transform: "rotate(2deg)"
  close-big:
    fontFamily: "'Shrikhand', cursive"
    fontWeight: 400
    lineHeight: 0.88
    color: "{colors.red}"
    transform: "rotate(-5deg)"
  stat-big:
    fontFamily: "'Shrikhand', cursive"
    fontWeight: 400
    lineHeight: 0.82
    color: "{colors.red}"
    transform: "rotate(-6deg)"
  red-quote:
    fontFamily: "'Shrikhand', cursive"
    fontWeight: 400
    lineHeight: 1.15
    color: "{colors.bg}"
    textShadow: "3px 3px 0 rgba(28,20,16,0.25), 5px 5px 0 rgba(28,20,16,0.2), 8px 8px 0 rgba(28,20,16,0.15)"
  section-header:
    fontFamily: "'Shrikhand', cursive"
    fontWeight: 400
    lineHeight: 1
    color: "{colors.dark}"
  section-header-lg:
    fontFamily: "'Shrikhand', cursive"
    fontWeight: 400
    lineHeight: 1
    color: "{colors.dark}"
  cell-number-lg:
    fontFamily: "'Shrikhand', cursive"
    fontWeight: 400
    lineHeight: 1
    color: "{colors.red}"
  cell-number-md:
    fontFamily: "'Shrikhand', cursive"
    fontWeight: 400
    lineHeight: 1
    color: "{colors.red}"
  card-title:
    fontFamily: "'Shrikhand', cursive"
    fontWeight: 400
    lineHeight: 1.1
    color: "{colors.dark}"
  card-title-sm:
    fontFamily: "'Shrikhand', cursive"
    fontWeight: 400
    lineHeight: 1.1
    color: "{colors.dark}"
  pillar-num:
    fontFamily: "'Shrikhand', cursive"
    fontWeight: 400
    lineHeight: 1
    color: "{colors.red}"
  pillar-title:
    fontFamily: "'Shrikhand', cursive"
    fontWeight: 400
    lineHeight: 1.15
    color: "{colors.dark}"
  stat-item-num:
    fontFamily: "'Shrikhand', cursive"
    fontWeight: 400
    lineHeight: 1
    color: "{colors.dark}"
  roadmap-title:
    fontFamily: "'Shrikhand', cursive"
    fontWeight: 400
    lineHeight: 1.1
  inline-stat:
    fontFamily: "'Shrikhand', cursive"
    fontWeight: 400
    lineHeight: 1
    color: "{colors.red}"
  body:
    fontFamily: "'Libre Baskerville', serif"
    fontWeight: 400
    lineHeight: 1.75
    color: "{colors.dark}"
  body-card:
    fontFamily: "'Libre Baskerville', serif"
    fontWeight: 400
    lineHeight: 1.6
    color: "{colors.dark}"
  body-cell:
    fontFamily: "'Libre Baskerville', serif"
    fontWeight: 400
    lineHeight: 1.55
    color: "{colors.dark}"
  body-small:
    fontFamily: "'Libre Baskerville', serif"
    fontWeight: 400
    lineHeight: 1.5
    color: "{colors.dark}"
  hero-meta:
    fontFamily: "'Libre Baskerville', serif"
    fontWeight: 400
    lineHeight: 1.5
    color: "{colors.dark}"
  tag-body:
    fontFamily: "'Libre Baskerville', serif"
    fontWeight: 400
    lineHeight: 1.6
    color: "{colors.dark}"
  red-cite:
    fontFamily: "'Libre Baskerville', serif"
    fontWeight: 400
    lineHeight: 1.5
    color: "{colors.bg}"
  close-sub:
    fontFamily: "'Libre Baskerville', serif"
    fontWeight: 400
    lineHeight: 1.6
    color: "{colors.dark}"
  label:
    fontFamily: "'Space Grotesk', sans-serif"
    fontWeight: 600
    letterSpacing: 2px
    textTransform: uppercase
    color: "{colors.dark}"
  label-red:
    fontFamily: "'Space Grotesk', sans-serif"
    fontWeight: 600
    letterSpacing: 2px
    textTransform: uppercase
    color: "{colors.red}"
  rm-label:
    fontFamily: "'Space Grotesk', sans-serif"
    fontWeight: 600
    letterSpacing: 3px
    textTransform: uppercase
    color: "{colors.red}"
  tag-label:
    fontFamily: "'Space Grotesk', sans-serif"
    fontWeight: 600
    letterSpacing: 3px
    textTransform: uppercase
    color: "{colors.red}"
  bullet-body:
    fontFamily: "'Space Grotesk', sans-serif"
    fontWeight: 400
    lineHeight: 1.45
    color: "{colors.dark}"
  counter:
    fontFamily: "'Space Grotesk', sans-serif"
    fontWeight: 600
    lineHeight: 1
    letterSpacing: 2px
    textTransform: uppercase
    color: "{colors.dark}"
  link:
    fontFamily: "'Space Grotesk', sans-serif"
    fontWeight: 600
    letterSpacing: 2px
    textTransform: uppercase
    color: "{colors.dark}"
  fc-micro:
    fontFamily: "'Space Grotesk', sans-serif"
    fontWeight: 400
    lineHeight: 1.4
    color: "{colors.dark}"

spacing:
  pad-slide: "48px 56px"
  pad-cell: "22px 20px"
  pad-cell-sm: "20px 24px"
  pad-pillar: "32px 24px"
  pad-card: "24px"
  pad-roadmap: "40px 48px"
  gap-grid-md: "24px 32px"
  gap-grid-roadmap: "28px 36px"
  gap-grid-stats: "48px"
  gap-stat-row: "20px"
  max-width-content: 1100px
  max-width-services: 1000px

canvas:
  background: "{colors.bg}"

components:
  section-bordered-grid:
    border: "3px solid {colors.dark}"
    description: "Heavy 3px ink border enclosing a three-column grid of cells. Each child cell carries a 1.5px ink inner border, producing a hairline-on-heavy double-border tabular grid. Used for financial-figure and summary-highlight grids."
  cell-bordered:
    border: "1.5px solid {colors.dark}"
    padding: "28px"
    description: "Tabular cell with 1.5px ink border. Lives inside a 3px-bordered parent grid; the two border weights touch to produce the system's signature grid-with-double-edge."
  red-leftbar-card:
    borderLeft: "4px solid {colors.red}"
    paddingLeft: 24px
    description: "Service or content card marked by a 4px solid red left rule and 24px left padding. The system's editorial card pattern — no outline, just the red rule signaling the start of a block."
  bullet-em-dash:
    glyph: "—"
    color: "{colors.red}"
    fontWeight: 700
    paddingLeft: 40px
    description: "List bullet using a red em-dash (—) glyph in place of a disc. The dash sits at position absolute left and the body text indents to clear it."
  bullet-bullet:
    glyph: "•"
    color: "{colors.red}"
    paddingLeft: 40px
    description: "List bullet using a red round bullet (•) glyph. Same indent pattern as the em-dash variant."
  pillar-panel:
    flex: 1
    padding: "32px 24px"
    borderRight: "3px solid {colors.dark}"
    description: "Vertical column panel inside a multi-pillar layout. Each pillar separated by a 3px ink vertical rule. Even panels swap background from {colors.bg} to {colors.light} for striping."
  red-panel:
    background: "{colors.red}"
    color: "{colors.bg}"
    description: "Full-bleed saturated red panel surface, set as a class on the slide's section. Carries white text with the stacked text-shadow on its headings and quote."
  dark-panel:
    background: "{colors.dark}"
    color: "{colors.bg}"
    description: "Full-bleed deep brown-black panel surface, set as a class on the slide's section. Carries white text and red accents (left bars, labels)."
  hero-title-stack:
    description: "A three-line stacked title (three spans in the h1): the first line in ink, the second in red rotated -4deg, the third in ink rotated +2deg. The composition is the system's signature opener."
---

## On the deck stage

This system is used on Pollinate's fixed 1920×1080 `<deck-stage>`: start from
`shared/html-template.md`. The **Theme CSS** below goes into `src/shared.css` right after
`shared/viewport-base.css`. It sets this system's palette (`--c-*`), the roles the base styles
read (`--slide-bg`, `--ink`, `--accent` …), its font stacks with their Simplified Chinese
faces, its type scale in stage pixels, and a few signature classes. Its font links are under
§ CJK & International Content › Loading.

Every size in this document is a stage pixel the Theme CSS sets. The deck stage scales,
navigates and prints the slides; draw none of this. Where it shows a slide number, write the empty
marker `<span data-slide-counter><span data-slide-number="2"></span> / <span data-slide-total="2"></span></span>`; the deck runtime fills in the number and the total
when the deck is rendered.

## Theme CSS

```css
/* Bold Poster: Theme CSS for the 1920x1080 deck stage. Paste it whole into src/shared.css
   after shared/viewport-base.css (shared/html-template.md). */
:root {
    /* palette */
    --c-bg: #FFFFFF;
    --c-dark: #1C1410;
    --c-red: #D8000F;
    --c-light: #F5F2EF;
    /* roles read by viewport-base.css */
    --stage-bg: var(--c-bg);
    --slide-bg: var(--c-bg);
    --ink: var(--c-dark);
    --ink-muted: rgba(28, 20, 16, 0.68);
    --accent: var(--c-red);
    --rule: var(--c-dark);
    /* fonts: Latin first, then Simplified Chinese, then generic */
    --font-display: 'Shrikhand', 'Noto Serif SC', serif;
    --font-body: 'Libre Baskerville', 'Noto Serif SC', serif;
    --font-label: 'Space Grotesk', 'Noto Sans SC', sans-serif;
    /* type scale, stage px */
    --size-display: 160px;
    --size-title: 88px;
    --size-subtitle: 40px;
    --size-body: 30px;
    --size-label: 24px;
    --size-caption: 24px;
    --size-hero: 260px;
    --weight-display: 400;
    --weight-title: 400;
    --weight-body: 400;
    --leading-display: 0.9;
    --leading-title: 1.05;
    --leading-body: 1.55;
    --tracking-display: 0;
    --tracking-title: 0;
    --label-transform: uppercase;
    --label-tracking: 0.12em;
}
deck-stage h1 { color: var(--accent); }
:root:lang(zh) { --weight-display: 900; --weight-title: 900; }
/* on the <section>: class="red-panel" (or "red"), the full-bleed red statement surface */
deck-stage > section.red, deck-stage > section.red-panel { background-color: var(--accent); color: var(--c-bg); --ink: var(--c-bg); --ink-muted: rgba(255, 255, 255, 0.8); --accent: var(--c-bg); }
deck-stage > section.red-panel :is(h1, h2, h3, blockquote), deck-stage > section.red :is(h1, h2, h3, blockquote) { text-shadow: 3px 3px 0 rgba(28, 20, 16, 0.25), 5px 5px 0 rgba(28, 20, 16, 0.2), 8px 8px 0 rgba(28, 20, 16, 0.15); }
deck-stage .cell { padding: 28px; border: 2px solid var(--ink); }
deck-stage .rule-left, deck-stage .red-leftbar-card { padding-left: 24px; border-left: 4px solid var(--accent); }
/* on the <ul>: class="bullet-em-dash" or class="bullet-bullet" */
deck-stage .bullet-em-dash, deck-stage .bullet-bullet { list-style: none; padding-left: 0; }
deck-stage .bullet-em-dash > li, deck-stage .bullet-bullet > li { position: relative; padding-left: 40px; }
deck-stage .bullet-em-dash > li::before { content: "\2014"; position: absolute; left: 0; color: var(--accent); font-family: var(--font-label); font-weight: 700; }
deck-stage .bullet-bullet > li::before { content: "\2022"; position: absolute; left: 4px; color: var(--accent); font-family: var(--font-label); font-weight: 700; }
/* on the <section>: class="dark-panel", the full-bleed dark surface (red accents stay red) */
deck-stage > section.dark-panel { background-color: var(--c-dark); color: var(--c-bg); --ink: var(--c-bg); --ink-muted: rgba(255, 255, 255, 0.8); }
/* the double-border tabular grid: a 3px outer frame around 1.5px cells */
deck-stage .section-bordered-grid { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); border: 3px solid var(--ink); }
deck-stage .cell-bordered { padding: 28px; border: 1.5px solid var(--ink); }
/* pillars: <div class="pillars" style="display: flex"> of .pillar-panel columns, even ones striped off-white */
deck-stage .pillar-panel { flex: 1; padding: 32px 24px; border-right: 3px solid var(--ink); }
deck-stage .pillar-panel:nth-child(even) { background-color: var(--c-light); }
deck-stage .pillar-panel:last-child { border-right: 0; }
/* the cover's three-line title: <h1 class="hero-title-stack"><span>..</span><span>..</span><span>..</span></h1> */
deck-stage .hero-title-stack > * { display: block; color: var(--c-dark); }
deck-stage .hero-title-stack > :nth-child(2) { color: var(--c-red); transform: rotate(-4deg); }
deck-stage .hero-title-stack > :nth-child(3) { transform: rotate(2deg); }
```


## Overview

Bold Poster is a **populist editorial poster system** that lifts its visual vocabulary from vintage Italian sports magazines, mid-century European brand annual reports, and wine-merchant catalogues. The premise is that every slide should feel printed — set in heavy display type, locked to one strong red accent, on a white or off-white sheet, with grids ruled in ink and decoration kept to a strict minimum.

The type system is three faces working in tight roles. **Shrikhand** (Google Fonts) is the display face — a heavy slab/script hybrid with chunky italic terminals, narrow apertures, and a distinctly Italian-sports-script personality. Used at poster scale (`--size-display` 160px to `--size-hero` 260px) and almost always with playful rotation (-6° to +2°), Shrikhand carries every hero title, every section header, every stat figure, every card title. **Libre Baskerville** (Google Fonts) is the body face — a classical literary serif with strong stroke contrast that anchors the system in editorial register. Used at `--size-body` (30px) with 1.55-1.75 line-height in deep ink, Libre Baskerville is what makes the system feel printed rather than digital. **Space Grotesk** (Google Fonts) is the chrome face — used exclusively for uppercase labels (`--size-label`, 24px, 0.12em tracking), bullet body inside cards, and slide counters. The Space Grotesk treatment is the system's "metadata" voice.

The color philosophy is **uncompromising restraint**: white canvas, deep brown-black ink (`{colors.dark}` — `#1C1410`), single saturated tomato red (`{colors.red}` — `#D8000F`), and a warm off-white (`{colors.light}` — `#F5F2EF`) for alternating panels. There are no secondary brand colors, no gradients (except the inside of the stacked text-shadow), no tints, no semantic state colors. Every numerical callout, every active rule, every CTA, every emphasis moment is red — and red is reserved for these moments only (it is never used as body text, never as fill on a card without text on top, never as a tint).

Depth is **structural, not atmospheric**. The system has no drop shadows except a single stacked text-shadow applied to display text on red panels (three steps at 3/3, 5/5, 8/8 in decreasing-opacity ink). All other depth comes from heavy borders: 3px ink outlines on tabular grids, 1.5-2px ink borders on cells, 4px red left rules on editorial cards. The double-border treatment (3px outer + 1.5px inner) is the system's signature tabular pattern — it produces a printed-newsprint quality that defines the look.

**Density philosophy: high — populist and packed.** This system reads as authoritative when slides are dense and timid when sparse. Roadmap, pillar, and financial slides routinely carry 3-6 distinct cells with body paragraphs, bullet lists, and tabular data — and they read as energetic, not crowded. Conversely, hero, closing, and statement slides intentionally drop to one or two huge display elements with massive negative space — the very-low and very-high density polarities are both deliberate. A typical content slide carries a section header + a grid of 3-6 cells, each holding a red numerical/title + a Libre Baskerville body paragraph + 3-6 Space Grotesk mono bullets. A typical statement slide carries one rotated red Shrikhand element occupying half the canvas with a single tagline below.

**Key Characteristics:**
- White (`{colors.bg}`) canvas alternating with off-white (`{colors.light}`) panels for striping, plus dark (`{colors.dark}`) and red (`{colors.red}`) full-bleed panel surfaces for statement moments.
- Single tomato red (`{colors.red}`) as the only accent — used for every numerical figure, every section rule, every label, every left-bar marker.
- Three-face stack: Shrikhand (display + numerical), Libre Baskerville (body), Space Grotesk (mono labels + bullets + chrome).
- Display Shrikhand is routinely tilted (-6° to +2°) — the rotation is the system's signature movement.
- Heavy ink borders: 3px on tabular grid containers, 1.5-2px on cells, 4px red on editorial leftbar cards.
- Stacked text-shadow (three steps at 3/3, 5/5, 8/8 in decreasing ink opacity) on red-panel display elements — the only shadow in the system.
- Em-dash and bullet glyphs in red as list markers — never default disc bullets.
- Hero compositions stack three Shrikhand lines (`{components.hero-title-stack}`) with one in red and two tilted.

## Colors

### Palette

- **Bg** (`{colors.bg}` — `#FFFFFF`): Pure white canvas. The default ground for most surfaces. Reads as fresh newsprint paper.
- **Dark** (`{colors.dark}` — `#1C1410`): A deep brown-black with warm bias — not pure black. Used for every line of body text, every border, every Space Grotesk label, every Libre Baskerville paragraph, and as a full-bleed panel ground on roadmap-class surfaces. The warmth distinguishes it from generic editorial black.
- **Red** (`{colors.red}` — `#D8000F`): Saturated tomato red. The system's single accent. Used for every numerical figure (Shrikhand red numerals are the most common element), every section eyebrow label, every leftbar rule on editorial cards, every list bullet glyph, and as a full-bleed panel ground on statement-class surfaces. Never used as body text color, never as a tint, never as a card fill without overlaid text.
- **Light** (`{colors.light}` — `#F5F2EF`): Warm off-white. Used for alternating panel backgrounds inside pillar layouts (every other pillar swaps to off-white for vertical striping). Subtly warmer than the white canvas — creates surface differentiation without disrupting the printed-paper register.

### Defaults

- **Default surface background**: `{colors.bg}` (white). For statement moments, switch to `{colors.red}` (full-bleed red panel). For roadmap-class moments, switch to `{colors.dark}`. For striping inside a pillar layout, alternate `{colors.bg}` and `{colors.light}`.
- **Default headline / display color on white surfaces**: `{colors.dark}` for primary headlines, `{colors.red}` for numerical figures and stat-class display elements.
- **Default headline color on red panels**: `{colors.bg}` (white) with the stacked text-shadow treatment.
- **Default headline color on dark panels**: `{colors.bg}` (white). Numerical accents stay `{colors.red}`.
- **Default body text color**: `{colors.dark}` on white/light surfaces, `{colors.bg}` (white) on dark/red surfaces with opacity 0.5-0.8 for tertiary content.
- **Default eyebrow / label color**: `{colors.red}` on white surfaces (red Space Grotesk uppercase at 0.12em tracking), `{colors.dark}` for the smaller cell labels inside grids.
- **Default leftbar rule color**: `{colors.red}`. The 4px red left rule is the editorial card signature.
- **Default border color for cells and grids**: `{colors.dark}`. There are no colored cell borders.
- **Default bullet glyph color**: `{colors.red}`. Default disc bullets do not exist in this system; every list uses red em-dash or red round-bullet glyphs.

The system commits **hard** to the four-color palette. Don't introduce a fifth color (green for positive, blue for info, yellow for highlight). All emphasis is achieved by red, all body is dark on light, all inversion is white on red or white on dark. Categorical differentiation comes from positioning, label, and tilt — never from color.

## Typography

### Font Family Stack
The system runs three faces, each tightly bound to its role.

**Shrikhand** (Google Fonts) is the display + numerical face. It's a single-weight (400) heavy slab-script with playful italic-leaning forms and narrow apertures — a face that reads as both old-world (postcard-script) and contemporary (variable-weight digital display). Used at every scale from `--size-subtitle` (40px, inline stats) to `--size-hero` (260px, the hero stat). Always weight 400 (the face has no other weights). Rotation is part of the face's voice — multiple Shrikhand elements per slide carry transforms ranging from -6° to +2°.

**Libre Baskerville** (Google Fonts, 400 / 700 + italic) is the body face. A classical literary serif with high stroke contrast — used for every paragraph, every body cell, every metadata line, every cite, every close-sub. Set at `--size-body` (30px) with 1.55-1.75 line-height, the face reads as comfortably editorial. The face's italic and bold weights are loaded but used sparingly — italic exists for inline emphasis, bold weight 700 is rarely needed since Shrikhand already handles all the heavy display work.

**Space Grotesk** (Google Fonts, weights 400-700) is the metadata + chrome face. Used at `--size-label` (24px) in uppercase with 0.12em letter-spacing for labels, eyebrows, slide counters, and card bullet bodies (when not using Libre Baskerville). The wide-tracked uppercase treatment is the system's "stamped metadata" voice.

The roles are non-overlapping: Shrikhand handles every display moment and every numerical figure; Libre Baskerville handles every body paragraph and editorial text; Space Grotesk handles every uppercase label, bullet, and chrome element. Don't cross — Shrikhand body would be illegible; Libre Baskerville labels would look like book footnotes; Space Grotesk headlines would feel like a tech startup.

### Typography Scale

| Token | Size (stage) | Family | Weight | Use |
|---|---|---|---|---|
| `{typography.stat-big}` | `--size-hero` (260px) | Shrikhand | 400 | Hero-class stat figure (rotated -6°, always red) |
| `{typography.hero-title-red}` | `--size-display` (160px) | Shrikhand | 400 | Red second line of the hero stack (rotated -4°) |
| `{typography.close-big}` | `--size-display` (160px) | Shrikhand | 400 | Closing-statement title (rotated -5°, always red) |
| `{typography.hero-title}` | `--size-display` (160px) | Shrikhand | 400 | Top line of the hero stack (no rotation) |
| `{typography.hero-title-bottom}` | `--size-display` (160px) | Shrikhand | 400 | Bottom line of the hero stack (rotated +2°) |
| `{typography.section-header-lg}` | `--size-title` (88px) | Shrikhand | 400 | Large section header for financial / dense-data slides |
| `{typography.section-header}` | `--size-title` (88px) | Shrikhand | 400 | Standard section header (`h2`: summary, services, close) |
| `{typography.pillar-num}` | `--size-subtitle` (40px) | Shrikhand | 400 | Numeral atop a pillar panel (red) |
| `{typography.cell-number-lg}` / `{typography.cell-number-md}` | `.card-figure` at `--size-title` (88px) | Shrikhand | 400 | Tabular cell numerical figure (in red) |
| `{typography.stat-item-num}` | `--size-subtitle` (40px) | Shrikhand | 400 | Inline supplementary stat numeral (dark color) |
| `{typography.card-title}` | `--size-subtitle` (40px) | Shrikhand | 400 | Card title (`h3`) |
| `{typography.card-title-sm}` | `--size-subtitle` (40px) | Shrikhand | 400 | Cell title |
| `{typography.pillar-title}` | `--size-subtitle` (40px) | Shrikhand | 400 | Pillar panel title |
| `{typography.roadmap-title}` | `--size-subtitle` (40px) | Shrikhand | 400 | Roadmap phase title (white on dark surface) |
| `{typography.red-quote}` | the quote layout's blockquote, 1.45 x `--size-subtitle` | Shrikhand | 400 | Quote body on a red panel (white text + stacked shadow) |
| `{typography.inline-stat}` | `--size-subtitle` (40px) | Shrikhand | 400 | Inline mini-stat number (red) inside a body block |
| `{typography.body}` | `--size-body` (30px) | Libre Baskerville | 400 | Standard body paragraph |
| `{typography.body-card}` | `--size-body` (30px) | Libre Baskerville | 400 | Card body |
| `{typography.body-cell}` | `--size-body` (30px) | Libre Baskerville | 400 | Tabular cell body inside grids |
| `{typography.body-small}` | `--size-body` (30px) | Libre Baskerville | 400 | Body for summary highlights |
| `{typography.hero-meta}` | `--size-caption` (24px) | Libre Baskerville | 400 | Hero meta line above the title stack |
| `{typography.red-cite}` | `.attribution` at `--size-label` (24px) | Libre Baskerville | 400 | Citation under a red-panel quote (white text) |
| `{typography.close-sub}` | `.lead` at `--size-subtitle` (40px) | Libre Baskerville | 400 | Subtitle / contact line under a closing title |
| `{typography.label-red}` / `{typography.tag-label}` | `--size-label` (24px) | Space Grotesk | 600 | Section label (uppercase, 0.12em tracking, red) |
| `{typography.label}` | `--size-label` (24px) | Space Grotesk | 600 | Cell label inside grids (uppercase, 0.12em tracking, dark) |
| `{typography.rm-label}` | `--size-label` (24px) | Space Grotesk | 600 | Roadmap phase label (uppercase, 0.12em tracking, red) |
| `{typography.bullet-body}` | `--size-body` (30px) | Space Grotesk | 400 | List bullet body inside cards and pillars |
| `{typography.counter}` | `--size-caption` (24px) | Space Grotesk | 600 | Slide counter |
| `{typography.link}` | `--size-label` (24px) | Space Grotesk | 600 | Closing contact line (uppercase, 0.12em tracking) |
| `{typography.fc-micro}` | `--size-caption` (24px) | Space Grotesk | 400 | Micro-context line at the bottom of a tabular cell |

### Defaults

- **Default size for a hero or cover title**: the `{components.hero-title-stack}` h1 at `--size-display` (160px): `{typography.hero-title}` on the first line, `{typography.hero-title-red}` (red, rotated -4°) on the second and `{typography.hero-title-bottom}` (rotated +2°) on the third. The three-line stacked composition is the system's standard hero pattern.
- **Default size for a primary section headline**: `{typography.section-header}` at `--size-title` (88px). Always Shrikhand.
- **Default size for a hero-class statistic**: `{typography.stat-big}` at `--size-hero` (260px) rotated -6°, always red.
- **Default size for a tabular cell numeral**: `{typography.cell-number-md}`, a `.card-figure` at `--size-title` (88px) in red.
- **Default size for body**: `{typography.body}` at `--size-body` (30px), Libre Baskerville at line-height 1.55-1.75.
- **Default size for a card body**: `{typography.body-card}` at `--size-body` (30px) at line-height 1.6.
- **Default size for a section eyebrow label**: `{typography.tag-label}` at `--size-label` (24px), Space Grotesk weight 600 in red, uppercase, with 0.12em letter-spacing.
- **Default size for a list bullet body**: `{typography.bullet-body}` at `--size-body` (30px), Space Grotesk weight 400.
- **Default weight for Shrikhand**: 400 — the face has no other weights.
- **Default weight for Libre Baskerville body**: 400. Bold (700) is used only for inline emphasis inside body paragraphs.
- **Default weight for Space Grotesk labels**: 600. Wide tracking is the system's label voice; weight 400 is for bullet bodies only.

When unsure which display token to reach for, default to `{typography.section-header}` (`--size-title`, 88px) for a primary slide section opener. Reserve `{typography.stat-big}` for hero-stat moments and `{typography.hero-title}` triples for cover-class surfaces.

### Signature Treatments

These treatments are **non-optional whenever the corresponding element type is used**:

- **Every hero-class Shrikhand title is a multi-line stacked composition (`{components.hero-title-stack}`) with rotated lines and a red line.** A single-line Shrikhand hero title without rotation or color contrast collapses into a generic display moment.
- **Every tabular numerical cell figure is Shrikhand at the cell-number scale (`--size-title`, 88px) in `{colors.red}`.** Numerical cells in dark text break the system's hierarchy — red is the data signal.
- **Every section eyebrow is Space Grotesk weight 600 in `{colors.red}`, uppercase, with 0.12em letter-spacing.** No exceptions. Eyebrows at any other tracking, weight, color, or case are not the system's eyebrow.
- **Every statement-class Shrikhand element (stat-big, close-big) is rotated -5° to -6° in `{colors.red}`** (set the rotation in the slide's CSS). Untilted red Shrikhand at hero scale looks like a misplaced word — the tilt is the system's "movement" signal.
- **Every red-panel display element carries the stacked text-shadow** (`3px 3px 0 rgba(28,20,16,0.25), 5px 5px 0 rgba(28,20,16,0.2), 8px 8px 0 rgba(28,20,16,0.15)`), which the `red-panel` section class gives its h1-h3 and blockquote. Without the shadow, white Shrikhand on red reads as floating; with it, the text feels printed-and-pressed into the panel.
- **Every list bullet uses a `{colors.red}` em-dash (—) or round-bullet (•) glyph** (`{components.bullet-em-dash}` / `{components.bullet-bullet}` on the list), at position absolute left with a 40px indent on the body. Default disc bullets do not exist; the red marker is the system's list signal.
- **Every Libre Baskerville body is at line-height ≥ 1.5 (preferably 1.6-1.75).** Tighter line-height collapses the editorial register.
- **Every body strong (`<strong>`) inside a Libre Baskerville paragraph switches face to Space Grotesk weight 600.** The inline face-switch is the system's primary inline emphasis mechanism — a serif strong tag does not produce the same effect.

### Typography Principles

The voice contrast is **chunky tilted display Shrikhand ↔ literary serif body ↔ wide-tracked mono labels**. Italic is rare (Libre Baskerville italic exists but is used only for inline emphasis inside body); underline is not used. Bold within Libre Baskerville body is replaced by an inline face-switch to Space Grotesk weight 600 — the change-of-face is the emphasis signal.

Numerical content (stat figures, financial values, percentage callouts, mini-stats) is always Shrikhand in red. Even small inline stats inside body cells become red Shrikhand. The numerical-as-display pattern is what gives the system its sports-magazine register.

## Layout

### Canvas System
Each slide is the 1920×1080 stage, padded at `--pad-y` (96px) and `--pad-x` (120px) by the base. The deck stage scales, navigates and prints the slides; draw none of this. Hero slides align their title stack to the top left.

### Padding and Gap Scale

| Space | Stage value | Use |
|---|---|---|
| Slide padding | `--pad-y` 96px, `--pad-x` 120px | From the slide edge to content |
| Cell padding | 28px | Inside a `.cell` or `{components.cell-bordered}` |
| Pillar padding | 32px 24px | Inside a `{components.pillar-panel}` |
| Leftbar padding | 24px | Between the red rule and the text of a `{components.red-leftbar-card}` |
| Gap | `--gap` 32px | Between the blocks of a slide and between cards |

### Slide Counter
Where a slide shows its number, write the `<span data-slide-counter><span data-slide-number="2"></span> / <span data-slide-total="2"></span></span>` marker in the slide's `.slide-foot`; the base sets it in Space Grotesk at `--size-caption` (24px) in muted ink.

### Surface Variations
The deck cycles through five surface treatments:
- **White content surfaces** — default, most slides.
- **Off-white striped panels** — inside pillar layouts, alternating columns get `{colors.light}` background for vertical striping.
- **Full-bleed red panel** (`{components.red-panel}` on the section) — statement / quote slides flood the canvas in `{colors.red}` with white display text and the stacked text-shadow.
- **Full-bleed dark panel** (`{components.dark-panel}` on the section) — roadmap-class surfaces use `{colors.dark}` ground with white text and red accents.
- **Bordered tabular grids** — financial-figure and summary-highlight grids (`{components.section-bordered-grid}` of `{components.cell-bordered}` cells) carry a 3px ink outer border + 1.5px ink inner cell borders, producing the system's signature double-border tabular composition.

### Hero Stack Composition
The standard cover/hero pattern is a **three-line Shrikhand stack** (`{components.hero-title-stack}`): the second line is red and rotated -4°, the third rotated +2°; the slide may size the lines differently. The stack reads top-left → bottom-right, with the smallest line at the bottom and the boldest red rotation in the middle. The composition is the system's most distinctive opener.

## Depth and Elevation

### No Cards, No Shadows (Mostly)
The system uses **almost no box-shadows**. Cards do not float off the surface via shadow. Depth comes from:
- **Heavy borders** (3px outer + 1.5px inner double-border on tabular grids; 2px solid borders on `.cell` cards; 4px red left rules on editorial leftbar cards).
- **Surface inversion** (full-bleed red or dark panels switch the entire surface).
- **Tilted display elements** that break the grid alignment.

### The Single Shadow Pattern (Stacked Text Shadow)
The only shadow in the entire system is the **stacked text-shadow on red display text on red panels**: three steps at 3/3, 5/5, 8/8 with decreasing-opacity ink fill (0.25, 0.20, 0.15). The shadow is applied via `text-shadow:` not `box-shadow:`. The effect is a printed-press feel — the text reads as having been stamped slightly off-register, three times. The `red-panel` section class applies it to the headings and blockquote of a red slide only.

### Border-as-Depth (Tabular Grid Signature)
The financial-grid and summary-highlight-grid patterns use a **3px solid ink outer border** with **1.5px solid ink inner cell borders** — the two border weights touch at every cell intersection, producing a printed-newsprint quality. This is the system's primary structural depth mechanism on data-heavy surfaces.

### Leftbar Rules
Editorial cards (service cards, roadmap phases) are marked by a **4px red solid left border** with 24px padding-left (`{components.red-leftbar-card}`). The leftbar rule signals "this is a card" without enclosing it — the card reads as cantilevered off the red rule. This is the system's most common card pattern.

### Tilt as Depth
Rotated Shrikhand display elements break the horizontal baseline and create perceived dimensionality without using perspective. The standard rotations are -6° (stat-big), -5° (close-big), -4° (hero-title-red), +2° (hero-title-bottom). These tilts are part of the system's spatial language.

## Shapes and Treatment

### Border Radius
- **Zero** on everything. Every card, every cell, every panel, every callout is a strict rectangle.

The square-corner discipline is essential. Rounded cards immediately collapse the printed-poster feel into generic web aesthetic.

### Border Weights
- **4px solid `{colors.red}`** — used on the editorial leftbar card, on white and dark surfaces.
- **3px solid `{colors.dark}`** — used on the outer border of tabular grids (`{components.section-bordered-grid}`) and as the vertical pillar separator.
- **2px solid `{colors.dark}`** — used as the outline border on `.cell` cards.
- **1.5px solid `{colors.dark}`** — used on inner cells of tabular grids (`{components.cell-bordered}`).

The border ladder (1.5px / 2px / 3px / 4px) is fixed. Every border is solid; dashed and dotted borders do not exist.

### Decorative Element Types

**Hero title stack** (`{components.hero-title-stack}`) — A three-line Shrikhand composition with rotation and color contrast. The system's signature opener.

**Red panel** (`{components.red-panel}`) — Full-bleed `{colors.red}` ground with white display text carrying the stacked text-shadow. Used for statement / quote moments.

**Dark panel** (`{components.dark-panel}`) — Full-bleed `{colors.dark}` ground with white text and red accents. Used for roadmap-class dense-data surfaces.

**Tabular bordered grid** (`{components.section-bordered-grid}` + `{components.cell-bordered}`) — 3px ink outer border + 1.5px ink inner cell borders producing a double-border tabular composition. Each cell holds a Shrikhand red numeral + Space Grotesk uppercase label + Libre Baskerville body paragraph + optional Space Grotesk micro line at bottom.

**Red leftbar card** (`{components.red-leftbar-card}`) — A 4px solid red left rule with 24px left padding holding a Shrikhand card title + Libre Baskerville body + Space Grotesk red-bullet list. The system's primary editorial card pattern.

**Pillar panel** (`{components.pillar-panel}`) — A vertical column inside a multi-pillar layout, separated by 3px ink vertical rules and alternating between white and off-white backgrounds. Each pillar holds a Shrikhand red numeral, Shrikhand title, Libre Baskerville lead, and a red-bullet list.

**Bordered cell** (`.cell`) — A 2px solid ink-bordered card with 28px padding holding a Space Grotesk red label + Shrikhand title + Libre Baskerville body + an inline stats row.

**Em-dash bullet** (`{components.bullet-em-dash}`) — A red em-dash glyph at position absolute left with a 40px indent on the body. The system's primary list marker.

**Round bullet** (`{components.bullet-bullet}`) — A red round-bullet glyph at position absolute left with a 40px indent on the body. Secondary list marker, used in card and pillar bullets.

**Stacked text shadow** — Three-step decreasing-opacity ink shadow that the `red-panel` class applies to display text on red panels. The system's only shadow treatment.

**Tilted display** — Shrikhand elements rotated -6° to +2°. Used on hero-title-red, stat-big, close-big, and hero-title-bottom.

## Do's and Don'ts

### Do

- Apply `{colors.bg}` (white) as the default canvas on most surfaces. Switch to `{colors.red}` for statement slides, `{colors.dark}` for dense-data slides, and alternate `{colors.bg}` / `{colors.light}` for vertical pillar striping.
- Set every hero-class title as a multi-line Shrikhand stack with at least one rotated line and at least one red line. The composed-stack is the system's opener signature.
- Use Shrikhand at every numerical-callout moment in `{colors.red}` — tabular cells, summary highlights, pillar numbers, inline mini-stats. Red Shrikhand numerals are the system's data voice.
- Set every section eyebrow in Space Grotesk weight 600 uppercase with 0.12em letter-spacing in `{colors.red}`. The wide-tracked red label is the universal section opener.
- Apply the stacked text-shadow to red display text on red panels. The three-step decreasing-opacity ink shadow is the system's only shadow and creates the printed-press feel.
- Use the 4px red leftbar pattern (`{components.red-leftbar-card}`) for editorial cards. The cantilevered-off-the-rule treatment is the system's primary card pattern.
- Build tabular grids with the double-border treatment (`{components.section-bordered-grid}` of `{components.cell-bordered}` cells): 3px ink outer border + 1.5px ink inner cell borders touching at intersections.
- Render every list bullet with a red em-dash (`{components.bullet-em-dash}`) or red round-bullet (`{components.bullet-bullet}`) at position absolute left. Default disc bullets are forbidden.
- Tilt Shrikhand statement elements (-5° to -6°) to create the system's signature movement. Untilted red statement display reads as misplaced.
- Use Libre Baskerville at line-height 1.5-1.75 in `{colors.dark}` for every body paragraph. The literary editorial body is what makes the system feel printed.

### Don't

- Don't introduce a second accent color. Red is the only accent — green for positive, blue for info, yellow for highlight all break the single-accent discipline.
- Don't round any corner on cards, panels, cells, or callouts. Square corners are non-negotiable.
- Don't add drop shadows or blurred shadows. The system has zero box-shadows; the only shadow is the stacked text-shadow on red display text.
- Don't substitute fonts. Shrikhand + Libre Baskerville + Space Grotesk is the trio. Replacing Shrikhand with any other display face collapses the entire identity.
- Don't use Shrikhand for body or Libre Baskerville for labels. The three-face role discipline is non-negotiable.
- Don't use default bullet points or disc list markers. Lists always use red em-dash or red round-bullet glyphs at position absolute left.
- Don't omit the tilt on hero-class red Shrikhand elements. The rotation is the system's signature movement; untilted red display reads as flat.
- Don't render headlines in red on white surfaces (except for stat-big, close-big, hero-title-red — the rotated statement elements). Most section headers are `{colors.dark}` Shrikhand, not red.
- Don't tighten Libre Baskerville body line-height below 1.5. Tight body line-height collapses the literary register into something cramped.
- Don't crowd a statement slide with cards or structural content. Statement surfaces (red panel, stat slide, close slide) deliberately reserve massive negative space around a single rotated red display element.

## Responsive Behavior

The deck stage scales, navigates and prints the slides; draw none of this. Borders and rotation transforms are stage values and scale with the stage as a whole; rotations and the stacked text-shadow print as they show.

## CJK & International Content

When using this template for Chinese (or other CJK) content, swap the Latin typeface stack for an equivalent Chinese pairing and apply universal CJK adjustments. All recommended Chinese fonts load via CDN — no install required.

### Recommended Chinese Pairing

| Role | Latin (default) | Chinese counterpart |
|---|---|---|
| Display / hero / stat / section header / numerical figures / card titles | Shrikhand 400 (heavy slab-script, rotated) | 思源宋体 Noto Serif SC 900 |
| Body / body-card / body-cell / hero-meta / cite / close-sub | Libre Baskerville 400 (literary serif) | 思源宋体 Noto Serif SC 400 |
| Label / bullet body / counter / link / micro chrome | Space Grotesk 400–600 (uppercase, 2–3px tracking) | 思源黑体 Noto Sans SC 500 (no transform, no tracking) |

### Mixed-Content Strategy

**Strategy A** — single CJK family per role with Latin glyph coverage built in. Use **思源宋体 Noto Serif SC** for both display and body (weight 900 for display, weight 400 for body — visual hierarchy comes from weight, size, color, and rotation, not face contrast). Use **思源黑体 Noto Sans SC** weight 500 for the small uppercase chrome (labels, bullet bodies, counter, links). 思源宋体 ships Latin glyphs that pair cleanly with Chinese characters; for mixed display moments, 思源宋体 weight 900 will render both 中文 and Latin in the same heavy serif voice.

### Loading

The font links of this system. Copy them into the deck's `<head>` unchanged
(`shared/html-template.md`); the renderer caches and inlines them. They load every Latin and
Simplified Chinese family the Theme CSS names.

```html
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link href="https://fonts.googleapis.com/css2?family=Noto+Serif+SC:wght@400;500;700;900&family=Noto+Sans+SC:wght@400;500;600&family=Shrikhand&family=Libre+Baskerville:ital,wght@0,400;0,700;1,400&family=Space+Grotesk:wght@300;400;500;600;700&display=swap" rel="stylesheet">
```

### Universal CJK Adjustments

- **Line-height**: increase by ~15–25% from the Latin spec. Body 1.75–1.85 (already close to Libre Baskerville 1.75; keep at 1.8 for CJK), display 1.1–1.25 (up from the very tight 0.82–0.9 used on Shrikhand). Display at 0.82 collides vertically in CJK; open to 1.0 minimum.
- **Letter-spacing**: set to 0 on every CJK run. The template's slight positive tracking on hero-title and the wide tracking on Space Grotesk labels both read as gappy on square CJK glyphs.
- **Text transform**: don't apply `uppercase` to Chinese text — CJK has no case. Every Space Grotesk label, tag-label, rm-label, counter, and link uses `text-transform: uppercase` in the Latin original; remove for CJK runs.
- **Punctuation**: use full-width Chinese punctuation （，。：；！？「」（））.
- **No period on display headlines**: Chinese typography convention omits trailing 。 on display-scale headlines.
- **Space between CJK and Latin (盘古之白)**: insert an ASCII space between every Chinese character and adjacent Latin character or digit. Write `1970 米兰式海报` not `1970米兰式海报`.
- **One font per sentence**: 思源宋体 covers both CJK and Latin glyphs in a unified serif style — let it handle mixed sentences in display and body. Don't let the browser fall back to Shrikhand or Libre Baskerville mid-word for ASCII characters.

### Aesthetic Notes for This System

The system's identity rests on **Shrikhand's chunky slab-script personality + rotation + saturated red**. Shrikhand is the most distinctive single decision in this template — and it has no Chinese equivalent. 思源宋体 weight 900 carries weight and editorial register but loses the playful italic-leaning slab character entirely. Compensate by **leaning harder on the non-typographic signatures**: keep all rotations intact (-6° on stat-big, -5° on close-big, -4° on hero-title-red, +2° on hero-title-bottom), keep the stacked text-shadow on red-panel display, keep the saturated tomato red as the only accent, keep the 3px + 1.5px double-border tabular grids, keep the red leftbar cards, keep the red em-dash bullet markers. The rotation, red, and printed-newsprint structural language survive the face swap.

The system's three-face role discipline (Shrikhand display / Libre Baskerville body / Space Grotesk chrome) collapses to a two-face system in CJK: 思源宋体 for everything Latin-serif, 思源黑体 for everything Latin-mono. The body-vs-display contrast becomes pure weight (400 vs 900) plus color (dark vs red). For inline `<strong>` emphasis inside body, switch from 思源宋体 400 to 思源黑体 600 — the change-of-face is what signals emphasis in the Latin original, and the serif-to-sans swap preserves the same logic in CJK.

### Known CJK Gap

- **No exact online CJK match for Shrikhand's slab-script personality.** The face is Italian-sports-magazine display script with chunky terminals and playful italic forms — there is no Chinese equivalent on Google Fonts, Adobe Fonts, or cn-fontsource. 思源宋体 weight 900 gives heft and editorial register but reads as serious rather than playful. The rotation transforms and saturated red carry the playful-sports-magazine voice on their own; don't drop the tilts when translating to CJK.
- **No CDN Chinese monospace face for the chrome voice.** Space Grotesk's role (uppercase tracked labels, slide counter) depends on the uppercase + 2–3px tracking treatment. 思源黑体 weight 500–600 at 0 tracking is the closest match but loses the "stamped metadata" signal. The red color and the border and leftbar treatments do most of the chrome-recognition work in a CJK build.
- **Libre Baskerville's classical literary register has no exact Chinese counterpart.** 思源宋体 reads as institutional-modern rather than 19th-century-literary. For projects that need the literary-quarterly voice specifically (long body paragraphs in essays or manifestos), consider 霞鹜文楷 LXGW WenKai instead of 思源宋体 — it carries a hand-written/calligraphic warmth closer to Baskerville's editorial personality.

## Iteration Guide

1. Any new content slide starts with a Shrikhand section header at `{typography.section-header}` (`--size-title`, 88px) in `{colors.dark}`, optionally preceded by a Space Grotesk red eyebrow label.
2. Any new numerical callout (cell figure, pillar number, inline stat, summary highlight) is Shrikhand in `{colors.red}` at the appropriate cell-number scale.
3. Any new body paragraph is Libre Baskerville weight 400 in `{colors.dark}` at line-height 1.5-1.75.
4. Any new editorial card uses the `{components.red-leftbar-card}` pattern (4px red left rule + 24px padding-left), holding a Shrikhand title + Libre Baskerville body + Space Grotesk red-bullet list.
5. Any new data-grid is a `{components.section-bordered-grid}` (3px ink outer border) of `{components.cell-bordered}` cells (1.5px ink inner borders). Each cell holds: Shrikhand red numeral + Space Grotesk uppercase label + Libre Baskerville body + optional Space Grotesk micro-context line at bottom.
6. Any new statement slide uses a full-bleed `{colors.red}` panel (`{components.red-panel}` on the section) with white Shrikhand display text carrying the stacked text-shadow, and white Libre Baskerville cite below.
7. Any new dense-data slide uses a full-bleed `{colors.dark}` panel (`{components.dark-panel}` on the section) with white text, red Space Grotesk labels, red leftbar rules on phase cards, and red round-bullet glyphs on lists.
8. Any new list uses red em-dash or red round-bullet glyphs at position absolute left — never default disc bullets.
9. Any new hero composition is the `{components.hero-title-stack}`: three lines, two rotated, one in red. Don't collapse to a single horizontal title.
10. If a surface feels too monotone, switch the surface ground (white → red / dark / off-white panel) — don't add a second accent color or a third typeface.

## Known Gaps

- **Shrikhand is a single-weight (400) display face** — there are no bolder or lighter weights available. Every Shrikhand element is the same weight; visual hierarchy comes from size, color, and rotation only.
- **Shrikhand, Libre Baskerville, and Space Grotesk are loaded from Google Fonts** via a single `<link>` request. There are no system fallbacks beyond `cursive` / `serif` / `sans-serif` — in environments where Google Fonts fail, the system collapses to generic system fonts and loses its identity entirely.
- **The stacked text-shadow is hardcoded for ink-on-red contexts.** Applying it to different color combinations (e.g., red text on a light ground) does not produce the same effect; the three-step shadow is specifically tuned for the red-panel surface.
- **Only the hero title stack's rotations are in the Theme CSS** (-4° on its second line, +2° on its third). Rotate stat-big (-6°) and close-big (-5°) in the slide's CSS.
- **The financial-grid and summary-highlights grid use overlapping borders** (3px outer + 1.5px inner that physically overlap by half-pixel due to box-sizing). Browser rendering of this overlap is generally clean but can produce subtle 1-pixel artifacts at certain zoom levels.
