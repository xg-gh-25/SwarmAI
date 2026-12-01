---
version: alpha
name: Capsule
register: playful
description: A playful editorial system built on pill-shaped containers, a sun-bleached cream canvas, and a nine-color candy palette. Bodoni Moda serif headlines pair with Space Grotesk body to suggest a literary magazine that took a holiday at a 1970s ice-cream parlor. Every container that holds text is a pill (fully rounded, 999px radius) outlined with a 2px ink stroke, casting a soft 4-12px offset shadow. The aesthetic is "Memphis-meets-editorial" — confident typography, generous bordered shapes, and decorative floating pills as atmospheric wallpaper.

colors:
  cream: "#F5F5F0"
  ink: "#1A1A1A"
  outline: "#1E1E1E"
  white: "#FFFFFF"
  coral: "#E85D4E"
  lime: "#C4D94E"
  lavender: "#C5B5E0"
  sky: "#8BB4F7"
  violet: "#A06CE8"
  yellow: "#F2D160"
  peach: "#F5B895"
  mint: "#A8E6CF"
  shadow: "rgba(26, 26, 26, 0.08)"

color-aliases:
  bg: cream
  fg: ink
  outline: outline                  # same hue family as ink; reserved for stroke role

typography:
  display:
    fontFamily: "Bodoni Moda, serif"
    fontWeight: 800
    lineHeight: 0.9
    letterSpacing: -0.02em
  closing-display:
    fontFamily: "Bodoni Moda, serif"
    fontWeight: 800
    lineHeight: 0.95
    letterSpacing: -0.03em
  headline:
    fontFamily: "Bodoni Moda, serif"
    fontWeight: 700
    lineHeight: 1.05
    letterSpacing: -0.02em
  section-headline:
    fontFamily: "Bodoni Moda, serif"
    fontWeight: 700
    lineHeight: 1.05
    letterSpacing: -0.01em
  quote-display:
    fontFamily: "Bodoni Moda, serif"
    fontWeight: 600
    lineHeight: 1.35
    letterSpacing: -0.01em
  card-headline:
    fontFamily: "Bodoni Moda, serif"
    fontWeight: 700
    lineHeight: 1.1
  stat-number:
    fontFamily: "Bodoni Moda, serif"
    fontWeight: 800
    lineHeight: 1
    letterSpacing: -0.03em
  orbit-numeral:
    fontFamily: "Bodoni Moda, serif"
    fontWeight: 700
    lineHeight: 1
  body:
    fontFamily: "Space Grotesk, sans-serif"
    fontWeight: 400
    lineHeight: 1.6
  body-sm:
    fontFamily: "Space Grotesk, sans-serif"
    fontWeight: 400
    lineHeight: 1.55
  subtitle:
    fontFamily: "Space Grotesk, sans-serif"
    fontWeight: 400
    lineHeight: 1.4
    letterSpacing: 0.15em
    textTransform: uppercase
  pill-text-md:
    fontFamily: "Space Grotesk, sans-serif"
    fontWeight: 600
    lineHeight: 1
    letterSpacing: 0.12em
    textTransform: uppercase
  pill-text-sm:
    fontFamily: "Space Grotesk, sans-serif"
    fontWeight: 600
    lineHeight: 1
    letterSpacing: 0.1em
    textTransform: uppercase
  label:
    fontFamily: "Space Grotesk, sans-serif"
    fontWeight: 500
    lineHeight: 1
    letterSpacing: 0.1em
    textTransform: uppercase
  mini-label:
    fontFamily: "Space Grotesk, sans-serif"
    fontWeight: 500
    lineHeight: 1
    letterSpacing: 0.08em
    textTransform: uppercase



