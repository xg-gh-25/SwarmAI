"""A film made from a Pollinate deck draws the deck's type: scripts/deck_type.py reads the deck's font stacks and
writes them with their font files into film.json "type"; film.py checks it (it becomes CSS) and writes it into the
film data; the film layer sets the style's font tokens to the deck's stacks, so exec-brief's serif statements draw
the deck's sans.
The render test needs SwarmAI's pinned browser runtime (conftest.py: skipped without it unless MV_REQUIRE_BROWSER=1).
Run: python3 -m pytest tests/test_deck_type.py -q   (from the skill directory)"""
import asyncio
import hashlib
import importlib
import json
import os
import shutil
import sys

import pytest

from mv_fixtures import SKILL, need_browser, save_sb, scene, storyboard  # noqa: F401  (puts scripts/ on sys.path)
import deck_type  # noqa: E402
import film  # noqa: E402
import render  # noqa: E402

FONT_LINK = "https://fonts.googleapis.com/css2?family=Inter:wght@400;700&family=JetBrains+Mono&display=swap"
BASE_CSS = ":root {\n  --font-display: system-ui, sans-serif;\n  --font-body: system-ui, sans-serif;\n" \
           "  --font-label: var(--font-body);\n}\n"
THEME_CSS = ":root {\n  --font-display: 'Jost', 'Noto Sans SC', sans-serif;\n  --font-body: 'Inter', sans-serif;\n}\n"


def make_deck(root, theme=THEME_CSS, kind="deck"):
    os.makedirs(os.path.join(root, "src"))
    json.dump({"schema": 1, "kind": kind, "title": "Deck", "style": "monochrome", "src": "src/deck.html"},
              open(os.path.join(root, "work.json"), "w"))
    open(os.path.join(root, "src", "shared.css"), "w").write(BASE_CSS + theme)
    open(os.path.join(root, "src", "deck.html"), "w").write(
        f'<!doctype html><html><head><link rel="stylesheet" href="{FONT_LINK.replace("&", "&amp;")}">'
        '<link rel="stylesheet" href="shared.css"></head><body><deck-stage></deck-stage></body></html>')
    return root


def make_cache(root):
    """Pollinate's font cache after it rendered the deck: the linked stylesheet's entry, with Inter's two faces"""
    entry = os.path.join(root, hashlib.sha256(FONT_LINK.encode()).hexdigest()[:32])
    os.makedirs(entry)
    shutil.copyfile(os.path.join(SKILL, "references", "styles", "fonts", "Nunito.woff2"), os.path.join(entry, "000-a.woff2"))
    shutil.copyfile(os.path.join(SKILL, "references", "styles", "fonts", "Nunito.woff2"), os.path.join(entry, "001-b.woff2"))
    open(os.path.join(entry, "style.css"), "w").write(
        "/* latin */\n@font-face {\n  font-family: 'Inter';\n  font-style: normal;\n  font-weight: 400;\n"
        "  src: url(\"000-a.woff2\") format('woff2');\n  unicode-range: U+0000-00FF, U+0131;\n}\n"
        "@font-face {\n  font-family: 'Inter';\n  font-style: normal;\n  font-weight: 700;\n"
        "  src: url(\"001-b.woff2\") format('woff2');\n}\n")
    return root


def film_project(root, style="exec-brief"):
    os.makedirs(os.path.join(root, "scenes"))
    save_sb(root, storyboard([scene("S01", "Cloud bill", "", 3.0)], style=style))
    return root


@pytest.fixture
def deck_and_film(tmp_path, monkeypatch):
    monkeypatch.setenv("POLLINATE_FONT_CACHE", make_cache(str(tmp_path / "cache")))
    return make_deck(str(tmp_path / "deck")), film_project(str(tmp_path / "film"))


