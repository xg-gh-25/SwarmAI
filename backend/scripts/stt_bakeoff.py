"""Compare the transcription engines on the person's own recordings (design 2026-12-18-computer-use §3.5).

Reads a folder of ``.wav`` recordings with the text each should give, runs every engine of
``core.stt_engines`` on them, and reports per engine:

- the character error rate (CER) over all recordings: edit distance between the expected and
  the recognised characters, punctuation and spaces left out, case and full-/half-width folded;
- the English word error rate: the same over the English words alone (``[a-z]+`` after folding),
  over the recordings whose expected text has English words, so a mixed Chinese/English command
  is judged on its English terms too;
- the time from the end of the audio to the final text: from the moment the whole recording is
  handed to the engine (the person let go of the key) to the text coming back; median, 90th
  percentile and maximum. The on-device engine loads its model once before the first recording
  is timed; that load is reported on its own.

Expected texts: ``<name>.txt`` next to ``<name>.wav`` (UTF-8), or one ``expected.tsv`` in the
folder with ``<name>.wav<TAB><text>`` lines. A recording without an expected text is listed as
skipped. The on-device engine's model is downloaded first when it is not installed yet.

Usage (from backend/, or anywhere through the backend binary):
    "$SWARM_BACKEND_BIN" py -m scripts.stt_bakeoff <folder>
    "$SWARM_BACKEND_BIN" py -m scripts.stt_bakeoff <folder> --engines sensevoice --language zh-CN --json
"""
from __future__ import annotations

import argparse
import asyncio
import json
import re
import statistics
import sys
import time
import unicodedata
import wave
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Sequence

SAMPLE_RATE = 16000
_EN_WORD = re.compile(r"[a-z]+(?:'[a-z]+)?")


# ---------------------------------------------------------------- scoring

def fold(text: str) -> str:
    """NFKC (full-width → half-width) and lower case."""
    return unicodedata.normalize("NFKC", text or "").lower()


def chars(text: str) -> list[str]:
    """The characters CER counts: letters and digits of any script, punctuation and spaces dropped."""
    return [c for c in fold(text) if unicodedata.category(c)[0] in ("L", "N")]


def english_words(text: str) -> list[str]:
    return _EN_WORD.findall(fold(text))


def edit_distance(a: Sequence, b: Sequence) -> int:
    """Levenshtein distance (substitutions, insertions, deletions each cost 1)."""
    if len(a) < len(b):
        a, b = b, a
    prev = list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        cur = [i]
        for j, y in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (x != y)))
        prev = cur
    return prev[-1]


def _rate(errors: int, total: int) -> float | None:
    return None if total == 0 else errors / total


def _percentile(values: list[float], q: float) -> float:
    s = sorted(values)
    k = max(0, min(len(s) - 1, int(round(q * (len(s) - 1)))))
    return s[k]


@dataclass
class Item:
    name: str
    expected: str
    text: str | None = None
    seconds: float | None = None
    error: str | None = None


@dataclass
class EngineReport:
    engine: str
    items: list[Item] = field(default_factory=list)
    load_seconds: float | None = None
    error: str | None = None          # the engine could not be used at all

    def summary(self) -> dict:
        done = [i for i in self.items if i.text is not None]
        ce = sum(edit_distance(chars(i.expected), chars(i.text or "")) for i in done)
        ct = sum(len(chars(i.expected)) for i in done)
        with_en = [i for i in done if english_words(i.expected)]
        we = sum(edit_distance(english_words(i.expected), english_words(i.text or "")) for i in with_en)
        wt = sum(len(english_words(i.expected)) for i in with_en)
        times = [i.seconds for i in done if i.seconds is not None]
        return {
            "engine": self.engine,
            "error": self.error,
            "recordings": len(self.items),
            "transcribed": len(done),
            "failed": [{"name": i.name, "error": i.error} for i in self.items if i.error],
            "cer": _rate(ce, ct),
            "english_wer": _rate(we, wt),
            "english_words": wt,
            "latency_s": None if not times else {
                "median": statistics.median(times), "p90": _percentile(times, 0.9), "max": max(times)},
            "model_load_s": self.load_seconds,
            "items": [{"name": i.name, "expected": i.expected, "text": i.text, "seconds": i.seconds,
                       "error": i.error} for i in self.items],
        }


# ---------------------------------------------------------------- inputs

def load_cases(folder: Path) -> tuple[list[tuple[Path, str]], list[str]]:
    """(wav, expected text) pairs, sorted by name, and the names of recordings with no expected text."""
    tsv: dict[str, str] = {}
    tsv_path = folder / "expected.tsv"
    if tsv_path.is_file():
        for line in tsv_path.read_text(encoding="utf-8").splitlines():
            if "\t" in line:
                name, text = line.split("\t", 1)
                tsv[name.strip()] = text.strip()
    cases, skipped = [], []
    for wav in sorted(folder.glob("*.wav")):
        side = wav.with_suffix(".txt")
        if side.is_file():
            cases.append((wav, side.read_text(encoding="utf-8").strip()))
        elif wav.name in tsv:
            cases.append((wav, tsv[wav.name]))
        else:
            skipped.append(wav.name)
    return cases, skipped


async def pcm_of(wav: Path) -> bytes:
    """16 kHz mono 16-bit PCM: the frames themselves when the file already is, else through ffmpeg
    (core.voice_transcribe.convert_audio_to_pcm, the product's own conversion)."""
    try:
        with wave.open(str(wav), "rb") as w:
            if (w.getframerate(), w.getnchannels(), w.getsampwidth(), w.getcomptype()) == (SAMPLE_RATE, 1, 2, "NONE"):
                return w.readframes(w.getnframes())
    except (wave.Error, EOFError):
        pass
    from core.voice_transcribe import convert_audio_to_pcm
    return await convert_audio_to_pcm(wav.read_bytes())


