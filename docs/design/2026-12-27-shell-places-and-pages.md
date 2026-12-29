---
title: The shell, its places, pages and light
created: 2026-12-27
updated: 2026-12-27
status: active
---
# The shell: places, pages and the light

Status: in force. Code: `desktop/src/components/layout/` (navTable, LeftNav, OverlayHost,
pageBar, SwarmFlow), `desktop/src/pages/chat/components/ChatHeader.tsx`, `index.css`.

## Why

The left nav had 16 entries, each a card that opened a panel over the chat. A person had to
know which internal part answers a question ("is it Library, C&M or Brain Hub?"), and nothing
showed how the parts belong together.

## What it is

- **A place answers one question.** Needs You (what waits on me), All Chats (what did we talk
  about), Outputs (what was made), Swarm Out (what works elsewhere), Bots (what works by
  itself), Brain (what Swarm knows), Settings. A place holds one or more **surfaces**, its
  tabs. A new surface becomes a tab; the nav does not grow.
- **Every surface keeps its id.** Deep links, `ui_action` and chat links open a surface and the
  place follows (`navTable.SURFACES`). `pipeline` opens in Swarm Out, `jobs` inside Bots.
- **A page takes the whole row.** Its bar replaces the tab strip in the place's own colour, so
  a page never reads as one more chat; "Chats" leads back and says how many chats work or
  wait. The chats stay mounted behind it, hidden with `visibility`, so coming back costs
  nothing.
- **Talking happens in the chats and in Swarm Out only.** No page has a message box. A page
  that needs words writes the request into a chat tab, not sent.
- **Swarm Out is a place, not a tab.** It is still a chat tab underneath (same store and
  streaming); the strip shows the person's own chats only.
- **A chat and its Canvas are one sheet.** Their structure did not change.
- **The light says two things**: where the person is, and which chats are working. It is drawn
  from the elements' own positions and never re-renders a streaming chat.

## Short titles

A chat is still named by its first message (All Chats, hover, screen reader). Its tab shows a
title of a few words that a model makes once from that message and that is kept with the
session (`core/session_titles.py`). No title (no message yet, no model, a session SwarmAI
started by itself) leaves the first words.

## Rejected

- A conversation beside every place: the person lost track of which chat was which.
- Canvas on the left, or merged into the chat: it changed a structure that works.
- Panels with a scrim over the chat: a place then still reads as something on top of the chat.
- One nav entry per part, grouped in zones: the count is the problem, not the grouping.

## Rules a change here keeps

- A dialog is drawn on `<body>` (`common/Modal`): anything drawn inside the content row is
  hidden while a page is open.
- A file or prompt sent to a chat tab waits until that tab is on screen; before that it lands
  in the tab left behind.
- The bar must fit the app's smallest window (1024 px); what does not fit scrolls at its right
  end and never covers the tabs. The page-fit walks
  (`page-fit-*`, one a place) look at every page and view at that size.
