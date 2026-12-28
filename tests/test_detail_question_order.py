"""Regression tests for DetailService question order when problem is vague or missing."""

from datetime import date

from app.schemas.calling import BookingContext, CustomerContext
from app.schemas.detail import DetailField, DetailStatus
from app.services.detail_service import DetailService

REF_DATE = date(2026, 12, 28)
TARGET_DATE = date(2026, 12, 30)


def _initial_state(appliance_type: str = "AC", language: str = "hinglish"):
    service = DetailService()
    return service, service.create_initial_state(
        call_id="dq-test",
        customer=CustomerContext(
            customer_id=1,
            name="Test Customer",
            phone="+919876543210",
            preferred_language=language,
        ),
        booking=BookingContext(
            booking_id=10,
            booking_date=TARGET_DATE,
            current_status="scheduled",
            assigned_slot="09:00-11:00",
            appliance_type=appliance_type,
        ),
        existing_appliance_type=appliance_type,
    )


def test_vague_ac_problem_asks_symptom_before_landmark() -> None:
    service, state = _initial_state(appliance_type="AC", language="hinglish")
    res = service.process_turn(state, "Mera AC kharab ho gaya hai.", reference_date=REF_DATE)

    assert res.status == DetailStatus.AWAITING_CLARIFICATION
    assert res.state.last_asked_field == DetailField.APPLIANCE_PROBLEM
    assert DetailField.APPLIANCE_PROBLEM in res.state.ambiguous_candidates
    assert "problem" in (res.next_question or "").lower()
    assert "thandi hawa" in (res.next_question or "").lower()
    assert "landmark" not in (res.next_question or "").lower()


def test_vague_washing_machine_problem_asks_symptom_before_landmark() -> None:
    service, state = _initial_state(appliance_type="Washing Machine", language="hinglish")
    res = service.process_turn(
        state, "Meri washing machine mein kuch problem hai.", reference_date=REF_DATE
    )

    assert res.status == DetailStatus.AWAITING_CLARIFICATION
    assert res.state.last_asked_field == DetailField.APPLIANCE_PROBLEM
    assert "washing machine" in (res.next_question or "").lower()
    assert "landmark" not in (res.next_question or "").lower()


def test_confirmed_symptom_moves_to_area_and_landmark() -> None:
    service, state = _initial_state(appliance_type="AC", language="hinglish")
    res = service.process_turn(
        state, "AC se thandi hawa nahi aa rahi.", reference_date=REF_DATE
    )

    assert res.state.details.appliance_problem == "Not cooling"
    assert res.state.last_asked_field == DetailField.ADDRESS_AREA
    assert "area" in (res.next_question or "").lower()
    assert "landmark" in (res.next_question or "").lower()


def test_vague_problem_then_confirmed_symptom_progresses_cleanly() -> None:
    service, state = _initial_state(appliance_type="AC", language="hinglish")

    t1 = service.process_turn(state, "Mera AC kharab ho gaya hai.", reference_date=REF_DATE)
    assert t1.state.last_asked_field == DetailField.APPLIANCE_PROBLEM
    assert t1.status == DetailStatus.AWAITING_CLARIFICATION

    t2 = service.process_turn(t1.state, "Thandi hawa nahi aa rahi.", reference_date=REF_DATE)
    assert t2.state.details.appliance_problem == "Not cooling"
    assert DetailField.APPLIANCE_PROBLEM not in t2.state.ambiguous_candidates
    assert t2.state.last_asked_field == DetailField.ADDRESS_AREA
    assert "landmark" in (t2.next_question or "").lower()


def test_safety_hazard_still_escalates_immediately() -> None:
    service, state = _initial_state(appliance_type="AC", language="hinglish")
    res = service.process_turn(
        state, "Mere AC se jalne ki smell aa rahi hai.", reference_date=REF_DATE
    )

    assert res.status == DetailStatus.ESCALATED_URGENT
    assert res.urgency_flag is True
    assert res.human_escalation_required is True
    assert res.ready_for_decision is False
