"""The message a channel shows while the assistant works, and what of a turn is the reply.

A channel gets no stream: the reply is posted once, when the turn ends. Until then one
placeholder message says, edited in place, what the assistant last wrote about its work and
how long it has been at it. A message sent while another one of the same chat is being
worked on gets its own placeholder at once, saying what it waits for.

Key exports:
    HeartbeatManager — one placeholder: start, note, begin, close
    TurnText — a turn's text: the lines written on the way, and the reply
    estimate_complexity — classify request weight for ack template selection
    reply_language — the placeholder's language for the triggering message
    pick_ack — the ack text in that language
"""
from __future__ import annotations

import asyncio
import logging
import random
import time
from dataclasses import dataclass, field
from typing import Optional

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Callable type aliases for adapter operations
# ---------------------------------------------------------------------------

# These are passed at construction so HeartbeatManager doesn't depend on
# any specific adapter interface. The gateway constructs lambdas/partials
# that match the adapter's actual methods.
from typing import Callable, Awaitable

PostFn = Callable[[str, str], Awaitable[Optional[str]]]  # (channel, text) -> ts
UpdateFn = Callable[[str, str, str], Awaitable[None]]    # (channel, ts, text) -> None
DeleteFn = Callable[[str, str], Awaitable[None]]         # (channel, ts) -> None


# ---------------------------------------------------------------------------
# Ack templates (human-like, varied), per reply language
# ---------------------------------------------------------------------------

# Reply languages with templates. Any other language gets English.
DEFAULT_LANGUAGE = "en"

ACK_TEMPLATES = {
    "zh": {
        "quick": [
            "看一下",
            "我查查",
            "让我翻一下",
            "稍等",
        ],
        "medium": [
            "好问题，让我理一下",
            "这个我得查下",
            "收到，看看",
            "让我想想",
        ],
        "heavy": [
            "这个比较多，我一步步看",
            "内容不少，我整理下再回你",
            "让我仔细看看，稍等",
            "有点复杂，需要查几个地方",
        ],
    },
    "en": {
        "quick": [
            "Looking",
            "Let me check",
            "One sec",
            "On it",
        ],
        "medium": [
            "Good question, let me sort it out",
            "Need to check this",
            "Got it, taking a look",
            "Let me think",
        ],
        "heavy": [
            "This is a big one, going through it",
            "Quite a lot here, I'll pull it together",
            "Let me look closely, one moment",
            "A bit involved, checking a few places",
        ],
    },
}

# The words around the agent's own line, per reply language
PLACEHOLDER = {
    "zh": {
        "waiting": "收到，做完手上这条就回你。",
        "stopped": "我这边停下了，这条没来得及答完，请再发一次。",
        "current": "手上这条：",
        "elapsed": "已用 {}",
        "seconds": "{} 秒",
        "minutes": "{} 分钟",
    },
    "en": {
        "waiting": "Got it. I'll answer this right after the one I'm on.",
        "stopped": "I was stopped before I could finish this one. Please send it again.",
        "current": "Working on: ",
        "elapsed": "{} so far",
        "seconds": "{} sec",
        "minutes": "{} min",
    },
}

#: How often the placeholder is compared with what it should say; it is edited only when
#: that changed (a new line, or the next minute).
REFRESH_SECONDS = 3
#: Before this the elapsed time says nothing the person does not see.
ELAPSED_FROM_SECONDS = 30


def reply_language(text: str) -> str:
    """The placeholder's language for a triggering message: "zh" or "en".

    Chinese when the message classifier (core.runtime_hooks) says Chinese, or
    when it stays silent on a message that is too short to classify but holds
    Han characters and no Kana or Hangul ("在吗"). Everything else is English,
    the only other language with templates.
    """
    try:
        from core.runtime_hooks import _classify_message_language, _script_counts
        lang = _classify_message_language(text or "")
        if lang == "zh":
            return "zh"
        if lang is None:
            counts = _script_counts(text or "")
            if counts["han"] and not counts["kana"] and not counts["hangul"]:
                return "zh"
    except Exception:
        logger.debug("reply_language: classifier failed", exc_info=True)
    return DEFAULT_LANGUAGE


