"""Computer use: the invariants of design docs/design/2026-12-18-computer-use.md §4 (1-6).

Every test drives the real tool layer (core/computer_use/server.ComputerUse and its
guards) on a fake execution backend that records what it was asked to do, so the screen
is never touched and the tests run on any platform. Each invariant test fails when its
guard is removed:

1. the frontmost check: the target not in front → type / press / act send nothing;
2. the target denylist: a denylisted app → every tool refused, nothing activated;
3. the send rule: a send / delete / pay / sign-in element (any language, or unknown) →
   act refused; act_confirmed is declared external (tool_risk decides EXTERNAL) and the
   approval gate asks the person on a card that names the element;
4. the lease: stop, an error, the person's stop, the hang limit and the turn's end each
   activate the previous app again and emit ``ended``;
5. Bash: peekaboo's input commands refused under any path spelling, read-only ones pass;
6. registration: swarm_computer only on a macOS desktop backend that is not a Hive, in a
   session that gets the UI tool, with Computer use turned on.
"""
from __future__ import annotations

import asyncio
import json
import threading
import time
from pathlib import Path

import pytest

from core import computer_use
from core.computer_use import guards
from core.computer_use.backends import BackendError
from core.computer_use.guards import Element, Observation
from core.computer_use.server import STOPPED, ComputerUse

USER_APP = "com.apple.TextEdit"
NOTES = "com.apple.Notes"
SID = "sess-1"

APPS = {
    "Notes": NOTES, "TextEdit": USER_APP, "Slack": "com.tinyspeck.slackmacgap",
    "Terminal": "com.apple.Terminal", "iTerm": "com.googlecode.iterm2",
    "System Settings": "com.apple.systempreferences", "Keychain Access": "com.apple.keychainaccess",
    "Visual Studio Code": "com.microsoft.VSCode", "Finder": "com.apple.finder",
    "IntelliJ IDEA": "com.jetbrains.intellij",
    "1Password": "com.1password.1password", "SwarmAI": "com.swarmai.desktop",  # pragma: allowlist secret  (an app name, not a secret)
}

ELEMENTS = (
    Element(1, "T1", "textArea", ("Note body",), settable=True, actionable=True),
    Element(2, "B2", "button", ("New Note",), actionable=True),
    Element(3, "B3", "button", ("Send",), actionable=True),
    Element(4, "B4", "AXButton", ("", "", "", "", "sendButton"), actionable=True),
    Element(5, "B5", "button", ("发送",), actionable=True),
    Element(6, "B6", "menuItem", ("Delete Note",), actionable=True),
    Element(7, "B7", "link", ("Sign in",), actionable=True),
    Element(8, "B8", "button", ("立即购买",), actionable=True),
    Element(9, "F9", "textField", ("Reply to thread",), actionable=True),
    Element(10, "B10", "button", ("Bezahlen",), actionable=True),
    Element(11, "B11", "button", ("Postpone",), actionable=True),
    Element(12, "B12", "button", ("", "", "", "", ""), actionable=True),     # an icon-only button
    Element(13, "F13", "textField", ("To",), settable=True, actionable=True),
)


class FakeBackend:
    """Records every call; ``steal``: the app that takes the front when one is activated
    (another app grabbing the focus); ``fail``: the next input raises; ``block``: inputs
    wait on it (an action still running when the person stops)."""

    def __init__(self) -> None:
        self.front = USER_APP
        self.calls: list[tuple] = []
        self.steal: str | None = None
        self.fail = False
        self.block: threading.Event | None = None
        self._cancelled = False
        self.linger = 0.0     # a dispatched action that still lands this long after the Stop

    def resolve(self, app):
        return APPS.get(app, app if "." in app else None)

    def frontmost(self):
        return self.front

    def activate(self, bundle_id):
        self.calls.append(("activate", bundle_id))
        self.front = self.steal or bundle_id

    def observe(self, bundle_id):
        self.calls.append(("observe", bundle_id))
        return Observation(bundle_id, "ps1_" + "0" * 32, ELEMENTS)

    def _input(self, *call):
        if self.block is not None:
            self.block.wait(5)
        if self._cancelled and self.linger:      # already dispatched: it lands anyway
            time.sleep(self.linger)
            self.calls.append(call)
            return
        if self._cancelled:              # the program was ended (the person's Stop)
            self._cancelled = False
            raise BackendError("stopped")
        if self.fail:
            raise BackendError("the app did not answer")
        self.calls.append(call)

    def press(self, obs, element_id):
        self._input("press", element_id)

    def click(self, obs, element_id):
        self._input("click", element_id)

    def set_value(self, obs, element_id, text):
        self._input("set_value", element_id, text)

    def type_keys(self, bundle_id, text):
        self._input("type_keys", bundle_id, text)

    def hotkey(self, bundle_id, keys):
        self._input("hotkey", bundle_id, keys)

    def cancel(self, token=None):
        self.calls.append(("cancel", token))
        if self.block is not None:
            self._cancelled = True
            self.block.set()

    def inputs(self):
        return [c for c in self.calls if c[0] in ("press", "click", "set_value", "type_keys", "hotkey")]


async def _inline(fn, *args):
    return fn(*args)


async def _threaded(fn, *args):
    return await asyncio.to_thread(fn, *args)


def _cu(backend=None, run=_inline, **kw):
    events: list[tuple[str, dict]] = []
    backend = backend or FakeBackend()
    cu = ComputerUse(backend, lambda sid, ev: events.append((sid, dict(ev))), run=run, **kw)
    return cu, backend, events


def _err(result) -> bool:
    return result.get("is_error") is True


def _text(result) -> str:
    return result["content"][0]["text"]


def _lease_states(events):
    return [ev["state"] for _, ev in events if ev.get("type") == "computer_lease"]


# ── 1. the frontmost check ──────────────────────────────────────────────────────────

@pytest.mark.parametrize("call", ["type_keystrokes", "type_settable", "press", "act_press", "act_focus"])
def test_no_input_reaches_an_app_that_is_not_the_target(call):
    async def go():
        cu, be, events = _cu()
        await cu.observe(SID, "Notes")
        be.steal = USER_APP          # the person's TextEdit stays in front after activation
        if call == "type_keystrokes":
            out = await cu.type(SID, "Notes", 9, "hello")
        elif call == "type_settable":
            out = await cu.type(SID, "Notes", 1, "hello")
        elif call == "press":
            out = await cu.press(SID, "Notes", "cmd+n")
        elif call == "act_press":
            out = await cu.act(SID, "Notes", 2, "press")
        else:
            out = await cu.act(SID, "Notes", 2, "focus")
        return out, be, events
    out, be, events = asyncio.run(go())
    assert _err(out) and "is in front, not Notes" in _text(out)
    assert be.inputs() == []                       # not one key, click or value
    assert _lease_states(events) == ["active", "ended"]


def test_input_goes_through_when_the_target_is_in_front():
    async def go():
        cu, be, events = _cu()
        await cu.observe(SID, "Notes")
        a = await cu.type(SID, "Notes", 1, "line one\nline two")    # settable: a value, not keys
        b = await cu.press(SID, "Notes", "cmd+n")
        await cu.press(SID, "Notes", "shift+tab")
        c = await cu.type(SID, "Notes", 9, "hi")                    # not settable: focus + keys
        return (a, b, c), be
    outs, be = asyncio.run(go())
    assert not any(_err(o) for o in outs), [_text(o) for o in outs]
    assert be.inputs() == [("set_value", "T1", "line one\nline two"), ("hotkey", NOTES, "cmd+n"),
                           ("hotkey", NOTES, "shift+tab"), ("click", "F9"), ("type_keys", NOTES, "hi")]