components:
  pill:
    borderRadius: 999px
    border: "2px solid {colors.outline}"
    padding: "10px 26px"
    boxShadow: "4px 4px 0 {colors.shadow}"
    fontFamily: "Space Grotesk, sans-serif"
    fontWeight: 500
    letterSpacing: 0.02em
    whiteSpace: nowrap
    description: "The universal container shape. Any small text container (chip, tag, title pill, statement highlight, diagram node) is a pill with a 2px outline. Background can be any palette accent or white."
  card:
    background: "{colors.white}"
    border: "2px solid {colors.outline}"
    borderRadius: 32px
    padding: 36px
    boxShadow: "8px 8px 0 {colors.shadow}"
    description: "The larger content block: a softly squared pill (32px radius rather than full round), white by default, always shadowed. Stat tiles are cards too. The lime, lavender and sky variants fill it with an accent."
  bar-track:
    height: 44px
    background: "{colors.cream}"
    border: "2px solid {colors.outline}"
    borderRadius: 999px
    overflow: hidden
    description: "Horizontal bar chart track shaped as a pill. Fills use the candy palette."
  bar-fill:
    height: "100%"
    borderRadius: 999px
    borderRight: "2px solid {colors.outline}"
    description: "Inner bar pill with the value label printed at right edge inside the fill."
  accent-line:
    width: 60px
    height: 4px
    background: "{colors.coral}"
    borderRadius: 999px
    description: "Pill-shaped 60x4 accent rule under a headline. Default color coral."
  card-icon:
    width: 60px
    height: 60px
    borderRadius: "50%"
    border: "2px solid {colors.outline}"
    fontFamily: "Bodoni Moda, serif"
    fontWeight: 700
    description: "Circular pill icon (60px) used as a card mark or a step marker. Background is an accent color; contains a 1-3 character Roman numeral, letter or step number."
  visual-frame:
    border: "2px solid {colors.outline}"
    borderRadius: 32px
    boxShadow: "12px 12px 0 {colors.shadow}"
    description: "Large image/illustration frame: a softly squared pill (32px radius) with the thicker 12px offset shadow, filled with a lavender, sky and mint gradient."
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
/* Capsule: Theme CSS for the 1920x1080 deck stage. Paste it whole into src/shared.css
   after shared/viewport-base.css (shared/html-template.md). */
