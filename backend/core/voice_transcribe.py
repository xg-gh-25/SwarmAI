"""Voice transcription: any recording → 16 kHz mono PCM (ffmpeg) → the selected engine → text.

Converts audio to PCM via ffmpeg (SwarmAI's media tools: core.media_tools, installed on first use)
and hands it to a transcription engine (core.stt_engines): Amazon Transcribe Streaming in the
person's AWS account (the default), or SenseVoice-Small on this machine through sherpa-onnx. The
person's ``voice_stt_engine`` setting picks the engine; the other one is never loaded. No OpenAI
dependency.

Public API:
    transcribe_audio(audio_data, language, region, engine) → dict with transcript, language,
        duration_ms, engine
    convert_audio_to_pcm(audio_data) → bytes (16kHz mono 16-bit PCM)
"""

import asyncio
import logging
import tempfile
import time
from pathlib import Path

from core import media_tools, stt_engines

logger = logging.getLogger(__name__)

# PCM format every engine takes
SAMPLE_RATE = 16000
CHANNELS = 1
BITS_PER_SAMPLE = 16

# Minimum audio size (~1s at 16kHz mono 16-bit = 32000 bytes)
MIN_AUDIO_BYTES = SAMPLE_RATE * (BITS_PER_SAMPLE // 8) * CHANNELS

# Maximum upload size before ffmpeg conversion (25MB ≈ ~10 min WebM/Opus)
MAX_AUDIO_BYTES = 25 * 1024 * 1024

# How long a request waits for SwarmAI's first-use ffmpeg install (core.media_tools) before it
# answers "being installed"; the install goes on in its own thread. Stays well under the 60 s below.
FIRST_USE_WAIT_S = 20
NOT_AVAILABLE = ("ffmpeg is not available: SwarmAI installs it on first use and could not "
                 "(the backend log says why)")


async def _resolve_ffmpeg() -> Path:
    """The ffmpeg to run, without a download on the request path: ready pinned tools or an ffmpeg
    on PATH at once; otherwise the pinned install starts (or is already running) on its own thread
    and this request waits for it up to FIRST_USE_WAIT_S. The client gets a fixed message; the
    reason (paths, URLs) goes to the log."""
    try:
        return (await asyncio.to_thread(media_tools.ensure, install=False)).ffmpeg
    except media_tools.MediaToolsUnavailable as exc:
        first_reason = exc.reason
    install = media_tools.install_in_background()
    if install is None:
        logger.warning("voice: ffmpeg is not available: %s", first_reason)
        raise RuntimeError(NOT_AVAILABLE)
    try:
        tools = await asyncio.wait_for(asyncio.shield(asyncio.wrap_future(install)), timeout=FIRST_USE_WAIT_S)
    except asyncio.TimeoutError:
        raise RuntimeError("ffmpeg is being installed by SwarmAI (a one-time download on first use); "
                           "try again in a minute") from None
    except media_tools.MediaToolsUnavailable as exc:
        logger.warning("voice: ffmpeg could not be installed: %s", exc.reason)
        raise RuntimeError(NOT_AVAILABLE) from None
    return tools.ffmpeg


async def convert_audio_to_pcm(audio_data: bytes) -> bytes:
    """Convert any audio format to 16kHz mono 16-bit PCM using ffmpeg.

    Args:
        audio_data: Raw audio bytes (WAV, MP4, WebM, OGG, etc.)

    Returns:
        PCM bytes (16-bit signed LE, 16kHz, mono)

    Raises:
        ValueError: If audio_data is empty
        RuntimeError: If ffmpeg cannot be had, conversion fails, or times out
    """
    if not audio_data:
        raise ValueError("Empty audio data")

    ffmpeg = await _resolve_ffmpeg()

    with tempfile.NamedTemporaryFile(suffix=".audio", delete=False) as tmp_in:
        tmp_in.write(audio_data)
        tmp_in_path = Path(tmp_in.name)

    tmp_out_path = tmp_in_path.with_suffix(".pcm")
    proc = None

    try:
        try:
            proc = await asyncio.create_subprocess_exec(
                str(ffmpeg), "-y",
                "-i", str(tmp_in_path),
                "-f", "s16le",
                "-acodec", "pcm_s16le",
                "-ar", str(SAMPLE_RATE),
                "-ac", str(CHANNELS),
                str(tmp_out_path),
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
        except FileNotFoundError:
            logger.warning("voice: ffmpeg not found at %s", ffmpeg)
            raise RuntimeError("ffmpeg not found (the backend log says where)")

        try:
            _, stderr = await asyncio.wait_for(proc.communicate(), timeout=30)
        except asyncio.TimeoutError:
            proc.kill()
            await proc.wait()
            raise RuntimeError("ffmpeg conversion timed out (>30s)")

        if proc.returncode != 0:
            err_msg = stderr.decode(errors="replace")[-500:]
            raise RuntimeError(f"ffmpeg conversion failed (exit {proc.returncode}): {err_msg}")

        pcm_data = tmp_out_path.read_bytes()
        if not pcm_data:
            raise RuntimeError("ffmpeg produced empty output")

        return pcm_data

    finally:
        # Always kill orphaned subprocess
        if proc is not None and proc.returncode is None:
            try:
                proc.kill()
                await proc.wait()
            except Exception:
                pass
        tmp_in_path.unlink(missing_ok=True)
        tmp_out_path.unlink(missing_ok=True)


async def transcribe_audio(
    audio_data: bytes,
    language: str | None = None,
    region: str | None = None,
    engine: str | None = None,
) -> dict:
    """Transcribe audio bytes to text with the selected engine.

    Args:
        audio_data: Raw audio bytes in any format supported by ffmpeg
        language: BCP-47 language hint (e.g. "zh-CN"); each engine decides how to use it
        region: AWS region for a cloud engine (defaults to the voice region)
        engine: an engine name (core.stt_engines.ENGINES); None → the person's setting

    Returns:
        {"transcript": str, "language": str, "duration_ms": int, "engine": str}

    Raises:
        ValueError: If audio_data is empty or too short, or *engine* names no engine
        RuntimeError: If conversion or transcription fails
    """
    if not audio_data:
        raise ValueError("Empty audio data — nothing to transcribe")

    if len(audio_data) > MAX_AUDIO_BYTES:
        mb = len(audio_data) / (1024 * 1024)
        raise ValueError(
            f"Audio file too large ({mb:.1f} MB). Maximum is "
            f"{MAX_AUDIO_BYTES // (1024 * 1024)} MB (~10 minutes)."
        )

    name = engine or stt_engines.selected_engine_name()
    if name not in stt_engines.ENGINES:
        raise ValueError(f"Unknown transcription engine: {name}")
    start = time.monotonic()

    # Convert to PCM
    pcm_data = await convert_audio_to_pcm(audio_data)

    if len(pcm_data) < MIN_AUDIO_BYTES:
        raise ValueError("Audio too short — need at least 1 second")

    # Calculate duration from PCM size
    bytes_per_sample = BITS_PER_SAMPLE // 8
    num_samples = len(pcm_data) // (bytes_per_sample * CHANNELS)
    duration_ms = int(num_samples / SAMPLE_RATE * 1000)

    # Transcribe (the engine's module is imported here, only for the engine used)
    try:
        transcript = await stt_engines.load(name).transcribe(pcm_data, language=language, region=region)
    except Exception as e:
        raise RuntimeError(f"Transcription failed: {e}") from e

    elapsed_ms = int((time.monotonic() - start) * 1000)
    logger.info(
        "Voice transcription: %dms audio → %d chars in %dms (engine=%s, lang=%s)",
        duration_ms, len(transcript), elapsed_ms, name, language or "-",
    )

    return {
        "transcript": transcript,
        "language": language or ("en-US" if name == "transcribe" else "auto"),
        "duration_ms": duration_ms,
        "engine": name,
    }
