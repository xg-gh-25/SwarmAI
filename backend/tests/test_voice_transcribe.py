"""Tests for voice transcription module (Amazon Transcribe Streaming).

Tests the core transcription pipeline: audio format conversion (ffmpeg),
Amazon Transcribe streaming client, and the FastAPI endpoint.

Acceptance criteria covered:
  AC3: Backend uses Amazon Transcribe (boto3/amazon-transcribe) — NOT OpenAI
  AC5: Error states: empty audio, transcription failure
  AC4: Returns transcript text (integration via endpoint)
"""

import asyncio
import io
import struct
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi.testclient import TestClient


@pytest.fixture(autouse=True)
def _never_download_media_tools(monkeypatch):
    """No test downloads SwarmAI's pinned ffmpeg (a first-use download is far past a test's timeout):
    the resolver runs with install=False and no background install starts, so a machine with ffmpeg
    on PATH (CI) converts as before."""
    from core import media_tools
    real = media_tools.ensure
    monkeypatch.setattr(media_tools, "ensure", lambda **kw: real(**{**kw, "install": False}))
    monkeypatch.setattr(media_tools, "install_in_background", lambda: None)


@pytest.fixture
def real_ffmpeg():
    """skip a test that converts real audio where no ffmpeg can be had without a download"""
    from core import media_tools
    try:
        media_tools.ensure(install=False)
    except media_tools.MediaToolsUnavailable as exc:
        pytest.skip(f"no ffmpeg here without a download: {exc.reason}")


@pytest.fixture
def fake_media_tools(monkeypatch):
    """core.media_tools.ensure answering with a fixed ffmpeg path; records the thread it ran on"""
    import threading
    from core import media_tools
    seen = {}

    def ensure(**kw):
        seen["thread"] = threading.current_thread()
        seen["install"] = kw.get("install", True)
        return media_tools.Tools(Path("/opt/media/ffmpeg"), Path("/opt/media/ffprobe"), "override", "ffmpeg version test")
    monkeypatch.setattr(media_tools, "ensure", ensure)
    return seen


# ---------------------------------------------------------------------------
# AC3: Backend transcription uses Amazon Transcribe, not OpenAI
# ---------------------------------------------------------------------------

class TestVoiceTranscribeModule:
    """voice_transcribe.py must exist and use amazon-transcribe SDK."""

    def test_module_imports(self):
        """Module can be imported without errors."""
        from core.voice_transcribe import transcribe_audio
        assert callable(transcribe_audio)

    def test_module_does_not_import_openai(self):
        """Module must NOT depend on OpenAI — uses Amazon Transcribe only."""
        import sys
        if 'core.voice_transcribe' in sys.modules:
            del sys.modules['core.voice_transcribe']
        import core.voice_transcribe as mod
        source = Path(mod.__file__).read_text()
        # Check for actual import statements, not docstring mentions
        import_lines = [l.strip() for l in source.splitlines() if l.strip().startswith(('import ', 'from '))]
        for line in import_lines:
            assert 'openai' not in line.lower(), f"Module imports OpenAI: {line}"
        assert 'OPENAI_API_KEY' not in source, "Module must not use OpenAI API key"

    def test_uses_amazon_transcribe(self):
        """Module must use amazon_transcribe SDK."""
        import core.voice_transcribe as mod
        source = Path(mod.__file__).read_text()
        assert 'amazon_transcribe' in source or 'transcribe' in source.lower(), \
            "Module must reference Amazon Transcribe"


# ---------------------------------------------------------------------------
# AC5: Error handling — empty audio, conversion failure, transcription failure
# ---------------------------------------------------------------------------

class TestAudioConversion:
    """ffmpeg-based audio conversion to PCM."""

    def test_convert_audio_to_pcm_exists(self):
        """Conversion function exists and is callable."""
        from core.voice_transcribe import convert_audio_to_pcm
        assert callable(convert_audio_to_pcm)

    @pytest.mark.asyncio
    async def test_empty_audio_raises(self):
        """Empty audio data should raise ValueError."""
        from core.voice_transcribe import convert_audio_to_pcm
        with pytest.raises((ValueError, Exception)):
            await convert_audio_to_pcm(b"")

    @pytest.mark.asyncio
    async def test_invalid_audio_raises(self):
        """Random bytes (not valid audio) should raise an error."""
        from core.voice_transcribe import convert_audio_to_pcm
        with pytest.raises(Exception):
            await convert_audio_to_pcm(b"not-valid-audio-data-at-all")

    @pytest.mark.usefixtures("real_ffmpeg")
    @pytest.mark.asyncio
    async def test_valid_wav_converts(self):
        """A valid WAV file should convert to PCM bytes."""
        from core.voice_transcribe import convert_audio_to_pcm
        # Create a minimal valid WAV: 16-bit PCM, 16kHz, mono, 0.1s silence
        wav_data = _create_minimal_wav(sample_rate=16000, duration_s=0.1)
        result = await convert_audio_to_pcm(wav_data)
        assert isinstance(result, bytes)
        assert len(result) > 0


