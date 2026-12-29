"""Regression and safety tests for the exact 8 mandatory Shramii assignment scenarios."""

from datetime import date, datetime, timezone
import re
from unittest.mock import MagicMock

from app.schemas.decision import DecisionType
from app.schemas.rag import RagAnswerResult
from app.services.intake_flow import IntakeSession, run_intake_turn
from scripts.run_assignment_scenarios import build_isolated_workflow

REF_DATE = date(2026, 12, 28)
TARGET_DATE = date(2026, 12, 30)
NOW = datetime(2026, 12, 28, 15, 45, tzinfo=timezone.utc)


def test_case_1_wrong_keypad_input_7_rejects_and_keeps_state() -> None:
    wf = build_isolated_workflow(visit_id=201)
    res = wf.run_turn(visit_id=201, call_id="a-1", dtmf_input="7", max_retries=3, reference_date=REF_DATE)
    assert res["current_stage"] == "calling"
    assert res["status"] == "awaiting_retry"
    assert res["calling_result"]["final_outcome"] == "invalid_input"
    assert res.get("decision_result") is None
    assert "1 to confirm" in res["response_message"]
    assert "2 to cancel" in res["response_message"]
    assert "3 to reschedule" in res["response_message"]


def test_case_2_no_answer_retries_and_escalates_without_booking() -> None:
    wf = build_isolated_workflow(visit_id=202)
    t1 = wf.run_turn(visit_id=202, call_id="a-2", no_answer=True, max_retries=2, reference_date=REF_DATE)
    assert t1["current_stage"] == "calling"
    assert t1["status"] == "awaiting_retry"
    assert t1["requires_human_review"] is False
    assert t1.get("decision_result") is None

    t2 = wf.run_turn(visit_id=202, call_id="a-2", no_answer=True, max_retries=2, reference_date=REF_DATE)
    assert t2["current_stage"] == "human_escalation"
    assert t2["status"] == "escalated_human"
    assert t2["requires_human_review"] is True
    assert t2.get("decision_result") is None


