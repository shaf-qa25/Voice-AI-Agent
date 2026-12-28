"""Comprehensive unit tests for Phase B3 Step 3 deterministic DecisionService."""

from datetime import date, datetime, timezone

from app.schemas.calling import (
    BookingContext,
    CallIntent,
    CallingAction,
    CallingDecisionResult,
    CallingOutcome,
)
from app.schemas.decision import (
    DecisionInput,
    DecisionType,
    DetailUrgencyContext,
    ExistingBookingSlot,
    TechnicianAvailability,
    WaitlistCandidate,
)
from app.schemas.detail import CollectedApplianceDetails, DetailHandoffPayload
from app.services.decision_service import DecisionService

TARGET_DATE = date(2026, 12, 30)
NOW = datetime(2026, 12, 28, 15, 0, tzinfo=timezone.utc)


def _techs() -> list[TechnicianAvailability]:
    return [
        TechnicianAvailability(
            technician_id=1,
            name="Ravi",
            skills=["AC", "Refrigerator"],
            available_slots=["09:00-11:00", "11:00-13:00", "14:00-16:00", "16:00-18:00"],
        ),
        TechnicianAvailability(
            technician_id=2,
            name="Suresh",
            skills=["AC", "Washing Machine"],
            available_slots=["09:00-11:00", "14:00-16:00", "16:00-18:00"],
        ),
        TechnicianAvailability(
            technician_id=3,
            name="Anil",
            skills=["Microwave", "RO Water Purifier", "Geyser", "Washing Machine"],
            available_slots=["09:00-11:00", "11:00-13:00", "14:00-16:00"],
        ),
    ]


def _waitlist() -> list[WaitlistCandidate]:
    return [
        WaitlistCandidate(
            waiting_list_id=1,
            customer_id=201,
            appliance_type="AC",
            preferred_date=TARGET_DATE,
            preferred_slot="09:00-11:00",
            priority="normal",
            created_at=datetime(2026, 12, 28, 9, 0, tzinfo=timezone.utc),
        ),
        WaitlistCandidate(
            waiting_list_id=2,
            customer_id=202,
            appliance_type="AC",
            preferred_date=TARGET_DATE,
            preferred_slot="09:00-11:00",
            priority="urgent",
            created_at=datetime(2026, 12, 28, 10, 0, tzinfo=timezone.utc),
        ),
        WaitlistCandidate(
            waiting_list_id=3,
            customer_id=203,
            appliance_type="Washing Machine",
            preferred_date=TARGET_DATE,
            preferred_slot="14:00-16:00",
            priority="normal",
            created_at=datetime(2026, 12, 28, 10, 30, tzinfo=timezone.utc),
        ),
        WaitlistCandidate(
            waiting_list_id=4,
            customer_id=204,
            appliance_type="Dishwasher",
            preferred_date=TARGET_DATE,
            preferred_slot="16:00-18:00",
            priority="normal",
            created_at=datetime(2026, 12, 28, 11, 0, tzinfo=timezone.utc),
        ),
    ]


def _handoff(
    visit_id: int,
    customer_id: int,
    appliance: str = "AC",
    slot: str = "09:00-11:00",
) -> DetailHandoffPayload:
    return DetailHandoffPayload(
        call_id=f"call-{visit_id}",
        visit_id=visit_id,
        customer_id=customer_id,
        language="hinglish",
        details=CollectedApplianceDetails(
            appliance_type=appliance,
            appliance_problem="Not working",
            address_area="Indiranagar",
            address_landmark="Near Metro",
            preferred_date=TARGET_DATE,
            preferred_time_slot=slot,
        ),
    )


def _input(
    visit_id: int,
    customer_id: int,
    *,
    appliance: str = "AC",
    slot: str = "09:00-11:00",
    status: str = "confirmed",
    dnc: bool = False,
    calling: CallingDecisionResult | None = None,
    handoff: DetailHandoffPayload | None = None,
    urgency: DetailUrgencyContext | None = None,
    occupied: list[ExistingBookingSlot] | None = None,
    include_default_handoff: bool = True,
) -> DecisionInput:
    resolved_handoff = (
        handoff
        if handoff is not None
        else (_handoff(visit_id, customer_id, appliance, slot) if include_default_handoff else None)
    )
    return DecisionInput(
        call_id=f"call-{visit_id}",
        booking=BookingContext(
            booking_id=visit_id,
            booking_date=TARGET_DATE,
            current_status=status,  # type: ignore[arg-type]
            assigned_slot=slot,
        ),
        customer_dnc=dnc,
        calling_decision=calling,
        detail_handoff=resolved_handoff,
        detail_urgency=urgency,
        technicians=_techs(),
        occupied_slots=occupied or [],
        waitlist_candidates=_waitlist(),
    )


def test_dnc_takes_priority_over_urgency_and_handoff() -> None:
    svc = DecisionService()
    inp = _input(
        1,
        101,
        dnc=True,
        urgency=DetailUrgencyContext(urgency_flag=True, urgency_reason="Burning smell"),
    )
    res = svc.decide_visit(inp, decided_at=NOW)
    assert res.decision == DecisionType.REJECT
    assert res.assigned_slot is None
    assert res.technician_id is None


