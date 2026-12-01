---
version: alpha
name: Pin & Paper
register: editorial
description: A field-notebook editorial system rendered as yellow legal-pad paper with deep cobalt-blue ink. Every slide carries a fractalnoise paper-grain overlay, hand-drawn safety-pin SVG illustrations that "pin" cards to the page, and a hand-script Caveat face for personal annotations. Space Grotesk at heavy weights carries the printed headlines; DM Mono handles archival labels. The aesthetic borrows from analog field reports, vintage public-notice boards, and the diary pages of scientific notebooks — closer to a lab journal pinned to a corkboard than a polished deck.

colors:
  paper: "#EFE56A"
  paper-2: "#F5ECA0"
  paper-3: "#E8D85A"
  paper-extra: "#FBE6A4"
  cream: "#F8F1D6"
  kraft: "#C9A66B"
  ink: "#1F3A8A"
  ink-soft: "#2D4FB8"
  ink-line: "#3457C4"
  ink-deep: "#0E1430"
  red: "#C2342B"
  olive: "#6B7A2E"
  orange: "#D8702A"

color-aliases:
  c-bg: paper
  c-text: ink
  c-card: cream
  c-stamp: red

typography:
  display-mega:
    fontFamily: "Space Grotesk, Helvetica Neue, Arial, sans-serif"
    fontWeight: 700
    lineHeight: 1.08
    letterSpacing: -0.04em
  display-section:
    fontFamily: "Space Grotesk, Helvetica Neue, Arial, sans-serif"
    fontWeight: 700
    lineHeight: 1.05
    letterSpacing: -0.04em
  display-stat:
    fontFamily: "Space Grotesk, Helvetica Neue, Arial, sans-serif"
    fontWeight: 700
    lineHeight: 0.85
    letterSpacing: -0.04em
  h1-cta:
    fontFamily: "Space Grotesk, Helvetica Neue, Arial, sans-serif"
    fontWeight: 700
    lineHeight: 1.05
    letterSpacing: -0.035em
  h1-chart:
    fontFamily: "Space Grotesk, Helvetica Neue, Arial, sans-serif"
    fontWeight: 700
    lineHeight: 1.05
    letterSpacing: -0.035em
  h2:
    fontFamily: "Space Grotesk, Helvetica Neue, Arial, sans-serif"
    fontWeight: 700
    lineHeight: 1.05
    letterSpacing: -0.03em
  h2-md:
    fontFamily: "Space Grotesk, Helvetica Neue, Arial, sans-serif"
    fontWeight: 700
    lineHeight: 1.05
    letterSpacing: -0.03em
  h2-sm:
    fontFamily: "Space Grotesk, Helvetica Neue, Arial, sans-serif"
    fontWeight: 700
    lineHeight: 1.05
    letterSpacing: -0.02em
  quote-text:
    fontFamily: "Space Grotesk, Helvetica Neue, Arial, sans-serif"
    fontWeight: 500
    lineHeight: 1.1
    letterSpacing: -0.02em
  card-row:
    fontFamily: "Space Grotesk, Helvetica Neue, Arial, sans-serif"
    fontWeight: 600
    lineHeight: 1.0
    letterSpacing: -0.02em
  card-h3:
    fontFamily: "Space Grotesk, Helvetica Neue, Arial, sans-serif"
    fontWeight: 700
    lineHeight: 1.02
    letterSpacing: -0.02em
  card-h3-sm:
    fontFamily: "Space Grotesk, Helvetica Neue, Arial, sans-serif"
    fontWeight: 700
    lineHeight: 1.05
    letterSpacing: -0.015em
  body:
    fontFamily: "Space Grotesk, Helvetica Neue, Arial, sans-serif"
    fontWeight: 400
    lineHeight: 1.45
  body-md:
    fontFamily: "Space Grotesk, Helvetica Neue, Arial, sans-serif"
    fontWeight: 400
    lineHeight: 1.35
  body-sm:
    fontFamily: "Space Grotesk, Helvetica Neue, Arial, sans-serif"
    fontWeight: 400
    lineHeight: 1.45
  body-list:
    fontFamily: "Space Grotesk, Helvetica Neue, Arial, sans-serif"
    fontWeight: 400
    lineHeight: 1.4
  scribble-mega:
    fontFamily: "Caveat, cursive"
    fontWeight: 700
    lineHeight: 0.8
  scribble-lg:
    fontFamily: "Caveat, cursive"
    fontWeight: 700
    lineHeight: 0.9
  scribble-md:
    fontFamily: "Caveat, cursive"
    fontWeight: 700
    lineHeight: 0.9
  scribble-sm:
    fontFamily: "Caveat, cursive"
    fontWeight: 600
    lineHeight: 1.05
  scribble-xs:
    fontFamily: "Caveat, cursive"
    fontWeight: 600
    lineHeight: 1.05
  label-top:
    fontFamily: "DM Mono, ui-monospace, monospace"
    fontWeight: 500
    letterSpacing: 0.12em
    textTransform: uppercase
  label-meta:
    fontFamily: "DM Mono, ui-monospace, monospace"
    fontWeight: 500
    letterSpacing: 0.18em
    textTransform: uppercase
  label-footer:
    fontFamily: "DM Mono, ui-monospace, monospace"
    fontWeight: 500
    letterSpacing: 0.14em
    textTransform: uppercase
  stamp:
    fontFamily: "DM Mono, monospace"
    fontWeight: 500
    letterSpacing: 0.18em
    textTransform: uppercase

spacing:
  pad-edge: 64px
  pad-top: 110px
  pad-bottom: 90px
  card-pad-md: "28px 28px 24px"
  card-pad-lg: "32px 22px 22px"
  card-pad-xl: "36px 28px 28px"
  card-pad-quote: "60px 80px"
  grid-gap-sm: 22px
  grid-gap-md: 28px
  grid-gap-lg: 32px

