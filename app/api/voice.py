"""FastAPI endpoints connecting audio uploads, Sarvam STT/TTS, and LangGraph V2."""

from datetime import date
import logging

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile, status
from pymongo.errors import PyMongoError
from sqlalchemy.exc import SQLAlchemyError

from app.api.dependencies import get_db
from app.api.workflow_v2 import WorkflowV2TurnResponse, get_v2_workflow
from app.graph.workflow_v2 import VoiceAgentV2Workflow
from app.rag.service import RAGService
from app.schemas.voice import (
    SttTranscriptResponse,
    TtsAudioResponse,
    TtsRequest,
    VoiceTurnResponse,
)
from app.services.decision_memory import DecisionMemoryService
from app.services.decision_service import DecisionService
from app.services.intake_flow import get_intake_session_manager, run_intake_turn
from app.services.mongo_service import MongoDocumentService
from app.services.postgres_service import PostgresDataService
from app.services.sarvam_voice import (
    ALLOWED_AUDIO_TYPES,
    MAX_AUDIO_BYTES,
    SarvamConfigError,
    SarvamProviderError,
    SarvamValidationError,
    SarvamVoiceError,
    SarvamVoiceService,
)

logger = logging.getLogger("shramii.api.voice")

router = APIRouter(tags=["Voice V2"])

_READ_CHUNK_BYTES = 1024 * 1024  # 1 MB chunks


def get_sarvam_voice_service() -> SarvamVoiceService:
    """Dependency provider for SarvamVoiceService (easy to override in tests)."""
    return SarvamVoiceService()


def _normalize_mime(content_type: str | None) -> str:
    if not content_type:
        return ""
    return content_type.split(";", 1)[0].strip().lower()


async def _read_audio_upload(file: UploadFile) -> tuple[bytes, str]:
    """Validate MIME type, read uploaded audio safely with a size cap, and always close."""
    mime = _normalize_mime(file.content_type)
    try:
        if mime not in ALLOWED_AUDIO_TYPES:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Unsupported audio format: {file.content_type!r}.",
            )

        chunks: list[bytes] = []
        total = 0
        while True:
            chunk = await file.read(_READ_CHUNK_BYTES)
            if not chunk:
                break
            total += len(chunk)
            if total > MAX_AUDIO_BYTES:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=f"Audio file exceeds the {MAX_AUDIO_BYTES // (1024 * 1024)} MB limit.",
                )
            chunks.append(chunk)

        audio_bytes = b"".join(chunks)
        if not audio_bytes:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Uploaded audio file is empty.",
            )
        return audio_bytes, mime
    finally:
        await file.close()


def _raise_for_sarvam_error(exc: SarvamVoiceError) -> None:
    if isinstance(exc, SarvamConfigError):
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=exc.message,
        ) from None
    if isinstance(exc, SarvamValidationError):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=exc.message,
        ) from None
    if isinstance(exc, SarvamProviderError):
        raise HTTPException(
            status_code=exc.status_code,
            detail=exc.message,
        ) from None
    raise HTTPException(
        status_code=status.HTTP_502_BAD_GATEWAY,
        detail="Voice service encountered an unexpected error.",
    ) from None


@router.post("/voice/stt", response_model=SttTranscriptResponse)
async def speech_to_text(
    file: UploadFile = File(...),
    language_code: str | None = Form(default=None),
    sarvam_service: SarvamVoiceService = Depends(get_sarvam_voice_service),
) -> SttTranscriptResponse:
    """Transcribe an uploaded audio file into text using Sarvam STT."""
    audio_bytes, mime = await _read_audio_upload(file)
    try:
        return await sarvam_service.transcribe_audio(
            audio_bytes=audio_bytes,
            content_type=mime,
            language_code=language_code,
            filename=file.filename,
        )
    except SarvamVoiceError as exc:
        _raise_for_sarvam_error(exc)


@router.post("/voice/tts", response_model=TtsAudioResponse)
async def text_to_speech(
    payload: TtsRequest,
    sarvam_service: SarvamVoiceService = Depends(get_sarvam_voice_service),
) -> TtsAudioResponse:
    """Synthesize speech audio from text using Sarvam TTS."""
    try:
        return await sarvam_service.synthesize_speech(
            text=payload.text,
            language_code=payload.language_code,
        )
    except SarvamVoiceError as exc:
        _raise_for_sarvam_error(exc)


