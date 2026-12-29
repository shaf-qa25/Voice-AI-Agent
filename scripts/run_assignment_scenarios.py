"""Deterministic, isolated demo runner for all 8 mandatory Shramii assignment scenarios.

Uses the real LangGraph VoiceAgentV2Workflow (B1 Calling, B2 Detail, B3 Decision)
with isolated in-memory test fixtures — zero production DB writes, zero random mock
bookings, and zero state leakage between scenarios.

Usage:
    python scripts/run_assignment_scenarios.py --all
    python scripts/run_assignment_scenarios.py --scenario 3
"""

from __future__ import annotations

import argparse
from datetime import date, datetime, timezone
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
NOW = datetime(2026, 12, 28, 15, 45, tzinfo=timezone.utc)


def build_isolated_workflow(
    *,
    visit_id: int,
    customer_id: int = 10,
    appliance_type: str = "AC",
    occupied_slots: list[dict[str, Any]] | None = None,
    waitlist_candidates: list[dict[str, Any]] | None = None,
    rag_result: RagAnswerResult | None = None,
) -> VoiceAgentV2Workflow:
    """Create a fresh VoiceAgentV2Workflow backed by isolated in-memory fixtures."""
    pg = MagicMock()
    pg.get_visit_call_context.return_value = {
        "customer": {
            "id": customer_id,
            "name": "Demo Customer",
            "phone": "+910000000000",
            "preferred_language": "english",
            "do_not_call": False,
        },
        "booking": {
            "id": visit_id,
            "booking_date": TARGET_DATE,
            "current_status": "scheduled",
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
        "visit_status": "scheduled",
        "response_status": "confirmed",
        "do_not_call": False,
        "attempt_number": 1,
    }
    pg.update_visit_details.return_value = {
        "visit_id": visit_id,
        "customer_id": customer_id,
        "updated_fields": ["visits.issue_description"],
        "visit_status": "scheduled",
        "visit_priority": "normal",
    }
    pg.persist_decision_outcome.return_value = {
        "visit_id": visit_id,
        "customer_id": customer_id,
        "decision": "schedule",
        "visit_status": "confirmed",
        "visit_priority": "normal",
        "do_not_call": False,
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

    rag_service = None
    if rag_result is not None:
        rag_service = MagicMock()
        rag_service.answer_question.return_value = rag_result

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


def _print_turn(turn_label: str, user_input: str, res: dict[str, Any]) -> None:
    dec = (res.get("decision_result") or {}).get("decision")
    alts = [
        a.get("time_slot") or a.get("slot") if isinstance(a, dict) else str(a)
        for a in (res.get("decision_result") or {}).get("suggested_alternatives") or []
    ]
    print(f"  [{turn_label}] Input   : {user_input}")
    print(f"           Stage   : {res.get('current_stage')} | Status: {res.get('status')}")
    if dec:
        print(f"           Decision: {dec}" + (f" | Alternatives: {alts}" if alts else ""))
    if res.get("dnc_requested"):
        print("           DNC     : True")
    if res.get("urgency_flag"):
        print("           Urgency : True")
    if res.get("requires_human_review"):
        print("           Human   : True")
    print(f"           Agent   : {res.get('response_message')}")


def run_scenario(num: int) -> None:
    print(f"\n{'=' * 72}")
    if num == 1:
        print("SCENARIO 1 — Wrong Keypad Input (DTMF 7)")
        wf = build_isolated_workflow(visit_id=101)
        r1 = wf.run_turn(visit_id=101, call_id="demo-s1", dtmf_input="7", max_retries=3, reference_date=REF_DATE)
        _print_turn("Turn 1", "DTMF '7'", r1)
    elif num == 2:
        print("SCENARIO 2 — No Answer / Timeout Retry -> Escalation")
        wf = build_isolated_workflow(visit_id=102)
        r1 = wf.run_turn(visit_id=102, call_id="demo-s2", no_answer=True, max_retries=2, reference_date=REF_DATE)
        _print_turn("Turn 1", "no_answer=True (attempt 1/2)", r1)
        r2 = wf.run_turn(visit_id=102, call_id="demo-s2", no_answer=True, max_retries=2, reference_date=REF_DATE)
        _print_turn("Turn 2", "no_answer=True (attempt 2/2)", r2)
    elif num == 3:
        print("SCENARIO 3 — Confirmation Changed After Pressing 1")
        wf = build_isolated_workflow(
            visit_id=103,
            waitlist_candidates=[
                {
                    "waiting_list_id": 42,
                    "customer_id": 77,
                    "appliance_type": "AC",
                    "preferred_date": TARGET_DATE,
                    "preferred_slot": "09:00-11:00",
                    "priority": "urgent",
                    "created_at": NOW,
                }
            ],
        )
        r1 = wf.run_turn(visit_id=103, call_id="demo-s3", dtmf_input="1", reference_date=REF_DATE)
        _print_turn("Turn 1", "DTMF '1'", r1)
        r2 = wf.run_turn(
            visit_id=103,
            call_id="demo-s3",
            raw_message="Actually, I will not be home.",
            reference_date=REF_DATE,
        )
        _print_turn("Turn 2", "Actually, I will not be home.", r2)
    elif num == 4:
        print("SCENARIO 4 — Unclear Preferred Time ('after lunch, maybe')")
        wf = build_isolated_workflow(visit_id=104)
        r1 = wf.run_turn(visit_id=104, call_id="demo-s4", dtmf_input="1", reference_date=REF_DATE)
        _print_turn("Turn 1", "DTMF '1'", r1)
        r2 = wf.run_turn(
            visit_id=104,
            call_id="demo-s4",
            raw_message="AC is not cooling, Indiranagar near Metro, tomorrow. Come sometime after lunch, maybe.",
            reference_date=REF_DATE,
        )
        _print_turn("Turn 2", "AC is not cooling, Indiranagar near Metro, tomorrow. Come sometime after lunch, maybe.", r2)
    elif num == 5:
        print("SCENARIO 5 — Full Slot Rejection -> Alternatives -> Confirmed After Selection")
        occupied = [
            {
                "technician_id": 1,
                "scheduled_date": TARGET_DATE,
                "time_slot": "14:00-16:00",
                "visit_id": 999,
            }
        ]
        wf1 = build_isolated_workflow(visit_id=105, occupied_slots=occupied)
        wf1.run_turn(visit_id=105, call_id="demo-s5-a", dtmf_input="1", reference_date=REF_DATE)
        r1 = wf1.run_turn(
            visit_id=105,
            call_id="demo-s5-a",
            raw_message="AC not cooling, Indiranagar, near Metro station, 2026-12-30, 14:00-16:00",
            reference_date=REF_DATE,
        )
        _print_turn("Turn 1 (Full)", "Request occupied slot 2026-12-30 14:00-16:00", r1)

        wf2 = build_isolated_workflow(visit_id=106, occupied_slots=occupied)
        wf2.run_turn(visit_id=106, call_id="demo-s5-b", dtmf_input="1", reference_date=REF_DATE)
        r2 = wf2.run_turn(
            visit_id=106,
            call_id="demo-s5-b",
            raw_message="AC not cooling, Indiranagar, near Metro station, 2026-12-30, 11:00-13:00",
            reference_date=REF_DATE,
        )
        _print_turn("Turn 2 (Alt Selected)", "Select available alternative 2026-12-30 11:00-13:00", r2)
    elif num == 6:
        print("SCENARIO 6 — Urgent Safety Hazard (Burning Smell)")
        wf = build_isolated_workflow(visit_id=107)
        r1 = wf.run_turn(
            visit_id=107,
            call_id="demo-s6",
            raw_message="There is a burning smell.",
            reference_date=REF_DATE,
        )
        _print_turn("Turn 1", "There is a burning smell.", r1)
    elif num == 7:
        print("SCENARIO 7 — Unknown Repair Cost (No Fabricated Price)")
        rag_miss = RagAnswerResult(
            question="How much does it cost to repair a commercial wine cooler?",
            answer="I don't have verified pricing for commercial wine cooler repair in our knowledge base. I am escalating this to a human coordinator.",
            answered_from_context=False,
            needs_human_escalation=True,
            reason="Top similarity (0.29) below threshold (0.55).",
            top_similarity=0.29,
            sources=[],
        )
        wf = build_isolated_workflow(visit_id=108, rag_result=rag_miss)
        r1 = wf.run_turn(
            visit_id=108,
            call_id="demo-s7",
            raw_message="How much does it cost to repair a commercial wine cooler?",
            reference_date=REF_DATE,
        )
        _print_turn("Turn 1", "How much does it cost to repair a commercial wine cooler?", r1)
    elif num == 8:
        print("SCENARIO 8 — Do-Not-Call (DNC) Priority Override")
        wf = build_isolated_workflow(visit_id=109)
        r1 = wf.run_turn(
            visit_id=109,
            call_id="demo-s8",
            raw_message="Do not call me again.",
            reference_date=REF_DATE,
        )
        _print_turn("Turn 1", "Do not call me again.", r1)
        r2 = wf.run_turn(
            visit_id=109,
            call_id="demo-s8",
            dtmf_input="1",
            reference_date=REF_DATE,
        )
        _print_turn("Turn 2 (Follow-up blocked)", "DTMF '1' after DNC", r2)
    else:
        raise ValueError(f"Unknown scenario number: {num}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Run isolated Shramii assignment demo scenarios (1-8).")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--all", action="store_true", help="Run all 8 scenarios independently.")
    group.add_argument("--scenario", type=int, choices=range(1, 9), help="Run a single scenario (1-8).")
    args = parser.parse_args()

    if args.all:
        for i in range(1, 9):
            run_scenario(i)
        print(f"\n{'=' * 72}\nCompleted all 8 isolated assignment scenarios.")
    else:
        run_scenario(args.scenario)


if __name__ == "__main__":
    main()
