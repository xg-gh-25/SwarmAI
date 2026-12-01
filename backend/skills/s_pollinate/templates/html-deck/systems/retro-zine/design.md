---
version: alpha
name: Retro Zine
register: playful
description: "A risograph-zine editorial system on warm khaki paper with a deep forest-green accent and ink-black structure. Display type runs in Bebas Neue (condensed industrial sans, uppercase, generously tracked); body type runs in Space Grotesk at weight 300–500; handwritten emphasis runs in Caveat. A subtle SVG grain overlay sits over every slide, reinforcing the printed-paper feel. The aesthetic borrows from independent press, mid-century activist posters, and DIY zine culture: slightly rotated stamp marks, collage layouts, drop caps, and offset paper-on-paper shadows. The effect is hand-printed editorial — warm but disciplined, confident but tactile."

colors:
  bg: "#C8B99A"
  bg-dark: "#B8A98A"
  green: "#008F4D"
  green-light: "#00A85D"
  black: "#1A1A1A"
  white: "#F4EFE6"

color-aliases:
  line: black

typography:
  display-hero:
    fontFamily: "'Bebas Neue', sans-serif"
    fontWeight: 400
    lineHeight: 0.85
    letterSpacing: 0.04em
    textTransform: uppercase
  display-cover:
    fontFamily: "'Bebas Neue', sans-serif"
    fontWeight: 400
    lineHeight: 0.88
    letterSpacing: 0.04em
    textTransform: uppercase
  display:
    fontFamily: "'Bebas Neue', sans-serif"
    fontWeight: 400
    lineHeight: 0.9
    letterSpacing: 0.04em
    textTransform: uppercase
  headline:
    fontFamily: "'Bebas Neue', sans-serif"
    fontWeight: 400
    lineHeight: 0.95
    letterSpacing: 0.03em
    textTransform: uppercase
  headline-md:
    fontFamily: "'Bebas Neue', sans-serif"
    fontWeight: 400
    lineHeight: 0.95
    letterSpacing: 0.03em
    textTransform: uppercase
  statement:
    fontFamily: "'Bebas Neue', sans-serif"
    fontWeight: 400
    lineHeight: 1.1
    letterSpacing: 0.02em
    textTransform: uppercase
  title:
    fontFamily: "'Bebas Neue', sans-serif"
    fontWeight: 400
    lineHeight: 1.1
    letterSpacing: 0.04em
    textTransform: uppercase
  number-hero:
    fontFamily: "'Bebas Neue', sans-serif"
    fontWeight: 400
    lineHeight: 1.0
    letterSpacing: 0.02em
  number-md:
    fontFamily: "'Bebas Neue', sans-serif"
    fontWeight: 400
    lineHeight: 1.0
    letterSpacing: 0.02em
  drop-cap:
    fontFamily: "'Bebas Neue', sans-serif"
    fontWeight: 400
    lineHeight: 0.8
    letterSpacing: 0.02em
  body:
    fontFamily: "'Space Grotesk', sans-serif"
    fontWeight: 400
    lineHeight: 1.7
  body-md:
    fontFamily: "'Space Grotesk', sans-serif"
    fontWeight: 400
    lineHeight: 1.6
  label-eyebrow:
    fontFamily: "'Bebas Neue', sans-serif"
    fontWeight: 400
    lineHeight: 1.2
    letterSpacing: 0.2em
    textTransform: uppercase
  label-spaced:
    fontFamily: "'Space Grotesk', sans-serif"
    fontWeight: 600
    lineHeight: 1.2
    letterSpacing: 0.25em
    textTransform: uppercase
  caption-feature:
    fontFamily: "'Bebas Neue', sans-serif"
    fontWeight: 400
    lineHeight: 1.2
    letterSpacing: 0.2em
    textTransform: uppercase
  hand-script:
    fontFamily: "'Caveat', cursive"
    fontWeight: 600
    lineHeight: 1.3
  hand-script-sm:
    fontFamily: "'Caveat', cursive"
    fontWeight: 400
    lineHeight: 1.3
  hand-script-lg:
    fontFamily: "'Caveat', cursive"
    fontWeight: 600
    lineHeight: 1.3

spacing:
  slide-pad: "96px 120px"
  card-pad: 32px
  gap-lg: 96px
  gap: 32px

