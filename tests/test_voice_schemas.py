"""Unit tests for B5.1 Sarvam voice Pydantic schemas."""

import base64

import pytest
from pydantic import ValidationError

from app.api.workflow_v2 import WorkflowV2TurnResponse
from app.schemas.voice import (
    SttTranscriptResponse,
    TtsAudioResponse,
    TtsRequest,
    VoiceTurnResponse,
)

SAMPLE_AUDIO_B64 = base64.b64encode(b"RIFFfakewavbytes").decode("ascii")


def _sample_workflow_response() -> WorkflowV2TurnResponse:
    return WorkflowV2TurnResponse(
        session_id="sess-b5-test",
        visit_id=1,
        current_stage="calling",
        status="awaiting_input",
        awaiting_customer_input=True,
        dnc_requested=False,
        urgency_flag=False,
        requires_human_review=False,
        response_message="Thank you for confirming your booking.",
    )


def test_valid_stt_response() -> None:
    resp = SttTranscriptResponse(
        transcript="  Haan confirm hai  ",
        language_code="hi-IN",
        provider="sarvam",
        warnings=["low confidence"],
    )
    assert resp.transcript == "Haan confirm hai"
    assert resp.language_code == "hi-IN"
    assert resp.provider == "sarvam"
    assert resp.warnings == ["low confidence"]


@pytest.mark.parametrize("bad_transcript", ["", "   ", "\n\t"])
def test_invalid_or_empty_stt_transcript(bad_transcript: str) -> None:
    with pytest.raises(ValidationError):
        SttTranscriptResponse(transcript=bad_transcript)


def test_valid_tts_request_and_response() -> None:
    req = TtsRequest(text="  Namaste, aapki AC service confirm ho gayi hai.  ", language_code="hi-IN")
    assert req.text == "Namaste, aapki AC service confirm ho gayi hai."
    assert req.language_code == "hi-IN"

    audio = TtsAudioResponse(
        audio_base64=SAMPLE_AUDIO_B64,
        content_type="AUDIO/WAV",
        provider="sarvam",
    )
    assert audio.content_type == "audio/wav"
    assert audio.provider == "sarvam"


def test_tts_request_rejects_blank_text() -> None:
    with pytest.raises(ValidationError):
        TtsRequest(text="   ")


def test_invalid_audio_metadata_rejected() -> None:
    with pytest.raises(ValidationError):
        TtsAudioResponse(audio_base64=SAMPLE_AUDIO_B64, content_type="text/plain")

    with pytest.raises(ValidationError):
        TtsAudioResponse(audio_base64="not-valid-base64!!!", content_type="audio/wav")

    with pytest.raises(ValidationError):
        TtsAudioResponse(audio_base64="   ", content_type="audio/wav")


def test_valid_voice_turn_response_with_and_without_audio() -> None:
    wf = _sample_workflow_response()

    no_audio = VoiceTurnResponse(
        transcript="Haan confirm hai",
        language_code="hi-IN",
        workflow_response=wf,
        audio=None,
        tts_available=False,
        warnings=["TTS skipped"],
    )
    assert no_audio.tts_available is False
    assert no_audio.audio is None

    audio = TtsAudioResponse(audio_base64=SAMPLE_AUDIO_B64, content_type="audio/wav")
    with_audio = VoiceTurnResponse(
        transcript="Haan confirm hai",
        language_code="hi-IN",
        workflow_response=wf,
        audio=audio,
        tts_available=True,
    )
    assert with_audio.tts_available is True
    assert with_audio.audio is not None
    assert with_audio.workflow_response.session_id == "sess-b5-test"


def test_voice_turn_tts_consistency_enforced() -> None:
    wf = _sample_workflow_response()
    audio = TtsAudioResponse(audio_base64=SAMPLE_AUDIO_B64, content_type="audio/wav")

    with pytest.raises(ValidationError):
        VoiceTurnResponse(
            transcript="Haan confirm hai",
            workflow_response=wf,
            audio=None,
            tts_available=True,
        )

    with pytest.raises(ValidationError):
        VoiceTurnResponse(
            transcript="Haan confirm hai",
            workflow_response=wf,
            audio=audio,
            tts_available=False,
        )
