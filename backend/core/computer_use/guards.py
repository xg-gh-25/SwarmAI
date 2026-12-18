"""The four checks every computer-use action passes (design 2026-12-18-computer-use §3.1).

Deterministic code, never a model's judgment and never prose in a prompt or skill: the
test that led to this design typed into the person's own chat box because a skill said
"do not touch SwarmAI's window" and nothing enforced it.

1. **Target** (``target_refusal``): the target app's bundle id is in the denylist
   (``data/denylist.json``: terminals and script runners, System Settings, the keychain,
   password managers, SwarmAI itself) → refused. Bundle ids, never display names; an app
   whose bundle id cannot be found is refused too (``UNRESOLVED``).
2. **Lease** (``LeaseKeeper``): the first input of a task borrows the foreground. It
   records the frontmost app, activates the target and emits ``computer_lease``
   ``{state: "active", app, session_id}``. ``stop()``, the end of the turn, an error, the
   person's stop and the hang limit end it: the previous app is activated again and
   ``{state: "ended", app, session_id}`` is emitted (the previous app comes back only
   while the target still holds the front). One lease per machine: the foreground is one.
3. **Frontmost** (``frontmost_refusal``): before every input is sent, the frontmost app's
   bundle id is read; anything but the target refuses the input and ends the lease. When
   the element takes an accessibility value or press, that is used instead of keystrokes
   (``core.computer_use.server``).
4. **Sends** (``send_hit``, ``keys_allowed``, ``text_submits``): the element of an ``act``
   is looked up in the last ``observe`` of that app; its role and names go through
   ``data/send_rules.json`` (send / submit / reply / delete / pay / buy / sign in … in
   several languages). A hit, or an element the last observe does not hold, is refused
   with the pointer to ``act_confirmed``, which ``PRODUCT_DECLARATIONS`` declares
   ``external``: the existing approval card asks the person. An element with no name is
   a hit too (an icon-only Send). ``press`` takes only chords that move the focus or edit
   (an allowlist: Return, Space, ``cmd+shift+d`` or ``ctrl+m`` send in some app), and text
   typed as keystrokes may not press Return (a line break, a control character, ``\\n``).

Public: ``Element``, ``Observation``, ``Lease``, ``LeaseKeeper``, ``UNRESOLVED``,
``StoppedError``, ``denylist``, ``target_refusal``, ``frontmost_refusal``, ``send_rules``,
``send_hit``, ``keys_allowed``, ``canonical_chord``, ``text_submits``, ``value_submits``,
``normalize_role``.
"""
from __future__ import annotations

import functools
import json
import logging
import re
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Optional

logger = logging.getLogger(__name__)

DATA_DIR = Path(__file__).resolve().parent / "data"

#: the refusal for an app whose bundle id cannot be found (fail closed)
UNRESOLVED = ("SwarmAI cannot tell which app '{app}' is (no bundle id found), so it does "
              "not operate it. Use the app's exact name as it appears in /Applications, "
              "or its bundle id.")


@dataclass(frozen=True)
class Element:
    """One accessibility element of an observe: ``ref`` is its number in the table the
    agent sees, ``id`` the backend's own reference."""
    ref: int
    id: str
    role: str
    names: tuple[str, ...]
    settable: bool = False
    actionable: bool = False

    @property
    def name(self) -> str:
        return next((n for n in self.names if n), "")


@dataclass(frozen=True)
class Observation:
    """What one ``observe`` saw of one app: its element table (by ``ref``) and the
    backend's snapshot reference, which every action on those elements carries."""
    bundle_id: str
    snapshot: Optional[str]
    elements: tuple[Element, ...]
    screenshot: Optional[str] = None

    def find(self, element: Any) -> Optional[Element]:
        """The element the agent named: its number in the table, or the backend's id."""
        text = str(element).strip().lstrip("#") if element is not None else ""
        if not text:
            return None
        if text.isdigit():
            n = int(text)
            return next((e for e in self.elements if e.ref == n), None)
        return next((e for e in self.elements if e.id == text), None)


