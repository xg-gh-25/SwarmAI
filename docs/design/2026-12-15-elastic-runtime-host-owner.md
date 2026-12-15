---
title: "Elastic Workers runtime ownership: a Host only touches its own runtime"
date: 2026-12-15
created: 2026-12-15
updated: 2026-12-15
project: SwarmAI
status: implemented (backend/hive/agentcore_provisioner.py; tests backend/tests/test_elastic_hive_owner.py)
related:
  - docs/design/2026-11-20-swarm-out-multi-carrier.md
---

# Elastic Workers runtime ownership

Addendum to the Elastic Workers design (`2026-11-20-swarm-out-multi-carrier.md` §6.8): one
AgentCore runtime per account and region, named `swarmai_elastic_hive`.

## What went wrong

Two SwarmAI Hosts on one account and region, each with its own data directory, share that
one runtime name. Host A's row pointed at runtime R. Host B had an empty database. Its standby
round found no row and turned Elastic Workers on, and `_create_or_reuse` found R tagged
`swarmai:managed`. It read R as "a runtime whose row was lost", overwrote R's row tag
(`swarmai:elastic-row`) with its own row id and asked for R to be updated. The turn-on then
failed before R's ARN was recorded on B's row, so the repair turned that row off and on
again. The no-ARN turn-off deletes the managed runtime whose row tag is the row's own. That
was the tag B had just written, so B deleted R and created a new runtime.

Host A's row still named R. `_keep` returned `ready` for a READY row at the Host's version
without asking AWS, so A's hives list said ready while every dispatch failed
`get_agent_runtime` with ResourceNotFoundException ("elastic: unreachable").

There were two causes:

- **The runtime had no owner identity.** A row tag cannot tell "my row was lost" from
  "another Host's row": neither row is in this database, and an adopting Host writes the row
  tag itself, so the tag proves nothing on a later delete.
- **The standby trusted the row.** Nothing ever compared a READY row with AWS.

## The owner signal

The runtime carries `swarmai:elastic-host = <host id>`. The host id is
`hive/ssh_identity.host_id()`: 8 hex characters made once per SwarmAI data directory
(`<data dir>/state/hive-ca/host-id`), already used to keep two Hosts' trust anchors apart.

- A Host whose database lost its row still has its data directory, so it keeps its id and
  adopts its own runtime.
- A second SwarmAI with its own data directory (a developer's probe, another Mac) has
  another id, so it is refused.
- A runtime with no host tag was made before this change ("legacy"). The person's own
  turn-on adopts it as before and tags it with this Host's id: the Elastic Workers switch
  turned from off to on (PUT /api/hive/elastic/standby), POST /api/hive/elastic, or
  `ElasticHive.enable`.
  The standby's own rounds and an agent's round do not (see "Legacy runtimes" below).
- A SwarmAI whose whole data directory was lost (a reinstall, a new Mac set up from nothing)
  has a new id and meets its own old runtime as another Host's. It is refused like any other
  Host, and the message gives the way out: turn Elastic Workers off in that SwarmAI, or, if it
  is gone, delete the runtime in the AgentCore console. Once the runtime is gone, the standby
  turns Elastic Workers on by itself. A takeover button was not built. The product cannot tell
  a dead Host from a live one, and a takeover would break the live one, so deleting stays an
  explicit act by the person.
- `host_id()` makes a new id only when its file is missing or holds no id. A read that fails
  (permissions, I/O) raises and never replaces the id, because one bad read would otherwise
  turn this Host into a stranger to its own runtime.

The permission template already allows this tag: `CreateAgentRuntime` requires only
`swarmai:managed`, and `TagResource` / `ListTagsForResource` are granted on the runtime.

The rules:

1. **Turn-on.** `provision` lists the account's runtime and checks its owner (`_check_found`)
   before anything is written. The execution role `SwarmAI-ElasticHive-<region>` is shared,
   and its policy names the image repository the runtime pulls, so a late refusal would
   already have broken the other Host. If the runtime is another Host's, the turn-on raises
   `ElasticOwnedElsewhere`, whose message names the other Host's tag, and the row ends
   failed. If it is a legacy one and the turn-on is not the person's, the turn-on raises
   `ElasticLegacyRuntime` the same way. If it is this Host's (or legacy, on the person's
   turn-on), its ARN is recorded on the row first, then it is tagged with this Host and row and
   updated. If there is none, the new runtime is created with the host tag.
2. **Update.** `run_update` reads the runtime's tags before it writes the role. If the runtime
   is another Host's, it refuses. If it is gone, the row fails. If it is legacy, it is tagged
   as this Host's.
3. **Turn-off.** With an ARN recorded, a runtime another Host owns is never deleted: only this
   Host's row is removed, because the other Host still uses the runtime. Without an ARN, only
   a runtime carrying this Host's id and this row's id is deleted. Recording the ARN before
   tagging an adopted runtime means this path only meets runtimes the row created. It never
   deletes on a tag this Host wrote while adopting, and never on the row tag alone. A legacy
   runtime whose turn-on stopped before its ARN was saved is therefore left in place. It costs
   nothing idle, and it could equally be the old retag.

