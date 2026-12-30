"""External Signals' names: data only, no import (``core.bots.manifest`` says what each means; the
backend does not start when it cannot be read)."""

IDS = ("signals",)
PLACE = 30

#: the feeds; an item's kind is ``feed:<type>``
SOURCES = {"feed": {"module": "bot_plugins.signals.source", "label": ("Feeds", "信息流"),
                    "by_author": ("feed:rss",)}}
