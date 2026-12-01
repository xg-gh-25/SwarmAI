---
version: alpha
name: Cartesian
register: editorial
description: A quiet, museum-catalog editorial system built on Playfair Display serif headlines, Inter sans body, and a five-tone warm-stone palette. The aesthetic is "consulting deck meets architectural monograph" — minimal geometric line decorations (thin circles, dashed arcs, vertical and horizontal hairlines) drift behind content, suggesting drafting paper and compass work. Every divider is a single 1px line in a muted taupe; nothing is bold, nothing is loud. The cultural reference is Massimo Vignelli's editorial work, the Cooper Hewitt catalog, and pencil-and-tracing-paper urban planning documents.

colors:
  bg-primary: "#EDE8E0"
  bg-secondary: "#E2DBD1"
  text-primary: "#1A1A1A"
  text-secondary: "#5A5A5A"
  accent: "#8A8178"
  line: "#B8B0A4"
  white-overlay: "rgba(255, 255, 255, 0.3)"

typography:
  display:
    fontFamily: "Playfair Display, serif"
    fontWeight: 400
    lineHeight: 1.1
  h1:
    fontFamily: "Playfair Display, serif"
    fontWeight: 400
    lineHeight: 1.1
  h2:
    fontFamily: "Playfair Display, serif"
    fontWeight: 400
    lineHeight: 1.1
  h3:
    fontFamily: "Playfair Display, serif"
    fontWeight: 400
    lineHeight: 1.1
  stat-figure:
    fontFamily: "Playfair Display, serif"
    fontWeight: 400
    lineHeight: 1
  agenda-numeral:
    fontFamily: "Playfair Display, serif"
    fontWeight: 400
    lineHeight: 1
  team-initial:
    fontFamily: "Playfair Display, serif"
    fontWeight: 400
    lineHeight: 1
  quote-mark:
    fontFamily: "Playfair Display, serif"
    fontWeight: 400
    lineHeight: 1
  card-headline:
    fontFamily: "Playfair Display, serif"
    fontWeight: 400
    lineHeight: 1.1
  timeline-headline:
    fontFamily: "Playfair Display, serif"
    fontWeight: 400
    lineHeight: 1.1
  body:
    fontFamily: "Inter, sans-serif"
    fontWeight: 400
    lineHeight: 1.6
  body-sm:
    fontFamily: "Inter, sans-serif"
    fontWeight: 400
    lineHeight: 1.6
  subtitle:
    fontFamily: "Inter, sans-serif"
    fontWeight: 400
    lineHeight: 1.5
  attribution:
    fontFamily: "Inter, sans-serif"
    fontWeight: 400
    lineHeight: 1.4
    letterSpacing: 0.12em
    textTransform: uppercase
  label:
    fontFamily: "Inter, sans-serif"
    fontWeight: 500
    lineHeight: 1
    letterSpacing: 0.12em
    textTransform: uppercase
  micro:
    fontFamily: "Inter, sans-serif"
    fontWeight: 400
    lineHeight: 1
    letterSpacing: 0.12em
    textTransform: uppercase



components:
  card:
    border: "1px solid {colors.line}"
    background: "{colors.white-overlay}"
    description: "Tracing-paper card — 1px taupe outline with semi-transparent white fill that lets the canvas tone bleed through. No radius, no shadow."
  card-icon:
    width: 56px
    height: 56px
    border: "1px solid {colors.line}"
    borderRadius: "50%"
    color: "{colors.accent}"
    description: "Small ringed circle (56px) containing a 1–3 character Roman numeral or letter in accent taupe."
  agenda-row:
    borderBottom: "1px solid {colors.line}"
    description: "List row separated only by a 1px taupe hairline. Numeral at left, label at right."
  rule:
    height: "1px"
    background: "{colors.line}"
    description: "Single horizontal 1px taupe line: a divider, or the line connecting timeline items. No nodes, no markers — just the line."
  horizontal-accent:
    width: 384px
    height: "1px"
    background: "{colors.text-primary}"
    description: "Single short ink-black 1px horizontal line used as a strong accent rule. Black, not taupe."
  geo-circle:
    width: 192px
    height: 192px
    border: "1px solid {colors.line}"
    borderRadius: "50%"
    opacity: 0.5
    description: "Thin solid taupe ring at low opacity, used as decorative geometry behind content."
  geo-arc:
    width: 240px
    height: 240px
    border: "1px dashed {colors.line}"
    borderRadius: "50%"
    opacity: 0.3
    description: "Thin dashed taupe ring at very low opacity, paired with geo-circle to suggest compass construction."
  geo-decoration:
    width: 720px
    height: 720px
    border: "1px solid {colors.line}"
    borderRadius: "50%"
    description: "Large decorative ring (720px diameter) anchored to a corner or center. Carries a ::before pseudo-element rendering a smaller dashed ring inside it, suggesting concentric drafting."
  geo-ring:
    width: 960px
    height: 960px
    border: "1px solid {colors.line}"
    borderRadius: "50%"
    opacity: 0.3
    description: "The largest geometric decoration variant — a 960px centered ring with an inner ::before dashed ring at 70% diameter."
  image-placeholder:
    background: "{colors.bg-secondary}"
    border: "1px solid {colors.line}"
    description: "Solid taupe-tinted block with two crossed 1px diagonal hairlines via ::before/::after at +30° and -30°, suggesting an X over a blank frame. Holds a small uppercase label centered."
  team-photo:
    width: 230px
    height: 230px
    borderRadius: "50%"
    border: "1px solid {colors.line}"
    background: "{colors.bg-secondary}"
    description: "Circular portrait frame (230px) in slightly darker stone, ringed in taupe, holding a single Playfair initial in accent taupe at center."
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
/* Cartesian: Theme CSS for the 1920x1080 deck stage. Paste it whole into src/shared.css
   after shared/viewport-base.css (shared/html-template.md). */
