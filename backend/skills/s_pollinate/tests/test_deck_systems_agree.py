"""Every deck design system says one thing: its prose, its front matter and its register agree
with its Theme CSS.

Reads the real systems/<id>/design.md files (no network, no browser):
  - every component a design.md names (a front-matter component id, {components.x}, or a class
    the prose writes as `.x`) has a rule for its class in the Theme CSS or in viewport-base.css,
    so a design.md never describes a component an agent then finds unstyled;
  - the prose gives sizes on the stage: no vw, vh, vmin, vmax, rem or clamp(), every px value
    is one the Theme CSS or viewport-base.css sets, and a `--size-x` it gives with a px value
    gives that variable's value;
  - a component the prose requires (named in a sentence that says every / always / any new /
    must / non-optional / required / don't omit) has a rule for its class in the Theme CSS, so
    an agent that follows the prose finds the class styled;
  - the front matter gives no size the 1920x1080 stage cannot use (vw, vh, rem, clamp()) and
    no font size: type sizes live in the Theme CSS scale only, so the two cannot disagree; a
    component the Theme CSS styles has the same width and height in both;
  - a system in the professional register has a sans display face and a sans Chinese body:
    a literary serif is the editorial register's voice, not a clean professional one.
"""
from __future__ import annotations

import re
from pathlib import Path

import pytest
import yaml

SKILL = Path(__file__).resolve().parent.parent
SYSTEMS_DIR = SKILL / "templates" / "html-deck" / "systems"
SYSTEMS = sorted(p.parent.name for p in SYSTEMS_DIR.glob("*/design.md"))


def _design(slug: str) -> str:
    return (SYSTEMS_DIR / slug / "design.md").read_text(encoding="utf-8")


def _front_matter(text: str) -> dict:
    return yaml.safe_load(text.split("\n---", 1)[0].lstrip("-\n")) or {}


def _theme_match(text: str):
    m = re.search(r"^## Theme CSS\s*\n+```css\n(.*?)\n```", text, re.M | re.S)
    assert m, "no Theme CSS block"
    return m


def _uncomment(css: str) -> str:
    return re.sub(r"/\*.*?\*/", "", css, flags=re.S)


def _rules(css: str) -> list:
    """(selector, declarations) of every rule, the innermost blocks of @media included."""
    return [(sel.strip(), body) for sel, body in re.findall(r"([^{}]+)\{([^{}]*)\}", _uncomment(css))]


def css_classes(css: str) -> set:
    """The class names the Theme CSS has a rule for (in a selector, not in a value)."""
    out = set()
    for sel, _ in _rules(css):
        out |= set(re.findall(r"\.([a-zA-Z][\w-]*)", sel))
    return out


# ---------- a component the prose requires has CSS ----------

REQUIREMENT = re.compile(r"\b(?:every|always|any new|must|non-optional|required)\b"
                         r"|\b(?:don't|do not|never) omit\b", re.I)

# The source template's own deck machinery. Every design.md's "On the deck stage" preamble
# says the deck stage navigates and shows the slides, so these are not drawn on a slide and
# get no Theme CSS, whatever the source prose says about them.
DECK_MACHINERY = {"slide", "active", "prev", "stage", "is-active", "nav-dot", "nav-dots",
                  "nav-arrow", "nav-btn", "nav-hint", "custom-cursor"}


def required_components(text: str) -> dict:
    """{component: the sentence that requires it} for a design.md.

    The prose is everything after the Theme CSS block, without code blocks. A name is a
    front-matter component id or a class the prose writes as `.name`; it is mentioned as
    {components.name}, `.name`, `name`, or (hyphenated names only) the bare word."""
    m = _theme_match(text)
    comps = set((_front_matter(text).get("components") or {}).keys())
    prose = re.sub(r"^```.*?^```", "", text[m.end():], flags=re.M | re.S)
    names = comps | set(re.findall(r"`\.([a-z][a-z0-9-]*)", prose))
    found = {}
    for line in prose.splitlines():
        sentences = [line] if line.lstrip().startswith("|") else re.split(r"(?<=[.!?])\s+", line)
        for sentence in sentences:
            if not REQUIREMENT.search(sentence):
                continue
            for name in names:
                e = re.escape(name)
                pat = rf"\{{components\.{e}\}}|`\.?{e}`"
                if "-" in name:
                    pat += rf"|(?<![\w.{{`-]){e}(?![\w-])"
                if re.search(pat, sentence):
                    found.setdefault(name, sentence.strip())
    return found


