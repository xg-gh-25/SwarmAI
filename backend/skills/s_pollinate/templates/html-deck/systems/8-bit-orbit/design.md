---
version: alpha
name: 8-Bit Orbit
register: playful
description: A retro-futuristic pixel-art presentation system that fuses 16-bit arcade nostalgia with editorial discipline. Display type runs in Tektur (a chunky geometric display face built on pixel-grid logic) paired with Chakra Petch for body and Space Mono for code-flavored labels and tabular data. The palette pivots on a deep cosmic navy (`#0F1B3D` / `#0A0E27`) lit by three saturated neons — cyan, hot pink, and a high-key yellow — with a soft lavender pastel for warm reprieves. Depth is built from stacked hard offset shadows in 4px increments (the pixel unit), CRT scanlines, a CRT vignette and an etched pixel grid. The effect sits between an arcade cabinet and a Tron-era boardroom — unmistakably digital, intentionally lo-fi, and engineered to feel as if it just booted up.

colors:
  dark-void: "#0A0E27"
  deep-navy: "#0F1B3D"
  neon-cyan: "#5EDCF4"
  neon-pink: "#F0A6CA"
  neon-yellow: "#F4D03F"
  soft-lavender: "#E2D5F2"
  white: "#FFFFFF"

shadows:
  pixel-stack-cyan-yellow: "4px 0 0 0 {colors.deep-navy}, 0 4px 0 0 {colors.deep-navy}, 4px 4px 0 0 {colors.deep-navy}, 8px 4px 0 0 {colors.neon-yellow}, 4px 8px 0 0 {colors.neon-yellow}, 8px 8px 0 0 {colors.neon-yellow}"
  pixel-stack-pink-cyan: "4px 0 0 0 {colors.deep-navy}, 0 4px 0 0 {colors.deep-navy}, 4px 4px 0 0 {colors.deep-navy}, 8px 4px 0 0 {colors.neon-cyan}, 4px 8px 0 0 {colors.neon-cyan}, 8px 8px 0 0 {colors.neon-cyan}"
  pixel-l-shape: "4px 0 0 0 {colors.deep-navy}, 0 4px 0 0 {colors.deep-navy}, 4px 4px 0 0 {colors.deep-navy}"
  pixel-text-shadow: "4px 4px 0 {colors.neon-yellow}, 8px 8px 0 {colors.deep-navy}"
  pixel-text-shadow-small: "3px 3px 0 {colors.deep-navy}"
  card-offset: "6px 6px 0 rgba(15, 27, 61, 0.15)"
  card-featured: "8px 8px 0 {colors.neon-yellow}"

typography:
  pixel-hero:
    fontFamily: "'Tektur', cursive"
    fontWeight: 900
    lineHeight: 1.05
    letterSpacing: 0.04em
  display:
    fontFamily: "'Tektur', cursive"
    fontWeight: 700
    lineHeight: 1.15
  headline:
    fontFamily: "'Tektur', cursive"
    fontWeight: 700
    lineHeight: 1.15
  subhead:
    fontFamily: "'Tektur', cursive"
    fontWeight: 700
    lineHeight: 1.15
  stat-number:
    fontFamily: "'Tektur', cursive"
    fontWeight: 900
    lineHeight: 1
  body:
    fontFamily: "'Chakra Petch', sans-serif"
    fontWeight: 400
    lineHeight: 1.7
  hero-tagline:
    fontFamily: "'Chakra Petch', sans-serif"
    fontWeight: 400
    lineHeight: 1.8
  quote-body:
    fontFamily: "'Chakra Petch', sans-serif"
    fontWeight: 500
    lineHeight: 1.8
  label-pill:
    fontFamily: "'Space Mono', monospace"
    fontWeight: 700
    lineHeight: 1
    letterSpacing: 0.2em
    textTransform: uppercase
  label-eyebrow:
    fontFamily: "'Space Mono', monospace"
    fontWeight: 400
    lineHeight: 1
    letterSpacing: 0.3em
    textTransform: uppercase
  badge:
    fontFamily: "'Space Mono', monospace"
    fontWeight: 400
    lineHeight: 1
    letterSpacing: 0.1em
    textTransform: uppercase
  chart-value:
    fontFamily: "'Space Mono', monospace"
    fontWeight: 700
    lineHeight: 1
  chart-label:
    fontFamily: "'Space Mono', monospace"
    fontWeight: 400
    lineHeight: 1
    letterSpacing: 0.05em
  date-chip:
    fontFamily: "'Space Mono', monospace"
    fontWeight: 400
    lineHeight: 1
  counter:
    fontFamily: "'Space Mono', monospace"
    fontWeight: 400
    lineHeight: 1
    letterSpacing: 0.15em

spacing:
  pixel-unit: 4px
  pad-card-lg: "32px 40px"
  pad-card-md: "28px"
  pad-card-sm: "16px 20px"
  gap-grid-lg: 32px
  gap-grid-md: 24px
  gap-grid-sm: 16px
  content-max-width: 1200px