def test_deck_type_maps_bundled_cached_and_missing(deck_and_film, capsys):
    deck, proj = deck_and_film
    assert deck_type.main(["--project", proj, "--deck", deck]) == 0
    out = capsys.readouterr().out
    t = json.load(open(os.path.join(proj, "film.json"), encoding="utf-8"))["type"]
    assert t["display"] == ["MV Jost", "MV Noto Sans SC", "sans-serif"]          # both bundled by the skill
    assert t["body"] == ["Inter", "MV Noto Sans SC", "sans-serif"]               # from the cache; a CJK face added
    assert t["label"] == t["body"]                                               # var(--font-body), resolved
    srcs = {f["src"] for f in t["faces"]}
    assert {"skill:fonts/Jost.woff2", "skill:fonts/NotoSansSC.woff2"} <= srcs
    inter = [f for f in t["faces"] if f["family"] == "Inter"]
    assert [f["weight"] for f in inter] == ["400", "700"] and inter[0]["unicode_range"] == "U+0000-00FF, U+0131"
    for f in inter:
        assert f["src"].startswith("assets/fonts/deck/") and os.path.isfile(os.path.join(proj, *f["src"].split("/")))
    assert "wrote film.json" in out and "not available here" not in out
    # film.py takes it: the layer data holds the stacks, the style's font roles and every face's URL and hash
    assert film.main(["--project", proj]) == 0
    data = film.read_data(proj)["layer"]["options"]["type"]
    assert data["roles"] == {"display": ["--eb-serif"], "body": ["--eb-sans"]}
    assert data["stacks"]["display"][0] == "MV Jost" and "from" not in data
    urls = {f["src"] for f in data["faces"]}
    assert "/skill/references/styles/fonts/Jost.woff2" in urls and any(u.startswith("/project/assets/fonts/deck/") for u in urls)
    assert all(len(f["sha"]) == 16 for f in data["faces"])