# Heavy keywords that signal a complex request
HEAVY_KEYWORDS = [
    "dive deep", "深入", "分析", "research", "全面",
    "详细", "investigate", "comprehensive", "所有",
]


# ---------------------------------------------------------------------------
# Complexity estimation
# ---------------------------------------------------------------------------

def estimate_complexity(text: str) -> str:
    """Estimate request complexity: 'quick', 'medium', or 'heavy'.

    Based on message content weight and keywords.
    CJK-aware: counts CJK chars as 2 (they carry more information density).
    """
    lower = text.lower()

    # Heavy: explicit research keywords
    if any(kw in lower for kw in HEAVY_KEYWORDS):
        return "heavy"

    # Content weight: CJK chars count as 2
    weight = sum(2 if ord(c) > 0x2E80 else 1 for c in text)

    # Quick: short question
    if weight < 50 and ("?" in text or "？" in text):
        return "quick"
    if weight < 30:
        return "quick"

    return "medium"


def pick_ack(complexity: str, language: str = DEFAULT_LANGUAGE) -> str:
    """Pick a random ack template for the given complexity and reply language
    (see reply_language); a language without templates gets English."""
    by_level = ACK_TEMPLATES.get(language, ACK_TEMPLATES[DEFAULT_LANGUAGE])
    templates = by_level.get(complexity, by_level["medium"])
    return random.choice(templates)


# ---------------------------------------------------------------------------
# HeartbeatManager
# ---------------------------------------------------------------------------

