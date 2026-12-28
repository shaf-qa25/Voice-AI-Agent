"""Unit tests for Phase B3 Step 2 Decision Agent models and state."""

from datetime import date, datetime, timezone

import pytest
from pydantic import ValidationError

from app.graph.state import DecisionGraphState
from app.schemas.calling import BookingContext
from app.schemas.decision import (
    DecisionDayEvaluation,
    DecisionInput,
    DecisionResult,
    DecisionType,
    DetailUrgencyContext,
    ExistingBookingSlot,
    SlotAlternative,
    TechnicianAvailability,
    WaitlistCandidate,
)
from app.schemas.detail import CollectedApplianceDetails, DetailHandoffPayload


def _sample_booking() -> BookingContext:
    return BookingContext(
        booking_id=20,
        booking_date=date(2026, 12, 30),
        current_status="confirmed",
        assigned_slot="14:00-16:00",
    )


def _sample_handoff() -> DetailHandoffPayload:
    return DetailHandoffPayload(
        call_id="call-20-1",
        visit_id=20,
        customer_id=10,
        language="hinglish",
        details=CollectedApplianceDetails(
            appliance_type="AC",
            appliance_problem="Not cooling",
            address_area="Indiranagar",
            address_landmark="Near Metro",
            preferred_date=date(2026, 12, 30),
            preferred_time_slot="14:00-16:00",
        ),
    )


def test_detail_urgency_context_validation() -> None:
    normal = DetailUrgencyContext()
    assert normal.urgency_flag is False
    assert normal.human_escalation_required is False

    urgent = DetailUrgencyContext(
        urgency_flag=True,
        urgency_reason="Burning smell reported.",
        human_escalation_required=True,
        escalation_reason="Safety hazard requires human specialist.",
    )
    assert urgent.urgency_flag is True

    with pytest.raises(ValidationError, match="urgency_reason"):
        DetailUrgencyContext(urgency_flag=True, urgency_reason="   ")

    with pytest.raises(ValidationError, match="escalation_reason"):
        DetailUrgencyContext(human_escalation_required=True, escalation_reason=None)


def test_decision_input_creation_and_validation() -> None:
    inp = DecisionInput(
        call_id="call-20-1",
        booking=_sample_booking(),
        detail_handoff=_sample_handoff(),
        technicians=[
            TechnicianAvailability(
                technician_id=1,
                name="Ravi",
                skills=["AC"],
                available_slots=["14:00-16:00"],
            )
        ],
        occupied_slots=[
            ExistingBookingSlot(
                visit_id=99,
                technician_id=2,
                scheduled_date=date(2026, 12, 30),
                time_slot="14:00-16:00",
            )
        ],
        waitlist_candidates=[
            WaitlistCandidate(
                waiting_list_id=5,
                customer_id=40,
                appliance_type="AC",
                preferred_date=date(2026, 12, 30),
                preferred_slot="14:00-16:00",
                priority="urgent",
            )
        ],
    )
    assert inp.customer_dnc is False
    assert inp.detail_urgency is None
    assert len(inp.technicians) == 1

    with pytest.raises(ValidationError, match="call_id"):
        DecisionInput(call_id="   ", booking=_sample_booking())


def test_decision_result_schedule_invariants() -> None:
    ts = datetime(2026, 12, 28, 14, 30, tzinfo=timezone.utc)
    scheduled = DecisionResult(
        call_id="call-20-1",
        visit_id=20,
        customer_id=10,
        decision=DecisionType.SCHEDULE,
        reason="Assigned compatible technician Ravi to 14:00-16:00.",
        scheduled_date=date(2026, 12, 30),
        requested_slot="14:00-16:00",
        assigned_slot="14:00-16:00",
        technician_id=1,
        technician_name="Ravi",
        assignment_source="initial",
        decided_at=ts,
    )
    assert scheduled.assigned_slot == "14:00-16:00"
    assert scheduled.waitlist_position is None

    # Missing required schedule fields rejected
    with pytest.raises(ValidationError, match="SCHEDULE decision requires"):
        DecisionResult(
            call_id="call-20-1",
            visit_id=20,
            customer_id=10,
            decision=DecisionType.SCHEDULE,
            reason="Missing technician",
            scheduled_date=date(2026, 12, 30),
            assigned_slot="14:00-16:00",
        )

    # Non-canonical slot rejected
    with pytest.raises(ValidationError, match="assigned_slot"):
        DecisionResult(
            call_id="call-20-1",
            visit_id=20,
            customer_id=10,
            decision=DecisionType.SCHEDULE,
            reason="Bad slot",
            scheduled_date=date(2026, 12, 30),
            assigned_slot="10:00-12:00",
            technician_id=1,
        )


