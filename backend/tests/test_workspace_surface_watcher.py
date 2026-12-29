"""Tests for Layer-2 Canvas fs-watcher (author-agnostic live-surfacing).

WHAT IS TESTED
--------------
The Layer-2 workspace filesystem watcher surfaces file writes that Layer-1's
per-tool SSE emit CANNOT see — writes by sub-agents / CLI subprocesses / hooks,
which the Claude SDK filters out as sidechain messages (verified:
claude_agent_sdk/types.py:1600 "tool-use sidechain messages are filtered out").

Two units under test:
  1. surface_injection  — per-session injection queue registry (whose a file is:
     test_program_written_outputs.py).
  2. WorkspaceSurfaceWatcher — the watchfiles-based watcher that classifies a
     batch via needs_human_review_batch (off-loop) and gives file_changed
     events to the chat that made each file.

KEY INVARIANTS (map to PLAN ACs)
  AC1 — a content write given to a session reaches THAT session's queue, and no
        other, as a file_changed(operation=written) event.
  AC4 — noise (Knowledge/, .artifacts/, gitignored) is filtered by
        needs_human_review → not surfaced; a large batch does not flood.
  AC5 — event shape matches Layer-1 ({path, absolutePath, kind, operation}) so
        the frontend's path-keyed Map dedups a Layer-1/Layer-2 double-emit.

METHODOLOGY: mock ONLY the boundaries — whose the file is and the
watchfiles batch. surface_injection logic + needs_human_review verdict run for
real (needs_human_review is itself fail-safe).
"""

import pytest

from core import surface_injection


@pytest.fixture(autouse=True)
def _clear_registry():
    """Each test starts with an empty injection registry."""
    surface_injection._reset_for_test()
    yield
    surface_injection._reset_for_test()


# ── AC1: what is given to a session reaches its queue, and no other ────────────
EVENT = {"type": "file_changed", "path": "Knowledge/x.md", "absolutePath": "/ws/Knowledge/x.md",
         "kind": "knowledge", "operation": "written"}


def test_deliver_reaches_that_sessions_queue_only():
    q1, q2 = surface_injection.register("s1"), surface_injection.register("s2")
    assert surface_injection.deliver("s1", EVENT) == 1
    assert q1.get_nowait() == EVENT and q2.empty()


def test_deliver_without_an_open_stream_puts_it_on_no_queue():
    assert surface_injection.deliver("s1", EVENT) == 0


# ── AC lifecycle: register/unregister isolation (no leak) ─────────────────
def test_unregister_removes_queue():
    surface_injection.register("s1")
    surface_injection.unregister("s1")
    assert surface_injection.deliver("s1", EVENT) == 0  # queue gone → nothing delivered, no KeyError


def test_drain_nowait_returns_all_pending():
    q = surface_injection.register("s1")
    q.put_nowait({"i": 1})
    q.put_nowait({"i": 2})
    drained = surface_injection.drain_nowait("s1")
    assert drained == [{"i": 1}, {"i": 2}]
    assert surface_injection.drain_nowait("s1") == []  # empty after drain


# ── AC4: watcher filters noise, builds correct events for content ─────────
@pytest.mark.asyncio
async def test_watcher_publishes_only_reviewworthy_content(tmp_path, monkeypatch):
    """AC4 + AC1: a batch with a content file + a gitignored/noise file →
    only the review-worthy content file is published as a file_changed event.
    """
    import subprocess

    from core import workspace_surface_watcher as wsw

    ws = tmp_path
    # SwarmWS is ALWAYS a git repo in production; needs_human_review_batch runs
    # `git check-ignore` and fails CLOSED outside a repo. Mirror prod reality.
    subprocess.run(["git", "init", "-q"], cwd=ws, check=True)
    (ws / "Reports").mkdir()
    content_file = ws / "Reports" / "out.md"
    content_file.write_text("# report")
    noise_file = ws / ".artifacts" / "runs"
    noise_file.mkdir(parents=True)
    noise = noise_file / "state.json"
    noise.write_text("{}")

    published = []

    def _fake_publish(_sid, event):
        published.append(event)
        return 1

    monkeypatch.setattr(wsw.surface_injection, "owners",      # whose it is is not asked here
                        lambda paths, *_a: [wsw.surface_injection.Owner("s1")] * len(paths))
    monkeypatch.setattr(wsw.surface_injection, "deliver", _fake_publish)

    watcher = wsw.WorkspaceSurfaceWatcher(ws)
    # Drive one batch directly (bypass awatch): both files "changed".
    await watcher._handle_batch([str(content_file), str(noise)])

    paths = [e["path"] for e in published]
    # Report .md is a surfaceable knowledge/content doc; .artifacts/ is noise.
    assert any("out.md" in p for p in paths), f"content not surfaced: {paths}"
    assert not any("state.json" in p for p in paths), f"noise leaked: {paths}"
    # AC5: shape matches Layer-1.
    for e in published:
        assert set(e) >= {"type", "path", "absolutePath", "kind", "operation"}
        assert e["type"] == "file_changed"
        assert e["operation"] == "written"


