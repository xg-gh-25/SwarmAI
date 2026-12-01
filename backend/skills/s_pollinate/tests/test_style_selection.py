"""Tests for the html-deck style-selection gallery.

WS1 foundation:
  - recommend_systems.py: metadata-driven ranking of the 34 design systems against
    a DISCOVER profile — mutation-proven (different tone → different top set),
    deterministic pagination (disjoint 'next batch', reproducible).
  - the register axis: a table of requests and the systems that must rank high or low
    (a clean professional request ranks the professional systems first, a literary one
    the editorial systems).
  - honest thumbnails: a missing PNG gives thumbnail_url null plus the command that draws it.
  - render_style_thumbnails.py: each thumbnail is drawn from the system's own Theme CSS,
    so it shows the system's own accent and display font.

Methodology: drives the REAL recommend_systems.score/load_cards against the REAL
34 preview cards and design.md files on disk. No mocks.
"""
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

SKILL = Path(__file__).resolve().parent.parent
SCRIPTS = SKILL / "scripts"
sys.path.insert(0, str(SCRIPTS))

import recommend_systems as rec  # noqa: E402
import render_style_thumbnails as rt  # noqa: E402


# ---------- Defect 2: tone optional, derived from audience+outcome ----------

def test_recommender_works_without_tone():
    """DISCOVER yields audience/outcome/context but NOT tone. The recommender must
    still produce a sane derived tone + ranking (not crash, not degrade to noise)."""
    assert rec.derive_tone("leadership", "alignment") == "serious"
    assert rec.derive_tone("social_followers", "awareness") == "bold"
    assert rec.derive_tone("developer_community", None) == "technical"
    # audience-only fallback + unknown → graceful
    assert rec.derive_tone("team", None) == "warm"
    assert rec.derive_tone(None, None) is None  # no signal → tone simply omitted


def test_derived_tone_ranks_like_explicit_tone():
    """A leadership+alignment profile with NO tone should rank professional systems
    top (via derived 'serious'), matching what an explicit tone would do."""
    cards = rec.load_cards()
    tone = rec.derive_tone("leadership", "alignment")
    ranked = [(sc, c["slug"], c["formality"])
              for sc, c, _ in rec.rank(cards, "leadership", "alignment", "meeting", tone)]
    top3_formality = [f for _, _, f in ranked[:3]]
    assert all(f in ("high", "medium-high") for f in top3_formality), \
        f"derived-tone ranking surfaced low-formality for leadership: {ranked[:3]}"


# ---------- recommender: data + ranking ----------

def test_all_34_cards_load_with_metadata():
    cards = rec.load_cards()
    assert len(cards) == 34, f"expected 34 cards, got {len(cards)}"
    for c in cards:
        assert c["slug"], "card missing slug"
        assert c["formality"], f"{c['slug']} missing formality"
        assert c["scheme"] in ("dark", "light", "mixed"), f"{c['slug']} bad scheme {c['scheme']}"
        assert c["mood"] or c["tone"], f"{c['slug']} has no mood/tone"


def test_leadership_serious_ranks_professional_top():
    """A leadership+serious profile must surface high-formality professional systems
    (blue-professional / vellum / cobalt-grid class), NOT playful ones."""
    cards = rec.load_cards()
    ranked = [(sc, c["slug"], c["formality"])
              for sc, c, _ in rec.rank(cards, "leadership", "alignment", "meeting", "serious")]
    top3 = [slug for _, slug, _ in ranked[:3]]
    top3_formality = [f for _, _, f in ranked[:3]]
    # every top-3 pick is medium-high or high formality (serious leadership fit)
    assert all(f in ("high", "medium-high") for f in top3_formality), \
        f"leadership+serious surfaced a low-formality system: {list(zip(top3, top3_formality))}"
    # a playful low-formality system must NOT be in the top 3
    assert "scatterbrain" not in top3 and "daisy-days" not in top3, \
        f"playful system wrongly ranked for leadership+serious: {top3}"


