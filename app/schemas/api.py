from datetime import date, datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

from app.schemas.decision import SlotAlternative

# ---- Customers ----


class CustomerOut(BaseModel):
    id: int
    name: str
    phone: str
    address: str
    landmark: str | None = None
    preferred_language: str
    do_not_call: bool
    created_at: datetime


class CustomerListOut(BaseModel):
    items: list[CustomerOut]
    total: int
    limit: int
    offset: int


class CustomerUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    address: str | None = Field(default=None, min_length=1)
    landmark: str | None = Field(default=None, max_length=255)
    preferred_language: Literal["english", "hindi", "hinglish"] | None = None
    do_not_call: bool | None = None


# ---- Visits ----


class VisitCustomerSummary(BaseModel):
    id: int
    name: str
    phone: str
    address: str
    landmark: str | None = None
    preferred_language: str
    do_not_call: bool


class VisitOut(BaseModel):
    id: int
    customer_id: int
    scheduled_date: date
    time_slot: str
    appliance_type: str
    issue_description: str | None = None
    status: str
    priority: str
    created_at: datetime
    updated_at: datetime
    customer: VisitCustomerSummary | None = None


class VisitListOut(BaseModel):
    items: list[VisitOut]
    total: int
    limit: int
    offset: int


class VisitUpdate(BaseModel):
    appliance_type: str | None = Field(default=None, min_length=1, max_length=80)
    issue_description: str | None = None
    priority: Literal["normal", "urgent"] | None = None
    status: Literal[
        "scheduled",
        "confirmed",
        "cancelled",
        "rescheduled",
        "no_answer",
        "escalated",
        "do_not_call",
    ] | None = None


# ---- Technicians ----


class TechnicianOut(BaseModel):
    id: int
    name: str
    phone: str
    skills: list[str]
    available_slots: list[str]
    is_active: bool


class TechnicianSlotStatus(BaseModel):
    time_slot: str
    available: bool
    visit_id: int | None = None


class TechnicianAvailabilityOut(BaseModel):
    technician_id: int
    technician_name: str
    scheduled_date: date
    skills: list[str]
    slots: list[TechnicianSlotStatus]


# ---- Waiting List ----


class WaitingListOut(BaseModel):
    id: int
    customer_id: int
    customer_name: str | None = None
    customer_phone: str | None = None
    appliance_type: str
    issue_description: str | None = None
    preferred_date: date
    preferred_slot: str
    priority: str
    status: str
    created_at: datetime


class WaitingListUpdate(BaseModel):
    issue_description: str | None = None
    preferred_slot: str | None = Field(default=None, max_length=30)
    priority: Literal["normal", "urgent"] | None = None
    status: Literal["waiting", "declined"] | None = None


# ---- Workflow ----


WorkflowInputType = Literal[
    "dtmf",
    "no_answer",
    "changed_mind",
    "free_text",
    "faq",
]


class WorkflowTurnRequest(BaseModel):
    customer_id: int = Field(..., gt=0)
    visit_id: int = Field(..., gt=0)
    thread_id: str = Field(..., min_length=1, max_length=120)
    customer_input: str | None = Field(default=None, max_length=2000)
    input_type: WorkflowInputType = "free_text"
    language: Literal["english", "hindi", "hinglish"] | None = None


class WorkflowTurnResponse(BaseModel):
    thread_id: str
    visit_id: int
    customer_id: int
    status: str
    current_step: str
    agent_message: str
    next_action_required: str
    awaiting_customer_input: bool
    scheduling_completed: bool
    extracted_details: dict[str, Any] | None = None
    scheduling_result: dict[str, Any] | None = None
    rag_result: dict[str, Any] | None = None
    escalation_required: bool
    escalation_reason: str | None = None
    alternatives: list[SlotAlternative] = Field(default_factory=list)


# ---- Schedule ----


class ScheduleItemOut(BaseModel):
    id: int
    visit_id: int
    technician_id: int
    technician_name: str | None = None
    customer_id: int
    customer_name: str | None = None
    customer_phone: str | None = None
    appliance_type: str | None = None
    scheduled_date: date
    time_slot: str
    assignment_source: str
    status: str
    decision_reason: str
    created_at: datetime


class ScheduleBuildRequest(BaseModel):
    scheduled_date: date


# ---- RAG ----


class RagApiRequest(BaseModel):
    question: str = Field(..., min_length=1, max_length=1000)
    customer_id: int | None = Field(default=None, gt=0)
    visit_id: int | None = Field(default=None, gt=0)
    language: Literal["english", "hindi", "hinglish"] = "english"
    top_k: int = Field(default=3, ge=1, le=10)


class RagApiResponse(BaseModel):
    question: str
    answer: str
    answered_from_context: bool
    escalation_required: bool
    escalation_reason: str | None = None
    top_similarity: float
    sources: list[dict[str, Any]] = Field(default_factory=list)


# ---- Human Review ----


class HumanReviewSummaryOut(BaseModel):
    visit_id: int
    customer_id: int
    customer_name: str
    customer_phone: str
    appliance_type: str
    scheduled_date: date
    time_slot: str
    priority: str
    status: str
    escalation_reason: str | None = None
    updated_at: datetime


class HumanReviewDetailOut(BaseModel):
    visit: VisitOut
    escalation_reason: str | None = None
    call_transcripts: list[dict[str, Any]] = Field(default_factory=list)
    extracted_details: list[dict[str, Any]] = Field(default_factory=list)
    decision_logs: list[dict[str, Any]] = Field(default_factory=list)


class HumanReviewResolveRequest(BaseModel):
    action: Literal["assign_slot", "cancel_visit", "mark_dnc", "close_resolved", "keep_escalated"]
    note: str = Field(..., min_length=1, max_length=1000)
    technician_id: int | None = Field(default=None, gt=0)
    time_slot: str | None = Field(default=None, max_length=30)


class HumanReviewResolveResponse(BaseModel):
    visit_id: int
    action: str
    visit_status: str
    message: str
    decision_outcome: str | None = None
    schedule_id: int | None = None
