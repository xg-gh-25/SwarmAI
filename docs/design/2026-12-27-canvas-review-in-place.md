---
title: Canvas — read, comment, edit and finish in one place
created: 2026-12-27
updated: 2026-12-29
status: active
---
# Canvas: read, comment, edit and finish in one place

Accepted by the person on 2026-12-27, with the clickable mockup next to this file
(`2026-12-27-canvas-review-in-place-mock.html`, opens offline; the steps are on top).

## Why

People leave the Canvas because it only works fully for Markdown. In one month a user's
sessions listed 87 Markdown and 62 HTML outputs; every batch of comments sent from the
Canvas (27) was on Markdown, none on HTML, because HTML cannot be commented on. A quarter
of 138 comments were one-glance edits ("remove", a name), each costing a whole turn. After
a round nothing says what changed, and there is no version to go back to.

Speed was not the reason (nothing here began as a performance rewrite). Files of megabytes
came later: section 9.

## One rule

One bottom bar, one kind of comment, one line of versions, the same for every file type.

## 1. Reading: drag to any width

- The grip between chat and Canvas is the main control. Chat may go down to 300 px, Canvas
  to 320 px (the 480 px chat reserve goes). Dragged past the left end, the chat folds to a
  strip and the Canvas has the row; past the right end, the Canvas folds to its strip. Both
  drag back out. A double click switches between full row and the last width. The width is
  remembered. The content rescales while dragging, at most one layout per frame.
- "Expand" becomes "full row", the same state as dragging to the end; Esc leaves it. The
  folded chat strip says what Swarm does: working, or **waiting for you** (amber).
- Tone: one sheet, no line. The chat keeps its own colour. The Canvas half is one small step
  from it toward the window's colour, same hue, melting in at the grip; the file card is one
  step further. Each strip keeps the tone of its side.
- The grip is neutral, never blue.

## 2. One bottom bar

The floating ink group at the bottom left, for every type: `Preview · Edit · Changes |
Comment · zoom or page · version · send out`, and at the right the comment count and Send.
The HTML corner buttons and the PDF, image and table toolbars move into it. When narrow it
keeps the icons only, then wraps. The list stays on top as it is; rows show the readable
output name the Outputs page uses, the path on hover. A search in the header opens earlier
outputs (the Outputs page's own list).

## 3. Comments

| Type | How | Anchor |
|---|---|---|
| Markdown, text | select text, or click a block in comment mode | quote + source lines |
| HTML | select text, or click a block in comment mode | quote + element path |
| Image | drag a box | box, and a crop for the agent |
| PDF, table (later) | select / box; click a cell | page + box + text; row + column + value |

- Outside comment mode a page behaves as always.
- HTML: the in-app preview asks for the page with one extra parameter; the backend appends a
  small script. Both sides talk by `postMessage`: page → Canvas: selection, clicked block,
  scroll, Esc; Canvas → page: comment mode, scroll to, mark blocks. The sandbox is not
  loosened. The Canvas accepts messages only from that frame's window and treats them as
  data: at most one pending comment comes of them, never a send. A page whose own policy
  blocks inline script gets a whole-page comment only.
- The page's side (`backend/templates/canvas/page.js`, appended by `core/canvas_page.py` when
  the preview asks with `canvas=<number of this load>`) speaks only to a window that has one of
  the App's origins: any website can frame a local page, and must learn nothing from it. Every
  message repeats the load's number, so a page the frame moved on to is neither heard nor told
  the person's comments. The app's side is `file-viewer/htmlPage.ts`.
- **A page that fails while it loads says so.** The sandbox gives a page no storage and no document
  of a frame inside it, so a page that needs one stops there and may stay empty; the person saw
  that and nothing else. A second small script (`backend/templates/canvas/load.js`) is the first
  thing in the page's head, since `page.js` at its end comes after the page's own scripts have
  failed, and does not run at all in a page that is cut off. It never goes before the doctype,
  into a tag or into a comment, and takes itself out of the page before anything else runs.
  - It posts one message a load, `failed {why, text}`: the first uncaught error or unhandled
    rejection until one second after `load`, or the person's first press after it. `why` is
    `refused` for what the sandbox refuses, else `script`. A frame's document is null there and
    throws nothing, so reading one counts by itself. A refusal or an error the page takes care of
    is none (most pages that keep a theme try storage and do without), nor is the browser's own
    `ResizeObserver loop` notice.
  - The Canvas shows one line above the page, in the flow so that it covers nothing: that it may
    not show fully here and why, Details with the error's own words as text (at most 300
    characters), and Open in browser. It goes with the next load, and is not shown over the source.
    The page can say it at any moment, so for the first 400 ms its buttons take no press: that one
    was meant for the page. A page that says it again and again is heard three times an address.
  - The agent reads it in its next "Current UI State", under the file (`page_failed`,
    `page_error` in the snapshot), with the error's words marked as written by the page and without
    characters nobody can see.
  - The sandbox stays as it is.
