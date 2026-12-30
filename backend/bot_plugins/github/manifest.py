"""GitHub Community's names: data only, no import (``core.bots.manifest`` says what each means; the
backend does not start when it cannot be read)."""

IDS = ("github",)
PLACE = 10

#: the person's notifications, the comments proposed for them and what their jobs posted there
SOURCES = {"github": {"module": "bot_plugins.github.source", "label": ("GitHub", "GitHub")}}