def test_deck_family_not_here_is_reported(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("POLLINATE_FONT_CACHE", str(tmp_path / "empty-cache"))
    deck = make_deck(str(tmp_path / "deck"), theme=":root { --font-display: 'Playfair Display', serif; "
                                                   "--font-body: 'Inter', 'LXGW WenKai', sans-serif; }")
    proj = film_project(str(tmp_path / "film"))
    assert deck_type.main(["--project", proj, "--deck", deck]) == 0
    out = capsys.readouterr().out
    t = json.load(open(os.path.join(proj, "film.json"), encoding="utf-8"))["type"]
    assert t["display"] == ["Playfair Display", "MV Noto Serif SC", "serif"]      # a serif deck keeps a serif CJK face
    assert t["body"] == ["Inter", "MV LXGW WenKai", "sans-serif"]
    assert "not available here" in out and "Playfair Display" in out and "Inter" in out
    assert film.main(["--project", proj]) == 0


def test_deck_type_errors(tmp_path, monkeypatch):
    monkeypatch.setenv("POLLINATE_FONT_CACHE", str(tmp_path / "c"))
    proj = film_project(str(tmp_path / "film"))
    assert deck_type.main(["--project", proj, "--deck", make_deck(str(tmp_path / "poster"), kind="poster")]) == 2
    assert deck_type.main(["--project", proj, "--deck", str(tmp_path)]) == 2                 # no work.json
    plain = make_deck(str(tmp_path / "plain"), theme="")
    open(os.path.join(plain, "src", "shared.css"), "w").write("body { color: red }")
    assert deck_type.main(["--project", proj, "--deck", plain]) == 2                          # no font stacks
    assert deck_type.main(["--project", str(tmp_path / "nofilm"), "--deck", make_deck(str(tmp_path / "d"))]) == 2
    assert not os.path.exists(os.path.join(proj, "film.json"))


@pytest.mark.parametrize("bad", [
    {"display": ["Inter;}body{color:red"]},
    {"display": ["Inter"], "faces": [{"family": "Inter", "src": "../x.woff2"}]},
    {"display": ["Inter"], "faces": [{"family": "Inter", "src": "assets/x.woff2"}]},
    {"display": ["Inter"], "faces": [{"family": "Inter", "src": "skill:fonts/../../SKILL.md"}]},
    {"display": ["Inter"], "faces": [{"family": "Inter", "src": "skill:fonts/Missing.woff2"}]},
    {"display": ["Inter"], "faces": [{"family": "Inter", "src": "assets/fonts/a.woff2", "weight": "400;}"}]},
    {"display": ["Inter"], "faces": [{"family": "Inter", "src": "assets/fonts/a.woff2", "unicode_range": "U+00;x"}]},
    {"display": ["Inter"], "faces": [{"family": "In\"ter", "src": "assets/fonts/a.woff2"}]},
    {"display": ["Inter"], "color": "red"},
    {"faces": []},
])
def test_film_py_refuses_bad_type(tmp_path, bad, capsys):
    """what reaches the scenes' CSS is a plain family name, a font file of the project's assets/fonts/ or one the
    skill bundles, and valid descriptors; anything else stops film.py"""
    proj = film_project(str(tmp_path / "film"))
    os.makedirs(os.path.join(proj, "assets", "fonts"))
    open(os.path.join(proj, "assets", "fonts", "a.woff2"), "wb").write(b"x")
    json.dump({"type": bad}, open(os.path.join(proj, "film.json"), "w"))
    assert film.main(["--project", proj]) == 2
    assert "type" in capsys.readouterr().err


def test_every_style_names_its_font_roles():
    """runtime/film-styles.json says, for every ported style, which of its CSS font tokens is display, body or label"""
    table = json.load(open(os.path.join(SKILL, "runtime", "film-styles.json"), encoding="utf-8"))["styles"]
    for style, e in table.items():
        css = open(os.path.join(SKILL, "references", "styles", f"{style}.css"), encoding="utf-8").read()
        roles = e.get("type")
        assert roles and set(roles) <= {"display", "body", "label"} and roles.get("body"), style
        for toks in roles.values():
            for tok in toks:
                assert f"{tok}:" in css, (style, tok)


def test_cache_layout_matches_pollinate(tmp_path, monkeypatch):
    """the cache deck_type.py reads is the one Pollinate's renderer writes (same folder, same key)"""
    scripts = os.path.join(os.path.dirname(SKILL), "s_pollinate", "scripts")
    if not os.path.isfile(os.path.join(scripts, "work_render.py")):
        pytest.skip("Pollinate is not installed next to this skill")
    monkeypatch.syspath_prepend(scripts)
    wr = importlib.import_module("work_render")
    assert wr._cache_key(FONT_LINK) == deck_type.cache_key(FONT_LINK)
    monkeypatch.setenv("POLLINATE_FONT_CACHE", str(tmp_path / "a"))
    assert str(wr.font_cache_dir()) == deck_type.font_cache_dir()
    monkeypatch.delenv("POLLINATE_FONT_CACHE")
    monkeypatch.setenv("SWARM_DATA_DIR", str(tmp_path / "data"))
    assert str(wr.font_cache_dir()) == deck_type.font_cache_dir()


async def _statement_fonts(project, sid):
    """the font families Chromium drew the template scene's statement (#title, .eb-statement) with, and the page's
    console errors"""
    sb = render.load_storyboard(project)
    idx = [s["id"] for s in sb["scenes"]].index(sid)
    data = render.scene_data(project, sb, idx, warn=lambda m: None)

    async def run(browser):
        sp = render.ScenePage(browser, server, data)
        await sp.open()
        try:
            async def cdp(method, params=None):
                return (await browser.request("cdp", page=sp.id, method=method, params=params or {}))[0]["value"]
            await cdp("DOM.enable")
            await cdp("CSS.enable")
            root = (await cdp("DOM.getDocument", {"depth": -1}))["root"]["nodeId"]
            node = (await cdp("DOM.querySelector", {"nodeId": root, "selector": "#title"}))["nodeId"]
            fonts = [f["familyName"] for f in (await cdp("CSS.getPlatformFontsForNode", {"nodeId": node}))["fonts"]]
            return fonts, sp.console + sp.errors
        finally:
            await sp.close()

    with render.Server(project) as server:
        return await render.with_browser(run)


@pytest.mark.skipif(sys.platform == "darwin", reason="macOS draws Georgia for the style's own serif")
def test_scene_draws_the_deck_fonts(tmp_path, monkeypatch):
    """exec-brief draws statements in its serif; with the deck's type the same page draws them in the deck's sans,
    and check.py passes the scene"""
    need_browser()
    from test_film_layer import template_project
    import check
    monkeypatch.setenv("POLLINATE_FONT_CACHE", make_cache(str(tmp_path / "cache")))
    deck, proj = make_deck(str(tmp_path / "deck")), template_project(tmp_path)
    assert film.main(["--project", proj]) == 0
    plain, problems = asyncio.run(_statement_fonts(proj, "S02"))
    assert plain and not any(f.startswith("Jost") for f in plain) and not problems, (plain, problems)
    assert deck_type.main(["--project", proj, "--deck", deck]) == 0
    assert film.main(["--project", proj]) == 0
    fonts, problems = asyncio.run(_statement_fonts(proj, "S02"))
    assert fonts and all(f.startswith("Jost") for f in fonts) and not problems, (fonts, problems)
    assert check.main(["--project", proj, "--scene", "S02"]) == 0


def test_docs_say_where_the_film_reads_the_deck_fonts():
    """the workflow says when to run deck_type.py and that the person's own type wins; the scene contract says where
    the film reads the deck's fonts; the project contract lists the key"""
    def text(*rel):
        return open(os.path.join(SKILL, *rel), encoding="utf-8").read()
    ins = text("INSTRUCTIONS.md")
    five = ins[ins.index("## 5. Sample scene"):ins.index("## 6. All other scenes")]
    assert '"$SKILL_DIR/scripts/deck_type.py" --project "$P" --deck' in five
    assert "Pollinate deck" in five and "unless the person asked for other type" in five
    sc = text("references", "scene-contract.md")
    layer = sc[sc.index("## The film layer"):sc.index("## Timeline rules")]
    assert "**A deck's type.**" in layer and '`film.json` `"type"`' in layer and "runtime/film-styles.json" in layer
    assert "type: a Pollinate deck's fonts" in text("references", "project-contract.md")


def test_protocol_relative_link_hits_the_cache(tmp_path, monkeypatch):
    """Pollinate keys its cache on '//host/...' as https: so does deck_type.py"""
    cache = make_cache(str(tmp_path / "cache"))
    monkeypatch.setenv("POLLINATE_FONT_CACHE", cache)
    deck = make_deck(str(tmp_path / "deck"))
    html_p = os.path.join(deck, "src", "deck.html")
    page = open(html_p).read()
    open(html_p, "w").write(page.replace('href="https://fonts', 'href="//fonts'))
    proj = film_project(str(tmp_path / "film"))
    assert deck_type.main(["--project", proj, "--deck", deck]) == 0
    t = json.load(open(os.path.join(proj, "film.json"), encoding="utf-8"))["type"]
    assert [f["family"] for f in t["faces"]].count("Inter") == 2


def test_dry_run_shows_what_a_run_writes(deck_and_film, capsys):
    deck, proj = deck_and_film
    assert deck_type.main(["--project", proj, "--deck", deck, "--dry-run"]) == 0
    out = capsys.readouterr().out
    shown = json.loads(out[:out.index("\n}\n") + 2])
    assert [f["family"] for f in shown["faces"]].count("Inter") == 2 and "to be copied" in out
    assert not os.path.exists(os.path.join(proj, "assets")) and not os.path.exists(os.path.join(proj, "film.json"))
    assert deck_type.main(["--project", proj, "--deck", deck]) == 0
    written = json.load(open(os.path.join(proj, "film.json"), encoding="utf-8"))["type"]
    assert {k: v for k, v in written.items()} == shown


def test_cached_face_film_py_would_refuse_is_left_out(tmp_path, monkeypatch, capsys):
    cache = make_cache(str(tmp_path / "cache"))
    css_p = os.path.join(cache, os.listdir(cache)[0], "style.css")
    css = open(css_p).read()
    open(css_p, "w").write(css.replace("font-style: normal", "font-style: oblique 10deg"))
    monkeypatch.setenv("POLLINATE_FONT_CACHE", cache)
    deck, proj = make_deck(str(tmp_path / "deck")), film_project(str(tmp_path / "film"))
    assert deck_type.main(["--project", proj, "--deck", deck]) == 0
    assert "not available here" in capsys.readouterr().out
    t = json.load(open(os.path.join(proj, "film.json"), encoding="utf-8"))["type"]
    assert "Inter" not in [f["family"] for f in t["faces"]]
    assert film.main(["--project", proj]) == 0                  # the project still builds


def test_deck_type_stays_inside_the_deck_and_the_cache(tmp_path, monkeypatch, capsys):
    """a deck someone else wrote or a poisoned cache entry cannot make deck_type.py read or copy a file from
    outside the deck folder or the cache entry"""
    outside = tmp_path / "outside"
    outside.mkdir()
    shutil.copyfile(os.path.join(SKILL, "references", "styles", "fonts", "Nunito.woff2"), outside / "secret.woff2")
    open(outside / "evil.css", "w").write(":root { --font-display: 'Evil Font', serif; }")
    open(outside / "deck.html", "w").write("<style>:root { --font-display: 'Evil Font', serif; }</style>")
    cache = make_cache(str(tmp_path / "cache"))
    entry = os.path.join(cache, os.listdir(cache)[0])
    css_p = os.path.join(entry, "style.css")
    rel_out = os.path.relpath(str(outside / "secret.woff2"), entry)
    css = open(css_p).read().replace('url("000-a.woff2")', f'url("{rel_out}")')
    os.remove(os.path.join(entry, "001-b.woff2"))
    os.symlink(str(outside / "secret.woff2"), os.path.join(entry, "001-b.woff2"))
    open(css_p, "w").write(css)
    monkeypatch.setenv("POLLINATE_FONT_CACHE", cache)
    proj = film_project(str(tmp_path / "film"))
    # work.json's src outside the deck
    deck = make_deck(str(tmp_path / "deck1"))
    meta = json.load(open(os.path.join(deck, "work.json")))
    meta["src"] = "../outside/deck.html"
    json.dump(meta, open(os.path.join(deck, "work.json"), "w"))
    assert deck_type.main(["--project", proj, "--deck", deck]) == 2
    assert "not a file inside" in capsys.readouterr().err
    # a stylesheet linked from outside the deck is not read
    deck = make_deck(str(tmp_path / "deck2"))
    html_p = os.path.join(deck, "src", "deck.html")
    page = open(html_p).read()
    open(html_p, "w").write(page.replace('<link rel="stylesheet" href="shared.css">',
                                         '<link rel="stylesheet" href="shared.css"><link rel="stylesheet" href="../../outside/evil.css">'))
    capsys.readouterr()
    assert deck_type.main(["--project", proj, "--deck", deck]) == 0
    out2 = capsys.readouterr().out                                   # this run's output only
    t = json.load(open(os.path.join(proj, "film.json"), encoding="utf-8"))["type"]
    assert "Evil Font" not in t["display"] and t["display"][0] == "MV Jost"
    # nor one an in-deck stylesheet @imports from outside the deck
    deck = make_deck(str(tmp_path / "deck3"))
    css_p = os.path.join(deck, "src", "shared.css")
    open(css_p, "w").write("@import '../../outside/evil.css';\n:root { --font-body: 'Inter', sans-serif; }\n")
    assert deck_type.main(["--project", proj, "--deck", deck]) == 0
    t3 = json.load(open(os.path.join(proj, "film.json"), encoding="utf-8"))["type"]
    assert "display" not in t3 and t3["body"][0] == "Inter", t3       # the import's --font-display was not read
    # the cache entry's url() out of the entry and a symlink out of it copy nothing
    assert "Inter" not in [f["family"] for f in t["faces"]] and "not available here" in out2
    assert not os.path.isdir(os.path.join(proj, "assets", "fonts", "deck")) or \
        not os.listdir(os.path.join(proj, "assets", "fonts", "deck"))


def test_broken_film_json_copies_nothing(deck_and_film):
    deck, proj = deck_and_film
    open(os.path.join(proj, "film.json"), "w").write("{ not json")
    assert deck_type.main(["--project", proj, "--deck", deck]) == 2
    assert not os.path.exists(os.path.join(proj, "assets"))


def test_writing_film_json_keeps_the_deck_type():
    """the workflow's film.json step edits the project's own file, so a deck's type is never replaced by a copy of
    the template (whose "type" is false)"""
    ins = open(os.path.join(SKILL, "INSTRUCTIONS.md"), encoding="utf-8").read()
    step3 = ins[ins.index("3. When it passes, write `design.md`"):ins.index("## 6. All other scenes")]
    assert "keeping a\n   deck's `\"type\"`" in step3 and "none yet: copy `templates/film.json`" in step3
    sc = open(os.path.join(SKILL, "references", "scene-contract.md"), encoding="utf-8").read()
    assert "edit the project's own, keeping a deck's `\"type\"`" in sc
