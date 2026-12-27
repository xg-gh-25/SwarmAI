---
name: radar-todo
description: "Manage SwarmAI ToDos: add, list, edit, complete, delete; each todo is a self-contained work packet. Only when the person asks: never proactively. TRIGGER: \"add todo\", \"create todo\", \"my todos\", \"加个待办\". NOT FOR: calendar events."
tier: always
---
# ToDo Skill

> Skill NAME (`s_radar-todo`) is a legacy identifier — kept stable. The SURFACE is
> the person's own list on **Needs You** in the left nav (`swarm:show-todo` opens the page at
> it); finished ones are counted at the end of the page. There is NO "Radar sidebar" anymore.

Manage the ToDo items of the person's own list on Needs You. ToDos are stored in
SQLite (`~/.swarm-ai/data.db`). Reads go
straight to the database; every write that makes or closes a ToDo goes through the
local daemon, so the same admission checks and the same close judge apply to you as to
every other writer.

**A ToDo is admitted only with** a priority (`high` / `medium` / `low`, with one sentence
why), an owner, a next step and an acceptance:

- `--owner person` only when the person alone can do or decide it, with
  `--person-reason`: `intent` (what they want, their own words, a rule for the OS),
  `irreversible` (an irreversible or off-machine act kept for them), `privacy` (their data
  or privacy reaching others) or `account` (their sign-in, account or money);
- `--owner swarm` only for Swarm's own work that waits for something, with
  `--start-when`: a condition a machine can check that does not hold yet. Work Swarm can
  do now is no ToDo: hand it to Swarm Out now (s_swarm-out). Work nobody would miss is
  dropped.

**Core principle:** Every todo is a **self-contained work packet**. When a user
drags a todo into a chat tab or says "work on this todo", the agent must be able
to start executing immediately — no re-discovery, no context hunting.

## Tool

```bash
"$SWARM_BACKEND_BIN" py {SKILL_DIR}/scripts/todo_db.py <command> [options]
```

## Work Packet Schema (linked_context)

Every todo's `linked_context` field stores a JSON object with structured context:

```json
{
  "files": ["backend/core/session_unit.py", "desktop/src/hooks/useChatStreamingLifecycle.ts"],
  "design_docs": ["Knowledge/Designs/2026-03-21-append-message-design.md"],
  "commits": ["81f596c", "a070ca3"],
  "sessions": ["3af6258b"],
  "memory_refs": ["COE:2026-03-20:big-bang-refactor", "Lesson:2026-03-22:invariants"],
  "next_step": "Extract _handle_agent_task_result into dispatch table in session_unit.py",
  "acceptance": "Append message queues during stream, last-message-wins, no content loss on tab switch",
  "blockers": ["Need to verify queue drain in finally block handles CancelledError"],
  "notes": "Design doc v2 approved. Queue-based approach — never stops stream."
}
```

| Field | Required? | Purpose |
|-------|-----------|---------|
| `next_step` | **YES** | Concrete first action. Not vague — an actual step the agent executes. |
| `files` | YES for code todos | Source files to read/modify. Relative to swarmai repo root. |
| `acceptance` | **YES** | How to know it's done. "Tests pass" is not enough — describe the behavior. The close judge checks a claim against it. |
| `design_docs` | If exists | Design docs or specs. Agent reads these before starting. |
| `commits` | If relevant | Related git commits for context (e.g. prior fix attempts). |
| `sessions` | If relevant | Chat session IDs where this was discussed. |
| `memory_refs` | If relevant | MEMORY.md entries (COEs, lessons, decisions) that apply. |
| `blockers` | If any | What's preventing progress. High priority if blockers exist. |
| `notes` | Optional | Free-form context that doesn't fit elsewhere. |

## Commands

### Add a todo (with full context)

