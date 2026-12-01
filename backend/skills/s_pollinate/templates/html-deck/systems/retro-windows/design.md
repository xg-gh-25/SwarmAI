---
version: alpha
name: Retro Windows
register: playful
description: A Windows 95 / 98 desktop-OS aesthetic rendered as a presentation system. Every slide is a window — beveled chrome, navy gradient title bar, MS Sans Serif body type, with chart areas, group boxes, and panels arranged as if they were software UI from 1995. The palette is the original Win9x system colors (gray button-face, navy title bars, white sunken inputs) with retro accent hues (DOS green, brick red, mustard yellow, teal cyan) reserved for status text and chart data. Pixel-font (Press Start 2P) and terminal-font (VT323) appear sparingly for nostalgic punctuation. The effect is half playful nostalgia, half functional dashboard — a deck that reads as a software product running on a CRT monitor.

colors:
  bg-gray: "#c0c0c0"
  bg-light: "#d4d0c8"
  bg-dark: "#808080"
  white: "#ffffff"
  black: "#000000"
  text-dark: "#222222"
  blue-navy: "#000080"
  blue-bright: "#0000a0"
  blue-light: "#1084d0"
  green-retro: "#008000"
  red-retro: "#800000"
  yellow-retro: "#808000"
  cyan-retro: "#008080"
  text-gray: "#555555"

color-aliases:
  btn-face: bg-light
  btn-highlight: white
  btn-shadow: "#404040"
  btn-dark-shadow: black

typography:
  body:
    fontFamily: "MS Sans Serif, Segoe UI, Tahoma, Geneva, Verdana, sans-serif"
    fontWeight: 400
    lineHeight: 1.5
  text-xl:
    fontFamily: "MS Sans Serif, Segoe UI, Tahoma, Geneva, Verdana, sans-serif"
    fontWeight: 700
    lineHeight: 1.2
  text-lg:
    fontFamily: "MS Sans Serif, Segoe UI, Tahoma, Geneva, Verdana, sans-serif"
    fontWeight: 700
    lineHeight: 1.3
  text-md:
    fontFamily: "MS Sans Serif, Segoe UI, Tahoma, Geneva, Verdana, sans-serif"
    fontWeight: 400
    lineHeight: 1.6
  text-sm:
    fontFamily: "MS Sans Serif, Segoe UI, Tahoma, Geneva, Verdana, sans-serif"
    fontWeight: 400
    lineHeight: 1.5
  text-xs:
    fontFamily: "MS Sans Serif, Segoe UI, Tahoma, Geneva, Verdana, sans-serif"
    fontWeight: 400
    lineHeight: 1.4
  metric-xl:
    fontFamily: "MS Sans Serif, Segoe UI, Tahoma, Geneva, Verdana, sans-serif"
    fontWeight: 700
    lineHeight: 1.1
  title-bar:
    fontFamily: "MS Sans Serif, Segoe UI, Tahoma, Geneva, Verdana, sans-serif"
    fontWeight: 700
    lineHeight: 1.0
    letterSpacing: 0.04em
  group-box-title:
    fontFamily: "MS Sans Serif, Segoe UI, Tahoma, Geneva, Verdana, sans-serif"
    fontWeight: 700
    lineHeight: 1.0
  pixel-display:
    fontFamily: "'Press Start 2P', cursive"
    fontWeight: 400
    lineHeight: 1.8
  terminal:
    fontFamily: "'VT323', monospace"
    fontWeight: 400
    lineHeight: 1.2

spacing:
  slide-pad: "96px 120px"
  win-body-pad: "27px 32px 32px 32px"
  panel-pad: 21px
  group-box-pad: "27px 24px 21px 24px"
  panel-sunken-pad: 16px
  gap-1: 8px
  gap-2: 12px
  gap-3: 21px
  gap-4: 32px


