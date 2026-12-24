---
title: Welcome screen v2 — one brand, one queue
date: 2026-10-24
created: 2026-10-24
updated: 2026-12-24
project: SwarmAI
status: accepted — mockup approved 2026-10-24
---

# Welcome screen v2 — one brand, one queue

The new-chat Welcome screen (`desktop/src/pages/chat/components/WelcomeScreen.tsx`)
is the starting point of a new conversation. v2 keeps the SwarmAI logo and slogan,
shows what is waiting for the user, and nothing else; someone new also gets three
sentences to begin with (§ Starters for someone new). Mockup agreed 2026-10-24
(honeycomb brand, light + dark).

## Problems with v1

1. **Two "Needs You" numbers.** Left nav pill = `/api/attention` blocking+review (8);
   Welcome "4 pending" = `/ddd/brains` attention counted per brain, governance
   items excluded.
2. **Brain pulse duplicates the left nav** (9 brains, tier bar, "edited 2d ago").
3. **A third to-do list.** The P0/P1 focus list re-ranks `.context/MEMORY.md` Open
   Threads; it showed stale items as red P0s.
4. **Two click meanings.** A focus item sent its raw title at once; a Working item
   only filled the input.
5. **Wasted backend work.** `/system/briefing` computed signals, hot news, job
   results and SQLite todos that nothing reads; ~28 s cold, on its own pool.
6. **No cache.** `BrainHomeView` and the briefing fetched in a bare `useEffect`, so
   every new tab recomputed the brain gallery (0.4–3.8 s) and never saw Brain Hub's
   invalidation.
7. **Layout jumps.** Three async blocks inside a vertically centred column moved
   the whole page each time one arrived.
8. **Off-system visuals.** Hand-written px sizes, `font-bold`/`font-medium`, emoji,
   hard-coded hex and Tailwind palette colours, and a cyan→purple slogan gradient
   unrelated to the amber honeycomb logo.

## Design

**Content, top to bottom** — top-aligned, inside the shared `chat-column`:

- Logo (`/swarm-avatar.svg`), wordmark `SwarmAI` (display 20/600), slogan
  "Grow your **Brain**. Deliver **Anything**." (heading 14; only the two key words
  carry the brand gradient).
- **Needs you** card: count + up to 3 rows. Each row (`NeedsYouRow`, shared with the
  overlay; revised 2026-10-24, see "Needs you rows") fills the chat input or sends
  now. "N more" expands in place; "Open all" opens the Needs You overlay.
  Empty queue → one calm line. A failed read → the section is hidden (the screen
  must still work as a chat start).
- A faint honeycomb pattern behind the hero, radially masked; a few cells light
  once on mount (~1.1 s, then still; off under `prefers-reduced-motion`).
- **The bee** (added 2026-10-24, mockup approved at 3.6 s with hover): the same
  drawing as the streaming bee (`BeeGlyph`), but it LANDS — the streaming bee never
  lands (a running turn); this one flies in once (3.6 s: soft start, slow approach,
  a short hover, touchdown) and settles on the logo's top-right corner (ready).
  Hovering the landed logo sends it on one 2.6 s lap; hovering mid-flight does
  nothing. Reduced motion, a hidden tab (zero width) or no Web Animations: it just
  sits on the logo. Once landed nothing animates. Geometry is pure
  (`welcomeBee.ts`: Catmull-Rom waypoints in logo coordinates, re-sampled by arc
  length); the flight is a WAAPI `transform` animation — no CSS offset-path.

**One source for the queue.** The Welcome card reads `overlayQuery.needsYou()`
(react-query key `['overlay','needs-you']`). `useAttentionQueue` (the pill's 30 s
poll) moves onto the SAME query with `refetchInterval: 30s`, so the pill, the
overlay and the Welcome card share one cache and always show the same number.
Count = `counts.blocking + counts.review`, the pill's formula.

**Brand colour.** Amber from the logo, used only on the Welcome screen and other
brand touchpoints; app-wide buttons and selected states stay `--color-primary`.
Tokens (per theme, in `index.css`): `--color-brand`, `--color-brand-strong`
(text-safe), `--color-brand-hi`.

**Visual system.** `WelcomeScreen.tsx` joins `navVisualSystem.test.ts` `FILES`
with `KNOWN` staying `{}`: type steps only, weights 400/600, theme tokens only, no
emoji.

## Needs you rows (2026-10-24)

Gawan: the rows should work like a reply's Next steps, "N more" should expand
with a limit, and everything shown or sent must be readable by the user, not
only by the agent.

