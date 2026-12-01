#!/usr/bin/env python3
"""speech.py: how long narration takes to speak before it is voiced, for the voice that will speak it.

A voice's speaking time is not a flat characters-per-second rate: a comma or an enumeration mark is a pause, a
sentence break a longer one, digits are read out as words (1200 = 一千二百, four syllables), an acronym is spelled
letter by letter, and every clip has a fixed start and end. So a narration's seconds are estimated as

    const + syl x syllables + letters x spelled letters + minor x minor pauses + major x sentence breaks

with the five numbers measured for each voice by scripts/calibrate.py: it voices data/rate-corpus.json through
tts.py's own synthesis and tail trim (the length tts.py measures), fits the numbers by least squares, and keeps them
with the samples, how and when they were measured, and the estimate's measured error in data/voice-rates.json.
A voice nobody measured is estimated with its language's measured default voice, and its error grows by the
measured spread between that language's voices (the message says so). A voice rate other than +0% scales every
term but the clip's fixed part. Before any voice a cue's start is estimated the same way from the narration before
it (lead = the measured start of the first word).

Reading speed is another thing: how long on-screen text must stay readable (the key text hold, check.py) keeps its
own fixed rate and never takes a voice's.

Standard library only: tts.py and check.py import it on any Python.
"""
import functools
import hashlib
import json
import math
import os
import re

HERE = os.path.dirname(os.path.abspath(__file__))
SKILL_DIR = os.path.dirname(HERE)
RATES = os.path.join(SKILL_DIR, "data", "voice-rates.json")
CORPUS = os.path.join(SKILL_DIR, "data", "rate-corpus.json")
TERMS = ("syl", "letters", "minor", "major")
UNMEASURED_LANG_ERROR = 0.15        # a language with no measured voice: estimated with a related language's voice

CJK = "぀-ヿ㐀-䶿一-鿿가-힯豈-﫿"
MINOR = "，、：；,;:—"
MAJOR = "。？！.?!…"
NUMBER = r"\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?"      # 1,200 is one number; "2026, it" is a number and a comma
TOKEN = re.compile(rf"[{CJK}]|{NUMBER}|[A-Za-z][A-Za-z'’]*|[{MINOR}]|[{MAJOR}]+|%|\S")


class RatesError(Exception):
    """data/voice-rates.json or data/rate-corpus.json is missing or malformed"""


# ---------------------------------------------------------------- how a narration is read out

