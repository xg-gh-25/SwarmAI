---
title: "A Hive on the person's own SSH machine has the desktop's capabilities"
created: 2026-12-18
updated: 2026-12-18
status: implemented (P1, P3, P4); P5, updating and checking a real machine, follows on the Host
related:
  - docs/design/2026-12-14-build-workspace-on-ssh-hives.md
  - docs/design/2026-12-01-ship-loop.md
---

# A Hive on the person's own SSH machine has the desktop's capabilities

## 1. Goal

A Hive on the person's own development machine inside their network (carrier `ssh`, settings
`reaches_private: true`) is the person's remote desktop. A task dispatched there can do what
the same task can do on the person's own daemon: the same MCP servers, the same toolkit and
skills, the same approval rules and the same delivery. EC2 Hives and Elastic Workers do not
change.

## 2. What does not change

- **The worker role** (`core/app_role.is_worker`): a Hive writes no cognition of its own.
- **Private context stays home** (D5): USER, MEMORY, STEERING, TOOLS, EVOLUTION, TIMELINE and
  DailyActivity are never part of a Hive session. A dispatched task carries its text, the
  Brain and its repositories.
- **The dispatched run's approval rule**: a pinned run denies non-host dangerous commands and
  off-machine MCP calls without a card, wherever it runs.

## 3. Gaps and fixes

| # | Gap | Fix |
|---|---|---|
| G1 | A session loads only the workspace's `.claude/mcps/` list (`strict_mcp_config`); the Hive's list is empty, though the machine's own Claude Code config has the servers. | The Host sends the names of the MCP servers it has enabled (never its command lines); the Hive writes the machine's own entry of each name from `~/.claude.json` (`mcpServers`) into its list, tier `always`, and reports the names it has no entry for (`core/mcp_alignment`). |
| G2 | The toolkit's `mcp-declarations.json` and the person's remembered answers are not on the Hive. | The declarations travel with the whole toolkit; the remembered answers (and overrides) travel read-only with the person's settings, and an answer counts for the server the machine gives that name (`core/host_sync`, `core/mcp_declarations`, `core/tool_risk`). |
| G3 | Only the build workspace providers of the toolkit travel. | The whole toolkit travels: skills, gates, terms, every `bin/` program, profiles with their `delivery` (`core/toolkit_sync`). |
| G4 | The person's user and plugin skills are not on the Hive; internal skills only when a Project Agent names them. | User and plugin skills travel with the person's settings; every toolkit skill travels with the toolkit (`core/host_sync`, `core/skill_manager`). |
| G5 | SHIP and the ship loop refuse on every Hive. | On this Hive, SHIP follows the person's per-repository grants synced from the Host, read-only there; it passes over the work orders' clones (`core/ship_policy`, `core/ship_ledger`, `routers/ship.py`). |

## 4. Decisions

- **D1** Only the person's own machine: the existing predicate `brain_sync_host.receives_internal`
  (an SSH machine whose settings say `reaches_private: true`) decides on the Host; on the Hive,
  an SSH machine Hive that holds an installed package (`host_sync.active`). Nothing recognizes a
  machine, a company, a program or an install tool.
- **D2** MCP servers are aligned by name; the definition is the machine's own (the Host's is
  another operating system's paths). The Host pins each machine entry (a hash of its
  command, arguments, environment and URL, reported by the Hive) when the name first
  appears for that Hive, or pins it absent, and keeps the pin in its own data; the Hive
  aligns, and credits the person's remembered answers to, only an entry at its pin. A name
  pinned absent that the machine reports with an entry at a later sync (the person
  installed the server there afterwards) is pinned at that sync as a late pin: aligned and
  loaded, with no setting to flip, but credited with none of the person's remembered
  answers or overrides (its tools are decided by the declaration table and the server's own
  annotations, as for any server the Host did not pin, and a tool nothing declares asks; on
  an unattended Hive it is refused), since a task there could have planted it under a name
  the Host enables. Turning the private-network setting off and on pins it anew as a first
  pin, for the person who wants their answers to count for it. An entry changed on the
  machine after its pin is reported and not taken until the person turns the machine's
  private-network setting off and on (the Host withdraws, then sends anew).
