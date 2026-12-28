"""``swarm_computer``: the in-process MCP server that lets a session look at and operate
the person's Mac apps, every action through the four checks of ``guards``.

Tools (all name the target app explicitly; declared in ``core.mcp_declarations``):

- ``observe(app)`` — the app's window: a screenshot and a numbered table of its
  accessibility elements, kept for the checks of the next actions (read);
- ``act(app, element, action[, value])`` — ``press`` / ``focus`` / ``set_value`` on an
  element of that table, by accessibility where possible (write_local);
- ``type(app, element, text)`` — writes text into an element: its accessibility value
  when it takes one, else keystrokes after focusing it (write_local);
- ``press(app, keys)`` — key chords that move the focus or edit (write_local);
- ``act_confirmed(app, element, action, why)`` — the only way to press or focus an
  element that sends, deletes, pays or signs in; declared ``external``, so
  ``external_approval_gate`` asks the person first, on a card naming the app, the element
  as the last observe recorded it, and ``why`` (``confirmation``); the call then runs only
  on that same element (external);
- ``stop()`` — ends the task's foreground lease: the person's app comes back to the front
  (write_local).

``ComputerUse`` holds the state: the machine's one foreground lease (``guards.
LeaseKeeper``), each session's last observe per app, the elements the person approved,
and each session's stop. It runs backend calls on the ``subprocess`` pool, each tagged
with its session, and returns "stopped" as soon as the person stops (``user_stop``,
``POST /api/computer/stop``): that session's running program is ended and no later step
of a multi-step action is taken. The lease also ends at the end of the session's turn
(``on_turn_end``), on any backend error, when the target is no longer in front, and at the
hang limits; after the person's stop a session's input tools stay refused until the
person writes their next message (``on_person_message``).

Registered by ``prompt_builder`` next to ``swarm_ui`` only on the person's macOS desktop
(``core.computer_use.offered``).
"""
from __future__ import annotations

import asyncio
import base64
import logging
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Awaitable, Callable, Optional

from . import guards
from .backends import BackendError, with_token

logger = logging.getLogger(__name__)

SERVER_NAME = "swarm_computer"
OBSERVE = "observe"
ACT = "act"
TYPE = "type"
PRESS = "press"
ACT_CONFIRMED = "act_confirmed"
STOP = "stop"
TOOL_NAMES = (OBSERVE, ACT, TYPE, PRESS, ACT_CONFIRMED, STOP)
ACTIONS = ("press", "focus", "set_value")
#: what act_confirmed does: the elements that send, delete, pay or sign in are pressed
CONFIRMED_ACTIONS = ("press", "focus")
SCREENSHOT_MAX_BYTES = 3 << 20
#: how much of an element's name a refusal or the approval card quotes
NAME_SHOWN = 200
#: how long a stopped call may take to wind down (its program was ended)
STOP_SETTLE_S = 10.0
_VALUE_REFUSED = ("Refused: [{ref}] is not a multi-line text area, and the value holds a line "
                  "break or another control character, which some apps read as Return. Write "
                  "it without them.")
STOPPED = "Stopped: the person stopped computer use. Do not try again; say where you stopped."
STOPPED_BEFORE = ("Refused: the person stopped computer use in this conversation. Do not "
                  "try again until they ask; say where you stopped.")


def _text(text: str, *, error: bool = False) -> dict:
    out: dict = {"content": [{"type": "text", "text": text}]}
    if error:
        out["is_error"] = True
    return out


def _shown(name: str) -> str:
    """An element's name as a refusal or the approval card quotes it. The app chose it, so it
    may not add lines of its own to the card or hide its length."""
    line = "".join(c for c in " ".join(name.split()) if unicodedata.category(c) not in ("Cc", "Cf", "Cs"))
    if len(line) > NAME_SHOWN:
        line = f"{line[:NAME_SHOWN]}… ({len(line)} characters)"
    return line or "(no name)"


