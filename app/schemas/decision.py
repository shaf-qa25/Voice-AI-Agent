"""Pydantic schemas and enums for the Decision Agent (v2 foundation + legacy v1)."""

from datetime import date, datetime, timezone
from enum import Enum
from typing import Literal

from pydantic import BaseModel, Field, field_validator, model_validator

from app.schemas.calling import BookingContext, CallingDecisionResult
from app.schemas.common import AssignmentSource, Priority
from app.schemas.detail import DetailHandoffPayload, VALID_TIME_SLOTS

DecisionOutcome = Literal[
    "assigned",
    "waiting_list_assigned",
    "cancelled_no_replacement",
    "full_slot_alternatives",
    "skill_mismatch_escalated",
    "urgent_escalated",
    "double_booking_rejected",
    "skipped",
]


class SlotAlternative(BaseModel):
    """Alternative available slot with a skill-compatible technician."""

    time_slot: str
    technician_id: int
    technician_name: str


# ---------------------------------------------------------------------------
# Phase B3 v2 Decision Agent foundational enums & contracts
# ---------------------------------------------------------------------------


class DecisionType(str, Enum):
    """Structured decision outcome produced by the v2 Decision Agent."""

    SCHEDULE = "schedule"
    WAITLIST = "waitlist"
    URGENT_ESCALATION = "urgent_escalation"
    HUMAN_REVIEW = "human_review"
    REJECT = "reject"


class TechnicianAvailability(BaseModel):
    """Normalized active technician record used by deterministic scheduling."""

    technician_id: int = Field(..., gt=0)
    name: str = Field(..., min_length=1, max_length=120)
    skills: list[str] = Field(default_factory=list)
    available_slots: list[str] = Field(default_factory=list)
    is_active: bool = True

    @field_validator("name", mode="before")
    @classmethod
    def _strip_name(cls, value: object) -> object:
        if isinstance(value, str):
            cleaned = value.strip()
            if not cleaned:
                raise ValueError("name must not be blank.")
            return cleaned
        return value


class ExistingBookingSlot(BaseModel):
    """Occupied schedule slot used to prevent overlapping technician assignments."""

    visit_id: int = Field(..., gt=0)
    technician_id: int = Field(..., gt=0)
    scheduled_date: date
    time_slot: str = Field(..., min_length=1, max_length=30)
    status: str = "assigned"


class WaitlistCandidate(BaseModel):
    """Waiting-list customer eligible for recommendation when a slot is freed."""

    waiting_list_id: int = Field(..., gt=0)
    customer_id: int = Field(..., gt=0)
    appliance_type: str = Field(..., min_length=1, max_length=80)
    preferred_date: date
    preferred_slot: str = Field(..., min_length=1, max_length=30)
    priority: Priority = "normal"
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class DetailUrgencyContext(BaseModel):
    """Validated urgency/escalation context derived from B2 DetailState or DetailTurnResult.

    Kept separate from ``DetailHandoffPayload`` because B2 rejects ``urgency_flag=True``
    inside normal handoff payloads by design.
    """

    urgency_flag: bool = False
    urgency_reason: str | None = None
    human_escalation_required: bool = False
    escalation_reason: str | None = None

    @field_validator("urgency_reason", "escalation_reason", mode="before")
    @classmethod
    def _normalize_optional_reason(cls, value: object) -> object:
        if isinstance(value, str):
            cleaned = value.strip()
            return cleaned or None
        return value

    @model_validator(mode="after")
    def _require_reasons_when_flagged(self) -> "DetailUrgencyContext":
        if self.urgency_flag and not self.urgency_reason:
            raise ValueError("urgency_reason is required when urgency_flag is True.")
        if self.human_escalation_required and not self.escalation_reason:
            raise ValueError("escalation_reason is required when human_escalation_required is True.")
        return self


class DecisionInput(BaseModel):
    """Complete deterministic input contract for evaluating one visit decision."""

    call_id: str = Field(..., min_length=1, max_length=128)
    booking: BookingContext
    customer_dnc: bool = False
    calling_decision: CallingDecisionResult | None = None
    detail_handoff: DetailHandoffPayload | None = None
    detail_urgency: DetailUrgencyContext | None = None
    technicians: list[TechnicianAvailability] = Field(default_factory=list)
    occupied_slots: list[ExistingBookingSlot] = Field(default_factory=list)
    waitlist_candidates: list[WaitlistCandidate] = Field(default_factory=list)

    @field_validator("call_id", mode="before")
    @classmethod
    def _validate_call_id(cls, value: object) -> object:
        if isinstance(value, str):
            cleaned = value.strip()
            if not cleaned:
                raise ValueError("call_id must not be blank.")
            return cleaned
        return value