@dataclass(eq=False)     # each is its own: kept in a set
class HeartbeatManager:
    """One placeholder message: posted, edited while the work goes on, then taken away.

    ``start`` posts it in the background, so the caller loses no time and no place in a
    queue. With *running* (who the chat is being answered by right now) it says what the
    message waits for, until ``begin`` turns it into this message's own. ``note`` is what
    the agent last wrote about its work. ``close`` deletes it, also when it is still being
    posted; ``stop`` leaves it saying that no answer came (the channel is going away).
    Nothing here raises: the reply never depends on it.
    """
    post_fn: PostFn
    update_fn: UpdateFn
    delete_fn: DeleteFn
    channel: str
    language: str = DEFAULT_LANGUAGE
    running: Optional[Callable[[], Optional["HeartbeatManager"]]] = None
    _line: str = ""
    _since: float = field(default_factory=time.monotonic)
    _ts: Optional[str] = None
    _posting: Optional[asyncio.Task] = None
    _refreshing: Optional[asyncio.Task] = None

    def start(self, ack: str = "") -> None:
        self._line = ack
        shown = self.render()
        self._posting = asyncio.create_task(self._post(shown))
        self._refreshing = asyncio.create_task(self._refresh(shown))

    def begin(self, ack: str) -> None:
        """The wait is over: from here it speaks for its own message, from zero."""
        self.running = None
        self._line = ack
        self._since = time.monotonic()

    def note(self, line: str) -> None:
        self._line = line

    def render(self) -> str:
        words = PLACEHOLDER.get(self.language, PLACEHOLDER[DEFAULT_LANGUAGE])
        if self.running is not None:
            other = self.running()
            if other is None or other is self:
                return words["waiting"]
            return f"{words['waiting']}\n{words['current']}{other._state(words)}"
        return self._state(words)

    def _state(self, words: dict) -> str:
        seconds = int(time.monotonic() - self._since)
        if seconds < ELAPSED_FROM_SECONDS:
            return self._line
        spent = (words["seconds"].format(ELAPSED_FROM_SECONDS) if seconds < 60
                 else words["minutes"].format(seconds // 60))
        return f"{self._line}\n_{words['elapsed'].format(spent)}_"

    async def _post(self, text: str) -> None:
        try:
            self._ts = await self.post_fn(self.channel, text)
        except Exception:
            logger.warning("Failed to post the placeholder message", exc_info=True)

    async def _refresh(self, shown: str) -> None:
        await asyncio.shield(self._posting)
        while self._ts:
            await asyncio.sleep(REFRESH_SECONDS)
            text = self.render()
            if text == shown:
                continue
            shown = text
            # An edit is never cut off: on a refused sign-in it runs the channel's own
            # recovery, which has to finish.
            await asyncio.shield(asyncio.ensure_future(self._edit(text)))

    async def _edit(self, text: str) -> None:
        try:
            await self.update_fn(self.channel, self._ts, text)
        except Exception:
            logger.debug("Failed to update the placeholder message", exc_info=True)

    async def _settle(self) -> None:
        """No more edits, and the id of a post still on its way is known."""
        if self._refreshing:
            self._refreshing.cancel()
            await asyncio.shield(self._posting)

    async def stop(self) -> None:
        await self._settle()
        if self._ts:
            await self._edit(PLACEHOLDER.get(self.language, PLACEHOLDER[DEFAULT_LANGUAGE])["stopped"])

    async def close(self) -> None:
        """Take the message away. A second call does nothing."""
        await self._settle()
        ts, self._ts = self._ts, None
        if ts:
            try:
                await self.delete_fn(self.channel, ts)
            except Exception:
                logger.debug("Failed to delete the placeholder message", exc_info=True)


# ---------------------------------------------------------------------------
# TurnText
# ---------------------------------------------------------------------------

#: The longest text before a call that is still a line about the work. In ten days of real
#: turns (4,152 such texts) 97% were shorter and one line; one in twenty had several
#: paragraphs, and those were findings and answers written before one more step.
_NOTE_MAX = 400
#: From here a line is long enough to be an answer that a shorter ending only follows up.
_ANSWER_MIN = 80


class TurnText:
    """What the assistant wrote in one turn, cut at its tool calls.

    One short line before a call is about the work: it is for the placeholder, not for the
    reply. Anything more before a call is content and stays in the reply, as does everything
    after the last call. An ending shorter than a long last line is a postscript ("Saved
    it.") to an answer given in that line, so the line stays too (of 1,142 real endings none
    was shorter than the line about the work before it); so it does when nothing follows. A
    short line goes even then: "Checking the calendar." is no part of the answer "At three."
    """

    def __init__(self) -> None:
        self._kept: list[str] = []
        self._open: list[str] = []
        self._note = ""
        self._taken = ""

    @property
    def answering(self) -> bool:
        """Something was written after the last call."""
        return bool("".join(self._open).strip())

    def add(self, text: str) -> None:
        self._open.append(text)

    def add_block(self, text: str) -> None:
        """A finished text block: the text streamed before it already, unless none was. One
        that arrives after its text was taken is not a second one."""
        if not self._open and text.strip() != self._taken:
            self._open.append(text)

    def call(self) -> str:
        """The assistant calls a tool: the line it wrote before that, or ""."""
        text = self._take()
        if not text:
            return ""
        if len(text) > _NOTE_MAX or "\n" in text:
            self._kept.append(text)
            self._note = ""
            return ""
        self._note = text
        return text

    def keep(self) -> None:
        """What was written so far belongs to the reply, whatever follows."""
        text = self._take()
        if text:
            self._kept.append(text)
            self._note = ""

    def replace_open(self, text: str) -> None:
        self._open = [text]

    def reply(self) -> str:
        ending = "".join(self._open).strip()
        note = self._note
        if (len(note) < _ANSWER_MIN or len(note) <= len(ending)) if ending else self._kept:
            note = ""
        return "\n\n".join(t for t in (*self._kept, note, ending) if t)

    def _take(self) -> str:
        text, self._open = "".join(self._open).strip(), []
        self._taken = text or self._taken
        return text
