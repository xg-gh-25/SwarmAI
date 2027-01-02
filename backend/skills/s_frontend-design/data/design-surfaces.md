# Design surfaces

Read on demand, from the table in `design-judgment.md` § 5: only the section of the surface
you are building. `design-judgment.md` says how to lay out a dense card; this file says what
shape a surface takes, and the foundation layer (F1-F8) how the parts beneath it are built.

World-class products arrive on their own at the same shape for the same surface. That shape is
the pattern, and following it is Jakob's Law, not a lack of ideas. Leave it only where there is
a REAL structural difference, and name that difference.

Each pattern: **convergence** (who landed on it) · **why** (the human need) ·
**invariants** (what must hold) · **anti-patterns**.

## Surface patterns

### Surface 1 — Conversation (Chat)
- **Convergence:** ChatGPT · Claude · Open WebUI · LibreChat — a bottom-anchored
  streaming transcript, message-level affordances on hover (copy/edit/regenerate/
  branch), a model/agent selector that doesn't crowd the composer, a composer that
  grows with content but never eats the transcript.
- **Why:** conversation is ephemeral + linear; attention lives at the newest token
  (bottom). Affordances must be reachable but invisible until wanted (Tufte
  deference).
- **Invariants:** (1) bottom-pinned by default, and the pin SURVIVES reflow (a panel
  opening beside chat, a tab switch, streamed growth) — never jump to top. (2) The
  transcript is a projection of ONE authority (a store / state machine), never a
  second copy that can disagree. (3) Per-tab state (count / draft / scroll pos) lives
  in the per-tab container, not a component `useState` or module global. (4) Message
  affordances appear on hover, one row, no reflow. (5) Streaming has a visible,
  honest state (thinking / streaming / done) driven by the real state machine, not a
  frontend guess.
- **Anti-patterns:** a spinner driven by a frontend boolean that drifts from backend
  truth; affordances in an always-visible button bar (chrome noise); a fat-header
  model selector; losing scroll position on any layout change.

### Surface 2 — Artifact / Canvas (durable output beside the chat)
- **Convergence:** ChatGPT Canvas · Claude Artifacts · Bolt.new preview · Cursor
  composer — all MOVE the durable produced thing OUT of the chat stream into a
  persistent side surface. Chat = conversation; side panel = the artifact you
  review, edit, iterate.
- **Why:** separate the ephemeral (dialog) from the durable (deliverable). A produced
  artifact needs full-width review and must not be washed away by streaming; but chat
  stays the primary column.
- **Invariants:** (1) chat stays primary; the artifact panel is secondary +
  clampable (never starves chat below a healthy min width). (2) The panel is a
  projection of a persistent store, not a copy (single authority). (3) Open/close
  NEVER destroys the artifact — collapse ≠ delete; a dismissed artifact is one click
  from return, content + outputs intact. (4) Exactly ONE "current" artifact; the rest
  addressable / re-openable (an outputs list). (5) The panel signals its ORIGIN
  ("this spouted out of the conversation") so the spatial relationship reads.
- **Anti-patterns:** a modal that blocks chat; a tab switch that loses artifact
  content; two authorities (panel keeps its own drifting copy); an ✕ that reads
  "destroy" when the behavior is "collapse" (semantic mismatch); two stacked bars at
  equal weight reading as "two headers" instead of shell > file.

### Surface 3 — Command Palette (keyboard-first action surface)
- **Convergence:** VSCode (⌘⇧P) · Raycast · Linear · Zed · Superhuman — one
  fuzzy-searchable modal, the SINGLE entry to every action, recent/contextual on
  top, keyboard-navigable, showing each action's shortcut (so it TEACHES its
  accelerators).
