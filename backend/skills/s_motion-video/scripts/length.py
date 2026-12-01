#!/usr/bin/env python3
"""length.py: the one computation of a film's length and its verdict against target_seconds (tts.py and check.py
both print what it says, so voicing and checking never disagree on how long the film is).

The film's length is what render.py joins and mix.py mixes: the sum of every scene's frame-rounded duration
(scene i starts at sum(round(duration_k * fps)) / fps). A scene's duration is tts.py's, measured voice + 0.4 s pad,
at least 2.0 s, rounded up to a whole frame, or hand-set (a scene without narration: a hold, an end card). A fade
overlaps the next scene and changes nothing. Before tts.py has set a duration, the scene is estimated the same way
from the narration with the measured rate of the film's voice (scripts/speech.py), and the film's length carries
that estimate's measured error as a range.

The target band is target_seconds +/- 10 %. The verdict: fail above +20 % (cut words, never speed up); a warning
when the film (or, before voicing, any length in its range) is outside the band; otherwise inside the band.
Standard library only.
"""
import math

VOICE_PAD, MIN_SCENE = 0.4, 2.0          # project-contract.md: padding after the voice, the minimum scene
BAND, FAIL_OVER = 0.10, 0.20             # the target band (+/-) and the failure line (over)


def scene_duration(voice_seconds, fps):
    """the duration tts.py writes: max(voice + 0.4, 2.0) rounded up to a whole frame (3 decimals)"""
    raw = max(float(voice_seconds) + VOICE_PAD, MIN_SCENE)
    return round(math.ceil(raw * fps - 1e-6) / fps, 3)


def frames(seconds, fps):
    """frames of a scene in the joined film (render.py, mix.py, film.py)"""
    return max(1, int(round(float(seconds) * fps)))


def scene_seconds(scene, fps, model, narration=None):
    """(seconds, how): the scene's duration ("set"); before tts.py, its estimate from the narration ("estimated");
    a scene with no narration and no duration counts the minimum scene until its length is set by hand ("missing").
    model: a speech.Model, or a function returning one (called only when a scene is estimated)."""
    d = scene.get("duration") if isinstance(scene, dict) else None
    if isinstance(d, (int, float)) and not isinstance(d, bool):
        return frames(d, fps) / fps, "set"
    text = narration if narration is not None else str((scene or {}).get("narration") or "")
    if not text.strip():
        return frames(MIN_SCENE, fps) / fps, "missing"
    m = model() if callable(model) else model
    return frames(scene_duration(m.seconds(text), fps), fps) / fps, "estimated"


class Length:
    """seconds: the film's length (estimated scenes included); low/high: its range (equal when nothing is
    estimated); estimated: how many scenes are estimated; missing: scenes without narration or duration (counted at
    the minimum scene); extra: seconds added on top (narration late cues must get); level: ok | warn | fail | none
    (no target); message: the one line both tools print"""

    def __init__(self, seconds, low, high, estimated, scenes, target, extra, model, missing=0):
        self.seconds, self.low, self.high, self.estimated, self.scenes = seconds, low, high, estimated, scenes
        self.target, self.extra, self.model, self.missing = target, extra, model, missing
        self.level, self.message = verdict(self)


def film(sb, model, extra=0.0, narrations=None):
    """the film's Length. model: the film voice's speech.Model, or a function returning one (called only when a
    scene must be estimated); extra: seconds counted on top (check.py's narration a late cue must get); narrations:
    {scene id: narration as tts.py speaks it} (default: each scene's narration field)"""
    fps = float(sb.get("fps") or 30)
    scenes = [s for s in (sb.get("scenes") or []) if isinstance(s, dict)]
    fixed = est = 0.0
    n_est = n_missing = 0
    for s in scenes:
        nar = (narrations or {}).get(s.get("id"))
        secs, how = scene_seconds(s, fps, model, nar)
        if how == "estimated":
            est += secs
            n_est += 1
        else:
            fixed += secs
            n_missing += how == "missing"
    if n_est and callable(model):
        model = model()
    err = model.error if n_est else 0.0
    total = fixed + est + extra
    low, high = fixed + est * (1 - err) + extra, fixed + est * (1 + err) + extra
    tgt = sb.get("target_seconds")
    tgt = float(tgt) if isinstance(tgt, (int, float)) and not isinstance(tgt, bool) and tgt > 0 else None
    return Length(round(total, 3), round(low, 3), round(high, 3), n_est, len(scenes), tgt, round(extra, 3), model,
                  n_missing)


def pct(x):
    return f"{x * 100:+.0f} %"


def verdict(L):
    """(level, message) for a Length"""
    head = f"film length {L.seconds:.2f} s"
    if L.estimated:
        head = (f"film length about {L.seconds:.1f} s ({L.estimated} of {L.scenes} scene(s) estimated before voicing "
                f"with {L.model.label()}: voiced {L.low:.1f}-{L.high:.1f} s)")
    if L.missing:
        head += (f" ({L.missing} scene(s) without narration have no duration yet: counted at the {MIN_SCENE:g} s "
                 "minimum until it is set by hand)")
    if L.extra > 0:
        head += f" including {L.extra:.1f} s of narration late cues must get"
    if not L.target:
        return "none", head + " (no target_seconds)"
    tgt = L.target
    msg = f"{head} vs target_seconds {tgt:g} s ({pct(L.seconds / tgt - 1)})"
    band = f"the target band {tgt * (1 - BAND):.1f}-{tgt * (1 + BAND):.1f} s (target ±{BAND * 100:.0f} %)"
    if L.seconds > tgt * (1 + FAIL_OVER) + 1e-9:
        return "fail", f"{msg}: more than +{FAIL_OVER * 100:.0f} % over: cut words or a scene, never speed up the voice"
    if L.high > tgt * (1 + BAND) + 1e-9:
        if L.estimated and L.seconds <= tgt * (1 + BAND) + 1e-9:
            return "warn", f"{msg}: once voiced it may land over {band}: cut a few words now"
        return "warn", f"{msg}: over {band}: cut words, never speed up the voice"
    if L.low < tgt * (1 - BAND) - 1e-9:
        if L.estimated and L.seconds >= tgt * (1 - BAND) - 1e-9:
            return "warn", f"{msg}: once voiced it may land under {band}: add a few words now"
        return "warn", f"{msg}: under {band}: add narration or a scene"
    return "ok", f"{msg}: inside {band}"
