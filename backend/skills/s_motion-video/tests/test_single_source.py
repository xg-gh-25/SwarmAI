"""Each number and default the docs share is stated once, where the others refer to it, and a contradiction fails
here: the camera push (project-contract.md, the same numbers as film.py and film-layer.js), which film-layer parts
are on (film.py's defaults, which templates/film.json carries; a style names the parts it asks for in its own file),
and how a film's style is chosen when the person did not choose one (styles/INDEX.md § How to choose, with each
method's fallback style in writing-methods.md's table).
Run: python3 -m pytest tests/test_single_source.py -q   (from the skill directory)"""
import json
import os
import re

from mv_fixtures import SKILL  # noqa: F401  (also puts scripts/ on sys.path)
import film  # noqa: E402
import read as RD  # noqa: E402

DOC_DIRS = ("", "references", os.path.join("references", "styles"), "templates")
PARTS = {"plate", "mask", "vignette", "kicker", "progress"}


def text(*rel):
    return open(os.path.join(SKILL, *rel), encoding="utf-8").read()


def docs():
    """{relative path: text} of every document the skill's readers see (code is the source of the numbers)"""
    out = {}
    for d in DOC_DIRS:
        for name in sorted(os.listdir(os.path.join(SKILL, d))):
            rel = os.path.join(d, name)
            if name.endswith((".md", ".json", ".html")) and os.path.isfile(os.path.join(SKILL, rel)):
                out[rel.replace(os.sep, "/")] = text(rel)
    return out


def section(doc, heading):
    m = re.search(r"^## " + re.escape(heading) + r".*?$(.*?)(?=^## |\Z)", doc, re.M | re.S)
    assert m, heading
    return m.group(1)


def test_camera_push_is_stated_once():
    js = text("runtime", "film-layer.js")
    cap = float(re.search(r"var PUSH_MAX = ([\d.]+)", js).group(1))
    scale, secs = re.search(r"var PUSH_RATE = Math\.log\(([\d.]+)\) / (\d+)", js).groups()
    assert cap == film.PUSH_MAX
    contract = text("references", "project-contract.md")
    assert f"at most {film.PUSH_MAX:g}" in contract and f"{scale} over {secs} s" in contract
    bad = []
    for rel, body in docs().items():
        if rel == "references/project-contract.md":
            continue
        for i, line in enumerate(body.splitlines(), 1):
            low = line.lower()
            if "push" not in low or re.search(r"plate|image|figure|photo", low):
                continue
            if re.search(r"\b1\.0\d\b", line):                  # a camera scale (1.00-1.09) next to a push
                bad.append(f"{rel}:{i}: {line.strip()[:160]}")
            elif "#camera" in line and re.search(r"\d\s?%", line):
                bad.append(f"{rel}:{i}: {line.strip()[:160]}")
    assert not bad, "a camera push number outside project-contract.md (refer to it instead):\n" + "\n".join(bad)


def test_template_film_json_is_film_py_defaults():
    """copying the template switches on nothing the style did not ask for"""
    t = json.loads(text("templates", "film.json"))
    assert {k: v for k, v in t.items() if not k.startswith("_")} == film.DEFAULTS
    assert not any(t[p] for p in PARTS) and t["push"] is True


def test_film_layer_parts_are_named_by_the_style_only():
    styles = RD.styles()
    named = {}
    for s in styles:
        m = re.search(r"^Film layer: ([a-z, ]+?) \(", text("references", "styles", f"{s}.md"), re.M)
        if m:
            named[s] = {p.strip() for p in m.group(1).split(",")}
            assert named[s] <= PARTS, (s, named[s])
    assert named.get("exec-dark") == PARTS              # its identity rules: photo plate, mask, Kicker, progress bar
    for rel in ("INSTRUCTIONS.md", "references/scene-contract.md", "templates/film.json", "references/project-contract.md"):
        body = text(*rel.split("/"))
        for s in styles:
            assert not re.search(rf"\b{re.escape(s)}:\s*(?:plate|mask|vignette|kicker|progress)", body), (rel, s)
    assert "`Film layer:` line" in section(text("references", "scene-contract.md"), "The film layer")


def test_one_rule_chooses_the_style():
    wm = text("references", "writing-methods.md")
    for rel, body in (("references/writing-methods.md", wm), ("references/director.md", text("references", "director.md")),
                      ("INSTRUCTIONS.md", text("INSTRUCTIONS.md"))):
        assert not re.search(r"default style", body, re.I), f"{rel} states a default style of its own"
    how = section(text("references", "styles", "INDEX.md"), "How to choose")
    assert "first match wins" in how and "fallback style" in how and "writing-methods.md" in how
    assert "`styles/INDEX.md` § How to choose" in text("references", "director.md")
    assert "`INDEX.md` §\n   How to choose" in text("INSTRUCTIONS.md")
    catalog = set(re.findall(r"^\| ([a-z0-9-]+) \|", section(text("references", "styles", "INDEX.md"), "Catalog (50)"), re.M))
    head = wm[wm.index("| id | Name | Group | One-line test | Fallback style |"):wm.index("---", wm.index("| id |") + 80)]
    rows = re.findall(r"^\| `([a-z0-9-]+)` \|[^|]*\|\s*(?:explainer|ad)\s*\|[^|]*\|([^|]+)\|$", head, re.M)
    assert {m for m, _ in rows} == set(RD.methods()), rows
    for method, cell in rows:
        ids = re.findall(r"`([a-z0-9-]+)`", cell)
        assert ids and all(i in catalog for i in ids), (method, cell)
