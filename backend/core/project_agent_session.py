"""A session that works under a Brain's Project Agent (design
2026-10-28-project-agent-flow §8): the pinned values its gates read, and the Brain
gates it runs.

**The pin.** When a session starts under a Project Agent (a chat request or a
dispatch names the Brain and, optionally, the mode and the revision it was shown),
``make_pin`` reads the definition once and fixes what the session's hooks enforce:
the mode, the definition's revision, the actions reserved for a person and the gates
to run (the mode's own lists, which only add to the shared ones), the digest of
the Brain's ``3-gates/``, and the text of the Brain's policies (``policies``: on the
host read from its DDD, on a Hive the host's text, design
2026-12-01-project-agent-from-ddd §4). The router records it in ``sessions.metadata.project_agent``
as soon as the session row exists, before the turn waits for a slot (a session whose
pin cannot be recorded does not start). The hooks read it from there on their first
call (``current_pin``, then cached in the hook context), so a queued first send, a
drained message and a session after a backend restart are all pinned to the same
values. A pin that cannot be read gives ``{"broken": <why>}``: Bash, Write and Edit
are refused, never let through.

**The gates** (``run_gates``): every file of ``3-gates/`` of the Brain version the
session's turn reads (``brain_view``: on a Hive a turn keeps its version while a newer
one is installed) is read once; the digest of
those bytes must equal the pinned one ("the Brain's gates were changed" otherwise),
and each enforced gate runs from those same bytes, copied into an empty temporary
directory: the backend's own interpreter (isolated mode in a source checkout), that
directory as cwd and HOME, only ``PATH`` and ``LANG`` from the environment, its own
process group, killed as a group after ``GATE_TIMEOUT_S``. The Kiro protocol: the tool
call as JSON on stdin; exit 2 refuses it, with stderr as the reason. Any other
non-zero exit, a timeout, or a gate that cannot be started refuses the call too: under
a Project Agent the rules are meant to hold.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import subprocess
import tempfile
from pathlib import Path
from typing import Any, Optional

import yaml

from core.project_agent import (GENERAL_BRAIN, PROJECT_AGENT_FILE, RESERVED_ACTIONS, _list_of_dicts, _mode_view,
                                gates_snapshot, general_brain_dir, normalize, revision, validate)
from core import process_group

logger = logging.getLogger(__name__)

PIN_KEY = "project_agent"
_PIN_FOR = "_project_agent_session"
GATE_TIMEOUT_S = 5
#: the tools a Brain gate runs for (v1): the ones that run a command or write a file
GATED_TOOLS = frozenset({"Bash", "Write", "Edit", "MultiEdit", "NotebookEdit"})
_NAME_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,79}")
_REASON_MAX = 1000


#: the fixed code of each kind of PinError, the ``code`` of the Hive's 400 answer to a
#: chat request it cannot pin (routers/chat): the Host says the kind in its own words
#: (core/swarm_out ``PIN_REFUSALS``) and never shows the Hive's text
PIN_UNKNOWN_BRAIN = "PIN_UNKNOWN_BRAIN"            # no Brain of that name (or a bad name)
PIN_UNREADABLE = "PIN_UNREADABLE"                  # no readable definition, or not a mapping
PIN_DEFINITION = "PIN_DEFINITION_PROBLEMS"         # validate() found problems
PIN_GATES_CHANGED = "PIN_GATES_CHANGED"            # 3-gates/ changed while pinning
PIN_REVISION = "PIN_REVISION_MISMATCH"             # not the revision the host sent
PIN_UNKNOWN_MODE = "PIN_UNKNOWN_MODE"              # the definition has no such mode
PIN_EXECUTION = "PIN_BAD_EXECUTION"                # how the task runs cannot be taken
PIN_NO_REVISION = "PIN_NO_REVISION"                # the request names no revision
PIN_CORRECTION = "PIN_CORRECTION"                  # a correction's pipeline run (advance_pipeline_pin)
PIN_CODES = frozenset({PIN_UNKNOWN_BRAIN, PIN_UNREADABLE, PIN_DEFINITION, PIN_GATES_CHANGED,
                       PIN_REVISION, PIN_UNKNOWN_MODE, PIN_EXECUTION, PIN_NO_REVISION, PIN_CORRECTION})


class PinError(ValueError):
    """The session cannot be pinned to this Project Agent; ``code`` says which kind
    (one of ``PIN_CODES``, or None for no kind)."""

    def __init__(self, message: str, code: Optional[str] = None):
        # None: no kind (the Hive's 400 then says VALIDATION_FAILED, which the Host reads
        # as an older Hive's); every raise here names its kind
        super().__init__(message)
        self.code = code


def brain_dir(workspace: Path, brain: str) -> Path:
    """The Brain's directory: ``Projects/<brain>`` (a direct child), or the General
    Brain's ``Knowledge/Library``."""
    if brain == GENERAL_BRAIN:
        return general_brain_dir(workspace)
    if not isinstance(brain, str) or not _NAME_RE.fullmatch(brain) or brain in (".", ".."):
        raise PinError(f"not a Brain name: {brain!r}", PIN_UNKNOWN_BRAIN)
    root = (Path(workspace) / "Projects").resolve()
    d = (root / brain).resolve()
    if d.parent != root or not d.is_dir() or brain not in os.listdir(root):
        # on a case-insensitive disk "swarmai" resolves to SwarmAI: the name must be
        # the one on disk, or a Hive (case-sensitive) gets a second copy
        raise PinError(f"no Brain named {brain}", PIN_UNKNOWN_BRAIN)
    return d


