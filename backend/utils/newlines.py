"""Newline style of a text file across an edit made in a browser.

A page's text box knows only ``\\n``, and ``GET /api/workspace/file`` serves text with
``\\n`` alone, so saving that text back would rewrite every line end of a CRLF file.
``keep_newlines`` gives the edited text the file's own line ends again.

Public: ``to_lf``, ``keep_newlines``.
"""
from __future__ import annotations

import re
from difflib import SequenceMatcher

_EOL = re.compile(r"\r\n|\r|\n")
#: lines of old × new past which the changed middle is not matched line by line
_MATCH_CELLS = 1_000_000


def to_lf(text: str) -> str:
    """*text* with every line end as ``\\n`` (what Python's text mode reads)."""
    return text.replace("\r\n", "\n").replace("\r", "\n")


def keep_newlines(old: str, new: str) -> str:
    """*new* (``\\n`` line ends) with the line ends of *old*, the file's raw text.

    One style in *old*: every line of *new* gets it. Mixed styles: a line *old* has too
    keeps its own end, a new line takes the end of the line before it. Only what lies
    between the unchanged start and end is matched, and past ``_MATCH_CELLS`` its lines
    count as new ones: the match is quadratic on repeated lines."""
    ends = _EOL.findall(old)
    new = to_lf(new)
    styles = set(ends)
    if not styles or styles == {"\n"}:
        return new
    if len(styles) == 1:
        return new.replace("\n", ends[0])
    a, b = _EOL.split(old), new.split("\n")
    head = 0
    while head < min(len(a), len(b)) and a[head] == b[head]:
        head += 1
    tail = 0
    while tail < min(len(a), len(b)) - head and a[-1 - tail] == b[-1 - tail]:
        tail += 1
    pairs = [(k, k) for k in range(head)]
    pairs += [(len(a) - 1 - k, len(b) - 1 - k) for k in range(tail)]
    mid_a, mid_b = a[head:len(a) - tail], b[head:len(b) - tail]
    if len(mid_a) * len(mid_b) <= _MATCH_CELLS:
        for i, j, n in SequenceMatcher(None, mid_a, mid_b, autojunk=False).get_matching_blocks():
            pairs += [(head + i + k, head + j + k) for k in range(n)]
    end_of = {j: ends[i] for i, j in pairs if i < len(ends)}
    out, last = [], ends[0]
    for j, line in enumerate(b):
        out.append(line)
        if j < len(b) - 1:
            last = end_of.get(j, last)
            out.append(last)
    return "".join(out)
