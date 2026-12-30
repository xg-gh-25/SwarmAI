"""The messages of weather stations as a source (``core.messages.sources.base``). It is imported by its
name in the manifest, in any process that reads messages, so it needs nothing of ``plugin.py``."""
from __future__ import annotations

from core.messages.models import Identity, PullResult, SourceCategory
from core.messages.sources.base import SourceConfig, register_source


class Stations:
    kind = "station"
    category = SourceCategory.FEED
    READ_TOOLS: "frozenset[str]" = frozenset()

    def __init__(self, config: SourceConfig) -> None:
        self.config = config

    async def whoami(self) -> Identity:
        return Identity(ids=frozenset(), display="")

    async def can_send(self) -> bool:
        return False

    async def pull(self, cursor: "str | None") -> PullResult:
        return PullResult((), cursor)

    async def close(self) -> None:
        return None


register_source(Stations.kind, Stations)