- **An open by the agent may come before its file.** The command leaves when the model asks for
  it, before the tools of the same message have run. A 404 is tried again for about 5 seconds, and
  once more when the answer ends (in a tab that is not on screen: when the person is back and it
  ended); until then it is `pending`. A newer open, or the person changing the Canvas or going to
  its Changes or Runs, ends it; what the Canvas opens by itself does not. A click of the person is told at
  once, as before (`hooks/useCanvasHost.ts`).
- What the page says counts only while the keys are in it, as after a real click or key there.
  An open box with typed words stays on its block whatever the page says; an empty one goes to
  the block clicked next. A press on the box's buttons within 400 ms of the box appearing or
  being moved does nothing, nor one on "Attach to chat": it was meant for something else.
- Without a mouse: in comment mode ↑ and ↓ move the outline from block to block, Enter comments.
  Escape in the page goes to what is on top in the app, when that works beside the page (the
  comment box, the list, the full row), never to a dialog.
- Comments on several files go out as one message.
- Word previews run no script on purpose; they get whole-file comments.
- Pictures, as built (`renderers/ImageRenderer.tsx`, `utils/pictureBox.ts`, `services/pictureCrop.ts`):
  a box is kept as fractions of the picture with the picture's size in pixels, and drawn from
  where the picture is, so it stays on its place at every zoom. A click makes a small box. By
  keyboard: Enter puts one, the arrows move it, Shift+arrows size it, Enter comments.
  The message says where the box is in words and in the picture's own pixels, and carries the
  cut-out part with some room round it, at most 1,568 px long, for the first 8 boxes; the others
  have their numbers, and a picture that is gone or has another size now is said. The parts are
  cut when the message is made and are images of that very message; behind a draft they are in
  the message box with their text, and a message that carries the text without them leaves the
  comments pending. SVG files are shown as text and take no boxes.

## 4. After a round

- Every comment says "changed here" or "no visible change". A program decides: the sent
  version and the version after the turn that read the batch are compared at the anchor,
  mapped through the diff between them (never "the same line number"). HTML compares text
  and source, never size.
- Changes are drawn on the preview (old text struck through, step through them, take one
  back). An HTML preview keeps its scroll position and `#hash` over a rewrite.

As built (`file-viewer/review/`, `common/changes/`, `common/RoundComments.tsx`):

- **Asked once.** When the turn is over the app reads the comments and the shown file's
  versions, once each; both answers wait for the end-of-turn pass (`canvas_turn.passed`).
  Nothing is asked while a turn streams. When the turn's version is not the text on show (a
  program wrote the file, so no `file_changed` came), the file is read again.
- **The round** compares with the version the person last saw: the newest one known before the
  turn, or their own save while it ran; for a file opened later, the one before the turn's. It is over with an edit, a restore
  or the next turn. Closing it or commenting only stops the drawing. Taking a change back is
  no edit: the rest stays.
- **Markdown:** a change is what changed in one top-level block, a block that was added, or
  lines that are gone. It is one more step of the preview's own rendering (`rehypeChanges`),
  by the lines the blocks carry; the words come from `utils/lineDiff`. Code, a formula and what
  the preview does not draw are framed whole, the old lines above. In Edit "Changes" stays the
  comparison with the original.
- **A comment's place on a page** comes from the two versions: what it is now, or what took its
  place; when nothing did, the person is told that it is not in the file any more. A version that
  could not be read says "cannot tell" and is asked again when the list is opened.
- **Escape** goes back from an older version to the newest first, then closes the changes, then
  does what it did before. The focus goes to the control that opened what was closed. (An
  older page has no script of the app's: once the keys are in it, Escape is the page's.)
- **Any other text** has them in the existing line view, each with its Take back, at any size
  (section 9).
- **Take back** gives exactly the changed lines their old text, in the file's own line ends,
  through the editor's one save.
