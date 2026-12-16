#!/usr/bin/env python3
"""WS1b: recommend html-deck design systems for the chat style-gallery.

Ranks the 34 systems against a DISCOVER profile (audience / outcome / context /
tone) using each system's structured preview-card metadata (Mood / Tone /
Formality / Density / Scheme / Best-for / Avoid-for — all 34 cards carry every
field) and the `register` its design.md front matter declares (professional,
editorial, expressive or playful). The register is the request's dominant axis: when the tone, given or derived from the
audience and outcome (derive_tone), maps to one (professional, serious, quiet, technical ->
professional; elegant -> editorial; bold, dramatic -> expressive; playful, creative ->
playful), every system of that register ranks above every other system (rank()), and the
score orders each part. A professional request (a clean, professional register) also puts
every sans system (display and body faces both sans in its Theme CSS) before every serif one
after its register's systems: a literary serif is the editorial register's voice, so the next
picks it shows are clean sans systems, nearest register first. With no tone at all, a register
leaned from the context or the audience only adds to the score. Deterministic ordering so
`--offset` paginates a stable "next batch" without repeats or gaps.

Usage:
  recommend_systems.py --audience leadership --outcome alignment \\
      --context meeting --tone serious --top 3 [--offset 0] [--lang zh] [--json]

--lang zh (a Chinese brief) points at the Chinese thumbnails (<slug>.zh.png, drawn by
render_style_thumbnails.py --lang zh), which carry a line of Chinese in the system's own
Chinese family.

Output (JSON): ranked list of {slug, score, register, formality, scheme, tagline,
thumbnail, thumbnail_url, thumbnail_missing, why}. `thumbnail` is the
workspace-relative PNG path, `thumbnail_url` the absolute URL the chat gallery inlines,
or null when that PNG does not exist yet (a fresh workspace) or was drawn from inputs
that have changed since (render_style_thumbnails.thumb_sig); then
`thumbnail_missing` is true and the output's `make_thumbnails` is the command that
draws the missing ones (render_style_thumbnails.py --only).
"""
import re, glob, os, json, argparse
from pathlib import Path

import render_style_thumbnails as thumbs

CARDS = Path(__file__).resolve().parent.parent.parent / "s_frontend-design" / "data" / "slide_bold_previews"
SYSTEMS = Path(__file__).resolve().parent.parent / "templates" / "html-deck" / "systems"
THUMB_REL = "Knowledge/assets/deck-styles"   # workspace-relative (served by /api/workspace/file/raw)
# Chat markdown needs an ABSOLUTE url (ContentBlockRenderer passes no basePath, so a
# relative ![](Knowledge/...) won't resolve; resolveImageSrc passes http(s):// through).
DAEMON_PORT = os.environ.get("SWARM_BACKEND_PORT", "18321")   # set by the daemon for its children
THUMB_URL_PREFIX = f"http://localhost:{DAEMON_PORT}/api/workspace/file/raw?path="

