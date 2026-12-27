"""The sentences of a chat message: what was said in it, as a person would read it aloud.

A list of chats shows one sentence of a chat (where it stopped, or what a search found).
It is always a WHOLE sentence of the message's own text blocks, never a slice of its JSON
or of the search index (which holds Chinese as overlapping pairs) and never a tool's text.

``sentences`` reads Markdown the way it is shown: headings, list items, table rows, quotes
and the lines of a code block each stand alone; the lines of a paragraph are one text, so a
sentence that runs over a line break is one sentence; the marks themselves are gone.

Public: ``own_text``, ``sentences``, ``first_statement``, ``sentence_holding``.
"""
from __future__ import annotations

import json
import re
import unicodedata
from dataclasses import dataclass
from typing import Any, Iterator, Optional

from core.cjk_index import _CJK_CLASS, expand_cjk_runs, expand_cjk_terms

#: the block the app adds when the person stops a turn: nobody said it
_STOPPED = re.compile(r"\s*---\s*\n\s*\*Stopped\*\s*\Z")

_FENCE = re.compile(r"\s{0,3}(`{3,}|~{3,})")
_HEADING = re.compile(r"\s{0,3}#{1,6}\s+(\S.*)")
_RULE = re.compile(r"\s{0,3}(?:(?:\*\s*){3,}|(?:-\s*){3,}|(?:_\s*){3,}|={3,}\s*)\Z")
_ITEM = re.compile(r"\s*(?:[-*+•]|\d{1,3}[.)、])\s+(?:\[[ xX]\]\s+)?")
_QUOTE = re.compile(r"\s{0,3}(?:>\s?)+")
_ROW = re.compile(r"\s*\|.*\|\s*\Z")
_ROW_RULE = re.compile(r"[\s|:\-]+\Z")
#: a line that is one bold phrase is a heading written without a "#"
_BOLD_LINE = re.compile(r"\s*(\*\*|__)(?!\s)[^*_]{1,200}\1\s*(?:[:：]\s*)?\Z")

#: a piece of `code`, held as it is while the text around it is read
_CODE = re.compile(r"(?<!`)(`)(?!`)([^`\n]{1,2000})`(?!`)|(?<!`)(``)(?!`)((?:[^`\n]|`(?!`)){1,2000})``(?!`)")
_LINK = re.compile(r"!?\[([^\[\]\n]{0,300})\]\([^()\n]{0,2000}(?:\([^()\n]{0,300}\)[^()\n]{0,300})?\)")
_AUTOLINK = re.compile(r"<((?:https?|mailto):[^<>\s]{1,2000})>")
_TAG = re.compile(r"</?(?:a|b|code|em|i|kbd|span|strong|sub|sup|u)\b[^<>\n]{0,300}>", re.I)
#: a tag that parts words
_BLOCK_TAG = re.compile(r"</?(?:br|details|div|p|summary)\b[^<>\n]{0,300}>", re.I)
_EM_STAR = re.compile(r"(?<![\w*])\*(?=[^\s*])([^*\n]{1,500}?)(?<=\S)\*(?![\w*])")
_EM_LINE = re.compile(r"(?<!\w)_(?=[^\s_])([^_\n]{1,500}?)(?<=\S)_(?!\w)")
_STRONG_LINE = re.compile(r"(?<!\w)__(?=\S)([^_\n]{1,500}?)(?<=\S)__(?!\w)")
_ESCAPE = re.compile(r"\\([\\`*_{}\[\]()#+\-.!|>~])")
_HELD = re.compile("\x00(\\d+)\x00")

_CJK = re.compile(f"[{_CJK_CLASS}\u3000-\u303f\uff00-\uffef]")
_CLOSERS = "\"'”’」』）)】》\\]*_"
_END = re.compile(
    f"[。！？!?…]+[{_CLOSERS}]*"            # one that ends a sentence wherever it stands
    f"|(?<!\\.)\\.+[{_CLOSERS}]*(?=\\s|\\Z)")       # a full stop, only with a space after it
_ABBREVIATION = re.compile(r"(?:\b(?:e\.g|i\.e|cf|vs|etc|approx|resp|fig|no|dr|mr|mrs|ms|st)|\b(?:[A-Za-z]\.)+[A-Za-z]|(?:^|\s)[A-Za-z]|^\s*\d{1,3})\.\Z", re.I)