components:
  label-pill:
    background: "{colors.deep-navy}"
    color: "{colors.neon-yellow}"
    padding: "8px 20px"
    fontWeight: 700
    letterSpacing: 0.2em
    textTransform: uppercase
    fontFamily: "'Space Mono', monospace"
    description: "Universal section tag. Default fill is deep-navy with neon-yellow text. Variant fills swap text color so the pill stays legible (e.g., navy bg with cyan text, navy bg with pink text)."
  pixel-corner-bracket:
    width: 24px
    height: 24px
    borderWidth: 4px
    description: "Two L-shapes (top-left + bottom-right) drawn in neon-cyan inside the corners of a card or region, in place of its full outline."
  timeline-node:
    width: 24px
    height: 24px
    background: "{colors.neon-cyan}"
    border: "4px solid {colors.deep-navy}"
    description: "Square pixel node on timeline rails. Active state swaps fill to neon-yellow."
  timeline-rail:
    width: 4px
    background: "repeating-linear-gradient(to bottom, {colors.deep-navy} 0px, {colors.deep-navy} 16px, transparent 16px, transparent 24px)"
    description: "Dashed pixel rail running between timeline nodes."
  hero-badge:
    border: "2px solid {colors.neon-yellow}"
    color: "{colors.neon-yellow}"
    padding: "8px 16px"
    fontFamily: "'Space Mono', monospace"
    letterSpacing: 0.1em
    textTransform: uppercase
    description: "Outline-only chip used in clusters under hero headlines."
  bg-grid:
    backgroundColor: "{colors.dark-void}"
    backgroundImage: "linear-gradient(rgba(94, 220, 244, 0.07) 1px, transparent 1px), linear-gradient(90deg, rgba(94, 220, 244, 0.07) 1px, transparent 1px)"
    backgroundSize: "40px 40px"
    description: "40px cyan-on-navy grid wallpaper for dark surfaces, set as a class on the slide's section."
  scanlines:
    background: "repeating-linear-gradient(0deg, transparent 0px, transparent 2px, rgba(10, 14, 39, 0.04) 2px, rgba(10, 14, 39, 0.04) 4px)"
    mixBlendMode: multiply
    description: "Horizontal CRT scanline overlay drawn by the section's ::before at z-index 50, set as a class on the slide's section."
  crt-glow:
    background: "radial-gradient(ellipse at center, transparent 50%, rgba(10, 14, 39, 0.25) 100%)"
    description: "Radial vignette that darkens the corners to mimic a CRT bulge. Applied to dark-surface slides via ::after at z-index 51."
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
/* 8-Bit Orbit: Theme CSS for the 1920x1080 deck stage. Paste it whole into src/shared.css
   after shared/viewport-base.css (shared/html-template.md). */
