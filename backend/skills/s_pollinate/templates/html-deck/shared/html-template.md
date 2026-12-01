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
<html lang="en">  <!-- keep the lang work.py init wrote from the title -->
<head>
<meta charset="utf-8">
<title>Design review before code</title>
<!-- The font links from the picked systems/<id>/design.md § Loading, unchanged. -->
<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=...&display=swap">
<link rel="stylesheet" href="shared.css">
</head>
<body>
<deck-stage width="1920" height="1080">

  <section data-slide-id="s-1a2b" data-label="Cover" data-layout="cover" class="cover">
    <p class="eyebrow">Platform engineering · Q4 review</p>
    <h1 data-nowrap>Design first</h1>
    <p class="subtitle" data-nowrap>What a quarter of early reviews changed, and what we ask next</p>
  </section>

  <section data-slide-id="s-2c3d" data-label="The finding" data-layout="statement">
    <p class="eyebrow">The finding</p>
    <h2>Most rework came from designs nobody questioned</h2>
    <p class="lead">Of 212 pull requests rewritten after review last quarter, 147 changed the approach, not the style. A thirty-minute design review would have caught them first.</p>
    <footer class="slide-foot"><span class="caption">Source: review log, 12 teams, July–September</span><span data-slide-counter><span data-slide-number="2"></span> / <span data-slide-total="2"></span></span></footer>
  </section>

  <section data-slide-id="s-4e5f" data-label="Early review halves rework" data-layout="split">
    <div class="claim">
      <p class="eyebrow">Result</p>
      <h2>Early review halved rework</h2>
      <p class="lead">Four teams reviewed designs before coding for a quarter; eight reviewed code only.</p>
    </div>
    <ul class="evidence">
      <li><strong>48% fewer lines rewritten</strong> after merge, against 9% in code-only teams.</li>
      <li><strong>2.1 days sooner to merge</strong> because the second review round went away.</li>
      <li><strong>31 minutes per design</strong> with one reviewer from outside the team.</li>
      <li><strong>No team dropped it</strong> after the trial; all four kept the rota.</li>
    </ul>
    <footer class="slide-foot"><span class="caption">Source: repository history and the trial teams' survey</span><span data-slide-counter><span data-slide-number="2"></span> / <span data-slide-total="2"></span></span></footer>
  </section>

  <section data-slide-id="s-6a7b" data-label="How a change lands" data-layout="steps">
    <p class="eyebrow">The process</p>
    <h2>Four steps from idea to merged change</h2>
    <ol>
      <li><p class="step-num">01</p><h3>Write one page</h3><p>Problem, approach and non-goals, before any code.</p><p class="caption">Out: a design</p></li>
      <li><p class="step-num">02</p><h3>Review it</h3><p>A reviewer from another team questions the approach.</p><p class="caption">Out: an agreed approach</p></li>
      <li><p class="step-num">03</p><h3>Build to it</h3><p>Code follows the design; a new approach goes back.</p><p class="caption">Out: a pull request</p></li>
      <li><p class="step-num">04</p><h3>Review the code</h3><p>Correctness and style only, so it stays short.</p><p class="caption">Out: a merged change</p></li>
    </ol>
    <footer class="slide-foot"><span class="caption">Template: the team handbook</span><span data-slide-counter><span data-slide-number="2"></span> / <span data-slide-total="2"></span></span></footer>
  </section>

  <section data-slide-id="s-8c9d" data-label="Two ways to staff it" data-layout="compare">
    <p class="eyebrow">Options</p>
    <h2>A shared reviewer rota costs less than a review board</h2>
    <table>
      <thead><tr><th></th><th>Review board</th><th class="pick">Reviewer rota</th></tr></thead>
      <tbody>
        <tr><th data-role="label">Who reviews</th><td>Five senior engineers</td><td class="pick">One engineer from another team</td></tr>
        <tr><th data-role="label">Time to a decision</th><td>3.5 days, at the weekly meeting</td><td class="pick">0.6 days, same or next day</td></tr>
        <tr><th data-role="label">Cost per quarter</th><td>240 engineer-hours</td><td class="pick">90 engineer-hours</td></tr>
        <tr><th data-role="label">What teams said</th><td>Thorough, but a queue</td><td class="pick">Fast, and it spreads knowledge</td></tr>
      </tbody>
    </table>
    <footer class="slide-foot"><span class="caption">Board: the 2025 pilot. Rota: this quarter's trial</span><span data-slide-counter><span data-slide-number="2"></span> / <span data-slide-total="2"></span></span></footer>
  </section>

  <section data-slide-id="s-a1b2" data-label="A reviewer's view" data-layout="quote">
    <blockquote><p>“We used to argue about the approach in code review, when it was too late to change. Now the argument happens on one page, and the code review is ten minutes.”</p></blockquote>
    <p class="attribution" data-role="label">Priya Raman, staff engineer, Payments</p>
    <p class="lead">Payments ran the longest trial: 41 designs reviewed, none rewritten after merge.</p>
    <footer class="slide-foot"><span class="caption">Interview, 14 October</span><span data-slide-counter><span data-slide-number="2"></span> / <span data-slide-total="2"></span></span></footer>
  </section>

  <section data-slide-id="s-c3d4" data-label="Rework fell" data-layout="metric">
    <p class="eyebrow">The number</p>
    <h2>Rework fell by almost half</h2>
    <div class="figure-block">
      <p class="big-number" data-nowrap>−48%</p>
      <p class="lead">lines rewritten within two weeks of merge, trial teams against their own previous quarter</p>
    </div>
    <ul class="breakdown">
      <li><span>Payments</span><b>−61%</b></li>
      <li><span>Search</span><b>−52%</b></li>
      <li><span>Identity</span><b>−44%</b></li>
      <li><span>Billing</span><b>−37%</b></li>
      <li><span>Code-review-only teams</span><b>−9%</b></li>
    </ul>
    <footer class="slide-foot"><span class="caption">Source: repository history, July–September</span><span data-slide-counter><span data-slide-number="2"></span> / <span data-slide-total="2"></span></span></footer>
  </section>

  <section data-slide-id="s-e5f6" data-label="What we ask" data-layout="cards">
    <p class="eyebrow">The ask</p>
    <h2>Three decisions for this meeting</h2>
    <div class="cards">
      <div class="card"><p class="card-figure">2+ days</p><h3>Make it the default</h3><p>Every change over two days starts with a one-page design and a review.</p><p class="caption">Decision: engineering leads</p></div>
      <div class="card"><p class="card-figure">2 h a week</p><h3>Staff the rota</h3><p>Each team gives one reviewer two hours a week, rotating monthly.</p><p class="caption">Decision: team managers</p></div>
      <div class="card"><p class="card-figure">Q1</p><h3>Measure it again</h3><p>Rework, time to merge and review hours, at the next quarterly review.</p><p class="caption">Owner: platform analytics</p></div>
    </div>
    <footer class="slide-foot"><span class="caption">The full trial report is linked in the meeting notes</span><span data-slide-counter><span data-slide-number="2"></span> / <span data-slide-total="2"></span></span></footer>
  </section>

  <section data-slide-id="s-0a1b" data-label="Close" data-layout="closing" class="closing">
    <h1>Start with one page</h1>
    <p class="subtitle">Next design you write, ask the rota for a reviewer</p>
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
- **Language.** `work.py init` writes `lang` from the title (`zh` for a Chinese title, `ja`,
  `ko`, else `en`); keep it when you fill the file. Change it only when the slides are in
  another language than the title: a Chinese deck carries `lang="zh"`, which drops the
  uppercase and wide tracking the Latin design uses and opens the line spacing for Chinese.