def test_MUTATION_tone_changes_top_set():
    """RED-line: the ranking must actually DEPEND on the profile. Same audience,
    only tone flips serious→playful → the top set MUST change. If it doesn't, the
    scorer is vacuous (ignores its inputs)."""
    cards = rec.load_cards()
    def top3(tone):
        return [c["slug"] for _, c, _ in rec.rank(cards, "team", None, None, tone)[:3]]
    serious, playful = top3("serious"), top3("playful")
    assert serious != playful, \
        f"tone had NO effect on ranking (vacuous scorer): both={serious}"


def test_pagination_deterministic_and_disjoint():
    """'next batch' (offset) must return disjoint, gap-free, reproducible pages."""
    cards = rec.load_cards()
    order = [c["slug"] for _, c, _ in rec.rank(cards, "leadership", None, "meeting", "serious")]
    p0, p3, p6 = order[0:3], order[3:6], order[6:9]
    combined = p0 + p3 + p6
    assert len(combined) == len(set(combined)), f"pages overlap: {combined}"
    # reproducible: recompute, same order
    assert [c["slug"] for _, c, _ in rec.rank(cards, "leadership", None, "meeting", "serious")] == order, "ranking not reproducible across runs"


# ---------- the register axis ----------

def _ranked(audience, outcome, context, tone):
    eff = tone or rec.derive_tone(audience, outcome)
    return [c["slug"] for _, c, _ in rec.rank(rec.load_cards(), audience, outcome, context, eff)]


EDITORIAL_LITERARY = {"editorial-forest", "vellum", "soft-editorial", "cobalt-grid", "emerald-editorial",
                      "editorial-tri-tone", "cartesian", "signal"}
# the professional register: a sans display face and a sans Chinese body
# (test_deck_systems_agree.py::test_professional_register_agrees_with_fonts)
PROFESSIONAL = {"blue-professional", "monochrome"}
PLAYFUL = {"scatterbrain", "daisy-days", "playful", "8-bit-orbit", "capsule", "retro-windows"}

# (audience, outcome, context, tone) -> systems that must be in the top 3 (any of `top3_any`
# at least `n`), systems that must not be in the top 3, systems that must not be in the top 6.
# The professional register holds two systems, so a professional request's third pick is
# another register's nearest system; the first two are the professional ones.
REGISTER_TABLE = [
    # 「简洁专业」 onboarding deck for new engineers (the clean-room trial's request): no
    # literary serif in the first two (cartesian's Playfair and monochrome were #2 and #3)
    (("team", "education", "meeting", "professional"), (PROFESSIONAL, 2), {"cartesian", "signal"}, PLAYFUL),
    (("leadership", "alignment", "meeting", "serious"), (PROFESSIONAL, 2), {"cartesian", "signal"}, PLAYFUL),
    (("customer", "data_decision", "analysis", "professional"), (PROFESSIONAL, 2), {"editorial-forest", "vellum"}, PLAYFUL),
    (("leadership", "alignment", "meeting", None), (PROFESSIONAL, 2), set(), PLAYFUL),
    (("developer_community", "education", "meeting", "technical"), (PROFESSIONAL, 2), set(), set()),
]


@pytest.mark.parametrize("profile,top3,not_top3,not_top6", REGISTER_TABLE)
def test_register_table(profile, top3, not_top3, not_top6):
    order = _ranked(*profile)
    want, n = top3
    assert len(want & set(order[:3])) >= n, f"{profile}: top 3 {order[:3]} lacks {want}"
    assert not (not_top3 & set(order[:3])), f"{profile}: top 3 {order[:3]} holds {not_top3 & set(order[:3])}"
    assert not (not_top6 & set(order[:6])), f"{profile}: top 6 {order[:6]} holds {not_top6 & set(order[:6])}"