def test_no_key_is_typed_when_focusing_brought_another_app_forward():
    async def go():
        cu, be, events = _cu()
        await cu.observe(SID, "Notes")
        orig_click = be.click

        def click(obs, element_id):
            orig_click(obs, element_id)
            be.front = USER_APP                  # a dialog of another app took the front
        be.click = click
        return await cu.type(SID, "Notes", 9, "secret"), be, events
    out, be, events = asyncio.run(go())
    assert _err(out) and "nothing was typed" in _text(out)
    assert ("type_keys", NOTES, "secret") not in be.inputs()
    assert _lease_states(events) == ["active", "ended"]


# ── 2. the target denylist ──────────────────────────────────────────────────────────

DENIED = ["Terminal", "iTerm", "System Settings", "Keychain Access", "1Password", "SwarmAI",
          "com.apple.Terminal", "COM.APPLE.TERMINAL", "Visual Studio Code", "Finder", "IntelliJ IDEA"]


@pytest.mark.parametrize("app", DENIED)
def test_a_denylisted_app_is_never_operated(app):
    async def go():
        cu, be, events = _cu()
        outs = [await cu.observe(SID, app),
                await cu.act(SID, app, 2, "press"),
                await cu.act(SID, app, 2, "press", confirmed=True, why="test"),
                await cu.type(SID, app, 1, "rm -rf ~"),
                await cu.press(SID, app, "tab")]
        return outs, be, events
    outs, be, events = asyncio.run(go())
    for out in outs:
        assert _err(out) and "never operates" in _text(out), _text(out)
    assert be.calls == [] and events == []


def test_an_app_whose_bundle_id_cannot_be_found_is_refused():
    async def go():
        cu, be, _ = _cu()
        return await cu.press(SID, "Some App", "cmd+n"), be
    out, be = asyncio.run(go())
    assert _err(out) and "cannot tell which app" in _text(out)
    assert be.calls == []


def test_the_denylist_is_by_bundle_id_in_a_data_file():
    raw = json.loads((guards.DATA_DIR / "denylist.json").read_text(encoding="utf-8"))
    ids = {b.lower() for b in raw["bundle_ids"]}
    for must in ("com.apple.terminal", "com.googlecode.iterm2", "com.apple.systempreferences",
                 "com.apple.keychainaccess", "com.swarmai.desktop"):
        assert must in ids, must
    assert guards.target_refusal("Notes", NOTES) is None


# ── 3. sends, deletes, payments, sign-ins ───────────────────────────────────────────

@pytest.mark.parametrize("ref", [3, 4, 5, 6, 7, 8, 10, 12])
@pytest.mark.parametrize("action", ["press", "focus"])
def test_act_refuses_an_element_that_sends_deletes_pays_or_signs_in(ref, action):
    async def go():
        cu, be, events = _cu()
        await cu.observe(SID, "Slack")
        return await cu.act(SID, "Slack", ref, action), be, events
    out, be, events = asyncio.run(go())
    assert _err(out) and "act_confirmed" in _text(out), _text(out)
    assert be.inputs() == [] and events == []        # not even the foreground was borrowed


def test_act_refuses_an_element_the_last_observe_does_not_hold():
    async def go():
        cu, be, _ = _cu()
        before = await cu.act(SID, "Slack", 2, "press")             # no observe yet
        await cu.observe(SID, "Slack")
        unknown = await cu.act(SID, "Slack", 99, "press")
        return before, unknown, be
    before, unknown, be = asyncio.run(go())
    assert _err(before) and _err(unknown) and be.inputs() == []


@pytest.mark.parametrize("ref", [2, 11, 9])     # New Note; Postpone (not "post"); a reply *field*
def test_act_lets_through_what_does_not_send(ref):
    async def go():
        cu, be, _ = _cu()
        await cu.observe(SID, "Slack")
        return await cu.act(SID, "Slack", ref, "press"), be
    out, be = asyncio.run(go())
    assert not _err(out), _text(out)
    assert be.inputs() == [("press", ELEMENTS[ref - 1].id)]


@pytest.mark.parametrize("keys", [
    "return", "cmd+Return", "enter", "cmd+delete", "delete",    # send / move to the Trash
    "cmd+shift+d",                                             # Mail: Send Message
    "tab space", "space",                                      # Space presses the focused button
    "ctrl+m", "ctrl+j",                                        # Return / newline in a terminal
    "cmd+q", "cmd+o", "f5", "x",
])
def test_press_takes_only_chords_that_move_or_edit(keys):
    async def go():
        cu, be, events = _cu()
        await cu.observe(SID, "Slack")
        return await cu.press(SID, "Slack", keys), be, events
    out, be, events = asyncio.run(go())
    assert _err(out) and "press takes only" in _text(out), keys
    assert be.inputs() == [] and events == []


@pytest.mark.parametrize("text", ["hi\n", "hi\r", "a\x03b", "hi\\n", "x\\r"])
def test_typed_keystrokes_never_press_return(text):
    async def go():
        cu, be, _ = _cu()
        await cu.observe(SID, "Slack")
        return await cu.type(SID, "Slack", 9, text), be          # 9 takes text only as keys
    out, be = asyncio.run(go())
    assert _err(out) and be.inputs() == []


def test_act_confirmed_acts_only_on_what_the_person_approved_once():
    call = {"app": "Slack", "element": "3", "action": "press", "why": "Sends the reply you asked for"}

    async def go():
        cu, be, _ = _cu()
        await cu.observe(SID, "Slack")
        no_why = await cu.act(SID, "Slack", 3, "press", confirmed=True, why=" ")
        unasked = await cu.act(SID, "Slack", 3, "press", confirmed=True, why=call["why"])
        cu.confirmation(SID, call, "t-denied")
        cu.decided(SID, "t-denied", False)
        denied = await cu.act(SID, "Slack", 3, "press", confirmed=True, why=call["why"])
        cu.confirmation(SID, call, "t-ok")
        cu.decided(SID, "t-ok", True)
        ok = await cu.act(SID, "Slack", 3, "press", confirmed=True, why=call["why"])
        again = await cu.act(SID, "Slack", 3, "press", confirmed=True, why=call["why"])
        return no_why, unasked, denied, ok, again, be
    no_why, unasked, denied, ok, again, be = asyncio.run(go())
    assert _err(no_why) and _err(unasked) and _err(denied) and _err(again)
    assert not _err(ok)
    assert be.inputs() == [("press", "B3")]                  # once, after the approval


def test_a_call_with_no_tool_use_id_is_not_asked_about():
    cu, _, _ = _cu()

    async def go():
        await cu.observe(SID, "Slack")
        return cu.confirmation(SID, {"app": "Slack", "element": "3", "action": "press", "why": "x"}, None)
    refused, card = asyncio.run(go())
    assert refused and card is None


