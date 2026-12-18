"""SenseVoice-Small on this machine as a transcription engine (core.stt_engines).

sherpa-onnx runs the pinned SenseVoice-Small model (int8, ``core.stt_models.SENSEVOICE``) in this
process: nothing leaves the machine. The model is downloaded the first time this engine is used;
a request that arrives while the download runs waits up to ``FIRST_USE_WAIT_S`` and is then
answered "being downloaded, try again" while the download goes on in its own thread (the same
shape as ffmpeg's first use, ``core.voice_transcribe._resolve_ffmpeg``).

The recognizer is made once per process (about 1-2 s and a few hundred MB) and reused; it runs
with language detection (``auto``), which handles commands that mix Chinese and English, so the
caller's language hint is not used. Decoding runs off the event loop.
"""
from __future__ import annotations

import array
import asyncio
import logging
import os
import sys
import threading
from pathlib import Path

from core import stt_models

logger = logging.getLogger(__name__)

SAMPLE_RATE = 16000
FIRST_USE_WAIT_S = 20
NOT_AVAILABLE = ("the on-device transcription model is not available: SwarmAI downloads it on first "
                 "use and could not (the backend log says why)")
DOWNLOADING = ("the on-device transcription model is being downloaded by SwarmAI (a one-time "
               "download of about 240 MB); try again in a minute")


def _samples(pcm: bytes) -> list[float]:
    """16-bit signed little-endian PCM as floats in [-1, 1)."""
    a = array.array("h")
    a.frombytes(pcm[: len(pcm) - (len(pcm) % 2)])
    if sys.byteorder != "little":
        a.byteswap()
    return [s / 32768.0 for s in a]


class SenseVoiceEngine:
    name = "sensevoice"

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._recognizer = None
        self._folder: Path | None = None

    async def _model_folder(self) -> Path:
        pin = stt_models.SENSEVOICE
        try:
            return await asyncio.to_thread(stt_models.ensure, pin, install=False)
        except stt_models.SttModelUnavailable:
            pass
        install = stt_models.install_in_background(pin)
        try:
            return await asyncio.wait_for(asyncio.shield(asyncio.wrap_future(install)), timeout=FIRST_USE_WAIT_S)
        except asyncio.TimeoutError:
            raise RuntimeError(DOWNLOADING) from None
        except stt_models.SttModelUnavailable as exc:
            logger.warning("voice: the on-device model could not be installed: %s", exc.reason)
            raise RuntimeError(NOT_AVAILABLE) from None

    def _recognizer_for(self, folder: Path):
        """The recognizer of the model in *folder*, made on first use (sherpa_onnx is imported here)."""
        if self._recognizer is None or self._folder != folder:
            import sherpa_onnx
            self._recognizer = sherpa_onnx.OfflineRecognizer.from_sense_voice(
                model=str(folder / "model.int8.onnx"),
                tokens=str(folder / "tokens.txt"),
                num_threads=max(1, min(4, os.cpu_count() or 1)),
                use_itn=True,
                language="auto",
            )
            self._folder = folder
        return self._recognizer

    def _decode(self, folder: Path, pcm: bytes) -> str:
        with self._lock:
            recognizer = self._recognizer_for(folder)
            stream = recognizer.create_stream()
            stream.accept_waveform(SAMPLE_RATE, _samples(pcm))
            recognizer.decode_stream(stream)
            return (stream.result.text or "").strip()

    async def transcribe(self, pcm: bytes, *, language: str | None, region: str | None) -> str:
        folder = await self._model_folder()
        return await asyncio.to_thread(self._decode, folder, pcm)


ENGINE = SenseVoiceEngine()
