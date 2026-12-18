"""scripts/stt_bakeoff.py: per engine, the character error rate, the English word error rate and
the time from end of audio to final text, on a folder of wav files with expected transcripts.

Questions: are the error rates the edit distances they claim (punctuation, spaces, case and
full-width folded; English words scored apart); are expected texts read from sidecar .txt files
and expected.tsv, with the rest listed as skipped; is an engine that cannot run reported while
the others still run; does the timing cover only the engine call.
"""
from __future__ import annotations

import asyncio
import io
import wave
from pathlib import Path

import pytest

from scripts import stt_bakeoff as sb


def _wav(path: Path, seconds: float = 0.1) -> None:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(16000)
        w.writeframes(b"\x00\x00" * int(16000 * seconds))
    path.write_bytes(buf.getvalue())


def test_scoring_folds_punctuation_case_and_width():
    assert sb.chars("在 Notes 里，新建！") == list("在notes里新建")
    assert sb.chars("ＡＢＣ１") == list("abc1")
    assert sb.english_words("打开 Slack，回复 Daniel's message") == ["slack", "daniel's", "message"]
    assert sb.edit_distance("kitten", "sitting") == 3
    assert sb.edit_distance([], ["a", "b"]) == 2


def test_cases_from_sidecars_and_tsv(tmp_path):
    _wav(tmp_path / "a.wav")
    (tmp_path / "a.txt").write_text("在 Notes 里新建\n", encoding="utf-8")
    _wav(tmp_path / "b.wav")
    _wav(tmp_path / "c.wav")
    (tmp_path / "expected.tsv").write_text("b.wav\topen Slack\n", encoding="utf-8")
    cases, skipped = sb.load_cases(tmp_path)
    assert [(w.name, t) for w, t in cases] == [("a.wav", "在 Notes 里新建"), ("b.wav", "open Slack")]
    assert skipped == ["c.wav"]


class _Engine:
    def __init__(self, answers: dict[int, str]):
        self.answers = answers
        self.calls = 0

    async def transcribe(self, pcm, *, language, region):
        self.calls += 1
        await asyncio.sleep(0.01)
        return self.answers[len(pcm)]


def test_report_per_engine(tmp_path):
    _wav(tmp_path / "a.wav", 0.1)          # 3200 bytes of PCM
    (tmp_path / "a.txt").write_text("在 Notes 里新建一条", encoding="utf-8")
    _wav(tmp_path / "b.wav", 0.2)          # 6400 bytes
    (tmp_path / "b.txt").write_text("打开 Slack", encoding="utf-8")
    engines = {
        "transcribe": _Engine({3200: "在 notes 里新建一条。", 6400: "打开 slack"}),   # perfect after folding
        "sensevoice": _Engine({3200: "在 nodes 里新建一条", 6400: "打开"}),           # 1 + 5 char errors
    }
    result = asyncio.run(sb.bakeoff(tmp_path, ["transcribe", "sensevoice"], loader=engines.__getitem__,
                                    prepare=lambda name: None))
    by = {e["engine"]: e for e in result["engines"]}
    assert by["transcribe"]["cer"] == 0 and by["transcribe"]["english_wer"] == 0
    total_chars = len(sb.chars("在 Notes 里新建一条")) + len(sb.chars("打开 Slack"))
    assert by["sensevoice"]["cer"] == pytest.approx(6 / total_chars)
    assert by["sensevoice"]["english_wer"] == pytest.approx(2 / 2)      # notes→nodes, slack missing
    assert by["sensevoice"]["model_load_s"] is not None                 # warmed up once, not timed per file
    assert engines["sensevoice"].calls == 3 and engines["transcribe"].calls == 2
    lat = by["transcribe"]["latency_s"]
    assert 0.01 <= lat["median"] <= lat["max"] < 5
    assert "transcribe" in sb.render(result) and "sensevoice" in sb.render(result)


def test_an_engine_that_cannot_run_is_reported_and_the_others_run(tmp_path):
    _wav(tmp_path / "a.wav")
    (tmp_path / "a.txt").write_text("hello", encoding="utf-8")

    def prepare(name):
        if name == "sensevoice":
            raise RuntimeError("model download failed")
    result = asyncio.run(sb.bakeoff(tmp_path, ["sensevoice", "transcribe"],
                                    loader=lambda n: _Engine({3200: "hello"}), prepare=prepare))
    by = {e["engine"]: e for e in result["engines"]}
    assert by["sensevoice"]["error"] == "model download failed" and by["sensevoice"]["cer"] is None
    assert by["transcribe"]["cer"] == 0
    assert "could not run: model download failed" in sb.render(result)


def test_a_failed_recording_is_counted_and_the_rest_scored(tmp_path):
    _wav(tmp_path / "a.wav", 0.1)
    (tmp_path / "a.txt").write_text("hello", encoding="utf-8")
    _wav(tmp_path / "b.wav", 0.2)
    (tmp_path / "b.txt").write_text("world", encoding="utf-8")

    class Flaky(_Engine):
        async def transcribe(self, pcm, *, language, region):
            if len(pcm) == 6400:
                raise RuntimeError("Transcription failed: throttled")
            return "hello"
    result = asyncio.run(sb.bakeoff(tmp_path, ["transcribe"], loader=lambda n: Flaky({}), prepare=lambda n: None))
    e = result["engines"][0]
    assert e["transcribed"] == 1 and e["failed"] == [{"name": "b.wav", "error": "Transcription failed: throttled"}]
    assert e["cer"] == 0


def test_cli_refuses_an_unknown_engine(tmp_path, capsys):
    with pytest.raises(SystemExit):
        sb.main([str(tmp_path), "--engines", "whisper"])
    assert "unknown engine" in capsys.readouterr().err
