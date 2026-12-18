"""Voice synthesis API routes.

Endpoints:
    POST /api/voice/synthesize — Text to speech via Amazon Polly (returns MP3)
    GET  /api/voice/voices     — List available TTS voices per language
    GET  /api/voice/session    — The fixed Voice session's id (core/voice_session), or null
    PUT  /api/voice/session    — Record the Voice session the desktop made on first use (the person only)
    GET  /api/voice/engines    — The transcription engines and which one the setting selects

Rate limited: synthesize is capped at 120 requests/minute to prevent Polly cost runaway.
"""

import logging
import time
from collections import deque

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel, Field

from core import stt_engines, voice_session
from core.caller_policy import person_only

from core.voice_synthesize import (
    MAX_TEXT_LENGTH,
    VOICE_MAP,
    synthesize_speech,
)

logger = logging.getLogger(__name__)

router = APIRouter()

# In-memory sliding window rate limiter for synthesize endpoint.
# 120 requests per 60 seconds — high enough for sustained voice conversation
# (20-sentence response = 20 calls in ~30s) while still capping runaway loops.
_RATE_LIMIT_MAX = 120
_RATE_LIMIT_WINDOW = 60.0
_request_timestamps: deque[float] = deque()


class SynthesizeRequest(BaseModel):
    """Request body for text-to-speech synthesis."""

    text: str = Field(..., min_length=1, max_length=MAX_TEXT_LENGTH, description="Text to synthesize (max 3000 chars)")
    language: str = Field(default="en-US", pattern=r"^[a-z]{2}(-[A-Z]{2})?$", description="BCP-47 language code (e.g., en-US, zh-CN)")
    voice_id: str | None = Field(default=None, pattern=r"^[A-Za-z]{2,20}$", description="Polly voice ID (letters only, e.g., Matthew, Zhiyu)")


@router.post("/synthesize")
async def synthesize(request: SynthesizeRequest):
    """Convert text to speech. Returns MP3 audio.

    Accepts JSON body with text, optional language and voice_id.
    Returns raw MP3 bytes with audio/mpeg content type.

    Rate limited to 120 requests/minute to cap Polly costs.
    """
    # Sliding window rate limit
    now = time.monotonic()
    while _request_timestamps and _request_timestamps[0] < now - _RATE_LIMIT_WINDOW:
        _request_timestamps.popleft()
    if len(_request_timestamps) >= _RATE_LIMIT_MAX:
        raise HTTPException(status_code=429, detail="Rate limit exceeded — max 120 TTS requests/minute")
    _request_timestamps.append(now)

    try:
        audio = await synthesize_speech(
            text=request.text,
            voice_id=request.voice_id,
            language=request.language,
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except RuntimeError as e:
        logger.error("TTS synthesis failed: %s", e)
        raise HTTPException(status_code=502, detail=str(e))

    return Response(
        content=audio,
        media_type="audio/mpeg",
        headers={"Content-Disposition": "inline"},
    )


@router.get("/voices")
async def list_voices():
    """Return available TTS voices per language.

    Returns a mapping of BCP-47 language codes to [voice_id, engine] pairs.
    (polly_language_code is internal — not exposed to frontend.)
    """
    return {
        "voices": {
            lang: [vid, engine]
            for lang, (vid, engine, _plc) in VOICE_MAP.items()
        }
    }


class VoiceSessionRequest(BaseModel):
    """The session the desktop's voice entry made for its first transcript."""

    session_id: str = Field(..., min_length=1, max_length=128)


@router.get("/session")
async def get_voice_session():
    """The fixed Voice session every push-to-talk transcript is sent to; null before the first."""
    return {"session_id": await voice_session.get_session_id()}


@router.put("/session", dependencies=[Depends(person_only("choosing the Voice session"))])
async def put_voice_session(body: VoiceSessionRequest):
    try:
        return {"session_id": await voice_session.set_session_id(body.session_id)}
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))


@router.get("/engines")
async def list_engines():
    """The transcription engines and the selected one (the setting ``voice_stt_engine``)."""
    return {"engines": list(stt_engines.ENGINES), "selected": stt_engines.selected_engine_name(),
            "default": stt_engines.DEFAULT_ENGINE}
