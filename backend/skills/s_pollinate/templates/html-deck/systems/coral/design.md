---
version: alpha
name: Coral
register: expressive
description: "A bold magazine-poster system that runs on three surface registers — coral fire, ink black, and warm cream — animated by Bebas Neue display caps and a constant 45° diagonal hatch pattern. Inter handles body copy; Bebas Neue handles every headline, stat, title, and meta-figure at heavy letter-spacing. The cultural reference is mid-century travel posters, Saul Bass film titles, and modern editorial sport magazines: solid color planes meeting at hard edges, oversized condensed caps as architectural elements, and a single coral hue used both as accent and as full-slide environment."

colors:
  coral: "#E85D5D"
  coral-dark: "#D44A4A"
  cream: "#F5F0E8"
  cream-dark: "#E8E0D4"
  black: "#1A1A1A"
  gray: "#6B6B6B"
  light-gray: "#B0B0B0"
  white: "#FFFFFF"

color-aliases:
  bg: cream
  ink: black

typography:
  hero-title:
    fontFamily: "Bebas Neue, sans-serif"
    fontWeight: 400
    lineHeight: 0.9
    letterSpacing: 0.02em
  jumbo-feature:
    fontFamily: "Bebas Neue, sans-serif"
    fontWeight: 400
    lineHeight: 1
    letterSpacing: 0.06em
  display-statement:
    fontFamily: "Bebas Neue, sans-serif"
    fontWeight: 400
    lineHeight: 1
    letterSpacing: 0.02em
  section-headline:
    fontFamily: "Bebas Neue, sans-serif"
    fontWeight: 400
    lineHeight: 1
    letterSpacing: 0.02em
  column-title:
    fontFamily: "Bebas Neue, sans-serif"
    fontWeight: 400
    lineHeight: 1
    letterSpacing: 0.02em
  stat-numeral:
    fontFamily: "Bebas Neue, sans-serif"
    fontWeight: 400
    lineHeight: 1
  card-stat:
    fontFamily: "Bebas Neue, sans-serif"
    fontWeight: 400
    lineHeight: 1
  sidebar-value:
    fontFamily: "Bebas Neue, sans-serif"
    fontWeight: 400
    lineHeight: 1
  card-title:
    fontFamily: "Bebas Neue, sans-serif"
    fontWeight: 400
    lineHeight: 1.1
    letterSpacing: 0.02em
  bar-title:
    fontFamily: "Bebas Neue, sans-serif"
    fontWeight: 400
    lineHeight: 1
    letterSpacing: 0.02em
  meta-figure:
    fontFamily: "Bebas Neue, sans-serif"
    fontWeight: 400
    lineHeight: 1
    letterSpacing: 0.02em
  meta-date:
    fontFamily: "Bebas Neue, sans-serif"
    fontWeight: 400
    lineHeight: 1
    letterSpacing: 0.02em
  background-numeral:
    fontFamily: "Bebas Neue, sans-serif"
    fontWeight: 400
    lineHeight: 1
    description: "Decorative oversized numeral placed inside a coral region at rgba(0,0,0,0.12) — wallpaper opacity. Sits behind the actual column title at full opacity."
  giant-mark:
    fontFamily: "Bebas Neue, sans-serif"
    fontWeight: 400
    lineHeight: 1
    description: "Oversized quote mark or single character placed inside a coral region at opacity 0.35 — half-decorative, half-content."
  body:
    fontFamily: "Inter, sans-serif"
    fontWeight: 400
    lineHeight: 1.7
  body-sm:
    fontFamily: "Inter, sans-serif"
    fontWeight: 400
    lineHeight: 1.6
  body-light:
    fontFamily: "Inter, sans-serif"
    fontWeight: 300
    lineHeight: 1.5
    description: "Lighter-weight Inter for pull quotes — weight 300 to contrast against the Bebas Neue dominant voice."
  item-text:
    fontFamily: "Inter, sans-serif"
    fontWeight: 400
    lineHeight: 1.6
  card-text:
    fontFamily: "Inter, sans-serif"
    fontWeight: 400
    lineHeight: 1.6
  bar-meta:
    fontFamily: "Inter, sans-serif"
    fontWeight: 400
    lineHeight: 1.4
    letterSpacing: 0.12em
    textTransform: uppercase
  section-label:
    fontFamily: "Inter, sans-serif"
    fontWeight: 700
    lineHeight: 1
    letterSpacing: 0.12em
    textTransform: uppercase
  item-label:
    fontFamily: "Inter, sans-serif"
    fontWeight: 700
    lineHeight: 1
    letterSpacing: 0.12em
    textTransform: uppercase
  meta-label:
    fontFamily: "Inter, sans-serif"
    fontWeight: 600
    lineHeight: 1
    letterSpacing: 0.12em
    textTransform: uppercase
  sidebar-label:
    fontFamily: "Inter, sans-serif"
    fontWeight: 400
    lineHeight: 1.4
    letterSpacing: 0.02em
  quote-attribution:
    fontFamily: "Inter, sans-serif"
    fontWeight: 600
    lineHeight: 1
    letterSpacing: 0.12em
    textTransform: uppercase
  quote-role:
    fontFamily: "Inter, sans-serif"
    fontWeight: 400
    lineHeight: 1.4
    letterSpacing: 0.02em

