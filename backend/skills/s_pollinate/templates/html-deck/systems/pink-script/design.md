---
version: alpha
name: Pink Script (After Hours)
register: editorial
description: A nocturnal couture editorial system rendered in hot fuchsia ink on dim warm-black paper, with a soft film-grain overlay and a hairline interior frame. DM Serif Display carries every script and editorial moment, the hero script at 280px; Inter at weight 300 carries the body voice; JetBrains Mono carries the boutique-catalog metadata. The aesthetic borrows from glossy fashion magazine spreads, late-night perfume advertising, and the editorial pages of high-end zines — closer to a Maison's seasonal lookbook than a startup deck.

colors:
  ink-deep: "#060507"
  ink-violet: "#0F0D11"
  paper-blush: "#F5EDF1"
  pink: "#ED3D8C"
  pink-light: "#FF66A8"
  pink-deep: "#B81D67"
  line-pink: "rgba(237, 61, 140, 0.32)"
  mute-paper: "rgba(245, 237, 241, 0.55)"
  hair-paper: "rgba(245, 237, 241, 0.14)"

color-aliases:
  c-bg: ink-deep
  c-fg: paper-blush
  c-accent: pink
  c-line: line-pink

typography:
  script-huge:
    fontFamily: "DM Serif Display, serif"
    fontWeight: 400
    lineHeight: 1.05
    letterSpacing: -0.01em
    color: "{colors.pink}"
  script-section:
    fontFamily: "DM Serif Display, serif"
    fontWeight: 400
    lineHeight: 0.82
    letterSpacing: -0.02em
    color: "{colors.pink}"
  script-giant:
    fontFamily: "DM Serif Display, serif"
    fontWeight: 400
    lineHeight: 1.05
    color: "{colors.pink}"
  script-cover:
    fontFamily: "DM Serif Display, serif"
    fontWeight: 400
    lineHeight: 1.02
    letterSpacing: -0.015em
    color: "{colors.pink}"
  script-large:
    fontFamily: "DM Serif Display, serif"
    fontWeight: 400
    lineHeight: 1.04
    color: "{colors.pink}"
  script-med:
    fontFamily: "DM Serif Display, serif"
    fontWeight: 400
    lineHeight: 1.04
    color: "{colors.pink}"
  script-sm:
    fontFamily: "DM Serif Display, serif"
    fontWeight: 400
    lineHeight: 1.06
    color: "{colors.pink}"
  serif-cta:
    fontFamily: "DM Serif Display, serif"
    fontWeight: 400
    lineHeight: 1.04
    letterSpacing: -0.015em
    color: "{colors.paper-blush}"
  serif-h2:
    fontFamily: "DM Serif Display, serif"
    fontWeight: 400
    lineHeight: 1.06
    color: "{colors.paper-blush}"
  serif-quote:
    fontFamily: "DM Serif Display, serif"
    fontWeight: 400
    lineHeight: 1.05
    letterSpacing: -0.005em
    color: "{colors.paper-blush}"
  serif-chart-h:
    fontFamily: "DM Serif Display, serif"
    fontWeight: 400
    lineHeight: 1.06
    color: "{colors.paper-blush}"
  serif-section-h:
    fontFamily: "DM Serif Display, serif"
    fontWeight: 400
    lineHeight: 1.06
    color: "{colors.paper-blush}"
  serif-stat:
    fontFamily: "DM Serif Display, serif"
    fontWeight: 400
    lineHeight: 0.9
    color: "{colors.pink}"
  serif-toc-num:
    fontFamily: "DM Serif Display, serif"
    fontWeight: 400
    lineHeight: 1.0
    color: "{colors.pink}"
  serif-toc-title:
    fontFamily: "DM Serif Display, serif"
    fontWeight: 400
    lineHeight: 1.05
    color: "{colors.paper-blush}"
  serif-quote-attr:
    fontFamily: "DM Serif Display, serif"
    fontWeight: 400
    lineHeight: 1.05
    color: "{colors.paper-blush}"
  serif-process-h:
    fontFamily: "DM Serif Display, serif"
    fontWeight: 400
    lineHeight: 1.05
    color: "{colors.paper-blush}"
  serif-matrix-label:
    fontFamily: "DM Serif Display, serif"
    fontWeight: 400
    lineHeight: 1.2
    color: "{colors.paper-blush}"
  body:
    fontFamily: "Inter, system-ui, sans-serif"
    fontWeight: 300
    lineHeight: 1.55
    color: "{colors.paper-blush}"
  body-muted:
    fontFamily: "Inter, system-ui, sans-serif"
    fontWeight: 300
    lineHeight: 1.5
    color: "{colors.mute-paper}"
  body-toc-desc:
    fontFamily: "Inter, system-ui, sans-serif"
    fontWeight: 300
    lineHeight: 1.4
    color: "{colors.mute-paper}"
  mono-runner:
    fontFamily: "JetBrains Mono, monospace"
    fontWeight: 400
    letterSpacing: 0.14em
    textTransform: uppercase
  mono-kicker:
    fontFamily: "JetBrains Mono, monospace"
    fontWeight: 400
    letterSpacing: 0.14em
    textTransform: uppercase
    color: "{colors.pink}"
  mono-label:
    fontFamily: "JetBrains Mono, monospace"
    fontWeight: 400
    letterSpacing: 0.14em
    textTransform: uppercase
    color: "{colors.paper-blush}"
  mono-cover-pre:
    fontFamily: "JetBrains Mono, monospace"
    fontWeight: 400
    letterSpacing: 0.42em
    textTransform: uppercase
    color: "{colors.paper-blush}"
  mono-pill:
    fontFamily: "JetBrains Mono, monospace"
    fontWeight: 400
    letterSpacing: 0.08em
    textTransform: uppercase