components:
  crt-overlay:
    backgroundImage: "repeating-linear-gradient(0deg, rgba(0,0,0,0.03) 0px, rgba(0,0,0,0.03) 1px, transparent 1px, transparent 4px)"
    zIndex: 10
    description: "Scanline overlay at 3% black opacity over the whole slide, set by class=\"crt-overlay\" on the <section>. Imitates the horizontal phosphor lines of a CRT monitor. Pointer-events disabled."
  win-window:
    background: "{colors.bg-light}"
    border: "3px solid {colors.white} (top/left) + 3px solid {colors.black} (right/bottom)"
    boxShadow: "inset 2px 2px 0 {colors.white}, inset -2px -2px 0 #404040"
    description: "The signature framing element. Every slide is one (or more) win-window. The asymmetric border + double inset shadow creates the Win9x beveled raised effect — top-left highlighted, bottom-right shadowed."
  win-titlebar:
    background: "linear-gradient(90deg, {colors.blue-navy} 0%, {colors.blue-bright} 100%)"
    color: "{colors.white}"
    padding: "8px 14px"
    fontWeight: 700
    description: "Navy-blue gradient bar at the top of every window. Contains a left lockup (icon + filename in caps) and a right cluster of three minimize/maximize/close buttons (_, [], X)."
  win-titlebar-inactive:
    background: "linear-gradient(90deg, #808080 0%, #c0c0c0 100%)"
    description: "Grayed-out title bar variant for inactive/secondary windows (used when a slide contains multiple windows side by side). Written with win-titlebar: class=\"win-titlebar win-titlebar-inactive\"."
  win-btn:
    width: 36px
    height: 32px
    background: "{colors.bg-light}"
    border: "3px solid {colors.white} (top/left) + 3px solid {colors.black} (right/bottom)"
    description: "Beveled-raised mini button inside the title bar (_, [], X). Decorative."
  win-body:
    padding: "27px 32px 32px 32px"
    description: "The window's content region under the title bar, a column of panels and group boxes."
  btn-retro:
    background: "{colors.bg-light}"
    border: "3px solid {colors.white} (top/left) + 3px solid {colors.black} (right/bottom)"
    padding: "8px 32px"
    description: "Standard Win9x command button. Beveled raised."
  group-box:
    border: "3px solid #404040 (top/left) + 3px solid {colors.white} (right/bottom)"
    padding: "27px 24px 21px 24px"
    background: "{colors.bg-light}"
    description: "Sunken-bevel framed container with a title label that breaks the top border (the title sits in a small background-painted notch at top-left). The Win9x equivalent of a fieldset/legend."
  group-box-title:
    position: absolute
    top: -16px
    left: 16px
    background: "{colors.bg-light}"
    padding: "0 10px"
    fontWeight: 700
    description: "The title label that sits on top of a group-box's upper border, painted with the parent background to mask the border behind it."
  panel-raised:
    background: "{colors.bg-light}"
    border: "3px solid {colors.white} (top/left) + 3px solid {colors.black} (right/bottom)"
    padding: 21px
    description: "Raised-bevel panel. Used for tool palettes, button strips, and elevated content regions inside a window body."
  panel-sunken:
    background: "{colors.white}"
    border: "3px solid #404040 (top/left) + 3px solid {colors.white} (right/bottom)"
    padding: 16px
    description: "Sunken-bevel panel with a white interior. Used for read-only data displays and status regions. The white interior is the system's signal for 'this is content, not chrome.'"
  progress-bar:
    width: "100%"
    height: 32px
    background: "{colors.white}"
    border: "3px solid #404040 (top/left) + 3px solid {colors.white} (right/bottom)"
    padding: 3px
    description: "A data bar: a sunken white well containing a solid navy fill span whose width represents the value. The fill is `{colors.blue-navy}` solid — no gradient."
  retro-list:
    listStyle: none
    marker: "> (chevron)"
    markerColor: "{colors.blue-navy}"
    description: "Custom-bullet list where each item is prefixed with a navy '>' character. The chevron is set via ::before, never via list-style."
  retro-check:
    checkBoxSize: "32px"
    checkBoxBorder: "3px solid {colors.black} (top/left) + 3px solid {colors.white} (right/bottom)"
    checkMarker: "x"
    description: "Sunken white square checkbox with a literal lowercase 'x' character as the checked-state marker. Inset-beveled the opposite direction from buttons."
  win-icon:
    width: 36px
    height: 36px
    background: "{colors.white}"
    border: "2px solid {colors.black}"
    color: "{colors.blue-navy}"
    fontWeight: 700
    description: "36px square icon next to a title-bar filename — a navy-on-white letter glyph that imitates an application icon. The glyph is a 1-character mnemonic of the window's role (P for Presentation, R for README, D for Dataview, etc.)."
  tree-item:
    indent: "32px per level"
    folderGlyph: "📁 (U+1F4C1)"
    fileGlyph: "📄 (U+1F4C4)"
    expandedMarker: "-"
    collapsedMarker: "+"
    description: "Explorer-style hierarchical tree view. Each row carries an expand marker (+/−), a folder or file emoji glyph, and the label text. Indentation steps by 32px per nesting level."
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
/* Retro Windows: Theme CSS for the 1920x1080 deck stage. Paste it whole into src/shared.css
   after shared/viewport-base.css (shared/html-template.md). */