:root {
    /* palette */
    --c-dark-void: #0A0E27;
    --c-deep-navy: #0F1B3D;
    --c-neon-cyan: #5EDCF4;
    --c-neon-pink: #F0A6CA;
    --c-neon-yellow: #F4D03F;
    --c-soft-lavender: #E2D5F2;
    --c-white: #FFFFFF;
    /* roles read by viewport-base.css */
    --stage-bg: var(--c-dark-void);
    --slide-bg: var(--c-dark-void);
    --ink: var(--c-soft-lavender);
    --ink-muted: rgba(226, 213, 242, 0.68);
    --accent: var(--c-neon-cyan);
    --rule: rgba(94, 220, 244, 0.30);
    /* fonts: Latin first, then Simplified Chinese, then generic */
    --font-display: 'Tektur', 'Noto Sans SC', sans-serif;
    --font-body: 'Chakra Petch', 'Noto Sans SC', sans-serif;
    --font-label: 'Space Mono', 'Noto Sans SC', monospace;
    /* type scale, stage px */
    --size-display: 128px;
    --size-title: 72px;
    --size-subtitle: 40px;
    --size-body: 30px;
    --size-label: 22px;
    --size-caption: 22px;
    --weight-display: 900;
    --weight-title: 700;
    --weight-body: 400;
    --leading-display: 1.05;
    --leading-title: 1.15;
    --leading-body: 1.7;
    --tracking-display: 0.04em;
    --tracking-title: 0;
    --label-transform: uppercase;
    --label-tracking: 0.2em;
}
deck-stage h1 { color: var(--c-neon-cyan); text-shadow: 0 0 24px rgba(94, 220, 244, 0.45); }
deck-stage .eyebrow { color: var(--c-neon-pink); }
deck-stage .card { background-color: var(--c-deep-navy); border: 2px solid var(--c-neon-cyan); border-radius: 4px; padding: 32px; }
deck-stage [data-slide-counter] { color: var(--c-neon-yellow); }
/* on the <section> of a dark slide: class="crt-glow" (the CRT vignette over the whole slide) */
deck-stage > section.crt-glow::after { content: ""; position: absolute; inset: 0; pointer-events: none; z-index: 51; background-image: radial-gradient(ellipse at center, transparent 50%, rgba(10, 14, 39, 0.25) 100%); }
deck-stage .label-pill { display: inline-block; width: fit-content; padding: 8px 20px; background-color: var(--c-deep-navy); color: var(--c-neon-yellow); font-family: var(--font-label); font-size: var(--size-label); font-weight: 700; line-height: 1.2; letter-spacing: var(--label-tracking); text-transform: var(--label-transform); }
deck-stage .timeline-rail { flex: none; align-self: stretch; width: 4px; background-image: repeating-linear-gradient(to bottom, var(--c-deep-navy) 0px, var(--c-deep-navy) 16px, transparent 16px, transparent 24px); }
/* on the <section>: class="bg-grid" (the 40px etched cyan grid) and class="scanlines" (the CRT scanline overlay) */
deck-stage > section.bg-grid { background-image: linear-gradient(rgba(94, 220, 244, 0.07) 1px, transparent 1px), linear-gradient(90deg, rgba(94, 220, 244, 0.07) 1px, transparent 1px); background-size: 40px 40px; }
deck-stage > section.scanlines::before { content: ""; position: absolute; inset: 0; pointer-events: none; z-index: 50; background-image: repeating-linear-gradient(0deg, transparent 0px, transparent 2px, rgba(10, 14, 39, 0.04) 2px, rgba(10, 14, 39, 0.04) 4px); mix-blend-mode: multiply; }
/* two L-shaped brackets (top-left + bottom-right) in place of a card's full outline */
deck-stage .pixel-corner-bracket { border-color: transparent; background-image: linear-gradient(var(--c-neon-cyan), var(--c-neon-cyan)), linear-gradient(var(--c-neon-cyan), var(--c-neon-cyan)), linear-gradient(var(--c-neon-cyan), var(--c-neon-cyan)), linear-gradient(var(--c-neon-cyan), var(--c-neon-cyan)); background-size: 24px 4px, 4px 24px, 24px 4px, 4px 24px; background-position: left top, left top, right bottom, right bottom; background-repeat: no-repeat; }
deck-stage .hero-badge { display: inline-block; width: fit-content; padding: 8px 16px; border: 2px solid var(--c-neon-yellow); color: var(--c-neon-yellow); font-family: var(--font-label); font-size: var(--size-label); line-height: 1.2; letter-spacing: 0.1em; text-transform: var(--label-transform); }
deck-stage .timeline-node { flex: none; width: 24px; height: 24px; background-color: var(--c-neon-cyan); border: 4px solid var(--c-deep-navy); }
/* stat numerals: the small hard navy text shadow */
deck-stage :is(.big-number, .card-figure) { text-shadow: 3px 3px 0 var(--c-deep-navy); }
```


## Overview

8-Bit Orbit is a **retro-futuristic pixel-art presentation system**. Its foundational premise is the **4-pixel unit**: every shadow offset, every border, every corner bracket, every label height resolves to a multiple of 4px. Layouts feel as if they were rasterized on an old CRT and dragged into HTML — and atmospheric overlays (the etched grid, scanlines, the CRT vignette glow) reinforce the illusion on every surface.

The type stack is three faces working in concert. **Tektur** is the display face — a chunky, geometric, semi-pixelated grotesque that carries headlines, hero text, stat numerals, and any text that needs to feel like it was drawn on the pixel grid. **Chakra Petch** is the body face — a humanist sans with subtle geometric cuts that reads cleanly at small sizes and avoids fighting Tektur for attention. **Space Mono** is the system face — used exclusively for labels, captions, badges, chart values, dates, and counters. The mono treatment + wide tracking on these elements makes them feel like HUD readouts, not editorial captions.

The palette is built around **deep navy as ground** (`{colors.dark-void}` and `{colors.deep-navy}`) lit by **three saturated neons** — cyan, hot pink, yellow — plus a soft lavender pastel. Surfaces alternate: a dark navy surface (cyan grid wallpaper, white text, neon accents glowing in front) followed by a colored surface (pink, cyan, or lavender ground with navy text and navy grid lines etched at low opacity). The neons never appear as body text — they are reserved for headlines, stat numerals, accent rules, and label fills. The result is high contrast without being harsh: the neons feel illuminated rather than printed.

Depth is the system's signature trick: **stacked hard offset shadows in the pixel unit**. The flagship pattern is a six-piece shadow cascade — three navy offsets stepping down-right at 4px, then three colored halo offsets stepping further at 8px. Hero text gets a two-layer text shadow (yellow at +4/+4, navy at +8/+8). Cards get either a soft navy offset shadow or an 8px yellow box shadow on the featured tier. Every shadow is hard-edged, zero blur, locked to the 4px grid. Atmospheric depth comes from the always-on **etched grid + scanlines + CRT glow** overlay trio that subtly modulates every surface.

**Density philosophy: moderately dense, atmospherically loaded.** The system reads as broken when surfaces are clean and unaccompanied — without scanlines, vignette, or a colored grid behind, the type loses its arcade context and starts to look like generic web typography. Always layer the atmosphere. Within content regions, however, breathing room matters: cards are widely spaced (the `--gap`, 32px), cards get a 32px internal padding, and hero text is allowed to dominate. A typical slide carries one display moment + a small constellation of supporting elements (badges, labels, a chart, or a small grid), all sitting on a fully decorated atmospheric background.

**Key Characteristics:**
- Three-font stack: Tektur (display), Chakra Petch (body), Space Mono (HUD/labels) — never substitute, never mix outside their roles.
- Navy ground (`{colors.dark-void}` / `{colors.deep-navy}`) alternates with colored-grid surfaces (pink, cyan, lavender) — both carry the 40px etched grid.
- Three neons (cyan, pink, yellow) reserved for display, stats, rules, and label fills — never for body text.
- All measurements snap to the 4px pixel unit: borders 2-4px, shadow offsets 4px / 8px, corner brackets 24×24 with 4px stroke.
- Stacked hard offset shadows are the system's depth language — never blurred, never colored on text shadows except in the yellow→navy cascade.
- Every slide carries the `bg-grid` + `scanlines` classes on its section, and a dark slide adds `crt-glow` (the overlays sit at z-index 50-51).
- L-shaped corner brackets (`{components.pixel-corner-bracket}`) replace rounded corners and frame regions and cards.
- A monospace label pill (`{components.label-pill}`) sits as the universal eyebrow on every region — navy fill, neon text, 0.2em tracking, uppercase.

## Colors

### Palette

- **Dark Void** (`{colors.dark-void}` — `#0A0E27`): The deepest ground, used on `<body>` and as the base for dark-grid surfaces. Reads as black-with-blue-bias under the CRT vignette.
- **Deep Navy** (`{colors.deep-navy}` — `#0F1B3D`): The structural color — all shadow stacks, label fills, dark cards, text on neon surfaces, and chart bar text. Slightly warmer than the void; the two read as ground and figure when stacked.
- **Neon Cyan** (`{colors.neon-cyan}` — `#5EDCF4`): The system's primary glow. Used for headlines on dark surfaces, stat numerals, primary chart bars, timeline nodes, corner brackets, and grid lines on dark surfaces (at 7% opacity).
- **Neon Pink** (`{colors.neon-pink}` — `#F0A6CA`): The warm accent. Used as a colored surface ground (40px navy-on-pink grid), secondary chart bars, mouth detail in pixel avatars, and tertiary corner brackets.
- **Neon Yellow** (`{colors.neon-yellow}` — `#F4D03F`): The high-key alert color. Used in the stacked shadow halos, as the active timeline-node fill, on hero badges, in label-pill text, on the slide counter, and as Tektur text-shadow layer 1.
- **Soft Lavender** (`{colors.soft-lavender}` — `#E2D5F2`): The calm pastel surface — used as ground for slides that need a softer reprieve from the neon-on-navy intensity. Carries the same etched-navy grid wallpaper as the other colored surfaces.
- **White** (`{colors.white}` — `#FFFFFF`): Text color on dark/neon surfaces only. Never used as a slide background.

