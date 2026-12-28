#!/usr/bin/env python3
"""deck_type.py: a film made from a Pollinate deck takes the deck's type.

  deck_type.py --project P --deck <deck work folder>     write the deck's fonts into P/film.json "type"
  deck_type.py --project P --deck D --dry-run            print what it would write

A Pollinate deck (a folder with work.json, kind deck) sets its type in its CSS: --font-display (titles, statements),
--font-body (body text) and --font-label (labels, numbers), each a font stack. This script reads them from the deck's
own source (src/deck.html, the stylesheets it links and its <style> blocks; the last declaration wins, var() is
resolved) and writes them into the film project's film.json as "type": {"from", "display", "body", "label", "faces"}.
film.py checks it and writes it into scenes/film-data.js; the film layer (FL.setup, every scene) then sets the
style's own font tokens to these stacks (runtime/film-styles.json "type": which token is display, body or label in
each style), so statements, body text, labels and captions draw the deck's families.

Where each family's font file comes from, so every machine renders the same frame:
  - a family this skill bundles (references/styles/fonts/FONTS.md: Jost, Noto Sans SC, Noto Serif SC, LXGW WenKai,
    ...) becomes the bundled "MV <family>" face;
  - another family is copied from Pollinate's font cache (the full web-font files Pollinate downloaded when it
    rendered the deck: $POLLINATE_FONT_CACHE, else $SWARM_DATA_DIR/cache/fonts, else ~/.swarm-ai/cache/fonts; one
    folder per linked stylesheet, named by the first 32 hex digits of the sha256 of its URL) into P/assets/fonts/deck/;
  - a family in neither (a system font, or a deck not rendered on this machine) stays in the stack by name and is
    reported: the next family in the stack draws where it is missing.
Every stack gets a bundled CJK face of its kind before the generic family when it has none, so Chinese text renders
the same on every OS. Nothing is downloaded; only the deck folder and the cache entries of its own font links are read.

The person asking for other type wins: then leave film.json without "type" (or delete it and re-run film.py).
Exit codes: 0 written (or printed with --dry-run), 2 usage error (not a deck, no font stacks, no project).
"""
import argparse
import hashlib
import html.parser
import json
import os
import re
import shutil
import sys
from pathlib import Path

sys.dont_write_bytecode = True     # do not leave __pycache__ in the skill

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import film as FILM  # noqa: E402  (what film.py accepts in film.json "type": the one set of patterns)

SKILL_DIR = os.path.dirname(HERE)
FONTS_MD = os.path.join(SKILL_DIR, "references", "styles", "fonts", "FONTS.md")
ROLES = FILM.TYPE_ROLES
GENERIC = FILM.GENERIC_FAMILIES
CJK_FACE = {"serif": "MV Noto Serif SC", "cursive": "MV LXGW WenKai"}      # anything else: MV Noto Sans SC
CJK_FAMILIES = ("MV Noto Sans SC", "MV Noto Serif SC", "MV LXGW WenKai")
FONT_EXT = (".woff2", ".woff", ".ttf", ".otf")
FACE_RX = re.compile(r"@font-face\s*\{([^{}]*)\}", re.I)
URL_RX = re.compile(r"""url\(\s*["']?([^"')]+)["']?\s*\)""")
IMPORT_RX = re.compile(r"""@import\s+(?:url\(\s*)?["']?([^"')\s;]+)""", re.I)
FONT_DECL_RX = re.compile(r"(--font-(?:display|body|label))\s*:\s*([^;{}]+)")


class UsageError(Exception):
    """not a deck, no font stacks, no project -> exit 2"""


# ---------------------------------------------------------------- the deck's CSS

class _Head(html.parser.HTMLParser):
    """stylesheet links and <style> blocks of a page, in document order"""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.items, self._style = [], None

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "link" and "stylesheet" in (a.get("rel") or "").lower().split() and a.get("href"):
            self.items.append(("link", a["href"].strip()))
        elif tag == "style":
            self._style = []

    def handle_endtag(self, tag):
        if tag == "style" and self._style is not None:
            self.items.append(("css", "".join(self._style)))
            self._style = None

    def handle_data(self, data):
        if self._style is not None:
            self._style.append(data)


def _remote(ref):
    return ref.lower().startswith(("http://", "https://", "//"))


def _abs_url(ref):
    """the URL Pollinate fetched and keyed its cache entry on (work_render._abs_url): '//host/...' is https"""
    return "https:" + ref if ref.startswith("//") else ref


def _inside(root, path):
    root, path = os.path.realpath(root), os.path.realpath(path)
    return os.path.commonpath([root, path]) == root


def deck_source(deck):
    """(the deck's html path, the deck folder) of a Pollinate deck work"""
    meta_p = os.path.join(deck, "work.json")
    if not os.path.isfile(meta_p):
        raise UsageError(f"{deck} is not a Pollinate work (no work.json): pass the deck's folder")
    try:
        meta = json.load(open(meta_p, encoding="utf-8"))
    except ValueError as e:
        raise UsageError(f"{meta_p} is not valid JSON: {e}")
    if meta.get("kind") != "deck":
        raise UsageError(f"{deck} is a Pollinate {meta.get('kind')!r} work, not a deck")
    src = os.path.join(deck, *str(meta.get("src") or "src/deck.html").split("/"))
    if not _inside(deck, src) or not os.path.isfile(src):
        raise UsageError(f"the deck's source {meta.get('src')!r} is not a file inside {deck}")
    return src