def brain_view(workspace: Path, brain: str, session_id: Optional[str] = None) -> Path:
    """``brain_dir`` as the session's turn reads it: on a Hive, the version it holds when
    a newer one was installed since (``core.brain_versions.view``; the session defaults
    to ``SWARM_APP_SESSION_ID``). For reading only: writers use ``brain_dir``."""
    from core import brain_versions
    return brain_versions.view(workspace, brain, brain_dir(workspace, brain), session_id)


_RUN_ID_RE = re.compile(r"run_[0-9a-f]{8}")


def pin_execution(value: Any, repos: Optional[dict[str, str]] = None) -> Optional[dict[str, Any]]:
    """How a dispatched session runs, as the Host decided it (design 2026-10-30-run-spec
    §4.2): ``{"how": "native"}`` or ``{"how": "pipeline", "profile", "run_id",
    "requirement", "repos"}`` (``repos``: the writable worktrees of its work order, the
    run's roots). None when the request names none. Raises PinError on a bad value."""
    if value is None:
        return None
    from core.run_protocol.lifecycle import PROFILE_STAGES
    if not isinstance(value, dict) or value.get("how") not in ("native", "pipeline"):
        raise PinError("the dispatch says no valid way to run the task", PIN_EXECUTION)
    if value["how"] == "native":
        return {"how": "native"}
    prof, run_id, req = value.get("profile"), value.get("run_id"), value.get("requirement")
    if prof not in PROFILE_STAGES or not isinstance(run_id, str) or not _RUN_ID_RE.fullmatch(run_id) \
            or not (req is None or isinstance(req, str)):
        raise PinError("the dispatch names a pipeline run this Hive cannot create", PIN_EXECUTION)
    return {"how": "pipeline", "profile": prof, "run_id": run_id, "requirement": req,
            "repos": dict(repos or {})}


def request_policies(request: Any) -> Any:
    """The policy text a host's pin request carries: ``policies`` (a host since design
    2026-12-01-project-agent-from-ddd), else ``rules`` (an older host's verified rules, the
    same kind of text); None when it names neither."""
    if not isinstance(request, dict):
        return None
    return request["policies"] if "policies" in request else request.get("rules")


def pin_policies(value: Any) -> list[str]:
    """The policies a host's pin request carries: each non-empty string, whole and in
    order (no count or size limit: the design sets none, R23). Any other item is dropped
    and logged; not a list gives [] (never an error: the task runs without them)."""
    if not isinstance(value, list):
        return []
    kept = [r.strip() for r in value if isinstance(r, str) and r.strip()]
    if len(kept) != len(value):
        logger.warning("pin request policies: kept %d of %d", len(kept), len(value))
    return kept


def stored_policies(pin: Any) -> list[str]:
    """The policy text of a stored pin: ``policies``, or ``rules`` on a pin made before
    the policies (a session pinned by an older release)."""
    if not isinstance(pin, dict):
        return []
    return pin_policies(pin["policies"] if "policies" in pin else pin.get("rules"))