def test_cancellation_only_recommends_highest_priority_compatible_waitlist() -> None:
    svc = DecisionService()
    inp = _input(
        2,
        102,
        status="cancelled",
        slot="09:00-11:00",
        calling=CallingDecisionResult(
            call_id="call-2",
            detected_intent=CallIntent.CANCEL,
            proposed_action=CallingAction.REALLOCATE_SLOT,
            final_outcome=CallingOutcome.CANCELLED,
        ),
        occupied=[
            ExistingBookingSlot(visit_id=2, technician_id=1, scheduled_date=TARGET_DATE, time_slot="09:00-11:00")
        ],
    )
    res = svc.decide_visit(inp, decided_at=NOW)
    assert res.decision == DecisionType.REJECT
    # Urgent AC candidate #2 outranks earlier normal AC candidate #1
    assert res.waitlist_backfill_candidate_id == 2
    assert res.assigned_slot is None
    assert res.technician_id is None


def test_urgent_escalation_bypasses_scheduling() -> None:
    svc = DecisionService()
    inp = _input(
        3,
        103,
        urgency=DetailUrgencyContext(
            urgency_flag=True,
            urgency_reason="Smoke from AC unit",
            human_escalation_required=True,
            escalation_reason="Safety hazard",
        ),
    )
    res = svc.decide_visit(inp, decided_at=NOW)
    assert res.decision == DecisionType.URGENT_ESCALATION
    assert res.requires_human_review is True
    assert res.assigned_slot is None
    assert res.technician_id is None


def test_human_review_for_missing_handoff_or_skill_mismatch() -> None:
    svc = DecisionService()
    # Missing handoff
    missing_inp = _input(4, 104, include_default_handoff=False)
    r_missing = svc.decide_visit(missing_inp, decided_at=NOW)
    assert r_missing.decision == DecisionType.HUMAN_REVIEW
    assert r_missing.requires_human_review is True

    # Skill mismatch (no technician supports Dishwasher)
    mismatch_inp = _input(5, 105, appliance="Dishwasher")
    r_mismatch = svc.decide_visit(mismatch_inp, decided_at=NOW)
    assert r_mismatch.decision == DecisionType.HUMAN_REVIEW
    assert r_mismatch.requires_human_review is True
    assert "Dishwasher" in r_mismatch.reason


def test_lowest_technician_id_selected_and_full_slot_waitlists_with_alternatives() -> None:
    svc = DecisionService()
    # Both Ravi (1) and Suresh (2) support AC at 09:00-11:00 -> Ravi (1) wins
    r1 = svc.decide_visit(_input(10, 110, appliance="AC", slot="09:00-11:00"), decided_at=NOW)
    assert r1.decision == DecisionType.SCHEDULE
    assert r1.technician_id == 1
    assert r1.technician_name == "Ravi"

    # Both AC techs occupied at 09:00-11:00 -> WAITLIST with alternatives (never changes slot!)
    full_inp = _input(
        11,
        111,
        appliance="AC",
        slot="09:00-11:00",
        occupied=[
            ExistingBookingSlot(visit_id=10, technician_id=1, scheduled_date=TARGET_DATE, time_slot="09:00-11:00"),
            ExistingBookingSlot(visit_id=12, technician_id=2, scheduled_date=TARGET_DATE, time_slot="09:00-11:00"),
        ],
    )
    r_wait = svc.decide_visit(full_inp, decided_at=NOW)
    assert r_wait.decision == DecisionType.WAITLIST
    assert r_wait.requested_slot == "09:00-11:00"
    assert r_wait.assigned_slot is None
    assert r_wait.technician_id is None
    assert r_wait.waitlist_position == 3
    assert len(r_wait.suggested_alternatives) > 0


def test_existing_assignment_is_idempotent() -> None:
    svc = DecisionService()
    inp = _input(
        15,
        115,
        occupied=[
            ExistingBookingSlot(visit_id=15, technician_id=2, scheduled_date=TARGET_DATE, time_slot="14:00-16:00")
        ],
    )
    res = svc.decide_visit(inp, decided_at=NOW)
    assert res.decision == DecisionType.SCHEDULE
    assert res.technician_id == 2
    assert res.assigned_slot == "14:00-16:00"


def test_assignment_scenario_10_bookings_3_techs_4_waitlist_no_double_booking() -> None:
    svc = DecisionService()
    bookings = [
        _input(1, 101, appliance="AC", slot="09:00-11:00"),
        _input(2, 102, appliance="AC", slot="09:00-11:00"),
        _input(3, 103, appliance="AC", slot="09:00-11:00"),  # slot full -> WAITLIST
        _input(4, 104, appliance="Refrigerator", slot="11:00-13:00"),
        _input(5, 105, appliance="Washing Machine", slot="14:00-16:00"),
        _input(6, 106, appliance="Microwave", slot="09:00-11:00"),
        _input(7, 107, appliance="Geyser", slot="11:00-13:00"),
        _input(8, 108, status="cancelled", appliance="AC", slot="14:00-16:00"),  # REJECT + recommend
        _input(9, 109, dnc=True, appliance="AC", slot="16:00-18:00"),  # REJECT (DNC)
        _input(
            10,
            110,
            appliance="AC",
            slot="16:00-18:00",
            urgency=DetailUrgencyContext(urgency_flag=True, urgency_reason="Gas smell"),
        ),  # URGENT_ESCALATION
    ]

    summary = svc.evaluate_day_schedule(TARGET_DATE, bookings, decided_at=NOW)
    assert summary.total_evaluated == 10
    assert summary.scheduled_count == 6
    assert summary.waitlisted_count == 1
    assert summary.urgent_escalated_count == 1
    assert summary.rejected_count == 2
    assert summary.human_review_count == 0

    # Zero overlapping (technician_id, scheduled_date, time_slot) pairs across all SCHEDULE decisions
    assigned_pairs = [
        (d.technician_id, d.scheduled_date, d.assigned_slot)
        for d in summary.decisions
        if d.decision == DecisionType.SCHEDULE
    ]
    assert len(assigned_pairs) == len(set(assigned_pairs))
