"""A film under a minute reads only what scripts/read.py prints: every section of every reference INSTRUCTIONS.md
routes to is classified in its reading map (who reads it, or why a short film never does), the path of a 30 s
explainer is a fraction of the references it used to be routed to, and the rules a short film needs are on it.
Run: python3 -m pytest tests/test_reading_path.py -q   (from the skill directory)"""
import os
import re
import subprocess
import sys


from mv_fixtures import SKILL

import read as RD  # noqa: E402  (mv_fixtures puts scripts/ on the path)

READS = {"all", "choose", "review", "review:explainer", "review:ad", "scenes>6", "images", "genre:explainer",
         "genre:ad", "method:*", "mode:*", "style:*", "style:digest", "layer-parts"}
NEVER_SHORT = {"new-style", "revision", "long", "examples"}   # a new style, a revision turn, a film of a minute or more
MAKE_BUDGET_KB = {"explainer": 98.5, "ad": 104.0}     # a ratchet: lower it when the path shrinks, never raise it
SHORT_PATH_KB = 127.5      # choose + make + review of a 30 s principle explainer in exec-brief (was 133.8): a ratchet


def text(rel):
    return open(os.path.join(SKILL, *rel.split("/")), encoding="utf-8").read()


def section(doc, heading):
    m = re.search(r"^## " + re.escape(heading) + r".*?$(.*?)(?=^## |\Z)", doc, re.M | re.S)
    assert m, heading
    return m.group(1)


def map_files():
    """every file the map names, with <style> expanded to every installed style"""
    out = []
    for key in RD.READING_MAP:
        out += [(key, key.replace("<style>", s)) for s in RD.styles()] if "<style>" in key else [(key, key)]
    return out


def routed_by_instructions():
    """the files INSTRUCTIONS.md's reference table names (references/..., templates/...)"""
    ins = text("INSTRUCTIONS.md")
    table = ins[ins.index("| Need | Read |"):ins.index("**Three axes")]
    return set(re.findall(r"`((?:references|templates)/[^`]+\.(?:md|css|html|json))`", table))


def test_every_reference_section_is_classified():
    """no section a short film might need can sit outside the map: a new reference file or section fails here
    until it is classified"""
    keys = {k for k, _ in map_files()}
    for rel in routed_by_instructions():
        key = re.sub(r"references/styles/(?!INDEX)[^/]+\.(md|css)$", r"references/styles/<style>.\1", rel)
        assert key in keys, f"{rel} is routed by INSTRUCTIONS.md but not in read.py's READING_MAP"
    for name in os.listdir(os.path.join(SKILL, "references")):
        if name.endswith(".md"):
            assert f"references/{name}" in keys, f"references/{name} is not in read.py's READING_MAP"
    for key, rel in map_files():
        body = text(rel)
        secs = [s for s in RD.sections(body, markdown=rel.endswith(".md")) if s[2] < s[3]]
        assert secs, rel
        for i, sec in enumerate(secs):
            when = RD.when_of(key, secs, i)
            assert when is not None, f"{rel} § {sec[1]} is not classified"
            assert when in READS | NEVER_SHORT, f"{rel} § {sec[1]}: unknown class {when!r}"
            if when in ("method:*", "mode:*") and sec[0] == (3 if when == "method:*" else 2):
                assert RD.ID_HEADING.search(sec[1]), f"{rel} § {sec[1]}: a {when} section needs its id in backticks"
    # every method and mode in the selection tables has its own section
    wm, pm = text("references/writing-methods.md"), text("references/production-modes.md")
    for m in RD.methods():
        assert re.search(rf"^### `{m}` - ", wm, re.M), m
    for m in re.findall(r"^\| `([a-z0-9-]+)` \|", pm[:pm.index("## Rules shared")], re.M):
        assert m in RD.modes(), m
    # what a short film skips as "new-style" in INDEX.md loses no choice: every installed style is named in
    # § How to choose, which the choose stage reads
    how = section(text("references/styles/INDEX.md"), "How to choose")
    for s in RD.styles():
        assert s in how, f"style {s} is not named in INDEX.md § How to choose"
    # a revision turn reads what the short path skips for it
    assert "director.md` § 14" in section(text("INSTRUCTIONS.md"), "Revision turns")
    # what only a longer film reads is a section of its own, named so
    for key, rel in map_files():
        body = text(rel)
        secs = [s for s in RD.sections(body, markdown=rel.endswith(".md")) if s[2] < s[3]]
        for i, sec in enumerate(secs):
            if RD.when_of(key, secs, i) == "long":
                assert sec[1] == "A minute or more" or "A minute or more" in RD.ancestors(secs, i), (rel, sec[1])