def deck_css(deck):
    """(the deck's CSS texts in document order, the remote stylesheet URLs it links or imports)"""
    src = deck_source(deck)
    page = _Head()
    page.feed(open(src, encoding="utf-8", errors="replace").read())
    texts, remote = [], []

    def add_css(text, base_dir, depth=0):
        for ref in IMPORT_RX.findall(text):
            if _remote(ref):
                remote.append(_abs_url(ref))
            elif depth < 4:
                p = os.path.normpath(os.path.join(base_dir, ref))
                if _inside(deck, p) and os.path.isfile(p):
                    add_css(open(p, encoding="utf-8", errors="replace").read(), os.path.dirname(p), depth + 1)
        texts.append(text)

    for kind, value in page.items:
        if kind == "css":
            add_css(value, os.path.dirname(src))
        elif _remote(value):
            remote.append(_abs_url(value))
        else:
            p = os.path.normpath(os.path.join(os.path.dirname(src), value.split("?")[0]))
            if _inside(deck, p) and os.path.isfile(p):
                add_css(open(p, encoding="utf-8", errors="replace").read(), os.path.dirname(p))
    return texts, remote


def split_stack(value):
    """'Inter', "Noto Sans SC", sans-serif -> ['Inter', 'Noto Sans SC', 'sans-serif']"""
    out = []
    for part in value.split(","):
        name = part.strip().strip("'\"").strip()
        if name:
            out.append(name)
    return out


def deck_stacks(texts):
    """{role: [families]} from the last --font-<role> declaration, var() resolved"""
    decl = {}
    for t in texts:
        t = re.sub(r"/\*.*?\*/", "", t, flags=re.S)
        for name, value in FONT_DECL_RX.findall(t):
            decl[name] = value.strip()

    def resolve(value, depth=0):
        m = re.fullmatch(r"var\(\s*(--[\w-]+)\s*(?:,\s*(.+))?\)", value.strip())
        if not m:
            return value
        if depth < 5 and m.group(1) in decl:
            return resolve(decl[m.group(1)], depth + 1)
        return resolve(m.group(2), depth + 1) if m.group(2) else ""

    out = {}
    for role in ROLES:
        v = resolve(decl.get(f"--font-{role}", ""))
        if v:
            out[role] = split_stack(v)
    if "label" not in out and "body" in out:
        out["label"] = list(out["body"])
    return out


# ---------------------------------------------------------------- where each family's file comes from

def bundled():
    """{deck family, lower case: (MV family, file, weights)} from FONTS.md's table"""
    out = {}
    for line in open(FONTS_MD, encoding="utf-8"):
        m = re.match(r"\|\s*MV ([^|]+?)\s*\|\s*([\w.-]+\.woff2)\s*\|\s*([\d-]+)\s*\|", line)
        if m:
            out[m.group(1).lower()] = ("MV " + m.group(1), m.group(2), m.group(3).replace("-", " "))
    return out


def _app_data_dir() -> Path:
    """The app data dir, resolved exactly as backend config.get_app_data_dir (a skill
    script cannot import backend config): $SWARM_DATA_DIR, then ~/.swarm-ai."""
    return Path(os.environ.get("SWARM_DATA_DIR") or Path.home() / ".swarm-ai")


def font_cache_dir():
    """Pollinate's font cache (its work_render.font_cache_dir, read only)"""
    return os.environ.get("POLLINATE_FONT_CACHE") or str(_app_data_dir() / "cache" / "fonts")


def cache_key(url):
    """the cache folder of one stylesheet URL (Pollinate's work_render._cache_key)"""
    return hashlib.sha256(url.encode("utf-8")).hexdigest()[:32]


def cached_faces(urls):
    """{family: [(entry folder, @font-face body)]} of the cached stylesheets of these URLs"""
    out, root = {}, font_cache_dir()
    for url in urls:
        entry = os.path.join(root, cache_key(url))
        css_p = os.path.join(entry, "style.css")
        if not os.path.isfile(css_p):
            continue
        for body in FACE_RX.findall(open(css_p, encoding="utf-8", errors="replace").read()):
            m = re.search(r"font-family\s*:\s*['\"]?([^;'\"]+)['\"]?", body)
            if m:
                out.setdefault(m.group(1).strip(), []).append((entry, body))
    return out


def _desc(body, name, default):
    m = re.search(rf"{name}\s*:\s*([^;]+)", body)
    return m.group(1).strip() if m else default


