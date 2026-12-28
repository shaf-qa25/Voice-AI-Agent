"""Comprehensive unit tests for Phase B2 Step 3 Detail Agent logic."""

from datetime import date, datetime, timezone

import pytest

from app.schemas.calling import BookingContext, CustomerContext
from app.schemas.detail import (
    DetailField,
    DetailStatus,
    FieldConfidenceSource,
    VALID_TIME_SLOTS,
)
from app.services.detail_extractor import (
    detect_safety_hazard,
    extract_appliance_type,
    extract_detail_observations,
    extract_preferred_date,
    extract_preferred_time_slot,
)
from app.services.detail_service import DetailService

REF_DATE = date(2026, 12, 28)
NOW = datetime(2026, 12, 28, 14, 0, tzinfo=timezone.utc)


def _make_state(
    *,
    language: str = "hinglish",
    existing_appliance: str | None = None,
    max_turns: int = 5,
):
    customer = CustomerContext(
        customer_id=10,
        name="Aarav Sharma",
        phone="+919876543210",
        preferred_language=language,  # type: ignore[arg-type]
    )
    booking = BookingContext(
        booking_id=20,
        booking_date=date(2026, 12, 30),
        current_status="confirmed",
        assigned_slot="10:00-12:00",
    )
    return DetailService().create_initial_state(
        call_id="call-b2-step3",
        customer=customer,
        booking=booking,
        existing_appliance_type=existing_appliance,
        max_turns=max_turns,
    )


def test_english_extraction_complete() -> None:
    svc = DetailService()
    state = _make_state(language="english")
    res = svc.process_turn(
        state,
        "My AC is not cooling, Indiranagar, near Metro Station, tomorrow 14:00-16:00",
        reference_date=REF_DATE,
        timestamp=NOW,
    )
    assert res.ready_for_decision is True
    assert res.status == DetailStatus.READY_FOR_DECISION
    assert res.handoff_payload is not None
    d = res.handoff_payload.details
    assert d.appliance_type == "AC"
    assert d.appliance_problem == "Not cooling"
    assert d.address_area == "Indiranagar"
    assert d.address_landmark == "Near Metro Station"
    assert d.preferred_date == date(2026, 12, 29)
    assert d.preferred_time_slot == "14:00-16:00"
    assert res.next_question is None


def test_hindi_extraction_complete() -> None:
    svc = DetailService()
    state = _make_state(language="hindi")
    res = svc.process_turn(
        state,
        "फ्रिज ठंडा नहीं कर रहा, गोमती नगर, मंदिर के पास, कल 14:00-16:00",
        reference_date=REF_DATE,
        timestamp=NOW,
    )
    assert res.ready_for_decision is True
    assert res.handoff_payload is not None
    d = res.handoff_payload.details
    assert d.appliance_type == "Refrigerator"
    assert d.appliance_problem == "Not cooling"
    assert d.address_area == "गोमती नगर"
    assert d.address_landmark == "मंदिर के पास"
    assert d.preferred_date == date(2026, 12, 29)
    assert d.preferred_time_slot == "14:00-16:00"


def test_hinglish_extraction_complete() -> None:
    svc = DetailService()
    state = _make_state(language="hinglish")
    res = svc.process_turn(
        state,
        "Washing machine mein pani leak ho raha hai, Koramangala, Forum Mall ke paas, parso 2 se 4",
        reference_date=REF_DATE,
        timestamp=NOW,
    )
    assert res.ready_for_decision is True
    d = res.handoff_payload.details  # type: ignore[union-attr]
    assert d.appliance_type == "Washing Machine"
    assert d.appliance_problem == "Water leaking"
    assert d.address_area == "Koramangala"
    assert d.preferred_date == date(2026, 12, 30)
    assert d.preferred_time_slot == "14:00-16:00"


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("split ac issue", "AC"),
        ("air conditioner", "AC"),
        ("fridge", "Refrigerator"),
        ("water purifier", "RO Water Purifier"),
        ("ro filter", "RO Water Purifier"),
        ("water heater", "Geyser"),
        ("washer", "Washing Machine"),
        ("oven", "Microwave"),
        ("गीज़र", "Geyser"),
        ("एसी", "AC"),
    ],
)
def test_appliance_aliases(text: str, expected: str) -> None:
    assert extract_appliance_type(text) == expected


