"""The Social Bot's names and folders: data only, no import (``core.bots.manifest`` says what each
means; the backend does not start when it cannot be read)."""

IDS = ("social",)
#: a Bot of its own before; now a channel of this one
FORMER = {"xiaohongshu": "social"}
PLACE = 20

#: topics, posts, numbers and readers' comments; ``<folder>/work`` is what one session may read,
#: removed when it ends
PRIVATE_DIRS = {"Services/social": ("*/work",)}
