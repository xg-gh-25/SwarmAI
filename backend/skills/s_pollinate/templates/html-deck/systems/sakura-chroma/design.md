---
version: alpha
name: Sakura Chroma
register: playful
description: "A cassette-package editorial system on warm cream paper with a six-color primary palette and warm-brown ink. Display type runs in Big Shoulders Display (condensed industrial display sans at weight 900); body in Albert Sans; tabular and tag content in JetBrains Mono; occasional Japanese accents in Noto Sans JP. The aesthetic borrows from 1970s consumer cassette packaging, Japanese print catalogues, and lo-fi product zines: petal-cluster blob clusters, skewed multi-color ribbon bands, 32-point starburst seals, red rectangular stamps, and tracked uppercase micro-labels. The effect is hand-curated industrial editorial — warm but disciplined, playful but tightly typeset, with the cassette as its visual metaphor."

colors:
  paper: "#F1E6CB"
  paper-dk: "#E5D6B0"
  ink: "#3A2516"
  red: "#E5392A"
  pink: "#E54489"
  orange: "#F09131"
  green: "#3D9F47"
  blue: "#3F8BC4"
  yellow: "#F0BC2A"

color-aliases:
  line: ink

typography:
  disp-hero:
    fontFamily: "'Big Shoulders Display', sans-serif"
    fontWeight: 900
    lineHeight: 0.84
    letterSpacing: -0.025em
  disp-statement:
    fontFamily: "'Big Shoulders Display', sans-serif"
    fontWeight: 900
    lineHeight: 0.86
    letterSpacing: -0.022em
  disp-title:
    fontFamily: "'Big Shoulders Display', sans-serif"
    fontWeight: 900
    lineHeight: 0.86
    letterSpacing: -0.022em
  disp-lockup:
    fontFamily: "'Big Shoulders Display', sans-serif"
    fontWeight: 900
    lineHeight: 0.9
    letterSpacing: -0.015em
  disp-section:
    fontFamily: "'Big Shoulders Display', sans-serif"
    fontWeight: 900
    lineHeight: 0.9
    letterSpacing: -0.018em
  disp-quote:
    fontFamily: "'Big Shoulders Display', sans-serif"
    fontWeight: 900
    lineHeight: 0.92
    letterSpacing: -0.018em
  disp-quote-lg:
    fontFamily: "'Big Shoulders Display', sans-serif"
    fontWeight: 900
    lineHeight: 0.9
    letterSpacing: -0.018em
  disp-brand:
    fontFamily: "'Big Shoulders Display', sans-serif"
    fontWeight: 900
    lineHeight: 0.92
    letterSpacing: -0.02em
  disp-card-name:
    fontFamily: "'Big Shoulders Display', sans-serif"
    fontWeight: 900
    lineHeight: 0.94
    letterSpacing: -0.012em
  num-hero:
    fontFamily: "'Big Shoulders Display', sans-serif"
    fontWeight: 900
    lineHeight: 0.86
    letterSpacing: -0.025em
  num-md:
    fontFamily: "'Big Shoulders Display', sans-serif"
    fontWeight: 900
    lineHeight: 0.86
    letterSpacing: -0.02em
  ttl-row:
    fontFamily: "'Big Shoulders Display', sans-serif"
    fontWeight: 700
    lineHeight: 1.1
    letterSpacing: -0.005em
  body:
    fontFamily: "'Albert Sans', sans-serif"
    fontWeight: 400
    lineHeight: 1.5
  body-md:
    fontFamily: "'Albert Sans', sans-serif"
    fontWeight: 400
    lineHeight: 1.4
  body-emphasis:
    fontFamily: "'Albert Sans', sans-serif"
    fontWeight: 600
    lineHeight: 1.4
  micro:
    fontFamily: "'Albert Sans', sans-serif"
    fontWeight: 700
    lineHeight: 1.2
    letterSpacing: 0.16em
    textTransform: uppercase
  micro-lg:
    fontFamily: "'Albert Sans', sans-serif"
    fontWeight: 700
    lineHeight: 1.2
    letterSpacing: 0.2em
    textTransform: uppercase
  micro-xl:
    fontFamily: "'Albert Sans', sans-serif"
    fontWeight: 700
    lineHeight: 1.2
    letterSpacing: 0.32em
    textTransform: uppercase
  micro-spec:
    fontFamily: "'Albert Sans', sans-serif"
    fontWeight: 700
    lineHeight: 1.2
    letterSpacing: 0.04em
  mono:
    fontFamily: "'JetBrains Mono', ui-monospace, monospace"
    fontWeight: 400
    lineHeight: 1.3
    letterSpacing: 0.02em
  mono-md:
    fontFamily: "'JetBrains Mono', ui-monospace, monospace"
    fontWeight: 400
    lineHeight: 1.3
    letterSpacing: 0.02em
  mono-tag:
    fontFamily: "'JetBrains Mono', ui-monospace, monospace"
    fontWeight: 400
    lineHeight: 1.0
    letterSpacing: 0.04em
  jp:
    fontFamily: "'Noto Sans JP', sans-serif"
    fontWeight: 500
    lineHeight: inherit
  stamp-text:
    fontFamily: "'Big Shoulders Display', sans-serif"
    fontWeight: 900
    lineHeight: 1.0
    letterSpacing: 0.02em
  seal-text:
    fontFamily: "'Big Shoulders Display', sans-serif"
    fontWeight: 900
    lineHeight: 0.9
    letterSpacing: -0.01em