def test_literary_request_ranks_editorial_systems():
    order = _ranked("customer", "awareness", "email", "elegant")
    assert len(EDITORIAL_LITERARY & set(order[:6])) >= 3, order[:6]
    assert order[0] != "blue-professional"
    playful = _ranked("social_followers", "awareness", "social_media", "playful")
    playful_systems = {c["slug"] for c in rec.load_cards() if c["register"] == "playful"}
    assert len(playful_systems & set(playful[:3])) >= 2, playful[:3]
    assert "blue-professional" not in playful[:6], playful[:6]


def test_named_register_ranks_first():
    """Whatever the audience, outcome and context: when the tone names a register, every
    system of that register ranks above every other, and a professional pick never gives
    'literary' as a reason."""
    cards = rec.load_cards()
    by_reg = {}
    for c in cards:
        by_reg.setdefault(c["register"], set()).add(c["slug"])
    audiences = [None, *rec.AUDIENCE_PREF]
    outcomes = [None, *rec.OUTCOME_PREF]
    contexts = [None, *rec.CONTEXT_PREF]
    for tone, reg in rec.TONE_REGISTER.items():
        want = by_reg[reg]
        for a in audiences:
            for o in outcomes:
                for ctx in contexts:
                    ranked = rec.rank(cards, a, o, ctx, tone)
                    head = {c["slug"] for _, c, _ in ranked[:len(want)]}
                    assert head == want, (tone, a, o, ctx, [c["slug"] for _, c, _ in ranked[:len(want) + 2]])
                    if reg == "professional":
                        for _, c, why in ranked[:len(want)]:
                            assert not any("literary" in w for w in why), (tone, a, o, ctx, c["slug"], why)


def test_register_mismatch_is_named_in_why():
    """A pick outside the asked register says so, so the gallery never presents it as a fit."""
    ranked = rec.rank(rec.load_cards(), "team", "education", "meeting", "professional")
    third = ranked[len(PROFESSIONAL)]
    assert third[1]["register"] != "professional"
    assert third[2][0] == f"register {third[1]['register']}, not professional", third[2]


def test_every_system_declares_a_register():
    cards = rec.load_cards()
    assert all(c["register"] in rec.REGISTERS for c in cards), \
        [c["slug"] for c in cards if c["register"] not in rec.REGISTERS]
    regs = {c["register"] for c in cards}
    assert regs == set(rec.REGISTERS), regs


# ---------- honest thumbnails ----------

def _recommend(tmp_path, *args):
    env = dict(os.environ, SWARM_WORKSPACE=str(tmp_path))
    out = subprocess.run([sys.executable, str(SCRIPTS / "recommend_systems.py"), *args, "--json"],
                         capture_output=True, text=True, env=env, timeout=60)
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


def test_missing_thumbnails_are_reported(tmp_path):
    """A fresh workspace has no PNGs: no url to a missing file, and the command that draws them."""
    res = _recommend(tmp_path, "--audience", "team", "--outcome", "education", "--context", "meeting",
                     "--tone", "professional", "--top", "3")
    recs = res["recommendations"]
    assert recs and all(r["thumbnail_url"] is None and r["thumbnail_missing"] for r in recs), recs
    cmd = res["make_thumbnails"]
    assert 'render_style_thumbnails.py" --only ' in cmd
    assert cmd.split("--only ")[1].split(",") == [r["slug"] for r in recs]


