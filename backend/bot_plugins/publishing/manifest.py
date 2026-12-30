"""The publishing Bot's names and folders: data only, no import (``core.bots.plugins`` says what
each means and stops the backend when it cannot be read)."""

#: the platforms (``platforms.PLATFORMS``)
IDS = ("xiaohongshu",)

#: notes, numbers and readers' comments; ``<platform>/work`` is what one writing session may read,
#: removed when it ends
PRIVATE_DIRS = {"Services/social": ("*/work",)}
