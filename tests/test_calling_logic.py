"""Unit & edge-case tests for Phase B1 Step 2 deterministic intent detection and CallingService."""

from datetime import date, datetime, timezone

import pytest
from pydantic import ValidationError

from app.schemas.calling import (
    BookingContext,
    CallIntent,
    CallState,
    CallingAction,
    CallingOutcome,
    ConversationStatus,
    CustomerContext,
    CustomerResponse,
)
from app.services.calling_intent import detect_intent
from app.services.calling_service import CallingService


def _make_state(
    *,
    status: str = "scheduled",
    conversation_status: ConversationStatus = ConversationStatus.INITIATED,
    retry_count: int = 0,
    max_retries: int = 3,
    dnc_requested: bool = False,
    dnc_reason: str | None = None,
) -> CallState:
    return CallState(
        call_id="call-b1-step2",
        customer=CustomerContext(
            customer_id=10,
            name="Priya Verma",
            phone="+919876543210",
            preferred_language="hinglish",
        ),
        booking=BookingContext(
            booking_id=20,
            booking_date=date(2026, 12, 30),
            current_status=status,  # type: ignore[arg-type]
            assigned_slot="10:00-12:00",
        ),
        conversation_status=conversation_status,
        retry_count=retry_count,
        max_retries=max_retries,
        dnc_requested=dnc_requested,
        dnc_reason=dnc_reason,
    )


@pytest.mark.parametrize(
    ("text", "expected_intent", "expected_lang"),
    [
        # Pure English (must detect 'english' even when preferred_language='hinglish')
        ("Yes, please confirm the visit", CallIntent.CONFIRM, "english"),
        ("Cancel my booking please", CallIntent.CANCEL, "english"),
        ("Can we reschedule to next week?", CallIntent.RESCHEDULE, "english"),
        ("I changed my mind, won't be home", CallIntent.CHANGED_MIND, "english"),
        ("Please do not call me again", CallIntent.DO_NOT_CALL, "english"),
        ("Stop calling", CallIntent.DO_NOT_CALL, "english"),
        ("What is the charge for AC service?", CallIntent.FAQ_QUESTION, "english"),
        ("When will the technician arrive?", CallIntent.FAQ_QUESTION, "english"),
        # Hinglish
        ("Haan ji, kal subah pakka", CallIntent.CONFIRM, "hinglish"),
        ("Visit cancel kar do, ghar pe nahi hoon", CallIntent.CANCEL, "hinglish"),
        ("Doosra slot de do, kal nahi parso", CallIntent.RESCHEDULE, "hinglish"),
        ("Cancel nahi, bas time change karna hai", CallIntent.RESCHEDULE, "hinglish"),
        ("Abhi nahi, baad mein", CallIntent.RESCHEDULE, "hinglish"),
        ("Irada badal gaya, ab nahi chahiye", CallIntent.CHANGED_MIND, "hinglish"),
        ("Dobara call mat karo, pareshan mat karo", CallIntent.DO_NOT_CALL, "hinglish"),
        ("Dobara phone mat karna", CallIntent.DO_NOT_CALL, "hinglish"),
        ("Mujhe call nahi chahiye", CallIntent.DO_NOT_CALL, "hinglish"),
        ("AC gas refill ka kitna kharcha hai?", CallIntent.FAQ_QUESTION, "hinglish"),
        ("Technician kitne baje aayega?", CallIntent.FAQ_QUESTION, "hinglish"),
        # Hindi (Devanagari)
        ("हाँ, ठीक है आ जाइए", CallIntent.CONFIRM, "hindi"),
        ("मेरी बुकिंग रद्द कर दो", CallIntent.CANCEL, "hindi"),
        ("दूसरा स्लॉट दे दो, अगले हफ्ते", CallIntent.RESCHEDULE, "hindi"),
        ("इरादा बदल गया, अब नहीं चाहिए", CallIntent.CHANGED_MIND, "hindi"),
        ("दोबारा कॉल मत करो", CallIntent.DO_NOT_CALL, "hindi"),
        ("मुझे कॉल नहीं चाहिए", CallIntent.DO_NOT_CALL, "hindi"),
        ("सर्विस का कितना खर्चा है?", CallIntent.FAQ_QUESTION, "hindi"),
        # Negative confirmation / negated cancel (regression tests)
        ("I don't want to confirm", CallIntent.INVALID_INPUT, "english"),
        ("not confirmed", CallIntent.INVALID_INPUT, "english"),
        ("abhi confirm nahi karna", CallIntent.INVALID_INPUT, "hinglish"),
        ("Cancel mat karna", CallIntent.INVALID_INPUT, "hinglish"),
        ("don't cancel", CallIntent.INVALID_INPUT, "english"),
        ("रद्द मत करना", CallIntent.INVALID_INPUT, "hindi"),
        # Conditional / uncertain / mixed FAQ
        ("haan, agar kal subah ho toh", CallIntent.INVALID_INPUT, "hinglish"),
        ("shayad", CallIntent.INVALID_INPUT, "hinglish"),
        ("maybe", CallIntent.INVALID_INPUT, "english"),
        ("dekhte hain", CallIntent.INVALID_INPUT, "hinglish"),
        ("Haan confirm hai, par charge kitna hai?", CallIntent.FAQ_QUESTION, "hinglish"),
        # Ambiguous / very short / noise (fallback to preferred_language='hinglish')
        ("hmm", CallIntent.INVALID_INPUT, "hinglish"),
        ("acha", CallIntent.INVALID_INPUT, "hinglish"),
        ("okay", CallIntent.INVALID_INPUT, "hinglish"),
        ("???", CallIntent.INVALID_INPUT, "hinglish"),
        ("asdfghjkl", CallIntent.INVALID_INPUT, "hinglish"),
        # Spoken numbers in normal text must NOT be mistaken for DTMF 1/2/3
        ("I want 1 technician tomorrow", CallIntent.INVALID_INPUT, "english"),
        ("Room 2 is near the gate", CallIntent.INVALID_INPUT, "english"),
        ("My house number is 3", CallIntent.INVALID_INPUT, "english"),
    ],
)
def test_intent_detection_multilingual_and_edge_cases(
    text: str,
    expected_intent: CallIntent,
    expected_lang: str,
) -> None:
    resp = detect_intent(text, preferred_language="hinglish")
    assert resp.detected_intent == expected_intent
    assert resp.language == expected_lang