spacing:
  gap-grid: "32px"
  gap-md: "40px"


components:
  hatch:
    description: "Signature 45° diagonal hatch, set as the background of a region. Inside (or on) a coral region it is 6%-opacity black at a 20/40px stride, texture without changing the surface color; on an ink or cream region it is 2px coral stripes every 14px at 18% opacity. The hatch is a per-region atmospheric treatment, not a slide-level overlay."
  accent-line:
    width: "80px"
    height: "4px"
    background: "{colors.coral}"
    description: "Solid 80×4 coral rectangle used as a sub-headline accent rule, and above a quote attribution as a terminal accent."
  card:
    background: "{colors.white}"
    padding: "32px"
    borderTop: "5px solid {colors.coral}"
    description: "Column card — white surface with a 5px solid coral top border as the only border on the element. Ink text. No shadow, no radius."
  sidebar-item:
    background: "{colors.white}"
    padding: "20px 24px"
    borderLeft: "4px solid {colors.coral}"
    description: "Compact data tile — white surface with a 4px solid coral left border. Holds a Bebas value and an Inter label."
  card-icon:
    width: "48px"
    height: "48px"
    background: "{colors.coral}"
    fontFamily: "Bebas Neue, sans-serif"
    color: "{colors.white}"
    description: "48px solid coral square (no radius) containing a 1-character Bebas Neue glyph in white. Used as a card mark."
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
/* Coral: Theme CSS for the 1920x1080 deck stage. Paste it whole into src/shared.css
   after shared/viewport-base.css (shared/html-template.md). */
