"""swarm_out_ops — every Swarm Out and Hive-management operation, and who may call it.

Design: docs/design/2026-10-31-swarm-out-ops-registry.md §5 (phase 1). This is data,
not a framework: one row per HTTP operation of ``/api/swarm-out``, ``/api/hive`` and
``/api/aws-account``,
plus one per Host-proxy route (generated from ``core.swarm_out_remote.ROUTES``).

Readers:
- ``core.caller_policy.ops_guard``, the dependency of every router these routes are on:
  it looks the request up here (``match``) and checks the caller credential
  (``request.state.caller``, ``core/caller_identity.py``): a change only the person makes
  needs the person, a route the Host's daemon calls on a Hive needs the Host (caller
  ``hive``), a person's read refuses an agent's or a job's key.
- ``core.run_owner_gate`` redirects an agent's direct HTTP call to a command the Swarm
  Out CLI gives (``agent_limited_match``): the CLI checks what the route does not (when a
  Hive may be started, a restart's end).
- ``tests/test_swarm_out_ops.py``: every route the app serves under those prefixes is
  in this table (a new route without a row turns it red), and the two CLIs an agent calls
  these routes through, ``scripts.swarm_out`` and the ``pipeline-v1 child`` commands
  (``core.run_protocol.child_cli``), call only operations the owner agent may call.

The threat this serves (docs/design/2026-11-30-caller-inventory.md): an agent led astray
by what it read must not make the person's decisions. An agent that reads the daemon's
memory or drives the UI is not defended on this machine.

Callers: ``person`` (the desktop App) · ``owner_agent`` (the owner's agent, with its
session's key) · ``job`` (a run of a scheduled script job, with its run's key:
``core.caller_identity.is_script_job``; never an agent-task job or a managed service) ·
``internal:<name>``
(backend code; ``internal:host`` = the Host's daemon calling a Hive over the network). A non-owner channel agent is never a caller: its key is
restricted and the middleware refuses it these prefixes (``middleware/caller_identity.py``).

Public: ``Op``, ``ops``, ``WILDCARD_ROUTES``, ``match``, ``agent_limited_match``.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from functools import lru_cache

PERSON = "person"
OWNER = "owner_agent"
JOB = "job"
CONDUCTOR = "internal:conductor"
HOST = "internal:host"


@dataclass(frozen=True)
class Op:
    name: str
    method: str
    path: str            # FastAPI template, e.g. "/api/swarm-out/runs/{dispatch_id}/discard"
    callers: frozenset
    weight: str          # read | change | irreversible | off_machine


def _op(name: str, method: str, path: str, callers: "tuple[str, ...]", weight: str) -> Op:
    return Op(name, method, path, frozenset(callers), weight)


_SO = "/api/swarm-out"
_HV = "/api/hive"
_AA = "/api/aws-account"
#: the ``SwarmAI-Agent aws-credentials`` subcommand a ``credential_process`` runs
CREDENTIAL_PROCESS = "internal:credential_process"
_P = (PERSON,)
_PO = (PERSON, OWNER)
_POC = (PERSON, OWNER, CONDUCTOR)

_STATIC: "tuple[Op, ...]" = (
    # ── dispatch (routers/swarm_out.py) ──
    _op("hive.list", "GET", f"{_SO}/hives", _PO, "read"),
    # one round of Elastic Workers' standby now (turn on, update, repair): never past the
    # person's turn-off, which only their turn-on in Swarm Out › settings undoes
    _op("hive.elastic.standby_round", "POST", f"{_SO}/elastic/standby", _PO, "off_machine"),
    _op("hive.fleet", "GET", f"{_SO}/fleet", _PO, "read"),
    _op("run.list", "GET", f"{_SO}/runs", _PO, "read"),
    _op("run.read", "GET", f"{_SO}/runs/{{dispatch_id}}", _PO, "read"),
    _op("run.result", "GET", f"{_SO}/runs/{{dispatch_id}}/result", _PO, "read"),
    # the title of each id a chat reply names (core/ref_names); a POST for its length only
    _op("ref.names", "POST", f"{_SO}/names", _PO, "read"),
    # the correction being sent on a run now (its step), or its last failure: memory only
    _op("run.sending", "GET", f"{_SO}/runs/{{dispatch_id}}/sending", _PO, "read"),
    # the session that answers for a run: its title, whether it works, the last thing it said
    # (core/swarm_out_owner): for the person's run card; no agent reads another session here
    _op("run.owner", "GET", f"{_SO}/runs/{{dispatch_id}}/owner", _P, "read"),
    _op("run.refresh", "POST", f"{_SO}/runs/{{dispatch_id}}/refresh", _PO, "read"),
    # why its Hive session stopped, read over SSM with a fixed script (core/hive_diagnostics)
    _op("run.diagnostics", "GET", f"{_SO}/runs/{{dispatch_id}}/diagnostics", _PO, "read"),
    # waits until a followed run changes (core/swarm_out_follow; agent-owns-its-runs §2.3)
    _op("run.watch", "POST", f"{_SO}/watch", _PO, "read"),
    # a Swarm Run's card (core/swarm_run.view), and the person's stop of the whole run:
    # every child still running and the lead run's turn (design 2026-10-31-swarm-run §5.9)
    _op("swarm_run.view", "GET", f"{_SO}/swarm-runs/{{run_id}}", _PO, "read"),
    _op("swarm_run.stop", "POST", f"{_SO}/swarm-runs/{{run_id}}/stop", _P, "change"),
    # the chat card for one of a run's waits (core/swarm_out_wait_card): it writes only
    # this machine's record of the card; the person's pick is forwarded by the daemon
    _op("ask.card", "POST", f"{_SO}/runs/{{dispatch_id}}/card", _PO, "change"),
    # one wait whole, for the agent that answers it (it writes only this machine's record
    # of what was shown: the answer is bound to it)
    _op("ask.view", "GET", f"{_SO}/runs/{{dispatch_id}}/waits/{{request_id}}", _PO, "change"),
    _op("task.route", "POST", f"{_SO}/route", _POC, "read"),
    _op("task.spec", "POST", f"{_SO}/spec", _POC, "read"),
    _op("task.dispatch", "POST", f"{_SO}/dispatch", _POC, "off_machine"),
    # several dispatches at once (``dispatch-many``), each item what /dispatch takes
    _op("task.dispatch_batch", "POST", f"{_SO}/dispatch/batch", _POC, "off_machine"),
    # one command on a Hive (core/swarm_exec, ``swarm_out exec``): the callers of a dispatch
    # (the routes refuse a job); reading and stopping one is theirs too
    _op("exec.start", "POST", f"{_SO}/exec", _PO, "off_machine"),
    _op("exec.output", "GET", f"{_SO}/exec/{{exec_id}}", _PO, "read"),
    _op("exec.stop", "POST", f"{_SO}/exec/{{exec_id}}/stop", _PO, "change"),
    # a session's dispatch plan (core/swarm_out_plans): written by the daemon on the owner
    # agent's request (``swarm_out plan write``), read by the person's Canvas Runs tab and
    # Swarm Run card and by the agent (``plan show``). A plan's packages go out through
    # task.spec and task.dispatch with ``plan`` in the body (``plan dispatch``): no route of
    # their own
    _op("plan.write", "POST", f"{_SO}/plans", (OWNER,), "change"),
    _op("plan.view", "GET", f"{_SO}/plans", _PO, "read"),
    # its owner's explicit end (``swarm_out plan finish``): no package is added or
    # dispatched again, so a ToDo that waits for the plan may close once all are accepted
    _op("plan.finish", "POST", f"{_SO}/plans/{{plan_id}}/finish", (OWNER,), "change"),
    # a plan nothing went out of, removed by the command that just wrote it
    # (``dispatch-many --new`` / ``dispatch --new`` whose every send was refused)
    _op("plan.forget", "POST", f"{_SO}/plans/{{plan_id}}/forget", (OWNER,), "change"),
    # why the work of the caller's turn stays on this machine (core/placement_nudge
    # .record_stay): a line in this machine's own record, nothing else changes
    _op("placement.stay", "POST", f"{_SO}/stay", (OWNER,), "change"),
    # which machines have room, for the caller's turn as its local code work starts
    # (core/placement_nudge.at_start, read by ``session_worktree create``)
    _op("placement.view", "GET", f"{_SO}/placement", (OWNER,), "read"),
    # ── the Swarm Out session the backend sends to (core/swarm_hub) ──
    # the session it started while the tab had none, and the tab's adoption of it
    _op("hub.view", "GET", f"{_SO}/hub", _P, "read"),
    _op("hub.adopt", "POST", f"{_SO}/hub/adopt", _P, "change"),
    # a scheduled job hands work to that session (core/job_message): one system message,
    # the job's text fenced as data; the session's agent dispatches it and owns those runs
    _op("hub.job_message", "POST", f"{_SO}/hub/job-message", (PERSON, JOB), "change"),
    # ── the commands on a run (run-review §1.1): the person's, and the dispatching agent's
    # (design 2026-10-31-swarm-out-agent-owns-its-runs §2.1): every run was dispatched by
    # an agent, which answers for it. What an agent may not do with them (land person-only
    # paths it did not name reviewed, discard while something would be lost, re-send more
    # than twice) the routes refuse for ``by: agent`` (core/swarm_out_actor) ──
    _op("run.accept", "POST", f"{_SO}/runs/{{dispatch_id}}/verdict", _PO, "irreversible"),
    # "landed by hand" settles the run and releases its workspace with any commits not
    # landed yet: person-only, unchecked (an agent lands commits with return/land)
    _op("run.manual_landed", "POST", f"{_SO}/runs/{{dispatch_id}}/manual-landed", _P, "irreversible"),
    # the dispatching agent's record of a landing it made by hand after return/land
    # answered a conflict: git here checks the named commits first (on the prepared
    # branch, after the base, carrying the run's change to the returned files), then the
    # run settles accepted
    _op("run.landed_by_hand", "POST", f"{_SO}/runs/{{dispatch_id}}/landed-by-hand", (OWNER,), "irreversible"),
    _op("run.return_prepare", "POST", f"{_SO}/runs/{{dispatch_id}}/return/prepare", _PO, "change"),
    # both versions of one changed file the prepared review lists, from git's objects
    # here (core/hive_return.file_versions): nothing written, nothing sent
    # the returned file for the person's diff view; an agent reviews the change with git in
    # this machine's checkout, so Hive-written file text reaches no agent through it
    _op("run.return_file", "GET", f"{_SO}/runs/{{dispatch_id}}/return/file", _P, "read"),
    _op("run.return_land", "POST", f"{_SO}/runs/{{dispatch_id}}/return/land", _PO, "irreversible"),
    _op("run.rerun", "POST", f"{_SO}/runs/{{dispatch_id}}/rerun", _PO, "change"),
    _op("run.stop", "POST", f"{_SO}/runs/{{dispatch_id}}/stop", _PO, "change"),
    _op("run.discard", "POST", f"{_SO}/runs/{{dispatch_id}}/discard", _PO, "irreversible"),
    # a run held back only by returned files that never came: settled without them, a
    # recorded decision (it releases the Hive workspace, and the files there with it)
    _op("run.settle_without_files", "POST", f"{_SO}/runs/{{dispatch_id}}/settle-without-files", _PO,
        "irreversible"),
    # a session of the same person takes over a run whose owner session is gone, or takes
    # back one SwarmAI moved away from it; the
    # person's New session in the Swarm Out tab hands that tab's open runs over
    _op("run.adopt", "POST", f"{_SO}/runs/{{dispatch_id}}/adopt", (OWNER,), "change"),
    _op("session.hand_over", "POST", f"{_SO}/sessions/hand-over", _P, "change"),
    # the open runs a session answers for: what the App asks before it closes a tab or
    # deletes a session (core/swarm_out_actor.open_runs_of)
    _op("session.open_runs", "GET", f"{_SO}/sessions/{{session_id}}/open-runs", _P, "read"),
    # the funnel's last gate (design 2026-11-02-hive-run-decision-record §1): the
    # dispatching agent hands a landed result it cannot judge to the person, and reports
    # the revert the person asked for; keeping or reverting is the person's
    _op("run.ask_person", "POST", f"{_SO}/runs/{{dispatch_id}}/ask-person", (OWNER,), "change"),
    _op("run.ask_answer", "POST", f"{_SO}/runs/{{dispatch_id}}/ask-person/answer", _P, "change"),
    _op("run.reverted", "POST", f"{_SO}/runs/{{dispatch_id}}/reverted", (OWNER,), "change"),
    # approvals and question answers share one route; the gate cannot read the body,
    # so the whole route is the person's (the dispatching agent answers through
    # ask.answer_host below, never this route)
    _op("ask.answer", "POST", f"{_SO}/asks/{{hive_id}}/{{session_id}}/{{request_id}}/answer",
        _P, "off_machine"),
    # the dispatching agent's own answer to a wait whose class it answers for, and its
    # hand-over of a wait to the person (design 2026-10-31-hive-approvals §2.3): the
    # session the route checks comes from the CLI, so an agent gives them only through it
    _op("ask.answer_host", "POST", f"{_SO}/runs/{{dispatch_id}}/waits/{{request_id}}/answer-host",
        (OWNER,), "off_machine"),
    _op("ask.escalate", "POST", f"{_SO}/runs/{{dispatch_id}}/waits/{{request_id}}/escalate",
        (OWNER,), "change"),
    # ── the ship loop's commands on a red CI line (routers/ship.py, core/ship_ci; design
    # 2026-12-01-ship-loop §4.3): the person's and the owner agent's. The route refuses an
    # agent that neither owns a landing in the red's range nor is its steward; a rerun
    # starts CI again off this machine, at most once per red (a counter) ──
    _op("ship.status", "GET", f"{_SO}/ship/status", _PO, "read"),
    _op("ship.rerun", "POST", f"{_SO}/ship/rerun", _PO, "off_machine"),
    _op("ship.fixed", "POST", f"{_SO}/ship/fixed", _PO, "change"),
    _op("ship.reverted", "POST", f"{_SO}/ship/reverted", _PO, "change"),
    # ── the Host proxy to a run's Hive session (routers/swarm_out_remote.py) ──
    _op("remote.relay_open", "POST", f"{_SO}/remote/{{sid}}/relay", _P, "change"),
    _op("remote.relay_close", "DELETE", f"{_SO}/remote/{{sid}}/relay", _P, "change"),
    # ── Hive management (routers/hive.py) ──
    # what costs money, deletes, hands over a password or sends code off this machine
    # is the person's; reads and keeping a Hive up to date are the owner agent's too
    _op("hive.account.list", "GET", f"{_HV}/accounts", _P, "read"),
    _op("hive.account.create", "POST", f"{_HV}/accounts", _P, "off_machine"),
    _op("hive.account.delete", "DELETE", f"{_HV}/accounts/{{account_id}}", _P, "irreversible"),
    _op("hive.account.verify", "POST", f"{_HV}/accounts/{{account_id}}/verify", _P, "off_machine"),
    _op("hive.instance.list", "GET", f"{_HV}/instances", _P, "read"),
    _op("hive.create", "POST", f"{_HV}/instances", _P, "off_machine"),
    _op("hive.instance.get", "GET", f"{_HV}/instances/{{instance_id}}", _P, "read"),
    _op("hive.delete", "DELETE", f"{_HV}/instances/{{instance_id}}", _P, "irreversible"),
    _op("hive.stop", "POST", f"{_HV}/instances/{{instance_id}}/stop", _P, "change"),
    # one Hive's own idle stop (always on, N minutes or the default): a setting, it starts
    # or stops nothing; the owner agent sets it too, through idle-stop (the person asks
    # their agent to keep a Hive on)
    _op("hive.idle_stop", "PUT", f"{_HV}/instances/{{instance_id}}/idle-stop", _PO, "change"),
    # the short name the person gives a machine (core/hive_alias): a label, reversible and
    # local, never the key; the owner agent sets it too when the person asks, through alias
    _op("hive.alias", "PUT", f"{_HV}/instances/{{instance_id}}/alias", _PO, "change"),
    # restarting a running Hive nothing uses (none of this Host's open runs, no session
    # streaming: the route checks both) is the owner agent's too, through restart-hive
    _op("hive.restart", "POST", f"{_HV}/instances/{{instance_id}}/restart", _PO, "change"),
    # starting a stopped Hive resumes a machine the person already has: the dispatching
    # agent may, when no Hive runs (zero-touch §1); creating, deleting, replacing one is
    # the person's
    _op("hive.start", "POST", f"{_HV}/instances/{{instance_id}}/start", _PO, "off_machine"),
    _op("hive.latest_version", "GET", f"{_HV}/latest-version", _PO, "read"),
    _op("hive.update", "POST", f"{_HV}/instances/{{instance_id}}/update", _PO, "change"),
    # who may log in to a Hive (hive/access.py): a key lets its holder act as the person on
    # the Hive (§2.4 ③), so making a key and rotating the Host's are the person's; revoking
    # one only takes access away, so the owner agent may do it for the person. (Listing
    # stays the person's: it shares its path with making a key, and the gate matches by path.)
    _op("hive.access.list", "GET", f"{_HV}/instances/{{instance_id}}/access", _P, "read"),
    _op("hive.access.add", "POST", f"{_HV}/instances/{{instance_id}}/access", _P, "off_machine"),
    _op("hive.access.revoke", "DELETE", f"{_HV}/instances/{{instance_id}}/access/{{user}}", _PO,
        "change"),
    _op("hive.access.rotate_host_key", "POST", f"{_HV}/instances/{{instance_id}}/rotate-host-key",
        _P, "change"),
    # a fresh origin secret (the value the Hive's CloudFront distribution sends): it replaces
    # a value that may have leaked and grants no one access (during the switch the origin is
    # still behind its security group and basic auth), so the owner agent may do it
    _op("hive.origin_secret.rotate", "POST",
        f"{_HV}/instances/{{instance_id}}/origin-secret/rotate", _PO, "change"),
    _op("hive.retry", "POST", f"{_HV}/instances/{{instance_id}}/retry", _P, "off_machine"),
    # a new Hive first, then the old one is deleted (§7.3: the last one is only replaced)
    _op("hive.replace", "POST", f"{_HV}/instances/{{instance_id}}/replace", _P, "irreversible"),
    _op("hive.brain.status", "GET", f"{_HV}/instances/{{instance_id}}/brains", _PO, "read"),
    _op("hive.brain.sync_defaults", "POST", f"{_HV}/instances/{{instance_id}}/brains/sync-defaults",
        _P, "off_machine"),
    _op("hive.brain.sync", "POST", f"{_HV}/instances/{{instance_id}}/brains/{{brain}}/sync", _P,
        "off_machine"),
    # Elastic Workers (hive/agentcore_provisioner; design 2026-11-20-swarm-out-multi-carrier
    # §6.8): the same callers as a Hive's list, create, update and delete. The Host keeps it
    # on standby by itself; an agent reads it in hive.list (core/swarm_out.hives: its row and
    # the standby's last result), since this path is also the person's turn-on
    _op("hive.elastic.status", "GET", f"{_HV}/elastic", _P, "read"),
    _op("hive.elastic.enable", "POST", f"{_HV}/elastic", _P, "off_machine"),
    _op("hive.elastic.update", "POST", f"{_HV}/elastic/{{location_id}}/update", _PO, "change"),
    _op("hive.elastic.disable", "DELETE", f"{_HV}/elastic/{{location_id}}", _P, "irreversible"),
    # the person's Elastic Workers switch and account choice (Swarm Out › settings)
    _op("hive.elastic.standby", "PUT", f"{_HV}/elastic/standby", _P, "off_machine"),
    # SSH machines (hive/ssh_provisioner; design 2026-11-24-swarm-out-ssh-machine §5.3):
    # adding one installs software on the person's machine and creates a role in the
    # account, and its settings decide what runs with the person's identity there, so these
    # are the person's, as Elastic Workers' are. An agent reads the machines in hive.list
    # (core/swarm_out.hives lists every row with its carrier). A machine follows the Host's
    # version by itself when idle (core/carriers/ssh.follow_host); updating one now is the
    # agent's as well as the person's, as an EC2 Hive's update and Elastic Workers' are
    # (`swarm_out update-hive` sends it here for an SSH machine)
    _op("hive.ssh.list", "GET", f"{_HV}/ssh", _P, "read"),
    _op("hive.ssh.add", "POST", f"{_HV}/ssh", _P, "off_machine"),
    _op("hive.ssh.retry", "POST", f"{_HV}/ssh/{{machine_id}}/retry", _P, "off_machine"),
    _op("hive.ssh.update", "POST", f"{_HV}/ssh/{{machine_id}}/update", _PO, "change"),
    _op("hive.ssh.options", "PATCH", f"{_HV}/ssh/{{machine_id}}", _P, "change"),
    _op("hive.ssh.remove", "DELETE", f"{_HV}/ssh/{{machine_id}}", _P, "irreversible"),
    # ── the SwarmAI AWS account (routers/aws_account.py; design
    # 2026-10-31-swarmai-aws-account §7.7): reads for the person and the agent; signing
    # in, connecting, keys and creating Hives for the person only; the credentials route
    # answers only the per-boot token the credential_process subcommand reads. ──
    _op("aws_account.get", "GET", _AA, _PO, "read"),
    _op("aws_account.verify", "POST", f"{_AA}/verify", _PO, "read"),
    _op("aws_account.check", "POST", f"{_AA}/check", _PO, "read"),
    _op("aws_account.credentials", "GET", f"{_AA}/credentials", (OWNER, CREDENTIAL_PROCESS), "read"),
    _op("aws_account.detect", "GET", f"{_AA}/detect", _PO, "read"),
    # automatic stage-2 checks: no prompt, no file written (core/aws_detect)
    _op("aws_account.detect_verify", "POST", f"{_AA}/detect/verify", _PO, "read"),
    # runs a program from the person's own profile that may prompt (Touch ID, MFA)
    _op("aws_account.detect_check", "POST", f"{_AA}/detect/check", _P, "change"),
    _op("aws_account.sso_start", "POST", f"{_AA}/sso/start", _P, "change"),
    _op("aws_account.sso_poll", "POST", f"{_AA}/sso/poll", _P, "change"),
    _op("aws_account.login_start", "POST", f"{_AA}/login/start", _P, "change"),
    _op("aws_account.login_status", "GET", f"{_AA}/login/status", _PO, "read"),
    _op("aws_account.keys", "POST", f"{_AA}/keys", _P, "change"),
    _op("aws_account.connect", "POST", f"{_AA}/connect", _P, "change"),
    _op("aws_account.permission_template", "GET", f"{_AA}/permission-template", _PO, "read"),
    # the defaults for new Hives (type, region): creates nothing
    _op("aws_account.hive_fleet", "PUT", f"{_AA}/hive-fleet", _P, "change"),
    # one Hive per click (EC2, CloudFront: it costs money)
    _op("aws_account.hive_add", "POST", f"{_AA}/hives", _P, "off_machine"),
    _op("aws_account.default_vpc", "POST", f"{_AA}/default-vpc", _P, "off_machine"),
    # ── served by a Hive, called by the Host's daemon (routers/hive_brains.py; 404 on a
    # desktop). No agent calls them, on either side. ──
    _op("hive.serve.brain_install", "PUT", f"{_HV}/brains/{{brain}}", (HOST,), "change"),
    _op("hive.serve.brain_list", "GET", f"{_HV}/brains", (HOST,), "read"),
    _op("hive.serve.repo", "PUT", f"{_HV}/repos", (HOST,), "change"),
    # the person's internal toolkit, pushed to an SSH machine Hive (core/toolkit_sync)
    _op("hive.serve.toolkit_install", "PUT", f"{_HV}/toolkit", (HOST,), "change"),
    _op("hive.serve.toolkit_state", "GET", f"{_HV}/toolkit", (HOST,), "read"),
    # the person's own settings and skills, pushed to an SSH machine Hive (core/host_sync)
    _op("hive.serve.host_sync_install", "PUT", f"{_HV}/host-sync", (HOST,), "change"),
    _op("hive.serve.host_sync_state", "GET", f"{_HV}/host-sync", (HOST,), "read"),
    _op("hive.serve.host_sync_withdraw", "DELETE", f"{_HV}/host-sync", (HOST,), "change"),
    # free the build tools' disk now (core/build_workspace ``reclaim``): the Host asks when an
    # SSH machine's disk is nearly full (core/carriers/ssh ``reclaim_soon``)
    _op("hive.serve.reclaim", "POST", f"{_HV}/reclaim", (HOST,), "change"),
    _op("hive.serve.work", "POST", f"{_HV}/work", (HOST,), "change"),
    _op("hive.serve.work_order", "GET", f"{_HV}/work/{{work_id}}", (HOST,), "read"),
    # a work order's check record (scripts/task_checks), read by the Host for the
    # checks' statuses
    _op("hive.serve.work_checks", "GET", f"{_HV}/work/{{work_id}}/checks", (HOST,), "read"),
    _op("hive.serve.work_release", "POST", f"{_HV}/work/{{work_id}}/release", (HOST,), "irreversible"),
    # one command of the Host's in a worktree of its own (core/hive_exec)
    _op("hive.serve.exec_known", "GET", f"{_HV}/exec", (HOST,), "read"),
    _op("hive.serve.exec_start", "POST", f"{_HV}/exec", (HOST,), "change"),
    _op("hive.serve.exec_output", "GET", f"{_HV}/exec/{{exec_id}}", (HOST,), "read"),
    _op("hive.serve.exec_stop", "POST", f"{_HV}/exec/{{exec_id}}/stop", (HOST,), "change"),
    _op("hive.serve.exec_file", "GET", f"{_HV}/exec/{{exec_id}}/files/{{n}}", (HOST,), "read"),
    _op("hive.serve.exec_forget", "DELETE", f"{_HV}/exec/{{exec_id}}", (HOST,), "irreversible"),
    _op("hive.serve.bundle", "GET", f"{_HV}/bundles/{{session_id}}/{{key}}", (HOST,), "read"),
    _op("hive.serve.usage", "GET", f"{_HV}/usage", (HOST,), "read"),
    # an AgentCore Hive's own busy answer (core/hive_agentcore.busy; 404 on any other)
    _op("hive.serve.busy", "GET", f"{_HV}/busy", (HOST,), "read"),
    _op("hive.serve.records", "GET", f"{_HV}/records/{{session_id}}", (HOST,), "read"),
    _op("hive.serve.record", "GET", f"{_HV}/records/{{session_id}}/{{seq}}", (HOST,), "read"),
    _op("hive.serve.lessons", "GET", f"{_HV}/lessons/{{session_id}}", (HOST,), "read"),
)

#: app routes that stand for many ops (the proxy's catch-all forwards exactly ROUTES)
WILDCARD_ROUTES = {f"{_SO}/remote/{{sid}}/{{path:path}}": "remote."}


def _remote_ops() -> "tuple[Op, ...]":
    """One op per forwarded proxy route. Writing into a Hive session (sending, answering
    for it, stopping, compacting) is the person's (run-review §1.1); reading it is the
    owner agent's too (the run's result already hands the agent the Hive's text)."""
    from core.swarm_out_remote import ROUTES
    out = []
    for r in ROUTES:
        kind = "read" if r.method == "GET" else "write"
        name = "remote." + kind + "." + re.sub(r"[{}]", "", r.template).replace("/", ".")
        out.append(_op(name, r.method, f"{_SO}/remote/{{sid}}/{r.template}",
                       _PO if kind == "read" else _P, "read" if kind == "read" else "change"))
    return tuple(out)


