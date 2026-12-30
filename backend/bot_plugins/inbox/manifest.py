"""The Inbox Bot's names and what it may send: data only, no import (``core.bots.manifest`` says what
each means; the backend does not start when it cannot be read)."""

#: ``Bots/inbox/`` is the person's once a work channel is connected
TEMPLATES = {"inbox": "templates/bots/inbox"}
PLACE = 0
COUNTED = True

#: the person's work channels: every message source no other Bot names
OTHER_SOURCES = True

INPUTS = {
    "inbox": {"add": True, "kept_by": "inbox", "legacy": True},
    "calendar": {"add": True},
}

#: automatic replies. Changed outside the page it reads as off and is set aside
#: (``bot_plugins.inbox.auto_reply.settings``): never a record a confirm keeps, or confirming would turn them on
CHOICES = {"auto_reply": {"file": "auto_reply.json", "stops": False, "yes": ("mode", "on")}}
SENDS = {"inbox-reply": ("inbox", "auto_reply")}
