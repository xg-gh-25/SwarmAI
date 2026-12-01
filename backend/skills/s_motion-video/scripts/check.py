#!/usr/bin/env python3
"""Pre-render checks for scene pages and the storyboard.

  check.py --project P                 all scenes + film-level storyboard checks -> review/check.json
  check.py --project P --scene S03     one scene (scene-level checks only)       -> review/check-S03.json
  --no-render                          skip the 3 preview stills (static + storyboard only)
  check.py --project P --storyboard    storyboard only, before any scene is written (no scene files needed, and
                                       before tts.py too): field checks + cues + late cue text -> review/check-storyboard.json

(a) static scan of scenes/<id>.html and scenes/shared.css: network/URLs, Math.random, wall clock, timers,
    CSS animation/transition, gsap.to/from (fromTo/set only), infinite repeat, missing runtime or MV.register;
    in a scene that declares storyboard cues, every MV.cue / FL.at name must be one of them;
(b) 3 preview stills per scene (via render.py): page errors, missing files, blocked network, blank frames
    (pixel std < 4), visible author text inside the caption band or outside the safe area (measured with the
    camera at rest: the film layer's push is a whole-frame move, not layout); from the registered timeline itself:
    move length, settle time, and how long each key text block stays readable before the scene ends;
(c) storyboard: schema (schemas/storyboard.schema.json when jsonschema is installed), ids in order, durations,
    sfx limits, title length, narration estimate vs duration and vs target_seconds (warn +10 %, fail +20 %), every
    scene's cues (scripts/cues.py: an `at` missing from the narration or repeated without `nth` fails);
    with --storyboard also every cue with `show` whose text would land too late to stay readable (warning): from
    the times tts.py resolved, or before any voice from the cue's position in the narration at the reading rate,
    reported as estimated, so the narration can be fixed before it is voiced. Each warning says what is possible,
    with numbers (hold_advice): the latest start that holds, the longest show text that holds, revealing it before
    its words, or the narration to add after it; the target length is checked on the film length that includes
    the narration a late cue must get because nothing else holds its text (the length the film has once every cue
    holds), and the length if every late cue is fixed by adding narration is reported. Also half-width punctuation inside CJK text
    (narration, titles, cue show text) and a Pollinate title (work.json) that differs from the storyboard's.
Exit codes: 0 no failure (warnings allowed), 1 at least one failure, 2 usage/env error.
"""
import argparse
import json
import math
import os
import re
import sys
import unicodedata

HERE = os.path.dirname(os.path.abspath(__file__))
sys.dont_write_bytecode = True     # do not leave __pycache__ in the skill
sys.path.insert(0, HERE)
import cues as CUES  # noqa: E402  (the one cue resolver, shared with tts.py)
import render as R  # noqa: E402

SKILL_DIR = os.path.dirname(HERE)
BLANK_STD = 4.0
ZH_CHARS_PER_S, EN_WORDS_PER_S = CUES.ZH_CHARS_PER_S, CUES.EN_WORDS_PER_S
VOICE_PAD, MIN_SCENE = 0.4, 2.0
SFX_PER_SCENE, SFX_PER_FILM = 2, 8
TITLE_CJK, TITLE_WORDS = 10, 5
# Key text hold (project-contract.md, "key text hold"): the one place these numbers live in the scripts.
# A key text block stays readable at least CJK chars / 4.5 + other chars / 15 + 1.5 s before the scene ends,
# and no key text block lands in the last 1.2 s of a scene. Before scenes exist (--storyboard), a cue's `show` text is
# taken to land 0.5 s after its cue starts (0.1 s lead, an entrance of about 0.6 s).
HOLD_CJK_PER_S = ZH_CHARS_PER_S        # the narration speed
HOLD_OTHER_PER_S = 15.0
HOLD_BASE_S = 1.5
LAST_LAND_S = 1.2
CUE_LAND_S = 0.5
NO_KEY_TEXT_S = 0.4                    # the first 0.4 s of a scene carries no key text (director.md section 5)
ENTRANCE_S = 0.6                       # the entrance FL.at assumes by default
# Half-width punctuation next to a CJK character, and the full-width form it should be (director.md section 12)
FULL_WIDTH = {",": "，", ".": "。", "?": "？", "!": "！", ":": "：", ";": "；"}

# ---------------------------------------------------------------- (a) static scan