:root {
    /* palette */
    --c-bg-gray: #c0c0c0;
    --c-bg-light: #d4d0c8;
    --c-bg-dark: #808080;
    --c-white: #ffffff;
    --c-black: #000000;
    --c-text-dark: #222222;
    --c-blue-navy: #000080;
    --c-blue-bright: #0000a0;
    --c-blue-light: #1084d0;
    --c-green-retro: #008000;
    --c-red-retro: #800000;
    --c-yellow-retro: #808000;
    --c-cyan-retro: #008080;
    --c-text-gray: #555555;
    --c-btn-shadow: #404040;
    /* roles read by viewport-base.css */
    --stage-bg: var(--c-cyan-retro);
    --slide-bg: var(--c-bg-gray);
    --ink: var(--c-text-dark);
    --ink-muted: var(--c-text-gray);
    --accent: var(--c-blue-navy);
    --rule: var(--c-bg-dark);
    /* fonts: Latin first, then Simplified Chinese, then generic */
    --font-display: 'MS Sans Serif', 'Segoe UI', 'Tahoma', 'Geneva', 'Verdana', 'Noto Sans SC', sans-serif;
    --font-body: 'MS Sans Serif', 'Segoe UI', 'Tahoma', 'Geneva', 'Verdana', 'Noto Sans SC', sans-serif;
    --font-label: 'VT323', 'Noto Sans SC', monospace;
    /* type scale, stage px */
    --size-display: 120px;
    --size-title: 72px;
    --size-subtitle: 40px;
    --size-body: 30px;
    --size-label: 28px;
    --size-caption: 28px;
    --weight-display: 700;
    --weight-title: 700;
    --weight-body: 400;
    --leading-display: 1.2;
    --leading-title: 1.2;
    --leading-body: 1.5;
    --tracking-display: 0;
    --tracking-title: 0;
    --label-transform: none;
    --label-tracking: 0;
}
deck-stage .window { border: 3px solid; border-color: var(--c-white) var(--c-bg-dark) var(--c-bg-dark) var(--c-white); background-color: var(--c-bg-gray); }
deck-stage .title-bar { padding: 8px 14px; background-image: linear-gradient(90deg, var(--c-blue-navy), var(--c-blue-light)); color: var(--c-white); font-weight: 700; font-size: var(--size-label); }
deck-stage .pixel { font-family: 'Press Start 2P', monospace; line-height: 1.8; }
deck-stage .sunken { border: 2px solid; border-color: var(--c-bg-dark) var(--c-white) var(--c-white) var(--c-bg-dark); background-color: var(--c-white); padding: 20px; }
/* on the <section>: class="crt-overlay" (the 4px-period scanlines over the whole slide) */
deck-stage > section.crt-overlay::after { content: ""; position: absolute; inset: 0; pointer-events: none; z-index: 10; background-image: repeating-linear-gradient(0deg, rgba(0, 0, 0, 0.03) 0px, rgba(0, 0, 0, 0.03) 1px, transparent 1px, transparent 4px); }
deck-stage .win-window { display: flex; flex-direction: column; background-color: var(--c-bg-light); border: 3px solid; border-color: var(--c-white) var(--c-black) var(--c-black) var(--c-white); box-shadow: inset 2px 2px 0 var(--c-white), inset -2px -2px 0 var(--c-btn-shadow); }
deck-stage .win-icon { display: inline-flex; align-items: center; justify-content: center; flex: none; width: 36px; height: 36px; background-color: var(--c-white); border: 2px solid var(--c-black); color: var(--c-blue-navy); font-family: var(--font-body); font-size: var(--size-label); font-weight: 700; line-height: 1; }
deck-stage .btn-retro { display: inline-flex; align-items: center; justify-content: center; padding: 8px 32px; background-color: var(--c-bg-light); color: var(--c-text-dark); border: 3px solid; border-color: var(--c-white) var(--c-black) var(--c-black) var(--c-white); box-shadow: inset 2px 2px 0 var(--c-white), inset -2px -2px 0 var(--c-btn-shadow); font-family: var(--font-body); font-size: var(--size-label); font-weight: 400; line-height: 1.2; }
deck-stage .panel-raised { padding: 21px; background-color: var(--c-bg-light); border: 3px solid; border-color: var(--c-white) var(--c-black) var(--c-black) var(--c-white); box-shadow: inset 2px 2px 0 var(--c-white), inset -2px -2px 0 var(--c-btn-shadow); }
deck-stage .panel-sunken { padding: 16px; background-color: var(--c-white); color: var(--c-text-dark); border: 3px solid; border-color: var(--c-btn-shadow) var(--c-white) var(--c-white) var(--c-btn-shadow); }
deck-stage .group-box { position: relative; padding: 27px 24px 21px 24px; background-color: var(--c-bg-light); border: 3px solid; border-color: var(--c-btn-shadow) var(--c-white) var(--c-white) var(--c-btn-shadow); }
deck-stage .group-box-title { position: absolute; top: -16px; left: 16px; padding: 0 10px; background-color: var(--c-bg-light); color: var(--c-text-dark); font-family: var(--font-body); font-size: var(--size-label); font-weight: 700; line-height: 1; }
deck-stage .progress-bar { width: 100%; height: 32px; padding: 3px; background-color: var(--c-white); border: 3px solid; border-color: var(--c-btn-shadow) var(--c-white) var(--c-white) var(--c-btn-shadow); }
deck-stage .progress-bar > span { display: block; height: 100%; background-color: var(--c-blue-navy); }
deck-stage .retro-list { list-style: none; padding-left: 0; display: flex; flex-direction: column; gap: 10px; }
deck-stage .retro-list > li::before { content: ">"; margin-right: 16px; color: var(--c-blue-navy); font-weight: 700; }
deck-stage .retro-check { display: inline-flex; align-items: center; justify-content: center; flex: none; width: 32px; height: 32px; background-color: var(--c-white); color: var(--c-text-dark); border: 3px solid; border-color: var(--c-black) var(--c-white) var(--c-white) var(--c-black); font-family: var(--font-body); font-size: var(--size-label); font-weight: 700; line-height: 1; }
/* a nested row sets its depth inline: style="--tree-level: 2" (32px per level) */
deck-stage .tree-item { --tree-level: 0; display: flex; align-items: center; gap: 12px; padding-left: calc(var(--tree-level) * 32px); font-size: var(--size-body); line-height: 1.4; color: var(--c-text-dark); }
/* the window's title bar: <div class="win-titlebar"><span>icon + FILENAME.EXT</span><span>three .win-btn</span></div> */
deck-stage .win-titlebar { display: flex; align-items: center; justify-content: space-between; gap: 12px; padding: 8px 14px; background-image: linear-gradient(90deg, var(--c-blue-navy), var(--c-blue-bright)); color: var(--c-white); font-family: var(--font-body); font-size: var(--size-label); font-weight: 700; line-height: 1.2; letter-spacing: 0.04em; text-transform: uppercase; }
deck-stage .win-titlebar-inactive { background-image: linear-gradient(90deg, var(--c-bg-dark), var(--c-bg-gray)); }
/* the decorative _ [] X buttons at the title bar's right */
deck-stage .win-btn { display: inline-flex; align-items: center; justify-content: center; width: 36px; height: 32px; margin-left: 4px; background-color: var(--c-bg-light); color: var(--c-black); border: 3px solid; border-color: var(--c-white) var(--c-black) var(--c-black) var(--c-white); font-family: var(--font-body); font-size: var(--size-label); font-weight: 700; line-height: 1; }
deck-stage .win-body { flex: 1; display: flex; flex-direction: column; gap: 24px; padding: 27px 32px 32px 32px; }
```


## Overview

Retro Windows is a **Windows 95 / 98 desktop-OS aesthetic** rendered as a slide template. Every slide is structured as a `win-window` — a beveled rectangular chrome with a navy-gradient title bar, three button icons in the upper right (`_`, `[]`, `X`), and a body region containing application-style content. The composition is "this slide is software running on a 1995 desktop, and the content is what the software displays." The conceit is total: there are no slide titles in the modern presentation sense, only window titles styled as filenames (`README.DOC`, `DATAVIEW.CSV`, `METRICS.LOG`).

The typeface stack is **MS Sans Serif** (and its modern fallbacks Segoe UI / Tahoma / Verdana) as the system font for nearly all content, with **Press Start 2P** (an 8-bit pixel display face) and **VT323** (a chunky CRT terminal monospace) reserved for nostalgic punctuation — splash-screen headings, labels, terminal readouts. The type runs on a short fixed scale — body at `--size-body` (30px), labels and title bars at `--size-label` (28px) — which is part of the OS-UI aesthetic: software UI of the era ran at fixed pixel sizes, and the deck inherits that constraint.

The palette is the **original Win9x system color set**: button-face gray (`{colors.bg-light}` #d4d0c8), highlight white, shadow dark-gray, and a navy/blue gradient (`{colors.blue-navy}` → `{colors.blue-bright}`) reserved for active title bars and primary data fills. A second cluster of "retro accent" hues — DOS green (#008000), brick red (#800000), mustard yellow (#808000), teal cyan (#008080) — is the system's status palette: green for OK / success / live, red for warnings, yellow for "moderate" risk, cyan for tertiary chart data. Charts pull from this status palette plus the navy ladder. There are no modern saturated hues.

Depth is achieved through **bevel illusions** — every surface is either raised (highlight on top-left, shadow on bottom-right) or sunken (the inverse). The system uses no blurred drop-shadows; instead, two-tone asymmetric borders plus inset box-shadows create the illusion of bevels. This is the foundational depth grammar: buttons are raised, text inputs are sunken, group-boxes are sunken with a notch-mounted title, the active button-press state inverts the bevel.

**Density philosophy: high.** Win9x application UIs were dense — every pixel served a purpose, group-boxes were packed with controls, status bars carried multiple readouts, dialogs were tightly composed. The deck aesthetic depends on that density. A slide with one centered headline and lots of empty space reads as broken or unfinished. The correct density is the window body packed with stacked panels, group-boxes, tables, charts, button strips, and status footers — every slide should feel like an application screen with multiple regions doing concurrent work. The CRT scanline overlay reinforces this: the texture only reads when there is dense content underneath it.

**Key Characteristics:**
- Every slide is a `{components.win-window}` — beveled chrome with navy-gradient title bar and three system buttons (`_`, `[]`, `X`).
- A 4px-period CRT scanline overlay (`{components.crt-overlay}`) sits above the whole slide at 3% opacity.
- Bevel-based depth: raised (`{components.panel-raised}`, `{components.btn-retro}`) and sunken (`{components.panel-sunken}`, `{components.group-box}`) — no blurred shadows.
- The font stack is MS Sans Serif / Segoe UI / Tahoma fallback, with Press Start 2P and VT323 as nostalgic accents.
- Status colors (green / red / yellow / cyan) carry semantic meaning: green = OK, red = warning, yellow = moderate, cyan = tertiary data.
- Navy `{colors.blue-navy}` is the primary data color — progress bars, chart bars, key headlines.
- Lists use a navy `>` chevron prefix; checkboxes use a literal `x` character; tree views use `📁` / `📄` emoji glyphs.
- Window title text reads as filenames in uppercase with extensions (`AGENDA.TXT`, `METRICS.LOG`, `EXPLORER.EXE`).

## Colors

### Palette
- **Button Face Light** (`{colors.bg-light}` — #d4d0c8): The base chrome color for windows, panels, group boxes, buttons. The Win9x "3D Objects" system color. Slightly warm gray. The default fill for any non-content region.
- **Background Gray** (`{colors.bg-gray}` — #c0c0c0): Slightly darker gray. Used for the slide (the desktop around the windows), table headers and the inactive title bar's end. The "Gray Background" system color.
- **Background Dark** (`{colors.bg-dark}` — #808080): Dark gray for bevel shadows, rules and inactive title bar starts. The "Inactive Title Bar" color.
- **White** (`{colors.white}` — #ffffff): The content fill — used inside sunken panels, text inputs, table cells, progress bar wells, and as the title-bar text color. White signals "this is content, not chrome."
- **Black** (`{colors.black}` — #000000): The deepest shadow color in bevel borders and the strongest text color. Also used as button border for raised-bevel right/bottom edges.
- **Text Dark** (`{colors.text-dark}` — #222222): The default body text color. Slightly softer than pure black so body type doesn't compete with the bevel-dark shadow.
- **Text Gray** (`{colors.text-gray}` — #555555): A muted gray for secondary text, captions, and status hints.
- **Navy** (`{colors.blue-navy}` — #000080): The primary brand color — title bar starts, chart bars, progress fills, headline text, retro-list chevron markers. The system's "primary" color.
- **Blue Bright** (`{colors.blue-bright}` — #0000a0): Title bar gradient end. Slightly brighter and bluer than navy. Used as the second chart-bar variant.
- **Blue Light** (`{colors.blue-light}` — #1084d0): A lighter blue used as a tertiary chart-bar variant.
- **Green Retro** (`{colors.green-retro}` — #008000): DOS green. Reserved for OK status, success messages, growth percentages, "READY" / "LIVE" badges, "On Track" labels.
- **Red Retro** (`{colors.red-retro}` — #800000): Brick red. Reserved for error/warning text and the brick-red status family.
- **Yellow Retro** (`{colors.yellow-retro}` — #808000): Mustard yellow. Reserved for "moderate" risk labels and warning chart segments.
- **Cyan Retro** (`{colors.cyan-retro}` — #008080): Teal cyan. Reserved for tertiary chart segments and secondary status accents.

### Defaults
- **Default surface background**: `{colors.bg-gray}` for the desktop region behind a window (the slide), `{colors.bg-light}` for the window body.
- **Default headline / primary text color**: `{colors.blue-navy}`. Headlines in this system are navy, not black — that is the dashboard / application-title voice.
- **Default body text color**: `{colors.text-dark}` (#222222), not pure black.
- **Default secondary / caption text color**: `{colors.text-gray}` (#555555).
- **Default chart primary color**: `{colors.blue-navy}`. Secondary bars use `{colors.blue-bright}` and `{colors.blue-light}` first; categorical-segment charts then pull `{colors.green-retro}`, `{colors.cyan-retro}`, `{colors.yellow-retro}`.
- **Default progress-bar fill color**: `{colors.blue-navy}` (solid, no gradient).
- **Default status-OK color**: `{colors.green-retro}` — used on `READY`, `LIVE`, `Approved`, growth percentages, and any "things are good" badge.
- **Default status-warning color**: `{colors.red-retro}` or `{colors.yellow-retro}` — red for hard errors, yellow for moderate concerns.
- **Default title-bar background**: navy → blue-bright horizontal gradient on active windows; gray (`{colors.bg-dark}` → `{colors.bg-gray}`, `{components.win-titlebar-inactive}`) on inactive windows when the slide stacks multiple windows.
- **Default text color inside a navy title bar**: `{colors.white}` — always white-on-navy in title bars.
- **Default text color inside a sunken white panel**: `{colors.text-dark}` — dark-on-white for content text.

The accent palette (green / red / yellow / cyan) has fixed semantic meanings — do not use green for arbitrary decoration, do not use red for non-warning text. The accents are status signals, not paint.

## Typography

### Font Family
The system has three faces, each with a distinct role:

- **MS Sans Serif / Segoe UI / Tahoma / Geneva / Verdana stack** (system body): The default for nearly all text. The fallback chain works on any OS — macOS lands on Geneva or Verdana, Windows lands on Segoe UI or MS Sans Serif, Linux lands on a sans-serif fallback. The aesthetic is "what software UI looked like in 1995," and the system font stack is critical to that — never substitute a custom display sans.
- **Press Start 2P** (pixel display): An 8-bit pixel display face used sparingly. Reserved for splash-screen titles, the closing slide's send-off message, and any oversized nostalgic title moment. Always rendered in `{colors.blue-navy}`, always center-aligned. Use it once or twice per deck, not on every slide.
- **VT323** (CRT terminal monospace): A chunky monospace face that imitates a CRT terminal. The Theme CSS label face (`--font-label`): eyebrows, captions, sources, the slide counter, and any "terminal output" region.

Italic is not used. Underline is not used. Emphasis is achieved by weight (400 → 700) and by switching color (default → navy or default → green/red).

### Type Scale

| Token | Size on the stage | Family | Weight | Use |
|---|---|---|---|---|
| `{typography.text-xl}` | `--size-title` (72px) | MS Sans Serif | 700 | Primary slide headline (h2) |
| `{typography.metric-xl}` | `--size-title` (72px) | MS Sans Serif | 700 | Hero metric value in a KPI tile |
| `{typography.text-lg}` | `--size-subtitle` (40px) | MS Sans Serif | 700 | Section heading / subheading inside a window body (h3) |
| `{typography.text-md}` | `--size-body` (30px) | MS Sans Serif | 400 | Standard body paragraph |
| `{typography.body}` | `--size-body` (30px) | MS Sans Serif | 400 | Working body, list items, tree rows |
| `{typography.text-sm}` | `--size-label` (28px) | MS Sans Serif | 400 | Button labels, table header cells, chips |
| `{typography.text-xs}` | `--size-caption` (28px) | VT323 | 400 | Fine print, status hints, sources, slide counter |
| `{typography.title-bar}` | `--size-label` (28px) | MS Sans Serif | 700 | Window title bar filename — always uppercase |
| `{typography.group-box-title}` | `--size-label` (28px) | MS Sans Serif | 700 | Notch-mounted group-box title label |
| `{typography.pixel-display}` | `--size-subtitle` (40px) | Press Start 2P | 400 | Nostalgic splash-screen or closing display title (`.pixel`) |
| `{typography.terminal}` | `--size-label` (28px) | VT323 | 400 | Terminal-style readout, eyebrow |

### Defaults
- **Default size for a primary slide headline**: `{typography.text-xl}`, the h2 at `--size-title` (72px), in `{colors.blue-navy}` weight 700 — the application-title voice. For a splash title use `--size-display` (120px) or Press Start 2P.
- **Default size for a body paragraph**: `{typography.text-md}` at `--size-body` (30px); working text and list rows are the same size.
- **Default size for a window title bar filename**: `{typography.title-bar}` at `--size-label` (28px) weight 700, always uppercase, always in `{colors.white}`.
- **Default size for a metric or hero number**: `{typography.metric-xl}` at `--size-title` (72px) weight 700 in `{colors.blue-navy}`.
- **Default size for a section heading inside a window**: `{typography.text-lg}` at `--size-subtitle` (40px) weight 700 in `{colors.blue-navy}`.
- **Default size for any caption, fine print, or status hint**: `{typography.text-xs}` at `--size-caption` (28px) in `{colors.text-gray}`.
- **Default weight for any headline or label that should command attention**: 700.
- **Default weight for body text**: 400.

When a slide carries multiple stacked windows or panels, the primary slide message goes inside the first window's body at `{typography.text-xl}`-weight-700-navy. Do not reach for a larger size unless it's an explicit hero / splash moment.

### Signature Treatments
These treatments are **non-optional whenever the corresponding element type is used**:

- **Every window title bar text is uppercase and styled as a filename** (with extension): `PRESENTATION.EXE`, `README.DOC`, `METRICS.LOG`, `AGENDA.TXT`, `DATAVIEW.CSV`, `FEATURES.INI`, `EXPLORER.EXE`, `TIMELINE.PRJ`. The filename convention is part of the aesthetic — never use modern title-case window names.
- **Every title bar carries the three-button cluster** (`_` minimize, `[]` maximize, `X` close) in the top-right. The buttons are decorative, not interactive, but they must always be present.
- **Every title bar carries a `{components.win-icon}` lockup** on the left — a 36px white square with a 2px black border containing a single navy letter that mnemonically identifies the window (P, A, R, D, F, G, M, E, T).
- **Every window uses the beveled-raised chrome treatment** (white top/left + black bottom/right border + double inset shadow). Removing the bevel breaks the Windows aesthetic entirely.
- **Every body headline inside a window is `{colors.blue-navy}` weight 700.** Navy is the application-title voice; black headlines read as "wrong era."
- **Status text uses the assigned status color** with weight 700: green for OK/success/growth, red for errors, yellow for moderate. A green status word at default weight reads as incidental rather than as a label.
- **Group-box titles sit in a notch with 10px side padding over the upper border.** The title's background is painted in `{colors.bg-light}` (the parent fill) to mask the border behind it — never let the border run through the title.

### Typography Principles
The aesthetic depends on **fixed pixel sizes**, not fluid type. The system was designed for the Win9x 96-DPI rendering environment, and the deck preserves that feel with the Theme CSS's short integer scale: `--size-display` 120, `--size-title` 72, `--size-subtitle` 40, `--size-body` 30 and `--size-label` / `--size-caption` 28 stage pixels. Do not add sizes between them.

The pixel-font (Press Start 2P) and terminal-font (VT323) are nostalgic accents, not workhorses. Using Press Start 2P for body text becomes illegible quickly; using VT323 for headlines reads as overproduced. Reserve each for one or two moments per deck.

## Layout

### Canvas System
The deck stage scales, navigates and prints the slides; draw none of this. Inside each slide, a single `{components.win-window}` (or a few side by side) provides the framing chrome. The slide keeps the base padding (`--pad-y` 96px, `--pad-x` 120px), so the desktop gray (`--slide-bg`) shows around the window.

### Window Anatomy
Every window has three regions stacked vertically:
1. **Title bar** (`{components.win-titlebar}`) — 8px × 14px padding, navy gradient, contains left icon-lockup + filename and right three-button cluster (`{components.win-btn}`).
2. **Body** (`{components.win-body}`) — 27px 32px 32px 32px padding, fills remaining height, contains the slide's content composition.
3. **Optional status panel** at the body's bottom — a `{components.panel-raised}` or `{components.panel-sunken}` strip carrying meta info (data source, last updated, count, status badge).

A slide may contain multiple windows side-by-side (typically for timeline quarters or multi-screen comparisons). When multiple windows appear, only one carries the active navy title bar; the others carry the inactive gray gradient (`{components.win-titlebar-inactive}`).

### Padding Scale
| Space | Value | Use |
|---|---|---|
| `{spacing.slide-pad}` | 96px 120px (`--pad-y`, `--pad-x`) | Outer slide padding |
| `{spacing.win-body-pad}` | 27px 32px 32px 32px | Inside a window body |
| `{spacing.group-box-pad}` | 27px 24px 21px 24px | Inside a group-box (extra top to clear notched title) |
| `{spacing.panel-pad}` | 21px | Inside a raised panel |
| `{spacing.panel-sunken-pad}` | 16px | Inside a sunken white panel |

The CRT scanline overlay (`class="crt-overlay"` on the `<section>`) sits above everything on the slide — every window, every panel, every chart is rendered beneath it.

## Depth and Elevation

### Bevel Illusion (Primary Technique)
The system uses **two-tone asymmetric borders** plus **inset box-shadows** to simulate the Windows 95 beveled UI. There are two states:

- **Raised**: 3px solid white on top + left, 3px solid black on right + bottom, plus `inset 2px 2px 0 white, inset -2px -2px 0 #404040`. Reads as a button or panel sitting up off the surface. Used on windows, raised panels, buttons, title-bar buttons.
- **Sunken**: 3px solid `#404040` on top + left, 3px solid white on right + bottom. Reads as a recessed input field or content well. Used on group-boxes, sunken panels, progress-bar wells, checkbox boxes.