components:
  grain-overlay:
    backgroundImage: "SVG fractal-noise filter, 260×260 tile"
    opacity: 0.07
    zIndex: 10
    description: "SVG grain overlay above all of a slide's content, set by class=\"grain-overlay\" on the <section>. Imitates the print-grain texture of a risograph or letterpress page. Pointer-events disabled. Required on every slide."
  card:
    border: "3px solid {colors.black}"
    description: "Generic outlined card with a 3px solid black border and square corners on khaki background. The system's default content container."
  stamp:
    transform: "rotate(-2deg)"
    border: "3px solid {colors.black}"
    padding: "10px 20px"
    display: inline-block
    description: "A bordered label tilted -2deg to read as a hand-pressed ink stamp or applied label. Reserve for badges, callouts, and decorative overlays."
  stamp-mark:
    background: "{colors.black}"
    color: "{colors.green}"
    fontFamily: "'Bebas Neue', sans-serif"
    padding: "10px 32px"
    border: "3px solid {colors.green}"
    transform: "rotate(-8deg)"
    letterSpacing: 0.1em
    description: "Approval / status stamp — black background, green text, green 3px border, rotated -8deg. Used as a 'stamp of authenticity' callout."
  ribbon-bar:
    background: "{colors.green}"
    color: "{colors.white}"
    padding: "10px 20px"
    description: "Solid green color-block that contains light cream text — used as section labels and accent strips."
  inline-highlight:
    background: "{colors.black}"
    color: "{colors.bg}"
    padding: "2px 10px"
    fontWeight: 600
    description: "Black-on-khaki marker highlight applied inline inside body paragraphs to lift a phrase. The print equivalent of a marker pen swipe."
  drop-cap:
    float: left
    fontFamily: "'Bebas Neue', sans-serif"
    color: "{colors.green}"
    lineHeight: 0.8
    marginRight: 16px
    description: "Oversized green initial cap at the start of an editorial paragraph. Bebas Neue, line-height 0.8, floated left so body text wraps around."
  card-offset:
    background: "{colors.white}"
    border: "3px solid {colors.black}"
    boxShadow: "16px 16px 0 {colors.green}"
    description: "Card with a paper-on-paper offset effect — a solid green slab sits 16px behind the card, offset down-and-right, as a hard unblurred offset."
  divider-stub:
    width: 96px
    height: 4px
    background: "{colors.white} or {colors.green}"
    description: "Short solid horizontal rule used as a centered visual breath above/below a statement or closing title. 4px tall."
---

## On the deck stage

This system is used on Pollinate's fixed 1920×1080 `<deck-stage>`: start from
`shared/html-template.md`. The **Theme CSS** below goes into `src/shared.css` right after
`shared/viewport-base.css`. It sets this system's palette (`--c-*`), the roles the base styles
read (`--slide-bg`, `--ink`, `--accent` …), its font stacks with their Simplified Chinese
faces, its type scale in stage pixels, and a few signature classes. Its font links are under
§ CJK & International Content › Loading.

The rest of this document describes the source template the system was drawn from. Sizes it
Every size in this document is a stage pixel the Theme CSS sets. Navigation, slide transitions, progress bars,
nav buttons and keyboard hints it describes belong to that source template: the deck stage
navigates, so do not draw them on slides. Where it shows a slide number, write the empty
marker `<span data-slide-counter><span data-slide-number="2"></span> / <span data-slide-total="2"></span></span>`; the deck runtime fills in the number and the total
when the deck is rendered.

## Theme CSS

