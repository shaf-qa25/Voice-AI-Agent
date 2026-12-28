"""FastAPI tests for B5.4 voice endpoints (mocked Sarvam & workflow, zero live calls)."""

import asyncio
import base64
from io import BytesIO
from unittest.mock import AsyncMock, MagicMock

from fastapi import FastAPI, UploadFile
from fastapi.testclient import TestClient
from sqlalchemy.exc import OperationalError

from app.api.router import api_router
from app.api.voice import _read_audio_upload, get_sarvam_voice_service
from app.api.workflow_v2 import get_v2_workflow
from app.schemas.voice import SttTranscriptResponse, TtsAudioResponse
from app.services.sarvam_voice import (
    MAX_AUDIO_BYTES,
    SarvamConfigError,
    SarvamProviderError,
)

SAMPLE_AUDIO = b"RIFF\x24\x00\x00\x00WAVEfmt "
SAMPLE_AUDIO_B64 = base64.b64encode(SAMPLE_AUDIO).decode("ascii")


def _make_app(sarvam_mock=None, workflow_mock=None) -> TestClient:
    app = FastAPI()
    app.include_router(api_router)
    if sarvam_mock is not None:
        app.dependency_overrides[get_sarvam_voice_service] = lambda: sarvam_mock
    if workflow_mock is not None:
        app.dependency_overrides[get_v2_workflow] = lambda: workflow_mock
    return TestClient(app)


def _mock_sarvam() -> MagicMock:
    svc = MagicMock()
    svc.transcribe_audio = AsyncMock(
        return_value=SttTranscriptResponse(
            transcript="Haan confirm hai",
            language_code="hi-IN",
            provider="sarvam",
        )
    )
    svc.synthesize_speech = AsyncMock(
        return_value=TtsAudioResponse(
            audio_base64=SAMPLE_AUDIO_B64,
            content_type="audio/wav",
            provider="sarvam",
        )
    )
    return svc


def _mock_workflow() -> MagicMock:
    wf = MagicMock()
    wf.run_turn.return_value = {
        "current_stage": "detail",
        "status": "awaiting_input",
        "awaiting_customer_input": True,
        "dnc_requested": False,
        "urgency_flag": False,
        "requires_human_review": False,
        "escalation_reason": None,
        "response_message": "Thank you for confirming your booking.",
        "calling_result": {"final_outcome": "confirmed"},
        "detail_result": None,
        "decision_result": None,
        "warnings": [],
    }
    return wf


