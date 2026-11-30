#!/usr/bin/env python3
"""cues.py: the one place a storyboard cue point is turned into a time (imported by tts.py, check.py, render.py
and derive.py; nothing else searches the narration for a cue).

A scene may declare its cue points as data:

  "cues": [{"id": "steps", "at": "先配好音", "show": "配音 → 画面", "nth": 1}]

  id    the name the scene page asks for: MV.cue("steps") (letters, digits, - and _, starting with a letter)
  at    words exactly as in the narration (markup and spacing as tts.py reads them; a Latin word matches only
        as a whole word, so "cost" never binds inside "costs")
  show  optional: the text the cue reveals; check.py checks that it stays readable (the key text hold)
  nth   optional: which occurrence (1-based) when `at` occurs more than once; without it a repeated `at` is an
        error, never silently the first one

tts.py resolves every cue ONCE, with its own spoken/original character alignment (the word boundaries it maps
back to the original text), and writes audio/voice/<id>.cues.json = {cue id: start seconds}. Its key (the
narration text and each cue's id, at and nth) is recorded in audio/voice/<id>.tts.json as "cues_key", so a
reader can tell a table written for other cues (load_table). Before any voice exists, a cue's time is estimated
from its position in the narration at the project-contract reading rate (zh 4.5 chars/s, en about 2.6 words/s).

Standard library only: tts.py must reach its own one-line error messages on any Python.
"""
import hashlib
import json
import os
import re

ZH_CHARS_PER_S, EN_WORDS_PER_S = 4.5, 2.6      # project-contract.md: narration estimate before TTS
CUE_ID = re.compile(r"[A-Za-z][A-Za-z0-9_-]{0,47}\Z")
CUE_KEYS = ("id", "at", "show", "nth")
CJK = "⺀-鿿豈-﫿぀-ヿ가-힯"

# Markup that must never be spoken or shown: TTS control tags, inline pinyin, html/xml tags, markdown emphasis.
MARKUP = [
    re.compile(r"<#[0-9.]+#>"),
    re.compile(r"\((?:laughs|chuckle|coughs|clear-throat|groans|breath|pant|inhale|exhale|gasps|sniffs|sighs|"
               r"snorts|burps|lip-smacking|humming|hissing|emm|sneezes)\)"),
    re.compile(r"/\([a-z]+[1-5]\)(?:\([a-z]+[1-5]\))*"),
    re.compile(r"</?[A-Za-z][^<>]*>"),
    re.compile(r"\*\*|__|`"),
]


class CueError(Exception):
    """a cue that cannot be resolved: bad shape, `at` not in the narration, or ambiguous without nth"""


def strip_markup(text):
    """the narration as tts.py speaks and shows it: markup removed, spaces collapsed, no spaces between CJK"""
    t = text or ""
    for rx in MARKUP:
        t = rx.sub("", t)
    t = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", t)   # markdown link -> its text
    t = re.sub(r"\s+", " ", t).strip()
    return re.sub(f"(?<=[{CJK}，。！？；：、]) (?=[{CJK}，。！？；：、])", "", t)   # no spaces between CJK characters


def _is_word_char(c):
    return c.isascii() and (c.isalnum() or c == "_")


def declared(scene):
    """the scene's cue list, or None when the scene declares no cues (then MV.cue keeps its keyword search)"""
    if not isinstance(scene, dict) or "cues" not in scene:
        return None
    return scene["cues"]