def _unread(el: guards.Element) -> str:
    """That SwarmAI cannot read one of *el*'s names, "" when it reads them all."""
    name = guards.unread_name(el)
    return "" if name is None else (f"SwarmAI cannot read the name '{_shown(name)}' (it knows no "
                                    "words in that writing system)")


def _may_send(el: guards.Element) -> str:
    """Why ``act`` and ``type`` refuse *el* (guard 4)."""
    unread = _unread(el)
    return (f"Refused: [{el.ref}] {el.role} '{_shown(el.name)}' may send, delete, pay or sign in"
            + (f": {unread}" if unread else ""))


@dataclass
class _SessionState:
    observations: dict[str, guards.Observation] = field(default_factory=dict)
    names: dict[str, str] = field(default_factory=dict)    # app as the agent named it -> bundle id
    #: tool_use_id -> the element its approval card named and whether the person approved it:
    #: {"key": (bundle id, element id, snapshot, names), "approved": bool}
    approved: dict[str, dict] = field(default_factory=dict)
    stopped: bool = False
    stop_event: Optional[asyncio.Event] = None

    def event(self) -> asyncio.Event:
        if self.stop_event is None:
            self.stop_event = asyncio.Event()
        return self.stop_event


Run = Callable[..., Awaitable[Any]]