def test_stt_endpoint_success() -> None:
    sarvam = _mock_sarvam()
    client = _make_app(sarvam_mock=sarvam)
    resp = client.post(
        "/api/voice/stt",
        files={"file": ("sample.wav", SAMPLE_AUDIO, "audio/wav")},
        data={"language_code": "hi-IN"},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["transcript"] == "Haan confirm hai"
    assert body["language_code"] == "hi-IN"
    assert body["provider"] == "sarvam"


def test_tts_endpoint_success() -> None:
    sarvam = _mock_sarvam()
    client = _make_app(sarvam_mock=sarvam)
    resp = client.post("/api/voice/tts", json={"text": "Namaste", "language_code": "hi-IN"})
    assert resp.status_code == 200
    body = resp.json()
    assert body["audio_base64"] == SAMPLE_AUDIO_B64
    assert body["content_type"] == "audio/wav"


def test_voice_turn_success_and_session_id_forwarded() -> None:
    sarvam = _mock_sarvam()
    wf = _mock_workflow()
    client = _make_app(sarvam_mock=sarvam, workflow_mock=wf)

    resp = client.post(
        "/api/v2/voice/turn",
        files={"file": ("turn.webm", SAMPLE_AUDIO, "audio/webm")},
        data={"session_id": "sess-123", "visit_id": "6", "reference_date": "2026-12-28"},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["transcript"] == "Haan confirm hai"
    assert body["tts_available"] is True
    assert body["audio"]["audio_base64"] == SAMPLE_AUDIO_B64
    assert body["workflow_response"]["session_id"] == "sess-123"
    assert body["workflow_response"]["visit_id"] == 6
    assert body["workflow_response"]["current_stage"] == "detail"

    call_kwargs = wf.run_turn.call_args.kwargs
    assert call_kwargs["call_id"] == "sess-123"
    assert call_kwargs["visit_id"] == 6
    assert call_kwargs["raw_message"] == "Haan confirm hai"


def test_invalid_empty_and_unsupported_audio_rejected() -> None:
    client = _make_app(sarvam_mock=_mock_sarvam(), workflow_mock=_mock_workflow())

    empty_resp = client.post(
        "/api/voice/stt",
        files={"file": ("empty.wav", b"", "audio/wav")},
    )
    assert empty_resp.status_code == 400

    bad_mime = client.post(
        "/api/voice/stt",
        files={"file": ("notes.txt", b"hello", "text/plain")},
    )
    assert bad_mime.status_code == 400

    oversized = client.post(
        "/api/voice/stt",
        files={"file": ("huge.wav", b"0" * (MAX_AUDIO_BYTES + 1), "audio/wav")},
    )
    assert oversized.status_code == 400


def test_missing_sarvam_config_returns_503() -> None:
    sarvam = _mock_sarvam()
    sarvam.transcribe_audio = AsyncMock(side_effect=SarvamConfigError("Sarvam API key is not configured."))
    client = _make_app(sarvam_mock=sarvam, workflow_mock=_mock_workflow())

    resp = client.post(
        "/api/voice/stt",
        files={"file": ("sample.wav", SAMPLE_AUDIO, "audio/wav")},
    )
    assert resp.status_code == 503


def test_stt_provider_failure_returns_error() -> None:
    sarvam = _mock_sarvam()
    sarvam.transcribe_audio = AsyncMock(
        side_effect=SarvamProviderError("Sarvam STT temporarily unavailable.", status_code=503)
    )
    client = _make_app(sarvam_mock=sarvam, workflow_mock=_mock_workflow())

    resp = client.post(
        "/api/v2/voice/turn",
        files={"file": ("sample.wav", SAMPLE_AUDIO, "audio/wav")},
        data={"session_id": "sess-1", "visit_id": "1"},
    )
    assert resp.status_code == 503


def test_tts_failure_preserves_workflow_response() -> None:
    sarvam = _mock_sarvam()
    sarvam.synthesize_speech = AsyncMock(
        side_effect=SarvamProviderError("Sarvam TTS down", status_code=502)
    )
    wf = _mock_workflow()
    client = _make_app(sarvam_mock=sarvam, workflow_mock=wf)

    resp = client.post(
        "/api/v2/voice/turn",
        files={"file": ("sample.wav", SAMPLE_AUDIO, "audio/wav")},
        data={"session_id": "sess-tts-fail", "visit_id": "6"},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["transcript"] == "Haan confirm hai"
    assert body["workflow_response"]["response_message"] == "Thank you for confirming your booking."
    assert body["audio"] is None
    assert body["tts_available"] is False
    assert any("unavailable" in w.lower() for w in body["warnings"])


def test_workflow_database_error_handled_safely() -> None:
    sarvam = _mock_sarvam()
    wf = _mock_workflow()
    wf.run_turn.side_effect = OperationalError("stmt", {}, Exception("db down"))
    client = _make_app(sarvam_mock=sarvam, workflow_mock=wf)

    resp = client.post(
        "/api/v2/voice/turn",
        files={"file": ("sample.wav", SAMPLE_AUDIO, "audio/wav")},
        data={"session_id": "sess-db-err", "visit_id": "6"},
    )
    assert resp.status_code == 500
    assert "db down" not in resp.json()["detail"]


def test_uploaded_file_is_always_closed() -> None:
    class TrackingUpload(UploadFile):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            self.closed_flag = False

        async def close(self) -> None:
            self.closed_flag = True
            await super().close()

    upload = TrackingUpload(
        file=BytesIO(SAMPLE_AUDIO),
        filename="clip.wav",
        headers={"content-type": "audio/wav"},
    )
    audio_bytes, mime = asyncio.run(_read_audio_upload(upload))
    assert audio_bytes == SAMPLE_AUDIO
    assert mime == "audio/wav"
    assert upload.closed_flag is True
