"""Unit tests for Phase B1 Calling Agent foundational models and state."""

from datetime import date, datetime, timezone

import pytest
from pydantic import ValidationError

from app.graph.state import CallingGraphState
from app.schemas.calling import (
    BookingContext,
    CallIntent,
    CallState,
    CallingAction,
    CallingDecisionResult,
    CallingOutcome,
    ConversationStatus,
    CustomerContext,
    CustomerResponse,
    MessageReference,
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
        current_status="scheduled",
        assigned_slot="10:00-12:00",
    )


def test_valid_customer_and_booking_context() -> None:
    customer = _sample_customer()
    booking = _sample_booking()

    assert customer.customer_id == 101
    assert customer.preferred_language == "hinglish"
    assert booking.booking_id == 501
    assert booking.assigned_slot == "10:00-12:00"

    booking_no_slot = BookingContext(
        booking_id=502,
        booking_date=date(2026, 12, 30),
        assigned_slot="   ",
    )
    assert booking_no_slot.current_status == "scheduled"
    assert booking_no_slot.assigned_slot is None


def test_missing_or_invalid_required_fields() -> None:
    with pytest.raises(ValidationError):
        CustomerContext(customer_id=0, name="Aarav", phone="+919876543210")

    with pytest.raises(ValidationError):
        CustomerContext(customer_id=1, name="   ", phone="+919876543210")

    with pytest.raises(ValidationError):
        CustomerContext(customer_id=1, name="Aarav", phone="12")

    with pytest.raises(ValidationError):
        CustomerContext(customer_id=1, name="Aarav", phone="   12")

    with pytest.raises(ValidationError):
        CustomerContext(customer_id=1, name="Aarav", phone="+919876543210", preferred_language="french")  # type: ignore[arg-type]

    with pytest.raises(ValidationError):
        BookingContext(booking_id=-1, booking_date=date(2026, 12, 30))

    with pytest.raises(ValidationError):
        BookingContext(booking_id=1, booking_date=date(2026, 12, 30), current_status="unknown")  # type: ignore[arg-type]

    with pytest.raises(ValidationError):
        CallState(call_id="   ", customer=_sample_customer(), booking=_sample_booking())

    with pytest.raises(ValidationError):
        CallState(
            call_id="call-1",
            customer=_sample_customer(),
            booking=_sample_booking(),
            retry_count=-1,
        )


def test_enum_validation_on_response_and_result() -> None:
    resp = CustomerResponse(
        raw_response="Haan ji, kal subah theek hai",
        detected_intent=CallIntent.CONFIRM,
        language="hinglish",
        confidence=0.94,
        dtmf_input="1",
    )
    assert resp.detected_intent == CallIntent.CONFIRM
    assert resp.confidence == 0.94

    with pytest.raises(ValidationError):
        CustomerResponse(raw_response="test", detected_intent="not_an_intent")  # type: ignore[arg-type]

    with pytest.raises(ValidationError):
        CustomerResponse(raw_response="test", confidence=1.5)

    with pytest.raises(ValidationError):
        CallingDecisionResult(
            call_id="call-1",
            detected_intent=CallIntent.CONFIRM,
            proposed_action="invalid_action",  # type: ignore[arg-type]
            final_outcome=CallingOutcome.CONFIRMED,
        )

    with pytest.raises(ValidationError):
        CallingDecisionResult(
            call_id="call-1",
            detected_intent=CallIntent.CONFIRM,
            proposed_action=CallingAction.COLLECT_DETAILS,
            final_outcome="invalid_outcome",  # type: ignore[arg-type]
        )


def test_default_call_state() -> None:
    state = CallState(
        call_id="call-default-001",
        customer=_sample_customer(),
        booking=_sample_booking(),
    )
    assert state.conversation_status == ConversationStatus.INITIATED
    assert state.retry_count == 0
    assert state.max_retries == 3
    assert state.dnc_requested is False
    assert state.dnc_reason is None
    assert state.conversation_history == []
    assert isinstance(state.started_at, datetime)
    assert isinstance(state.updated_at, datetime)


def test_calling_decision_requires_reason_for_human_review() -> None:
    with pytest.raises(ValidationError, match="reason"):
        CallingDecisionResult(
            call_id="call-esc-1",
            detected_intent=CallIntent.INVALID_INPUT,
            proposed_action=CallingAction.ESCALATE_HUMAN,
            final_outcome=CallingOutcome.ESCALATED_HUMAN,
            requires_human_review=True,
            reason="   ",
        )

    valid = CallingDecisionResult(
        call_id="call-esc-1",
        detected_intent=CallIntent.INVALID_INPUT,
        proposed_action=CallingAction.ESCALATE_HUMAN,
        final_outcome=CallingOutcome.ESCALATED_HUMAN,
        requires_human_review=True,
        reason="Maximum retry attempts reached without valid input.",
    )
    assert valid.requires_human_review is True
    assert valid.reason == "Maximum retry attempts reached without valid input."