```css
/* Retro Zine: Theme CSS for the 1920x1080 deck stage. Paste it whole into src/shared.css
   after shared/viewport-base.css (shared/html-template.md). */
:root {
    /* palette */
    --c-bg: #C8B99A;
    --c-bg-dark: #B8A98A;
    --c-green: #008F4D;
    --c-green-light: #00A85D;
    --c-black: #1A1A1A;
    --c-white: #F4EFE6;
    /* roles read by viewport-base.css */
    --stage-bg: var(--c-bg);
    --slide-bg: var(--c-bg);
    --ink: var(--c-black);
    --ink-muted: rgba(26, 26, 26, 0.72);
    --accent: var(--c-green);
    --rule: var(--c-black);
    /* fonts: Latin first, then Simplified Chinese, then generic */
    --font-display: 'Bebas Neue', 'Noto Serif SC', sans-serif;
    --font-body: 'Space Grotesk', 'Noto Serif SC', sans-serif;
    --font-label: 'Bebas Neue', 'Noto Serif SC', sans-serif;
    /* type scale, stage px */
    --size-display: 160px;
    --size-title: 96px;
    --size-subtitle: 44px;
    --size-body: 30px;
    --size-label: 26px;
    --size-caption: 26px;
    --size-hero: 200px;
    --weight-display: 400;
    --weight-title: 400;
    --weight-body: 400;
    --leading-display: 0.9;
    --leading-title: 0.95;
    --leading-body: 1.6;
    --tracking-display: 0.04em;
    --tracking-title: 0.03em;
    --label-transform: uppercase;
    --label-tracking: 0.2em;
}
:root:lang(zh) { --weight-display: 900; --weight-title: 900; }
deck-stage .hand { font-family: 'Caveat', cursive; font-size: 48px; color: var(--accent); }
deck-stage > section.green { background-color: var(--accent); color: var(--c-white); --ink: var(--c-white); --ink-muted: rgba(244, 239, 230, 0.8); --accent: var(--c-black); }
deck-stage .stamp { padding: 10px 20px; border: 3px solid var(--ink); transform: rotate(-2deg); align-self: flex-start; }
/* on the <section>: class="grain-overlay" (every slide; the print grain above all content) */
/* grain: the parentheses of the SVG's own filter reference are written %28 %29 inside the data URI, so the renderer does not read that reference as a file of the work */
deck-stage > section.grain-overlay::after { content: ""; position: absolute; inset: 0; pointer-events: none; z-index: 10; opacity: 0.07; background-image: url("data:image/svg+xml;utf8,<svg xmlns='http://www.w3.org/2000/svg' width='260' height='260'><filter id='g'><feTurbulence type='fractalNoise' baseFrequency='0.8' numOctaves='3' stitchTiles='stitch'/></filter><rect width='100%' height='100%' filter='url%28%23g%29'/></svg>"); background-size: 260px 260px; }
/* <span class="drop-cap"> around the first letter of an editorial column's opening paragraph */
deck-stage .drop-cap { float: left; margin-right: 16px; font-family: 'Bebas Neue', var(--font-display); font-size: var(--size-title); line-height: 0.8; color: var(--c-green); border-radius: 0; }
/* the default content box: a 3px black outline, square corners */
deck-stage .card { border: 3px solid var(--ink); border-radius: 0; }
/* the paper-on-paper card: a cream card on a green slab 16px down and right */
deck-stage .card-offset { background-color: var(--c-white); color: var(--c-black); border: 3px solid var(--c-black); box-shadow: 16px 16px 0 var(--c-green); }
/* a green strip with cream tracked caps: a section label */
deck-stage .ribbon-bar { display: inline-block; align-self: flex-start; padding: 10px 20px; background-color: var(--c-green); color: var(--c-white); font-family: var(--font-label); font-size: var(--size-label); line-height: 1.2; letter-spacing: 0.2em; text-transform: uppercase; }
/* <span class="inline-highlight"> around a phrase in body text: the marker swipe */
deck-stage .inline-highlight { padding: 2px 10px; background-color: var(--c-black); color: var(--c-bg); font-weight: 600; }
/* the approval stamp: black, green caps, a green border, tilted -8deg */
deck-stage .stamp-mark { display: inline-block; align-self: flex-start; padding: 10px 32px; background-color: var(--c-black); color: var(--c-green); border: 3px solid var(--c-green); font-family: var(--font-display); font-size: var(--size-subtitle); line-height: 1.2; letter-spacing: 0.1em; text-transform: uppercase; transform: rotate(-8deg); }
/* a short centered rule above or below a statement or closing title */
deck-stage .divider-stub { align-self: center; width: 96px; height: 4px; background-color: var(--c-white); }
```


## Overview

