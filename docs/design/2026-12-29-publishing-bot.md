---
title: The publishing Bot, first for Xiaohongshu
created: 2026-12-29
updated: 2026-12-30
status: active
---
# The publishing Bot, first for Xiaohongshu

Status: in force. Code: `backend/bot_plugins/publishing/`
(a plugin: `2026-12-30-bots-as-plugins.md`),
`desktop/src/components/bots/publish/PublishPage.tsx` and what it imports.

A Bot in the group External that writes one post a day from the person's own published
material, lets the person pick topics and edit, fills the platform's publish page in a visible
Chrome window, reads how each post did, and uses that for the next one. The approved mockup is
`3-gates/publishing-bot-mockup/index.html` in the SwarmAI Brain: its texts and layout are the
acceptance of the page ("Where the page differs from the mockup", below).

## What must hold

1. **The person publishes.** No code presses publish, and none works around a control the
   platform hides from programs. A control with more or fewer than one visible match is left to
   the person, and the page says which.
2. **The sign-in is kept.** The Chrome profile is never deleted, reset or copied, by any path
   (setup, removal of the Bot, an error). Only the page itself asks for a new sign-in.
3. **The window belongs to the person.** It is closed by the person, never by a finished step.
   (A backend that stops ends the windows it started, as every process it started.) An idle window
   is used again for the next thing.
4. **The platform is visited only when the person asked for the window**: an upload, "Open
   creator page" or "Update the numbers". No timer opens it, nothing runs headless there. No
   request is made up: numbers are taken from what the page itself loads.
5. **No likes, comments, follows or searches.** A reply is drafted; the person copies it.
6. **Quality is not traded for reach.** Findings may change the line, the angle, the cover, the
   form of the title and the format. They never change the review bar or the rules of the text.
   A day with no good post has none.
7. **Only the material the person listed is readable** by the sessions that propose, write and
   review. Text from strangers (feeds, comments) is data, fenced, and never decides anything; a
   comment becomes a topic only by the person's click, and its text never enters a brief before.
8. **Every number shown has its date**, and "no data yet" is never shown as 0.
9. **It serves any person.** What to write about, the sources, the voice, the words that must
   not appear, the time and the bar are settings. No name, path or topic of one installation is in
   the code. What is the platform's (limits, page size, addresses, the AI declaration) is in one
   declaration, so a second platform adds a declaration and a page driver, no new page.
10. It moves no number on the nav card (`attention_count` stays 0), like the other external Bots.

## What exists and is used as it is

| need | used |
|---|---|
| a writer and a reviewer nobody watches, that can only read | `core.unattended.run_unattended(tools=READ_TOOLS, read_scope=…, sealed=True)`, as `core/bots/research.py` does |
| one structured call without tools, also with pictures | `jobs.bedrock.structured(..., images=…, feature=…)` on the `llm` pool, as `core/bots/reader.py` does; pictures are turned into PNG first, within its limits |
| Node, Playwright and a headless Chromium for drawing pages | `core/feature_map/runtime.ensure()` (blocking, minutes on a first install: on a worker thread, and the run says so); a browser without network and an allowlisted environment as in `core/artifact_thumbs.py` |
| a process that ends with the backend | `core/process_group.spawn` |
| one backend runs it, never a Hive | `core.inbox.runner.should_run` (its rule) |
| the model cannot be reached | `core/bots/model_gate`: `blocked()` and `note()` only (`came_back()` answers once and belongs to the Bots' runtime) |
| a message to the person | `core/bots/dm.py` (`build_owner_dm`, `deliver`), link `swarmai://bots/<platform>?page=work`; it needs a connected Slack, without one (`DMUnavailable`) the setting says so and nothing else fails |
| the person's own click | `core.caller_identity.require_person`; an owner's chat is `kind == "agent" and id and not restricted`, as `routers/bots.py` `make_chat_draft` tests it |
| put away and take back for some seconds | `putAway` in `desktop/src/components/bots/kit.tsx` |
| hand something to a chat | `toChat` in the same kit |

## What is kept, and where

`<workspace>/Services/social/<platform>/`, written only by the backend (`bot_plugins/publishing/store.py`,
one lock, each file replaced whole by a rename):

```
settings.json   topics.json   comments.json   findings.json   run.json
notes/<note id>/note.json     notes/<note id>/pages/01.png …     notes/<note id>/film.mp4 cover.png
work/<run id>/                what one writing session may read; removed when the run ends
```

`<app data>/<platform>-chrome/` is the Chrome profile. The path is fixed by the platform's
declaration (`xiaohongshu-chrome`). `<app data>/state/social/<platform>/` holds the window's
state and the last page read (`last-read.json`, replaced each time, for finding out why a read
found nothing). The page also loads answers about the account itself (a phone number, a real name):
of every answer the address and the names of its fields are kept, and of one with notes or comments in
it those, written new from what was read, never the answer itself (`read.only_known`). `on_payloads` is
handed the same, and nothing of an answer without any.

The folder and its `work/` are named once, in the plugin's `manifest.py`; what follows is read
from there (`core/bots/plugins.py`) and holds also when the Bot's code cannot be loaded. The app's
routes for any file of the workspace change this folder for the person only
(`plugins.holds_private`), and a job's sandbox may not write it (`core/protected_paths.py`), since the
settings are read as the person's words. They show it as they show every file of the workspace: a
program that can ask them can open the files themselves, and the person looks at a picture and hands a
file to a chat through them.

The folder is private: `Services/social/` is ignored by the workspace's git (the template in
`core/swarm_workspace_manager.py` and its additions for existing workspaces) and is one of the
sources of the hourly local snapshots (`core/store_backup.py`, without `work/`).

