"""Pydantic schemas and enums for the Calling Agent (v1 legacy + v2 foundation)."""

from datetime import date, datetime, timezone
from enum import Enum
from typing import Literal

from pydantic import BaseModel, Field, field_validator, model_validator

from app.schemas.common import Language, VisitStatus

# ---------------------------------------------------------------------------
# Phase B1 v2 Calling Agent foundational enums & contracts
# ---------------------------------------------------------------------------


class CallIntent(str, Enum):
    """Detected customer intent from DTMF keypad or spoken/text response."""

    CONFIRM = "confirm"
    CANCEL = "cancel"
    RESCHEDULE = "reschedule"
    FAQ_QUESTION = "faq_question"
    CHANGED_MIND = "changed_mind"
    DO_NOT_CALL = "do_not_call"
    NO_ANSWER = "no_answer"
    INVALID_INPUT = "invalid_input"
    UNKNOWN = "unknown"


class ConversationStatus(str, Enum):
    """Lifecycle status of a single Calling Agent call session."""

    INITIATED = "initiated"
    IN_PROGRESS = "in_progress"
    AWAITING_RESPONSE = "awaiting_response"
    COMPLETED = "completed"
    RETRY_SCHEDULED = "retry_scheduled"
    ESCALATED_HUMAN = "escalated_human"
    STOPPED_DNC = "stopped_dnc"
    FAILED = "failed"


class CallingAction(str, Enum):
    """Action proposed by the Calling Agent for downstream orchestration."""

    COLLECT_DETAILS = "collect_details"
    REALLOCATE_SLOT = "reallocate_slot"
    RETRY_CALL = "retry_call"
    ANSWER_FAQ = "answer_faq"
    ESCALATE_HUMAN = "escalate_human"
    STOP_CONTACT = "stop_contact"
    NONE = "none"


class CallingOutcome(str, Enum):
    """Final outcome recorded for a Calling Agent turn or session."""

    CONFIRMED = "confirmed"
    CANCELLED = "cancelled"
    RESCHEDULE_REQUESTED = "reschedule_requested"
    CHANGED_MIND = "changed_mind"
    NO_ANSWER = "no_answer"
    INVALID_INPUT = "invalid_input"
    DO_NOT_CALL = "do_not_call"
    ESCALATED_HUMAN = "escalated_human"
    PENDING = "pending"


class CustomerContext(BaseModel):
    """Minimal customer context required by the Calling Agent."""

    customer_id: int = Field(..., gt=0)
    name: str = Field(..., min_length=1, max_length=120)
    phone: str = Field(..., min_length=5, max_length=20)
    preferred_language: Language = "hinglish"

    @field_validator("name", "phone", mode="before")
    @classmethod
    def _strip_and_require_non_blank(cls, value: object) -> object:
        if isinstance(value, str):
            cleaned = value.strip()
            if not cleaned:
                raise ValueError("Field must not be blank.")
            return cleaned
        return value


class BookingContext(BaseModel):
    """Minimal booking/visit context required by the Calling Agent."""

    booking_id: int = Field(..., gt=0)
    booking_date: date
    current_status: VisitStatus = "scheduled"
    assigned_slot: str | None = Field(default=None, max_length=30)

    @field_validator("assigned_slot")
    @classmethod
    def _normalize_slot(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        return cleaned or None


class MessageReference(BaseModel):
    """Lightweight reference to a turn/message in the call conversation history."""

    message_id: str | None = None
    role: Literal["agent", "customer", "system"]
    content: str = Field(..., min_length=1)
    language: Language | None = None
    timestamp: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class CallState(BaseModel):
    """Persistent conversation state for a single Calling Agent call session."""

    call_id: str = Field(..., min_length=1, max_length=128)
    customer: CustomerContext
    booking: BookingContext
    conversation_status: ConversationStatus = ConversationStatus.INITIATED
    retry_count: int = Field(default=0, ge=0)
    max_retries: int = Field(default=3, ge=1, le=10)
    dnc_requested: bool = False
    dnc_reason: str | None = None
    conversation_history: list[MessageReference] = Field(default_factory=list)
    started_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    updated_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))

    @field_validator("call_id")
    @classmethod
    def _validate_call_id(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("call_id must not be blank.")
        return cleaned


class CustomerResponse(BaseModel):
    """Structured representation of a customer's response in a call turn."""

    raw_response: str = Field(..., description="Raw spoken/text response (may be empty for no-answer).")
    detected_intent: CallIntent = CallIntent.UNKNOWN
    language: Language = "hinglish"
    confidence: float | None = Field(default=None, ge=0.0, le=1.0)
    dtmf_input: str | None = Field(default=None, max_length=10)


class CallingDecisionResult(BaseModel):
    """v2 Calling Agent structured outcome with intent, action, and escalation reason."""

    call_id: str = Field(..., min_length=1, max_length=128)
    detected_intent: CallIntent
    proposed_action: CallingAction
    final_outcome: CallingOutcome
    requires_human_review: bool = False
    reason: str | None = None
    dnc_requested: bool = False
    retry_count: int = Field(default=0, ge=0)
    timestamp: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))

    @field_validator("call_id")
    @classmethod
    def _validate_call_id(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("call_id must not be blank.")
        return cleaned

    @field_validator("reason")
    @classmethod
    def _normalize_reason(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        return cleaned or None

    @model_validator(mode="after")
    def _require_reason_when_escalated(self) -> "CallingDecisionResult":
        needs_reason = (
            self.requires_human_review
            or self.proposed_action == CallingAction.ESCALATE_HUMAN
            or self.final_outcome == CallingOutcome.ESCALATED_HUMAN
        )
        if needs_reason and not self.reason:
            raise ValueError("A non-empty reason is required when human review or escalation is requested.")
        return self


# ---------------------------------------------------------------------------
# Legacy v1 Calling Agent schemas (preserved for backward compatibility)
# ---------------------------------------------------------------------------

CallResponseStatus = Literal[
    "confirmed",
    "cancelled",
    "reschedule_requested",
    "invalid_input",
    "no_answer",
    "changed_mind",
    "do_not_call",
]

NextAction = Literal[
    "collect_details",
    "reallocate_slot",
    "retry_call",
    "escalate_human",
    "stop_contact",
]


class CallSimulationInput(BaseModel):
    """Input payload for simulating one outbound call turn with Agent 1."""

    visit_id: int = Field(..., gt=0)
    dtmf_input: str | None = Field(default=None, description="Keypad press: '1', '2', '3', or invalid key like '7'")
    raw_message: str | None = Field(default=None, description="Optional spoken/text reply from customer")
    no_answer: bool = Field(default=False, description="True if the customer did not pick up the call")
    attempt_number: int | None = Field(default=None, ge=1, description="Auto-incremented from DB if omitted")


class CallingAgentResult(BaseModel):
    """Structured outcome returned by CallingAgent after persisting to Postgres + Mongo."""

    visit_id: int
    customer_id: int
    customer_name: str
    attempt_number: int
    dtmf_input: str | None
    response_status: CallResponseStatus
    visit_status: str
    agent_prompt: str
    changed_mind: bool = False
    do_not_call: bool = False
    slot_freed: bool = False
    next_action: NextAction
    call_response_id: int | None = None
    transcript_id: str | None = None
    timestamp: datetime