@lru_cache(maxsize=1)
def ops() -> "tuple[Op, ...]":
    """Every op: the rows above plus one per proxy route."""
    return _STATIC + _remote_ops()


# possessive: a parameter takes its whole segment, so a shorter person-only path cannot
# match inside a longer owner path by stopping early (``…/instances/${IID}/brains`` is not
# ``…/instances/{instance_id}``)
_PARAM = r"[^\s/'\"?#]++"
# where a path ends: right after its last segment, at any character that cannot continue
# that segment (``…/stop,`` ``…/stop.``); after trailing slashes (the server redirects
# ``…/stop//`` to ``…/stop``) only at the end of the word, so ``…/instances/${ID}/…``
# is not ``…/instances``
_END = r"(?:/+(?=$|[\s'\"?#;&|)<>`\\])|(?![\w/%-]))"


def _template_re(template: str) -> str:
    parts = re.split(r"(\{[^}]+\})", template)
    return "".join(_PARAM if p.startswith("{") else re.escape(p) for p in parts) + _END


def _segments_re(template: str) -> "re.Pattern[str]":
    return re.compile("^" + "".join(
        "[^/]+" if p.startswith("{") else re.escape(p)
        for p in re.split(r"(\{[^}]+\})", template)) + "$")


#: the commands on a run an agent gives through the Swarm Out CLI (``scripts.swarm_out``)
#: or a Swarm Run lead's ``pipeline-v1 child`` commands (``core.run_protocol.child_cli``,
#: on the run's own children): the CLI checks what the route does not (when a Hive may be
#: started, a restart's end, the reason it records), so core/run_owner_gate points an
#: agent's direct HTTP call to one of them at the CLI. Who gives a command is the caller
#: credential's, never the request's (routers/swarm_out.py ``_actor``)
AGENT_LIMITED = frozenset({"run.accept", "run.return_prepare", "run.return_land", "run.landed_by_hand",
                           "run.rerun", "run.stop", "run.discard",
                           "run.settle_without_files", "run.adopt",
                           "ask.answer_host", "ask.escalate", "run.ask_person", "run.reverted",
                           # only when no Hive takes this Host's runs: the CLI checks it
                           "hive.start",
                           # through restart-hive, which waits for the restart to end
                           "hive.restart",
                           # through idle-stop
                           "hive.idle_stop",
                           # a plan's owner is the session the request names: only the CLI
                           # names this one (its SWARM_APP_SESSION_ID), so another session's
                           # plan is never rewritten by a direct call. plan.view shares its
                           # path (the gate matches paths): an agent reads with `plan show`
                           "plan.write", "plan.view", "plan.finish"})


@lru_cache(maxsize=1)
def _agent_limited() -> "tuple[tuple[Op, re.Pattern[str]], ...]":
    return tuple((op, re.compile(_template_re(op.path))) for op in ops() if op.name in AGENT_LIMITED)


def agent_limited_match(text: str) -> "Op | None":
    """The first command on a run whose path appears in *text* (decoded, de-quoted by
    the caller), else None (core/run_owner_gate points the call at the CLI)."""
    for op, rx in _agent_limited():
        if rx.search(text):
            return op
    return None


def match(method: str, path: str) -> "Op | None":
    """The op for a concrete request (``path`` without the query), else None."""
    for op in ops():
        if op.method == method and _segments_re(op.path).match(path):
            return op
    return None