# ── 1. target ───────────────────────────────────────────────────────────────────────

@functools.lru_cache(maxsize=1)
def denylist() -> tuple[frozenset[str], tuple[str, ...]]:
    """(exact bundle ids, bundle id prefixes), lower-cased, from ``data/denylist.json``.
    A file that cannot be read raises: the guard never runs without its list."""
    raw = json.loads((DATA_DIR / "denylist.json").read_text(encoding="utf-8"))
    ids = frozenset(str(b).lower() for b in raw["bundle_ids"])
    prefixes = tuple(str(p).lower() for p in raw.get("bundle_id_prefixes", ()))
    return ids, prefixes


def target_refusal(app: str, bundle_id: Optional[str]) -> Optional[str]:
    """Why *app* (bundle id *bundle_id*) may not be operated, or None."""
    if not bundle_id:
        return UNRESOLVED.format(app=app)
    ids, prefixes = denylist()
    bid = bundle_id.lower()
    if bid in ids or bid.startswith(prefixes):
        return (f"Refused: {app} ({bundle_id}) is one of the apps computer use never "
                "operates (terminals and script runners, System Settings, the keychain, "
                "password managers, SwarmAI itself). Do it another way, or ask the person "
                "to do this step.")
    return None


# ── 2. lease ────────────────────────────────────────────────────────────────────────

class StoppedError(RuntimeError):
    """The person stopped computer use while a multi-step action was under way: the steps
    after it are not taken."""


@dataclass
class Lease:
    session_id: str
    app: str
    bundle_id: str
    previous: Optional[str]
    started: float
    last_used: float
    serial: int = 0


#: an event publisher: (session_id, event) -> None
Publish = Callable[[str, dict], None]


@dataclass
class LeaseKeeper:
    """The one foreground lease of this machine.

    ``backend`` is the execution backend (``core.computer_use.backends``); ``publish``
    sends an event to the session's event stream. The hang limits are not business
    limits: ``idle_s`` ends a lease no computer tool used for that long (a task that ended
    without ``stop()``), ``max_s`` one held that long in all."""
    backend: Any
    publish: Publish
    idle_s: float = 120.0
    max_s: float = 1800.0
    clock: Callable[[], float] = time.monotonic
    lease: Optional[Lease] = None
    _serial: int = field(default=0, repr=False)

    def held_by_other(self, session_id: str) -> Optional[Lease]:
        lease = self.lease
        return lease if lease is not None and lease.session_id != session_id else None

    def start(self, session_id: str, app: str, bundle_id: str,
              stopped: Callable[[], bool] = lambda: False) -> Lease:
        """Borrow the foreground for *session_id*'s task on *app*, or keep the lease it
        already holds (switching the target app within it). Raises what the backend
        raises, and ``StoppedError`` when *stopped* says the person stopped before the
        target was activated; the caller ends the lease then (``end``)."""
        now = self.clock()
        lease = self.lease
        if lease is not None and lease.session_id == session_id:
            lease.last_used = now
            if lease.bundle_id != bundle_id:
                if stopped():
                    raise StoppedError()
                lease.app, lease.bundle_id = app, bundle_id
                self.backend.activate(bundle_id)
                self._emit(lease, "active")
            return lease
        if lease is not None:
            raise RuntimeError("the foreground is lent to another session")
        previous = None
        try:
            previous = self.backend.frontmost()
        except Exception:  # noqa: BLE001 — not known: nothing to give back, the lease still works
            logger.warning("computer_use: the frontmost app could not be read", exc_info=True)
        self._serial += 1
        lease = self.lease = Lease(session_id, app, bundle_id, previous, now, now, self._serial)
        if stopped():
            raise StoppedError()
        self.backend.activate(bundle_id)
        self._emit(lease, "active")
        return lease

    def note_use(self, session_id: str) -> None:
        if self.lease is not None and self.lease.session_id == session_id:
            self.lease.last_used = self.clock()

    def due(self) -> Optional[float]:
        """When the current lease reaches a hang limit (clock time), None without one."""
        lease = self.lease
        if lease is None:
            return None
        return min(lease.last_used + self.idle_s, lease.started + self.max_s)

    def end(self, reason: str, *, session_id: Optional[str] = None) -> Optional[Lease]:
        """End the lease (only *session_id*'s when given): activate the previous app again
        and emit ``ended``, whatever fails on the way. ``reason``: ``stop``, ``turn_end``,
        ``error``, ``user_stop``, ``frontmost`` or ``timeout``. The previous app is
        activated only while the target still holds the front (or the front cannot be
        read): when another app is in front, the person may have moved there, and pulling
        them back would take the focus from them."""
        lease = self.lease
        if lease is None or (session_id is not None and lease.session_id != session_id):
            return None
        self.lease = None
        try:
            if lease.previous:
                current = None
                try:
                    current = self.backend.frontmost()
                except Exception as exc:  # noqa: BLE001 — not known: give the foreground back
                    logger.info("computer_use: the front app could not be read at lease end: %s", exc)
                    current = None
                moved_on = current is not None and current.lower() != lease.bundle_id.lower()
                already_back = current is not None and current.lower() == lease.previous.lower()
                if not moved_on and not already_back:
                    self.backend.activate(lease.previous)
        except Exception:  # noqa: BLE001 — the event still goes out
            logger.warning("computer_use: could not give the foreground back to %s",
                           lease.previous, exc_info=True)
        finally:
            self._emit(lease, "ended")
            logger.info("computer_use: lease of %s for session %s ended (%s)",
                        lease.bundle_id, lease.session_id, reason)
        return lease

    def _emit(self, lease: Lease, state: str) -> None:
        try:
            self.publish(lease.session_id, {"type": "computer_lease", "state": state,
                                            "app": lease.app, "session_id": lease.session_id})
        except Exception:  # noqa: BLE001 — a display aid never breaks the action
            logger.warning("computer_use: lease event not published", exc_info=True)


