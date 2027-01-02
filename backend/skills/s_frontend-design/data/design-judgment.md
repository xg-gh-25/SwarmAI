# Design judgment

Read this before you lay out a page, a card, a poster or a slide. It is the one home of the
product's design rules; other guides point here and keep only what their own format needs.

> **A card answers a DECISION, not a query.** Show the few things that change the decision,
> give them space and one clear order, and remove every border, badge, repeated count and
> decorative tile that carries neither data nor a comparison. The rest goes behind a click.

The most common failure is to show every signal because the data is there. People read such a
page as broken even when every number on it is right (Aesthetic-Usability).

Idea and structure come before style. A new colour or typeface on the same filter bar and the
same three columns of cards is the same page. A product's own design system and the brief in
the person's words rank above this file.

Sources, named again where they apply: Laws of UX (https://lawsofux.com), Refactoring UI
(https://refactoringui.com), Edward Tufte (data-ink, small multiples), Apple Human Interface
Guidelines (https://developer.apple.com/design/human-interface-guidelines), Web Design in 4
Minutes (http://jgthms.com/web-design-in-4-minutes/). How this maps onto one product's own
screens belongs in that project's knowledge:
`cognition find --project <P> --query "design judgment"`.

## 1. What kind of page is it?

| Kind | For example | It is good when |
|---|---|---|
| **Persuade** | product page, launch page, poster, a deck's cover and key slides | its idea and its main picture belong to this subject and no other (§ 3) |
| **Operate** | tool, dashboard, list, settings | it follows the layouts people already know, and the most urgent thing is the most visible. It does not try to be unique |
| **Read** | report, document, proposal | the conclusion comes first and the thread is clear. It does not try to be unique |

Judge each page by its own kind: a deck's cover persuades, its table of results is read. When
unsure, ask what the person does there: acts on it → operate; reads to understand → read.

## 2. Four lines before the style

Only for a new work or a whole redo. Write them before any colour, typeface or layout:

1. **Who it is for**, and what they come to decide, do or believe.
2. **What they see first.**
3. **The idea, in one sentence.**
4. **How the information is organised** (by day, by urgency, as one comparison, as a route).

A change to a page that exists starts from the product's own page and keeps its elements
(check 7 d): no four lines. A small edit writes nothing.

- **An idea may be plain.** A way to organise the information is an idea: "it moves forward day
  by day", "the late boat is the biggest thing on the page". It need not be a metaphor or an
  illustration. Take the device away in your mind: if the information gets clearer, it was
  overdone and the page had become a prop.
- **Directions differ in how the information is organised**, not in colours and fonts. Three
  skins of one layout are one direction. Show each as a real first screen with the real
  content, never as a card with style names, file paths and notes on it.
- **From a reference take the mechanism, never the look.** The mechanism is how it orders,
  navigates or draws its data; the look is its colours, type, shapes and illustration. Write
  the mechanism in one sentence that someone who never saw the original could not use to
  redraw it. (A work the person asks you to match is another job: match it.)

## 3. The swap test (persuade only)

Cover the words, also those on cards and labels (an empty card is only a box), and put a
product of another trade in this page's place. If the composition and the pictures would still
serve unchanged, it is a template: go back to lines 3 and 4. A colour or a typeface alone never
makes a page belong to its subject. Never run this on an operate or read page: following a
known layout is what makes those good.

## 4. The checks before you show it

1. **Does every element earn its place?** Start from the 2-4 decisions the person makes here,
   not from the fields the data has. For each tile, number and badge ask "which decision does
   this change?"; none → remove it or put it behind a click. (Apple: deference; Occam)
   - Find the 20 % they decide on: that is the page (Pareto). Each choice you add slows them
     down, so keep the few that drive action (Hick).
   - At most about 5-7 items at the top level; group the rest. Fifteen loose fields become
     three groups (Miller, chunking).
   - The system does the work: compute the verdict, hide the machinery (Tesler). A verdict in
     one sentence beats six tiles (Prägnanz). Diagnostics never sit in the default view
     (cognitive load).
   - Show the top 3-5 and hint at the rest (Apple). Hide tabs and filters that do nothing yet.
2. **One fact, one representation.** No count above a list that shows it, no legend repeating
   labels on the data, no count plus bar plus percent. Drop a label whose value explains itself
   ("$99.00" needs no "Price:"), fold others into the value, keep them quiet. Exception: dense
   spec pages where people scan for the label. (Tufte; Refactoring UI)
3. **Erase ink that carries nothing.** Borders, fills, gradients, shadows, heavy dividers, 3-D,
   an icon on every tile. Data gets the ink: when half a card is border, background and badge, it
   has failed. A wall of boxed tiles is the same mistake at the size of the layout. Group with
   space first, then a background or a soft shadow, a border last; one boundary per decision,
   not one per field. If a container is louder than its content, strip it. Keep ink that carries
   a comparison (a reference line, an icon with a meaning), and the main picture of a persuade
   page: it is the idea. To compare N parts draw small charts on one shared scale. (Tufte;
   Refactoring UI; Apple: deference; common region)
4. **Exactly one thing stands out: the answer.** When every tile is bold and boxed, nothing
   does (Von Restorff). Build the order with weight and colour, not only size: the verdict
   normal size, bold, dark; its details the same size, light grey. Make the main thing louder by
   making its surroundings quieter. The main number is the easiest thing to read: no label or
   "TOTAL:" is bigger than it. The answer in front, context one step back, raw detail one layer deeper (Apple: clarity, depth).
   The most important thing first, the main action last, the least in the middle (serial
   position). One accent colour; a persuade page may carry a second.
5. **Compared to what? Structure before polish; space before structure.** A number with no
   reference (target, last period, a peer) is a detail, not a headline (Tufte). A crowded or
   broken-looking page usually needs space, not another box: start with too much and take away.
   Work in this order: content, line length (about 50em; do not fill the screen just because it
   is there), type, space, softer contrast (body #555, headings #333, still readable), one
   accent, pictures and identity last. On a persuade page the main picture belongs to the idea,
   so it is decided in the four lines. Take sizes from a fixed scale (4/8/12/16/24 px, three
   shadows), never by eye. (4 Minutes; Refactoring UI)
6. **Budget the space before you touch the CSS; never tune one padding at a time.** Space inside
   a group must be smaller than space between groups, or the grouping reads wrong (proximity).
   Agreeing with that does not make it true, so:
   (a) name the zones on the surface (title, thesis band, question field);
   (b) measure the top and bottom of every zone and every gap in one probe, in design px;
   (c) choose exactly two gap values (inside about 40-50 px, between about 70-110 px at 1080p)
   and write those;
   (d) assert `max(gap inside) < min(gap between)`: when it fails, no nudging will fix it;
   (e) a bottom margin over about 150 px means a zone is starved: give it the space.
   If a distance does not respond to tuning, look for `position:absolute`: its gap is container
   height minus sibling height, not its margin. Put it back in the flow first.
7. **Design for the person and the number, then let someone else look.**
   (a) Write the 2-4 questions the person comes to answer; they order and size the page.
   (b) Draw it with the amounts it will reach: about twenty entries in anything people can add
   to, long names, and none at all. A switcher that "scrolls beyond eight" has already failed.
   (c) What can be clicked shows it without a hover.
   (d) Start from the product's own page and components, and from layouts people know (Jakob),
   not from an empty canvas. When the page exists today, open it and write down every element it
   has (tabs, buttons, counts, states, what opens on a click) before you draw; each is kept
   where it is, or named to the person as moved or gone. A request for a better feel moves
   nothing: offer a new structure apart from it.
   (e) Before you show a page or a mockup, give its screenshots to the
   `ux` expert (s_expert-review); a persuade page also goes to `content-visual`. They have not
   read your intent, so they see whether the page says it. You cannot: this list, read by the
   author who then looked at hundreds of screenshots, still let a page of same-looking rows
   through.

## 5. Signs that you are going wrong, and how to measure

- **A data dump.** You are listing signals as equal tiles, or keeping a diagnostics block on
  every row "because we have the data". Ask "which decision?" and put the rest behind a click.
- **Nudging.** You are editing your second `padding`, `margin` or `bottom` because "the spacing
  is off". Go back to check 6 (a).
- **Measuring the box, not the text.** `el.getBoundingClientRect().width` of a block or flex item
  is the container's width. For the text use `const r=document.createRange();
  r.selectNodeContents(el); r.getBoundingClientRect().width`, or `scrollWidth > clientWidth`;
  count lines as `height / lineHeight`. For "no wrap" set `white-space:nowrap`, then measure; if
  it overflows, cut words first. A smaller font is the last resort: it breaks the match with the
  element's siblings.
- **Cropping an SVG blind.** `getBBox()` leaves out the stroke width and every `transform`, so a
  viewBox cropped to it cuts off real content. To find the ink, most reliable first: screenshot
  the `<svg>` and scan for pixels that are not background (convert by viewBox/px) >
  `getBoundingClientRect()` (wrong when the SVG has a fixed `width`) > `getBBox()` > transform
  maths by hand (gives impossible coordinates). For centring inside a viewBox `getBBox()` is the
  right tool; for "does it leave its container" compare client rects.
- **Padding against "too much empty space".** Compute the aspect ratio first. Under
  `preserveAspectRatio="… meet"` a figure wider than its container is already at full width: use
  the spare height as spacing. A figure narrower than its container only grows with more height.
  Cropping the margin can move the ratio away from the container and make the gap bigger. When
  filling the width needs height that is not there, lay the figure out again (stacked bands → an
  L-shape).

## 6. What a model reaches for by itself

Defaults to notice, not bans: a brief can earn any of them. If you chose one and the brief does
not say why, you did not choose it.

- **Type:** Inter, Roboto, Arial or the system font for headlines; Space Grotesk as the "bold"
  choice; one word of the headline in italic or another colour. Choose a pairing with character.
- **Colour:** indigo `#6366f1`; purple on white; blue-to-purple gradients; cream with a serif and
  terracotta; near-black with one neon accent. Let one colour own the page and a sharp accent
  punctuate it: no rainbow, no timid grey.
- **Page order:** hero, three or four feature cards, logos, quotes, prices, call to action.
- **Layout:** everything centred; N equal cards; stat cards plus chart plus sidebar; the same
  rounded card with the same soft shadow for everything.
- **Labels:** a small spaced-out capital label above every heading; 01 / 02 / 03 on things that
  are not a sequence.
- **Decoration:** stock-style people and spot illustrations, 3-D isometric scenes, frosted glass
  with no function, a coloured bar down the left of every card, emoji as icons. A simple shape
  that carries the idea beats all of them.
- **Motion:** every section fades up, every card lifts. One deliberate moment says more.
- **Sameness:** the light or dark you used last time, and three versions of one safe look.

## 7. Surfaces: read the one you are building

`data/design-surfaces.md` holds one short pattern per surface (who landed on it, why, what must
hold, what goes wrong). Read only the section you need:

| Building | Section |
|---|---|
| A chat transcript and its message box | Surface 1, Conversation |
| A lasting result beside the chat | Surface 2, Artifact / Canvas |
| A keyboard search over every action | Surface 3, Command palette |
| The frame of an app that is open all day | Surface 4, Nav shell |
| Notes, blocks, links, graph views | Surface 5, Knowledge views |
| What an agent is doing and what it made | Surface 6, Agent panel |
| A whiteboard or node graph | Surface 7, Infinite canvas |
| Any motion between states | Cross-surface, Interaction and motion |
| Interfaces an agent generates | The frontier, and F7 |
| Tokens, controls, overlays, streaming, shared state, block storage, heavy canvas | Foundation layer F1-F8 |
