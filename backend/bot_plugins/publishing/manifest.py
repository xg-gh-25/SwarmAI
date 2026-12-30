"""The publishing Bot's names and folders: data only, no import (``core.bots.manifest`` says what
each means; the backend does not start when it cannot be read)."""

#: the platforms (``platforms.PLATFORMS``)
IDS = ("xiaohongshu",)
PLACE = 20

#: notes, numbers and readers' comments; ``<platform>/work`` is what one writing session may read,
#: removed when it ends
PRIVATE_DIRS = {"Services/social": ("*/work",)}