### Defaults

- **Default surface background**: `{colors.dark-void}` with the 40px cyan grid (`{components.bg-grid}`). Always apply scanlines + crt-glow on top.
- **Default headline color on dark surfaces**: `{colors.neon-cyan}`; the Theme CSS gives every `h1` a soft cyan glow, and a hero title may take the `{shadows.pixel-text-shadow}` cascade in the slide's CSS.
- **Default headline color on colored grids (pink/cyan/lavender)**: `{colors.deep-navy}` — neon text becomes illegible on neon grounds.
- **Default body text color on dark surfaces**: `rgba(255, 255, 255, 0.7)` — softened white, not pure white.
- **Default body text color on colored grids**: `rgba(15, 27, 61, 0.75)` — softened navy.
- **Default label-pill fill**: `{colors.deep-navy}` with `{colors.neon-yellow}` text. On colored grids the text can swap to cyan or pink as long as contrast against navy holds.
- **Default accent color for callouts and stat numerals**: `{colors.neon-cyan}`.
- **Default chart palette order**: cyan → pink → yellow (in that order across series).
- **Default corner bracket color**: `{colors.neon-cyan}`. Yellow and pink variants exist for thematic accents.

When a slide needs to feel softer or warmer, switch the colored grid from cyan-on-navy (default) to navy-on-pink, navy-on-cyan, or navy-on-lavender — the structural relationship inverts (grid lines become navy at low opacity) but the typographic rules stay the same.

## Typography

### Font Family
The system runs three faces, each locked to its role.

**Tektur** is the display face — a wide-bodied, semi-geometric grotesque with subtle pixel-grid cuts. Used for every hero title, headline, stat numeral, quote mark, and large numeral. Tektur's chunky personality is what makes the system feel arcade-native; replacing it with Inter or Space Grotesk breaks the entire aesthetic.

**Chakra Petch** is the body face — a humanist sans with mild geometric/squared character that reads cleanly at `--size-body` (30px) and has enough personality to sit next to Tektur without disappearing. Used for paragraphs, hero taglines, quote bodies, and any longer-form prose.

**Space Mono** is the HUD face — a monospace used exclusively for labels, badges, chart values/axes, page counters, date chips, and any element that should feel like a system readout. The mono + wide-tracked uppercase combination is the system's "interface" voice.

Never use Tektur for body, never use Chakra Petch for chrome/HUD, never use Space Mono for headlines. The three-role separation is the typographic structure.

### Typography Scale