:root {
    /* palette */
    --c-cream: #F5F5F0;
    --c-ink: #1A1A1A;
    --c-outline: #1E1E1E;
    --c-white: #FFFFFF;
    --c-coral: #E85D4E;
    --c-lime: #C4D94E;
    --c-lavender: #C5B5E0;
    --c-sky: #8BB4F7;
    --c-violet: #A06CE8;
    --c-yellow: #F2D160;
    --c-peach: #F5B895;
    --c-mint: #A8E6CF;
    --c-shadow: rgba(26, 26, 26, 0.08);
    /* roles read by viewport-base.css */
    --stage-bg: var(--c-cream);
    --slide-bg: var(--c-cream);
    --ink: var(--c-ink);
    --ink-muted: rgba(26, 26, 26, 0.68);
    --accent: var(--c-coral);
    --rule: var(--c-outline);
    /* fonts: Latin first, then Simplified Chinese, then generic */
    --font-display: 'Bodoni Moda', 'ZCOOL XiaoWei', serif;
    --font-body: 'Space Grotesk', 'Noto Sans SC', sans-serif;
    --font-label: 'Space Grotesk', 'Noto Sans SC', sans-serif;
    /* type scale, stage px */
    --size-display: 144px;
    --size-title: 80px;
    --size-subtitle: 44px;
    --size-body: 30px;
    --size-label: 24px;
    --size-caption: 24px;
    --weight-display: 800;
    --weight-title: 700;
    --weight-body: 400;
    --leading-display: 0.95;
    --leading-title: 1.05;
    --leading-body: 1.6;
    --tracking-display: -0.02em;
    --tracking-title: -0.02em;
    --label-transform: uppercase;
    --label-tracking: 0.12em;
}
deck-stage .pill { align-self: flex-start; padding: 10px 26px; border: 2px solid var(--c-outline); border-radius: 999px; background-color: var(--c-white); box-shadow: 4px 4px 0 var(--c-shadow); }
deck-stage .card { padding: 36px; border: 2px solid var(--c-outline); border-radius: 32px; background-color: var(--c-white); box-shadow: 8px 8px 0 var(--c-shadow); }
deck-stage .card.lime { background-color: var(--c-lime); }
deck-stage .card.lavender { background-color: var(--c-lavender); }
deck-stage .card.sky { background-color: var(--c-sky); }
deck-stage .accent-line { width: 60px; height: 4px; border-radius: 999px; background-color: var(--c-coral); }
deck-stage .card-icon { display: flex; align-items: center; justify-content: center; flex: none; width: 60px; height: 60px; border: 2px solid var(--c-outline); border-radius: 50%; background-color: var(--c-coral); font-family: var(--font-display); font-size: var(--size-label); font-weight: 700; color: var(--c-ink); }
deck-stage .bar-track { height: 44px; border: 2px solid var(--c-outline); border-radius: 999px; background-color: var(--c-cream); overflow: hidden; }
deck-stage .bar-fill { display: flex; align-items: center; justify-content: flex-end; height: 100%; padding: 0 18px; border-right: 2px solid var(--c-outline); border-radius: 999px; background-color: var(--c-coral); font-family: var(--font-label); font-size: var(--size-label); font-weight: 600; }
deck-stage .visual-frame { border: 2px solid var(--c-outline); border-radius: 32px; background-image: linear-gradient(135deg, var(--c-lavender), var(--c-sky), var(--c-mint)); box-shadow: 12px 12px 0 var(--c-shadow); }
```


## Overview

Capsule is a **playful editorial system** whose defining structural premise is the **pill**: every text container is a pill, every icon is a pill, every bar is a pill, every node in a diagram is a pill. The fully rounded 999px radius of `.pill` applies to virtually all small elements, with larger panels (`.card`, `.visual-frame`) softening to a 32px radius. Combined with the 2px ink outline that wraps every shape, the result is a system where containers feel inflated, friendly, and graphically distinct — a nod to Memphis design and late-70s ice-cream-parlor signage without abandoning editorial discipline.

The typeface stack is a deliberate two-face conversation. **Bodoni Moda** — a high-contrast didone serif — carries every display moment, every section headline, every stat numeral, every card title, every quote. Bodoni's tall capitals and thin-thick stroke contrast give the headlines their editorial weight and a touch of fashion-magazine glamour. **Space Grotesk** — a contemporary geometric sans — carries every body paragraph, every label, every pill text, every subtitle. The serif/grotesk pairing creates the system's primary typographic rhythm: glamorous serif statements + clean grotesk supporting structure.

The palette runs nine colors plus three neutrals. The canvas is `{colors.cream}` — a warm sun-bleached off-white that signals "magazine paper" rather than "screen white." The ink is `{colors.ink}`, used for body text, headlines, and the universal outline. The seven candy accents — `{colors.coral}`, `{colors.lime}`, `{colors.lavender}`, `{colors.sky}`, `{colors.violet}`, `{colors.yellow}`, `{colors.peach}`, plus `{colors.mint}` — are interchangeable. They fill pills, color stat numbers, fill bar charts, and float as decorative atmosphere. There is no semantic mapping: no color means "warning," none means "success." Each accent is chosen for compositional balance, not meaning.

Depth comes from **soft hard-offset shadows** at 4px, 8px and 12px in a low-opacity ink color (`{colors.shadow}` = `rgba(26, 26, 26, 0.08)`). Unlike a true brutalist shadow, these are slightly transparent — they read as "lifted" rather than "stamped." Combined with the 2px outline, every pill feels like it's floating just above the cream canvas. There is no use of blurred drop shadows; the offset is always solid, always to the bottom-right.

**Density philosophy: medium-high atmospheric.** Capsule slides feel populated. The system is built around the idea that decorative floating pills should orbit the actual content as wallpaper — small colored pills tilted at 5–25° rotations across the slide background, each containing a single uppercase word. These atmospheric pills are non-functional; they are typographic confetti. A correctly composed slide pairs one or two substantive content blocks (a card, a stat grid, a diagram) with 5–8 floating decorative pills around the edges. A slide that feels broken in Capsule is one with empty corners or unrelieved cream space — the candy palette wants to participate even where the content doesn't strictly require it.

**Key Characteristics:**
- Universal pill geometry — a 999px radius for small containers, 32px for larger cards/frames.
- 2px solid `{colors.outline}` stroke wraps every pill, icon, and card.
- Bodoni Moda serif for every display/headline/stat; Space Grotesk sans for every body/label/pill text.
- Sun-bleached cream canvas `{colors.cream}`, kept flat; the candy fills and floating pills supply the atmosphere.
- Hard-offset shadows in low-opacity ink (`{colors.shadow}`) at 4/8/12px offsets, always solid, always bottom-right.
- Nine-color candy accent palette used interchangeably — no semantic mapping.
- Decorative floating pills tilted at 5–25° rotations populate slide backgrounds as atmospheric wallpaper.
- The slide counter sits at bottom-right in the `.slide-foot`, in the label face.

## Colors

### Canvas & Ink
- **Cream** (`{colors.cream}` — #F5F5F0): The canvas. Warm sun-bleached off-white. Used as default slide background, default bar-track interior, and any neutral region that wants paper warmth without being pure white.
- **Ink** (`{colors.ink}` — #1A1A1A): The primary text color. Used for headlines, body, and (under the alias `outline`) the universal stroke.
- **Outline** (`{colors.outline}` — #1E1E1E): Functionally identical to ink; reserved as the stroke color on every pill, card, icon, and frame for semantic clarity.
- **White** (`{colors.white}` — #FFFFFF): True white. Used as the default fill for cards, stat tiles, diagram nodes, and any pill that needs the highest contrast against the cream canvas. White pills always carry the 2px ink outline.

### Candy Accents
- **Coral** (`{colors.coral}` — #E85D4E): Warm orange-red. The most "voice-y" of the accents; used as a default accent-line color, default `.card-icon` fill on the first card in a sequence, and the most frequent stat-number color.
- **Lime** (`{colors.lime}` — #C4D94E): Vivid chartreuse-green. Pairs well with coral; a frequent stat-number color and the `.card.lime` fill.
- **Lavender** (`{colors.lavender}` — #C5B5E0): Soft lilac-purple. Used as a calming pill fill in headers and as a frequent quote-highlight color.
- **Sky** (`{colors.sky}` — #8BB4F7): Mid-saturation cornflower blue. The default "third accent" — sits comfortably next to coral and lime in a 3-card grid.
- **Violet** (`{colors.violet}` — #A06CE8): Deeper purple. Used when a slide already has lavender as one accent and needs a second purple-family pop.
- **Yellow** (`{colors.yellow}` — #F2D160): Warm marigold. The default fill for title pills, closing pills, and any pill that should read as "important / featured."
- **Peach** (`{colors.peach}` — #F5B895): Pale apricot. The softest accent; used in floating decorative pills and circular decorative spots.
- **Mint** (`{colors.mint}` — #A8E6CF): Pale aqua-green. Used most often inside the linear-gradient visual frame and in lower-emphasis decorative pills.
- **Shadow** (`{colors.shadow}` — `rgba(26, 26, 26, 0.08)`): The universal soft hard-offset shadow color. Never use a different shadow color.

### Defaults
- **Default slide surface**: `{colors.cream}`.
- **Default headline color**: `{colors.ink}` — Bodoni serif headlines are always ink, never colored. Color appears only on stat numerals and inside accent pills.
- **Default body text color**: `{colors.ink}` rendered at opacity 0.6–0.7 to soften it against the cream canvas.
- **Default outline color**: `{colors.outline}` (≈ ink) — 2px on every pill/card/icon, no exceptions.
- **Default card fill**: `{colors.white}`.
- **Default accent-line color**: `{colors.coral}`.
- **Default title-pill fill**: `{colors.yellow}`.
- **Default closing-pill fill**: `{colors.yellow}`.
- **Default first accent in a 3- or 4-accent sequence**: coral → lime → sky → violet (rotated when more colors are needed). The sequence is the system's "Roy G. Biv"; it gives the agent a deterministic order to reach for so the candy palette doesn't feel random.
- **Default decorative pill background opacity**: full saturation (no fading). The floating pills are loud on purpose.

Accent colors have no semantic role. Choose accents based on warm/cool balance and adjacency, not meaning. When three accents appear together, pair a warm (coral/yellow/peach) with a cool (sky/lavender/violet/mint) with a neutral-bright (lime). Avoid placing two same-family accents adjacent (two purples, two greens, two warms).

## Typography

### Font Family
The system runs on a **two-face conversation**: `Bodoni Moda` (serif, weights 400–900, opsz axis) carries every display and headline; `Space Grotesk` (sans, weights 300–700) carries every body, label, and pill text. There is no third face. Both families are loaded from Google Fonts at variable-axis weights.

Bodoni Moda's high contrast and didone modulation give the system its editorial-glamour register; the thin-thick stroke contrast is most pronounced at large sizes, so display weights should always be 700+ to maintain stroke presence. Space Grotesk's geometric grotesque carries clean, modern body — it never tries to compete with the Bodoni headlines.

An inline `<em>` inside a Bodoni headline keeps Bodoni and shifts to italic. A `quote-highlight` inside a Bodoni quote body switches the wrapped word to a pill (Space Grotesk uppercase pill text on a candy fill) for visual emphasis.

### Type Scale

| Token | Size | Family | Weight | Use |
|---|---|---|---|---|
| `{typography.display}` | `--size-display` (144px) | Bodoni Moda | 800 | Largest cover/title display (h1) |
| `{typography.closing-display}` | `--size-display` (144px) | Bodoni Moda | 800 | Conclusive declarative headline on the closing slide |
| `{typography.headline}` | `--size-title` (80px) | Bodoni Moda | 700 | Primary slide headline on split or two-column layouts (h2) |
| `{typography.section-headline}` | `--size-title` (80px) | Bodoni Moda | 700 | Section-opening or centered headline above cards/charts (h2) |
| `{typography.quote-display}` | the quote layout's blockquote size (1.45 x `--size-subtitle`) | Bodoni Moda | 600 | Pull-quote body |
| `{typography.card-headline}` | `--size-subtitle` (44px) | Bodoni Moda | 700 | Card or pillar-block title (h3) |
| `{typography.stat-number}` | `--size-title` (80px) in a stat tile; the metric layout's `.big-number` for a hero figure | Bodoni Moda | 800 | Large numerical stat figure |
| `{typography.orbit-numeral}` | `--size-label` (24px) | Bodoni Moda | 700 | Roman numeral or step number inside a `.card-icon` |
| `{typography.body}` | `--size-body` (30px) | Space Grotesk | 400 | Paragraph body |
| `{typography.body-sm}` | `--size-body` (30px) | Space Grotesk | 400 | Body inside a card: the same size, never smaller |
| `{typography.subtitle}` | `--size-subtitle` (44px) | Space Grotesk | 400 | Uppercase tracked subtitle below a display headline |
| `{typography.pill-text-md}` | `--size-label` (24px) | Space Grotesk | 600 | Text inside title/closing pills |
| `{typography.pill-text-sm}` | `--size-label` (24px) | Space Grotesk | 600 | Text inside small floating decorative pills |
| `{typography.label}` | `--size-label` (24px) | Space Grotesk | 500 | Header tag pills, attribution lines |
| `{typography.mini-label}` | `--size-caption` (24px) | Space Grotesk | 500 | Mini-pill chips in a tag cluster |

### Defaults
- **Default size for the primary section headline**: `{typography.section-headline}` at `--size-title` (80px), the h2 of a content slide.
- **Default size for a cover or opening display moment**: `{typography.display}` at `--size-display` (144px).
- **Default size for paragraph body**: `{typography.body}` at `--size-body` (30px).
- **Default size for any inline label or chip**: `{typography.label}` at `--size-label` (24px).
- **Default weight for any Bodoni display element**: 700 minimum; 800 for the largest display.
- **Default weight for any Space Grotesk body element**: 400.
- **Default size for a hero stat figure**: the metric layout's `.big-number`; a stat inside a tile is `--size-title` (80px).

When unsure, reach for `{typography.section-headline}` for the slide's primary text moment, not `{typography.card-headline}` (which is for block-level titles within a card).

### Signature Treatments
These treatments are **non-optional whenever the corresponding element type is used**:

- **Every display, headline, stat-number, card-headline, and quote-display element is set in Bodoni Moda.** Space Grotesk does not appear in any display role.
- **Every body, subtitle, pill-text, label, and chip element is set in Space Grotesk.** Bodoni does not appear in body or chip roles.
- **Every Bodoni display element uses negative letter-spacing** (-0.01em to -0.03em). Bodoni at large sizes with default tracking reads loose.
- **Every Space Grotesk subtitle, label, pill-text, and chip element is uppercase with 0.08em+ tracking.** The uppercase + tracking is the small-text identity signal.
- **Bodoni headlines are always rendered in `{colors.ink}`, never in a candy color.** Color appears on stat numerals (e.g., `color: {colors.coral}`) but not on serif headlines. The exception is the numeral inside a `.card-icon`, which sits in a colored circular pill but itself remains ink.
- **Every pill element carries the 2px solid outline.** A pill without its 2px ink stroke breaks the system.
- **Every container with a 999px or 32px radius carries either the 2px outline or sits inside an already-outlined parent.** Unoutlined rounded containers do not exist.
- **Every card or elevated pill carries a hard-offset shadow** at 4/8/12px in `{colors.shadow}`. Pills get 4px; cards get 8px; the `.visual-frame` gets 12px.

### Typography Principles
The Bodoni-headline + Space-Grotesk-body pairing is the primary rhythm; switching either face breaks the system. Italic appears only inside pull-quote bodies via the `<em>` tag (Bodoni italic). Underline is not used. Pill-encapsulation is the system's primary emphasis mechanism: wrapping a phrase in a candy-filled pill is the equivalent of bold-italicizing it in a traditional editorial system.

Line-height tightens at scale: `{typography.display}` at 0.9, `{typography.headline}` at 1.05, body at 1.6. The tight display + open body contrast is what gives the system its editorial breathing rhythm.

## Layout

### Canvas
The deck stage scales, navigates and prints the slides; draw none of this. Each slide is the 1920x1080 stage on the cream canvas.

### Padding and Gap Scale
| Token | Value | Use |
|---|---|---|
| `--pad-y` / `--pad-x` | 96px / 120px | Slide outer padding |
| `--gap` | 32px | Standard inter-element spacing; two-column and card-grid gutters are multiples of it |
| card padding | 36px | Inside a `.card` |
| pill padding | 10px 26px | Inside a `.pill` (header tags, chips, title pills) |

### Decorative Pill Wallpaper
A signature: small decorative pills tilted at -20° to +25° rotations are placed absolutely on slide backgrounds as atmospheric typographic confetti. Each is a `.pill` the slide's own CSS positions and rotates, with a single uppercase Space-Grotesk word at `--size-label` (24px) and a candy fill; some are circles (50% radius) instead of capsules. They have no informational role — they are visual atmosphere. Typical count: 5–8 per slide on cover/closing/quote layouts; 0 on dense data layouts.

## Depth and Elevation

### Soft Hard-Offset Shadow
The system's only depth technique is a **solid hard-offset shadow** in low-opacity ink:
- **4px 4px 0** — every `.pill`: small pills, header tags, diagram nodes.
- **8px 8px 0** — every `.card`: pillar-cards, stat tiles, chart container.
- **12px 12px 0** — the `.visual-frame` (the most lifted element in the system).

All shadows use `{colors.shadow}` (`rgba(26, 26, 26, 0.08)`). The opacity is the key distinction from a brutalist hard shadow: at 8% the shadow reads as a soft lift rather than a stamped offset. The offset direction is always bottom-right.

### Outline-Based Depth
Most apparent depth comes from the 2px ink outline that wraps every pill against the cream canvas. The outline does much of the elevation work; the shadow adds the lift on cards and elevated pills.

### Flat Decorative Layer
Decorative floating pills are flat — they cast no shadow. The shadow is reserved for content-bearing containers (cards, stat tiles, diagram nodes, visual frames). This visual rule separates "content" from "atmosphere" at a glance.

## Shapes and Treatment

### Border Radius
| Value | Use |
|---|---|
| 999px (full pill) | All small pills: title pill, closing pill, decorative pills, header tags, mini chips, `.bar-track`, `.bar-fill`, `.accent-line`, quote highlights, diagram nodes |
| 32px | Larger cards: `.card` (pillar-cards, stat tiles, chart container), `.visual-frame` |
| 24px | Inner dashed frame inside the visual frame |
| 50% (circle) | Circular pills: the 60px `.card-icon`, as a card mark or a step marker |
| 0 | The slide itself; the gradient inside a visual frame |

The system has **no sharp-cornered text containers**. Every container that holds text or icon content is rounded.

### Border Weights
- **2px solid `{colors.outline}`** — the universal stroke. Used on every pill, card, icon, frame and bar track.
- **2px dashed `{colors.outline}`** — used only on the inner frame inside the visual-frame component (a decorative interior border indicating "image placeholder").
- **4px solid ink** — used only on the timeline-line that connects sequential step nodes horizontally.

All borders are `{colors.outline}`. Colored borders do not exist in the system.

### Decorative Element Types

**Decorative floating pill** — A small `.pill` or circle in a candy fill, tilted at -20° to +25° rotation, positioned absolutely on the slide background by the slide's own CSS. Contains a single uppercase Space-Grotesk word at `--size-label` (24px). Functions as typographic confetti / atmospheric wallpaper. Five to eight per declarative slide.

**Header tag pill** — A `.pill` in a candy fill (typically lavender), its text at `--size-label` (24px), centered above a section headline. The system's section-tag chip.

**Title pill / closing pill** — A `.pill` in `{colors.yellow}` carrying uppercase Space-Grotesk text. Placed above the largest display headline on cover and closing slides.

**Pillar-card** — A `.card` (32px radius, 2px outline, 8px offset shadow) containing a circular `.card-icon` at the top, a Bodoni `card-headline`, and a Space-Grotesk body paragraph. Used in 3-card and 4-card grids (`.cards`).

**Stat tile** — A `.card` containing a colored Bodoni stat number, an uppercase label, and an `.accent-line` at the bottom. Sits in 3- or 4-column stat grids.

**Bar chart** — A `.bar-track`: a 44px-tall horizontal pill with 2px outline and cream interior. Its fill is a `.bar-fill` child pill in a candy color, its width set inline, with the value label at `--size-label` (24px) printed at the right edge inside the fill.

**Diagram node + connector** — A `.pill` as a flow node, connected to the next node by an ink arrow (a 4px ink rule with a triangular head). Nodes may carry candy fills; arrows are always ink.

**Visual frame** — A `.visual-frame`: a 32px-radius large frame with the 12px offset shadow, filled with a tri-stop linear gradient (lavender → sky → mint). A slide may add a 2px dashed inner border at 24px radius to mark it as an image placeholder. Used for hero visual moments.

**Quote-highlight** — An inline `.pill` in lime or sky with 2px outline, wrapped around a single phrase inside a Bodoni quote body. The system's primary inline emphasis mechanism.

**Accent line** — An `.accent-line`: a 60x4 horizontal pill in `{colors.coral}` used as a sub-headline accent rule.

## Do's and Don'ts

### Do
- Make every text container a pill — 999px radius for small pills, 32px radius for larger cards. The pill geometry is the system's most distinctive single trait.
- Apply the 2px `{colors.outline}` stroke to every pill, card, icon, and frame. The outline is what makes the candy palette read as graphic rather than candy.
- Set every Bodoni display element in `{colors.ink}`, never in a candy color. Color belongs on stat numerals and pill fills, not on serif headlines.
- Use Bodoni Moda for every headline/stat/card title; use Space Grotesk for every body/label/pill. The two-face split is non-negotiable.
- Render shadows as solid hard offsets at 4/8/12px in `{colors.shadow}` (`rgba(26,26,26,0.08)`). Never blur; never re-color.
- Populate slide backgrounds with 5–8 floating decorative pills tilted at -20° to +25° rotations on cover, closing, quote, and other declarative layouts. The wallpaper-pill treatment is a system signature.
- Wrap inline emphasis phrases in `quote-highlight` pills (lime, sky, or another candy) inside Bodoni quote bodies, rather than bolding or italicizing.
- Pair warm + cool accents adjacently: coral with sky, yellow with lavender, peach with mint. Avoid two same-family accents next to each other.

### Don't
- Don't render any text container with sharp corners. Square text containers do not exist in Capsule.
- Don't render a pill, card, or icon without the 2px ink outline. The stroke is the system's identity.
- Don't render Bodoni headlines in a candy color. Headlines are always `{colors.ink}`; color lives on stat numerals and pill fills.
- Don't use blurred drop shadows. The shadow is always solid offset at 4/8/12px in `{colors.shadow}`.
- Don't pair Bodoni with a different sans companion. The Bodoni Moda + Space Grotesk pairing is fixed.
- Don't use uppercase on Bodoni headlines. Bodoni in this system is sentence case (or true title case for proper nouns).
- Don't use sentence case on Space Grotesk subtitles, labels, or pill text. Small Space Grotesk text is always uppercase + 0.08em tracking.
- Don't introduce a tenth accent color. The nine candy accents are the closed palette.
- Don't apply shadows to decorative floating pills. Shadows are reserved for content-bearing containers.
- Don't leave a slide's corners empty on declarative layouts. The cream canvas wants atmospheric pills; bare corners read as broken.

## Stage Behavior

The deck stage scales, navigates and prints the slides; draw none of this.

## CJK & International Content

### Recommended Chinese Pairing

| Role | Latin font | Recommended Chinese pairing | Source |
|---|---|---|---|
| Display / Headline (Bodoni Moda 700–800) | Bodoni Moda | 站酷小薇体 ZCOOL XiaoWei | Google Fonts |
| Body / Pill text (Space Grotesk 400–600) | Space Grotesk | 思源黑体 Noto Sans SC | Google Fonts |

### Mixed-Content Strategy

Use **Strategy A — single-font-stack with fallback**: declare the CJK font *after* the Latin font in the same `font-family` stack so Latin glyphs render in Bodoni Moda / Space Grotesk and CJK glyphs fall through to the Chinese face automatically. One CSS rule per role, no manual class switching.

### Loading

The font links of this system. Copy them into the deck's `<head>` unchanged
(`shared/html-template.md`); the renderer caches and inlines them. They load every Latin and
Simplified Chinese family the Theme CSS names.

```html
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link href="https://fonts.googleapis.com/css2?family=Bodoni+Moda:ital,opsz,wght@0,6..96,400..900;1,6..96,400..900&family=Space+Grotesk:wght@300..700&family=ZCOOL+XiaoWei&family=Noto+Sans+SC:wght@400;500;700;900&display=swap" rel="stylesheet">
```

### Universal CJK Adjustments

- **Line-height**: bump CJK body line-height to ~1.7 (from 1.6) — Hanzi need more vertical breathing than Latin lowercase.
- **Letter-spacing**: zero out `letter-spacing` on Hanzi runs (negative tracking that flatters Bodoni capitals jams Hanzi strokes together). Keep tight tracking only on Latin spans.
- **Text-transform**: drop `text-transform: uppercase` on any pill/label/subtitle when content is Hanzi — Chinese has no case; forcing uppercase does nothing for Hanzi but breaks the rendering of any mixed Latin acronyms inside.
- **Punctuation**: use Chinese full-width punctuation (，。：；「」) for Chinese sentences, half-width (`,.:;""`) for Latin. Never mix half-width punctuation into a Chinese sentence.
- **No period on headlines**: Chinese headline convention omits the terminal 。 — strip it from display strings.
- **Pangu spacing**: insert a thin space (or a regular space) between adjacent Hanzi and Latin/digit runs (e.g. `2026 年`, `AI 产品`). Improves readability of mixed runs.
- **One font per sentence**: don't switch CJK families mid-sentence. Pick ZCOOL XiaoWei *or* Noto Sans SC for a given text run based on its role, never both inside one phrase.

### Aesthetic Notes

ZCOOL XiaoWei is a high-contrast literary serif-leaning Hanzi face whose thin-thick stroke modulation echoes Bodoni Moda's didone register — it gives display headlines the same editorial-glamour weight as the Latin original. Noto Sans SC is a friendly rounded Hanzi sans whose open counters and modest stroke contrast mirror Space Grotesk's geometric grotesque, so pill text, labels, and body paragraphs retain the "clean modern sans" feel rather than reverting to a stiff system Hanzi. Both pair cleanly with the candy palette: ZCOOL XiaoWei in `{colors.ink}` keeps the rule "Bodoni headlines are never colored" intact, and Noto Sans SC sits inside coral / lime / yellow pills without losing legibility against the 2px ink outline. The decorative floating pill wallpaper still works in Chinese — substitute single-character or two-character atmospheric words (愿景, 未来, 下一步) for the English uppercase confetti.

### Known CJK Gap

ZCOOL XiaoWei is a display face with limited weight axis (single weight) and a smaller glyph set than Noto family — exotic or technical Hanzi (rare surnames, classical characters, simplified-only variants outside GB2312) may fall back to system font. For a Traditional Chinese deck, swap Noto Sans SC for `Noto Sans TC` (Google Fonts); this document's fonts are chosen for Simplified Chinese. The ZCOOL XiaoWei italic / heavy moments that Bodoni achieves via the opsz axis have no equivalent in the Chinese face — use scale and color to compensate when Latin would have leaned on italic Bodoni.

## Iteration Guide

1. Any new container that holds text uses the pill geometry — 999px radius for small, 32px radius for cards. Don't introduce a sharp-cornered text container.
2. Any new pill carries the 2px solid `{colors.outline}` stroke. Don't render an unstroked pill.
3. Any new headline uses Bodoni Moda in `{colors.ink}`. Don't color a serif headline; don't switch to Space Grotesk for display.
4. Any new card carries a `8px 8px 0 {colors.shadow}` offset shadow (4px for small nodes, 12px for the visual frame). Don't blur; don't re-color.
5. Any new accent uses the nine-color candy palette in the coral → lime → sky → violet → yellow → lavender → peach → mint default sequence. Don't introduce a tenth color.
6. Any new declarative slide (cover, closing, quote, statement) gets 5–8 floating decorative pills as atmospheric wallpaper.
7. Any new data slide lets candy fills (bars, stat numerals, card icons) carry the colour; the cream canvas itself stays flat.
8. Any inline emphasis inside a Bodoni quote body uses a `quote-highlight` pill. Don't bold; don't italicize except via the Bodoni italic axis inside `<em>`.
9. New components inherit the pill geometry + 2px outline + 4–12px shadow pattern. If a new component breaks any of these three rules, redesign it before adding it.

## Known Gaps

- Two Bodoni font axes (italic and opsz 6..96) are loaded but the template only exercises the upright axis at fixed sizes; the optical-size variation across display sizes is not explicitly opted into.
- Bar-chart values are inline-styled via `style="width: NN%"` — there is no data-binding layer.
- The decorative floating pill positions and rotations are all hand-tuned via inline style on each instance; there is no generative placement system.
- The visual-frame's tri-stop gradient (lavender → sky → mint) is a hardcoded "default" — alternate gradient combinations are valid but need to be authored per instance.
- The `.bar-fill` border-right at 2px solid outline is what gives bars their pill-end-cap definition; removing it loses the pill aesthetic on bars.
- The system inherits all 9 candy accent CSS variables but only ~6 are actively used across the source — peach and mint are present in the palette but used sparingly. They are available for new compositions.
- Decorative floating pills include their text content as part of the visual identity (single uppercase Space-Grotesk words). The words are not informational; new compositions should pick neutral single-word atmospheres ("VISION", "FUTURE", "NEXT", etc.) rather than content-specific text.