components:
  paper-texture:
    backgroundImage: "radial-gradient(circle at 1px 1px, rgba(58,37,22,0.55) 1px, transparent 1.6px)"
    backgroundSize: "4px 4px"
    opacity: 0.16
    zIndex: 1
    description: "Subtle 4px-period halftone-dot paper texture sitting over every slide stage at 16% opacity. Drawn as a 1px-period radial-gradient. Required — it is the paper-grain that anchors every flat color block in the print register."
  petals-cluster:
    width: 320px
    height: 320px
    description: "A 320px square holding 4–5 overlapping petals (perfect circles) in the primary palette colors, each placed with an inline top/left percentage. Used as a brand mark, decorative anchor in slide corners, or quote-page ornament."
  petal:
    aspectRatio: "1 / 1"
    borderRadius: "50%"
    description: "A single perfect circle, half the cluster's width, in one of the primary colors (its background-color set inline). The atomic unit of petal-clusters. Always perfectly round — never an ellipse."
  ribbon:
    height: 72px
    transform: "skewY(-6deg)"
    description: "A 72px band of six solid color blocks side by side (red, orange, yellow, green, blue, pink), skewed -6°. Echoes the cassette-label color-stripe motif; several can be stacked to sweep across a region."
  rosette-seal:
    width: 240px
    aspectRatio: "1 / 1"
    background: "{colors.ink}"
    color: "{colors.paper}"
    clipPath: "32-point starburst polygon"
    description: "32-point starburst clip-path shape filled ink with cream text. Used as an authority seal or volume marker. Always carries a 1–4 character glyph (a number, two-letter abbreviation, or short word) in Big Shoulders 900."
  red-stamp:
    background: "{colors.red}"
    color: "{colors.paper}"
    transform: "rotate(-3deg)"
    fontFamily: "'Big Shoulders Display', sans-serif"
    fontWeight: 900
    description: "Red rectangular stamp with cream text, rotated -3°. Used for status badges (COMPLETE, AS SEEN ON, LIMITED) and product callouts."
  card:
    border: "1.5px solid {colors.ink}"
    background: "{colors.paper}"
    description: "Vertical product card with a 1.5px ink border and square corners, an optional colored card-topstrip header band, and a stacked body of name + description + monospaced spec rows. The catalogue grid's primary unit."
  card-topstrip:
    height: 24px
    description: "Colored horizontal band running the full width of a card's top — red by default, or pink, orange, or blue set inline. Reads as a Pantone color tab."
  ledger-row:
    gridColumns: "128px 1.4fr 0.9fr 0.6fr 85px"
    borderBottom: "1px solid rgba(58,37,22,0.22)"
    description: "5-column tabular row pattern: date | title | edition | tag | nr indicator. Header row (.head) uses a 1.5px ink border-bottom; body rows use 1px hairline ink-alpha dividers."
  qbody-box:
    background: "{colors.paper}"
    border: "1.5px solid {colors.ink}"
    boxShadow: "8px 8px 0 {colors.ink}"
    description: "Quote body container with a 1.5px ink border and a hard 8px ink offset shadow. Sits on top of ribbons as a paper-on-ribbons callout."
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
/* Sakura Chroma: Theme CSS for the 1920x1080 deck stage. Paste it whole into src/shared.css
   after shared/viewport-base.css (shared/html-template.md). */