#: said alone they tell nothing about where a chat stopped (compared without case and marks)
_ACKNOWLEDGED = frozenset((
    "all done", "all set", "got it", "it is done", "it's done", "done and pushed", "sounds good", "will do",
    "完成", "完成了", "已完成", "都完成了", "全部完成", "做完了", "都做完了", "搞定", "搞定了", "好的", "好了", "收到",
    "明白", "明白了", "没问题", "是的", "可以", "可以的", "对的", "没错"))


@dataclass(frozen=True)
class _Part:
    text: str
    #: "text" is prose; "heading", "row" and "code" are no statement by themselves
    kind: str


def own_text(content: Any) -> str:
    """The text blocks of a stored message ``content`` (a block list, its JSON, or an old
    plain string), a blank line between two. Tools, thinking and products are left out."""
    if isinstance(content, str):
        try:
            parsed = json.loads(content)
        except ValueError:
            return content
        if not isinstance(parsed, (list, dict)):
            return content
        content = parsed
    if isinstance(content, dict):
        content = [content]
    if not isinstance(content, list):
        return ""
    texts = [b if isinstance(b, str) else b.get("text") for b in content
             if isinstance(b, str) or (isinstance(b, dict) and b.get("type") == "text")]
    return "\n\n".join(t for t in texts if isinstance(t, str) and t.strip() and not _STOPPED.fullmatch(t))


def _plain(text: str) -> tuple[str, list[str]]:
    """One piece of Markdown without its marks, and what stands in `code` in it: held apart
    (``_with_code`` puts it back), so nothing in it is read as a mark or as a sentence's end."""
    held: list[str] = []

    def hold(m: re.Match) -> str:
        code = m.group(2) or m.group(4)
        held.append(code.strip() or code)
        return f"\x00{len(held) - 1}\x00"

    text = _CODE.sub(hold, text.replace("\x00", ""))
    text = _LINK.sub(r"\1", text)
    text = _TAG.sub("", _BLOCK_TAG.sub(" ", _AUTOLINK.sub(r"\1", text)))
    text = text.replace("**", "").replace("~~", "")
    text = _EM_LINE.sub(r"\1", _EM_STAR.sub(r"\1", _STRONG_LINE.sub(r"\1", text)))
    return " ".join(_ESCAPE.sub(r"\1", text).split()), held


def _with_code(text: str, held: list[str]) -> str:
    return _HELD.sub(lambda m: held[int(m.group(1))], text)


def _joined(lines: list[str]) -> str:
    """The lines of one paragraph: no space between two Chinese characters."""
    out = lines[:1]
    for before, line in zip(lines, lines[1:]):
        out.append(line if _CJK.match(before[-1]) and _CJK.match(line[0]) else f" {line}")
    return "".join(out)


def _parts(text: str) -> Iterator[_Part]:
    para: list[str] = []
    fence: Optional[str] = None

    def flush() -> Iterator[_Part]:
        if para:
            yield _Part(_joined(para), "heading" if len(para) == 1 and _BOLD_LINE.match(para[0]) else "text")
            para.clear()

    for line in text.splitlines():
        mark = _FENCE.match(line)
        if fence is not None:
            if mark and mark.group(1)[0] == fence[0] and len(mark.group(1)) >= len(fence) \
                    and not line[mark.end():].strip():
                fence = None
            elif line.strip():
                yield _Part(line, "code")
            continue
        if mark:
            yield from flush()
            fence = mark.group(1)
            continue
        quoted = _QUOTE.match(line)
        line = (line[quoted.end():] if quoted else line).rstrip()
        if not line or _RULE.match(line):
            yield from flush()
            continue
        heading = _HEADING.match(line)
        if heading or _ROW.match(line):
            yield from flush()
            if heading:
                yield _Part(heading.group(1).rstrip("# \t"), "heading")
            elif not _ROW_RULE.match(line):
                yield _Part(" · ".join(c.strip() for c in line.strip().strip("|").split("|") if c.strip()), "row")
            continue
        item = _ITEM.match(line)
        if item:
            yield from flush()
            line = line[item.end():]
        elif _BOLD_LINE.match(line) or (len(para) == 1 and _BOLD_LINE.match(para[0])):
            yield from flush()          # a bold line is a heading, whatever follows it
        if line.strip():
            para.append(line.strip())
    yield from flush()


