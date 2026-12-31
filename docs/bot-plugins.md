---
title: How a Bot is added to SwarmAI
created: 2026-12-30
updated: 2026-12-31
status: current
---
# How a Bot is added to SwarmAI

There are two ways, and no third. Shared code never learns a Bot's name: if a new Bot seems to need that,
the contract below lacks an entry, and the entry is what is missing.

| | Build it in a chat | Write a plugin |
|---|---|---|
| When | SwarmAI can already read what the Bot needs and do what it should do | It must read something new, work in a new way, or have a page of its own |
| What it is | Data: a goal, `bot.yaml`, `SOP.md`, in the person's workspace | Code: one folder in the backend, one in the desktop app |
| How | Say "build me a Bot" in a chat; the skill `s_bot-builder` asks `GET /api/bots/inputs` what there is | This page |

A person's second Bot that reviews code is a chat's work, not a plugin: it uses the `review` plugin. Ask
`GET /api/bots/inputs` first. It lists every input, what is done with it, and why one cannot be used here now.

A plugin is SwarmAI's own code and ships with it. It is no way to install somebody else's.

## The steps

1. Make `backend/bot_plugins/<name>/` with an `__init__.py` that holds a docstring only, `manifest.py` and
   `plugin.py`, and add `"<name>"` to `PLUGINS` in `backend/bot_plugins/__init__.py`.
2. Make `desktop/src/botPlugins/<name>/index.ts` (an icon and a `Page` are enough) and add its line to
   `desktop/src/components/bots/plugins.ts`. The two lists hold the same names.
3. Put its texts in `desktop/src/i18n/locales/` (English and Chinese).
4. Run the checks below. The Bot is under all of them from the moment its name is in the list.

**The example** is a made-up weather Bot that has one of everything: `backend/tests/fixtures/bot_plugins/weather/`
(three short files), and its page's half at the top of
`desktop/src/components/bots/__tests__/plugins.test.tsx`. The tests run it, so it is never out of date. Start from a
copy of it and take out what the Bot does not need.

## `manifest.py`: whose something is, and what may go out

Data only, no import. It is read also when the rest of the plugin is broken, so a broken Bot never gives its messages
to another one, loses the protection of its folder, or lets something out. `backend/core/bots/manifest.py` has the
exact form of each. Leave out what the Bot does not have.

| Entry | What it says |
|---|---|
| `IDS` | The Bots it brings that have no folder of the person's. |
| `TEMPLATES` | The Bots it ships as a folder that becomes the person's (`Bots/<id>/`). |
| `FORMER` | Ids its Bots had before, each with the id now: no Bot of the person's may take one. |
| `PLACE` | Where its rows stand in the list, smallest first. |
| `COUNTED` | What waits there is the person's work, and counts in the number on the nav. |
| `PRIVATE_DIRS` | Its private folders in the workspace: not in git, backed up, closed to jobs, changed by the person only. |
| `SCRATCH` | Folders in a Bot's own folder that hold what it works on, removed after. |
| `ROUTES` | Words its routes use beside `/api/bots/{id}`, so no Bot can take them as its id. |
| `INPUTS` | What a Bot can read through it, with the keys of `bot.yaml` that belong to it and the name of its own work. |
| `SOURCES` | The message sources that are its, and the module that reads each. |
| `OTHER_SOURCES` | Every message source nobody names is its. One plugin at most. |
| `ACTIONS` | What its Bots may do beside what every Bot may; for one in the person's name, which choice lets it go. |
| `CHOICES` | The choices only the person makes, each in a file of its own, and what a change around the page means. |
| `SENDS` | What it sends by itself, and the choice that allows it. |
| `RECORDS` | The kinds of record it writes into a Bot's ledger. |
| `OPENINGS` | How the prompts it sends by itself begin, so they are never taken for the person's words. |

**Anything in the person's name waits for them** unless a choice they made themselves lets it go. An action or an
automatic send that is not declared here is refused. A new one also needs a line in the table of
`backend/tests/test_bot_plugins.py`: that is where somebody sees it.