def test_intent_detection_no_answer_and_whitespace() -> None:
    assert detect_intent("", no_answer=False).detected_intent == CallIntent.NO_ANSWER
    assert detect_intent("   ").detected_intent == CallIntent.NO_ANSWER
    assert detect_intent(None, no_answer=True).detected_intent == CallIntent.NO_ANSWER
    assert detect_intent("   ", dtmf_input="   ").detected_intent == CallIntent.NO_ANSWER


@pytest.mark.parametrize(
    ("dtmf", "previously_confirmed", "expected_intent"),
    [
        ("1", False, CallIntent.CONFIRM),
        ("  1  ", False, CallIntent.CONFIRM),
        ("2", False, CallIntent.CANCEL),
        ("2", True, CallIntent.CHANGED_MIND),
        ("3", False, CallIntent.RESCHEDULE),
        ("7", False, CallIntent.INVALID_INPUT),
        ("9", False, CallIntent.INVALID_INPUT),
        ("0", False, CallIntent.INVALID_INPUT),
        ("*", False, CallIntent.INVALID_INPUT),
        ("#", False, CallIntent.INVALID_INPUT),
        ("12", False, CallIntent.INVALID_INPUT),
        ("1,2", False, CallIntent.INVALID_INPUT),
        ("abc", False, CallIntent.INVALID_INPUT),
    ],
)
def test_dtmf_handling_and_malformed_inputs(
    dtmf: str,
    previously_confirmed: bool,
    expected_intent: CallIntent,
) -> None:
    resp = detect_intent(dtmf_input=dtmf, previously_confirmed=previously_confirmed)
    assert resp.detected_intent == expected_intent
    assert resp.dtmf_input == dtmf.strip()


def test_dnc_text_overrides_valid_dtmf_input() -> None:
    resp = detect_intent("Please stop calling me", dtmf_input="1")
    assert resp.detected_intent == CallIntent.DO_NOT_CALL
    assert resp.language == "english"
    assert resp.dtmf_input == "1"


def test_unsupported_dtmf_with_confirm_text_stays_invalid() -> None:
    resp = detect_intent("Yes confirm", dtmf_input="7")
    assert resp.detected_intent == CallIntent.INVALID_INPUT
    assert resp.dtmf_input == "7"