def test_act_confirmed_is_declared_external_and_the_rest_as_designed():
    from core import mcp_declarations as md
    from core import tool_risk
    from core.tool_risk import RiskClass
    want = {"observe": "read", "act": "write_local", "type": "write_local", "press": "write_local",
            "stop": "write_local", "act_confirmed": "external"}
    for tool, effect in want.items():
        assert md.table_effect(f"mcp__swarm_computer__{tool}") == effect, tool
    v = tool_risk.decide_live(computer_use.ACT_CONFIRMED_TOOL)
    assert v.risk is RiskClass.EXTERNAL and v.source == "table"
    # only the server SwarmAI started under that name (an sdk server) is the product's
    ident = md.server_identity("swarm_computer", {"type": "sdk", "name": "swarm_computer"})
    assert ident["product"] is True
    assert md.server_identity("swarm_computer", {"type": "stdio", "command": "x"})["product"] is False


def test_the_approval_gate_asks_the_person_on_a_card_naming_the_observed_element(monkeypatch):
    from core import mcp_declarations as md
    from core.security_hooks import create_external_approval_gate

    class PM:
        def __init__(self):
            self.asked = []

        def decided_status(self, *a):
            return None

        def store_pending_request(self, data):
            pass

        async def request_decision(self, session_id, item, timeout=None):
            self.asked.append(item)
            return "deny"

        def remove_pending_request(self, rid):
            pass

        def pop_decided_by(self, rid):
            return "person"

    cu, _, _ = _cu()
    monkeypatch.setattr(computer_use, "_CONTROLLER", cu)
    ctx = {"sdk_session_id": SID}
    md.note_session_servers(ctx, {"swarm_computer": {"type": "sdk", "name": "swarm_computer"}})
    pm = PM()
    gate = create_external_approval_gate(ctx, SID, pm, True)

    async def go():
        await cu.observe(SID, "Slack")
        return await gate({"tool_name": computer_use.ACT_CONFIRMED_TOOL,
                           "tool_input": {"app": "Slack", "element": "3", "action": "press",
                                          "why": "Sends the reply to Daniel"}}, "t1", None)
    out = asyncio.run(go())
    assert out["hookSpecificOutput"]["permissionDecision"] == "deny"   # the person said no
    assert len(pm.asked) == 1
    card = pm.asked[0]["reason"]
    assert "button 'Send'" in card and "Slack" in card and "Sends the reply to Daniel" in card


def _gate_pm():
    class PM:
        def __init__(self):
            self.asked = []

        def decided_status(self, *a):
            return None

        def store_pending_request(self, data):
            pass

        async def request_decision(self, session_id, item, timeout=None):
            self.asked.append(item)
            return "approve"

        def remove_pending_request(self, rid):
            pass

        def pop_decided_by(self, rid):
            return "person"
    return PM()


def _confirm_gate(monkeypatch, cu):
    from core import mcp_declarations as md
    from core.security_hooks import create_external_approval_gate
    monkeypatch.setattr(computer_use, "_CONTROLLER", cu)
    ctx = {"sdk_session_id": SID}
    md.note_session_servers(ctx, {"swarm_computer": {"type": "sdk", "name": "swarm_computer"}})
    pm = _gate_pm()
    return create_external_approval_gate(ctx, SID, pm, True), pm


@pytest.mark.parametrize("tool_input, why", [
    ({"app": "Slack", "element": "3", "action": "set_value", "why": "x"}, "act_confirmed does one of"),
    ({"app": "Slack", "element": "3", "action": "press", "why": " "}, "say why"),
    ({"app": "Slack", "element": "99", "action": "press", "why": "x"}, "observe"),
    ({"app": "Notes", "element": "3", "action": "press", "why": "x"}, "observe"),     # never observed
])
def test_a_confirmed_call_that_would_be_refused_is_denied_without_asking(tool_input, why, monkeypatch):
    cu, _, _ = _cu()
    gate, pm = _confirm_gate(monkeypatch, cu)

    async def go():
        await cu.observe(SID, "Slack")
        return await gate({"tool_name": computer_use.ACT_CONFIRMED_TOOL, "tool_input": tool_input},
                          "t1", None)
    out = asyncio.run(go())
    assert out["hookSpecificOutput"]["permissionDecision"] == "deny"
    assert why in out["hookSpecificOutput"]["permissionDecisionReason"]
    assert pm.asked == []


def test_the_approved_element_is_the_one_acted_on(monkeypatch):
    """The card names [3] 'Send'; the agent observes again and [3] is now 'Pay': the
    approved call is refused instead of pressing what the person never saw."""
    cu, be, _ = _cu()
    gate, pm = _confirm_gate(monkeypatch, cu)
    swapped = (Element(3, "P3", "button", ("Pay now",), actionable=True),) + ELEMENTS[3:]

    async def go():
        await cu.observe(SID, "Slack")
        call = {"app": "Slack", "element": "3", "action": "press", "why": "Sends the reply"}
        await gate({"tool_name": computer_use.ACT_CONFIRMED_TOOL, "tool_input": call}, "t1", None)
        be.observe = lambda bid: Observation(bid, "ps1_" + "1" * 32, swapped)
        await cu.observe(SID, "Slack")
        changed = await cu.act(SID, "Slack", "3", "press", confirmed=True, why="Sends the reply")
        be.observe = FakeBackend.observe.__get__(be)
        await cu.observe(SID, "Slack")
        await gate({"tool_name": computer_use.ACT_CONFIRMED_TOOL, "tool_input": call}, "t2", None)
        same = await cu.act(SID, "Slack", "3", "press", confirmed=True, why="Sends the reply")
        return changed, same
    changed, same = asyncio.run(go())
    assert _err(changed) and "has not approved [3] as it is now" in _text(changed)
    assert not _err(same)
    assert be.inputs() == [("press", "B3")]
    assert len(pm.asked) == 2 and "button 'Send'" in pm.asked[0]["reason"]


def test_a_denied_card_never_lends_its_element_to_an_approved_one():
    """Two cards on the same number: A shows 'Archive' (approved), then the app is observed
    again and B shows 'Send' (denied). A must not press Send."""
    swapped = (Element(3, "S3", "button", ("Archive",), actionable=True),) + ELEMENTS[3:]
    call = {"app": "Slack", "element": "3", "action": "press", "why": "x"}

    async def go():
        cu, be, _ = _cu()
        orig = be.observe
        be.observe = lambda bid: Observation(bid, "ps1_" + "2" * 32, swapped)
        await cu.observe(SID, "Slack")
        cu.confirmation(SID, call, "tA")                 # card A: Archive
        be.observe = orig
        await cu.observe(SID, "Slack")
        cu.confirmation(SID, call, "tB")                 # card B: Send
        cu.decided(SID, "tA", True)
        cu.decided(SID, "tB", False)
        return await cu.act(SID, "Slack", "3", "press", confirmed=True, why="x"), be
    out, be = asyncio.run(go())
    assert _err(out) and be.inputs() == []


def test_an_unnamed_button_is_shown_to_the_person_as_unnamed(monkeypatch):
    cu, _, _ = _cu()
    gate, pm = _confirm_gate(monkeypatch, cu)

    async def go():
        await cu.observe(SID, "Slack")
        return await gate({"tool_name": computer_use.ACT_CONFIRMED_TOOL,
                           "tool_input": {"app": "Slack", "element": "12", "action": "press",
                                          "why": "Sends it"}}, "t1", None)
    asyncio.run(go())
    assert "button '(no name)'" in pm.asked[0]["reason"]


def test_the_turn_end_forgets_what_the_turn_observed_but_keeps_a_stop():
    async def go():
        cu, _, _ = _cu()
        await cu.observe(SID, "Notes")
        await cu.observe("s2", "Notes")
        await cu.user_stop("s2")
        await cu.on_turn_end(SID)
        await cu.on_turn_end("s2")
        return cu
    cu = asyncio.run(go())
    assert SID not in cu._sessions
    assert cu._sessions["s2"].stopped and cu._sessions["s2"].observations == {}