```bash
"$SWARM_BACKEND_BIN" py {SKILL_DIR}/scripts/todo_db.py add \
  --title "Implement append-message queue (Phase 1)" \
  --priority high \
  --priority-reason "Messages typed during a stream are lost today." \
  --owner person --person-reason intent \
  --source-type chat \
  --description "Design doc v2 approved. Queue-based append: never stops stream, input always enabled, last message wins." \
  --files backend/core/session_unit.py desktop/src/hooks/useChatStreamingLifecycle.ts desktop/src/pages/ChatPage.tsx \
  --design-docs Knowledge/Designs/2026-03-21-append-message-design.md \
  --commits 3af6258b \
  --next-step "Extract _handle_agent_task_result into dispatch table in session_unit.py" \
  --acceptance "User can type new message during streaming. Last message wins. No content loss. Tests pass." \
  --notes "Kiro reviewed and approved. Queue-don't-kill is the model."
```

**Context args (all optional, but fill as many as applicable):**
- `--files PATH [PATH ...]` — Source files to read/modify
- `--design-docs PATH [PATH ...]` — Design docs for reference
- `--commits SHA [SHA ...]` — Related git commits
- `--sessions ID [ID ...]` — Related chat session IDs
- `--memory-refs REF [REF ...]` — MEMORY.md references
- `--next-step TEXT` — Concrete first action (ALWAYS provide this)
- `--acceptance TEXT` — Definition of done
- `--blockers TEXT [TEXT ...]` — Current blockers
- `--notes TEXT` — Free-form context
- `--linked-context JSON` — Raw JSON (overrides structured args)

**Other args:**
- `--title` / `-t` (required): Todo title
- `--priority` / `-p` (required): `high` | `medium` | `low`
- `--priority-reason` (required): one sentence, why this priority
- `--owner` (required): `person` (with `--person-reason`) or `swarm` (with `--start-when`)
- `--person-reason`: `intent` | `irreversible` | `privacy` | `account`
- `--start-when JSON`: what Swarm's own ToDo waits for before it can start, e.g.
  `'{"kind": "date", "at": "2026-12-31"}'`, `'{"kind": "swarm_out_run", "ref": "so_<id>"}'` or a
  kind the internal toolkit declares; an optional `"note"` names the part a machine cannot
  check