- **HTML:** both versions are parsed in the app (`DOMParser`: nothing runs, nothing loads). One
  message kind, app → page: `changes {items: [{path, text}], at}`; the page outlines those
  parts and scrolls to `at`. It is told its own words only, never the old ones (nor the
  quote of a comment whose place changed), which are in the comment list. What a script draws
  is not in the source, so it is not compared.
- **An HTML comment** is "changed here" when the element's source differs, unless the same
  element is still there one place further. "Cannot tell": the place is not in the source or
  was lost while its words are still there, or the element is as it was but the page's styles
  or scripts are not. That last case would otherwise say "no visible change" of a text that was
  made larger by a style sheet.
- A selection in the Markdown preview has its source lines now, so the backend settles it like
  one made in Edit.
- Comments of the round on other files are decided when their file is shown or the list is
  opened ("2 to look at" until then).

## 5. Direct edits

- Selection bar: Comment · Edit · Delete · Ask. A double click edits a block in place;
  leaving it saves; there is an Undo.
- Markdown: the whole top-level block becomes its own source text, written back by its line
  range; every other byte stays (CRLF too).
  Built (`desktop/src/components/common/blockEdit/`): the preview stands still while a block
  is open; on leaving, the block is looked up in the text as it is then, and only a block
  that is certainly there unchanged is written, else the conflict question is asked. The
  double-clicked word is selected in the box and the selection bar stays until something is
  typed or the selection moves.
  Delete is offered only where the source says exactly what is selected. Front matter is
  edited in Edit.
- HTML: only when the clicked block maps to one text node of the source outside script,
  style and attributes, with the same decoded text; the new text is escaped. Anything a
  script drew becomes a comment. "Occurs exactly once" is not a safe test: strings inside
  scripts occur once too.
  Built (`desktop/src/components/file-viewer/pageEdit/`): a double click, or Edit in the
  selection's bar or the file's, opens the app's box over the words; Enter, Tab or a press
  elsewhere saves. The page sends one more message kind, `edit {text, path, rect, page, node}`,
  and the app may ask for it (`edit`). `node` names one text of one element and says what is
  shown there and around it. That is only compared: what the box shows and what is replaced is
  the file's source, read when the edit begins and parsed with positions (parse5, loaded then).
  It is certain when the path leads to a text node that says the same, and that text is there
  once in the page and in the file, or else the 1,000 letters on each side are the same too and
  fit only that place. Only the characters that change are written; entities and line breaks of
  the rest stay. The file is read and written with its own line ends (`exact`, section 6), so an
  undo gives back its very bytes. A page that names another encoding, or none and is all ASCII,
  gets character references.
  While the box is open the page takes no press, a page that takes the focus does not end the
  edit, and a box a page's message opened takes no key until none came for 400 ms: what was
  being typed into the page is not for the file. Text the box cannot open for goes to the
  comment box with why; when nothing may be edited now, the word stays picked for a comment.
  By keyboard: Comment, ↑ ↓ to a block, Edit in the file's bar; again for its next text. Undo
  stays in that bar until the next edit, a turn, or leaving the page.
- In a long document every entry of a list is a block of its own (section 9), so an edit there
  opens and writes that entry.
- Not while this chat's turn runs. Every save checks the revision it was read at; a file that
  changed on disk is never overwritten. Files outside the workspace stay read-only.
  On the person's own computer one opens wherever it is, with a line above it that says so; it
  takes comments and has no versions.

## 6. Backend contract (versions and comments)

### Every save checks its revision
`GET /api/workspace/file` returns `revision` for every text file. `PUT /api/workspace/file`
refuses with 409 when the body's `expected_revision` is a string and the file's current
revision differs, returns the new `revision`, and keeps the file's newline style. A caller
that sends none is served as before. With `exact` in both, the text has the file's own line ends
and is written as it is.

### Versions (`core/output_versions.py`)
A version is a whole copy of one listed output, kept in the app data dir.

- **When:** before a batch of comments goes out; before and after a person's save; at the end
  of every turn, for each file the session lists (`core/session_outputs`) whose content
  differs from its newest version. The turn-end pass compares content; it never relies on
  `file_changed` events, which miss files written by a program the agent ran. It runs on the
  `canvas_session` pool, stats before it hashes, and adds nothing to the send or stream path.
- **Store:** built on `core/preserve.py` (atomic entry, digest, restore that saves the current
  file first), as its own kind with its own caps: 20 per file, 30 days, 500 MB in all, at most
  20 MB a file, pruned on every write. Versions never count against, nor evict, the safety
  copies `preserve` keeps. Code in a git repository is not versioned.
