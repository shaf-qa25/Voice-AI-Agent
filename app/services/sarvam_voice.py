"""Async Sarvam AI Speech-to-Text (STT) and Text-to-Speech (TTS) service."""

import asyncio
import logging
import re
from typing import Any

import httpx

from app.config import Settings, get_settings
from app.schemas.voice import SttTranscriptResponse, TtsAudioResponse

logger = logging.getLogger("shramii.services.sarvam_voice")

SARVAM_STT_URL = "https://api.sarvam.ai/speech-to-text"
SARVAM_TTS_URL = "https://api.sarvam.ai/text-to-speech"

MAX_AUDIO_BYTES = 10 * 1024 * 1024  # 10 MB
MAX_TTS_CHARS = 500
MAX_RETRIES = 2  # At most 2 retries after the initial attempt (3 total attempts)

ALLOWED_AUDIO_TYPES: dict[str, str] = {
    "audio/webm": "audio.webm",
    "audio/wav": "audio.wav",
    "audio/x-wav": "audio.wav",
    "audio/wave": "audio.wav",
    "audio/mpeg": "audio.mp3",
    "audio/mp3": "audio.mp3",
    "audio/ogg": "audio.ogg",
    "audio/mp4": "audio.m4a",
    "audio/m4a": "audio.m4a",
    "audio/x-m4a": "audio.m4a",
    "audio/flac": "audio.flac",
}

_MARKDOWN_CLEAN_RE = re.compile(r"[`*_#>]+")
_WHITESPACE_RE = re.compile(r"\s+")


class SarvamVoiceError(Exception):
    """Base safe application error raised by SarvamVoiceService."""

    def __init__(self, message: str, *, status_code: int = 502) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code


class SarvamConfigError(SarvamVoiceError):
    """Raised when Sarvam API credentials are missing or not configured."""

    def __init__(self, message: str = "Sarvam voice service is not configured.") -> None:
        super().__init__(message, status_code=503)


class SarvamValidationError(SarvamVoiceError):
    """Raised when input audio or text fails local validation."""

    def __init__(self, message: str) -> None:
        super().__init__(message, status_code=400)


class SarvamProviderError(SarvamVoiceError):
    """Raised when Sarvam API returns an error, timeout, or malformed payload."""


def _normalize_mime_type(content_type: str | None) -> str:
    if not content_type:
        return ""
    # Strip codec params such as "audio/webm;codecs=opus"
    return content_type.split(";", 1)[0].strip().lower()


def _normalize_tts_text(raw_text: str) -> tuple[str, list[str]]:
    cleaned = _MARKDOWN_CLEAN_RE.sub(" ", raw_text or "")
    cleaned = _WHITESPACE_RE.sub(" ", cleaned).strip()
    if not cleaned:
        raise SarvamValidationError("Text for speech synthesis must not be blank.")

    warnings: list[str] = []
    if len(cleaned) > MAX_TTS_CHARS:
        cleaned = cleaned[:MAX_TTS_CHARS].rsplit(" ", 1)[0].strip() or cleaned[:MAX_TTS_CHARS]
        warnings.append(f"Speech text was truncated to {MAX_TTS_CHARS} characters for synthesis.")
    return cleaned, warnings


def _normalize_stt_language(language_code: str | None) -> str:
    if not language_code:
        return "unknown"
    cleaned = language_code.strip()
    return cleaned or "unknown"


def _normalize_tts_language(language_code: str | None) -> str:
    if not language_code:
        return "hi-IN"
    cleaned = language_code.strip()
    lower = cleaned.lower()
    if lower in ("hi", "hindi", "hinglish", "hi-in"):
        return "hi-IN"
    if lower in ("en", "english", "en-in"):
        return "en-IN"
    return cleaned


def _is_retryable_status(status_code: int) -> bool:
    return status_code == 429 or 500 <= status_code <= 599


