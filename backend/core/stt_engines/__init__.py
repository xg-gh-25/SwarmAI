"""Speech-to-text engines behind ``core.voice_transcribe``.

An engine turns 16 kHz mono 16-bit PCM (what ``voice_transcribe.convert_audio_to_pcm`` makes of
any recording) into text. Two exist:

- ``transcribe`` — Amazon Transcribe Streaming in the person's AWS account (the default);
- ``sensevoice`` — on this machine: sherpa-onnx running SenseVoice-Small, whose model is
  downloaded on first use at a pinned revision (``core.stt_models``).

The person's setting ``voice_stt_engine`` (config.json, Settings → General → Voice entry) picks
one. Each engine lives in its own module, imported only when it is the one used: the engine not
selected is never loaded (neither its module, nor its SDK, nor its model). The default stays
``transcribe`` until the person's own measurement (``scripts/stt_bakeoff.py``) decides otherwise.

Public API:
    ENGINES, DEFAULT_ENGINE   — the engine names and the module of each
    SttEngine                 — the interface an engine module's ``ENGINE`` implements
    selected_engine_name()    — the setting, or the default when it is unset or unknown
    load(name)                — that engine (imports its module on first use)
"""
from __future__ import annotations

import importlib
import logging
from typing import Protocol

logger = logging.getLogger(__name__)

#: engine name -> module holding its ``ENGINE``
ENGINES: dict[str, str] = {
    "transcribe": "core.stt_engines.transcribe",
    "sensevoice": "core.stt_engines.sensevoice",
}
DEFAULT_ENGINE = "transcribe"
SETTING = "voice_stt_engine"


class SttEngine(Protocol):
    name: str

    async def transcribe(self, pcm: bytes, *, language: str | None, region: str | None) -> str:
        """The text of *pcm* (16 kHz mono s16le). *language* is a BCP-47 hint the engine may use
        or ignore; *region* applies to a cloud engine only. Raises RuntimeError with a message
        the person may read (no URLs, no paths) when it cannot transcribe now."""
        ...


def selected_engine_name() -> str:
    """The person's ``voice_stt_engine`` setting; the default when it is unset or names no engine."""
    try:
        from core.app_config_manager import AppConfigManager
        value = AppConfigManager.instance().get(SETTING, DEFAULT_ENGINE)
    except Exception as exc:  # noqa: BLE001 — a config that cannot be read keeps the default engine
        logger.warning("stt: reading %s failed, using %s: %s", SETTING, DEFAULT_ENGINE, exc)
        return DEFAULT_ENGINE
    if value not in ENGINES:
        if value:
            logger.warning("stt: %s=%r names no engine, using %s", SETTING, value, DEFAULT_ENGINE)
        return DEFAULT_ENGINE
    return value


def load(name: str) -> SttEngine:
    """The engine *name*; its module is imported here, on first use, and never before."""
    module = ENGINES.get(name)
    if module is None:
        raise ValueError(f"unknown transcription engine: {name}")
    return importlib.import_module(module).ENGINE