def choice(**kw):
    c = {"genre": "explainer", "method": "principle", "mode": "explainer", "style": "exec-brief", "scenes": 5,
         "images": False}
    c.update(kw)
    return c


def short_path(c):
    return RD.path("choose") + RD.path("make", c) + RD.path("review")


def size(units):
    return sum(len(u["text"].encode("utf-8")) for u in units)


def test_short_path_for_a_30s_explainer_is_short():
    """what a 30 s principle explainer in exec-brief reads, against the whole files INSTRUCTIONS.md routed it to"""
    units = short_path(choice())
    routed = ["references/project-contract.md", "references/director.md", "references/explainer-playbook.md",
              "references/writing-methods.md", "references/production-modes.md", "references/shot-types.md",
              "references/styles/INDEX.md", "references/styles/exec-brief.md", "references/styles/exec-brief.css",
              "references/scene-contract.md", "templates/scene.html", "templates/film.json", "references/craft-rubric.md"]
    before = sum(len(text(r).encode("utf-8")) for r in routed)
    assert size(units) <= 0.6 * before, (size(units), before)
    assert size(units) / 1000 <= SHORT_PATH_KB, size(units)
    for c in (choice(), choice(genre="ad", method="product", mode="feed-ad", style="dark-keynote")):
        make = size(RD.path("make", c)) / 1000
        assert make <= MAKE_BUDGET_KB[c["genre"]], (c["method"], make)
    # the style's CSS is a digest: its tokens and classes, never the rules' bodies
    css = next(u["text"] for u in RD.path("make", choice()) if u["file"].endswith(".css"))
    assert "{" not in css and "tokens: --u:" in css and ".eb-statement" in css and "statements:" in css
    assert len(css) < 0.4 * len(text("references/styles/exec-brief.css"))
    # a longer film's planning row and an explainer's review table are not on the make path
    joined_make = "\n".join(u["text"] for u in RD.path("make", choice()))
    assert "| 3 min |" not in joined_make and "## 10. Symptoms and fixes" not in joined_make
    review = "\n".join(u["text"] for u in RD.path("review", {"genre": "explainer"}))
    assert "## 10. Symptoms and fixes" in review and "Logo or company intro opens" not in review
    joined = "\n".join(u["text"] for u in units)
    assert "### `principle` - Mechanism explainer" in joined and "## `explainer` - Code-animation explainer" in joined
    for other in ("### `science`", "### `product`", "## `product-intro`", "## `meeting-share`", "# Ad playbook",
                  "## 14. Revisions", "# Creating a new style", "## Style contract", "## Ad family",
                  "### Optional AI-generated images", "## Image-gen guidance"):
        assert other not in joined, other
    names = [u["file"] for u in units]
    assert "references/stylegen.md" not in names and "templates/scene-writer-brief.md" not in names
    assert not any("styles/" in n and "exec-brief" not in n and "INDEX" not in n for n in names)
    # the optional parts come when the film needs them
    more = "\n".join(u["text"] for u in RD.path("make", choice(scenes=8, images=True)))
    assert "# Brief for scene-writing sub-agents" in more and "Optional AI-generated images" in more
    assert "## Image-gen guidance" in more