def _zh_group(g, leading):
    """syllables of 0 < g < 10000 read in Chinese (1234 = 一千二百三十四 = 7); leading: the number's first group,
    where 10-19 drops its 一 (十四)"""
    digits = [g // 1000, g // 100 % 10, g // 10 % 10, g % 10]
    n, started, zero = 0, False, False
    for k, d in enumerate(digits):
        if d:
            n += (1 if zero else 0) + 1 + (1 if k < 3 else 0)     # 零, the digit, its unit (千 百 十)
            started, zero = True, False
        elif started:
            zero = True
    if leading and 10 <= g < 20:
        n -= 1
    return n


def zh_int_syllables(n):
    if n == 0:
        return 1
    groups = []
    while n:
        groups.append(n % 10000)
        n //= 10000
    out = 0
    for i, g in enumerate(groups):
        if g:
            out += _zh_group(g, i == len(groups) - 1) + (1 if i else 0)    # + 万 / 亿
    return out


EN_SMALL = [2, 1, 1, 1, 1, 1, 1, 2, 1, 1, 1, 3, 1, 2, 2, 2, 2, 3, 2, 2]     # zero, one, ... nineteen


def en_int_syllables(n):
    if n < 20:
        return EN_SMALL[n]
    if n < 100:
        return 2 + (EN_SMALL[n % 10] if n % 10 else 0)
    if n < 1000:
        return EN_SMALL[n // 100] + 2 + (en_int_syllables(n % 100) if n % 100 else 0)
    for div in (10 ** 9, 10 ** 6, 1000):
        if n >= div:
            return en_int_syllables(n // div) + 2 + (en_int_syllables(n % div) if n % div else 0)
    return 1


def number_syllables(token, cjk, after=""):
    """syllables of a number as a voice reads it: 2026 年 digit by digit, 3.5 = 三点五, 1,200 = 一千二百"""
    t = token.replace(",", "")
    whole, _, frac = t.partition(".")
    if cjk and len(whole) == 4 and not frac and after.startswith("年"):
        return 4
    if not cjk and re.fullmatch(r"(19|20)\d\d", t):
        return en_int_syllables(int(t[:2])) + (en_int_syllables(int(t[2:])) if int(t[2:]) else 2)
    count = zh_int_syllables if cjk else en_int_syllables
    n = count(int(whole or 0))
    return n + (1 + len(frac) if frac else 0)


def word_syllables(word):
    w = word.lower().strip("'’")
    groups = re.findall(r"[aeiouy]+", w)
    n = len(groups) - (1 if w.endswith("e") and len(groups) > 1 and not w.endswith(("le", "ee")) else 0)
    return max(1, n)


def lang_key(lang):
    return (str(lang or "").lower().split("-")[0]) or "zh"


def is_cjk(lang, text=""):
    return lang_key(lang) in ("zh", "ja", "ko") or bool(re.search(r"[一-鿿]", text or ""))


def features(text, lang, trailing=False):
    """{syl, letters, minor, major} of a narration as a voice reads it. Punctuation after the last spoken token is a
    pause only with trailing=True (the narration before a cue: the voice pauses there before the cue's words)."""
    t = str(text or "")
    cjk = is_cjk(lang, t)
    toks = [(m.group(0), m.end()) for m in TOKEN.finditer(t)]
    spoken = [i for i, (x, _) in enumerate(toks) if not (x[0] in MINOR or x[0] in MAJOR)]
    last = spoken[-1] if spoken else -1
    f = dict.fromkeys(TERMS, 0)
    for i, (x, end) in enumerate(toks):
        if re.fullmatch(f"[{CJK}]", x):
            f["syl"] += 1
        elif re.fullmatch(NUMBER, x):
            f["syl"] += number_syllables(x, cjk, t[end:].lstrip())
        elif x == "%":
            f["syl"] += 3 if cjk else 2              # 百分之 / percent
        elif re.fullmatch(r"[A-Za-z][A-Za-z'’]*", x):
            if x.isupper() and len(x) <= 5:
                f["letters"] += len(x)               # spelled: API, GPU, RAG
            else:
                f["syl"] += word_syllables(x)
        elif x[0] in MINOR and (i < last or trailing):
            f["minor"] += 1
        elif x[0] in MAJOR and (i < last or trailing):
            f["major"] += 1
    return f


def latin_words(text):
    return len(re.findall(rf"[A-Za-z][A-Za-z'’]*|{NUMBER}", str(text or "")))


# ---------------------------------------------------------------- the measured models

def corpus():
    try:
        c = json.load(open(CORPUS, encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise RatesError(f"{os.path.relpath(CORPUS, SKILL_DIR)} cannot be read: {e}")
    return {k: v for k, v in c.items() if not k.startswith("_")}


def corpus_hash(lines):
    """which corpus a voice was measured on ("sha256:" + 16 hex digits of the language's lines)"""
    return "sha256:" + hashlib.sha256(json.dumps(lines, ensure_ascii=False).encode()).hexdigest()[:16]


def scene_texts(lang):
    """the corpus's scene-sized samples: consecutive lines grouped 2, 3, 2, 3, ... (what calibrate.py voices besides
    the lines, so the sentence breaks inside a scene are measured)"""
    lines = corpus()[lang_key(lang)]
    joiner = "" if is_cjk(lang) else " "
    out, i, k = [], 0, 0
    while i < len(lines):
        n = 2 + k % 2
        out.append(joiner.join(lines[i:i + n]))
        i, k = i + n, k + 1
    return out


@functools.lru_cache(maxsize=1)
def rates():
    try:
        data = json.load(open(RATES, encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise RatesError(f"{os.path.relpath(RATES, SKILL_DIR)} cannot be read: {e}")
    where = os.path.relpath(RATES, SKILL_DIR)
    voices = data.get("voices") if isinstance(data, dict) else None
    if not isinstance(voices, dict) or not isinstance(data.get("defaults"), dict):
        raise RatesError(f"{where} must hold \"defaults\" and \"voices\"")
    for name, v in voices.items():
        m = v.get("model") if isinstance(v, dict) else None
        if not isinstance(m, dict) or any(not isinstance(m.get(k), (int, float)) for k in TERMS + ("const",)):
            raise RatesError(f"{where}: voice {name} has no complete model")
        err = v.get("error")
        if not isinstance(err, dict) or not isinstance(err.get("film"), (int, float)) or "lang" not in v:
            raise RatesError(f"{where}: voice {name} has no lang or no measured error (error.film)")
    for lang, name in data["defaults"].items():
        if name not in voices:
            raise RatesError(f"{where}: the default {lang} voice {name} is not one of its measured voices")
    for family in ("zh", "en"):
        if family not in data["defaults"]:
            raise RatesError(f"{where}: no default {family} voice")
    return data


def rate_factor(rate):
    """a voice rate '+10%' speaks 1/1.1 as long (every term but the clip's fixed part)"""
    m = re.fullmatch(r"([+-]\d{1,3})%", str(rate or "+0%"))
    return 100.0 / max(20.0, 100.0 + int(m.group(1))) if m else 1.0


def predict(model, f):
    return model["const"] + sum(model[k] * f[k] for k in TERMS)


class Model:
    """the speaking-time model a narration is estimated with. voice: the voice the film will use; source: the
    measured voice whose numbers are used (the voice itself, or its language's default when it was not measured);
    error: the measured relative error of a film-length estimate (widened for a voice or language not measured)."""

    def __init__(self, voice, lang, source, entry, error, note, rate="+0%", measured=None):
        self.voice, self.lang, self.source, self.entry = voice, lang, source, entry
        self.coef = dict(entry["model"])
        self.lead = float(entry.get("lead") or 0.0)
        self.error, self.note, self.factor = error, note, rate_factor(rate)
        self.measured = source == voice if measured is None else measured
        self.cjk = is_cjk(lang)

    def seconds(self, text):
        """seconds of voice for this narration, as tts.py measures it (tail trimmed); 0 for no narration"""
        f = features(text, self.lang)
        if not any(f.values()):
            return 0.0
        return round(self.coef["const"] + self.factor * sum(self.coef[k] * f[k] for k in TERMS), 3)

    def at(self, text, pos):
        """estimated start of the narration at offset pos (a cue's words)"""
        f = features(str(text or "")[:pos], self.lang, trailing=True)
        return round(self.lead + self.factor * sum(self.coef[k] * f[k] for k in TERMS), 3)

    def trailing_pause(self, text):
        """seconds the narration's final punctuation becomes once more narration follows it (a sentence end before
        new words is a pause)"""
        f, g = features(text, self.lang), features(text, self.lang, trailing=True)
        return round(self.factor * sum(self.coef[k] * (g[k] - f[k]) for k in ("minor", "major")), 3)

    def units_per_s(self):
        """(narration units per second, unit name) for advice ('add about 9 characters'): CJK characters, or words"""
        per_syl = self.factor * self.coef["syl"]
        if self.cjk:
            return 1.0 / per_syl, "characters"
        return 1.0 / (per_syl * syllables_per_word()), "words"

    def label(self):
        """how the estimate was made, for a message"""
        e = self.entry
        how = f"{self.source}'s rate measured {e.get('measured_on', '?')}, film estimate error ±{self.error * 100:.1f} %"
        if self.measured:
            return how
        who = f"{self.voice} not measured" if self.voice else "no voice chosen yet (tts.py picks one)"
        return f"{who}: {how} ({self.note})"


@functools.lru_cache(maxsize=1)
def syllables_per_word():
    """syllables per word of the English corpus lines (words to add, from a syllable rate)"""
    lines = corpus().get("en") or []
    words = sum(latin_words(t) for t in lines)
    syl = sum(features(t, "en")["syl"] + features(t, "en")["letters"] for t in lines)
    return syl / words if words else 1.4


@functools.lru_cache(maxsize=None)
def spread(lang):
    """the largest relative difference, over the corpus scenes, between a measured voice of this language and its
    default voice: how far an unmeasured voice may be from the default"""
    data = rates()
    key = lang_key(lang)
    default = data["defaults"].get(key)
    voices = {n: v for n, v in data["voices"].items() if lang_key(v.get("lang")) == key and v.get("rate", "+0%") == "+0%"}
    if default not in voices:
        return UNMEASURED_LANG_ERROR
    texts = scene_texts(key)
    base = sum(predict(voices[default]["model"], features(t, key)) for t in texts)
    return max((abs(sum(predict(v["model"], features(t, key)) for t in texts) / base - 1) for v in voices.values()),
               default=0.0)


def model(voice, lang, rate="+0%"):
    """the Model for a film voiced by `voice` in `lang`"""
    data = rates()
    voices, key = data["voices"], lang_key(lang)
    name = str(voice or "")
    exact = voices.get(name)
    if exact and exact.get("rate", "+0%") == "+0%" and lang_key(exact.get("lang")) == key:
        return Model(name, lang, name, exact, float(exact["error"]["film"]), "", rate)
    default = data["defaults"].get(key)
    if default in voices:
        e = voices[default]
        return Model(name, lang, default, e, float(e["error"]["film"]) + spread(key),
                     f"its error adds the measured spread between {key} voices", rate, measured=False)
    family = "zh" if is_cjk(lang) else "en"
    e = voices[data["defaults"][family]]
    return Model(name, lang, data["defaults"][family], e, float(e["error"]["film"]) + UNMEASURED_LANG_ERROR,
                 f"no {key} voice measured: estimated with a {family} voice", rate, measured=False)


def model_of(storyboard):
    """the Model for a storyboard: its voice.name, voice.rate and lang"""
    sb = storyboard if isinstance(storyboard, dict) else {}
    v = sb.get("voice") if isinstance(sb.get("voice"), dict) else {}
    return model(v.get("name"), sb.get("lang") or "zh-CN", v.get("rate") or "+0%")


# ---------------------------------------------------------------- fitting (calibrate.py and the tests)

def solve(rows, ys):
    """least squares by the normal equations (Gauss-Jordan with pivoting); rows: [[features..., 1]]"""
    n = len(rows[0])
    m = [[sum(r[i] * r[j] for r in rows) for j in range(n)] + [sum(r[i] * y for r, y in zip(rows, ys))]
         for i in range(n)]
    for c in range(n):
        p = max(range(c, n), key=lambda r: abs(m[r][c]))
        m[c], m[p] = m[p], m[c]
        if abs(m[c][c]) < 1e-12:
            raise RatesError("the samples cannot separate the model's terms (add samples with that feature)")
        for r in range(n):
            if r != c:
                q = m[r][c] / m[c][c]
                m[r] = [a - q * b for a, b in zip(m[r], m[c])]
    return [m[i][n] / m[i][i] for i in range(n)]


def fit(texts, seconds, lang):
    """{syl, letters, minor, major, const} fitted to measured seconds"""
    rows = [[features(t, lang)[k] for k in TERMS] + [1.0] for t in texts]
    c = solve(rows, list(seconds))
    return {k: round(v, 4) for k, v in zip(TERMS + ("const",), c)}


def held_out_errors(texts, seconds, lang, scene_index):
    """relative errors (measured / estimate - 1) of each scene sample with the model fitted on all other samples"""
    out = []
    for i in scene_index:
        m = fit(texts[:i] + texts[i + 1:], seconds[:i] + seconds[i + 1:], lang)
        est = predict(m, features(texts[i], lang))
        out.append((i, seconds[i] / est - 1, est))
    return out


def film_error(scene_seconds, scene_estimates, pad=0.4, minimum=2.0, size=4):
    """the 95th percentile of |voiced film / estimated film - 1| over every film of `size` scenes drawn from the
    held-out scenes (a scene lasts max(voice + pad, minimum)), rounded up to 0.5 %"""
    import itertools
    errs = []
    for combo in itertools.combinations(range(len(scene_seconds)), size):
        real = sum(max(scene_seconds[i] + pad, minimum) for i in combo)
        est = sum(max(scene_estimates[i] + pad, minimum) for i in combo)
        errs.append(abs(real / est - 1))
    errs.sort()
    p95 = errs[min(len(errs) - 1, int(math.ceil(0.95 * len(errs))) - 1)] if errs else 0.05
    return math.ceil(p95 * 200 - 1e-9) / 200