- **Number:** `n` grows by one per file and is not reused after pruning.

```
GET  /api/canvas/session/{sid}/versions?path=<abs>
     → {versions: [{id, n, by: "swarm"|"person", why, at, size, revision, current}],  newest first
        revision, restorable}   what the file is now ("" gone); whether it may be written
GET  /api/canvas/versions/{id}/content → {content, encoding}      415 when not text
GET  /api/canvas/versions/{id}/raw     → the bytes, same headers and CSP as /workspace/file/raw
POST /api/canvas/versions/{id}/restore {expected_revision} → {revision, version}
     409 when the file changed; the same write rules as PUT /workspace/file
```

`why` is `{kind: "created"|"turn"|"comments"|"edit"|"restore", count?, n?}`, never a sentence:
the app words it in the user's language.

### Comments (`core/canvas_comments.py`)
One JSON file per session next to its outputs record; deleted with the session.

```
GET    /api/canvas/session/{sid}/comments → {comments: [Comment], root: "<the workspace's folder>"}
POST   /api/canvas/session/{sid}/comments {comment} → {comment}       create or change a pending one
DELETE /api/canvas/session/{sid}/comments/{id}
POST   /api/canvas/session/{sid}/comments/sent {ids, client_id} → {comments}
POST   /api/canvas/session/{sid}/comments/clear → drops the settled ones
GET    /api/canvas/session/{sid}/messages/{client_id} → {state: "left"|"waiting"|"none"}

Comment = {id, path, text, state: "pending"|"sent"|"changed"|"unchanged", created_at,
  anchor: {kind: "text"|"block"|"region"|"cell"|"file", quote?, line_start?, line_end?,
           element_path?, page?, box?: [x, y, w, h] as fractions,
           size?: [width, height] of the picture in pixels, row?, column?,
           heading?, diff?: "added"|"removed"|"unchanged", old_line?},
  batch?: {client_id, sent_at, version_id}, settled_at?}
```

```
GET  /api/canvas/pictures/{sha256} → a picture that was sent in a chat; 404 for any other file
POST /api/canvas/pictures {name, sha256} | {name, data, media_type} → {path}
```

- `sent` is called once the message really left (not while it sits in a draft). It takes a
  version of each file first. `client_id` is the chat message's own id.
- The app keeps one list per session (`services/canvasComments.ts`). A message that waits in the
  queue, or whose request ended without a receipt, is asked about with `messages/{client_id}`
  until it left (`sent`) or is gone (pending again), also after a restart; until then its
  comments are in no other message. Comments put behind a draft stay pending until a message
  with that text leaves. What the backend did not take yet is kept in the app's local storage.
- Before a chat's first message there is no session, so the list is the tab's and is kept whole in
  the app's local storage. When the tab shows its session, the list becomes the session's: the
  comments are saved there, and a message that left meanwhile is told then. Closing the tab
  before that drops them.
- A receipt can be taken back: all chat slots stay busy, the message goes to the queue and is
  cancelled there, or is handed back to the app. The backend then makes its comments pending
  again (`canvas_turn.taken_back`); `sent` for a message that is not there answers 409, and the
  end of a turn takes back any batch whose message is gone.
- `heading` is the section above the lines, for the message. `diff` is the side of a comment on
  a diff line; a removed line has `old_line` and no `line_start`, so it is not compared.
- A batch settles at the end of the turn that read its message. A text file's comment is
  compared as in section 4. A comment the backend cannot compare (HTML, a region) stays
  `sent` with `settled_at` set and the app decides from the two versions.
- Settled comments are shown until the person is done with them or the next batch left: the app
  calls `clear` right before that batch's `sent`.
- At most 500 comments a session (the oldest settled one makes room), 4,000 characters of text and of quote each.

## 7. Send out

Done here: copy with formatting, copy path, attach to the next message, save a copy to a
folder (remembers the last), open in the browser or default app. Handed to Swarm, written
into the chat box and not sent: export to Word, mail draft, and destinations the user adds
(a name and one sentence). The product names no destination of its own.

As built (`file-viewer/SendOut.tsx`):

- What goes out is the file on disk; an unsaved edit is said in the menu, not included.
- The formatted copy is written by a `copy` event inside the click: the packaged app's
  webview refuses the Clipboard API. A long one is written by the desktop shell
  (`src-tauri/src/rich_copy.rs`), see section 9. Its HTML is built from an allowed list (no script,
  style sheet, class or colour, no picture with an address); a script-drawn part of a page
  is not in it.
