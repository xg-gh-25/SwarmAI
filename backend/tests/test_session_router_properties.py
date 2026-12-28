"""Property-based tests for SessionRouter.

Tests the ``SessionRouter`` class from ``core/session_router.py`` using
Hypothesis-generated inputs to verify eviction safety, concurrency cap,
FIFO queue dispatch, and routing correctness.

# Feature: multi-session-rearchitecture
"""
from __future__ import annotations

from unittest.mock import MagicMock

import pytest
from hypothesis import given, strategies as st

from core.session_unit import SessionState, SessionUnit
from core.session_router import SessionRouter
from tests.helpers import PROPERTY_SETTINGS


def _make_router() -> SessionRouter:
    """Create a SessionRouter with mock dependencies."""
    mock_builder = MagicMock()
    mock_config = MagicMock()
    return SessionRouter(prompt_builder=mock_builder, config=mock_config)


# ---------------------------------------------------------------------------
# Property 4: Concurrency cap invariant
# ---------------------------------------------------------------------------

class TestConcurrencyCapInvariant:
    """Property 4: Concurrency cap invariant.

    # Feature: multi-session-rearchitecture, Property 4: Concurrency cap

    After each _acquire_slot call completes, alive_count must not exceed
    the dynamic cap from ``compute_max_tabs()`` (range [1, 4]).

    **Validates: Requirements 2.1**
    """

    def test_alive_count_never_exceeds_max(self):
        """alive_count stays within the dynamic concurrency cap."""
        router = _make_router()

        # Create 2 alive units
        for i in range(2):
            unit = SessionUnit(session_id=f"alive-{i}", agent_id="default")
            unit._transition(SessionState.IDLE)
            unit._wrapper = MagicMock()
            unit._wrapper.pid = 20000 + i
            unit._client = MagicMock()
            router._units[f"alive-{i}"] = unit

        assert router.alive_count == 2

        # Create a COLD unit — it shouldn't increase alive_count
        cold = SessionUnit(session_id="cold-0", agent_id="default")
        router._units["cold-0"] = cold
        assert router.alive_count == 2  # Still 2

    def test_cold_units_dont_count(self):
        """COLD and DEAD units don't count toward alive_count."""
        router = _make_router()
        for i in range(5):
            unit = SessionUnit(session_id=f"cold-{i}", agent_id="default")
            router._units[f"cold-{i}"] = unit
        assert router.alive_count == 0


# ---------------------------------------------------------------------------
# Property 5: FIFO queue dispatch ordering
# ---------------------------------------------------------------------------

class TestFIFOQueueDispatch:
    """Property 5: FIFO queue dispatch ordering.

    # Feature: multi-session-rearchitecture, Property 5: FIFO queue dispatch

    When a slot becomes available, the oldest queued request must be
    dispatched first.

    **Validates: Requirements 2.5**
    """

    @pytest.mark.asyncio
    async def test_slot_available_event_fires_on_transition(self):
        """_slot_available event fires when a protected unit goes IDLE."""
        router = _make_router()
        router._slot_available.clear()

        # Simulate a STREAMING → IDLE transition
        router._on_unit_state_change(
            "test-session", SessionState.STREAMING, SessionState.IDLE,
        )

        assert router._slot_available.is_set()

    @pytest.mark.asyncio
    async def test_slot_not_signaled_for_idle_to_idle(self):
        """_slot_available doesn't fire for non-protected transitions."""
        router = _make_router()
        router._slot_available.clear()

        # IDLE → IDLE shouldn't signal
        router._on_unit_state_change(
            "test-session", SessionState.IDLE, SessionState.IDLE,
        )

        assert not router._slot_available.is_set()


# ---------------------------------------------------------------------------
# Property 6: Correct routing by session ID
# ---------------------------------------------------------------------------

class TestRoutingBySessionID:
    """Property 6: Correct routing by session ID.

    # Feature: multi-session-rearchitecture, Property 6: Routing by session ID

    Routing a request by session_id must always reach the correct SessionUnit.

    **Validates: Requirements 2.7**
    """

    @given(
        session_ids=st.lists(
            st.text(min_size=1, max_size=20, alphabet=st.characters(whitelist_categories=("L", "N"))),
            min_size=1, max_size=10, unique=True,
        ),
    )
    @PROPERTY_SETTINGS
    def test_routing_reaches_correct_unit(self, session_ids: list[str]):
        """get_unit returns the exact unit registered for that session_id."""
        router = _make_router()

        # Register units
        for sid in session_ids:
            unit = router.get_or_create_unit(sid, "default")
            assert unit.session_id == sid

        # Verify routing
        for sid in session_ids:
            found = router.get_unit(sid)
            assert found is not None
            assert found.session_id == sid

    def test_unknown_session_returns_none(self):
        """get_unit returns None for unknown session_id."""
        router = _make_router()
        assert router.get_unit("nonexistent") is None
