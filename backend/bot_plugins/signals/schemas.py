"""The shapes of External Signals' routes (``routes.py``); the desktop mirror is in its own folder there."""
from __future__ import annotations

from typing import Literal, Optional

from pydantic import BaseModel, Field


class ItemHeat(BaseModel):
    """How hot an item is where it was found; comparable inside one unit only."""
    value: float
    unit: Literal["points", "stars_per_day", "stars_today", "trending", "upvotes"]


class TrendSource(BaseModel):
    """One feed item a pick cites."""
    title: str = ""
    source_label: str = ""
    item_id: Optional[str] = None
    url: str = ""
    less: bool = False            # the person asked for less like it


class TrendPoint(BaseModel):
    """One pick: what is moving and why it matters to the person. ``source_label``,
    ``item_id`` and ``url`` are its first source's."""
    title: str
    why: str
    source_label: str
    item_id: Optional[str] = None
    url: str = ""
    sources: list[TrendSource] = Field(default_factory=list)
    less: bool = False            # the person asked for less like it: like each of its sources


class RisingItem(BaseModel):
    """One row of the page's lists: a repository or a model."""
    title: str
    description: str = ""         # one line
    url: str = ""
    heat: Optional[ItemHeat] = None


class TrendDay(BaseModel):
    """One earlier day's pick of the feeds."""
    day: str                      # YYYY-MM-DD, local
    points: list[TrendPoint] = Field(default_factory=list)


class TrendSummaryOut(BaseModel):
    generated_at: Optional[str] = None
    points: list[TrendPoint] = Field(default_factory=list)
    feeds: int = 0
    day: str = ""                 # the day `points` were picked, YYYY-MM-DD local
    read_from: int = 0            # how many feed items arrived in the last 24 h
    earlier: list[TrendDay] = Field(default_factory=list)   # the days before, newest first
    repositories: list[RisingItem] = Field(default_factory=list)   # last 7 days, hottest first
    models: list[RisingItem] = Field(default_factory=list)         # last 7 days, hottest first


class FeedOut(BaseModel):
    """One feed of config.yaml ``feeds:`` (``bot_plugins.signals.feeds.config.parse_sources``)."""
    id: str
    name: str
    type: str
    enabled: bool = True
    managed_by: str = "manual"
    member_kind: Optional[str] = None
    member_count: int = 0
    members: list[str] = Field(default_factory=list)
    members_truncated: bool = False


class FeedsOut(BaseModel):
    sources: list[FeedOut]
