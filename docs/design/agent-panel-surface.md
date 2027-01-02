---
title: The agent panel in the chat — how a turn is drawn
created: 2027-01-02
updated: 2027-01-02
status: active
---
# The agent panel in the chat

SwarmAI's own rules for a chat turn: groups, tool strips, the Agents panel, the pipeline inside
the turn, the ending, the spacing. They were kept in the design skill until 2027-01-02 and are
moved here word for word, since they describe this product and not every agent panel. The
general pattern is Surface 6 of `backend/skills/s_frontend-design/data/design-surfaces.md`;
"Check 4" below is check 4 (one thing stands out) of `design-judgment.md` beside it.

### Surface 6 — Agent panel / tool-call & run visibility (AI-native)
- **Convergence:** Claude/ChatGPT tool calls · Cursor/Windsurf agent loop ·
  OpenHands · Continue.dev — the agent's actions (tool calls, file edits, terminal
  runs, sub-agent spawns) render as a legible, typed STREAM, each action showing
  intent + status + result, expandable for detail. Chat products already fold a
  finished REASONING phase behind one line (e.g. ChatGPT's "Thought for Ns") and keep
  the answer outside it; this surface extends that fold to finished WORK segments,
  each summarized in counts on one line.
- **Why:** an autonomous agent is opaque by default; trust requires legibility. A
  typed action stream turns an opaque loop into an auditable one. But legible is not
  equally visible: a long turn produces far more process than answer, and if visual
  weight follows volume, the machinery buries the two things the user came for —
  where the work stands, and what it produced.
- **Attention moves across the turn — weight follows the user's current question,
  not the data volume.** Over one turn the user tends to ask four questions in order,
  and the surface re-ranks itself for each:
  1. *Did it understand me?* (align) — the agent's restatement of the ask leads, as
     plain text with no label. This is the cheapest moment to correct course. No
     restatement → nothing is promoted in its place (never a thought, never the run's
     stored requirement).
  2. *Where is it, and what is it doing now?* (delegate) — position in the plan plus
     the one current action lead; finished steps and tool detail recede.
  3. *Is the result good?* (accept) — once done, the result dominates and the whole
     process collapses above it.
  4. *How did it get there?* (retro) — on demand only: the user drills plan stage →
     segment → step. Nothing at this depth is in the default view.
- **Invariants:** (1) **The first level is decided in ONE place by ONE rule.** A turn
  reads `THOUGHTS → restatement → WORKED → note → WORKED → … → RESULT`. The thoughts
  before anything was written or called are the receipt ("it got my message"): their
  own group, in full while streaming, kept first and folded after. The text before
  the first call is the restatement (plain text, no label, never a thought or the
  run's stored requirement). Each note the agent writes between calls is first level,
  between two WORKED groups, never folded — the note IS the phase boundary, so a long
  turn folds into a readable list of phases, not one 90-step block. A thought never
  opens or closes a group. (2) **Four kinds of group, three textures inside.** Groups:
  `THINKING` / `THOUGHTS · N`, `WORKING` / `WORKED · N steps · N commands · time` (one
  per phase), a pipeline stage, and `RESULT` (the only one not foldable; absent when
  the turn made no calls). Every other group header is the toggle, opens and closes
  in place, and states counts — never a file count (files are counted once, on the
  output card). Inside a group: thoughts (dim italic; one line once settled, open for
  all of it), tool calls as **light strips**, sub-agents in an **Agents panel**. Text,
  strips and panels must never look alike. (3) **A tool call is one light strip.** A
  fixed-width column with the tool's OWN name (Read · Edit · Bash · Grep · Agent · an
  MCP tool's name without its `mcp__` prefix — never a translated verb, a category or
  "Explored"), the object starting on one vertical line (a path: dim directory, the
  file name whole; a command without its leading `cd` / `export` / timeout wrapper; a
  heredoc cut at its marker; long ids cut), a right-aligned time column. The hover
  is the full object, from the stored redacted display copy, so history shows the
  whole command too. Only identical input (`Bash ×2`) or adjacent Read / Grep / Glob
  merge. (4) **No failure marks.** A call that returned an error looks like the others
  and shows the error when opened: most failures are the agent's own (red first, a
  rejected submit resent) and need nothing from the user. Only what needs the user
  becomes a first-level card in place — a question, a permission (with the exact
  action), an escalation, a failure the agent could not resolve (what failed, what it
  tried, the decision needed). Color and the one accent tag are for those cards only.
  (5) **Sub-agents that run at the same time share ONE Agents panel**, placed at the
  first spawn even when calls come between the spawns: header `⟳ N running · ✓ N
  done · Stop all`; each row its whole task (wrapped, never cut), time, tool count, and
  its own ✕ that stops only that agent; while running, a second line `→ <tool>`.
  (6) **The pipeline lives inside the chat turn.** The work before the run (reading the
  ask, calling the skill, creating the run) stays above a `Pipeline started · <profile>`
  divider. After it, only stages that STARTED, each one group (`✓ BUILD · stats ·
  time`, the running one `● DELIVER · stats · next: REFLECT`); no pending stages, no
  ○, no `k/N`. A stage that runs again is the same group with `round N`; a gate is one
  verdict row with its earlier rounds' verdicts; a run that stopped mid-way says
  `Stopped at X`. A direct run (a code change in its own worktree) is not a pipeline:
  none of this, and no run-summary card. (7) **The ending follows decision priority:**
  `RESULT → machine run status → action required → one output card → folded assumptions
  → proposed-next-step chips` (omit empty slots). The machine status keeps only trusted
  run facts above its disclosure when Result already explains the work. Action means an
  unresolved gate or not-landed cause; self-answered decisions and open assumptions
  sit in a folded `Assumptions to verify` disclosure beside the proposed next steps. One
  output card, two sections at most: code changes (from the backend's per-turn diff only —
  machine-written logs, context files and deliverable copies excluded) and deliverables
  (what the turn produced, plus a run's documents — listed only there). The answer never
  re-lists them. (8) **Two coordinated streaming signals are by design:** the header pulse
  says this message is live; the tail bee shows activity versus a quiet/resting stream.
  They must agree on the same state, and no third spinner/pill is added. A running strip,
  ⟳ and WORKING are static marks; scrolled up shows only `↓ Back to latest`. (9) **Breathing room is two steps:** 28px
  between zones, at most 10px inside one, 2px between strips — measured as
  min(between) > max(inside) on real data, never eyeballed. (10) **Nothing changes
  shape on the spot.** While a turn streams the zone list only grows: no zone already
  shown moves, folds, vanishes or remounts when the next block arrives; a finished
  group folds only 2s (the fold linger) after it ends. Verify by replay, not
  reasoning: stream a turn into the real view one block per frame with the clock
  frozen.
- **Principles (each names the decision it serves):**
  - **One focus at a time** — Check 4 applied across time: the live phase while
    working, the result once done, and a card that needs the user above both.
  - **Progress is what is running and what comes next, not effort spent** — the
    running stage says `next: X`; an upfront list of pending stages is noise that
    goes stale.
  - **A folded group says its size, the body says what** — counts and time on the
    header; file names and summaries one click down; what the turn produced is on the
    output card.
  - **The agent's words are first level** — a note between calls is the conclusion of
    one phase and the plan of the next: it stands between groups, at body size.
  - **One fact, one representation** — one place for file counts and one for run
    documents. The header pulse and tail bee deliberately show different facets of the
    same streaming state; any third indicator, or two indicators that disagree, costs trust.
  - **Color only for what needs action** — when every recovered failure is red, the
    one failure that needs the user stops standing out.
  - **Fold, never delete** — the process stays auditable (phase → strip → detail):
    collapsed by default, never removed.
- **Anti-patterns:** raw log dump as the primary view; a box inside a box (a lane
  around the turn, a card around the pipeline); every finished segment a bordered
  card at equal weight; one WORKED block for a whole turn; a note folded into a group
  or used as a group title; a thought starting a group; tool calls that read like
  narrative text, or text that reads like a tool call; a translated verb or category
  ("Explored", "Ran") instead of the tool's name; a failure mark on a call the agent
  recovered from; a sub-agent drawn as one more strip, or parallel agents split into
  several panels; a stop button that does nothing; the pipeline swallowing the work
  before it, a checklist of pending stages, `0/N`; a pipeline block or summary card
  for a direct run; a file count on a group header; two cards for "what this turn
  produced"; the same file listed in the answer, the card and a chip row; a second
  spinner or a floating Thinking pill; zones packed tight with no breathing room; a
  zone that folds, vanishes or remounts the instant the next item arrives.
- **The tell:** you are giving finished work the same border and weight as the work
  in progress, or the tool rows are what the eye lands on first. Ask which of the four
  questions the user is asking right now, and give weight only to the answer to that
  one.
