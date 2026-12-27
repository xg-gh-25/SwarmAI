"""What a document calls itself: the title a person reads in it, for lists of files.

A file name says where a file is (``weekly.html``, ``index.html``); the document says what
it is. ``title_of`` reads the start of a Markdown or HTML file: the ``title`` of its front
matter, else its first heading; an HTML page's ``<title>``, else its first ``<h1>``. None
when it has none, says only a placeholder ("Document", "Untitled"), or is another kind of
file: the caller then keeps the name. The text is data a file holds: plain, one line,
bounded, to be shown as text only.

Read once per file version (path, mtime, size). Blocking (one short read): call it off the
event loop.

Public: ``title_of``, ``TITLE_MAX``.
"""
from __future__ import annotations

import codecs
import html
import logging
import os
import re
from functools import lru_cache
from typing import Optional

import yaml

logger = logging.getLogger(__name__)

TITLE_MAX = 120
_HEAD_BYTES = 16 * 1024
_MARKDOWN = (".md", ".markdown")
_PAGE = (".html", ".htm")
#: titles that name nothing (compared in lower case)
_PLACEHOLDERS = frozenset({"document", "untitled", "index", "page", "title", "report", "readme", "new page"})
_FRONT = re.compile(r"\A---\r?\n(.*?)\r?\n---\r?\n", re.S)
#: a code block's first line (a ``` one has no other backtick), and what may close it
_FENCE = re.compile(r"[ ]{0,3}(`{3,}(?=[^`]*$)|~{3,})(.*)$")
_HEADING = re.compile(r"#{1,2}[ \t]+(.+?)(?:[ \t]+#+)?[ \t]*$")
#: where a page's own <title> can no longer be: an <svg> has a <title> too
_PAGE_BODY = re.compile(r"<(?:body|h1|svg)\b", re.I)
#: an icon drawn inside an attribute holds an <svg> of its own
_DATA_URL = re.compile(r"""=\s*(?:"data:[^"]*"|'data:[^']*')""", re.I)
_HTML_TITLE = re.compile(r"<title[^>]{0,200}>([^<]{1,400})</title", re.I)
_HTML_H1 = re.compile(r"<h1[^>]{0,400}>(.{1,1000}?)</h1", re.I | re.S)
_TAG = re.compile(r"<[^>]{0,400}>")
_LINK = re.compile(r"\[([^\]]{1,200})\]\([^)]{0,500}\)")
_BOLD = re.compile(r"\*\*(.{1,400}?)\*\*|^__(.{1,400})__$")


def _clean(raw: object) -> Optional[str]:
    if not isinstance(raw, str):
        return None
    text = "".join(c for c in " ".join(raw.split()) if c.isprintable()).strip()
    if not text or text.lower() in _PLACEHOLDERS:
        return None
    return text if len(text) <= TITLE_MAX else text[:TITLE_MAX - 1].rstrip() + "…"


def _of_page(head: str) -> Optional[str]:
    head = _DATA_URL.sub("", head)
    body = _PAGE_BODY.search(head)
    named = _HTML_TITLE.search(head, 0, body.start() if body else len(head))
    title = _clean(html.unescape(named.group(1))) if named else None
    if title:
        return title
    h1 = _HTML_H1.search(head)
    return _clean(html.unescape(_TAG.sub("", h1.group(1)))) if h1 else None


def _of_markdown(head: str) -> Optional[str]:
    front = _FRONT.match(head)
    if front:
        try:
            meta = yaml.safe_load(front.group(1))
        except Exception as exc:  # noqa: BLE001 — PyYAML raises KeyError, IndexError… too: the headings decide
            logger.debug("file_title: front matter that is not YAML (%s)", type(exc).__name__)
            meta = None
        title = _clean(meta.get("title")) if isinstance(meta, dict) else None
        if title:
            return title
        head = head[front.end():]
    fence = None
    for line in head.splitlines():
        mark = _FENCE.match(line)
        if mark:                        # a "#" line in a code block is a comment, not a heading
            run, rest = mark.groups()
            if fence is None:
                fence = run
            elif run[0] == fence[0] and len(run) >= len(fence) and not rest.strip():
                fence = None
            continue
        heading = None if fence else _HEADING.match(line)
        if heading:
            text = _LINK.sub(r"\1", heading.group(1)).strip()
            return _clean(_BOLD.sub(lambda m: m.group(1) or m.group(2), text).replace("`", ""))
    return None


@lru_cache(maxsize=4096)
def _read(path: str, _mtime_ns: int, _size: int) -> Optional[str]:
    try:
        with open(path, "rb") as f:
            data = f.read(_HEAD_BYTES)
        # the last character may be cut at the limit; other bytes that are not UTF-8 are
        # another encoding, whose words would come out wrong
        head = codecs.getincrementaldecoder("utf-8")().decode(data).lstrip("\ufeff")
    except (OSError, UnicodeDecodeError):
        return None
    return _of_page(head) if path.lower().endswith(_PAGE) else _of_markdown(head)


def title_of(path: "str | os.PathLike[str]") -> Optional[str]:
    """The title of the document at *path*, or None (see the module docstring)."""
    p = os.fspath(path)
    if not p.lower().endswith(_MARKDOWN + _PAGE):
        return None
    try:
        st = os.stat(p)
    except OSError:
        return None
    return _read(p, st.st_mtime_ns, st.st_size)