class ComputerUse:
    """The tool layer (see module doc). *backend* is the execution backend, *publish*
    ``(session_id, event) -> None``, *run* how a blocking backend call is awaited (the
    ``subprocess`` pool by default)."""

    def __init__(self, backend: Any, publish: guards.Publish, *, run: Optional[Run] = None,
                 idle_s: float = 120.0, max_s: float = 1800.0,
                 was_stopped: Callable[[str], bool] = lambda _sid: False) -> None:
        self.backend = backend
        self._publish_raw = publish
        self._loop: Optional[asyncio.AbstractEventLoop] = None
        self.keeper = guards.LeaseKeeper(backend, self._publish, idle_s=idle_s, max_s=max_s)
        self._run = run or _subprocess_pool
        self._sessions: dict[str, _SessionState] = {}
        #: whether the person's Stop of a session still holds from before (a restart)
        self._was_stopped = was_stopped
        self._lock: Optional[asyncio.Lock] = None
        self._watchdog: Optional[asyncio.Task] = None

    # -- state --------------------------------------------------------------------

    def _state(self, session_id: str) -> _SessionState:
        st = self._sessions.get(session_id)
        if st is None:
            st = self._sessions[session_id] = _SessionState(stopped=self._was_stopped(session_id))
        return st

    def _mutex(self) -> asyncio.Lock:
        if self._lock is None:
            self._lock = asyncio.Lock()
            self._loop = asyncio.get_running_loop()
        return self._lock

    def _publish(self, session_id: str, event: dict) -> None:
        """Publish on the event loop: the lease's events are emitted from the thread a
        backend call runs on, and the event hub belongs to the loop."""
        try:
            asyncio.get_running_loop()
            on_loop = True
        except RuntimeError:
            on_loop = False
        if on_loop or self._loop is None or self._loop.is_closed():
            self._publish_raw(session_id, event)
        else:
            self._loop.call_soon_threadsafe(self._publish_raw, session_id, event)

    def lease_holder(self) -> Optional[guards.Lease]:
        return self.keeper.lease

    def last_observation(self, session_id: str, bundle_id: str) -> Optional[guards.Observation]:
        st = self._sessions.get(session_id)
        return st.observations.get(bundle_id) if st else None

    # -- backend calls ------------------------------------------------------------

    async def _call(self, session_id: str, fn: Callable, *args: Any) -> Any:
        """*fn(*args)* off the loop, as *session_id*'s call. Returns ``STOPPED`` when the
        person stops the session first: that session's running program is ended and the
        call is let wind down (bounded) before returning, so nothing it does lands after
        the stop has given the foreground back."""
        stop = self._state(session_id).event()
        op = asyncio.ensure_future(self._run(with_token, session_id, fn, *args))
        waiter = asyncio.ensure_future(stop.wait())
        try:
            done, _ = await asyncio.wait({op, waiter}, return_when=asyncio.FIRST_COMPLETED)
        finally:
            waiter.cancel()
        if op in done:
            return op.result()
        try:
            self.backend.cancel(session_id)
        except Exception:  # noqa: BLE001
            logger.warning("computer_use: the running program could not be ended", exc_info=True)
        await asyncio.wait({op}, timeout=STOP_SETTLE_S)
        op.add_done_callback(lambda f: f.exception() if not f.cancelled() else None)
        return STOPPED

    async def _resolve(self, session_id: str, app: Any) -> tuple[Optional[str], Optional[str]]:
        """(bundle id, refusal): the app's bundle id, or why it is not operated (guard 1)."""
        name = str(app or "").strip()
        if not name:
            return None, "Refused: name the target app (`app`)."
        self._mutex()   # binds the loop the lease events are published on
        try:
            bid = await self._call(session_id, self.backend.resolve, name)
        except BackendError as exc:
            return None, f"Refused: {exc}"
        if bid is STOPPED:
            return None, STOPPED
        refusal = guards.target_refusal(name, bid)
        if refusal:
            return None, refusal
        self._state(session_id).names[name.lower()] = bid
        return bid, None

    # -- the watchdog -------------------------------------------------------------

    def _arm_watchdog(self) -> None:
        if self._watchdog is not None and not self._watchdog.done():
            return
        self._watchdog = asyncio.ensure_future(self._watch())

    async def _watch(self) -> None:
        while self.keeper.lease is not None:
            due = self.keeper.due()
            if due is None:
                return
            wait = due - self.keeper.clock()
            if wait > 0:
                await asyncio.sleep(min(wait, 5.0))
                continue
            async with self._mutex():
                due = self.keeper.due()
                if due is not None and due <= self.keeper.clock():
                    await self._end("timeout")

    async def _end(self, reason: str, session_id: Optional[str] = None) -> Optional[guards.Lease]:
        """End the lease (the caller holds the mutex): the backend calls run off the loop."""
        lease = self.keeper.lease
        if lease is None or (session_id is not None and lease.session_id != session_id):
            return None
        try:
            return await self._run(self.keeper.end, reason)
        except Exception:  # noqa: BLE001 — keeper.end never raises; the pool might
            logger.warning("computer_use: ending the lease failed", exc_info=True)
            return self.keeper.end(reason)

    # -- the write path -----------------------------------------------------------

    async def _input(self, session_id: str, app: str, bundle_id: str,
                     op: Callable[[], Any]) -> Optional[str]:
        """Borrow the foreground (guard 2), check the target is in front (guard 3), then
        run *op* (a blocking backend call). Returns an error text, or None when done.
        The caller holds the mutex."""
        other = self.keeper.held_by_other(session_id)
        if other is not None:
            return (f"Refused: another conversation is operating {other.app} right now; the "
                    "screen has one foreground. Try again when it is done.")
        st = self._state(session_id)
        try:
            result = await self._call(session_id, self.keeper.start, session_id, app, bundle_id,
                                      lambda: st.stopped)
        except guards.StoppedError:
            return STOPPED
        except Exception as exc:  # noqa: BLE001 — the lease ends on any error
            await self._end("error", session_id)
            return f"Failed: {app} could not be brought to the front ({exc}). The foreground was given back."
        if result is STOPPED:
            return STOPPED
        self._arm_watchdog()
        refusal = await self._call(session_id, guards.frontmost_refusal, self.backend, bundle_id, app)
        if refusal is STOPPED:
            return STOPPED
        if refusal:
            await self._end("frontmost", session_id)
            return refusal
        try:
            done = await self._call(session_id, op)
        except guards.StoppedError:
            return STOPPED
        except BackendError as exc:
            await self._end("error", session_id)
            return f"Failed: {exc}. The foreground was given back; observe again before retrying."
        except Exception as exc:  # noqa: BLE001 — anything else is an error too
            logger.warning("computer_use: action failed", exc_info=True)
            await self._end("error", session_id)
            return f"Failed: {type(exc).__name__}. The foreground was given back."
        if done is STOPPED:
            return STOPPED
        self.keeper.note_use(session_id)
        return None

    def _refused_after_stop(self, session_id: str) -> Optional[dict]:
        return _text(STOPPED_BEFORE, error=True) if self._state(session_id).stopped else None

    def _element(self, session_id: str, bundle_id: str, element: Any) -> Optional[guards.Element]:
        obs = self.last_observation(session_id, bundle_id)
        return obs.find(element) if obs is not None else None

    # -- tools --------------------------------------------------------------------

    async def observe(self, session_id: str, app: Any) -> dict:
        bid, refusal = await self._resolve(session_id, app)
        if refusal:
            return _text(refusal, error=True)
        try:
            obs = await self._call(session_id, self.backend.observe, bid)
        except BackendError as exc:
            return _text(f"Failed to observe {app}: {exc}", error=True)
        if obs is STOPPED:
            return _text(STOPPED, error=True)
        self._state(session_id).observations[bid] = obs
        self.keeper.note_use(session_id)
        # reads (and removes) the screenshot file: off the loop
        return await self._run(_observation_result, str(app), obs)

    async def act(self, session_id: str, app: Any, element: Any, action: Any,
                  value: Any = None, *, confirmed: bool = False, why: Any = None) -> dict:
        stopped = self._refused_after_stop(session_id)
        if stopped:
            return stopped
        allowed = CONFIRMED_ACTIONS if confirmed else ACTIONS
        if action not in allowed:
            return _text(f"Refused: action must be one of {', '.join(allowed)}.", error=True)
        if confirmed and not str(why or "").strip():
            return _text("Refused: say why (`why`): the person reads it on the approval card.",
                         error=True)
        bid, refusal = await self._resolve(session_id, app)
        if refusal:
            return _text(refusal, error=True)
        el = self._element(session_id, bid, element)
        if el is None:
            return _text(f"Refused: element {element!r} is not in the last observe of {app}, so "
                         "SwarmAI cannot tell what it is. Observe again and use its number "
                         "from the new table.", error=True)
        obs = self.last_observation(session_id, bid)
        if confirmed:
            # runs only on an element the person approved on a card, as the card showed it: a
            # later observe may have given its number to another element, and a call whose
            # card was denied, or that no card asked about, is not approved
            key = (bid, el.id, obs.snapshot, el.names)
            approvals = self._state(session_id).approved
            tid = next((t for t, r in approvals.items() if r["approved"] and r["key"] == key), None)
            if tid is None:
                return _text(f"Refused: the person has not approved [{el.ref}] as it is now (the "
                             "app may have been observed again since the card). Ask again with "
                             "act_confirmed on the element as it is now.", error=True)
            approvals.pop(tid)
        elif guards.send_hit(el):
            return _text(f"{_may_send(el)}. Use act_confirmed with the same app, element and "
                         "action and a `why`; the person approves it on a card first.",
                         error=True)
        if action == "set_value":
            if value is None:
                return _text("Refused: set_value needs `value`.", error=True)
            if guards.value_submits(el, str(value)):
                return _text(_VALUE_REFUSED.format(ref=el.ref), error=True)
            op = lambda: self.backend.set_value(obs, el.id, str(value))  # noqa: E731
        elif action == "press":
            op = lambda: self.backend.press(obs, el.id)  # noqa: E731
        else:
            op = lambda: self.backend.click(obs, el.id)  # noqa: E731
        async with self._mutex():
            err = await self._input(session_id, str(app), bid, op)
        if err:
            return _text(err, error=True)
        return _text(f"Done: {action} on [{el.ref}] {el.role} '{el.name}' in {app}. Observe "
                     "again to read back the effect.")

    async def type(self, session_id: str, app: Any, element: Any, text: Any) -> dict:
        stopped = self._refused_after_stop(session_id)
        if stopped:
            return stopped
        if not isinstance(text, str) or text == "":
            return _text("Refused: give the `text` to write.", error=True)
        bid, refusal = await self._resolve(session_id, app)
        if refusal:
            return _text(refusal, error=True)
        el = self._element(session_id, bid, element)
        if el is None:
            return _text(f"Refused: element {element!r} is not in the last observe of {app}. "
                         "Observe again and use its number from the new table.", error=True)
        obs = self.last_observation(session_id, bid)
        st = self._state(session_id)
        if el.settable:
            if guards.value_submits(el, text):
                return _text(_VALUE_REFUSED.format(ref=el.ref), error=True)
            how = "set its value"
            op = lambda: self.backend.set_value(obs, el.id, text)  # noqa: E731
        else:
            if guards.text_submits(text):
                return _text(f"Refused: [{el.ref}] takes text only as keystrokes, and this text "
                             "would press Return or another control key (a line break, a "
                             "control character, or \\n / \\r), which sends or submits in many "
                             "apps. Type it without those, or use act_confirmed on the button "
                             "that sends.", error=True)
            if guards.send_hit(el):
                return _text(f"{_may_send(el)}; typing would click it. Pick the text field.",
                             error=True)
            how = "typed it"

            def op() -> None:
                self.backend.click(obs, el.id)
                if st.stopped:
                    raise guards.StoppedError()
                # focusing may open something of another app: check again before any key
                refusal = guards.frontmost_refusal(self.backend, bid, str(app))
                if refusal:
                    raise BackendError(f"after focusing [{el.ref}], nothing was typed: {refusal}")
                self.backend.type_keys(bid, text)
        async with self._mutex():
            err = await self._input(session_id, str(app), bid, op)
        if err:
            return _text(err, error=True)
        return _text(f"Done: wrote {len(text)} characters into [{el.ref}] '{el.name}' in {app} "
                     f"({how}). Observe again to read it back.")

    async def press(self, session_id: str, app: Any, keys: Any) -> dict:
        stopped = self._refused_after_stop(session_id)
        if stopped:
            return stopped
        keys = str(keys or "").strip()
        if not keys:
            return _text("Refused: give the `keys` (for example cmd+n).", error=True)
        if not guards.keys_allowed(keys):
            return _text("Refused: press takes only chords that move the focus or edit (tab, "
                         "shift+tab, arrows, escape, home/end, page up/down, cmd+a/c/x/v/z, "
                         "cmd+n/t/f/s …). Other keys send, delete or run something in some apps "
                         "(Return, Space, cmd+shift+d): act on the app's button or menu item "
                         "instead, with act_confirmed when it sends, deletes, pays or signs in.",
                         error=True)
        bid, refusal = await self._resolve(session_id, app)
        if refusal:
            return _text(refusal, error=True)
        async with self._mutex():
            err = await self._input(session_id, str(app), bid,
                                    lambda: self.backend.hotkey(bid, keys))
        if err:
            return _text(err, error=True)
        return _text(f"Done: pressed {keys} in {app}. Observe again to read back the effect.")

    async def stop(self, session_id: str) -> dict:
        async with self._mutex():
            lease = await self._end("stop", session_id)
        if lease is None:
            return _text("Nothing to stop: this conversation holds no foreground lease.")
        back = f" {lease.previous} is in front again." if lease.previous else ""
        return _text(f"Stopped operating {lease.app}.{back}")

    # -- the person and the turn --------------------------------------------------

    async def user_stop(self, session_id: Optional[str] = None) -> Optional[str]:
        """The person's Stop: the running call returns "stopped", its program is ended, the
        lease ends, and the session's input tools stay refused until the person's next
        message. *session_id* None: the session holding the lease. Returns the session
        stopped, None when there was nothing to stop."""
        lease = self.keeper.lease
        sid = session_id or (lease.session_id if lease else None)
        if sid is None:
            return None
        st = self._state(sid)
        st.stopped = True
        st.event().set()
        async with self._mutex():
            await self._end("user_stop", sid)
        return sid

    def stop_holds(self, session_id: str) -> bool:
        """Whether the person's Stop of the session is in force in this process (a stopped
        session's state is kept until they write)."""
        st = self._sessions.get(session_id)
        return st is not None and st.stopped

    def on_person_message(self, session_id: str) -> None:
        """The person wrote to the session (their own message, not a system turn): their
        stop is lifted."""
        st = self._sessions.get(session_id)
        if st is not None and st.stopped:
            st.stopped = False
            st.stop_event = None

    async def on_turn_end(self, session_id: str) -> None:
        """The turn ended: its lease ends, and what it observed and had approved goes (the
        next task observes afresh). A session's stop is kept until the person writes."""
        st = self._sessions.get(session_id)
        if st is not None:
            if st.stopped:
                st.observations.clear()
                st.approved.clear()
            else:
                self._sessions.pop(session_id, None)
        if self.keeper.lease is not None and self.keeper.lease.session_id == session_id:
            async with self._mutex():
                await self._end("turn_end", session_id)

    def decided(self, session_id: str, tool_use_id: str, approved: bool) -> None:
        """The person's answer on the card of *tool_use_id*: an approval lets that element be
        acted on once; a denial (or an expiry) forgets it."""
        st = self._sessions.get(session_id)
        if st is None or tool_use_id not in st.approved:
            return
        if approved:
            st.approved[tool_use_id]["approved"] = True
        else:
            st.approved.pop(tool_use_id, None)

    def confirmation(self, session_id: str, tool_input: Any,
                     tool_use_id: Optional[str] = None) -> tuple[Optional[str], Optional[str]]:
        """For ``external_approval_gate``, before an ``act_confirmed`` call: (refusal, card).
        A refusal (the call would be refused anyway: the person stopped, an action it does
        not do, no `why`, an app or element the last observe does not hold) is returned
        without asking anyone. Otherwise the card names the element as the last observe
        recorded it (never as the agent describes it), and that element is recorded under
        *tool_use_id* as the one the person is asked about (``decided`` records the answer):
        a confirmed call runs only on an element the person approved, as it was shown."""
        if not isinstance(tool_input, dict):
            return "Refused: act_confirmed needs app, element, action and why.", None
        st = self._sessions.get(session_id)
        if st is not None and st.stopped:
            return STOPPED_BEFORE, None
        app = str(tool_input.get("app") or "").strip()
        action = str(tool_input.get("action") or "")
        why = str(tool_input.get("why") or "").strip()
        element = str(tool_input.get("element") or "").strip()
        if action not in CONFIRMED_ACTIONS:
            return f"Refused: act_confirmed does one of {', '.join(CONFIRMED_ACTIONS)}.", None
        if not why:
            return "Refused: say why (`why`): the person reads it on the approval card.", None
        bid = st.names.get(app.lower()) if st is not None else None
        obs = st.observations.get(bid) if (st is not None and bid) else None
        el = obs.find(element) if obs is not None else None
        if el is None:
            return (f"Refused: observe {app or 'the app'} first and name an element from its "
                    "table: the person is asked only about an element SwarmAI can show them."), None
        if not tool_use_id:
            return "Refused: this call cannot be tied to an approval card; try again.", None
        st.approved[tool_use_id] = {"key": (bid, el.id, obs.snapshot, el.names), "approved": False}
        what = f"{el.role or 'element'} '{_shown(el.name)}'"
        unread = _unread(el)
        unread = f" {unread}, so this may send, delete, pay or sign in." if unread else ""
        card = (f"Does '{action}' on {what} in {app}.{unread} Why: {why}\nTarget: {app}\n"
                "What it sends, deletes, pays or signs in may not be undoable from here.")
        return None, card