def test_thumbnail_url_is_absolute_raw_endpoint(tmp_path):
    """CRITICAL render contract (Gate-2): chat ContentBlockRenderer passes NO basePath,
    so a workspace-RELATIVE markdown image does NOT resolve and shows broken. The
    gallery MUST emit an ABSOLUTE http:// URL to /api/workspace/file/raw for a PNG that
    exists, which MarkdownRenderer.resolveImageSrc passes through unchanged."""
    first = _recommend(tmp_path, "--audience", "leadership", "--tone", "serious", "--top", "3")
    shots = tmp_path / "Knowledge" / "assets" / "deck-styles"
    shots.mkdir(parents=True)
    for r in first["recommendations"]:
        (shots / f"{r['slug']}.png").write_bytes(b"png")
    sigs = {r["slug"]: rt.thumb_sig(r["slug"]) for r in first["recommendations"]}
    (shots / ".thumb-inputs.json").write_text(json.dumps(sigs))
    res = _recommend(tmp_path, "--audience", "leadership", "--tone", "serious", "--top", "3")
    assert res["make_thumbnails"] is None
    for r in res["recommendations"]:
        u = r["thumbnail_url"]
        assert not r["thumbnail_missing"]
        assert u.startswith("http://") or u.startswith("https://"), \
            f"thumbnail_url must be absolute (chat can't resolve relative): {u}"
        assert "/api/workspace/file/raw?path=" in u, f"must hit the raw endpoint: {u}"
        assert u.endswith(".png")


def test_stale_thumbnails_are_reported(tmp_path):
    """A PNG drawn from older inputs (another fingerprint, or none recorded) counts as missing."""
    first = _recommend(tmp_path, "--audience", "team", "--tone", "professional", "--top", "2")
    a, b = [r["slug"] for r in first["recommendations"]]
    shots = tmp_path / "Knowledge" / "assets" / "deck-styles"
    shots.mkdir(parents=True)
    (shots / f"{a}.png").write_bytes(b"png")
    (shots / f"{b}.png").write_bytes(b"png")
    (shots / ".thumb-inputs.json").write_text(json.dumps({a: rt.thumb_sig(a), b: "old-inputs"}))
    res = _recommend(tmp_path, "--audience", "team", "--tone", "professional", "--top", "2")
    by = {r["slug"]: r for r in res["recommendations"]}
    assert by[a]["thumbnail_url"] and not by[a]["thumbnail_missing"]
    assert by[b]["thumbnail_url"] is None and by[b]["thumbnail_missing"]
    assert res["make_thumbnails"].endswith("--only " + b)


# ---------- thumbnails show the system's own colour and font ----------

def test_thumbnail_inputs_come_from_theme_css():
    blue = rt.theme_inputs("blue-professional")
    assert blue["accent"].lower() == "#1e2bfa" and blue["display"] == "Space Grotesk", blue
    forest = rt.theme_inputs("editorial-forest")
    assert forest["display"] == "Source Serif 4", forest
    css = rt.theme_css("blue-professional")
    html = rt.build_html("blue-professional", "Blue Professional", css, rt.latin_link("blue-professional"), "", "")
    assert css in html and "var(--accent)" in html and "var(--font-display)" in html
    # the thumbnail link loads the Latin families only (a CJK family is hundreds of files)
    link = rt.latin_link("editorial-forest")
    assert "Source+Serif+4" in link and "Noto" not in link and "LXGW" not in link


def test_every_system_has_thumbnail_inputs():
    for slug in rt.systems():
        i = rt.theme_inputs(slug)
        assert i["accent"] and i["display"] and i["bg"], slug


def _hex_lum(hx):
    """WCAG relative luminance of a #rrggbb colour."""
    def lin(c):
        return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4
    r, g, b = (lin(int(hx[k:k + 2], 16) / 255) for k in (1, 3, 5))
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def test_theme_ink_is_readable_on_its_slide():
    """The ink a theme sets reads on its slide colour (WCAG contrast >= 4.5) wherever both are hex."""
    for slug in rt.systems():
        i = rt.theme_inputs(slug)
        if not (i["ink"].startswith("#") and i["bg"].startswith("#")):
            continue
        a, b = _hex_lum(i["ink"]) + 0.05, _hex_lum(i["bg"]) + 0.05
        assert max(a, b) / min(a, b) >= 4.5, f"{slug}: ink {i['ink']} on {i['bg']}"


