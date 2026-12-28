"""Unit tests for Phase B2 Step 2 Detail Agent models and state."""

from datetime import date, datetime, timezone

import pytest
from pydantic import ValidationError

from app.graph.state import DetailGraphState
from app.schemas.calling import BookingContext, CustomerContext, MessageReference
from app.schemas.detail import (
    CollectedApplianceDetails,
    DetailField,
    DetailHandoffPayload,
    DetailState,
    DetailStatus,
    DetailTurnResult,
    FieldConfidenceSource,
    FieldObservation,
    VALID_TIME_SLOTS,
)


def _sample_customer() -> CustomerContext:
    return CustomerContext(
        customer_id=101,
        name="Aarav Sharma",
        phone="+919876543210",
        preferred_language="hinglish",
    )


def _sample_booking() -> BookingContext:
    return BookingContext(
        booking_id=501,
        booking_date=date(2026, 12, 30),
        current_status="confirmed",
        assigned_slot="10:00-12:00",
    )


def _complete_details(*, landmark: str | None = "Near Metro Station") -> CollectedApplianceDetails:
    return CollectedApplianceDetails(
        appliance_type="AC",
        appliance_problem="Not cooling",
        address_area="Indiranagar",
        address_landmark=landmark,
        preferred_date=date(2026, 12, 29),
        preferred_time_slot="14:00-16:00",
    )


def test_collected_details_no_invented_defaults_and_blank_normalized() -> None:
    empty = CollectedApplianceDetails()
    assert empty.appliance_type is None
    assert empty.appliance_problem is None
    assert empty.address_area is None
    assert empty.address_landmark is None
    assert empty.preferred_date is None
    assert empty.preferred_time_slot is None

    blanked = CollectedApplianceDetails(
        appliance_type="   ",
        address_area="  ",
        address_landmark="",
        preferred_time_slot="   ",
    )
    assert blanked.appliance_type is None
    assert blanked.address_area is None
    assert blanked.address_landmark is None
    assert blanked.preferred_time_slot is None


@pytest.mark.parametrize("slot", VALID_TIME_SLOTS)
def test_canonical_time_slots_accepted(slot: str) -> None:
    details = CollectedApplianceDetails(preferred_time_slot=f"  {slot}  ")
    assert details.preferred_time_slot == slot


@pytest.mark.parametrize("bad_slot", ["after lunch", "10:00-12:00", "2pm", "morning", "14:00-15:00"])
def test_non_canonical_time_slots_rejected(bad_slot: str) -> None:
    with pytest.raises(ValidationError, match="preferred_time_slot"):
        CollectedApplianceDetails(preferred_time_slot=bad_slot)


def test_field_observation_validation() -> None:
    obs = FieldObservation(
        field=DetailField.PREFERRED_TIME_SLOT,
        value="after lunch maybe",
        source=FieldConfidenceSource.UNCONFIRMED_CANDIDATE,
        is_ambiguous=True,
        raw_excerpt="after lunch maybe",
        turn_number=2,
    )
    assert obs.field == DetailField.PREFERRED_TIME_SLOT
    assert obs.is_ambiguous is True

    with pytest.raises(ValidationError):
        FieldObservation(
            field=DetailField.ADDRESS_AREA,
            value="   ",
            source=FieldConfidenceSource.EXPLICIT_CUSTOMER,
            raw_excerpt="area",
            turn_number=1,
        )

    with pytest.raises(ValidationError):
        FieldObservation(
            field=DetailField.ADDRESS_AREA,
            value="Indiranagar",
            source=FieldConfidenceSource.EXPLICIT_CUSTOMER,
            raw_excerpt="Indiranagar",
            turn_number=0,
        )


def test_handoff_payload_validation_rules() -> None:
    ts = datetime(2026, 12, 28, 14, 0, tzinfo=timezone.utc)
    payload = DetailHandoffPayload(
        call_id="call-501",
        visit_id=501,
        customer_id=101,
        language="hinglish",
        details=_complete_details(),
        field_sources={DetailField.APPLIANCE_TYPE: FieldConfidenceSource.EXISTING_BOOKING},
        collected_at=ts,
    )
    assert payload.details.preferred_time_slot == "14:00-16:00"

    # Landmark may be null ONLY when explicitly refused
    with pytest.raises(ValidationError, match="address_landmark"):
        DetailHandoffPayload(
            call_id="call-501",
            visit_id=501,
            customer_id=101,
            language="hinglish",
            details=_complete_details(landmark=None),
        )

    refused_ok = DetailHandoffPayload(
        call_id="call-501",
        visit_id=501,
        customer_id=101,
        language="hinglish",
        details=_complete_details(landmark=None),
        refused_fields=[DetailField.ADDRESS_LANDMARK],
    )
    assert refused_ok.details.address_landmark is None
    assert refused_ok.refused_fields == [DetailField.ADDRESS_LANDMARK]

    # Missing required field rejected
    incomplete = _complete_details().model_copy(update={"preferred_date": None})
    with pytest.raises(ValidationError, match="preferred_date"):
        DetailHandoffPayload(
            call_id="call-501",
            visit_id=501,
            customer_id=101,
            language="hinglish",
            details=incomplete,
        )

    # Urgent safety hazard cannot be handed off as normal booking
    with pytest.raises(ValidationError, match="Urgent"):
        DetailHandoffPayload(
            call_id="call-501",
            visit_id=501,
            customer_id=101,
            language="hinglish",
            details=_complete_details(),
            urgency_flag=True,
        )