def test_decision_result_waitlist_and_escalation_invariants() -> None:
    waitlist = DecisionResult(
        call_id="call-20-wl",
        visit_id=20,
        customer_id=10,
        decision=DecisionType.WAITLIST,
        reason="Requested slot full; waitlisted with alternatives.",
        scheduled_date=date(2026, 12, 30),
        requested_slot="14:00-16:00",
        waitlist_position=2,
        suggested_alternatives=[
            SlotAlternative(time_slot="16:00-18:00", technician_id=1, technician_name="Ravi")
        ],
    )
    assert waitlist.waitlist_position == 2
    assert waitlist.assigned_slot is None
    assert waitlist.technician_id is None

    # Non-SCHEDULE must not set assigned_slot or technician_id
    with pytest.raises(ValidationError, match="Non-SCHEDULE"):
        DecisionResult(
            call_id="call-20-wl",
            visit_id=20,
            customer_id=10,
            decision=DecisionType.WAITLIST,
            reason="Should not assign",
            assigned_slot="14:00-16:00",
        )

    # waitlist_position invalid for non-WAITLIST
    with pytest.raises(ValidationError, match="waitlist_position"):
        DecisionResult(
            call_id="call-20-rej",
            visit_id=20,
            customer_id=10,
            decision=DecisionType.REJECT,
            reason="DNC customer",
            waitlist_position=1,
        )

    # URGENT_ESCALATION and HUMAN_REVIEW require requires_human_review=True
    with pytest.raises(ValidationError, match="requires_human_review"):
        DecisionResult(
            call_id="call-20-urg",
            visit_id=20,
            customer_id=10,
            decision=DecisionType.URGENT_ESCALATION,
            reason="Burning smell",
            requires_human_review=False,
        )

    with pytest.raises(ValidationError, match="requires_human_review"):
        DecisionResult(
            call_id="call-20-hr",
            visit_id=20,
            customer_id=10,
            decision=DecisionType.HUMAN_REVIEW,
            reason="Missing details",
            requires_human_review=False,
        )


def test_serialization_roundtrip_and_graph_state_compatibility() -> None:
    ts = datetime(2026, 12, 28, 14, 35, tzinfo=timezone.utc)
    result = DecisionResult(
        call_id="call-20-rt",
        visit_id=20,
        customer_id=10,
        decision=DecisionType.URGENT_ESCALATION,
        reason="Urgent safety hazard reported in B2.",
        scheduled_date=date(2026, 12, 30),
        requested_slot="14:00-16:00",
        requires_human_review=True,
        decided_at=ts,
    )
    restored = DecisionResult.model_validate_json(result.model_dump_json())
    assert restored == result
    assert restored.decision == DecisionType.URGENT_ESCALATION

    summary = DecisionDayEvaluation(
        scheduled_date=date(2026, 12, 30),
        total_evaluated=1,
        scheduled_count=0,
        waitlisted_count=0,
        urgent_escalated_count=1,
        human_review_count=0,
        rejected_count=0,
        decisions=[result],
    )
    assert DecisionDayEvaluation.model_validate_json(summary.model_dump_json()) == summary

    graph_state: DecisionGraphState = {
        "call_id": result.call_id,
        "booking_context": _sample_booking().model_dump(mode="json"),
        "customer_dnc": False,
        "decision_result": result.model_dump(mode="json"),
        "decision_type": result.decision.value,
        "requires_human_review": True,
        "decision_reason": result.reason,
    }
    assert graph_state["decision_type"] == "urgent_escalation"
