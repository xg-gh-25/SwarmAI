"""The recall usage record is written after the message is sent (design
docs/design/2026-11-30-every-turn-weight.md §2.3 ③, I12).

``record_recalled_result`` maps the recalled hits to CDF units (21-111 ms when a source
file changed). It does not change what the turn sends, so it no longer runs inside the
timed pre-send interval: ``_unified_recall_body`` defers it and the router submits it to
the io pool after ``unit.send()``, also when the send fails (R28: the real
``run_conversation`` and the real ``_unified_recall_body`` are driven here; only the
recall legs, the CLI and the record itself are fakes).
"""
from __future__ import annotations

import asyncio
import threading
import time
import uuid
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from claude_agent_sdk import ClaudeAgentOptions

from core import session_router as sr
from core.recall_multi import BucketedRecall
from core.session_unit import SessionUnit

PROJECT = "Corp"


def _result(query: str) -> BucketedRecall:
    r = BucketedRecall(query=query)
    r.buckets = {"context_files": [{"section": "Lessons",
                                    "content": "- recall usage moves after the send"}]}
    r.hit_layers = {"context_files": "keyword"}
    return r


async def _turn(send, order: list, records: list):
    pb = MagicMock()
    pb.build_options = AsyncMock(return_value=ClaudeAgentOptions(system_prompt="STABLE"))
    router = sr.SessionRouter(prompt_builder=pb, config=MagicMock())
    sid = f"usage-{uuid.uuid4()}"
    router.get_or_create_unit(sid, "default")
    from core import executors

    async def recall(**kw):
        # the real wrapper's call into the real _unified_recall_body, on the io pool
        unit = kw["unit"]
        body, _hits = await executors.run_in(
            "io", sr._unified_recall_body, "recall usage send", (PROJECT, "signal1"),
            "", getattr(unit, "_app_session_id", None) or unit.session_id,
            time.monotonic() + 30)
        order.append("recall")
        assert body
        return 1.0

    def record(result, session_id, *, project=None):
        records.append((result.query, session_id, project, threading.current_thread().name))
        order.append("record")

    with patch("core.session_router._maybe_inject_recall", new=recall), \
         patch("core.recall_multi.recall_all", side_effect=lambda q, **k: _result(q)), \
         patch("core.recall_filter.filter_recall", side_effect=lambda r, *a, **k: r), \
         patch("core.recall_multi.render_recall_body", return_value="RECALLED BODY"), \
         patch("core.session_router._graph_enrich_recall", return_value=""), \
         patch("core.ingestion.usage.record_recalled_result", new=record), \
         patch.object(SessionUnit, "send", side_effect=send):
        try:
            async for _ in router.run_conversation(agent_id="default",
                                                   user_message="recall usage send please",
                                                   session_id=sid,
                                                   client_id=f"c-{uuid.uuid4()}"):
                pass
        finally:
            for _ in range(200):                 # the record runs on the io pool
                if records:
                    break
                await asyncio.sleep(0.01)
    return sid


@pytest.mark.asyncio
async def test_i12_usage_is_recorded_after_send_on_the_io_pool():
    order: list = []
    records: list = []

    async def send(query_content, options, *a, **k):
        order.append("send")
        yield {"type": "result", "sessionId": "x", "durationMs": 1, "totalCostUsd": 0}

    sid = await _turn(send, order, records)
    assert order == ["recall", "send", "record"], order
    assert len(records) == 1
    query, session_id, project, thread = records[0]
    assert (query, session_id, project) == ("recall usage send", sid, PROJECT)
    assert thread.startswith("swarm-io"), thread


@pytest.mark.asyncio
async def test_i12_usage_is_recorded_when_send_raises():
    order: list = []
    records: list = []

    async def send(query_content, options, *a, **k):
        order.append("send")
        raise RuntimeError("the CLI died")
        yield {}                                   # pragma: no cover — makes it a generator

    with pytest.raises(RuntimeError):
        await _turn(send, order, records)
    assert order == ["recall", "send", "record"], order
    assert len(records) == 1 and records[0][3].startswith("swarm-io")


def test_flush_survives_a_refusing_pool(monkeypatch):
    """A pool that refuses the submit (daemon shutting down): logged, nothing raised."""
    from core import executors

    class Refusing:
        def submit(self, *a, **k):
            raise RuntimeError("cannot schedule new futures after shutdown")
    monkeypatch.setattr(executors, "get_pool", lambda name: Refusing())
    sr._defer_recall_usage(_result("q"), "s-refuse", PROJECT)
    sr._flush_recall_usage("s-refuse")
    sr._flush_recall_usage("s-refuse")             # already taken: a no-op