def test_service_confirm_cancel_reschedule_and_immutability() -> None:
    svc = CallingService()
    initial = _make_state()

    confirmed_state, confirmed_dec = svc.handle_turn(initial, dtmf_input="1")
    assert confirmed_state.booking.current_status == "confirmed"
    assert confirmed_state.conversation_status == ConversationStatus.COMPLETED
    assert confirmed_dec.proposed_action == CallingAction.COLLECT_DETAILS
    assert confirmed_dec.final_outcome == CallingOutcome.CONFIRMED
    assert initial.booking.current_status == "scheduled"
    assert initial.conversation_history == []

    # Cancellation without prior confirmation is CANCEL (not CHANGED_MIND)
    cancelled_state, cancelled_dec = svc.handle_turn(initial, dtmf_input="2")
    assert cancelled_state.booking.current_status == "cancelled"
    assert cancelled_dec.detected_intent == CallIntent.CANCEL
    assert cancelled_dec.proposed_action == CallingAction.REALLOCATE_SLOT
    assert cancelled_dec.final_outcome == CallingOutcome.CANCELLED

    resched_state, resched_dec = svc.handle_turn(initial, dtmf_input="3")
    assert resched_state.booking.current_status == "rescheduled"
    assert resched_dec.proposed_action == CallingAction.COLLECT_DETAILS
    assert resched_dec.final_outcome == CallingOutcome.RESCHEDULE_REQUESTED


def test_multi_turn_changed_mind_and_latest_intent_wins() -> None:
    svc = CallingService()
    state0 = _make_state()

    # Confirm -> Cancel (changed mind)
    state1, dec1 = svc.handle_turn(state0, raw_response="Haan ji, confirm hai")
    assert dec1.final_outcome == CallingOutcome.CONFIRMED
    assert state1.booking.current_status == "confirmed"

    state2, dec2 = svc.handle_turn(state1, raw_response="Sorry, I won't be home tomorrow, cancel kar do")
    assert dec2.detected_intent == CallIntent.CHANGED_MIND
    assert dec2.final_outcome == CallingOutcome.CHANGED_MIND
    assert dec2.proposed_action == CallingAction.REALLOCATE_SLOT
    assert state2.booking.current_status == "cancelled"

    # Cancel -> Confirm again (latest explicit intent wins)
    state3, dec3 = svc.handle_turn(state2, raw_response="Actually yes, please confirm again")
    assert dec3.detected_intent == CallIntent.CONFIRM
    assert dec3.final_outcome == CallingOutcome.CONFIRMED
    assert state3.booking.current_status == "confirmed"

    # Confirm -> Reschedule
    state4, dec4 = svc.handle_turn(state3, raw_response="Please reschedule to next week")
    assert dec4.detected_intent == CallIntent.RESCHEDULE
    assert dec4.final_outcome == CallingOutcome.RESCHEDULE_REQUESTED
    assert state4.booking.current_status == "rescheduled"

    # Reschedule -> Cancel
    state5, dec5 = svc.handle_turn(state4, raw_response="Cancel my booking please")
    assert dec5.detected_intent == CallIntent.CANCEL
    assert dec5.final_outcome == CallingOutcome.CANCELLED
    assert state5.booking.current_status == "cancelled"

    # 5 turns x (customer + agent) = 10 messages in order
    assert len(state5.conversation_history) == 10
    assert [m.role for m in state5.conversation_history] == [
        "customer", "agent",
        "customer", "agent",
        "customer", "agent",
        "customer", "agent",
        "customer", "agent",
    ]


def test_dtmf_7_and_invalid_responses_do_not_change_booking_status() -> None:
    svc = CallingService()
    state = _make_state(status="scheduled")

    next_state, dec = svc.handle_turn(state, dtmf_input="7")
    assert dec.detected_intent == CallIntent.INVALID_INPUT
    assert dec.final_outcome == CallingOutcome.INVALID_INPUT
    assert dec.proposed_action == CallingAction.RETRY_CALL
    assert next_state.conversation_status == ConversationStatus.RETRY_SCHEDULED
    assert next_state.booking.current_status == "scheduled"
    assert next_state.retry_count == 1
    assert "7" in (dec.reason or "")

    # Negative confirmation must not confirm booking
    after_neg, dec_neg = svc.handle_turn(next_state, raw_response="I don't want to confirm")
    assert dec_neg.detected_intent == CallIntent.INVALID_INPUT
    assert after_neg.booking.current_status == "scheduled"
    assert after_neg.retry_count == 2