# ── 3. frontmost ────────────────────────────────────────────────────────────────────

def frontmost_refusal(backend: Any, bundle_id: str, app: str) -> Optional[str]:
    """Why input may not be sent now: the frontmost app is not the target, or it cannot be
    read (fail closed). None when the target is frontmost."""
    try:
        front = backend.frontmost()
    except Exception as exc:  # noqa: BLE001 — not known: no input
        return (f"Refused: SwarmAI could not read which app is in front ({exc}), so it sent "
                "nothing.")
    if not front or front.lower() != bundle_id.lower():
        return (f"Refused: {front or 'another app'} is in front, not {app}, so no key or click "
                "was sent (it would have gone to the wrong app). The foreground was given "
                "back; observe again before the next step.")
    return None


# ── 4. sends ────────────────────────────────────────────────────────────────────────

_SPACELESS = re.compile(r"[⺀-鿿가-힯぀-ヿ豈-﫿]")


@functools.lru_cache(maxsize=1)
def send_rules() -> tuple[re.Pattern, frozenset[str], frozenset[str]]:
    """(the word pattern, the text-entry roles, the allowed ``press`` chords in canonical
    form) from ``data/send_rules.json``. A file that cannot be read raises."""
    raw = json.loads((DATA_DIR / "send_rules.json").read_text(encoding="utf-8"))
    parts = []
    for words in raw["words"].values():
        for w in words:
            w = _normal_text(str(w))
            if not w:
                continue
            body = r"\s+".join(re.escape(p) for p in w.split())
            parts.append(body if _SPACELESS.search(w) else rf"(?<!\w){body}(?!\w)")
    pattern = re.compile("|".join(sorted(set(parts), key=len, reverse=True)), re.IGNORECASE)
    roles = frozenset(normalize_role(r) for r in raw.get("entry_roles", ()))
    chords = frozenset(c for c in (canonical_chord(x) for x in raw.get("press_chords", ())) if c)
    return pattern, roles, chords