## `plugin.py`: `PLUGIN`, what the code fills in

Loaded only when it is used, each plugin by itself: one that fails is listed as "could not start", and nothing else is
touched. `backend/core/bots/contract.py` has the exact form.

| Entry | What it is |
|---|---|
| `router` | Its routes. |
| `rows` | Its rows in the list, for its Bots that are set up. |
| `start`, `stop` | What runs by itself; here it registers its inputs. |
| `about` | What each of its inputs is, in words for a model: what a chat that builds a Bot is told. |
| `work` | How an input's own work is done: what waits, do it, how it is told. An input of messages needs none. |
| `definition` | How its keys of `bot.yaml` are read, and what the person accepts of them. |
| `measures` | What tells whether its Bots do well. |
| `ready` | Which of its inputs can be read on this machine now, and why not. |
| `waiting` | What waits for the person on the Bots it draws. |
| `messages` | What it does while messages are collected. |
| `paused` | The person paused or resumed one of its Bots. |
| `connected` | The person connected a message source of its. |

## `index.ts`: what the page shows

`desktop/src/components/bots/botPlugin.ts` has the exact form. The backend says which plugin draws a Bot (`plugin` in
its answers), so the page never asks for a name.

| Entry | What it is |
|---|---|
| `ids`, `icon`, `hue`, `name`, `line` | How its Bots look in the list. |
| `early` | Its Bot stands first and opens before the list is read. |
| `Page`, `needsBot` | Its page, loaded when it is opened. A link's `channel` comes to it as a prop. |
| `Settings` | A settings page all of its own, in place of the one every Bot has. |
| `adds` | Its parts in the settings of any Bot that reads what it brings. |
| `channels`, `sources` | Its message channels in the settings, and how each looks where channels are listed. |
| `ahead` | The lists its part of the page opens on, read before that. |
| `items` | Where one of its items is on its page, for a link from elsewhere. |
| `waits`, `waitsFirst`, `Waiting`, `useHome` | What waits because of it, its section and its line on the overview. |
| `refresh` | What the refresh button does. |
| `accepts`, `Draft` | What the person accepts beside the SOP, and what the enable form shows more. |
| `runs`, `week` | The rows its work leaves in a run, and its part of the weekly sentence. |
| `AddCard`, `AddSource` | Its cards on the "add" page. |
| `storeNames` | What "Get back" calls its folders. |

**What only the person decides, a chat may prepare.** A route that refuses every caller but the person can take a
chat's change beside it: check it whole, keep it with `core.approved_change.keep` (how the card shows it, and what
writes it), and give the chat the command it answers. The person approves exactly that on a card in the chat; the
module's docstring has the rules. `bot_plugins/social/asked.py` is the example. Which decisions are opened this way is
decided one by one.

## What goes in the plugin and what stays shared

Used by one Bot: in its plugin. Used by two, or it collects, stores or sends messages (`backend/core/messages/`):
shared. A plugin uses only the shared modules the checks list, and never another plugin.

## The checks

They read the list, so a new plugin needs no test of its own for these. They are for honest slips.

| Check | Goes red when |
|---|---|
| `backend/tests/test_bot_plugin_boundaries.py`, `desktop/src/__tests__/botPlugins.test.ts` | shared code imports a plugin, or compares with or keys a table by a name one declares; a folder is not in the list; the two lists differ; a plugin uses more than it may; a shared page makes something of the list while the app loads |
| `backend/tests/test_bot_plugins.py`, `desktop/src/components/bots/__tests__/everyPlugin.test.tsx` | one does not load or open in English and Chinese, costs another Bot something when it is broken, loses its folder's protection, leaves out an input's words, or sends something new in the person's name |
| the build (`python -m core.bots.plugins`) | a file of a plugin was left out of the packaged app |

A new Bot also gets a walk of its own (`.swarmai/features/features.yaml`), as any page does.