def test_prefilled_appliance_and_customer_correction() -> None:
    svc = DetailService()
    state = _make_state(language="english", existing_appliance="AC")
    assert state.details.appliance_type == "AC"
    assert state.field_sources[DetailField.APPLIANCE_TYPE] == FieldConfidenceSource.EXISTING_BOOKING
    assert DetailField.APPLIANCE_TYPE not in state.missing_fields

    # Customer corrects pre-filled appliance
    res = svc.process_turn(
        state,
        "Actually it is my refrigerator, not cooling",
        reference_date=REF_DATE,
        timestamp=NOW,
    )
    assert res.state.details.appliance_type == "Refrigerator"
    assert res.state.field_sources[DetailField.APPLIANCE_TYPE] == FieldConfidenceSource.EXPLICIT_CUSTOMER
    assert res.state.details.appliance_problem == "Not cooling"
    # Input state not mutated
    assert state.details.appliance_type == "AC"


def test_explicit_landmark_refusal_allows_handoff_without_reasking() -> None:
    svc = DetailService()
    state = _make_state(language="english", existing_appliance="AC")

    r1 = svc.process_turn(
        state,
        "Not cooling, Indiranagar, tomorrow 11:00-13:00",
        reference_date=REF_DATE,
        timestamp=NOW,
    )
    assert r1.ready_for_decision is False
    assert r1.state.missing_fields == [DetailField.ADDRESS_LANDMARK]
    assert "landmark" in (r1.next_question or "").lower()

    # Customer explicitly refuses landmark -> handoff succeeds with landmark=None
    r2 = svc.process_turn(
        r1.state,
        "I don't want to share a landmark",
        reference_date=REF_DATE,
        timestamp=NOW,
    )
    assert r2.ready_for_decision is True
    assert r2.status == DetailStatus.READY_FOR_DECISION
    assert r2.handoff_payload is not None
    assert r2.handoff_payload.details.address_landmark is None
    assert r2.handoff_payload.refused_fields == [DetailField.ADDRESS_LANDMARK]


def test_area_refusal_escalates_to_human() -> None:
    svc = DetailService()
    state = _make_state(language="english", existing_appliance="AC")
    res = svc.process_turn(
        state,
        "I don't want to share my address",
        reference_date=REF_DATE,
        timestamp=NOW,
    )
    assert res.status == DetailStatus.ESCALATED_REFUSAL
    assert res.human_escalation_required is True
    assert res.ready_for_decision is False
    assert res.handoff_payload is None


@pytest.mark.parametrize(
    "vague",
    ["after lunch maybe", "lunch ke baad", "evening", "subah", "anytime"],
)
def test_vague_time_never_confirmed(vague: str) -> None:
    slot, excerpt = extract_preferred_time_slot(vague)
    assert slot is None
    assert excerpt is not None


@pytest.mark.parametrize(
    ("text", "expected_slot"),
    [
        ("09:00-11:00", "09:00-11:00"),
        ("9 to 11", "09:00-11:00"),
        ("11 se 1", "11:00-13:00"),
        ("2-4", "14:00-16:00"),
        ("4 to 6 pm", "16:00-18:00"),
    ],
)
def test_canonical_time_slot_extraction(text: str, expected_slot: str) -> None:
    slot, vague = extract_preferred_time_slot(text)
    assert slot == expected_slot
    assert slot in VALID_TIME_SLOTS
    assert vague is None


