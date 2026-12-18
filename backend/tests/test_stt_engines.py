"""The transcription engine interface (design 2026-12-18-computer-use §3.5, §4 item 7).

Questions:
- can each engine be selected (by the person's ``voice_stt_engine`` setting) and does
  ``transcribe_audio`` then run that engine;
- is the engine NOT selected never loaded: neither its module nor its SDK (amazon_transcribe /
  sherpa_onnx) is imported. Each case runs in a fresh interpreter, so modules other tests
  imported cannot hide an import;
- does an unknown setting fall back to the default (Amazon Transcribe);
- does the on-device engine answer "being downloaded" (never hang) while its first-use model
  download runs, and turn PCM into the floats sherpa-onnx takes.
"""
from __future__ import annotations

import asyncio
import json
import subprocess
import sys
import textwrap
from concurrent.futures import Future
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parents[1]

# A fresh interpreter: the setting comes from a stub config, the PCM conversion is stubbed (no
# ffmpeg), and each engine's outside world is stubbed AFTER its own module is loaded by the code
# under test (transcribe: the streaming call; sensevoice: a fake sherpa_onnx module and model).
_DRIVER = textwrap.dedent('''
    import asyncio, json, sys, types
    setting = sys.argv[1]
    from core import app_config_manager
    class Cfg:
        def get(self, key, default=None):
            return setting if key == "voice_stt_engine" else default
    app_config_manager.AppConfigManager.instance = classmethod(lambda cls: Cfg())

    from core import voice_transcribe as vt, stt_engines, stt_models
    async def fake_pcm(_audio):
        return b"\\x00\\x40" * 16000          # one second of 16 kHz PCM
    vt.convert_audio_to_pcm = fake_pcm

    # sensevoice's outside world, never touched unless that engine is loaded
    fake = types.ModuleType("sherpa_onnx")
    seen = {}
    class Stream:
        def accept_waveform(self, rate, samples):
            seen["rate"], seen["n"], seen["first"] = rate, len(samples), samples[0]
            self.result = types.SimpleNamespace(text=" on-device text ")
    class Rec:
        def create_stream(self): return Stream()
        def decode_stream(self, s): pass
    class OfflineRecognizer:
        @staticmethod
        def from_sense_voice(**kw):
            seen["kw"] = sorted(kw)
            return Rec()
    fake.OfflineRecognizer = OfflineRecognizer
    stt_models.ensure = lambda pin, install=True, download=None: __import__("pathlib").Path("/models/x")

    real_load = stt_engines.load
    def load(name):
        engine = real_load(name)
        if name == "transcribe":
            mod = sys.modules["core.stt_engines.transcribe"]
            async def stream(pcm, language="en-US", region=None):
                return "cloud text"
            mod._transcribe_with_streaming = stream
        else:
            sys.modules["sherpa_onnx"] = fake
        return engine
    stt_engines.load = load

    result = asyncio.run(vt.transcribe_audio(b"audio"))
    print(json.dumps({"result": result, "seen": seen, "modules": sorted(
        m for m in ("core.stt_engines.transcribe", "core.stt_engines.sensevoice", "amazon_transcribe")
        if m in sys.modules)}))
''')


def _run(setting: str) -> dict:
    proc = subprocess.run([sys.executable, "-c", _DRIVER, setting], cwd=str(BACKEND),
                          capture_output=True, text=True, timeout=60)
    assert proc.returncode == 0, proc.stderr[-2000:]
    return json.loads(proc.stdout.strip().splitlines()[-1])


def test_transcribe_selected_runs_it_and_never_loads_the_on_device_engine():
    out = _run("transcribe")
    assert out["result"]["engine"] == "transcribe"
    assert out["result"]["transcript"] == "cloud text"
    assert "core.stt_engines.sensevoice" not in out["modules"]
    assert out["seen"] == {}                                    # no recognizer was made


def test_sensevoice_selected_runs_it_and_never_loads_transcribe():
    out = _run("sensevoice")
    assert out["result"]["engine"] == "sensevoice"
    assert out["result"]["transcript"] == "on-device text"
    assert out["modules"] == ["core.stt_engines.sensevoice"]   # neither transcribe nor its SDK
    assert out["seen"]["rate"] == 16000 and out["seen"]["n"] == 16000
    assert out["seen"]["first"] == pytest.approx(0x4000 / 32768)
    assert "model" in out["seen"]["kw"] and "tokens" in out["seen"]["kw"]


def test_an_unknown_setting_uses_the_default_engine():
    out = _run("whisper-large")
    assert out["result"]["engine"] == "transcribe"
    assert "core.stt_engines.sensevoice" not in out["modules"]


def test_an_explicit_unknown_engine_is_refused():
    from core.voice_transcribe import transcribe_audio
    with pytest.raises(ValueError, match="Unknown transcription engine"):
        asyncio.run(transcribe_audio(b"audio", engine="nope"))


def test_the_default_is_amazon_transcribe():
    from core import stt_engines
    from core.app_config_manager import DEFAULT_CONFIG
    assert stt_engines.DEFAULT_ENGINE == "transcribe" == DEFAULT_CONFIG["voice_stt_engine"]
    assert set(stt_engines.ENGINES) == {"transcribe", "sensevoice"}


def test_first_use_answers_downloading_while_the_model_download_runs(monkeypatch):
    """The recovery path a first request takes (R28): the model is missing, the background
    download is still running → a fixed "being downloaded" answer after FIRST_USE_WAIT_S."""
    from core import stt_models
    from core.stt_engines import sensevoice

    def missing(pin, install=True, download=None):
        raise stt_models.SttModelUnavailable("not installed")
    pending: Future = Future()
    started = []
    monkeypatch.setattr(stt_models, "ensure", missing)
    monkeypatch.setattr(stt_models, "install_in_background", lambda pin: started.append(pin.id) or pending)
    monkeypatch.setattr(sensevoice, "FIRST_USE_WAIT_S", 0.05)
    engine = sensevoice.SenseVoiceEngine()
    with pytest.raises(RuntimeError, match="being downloaded"):
        asyncio.run(engine.transcribe(b"\x00\x00" * 100, language=None, region=None))
    assert started == [stt_models.SENSEVOICE.id]
    assert not pending.done()                                    # the download is left running


def test_a_failed_model_download_answers_without_internals(monkeypatch):
    from core import stt_models
    from core.stt_engines import sensevoice

    def missing(pin, install=True, download=None):
        raise stt_models.SttModelUnavailable("not installed")
    failed: Future = Future()
    failed.set_exception(stt_models.SttModelUnavailable("download failed (https://huggingface.co/x): 404"))
    monkeypatch.setattr(stt_models, "ensure", missing)
    monkeypatch.setattr(stt_models, "install_in_background", lambda pin: failed)
    with pytest.raises(RuntimeError) as e:
        asyncio.run(sensevoice.SenseVoiceEngine().transcribe(b"\x00\x00", language=None, region=None))
    assert "https://" not in str(e.value) and "backend log" in str(e.value)


def test_samples_are_little_endian_floats():
    from core.stt_engines.sensevoice import _samples
    assert _samples(b"\x00\x80\xff\x7f\x00\x00\x01") == [-1.0, 32767 / 32768, 0.0]   # odd byte dropped