def test_detector_finds_required_components():
    """The finding's own examples, in each form the prose writes them; a mention without a
    requirement word and a class inside a code block are not requirements."""
    text = ("---\nname: x\ncomponents:\n  step-circle: {}\n  cta-button: {}\n  bar-fill: {}\n"
            "  quiet-thing: {}\n---\n\n## Theme CSS\n\n```css\n:root { --x: 1px; }\n"
            "deck-stage .bar-fill { width: 1px; }\n```\n\n## Layout\n"
            "Every content slide carries a `.slide-header` band.\n"
            "- Don't omit the slide-header on a content slide.\n"
            "- **Every CTA is the `{components.cta-button}` pattern.**\n"
            "Any new step uses the {components.step-circle}.\n"
            "Any new chart bar uses `{components.bar-fill}`.\n"
            "The quiet-thing sits wherever it fits.\n"
            "```css\n.every-in-code { }\n```\n")
    req = required_components(text)
    assert set(req) == {"slide-header", "cta-button", "step-circle", "bar-fill"}, req
    css = _theme_match(text).group(1)
    assert sorted(n for n in req if n not in css_classes(css)) == ["cta-button", "slide-header", "step-circle"]


@pytest.mark.parametrize("slug", SYSTEMS)
def test_required_components_have_css(slug):
    text = _design(slug)
    classes = css_classes(_theme_match(text).group(1))
    req = required_components(text)
    missing = {n: s for n, s in req.items() if n not in classes and n not in DECK_MACHINERY}
    assert not missing, (f"{slug}: the prose requires components its Theme CSS has no rule for:\n"
                         + "\n".join(f"  .{n}: {s[:160]}" for n, s in sorted(missing.items())))


# ---------- every component a design.md names has CSS ----------

BASE_CSS = (SKILL / "templates" / "html-deck" / "shared" / "viewport-base.css").read_text(encoding="utf-8")


def _prose(text: str) -> str:
    """The prose of a design.md: everything but its front matter and its code blocks."""
    body = text.split("\n---", 1)[1] if text.startswith("---") else text
    return re.sub(r"^```.*?^```", "", body, flags=re.M | re.S)


def named_components(text: str) -> dict:
    """{component: where it is named} for a design.md: each front-matter component id, each
    {components.x} and each class the prose writes as `.x`."""
    found = {name: "front matter components" for name in (_front_matter(text).get("components") or {})}
    prose = _prose(text)
    for name in re.findall(r"\{components\.([a-z0-9-]+)\}", prose):
        found.setdefault(name, f"{{components.{name}}} in the prose")
    for name in re.findall(r"`\.([a-z][a-z0-9-]*)", prose):
        found.setdefault(name, f"`.{name}` in the prose")
    return found


def unstyled_components(text: str) -> dict:
    classes = css_classes(_theme_match(text).group(1)) | css_classes(BASE_CSS)
    return {n: w for n, w in named_components(text).items() if n not in classes and n not in DECK_MACHINERY}


def test_named_component_detector():
    """Every form a design.md names a component in counts, with or without a requirement word;
    a class inside a code block is not a mention, and a class viewport-base.css styles is styled."""
    text = ("---\nname: x\ncomponents:\n  cover-dots: {}\n  bar-fill: {}\n  nav-btn: {}\n---\n\n"
            "## Theme CSS\n\n```css\n:root { --x: 1px; }\ndeck-stage .bar-fill { width: 1px; }\n```\n\n"
            "The quiet {components.closing-circles} sit behind the title.\n"
            "A `.detail-block` holds a list; a `.card` holds the rest.\n"
            "```css\n.in-code { }\n```\n")
    assert sorted(unstyled_components(text)) == ["closing-circles", "cover-dots", "detail-block"]


@pytest.mark.parametrize("slug", SYSTEMS)
def test_named_components_have_css(slug):
    missing = unstyled_components(_design(slug))
    assert not missing, (f"{slug}: the design.md names components its Theme CSS has no rule for "
                         "(add the rule or drop the component):\n"
                         + "\n".join(f"  .{n} ({w})" for n, w in sorted(missing.items())))


# ---------- the prose's sizes are the Theme CSS's ----------

