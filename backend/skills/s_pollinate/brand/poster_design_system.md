# Poster Design System — Long-Form Social Cards

## Design Directions (Choose ONE Per Poster)

Every poster MUST map to exactly ONE named direction. Never mix directions.

| ID | Name | Mood | Use When |
|----|------|------|----------|
| **D1** | Obsidian (黑曜石) | 专业冷峻 | Technical, architecture, code, data |
| **D2** | Paper (纸质) | Apple 极简 | Business insight, methodology, few high-impact points |
| **D3** | Ink (水墨) | 东方意境 | Philosophy, personal values, quotes, ceremony |
| **D4** | Neon (霓虹) | 赛博朋克 | AI/frontier, provocative opinions, tech manifestos |
| **D5** | Morandi (莫兰迪) | 柔和叙事 | Narrative, stories, human interest, warmth |

**Token files:** Each direction has a complete token set in `brand/directions/d{N}-{name}.yaml`

**How to select:**
1. User override wins ("用 Neon 风格" → D4)
2. Content-type heuristic (see each file's `content_triggers`)
3. Default: D1 (Obsidian) if unclear

**Output rule: ALWAYS produce 2 variants, with two different ideas and structures** (`kinds/poster.md` § Two variants). Each idea takes the direction that suits it. Example: a piece on slow work → one sentence that fills the page in D3 (Ink), and one day told hour by hour in D5 (Morandi).

**How to apply:** Load the direction's `css_snippet` into the poster's `:root` block. ALL colors/fonts reference semantic tokens (`var(--accent)`, `var(--text-primary)`, etc.). Never hardcode hex values in poster HTML.

---

## Typography Scale (Chinese + English Mixed)

Based on heti CLReq + tailwindcss-typography. **All sizes computed for 1080px canvas width.** The hero and body size of a platform are set in `references/platform-adaptive.md`; that table decides.

| Role | Size | Line-height | Weight | Font | Letter-spacing |
|------|------|-------------|--------|------|---------------|
| Hero headline | the platform table (48-72px) | 1.3 | 600-700 | PingFang SC | 0 |
| Section headline | 40-44px | 1.35 | 600 | PingFang SC | 0 |
| Body (Chinese) | the platform table, 24px or more | 2.0-2.2 | 300 | PingFang SC | 0.02em |
| Body (English) | the platform table, 24px or more | 1.8 | 300 | Inter | 0 |
| Highlight text | 24px | 2.0 | 400 | PingFang SC | 0 |
| Eyebrow / label | 18-20px | 1.4 | 500-600 | SF Mono / Inter | 3-4px |
| Caption / URL / watermark | 18-20px | 1.4 | 400 | SF Mono | 0.3px |
| Tagline (EN) | 24px | 1.4 | 500-600 | Inter | 0.5px |

**Rules:**
- Smallest size: 18px for an eyebrow, label, caption, link or watermark, 24px for everything else (on a 1080px short side). `cut` fails anything below. Mark the small ones with `data-role="label"` or `data-role="caption"`; unmarked text may be judged as body text
- Chinese body line-height: **2.0 minimum** (heti recommendation for readability)
- Max reading width: 700px, at every body size — never stretch text full-width
- Paragraph indent: 0 (modern style, use spacing instead)
- Auto-spacing between CJK/Latin (pangu.js principle): add 0.25em conceptual gap

### CJK-First Font Stack (Mandatory)

```css
/* Chinese body (default for all directions) */
--font-body-cjk: "Noto Sans SC", "Source Han Sans SC", "PingFang SC",
                 "Hiragino Sans GB", "Microsoft YaHei", sans-serif;

/* Chinese display (headlines — override per direction) */
--font-display-cjk: "PingFang SC", "Noto Sans SC", "Source Han Sans SC", sans-serif;

/* Chinese serif (D3 Ink direction only) */
--font-serif-cjk: "STSongti-SC", "Noto Serif SC", "Source Han Serif SC",
                  "SimSun", serif;

/* English display */
--font-display-en: "Inter", "Manrope", "SF Pro Display", system-ui, sans-serif;

/* English serif (D3 Ink direction only) */
--font-serif-en: "Playfair Display", "Source Serif 4", "Georgia", serif;

/* Code (all directions) */
--font-code: "SF Mono", "JetBrains Mono", "Fira Code", "Cascadia Code", monospace;
```

### CJK Typography Rules (from Heti 赫蹏 CLReq)

1. **CJK-Latin spacing:** Add ~0.25em between Chinese and English/numbers (CSS `word-spacing` or post-processing)
2. **Punctuation compression:** `font-feature-settings: "halt" 1` — CJK punctuation occupies half-width
3. **Chinese paragraph justify:** on a left-aligned poster, `text-align: justify; text-justify: inter-ideograph` for body blocks
4. **Reading width limit:** `max-width: 700px` — mandatory, no exceptions
5. **Line-height rules:** CJK body ≥ 2.0, Latin body ≥ 1.75, Headlines = 1.3

## Vertical Rhythm

**Base unit: 24px** (derived from 16px × 1.5, per heti standard block unit)

| Spacing | Multiplier | px | Use |
|---------|-----------|-----|-----|
| xs | 0.5× | 12px | Tight internal (label → heading) |
| sm | 1× | 24px | Paragraph bottom, tight card padding |
| md | 2× | 48px | Between heading and body, card internal |
| lg | 3× | 72px | Section padding (internal) |
| xl | 4× | 96px | Section padding (generous) |
| 2xl | 5× | 120px | Section breaks / hero spacing |

**Critical rule: ALL internal vertical spacing (section padding, heading gaps, card internals) must be multiples of 24px.** Edge padding and platform-specific overrides (per `references/platform-adaptive.md`) may use non-24px values for platform-safe-area compliance. Mixed INTERNAL spacing (48px here, 56px there) = visual chaos.

## Section Spacing (Tight — Mobile First)

> **Design for phone scroll.** A poster is viewed at 375px width. If the gap between sections fills the entire phone screen, the user thinks the content ended. Keep sections visually connected.

| Element | Top padding | Bottom padding | Derived from | Note |
|---------|-------------|----------------|-------------|------|
| Hero header | 72px | 48px | 3× / 2× | First section has extra top breathing room |
| Card section | 24px | 48px | 1× / 2× | Standard — keeps sections flowing |
| Between sections | 0px | 0px | — | **NO extra divider space** — section padding IS the gap (48px + 24px = 72px) |
| Footer | 24px | 48px | 1× / 2× | Same rhythm as content sections |
| Card internal (heading → body) | 24px | 0 | 1× | Tight internal coupling |
| Eyebrow → heading | 12px | 0 | 0.5× | Near-attached |

**Critical rule: total visible gap between two content blocks ≤ 72px** (a story or a long image: up to the section spacing of its row in `references/platform-adaptive.md`). Anything larger = user loses scroll context on mobile. If you need visual separation, use background color changes or subtle borders — not whitespace.

**Deleted pattern:** Explicit divider elements (vertical lines, dots) between sections are REMOVED in v2. They waste vertical space. Section transitions use **color contrast** instead:
- Dark section → Light card = clear boundary without spacer
- Same-bg sections → 1px border-top or subtle bg-surface strip (24px height max)

## Alignment System

**One alignment per poster, chosen for its content.** A statement, a quote or a few words: centred. Steps, lists, a story or text to read: left. Every headline, body text and pullquote of the poster uses it; changing it from section to section looks broken on a narrow screen. What may differ on purpose: a code block or a bullet list (left) on a centred poster, and the signature on any poster (the footer block centred, the watermark at the bottom right).

On a centred poster each container sits in the middle of the canvas (`margin: 0 auto`). A left-aligned poster has one column in the middle of the canvas and every block starts at its left edge; the text fills the column, so no empty strip is left at the right on a phone.

| Element | Max-width |
|---------|-----------|
| Card container | 100% of poster width |
| Headline | 800px |
| Body text, highlight, pullquote, lists | 700px |
| Tech grid, footer | 920px (full - 80px×2) |

## Semantic Token System (Direction-Driven)

All posters use **semantic token names** (not hardcoded colors). The active direction populates the values.

| Token | Purpose | Example (D1 Obsidian) |
|-------|---------|----------------------|
| `--bg-deep` | Canvas/page background | #0A0A0B |
| `--bg-elevated` | Card/container surface | #111113 |
| `--bg-surface` | Subtle surface tint | rgba(255,255,255,0.03) |
| `--border` | Dividers, card borders | rgba(255,255,255,0.06) |
| `--accent` | Primary highlight, tags, CTAs | #D4A853 |
| `--accent-dim` | Accent at low opacity (backgrounds) | rgba(212,168,83,0.15) |
| `--accent-glow` | Glow/shadow using accent color | rgba(212,168,83,0.06) |
| `--text-primary` | Headlines, emphasis | #FFFFFF |
| `--text-secondary` | Body text | rgba(255,255,255,0.7) |
| `--text-muted` | Captions, metadata | rgba(255,255,255,0.4) |

**Rule:** NEVER use raw hex values in poster HTML. Always reference `var(--token-name)`. This ensures direction switching is zero-cost (change the `:root` block, everything follows).

## Visual Rhythm (Card Variety)

For a 6-section poster, alternate card treatments to prevent monotony. Each direction defines its own card styles (see direction YAML files), but the PATTERN of alternation is universal:

| Position | Card Style | Visual Element | Purpose |
|----------|-----------|----------------|---------|
| 1 | Full dramatic | Large statement on a glow or tinted surface | Strong opening |
| 2 | Visual accent | Abstract geometric or texture | Visual break |
| 3 | Contained card | Border + radius + subtle bg | Tactile variety |
| 4 | Manifesto | Minimal, text-only | Breathing room |
| 5 | Pullquote | Accent-tinted quote block | Emphasis shift |
| 6 | Finale | Elevated bg + decorative accent | Strong close |

**Never use the same card style twice consecutively.** Alternation creates page-turn energy.

**No coloured bar down the left edge of a card or a quote**, in any direction. Set it apart with a tinted surface (`--accent-dim`), a thin line on top, or size.

---

## Default Branding (Posters)

> Every poster carries the **user's own signature** — whatever their brand file sets.
> Read it first: `"$SWARM_BACKEND_BIN" py scripts/brand_config.py --signature`
> (shipped neutral defaults in `brand/identity.yaml`, the user's
> `~/.swarm-ai/pollinate-brand.yaml` on top). Every element is optional: draw the ones
> that are set, leave out the ones that are `null`. Never invent a brand, a link or a QR
> code the user did not configure.

### Watermark (when `signature.watermark` is set)

```html
<!-- Always at the bottom-right of the last section -->
<div style="padding: 24px 60px 72px; text-align: right;">
  <span data-role="caption" style="
    font-size: 18px;
    font-weight: 500;
    color: var(--text-muted);
    font-family: 'Manrope', 'Inter', sans-serif;
    letter-spacing: 0.5px;
    opacity: 0.6;
  ">{signature.watermark}</span>
</div>
```

| Property | Value | Rule |
|----------|-------|------|
| Position | Bottom-right, below last section | Never overlay content |
| Font | Manrope / Inter, 18px, weight 500 | Matches en-display |
| Color | `var(--text-muted)` at 60% opacity | Visible but unobtrusive |
| Text | `signature.watermark`, verbatim | Never reword |
| Exceptions | `branding: none` in user request | Only if user explicitly opts out |

### Link + QR Code (when `signature.link` / `signature.qr` are set)

| Property | Value | Rule |
|----------|-------|------|
| Link text | `signature.link_text`, monospace, 18px, `--text-muted` | Under the QR, or alone if no QR |
| QR image | `signature.qr.dark_on_light` (D2, D3, D5) / `signature.qr.light_on_dark` (D1, D4) | Copy the file next to the HTML and reference it by its file name |
| Size | 120px × 120px | Never larger |
| Position | Centered in footer, above the link text | Part of CTA section |
| Border-radius | 16px container | Soft corners |

Only one QR variant configured → use it on every direction. No QR configured → link text
only. The user makes their QR images (any QR tool); Pollinate does not generate them.

### Footer Section Template (when `signature.footer` or the link is set)

Every poster with ≥ 4 sections includes a footer section. Omit each line whose value is unset:

```html
<section class="footer-section" style="padding: 24px 80px 48px; text-align: center;">
  <!-- Brand mark: signature.footer.mark -->
  <div style="font-size: 48px; margin-bottom: 24px;">{footer.mark}</div>
  <!-- signature.footer.name -->
  <div style="font-size: 40px; font-weight: 600; margin-bottom: 12px; color: var(--text-primary);">{footer.name}</div>
  <!-- signature.footer.tagline -->
  <div style="font-size: 24px; font-weight: 500; color: var(--accent); margin-bottom: 48px; font-family: 'Manrope', 'Inter', sans-serif;">
    {footer.tagline}
  </div>

  <!-- QR code: file name of signature.qr.<variant> -->
  <img src="{qr file name}"
       width="120" height="120"
       style="border-radius: 16px; margin: 24px auto; display: block;" />

  <!-- signature.link_text -->
  <p data-role="caption" style="font-size: 18px; color: var(--text-muted); font-family: 'SF Mono', monospace; letter-spacing: 0.5px;">
    {signature.link_text}
  </p>
</section>
```

### Opt-Out Rules

| User says | Behavior |
|-----------|----------|
| (nothing) | Full branding: watermark + QR + footer |
| "不要水印" / "no watermark" | Remove watermark only, keep footer + QR |
| "不要 QR" | Remove QR, keep watermark + brand footer |
| "不要品牌" / "branding: none" | Remove ALL branding (rare — only for client deliverables) |
| "只要水印" | Watermark only, no footer section |

---

## Limits

Only what can be measured or what breaks the poster on a phone. What makes a design look generic is not listed here: it is in the design canon (`../s_frontend-design/data/design-judgment.md` § 6), as defaults to notice.

- **Too small:** text under 24px, or a label, caption, link or watermark under 18px (`cut` measures it)
- **Too wide:** text without a max-width, or a card less than 48px from the poster's edge
- **Too tight:** Chinese body line-height under 2.0
- **Broken Chinese:** letter-spacing over 0.02em on Chinese text, or Chinese set in a Latin-only headline font
- **Looks finished too early:** a gap between two blocks over the limit of § Section Spacing
- **Too much:** more than 6 sections, or more than 3 key points in one
- **Unreadable:** text on a gradient, a glow or a texture where its contrast falls under 4.5:1; put a surface under it
- **Broken system:** a raw colour value in the body, tokens of two directions in one poster, more than 3 font families
