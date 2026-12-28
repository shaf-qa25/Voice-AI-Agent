"""Mocked LangGraph v2 tests for B5.3 RAG FAQ integration (zero live Gemini/DB calls)."""

from datetime import date
from typing import Any
from unittest.mock import MagicMock

from app.graph.workflow_v2 import VoiceAgentV2Workflow
from app.schemas.decision import DecisionType
from app.schemas.rag import RagAnswerResult, RetrievedChunk
from app.services.calling_memory import CallingMemoryService
from app.services.calling_service import CallingService
from app.services.decision_memory import DecisionMemoryService
from app.services.decision_service import DecisionService
from app.services.detail_memory import DetailMemoryService
from app.services.detail_service import DetailService

REF_DATE = date(2026, 12, 28)
TARGET_DATE = date(2026, 12, 30)


def _build_workflow(
    *,
    rag_service: Any = None,
    db_session: Any = None,
    visit_id: int = 30,
    customer_id: int = 12,
    do_not_call: bool = False,
) -> tuple[VoiceAgentV2Workflow, MagicMock]:
    pg = MagicMock()
    pg.get_visit_call_context.return_value = {
        "customer": {
            "id": customer_id,
            "name": "Aarav Mehta",
            "phone": "+919811112222",
            "preferred_language": "hinglish",
            "do_not_call": do_not_call,
        },
        "booking": {
            "id": visit_id,
            "booking_date": TARGET_DATE,
            "current_status": "scheduled",
            "assigned_slot": "09:00-11:00",
            "appliance_type": "AC",
            "priority": "normal",
        },
    }
    pg.get_scheduling_context.return_value = {
        "technicians": [
            {
                "technician_id": 1,
                "name": "Ravi",
                "skills": ["AC"],
                "available_slots": ["09:00-11:00", "14:00-16:00"],
                "is_active": True,
            }
        ],
        "occupied_slots": [],
        "waitlist_candidates": [],
    }
    pg.record_calling_outcome.return_value = {
        "call_response_id": 1,
        "visit_id": visit_id,
        "customer_id": customer_id,
        "visit_status": "scheduled",
        "response_status": "confirmed",
        "do_not_call": do_not_call,
        "attempt_number": 1,
    }
    pg.update_visit_details.return_value = {
        "visit_id": visit_id,
        "customer_id": customer_id,
        "updated_fields": ["visits.issue_description"],
        "visit_status": "confirmed",
        "visit_priority": "normal",
    }
    pg.persist_decision_outcome.return_value = {
        "visit_id": visit_id,
        "customer_id": customer_id,
        "decision": "schedule",
        "visit_status": "confirmed",
        "visit_priority": "normal",
        "do_not_call": do_not_call,
        "schedule_id": 201,
        "waitlist_entry_id": None,
        "already_assigned": False,
        "duplicate_waitlist": False,
        "conflict": False,
    }

    mongo = MagicMock()
    mongo.append_call_message.return_value = {"inserted": True}
    mongo.get_call_messages.return_value = []
    mongo.save_detail_snapshot.return_value = {"inserted": True}
    mongo.get_latest_detail_snapshot.return_value = None
    mongo.save_decision_log.return_value = {"inserted": True}

    wf = VoiceAgentV2Workflow(
        calling_memory=CallingMemoryService(
            calling_service=CallingService(),
            postgres_service=pg,
            mongo_service=mongo,
        ),
        detail_memory=DetailMemoryService(
            detail_service=DetailService(),
            postgres_service=pg,
            mongo_service=mongo,
        ),
        decision_memory=DecisionMemoryService(
            decision_service=DecisionService(),
            postgres_service=pg,
            mongo_service=mongo,
        ),
        rag_service=rag_service,
        db_session=db_session,
    )
    return wf, pg


def _grounded_chunk() -> RetrievedChunk:
    return RetrievedChunk(
        chunk_id=1,
        source_doc="faq_and_pricing.md",
        section_title="AC Repair Price List",
        chunk_index=7,
        content="AC Regular Service (Dry/Foam Jet Clean): ₹599",
        similarity=0.88,
    )


