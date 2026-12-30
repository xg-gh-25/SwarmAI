"""How the publishing Bot (docs/design/2026-12-29-publishing-bot.md) plugs into SwarmAI: its row,
its timer and window, its routes (``core.bots.contract.Plugin``)."""
from __future__ import annotations

from bot_plugins.publishing import service
from bot_plugins.publishing.platforms import PLATFORMS
from bot_plugins.publishing.routes import router
from bot_plugins.publishing.store import Store
from core import executors
from core.bots.contract import Plugin, Row


def _rows() -> list[Row]:
    """A row for each platform that is set up: its ``waiting`` is the finished notes and the
    comments worth answering."""
    out = []
    for platform in PLATFORMS:
        now = service.standing(Store(platform))
        if now is not None:
            out.append(Row(id=platform, status="online" if now["enabled"] else "paused",
                           params=now["params"], waiting=now["waiting"], last_wake_at=now["last_wake_at"]))
    return out


async def rows() -> list[Row]:
    return await executors.run_in("nav", _rows)


def start() -> None:
    for platform in PLATFORMS:
        service.start(Store(platform))


PLUGIN = Plugin(router=router, rows=rows, start=start, stop=service.stop)
