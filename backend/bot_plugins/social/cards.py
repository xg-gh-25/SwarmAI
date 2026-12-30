"""A note's pages: a list of cards (plain data) becomes one PNG per card at the platform's size.

The look is here and every text is escaped, so nothing a model wrote is ever HTML. ``SPEC`` is
the one description of the card types: ``clean`` checks a card against it, and the writing
session reads it in its brief. A text that does not fit is drawn a little smaller, down to the
last of ``SIZES``, then refused; so is a character this machine has no font for. A page never
goes out with cut text or empty boxes.

``cards_driver.mjs`` draws on the pinned Node and headless Chromium
(``core.feature_map.runtime``) behind the walls of ``core.artifact_thumbs``: Chromium's own
sandbox, a policy that allows only the page's own style, every request but the page itself
refused, a browser without network, and an environment that carries no key.

Everything here blocks: call it on a worker thread.

Public: ``SPEC``, ``ROOM``, ``COUNTED``, ``CardProblem``, ``DrawFailed``, ``plain``, ``width``, ``clean``, ``texts``, ``draw``.
"""
from __future__ import annotations

import json
import re
import shutil
import struct
import subprocess
import tempfile
import unicodedata
from html import escape
from pathlib import Path
from typing import Any

#: type -> field -> what it holds: a number is the most characters (counted by ``width``); ``?`` marks a field that may
#: be left out; ``[fewest, most, entry]`` is a list; two numbers are a row of two texts
SPEC: "dict[str, dict[str, Any]]" = {
    "big": {"tag": 12, "lines": [1, 4, 7], "note?": 60},
    "number": {"tag": 12, "a_label": 12, "a_num": 6, "a_note": 9, "b_label": 12, "b_num": 6, "b_note": 9},
    "compare": {"tag": 12, "title": 24, "left": 8, "right": 8, "rows": [2, 5, [40, 40]], "note?": 40},
    "text": {"tag?": 12, "title": 26, "paras": [1, 4, 190]},
    "list": {"tag?": 12, "title": 26, "items": [2, 5, {"head": 14, "text": 45}]},
    "steps": {"tag?": 12, "title": 26, "items": [2, 5, {"head": 14, "text": 45}]},
}
PARAS_TOGETHER = 190
#: how ``width`` counts, as the sessions read it in their brief
COUNTED = ("A character of these limits is as wide as it is high. What is drawn narrow (a Latin letter, a digit, a "
           "space and their punctuation) counts as half of one: a limit of 12 holds 12 Chinese characters or 24 letters.")
#: what a page surely holds beside the longest title: the fields' limits do not all fit at once
ROOM = {"compare": "4 rows with up to 18 characters a cell, or 2 rows with up to 40",
        "list": "5 items with a text of up to 18 characters, 4 with 30, or 3 with 45",
        "steps": "5 items with a text of up to 18 characters, 4 with 30, or 3 with 45"}

WIDTH = 360                                     # the layout's own width; drawn larger to the platform's
SIZES = (1.12, 1.06, 1.0, 0.95, 0.9, 0.85, 0.8, 0.75, 0.7)    # tried in turn; at the last, text is about 12 pt on a phone
DRAW_LIMIT_S = 240                              # a hang guard: a page takes well under a second

#: control characters, broken halves of characters, and what is drawn as nothing: a word could hide
#: from a check behind it (the joiner and the variants of an emoji stay)
_UNSEEN = re.compile("[\x00-\x08\x0b-\x1f\x7f-\x9f\xad\u034f\u061c\u115f\u1160\u17b4\u17b5\u180b-\u180f\u200b\u200c\u200e\u200f"
                     "\u2028-\u202e\u2060-\u206f\u3164\ud800-\udfff\ufeff\uffa0\ufff0-\ufffb\U000e0000-\U000e0fff]")


class CardProblem(Exception):
    """A card that cannot become a page. ``code`` and ``params``: a problem of a note."""

    def __init__(self, code: str, params: dict):
        super().__init__(f"{code} {params}")
        self.code, self.params = code, params


class DrawFailed(Exception):
    """This machine could not draw now; the cards are not at fault. ``code``:
    ``runtime_missing`` or ``draw_failed``, ``params``: its ``detail``."""

    def __init__(self, code: str, detail: str):
        super().__init__(f"{code}: {detail}")
        self.code, self.params = code, {"detail": detail}