PX = re.compile(r"(?<![\w.#])(\d+(?:\.\d+)?)px\b")
# a range written with its unit once (13.6-16.8px): both ends are sizes
PX_RANGE = re.compile(r"(?<![\w.#])(\d+(?:\.\d+)?)\s*[-\u2013\u2014]\s*\d+(?:\.\d+)?px\b")
PROSE_VIEWPORT = re.compile(r"\d+(?:\.\d+)?\s*(?:vw|vh|vmin|vmax|rem)\b|clamp\(")
SIZE_VAR_PX = re.compile(r"`(--size-[a-z]+)`[^`|\n]{0,12}?(\d+(?:\.\d+)?)px")


def _px_values(css: str) -> set:
    return {float(v) for v in PX.findall(_uncomment(css))}


def prose_size_problems(text: str) -> list:
    css = _theme_match(text).group(1)
    allowed = _px_values(css) | _px_values(BASE_CSS)
    prose = _prose(text)
    out = [f"{m.group(0)!r} is not a stage size" for m in PROSE_VIEWPORT.finditer(prose)]
    out += [f"{v}px is a size its Theme CSS does not set" for v in PX.findall(prose) + PX_RANGE.findall(prose)
            if float(v) not in allowed]
    variables = dict(re.findall(r"(--size-[a-z]+)\s*:\s*(\d+(?:\.\d+)?)px", _uncomment(css)))
    variables = {**dict(re.findall(r"(--size-[a-z]+)\s*:\s*(\d+(?:\.\d+)?)px", _uncomment(BASE_CSS))),
                 **variables}
    for var, v in SIZE_VAR_PX.findall(prose):
        if var in variables and float(variables[var]) != float(v):
            out.append(f"`{var}` is given as {v}px; the Theme CSS sets {variables[var]}px")
    return out


def test_prose_size_check_flags_viewport_and_foreign_px():
    """The check itself, on the trial's blue-professional prose: a clamp range in px, a vw
    padding and a `--size-body` with a size the CSS does not set are refused; a px the CSS sets is not."""
    text = ("---\nname: x\n---\n\n## Theme CSS\n\n```css\n:root { --size-body: 30px; }\n"
            "deck-stage .card { border: 1.5px solid red; }\n```\n\n"
            "Body uses Inter at 13.6-16.8px clamp. Slide padding is 3.5vw. Use `clamp()`.\n"
            "Body is `--size-body` (28px). Cards carry a 1.5px border; body text is `--size-body` (30px).\n")
    problems = prose_size_problems(text)
    assert len(problems) == 6, problems
    assert any("13.6px" in p for p in problems) and any("16.8px" in p for p in problems)
    assert any("3.5vw" in p for p in problems) and any("clamp(" in p for p in problems)
    assert any("28px" in p and "30px" in p for p in problems)


@pytest.mark.parametrize("slug", SYSTEMS)
def test_prose_sizes_agree_with_theme(slug):
    problems = prose_size_problems(_design(slug))
    assert not problems, (f"{slug}: the prose gives sizes its Theme CSS does not ({len(problems)}):\n  "
                          + "\n  ".join(dict.fromkeys(problems)))


# ---------- the front matter's sizes agree with the Theme CSS ----------

VIEWPORT_SIZE = re.compile(r"\d(?:\.\d+)?\s*(?:vw|vh|vmin|vmax|rem)\b|clamp\(")


def _leaves(node, path=()):
    if isinstance(node, dict):
        for k, v in node.items():
            yield from _leaves(v, path + (str(k),))
    elif isinstance(node, list):
        for i, v in enumerate(node):
            yield from _leaves(v, path + (str(i),))
    else:
        yield path, node


def _decls(body: str) -> dict:
    return {k.strip(): v.strip() for k, v in re.findall(r"([a-z-]+)\s*:\s*([^;]+);?", body)}


def _component_css(rules: list, name: str) -> dict:
    """The declarations of the rules whose selector ends on .name."""
    out = {}
    for sel, body in rules:
        if any(re.search(rf"\.{re.escape(name)}\s*$", s.strip()) for s in sel.split(",")):
            out.update(_decls(body))
    return out