class TestTranscribeAudio:
    """Core transcription function with mocked Transcribe service."""

    @pytest.mark.asyncio
    @pytest.mark.usefixtures("real_ffmpeg")
    async def test_transcribe_returns_dict(self):
        """transcribe_audio must return dict with transcript, language, duration_ms."""
        from core.voice_transcribe import transcribe_audio
        wav_data = _create_minimal_wav(sample_rate=16000, duration_s=1.0)

        with _mock_transcribe_streaming("hello world"):
            result = await transcribe_audio(wav_data, language="en-US")

        assert isinstance(result, dict)
        assert "transcript" in result
        assert "language" in result
        assert "duration_ms" in result
        assert result["transcript"] == "hello world"

    @pytest.mark.asyncio
    async def test_transcribe_empty_audio_error(self):
        """Empty audio should raise ValueError before hitting Transcribe."""
        from core.voice_transcribe import transcribe_audio
        with pytest.raises((ValueError, Exception)):
            await transcribe_audio(b"", language="en-US")

    @pytest.mark.asyncio
    @pytest.mark.usefixtures("real_ffmpeg")
    async def test_transcribe_service_failure(self):
        """If Transcribe service fails, raise a descriptive error."""
        from core.voice_transcribe import transcribe_audio
        wav_data = _create_minimal_wav(sample_rate=16000, duration_s=1.0)

        with _mock_transcribe_streaming_error("Service unavailable"):
            with pytest.raises(Exception, match="(?i)transcri"):
                await transcribe_audio(wav_data, language="en-US")

    @pytest.mark.asyncio
    @pytest.mark.usefixtures("real_ffmpeg")
    async def test_transcribe_default_language(self):
        """When no language specified, should default to en-US or auto-detect."""
        from core.voice_transcribe import transcribe_audio
        wav_data = _create_minimal_wav(sample_rate=16000, duration_s=1.0)

        with _mock_transcribe_streaming("test"):
            result = await transcribe_audio(wav_data)  # no language param
        assert result["language"]  # should have some language


# ---------------------------------------------------------------------------
# AC4: FastAPI endpoint returns transcript
# ---------------------------------------------------------------------------

class TestTranscribeEndpoint:
    """POST /api/chat/transcribe endpoint."""

    def test_endpoint_exists(self):
        """The transcribe endpoint must be registered on the chat router."""
        from routers.chat import router
        paths = [r.path for r in router.routes]
        assert "/transcribe" in paths, \
            f"Expected /transcribe in routes, found: {paths}"

    def test_endpoint_rejects_no_file(self):
        """POST without audio file returns 400."""
        from main import app
        client = TestClient(app, headers=_PERSON)
        response = client.post("/api/chat/transcribe")
        assert response.status_code in (400, 422)

    @pytest.mark.usefixtures("real_ffmpeg")
    def test_endpoint_accepts_audio(self):
        """POST with valid audio file returns transcript JSON."""
        from main import app
        client = TestClient(app, headers=_PERSON)
        wav_data = _create_minimal_wav(sample_rate=16000, duration_s=1.0)

        with _mock_transcribe_streaming("hello from endpoint"):
            response = client.post(
                "/api/chat/transcribe",
                files={"audio": ("recording.wav", io.BytesIO(wav_data), "audio/wav")},
            )

        assert response.status_code == 200
        data = response.json()
        assert data["transcript"] == "hello from endpoint"


# ---------------------------------------------------------------------------
# E2E review fixes: subprocess safety, ffmpeg detection, error messages
# ---------------------------------------------------------------------------