# ── what a card holds ────────────────────────────────────────────────────────

def plain(text: str) -> str:
    """*text* without the characters nobody sees."""
    return _UNSEEN.sub("", text.replace("\r\n", "\n").replace("\r", "\n"))


def width(text: str) -> int:
    """How much room *text* takes, in the characters of ``SPEC`` (``COUNTED``), rounded up. What
    stands on another character, or is drawn as nothing, takes none."""
    halves = 0
    for ch in text:
        if unicodedata.category(ch) not in ("Mn", "Me", "Cf"):
            shape = unicodedata.east_asian_width(ch)        # "A": wide among Chinese, but a letter such as é never is
            halves += 2 if shape in "WF" or (shape == "A" and not ch.isalpha()) else 1
    return (halves + 1) // 2


def _fits(text: str, most: int, n: int) -> None:
    if (wide := width(text)) > most:
        raise CardProblem("card_too_long", {"card": n, "n": wide, "max": most})


def _text(value: Any, most: int, n: int, *, lines: int = 1) -> str:
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        value = str(value)
    if not isinstance(value, str):
        raise CardProblem("card_invalid", {"card": n})
    parts = [p for p in (" ".join(part.split()) for part in plain(value).split("\n")) if p]
    if lines == 1:
        parts = [" ".join(parts)]
    if len(parts) > lines:
        raise CardProblem("card_invalid", {"card": n})
    _fits("".join(parts), most, n)
    return "\n".join(parts)


def _value(spec: Any, value: Any, n: int, *, name: str = "") -> Any:
    if isinstance(spec, int):
        text = _text(value, spec, n, lines=2 if name == "title" else 1)
        if not text:
            raise CardProblem("card_invalid", {"card": n})
        return text
    if isinstance(spec, dict):
        return _fields(spec, value, n)
    if len(spec) == 2:
        if not isinstance(value, list) or len(value) != 2:
            raise CardProblem("card_invalid", {"card": n})
        return [_value(s, v, n) for s, v in zip(spec, value)]
    fewest, most, entry = spec
    if not isinstance(value, list) or not fewest <= len(value) <= most:
        raise CardProblem("card_invalid", {"card": n})
    return [_value(entry, v, n) for v in value]


def _fields(spec: dict, value: Any, n: int) -> dict:
    if not isinstance(value, dict):
        raise CardProblem("card_invalid", {"card": n})
    out = {}
    for field, inner in spec.items():
        name = field.rstrip("?")
        if name != field and value.get(name) in (None, ""):
            continue
        out[name] = _value(inner, value.get(name), n, name=name)
    return out


def clean(card: Any, n: int) -> dict:
    """*card*, the *n*-th of its note, with only the fields its type has, each a plain text
    within its limit. Raises ``CardProblem``."""
    kind = card.get("type") if isinstance(card, dict) else None
    if not isinstance(kind, str) or kind not in SPEC:
        raise CardProblem("card_invalid", {"card": n})
    out = {"type": kind, **_fields(SPEC[kind], card, n)}
    _fits("".join(out.get("paras", ())), PARAS_TOGETHER, n)
    return out


def texts(card: Any) -> "list[str]":
    """Every text of *card* a reader sees."""
    if isinstance(card, dict):
        return [t for k, v in card.items() if k != "type" for t in texts(v)]
    if isinstance(card, list):
        return [t for v in card for t in texts(v)]
    return [] if card is None else [str(card)]


# ── the look ─────────────────────────────────────────────────────────────────