spacing:
  pad-x: 120px
  pad-y: 96px
  gap: 32px
  inner-frame-inset: 48px

canvas:
  width: 1920px
  height: 1080px

components:
  slide-surface:
    background: "radial-gradient(ellipse 90% 70% at 30% 30%, #1A1218 0%, #0A0709 55%, #050306 100%)"
    description: "Universal dark surface — radial ellipse from a slightly warmer #1A1218 in the upper-left fading to near-black in the lower-right. The off-center light source is part of the system's identity."
  film-grain:
    selector: "section.film-grain::before"
    background: "fractalNoise SVG via data URI, baseFrequency=0.9, octaves=2"
    opacity: 0.08
    mixBlendMode: screen
    description: "Subtle film grain overlay on every dark slide via ::before. Opacity 0.08 with screen blend — barely visible but reads as photographic grain rather than digital flatness."
  hairline-frame:
    selector: "section.hairline-frame::after"
    position: "absolute; inset: 48px"
    border: "1px solid {colors.hair-paper}"
    description: "1px paper-blush-at-14%-opacity interior frame inset 48px from each slide edge. Always present on a dark slide. Functions as the editorial border of the magazine page."
  pink-glow:
    textShadow: "0 0 80px rgba(237, 61, 140, 0.18)"
    description: "Soft pink halo behind large script titles. Applied via text-shadow on hero serif text only."
  pink-glow-mega:
    textShadow: "0 0 120px rgba(237, 61, 140, 0.22)"
    description: "Stronger pink halo for section-divider mega numerals."
  callout-rail:
    borderLeft: "1px solid {colors.pink}"
    paddingLeft: 24px
    description: "Pink left rule with the content stacked to its right — used as a callout container beside a chart, beside a chapter explanation."
  pill-outline:
    border: "1px solid {colors.pink}"
    color: "{colors.pink}"
    padding: "8px 18px"
    fontFamily: "JetBrains Mono, monospace"
    letterSpacing: 0.08em
    textTransform: uppercase
    description: "Hollow pink pill — 1px pink border with pink mono text. The default pill state."
  pill-solid:
    background: "{colors.pink}"
    color: "{colors.ink-deep}"
    border: "1px solid {colors.pink}"
    fontWeight: 500
    description: "Solid pink pill — pink fill, deep-ink text. Affirmative / featured state."
  pill-dim:
    borderColor: "{colors.hair-paper}"
    color: "{colors.mute-paper}"
    description: "Dim pill — muted paper border, muted paper text. The de-emphasized state."
---

## On the deck stage

This system is used on Pollinate's fixed 1920×1080 `<deck-stage>`: start from
`shared/html-template.md`. The **Theme CSS** below goes into `src/shared.css` right after
`shared/viewport-base.css`. It sets this system's palette (`--c-*`), the roles the base styles
read (`--slide-bg`, `--ink`, `--accent` …), its font stacks with their Simplified Chinese
faces, its type scale in stage pixels, and a few signature classes. Its font links are under
§ CJK & International Content › Loading.

The rest of this document describes the system on that stage. Every size in this document is
a stage pixel the Theme CSS sets. The deck stage scales, navigates and prints the slides; draw
none of this. Where it shows a slide number, write the empty
marker `<span data-slide-counter><span data-slide-number="2"></span> / <span data-slide-total="2"></span></span>`; the deck runtime fills in the number and the total
when the deck is rendered.

## Theme CSS