Retro Zine is a **risograph-zine editorial system** on a warm khaki canvas (`{colors.bg}` — #C8B99A) with deep forest-green (`{colors.green}` — #008F4D) as the meaningful accent and ink-black (`{colors.black}` — #1A1A1A) as the structural color. The aesthetic borrows from independent press culture, mid-century activist posters, and DIY zine layouts: condensed industrial display type, hand-script emphasis, slightly rotated stamps, collage compositions, drop caps, and a print-grain overlay that ties every surface to a printed-paper register.

The typeface stack pairs three faces with distinct emotional roles. **Bebas Neue** is the display voice — a condensed, all-caps industrial sans with generous tracking (0.02–0.04em) used for every headline, statement, statistic, numeral, and label. Its compressed verticality is the system's visual identity; substituting any other display sans loses the zine voice. **Space Grotesk** is the body voice — a clean humanist geometric sans at weight 300–500 for paragraphs, set at `--size-body` (30px) in narrow columns, which preserves the magazine column-text density. **Caveat** is the hand-script voice — a casual ballpoint cursive used for author attributions, side notes, captions on display elements, and form-style "writing" fills. The three faces together read as "an editorial spread typeset by a small press."

The color philosophy is **earth + forest**: a warm khaki paper canvas, a deeper khaki tonal sibling for layered surfaces, deep forest-green for accents and accent surfaces, ink-black for structure and body, and an off-white cream (`{colors.white}` — #F4EFE6) for cards and inverted text fills. The white is deliberately not pure — it's a soft cream that sits as paper inside paper rather than as a hard rectangle. Green carries the system's emotional voice: it is what activates a section, what stamps approval, what marks the brand. The same hex (#008F4D) appears as drop caps, ribbon bars, inline labels, statement backgrounds, and the offset slab behind cards.

Depth comes from **paper-on-paper offset blocks** and **slight rotations**, not blurred shadows. The signature treatment: a `{components.card-offset}` carries a solid green slab sitting 16px down-and-right behind it, a hard unblurred offset. The visual effect is a layered paper or letterpress underprint rather than a soft drop shadow. Rotations on stamps (`-8deg` stamp mark, `-2deg` stamp) and on collage pieces (`-5deg` to `5deg`) add the hand-placed feeling.

**Density philosophy: medium-high.** The zine register depends on visual richness — collage compositions, multi-column editorial layouts, drop caps inside body text, tabular ledgers, ribbon-bar headers. A slide that holds only one centered headline reads as underdesigned; the zine voice expects a layout to be packed with editorial moves. The correct density is one dominant text moment supported by multiple subordinate components (decorative stamps, eyebrow labels, divider stubs, hand-script attributions, drop caps). Reserve true sparseness for the manifesto / statement moment where a single large quote dominates a solid green field.

**Key Characteristics:**
- Warm khaki paper canvas (`{colors.bg}`) + deep forest-green accent (`{colors.green}`) + ink-black structure (`{colors.black}`).
- An SVG grain overlay (`{components.grain-overlay}`) sits over every slide at 0.07 opacity, reinforcing the printed-paper register.
- Bebas Neue uppercase + tracked for every display moment; Space Grotesk at `--size-body` (30px) for body; Caveat for hand-script emphasis.
- 3px solid black structural borders divide regions; 2px borders subdivide.
- Paper-on-paper offset cards: a green slab sits 16px behind a cream card (`{components.card-offset}`).
- Stamps and collage pieces carry small rotations (-8°, -2°, -5° to +5°).
- Green drop caps, green ribbon bars, and green inline highlights mark editorial emphasis.

## Colors

### Palette
- **Background** (`{colors.bg}` — #C8B99A): The warm khaki paper canvas. The default surface for every slide. Saturated enough to read as paper-with-history rather than as a neutral; warm enough to harmonize with the forest-green accent.
- **Background Dark** (`{colors.bg-dark}` — #B8A98A): A slightly darker tonal sibling of the canvas. Used for layered surface regions when one half of a split-screen needs to sit visually behind the other, and for collage pieces that want to read as "paper on khaki paper."
- **Green** (`{colors.green}` — #008F4D): Deep forest green. The system's accent color — hero numerals, drop caps, ribbon bars, statement-slide backgrounds (`<section class="green">`), the offset slab behind cards, divider stubs on the closing slide. The single most distinctive non-canvas color.
- **Green Light** (`{colors.green-light}` — #00A85D): A slightly brighter sibling of green. Available as a secondary green where the deep green needs a step-up; rarely used in baseline static slides.
- **Black** (`{colors.black}` — #1A1A1A): Ink-black. The structural color — all borders, all body text, all dividers, all closing-slide backgrounds, all label fills (when inverted). Slightly softer than pure black (#000000) so it sits as warm ink on warm paper.
- **White / Cream** (`{colors.white}` — #F4EFE6): Soft cream. Used as card fills (paper-on-paper), as text inside black surfaces, and as the divider-stub color on statement slides. Critically, this is not pure white — it's a paper-cream that maintains the warm-paper register even when used as a "white" surface.

### Defaults
- **Default surface background**: `{colors.bg}` — every slide opens on warm khaki paper.
- **Default headline color**: `{colors.green}` for primary section headlines and hero titles; `{colors.black}` for body-paired headlines in two-column or split layouts. When in doubt, reach for `{colors.green}` — a green headline is the system's loudest editorial signal.
- **Default body text color**: `{colors.black}`.
- **Default border color**: `{colors.black}` — every structural border is black, no exceptions.
- **Default accent surface for emphasis (statement, hero callout)**: `{colors.green}` with `{colors.white}` text.
- **Default text color on a `{colors.green}` surface**: `{colors.white}` (cream).
- **Default text color on a `{colors.black}` surface**: `{colors.bg}` (the khaki canvas), so type still reads as "ink on paper" even in inversion. Green accents on a black surface (closing slide eyebrow + hand-script) lift the inversion.
- **Default eyebrow / label color**: `{colors.green}` for Bebas Neue labels; `{colors.black}` for letter-spaced Space Grotesk labels.
- **Default drop-cap color**: `{colors.green}`. Drop caps are the editorial fingerprint and they are always green.
- **Default hand-script color**: `{colors.black}` on khaki/cream surfaces; `{colors.green}` on black surfaces (closing).
- **Default inline highlight**: black-on-khaki (`{components.inline-highlight}`) — used to lift phrases inside body paragraphs as if marked with a pen.

The green and black accents are not interchangeable: **green = emphasis** (this is what we want you to notice), **black = structure** (this is what holds the page together). Reversing them — using black for emphasis and green for structure — flips the system's voice.

## Typography

### Font Family
The system pairs three Google Fonts:

- **Bebas Neue** (display): A condensed all-caps industrial sans-serif. Single weight (400) but reads bold by virtue of its dense vertical strokes. Used uppercase with 0.02–0.04em letter-spacing for every display moment — headlines, statements, statistics, ordinals, eyebrow labels. The narrow tracked Bebas voice is what makes the system unmistakably "zine."
- **Space Grotesk** (body): A clean humanist geometric sans-serif with subtle quirky proportions. Used at weights 300–500 for body paragraphs at `--size-body` (30px), and at weight 600 for letter-spaced Space Grotesk caps labels. Provides the readable counterpoint to Bebas's expressive density.
- **Caveat** (hand-script): A casual handwritten cursive. Used at weights 400–700 for author attributions ("— Our founding principle since day one"), side notes, decorative captions on display elements, form-style fills. The `.hand` class sets it at 48px in `{colors.green}`. Provides warmth and a human-hand voice against the otherwise typeset system.

There is no fourth face. Italic does not exist (Caveat is a script face, not an italic). Underline does not exist. Emphasis is achieved by switching face (Space Grotesk body → Caveat hand-script for a personal note, Bebas Neue display for a callout) or by color (`{colors.black}` → `{colors.green}`).

### Type Scale

| Token | Size on the stage | Family | Weight | Use |
|---|---|---|---|---|
| `{typography.display-hero}` | `--size-hero` (200px) | Bebas Neue | 400 | Closing or oversized cover headline |
| `{typography.display-cover}` | `--size-display` (160px) | Bebas Neue | 400 | Cover / opening display headline (h1) |
| `{typography.display}` | `--size-display` (160px) | Bebas Neue | 400 | Major declarative or callout display |
| `{typography.headline}` | `--size-title` (96px) | Bebas Neue | 400 | Primary slide headline (h2) |
| `{typography.statement}` | `--size-title` (96px) | Bebas Neue | 400 | Long-form quoted statement |
| `{typography.headline-md}` | `--size-title` (96px) | Bebas Neue | 400 | Editorial section header |
| `{typography.title}` | `--size-subtitle` (44px) | Bebas Neue | 400 | Region or card title (h3) |
| `{typography.number-hero}` | `--size-hero` (200px) | Bebas Neue | 400 | Hero statistic numeral |
| `{typography.number-md}` | `--size-title` (96px) | Bebas Neue | 400 | Tile or sub-stat numeral (a card's `.card-figure`) |
| `{typography.drop-cap}` | `--size-title` (96px) | Bebas Neue | 400 | Initial cap leading an editorial paragraph (`{components.drop-cap}`) |
| `{typography.body-md}` | `--size-subtitle` (44px) | Space Grotesk | 400 | Lead paragraph (`.lead`) |
| `{typography.body}` | `--size-body` (30px) | Space Grotesk | 400 | Standard paragraph body |
| `{typography.label-eyebrow}` | `--size-label` (26px) | Bebas Neue | 400 | Eyebrow label above a headline, tracked 0.2em |
| `{typography.label-spaced}` | `--size-label` (26px) | Space Grotesk | 600 | Tracked all-caps small label |
| `{typography.caption-feature}` | `--size-caption` (26px) | Bebas Neue | 400 | Tracked all-caps caption or feature-callout label |
| `{typography.hand-script}` | 48px (`.hand`) | Caveat | 600 | Author attribution, decorative note, statement byline |
| `{typography.hand-script-sm}` | `--size-body` (30px) | Caveat | 400 | Small handwritten label or descriptor |
| `{typography.hand-script-lg}` | `--size-title` (96px) | Caveat | 600 | Larger handwritten subtitle |

### Defaults
- **Default size for a primary slide headline**: `{typography.headline}` at `--size-title` (96px) in `{colors.green}`.
- **Default size for a cover or oversized opening headline**: `{typography.display-cover}` at `--size-display` (160px) in `{colors.green}`.
- **Default size for paragraph body**: `{typography.body}` at `--size-body` (30px), kept in narrow columns for the zine's column density.
- **Default size for a lead paragraph or emphasized body**: `{typography.body-md}` at `--size-subtitle` (44px).
- **Default size for an eyebrow label above a headline**: `{typography.label-eyebrow}` at `--size-label` (26px) in `{colors.green}`, tracked 0.2em uppercase.
- **Default size for a hero numerical figure**: `{typography.number-hero}` at `--size-hero` (200px) in `{colors.green}`.
- **Default size for any hand-script attribution / side note**: `{typography.hand-script}`, the `.hand` class at 48px.
- **Default weight for any Bebas display element**: 400 (Bebas Neue ships at 400; weight changes are not part of the system).
- **Default weight for body**: 400; for tracked-caps small labels: 600.

When unsure between `{typography.headline}` and `{typography.title}` for the dominant text moment on a slide, reach for `{typography.headline}` — `{typography.title}` is for collage-piece or region-level subtitling within a slide.

### Signature Treatments
These treatments are **non-optional whenever the corresponding element type is used**:

- **Every Bebas Neue element is uppercase.** The font has lowercase glyphs but they are not used in this system. Sentence-case Bebas is not part of the vocabulary.
- **Every Bebas Neue element carries positive letter-spacing of at least 0.02em.** Default tracking on Bebas reads as cramped; the 0.02–0.04em opens it up. Labels and eyebrows track even more (0.2–0.25em).
- **Every primary section headline is set in `{colors.green}`.** Black headlines exist (for body-paired columns) but the system's loudest editorial voice is green-on-khaki.
- **Every editorial paragraph that opens a column may carry a drop cap.** The drop cap is always `{components.drop-cap}` — green, Bebas Neue, line-height 0.8, floated left. Use it as the opening flourish for a feature-length body column.
- **Every hand-script element uses Caveat.** Substituting another script face loses the personal-note voice.
- **Hand-script attributions follow display headlines on quote / statement layouts.** A statement without a hand-script byline reads as incomplete; the byline grounds the quote as a human voice.
- **Inline highlights inside body use the black-on-khaki pattern** (`{components.inline-highlight}`), not green-on-khaki. Green inline reads as a typo; black inline reads as a marker stripe.

### Typography Principles
The system's typographic rhythm comes from **three-face contrast**: condensed industrial Bebas display (loud, tracked, uppercase) → clean Space Grotesk body (quiet, small, sentence case) → expressive Caveat hand-script (personal, looser, signature-style). Slides that use only one face read as monotonous; slides that mix all three within a single composition read as zine-correct.

Line-height: tight on display (0.85–1.1), generous on body (1.6–1.7), loose on hand-script (1.3). Never invert these — tight body and loose display both break the rhythm.

## Layout

### Canvas System
The deck stage scales, navigates and prints the slides; draw none of this.

### Padding Scale
| Space | Value | Use |
|---|---|---|
| `--pad-y` / `--pad-x` | 96px / 120px | Slide outer padding |
| card padding | 32px | Inside a `.card` or `{components.card-offset}` |
| `--gap` | 32px | Standard gap between a slide's blocks |
| split column gap | 96px | The editorial column gap of the split layout (3 × `--gap`) |

### Region Borders vs Internal Padding
The system follows a **border-as-divider** principle for grid containers — a parent container has a 3px solid black outer border, and each child cell has a 2px solid black border that creates a hairline cell-to-cell divider. Where regions abut at a slide-edge (split-screen layouts), the dividing line is 3px solid black with the two regions meeting it directly — no gap.

For free compositions (collage, hero, manifesto), regions are positioned in the slide's own CSS with rotation and overlap; borders sit on individual pieces, not on the slide grid.

## Depth and Elevation

### Paper-on-Paper Offset Block (Primary Technique)
The signature depth treatment is the **offset color block** (`{components.card-offset}`): a cream card casts a hard, unblurred `16px 16px 0` slab in `{colors.green}`. The visual effect is a layered paper underprint — the card looks like it sits on top of a green sheet of paper, with the green showing at the bottom-right edges. Used on hero cards and primary callout containers.

### Rotation (Secondary Technique)
Small rotations (`-8deg` stamp mark, `-2deg` stamp, `-5deg` to `+5deg` collage) on stamp marks, visual overlay callouts, and collage pieces give the system its hand-placed energy. Rotations are intentional — never accidental tilt — and reserved for elements meant to read as physical artifacts (stamps, pinned pieces, applied labels).

### Grain Overlay (Atmospheric Texture)
A subtle SVG fractal-noise overlay sits over every slide at 0.07 opacity, tinting all surfaces with print grain. This is not depth in the strict sense — it's surface texture that grounds every flat color block in the printed-paper register. Removing the grain breaks the zine voice immediately.

### No Web Shadows
The system uses **no blurred `box-shadow`, no `drop-shadow`, no rgba shadow tints** for depth; the one shadow is the hard green slab of the offset card. The offset color block, the rotations, and the grain overlay are the entire depth grammar. A modern soft shadow on any element breaks the print aesthetic.

### Color-Block Contrast
Beyond shadows and rotations, **green-on-khaki and black-on-khaki contrast** provides regional depth. A green ribbon bar inside a khaki region visually projects forward; a black region behind a white card visually recedes. The palette's high contrast is the secondary depth signal.

## Shapes and Treatment

### Border Radius
The system has **no rounded corners**. Every shape — cards, ribbon bars, stamps, table cells, drop caps, divider stubs — is a strict rectangle or square. Border-radius is `0` system-wide.

### Border Weights
- **3px solid `{colors.black}`** — the universal structural border on cards, stamps, region dividers, grid container outer borders, collage pieces, hero callouts.
- **2px solid `{colors.black}`** — used for editorial column rules, form-style underlines, header bottoms, grid cell sub-borders inside a 3px outer-bordered container, and table row dividers.

Borders are always black. Colored borders do not exist except the 3px green border on the `{components.stamp-mark}` approval stamp.

### Decorative Element Types

**Card** (`.card`) — Generic 3px-bordered card with square corners on khaki background. The system's default content container, 32px padding.

**Card with offset** (`{components.card-offset}`) — Cream card with a 3px black border and a 16px-offset green slab behind it. The signature paper-on-paper card.

**Stamp** (`{components.stamp}` / `{components.stamp-mark}`) — The `stamp` is a 3px-bordered label tilted -2° to read as a hand-pressed mark. The `stamp-mark` variant is a black rectangle with green Bebas caps at `--size-subtitle` (44px), a green 3px border, tilted -8°. Used as approval seals, "CONTACT US" badges, and editorial stamps.

**Collage** — Pieces (bordered `.card`s) positioned in the slide's own CSS with small rotations. Backgrounds rotate across pieces: green, white-cream, khaki-dark, black-inverted. Used in compositions where multiple pieces scatter across the slide with overlap.

**Ribbon bar** (`{components.ribbon-bar}`) — Solid green color block with cream tracked caps at `--size-label` (26px), 10px × 20px padding — used as eyebrow strips and section labels. Read as a printed ribbon glued onto the page.

**Drop cap** (`{components.drop-cap}`) — Oversized green Bebas Neue initial at `--size-title` (96px) that opens an editorial paragraph. Floated left, line-height 0.8, body text wraps around.

**Inline highlight** (`{components.inline-highlight}`) — Black-on-khaki marker swipe applied inline inside body paragraphs to lift a phrase. The print equivalent of a marker pen.

**Ledger** — A data table with date | title | edition | track | nr columns, set in the slide's own CSS: a 2px black header underline and 2px dividers between rows.

**Divider stub** (`{components.divider-stub}`) — A short 4px solid horizontal rule (96px wide), centered, used as visual breath above/below a hero title or statement. Cream by default (on a green statement slide); green on black surfaces.

**Hand-script element** — Any text in Caveat (`.hand`). The system signal for "human voice" — attributions, side notes, captions, form-style fills, closing-slide sign-offs.

## Do's and Don'ts

### Do
- Keep the SVG grain overlay (`{components.grain-overlay}`) on every slide at 0.07 opacity. It is the texture that anchors the entire deck to the printed-paper register.
- Use Bebas Neue uppercase with 0.02–0.04em tracking for every display, headline, statement, statistic, numeral, and eyebrow label.
- Reach for `{colors.green}` as the default headline color for primary section headlines. Green-on-khaki is the system's loudest editorial signal.
- Use the paper-on-paper offset pattern (`{components.card-offset}`) on hero callouts — a green slab behind a cream card.
- Apply small rotations (-8° stamps, -5° to +5° collage pieces) to elements meant to read as physical artifacts. Rotation should always feel intentional.
- Use drop caps (`{components.drop-cap}`) to open editorial body columns. They are the system's editorial fingerprint.
- Mix the three faces — Bebas Neue display + Space Grotesk body + Caveat hand-script — within a single composition. Three-face contrast is the typographic rhythm.
- Set inline highlights inside body paragraphs in black-on-khaki (`{components.inline-highlight}`), mimicking a marker swipe.
- Pair every quote / statement with a Caveat hand-script byline below. The script attribution grounds the quote as a human voice.

### Don't
- Don't round any corner. Border-radius is 0 system-wide on every element.
- Don't use blurred `box-shadow`. All depth comes from the offset color block, rotation, and the grain overlay.
- Don't substitute another display face for Bebas Neue. The condensed industrial tracked-uppercase voice is the entire system identity.
- Don't use Bebas Neue in sentence case. Bebas always renders uppercase in this system; lowercase Bebas reads as wrong.
- Don't substitute another script face for Caveat. The casual ballpoint voice is part of the system; Lobster, Pacifico, etc. land elsewhere.
- Don't introduce a third brand color. Khaki + green + black + cream is the system. Adding blue or red breaks the earth-and-forest palette.
- Don't use green-on-khaki for inline highlights. Inline marker swipes are black-on-khaki; green inline reads as a typo.
- Don't tilt elements more than ±8°. Beyond that, hand-placed becomes broken.
- Don't set running text above `--size-body` (30px), except a lead at `--size-subtitle` (44px). The zine column-density register depends on body type kept at the base size in narrow columns.
- Don't use pure white (#FFFFFF) for cards. The cream (`{colors.white}` #F4EFE6) maintains the paper-on-paper register; pure white reads as digital.

## On the Stage

The deck stage scales, navigates and prints the slides; draw none of this.

## CJK & International Content

### Recommended Chinese Pairing

| Role | Latin | Chinese | Weight mapping |
|---|---|---|---|
| Display / Headline / Statement / Title / Number / Drop-cap / Label-eyebrow | Bebas Neue (400) | **思源宋体 Noto Serif SC** | 900 |
| Body / Body-md / Label-spaced | Space Grotesk (400 / 600) | **思源宋体 Noto Serif SC** | 400 (body), 600 (label) |
| Hand-script (Caveat) — Latin only | Caveat (400 / 600) | *(no CJK substitute)* | n/a |

### Mixed-Content Strategy

**Strategy A — single CJK family (思源宋体 Noto Serif SC) carries every typeset role.** Bebas Neue's condensed-industrial-uppercase voice has no Chinese sans equivalent that preserves the heavy poster weight without reading as a clichéd kanji-style display. Noto Serif SC at weight 900, however, carries genuine print-press weight that maps to the zine register: the deep serif strokes echo letterpress and woodblock printing, which is *closer* to the system's mid-century-activist-poster aesthetic than any Chinese sans would be. Pairing Latin Bebas + Chinese Noto Serif SC reads as "translated edition of the same zine," not as two competing systems. For body, the same family at weight 400 sits comfortably at `--size-body` (30px) and preserves the magazine column density.

### Loading

The font links of this system. Copy them into the deck's `<head>` unchanged
(`shared/html-template.md`); the renderer caches and inlines them. They load every Latin and
Simplified Chinese family the Theme CSS names.

```html
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link href="https://fonts.googleapis.com/css2?family=Noto+Serif+SC:wght@400;600;700;900&family=Bebas+Neue&family=Space+Grotesk:wght@300;400;500;600;700&family=Caveat:wght@400;500;700&family=JetBrains+Mono:wght@400;500;700&display=swap" rel="stylesheet">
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

- **The 0.02–0.04em positive tracking that defines Bebas display must drop to 0** on CJK. Tracked Chinese characters look broken — the spacing visually divides each character into a separate word. The compression-and-tracking signature of Bebas does not transfer; lean on weight 900 alone to carry the display voice.
- **Display line-height must open from 0.85–0.95 to 1.15–1.25.** Bebas's tight line-height is a Latin-display convention; CJK characters fully occupy their em-box and need vertical breathing room.
- **Drop caps need re-thinking.** A Bebas drop cap floats left of body text; a Noto Serif SC drop cap at the same size (`--size-title`, 96px) in `{colors.green}` works visually but lacks the editorial-tradition resonance — Chinese typography has historically not used drop caps. Either retain the treatment as a Western-editorial nod, or replace with a green vertical sidebar (4px wide, green fill) running alongside the opening paragraph.
- **Inline highlights, ribbon bars, and stamp marks all translate cleanly** — they are color-block treatments, not glyph-dependent.
- **Hand-script Caveat is the system's "human voice" — and has no Chinese equivalent that preserves the ballpoint-cursive personality.** Treat Caveat moments as Latin-only: attributions in Latin, side notes in Latin even on otherwise-Chinese slides, RSVP form fills in Latin. The contrast between Chinese typeset body and Latin handwritten margin notes can actually deepen the zine voice (it reads as "translator's annotation," which fits the small-press register).
- **The editorial body size (`--size-body`, 30px) still applies** — Noto Serif SC at this size reads as dense magazine column text, which is correct for the zine register.

### Known CJK Gap

The system's three-face contrast (Bebas display + Space Grotesk body + Caveat hand-script) is a Latin-typographic argument; collapsing it to a single CJK serif loses one rhythm and gains another. The decision to use a serif (Noto Serif SC) rather than a sans (Noto Sans SC) is deliberate — the zine's mid-century printed-press lineage maps better to Chinese serif tradition than to Chinese geometric sans. A deck that mixes Chinese and English will need to accept that the English Bebas voice and the Chinese Serif voice are different registers; this is unavoidable in any heavy-poster CJK adaptation.

## Iteration Guide

1. Every new slide carries the SVG grain overlay at 0.07 opacity. Removing the grain breaks the zine voice immediately.
2. Any new headline uses Bebas Neue uppercase, weight 400, tracking 0.02–0.04em. For the primary slide moment reach for `{typography.headline}` in `{colors.green}`; for splits or columns where the headline pairs with body, use `{colors.black}`.
3. Any new body uses Space Grotesk at `--size-body` (30px) (or a lead paragraph at `--size-subtitle` (44px)). Line-height 1.6–1.7. Don't enlarge body beyond that.
4. Any new eyebrow label uses `{typography.label-eyebrow}` (Bebas Neue, `--size-label` (26px), 0.2em tracking) in `{colors.green}` for the most-emphasized eyebrow; switch to `{typography.label-spaced}` (Space Grotesk weight 600, 0.25em tracking) for secondary labels.
5. Any new card uses a 3px solid black border on white-cream or khaki background. For hero callouts, use the card with the 16px-offset green slab (`{components.card-offset}`).
6. Any new editorial column may carry a drop cap — green Bebas Neue, floated left, line-height 0.8. Drop caps are the editorial fingerprint.
7. Any new statement / quote slide pairs a Bebas Neue uppercase quote with a Caveat hand-script byline. The byline is not optional.
8. Any collage composition uses 3px-bordered `.card` pieces at small rotations (-5° to +5°), placed in the slide's own CSS. Cycle backgrounds: green, white-cream, khaki-dark, black-inverted.
9. Any tabular ledger is a table with a 2px black header underline and 2px row dividers, set in the slide's own CSS. Categorical tags are short green Bebas labels.
10. Status / approval stamps use `{components.stamp-mark}` — black background, green text, green 3px border, rotated -8°. Reserve for moments that earn a stamp; overuse degrades the signal.

## Known Gaps

- The system loads three Google Fonts (Bebas Neue, Caveat, Space Grotesk) from a CDN. Bebas Neue is single-weight (400 only); attempting to use a heavier weight will fall back. Self-hosting is recommended for production.
- The grain overlay is an inline SVG data URI with `feTurbulence` — rendering will vary slightly across browsers, especially older Safari and Firefox versions.
- The paper-on-paper offset slab is a hard `box-shadow` outside the card: a parent that clips overflow cuts it off, so leave 16px free at the card's right and bottom.
- The Caveat hand-script face has a strong cultural register (casual American handwriting). It does not pair well with non-Latin scripts; a CJK or Cyrillic deck would need a different hand-script substitution.
- The closing slide uses a `{colors.black}` background with `{colors.bg}` (khaki) text. The grain overlay still applies but is much less visible at 0.07 opacity over black — the print register is weaker on the closing slide than on khaki-background slides.