RULES = [  # (rule id, regex, message) — applied to comment-stripped text, reported as file:line
    ("external-url", re.compile(r"\b(?:https?|wss?|ftp|file):|(?:src|href)\s*=\s*[\"']//|url\(\s*[\"']?//", re.I),
     "no external URLs: put fonts/images in assets/ and load /project/assets/..."),
    ("network-api", re.compile(r"\bfetch\s*\(|XMLHttpRequest|\bWebSocket\b|\bEventSource\b|sendBeacon|RTCPeerConnection|importScripts|\bimport\s*\("),
     "no network or dynamic import in scenes"),
    ("navigation", re.compile(r"window\s*\.\s*open\b|\blocation\s*\.\s*(?:href|assign|replace|reload)\b|document\s*\.\s*location\b|<\s*iframe\b", re.I),
     "no navigation or iframes"),
    ("math-random", re.compile(r"Math\s*\.\s*random"), "Math.random is not seekable: use const r = MV.rand('seed'); r()"),
    ("wall-clock", re.compile(r"Date\s*\.\s*now|new\s+Date\b|\bDate\s*\(\s*\)|performance\s*\.\s*now"),
     "no wall clock: the picture may depend only on the timeline time"),
    ("timer", re.compile(r"\bset(?:Timeout|Interval)\s*\(|requestAnimationFrame|requestIdleCallback"),
     "no timers or rAF: add every tween to the timeline before MV.register(tl)"),
    ("css-animation", re.compile(r"@keyframes|\banimation(?:-name)?\s*:", re.I), "no CSS animations: use timeline fromTo"),
    ("css-transition", re.compile(r"\btransition\s*:", re.I), "no CSS transitions: they are not seekable"),
    ("gsap-to-from", re.compile(r"\b(?!Array\b|Object\b|Buffer\b|Set\b|Map\b|\w*Array\b)[A-Za-z_$][\w$]*\s*\.\s*(?:to|from|staggerTo|staggerFrom|staggerFromTo)\s*\("),
     "use tl.fromTo (both states) or tl.set at an absolute time; .to/.from fight the initial state under seek"),
    ("infinite-repeat", re.compile(r"\brepeat\s*:\s*-\s*1\b"), "finite repeats only: repeat: Math.max(0, Math.floor(secs / period) - 1)"),
    ("audio-element", re.compile(r"<\s*audio\b", re.I), "no sound in the picture: audio is mixed by mix.py"),
    ("play-call", re.compile(r"\btl\s*\.\s*(?:play|resume|restart)\s*\(|\bgsap\s*\.\s*ticker\b"), "the renderer seeks the paused timeline; never play it"),
]
WARN_RULES = [
    ("relative-position", re.compile(r",\s*[\"'](?:[+-]=[\d.]+|<[\d.+=-]*|>[\d.+=-]*)[\"']\s*\)"),
     "position tweens at absolute seconds (MV.cue(...) or a number), not relative strings"),
    ("layout-tween", re.compile(r"fromTo\s*\([^;]*\{[^}]*\b(?:left|top|width|height|margin\w*)\s*:"),
     "tween x/y/scale/opacity, not left/top/width/height/margin"),
]
ALLOW_URL = re.compile(r"https?://www\.w3\.org/")


def strip_comments(text):
    """blank out <!-- -->, /* */ and // comments (keeps line numbers); '//' after ':' (URLs) is kept"""
    def blank(m):
        return re.sub(r"[^\n]", " ", m.group(0))
    text = re.sub(r"<!--.*?-->", blank, text, flags=re.S)
    text = re.sub(r"/\*.*?\*/", blank, text, flags=re.S)
    return re.sub(r"(?<![:\\\"'])//[^\n]*", blank, text)


def scan_file(path, rel, is_scene):
    out = []
    try:
        raw = open(path, encoding="utf-8", errors="replace").read()
    except OSError as e:
        return [{"level": "fail", "file": rel, "line": 0, "rule": "unreadable", "msg": str(e)}]
    text = strip_comments(raw)
    for i, line in enumerate(text.splitlines(), 1):
        for level, rules in (("fail", RULES), ("warn", WARN_RULES)):
            for rid, rx, msg in rules:
                if not rx.search(line):
                    continue
                if rid == "external-url" and ALLOW_URL.search(line) and not re.search(r"(?:https?|wss?|ftp|file):(?!//www\.w3\.org/)", line):
                    continue
                out.append({"level": level, "file": rel, "line": i, "rule": rid, "msg": msg, "text": line.strip()[:140]})
    if is_scene:
        for m in re.finditer(r"<\s*video\b[^>]*>", text, re.I):
            if "muted" not in m.group(0):
                out.append({"level": "fail", "file": rel, "line": text[:m.start()].count("\n") + 1, "rule": "video-not-muted",
                            "msg": "<video> must be muted (audio is mixed separately)", "text": m.group(0)[:140]})
        for need, rid in (("/skill/runtime/gsap.min.js", "missing-gsap"), ("/skill/runtime/scene-runtime.js", "missing-runtime")):
            if need not in text:
                out.append({"level": "fail", "file": rel, "line": 0, "rule": rid, "msg": f'load <script src="{need}"> in <head>'})
        if not re.search(r"\bMV\s*\.\s*register\s*\(", text):
            out.append({"level": "fail", "file": rel, "line": 0, "rule": "missing-register",
                        "msg": "call MV.register(tl) after every tween is added"})
        if text.find("gsap.min.js") > text.find("scene-runtime.js") >= 0:
            out.append({"level": "fail", "file": rel, "line": 0, "rule": "script-order", "msg": "load gsap.min.js before scene-runtime.js"})
    return out


# ---------------------------------------------------------------- (c) storyboard

def is_cjk_lang(lang):
    return str(lang or "").lower().startswith(("zh", "ja", "ko"))


speech_estimate = CUES.speech_estimate


def rate_label(text, lang):
    """the reading rate an estimate used, for the message"""
    if is_cjk_lang(lang) or re.search(r"[一-鿿]", text or ""):
        return f"{ZH_CHARS_PER_S:g} chars/s"
    return f"{EN_WORDS_PER_S:g} words/s"


def title_ok(title):
    t = str(title or "").strip()
    if re.search(r"[぀-ヿ一-鿿가-힯]", t):
        return len(re.sub(r"\s", "", t)) <= TITLE_CJK
    return len(t.split()) <= TITLE_WORDS


