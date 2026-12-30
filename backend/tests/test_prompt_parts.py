"""The parts of what a chat's model is given (``core.prompt_parts``), recorded where each is
put in (design docs/design/2026-12-29-what-swarm-sees.md).

Driven through the real ``build_system_prompt`` on a real workspace and the real
``run_conversation`` with only the CLI scripted, so what is asserted is what a chat gets:

- a context file's part is, whole, what stands in the prompt; the total is the parts' sum
- a context file says how it is loaded, and one not given whole how big it is
- a core file that did not go in is named as such, with no tokens; so are the person's own
  files when the whole load failed
- the session context is given once and stays shown on later turns; a later copy replaces an
  earlier one, and a new first query replaces every section
- an attached terminal is recorded on a cold and on a warm turn, a queued message's too
- a message counts once it is written to the CLI: one that is refused, or whose turn ends
  before that, has given nothing
- a compaction and a process without the transcript take away what is not sent again
- the event names the parts without their texts
"""
from __future__ import annotations

import asyncio
import json
import uuid
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest

from core import prompt_parts as pp
from tests.test_prompt_cache_stability import SESSION_A, _build, _make_builder, _one_turn, _router_capturing


def _unit():
    from core.session_unit import SessionUnit
    return SessionUnit(session_id=f"parts-{uuid.uuid4()}", agent_id="default")


def sent_with(unit, parts, *, first_query=False):
    """A message that carries *parts*, made ready, admitted and written to the CLI."""
    pp.begin_turn(unit, pp.Carried(parts, first_query))
    pp.delivered(unit)


# ── what the prompt itself is made of ────────────────────────────────────────

def test_every_part_stands_whole_in_what_was_built(tmp_path):
    prompt, cfg = _build(tmp_path, SESSION_A)
    meta = cfg["_system_prompt_metadata"]
    parts = {p["id"]: p for p in meta["parts"]}
    assert {"soul", "agent", "swarmai", "identity", "steering", "evolution", "memory", "frame"} <= set(parts)
    assert parts["soul"]["file"] == "SOUL.md" and parts["soul"]["group"] == "works"
    assert parts["steering"]["group"] == "you" and parts["memory"]["group"] == "learned"
    for p in parts.values():
        if p["file"]:
            assert p["text"] in prompt and p["tokens"] > 0, p["id"]
    # nothing of the prompt is in no part
    left = prompt
    for p in parts.values():
        left = left.replace(p["text"], "") if p["file"] else left
    assert left.strip() and parts["frame"]["text"].startswith(left.strip())
    assert meta["window"] > 0 and "degraded" not in meta



# ── how each context file is loaded ──────────────────────────────────────────

def _file_facts(context_dir, exclude=None):
    from core.context_directory_loader import ContextDirectoryLoader
    from core.prompt_builder import _context_file_parts
    parts = _context_file_parts(ContextDirectoryLoader(context_dir), exclude)
    # the version is of its own test: another one after every write
    return {p["file"]: {**p, "facts": {k: v for k, v in p["facts"].items() if k != "version"}} for p in parts}


def test_a_context_file_says_how_it_is_loaded_and_how_big_it_is(tmp_path):
    from core.context_directory_loader import CONTEXT_FILES, ContextDirectoryLoader, on_demand
    from core.memory_injection import EVOLUTION_ONCE_SHOWN
    from tests.test_context_budget import _write_big_timeline
    from tests.test_evolution_prompt_form import HEAD, _once
    _build(tmp_path, SESSION_A)
    ctx = tmp_path / ".context"
    _write_big_timeline(ctx, 40)
    (ctx / "EVOLUTION.md").write_text(HEAD + "\n".join(_once(n) for n in range(1, 31)), encoding="utf-8")
    _, cfg = _build(tmp_path, SESSION_A)
    files = {p["file"]: {**p, "facts": dict(p["facts"])} for p in cfg["_system_prompt_metadata"]["parts"] if p["file"]}
    for name, p in files.items():
        st = (ctx / name).stat()
        assert p["facts"].pop("version") == f"{st.st_mtime_ns}:{st.st_size}", name
    assert set(files) == {spec.filename for spec in CONTEXT_FILES} and len(files) == 11
    size = {name: ContextDirectoryLoader.estimate_tokens((ctx / name).read_text(encoding="utf-8"))
            for name in ("EVOLUTION.md", "TIMELINE.md")}
    assert files["EVOLUTION.md"]["facts"] == {
        "load": "rules", "titles": EVOLUTION_ONCE_SHOWN, "file_tokens": size["EVOLUTION.md"]}
    assert files["TIMELINE.md"]["facts"] == {"load": "summaries", "file_tokens": size["TIMELINE.md"]}
    assert size["TIMELINE.md"] > 10 * files["TIMELINE.md"]["tokens"]
    for name in set(files) - set(size):
        later = on_demand((ctx / name).read_text(encoding="utf-8"))[1]
        assert files[name]["facts"].pop("load") == ("part" if later else "whole"), name
        assert ("file_tokens" in files[name]["facts"]) == bool(later), name


