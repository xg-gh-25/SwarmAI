# Project contract (the files every script and every doc agree on)

One video = one project directory, a Pollinate work: a new one goes where Pollinate puts a new work, in the workspace
(`${SWARM_WORKSPACE:-$HOME/.swarm-ai/SwarmWS}`): `Projects/<P>/assets/<slug>/` for a film of the person's project P,
else `Knowledge/Pollinate/<yyyy-mm-dd>-<slug>/` (`scripts/register.py --new <slug> [--in-project <P>]` makes it and
prints its path). Films made earlier under `Services/motion-video/projects/` stay there.
Every script takes `--project <dir>` and reads/writes only inside it.

```
<project>/
  brief.md                 what the film must achieve (6 questions answered), audience, length, format
  script.md                fact-checked narration, one block per scene (optional; storyboard.json is the truth)
  storyboard.json          SOURCE OF TRUTH (schema: schemas/storyboard.schema.json)
  design.md                short design contract written after the sample scene (palette, type, motion, reused blocks)
  scenes/S01.html ...      one self-contained HTML page per scene (contract: references/scene-contract.md)
  scenes/shared.css        optional styles shared by all scenes
  film.json                optional film-wide layer settings: plate, mask, vignette, kicker, progress, push, and
                           type: a Pollinate deck's fonts, for a film made from it (scripts/deck_type.py)
                           (template: templates/film.json; runtime/film-layer.js)
  scenes/film-data.js      film length, scene starts, chapter marks, kickers  (scripts/film.py, after every tts.py)
  derive.json              a cut made from an earlier film: the old project and each scene's origin (scripts/derive.py)
  assets/                  images, logos, generated art (local files only, no URLs)
  audio/voice/S01.mp3      narration per scene            (scripts/tts.py)
  audio/voice/S01.words.json   word timings  [{"text","start","end"}]  seconds from scene start
  audio/voice/S01.captions.json caption lines [{"text","start","end"}]  seconds from scene start
  audio/voice/S01.cues.json    the scene's cues {"<cue id>": start seconds}  (tts.py; only for a scene with "cues")
  audio/bgm.wav            background music               (scripts/bgm.py)
  audio/sfx/<name>.wav     synthesized sound effects      (scripts/sfx.py)
  build/S01.mp4            silent picture per scene       (scripts/render.py)
  build/picture.mp4        all scenes joined, silent
  build/mix.wav            final audio                    (scripts/mix.py)
  review/defects.json      flashes, jumps, freezes (scripts/defects.py)
  review/sheet-S01.jpg     contact sheets, full frames, seams, strip (scripts/review_evidence.py)
  out/<slug>.mp4           delivered film                 (scripts/render.py --final)
  review/                  evidence: contact sheets, defects.json, loudness.json, review.md
```

## storyboard.json (fields every tool relies on)

```json
{
  "title": "string",
  "lang": "zh-CN | en-US | ...",
  "width": 1920, "height": 1080, "fps": 30,
  "style": "exec-brief",            "method": "principle",        "mode": "explainer",
  "voice": {"name": "zh-CN-YunxiNeural", "rate": "+0%"},   // optional "engine": "edge" | "polly" (tts.py writes it)
  "bgm": {"mood": "calm", "volume": 0.32, "seed": 7},            // or null for no music
  "captions": true,
  "target_seconds": 75,             // optional; planned length: the target band is +/-10 % (fail over +20 %)
  "scenes": [
    {
      "id": "S01",
      "title": "<= 10 chars / 5 words",
      "narration": "what the voice says",
      "visual": "what is on screen and when, in prose",
      "cues": [                     // optional; when each element appears: MV.cue("<id>") in the scene page
        {"id": "steps", "at": "先配好音", "show": "配音 → 画面"},   // at = words exactly as in the narration
        {"id": "again", "at": "声音", "nth": 2}                     // nth: which occurrence, when it repeats
      ],
      "shot_type": "one of references/shot-types.md",
      "duration": 5.733,            // seconds; written by tts.py = max(voice + 0.4, 2.0): leave it out before voicing;
                                    // a scene without narration sets it by hand
      "sfx": [{"name": "whoosh", "at": 1.2}],   // at most 2 per scene, 8 per film
      "transition": "cut",          // cut | fade (fade = 0.4 s crossfade into the NEXT scene, total length unchanged)
      "hero": false                 // optional; the signature scene, music lift snaps to it
    }
  ]
}
```

Rules:
- Scene ids are `S01`, `S02`, ... in play order; file names follow the id.
- `duration` is decided by the measured voice, never by the writer. `tts.py` writes it back; before that it may be
  absent (or null). From `film.py` on every scene needs one.
