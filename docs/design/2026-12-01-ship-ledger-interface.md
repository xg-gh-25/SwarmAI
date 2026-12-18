---
title: Ship ledger (ship loop part A): interface and JSON schema
created: 2026-12-01
updated: 2026-12-18
status: as built in backend/core/ship_ledger.py
tags: [ship-loop, ship-ledger, contract]
---

# Ship ledger: interface and JSON schema

Part A of `2026-12-01-ship-loop.md`. Parts C (waking owners on red) and D (SHIP) build on
these signatures and this file shape. The module doc of `backend/core/ship_ledger.py`
says the same in short.

## What a landing is

A landing is one reflog entry of the branch whose old value is an ancestor of its new value
(a forward move). These entries are not landings: a reset backwards, a rewrite, branch
creation, or an entry that does not move the branch. A landing's `shas` are
`git rev-list --first-parent onto..new`, oldest first, so a merge commit counts as one
commit of its landing.

The old id comes from the raw reflog line (files backend). Under reftable it is the `new` of
the entry before.

## Owner

`{"kind": "session"|"dispatch"|"run"|"outside", "id": str|None, "session": str|None}`

The first rule that matches decides:

1. **Session stamp.** The reflog message matches `session_landings._STAMP`
   (`swarm-land session/…|run/… session=<12 hex> …: Fast-forward`). The owner is
   `{"session", key, key}`.
2. **Hive landing.** The reflog message starts with `swarm-land hive/<id> ` and one of the
   landing's commits carries `Hive-Dispatch: <id>` with the same id. The owner is
   `{"dispatch", <id>, key of swarm_run.owner_of(<dispatch row>)}`.
3. **Pipeline landing.** The reflog message starts with `swarm-land run/<id> ` and a commit
   carries `Agent-Run: <id>` with the same id. The owner is
   `{"run", <id>, key of swarm_run.lead(<id>).owner}`.
4. **Direct commit.** The reflog message starts with `swarm-commit session=<12 hex>`
   (`session_landings.commit_action`). The owner is `{"session", key, key}`. Nothing writes
   this stamp yet, because a session-wide `GIT_REFLOG_ACTION` breaks `git checkout -`, fetch
   detection and commit_coverage (design §4.1, r4). A direct commit is therefore outside
   today.
5. **Anything else** is `{"outside", null, null}`. This covers a pull, a merge, a terminal
   commit, and a commit carrying copied trailers.

Notes on the fields:

- `session` is always the 12-hex session key from `core.app_session_id.session_key`. A
  caller holding an app session id maps it with that function.
- A dispatch or run whose owner cannot be read keeps its kind, with `session` set to `null`.
- A landing's owner and `shas` never change once they are recorded.

## Functions