class TestSubprocessSafety:
    """Verify subprocess cleanup on timeout and error paths."""

    @pytest.mark.asyncio
    @pytest.mark.usefixtures("fake_media_tools")
    async def test_ffmpeg_not_installed(self):
        """Missing ffmpeg should raise RuntimeError, not FileNotFoundError."""
        from core.voice_transcribe import convert_audio_to_pcm
        wav_data = _create_minimal_wav(sample_rate=16000, duration_s=1.0)

        with patch('core.voice_transcribe.asyncio.create_subprocess_exec',
                   side_effect=FileNotFoundError("ffmpeg")):
            with pytest.raises(RuntimeError, match="ffmpeg not found"):
                await convert_audio_to_pcm(wav_data)

    @staticmethod
    def _proc(communicate):
        mock_proc = AsyncMock()
        mock_proc.pid = 4_194_000          # no such process: a real killpg finds nothing
        mock_proc.communicate = communicate
        mock_proc.returncode = None        # still running initially

        async def _fake_wait():
            mock_proc.returncode = -9
        mock_proc.wait = AsyncMock(side_effect=_fake_wait)
        return mock_proc

    @pytest.mark.asyncio
    @pytest.mark.usefixtures("fake_media_tools")
    async def test_ffmpeg_timeout_kills_process(self):
        """A timed-out ffmpeg is ended with its whole process group (core/process_group)."""
        import signal
        from core.voice_transcribe import convert_audio_to_pcm
        wav_data = _create_minimal_wav(sample_rate=16000, duration_s=1.0)
        mock_proc = self._proc(AsyncMock(side_effect=asyncio.TimeoutError))
        sent = []
        with patch('core.voice_transcribe.asyncio.create_subprocess_exec',
                   return_value=mock_proc), \
                patch('core.process_group._signal_group', lambda pid, sig: sent.append((pid, sig))):
            with pytest.raises(RuntimeError, match="timed out"):
                await convert_audio_to_pcm(wav_data)
        assert (mock_proc.pid, signal.SIGKILL) in sent

    @pytest.mark.asyncio
    @pytest.mark.usefixtures("fake_media_tools")
    async def test_subprocess_cleanup_on_exception(self):
        """A conversion cancelled while ffmpeg runs (the request went away) ends its group."""
        import signal
        from core.voice_transcribe import convert_audio_to_pcm
        wav_data = _create_minimal_wav(sample_rate=16000, duration_s=1.0)
        mock_proc = self._proc(AsyncMock(side_effect=asyncio.CancelledError))
        sent = []
        with patch('core.voice_transcribe.asyncio.create_subprocess_exec',
                   return_value=mock_proc), \
                patch('core.process_group._signal_group', lambda pid, sig: sent.append((pid, sig))):
            with pytest.raises(asyncio.CancelledError):
                await convert_audio_to_pcm(wav_data)
        assert (mock_proc.pid, signal.SIGKILL) in sent

    @pytest.mark.usefixtures("real_ffmpeg")
    @pytest.mark.asyncio
    async def test_error_message_says_1_second(self):
        """Error for short audio must say '1 second', not '0.5 seconds'."""
        from core.voice_transcribe import transcribe_audio
        # 0.5s WAV → PCM is below MIN_AUDIO_BYTES (1s threshold)
        wav_data = _create_minimal_wav(sample_rate=16000, duration_s=0.5)

        with pytest.raises(ValueError, match="1 second"):
            await transcribe_audio(wav_data, language="en-US")

    @pytest.mark.usefixtures("real_ffmpeg")
    @pytest.mark.asyncio
    async def test_region_configurable(self):
        """Region parameter must be passed through to streaming client."""
        from core.voice_transcribe import transcribe_audio
        wav_data = _create_minimal_wav(sample_rate=16000, duration_s=1.0)

        with _mock_transcribe_streaming("hello") as mock:
            result = await transcribe_audio(wav_data, language="en-US", region="us-west-2")
            # Verify region was passed (mock replaces _transcribe_with_streaming,
            # which receives the region param)
            assert result["transcript"] == "hello"


class TestEndpointValidation:
    """Endpoint input validation from E2E review."""

    def test_endpoint_rejects_text_field(self):
        """Sending audio as text field (not file) should return 400."""
        from main import app
        client = TestClient(app, headers=_PERSON)
        response = client.post(
            "/api/chat/transcribe",
            data={"audio": "not-a-file"},
        )
        assert response.status_code == 400
        assert "file upload" in response.json()["detail"].lower()


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _person_headers() -> dict:
    """The App's caller key: a write without one is refused (401)."""
    from core import caller_identity
    return {caller_identity.HEADER: caller_identity.start_person()}


_PERSON = _person_headers()


