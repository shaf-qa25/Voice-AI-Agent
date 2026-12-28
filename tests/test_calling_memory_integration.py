"""Mocked integration tests for B1 Step 3c CallingMemoryService."""

from datetime import date, datetime, timezone
from typing import Any
from unittest.mock import MagicMock

import pytest
from sqlalchemy.exc import SQLAlchemyError

from app.schemas.calling import (
    CallIntent,
    CallingAction,
    CallingOutcome,
    ConversationStatus,
)
from app.services.calling_memory import (
    CallingMemoryService,
    CallingTurnPersistenceResult,
    generate_call_id,
)
from app.services.calling_service import CallingService


def _sample_context(*, status: str = "scheduled", do_not_call: bool = False) -> dict[str, Any]:
    return {
        "customer": {
            "id": 10,
            "name": "Priya Verma",
            "phone": "+919876543210",
            "preferred_language": "hinglish",
            "do_not_call": do_not_call,
        },
        "booking": {
            "id": 20,
            "booking_date": date(2026, 12, 30),
            "current_status": status,
            "assigned_slot": "10:00-12:00",
            "appliance_type": "AC",
            "priority": "normal",
        },
    }


def _build_service(
    *,
    context: dict[str, Any] | None = None,
    call_messages: list[dict[str, Any]] | None = None,
    pg_response_id: int = 77,
    mongo_side_effect: Any = None,
) -> tuple[CallingMemoryService, MagicMock, MagicMock, list[str]]:
    events: list[str] = []
    pg = MagicMock()
    pg.get_visit_call_context.return_value = context

    def _record(**kwargs: Any) -> dict[str, Any]:
        events.append("postgres")
        return {
            "call_response_id": pg_response_id,
            "visit_id": kwargs["visit_id"],
            "customer_id": kwargs["customer_id"],
            "visit_status": kwargs.get("visit_status") or kwargs["response_status"],
            "response_status": kwargs["response_status"],
            "do_not_call": kwargs.get("do_not_call", False),
            "attempt_number": kwargs["attempt_number"],
        }

    pg.record_calling_outcome.side_effect = _record

    mongo = MagicMock()
    mongo.get_call_messages.return_value = call_messages if call_messages is not None else []
    mongo.get_customer_transcripts.return_value = [{"call_id": "old-call", "customer_id": 10}]

    if mongo_side_effect is not None:
        mongo.append_call_message.side_effect = mongo_side_effect
    else:

        def _append(**kwargs: Any) -> dict[str, Any]:
            events.append(f"mongo:{kwargs['role']}")
            return {
                "call_id": kwargs["call_id"],
                "message_id": kwargs["message_id"],
                "inserted": True,
                "id": f"oid-{kwargs['role']}",
            }

        mongo.append_call_message.side_effect = _append

    svc = CallingMemoryService(
        calling_service=CallingService(),
        postgres_service=pg,
        mongo_service=mongo,
    )
    return svc, pg, mongo, events


def test_generate_call_id_and_validation() -> None:
    cid = generate_call_id(20)
    assert cid.startswith("call-20-")
    with pytest.raises(ValueError, match="visit_id"):
        generate_call_id(0)
    with pytest.raises(ValueError, match="visit_id"):
        generate_call_id(True)  # type: ignore[arg-type]


def test_start_or_resume_call_normal_and_missing_visit() -> None:
    svc, pg, mongo, _ = _build_service(context=_sample_context())
    state = svc.start_or_resume_call(20)
    assert state.call_id.startswith("call-20-")
    assert state.customer.customer_id == 10
    assert state.booking.booking_id == 20
    assert state.conversation_status == ConversationStatus.INITIATED
    assert state.dnc_requested is False
    assert state.conversation_history == []
    mongo.get_call_messages.assert_not_called()

    pg.get_visit_call_context.return_value = None
    with pytest.raises(ValueError, match="not found"):
        svc.start_or_resume_call(999)

    with pytest.raises(ValueError, match="call_id"):
        svc.start_or_resume_call(20, call_id="   ")