def test_broken_theme_css_is_an_error(monkeypatch):
    """A design.md without a usable Theme CSS block stops the thumbnailer with its name."""
    monkeypatch.setattr(rt, "design_text", lambda slug: "# no theme here\n")
    with pytest.raises(rt.ThemeError, match="blue-professional"):
        rt.theme_inputs("blue-professional")
    with pytest.raises(rt.ThemeError, match="unknown design system"):
        rt.main(["--only", "no-such-system"])


# ---------- a clean professional request: sans systems first, taglines that agree ----------

PROFESSIONAL_PROFILES = [p for p, (want, _n), _a, _b in REGISTER_TABLE if want == PROFESSIONAL]


@pytest.mark.parametrize("profile", PROFESSIONAL_PROFILES)
def test_professional_request_ranks_sans_systems_first(profile):
    """From the third trial: 「简洁专业」 ranked monochrome's literary card and editorial-forest's
    Source Serif 4 second and third. A professional request's first three are sans systems (display
    and body faces), and no serif system ranks above a sans one."""
    cards = {c["slug"]: c for c in rec.load_cards()}
    order = _ranked(*profile)
    assert all(cards[s]["faces"] == "sans" for s in order[:3]), [(s, cards[s]["faces"]) for s in order[:3]]
    faces = [cards[s]["faces"] for s in order if cards[s]["register"] != "professional"]
    assert faces == sorted(faces, key=lambda f: f == "serif"), list(zip(order, faces))


def test_system_faces_read_the_theme_css():
    assert rec.system_faces("blue-professional") == "sans"
    assert rec.system_faces("editorial-forest") == "serif"      # Source Serif 4
    assert rec.system_faces("long-table") == "serif"            # a Fraunces body


def _theme_families(slug):
    import re
    css = rt.theme_css(slug)
    out = set()
    for m in re.finditer(r"(?:--font-[a-z-]+|font-family)\s*:\s*([^;]+);", css):
        out |= {f.strip().strip("'\"") for f in m.group(1).split(",")}
    return out - {"serif", "sans-serif", "monospace", "cursive", "fantasy", "system-ui"}


def tagline_font_problems(slug, tagline, known):
    """The fonts a tagline names that its Theme CSS does not set, and a family it names as the
    headline or display face that is not the Theme CSS's display face."""
    import re
    own = _theme_families(slug)
    display = rt.theme_inputs(slug)["display"]
    text, named = tagline, []
    for fam in sorted(known, key=len, reverse=True):      # "Caveat Brush" before "Caveat"
        if re.search(rf"\b{re.escape(fam)}\b", text):
            named.append(fam)
            text = re.sub(rf"\b{re.escape(fam)}\b", "§", text)
    out = [f"names {f}, which its Theme CSS does not set" for f in named if f not in own]
    for fam in named:
        if re.search(rf"\b{re.escape(fam)}\b(?:[ -](?:serifs?|sans|italic|display))* (?:headlines?|display)\b",
                     tagline) and fam != display:
            out.append(f"calls {fam} its headline face; its Theme CSS display face is {display}")
    return out


def test_taglines_name_theme_fonts():
    """Tagline, thumbnail and register agree: the thumbnail draws the Theme CSS display face and
    the register follows the fonts, so a tagline names only the Theme CSS's fonts, in their roles
    (monochrome's said "Lora serif headlines" while its headlines are Jost)."""
    known = set().union(*(_theme_families(s) for s in rt.systems())) | {"Instrument Serif", "Lora", "Playfair"}
    problems = {c["slug"]: p for c in rec.load_cards()
                if (p := tagline_font_problems(c["slug"], c["tagline"], known))}
    assert not problems, problems


def test_tagline_check_refuses_the_trials_monochrome_line():
    known = {"Lora", "Jost", "Instrument Serif"}
    assert tagline_font_problems("monochrome", "Ivory ledger paper; Lora serif headlines, Jost body", known)
    assert not tagline_font_problems("monochrome", "Ivory ledger paper; Jost headlines, Lora quotes", known)