canvas:
  width: 1920px
  height: 1080px

components:
  paper-surface:
    background: "radial-gradient(120% 90% at 20% 10%, rgba(255,255,255,.18), transparent 60%), radial-gradient(140% 100% at 80% 95%, rgba(0,0,0,.05), transparent 55%), {colors.paper}"
    description: "Default slide surface — yellow paper with a soft upper-left highlight gradient and a soft lower-right shadow gradient layered over the base paper color."
  paper-grain-overlay:
    selector: "section.paper-grain-overlay::after"
    background: "fractalNoise SVG via data URI, baseFrequency=1.4, octaves=2"
    opacity: 0.35
    mixBlendMode: multiply
    description: "Non-optional fractal-noise paper grain overlay on every slide. Lives on the section's ::after pseudo-element (class paper-grain-overlay on the <section>); opacity 0.35, multiply blend."
  pinned-card:
    background: "{colors.cream}"
    border: "1.5px solid {colors.ink}"
    borderRadius: 4px
    boxShadow: "5px 6px 0 0 {colors.ink}"
    padding: 32px
    description: "Cream paper card with a 1.5px ink border, 4px micro-radius, and a hard 5px-6px ink-blue offset shadow. The system's universal card pattern — every card looks like a piece of paper pinned to the surface."
  pinned-card-alt:
    background: "{colors.paper-2}"
    description: "Card variant using the lighter paper-2 tone. Used to break up adjacent same-tone cards."
  pinned-card-alt2:
    background: "{colors.paper-extra}"
    transform: "rotate(0.6deg)"
    description: "Card variant with the deepest paper tone and a slight rotation (0.6 degrees) — gives the impression of being pinned slightly askew."
  pin-illustration:
    width: "varies (110–640px)"
    color: "currentColor"
    transform: "rotate(-14deg to +20deg)"
    description: "Hand-drawn safety-pin SVG illustration in ink-blue or paper (when on ink surface). Multiple variants: closed pin (#pin), open pin (#pin-open). Always rotated slightly off-axis. Acts as both decoration and the visual signal that a card is 'pinned' to the page."
  scribble:
    fontFamily: "Caveat, cursive"
    color: "{colors.ink}"
    lineHeight: 1.05
    description: "Caveat hand-script face used for handwritten notes, marginalia, and 'me' voice annotations. May be rotated slightly (-3 to -1.5 degrees) and underlined via 2px solid ink for emphasis."
  stamp:
    border: "3px solid {colors.red}"
    color: "{colors.red}"
    padding: "8px 21px"
    fontFamily: "DM Mono, monospace"
    letterSpacing: 0.18em
    textTransform: uppercase
    transform: "rotate(-4deg)"
    description: "Cinnabar-red rubber stamp — 3px solid red border, red mono text, rotated -4 degrees. Used for status marks like CONFIDENTIAL or RECEIVED."
  top-chrome:
    position: "absolute; top: 44px; left: 64px; right: 64px"
    fontFamily: "DM Mono, ui-monospace, monospace"
    fontWeight: 500
    letterSpacing: 0.12em
    textTransform: uppercase
    description: "Top metadata band — brand lockup on left (with inline #mark SVG glyph), meta tags on right. Mono uppercase, line-height 1."
  footer-chrome:
    position: "absolute; left: 64px; right: 64px; bottom: 36px"
    fontFamily: "DM Mono, ui-monospace, monospace"
    fontWeight: 500
    letterSpacing: 0.14em
    textTransform: uppercase
    opacity: 0.65
    description: "Bottom metadata band — typically left-source + right-page-position pair at 65% opacity."
  number-script:
    fontFamily: "Caveat, cursive"
    fontWeight: 700
    color: "{colors.ink}"
    description: "Hand-script numeral used as step numbers in process diagrams and ordered CTA steps. The script face makes ordering feel hand-counted, not algorithmic."
---

## On the deck stage

This system is used on Pollinate's fixed 1920×1080 `<deck-stage>`: start from
`shared/html-template.md`. The **Theme CSS** below goes into `src/shared.css` right after
`shared/viewport-base.css`. It sets this system's palette (`--c-*`), the roles the base styles
read (`--slide-bg`, `--ink`, `--accent` …), its font stacks with their Simplified Chinese
faces, its type scale in stage pixels, and a few signature classes. Its font links are under
§ CJK & International Content › Loading.

Every size in this document is a stage pixel the Theme CSS sets. The deck stage scales,
navigates and prints the slides; draw no navigation, progress bar or keyboard hint on a slide.
Where it shows a slide number, write the empty
marker `<span data-slide-counter><span data-slide-number="2"></span> / <span data-slide-total="2"></span></span>`; the deck runtime fills in the number and the total
when the deck is rendered.

## Theme CSS