def halfwidth_marks(text):
    """[(mark, full-width form)] for every half-width , . ? ! : ; whose nearest non-space neighbour on either side is
    a CJK character (inside Chinese text); between Latin letters or digits (3.5, 10:30, "Hello, world") it stays"""
    t, out, i = str(text or ""), [], 0
    while i < len(t):
        ch = t[i]
        if ch not in FULL_WIDTH:
            i += 1
            continue
        j = i
        while j < len(t) and t[j] == ch:          # a run ("..." or "??") is one mark
            j += 1
        prev = next((c for c in reversed(t[:i]) if not c.isspace()), "")
        nxt = next((c for c in t[j:] if not c.isspace()), "")
        if CJK_CHAR.match(prev or " ") or CJK_CHAR.match(nxt or " "):
            out.append((t[i:j], "……" if ch == "." and j - i > 1 else FULL_WIDTH[ch] * (j - i)))
        i = j
    return out


def punctuation_checks(sid, s, add):
    """warn on half-width punctuation inside CJK text: the narration (the captions show it), the title, each cue's
    show text"""
    fields = [("narration", CUES.strip_markup(str(s.get("narration") or ""))), ("title", s.get("title"))]
    fields += [(f"cue '{c.get('id')}' show text", c.get("show")) for c in (CUES.declared(s) or []) if isinstance(c, dict)]
    for name, text in fields:
        if not isinstance(text, str):
            continue
        for mark, full in halfwidth_marks(text):
            add("warn", sid, f"{name} '{short(text, 30)}': half-width '{mark}' inside Chinese text: write '{full}' "
                             "(director.md section 12)")


def listed_title(project):
    """the title the project is listed under in Pollinate (its work.json, written by Pollinate's work.py), or None"""
    try:
        meta = json.load(open(os.path.join(project, "work.json"), encoding="utf-8"))
    except (OSError, ValueError):
        return None
    t = meta.get("title") if isinstance(meta, dict) else None
    return t.strip() if isinstance(t, str) and t.strip() else None