def test_corrections_with_no_entry_yet_are_whole_and_shared_rules_are_not(tmp_path):
    from core.context_directory_loader import (
        CHANNEL_SECTION_END, CHANNEL_SECTION_MARKER, GROUP_CHANNEL_EXCLUDE)
    _build(tmp_path, SESSION_A)
    ctx = tmp_path / ".context"
    assert _file_facts(ctx)["EVOLUTION.md"]["facts"] == {"load": "whole"}
    # as many titles as there are, up to the limit
    from tests.test_evolution_prompt_form import HEAD, _once
    (ctx / "EVOLUTION.md").write_text(HEAD + "\n".join(_once(n) for n in range(1, 4)), encoding="utf-8")
    facts = _file_facts(ctx)["EVOLUTION.md"]["facts"]
    assert (facts["load"], facts["titles"]) == ("rules", 3)
    (ctx / "STEERING.md").write_text(
        f"My own rule.\n{CHANNEL_SECTION_MARKER}\nSay it briefly.\n{CHANNEL_SECTION_END}\n", encoding="utf-8")
    assert _file_facts(ctx)["STEERING.md"]["facts"] == {"load": "whole"}
    shared = _file_facts(ctx, set(GROUP_CHANNEL_EXCLUDE))
    assert "Say it briefly." in shared["STEERING.md"]["text"] and "My own" not in shared["STEERING.md"]["text"]
    assert shared["STEERING.md"]["facts"]["load"] == "shared" and shared["STEERING.md"]["facts"]["file_tokens"] > 0
    assert not set(GROUP_CHANNEL_EXCLUDE) & set(shared)


def test_the_size_of_a_file_is_worked_out_once_per_version(tmp_path):
    from core.context_directory_loader import ContextDirectoryLoader
    from tests.test_context_budget import _write_big_timeline
    _write_big_timeline(tmp_path, 40)
    path = tmp_path / "TIMELINE.md"
    real, seen = ContextDirectoryLoader.estimate_tokens, []

    def estimate(text):
        seen.append(text)
        return real(text)
    with patch.object(ContextDirectoryLoader, "estimate_tokens", staticmethod(estimate)):
        def whole():
            return sum(1 for text in seen if text == path.read_text(encoding="utf-8"))
        first = _file_facts(tmp_path)["TIMELINE.md"]["facts"]["file_tokens"]
        assert _file_facts(tmp_path)["TIMELINE.md"]["facts"]["file_tokens"] == first and whole() == 1
        path.write_text(path.read_text(encoding="utf-8") + "\n\n## Not injected\nmore words\n", encoding="utf-8")
        assert _file_facts(tmp_path)["TIMELINE.md"]["facts"]["file_tokens"] > first and whole() == 1


def test_a_file_written_since_it_went_in_is_said_to_have_changed(tmp_path):
    from core.context_directory_loader import ContextDirectoryLoader
    from core.prompt_builder import _context_file_parts
    for name in ("STEERING.md", "TOOLS.md", "USER.md"):
        (tmp_path / name).write_text("## Rules\n\nAsk first.\n", encoding="utf-8")
    given = [*_context_file_parts(ContextDirectoryLoader(tmp_path), None), pp.part("days", "D"), pp.missing_part("soul", file="SOUL.md")]
    assert pp.with_changes(given) == given                  # nothing was written: nothing is said
    (tmp_path / "STEERING.md").write_text("## Rules\n\nAsk first, and say why.\n", encoding="utf-8")
    (tmp_path / "USER.md").unlink()                         # it cannot be read: not said to have changed
    facts = {p["id"]: p["facts"] for p in pp.with_changes(given)}
    now = ContextDirectoryLoader.estimate_tokens((tmp_path / "STEERING.md").read_text(encoding="utf-8"))
    assert facts["steering"]["changed"] == 1 and facts["steering"]["now_tokens"] == now
    assert not any("changed" in facts[k] for k in ("tools", "user", "days", "soul"))
    assert not any("changed" in p["facts"] for p in given)  # what was recorded stays as it was