:root {
    /* palette */
    --c-paper: #F1E6CB;
    --c-paper-dk: #E5D6B0;
    --c-ink: #3A2516;
    --c-red: #E5392A;
    --c-pink: #E54489;
    --c-orange: #F09131;
    --c-green: #3D9F47;
    --c-blue: #3F8BC4;
    --c-yellow: #F0BC2A;
    /* roles read by viewport-base.css */
    --stage-bg: var(--c-paper);
    --slide-bg: var(--c-paper);
    --ink: var(--c-ink);
    --ink-muted: rgba(58, 37, 22, 0.72);
    --accent: var(--c-red);
    --rule: rgba(58, 37, 22, 0.3);
    /* fonts: Latin first, then Simplified Chinese, then generic */
    --font-display: 'Big Shoulders Display', 'ZCOOL XiaoWei', sans-serif;
    --font-body: 'Albert Sans', 'LXGW WenKai', sans-serif;
    --font-label: 'JetBrains Mono', 'LXGW WenKai', monospace;
    /* type scale, stage px */
    --size-display: 160px;
    --size-title: 96px;
    --size-subtitle: 44px;
    --size-body: 30px;
    --size-label: 24px;
    --size-caption: 24px;
    --size-hero: 240px;
    --weight-display: 900;
    --weight-title: 900;
    --weight-body: 400;
    --leading-display: 0.86;
    --leading-title: 0.9;
    --leading-body: 1.5;
    --tracking-display: -0.025em;
    --tracking-title: -0.018em;
    --label-transform: uppercase;
    --label-tracking: 0.08em;
}
deck-stage .ribbon { height: 72px; background-image: linear-gradient(90deg, var(--c-red) 0 16.6%, var(--c-orange) 16.6% 33.3%, var(--c-yellow) 33.3% 50%, var(--c-green) 50% 66.6%, var(--c-blue) 66.6% 83.3%, var(--c-pink) 83.3% 100%); transform: skewY(-6deg); }
deck-stage .spec { font-family: var(--font-label); font-size: var(--size-label); border-top: 2px solid var(--ink); padding-top: 12px; }
deck-stage .num { font-family: var(--font-display); font-size: var(--size-hero); font-weight: 900; line-height: 0.86; color: var(--accent); }
/* on the <section>: class="paper-texture" (every slide; the halftone-dot paper grain over the whole surface) */
deck-stage > section.paper-texture::after { content: ""; position: absolute; inset: 0; pointer-events: none; z-index: 1; opacity: 0.16; background-image: radial-gradient(circle at 1px 1px, rgba(58, 37, 22, 0.55) 1px, transparent 1.6px); background-size: 4px 4px; }
/* 5-column ledger: date | title | edition | chip | nr; add .head to the header row */
deck-stage .ledger-row { display: grid; grid-template-columns: 128px 1.4fr 0.9fr 0.6fr 85px; gap: 24px; align-items: baseline; padding: 14px 0; border-bottom: 1px solid rgba(58, 37, 22, 0.22); border-radius: 0; }
deck-stage .ledger-row.head { border-bottom: 1.5px solid var(--c-ink); font-family: var(--font-label); font-size: var(--size-label); text-transform: var(--label-transform); letter-spacing: var(--label-tracking); }
/* quote callout: paper on the ribbons, hard 8px ink shadow */
deck-stage .qbody-box { position: relative; z-index: 2; padding: 48px; background-color: var(--c-paper); border: 1.5px solid var(--c-ink); border-radius: 0; box-shadow: 8px 8px 0 var(--c-ink); }
/* the catalogue card: a 1.5px ink outline, square corners; an optional colour tab first in it */
deck-stage .card { border: 1.5px solid var(--c-ink); border-radius: 0; background-color: var(--c-paper); }
deck-stage .card-topstrip { height: 24px; margin: calc(var(--gap) * -1) calc(var(--gap) * -1) 0; background-color: var(--c-red); }
/* a petal cluster: <div class="petals-cluster"> with 4-5 <span class="petal" style="top: ..%; left: ..%; background-color: var(--c-pink)"> */
deck-stage .petals-cluster { position: relative; flex: none; width: 320px; height: 320px; }
deck-stage .petal { position: absolute; width: 50%; height: 50%; border-radius: 50%; background-color: var(--c-red); }
/* the 32-point starburst seal, ink with a cream 1-4 character glyph */
deck-stage .rosette-seal { display: flex; align-items: center; justify-content: center; flex: none; width: 240px; height: 240px; background-color: var(--c-ink); color: var(--c-paper); font-family: var(--font-display); font-size: var(--size-subtitle); font-weight: 900; line-height: 0.9; text-align: center; clip-path: polygon(50.0% 0.0%, 54.2% 7.2%, 59.8% 1.0%, 62.5% 8.9%, 69.1% 3.8%, 70.3% 12.1%, 77.8% 8.4%, 77.3% 16.8%, 85.4% 14.6%, 83.2% 22.7%, 91.6% 22.2%, 87.9% 29.7%, 96.2% 30.9%, 91.1% 37.5%, 99.0% 40.2%, 92.8% 45.8%, 100.0% 50.0%, 92.8% 54.2%, 99.0% 59.8%, 91.1% 62.5%, 96.2% 69.1%, 87.9% 70.3%, 91.6% 77.8%, 83.2% 77.3%, 85.4% 85.4%, 77.3% 83.2%, 77.8% 91.6%, 70.3% 87.9%, 69.1% 96.2%, 62.5% 91.1%, 59.8% 99.0%, 54.2% 92.8%, 50.0% 100.0%, 45.8% 92.8%, 40.2% 99.0%, 37.5% 91.1%, 30.9% 96.2%, 29.7% 87.9%, 22.2% 91.6%, 22.7% 83.2%, 14.6% 85.4%, 16.8% 77.3%, 8.4% 77.8%, 12.1% 70.3%, 3.8% 69.1%, 8.9% 62.5%, 1.0% 59.8%, 7.2% 54.2%, 0.0% 50.0%, 7.2% 45.8%, 1.0% 40.2%, 8.9% 37.5%, 3.8% 30.9%, 12.1% 29.7%, 8.4% 22.2%, 16.8% 22.7%, 14.6% 14.6%, 22.7% 16.8%, 22.2% 8.4%, 29.7% 12.1%, 30.9% 3.8%, 37.5% 8.9%, 40.2% 1.0%, 45.8% 7.2%); }
/* the red rectangular stamp */
deck-stage .red-stamp { display: inline-block; align-self: flex-start; padding: 8px 24px; background-color: var(--c-red); color: var(--c-paper); font-family: var(--font-display); font-size: var(--size-subtitle); font-weight: 900; line-height: 1; letter-spacing: 0.02em; text-transform: uppercase; transform: rotate(-3deg); }
```


## Overview

Sakura Chroma is a **cassette-package editorial system** that treats every slide as a printed product page from a small Japanese audio-products catalogue. The visual metaphor is total: petal-cluster blob marks, skewed multi-color ribbon bands, 32-point starburst seals, red rectangular stamps, mono-font spec rows, color-coded tags, and equalizer-style bar charts. Everything reads as if pulled from the back-page spread of a 1970s consumer-audio brochure — warm, hand-curated, industrially typeset.

The typeface stack pairs four faces with distinct functional roles. **Big Shoulders Display** is the display voice — a condensed industrial sans at weight 900 with tight negative letter-spacing (-0.012em to -0.025em). It carries every display moment: hero numerals, statements, brand lockups, card names, section titles. Its compressed verticality and heavy weight give the system its loud, catalogue-front voice. **Albert Sans** is the body voice — a clean modern humanist sans at weight 400–700 for body paragraphs, micro-labels, and spec captions. **JetBrains Mono** is the tabular voice — used for spec rows, the slide counter, dates, tags, equalizer ticks, and any moment that needs to read as "data" rather than as "editorial." **Noto Sans JP** is the cultural accent — used for occasional Japanese characters (限定版 "limited edition") that signal the Matsumoto-workshop voice. Together the four faces compose as "industrial display + clean body + monospaced data + Japanese spice."

The color philosophy is **warm-cream paper + ink-brown structure + six-color primary accent set**. The paper (`{colors.paper}` — #F1E6CB) is a warm cream, slightly darker than typical bone-white, with a darker tonal sibling (`{colors.paper-dk}` — #E5D6B0) for layered surfaces. The ink (`{colors.ink}` — #3A2516) is a deep warm brown rather than pure black, giving every type and border a print-on-paper warmth. Six primary colors (`red`, `pink`, `orange`, `yellow`, `green`, `blue`) appear as petal-cluster fills, ribbon bands, card topstrips, equalizer-bar fills, tag backgrounds, and red rectangular stamps. The reds and pinks dominate as emphasis colors; the orange / yellow / green / blue ladder serves as the categorical accent set.

Depth comes from **hard offset shadows** (8px 8px 0 ink), **paper-grain texture**, and **color-block layering** — not blurred drops. The signature treatments: the qbody-box (quote callout) carries an 8px hard ink-colored shadow with zero blur; every slide carries a 4px-period halftone-dot paper texture at 16% opacity that grounds every color block in the print register; skewed multi-color ribbon bands sweep behind content as the system's most distinctive atmospheric layer.

**Density philosophy: medium-high.** The catalogue register depends on visual richness — product-card grids with 4 stacked cards each holding name + description + spec rows, ledger tables with 7+ rows, dashboards combining hero stats + equalizer charts, cover spreads stacking brand lockup + petals + ribbons + hero numeral + spec checklist + footer. A slide with only a single centered headline reads as a manifesto moment (deliberate sparsity in service of impact); every other slide should feel like a packed catalogue page. The correct density is "every region is doing concurrent work" — a topbar with title + meta-label, a body with primary visual + secondary panels, often a tag / stamp / seal as decorative punctuation.

**Key Characteristics:**
- Warm cream paper canvas (`{colors.paper}`) with warm-brown ink (`{colors.ink}`) as structure and six primary accent colors.
- A 4px-period halftone-dot paper texture (`{components.paper-texture}`) sits over every slide at 16% opacity. Required.
- Big Shoulders Display weight 900 with negative tracking for every display moment; Albert Sans for body; JetBrains Mono for tabular / data; Noto Sans JP for Japanese accents.
- Petal-cluster blob marks (`{components.petals-cluster}`: 4–5 overlapping perfect circles) as the signature decorative element.
- Skewed multi-color ribbon bands (`{components.ribbon}`: six colored blocks, 72px tall, at -6°) as atmospheric layering.
- 32-point starburst seal (`{components.rosette-seal}`) and red rectangular stamps (`{components.red-stamp}`) as authority marks.
- Hard offset shadows: 8px 8px 0 ink on quote callouts; no blur, no soft drops anywhere.
- Catalogue product cards with colored topstrip + name + description + dashed-rule + mono spec rows.
- Equalizer bar charts where each column stacks 6 tiles and "on" segments stack from the bottom up like a VU meter.
- The slide counter on every content slide in JetBrains Mono at bottom-right.

## Colors

### Palette
- **Paper** (`{colors.paper}` — #F1E6CB): The warm cream canvas. The default surface for every slide. Slightly darker and warmer than typical off-white, giving the deck a printed-paper warmth.
- **Paper Dark** (`{colors.paper-dk}` — #E5D6B0): A slightly darker tonal sibling of the canvas. Used for layered surfaces, half-region backgrounds, and where one paper region needs to read as sitting beneath another.
- **Ink** (`{colors.ink}` — #3A2516): Deep warm-brown ink. The structural color — all body text, all borders, all dividers, all hard-offset shadow color, all seal fills, all topbar rules. Slightly cool brown rather than pure black so it sits as warm ink on warm paper.
- **Red** (`{colors.red}` — #E5392A): The primary emphasis color and stamp color. Used for inline `em` emphasis inside Big Shoulders display headlines, for the red rectangular stamps, for catalogue-card topstrips on the first card, for hero numerals on data slides, and as the first ribbon-band color.
- **Pink** (`{colors.pink}` — #E54489): A bright magenta-pink. Used as the lockup-bar background on cover hero lockups, as a ribbon band color, as card-topstrip color for the second variant, and as a tag background.
- **Orange** (`{colors.orange}` — #F09131): A warm sunset orange. Used as a petal color, ribbon-band color, card-topstrip color for the third variant, and tag background.
- **Yellow** (`{colors.yellow}` — #F0BC2A): A mustard-warm yellow. Used as a petal color, ribbon-band color. Reserved as a categorical accent.
- **Green** (`{colors.green}` — #3D9F47): A medium grass green. Used as a petal color, ribbon-band color, tag background, and equalizer bar color.
- **Blue** (`{colors.blue}` — #3F8BC4): A warm mid-blue. Used as a petal color, ribbon-band color, card-topstrip color for the fourth variant, tag background, and as the second hero statistic color when the primary red statistic needs a paired counterpart.

### Defaults
- **Default surface background**: `{colors.paper}` — every slide opens on warm cream paper.
- **Default headline color**: `{colors.ink}` — display headlines are warm-brown ink, not red or another accent. Red appears only as inline `em` emphasis inside an ink headline.
- **Default body text color**: `{colors.ink}`.
- **Default border color**: `{colors.ink}` — every structural border is warm-brown ink, no exceptions.
- **Default tabular / mono text color**: `{colors.ink}`. Mono rows occasionally use `opacity: 0.7` on key labels for visual hierarchy.
- **Default emphasis color (inline `em` inside display headlines)**: `{colors.red}` for body and catalogue spreads; `{colors.blue}` for quote spreads when the body's color story already includes red.
- **Default hero numeral color**: `{colors.red}` — large data-slide statistics are red. Pair with `{colors.blue}` for a second statistic if two stats appear together.
- **Default stamp color**: `{colors.red}` background with `{colors.paper}` text on every red rectangular stamp.
- **Default seal color**: `{colors.ink}` background with `{colors.paper}` text on every starburst seal.
- **Default text color on `{colors.red}`, `{colors.pink}`, `{colors.orange}`, `{colors.green}`, `{colors.blue}` surfaces**: `{colors.paper}` (cream) — the only color inversion in the system.
- **Default text color on `{colors.ink}` surfaces**: `{colors.paper}` (cream) for inversions.
- **Default tag palette ordering** (for categorical tags in ledgers / tables): red → pink → orange → blue → green.

The six primary colors have **no fixed semantic meaning** (red is not "danger," green is not "success"). They serve as a categorical accent set — pick whichever color suits the composition. The exception is `{colors.red}` for emphasis: it carries an "attention" register that the cool colors do not, so reserve it for inline `em` and for the most-emphasized hero numerals.

## Typography

### Font Family
The system has four Google Fonts each with a distinct functional role:

- **Big Shoulders Display** (display): Condensed industrial sans-serif at weight 700 and 900. Used for every display moment — headlines, statements, hero numerals, brand lockups, card names, seal text, stamp text, ledger row titles. Always with negative letter-spacing (-0.012em to -0.025em). Its tall narrow condensed forms are the entire system's visual identity.
- **Albert Sans** (body): Clean modern humanist sans at weights 400, 500, 600, 700. Used for body paragraphs (weight 400), descriptions (weight 400), tracked-caps micro-labels (weight 700), and emphasis body (weight 600–700). The neutral counterpoint to Big Shoulders' expressiveness.
- **JetBrains Mono** (data): Monospace at weights 400, 500. The Theme CSS label face (`--font-label`): spec rows in product cards, date tags in ledgers, the slide counter, equalizer-tick labels, tag text, meta labels. Any moment that reads as "data" rather than "editorial."
- **Noto Sans JP** (cultural accent): Japanese sans at weight 500, 700. Used sparingly for Japanese characters (限定版, 漢字, 平仮名) embedded in cover footers and brand marks. Provides the Matsumoto-workshop cultural register.

Italic does not exist. Underline does not exist. Emphasis is achieved by inline `<em>` (color shift to red or blue without italic style), by weight (Albert Sans 400 → 700), or by switching face (Albert Sans body → Big Shoulders display).

### Type Scale

| Token | Size on the stage | Family | Weight | Use |
|---|---|---|---|---|
| `{typography.disp-hero}` | `--size-hero` (240px) | Big Shoulders Display | 900 | Hero numeral on a cover spread |
| `{typography.disp-title}` | `--size-display` (160px) | Big Shoulders Display | 900 | Oversized title on a colophon / closing spread |
| `{typography.disp-statement}` | `--size-display` (160px) | Big Shoulders Display | 900 | Manifesto / single-statement spread |
| `{typography.disp-lockup}` | `--size-title` (96px) | Big Shoulders Display | 900 | Brand lockup bar on cover |
| `{typography.disp-quote-lg}` | `--size-title` (96px) | Big Shoulders Display | 900 | Large pulled quote |
| `{typography.disp-section}` | `--size-title` (96px) | Big Shoulders Display | 900 | Section topbar title (h2) |
| `{typography.disp-quote}` | the quote layout's blockquote (1.45 × `--size-subtitle`) | Big Shoulders Display | 900 | Standard pulled quote |
| `{typography.disp-brand}` | `--size-subtitle` (44px) | Big Shoulders Display | 900 | Brand sub-mark or wordmark |
| `{typography.disp-card-name}` | `--size-subtitle` (44px) | Big Shoulders Display | 900 | Product card name (h3) |
| `{typography.num-hero}` | `--size-hero` (240px) | Big Shoulders Display | 900 | Primary hero statistic (`.num`) |
| `{typography.num-md}` | `--size-title` (96px) | Big Shoulders Display | 900 | Secondary statistic (a card's `.card-figure`) |
| `{typography.ttl-row}` | `--size-body` (30px) | Big Shoulders Display | 700 | Ledger row title |
| `{typography.body-emphasis}` | `--size-subtitle` (44px) | Albert Sans | 600 | Lead paragraph (`.lead`) |
| `{typography.body}` | `--size-body` (30px) | Albert Sans | 400 | Standard paragraph body |
| `{typography.body-md}` | `--size-body` (30px) | Albert Sans | 400 | Compact body inside cards |
| `{typography.micro-spec}` | `--size-label` (24px) | Albert Sans | 700 | Spec-checklist label (lightly tracked) |
| `{typography.micro-xl}` | `--size-label` (24px) | Albert Sans | 700 | Loosest tracked-caps micro-label (0.32em) |
| `{typography.micro-lg}` | `--size-label` (24px) | Albert Sans | 700 | Tracked-caps eyebrow label (0.2em) |
| `{typography.micro}` | `--size-label` (24px) | Albert Sans | 700 | Standard tracked-caps micro-label (0.16em) |
| `{typography.mono-md}` | `--size-body` (30px) | JetBrains Mono | 400 | Tabular date or value |
| `{typography.mono}` | `--size-label` (24px) | JetBrains Mono | 400 | Spec row (`.spec`), equalizer tick |
| `{typography.mono-tag}` | `--size-label` (24px) | JetBrains Mono | 400 | Tag text |
| `{typography.stamp-text}` | `--size-subtitle` (44px) | Big Shoulders Display | 900 | Red rectangular stamp text |
| `{typography.seal-text}` | `--size-subtitle` (44px) | Big Shoulders Display | 900 | Starburst seal text |
| `{typography.jp}` | inherit | Noto Sans JP | 500 | Japanese character accent |

### Defaults
- **Default size for a primary section headline (topbar context)**: `{typography.disp-section}` at `--size-title` (96px) in `{colors.ink}`.
- **Default size for a manifesto / centered-statement spread**: `{typography.disp-statement}` at `--size-display` (160px) in `{colors.ink}` with optional `<em>` color shift.
- **Default size for paragraph body**: `{typography.body}` at `--size-body` (30px).
- **Default size for a tracked-caps micro-label or eyebrow**: `{typography.micro}` at `--size-label` (24px), Albert Sans weight 700, 0.16em tracking, uppercase, in `{colors.ink}`.
- **Default size for a hero statistic**: `{typography.num-hero}` at `--size-hero` (240px) in `{colors.red}` (the `.num` class).
- **Default size for a tabular date or mono value**: `{typography.mono-md}` at `--size-body` (30px) in `{colors.ink}`.
- **Default size for the slide counter**: `--size-caption` (24px) in JetBrains Mono.
- **Default weight for any Big Shoulders Display element**: 900. (700 is reserved for `{typography.ttl-row}` — the ledger row title, which is the only sub-display moment in the system.)
- **Default weight for body**: 400; for micro-labels: 700; for emphasis body: 600–700.

When unsure between `{typography.disp-section}` and `{typography.disp-statement}` for the dominant text moment, choose `{typography.disp-section}` if the slide carries a topbar/body grid; choose `{typography.disp-statement}` if the slide is dedicated to a single centered statement.

### Signature Treatments
These treatments are **non-optional whenever the corresponding element type is used**:

- **Every Big Shoulders Display element carries negative letter-spacing** (-0.012em to -0.025em). Default tracking on Big Shoulders reads as untreated; the negative tracking is what gives display type its compressed, catalogue-cover density.
- **Every micro-label is uppercase with significant tracking** (0.16em, 0.18em, 0.2em, or 0.32em depending on context). A micro-label without uppercase + tracking reads as a body fragment, not a label.
- **The slide counter sits at bottom-right of each content slide**, in JetBrains Mono (`--font-label`) at `--size-caption` (24px): write the empty counter marker from § On the deck stage and the deck fills in `N / T`.
- **Every inline `<em>` inside a Big Shoulders display headline switches color** to `{colors.red}` (default) or `{colors.blue}` (on quote spreads where red is overloaded). Never use italic style; the color shift is the entire emphasis device.
- **Every spec row uses JetBrains Mono.** A spec row in Albert Sans reads as a body sentence, not as catalogue data.
- **Every starburst seal uses the 32-point clip-path polygon** with `{colors.ink}` fill and `{colors.paper}` text. Variations in point count or simplification (e.g., 8-point burst, 16-point) break the seal-recognition signal.
- **Every red stamp uses `{colors.red}` background with `{colors.paper}` text** and Big Shoulders 900. Stamp text is always uppercase, always tracked positively (0.02em).

### Typography Principles
The system's typographic rhythm comes from **face-to-face contrast**: Big Shoulders display (loud, condensed, ink) → Albert Sans body (quiet, neutral, sentence case) → JetBrains Mono data (mechanical, tabular, fixed-width) → Noto Sans JP (cultural punctuation). A slide that uses only one face reads as flat; a slide that uses Big Shoulders + Albert Sans + JetBrains Mono together reads as catalogue-correct.

Line-height: tight on display (0.84–0.94), generous on body (1.4–1.5), tight on micro and mono (1.0–1.3). Inverting these breaks the rhythm.

## Layout

### Canvas System
The deck stage scales, navigates and prints the slides; draw none of this.

### Frame Pattern
Most content slides keep the base slide padding (`--pad-y` 96px, `--pad-x` 120px). Inside it, a topbar — the h2 on the left, a tracked-caps meta-label on the right, over a 1.5px ink rule with 12px below the type — sits above a body region.

Cover, manifesto, and quote spreads break the frame pattern — they layer petals, ribbons, hero numerals, and lockups freely across the canvas without the topbar/body grid.

### Padding Scale
| Space | Value | Use |
|---|---|---|
| `--pad-y` / `--pad-x` | 96px / 120px | Slide padding: the frame inset |
| topbar gap | 12px | Between the topbar's type and its rule |
| `--gap` | 32px | Card grid inter-cell gap; card padding |
| two-column gap | 96px | The split layout's column gap (3 × `--gap`) |
| ledger row | 14px / 24px | A ledger row's vertical padding / column gap |
| qbody-box padding | 48px | Inside the quote callout |

## Depth and Elevation

### Hard Offset Shadow (Primary Technique)
The system uses **hard offset shadows in ink** at exactly one value: `8px 8px 0 {colors.ink}` (zero blur, solid ink). Applied to the `{components.qbody-box}` (quote callout) and other elevated paper-on-ribbons elements that need to lift off a busy underlying composition. The shadow is rare — most cards and panels rely on borders alone for definition, and the 8px ink shadow is reserved for the moment that earns it.

### Paper-Grain Texture (Atmospheric Layer)
The `{components.paper-texture}` halftone-dot pattern sits over every slide at 16% opacity. It is not depth in the strict sense but provides the foundational textural ground that makes every flat color block read as ink on paper. Removing it breaks the print register immediately. Required on every slide.

### Color-Block Layering
Depth comes primarily from **layered colored regions**: ribbons behind hero numerals; petals behind brand lockups; topstrip color tabs on top of paper cards; red stamps over ribbons. The high-contrast accents projecting forward against the warm cream backdrop is the system's primary depth grammar.

### Border Definition
Most cards and panels rely on 1.5px ink borders for definition, not shadows. A 1.5px ink border around a paper card on the same paper background reads as elevated through the boundary alone.

### No Soft Shadows
The system uses **no blurred `box-shadow`** (other than the single 8px hard offset on qbody-box), no `drop-shadow` filters, no rgba shadow tints. A soft modern shadow on any element breaks the print catalogue aesthetic.

## Shapes and Treatment

### Border Radius
| Value | Use |
|---|---|
| 0 | All cards, all stamps, all topbars, all bodies, all tags, all ledger rows |
| 50% | Petals (perfect circles) — used inside petal-clusters and scattered blobs only |
| Polygon clip-path (32-point starburst) | Rosette seal — the only complex shape primitive |

The system has **no rounded corner radii** other than perfect circles (petals) and the polygon-clipped starburst (seal). Every other shape is strict rectangular or square.

### Border Weights
- **1.5px solid `{colors.ink}`** — the standard border weight on cards, topbar rules, ledger header rules, qbody-box, the cover frame's bottom rule, the cover footer's top rule.
- **2px solid `{colors.ink}`** — the top rule of a mono spec row (`.spec`) and of a spec-checklist box.
- **1px solid rgba(58,37,22, 0.22)** — used as the hairline ledger row body divider.
- **1px dashed `{colors.ink}`** — used as the dashed rule separating a product card's description from its mono spec rows.

Borders are always ink (warm brown). Colored borders do not exist in this system.

### Decorative Element Types

**Petal cluster** (`{components.petals-cluster}`) — A 320px square holding 4–5 perfectly-circular colored petals (`{components.petal}`, each half the cluster's width) that overlap. Each petal is placed with an inline `top` / `left` percentage and its own `background-color`. The colors rotate across the primary palette (red, pink, orange, yellow, green, blue) — never all the same color. Used as a brand mark anchor in slide corners and as decorative ornament on quote spreads. The signature decorative element.

**Ribbon** (`{components.ribbon}`) — A 72px band of six solid color blocks side by side (red, orange, yellow, green, blue, pink), skewed -6°. Several stacked ribbons sweep across a region as parallel rays; a ribbon anchored to one slide edge can run past the opposite edge. The system's atmospheric layering signature.

**Rosette seal** (`{components.rosette-seal}`) — A 240px 32-point starburst clip-path shape filled `{colors.ink}` with cream text at `--size-subtitle` (44px). Carries a 1–4 character glyph: a year number ("26"), a volume number ("VOL 26"), or a 2-3 letter abbreviation. Used as authority mark on covers and closing colophons.

**Red rectangular stamp** (`{components.red-stamp}`) — A red rectangle with cream text at `--size-subtitle` (44px), 8px × 24px padding, rotated -3°. Used for status badges (COMPLETE, AS SEEN ON) and product callouts. Always Big Shoulders 900 uppercase.

**Product card** (`.card`) — Vertical card with a 1.5px ink border and square corners, an optional colored top strip, and a stacked body: card name in Big Shoulders 900 → description in Albert Sans 400 → mono spec rows (`.spec`). The catalogue grid's primary unit.

**Card topstrip** (`{components.card-topstrip}`) — A 24px tall solid-color band, first in a card, running its full width. Red by default; pink, orange or blue set inline. Reads as a Pantone color tab; identifies the card's variant within the grid.

**Spec row** (`.spec`) — A JetBrains Mono line at `--size-label` (24px) with a 2px ink rule above it and 12px between rule and text. A spec checklist stacks such rows, each led by a small ink-bordered square (filled ink with a cream `×` when on), drawn in the slide's own CSS.

**Ledger row** (`{components.ledger-row}`) — 5-column tabular row pattern: date (mono) | title (Big Shoulders 700) | edition (Albert Sans) | tag | nr indicator. The header row (`.ledger-row.head`) uses a 1.5px ink border-bottom; body rows use 1px hairline ink-alpha dividers.

**Equalizer bar chart** — Drawn in the slide's own CSS: columns that each stack 6 equal-height tiles, "on" tiles filled in one primary color per column from the bottom up like a VU meter, "off" tiles in `{colors.paper-dk}`.

**Qbody-box** (`{components.qbody-box}`) — Quote callout container with 48px padding, a 1.5px ink border and an 8px hard ink shadow. Sits on top of ribbons.

**Brand lockup** — Big Shoulders 900 wordmark over Albert Sans 600 sub-mark, positioned near the cover petals.

## Do's and Don'ts

### Do
- Keep the paper-grain halftone-dot texture (`{components.paper-texture}`) on every slide at 16% opacity. It is the foundational print register; removing it makes the deck look like a flat web template.
- Use Big Shoulders Display at weight 900 with negative letter-spacing (-0.012em to -0.025em) for every display moment.
- Apply tracked uppercase to every micro-label — 0.16em standard, 0.2em for eyebrows, 0.32em for the loosest manifesto kicker. Default tracking reads as a body sentence.
- Set hero statistics in `{colors.red}` at Big Shoulders 900. Pair with `{colors.blue}` for a second statistic.
- Use inline `<em>` in display headlines to shift color (red default, blue on quote spreads). Never italicize.
- Compose petal-cluster blob marks (4–5 overlapping perfect circles in primary colors) as decorative anchors in slide corners.
- Sweep the skewed multi-color ribbons (`{components.ribbon}`) behind hero content as atmospheric layering on cover and closing spreads.
- Place the slide counter on each content slide at bottom-right, in JetBrains Mono.
- Use JetBrains Mono for spec rows, dates, tags, and any tabular data — anything that should read as "data" instead of "editorial."
- Reserve the 32-point starburst seal and the red rectangular stamp for authority moments (covers, colophons, product callouts). They are signature marks; overuse degrades them.

### Don't
- Don't round any corner. Cards, stamps, tags, topbars — all strict rectangles. Petals (circles) and the starburst seal (polygon clip-path) are the only non-rectangular shapes.
- Don't use blurred `box-shadow`. The only shadow in the system is the 8px hard ink offset on quote callouts. Soft modern shadows break the print register.
- Don't substitute another display face for Big Shoulders Display. The condensed industrial 900 voice is the entire system identity.
- Don't substitute another mono face for JetBrains Mono. The tabular voice is part of the catalogue conceit.
- Don't use Big Shoulders Display for body paragraphs. It reads as overwrought at small body sizes.
- Don't use Albert Sans for display moments. Albert Sans is the neutral body face; display moments need Big Shoulders.
- Don't italicize for emphasis. Use inline `<em>` with red or blue color, or switch weight (Albert 400 → 700).
- Don't introduce a seventh primary color. The palette is locked at red / pink / orange / yellow / green / blue. Adding purple, cyan, or other hues breaks the catalogue color story.
- Don't fill a card border with a saturated accent color (red border, blue border). Borders are always ink.
- Don't leave the slide counter off a content slide. It is an editorial signal.

## On the Stage

The deck stage scales, navigates and prints the slides; draw none of this.

## CJK & International Content

### Recommended Chinese Pairing

| Role | Latin | Chinese | Weight mapping |
|---|---|---|---|
| Display / Headline / Statement / Hero numeral / Card name / Seal / Stamp / Lockup | Big Shoulders Display (900) | **站酷小薇体 ZCOOL XiaoWei** | regular (single weight) |
| Body / Body-md / Body-emphasis / Micro labels | Albert Sans (400 / 600 / 700) | **霞鹜文楷 LXGW WenKai** | regular |
| Tabular / Spec rows / Chips / Page numbers / Mono labels | JetBrains Mono (400 / 500) | **霞鹜文楷 LXGW WenKai** (or keep mono Latin-only for spec rows) | regular |
| Japanese accents | Noto Sans JP | *(unchanged)* | 500 / 700 |

### Mixed-Content Strategy

**Strategy A — display CJK + body CJK, each with its own character.** The cassette-package aesthetic is feminine-floral with industrial discipline, and the Chinese pairing should honor both halves. **ZCOOL XiaoWei (站酷小薇体)** is a graceful condensed display face with elegant high-contrast strokes — it echoes Big Shoulders Display's condensed verticality while carrying a softer, distinctly feminine voice that matches the petal-cluster decorative system. **LXGW WenKai (霞鹜文楷)** is a warm KaiTi-style body face based on Fontworks Klee — it has the friendly hand-curated quality that matches Albert Sans's role as the body voice, and reads beautifully at small sizes against the warm cream paper. Together the two CJK faces preserve the "industrial display + warm body" rhythm of the Latin system while landing the Chinese deck in a distinctly hand-curated, slightly-feminine register that suits Sakura Chroma's name and its floral motifs.

### Loading

The font links of this system. Copy them into the deck's `<head>` unchanged
(`shared/html-template.md`); the renderer caches and inlines them. They load every Latin and
Simplified Chinese family the Theme CSS names.

```html
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link href="https://fonts.googleapis.com/css2?family=Big+Shoulders+Display:wght@400;700;900&family=Albert+Sans:wght@400;500;700;900&family=JetBrains+Mono:wght@400;500;700&family=ZCOOL+XiaoWei&display=swap" rel="stylesheet">
<link href="https://cdn.jsdelivr.net/npm/lxgw-wenkai-webfont@1.7.0/lxgwwenkai-regular.css" rel="stylesheet">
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