class SarvamVoiceService:
    """Independent async client for Sarvam AI STT and TTS endpoints."""

    def __init__(
        self,
        *,
        settings: Settings | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
        timeout: httpx.Timeout | None = None,
        retry_backoff_seconds: float = 0.25,
    ) -> None:
        self._settings = settings
        self._transport = transport
        self._timeout = timeout or httpx.Timeout(connect=5.0, read=25.0, write=15.0, pool=5.0)
        self._retry_backoff_seconds = max(0.0, retry_backoff_seconds)

    def _get_settings(self) -> Settings:
        return self._settings if self._settings is not None else get_settings()

    def _require_api_key(self) -> tuple[Settings, str]:
        settings = self._get_settings()
        api_key = settings.sarvam_api_key.strip() if settings.sarvam_api_key else ""
        if not api_key:
            raise SarvamConfigError("Sarvam API key is not configured.")
        return settings, api_key

    async def _request_with_retries(
        self,
        *,
        url: str,
        api_key: str,
        operation: str,
        json_payload: dict[str, Any] | None = None,
        files: dict[str, Any] | None = None,
        data: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        headers = {"api-subscription-key": api_key}
        attempts = MAX_RETRIES + 1

        async with httpx.AsyncClient(timeout=self._timeout, transport=self._transport) as client:
            for attempt in range(attempts):
                try:
                    response = await client.post(
                        url,
                        headers=headers,
                        json=json_payload,
                        files=files,
                        data=data,
                    )
                except httpx.TimeoutException as exc:
                    logger.warning(
                        "Sarvam %s timeout on attempt %d/%d (%s).",
                        operation,
                        attempt + 1,
                        attempts,
                        type(exc).__name__,
                    )
                    if attempt < MAX_RETRIES:
                        await asyncio.sleep(self._retry_backoff_seconds * (2**attempt))
                        continue
                    raise SarvamProviderError(
                        f"Sarvam {operation} request timed out.",
                        status_code=504,
                    ) from None
                except httpx.RequestError as exc:
                    logger.warning(
                        "Sarvam %s network error on attempt %d/%d (%s).",
                        operation,
                        attempt + 1,
                        attempts,
                        type(exc).__name__,
                    )
                    if attempt < MAX_RETRIES:
                        await asyncio.sleep(self._retry_backoff_seconds * (2**attempt))
                        continue
                    raise SarvamProviderError(
                        f"Sarvam {operation} network error.",
                        status_code=502,
                    ) from None

                status = response.status_code
                if 200 <= status < 300:
                    try:
                        payload = response.json()
                    except ValueError:
                        raise SarvamProviderError(
                            f"Sarvam {operation} returned invalid JSON.",
                            status_code=502,
                        ) from None
                    if not isinstance(payload, dict):
                        raise SarvamProviderError(
                            f"Sarvam {operation} returned unexpected payload format.",
                            status_code=502,
                        )
                    return payload

                if _is_retryable_status(status):
                    logger.warning(
                        "Sarvam %s transient HTTP %d on attempt %d/%d.",
                        operation,
                        status,
                        attempt + 1,
                        attempts,
                    )
                    if attempt < MAX_RETRIES:
                        await asyncio.sleep(self._retry_backoff_seconds * (2**attempt))
                        continue
                    raise SarvamProviderError(
                        f"Sarvam {operation} temporarily unavailable (HTTP {status}).",
                        status_code=503 if status in (429, 503) else 502,
                    )

                if status in (401, 403):
                    logger.error("Sarvam %s authentication failed (HTTP %d).", operation, status)
                    raise SarvamProviderError(
                        f"Sarvam {operation} authentication failed.",
                        status_code=502,
                    )

                logger.error("Sarvam %s rejected request (HTTP %d).", operation, status)
                raise SarvamProviderError(
                    f"Sarvam {operation} request failed (HTTP {status}).",
                    status_code=400 if status == 400 else 502,
                )

        raise SarvamProviderError(f"Sarvam {operation} failed after retries.", status_code=502)

    async def transcribe_audio(
        self,
        *,
        audio_bytes: bytes,
        content_type: str,
        language_code: str | None = None,
        filename: str | None = None,
    ) -> SttTranscriptResponse:
        """Transcribe customer audio into Hindi, English, or Hinglish text."""
        if not audio_bytes:
            raise SarvamValidationError("Audio payload is empty.")
        if len(audio_bytes) > MAX_AUDIO_BYTES:
            raise SarvamValidationError(
                f"Audio file exceeds the {MAX_AUDIO_BYTES // (1024 * 1024)} MB limit."
            )

        mime = _normalize_mime_type(content_type)
        default_filename = ALLOWED_AUDIO_TYPES.get(mime)
        if not default_filename:
            raise SarvamValidationError(
                f"Unsupported audio format: {content_type!r}."
            )

        settings, api_key = self._require_api_key()
        requested_lang = _normalize_stt_language(language_code)
        upload_name = filename.strip() if filename and filename.strip() else default_filename

        payload = await self._request_with_retries(
            url=SARVAM_STT_URL,
            api_key=api_key,
            operation="STT",
            files={"file": (upload_name, audio_bytes, mime)},
            data={
                "model": settings.sarvam_stt_model,
                "language_code": requested_lang,
            },
        )

        raw_transcript = payload.get("transcript")
        if not isinstance(raw_transcript, str) or not raw_transcript.strip():
            raise SarvamProviderError(
                "No speech could be transcribed from the audio.",
                status_code=422,
            )

        detected_lang = payload.get("language_code")
        final_lang = (
            detected_lang.strip()
            if isinstance(detected_lang, str) and detected_lang.strip()
            else requested_lang
        )

        return SttTranscriptResponse(
            transcript=raw_transcript.strip(),
            language_code=final_lang,
            provider="sarvam",
            warnings=[],
        )

    async def synthesize_speech(
        self,
        *,
        text: str,
        language_code: str | None = None,
    ) -> TtsAudioResponse:
        """Synthesize Hindi or English speech audio from response text."""
        sanitized, warnings = _normalize_tts_text(text)
        settings, api_key = self._require_api_key()
        target_lang = _normalize_tts_language(language_code)

        payload = await self._request_with_retries(
            url=SARVAM_TTS_URL,
            api_key=api_key,
            operation="TTS",
            json_payload={
                "inputs": [sanitized],
                "target_language_code": target_lang,
                "speaker": settings.sarvam_tts_voice,
                "model": settings.sarvam_tts_model,
            },
        )

        audios = payload.get("audios")
        if not isinstance(audios, list) or not audios or not isinstance(audios[0], str):
            raise SarvamProviderError(
                "Sarvam TTS returned an invalid audio response.",
                status_code=502,
            )

        try:
            return TtsAudioResponse(
                audio_base64=audios[0],
                content_type="audio/wav",
                provider="sarvam",
                warnings=warnings,
            )
        except ValueError as exc:
            raise SarvamProviderError(
                "Sarvam TTS returned malformed base64 audio.",
                status_code=502,
            ) from exc
