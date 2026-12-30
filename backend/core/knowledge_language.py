"""When a message and a Brain are in different languages, keyword recall cannot connect them.

Recall matches words (BM25 / FTS5, no vectors, no translation), so a message in one
language finds only the few entries of a Brain that happen to share its script, whatever
they are about: measured on a Brain written in English with a few old Chinese entries, the
same two or three of those came back for nearly every Chinese message, and none of the
English entries that answered it. The one who can bridge the two is the agent: it knows
what the message means and the Brain's vocabulary, and its own searches already use it. So
the project leg (``session_router._inject_ddd_for_active_project``) tells the agent to
search in the Brain's language, and drops the matches that are only accidental.

No model is called, no entry is rewritten and there is no word list to keep. Languages are
told apart by script (``runtime_hooks._classify_message_language``), so two languages of
one script (Spanish and English) count as the same.

Public:
- ``brain_languages(docs_text)`` -- language -> its share of a Brain's documents
- ``mismatch(message, docs_text)`` -- a ``Gap`` when the message's language is not the
  Brain's, else None
- ``accidental(gap, text, terms, need)`` -- whether a match says nothing about the subject
- ``search_note(project, gap)`` -- the line the agent is given
- ``named(shares)`` -- the languages of a share worth searching in, in words
"""
from __future__ import annotations

from collections import defaultdict
from typing import Mapping, NamedTuple, Optional

# A Brain's documents run to megabytes and one document can open with old entries in
# another language, so each is read as slices spread over its whole length, and a slice
# counts for the length it stands for.
_SLICES = 40
_SLICE_CHARS = 1_000

# Below this share, the entries in the message's language are leftovers that answer any
# message (measured: 4% of one Brain). Above it they are a part of the Brain recall can
# search, so its matches are kept (other Brains measured at 13-19%).
_LEFTOVER_SHARE = 0.1

_NAMES = {"zh": "Chinese", "ja": "Japanese", "ko": "Korean",
          "latin": "English (or another Latin-script language)"}


class Gap(NamedTuple):
    said: str           # the message's language
    written: str        # the language of more than half of the Brain
    leftover: bool      # the Brain has next to nothing in the message's language


def _language_of(text: str) -> Optional[str]:
    from core.runtime_hooks import _classify_message_language
    return _classify_message_language(text)


def _slices(text: str) -> list[str]:
    if len(text) <= _SLICES * _SLICE_CHARS:
        return [text[i:i + _SLICE_CHARS] for i in range(0, len(text), _SLICE_CHARS)]
    step = len(text) // _SLICES
    return [text[i * step:i * step + _SLICE_CHARS] for i in range(_SLICES)]


def brain_languages(docs_text: Mapping[str, str]) -> dict[str, float]:
    """``{language: share}`` of *docs_text*, by length; empty when nothing decides."""
    size: dict[str, float] = defaultdict(float)
    for text in docs_text.values():
        slices = _slices(text or "")
        for s in slices:
            if lang := _language_of(s):
                size[lang] += len(text) / len(slices)
    total = sum(size.values())
    return {lang: n / total for lang, n in size.items()} if total else {}


def named(shares: Mapping[str, float]) -> str:
    """The languages of *shares* (``brain_languages``) that are more than leftovers, the most
    used first, in words; English when nothing tells."""
    most = sorted((k for k, n in shares.items() if n >= _LEFTOVER_SHARE), key=lambda k: -shares[k])
    return " and ".join(_NAMES.get(k, k) for k in most) or _NAMES["latin"]


def mismatch(message: str, docs_text: Mapping[str, str]) -> Optional[Gap]:
    said = _language_of(message)
    if said is None:
        return None
    shares = brain_languages(docs_text)
    written = max(shares, key=lambda k: shares[k], default=None)
    if written is None or written == said or shares[written] <= 0.5:
        return None
    if {said, written} == {"zh", "ja"}:
        return None     # a short Japanese message in Kanji alone reads as Chinese
    return Gap(said, written, shares.get(said, 0.0) < _LEFTOVER_SHARE)


def accidental(gap: Gap, text: str, terms: list[str], need: int) -> bool:
    """Whether *text*, which covers *need* of *terms*, does so only by being one of the
    few entries in the message's language. A match on names both languages share
    (``ship_ledger``, "Hive" in a Chinese sentence) is about the subject and is kept."""
    if not gap.leftover or _language_of(text) != gap.said:
        return False
    from core.recall_filter import is_code_like
    shared = [t for t in terms if is_code_like(t) or t.isascii() != (gap.said == "latin")]
    low = text.lower()
    return sum(t in low for t in shared) < need


def search_note(project: str, gap: Gap) -> str:
    return (
        f"> **The message is in {_NAMES[gap.said]}, this Brain mostly in "
        f"{_NAMES[gap.written]}.** Recall matches words, so it could not search most of the "
        f"Brain for what the message is about. Before you decide or claim anything that "
        f"depends on what this project knows, search it yourself, with your own words for the "
        f"idea in the Brain's language: `\"$SWARM_BACKEND_BIN\" cognition find --project "
        f"{project} --query \"<words>\"`.\n")