- The desktop shell shows the folder dialog and writes the copy (`src-tauri/src/save_copy.rs`);
  the page has no permission to write files. The file is created, never written over. In a
  browser it is a download.
- `GET /workspace/file/raw` takes `session_id` and then reads what `GET /workspace/file` reads
  for that session, so a listed file outside home can be saved too, as can any file the person
  opened on their own computer; with `download` it has no
  size limit and is sent as an attachment.
- Attaching has no message of its own: the message box shows the file, or why it refused it.
- Destinations are `send_out_destinations` in the app's settings (`PUT /settings`, the
  person's only).
- A view without a chat (a file beside a page, the Outputs page) has the first group only.

## 8. The Canvas is the session's whole work surface

Three tabs stay: Outputs, Changes and **Hive Runs** (`CanvasRuns`), the last with the same
rule for when it shows, the same count and the same amber as before. Added, from a month of
one user's messages:

- **Mark up a screenshot.** 104 messages carried one, at least 54 about what is wrong on a
  running screen. An image in the chat opens in the Canvas and takes boxes, like any image.
  As built (`services/chatPictures.ts`): a sent message shows its pictures (it only named them
  before), and a click on one, on one in the message box or on one in an answer opens it. One
  that is no file yet becomes one under `Attachments/`, where the chat keeps every attachment
  (`core/message_attachments.keep_in_workspace`): the same name and bytes are one file, so the
  comment names the path the agent was given.