| Signature | Returns / effect |
|---|---|
| `read_landings(repo: str\|Path, branch: str) -> list[Landing]` | Every landing the reflog still holds, oldest first: `{id, branch, onto, new, shas, owner, at, reflog}`. Reads only; touches no ledger. |
| `refresh(repo, branch) -> Ledger` | Merges new landings: only entries after the cursor are resolved, and progress is written every `CHUNK` (200) landings and also when an entry fails (the error is raised, and the next pass resumes there). Marks `on_remote`, and moves `landed` to `pushed`, when `refs/remotes/origin/<branch>` contains `new`. Then decides, once per origin tip, each landing whose commits left the local branch: `shipped` when its change reached origin (every commit's `git patch-id --stable` among origin's commits since a day before it landed, or merging its change into origin's tip leaves origin's tree unchanged), an engine's hold on it dropped (one its owner holds keeps its hold, with `reached`, and is closed once released); otherwise `left_branch: true` with `left_checked` (the tip decided against), its state unchanged, decided again against each new origin tip for `LEFT_RECHECK_S` (14 days) after it landed, at most `LEFT_MAX_PER_PASS` (50) a pass, never-decided ones first, then newest first. Nothing is written when the local branch moved during the decision. Runs no fetch and no network command, and writes no ref, index or working tree. |
| `unshipped(repo, branch, landings) -> list[Landing]` | What is still unshipped of `branch`, the predicate of the status readers (ship_ci and ship_engine `status`, and through them the desktop): the landings not `shipped` and not `reached` off the branch, in order, each a copy with `left_branch` (True when neither origin nor the local branch holds it: its work may be lost; it is never pushed, woken about or asked of the person, only shown). The wake reads its own fix landing through it; the readers that act only on the branch's own work (Needs You, scan facts, the held landings a wake names) use `on_branch`, the same branch test. A rev-parse and a rev-list. |
| `load(repo) -> Ledger` | The ledger as it was written. A missing or unreadable file reads as empty. A newer schema raises `LedgerError`. |
| `ledger_path(repo) -> Path`; `repo_key(repo) -> str`; `state_dir() -> Path` | Gives `<app data>/state/ship/<repo-key>.json`. The key is `<host>-<owner>-<name>-<8 hex>` from the origin URL, normalized as `task_repos` does it, or `local-<dir>-<8 hex of the real path>`. |
| `record_push(repo, sha, at, branch=None) -> Ledger` | Appends `{sha, at}` to `pushes`. Every landing that `sha` contains (only that branch's landings when `branch` is given) gets the push, `on_remote`, and `landed`→`pushed`. |
| `record_ci(repo, sha, runs: list[dict], state: str, branch=None) -> Ledger` | `state` is one of `CI_STATES`. Writes `ci[sha] = {state, runs, at}`, and sets each contained landing's `ci[]` entry for `sha`. `shipped` ships every contained landing except a held one. No other state changes a landing's state. |
| `set_state(repo, landing_id, state, why) -> Ledger` | `state` is one of `STATES` except `held` (refused: use `hold`). Clears any hold and appends to `history`. |
| `hold(repo, landing_id, why, by="owner", session=None) -> Ledger` | Sets `state` to `held` and `hold` to `{why, at, from, by, session}`. `by` is one of `HOLD_BY`: `owner` (the owner's `ship hold`, kept until released) or `scan` (the SHIP engine's, checked again every pass). `HOLD_BY` also holds `ship_change`, which only a ledger an older daemon wrote carries (`RETIRED_HOLD_BY`: the person's confirmation of push-rule changes, which was removed): `hold` refuses it, and `refresh` releases one (every SHIP pass runs it, and the refresh loop runs it for every bound repository, whatever its grant). A second hold keeps the original `from`; an owner's hold is never turned into an engine's. |
| `release_hold(repo, landing_id) -> Ledger` | A held landing goes back to `hold.from`, and `hold` is cleared. |
| `mark_fix(repo, landing_id, red_sha) -> Ledger` | Appends `red_sha` to the landing's `fix_for`: while the line is red, a push carrying such a landing ships (part D, floor 5). |
| `record_ship(repo, branch, facts, scans=None) -> Ledger` | Writes what the last SHIP pass found to `ship[branch]` (only when more than its time changed) and merges `scans` into `ship_scans`, keeping the newest `MAX_SCAN_RESULTS` (50). |
| `repo_lock(repo)` | The per-repo lock as a context manager, held across a SHIP pass. The lock is re-entrant in the thread that holds it, so the writers above still work inside it; a nested writer reads the file fresh. |
| `count(repo, landing_id, kind, add=1) -> int` | `kind` is one of `COUNT_KINDS` (`fix`, `rerun`). Adds `add` (0 only reads) and returns the new value. |
| `landings_in_range(ledger, last_green_sha, red_sha) -> list[Landing]` | The landings that have a commit in `(last_green, red]` on `--first-parent`, oldest first. With `last_green_sha=None`, everything up to red. Runs git in `ledger["repo"]`. |
| `owners_of_range(ledger, last_green_sha, red_sha) -> list[Owner]` | One owner per landing of the above, oldest first. Duplicates are kept. |
| `steward_for(ledger, red_range_owners, live_sessions) -> str\|None` | Returns a session key: that of the newest non-outside owner in the range that has a session. If there is none, the newest landing owner in the ledger whose key is in `live_sessions` (app session ids or keys). Otherwise `None`. |
| `bound_repos() -> list[(Path, branch)]`; `refresh_all() -> list[dict]`; `async refresh_bound()` | The daemon's pass, started from `swarm_out.run_refresh_loop` on the `ship_ledger` executor pool. It never raises. For a repo whose ship grant is `auto` (`core/ship_policy`) it runs `ship_engine.ship_pass`, which refreshes under the lock it pushes under. Each row is `{repo, branch, ms, landings}` (plus `ship`, the pass's outcome) or `{repo, branch, error}`. |

Every write is a locked read-modify-write: a thread lock plus an flock on
`<key>.json.lock`, then a temp file and rename. A write through a second existing checkout of
the same origin raises `LedgerError`. If the recorded checkout no longer exists, the ledger
moves with it. An unparsable file is renamed `<name>.corrupt-<ts>-<6 hex>` and rebuilt from
the reflog.

The constants are `STATES = ("landed", "pushed", "shipped", "red", "infra", "held")`,
`CI_STATES = ("wait", "shipped", "superseded", "red", "infra")`,
`COUNT_KINDS = ("fix", "rerun")`, `OWNER_KINDS` and `SCHEMA_VERSION = 1`. Errors raise
`LedgerError`, whose message is safe to show.

## The file (`version` 1)

```json
{
  "version": 1,
  "repo": "/abs/real/path/of/the/checkout",
  "key": "github.com-acme-widget-8ac5bc08",
  "cursors": {
    "main": {"old": "<40 hex>", "new": "<40 hex>", "at": 1796108047, "remote": "<origin tip or null>"}
  },
  "landings": [
    {
      "id": "l_13521631c88290f3",
      "branch": "main",
      "onto": "<40 hex>",
      "new": "<40 hex>",
      "shas": ["<40 hex>", "..."],
      "owner": {"kind": "session", "id": "0123456789ab", "session": "0123456789ab"},
      "at": 1796108047,
      "reflog": "<reflog message, at most 300 chars: commit text, untrusted>",
      "state": "landed | pushed | shipped | red | infra | held",
      "why": "<last state change's reason or null>",
      "on_remote": false,
      "pushes": [{"sha": "<40 hex>", "at": "<as given>"}],
      "ci": [{"sha": "<40 hex>", "state": "<CI_STATES>"}],
      "counts": {"fix": 0, "rerun": 0},
      "hold": {"why": "...", "at": 1796108047, "from": "landed", "by": "owner | scan (ship_change: an older daemon's, released on the next pass)", "session": "<12 hex> or null"},
      "fix_for": ["<40 hex: a red this landing fixes>"],
      "history": [{"at": 1796108047, "state": "held", "why": "..."}],
      "left_branch": false,
      "left_checked": "<origin tip it was decided against, or null>",
      "reached": "<why: an owner-held landing off the branch whose change origin holds>"
    }
  ],
  "pushes": [{"sha": "<40 hex>", "at": "<as given>"}],
  "ci": {"<40 hex>": {"state": "<CI_STATES>", "runs": [{"...": "as given"}], "at": 1796108047}},
  "ship": {"main": {"at": 1796108047, "outcome": "pushed | diverged | held | ...", "origin": "<40 hex>",
                    "local": "<40 hex>", "pushed": "<40 hex or null>", "attempted": "<40 hex or null>",
                    "stopped_at": "<landing id or null>", "why": "...",
                    "diverged": {"origin": "<40 hex>", "local": "<40 hex>", "landings": [{"id": "l_…", "owner": {}}]}}},
  "ship_scans": {"<32 hex>": {"ok": false, "exits": [{"scan": "<command>", "exit": 1, "log": "<path>"}], "at": 1796108047}},
  "updated_at": "2026-12-01T06:54:07Z"
}
```

`ship`, `ship_scans`, `fix_for` and the hold's `by` / `session` were added by part D
(core/ship_engine); a file without them reads as before (no schema change). `ship[branch]`
is what part C's wake reads to tell the owners: `diverged.landings` names the owners of
the unshipped landings when origin moved elsewhere, and a landing held `by: scan` names in
its `why` the scan, its exit code and the file with its output.

Field notes:

- **Landings.** Ordered oldest first, in reflog order. `at` is the reflog entry's unix time.
- **`id`.** Computed as `l_` + 16 hex of `sha256(branch, onto, new, at, reflog message)`. It
  is stable across refreshes.
- **`hold`.** `null` when the landing is not held.
- **`left_branch`, `left_checked`, `reached`.** Written by `refresh` only for a landing
  whose commits left the branch; absent on every other landing and in a file an older daemon wrote, which
  reads as before (no schema change). A reader takes `left_branch` from `unshipped`, which
  computes it from the branch, not from the stored field.
- **Untrusted text.** `reflog`, `why` and `ci[*].runs` hold commit and CI text. Parts C and D
  give them to an agent only as fenced data.