# ═══════════════════════════════════════════════════════════════════════
# run_bfbbe0fd hardening — 5 fixes (#1 real-router, #3 final-drain,
# #4 separator, #5 in-flight-gate) + public accessor
# ═══════════════════════════════════════════════════════════════════════

# ── AC4 (fix4): path separator normalization ─────────────────────────────
@pytest.mark.asyncio
async def test_watcher_normalizes_path_separators(tmp_path, monkeypatch):
    """Emitted event['path'] must use forward slashes on all platforms so the
    frontend path-key Map dedups a Layer-1/Layer-2 double-emit (Windows)."""
    import subprocess

    from core import workspace_surface_watcher as wsw

    ws = tmp_path
    subprocess.run(["git", "init", "-q"], cwd=ws, check=True)
    sub = ws / "Reports"
    sub.mkdir()
    f = sub / "out.md"
    f.write_text("# r")

    published = []
    monkeypatch.setattr(wsw.surface_injection, "owners",      # whose it is is not asked here
                        lambda paths, *_a: [wsw.surface_injection.Owner("s1")] * len(paths))
    monkeypatch.setattr(wsw.surface_injection, "deliver",
                        lambda _sid, ev: published.append(ev) or 1)

    watcher = wsw.WorkspaceSurfaceWatcher(ws)
    await watcher._handle_batch([str(f)])
    assert published, "content file should surface"
    for e in published:
        assert "\\" not in e["path"], f"path must be normalized: {e['path']!r}"


# ── AC3 (fix3): final drain delivers a post-last-message enqueue ─────────
@pytest.mark.asyncio
async def test_final_drain_delivers_trailing_event_through_real_generator():
    """AC3, driven through the REAL chat_stream message_generator (not
    drain_nowait in isolation — RP47). run_conversation yields ONE message, then
    an event is placed directly on the queue AFTER the last in-loop drain (i.e.
    an event that already PASSED the in-flight gate — this is precisely the
    narrow case the final drain exists for; a tool-CLOSED write never reaches the
    queue, see surface_injection). The chat.py FINAL DRAIN (after the async-for,
    before the excepts) must surface it in the response body.

    Mutation: delete the final-drain block in chat.py → the trailing event is
    dropped by the finally's unregister → this test goes RED. (The prior version
    only exercised drain_nowait() in isolation and would stay GREEN on that
    regression — the exact test-theater this run exists to eliminate.)
    """
    from unittest.mock import AsyncMock, MagicMock, patch

    import routers.chat as chat_mod

    SID = "final-drain-sess"
    TRAILING = {"type": "file_changed", "path": "Reports/late.md",
                "absolutePath": "/ws/Reports/late.md", "kind": "content",
                "operation": "written"}

    async def fake_run_conversation(**kwargs):
        # One normal message → the in-loop drain runs (queue still empty here).
        yield {"type": "text", "sessionId": SID, "content": "hi"}
        # A watcher write lands AFTER the last message, BEFORE the loop ends.
        surface_injection._QUEUES[SID].put_nowait(TRAILING)
        # loop ends normally → chat.py final drain must catch TRAILING.

    mock_request = MagicMock()
    mock_request.json = AsyncMock(return_value={
        "agent_id": "default", "message": "hi", "session_id": SID,
        "enable_skills": False, "enable_mcp": False,
    })
    mock_router = MagicMock()
    mock_router.run_conversation = fake_run_conversation
    mock_router.get_unit = MagicMock(return_value=None)

    seen = []
    with patch.object(chat_mod, "_get_router", return_value=mock_router), \
         patch.object(chat_mod, "agent_exists", new_callable=AsyncMock, return_value=True):
        resp = await chat_mod.chat_stream(mock_request)
        async for chunk in resp.body_iterator:
            seen.append(chunk)

    body = "".join(c if isinstance(c, str) else c.decode() for c in seen)
    assert "Reports/late.md" in body, (
        "the trailing (post-last-message) watcher event must be surfaced by the "
        f"chat.py final drain; body did not contain it: {body!r}")
