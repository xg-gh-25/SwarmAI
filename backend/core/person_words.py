"""person_words — check that words are the person's own: whole sentences of what they wrote.

A command that acts on the person's say-so (withdrawing a written entry,
``ingestion.withdraw_on_words``; setting a Bot's goal, ``bots.store``) takes their words
as proof: one whole sentence, or several in a row, of the person's text, compared in CDF's
normalization (``ingestion.pipeline_v2._quote_norm``), at least ``MIN_CHARS`` long once
normalized, a wide character (Chinese, Japanese, Korean) counting two (``long_enough``). A part of a sentence could drop a "never" or a "不要" and say the
opposite, so it never counts.

The checks lived in ``project_agent_rules`` until Brain rules were retired (design
docs/design/2026-12-01-project-agent-from-ddd.md §4): moved, not changed, so every record
written before reads the same (a record keeps ``quote_key`` of the words).

Key public symbols:
- ``MIN_CHARS``                 how long the person's words must be, normalized (``long_enough``)
- ``long_enough(said)``         whether *said* is that long, a wide character counting two
- ``RuleError``                 why the words cannot be taken (the command prints it)
- ``quote_key(said)``           sha256 of the normalized words: what a record keeps
- ``whole_sentences(said, text)`` whether *said* is whole sentences of *text*
- ``persons_words(session_id)`` (event id, authored text) of the session's latest user message
- ``rules_dir()``               where the retired Brain rules' verification records are
                                (kept, never deleted)

What this guards against is the agent's mistake (quoting what the person did not say, or a
piece of it); like every check made in the agent's own process, not a defence against an
agent built to get around it.
"""
from __future__ import annotations

import hashlib
import re
import unicodedata
from pathlib import Path

# how long the person's words must be once normalized, a wide character counting two: six
# Latin characters, or three Chinese ones ("撤掉吧"). A bare acknowledgement ("ok", "好的")
# stays short of it; a whole short instruction in Chinese ("现在就纠正") does not, as it
# did when every character counted one and five Chinese characters were refused
MIN_CHARS = 6
# what ends a sentence of the person's message: the words are one sentence or several in a
# row, never a part of one (a part can drop a "never" or a "不要" and say the opposite).
# A "." "!" "?" ends a sentence before a space, the end, a CJK character (Chinese written
# with half-width marks) or a closing quote or bracket, and not as the end of an
# abbreviation (i.e., e.g., etc., vs., any case): "v2.0" and "i.e. deploy" stay in their sentence
_SENTENCE_END = re.compile(
    r"[。！？\n]|(?<!\b[A-Za-z]\.[A-Za-z])(?<!\b(?i:etc))(?<!\b(?i:vs))[.!?]"
    r"(?=\s|$|[^\x00-\x7F]|[\"'”’)\]])")
_EDGE = " \t\r\n。！？.!?\"'“”‘’「」『』"


class RuleError(ValueError):
    """Why the person's words cannot be taken (the command prints it)."""


def rules_dir() -> Path:
    """Where the retired Brain rules' verification records are (one ``<brain>.jsonl``
    each), inside the directory the audit write gate protects. Kept as an audit; nothing
    writes it any more."""
    from config import get_app_data_dir
    return Path(get_app_data_dir()) / "state" / "pipeline_agent_audit" / "project_agent_rules"


def _norm(text: str) -> str:
    from core.ingestion.pipeline_v2 import _quote_norm
    return _quote_norm(text)


def long_enough(said: str) -> bool:
    """Whether *said*, normalized, is at least ``MIN_CHARS`` long, a wide or full-width
    character (East Asian Width W or F: Chinese, Japanese, Korean) counting two: it carries
    about what two Latin letters do."""
    text = _norm(said or "")
    return sum(2 if unicodedata.east_asian_width(ch) in "WF" else 1 for ch in text) >= MIN_CHARS


def quote_key(said: str) -> str:
    return hashlib.sha256(_norm(said).encode("utf-8")).hexdigest()


def whole_sentences(said: str, text: str) -> bool:
    """Whether *said* is one whole sentence of *text*, or several in a row, compared in CDF's
    normalization (case, width, whitespace and quotation marks do not count)."""
    target = _norm(said.strip(_EDGE))
    if not target:
        return False
    marks = list(_SENTENCE_END.finditer(text))
    starts = [0] + [m.end() for m in marks]
    ends = [m.start() for m in marks] + [len(text)]
    return any(_norm(text[i:j].strip(_EDGE)) == target for i in starts for j in ends if j > i)


def persons_words(session_id: str) -> tuple[str, str]:
    """(event id, authored text) of this session's latest user message, the person's words
    a command checks a quote against. Raises RuleError."""
    from core import session_inputs
    if not session_id:
        raise RuleError("no session id: run it from the desktop chat")
    event = session_inputs.latest_user_event_id(session_id)
    if not event:
        raise RuleError("this turn was not opened by your own message in the desktop chat "
                        "(a channel message cannot do this)")
    text = session_inputs.user_authored_text(event)
    if not text:
        raise RuleError("your message of this turn cannot be read back")
    return event, text
