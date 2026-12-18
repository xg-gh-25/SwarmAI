"""The session record the review reads (core/ingestion/sources/s2_session.py).

S2's own extraction passes are gone (design 2026-10-30-cdf-agent-decides D4): the
session's agent reviews it (s7_review). Tested here: the read set fails closed, and the
extraction passes no longer exist.
"""
from __future__ import annotations

from core.ingestion.sources import s2_session


def test_the_extraction_passes_are_gone():
    for name in ("extract_session", "extract_session_sync", "_trusted_pass", "_main_pass"):
        assert not hasattr(s2_session, name), name