- **Comment on a changed line** in the Changes tab, into the same pending list. As built: every
  line of a diff there has its number (the new one, a removed line's old one), which opens the
  comment box; ↑ and ↓ go from number to number.
- **Files a Hive run brought back** are listed as outputs of the session that answers for it:
  the documents placed in the Brain (core/hive_files `list_outputs`), once per session, also in
  one that takes the run over. Commits that landed stay under Changes, as for any repository.
- **An outline and find** in a Markdown preview (a third of the documents have more than ten
  headings; find works only in Edit today).
  Built (`desktop/src/components/common/previewFind/`): the outline is offered from three
  headings on and reads them off the blocks the preview marked from the parsed document; find
  shares the bar and the word with Edit, starts at the first match from what is in view, and
  paints its marks without touching the page. A heading in a quote or a list is not listed.
  In a long document both read the whole file, not the page (section 9).
- **Page number of an HTML deck** in the bar, a jump, and the page in every comment.

Not now: opening a running web page in the Canvas. Many pages refuse to be framed, their
sign-in does not carry over, and an element of another origin cannot be named. Screenshots
come first.

## 9. Large files

Added 2026-12-28 at the person's request: a Markdown file of 2 MB opens rendered and is read,
searched, commented on and edited like a small one. It replaces the rule of the outline and find
part "files over 100,000 characters show as plain text: find works, no outline". The bar: no
frame longer than 100 ms in WebKit, whatever the person does. `desktop/scripts/canvas-large-files`
makes the files and measures it, for every kind of file.

- **Markdown** (`common/longMarkdown/`), from 30,000 characters on. The text is read in pieces
  from the top, a few milliseconds at a time, each piece by the parser of a short document; every
  entry of a list is a block. What a piece cannot know by itself is given to it: the addresses of
  links by name, the numbers of footnotes and entries, whether a list is loose. After an edit
  only what changed is read again. Only the blocks near the screen are drawn (`common/windowed/`,
  also the long line view), each by the renderer of a short document. The height of a block is a
  guess until it was drawn; when it turns out otherwise what is read does not move.
- **Select all and copy** (`common/useSelectAll.ts`, `LongView.copyOf`). In a preview, long or
  short, "select all" is the preview's document and nothing round it, by the key and by the menu:
  the browser's own took every word of the window. It selects the box, not what is in it, so what
  comes on the page while one scrolls is selected too, and a click ends it. Copy puts all of it on
  the clipboard, and all of any selection that reaches over blocks that are not there: the text a
  browser makes of a short document, and the HTML of "Copy with formatting". Both are made from what
  each block noted when it was read (`longMarkdown/blockHtml.ts`), so 2 MB are put together in some
  30 ms. A copy asked for while the file is still being read waits for the rest, and says so.
- **The clipboard itself.** WebKit makes a page of any HTML it is given for the clipboard, to look
  through it, in one go and whichever way it is given: 0.6 to 0.8 s for 2 MB. So the desktop app
  gives a long copy to its shell, which writes it without the page. In a browser with that engine
  (Safari) the wait stays.
- **A line of a million characters in Edit.** The editor library guesses the height of the part that
  is not drawn, and wrongly after a change: the whole line came on the page (0.5 s), or the text
  stood far from an empty view. It also draws all of the line the caret is in once that is out of
  view. Both are closed in `LongTextEditor.tsx` (`sizeSpaces`, `caretLine`); the first replaces a
  function the library does not document, and a test says when it is gone.
- **What asked the page asks the document** (`LongView`): the outline, find, a comment's lines, an
  edit's block, the changes of a turn, the copied text. A block with the focus, a selection or an
  open box stays on the page.
- **Edit** (`common/longText/`), from 20,000 characters on: CodeMirror, which draws the lines near
  the screen; loaded when it is first needed. Save, find, comments, review and shortcuts stay the
  editor's. A file with Windows line ends keeps them. Text wraps between words, here and in the
  text box of a short file.
- **An HTML preview** gets its page in parts of 200 KB with a short pause between them, so the
  browser lays it out part by part. The sandbox is what it was.
- **Changes** of a long file: compared at any size, the rows near the screen drawn.

- **What a turn changed** in a long list is one change for each entry, with that entry's own old
  text (`changes/textChanges.ts`): compared with all of the old text one by one, a thousand
  entries took over a minute.
- **While a file is still being read** (a few seconds for 2 MB) the find bar and the outline say so.

What is not as in a small file, and why:

- The browser's text-to-speech reaches what is on the page only.
- A copy has the formatting of "Copy with formatting", without the app's own colours, which the
  browser puts into the copy of a short document; a formula is its source, and the words of a code
  block's own bar ("Copy") are not in it.
- Code, a comment or a formula of more than 30,000 characters is shown in parts and without
  colours; a line of more than 12,000 characters is shown as its source and edited in Edit.
- A table of more than 8,000 characters is drawn in several parts with columns of one width; a
  screen reader hears the column names with the first part only.
- In the line view, a line of more than 6,000 characters shows 2,000 of them, round what changed.
- Syntax colours in Edit stop at 100,000 characters, an SVG or a diagram past its own limit is
  shown as its source: each is drawn at one go by a library or the browser (`editorLimits.ts`,
  `filePreviews.tsx` hold the measured reasons).
- Still over 100 ms: a formatted copy of a very long document in Safari (see "The clipboard itself").

## Not done

Drawing PowerPoint pages; direct edits of CSV, Excel, Word; files of a Hive session; moving
layout by dragging; several people's comments; a second chat box; widening by itself.

## Order

| Part | What | Waits for |
|---|---|---|
| 1 | Bugs: PDF steals the arrow keys, the comment box has no focus, line numbers drift on wrapped lines, HTML read twice, saves overwrite blindly | – |
| 2 | Markdown direct edit | 1 |
| 3 | Dragging, full row, tone, one bar, names, search | 1 |
| 4 | Section 6: versions and comments | – |
| 5 | HTML comments, several files in one message, staying in place, image boxes | 3, 4 |
| 6 | Changes on the preview, each comment's outcome, taking back, versions menu | 4, 5 |
| 7 | HTML text edit | 5, 6 |
| 8 | Send out | 3 |
| 9 | PDF and table comments, if they prove needed | 5 |
| 10 | Files a Hive run brought back listed as outputs | – |

Outline and find belong to part 3; screenshots, changed lines and deck pages to part 5.

## What must hold at the end

1. With a PDF open, arrow keys in the chat box move the caret. The comment box takes typing
   at once. A line number clicked on a wrapped file comments on that line.
2. For each type: a comment goes out with its quote and place; it stays when nobody received
   it; a pending one survives a restart.
3. A page that forges messages gets at most one pending comment and sends nothing; the
   sandbox attribute is unchanged.
4. After a rewrite an HTML preview is where it was. A line inserted above a comment does not
   make it "changed".
5. A Markdown block edit leaves every other byte alone. Text a script drew is never written.
   No save overwrites a file that changed on disk.
6. A file written by a script the agent ran has a version. A restore can itself be undone.
   Pruning takes the oldest and never a safety copy.
7. The grip goes end to end and back with nothing overflowing, the width survives a restart,
   and Canvas changes do not re-render a streaming message list.
8. In a session that dispatched to a Hive the Hive Runs tab, its count and its amber are as
   they were before this work; in one that did not, there is no such tab.
9. Every block of a long document can be reached, drawn as in a short one; what is read stands
   still while one scrolls, drags the divider, or the file is written anew.