- **The negative tracking on Big Shoulders display (-0.012em to -0.025em) must drop to 0** on CJK. ZCOOL XiaoWei is already a condensed face; negative tracking will collide glyphs.
- **The tracked-caps micro-labels (0.16em, 0.2em, 0.32em) have no CJK equivalent.** Drop tracking to 0 for CJK micro-labels and let the warm-brown ink color + bold weight carry the categorical-label signal. A "限定版 LIMITED EDITION" eyebrow can mix CJK + Latin in the same label — keep tracking 0 on the CJK characters and 0.16em+ on the Latin.
- **Inline `<em>` color shifts (to red or blue) work identically in CJK** — color emphasis is glyph-agnostic and lands beautifully on ZCOOL XiaoWei display headlines.
- **Petal clusters, ribbon bands, starburst seals, and red rectangular stamps are all glyph-agnostic** — they carry the system's industrial-catalogue voice equally well behind Chinese content.
- **The 32-point starburst seal carrying a 2–4 character glyph** works exceptionally well with a single Chinese character (限, 新, 季) at ZCOOL XiaoWei in `{colors.paper}` cream. The bold display weight makes the central glyph read as a maker's mark.
- **Spec rows in JetBrains Mono** present the trickiest decision: pure-Latin spec rows (`44.1 KHZ`, `LP / 33⅓`) preserve the catalogue conceit; localized spec rows in LXGW WenKai (`立体声`, `限定版`) read as a Chinese-market catalogue but lose the technical-spec voice. The right move is **mixed-language spec rows where Latin values stay mono and Chinese descriptors switch to LXGW WenKai inline.**
- **Noto Sans JP accents (限定版) remain unchanged** — Japanese characters share glyphs with Simplified Chinese in many cases but the Noto Sans JP rendering is intentional (Japanese-edition affect). On a Chinese-primary deck, swap to LXGW WenKai for these characters so they read as Chinese rather than as a Japanese loan.

