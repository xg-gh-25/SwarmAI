---
version: alpha
name: Blue Professional
register: professional
description: A restrained, consulting-grade presentation system on a warm cream canvas (#fdfae7) with a single saturated cobalt blue (#1e2bfa) as the only accent color. Display type runs Space Grotesk for headlines and numerical callouts; Inter handles body and chrome. Cards are an opaque pale cobalt (#eef0fd) with 1.5px translucent cobalt borders and 12-14px rounded corners — quiet, never bordered in solid color. The aesthetic borrows from investment-research reports, McKinsey-grade quarterly briefings, and contemporary financial dashboards — measured, data-dense without feeling crowded, and unmistakably professional. The system is built for executive readability at distance, with strong typographic hierarchy and a single accent color carrying every emphasis moment.

colors:
  bg: "#fdfae7"
  primary: "#1e2bfa"
  text: "#111111"
  text-muted: "#6b6b6b"
  text-light: "#9a9a9a"
  accent-light: "#e4e7fd"
  accent-medium: "#d5dafc"
  border: "rgba(30, 43, 250, 0.2)"
  card-bg: "#eef0fd"
  positive: "#059669"
  negative: "#dc2626"

typography:
  h1:
    fontFamily: "'Space Grotesk', sans-serif"
    fontWeight: 700
    lineHeight: 1.1
    letterSpacing: -0.02em
  h2:
    fontFamily: "'Space Grotesk', sans-serif"
    fontWeight: 600
    lineHeight: 1.1
    letterSpacing: -0.02em
  h3:
    fontFamily: "'Space Grotesk', sans-serif"
    fontWeight: 500
    lineHeight: 1.3
    letterSpacing: -0.02em
  h4-eyebrow:
    fontFamily: "'Space Grotesk', sans-serif"
    fontWeight: 600
    lineHeight: 1.1
    letterSpacing: 0.08em
    textTransform: uppercase
    color: "{colors.primary}"
  body:
    fontFamily: "'Inter', sans-serif"
    fontWeight: 400
    lineHeight: 1.6
    color: "{colors.text-muted}"
  metric-value:
    fontFamily: "'Space Grotesk', sans-serif"
    fontWeight: 700
    lineHeight: 1
    color: "{colors.primary}"
  metric-label:
    fontFamily: "'Inter', sans-serif"
    fontWeight: 600
    lineHeight: 1.3
    color: "{colors.text}"
  metric-desc:
    fontFamily: "'Inter', sans-serif"
    fontWeight: 400
    lineHeight: 1.5
    color: "{colors.text-muted}"
  metric-support:
    fontFamily: "'Inter', sans-serif"
    fontWeight: 400
    lineHeight: 1.45
    color: "{colors.text-muted}"
  stat-num:
    fontFamily: "'Space Grotesk', sans-serif"
    fontWeight: 700
    lineHeight: 1
    color: "{colors.primary}"
  stat-name:
    fontFamily: "'Inter', sans-serif"
    fontWeight: 500
    lineHeight: 1.35
    color: "{colors.text}"
  stat-context:
    fontFamily: "'Inter', sans-serif"
    fontWeight: 400
    lineHeight: 1.4
    color: "{colors.text-light}"
  agenda-num:
    fontFamily: "'Space Grotesk', sans-serif"
    fontWeight: 700
    lineHeight: 1
    color: "{colors.primary}"
  insight-num:
    fontFamily: "'Space Grotesk', sans-serif"
    fontWeight: 600
    lineHeight: 1.7
    letterSpacing: 0.05em
    color: "{colors.primary}"
  split-highlight:
    fontFamily: "'Space Grotesk', sans-serif"
    fontWeight: 500
    lineHeight: 1.4
    color: "{colors.text}"
  blockquote:
    fontFamily: "'Space Grotesk', sans-serif"
    fontWeight: 500
    lineHeight: 1.35
    color: "{colors.text}"
  step-circle-text:
    fontFamily: "'Space Grotesk', sans-serif"
    fontWeight: 700
    lineHeight: 1
  step-title:
    fontFamily: "'Space Grotesk', sans-serif"
    fontWeight: 600
    lineHeight: 1.2
  bar-label:
    fontFamily: "'Inter', sans-serif"
    fontWeight: 500
    lineHeight: 1.3
    color: "{colors.text}"
  bar-pct:
    fontFamily: "'Space Grotesk', sans-serif"
    fontWeight: 600
    color: "{colors.primary}"
  tag:
    fontFamily: "'Space Grotesk', sans-serif"
    fontWeight: 500
    lineHeight: 1
    color: "{colors.primary}"
  counter:
    fontFamily: "'Space Grotesk', sans-serif"
    fontWeight: 500
    lineHeight: 1
    letterSpacing: 0.05em
    color: "{colors.text-muted}"
  meta:
    fontFamily: "'Space Grotesk', sans-serif"
    fontWeight: 400
    lineHeight: 1.4
    letterSpacing: 0.05em
    color: "{colors.text-light}"
  cite:
    fontFamily: "'Space Grotesk', sans-serif"
    fontWeight: 500
    lineHeight: 1.4
    letterSpacing: 0.04em
    textTransform: uppercase
    color: "{colors.text-muted}"

spacing:
  accent-line-width: "60px"
  accent-line-height: "4px"

canvas:
  background: "{colors.bg}"

radii:
  pill: "100px"
  card-lg: "14px"
  card-md: "12px"
  bar: "6px"
  circle: "50%"

components:
  card-tinted-sm:
    background: "{colors.card-bg}"
    border: "1px solid {colors.border}"
    borderRadius: 12px
    description: "Compact tinted card with a 1px border, on a .card. Used for stat cells, detail blocks (a small h3 + a list) and small data blocks."
  tag-pill:
    background: "{colors.accent-light}"
    color: "{colors.primary}"
    borderRadius: 100px
    fontFamily: "'Space Grotesk', sans-serif"
    fontWeight: 500
    description: "Pill-shaped tag sitting in the top-right of the slide-header. Fully rounded, pale cobalt background, cobalt text."
  cta-button:
    background: "{colors.primary}"
    color: "{colors.bg}"
    borderRadius: 100px
    fontFamily: "'Space Grotesk', sans-serif"
    fontWeight: 600
    description: "Primary CTA. Fully rounded solid cobalt pill with cream text."
  accent-line:
    width: 60px
    height: 4px
    background: "{colors.primary}"
    borderRadius: 2px
    description: "Short horizontal cobalt rule, 60x4px, slightly rounded. Used above cover titles and as eyebrow separators."
  bar-track:
    height: 36px
    background: "{colors.accent-light}"
    borderRadius: 6px
    description: "Horizontal bar chart track. Pale cobalt with 6px rounded corners."
  bar-fill:
    height: "100%"
    background: "{colors.primary}"
    borderRadius: 6px
    description: "Solid cobalt fill inside bar-track. Width carries the data value."
  step-circle:
    width: 72px
    height: 72px
    borderRadius: 50%
    background: "{colors.primary}"
    color: "{colors.bg}"
    description: "Circular numbered step marker in cobalt with cream numeral. Sequential steps reduce opacity (1.0 → 0.85 → 0.7 → 0.55) to suggest fade-into-future."
  split-highlight-block:
    background: "{colors.accent-light}"
    borderLeft: "4px solid {colors.primary}"
    borderRadius: 12px
    description: "Highlighted callout block with cobalt left rule and pale cobalt fill. Used for inline pull-quotes inside split-column layouts."
  cover-decoration:
    background: "{colors.accent-light}"
    description: "Diagonal pale cobalt panel filling the right ~35% of a cover slide, set as a class on the slide's section."
  cover-dots:
    width: 42px
    height: 42px
    description: "A 3x3 grid of cobalt dots at 25% opacity, placed in open space on cover surfaces."
  closing-circles:
    width: 500px
    height: 500px
    border: "1px solid {colors.border}"
    borderRadius: "50%"
    description: "Two concentric centered circles (500px outer, 360px inner) as atmospheric decoration on closing-class surfaces."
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
/* Blue Professional: Theme CSS for the 1920x1080 deck stage. Paste it whole into src/shared.css
   after shared/viewport-base.css (shared/html-template.md). */
:root {
    /* palette */
    --c-bg: #fdfae7;
    --c-primary: #1e2bfa;
    --c-text: #111111;
    --c-text-muted: #6b6b6b;
    --c-text-light: #9a9a9a;
    --c-accent-light: #e4e7fd;
    --c-accent-medium: #d5dafc;
    --c-border: rgba(30, 43, 250, 0.2);
    --c-card-bg: #eef0fd;
    --c-positive: #059669;
    --c-negative: #dc2626;
    /* roles read by viewport-base.css */
    --stage-bg: var(--c-bg);
    --slide-bg: var(--c-bg);
    --ink: var(--c-text);
    --ink-muted: var(--c-text-muted);
    --accent: var(--c-primary);
    --rule: var(--c-border);
    /* fonts: Latin first, then Simplified Chinese, then generic */
    --font-display: 'Space Grotesk', 'Noto Sans SC', sans-serif;
    --font-body: 'Inter', 'Noto Sans SC', sans-serif;
    --font-label: 'Space Grotesk', 'Noto Sans SC', sans-serif;
    /* type scale, stage px */
    --size-display: 120px;
    --size-title: 72px;
    --size-subtitle: 40px;
    --size-body: 30px;
    --size-label: 24px;
    --size-caption: 24px;
    --weight-display: 700;
    --weight-title: 600;
    --weight-body: 400;
    --leading-display: 1.1;
    --leading-title: 1.1;
    --leading-body: 1.6;
    --tracking-display: -0.02em;
    --tracking-title: -0.02em;
    --label-transform: uppercase;
    --label-tracking: 0.08em;
}
deck-stage .eyebrow { font-weight: 600; }
deck-stage .slide-header { display: flex; align-items: center; justify-content: space-between; gap: var(--gap); }
deck-stage .tag, deck-stage .tag-pill { align-self: flex-start; padding: 8px 22px; border-radius: 100px; background-color: var(--c-accent-light); color: var(--accent); font-family: var(--font-label); font-size: var(--size-label); font-weight: 500; }
deck-stage .slide-header .tag-pill { align-self: center; }
deck-stage .accent-line { width: 60px; height: 4px; border-radius: 2px; background-color: var(--accent); }
deck-stage .card { padding: 32px 36px; border: 1.5px solid var(--c-border); border-radius: 14px; background-color: var(--c-card-bg); }
deck-stage .metric { font-family: var(--font-display); font-size: 88px; font-weight: 700; line-height: 1; color: var(--accent); }
deck-stage .up { color: var(--c-positive); }
deck-stage .down { color: var(--c-negative); }
deck-stage .cta-button { align-self: flex-start; padding: 20px 48px; border-radius: 100px; background-color: var(--accent); color: var(--c-bg); font-family: var(--font-label); font-size: var(--size-body); font-weight: 600; }
deck-stage .step-circle { display: flex; align-items: center; justify-content: center; flex: none; width: 72px; height: 72px; border-radius: 50%; background-color: var(--accent); color: var(--c-bg); font-family: var(--font-display); font-size: var(--size-label); font-weight: 700; line-height: 1; }
deck-stage :nth-child(2) > .step-circle { opacity: 0.85; }
deck-stage :nth-child(3) > .step-circle { opacity: 0.7; }
deck-stage :nth-child(n+4) > .step-circle { opacity: 0.55; }
/* a bar: <div class="bar-track"><div class="bar-fill" style="width: 62%"></div></div> */
deck-stage .bar-track { height: 36px; border-radius: 6px; background-color: var(--c-accent-light); overflow: hidden; }
deck-stage .bar-fill { height: 100%; border-radius: 6px; background-color: var(--accent); }
deck-stage .split-highlight-block { padding: 28px 32px; border-left: 4px solid var(--accent); border-radius: 12px; background-color: var(--c-accent-light); color: var(--ink); font-family: var(--font-display); font-size: var(--size-subtitle); font-weight: 500; line-height: 1.4; }
/* a compact card, on a .card: class="card card-tinted-sm" (stat cells, detail blocks) */
deck-stage .card-tinted-sm { padding: 24px 28px; border-width: 1px; border-radius: 12px; }
/* cover: class="cover-decoration" on the <section> draws the diagonal pale cobalt panel on its right */
deck-stage > section.cover-decoration { background-image: linear-gradient(105deg, transparent 62%, var(--c-accent-light) 62%); }
/* a 3x3 grid of cobalt dots; position it in open space (style="position: absolute; left: ...; top: ...") */
deck-stage .cover-dots { width: 42px; height: 42px; opacity: 0.25; background-image: radial-gradient(circle at 3px 3px, var(--accent) 3px, transparent 3px); background-size: 18px 18px; }
/* closing: two concentric rings centred on the slide */
deck-stage .closing-circles { position: absolute; left: 50%; top: 50%; width: 500px; height: 500px; transform: translate(-50%, -50%); border: 1px solid var(--c-border); border-radius: 50%; pointer-events: none; }
deck-stage .closing-circles::after { content: ""; position: absolute; left: 50%; top: 50%; width: 360px; height: 360px; transform: translate(-50%, -50%); border: 1px solid var(--c-border); border-radius: 50%; }
```


## Overview

Blue Professional is a **consulting-grade presentation system** designed for executive briefings, research deliverables, and quarterly reviews. Its foundational visual premise is **restraint with one strong commitment**: a warm cream canvas (`{colors.bg}` — `#fdfae7`) and a single saturated cobalt (`{colors.primary}` — `#1e2bfa`) that carries every accent, every metric, every CTA, every eyebrow, every chart fill. There is no secondary brand color, no palette of pastels, no warm/cool pairing — just cream, cobalt, and a tight ladder of muted grays for body text.

The type system uses two open Google Fonts in tightly defined roles. **Space Grotesk** (weights 300-700) is the display, headline, numerical, and chrome face — used for h1-h3 headings, all metric/stat numerals, eyebrow labels (in uppercase with 0.08em tracking), tag pills, CTAs, slide counters, agenda numbers, and step circles. Its slightly geometric character + soft humanist warmth makes it read as both modern (suitable for AI/tech audiences) and trustworthy (suitable for finance audiences). **Inter** (weights 300-600) is the body face — used for paragraph text, list bodies, metric descriptions, and table-style content. The Space Grotesk / Inter pairing is deliberately ordinary; what makes the system feel distinctive is the discipline of their usage, not the novelty of the faces.

The color philosophy is **one accent, three text grays**. Cobalt does all the emphasis work: headlines stay in `{colors.text}` (a near-black `#111111`), but every metric value, every eyebrow, every CTA, every chart bar, every callout border, every step circle is cobalt. Body text uses a three-step gray ladder — `{colors.text}` for primary body, `{colors.text-muted}` (`#6b6b6b`) for paragraph body and metric descriptions, `{colors.text-light}` (`#9a9a9a`) for tertiary metadata. Only two non-cobalt accent colors exist: `{colors.positive}` (a subdued green `#059669`) and `{colors.negative}` (a subdued red `#dc2626`), used only on directional change indicators (arrows and percentages on metric cards, in the `.up` and `.down` classes) — and these are inline text colors, not fills.

Depth is **soft and tinted**, never offset or shadowed. Cards are an opaque pale cobalt (`{colors.card-bg}` — `#eef0fd`) with 1.5px translucent cobalt borders (`{colors.border}` — cobalt at 20% opacity) and 12-14px rounded corners. There are no drop shadows. The lack of harsh shadows is what gives the system its quiet, premium feel — every elevation is implied by border + tint, not by shadow.

**Density philosophy: balanced and data-dense without crowding.** This system is built to carry information — six-stat dashboards, six-card detail grids, seven-bar rankings, multi-column splits with callouts and mini-stats. The system reads as authoritative when populated with substantive content and timid when sparse. A typical surface holds: a slide-header (eyebrow + tag pill) + a section h2 headline + a grid or list of 3-6 information cells. Cards have moderate internal padding (32px 36px) and a moderate inter-card gap (the `--gap`, 32px) — neither tight nor airy. The system can support both quote/cover-class surfaces (one bold statement in space) and dashboard-class surfaces (six cards of dense data) without feeling like two different systems.

**Key Characteristics:**
- Warm cream ground (`{colors.bg}`) on every surface — never pure white, never gray.
- Single saturated cobalt (`{colors.primary}`) as the only accent — used for every eyebrow, metric, CTA, and chart fill.
- Space Grotesk (display + chrome) + Inter (body) — never substitute either.
- Cards are an opaque pale cobalt with 1.5px cobalt-at-20% borders and 12-14px rounded corners.
- Soft pill-shaped chrome (`{components.tag-pill}`, `{components.cta-button}`) with full `100px` border-radius.
- Headlines use Space Grotesk weight 600-700 with -0.02em tracking on a near-black text color.
- Body uses Inter weight 400 at `--size-body` (30px) with 1.6 line-height in the muted gray.
- Every slide carries a slide-header (eyebrow + tag pill), a single h2, and a flexible content region — the structure is rhythmic across the deck.
- The only chrome on a slide is its counter marker in the slide foot; the deck stage navigates.
- Decorative atmospheric elements (`{components.closing-circles}`, `{components.cover-dots}`, the `{components.cover-decoration}` diagonal panel) appear only on cover and closing-class surfaces.

## Colors

### Palette

- **Bg** (`{colors.bg}` — `#fdfae7`): The warm cream canvas. The default and universal surface. Slightly green-cream-leaning warmth that distinguishes the system from corporate-template white. Every slide rests on this ground.
- **Primary** (`{colors.primary}` — `#1e2bfa`): The signature cobalt. A highly saturated electric blue that carries every emphasis moment. Used for eyebrows, metric values, stat numerals, chart bar fills, CTA fills, step circles, accent lines, agenda numbers, and the left rule on highlight blocks. No other accent color exists.
- **Text** (`{colors.text}` — `#111111`): The primary text color. Near-black, slightly warmer than `#000000`. Used for h1-h3 headlines, primary content text, metric labels, and any text that should carry full weight.
- **Text-muted** (`{colors.text-muted}` — `#6b6b6b`): Secondary text — body paragraphs, metric descriptions, captions. Reads as comfortably softer than the primary text without disappearing.
- **Text-light** (`{colors.text-light}` — `#9a9a9a`): Tertiary text — slide meta info, hairline dividers in text, stat context lines. The lightest readable gray; below this, text becomes ambient noise.
- **Accent-light** (`{colors.accent-light}` — `#e4e7fd`): An opaque pale cobalt, the default tint for tag pills, bar tracks, highlight callouts, and the cover-decoration panel.
- **Accent-medium** (`{colors.accent-medium}` — `#d5dafc`): A slightly deeper opaque pale cobalt, available but used sparingly.
- **Border** (`{colors.border}` — `rgba(30, 43, 250, 0.2)`): Cobalt at 20% opacity. The universal soft border color for cards, decorative circles, and structural rules.
- **Card-bg** (`{colors.card-bg}` — `#eef0fd`): An opaque pale cobalt, the palest of the three tints. The universal card fill — softer than accent-light, reading as a clearly blue surface that lifts slightly off the cream ground.
- **Positive** (`{colors.positive}` — `#059669`): Subdued green. Used only inline as the text color for positive-change indicators (up-arrow + percentage). Never used as a fill or border.
- **Negative** (`{colors.negative}` — `#dc2626`): Subdued red. Used only inline as the text color for negative-change indicators. Never used as a fill or border.

### Defaults

- **Default surface background**: `{colors.bg}` — every surface starts on cream.
- **Default headline color**: `{colors.text}` (`#111111`) — headlines are near-black, never cobalt. Cobalt is reserved for accent moments (eyebrows, metrics, CTAs).
- **Default body text color**: `{colors.text-muted}` (`#6b6b6b`) — body paragraphs default to muted, not full black.
- **Default eyebrow color**: `{colors.primary}` — eyebrows are always cobalt, always uppercase, always with 0.08em tracking.
- **Default card fill**: `{colors.card-bg}` (opaque pale cobalt, `#eef0fd`) — the universal soft tint.
- **Default card border**: `{colors.border}` (cobalt at 20%) at 1px or 1.5px. Never solid full-cobalt borders.
- **Default card border-radius**: 14px on `.card` (`{radii.card-lg}`, metric cards), 12px on `{components.card-tinted-sm}` (`{radii.card-md}`, stat cells and detail blocks).
- **Default accent for any numerical value (metric, stat, agenda number, bar percentage)**: `{colors.primary}`.
- **Default chart bar color**: `{colors.primary}` solid fill on a `{colors.accent-light}` track.
- **Default CTA**: `{components.cta-button}` — solid cobalt pill with cream text and 100px border-radius.
- **Default tag pill**: `{components.tag-pill}` — soft cobalt tint with cobalt text and 100px border-radius, paired with an eyebrow in the slide-header.

The system has **no secondary accent color**. Don't reach for orange, teal, or purple to differentiate categories — the single-cobalt discipline is the system's identity. Categorical differentiation should be done through positioning, sizing, or labeling, not through additional hues.

## Typography

### Font Family Stack
The system runs two faces, each with a single role.

**Space Grotesk** (Google Fonts, weights 300-700) is the display + numerical + chrome face. Used for every h1, h2, h3, h4 heading; every numerical callout (metric values, stat numbers, agenda numbers, bar percentages, step circles); every chrome element (tag pills, CTAs, slide counters); and every uppercase eyebrow with 0.08em tracking. Its slightly geometric character + softly rounded humanist forms read as both contemporary and trustworthy — suitable for both AI/tech and finance audiences.

**Inter** (Google Fonts, weights 300-600) is the body face. Used for paragraph text, list bodies, metric descriptions, agenda descriptions, detail-card body, and any longer-form content. Set at weight 400 with line-height 1.6 in the muted gray, Inter reads as comfortable, generous, and editorial.

The face roles are non-overlapping: Space Grotesk handles every numeral and every heading; Inter handles every paragraph and list body. Don't cross the boundary — Inter h1 reads as a different brand; Space Grotesk body reads as a tech startup landing page.

### Typography Scale

| Token | Size (stage) | Family | Weight | Use |
|---|---|---|---|---|
| `{typography.h1}` | `--size-display` (120px) | Space Grotesk | 700 | Cover or closing title |
| `{typography.h2}` | `--size-title` (72px) | Space Grotesk | 600 | Primary section headline on each slide |
| `{typography.h3}` | `--size-subtitle` (40px) | Space Grotesk | 500 | Agenda item / region title |
| `{typography.h4-eyebrow}` | `.eyebrow` at `--size-label` (24px) | Space Grotesk | 600 | Uppercase eyebrow in the slide-header (always cobalt) |
| `{typography.body}` | `--size-body` (30px) | Inter | 400 | Standard body paragraph |
| `{typography.metric-value}` | `.metric` at 88px | Space Grotesk | 700 | Large metric numeral in a callout card |
| `{typography.metric-label}` | `--size-body` (30px) | Inter | 600 | Metric label line under the numeral |
| `{typography.metric-desc}` | `--size-body` (30px) | Inter | 400 | Metric supporting description paragraph |
| `{typography.metric-support}` | `--size-body` (30px) | Inter | 400 | Metric supporting bullet list |
| `{typography.stat-num}` | `.card-figure` at `--size-title` (72px) | Space Grotesk | 700 | Stat-cell numeral |
| `{typography.stat-name}` | `--size-body` (30px) | Inter | 500 | Stat-cell descriptive name line |
| `{typography.stat-context}` | `--size-caption` (24px) | Inter | 400 | Stat-cell tertiary context line below a hairline divider |
| `{typography.agenda-num}` | `--size-subtitle` (40px) | Space Grotesk | 700 | Agenda item numeral |
| `{typography.insight-num}` | `--size-label` (24px) | Space Grotesk | 600 | Number prefix ("01", "02") of a numbered list item |
| `{typography.split-highlight}` | `.split-highlight-block` at `--size-subtitle` (40px) | Space Grotesk | 500 | Inline pull-quote text inside a split-highlight block |
| `{typography.blockquote}` | the quote layout's blockquote, 1.45 x `--size-subtitle` | Space Grotesk | 500 | Quote-class headline body |
| `{typography.step-circle-text}` | `--size-label` (24px) | Space Grotesk | 700 | Numeral inside a circular step marker |
| `{typography.step-title}` | `--size-subtitle` (40px) | Space Grotesk | 600 | Step title beneath a step circle |
| `{typography.bar-label}` | `--size-body` (30px) | Inter | 500 | Bar chart row label |
| `{typography.bar-pct}` | `--size-label` (24px) | Space Grotesk | 600 | Bar chart row percentage value |
| `{typography.tag}` | `--size-label` (24px) | Space Grotesk | 500 | Tag pill text in slide-header |
| `{typography.counter}` | `--size-caption` (24px) | Space Grotesk | 500 | Slide counter |
| `{typography.meta}` | `--size-caption` (24px) | Space Grotesk | 400 | Cover meta line (e.g., date / confidential marker) |
| `{typography.cite}` | `.attribution` at `--size-label` (24px) | Space Grotesk | 500 | Cite/attribution under a pull-quote, uppercase with 0.04em tracking |

### Defaults

- **Default size for a cover title**: `{typography.h1}` at `--size-display` (120px). Always Space Grotesk weight 700 with -0.02em tracking.
- **Default size for the primary section headline on each slide**: `{typography.h2}` at `--size-title` (72px). Space Grotesk weight 600. The "section h2" is the system's structural workhorse — every content slide has one.
- **Default size for a region or agenda-item title**: `{typography.h3}` at `--size-subtitle` (40px).
- **Default size for the eyebrow above the h2**: `{typography.h4-eyebrow}`, the `.eyebrow` at `--size-label` (24px) in cobalt, uppercase, 0.08em tracking.
- **Default size for paragraph body**: `{typography.body}` at `--size-body` (30px). Inter weight 400 with line-height 1.6.
- **Default size for a large metric numeral**: `{typography.metric-value}`, the `.metric` at 88px. For dashboard stat cells, step down to `{typography.stat-num}`, a `.card-figure` at `--size-title` (72px).
- **Default size for a quote body**: `{typography.blockquote}`, the quote layout's blockquote. Always Space Grotesk weight 500.
- **Default weight for Space Grotesk headings**: 500 (h3) → 600 (h2 and eyebrow) → 700 (h1 and numerical callouts). Don't reach for weight 400 or 800; the weight ladder is fixed.
- **Default weight for Inter body**: 400. Inter body at 500-600 reads as too assertive; at 300 reads as too thin.
- **Default tracking for h1-h3 headings**: -0.02em. Without negative tracking, Space Grotesk display reads as untreated.
- **Default tracking for the h4 eyebrow**: 0.08em uppercase. Without the wide tracking + uppercase combination, the eyebrow doesn't read as an eyebrow.

When unsure which heading token to reach for, default to `{typography.h2}` (`--size-title`, 72px) for the slide's primary text moment. `{typography.h3}` is for region or agenda-item titles; `{typography.h1}` is reserved for cover and closing.

### Signature Treatments

These treatments are **non-optional whenever the corresponding element type is used**:

- **Every eyebrow (`.eyebrow`) is Space Grotesk weight 600 in `{colors.primary}` cobalt, uppercase, with 0.08em letter-spacing.** No exceptions. An eyebrow without uppercase + tracking + cobalt color is not the system's eyebrow — it's a stray sans element.
- **Every headline (h1, h2, h3) uses negative letter-spacing of -0.02em.** Default-tracked Space Grotesk display reads as untreated and breaks the editorial discipline.
- **Every headline uses `{colors.text}` (`#111111`), not cobalt.** Cobalt headlines are forbidden — cobalt is reserved for accent moments (eyebrows, metrics, CTAs, chart bars). Reversing this collapses the visual hierarchy.
- **Every numerical callout (metric value, stat number, agenda number, bar percentage, step circle) is Space Grotesk weight 600-700 in `{colors.primary}` cobalt.** Numerical values are the system's primary accent moment.
- **Every body paragraph is Inter weight 400 in `{colors.text-muted}` (`#6b6b6b`) with line-height 1.6.** Body in pure black reads as too heavy; body in text-light reads as too faint.
- **Every CTA is the `{components.cta-button}` pattern: solid cobalt pill with cream text, 100px border-radius, 20px × 48px padding.** CTAs in any other shape or color don't exist.
- **Every tag pill is the `{components.tag-pill}` pattern: pale cobalt with cobalt text, 100px border-radius, 8px × 22px padding.** Tag pills with solid backgrounds or borders break the system.
- **Every `.slide-header` places the eyebrow on the left and the tag pill on the right.** This is the structural rhythm of every content slide.

### Typography Principles

The voice contrast is **near-black display headlines ↔ cobalt eyebrows + numerals ↔ muted gray body**. Italic and underline are not used. The only emphasis mechanisms are: switching weight within the Space Grotesk ladder, switching color from text-muted to text or to cobalt, and uppercase + tracking on labels.

Numerical content is **always Space Grotesk**, even small numerical labels (bar percentages, slide counters, mini-stat values). The mono-flavored character of Space Grotesk at numerical sizes mimics tabular figures without requiring an actual monospace face.

## Layout

### Canvas System
Each slide is the 1920×1080 stage, padded at `--pad-y` (96px) and `--pad-x` (120px) by the base. The deck stage scales, navigates and prints the slides; draw none of this.

### Padding and Gap Scale

| Space | Stage value | Use |
|---|---|---|
| Slide padding | `--pad-y` 96px, `--pad-x` 120px | From the slide edge to content |
| Card padding | 32px 36px | Inside a `.card` (metric cards) |
| Compact card padding | 24px 28px | Inside a `{components.card-tinted-sm}` (stat cells, detail blocks) |
| Highlight padding | 28px 32px | Inside a `{components.split-highlight-block}` |
| Gap | `--gap` 32px | Between the blocks of a slide, between cards, below the slide-header |

### Slide Counter
Where a slide shows its number, write the `<span data-slide-counter><span data-slide-number="2"></span> / <span data-slide-total="2"></span></span>` marker in the slide's `.slide-foot`; the base sets it in Space Grotesk at `--size-caption` (24px) in text-muted gray.

### Slide-Header Structure
Every content slide carries a `.slide-header` band at the top: an `.eyebrow` on the left, a tag pill on the right. Below the slide-header sits the section h2, then the content region (a grid, list, chart, or split). Cover, quote, and closing slides skip the slide-header in favor of centered content.

### Content Grids
The system uses repeated grid patterns for content layout: 2×3 agenda grid, 3-column metric row, 3-column stats grid (becomes 2 rows on dashboards), 1.05fr/1fr split-body, 4-step timeline row, 2-column detail grid. These are content-density containers; the grid choice depends on content volume, not on a fixed layout vocabulary.

## Depth and Elevation

### Tinted Cards (Primary Depth Mechanism)
The system uses **soft cobalt-tinted backgrounds + soft cobalt-borders + rounded corners** to create the impression of elevation without using shadows. A card with `background: {colors.card-bg}` (opaque pale cobalt, `#eef0fd`) and `border: 1.5px solid {colors.border}` (cobalt at 20%) sits visually above the cream ground without any actual offset. This treatment is the system's depth language.

### No Drop Shadows on Cards
There are no `box-shadow` declarations on cards, stat cells, detail cards, or any content container, and none on the CTA either.

### Border-Left Accent (Highlight Block)
The `{components.split-highlight-block}` uses a 4px solid cobalt left border to signal "this is a quoted callout, distinct from surrounding body". This is the system's structural accent mechanism — it's not a shadow, but it carries the same elevation cue (the colored rule pulls the block forward visually).

### Rounded Corners as Softness
The 12-14px border-radius on cards is part of the depth language. Without rounded corners, the cobalt-tinted cards would read as flat panels; the soft radius softens them into "lifted" surfaces.

### Atmospheric Decorations
Decorative elements (the `{components.cover-decoration}` diagonal panel and the `{components.cover-dots}` grid on a cover, the concentric `{components.closing-circles}` on a closing slide) appear only on cover and closing-class surfaces. They are atmospheric, not structural — used to soften open-space surfaces without filling them with content.

## Shapes and Treatment

### Border Radius
- **`{radii.pill}` = 100px** — fully rounded. Used on `{components.tag-pill}`, `{components.cta-button}`, and any pill-shaped chrome.
- **`{radii.card-lg}` = 14px** — used on large metric cards.
- **`{radii.card-md}` = 12px** — used on `{components.card-tinted-sm}` stat cells and detail cards, and on split-highlight blocks.
- **`{radii.bar}` = 6px** — used on bar tracks and bar fills.
- **`{radii.circle}` = 50%** — used on step circles, the closing circles, and the cover dots.

The radius ladder is graduated: tighter radii on smaller chrome, larger radii on bigger cards, fully rounded on pills, perfect circles on chrome. The system has **no square corners** anywhere.

### Border Weights
- **1px solid `{colors.border}`** — universal soft border. Used on `{components.card-tinted-sm}` cells, agenda items (bottom border only), stat-context dividers (top border only), and the closing circles.
- **1.5px solid `{colors.border}`** — slightly heavier soft border. Used on `.card` (metric cards).
- **2px solid `{colors.border}`** — used on the split column divider (border-left on the right column of split layouts).
- **4px solid `{colors.primary}`** — used only as the left rule on `{components.split-highlight-block}` to signal a quoted callout.

The borders are **never opaque cobalt** — they are always at 20% opacity (`{colors.border}`). This is what gives the system its quiet, lifted quality.

### Decorative Element Types

**Tinted card** (`.card`) — Opaque pale cobalt background (`#eef0fd`) with 1.5px cobalt-at-20% border, 14px radius. The primary content card; `{components.card-tinted-sm}` is its compact form (1px border, 12px radius).

**Tag pill** (`{components.tag-pill}`) — Fully rounded pale cobalt (`#e4e7fd`) pill with cobalt text. Sits in the top-right of the slide-header.

**Eyebrow** (`.eyebrow`, `{typography.h4-eyebrow}`) — Uppercase cobalt label with 0.08em tracking. Sits in the top-left of the slide-header.

**CTA button** (`{components.cta-button}`) — Solid cobalt pill with cream text. The system's only solid-color element. Used once per closing surface.

**Accent line** (`{components.accent-line}`) — A short 60×4 horizontal cobalt rule with 2px radius. Used above cover titles and as eyebrow separators on open-space surfaces.

**Step circle** (`{components.step-circle}`) — A 72×72 solid cobalt circle with cream Space Grotesk numeral inside. Sequential timeline steps reduce opacity (1.0 → 0.85 → 0.7 → 0.55) to suggest fade-into-future.

**Bar track + fill** (`{components.bar-track}` + `{components.bar-fill}`) — 36px-tall track in pale cobalt (`#e4e7fd`) with a solid cobalt fill whose width carries the data. 6px rounded corners on both.

**Split highlight block** (`{components.split-highlight-block}`) — A pale cobalt (`#e4e7fd`) block with a 4px cobalt left rule and a cite line below. Used for inline pull-quotes inside split-column layouts.

**Cover decoration** (`{components.cover-decoration}`) — A class on the cover's `<section>` that draws a diagonal pale cobalt panel filling the right ~35% of the slide. Reads as a printed accent without enclosing the layout.

**Cover dots** (`{components.cover-dots}`) — A 3×3 grid of cobalt dots (3px radius, 18px apart), 25% opacity, positioned absolutely. Decorative atmosphere on open-space surfaces.

**Closing circles** (`{components.closing-circles}`) — Two concentric circles centred on the slide (500px outer, 360px inner) with 1px cobalt-at-20% borders. Atmospheric decoration on closing-class surfaces.

**Metric change chip** (`.up` / `.down`) — Inline directional indicator: a small arrow glyph + percentage value in `{colors.positive}` or `{colors.negative}`. No fill, no border — pure inline text color.

## Do's and Don'ts

### Do

- Apply `{colors.bg}` (cream) as the universal canvas. Every surface starts on warm cream, never pure white.
- Use `{colors.primary}` cobalt as the only accent color across the entire deck — for eyebrows, metrics, CTAs, chart fills, and step circles.
- Set headlines (h1, h2, h3) in `{colors.text}` (`#111111`) near-black with -0.02em tracking. Cobalt headlines are forbidden; cobalt is for accent moments only.
- Set every eyebrow in cobalt Space Grotesk weight 600 with uppercase + 0.08em tracking. The eyebrow is the universal section opener.
- Use `.card` (opaque pale cobalt fill + cobalt-at-20% 1.5px border + 14px radius) as the universal content card pattern.
- Pair every slide-header with an eyebrow on the left and a `{components.tag-pill}` on the right. The rhythm is the system's structural identity.
- Set body in Inter weight 400 at `--size-body` (30px) in `{colors.text-muted}` (`#6b6b6b`) with line-height 1.6. The muted gray body is what makes the system feel premium.
- Render every numerical callout (metric, stat, bar percentage, agenda number) in Space Grotesk weight 600-700 in cobalt. The cobalt numerical accent is the system's data voice.
- Use full 100px border-radius on all chrome (tag pills, CTAs). The pill shape is the system's chrome signature.
- Use directional change chips (`.up` / `.down`) inline with no fill — green for positive, red for negative, both subdued.

### Don't

- Don't introduce a second accent color. Cobalt is the only accent — orange, teal, purple, or any additional brand color breaks the single-accent discipline.
- Don't set headlines in cobalt. Headlines are near-black; cobalt is reserved for eyebrows, metrics, CTAs, and chart fills.
- Don't use drop shadows on cards or content. The system has zero box-shadows.
- Don't use square corners anywhere. The system is built around soft rounded corners — square corners immediately read as a different aesthetic.
- Don't use opaque cobalt borders on cards. Borders are always cobalt-at-20% (`{colors.border}`). Full-opacity borders break the quiet, lifted feel.
- Don't substitute fonts. Space Grotesk + Inter is the pairing. Substituting Arial, Helvetica, Roboto, or Open Sans collapses the typographic identity.
- Don't crowd the canvas with bordered hard-edged elements. The system depends on soft tints and gentle borders; adding heavy outlines makes it feel like a different system.
- Don't omit the slide-header (eyebrow + tag pill) on a content slide. The header is the editorial rhythm.
- Don't use uppercase body text. Uppercase is reserved for eyebrows and the cite line under highlight blocks.
- Don't use directional chips for non-directional emphasis. The green/red change chips are reserved for actual positive/negative comparisons (e.g., "+11 pts vs. prior quarter"). They are not general accent colors.

## Responsive Behavior

The deck stage scales, navigates and prints the slides; draw none of this. Borders (1px, 1.5px, 2px), radii (12-14px) and the pill radius (100px) are stage pixels and scale with the stage as a whole.

## CJK & International Content

When using this template for Chinese (or other CJK) content, swap the Latin typeface stack for an equivalent Chinese pairing and apply universal CJK adjustments. All recommended Chinese fonts load via CDN — no install required.

### Recommended Chinese Pairing

| Role | Latin (default) | Chinese counterpart |
|---|---|---|
| h1 / h2 / h3 / h4-eyebrow / metric numerals / chart percentages | Space Grotesk 500–700 (negative tracking, uppercase on h4) | 思源黑体 Noto Sans SC 700 (0 tracking, no transform) |
| Body / metric description / list body | Inter 400 | 思源黑体 Noto Sans SC 400 |
| Mono / counter / tag pill / cite | Space Grotesk 500–600 (often uppercase) | 思源黑体 Noto Sans SC 500 (no transform) |

### Mixed-Content Strategy

**Strategy A** — single CJK family per role with Latin glyph coverage built in. Use 思源黑体 Noto Sans SC for every role: the Space Grotesk roles (display, eyebrow, numerical, chrome) at weights 500–700 and the Inter body role at 400. It ships Latin glyphs that read cleanly alongside Chinese characters. One sans family keeps the system clean and modern in Chinese, as Inter keeps it in Latin; a serif body (思源宋体) would turn it into an editorial, policy-paper register it is not.

### Loading

The font links of this system. Copy them into the deck's `<head>` unchanged
(`shared/html-template.md`); the renderer caches and inlines them. They load every Latin and
Simplified Chinese family the Theme CSS names.

```html
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link href="https://fonts.googleapis.com/css2?family=Noto+Sans+SC:wght@400;500;600;700&family=Space+Grotesk:wght@300;400;500;600;700&family=Inter:wght@300;400;500;600;700&display=swap" rel="stylesheet">
```

### Universal CJK Adjustments

- **Line-height**: increase by ~15–25% from the Latin spec. Body 1.75–1.85 (up from 1.6), display 1.2–1.3 (up from 1.1). CJK characters are visually full and crowd vertically more than Latin.
- **Letter-spacing**: set to 0 on every CJK run. The template's −0.02em negative tracking on h1–h3 overlaps CJK strokes; the +0.08em positive tracking on h4 eyebrows reads as gappy on square glyphs.
- **Text transform**: don't apply `uppercase` to Chinese text — CJK has no case. The h4-eyebrow and cite tokens use `text-transform: uppercase` in the Latin original; remove it for CJK runs.
- **Punctuation**: use full-width Chinese punctuation （，。：；！？「」（））.
- **No period on display headlines**: Chinese typography convention omits trailing 。 on display-scale headlines.
- **Space between CJK and Latin (盘古之白)**: insert an ASCII space between every Chinese character and adjacent Latin character or digit. Write `2024 Q3 业绩复盘` not `2024Q3业绩复盘`.
- **One font per sentence**: 思源黑体 covers both CJK and Latin glyphs — let one face handle each sentence. Don't let the browser fall back to Space Grotesk or Inter for ASCII characters mid-sentence.

### Aesthetic Notes for This System

The system's identity rests on **restraint with one strong commitment** — cream ground, cobalt accent, soft tinted cards, no shadows. None of that depends on Latin typography; it transfers cleanly to Chinese. The h4-eyebrow loses its "uppercase + 0.08em tracked + cobalt" character in CJK because both uppercase and wide tracking drop. Compensate by **always pairing the eyebrow with the cobalt accent-line component above the headline** — the 60×4 cobalt rule does the chrome-recognition work that the tracked-uppercase did in Latin. Keep the eyebrow's cobalt color and weight-600 contrast against the muted-gray body.

The cobalt color discipline (`#1e2bfa` as the only accent, full-opacity on numerals and CTAs, 20% opacity on borders, opaque pale cobalt tints on card fills) is the system's actual identity and transfers entirely to a CJK build. Numerical callouts remain Latin Arabic digits in Chinese consulting decks by convention (业绩 $24.3M, 同比 +18%), so the cobalt Space Grotesk → 思源黑体 swap mostly affects labels and headlines, not the headline-grabbing numerical figures. Keep numerals in 思源黑体 weight 700 for the digit rendering.

### Known CJK Gap

- **No CDN Chinese face matches Space Grotesk's "trustworthy consulting" register exactly.** 思源黑体 reads as more institutional and slightly less contemporary than Space Grotesk. The template will feel slightly more "official report" and slightly less "AI startup" than its Latin original. This is generally desirable for executive-briefing contexts in Chinese.
- **The h4-eyebrow signal weakens.** The "uppercase Space Grotesk 600 in cobalt with 0.08em tracking" combination is the system's most recognizable small chrome and loses both the uppercase and tracking signals in CJK. Adding the `{components.accent-line}` above or below the eyebrow is the recommended compensation; without it, eyebrows can blend into body weight contrast.
- **The body stays a sans.** Inter body reads as neutral-modern, and 思源黑体 Noto Sans SC 400 keeps that in Chinese. Don't swap the body to 思源宋体: a serif body reads as editorial-serious ("policy paper"), which is another register than this system's clean professional one.

## Iteration Guide

1. Any new slide starts on `{colors.bg}` cream ground. Don't switch the background per slide; the constant ground is the system's identity.
2. Any new content slide carries a `.slide-header` at the top: `.eyebrow` (cobalt, uppercase, 0.08em) on the left + tag-pill on the right.
3. Any new headline uses Space Grotesk weight 600-700 in `{colors.text}` near-black with -0.02em tracking. Reach for h2 (`--size-title`, 72px) for primary moments.
4. Any new card uses the tinted pattern: `.card` (`{colors.card-bg}`, opaque pale cobalt) + 1.5px `{colors.border}` (cobalt at 20%) + 14px radius, or its compact `{components.card-tinted-sm}`. Never use saturated color fills or opaque borders.
5. Any new numerical callout (metric value, stat number, agenda number, bar percentage, step circle) is Space Grotesk weight 600-700 in `{colors.primary}` cobalt. Numbers are the accent moment.
6. Any new accent line, divider, or directional rule uses cobalt — solid for the primary rule, soft-cobalt (20% opacity) for borders.
7. Any new CTA uses the `{components.cta-button}` pattern: solid cobalt pill with cream text, 100px radius, no other CTA shape exists.
8. Any new chart bar uses `{components.bar-fill}` (solid cobalt) on `{components.bar-track}` (pale cobalt, `#e4e7fd`) with 6px radius.
9. Any new step or sequential indicator uses the `{components.step-circle}` with diminishing opacity for future steps (1.0 → 0.85 → 0.7 → 0.55).
10. If a surface feels too sparse, add information (more stats, more detail cards) — don't add a second accent color or a heavier border to fill space. The system reads as elegant when populated with substance, not noise.

## Known Gaps

- **Space Grotesk and Inter are loaded from Google Fonts** via a preconnect + `<link>`. There are no system fallbacks beyond `sans-serif` — in environments where Google Fonts fail, the system collapses to system defaults and loses its character.
- **The directional change colors (`{colors.positive}` and `{colors.negative}`) are inline-only.** There is no token-level support for status fills, success/error badges, or alerts beyond these two inline text colors.
- **The single-accent discipline limits categorical color encoding.** Multi-series charts must distinguish through positioning or labeling — there is no design-system answer for "show 4 categorical series in different colors". This is intentional but limits chart expressiveness.
- **The system loads Inter weights 300-600** but uses only weight 400 in practice. Lighter or heavier Inter weights are not part of the visual vocabulary; loading them is technically wasteful.
- **The metric-change indicator uses HTML entities (`&uarr;`, `&darr;`)** for arrow glyphs. These render correctly in most browsers but may render as small/inconsistent glyphs depending on the system font; replacing with SVG or Unicode characters would standardize rendering.
- **The closing circles are centred on the slide at fixed 500px / 360px sizes.** Keep the closing title short enough to sit inside or across them cleanly.
