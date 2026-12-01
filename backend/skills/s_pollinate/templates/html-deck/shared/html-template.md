# Deck starting point

The one way a Pollinate deck is built. `work.py init --kind deck` makes `src/deck.html` (a
skeleton that already links `shared.css`) and an empty `src/shared.css`; fill them as shown
here. `kinds/deck.md` says why each rule exists; this page is the code to copy.

```
src/
  deck.html     the slides: one <section> per slide inside <deck-stage>
  shared.css    viewport-base.css + the design system's Theme CSS + your slide CSS
  assets/       the person's images, logos, screenshots (linked by relative path)
```

## src/deck.html

```html
<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<title>Deck title</title>
<!-- The font links from the picked systems/<id>/design.md § Loading, unchanged. -->
<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=...&display=swap">
<link rel="stylesheet" href="shared.css">
</head>
<body>
<deck-stage width="1920" height="1080">

  <section data-slide-id="s-1a2b" data-label="Cover" data-layout="cover" class="cover">
    <p class="eyebrow">Team onboarding · 2026</p>
    <h1 data-nowrap>The point of the deck in one line</h1>
    <p class="subtitle" data-nowrap>Who it is for, or the one-line promise</p>
  </section>

  <section data-slide-id="s-3c4d" data-label="Why it matters">
    <p class="eyebrow">Context</p>
    <h2 data-nowrap>The title says the point, not the topic</h2>
    <div class="cards">
      <div class="card"><h3>One idea</h3><p>One point per slide, body text from 28 px up.</p></div>
      <div class="card"><h3>Fill the slide</h3><p>Content reaches the safe area; split a full slide instead of shrinking it.</p></div>
      <div class="card"><h3>Show the source</h3><p>Every number says where it comes from, in the caption below.</p></div>
    </div>
    <footer class="slide-foot"><span class="caption">Source: where the numbers come from</span><span data-slide-counter><span data-slide-number="2"></span> / <span data-slide-total="2"></span></span></footer>
  </section>

  <section data-slide-id="s-5e6f" data-label="Close" data-layout="closing" class="closing">
    <h1>What to do next</h1>
    <p class="subtitle">One concrete action</p>
  </section>

</deck-stage>
<script>
/* shared/deck-stage.js, pasted here whole (no external src) */
</script>
</body>
</html>
```

- **Slides.** Each slide is a direct child `<section>` of `<deck-stage>`, with a unique
  `data-slide-id` (`s-` and 4–8 lowercase hex, never reused) and a `data-label`. The deck stage
  shows one slide at a time, scales the stage to the window and prints one slide per page:
  write no show/hide CSS or slide script of your own.
- **Language.** `lang="zh-CN"` for a Chinese deck (the skeleton writes `en`): it drops the
  uppercase and wide tracking the Latin design uses and opens the line spacing for Chinese.
- **Sparse slides** (cover, section, quote, closing …) carry `data-layout` (kinds/deck.md
  § Slide craft); one-line titles carry `data-nowrap`.
- **Slide number.** Where a design shows a slide number, write the marker
  `<span data-slide-counter><span data-slide-number="2"></span> / <span data-slide-total="2"></span></span>` with the number elements empty. Never type a number or a total: the
  renderer writes the slide's position and the slide count into them (and deck-stage.js
  does the same when the source is opened directly), so adding a slide changes no other
  slide. The outer `data-slide-counter` span is only for styling.
- **Speaker notes** (optional): `<script type="application/json" id="speaker-notes">["notes
  for slide 1", "…"]</script>` before the deck-stage script.

## src/shared.css

In this order:

1. `shared/viewport-base.css`, whole. It resets every element's margin and padding (without
   it the default margins of h1–h3, p and ul push every block of a slide apart), defines the
   CSS variables every Theme CSS sets, and styles `deck-stage > section`, h1–h3, p, lists,
   `.eyebrow` / `.label`, `.subtitle`, `.caption` and `[data-slide-counter]` from them.
2. The picked system's **Theme CSS** block (`systems/<id>/design.md` § Theme CSS), whole: its
   colours, font stacks and type scale as variables, plus its signature rules.
3. Your slide CSS, each rule scoped to its slide: `.cover h1 { … }`, `[data-slide-id="s-3c4d"]
   .grid { … }`. Use the variables (`var(--accent)`, `var(--size-body)`) rather than new
   values, and stage pixels, never `vw`, `vh` or `clamp()` (the stage is scaled as a whole).

```css
/* 3. slide CSS (after the base and the Theme CSS) */
.cover { justify-content: center; }
.slide-foot { margin-top: auto; display: flex; justify-content: space-between; }
```

Entrance effects key on the active slide: `section[data-deck-active] .reveal { … }` (the
renderer marks each slide active when it captures it). See `animation-patterns.md`.

## Fonts

Keep the design system's own font links. The renderer downloads each linked stylesheet and
its font files into the font cache the first time and inlines them into `out/deck.html`, so
the finished deck opens offline; there is nothing to download or localise by hand. A family
the CSS names must be in a link, or the slide silently falls back to a system font (the
renderer reports a face that fails to load). For Simplified Chinese use only the families
the design systems name (Noto Sans SC, Noto Serif SC, LXGW WenKai, ZCOOL XiaoWei, ZCOOL
KuaiLe, Long Cang, Ma Shan Zheng, Smiley Sans Oblique): LXGW WenKai TC is the Traditional cut
and draws 真 as 眞, and Noto Sans Mono CJK SC is not served by Google Fonts.

## Images

Put the person's images in `src/assets/` and link them by relative path
(`<img src="assets/team.jpg" alt="…">`); the renderer inlines them. Keep every image, portrait
and logo the person gave; resize or crop in CSS (`object-fit: cover`), never drop one to make a
layout fit.