# ── Audience/outcome/context/tone → desired style traits ─────────────────────
# Each maps to (formality_pref, mood_keywords, scheme_pref-or-None). Scores are
# additive; nothing is hard-excluded (a low match just ranks lower).
AUDIENCE_PREF = {
    "leadership":           (["high", "medium-high"], ["professional", "considered", "authoritative", "editorial", "corporate", "consulting"], None),
    "customer":             (["medium-high", "medium"], ["professional", "bold", "confident", "editorial", "clean"], None),
    "team":                 (["medium", "medium-low"], ["clear", "functional", "friendly", "direct"], None),
    "developer_community":  (["medium", "medium-low", "low"], ["technical", "bold", "playful", "retro", "geeky", "energetic"], None),
    "social_followers":     (["low", "medium-low"], ["playful", "bold", "loud", "energetic", "expressive", "dramatic", "fun"], None),
}
OUTCOME_PREF = {
    "awareness":     ["bold", "loud", "dramatic", "poster", "expressive"],
    "alignment":     ["considered", "professional", "clear", "editorial"],
    "action":        ["bold", "confident", "direct", "punchy"],
    "data_decision": ["clean", "functional", "precise", "editorial", "quiet"],
    # "literary" is the editorial register's word: it reaches a request through the elegant
    # tone, never through an outcome or a context, so a professional request never reads it
    "education":     ["clear", "considered", "patient", "scholarly"],
}
CONTEXT_PREF = {
    "meeting":      (["high", "medium-high"], ["professional", "considered", "clean"]),
    "email":        (["medium", "medium-high"], ["clear", "editorial"]),
    "social_media": (["low", "medium-low"], ["bold", "playful", "loud", "expressive"]),
    "search_learn": (["medium"], ["clear", "scholarly"]),
    "commute":      (["low", "medium"], ["bold", "punchy"]),
    "analysis":     (["high", "medium-high"], ["clean", "precise", "functional", "quiet"]),
}
TONE_KEYWORDS = {  # free-text tone → mood keywords (user may say anything)
    "serious": ["considered", "professional", "scholarly", "quiet"],
    "professional": ["professional", "considered", "editorial", "corporate"],
    "playful": ["playful", "fun", "childlike", "cheerful", "expressive"],
    "bold": ["bold", "loud", "dramatic", "punchy", "poster"],
    "elegant": ["literary", "editorial", "refined", "considered", "scholarly"],
    "technical": ["technical", "functional", "precise", "retro", "geeky"],
    "warm": ["warm", "friendly", "tactile", "hand-crafted", "cheerful"],
    "dramatic": ["dramatic", "loud", "bold", "expressive", "poster"],
    "quiet": ["quiet", "considered", "scholarly", "patient", "calm"],
    "creative": ["playful", "expressive", "creative", "bold", "hand-crafted"],
}

# Defect 2: the DISCOVER flow (INSTRUCTIONS Q1-Q5) yields message/audience/outcome/
# context/scope but NOT tone. --tone is optional; when absent we DERIVE an implicit
# tone from (audience, outcome) so the recommender still gets its strongest signal.
# Explicit --tone always overrides.
_DERIVED_TONE = {
    # (audience, outcome) → tone. outcome=None = audience-only fallback.
    ("leadership", None):          "professional",
    ("leadership", "alignment"):   "serious",
    ("leadership", "data_decision"): "quiet",
    ("customer", None):            "professional",
    ("customer", "action"):        "bold",
    ("team", None):                "warm",
    ("developer_community", None): "technical",
    ("social_followers", None):    "playful",
    ("social_followers", "awareness"): "bold",
}
_OUTCOME_TONE = {  # last-resort when audience unknown
    "awareness": "bold", "alignment": "professional", "action": "bold",
    "data_decision": "quiet", "education": "elegant",
}

# The register a request asks for. The tone says it most directly; without a register
# from the tone, the context (and then the audience) leans it at half weight.
REGISTERS = ("professional", "editorial", "expressive", "playful")
TONE_REGISTER = {
    "professional": "professional", "serious": "professional", "quiet": "professional",
    "technical": "professional", "elegant": "editorial", "bold": "expressive",
    "dramatic": "expressive", "playful": "playful", "creative": "playful",
}  # warm: no register (warm professional and warm playful systems both fit)
CONTEXT_REGISTER = {"meeting": "professional", "analysis": "professional",
                    "social_media": "expressive"}
AUDIENCE_REGISTER = {"leadership": "professional", "social_followers": "playful"}
REGISTER_WEIGHT = 6.0
# AFFINITY[wanted][system's register]: share of REGISTER_WEIGHT added (negative: removed)
AFFINITY = {
    "professional": {"professional": 1.0, "editorial": 0.0, "expressive": -0.4, "playful": -0.7},
    "editorial":    {"editorial": 1.0, "professional": 0.2, "expressive": 0.0, "playful": -0.5},
    "expressive":   {"expressive": 1.0, "playful": 0.35, "editorial": 0.15, "professional": -0.2},
    "playful":      {"playful": 1.0, "expressive": 0.35, "editorial": -0.2, "professional": -0.5},
}


def request_register(audience, context, tone):
    """(register, weight) the request asks for: from the tone at full weight, else from
    the context or audience at half weight; (None, 0) when nothing says one."""
    if tone and tone.lower() in TONE_REGISTER:
        return TONE_REGISTER[tone.lower()], 1.0
    if context in CONTEXT_REGISTER:
        return CONTEXT_REGISTER[context], 0.5
    if audience in AUDIENCE_REGISTER:
        return AUDIENCE_REGISTER[audience], 0.5
    return None, 0.0


