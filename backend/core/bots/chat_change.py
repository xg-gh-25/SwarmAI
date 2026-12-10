"""A Bot setting change the agent proposes in chat and the person approves on one card.

Three settings are the person's (``routers/bots.py``: ``require_person``): a Brain's
visibility to Bots, a Bot's policy and the crux review source's ``own_changes``. An
unattended Bot reads untrusted content and writes in the person's name, so an agent never
widens a Bot's reach by itself. What it can do is name the exact change::

    "$SWARM_BACKEND_BIN" bots change [<bot-id>] [--brain <brain>=internal-ok|owner-only]...
        [--read-brain +<brain>|-<brain>]... [--policy-json '<policy>'] [--own-changes on|off]

and the person approves or denies it on the approval card in their current chat:

1. ``core.bot_change_gate`` (a Bash PreToolUse hook) reads the command, builds the change
   from the settings as they are now (``build_change``: every setting with its ``before``
   and ``after``), and shows ``card_text`` through the permission prompt every dangerous
   or off-machine action uses. A session nobody watches is denied at once. Only a
   decision whose ``decided_by`` is ``person`` records an approval (``record_approval``):
   in this process's memory, never in a file, for this session and the sha256 of the
   canonical change (``change_sha``). Nothing an agent writes, and nothing in a change, a
   Bot's input or a tool result, can make one.
2. The command itself (``main``) writes nothing: it sends its arguments to
   ``POST /api/bots/chat-change`` with the session's caller credential. The daemon builds
   the change again from the settings as they are then and takes the approval
   (``take_approval``): one of this session (the caller credential's, never the body's),
   for the same change, not used, decided less than ``APPROVAL_TTL_S`` ago, and whose
   ``before`` values are still the current ones. Anything else is refused with its
   reason (``ChangeRefused``) and changes nothing.
3. ``apply_change`` writes through the page's own writers (``store.set_brain_visibility``,
   ``store.set_policy``, ``settings.set_crux_source``), so the record hashes are noted as
   a page save notes them, and the decider is the person's. All of it or none of it:
   everything is checked first; the crux option (the one part that reads the network) is
   applied first; the local writes follow under ``record_hashes.WRITE_LOCK``, checked
   again there, and when they are refused or fail what was written is put back.

A change lists only real changes: a value already set is refused by the gate
(``build_change``), so the approved list and the applied list are the same entries.

Public: ``parse_args``, ``Spec``, ``build_change``, ``change_sha``, ``card_text``,
``describe``, ``record_approval``, ``take_approval``, ``apply_change``, ``log_apply``,
``ChangeError``, ``ChangeRefused``, ``APPROVAL_TTL_S``, ``main``, ``USAGE``.
"""
from __future__ import annotations

import hashlib
import json
import logging
import sys
import threading
import time
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, Optional

logger = logging.getLogger(__name__)

#: how long after the person's approval the command may apply it (it runs right after)
APPROVAL_TTL_S = 120.0
#: how long a decided approval is kept to say why a late or repeated apply is refused
_KEEP_S = 600.0
#: bounds on what one command may carry
MAX_ARGS = 64
MAX_POLICY_CHARS = 20_000

BRAIN = "brain_visibility"
POLICY = "policy"
OWN_CHANGES = "crux.own_changes"

USAGE = (
    "usage: SwarmAI-Agent bots change [<bot-id>] [--brain <brain>=internal-ok|owner-only]...\n"
    "         [--read-brain +<brain>|-<brain>]... [--policy-json '<policy JSON>']\n"
    "         [--own-changes on|off]\n"
    "  Names an exact Bot setting change. The person approves or denies it on the approval\n"
    "  card in this chat; nothing changes without that approval. A policy change needs the\n"
    "  Bot id; Brain visibility and own_changes apply to every Bot.\n"
)