```css
/* Pin & Paper: Theme CSS for the 1920x1080 deck stage. Paste it whole into src/shared.css
   after shared/viewport-base.css (shared/html-template.md). */
:root {
    /* palette */
    --c-paper: #EFE56A;
    --c-paper-2: #F5ECA0;
    --c-paper-3: #E8D85A;
    --c-paper-extra: #FBE6A4;
    --c-cream: #F8F1D6;
    --c-kraft: #C9A66B;
    --c-ink: #1F3A8A;
    --c-ink-soft: #2D4FB8;
    --c-ink-line: #3457C4;
    --c-ink-deep: #0E1430;
    --c-red: #C2342B;
    --c-olive: #6B7A2E;
    --c-orange: #D8702A;
    /* roles read by viewport-base.css */
    --stage-bg: var(--c-paper);
    --slide-bg: var(--c-paper);
    --ink: var(--c-ink-deep);
    --ink-muted: var(--c-ink-soft);
    --accent: var(--c-ink);
    --rule: var(--c-ink-line);
    /* fonts: Latin first, then Simplified Chinese, then generic */
    --font-display: 'Space Grotesk', 'Long Cang', sans-serif;
    --font-body: 'Space Grotesk', 'LXGW WenKai', sans-serif;
    --font-label: 'DM Mono', 'LXGW WenKai', monospace;
    /* type scale, stage px */
    --size-display: 160px;
    --size-title: 96px;
    --size-subtitle: 44px;
    --size-body: 30px;
    --size-label: 24px;
    --size-caption: 24px;
    --size-hero: 168px;
    --weight-display: 700;
    --weight-title: 700;
    --weight-body: 400;
    --leading-display: 1.05;
    --leading-title: 1.05;
    --leading-body: 1.45;
    --tracking-display: -0.04em;
    --tracking-title: -0.03em;
    --label-transform: uppercase;
    --label-tracking: 0.1em;
}
deck-stage h1, deck-stage h2 { color: var(--accent); }
deck-stage .scribble { font-family: 'Caveat', 'Long Cang', cursive; font-size: 48px; color: var(--c-ink-line); }
deck-stage .note { padding: 32px; background-color: var(--c-cream); box-shadow: 2px 4px 0 rgba(14, 20, 48, 0.12); }
deck-stage .pin { color: var(--c-red); }
/* on the <section>: class="paper-surface paper-grain-overlay" (every slide) */
deck-stage > section.paper-surface { background: radial-gradient(120% 90% at 20% 10%, rgba(255, 255, 255, 0.18), transparent 60%), radial-gradient(140% 100% at 80% 95%, rgba(0, 0, 0, 0.05), transparent 55%), var(--c-paper); }
/* grain: the parentheses of the SVG's own filter reference are written %28 %29 inside the data URI, so the renderer does not read that reference as a file of the work */
deck-stage > section.paper-grain-overlay::after { content: ""; position: absolute; inset: 0; pointer-events: none; opacity: 0.35; mix-blend-mode: multiply; background-image: url("data:image/svg+xml;utf8,<svg xmlns='http://www.w3.org/2000/svg' width='320' height='320'><filter id='n'><feTurbulence type='fractalNoise' baseFrequency='1.4' numOctaves='2' stitchTiles='stitch'/></filter><rect width='100%' height='100%' filter='url%28%23n%29'/></svg>"); }
/* the metadata bands of a slide: <header class="top-chrome"> and <footer class="footer-chrome">, each a left / right pair */
deck-stage .top-chrome, deck-stage .footer-chrome { position: absolute; left: 64px; right: 64px; display: flex; justify-content: space-between; align-items: center; font-family: var(--font-label); font-size: var(--size-label); font-weight: 500; letter-spacing: 0.12em; text-transform: uppercase; line-height: 1; color: var(--accent); }
deck-stage .top-chrome { top: 44px; }
deck-stage .footer-chrome { bottom: 36px; font-size: var(--size-caption); letter-spacing: 0.14em; opacity: 0.65; }
/* the safety-pin SVG (<svg class="pin-illustration">), always off-axis; set its width (110-640 px) per slide */
deck-stage .pin-illustration { display: block; width: 240px; height: auto; color: var(--c-ink); transform: rotate(-8deg); }
deck-stage .pin-illustration.tilt-right { transform: rotate(14deg); }
deck-stage .stamp { align-self: flex-start; padding: 8px 21px; border: 3px solid var(--c-red); border-radius: 0; color: var(--c-red); font-family: var(--font-label); font-size: var(--size-label); font-weight: 500; letter-spacing: 0.18em; text-transform: uppercase; line-height: 1.2; transform: rotate(-4deg); }
/* the universal card: <div class="card pinned-card">; add pinned-card-alt or pinned-card-alt2 to break up neighbouring cards */
deck-stage .pinned-card { padding: var(--gap); background-color: var(--c-cream); border: 1.5px solid var(--c-ink); border-radius: 4px; box-shadow: 5px 6px 0 0 var(--c-ink); }
deck-stage .pinned-card.pinned-card-alt { background-color: var(--c-paper-2); }
deck-stage .pinned-card.pinned-card-alt2 { background-color: var(--c-paper-extra); transform: rotate(0.6deg); }
/* the hand-counted step numeral, and a hand-drawn underline inside a scribble */
deck-stage .number-script { font-family: 'Caveat', 'Long Cang', cursive; font-size: 64px; font-weight: 700; line-height: 1; color: var(--c-ink); }
deck-stage .scribble .underline { border-bottom: 2px solid var(--c-ink); }
```


## Overview

Pin & Paper is a **field-notebook editorial system** built on a single material premise: every slide is yellow legal-pad paper. The paper is rendered through a base color (`{colors.paper}` — saturated cadmium yellow), two soft radial-gradient highlights (upper-left light, lower-right shadow), and a non-optional fractal-noise grain overlay on an `::after` pseudo-element with multiply blend. This stack creates a surface that reads as physical paper under raking light. Without the grain, the system collapses into flat cartoon-yellow; the texture is foundational, not decorative.

The typeface stack is a deliberate three-voice editorial pairing. **Space Grotesk** at weight 600–700 carries every printed headline and display moment — its tight geometric character at heavy weights reads as a poster or notice-board printout. **Caveat** (a hand-script face) carries every handwritten moment: marginalia, "me" voice annotations, step numerals, oversized script ordinals. Caveat is the system's personal-voice mechanism — wherever script appears, the tone shifts from "official notice" to "handwritten note in the margin." **DM Mono** at weight 500 carries every archival metadata tag: top-chrome brand lockup, footer meta, source attribution, axis labels. The three voices — print headline, handwritten note, archival catalog tag — are non-overlapping, and the system's editorial rhythm depends on them staying in their lanes.

