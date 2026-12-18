"""Amazon Transcribe Streaming as a transcription engine (core.stt_engines).

Streams the PCM to Amazon Transcribe in the pinned SwarmAI AWS account (``core.aws_account``;
no account pinned → amazon_transcribe's own credential chain) and returns the final
(non-partial) results joined. The default engine.
"""
from __future__ import annotations

import asyncio

from amazon_transcribe.client import TranscribeStreamingClient
from amazon_transcribe.handlers import TranscriptResultStreamHandler
from amazon_transcribe.model import TranscriptEvent

SAMPLE_RATE = 16000
CHUNK_SIZE = 16 * 1024  # 16KB chunks for streaming

# Transcribe streaming timeout — matches frontend's 60s Axios timeout
TRANSCRIBE_TIMEOUT = 60

DEFAULT_LANGUAGE = "en-US"


class _TranscriptHandler(TranscriptResultStreamHandler):
    """Collects final (non-partial) transcript results."""

    def __init__(self, output_stream):
        super().__init__(output_stream)
        self.segments: list[str] = []

    async def handle_transcript_event(self, transcript_event: TranscriptEvent):
        results = transcript_event.transcript.results
        for result in results:
            if not result.is_partial and result.alternatives:
                self.segments.append(result.alternatives[0].transcript)


async def _transcribe_with_streaming(
    pcm_data: bytes,
    language: str = DEFAULT_LANGUAGE,
    region: str | None = None,
) -> str:
    """Stream PCM audio to Amazon Transcribe and return transcript text.

    Args:
        pcm_data: 16-bit signed LE PCM at 16kHz mono
        language: BCP-47 language code (default en-US)
        region: AWS region (defaults to the voice region, core.voice_synthesize)
    """
    from core import aws_account
    # the pinned SwarmAI account's credentials; None → amazon_transcribe's own chain
    from core.voice_synthesize import voice_region
    client = TranscribeStreamingClient(region=region or voice_region(),
                                       credential_resolver=aws_account.credential_resolver())

    stream = await client.start_stream_transcription(
        language_code=language,
        media_sample_rate_hz=SAMPLE_RATE,
        media_encoding="pcm",
    )

    handler = _TranscriptHandler(stream.output_stream)

    # Feed audio chunks to input stream
    async def _send_audio():
        for offset in range(0, len(pcm_data), CHUNK_SIZE):
            chunk = pcm_data[offset : offset + CHUNK_SIZE]
            await stream.input_stream.send_audio_event(audio_chunk=chunk)
        await stream.input_stream.end_stream()

    # Run sender and handler concurrently with timeout.
    # Without this, a Transcribe network partition hangs the coroutine
    # indefinitely — the 60s frontend timeout fires but the backend
    # coroutine leaks, holding the stream open for hours.
    try:
        await asyncio.wait_for(
            asyncio.gather(_send_audio(), handler.handle_events()),
            timeout=TRANSCRIBE_TIMEOUT,
        )
    except asyncio.TimeoutError:
        raise RuntimeError(
            f"Amazon Transcribe did not respond within {TRANSCRIBE_TIMEOUT}s"
        )

    return " ".join(handler.segments).strip()


class TranscribeEngine:
    name = "transcribe"

    async def transcribe(self, pcm: bytes, *, language: str | None, region: str | None) -> str:
        return await _transcribe_with_streaming(pcm, language=language or DEFAULT_LANGUAGE, region=region)


ENGINE = TranscribeEngine()