CSS = """
*{box-sizing:border-box;margin:0}html{--k:1}body{background:#fff;font-family:FONTS}
.c{width:360px;height:HEIGHTpx;position:relative;overflow:hidden;padding:28px 28px 50px;color:#1F2733;
 font-weight:500;font-size:calc(16.5px*var(--k));line-height:1.65;overflow-wrap:break-word}
.tag{font-size:14px;font-weight:600;color:#5D6673;margin-bottom:8px}
.ft{position:absolute;left:28px;right:28px;bottom:20px;font-size:13px;color:#5D6673;display:flex;justify-content:space-between;gap:12px}
.ft span:first-child{overflow:hidden;white-space:nowrap;text-overflow:ellipsis}
h1{font-size:calc(33px*var(--k));line-height:1.28;font-weight:800;color:#16233A;margin-bottom:calc(18px*var(--k));white-space:pre-line}h1 span{display:inline-block;text-wrap:balance}
.m{color:#5D6673}
.big h1{font-size:calc(47px*var(--k));line-height:1.24;margin:34px 0 24px}.big h1 span{display:block;width:max-content}
.big p{border-top:4px solid #F2592A;padding-top:18px;font-size:calc(18px*var(--k));line-height:1.7;color:#3C4653}
.n{display:flex;flex-wrap:wrap;align-items:baseline;column-gap:9px;font-weight:700;font-size:calc(23px*var(--k));line-height:1.4}.n b{font-weight:800;line-height:1.05}.n span{white-space:nowrap}
.a{color:#9AA1AB}.b{color:#F2592A}.lb{font-weight:600;font-size:calc(20px*var(--k));color:#16233A}.lb.m{margin-top:calc(20px*var(--k));color:#5D6673}.rule{height:1px;background:#E3DFD6;margin:calc(24px*var(--k)) 0 calc(20px*var(--k))}
.cmp{display:grid;grid-template-columns:1fr 1fr;background:#fff;line-height:1.5;font-size:calc(16px*var(--k))}
.cmp>div{min-width:0;padding:calc(10px*var(--k)) 12px;border-bottom:1px solid #E3DFD6}.cmp .h{color:#fff;font-weight:700;border:0}
.it{margin-bottom:calc(15px*var(--k));line-height:1.52}.it b{display:block;color:#16233A;font-size:calc(19px*var(--k));line-height:1.45}
.st{display:grid;grid-template-columns:38px 1fr;margin-bottom:calc(14px*var(--k))}.st .it{margin:0;min-width:0}
.st i{font-style:normal;font-weight:800;font-size:calc(26px*var(--k));line-height:1.15;color:#F2592A}
p,.it{text-wrap:pretty}p+p{margin-top:calc(14px*var(--k))}.cmp+p{margin-top:calc(12px*var(--k))}
"""
_BACK = {"big": "#F4F1EA", "number": "#fff", "compare": "#F4F1EA", "text": "#FFFDF8", "list": "#EEF3F1", "steps": "#FFFDF8"}
#: macOS, Windows, then what Linux distributions carry; only for a Chinese page, since these
#: draw another language's Han characters in their Chinese form
_CHINESE = ('"PingFang SC","Microsoft YaHei","Noto Sans SC","Noto Sans CJK SC","Source Han Sans SC",'
            '"WenQuanYi Micro Hei",')


_PAUSE = re.compile(r"(?<=[，；：。！？])(?!$|[”’」』）])")


def _number_size(text: str, most: int) -> int:
    """The type size at which *text* takes at most the width of a page; a Han character is as
    wide as it is high, a digit about six tenths of that."""
    wide = sum(1 if unicodedata.east_asian_width(ch) in "WF" else 0.62 for ch in text)
    return min(most, int(265 / wide))


def _body(card: dict) -> str:
    """The inside of a cleaned card; the only place a text becomes HTML, always escaped."""
    kind = card["type"]
    e = {k: escape(v) for k, v in card.items() if isinstance(v, str)}
    tag = f'<div class="tag">{e["tag"]}</div>' if "tag" in e else ""
    if kind == "number":
        def side(s: str, size: int) -> str:
            big = _number_size(card[s + "_num"], size)
            return f'<div class="n {s}"><b style="font-size:calc({big}px*var(--k))">{e[s + "_num"]}</b><span>{e[s + "_note"]}</span></div>'
        return (f'{tag}<div class="lb m">{e["a_label"]}</div>{side("a", 96)}'
                f'<div class="rule"></div><div class="lb">{e["b_label"]}</div>{side("b", 118)}')
    if kind == "big":
        lines = "".join(f"<span>{escape(x)}</span>" for x in card["lines"])
        return f"{tag}<h1>{lines}</h1>" + (f'<p>{e["note"]}</p>' if "note" in e else "")
    # a title breaks after a comma rather than inside a word: nothing here knows where a Chinese word ends. (`balance`
    # is on the parts: on the whole it crashes a browser that finds no font at all)
    head = f'{tag}<h1>' + "\n".join("".join(f"<span>{escape(p)}</span>" for p in _PAUSE.split(line)) for line in card["title"].split("\n")) + "</h1>"
    if kind == "compare":
        rows = "".join(f"<div>{escape(a)}</div><div>{escape(b)}</div>" for a, b in card["rows"])
        return (f'{head}<div class="cmp"><div class="h" style="background:#1B8A6B">{e["left"]}</div>'
                f'<div class="h" style="background:#F2592A">{e["right"]}</div>{rows}</div>'
                + (f'<p class="m">{e["note"]}</p>' if "note" in e else ""))
    if kind == "text":
        return head + "".join(f"<p>{escape(p)}</p>" for p in card["paras"])
    items = [f'<div class="it"><b>{escape(i["head"])}</b>{escape(i["text"])}</div>' for i in card["items"]]
    if kind == "steps":
        items = [f'<div class="st"><i>{n}</i>{item}</div>' for n, item in enumerate(items, 1)]
    return head + "".join(items)