def storyboard_checks(project, sb, only, need_scenes=True, hold_extra=None):
    """need_scenes=False (--storyboard): the scene pages are not written yet, so a missing one is not a failure.
    hold_extra: cue_hold_checks' {"forced", "forecast"}: the forced narration (nothing else holds a late cue's text)
    is counted into the film length the target is checked on; the forecast (every late cue fixed by adding narration)
    is only reported."""
    forced = (hold_extra or {}).get("forced") or {}
    forecast = (hold_extra or {}).get("forecast") or {}
    items = []

    def add(level, where, msg):
        items.append({"level": level, "where": where, "msg": msg})

    schema_p = os.path.join(SKILL_DIR, "schemas", "storyboard.schema.json")
    if os.path.isfile(schema_p):
        try:
            import jsonschema
            schema = json.load(open(schema_p, encoding="utf-8"))
            for e in sorted(jsonschema.Draft202012Validator(schema).iter_errors(sb), key=lambda e: list(e.absolute_path)):
                path = list(e.absolute_path)
                where = "storyboard" + "".join(f"[{p}]" if isinstance(p, int) else f".{p}" for p in path)
                if only is not None:
                    if len(path) < 2 or path[0] != "scenes" or path[1] != only:
                        continue
                add("fail", where, f"schema: {e.message[:200]}")
        except ImportError:
            add("warn", "storyboard", "jsonschema not installed; schema validation skipped (field checks below still run)")
    else:
        for k in ("title", "lang", "width", "height", "fps", "style", "captions", "scenes"):
            if k not in sb and only is None:
                add("fail", "storyboard", f"missing field '{k}'")

    scenes = sb.get("scenes") if isinstance(sb.get("scenes"), list) else []
    lang = sb.get("lang")
    total_est, total_speech, total_sfx, n_estimated = 0.0, 0.0, 0, 0
    if only is None and isinstance(sb.get("title"), str):
        for mark, full in halfwidth_marks(sb["title"]):
            add("warn", "storyboard", f"title '{short(sb['title'], 30)}': half-width '{mark}' inside Chinese text: "
                                      f"write '{full}' (director.md section 12)")
        listed = listed_title(project)
        if listed and listed != sb["title"].strip():
            add("warn", "storyboard", f"title '{sb['title'].strip()}' is not the title the film is listed under in "
                                      f"Pollinate ('{listed}', work.json, set from brief.md when it was registered): "
                                      "give the storyboard the same title")
    for i, s in enumerate(scenes):
        if not isinstance(s, dict):
            continue
        sid = s.get("id", f"#{i + 1}")
        want_id = f"S{i + 1:02d}"
        here = only is None or i == only
        sfx = s.get("sfx") or []
        total_sfx += len(sfx) if isinstance(sfx, list) else 0
        speech = speech_estimate(CUES.strip_markup(str(s.get("narration") or "")), lang)   # as tts.py speaks it
        total_speech += speech
        d = s.get("duration")
        if isinstance(d, (int, float)):
            total_est += float(d)
        else:
            total_est += max(speech + VOICE_PAD, MIN_SCENE)
            n_estimated += 1
        if not here:
            continue
        punctuation_checks(sid, s, add)
        if sid != want_id:
            add("fail", sid, f"scene {i + 1} must have id {want_id} (ids are S01, S02, ... in play order)")
        for k in ("title", "narration", "visual", "shot_type"):
            if k not in s:
                add("fail", sid, f"missing field '{k}'")
        if not isinstance(d, (int, float)):
            if need_scenes or not s.get("narration"):
                add("fail", sid, "duration is not set: run tts.py (or set it by hand for a scene without narration)")
            else:   # --storyboard before voicing: the narration estimate stands in until tts.py measures the voice
                add("info", sid, f"duration not set yet: estimated {max(speech + VOICE_PAD, MIN_SCENE):.1f}s from the "
                                 f"narration ({rate_label(s.get('narration'), lang)}) until tts.py measures the voice")
        else:
            if d < MIN_SCENE:
                add("fail", sid, f"duration {d}s is below the {MIN_SCENE}s minimum")
            if s.get("narration") and speech + VOICE_PAD > d * 1.2:
                add("warn", sid, f"narration estimate {speech:.1f}s + {VOICE_PAD}s does not fit duration {d}s; re-run tts.py")
        if not title_ok(s.get("title")):
            add("fail", sid, f"title too long: '{s.get('title')}' (at most {TITLE_CJK} chars / {TITLE_WORDS} words)")
        if isinstance(sfx, list):
            if len(sfx) > SFX_PER_SCENE:
                add("fail", sid, f"{len(sfx)} sfx; at most {SFX_PER_SCENE} per scene")
            for x in sfx:
                at = x.get("at") if isinstance(x, dict) else None
                if not isinstance(at, (int, float)) or at < 0 or (isinstance(d, (int, float)) and at >= d):
                    add("fail", sid, f"sfx {x!r}: 'at' must be seconds inside the scene")
        tr = s.get("transition", "cut")
        if tr not in ("cut", "fade"):
            add("fail", sid, f"transition '{tr}' must be cut or fade")
        if tr == "fade" and i == len(scenes) - 1:
            add("warn", sid, "fade on the last scene has nothing to fade into (treated as cut)")
        if need_scenes and not os.path.isfile(os.path.join(project, "scenes", f"{sid}.html")):
            add("fail", sid, f"scenes/{sid}.html does not exist")
        for e in CUES.check_scene(s)[1]:
            add("fail", sid, e)
        nar = s.get("narration") or ""
        if nar and isinstance(d, (int, float)):
            vdir = os.path.join(project, "audio", "voice")
            if not os.path.isfile(os.path.join(vdir, f"{sid}.words.json")):
                add("warn", sid, f"no audio/voice/{sid}.words.json: MV.cue uses a text estimate until tts.py runs")
    if only is None:
        if total_sfx > SFX_PER_FILM:
            add("fail", "storyboard", f"{total_sfx} sfx in the film; at most {SFX_PER_FILM}")
        tgt = sb.get("target_seconds")
        extra, maybe = sum(forced.values()), sum(forecast.values())
        if isinstance(tgt, (int, float)) and tgt > 0:
            est = (f" (estimated: {n_estimated} scene(s) not voiced yet, from the narration at the reading rate)"
                   if n_estimated else "")
            if extra > 0:
                est += (f" (with {extra:.1f}s of narration that {len(forced)} scene(s) must get after a late cue: nothing "
                        "else holds its text, see the cue warnings)")
            if maybe > extra + 1e-6:
                add("info", "storyboard", f"if every late cue is fixed by adding narration, the film is about "
                                          f"{total_est + maybe:.1f}s ({(total_est + maybe) / tgt - 1:+.0%} on target_seconds "
                                          f"{tgt}s); naming cues earlier, revealing text before its words or shortening "
                                          "it adds nothing")
            for name, val in (("film length", total_est + extra), ("narration estimate", total_speech + extra)):
                over = val / tgt - 1
                note = est if name == "film length" else ""
                if over > 0.2 and name == "film length":
                    add("fail", "storyboard", f"{name} {val:.1f}s{note} is {over:.0%} over target_seconds {tgt}s (limit +20 %): cut words, don't speed up")
                elif over > 0.1:
                    add("warn", "storyboard", f"{name} {val:.1f}s{note} is {over:.0%} over target_seconds {tgt}s (warn at +10 %)")
                elif name == "film length":
                    add("info", "storyboard", f"film length {val:.1f}s{note} vs target_seconds {tgt}s ({over:+.0%})")
    return items


# ---------------------------------------------------------------- key text hold (scene time and storyboard time)

CJK_CHAR = re.compile(r"[\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uac00-\ud7af\uf900-\ufaff\uff66-\uff9f]")


def text_counts(text):
    """(CJK characters, other characters) a reader has to read; spaces and punctuation do not count"""
    cjk = other = 0
    for ch in str(text or ""):
        if CJK_CHAR.match(ch):
            cjk += 1
        elif not ch.isspace() and not unicodedata.category(ch).startswith("P"):
            other += 1
    return cjk, other


def required_hold(text):
    """seconds a text block must stay readable before the scene ends: CJK / 4.5 + other / 15 + 1.5"""
    cjk, other = text_counts(text)
    return cjk / HOLD_CJK_PER_S + other / HOLD_OTHER_PER_S + HOLD_BASE_S, cjk, other


def short(text, n=24):
    t = re.sub(r"\s+", " ", str(text or "")).strip()
    return t if len(t) <= n else t[:n - 1] + "…"


def hold_formula(cjk, other):
    return f"{cjk} CJK / {HOLD_CJK_PER_S:g} + {other} other / {HOLD_OTHER_PER_S:g} + {HOLD_BASE_S:g} s"