_MODIFIERS = {"cmd": "cmd", "command": "cmd", "shift": "shift", "option": "option",
              "opt": "option", "alt": "option", "ctrl": "ctrl", "control": "ctrl", "fn": "fn"}
_KEY_ALIASES = {"esc": "escape", "uparrow": "up", "downarrow": "down", "leftarrow": "left",
                "rightarrow": "right", "page_up": "pageup", "page_down": "pagedown"}


def canonical_chord(chord: str) -> Optional[str]:
    """``Shift+Cmd+Left`` → ``cmd+shift+left``: modifiers by canonical name, sorted, then
    the key; None for a chord with no key, two keys or an empty part."""
    parts = [p.strip().lower() for p in str(chord).split("+")]
    if not parts or any(not p for p in parts):
        return None
    *mods, key = parts
    names = []
    for m in mods:
        if m not in _MODIFIERS:
            return None
        names.append(_MODIFIERS[m])
    if key in _MODIFIERS:
        return None
    return "+".join(sorted(set(names)) + [_KEY_ALIASES.get(key, key)])

def _normal_text(text: str) -> str:
    """Words as a person reads them: an identifier split at its capitals
    (``sendButton`` → ``send Button``), ``-`` ``_`` ``.`` as spaces, whitespace collapsed."""
    text = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", " ", text)
    text = re.sub(r"[-_./:]+", " ", text)
    return " ".join(text.split()).casefold()


def normalize_role(role: str) -> str:
    """``AXTextField`` / ``text field`` / ``textField`` → ``textfield``."""
    r = re.sub(r"[\s_\-]", "", str(role or "")).lower()
    return r[2:] if r.startswith("ax") else r


def send_hit(element: Optional[Element]) -> bool:
    """Whether acting on *element* may send, delete, pay or sign in: an element not in the
    last observe (unknown), or one whose role is not a text-entry role and whose names hold
    a rule word or are all empty (an icon-only button can be Send or Delete: what cannot be
    read counts as a hit)."""
    if element is None:
        return True
    pattern, entry_roles, _ = send_rules()
    if normalize_role(element.role) in entry_roles:
        return False
    names = [n for n in element.names if n and n.strip()]
    if not names:
        return True
    return any(pattern.search(_normal_text(n)) for n in names)


def keys_allowed(keys: str) -> bool:
    """Whether every chord of a sequence (``cmd+n``, ``tab tab``) is one of the chords
    ``press`` takes: they move the focus or edit without committing anything. Any other
    chord may send, delete or run something in some app, so it is refused (an allowlist:
    what a key does depends on the app, and no list of bad keys covers every app)."""
    _, _, allowed = send_rules()
    chords = str(keys).split()
    return bool(chords) and all(canonical_chord(c) in allowed for c in chords)


_CONTROL = re.compile(r"[\x00-\x08\x0a-\x1f\x7f]")
_TYPED_ESCAPE = re.compile(r"\\[nr]")


#: text-entry roles that hold several lines: a line break written as their value is text
_MULTILINE_ROLES = frozenset({"textarea", "textview"})
_CONTROL_NOT_LINES = re.compile(r"[\x00-\x08\x0b-\x0c\x0e-\x1f\x7f]")


def value_submits(element: Element, value: str) -> bool:
    """Whether writing *value* as *element*'s accessibility value may press keys beyond the
    text: a line break into anything but a multi-line text area, or any other control
    character (a tab is text)."""
    if _CONTROL_NOT_LINES.search(value):
        return True
    return ("\n" in value or "\r" in value) and normalize_role(element.role) not in _MULTILINE_ROLES


def text_submits(text: str) -> bool:
    """Typed as keystrokes, a line break (or another control character, or the escapes
    ``\\n`` / ``\\r``, which the typing backend turns into Return) presses keys beyond the text."""
    return bool(_CONTROL.search(text) or _TYPED_ESCAPE.search(text))
