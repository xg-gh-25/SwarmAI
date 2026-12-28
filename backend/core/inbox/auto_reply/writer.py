"""Whether the assistant that writes from a colleague's own account says who it is.

The workspace marks nothing: the account, its id and its flags are the colleague's. So only what
a message says of its writer counts: a sentence that begins by naming the assistant as the one
who writes ("This is Nova", "我是 Nova", "Nova here"; also as somebody's: "Kai, I'm Ana's assistant
Nova", "小刚，我是 Ana 的助手 Nova"), or a last line that is its signature.
A question, a quoted line, and "Nova's ..." or "Nova 的 ..." say nothing of the writer.

Public: ``introduces``, ``usable_name``.
"""
from __future__ import annotations

import re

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