**What the backend writes** (`core/attention_authority.py`, the one source for the
card, the overlay and the agent's SENSE list). Every item carries:
- `title`: what is needed of the user ("Resume or drop a pipeline run you
  stopped", "A scheduled job keeps failing and was paused").
- `summary` (new): which thing it is, one line (the run's requirement, the job
  name and failure count, the note's text without its `[tag]`).
- `dispatch.message`: the prompt in the user's voice. The ask first (it asks the
  agent to answer in plain words), then readable facts ("What it was for: …",
  "Proposed note: …", "Examples: …"), then ONE closing `References:` line with the
  ids an agent needs (run id, owner session, proposal id, job id). Built by
  `_prompt`; empty facts are dropped.

Before, the injected message lost the context: a cultivation proposal sent only
its 80-char title (no id, no text), a paused run had no requirement or owner
session, a job pasted its raw last_error, and titles used internal terms
(Circuit-broken, CLASS_B, L1 rule, CODE GATE, `[decision]`). Governance titles now
name the mistake from the class (`_CLASS_HUMAN`) because the producers'
`proposed_rule` is often a template; that text still goes into the prompt, with up
to 3 evidence examples. The copy is English, shown as the backend wrote it (no
frontend translation, Gawan's call).

Limit: a cultivation note's own text is agent-written and is shown as written
(rewriting it would need an LLM call on the read path); its prompt asks the agent
to explain it in plain words first.

**Row actions** (`components/layout/NeedsYouRow.tsx`): click the text = the prompt
goes into the chat input, focused, not sent; ↑ = sent now. The Welcome card
injects into this tab's input (`dispatchInjectChatInput`); the overlay goes through
`dispatchPrompt(prompt, { autoSend })`, landed by `injectDispatchedPrompt`, the one
place that decides fill vs send (only an explicit `autoSend: true` sends).

**"N more"** expands the list in place, capped at `max-h-[290px]` (about 5 rows)
and scrolling inside the card, and collapses again.

**Open:** a paused run with an open owner tab could switch to that tab instead of
starting a new chat; not done (every source behaves the same for now).

## Starters for someone new (2026-12-24)

A new user's empty chat said only "Nothing needs your decision right now": nothing showed
what Swarm can do. Under the Needs you card, someone new now sees three starters.

**Who sees them.** Fewer than 5 chats (`NEW_USER_CHATS`). The count is the length of the
session list ChatPage already loads and refetches after every turn (react-query key
`['chatSessions', 'default']`); the screen only reads that cache and requests nothing. A
session is stored with its first message, so an empty tab is not counted. Not loaded, or
its read failed: nothing shows. From the 5th chat on the screen is the calm one above.
Limit: the list also holds sessions no person typed in (a channel conversation, a Bot's
research), so someone who sets those up first loses the starters earlier; and it holds the
chats there are now, so someone who deletes their history down to fewer than 5 sees the
starters again. Remembering "has had 5 chats" would need a store of its own, which three
quiet cards do not justify.

**What a click does.** The sentence goes into this tab's input, focused, after anything
already typed (`append`), and is never sent; it ends where the person completes it. The
button is `ChatStarter`, shared with the Swarm Out tab's welcome.

| Starter | What answers it on a fresh install |
|---|---|
| Understand a project | the file tools every chat has |
| Work with a document or link | `Read` and `WebFetch`, which every chat has; `s_pdf`, `s_docx`, `s_xlsx` for the formats |
| Keep track of a task | `s_radar-todo`; the ToDo shows in the left nav's ToDo |

**Rejected:** "Every weekday at 9:00, …" (a scheduled task) as the third. The job
scheduler runs only in `daemon` and `hive` mode (`main.py`), so on the Windows and Linux
desktop apps the job would be created and never run. It can come back once the scheduler
runs there; a starter that depends on the platform was not worth a second wording.

**Where they sit.** After the card has landed (or failed), so Needs you comes first and
the starters do not move under the pointer. Three across in a normal column, fewer per row
as the Canvas narrows it. In a window up to 700px high each sentence is one line, so all
three fit above the input at 1024×640, with the account banner and one Needs you item; with
more items they are reached by scrolling this screen (what waits on the person comes first,
and the hero stays as it is for everyone), and the input never moves. The whole sentence is
the button's tooltip.

**No account connected.** The banner stays the one call to action. The starters show, and
their one hint ("Fills the input, never sends") promises nothing about a reply.

## Deleted

- `BrainHomeView.tsx` + test (Brain Hub stays in the left nav).
- The focus / Working / Learning sections and `pages/chat/components/briefing/`.
- `systemService.getBriefing` / `dismissFocus` and their types; ChatPage's
  auto-send `handleFocusClick` and TabView's `onFocusClick` prop.
- Backend `GET /system/briefing`, `POST /system/briefing/dismiss`, their cache and
  background refresh, and the `briefing` executor pool.

## Kept on purpose

- `core.proactive_intelligence.build_session_briefing` (the session-start prompt
  briefing) is a different function and is untouched.
- **Follow-up done (2026-10-24):** `build_session_briefing_data` and everything
  only it used are deleted too — `_extract_working_items`, `_extract_jobs_summary`,
  `_tail_read_lines`, the report/heading/media helpers, `get_focus_keywords` (only
  test mocks referenced it), and the notify-job `source: briefing` Slack formatter
  (`jobs/executor._format_briefing_slack_message`; no system or user job used that
  source). The Signal Digest Slack path and `select_signals` stay.

## Acceptance tests

- Welcome count equals the attention query's blocking+review; at most 3 rows.
- Clicking a row opens `show-needs-you` and sends nothing.
- Rendering the Welcome screen issues no `/system/briefing` or `/ddd/brains` request.
- Pill and Welcome card read one query key (one request for both).
- `navVisualSystem` ratchet stays `{}` with `WelcomeScreen.tsx` in `FILES`.
- With 0 or 4 chats the three starters show; with 5 or more, while the count or the card
  is loading, or when the count cannot be read, they do not.
- A starter's click fills the input, keeps what was typed and sends nothing (real
  `ChatInput`); the first-run walk (`first-run-setup-q8rx`) does it from the keyboard, in
  the regular and the compact window.
- Each test is mutation-checked: revert the fix, the test goes red.
