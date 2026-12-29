"""Regression tests for Cycle 4 confirmed multi-turn & FAQ routing bugs."""

from datetime import date
from unittest.mock import MagicMock

from app.graph.workflow_v2 import VoiceAgentV2Workflow
from app.schemas.rag import RagAnswerResult
from app.services.calling_memory import CallingMemoryService
from app.services.calling_service import CallingService
from app.services.decision_memory import DecisionMemoryService
from app.services.decision_service import DecisionService
from app.services.detail_memory import DetailMemoryService
from app.services.detail_service import DetailService

REF_DATE = date(2026, 12, 28)
TARGET_DATE = date(2026, 12, 30)


def _make_wf(appliance_type: str = "AC"):
    pg = MagicMock()
    pg.get_visit_call_context.return_value = {
        "customer": {"id": 600, "name": "Cycle4 User", "phone": "+919000000600", "preferred_language": "hinglish", "do_not_call": False},
        "booking": {"id": 600, "booking_date": TARGET_DATE, "current_status": "scheduled", "assigned_slot": "09:00-11:00", "appliance_type": appliance_type, "priority": "normal"},
    }
    pg.get_scheduling_context.return_value = {
        "technicians": [{"technician_id": 1, "name": "Ravi", "skills": ["AC", "Refrigerator"], "available_slots": ["09:00-11:00", "11:00-13:00", "14:00-16:00"], "is_active": True}],
        "occupied_slots": [],
        "waitlist_candidates": [],
    }
    pg.record_calling_outcome.return_value = {"call_response_id": 1, "visit_id": 600, "customer_id": 600, "visit_status": "scheduled", "response_status": "confirmed", "do_not_call": False, "attempt_number": 1}
    pg.update_visit_details.return_value = {"visit_id": 600, "customer_id": 600, "updated_fields": ["visits.issue_description"], "visit_status": "confirmed", "visit_priority": "normal"}
    pg.persist_decision_outcome.return_value = {"visit_id": 600, "customer_id": 600, "decision": "schedule", "visit_status": "confirmed", "visit_priority": "normal", "do_not_call": False, "schedule_id": 1, "waitlist_entry_id": None, "already_assigned": False, "duplicate_waitlist": False, "conflict": False}
    mongo = MagicMock()
    mongo.append_call_message.return_value = {"inserted": True}
    mongo.get_call_messages.return_value = []
    mongo.save_detail_snapshot.return_value = {"inserted": True}
    mongo.get_latest_detail_snapshot.return_value = None
    mongo.save_decision_log.return_value = {"inserted": True}

    rag = MagicMock()
    def _answer(_db, data):
        if "amc" in data.question.lower():
            return RagAnswerResult(
                question=data.question,
                answer="AMC plan details are unavailable. Escalating.",
                answered_from_context=False,
                needs_human_escalation=True,
                reason="Missing AMC policy",
                top_similarity=0.30,
                sources=[],
            )
        return RagAnswerResult(
            question=data.question,
            answer="30-day labor and 90-day spare parts warranty.",
            answered_from_context=True,
            needs_human_escalation=False,
            reason="Warranty Policy",
            top_similarity=0.88,
            sources=[],
        )
    rag.answer_question.side_effect = _answer
    return VoiceAgentV2Workflow(
        calling_memory=CallingMemoryService(calling_service=CallingService(), postgres_service=pg, mongo_service=mongo),
        detail_memory=DetailMemoryService(detail_service=DetailService(), postgres_service=pg, mongo_service=mongo),
        decision_memory=DecisionMemoryService(decision_service=DecisionService(), postgres_service=pg, mongo_service=mongo),
        rag_service=rag,
        db_session=MagicMock(),
    )


def test_mid_detail_faq_resumes_detail_stage_seamlessly() -> None:
    wf = _make_wf(appliance_type="AC")
    s1 = wf.run_turn(visit_id=600, call_id="c4-resume", raw_message="AC se thandi hawa nahi aa rahi", reference_date=REF_DATE)
    assert s1["current_stage"] == "detail"

    s2 = wf.run_turn(visit_id=600, call_id="c4-resume", raw_message="Warranty kitne din ki hoti hai?", reference_date=REF_DATE)
    assert "30-day" in s2["response_message"]
    assert s2["current_stage"] == "detail"

    s3 = wf.run_turn(visit_id=600, call_id="c4-resume", raw_message="Indiranagar metro ke paas", reference_date=REF_DATE)
    assert s3["current_stage"] == "detail"
    assert "invalid option" not in s3["response_message"].lower()


def test_unsupported_amc_question_routes_to_rag_and_escalates() -> None:
    wf = _make_wf()
    s1 = wf.run_turn(
        visit_id=600,
        call_id="c4-amc",
        raw_message="Do you offer annual AMC subscription plans?",
        reference_date=REF_DATE,
    )
    assert s1["current_stage"] == "human_escalation"
    assert s1["status"] == "escalated_human"
    assert s1["requires_human_review"] is True