def test_what_the_prompt_is_assembled_from_costs_no_estimate(tmp_path):
    """Only the panel asks for the facts: the assembly itself never sizes a whole file."""
    from core.context_directory_loader import CONTEXT_FILES, ContextDirectoryLoader
    from tests.test_context_budget import _write_big_timeline
    _write_big_timeline(tmp_path, 40)
    spec = next(s for s in CONTEXT_FILES if s.filename == "TIMELINE.md")
    with patch.object(ContextDirectoryLoader, "_file_tokens", side_effect=AssertionError):
        assert ContextDirectoryLoader(tmp_path).render_section(spec)


def test_the_total_is_the_sum_of_the_parts(tmp_path):
    _, cfg = _build(tmp_path, SESSION_A)
    meta, unit = cfg["_system_prompt_metadata"], _unit()
    sent_with(unit, cfg["_session_context_parts"], first_query=True)
    before = meta["total_tokens"]
    pp.publish(meta, unit)
    assert meta["total_tokens"] == sum(p["tokens"] for p in meta["parts"]) > before
    pp.publish(meta, unit)                      # again: nothing piles up
    assert len({p["id"] for p in meta["parts"]}) == len(meta["parts"])


def test_the_session_sections_are_recorded_as_they_are_put_in(tmp_path):
    _, cfg = _build(tmp_path, SESSION_A)
    parts = {p["id"]: p for p in cfg["_session_context_parts"]}
    assert set(parts) == {"onboarding", "days", "north", "audit", "chats", "mcp"}
    assert all(p["text"] in cfg["_session_context_block"] and p["group"] == "chat" for p in parts.values())
    assert parts["chats"]["facts"] == {"count": 1} and parts["mcp"]["facts"] == {"count": 1}


def test_a_section_that_fails_is_no_part(tmp_path):
    from core.prompt_builder import PromptBuilder
    with patch.object(PromptBuilder, "format_deferred_mcp_section", side_effect=RuntimeError("boom")):
        _, cfg = _build(tmp_path, SESSION_A)
    assert "mcp" not in {p["id"] for p in cfg["_session_context_parts"]}


def _build_without(tmp_path, load):
    from core.context_directory_loader import ContextDirectoryLoader
    _build(tmp_path, SESSION_A)                 # seeds the workspace
    cfg: dict = {}
    with patch.object(ContextDirectoryLoader, "load_all", load):
        asyncio.run(_make_builder().build_system_prompt(agent_config=cfg, working_directory=str(tmp_path)))
    return cfg["_system_prompt_metadata"]


def test_a_core_file_that_did_not_go_in_is_named(tmp_path):
    from core.context_directory_loader import ContextDirectoryLoader
    real = ContextDirectoryLoader.load_all

    def without_soul(self, **kw):
        text = real(self, **kw)
        start = text.index("## Soul\n")
        return text[:start] + text[text.index("\n## Self-Portrait\n") + 1:]
    meta = _build_without(tmp_path, without_soul)
    parts = {p["id"]: p for p in meta["parts"]}
    assert "Soul" in meta["degraded"]
    assert parts["soul"]["missing"] and parts["soul"]["file"] == "SOUL.md"
    assert parts["soul"]["tokens"] == 0 and parts["soul"]["text"] == ""
    assert [p["id"] for p in meta["parts"] if p["missing"]] == ["soul"]
    assert meta["total_tokens"] == sum(p["tokens"] for p in parts.values() if not p["missing"])


@pytest.mark.parametrize("load", [
    lambda self, **kw: "[WARNING: Context loading failed.]",
    lambda self, **kw: (_ for _ in ()).throw(RuntimeError("disk")),
], ids=["the loader says so", "the loader raises"])
def test_when_nothing_loaded_no_file_is_shown_as_given(tmp_path, load):
    parts = {p["id"]: p for p in _build_without(tmp_path, load)["parts"]}
    assert all(p["missing"] for p in parts.values() if p["file"])
    assert {"soul", "agent", "steering", "memory"} <= set(parts) and not parts["frame"]["missing"]


# ── what the messages carry ──────────────────────────────────────────────────