def test_dnc_state_representation() -> None:
    state = CallState(
        call_id="call-dnc-001",
        customer=_sample_customer(),
        booking=_sample_booking(),
        conversation_status=ConversationStatus.STOPPED_DNC,
        dnc_requested=True,
        dnc_reason="Customer asked not to be called again.",
        conversation_history=[
            MessageReference(
                message_id="msg-1",
                role="customer",
                content="Please do not call me again.",
                language="english",
            )
        ],
    )
    result = CallingDecisionResult(
        call_id=state.call_id,
        detected_intent=CallIntent.DO_NOT_CALL,
        proposed_action=CallingAction.STOP_CONTACT,
        final_outcome=CallingOutcome.DO_NOT_CALL,
        dnc_requested=True,
        reason="Opt-out requested by customer.",
    )
    assert state.dnc_requested is True
    assert state.conversation_status == ConversationStatus.STOPPED_DNC
    assert state.dnc_reason == "Customer asked not to be called again."
    assert result.final_outcome == CallingOutcome.DO_NOT_CALL
    assert result.proposed_action == CallingAction.STOP_CONTACT
    assert result.dnc_requested is True


def test_serialization_and_deserialization_roundtrip() -> None:
    ts = datetime(2026, 12, 28, 12, 0, tzinfo=timezone.utc)
    state = CallState(
        call_id="call-rt-001",
        customer=_sample_customer(),
        booking=_sample_booking(),
        conversation_status=ConversationStatus.AWAITING_RESPONSE,
        retry_count=1,
        conversation_history=[
            MessageReference(
                message_id="m-001",
                role="agent",
                content="Namaste Aarav, kya aap kal visit confirm kar sakte hain?",
                language="hinglish",
                timestamp=ts,
            )
        ],
        started_at=ts,
        updated_at=ts,
    )

    raw_json = state.model_dump_json()
    restored = CallState.model_validate_json(raw_json)
    assert restored == state
    assert restored.conversation_status == ConversationStatus.AWAITING_RESPONSE
    assert restored.conversation_history[0].role == "agent"

    # Also verify LangGraph CallingGraphState compatibility
    graph_state: CallingGraphState = {
        "call_id": state.call_id,
        "customer_context": state.customer.model_dump(mode="json"),
        "booking_context": state.booking.model_dump(mode="json"),
        "conversation_status": state.conversation_status.value,
        "retry_count": state.retry_count,
        "dnc_requested": state.dnc_requested,
        "conversation_history": [m.model_dump(mode="json") for m in state.conversation_history],
    }
    assert graph_state["call_id"] == "call-rt-001"
    assert graph_state["conversation_status"] == "awaiting_response"


def test_calling_decision_serialization_roundtrip() -> None:
    ts = datetime(2026, 12, 28, 12, 30, tzinfo=timezone.utc)
    result = CallingDecisionResult(
        call_id="call-dec-rt-001",
        detected_intent=CallIntent.DO_NOT_CALL,
        proposed_action=CallingAction.STOP_CONTACT,
        final_outcome=CallingOutcome.DO_NOT_CALL,
        requires_human_review=True,
        reason="Customer requested immediate opt-out.",
        dnc_requested=True,
        retry_count=2,
        timestamp=ts,
    )

    raw_json = result.model_dump_json()
    restored = CallingDecisionResult.model_validate_json(raw_json)
    assert restored == result
    assert restored.detected_intent == CallIntent.DO_NOT_CALL
    assert restored.proposed_action == CallingAction.STOP_CONTACT
    assert restored.final_outcome == CallingOutcome.DO_NOT_CALL
    assert restored.requires_human_review is True
    assert restored.reason == "Customer requested immediate opt-out."
    assert restored.dnc_requested is True
    assert restored.retry_count == 2
    assert restored.timestamp == ts

    # Also verify round-trip with optional reason omitted
    minimal = CallingDecisionResult(
        call_id="call-dec-rt-002",
        detected_intent=CallIntent.CONFIRM,
        proposed_action=CallingAction.COLLECT_DETAILS,
        final_outcome=CallingOutcome.CONFIRMED,
        timestamp=ts,
    )
    restored_minimal = CallingDecisionResult.model_validate_json(minimal.model_dump_json())
    assert restored_minimal == minimal
    assert restored_minimal.reason is None
    assert restored_minimal.requires_human_review is False
    assert restored_minimal.dnc_requested is False
    assert restored_minimal.retry_count == 0
    assert restored_minimal.timestamp == ts