def shape_errors(cues):
    """problems with the cue list itself (types, ids, duplicates), as messages without the scene id"""
    if not isinstance(cues, list):
        return ["cues must be a list of {id, at, show?, nth?}"]
    out, seen = [], set()
    for k, c in enumerate(cues, 1):
        if not isinstance(c, dict):
            out.append(f"cue {k} must be an object {{id, at, show?, nth?}}")
            continue
        extra = sorted(set(c) - set(CUE_KEYS))
        if extra:
            out.append(f"cue {k}: unknown key(s) {', '.join(extra)} (known: {', '.join(CUE_KEYS)})")
        cid = c.get("id")
        if not isinstance(cid, str) or not CUE_ID.match(cid):
            out.append(f"cue {k}: id {cid!r} must be a name of letters, digits, - or _ starting with a letter")
        elif cid in seen:
            out.append(f"cue '{cid}' is declared twice")
        else:
            seen.add(cid)
        at = c.get("at")
        if not isinstance(at, str) or not strip_markup(at):
            out.append(f"cue {k}: 'at' must be the words of the narration the cue starts on")
        if "show" in c and not isinstance(c["show"], str):
            out.append(f"cue {k}: 'show' must be text")
        nth = c.get("nth")
        if "nth" in c and (not isinstance(nth, int) or isinstance(nth, bool) or nth < 1):
            out.append(f"cue {k}: 'nth' must be a whole number from 1")
    return out


def occurrences(text, at):
    """start offsets of `at` in the narration text (both as strip_markup leaves them). A Latin letter or digit at
    either end of `at` must not touch another one in the text (whole words, as pronounce.json matches)."""
    at = strip_markup(at)
    if not at:
        return []
    out, i = [], text.find(at)
    while i >= 0:
        j = i + len(at)
        if not (_is_word_char(at[0]) and i > 0 and _is_word_char(text[i - 1])) and \
                not (_is_word_char(at[-1]) and j < len(text) and _is_word_char(text[j])):
            out.append(i)
        i = text.find(at, i + 1)
    return out


def _context(text, pos, n, width=6):
    a, b = max(0, pos - width), min(len(text), pos + n + width)
    return ("…" if a else "") + text[a:pos] + "[" + text[pos:pos + n] + "]" + text[pos + n:b] + ("…" if b < len(text) else "")


def locate(text, cue):
    """offset in the narration text where the cue starts; CueError when `at` is missing or ambiguous"""
    cid, at = cue.get("id"), cue.get("at") or ""
    hits = occurrences(text, at)
    n = len(strip_markup(at))
    if not hits:
        raise CueError(f"cue '{cid}': 'at' \"{at}\" does not occur in the narration (write the words exactly as "
                       f"the narration has them)")
    nth = cue.get("nth")
    if nth is None:
        if len(hits) > 1:
            where = "; ".join(f"#{k} {_context(text, p, n)}" for k, p in enumerate(hits, 1))
            raise CueError(f"cue '{cid}': 'at' \"{at}\" occurs {len(hits)} times in the narration ({where}): "
                           f"give a longer phrase that occurs once, or \"nth\": 1..{len(hits)}")
        return hits[0]
    if nth > len(hits):
        raise CueError(f"cue '{cid}': 'nth' {nth} but 'at' \"{at}\" occurs {len(hits)} time(s) in the narration")
    return hits[nth - 1]


def check_scene(scene):
    """-> ({cue id: offset}, [error message]) for a scene's declared cues against its narration; ({}, []) when
    the scene declares none. Every message names the cue; the caller prefixes the scene id."""
    cues = declared(scene)
    if cues is None:
        return {}, []
    errors = shape_errors(cues)
    if errors:
        return {}, errors
    text = strip_markup(str(scene.get("narration") or ""))
    if cues and not text:
        return {}, ["cues need narration: the scene has no words to cue"]
    offsets = {}
    for c in cues:
        try:
            offsets[c["id"]] = locate(text, c)
        except CueError as e:
            errors.append(str(e))
    return offsets, errors


def time_at(words, pos):
    """seconds at original-text offset `pos`, from tts.py's mapped words [{start, end, ob, oe}] (offsets into the
    same narration text). Inside a word: interpolated by character position (a multi-character token never moves
    the cue to its first character); on a gap (space, punctuation): the next word's start."""
    nxt = None
    for w in words:
        ob, oe = int(w["ob"]), int(w["oe"])
        if ob <= pos < oe:
            st, en = float(w["start"]), float(w["end"])
            return round(st + (en - st) * (pos - ob) / max(1, oe - ob), 3)
        if ob >= pos and (nxt is None or ob < int(nxt["ob"])):
            nxt = w
    if nxt is not None:
        return round(float(nxt["start"]), 3)
    return round(float(words[-1]["end"]), 3) if words else 0.0