def test_the_brains_two_blocks_are_one_part():
    unit = _unit()
    sent_with(unit, [pp.part("brain", "KNOWS", facts={"brain": "Demo"}), pp.part("brain", "WORKS", facts={"brain": "Demo"})])
    brain = pp.given(unit)["brain"]
    assert brain["text"] == "KNOWS\n\nWORKS" and brain["facts"] == {"brain": "Demo"}
    assert brain["tokens"] == pp.part("brain", brain["text"])["tokens"]


def test_a_new_first_query_replaces_every_session_section_and_only_those():
    unit = _unit()
    sent_with(unit, [pp.part("days", "D1"), pp.part("chats", "C1"), pp.part("looked", "L1")], first_query=True)
    sent_with(unit, [pp.part("days", "D2")], first_query=True)
    assert {k: p["text"] for k, p in pp.given(unit).items()} == {"days": "D2", "looked": "L1"}


def test_a_message_written_into_the_turn_is_kept_or_taken_back():
    unit = _unit()
    sent_with(unit, [pp.part("ui", "U1")])
    pp.give_steer(unit, "a", [pp.part("terminal", "T")])
    pp.give_steer(unit, "b", [pp.part("ui", "U2")])
    pp.take_back_steer(unit, "b")
    assert {k: p["text"] for k, p in pp.given(unit).items()} == {"ui": "U1", "terminal": "T"}
    sent_with(unit, [])                           # the next turn: it was read
    assert pp.given(unit)["terminal"]["text"] == "T"


def _texts(unit):
    return {k: p["text"] for k, p in pp.given(unit).items()}


@pytest.mark.asyncio
async def test_a_message_counts_once_it_is_written():
    """Through the one writer of messages: a write that fails has given nothing, and only a
    person's message gives."""
    from core.streaming_orchestrator import write_user_message
    unit = _unit()
    sent_with(unit, [pp.part("terminal", "A")])
    pp.begin_turn(unit, pp.Carried([pp.part("terminal", "B")]))
    unit._client = SimpleNamespace(query=AsyncMock(side_effect=RuntimeError("gone")))
    with pytest.raises(RuntimeError):
        await write_user_message(unit, "hi", kind="human")
    assert _texts(unit) == {"terminal": "A"}
    unit._client = SimpleNamespace(query=AsyncMock(), receive_response=lambda: None)
    await write_user_message(unit, "/compact", kind="compact")
    assert _texts(unit) == {"terminal": "A"}
    await write_user_message(unit, "hi", kind="human")
    assert _texts(unit) == {"terminal": "B"}


def test_recording_never_breaks_what_it_records():
    bare = SimpleNamespace()
    for record in (lambda: pp.begin_turn(bare, pp.Carried([None])), lambda: pp.delivered(bare),
                   lambda: pp.carry(bare, []), lambda: pp.compacted(bare)):
        assert record() is None


def test_after_a_compaction_only_what_is_sent_again_is_left():
    from core import session_registry
    unit = _unit()
    session_registry.system_prompt_metadata[unit.session_id] = pp.publish({"fixed": [pp.part("soul", "S", file="SOUL.md")]}, unit)
    try:
        sent_with(unit, [pp.part("days", "D"), pp.part("looked", "L1"), pp.part("terminal", "T"), pp.part("resume", "R")], first_query=True)
        sent_with(unit, [pp.part("looked", "L2"), pp.part("runs", "X"), pp.part("ui", "U")])
        pp.give_steer(unit, "read", [pp.part("terminal", "T2")])
        pp.give_steer(unit, "unread", [pp.part("hives", "H")])
        unit._steer_rows["unread"] = ("row", "client", "")
        unit.forget_told()
        assert _texts(unit) == {"days": "D", "looked": "L1", "hives": "H"}
        shown = session_registry.system_prompt_metadata[unit.session_id]
        assert {p["id"] for p in shown["parts"]} == {"soul", "days", "looked", "hives"}
    finally:
        session_registry.system_prompt_metadata.pop(unit.session_id, None)


def test_a_retry_after_a_compaction_gives_the_message_again():
    unit = _unit()
    sent_with(unit, [pp.part("terminal", "T")])
    pp.compacted(unit)
    pp.delivered(unit)                          # a continuation prompt: the message is not in it
    assert _texts(unit) == {}
    pp.again(unit)                              # _retry_with_resume writes the whole message
    pp.delivered(unit)
    assert _texts(unit) == {"terminal": "T"}