def rate_of(text, lang):
    """(units per second, unit name) of the narration estimate: zh characters or en words"""
    if is_cjk_lang(lang) or re.search(r"[一-鿿]", text or ""):
        return ZH_CHARS_PER_S, "characters"
    return EN_WORDS_PER_S, "words"


def units(n, unit):
    """'1 character', '3 characters'"""
    return f"{n} {unit[:-1] if n == 1 and unit.endswith('s') else unit}"


def longest_show(cjk, other, avail):
    """the longest show text that holds in `avail` seconds after it lands: (n, kind) keeping the other kind's
    count, or None when nothing fits"""
    if cjk:
        n = math.floor((avail - HOLD_BASE_S - other / HOLD_OTHER_PER_S) * HOLD_CJK_PER_S + 1e-9)
        return (n, "CJK characters") if n >= 1 else None
    n = math.floor((avail - HOLD_BASE_S - cjk / HOLD_CJK_PER_S) * HOLD_OTHER_PER_S + 1e-9)
    return (n, "characters") if n >= 1 else None


def hold_advice(*, start, land, duration, need, cjk, other, first=0.0, cue_id=None, show=None, rate=None,
                speech=None, film=None):
    """What is possible for a key text block that lands at `land` (its cue starting at `start`, the first spoken word at
    `first`) and needs `need` s before the scene ends at `duration`, with the numbers: (sentence, narration to add).
    rate = (units per second, unit) of the narration; speech = the narration's seconds now (the scene is
    max(speech + VOICE_PAD, MIN_SCENE)); film = (film length, target) to say what the added narration makes it.
    The narration to add is a whole number of units after the cue, which moves the scene end and nothing before it.
    -> (sentence, seconds the scene grows by with that narration, True when adding it is the only fix: the cue
    cannot be named earlier, revealed before its words, or given a shorter text that holds)."""
    out, free = [], False
    lead = None if start is None else land - start
    latest = None if start is None else duration - need - lead
    if start is None:                                      # scene time: the page decides when it lands
        latest_land = duration - need
        if latest_land >= NO_KEY_TEXT_S - 1e-6:
            out.append(f"reveal it by {latest_land:.2f}s (FL.at(<cue>, <move>, \"<its text>\") clamps it) or name its "
                       "words earlier in the narration")
        else:
            out.append(f"no reveal time in this scene holds it (even at {NO_KEY_TEXT_S:g}s it would hold "
                       f"{duration - NO_KEY_TEXT_S:.2f}s)")
    elif latest >= first + 0.005:
        far = f", about {units(math.ceil((start - latest) * rate[0] - 1e-9), rate[1])} earlier" if rate else ""
        out.append(f"name it earlier: its words must start by {latest:.2f}s (now {start:.2f}s{far})")
        free = True
    else:
        where = "it already starts on the first word" if start <= first + 0.05 else \
            f"even on the first word ({first:.2f}s) it would hold {duration - first - lead:.2f}s"
        out.append(f"naming it earlier cannot help ({where})")
        latest_land = duration - need
        if latest_land >= NO_KEY_TEXT_S - 1e-6 and cue_id and show is not None:
            out.append(f"reveal it before its words: FL.at(\"{cue_id}\", {ENTRANCE_S:g}, \"{short(show)}\") in the "
                       f"page lands it by {latest_land:.2f}s")
            free = True
    fit = longest_show(cjk, other, duration - land)
    if fit:
        out.append(f"shorten the text to at most {units(*fit)} (now {cjk if cjk else other})")
        free = True
    add_units, add_s = 0, max(0.0, land + need - duration)
    if rate and speech is not None:
        add_units = math.ceil(max(0.0, land + need - VOICE_PAD - speech) * rate[0] - 1e-9)
        add_s = round(max(speech + add_units / rate[0] + VOICE_PAD, MIN_SCENE) - duration, 3)
        grow = f"the scene grows to {duration + add_s:.2f}s"
        if film:
            grow += f", the film to about {film[0] + add_s:.1f}s" + (f" (target {film[1]:g}s)" if film[1] else "")
        if not free:
            grow += " (counted in the film length below: nothing else holds this text)"
        out.append(f"{'or ' if out else ''}add about {units(add_units, rate[1])} of narration after it "
                   f"({add_units / rate[0]:.1f}s): {grow}")
    else:
        out.append(f"or add about {add_s:.1f}s of narration after it (re-voice with tts.py, then film.py)")
    return "; ".join(out), add_s, not free


def text_hold_checks(sid, tweens, duration, add):
    """Each key text block the timeline reveals (runtime: __mvTweens()[i].reveals, measured by seeking the timeline:
    when the block's last revealing tween lands, and its visible text at the scene end) must stay readable for
    required_hold(text) before the scene ends, and must not land in the last LAST_LAND_S seconds. Captions, text
    that ends dimmed or hidden, and text on screen from frame 0 without a reveal are not reported by the runtime.
    A block revealed piece by piece (words or items in their own elements) is judged per piece: the viewer reads
    each piece as it lands, so the last piece is the one that must still hold."""
    if not duration:
        return
    for tw in tweens:
        for rv in tw.get("reveals") or []:
            text, at = rv.get("text") or "", rv.get("at")
            if not isinstance(at, (int, float)):
                continue
            need, cjk, other = required_hold(text)
            if not cjk + other:
                continue
            hold = duration - at
            late = at > duration - LAST_LAND_S + 1e-6
            if hold + 1e-6 >= need and not late:
                continue
            msg = (f"key text '{short(text)}' ({rv.get('el', '?')}) is readable from {at:.2f}s and holds {hold:.2f}s "
                   f"to the scene end ({duration:.2f}s); it needs {need:.2f}s ({hold_formula(cjk, other)})")
            if late:
                msg += f" and lands in the last {LAST_LAND_S:g} s"
            advice, _, _ = hold_advice(start=None, land=at, duration=duration, need=need, cjk=cjk, other=other)
            add("fail", sid, msg + ": " + advice)