def page_html(card: dict, n: int, total: int, *, height: int, language: str, name: str = "") -> str:
    """The page of a cleaned *card*. *name*: whose account it is, at the foot of each page."""
    chinese = language.lower().startswith("zh")
    css = CSS.replace("FONTS", (_CHINESE if chinese else "") + "sans-serif").replace("HEIGHT", str(height))
    count = f"{n}/{total}" if n > 1 else ""
    return (f'<!doctype html><html lang="{escape(language)}"><meta charset="utf-8"><style>{css}</style>'
            f'<div class="c {card["type"]}" style="background:{_BACK[card["type"]]}"><div id="b">{_body(card)}</div>'
            f'<div class="ft"><span>{escape(name)}</span><span>{count}</span></div></div></html>')


# ── drawing ──────────────────────────────────────────────────────────────────

def draw(cards: "list[dict]", out: Path, *, platform: Any, language: str, name: str = "") -> "list[Path]":
    """Draw *cards* into the new folder *out* as ``01.png``, ``02.png``, … Blocking. Raises
    ``CardProblem`` when a card cannot become a page and ``DrawFailed`` when this machine cannot
    draw; *out* is gone then."""
    if not cards:
        raise CardProblem("no_pages", {})
    if len(cards) > platform.page_max:
        raise CardProblem("too_many_pages", {"n": len(cards), "max": platform.page_max})
    width, height = platform.page_px
    scale = width / WIDTH
    layout = round(height / scale)
    pages = [page_html(clean(c, n), n, len(cards), height=layout, language=language, name=plain(name))
             for n, c in enumerate(cards, 1)]
    from core import process_group
    from core.artifact_thumbs import _env
    from core.feature_map import runtime
    try:
        rt = runtime.ensure()
    except runtime.RuntimeUnavailable as exc:
        raise DrawFailed("runtime_missing", exc.reason[:300]) from exc
    out.mkdir()
    home = Path(tempfile.mkdtemp(prefix="browser-", dir=out.parent))
    try:
        done = process_group.run(
            [str(rt.node), str(Path(__file__).with_name("cards_driver.mjs")),
             (rt.playwright_pkg / "index.mjs").resolve().as_uri()],
            input=json.dumps({"pages": pages, "width": WIDTH, "height": layout, "scale": scale, "sizes": SIZES}).encode(),
            capture_output=True, timeout=DRAW_LIMIT_S, cwd=str(out), env={**_env(home), **rt.env()})
        if done.returncode != 0:
            why = " ".join(done.stderr.decode("utf-8", "replace").split())[:300]
            raise DrawFailed("draw_failed", why or f"the drawing program ended with {done.returncode}")
        found = json.loads(done.stdout)
        if found["problem"]:
            raise CardProblem(found["problem"], {"card": int(found["card"])})
        made = [out / f"{n:02d}.png" for n in range(1, len(cards) + 1)]
        for path in made:
            with path.open("rb") as fh:
                if struct.unpack(">II", fh.read(24)[16:]) != (width, height):
                    raise DrawFailed("draw_failed", f"{path.name} is not {width}x{height}")
        return made
    except BaseException as exc:
        shutil.rmtree(out, ignore_errors=True)
        if isinstance(exc, subprocess.TimeoutExpired):
            raise DrawFailed("draw_failed", f"no pages within {DRAW_LIMIT_S} s") from exc
        if isinstance(exc, (OSError, ValueError, KeyError, struct.error)):
            raise DrawFailed("draw_failed", f"{type(exc).__name__}: {exc}"[:300]) from exc
        raise
    finally:
        shutil.rmtree(home, ignore_errors=True)
