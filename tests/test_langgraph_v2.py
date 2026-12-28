"""Mocked LangGraph v2 integration tests covering all 8 mandatory scenarios."""

from datetime import date, datetime, timezone
from typing import Any
from unittest.mock import MagicMock

from app.graph.workflow_v2 import VoiceAgentV2Workflow
from app.schemas.decision import DecisionType
from app.services.calling_memory import CallingMemoryService
from app.services.calling_service import CallingService
from app.services.decision_memory import DecisionMemoryService
from app.services.decision_service import DecisionService
from app.services.detail_memory import DetailMemoryService
from app.services.detail_service import DetailService

REF_DATE = date(2026, 12, 28)
TARGET_DATE = date(2026, 12, 30)
NOW = datetime(2026, 12, 28, 15, 45, tzinfo=timezone.utc)


def _build_workflow(
    *,
    visit_id: int = 20,
    customer_id: int = 10,
    status: str = "scheduled",
    appliance_type: str = "AC",
    do_not_call: bool = False,
    occupied_slots: list[dict[str, Any]] | None = None,
    waitlist_candidates: list[dict[str, Any]] | None = None,
) -> tuple[VoiceAgentV2Workflow, MagicMock, MagicMock]:
    pg = MagicMock()
    pg.get_visit_call_context.return_value = {
        "customer": {
            "id": customer_id,
            "name": "Priya Verma",
            "phone": "+919876543210",
            "preferred_language": "hinglish",
            "do_not_call": do_not_call,
        },
        "booking": {
            "id": visit_id,
            "booking_date": TARGET_DATE,
            "current_status": status,
            "assigned_slot": "09:00-11:00",
            "appliance_type": appliance_type,
            "priority": "normal",
        },
    }
    pg.get_scheduling_context.return_value = {
        "technicians": [
            {
                "technician_id": 1,
                "name": "Ravi",
                "skills": ["AC", "Refrigerator"],
                "available_slots": ["09:00-11:00", "11:00-13:00", "14:00-16:00", "16:00-18:00"],
                "is_active": True,
            }
        ],
        "occupied_slots": occupied_slots or [],
        "waitlist_candidates": waitlist_candidates or [],
    }
    pg.record_calling_outcome.return_value = {
        "call_response_id": 1,
        "visit_id": visit_id,
        "customer_id": customer_id,
        "visit_status": status,
        "response_status": "confirmed",
        "do_not_call": do_not_call,
        "attempt_number": 1,
    }
    pg.update_visit_details.return_value = {
        "visit_id": visit_id,
        "customer_id": customer_id,
        "updated_fields": ["visits.issue_description"],
        "visit_status": status,
        "visit_priority": "normal",
    }
    pg.persist_decision_outcome.return_value = {
        "visit_id": visit_id,
        "customer_id": customer_id,
        "decision": "schedule",
        "visit_status": "confirmed",
        "visit_priority": "normal",
        "do_not_call": do_not_call,
        "schedule_id": 100,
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
    )
    return wf, pg, mongo


def test_scenario_1_confirm_detail_schedule_full_flow() -> None:
    wf, _pg, _mongo = _build_workflow()
    s1 = wf.run_turn(visit_id=20, call_id="c-1", dtmf_input="1", reference_date=REF_DATE)
    assert s1["status"] == "awaiting_input"
    assert s1["current_stage"] == "detail"

    s2 = wf.run_turn(
        visit_id=20,
        call_id="c-1",
        raw_message="AC cooling nahi kar raha, Indiranagar, Metro ke paas, parso 14:00-16:00",
        reference_date=REF_DATE,
    )
    assert s2["status"] == "completed"
    assert s2["decision_result"] is not None
    assert s2["decision_result"]["decision"] == DecisionType.SCHEDULE.value
    assert s2["decision_result"]["technician_id"] == 1


