"""What belongs to a platform and to nobody's installation, in one declaration each
(docs/design/2026-12-29-publishing-bot.md): its limits, page size, addresses and the AI
declaration it asks for. A second platform adds a ``Platform`` here and a page driver.

``id`` is the channel's: a folder name and a part of a route. ``profile`` is the folder of the Chrome profile in the app data
directory: it holds the person's sign-in and nothing ever deletes it.

Public: ``Platform``, ``PLATFORMS``, ``COUNTS``, ``METRICS``.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Mapping


COUNTS = ("shown", "views", "likes", "collects", "comments", "shares", "follows")
#: the numbers of one read; ``cover_rate`` is a fraction, the others are counts
METRICS = ("cover_rate", *COUNTS)


@dataclass(frozen=True)
class Platform:
    id: str
    #: what a message calls it, by language (``en`` for any other)
    names: Mapping[str, str]
    title_min: int
    title_max: int
    body_min: int
    body_max: int
    tags_min: int
    tags_max: int
    page_px: tuple[int, int]
    page_max: int
    profile: str
    #: the hosts whose answers the page loads itself and that may be read
    hosts: tuple[str, ...]
    publish_url: str
    data_url: str
    home_url: str
    #: the option that says a note holds AI-made content, as the page writes it
    ai_label: str
    #: the page driver's file in ``bot_plugins/social/driver/``
    driver: str

    def limits(self) -> dict:
        """What the page shows while the person writes."""
        return {"title_min": self.title_min, "title_max": self.title_max, "body_min": self.body_min,
                "body_max": self.body_max, "tags_max": self.tags_max, "page_max": self.page_max}


PLATFORMS: dict[str, Platform] = {p.id: p for p in (
    Platform(
        id="xiaohongshu", names={"en": "Xiaohongshu", "zh": "小红书"},
        title_min=6, title_max=20, body_min=120, body_max=1000, tags_min=3, tags_max=8,
        page_px=(1080, 1440), page_max=18, profile="xiaohongshu-chrome",
        hosts=("creator.xiaohongshu.com", "edith.xiaohongshu.com"),
        publish_url="https://creator.xiaohongshu.com/publish/publish?source=official",
        data_url="https://creator.xiaohongshu.com/statistics/data-analysis",
        home_url="https://creator.xiaohongshu.com/new/home",
        ai_label="笔记含AI合成内容", driver="xiaohongshu.mjs"),
)}