def test_start_or_resume_call_existing_dnc_and_skip_redundant_pg_write() -> None:
    svc, pg, mongo, _ = _build_service(context=_sample_context(do_not_call=True))
    state = svc.start_or_resume_call(20)
    assert state.dnc_requested is True
    assert state.conversation_status == ConversationStatus.STOPPED_DNC

    result = svc.process_and_persist_turn(state, dtmf_input="1", raw_response="Yes confirm")
    assert result.decision.proposed_action == CallingAction.STOP_CONTACT
    assert result.decision.final_outcome == CallingOutcome.DO_NOT_CALL
    assert result.postgres_persisted is False
    assert result.call_response_id is None
    assert result.mongo_customer_persisted is True
    assert result.mongo_agent_persisted is True
    pg.record_calling_outcome.assert_not_called()
    assert mongo.append_call_message.call_count == 2


def test_resume_call_restores_chronological_history_and_handles_empty() -> None:
    t1 = datetime(2026, 12, 28, 12, 0, tzinfo=timezone.utc).isoformat()
    t2 = datetime(2026, 12, 28, 12, 1, tzinfo=timezone.utc).isoformat()
    history_docs = [
        {"call_id": "call-20-resume", "message_id": "m1", "role": "customer", "content": "Hello", "language": "english", "created_at": t1},
        {"call_id": "call-20-resume", "message_id": "m2", "role": "agent", "content": "Hi!", "language": "english", "created_at": t2},
    ]
    svc, _pg, mongo, _ = _build_service(context=_sample_context(status="confirmed"), call_messages=history_docs)
    state = svc.start_or_resume_call(20, call_id="call-20-resume")
    mongo.get_call_messages.assert_called_once_with("call-20-resume")
    assert [m.message_id for m in state.conversation_history] == ["m1", "m2"]
    assert state.booking.current_status == "confirmed"

    # Empty MongoDB history still produces valid CallState from PostgreSQL
    svc_empty, _, _, _ = _build_service(context=_sample_context(), call_messages=[])
    empty_state = svc_empty.start_or_resume_call(20, call_id="call-20-empty")
    assert empty_state.conversation_history == []
    assert empty_state.booking.booking_id == 20


@pytest.mark.parametrize(
    ("initial_status", "dtmf", "text", "expected_pg_status", "expected_outcome"),
    [
        ("scheduled", "1", None, "confirmed", CallingOutcome.CONFIRMED),
        ("scheduled", "2", None, "cancelled", CallingOutcome.CANCELLED),
        ("scheduled", "3", None, "reschedule_requested", CallingOutcome.RESCHEDULE_REQUESTED),
        ("confirmed", None, "Sorry, I won't be home", "changed_mind", CallingOutcome.CHANGED_MIND),
    ],
)
def test_process_and_persist_turn_order_and_correlation(
    initial_status: str,
    dtmf: str | None,
    text: str | None,
    expected_pg_status: str,
    expected_outcome: CallingOutcome,
) -> None:
    svc, pg, mongo, events = _build_service(context=_sample_context(status=initial_status), pg_response_id=88)
    state = svc.start_or_resume_call(20, call_id="call-20-fixed")

    res = svc.process_and_persist_turn(state, dtmf_input=dtmf, raw_response=text)
    assert isinstance(res, CallingTurnPersistenceResult)
    assert events == ["postgres", "mongo:customer", "mongo:agent"]
    assert res.decision.final_outcome == expected_outcome
    assert res.postgres_persisted is True
    assert res.call_response_id == 88
    assert res.mongo_customer_persisted is True
    assert res.mongo_agent_persisted is True
    assert res.warnings == []

    pg_kwargs = pg.record_calling_outcome.call_args.kwargs
    assert pg_kwargs["visit_id"] == 20
    assert pg_kwargs["customer_id"] == 10
    assert pg_kwargs["response_status"] == expected_pg_status
    assert pg_kwargs["attempt_number"] == 1

    cust_call = mongo.append_call_message.call_args_list[0].kwargs
    agent_call = mongo.append_call_message.call_args_list[1].kwargs
    assert cust_call["call_id"] == "call-20-fixed"
    assert agent_call["call_id"] == "call-20-fixed"
    assert cust_call["visit_id"] == 20
    assert cust_call["customer_id"] == 10
    assert cust_call["metadata"]["call_response_id"] == 88
    assert agent_call["metadata"]["call_response_id"] == 88
    assert cust_call["message_id"] == "call-20-fixed-t1-customer"
    assert agent_call["message_id"] == "call-20-fixed-t1-customer-agent"


