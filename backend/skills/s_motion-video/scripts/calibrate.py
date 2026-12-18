#!/usr/bin/env python3
"""calibrate.py: measure a voice's speaking rate from real voicings, for the length estimate before voicing.

  calibrate.py --voice zh-CN-YunxiNeural                 voice the corpus, fit, print the result
  calibrate.py --voice Zhiyu --engine polly --write      the same, and store it in data/voice-rates.json
  calibrate.py --voice zh-CN-YunxiNeural --rate +20%     check the rate scaling against a voicing at that rate
                                                         (--write keeps the result under "rate_checks")
  calibrate.py --check                                   refit every stored voice from its stored samples (no voice)
  calibrate.py --refit                                   the same, and store what they give (after speech.py's
                                                         features change; the voicings themselves are kept)

What it does: every line of data/rate-corpus.json for the voice's language, and every scene-sized group of them
(consecutive lines, 2, 3, 2, 3, ...: so sentence breaks inside a scene are measured too), is voiced with tts.py's
own synthesis and tail trim, and its length is read with ffprobe: the seconds tts.py measures for a scene. The five
numbers of scripts/speech.py's model are fitted to all samples by least squares. Its error is measured on samples it
was not fitted on: each scene sample is estimated with the model fitted on every other sample, and the film error
is the 95th percentile, over every film of 4 of those scenes, of |voiced / estimated - 1| (scenes as tts.py makes
them, voice + 0.4 s, at least 2 s). --write stores the samples, the model, its error and how it was measured.

Engines and accounts are tts.py's: edge-tts, or Amazon Polly on SwarmAI's AWS account (Settings).
Exit codes: 0 done, 1 --check found a stored model its samples no longer give, 2 usage or environment error.
"""
import argparse
import asyncio
import datetime
import json
import os
import shutil
import sys
import tempfile

sys.dont_write_bytecode = True     # do not leave __pycache__ in the skill
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import speech as SP  # noqa: E402
import tts  # noqa: E402

LANES = 4
FILM_SCENES = 4                  # the smallest common film (a 30 s ask): its relative error is the largest


def samples(lang):
    """(texts, kinds): every corpus line of the language, then its scene-sized groups"""
    lines = SP.corpus()[SP.lang_key(lang)]
    scenes = SP.scene_texts(lang)
    return lines + scenes, ["line"] * len(lines) + ["scene"] * len(scenes)


async def voice_all(texts, engine, voice, rate, lang):
    """[(seconds, first word start)] for each text, measured as tts.py measures a scene"""
    sem = asyncio.Semaphore(LANES)
    tmp = tempfile.mkdtemp(prefix="mv-calibrate-")
    client = tts.polly_client() if engine == "polly" else None

    async def one(i, text):
        job = {"spoken": text, "voice": voice, "rate": rate, "lang": lang, "mp3": os.path.join(tmp, f"{i:03d}.mp3")}
        r = await (tts.voice_scene_polly(job, sem, client) if engine == "polly" else tts.voice_scene(job, sem))
        first = float(r["boundaries"][0]["start"]) if r["boundaries"] else 0.0
        return round(tts.probe_seconds(job["mp3"]), 3), first

    # every voicing ends before the folder goes (a failed one must not pull it from under the others); the voicings
    # are measured, nothing reads them again
    got = await asyncio.gather(*[one(i, t) for i, t in enumerate(texts)], return_exceptions=True)
    shutil.rmtree(tmp, ignore_errors=True)
    for g in got:
        if isinstance(g, BaseException):
            raise g
    return got


def measure_entry(texts, kinds, seconds, firsts, lang):
    """the stored entry's measured part: the model, its lead and its held-out error"""
    model = SP.fit(texts, seconds, lang)
    scene_ix = [i for i, k in enumerate(kinds) if k == "scene"]
    held = SP.held_out_errors(texts, seconds, lang, scene_ix)
    errs = [abs(e) for _i, e, _est in held]
    film = SP.film_error([seconds[i] for i, _e, _est in held], [est for _i, _e, est in held], size=FILM_SCENES)
    return {"model": model, "lead": round(sum(firsts) / len(firsts), 3),
            "error": {"scene_mean_abs": round(sum(errs) / len(errs), 4), "scene_max": round(max(errs), 4),
                      "film": film, "film_scenes": FILM_SCENES}}


def write_rates(data):
    tmp = SP.RATES + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
        f.write("\n")
    os.replace(tmp, SP.RATES)
    print(f"stored in {os.path.relpath(SP.RATES, SP.SKILL_DIR)}")