def make_pin(workspace: Path, brain: str, mode: Optional[str] = None,
             seen_revision: Optional[str] = None, execution: Any = None,
             repos: Optional[dict[str, str]] = None, policies: Any = None,
             page_for: Any = None) -> dict[str, Any]:
    """The values a session under *brain*'s Project Agent enforces. Raises PinError
    when there is no valid definition, the mode does not exist, or the definition
    changed since *seen_revision*. ``execution``: how the task runs, decided by the
    Host (``pin_execution``); ``repos`` its writable worktrees. ``policies``: the policy
    text of the host's request (``request_policies``), kept only on a Hive. ``page_for``:
    who the page the task changes is for (core/first_look), kept as given."""
    ex = pin_execution(execution, repos)
    d = brain_dir(workspace, brain)
    target = d / PROJECT_AGENT_FILE
    try:
        raw = target.read_text(encoding="utf-8")
        doc = yaml.safe_load(raw)
    except (OSError, UnicodeError, yaml.YAMLError):
        raise PinError(f"{brain} has no readable Project Agent", PIN_UNREADABLE) from None
    if not isinstance(doc, dict):
        raise PinError(f"{brain}'s Project Agent is not a mapping", PIN_UNREADABLE)
    problems = validate(doc, d)
    if problems:
        raise PinError(f"{brain}'s Project Agent has problems: {'; '.join(problems[:3])}", PIN_DEFINITION)
    before, _files = gates_snapshot(d)
    rev = revision(d)
    digest, _files = gates_snapshot(d)
    if before != digest:
        raise PinError(f"{brain}'s gates changed while the session was being pinned; try again",
                       PIN_GATES_CHANGED)
    if seen_revision and rev != seen_revision:
        raise PinError(f"{brain}'s Project Agent is not the revision the host sent", PIN_REVISION)
    n = normalize(doc)
    modes = {m.get("id"): m for m in _list_of_dicts(n.get("modes"))}
    mid = mode or n.get("default_mode")
    if mid not in modes:
        raise PinError(f"{brain}'s Project Agent has no mode {mid!r}", PIN_UNKNOWN_MODE)
    view = _mode_view(modes[mid], n)
    from core.app_role import is_persons_copy
    pin = {"brain": brain, "mode": mid, "revision": rev,
           # the person's own machine asks them, as their computer does; it refuses nothing
           "reserved": [] if is_persons_copy() else sorted(RESERVED_ACTIONS), "gates": view["gates"], "gates_digest": digest}
    if ex is not None:
        pin["execution"] = ex
    if isinstance(page_for, str) and page_for.strip():
        pin["page_for"] = page_for.strip()
    from core.app_role import is_worker
    if is_worker():
        # rendered on the host from its DDD; a Hive never reads its own copy for them
        kept = pin_policies(policies)
    else:
        # the host reads its own DDD: a request's text is never taken for the person's
        from core.project_agent_ddd import policy_texts
        kept = policy_texts(d)
    if kept:
        pin["policies"] = kept
    return pin


def create_pinned_run(session_id: str, pin: dict[str, Any]) -> Optional[str]:
    """Create the pipeline run a pin names, owned by *session_id*, before the session's
    first message reaches the model (run-spec §4.2: the agent never creates it). The
    run id, or None when the pin runs native (or says nothing). Raises on failure: the
    caller does not start the session. Blocking: call it in a thread."""
    ex = pin.get("execution") if isinstance(pin, dict) else None
    if not isinstance(ex, dict) or ex.get("how") != "pipeline":
        return None
    from core.run_protocol.cli_commands import create_run
    engine, _binding, _knowledge, _file = create_run(
        project=pin["brain"], profile=ex["profile"], session_id=session_id, repos=ex.get("repos") or {},
        run_id=ex["run_id"], transcript_ids=[], requirement=ex.get("requirement"),
        owner_source="host", review_answers="host", brain_policies=stored_policies(pin),
        agent_mode=pin.get("mode") if isinstance(pin.get("mode"), str) else None)
    return engine.run_id


