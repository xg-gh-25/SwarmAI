"""How often a review source is read (design docs/design/2026-12-08-bots-review.md §3.7): one
``Pace`` per source, shared by everything that reads it in the background (what wakes a Bot, its
wake, the page's rounds in ``bot_plugins.review.review_live``, every Bot).

- **One list read serves all** (``listed``): a list read less than ``REUSE_S`` ago is given
  again, so the check, the wake it starts and the page's round of the same minute cost one.
  ``forget`` drops it: the person asked for what is there now.
- **Quiet after a rate limit** (``limited``): nothing is read in the background for what the
  site asked for, else ``QUIET_S``, twice as long each time it says so again soon, at most
  ``QUIET_MAX_S``. ``listed`` raises ``RateLimited`` meanwhile without a call, and whoever reads
  single changes asks ``quiet_for`` first. A review that runs goes on: its reads and its
  comments are few and must end.

Public: ``Pace``, ``REUSE_S``, ``QUIET_S``, ``QUIET_MAX_S``.
"""
from __future__ import annotations

import asyncio
import logging
import time
from typing import Any, Awaitable, Callable, Hashable, Optional

from core.messages.sources.common import RateLimited

logger = logging.getLogger(__name__)

#: less than the runtime's tick (``triggers.TIMER_TICK_S``): no check answers from the one before
REUSE_S = 25.0
QUIET_S = 60.0
QUIET_MAX_S = 900.0


class Pace:
    def __init__(self, source: str, clock: Callable[[], float] = time.time) -> None:
        self._source, self._clock = source, clock
        self._kept: dict[Hashable, tuple[float, Any]] = {}
        self._lock = asyncio.Lock()
        self._until = self._wait = 0.0
        #: how old what ``listed`` gave last was, in seconds: read it before the next await
        self.age = 0.0
        self._asked = 0         # how often ``forget`` was called

    def quiet_for(self) -> float:
        """Seconds until the source may be read in the background again; 0 when it may."""
        return max(0.0, self._until - self._clock())

    def limited(self, exc: RateLimited) -> None:
        """The site answered *exc*: quiet from now (module docstring)."""
        now = self._clock()
        if now < self._until:
            return          # another read of the same moment: one answer, one wait
        again = now - self._until < 2 * self._wait
        self._wait = min(QUIET_MAX_S, max(exc.retry_after or 0.0, 2 * self._wait if again else QUIET_S))
        self._until = now + self._wait
        logger.warning("bots inputs: %s limits its reads; not read for %d s", self._source, int(self._wait))

    def forget(self) -> None:
        self._kept.clear()
        self._asked += 1        # and a read under way is not kept either

    async def listed(self, key: Hashable, read: Callable[[], Awaitable[Any]]) -> Any:
        """What *read* gives, or what it gave for *key* less than ``REUSE_S`` ago."""
        async with self._lock:
            left = self.quiet_for()
            if left:
                raise RateLimited(f"{self._source} limits its reads", left)
            at, got = self._kept.get(key, (None, None))
            if at is None or not 0 <= self._clock() - at < REUSE_S:
                # as old as the moment it was asked for
                at, asked = self._clock(), self._asked
                got = await read()
                self._kept = {k: v for k, v in self._kept.items() if k != key and self._clock() - v[0] < REUSE_S}
                if asked == self._asked:
                    self._kept[key] = (at, got)
            self.age = max(0.0, self._clock() - at)
            return got


def soonest(waits: list[float]) -> Optional[float]:
    """The shortest of *waits* (seconds until a revision's wait is over), None without one."""
    return max(0.0, min(waits)) if waits else None