:root {
    /* palette */
    --c-coral: #E85D5D;
    --c-coral-dark: #D44A4A;
    --c-cream: #F5F0E8;
    --c-cream-dark: #E8E0D4;
    --c-black: #1A1A1A;
    --c-gray: #6B6B6B;
    --c-light-gray: #B0B0B0;
    --c-white: #FFFFFF;
    /* roles read by viewport-base.css */
    --stage-bg: var(--c-black);
    --slide-bg: var(--c-black);
    --ink: var(--c-cream);
    --ink-muted: var(--c-light-gray);
    --accent: var(--c-coral);
    --rule: rgba(245, 240, 232, 0.2);
    /* fonts: Latin first, then Simplified Chinese, then generic */
    --font-display: 'Bebas Neue', 'ZCOOL XiaoWei', sans-serif;
    --font-body: 'Inter', 'Noto Sans SC', sans-serif;
    --font-label: 'Inter', 'Noto Sans SC', sans-serif;
    /* type scale, stage px */
    --size-display: 160px;
    --size-title: 96px;
    --size-subtitle: 44px;
    --size-body: 30px;
    --size-label: 24px;
    --size-caption: 24px;
    --size-hero: 200px;
    --weight-display: 400;
    --weight-title: 400;
    --weight-body: 400;
    --leading-display: 0.95;
    --leading-title: 1.0;
    --leading-body: 1.6;
    --tracking-display: 0.02em;
    --tracking-title: 0.02em;
    --label-transform: uppercase;
    --label-tracking: 0.12em;
}
deck-stage .eyebrow { font-weight: 700; }
deck-stage > section.coral { background-color: var(--accent); color: var(--c-black); --ink: var(--c-black); --ink-muted: rgba(26, 26, 26, 0.72); --accent: var(--c-cream); }
deck-stage > section.cream { background-color: var(--c-cream); color: var(--c-black); --ink: var(--c-black); --ink-muted: var(--c-gray); }
deck-stage .hatch { background-image: repeating-linear-gradient(45deg, rgba(232, 93, 93, 0.18) 0 2px, transparent 2px 14px); }
deck-stage .stat { font-family: var(--font-display); font-size: var(--size-hero); line-height: 1; color: var(--accent); }
deck-stage .coral .hatch, deck-stage .coral.hatch { background-image: repeating-linear-gradient(45deg, transparent 0 20px, rgba(0, 0, 0, 0.06) 20px 40px); }
deck-stage .accent-line { flex: none; width: 80px; height: 4px; background-color: var(--c-coral); }
deck-stage .card { border: 0; border-top: 5px solid var(--c-coral); border-radius: 0; background-color: var(--c-white); color: var(--c-black); --ink: var(--c-black); --ink-muted: var(--c-gray); --accent: var(--c-coral); }
deck-stage .sidebar-item { padding: 20px 24px; border-left: 4px solid var(--c-coral); background-color: var(--c-white); color: var(--c-black); --ink: var(--c-black); --ink-muted: var(--c-gray); --accent: var(--c-coral); }
deck-stage .card-icon { display: flex; align-items: center; justify-content: center; flex: none; width: 48px; height: 48px; background-color: var(--c-coral); color: var(--c-white); font-family: var(--font-display); font-size: var(--size-subtitle); line-height: 1; }
```


## Overview

Coral is a **bold magazine-poster system** built on three surface registers — coral fire, ink black, and warm cream — that meet at hard edges. The defining structural premise is **solid color planes**: a single slide will split into a coral half + a cream half + an ink top-section, with each region a flat solid color holding its own self-contained composition. There are no gradient transitions between regions; the meeting point of two colors is the layout. This is the populist counterpart to a more refined editorial system — closer to a sports magazine cover than a literary catalogue.

The typeface stack is a **two-face hierarchy**. **Bebas Neue** — a tall narrow condensed sans display face — carries every headline, every stat, every column title, every meta figure, every section name. Bebas runs at its single available weight (400) and is treated as architectural — wide letter-spacing (0.02em, 0.06em on jumbo features), oversized scale (up to `--size-hero`, 200px), and always set in its native uppercase. **Inter** — a contemporary humanist sans — carries every body paragraph, every label, every micro-text, every attribution. Inter spans weights 300 to 700: 300 for pull-quote bodies, 400 for paragraph body, 600 for meta labels, 700 for section eyebrows. The Bebas/Inter pair creates the system's voice: Bebas declares, Inter explains.

The palette is **three surfaces + ink + neutrals**. The coral `{colors.coral}` is both *the* accent (a 4px left border on a sidebar tile, a 5px top border on a card, a 48px solid icon square) and an entire slide environment (a full coral panel, the cover's top-section, a coral gradient feature region). The cream `{colors.cream}` is the warm canvas — the magazine paper. Ink `{colors.black}` is the strongest surface, used as full-slide background on quote and statement layouts. White appears only as card fills against coral or cream regions. Two grays (`{colors.gray}`, `{colors.light-gray}`) carry body and meta text.

Depth is **flat with hard color edges**. There are no drop shadows, no rounded surfaces, no soft elevations. Hierarchy comes from:
- **Solid color region splits** — coral / ink / cream regions meeting at hard edges.
- **Accent borders** — 4px coral left, 5px coral top, 4px ink horizontal.
- **45° diagonal hatch** — a signature 6%-opacity black diagonal repeating pattern overlaid on coral regions, providing texture.
- **Oversized decorative typography** — background numerals at 12% opacity, giant quote marks at 35% opacity, sitting behind or beside primary content.

**Density philosophy: medium-high, structured by region.** Coral slides are structured rather than dense — each color region holds a self-contained composition (a single column title with one body block, a single stat tile with one label, a single timeline line with five dots). The aesthetic relies on regions feeling fully populated within their boundary, not on the slide overall being crowded. A correctly composed slide pairs 2–3 substantive regions, each fully expressed. A slide that feels broken is one where a coral region holds only a sparse fragment, or where a cream region attempts to carry too many competing elements. Decorative oversized numerals at 12% opacity behind a region's primary title are the standard "fill the region" move when content alone doesn't fully occupy the plane.

**Key Characteristics:**
- Three-surface system: `{colors.coral}` (fire), `{colors.black}` (ink), `{colors.cream}` (paper) — used as solid regions meeting at hard edges.
- Bebas Neue uppercase condensed display for every headline/stat/title; Inter sans for every body/label/attribution.
- 45° diagonal hatch in 6%-opacity black on coral regions as the signature atmospheric texture.
- Coral as both accent (4–5px borders, 48px icon squares, timeline points) and environment (full-region surfaces).
- Decorative oversized numerals at 12% opacity behind column titles inside coral regions.
- Oversized quote marks at 35% opacity inside coral regions as half-decorative content.
- No rounded corners on rectangles; circular shapes only for timeline points.
- Wide letter-spacing on every Bebas element: 0.02em on most, 0.06em on the largest feature treatment.
- Hard-edge color splits (vertical, horizontal, or 40/60 ratios) define slide composition.

## Colors

### Three-Surface System
- **Coral** (`{colors.coral}` — #E85D5D): The signature color — a warm orange-red, vivid but not neon. Used both as accent (the 4px `.sidebar-item` left border, the 5px `.card` top border, the 48px `.card-icon` fill, the 80×4 `.accent-line`, timeline points, chart primary series, section eyebrows, stat-numerals on cream surfaces) and as a full-region surface (cover top-section, two-column left panel, full-width feature region, quote left panel). Defines the system.
- **Coral Dark** (`{colors.coral-dark}` — #D44A4A): A darker coral variant. Used as the start stop in linear-gradient feature regions (135° from coral-dark to coral), and as the chart secondary/comparison series color.
- **Cream** (`{colors.cream}` — #F5F0E8): The warm canvas. Used as default slide background, as the cover's bottom-section, as info-bar surfaces, as body text color on ink-black surfaces, and as the timeline-point halo.
- **Cream Dark** (`{colors.cream-dark}` — #E8E0D4): A slightly deeper cream. Available in the palette for subtle region differentiation but sparingly used.
- **Black** (`{colors.black}` — #1A1A1A): Near-black ink. Used as headline color on cream surfaces, as the full-background ink register for quote and certain feature slides, as the timeline line color, as decorative background-numeral color (at 12% opacity inside coral regions), and as giant-mark color (at 35% opacity inside coral regions).
- **Gray** (`{colors.gray}` — #6B6B6B): Mid neutral. Used for body paragraph text on cream surfaces, for meta labels, for sidebar labels, for card body copy, for quote roles.
- **Light Gray** (`{colors.light-gray}` — #B0B0B0): Pale neutral. Defined in the palette but used sparingly — available for tertiary text where gray is too strong.
- **White** (`{colors.white}` — #FFFFFF): True white. Used as card fills (`.sidebar-item`, `.card`) and as item-text color on ink surfaces.

### Defaults
- **Default slide surface**: `{colors.black}` (ink), the Theme CSS slide color; `class="cream"` or `class="coral"` on a slide's `<section>` turns the whole slide cream or coral. (Cover and feature slides use mixed-surface compositions; statement, quote, and three-column slides are cream or ink.)
- **Default headline color on cream surfaces**: `{colors.black}` — Bebas Neue headlines are ink, not coral.
- **Default headline color on coral surfaces**: `{colors.black}` — ink-on-fire. Bebas on coral is always ink, never white.
- **Default headline color on ink surfaces**: `{colors.cream}`.
- **Default body text color on cream surfaces**: `{colors.gray}`.
- **Default body text color on ink surfaces**: `{colors.cream}`.
- **Default body text color on coral surfaces**: `{colors.black}` — ink, not white.
- **Default eyebrow / section-label color**: `{colors.coral}` on cream and ink surfaces; `{colors.black}` on coral surfaces.
- **Default accent border color**: `{colors.coral}` — 4px left (sidebar tiles), 5px top (cards), 48px solid (icon squares).
- **Default decorative numeral color inside a coral region**: `rgba(0, 0, 0, 0.12)` (ink at 12% opacity).
- **Default giant-mark color inside a coral region**: `rgba(0, 0, 0, 0.35)` (ink at 35% opacity).
- **Default chart primary series color**: `{colors.coral}`.
- **Default chart comparison series color**: `{colors.coral-dark}`.

The three surfaces are intermixed by composition: a slide may be split coral/cream, coral/ink, ink/cream, or held to a single surface. There is no semantic mapping between surfaces; each is chosen for compositional balance and contrast.

## Typography

### Font Family
The system runs on a **two-face hierarchy**: `Bebas Neue` (display, single weight 400) carries every headline, stat numeral, column title, meta figure, bar title, card stat, sidebar value, and decorative numeral; `Inter` (sans, weights 300 / 400 / 600 / 700) carries every body paragraph, label, eyebrow, meta-label, attribution, role, and chart legend. There is no third face.

Bebas Neue is a tall narrow condensed sans display face — its narrow letterforms allow large sizes without overwhelming the slide width, and its single available weight (400) is treated as the system's only weight. Bebas is always set in its native uppercase. The display character of the system comes from wide letter-spacing (0.02em on standard headlines, 0.06em on the largest jumbo feature treatment) and oversized scale (up to `--size-hero`, 200px, on jumbo / giant-mark moments).

Inter carries the supporting voice with weight contrast: 300 for pull-quote bodies (a lighter register against Bebas's dominance), 400 for body paragraphs, 600 for meta labels, 700 for section eyebrows. Italic and underline are not used.

### Type Scale

| Token | Size | Family | Weight | Use |
|---|---|---|---|---|
| `{typography.giant-mark}` | `--size-hero` (200px) | Bebas Neue | 400 | Oversized decorative quote mark or feature character inside a coral region |
| `{typography.jumbo-feature}` | `--size-hero` (200px) | Bebas Neue | 400 | Single dominant word filling a feature region |
| `{typography.background-numeral}` | `--size-hero` (200px) | Bebas Neue | 400 | Decorative wallpaper numeral inside a coral region at 12% opacity |
| `{typography.hero-title}` | `--size-display` (160px) | Bebas Neue | 400 | Largest cover title (h1) — 3-line title cap-and-line-broken |
| `{typography.display-statement}` | `--size-title` (96px) | Bebas Neue | 400 | Big declarative statement on a cream surface |
| `{typography.stat-numeral}` | `--size-hero` (200px), the `.stat` | Bebas Neue | 400 | Hero stat figure |
| `{typography.section-headline}` | `--size-title` (96px) | Bebas Neue | 400 | Primary section headline (h2) |
| `{typography.column-title}` | `--size-subtitle` (44px) | Bebas Neue | 400 | Column or panel title inside a region |
| `{typography.card-stat}` | `--size-title` (96px), the `.card-figure` | Bebas Neue | 400 | Per-card stat figure |
| `{typography.bar-title}` | `--size-subtitle` (44px) | Bebas Neue | 400 | Info-bar title |
| `{typography.sidebar-value}` | `--size-subtitle` (44px) | Bebas Neue | 400 | Sidebar tile value |
| `{typography.card-title}` | `--size-subtitle` (44px) | Bebas Neue | 400 | Card or column-card title (h3) |
| `{typography.meta-figure}` | `--size-subtitle` (44px) | Bebas Neue | 400 | Cover meta value (location, date, brand) |
| `{typography.meta-date}` | `--size-subtitle` (44px) | Bebas Neue | 400 | Cover date variant |
| `{typography.body-light}` | the quote layout's blockquote size (1.45 x `--size-subtitle`) | Inter | 300 | Pull-quote body (lighter weight against Bebas dominance) |
| `{typography.body}` | `--size-body` (30px) | Inter | 400 | Standard paragraph body |
| `{typography.item-text}` | `--size-body` (30px) | Inter | 400 | Item body on ink surfaces |
| `{typography.card-text}` | `--size-body` (30px) | Inter | 400 | Card body copy |
| `{typography.body-sm}` | `--size-body` (30px) | Inter | 400 | Compact body: the same size, never smaller |
| `{typography.section-label}` | `--size-label` (24px) | Inter | 700 | Section eyebrow above a headline, 0.12em letter-spacing |
| `{typography.item-label}` | `--size-label` (24px) | Inter | 700 | Item eyebrow in a list, 0.12em letter-spacing |
| `{typography.meta-label}` | `--size-label` (24px) | Inter | 600 | Cover meta label, 0.12em letter-spacing |
| `{typography.quote-attribution}` | `--size-label` (24px) | Inter | 600 | Author name below a pull quote, 0.12em letter-spacing |
| `{typography.bar-meta}` | `--size-caption` (24px) | Inter | 400 | Info-bar meta-text, 0.12em letter-spacing |
| `{typography.sidebar-label}` | `--size-caption` (24px) | Inter | 400 | Sidebar tile label |
| `{typography.quote-role}` | `--size-caption` (24px) | Inter | 400 | Author role below quote attribution |

### Defaults
- **Default size for the primary section headline**: `{typography.section-headline}` at `--size-title` (96px).
- **Default size for a cover/hero title**: `{typography.hero-title}` at `--size-display` (160px).
- **Default size for a feature dominant word**: `{typography.jumbo-feature}` at `--size-hero` (200px) with 0.06em letter-spacing.
- **Default size for paragraph body**: `{typography.body}` at `--size-body` (30px).
- **Default size for any uppercase eyebrow / label**: `{typography.section-label}` at `--size-label` (24px), weight 700 with 0.12em letter-spacing; `{typography.item-label}` for in-list contexts.
- **Default weight for any Bebas Neue element**: 400 (the only available weight).
- **Default weight for body**: 400; for pull quotes, 300.
- **Default weight for labels**: 600 or 700.
- **Default size for a hero stat figure**: `{typography.stat-numeral}`, the `.stat` at `--size-hero` (200px).
- **Default size for an in-card stat figure**: `{typography.card-stat}`, the `.card-figure` at `--size-title` (96px).

When unsure, reach for `{typography.section-headline}` for the slide's primary text moment.

### Signature Treatments
These treatments are **non-optional whenever the corresponding element type is used**:

- **Every Bebas Neue element is set in its native uppercase.** Bebas Neue in sentence case does not exist — the typeface itself doesn't support it. This is the system's most foundational typographic rule.
- **Every Bebas Neue element carries letter-spacing of at least 0.02em** (`--tracking-display`). Standard headlines and the hero-title at 0.02em, jumbo-feature at 0.06em. Untracked Bebas reads as untreated.
- **Every Inter label, eyebrow, and meta-text is uppercase with 0.12em letter-spacing** (`--label-tracking`). Inter caps without tracking break the editorial register.
- **Every Bebas headline is rendered in `{colors.black}`, `{colors.cream}`, or `{colors.coral}`** based on surface contrast — never gray. Color choice: ink on cream/coral, cream on ink, coral on cream when emphasis is needed.
- **Every section eyebrow is rendered in `{colors.coral}`** when sitting on cream or ink, or in `{colors.black}` when sitting on coral. Coral-on-coral does not exist.
- **Every decorative oversized numeral inside a coral region is rendered at `rgba(0, 0, 0, 0.12)`** — the wallpaper-numeral signature. Sits behind primary content at full opacity.
- **Every giant decorative mark (quote, single character) inside a coral region is rendered at `rgba(0, 0, 0, 0.35)`** — half-decorative, half-content.
- **Pull-quote bodies use Inter weight 300, not Bebas** (the slide's own CSS sets the quote's `blockquote` to `var(--font-body)` at weight 300). This is the system's primary "voice break" — when content needs to feel personal rather than declarative, Inter Light takes over.

### Typography Principles
The Bebas-uppercase-tracked + Inter-mixed-weight combination is the system's voice. Switching either face — using a different display sans for headlines, or using Bebas for body — breaks the system entirely. Italic does not appear. Underline does not appear. The only emphasis mechanism is weight (Bebas dominance), case (uppercase always on Bebas + labels), color (coral on cream surfaces), and surface inversion (placing the element in a different region).

Line-height is uniformly tight at the top of the scale: Bebas elements at 0.9–1.0; Inter body at 1.6–1.7. The display compression + open body is what gives the system its magazine-poster rhythm.

## Layout

### Canvas
The deck stage scales, navigates and prints the slides; draw none of this. A slide is ink by default; `class="cream"` or `class="coral"` on its `<section>` turns the whole slide cream or coral.

The system has **no universal chrome bar**. Each slide is its own self-contained composition with its own padding, region structure, and color treatment.

### Padding and Gap Scale
| Token | Value | Use |
|---|---|---|
| `--pad-y` | 96px | Vertical slide padding |
| `--pad-x` | 120px | Horizontal slide padding |
| `--gap` | 32px | Column-grid gap; card internal padding |
| chart gap | 40px | Chart container internal gap |
| sidebar padding | 20px 24px | Inside a `.sidebar-item` |

### Region Composition
Coral's primary layout move is **multi-surface composition**. Slides split into regions of solid color, with the boundary between regions defining the layout. Standard splits include:
- `grid-template-rows: 32% 68%` — top accent strip + main body (cover composition).
- `grid-template-rows: 1fr auto` — large feature region + bottom info-bar.
- `grid-template-columns: 1fr 1fr` — equal vertical split (often coral left + ink right).
- `grid-template-columns: 40% 60%` — narrow accent column + wider content column (quote layout).
- Single-surface slides — cream or ink as the whole canvas (statement, three-column, timeline layouts).

The boundary between regions is always a **hard color edge** — no soft transitions, no gradients across the boundary, no rounded corners at the junction. The meeting of two solid colors is the layout structure.

## Depth and Elevation

### Flat With Hard Color Edges
Coral has no drop shadows, no soft elevations, no rounded surfaces. Every element sits on a single plane.

Depth signals are entirely structural:
- **Hard color region boundaries** — the primary structural signal.
- **Accent borders** — 5px coral top on cards, 4px coral left on sidebar tiles, the 4px ink horizontal timeline line.
- **45° diagonal hatch** — 6%-opacity black diagonal repeating-linear-gradient overlay on coral regions creates texture without depth.
- **Decorative wallpaper typography** — oversized numerals at 12% opacity and giant marks at 35% opacity sit behind primary content as wallpaper, creating a layered effect without z-index trickery.

Introducing a box-shadow, an elevated card, or a soft gradient breaks the populist-poster aesthetic that defines the system.

### Atmospheric Hatch Variants
The 45° diagonal hatch (`.hatch`) is the system's primary atmospheric treatment, in two variants:
- **Inside or on a `.coral` region**: 45° at a 20/40px stride in 6%-opacity black — the standard coral region overlay.
- **On an ink or cream region**: 2px coral stripes every 14px at 45°, 18% opacity.

A slide may turn the hatch to -45° on a quote's coral panel in its own CSS. All hatches are subtle (6–18% opacity). They provide texture without competing with content.

## Shapes and Treatment

### Border Radius
| Value | Use |
|---|---|
| 50% (circle) | Circular elements only: the 20px timeline points |
| 0 | Everything else: every region, every card, every sidebar tile, every icon square, every chart, every accent line, every accent border |

The system uses **only two radius values**: 50% (true circle) or 0 (sharp rectangle). Soft-rounded corners do not exist. Cards, icon squares, info-bars, and feature regions are all strict rectangles.

### Border Weights
- **5px solid `{colors.coral}` (top)** — used on `.card` top borders (column-card pattern).
- **4px solid `{colors.coral}` (left)** — used on `.sidebar-item` left borders.
- **4px solid `{colors.black}` (horizontal)** — used on the timeline line.
- **4px solid `{colors.cream}` (ring)** — used as the halo around 20px coral timeline points.

All borders are either coral, black or cream. There is no border-radius on bordered rectangles.

### Decorative Element Types

**45° diagonal hatch** — The `.hatch` class, set on a region: inside a coral region a `repeating-linear-gradient(45deg, transparent 0 20px, rgba(0, 0, 0, 0.06) 20px 40px)`. The signature atmospheric texture.

**Background numeral** — An oversized Bebas Neue numeral at `--size-hero` (200px) at `rgba(0, 0, 0, 0.12)` placed inside a coral region. Sits behind the region's primary column-title at full opacity, creating a layered "ordinal wallpaper" effect.

**Giant mark** — An oversized Bebas Neue character at `--size-hero` (200px) at `rgba(0, 0, 0, 0.35)` placed inside a coral region. Used as a half-decorative half-content element, typically a quotation mark on the coral left panel of a quote layout.

**Card (column-card)** — A `.card`: a white-fill rectangle with a 5px coral top border as its only border, ink text inside. Holds a coral `.card-figure` (the card stat), a Bebas card-title, an Inter card-text body and a last line; a 48px `.card-icon` may lead it as the card mark. The 5px top border is the only chrome — no other border, no shadow, no radius.

**Sidebar item** — A `.sidebar-item`: a white-fill rectangle with a 4px coral left border as its only border. Contains a Bebas sidebar-value and an Inter sidebar-label. The 4px left border is the only chrome.

**Icon square** — A `.card-icon`: a 48px solid coral rectangle (no radius) containing a 1-character Bebas glyph in white. Used as a card mark.

**Info bar** — A flex row spanning a region's full width, holding a Bebas bar-title left and an uppercase Inter bar-meta right. Cream background; used as a footer band beneath a feature region.

**Timeline** — A 4px ink horizontal line spanning the timeline width, dashed by a repeating-linear-gradient of 20px ink dashes, drawn by the slide's own CSS. Timeline points are 20px coral circles with 4px cream halos, distributed evenly along the line.

**Accent line** — An `.accent-line`: an 80×4 solid coral rectangle used as a sub-headline accent rule, and above a quote attribution. Always coral, always solid, no radius.

**Zigzag line** — An optional inline SVG zigzag drawn as a thin ink line at low opacity behind the title on the cover's coral top-section.

## Do's and Don'ts

### Do
- Compose slides as multi-surface region splits — coral, ink, and cream meeting at hard color edges. The region boundary is the layout structure.
- Set every Bebas Neue element in its native uppercase with at least 0.02em letter-spacing — 0.06em for jumbo feature treatments.
- Render every section eyebrow in `{colors.coral}` uppercase Inter weight 700 with 0.12em letter-spacing on cream and ink surfaces.
- Apply the 45° diagonal hatch (`.hatch`: 6% opacity black, 20/40px stride on a coral region) for atmospheric texture.
- Use the 5px coral top border on cards and the 4px coral left border on sidebar tiles as the only chrome on those elements — no other border, no shadow, no radius.
- Place oversized decorative Bebas numerals at 12% opacity behind column titles inside coral regions when a region needs more visual weight than the title alone provides.
- Use Inter weight 300 (light) for pull-quote bodies on ink-surface quote layouts — the lighter weight contrasts against Bebas dominance.
- Render Bebas headlines on coral surfaces in `{colors.black}` (ink-on-fire). White headlines on coral do not exist in this system.
- Use the coral chart series + coral-dark comparison series convention for any chart data.
- Use the 48px `.card-icon` (solid coral, no radius, single white Bebas glyph) as the standard card mark.

### Don't
- Don't render Bebas Neue in sentence case. The typeface is uppercase only — that is the entire identity.
- Don't render Bebas without letter-spacing. Untracked Bebas reads as untreated, even at large sizes.
- Don't introduce a fourth surface color. The three surfaces (coral / ink / cream) are the system — adding a yellow or blue region breaks the magazine-poster identity.
- Don't render headlines in `{colors.gray}`. Headlines are ink, cream, or coral; gray is reserved for body and meta text only.
- Don't add drop shadows, elevated cards, or rounded surfaces. The system is flat — depth comes from color region splits and accent borders.
- Don't round any rectangular element. Cards, sidebar tiles, info bars, icon squares, accent lines — all sharp rectangles.
- Don't pair Bebas with a different sans body face. The Bebas + Inter pairing is fixed.
- Don't render Inter labels in sentence case. Small Inter text is always uppercase with 0.12em tracking.
- Don't soften region boundaries with gradients (except in the rare 135° coral-dark → coral feature gradient). Region edges are hard color meetings.
- Don't fill a coral region with sparse content. Coral wants weight — either fully populate the region's composition or use a decorative oversized numeral / giant mark as wallpaper.

## Stage Behavior

The deck stage scales, navigates and prints the slides; draw none of this.

### Charts
Primary series uses `{colors.coral}`; comparison series uses `{colors.coral-dark}`.

## CJK & International Content

### Recommended Chinese Pairing

| Role | Latin font | Recommended Chinese pairing | Source |
|---|---|---|---|
| Display / Headline (Bebas Neue uppercase 400) | Bebas Neue | 站酷小薇体 ZCOOL XiaoWei | Google Fonts |
| Body / Label (Inter 300–700) | Inter | 思源黑体 Noto Sans SC | Google Fonts |

### Mixed-Content Strategy

Use **Strategy A — single-font-stack with fallback**: declare ZCOOL XiaoWei *after* Bebas Neue and Noto Sans SC *after* Inter in the same `font-family` stack so Latin glyphs render in Bebas / Inter and CJK glyphs fall through to the Chinese face automatically. One CSS rule per role, no manual class switching.

### Loading

The font links of this system. Copy them into the deck's `<head>` unchanged
(`shared/html-template.md`); the renderer caches and inlines them. They load every Latin and
Simplified Chinese family the Theme CSS names.

```html
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link href="https://fonts.googleapis.com/css2?family=Bebas+Neue&family=Inter:wght@300..700&family=ZCOOL+XiaoWei&family=Noto+Sans+SC:wght@400;500;700;900&display=swap" rel="stylesheet">
```

### Universal CJK Adjustments

- **Line-height**: bump CJK body line-height to ~1.8 (from 1.7) — Hanzi need more vertical breathing than Latin lowercase, and Coral's body already favors generous leading.
- **Letter-spacing**: zero out `letter-spacing` on Hanzi runs (the wide Bebas tracking and the 0.12em Inter label tracking shatter Hanzi cadence). Keep heavy tracking only on Latin spans.
- **Text-transform**: drop `text-transform: uppercase` on any label/eyebrow/meta when content is Hanzi — Chinese has no case; forcing uppercase does nothing for Hanzi but breaks the rendering of any mixed Latin acronyms inside.
- **Punctuation**: use Chinese full-width punctuation (，。：；「」) for Chinese sentences, half-width (`,.:;""`) for Latin. Never mix half-width punctuation into a Chinese sentence.
- **No period on headlines**: Chinese headline convention omits the terminal 。 — strip it from display strings.
- **Pangu spacing**: insert a thin space (or a regular space) between adjacent Hanzi and Latin/digit runs (e.g. `2026 年`, `AI 产品`). Improves readability of mixed runs.
- **One font per sentence**: don't switch CJK families mid-sentence. Pick ZCOOL XiaoWei *or* Noto Sans SC for a given text run based on its role, never both inside one phrase.

### Aesthetic Notes

ZCOOL XiaoWei carries the magazine-poster voice that Bebas Neue provides for Latin — its tall narrow Hanzi forms have a similar architectural-display register, and at the 200px size Coral uses for jumbo features, ZCOOL XiaoWei holds shape without crumbling the way a system Hanzi face would. Critically, Bebas Neue's "uppercase only with heavy tracking" rule is meaningless for Hanzi (no case, no tracking), so the system's most foundational typographic rule simply doesn't apply to CJK — drop the tracking, drop the uppercase, and let ZCOOL XiaoWei stand on size alone. Noto Sans SC pairs with Inter for body and labels: its rounded humanist forms match Inter's warmth and stay legible inside coral / cream / ink surfaces. The three-surface region splits, 45° diagonal hatch, decorative oversized numerals (which can stay Latin — 01, 02, 03 work perfectly as wallpaper behind a Chinese column title), and 5px coral top borders are all content-agnostic and work identically in any language.

### Known CJK Gap

ZCOOL XiaoWei is a single-weight display face with limited glyph coverage compared to Noto family — exotic or technical Hanzi (rare surnames, classical characters, simplified-only variants outside GB2312) may fall back to system font. For a Traditional Chinese deck, swap Noto Sans SC for `Noto Sans TC` (Google Fonts); this document's fonts are chosen for Simplified Chinese. Bebas Neue's narrow condensed proportion has no exact Chinese equivalent — ZCOOL XiaoWei is medium-condensed at best, so Chinese hero titles will occupy ~20% more horizontal space than Latin equivalents. Adjust line-breaks (typically a 2-line Chinese title fills the same area as a 3-line English hero-title) and step a long Chinese hero title down to `--size-title` (96px).

## Iteration Guide

1. Every new slide is a composition of one to three surface regions (coral, ink, cream) meeting at hard edges. Choose the surface split based on content emphasis.
2. Every new headline uses Bebas Neue uppercase with at least 0.02em letter-spacing. Don't sentence-case; don't untracked.
3. Every new section eyebrow uses Inter weight 700 uppercase 0.12em-tracked in `{colors.coral}` on cream/ink, or `{colors.black}` on coral.
4. Every new card uses the 5px coral top border + white fill + no shadow + no radius pattern.
5. Every new sidebar tile uses the 4px coral left border + white fill + no radius pattern.
6. Every new coral region carries the 45° diagonal `.hatch` at 6% opacity for texture.
7. New coral regions that feel underweight get a decorative oversized Bebas numeral at 12% opacity as wallpaper behind the primary title.
8. New chart series use coral + coral-dark; don't introduce additional series colors.
9. New quote layouts pair a coral left panel (with a giant mark at 35% opacity) with an ink or cream right panel (carrying the quote body in Inter weight 300).
10. The system has three surfaces and one accent (coral). Don't introduce a fourth surface color or a second accent.

## Known Gaps

- The `.hatch` strides are fixed in its two rules; another angle or stride needs the slide's own CSS.
- Decorative oversized numerals are placed as inline content with hardcoded values; there is no generative ordinal system.
- The cover's zigzag line is an inline SVG — adjusting the zigzag pattern requires editing SVG markup.
- The timeline line's dashed effect is a repeating-linear-gradient rather than `border-style: dashed` — this gives precise control over dash dimensions but is unusual.
- The pull-quote layout uses Inter weight 300; Inter weight 300 is loaded explicitly but not used elsewhere — this is the system's only Inter Light deployment.
- The `cream-dark` and `light-gray` palette tokens are defined but used sparingly across the source; they are available for new compositions that need additional neutral shades.
- Linear-gradient feature regions (135° coral-dark → coral) are the system's only intentional gradient; all other surfaces are flat colors. Using gradients elsewhere breaks the flat-surface aesthetic.
