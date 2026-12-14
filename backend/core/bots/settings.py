"""Bot settings that two doors change the same way: the Bots page and a chat change the
person approved (``core.bots.chat_change``).

Brain visibility and a Bot's policy are written by ``core.bots.store`` (each write notes
its record hash). The internal review system's options are written here, so the page
route (``PUT /api/bots/review-sources/crux``) and an approved chat change save them
through one path: ``crux.set_alias`` saves them only after one read of the queue with them
works, and the live source is then marked healthy.

Public: ``set_crux_source``, ``crux_refusal``, ``REASON_CHARS``.
"""
from __future__ import annotations

import logging
from typing import Optional

logger = logging.getLogger(__name__)

#: the longest refusal reason a caller is sent (a server's error answer can be long)
REASON_CHARS = 300


def crux_refusal(exc: BaseException) -> str:
    """What the person is told when the crux set-up is refused: the reason crux wrote (a
    value it refuses, an expired login with its fix, a queue it cannot read), cut to
    ``REASON_CHARS``; a server that cannot start or answered with an error, and anything
    unexpected, in fixed words (the log has the detail)."""
    from core.bots.review_sources.crux import ServerError
    from core.inbox.sources.base import SourceAuthError
    from core.inbox.sources.common import SourceUnavailable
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
    from core.bots.review_sources import crux
    options = await crux.set_alias(alias, host=host, own_changes=own_changes)
    # the read just made worked: the live source is healthy (a login failure reported
    # earlier is over; a read still running with the old options reports none,
    # inputs.is_registered)
    if isinstance(inputs.review_sources().get(crux.SOURCE), crux.CruxReviewSource):
        inputs.report_health(inputs.CODE_REVIEW, crux.SOURCE, True)
    return options