- `--description` / `-d`: Why this todo exists + background
- `--source-type`: `chat` (default) | `email` | `slack` | `meeting` | `integration`
  (not `manual`, the person's own form, nor `ai_detected`: see below)
- `--source`: Source reference (e.g. "Slack #general thread", "email from X")
- `--due-date`: ISO date string (work past it shows overdue; it never closes the ToDo). A
  deadline named in the mail or message the ToDo comes from goes here.
- `--source-ref`: the external object the ToDo is about (a URL, or `<kind>:<id>` such as
  `review:1234`). One open ToDo per object: when one is already open for it, `add` prints
  that one and adds nothing, whatever its title. Give it for every ToDo made from a message
  about something (a review, a ticket, a mail thread), so a second reminder does not add a
  second ToDo.
- `--done-when JSON` / `--expires DATE`: what the ToDo waits for (below).

### What a ToDo waits for (completion conditions)

A ToDo can carry one fact a machine can check. The daemon checks it about every half hour.
When it holds, a ToDo you made (any source type but `manual`) is closed with that fact as
its evidence, which the person sees on the ToDo and can undo with Reopen; a `manual` ToDo,
the person's own, goes to their review instead. No judge runs for a fact. Only the person
changes a ToDo's status, owner or condition through the app's API; you claim work done
with `suggest-done`.

- `--expires 2026-12-20` (on `add` only): a notice that no longer matters after that day
  lapses then. A date is given when the ToDo is made and only lapses it: it never marks work
  done, and it is not attached to an existing ToDo later.
- `--done-when '{"kind": "swarm_out_run", "ref": "<dispatch id>"}'`: done once that Swarm Out
  run is accepted (`"states": ["accepted", "closed"]` also counts a discarded one). A run that
  ends closed without being accepted frees the ToDo: the condition goes, a note says so, and
  it is open work again.
- `--done-when '{"kind": "swarm_out_work", "ref": "<so_… or pl_…>[,…]"}'`: done once every
  run named is accepted and every plan named is finished (`swarm_out plan finish`) with all
  its packages accepted. A Swarm Out dispatch with `--todo <id>` attaches this itself (marked
  `"by": "dispatch"`, which only the dispatch writes), and a later dispatch of the same ToDo
  adds to it; a condition you give is never changed by a dispatch.
- `--done-when '{"kind": "<kind>", "ref": "<object>", "states": ["<state>"]}'`: a kind the
  installed internal toolkit declares (its `toolkit.toml` `[todo_conditions]`), such as a
  review's or a ticket's state. With no toolkit, or a kind it does not declare, the condition
  is never checked on this machine and the ToDo stays as it is.

Use a condition when the text would otherwise say "after X is merged", "once the run is
done" or "before <date>". A condition waits for a fact still to come: a date already past is
refused. `update <id> --done-when clear` removes one. When the person reopens a ToDo, its
condition is removed.

### List todos

```bash
"$SWARM_BACKEND_BIN" py {SKILL_DIR}/scripts/todo_db.py list           # compact: active only (pending + overdue)
"$SWARM_BACKEND_BIN" py {SKILL_DIR}/scripts/todo_db.py list --all      # all statuses
"$SWARM_BACKEND_BIN" py {SKILL_DIR}/scripts/todo_db.py list -s handled  # specific status
"$SWARM_BACKEND_BIN" py {SKILL_DIR}/scripts/todo_db.py list -v          # full work packets for all items
```

Compact output includes the `next_step` hint:
```
  ⏳ 🔴 [a30ac3d8] Implement append-message queue → Extract _handle_agent_task_result...
  ⏳ 🟡 [78d62711] Review Kiro commits → Read recent git log and identify catch-vs-eliminate patterns
```

### Get a specific todo (full work packet)

```bash
"$SWARM_BACKEND_BIN" py {SKILL_DIR}/scripts/todo_db.py get <todo_id_or_prefix>
```

Output is a **full work packet** — human-readable header + JSON payload:
```
======================================================================
TODO: Implement append-message queue (Phase 1)
======================================================================
  ID:       a30ac3d8-...
  Priority: 🔴 HIGH
  Status:   pending

  WHY: Design doc v2 approved. Queue-based append...

  NEXT STEP: Extract _handle_agent_task_result into dispatch table

  DONE WHEN: User can type new message during streaming...

  FILES:
    - backend/core/session_unit.py
    - desktop/src/hooks/useChatStreamingLifecycle.ts

  DESIGN DOCS:
    - Knowledge/Designs/2026-03-21-append-message-design.md
---JSON---
{ ... full structured data ... }
```

Short ID prefixes work (first 8 chars is usually enough).

### Update a todo (context merges)

```bash
"$SWARM_BACKEND_BIN" py {SKILL_DIR}/scripts/todo_db.py update <todo_id> \
  --files backend/routers/chat.py \
  --next-step "Wire queue drain into SSE disconnect handler" \
  --blockers "Need to verify CancelledError path"
```

Context **merges intelligently**: list fields (files, commits, blockers) extend
without duplicates; scalar fields (next_step, acceptance) overwrite.

### Change status

```bash
"$SWARM_BACKEND_BIN" py {SKILL_DIR}/scripts/todo_db.py status <todo_id> in_discussion
"$SWARM_BACKEND_BIN" py {SKILL_DIR}/scripts/todo_db.py status <todo_id> cancelled --said "<the person's sentence>"
```

Moving an open ToDo between `pending`, `overdue` and `in_discussion` is yours. `handled` is
never set here: claim the work with `suggest-done`. `cancelled` and `deleted` only on the
person's own words of this turn: `--said` is the whole sentence of their message in which
they ask for it, copied exactly; the daemon checks it against their message and refuses
anything else. A closed ToDo is reopened only by the person, in the app.

### Claim a ToDo's work as done

```bash
"$SWARM_BACKEND_BIN" py {SKILL_DIR}/scripts/todo_db.py suggest-done <todo_id> --note-file <file> \
  --evidence commit:<sha>@<repo path> --evidence file:<path> --wait 300
```

Any agent's word that a ToDo is done is a claim for the close judge: an independent,
sealed session that sees only the ToDo (its acceptance and next step) and your evidence,
never this conversation. Name the evidence that shows the work is done:
`commit:<sha>[@<repo path>]`, `run:so_<id>` (an accepted Swarm Out run), `file:<path>`, or
`todo:<id>` for a ToDo that duplicates that open one. Evidence that does not resolve is
refused before any judge runs. The judge answers:

- `close`: Swarm closes the ToDo, with the judge's record on it (the person can Reopen it);
- `not_done`: what is missing goes into the ToDo's notes; do it and claim again. After the
  third `not_done` the ToDo is open work again, and a new claim waits for a new hand-off or
  the person's Reopen;
- `needs_person`: the ToDo goes to the person's review with the reason.

`--wait N` waits up to N seconds for the verdict; without it, read it later with `get`.
Add `--done-when` instead when the work is finished by a fact that comes later (the Hive
run it went to being accepted, a review being merged): the ToDo then waits for that fact
and closes on it, with no judge.

### Delete a todo

```bash
"$SWARM_BACKEND_BIN" py {SKILL_DIR}/scripts/todo_db.py delete <todo_id> --said "<the person's sentence>"
```

Only on the person's own words of this turn, as for `cancelled`. A hard delete is the
person's, in the app.

## Linked context

> **Attach the material.** When a chat todo references a design doc, spec, report,
> or any document the work depends on, put its workspace-relative path in
> `--design-docs` (and source files in `--files`). The opened ToDo shows
> this material so the executing agent — and the user reviewing it — has everything
> in the work packet. A chat todo about work-with-a-doc that omits `design_docs`
> is an incomplete work packet.

### Only the person asks for a ToDo

**Create a ToDo only when the person asks for one in this conversation** ("add a todo",
"加个待办", "remind me", "put this on my list"). Never create one on your own: not for
action items, blockers or follow-up work a conversation surfaces, not at the end of a
task, not for work you decided to leave for later. Say that work in your reply instead.
(The person's rule, 2026-12-24.)

Nothing else creates a ToDo: the backend refuses an `ai_detected` one (a run's or a Hive's
leftover, a Bot, the session summary), so `add` does not accept `--source-type
ai_detected`.

A ToDo you create because the person asked is a `chat` ToDo; give it `--description`
(why, and what they asked), `--next-step`, `--acceptance` and `--files`.

## Lifecycle

Open ToDos (pending, overdue, in_discussion) are never closed on a timer; a pending or overdue one of
the person's left untouched shows in Needs You (one of Swarm's is Swarm's own matter). A ToDo's
work runs only when the person takes it (the ToDo page's hand-off or "do in a chat tab", or
their words in chat): nothing starts a ToDo by itself. A ToDo
dragged into a chat is `in_discussion` while that chat runs, and back to `pending` when it
ends. Handled, cancelled and deleted ToDos are appended to
`Knowledge/Archives/todo-archive.jsonl` and removed from the DB 14 days after their last update.

## Integration Notes

- **DB location**: `~/.swarm-ai/data.db` (SQLite, WAL mode)
- **Workspace ID**: Always `swarmws` (single-workspace model)
- **Frontend refresh**: the list is read when Needs You is opened. A new ToDo appears
  then; one that waits for the person's confirmation is among the things to decide there.
- **Writes through the daemon**: `add`, `suggest-done`, a cancel and a delete call the local
  daemon (`SWARM_BACKEND_PORT`, as this session: `SWARM_CALLER_KEY`); `update` and a move
  between open statuses write SQLite directly (WAL mode, safe with the backend's reads).
- **Drag-to-chat**: When the user drags a todo into chat, frontend sends the todo ID.
  That is the person taking it: the agent calls `get <id>` to load the full work packet,
  then executes. Never start a ToDo's work the person did not take.