def test_faq_pending_skips_postgres_but_persists_mongo() -> None:
    svc, pg, mongo, events = _build_service(context=_sample_context())
    state = svc.start_or_resume_call(20, call_id="call-20-faq")

    res = svc.process_and_persist_turn(state, raw_response="AC service charge kitna hai?")
    assert res.decision.final_outcome == CallingOutcome.PENDING
    assert res.postgres_persisted is False
    assert res.call_response_id is None
    assert res.mongo_customer_persisted is True
    assert res.mongo_agent_persisted is True
    assert events == ["mongo:customer", "mongo:agent"]
    pg.record_calling_outcome.assert_not_called()
    assert mongo.append_call_message.call_count == 2


def test_escalation_maps_to_triggering_response_status() -> None:
    svc, pg, _mongo, _ = _build_service(context=_sample_context())
    state = svc.start_or_resume_call(20, call_id="call-20-esc", max_retries=1)

    res = svc.process_and_persist_turn(state, no_answer=True)
    assert res.decision.final_outcome == CallingOutcome.ESCALATED_HUMAN
    assert res.decision.detected_intent == CallIntent.NO_ANSWER
    pg_kwargs = pg.record_calling_outcome.call_args.kwargs
    assert pg_kwargs["response_status"] == "no_answer"
    assert pg_kwargs["visit_status"] == "escalated"

    state2 = svc.start_or_resume_call(20, call_id="call-20-esc2", max_retries=1)
    res2 = svc.process_and_persist_turn(state2, dtmf_input="7")
    assert res2.decision.final_outcome == CallingOutcome.ESCALATED_HUMAN
    pg_kwargs2 = pg.record_calling_outcome.call_args.kwargs
    assert pg_kwargs2["response_status"] == "invalid_input"
    assert pg_kwargs2["visit_status"] == "escalated"


def test_stable_message_ids_on_retry() -> None:
    svc, _pg, mongo, _ = _build_service(context=_sample_context())
    state = svc.start_or_resume_call(20, call_id="call-20-idem")

    svc.process_and_persist_turn(state, raw_response="Yes confirm", message_id="custom-m1")
    svc.process_and_persist_turn(state, raw_response="Yes confirm", message_id="custom-m1")

    first_cust = mongo.append_call_message.call_args_list[0].kwargs["message_id"]
    first_agent = mongo.append_call_message.call_args_list[1].kwargs["message_id"]
    second_cust = mongo.append_call_message.call_args_list[2].kwargs["message_id"]
    second_agent = mongo.append_call_message.call_args_list[3].kwargs["message_id"]
    assert first_cust == second_cust == "custom-m1"
    assert first_agent == second_agent == "custom-m1-agent"


def test_postgres_failure_prevents_mongo_writes_and_reraises() -> None:
    svc, pg, mongo, _ = _build_service(context=_sample_context())
    original = SQLAlchemyError("neon down")
    pg.record_calling_outcome.side_effect = original
    state = svc.start_or_resume_call(20, call_id="call-20-pgfail")

    with pytest.raises(SQLAlchemyError) as exc_info:
        svc.process_and_persist_turn(state, dtmf_input="1")

    assert exc_info.value is original
    mongo.append_call_message.assert_not_called()


def test_mongo_partial_failures_report_flags_and_warnings() -> None:
    # Customer message fails, agent message succeeds
    svc1, _pg1, _mongo1, _ = _build_service(
        context=_sample_context(),
        mongo_side_effect=[None, {"inserted": True}],
    )
    state1 = svc1.start_or_resume_call(20, call_id="call-20-mf1")
    res1 = svc1.process_and_persist_turn(state1, dtmf_input="1")
    assert res1.postgres_persisted is True
    assert res1.mongo_customer_persisted is False
    assert res1.mongo_agent_persisted is True
    assert len(res1.warnings) == 1
    assert "Customer" in res1.warnings[0]

    # Customer message succeeds, agent message fails
    svc2, _pg2, _mongo2, _ = _build_service(
        context=_sample_context(),
        mongo_side_effect=[{"inserted": True}, None],
    )
    state2 = svc2.start_or_resume_call(20, call_id="call-20-mf2")
    res2 = svc2.process_and_persist_turn(state2, dtmf_input="1")
    assert res2.postgres_persisted is True
    assert res2.mongo_customer_persisted is True
    assert res2.mongo_agent_persisted is False
    assert len(res2.warnings) == 1
    assert "Agent" in res2.warnings[0]