def test_no_answer_retry_boundaries_and_response_after_retry() -> None:
    svc = CallingService()
    state = _make_state(max_retries=3)

    # First & second no-answer schedule retries
    state, dec1 = svc.handle_turn(state, no_answer=True)
    assert state.retry_count == 1
    assert state.conversation_status == ConversationStatus.RETRY_SCHEDULED
    assert dec1.proposed_action == CallingAction.RETRY_CALL
    assert dec1.final_outcome == CallingOutcome.NO_ANSWER

    # Response received after retry was scheduled succeeds normally
    answered_state, answered_dec = svc.handle_turn(state, raw_response="Yes, confirm please")
    assert answered_state.booking.current_status == "confirmed"
    assert answered_state.conversation_status == ConversationStatus.COMPLETED
    assert answered_state.retry_count == 1
    assert answered_dec.final_outcome == CallingOutcome.CONFIRMED

    # Continue retrying to max_retries -> escalates
    state, dec2 = svc.handle_turn(state, no_answer=True)
    assert state.retry_count == 2
    assert dec2.proposed_action == CallingAction.RETRY_CALL

    state, dec3 = svc.handle_turn(state, no_answer=True)
    assert state.retry_count == 3
    assert state.conversation_status == ConversationStatus.ESCALATED_HUMAN
    assert state.booking.current_status == "escalated"
    assert dec3.proposed_action == CallingAction.ESCALATE_HUMAN
    assert dec3.final_outcome == CallingOutcome.ESCALATED_HUMAN
    assert dec3.requires_human_review is True
    assert dec3.reason is not None

    # Extra no-answer never exceeds max_retries
    state, dec4 = svc.handle_turn(state, no_answer=True)
    assert state.retry_count == 3
    assert dec4.requires_human_review is True

    # State with retry_count already above max_retries clamps safely
    over_limit = state.model_copy(
        update={
            "retry_count": 5,
            "max_retries": 3,
            "conversation_status": ConversationStatus.RETRY_SCHEDULED,
        }
    )
    clamped_state, clamped_dec = svc.handle_turn(over_limit, no_answer=True)
    assert clamped_state.retry_count == 3
    assert clamped_dec.requires_human_review is True

    # max_retries=0 is rejected by CallState schema
    with pytest.raises(ValidationError):
        _make_state(max_retries=0)


@pytest.mark.parametrize(
    "dnc_phrase",
    [
        "Do not call me again",
        "Dobara call mat karo",
        "Mujhe call nahi chahiye",
        "दोबारा कॉल मत करो",
        "मुझे कॉल नहीं चाहिए",
    ],
)
def test_dnc_stops_contact_and_persists_across_subsequent_inputs(dnc_phrase: str) -> None:
    svc = CallingService()
    # DNC requested mid-retry sequence must override retry logic
    state0 = _make_state(conversation_status=ConversationStatus.RETRY_SCHEDULED, retry_count=2)

    dnc_state, dnc_dec = svc.handle_turn(state0, raw_response=dnc_phrase)
    assert dnc_state.dnc_requested is True
    assert dnc_state.conversation_status == ConversationStatus.STOPPED_DNC
    assert dnc_state.retry_count == 2
    assert dnc_dec.proposed_action == CallingAction.STOP_CONTACT
    assert dnc_dec.final_outcome == CallingOutcome.DO_NOT_CALL
    assert dnc_dec.dnc_requested is True

    # Subsequent confirm / cancel / reschedule / DTMF / no-answer never restarts or retries
    for kwargs in (
        {"dtmf_input": "1", "raw_response": "Yes confirm"},
        {"dtmf_input": "2"},
        {"dtmf_input": "3", "raw_response": "Please reschedule"},
        {"raw_response": "Cancel my booking"},
        {"no_answer": True},
    ):
        after, dec_after = svc.handle_turn(dnc_state, **kwargs)
        assert after.dnc_requested is True
        assert after.conversation_status == ConversationStatus.STOPPED_DNC
        assert after.retry_count == 2
        assert dec_after.proposed_action == CallingAction.STOP_CONTACT
        assert dec_after.final_outcome == CallingOutcome.DO_NOT_CALL
        assert dec_after.dnc_requested is True