# ---------- Chinese thumbnails for a Chinese brief ----------

def test_chinese_thumbnail_page_carries_a_chinese_line():
    css = rt.theme_css("blue-professional")
    links = rt.thumb_links("blue-professional", lang="zh")
    assert any("Noto+Sans+SC" in u for u in links), links          # its own Chinese family
    assert not any("Noto" in u for u in rt.thumb_links("blue-professional"))   # Latin stays Latin
    page = rt.build_html("blue-professional", "Blue Professional", css, links, "", "", "zh")
    assert rt.CJK_LINE in page and '<html lang="zh">' in page and "Noto+Sans+SC" in page
    assert rt.CJK_LINE not in rt.build_html("blue-professional", "Blue Professional", css,
                                            rt.thumb_links("blue-professional"), "", "")
    assert rt.png_name("monochrome", "zh") == "monochrome.zh.png" and rt.png_name("monochrome") == "monochrome.png"
    assert rt.thumb_sig("monochrome", lang="zh") != rt.thumb_sig("monochrome")


def test_chinese_brief_points_at_chinese_thumbnails(tmp_path):
    res = _recommend(tmp_path, "--audience", "team", "--tone", "professional", "--top", "2", "--lang", "zh")
    recs = res["recommendations"]
    assert all(r["thumbnail"].endswith(".zh.png") and r["thumbnail_missing"] for r in recs), recs
    assert res["make_thumbnails"].endswith(" --lang zh")
    shots = tmp_path / "Knowledge" / "assets" / "deck-styles"
    shots.mkdir(parents=True)
    a = recs[0]["slug"]
    (shots / f"{a}.png").write_bytes(b"png")                       # a Latin one does not count
    (shots / ".thumb-inputs.json").write_text(json.dumps({a: rt.thumb_sig(a)}))
    again = _recommend(tmp_path, "--audience", "team", "--tone", "professional", "--top", "2", "--lang", "zh")
    assert again["recommendations"][0]["thumbnail_missing"]
    (shots / f"{a}.zh.png").write_bytes(b"png")
    (shots / ".thumb-inputs.json").write_text(json.dumps({f"{a}.zh": rt.thumb_sig(a, lang="zh")}))
    done = _recommend(tmp_path, "--audience", "team", "--tone", "professional", "--top", "2", "--lang", "zh")
    assert done["recommendations"][0]["thumbnail_url"].endswith(f"{a}.zh.png")


@pytest.mark.slow
def test_chinese_thumbnail_draws_the_chinese_line(tmp_path, monkeypatch):
    """Rendered: the zh thumbnail differs from the Latin one where the Chinese line sits."""
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from test_work_common import browser_problem
    problem = browser_problem()
    if problem:
        pytest.skip(problem)
    monkeypatch.setattr(rt, "OUT", tmp_path)
    try:
        assert rt.main(["--only", "blue-professional"]) == 0
        assert rt.main(["--only", "blue-professional", "--lang", "zh"]) == 0
    except Exception as exc:  # noqa: BLE001 — no network for the font files
        if type(exc).__name__ in ("RenderEnvError", "RenderError", "FetchError"):
            pytest.skip(str(exc))
        raise
    from PIL import Image, ImageChops
    en = Image.open(tmp_path / "blue-professional.png").convert("L")
    zh = Image.open(tmp_path / "blue-professional.zh.png").convert("L")
    w, h = zh.size
    band = ImageChops.difference(en, zh).crop((0, int(h * 0.55), w, h))
    assert band.getbbox() is not None, "the Chinese line is not drawn"
    def dark(img):
        return sum(img.crop((0, int(h * 0.55), w, h)).histogram()[:90])
    assert dark(zh) > dark(en) + 500