The palette is anchored to a yellow-and-blue complementary pair. **Paper yellow** (`{colors.paper}` and its three close variants) is every surface. **Ink blue** (`{colors.ink}` — a deep cobalt #1F3A8A) is every text moment, every border, every divider, every pin illustration. **Cream** (`{colors.cream}`) is the card background — a calmer off-white-ivory tone that lets cards visually recede from the loud yellow page. **Cinnabar red** (`{colors.red}` — #C2342B) is used in two specific roles only: the rotated rubber-stamp component and a negative mark (a "no" in a comparison). Red is never used as text, fill, or border outside these two roles. Tertiary colors (olive, orange, kraft) exist in the token list but are not actively deployed in the source.

Depth is created through a single signature mechanism: **the hard offset shadow**. Every card carries a `5px 6px 0 0 {colors.ink}` shadow — a solid ink-blue rectangle offset down and to the right with zero blur. This shadow plus the 4px micro-radius corner plus the 1.5px ink border defines the universal card pattern (`{components.pinned-card}`). Cards look pinned and slightly lifted from the page; the hard offset is the system's only depth language.

**Density philosophy: medium-dense, populated.** Pin & Paper reads as authoritative when its cards are pinned across the page in a clear arrangement — typically 3 to 6 cards per slide, each carrying a heading, a body block, and often a handwritten marginal annotation. A slide with one centered headline and otherwise empty space reads as broken — the system was designed as a populated field-notebook page, and a notebook page that's mostly blank reads as incomplete. Cards should be filled; pins should appear; the handwritten layer should add a marginal note in at least half the slides. The exception is the cover and section-divider slides, which are sparser by convention but compensate with oversized display type (`--size-display`, 160px) and large pin illustrations.

**Key Characteristics:**
- Yellow paper background (`{components.paper-surface}`) with two layered radial gradients and a non-optional fractal-noise grain overlay (`{components.paper-grain-overlay}`) on every slide.
- Deep cobalt-blue ink (`{colors.ink}`) as the universal text, border, divider, and pin-illustration color.
- Cream card surfaces (`{components.pinned-card}`) with 1.5px ink borders, 4px micro-radius, and **a hard ink-blue offset shadow** (5px 6px, zero blur).
- Hand-drawn safety-pin SVG illustrations (`{components.pin-illustration}`) — closed and open variants — pinned to cards at slight rotation angles.
- Three-voice typography: Space Grotesk for print headlines, Caveat hand-script for personal voice, DM Mono for archival labels.
- A signature cinnabar-red rotated rubber stamp (`{components.stamp}`) for status marks (CONFIDENTIAL, RECEIVED, etc.).
- 4px micro-radius on every card.
- Slight panel rotation (0.6 degrees, `{components.pinned-card-alt2}`) on one card for the "pinned-askew" effect.

## Colors

### Palette

- **Paper Yellow** (`{colors.paper}` — #EFE56A): The dominant surface color. Saturated cadmium yellow. Combined with the layered radial gradients and grain overlay, this is what makes the slide read as physical paper.
- **Paper Light** (`{colors.paper-2}` — #F5ECA0): Lighter, less saturated yellow. Used as an alternate card fill (`{components.pinned-card-alt}`) to break adjacent same-tone cards.
- **Paper Deep** (`{colors.paper-3}` — #E8D85A): Deeper, more saturated yellow. A reserved tone for higher-contrast moments.
- **Paper Extra** (`{colors.paper-extra}` — #FBE6A4): Warm yellow with a hint of cream, used as the most differentiated card variant (`{components.pinned-card-alt2}`), paired with a slight rotation.
- **Cream** (`{colors.cream}` — #F8F1D6): The card background. A soft off-white ivory that lets cards recede from the loud yellow page. Used on every standard card surface.
- **Kraft** (`{colors.kraft}` — #C9A66B): A warm tan/kraft tone. Defined in the token system but not actively used in the source.
- **Ink Blue** (`{colors.ink}` — #1F3A8A): Deep cobalt navy. The universal text, border, divider, pin illustration, and shadow color. The system's structural identity.
- **Ink Soft** (`{colors.ink-soft}` — #2D4FB8): A slightly lighter cobalt variant; available but rarely used.
- **Ink Line** (`{colors.ink-line}` — #3457C4): A slightly brighter cobalt for line decorations; rarely used.
- **Ink Deep** (`{colors.ink-deep}` — #0E1430): Near-black with a slight blue cast. The body text color (the Theme CSS sets it as `--ink`).
- **Cinnabar Red** (`{colors.red}` — #C2342B): The stamp color and the color of a negative mark. Used only in two roles — never as a general accent.
- **Olive** (`{colors.olive}`) and **Orange** (`{colors.orange}`): Defined but inactive. Available as reserved tertiary tones.

### Defaults

- **Default slide surface**: `{components.paper-surface}` — yellow paper with layered gradients. Always.
- **Default surface grain**: `{components.paper-grain-overlay}` at opacity 0.35 with multiply blend. Non-optional.
- **Default primary headline color**: `{colors.ink}` on yellow surfaces; `{colors.paper}` on ink surfaces.
- **Default body text color**: `{colors.ink-deep}` on yellow/cream; `{colors.paper}` on ink (with `opacity: 0.85` for muted lead).
- **Default card surface**: `{colors.cream}` (`{components.pinned-card}`). Reach for `{colors.paper-2}` (`{components.pinned-card-alt}`) or `{colors.paper-extra}` (`{components.pinned-card-alt2}`) to break up adjacent same-tone cards.
- **Default border color**: `{colors.ink}` at 1.5px. Always.
- **Default shadow**: `5px 6px 0 0 {colors.ink}` (hard offset, zero blur).
- **Default label / metadata color**: `{colors.ink}`; the footer chrome sits at opacity 0.65.
- **Default scribble / handwritten color**: `{colors.ink-line}`, the cobalt the `.scribble` rule sets; the `.number-script` numeral is `{colors.ink}`. Caveat is always ink-blue on yellow.
- **Default stamp color**: `{colors.red}` — the only routine use of red.

Cream is the card fill; yellow is the page fill. Mixing these breaks the visual hierarchy: a yellow card on a yellow page disappears; a cream card on a cream page collapses the layered-paper reading.

## Typography

### Font Family

The system loads three web fonts: **Space Grotesk** (weights 400, 500, 600, 700) carries all printed display and body type; **Caveat** (weights 500, 600, 700) carries all handwritten / personal-voice moments; **DM Mono** (weights 400, 500) carries all archival metadata.

The emotional register of each face is distinct and load-bearing:
- Space Grotesk reads as **printed, official, typeset** — the voice of the document itself.
- Caveat reads as **handwritten, personal, a note in the margin** — the voice of the person reading the document.
- DM Mono reads as **archival, catalog-card, indexical** — the voice of the system filing the document.

A key inline mixing rule: **a `<small>` element nested inside a stat figure is set in Caveat** for unit suffixes (like `M`, `×`, `%`), at `--size-subtitle` (44px) or larger. The handwritten suffix preserves the hand-counted feeling of the numeral.

A second inline mixing rule: **a `.underline` span inside `.scribble` text gets a 2px solid ink-blue underline** — used to mimic an underline drawn by hand for emphasis.

### Type Scale

Every size below is a Theme CSS variable or the size a Theme CSS rule sets.

| Token | Size | Family | Weight | Use |
|---|---|---|---|---|
| `{typography.scribble-mega}` | `--size-hero` (168px) | Caveat | 700 | Decorative oversized quote-mark glyph |
| `{typography.display-mega}` | `--size-display` (160px) | Space Grotesk | 700 | Cover headline (h1) |
| `{typography.display-section}` | `--size-display` (160px) | Space Grotesk | 700 | Section-divider headline (h1) |
| `{typography.display-stat}` | `--size-hero` (168px) | Space Grotesk | 700 | Hero stat figure |
| `{typography.h1-cta}` | `--size-display` (160px) | Space Grotesk | 700 | Closing CTA headline (h1) |
| `{typography.h1-chart}` | `--size-title` (96px) | Space Grotesk | 700 | Chart-slide headline (h2) |
| `{typography.h2}` | `--size-title` (96px) | Space Grotesk | 700 | Standard agenda or stats headline (h2) |
| `{typography.h2-md}` | `--size-title` (96px) | Space Grotesk | 700 | Section heading inside dense slides |
| `{typography.h2-sm}` | `--size-title` (96px) | Space Grotesk | 700 | Notice-slide headline |
| `{typography.scribble-lg}` | `.number-script` (64px) | Caveat | 700 | Process step numerals |
| `{typography.scribble-md}` | `.number-script` (64px) | Caveat | 700 | CTA step numerals, large script accents |
| `{typography.quote-text}` | the quote layout's blockquote | Space Grotesk | 500 | Pull-quote body |
| `{typography.scribble-sm}` | `.scribble` (48px) | Caveat | 600 | Handwritten marginal note on cover, notice-card meta |
| `{typography.scribble-xs}` | `.scribble` (48px) | Caveat | 600 | In-card handwritten annotation |
| `{typography.card-row}` | `--size-subtitle` (44px) | Space Grotesk | 600 | Agenda row label |
| `{typography.card-h3}` | `--size-subtitle` (44px) | Space Grotesk | 700 | Card title (h3) |
| `{typography.card-h3-sm}` | `--size-body` (30px) | Space Grotesk | 700 | Sub-card heading |
| `{typography.body}` | `--size-body` (30px) | Space Grotesk | 400 | Standard body paragraph |
| `{typography.body-md}` | `--size-body` (30px) | Space Grotesk | 400 | Body inside tables |
| `{typography.body-sm}` | `--size-body` (30px) | Space Grotesk | 400 | Compact body inside dense cards |
| `{typography.body-list}` | `--size-body` (30px) | Space Grotesk | 400 | List item inside a card |
| `{typography.label-top}` | `--size-label` (24px) | DM Mono | 500 | Top-chrome brand lockup and meta |
| `{typography.label-meta}` | `--size-label` (24px) | DM Mono | 500 | Date strip, attribution |
| `{typography.stamp}` | `--size-label` (24px) | DM Mono | 500 | Stamp text |
| `{typography.label-footer}` | `--size-caption` (24px) | DM Mono | 500 | Footer chrome |

### Defaults

- **Default primary content headline**: `{typography.h2}` (`--size-title`, 96px Space Grotesk 700).
- **Default cover / opening headline**: `{typography.display-mega}` (`--size-display`, 160px).
- **Default section-break headline**: `{typography.display-section}` (`--size-display`, 160px).
- **Default body paragraph size**: `{typography.body}` (`--size-body`, 30px), on dense multi-card slides too: cut words, not size.
- **Default card heading**: `{typography.card-h3}` (`--size-subtitle`, 44px) for standard cards; `{typography.card-h3-sm}` (`--size-body`, 30px, weight 700) for sub-cards.
- **Default stat figure**: `{typography.display-stat}` (`--size-hero`, 168px) — with a Caveat `<small>` suffix for unit (M, %, ×).
- **Default label / chrome size**: `--size-label` (24px) for the top chrome; `--size-caption` (24px) for the bottom.
- **Default handwritten annotation size**: `.scribble` (48px) for marginal notes; `.number-script` (64px) for step numerals.
- **Default weight for any display element**: 700.
- **Default weight for body**: 400.

When unsure, the canonical card composition is: a `--size-subtitle` (44px) Space Grotesk card heading + a `--size-body` (30px) Space Grotesk body paragraph + a `.scribble` (48px) Caveat handwritten note at the bottom. That three-layer typography rhythm (print headline, print body, handwritten margin note) is the system's most recognizable internal pattern.

### Signature Treatments

These treatments are **non-optional whenever the corresponding element type is used**:

- **Every slide carries the paper-grain overlay (`{components.paper-grain-overlay}`).** Without it, the paper aesthetic collapses. The grain is part of the surface, not a decorative flourish.
- **Every card is a `{components.pinned-card}`: a 1.5px solid ink border, 4px border-radius, AND a hard ink-blue offset shadow (5px 6px, zero blur).** All three together — missing the shadow makes the card feel un-pinned; missing the border makes it feel un-printed.
- **Caveat is always ink-blue** (`{colors.ink}`) on yellow/cream surfaces, and always paper-yellow on ink surfaces. Caveat in any other color does not exist.
- **Pin illustrations (`{components.pin-illustration}`) are always rotated off-axis** (typical range: -14° to +20°). A pin rendered at 0° rotation breaks the hand-pinned aesthetic.
- **The stamp component (`{components.stamp}`) is always rotated -4°** with a 3px solid red border, red mono text, and zero radius. Stamp text is always DM Mono uppercase.
- **Every Space Grotesk display headline uses negative letter-spacing** in the -0.02 to -0.04em range. Tighter for larger sizes.
- **Hand-script numerals (`{components.number-script}`, Caveat at 64px) are the only step-numbering mechanism** in process diagrams and ordered CTA lists. Don't substitute Space Grotesk numerals.
- **The top-chrome lockup includes the inline `#mark` SVG glyph** alongside the brand text. The glyph is part of the brand identity, not optional.

### Typography Principles

The rhythm of Pin & Paper is **printed headline + printed body + handwritten margin note + mono archival tag** — four voices, each in its assigned face. Switching any voice (e.g., setting a marginal note in Space Grotesk, or a body paragraph in Caveat) collapses the system's editorial register.

Italic letterforms are not used. Underline is used only on `.underline` spans inside `.scribble` text (2px solid ink). Bold inside body is rare; emphasis is achieved either by switching to a heavier Space Grotesk weight at a larger size, or by adding a Caveat handwritten annotation below.

## Layout

### Canvas System

Slides are the 1920×1080 sections of the deck stage. Content flows inside the base padding (`--pad-y` 96px top and bottom, `--pad-x` 120px left and right), with card rows laid out as `.cards` grids. The two chrome bands and the pin illustrations are absolutely-positioned overlays.

### Padding and Anchoring

| Anchor | Value | Use |
|---|---|---|
| `--pad-x` | 120px | Left and right content inset on every slide |
| `--pad-y` | 96px | Top and bottom content inset (clear of the chrome bands) |
| chrome inset | 64px | Left and right inset of the top and footer chrome |
| `--gap` | 32px | Gap between cards and between a slide's blocks |

Cards take `--gap` (32px) internal padding on every side.

### Chrome Frame

Every slide carries a **top chrome band** (`{components.top-chrome}`) at 44px top / 64px sides — a brand lockup on the left (with inline #mark SVG glyph) and a meta-tag pair on the right. The chrome is DM Mono uppercase at `--size-label` (24px) with 0.12em tracking.

Every slide also carries a **footer chrome** (`{components.footer-chrome}`) at 36px bottom / 64px sides — typically a source attribution on the left and the slide counter on the right. The footer is DM Mono uppercase at `--size-caption` (24px) with 0.14em tracking at 65% opacity.

## Depth and Elevation

### Hard Offset Shadow (Primary Depth)

The system's only depth treatment is the **hard ink-blue offset shadow** on every card: `5px 6px 0 0 {colors.ink}`, as `{components.pinned-card}` sets it. The shadow is always solid, always offset down-right, always zero blur. There are no blurred drop shadows anywhere in the system.

### Paper Texture Depth

The fractal-noise grain (`{components.paper-grain-overlay}`) at opacity 0.35 with multiply blend adds a subtle perceived depth — the texture creates micro-variation that reads as paper fiber. This is depth at the surface level, not at the element level.

### Pin Illustrations as Depth Signal

The hand-drawn safety-pin SVGs positioned absolutely over the top edge of cards, overlapping it and tilted -6° to -12°, create the visual illusion that the card has been pinned to the page. The pin is the depth narrative: a pin appearing at the top of a card explains why the card has a shadow and a rotation.

### Slight Rotation on Alternate Cards

The `{components.pinned-card-alt2}` variant carries a slight rotation (`transform: rotate(0.6deg)`) that reads as a sheet of paper pinned slightly askew. This is a deliberate imperfection — used sparingly (one or two cards per slide), not on every card.

## Shapes and Treatment

### Border Radius

| Value | Use |
|---|---|
| 0 (square) | Stamp, pin glyphs, page numbers |
| 4px | Cards, panels, table containers, image wrappers — the system's micro-radius |

The system uses a **4px micro-radius** on every card — small enough to read as "printed corner with slight bleed" rather than rounded UI.

### Border Weights

- **1.5px solid `{colors.ink}`** — the universal card border. Used on every cream card, every table container, every panel.
- **1.5px dashed rgba(31,58,138,.45)** — used as a dotted separator between agenda rows, between CTA steps, and at the top of source notes inside cards. Adds the "graph-paper line break" feel.
- **3px solid `{colors.red}`** — used only on the stamp component (`{components.stamp}`).
- **2px solid `{colors.ink}`** — used only on the `.underline` span inside a `.scribble`.

### Decorative Element Types

**Pin illustration (`{components.pin-illustration}`)** — The defining visual signature. A hand-drawn safety-pin SVG (two variants: closed and open) rendered in `currentColor` and rotated at a slight angle. Pins appear at the top of cards, as decorative overlays on the cover, as oversized accent illustrations on section dividers (set far wider than the 240px default), and pinned to agenda rows. The pin is the system's voice — wherever a pin appears, the page reads as a pinned document.

**Stamp (`{components.stamp}`)** — A cinnabar-red rotated rubber-stamp tag with 3px solid red border, red mono uppercase text, and -4° rotation. Used for status marks (CONFIDENTIAL, RECEIVED). The stamp is one of the two roles where red is used in this system.

**Scribble (`{components.scribble}`)** — A Caveat hand-script text block, often rotated -1.5° to -3° for the "handwritten" feel. Used for marginal notes, "me" voice annotations, large script accents. May include `.underline` spans for handwritten emphasis.

**Pinned card (`{components.pinned-card}`)** — The universal card pattern, written `<div class="card pinned-card">`: cream fill, 1.5px ink border, 4px micro-radius, 5px 6px hard ink offset shadow. Often carries a pin illustration overlapping its top edge. Two alternate fills (`{components.pinned-card-alt}`, `{components.pinned-card-alt2}`) break up adjacent same-tone cards.

**Top chrome lockup** — The brand text accompanied by an inline #mark SVG glyph (a circle on the right with an arrow shaft pointing left). The glyph is part of the brand's identity.

**Dashed border separators** — Used as inter-row dividers in agenda lists, CTA step lists, and inside cards as source-attribution separators. Always `1.5px dashed rgba(31,58,138,.45)`.

**Process / CTA script numerals (`{components.number-script}`)** — Caveat ordinals at 64px inside cards or list rows. The hand-script number signals "step counted by hand, not by an algorithm."

**Oversized script quote-mark** — A Caveat glyph at `--size-hero` (168px) rendered as the opening glyph on the quote slide. The script size pushes into the realm of decoration; the glyph is so large that it functions as composition, not punctuation.

## Do's and Don'ts

### Do
- Apply the paper-grain overlay (`{components.paper-grain-overlay}`) to every slide. The texture is foundational to the paper reading.
- Set every card with the universal pattern: 1.5px ink border + 4px radius + hard ink offset shadow. The three together define the card.
- Use Space Grotesk weight 700 in mixed case (with negative letter-spacing) for every printed headline.
- Use Caveat for every handwritten or personal-voice moment — marginal notes, step numerals. The script is the system's "me" voice.
- Use DM Mono uppercase at 0.12–0.18em tracking for every archival tag, chrome label, and footer string.
- Rotate every pin illustration off-axis (typical range -14° to +20°). A pin at 0° rotation breaks the hand-pinned aesthetic.
- Populate cards. The system reads as authoritative when 3–6 cards are pinned across the page, each with heading + body + marginal note.
- Use the rotated stamp component (`{components.stamp}`) for status marks. The -4° rotation is its identity.
- Pair a Caveat step numeral with a Space Grotesk card heading inside process and CTA lists. The script numeral is the system's ordering voice.
- Use a slight rotation (`{components.pinned-card-alt2}`, 0.6°) on one card per slide for the "pinned-askew" effect. Don't rotate every card.

### Don't
- Don't omit the paper-grain overlay. Without it, the surface collapses into flat cartoon-yellow.
- Don't substitute a different list marker for the Caveat hand-script numeral. Step numbers are always hand-script.
- Don't use red outside the stamp and a negative mark. Red is a two-role accent only.
- Don't render pin illustrations at 0° rotation. The off-axis tilt is what makes them read as physical pins.
- Don't use blurred shadows. Cards use hard ink-blue offset shadows only.
- Don't fill a card with yellow on the yellow page surface. Cards are cream; the contrast between cream cards and yellow page is the layered-paper signal.
- Don't put body copy in Caveat. The hand-script is for marginal notes and accents, never paragraphs.
- Don't put headline copy in DM Mono. Mono is the archival voice, not the editorial voice.
- Don't use radius larger than 4px on cards. The micro-radius is the printed-corner signal; larger radius collapses into generic UI.
- Don't compose a near-empty slide. The system was designed as a populated notebook page; sparseness reads as broken.

## Responsive Behavior

The deck stage scales, navigates and prints the slides; draw none of this.

## CJK & International Content

### Recommended Chinese Pairing

| Role | Latin face | Chinese face | Weight |
|---|---|---|---|
| Display / headline (Space Grotesk 700) | Space Grotesk | 龙藏体 Long Cang | 400 (only weight available) |
| Body (Space Grotesk 400) | Space Grotesk | 霞鹜文楷 LXGW WenKai | 400 |
| Handwritten / scribble (Caveat) | Caveat | 龙藏体 Long Cang | 400 |
| Label / mono (DM Mono UPPERCASE tracked) | DM Mono | 霞鹜文楷 LXGW WenKai | 400 (do not force monospace on CJK) |

### Mixed-Content Strategy

Strategy A — extend each token's `fontFamily` to include the Chinese face after the Latin face. Space Grotesk display tokens become `"Space Grotesk, Long Cang, Helvetica Neue, Arial, sans-serif"`; Space Grotesk body tokens become `"Space Grotesk, LXGW WenKai, Helvetica Neue, Arial, sans-serif"`; Caveat tokens become `"Caveat, Long Cang, cursive"`. Latin glyphs render in the original face; CJK falls through automatically.

### Loading

The font links of this system. Copy them into the deck's `<head>` unchanged
(`shared/html-template.md`); the renderer caches and inlines them. They load every Latin and
Simplified Chinese family the Theme CSS names.

```html
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link href="https://fonts.googleapis.com/css2?family=Space+Grotesk:wght@400;500;600;700&family=Caveat:wght@500;600;700&family=DM+Mono:wght@400;500&family=Long+Cang&display=swap" rel="stylesheet">
<link href="https://cdn.jsdelivr.net/npm/lxgw-wenkai-webfont@1.7.0/lxgwwenkai-regular.css" rel="stylesheet">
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

Pin & Paper is the strongest fit for Chinese in this entire library. The yellow legal-pad surface, the cobalt ink, the safety-pin illustrations, and the field-notebook register all translate naturally into Chinese — the system reads as a 笔记本 / 手账 page in either script.

**龙藏体 Long Cang** is a hard-pen handwritten Chinese face — the brushless, ballpoint-on-paper equivalent of Chinese handwriting. It is the perfect Chinese substitute for the Space Grotesk + Caveat dual-role headline-and-scribble voices in this system. Long Cang at large sizes (96–168px) reads as a confident handwritten field-note headline — exactly what Pin & Paper is trying to evoke. Use it for both display headlines and the Caveat-equivalent scribble layer. Layering two visually-distinct hand-script faces in pure Chinese is unnecessary; Long Cang carries both roles.

**霞鹜文楷 LXGW WenKai** is a kaishu-derived body face designed for screen reading — it carries the warmth and slight irregularity of handwritten 楷书 but stays legible at body size (`--size-body`, 30px). It is the strongest counterweight to Long Cang's handwritten display and matches the system's "field-notebook personal voice" register exactly. Set every Chinese body paragraph in LXGW WenKai 400.

The pin illustrations, the rotated red stamp, the cream cards with hard ink offset shadows — all transfer unchanged.

The system's most recognizable rhythm (printed headline + printed body + handwritten margin note) becomes (Long Cang headline + LXGW WenKai body + Long Cang margin note in a slightly different size). The voice distinction in pure Chinese comes from size, rotation, and color rather than from face swap — Long Cang at 48px rotated -3° in the margin reads clearly as "marginal annotation" against Long Cang at 96px upright in the headline.

DM Mono uppercase tracked labels do not transfer to CJK. Chinese metadata in the top chrome should use LXGW WenKai 400 mixed case with letter-spacing 0. Pure Latin metadata (date strings, source URLs) stays in DM Mono.

### Known CJK Gap

Long Cang and LXGW WenKai are visually adjacent — both carry handwritten kaishu DNA. The three-voice editorial pairing (print / handwritten / archival) collapses into a two-voice pairing in pure Chinese (handwritten-display / handwritten-body / archival-Latin-only). This is not a bug — pure-Chinese decks in Pin & Paper read as more uniformly hand-touched than their Latin counterparts, which is actually closer to the field-notebook aesthetic the system aims for.

## Iteration Guide

1. Every new slide background is the paper-surface (`{components.paper-surface}`) with the grain overlay (`paper-grain-overlay` on the `<section>`, drawn on its `::after`). Don't skip the texture.
2. Every new card uses the universal pattern, `<div class="card pinned-card">`: cream fill, 1.5px ink border, 4px radius, hard ink offset shadow. Don't customize.
3. Every new headline is Space Grotesk weight 700 mixed case with negative letter-spacing. Don't reach for a different weight.
4. Every new step numeral or ordered-list marker is a `{components.number-script}` (Caveat hand-script at 64px). Don't substitute a numeric font.
5. Every new label or metadata tag is DM Mono uppercase with 0.12–0.18em tracking.
6. Every new pin illustration is rotated off-axis. Choose closed (#pin) for a "secured" feel; open (#pin-open) for a "lifted" feel.
7. To add personal voice to a card, append a `.scribble` marginal note at the bottom — usually with a `.underline` span for handwritten emphasis.
8. To mark a card with status, place the stamp component (`{components.stamp}`) at a slight rotation in the upper area of the card.
9. To break up adjacent same-tone cards, alternate between cream (`pinned-card`), paper-2 (add `pinned-card-alt`) and paper-extra (add `pinned-card-alt2`, which also tilts the card) fills.

## Known Gaps

- The pin illustrations are embedded as inline SVG symbol definitions at the top of the document. New slides that need pin illustrations must reference them via `<use href="#pin">` or `<use href="#pin-open">` — and the symbol definitions must be present in the document.
- The fractal-noise grain overlay uses a data-URI SVG with `feTurbulence`. Some browsers (especially older Safari versions) may render the noise inconsistently.
- The Caveat font carries hand-script ligatures and may render inconsistently between operating systems. Default fallback is `cursive` which varies wildly across systems.
- The `kraft`, `olive`, and `orange` color tokens are defined but inactive in the source. They are reserved for future extension but have no current role.
- The paper-grain overlay uses `mix-blend-mode: multiply`, which suits the paper surface only; on a dark surface it turns the slide muddy.
- The bar chart and line chart components use SVG with manually-positioned points. There is no data-binding layer.
- The hand-drawn pin SVG is a fixed-path illustration. Re-coloring works via `currentColor`, but the pin proportions cannot be adjusted without editing the SVG path data.