- The film's length is the sum of the scenes' frame-rounded durations (pads and hand-set holds included; a fade
  changes nothing); `tts.py` and `check.py` report it with the same line (`scripts/length.py`): outside the target
  band (target_seconds +/-10 %) warns, more than +20 % fails.
- All times inside a scene are seconds from that scene's start.
- Cue points are data, in the scene's `cues`, never parsed out of `visual`. Each cue's `at` is resolved ONCE, by
  `tts.py`, from its own alignment of the voice to the narration (scripts/cues.py, the one resolver; `check.py`
  uses it too), to `audio/voice/<id>.cues.json`. An `at` that does not occur in the narration, or occurs more
  than once without `nth`, stops `tts.py` before anything is voiced (and fails `check.py`). A Latin `at` matches
  whole words only. Editing a cue is resolved again from the cached voice; it never re-voices. The scene page asks
  for a cue by its id (`MV.cue("steps")`, `FL.at("steps", ...)`); in a scene with `cues` any other name is an
  error. A scene without `cues` (a film made before them) keeps `MV.cue("keyword")`, the first spoken match.
- Fixed numbers (single source; docs must not restate different ones):
  - padding after the voice: 0.4 s; minimum scene: 2.0 s
  - narration estimate before TTS: the measured speaking rate of the storyboard's voice (`scripts/speech.py`, from
    real voicings in `data/voice-rates.json`, `scripts/calibrate.py` measures a voice): commas and sentence breaks
    are pauses, digits are read as words, acronyms letter by letter. The default voices speak about 4 Chinese chars
    or 3 English words per second, pauses included. A voice nobody measured is estimated with its language's default
    voice and a wider error. Before voicing, the film's length is a range (the estimate's measured error) that must
    lie inside the target band. Estimate only; TTS is the truth
  - elements appear about 0.1 s before their cue is spoken; last motion settles 0.3 s before scene end
  - every move lasts at least 0.25 s; the whole frame is never fully still for more than 2 s (except end-card hold).
    Still means nothing moves as fast as a viewer sees: `defects.py` flags 2.5 s in which no part of the frame moves
    0.15 % of the frame width per second (about 3 px/s at 1920 px; motion against the still frame edge is seen from
    about 2 arcmin/s, and a frame 25 degrees wide, a phone held sideways, makes that about 3 px/s). The film layer's
    default push (`film.json` `"push": true`) moves content at the style margins faster than that in every scene up
    to the 12 s cap; content near the push origin barely moves, so a sparse centred scene needs its own drift
  - key text hold: every text block the timeline reveals (not captions, not dimmed text) stays readable at least
    `CJK chars / 4.5 + other chars / 15 + 1.5` s before the scene ends (spaces and punctuation do not count), and
    no new text block lands in the last 1.2 s of a scene (`check.py` fails the scene, measured to the millisecond: a
    reveal `FL.at` clamps onto the boundary passes; `check.py --storyboard` warns on a cue whose `show` text, landing
    about 0.5 s after the cue starts, would hold too briefly, before any voice from the narration estimate, and
    counts the narration a late cue must get when nothing else holds its text into the length it checks).
    These are reading speeds: they never take a voice's speaking rate
  - camera push (film layer, `film.json` `push` or a scene's `FL.setup` option): `true` (the default) grows the
    camera scale at a constant speed, 1.03 over 6 s, the same in every scene; a number is the scale at the scene end
    (slower the longer the scene); either way at most 1.05 at the scene end
    (`film.py` refuses more in `film.json`, the layer refuses more in a scene); a larger push can crop text
  - safe area 5 % of each side, caption band the bottom 16 %: `check.py` measures text there with the camera at
    rest (#camera's transform set aside for the measurement), so the push never counts as a layout error. The
    accepted cost: by the scene end a push may carry text near an edge outward by up to the cap, e.g. text resting
    just above the caption band (origin 50 % 45 %) moves down by at most 0.05 x 39 % = about 2 % of the frame
    height; keep key text a little clear of the band rather than touching it
  - SFX: at most 2 per scene, 8 per film, at 0.22 of voice level (max 0.35)
  - loudness: -14 LUFS integrated, -1 dBTP; music pre-levelled to -20 LUFS, then x volume (default 0.32), ducked under voice
  - captions: break at punctuation or 16 chars (12 in portrait); a line lasts until the next starts
  - video encode: H.264 (libx264) crf 18, yuv420p, bt709, AAC 192k, +faststart