### Known CJK Gap

ZCOOL XiaoWei is a single-weight face — there is no 900-equivalent. The Big Shoulders 900-weight loudness that defines the Latin display voice cannot be exactly matched. Compensate by reserving CJK display for moments where the soft elegance is welcome (cover spreads, quote slides) rather than where pure brutalist weight is needed (hero stats). For hero numerals, keep the figures in Latin numerals at Big Shoulders 900 — Chinese numerals (一二三四) don't carry the catalogue-cover statistical voice anyway.

## Iteration Guide

1. Every new content slide carries the paper-grain halftone-dot texture (`class="paper-texture"` on the `<section>`), the base slide padding (`--pad-y` 96px, `--pad-x` 120px), and the slide counter at bottom-right.
2. Any new content slide that follows the frame pattern opens with a topbar: display-section title on the left, tracked-caps meta-label on the right, separated from the body by a 1.5px ink rule.
3. Any new headline uses Big Shoulders Display weight 900 with negative tracking. For section topbars use `{typography.disp-section}`; for single-statement spreads use `{typography.disp-statement}`; for hero numerals use `{typography.num-hero}` in red.
4. Any new body uses Albert Sans 400; tracked-caps labels use Albert Sans 700 uppercase with 0.16–0.32em tracking; tabular content uses JetBrains Mono 400.
5. Any new card is a `.card` (1.5px ink border), with an optional `{components.card-topstrip}` (red / pink / orange / blue), and a body pattern of display name → Albert body → mono spec rows.
6. Any new ledger / tabular pattern uses the 5-column ledger-row grid with header underline (1.5px ink) and hairline body dividers (1px ink-alpha). Categorical tags are short mono labels on primary-palette fills.
7. Any new decorative anchor uses a `{components.petals-cluster}` (4–5 overlapping perfect-circle petals in mixed primary colors). Avoid ellipses — petals are always perfectly round.
8. Any new authority mark uses the 32-point starburst seal (ink-filled, cream text) or the red rectangular stamp. Seals are formal; stamps are punchy.
9. Any inline emphasis inside a display headline uses `<em>` with color shift to `{colors.red}` (default) or `{colors.blue}` (when red is overloaded). Never italicize.
10. Atmospheric layering — skewed ribbons (`{components.ribbon}`) behind hero content — appears on cover, closing, and stripe-spread moments. It is not a routine slide element; reserve it for spreads that earn atmospheric ambition.

