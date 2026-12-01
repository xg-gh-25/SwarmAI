#!/usr/bin/env python3
"""Export a rendered deck to a PPTX file whose text is editable, with or without a template.

Input: a folder of slide pictures named ``NN-<id>.png`` (NN starts at 01, in page
order), as ``work.py`` writes them to ``out/slides/``, and the deck's text layer
(``out/text-layer/``, next to ``out/slides/`` unless ``--text-layer`` names it): per page
``NN-<id>.json``, the text blocks measured in the rendered page, and ``NN-<id>.png``, the
page with that text hidden (``work_render.py``, ``TEXT_LAYER_JS``).

By default every page becomes one slide with the text-free picture as its background and
each text block as a native PowerPoint text box over it: at the measured position (pixels
scaled to EMU), with the measured runs (a bold word or a coloured word inside a sentence
stays its own run), size, weight, style, colour, letter spacing, alignment, line spacing
and rotation; no autofit; a one-line block does not wrap, a longer one wraps at the
measured width. Fonts: each run's Latin typeface is the deck's own family (generic and
browser-only families map to fonts Office has), and its East-Asian typeface is the deck's
CJK family or an Office CJK font, so Chinese never falls back to a Latin font. Text the
renderer could not turn into a box (gradient text, SVG text, ...) stays in the picture.
The result names the fonts the text boxes use (``fonts``) and those a typical Office install
on Windows or macOS lacks (``fonts_office_lacks``: not in Microsoft's Office cloud fonts list,
``office_fonts.txt``, or a macOS-only family), with a note: PowerPoint shows another font for
those on a computer that does not have them.

``--pictures`` gives the all-picture export instead: each page is one picture (the full
render ``NN-<id>.png``) and has no text box; no text layer is read. Use it for a deck
whose look text boxes cannot reproduce.

Without a template, the slide size follows the picture's aspect ratio (or ``--size``).

With a template (``--template T.pptx``):
  * the first N template slides (``--keep-head``) and the last M (``--keep-tail``)
    are kept exactly as they are: their shapes and text are never changed;
  * for each page, template slide I (``--base-index``, 1-based) is copied as the
    base, so its footer, logo and other shapes stay; the picture goes into the base's
    content area (its largest empty content placeholder, or else the slide area
    without the header and footer shapes), keeping the picture's aspect ratio, and the
    text boxes go over it with the same scale and offset (font sizes scaled with it);
  * empty placeholders on the new content slides are removed, so no
    "Click to add text" shows;
  * the other template slides (between head and tail, the base included) are not
    in the result; PowerPoint sections and custom shows are updated to match, and
    the template file itself is never written.
  * charts, embedded objects, SmartArt and comments on the base slide, and links
    from it to slides that leave the deck, are not copied (each slide must own its
    own; the result notes it). Kept template slides are never changed, even when they
    link to a slide that leaves the deck (the result notes that too).

After writing, the script opens the result again and checks it: slide count, kept
slides unchanged, one picture per content page, every text block of every content page
present as a text frame with the same text at its place, no duplicate shape id on a
content slide, no empty placeholder left, sections in deck order.

Usage:
  export_pptx.py --slides out/slides --out out/deck.pptx [--size 1920x1080]
  export_pptx.py --slides out/slides --out out/deck.pptx --pictures
  export_pptx.py --slides out/slides --out out/deck.pptx \
      --template brand.pptx --keep-head 2 --base-index 3 --keep-tail 2

Exit codes: 0 = written and checked, 1 = the result failed its check,
2 = usage or environment error (bad arguments, missing files or text layer, no python-pptx).
"""
from __future__ import annotations

import argparse
import copy
import json
import math
import os
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path

try:
    from lxml import etree
    from PIL import Image
    from pptx import Presentation
    from pptx.dml.color import RGBColor
    from pptx.enum.shapes import MSO_SHAPE_TYPE, PP_PLACEHOLDER
    from pptx.enum.text import MSO_ANCHOR, MSO_AUTO_SIZE, PP_ALIGN
    from pptx.opc.constants import RELATIONSHIP_TYPE as RT
    from pptx.oxml.ns import qn
    from pptx.util import Emu
except ImportError as exc:  # pragma: no cover - environment problem
    print(f"export_pptx: python-pptx and Pillow are needed ({exc}). "
          "Install them with: python3 -m pip install --user python-pptx", file=sys.stderr)
    sys.exit(2)

SLIDE_NAME_RE = re.compile(r"^(\d+)-(.+)\.png$", re.IGNORECASE)
R_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
P_NS = "http://schemas.openxmlformats.org/presentationml/2006/main"
A_NS = "http://schemas.openxmlformats.org/drawingml/2006/main"
P14_NS = "http://schemas.microsoft.com/office/powerpoint/2010/main"  # slide sections

# The long side of a slide without a template: 13.333 in, the standard 16:9 width.
LONG_SIDE_EMU = 12192000
MIN_SIDE_EMU = 914400        # 1 in, the smallest slide side PowerPoint allows
MAX_SIDE_EMU = 51206400      # 56 in, the largest

# Placeholder types that can hold the page picture.
CONTENT_PH = {
    PP_PLACEHOLDER.BODY, PP_PLACEHOLDER.OBJECT, PP_PLACEHOLDER.PICTURE,
    PP_PLACEHOLDER.CHART, PP_PLACEHOLDER.TABLE, PP_PLACEHOLDER.ORG_CHART,
    PP_PLACEHOLDER.MEDIA_CLIP, PP_PLACEHOLDER.BITMAP, PP_PLACEHOLDER.VERTICAL_BODY,
    PP_PLACEHOLDER.VERTICAL_OBJECT,
}
# Relationships of a slide that belong to that slide alone and are not copied.
SKIP_RELS = {RT.SLIDE_LAYOUT, RT.NOTES_SLIDE}
# Parts that belong to one slide: a copy of the base does not get them, and the
# shape that shows them is left out. Everything else (images and their effect
# layers, media, hyperlinks, tags, ...) is shared by the copies, so no logo or
# footer is lost to a relationship kind this list does not know.
PER_SLIDE_RELS = {
    RT.CHART, RT.COMMENTS, RT.OLE_OBJECT, RT.PACKAGE,
    RT.DIAGRAM_DATA, RT.DIAGRAM_LAYOUT, RT.DIAGRAM_QUICK_STYLE, RT.DIAGRAM_COLORS,
    "http://schemas.microsoft.com/office/2007/relationships/diagramDrawing",
    "http://schemas.microsoft.com/office/2018/10/relationships/comments",
}


