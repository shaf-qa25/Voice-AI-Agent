"""Pydantic schemas for Sarvam STT/TTS voice integration and v2 voice turns."""

import base64
import binascii
import re
from typing import Literal

from pydantic import BaseModel, Field, field_validator, model_validator

from app.api.workflow_v2 import WorkflowV2TurnResponse

VoiceProvider = Literal["sarvam", "browser_fallback"]
_AUDIO_MIME_RE = re.compile(r"^audio/[a-zA-Z0-9.+-]+$")


class SttTranscriptResponse(BaseModel):
    """Structured speech-to-text transcription response."""

    transcript: str = Field(..., min_length=1, description="Transcribed customer speech.")
    language_code: str = Field(
        default="unknown",
        min_length=2,
        max_length=20,
        description="Detected or requested BCP-47 language code (e.g., hi-IN, en-IN, unknown).",
    )
    provider: VoiceProvider = Field(default="sarvam")
    warnings: list[str] = Field(default_factory=list)

    @field_validator("transcript", "language_code", mode="before")
    @classmethod
    def _strip_required_strings(cls, value: object) -> object:
        if isinstance(value, str):
            cleaned = value.strip()
            if not cleaned:
                raise ValueError("Field must not be blank.")
            return cleaned
        return value


class TtsRequest(BaseModel):
    """Input payload for synthesizing speech from workflow text."""

    text: str = Field(..., min_length=1, max_length=2500)
    language_code: str | None = Field(
        default=None,
        max_length=20,
        description="Optional BCP-47 language code (e.g., hi-IN, en-IN).",
    )

    @field_validator("text", mode="before")
    @classmethod
    def _strip_text(cls, value: object) -> object:
        if isinstance(value, str):
            cleaned = value.strip()
            if not cleaned:
                raise ValueError("text must not be blank.")
            return cleaned
        return value

    @field_validator("language_code", mode="before")
    @classmethod
    def _strip_optional_language(cls, value: object) -> object:
        if isinstance(value, str):
            cleaned = value.strip()
            return cleaned or None
        return value


class TtsAudioResponse(BaseModel):
    """Synthesized speech audio payload returned to the frontend."""

    audio_base64: str = Field(..., min_length=1, description="Base64-encoded audio bytes.")
    content_type: str = Field(
        default="audio/wav",
        min_length=6,
        max_length=80,
        description="MIME type of the synthesized audio (must start with 'audio/').",
    )
    provider: VoiceProvider = Field(default="sarvam")
    warnings: list[str] = Field(default_factory=list)

    @field_validator("content_type", mode="before")
    @classmethod
    def _validate_content_type(cls, value: object) -> object:
        if not isinstance(value, str):
            return value
        cleaned = value.strip().lower()
        if not _AUDIO_MIME_RE.match(cleaned):
            raise ValueError(f"Invalid audio content_type: {value!r}. Expected 'audio/*'.")
        return cleaned

    @field_validator("audio_base64", mode="before")
    @classmethod
    def _validate_audio_base64(cls, value: object) -> object:
        if not isinstance(value, str):
            return value
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("audio_base64 must not be blank.")
        try:
            decoded = base64.b64decode(cleaned, validate=True)
        except (binascii.Error, ValueError) as exc:
            raise ValueError("audio_base64 must be valid base64-encoded content.") from exc
        if not decoded:
            raise ValueError("audio_base64 must decode to non-empty bytes.")
        return cleaned


class VoiceTurnResponse(BaseModel):
    """Combined STT + LangGraph v2 workflow + optional TTS response."""

    transcript: str = Field(..., min_length=1)
    language_code: str = Field(default="unknown", min_length=2, max_length=20)
    workflow_response: WorkflowV2TurnResponse
    audio: TtsAudioResponse | None = None
    tts_available: bool = False
    warnings: list[str] = Field(default_factory=list)

    @field_validator("transcript", "language_code", mode="before")
    @classmethod
    def _strip_required_strings(cls, value: object) -> object:
        if isinstance(value, str):
            cleaned = value.strip()
            if not cleaned:
                raise ValueError("Field must not be blank.")
            return cleaned
        return value

    @model_validator(mode="after")
    def _validate_tts_consistency(self) -> "VoiceTurnResponse":
        if self.tts_available and self.audio is None:
            raise ValueError("audio must be provided when tts_available is True.")
        if not self.tts_available and self.audio is not None:
            raise ValueError("tts_available must be True when audio is provided.")
        return self