| Token | Size (stage) | Family | Weight | Use |
|---|---|---|---|---|
| `{typography.pixel-hero}` | `--size-display` (128px) | Tektur | 900 | Hero or cover display title (`h1`) |
| `{typography.display}` | `--size-display` (128px) | Tektur | 700 | Section opener (`h1`) |
| `{typography.headline}` | `--size-title` (72px) | Tektur | 700 | Content slide headline (`h2`) |
| `{typography.subhead}` | `--size-subtitle` (40px) | Tektur | 700 | Region-level subheading or card title (`h3`) |
| `{typography.stat-number}` | `.card-figure` at `--size-title` (72px); the metric `.big-number` at 1.6 x `--size-display` | Tektur | 900 | Stat numeral — carries the small navy text shadow |
| `{typography.body}` | `--size-body` (30px) | Chakra Petch | 400 | Paragraph body |
| `{typography.hero-tagline}` | `.lead` at `--size-subtitle` (40px) | Chakra Petch | 400 | Hero subtitle / lede paragraph below a pixel-hero |
| `{typography.quote-body}` | the quote layout's blockquote, 1.45 x `--size-subtitle` | Chakra Petch | 500 | Quote text |
| `{typography.label-pill}` | `--size-label` (22px) | Space Mono | 700 | Text inside the navy label pill |
| `{typography.label-eyebrow}` | `--size-label` (22px) | Space Mono | 400 | Standalone uppercase eyebrow above a headline |
| `{typography.badge}` | `--size-label` (22px) | Space Mono | 400 | Outline-only hero badge text |
| `{typography.chart-value}` | `--size-label` (22px) | Space Mono | 700 | Chart bar value numerals |
| `{typography.chart-label}` | `--size-caption` (22px) | Space Mono | 400 | Chart axis or category labels |
| `{typography.date-chip}` | `--size-caption` (22px) | Space Mono | 400 | Date marker on timeline events |
| `{typography.counter}` | `--size-caption` (22px) | Space Mono | 400 | Slide counter (`<span data-slide-counter><span data-slide-number="2"></span> / <span data-slide-total="2"></span></span>`) |

### Defaults

- **Default size for a hero or cover title**: `{typography.pixel-hero}` at `--size-display` (128px) — Tektur weight 900.
- **Default size for a primary section headline**: `{typography.headline}` at `--size-title` (72px) — Tektur weight 700.
- **Default size for paragraph body**: `{typography.body}` at `--size-body` (30px) — Chakra Petch weight 400.
- **Default size for a stat numeral**: `.card-figure` at `--size-title` (72px) or the metric `.big-number` — Tektur weight 900, with the 3px navy text shadow the Theme CSS gives both.
- **Default size for an eyebrow label**: `--size-label` (22px), housed in the navy `{components.label-pill}` — or as a standalone `.eyebrow` (neon pink in the Theme CSS).
- **Default tracking for any Space Mono label**: 0.1em (badges) to 0.3em (eyebrow labels). Mono without wide tracking reads as code, not HUD.
- **Default body weight**: 400 for Chakra Petch, 500 for quote bodies.
- **Default display weight**: 700 for headlines, 900 for hero scale and stat numerals.

When unsure which display token to reach for, default to `{typography.headline}` — it's the section-level workhorse. Reserve `{typography.pixel-hero}` for cover and CTA moments only.

### Signature Treatments

These treatments are **non-optional whenever the corresponding element type is used**:

- **A pixel-hero title takes the stacked text-shadow.** The Theme CSS gives every `h1` a soft cyan glow; for the full arcade cascade, set `4px 4px 0 {colors.neon-yellow}, 8px 8px 0 {colors.deep-navy}` on the cover title in the slide's CSS.
- **Every stat numeral carries the small text-shadow.** The Theme CSS sets `3px 3px 0 {colors.deep-navy}` on `.card-figure` and `.big-number`. Stat numerals on dark surfaces need this shadow to feel illuminated; without it they read flat.
- **Every Space Mono element is uppercase with wide tracking** — minimum 0.05em for chart labels, 0.08–0.2em for pills and badges, 0.3em for standalone eyebrow labels. Sentence-case mono does not exist in this system.
- **Every Tektur display element keeps its native letter-spacing or slight positive (+0.04em on hero scale).** Tektur is wide-bodied by design — adding negative tracking compresses it into something that no longer reads as the same face.
- **Every Chakra Petch body block uses line-height ≥ 1.6.** The face is dense; tighter line-height on body bleeds into unreadable.
- **Every label pill uses Space Mono at `--size-label` (22px) with 0.2em letter-spacing**, as the Theme CSS `.label-pill` sets it. No exceptions — the pill is the system's most recognizable small chrome and any deviation in size or tracking breaks it.
- **Every chart bar value / axis label uses Space Mono.** Numerical chrome is mono, never Tektur or Chakra Petch.

### Typography Principles

The voice contrast is **chunky display ↔ humanist body ↔ wide-tracked mono chrome**. Switching any of the three roles to a different face flattens the system into a generic dark-mode aesthetic. Italic is never used in display or body — the only italic that appears anywhere is implicit in the slight tilt on pixel-art decorative elements.

Tektur should always feel **planted** — left-aligned, generous line-height, never centered for body-length runs (centering is permitted on hero and CTA titles only). Chakra Petch should always feel **calm** — left-aligned by default, no all-caps treatment, no letter-spacing.

## Layout

### Canvas System
Each slide is the 1920×1080 stage. The base pads it at `--pad-y` (96px) and `--pad-x` (120px) and spaces its blocks by `--gap` (32px). The deck stage scales, navigates and prints the slides; draw none of this.

### Pixel Unit
Every measurement in the system snaps to a **4px grid**. Border widths are 2px or 4px. Shadow offsets are 4px or 8px. Corner brackets are 24×24 with 4px stroke. The background grid is 40px (10 × pixel-unit). Card padding is 32px in the Theme CSS; other paddings resolve to multiples of 8. This discipline is what makes the system feel rasterized rather than vector.