@pytest.mark.parametrize("slug", SYSTEMS)
def test_frontmatter_sizes_agree_with_theme(slug):
    text = _design(slug)
    fm = _front_matter(text)
    bad = []
    for path, value in _leaves(fm):
        if path[-1] == "fontSize":
            bad.append(f"{'.'.join(path)}: {value} (type sizes are the Theme CSS --size-* scale)")
        elif isinstance(value, str) and VIEWPORT_SIZE.search(value):
            bad.append(f"{'.'.join(path)}: {value[:80]!r} (not a stage size)")
    assert not bad, f"{slug}: front matter sizes the stage does not use:\n  " + "\n  ".join(bad)
    # a component the Theme CSS styles has one width and height
    rules = _rules(_theme_match(text).group(1))
    for name, spec in (fm.get("components") or {}).items():
        if not isinstance(spec, dict):
            continue
        css = _component_css(rules, name)
        for prop in ("width", "height"):
            v = str(spec.get(prop, ""))
            if re.fullmatch(r"\d+(?:\.\d+)?px", v) and prop in css:
                assert css[prop] == v, f"{slug}: components.{name}.{prop} is {v}, its Theme CSS says {css[prop]}"


# ---------- the professional register agrees with the fonts ----------

SERIF_FACES = {"Playfair Display", "Lora", "Cormorant Garamond", "Source Serif 4", "Newsreader",
               "Bodoni Moda", "DM Serif Display", "Instrument Serif", "Fraunces", "Libre Baskerville",
               "Shrikhand", "Alfa Slab One", "Zilla Slab", "Stardos Stencil", "Georgia", "Garamond"}
CJK_SANS = {"Noto Sans SC"}
CJK = re.compile(r"\b(SC|TC|JP|KR)\b|ZCOOL|LXGW|Ma Shan Zheng|Long Cang|Zhi Mang Xing|Liu Jian Mao Cao|Smiley")


def _stack(css: str, var: str) -> list:
    m = re.search(rf"{re.escape(var)}\s*:\s*([^;]+);", _uncomment(css))
    assert m, var
    return [f.strip().strip("'\"") for f in m.group(1).split(",")]


def test_serif_faces_cover_every_serif_stack():
    """Each display face whose stack falls back to `serif` is a known serif, so the register
    check below cannot miss a new one."""
    for slug in SYSTEMS:
        stack = _stack(_theme_match(_design(slug)).group(1), "--font-display")
        if stack[-1] == "serif":
            assert stack[0] in SERIF_FACES, f"{slug}: {stack[0]} falls back to serif; add it to SERIF_FACES"


def professional_font_problems(text: str) -> list:
    css = _theme_match(text).group(1)
    out = []
    display = _stack(css, "--font-display")
    if display[0] in SERIF_FACES or display[-1] == "serif":
        out.append(f"display face {display[0]} is a serif")
    for var in ("--font-display", "--font-body"):
        for fam in _stack(css, var):
            if CJK.search(fam) and fam not in CJK_SANS:
                out.append(f"{var} sets Chinese in {fam}, not a sans")
    # the prose's Chinese pairing names a sans for the body, as the Theme CSS does
    pairing = re.search(r"^### Recommended Chinese Pairing\n(.*?)(?=^#)", text, re.M | re.S)
    if pairing:
        for row in pairing.group(1).splitlines():
            if re.match(r"\|\s*\**Body", row) and "Noto Serif SC" in row:
                out.append("the Chinese pairing gives the body Noto Serif SC")
    return out


@pytest.mark.parametrize("slug", SYSTEMS)
def test_professional_register_agrees_with_fonts(slug):
    text = _design(slug)
    if _front_matter(text).get("register") != "professional":
        pytest.skip("not in the professional register")
    problems = professional_font_problems(text)
    assert not problems, f"{slug} is in the professional register but: {problems}"


def test_font_check_flags_a_literary_professional_system():
    """The check itself: Playfair over a serif Chinese body is refused."""
    text = ("---\nregister: professional\n---\n\n## Theme CSS\n\n```css\n:root {\n"
            "    --font-display: 'Playfair Display', 'Noto Serif SC', serif;\n"
            "    --font-body: 'Inter', 'Noto Serif SC', sans-serif;\n}\n```\n")
    problems = professional_font_problems(text)
    assert len(problems) == 3, problems


def test_professional_register_is_not_empty():
    regs = {s: _front_matter(_design(s)).get("register") for s in SYSTEMS}
    assert sum(r == "professional" for r in regs.values()) >= 2, regs
