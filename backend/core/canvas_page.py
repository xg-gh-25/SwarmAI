"""canvas_page — an HTML page as the Canvas preview shows it: the file's bytes, a small script
before the page's own (templates/canvas/load.js) and one after them (templates/canvas/page.js;
design docs/design/2026-12-27-canvas-review-in-place.md §3).

The file is never changed, and only a request that asks for it gets the scripts. The page
stays in its sandbox: the scripts and the app can only post messages to each other.

The scripts talk to no window but the app's. A local page can be framed by any website the
person visits, which cannot read it (the frame is another origin) and must not learn it
from these scripts: ``data-app`` names the App's origins, the list CORS and the Origin guard
use (core/app_origins), and they stay silent in any other frame. On a Hive the App is
served from the page's own origin (``self``), as the Origin guard has it. ``null`` is no
origin of the App's, whatever the settings say: every sandboxed frame has it.

``load.js`` hears the page's scripts fail while it loads, so it has to be there before them: as
the first thing in the head. It never comes before the doctype (the page would be laid out by
other rules) or inside a tag or a comment; it takes itself out of the page before anything else
runs, and it is no text the parser puts anywhere else. ``page.js`` is appended after the last
byte, wherever the page's text says ``</body>`` (it may do so inside
a script): an HTML parser puts what follows the end into the body. A page that ends inside an
open comment or script, or whose own policy allows no inline script, does not run it, and the
app then offers a comment on the whole file only; ``load.js`` has run by then.

A large page is sent in parts (``in_parts``). A browser lays out what it has at one go: 2 MB
that came at once held up the whole app for a quarter of a second (WebKit; the frame shares the
app's thread), while the same bytes in parts are laid out part by part, no frame longer than
50 ms, with the top of the page there first (desktop/scripts/canvas-large-files).

Public: ``with_script``, ``in_parts``.
"""
from __future__ import annotations

import asyncio
import codecs
import functools
import html
import os
import re
from typing import AsyncIterator

# What may come before the first thing in the head, in a page's first characters: white space,
# comments, the doctype (and `<?xml …?>`, which HTML reads as a comment), then the tags of
# <html> and <head> where they are written. Each part is optional and possessive: it always
# matches, in one pass. An attribute is read as the HTML parser reads it (a `=` that no name
# comes before begins a name), since only a quoted value may hold a `>`; a tag with a quote
# that never ends is none.
_SPACE = r"(?:\s|<!--(?:-?>|.*?--!?>)|<!(?!--)[^>]*>|<\?[^>]*>)*+"
_VALUE = r"""\s*+=\s*+(?:"[^"]*+"|'[^']*+'|(?!["'])[^\s>]*+)|(?!\s*+=\s*+["'])"""
_TAG = rf"(?:<{{}}(?=[\s/>])(?:[\s/]++|(?:=[^\s/>=]*+|[^\s/>=]++)(?:{_VALUE}))*+>)?+"
_BEFORE_HEAD = re.compile(_SPACE + _TAG.format("html") + _SPACE + _TAG.format("head"), re.S | re.I | re.A)
_LOOKED_AT = 1 << 20               # bytes; a page with more than that before its head gets it earlier
_BOMS = ((codecs.BOM_UTF8, "latin-1", "ascii"), (codecs.BOM_UTF16_LE, "utf-16-le", "utf-16-le"),
         (codecs.BOM_UTF16_BE, "utf-16-be", "utf-16-be"))

#: How much of a page a browser gets at once, and the time to lay it out before the next part.
PART_BYTES = 200_000
PART_PAUSE_S = 0.03
#: A page of many megabytes comes in no more parts than this (its pauses would add up).
MOST_PARTS = 60


@functools.lru_cache(maxsize=2)
def _script(name: str) -> str:
    from utils.backend_bin import bundled_path
    return bundled_path("templates", "canvas", name).read_text(encoding="utf-8")


def _app() -> str:
    from config import settings
    from core.app_origins import app_origins, dev_mode
    origins = app_origins(settings.cors_origins, dev=dev_mode(settings.debug))
    on_hive = ("self",) if os.environ.get("SWARMAI_MODE") == "hive" else ()
    return " ".join((*(o for o in origins if o and o != "null"), *on_hive))


def with_script(page: bytes) -> bytes:
    """*page* as it is, with the one script before its own and the other after it, in the
    page's own encoding (both are plain ASCII, so only a UTF-16 page needs another one)."""
    bom, read_as, encoding = next((b for b in _BOMS if page.startswith(b[0])), (b"", "latin-1", "ascii"))
    first = page[len(bom):len(bom) + _LOOKED_AT]
    unpaired = "strict"                                 # latin-1 reads any byte
    if len(bom) == 2:                                   # UTF-16: whole units; half a pair stays two bytes
        first, unpaired = first[:len(first) & ~1], "surrogatepass"
    at = len(bom) + len(_BEFORE_HEAD.match(first.decode(read_as, unpaired)).group().encode(read_as, unpaired))
    app = html.escape(_app())
    start, end = (f'<script data-app="{app}">{_script(name)}</script>' for name in ("load.js", "page.js"))
    return b"".join((page[:at], start.encode(encoding), page[at:], f"\n{end}\n".encode(encoding)))


async def in_parts(page: bytes) -> AsyncIterator[bytes]:
    """*page*, a part at a time; one that is not large comes at once."""
    size = max(PART_BYTES, -(-len(page) // MOST_PARTS))
    for at in range(0, max(len(page), 1), size):
        if at:
            await asyncio.sleep(PART_PAUSE_S)
        yield page[at:at + size]