### Slide Counter
Where a slide shows its number, write the `<span data-slide-counter><span data-slide-number="2"></span> / <span data-slide-total="2"></span></span>` marker in the slide's `.slide-foot`; the Theme CSS sets it in Space Mono neon yellow at `--size-caption` (22px).

### Atmospheric Overlay Stack
Every slide carries (in z-order), as classes on its `<section>`:
1. Surface background — `{components.bg-grid}` (the 40px cyan-on-navy grid), or a colored grid variant written in the slide's CSS.
2. `{components.scanlines}` at z-index 50, multiply blend mode.
3. `{components.crt-glow}`, the CRT vignette at z-index 51 (dark surfaces only).

This overlay stack is the system's identity. A slide rendered without it looks like a wireframe.

## Depth and Elevation

### Stacked Hard Offset Shadow (Signature)
The system uses **stacked, multi-step hard offset shadows** in the 4px pixel unit. Every shadow value is composed in one of three patterns:

- **Three-step navy L-shape** (`{shadows.pixel-l-shape}`) — three offsets at `4px 0`, `0 4px`, `4px 4px` in deep-navy, zero blur. Used on chart bars and small elevated chrome to suggest a single-layer drop.
- **Six-step button cascade** (`{shadows.pixel-stack-cyan-yellow}` / `{shadows.pixel-stack-pink-cyan}`) — three navy offsets at 4px stepping then three colored halo offsets at 8px stepping behind. Creates a two-layer pixel-bevel effect. Reserve it for the one call to action of a closing slide.
- **Two-layer text-shadow** (`{shadows.pixel-text-shadow}` / `{shadows.pixel-text-shadow-small}`) — yellow layer at +4/+4 then navy layer at +8/+8 (or just navy at +3/+3 for stat-scale numerals). Used on Tektur hero titles and stat numerals.

All shadows are zero-blur, hard-edged, locked to the pixel unit. A blurred drop shadow does not exist anywhere in the system.

### Card Shadows
Two simpler patterns serve cards:
- `{shadows.card-offset}` — a soft navy offset for non-featured tier cards on light surfaces.
- `{shadows.card-featured}` = `8px 8px 0 {colors.neon-yellow}` — neon-yellow offset for featured tier cards, paired with a `-12px` translateY lift.

### Corner Brackets as Depth
The L-shaped corner brackets (`{components.pixel-corner-bracket}`) replace traditional border treatments on regions and cards. Two brackets at opposite corners imply a frame without enclosing it — the eye fills in the missing edges. Add the class to a `.card` (`class="card pixel-corner-bracket"`): the Theme CSS clears the card's outline and draws the two 24px brackets with a 4px stroke inside its top-left and bottom-right corners.

### Atmospheric Depth
The grid + scanline + CRT-vignette stack provides ambient depth on every surface without requiring shadow on individual elements. None of these are decorative add-ons — they are core to the depth perception of the system.

## Shapes and Treatment

### Border Radius
Effectively zero: the Theme CSS gives `.card` a 4px radius and nothing else is rounded. Rounded buttons, rounded cards, or rounded pill chips break the pixel-art aesthetic immediately.

The pixel-face avatar zone uses square eyes and a rectangular mouth — anatomy rendered in pixels, not curves.

### Border Weights
- **2px solid** — used on card outlines, hero badges, chart bars (inline edges).
- **3px stroke** — used for chart axes inside SVG charts (deep-navy).
- **4px solid** — used on corner brackets, timeline node borders, and the inner pixel-bevel of the stacked shadows.

Borders are always solid, always navy or neon, never dashed except for the timeline rail (`{components.timeline-rail}`) which is intentionally rendered as a 16px-on, 8px-off repeating linear gradient to mimic a pixel-dashed line.

### Decorative Element Types

**Pixel corner bracket** — Two outward L-shapes (top-left + bottom-right) bracketing a region. 24×24 with 4px stroke. Default color is cyan; yellow and pink variants exist. The bracket pattern is the system's most distinctive non-typographic mark.

**Label pill** — Navy rectangle with neon-yellow Space Mono text at `--size-label` (22px) / 0.2em. The universal section eyebrow. Variants flip the text color to cyan or pink while keeping the navy fill.

**Hero badge** — Outline-only 2px yellow border with yellow Space Mono text. Appears in clusters under hero titles as feature tags.

**Stat card** — A `.card` with `pixel-corner-bracket`, holding a `.card-figure` stat numeral (cyan, with the small navy text shadow) over a Space Mono pink `.label`.

**Timeline node** — 24×24 cyan square with a 4px navy border, positioned on the dashed navy `{components.timeline-rail}`. Active state swaps fill to yellow.

**Pixel face** — A 120×120 grouping of square "facial features" (cyan eyes, pink mouth) rendered as absolutely positioned divs inside a navy avatar zone. Functions as both a friendly mascot and a system-signature decorative module.

**Tier card** — White rectangle with the soft navy offset shadow. Featured tier swaps fill to deep-navy and shadow to 8px yellow, with a `-12px` translateY lift. Tier features use a `+` ::before glyph in cyan instead of standard bullets.

**Pixel landscape** — A row of variable-height navy mountains at the bottom of CTA-class surfaces, opacity 0.3. Pure decoration suggesting an arcade horizon.