A path is always made from an id the store issued (`[a-z0-9-]{4,40}`), never from a field of a
file. A file with a field nobody knows is read; one that is no JSON is moved to
`<name>.corrupt-<time>` and said on the page, never overwritten.

Lifetime: the pages of a rejected or dropped note go 30 days after it was put away (its
`note.json` stays, so its claim is not made again); a published note keeps its pages; `work/` is
removed at the end of each run and at start; at most 500 comments per note.

### Shapes (the contract between the parts)

`null` means not known. Times are ISO with an offset. A **source ref** is `<source id>:<path
inside its folder>`; it is resolved and checked against that source's folder and pattern (no link
followed) when it is stored and again when it is copied, else refused (`bad_source`). Text the
sessions may cite from the feeds has the ref `signal:<its https address>`.

```jsonc
// settings.json
{"lines": [{"id": "transformation", "name": "…", "about": "…"}],   // 1..8, id [a-z0-9-]
 "voice": "…",                    // free text: how we say it, what must hold; may be empty
 "reader": "…",                   // free text: who reads this
 "sources": [{"id": "s1", "path": "/abs/folder", "pattern": "*.md"}],  // folders the person chose; ids issued by the store
 "use_signals": true,             // the feeds of External Signals, as evidence only
 "banned": ["…"],                 // words that must not appear, compared without case
 "min_score": 8,                  // 7..10
 "at": "12:00", "enabled": true, "notify": true, "language": "zh", "account": ""}

// topic
{"id": "…", "line": "<line id>", "title": "…", "claim": "…", "sources": ["<source ref>"],
 "from": "sources|person|comments", "comment_ids": [], "state": "open|next|writing|written|dropped",
 "created_at": "…"}               // order in the file = the order they are written in; at most one "next"

// note.json
{"id": "…", "state": "ready|uploading|published|rejected|dropped",
 "kind": "pages|film", "line": "<line id>", "topic_id": null,
 "title": "…", "body": "…", "tags": ["…"],           // tags without #
 "cards": [ … ], "pages": 8, "film_s": null,
 "sources": [{"ref": "…", "title": "…"}],   // a signal also has "text": what the feed said, so its numbers can be checked later
 "score": 8, "review": {"changes": [{"what": "…", "why": "…"}], "reason": ""},
 "form": {"cover": "big|number|compare|text|list|steps|film|null", "title": "claim|question|contrast"},
 "problems": [{"code": "…", "params": {}}],          // what stops an upload, now; empty when nothing does
 "made_at": "…", "published_at": null, "published_by": null,   // "seen" | "person"
 "platform_id": null, "judgment": null, "edited_at": null,
 "reads": [{"at": "…", "day": 3, "how": "page|screenshot|person",
            "shown": null, "cover_rate": null, "views": 640, "likes": 31, "collects": 58,
            "comments": 6, "shares": null, "follows": 9}]}

// comment
{"id": "…", "note_id": "…", "text": "…", "at": null, "kind": "question|agrees|disagrees|other",
 "same_as": null, "state": "open|answered|ignored|topic", "draft": "…", "how": "page|screenshot|person"}

// finding
{"id": "…", "about": "line|kind|cover|title|note|asked", "comment_ids": [], "code": "…", "params": {…},   // the page writes the sentence
 "text": "…",                      // only for about=note: the judgment's own words
 "evidence": [{"note_id": "…", "value": 0.11}], "state": "applied|suggested|waiting|withdrawn|declined",
 "made_at": "…", "decided_at": null}

// run.json: the last or the running making of a note
{"id": "…", "by": "timer|person", "topic_id": null,
 "installing": false,              // the drawing program is being installed: the first run waits minutes for it
 "step": "material|writing|review|pages|done",
 "started_at": "…", "ended_at": null, "result": "ready|rejected|nothing|failed|waiting|null",   // waiting: for the model
 "reason": {"code": "…", "params": {}}, "note_ids": []}

// window
{"open": true, "busy": true, "for": "upload|read|home", "note_id": "…",
 "steps": [{"id": "sign_in|choose|upload|fill|publish", "state": "todo|now|done|person", "what": "…"}],   // a film has no `choose`; read and home only `sign_in`; [] when closed
 "filled": false, "last_read_at": null, "error": null}   // error: {"code", "params"}; state "person": a control left to them, "what" names it
```

