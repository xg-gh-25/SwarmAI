"""A dispatch's ``source_ref``: the outside object the task works on.

A short text that names one piece of outside work (a URL, or ``<kind>:<id>`` such as
``taskei#<uuid>``, ``github:owner/repo#123``, ``todo:<id>``). Generic: nothing parses it,
every value is treated the same and compared exactly, so two spellings of one object
(another case, its URL and its ``<kind>:<id>``) are two values: the agents that dispatch
name each kind of object one way (the s_swarm-out skill). core/swarm_out keeps at most
one open dispatch per value, so the same work is not sent twice by two sessions.
"""
from __future__ import annotations

import unicodedata
from typing import Any, Optional

#: the longest value kept (after trimming)
MAX_CHARS = 200


class SourceRefError(ValueError):
    """A value that cannot be a ``source_ref``; the message says why."""


def _bad_char(ch: str) -> bool:
    # C*: control, format (zero-width, bidi overrides), surrogate, private use, unassigned;
    # Zl / Zp: line and paragraph separators (the rule core/hive_alias applies to a name)
    cat = unicodedata.category(ch)
    return cat[0] == "C" or cat in ("Zl", "Zp")


def clean(value: Any) -> Optional[str]:
    """The value to keep: trimmed, None for a missing or empty one. Raises SourceRefError
    for a value that is not text, is longer than MAX_CHARS or holds a control character
    or a line break."""
    if value is None:
        return None
    if not isinstance(value, str):
        raise SourceRefError("source_ref is a text (a URL, or <kind>:<id>)")
    text = value.strip()
    if not text:
        return None
    if any(_bad_char(ch) for ch in text):
        raise SourceRefError("source_ref cannot contain control characters or line breaks")
    if len(text) > MAX_CHARS:
        raise SourceRefError(f"source_ref is at most {MAX_CHARS} characters")
    return text