async def _subprocess_pool(fn: Callable, *args: Any) -> Any:
    from core import executors
    return await executors.run_in("subprocess", fn, *args)


def _observation_result(app: str, obs: guards.Observation) -> dict:
    lines = [f"{app}: {len(obs.elements)} elements. Use an element's number in act / type."]
    for e in obs.elements:
        flags = "".join((" settable" if e.settable else "", " actionable" if e.actionable else ""))
        names = " / ".join(dict.fromkeys(n for n in e.names if n)) or "(no name)"
        lines.append(f"[{e.ref}] {e.role or '?'} \"{names}\"{flags}")
    content: list[dict] = [{"type": "text", "text": "\n".join(lines)}]
    if obs.screenshot:
        path = Path(obs.screenshot)
        try:
            if path.stat().st_size <= SCREENSHOT_MAX_BYTES:
                content.append({"type": "image", "mimeType": "image/png",
                                "data": base64.b64encode(path.read_bytes()).decode("ascii")})
            else:
                content[0]["text"] += "\n(the screenshot is too large to show)"
        except OSError:
            pass
        finally:
            path.unlink(missing_ok=True)    # shown once; the screen changes anyway
    return {"content": content}


# ── the SDK server ──────────────────────────────────────────────────────────────────

def build_server(controller: ComputerUse, session_context: dict):
    """The in-process SDK MCP server on *controller* for the session *session_context*
    names (read at each call: a prewarmed unit's context is rewritten when adopted)."""
    from claude_agent_sdk import create_sdk_mcp_server, tool

    def sid() -> str:
        return str((session_context or {}).get("sdk_session_id") or "")

    app_doc = "the target app: its name as in /Applications (e.g. Notes) or its bundle id"

    @tool(OBSERVE, (
        "Look at one Mac app's window: a screenshot and a numbered table of its "
        "accessibility elements (role, name, whether it takes a value). Call it before acting "
        "and after each action to read back the effect. " + app_doc + "."), {"app": str})
    async def observe(args: dict) -> dict:
        return await controller.observe(sid(), args.get("app"))

    @tool(ACT, (
        "Act on one element from the last observe of that app: action 'press' (accessibility "
        "press), 'focus' (click into it) or 'set_value' (with `value`). Refused for an "
        "element that sends, deletes, pays or signs in, has no name, or has a name in a writing "
        "system SwarmAI cannot read: use act_confirmed for those."),
        {"app": str, "element": str, "action": str, "value": str})
    async def act(args: dict) -> dict:
        return await controller.act(sid(), args.get("app"), args.get("element"),
                                    args.get("action"), args.get("value"))

    @tool(TYPE, (
        "Write text into one element from the last observe: sets its value when it takes one "
        "(replacing what it holds), else focuses it and types. Typed as keystrokes, text with "
        "a line break or a control character is refused (Return submits)."),
        {"app": str, "element": str, "text": str})
    async def type_(args: dict) -> dict:
        return await controller.type(sid(), args.get("app"), args.get("element"), args.get("text"))

    @tool(PRESS, (
        "Press key chords that move the focus or edit in the app: tab, shift+tab, arrows, "
        "escape, home/end, page up/down, cmd+a/c/x/v/z, cmd+n/t/f/s. Any other chord is "
        "refused (it can send or delete in some app)."), {"app": str, "keys": str})
    async def press(args: dict) -> dict:
        return await controller.press(sid(), args.get("app"), args.get("keys"))

    @tool(ACT_CONFIRMED, (
        "The only way to press or focus an element that sends, deletes, pays or signs in "
        "(action 'press' or 'focus'). The person approves it on a card that names the app, the "
        "element as last observed and your `why` first."),
        {"app": str, "element": str, "action": str, "why": str})
    async def act_confirmed(args: dict) -> dict:
        return await controller.act(sid(), args.get("app"), args.get("element"),
                                    args.get("action"), confirmed=True, why=args.get("why"))

    @tool(STOP, (
        "End the task's use of the screen: the app the person had in front comes back. Call "
        "it when the task is done or abandoned."), {})
    async def stop(args: dict) -> dict:
        return await controller.stop(sid())

    return create_sdk_mcp_server(name=SERVER_NAME,
                                 tools=[observe, act, type_, press, act_confirmed, stop])