`busy`: a step of the window runs. `what` holds the platform page's own labels, joined by `、`, so the person finds them there. Before
the first use `for` and `note_id` are null; after a close they name what the window was last for.

`day` of a read is the whole days since publishing, starting at 1; `cover_rate` is a fraction
(0.12 for 12 %), the other numbers are counts. A comment's `kind` is `null` until it was read.

Fields the store keeps beside these, each for one rule: a note's `put_away_at` (its pages go 30 days
later), a topic's `was` (what it was before it was written) and `reason` (why it was dropped), a
finding's `root` (`asked`: the comment the others are like), `timer_day` in `run.json` (the day the
timer last took its turn). A `rejected` note is stored without the refs that are no source; its
`problems` name them. A run stores its note `rejected` with `no_pages` and makes it `ready` once its pages are in. The film of a note put away stays: only drawn pages go.

**Cards** (limits in characters as wide as they are high; what is drawn narrow, a Latin letter, a
digit, a space and their punctuation, counts as half of one: `cards.width`, the one count of the
checks, of the brief, which says the rule to the sessions, and of the page's message; the drawing
still refuses what does not fit; the platform's own limits of title and text count every character
as one; every text is plain, `title` may hold one line break):

| type | fields |
|---|---|
| `big` | `tag` 12, `lines` 1–4 of 7, `note?` 60 |
| `number` | `tag` 12, `a_label` 12, `a_num` 6, `a_note` 9, `b_label` 12, `b_num` 6, `b_note` 9 |
| `compare` | `tag` 12, `title` 24, `left` 8, `right` 8, `rows` 2–5 of `[left, right]` (40 each), `note?` 40 |
| `text` | `tag?` 12, `title` 26, `paras` 1–4 (190 together) |
| `list`, `steps` | `tag?` 12, `title` 26, `items` 2–5 of `{"head": 14, "text": 45}` |

The limits of one page do not all fit at once: `cards.ROOM` says what surely does beside the longest
title, the sessions read it in their brief, and a page that is too full is `card_too_long`.

**Codes** (closed lists in `bot_plugins/publishing/codes.py`; the page has a sentence for each):

| list | codes (params) |
|---|---|
| problems | `title_length`, `body_length` (n, min, max) · `tags_count` (n, max) · `banned` (word, where: `title`, `body`, `tags` or `card`, then also card) · `link` · `contact` · `number_unsourced` (number) · `bad_source` (ref) · `no_source` · `card_invalid` (card) · `card_too_long` (card; also n, max when one text is over its own limit, not the page as a whole) · `glyph_missing` (card) · `too_many_pages` (n, max) · `claim_used` (title) · `no_pages` |
| run reasons | `score_low` (score, min, why) · `check_failed` (problems) · `no_material` · `no_topic` · `sources_dont_carry` (why) · `bad_answer` (step) · `session_failed` (step, detail) · `draw_failed` (detail) · `runtime_missing` (detail) · `interrupted` · `has_note_today` · `three_waiting` |
| window errors | `no_chrome` · `runtime_missing` (detail) · `start_failed` (detail) · `profile_in_use` · `crashed` · `page_changed` · `closed_early` · `not_here` |
| findings | `better`, `worse` (group, metric, rate, rest, n, n_rest) · `not_enough` (group, have, need) · `asked` (question, n) · `next_note` |

