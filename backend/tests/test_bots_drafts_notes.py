"""④ The drafter hook (core/messages/drafts.py): make_draft takes the research notes a Bot
wrote for the thread, fenced as data with their Brain and unit; without notes the prompt
is exactly as before (design §4 ④)."""
from __future__ import annotations

import asyncio
import inspect
import re

from core.messages import drafts
from core.messages.models import Identity, Thread
from tests import inbox_fakes as fx


def _norm(prompt: str) -> str:
    return re.sub(r"external-data-[0-9a-f]+", "external-data-N", prompt)


def test_notes_are_fenced_with_their_source_and_absent_notes_change_nothing(monkeypatch):
    sig = inspect.signature(drafts.make_draft)
    assert list(sig.parameters)[-1] == "research_notes"
    assert sig.parameters["research_notes"].default == ()
    msg = fx.msg("e1")
    thread = Thread(ref=msg.thread, messages=(msg,), target=None)
    me = Identity(ids=frozenset({"me@example.com"}))
    prompts: list[str] = []
    monkeypatch.setattr(drafts, "_ask", lambda p: prompts.append(p) or "LANG: en\nHello.")
    asyncio.run(drafts.make_draft(thread, me, []))
    asyncio.run(drafts.make_draft(thread, me, [], ()))
    notes = [drafts.ResearchNote("The launch moved to 12-02.", "Alpha", "ab12cd34"),
             drafts.ResearchNote("Priya owns the deck.")]
    asyncio.run(drafts.make_draft(thread, me, [], notes))
    plain, plain_empty, with_notes = prompts
    assert _norm(plain) == _norm(plain_empty), "no notes: the prompt is as before"
    assert "Notes the person's Bot gathered" not in plain
    assert "Brain Alpha, unit ab12cd34" in with_notes and "The launch moved to 12-02." in with_notes
    assert "(no Brain source) Priya owns the deck." in with_notes
    tail = with_notes[with_notes.index("Notes the person's Bot gathered"):]
    assert tail.index("<external-data-") < tail.index("The launch moved"), "fenced as data"