async def advance_pipeline_pin(session_id: str, execution: Any) -> Optional[dict[str, Any]]:
    """A correction (Swarm Out re-run) of a pipeline session whose run has ended: create
    the next run the Host named (*execution*: ``{"how": "pipeline", "profile",
    "run_id", "requirement"}``) on the same worktrees, owned by the session, and record
    the pin with it, so the correction goes through the pipeline too (the agent never
    creates a run, run-spec §4.2). Only ``execution`` is taken from the request: the
    Brain, mode, revision and gates stay the ones the session was pinned to. Returns the
    new pin; None when the session's run is still open (the correction continues in
    it). Raises PinError when the session is not such a session or the run cannot be
    made; the pin is then unchanged."""
    from database import db
    try:
        row = await db.sessions.get(session_id)
    except Exception as exc:  # noqa: BLE001 — reported as a refusal
        raise PinError("the session record cannot be read", PIN_CORRECTION) from exc
    meta = (row or {}).get("metadata")
    stored = meta.get(PIN_KEY) if isinstance(meta, dict) else None
    pin = None if stored is None else _valid_pin(stored)
    old = pin.get("execution") if isinstance(pin, dict) and not pin.get("broken") else None
    if not isinstance(old, dict) or old.get("how") != "pipeline":
        raise PinError("the session is not a pipeline session of a dispatched task", PIN_CORRECTION)
    from config import get_app_data_dir
    from core.run_protocol.engine import logged_terminal
    if not await asyncio.to_thread(logged_terminal, get_app_data_dir(), old["run_id"]):
        return None
    ex = pin_execution(execution, old.get("repos"))
    if ex is None or ex["how"] != "pipeline" or ex["run_id"] == old["run_id"]:
        raise PinError("the correction names no new pipeline run", PIN_CORRECTION)
    if ex["profile"] != old["profile"]:
        # the profile is how much of the process the task gets: fixed at dispatch
        raise PinError("a correction runs with the task's own profile", PIN_CORRECTION)
    new = {**pin, "execution": ex}
    # recorded first, as a first message is (session_router): a run never exists that
    # the session's record does not name
    if not await record_pin(session_id, new):
        raise PinError("the session record could not be updated; nothing was created", PIN_CORRECTION)
    try:
        await asyncio.to_thread(create_pinned_run, session_id, new)
    except Exception as exc:  # noqa: BLE001 — the old pin is put back
        logger.error("project agent: the correction's run for %s was not created: %s", session_id, exc)
        if not await record_pin(session_id, pin):
            await record_pin(session_id, {"broken": "a correction's pipeline run could not be created"})
        raise PinError("the correction's pipeline run could not be created", PIN_CORRECTION) from exc
    return new


def set_pin(session_context: dict[str, Any], pin: Optional[dict[str, Any]]) -> None:
    """Put *pin* into the hook context for the session the context now names."""
    session_context[PIN_KEY] = pin
    session_context[_PIN_FOR] = session_context.get("sdk_session_id")


def _valid_pin(value: Any) -> Optional[dict[str, Any]]:
    """A stored pin as the hooks read it, or ``{"broken": …}`` when it is not one."""
    if not isinstance(value, dict):
        return {"broken": "the session's Project Agent record cannot be read"}
    keys = ("brain", "mode", "revision", "gates_digest")
    if not all(isinstance(value.get(k), str) and value.get(k) for k in keys) or not isinstance(
            value.get("reserved"), list) or not isinstance(value.get("gates"), list):
        return {"broken": "the session's Project Agent record is incomplete"}
    # ``execution`` is on a pin made since the run spec (a session pinned before has none);
    # read back with the rules it was made by
    ex = value.get("execution")
    if ex is not None:
        try:
            ok = pin_execution(ex, ex.get("repos") if isinstance(ex, dict) else None) is not None
        except PinError:
            ok = False
        if not ok or (isinstance(ex, dict) and ex.get("repos") is not None and not isinstance(ex.get("repos"), dict)):
            return {"broken": "the session's Project Agent record names no valid way to run"}
    return value


async def current_pin(session_context: Optional[dict[str, Any]]) -> Optional[dict[str, Any]]:
    """The pin of the session the hook context names: the one set at its start, else
    the one recorded on the session (after a restart). None = not a Project Agent
    session. A database that cannot be read gives ``{"broken": …}`` for this call
    (not cached): a session that may be under a Project Agent never runs a gated
    tool without its rules."""
    if not session_context:
        return None
    sid = session_context.get("sdk_session_id")
    if PIN_KEY in session_context and session_context.get(_PIN_FOR) == sid:
        return session_context[PIN_KEY]
    if not sid:
        return None
    try:
        from database import db
        row = await db.sessions.get(sid)
    except Exception as exc:  # noqa: BLE001 — unknown this call; asked again next call
        # it may be a Project Agent session: its gated tools are refused for this
        # call rather than run without its rules (the answer is not cached)
        logger.warning("project agent: session %s record unreadable: %s", sid, exc)
        return {"broken": "the session record cannot be read right now; try again"}
    meta = (row or {}).get("metadata")
    stored = meta.get(PIN_KEY) if isinstance(meta, dict) else None
    pin = None if stored is None else _valid_pin(stored)
    set_pin(session_context, pin)
    return pin