class UsageError(Exception):
    """Bad arguments or input files (exit 2)."""


@dataclass
class Box:
    x: int
    y: int
    w: int
    h: int

    @property
    def bottom(self) -> int:
        return self.y + self.h

    def contains(self, other: "Box", slack: int = 1) -> bool:
        return (other.x >= self.x - slack and other.y >= self.y - slack
                and other.x + other.w <= self.x + self.w + slack
                and other.bottom <= self.bottom + slack)


# ---------------------------------------------------------------- input


def find_slides(folder: Path) -> list[Path]:
    """Return the ``NN-<id>.png`` files of ``folder`` in page order."""
    if not folder.is_dir():
        raise UsageError(f"slides folder not found: {folder}")
    found = []
    for p in folder.iterdir():
        m = SLIDE_NAME_RE.match(p.name)
        if m and p.is_file():
            found.append((int(m.group(1)), p.name, p))
    if not found:
        raise UsageError(f"no slide pictures named NN-<id>.png in {folder}")
    found.sort()
    return [p for _, _, p in found]


def image_size(path: Path) -> tuple[int, int]:
    try:
        with Image.open(path) as im:
            w, h = im.size
    except Exception as exc:  # noqa: BLE001 - any unreadable file is a usage error
        raise UsageError(f"cannot read picture {path}: {exc}") from exc
    if w <= 0 or h <= 0:
        raise UsageError(f"picture has no size: {path}")
    return w, h


def parse_size(text: str) -> tuple[int, int]:
    m = re.fullmatch(r"\s*(\d+)\s*[xX]\s*(\d+)\s*", text or "")
    if not m or int(m.group(1)) == 0 or int(m.group(2)) == 0:
        raise UsageError(f"--size must look like 1920x1080, got {text!r}")
    return int(m.group(1)), int(m.group(2))


def slide_emu(w: int, h: int) -> tuple[int, int]:
    """Slide width and height in EMU for a w:h canvas (long side = 13.333 in)."""
    if w >= h:
        sw, sh = LONG_SIDE_EMU, round(LONG_SIDE_EMU * h / w)
    else:
        sw, sh = round(LONG_SIDE_EMU * w / h), LONG_SIDE_EMU
    if min(sw, sh) < MIN_SIDE_EMU:
        raise UsageError(f"aspect ratio {w}x{h} is too extreme for a slide "
                         "(the short side would be under 1 inch)")
    return sw, sh


