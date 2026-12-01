---
version: alpha
name: Raw Grid
register: expressive
description: A neobrutalist presentation system where 4px solid black borders ARE the layout. Display type runs in the native system sans-serif stack (Segoe UI / system-ui) at weight 900 in strict uppercase — no web fonts loaded. The palette is white canvas + black structure + two muted pastel accents (blush pink #F2D4CF and sage green #E5EDD6) + a neutral gray. Depth comes from hard offset shadows in solid black at 8px and 4px — never blurred, never colored. The aesthetic borrows from brutalist editorial web design and zine layout: borders meet without gaps, contrast is high but warmed by the pastel accents, and large numerals sit at very low opacity behind content as decorative wallpaper. The effect is sharp, system-native, and unmistakably digital — closer to a Notion-meets-protest-poster than a polished pitch deck.

colors:
  black: "#0A0A0A"
  white: "#FFFFFF"
  pink: "#F2D4CF"
  green: "#E5EDD6"
  gray: "#F5F5F5"
  darkgray: "#333333"

borders:
  primary: "4px solid {colors.black}"

shadows:
  default: "8px 8px 0 {colors.black}"
  small: "4px 4px 0 {colors.black}"

typography:
  display:
    fontFamily: "Segoe UI, system-ui, -apple-system, Helvetica, Arial, sans-serif"
    fontWeight: 900
    lineHeight: 1.05
    letterSpacing: -0.02em
    textTransform: uppercase
  headline:
    fontFamily: "Segoe UI, system-ui, -apple-system, Helvetica, Arial, sans-serif"
    fontWeight: 900
    lineHeight: 1.1
    letterSpacing: -0.01em
    textTransform: uppercase
  title:
    fontFamily: "Segoe UI, system-ui, -apple-system, Helvetica, Arial, sans-serif"
    fontWeight: 800
    lineHeight: 1.2
    letterSpacing: 0.01em
    textTransform: uppercase
  subtitle:
    fontFamily: "Segoe UI, system-ui, -apple-system, Helvetica, Arial, sans-serif"
    fontWeight: 700
    lineHeight: 1.3
    letterSpacing: 0.04em
    textTransform: uppercase
  body:
    fontFamily: "Segoe UI, system-ui, -apple-system, Helvetica, Arial, sans-serif"
    fontWeight: 500
    lineHeight: 1.6
    letterSpacing: 0
  caption:
    fontFamily: "Segoe UI, system-ui, -apple-system, Helvetica, Arial, sans-serif"
    fontWeight: 700
    lineHeight: 1.2
    letterSpacing: 0.08em
    textTransform: uppercase
  number:
    fontFamily: "Segoe UI, system-ui, -apple-system, Helvetica, Arial, sans-serif"
    fontWeight: 900
    lineHeight: 1.0
    letterSpacing: -0.04em
  number-md:
    fontFamily: "Segoe UI, system-ui, -apple-system, Helvetica, Arial, sans-serif"
    fontWeight: 900
    lineHeight: 1.0
    letterSpacing: -0.02em
  number-lg:
    fontFamily: "Segoe UI, system-ui, -apple-system, Helvetica, Arial, sans-serif"
    fontWeight: 900
    lineHeight: 1.0
    letterSpacing: -0.02em
  label-text:
    fontFamily: "Segoe UI, system-ui, -apple-system, Helvetica, Arial, sans-serif"
    fontWeight: 800
    lineHeight: 1.0
    letterSpacing: 0.08em
    textTransform: uppercase



components:
  label:
    background: "{colors.black}"
    color: "{colors.white}"
    padding: "8px 19px"
    fontWeight: 800
    letterSpacing: 0.08em
    textTransform: uppercase
  line-h:
    width: 80px
    height: 4px
    background: "{colors.black}"
  arrow-prefix:
    content: "→\\00a0"
    description: "Inline right-arrow glyph (U+2192) followed by a non-breaking space. Prepended via ::before on CTAs and action list items."
  icon-box:
    width: 64px
    height: 64px
    border: "4px solid {colors.black}"
    background: "{colors.white}"
    fontWeight: 900
    description: "Square white box with a 4px black border and a small hard shadow, used for logos and feature icons. Contains a 1–3 character glyph or Roman numeral."
  card:
    border: "4px solid {colors.black}"
    description: "Generic content card. Background white, or pink / green with the .pink / .green modifier."
  decorative-numeral:
    fontWeight: 900
    lineHeight: 1.0
    opacity: 0.2
    description: "Oversized numeral or opening quote mark at the top of a card at very low opacity, decorative wallpaper above the actual content."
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
/* Raw Grid: Theme CSS for the 1920x1080 deck stage. Paste it whole into src/shared.css
   after shared/viewport-base.css (shared/html-template.md). */
:root {
    /* palette */
    --c-black: #0A0A0A;
    --c-white: #FFFFFF;
    --c-pink: #F2D4CF;
    --c-green: #E5EDD6;
    --c-gray: #F5F5F5;
    --c-darkgray: #333333;
    /* roles read by viewport-base.css */
    --stage-bg: var(--c-white);
    --slide-bg: var(--c-white);
    --ink: var(--c-black);
    --ink-muted: var(--c-darkgray);
    --accent: var(--c-pink);
    --accent-ink: var(--c-black);
    --rule: var(--c-black);
    /* fonts: Latin first, then Simplified Chinese, then generic */
    --font-display: 'Segoe UI', 'Helvetica', 'Arial', 'Noto Sans SC', system-ui, sans-serif;
    --font-body: 'Segoe UI', 'Helvetica', 'Arial', 'Noto Sans SC', system-ui, sans-serif;
    --font-label: 'Segoe UI', 'Helvetica', 'Arial', 'Noto Sans SC', system-ui, sans-serif;
    /* type scale, stage px */
    --size-display: 132px;
    --size-title: 80px;
    --size-subtitle: 40px;
    --size-body: 30px;
    --size-label: 24px;
    --size-caption: 24px;
    --weight-display: 900;
    --weight-title: 900;
    --weight-body: 500;
    --leading-display: 1.05;
    --leading-title: 1.1;
    --leading-body: 1.6;
    --tracking-display: -0.02em;
    --tracking-title: -0.01em;
    --label-transform: uppercase;
    --label-tracking: 0.08em;
}
deck-stage h1, deck-stage h2 { text-transform: uppercase; }
deck-stage .eyebrow { font-weight: 800; color: var(--ink); }
deck-stage .card { padding: 32px; border: 4px solid var(--ink); background-color: var(--c-white); box-shadow: 8px 8px 0 var(--ink); }
deck-stage .card.pink { background-color: var(--c-pink); }
deck-stage .card.green { background-color: var(--c-green); }
deck-stage .label { display: inline-block; align-self: flex-start; padding: 8px 19px; background-color: var(--c-black); color: var(--c-white); font-family: var(--font-label); font-size: var(--size-label); font-weight: 800; line-height: 1.2; letter-spacing: 0.08em; text-transform: uppercase; border-radius: 0; }
/* on a CTA or action list row: class="arrow-prefix" */
deck-stage .arrow-prefix::before { content: "\2192\00a0"; font-weight: 900; }
/* the 80px x 4px black rule stub beside a label or between blocks */
deck-stage .line-h { width: 80px; height: 4px; background-color: var(--c-black); }
/* a logo or feature mark: a 1-3 character glyph in a bordered white square */
deck-stage .icon-box { display: flex; align-items: center; justify-content: center; flex: none; width: 64px; height: 64px; border: 4px solid var(--ink); background-color: var(--c-white); box-shadow: 4px 4px 0 var(--ink); font-family: var(--font-display); font-size: var(--size-body); font-weight: 900; line-height: 1; }
/* a huge faint numeral (or opening quote mark) at the top of a card, above its title */
deck-stage .decorative-numeral { font-family: var(--font-display); font-size: var(--size-display); font-weight: 900; line-height: 1; letter-spacing: -0.04em; color: var(--ink); opacity: 0.2; }
```


## Overview

Raw Grid is a **neobrutalist presentation system** built on a single structural premise: **4px solid black borders are the layout**. There are no margins between regions, no gaps between cells, no rounded corners, no gradients. When two regions meet, a 4px black line separates them — that line is the entire grid system.

The typeface choice is deliberately non-decorative. The system uses the **native system sans-serif stack** (`Segoe UI, system-ui, -apple-system, Helvetica, Arial, sans-serif`) — no Google Fonts, no web fonts, no licensing. Display text runs at weight 900 in strict uppercase with tight negative letter-spacing. Body text runs at weight 500 in sentence case. The visual contrast between heavy uppercase display and light sentence-case body is the typographic rhythm of the system. The choice of system fonts is itself an aesthetic statement: it reads as "this is software, not a print artifact" — the digital-native counterpart to the printed-zine aesthetic of most brutalist systems.

The palette has six tokens but functions in four roles. **White** (`{colors.white}`) is the canvas. **Black** (`{colors.black}`) is the structure: borders, headlines, body text, label fills, shadow color. **Pink** (`{colors.pink}` — a muted blush #F2D4CF) and **green** (`{colors.green}` — a sage celadon #E5EDD6) are the accent surfaces — warm and cool counterparts, never used on text, always used as region fills. **Gray** (`{colors.gray}` — #F5F5F5) is the neutral fill for table zebra-striping and tertiary surfaces. The pastels are pale enough that black text remains fully legible on them, which is essential: the system never inverts text color over accent surfaces.

Depth is entirely **hard offset shadow** at 8px and 4px offsets in solid black with zero blur. No `rgba(...)`, no `0 4px 12px`. Either the shadow is hard-edged solid black or there is no shadow at all.

**Density philosophy: medium.** The system uses borders to wall off regions cleanly, but each region holds restrained content — typically one display element paired with one body paragraph, or one stat paired with one caption. The borders are loud (4px solid black, no compromise); the content within each region is quiet. A slide that feels broken in this system is one where a region is *empty* or *over-stuffed*; the correct density is one substantive element per bordered region.

**Key Characteristics:**
- White (`{colors.white}`) canvas with 4px solid black (`{colors.black}`) borders dividing every region. No gaps between cells — borders meet edge-to-edge.
- System sans-serif at weight 900 uppercase for all display type; weight 500 sentence case for all body type.
- Hard offset shadows at 8px (cards) and 4px (icon boxes) in solid black, no blur, ever.
- Two muted pastel accent surfaces — blush pink and sage green — used as region fills, never as text colors.
- A signature black-pill `label` component (`{components.label}`) — white uppercase text in a small black rectangle — appears as the universal section tag.
- Oversized decorative numerals (`{components.decorative-numeral}`) at 0.2 opacity sit at the top of a card as wallpaper.
- An arrow glyph (→ with non-breaking space) prepended via `::before` on CTAs and action list items.
- No rounded corners anywhere in the system. Every shape is a strict rectangle, square, or circle.
- The system loads zero external fonts; rendering is identical in any browser with default fonts available.

## Colors

### Palette
- **Black** (`{colors.black}` — #0A0A0A): The structural color. All borders, all headline text, all body text, all label fills, all shadow values. Slightly softer than pure #000000 but reads as black at any reasonable size.
- **White** (`{colors.white}` — #FFFFFF): The canvas. Used as the default slide background, the default card background, and the text color inside black surfaces (labels, table headers, the dark stat tile).
- **Pink** (`{colors.pink}` — #F2D4CF): Muted blush. The warm accent surface — region backgrounds, card fills (`.card.pink`), bar fills. The pastel saturation keeps black text fully legible without inversion.
- **Green** (`{colors.green}` — #E5EDD6): Sage celadon. The cool accent surface — region backgrounds, card fills (`.card.green`), bar fills, alternating cards. Always paired with pink as the two halves of the accent system; rarely appear without each other in the same composition.
- **Gray** (`{colors.gray}` — #F5F5F5): Off-white neutral. Used for table zebra-stripe rows and tertiary backgrounds where a region needs separation from white without committing to a colored accent.
- **Dark Gray** (`{colors.darkgray}` — #333333): The muted text color (the Theme CSS `--ink-muted` role), for captions, sources and the slide counter: de-emphasized text that needs to read softer than pure black.

### Defaults
- **Default surface background**: `{colors.white}`.
- **Default headline color**: `{colors.black}` — always. Headlines never appear in pink, green, or gray; only in black (on light surfaces) or white (on the black surface).
- **Default body text color**: `{colors.black}`.
- **Default border color**: `{colors.black}` — always.
- **Default accent surface for warm regions**: `{colors.pink}`.
- **Default accent surface for cool regions**: `{colors.green}`.
- **Default neutral fill for tertiary regions**: `{colors.gray}`.
- **Default text color on `{colors.black}` surfaces**: `{colors.white}` — the only color inversion in the system.

The accent surfaces (pink, green) are interchangeable — neither has a fixed semantic role (e.g., pink is not "warning" and green is not "success"). Use whichever color contrast best serves the composition. When two accent regions appear adjacent, pair pink with green for warm/cool balance rather than doubling on one color.

## Typography

### Font Family
The entire system runs on the **native system sans-serif stack**: `Segoe UI, system-ui, -apple-system, Helvetica, Arial, sans-serif`. No web fonts are loaded. This is intentional — the digital-native aesthetic depends on the type rendering in the user's actual system font, not a downloaded display face. The result is consistent only in spirit, not in exact letterform: a macOS render will look slightly different from a Windows render, and that variability is acceptable inside the system's tolerance.

The weight axis is the entire expressive tool. Display text uses weight 900 (the heaviest), titles use 800, subtitles use 700, body uses 500, with no italic variants and no alternate faces. The contrast between weight 900 uppercase and weight 500 sentence case is the system's primary typographic rhythm.

### Display and Numerical Scale

Each role takes a size from the Theme CSS scale.

| Token | Size on the stage | Weight | Tracking | Use |
|---|---|---|---|---|
| `{typography.number}` | the metric layout's `.big-number` (1.6 × `--size-display`) | 900 | -0.04em | Hero numerical stat |
| `{typography.display}` | `--size-display` (132px) | 900 | -0.02em | Section-opening or cover display |
| `{typography.number-lg}` | `--size-display` (132px) | 900 | -0.02em | Large decorative or featured numeral (`{components.decorative-numeral}`) |
| `{typography.headline}` | `--size-title` (80px) | 900 | -0.01em | Primary slide headline (h2) |
| `{typography.number-md}` | `--size-title` (80px) | 900 | -0.02em | Stat tile numeral (a card's `.card-figure`) |
| `{typography.title}` | `--size-subtitle` (40px) | 800 | 0.01em | Region or card title (h3) |
| `{typography.subtitle}` | `--size-body` (30px) | 700 | 0.04em | Intra-region heading |
| `{typography.body}` | `--size-body` (30px) | 500 | 0 | Paragraph body |
| `{typography.caption}` | `--size-caption` (24px) | 700 | 0.08em | Caption, fine print, footnote |
| `{typography.label-text}` | `--size-label` (24px) | 800 | 0.08em | Text inside black label pills |

### Defaults
- **Default size for a primary slide headline**: `{typography.headline}` at `--size-title` (80px).
- **Default size for a cover or opening display**: `{typography.display}` at `--size-display` (132px).
- **Default size for paragraph body**: `{typography.body}` at `--size-body` (30px).
- **Default size for any inline label or caption**: `{typography.caption}` at `--size-caption` (24px).
- **Default weight for any display element**: 900.
- **Default weight for any body element**: 500.
- **Default size for a hero numerical figure**: `{typography.number}`, the metric layout's `.big-number`.

When unsure, reach for `{typography.headline}` for the slide's primary text moment, not `{typography.title}` (which is for region-level headings within a slide).

### Signature Treatments
These treatments are **non-optional whenever the corresponding element type is used**:

- **Every display, headline, title, and subtitle element is uppercase.** Sentence-case display type does not exist in this system. If text is `{typography.display}`, `{typography.headline}`, `{typography.title}`, or `{typography.subtitle}`, it must be uppercase.
- **Every body element is sentence case.** Never uppercase a `{typography.body}` element — the uppercase/sentence-case contrast between display and body is the system's typographic signal.
- **Every display element uses negative letter-spacing.** Display (–0.02em), headline (–0.01em), number (–0.04em). Display type with default tracking reads as untreated; the negative tracking is what gives the type its compressed, brutalist density.
- **Every caption and label uses positive letter-spacing of at least 0.06em.** Caption and label glyphs without tracking read as code, not editorial.
- **All numerical figures use weight 900 with negative letter-spacing.** Even a stat tile's numeral at `--size-title` (80px) follows the display-weight convention.

### Typography Principles
The weight 900 + uppercase + negative tracking combination is the system's primary "voice." Switching any of those three properties (e.g., using weight 700 uppercase, or weight 900 sentence case) reads as a different design system. Weight 800 is reserved for `{typography.title}` and labels; weight 700 is for `{typography.subtitle}` and `{typography.caption}`; weight 500 is for body. Do not use intermediate weights (400, 600) — the weight ladder is fixed.

Italic is not used anywhere in the system. Underline is not used. The only emphasis mechanism is weight contrast.

## Layout

### Canvas System
The deck stage scales, navigates and prints the slides; draw none of this.

### Padding and Gap Scale
| Space | Stage value | Use |
|---|---|---|
| `--pad-x` / `--pad-y` | 120px / 96px | Outer slide padding |
| card padding | 32px | Inside a `.card` or a bordered region |
| label pill padding | 8px × 19px | Inside the black `{components.label}` |
| `--gap` | 32px | The gap between a slide's blocks |

### Border-as-Layout Principle
The defining structural pattern: **regions are separated by 4px solid black borders, not by gaps**. When a slide is divided into a 2-column grid, the two columns share a 4px black vertical border between them and the cells meet that border directly — no `gap` property, no margin. When a header band sits above a content area, a 4px black horizontal line separates them and both regions abut the line. This is the system's most distinctive structural choice.

Internal padding within a region (32px, as in a `.card`) provides the breathing room inside cells. Gaps between cells do not exist.

## Depth and Elevation

### Hard Offset Shadow (Only Technique)
The system uses exactly two shadow values:
- **`{shadows.default}`** = `8px 8px 0 {colors.black}` — the standard hard offset shadow for elevated elements (every `.card`, primary callouts).
- **`{shadows.small}`** = `4px 4px 0 {colors.black}` — the lighter offset for smaller elevated elements (the `{components.icon-box}`).

Both shadows are **solid black, zero blur, fixed offset bottom-right**. There is no shadow variation by color, no blurred drop shadow, no soft elevation. An element either casts a hard offset shadow or it casts no shadow.

### Border-Based Depth
Most of the system's apparent "depth" actually comes from borders, not shadows. A 4px solid black border around a card on a colored background reads as elevated regardless of whether the card carries a shadow. Use shadow only when an element needs to feel "lifted off" the surface beneath it — typically a card that overlaps or floats above its containing region.

### Decorative Wallpaper (Atmospheric Depth)
A signature treatment: an oversized numeral (`{components.decorative-numeral}`: a step number, a card ordinal, or an opening quote mark) at `--size-display` (132px) and 0.2 opacity, placed first in a card as decorative wallpaper. The numeral fills the upper portion of the region, and the actual title follows it at full opacity. This creates a layered effect — content over decoration — without any z-index trickery.

## Shapes and Treatment

### Border Radius
| Value | Use |
|---|---|
| 0 | Everything except circles |
| 50% (circle) | Donut chart shapes only |

The system has **no rounded corners**. Cards, buttons, labels, icon boxes, stat tiles, table cells, image frames — all strict rectangles or squares. The only round shape is the SVG donut chart, which is a circle by geometric necessity.

### Border Weights
- **4px solid `{colors.black}`** — the universal border. Used on every structural division: region separators, card outlines, table cells, icon boxes, chart bars, stat tile borders. Never thinner, never thicker, never colored, never dashed. The `{components.line-h}` rule stub (80px × 4px) has the same weight.
- **4px solid `{colors.white}`** — used only on an image frame inside a black region (inverted border treatment for white-on-black contexts).

### Decorative Element Types

**Black label pill** — A small black rectangle containing white uppercase text at `--size-label` (24px) / weight 800 / 0.08em letter-spacing, with 8px × 19px padding. The system's universal section tag, fiscal-year marker, or status chip. May be prepended with the `{components.arrow-prefix}` for CTA variants.

**Horizontal rule stub** — An 80px × 4px solid black rectangle (`{components.line-h}`) used as an inline visual separator or accent next to a label. Functions as a "section break" mark in editorial layouts.

**Icon box** — A 64px × 64px white square (`{components.icon-box}`) with a 4px black border and a 4px hard shadow, containing a 1–3 character glyph (initials, Roman numeral, single letter) at `--size-body` (30px) weight 900. Used as logo marks and feature icons.

**Decorative oversized numeral** — A large numeric character (`{components.decorative-numeral}`, typically a step number or section ordinal) at weight 900 and 0.2 opacity, first in a card. Sits above the card's actual content as wallpaper.

**Stat tile** — A `.card` whose `.card-figure` (`{typography.number-md}`, `--size-title` 80px) sits above a short caption at `--size-caption` (24px). Background white, pink (`.card.pink`) or green (`.card.green`).

**Arrow-prefixed text** — Text elements (CTAs, action list rows) get a `→` (U+2192) prepended via `::before` with a non-breaking space (`{components.arrow-prefix}`), indicating action. This is the system's action signal.

**Charts** — A slide draws its charts in its own CSS or SVG from the same parts: 4px black outlines with a white interior, fills in pink, green or black (white text on black), value labels inside the fill at `--size-label` (24px) weight 800, and square corners everywhere except a donut ring.

## Do's and Don'ts

### Do
- Use 4px solid black borders on every structural division. The border weight is the system's identity — thinner reads as generic web app, thicker reads as broken.
- Set headline color to `{colors.black}` by default. Headlines in pink, green, or gray do not exist in this system.
- Pair pink and green as opposites when two accent surfaces appear together — warm with cool, never two pinks or two greens adjacent.
- Apply uppercase + negative letter-spacing + weight 900 together on every display element. The three traits are inseparable — using them individually loses the brutalist character.
- Use the black label pill (`{components.label}`) as the universal section tag. It is the system's most distinctive small component and should appear generously.
- Use the arrow-prefix (`→ + nbsp`) on every CTA and action list row. It is the system's action signal.
- Render shadows as `8px 8px 0 {colors.black}` or `4px 4px 0 {colors.black}`. There are only two shadow values — pick one.
- Place an oversized decorative numeral (`{components.decorative-numeral}`) at 0.2 opacity at the top of cards that have a numerical identity (step number, ordinal, quote mark). The wallpaper-numeral pattern is a system signature.
- Let borders touch directly. Two regions meeting at a 4px black line is correct; a gap between them is wrong.
- Use weight 500 sentence case for body and weight 900 uppercase for display. The contrast between the two is the typographic rhythm.

### Don't
- Don't load any web fonts. The system runs on the native sans-serif stack — Segoe UI / system-ui / Helvetica. Adding Google Fonts breaks the digital-native aesthetic.
- Don't round any corner. Cards, buttons, labels, icon boxes — all strict rectangles. Border-radius is permitted only for circles (the donut chart).
- Don't use blurred shadows. `0 4px 12px rgba(0,0,0,0.1)` does not exist here. Either an 8px/4px hard solid black offset or nothing.
- Don't use color on borders. All structural borders are black. A colored border breaks the system.
- Don't use intermediate font weights (400, 600). The weight ladder is fixed at 500 / 700 / 800 / 900.
- Don't use italic or underline. The only emphasis mechanism is weight contrast.
- Don't put display-weight text in sentence case. Uppercase is non-negotiable on display, headline, title, subtitle, and caption tokens.
- Don't introduce a third accent surface color. Pink and green are the only accent surfaces. Adding a yellow or blue card breaks the warm/cool pairing system.
- Don't use gap properties between border-divided regions. Regions meet at borders; they do not have margins between them.
- Don't invert text color over pink, green, or gray surfaces. The pastels are designed for black text on top — inverted treatments only apply to the `{colors.black}` surface.

## On the Stage

The deck stage scales, navigates and prints the slides; draw none of this. Hover states have no place on a slide.

## CJK & International Content

### Recommended Chinese Pairing

| Role | Latin | Chinese | Weight mapping |
|---|---|---|---|
| Display / Headline / Title / Subtitle | Segoe UI / system-ui (900) | **思源黑体 Noto Sans SC** | 900 |
| Body / Caption / Label | Segoe UI / system-ui (500–800) | **思源黑体 Noto Sans SC** | 500 (body), 700–800 (caption / label) |

### Mixed-Content Strategy

**Strategy A — single CJK family across the entire system.** Raw Grid is intentionally a one-family system: every weight (900 / 800 / 700 / 500) comes from the same Latin stack. Mirroring that with a single CJK family — Noto Sans SC — preserves the system's most defining property: typographic uniformity. Because the Latin stack is `system-ui` (Segoe UI on Windows, San Francisco on macOS), pairing with a single high-quality CJK web font keeps the rendering as close to "system-native" as the digital-native aesthetic demands. Using two CJK families would fracture the neobrutalist monoculture.

### Loading

The font links of this system. Copy them into the deck's `<head>` unchanged
(`shared/html-template.md`); the renderer caches and inlines them. They load every Latin and
Simplified Chinese family the Theme CSS names.

```html
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link href="https://fonts.googleapis.com/css2?family=Noto+Sans+SC:wght@500;700;800;900&display=swap" rel="stylesheet">
```

### Universal CJK Adjustments

- Line-height: body 1.75–1.85, display 1.15–1.25
- Letter-spacing: 0 on CJK
- Text-transform: no uppercase on CJK
- Full-width punctuation
- No period on display headlines
- Pangu spacing (盘古之白): `使用 Claude` not `使用Claude`
- One font per sentence

### Aesthetic Notes for This System

- **The negative tracking that defines the Latin display voice does not transfer.** Set `letter-spacing: 0` on every CJK display element. Noto Sans SC at weight 900 already reads as dense and brutalist; negative tracking will jam glyphs together and read as a rendering bug, not as a design choice.
- **Uppercase is the entire Latin display voice — and it does not exist in Chinese.** Compensate by leaning harder on the weight contrast (900 display vs. 500 body) and on the label pill's white-on-black inversion. The brutalist density comes from the weight ladder, not from case.
- **The black label pill (`{components.label}`) survives the translation beautifully.** A 2–4 character Chinese label (品牌, 信号源, 第四季度) in Noto Sans SC 800 reads as more compact and arguably more striking than the English equivalent.
- **Decorative oversized numerals at 0.2 opacity should stay Latin** (Arabic numerals look correct in this system; full-width Chinese numerals 零一二三 do not carry the same wallpaper-numeral signal).
- **The arrow-prefix (`→`) renders identically in CJK contexts** and is the right action signal for both languages.

### Known CJK Gap

Raw Grid's whole aesthetic argument is "this is the user's actual system font, not a downloaded display face." Loading Noto Sans SC technically violates that purity — but there is no acceptable substitute. macOS ships PingFang SC and Windows ships Microsoft YaHei, but the two render at noticeably different weights at "900," and the digital-native aesthetic depends on weight 900 reading consistently. Noto Sans SC is the smallest acceptable concession to web fonts; treat it as the one exception to the no-web-fonts rule, only for CJK content.

## Iteration Guide

1. Any new structural region uses a 4px solid black border to separate from its neighbor. Never use a gap or a margin between regions — borders are the separators.
2. Any new card or panel inherits the bordered-rectangle pattern of `.card`: 4px solid black border, square corners, 32px padding, an 8px hard shadow, background white, pink or green.
3. Any new headline uses `{typography.headline}` (or `{typography.display}` for cover-level moments) in `{colors.black}` with uppercase. Don't reach for `{typography.title}` for the primary moment — that's a sub-headline.
4. Any new label or chip uses the `{components.label}` pattern: black background, white uppercase text at `--size-label` (24px) / weight 800 / 0.08em.
5. Any new numerical figure follows the weight-900 + negative-tracking convention. Stat tiles use `{typography.number-md}` (a `.card-figure`); hero stats use `{typography.number}` (a `.big-number`).
6. Any new accent surface picks pink or green based on warm/cool need. Don't introduce a third color.
7. Any new CTA gets the `→` arrow prefix and, if elevated, an `8px 8px 0 {colors.black}` shadow.
8. If a card needs a "personality" element, add an oversized decorative numeral (`{components.decorative-numeral}`) at 0.2 opacity rather than a graphic or icon. The wallpaper-numeral treatment is the system's signature decorative move.
9. Tables follow the bordered-cells + gray zebra-stripe + black-header pattern, drawn in the slide's own CSS. Don't restyle them — the brutalist table aesthetic is part of the system identity.

## Known Gaps

- Dark gray (#333333) is the Theme CSS `--ink-muted` role: captions, sources and the slide counter. Use it nowhere else.
- The system loads no external fonts — the rendered letterforms will differ between operating systems. macOS renders system-ui as San Francisco, Windows renders Segoe UI, Linux renders whatever sans-serif is configured. This visual inconsistency is by design but is worth noting.
- A chart has no Theme CSS class: a slide draws it in its own CSS or SVG (for a donut, `stroke-dasharray` values computed from the segment percentages), from the parts under § Shapes and Treatment.