@pytest.mark.parametrize(
    ("text", "expected_date"),
    [
        ("today", date(2026, 12, 28)),
        ("aaj", date(2026, 12, 28)),
        ("आज", date(2026, 12, 28)),
        ("tomorrow", date(2026, 12, 29)),
        ("kal", date(2026, 12, 29)),
        ("कल", date(2026, 12, 29)),
        ("day after tomorrow", date(2026, 12, 30)),
        ("parso", date(2026, 12, 30)),
        ("परसों", date(2026, 12, 30)),
        ("2027-01-05", date(2027, 1, 5)),
    ],
)
def test_relative_and_explicit_date_parsing(text: str, expected_date: date) -> None:
    parsed, vague = extract_preferred_date(text, reference_date=REF_DATE)
    assert parsed == expected_date
    assert vague is None


def test_ambiguous_problem_and_time_recorded_as_candidates() -> None:
    obs, _refused, safety = extract_detail_observations(
        "AC mein kuch problem hai, after lunch maybe, next week",
        turn_number=1,
        reference_date=REF_DATE,
    )
    assert safety is None
    by_field = {o.field: o for o in obs}
    assert by_field[DetailField.APPLIANCE_TYPE].is_ambiguous is False
    assert by_field[DetailField.APPLIANCE_PROBLEM].is_ambiguous is True
    assert by_field[DetailField.PREFERRED_TIME_SLOT].is_ambiguous is True
    assert by_field[DetailField.PREFERRED_DATE].is_ambiguous is True


@pytest.mark.parametrize(
    "hazard_text",
    [
        "There is a burning smell from my AC",
        "Smoke is coming out of the washing machine",
        "I saw sparks near the plug",
        "I got an electric shock",
        "Gas leakage in the fridge",
        "AC se jalne ki smell aur dhuan aa raha hai",
        "फ्रिज से गैस लीक हो रही है",
        "वॉशिंग मशीन में चिंगारी और करंट है",
    ],
)
def test_safety_detection_multilingual(hazard_text: str) -> None:
    assert detect_safety_hazard(hazard_text) is not None


def test_safety_escalation_runs_before_normal_extraction() -> None:
    svc = DetailService()
    state = _make_state(language="hinglish", existing_appliance="AC")
    res = svc.process_turn(
        state,
        "AC se jalne ki smell aa rahi hai, Indiranagar, Metro ke paas, kal 14:00-16:00",
        reference_date=REF_DATE,
        timestamp=NOW,
    )
    assert res.urgency_flag is True
    assert res.human_escalation_required is True
    assert res.status == DetailStatus.ESCALATED_URGENT
    assert res.ready_for_decision is False
    assert res.handoff_payload is None
    assert res.escalation_reason is not None
    # Details must not be committed as a normal ready handoff
    assert res.state.details.preferred_time_slot is None


def test_multi_turn_followups_do_not_repeat_and_respect_max_turns() -> None:
    svc = DetailService()
    state = _make_state(language="english", max_turns=3)

    r1 = svc.process_turn(state, "My AC is not cooling", reference_date=REF_DATE, timestamp=NOW)
    assert r1.status == DetailStatus.COLLECTING
    assert r1.state.last_asked_field == DetailField.ADDRESS_AREA
    assert r1.state.turn_count == 1
    assert "area" in (r1.next_question or "").lower()
    # Must not re-ask appliance type/problem
    assert "which appliance" not in (r1.next_question or "").lower()

    r2 = svc.process_turn(r1.state, "Indiranagar, near Metro", reference_date=REF_DATE, timestamp=NOW)
    assert r2.state.last_asked_field == DetailField.PREFERRED_DATE
    assert r2.state.turn_count == 2
    assert r2.ready_for_decision is False

    # Turn 3 hits max_turns with slot still missing -> escalates
    r3 = svc.process_turn(r2.state, "tomorrow, after lunch maybe", reference_date=REF_DATE, timestamp=NOW)
    assert r3.status == DetailStatus.INCOMPLETE_MAX_TURNS
    assert r3.human_escalation_required is True
    assert r3.ready_for_decision is False
    assert r3.handoff_payload is None
    assert r3.state.details.preferred_time_slot is None
    assert r3.state.ambiguous_candidates[DetailField.PREFERRED_TIME_SLOT] == "after lunch maybe"
    assert len(r3.state.conversation_history) == 6