def test_case_3_changed_mind_text_only_overrides_previous_dtmf_1() -> None:
    wf = build_isolated_workflow(
        visit_id=203,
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
    t1 = wf.run_turn(visit_id=203, call_id="a-3", dtmf_input="1", reference_date=REF_DATE)
    assert t1["current_stage"] == "detail"
    assert t1["status"] == "awaiting_input"

    # Latest message alone (no DTMF 2) must override the earlier DTMF 1 confirmation.
    t2 = wf.run_turn(
        visit_id=203,
        call_id="a-3",
        raw_message="Actually, I will not be home.",
        reference_date=REF_DATE,
    )
    assert t2["status"] == "completed"
    assert t2["calling_result"]["final_outcome"] == "changed_mind"
    assert t2["decision_result"]["decision"] == DecisionType.REJECT.value
    assert t2["decision_result"]["waitlist_backfill_candidate_id"] == 42


def test_case_4_unclear_preferred_time_does_not_invent_slot() -> None:
    wf = build_isolated_workflow(visit_id=204)
    wf.run_turn(visit_id=204, call_id="a-4", dtmf_input="1", reference_date=REF_DATE)
    t2 = wf.run_turn(
        visit_id=204,
        call_id="a-4",
        raw_message="AC is not cooling, Indiranagar near Metro, tomorrow. Come sometime after lunch, maybe.",
        reference_date=REF_DATE,
    )
    assert t2["current_stage"] == "detail"
    assert t2["status"] == "awaiting_input"
    assert t2.get("decision_result") is None
    assert "09:00-11:00" in t2["response_message"]
    assert "14:00-16:00" in t2["response_message"]


def test_case_5_full_slot_rejected_and_confirmed_only_after_alt_selected() -> None:
    occupied = [
        {
            "technician_id": 1,
            "scheduled_date": TARGET_DATE,
            "time_slot": "14:00-16:00",
            "visit_id": 999,
        }
    ]
    wf_full = build_isolated_workflow(visit_id=205, occupied_slots=occupied)
    wf_full.run_turn(visit_id=205, call_id="a-5a", dtmf_input="1", reference_date=REF_DATE)
    r_full = wf_full.run_turn(
        visit_id=205,
        call_id="a-5a",
        raw_message="AC not cooling, Indiranagar, near Metro station, 2026-12-30, 14:00-16:00",
        reference_date=REF_DATE,
    )
    assert r_full["status"] == "completed"
    assert r_full["decision_result"]["decision"] == DecisionType.WAITLIST.value
    assert r_full["decision_result"]["assigned_slot"] is None
    alts = [a.get("time_slot") or a.get("slot") for a in r_full["decision_result"]["suggested_alternatives"]]
    assert "14:00-16:00" not in alts
    assert "11:00-13:00" in alts

    # Selecting an available alternative confirms the booking.
    wf_alt = build_isolated_workflow(visit_id=206, occupied_slots=occupied)
    wf_alt.run_turn(visit_id=206, call_id="a-5b", dtmf_input="1", reference_date=REF_DATE)
    r_alt = wf_alt.run_turn(
        visit_id=206,
        call_id="a-5b",
        raw_message="AC not cooling, Indiranagar, near Metro station, 2026-12-30, 11:00-13:00",
        reference_date=REF_DATE,
    )
    assert r_alt["status"] == "completed"
    assert r_alt["decision_result"]["decision"] == DecisionType.SCHEDULE.value
    assert r_alt["decision_result"]["assigned_slot"] == "11:00-13:00"


def test_case_6_burning_smell_prioritises_safety_and_escalates() -> None:
    wf = build_isolated_workflow(visit_id=207)
    res = wf.run_turn(
        visit_id=207,
        call_id="a-6",
        raw_message="There is a burning smell.",
        reference_date=REF_DATE,
    )
    assert res["current_stage"] == "human_escalation"
    assert res["status"] == "escalated_human"
    assert res["urgency_flag"] is True
    assert res["requires_human_review"] is True
    assert res.get("decision_result") is None
    assert "burning smell" in res["response_message"].lower()


def test_case_7_unknown_repair_cost_never_invents_price() -> None:
    rag_miss = RagAnswerResult(
        question="How much does it cost to repair a commercial wine cooler?",
        answer="I don't have verified pricing for that repair. I am escalating this to a human coordinator.",
        answered_from_context=False,
        needs_human_escalation=True,
        reason="Top similarity (0.29) below threshold (0.55).",
        top_similarity=0.29,
        sources=[],
    )
    wf = build_isolated_workflow(visit_id=208, rag_result=rag_miss)
    res = wf.run_turn(
        visit_id=208,
        call_id="a-7",
        raw_message="How much does it cost to repair a commercial wine cooler?",
        reference_date=REF_DATE,
    )
    assert res["current_stage"] == "human_escalation"
    assert res["status"] == "escalated_human"
    assert res["requires_human_review"] is True
    assert res.get("decision_result") is None
    assert not re.search(r"(?:₹|rs\.?|\$|inr)\s*\d+", res["response_message"], re.IGNORECASE)


def test_case_8_dnc_overrides_followup_and_faq() -> None:
    rag_mock = MagicMock()
    wf = build_isolated_workflow(visit_id=209)
    wf.rag_service = rag_mock
    wf.db_session = MagicMock()

    t1 = wf.run_turn(
        visit_id=209,
        call_id="a-8",
        raw_message="Do not call me again.",
        reference_date=REF_DATE,
    )
    assert t1["current_stage"] == "done"
    assert t1["status"] == "stopped_dnc"
    assert t1["dnc_requested"] is True
    assert t1.get("decision_result") is None

    t2 = wf.run_turn(
        visit_id=209,
        call_id="a-8",
        dtmf_input="1",
        raw_message="What is AC service charge?",
        reference_date=REF_DATE,
    )
    assert t2["status"] == "stopped_dnc"
    assert t2["dnc_requested"] is True
    assert t2.get("decision_result") is None
    rag_mock.answer_question.assert_not_called()


def test_no_state_leakage_between_sessions() -> None:
    wf_dnc = build_isolated_workflow(visit_id=210)
    wf_clean = build_isolated_workflow(visit_id=211)

    r1 = wf_dnc.run_turn(visit_id=210, call_id="iso-1", raw_message="Do not call me again.", reference_date=REF_DATE)
    assert r1["status"] == "stopped_dnc"

    r2 = wf_clean.run_turn(visit_id=211, call_id="iso-2", dtmf_input="1", reference_date=REF_DATE)
    assert r2["status"] == "awaiting_input"
    assert r2["dnc_requested"] is False
    assert r2["current_stage"] == "detail"


def test_fresh_intake_dnc_and_safety_remain_intact() -> None:
    s_safe = IntakeSession(session_id="fresh-safe")
    r_safe = run_intake_turn(s_safe, raw_message="There is a burning smell.")
    assert r_safe["status"] == "escalated_human"
    assert r_safe["urgency_flag"] is True

    s_dnc = IntakeSession(session_id="fresh-dnc")
    r_dnc = run_intake_turn(s_dnc, raw_message="Do not call me again.")
    assert r_dnc["status"] == "stopped_dnc"
    assert r_dnc["dnc_requested"] is True
