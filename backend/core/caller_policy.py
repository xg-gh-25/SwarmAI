"""What a caller may do at the routes that need more than a credential.

Two checks, both read from lists that already exist (no route list of their own):

- ``ops_guard``: a router dependency of the Swarm Out, Hive and AWS-account routers
  (``routers/swarm_out.py``, ``swarm_out_remote.py``, ``hive.py``, ``hive_brains.py``,
  ``hive_bots.py``, ``aws_account.py``). It reads the operation the request is from
  ``core/swarm_out_ops`` (every route of those routers has a row:
  ``tests/test_swarm_out_ops.py``): a change only the person makes there needs the person
  (``caller_identity.require_person``), a route the Host calls on a Hive needs the Host
  (caller ``hive``), a person's read refuses an agent's or a job's key, a route a scheduled
  script job calls needs that job's run or the person (``caller_identity.is_script_job``),
  and the credentials route needs any credential. It replaces the command-text matching of the same table that
  ``core/run_owner_gate`` did.
- ``refuse_job`` / ``refuse_job_path``: a job may not write through the daemon what its own
  sandbox may not write (``core/protected_paths``, the same deny list
  ``jobs.executor._job_settings`` gives it). Routes that write files, install a skill or an
  MCP, or create a job call them with ``request.state.caller``.

Raises ``caller_identity.CallerRefused`` (403 by the handler in ``main.py``).
Public: ``ops_guard``, ``refuse_job``, ``refuse_job_path``.
"""
from __future__ import annotations

from pathlib import Path
from typing import Union

from fastapi import Request

from core import caller_identity
from core.caller_identity import Caller, CallerRefused

_UNSAFE = frozenset({"POST", "PUT", "PATCH", "DELETE"})


def _decide(method: str, path: str, caller: Caller) -> None:
    from core import swarm_out_ops as ops
    op = ops.match(method, path)
    if op is None:
        return
    callers = op.callers
    if callers == {ops.HOST}:
        # served on a Hive and called by the Host's daemon only (a person's web login is
        # not the Host: middleware/hive_auth.login_caller_kind)
        if caller.kind != "hive":
            raise CallerRefused(f"{op.name} is the Host's call")
        return
    if ops.JOB in callers:
        # handed in by a run of a scheduled script job (caller_identity.is_script_job) or
        # the person; an agent, an agent-task job, a managed service, the system and none
        # are refused, whatever the method
        if not (caller_identity.speaks_for_person(caller) or caller_identity.is_script_job(caller)):
            raise CallerRefused(f"{op.name} is a scheduled script job's or the person's call")
        return
    if ops.OWNER in callers:
        if ops.CREDENTIAL_PROCESS in callers and caller.kind == "none":
            raise CallerRefused(f"{op.name} needs a caller credential")
        return
    if ops.PERSON in callers:
        if method in _UNSAFE:
            caller_identity.require_person(caller, op.name)
        elif caller.kind in ("agent", "job"):
            # a read the person makes in the App: an agent or a job that names itself is
            # refused (a keyless read is not identified, like every read)
            raise caller_identity.NotThePerson(op.name, caller)


async def ops_guard(request: Request) -> None:
    """Router dependency: :func:`_decide` for this request's operation."""
    _decide(request.method, request.scope.get("path") or request.url.path,
            caller_identity.of_request(request))


def refuse_job(caller: Caller, what: str) -> None:
    """A job may not *what* (install a skill or an MCP, create a job): their
    targets are all on a job's deny list (``protected_paths.runs_later_rules``)."""
    if not isinstance(caller, Caller):
        raise TypeError("a Caller is required")
    if caller.kind == "job":
        raise CallerRefused(f"a job may not {what}")


def refuse_job_path(caller: Caller, path: Union[str, Path]) -> None:
    """A job may not write *path* when its sandbox may not (``protected_paths.job_denied``)."""
    if not isinstance(caller, Caller):
        raise TypeError("a Caller is required")
    if caller.kind != "job":
        return
    from core.protected_paths import job_denied
    if job_denied(Path(path)):
        raise CallerRefused("a job may not write this path (its sandbox denies it)")


async def refuse_job_writes(request: Request) -> None:
    """Router dependency of the router that installs or changes MCP servers
    (``routers/mcp.py``): every target it writes is
    on a job's deny list (``protected_paths.runs_later_rules``: the workspace ``.claude``,
    SwarmAI's settings), so a job caller's write there is refused; reads go on."""
    if request.method in _UNSAFE:
        refuse_job(caller_identity.of_request(request), "install or change MCP servers")


def person_only(what: str):
    """A route dependency: the route is a decision only the person makes (*what*, named in
    the 403), for a route whose handler is the decision itself (settings, sign-in,
    backup, a push)."""
    async def _person_only(request: Request) -> None:
        caller_identity.require_person(caller_identity.of_request(request), what)
    return _person_only
