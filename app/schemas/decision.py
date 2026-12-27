from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, Field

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