class ChangeError(ValueError):
    """The command names no valid change; nothing was asked or written. ``code`` is the
    machine word, the message says it to the person."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


class ChangeRefused(Exception):
    """The daemon would not apply the change: ``code``, the HTTP ``status`` and the reason
    in words; ``applied`` lists what was applied before the refusal (only ever the crux
    option, when a local setting changed in the seconds after it)."""

    def __init__(self, code: str, message: str, status: int = 409,
                 applied: Optional[list] = None) -> None:
        super().__init__(message)
        self.code = code
        self.status = status
        self.applied = list(applied or [])


# ── the command's arguments ──────────────────────────────────────────────────────────

@dataclass(frozen=True)
class Spec:
    """What the command asks for, before it is compared with the settings."""

    bot: Optional[str] = None
    brains: tuple = ()          # ((brain, visibility), ...) in the order given
    read_add: tuple = ()
    read_remove: tuple = ()
    policy: Optional[dict] = None
    own_changes: Optional[bool] = None


def _value(argv: list[str], i: int, name: str) -> tuple[str, int]:
    """The value of option *name* at ``argv[i]`` (``--x v`` or ``--x=v``), and the next
    index."""
    token = argv[i]
    if token.startswith(name + "="):
        return token[len(name) + 1:], i + 1
    if i + 1 >= len(argv):
        raise ChangeError("usage", f"{name} needs a value")
    return argv[i + 1], i + 2


def parse_args(argv: Any) -> Spec:
    """The change *argv* (the words after ``bots change``) names. One parser for the
    gate and the daemon, so both read the same change. Raises ChangeError."""
    if not isinstance(argv, (list, tuple)) or not all(isinstance(a, str) for a in argv):
        raise ChangeError("usage", "the arguments are a list of words")
    argv = list(argv)
    if len(argv) > MAX_ARGS:
        raise ChangeError("usage", f"at most {MAX_ARGS} arguments")
    bot: Optional[str] = None
    brains: list[tuple[str, str]] = []
    add: list[str] = []
    remove: list[str] = []
    policy: Optional[dict] = None
    policy_seen = False
    own: Optional[bool] = None
    i = 0
    while i < len(argv):
        token = argv[i]
        if token == "--brain" or token.startswith("--brain="):
            value, i = _value(argv, i, "--brain")
            name, sep, vis = value.partition("=")
            if not sep or not name or not vis:
                raise ChangeError("usage", "--brain takes <brain>=internal-ok or <brain>=owner-only")
            if any(b == name for b, _ in brains):
                raise ChangeError("usage", f"Brain {json.dumps(name)} is named twice")
            brains.append((name, vis))
        elif token == "--read-brain" or token.startswith("--read-brain="):
            value, i = _value(argv, i, "--read-brain")
            sign, name = value[:1], value[1:]
            if sign not in ("+", "-") or not name:
                raise ChangeError("usage", "--read-brain takes +<brain> (add) or -<brain> (remove)")
            if name in add or name in remove:
                raise ChangeError("usage", f"Brain {json.dumps(name)} is named twice in --read-brain")
            (add if sign == "+" else remove).append(name)
        elif token == "--policy-json" or token.startswith("--policy-json="):
            value, i = _value(argv, i, "--policy-json")
            if policy_seen:
                raise ChangeError("usage", "--policy-json is given twice")
            policy_seen = True
            if len(value) > MAX_POLICY_CHARS:
                raise ChangeError("usage", f"the policy is longer than {MAX_POLICY_CHARS} characters")
            try:
                policy = json.loads(value)
            except ValueError as exc:
                raise ChangeError("invalid_policy", f"--policy-json is not JSON ({exc})") from None
            if not isinstance(policy, dict):
                raise ChangeError("invalid_policy", "--policy-json is a JSON object")
        elif token == "--own-changes" or token.startswith("--own-changes="):
            value, i = _value(argv, i, "--own-changes")
            if own is not None:
                raise ChangeError("usage", "--own-changes is given twice")
            if value not in ("on", "off"):
                raise ChangeError("usage", "--own-changes takes on or off")
            own = value == "on"
        elif token.startswith("-"):
            raise ChangeError("usage", f"unknown option {json.dumps(token)}")
        else:
            if bot is not None:
                raise ChangeError("usage", "name one Bot")
            bot = token
            i += 1
    if policy_seen and (add or remove):
        raise ChangeError("usage", "give either --policy-json or --read-brain, not both")
    if not (brains or add or remove or policy_seen or own is not None):
        raise ChangeError("usage", "name at least one change")
    return Spec(bot=bot, brains=tuple(brains), read_add=tuple(add), read_remove=tuple(remove),
                policy=policy, own_changes=own)


# ── the change, as it is now ─────────────────────────────────────────────────────────

def _check_brain(workspace: Path, brain: str) -> None:
    from core.project_agent_session import brain_dir
    try:
        brain_dir(Path(workspace), brain)
    except ValueError:
        raise ChangeError("not_found", f"there is no Brain {json.dumps(brain)}") from None


def _check_bot(workspace: Path, bot: str) -> None:
    from core.bots.definition import list_bots, valid_bot_id
    if not valid_bot_id(bot) or bot not in list_bots(Path(workspace)):
        raise ChangeError("not_found", f"there is no Bot {json.dumps(bot)}")


def _class_keys(classes) -> set:
    return {json.dumps(c, sort_keys=True) for c in classes}


def _policy_after(workspace: Path, spec: Spec, current) -> dict:
    """The policy the Bot would have, as ``policy_to_dict`` writes it."""
    from core.bots.policy import PolicyError, parse_policy, policy_to_dict
    if spec.policy is not None:
        try:
            parsed = parse_policy(spec.policy)
        except PolicyError as exc:
            raise ChangeError("invalid_policy", f"the policy is not valid: {exc}") from None
        stored = current.auto_classes if current is not None else ()
        if _class_keys(parsed.auto_classes) - _class_keys(stored):
            raise ChangeError("invalid_policy", "auto_classes change only by approving a proposal or "
                                                "demoting a class on the Bots page")
        return policy_to_dict(replace(parsed, auto_classes=tuple(stored)))
    if current is None:
        raise ChangeError("no_policy", f"Bot {json.dumps(spec.bot)} has no policy yet: give the "
                                       "whole policy with --policy-json")
    data = policy_to_dict(current)
    brains = current.brains
    if brains == "all":
        if spec.read_remove:
            raise ChangeError("usage", "the policy reads all Brains: give the whole policy with "
                                       "--policy-json to read fewer")
        raise ChangeError("no_change", "the policy already reads all Brains")
    names = list(brains)
    for name in spec.read_add:
        _check_brain(workspace, name)
        if name in names:
            raise ChangeError("no_change", f"the policy already reads Brain {json.dumps(name)}: "
                                           "leave it out")
        names.append(name)
    for name in spec.read_remove:
        if name not in names:
            raise ChangeError("no_change", f"the policy does not read Brain {json.dumps(name)}: "
                                           "leave it out")
        names.remove(name)
    data["read"] = {**data.get("read", {}), "brains": names}
    try:
        return policy_to_dict(parse_policy(data))
    except PolicyError as exc:
        raise ChangeError("invalid_policy", f"the policy is not valid: {exc}") from None


def build_change(workspace: Path, spec: Spec, *, allow_noop: bool = False) -> dict:
    """The change *spec* names, compared with the settings as they are now: ``{"bot",
    "changes": [...]}``, each change with its ``before`` and ``after``, in a fixed order
    (Brain visibility by Brain, the policy, the crux option). Reads only. A value that is
    already set is refused (ChangeError ``no_change``), unless *allow_noop* (the daemon
    rebuilding an approved change, where an entry whose value moved is the ``stale``
    refusal ``take_approval`` gives). Blocking (it reads the store)."""
    from core.bots import store
    from core.bots.policy import policy_to_dict
    from core.bots.review_sources import crux
    if spec.bot is not None:
        _check_bot(workspace, spec.bot)
    changes: list[dict] = []
    for brain, vis in sorted(spec.brains):
        if vis not in store.VISIBILITIES:
            raise ChangeError("usage", f"a Brain's visibility is {' or '.join(store.VISIBILITIES)}")
        _check_brain(workspace, brain)
        before = store.brain_visibility(brain)
        if before == vis and not allow_noop:
            raise ChangeError("no_change", f"Brain {json.dumps(brain)} is already {vis}: leave it out")
        changes.append({"setting": BRAIN, "brain": brain, "before": before, "after": vis})
    if spec.policy is not None or spec.read_add or spec.read_remove:
        if spec.bot is None:
            raise ChangeError("usage", "a policy change names the Bot: bots change <bot-id> ...")
        current = store.get_policy(spec.bot)
        before = policy_to_dict(current) if current is not None else None
        try:
            after = _policy_after(workspace, spec, current)
        except ChangeError as exc:
            if not (allow_noop and exc.code == "no_change"):
                raise
            after = before
        if after == before and not allow_noop:
            raise ChangeError("no_change", "the policy is already this one: leave it out")
        changes.append({"setting": POLICY, "bot": spec.bot, "before": before, "after": after})
    if spec.own_changes is not None:
        options = crux.load_options()
        if not (options.get("alias") and options.get("host")):
            raise ChangeError("not_set_up", "the code-review source crux is not set up: the person "
                                            "sets its alias and host on the Bots page (Sources) first")
        before = options.get("own_changes") is True
        if before == spec.own_changes and not allow_noop:
            raise ChangeError("no_change", "own_changes is already "
                              + ("on" if before else "off") + ": leave it out")
        changes.append({"setting": OWN_CHANGES, "before": before, "after": spec.own_changes})
    return {"bot": spec.bot, "changes": changes}


def _canonical(value: Any) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def change_sha(change: dict) -> str:
    """The sha256 of the canonical change: the Bot, every setting, its before and after."""
    return hashlib.sha256(_canonical(change)).hexdigest()


def _spec_key(spec: Spec) -> str:
    """What the command asked for (its parsed words): which approval an apply is about.
    The change it makes (every before and after) must then be the approved one exactly."""
    from dataclasses import asdict
    return hashlib.sha256(_canonical(asdict(spec))).hexdigest()


# ── words ────────────────────────────────────────────────────────────────────────────

def _q(value: Any) -> str:
    """A value as the card shows it: JSON with every non-ASCII and invisible character
    escaped, so no value can start a line of its own or look like another."""
    if value is None:
        return "(none)"
    return json.dumps(value, ensure_ascii=True, sort_keys=True)


def _leaves(value: Any, prefix: str = "") -> dict[str, Any]:
    if isinstance(value, dict):
        out: dict[str, Any] = {}
        for key in sorted(value):
            out.update(_leaves(value[key], f"{prefix}.{key}" if prefix else str(key)))
        return out
    return {prefix: value}


def _on(flag: Any) -> str:
    return "on" if flag else "off"


def describe(change: dict) -> list[str]:
    """One line per setting: what changes, before → after (a policy: each changed key)."""
    lines: list[str] = []
    for c in change.get("changes", []):
        if c["setting"] == BRAIN:
            lines.append(f"Brain {_q(c['brain'])}, visibility to Bots: {c['before']} → {c['after']}")
        elif c["setting"] == POLICY:
            head = f"Bot {_q(c['bot'])}, policy"
            if c["before"] is None:
                lines.append(f"{head}: (none) → {_q(c['after'])}")
                continue
            before, after = _leaves(c["before"]), _leaves(c["after"])
            for key in sorted(set(before) | set(after)):
                if before.get(key) != after.get(key):
                    lines.append(f"{head} {key}: {_q(before.get(key))} → {_q(after.get(key))}")
        elif c["setting"] == OWN_CHANGES:
            lines.append("Code-review source crux, also review your own changes (own_changes): "
                         f"{_on(c['before'])} → {_on(c['after'])}")
    return lines


def card_text(change: dict) -> str:
    """What the approval card says: every change, one line each, and what the answer does."""
    lines = ["Change Bot settings (your decision, as on the Bots page):"]
    lines += [f"• {line}" for line in describe(change)]
    lines.append(f"Approve applies exactly these changes; Deny applies none. "
                 f"(change {change_sha(change)[:12]})")
    return "\n".join(lines)


# ── the approvals ────────────────────────────────────────────────────────────────────

@dataclass
class _Approval:
    session: str
    sha: str
    intent: str
    change: dict
    at: float
    used: bool = field(default=False)


_LOCK = threading.Lock()
_APPROVALS: list[_Approval] = []


def _clock() -> float:
    return time.monotonic()


def _prune(now: float) -> None:
    _APPROVALS[:] = [a for a in _APPROVALS if now - a.at <= _KEEP_S]


def record_approval(session_id: str, spec: Spec, change: dict, by: str) -> str:
    """The person approved *change* (what *spec* made of the settings) on the card in
    session *session_id*: kept in memory for ``APPROVAL_TTL_S`` and one use. *by* must be
    ``person`` (the gate passes the permission decision's ``decided_by``); anything else is
    a ValueError, never an approval. Returns the change's sha."""
    if by != "person":
        raise ValueError(f"a Bot setting change is approved only by the person, not {by!r}")
    if not session_id or not isinstance(spec, Spec) or not isinstance(change, dict) \
            or not change.get("changes"):
        raise ValueError("an approval names a session and a change")
    sha = change_sha(change)
    with _LOCK:
        now = _clock()
        _prune(now)
        _APPROVALS.append(_Approval(str(session_id), sha, _spec_key(spec),
                                    json.loads(_canonical(change)), now))
    return sha


def _label(c: dict) -> str:
    if c["setting"] == BRAIN:
        return f"Brain {_q(c['brain'])} visibility"
    if c["setting"] == POLICY:
        return f"Bot {_q(c['bot'])} policy"
    return "crux own_changes"


def _shown(c: dict, value: Any) -> str:
    if c["setting"] == POLICY:
        return _q(value)
    if c["setting"] == OWN_CHANGES:
        return _on(value)
    return str(value)


def _stale_words(pairs: list) -> str:
    """``(change, its current value)`` pairs, the moved ones in words."""
    moved = [f"{_label(c)} is now {_shown(c, now)}, the card showed {_shown(c, c['before'])}"
             for c, now in pairs if now != c["before"]]
    return "; ".join(moved) or "a setting changed"


def take_approval(session_id: str, spec: Spec, change_now: dict) -> dict:
    """The approval of *spec* in this session, taken for its one use: unused, decided less
    than ``APPROVAL_TTL_S`` ago, and the change *spec* makes now (*change_now*: every
    before and after) exactly the approved one. Raises ChangeRefused with the reason
    otherwise; nothing is used then, except an approval whose change no longer holds (it
    can never apply again)."""
    intent = _spec_key(spec)
    sha = change_sha(change_now)
    with _LOCK:
        now = _clock()
        _prune(now)
        mine = [a for a in _APPROVALS if a.session == str(session_id)]
        same = [a for a in mine if a.intent == intent]
        if not same:
            if any(a.intent == intent for a in _APPROVALS):
                raise ChangeRefused("other_session", "this change was approved in another chat "
                                    "session; the person approves it in this one")
            if mine:
                raise ChangeRefused("different_change", "the person approved a different change; "
                                    "this one needs its own approval")
            raise ChangeRefused("no_approval", "the person has not approved this change: run it as "
                                "one command, \"$SWARM_BACKEND_BIN\" bots change ..., which shows "
                                "them the approval card")
        fresh = [a for a in same if not a.used]
        if not fresh:
            raise ChangeRefused("used", "this approval was already used; the person approves the "
                                "change again")
        approval = fresh[-1]
        if now - approval.at > APPROVAL_TTL_S:
            raise ChangeRefused("expired", f"the approval is older than {int(APPROVAL_TTL_S)} s; "
                                "the person approves the change again")
        if approval.sha != sha:
            approval.used = True
            raise ChangeRefused("stale", "changed since the card was shown: "
                                + _stale_words([(old, new.get("before")) for old, new in
                                                zip(approval.change["changes"], change_now["changes"])])
                                + "; nothing was applied")
        approval.used = True
        return approval.change


def _clear() -> None:
    """Tests: forget every approval."""
    with _LOCK:
        _APPROVALS.clear()


# ── applying ─────────────────────────────────────────────────────────────────────────

def _current_before(c: dict) -> Any:
    from core.bots import store
    from core.bots.policy import policy_to_dict
    if c["setting"] == BRAIN:
        return store.brain_visibility(c["brain"])
    if c["setting"] == POLICY:
        current = store.get_policy(c["bot"])
        return policy_to_dict(current) if current is not None else None
    from core.bots.review_sources import crux
    return crux.load_options().get("own_changes") is True


def _check_now(workspace: Path, changes: list[dict]) -> None:
    """Every Brain the change names still exists and every before is still the current
    value; raises ChangeRefused (``not_found`` / ``stale``) otherwise. Blocking."""
    for c in changes:
        if c["setting"] == BRAIN:
            try:
                _check_brain(workspace, c["brain"])
            except ChangeError as exc:
                raise ChangeRefused("not_found", str(exc), 422) from None
    pairs = [(c, _current_before(c)) for c in changes]
    if any(now != c["before"] for c, now in pairs):
        raise ChangeRefused("stale", "changed since the card was shown: " + _stale_words(pairs))


def _write_local(workspace: Path, c: dict, value: Any) -> None:
    from core.bots import store
    if c["setting"] == POLICY:
        store.set_policy(c["bot"], value)
    else:
        store.set_brain_visibility(Path(workspace), c["brain"], value)


def _apply_local(workspace: Path, local: list[dict]) -> list[dict]:
    """Visibility and policy, under the record lock, checked again there; all of them or
    none (a write that fails puts back the ones written before it). Blocking."""
    from core.bots import record_hashes
    written: list[dict] = []
    # the policy first: it is the one that can still be refused (PolicyError)
    order = [c for c in local if c["setting"] == POLICY] + [c for c in local if c["setting"] == BRAIN]
    with record_hashes.WRITE_LOCK:
        _check_now(workspace, local)
        try:
            for c in order:
                _write_local(workspace, c, c["after"])
                written.append(c)
        except Exception:  # noqa: BLE001 — a write that failed: undo, then say it in fixed words
            logger.exception("bots: a chat change could not be written; putting back %d", len(written))
            for c in reversed(written):
                if c["before"] is None:
                    continue    # a Bot with no policy before: a policy cannot be taken away
                try:
                    _write_local(workspace, c, c["before"])
                except Exception:  # noqa: BLE001
                    logger.exception("bots: a chat change could not be put back")
                    raise ChangeRefused("not_saved", "a Bot setting could not be written and the "
                                        "ones written before it could not all be put back; look at "
                                        "the Bots page", 500, applied=written) from None
            kept = [c for c in written if c["before"] is None]
            raise ChangeRefused("not_saved", "a Bot setting could not be written (the log has the "
                                "detail)", 500, applied=kept) from None
    return written


async def apply_change(workspace: Path, change: dict) -> list[dict]:
    """Apply an approved *change* (``take_approval``'s) through the page's writers, all of
    it or none of it; returns the entries applied. Everything is checked first. The crux
    option is written first (its queue read is the part that can fail: 422, nothing
    applied), then the local settings under the record lock; when those are refused
    there (a value moved during the crux read), the crux option is put back. Raises
    ChangeRefused, whose ``applied`` says what stayed applied."""
    from core import executors
    from core.bots import settings
    from core.bots.review_sources import crux
    changes = list(change.get("changes") or [])
    local = [c for c in changes if c["setting"] in (BRAIN, POLICY)]
    own = next((c for c in changes if c["setting"] == OWN_CHANGES), None)
    try:
        await executors.run_in("nav", _check_now, Path(workspace), changes)
    except ChangeRefused as exc:
        raise ChangeRefused(exc.code, f"{exc}; nothing was applied", exc.status) from None
    applied: list[dict] = []
    options: dict = {}
    if own is not None:
        options = await executors.run_in("nav", crux.load_options)
        try:
            await settings.set_crux_source(options.get("alias") or "", options.get("host") or "",
                                           bool(own["after"]))
        except Exception as exc:  # noqa: BLE001 — any failure is a refusal said in words
            logger.info("bots: a chat change's crux option was not saved (%s: %s)",
                        type(exc).__name__, exc)
            raise ChangeRefused("not_saved", "own_changes was not saved: "
                                + settings.crux_refusal(exc) + "; nothing was applied", 422) from None
        applied.append(own)
    if not local:
        return applied
    try:
        applied += await executors.run_in("nav", _apply_local, Path(workspace), local)
    except ChangeRefused as exc:
        if own is None:
            suffix = "" if exc.applied else "; nothing was applied"
            raise ChangeRefused(exc.code, f"{exc}{suffix}", exc.status, applied=exc.applied) from None
        try:
            await settings.set_crux_source(options.get("alias") or "", options.get("host") or "",
                                           bool(own["before"]))
        except Exception as back:  # noqa: BLE001
            logger.warning("bots: own_changes could not be put back (%s)", type(back).__name__)
            raise ChangeRefused(exc.code, f"{exc}; own_changes was applied and could not be put "
                                f"back ({settings.crux_refusal(back)})", exc.status,
                                applied=[own, *exc.applied]) from None
        suffix = "" if exc.applied else "; nothing was applied (own_changes was put back)"
        raise ChangeRefused(exc.code, f"{exc}{suffix}", exc.status, applied=exc.applied) from None
    return applied


def log_apply(session_id: str, argv: Any, decision: str, reason: str,
              sha: Optional[str] = None) -> None:
    """One gate_decisions.jsonl row for an apply (``applied`` / ``refused``)."""
    from core import gate_decision_log
    gate_decision_log.record_decision_soon(
        "bot_change_apply", decision,
        {"tool_name": "bots change", "session_id": session_id,
         "tool_input": {"argv": argv if isinstance(argv, list) else []}},
        reason,
        {"source": "gate", "decided_by": "person" if decision == "applied" else "gate",
         "prompted": False, "change_sha": sha})


# ── the command ──────────────────────────────────────────────────────────────────────

#: under an agent's 120 s tool call; a crux queue read is the slow part
TIMEOUT_S = 100


def _post(argv: list[str]) -> int:
    import urllib.error
    import urllib.request
    from core.caller_identity import client_headers
    from core.daemon_api import _NoRedirect, _detail, resolve_port
    port = resolve_port()
    headers = {**client_headers(), "Content-Type": "application/json"}
    req = urllib.request.Request(f"http://127.0.0.1:{port}/api/bots/chat-change",
                                 data=json.dumps({"argv": argv}).encode("utf-8"),
                                 method="POST", headers=headers)
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect())
    try:
        with opener.open(req, timeout=TIMEOUT_S) as resp:
            raw = resp.read()
    except urllib.error.HTTPError as exc:
        try:
            raw = exc.read() or b""
        except OSError:
            raw = b""
        sys.stderr.write(f"bots change: not applied (HTTP {exc.code}): "
                         f"{_detail(raw, str(exc.reason))}\n")
        try:
            done = (json.loads(raw).get("detail") or {}).get("applied") or []
        except (ValueError, AttributeError):
            done = []
        for line in describe({"changes": done}):
            sys.stderr.write(f"  already applied: {line}\n")
        return 1
    except (urllib.error.URLError, OSError) as exc:
        reason = getattr(exc, "reason", exc)
        if isinstance(exc, TimeoutError) or isinstance(reason, TimeoutError):
            sys.stderr.write(f"bots change: the daemon did not answer within {TIMEOUT_S} s; it may "
                             "still apply the change. Read the Bots page before asking the "
                             "person to approve it again\n")
        else:
            sys.stderr.write(f"bots change: cannot reach the daemon on 127.0.0.1:{port} ({reason})\n")
        return 2
    try:
        answer = json.loads(raw)
    except ValueError:
        answer = {}
    sys.stdout.write("Applied, as the person's decision:\n")
    for line in describe({"changes": answer.get("applied") or []}):
        sys.stdout.write(f"  {line}\n")
    return 0


def main(argv: "list[str]") -> int:
    """``bots change ...``: see the module docstring. Exit 0 applied, 1 refused (the reason
    on stderr), 2 the daemon cannot be reached, 64 a usage error."""
    argv = list(argv)
    if not argv or argv[0] in ("-h", "--help", "help"):
        sys.stdout.write(USAGE)
        return 0 if argv else 64
    if argv[0] != "change":
        sys.stderr.write(f"bots: unknown command {argv[0]!r}\n{USAGE}")
        return 64
    rest = argv[1:]
    if rest and rest[0] in ("-h", "--help"):
        sys.stdout.write(USAGE)
        return 0
    try:
        parse_args(rest)
    except ChangeError as exc:
        sys.stderr.write(f"bots change: {exc}\n{USAGE}")
        return 64
    return _post(rest)