@pytest.mark.asyncio
@pytest.mark.parametrize("query, history", [
    ("HAS-IT", "EARLIER"), ([{"type": "text", "text": "HAS-IT"}, {"type": "image"}], "EARLIER"), ("words", "")])
async def test_a_history_that_was_not_put_in_is_not_shown(query, history):
    """the message carries it already (a cold resume's block), or there is none"""
    from core.session_router import _prepend_resume_to_query
    unit = _unit()
    unit._app_session_id = unit.session_id
    if history:
        query = _prepend_resume_to_query(query, "EARLIER", True)
    sent_with(unit, [pp.part("ui", "U")])
    with patch("core.context_injector.build_resume_context", AsyncMock(return_value=history)):
        assert await unit._retry_manager._inject_abandon_continuation(query) == (query, False)
    pp.delivered(unit)
    assert _texts(unit) == {"ui": "U"}


@pytest.mark.asyncio
async def test_the_history_put_in_front_of_words_is_shown():
    unit = _unit()
    unit._app_session_id = unit.session_id
    sent_with(unit, [pp.part("ui", "U")])
    with patch("core.context_injector.build_resume_context", AsyncMock(return_value="EARLIER")):
        query, injected = await unit._retry_manager._inject_abandon_continuation("a\n\n---\n\nb")
    pp.delivered(unit)
    assert injected and _texts(unit) == {"ui": "U", "resume": "EARLIER"}
    assert query.startswith("EARLIER") and query.endswith("a\n\n---\n\nb")


@pytest.mark.asyncio
async def test_the_history_put_in_front_of_a_picture_is_shown():
    unit = _unit()
    unit._app_session_id = unit.session_id
    sent_with(unit, [pp.part("ui", "U")])
    asked = [{"type": "text", "text": "what is this?"}, {"type": "image"}]
    with patch("core.context_injector.build_resume_context", AsyncMock(return_value="EARLIER")):
        query, injected = await unit._retry_manager._inject_abandon_continuation(asked)
    pp.delivered(unit)
    assert injected and _texts(unit) == {"ui": "U", "resume": "EARLIER"}
    assert query == [{"type": "text", "text": "EARLIER"}, *asked]


def test_what_a_stop_interrupted_is_a_part_too():
    unit = _unit()
    pp.begin_turn(unit, pp.Carried([]))
    unit._stop_context = "STOPPED AT"
    assert unit._apply_stop_note("go on").startswith("STOPPED AT")
    pp.delivered(unit)
    assert _texts(unit) == {"resume": "STOPPED AT"}


@pytest.mark.asyncio
async def test_a_respawn_without_the_transcript_shows_the_context_and_the_history_it_was_sent():
    from core.injected_blocks import KEPT_SESSION_CONTEXT_KEY
    unit = _unit()
    unit._app_session_id = unit.session_id
    unit._hook_session_context = {KEPT_SESSION_CONTEXT_KEY: "KEPT"}
    sent_with(unit, [pp.part("days", "D"), pp.part("terminal", "T")], first_query=True)
    sent_with(unit, [pp.part("ui", "U")])
    with patch("core.context_injector.build_resume_context", AsyncMock(return_value="EARLIER")):
        query, injected = await unit._retry_manager._inject_abandon_continuation("words")
    assert injected and "EARLIER" in query
    assert "KEPT" in unit._with_kept_session_context(query)
    pp.new_process(unit, resumed=False)
    pp.delivered(unit)
    assert _texts(unit) == {"days": "D", "resume": "EARLIER", "ui": "U"}


@pytest.mark.parametrize("canvas, said", [
    ({"open": True, "visible": "open"}, "open"), ({"open": True, "visible": "rail"}, "folded"),
    ({"open": False, "visible": "hidden"}, "closed"), ({"open": True}, "open"), (None, "closed")])
def test_a_canvas_folded_to_the_rail_is_not_called_open(canvas, said):
    from core.session_router import _ui_parts
    (part,) = _ui_parts("## Current UI State", {"canvas": canvas})
    assert part["facts"] == {"canvas": said}


