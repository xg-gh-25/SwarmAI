# Frontend Design

Create production-ready frontend interfaces: the right idea and structure first, then a style
that serves them. By default the output is one self-contained HTML file that works in a browser.

## Pinned upstream guidance

This file was modified to incorporate the design discipline from Anthropic's
`frontend-design` Skill at commit `dbd4588f9e1033efb41dad4bef2f7947c8993d44`
(Apache-2.0). The verbatim source, license and modification record ship under
`backend/apps/frontend-design/package/`.

Before implementation, ground the visual direction in the subject, audience and
primary job. Make deliberate choices about typography, color, motion and spatial
composition instead of reusing a generic aesthetic. When a repository already has
a design system, its tokens, components, accessibility rules and visual guards are
authoritative over this general guidance.

## Modern web guidance

Model training data is full of legacy web code, so a guess at "how to build a modal /
form / table / scroll effect" often lands on an outdated pattern. This skill carries
the guides of Google Chrome's [Modern Web Guidance](https://github.com/GoogleChrome/modern-web-guidance)
(maintained with the Edge, Firefox and MDN teams; Apache-2.0), pinned and offline in
`data/modern-web-guidance/` (source, commit and changes: its `ADAPTATION.md`).

Before you write the HTML, CSS or client-side JS for a UI pattern or platform
capability, search the guides, then read the ones that match:

```bash
"$SWARM_BACKEND_BIN" py scripts/web_guidance.py search "light dismiss dialog"
"$SWARM_BACKEND_BIN" py scripts/web_guidance.py retrieve light-dismiss-a-dialog,dialog
"$SWARM_BACKEND_BIN" py scripts/web_guidance.py list
```

- **Query:** 2-5 English words naming one capability or UI primitive (`responsive data
  table`, `dark mode toggle`, `validate input after interaction`). No framework or
  product names. Split a page with several patterns into one search each. If the
  results do not fit, rephrase once with the HTML/CSS noun (`dialog`, `popover`,
  `select`); a topic the guides do not cover is built without them.
- **Read:** retrieve the matching use-case guides and the broad guide of their area
  (`html`, `css`, `forms`, `accessibility`, `performance`, `security`) when one applies.
  A guide that names another (`web_guidance.py retrieve "<id>"`) means this script.
- **Apply:** a guide's pattern replaces the generic advice in this file. Features that
  are Baseline widely available need no fallback; for any other feature follow the
  guide's fallback, unless the user or the repository states its own browser policy.
  The guides are vanilla HTML/CSS/JS: in a framework keep the modern feature and adapt
  the wiring. A repository's own design system stays authoritative over them.
- **Disclose:** when a guide shaped the code, say which (`<id>`) and the pitfall it
  avoided, in one line each, when you deliver.

## Design judgment

`data/design-judgment.md` is the one home of the design rules. Read it before you lay out
anything: the three kinds of page (persuade, operate, read), the four lines before the style,
the swap test for a persuade page, the checks before you show it, how to measure text and
SVGs, and the looks a model falls into by itself. For a named surface (chat, canvas, command
palette, app frame, knowledge view, agent panel, whiteboard) its § 7 names the section of
`data/design-surfaces.md` to read.

## Workflow

### Step 1: The four lines

A change to a page that exists starts from that page and keeps its elements (check 7 d); a
small edit writes nothing. Both go to Step 3.

For a new work or a whole redo, write the four lines of `data/design-judgment.md` § 2: who it
is for and what they come for, what they see first, the idea in one sentence, how the
information is organised. Say which kind of page it is. When you offer several directions,
each has its own way of organising the information.

Then settle what the request leaves open, and say what you assumed:

| Dimension | Question | Default |
|-----------|----------|---------|
| **Page for** | Who comes to it, and which two to four questions do they come to answer? (In a task sent to a Hive: `--page-for`) | Ask, or say what you assumed |
| **Content** | What real content is there? | Infer from the purpose; never lorem ipsum |
| **Interactions** | Any animations, forms, dynamic behavior? | Only what the page needs |
| **Responsive** | Mobile-first? Desktop-only? Both? | Both |
| **Tech constraints** | Single HTML? React? Tailwind? | Single HTML + inline CSS/JS |

### Step 2: Style, from the idea

A repository's own design system or the brand the person gave decides; use its tokens and
components. Where neither does, choose from the idea and the subject, and write down:

- **Type:** one family or two that are clearly different, and the scale h1 > h2 > h3 > body >
  caption. Google Fonts CDN or a system stack.
- **Colour roles:** primary, secondary, accent, background, surface, text, muted.
- **Layout:** the grid the information asks for, the breakpoints (mobile 375px, tablet 768px,
  desktop 1200px), and what the eye hits first.

Then read `data/design-judgment.md` § 6 against the plan: a choice the brief does not explain is
a default, not a choice.

### Step 3: Build

**Single-file approach** (default for prototypes):
- One `index.html` with `<style>` and `<script>` blocks
- Use CDN links for fonts, icons, and lightweight libraries
- Tailwind via CDN play script is acceptable for rapid prototyping

**Multi-file approach** (for production handoff):
- `index.html` -- structure
- `styles.css` -- all styles
- `script.js` -- interactions
- `assets/` -- images, icons

**Code quality rules:**
- Semantic HTML5 (`<header>`, `<main>`, `<section>`, `<article>`, `<footer>`)
- CSS custom properties for the color system and spacing scale
- Smooth animations with `prefers-reduced-motion` respect
- No inline styles in multi-file mode
- Comment sections that aren't self-explanatory

### Step 4: Interactive Elements

When the design includes interactivity, read the guides first (section "Modern web
guidance"); these are the usual starting points:

| Element | Guides to retrieve |
|---------|-------------------|
| Scroll effects (reveal on scroll, progress, parallax) | `scroll-entry-exit-effects`, `scroll-progress-indicator`, `parallax-scroll-effects` |
| Page and state transitions | `same-document-transitions`, `cross-document-transitions`, `animate-element-entry-exit` |
| Dark/light toggle | `dark-mode`, `dark-mode-toggle` |
| Form validation | `validate-input-after-interaction`, `accessible-error-announcement`, `forms` |
| Navigation | `navbar`, `navigation-drawer`, `scrollspy` |
| Modals and popovers | `dialog`, `light-dismiss-a-dialog`, `declarative-dialog-popover-control` |
| Data tables | `responsive-table`, `sortable-table` |

Keep JavaScript minimal. CSS-first for all animations and transitions.

### Step 5: Responsive & Accessibility

**Responsive checklist:**
- [ ] Readable at 375px width (mobile)
- [ ] Touch targets >= 44px
- [ ] No horizontal scroll at any breakpoint
- [ ] Images are responsive (`max-width: 100%`)
- [ ] Font sizes scale appropriately

**Accessibility baseline:**
- [ ] All images have `alt` text
- [ ] Color contrast ratio >= 4.5:1 for text
- [ ] Keyboard navigation works (tab order, focus styles)
- [ ] `aria-label` on interactive elements without visible text
- [ ] `<html lang="...">` set correctly

### Step 6: Check, have it looked at, deliver

- [ ] The checks of `data/design-judgment.md` § 4, on screenshots; on a persuade page also the swap test (§ 3)
- [ ] Test in browser (open file or `"$SWARM_BACKEND_BIN" py -m http.server`), also at mobile width
- [ ] Verify all links and interactions work
- [ ] Optimize any large images
- [ ] Remove placeholder/lorem ipsum content
- [ ] Give the screenshots of a new or redone page to the `ux` expert; for a **persuade** page also
      to `content-visual`, saying it is one (both through `s_expert-review`). Fix each finding or
      answer it in one line, then deliver

---

## Platform-Specific Templates

### WeChat Article HTML
- Max width: 600px, centered
- Inline all CSS (WeChat strips `<style>` tags)
- No JavaScript
- Images: hosted externally, `<img>` with explicit width
- Font: system default, don't use web fonts

### Email Template
- Table-based layout for compatibility
- Inline CSS only
- Max width: 600px
- Test with Litmus/Email on Acid patterns

---

## Troubleshooting

| Problem | Solution |
|---------|----------|
| Design looks generic | Go back to Step 1: change the idea and how the information is organised, not the colours |
| Too much JavaScript | Refactor to CSS transitions/animations first |
| Mobile layout broken | Start mobile-first, add desktop overrides |
| Fonts not loading | Check CDN URL, add `font-display: swap` |
| A negative `clamp()` has no effect | `-clamp(…)` is dropped without an error; write `calc(-1 * clamp(…))` |
| Performance issues | Lazy-load images, minimize DOM nodes, use CSS `contain` |
| User wants React/Vue | Scaffold with Vite: `npm create vite@latest` |