def _stack(css, var):
    m = re.search(rf"{re.escape(var)}\s*:\s*([^;]+);", re.sub(r"/\*.*?\*/", "", css, flags=re.S))
    return [f.strip().strip("'\"") for f in m.group(1).split(",")] if m else []


def system_faces(slug):
    """'sans' when the Theme CSS's display and body stacks both fall back to a sans (or a
    monospace) generic, 'serif' when either falls back to serif; None without a Theme CSS."""
    try:
        css = thumbs.theme_css(slug)
    except (OSError, thumbs.ThemeError):
        return None
    stacks = [_stack(css, "--font-display"), _stack(css, "--font-body")]
    if not all(stacks):
        return None
    return "serif" if any(s[-1] == "serif" for s in stacks) else "sans"


def system_register(slug):
    """The register a system's design.md front matter declares, or None."""
    path = SYSTEMS / slug / "design.md"
    try:
        with open(path, encoding="utf-8") as fh:
            head = fh.read(4096)
    except OSError:
        return None
    m = re.search(r"^register:\s*([a-z]+)\s*$", head, re.M)
    return m.group(1) if m and m.group(1) in REGISTERS else None


def derive_tone(audience, outcome):
    """Implicit tone from audience+outcome when the user didn't state one."""
    if audience:
        if (audience, outcome) in _DERIVED_TONE:
            return _DERIVED_TONE[(audience, outcome)]
        if (audience, None) in _DERIVED_TONE:
            return _DERIVED_TONE[(audience, None)]
    if outcome in _OUTCOME_TONE:
        return _OUTCOME_TONE[outcome]
    return None  # no signal → tone simply doesn't contribute (still ranks on the rest)


def load_cards():
    cards = []
    for cf in sorted(glob.glob(str(CARDS / "*.md"))):
        txt = open(cf).read()
        def field(name):
            m = re.search(rf'- {re.escape(name)}:\s*(.+)', txt)
            return m.group(1).strip() if m else ""
        slug = Path(cf).stem
        cards.append({
            "slug": slug,
            "mood": [x.strip().lower() for x in field("Mood").split(",") if x.strip()],
            "tone": [x.strip().lower() for x in field("Tone").split(",") if x.strip()],
            "formality": field("Formality").lower(),
            "density": field("Density").lower(),
            "scheme": field("Scheme").lower(),
            "tagline": field("Tagline"),
            "best_for": field("Best for").lower(),
            "avoid_for": field("Avoid for").lower(),
            "register": system_register(slug),
            "faces": system_faces(slug),
        })
    return cards


def score(card, audience, outcome, context, tone):
    """Additive trait match. Higher = better fit. Deterministic."""
    s = 0.0
    reasons = []
    card_moods = set(card["mood"]) | set(card["tone"])

    def kw_hits(keywords, weight, label):
        nonlocal s
        hits = [k for k in keywords if any(k in cm for cm in card_moods) or k in card["best_for"]]
        if hits:
            s += weight * len(hits)
            reasons.append(f"{label}: {', '.join(sorted(set(hits))[:3])}")

    if audience and audience in AUDIENCE_PREF:
        forms, moods, _ = AUDIENCE_PREF[audience]
        if card["formality"] in forms:
            s += 2.0; reasons.append(f"formality {card['formality']} fits {audience}")
        kw_hits(moods, 1.5, f"audience {audience}")
    if outcome and outcome in OUTCOME_PREF:
        kw_hits(OUTCOME_PREF[outcome], 1.2, f"outcome {outcome}")
    if context and context in CONTEXT_PREF:
        forms, moods = CONTEXT_PREF[context]
        if card["formality"] in forms:
            s += 1.0
        kw_hits(moods, 1.0, f"context {context}")
    if tone:
        tone_kws = TONE_KEYWORDS.get(tone.lower(), [tone.lower()])
        kw_hits(tone_kws, 2.0, f"tone {tone}")
        # penalize explicit avoid-for match
        if any(k in card["avoid_for"] for k in tone_kws):
            s -= 1.5; reasons.append("(down: avoid-for match)")
    wanted, weight = request_register(audience, context, tone)
    if wanted and card.get("register"):
        delta = REGISTER_WEIGHT * weight * AFFINITY[wanted][card["register"]]
        if delta:
            s += delta
            reasons.insert(0, f"register {card['register']} {'fits' if delta > 0 else 'is far from'} {wanted}")
        elif card["register"] != wanted:
            reasons.insert(0, f"register {card['register']}, not {wanted}")

    return round(s, 3), reasons[:3]