- **Layouts.** Every slide names its layout in `data-layout`; the slides above show each
  one with the markup its CSS in `shared/viewport-base.css` § 5 expects: `statement`, `split`
  (`.claim` + `ul.evidence`), `steps` (`ol` of `li`: `.step-num`, `h3`, `p`, a last `p.caption`
  for what the step hands on), `compare` (a `table`, the recommended column `.pick`), `quote`
  (`blockquote` + `.attribution`), `metric` (`.figure-block` with `.big-number` + `ul.breakdown`)
  and `cards` (each `.card`: a `.card-figure`, `h3`, `p` and a last line). kinds/deck.md § Layouts says when each fits. Mix them: a deck of one layout
  reads as a template. `statement`, `quote`, `cover` and `closing` are sparse (the fill check
  skips them); every other layout fills its slide with its own text. One-line titles carry
  `data-nowrap`. A text set at label or caption size that is neither a `.caption` nor a
  `.label` names its role, as the compare row headers and the attribution do
  (`data-role="label"`): the craft check holds an unmarked text to the body text's font floor.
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
   `.eyebrow` / `.label`, `.subtitle`, `.caption`, `.lead`, `[data-slide-counter]`, the
   `.slide-foot` line and the slide layouts (§ 5: one rule set per `data-layout`) from them.
2. The picked system's **Theme CSS** block (`systems/<id>/design.md` § Theme CSS), whole: its
   colours, font stacks and type scale as variables, plus its signature rules.
3. Your slide CSS, each rule scoped to its slide: `.cover h1 { … }`, `[data-slide-id="s-4e5f"]
   .evidence { … }`. Use the variables (`var(--accent)`, `var(--size-body)`) rather than new
   values, and stage pixels, never `vw`, `vh` or `clamp()` (the stage is scaled as a whole).

```css
/* 3. slide CSS (after the base and the Theme CSS) */
[data-slide-id="s-8c9d"] tbody th { width: 30%; }
```

The layouts and the `.slide-foot` line are already in viewport-base.css: a slide's own CSS
adjusts one slide, it does not redefine a layout.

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