- **Why:** power users hate hunting menus; a palette collapses an unbounded action
  space into one search box (Hick's Law) and progressively teaches shortcuts.
- **Invariants:** (1) ONE consistent invocation (a global chord), same everywhere.
  (2) Fuzzy match on action NAME, ranked by recency + context. (3) Each row shows its
  shortcut. (4) Fully keyboard-drivable (never forces the mouse). (5) Dismiss is cheap
  + non-destructive (Esc / click-out).
- **Anti-patterns:** a palette only some views expose; mouse-only; no shortcut hints
  (misses the teaching value); slow/janky filtering (must feel instant or users
  revert to menus).

### Surface 4 — Nav Shell / Workspace chrome
- **Convergence:** VSCode (activity bar + collapsible side panel + editor + bottom
  bar) · Linear · Grafana · Slack — a thin persistent nav rail, a collapsible
  contextual sidebar, a dominant content area, a slim status/utility bar. Density is
  HIGH but hierarchy is strict.
- **Why:** a workspace is open all day; the frame must be dense yet calm. Rail =
  muscle memory (fixed positions), sidebar = context, content = where work happens,
  status bar = ambient (never demands attention).
- **Invariants:** (1) nav rail = stable positions; icons + tooltip, not a fat labeled
  menu. (2) Sidebars collapsible; content area is the protagonist (Apple deference).
  (3) High density OK IF hierarchy is strict — ONE thing dominant per zone (Von
  Restorff), the rest ambient (Grafana is the master of dense-but-calm). (4)
  Status/ambient info in a slim bar, never a toast-storm or modal. (5) State (which
  panel open, widths) persists per user.
- **Anti-patterns:** everything equal-weight (dense AND flat = "broken"); modal
  interruptions for ambient info; a nav that reflows/reorders (destroys muscle
  memory); sidebars that can't get out of the way.

### Surface 5 — Knowledge views (block editor · graph · backlinks)
- **Convergence:** block editor (Notion · AFFiNE · AppFlowy — everything is a typed,
  draggable, slash-created block); graph/backlink (Logseq · Obsidian — bidirectional
  links + graph view + daily-note capture); docs+canvas fusion (AFFiNE — one store,
  two projections).
- **Why:** knowledge work is non-linear — you link, transclude, re-view the same node
  many ways. A block model makes structure manipulable; backlinks make the graph
  navigable without manual filing.
- **Invariants:** (1) typed blocks with a slash-command creation menu; drag to
  reorder. (2) Bidirectional links — creating A→B surfaces B's backlink to A
  automatically. (3) ONE content store, MULTIPLE projections (doc / graph / canvas) —
  never divergent copies. (4) Low-friction capture (daily note / quick-add) separate
  from organization.
- **Anti-patterns:** a monolithic text blob (no manipulable structure); manual-only
  filing with no backlink/graph; divergent copies per view.

### Surface 6 — Agent panel / tool-call & run visibility (AI-native)
- **Convergence:** Claude/ChatGPT tool calls · Cursor/Windsurf · OpenHands · Continue.dev —
  the agent's actions render as a typed stream (intent + status + result, detail on click);
  a finished phase folds to one line with its counts, and the answer stays outside the fold.
- **Why:** trust needs legibility, but a long turn makes far more process than answer. Weight
  follows the person's current question, not the volume: *did it understand me?* → *where is it
  now, what comes next?* → *is the result good?* → *how did it get there?* (on demand only).
- **Invariants:** (1) the agent's own words stay visible and mark the phases; text and tool
  calls never look alike. (2) A tool call is one light row: the tool's real name, its object.
  (3) Only what needs the person gets a card and the alert colour; an error the agent
  recovered from is not marked. (4) Sub-agents running together share one panel, each with its
  own stop. (5) Files, documents and live status are each shown once. (6) Nothing already
  shown moves or vanishes while a turn streams. (7) Fold, never delete.
- **Anti-patterns:** a raw log as the main view; every finished step a bordered card; one block
  for a whole turn; pending stages or `0/N` as progress; a stop button that does nothing.

### Surface 7 — Infinite Canvas / Whiteboard (spatial surface)
- **Convergence:** tldraw · Excalidraw · Figma · Penpot — an infinite pannable/
  zoomable surface; shapes as first-class objects; a selection model with handles; a
  state machine driving tool modes; plugin/shape extensibility.
- **Why:** spatial thinking (diagrams, boards, node graphs) needs a canvas, not a
  document. tldraw's core lesson: the whole thing is a STATE MACHINE (idle → pointing
  → dragging → resizing …) — get that right and interactions compose; get it wrong
  and you have edge-case hell.
- **Invariants:** (1) infinite pan/zoom with a stable coordinate model; viewport ≠
  document space. (2) shapes are typed, addressable objects; selection has handles.
  (3) tool modes are an explicit STATE MACHINE, not a pile of boolean flags. (4)
  extensible shape/tool registry. (5) measure geometry at the RIGHT time (post-layout
  / post-webfont), not at construction.
- **Anti-patterns:** boolean-flag soup instead of a state machine; measuring
  `getBoundingClientRect`/cell size before layout/fonts settle; verifying geometry on
  jsdom (it has no layout — only a packaged build + real machine proves it).

