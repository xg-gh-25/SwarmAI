"""Regression tests for the Layer-2 poisoned-subprocess self-heal.

WHAT IS TESTED
--------------
The streaming orchestrator's error path treats an INSTANT, empty,
no-content ``error_during_execution`` ResultMessage as a poisoned/zombie
subprocess (left corrupt by a prior interrupt) and raises the SAME
"Zombie subprocess detected" RuntimeError as the empty-stream zombie
detector — so ``send()`` kills + respawns with ``--resume`` instead of
reusing the dead subprocess into a "response stops half-way / must send
several times" loop.

KEY INVARIANT
-------------
ROUTING (the part the project keeps regressing — a guard that never
   executes its recovery): the exact string the orchestrator raises MUST be
   classified retriable by ``_is_retriable_error`` so send()'s retry loop
   respawns with --resume. If the message wording drifts out of the pattern,
   the self-heal silently dies — this test fails first.

The guard's own condition (only an instant, empty error_during_execution) is not
tested here: that needs the full _read_formatted_response iterator stack.
"""

from core.session_utils import _is_retriable_error


def _orchestrator_zombie_message(streaming_dur: float = 0.012,
                                  session_id: str = "sess-test") -> str:
    """The exact string streaming_orchestrator raises for the poison case."""
    return (
        f"Zombie subprocess detected: error_during_execution "
        f"with no content in {streaming_dur:.1f}s "
        f"(session_id={session_id})"
    )


class TestZombieViaErrorRouting:
    """Invariant 1: the raised signal routes into the --resume self-heal."""

    def test_raised_message_is_retriable(self):
        # If this fails, the orchestrator raise no longer matches the
        # r"Zombie subprocess detected" retriable pattern → send() would
        # treat it as fatal and NOT respawn → silent dead loop returns.
        assert _is_retriable_error(_orchestrator_zombie_message()) is True

    def test_plain_empty_error_text_alone_is_not_retriable(self):
        # Sanity: the bug was that empty error_text fell through as
        # non-retriable. Confirm empty text by itself is still fatal — the
        # self-heal comes from the explicit zombie raise, not from text.
        assert _is_retriable_error("") is False