def _split(text: str) -> Iterator[str]:
    """The sentences of one paragraph, whose code is still held."""
    start = 0
    for m in _END.finditer(text):
        rest = text[m.end():m.end() + 8]
        ahead = rest.lstrip()
        if m.group()[0] in "!?" and rest and not rest[0].isspace() and not _CJK.match(rest[0]):
            continue                    # inside a word or an address: a?b=c
        if m.group()[0] == "…" and ahead and ahead[0].islower():
            continue                    # a pause: "I moved it… the tests pass"
        if m.group()[0] == "." and ahead and (ahead[0].islower() or _ABBREVIATION.search(text[max(start, m.end() - 12):m.end()])):
            continue                    # "e.g. this", "etc. and"
        yield text[start:m.end()].strip()
        start = m.end()
    if text[start:].strip():
        yield text[start:].strip()


def _all(text: str) -> Iterator[_Part]:
    for part in _parts(text):
        if part.kind == "code":
            yield _Part(" ".join(part.text.split()), "code")
            continue
        plain, held = _plain(part.text)
        for s in (_split(plain) if part.kind == "text" else (plain,)):
            if s:
                yield _Part(_with_code(s, held), part.kind)


def sentences(text: str) -> list[str]:
    """Every sentence of *text*, in order (see the module docstring)."""
    return [p.text for p in _all(text)]


def _words(s: str) -> tuple[int, int]:
    """How many words, and how many Chinese (Japanese, Korean) characters."""
    return len(re.findall(r"[^\W_]+(?:['’.\-][^\W_]+)*", _CJK.sub(" ", s))), len(re.findall(f"[{_CJK_CLASS}]", s))


def _says_something(s: str) -> bool:
    words, chars = _words(s)
    bare = "".join(c for c in s if c.isalnum() or c in " '").strip().lower()
    if " ".join(bare.split()) in _ACKNOWLEDGED:
        return False
    if s.rstrip().endswith((":", "：")) and words <= 3 and chars <= 8:
        return False                    # "Result:", "改了什么："
    return words + chars >= 2 if words else chars >= 3


def first_statement(text: str) -> Optional[str]:
    """The first sentence of *text* that says something: not a heading, a table row or code,
    not "Done" or a label standing alone. None when there is none."""
    for p in _all(text):
        if p.kind == "text" and _says_something(p.text):
            said = p.text
            while said and unicodedata.category(said[0]) in ("So", "Sk", "Mn", "Cf"):
                said = said[1:].lstrip()        # a check mark or another sign in front
            return said
    return None


# ── the sentence that holds the searched words ──────────────────────────────
def _fold(s: str) -> str:
    """As the index compares: without case and accents."""
    return "".join(c for c in unicodedata.normalize("NFD", s.casefold()) if unicodedata.category(c) != "Mn")


#: a Latin word is found whole ("art" is not in "start"); "_" and "-" part words, as in the index
_LETTER = "0-9a-z\u00df-\u024f"


def _word(token: str) -> "re.Pattern[str]":
    parts = [re.escape(p) for p in re.findall(r"[^\W_]+", token)]
    return re.compile(f"(?<![{_LETTER}])" + r"[\W_]+".join(parts) + f"(?![{_LETTER}])")


class _Term:
    """One word of the query: how well a folded sentence holds it (0 to 1)."""

    def __init__(self, raw: str) -> None:
        self.runs: list[tuple[str, list[str] | None]] = []
        for token in re.findall(r"[\w\-]+", raw):
            for run in re.findall(f"[{_CJK_CLASS}]+|[^{_CJK_CLASS}]+", token):
                if _CJK.match(run):
                    self.runs.append((_fold(run), [_fold(p) for p in expand_cjk_runs(run, 24)[0]]))
                elif re.search(r"[^\W_]", run):
                    self.runs.append((_fold(run), None))
        self.words = [_word(run) if pairs is None else None for run, pairs in self.runs]

    def held(self, folded: str) -> float:
        got = 0.0
        for (run, pairs), word in zip(self.runs, self.words):
            if word is not None:
                got += 1.0 if word.search(folded) else 0.0
            elif run in folded:
                got += 1.0
            elif len(pairs or ()) > 1 and all(p in folded for p in pairs or ()):
                got += 0.5              # its pairs, apart from each other: what the index matched
        return got / len(self.runs) if self.runs else 0.0


def sentence_holding(text: str, query: str) -> Optional[str]:
    """The sentence of *text* that holds most of the words of *query* (the first of equals),
    whole. None when no sentence holds any of them."""
    terms = [t for t in (_Term(raw) for raw in query.split()[:32]) if t.runs]
    best, said = 0.0, None
    for p in _all(text) if terms and expand_cjk_terms(query) else ():
        folded = _fold(p.text)
        score = sum(t.held(folded) for t in terms)
        if score > best:
            best, said = score, p.text
            if best >= len(terms):
                break
    return said