A button drawn "pressed in" swaps the highlight/shadow border directions.

### No Modern Shadows
The system uses **no blurred `box-shadow` values**, no `drop-shadow` filters, no rgba shadow tints. Every depth cue comes from the bevel-border technique. Adding a soft modern shadow to a window or button breaks the era immediately.

### Color-Block Depth
Beyond the bevels, **white-vs-gray contrast** provides regional depth: white panels visually project as "content / data," gray panels recede as "chrome / structure." A slide's hierarchy emerges naturally from where the white wells sit.

### CRT Scanline Overlay
The system carries one atmospheric layer: the CRT scanline overlay. A 4px-period horizontal repeating gradient at 3% black opacity sits over the slide. The overlay does not add depth, but it adds **texture** — every surface in the deck reads as "rendered on a 1995 CRT monitor" rather than "rendered on a flat screen." Removing the overlay is permissible but loses a meaningful slice of the aesthetic.

## Shapes and Treatment

### Border Radius
The system has **no rounded corners anywhere**. Every box, button, panel, window, table cell, checkbox, progress-bar — strict rectangles. Border-radius is `0` system-wide.

### Border Weights and Styles
- **3px solid** — the universal bevel border weight on windows, panels, buttons, group boxes, checkboxes and progress wells. Used in the two-tone asymmetric pattern (white+black or darkgray+white) that creates the bevel illusion.
- **2px solid** — used for thinner element borders (the win-icon outline, the light `.sunken` well).
- **1px solid** — table cell lines and chart gridlines.