def test_detail_state_defaults_and_turn_result_invariants() -> None:
    state = DetailState(
        call_id="call-d-1",
        customer=_sample_customer(),
        booking=_sample_booking(),
    )
    assert state.status == DetailStatus.COLLECTING
    assert state.turn_count == 0
    assert state.max_turns == 5
    assert state.ambiguous_candidates == {}
    assert state.refused_fields == []
    assert state.urgency_flag is False
    assert state.human_escalation_required is False

    # Escalation requires non-empty escalation_reason
    with pytest.raises(ValidationError, match="escalation_reason"):
        DetailTurnResult(
            state=state,
            status=DetailStatus.ESCALATED_URGENT,
            urgency_flag=True,
            human_escalation_required=True,
            escalation_reason="   ",
        )

    # ready_for_decision requires handoff_payload
    with pytest.raises(ValidationError, match="handoff_payload"):
        DetailTurnResult(
            state=state,
            status=DetailStatus.READY_FOR_DECISION,
            ready_for_decision=True,
        )

    # ready_for_decision cannot coexist with urgency_flag
    payload = DetailHandoffPayload(
        call_id="call-d-1",
        visit_id=501,
        customer_id=101,
        language="hinglish",
        details=_complete_details(),
    )
    with pytest.raises(ValidationError, match="ready_for_decision"):
        DetailTurnResult(
            state=state,
            status=DetailStatus.READY_FOR_DECISION,
            ready_for_decision=True,
            handoff_payload=payload,
            urgency_flag=True,
        )


def test_serialization_roundtrip_and_graph_state_compatibility() -> None:
    ts = datetime(2026, 12, 28, 14, 15, tzinfo=timezone.utc)
    state = DetailState(
        call_id="call-rt-d1",
        customer=_sample_customer(),
        booking=_sample_booking(),
        details=_complete_details(landmark=None),
        field_sources={
            DetailField.APPLIANCE_TYPE: FieldConfidenceSource.EXISTING_BOOKING,
            DetailField.PREFERRED_DATE: FieldConfidenceSource.EXPLICIT_CUSTOMER,
        },
        ambiguous_candidates={DetailField.ADDRESS_LANDMARK: "declined"},
        refused_fields=[DetailField.ADDRESS_LANDMARK],
        status=DetailStatus.READY_FOR_DECISION,
        turn_count=2,
        conversation_history=[
            MessageReference(
                message_id="m1",
                role="customer",
                content="AC not cooling, Indiranagar, tomorrow 2-4pm",
                language="english",
                timestamp=ts,
            )
        ],
        updated_at=ts,
    )
    payload = DetailHandoffPayload(
        call_id=state.call_id,
        visit_id=501,
        customer_id=101,
        language="hinglish",
        details=state.details,
        field_sources=state.field_sources,
        refused_fields=state.refused_fields,
        collected_at=ts,
    )
    turn_result = DetailTurnResult(
        state=state,
        status=DetailStatus.READY_FOR_DECISION,
        ready_for_decision=True,
        handoff_payload=payload,
        extracted_updates={DetailField.PREFERRED_TIME_SLOT: "14:00-16:00"},
    )

    restored = DetailTurnResult.model_validate_json(turn_result.model_dump_json())
    assert restored == turn_result
    assert restored.handoff_payload is not None
    assert restored.handoff_payload.details.preferred_date == date(2026, 12, 29)
    assert restored.state.refused_fields == [DetailField.ADDRESS_LANDMARK]

    graph_state: DetailGraphState = {
        "call_id": state.call_id,
        "customer_context": state.customer.model_dump(mode="json"),
        "booking_context": state.booking.model_dump(mode="json"),
        "details": state.details.model_dump(mode="json"),
        "detail_status": state.status.value,
        "refused_fields": [f.value for f in state.refused_fields],
        "handoff_payload": payload.model_dump(mode="json"),
    }
    assert graph_state["detail_status"] == "ready_for_decision"