## Do's and Don'ts

### Do

- Apply the grid + scanlines + CRT-vignette overlay stack (`bg-grid`, `scanlines`, `crt-glow` on the section) to every slide. The atmosphere is the design system; surfaces without it look like wireframes.
- Use `{colors.neon-cyan}` as the default headline color on dark surfaces and `{colors.deep-navy}` as the default headline color on colored grids (pink/cyan/lavender).
- Give a hero title the `{shadows.pixel-text-shadow}` cascade; stat numerals carry `{shadows.pixel-text-shadow-small}` from the Theme CSS. Tektur display type without its text-shadow reads flat.
- Snap every measurement to the 4px pixel unit — border widths, shadow offsets, padding, corner-bracket dimensions. Off-grid values break the rasterized feel.
- Use Tektur for display, Chakra Petch for body, Space Mono for chrome — exclusively. Cross-mixing the three voices flattens the system.
- Wrap eyebrows in the `{components.label-pill}` (navy bg, yellow Space Mono text, 0.2em tracking, uppercase) as the universal section tag.
- Pair the navy ground with at least one neon glow per region — text, chart bar, corner bracket, or shadow halo. Pure navy without a neon accent reads as dead screen.
- Render charts with cyan → pink → yellow series order and Space Mono numerals/labels. The neon trio is the chart palette.
- Bracket cards with the L-shaped corner brackets at opposite corners instead of fully outlining them. The implied frame is the system's signature card treatment.

### Don't

- Don't substitute fonts. Tektur, Chakra Petch, and Space Mono are the three voices — replacing any of them with Inter, Roboto, or Space Grotesk collapses the system.
- Don't round any corner. The pixel aesthetic depends on square edges. Border-radius is reserved for SVG donut chart geometry only.
- Don't blur any shadow. Every shadow is hard-edged at zero blur. `0 4px 12px rgba(0,0,0,0.1)` does not exist here.
- Don't place neon text on neon surfaces. Cyan headlines on the pink grid become illegible — switch to deep-navy on colored grounds.
- Don't use Tektur in sentence-case body runs or Chakra Petch in chrome/labels. Each face has a single role.
- Don't introduce a fourth neon. The palette is cyan + pink + yellow + lavender pastel. Adding green or orange breaks the curated neon trio.
- Don't omit the atmospheric overlay stack on any slide, even chart-heavy or table-heavy slides. The overlays are non-negotiable.
- Don't use uppercase Chakra Petch body text. Body always sentence-case; uppercase is reserved for Space Mono and Tektur display.
- Don't drop the navy label pill in favor of a plain text eyebrow. The pill is the most recognizable small chrome in the system.
- Don't shadow text or chrome with off-axis offsets. Every shadow steps down-right in 4px increments — left or upward offsets do not exist.

## Responsive Behavior

The deck stage scales, navigates and prints the slides; draw none of this. The 4px pixel unit, the 40px grid, the 4px scanline stripe and the 24px corner brackets are stage pixels and scale with the stage as a whole.

## CJK & International Content

When using this template for Chinese (or other CJK) content, swap the Latin typeface stack for an equivalent Chinese pairing and apply universal CJK adjustments. All recommended Chinese fonts load via CDN — no install required.

### Recommended Chinese Pairing

| Role | Latin (default) | Chinese counterpart |
|---|---|---|
| Display / hero / stat numerals | Tektur 700–900 | 思源黑体 Noto Sans SC 900 |
| Body / hero tagline / quote body | Chakra Petch 400–500 | 思源黑体 Noto Sans SC 400 |
| HUD labels / badges / chart values / counter | Space Mono 400–700 (uppercase + wide tracking) | 思源黑体 Noto Sans SC 500 (no transform, no tracking) — see Known CJK Gap below |

### Mixed-Content Strategy

**Strategy A** — single CJK family with built-in Latin glyph coverage. Set every text element to `font-family: 'Noto Sans SC', sans-serif`. 思源黑体 ships Latin glyphs that read cleanly alongside Chinese characters, so a sentence like `使用 Tektur 字体` renders in one consistent face rather than font-switching mid-word. This system normally runs three faces (display / body / HUD); collapsing to one CJK face is the right tradeoff because none of the three Latin faces have credible Chinese counterparts, and visual hierarchy still works through weight (900 / 700 / 500 / 400) plus the system's signature shadow stacks.

### Loading

The font links of this system. Copy them into the deck's `<head>` unchanged
(`shared/html-template.md`); the renderer caches and inlines them. They load every Latin and
Simplified Chinese family the Theme CSS names.

```html
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link href="https://fonts.googleapis.com/css2?family=Noto+Sans+SC:wght@400;500;700;900&family=Tektur:wght@400;700;900&family=Chakra+Petch:wght@400;500;700&family=Space+Mono:wght@400;700&display=swap" rel="stylesheet">
```

### Universal CJK Adjustments