def check_stored():
    """refit every stored voice from its stored samples: -> [problem]"""
    data, out = SP.rates(), []
    for name, v in data["voices"].items():
        texts, kinds = samples(v["lang"])
        if v.get("corpus") != SP.corpus_hash(SP.corpus()[SP.lang_key(v["lang"])]):
            out.append(f"{name}: measured on another corpus: measure it again (calibrate.py --voice {name} --write)")
            continue
        got = measure_entry(texts, kinds, v["samples"]["seconds"], v["samples"]["first_word"], v["lang"])
        for k in SP.TERMS + ("const",):
            if abs(got["model"][k] - v["model"][k]) > 1e-3:
                out.append(f"{name}: stored {k} {v['model'][k]} but its samples give {got['model'][k]}")
        if abs(got["error"]["film"] - v["error"]["film"]) > 1e-9:
            out.append(f"{name}: stored film error {v['error']['film']} but its samples give {got['error']['film']}")
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description="Measure a voice's speaking rate for the pre-voice length estimate.")
    ap.add_argument("--voice", help="voice name (zh-CN-YunxiNeural, Zhiyu, ...)")
    ap.add_argument("--engine", choices=tts.ENGINES, help="default: the engine the voice name belongs to")
    ap.add_argument("--lang", help="language of the corpus to voice (default: from an edge voice name, else zh-CN)")
    ap.add_argument("--rate", default="+0%", help="voice rate; other than +0%% checks the rate scaling, never stored")
    ap.add_argument("--write", action="store_true", help="store the result in data/voice-rates.json")
    ap.add_argument("--check", action="store_true", help="refit every stored voice from its samples and compare")
    ap.add_argument("--refit", action="store_true", help="refit every stored voice from its samples and store it")
    a = ap.parse_args(argv)
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    if a.refit:
        data = json.load(open(SP.RATES, encoding="utf-8"))
        for name, v in data["voices"].items():
            texts, kinds = samples(v["lang"])
            v.update(measure_entry(texts, kinds, v["samples"]["seconds"], v["samples"]["first_word"], v["lang"]))
            print(f"{name}: {v['model']}, film error {v['error']['film']}")
        write_rates(data)
        return 0
    if a.check:
        problems = check_stored()
        for p in problems:
            print(p)
        print("OK: every stored model matches its samples" if not problems else f"{len(problems)} problem(s)")
        return 1 if problems else 0
    if not a.voice:
        ap.error("--voice is required (or --check, --refit)")
    engine = a.engine or tts.voice_engine(a.voice)
    lang = a.lang or ("-".join(a.voice.split("-")[:2]) if engine == "edge" else "zh-CN")
    texts, kinds = samples(lang)
    tts.tool("ffprobe")
    tts.tool("ffmpeg")
    try:
        measured = asyncio.run(voice_all(texts, engine, a.voice, a.rate, lang))
    except (tts.EnvError, tts.UsageError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    seconds, firsts = [m[0] for m in measured], [m[1] for m in measured]
    if a.rate != "+0%":   # how well the stored +0% model, scaled, predicts this rate's voicing
        m = SP.model(a.voice, lang, a.rate)
        errs = [s / m.seconds(t) - 1 for s, t in zip(seconds, texts)]
        print(f"{a.voice} at {a.rate}: scaled model error mean {sum(errs) / len(errs):+.1%}, "
              f"max {max(errs, key=abs):+.1%} over {len(errs)} samples (estimated with {m.label()})")
        if a.write:
            data = json.load(open(SP.RATES, encoding="utf-8"))
            data.setdefault("rate_checks", {})[f"{a.voice} {a.rate}"] = {
                "measured_on": datetime.date.today().isoformat(), "samples": len(errs),
                "mean": round(sum(errs) / len(errs), 4), "max": round(max(errs, key=abs), 4)}
            write_rates(data)
        return 0
    got = measure_entry(texts, kinds, seconds, firsts, lang)
    version = "?"
    if engine == "edge":
        import edge_tts
        version = getattr(edge_tts, "__version__", "?")
    entry = {"engine": engine, "lang": SP.lang_key(lang), "measured_on": datetime.date.today().isoformat(),
             "by": f"scripts/calibrate.py: {len(texts)} samples of data/rate-corpus.json voiced with "
                   f"{'edge-tts ' + version if engine == 'edge' else 'Amazon Polly (neural)'} through tts.py's "
                   "synthesis and tail trim; seconds read with ffprobe, as tts.py measures a scene",
             "corpus": SP.corpus_hash(SP.corpus()[SP.lang_key(lang)]),
             "samples": {"seconds": seconds, "first_word": firsts}, **got}
    print(json.dumps({a.voice: {k: entry[k] for k in ("model", "lead", "error")}}, ensure_ascii=False, indent=1))
    if a.write:
        data = json.load(open(SP.RATES, encoding="utf-8")) if os.path.isfile(SP.RATES) else \
            {"_about": "", "defaults": {}, "voices": {}}
        data["voices"][a.voice] = entry
        write_rates(data)
    return 0


if __name__ == "__main__":
    sys.exit(main())