Borders are never colored (no navy borders, no green borders); the bevel two-tone pattern (white + black/darkgray) is the only border vocabulary.

### Decorative Element Types

**Window** (`{components.win-window}`) — The framing primitive. A beveled-raised rectangle with a navy title bar containing icon + filename + three system buttons, and a body region containing the content. Every slide is at least one window.

**Group box** (`{components.group-box}`) — Sunken-bevel container with a notch-mounted title at the upper-left. The title sits in a background-painted region with 10px side padding that masks the border behind it, mimicking the `<fieldset><legend>` pattern of native HTML forms. Used to cluster related controls or content blocks inside a window.

**Raised panel** (`{components.panel-raised}`) — Beveled-raised gray panel. Used for tool palettes, button strips, status footers, and elevated content regions.

**Sunken panel** (`{components.panel-sunken}`) — Beveled-sunken white panel. Used for text inputs, KPI displays, status readouts, and read-only data. White interior is the cue.

**Retro button** (`{components.btn-retro}`) — Beveled-raised gray button with 8px × 32px padding. Always carries `{typography.text-sm}` at `--size-label` (28px), MS Sans Serif weight 400.

**Progress bar** (`{components.progress-bar}`) — Sunken white well containing a solid navy fill div. The fill (a `<span>` inside the well) has the value as its width. Always 32px tall, with a 3px gap between the well and the fill.

