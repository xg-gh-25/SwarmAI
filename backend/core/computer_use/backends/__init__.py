"""The execution backend of computer use: the only code that touches the screen.

One implementation today (``peekaboo``, macOS); the interface is what another platform
would implement. Every method is synchronous (it runs a program); the tool layer
(``core.computer_use.server``) calls it off the event loop and passes every action
through ``core.computer_use.guards`` first. Tests use a fake with the same methods.

- ``resolve(app)`` → the bundle id of the app the agent named (a name or a bundle id),
  None when none is found;
- ``frontmost()`` → the bundle id of the app in front, None when none;
- ``activate(bundle_id)`` → bring that app to the front;
- ``observe(bundle_id)`` → ``guards.Observation`` of that app's window (screenshot path,
  numbered accessibility elements, the snapshot reference later actions carry);
- ``press(obs, element_id)`` → the element's accessibility press (no synthesized input);
- ``click(obs, element_id)`` → a synthesized click on the element (focus);
- ``set_value(obs, element_id, text)`` → the element's accessibility value;
- ``type_keys(bundle_id, text)`` → keystrokes into the focused element of that app;
- ``hotkey(bundle_id, keys)`` → key chords (``cmd+n``, ``tab tab``);
- ``cancel(token)`` → end the programs running now for the call tagged *token* (the
  person pressed Stop in that session); other sessions' calls run on.

The tool layer runs every call through ``with_token(token, fn, *args)``, so a backend
knows whose call starts a program (``current_token``). Each raises ``BackendError`` with
one line the agent can act on.
"""
from __future__ import annotations

import threading
from typing import Any, Callable, Optional, Protocol

from ..guards import Observation

_CALL = threading.local()


def with_token(token: Optional[str], fn: Callable, *args: Any) -> Any:
    """Run *fn(*args)* on this thread as the call tagged *token* (a session id)."""
    before = getattr(_CALL, "token", None)
    _CALL.token = token
    try:
        return fn(*args)
    finally:
        _CALL.token = before


def current_token() -> Optional[str]:
    """The tag of the call running on this thread (``with_token``), None outside one."""
    return getattr(_CALL, "token", None)


class BackendError(RuntimeError):
    """The backend could not do what was asked (the message says why, in one line)."""


class Backend(Protocol):
    def resolve(self, app: str) -> Optional[str]: ...
    def frontmost(self) -> Optional[str]: ...
    def activate(self, bundle_id: str) -> None: ...
    def observe(self, bundle_id: str) -> Observation: ...
    def press(self, obs: Observation, element_id: str) -> None: ...
    def click(self, obs: Observation, element_id: str) -> None: ...
    def set_value(self, obs: Observation, element_id: str, text: str) -> None: ...
    def type_keys(self, bundle_id: str, text: str) -> None: ...
    def hotkey(self, bundle_id: str, keys: str) -> None: ...
    def cancel(self, token: Optional[str] = None) -> None: ...


def default_backend() -> Backend:
    """The backend of this platform (peekaboo on macOS). Constructing it never installs
    anything; a call on a machine without the pinned peekaboo raises ``BackendError``."""
    from .peekaboo import PeekabooBackend
    return PeekabooBackend()