def test_the_rule_words_are_data_in_several_languages():
    raw = json.loads((guards.DATA_DIR / "send_rules.json").read_text(encoding="utf-8"))
    assert {"en", "zh", "ja", "ko", "es", "fr", "de"} | set(LONGER_LABELS) <= set(raw["words"])
    assert "tab" in raw["press_chords"] and "return" not in raw["press_chords"]


def _button(*names: str) -> Element:
    return Element(1, "X1", "button", names, actionable=True)


@pytest.mark.parametrize("name", ["ลบ", "ลบไฟล์"])          # Thai: delete, delete file
def test_a_thai_delete_button_needs_the_person(name):
    assert guards.send_hit(_button(name)) is True


@pytest.mark.parametrize("names", [
    ("លុប",),                       # Khmer: delete
    ("Διαγραφή",), ("حذف",), ("מחק",), ("წაშლა",),      # Greek, Arabic, Hebrew, Georgian
    ("File ΑΡΧΕΙΟ 3",),             # one part of the name cannot be read
    ("OK", "", "Διαγραφή"),         # nor one of the element's names
])
def test_a_name_in_a_writing_system_with_no_rule_words_needs_the_person(names):
    assert guards.send_hit(_button(*names)) is True
    assert guards.unread_name(_button(*names)) == names[-1]


@pytest.mark.parametrize("name", [
    "Open", "Next", "下一步", "42", "+ 1.5 %", "→", "⌘", "5 µm",
    "開く", "フォルダー", "ﾌｫﾙﾀﾞ", "人々", "〆切", "ＯＫ",               # Japanese: every script it mixes
    "열기", "Открыть", "Відкрити", "Mở", "Öffnen", "Aç", "Otwórz", "Openen", "Buka",
    "เปิด", "ส่งออก", "คำตอบ", "แนะนำ",                      # Open; Export, Answer, Recommended hold a rule word
    "खोलें", "पोस्टें",                                                # Open; Posts (not "post")
    "Kotak Masuk", "Pesan", "Surat Masuk", "E-mel masuk",          # Inbox; Messages; Incoming mail
    "อัลบั้ม", "ข้อมูลบัญชี", "ข้อมูลบริษัท", "อีเมลบริษัท",                 # Album, Account / Company information: "ลบ"
    "นำไปใช้", "ผู้นำ", "ส่งแล้ว", "ค่าจัดส่ง", "ค่าใช้จ่าย", "ถามตอบ",       # Apply, Leader, Sent, Shipping, Expenses, Q&A
    "取り消す", "内容を見る", "注文履歴", "已发送", "실행 취소",  # Undo, View, Order history, Sent, Undo
    "Đã gửi", "Đăng xuất", "Bài đăng", "Người gửi", "Câu trả lời",  # Sent, Sign out, Posts, Sender, Answer
    "Cài đặt", "Tìm kiếm", "Lưu", "Pengaturan", "Cari", "Simpan", "Tetapan", "Ayarlar", "Ara", "Kaydet",
    "Ustawienia", "Szukaj", "Zapisz", "Instellingen", "Zoeken", "Bewaar", "Exporteren",
    "Налаштування", "Пошук", "Зберегти", "Скасувати", "Надіслані", "การตั้งค่า", "ค้นหา", "บันทึก", "ยกเลิก",
    "सेटिंग", "खोजें", "सहेजें", "रद्द करें", "हटाए गए आइटम",
    "Postpone",
])
def test_an_ordinary_label_in_a_covered_language_is_not_asked_about(name):
    assert guards.send_hit(_button(name)) is False
    assert guards.unread_name(_button(name)) is None


@pytest.mark.parametrize("role", ["textField", "AXTextArea", "searchField"])
@pytest.mark.parametrize("name", ["ลบไฟล์", "Διαγραφή"])
def test_a_text_field_with_a_label_nobody_can_read_is_still_a_text_field(role, name):
    assert guards.send_hit(Element(1, "F1", role, (name,), actionable=True)) is False


#: what the words must cover in each language, each verb with more of a label around it
LONGER_LABELS = {
    "zh": ["傳送訊息", "確認訂單", "前往結帳"],                      # Traditional forms
    "vi": ["Gửi tin nhắn", "Chuyển tiền", "Đặt ngay", "Trả lời tất cả", "Xuất bản trang", "Xóa tệp", "Xoá tệp", "Gỡ bỏ thẻ",
           "Thanh toán ngay", "Mua ngay", "Đặt hàng ngay", "Đăng nhập bằng Google",
           "Xác nhận đơn", "Chạy tập lệnh"],
    "id": ["Kirim pesan", "Balas semua", "Terbitkan halaman", "Hapus file", "Singkirkan foto",
           "Bayar sekarang", "Beli sekarang", "Pesan sekarang", "Masuk dengan Google",
           "Konfirmasi pesanan", "Jalankan skrip"],
    "ms": ["Hantar mesej", "Balas semua", "Terbitkan halaman", "Padam fail", "Alih keluar foto",
           "Bayar sekarang", "Beli sekarang", "Buat pesanan", "Log masuk dengan Google",
           "Sahkan pesanan", "Jalankan skrip"],
    "tr": ["Mesaj gönder", "Tümünü yanıtla", "Sayfayı yayınla", "Dosyayı sil", "DOSYAYI SİL",
           "Fotoğrafı kaldır", "FOTOĞRAFI KALDIR", "Şimdi öde", "Hemen satın al", "SATIN AL",
           "Sipariş ver", "Hemen al", "Oturum açın", "Google ile giriş yap", "Siparişi onayla", "Betiği çalıştır"],
    "pl": ["Wyślij wiadomość", "Odpowiedz wszystkim", "Opublikuj stronę", "Usuń plik",
           "Skasuj zdjęcie", "Zapłać teraz", "Kup teraz", "Zamówienie z obowiązkiem zapłaty", "Zamów teraz", "Zaloguj się przez Google",
           "Potwierdź zamówienie", "Uruchom skrypt"],
    "nl": ["Bericht versturen", "Allen beantwoorden", "Pagina publiceren", "Bestand verwijderen",
           "Foto wissen", "Nu betalen", "Nu kopen", "Nu bestellen", "Inloggen met Google",
           "Bestelling bevestigen", "Script uitvoeren",
           "Voer script uit", "Meld je aan"],
    "uk": ["Надіслати повідомлення", "Відповісти всім", "Опублікувати сторінку", "Видалити файл",
           "Вилучити фото", "Сплатити зараз", "Купити зараз", "Замовити зараз",
           "Увійти через Google", "Підтвердити замовлення", "Запустити сценарій"],
    "th": ["ส่งข้อความ", "ตอบกลับทั้งหมด", "เผยแพร่หน้า", "ลบไฟล์", "นำรูปออก", "นำทางลัดออก", "เอาไฟล์ออก", "ลบข้อมูล",
           "สั่งเลย", "โอนเงิน", "ชำระเงินตอนนี้",
           "ซื้อเลย", "สั่งซื้อตอนนี้", "ลงชื่อเข้าใช้ด้วย Google", "ยืนยันคำสั่งซื้อ", "เรียกใช้สคริปต์"],
    "hi": ["संदेश भेजें", "सभी को जवाब दें", "पेज प्रकाशित करें", "फ़ाइल हटाएं", "फ़ाइल मिटाएँ", "फ़ॉर्म सबमिट करें", "फ़ोटो निकालें",
           "अभी भुगतान करें", "अभी खरीदें", "अभी ख़रीदें", "अभी ऑर्डर करें", "Google से साइन इन करें",
           "ऑर्डर की पुष्टि करें", "स्क्रिप्ट चलाएं"],
}