def copy_face(project, entry, body, family, write_files=True):
    """one cached @font-face as a face entry, its file copied into the project (with write_files); None when it has
    no font file inside the cache entry, or descriptors film.py would refuse (they become CSS)"""
    m = URL_RX.search(body)
    if not m:
        return None
    ref = m.group(1)
    src = os.path.normpath(os.path.join(entry, ref))
    name = os.path.basename(src)
    if not name.lower().endswith(FONT_EXT) or not _inside(entry, src) or not os.path.isfile(src):
        return None
    safe = re.sub(r"[^A-Za-z0-9._-]", "_", f"{os.path.basename(entry)[:12]}-{name}")
    face = {"family": family, "src": f"assets/fonts/deck/{safe}", "weight": _desc(body, "font-weight", "normal"),
            "style": _desc(body, "font-style", "normal")}
    ur = _desc(body, "unicode-range", "")
    if ur:
        face["unicode_range"] = ur
    try:
        FILM.check_type({"body": [family], "faces": [face]})
    except FILM.UsageError:
        return None
    if write_files:
        dst = os.path.join(project, *face["src"].split("/"))
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        shutil.copyfile(src, dst)
    return face


def build_type(project, deck, write_files=True):
    """(the film.json "type", [families with no file here]) for this deck"""
    texts, remote = deck_css(deck)
    stacks = deck_stacks(texts)
    if not stacks:
        raise UsageError(f"the deck in {deck} sets no --font-display / --font-body / --font-label")
    have, cache = bundled(), cached_faces(remote)
    faces, missing, out = [], [], {"from": os.path.abspath(deck)}
    seen_faces = set()

    def add_bundled(mv, file, weights):
        if mv not in seen_faces:
            seen_faces.add(mv)
            faces.append({"family": mv, "src": f"skill:fonts/{file}", "weight": weights, "style": "normal"})

    for role in ROLES:
        fams = []
        for name in stacks.get(role, []):
            low = name.lower()
            if low in GENERIC:
                fams.append(low)
            elif low in have or (low.startswith("mv ") and low[3:] in have):
                mv, file, weights = have[low if low in have else low[3:]]
                add_bundled(mv, file, weights)
                fams.append(mv)
            elif not FILM.FAMILY_RX.match(name):
                missing.append(name)                     # a name film.py could not put in CSS: left out
            elif name in cache:
                if name not in seen_faces:
                    got = [f for f in (copy_face(project, e, b, name, write_files) for e, b in cache[name]) if f]
                    faces.extend(got)
                    if not got:
                        missing.append(name)
                seen_faces.add(name)
                fams.append(name)
            else:
                if name not in missing:
                    missing.append(name)
                fams.append(name)
        if not fams:
            continue
        if not any(f in CJK_FAMILIES for f in fams):
            generic = next((f for f in fams if f in GENERIC), None)
            mv = CJK_FACE.get(generic, "MV Noto Sans SC")
            spec = have[mv[3:].lower()]
            add_bundled(*spec)
            at = fams.index(generic) if generic else len(fams)
            fams.insert(at, mv)
        out[role] = fams
    out["faces"] = faces
    return out, missing


def read_film_json(project):
    """the project's film.json as a dict ({} when there is none)"""
    p = os.path.join(project, "film.json")
    if not os.path.isfile(p):
        return {}
    try:
        cfg = json.load(open(p, encoding="utf-8"))
    except ValueError as e:
        raise UsageError(f"film.json is not valid JSON: {e}")
    if not isinstance(cfg, dict):
        raise UsageError("film.json must be a JSON object")
    return cfg


def write_film_json(project, typ, cfg):
    p = os.path.join(project, "film.json")
    cfg["type"] = typ
    tmp = p + ".part"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(json.dumps(cfg, ensure_ascii=False, indent=2) + "\n")
    os.replace(tmp, p)


def main(argv=None):
    ap = argparse.ArgumentParser(description="Give a film made from a Pollinate deck the deck's type: write the deck's "
                                             "font stacks and faces into the project's film.json (then run film.py).")
    ap.add_argument("--project", required=True, help="the film project (contains storyboard.json)")
    ap.add_argument("--deck", required=True, help="the Pollinate deck's folder (contains work.json)")
    ap.add_argument("--dry-run", action="store_true", help="print the type, write nothing")
    a = ap.parse_args(argv)
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    project, deck = os.path.abspath(a.project), os.path.abspath(a.deck)
    try:
        if not os.path.isfile(os.path.join(project, "storyboard.json")):
            raise UsageError(f"no storyboard.json in {project}")
        cfg = read_film_json(project)
        typ, missing = build_type(project, deck, write_files=not a.dry_run)
        if a.dry_run:
            print(json.dumps(typ, ensure_ascii=False, indent=2))
        else:
            write_film_json(project, typ, cfg)
    except UsageError as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    for role in ROLES:
        if role in typ:
            print(f"{role}: {', '.join(typ[role])}")
    print(f"{len(typ['faces'])} font face(s): bundled ones from the skill, the deck's own "
          f"{'to be copied' if a.dry_run else 'copied'} into assets/fonts/deck/")
    if missing:
        print("not available here (no bundled face, not in Pollinate's font cache): " + ", ".join(missing) +
              "; the next family in the stack draws instead. Render the deck once (Pollinate's cut fills the cache), "
              "then run this again")
    if not a.dry_run:
        print('wrote film.json "type"; now run film.py')
    return 0


if __name__ == "__main__":
    sys.exit(main())
