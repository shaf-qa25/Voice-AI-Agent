"""FastAPI endpoint integrating VoiceAgentV2Workflow with PostgreSQL checkpointing."""

from datetime import date
import logging
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field, field_validator
from pymongo.errors import PyMongoError
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.api.dependencies import get_db
from app.graph.checkpointer import get_checkpointer
from app.graph.workflow_v2 import VoiceAgentV2Workflow
from app.rag.service import RAGService
from app.services.calling_memory import CallingMemoryService
from app.services.calling_service import CallingService
from app.services.decision_memory import DecisionMemoryService
from app.services.decision_service import DecisionService
from app.services.detail_memory import DetailMemoryService
from app.services.detail_service import DetailService
from app.services.intake_flow import get_intake_session_manager, run_intake_turn
from app.services.mongo_service import MongoDocumentService
from app.services.postgres_service import PostgresDataService

logger = logging.getLogger("shramii.api.workflow_v2")

router = APIRouter(prefix="/v2/workflow", tags=["Workflow V2"])


class WorkflowV2TurnRequest(BaseModel):
    """Input payload for a single turn against the v2 LangGraph workflow."""

    session_id: str = Field(..., min_length=1, max_length=128)
    visit_id: int | None = Field(default=None, gt=0)
    raw_message: str | None = None
    dtmf_input: str | None = Field(default=None, max_length=10)
    no_answer: bool = False
    message_id: str | None = Field(default=None, max_length=128)
    reference_date: date | None = None
    max_retries: int = Field(default=3, ge=1, le=10)
    max_detail_turns: int = Field(default=5, ge=1, le=20)

    @field_validator("session_id", mode="before")
    @classmethod
    def _validate_session_id(cls, value: object) -> object:
        if isinstance(value, str):
            cleaned = value.strip()
            if not cleaned:
                raise ValueError("session_id must not be blank.")
            return cleaned
        return value

    @field_validator("dtmf_input", "message_id", mode="before")
    @classmethod
    def _strip_optional(cls, value: object) -> object:
        if isinstance(value, str):
            cleaned = value.strip()
            return cleaned or None
        return value


class WorkflowV2TurnResponse(BaseModel):
    """Structured response returned after executing one v2 workflow turn."""

    session_id: str
    visit_id: int | None = None
    current_stage: str
    status: str
    awaiting_customer_input: bool
    dnc_requested: bool
    urgency_flag: bool
    requires_human_review: bool
    escalation_reason: str | None = None
    response_message: str
    calling_result: dict[str, Any] | None = None
    detail_result: dict[str, Any] | None = None
    decision_result: dict[str, Any] | None = None
    warnings: list[str] = Field(default_factory=list)


def get_v2_workflow(db: Session = Depends(get_db)) -> VoiceAgentV2Workflow:
    """Build a VoiceAgentV2Workflow backed by PostgreSQL services, MongoDB, and PostgresSaver."""
    pg = PostgresDataService(db)
    mongo = MongoDocumentService()
    checkpointer = get_checkpointer()
    return VoiceAgentV2Workflow(
        calling_memory=CallingMemoryService(
            calling_service=CallingService(),
            postgres_service=pg,
            mongo_service=mongo,
        ),
        detail_memory=DetailMemoryService(
            detail_service=DetailService(),
            postgres_service=pg,
            mongo_service=mongo,
        ),
        decision_memory=DecisionMemoryService(
            decision_service=DecisionService(),
            postgres_service=pg,
            mongo_service=mongo,
        ),
        rag_service=RAGService(),
        db_session=db,
        checkpointer=checkpointer,
    )


@router.post("/turn", response_model=WorkflowV2TurnResponse)
def run_workflow_v2_turn(
    payload: WorkflowV2TurnRequest,
    db: Session = Depends(get_db),
    workflow: VoiceAgentV2Workflow = Depends(get_v2_workflow),
) -> WorkflowV2TurnResponse:
    """Execute one stateful turn: fresh intake (no visit_id) or existing v2 visit workflow."""
    if payload.visit_id is None:
        pg = PostgresDataService(db)
        mongo = MongoDocumentService()
        dec_mem = DecisionMemoryService(
            decision_service=DecisionService(),
            postgres_service=pg,
            mongo_service=mongo,
        )
        session = get_intake_session_manager().get_or_create(payload.session_id)
        data = run_intake_turn(
            session,
            raw_message=payload.raw_message,
            message_id=payload.message_id,
            reference_date=payload.reference_date,
            max_detail_turns=payload.max_detail_turns,
            rag_service=RAGService(),
            db_session=db,
            postgres_service=pg,
            mongo_service=mongo,
            decision_memory=dec_mem,
        )
        return WorkflowV2TurnResponse(**data)

    try:
        state = workflow.run_turn(
            visit_id=payload.visit_id,
            call_id=payload.session_id,
            raw_message=payload.raw_message,
            dtmf_input=payload.dtmf_input,
            no_answer=payload.no_answer,
            message_id=payload.message_id,
            reference_date=payload.reference_date,
            max_retries=payload.max_retries,
            max_detail_turns=payload.max_detail_turns,
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from None
    except SQLAlchemyError as exc:
        logger.error("Workflow v2 database error (%s).", type(exc).__name__)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="A database error occurred while processing the workflow turn.",
        ) from None
    except PyMongoError as exc:
        logger.error("Workflow v2 MongoDB error (%s).", type(exc).__name__)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Document store is temporarily unavailable.",
        ) from None
    except Exception as exc:
        logger.error("Workflow v2 unexpected error (%s).", type(exc).__name__)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="An unexpected error occurred while processing the workflow turn.",
        ) from None

    return WorkflowV2TurnResponse(
        session_id=payload.session_id,
        visit_id=payload.visit_id,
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
