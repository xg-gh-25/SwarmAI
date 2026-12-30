"""How the Social Bot (docs/design/2026-12-31-social-bot.md) plugs into SwarmAI: its row, its timer and
window, its routes (``core.bots.contract.Plugin``)."""
from __future__ import annotations

from bot_plugins.social import service
from bot_plugins.social.routes import router
from bot_plugins.social.store import Social
from core import executors
from core.bots.contract import Plugin, Row


def _rows() -> "list[Row]":
    """The one row, once the Bot is set up or has something to move: its ``waiting`` is the finished posts,
    the questions to the person and the comments worth answering."""
    now = service.standing(Social())
    return [] if now is None else [Row(id=service.BOT, status="online" if now["enabled"] else "paused", params=now["params"],
                                       waiting=now["waiting"], last_wake_at=now["last_wake_at"])]


async def rows() -> "list[Row]":
    return await executors.run_in("nav", _rows)


def start() -> None:
    service.start(Social())


PLUGIN = Plugin(router=router, rows=rows, start=start, stop=service.stop)