@router.post("/v2/voice/turn", response_model=VoiceTurnResponse)
async def run_voice_v2_turn(
    file: UploadFile = File(...),
    session_id: str = Form(...),
    visit_id: int | None = Form(default=None),
    language_code: str | None = Form(default=None),
    message_id: str | None = Form(default=None),
    reference_date: str | None = Form(default=None),
    db=Depends(get_db),
    sarvam_service: SarvamVoiceService = Depends(get_sarvam_voice_service),
    workflow: VoiceAgentV2Workflow = Depends(get_v2_workflow),
) -> VoiceTurnResponse:
    """Execute one voice turn: Audio -> Sarvam STT -> Fresh Intake or LangGraph V2 -> Sarvam TTS."""
    cleaned_session_id = session_id.strip()
    if not cleaned_session_id:
        await file.close()
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="session_id must not be blank.",
        )
    if visit_id is not None and visit_id <= 0:
        await file.close()
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="visit_id must be a positive integer.",
        )

    parsed_ref_date: date | None = None
    if reference_date and reference_date.strip():
        try:
            parsed_ref_date = date.fromisoformat(reference_date.strip())
        except ValueError:
            await file.close()
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="reference_date must be in YYYY-MM-DD format.",
            ) from None

    cleaned_message_id = message_id.strip() or None if message_id else None

    audio_bytes, mime = await _read_audio_upload(file)
    try:
        stt_result = await sarvam_service.transcribe_audio(
            audio_bytes=audio_bytes,
            content_type=mime,
            language_code=language_code,
            filename=file.filename,
        )
    except SarvamVoiceError as exc:
        _raise_for_sarvam_error(exc)

    if visit_id is None:
        pg = PostgresDataService(db)
        mongo = MongoDocumentService()
        dec_mem = DecisionMemoryService(
            decision_service=DecisionService(),
            postgres_service=pg,
            mongo_service=mongo,
        )
        intake_session = get_intake_session_manager().get_or_create(cleaned_session_id)
        intake_data = run_intake_turn(
            intake_session,
            raw_message=stt_result.transcript,
            message_id=cleaned_message_id,
            reference_date=parsed_ref_date,
            rag_service=RAGService(),
            db_session=db,
            postgres_service=pg,
            mongo_service=mongo,
            decision_memory=dec_mem,
        )
        workflow_response = WorkflowV2TurnResponse(**intake_data)
    else:
        try:
            state = workflow.run_turn(
                visit_id=visit_id,
                call_id=cleaned_session_id,
                raw_message=stt_result.transcript,
                message_id=cleaned_message_id,
                reference_date=parsed_ref_date,
            )
        except ValueError as exc:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=str(exc),
            ) from None
        except SQLAlchemyError as exc:
            logger.error("Voice v2 workflow database error (%s).", type(exc).__name__)
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="A database error occurred while processing the voice turn.",
            ) from None
        except PyMongoError as exc:
            logger.error("Voice v2 workflow MongoDB error (%s).", type(exc).__name__)
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Document store is temporarily unavailable.",
            ) from None
        except Exception as exc:
            logger.error("Voice v2 workflow unexpected error (%s).", type(exc).__name__)
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="An unexpected error occurred while processing the voice turn.",
            ) from None

        workflow_response = WorkflowV2TurnResponse(
            session_id=cleaned_session_id,
            visit_id=visit_id,
            current_stage=str(state.get("current_stage", "calling")),
            status=str(state.get("status", "awaiting_input")),
            awaiting_customer_input=bool(state.get("awaiting_customer_input", False)),
            dnc_requested=bool(state.get("dnc_requested", False)),
            urgency_flag=bool(state.get("urgency_flag", False)),
            requires_human_review=bool(state.get("requires_human_review", False)),
            escalation_reason=state.get("escalation_reason"),
            response_message=str(state.get("response_message", "")),
            calling_result=state.get("calling_result"),
            detail_result=state.get("detail_result"),
            decision_result=state.get("decision_result"),
            warnings=list(state.get("warnings") or []),
        )

    warnings: list[str] = list(stt_result.warnings)
    tts_audio: TtsAudioResponse | None = None
    tts_available = False

    if workflow_response.response_message.strip():
        try:
            tts_audio = await sarvam_service.synthesize_speech(
                text=workflow_response.response_message,
                language_code=stt_result.language_code,
            )
            tts_available = True
            warnings.extend(tts_audio.warnings)
        except SarvamVoiceError as exc:
            logger.warning("TTS fallback after workflow turn (%s).", type(exc).__name__)
            warnings.append("Voice synthesis unavailable; text response returned.")
    else:
        warnings.append("Workflow returned empty response text; speech synthesis skipped.")

    return VoiceTurnResponse(
        transcript=stt_result.transcript,
        language_code=stt_result.language_code,
        workflow_response=workflow_response,
        audio=tts_audio,
        tts_available=tts_available,
        warnings=warnings,
    )