## Known Gaps

- The system loads four Google Fonts (Big Shoulders Display, Albert Sans, JetBrains Mono, Noto Sans JP). Big Shoulders is multi-weight (500, 700, 800, 900); the system uses 700 and 900. Self-hosting recommended for production.
- The paper-grain texture is a CSS radial-gradient (not an SVG noise filter) so it tiles deterministically across browsers and is performant. The dot period is a fixed 4px.
- The 32-point starburst clip-path polygon is hardcoded; modifying the seal shape requires rewriting the polygon point list. The system is consistent only because the same polygon is reused everywhere — switching to a different starburst polygon breaks visual cohesion.
- A ribbon is as wide as its container: to bleed off the slide edges, a slide gives it a width past the slide and lets the slide clip it.
- The equalizer bar chart has no Theme CSS class: a slide draws it (`display: flex; flex-direction: column-reverse;` stacks the on-tiles from the bottom up).
- Hero statistics use inline `<sub>` and inline-style `font-size` overrides for sub-units (`26K`, `61%`), which sidesteps the typography token system. New stats should follow the same pattern: oversized numeral + smaller inline unit at ~34% the numeral's size in ink color.
- Noto Sans JP is loaded but used only once (限定版 "limited edition" in the cover footer). If a deck contains no Japanese content, the font load is unused weight; consider removing the import for non-Japanese decks.