CUE_CALL = re.compile(r"""\b(MV\s*\.\s*cue|FL\s*\.\s*at)\s*\(\s*(["'])((?:(?!\2)[^\\\n])*)\2""")


def cue_name_checks(sid, scene, text, rel):
    """In a scene that declares storyboard cues, MV.cue / FL.at take a declared cue id; any other literal name
    (a keyword such as MV.cue("先")) fails here, before the page throws the same error in the stills."""
    cues = CUES.declared(scene)
    if not isinstance(cues, list):
        return []
    ids = [c.get("id") for c in cues if isinstance(c, dict)]
    out = []
    for i, line in enumerate(strip_comments(text).splitlines(), 1):
        for m in CUE_CALL.finditer(line):
            if m.group(3) not in ids:
                call = re.sub(r"\s+", "", m.group(1))
                out.append({"level": "fail", "file": rel, "line": i, "rule": "undeclared-cue",
                            "msg": f"{sid} declares storyboard cues, so {call} takes a cue id: '{m.group(3)}' is not one "
                                   f"(declared: {', '.join(map(str, ids)) or 'none'}); use the id, or declare the cue "
                                   "in the storyboard and re-run tts.py", "text": line.strip()[:140]})
    return out


def cue_hold_checks(project, sb, only):
    """Storyboard time (before scenes exist): warn for each declared cue with `show` whose text, landing CUE_LAND_S
    after the cue starts, would not hold required_hold(show) before the scene ends. The cue's start is the one tts.py
    resolved (audio/voice/<id>.cues.json); before any voice it is estimated from the cue's position in the narration
    at the reading rate (scripts/cues.py), and so is the scene length when tts.py has not set it: those warnings say
    they are estimated, so the narration can be fixed before it is voiced. Each warning says what is possible
    (hold_advice). Returns (items, counts, {"forced": {scene id: seconds}, "forecast": {scene id: seconds}}): the
    narration a scene must get because nothing else holds a late cue's text, and the narration it gets if every late
    cue is fixed by adding narration."""
    items = []
    n = {"checked": 0, "late": 0, "estimated": 0, "no_show": 0, "unresolved": 0}
    forced, forecast = {}, {}
    lang = sb.get("lang")
    scenes = [s for s in (sb.get("scenes") if isinstance(sb.get("scenes"), list) else []) if isinstance(s, dict)]
    film_now = sum(float(s["duration"]) if isinstance(s.get("duration"), (int, float)) else
                   max(speech_estimate(CUES.strip_markup(str(s.get("narration") or "")), lang) + VOICE_PAD, MIN_SCENE)
                   for s in scenes)
    tgt = sb.get("target_seconds") if isinstance(sb.get("target_seconds"), (int, float)) else None
    for i, s in enumerate(sb.get("scenes") if isinstance(sb.get("scenes"), list) else []):
        if not isinstance(s, dict) or (only is not None and i != only):
            continue
        cues = CUES.declared(s)
        if not isinstance(cues, list) or not cues:
            continue
        sid, d = s.get("id", f"#{i + 1}"), s.get("duration")
        if CUES.check_scene(s)[1]:          # reported by storyboard_checks as a failure
            n["unresolved"] += len(cues)
            continue
        table, estimated, problem = CUES.load_table(project, s, lang)
        if problem:
            items.append({"level": "warn", "where": sid, "msg": problem})
            n["unresolved"] += len(cues)
            continue
        narration = CUES.strip_markup(str(s.get("narration") or ""))
        d_est = not isinstance(d, (int, float))
        if d_est:
            if not estimated:
                n["unresolved"] += len(cues)
                continue
            d = round(max(speech_estimate(narration, lang) + VOICE_PAD, MIN_SCENE), 2)
        speech, first = (speech_estimate(narration, lang), 0.0) if estimated else voiced(project, sid, d)
        for c in cues:
            show = c.get("show")
            if not show or not sum(text_counts(show)):
                n["no_show"] += 1
                continue
            st = table[c["id"]]
            n["checked"] += 1
            n["estimated"] += estimated
            need, cjk, other = required_hold(show)
            land = st + CUE_LAND_S
            hold = d - land
            late = land > d - LAST_LAND_S + 1e-6
            if hold + 1e-6 >= need and not late:
                continue
            n["late"] += 1
            how = (f" (estimated: no voice yet, {rate_label(narration, lang)} from the start of the narration)"
                   if estimated else " (resolved by tts.py)")
            msg = (f"cue '{c['id']}' for '{short(show)}' starts at {st:.2f}s{how}, so its text lands about "
                   f"{land:.2f}s and holds {hold:.2f}s to the scene end ({d:.2f}s{', estimated' if d_est else ''}); "
                   f"it needs {need:.2f}s ({hold_formula(cjk, other)})")
            if late:
                msg += f" and would land in the last {LAST_LAND_S:g} s"
            advice, add_s, must_add = hold_advice(start=st, land=land, duration=d, need=need, cjk=cjk, other=other,
                                              first=first, cue_id=c["id"], show=show, rate=rate_of(narration, lang),
                                              speech=speech, film=(film_now, tgt))
            forecast[sid] = max(forecast.get(sid, 0.0), add_s)
            if must_add:
                forced[sid] = max(forced.get(sid, 0.0), add_s)
            msg += ": " + advice + ("" if estimated else " (then re-run tts.py)")
            items.append({"level": "warn", "where": sid, "msg": msg, "estimated": bool(estimated)})
    if n["checked"] or n["no_show"] or n["unresolved"]:
        items.append({"level": "info", "where": "storyboard",
                      "msg": f"cues: {n['checked']} checked ({n['estimated']} estimated before voicing), {n['late']} late; "
                             f"{n['no_show']} without show text, {n['unresolved']} not resolved"})
    return items, n, {"forced": {k: v for k, v in forced.items() if v > 0},
                      "forecast": {k: v for k, v in forecast.items() if v > 0}}