def test_scenario_2_incomplete_details_stays_in_detail_loop() -> None:
    wf, _pg, _mongo = _build_workflow()
    wf.run_turn(visit_id=20, call_id="c-2", dtmf_input="1", reference_date=REF_DATE)
    s2 = wf.run_turn(
        visit_id=20,
        call_id="c-2",
        raw_message="AC cooling nahi kar raha, after lunch maybe",
        reference_date=REF_DATE,
    )
    assert s2["status"] == "awaiting_input"
    assert s2["current_stage"] == "detail"
    assert s2.get("decision_result") is None


def test_scenario_3_cancellation_recommends_waitlist_backfill() -> None:
    wf, _pg, _mongo = _build_workflow(
        waitlist_candidates=[
            {
                "waiting_list_id": 7,
                "customer_id": 77,
                "appliance_type": "AC",
                "preferred_date": TARGET_DATE,
                "preferred_slot": "09:00-11:00",
                "priority": "urgent",
                "created_at": NOW,
            }
        ]
    )
    s1 = wf.run_turn(visit_id=20, call_id="c-3", dtmf_input="2", reference_date=REF_DATE)
    assert s1["status"] == "completed"
    assert s1["decision_result"]["decision"] == DecisionType.REJECT.value
    assert s1["decision_result"]["waitlist_backfill_candidate_id"] == 7


def test_scenario_4_changed_mind_after_confirmation_cancels() -> None:
    wf, _pg, _mongo = _build_workflow()
    wf.run_turn(visit_id=20, call_id="c-4", dtmf_input="1", reference_date=REF_DATE)
    s2 = wf.run_turn(
        visit_id=20,
        call_id="c-4",
        dtmf_input="2",
        raw_message="Sorry won't be home",
        reference_date=REF_DATE,
    )
    assert s2["status"] == "completed"
    assert s2["calling_result"]["final_outcome"] == "changed_mind"
    assert s2["decision_result"]["decision"] == DecisionType.REJECT.value


def test_scenario_5_no_answer_retries_then_escalates() -> None:
    wf, _pg, _mongo = _build_workflow()
    s1 = wf.run_turn(visit_id=20, call_id="c-5", no_answer=True, max_retries=2, reference_date=REF_DATE)
    assert s1["status"] == "awaiting_retry"
    assert s1["requires_human_review"] is False

    s2 = wf.run_turn(visit_id=20, call_id="c-5", no_answer=True, max_retries=2, reference_date=REF_DATE)
    assert s2["status"] == "escalated_human"
    assert s2["requires_human_review"] is True


def test_scenario_6_invalid_dtmf_7_retries_safely() -> None:
    wf, _pg, _mongo = _build_workflow()
    s1 = wf.run_turn(visit_id=20, call_id="c-6", dtmf_input="7", max_retries=3, reference_date=REF_DATE)
    assert s1["status"] == "awaiting_retry"
    assert s1["calling_result"]["final_outcome"] == "invalid_input"
    assert s1.get("decision_result") is None


def test_scenario_7_dnc_stops_immediately_and_blocks_followup() -> None:
    wf, _pg, _mongo = _build_workflow()
    s1 = wf.run_turn(
        visit_id=20,
        call_id="c-7",
        raw_message="Dobara call mat karo",
        reference_date=REF_DATE,
    )
    assert s1["status"] == "stopped_dnc"
    assert s1["dnc_requested"] is True
    assert s1.get("decision_result") is None

    s2 = wf.run_turn(visit_id=20, call_id="c-7", dtmf_input="1", reference_date=REF_DATE)
    assert s2["status"] == "stopped_dnc"
    assert s2["dnc_requested"] is True


def test_scenario_8_urgent_safety_hazard_escalates_and_skips_decision() -> None:
    wf, _pg, _mongo = _build_workflow()
    s1 = wf.run_turn(
        visit_id=20,
        call_id="c-8",
        dtmf_input="1",
        raw_message="AC se jalne ki smell aa rahi hai",
        reference_date=REF_DATE,
    )
    assert s1["status"] == "escalated_human"
    assert s1["urgency_flag"] is True
    assert s1["requires_human_review"] is True
    assert s1.get("decision_result") is None