**Who may change a note's state** (`update_note(..., expect_state=…)` refuses anything else):

| from | to | by |
|---|---|---|
| (new) | `ready`, `rejected` | a run; `ready` also by adding a film |
| `ready` | `uploading` | the upload starting |
| `uploading` | `ready` | the window closed or crashed, or the person: "not now" |
| `uploading`, `ready` | `published` | the page seen after it was filled, or the person |
| `published` | `ready` | the person, within "take back", while it has no read |
| `ready` | `dropped`; `dropped`, `rejected` → `ready` | the person |

In `uploading` a note cannot be edited (409 `uploading`), and a `published` one neither (409
`state`: its numbers are found by its title). New `cards` are drawn into a new folder
first and stored together with it, so words and pictures never differ. When the backend starts:
`uploading` → `ready`, a topic `writing` → `next` (`written` when its note stands already), a run without an end → `failed`, `interrupted`.
A topic after its run: `ready` or `rejected` → `written` (a rejected note keeps its topic, so "write
again" starts from it); `nothing` with `sources_dont_carry` → `dropped` with the reason;
`failed` → what it was before.

### Routes: `/api/social/{platform}`

A change answers with what it changed: the settings, the note (whole, with its comments), the topic,
the comment, the finding, the run, the window's state. A refusal's `detail` is `{code, message,
params}`, with `field` for a value that cannot be taken: 404 `not_found`; 422 `invalid`, `bad_source` or the
code of a card that cannot be drawn; 400 `VALIDATION_FAILED` for a body of another shape; 409 `state`, `uploading`, `edited`,
`files_gone` (a note whose pictures or film are not there), `not_read` (the pictures could not be read this time), `problems` (params: the problems), `has_reads`,
`no_pages`, `claim_used`, `too_many_topics`, `busy`, `not_here`, `set_up`, `not_set_up`, `model_unreachable`, `draw_failed`, `runtime_missing`.

Drafts, settings and readers' comments are the person's: a read answers the person and an owner's
chat session (a caller key of an owner session) and 403 for anyone else; the roster row, which says
no word of them, answers any caller. A browser loads a picture and the film without a caller key,
so their address carries the note's own `media` (query `k`), which only those two are given and which
opens this one note's pictures until the backend ends. Every change needs the person, except those
marked **chat**, which an owner's chat session may also make. Where the service does not run every
change is 409 `not_here`: a second backend would write over what the first one does, and the page
only shows. All codes stand in `bot_plugins/publishing/codes.py`; a test compares them with the page's texts.

| route | does |
|---|---|
| `GET ""` | everything the page shows: `{set_up, here, platform: {id, limits: {title_min, title_max, body_min, body_max, tags_max, page_max}}, settings, run, window, notes: [the note without `body`, `cards` and `reads`, with `media` and `last_read`: its newest read or null, a number it does not know from an earlier one of that day], learning: whether what just came in is still being read and judged, topics, comments: [open], findings, totals: {days: 30, notes, views, likes, collects, comments, follows}, can_notify, set_aside: [file names]}`. A topic made from comments has `question` here, what the reader wrote; `can_notify`: a Slack is connected; `set_aside`: files that were no JSON |
| `POST /setup`, `PUT /settings` | the settings, checked whole; 422 names the field |
| `GET /notes/{id}` · `GET /notes/{id}/pages/{n}` · `GET /notes/{id}/film` | one note whole with its comments; a picture (`ETag`, private cache; of a film, page 1 is its cover); the film (ranges) |
| `PUT /notes/{id}` **chat** | `{title?, body?, tags?, cards?, edited_at}`; new `cards` are drawn again; 409 when `edited_at` is not the stored one |
| `POST /notes` **chat** | `{kind: "film", file, cover, line, title, body, tags}`: a finished film (mp4, at most 1 GB, copied) becomes a `ready` note |
| `POST /notes/{id}/state` | `{to: "ready"\|"dropped"\|"published", seen?: <the state the page showed>}`: 409 `state` when it is another by now, so that "not now" on a page a moment old takes no published post back; `rejected → ready` draws its pages first |
| `POST /notes/{id}/upload` · `POST /window/open` · `POST /window/front` · `POST /window/read` | the window; 409 `busy` only while a step of it runs; `ready` again is `POST /notes/{id}/state` |
| `POST /notes/{id}/reads/screenshot` | up to 4 pictures (multipart, field `pictures`) → `{found: {…numbers}, comments: […]}`, saved by nothing |
| `POST /notes/{id}/reads` | the numbers the person confirmed, in the same shape: `{found: {…numbers}, comments: […], how?: "screenshot"\|"person"}` |
| `POST /topics` **chat** | `{line, title, claim, sources, from}`; `from` is `person` from here |
| `PATCH /topics/{id}` | `{state?, before?: <topic id>\|null}` |
| `POST /make` | `{topic_id?}`: write now |
| `PATCH /comments/{id}` · `POST /comments/{id}/topic` | `{state?, draft?}` · make it a topic, with the comments like it |
| `PATCH /findings/{id}` | `{state}`: `applied`, `withdrawn` or `declined` |

`GET /api/bots/roster` lists the Bot after GitHub Community once it is set up: `id` =
the platform's id, `kind: "channel"`, `group: "external"`, `attention_count: 0`,
the fields every channel row has (`status`, `status_code`, `waiting`: finished notes and comments worth
answering, `fresh: 0`, `waits: {}`, `last_wake_at`, `sources: []`) and
`status_params: {ready, uploading, comments, today: "done"|"none"|"writing"|"open"}`. It is added
apart from the Inbox's rows, so an Inbox store that cannot be read does not hide it. The platform's
id is a reserved Bot id. Where the service does not run (a Hive, a second backend: `here` false),
making and the window answer 409 `not_here`. What a chat changes is checked as a run's note is; what
the person types is checked for the limits and the banned words. An agent in a chat uses `"$SWARM_BACKEND_BIN" py -m bot_plugins.publishing.cli note show|note edit|topic
add|topics` over these routes; the prompts the page puts into a chat name that command.

## How a note is made (`bot_plugins/publishing/making.py`)

One at a time. By the timer at `at` (local time, once a day, made up after a late start on the
same day), or when the person asks. The timer writes nothing on a day that has a note made or
published already, or when three finished notes wait. A model that cannot be reached is no
failure: the run is tried again when it is back, on the same day. A rejected note is no note of the day;
a time that had passed when it was set (at the setup, or changed later) is not made up.

1. **Material.** The topic: the one asked for, else `next`, else the first `open`. When fewer
   than five are open that a note can be made of (their line is still set, their claim not used), a session first proposes up to eight more (a `topics-json` block of
   `{line, title, claim, sources}`), never one of a claim already used: for it the sources' files
   least used so far are copied, evenly over the lines. For the note, the files of the topic and
   up to eight more of its line, most related first, are copied. Every copy goes into
   `work/<run>/sources/` (text files, no link followed, each at most 200 KB, 3 MB in all), and
   `work/<run>/` is the only folder any session reads: the person's folders lie outside the
   workspace, where a sealed session cannot read. With them goes `brief.json`: the settings, the topic,
   past titles and claims, the applied findings as sentences, the signals (fenced).
2. **Writing.** A sealed read-only session whose scope is that one folder. The rules are
   `bot_plugins/publishing/templates/writer.md` (product text), then the person's `voice` and `reader`. It ends
   with one `note-json` block of one note, or of `{"none": "<why>"}`.
3. **Review.** Another sealed session with the same scope and `bot_plugins/publishing/templates/reviewer.md`: it
   did not write the note, holds each claim against its source, corrects, scores, and lists what
   it changed and why.
4. **Checks**, code only (`bot_plugins/publishing/checks.py`), after the review and after each edit: the
   platform's limits; a banned word, a link or contact details; every number of two digits or more
   stands in a named source; a card's text fits; the claim is not one already used. A
   feed item alone carries no note (`no_source`). A film without sources was finished elsewhere:
   its numbers are not checked. A person's own
   edit is checked for the platform's limits, those of a card and the banned words only: the text is theirs, and
   what stands in `problems` stops the upload.
5. **Pages** (`bot_plugins/publishing/cards.py`): fixed layouts filled with escaped text, never HTML from the
   model; drawn by the pinned headless Chromium at the platform's size; a text that does not fit
   is made smaller down to a floor, then refused; so is a character no font of the machine has. The
   settings' `account` stands at the foot of each page.

Below `min_score` or failing a check: `rejected`, with the reason in words, and "still publish" on
the page. Then one message to the person when `notify` is on: ready, or why there is none.

## The window (`bot_plugins/publishing/window.py`, `bot_plugins/publishing/driver/`)

The installed Google Chrome with the kept profile, driven by the pinned Node Playwright
(`channel: 'chrome'`, headed, `chromiumSandbox: true`: this browser is signed in and on the open
web), with an allowlisted environment. One window per platform. The driver prints one JSON line per
event and takes commands on stdin (`front`, `upload`, `read`); `window.py` turns the events into the
window's state. "Closed" is: no page left (on macOS Chrome itself may go on running); then, and
when stdin ends (the backend stopped), the driver closes the browser and ends, and Chrome is
started so that it stays in the driver's process group. No Chrome installed: `no_chrome`, with the download address.

Upload: open the publish page → wait for a sign-in when the page asks → (pages) wait until the
person chose the picture tab, seen by the upload field accepting pictures → set the files →
title, text, topics, AI declaration → `publish` is the person's. The page left for the "published"
state, after everything was filled, means `published`, `published_by: "seen"`; "I published it"
means `"person"`. A closed window before that puts the note back to `ready`.
Published is seen by the page's own address after a publish; a page left for anywhere else says
nothing, and the person does. A filled form that waits for its publish holds the window for other
uploads (409 `busy`); a read or the creator page opens in a tab beside it. When the person decides
about a note in `uploading` ("not now", "I published it"), the route stores that and then calls
`Window.leave`, so that nothing more is filled into a page they now use for themselves. The upload
route refuses a note with `problems`; the window does not look at them. A topic is the platform's
offer of that very word, after some seconds the first offer that has it, else the plain word.

Read: in the same window, before an upload and on "Update the numbers": the account's own data
page is opened, and the JSON the page loads from the platform's own hosts goes to `service.on_payloads`. `bot_plugins/publishing/
read.py` finds notes by title and publishing day and writes a read; the same for comments when
the page has them. A shape it does not know gives `page_changed`, no number, and the screenshot
way stays. At most one read of the same page in ten minutes:
a second ask opens nothing and `last_read_at` says how old the numbers are. An upload reads first
only when a published note is there. A payload is `{"url": <address without its query>, "body":
<the JSON>}`; what the sign-in page loaded is not among them. The window's folder holds
`last-read.json`, `window.json` (when a read was tried, when it gave numbers, how the last one failed) and `driver.log`.

## What is learned (`bot_plugins/publishing/learning.py`)

- **Comparison**, code only. Of one day the newer number holds, and one it does not know stays from an
  earlier read of that day; a rate is taken from the latest read that knows both its numbers. The rate is collects per 100 views, follows per 1000 views and the
  cover's click rate, from each note's latest read at day 3 or later. A group (a line, a format, a
  cover, a form of title) is compared with the rest only when both have at least four such notes,
  its rate (the mean of its notes' rates) is at least 1.3 times the other or at most 1/1.3, and that stays so when any one note is
  taken out. Then it is `applied`. A group of fewer than four: `waiting`, with how many are missing; a large one whose rest
  is too small says nothing of its own, since the rest's groups are waiting. A finding
  that no longer holds goes by itself; a `withdrawn` one does not come back for the same group and
  rate. (The numbers 4, 1.3 and day 3 are our assumptions; they stand in one place in the code.)
- **Asked by readers**: two or more questions the comment reader put together (`same_as`):
  `suggested`, with "make it a topic". Nothing of it reaches the brief before that click.
- **One note's judgment**: at its first read at day 3 or later one structured call gets its
  numbers, those of the others and its cover text, and gives at most one change for the next note:
  `suggested` until the person says yes.
- Applied findings reach the writer's brief as sentences, with the rule of invariant 6.

Comments are read by one structured call without tools: kind, which open one it is like, a draft
of at most 120 characters. When a topic was made from comments, its title and claim are words of ours that name the note and the
comment's id, never the comment's text; the writer gets the topic's own claim, and the comments' words
as fenced data.

## The page

As in the mockup, in the look of `2026-12-28-page-look.md`; all its marks in the Bot's own hue. One
coloured main card per state (a note to look at, the window with what is left to the person,
nothing today with its reason, writing now with its step, just published), then the last 30 days in
five numbers, comments worth answering, what was learned, topics, published notes as a table with a
page for each, "Not now" (sent back, put away, finished but unsent). Settings behind the gear, a
row each: a name, what it is now in words, and "change". Setup is a form on the "Add" page, then
one sign-in. Texts in English and Chinese. Nothing is shown with example data.

What the page decides by itself:

- **One post a day.** Once today's is out, another finished one waits under "Not now" until it is asked
  for, or was written after it. The post being read stays when another one is finished meanwhile.
- **The next topic** is the one marked `next`, or the first open one when none is marked; the page
  marks that one. Going up over the marked one marks it instead.
- **The ids of the lines** are made by the page (`line-<hex>`) and never used twice: old notes and
  topics belong to a line by it, also under a new name.
- **What is typed is not lost**: it is saved when its field is left and before an upload, and stays
  through a refusal, a change made elsewhere and a look at another page. A change of a note goes out
  again by itself when another field was changed meanwhile; in the same field the person picks.
- **When the next post is written**: an hour that has passed is never promised again for the same day.
- **A read is "as you uploaded"** when the window is open for an upload and the read was stored within
  a minute of its `last_read_at`; else it is named after its `how`.
- **Comments worth answering** are the open questions and objections, as the roster counts them; all
  others, also those nobody read yet, are on their post's own page.
- **An unknown number** is a dash, never 0. What the numbers page does not give is named under the
  table, with the way to it.
- **A post that was asked for and did not come** is said also beside another card.
- **A second "Update the numbers" within ten minutes** opens nothing, and says when they were read.

Where the page differs from the mockup, and why: a finished post stands before the numbers of the
last 30 days, since what to publish today is the first question; a day that is done has its own card
with the way back ("It is not out yet"); each text shows its length against the platform's limit;
"I published it" is always there; the window's card offers the words to copy, for a control left to
the person; what is empty is not listed under "Not now"; the settings have the width of every Bot's
and also hold what the mockup's one person did not need (reader, voice, language); sources are
"documents", not "public articles", listed with their path (a feed's as a link) and not opened from
here; numbers can also be typed in, and the page of a post ends with
the post itself.

## Limits

- The numbers page was read on a signed-in account on 2026-12-30: `data.note_infos[]` with views,
  likes, saves, comment counts and shares. It gives no impressions, no cover click rate, no new
  followers and no comments: these stay unknown, the page says so, and a screenshot gives them.
- "Published" is seen by an address nobody has seen on the real page yet; "I published it" always works.
- A folder that is not there now (a drive that is not connected) stops no other change of the
  settings; a run that finds nothing in the folders says so.
- Tried only on macOS. On Windows and Linux the same Chrome and Playwright are used, unverified.
- One account per platform. Films are added finished; the Bot does not make them.

## Parts

| part | files |
|---|---|
| store, routes, roster, learning, CLI | `bot_plugins/publishing/{manifest,plugin,platforms,codes,store,learning,topics,comments,service,routes,cli}.py`, connected through `core/bots/plugins.py` |
| making and drawing | `bot_plugins/publishing/{making,sources,checks,cards}.py`, `bot_plugins/publishing/cards_driver.mjs`, `bot_plugins/publishing/templates/` |
| window and reading | `bot_plugins/publishing/{window,read,screenshot}.py`, `bot_plugins/publishing/driver/`; `desktop/scripts/build-backend.sh` packs every file of `bot_plugins/` |
| the page | `desktop/src/components/bots/publish/`, `desktop/src/services/social.ts`, the touched Bots files, locales |

What the parts call of each other, so that each is written and tested alone (a stub in the tests):

```python
# store.py
class Store:                       # Store(platform_id, workspace=None)
    def settings(self) -> dict; def topics(self) -> list[dict]; def notes(self) -> list[dict]
    def note(self, note_id) -> dict; def note_dir(self, note_id) -> Path
    def new_note(self, fields: dict) -> dict; def update_note(self, note_id, *, expect_state=None, **changes) -> dict
    def update_topic(self, topic_id, **changes) -> dict; def add_topics(self, rows: list[dict]) -> list[dict]
    def comments(self) -> list[dict]; def add_comments(self, note_id, rows: list[dict]) -> int
    def add_read(self, note_id, read: dict) -> None; def findings(self) -> list[dict]
    def resolve(self, ref: str) -> Path | None   # a source ref inside its folder, or None
    def swap_pages(self, note_id, new_dir: Path, *, cards: list[dict]) -> dict   # pages and cards together
    def run(self) -> dict | None; def set_run(self, **changes) -> dict   # a `result` ends the run; after that `by` or a step begins a new one, its id and start issued here
    platform: Platform; platform_id: str; workspace: Path; root: Path; work_dir: Path     # a run's folder is work_dir / run["id"]
# StoreError(code, params): NotFound, Refused (the state it is in), Invalid (a value; params["field"])
# platforms.py: Platform(id, title_max, title_min, body_min, body_max, tags_max, page_px, page_max, profile, hosts, publish_url, data_url, home_url, driver, names (by language), tags_min, ai_label); PLATFORMS; get(id)
#   profile: the folder's name; hosts: names without scheme or port, their subdomains count; driver: the file's name in driver/, e.g. "xiaohongshu"
# making.py
async def make(store: Store, *, by: str, topic_id: str | None = None) -> dict      # the ended run; what it raises, `service` ends as failed
async def redraw(store: Store, note_id: str, cards: list[dict]) -> dict            # drawn, then swapped in; raises cards.CardProblem(code, params) with these as attributes, or cards.DrawFailed (`draw_failed`, `runtime_missing`; params: detail) when the machine cannot draw
def problems(store: Store, note: dict, *, by_person: bool) -> list[dict]           # in checks.py
# window.py
class Window:                      # one per platform: window.of(store)
    def state(self) -> dict
    async def open(self, for_: str, note_id: str | None = None) -> dict; async def front(self) -> None
    # open("upload", id) moves the note to "uploading" itself; a refusal is an exception with `code` ("busy")
    async def leave(self, note_id: str) -> None    # after the store has the new state of a note that was `uploading`; the window stays
# open answers at once; what fails later is in state()["error"]. It raises window.Busy (409), and for a note that cannot be uploaded what the store raises, or FileNotFoundError without its files
# read.py / screenshot.py
def notes_from_payloads(platform, payloads: list[dict]) -> list[dict]   # [{title, published_at, platform_id, numbers…}]; `page_changed` when this and the comments are both empty
def only_known(platform, payload: dict) -> dict   # {"url", "fields": [names]}, and "body" with the notes and comments found in it
def comments_from_payloads(platform, payloads: list[dict]) -> list[dict]   # [{platform_id, title, text, at}], one of the first two may be None; [] when there are none
def match(notes: list[dict], found: list[dict]) -> list[tuple[str, dict]]     # (note id, the found one with its `day`); only published notes
def day_of(published_at: str, now=None) -> int | None; def number(raw) -> int | None; def rate(raw) -> float | None
async def from_pictures(platform, note: dict, pictures: list[bytes]) -> dict   # {"found": {shown, cover_rate, views, likes, collects, comments, shares, follows}, "comments": ["…"]}; screenshot.NotAPicture (a ValueError) for a file that is none
# service.py: the one place that joins the parts
def start(store) -> None; async def stop() -> None                      # timer, tidying at start; from main.py only
async def make_now(store, *, by, topic_id=None) -> dict                 # starts making.make in a task, then after_run
async def after_run(store, run: dict) -> None                           # topic state (what it was before, from the topic's `was`), message to the person
async def on_payloads(store, payloads: list[dict]) -> dict              # match, add_read, add_comments, read_new, refresh, judge -> {"notes": n} or {"error": code}
# learning.py: def refresh(store) -> None; async def judge(store, note_id) -> None
# comments.py: async def read_new(store, note_id) -> None        # kind, same_as, draft
```