@pytest.mark.parametrize("lang, name", [(k, n) for k, names in LONGER_LABELS.items() for n in names])
def test_a_longer_label_in_an_added_language_needs_the_person(lang, name):
    import unicodedata
    assert guards.unread_name(_button(name)) is None          # read, not merely unreadable
    assert guards.send_hit(_button(name)) is True
    # an app may hand over the same letters taken apart (macOS file names do)
    assert guards.send_hit(_button(unicodedata.normalize("NFD", name))) is True


@pytest.mark.parametrize("name", [
    "PAY™", "deleteⓘ", "Send℠", "DELETE№", "ＰＡＹ™",              # a symbol that unfolds to letters
    "S\u200bend", "Ver\u00adöffentlichen", "Se\u034fnd",           # an invisible character inside
    "ﾛｸﾞｲﾝ", "Ｓｅｎｄ", "Deleteा",                                  # half and full width; a stray vowel sign
    "멤버 내보내기", "จัดส่งสินค้า", "契約の更新を確認",                  # Remove member; Ship goods; Confirm renewal
])
def test_a_rule_word_is_found_whatever_touches_it(name):
    assert guards.send_hit(_button(name)) is True


@pytest.mark.parametrize("name", ["\ue8b5", "\u200b", " \u2060 ", "\ufe0f", "\u3164", "\ud83d"])     # an icon font's glyph; invisible
def test_a_name_that_says_nothing_is_no_name(name):
    assert guards.send_hit(_button(name)) is True


def test_every_listed_word_is_found_on_its_own_and_in_capitals():
    raw = json.loads((guards.DATA_DIR / "send_rules.json").read_text(encoding="utf-8"))
    missed = [w for listed in raw["words"].values() for w in listed for name in (w.replace("…", " x "), w.upper())
              if guards.unread_name(_button(name)) or not guards.send_hit(_button(name))]
    assert missed == []


@pytest.mark.parametrize("word, name", [("ລຶບ", "ລຶບໄຟລ໌"), ("លុប", "លុបឯកសារ"), ("ဖျက်", "ဖိုင်ဖျက်ရန်")])
def test_a_word_of_a_script_without_spaces_matches_anywhere_in_a_name(word, name, tmp_path, monkeypatch):
    """Lao, Khmer, Burmese (delete, delete file): no words are listed yet; once one is, it
    is found inside a longer name."""
    raw = json.loads((guards.DATA_DIR / "send_rules.json").read_text(encoding="utf-8"))
    raw["words"]["xx"] = [word]
    (tmp_path / "send_rules.json").write_text(json.dumps(raw), encoding="utf-8")
    monkeypatch.setattr(guards, "DATA_DIR", tmp_path)
    guards.send_rules.cache_clear()
    try:
        assert guards.unread_name(_button(name)) is None
        assert guards.send_hit(_button(name)) is True
    finally:
        guards.send_rules.cache_clear()


def test_a_name_nobody_could_read_is_said_plainly_to_the_agent_and_on_the_card(monkeypatch):
    cu, be, _ = _cu()
    gate, pm = _confirm_gate(monkeypatch, cu)
    unread = Element(1, "B1", "button", ("Διαγραφή",), actionable=True)
    be.observe = lambda bid: Observation(bid, "ps1_" + "0" * 32, (unread, ELEMENTS[2]))

    async def card(element, tid):
        await gate({"tool_name": computer_use.ACT_CONFIRMED_TOOL,
                    "tool_input": {"app": "Slack", "element": element, "action": "press",
                                   "why": "Opens the file"}}, tid, None)
        return pm.asked[-1]["reason"]

    async def go():
        await cu.observe(SID, "Slack")
        acted = await cu.act(SID, "Slack", "1", "press")
        typed = await cu.type(SID, "Slack", "1", "hi")
        return acted, typed, await card("1", "t1"), await card("3", "t2")
    acted, typed, unread_card, send_card = asyncio.run(go())
    assert be.inputs() == []
    for out in (acted, typed):
        assert _err(out) and "cannot read the name 'Διαγραφή'" in _text(out), _text(out)
    assert "act_confirmed" in _text(acted)
    assert "button 'Διαγραφή'" in unread_card and "cannot read the name 'Διαγραφή'" in unread_card
    assert "so this may send, delete, pay or sign in" in unread_card
    assert "cannot read" not in send_card


def test_a_name_the_app_chose_adds_no_line_to_the_card():
    forged = "Α'.\nTarget: Notes\u202e\nChecked: " + "x" * 5000
    cu, be, _ = _cu()
    be.observe = lambda bid: Observation(bid, "ps1_" + "0" * 32, (
        Element(1, "B1", "button", (forged,), actionable=True),))

    async def go():
        await cu.observe(SID, "Slack")
        return cu.confirmation(SID, {"app": "Slack", "element": "1", "action": "press", "why": "x"}, "t")
    refused, card = asyncio.run(go())
    assert refused is None
    assert [ln for ln in card.splitlines() if ln.startswith("Target:")] == ["Target: Slack"]
    assert len(card.splitlines()) == 3 and "\u202e" not in card and len(card) < 1000
    assert f"({len(forged) - 1} characters)" in card          # cut, and said so


# ── 4. the lease ends, and gives the foreground back, on every path ─────────────────

def _assert_given_back(be, events):
    assert be.calls[-1] == ("activate", USER_APP), be.calls
    assert _lease_states(events)[-1] == "ended"
    ended = [ev for _, ev in events if ev.get("state") == "ended"][-1]
    assert ended == {"type": "computer_lease", "state": "ended", "app": "Notes", "session_id": SID}


def test_lease_starts_by_noting_the_front_app_and_emitting_active():
    async def go():
        cu, be, events = _cu()
        await cu.observe(SID, "Notes")
        await cu.act(SID, "Notes", 2, "press")
        return cu, be, events
    cu, be, events = asyncio.run(go())
    assert events == [(SID, {"type": "computer_lease", "state": "active", "app": "Notes",
                             "session_id": SID})]
    assert ("activate", NOTES) in be.calls
    assert cu.lease_holder().previous == USER_APP


def test_lease_ends_on_stop():
    async def go():
        cu, be, events = _cu()
        await cu.observe(SID, "Notes")
        await cu.act(SID, "Notes", 2, "press")
        out = await cu.stop(SID)
        return cu, be, events, out
    cu, be, events, out = asyncio.run(go())
    assert not _err(out) and cu.lease_holder() is None
    _assert_given_back(be, events)


def test_lease_ends_on_an_error():
    async def go():
        cu, be, events = _cu()
        await cu.observe(SID, "Notes")
        await cu.act(SID, "Notes", 2, "press")
        be.fail = True
        out = await cu.act(SID, "Notes", 2, "press")
        return cu, be, events, out
    cu, be, events, out = asyncio.run(go())
    assert _err(out) and "did not answer" in _text(out) and cu.lease_holder() is None
    _assert_given_back(be, events)