async def record_pin(session_id: str, pin: dict[str, Any]) -> bool:
    """Write *pin* into the session's ``metadata.project_agent`` (read back after a
    restart), keeping the rest of the metadata. False when the row is missing or the
    write failed: the caller does not start the session (its rules would be lost on
    a restart)."""
    try:
        from database import db
        row = await db.sessions.get(session_id)
        if row is None:
            logger.error("project agent: session %s not found to record its pin", session_id)
            return False
        meta = row.get("metadata") if isinstance(row.get("metadata"), dict) else {}
        await db.sessions.update(session_id, {"metadata": {**meta, PIN_KEY: pin}})
        return True
    except Exception as exc:  # noqa: BLE001 — reported to the caller
        logger.error("project agent: recording the pin failed for %s: %s", session_id, exc)
        return False


# ── Brain gates ──────────────────────────────────────────────────────────────

def _gate_argv(script: Path) -> list[str]:
    from utils.backend_bin import is_frozen, python_argv
    # a source checkout's interpreter takes -I (no user site, no PYTHON* variables, no
    # script directory on sys.path); the packaged program's `py` has no such flags and
    # gets the same effect from the empty directory and the allowlisted environment
    return [*python_argv(), *([] if is_frozen() else ["-I"]), str(script)]


def _run_one(name: str, body: bytes, payload: bytes) -> Optional[str]:
    """Run one gate from *body*; the refusal reason, or None when it lets the call
    through."""
    with tempfile.TemporaryDirectory(prefix="brain-gate-") as tmp:
        script = Path(tmp) / f"{name}.py"
        script.write_bytes(body)
        env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "LANG": os.environ.get("LANG", "C.UTF-8"),
               "HOME": tmp}
        # stdin and stderr are files beside the temp directory, not pipes: nothing a
        # gate leaves running can hold a pipe open and keep this call waiting
        io_dir = Path(tempfile.mkdtemp(prefix="brain-gate-io-"))
        try:
            (io_dir / "in.json").write_bytes(payload)
            with open(io_dir / "in.json", "rb") as fin, open(io_dir / "err.txt", "wb") as ferr:
                # its own process group (core/process_group): at the timeout, on an
                # exception here and at the daemon's shutdown the gate and everything it
                # started end; what it leaves in its group after a normal end is ended too
                try:
                    proc = process_group.run(_gate_argv(script), cwd=tmp, env=env, stdin=fin,
                                             stdout=subprocess.DEVNULL, stderr=ferr,
                                             timeout=GATE_TIMEOUT_S, grace=0)
                except OSError as exc:
                    return f"Brain gate {name} could not start ({type(exc).__name__})"
                except subprocess.TimeoutExpired:
                    return f"Brain gate {name} did not answer within {GATE_TIMEOUT_S}s"
            text = (io_dir / "err.txt").read_bytes()[:_REASON_MAX * 4].decode("utf-8", "replace").strip()[:_REASON_MAX]
        finally:
            import shutil
            shutil.rmtree(io_dir, ignore_errors=True)
        if proc.returncode == 0:
            return None
        if proc.returncode == 2:
            return f"Brain gate {name} refused this: {text or 'no reason given'}"
        return f"Brain gate {name} failed (exit {proc.returncode}){': ' + text if text else ''}"


