"""How the Bots that review code changes plug into SwarmAI (``core.bots.contract.Plugin``): their input's
work, their keys of ``bot.yaml``, their choice to publish, their routes and measures."""
from __future__ import annotations

from bot_plugins.review.about import ABOUT
from bot_plugins.review.definition import DEFINITION
from bot_plugins.review.routes import ready, router, waiting
from bot_plugins.review.work import WORK
from core.bots.contract import Measure, Plugin

#: ``bot_plugins.review.review.measures``
MEASURES = {"reviewed_share": Measure("share", "up"), "review_ready_p90_s": Measure("seconds", "down"),
            "fixed_share_open": Measure("share", "up"), "fixed_share_merged": Measure("share", "up")}


def _start() -> None:
    """The code-review sources of the input register (one ``ReviewSources`` adapter fans out to them). GitHub's
    ``configured()`` is a look for ``gh`` on PATH, crux's an options file: ``install()`` starts nothing."""
    from bot_plugins.review.review_sources import crux, github
    github.install()
    crux.install()


PLUGIN = Plugin(router=router, start=_start, about=ABOUT, work={"review": WORK}, definition=DEFINITION, measures=MEASURES,
                ready=ready, waiting=waiting)
