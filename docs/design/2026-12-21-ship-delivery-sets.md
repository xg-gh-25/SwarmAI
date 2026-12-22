---
title: "SHIP delivers a set of repositories as one review, and never delivers what a session delivered by hand"
created: 2026-12-21
updated: 2026-12-21
status: implemented (core/ship_sets, core/ship_engine, core/ship_ledger); the toolkit's deliver and readback commands implement §4 separately
related:
  - docs/design/2026-12-01-ship-loop.md
  - docs/design/2026-12-14-build-workspace-provider.md
  - docs/design/2026-12-15-build-workspace-reclaim-and-land-on-latest.md
---

# SHIP delivers a set of repositories as one review

## 1. The problem

SHIP's delivery by command (core/ship_engine "Delivery by command", steps a-e) works one
repository at a time: each pass rebases one repository's landed range, hands it to the
deliver command (`<deliver> <description file> <origin>..<tip>`), reads the review back and
records it. Two things went wrong when a Hive run changed four packages of one version set
together, where three of them build only together (one adds output members another's
mappers must map, and that one uses the third's new types):

1. **One review per repository.** SHIP delivered the four landings as four reviews, each
   free to merge on its own. One of them failed its dry run (its dependency was not merged
   yet); another could have merged alone and broken every later build of the version set.
   The code host takes several repositories in one review; SHIP had no notion of a set.
2. **A review made by hand was delivered again.** The session that landed the four commits
   knew they had to go together and published one multi-package review itself. Minutes
   later SHIP delivered the same landings again. A landing's `delivered` mark was written
   only by SHIP's own delivery, so nothing told SHIP about the session's review.
3. **Where the command ran.** The deliver command ran in the binding's checkout, a
   workspace that tracks the live version set, which added a second, failing dry run.

## 2. Decisions

| # | Question | Decision | Why |
|---|---|---|---|
| D1 | Which landings form one set? | Within the repositories whose delivery is the same toolkit profile with `multi_repo: true` and whose bindings name the same `delivery_contract.delivery_group`: the leader repository plus every one a chain of shared owners of deliverable landings reaches. An owner is a landing's dispatch, run or session (core/ship_ledger); an outside landing links nothing. | A review carries a repository's whole range `origin..tip`, so landings of several owners share it: owners and repositories form one connected component, not one owner alone. The group keeps unrelated repositories of one host apart. |
| D2 | When is a set not ready? | When a member holds an undelivered landing of one of the set's owners that its own floors do not let through, or an owner is a dispatch whose returned code still waits to be landed (bounded by `SET_WAIT_S`). | Sending part of a set is the defect. A dispatch's returned code is the one signal, for every user, that more of a set will land; a run lands all its repositories at once and a session that lands one by one holds its first landing. |
| D3 | How is a set handed to the commands? | `<deliver> --set <manifest>`, `<readback> --set <ref> <manifest>`. A profile with `multi_repo` always gets this form; one repository is a set of one. | One call shape for a toolkit that opts in; every other delivery keeps today's call. |
| D4 | "Already delivered": a recorded hand delivery, or a patch-id check against open reviews? | A recorded hand delivery: `ship delivered --landing <id>... [--review <ref>]`, by the landings' owner session or the person. Plus a stop: an undelivered landing above a hand-delivered one whose change origin does not hold yet waits. | The smaller correct design. A patch-id refusal needs a third command in every toolkit and a code host query every pass, works only where the host can search reviews by patch-id, and only sees a review once it exists. With sets, a session has no reason left to deliver by hand; when it does, it says so. |
| D5 | Where does the deliver command run? | The toolkit's command decides. The product adds no field: the manifest carries each repository's checkout and its binding's `delivery_contract` as written, and the command runs in a throwaway directory. | The command can choose its own build workspace from that (the toolkit's provider already lends workspaces per contract, core/build_workspace); a product field would duplicate the provider and route on toolkit knowledge (P7). |

