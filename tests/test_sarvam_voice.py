"""Unit tests for B5.2 SarvamVoiceService using mocked HTTP transport."""

import asyncio
import base64
import json

import httpx
import pytest

from app.config import Settings
from app.services.sarvam_voice import (
    MAX_AUDIO_BYTES,
    MAX_TTS_CHARS,
    SarvamConfigError,
    SarvamProviderError,
    SarvamValidationError,
    SarvamVoiceService,
)

SAMPLE_AUDIO = b"RIFF\x24\x00\x00\x00WAVEfmt "
SAMPLE_AUDIO_B64 = base64.b64encode(SAMPLE_AUDIO).decode("ascii")


def _make_settings(api_key: str = "test-sarvam-key") -> Settings:
    return Settings(
        _env_file=None,
        sarvam_api_key=api_key,
        sarvam_stt_model="saarika:v2.5",
        sarvam_tts_model="bulbul:v2",
        sarvam_tts_voice="anushka",
    )


def _run(coro):
    return asyncio.run(coro)


def test_stt_hindi_success() -> None:
    captured: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["url"] = str(request.url)
        captured["has_key"] = request.headers.get("api-subscription-key") == "test-sarvam-key"
        return httpx.Response(
            200,
            json={"transcript": "मेरा AC ठंडा नहीं कर रहा", "language_code": "hi-IN"},
        )

    service = SarvamVoiceService(
        settings=_make_settings(),
        transport=httpx.MockTransport(handler),
        retry_backoff_seconds=0.0,
    )
    res = _run(
        service.transcribe_audio(
            audio_bytes=SAMPLE_AUDIO,
            content_type="audio/wav",
            language_code="hi-IN",
        )
    )
    assert res.transcript == "मेरा AC ठंडा नहीं कर रहा"
    assert res.language_code == "hi-IN"
    assert res.provider == "sarvam"
    assert captured["has_key"] is True
    assert captured["url"] == "https://api.sarvam.ai/speech-to-text"


def test_stt_english_success() -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={"transcript": "Please confirm my washing machine visit", "language_code": "en-IN"},
        )

    service = SarvamVoiceService(
        settings=_make_settings(),
        transport=httpx.MockTransport(handler),
        retry_backoff_seconds=0.0,
    )
    res = _run(
        service.transcribe_audio(
            audio_bytes=SAMPLE_AUDIO,
            content_type="audio/webm;codecs=opus",
            language_code="en-IN",
        )
    )
    assert res.transcript == "Please confirm my washing machine visit"
    assert res.language_code == "en-IN"


def test_stt_hinglish_multilingual_auto_detect() -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={"transcript": "Haan confirm hai, kal 2 baje aana", "language_code": "hi-IN"},
        )

    service = SarvamVoiceService(
        settings=_make_settings(),
        transport=httpx.MockTransport(handler),
        retry_backoff_seconds=0.0,
    )
    res = _run(service.transcribe_audio(audio_bytes=SAMPLE_AUDIO, content_type="audio/webm"))
    assert res.transcript == "Haan confirm hai, kal 2 baje aana"
    assert res.language_code == "hi-IN"


def test_tts_success_and_long_text_truncation() -> None:
    captured_body: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured_body.update(json.loads(request.content.decode("utf-8")))
        return httpx.Response(200, json={"audios": [SAMPLE_AUDIO_B64]})

    service = SarvamVoiceService(
        settings=_make_settings(),
        transport=httpx.MockTransport(handler),
        retry_backoff_seconds=0.0,
    )
    long_text = "Aapki AC booking confirm ho gayi hai. " * 25
    res = _run(service.synthesize_speech(text=long_text, language_code="hinglish"))
    assert res.audio_base64 == SAMPLE_AUDIO_B64
    assert res.content_type == "audio/wav"
    assert res.provider == "sarvam"
    assert len(res.warnings) == 1
    assert captured_body["model"] == "bulbul:v2"
    assert captured_body["speaker"] == "anushka"
    assert captured_body["target_language_code"] == "hi-IN"
    assert len(captured_body["inputs"][0]) <= MAX_TTS_CHARS


