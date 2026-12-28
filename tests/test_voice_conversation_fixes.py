"""Regression tests for all 7 Hinglish spoken voice-conversation examples."""

from datetime import date
from typing import Any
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


def _build_workflow(rag_service: Any = None) -> VoiceAgentV2Workflow:
    pg = MagicMock()
    pg.get_visit_call_context.return_value = {
        "customer": {
            "id": 10,
            "name": "Rahul Sharma",
            "phone": "+919876500001",
            "preferred_language": "hinglish",
            "do_not_call": False,
        },
        "booking": {
            "id": 50,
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
        "visit_id": 50,
        "customer_id": 10,
        "visit_status": "scheduled",
        "response_status": "confirmed",
        "do_not_call": False,
        "attempt_number": 1,
    }
    pg.update_visit_details.return_value = {
        "visit_id": 50,
        "customer_id": 10,
        "updated_fields": ["visits.issue_description"],
        "visit_status": "scheduled",
        "visit_priority": "normal",
    }
    pg.persist_decision_outcome.return_value = {
        "visit_id": 50,
        "customer_id": 10,
        "decision": "reject",
        "visit_status": "cancelled",
        "visit_priority": "normal",
        "do_not_call": False,
        "schedule_id": None,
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

    return VoiceAgentV2Workflow(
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
        db_session=MagicMock() if rag_service is not None else None,
    )


def test_1_ac_kharab_routes_to_detail_not_invalid_input() -> None:
    wf = _build_workflow()
    state = wf.run_turn(
        visit_id=50,
        call_id="vc-1",
        raw_message="Mera AC kharab ho gaya hai.",
        reference_date=REF_DATE,
    )
    assert state["current_stage"] == "detail"
    assert state["status"] == "awaiting_input"
    assert "unsupported or unclear" not in state["response_message"].lower()


def test_2_thandi_hawa_nahi_routes_to_detail_and_extracts_cooling_problem() -> None:
    wf = _build_workflow()
    state = wf.run_turn(
        visit_id=50,
        call_id="vc-2",
        raw_message="AC se thandi hawa nahi aa rahi.",
        reference_date=REF_DATE,
    )
    assert state["current_stage"] == "detail"
    assert state["status"] == "awaiting_input"
    assert "unsupported or unclear" not in state["response_message"].lower()
    details = (state.get("detail_state") or {}).get("details") or {}
    assert details.get("appliance_problem") == "Not cooling"


def test_3_kal_appointment_confirm_kar_do() -> None:
    wf = _build_workflow()
    state = wf.run_turn(
        visit_id=50,
        call_id="vc-3",
        raw_message="Kal appointment confirm kar do.",
        reference_date=REF_DATE,
    )
    assert state["calling_result"]["detected_intent"] == "confirm"
    assert state["current_stage"] == "detail"
    assert state["status"] == "awaiting_input"


def test_4_nahi_mujhe_cancel_karna_hai() -> None:
    wf = _build_workflow()
    state = wf.run_turn(
        visit_id=50,
        call_id="vc-4",
        raw_message="Nahi, mujhe cancel karna hai.",
        reference_date=REF_DATE,
    )
    assert state["calling_result"]["detected_intent"] == "cancel"
    assert state["status"] == "completed"
    assert state["decision_result"] is not None


def test_5_kitna_paisa_lagega_routes_to_rag() -> None:
    rag = MagicMock()
    rag.answer_question.return_value = RagAnswerResult(
        question="Kitna paisa lagega?",
        answer="Standard inspection charge ₹299 hai, jo repair karne par adjust ho jata hai.",
        answered_from_context=True,
        needs_human_escalation=False,
        reason="Grounded in Inspection Policy.",
        top_similarity=0.89,
        sources=[],
    )
    wf = _build_workflow(rag_service=rag)
    state = wf.run_turn(
        visit_id=50,
        call_id="vc-5",
        raw_message="Kitna paisa lagega?",
        reference_date=REF_DATE,
    )
    assert state["calling_result"]["detected_intent"] == "faq_question"
    assert state["status"] == "awaiting_input"
    assert "₹299" in state["response_message"]
    rag.answer_question.assert_called_once()


def test_6_samajh_nahi_aaya_dobara_batao_repeats_helpfully() -> None:
    wf = _build_workflow()
    state = wf.run_turn(
        visit_id=50,
        call_id="vc-6",
        raw_message="Mujhe samajh nahi aaya, dobara batao.",
        reference_date=REF_DATE,
    )
    assert state["status"] == "awaiting_input"
    assert state["awaiting_customer_input"] is True
    assert "unsupported or unclear" not in state["response_message"].lower()
    assert "confirm" in state["response_message"].lower()


def test_7_jalne_ki_smell_escalates_immediately_even_before_confirm() -> None:
    wf = _build_workflow()
    state = wf.run_turn(
        visit_id=50,
        call_id="vc-7",
        raw_message="Mere AC se jalne ki smell aa rahi hai.",
        reference_date=REF_DATE,
    )
    assert state["current_stage"] == "human_escalation"
    assert state["status"] == "escalated_human"
    assert state["urgency_flag"] is True
    assert state["requires_human_review"] is True
    assert "burning smell" in (state.get("escalation_reason") or "").lower()


def test_8_greeting_replies_naturally_without_asking_landmark() -> None:
    wf = _build_workflow()
    state = wf.run_turn(
        visit_id=50,
        call_id="vc-8",
        raw_message="हेलो, क्या तुमको मेरी आवाज़ आ रही है? हेलो, हेलो।",
        reference_date=REF_DATE,
    )
    assert state["status"] == "awaiting_input"
    assert "awaaz" in state["response_message"].lower()
    assert "landmark" not in state["response_message"].lower()


def test_9_cancel_inside_detail_stage_escapes_and_cancels() -> None:
    wf = _build_workflow()
    s1 = wf.run_turn(visit_id=50, call_id="vc-9", dtmf_input="1", reference_date=REF_DATE)
    assert s1["current_stage"] == "detail"

    s2 = wf.run_turn(
        visit_id=50,
        call_id="vc-9",
        raw_message="कैंसिल कर दो ऑर्डर।",
        reference_date=REF_DATE,
    )
    assert s2["status"] == "completed"
    assert s2["calling_result"]["detected_intent"] in ("cancel", "changed_mind")
    assert s2["decision_result"] is not None


def test_10_reschedule_inside_detail_stage_escapes_to_reschedule() -> None:
    wf = _build_workflow()
    s1 = wf.run_turn(visit_id=50, call_id="vc-10", dtmf_input="1", reference_date=REF_DATE)
    assert s1["current_stage"] == "detail"

    s2 = wf.run_turn(
        visit_id=50,
        call_id="vc-10",
        raw_message="क्या मैं रीशेड्यूल कर सकती हूँ?",
        reference_date=REF_DATE,
    )
    assert s2["calling_result"]["detected_intent"] == "reschedule"
    assert "reschedule" in s2["response_message"].lower()