def voiced(project, sid, duration):
    """(seconds of voice, start of its first word) of a voiced scene, from tts.py's files (tts.json's measured
    voice_seconds and words.json); without them the scene length minus the padding, and 0"""
    vdir = os.path.join(project, "audio", "voice")
    speech, first = max(0.0, duration - VOICE_PAD), 0.0
    try:
        meta = json.load(open(os.path.join(vdir, f"{sid}.tts.json"), encoding="utf-8"))
        if isinstance(meta.get("voice_seconds"), (int, float)):
            speech = float(meta["voice_seconds"])
    except (OSError, ValueError, AttributeError):
        pass
    try:
        words = json.load(open(os.path.join(vdir, f"{sid}.words.json"), encoding="utf-8"))
        if words and isinstance(words[0].get("start"), (int, float)):
            first = float(words[0]["start"])
    except (OSError, ValueError, AttributeError, IndexError):
        pass
    return speech, first


# ---------------------------------------------------------------- (b) stills

def pixel_std(path):
    from PIL import Image, ImageStat
    im = Image.open(path).convert("L").resize((160, 90))
    return float(ImageStat.Stat(im).stddev[0])


def faded_in_scenes(sb):
    """Scenes whose first 0.4 s is covered by the previous scene's crossfade (its transition is "fade")."""
    sc = sb.get("scenes", [])
    return {sc[i]["id"] for i in range(1, len(sc)) if sc[i - 1].get("transition") == "fade"}


MIN_MOVE_S = 0.25   # project-contract: every move lasts at least 0.25 s
SETTLE_S = 0.3      # project-contract: the last motion settles 0.3 s before the scene end


def tween_checks(sid, tweens, duration, fps, add):
    """Move length and settle time read from the registered timeline itself (exact; a pixel diff cannot see the
    long eased tail of a power4.out move). duration 0 = gsap.set, allowed. A tween that starts at 0 and spans the
    whole scene is the shot-long camera push and may run to the end."""
    frame = 1.0 / fps
    for tw in tweens:
        st, d, name = tw["start"], tw["duration"], tw["target"]
        if 0 < d < MIN_MOVE_S - 1e-6:
            add("fail", sid, f"tween on {name} at {st:.2f}s lasts {d:.2f}s: every move lasts at least {MIN_MOVE_S} s")
        whole = st <= frame and d >= duration - 2 * frame
        if duration and not whole and d > 0 and st + d > duration - SETTLE_S + frame:
            add("warn", sid, f"tween on {name} ends at {st + d:.2f}s, after MV.end() = {duration - SETTLE_S:.2f}s: "
                             f"clamp its start with Math.min(MV.cue(..), MV.end() - {d:g})")


def still_checks(project, previews, faded_in=frozenset(), durations=None, fps=30):
    """faded_in: scene ids whose frame 0 is hidden under the incoming crossfade, so an empty frame 0 is by design.
    durations: {scene id: seconds} for the tween settle check."""
    items = []
    durations = durations or {}

    def add(level, sid, msg):
        items.append({"level": level, "where": sid, "msg": msg})

    for sid, r in previews.items():
        tween_checks(sid, r.get("tweens", []), durations.get(sid) or 0, fps, add)
        text_hold_checks(sid, r.get("tweens", []), durations.get(sid) or 0, add)
        for e in r["errors"]:
            add("fail", sid, e)
        for m in r["missing"]:
            if not m.endswith(R.OPTIONAL_FILES):
                add("fail", sid, f"missing file: {m}")
        for b in r["blocked"]:
            add("fail", sid, f"blocked network request: {b}")
        for c in r["console"]:
            add("fail" if c.startswith("error") else "warn", sid, f"console {c}")
        for st in r["stills"]:
            std = pixel_std(st["path"])
            st["std"] = round(std, 2)
            rel = os.path.relpath(st["path"], project)
            if std < BLANK_STD and not (st["tag"] == "a" and sid in faded_in):
                add("warn" if st["tag"] == "a" else "fail", sid,
                    f"{rel} (t={st['t']}s) is almost a flat colour (std {std:.1f} < {BLANK_STD}): blank or black frame")
            for x in st.get("band", []):
                add("fail", sid, f"{rel} (t={st['t']}s): text '{x['text']}' reaches into the caption band "
                                 f"(bottom {x['bottom']}px > caption top {st.get('captionTop')}px)")
            if st["tag"] != "a":
                for x in st.get("outside", []):
                    add("warn", sid, f"{rel} (t={st['t']}s): text '{x['text']}' is outside the 5 % safe area "
                                     f"({x['left']},{x['top']})-({x['right']},{x['bottom']}), measured with the camera at rest")
    return items