def test_invalid_audio_rejected() -> None:
    service = SarvamVoiceService(settings=_make_settings(), retry_backoff_seconds=0.0)

    with pytest.raises(SarvamValidationError, match="empty"):
        _run(service.transcribe_audio(audio_bytes=b"", content_type="audio/wav"))

    with pytest.raises(SarvamValidationError, match="Unsupported"):
        _run(service.transcribe_audio(audio_bytes=SAMPLE_AUDIO, content_type="text/plain"))

    with pytest.raises(SarvamValidationError, match="limit"):
        _run(
            service.transcribe_audio(
                audio_bytes=b"0" * (MAX_AUDIO_BYTES + 1),
                content_type="audio/wav",
            )
        )


def test_empty_transcription_raises_provider_error() -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"transcript": "   ", "language_code": "hi-IN"})

    service = SarvamVoiceService(
        settings=_make_settings(),
        transport=httpx.MockTransport(handler),
        retry_backoff_seconds=0.0,
    )
    with pytest.raises(SarvamProviderError) as exc_info:
        _run(service.transcribe_audio(audio_bytes=SAMPLE_AUDIO, content_type="audio/wav"))
    assert exc_info.value.status_code == 422


def test_missing_api_key_raises_config_error() -> None:
    service = SarvamVoiceService(settings=_make_settings(api_key=""), retry_backoff_seconds=0.0)
    with pytest.raises(SarvamConfigError):
        _run(service.transcribe_audio(audio_bytes=SAMPLE_AUDIO, content_type="audio/wav"))
    with pytest.raises(SarvamConfigError):
        _run(service.synthesize_speech(text="Namaste"))


@pytest.mark.parametrize("status_code", [401, 403])
def test_auth_errors_do_not_retry(status_code: int) -> None:
    calls = 0

    def handler(_request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(status_code, json={"error": "unauthorized"})

    service = SarvamVoiceService(
        settings=_make_settings(),
        transport=httpx.MockTransport(handler),
        retry_backoff_seconds=0.0,
    )
    with pytest.raises(SarvamProviderError):
        _run(service.synthesize_speech(text="Hello"))
    assert calls == 1


@pytest.mark.parametrize("transient_status", [429, 503])
def test_transient_errors_retry_at_most_twice_then_succeed_or_fail(transient_status: int) -> None:
    calls = 0

    def succeed_on_third(_request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        if calls < 3:
            return httpx.Response(transient_status, json={"error": "retry"})
        return httpx.Response(200, json={"audios": [SAMPLE_AUDIO_B64]})

    service = SarvamVoiceService(
        settings=_make_settings(),
        transport=httpx.MockTransport(succeed_on_third),
        retry_backoff_seconds=0.0,
    )
    res = _run(service.synthesize_speech(text="Namaste", language_code="en-IN"))
    assert res.audio_base64 == SAMPLE_AUDIO_B64
    assert calls == 3

    calls = 0

    def always_fail(_request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(transient_status, json={"error": "down"})

    service_fail = SarvamVoiceService(
        settings=_make_settings(),
        transport=httpx.MockTransport(always_fail),
        retry_backoff_seconds=0.0,
    )
    with pytest.raises(SarvamProviderError):
        _run(service_fail.synthesize_speech(text="Namaste"))
    assert calls == 3


def test_timeout_retries_at_most_twice() -> None:
    calls = 0

    def handler(_request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        raise httpx.ReadTimeout("timed out")

    service = SarvamVoiceService(
        settings=_make_settings(),
        transport=httpx.MockTransport(handler),
        retry_backoff_seconds=0.0,
    )
    with pytest.raises(SarvamProviderError) as exc_info:
        _run(service.transcribe_audio(audio_bytes=SAMPLE_AUDIO, content_type="audio/wav"))
    assert calls == 3
    assert exc_info.value.status_code == 504


def test_malformed_provider_responses() -> None:
    def bad_json(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text="not json")

    def bad_tts_payload(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"audios": ["not-valid-base64!!!"]})

    service_bad_json = SarvamVoiceService(
        settings=_make_settings(),
        transport=httpx.MockTransport(bad_json),
        retry_backoff_seconds=0.0,
    )
    with pytest.raises(SarvamProviderError, match="invalid JSON"):
        _run(service_bad_json.transcribe_audio(audio_bytes=SAMPLE_AUDIO, content_type="audio/wav"))

    service_bad_tts = SarvamVoiceService(
        settings=_make_settings(),
        transport=httpx.MockTransport(bad_tts_payload),
        retry_backoff_seconds=0.0,
    )
    with pytest.raises(SarvamProviderError, match="base64"):
        _run(service_bad_tts.synthesize_speech(text="Namaste"))
