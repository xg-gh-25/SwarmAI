"""How External Signals plugs into SwarmAI (``core.bots.contract.Plugin``): the feeds the person follows,
one source, and the day's picks. It runs no wake and sends nothing; nothing in it waits for the person."""
from __future__ import annotations

import json
from datetime import datetime

from bot_plugins.signals import messages
from bot_plugins.signals.routes import router
from core.bots.contract import Plugin, Row
from core.messages import standing


async def _picked_today() -> int:
    """How many picks today's summary of the feeds holds."""
    from database import db
    latest = await db.inbox_latest_trend_summary()
    if not latest or latest["day"] != datetime.now().astimezone().date().isoformat():
        return 0
    points = json.loads(latest["points"] or "[]")
    return len(points) if isinstance(points, list) else 0


async def _rows() -> list[Row]:
    await messages.sync_feed_source()
    rows = await standing.sources_of(messages.SIGNALS)
    return [standing.row_of(messages.SIGNALS, rows, fresh=await _picked_today())] if rows else []


PLUGIN = Plugin(router=router, rows=_rows, stop=messages.stop_summary, messages=messages.MESSAGES)