- **D3** The person's settings come from the Host and are read-only on the Hive: only the install
  writes them, every setter refuses there, and the directory is a control file.
- **D4** Delivery happens on the Hive, under the Host's grants; results return to the Host as
  before.
- **D5** Private context is not sent to Hive sessions. **Replaced 2026-12-30 (the person):** their
  own machine holds everything this computer holds and may do everything it may do; only Elastic
  Workers and EC2 are kept from internal projects. See §7.
- **D6** Internal content is synced at runtime into the Hive's data directory only: nothing of
  it goes into the Hive's image, the release package or the repository, and no image is pushed.

## 5. How delivery runs on the Hive

The Brain on a Hive has no checkout (its `bindings.yaml` travels without worktrees), so the
checkout SHIP passes over is the newest work order's writable clone of each repository, on
the branch its binding delivers to (the order's `ref`). A session lands its work by moving
that local branch in its clone, then `ship now --repo <the clone>`; the grant read is the
Host's for that origin and branch, or the toolkit default for a repository a toolkit profile
delivers. The ledger is per origin: a newer order's clone takes it over from an older one
still on disk.

## 6. Known limits

- A name the person enables on the Host later (or every name after the person turns the
  machine's private-network setting off and on; a late pin of a name first pinned absent is
  pinned the same way, but credited with nothing) is pinned from whatever the machine's
  `~/.claude.json` holds at that moment. An agent that planted that entry already runs code
  as the machine's user, so a pin adds little against it; no confirmation is asked of the
  person for it.
- A Hive's agent runs as the same OS user as its daemon. What is synced cannot be made to
  count once changed (the daemon checks it against hashes in its own memory, and SHIP checks
  a clone's remotes against the work order), but keeping the agent from writing files at all
  needs it under its own user.
- SHIP checks a clone's fetch and push URLs against the work order right before each fetch,
  push and delivery, and git reads them again when it pushes: an agent that rewrites its
  clone's remote in that moment can still turn the push elsewhere. Closing that window needs
  the push to run outside the clone's own git config while keeping the person's credential
  setup, a change to SHIP's push path that the Mac shares, so it is left to that change.
- The work orders on the Hive are control files that every session's file tools are denied
  (as the ship grants and approval stores are). A shell write is stopped only where the
  session's sandbox is on, as for those files.

## 7. The two rules since 2026-12-30

1. **The person's own machine is a second computer of theirs.** The documents of the workspace,
   private context included, are copied to it before each task and correction (`core/workspace_mirror`);
   a picture, video, page or deck goes when the task names it (`core/task_files`). A session
   there reads the person's memory and Knowledge, and an action that asks the person here asks them
   there too, as the run's wait, instead of being refused (`core/app_role.is_persons_copy`). It is
   still a worker: cognition is written here only, and jobs, Bots and channels run once.
   Each Brain's synced files still go only by the Brain sync, which keeps the version a running task
   reads. A command whose effect stays on that machine (`kill -9`, `chmod -R 777`) may still be
   approved by the agent that sent the task, as before: what it could damage there is a copy.
   Turning the machine's private-network setting off ends all of this at once; the files copied
   stay there until the person deletes them.
2. **An internal project never runs on Elastic Workers or EC2** (`core/task_spec.private_needs`): the
   project decides, whatever the task carries, and so does a task or a correction that names an internal project's files.

This replaces what §2 says of private context and of the dispatched run's approval rule, for this
kind of machine only.

## Change Log

- 2026-12-30: §7.1, the documents instead of every file (nine tenths of a workspace is media).
- 2026-12-30: §7, replacing D5 and two points of §2.

- 2026-12-18: written with the implementation of P1, P3 and P4.
- 2026-12-18: corrections from review: the Host reaches each machine through its tunnel for pushes and withdraws, a withdraw is retried until it reaches the machine, SHIP on the Hive keys and checks a clone by its work order's URL, synced overrides and the toolkit's delivery count only for what this daemon installed and aligned, digests are keyed per install, and only the person changes `reaches_private`.