**Data table** — Pixel-flat table with gray headers, white cells, 1px light-gray lines, and a barely-different zebra fill on alternate rows, set in the slide's own CSS.

**Retro list** (`{components.retro-list}`) — Unstyled list with a navy `>` chevron prefix on each row. The chevron is set via `::before`, never via list-style.

**Retro check** (`{components.retro-check}`) — A 32px sunken-bevel white square containing a literal lowercase `x` character when checked. The bevel is inverted relative to buttons (black on top/left, white on bottom/right).

**Tree view** (`{components.tree-item}`) — Explorer-style hierarchical list. Each row carries an expand marker (+/−), a folder (`📁`) or file (`📄`) emoji glyph, and the label. 32px indentation per nesting level (`--tree-level`).

**KPI tile (group-box variant)** — A square group-box with a title label (`Revenue`, `Customers`, `Retention`, `NPS Score`), a large navy metric at `--size-title` (72px), a green delta line (`▲ +18.3%`), and a gray context line at `--size-caption` (28px) (`vs previous quarter`). Used in 4-up rows for dashboards.

**Win icon** (`{components.win-icon}`) — 36px square white miniature with a 2px black border and a single navy letter glyph. Used in the title bar as a lockup mark.

**Hourglass / sleep glyph** (`⌛` or `💤`) — Used as a single oversized character at `--size-title` (72px) on splash / closing slides as a nostalgic OS-feel cue.