def test_faq_question_returns_grounded_rag_answer_without_confirming() -> None:
    rag = MagicMock()
    rag.answer_question.return_value = RagAnswerResult(
        question="AC service ka charge kitna hai?",
        answer="AC Regular Service (Dry/Foam Jet Clean) ka charge ₹599 hai.",
        answered_from_context=True,
        needs_human_escalation=False,
        reason="Grounded in AC Repair Price List.",
        top_similarity=0.88,
        sources=[_grounded_chunk()],
    )
    db = MagicMock()
    wf, _pg = _build_workflow(rag_service=rag, db_session=db)

    state = wf.run_turn(
        visit_id=30,
        call_id="rag-1",
        raw_message="AC service ka charge kitna hai?",
        reference_date=REF_DATE,
    )
    assert state["current_stage"] == "calling"
    assert state["status"] == "awaiting_input"
    assert state["awaiting_customer_input"] is True
    assert state["requires_human_review"] is False
    assert "₹599" in state["response_message"]
    assert state["rag_result"]["answered_from_context"] is True
    assert state.get("decision_result") is None
    rag.answer_question.assert_called_once()


def test_unknown_price_triggers_human_escalation() -> None:
    rag = MagicMock()
    rag.answer_question.return_value = RagAnswerResult(
        question="OLED TV panel repair ka price kya hai?",
        answer="Is service ka verified price knowledge base mein available nahi hai.",
        answered_from_context=False,
        needs_human_escalation=True,
        reason="Top similarity (0.31) below threshold (0.55).",
        top_similarity=0.31,
        sources=[],
    )
    wf, _pg = _build_workflow(rag_service=rag, db_session=MagicMock())

    state = wf.run_turn(
        visit_id=30,
        call_id="rag-2",
        raw_message="OLED TV panel repair ka price kya hai?",
        reference_date=REF_DATE,
    )
    assert state["current_stage"] == "human_escalation"
    assert state["status"] == "escalated_human"
    assert state["requires_human_review"] is True
    assert "Escalated to human coordinator" in state["response_message"]
    assert state.get("decision_result") is None


def test_rag_provider_failure_triggers_safe_escalation() -> None:
    rag = MagicMock()
    rag.answer_question.side_effect = RuntimeError("Gemini unavailable")
    wf, _pg = _build_workflow(rag_service=rag, db_session=MagicMock())

    state = wf.run_turn(
        visit_id=30,
        call_id="rag-3",
        raw_message="Inspection charge kitna hai?",
        reference_date=REF_DATE,
    )
    assert state["current_stage"] == "human_escalation"
    assert state["status"] == "escalated_human"
    assert state["requires_human_review"] is True
    assert "RuntimeError" in (state.get("escalation_reason") or "")


def test_missing_rag_service_config_escalates_safely() -> None:
    wf, _pg = _build_workflow(rag_service=None, db_session=None)
    state = wf.run_turn(
        visit_id=30,
        call_id="rag-4",
        raw_message="Warranty policy kya hai?",
        reference_date=REF_DATE,
    )
    assert state["current_stage"] == "human_escalation"
    assert state["status"] == "escalated_human"
    assert state["requires_human_review"] is True


def test_dnc_overrides_faq_routing() -> None:
    rag = MagicMock()
    wf, _pg = _build_workflow(rag_service=rag, db_session=MagicMock())

    state = wf.run_turn(
        visit_id=30,
        call_id="rag-5",
        raw_message="Do not call me again, what is the AC price?",
        reference_date=REF_DATE,
    )
    assert state["status"] == "stopped_dnc"
    assert state["dnc_requested"] is True
    rag.answer_question.assert_not_called()


def test_customer_can_continue_booking_after_faq_answer() -> None:
    rag = MagicMock()
    rag.answer_question.return_value = RagAnswerResult(
        question="AC inspection charge kya hai?",
        answer="Standard inspection charge ₹299 hai, jo repair karne par adjust ho jata hai.",
        answered_from_context=True,
        needs_human_escalation=False,
        reason="Grounded in Inspection Policy.",
        top_similarity=0.91,
        sources=[_grounded_chunk()],
    )
    wf, _pg = _build_workflow(rag_service=rag, db_session=MagicMock())

    s1 = wf.run_turn(
        visit_id=30,
        call_id="rag-6",
        raw_message="AC inspection charge kya hai?",
        reference_date=REF_DATE,
    )
    assert s1["current_stage"] == "calling"
    assert s1["status"] == "awaiting_input"
    assert "₹299" in s1["response_message"]

    s2 = wf.run_turn(visit_id=30, call_id="rag-6", dtmf_input="1", reference_date=REF_DATE)
    assert s2["current_stage"] == "detail"
    assert s2["status"] == "awaiting_input"

    s3 = wf.run_turn(
        visit_id=30,
        call_id="rag-6",
        raw_message="AC cooling nahi kar raha, Indiranagar, Metro ke paas, parso 14:00-16:00",
        reference_date=REF_DATE,
    )
    assert s3["status"] == "completed"
    assert s3["decision_result"]["decision"] == DecisionType.SCHEDULE.value