def run_gates(workspace: Path, pin: dict[str, Any], input_data: dict[str, Any],
              session_id: Optional[str] = None) -> Optional[str]:
    """Run the pinned Brain's enforced gates for one tool call; the refusal reason, or
    None when every gate lets it through. The gates are those of the Brain version the
    session's turn reads (``brain_view``)."""
    if pin.get("broken"):
        return f"This Project Agent session cannot run its gates: {pin['broken']}"
    names = [g for g in pin.get("gates") or [] if isinstance(g, str)]
    if not names:
        return None
    try:
        d = brain_view(workspace, str(pin.get("brain")), session_id)
        digest, files = gates_snapshot(d)
    except (PinError, OSError) as exc:
        return f"The Brain's gates cannot be read: {exc}"
    if digest != pin.get("gates_digest"):
        return ("The Brain's gates were changed since this session started; "
                "the gates did not run and the call is refused")
    payload = json.dumps({"hook_event_name": "PreToolUse", "hookEventName": "PreToolUse",
                          "tool_name": input_data.get("tool_name"),
                          "tool_input": input_data.get("tool_input"),
                          "cwd": input_data.get("cwd")}).encode("utf-8")
    for name in names:
        body = files.get(f"{name}.py")
        if body is None:
            return f"Brain gate {name} is not in the Brain's 3-gates/"
        reason = _run_one(name, body, payload)
        if reason:
            return reason
    return None


REFUSALS_KEY = "brain_gate_refusals"
_GATE_REASON = re.compile(r"Brain gate ([A-Za-z0-9][A-Za-z0-9._-]{0,79}) (refused this|could not start|"
                          r"did not answer|failed)")


def refusal_label(reason: str) -> str:
    """What refused a call: the gate's name (it refused, exit 2), ``error:<name>`` (it
    could not start, timed out or failed), or ``integrity`` (the gates could not be
    read, were changed since the session started, or are missing)."""
    m = _GATE_REASON.match(reason or "")
    if not m:
        return "integrity"
    return m.group(1) if m.group(2) == "refused this" else f"error:{m.group(1)}"


def take_refusals(session_context: Optional[dict[str, Any]]) -> Optional[dict[str, int]]:
    """The refusals counted since the last call, and reset them; None when this is not
    a Project Agent session (no pin was ever read into the context). A refusal made
    after a session's last turn (a background agent's call) is counted into its next
    turn, or not recorded when there is none."""
    if not session_context or (PIN_KEY not in session_context and REFUSALS_KEY not in session_context):
        return None
    got = session_context.pop(REFUSALS_KEY, None)
    return dict(got) if isinstance(got, dict) else {}


def restore_refusals(session_context: Optional[dict[str, Any]], refusals: Optional[dict[str, int]]) -> None:
    """Put back counts a failed outcome write did not record (they go to the next one)."""
    if not session_context or not refusals:
        return
    now = session_context.setdefault(REFUSALS_KEY, {})
    for k, n in refusals.items():
        now[k] = now.get(k, 0) + n


def create_brain_gate_hook(session_context: dict[str, Any]):
    """PreToolUse hook (Bash, Write, Edit, MultiEdit, NotebookEdit): in a Project
    Agent session, run the Brain's enforced gates (``run_gates``); outside one, do
    nothing. The gates run off the event loop, one after another, each bounded by
    ``GATE_TIMEOUT_S``; the hook is registered without the chain's 5 s cut-off so a
    slow gate is refused by its own bound, never let through by a cancelled hook."""

    async def brain_gate(input_data: dict[str, Any], tool_use_id: Any, context: Any) -> dict[str, Any]:
        if input_data.get("tool_name") not in GATED_TOOLS:
            return {}
        pin = await current_pin(session_context)
        if not pin:
            return {}
        try:
            from core import executors
            from core.project_registry import get_swarmws
            reason = await executors.run_in("brain_gate", run_gates, get_swarmws(), pin, input_data,
                                            session_context.get("sdk_session_id"))
        except Exception as exc:  # noqa: BLE001 — a gate that cannot run refuses, never lets through
            reason = f"The Brain's gates could not run ({type(exc).__name__}); the call is refused"
        if not reason:
            return {}
        logger.warning("[BRAIN_GATE] %s refused for %s: %s", input_data.get("tool_name"),
                       pin.get("brain"), reason[:200])
        # counted for the turn's outcome record (SessionRouter._write_turn_outcome)
        refusals = session_context.setdefault(REFUSALS_KEY, {})
        label = refusal_label(reason)
        refusals[label] = refusals.get(label, 0) + 1
        return {"hookSpecificOutput": {"hookEventName": "PreToolUse",
                                       "permissionDecision": "deny",
                                       "permissionDecisionReason": reason}}

    return brain_gate