Rejected: a separate coordinator job that delivers ready sets from what the per-repository
passes left in the ledgers (the ledger is session-writable and would be read as each
member's readiness, stale by the time it sends); grouping every repository of a host
(unrelated packages would share a review); delivering the landed part of a set once a wait
runs out (the defect itself).

## 3. The mechanism

**Opt-in.** A toolkit code host profile declares `delivery.multi_repo: true`
(core/code_host_profiles `ProfileDelivery`). core/ship_policy `toolkit_delivery` then carries
`"multi_repo": true`. A person's own delivery commands never opt in. A product release that
does not know `multi_repo` refuses the whole profile file (`extra` forbidden), so a toolkit
writes it only once its installs run a release that knows it, as for `workspace.reclaim`.

**Group.** A binding names its group in `delivery_contract.delivery_group` (shape
`DELIVERY_GROUP`, core/ddd_bindings: letters, digits, `-`, `_`, `.` and `/`, compared for
equality only). For a version-set based build system the version set's name, as written,
is the natural group. A binding without one is a set of its own.

**The pass** (core/ship_engine `_pass_locked`, core/ship_sets `deliver`). A pass over a
repository of such a profile runs every floor as before (ancestry and fetch, the prefix with
its holds and settle window, the red line, the harness identity, the scans). Where the one-
repository delivery would start (steps a-e), it calls core/ship_sets instead:

1. **Members**: the other bound repositories with the same group, the same delivery (same
   profile and commands) and an `auto` grant. Each one with an undelivered landing above
   origin is locked (`ship_ledger.repo_lock`; the passes run on one ship thread and the locks
   are re-entrant) and runs its own floors in a decide-only pass (`_pass_locked(...,
   plan=True)`), which returns what it would send and sends nothing.
2. **Linking** (D1): the component of the leader over the owners of each member's
   deliverable landings.
3. **Readiness** (D2). The set **waits** (outcome `waiting`, nothing sent, the next pass
   decides again) when:
   - a member, the leader included, holds an undelivered landing of one of the set's owners
     that its floors stop (held by its owner, settling, a red line, a scan, an ancestry or
     fetch failure, above a landing delivered by hand); the why names the member and its own
     reason;
   - an owner is a dispatch whose returned code still waits to be landed
     (core/swarm_out_settle `code_waiting`). Once the set's oldest undelivered landing is
     `SET_WAIT_S` (4 h) old, the set stops instead: `delivery_failed` at the step
     `incomplete` on every member (one Needs You item), still sending nothing. A `ship now`
     by the person or by an owner session of the set delivers what has landed;
   - a member's landings cannot be read at all (its ledger locked, its decide-only pass
     failed): it may hold part of the set. Bounded the same way (`incomplete` after
     `SET_WAIT_S`, naming the member); an owner's `ship now` goes without it;
   - a member's grant, delivery or URL changed during the pass.
4. **Sending**: every member's steps run before anything is sent, each as for one
   repository: the checkout's config (`settings`), the rebase onto that member's origin in
   its own throwaway worktree (`behind` / `rebase`), the fetch after it (`behind`), the
   description (`description`). Any of them failing sends nothing for any member. The
   person's own git config is read in every member's checkout (their `includeIf`
   sections); members whose pins differ (another ssh command, credential helper or CA for
   one of them) are refused at `settings`, since one command cannot use each one's. Then
   one deliver call and one readback call (§4).
