"""What was looked up for a message, as the "What Swarm sees in this chat" panel lists it.

- ``_flatten_recall_hits``: the real hits of the recall that fed the prompt, each whole
- ``GET /api/chat/{id}/recall``: each with a title, where it is from, a day and what it opens;
  read from the ``looked`` part (``core.prompt_parts``), never a recall of its own; "nothing
  matched" is told apart from "nothing was looked up yet"
"""

import pytest
from fastapi.testclient import TestClient

from core import prompt_parts, session_registry
from core.recall_multi import BucketedRecall
from core.session_router import _flatten_recall_hits

SID = "tscc-recall"


@pytest.fixture(autouse=True)
def _isolate_recall_degraded_counter():
    """Restore the module-level recall-degradation counter around every test here.

    ``_flatten_recall_hits``'s failure leg records into
    ``session_router._recall_degraded_count`` — a module-level dict that outlives the
    test. Left behind, a synthetic ``flatten_exception:AttributeError`` makes the
    context-health deep check report a REAL recall failure in any suite collected
    after this file: ``test_context_health_hook::test_passes_when_healthy`` went red
    purely on collection order (green alphabetically, red in reverse), so it would
    have shipped past CI and only bitten someone reordering tests.

    Counting a fake failure is the pollution; the health check reporting it is
    correct behaviour — so isolate the writer here rather than weaken the reader.
    Autouse and module-wide so a future test that trips another degradation leg is
    covered without anyone remembering this.
    """
    from core import session_router

    saved = dict(session_router._recall_degraded_count)
    try:
        yield
    finally:
        session_router._recall_degraded_count.clear()
        session_router._recall_degraded_count.update(saved)


def _hits(**buckets):
    return _flatten_recall_hits(BucketedRecall(query="q", buckets=buckets, hit_layers={}))


@pytest.fixture
def looked_up(client: TestClient):
    def go(hits, keywords=("cache", "prompt")):
        found = prompt_parts.part("looked", "BLOCK", recall={"keywords": list(keywords), "hits": hits})
        session_registry.system_prompt_metadata[SID] = prompt_parts.publish({"fixed": [found]})
        resp = client.get(f"/api/chat/{SID}/recall")
        assert resp.status_code == 200
        return resp.json()
    yield go
    session_registry.system_prompt_metadata.pop(SID, None)


def test_no_key_leaves_in_the_words_or_in_a_title(client: TestClient, looked_up):
    """The words of a message are split at its spaces, so one that stood behind "password:" no
    longer says what it was; a heading and a chat's title can hold a key too."""
    key, pin = "AKIA" + "ABCDEFGHIJKLMNOP", "hunter2" + "hunter2x"
    message = f"deploy with {key} password: {pin} to staging"
    words = message.replace(":", "").split()
    found = prompt_parts.part("looked", "BLOCK", recall={"keywords": words, "message": message, "hits": _hits(
        library=[{"source": "Notes/a.md", "heading": f"The key {key}", "content": f"text {key}"}])})
    session_registry.system_prompt_metadata[SID] = prompt_parts.publish({"fixed": [found]})
    resp = client.get(f"/api/chat/{SID}/recall")
    assert key not in resp.text and pin not in resp.text
    assert resp.json()["keywords"] == ["deploy", "with", "password", "to", "staging"]
    assert resp.json()["hits"][0]["title"] == "The key AK***"


def test_a_hit_is_kept_whole():
    long = "word " * 500
    (hit,) = _hits(library=[{"source": "Designs/2026-04-28-x.md", "heading": "Export", "content": long, "score": 0.6}])
    assert hit["text"] == long and hit["heading"] == "Export"


def test_the_recalled_memory_sections_are_one_hit_and_a_note_is_none():
    hits = _hits(context_files=[{"section": "Guidelines", "content": "G and P"}, {"section": "Pitfalls"}],
                 library=[{"kind": "omitted", "content": "2 more not shown"}])
    assert [(h["heading"], h["text"], h["source"]) for h in hits] == [("Guidelines · Pitfalls", "G and P", "MEMORY.md")]


def test_flatten_never_raises_on_bad_shape():
    """A shape surprise must yield [] (or partial), never raise into the recall leg.

    NOTE: both cases here take the HAPPY path — isinstance(h, dict) filters the
    junk hits and a None result short-circuits on getattr. The exception
    handler is covered by the next test, written after the review pointed out
    that neither of these reaches it."""
    from core.session_router import _flatten_recall_hits

    class Weird:
        buckets = {"x": ["not-a-dict", 42, None]}
        hit_layers = {}
    assert _flatten_recall_hits(Weird()) == []
    assert _flatten_recall_hits(None) == []