### Cross-surface — Interaction & Motion (applies to all)
- **Convergence:** Framer Motion · Linear's micro-interactions · Apple HIG motion —
  motion communicates CAUSALITY and continuity (where did this come from, where did
  it go), it is not decoration.
- **Invariants:** animate to show relationship (a panel eases open FROM its origin);
  respect `prefers-reduced-motion`; keep durations short (120–250ms for UI, not
  showy); never animate the thing the user is trying to read WHILE they read it.
- **Anti-pattern:** motion as flourish (temporal chartjunk); janky transitions from
  unthrottled reflow (throttle with rAF + memoize).

### The frontier — Generative UI (watch, don't adopt yet)
OpenUI · Hue · Open Design · thesys — the bet that agents will GENERATE UI directly
(a spec/intent → a rendered interface) rather than a human hand-coding each screen.
The pattern to watch is "design-system-as-constraint for generated UI" — the
generator is only as good as the token/component system it's constrained by. Early
and unproven; named so a future strategy call has the reference, not adopted now.

---

## Foundation layer (the mechanisms BENEATH the surfaces)

The reusable parts every surface is built ON — token architecture, the interactive-primitive
contract, declarative a11y, cross-surface state binding, block storage, sandboxed
generative UI, and heavy-canvas rendering. Source-verified across 32 world-class
open-source products (IBM Carbon · Ant/TDesign · React Aria · Zag/Ark UI · Base UI ·
Headless UI · USWDS · OpenHands · Continue.dev · Appsmith/ToolJet/Budibase · AFFiNE ·
Logseq · Focalboard · OpenUI · Penpot …).

### F1 — Token architecture: derive, don't hard-code
Color/elevation/theme is a DERIVED, contextual token system, not per-component hex.
Three convergent mechanisms: **(1) Seed→Map→Alias** — a tiny seed set (accent, radius,
base spacing/font) is expanded by algorithm functions into map + alias tokens, so
dark / compact / high-contrast are *algorithms over one seed*, not parallel
hand-authored stylesheets (Ant Design v5). **(2) Two-layer indirection** — authoring
alias → runtime CSS custom property (`var(--x)`) with semantic background LAYERS
(page / container / component) + per-state hover/active variants, so theme is a single
`:root[theme-mode]` attribute swap with zero recompile and zero component branching
(TDesign). **(3) Contextual elevation stepping** — a `Layer` wrapper auto-steps an
elevation counter on nesting (level 0→1→2 via a `useLayer()`-style hook) so a nested
surface picks the correct stepped background for its depth WITHOUT knowing its own
context; paint is decoupled from depth-tracking via an opt-in `withBackground` prop
(IBM Carbon). **(4) Fail-closed contrast gate** — a validator resolves token refs and
computes REAL WCAG contrast on resolved text/bg pairs, blocking ship on <4.5:1 —
correctness is a program-gate, not a prose checklist (Hue). *Anti-pattern:* per-component
hard-coded color; parallel hand-authored dark/light stylesheets; contrast "checked by eye."

### F2 — Headless primitive contract: state-hook / behavior-hook / prop-getter
Push "projection of ONE authority" DOWN to the component-primitive level. Every
interactive primitive splits into a platform-agnostic **STATE authority** (a statechart
/ state-hook that owns truth with no DOM/ARIA) and a thin **BEHAVIOR layer** that only
PROJECTS that state into spreadable DOM prop-getters whose handlers call back into
state actions (React Aria `useX`; Zag `connect(service, normalizeProps) → api.getRootProps()`).
ALL aria/focus/keyboard live in the machine and cannot drift per-render. Two sharpenings:
**(a) one unified activation event** carrying a `pointerType` discriminator
(mouse|touch|keyboard|virtual) absorbs device quirks (touch-before-emulated-mouse dedupe;
drag-off clears pressed unlike CSS `:active`; virtual/screen-reader clicks via
`detail===0`) so `onClick`/`onKeyDown`/`onTouch` are never wired separately (React Aria).
**(b) dual state channel** — every state exposed BOTH as a CSS-targetable `data-*`
attribute (`data-open`, `data-selected`, `data-enter/leave`) AND a JS render-prop/slot
value, plus one polymorphic `render`/`asChild` escape hatch — so styling never
re-derives state and consumers restyle inner parts without forking (Base UI · Headless
UI · Ark UI). *Anti-pattern:* aria/keyboard logic scattered in render; separate
click/key/touch handlers; CSS re-deriving open/selected from props.