def fit(img_w: int, img_h: int, area: Box) -> Box:
    """The largest box with the picture's aspect ratio, centred in ``area``."""
    scale = min(area.w / img_w, area.h / img_h)
    w, h = int(img_w * scale), int(img_h * scale)
    return Box(area.x + (area.w - w) // 2, area.y + (area.h - h) // 2, w, h)


# ---------------------------------------------------------------- text layer

TEXT_LAYER_DIR = "text-layer"     # work_render.TEXT_LAYER_DIR, next to the slides folder
BACKGROUND_NAME = "Pollinate background"
TEXT_NAME = "Pollinate text {n}"
ALIGNS = {"left": PP_ALIGN.LEFT, "right": PP_ALIGN.RIGHT, "center": PP_ALIGN.CENTER,
          "justify": PP_ALIGN.JUSTIFY}

# CSS generic families and families only a browser or one platform has, mapped to the font
# Office ships with (the Liberation, Arimo/Tinos/Cousine fonts Chromium uses on Linux have
# the metrics of Arial, Times New Roman and Courier New).
OFFICE_FONT = {
    "sans-serif": "Arial", "system-ui": "Arial", "ui-sans-serif": "Arial", "ui-rounded": "Arial",
    "-apple-system": "Arial", "blinkmacsystemfont": "Arial",
    "serif": "Times New Roman", "ui-serif": "Times New Roman",
    "monospace": "Courier New", "ui-monospace": "Courier New",
    "cursive": "Comic Sans MS", "fantasy": "Impact",
    "liberation sans": "Arial", "arimo": "Arial",
    "liberation serif": "Times New Roman", "tinos": "Times New Roman",
    "liberation mono": "Courier New", "cousine": "Courier New",
}
GENERIC = {"serif", "sans-serif", "monospace", "cursive", "fantasy", "system-ui", "ui-sans-serif",
           "ui-serif", "ui-monospace", "ui-rounded", "emoji", "math", "fangsong",
           "-apple-system", "blinkmacsystemfont"}
# East-Asian typefaces when the deck names none: fonts every Office install has.
EA_DEFAULT = {"serif": "SimSun", "ui-serif": "SimSun"}
EA_FALLBACK = "Microsoft YaHei"
CJK_FAMILY_RE = re.compile(
    r"(?i)(\b(sc|tc|hk|jp|kr|cjk)\b|[\u3040-\u30ff\u3400-\u9fff\uac00-\ud7af]|yahei|pingfang|"
    r"hiragino|heiti|songti|kaiti|fangsong|simsun|simhei|dengxian|mingliu|jhenghei|meiryo|"
    r"yu gothic|yu mincho|ms gothic|ms mincho|malgun|batang|gulim|dotum|source han|wenkai|"
    r"zcool|yozai|smiley sans|lxgw|hanyi|stheiti|stsong|stkaiti)")
# The fonts Office has on Windows and macOS (Microsoft's cloud fonts list, office_fonts.txt)
# and the macOS system families a deck may name, which Office on Windows lacks. A font a
# PPTX names outside both is substituted by PowerPoint on a computer that does not have it
# installed; the export says which (``office_lacks``).
OFFICE_FONTS_FILE = Path(__file__).resolve().with_name("office_fonts.txt")
MACOS_ONLY_FONTS = {
    "pingfang sc", "pingfang tc", "pingfang hk", "hiragino sans", "hiragino sans gb",
    "hiragino mincho pron", "hiragino kaku gothic pron", "songti sc", "songti tc", "heiti sc",
    "heiti tc", "kaiti sc", "stheiti", "stsong", "stkaiti", "helvetica", "helvetica neue",
    "avenir", "avenir next", "menlo", "monaco", "geneva", "lucida grande", "sf pro",
    "sf pro display", "sf pro text", "new york", "apple color emoji", "apple sd gothic neo",
}


def office_fonts():
    """The lower-cased families of office_fonts.txt, or None when it cannot be read."""
    try:
        lines = OFFICE_FONTS_FILE.read_text(encoding="utf-8").splitlines()
    except OSError:
        return None
    return {ln.strip().lower() for ln in lines if ln.strip() and not ln.startswith("#")} or None


def office_lacks(fonts):
    """``[{"font", "missing_on"}]`` for each named font a typical Office install on Windows
    or macOS lacks: ``missing_on`` is ``["Windows", "macOS"]``, or ``["Windows"]`` for a macOS
    system family. Theme references (``+mn-lt``) are not font names. None when the list of
    Office fonts cannot be read: then nothing is known, which is not "every font is missing"."""
    has = office_fonts()
    if has is None:
        return None
    out = []
    for name in sorted({f for f in fonts if f and not f.startswith("+")}, key=str.lower):
        key = name.lower()
        if key in has:
            continue
        out.append({"font": name, "missing_on": ["Windows"] if key in MACOS_ONLY_FONTS else ["Windows", "macOS"]})
    return out


def office_note(lacking: list[dict]) -> str:
    both = [f["font"] for f in lacking if len(f["missing_on"]) == 2]
    win = [f["font"] for f in lacking if f["missing_on"] == ["Windows"]]
    parts = []
    if both:
        parts.append(f"{', '.join(both)} {'is' if len(both) == 1 else 'are'} not installed with Office "
                     f"on Windows or macOS")
    if win:
        parts.append(f"{', '.join(win)} {'is' if len(win) == 1 else 'are'} on macOS only")
    return ("fonts Office lacks: " + "; ".join(parts) + ". PowerPoint shows another font there unless "
            "the font is installed on that computer (install it there, or cut --pptx-pictures for a "
            "deck whose look must not change)")


KANA_RE = re.compile(r"[\u3040-\u30ff]")
HANGUL_RE = re.compile(r"[\uac00-\ud7af\u1100-\u11ff]")
HAN_RE = re.compile(r"[\u3400-\u9fff\uf900-\ufaff\U00020000-\U0002fa1f]")


@dataclass
class Page:
    """One content page: the picture on the slide and, when editable, its text blocks."""
    name: str                      # NN-<id>.png, the full render
    background: Path               # the text-free picture (editable) or the full render
    width: int                     # the background's size in pixels
    height: int
    blocks: list = field(default_factory=list)
    kept: list = field(default_factory=list)
    web_fonts: dict = field(default_factory=dict)


def css_families(value: str) -> list[str]:
    """The names of a CSS font-family list, without quotes."""
    names = re.findall(r"""\s*(?:"([^"]*)"|'([^']*)'|([^,]+))\s*(?:,|$)""", value or "")
    return [(a or b or c).strip() for a, b, c in names if (a or b or c).strip()]


def map_fonts(family: str, web_fonts: dict) -> tuple[str, str]:
    """(Latin typeface, East-Asian typeface) for a run's CSS font-family list.

    Latin: the first family that is neither generic nor CJK (the deck's web font keeps its
    name: PowerPoint uses it when the font is installed and substitutes one otherwise);
    browser-only and generic families map to an Office font. East-Asian: the first CJK
    family (by the loaded web font's unicode-range or by its name), else an Office CJK font.
    """
    latin = ea = generic = None
    for name in css_families(family):
        key = name.lower()
        if key in GENERIC:
            generic = generic or key
            continue
        if web_fonts.get(name) or CJK_FAMILY_RE.search(name):
            ea = ea or name
        elif latin is None:
            latin = OFFICE_FONT.get(key, name)
    if latin is None:
        latin = ea or OFFICE_FONT.get(generic or "sans-serif") or "Arial"
    if ea is None:
        ea = EA_DEFAULT.get(generic or "", EA_FALLBACK)
    return latin, ea


CJK_CHAR_RE = re.compile(r"[\u1100-\u11ff\u2e80-\u9fff\uac00-\ud7af\uf900-\ufaff\ufe30-\ufe4f"
                         r"\uff00-\uffef\U00020000-\U0002fa1f]")


def script_pieces(text: str) -> list[str]:
    """``text`` cut where it changes between CJK and other characters (spaces stay with
    the piece before them), so a CJK run can carry its language while ',' and digits next
    to it keep the Latin font, as PowerPoint itself writes mixed text."""
    pieces: list[str] = []
    kind = None
    for ch in text:
        k = None if ch.isspace() else bool(CJK_CHAR_RE.match(ch))
        if pieces and (k is None or k == kind or kind is None):
            pieces[-1] += ch
            if kind is None:
                kind = k
        else:
            pieces.append(ch)
            kind = k
    return pieces


def lang_of(text: str) -> str | None:
    if KANA_RE.search(text):
        return "ja-JP"
    if HANGUL_RE.search(text):
        return "ko-KR"
    if HAN_RE.search(text):
        return "zh-CN"
    return None


def _num(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def _check_run(run, where: str) -> None:
    if not isinstance(run, dict) or not isinstance(run.get("text"), str):
        raise UsageError(f"{where}: a run has no text")
    if not isinstance(run.get("family"), str):
        raise UsageError(f"{where}: a run has no font family")
    if not (_num(run.get("font_px")) and run["font_px"] > 0):
        raise UsageError(f"{where}: a run has no font size")
    color = run.get("color")
    if not (isinstance(color, list) and len(color) == 4 and all(_num(c) for c in color)
            and all(0 <= c <= 255 for c in color[:3]) and 0 <= color[3] <= 1):
        raise UsageError(f"{where}: a run's colour is not [r, g, b, alpha]")
    for key in ("weight", "letter_spacing_px", "baseline"):
        if key in run and not _num(run[key]):
            raise UsageError(f"{where}: a run's {key} is not a number")
    shadow = run.get("shadow")
    if shadow is not None and not (isinstance(shadow, dict)
                                   and all(_num(shadow.get(k)) for k in ("x", "y", "blur"))
                                   and isinstance(shadow.get("color"), list)
                                   and len(shadow["color"]) == 4
                                   and all(_num(c) for c in shadow["color"])):
        raise UsageError(f"{where}: a run's shadow is not {{x, y, blur, color}}")


def _check_layer(data, path: Path) -> None:
    """Refuse a text layer that is not the renderer's shape (exit 2, the file named)."""
    if not isinstance(data, dict) or data.get("schema") != 1:
        raise UsageError(f"{path}: not a text layer (schema 1)")
    if not (_num(data.get("w")) and _num(data.get("h")) and data["w"] > 0 and data["h"] > 0):
        raise UsageError(f"{path}: the layer has no page size")
    if not isinstance(data.get("blocks"), list):
        raise UsageError(f"{path}: the layer has no blocks list")
    for i, block in enumerate(data["blocks"], 1):
        where = f"{path} block {i}"
        if not isinstance(block, dict) or not isinstance(block.get("text"), str) \
                or not block["text"].strip():
            raise UsageError(f"{where}: no text")
        box = block.get("box")
        if not (isinstance(box, list) and len(box) == 4 and all(_num(v) for v in box)
                and box[2] >= 0 and box[3] >= 0):
            raise UsageError(f"{where}: the box is not [x, y, w, h]")
        if block.get("align") not in ALIGNS or not isinstance(block.get("wrap"), bool):
            raise UsageError(f"{where}: no alignment or wrap")
        for key in ("rot", "line_height_px", "indent_px"):
            if not _num(block.get(key)):
                raise UsageError(f"{where}: {key} is not a number")
        runs = block.get("runs")
        if not isinstance(runs, list) or not runs:
            raise UsageError(f"{where}: no runs")
        for run in runs:
            _check_run(run, where)
        if "".join(r["text"] for r in runs) != block["text"]:
            raise UsageError(f"{where}: the runs do not add up to the block's text")


def load_pages(pictures: list[Path], layer_dir: Path | None) -> list[Page]:
    """The pages to export. With ``layer_dir`` (editable) every page needs its text layer:
    ``NN-<id>.json`` and the text-free ``NN-<id>.png`` of the same size as the slide."""
    pages = []
    for pic in pictures:
        if layer_dir is None:
            w, h = image_size(pic)
            pages.append(Page(pic.name, pic, w, h))
            continue
        js, bg = layer_dir / (pic.stem + ".json"), layer_dir / pic.name
        if not js.is_file() or not bg.is_file():
            missing = js if not js.is_file() else bg
            raise UsageError(f"the text layer of {pic.name} is missing ({missing}); render the "
                             "deck with its text layer (work.py does for the pptx format), or "
                             "export pictures only with --pictures")
        try:
            data = json.loads(js.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise UsageError(f"cannot read the text layer {js}: {exc}") from exc
        _check_layer(data, js)
        w, h = image_size(bg)
        if (w, h) != (round(data["w"]), round(data["h"])):
            raise UsageError(f"{bg} is {w}x{h}, its text layer says {data['w']}x{data['h']}")
        fonts = {}
        for f in data.get("web_fonts") or []:
            if isinstance(f, dict) and isinstance(f.get("family"), str):
                fonts[f["family"]] = bool(f.get("cjk"))
        kept = [k for k in data.get("kept_as_picture") or [] if isinstance(k, dict)]
        pages.append(Page(pic.name, bg, w, h, data["blocks"], kept, fonts))
    return pages


def text_box(block: dict, k: float, at: Box) -> tuple[int, int, int, int]:
    """The block's (left, top, width, height) in EMU on a slide whose picture is at ``at``
    and drawn ``k`` EMU per pixel."""
    x, y, w, h = block["box"]
    return (at.x + round(x * k), at.y + round(y * k), max(1, round(w * k)), max(1, round(h * k)))


def _srgb(parent, color: list) -> None:
    clr = etree.SubElement(parent, qn("a:srgbClr"))
    clr.set("val", "%02X%02X%02X" % tuple(int(round(c)) for c in color[:3]))
    if color[3] < 1:
        etree.SubElement(clr, qn("a:alpha")).set("val", str(int(round(color[3] * 100000))))


def _style_run(r, run: dict, k: float, web_fonts: dict, used: set) -> None:
    font = r.font
    font.size = Emu(round(run["font_px"] * k))
    font.bold = run.get("weight", 400) >= 600
    font.italic = bool(run.get("italic"))
    if run.get("underline"):
        font.underline = True
    rpr = r._r.get_or_add_rPr()
    color = run["color"]
    font.color.rgb = RGBColor(*(int(round(c)) for c in color[:3]))
    if color[3] < 1:
        clr = rpr.find(qn("a:solidFill")).find(qn("a:srgbClr"))
        etree.SubElement(clr, qn("a:alpha")).set("val", str(int(round(color[3] * 100000))))
    shadow = run.get("shadow")
    if shadow:
        fx = etree.Element(qn("a:effectLst"))
        sh = etree.SubElement(fx, qn("a:outerShdw"))
        sh.set("blurRad", str(max(0, round(shadow["blur"] * k))))
        sh.set("dist", str(round(math.hypot(shadow["x"], shadow["y"]) * k)))
        sh.set("dir", str(round((math.degrees(math.atan2(shadow["y"], shadow["x"])) % 360) * 60000)))
        sh.set("algn", "ctr")
        sh.set("rotWithShape", "0")
        _srgb(sh, shadow["color"])
        rpr.find(qn("a:solidFill")).addnext(fx)
    latin, ea = map_fonts(run["family"], web_fonts)
    font.name = latin
    ea_el = etree.Element(qn("a:ea"))
    ea_el.set("typeface", ea)
    rpr.find(qn("a:latin")).addnext(ea_el)
    used.update((latin, ea))
    lang = lang_of(r.text)
    if lang:
        rpr.set("lang", lang)
        rpr.set("altLang", "en-US")
    spacing = run.get("letter_spacing_px") or 0
    if spacing:
        rpr.set("spc", str(round(spacing * k / 127)))          # hundredths of a point
    if run.get("strike"):
        rpr.set("strike", "sngStrike")
    if run.get("caps") in ("all", "small"):
        rpr.set("cap", run["caps"])
    if run.get("baseline"):
        rpr.set("baseline", str(int(run["baseline"] * 1000)))


def add_text_block(slide, block: dict, n: int, k: float, at: Box, web_fonts: dict,
                   used: set):
    """One measured text block as a text box: measured place, runs, no autofit, no insets."""
    left, top, width, height = text_box(block, k, at)
    shape = slide.shapes.add_textbox(Emu(left), Emu(top), Emu(width), Emu(height))
    shape.name = TEXT_NAME.format(n=n)
    if block["rot"]:
        shape.rotation = block["rot"]
    tf = shape.text_frame
    tf.word_wrap = block["wrap"]
    tf.auto_size = MSO_AUTO_SIZE.NONE
    tf.margin_left = tf.margin_right = tf.margin_top = tf.margin_bottom = Emu(0)
    tf.vertical_anchor = MSO_ANCHOR.TOP
    p = tf.paragraphs[0]
    p.alignment = ALIGNS[block["align"]]
    if not block.get("line_height_normal"):
        p.line_spacing = Emu(round(block["line_height_px"] * k))
    ppr = p._p.get_or_add_pPr()
    if block.get("rtl"):
        ppr.set("rtl", "1")
    if block["indent_px"] > 0:
        ppr.set("marL", "0")
        ppr.set("indent", str(round(block["indent_px"] * k)))
    last = None
    for run in block["runs"]:
        for j, piece in enumerate(run["text"].split("\n")):
            if j:
                br = p._p.add_br()
                brpr = etree.SubElement(br, qn("a:rPr"))
                brpr.set("sz", str(round(run["font_px"] * k / 127)))
            for part in script_pieces(piece):
                r = p.add_run()
                r.text = part
                _style_run(r, run, k, web_fonts, used)
        last = run
    if last is not None:
        p._p.get_or_add_endParaRPr().set("sz", str(round(last["font_px"] * k / 127)))
    return shape


def place_page(slide, page: Page, area: Box, used: set) -> Box:
    """The page's picture fitted in ``area`` and, when editable, its text boxes over it."""
    b = fit(page.width, page.height, area)
    pic = slide.shapes.add_picture(str(page.background), Emu(b.x), Emu(b.y), Emu(b.w), Emu(b.h))
    if page.blocks:
        pic.name = BACKGROUND_NAME
    k = b.w / page.width
    for n, block in enumerate(page.blocks, 1):
        add_text_block(slide, block, n, k, b, page.web_fonts, used)
    return b


def layer_notes(pages: list[Page], used: set, notes: list[str]) -> None:
    for n, page in enumerate(pages, 1):
        if page.kept:
            what = "; ".join(f"{k.get('reason', '?')}: '{str(k.get('text', ''))[:40]}'"
                             for k in page.kept[:4])
            more = f" and {len(page.kept) - 4} more" if len(page.kept) > 4 else ""
            notes.append(f"page {n} ({page.name}): {len(page.kept)} text block(s) stay in the "
                         f"picture, not editable ({what}{more})")
    if used:
        notes.append("fonts in the text boxes: " + ", ".join(sorted(used)))


# ---------------------------------------------------------------- no template


def build_plain(pages: list[Page], size: tuple[int, int] | None, notes: list[str],
                fonts: set | None = None):
    canvas = size or (pages[0].width, pages[0].height)
    sw, sh = slide_emu(*canvas)
    prs = Presentation()
    prs.slide_width, prs.slide_height = Emu(sw), Emu(sh)
    layout = min(prs.slide_layouts, key=lambda lay: len(lay.placeholders))
    full = Box(0, 0, sw, sh)
    used: set = set()
    for page in pages:
        iw, ih = page.width, page.height
        if abs(iw / ih - canvas[0] / canvas[1]) > 0.01 * canvas[0] / canvas[1]:
            notes.append(f"{page.name}: aspect {iw}x{ih} differs from the slide "
                         f"{canvas[0]}x{canvas[1]}; it is fitted inside, not stretched")
        slide = prs.slides.add_slide(layout)
        for ph in list(slide.placeholders):
            ph._element.getparent().remove(ph._element)
        place_page(slide, page, full, used)
    layer_notes(pages, used, notes)
    if fonts is not None:
        fonts.update(used)
    return prs


# ---------------------------------------------------------------- template


def _box(shape) -> Box | None:
    try:
        x, y, w, h = shape.left, shape.top, shape.width, shape.height
    except Exception:  # noqa: BLE001 - a placeholder with nothing to inherit from
        return None
    if None in (x, y, w, h):
        return None
    return Box(int(x), int(y), int(w), int(h))


def _ph_type(shape):
    try:
        return shape.placeholder_format.type
    except Exception:  # noqa: BLE001
        return None


def _is_empty_placeholder(shape) -> bool:
    """A text placeholder with no text and no field: it shows only a prompt."""
    if not shape.is_placeholder:
        return False
    el = shape._element
    if el.tag != f"{{{P_NS}}}sp":
        return False  # a picture, table or chart placeholder has content
    if el.findall(f".//{{{A_NS}}}fld"):
        return False  # slide number, date: a field that shows a value
    text = shape.text_frame.text if shape.has_text_frame else ""
    return not text.strip()


def _shows_master_shapes(*cslds_owners) -> bool:
    return all(o._element.get("showMasterSp") not in ("0", "false") for o in cslds_owners)


def content_area(base, slide_w: int, slide_h: int, notes: list[str]) -> tuple[Box, object | None]:
    """Where the picture goes on a copy of ``base``, and the placeholder it replaces.

    1. The largest content placeholder (body, object, picture, ...) on the base
       slide; sample content in it is replaced by the picture.
    2. Else the slide without the header and footer shapes: every visible shape of
       the slide, its layout and (when shown) its master counts, except very large
       ones (backgrounds and side bars). A shape whose centre is in the upper half
       is header, in the lower half footer.
    """
    candidates = []
    for shape in base.shapes:
        if shape.is_placeholder and _ph_type(shape) in CONTENT_PH:
            b = _box(shape)
            if b and b.w > 0 and b.h > 0:
                candidates.append((b.w * b.h, b, shape))
    if candidates:
        _, b, shape = max(candidates, key=lambda c: c[0])
        if not _is_empty_placeholder(shape):
            notes.append(f"the content placeholder '{shape.name}' on the base slide has "
                         "sample content; the picture replaces it on every page")
        others = [c[2].name for c in candidates
                  if c[2] is not shape and not _is_empty_placeholder(c[2])]
        if others:
            notes.append("these placeholders on the base slide have content and stay on "
                         "every page: " + ", ".join(others))
        return b, shape

    chrome = [s for s in base.shapes if not _is_empty_placeholder(s)]
    layout = base.slide_layout
    chrome += [s for s in layout.shapes if not s.is_placeholder]
    if _shows_master_shapes(base, layout):
        chrome += [s for s in layout.slide_master.shapes if not s.is_placeholder]
    top, bottom = 0, slide_h
    for s in chrome:
        b = _box(s)
        if b is None or b.h > 0.5 * slide_h or b.w * b.h > 0.5 * slide_w * slide_h:
            continue
        if b.y + b.h / 2 < slide_h / 2:
            top = max(top, b.bottom)
        else:
            bottom = min(bottom, b.y)
    pad = int(0.04 * slide_h)
    area = Box(pad, top + pad, slide_w - 2 * pad, bottom - top - 2 * pad)
    if area.h < 0.25 * slide_h or area.w <= 0:
        notes.append("the base slide leaves little room between header and footer; "
                     "the picture uses the whole slide minus a margin")
        area = Box(pad, pad, slide_w - 2 * pad, slide_h - 2 * pad)
    return area, None


def _remap_rids(element, mapping: dict[str, str]) -> None:
    for el in element.iter():
        for key, value in el.attrib.items():
            if key.startswith(f"{{{R_NS}}}") and value in mapping:
                el.set(key, mapping[value])


def _drop_skipped(csld, skipped: set[str]) -> None:
    """Remove what refers to a relationship the copy does not get.

    A hyperlink element is removed on its own (the shape stays); any other element
    (a chart, an embedded object, SmartArt) takes its whole top-level shape.
    """
    hlinks = {f"{{{A_NS}}}hlinkClick", f"{{{A_NS}}}hlinkHover"}
    hits = [el for el in csld.iter()
            if any(k.startswith(f"{{{R_NS}}}") and v in skipped for k, v in el.attrib.items())]
    tree = csld.spTree
    for el in hits:
        target = el
        if el.tag not in hlinks:
            while target.getparent() is not None and target.getparent() is not tree:
                target = target.getparent()
        parent = target.getparent()
        if parent is not None:
            parent.remove(target)


def copy_slide(prs, base, dropped_parts: set, notes: set[str]):
    """Append a new slide that looks like ``base``: same layout, background, shapes.

    The copy shares the base's parts, except the per-slide ones (charts, comments,
    embedded objects, SmartArt: ``PER_SLIDE_RELS``) and links to slides that leave
    the deck, which would keep those slides in the file. Copies do not get those;
    ``notes`` says what was left out.
    """
    new = prs.slides.add_slide(base.slide_layout)
    mapping, skipped = {}, set()
    for rid, rel in base.part.rels.items():
        if rel.reltype in SKIP_RELS:
            continue
        if rel.reltype == RT.SLIDE and not rel.is_external \
                and rel.target_part in dropped_parts:
            skipped.add(rid)
            notes.add("a link on the base slide points to a slide that is not in the "
                      "result; content slides do not get that link")
            continue
        if rel.reltype in PER_SLIDE_RELS:
            skipped.add(rid)
            kind = rel.reltype.rsplit("/", 1)[-1]
            notes.add(f"the base slide holds a {kind} part; content slides do not get it "
                      "(each slide must own its own)")
            continue
        if rel.is_external:
            mapping[rid] = new.part.relate_to(rel.target_ref, rel.reltype, is_external=True)
        else:
            mapping[rid] = new.part.relate_to(rel.target_part, rel.reltype)

    src_csld = base._element.cSld
    dst_csld = new._element.cSld
    if src_csld.get("name") is not None:
        dst_csld.set("name", src_csld.get("name"))
    # Keep the new slide's own spTree element: python-pptx caches ``slide.shapes`` on
    # it, so replacing the element would send later shapes to a detached tree.
    dst_tree = dst_csld.spTree
    for child in list(dst_csld):
        if child is not dst_tree:
            dst_csld.remove(child)
    for child in list(dst_tree):
        dst_tree.remove(child)
    before_tree = True
    for child in src_csld:
        if child.tag == dst_tree.tag:
            before_tree = False
            for k, v in child.attrib.items():
                dst_tree.set(k, v)
            for sub in child:
                dup = copy.deepcopy(sub)
                _remap_rids(dup, mapping)
                dst_tree.append(dup)
            continue
        dup = copy.deepcopy(child)
        _remap_rids(dup, mapping)
        if before_tree:
            dst_tree.addprevious(dup)
        else:
            dst_csld.append(dup)
    if skipped:
        _drop_skipped(dst_csld, skipped)

    for tag in ("clrMapOvr",):
        src = base._element.find(f"{{{P_NS}}}{tag}")
        dst = new._element.find(f"{{{P_NS}}}{tag}")
        if src is not None and dst is not None:
            dst.getparent().replace(dst, copy.deepcopy(src))
    show = base._element.get("showMasterSp")
    if show is not None:
        new._element.set("showMasterSp", show)
    return new


def build_templated(pages: list[Page], template: Path, head: int, base_index: int | None,
                    tail: int, notes: list[str], fonts: set | None = None):
    try:
        prs = Presentation(str(template))
    except Exception as exc:  # noqa: BLE001
        raise UsageError(f"cannot open template {template}: {exc} "
                         "(it must be a .pptx file; save a .potx as .pptx first)") from exc
    total = len(prs.slides)
    if total == 0:
        raise UsageError("the template has no slides")
    if head < 0 or tail < 0:
        raise UsageError("--keep-head and --keep-tail cannot be negative")
    if head + tail > total:
        raise UsageError(f"--keep-head {head} + --keep-tail {tail} is more than the "
                         f"template's {total} slides")
    if base_index is None:
        if head >= total:
            raise UsageError("every template slide is kept as head, so give "
                             "--base-index to say which slide to copy for the pages")
        base_index = head + 1
    if not 1 <= base_index <= total:
        raise UsageError(f"--base-index {base_index} is outside the template's "
                         f"slides 1..{total}")
    sw, sh = int(prs.slide_width), int(prs.slide_height)
    base = prs.slides[base_index - 1]

    area, used_ph = content_area(base, sw, sh, notes)
    # the copy has the base's XML, so the placeholder is found by its placeholder
    # idx (unique on a slide), not by position or shape id
    used_idx = used_ph.placeholder_format.idx if used_ph is not None else None
    template_slides = list(prs.slides)
    kept_idx = list(range(head)) + list(range(total - tail, total))
    dropped_parts = {template_slides[i].part for i in range(total) if i not in kept_idx}

    copy_notes: set[str] = set()
    used: set = set()
    for page in pages:
        slide = copy_slide(prs, base, dropped_parts, copy_notes)
        for shape in list(slide.shapes):
            if _is_empty_placeholder(shape) or (
                    used_idx is not None and shape.is_placeholder
                    and shape.placeholder_format.idx == used_idx):
                shape._element.getparent().remove(shape._element)
        place_page(slide, page, area, used)

    notes.extend(sorted(copy_notes))
    layer_notes(pages, used, notes)
    if fonts is not None:
        fonts.update(used)
    position = {sl.part: i + 1 for i, sl in enumerate(template_slides)}
    for i in kept_idx:
        for rel in template_slides[i].part.rels.values():
            if rel.reltype == RT.SLIDE and not rel.is_external \
                    and rel.target_part in dropped_parts:
                notes.append(f"kept template slide {i + 1} links to template slide "
                             f"{position[rel.target_part]}, which is not in the result; "
                             "the kept slide is not changed, so that link and its "
                             "target stay in the file")

    id_list = prs.slides._sldIdLst
    entries = list(id_list)
    original, added = entries[:total], entries[total:]
    keep_head = original[:head]
    keep_tail = original[total - tail:] if tail else []
    dropped = original[head:total - tail]
    for el in entries:
        id_list.remove(el)
    for el in keep_head + added + keep_tail:
        id_list.append(el)
    _fix_sections(prs, [e.id for e in keep_head], [e.id for e in added],
                  [e.id for e in keep_tail])
    dropped_rids = {el.rId for el in dropped}
    for sld in prs.part._element.findall(f".//{{{P_NS}}}custShow//{{{P_NS}}}sld"):
        if sld.get(f"{{{R_NS}}}id") in dropped_rids:
            sld.getparent().remove(sld)
    for el in dropped:
        prs.part.drop_rel(el.rId)
    return prs, area


def _section_lists(prs):
    return [sec.find(f"{{{P14_NS}}}sldIdLst")
            for sec in prs.part._element.iter(f"{{{P14_NS}}}section")]


def _fix_sections(prs, head_ids, new_ids, tail_ids) -> None:
    """Keep PowerPoint sections in step with the slide list.

    Slides that are no longer in the deck leave their section; the new content
    slides go right after the last kept head slide (or before the first kept tail
    slide), so the sections still list every slide once, in deck order.
    """
    from lxml import etree

    lists = [lst for lst in _section_lists(prs) if lst is not None]
    if not lists:
        return
    kept = {str(i) for i in head_ids + tail_ids}
    for lst in lists:
        for e in list(lst):
            if e.get("id") not in kept:
                lst.remove(e)

    def find(sid):
        for lst in lists:
            for e in lst:
                if e.get("id") == str(sid):
                    return e
        return None

    made = [etree.Element(f"{{{P14_NS}}}sldId", {"id": str(i)}, nsmap={"p14": P14_NS})
            for i in new_ids]
    anchor = find(head_ids[-1]) if head_ids else None
    if anchor is not None:
        for e in reversed(made):
            anchor.addnext(e)
        return
    anchor = find(tail_ids[0]) if tail_ids else None
    if anchor is not None:
        for e in made:
            anchor.addprevious(e)
        return
    for e in made:
        lists[0].append(e)


# ---------------------------------------------------------------- check


def _slide_signature(slide) -> bytes:
    """The slide's own XML; equal signatures mean equal shapes and text."""
    from lxml import etree
    return etree.tostring(slide._element, method="c14n")


def _duplicate_ids(slide) -> list[str]:
    seen, dup = set(), []
    for el in slide._element.iter(qn("p:cNvPr")):
        sid = el.get("id")
        if sid in seen and sid not in dup:
            dup.append(sid)
        seen.add(sid)
    return dup


def _frame_text(shape) -> str:
    # python-pptx gives a line break inside a paragraph as a vertical tab
    return shape.text_frame.text.replace("\v", "\n")


def _check_text(n: int, slide, page: Page, at: Box) -> list[str]:
    """Every text block of the page is a text frame with its text at its place."""
    problems = []
    named = {}
    for s in slide.shapes:
        named.setdefault(s.name, s)
    pics = [s for s in slide.shapes
            if s.shape_type == MSO_SHAPE_TYPE.PICTURE and s.name == BACKGROUND_NAME]
    if len(pics) != 1 or pics[0].image.blob != page.background.read_bytes():
        problems.append(f"slide {n} does not have the text-free background picture once")
    k = at.w / page.width
    for i, block in enumerate(page.blocks, 1):
        shape = named.get(TEXT_NAME.format(n=i))
        label = f"slide {n}: text block {i} ('{block['text'][:40]}')"
        if shape is None or not shape.has_text_frame:
            problems.append(f"{label} is not on the slide as a text frame")
            continue
        if _frame_text(shape) != block["text"]:
            problems.append(f"{label} has the text '{_frame_text(shape)[:40]}'")
        got = _box(shape)
        want = text_box(block, k, at)
        if got is None or any(abs(a - b) > 1 for a, b in zip((got.x, got.y, got.w, got.h), want)):
            problems.append(f"{label} is not at its measured place")
        if abs(((shape.rotation - block["rot"]) + 180) % 360 - 180) > 0.01:
            problems.append(f"{label} is not rotated {block['rot']} degrees")
    return problems


def verify(out: Path, pages: list[Page], template: Path | None, head: int, tail: int,
           area: Box | None) -> list[str]:
    """Open the written file again and list every way it is wrong."""
    problems = []
    prs = Presentation(str(out))
    slides = list(prs.slides)
    want = len(pages) + head + tail
    if len(slides) != want:
        problems.append(f"the file has {len(slides)} slides, expected {want}")
        return problems
    if template is not None:
        tpl = list(Presentation(str(template)).slides)
        kept = [(i, i) for i in range(head)]
        kept += [(len(slides) - tail + k, len(tpl) - tail + k) for k in range(tail)]
        for got_i, tpl_i in kept:
            if _slide_signature(slides[got_i]) != _slide_signature(tpl[tpl_i]):
                problems.append(f"slide {got_i + 1} differs from template slide {tpl_i + 1}")
    sections = [lst for lst in _section_lists(prs) if lst is not None]
    if sections:
        listed = [e.get("id") for lst in sections for e in lst]
        in_deck = [str(e.id) for e in prs.slides._sldIdLst]
        if listed != in_deck:
            problems.append("the PowerPoint sections do not list the slides in deck order")
    sw, sh = int(prs.slide_width), int(prs.slide_height)
    box = area or Box(0, 0, sw, sh)
    for n, (slide, page) in enumerate(zip(slides[head:head + len(pages)], pages), start=head + 1):
        inside = [s for s in slide.shapes
                  if s.shape_type == MSO_SHAPE_TYPE.PICTURE and _box(s)
                  and box.contains(_box(s))]
        if len(inside) != 1:
            problems.append(f"slide {n} has {len(inside)} pictures in the content area, "
                            "expected 1")
        if any(_is_empty_placeholder(s) for s in slide.shapes):
            problems.append(f"slide {n} still has an empty placeholder")
        dup = _duplicate_ids(slide)
        if dup:
            problems.append(f"slide {n} has shapes with the same id: {', '.join(dup)}")
        if page.blocks:
            problems.extend(_check_text(n, slide, page, fit(page.width, page.height, box)))
    return problems


# ---------------------------------------------------------------- main


def save_atomic(prs, out: Path) -> None:
    """Write to a temporary file next to ``out``, then move it into place, so a
    failed save never leaves a half-written deck."""
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_name(f".{out.name}.{os.getpid()}.tmp")
    try:
        prs.save(str(tmp))
        os.replace(tmp, out)
    finally:
        if tmp.exists():
            tmp.unlink()


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description="Export a rendered deck (NN-<id>.png and its text layer) to a PPTX with "
                    "editable text, optionally on a template.")
    ap.add_argument("--slides", required=True, type=Path,
                    help="folder with the slide pictures NN-<id>.png")
    ap.add_argument("--out", required=True, type=Path, help="the .pptx file to write")
    ap.add_argument("--size", help="canvas size WxH, e.g. 1920x1080; without a template "
                    "it sets the slide shape (default: the first picture's size)")
    ap.add_argument("--template", type=Path, help="a .pptx whose slides are kept and reused")
    ap.add_argument("--keep-head", type=int, help="template slides to keep at the start")
    ap.add_argument("--base-index", type=int,
                    help="1-based template slide to copy for each page (default: the "
                         "first slide after the kept head)")
    ap.add_argument("--keep-tail", type=int, help="template slides to keep at the end")
    ap.add_argument("--pictures", action="store_true",
                    help="one picture per slide and no text boxes (the text is not editable); "
                         "for a deck whose look text boxes cannot reproduce")
    ap.add_argument("--text-layer", type=Path,
                    help="the folder with the text layer NN-<id>.json and NN-<id>.png "
                         f"(default: {TEXT_LAYER_DIR}/ next to the slides folder)")
    ap.add_argument("--json", action="store_true", help="print the result as JSON")
    args = ap.parse_args(argv)

    notes: list[str] = []
    fonts: set = set()
    try:
        if args.pictures and args.text_layer is not None:
            raise UsageError("--text-layer is not used with --pictures")
        pictures = find_slides(args.slides)
        layer_dir = None if args.pictures else (
            args.text_layer or args.slides.parent / TEXT_LAYER_DIR)
        pages = load_pages(pictures, layer_dir)
        size = parse_size(args.size) if args.size else None
        template_opts = (args.keep_head, args.base_index, args.keep_tail)
        if args.template is None:
            if any(v is not None for v in template_opts):
                raise UsageError("--keep-head, --base-index and --keep-tail need --template")
            prs, area = build_plain(pages, size, notes, fonts), None
            head = tail = 0
        else:
            if not args.template.is_file():
                raise UsageError(f"template not found: {args.template}")
            if args.out.resolve() == args.template.resolve():
                raise UsageError("--out must not be the template file; the template is "
                                 "never changed")
            if size is not None:
                notes.append("--size is not used with a template; the template's slide "
                             "size is kept")
            head = args.keep_head or 0
            tail = args.keep_tail or 0
            prs, area = build_templated(pages, args.template, head, args.base_index,
                                        tail, notes, fonts)
        save_atomic(prs, args.out)
    except UsageError as exc:
        print(f"export_pptx: {exc}", file=sys.stderr)
        return 2
    except OSError as exc:  # the exception names the file it could not read or write
        print(f"export_pptx: {exc}", file=sys.stderr)
        return 2
    except Exception as exc:  # noqa: BLE001 - 1 means "the result failed its check"
        print(f"export_pptx: unexpected error ({type(exc).__name__}: {exc})",
              file=sys.stderr)
        return 2

    try:
        problems = verify(args.out, pages, args.template, head, tail, area)
    except Exception as exc:  # noqa: BLE001 - an unreadable result is a failed check
        problems = [f"cannot read the written file back: {type(exc).__name__}: {exc}"]
    result = {"ok": not problems, "out": str(args.out), "pages": len(pictures),
              "slides": len(pictures) + head + tail, "template": str(args.template)
              if args.template else None,
              "mode": "pictures" if args.pictures else "editable",
              "text_blocks": sum(len(p.blocks) for p in pages),
              "fonts": sorted(fonts, key=str.lower), "fonts_office_lacks": office_lacks(fonts),
              "notes": notes, "problems": problems}
    if result["fonts_office_lacks"]:
        notes.append(office_note(result["fonts_office_lacks"]))
    elif result["fonts_office_lacks"] is None and fonts:
        notes.append(f"{OFFICE_FONTS_FILE.name} cannot be read, so the fonts Office lacks are not known")
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        for n in notes:
            print(f"note: {n}")
        for p in problems:
            print(f"FAIL: {p}")
        if not problems:
            print(f"ok: wrote {args.out} ({result['slides']} slides, "
                  f"{len(pictures)} pages, {result['mode']}, "
                  f"{result['text_blocks']} text boxes)")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
