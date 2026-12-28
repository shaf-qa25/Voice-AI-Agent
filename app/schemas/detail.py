"""Pydantic schemas and enums for the Detail Agent (v2 foundation + legacy v1)."""

from datetime import date, datetime, timezone
from enum import Enum
from typing import Literal

from pydantic import BaseModel, Field, field_validator, model_validator

from app.schemas.calling import BookingContext, CustomerContext, MessageReference
from app.schemas.common import Language

VALID_TIME_SLOTS: tuple[str, ...] = (
    "09:00-11:00",
    "11:00-13:00",
    "14:00-16:00",
    "16:00-18:00",
)


# ---------------------------------------------------------------------------
# Phase B2 v2 Detail Agent foundational enums & contracts
# ---------------------------------------------------------------------------


class DetailField(str, Enum):
    """Fields collected by the Detail Agent before Decision Agent handoff."""

    APPLIANCE_TYPE = "appliance_type"
    APPLIANCE_PROBLEM = "appliance_problem"
    ADDRESS_AREA = "address_area"
    ADDRESS_LANDMARK = "address_landmark"
    PREFERRED_DATE = "preferred_date"
    PREFERRED_TIME_SLOT = "preferred_time_slot"


class DetailStatus(str, Enum):
    """Lifecycle status of a multi-turn Detail Agent collection session."""

    COLLECTING = "collecting"
    AWAITING_CLARIFICATION = "awaiting_clarification"
    READY_FOR_DECISION = "ready_for_decision"
    ESCALATED_URGENT = "escalated_urgent"
    ESCALATED_REFUSAL = "escalated_refusal"
    INCOMPLETE_MAX_TURNS = "incomplete_max_turns"


class FieldConfidenceSource(str, Enum):
    """Provenance of a collected or candidate field value."""

    EXPLICIT_CUSTOMER = "explicit_customer"
    EXISTING_BOOKING = "existing_booking"
    LLM_GROUNDED = "llm_grounded"
    UNCONFIRMED_CANDIDATE = "unconfirmed_candidate"


class CollectedApplianceDetails(BaseModel):
    """Verified booking details collected by the Detail Agent (no invented defaults)."""

    appliance_type: str | None = Field(default=None, max_length=80)
    appliance_problem: str | None = None
    address_area: str | None = None
    address_landmark: str | None = Field(default=None, max_length=255)
    preferred_date: date | None = None
    preferred_time_slot: str | None = None

    @field_validator(
        "appliance_type",
        "appliance_problem",
        "address_area",
        "address_landmark",
        "preferred_time_slot",
        mode="before",
    )
    @classmethod
    def _strip_blank_to_none(cls, value: object) -> object:
        if isinstance(value, str):
            cleaned = value.strip()
            return cleaned or None
        return value

    @field_validator("preferred_time_slot")
    @classmethod
    def _validate_canonical_slot(cls, value: str | None) -> str | None:
        if value is not None and value not in VALID_TIME_SLOTS:
            raise ValueError(
                f"preferred_time_slot must be one of {VALID_TIME_SLOTS}, got {value!r}."
            )
        return value


class FieldObservation(BaseModel):
    """Single extracted observation keeping facts separate from ambiguous candidates."""

    field: DetailField
    value: str = Field(..., min_length=1)
    source: FieldConfidenceSource
    is_ambiguous: bool = False
    raw_excerpt: str = Field(..., min_length=1)
    turn_number: int = Field(..., ge=1)

    @field_validator("value", "raw_excerpt", mode="before")
    @classmethod
    def _strip_and_require_non_blank(cls, value: object) -> object:
        if isinstance(value, str):
            cleaned = value.strip()
            if not cleaned:
                raise ValueError("Field must not be blank.")
            return cleaned
        return value


class DetailHandoffPayload(BaseModel):
    """Immutable payload handed from Detail Agent to the future Decision Agent."""

    call_id: str = Field(..., min_length=1, max_length=128)
    visit_id: int = Field(..., gt=0)
    customer_id: int = Field(..., gt=0)
    language: Language
    details: CollectedApplianceDetails
    field_sources: dict[DetailField, FieldConfidenceSource] = Field(default_factory=dict)
    refused_fields: list[DetailField] = Field(default_factory=list)
    urgency_flag: bool = False
    collected_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))

    @field_validator("call_id", mode="before")
    @classmethod
    def _validate_call_id(cls, value: object) -> object:
        if isinstance(value, str):
            cleaned = value.strip()
            if not cleaned:
                raise ValueError("call_id must not be blank.")
            return cleaned
        return value

    @model_validator(mode="after")
    def _validate_handoff_requirements(self) -> "DetailHandoffPayload":
        if self.urgency_flag:
            raise ValueError("Urgent safety hazards cannot be handed off as normal bookings.")

        required_values = {
            DetailField.APPLIANCE_TYPE: self.details.appliance_type,
            DetailField.APPLIANCE_PROBLEM: self.details.appliance_problem,
            DetailField.ADDRESS_AREA: self.details.address_area,
            DetailField.PREFERRED_DATE: self.details.preferred_date,
            DetailField.PREFERRED_TIME_SLOT: self.details.preferred_time_slot,
        }
        missing = [field.value for field, val in required_values.items() if val is None]
        if missing:
            raise ValueError(f"Handoff requires non-null fields: {', '.join(missing)}.")

        if (
            self.details.address_landmark is None
            and DetailField.ADDRESS_LANDMARK not in self.refused_fields
        ):
            raise ValueError(
                "address_landmark may only be null when explicitly recorded in refused_fields."
            )
        return self