def test_the_event_names_the_parts_without_their_texts():
    meta = pp.publish({"fixed": [pp.part("soul", "SOUL-TEXT" * 500, file="SOUL.md", path="/home/me/SOUL-TEXT.md")], "window": 5})
    unit = _unit()
    sent_with(unit, [pp.part("looked", "FOUND-TEXT", recall={"keywords": [], "hits": [{"text": "HIT-TEXT"}]})])
    sent = json.dumps(pp.event_payload(pp.publish(meta, unit)))
    assert '"soul"' in sent and '"looked"' in sent and "-TEXT" not in sent
    assert json.loads(sent)["total_tokens"] == meta["total_tokens"] and len(sent) < 1000


# ── through run_conversation ─────────────────────────────────────────────────

async def _turns(sid, *kwargs, block="## My North Star\nNS"):
    router = _router_capturing(block, [pp.part("north", block)])
    unit = router.get_or_create_unit(sid, "default")
    sent: list = []
    shown = []
    real = router.run_conversation
    with patch("core.session_router._maybe_inject_recall", AsyncMock(return_value=None)):
        for kw in kwargs:
            router.run_conversation = lambda _kw=kw, **k: real(**k, **_kw)
            await _one_turn(router, unit, sid, "why did it fail?", sent)
            shown.append(pp.given(unit))
    return unit, sent, shown


@pytest.mark.asyncio
async def test_a_terminal_is_recorded_on_a_cold_and_on_a_warm_turn():
    _, sent, shown = await _turns(
        f"parts-{uuid.uuid4()}",
        {"terminal_context": {"buffer_tail": "exit 1 COLD", "cwd": "/tmp"}},
        {"terminal_context": {"buffer_tail": "exit 2 WARM", "cwd": "/tmp"}, "editor_context": {"canvas": {"open": True, "visible": "open"}}},
        {})
    assert "exit 1 COLD" in shown[0]["terminal"]["text"] and shown[0]["terminal"]["text"] in sent[0][0]
    assert "exit 2 WARM" in shown[1]["terminal"]["text"] and shown[1]["ui"]["facts"] == {"canvas": "open"}
    # the third turn carries neither block, and the screen's one-line form replaces nothing
    assert "NS" not in sent[2][0]
    assert shown[2]["north"]["text"] == "## My North Star\nNS" and "exit 2 WARM" in shown[2]["terminal"]["text"]


@pytest.mark.asyncio
async def test_the_terminal_of_a_queued_message_is_recorded_too():
    from core import session_pending as sp
    from database import db
    sid = f"parts-{uuid.uuid4()}"
    await db.messages.put({"id": f"{sid}-q", "session_id": sid, "role": "user", "model": None, "sent": 1,
                           "content": [{"type": "text", "text": "queued"}], "created_at": "2026-12-01T10:00:00"})
    await sp.mark_pending_by_id(sid, f"{sid}-q", terminal_context={"buffer_tail": "exit 3 QUEUED", "cwd": "/tmp"})
    _, sent, shown = await _turns(sid, {"terminal_context": {"buffer_tail": "exit 4 NOW", "cwd": "/tmp"}})
    assert "exit 3 QUEUED" in sent[0][0] and "exit 4 NOW" in sent[0][0]
    assert "exit 3 QUEUED" in shown[0]["terminal"]["text"] and "exit 4 NOW" in shown[0]["terminal"]["text"]


@pytest.mark.asyncio
async def test_a_send_the_running_turn_refuses_changes_nothing_that_is_shown():
    from core import session_registry
    from core.exceptions import SessionBusyError
    from core.session_unit import SessionUnit
    sid = f"parts-{uuid.uuid4()}"
    unit, _, shown = await _turns(sid, {"terminal_context": {"buffer_tail": "FIRST", "cwd": "/tmp"}})
    session_registry.system_prompt_metadata[sid] = pp.publish({"fixed": []}, unit)
    router = _router_capturing("x", [])
    router._units[sid] = unit

    async def busy(*_a, **_k):
        raise SessionBusyError(sid, "streaming")
        yield
    try:
        with patch.object(SessionUnit, "send", side_effect=busy), \
                patch("core.session_router._maybe_inject_recall", AsyncMock(return_value=None)):
            async for _ in router.run_conversation(agent_id="default", user_message="again", session_id=sid,
                                                   client_id="c-busy", terminal_context={"buffer_tail": "SECOND", "cwd": "/tmp"}):
                pass
        assert pp.given(unit) == shown[0]
        texts = [p["text"] for p in session_registry.system_prompt_metadata[sid]["parts"]]
        assert any("FIRST" in t for t in texts) and not any("SECOND" in t for t in texts)
    finally:
        session_registry.system_prompt_metadata.pop(sid, None)