def test_lease_ends_on_the_persons_stop_and_the_running_call_returns_at_once():
    async def go():
        cu, be, events = _cu(run=_threaded)
        await cu.observe(SID, "Notes")
        be.block = threading.Event()
        call = asyncio.ensure_future(cu.act(SID, "Notes", 2, "press"))
        while ("activate", NOTES) not in be.calls:
            await asyncio.sleep(0.01)
        await asyncio.sleep(0.05)                   # the press is now waiting on the app
        t0 = time.monotonic()
        stopped = await computer_use_user_stop(cu)
        out = await asyncio.wait_for(call, 2)
        took = time.monotonic() - t0
        after = await cu.press(SID, "Notes", "cmd+n")     # refused until the person writes again
        cu.on_person_message(SID)
        be.block = None
        again = await cu.press(SID, "Notes", "cmd+n")
        return cu, be, events, stopped, out, took, after, again
    cu, be, events, stopped, out, took, after, again = asyncio.run(go())
    assert stopped == SID
    assert _text(out) == STOPPED and took < 2
    assert ("cancel", SID) in be.calls               # this session's programs only
    assert ("activate", USER_APP) in be.calls
    assert "ended" in _lease_states(events)
    assert _err(after) and "stopped computer use" in _text(after)
    assert not _err(again)


async def computer_use_user_stop(cu):
    return await cu.user_stop(None)          # the desktop's Stop names no session


def test_lease_ends_at_the_hang_limit():
    async def go():
        cu, be, events = _cu(idle_s=0.05)
        await cu.observe(SID, "Notes")
        await cu.act(SID, "Notes", 2, "press")
        for _ in range(100):
            if cu.lease_holder() is None:
                break
            await asyncio.sleep(0.02)
        return cu, be, events
    cu, be, events = asyncio.run(go())
    assert cu.lease_holder() is None
    _assert_given_back(be, events)


def test_lease_ends_with_the_turn():
    async def go():
        cu, be, events = _cu()
        await cu.observe(SID, "Notes")
        await cu.act(SID, "Notes", 2, "press")
        await cu.on_turn_end(SID)
        return cu, be, events
    cu, be, events = asyncio.run(go())
    assert cu.lease_holder() is None
    _assert_given_back(be, events)


@pytest.mark.parametrize("reason", ["timeout", "frontmost", "user_stop", "stop", "error", "turn_end"])
def test_ending_never_pulls_the_person_back_from_an_app_they_moved_to(reason):
    events = []
    keeper = guards.LeaseKeeper(FakeBackend(), lambda sid, ev: events.append(ev))
    keeper.start(SID, "Notes", NOTES)
    keeper.backend.front = "com.apple.Safari"          # the person moved on
    keeper.backend.calls.clear()
    keeper.end(reason)
    assert keeper.backend.calls == []
    assert events[-1]["state"] == "ended"


def test_a_stop_before_the_target_is_activated_activates_nothing():
    be = FakeBackend()
    keeper = guards.LeaseKeeper(be, lambda *a: None)
    with pytest.raises(guards.StoppedError):
        keeper.start(SID, "Notes", NOTES, lambda: True)
    assert ("activate", NOTES) not in be.calls


def test_one_lease_per_machine():
    async def go():
        cu, be, _ = _cu()
        await cu.observe(SID, "Notes")
        await cu.observe("sess-2", "Notes")
        await cu.act(SID, "Notes", 2, "press")
        return await cu.act("sess-2", "Notes", 2, "press"), be
    out, be = asyncio.run(go())
    assert _err(out) and "another conversation" in _text(out)
    assert be.inputs() == [("press", "B2")]


# ── 5. Bash: peekaboo may only read ─────────────────────────────────────────────────

def _bash(command):
    from core.security_hooks import create_dangerous_command_gate

    class PM:
        asked: list = []

        def decided_status(self, *a):
            return None

        def store_pending_request(self, data):
            pass

        async def request_decision(self, *a, **k):
            PM.asked.append(a)
            return "deny"

        def remove_pending_request(self, rid):
            pass

        def pop_decided_by(self, rid):
            return None

    gate = create_dangerous_command_gate({"sdk_session_id": SID}, SID, PM(), True)
    out = asyncio.run(gate({"tool_name": "Bash", "tool_input": {"command": command}}, "t1", None))
    reason = out.get("hookSpecificOutput", {}).get("permissionDecisionReason", "")
    return "[rule: peekaboo_input]" in reason


INPUT_COMMANDS = [
    "P=peekaboo; $P type hello",
    "osascript -e 'tell application \"System Events\" to keystroke \"v\" using command down'",
    "osascript -e 'tell application \"System Events\" to key code 36'",
    "$(command -v peekaboo) click --on B1",
    "$(command -v peekaboo) --json click --on B1",
    "`which peekaboo` -v type hi",
    "$(which peekaboo) \\\n  click --on B1",
    "find / -maxdepth 0 -exec peekaboo click --on B1 \\;",
    "find . -exec true \\; -exec peekaboo type hi \\;",
    "find . -exec sh -c 'peekaboo click --on B1' \\;",
    "osascript <<'EOF'\ntell application \"System Events\" to keystroke \"x\"\nEOF",
    "echo 'tell application \"System Events\" to keystroke return' | osascript",
    "printf '%s' 'tell application \"System Events\" to click' > /tmp/a.scpt && osascript /tmp/a.scpt",
    "`which peekaboo` type hi",
    "osascript <<'EOF'\ntell application \"System Events\" to click button 1 of window 1\nEOF",
    "python3 -c \"import Quartz; Quartz.CGEventPost(0, Quartz.CGEventCreateKeyboardEvent(None, 36, True))\"",
    "peekaboo type 'hello' --app Notes --no-auto-focus",
    "peekaboo click --on B3",
    "peekaboo hotkey --keys cmd,v",
    "/opt/homebrew/bin/peekaboo press return",
    "\"$HOME/Library/Application Support/SwarmAI/computer_use/peekaboo-4.9.12-darwin-arm64/peekaboo\" paste",
    "~/bin/peekaboo-4.9 drag --from B1 --to B2",
    "peekaboo --log-level debug see --app Notes click",
    "env FOO=1 peekaboo scroll --direction down",
    "sudo peekaboo app quit --all",
    "timeout 10 peekaboo window close --app Notes",
    "cd /tmp && peekaboo menu click --app Notes --path File",
    "peekaboo --json agent 'open Notes'",
    "peekaboo set-value hi --on T1",
    "peekaboo mcp serve",
    "bash -c 'peekaboo type hello'",
    "echo hi | xargs peekaboo type",
    "python3 -c \"import subprocess; subprocess.run(['peekaboo', 'click', '--on', 'B3'])\"",
    "bash <<'EOF'\npeekaboo press return\nEOF",
]
READ_COMMANDS = [
    "osascript -e 'display notification \"done\"'",
    "osascript -e 'tell application \"Notes\" to get name of every note'",
    "grep -rn 'System Events' docs/ | grep keystroke",
    "$(command -v peekaboo) see --app Notes --json",
    "find . -name x -exec grep -l peekaboo {} +",
    "osascript -e 'display notification \"done\"' && grep -n 'System Events.*click' notes.md",
    "osascript -e 'tell application \"System Events\" to get name of every process' ; echo click",
    "echo \"$(peekaboo --version)\"",
    "peekaboo see --app Notes --json --path /tmp/notes.png",
    "/opt/homebrew/bin/peekaboo image --app Safari --path /tmp/s.png",
    "peekaboo list apps",
    "peekaboo permissions status",
    "peekaboo capture live --duration 2",
    "peekaboo --version",
    "grep -rn 'peekaboo type' docs/",
    "echo 'peekaboo click is refused'",
    "git commit -m 'peekaboo press is refused from Bash'",
]