def test_flatten_structural_failure_logs_and_returns_partial(caplog):
    """ENTERS the exception handler: ``buckets`` is a list, so .items() raises.

    The handler returns what it has, logs, and counts the degradation. This was
    the module's only silent degradation leg, so a structural change in
    BucketedRecall would have shortened the panel's hit list indefinitely with
    nothing in the log to explain it (review run_abab234c, LOW #10)."""
    import logging
    from core.session_router import _flatten_recall_hits

    class BadBuckets:
        buckets = [("library", [{"source": "a.md", "score": 0.5}])]  # a LIST
        hit_layers = {}

    with caplog.at_level(logging.WARNING, logger="core.session_router"):
        hits = _flatten_recall_hits(BadBuckets())

    assert hits == [], "nothing was collected before the structural failure"
    assert any("flattening failed" in r.getMessage() for r in caplog.records), (
        "structural failure must be logged, got: "
        f"{[r.getMessage() for r in caplog.records]}"
    )


def test_each_kind_says_what_it_is_and_what_it_opens(looked_up, monkeypatch):
    from core import session_manager
    from core.session_manager import Opening

    async def openings(ids):
        assert ids == ["chat-1"]
        return {"chat-1": Opening(title="Where did the export go?", unattended=False, said="", short=None)}
    monkeypatch.setattr(session_manager, "session_openings", openings)
    body = looked_up(_hits(
        context_files=[{"section": "Guidelines", "content": "g"}],
        library=[
            {"source": "DailyActivity/2026-08-08.md", "heading": "10:00 | abc | Fix the export button", "content": "a"},
            {"source": "Designs/2026-04-28-export.md", "heading": "Export design", "content": "b"},
            {"source": "Notes/plain.md", "heading": "", "content": "c"},
            {"source": "bind:Demo/app/docs/x.md", "heading": "Setup", "content": "d"},
        ],
        session=[{"session_id": "chat-1", "date": "2026-10-23", "text": "- User: hi", "matched": "hi"}],
    ))
    assert body["ran"] is True and body["keywords"] == ["cache", "prompt"]
    assert [(h["kind"], h["title"], h["folder"], h["date"], h["path"], h["session_id"]) for h in body["hits"]] == [
        ("memory", "Guidelines", "", "", ".context/MEMORY.md", ""),
        ("log", "Fix the export button", "DailyActivity", "2026-08-08", "Knowledge/DailyActivity/2026-08-08.md", ""),
        ("doc", "Export design", "Designs", "2026-04-28", "Knowledge/Designs/2026-04-28-export.md", ""),
        ("doc", "plain", "Notes", "", "Knowledge/Notes/plain.md", ""),
        ("doc", "Setup", "repo", "", "", ""),
        ("chat", "Where did the export go?", "", "2026-10-23", "", "chat-1"),
    ]


def test_a_key_in_a_hit_is_hidden(looked_up):
    key = "AKIA" + "ABCDEFGHIJKLMNOP"
    (hit,) = looked_up(_hits(library=[{"source": "Notes/a.md", "heading": "A", "content": f"id {key}"}]))["hits"]
    assert hit["text"] == "id AK***"


def test_nothing_matched_is_not_nothing_looked_up(looked_up, client: TestClient):
    body = looked_up([])
    assert body["ran"] is True and body["hits"] == [] and body["keywords"] == ["cache", "prompt"]
    assert client.get("/api/chat/no-such-session/recall").json() == {"ran": False, "keywords": [], "hits": []}


def test_opening_the_panel_never_runs_a_recall(looked_up, monkeypatch):
    from core import recall_multi

    def boom(*_a, **_k):
        raise AssertionError("a recall ran")
    monkeypatch.setattr(recall_multi, "recall_all", boom)
    assert looked_up([])["ran"] is True


def test_a_session_that_ended_leaves_nothing_behind():
    from core.lifecycle_manager import LifecycleManager
    session_registry.system_prompt_metadata["rec-life"] = prompt_parts.publish({"fixed": []})
    LifecycleManager._release_session_state("rec-life")
    assert "rec-life" not in session_registry.system_prompt_metadata