def main(argv=None):
    ap = argparse.ArgumentParser(description="Static, still-frame and storyboard checks before rendering.")
    ap.add_argument("--project", required=True)
    ap.add_argument("--scene", help="check one scene, e.g. S03")
    ap.add_argument("--no-render", action="store_true", help="skip the preview stills")
    ap.add_argument("--storyboard", action="store_true",
                    help="storyboard only (before scenes are written, before tts.py too): field checks, cues and late cue "
                         "text, no scene files")
    ap.add_argument("--jobs", type=int, default=3)
    a = ap.parse_args(argv)
    proj = os.path.abspath(a.project)
    if not os.path.isdir(proj):
        print(f"error: project directory not found: {proj}", file=sys.stderr)
        return 2
    sbp = os.path.join(proj, "storyboard.json")
    if not os.path.isfile(sbp):
        print(f"error: no storyboard.json in {proj}", file=sys.stderr)
        return 2
    report = {"project": proj, "scene": a.scene, "static": [], "storyboard": [], "stills": [], "previews": {}}
    try:
        sb = json.load(open(sbp, encoding="utf-8"))
    except json.JSONDecodeError as e:
        report["storyboard"].append({"level": "fail", "where": "storyboard", "msg": f"invalid JSON: {e}"})
        sb = None
    only = None
    if sb is not None:
        ids = [s.get("id") for s in sb.get("scenes", []) if isinstance(s, dict)]
        if a.scene:
            if a.scene not in ids:
                print(f"error: scene {a.scene} is not in storyboard.json (have: {', '.join(map(str, ids))})", file=sys.stderr)
                return 2
            only = ids.index(a.scene)
        cue_items, extra = [], {}
        if a.storyboard:
            cue_items, report["cues"], extra = cue_hold_checks(proj, sb, only)
        report["storyboard"] = storyboard_checks(proj, sb, only, need_scenes=not a.storyboard, hold_extra=extra)
        report["storyboard"] += cue_items
        targets = [] if a.storyboard else [a.scene] if a.scene else [i for i in ids if i]
        # (a) static
        for sid in targets:
            p = os.path.join(proj, "scenes", f"{sid}.html")
            if os.path.isfile(p):
                report["static"] += scan_file(p, f"scenes/{sid}.html", True)
                scene = next((x for x in sb.get("scenes", []) if isinstance(x, dict) and x.get("id") == sid), {})
                report["static"] += cue_name_checks(sid, scene, open(p, encoding="utf-8", errors="replace").read(),
                                                    f"scenes/{sid}.html")
        shared = os.path.join(proj, "scenes", "shared.css")
        if os.path.isfile(shared) and not a.storyboard:
            report["static"] += scan_file(shared, "scenes/shared.css", False)
        # (b) stills
        renderable = [sid for sid in targets if os.path.isfile(os.path.join(proj, "scenes", f"{sid}.html"))]
        if not a.no_render and renderable:
            try:
                previews = R.preview_scenes(proj, renderable, a.jobs, probe=True, log=lambda m: None)
                report["stills"] = still_checks(proj, previews, faded_in_scenes(sb or {}),
                                               {x.get("id"): x.get("duration") for x in (sb or {}).get("scenes", [])},
                                               (sb or {}).get("fps", 30))
                report["previews"] = {sid: [{k: st.get(k) for k in ("tag", "frame", "t", "std", "band", "outside")}
                                            | {"path": os.path.relpath(st["path"], proj)} for st in r["stills"]]
                                      for sid, r in previews.items()}
            except R.UsageError as e:
                report["stills"].append({"level": "fail", "where": "render", "msg": str(e)})
    all_items = [("static", x) for x in report["static"]] + [("storyboard", x) for x in report["storyboard"]] + \
                [("stills", x) for x in report["stills"]]
    fails = [x for _, x in all_items if x["level"] == "fail"]
    warns = [x for _, x in all_items if x["level"] == "warn"]
    report["ok"] = not fails
    report["fails"], report["warnings"] = len(fails), len(warns)
    os.makedirs(os.path.join(proj, "review"), exist_ok=True)
    name = "check-storyboard" if a.storyboard else "check"
    out = os.path.join(proj, "review", f"{name}-{a.scene}.json" if a.scene else f"{name}.json")
    json.dump(report, open(out, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    for kind, x in all_items:
        loc = f"{x['file']}:{x['line']}" if "file" in x else x["where"]
        extra = f"  [{x['rule']}] {x.get('text', '')}" if "rule" in x else ""
        print(f"{x['level'].upper():4} {kind:10} {loc}: {x['msg']}{extra}")
    print(f"{'OK' if not fails else 'FAILED'}: {len(fails)} failure(s), {len(warns)} warning(s); wrote {os.path.relpath(out, proj)}")
    return 0 if not fails else 1


if __name__ == "__main__":
    sys.exit(main())
