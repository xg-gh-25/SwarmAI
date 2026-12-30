---
title: One backup system for what cannot be made again
created: 2026-12-30
updated: 2026-12-30
status: active
---
# One backup system for what cannot be made again

Status: in force. Code: `backend/core/store_backup.py` (files, the schedule, `take`),
`store_databases.py` (databases), `store_backup_folder.py` (the folder), `store_restore.py`
(Settings), all of it under `<app data dir>/backups/`.

## Why

The two databases were in no automatic backup, so whoever was about to touch one made a full
copy by hand: twelve gigabytes of them on one machine, with nobody to remove them, and
migrations rebuilt tables with no copy at all. One owner, one place and one command replace that.

## What is covered

| Store | How often | Kept | How to get it back |
|---|---|---|---|
| Files: `.context`, `Projects`, `Knowledge/` (`Library`, `Notes`, `Designs`, `Reports`, `DailyActivity`, `Learned`, `Meetings`, `Handoffs`, `Archives`, `JobResults`, `Mockups`), `Attachments`, `Services/social`, and the files chats point to (`<app data dir>/attachments`) | every hour | last 24, and one per day for 14 days; an unchanged file is a hard link | Settings > This app, or `restore <snapshot> <path>`; the files chats point to, named by their content, only by `restore <snapshot> chat-attachments` |
| `data.db`: chats, sessions, ToDos | every day | the last of 7 days, then of 4 weeks | Settings > This app (in use after the next start), or `restore <copy> data.db` (a new file) |
| `ingestion.db`: what was learned (CDF) | every day | the same | the same |
| Both databases and the files, before a risky change | on demand | newest 3, for 14 days | the same |

**In no backup:** `Knowledge/Pollinate` and `Services/motion-video` (produced decks and videos,
large), `config.json` and `secrets.json` (settings and keys), any other folder of the workspace.
Settings lists them as they are on that machine.

**What a copy holds.** Everything the database holds: chats word for word, and the access data
kept in it (a channel's token, a Hive's password, an MCP server's settings), without which a
restored store would have lost its connections. A copy never leaves the machine and only its
owner can read it (folders 0700, files 0600).

## What must hold

1. **A copy counts only once it was checked.** The rows are counted and the store is copied in
   one read transaction; the compressed file is unpacked again, passes `quick_check` and holds
   those rows. One that fails is removed and the older ones stay.
2. **Only what is proven to be made again is left out** (`store_databases.LEFT_OUT`): the two
   search indexes, and the index entries of Knowledge files. The entries of mounted folders and
   bound repositories are kept: their files may be away, and nothing would read them again. A table
   added later is copied.
3. **Nothing goes before something newer is there.** Pruning follows a new checked copy; days
   that hold a copy are counted, not the calendar's; the newest copy of each database is never
   removed.
4. **One command before a risky change**, for agents and for product code:
   `py -m core.store_backup take --why "<words>"`. A database that did not change since its
   newest copy is not copied again.
5. **A migration that drops, deletes or rebuilds stored data of `data.db` does not run without
   it** (`SQLiteDatabase.checked_copy_first`); a start that cannot make one stops there, unless
   the step only gives space back (it is then left out) or the store itself is damaged (it is
   set aside and the person is asked, as at any start that finds a damaged store).
   `ingestion/store.py` keeps its own single copy instead: every opener passes through it holding
   the store's lock, and waiting there for a copy of a large `data.db` would stall every reader.
6. **A store is never swapped while it is in use.** Going back lays the copy beside the store
   and records the person's choice; `core/data_safety` puts it in place at the next start and sets
   aside what was in use, never while another backend is using it.
7. **What is put into `backups/` by hand is removed after 30 days** on which SwarmAI ran, logged, and only while a newer
   checked copy of every database exists. What was there before this version first ran is never
   touched. A `README.txt` there says so. Nothing outside `backups/` is removed.
8. **The disk is not filled.** 2 GB stay free (200 MB for a copy a migration needs, or a full disk
   would stop the app from starting). When it does not fit, Settings says so and the older copies
   stay; memory, the Brains and the library are still backed up when only the larger folders do
   not fit (a file of those stays in its earlier version). `take` then fails: it never says less.

It runs in every form of the backend that owns the data dir (macOS daemon, Windows / Linux
desktop, Hive), not on an Elastic Workers microVM. The databases follow the hourly snapshot in the
same low-priority thread, never at the start.

## Measured

A `data.db` of 1.5 GB (half of it search index) on a Hive: 22 s for a checked copy of 294 MB, 20 s
for a restore with its indexes. While it was made the event loop was held up by 6 ms at most and a
chat's write took 1 ms.

On a Mac, with a real `data.db` of 1.5 GB and an `ingestion.db` of 300 MB: 36 s for both checked
copies (360 MB and 107 MB; before the pages the store had freed were zeroed: 452 MB), 18 s for a
restore, and chats, sessions, ToDos and search results were the same after it.

## Decisions

- This replaces the decision of 2026 to keep retention inside the `ingestion.db` migration only,
  made when that was the only store looked at. Its two concerns stand: no database's only copy
  goes by age, and there is no more machinery than the points above need.
- Sharing pages between two copies was measured and does not work: six days apart, 99% of the
  1 MB segments differ.
- Backups of transcripts whose pictures were removed (`core/transcript_media`) keep their own rule.