## The standby reads the runtime

`_keep` now reads each row's runtime every round, using two cheap reads through the kept read
session (`GetAgentRuntime`, `ListTagsForResource`). A failed row is read only while its repair
is still to be tried.

- **Gone** (not found): the row becomes failed, its ARN is cleared and it says why
  (`GONE_NOTE`). The usual repair of a failed row with no runtime (turn off, turn on again,
  once per process and version) brings it back. The hives list shows failed until then.
- **Another Host's**: the row becomes failed with the owned-elsewhere message. No repair is
  spent, because nothing this Host may change would help.
- **A failed row with no runtime**: the round first lists the account's runtime
  (`_account_owner`). While another Host owns it, the row stays failed with the
  owned-elsewhere message and no repair is spent: a turn-on would only be refused, and
  spending the one repair would leave the row stuck once the other runtime goes. A legacy
  runtime is treated the same way, unless the round is the person's turn-on, whose repair
  then takes it over. When there is no runtime, or it is this Host's, the repair runs as
  before. A repair whose turn-on is still refused this way (the runtime changed hands between
  the read and the turn-on) does not count as the try either.
- **Legacy, on a ready row**: tagged as this Host's (`_stamp`). Without this step no runtime
  already in the field would ever carry an owner, and the fix would protect no existing
  install.
- **Unreadable** (throttled, denied, no session): the row is left as it is.

Each status change derived from these reads is a compare-and-set on the status the round read
(`_set_if`), so a turn-off the person claimed meanwhile is never overwritten. A tag read that
AWS throttles during an update or turn-off counts as "not started": the row goes back to its
prior status, saying why, like an unreachable account. The owner check fails closed: nothing
is deleted on an owner it could not read.

## Recovery for a Host already in the bad state

Host A's READY row points at deleted R, and B's runtime is in the account. A's next round reads
R as gone, fails the row and clears its ARN. It then reads the account's runtime. If B owns it
(B has run a round on this version), A's row stays failed, saying another SwarmAI on this
account owns the runtime. Nothing is deleted or changed, and no repair is spent. Once B turns
Elastic Workers off, or the person deletes B's runtime, A's next round turns Elastic Workers
on again by itself. If B's runtime is still legacy (B has not run a round since this change),
A's row stays failed in the same way, saying an older SwarmAI made the runtime. If it is in
fact A's, the person turns Elastic Workers off and on again on A to take it over. The runtime
is never deleted.

## Legacy runtimes: only the person's turn-on takes one over

A runtime with no host tag carries no owner signal. It may be this Host's own (a row lost
before this change), or the runtime a Host still on an older build uses. The second case is the
likely one: a developer's probe runs the newest source while the main Host runs the last
release, which never tags its runtime. Taking it over is the incident: a retag, an update to
this Host's image, and later perhaps a delete. So no unattended round decides it (the heaviest
action is never gated by the weakest judge). The standby's own rounds and an agent's round
refuse it (`ElasticLegacyRuntime`), leave the row failed saying an older SwarmAI made the
runtime, and spend no repair. The person's turn-on takes it over as before. That covers the
Elastic Workers switch turned from off to on (PUT /api/hive/elastic/standby: its round runs
with `adopt_legacy`; choosing an account while the switch is already on does not count), POST
/api/hive/elastic and `ElasticHive.enable`. The agent's round (POST
/api/swarm-out/elastic/standby) never does. For a Host whose row was lost before this change,
the way back is one off-and-on of the switch.

The switch's take-over is kept as a grant in the process (`grant_take_over`, at most 30
minutes), because an off-and-on in quick succession finds the turn-off still running, and that
round only answers busy. The standby's next round then uses the grant. A turn-on that ends
ready uses it up, and a turn-off withdraws it. The grant is for the account chosen when it was
given, and it is read where it is used (the turn-on's owner check, the repair of a row refused
for a legacy runtime), not once per round. So another account chosen meanwhile is never taken
over, even by a round already under way. Choosing the grant's own account again within the 30
minutes makes it hold again, since it was given for that account.

A ready row whose runtime has no host tag is a different case: this Host already uses that
runtime, so its round tags it as this Host's (`_stamp`), as does an update. Once the owning
Host runs this version, its runtime carries its id.

AWS tags have no conditional write. Two person turn-ons on two Hosts that adopt the same legacy
runtime within the same seconds can both tag it. The last write holds, and each Host's next
round reads the owner, so the Host that lost fails its row without changing anything.

## Alternatives not taken

- **Refuse any managed runtime whose row tag names a row this database lacks.** This also
  refuses a Host's own runtime after its row was lost, which is the case `_create_or_reuse`
  exists for.
- **A runtime per Host (`swarmai_elastic_hive_<host id>`).** The design is one runtime per
  account: the role trust and the permission template scope `runtime/swarmai_elastic_hive-*`.
  Per-Host runtimes would double the quota use and orphan the existing ones.