:root {
    /* palette */
    --c-bg-primary: #EDE8E0;
    --c-bg-secondary: #E2DBD1;
    --c-text-primary: #1A1A1A;
    --c-text-secondary: #5A5A5A;
    --c-accent: #8A8178;
    --c-line: #B8B0A4;
    --c-white-overlay: rgba(255, 255, 255, 0.3);
    /* roles read by viewport-base.css */
    --stage-bg: var(--c-bg-primary);
    --slide-bg: var(--c-bg-primary);
    --ink: var(--c-text-primary);
    --ink-muted: var(--c-text-secondary);
    --accent: var(--c-accent);
    --rule: var(--c-line);
    /* fonts: Latin first, then Simplified Chinese, then generic */
    --font-display: 'Playfair Display', 'Noto Serif SC', serif;
    --font-body: 'Inter', 'Noto Serif SC', sans-serif;
    --font-label: 'Inter', 'Noto Serif SC', sans-serif;
    /* type scale, stage px */
    --size-display: 132px;
    --size-title: 76px;
    --size-subtitle: 40px;
    --size-body: 30px;
    --size-label: 22px;
    --size-caption: 22px;
    --weight-display: 400;
    --weight-title: 400;
    --weight-body: 400;
    --leading-display: 1.1;
    --leading-title: 1.1;
    --leading-body: 1.6;
    --tracking-display: 0;
    --tracking-title: 0;
    --label-transform: uppercase;
    --label-tracking: 0.12em;
}
deck-stage .eyebrow { color: var(--ink-muted); }
deck-stage .rule { height: 1px; background-color: var(--rule); }
deck-stage .panel { padding: 40px; background-color: var(--c-bg-secondary); }
deck-stage .figure { font-family: var(--font-display); font-size: 72px; line-height: 1; }
deck-stage .card-icon { display: inline-flex; align-items: center; justify-content: center; flex: none; width: 56px; height: 56px; border: 1px solid var(--c-line); border-radius: 50%; color: var(--c-accent); font-family: var(--font-label); font-size: var(--size-label); line-height: 1; }
deck-stage .team-photo { display: flex; align-items: center; justify-content: center; flex: none; width: 230px; height: 230px; border: 1px solid var(--c-line); border-radius: 50%; background-color: var(--c-bg-secondary); color: var(--c-accent); font-family: var(--font-display); font-size: var(--size-subtitle); font-weight: 400; line-height: 1; overflow: hidden; }
deck-stage .image-placeholder { position: relative; display: flex; align-items: center; justify-content: center; overflow: hidden; background-color: var(--c-bg-secondary); border: 1px solid var(--c-line); color: var(--c-accent); font-family: var(--font-label); font-size: var(--size-label); text-transform: uppercase; letter-spacing: var(--label-tracking); }
deck-stage .image-placeholder::before, deck-stage .image-placeholder::after { content: ""; position: absolute; top: 50%; left: -25%; width: 150%; height: 1px; background-color: var(--c-line); transform: rotate(30deg); }
deck-stage .image-placeholder::after { transform: rotate(-30deg); }
deck-stage .image-placeholder > * { position: relative; z-index: 1; padding: 4px 12px; background-color: var(--c-bg-secondary); }
deck-stage .horizontal-accent { flex: none; width: 384px; height: 1px; background-color: var(--c-text-primary); }
deck-stage .card { border: 1px solid var(--c-line); border-radius: 0; background-color: var(--c-white-overlay); }
deck-stage .agenda-row { display: flex; align-items: baseline; gap: var(--gap); padding: 18px 0; border-bottom: 1px solid var(--c-line); }
deck-stage .agenda-row > :first-child { flex: none; font-family: var(--font-display); font-size: var(--size-subtitle); line-height: 1; color: var(--c-accent); }
/* drafting geometry: absolutely placed behind the content; set top/left/right/bottom inline */
deck-stage :is(.geo-circle, .geo-arc, .geo-decoration, .geo-ring) { position: absolute; z-index: 0; pointer-events: none; border-radius: 50%; border: 1px solid var(--c-line); }
deck-stage .geo-circle { width: 192px; height: 192px; opacity: 0.5; }
deck-stage .geo-arc { width: 240px; height: 240px; border-style: dashed; opacity: 0.3; }
deck-stage .geo-decoration { width: 720px; height: 720px; opacity: 0.5; }
deck-stage .geo-ring { width: 960px; height: 960px; top: 60px; left: 480px; opacity: 0.3; }
deck-stage :is(.geo-decoration, .geo-ring)::before { content: ""; position: absolute; inset: 10%; border: 1px dashed var(--c-line); border-radius: 50%; }
deck-stage .geo-ring::before { inset: 15%; }
```


## Overview

Cartesian is a **quiet museum-catalog editorial system**. Its defining premise is **restraint through 1px lines**. Every structural element — list separators, agenda rules, timeline connectors, card borders, table dividers — is a single 1px line in a muted taupe `{colors.line}`. There are no thick borders, no fills, no shadows, no rounded surfaces. Hierarchy is built through type contrast and negative space; depth does not exist in the conventional sense.

The typeface stack is a literary-monograph pairing. **Playfair Display** — a high-contrast didone-influenced serif — carries every headline, every stat numeral, every card title, every team initial, every quote mark. Playfair runs at weight 400 (regular) almost exclusively — there is no use of bold or 700-weight Playfair in the system. The thin-stroke didone aesthetic depends on letting the letterforms breathe at modest weights. **Inter** — a clean modern grotesque — carries every body paragraph, every subtitle, every label, every attribution. Inter runs at 400 for body and 500 for labels. The pairing creates the system's editorial voice: serif statements + clean sans supporting structure.

The palette is **five warm stones plus ink**. The canvas is `{colors.bg-primary}` — a warm sandstone off-cream. A slightly deeper stone `{colors.bg-secondary}` provides subtle region differentiation (image placeholders, team photo frames). Ink `{colors.text-primary}` is the headline color; medium gray `{colors.text-secondary}` is body. A warmer taupe `{colors.accent}` carries labels, attribution, and small numerals. The lightest taupe `{colors.line}` is the universal 1px line color. There are no accent colors in the populist sense — no red, no orange, no blue. The palette is stone, stone, stone, ink, ink. The only "color" in the system is type contrast.

Depth is **entirely absent in the conventional sense**. There are no shadows, no elevated cards, no rounded surfaces, no gradients. Atmosphere is created by **geometric line decorations**: thin solid and dashed circles in `{colors.line}` at 20–50% opacity drift behind content as if drawn on tracing paper with a compass. These do not create hierarchy — they create mood. The decorative geometry signals "drafted, considered, precise."

**Density philosophy: sparse and breathing.** Cartesian reads as elegant when sparse and broken when crowded. A correctly composed slide pairs one Playfair headline with one body paragraph, or one chart with one short caption, framed by generous negative space. Most slide composition uses centered or asymmetric two-column layouts with wide gutters (three times `--gap`, as the split layout sets them) and significant vertical breathing room. The decorative compass arcs reinforce the sparseness — they are most effective when there is room around them. A slide that feels broken in this system is one packed edge-to-edge with content; the correct density is "one clear idea, well-framed, on stone paper."

**Key Characteristics:**
- Warm sandstone canvas `{colors.bg-primary}` with single 1px taupe `{colors.line}` dividers as the universal structural element.
- Playfair Display serif at weight 400 for every headline/numeral/quote-mark; Inter sans for every body/label/attribution.
- Five-tone monochrome palette: two stones, two grays, one ink. No vivid accent colors anywhere.
- Decorative geometric rings (thin solid + dashed circles, 20–50% opacity) drift behind content as compass-drafted atmosphere.
- Every label, attribution, and micro-text is uppercase Inter with 0.12em letter-spacing.
- All borders are 1px hairlines; no element has a thicker border, a shadow, or a rounded fill.
- A slide counter at bottom-right in the `.slide-foot`; no other chrome.
- Image placeholders carry a signature pair of crossed 1px diagonals (an X) over a stone-tinted block.

## Colors

### Stone & Ink Palette
- **Background Primary** (`{colors.bg-primary}` — #EDE8E0): The canvas. Warm sandstone off-cream — closer to "manila folder" than "white paper." This is the default slide background.
- **Background Secondary** (`{colors.bg-secondary}` — #E2DBD1): A slightly deeper stone, used for image placeholders, team-photo frames, and any region that needs subtle separation from the canvas without a colored fill or a border.
- **Text Primary** (`{colors.text-primary}` — #1A1A1A): Near-black ink. Used for headlines, stat numerals, and the special `{components.horizontal-accent}` rule. The strongest contrast color in the system.
- **Text Secondary** (`{colors.text-secondary}` — #5A5A5A): Medium warm gray. Used for all body paragraph text. Softer than ink — readable but recedes.
- **Accent** (`{colors.accent}` — #8A8178): Warm taupe. Used for labels, attributions, agenda numerals, slide counter, card-icon text, team-member role text. The system's "small text" color.
- **Line** (`{colors.line}` — #B8B0A4): Pale taupe. The universal 1px line color: card borders, agenda rules, timeline connectors, team-photo rings, geo-decoration rings.

### Defaults
- **Default surface background**: `{colors.bg-primary}`.
- **Default headline color**: `{colors.text-primary}` — always ink, never colored, never accent-taupe. Playfair headlines are uniformly ink.
- **Default body text color**: `{colors.text-secondary}` (medium warm gray).
- **Default label / attribution / micro-text color**: `{colors.accent}` (warm taupe).
- **Default border color**: `{colors.line}` — every 1px structural border. Never use ink-black for borders except the rare `horizontal-accent` rule.
- **Default secondary surface fill**: `{colors.bg-secondary}`.
- **Default chart primary series color**: `{colors.text-primary}` (ink).
- **Default chart comparison/secondary series color**: `{colors.line}`, dashed (a 5, 5 dash pattern).
- **Default chart grid color**: `{colors.bg-secondary}`.
- **Default chart axis tick color**: `{colors.accent}`.

Cartesian has **no accent color in the populist sense.** A red callout, a blue bar, a green stat — none of these exist. When emphasis is needed, increase type size, switch from sans to serif, or add a single 1px `horizontal-accent` rule in ink. Color is not the emphasis mechanism in this system; restraint is.

## Typography

### Font Family
The system runs on a **two-face conversation**: `Playfair Display` (serif, weights 400/600/700, italic available) carries every headline, stat numeral, quote mark, card title, and team initial; `Inter` (sans, weights 300/400/500/600) carries every body, subtitle, label, attribution, and micro-text. There is no third face.

Playfair Display is used almost exclusively at **weight 400 (regular)**. The system deliberately avoids bold Playfair — the didone aesthetic relies on thin-stroke modulation that disappears at heavier weights. Italic Playfair is available (loaded) but not exercised in the default template; reserve it for inline emphasis inside body copy.

Inter runs at weight 400 for body, weight 500 for labels and micro-text, weight 600 for the rare emphasized inline element. The contrast between Playfair's high-modulation serif and Inter's even sans is the system's primary typographic rhythm.

### Type Scale

| Token | Size | Family | Weight | Use |
|---|---|---|---|---|
| `{typography.display}` | `--size-display` (132px) | Playfair Display | 400 | Cover or large opening title (h1) |
| `{typography.h1}` | `--size-display` (132px) | Playfair Display | 400 | Section-opening or large closing headline (h1) |
| `{typography.h2}` | `--size-title` (76px) | Playfair Display | 400 | Primary slide headline (h2) |
| `{typography.h3}` | `--size-subtitle` (40px) | Playfair Display | 400 | Sub-headline within a region (h3) |
| `{typography.card-headline}` | `--size-subtitle` (40px) | Playfair Display | 400 | Card or pillar-block title |
| `{typography.timeline-headline}` | `--size-subtitle` (40px) | Playfair Display | 400 | Timeline-step or phase headline |
| `{typography.stat-figure}` | `.figure` (72px) | Playfair Display | 400 | Numerical stat figure (typically inline in a stats cluster) |
| `{typography.team-initial}` | `--size-subtitle` (40px) | Playfair Display | 400 | Initial letter centered inside a `.team-photo` circle |
| `{typography.agenda-numeral}` | `--size-subtitle` (40px) | Playfair Display | 400 | Ordinal numeral leading an `.agenda-row` |
| `{typography.quote-mark}` | `--size-display` (132px) | Playfair Display | 400 | Opening quotation glyph for a pull-quote |
| `{typography.subtitle}` | `--size-subtitle` (40px) | Inter | 400 | Subtitle paragraph below a display headline |
| `{typography.body}` | `--size-body` (30px) | Inter | 400 | Standard paragraph body |
| `{typography.body-sm}` | `--size-body` (30px) | Inter | 400 | Body inside cards or timeline items: the same size, never smaller |
| `{typography.attribution}` | `--size-label` (22px) | Inter | 400 | Attribution line below a quote, uppercase with 0.12em tracking |
| `{typography.label}` | `--size-label` (22px) | Inter | 500 | Section label / eyebrow above a headline, uppercase with 0.12em tracking |
| `{typography.micro}` | `--size-caption` (22px) | Inter | 400 | Image label, slide counter, smallest chrome text |

### Defaults
- **Default size for the primary slide headline**: `{typography.h2}` at `--size-title` (76px).
- **Default size for a cover or large opening headline**: `{typography.h1}` at `--size-display` (132px).
- **Default size for paragraph body**: `{typography.body}` at `--size-body` (30px).
- **Default size for any inline label or eyebrow**: `{typography.label}` at `--size-label` (22px) — always uppercase with 0.12em tracking.
- **Default weight for any Playfair headline**: 400. Don't reach for 600 or 700.
- **Default weight for body**: 400.
- **Default weight for labels/micro**: 500.
- **Default size for a stat numeral inside a stats cluster**: `{typography.stat-figure}`, the 72px `.figure`. Cartesian has no oversized hero-stat pattern; stats are presented as inline ranks at modest scale.

When unsure, reach for `{typography.h2}` for the slide's primary text moment, not `{typography.h3}` (which is a sub-headline within a region).

### Signature Treatments
These treatments are **non-optional whenever the corresponding element type is used**:

- **Every Playfair headline, stat, quote, card title, and initial is set at weight 400.** Bold Playfair does not exist in this system. The thin-stroke didone aesthetic is the identity.
- **Every Playfair element is set in sentence case (or true title case for proper nouns).** Uppercase Playfair is not used.
- **Every Inter label, attribution, and micro-text element is uppercase with 0.12em letter-spacing** (`--label-tracking`). Without the tracking, Inter caps read as untreated.
- **Every Playfair element is rendered in `{colors.text-primary}` (ink).** Headlines are never accent-taupe and never gray. The exception is decorative initial letters inside a circular `.card-icon` or `.team-photo`, where the letterform is rendered in `{colors.accent}`.
- **Every 1px structural border uses `{colors.line}`.** Other border colors do not exist except for the rare `horizontal-accent` rule in ink.
- **Every card, image-placeholder and team-photo border is 1px solid.** Thicker borders do not exist in this system.
- **Charts use ink-black for the primary series and dashed taupe (a 5, 5 dash pattern) for the comparison series.** This pair is the only chart-color rule.

### Typography Principles
The Playfair-400 + Inter-400 combination is the system's voice. Switching either family or jumping Playfair to weight 700 reads as a different design system. Italic emphasis is permitted via inline `<em>` inside body copy (Inter italic) — italic Playfair is loaded but reserved for rare uses. Underline is not used.

Line-height stays open: headlines at 1.1, body at 1.6. The wide body line-height is part of the breathing-room aesthetic.

## Layout

### Canvas
The deck stage scales, navigates and prints the slides; draw none of this. Each slide is the 1920x1080 stage on the sandstone canvas.

### Padding and Gap Scale
| Token | Value | Use |
|---|---|---|
| `--pad-y` | 96px | Vertical slide padding |
| `--pad-x` | 120px | Horizontal slide padding |
| `--gap` | 32px | Standard spacing; the split layout's gutter is three times it |
| agenda row padding | 18px 0 | Above and below each `.agenda-row` |
| panel padding | 40px | Inside a `.panel` |

Headlines sit one `--gap` from the label above and the body below. Section headers above a 3-card or 4-team grid keep extra breathing room before the grid.

### Decorative Geometry Layer
Cartesian's signature is its **drafting-paper geometric decoration**. Every slide may layer one or more of:
- A large ringed `.geo-decoration` (720px) anchored to a corner, with an inner dashed ring at 80% diameter (the `::before` pseudo).
- A `.horizontal-accent` (a single 384px × 1px black line) near the foot of a cover or closing slide.
- A centered `.geo-ring` (960px circle) on closing or contemplative slides.
- A small `.geo-circle` (192px) or dashed `.geo-arc` (240px) beside a headline.

The rings are placed absolutely by the slide's own `top` / `left` / `right` / `bottom`. These elements have **no informational role** — they create atmosphere. Slides without any geometric decoration are valid; over-decoration (more than two geo elements per slide) breaks the restraint.

### Chrome
The only chrome on a slide is the slide counter in the `.slide-foot`, set at `--size-caption` (22px). There is no top chrome bar, no persistent header, no footer rule.

## Depth and Elevation

### Flat Plane (Only Technique)
Cartesian has no shadows, no elevated cards, no rounded surfaces, no gradients. Every element sits on a single plane.

Hierarchy is constructed from:
- **Type contrast** — Playfair serif vs Inter sans; size scale from `--size-display` (132px) down to `--size-label` (22px).
- **1px hairline dividers** — agenda rows, timeline rule, card outlines, image-placeholder outlines, stats top-border, team-photo rings.
- **Color tone** — ink vs gray vs taupe.
- **Negative space** — generous padding around every element.
- **Geometric atmosphere** — compass-drafted rings behind content suggest depth without creating it.

Introducing a `box-shadow`, an elevated card, or a soft gradient breaks the restraint that defines the system.

## Shapes and Treatment

### Border Radius
| Value | Use |
|---|---|
| 50% (circle) | Every circular element: `.card-icon` (56px), `.team-photo` (230px), `.geo-circle`, `.geo-arc`, `.geo-decoration`, `.geo-ring` |
| 0 | Everything else: cards, image-placeholders, agenda rows, timeline, stat-blocks, chart container |

The system uses **only two radius values**: 50% (true circle) or 0 (sharp rectangle). Soft-rounded corners do not exist.

### Border Weights
- **1px solid `{colors.line}`** — the universal structural border. Used on every card, image-placeholder, team-photo ring, agenda row bottom, timeline rule, stats top, geo-circle, geo-decoration.
- **1px dashed `{colors.line}`** — used on `.geo-arc` and the inner `::before` ring inside `.geo-decoration` / `.geo-ring`. Dashed signals "construction line / arc."
- **1px solid `{colors.text-primary}`** — used only on the rare `.horizontal-accent` decorative rule. The system's only ink-black line.
- **Chart bar/line stroke widths** — 1px bar borders, 2px line series. Comparison series at 2px dashed (a 5, 5 dash pattern).

All structural borders are `{colors.line}`. Thicker borders, colored borders, and dashed structural borders (other than geo-arcs) do not exist.

### Decorative Element Types

**Geometric ring (geo-circle / geo-arc / geo-decoration / geo-ring)** — Thin 1px taupe circles at 192px, 240px, 720px and 960px, at 30–50% opacity. The two large ones carry an inner dashed `::before` ring at 70–80% of the outer diameter, suggesting compass construction with both a primary and an offset arc. Anchored to corners or centers; sits behind content with `z-index: 0` and `pointer-events: none`.

**Horizontal accent** — A `.horizontal-accent`: a single 384px × 1px black line near the foot of a slide. The system's only ink-black line — used as a strong terminal accent rule on cover or closing layouts. Use sparingly.

**Image placeholder** — A solid `{colors.bg-secondary}` block with two 150% diagonal 1px taupe lines crossed at +30° and -30° via `::before` / `::after`, forming an X. Centers a small uppercase Inter label ("Visual Reference" or similar). The X pattern is the signature image-not-yet-wired treatment.

**Team-photo frame** — A 230px circular `.team-photo` in `{colors.bg-secondary}` with a 1px taupe ring, holding a single Playfair-400 initial at `--size-subtitle` (40px) in `{colors.accent}` centered. Used as portrait placeholder.

**Card** — A `.card`: a 1px taupe-bordered block with a semi-transparent white interior fill (`{colors.white-overlay}`) that lets the canvas tone bleed through subtly. The faint white fill is what differentiates a card from a bare region; remove the fill and the card disappears.

**Agenda row** — An `.agenda-row`: a flex row whose first child is a Playfair `{typography.agenda-numeral}` in `{colors.accent}`, then a label, with 18px padding above and below and a 1px taupe bottom border. Stacked rows form an agenda list.

**Timeline** — A 1px taupe `.rule` across a flex row of evenly-distributed timeline items; each item carries a small Inter `year` label in taupe, a Playfair `{typography.timeline-headline}`, and an Inter body paragraph. The hairline is the only timeline structure — there are no nodes, no markers, no dots.

**Stats cluster** — A flex row of stat items separated by `--gap` (32px), framed by a 1px taupe top border, holding inline `{typography.stat-figure}` Playfair numerals with small uppercase Inter labels in taupe below.

**Quote mark** — A Playfair quote glyph at `--size-display` (132px) at 50% opacity in taupe, positioned above a Playfair `{typography.h2}` headline + a small uppercase taupe attribution below.

**Chart** — A bar or line chart with ink-black primary series and dashed taupe comparison series. Grid lines in `{colors.bg-secondary}`. Axis ticks in `{colors.accent}`. Always rendered without fill on the primary series (or with a 5% ink-tinted fill on line charts).

## Do's and Don'ts

### Do
- Use a single 1px line in `{colors.line}` for every structural separator — agenda rule, timeline connector, card border, stats top, team-photo ring. The 1px hairline is Cartesian's identity.
- Set every Playfair headline, stat, quote mark, and card title at weight 400. Don't reach for bold; the thin-stroke didone aesthetic depends on it.
- Render every headline in `{colors.text-primary}` (ink). Playfair never appears in taupe or color.
- Render every label, attribution, agenda numeral, and micro-text in `{colors.accent}` (taupe); labels, attributions and micro-text uppercase with 0.12em letter-spacing.
- Layer decorative geometric rings (solid + dashed) at 20–50% opacity behind content for atmosphere. One or two geo elements per slide; never more.
- Pair Playfair Display (serif headlines) with Inter (sans body). The two-face pairing is fixed.
- Use the crossed-diagonal X pattern inside image placeholders. It is the system's signature placeholder treatment.
- Let slides breathe — sparse layouts with generous negative space are the correct density.
- Use `{colors.bg-secondary}` as the fill for image placeholders and team-photo frames — a subtle stone, not white, not gray.
- Use a single `.horizontal-accent` (384px × 1px ink line) sparingly as a strong terminal rule on cover or closing compositions.

### Don't
- Don't introduce a populist accent color. No red, no orange, no blue, no green. The palette is stone-on-stone with ink for headlines.
- Don't render Playfair headlines in `{colors.accent}` (taupe). Headlines are ink; taupe is reserved for small text.
- Don't bold any Playfair element. Weight 400 is the standing rule; bold breaks the didone aesthetic.
- Don't add shadows, elevated cards, or gradient fills. Cartesian is flat; depth comes from geometry and type, not z-axis.
- Don't use rounded corners on cards or rectangles. The only round shapes are true circles (radius 50%).
- Don't use thick borders (2px+). Every structural border is 1px.
- Don't crowd the slide. Sparse breathing layouts read as elegant; packed layouts read as broken.
- Don't pair Playfair with a different sans companion. The Inter pairing is fixed.
- Don't render labels or micro-text in sentence case. Small Inter text is always uppercase + 0.12em tracking.
- Don't add more than two geo decorations per slide — restraint is the rule; over-decoration reads as cluttered.

## Stage Behavior

The deck stage scales, navigates and prints the slides; draw none of this.

### Charts
Charts follow the ink-primary / dashed-taupe-comparison convention for both bar and line types, with Inter for every axis and label.

## CJK & International Content

### Recommended Chinese Pairing

| Role | Latin font | Recommended Chinese pairing | Source |
|---|---|---|---|
| Display / Headline (Playfair Display 400) | Playfair Display | 思源宋体 Noto Serif SC 700 | Google Fonts |
| Body / Label (Inter 400–500) | Inter | 思源宋体 Noto Serif SC 400 | Google Fonts |

### Mixed-Content Strategy

Use **Strategy A — single-font-stack with fallback**: declare Noto Serif SC *after* the Latin font in the same `font-family` stack so Latin glyphs render in Playfair / Inter and CJK glyphs fall through to Noto Serif SC automatically. One CSS rule per role, no manual class switching.

### Loading

The font links of this system. Copy them into the deck's `<head>` unchanged
(`shared/html-template.md`); the renderer caches and inlines them. They load every Latin and
Simplified Chinese family the Theme CSS names.

```html
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link href="https://fonts.googleapis.com/css2?family=Playfair+Display:ital,wght@0,400..700;1,400..700&family=Inter:wght@300..600&family=Noto+Serif+SC:wght@400;700&display=swap" rel="stylesheet">
```

### Universal CJK Adjustments

- **Line-height**: bump CJK body line-height to ~1.75 (from 1.6) — Hanzi need more vertical breathing than Latin lowercase, and Cartesian already favors generous leading.
- **Letter-spacing**: zero out `letter-spacing` on Hanzi runs. Keep the 0.12em tracking only on uppercase Latin labels.
- **Text-transform**: drop `text-transform: uppercase` on any label/attribution/micro when content is Hanzi — Chinese has no case; forcing uppercase does nothing for Hanzi but breaks the rendering of any mixed Latin acronyms inside.
- **Punctuation**: use Chinese full-width punctuation (，。：；「」) for Chinese sentences, half-width (`,.:;""`) for Latin. Never mix half-width punctuation into a Chinese sentence.
- **No period on headlines**: Chinese headline convention omits the terminal 。 — strip it from display strings.
- **Pangu spacing**: insert a thin space (or a regular space) between adjacent Hanzi and Latin/digit runs (e.g. `2026 年`, `AI 产品`). Improves readability of mixed runs.
- **One font per sentence**: don't switch CJK families mid-sentence. Pick a single weight of Noto Serif SC for a given text run, never two inside one phrase.

### Aesthetic Notes

Noto Serif SC (思源宋体) is the only mainstream Hanzi serif with the same restrained editorial register Cartesian needs — its modulated horizontal-thin / vertical-thick strokes echo Playfair's didone aesthetic, and its uniformly even cadence matches Cartesian's "museum-catalog" voice. Using NSC at weight 700 for headlines preserves the visual mass of the Latin display while NSC 400 carries body with the same quiet warmth Inter provides. The five-stone palette absorbs Hanzi cleanly because every glyph stays in ink or taupe — no candy fills to negotiate. The decorative compass-arc geometry layer is content-agnostic and works identically in any language. Avoid bolding Hanzi (the Chinese-typography equivalent of Cartesian's "no bold Playfair" rule); rely on size and the 1px line dividers for hierarchy.

### Known CJK Gap

Noto Serif SC is the only Hanzi serif loaded — there is no italic axis (Chinese type historically has no italic), so the rare italic Playfair `<em>` moment loses its emphasis when the body falls through to NSC. Substitute a single-character span colored in `{colors.accent}` (taupe), or wrap the emphasized phrase in faint brackets 「」, to recover emphasis. NSC's 700 weight is the heaviest available — the system's restraint-through-400-weight rule naturally extends to Chinese, so this is rarely a gap in practice.

## Iteration Guide

1. Every new structural separator uses a 1px solid `{colors.line}` border. No exceptions.
2. Every new headline uses Playfair Display at weight 400 in `{colors.text-primary}`. Don't bold; don't color.
3. Every new small text element (label, attribution, micro) uses Inter uppercase with 0.12em letter-spacing in `{colors.accent}`.
4. Every new body paragraph uses Inter weight 400 in `{colors.text-secondary}`, with line-height 1.6.
5. Every new card uses 1px taupe border + semi-transparent white overlay fill. No shadow, no radius.
6. New circular elements (icons, photos, decorative rings) use border-radius 50% with 1px taupe ring.
7. New geometric decorations stay subtle: 1 or 2 per slide, at 20–50% opacity, behind content (z-index 0, pointer-events none).
8. New chart series follow the ink-primary / dashed-taupe-comparison convention. Don't introduce colored chart series.
9. New layouts respect the breathing-room density rule — sparse beats dense in Cartesian.
10. The 384px `.horizontal-accent` ink line is the system's only "ink rule" — use it sparingly as a terminal accent, never as a routine divider.

## Known Gaps

- New chart types beyond bar and line require manual configuration matching the ink-primary / dashed-taupe-comparison aesthetic.
- The decorative `.geo-decoration` and `.geo-ring` `::before` inner-ring pattern is hardcoded in CSS; size variants beyond what the source exercises require new style rules.
- The team-photo placeholder shows a single Playfair initial in taupe; real portrait insertion requires replacing the initial with an `<img>` and adjusting the circular crop.
- The image-placeholder X pattern (crossed +30°/-30° diagonals) is rendered via `::before` / `::after` with fixed 150% widths; resizing the placeholder beyond the source dimensions may require recomputing the rotation angle to maintain edge-touch.
- Italic Playfair is loaded but not exercised in any default rule; it is available for inline `<em>` emphasis in body copy but the system itself does not author any italic text.
- The geometric rings have no default position except `.geo-ring` (centered); each slide places the others with its own `top` / `left` / `right` / `bottom`.