```css
/* Pink Script (After Hours): Theme CSS for the 1920x1080 deck stage. Paste it whole into src/shared.css
   after shared/viewport-base.css (shared/html-template.md). */
:root {
    /* palette */
    --c-ink-deep: #060507;
    --c-ink-violet: #0F0D11;
    --c-paper-blush: #F5EDF1;
    --c-pink: #ED3D8C;
    --c-pink-light: #FF66A8;
    --c-pink-deep: #B81D67;
    --c-line-pink: rgba(237, 61, 140, 0.32);
    --c-mute-paper: rgba(245, 237, 241, 0.55);
    --c-hair-paper: rgba(245, 237, 241, 0.14);
    /* roles read by viewport-base.css */
    --stage-bg: var(--c-ink-deep);
    --slide-bg: var(--c-ink-deep);
    --ink: var(--c-paper-blush);
    --ink-muted: var(--c-mute-paper);
    --accent: var(--c-pink);
    --rule: var(--c-line-pink);
    /* fonts: Latin first, then Simplified Chinese, then generic */
    --font-display: 'DM Serif Display', 'Noto Serif SC', serif;
    --font-body: 'Inter', 'Noto Serif SC', sans-serif;
    --font-label: 'JetBrains Mono', 'Noto Sans SC', monospace;
    /* type scale, stage px */
    --size-display: 168px;
    --size-title: 96px;
    --size-subtitle: 44px;
    --size-body: 30px;
    --size-label: 26px;
    --size-caption: 26px;
    --size-hero: 280px;
    --weight-display: 400;
    --weight-title: 400;
    --weight-body: 300;
    --leading-display: 1.02;
    --leading-title: 1.06;
    --leading-body: 1.55;
    --tracking-display: -0.015em;
    --tracking-title: 0;
    --label-transform: uppercase;
    --label-tracking: 0.14em;
}
deck-stage h1 em, deck-stage h2 em { font-style: normal; color: var(--accent); }
deck-stage > section.paper { background-color: var(--c-paper-blush); color: var(--c-ink-deep); --ink: var(--c-ink-deep); --ink-muted: rgba(6, 5, 7, 0.62); --accent: var(--c-pink-deep); }
deck-stage .script { font-family: var(--font-display); font-size: var(--size-hero); line-height: 1.02; color: var(--accent); }
deck-stage [data-slide-counter] { color: var(--ink-muted); letter-spacing: 0.14em; }
/* on the <section>: class="slide-surface film-grain hairline-frame" (all three on every dark slide) */
deck-stage > section.slide-surface { background: radial-gradient(ellipse 90% 70% at 30% 30%, #1A1218 0%, #0A0709 55%, #050306 100%); }
/* grain: the parentheses of the SVG's own filter reference are written %28 %29 inside the data URI, so the renderer does not read that reference as a file of the work */
deck-stage > section.film-grain::before { content: ""; position: absolute; inset: 0; pointer-events: none; opacity: 0.08; mix-blend-mode: screen; background-image: url("data:image/svg+xml;utf8,<svg xmlns='http://www.w3.org/2000/svg' width='320' height='320'><filter id='n'><feTurbulence type='fractalNoise' baseFrequency='0.9' numOctaves='2' stitchTiles='stitch'/></filter><rect width='100%' height='100%' filter='url%28%23n%29'/></svg>"); }
deck-stage > section.hairline-frame::after { content: ""; position: absolute; inset: 48px; pointer-events: none; border: 1px solid var(--c-hair-paper); }
/* hero script (280px and larger) and section-divider mega numerals */
deck-stage .pink-glow { text-shadow: 0 0 80px rgba(237, 61, 140, 0.18); }
deck-stage .pink-glow-mega { text-shadow: 0 0 120px rgba(237, 61, 140, 0.22); }
/* the counter: muted paper-blush, the current number in pink */
deck-stage [data-slide-counter] [data-slide-number] { color: var(--accent); }
/* callout beside a chart or a chapter explanation: a 1px pink left rule, the content stacked to its right */
deck-stage .callout-rail { display: flex; flex-direction: column; gap: calc(var(--gap) / 2); padding-left: 24px; border-left: 1px solid var(--accent); }
/* pills: square-cornered rectangles; outline is the default state, solid the featured one, dim the de-emphasized one */
deck-stage .pill-outline, deck-stage .pill-solid, deck-stage .pill-dim { display: inline-block; padding: 8px 18px; border: 1px solid var(--accent); color: var(--accent); font-family: var(--font-label); font-size: var(--size-label); line-height: 1.2; letter-spacing: 0.08em; text-transform: var(--label-transform); }
deck-stage .pill-solid { border-color: var(--c-pink); background-color: var(--c-pink); color: var(--c-ink-deep); font-weight: 500; }
deck-stage .pill-dim { border-color: var(--c-hair-paper); color: var(--ink-muted); }
```


## Overview

Pink Script is a **nocturnal couture editorial system** built on a single atmospheric premise: a deep warm-black surface lit from the upper-left by a slightly warmer #1A1218 ellipse that fades to near-black across the lower-right. The off-center light source reads as a studio softbox catching one corner of a magazine spread. Over this, a subtle film-grain overlay at 8% opacity with screen blend adds the photographic graininess of late-night editorial photography. Inside this surface sits a 1px hairline interior frame (paper-blush at 14% opacity, inset 48px from each edge) — the editorial border of every page. Without the lit gradient, the film grain, and the interior frame, the system collapses into flat dark UI.