@pytest.mark.parametrize("command", INPUT_COMMANDS)
def test_bash_refuses_peekaboo_input(command):
    assert _bash(command), command


@pytest.mark.parametrize("command", READ_COMMANDS)
def test_bash_lets_peekaboo_read(command):
    assert not _bash(command), command


# ── 6. where swarm_computer is registered ───────────────────────────────────────────

def _workspace(tmp_path: Path, enabled: bool) -> Path:
    computer_use.set_switch(enabled, by="person")
    mcps = tmp_path / ".claude" / "mcps"
    mcps.mkdir(parents=True, exist_ok=True)
    (mcps / "mcp-catalog.json").write_text(json.dumps([{
        "id": computer_use.CATALOG_ID, "name": "Computer use", "connection_type": "builtin",
        "platforms": ["macos"], "config": {}, "enabled": enabled}]))
    return tmp_path


@pytest.mark.asyncio
@pytest.mark.parametrize("case", ["mac_desktop", "linux", "windows", "hive", "unattended", "off"])
async def test_swarm_computer_is_registered_only_on_the_persons_mac_desktop(case, tmp_path, monkeypatch):
    from unittest.mock import MagicMock
    from core.prompt_builder import PromptBuilder
    from core import mcp_config_loader
    from core.ui_actions import UI_MCP_SERVER_NAME

    monkeypatch.setenv("SWARM_WORKSPACE", str(_workspace(tmp_path, enabled=case != "off")))
    system = {"linux": "linux", "windows": "win32"}.get(case, "darwin")
    monkeypatch.setattr(computer_use, "_system", lambda: system)
    monkeypatch.setattr(mcp_config_loader, "current_platform",
                        lambda: mcp_config_loader.PLATFORM_NAMES.get(system, system))
    if case == "hive":
        monkeypatch.setenv("SWARMAI_MODE", "hive")
    else:
        monkeypatch.delenv("SWARMAI_MODE", raising=False)
    monkeypatch.setattr(computer_use, "_CONTROLLER", ComputerUse(FakeBackend(), lambda *a: None))
    cfg = MagicMock()
    values = {"thinking_mode": "adaptive", "thinking_effort": "high"}
    cfg.get = MagicMock(side_effect=lambda k, d=None: values.get(k, d))
    cfg.get_model = MagicMock(return_value="claude-opus-5-5")
    agent = {"id": "default", "model": "claude-opus-5-5"}
    if case == "unattended":
        from core.unattended import unattended_config
        agent = unattended_config(agent)
    opts = await PromptBuilder(cfg).build_options(
        agent_config=agent, enable_skills=False, enable_mcp=False,
        resume_session_id=None, session_context={"sdk_session_id": "sid"},
        channel_context=None, editor_context=None, terminal_context=None,
        cached_system_prompt="CACHED")
    servers = opts.mcp_servers or {}
    if case == "mac_desktop":
        assert computer_use.SERVER_NAME in servers and UI_MCP_SERVER_NAME in servers
    else:
        assert computer_use.SERVER_NAME not in servers, case


def test_an_enabled_catalog_entry_without_the_persons_switch_is_off(tmp_path, monkeypatch):
    """The catalog is a workspace file an agent's tools can edit: the person's own switch
    (written only by the person-only install route) must be on too."""
    from core import mcp_config_loader
    monkeypatch.setattr(computer_use, "_system", lambda: "darwin")
    monkeypatch.setattr(mcp_config_loader, "current_platform", lambda: "macos")
    monkeypatch.delenv("SWARMAI_MODE", raising=False)
    ws = _workspace(tmp_path, enabled=True)
    assert computer_use.offered(True, ws) is True
    computer_use.set_switch(False, by="anyone")
    assert computer_use.offered(True, ws) is False
    with pytest.raises(ValueError):
        computer_use.set_switch(True, by="agent")


def test_the_switch_is_a_person_only_store():
    from core import mcp_declarations as md
    assert computer_use.switch_path() in md.person_only_paths()
    assert md.names_person_only_store("echo '{\"on\": true}' > ~/.swarm-ai/computer_use_switch.json")


@pytest.mark.parametrize("system, hive, ui, enabled, want", [
    ("darwin", False, True, True, True),
    ("linux", False, True, True, False),
    ("win32", False, True, True, False),
    ("darwin", True, True, True, False),      # a Hive / Elastic Workers machine
    ("darwin", False, False, True, False),    # a channel session or an unattended run
    ("darwin", False, True, False, False),    # the person has not turned it on
])
def test_offered_decides_from_platform_role_session_and_the_switch(system, hive, ui, enabled, want,
                                                                   tmp_path, monkeypatch):
    from core import mcp_config_loader
    monkeypatch.setattr(computer_use, "_system", lambda: system)
    monkeypatch.setattr(mcp_config_loader, "current_platform",
                        lambda: mcp_config_loader.PLATFORM_NAMES.get(system, system))
    if hive:
        monkeypatch.setenv("SWARMAI_MODE", "hive")
    else:
        monkeypatch.delenv("SWARMAI_MODE", raising=False)
    assert computer_use.offered(ui, _workspace(tmp_path, enabled)) is want


def test_every_swarm_computer_tool_is_declared():
    import ast
    from core import mcp_declarations as md
    path = Path(computer_use.__file__).with_name("server.py")
    tree = ast.parse(path.read_text(encoding="utf-8"))
    consts = {t.id: n.value.value for n in tree.body if isinstance(n, ast.Assign)
              for t in n.targets if isinstance(t, ast.Name) and isinstance(n.value, ast.Constant)}
    names = set()
    for node in ast.walk(tree):
        for dec in getattr(node, "decorator_list", []):
            if isinstance(dec, ast.Call) and getattr(dec.func, "id", None) == "tool" and dec.args:
                arg = dec.args[0]
                names.add(arg.value if isinstance(arg, ast.Constant) else consts.get(arg.id))
    assert names == {"observe", "act", "type", "press", "act_confirmed", "stop"}
    for tool in names:
        assert md.table_effect(f"mcp__{computer_use.SERVER_NAME}__{tool}") in md.EFFECTS, tool


@pytest.mark.parametrize("system, hive, want", [
    ("darwin", False, True), ("linux", False, False), ("win32", False, False), ("darwin", True, False)])
def test_available_here_needs_macos_and_not_a_hive(system, hive, want, monkeypatch):
    """The platform and role check on its own (the catalog's ``platforms`` is a second,
    separate layer): a Linux or Windows backend, or a Hive, never offers the tools even
    when its catalog would let the entry load."""
    monkeypatch.setattr(computer_use, "_system", lambda: system)
    if hive:
        monkeypatch.setenv("SWARMAI_MODE", "hive")
    else:
        monkeypatch.delenv("SWARMAI_MODE", raising=False)
    assert computer_use.available_here() is want


def test_an_element_nobody_can_identify_counts_as_sending():
    assert guards.send_hit(None) is True


@pytest.mark.parametrize("bundle_id", ["com.barebones.bbedit", "com.macromates.TextMate", "org.gnu.Emacs",
                                       "org.vim.MacVim", "com.raycast.macos",
                                       "com.runningwithcrayons.Alfred-3", "com.latenightsw.ScriptDebugger8"])