def test_short_path_reads_the_rules_a_short_film_needs():
    """the rules every short film needs are on its path, for an explainer and for an ad"""
    for c in (choice(), choice(genre="ad", method="product", mode="feed-ad", style="dark-keynote")):
        joined = "\n".join(u["text"] for u in RD.path("make", c))
        for rule in ("CJK chars / 4.5 + other chars / 15 + 1.5", "no new text block lands in the last 1.2 s",
                     "The first 0.4 s of any scene carries no key text", "`MV.cue(id, lead = 0.1)`", "FL.setup(tl, opts)",
                     "every move lasts at least 0.25 s", "never fully still", "safe area", "caption band",
                     "Full-width punctuation in Chinese text", "Approximate numbers stay approximate",
                     "Banned words", "-14 LUFS", "One accent", "The last clause of a scene introduces no new",
                     "at most 1.05", "fromTo` or `set` only", "Hook", "deletion test".capitalize(),
                     # rules each kept once when the playbooks stopped repeating director.md
                     "Banned openings", "on mute", "never repeats the full", "Ad line", "Prices: final price biggest",
                     "At least one key reveal sits in the second half", "ghost (about 20% opacity)",
                     "A key number lands when it is spoken", "Thesis or promise by scene 2", "Reference works",
                     "No superlatives", "Offers and guarantees", "At most one number per sentence",
                     "at most one or two per\n  scene", "Portrait ads run", "New text appears no later than about 3 s",
                     "measured speaking rate", "target band", "Every clause names one visual element",
                     "| Audience |", "Benefit over feature"):
            assert rule in joined, (c["method"], rule)
        playbook = "# Explainer playbook" if c["genre"] == "explainer" else "# Ad playbook"
        assert playbook in joined
        genre_only = (("| Gap |", "| Spine |", "Verbatim mode", "Data graphics", "| Concept |") if c["genre"] == "explainer"
                      else ("| Promise |", "| Product's role |", "rhythm pattern", "**One action only**",
                            "支持 65W 快充", "Full-screen impacts"))
        for rule in genre_only:
            assert rule in joined, (c["method"], rule)
        # one copy: a rule stated in director.md is not stated again in the playbook it reads (compared without
        # whitespace, so a copy in another layout, such as the CSS digest's, still counts)
        flat = re.sub(r"\s+", "", joined)
        for once in ("hold >= Chinese chars / 4.5", "Hello everyone", "赋能 (empower)", "| 0.1-0.3 s |",
                     "The picture grows with the narration", "最 (most)",
                     # kept once when the short path stopped repeating them
                     "The body almost always runs 3-6 scenes", "Years, integers, percentages and decimals",
                     "first ask Y", "adjacent scenes never", "chars x 0.75", "= 2 chars", "never fully still for more than 2 s",
                     "three to two", "--cap-bg: rgba(22,24,30"):
            assert flat.count(re.sub(r"\s+", "", once)) <= 1, (c["method"], once)


def test_instructions_route_short_films_to_read_py():
    ins = text("INSTRUCTIONS.md")
    head = ins[:ins.index("| Need | Read |")]
    for stage in ("--stage choose", "--stage make --seconds", "--stage review"):
        assert f'"$SWARM_BACKEND_BIN" py "$SKILL_DIR/scripts/read.py" {stage}' in head, stage
    assert "film under a minute" in head and "never open a reference whole" in head
    assert "A film of a minute or more" in head
    assert "read.py" in text("SKILL.md")
    assert "read.py --stage review" in section(ins, "8. Review — measure first, then look")


def test_read_py_cli(tmp_path):
    r = subprocess.run([sys.executable, os.path.join(SKILL, "scripts", "read.py"), "--stage", "make", "--seconds", "30",
                        "--method", "principle", "--style", "exec-brief", "--list"],
                       capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr
    assert "==> references/writing-methods.md § `principle` - Mechanism explainer" in r.stdout
    assert re.search(r"==> make: \d+ section\(s\), [\d.]+ KB", r.stdout)
    bad = subprocess.run([sys.executable, os.path.join(SKILL, "scripts", "read.py"), "--stage", "make", "--seconds", "30",
                          "--method", "nope", "--style", "exec-brief"], capture_output=True, text=True, timeout=60)
    assert bad.returncode == 2 and "--method 'nope'" in bad.stderr
    long = subprocess.run([sys.executable, os.path.join(SKILL, "scripts", "read.py"), "--stage", "make", "--seconds", "90",
                           "--method", "principle", "--style", "exec-brief", "--list"],
                          capture_output=True, text=True, timeout=60)
    assert long.returncode == 0 and "not under a minute" in long.stderr


def test_short_path_skips_what_a_30s_explainer_does_not_use():
    """a style's known gaps and code samples, and the film layer's parts when the style asks for none, are off the
    short path; a style that asks for parts gets them with the template; nothing is lost from the files"""
    make = "\n".join(u["text"] for u in RD.path("make", choice()))
    for gone in ("## Known gaps", "### Snippets", "eb-chapter-no\", {y: 36", "### Parts a style asks for", "\"_about\""):
        assert gone not in make, gone
    assert "FL.setup(tl, opts)" in make and "FL.at(id, move, text)" in make and "A deck's type" in make
    files = [u["file"] for u in RD.path("make", choice())]
    assert "templates/film.json" not in files
    dark = RD.path("make", choice(method="meeting-share", mode="meeting-share", style="exec-dark", layer=True))
    assert "### Parts a style asks for" in "\n".join(u["text"] for u in dark)
    assert "templates/film.json" in [u["file"] for u in dark]
    assert RD.asks_for_layer_parts("exec-dark") and not RD.asks_for_layer_parts("exec-brief")
    eb = text("references/styles/exec-brief.md")
    assert "## Known gaps" in eb and "### Snippets" in eb and "eb-chapter-no" in eb