The typeface stack is a deliberate three-voice editorial pairing. **DM Serif Display** carries every editorial moment — script titles (treated as the system's "pink script"), serif headlines, stat figures, quote text. It runs at weight 400 only; the face has just one weight and that's the system's display voice. The serif runs from `--size-subtitle` (44px, card and row titles) up to `--size-hero` (280px, the hero script and section-divider numerals). **Inter** at weight 300 carries every body paragraph, lead, description, and caption — the ultra-light geometric sans is the system's calm prose voice. **JetBrains Mono** at weight 400 carries every label, kicker, page number, axis tag, and footer string — always uppercase with at least 0.08em positive tracking.

The palette is anchored to a single signature: **hot pink fuchsia** (`{colors.pink}` — #ED3D8C) against deep warm-black (`{colors.ink-deep}` — #060507). The pink is the entire editorial accent system; it appears as script title color, as kicker color, as chart line color, as pill border, as inline `<em>` switch inside paper-blush headlines, as callout numerals, as rule color, and as the soft halo (text-shadow glow) behind hero script titles. **Paper-blush** (`{colors.paper-blush}` — #F5EDF1) is the secondary text color — used for editorial sans-serif headlines, paragraph copy, and any moment that should read as ink rather than highlight. Muted paper at 55% opacity handles secondary text; hairline paper at 14% handles separators and the interior frame.

Depth is created through three layered mechanisms: the **off-center radial gradient surface** (lit from the upper-left), the **subtle film-grain overlay** (8% opacity, screen blend, adds photographic texture), and the **pink halo text-shadow** on hero script titles (a soft 80px or 120px glow that simulates the light bleed of large neon-saturated type on photographic paper). There are no drop shadows on any element; the depth is atmospheric and photographic, not structural.

**Density philosophy: sparse-medium with one hero moment.** Pink Script reads as elegant when a single oversized script anchors the slide and the rest is generous negative space punctuated by 2–4 small editorial fragments (a kicker, a paragraph, a footer). A slide with the hero script taking up 60–70% of the canvas and the supporting copy quietly orbiting the remaining margin is correct. Cramming the canvas with multiple equally-weighted regions breaks the late-night magazine feeling. The exception is the stats slide (a figure and its breakdown rows), the comparison matrix (full-grid table), and the system slide (multiple panels) — these slides are denser by design because the editorial purpose is reference, not poetry. Process and TOC slides are populated but always hierarchical: a giant script header dominates, with smaller card rows orbiting beneath.

**Key Characteristics:**
- Deep warm-black surface (`{components.slide-surface}`) lit from the upper-left by a radial gradient ellipse.
- A subtle film-grain overlay (`{components.film-grain}`) on every dark slide — opacity 0.08, screen blend.
- A 1px paper-blush interior frame (`{components.hairline-frame}`) inset 48px from each edge, present on every dark slide.
- Hot fuchsia pink (`{colors.pink}`) is the single chromatic accent — used as script color, kicker color, line color, pill outline, inline emphasis, and the soft halo behind hero scripts.
- DM Serif Display carries every editorial moment, from `--size-subtitle` (44px) to `--size-hero` (280px). There is no second display face.
- Inter at weight 300 carries every body paragraph — ultra-light sans is the system's prose voice.
- JetBrains Mono uppercase at 0.08em+ tracking carries every label, page number, and footer string.
- A pink kicker opens a content slide and the `.slide-foot` closes it; the kicker is pink, the footer and the slide counter are muted paper-blush with the current number in pink.
- The inline `<em>` element switches paper-blush serif headlines to pink — the system's editorial emphasis mechanism.

## Colors

### Palette

- **Ink Deep** (`{colors.ink-deep}` — #060507): The base surface color. A near-black with a faint warm shift. Combined with the radial gradient, this anchors the dark editorial surface.
- **Ink Violet** (`{colors.ink-violet}` — #0F0D11): A slightly lifted dark with a violet cast. Reserved alternate dark — available but rarely used in current slide types.
- **Paper Blush** (`{colors.paper-blush}` — #F5EDF1): A warm off-white with a faint pink undertone. The primary editorial text color, the ground of a light `paper` slide, and the secondary highlight surface. Reads as paper rather than pure white.
- **Pink** (`{colors.pink}` — #ED3D8C): Hot fuchsia. The system's single chromatic accent. Used as the script title color, kicker color, inline `<em>` color, callout numeral color, rule color, chart line color, pill outline color, and the source color for the halo text-shadow.
- **Pink Light** (`{colors.pink-light}` — #FF66A8): A brighter pink. Defined but not used in current slide types.
- **Pink Deep** (`{colors.pink-deep}` — #B81D67): A darker pink. The accent of a light `paper` slide, where full pink would not read as text.
- **Line Pink** (`{colors.line-pink}` — rgba(237,61,140,0.32)): Pink at 32% opacity for table row dividers and chart axis lines.
- **Mute Paper** (`{colors.mute-paper}` — rgba(245,237,241,0.55)): Paper-blush at 55% for muted body text and metadata.
- **Hair Paper** (`{colors.hair-paper}` — rgba(245,237,241,0.14)): Paper-blush at 14% for the interior hairline frame, dim pill borders, and toc-row dividers.

### Defaults

- **Default slide surface**: `{components.slide-surface}` — the lit warm-black radial gradient. Always. Write `class="slide-surface film-grain hairline-frame"` on every dark `<section>`.
- **Default film grain**: `{components.film-grain}` at opacity 0.08 with screen blend. Non-optional.
- **Default interior frame**: `{components.hairline-frame}` at 1px paper-blush 14%. Non-optional.
- **The rare light page**: `<section class="paper">` turns a slide paper-blush with deep-ink text and `{colors.pink-deep}` as its accent, so pink never sits as text on paper.
- **Default primary headline color**: For a hero script moment, `{colors.pink}`. For an editorial headline that should read as ink (not highlight), `{colors.paper-blush}`.
- **Default body text color**: `{colors.paper-blush}` for primary copy; `{colors.mute-paper}` for muted lead and description.
- **Default kicker color**: `{colors.pink}`. The eyebrow label is always pink.
- **Default label / metadata color**: `{colors.mute-paper}` for footer, counter, and metadata.
- **Default line / divider color**: `{colors.line-pink}` (the `--rule` role) for soft pink rules; `{colors.hair-paper}` for muted hairlines.
- **Default emphasis mechanism inside a paper-blush headline**: wrap in `<em>` to switch that word to `{colors.pink}` (font-style stays upright).
- **Default pill state**: outline (`{components.pill-outline}`) — pink border, pink text.
- **Default chart series**: pink line for primary; muted paper-blush dashed for secondary.

The pink is the only chromatic color in regular use; the other pink variants (Pink Light, Pink Deep) are reserved. Don't introduce a second chromatic accent — Pink Script's identity is that it is monochromatically pink.

## Typography

### Font Family

The system loads three web fonts: **DM Serif Display** (`--font-display`, weight 400, italic 0 only) carries every editorial / display moment from `--size-subtitle` (44px) up to `--size-hero` (280px); **Inter** (`--font-body`, weights 300, 400, 500, 600) carries every body paragraph and lead; **JetBrains Mono** (`--font-label`, weights 400, 500) carries every label, footer, counter, and metadata string.

The emotional register of each face is distinct:
- DM Serif Display reads as **editorial, perfume-magazine, late-night couture** — the face has elegant high-contrast strokes and the system uses it for every moment that should feel literary or magazine-typeset.
- Inter at weight 300 reads as **calm, contemporary, neutrally elegant** — the ultra-light weight matches the editorial tone without competing with the serif.
- JetBrains Mono reads as **archival, boutique-catalog, edition-numbered** — the mono uppercase voice handles edition numbers, page positions, brand text, and section tags.

A key inline mixing rule: **the `<em>` element inside a DM Serif Display headline switches color to `{colors.pink}`** (font-style normalized to upright). This is the system's primary headline emphasis — pink ink inside paper-blush serif text.

A second inline mixing rule: **a `<sup>` element inside a stat figure renders at 0.35em of the figure in `{colors.paper-blush}`** with a slight top-padding offset — used for unit suffixes (%, ×, M).

### Type Scale

Every size is a Theme CSS variable on the stage. The front-matter typography tokens name the voice; the variable sets the size.

| Token | Size on the stage | Family | Weight | Use |
|---|---|---|---|---|
| `{typography.script-cover}`, `{typography.script-huge}`, `{typography.script-giant}`, `{typography.script-section}` | `--size-hero` (280px), the `.script` class | DM Serif Display | 400 | Cover script title, hero script, section-divider mega numeral |
| `{typography.script-large}`, `{typography.script-med}` | `--size-display` (168px), h1 | DM Serif Display | 400 | TOC primary script, process slide headline, section title |
| `{typography.script-sm}`, `{typography.serif-cta}`, `{typography.serif-chart-h}`, `{typography.serif-section-h}` | `--size-title` (96px), h2 | DM Serif Display | 400 | Content headline (stats, matrix, chart), closing CTA headline in paper-blush, section supporting headline |
| `{typography.serif-stat}` | the metric layout's `.big-number` (1.6 × `--size-display`) | DM Serif Display | 400 | Stat figure |
| `{typography.serif-quote}` | the quote layout's blockquote (1.45 × `--size-subtitle`) | DM Serif Display | 400 | Quote-slide body text |
| `{typography.serif-toc-num}`, `{typography.serif-toc-title}`, `{typography.serif-quote-attr}`, `{typography.serif-process-h}`, `{typography.serif-matrix-label}` | `--size-subtitle` (44px), h3 | DM Serif Display | 400 | TOC row numeral and title, quote attribution name, process step heading, matrix column header |
| `{typography.body}`, `{typography.body-toc-desc}` | `--size-body` (30px) | Inter | 300 | Standard body paragraph, TOC row description |
| `{typography.body-muted}` | `--size-body` (30px); a lead under a headline is `.lead` at `--size-subtitle` (44px) | Inter | 300 | Muted description and lead |
| `{typography.mono-kicker}`, `{typography.mono-label}`, `{typography.mono-pill}`, `{typography.mono-cover-pre}` | `--size-label` (26px) | JetBrains Mono | 400 | Pink kicker (`.eyebrow`), paper-blush label (`.label`), pill text, cover preamble line (with 0.42em wide tracking) |
| `{typography.mono-runner}` | `--size-caption` (26px) | JetBrains Mono | 400 | Footer strings and the slide counter |

### Defaults

- **Default primary content headline**: an h2 at `--size-title` (96px) — when the slide is a content moment with a strong headline.
- **Default cover / opening headline**: the `.script` lockup at `--size-hero` (280px).
- **Default section-divider mega numeral**: `.script` at `--size-hero` (280px) with `.pink-glow-mega`.
- **Default body paragraph**: `--size-body` (30px Inter 300).
- **Default muted lead / description**: `.lead` at `--size-subtitle` (44px Inter 300, mute-paper color); a muted description stays at `--size-body` (30px).
- **Default label / kicker**: `.eyebrow` at `--size-label` (26px JetBrains Mono, pink).
- **Default footer**: `.slide-foot` at `--size-caption` (26px JetBrains Mono).
- **Default stat figure**: the metric layout's `.big-number` with a 0.35em paper-blush `<sup>` for unit.
- **Default weight for any display element**: 400 (DM Serif Display has only one weight).
- **Default weight for body**: 300.

When unsure, the canonical pattern is: an `.eyebrow` pink kicker at `--size-label` (26px) + a DM Serif Display h2 at `--size-title` (96px) (with one `<em>`-wrapped word in pink if extra emphasis is needed) + an Inter 300 paragraph at `--size-body` (30px) in muted paper-blush. That three-element pattern is the system's most reliable rhythm.

### Signature Treatments

These treatments are **non-optional whenever the corresponding element type is used**:

- **Every dark slide carries the radial-gradient surface, the film-grain overlay, AND the 1px paper-blush interior frame** (`class="slide-surface film-grain hairline-frame"` on the `<section>`). All three together. Removing any one collapses the editorial-magazine reading.
- **Every hero script element (the `.script` class at `--size-hero`, 280px) carries the pink halo text-shadow.** `{components.pink-glow}` for hero scripts (80px blur); `{components.pink-glow-mega}` for section-divider mega numerals (120px blur). The halo simulates the light bleed of neon-saturated print.
- **Every script color is `{colors.pink}`.** DM Serif Display in any other color is not "script" — it becomes "serif headline." The pink color is what defines script vs. headline in this system.
- **Paper-blush serif headlines may switch one word to pink via `<em>`** — this is the system's headline emphasis mechanism. The Theme CSS keeps the `<em>` upright (font-style: normal) inside h1 and h2.
- **DM Serif Display headlines always have `padding-bottom: .1em` (or `.12em` for the largest script).** This compensates for the serif descenders so the visual baseline reads correctly aligned.
- **All JetBrains Mono is uppercase with at least 0.08em positive tracking** (labels, the counter and the kicker use 0.14em; pills 0.08em; the cover preamble 0.42em).
- **Body text is always Inter at weight 300.** Inter at any other weight is not body — switching to 400 reads as a different tone.
- **The kicker is always pink** in `{colors.pink}`. The eyebrow color is non-negotiable.
- **The slide counter is muted paper-blush with the current number in pink.** Write it as the `<span data-slide-counter><span data-slide-number="2"></span> / <span data-slide-total="2"></span></span>` marker; the deck runtime fills in the number and the total, and the Theme CSS colours the number.

### Typography Principles

The rhythm of Pink Script is **oversized pink script + paper-blush serif paragraph headline + muted Inter prose + small mono editorial tag**. Switching any voice (e.g., setting a script in Inter, or body in DM Serif) collapses the system's editorial register. The serif runs from `--size-subtitle` (44px) to `--size-hero` (280px); choose the step based on the slide's hero moment.

Italic letterforms are not used (DM Serif Display does have an italic, but it's not loaded by the template). The `<em>` tag is repurposed as a pink color switch. Underline is not used. Bold weight is not available in DM Serif Display, and using bold Inter for body breaks the calm prose voice.

## Layout

### Canvas System

Each slide is a `<section>` of the 1920×1080 `<deck-stage>`. The base lays it out as a column of blocks inside `--pad-y` (96px) top and bottom and `--pad-x` (120px) left and right padding, with `--gap` (32px) between blocks; a content slide names its layout on the `<section>` (`data-layout="statement"`, `split`, `steps`, `compare`, `quote`, `metric` or `cards`) and the base places its parts.

### Padding and Anchoring

| Anchor | Value | Use |
|---|---|---|
| `--pad-x` | 120px | Left and right slide padding |
| `--pad-y` | 96px | Top and bottom slide padding |
| `--gap` | 32px | Space between the blocks of a slide |
| hairline frame inset | 48px | The interior frame, drawn outside the padding |

### Slide Frame

A content slide opens with a pink `.eyebrow` kicker (the section or chapter tag) above its headline, and closes with the base's `.slide-foot`: a source or confidentiality string on the left and the slide counter marker on the right (`<span data-slide-counter><span data-slide-number="2"></span> / <span data-slide-total="2"></span></span>`), muted paper-blush with the current number in pink.

The **hairline interior frame** at 1px paper-blush 14% sits 48px inside the slide edge on every dark slide, outside the padding. It is the editorial border of the magazine page.

## Depth and Elevation

### No Box Shadows, Atmospheric Depth Only

The system uses **zero box-shadow declarations** on any structural element. Depth comes from three atmospheric layers:

1. **The radial-gradient surface** (`{components.slide-surface}`) — lit from the upper-left by a warm dark ellipse fading to near-black across the lower-right. This creates the impression of a studio softbox catching one corner of the page.
2. **The film-grain overlay** (`{components.film-grain}`) — 8% opacity, screen blend, adds photographic graininess to the surface.
3. **The pink halo text-shadow** on hero script titles — a soft 80px or 120px blur in pink at low alpha that simulates the light bleed of large neon-saturated type on photographic paper.

### No Drop Shadows on Cards or Panels

Cards, tables, and panels do not carry shadows. The system's "card" pattern is structural rather than elevated: a region defined by a border or a left-rule, sitting flat on the surface.

### Hairline Rules as Structural Depth

Where the system needs to separate regions, it uses:
- 1px `{colors.line-pink}` (the `--rule` role) for soft pink rules, table row dividers and chart axis lines.
- 1px `{colors.hair-paper}` for muted hairline separators.

A rule a slide draws itself is 1px, drawn as a border on the element it separates. The only heavier lines are the base layouts' own: the 2px `--rule` row rules of the split, compare and metric layouts and the 4px pink top border of each step. Never a colored rule outside pink and paper.

## Shapes and Treatment

### Border Radius

The system has **zero border-radius** on any element: cards, panels, table cells, pills, footer text. Pills are square-cornered rectangles (despite the "pill" naming convention). The only round element is the small chart-callout circle marker (an SVG `<circle>` element marking an inflection point).

### Border Weights

- **1px solid paper-blush at 14%** — the universal interior hairline frame.
- **1px solid pink** (`{colors.pink}`) — pill outlines.
- **1px solid pink at 32%** (`{colors.line-pink}`) — table dividers, chart axes.
- **1px solid paper-blush at 14%** — TOC row dividers, footer separators.
- **1px solid pink** at full opacity — the left callout-rail border.
- **1px dashed pink at 18%** — chart grid lines.

The base layouts add their own row rules (2px `--rule`) and the steps' 4px pink top border; nothing else is heavier than 1px.

### Decorative Element Types

**Hero script title** — The `.script` class: DM Serif Display at `--size-hero` (280px) in pink, with `.pink-glow`. The defining moment of any slide that uses it. Always pink, always with the glow, always carries `padding-bottom: .1em` to compensate for descenders.

**Paper-blush serif headline** — A DM Serif Display h2 at `--size-title` (96px), or an h1 at `--size-display` (168px), in paper-blush. Used when the moment should read as ink rather than highlight. May contain `<em>` to switch one word to pink.

**Pink kicker** — The `.eyebrow`: JetBrains Mono uppercase at `--size-label` (26px) in `{colors.pink}` placed above a headline. The system's most consistent appearance of pink alongside the hero script.

**Mono footer** — The `.slide-foot`: JetBrains Mono at `--size-caption` (26px) / 0.14em tracking in muted paper-blush, the current slide number in pink.

**Rules** — 1px `{colors.line-pink}` for soft pink separators, 1px `{colors.hair-paper}` for muted separators and TOC row dividers, each drawn as a border on the element it separates.

**Callout rail (`{components.callout-rail}`)** — A 1px pink left border with the content stacked to its right at a 24px padding. Used as a vertical callout container beside charts or beside a chapter explanation.

**Stat figure** — The `metric` layout: the `.big-number` figure in pink DM Serif Display with a paper-blush `<sup>` unit, and its `.breakdown` rows, each a label and a figure separated by the `--rule` line. Figures are pink; descriptions are muted paper-blush.

**Pills (`{components.pill-outline}`, `{components.pill-solid}`, `{components.pill-dim}`)** — Three pill states: hollow pink (default), solid pink with deep-ink text (affirmative / featured), and dim hairline (de-emphasized). All are square-cornered rectangles in JetBrains Mono at `--size-label` (26px).

**Chart callout** — A pink DM Serif Display numeral at `--size-title` (96px) with a 0.5em paper-colored unit suffix, plus a `.label` and a muted Inter description at `--size-body` (30px), stacked inside a `.callout-rail` to the right of a chart.

**Chart line** — A 4px solid pink line for the primary series; a 2px paper-blush dashed line for the secondary series. The inflection point on the primary line carries a 12px solid pink dot with a 24px hollow ring at 50% opacity and a vertical dashed line dropping to the axis.

**Process step** — The `steps` layout: each step is a column under the base's 4px pink top border, with a pink `.step-num` serif numeral at `--size-display` (168px), an h3 paper-blush serif heading at `--size-subtitle` (44px), and an Inter description.

**Matrix table** — The `compare` layout: a table whose column headers are DM Serif Display at `--size-subtitle` (44px), whose row labels are JetBrains Mono at `--size-label` (26px), with `--rule` row dividers and no vertical borders; the cells of "our" column carry `.pick` (pink, weight 600).

## Do's and Don'ts

### Do
- Apply the radial-gradient surface, the film-grain overlay, and the 1px paper-blush interior frame to every dark slide. All three are non-optional.
- Set hero script titles in `{colors.pink}` with the halo text-shadow. The glow is part of the script's identity.
- Use DM Serif Display for every editorial / display moment. The serif is the system's only editorial face — don't substitute a second face.
- Set body paragraphs in Inter at weight 300. The ultra-light weight is the system's calm prose voice.
- Use JetBrains Mono uppercase with at least 0.08em tracking for every label, page number, and footer string.
- Use `<em>` inside a paper-blush serif headline to switch one word to pink — the system's primary headline emphasis.
- Place a pink kicker above every primary headline. The pink eyebrow is the system's editorial signal.
- Use the pink left-rule callout (`{components.callout-rail}`) to anchor a stat, a callout, or a chapter explanation to the right of a chart or content region.
- Add `padding-bottom: .1em` to every DM Serif Display headline. The serif descenders need compensation.
- Close a content slide with the `.slide-foot` and the counter marker; the Theme CSS sets the current number in pink.

### Don't
- Don't omit the film grain or the interior hairline frame. The system's editorial atmosphere depends on both.
- Don't use box-shadow on any panel or card. Depth is atmospheric, not structural.
- Don't introduce a second chromatic accent. Pink is the only accent. Adding red, blue, or green breaks the system.
- Don't render the pink fuchsia as text on the paper-blush surface — the contrast inverts and looks like a typo.
- Don't put body copy in DM Serif Display. The serif is for editorial moments, not paragraphs.
- Don't put display headlines in Inter. The sans is the body voice, not the headline voice.
- Don't round any element. Cards, pills, tables — all strict rectangles.
- Don't use blurred shadows on any element. The only "shadow" in the system is the pink halo text-shadow on hero scripts, and that's a glow, not a drop shadow.
- Don't use italic letterforms. The `<em>` tag is repurposed as a pink color switch.
- Don't crowd a slide with multiple equally-weighted regions. The system reads as elegant when one hero moment dominates.

## CJK & International Content

### Recommended Chinese Pairing

| Role | Latin face | Chinese face (recommended) | Weight | Notes |
|---|---|---|---|---|
| Script / display (DM Serif Display) | DM Serif Display | **思源宋体 Noto Serif SC** | **900** | Heavy serif that holds visual mass on dark backgrounds. The default choice. |
| Display alternate (delicate moments) | DM Serif Display | 站酷小薇体 ZCOOL XiaoWei | 400 | Couture-thin display face — use only at the hero size (`--size-hero`, 280px) where delicacy reads as intentional. Too thin on dark backgrounds at typical headline sizes (`--size-subtitle` to `--size-display`). |
| Body (Inter 300) | Inter | Noto Serif SC (思源宋体) | 400 | Serif body keeps the editorial register cohesive with the heavy display. |
| Label / footer (JetBrains Mono UPPERCASE tracked) | JetBrains Mono | Noto Sans SC | 400 (do not force monospace on CJK) | |

### Mixed-Content Strategy

Strategy A — extend each token's `fontFamily` to include the Chinese face after the Latin face. DM Serif Display tokens become `"DM Serif Display, 'Noto Serif SC', serif"` with `font-weight: 900` on the Chinese run; Inter body tokens become `"Inter, 'Noto Serif SC', system-ui, sans-serif"`; JetBrains Mono tokens become `"JetBrains Mono, 'Noto Sans SC', monospace"`. Latin glyphs render in their original face; CJK falls through automatically.

**Critical**: when Chinese text uses the display role, set `font-weight: 900` explicitly. DM Serif Display's "single weight" is already visually heavy because it's a high-contrast display serif — the equivalent CJK heaviness lives at weight 900 in Noto Serif SC, not weight 400.

### Loading

The font links of this system. Copy them into the deck's `<head>` unchanged
(`shared/html-template.md`); the renderer caches and inlines them. They load every Latin and
Simplified Chinese family the Theme CSS names.

```html
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link href="https://fonts.googleapis.com/css2?family=DM+Serif+Display&family=Inter:wght@300;400;500;600&family=JetBrains+Mono:wght@400;500&family=Noto+Serif+SC:wght@400;500;700;900&family=Noto+Sans+SC:wght@400;500;700&family=ZCOOL+XiaoWei&display=swap" rel="stylesheet">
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

Pink Script (After Hours) is a nocturnal couture system whose entire editorial identity rests on DM Serif Display in hot fuchsia pink at sizes up to `--size-hero` (280px) against dim warm-black paper. The visual weight of DM Serif Display at any size is substantial — high-contrast strokes, serif terminals, and a typographic mass that holds against the dark background.

The recommended Chinese equivalent is **思源宋体 Noto Serif SC at weight 900**. This carries the same visual mass as DM Serif Display: bold serif terminals, sufficient stroke density to read clearly against the dark surface, and the editorial register that defines the system. Weight 900 is non-negotiable for display moments — anything lighter (400, 500, even 700) will visually disappear against the pink-glow + dark-paper combination and break the entire couture register.

**站酷小薇体 ZCOOL XiaoWei** is a viable secondary option for moments where extreme delicacy reads as intentional — a single hero-size pull-quote, a hairline section divider title, a brand wordmark at the very top of a cover slide. Its single-weight 400 with extreme stroke contrast carries a different feeling: dressier, more whisper-thin, more vintage-Vogue than modern-fashion-editorial. For most display work, choose Noto Serif SC 900; reach for XiaoWei only when the moment is genuinely a delicate accent at extreme size.

The pink halo text-shadow (`{components.pink-glow}` at 80px blur, `{components.pink-glow-mega}` at 120px) transfers perfectly to Chinese characters regardless of which display face you choose. **Apply the same glow to every Chinese display moment in pink** — the neon bleed effect is script-agnostic and the late-night magazine atmosphere survives the script switch fully.

The pink color (`{colors.pink}` — #ED3D8C) as the only chromatic accent works unchanged. The inline `<em>` color switch (paper-blush headline with one word in pink) is a clean transfer to Chinese — wrap one CJK character or one phrase in `<em>` and the pink ink switch reads exactly the same.

**Inter at weight 300 for body** does not transfer directly. Noto Serif SC at weight 400 is the recommended body face — its high-contrast serif stroke matches the couture register of the system's overall feel. Body color stays paper-blush (`{colors.paper-blush}`); the ultra-light register is achieved through size, paper-blush color, and the muted 55%-opacity lead, not through font weight.

JetBrains Mono uppercase tracked labels (brand text, page numbers, footer strings) do not transfer to CJK. Pure Latin label strings (the brand name itself, edition numbers) keep JetBrains Mono. For Chinese label text (a section / chapter tag in the kicker), use Noto Sans SC 400 at the same `--size-label` (26px) with letter-spacing reset to 0 and no uppercase.

The radial-gradient surface, the film-grain overlay, the 1px paper-blush interior frame — all script-agnostic. The pink halo, the kicker, the callout rail, the stat figure, the matrix — all transfer unchanged.

### Known CJK Gap

DM Serif Display's "single weight" is misleading: it's a high-contrast display serif that reads as visually heavy at any size. The Chinese equivalent heaviness lives at Noto Serif SC **weight 900**, not weight 400 — using weight 400 for display will make Chinese headlines look limp and disconnected from the bold pink callouts. The system's reliance on size for hierarchy still works in Chinese, but you must lock display weight at 900 to preserve the visual mass.

ZCOOL XiaoWei is the only CDN-loadable Chinese face that captures the "high-contrast couture serif" character in its proportions, but its single-weight 400 is too thin for most display sizes on this template's dark surface. Treat XiaoWei as a niche option, not the default.

## Iteration Guide

1. Every new dark slide background is the lit radial gradient (`{components.slide-surface}`) with film grain and the interior hairline frame. Don't skip any of the three layers.
2. Every new hero script title is DM Serif Display in `{colors.pink}` with the halo text-shadow (`.pink-glow`, 80px blur; `.pink-glow-mega`, 120px, on mega numerals).
3. Every new editorial headline that should read as ink (not highlight) is DM Serif Display in `{colors.paper-blush}`. Use `<em>` inside to switch a word to pink.
4. Every new body paragraph is Inter at weight 300 in paper-blush (full) or mute-paper (muted).
5. Every new label, footer, or metadata tag is JetBrains Mono uppercase at 0.08em+ tracking.
6. Every new kicker eyebrow is pink. Don't render a kicker in any other color.
7. Every new pill is a square-cornered rectangle. Choose outline (default), solid (affirmative), or dim (de-emphasized) state.
8. Every new table or matrix is the `compare` layout: `--rule` (pink-at-32%) row dividers and no vertical borders.
9. Every chart uses a 4px solid pink line for primary and a 2px paper-blush dashed line for secondary. Don't introduce a third color.
10. The kicker is always pink; the footer and counter are always muted paper-blush, the current number pink. Don't swap.

## Known Gaps

- The film-grain overlay uses a data-URI SVG with `feTurbulence`. Some browsers (older Safari) render the noise inconsistently or skip it in PDF export.
- DM Serif Display has only weight 400. There is no bold or italic variant available — the system has no fallback weight scale and depends on size alone for hierarchy.
- The `{colors.pink-light}` and `{colors.ink-violet}` tokens are defined but inactive in current slide types. They are reserved for future variation.
- Chart line points and inflection markers are SVG `<polyline>` coordinates that must be computed manually. There is no data-binding layer.
- An indented second line in the cover script lockup is a fixed offset chosen for one pair of words; it does not generalize to other word lengths.
- Extremely long source strings in the `.slide-foot` crowd the slide counter; keep them short.
- The matrix marks "our" column with `.pick` on each of its cells; there is no column-level highlight.