class DecisionResult(BaseModel):
    """Validated structured output produced by the v2 Decision Agent."""

    call_id: str = Field(..., min_length=1, max_length=128)
    visit_id: int = Field(..., gt=0)
    customer_id: int = Field(..., gt=0)
    decision: DecisionType
    reason: str = Field(..., min_length=1)
    scheduled_date: date | None = None
    requested_slot: str | None = None
    assigned_slot: str | None = None
    technician_id: int | None = Field(default=None, gt=0)
    technician_name: str | None = None
    assignment_source: AssignmentSource | None = None
    suggested_alternatives: list[SlotAlternative] = Field(default_factory=list)
    waitlist_backfill_candidate_id: int | None = Field(default=None, gt=0)
    waitlist_position: int | None = Field(default=None, ge=1)
    requires_human_review: bool = False
    decided_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))

    @field_validator("call_id", "reason", mode="before")
    @classmethod
    def _strip_required_strings(cls, value: object) -> object:
        if isinstance(value, str):
            cleaned = value.strip()
            if not cleaned:
                raise ValueError("Field must not be blank.")
            return cleaned
        return value

    @field_validator("assigned_slot")
    @classmethod
    def _validate_assigned_slot(cls, value: str | None) -> str | None:
        if value is not None and value not in VALID_TIME_SLOTS:
            raise ValueError(f"assigned_slot must be one of {VALID_TIME_SLOTS}, got {value!r}.")
        return value

    @model_validator(mode="after")
    def _validate_decision_invariants(self) -> "DecisionResult":
        if self.decision == DecisionType.SCHEDULE:
            if not self.assigned_slot or self.technician_id is None or self.scheduled_date is None:
                raise ValueError(
                    "SCHEDULE decision requires non-null scheduled_date, assigned_slot, and technician_id."
                )
        else:
            if self.assigned_slot is not None or self.technician_id is not None:
                raise ValueError(
                    "Non-SCHEDULE decisions must not populate assigned_slot or technician_id."
                )

        if self.decision in (DecisionType.URGENT_ESCALATION, DecisionType.HUMAN_REVIEW):
            if not self.requires_human_review:
                raise ValueError(
                    f"{self.decision.value} decision requires requires_human_review=True."
                )

        if self.waitlist_position is not None and self.decision != DecisionType.WAITLIST:
            raise ValueError("waitlist_position is only valid when decision is WAITLIST.")

        return self


class DecisionDayEvaluation(BaseModel):
    """Aggregate summary returned when evaluating a day's batch of visits."""

    scheduled_date: date
    total_evaluated: int = Field(..., ge=0)
    scheduled_count: int = Field(..., ge=0)
    waitlisted_count: int = Field(..., ge=0)
    urgent_escalated_count: int = Field(..., ge=0)
    human_review_count: int = Field(..., ge=0)
    rejected_count: int = Field(..., ge=0)
    decisions: list[DecisionResult] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# Legacy v1 Decision Agent schemas (preserved for backward compatibility)
# ---------------------------------------------------------------------------


class VisitDecision(BaseModel):
    """Structured result and one-line explanation for a single Agent 3 decision."""

    visit_id: int
    customer_id: int
    outcome: DecisionOutcome
    scheduled_date: date
    requested_slot: str
    assigned_slot: str | None = None
    technician_id: int | None = None
    technician_name: str | None = None
    assignment_source: str | None = None
    decision_reason: str
    suggested_alternatives: list[SlotAlternative] = Field(default_factory=list)
    replacement_visit_id: int | None = None
    replacement_customer_id: int | None = None
    waiting_list_entry_id: int | None = None
    schedule_id: int | None = None
    mongo_log_id: str | None = None
    timestamp: datetime


class ScheduleBuildResult(BaseModel):
    """Aggregate summary returned when Agent 3 builds a day's technician schedule."""

    scheduled_date: date
    total_visits_evaluated: int
    assigned_count: int
    waiting_list_filled_count: int
    escalated_count: int
    cancelled_count: int
    decisions: list[VisitDecision] = Field(default_factory=list)