def test_faq_preserves_booking_status_and_history() -> None:
    svc = CallingService()
    ts = datetime(2026, 12, 28, 12, 40, tzinfo=timezone.utc)
    state0 = _make_state()

    state1, dec1 = svc.handle_turn(
        state0,
        raw_response="Visit charge kitna hai?",
        message_id="m1",
        timestamp=ts,
    )
    assert dec1.detected_intent == CallIntent.FAQ_QUESTION
    assert dec1.proposed_action == CallingAction.ANSWER_FAQ
    assert dec1.final_outcome == CallingOutcome.PENDING
    assert state1.booking.current_status == "scheduled"
    assert state1.conversation_status == ConversationStatus.AWAITING_RESPONSE
    assert state1.conversation_history[0].message_id == "m1"

    state2, dec2 = svc.process_turn(
        state1,
        CustomerResponse(raw_response="hmm", detected_intent=CallIntent.UNKNOWN),
        message_id="m2",
        timestamp=ts,
    )
    assert dec2.proposed_action == CallingAction.RETRY_CALL
    assert state2.booking.current_status == "scheduled"
    assert len(state2.conversation_history) == 4


@pytest.mark.parametrize(
    ("text", "expected_intent"),
    [
        # Negation combinations
        ("Haan, lekin confirm mat karna.", CallIntent.INVALID_INPUT),
        ("I don't want to cancel.", CallIntent.INVALID_INPUT),
        ("Don't stop calling me.", CallIntent.INVALID_INPUT),
        ("I don't want you to stop calling.", CallIntent.INVALID_INPUT),
        ("I don't want to reschedule.", CallIntent.INVALID_INPUT),
        ("Cancel mat karna, booking rehne do.", CallIntent.INVALID_INPUT),
        # Contradictory statements
        ("Cancel kar do, actually rehne do.", CallIntent.INVALID_INPUT),
        ("Yes, but don't confirm.", CallIntent.INVALID_INPUT),
        ("Pehle cancel bola tha, ab confirm karna hai.", CallIntent.CONFIRM),
        ("Reschedule nahi, cancel karna hai.", CallIntent.CANCEL),
        # Time-qualified DNC policy: fail-safe immediate DNC
        ("Stop calling me tomorrow", CallIntent.DO_NOT_CALL),
    ],
)
def test_negation_and_contradiction_cases(text: str, expected_intent: CallIntent) -> None:
    resp = detect_intent(text, preferred_language="hinglish")
    assert resp.detected_intent == expected_intent


@pytest.mark.parametrize(
    ("text", "preferred_lang", "expected_intent", "expected_lang"),
    [
        ("Yes", "hinglish", CallIntent.CONFIRM, "english"),
        ("No", "hinglish", CallIntent.INVALID_INPUT, "hinglish"),
        ("Okay", "english", CallIntent.INVALID_INPUT, "english"),
        ("Sure", "hinglish", CallIntent.CONFIRM, "english"),
        ("Haan", "english", CallIntent.CONFIRM, "hinglish"),
    ],
)
def test_short_and_language_neutral_responses(
    text: str,
    preferred_lang: str,
    expected_intent: CallIntent,
    expected_lang: str,
) -> None:
    resp = detect_intent(text, preferred_language=preferred_lang)  # type: ignore[arg-type]
    assert resp.detected_intent == expected_intent
    assert resp.language == expected_lang


@pytest.mark.parametrize("max_retries", [1, 2])
def test_retry_boundaries_for_small_limits(max_retries: int) -> None:
    svc = CallingService()
    state = _make_state(max_retries=max_retries)

    for attempt in range(1, max_retries):
        state, dec = svc.handle_turn(state, no_answer=True)
        assert state.retry_count == attempt
        assert state.conversation_status == ConversationStatus.RETRY_SCHEDULED
        assert dec.proposed_action == CallingAction.RETRY_CALL

    # Final attempt hits limit -> escalates without overflowing
    state, esc_dec = svc.handle_turn(state, no_answer=True)
    assert state.retry_count == max_retries
    assert state.conversation_status == ConversationStatus.ESCALATED_HUMAN
    assert esc_dec.proposed_action == CallingAction.ESCALATE_HUMAN
    assert esc_dec.requires_human_review is True

    # Repeated no-answer after escalation keeps retry_count capped
    state, extra_dec = svc.handle_turn(state, no_answer=True)
    assert state.retry_count == max_retries
    assert extra_dec.requires_human_review is True