def test_get_customer_history_is_separate_from_active_state() -> None:
    svc, _pg, mongo, _ = _build_service(context=_sample_context())
    state = svc.start_or_resume_call(20, call_id="call-20-new")
    history = svc.get_customer_history(10, limit=25)

    mongo.get_customer_transcripts.assert_called_once_with(10, limit=25)
    assert history == [{"call_id": "old-call", "customer_id": 10}]
    assert state.conversation_history == []


def test_multi_turn_attempt_number_increments_1_2_3() -> None:
    svc, pg, _mongo, _ = _build_service(context=_sample_context())
    state = svc.start_or_resume_call(20, call_id="call-20-attempts", max_retries=3)

    res1 = svc.process_and_persist_turn(state, no_answer=True)
    res2 = svc.process_and_persist_turn(res1.state, no_answer=True)
    res3 = svc.process_and_persist_turn(res2.state, no_answer=True)

    attempts = [call.kwargs["attempt_number"] for call in pg.record_calling_outcome.call_args_list]
    assert attempts == [1, 2, 3]
    assert res1.state.retry_count == 1
    assert res2.state.retry_count == 2
    assert res3.state.retry_count == 3
    assert res3.decision.final_outcome == CallingOutcome.ESCALATED_HUMAN
    assert pg.record_calling_outcome.call_args_list[2].kwargs["visit_status"] == "escalated"


def test_both_mongo_writes_failing_reports_both_flags_and_warnings() -> None:
    svc, _pg, _mongo, _ = _build_service(
        context=_sample_context(),
        mongo_side_effect=[None, None],
    )
    state = svc.start_or_resume_call(20, call_id="call-20-mfboth")
    res = svc.process_and_persist_turn(state, dtmf_input="1")

    assert res.postgres_persisted is True
    assert res.mongo_customer_persisted is False
    assert res.mongo_agent_persisted is False
    assert len(res.warnings) == 2


def test_resume_skips_malformed_history_and_restores_retry_and_status() -> None:
    t1 = datetime(2026, 12, 28, 12, 0, tzinfo=timezone.utc).isoformat()
    t2 = datetime(2026, 12, 28, 12, 1, tzinfo=timezone.utc).isoformat()
    docs: list[Any] = [
        "not-a-dict",
        {"role": "unknown", "content": "bad role", "created_at": t1},
        {"role": "customer", "content": "   ", "created_at": t1},
        {
            "call_id": "call-20-r",
            "message_id": "m1",
            "role": "customer",
            "content": "[no answer]",
            "detected_intent": "no_answer",
            "metadata": {"conversation_status": "retry_scheduled"},
            "created_at": t1,
        },
        {
            "call_id": "call-20-r",
            "message_id": "m2",
            "role": "agent",
            "content": "Scheduling retry 1/3.",
            "detected_intent": "no_answer",
            "metadata": {"conversation_status": "retry_scheduled"},
            "created_at": t2,
        },
    ]
    svc, _pg, _mongo, _ = _build_service(context=_sample_context(status="no_answer"), call_messages=docs)
    state = svc.start_or_resume_call(20, call_id="call-20-r", max_retries=3)

    assert [m.message_id for m in state.conversation_history] == ["m1", "m2"]
    assert state.retry_count == 1
    assert state.conversation_status == ConversationStatus.RETRY_SCHEDULED
    # PostgreSQL context remains authoritative
    assert state.booking.current_status == "no_answer"
    assert state.dnc_requested is False


def test_dtmf_whitespace_trimmed_and_overlong_rejected_before_writes() -> None:
    svc, pg, mongo, _ = _build_service(context=_sample_context())
    state = svc.start_or_resume_call(20, call_id="call-20-dtmf")

    res = svc.process_and_persist_turn(state, dtmf_input="  1  ")
    assert res.decision.final_outcome == CallingOutcome.CONFIRMED
    assert pg.record_calling_outcome.call_args.kwargs["dtmf_input"] == "1"
    assert mongo.append_call_message.call_args_list[0].kwargs["metadata"]["dtmf_input"] == "1"

    pg.record_calling_outcome.reset_mock()
    mongo.append_call_message.reset_mock()
    with pytest.raises(ValueError, match="10 characters"):
        svc.process_and_persist_turn(state, dtmf_input="12345678901")
    pg.record_calling_outcome.assert_not_called()
    mongo.append_call_message.assert_not_called()