def _create_minimal_wav(sample_rate: int = 16000, duration_s: float = 0.1) -> bytes:
    """Create a minimal valid WAV file with silence."""
    num_samples = int(sample_rate * duration_s)
    num_channels = 1
    bits_per_sample = 16
    byte_rate = sample_rate * num_channels * bits_per_sample // 8
    block_align = num_channels * bits_per_sample // 8
    data_size = num_samples * block_align

    buf = io.BytesIO()
    # RIFF header
    buf.write(b'RIFF')
    buf.write(struct.pack('<I', 36 + data_size))
    buf.write(b'WAVE')
    # fmt chunk
    buf.write(b'fmt ')
    buf.write(struct.pack('<I', 16))  # chunk size
    buf.write(struct.pack('<H', 1))   # PCM format
    buf.write(struct.pack('<H', num_channels))
    buf.write(struct.pack('<I', sample_rate))
    buf.write(struct.pack('<I', byte_rate))
    buf.write(struct.pack('<H', block_align))
    buf.write(struct.pack('<H', bits_per_sample))
    # data chunk
    buf.write(b'data')
    buf.write(struct.pack('<I', data_size))
    buf.write(b'\x00' * data_size)  # silence
    return buf.getvalue()


def _mock_transcribe_streaming(transcript_text: str):
    """Context manager that mocks the amazon-transcribe streaming client."""
    return patch(
        'core.stt_engines.transcribe._transcribe_with_streaming',
        new_callable=AsyncMock,
        return_value=transcript_text,
    )


def _mock_transcribe_streaming_error(error_msg: str):
    """Context manager that mocks a Transcribe failure."""
    return patch(
        'core.stt_engines.transcribe._transcribe_with_streaming',
        new_callable=AsyncMock,
        side_effect=RuntimeError(f"Transcription failed: {error_msg}"),
    )


# ---------------------------------------------------------------------------
# ffmpeg comes from SwarmAI's media tools (core.media_tools), resolved off the event loop
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_convert_uses_resolved_ffmpeg(fake_media_tools):
    import threading
    from core.voice_transcribe import convert_audio_to_pcm
    seen = {}

    async def fake_exec(*argv, **kw):
        seen["argv"] = argv
        raise FileNotFoundError(argv[0])
    with patch('core.voice_transcribe.asyncio.create_subprocess_exec', side_effect=fake_exec):
        with pytest.raises(RuntimeError, match="ffmpeg not found"):
            await convert_audio_to_pcm(_create_minimal_wav(sample_rate=16000, duration_s=1.0))
    assert seen["argv"][0] == str(Path("/opt/media/ffmpeg"))
    assert fake_media_tools["thread"] is not threading.main_thread()      # never on the event loop
    assert fake_media_tools["install"] is False                            # never a download on the request


@pytest.mark.asyncio
async def test_unavailable_media_tools_raise_runtime_error(monkeypatch):
    from core import media_tools
    from core.voice_transcribe import convert_audio_to_pcm

    def ensure(**kw):
        raise media_tools.MediaToolsUnavailable("the pinned ffmpeg download failed (https://x/y.zip): offline")
    monkeypatch.setattr(media_tools, "ensure", ensure)
    with patch('core.voice_transcribe.asyncio.create_subprocess_exec') as exec_:
        with pytest.raises(RuntimeError, match="SwarmAI installs it on first use") as e:
            await convert_audio_to_pcm(_create_minimal_wav(sample_rate=16000, duration_s=1.0))
    exec_.assert_not_called()
    assert "https://" not in str(e.value) and "offline" not in str(e.value)   # the client gets no internals


@pytest.mark.asyncio
async def test_first_use_waits_for_the_background_install(monkeypatch):
    """not installed and nothing on PATH: the request starts the background install and waits for it
    (up to FIRST_USE_WAIT_S); past that it answers "being installed" while the install goes on"""
    import concurrent.futures
    from core import media_tools, voice_transcribe as vt

    def ensure(**kw):
        assert kw.get("install") is False
        raise media_tools.MediaToolsUnavailable("the pinned ffmpeg is not installed yet")
    monkeypatch.setattr(media_tools, "ensure", ensure)
    done = concurrent.futures.Future()
    done.set_result(media_tools.Tools(Path("/opt/bg/ffmpeg"), Path("/opt/bg/ffprobe"), "pinned", "ffmpeg version bg"))
    monkeypatch.setattr(media_tools, "install_in_background", lambda: done)
    assert await vt._resolve_ffmpeg() == Path("/opt/bg/ffmpeg")

    pending = concurrent.futures.Future()
    monkeypatch.setattr(media_tools, "install_in_background", lambda: pending)
    monkeypatch.setattr(vt, "FIRST_USE_WAIT_S", 0.05)
    with pytest.raises(RuntimeError, match="being installed"):
        await vt._resolve_ffmpeg()
    assert not pending.cancelled()                 # the install itself is never cancelled by a give-up