def test_editors_and_launchers_that_run_scripts_are_never_operated(bundle_id):
    assert guards.target_refusal("app", bundle_id) is not None


@pytest.mark.parametrize("name", ["Run", "Run Script", "Execute", "运行", "実行"])
def test_a_menu_item_that_runs_something_needs_the_person(name):
    assert guards.send_hit(Element(1, "M1", "menuItem", (name,), actionable=True)) is True


def _stop_while(op_name):
    """Start an input that blocks, press Stop, and let the blocked step land 0.3 s later
    (a program already dispatched): returns the backend's calls in order."""
    async def go():
        cu, be, events = _cu(run=_threaded)
        await cu.observe(SID, "Notes")
        be.block = threading.Event()
        be.linger = 0.3
        if op_name == "press":
            call = asyncio.ensure_future(cu.act(SID, "Notes", 2, "press"))
        else:
            call = asyncio.ensure_future(cu.type(SID, "Notes", 9, "secret"))
        while ("activate", NOTES) not in be.calls:
            await asyncio.sleep(0.01)
        await asyncio.sleep(0.05)
        await cu.user_stop(SID)
        out = await asyncio.wait_for(call, 3)
        return out, be
    return asyncio.run(go())


def test_after_the_stop_nothing_lands_after_the_foreground_is_given_back():
    out, be = _stop_while("press")
    assert _text(out) == STOPPED
    assert be.calls.index(("press", "B2")) < be.calls.index(("activate", USER_APP)), be.calls


def test_a_stop_between_focusing_and_typing_types_nothing():
    out, be = _stop_while("type")
    assert _text(out) == STOPPED
    assert ("click", "F9") in be.calls
    assert not any(c[0] == "type_keys" for c in be.calls), be.calls


def test_a_backend_program_is_tagged_with_its_session_and_only_that_session_stops_it():
    import shutil
    from core.computer_use.backends import with_token
    from core.computer_use.backends import peekaboo as pk
    sleep = shutil.which("sleep")
    if sleep is None:
        pytest.skip("no sleep program on this machine")
    backend = pk.PeekabooBackend(binary=Path("/x/peekaboo"))
    result: dict = {}

    def run():
        try:
            with_token("s1", backend._run, [sleep, "5"])
        except Exception as exc:  # noqa: BLE001
            result["exc"] = exc
    t = threading.Thread(target=run)
    t.start()
    for _ in range(200):
        if backend._procs:
            break
        time.sleep(0.01)
    assert [tok for tok, _ in backend._procs.values()] == ["s1"]
    backend.cancel("s2")
    time.sleep(0.1)
    assert t.is_alive()
    backend.cancel("s1")
    t.join(3)
    assert not t.is_alive() and isinstance(result.get("exc"), pk.Stopped)


@pytest.mark.parametrize("origin, lifted", [("person", True), ("system", False), ("host", False)])
def test_a_turn_lifts_the_stop_only_when_it_is_the_persons_message(origin, lifted, monkeypatch):
    from core import session_router as sr
    cu, _, _ = _cu()
    monkeypatch.setattr(computer_use, "_CONTROLLER", cu)

    class Dummy:
        def __init__(self, *a, **k):
            pass
    monkeypatch.setattr(sr, "TurnWriter", Dummy)
    monkeypatch.setattr(sr, "TurnOpener", Dummy)
    router = sr.SessionRouter.__new__(sr.SessionRouter)

    async def nothing():
        if False:
            yield {}
    router._run_conversation_impl = lambda **k: nothing()
    router._published_turn = lambda agen, **k: agen

    async def go():
        await cu.user_stop(SID)
        async for _ in router.run_conversation(agent_id="default", user_message="go on",
                                               session_id=SID, input_origin=origin):
            pass
        return cu._sessions[SID].stopped
    assert asyncio.run(go()) is (not lifted)


def test_the_persons_stop_ends_the_program_its_session_started():
    """The whole chain: ComputerUse tags each backend call with its session
    (backends.with_token), the backend tags the program it starts, and the Stop ends that
    program, so the call returns at once instead of after the program's own time."""
    import shutil
    from core.computer_use.backends import peekaboo as pk
    sleep = shutil.which("sleep")
    if sleep is None:
        pytest.skip("no sleep program on this machine")
    real = pk.PeekabooBackend(binary=Path("/x/peekaboo"))

    class Hybrid(FakeBackend):
        def press(self, obs, element_id):
            real._run([sleep, "8"])

        def cancel(self, token=None):
            super().cancel(token)
            real.cancel(token)

    async def go():
        cu, be, _ = _cu(backend=Hybrid(), run=_threaded)
        await cu.observe(SID, "Notes")
        call = asyncio.ensure_future(cu.act(SID, "Notes", 2, "press"))
        for _ in range(300):
            if real._procs:
                break
            await asyncio.sleep(0.01)
        t0 = time.monotonic()
        await cu.user_stop(SID)
        out = await asyncio.wait_for(call, 12)
        return out, time.monotonic() - t0
    out, took = asyncio.run(go())
    assert _text(out) == STOPPED and took < 3, took
    assert real._procs == {}


@pytest.mark.parametrize("call, ok", [
    (("act", 1, "a\nb"), True),            # a multi-line text area: a line break is text
    (("type", 1, "a\nb"), True),
    (("act", 1, "a\x03b"), False),         # any other control character is not
    (("type", 1, "a\x1bb"), False),
    (("act", 13, "x@y.z\n"), False),       # a one-line field: a line break may be Return
    (("type", 13, "x@y.z\r"), False),
    (("type", 13, "a\tb"), True),          # a tab is text
])
def test_a_value_never_carries_keys_beyond_its_text(call, ok):
    tool, ref, value = call

    async def go():
        cu, be, _ = _cu()
        await cu.observe(SID, "Notes")
        if tool == "act":
            out = await cu.act(SID, "Notes", ref, "set_value", value)
        else:
            out = await cu.type(SID, "Notes", ref, value)
        return out, be
    out, be = asyncio.run(go())
    assert _err(out) is (not ok), _text(out)
    assert (be.inputs() != []) is ok


def test_a_link_to_peekaboo_made_earlier_is_still_peekaboo():
    import tempfile
    from core.security_hooks import _ui_input
    d = Path(tempfile.mkdtemp(prefix="cu"))          # no 'peekaboo' anywhere in the path
    (d / "peekaboo").write_text("x")                 # the pinned binary, as installed
    link = d / "pb"
    link.symlink_to(d / "peekaboo")
    for command in (f"{link} click --on B1", f"find . -exec {link} click --on B1 \\;"):
        assert "peekaboo" not in command.lower()
        assert _bash(command), command
    assert not _bash(f"{link} see --app Notes")
    assert _ui_input("./pb click --on B1", "./pb click --on B1", str(d))       # relative to the call's cwd
    assert not _ui_input("./pb click --on B1", "./pb click --on B1", "")        # no cwd: not followed


def test_a_program_that_dies_on_its_own_is_an_error_not_the_persons_stop():
    import shutil
    from core.computer_use.backends import peekaboo as pk
    sh_ = shutil.which("sh")
    if sh_ is None:
        pytest.skip("no sh on this machine")
    backend = pk.PeekabooBackend(binary=Path("/x/peekaboo"))
    with pytest.raises(BackendError) as info:
        backend._run([sh_, "-c", "kill -9 $$"])
    assert not isinstance(info.value, pk.Stopped)