## Do's and Don'ts

### Do
- Wrap every slide in a `{components.win-window}` with a navy title bar carrying a filename-style title (e.g., `METRICS.LOG`) and the three-button cluster (`_`, `[]`, `X`).
- Use the bevel border technique (white top/left + black bottom/right + inset shadows for raised; the inverse for sunken) on every panel, button, and window. This is the system's identity.
- Set primary headlines in `{colors.blue-navy}` weight 700. Navy is the application-title voice — black headlines read as wrong-era.
- Pack each slide densely. Multiple group boxes, stacked panels, KPI strips, charts, and status footers should all coexist inside one window body. Empty space reads as broken.
- Use the status colors semantically: green for OK / live / growth, red for warnings / errors, yellow for moderate concerns, cyan for tertiary data. Each color carries a meaning — do not redecorate with them.
- Render charts with the navy ladder first (`{colors.blue-navy}`, `{colors.blue-bright}`, `{colors.blue-light}`), then pull from the status palette for categorical-segment differentiation.
- Use the `>` chevron retro-list pattern for bullet lists and the literal-`x` retro-check for checkboxes. Native browser bullets and form controls break the aesthetic.
- Apply the Theme CSS's fixed type scale (`--size-*`) and nothing between its steps. The fixed-pixel sizing is part of the OS-UI illusion.
- Keep the CRT scanline overlay (`{components.crt-overlay}`) on every slide. It is the texture that ties the deck to its CRT-monitor metaphor.
- Style window titles as uppercase filenames with extensions (`PRESENTATION.EXE`, `AGENDA.TXT`). Title-case window names break the conceit.

### Don't
- Don't round any corner. Every shape is a strict rectangle. Border-radius is 0 system-wide except for tiny round details inside chart canvases.
- Don't use blurred `box-shadow` or `drop-shadow`. All depth is bevel-based.
- Don't introduce modern brand colors (saturated purples, oranges, magentas). The palette is limited to Win9x system grays, navy, and the four retro accents.
- Don't use color on borders. Border two-tones are white + black or darkgray + white — never navy borders, never green borders.
- Don't invent type sizes between the `--size-*` steps. Fixed integer pixel sizes preserve the OS-UI illusion.
- Don't use Press Start 2P or VT323 for body text. They are nostalgic accents — reserved for one or two moments per deck.
- Don't use modern title-case or sentence-case window titles. Window titles are uppercase filenames with extensions.
- Don't leave a window without its three-button cluster (`_`, `[]`, `X`). Even decorative, the cluster is part of every window's signature.
- Don't compose a sparse slide with one centered headline and lots of empty space. The system reads as broken when it does not feel like dense application UI.

## On the Stage

The deck stage scales, navigates and prints the slides; draw none of this.

### Charts
A slide draws its charts in its own SVG or canvas, inside a `{components.panel-raised}`. Chart colors map directly to system tokens (`{colors.blue-navy}`, `{colors.blue-bright}`, `{colors.blue-light}`, `{colors.green-retro}`, `{colors.cyan-retro}`, `{colors.yellow-retro}`). Axis labels use MS Sans Serif at `--size-label` (28px) in `{colors.text-dark}`. Gridlines are 1px `{colors.bg-gray}`.

## CJK & International Content

### Recommended Chinese Pairing

| Role | Latin | Chinese | Weight mapping |
|---|---|---|---|
| Title-bar / Headlines / Metric / Section heading | MS Sans Serif → Segoe UI (700) | **思源黑体 Noto Sans SC** | 700 |
| Body / Caption / List / Table cell | MS Sans Serif → Segoe UI (400) | **思源黑体 Noto Sans SC** | 400 |
| Pixel display (Press Start 2P) — Latin only | Press Start 2P | *(no CJK substitute)* | n/a |
| Terminal / Label (VT323) — Latin only | VT323 | *(no CJK substitute)* | n/a |

### Mixed-Content Strategy