- **Line-height**: increase by ~15–25% from the Latin spec. Body 1.75–1.85 (up from 1.7–1.8), display 1.15–1.25 (up from 1.05–1.15). CJK characters are square and visually full — they crowd vertically more than Latin.
- **Letter-spacing**: set to 0 on every CJK run. The template's positive tracking on Tektur display (+0.04em) and 0.1–0.3em mono tracking on Space Mono labels looks broken on square CJK glyphs — they're already evenly spaced by design.
- **Text transform**: don't apply `uppercase` to Chinese text — CJK has no case. Every Space Mono label in this system uses `text-transform: uppercase`; remove it for CJK runs.
- **Punctuation**: use full-width Chinese punctuation （，。：；！？「」（））.
- **No period on display headlines**: Chinese typography convention omits trailing 。 on display-scale headlines.
- **Space between CJK and Latin (盘古之白)**: insert an ASCII space between every Chinese character and adjacent Latin character or digit. Write `8 位赛博 / 1989 模式` not `8位赛博/1989模式`.
- **One font per sentence**: 思源黑体 covers both CJK and Latin glyphs in a unified style — let it handle mixed sentences. Don't let the browser fall back to Tektur or Space Mono mid-sentence for ASCII characters.

### Aesthetic Notes for This System

The system's identity rests on three voices — Tektur (chunky arcade display), Chakra Petch (humanist body), Space Mono (HUD readouts) — and a CJK build cannot preserve that three-face contrast. Compensate by leaning harder on the **non-typographic** signature elements: the stacked text-shadow (yellow at +4/+4, navy at +8/+8) still works on 思源黑体 900 headlines and is what carries the arcade voice when the face itself is generic. Keep all atmospheric overlays (scanlines, CRT vignette, grid wallpaper) — they do more identity work in a CJK build than in the Latin original.

The system's Space Mono label-pill (navy fill, neon-yellow text, 0.2em tracking, uppercase) is the most recognizable small chrome and translates poorly: CJK characters won't accept the wide tracking or uppercase transform. Render Chinese label-pills with 思源黑体 weight 500 at 0 tracking, no transform, at the same `--size-label` (22px). The colored pill background and corner-bracket framing carry the recognition load.

### Known CJK Gap

- **No CDN-loadable Chinese pixel font.** The system's arcade aesthetic depends on Tektur's semi-pixel grotesque character — there is no equivalent Chinese face on Google Fonts or major CDNs that reads as "pixel-art" while remaining legible. 思源黑体 at weight 900 gives heft but loses the pixel-grid signal entirely. The atmospheric overlays (scanlines, vignette, grid) and pixel-bevel shadow stacks must carry the arcade voice on their own.
- **No CDN Chinese monospace face for HUD labels.** Space Mono's "system readout" voice depends on monospaced rhythm + uppercase + 0.1–0.3em tracking — none of which transfer to CJK. The label-pill loses its mono character; lean on the navy fill + neon text + corner-bracket framing to keep chrome recognizable.

## Iteration Guide

1. Any new slide gets the atmospheric overlays as classes on its section: `bg-grid` (the 40px etched grid) and `scanlines`, plus `crt-glow` on dark surfaces. Don't skip the overlays.
2. Any new display element uses Tektur. Any new body element uses Chakra Petch. Any new label, badge, counter, or chart value uses Space Mono. Never cross the role boundaries.
3. Any new headline gets `{colors.neon-cyan}` on dark surfaces or `{colors.deep-navy}` on colored grids — both with the appropriate Tektur weight and (for hero scale) the stacked text-shadow.
4. Any new eyebrow uses the `{components.label-pill}` — navy fill, neon-yellow Space Mono text at `--size-label` (22px) / 0.2em / uppercase. Don't substitute a plain h-tag.
5. Any new card or region gets the L-shaped corner brackets (`{components.pixel-corner-bracket}`) at opposite corners (top-left + bottom-right) instead of a full outline. The implied frame is the system's signature.
6. Any new measurement snaps to the 4px pixel unit. Borders 2-4px, shadow offsets 4px / 8px, corner brackets 24px, grid 40px. Off-grid values feel wrong.
7. Any new shadow is hard-edged at zero blur. For a call to action use the six-step cascade; for cards use the soft navy offset or the 8px yellow one; for text use the two-layer cascade.
8. Any new chart cycles cyan → pink → yellow in series order. Numerical labels and axis labels are always Space Mono.
9. If a surface needs to feel warmer or softer, switch to the pink, cyan, or lavender etched grid variant — but keep all typographic rules intact (navy headlines, softened-navy body).
10. Atmospheric overlays (grid, scanlines, vignette) are not animated and stay on always.

## Known Gaps

- **Tektur, Chakra Petch, and Space Mono are Google Fonts** loaded via a preconnect + `<link>`. The renderer caches and inlines them; where they fail to load, the aesthetic collapses to the generic `sans-serif` / `monospace` fallbacks and loses its character.
- **Charts are drawn by hand**: bar lengths and stat values are written into each slide's HTML and CSS. There is no data-binding layer.
- **The CRT vignette glow uses a fixed dark-navy radial gradient.** Adjusting it requires editing the CSS gradient stops; there is no tokenized vignette intensity.
- **The slide counter is the `<span data-slide-counter><span data-slide-number="2"></span> / <span data-slide-total="2"></span></span>` marker.** The deck runtime writes the number and the total; give the marker a fixed width (`min-width` in `ch`) so a two-digit count does not shift the layout.
- **The pixel-corner-bracket is fixed at 24×24 with a 4px stroke** whatever the size of the card it frames; on a very small card the brackets may feel proportionally heavy.