class DetailState(BaseModel):
    """Persistent multi-turn state for the v2 Detail Agent."""

    call_id: str = Field(..., min_length=1, max_length=128)
    customer: CustomerContext
    booking: BookingContext
    details: CollectedApplianceDetails = Field(default_factory=CollectedApplianceDetails)
    field_sources: dict[DetailField, FieldConfidenceSource] = Field(default_factory=dict)
    ambiguous_candidates: dict[DetailField, str] = Field(default_factory=dict)
    refused_fields: list[DetailField] = Field(default_factory=list)
    missing_fields: list[DetailField] = Field(default_factory=list)
    urgency_flag: bool = False
    urgency_reason: str | None = None
    human_escalation_required: bool = False
    escalation_reason: str | None = None
    status: DetailStatus = DetailStatus.COLLECTING
    turn_count: int = Field(default=0, ge=0)
    max_turns: int = Field(default=5, ge=1, le=20)
    conversation_history: list[MessageReference] = Field(default_factory=list)
    last_asked_field: DetailField | None = None
    updated_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))

    @field_validator("call_id", mode="before")
    @classmethod
    def _validate_call_id(cls, value: object) -> object:
        if isinstance(value, str):
            cleaned = value.strip()
            if not cleaned:
                raise ValueError("call_id must not be blank.")
            return cleaned
        return value


class DetailTurnResult(BaseModel):
    """Structured result returned after processing one Detail Agent turn."""

    state: DetailState
    status: DetailStatus
    next_question: str | None = None
    extracted_updates: dict[DetailField, str] = Field(default_factory=dict)
    urgency_flag: bool = False
    human_escalation_required: bool = False
    escalation_reason: str | None = None
    ready_for_decision: bool = False
    handoff_payload: DetailHandoffPayload | None = None

    @field_validator("escalation_reason", mode="before")
    @classmethod
    def _normalize_reason(cls, value: object) -> object:
        if isinstance(value, str):
            cleaned = value.strip()
            return cleaned or None
        return value

    @model_validator(mode="after")
    def _validate_result_consistency(self) -> "DetailTurnResult":
        if self.human_escalation_required and not self.escalation_reason:
            raise ValueError(
                "A non-empty escalation_reason is required when human_escalation_required is True."
            )
        if self.ready_for_decision:
            if self.handoff_payload is None:
                raise ValueError("handoff_payload is required when ready_for_decision is True.")
            if self.urgency_flag or self.human_escalation_required:
                raise ValueError(
                    "ready_for_decision cannot be True when urgency_flag or human_escalation_required is True."
                )
        return self


# ---------------------------------------------------------------------------
# Legacy v1 Detail Agent schemas (preserved for backward compatibility)
# ---------------------------------------------------------------------------


class ExtractedApplianceDetails(BaseModel):
    """Structured extraction schema produced by Agent 2 (Detail Agent)."""

    appliance_type: str | None = Field(
        default=None,
        description="Normalized appliance name (e.g., AC, Washing Machine, Refrigerator, Microwave, RO Water Purifier, Geyser, Dishwasher). Null if not mentioned.",
    )
    appliance_problem: str | None = Field(
        default=None,
        description="Clear English summary of the reported appliance problem. Null if not mentioned.",
    )
    address_landmark: str | None = Field(
        default=None,
        description="Nearby landmark mentioned by the customer. Null if missing.",
    )
    preferred_time_slot: str | None = Field(
        default=None,
        description=(
            "Preferred time slot ONLY if unambiguous. Prefer canonical slots: "
            "'09:00-11:00', '11:00-13:00', '14:00-16:00', '16:00-18:00'. "
            "Set to null if vague (e.g., 'after lunch, maybe')."
        ),
    )
    is_complete: bool = Field(
        default=False,
        description="True ONLY when appliance_problem, address_landmark, and an unambiguous preferred_time_slot are all known.",
    )
    is_ambiguous: bool = Field(
        default=False,
        description="True when the time slot, problem, or address is vague/uncertain.",
    )
    urgency_flag: bool = Field(
        default=False,
        description="True for safety hazards: burning smell, smoke, sparks, electric shock, gas leak, or fire risk.",
    )
    clarification_question: str | None = Field(
        default=None,
        description="Helpful follow-up question in the customer's language when details are missing or ambiguous, or safety instructions if urgent.",
    )
    human_escalation_required: bool = Field(
        default=False,
        description="True when urgent safety risk or unresolvable ambiguity requires a human coordinator.",
    )


class DetailExtractionInput(BaseModel):
    """Input payload for Agent 2 (Detail Agent)."""

    visit_id: int = Field(..., gt=0)
    customer_message: str = Field(..., description="Free-text or transcribed speech in English, Hindi, or Hinglish")
    preferred_language: Literal["english", "hindi", "hinglish"] | None = Field(
        default=None,
        description="Optional override; otherwise uses customer.preferred_language from PostgreSQL",
    )


class DetailAgentResult(BaseModel):
    """Full outcome returned by DetailAgent after extraction and persistence."""

    visit_id: int
    customer_id: int
    extracted: ExtractedApplianceDetails
    extraction_source: Literal["gemini", "safety_override", "validation_fallback"]
    persisted_to_postgres: bool = False
    updated_postgres_fields: list[str] = Field(default_factory=list)
    mongo_extraction_id: str | None = None
    error_message: str | None = None
    timestamp: datetime
