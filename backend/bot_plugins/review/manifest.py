"""The names of the Bots that review code changes, and what they may publish: data only, no import
(``core.bots.manifest`` says what each means; the backend does not start when it cannot be read)."""

#: not offered with one click: a review Bot is made with its method (``s_bot-builder``)
INPUTS = {"code_review": {"work": "review", "keys": ("review", "method")}}

ACTIONS = {
    #: drafts only the person sees
    "draft_review": {"work": "review"},
    "publish_review": {"work": "review", "as_you": True, "choice": "publish",
                       "held": "publishing is yours: the comments stay drafts for you"},
    "resolve_review": {"work": "review", "as_you": True,
                       "held": "resolving is yours: the comments are kept for you"},
}

#: whether its comments are published once a review is done. An older version kept it in ``policy.json``
CHOICES = {"publish": {"file": "publish.json", "stops": True, "missing_is_change": True,
                       "words": "whether it publishes its comments",
                       "before": ("policy.json", ("policy", "act", "publish_review"), "auto")}}

RECORDS = ("review", "follow", "review_choice")
OPENINGS = ("[Bot review] SwarmAI started this session by itself, for one of the person's Bots, "
            "to review one revision of one change",)
ROUTES = ("review-sources",)

#: what was fetched for one review (a change's files, its diff), deleted when the review ends
SCRATCH = (".review",)
