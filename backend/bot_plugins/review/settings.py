"""The internal review system's options, as the Bots page saves them (``PUT
/api/bots/review-sources/crux``): ``crux.set_alias`` saves them only after one read of the
queue with them works, and the live source is then marked healthy.

Public: ``set_crux_source``, ``crux_refusal``, ``REASON_CHARS``.
"""
from __future__ import annotations

import logging
from typing import Optional

from bot_plugins.review import sources as review_inputs

logger = logging.getLogger(__name__)

#: the longest refusal reason a caller is sent (a server's error answer can be long)
REASON_CHARS = 300


def crux_refusal(exc: BaseException) -> str:
    """What the person is told when the crux set-up is refused: the reason crux wrote (a
    value it refuses, an expired login with its fix, a queue it cannot read), cut to
    ``REASON_CHARS``; a server that cannot start or answered with an error, and anything
    unexpected, in fixed words (the log has the detail)."""
    from bot_plugins.review.review_sources.crux import ServerError
    from core.messages.sources.base import SourceAuthError
    from core.messages.sources.common import SourceUnavailable
    from core.mcp_stdio_client import McpUnavailable
    if isinstance(exc, SourceAuthError):
        text = f"{exc} ({exc.fix})" if exc.fix else str(exc)
    elif isinstance(exc.__cause__, McpUnavailable):
        # its words name local paths and commands: the log keeps them
        text = "the review system's MCP server could not be started: check it in the MCP settings"
    elif isinstance(exc, ServerError):
        text = "the review system answered the queue read with an error: check the alias and host"
    elif isinstance(exc, (ValueError, PermissionError, SourceUnavailable)):
        text = str(exc)
    else:
        text = "the review system could not be read with this alias and host"
    text = " ".join(text.split())
    return text if len(text) <= REASON_CHARS else text[:REASON_CHARS - 1] + "…"


async def set_crux_source(alias: str, host: str, own_changes: Optional[bool]) -> dict:
    """Save the crux alias, host and (when not None) ``own_changes`` after one queue read
    with them works (``crux.set_alias``), and report the live source healthy. Returns the
    saved options. Raises whatever the read or the check raised; nothing is saved then
    (``crux_refusal`` says it in words)."""
    from core.bots import inputs
    from bot_plugins.review.review_sources import crux
    options = await crux.set_alias(alias, host=host, own_changes=own_changes)
    # the read just made worked: the live source is healthy (a login failure reported
    # earlier is over; a read still running with the old options reports none,
    # inputs.is_registered)
    if isinstance(review_inputs.review_sources().get(crux.SOURCE), crux.CruxReviewSource):
        inputs.report_health(review_inputs.CODE_REVIEW, crux.SOURCE, True)
    return options