# ---------------------------------------------------------------- run

def _default_loader(name: str):
    from core import stt_engines
    return stt_engines.load(name)


def _prepare(name: str) -> None:
    """The on-device engine's model, downloaded here when missing (never timed)."""
    if name == "sensevoice":
        from core import stt_models
        print(f"stt_bakeoff: making sure the {name} model is installed (a one-time ~240 MB download)...",
              file=sys.stderr, flush=True)
        stt_models.ensure(stt_models.SENSEVOICE, install=True)


async def run_engine(name: str, cases: list[tuple[Path, str]], pcms: dict[Path, bytes], *,
                     language: str | None, loader: Callable = _default_loader,
                     prepare: Callable[[str], None] = _prepare) -> EngineReport:
    report = EngineReport(engine=name)
    try:
        await asyncio.to_thread(prepare, name)
        engine = loader(name)
        if cases and name == "sensevoice":
            t0 = time.perf_counter()
            await engine.transcribe(pcms[cases[0][0]], language=language, region=None)   # loads the model
            report.load_seconds = time.perf_counter() - t0
    except Exception as exc:  # noqa: BLE001 — one engine that cannot run is reported, the others still run
        report.error = str(exc) or type(exc).__name__
        report.items = [Item(wav.name, expected, error="engine unavailable") for wav, expected in cases]
        return report
    for wav, expected in cases:
        item = Item(wav.name, expected)
        try:
            t0 = time.perf_counter()
            item.text = await engine.transcribe(pcms[wav], language=language, region=None)
            item.seconds = time.perf_counter() - t0
        except Exception as exc:  # noqa: BLE001 — a failed recording is counted, the rest still run
            item.error = str(exc) or type(exc).__name__
        report.items.append(item)
    return report


async def bakeoff(folder: Path, engines: list[str], *, language: str | None = None,
                  loader: Callable = _default_loader, prepare: Callable[[str], None] = _prepare) -> dict:
    cases, skipped = load_cases(folder)
    pcms = {wav: await pcm_of(wav) for wav, _ in cases}
    reports = [await run_engine(e, cases, pcms, language=language, loader=loader, prepare=prepare)
               for e in engines]
    return {"folder": str(folder), "recordings": len(cases), "skipped": skipped, "language": language,
            "engines": [r.summary() for r in reports]}


# ---------------------------------------------------------------- output

def _pct(v: float | None) -> str:
    return "n/a" if v is None else f"{v * 100:.1f}%"


def _secs(v: float | None) -> str:
    return "n/a" if v is None else f"{v:.2f}s"


def render(result: dict) -> str:
    lines = [f"Recordings: {result['recordings']} in {result['folder']}"
             + (f" (no expected text, skipped: {', '.join(result['skipped'])})" if result["skipped"] else "")]
    lines.append("")
    lines.append(f"{'engine':<12} {'CER':>7} {'EN WER':>14} {'median':>8} {'p90':>8} {'max':>8} {'failed':>7}  model load")
    for e in result["engines"]:
        if e["error"]:
            lines.append(f"{e['engine']:<12} could not run: {e['error']}")
            continue
        lat = e["latency_s"] or {}
        en = f"{_pct(e['english_wer'])} ({e['english_words']}w)"
        lines.append(f"{e['engine']:<12} {_pct(e['cer']):>7} {en:>14} {_secs(lat.get('median')):>8} "
                     f"{_secs(lat.get('p90')):>8} {_secs(lat.get('max')):>8} {len(e['failed']):>7}  "
                     f"{_secs(e['model_load_s']) if e['model_load_s'] is not None else '-'}")
    lines.append("")
    lines.append("Per recording (expected → recognised):")
    for e in result["engines"]:
        for i in e["items"]:
            got = i["error"] and f"[{i['error']}]" or i["text"]
            lines.append(f"  {e['engine']:<12} {i['name']}: {i['expected']!r} → {got!r}"
                         + (f" ({i['seconds']:.2f}s)" if i["seconds"] is not None else ""))
    return "\n".join(lines)


def main(argv: "list[str] | None" = None) -> int:
    from core import stt_engines
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("folder", type=Path, help="a folder of .wav recordings with expected texts")
    parser.add_argument("--engines", default=",".join(stt_engines.ENGINES),
                        help=f"comma-separated engines (default: all of {', '.join(stt_engines.ENGINES)})")
    parser.add_argument("--language", default=None, help="a BCP-47 hint passed to every engine, e.g. zh-CN")
    parser.add_argument("--json", action="store_true", help="print the whole result as JSON")
    args = parser.parse_args(argv)
    engines = [e.strip() for e in args.engines.split(",") if e.strip()]
    unknown = [e for e in engines if e not in stt_engines.ENGINES]
    if unknown:
        parser.error(f"unknown engine(s): {', '.join(unknown)}")
    if not args.folder.is_dir():
        parser.error(f"not a folder: {args.folder}")
    result = asyncio.run(bakeoff(args.folder, engines, language=args.language))
    if not result["recordings"]:
        print("stt_bakeoff: no .wav recording with an expected text in the folder", file=sys.stderr)
        return 2
    print(json.dumps(result, ensure_ascii=False, indent=1) if args.json else render(result))
    return 0


if __name__ == "__main__":
    sys.exit(main())
