"""Whether the assistant that writes from a colleague's own account says who it is.

The workspace marks nothing: the account, its id and its flags are the colleague's. So only what
a message says of its writer counts.

**The mark** (``mark``) is certain: the message *begins* with the assistant's name and a colon, as
in ``:fleur_de_lis: Nova：Kim, one more thing``. Before the name may stand an emoji (Slack's
``:name:`` or the character), a mention, bold signs. With an emoji it is a mark whatever follows.
A bare "Nova:" is one only when what follows speaks to the person: a greeting ("Hi, ...", "你好，"),
their own name or mention with a comma ("Kim, ..."), and says nothing of an "it" that could be Nova.
Any other word there proves nothing ("Nova: Great, which port?", "Nova: Dublin, or where?"), and all
else ("Nova: our new cluster is up", "Nova：挂了，谁在看？", "Nova: which region?") may be about a
thing of that name: no mark. A quoted line and a name further on in the text are none.

**An introduction** (``introduces``) can be misread, so it is judged too: a sentence that begins by naming the assistant as the one
who writes ("This is Nova", "我是 Nova", "Nova here"; also as somebody's: "Kai, I'm Ana's assistant
Nova", "小刚，我是 Ana 的助手 Nova"), or a last line that is its signature.
A question, a quoted line, and "Nova's ..." or "Nova 的 ..." say nothing of the writer.

Public: ``mark``, ``Mark``, ``introduces``, ``usable_name``.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Iterable, Optional

_START = r"(?:^|[.!。！\n])[\s\"“]*(?:(?:hi|hello|hey|dear)\b[^,，.!。！\n]{0,30}[,，!！.]\s*|(?:你好|您好|大家好)[,，!！。]?\s*)?" \
         r"(?:(?!\S*(?:说|讲|问|写|道|said|says|wrote)[,，])[^\s,，.。!！?？:：;；\"“”]{1,16}[,，]\s*)?"
#: what may follow the name: anything else ("Nova's", "Nova team", "Nova 的", "Nova, our new
#: cluster") is not about the writer
_THEN = r"(?!\s*[,，(（—–-]\s*(?:our|the|a|an|my|your|this|that|我们的?|一个)\b(?![^.!?\n]{0,40}\b(?:assistant|agent|bot)\b))" \
        r"(?=\s*(?:$|[,.;:!()\n，。；：！（）—–-]|(?:and|from|here|speaking|writing|on behalf)\b))"

#: whose assistant it is: one word or name before "'s assistant" or "的助手"
_WHOSE_EN = r"[^\s,.!?'’]{1,20}['’]s\s+(?=(?:ai\s+)?assistant\b)(?:ai\s+)?"
_WHOSE_ZH = r"[^\s,，.。!！?？的]{1,20}\s*的\s*"


def usable_name(name: str) -> bool:
    """A name long enough to be told from a word, in letters and digits."""
    return bool(re.fullmatch(r"\w[\w .-]{1,38}", name)) and not name.isdigit()


#: an emoji as Slack writes it, or the character with what may follow it (variation, skin, joiner)
_SHORTCODE = r":[\w+'’&.-]{1,100}:(?::skin-tone-[2-6]:)?"
_EMOJI = (rf"(?:{_SHORTCODE}|(?:[\u231a\u231b\u23e9-\u23fa\u2600-\u26ff\u2702\u2705\u2708-\u270d\u270f\u2712\u2714\u2716\u271d"
          r"\u2721\u2728\u2733\u2734\u2744\u2747\u274c\u274e\u2753-\u2755\u2757\u2763\u2764\u27a1\u27b0\u27bf\u2b05-\u2b07"
          r"\u2b1b\u2b1c\u2b50\u2b55\U0001f000-\U0001faff][\ufe0e\ufe0f\u200d\U0001f3fb-\U0001f3ff\U000e0020-\U000e007f]{0,8}){1,8})")
_GAP = r"[\s\u200b\u2060\ufeff]*"
_MENTION = r"<@[UW][A-Z0-9]+(?:\|[^<>]*)?>"

#: a mention a server shows by its name; only taken for one right before an emoji
_SHOWN_NAME = r"@[\w.'’-]{1,40}(?: [\w.'’-]{1,40}){0,3}?[\s,，]{1,5}"
_GREETS = re.compile(r"(?:hi|hello|hey|good (?:morning|afternoon|evening)|你好|您好|早上好|下午好|晚上好)(?=[\s,，!！.。]|[^\x00-\x7f])[ ]?", re.IGNORECASE)
#: who is called: a mention or one or two words, then a comma; not the first of a list ("Kim, Lou and Ana own it")
_CALLS = re.compile(r"(?:<@(?P<id>[UW][A-Z0-9]+)(?:\|[^<>]*)?>|(?P<word>[^\s,，.。!！?？:：<>]{1,40})(?: [^\s,，.。!！?？:：<>]{1,40})?)\s*[,，!！]"
                    r"(?!\s*\S{1,40}?\s*(?:[,，、&]|\band\b|和))")
_OF_A_THING = re.compile(r"\b(?:it|its|it['’]s|this|that|they|them)\b|[它这那]", re.IGNORECASE)


@dataclass(frozen=True)
class Mark:
    name: str       # the assistant's, as the person wrote it in the settings
    rest: str       # the message without the mark


def mark(text: str, names: Iterable[str], me: Iterable[str] = ()) -> Optional[Mark]:
    """The mark *text* begins with, of one of *names*; None: it has none that is certain
    (module docstring). *me*: the ids and names the person goes by, for the form without an emoji."""
    for name in sorted(names, key=len, reverse=True):
        if not usable_name(name):
            continue
        who = r"\s+".join(re.escape(part) for part in name.split())
        found = re.match(rf"{_GAP}(?P<to>(?:{_MENTION}[\s,，、]*){{0,20}}|{_SHOWN_NAME}(?={_EMOJI}))[*_~]{{0,3}}(?P<emoji>(?:{_EMOJI}{_GAP}){{0,3}})[*_~]{{0,3}}{who}[*_~]{{0,3}}{_GAP}"
                         rf"(?:：|:(?!//|[\w+'’&.-]+:))[*_~]{{0,3}}{_GAP}", text or "", re.IGNORECASE)
        if found is None:
            continue
        rest = text[found.end():]
        if found["emoji"] or _speaks(rest, name, me):
            return Mark(name, (found["to"] + rest).strip())
    return None


def _speaks(rest: str, name: str, me: Iterable[str]) -> bool:
    """Whether what follows a bare "Nova:" is said by Nova to the person, not of a thing Nova."""
    if _OF_A_THING.search(rest) or re.search(rf"(?<!\w){re.escape(name)}(?!\w)", rest, re.IGNORECASE):
        return False
    greets = _GREETS.match(rest)
    after = rest[greets.end():] if greets else rest
    if greets and re.match(r"\s*[,，!！.。]", after):
        return True                     # "Hi, ...": nothing is greeted but a reader
    called = _CALLS.match(after)
    if called is None:
        return False
    mine = [m.strip().lower() for m in me if m.strip()]
    if called["id"]:
        return called["id"].lower() in mine
    word = called["word"].lower()
    return any(word in re.split(r"[\W_]+", m) or (len(word) > 2 and m.startswith(word)) for m in mine)


def introduces(text: str, name: str) -> bool:
    """Whether *text* says that *name* wrote it (module docstring)."""
    if not usable_name(name):
        return False
    lines = [ln for ln in (text or "").splitlines() if not ln.lstrip().startswith((">", "&gt;"))]
    said = "\n".join(lines).strip()
    who = re.escape(name)
    named = [rf"(?:this is|i am|i['’]m)\s+(?:the\s+|{_WHOSE_EN})?(?:assistant,?\s+)?{who}{_THEN}",
             rf"{who}\s+(?:here|speaking)\b(?!\s*[?？])",
             rf"(?:我是|这里是|这边是)\s*(?:(?:{_WHOSE_ZH})?(?:AI\s*)?(?:助理|助手))?\s*{who}{_THEN}"]
    if any(re.search(_START + pattern, said, re.IGNORECASE) for pattern in named):
        return True
    last = lines[-1].strip() if len(lines) > 1 else ""
    return bool(re.fullmatch(rf"(?:[-–—~*_ ]*){who}[*_ .]*", last, re.IGNORECASE))
