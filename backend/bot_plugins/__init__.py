"""The Bots that come with SwarmAI as plugins (docs/design/2026-12-30-all-bots-as-plugins.md), one
folder each: a new one is a folder here and its name below, and no other shared file.

This is the list the backend reads (``core.bots.plugins``), written out: a packaged backend
cannot look into a folder. It holds names only, and neither this file nor a plugin's
``__init__.py`` imports anything, so a plugin's rules (``manifest.py``) are read even when
the rest of it cannot be loaded.
"""
PLUGINS = (
    "inbox",
    "review",
    "github",
    "publishing",
    "signals",
)