5. **Recording**: accepted, each member records the one review on its landings
   (`ship_ledger.record_delivery`, `set` the members' names). Stopped, each member records
   the same failure (`pending_delivery[<branch>]` with `set_key`, the members' repositories,
   origins and tips, and one fingerprint for the set). The automatic pass does not run the
   commands again on the same set (but `incomplete`, which runs no command and is decided
   again every pass); `ship now` does.

**What each existing floor does with a set.**

| Floor | With a set |
|---|---|
| Where SHIP fetches from and pushes to | Per member: each member's own decided URL, its checkout's config held to `checkout_refusal` before its rebase and before and after each command, and every member's config stamped around each command. |
| Floor 2, ancestry (fetch) | Per member, in its own decide-only pass; after its rebase each member is fetched again and must still contain its origin. |
| Floor 4, the prefix | Per member. A member whose prefix stops before a landing of the set's owners makes the set wait. |
| Floor 5, the red line | Per member. A red member makes the set wait. |
| Floor 3a / 3, harness identity and scans | Per member, on its own range. A member held by a scan makes the set wait. |
| The grant | Read for every member when it is chosen and again right before anything is sent. |
| Rebase onto origin (a) | Per member, each in its own throwaway worktree; a conflict in one is `behind` for the set. |
| Readback (d) | Once for the set: every member's commits must be in the review. |
| `delivery_failed` Needs You item | One item for the set (core/attention_authority dedupes by the set's fingerprint), naming every member, its landings and owners. |

**Delivered by hand** (D4). `ship delivered --landing <id> [--landing <id> ...] [--review
<ref>]` (core/ship_cli, `POST /api/ship/delivered`, core/ship_engine `owner_delivered`):

- Who: the session that answers for each landing (ship_ledger's owner: the landing's
  session, the session answering for its dispatch or run) or the person. An outside
  landing's record is the person's.
- What: landings of a repository delivered by command (a push repository has no review to
  record) that are on the branch, not on origin and not delivered yet. `--review` is one word
  (`_REVIEW_REF`) and only shown; it never reaches a command.
- Effect: each landing gets `delivered: {review, tip, at, by: "hand", session}`
  (`ship_ledger.record_hand_delivery`) and no pass delivers it again. A delivery SHIP had
  stopped whose landings are all delivered now is dropped with its Needs You item.
- A range runs from origin to its tip, so an undelivered landing above a hand-delivered one
  whose change origin does not hold yet (`ship_ledger.reached_origin`: patch-ids, then a
  merge-tree, as a landing that left the branch is closed) waits (`waiting`,
  `ship_engine._hand_stop`); once the hand review merged, the rebase drops the commits
  origin already holds and the landing goes alone. A hand-delivered landing is never a
  range's tip: the landings below it go on.
- Bounded: once nothing below is left to send and the hand mark is `HAND_WAIT_S` (24 h)
  old, the wait is recorded as a stopped delivery at the step `by_hand` (one Needs You item
  for the owners), still sending nothing.
- Withdrawn: `ship delivered --undo --landing <id>`, by the landing's owner session, the
  session that recorded it or the person (`ship_ledger.clear_hand_delivery`), makes the
  landing SHIP's to deliver again (a mistaken record, an abandoned review) and drops a
  `by_hand` stop.
- Timing: the record must reach SHIP before its next pass delivers the landing. A session
  that will deliver by hand holds the landing first (`ship hold`), or records it as soon as
  the review exists (s_swarm-out says so).

**Trust.** The ledger can be written by an owner session. Nothing read from it (landing ids,
owners, a review reference) reaches the commands' arguments, environment or manifest: the
manifest is built from git, the bindings and the policy, as the one-repository call is
(its `url` is the URL SHIP decided for the member, which the member's checkout must hold as
its origin, `checkout_refusal`, or nothing runs). A
forged ledger entry can link two of the person's granted repositories of one group into one
review, or mark a landing delivered so SHIP does not send it; neither sends anything the
person's grant did not cover, and an owner session can already hold a landing.

## 4. The command contract

A toolkit whose profile declares `multi_repo: true` implements both commands as below. A
toolkit without it is called exactly as before (`<deliver> <description file>
<origin>..<tip>`, `<readback> <ref> <origin>..<tip>`).

**Deliver.** `<deliver command line> --set <manifest>`: the profile's command line, then the
two words `--set` and the manifest's absolute path.

- Working directory: a throwaway directory holding the manifest and the description file,
  never a checkout. The command addresses each repository by its `checkout` path and chooses
  where to build and publish (for example a build workspace of its own provider, from the
  `contract`).
- Environment: the person's own, with `SWARM_DELIVERY_REVIEWERS` set to the
  comma-separated union of the members' reviewers (each binding's
  `delivery_contract.reviewers`, else its Brain's `default_reviewers`), unset when there are
  none. Git is pinned as for one repository (core/ship_git `command_env`), for every member's
  branch.
- It creates the set's review, or updates the open one it made before for the same
  repositories and branches: which one is its own knowledge (nothing is handed to it).
- Output: the review's reference, one word (`[A-Za-z0-9][A-Za-z0-9._:/#@+=~-]{0,199}`), as
  its last stdout line; anything before it is ignored. Exit 0 on success, anything else is a
  failure. At most 1,000,000 bytes of stdout are read; stderr is dropped.
- Time limit: `DELIVER_TIMEOUT_S` (600 s).

**The manifest** (`MANIFEST_VERSION` 1; a command refuses a version it does not know):

```json
{
  "version": 1,
  "description": "/tmp/swarm-ship-set-XXXX/description.md",
  "repos": [
    {
      "name": "PkgCore",
      "checkout": "/abs/path/of/the/persons/checkout",
      "branch": "mainline",
      "url": "ssh://git.example.org/pkg/PkgCore",
      "origin": "<40-hex sha: the origin the range starts at>",
      "tip": "<40-hex sha: the rebased tip, in the checkout's object store>",
      "range": "<origin>..<tip>",
      "commits": ["<sha>", "..."],
      "contract": {"remote_kind": "...", "build_system": "...", "branch": "mainline",
                   "delivery_group": "...", "...": "every field the binding sets, as written"}
    }
  ]
}
```

- `repos` is sorted by checkout path; one entry is a set of one.
- `name` is the binding's `repo` (the package name), else the checkout's folder name.
- `tip` is the member's landed work rebased onto `origin` in a throwaway worktree that is
  removed after the readback; its commits stay in the checkout's object store (no branch
  names them). `commits` are `git rev-list --reverse <range>`, oldest first.
- `contract` is null for a repository no binding names.
- The description file holds the review's description: for one repository the commit
  messages of its range, oldest first, a blank line between (as today); for several, each
  repository's under a `## <name>` line, in `repos` order.

**Readback.** `<readback command line> --set <ref> <manifest>`, same working directory and
environment (without `SWARM_DELIVERY_REVIEWERS`), time limit `READBACK_TIMEOUT_S` (120 s).
It prints one JSON object:

```json
{"state": "published",
 "description": "<the review's description text>",
 "repos": [{"checkout": "/abs/path/of/the/persons/checkout", "commits": ["<sha>", "..."]}]}
```

SHIP accepts it only when `state` is `published` (never a draft), `description` is the text
of the description file (whitespace aside; a path in its place is named as one), and for
every manifest entry a `repos` entry with the same `checkout` lists every one of its
`commits` (full shas, or abbreviations of at least 7 hex digits). Of what it prints, only a
state word is recorded.

**Failures the toolkit sees.** A failed step before the deliver command runs no command at
all. A deliver command that fails, prints no reference or runs while a checkout's config is
written makes the set `delivery_failed` at `deliver`; a readback that fails or does not show
the review as above, at `readback` (the reference it printed is recorded so the person can
open the review). Either way the automatic pass does not call the commands again on the
same set; `ship now` does, and the deliver command then updates its open review.

## 5. Tests

`backend/tests/test_ship_sets.py` (real git repositories, real ledgers, policy and passes,
two fake commands): one set in one call and one review on both members; a set of one; a
profile without `multi_repo` keeps the one-repository call; unrelated owners do not link; the
manifest holds no ledger value; a held member makes the set wait; a dispatch still landing
waits, then stops at `incomplete`, and `ship now` delivers; a member that cannot rebase and a
readback missing a member's commits send nothing more, record the failure on every member
and raise one Needs You item; a member that cannot be read waits bounded; a member's config
changed during a command, a refused member checkout, an unverified toolkit program and
members whose own git config differs send nothing; file URLs only when every member is
local; hand delivery is never delivered again, is the owner's or the person's only, clears
the stopped delivery it answers, and a landing above it waits until origin holds its change,
bounded, and the mark can be withdrawn.

## 6. Known limits

- On the person's SSH machine Hive, SHIP passes over the work orders' clones, which no
  binding with a group names: each repository is a set of one there.
- A dispatch's returned code is read for the whole dispatch: a repository of it outside the
  set keeps the set waiting until it lands too, at most `SET_WAIT_S`.