### F3 — Overlay focus-ownership contract + exit-animation lifecycle
An overlay/panel owns an explicit ACCESSIBILITY focus contract distinct from visual
layering (the motion rule above covers neither). On open: **trap focus** (skipping to
the panel), and mark the obscured shell `aria-hidden`/`inert` so keyboard + assistive
tech cannot wander into content the user can't see. On close: **restore focus** to the
invoking element, and run the exit animation as an explicit lifecycle state
(`data-closed`/`data-leave` + a "still mounted while animating out" phase) so the node
isn't yanked mid-transition (USWDS modal · Base UI · Headless UI transitions).
*Anti-pattern:* an overlay that leaves focus in the hidden shell; unmounting on close
before the exit animation finishes; visual dimming without AT-level hiding.

### F4 — Streaming as a SEPARATE ephemeral event class, reconciled into the durable authority
Split live streaming into TWO event classes with explicit reconciliation instead of
mutating one buffer: an **ephemeral** stream delta (may be reasoning-only, may be
revised) and the **durable** authoritative event that SUPERSEDES it via ordered
text-segment matching. The UI renders the ephemeral for liveness, then swaps to the
durable without a from-scratch re-render or a double-render (OpenHands
action/observation stream · Continue.dev). Two recipes that make "never diverge" hold:
**(a) sender-scoped deltas** — each delta is tagged with its producer so a sub-agent's
live tokens are never concatenated onto the main agent's final event (Continue.dev).
**(b) tense-template status** — each tool/action declares its state as `wouldLikeTo` /
`isCurrently` / `hasAlready` so the step's live label derives from an explicit lifecycle,
not a guessed boolean (Continue.dev). *Anti-pattern:* one mutable buffer that both
the live stream and the final authority write to (they drift; the classic reconcile
race); a frontend boolean guessing "done" instead of a durable event marking it.

### F5 — Cross-surface state as a reactive named-entity binding graph
Model cross-surface state as ONE global named-entity DataTree where any node publishes
a typed namespaced state (`entityA.field`) and any other surface references it by
`{{...}}` dot-path. Evaluation is **topologically sorted** with **first-class cycle
diagnostics** (a reference cycle is a named, surfaced error, not a stack overflow)
(Appsmith · ToolJet · Budibase binding models). *Anti-pattern:* ad-hoc prop-drilling
between surfaces; a cycle that manifests as an infinite render instead of a diagnostic.

### F6 — "One store, many projections" as a DATA MODEL, not an aspiration
Four convergent storage recipes make the knowledge-view law (Surface 5) concrete:
**(1) projection membership + geometry ON the node** — each block/node stores which
views it belongs to + optional `xywh`, so doc / graph / canvas are render-time FILTERS
(switching view ≠ migrating data). **(2) fractional-index ordering** — order is a
between-keys fractional index so reordering is a single-node write, not a re-index of
siblings. **(3) param-only view records** — a "view" is just a stored set of filter/
sort/group params over the shared store, not a copy. **(4) type→builder registry** —
a node's `type` maps to a renderer via a registry, so new block/view types are
additive (AFFiNE/BlockSuite · Logseq · Focalboard · Vikunja). *Anti-pattern:* a
separate table per view; integer position columns re-written on every reorder;
divergent copies per projection.

### F7 — Generative UI: sandbox + hydrate, never inject
LLM-generated (untrusted) UI code renders as a durable artifact inside a **cross-origin
sandboxed iframe**, hydrated via `postMessage`, NEVER injected into the host DOM. All
inbound events cross the message boundary; the host stays isolated from generated code.
Pair with a **select-then-refine editing loop** (select a rendered element → refine
just that region) rather than regenerating the whole surface (OpenUI). *Anti-pattern:*
`dangerouslySetInnerHTML` of model output into the app; regenerating the entire artifact
for a local edit.

### F8 — Heavy canvas: tiled invalidated raster path decoupled from the node model
When a canvas/output surface gets heavy (many artifacts/shapes), the render path is a
projection of the addressable node tree onto a **TILED, cached RASTER surface** rendered
by a dedicated engine, with a `region→node` index so only invalidated tiles re-paint.
The addressable model (selection, hit-testing, edits) stays separate from the raster
cache (Penpot). *Anti-pattern:* re-painting the whole canvas on any change; coupling
hit-testing to the raster layer.