def rank(cards, audience, outcome, context, tone):
    """[(score, card, why)] best first. When the tone (main passes the given tone or the one
    derive_tone guessed) maps to a register, the systems of that register come first, each
    part ordered by score; otherwise by score alone. A professional request then puts the
    sans systems before the serif ones, nearest register first (AFFINITY), so its next picks
    are clean sans systems. Ties go by slug, so the order is stable for --offset."""
    wanted, weight = request_register(audience, context, tone)
    first = wanted if weight >= 1.0 else None
    clean = first == "professional"
    ranked = []
    for c in cards:
        sc, why = score(c, audience, outcome, context, tone)
        ranked.append((sc, c, why))

    def key(x):
        sc, c, _why = x
        if first and c.get("register") == first:
            return (0, 0, 0.0, -sc, c["slug"])
        if clean:
            near = AFFINITY["professional"].get(c.get("register"), -1.0)
            return (1, 1 if c.get("faces") == "serif" else 0, -near, -sc, c["slug"])
        return (1, 0, 0.0, -sc, c["slug"])

    ranked.sort(key=key)
    return ranked


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--audience"); ap.add_argument("--outcome")
    ap.add_argument("--context");  ap.add_argument("--tone")
    ap.add_argument("--top", type=int, default=3)
    ap.add_argument("--offset", type=int, default=0)
    ap.add_argument("--lang", choices=thumbs.LANGS, default="en",
                    help="zh: point at the Chinese thumbnails (a Chinese brief)")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()

    # Defect 2: DISCOVER doesn't yield tone → derive it from audience+outcome when
    # the user didn't pass --tone (explicit --tone always wins).
    effective_tone = a.tone or derive_tone(a.audience, a.outcome)

    ranked = rank(load_cards(), a.audience, a.outcome, a.context, effective_tone)

    page = ranked[a.offset:a.offset + a.top]
    out, missing = [], []
    drawn = thumbs.recorded_sigs()
    for sc, c, why in page:
        # missing: no PNG, or one drawn from inputs that have changed since (a stale picture
        # would show the person a look the deck will not have)
        png = thumbs.png_name(c["slug"], a.lang)
        exists = ((thumbs.OUT / png).is_file()
                  and drawn.get(thumbs.sig_key(c["slug"], a.lang)) == thumbs.thumb_sig(c["slug"], lang=a.lang))
        if not exists:
            missing.append(c["slug"])
        out.append({
            "slug": c["slug"], "score": sc, "register": c["register"],
            "formality": c["formality"], "scheme": c["scheme"],
            "tagline": c["tagline"],
            "faces": c["faces"],
            "thumbnail": f"{THUMB_REL}/{png}",
            # use THIS in chat markdown; null until the PNG exists (see make_thumbnails)
            "thumbnail_url": f"{THUMB_URL_PREFIX}{THUMB_REL}/{png}" if exists else None,
            "thumbnail_missing": not exists,
            "why": why,
        })
    result = {
        "profile": {"audience": a.audience, "outcome": a.outcome,
                    "context": a.context, "tone": a.tone, "lang": a.lang,
                    "effective_tone": effective_tone,
                    "tone_derived": a.tone is None and effective_tone is not None},
        "total": len(ranked), "offset": a.offset, "returned": len(out),
        "has_more": a.offset + a.top < len(ranked),
        "recommendations": out,
        "make_thumbnails": ('"$SWARM_BACKEND_BIN" py "$SKILL_DIR/scripts/render_style_thumbnails.py" --only '
                            + ",".join(missing) + (f" --lang {a.lang}" if a.lang != "en" else ""))
                           if missing else None,
    }
    if a.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print(f"Top {len(out)} of {len(ranked)} (offset {a.offset}):")
        for r in out:
            print(f"  [{r['score']:5}] {r['slug']:20} {str(r['register']):12} — {r['tagline'][:60]}")
            for w in r["why"]:
                print(f"           · {w}")
        if result["make_thumbnails"]:
            print(f"thumbnails missing; make them with: {result['make_thumbnails']}")


if __name__ == "__main__":
    main()