def speech_estimate(text, lang):
    """seconds to speak text at the contract reading rate (zh 4.5 chars/s; en about 2.6 words/s)"""
    t = text or ""
    if str(lang or "").lower().startswith(("zh", "ja", "ko")) or re.search(r"[一-鿿]", t):
        n = len(re.findall(r"[^\s\W_]", t)) - len(re.findall(r"[A-Za-z0-9]", t))   # CJK chars
        words = len(re.findall(r"[A-Za-z0-9]+", t))                                 # Latin words inside CJK text
        return n / ZH_CHARS_PER_S + words / EN_WORDS_PER_S
    return len(re.findall(r"[\w'’-]+", t)) / EN_WORDS_PER_S


def estimate_at(text, pos, lang):
    """estimated start of the narration at offset `pos`, before any voice exists"""
    return round(speech_estimate(text[:pos], lang), 3)


def cues_key(scene):
    """what a resolved table depends on: the narration text and each cue's id, at and nth (not show)"""
    cues = declared(scene) or []
    rows = [[c.get("id"), c.get("at"), c.get("nth")] for c in cues if isinstance(c, dict)]
    payload = [strip_markup(str(scene.get("narration") or "")), rows]
    return hashlib.sha256(json.dumps(payload, ensure_ascii=False).encode()).hexdigest()[:16]


def resolve(scene, words):
    """{cue id: start seconds} from tts.py's mapped words; CueError listing every problem"""
    offsets, errors = check_scene(scene)
    if errors:
        raise CueError("; ".join(errors))
    return {cid: time_at(words, pos) for cid, pos in offsets.items()}


def estimate(scene, lang):
    """{cue id: estimated start seconds} before any voice exists; CueError listing every problem"""
    offsets, errors = check_scene(scene)
    if errors:
        raise CueError("; ".join(errors))
    text = strip_markup(str(scene.get("narration") or ""))
    return {cid: estimate_at(text, pos, lang) for cid, pos in offsets.items()}


def table_paths(project, sid):
    vdir = os.path.join(project, "audio", "voice")
    return os.path.join(vdir, f"{sid}.cues.json"), os.path.join(vdir, f"{sid}.tts.json"), \
        os.path.join(vdir, f"{sid}.words.json")


def _read(path):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def load_table(project, scene, lang):
    """The cue table a scene's page gets. -> (table, estimated, problem):
    no cues declared -> (None, False, None); no voice yet (no words.json) -> the estimate, estimated True;
    a voice with a cues.json written by tts.py for exactly these cues -> that table, estimated False;
    a voice whose cues.json is missing or was written for other cues -> (None, False, "... run tts.py").
    A cue that cannot be resolved at all (missing or ambiguous `at`) -> (None, False, its error)."""
    if declared(scene) is None:
        return None, False, None
    sid = str(scene.get("id"))
    cues_p, meta_p, words_p = table_paths(project, sid)
    if not os.path.isfile(words_p):
        try:
            return estimate(scene, lang), True, None
        except CueError as e:
            return None, False, f"{sid}: {e}"
    table, meta = _read(cues_p), _read(meta_p)
    want = cues_key(scene)
    if not isinstance(table, dict) or not isinstance(meta, dict) or meta.get("cues_key") != want:
        return None, False, (f"{sid}: audio/voice/{sid}.cues.json is missing or was written for other cues or "
                             f"narration: run tts.py (it resolves the storyboard cues without re-voicing)")
    ids = [c["id"] for c in declared(scene)]
    if sorted(table) != sorted(ids) or not all(isinstance(table[k], (int, float)) for k in table):
        return None, False, f"{sid}: audio/voice/{sid}.cues.json does not match the declared cues: run tts.py"
    return {k: float(table[k]) for k in ids}, False, None
