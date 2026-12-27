"""canvas_page — an HTML page as the Canvas preview shows it: the file's bytes, and a small
script after them (templates/canvas/page.js; design
docs/design/2026-12-27-canvas-review-in-place.md §3).

The file is never changed, and only a request that asks for it gets the script. The page
stays in its sandbox: the script and the app can only post messages to each other.

The script talks to no window but the app's. A local page can be framed by any website the
person visits, which cannot read it (the frame is another origin) and must not learn it
from this script: ``data-app`` names the App's origins, the list CORS and the Origin guard
use (core/app_origins), and the script stays silent in any other frame. On a Hive the App is
served from the page's own origin (``self``), as the Origin guard has it. ``null`` is no
origin of the App's, whatever the settings say: every sandboxed frame has it.

Appended after the last byte, wherever the page's text says ``</body>`` (it may do so inside
a script): an HTML parser puts what follows the end into the body. A page that ends inside an
open comment or script, or whose own policy allows no inline script, does not run it, and the
app then offers a comment on the whole file only.

Public: ``with_script``.
"""
from __future__ import annotations

import codecs
import functools
import html
import os


@functools.lru_cache(maxsize=1)
def _script() -> str:
    from utils.backend_bin import bundled_path
    return bundled_path("templates", "canvas", "page.js").read_text(encoding="utf-8")


def _app() -> str:
    from config import settings
    from core.app_origins import app_origins, dev_mode
    origins = app_origins(settings.cors_origins, dev=dev_mode(settings.debug))
    on_hive = ("self",) if os.environ.get("SWARMAI_MODE") == "hive" else ()
    return " ".join((*(o for o in origins if o and o != "null"), *on_hive))


def with_script(page: bytes) -> bytes:
    """*page* as it is, and the script after it, in the page's own encoding (the script is
    plain ASCII, so only a UTF-16 page needs another one)."""
    tag = f'\n<script data-app="{html.escape(_app())}">{_script()}</script>\n'
    encoding = ("utf-16-le" if page.startswith(codecs.BOM_UTF16_LE)
                else "utf-16-be" if page.startswith(codecs.BOM_UTF16_BE) else "ascii")
    return page + tag.encode(encoding)