**Strategy A — single CJK family for all Latin-system roles.** Retro Windows is a system-font deck (MS Sans Serif / Segoe UI / Tahoma). Pairing every Latin role with a single CJK family — Noto Sans SC — preserves the "this is software UI" register: a Win9x application would have rendered its Simplified Chinese localization in a single system CJK face (MS YaHei / SimSun), not in a multi-family display + body pairing. The two nostalgic accent fonts (Press Start 2P, VT323) are Latin-only by design; never attempt a pixel-font CJK substitute — there is no acceptable equivalent that maintains the era.

### Loading

The font links of this system. Copy them into the deck's `<head>` unchanged
(`shared/html-template.md`); the renderer caches and inlines them. They load every Latin and
Simplified Chinese family the Theme CSS names.

```html
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link href="https://fonts.googleapis.com/css2?family=Noto+Sans+SC:wght@400;500;700&family=Press+Start+2P&family=VT323&display=swap" rel="stylesheet">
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

- **Window title bars become a translation puzzle.** The `FILENAME.EXT` convention is Latin-only — `METRICS.LOG` has no idiomatic Chinese equivalent. Options: (1) keep filenames in Latin (`METRICS.LOG`, `AGENDA.TXT`) for the system-UI nostalgia, and let the slide body carry Chinese content; (2) use a Chinese descriptor + Latin extension (`季度指标.LOG`, `议程.TXT`) which reads as a localized application. Option (1) is more authentic to the Win9x era; option (2) is more readable for Chinese audiences.
- **The 0.04em letter-spacing on the title bar must drop to 0** when the title bar contains CJK characters.
- **Status badges (READY, LIVE, OK, WARNING)** translate cleanly to short CJK words (就绪, 在线, 通过, 警告) at weight 700 in the assigned status color — the semantic green/red/yellow/cyan signal carries through.
- **Group-box notched titles work identically in Chinese** — `客户数据`, `销售指标`. The notch masking depends on background painting, not on glyph metrics.
- **The CRT scanline overlay is glyph-agnostic** and adds the same nostalgic texture to Chinese type as to Latin.
- **Charts axis labels and chip text** should use Noto Sans SC 400 at `--size-label` (28px); the fixed-pixel sizing convention applies equally to CJK.

### Known CJK Gap

The two nostalgic accent fonts (Press Start 2P, VT323) are fundamentally Latin-only — they exist as 8-bit pixel and CRT terminal callbacks to an era when CJK rendering required specialized bitmap fonts that have no modern web equivalent. If a deck needs a pixel display moment in Chinese, the only honest option is to use Noto Sans SC at large size and let go of the pixel-font character; do not substitute another "pixel-style" Chinese font (which will read as wrong-era and broken). Reserve Press Start 2P / VT323 for Latin-only moments (a splash screen with `LOADING...`, a terminal readout with `C:\\> RUN`), and let CJK slides use Noto Sans SC throughout.

## Iteration Guide

1. Any new slide is wrapped in a `{components.win-window}` with a navy title bar containing a `{components.win-icon}` (single-letter glyph), an uppercase filename-style title (with extension like `.EXE`, `.DOC`, `.LOG`, `.TXT`, `.CSV`, `.INI`, `.PRJ`, `.BMP`), and the three-button cluster (`_`, `[]`, `X`).
2. Any new content region inside a window uses a `{components.group-box}` (sunken with notched title) for clustered related items, a `{components.panel-raised}` for tool strips and dashboards, or a `{components.panel-sunken}` for white-well content displays.
3. Any new primary headline uses `{typography.text-xl}` at `--size-title` (72px) in `{colors.blue-navy}` weight 700. Section headings use `{typography.text-lg}` at `--size-subtitle` (40px); splash headlines use `--size-display` (120px) or Press Start 2P.
4. Any new metric tile uses the `{components.group-box}` + `{typography.metric-xl}` navy-700 + green delta + gray context line at `--size-caption` (28px) pattern.
5. Any new chart uses the navy ladder for primary data and the retro status colors for categorical segments. Always wrap the chart in a `{components.panel-raised}`.
6. Any new bullet list uses the `{components.retro-list}` chevron pattern; any checkbox uses the `{components.retro-check}` pattern; any hierarchical tree uses the `{components.tree-item}` folder/file emoji pattern.
7. Any new button is a `{components.btn-retro}` — beveled gray, 8px × 32px padding, MS Sans Serif at `--size-label` (28px). Buttons appear in clusters (OK / Cancel / Help, or Export / Print).
8. Any new status badge uses `{colors.green-retro}` weight 700 for OK, `{colors.red-retro}` for error, `{colors.yellow-retro}` for moderate. Always weight 700; never decorative.
9. Status footers (panel-raised strips at the bottom of a window body) carry three or four data points separated by `•` bullets — data source, last updated, count, classification.
10. Every slide must be visually dense — multiple panels stacked, a status footer at the bottom, button strips where space allows. Spareness breaks the aesthetic.

## Known Gaps

- The system loads two Google Fonts (Press Start 2P, VT323) from a CDN. These are optional nostalgic accents; the body font stack (MS Sans Serif, Segoe UI, Tahoma, Geneva, Verdana, sans-serif) renders correctly without any external dependency, and the deck remains aesthetically coherent if both Google fonts fail to load.
- Charts have no Theme CSS class: a slide draws each one in its own SVG or canvas, in the colors under § On the Stage › Charts.
- The CRT scanline overlay is a stylistic choice that does not match presenter-projector output well — on actual projection screens, the overlay can read as image noise rather than as nostalgic texture. Consider toggling the overlay off when projecting.
- The Win9x bevel illusion depends on rendering at the right zoom level — bevels are 2–3px wide and can appear as solid borders or disappear entirely at extreme zoom levels or on very high-DPI displays without browser sub-pixel rendering.
- The retro-list `>` chevron, retro-check `x`, and tree-view emoji glyphs are character-based, not vector — they will render with whatever default font metrics the runtime provides for `>`, `x`, `📁`, `📄`.
- The `lib-cabinets` is set in `bgImage`-derived inline SVG noise / hatching patterns inside CSS — these are inlined data URIs and the rendered look will vary slightly across browsers.
