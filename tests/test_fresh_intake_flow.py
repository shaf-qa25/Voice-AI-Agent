"""Regression tests for fresh conversational intake flow (no pre-seeded booking)."""

from datetime import date
from unittest.mock import MagicMock

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.dependencies import get_db
from app.api.router import api_router
from app.api.workflow_v2 import get_v2_workflow
from app.schemas.rag import RagAnswerResult
from app.services.intake_flow import IntakeSessionManager, run_intake_turn

REF_DATE = date(2026, 12, 29)


def test_fresh_conversation_extract_confirm_consent_and_collect_details() -> None:
    mgr = IntakeSessionManager()
    sess = mgr.get_or_create("fresh-1")

    t1 = run_intake_turn(sess, raw_message="Hello", reference_date=REF_DATE)
    assert t1["visit_id"] is None
    assert t1["current_stage"] == "greeting"
    assert "help" in t1["response_message"].lower()

    t2 = run_intake_turn(
        sess,
        raw_message="My refrigerator is not cooling properly.",
        reference_date=REF_DATE,
    )
    assert t2["current_stage"] == "confirm_issue"
    assert t2["detail_result"]["details"]["appliance_type"] == "Refrigerator"
    assert t2["detail_result"]["details"]["appliance_problem"] == "Not cooling"
    assert "is that correct" in t2["response_message"].lower()

    t3 = run_intake_turn(sess, raw_message="Yes, that's correct.", reference_date=REF_DATE)
    assert t3["current_stage"] == "ask_booking"
    assert "book a technician" in t3["response_message"].lower()

    t4 = run_intake_turn(sess, raw_message="Yes please", reference_date=REF_DATE)
    assert t4["current_stage"] == "detail"
    assert "address" in t4["response_message"].lower() or "area" in t4["response_message"].lower()

    t5 = run_intake_turn(sess, raw_message="A 25 Ablock 60 Salimpura", reference_date=REF_DATE)
    assert t5["detail_result"]["details"]["address_area"] == "A 25 Ablock 60 Salimpura"
    assert "landmark" in t5["response_message"].lower()

    t6 = run_intake_turn(sess, raw_message="Near City Hospital", reference_date=REF_DATE)
    assert "date" in t6["response_message"].lower()

    t7 = run_intake_turn(sess, raw_message="Tomorrow", reference_date=REF_DATE)
    assert "time slot" in t7["response_message"].lower()

    t8 = run_intake_turn(sess, raw_message="14:00-16:00", reference_date=REF_DATE)
    assert t8["status"] == "completed"
    assert t8["decision_result"]["decision"] == "intake_ready"
    assert t8["detail_result"]["details"]["appliance_type"] == "Refrigerator"
    assert t8["detail_result"]["details"]["preferred_time_slot"] == "14:00-16:00"


def test_declining_booking_does_not_force_workflow() -> None:
    sess = IntakeSessionManager().get_or_create("fresh-decline")
    run_intake_turn(sess, raw_message="My refrigerator is not cooling properly.", reference_date=REF_DATE)
    run_intake_turn(sess, raw_message="Yes", reference_date=REF_DATE)
    t3 = run_intake_turn(sess, raw_message="No, I'm just asking for now.", reference_date=REF_DATE)
    assert t3["detail_result"]["details"]["booking_consented"] is False
    assert t3["status"] == "awaiting_input"
    assert "won't start a booking" in t3["response_message"].lower()


def test_switching_appliance_mid_conversation_updates_context() -> None:
    sess = IntakeSessionManager().get_or_create("fresh-switch")
    run_intake_turn(sess, raw_message="My refrigerator is not cooling properly.", reference_date=REF_DATE)
    t2 = run_intake_turn(sess, raw_message="Actually my AC is leaking water.", reference_date=REF_DATE)
    assert t2["current_stage"] == "confirm_issue"
    assert t2["detail_result"]["details"]["appliance_type"] == "AC"
    assert t2["detail_result"]["details"]["appliance_problem"] == "Water leaking"
    assert t2["detail_result"]["details"]["issue_confirmed"] is False


def test_faq_answered_without_forcing_booking() -> None:
    rag = MagicMock()
    rag.answer_question.return_value = RagAnswerResult(
        question="AC service ka charge kitna hai?",
        answer="AC Regular Service charge is ₹599.",
        answered_from_context=True,
        needs_human_escalation=False,
        reason="AC Repair Price List",
        top_similarity=0.90,
        sources=[],
    )
    sess = IntakeSessionManager().get_or_create("fresh-faq")
    res = run_intake_turn(
        sess,
        raw_message="AC service ka charge kitna hai?",
        reference_date=REF_DATE,
        rag_service=rag,
        db_session=MagicMock(),
    )
    assert "599" in res["response_message"]
    assert res["status"] == "awaiting_input"
    assert res["detail_result"]["details"]["booking_consented"] is False


def test_safety_and_dnc_work_in_fresh_intake() -> None:
    s_safe = IntakeSessionManager().get_or_create("fresh-safe")
    r_safe = run_intake_turn(s_safe, raw_message="Mere AC se jalne ki smell aa rahi hai.", reference_date=REF_DATE)
    assert r_safe["status"] == "escalated_human"
    assert r_safe["urgency_flag"] is True

    s_dnc = IntakeSessionManager().get_or_create("fresh-dnc")
    r_dnc = run_intake_turn(s_dnc, raw_message="Do not call me again.", reference_date=REF_DATE)
    assert r_dnc["status"] == "stopped_dnc"
    assert r_dnc["dnc_requested"] is True


def test_api_workflow_turn_without_visit_id_uses_fresh_intake(monkeypatch) -> None:
    import app.api.workflow_v2 as wf_api

    fake_mongo = MagicMock()
    fake_mongo.get_latest_intake_snapshot.return_value = None
    fake_mongo.append_call_message.return_value = {"inserted": True}
    fake_mongo.save_detail_snapshot.return_value = {"inserted": True}
    fake_mongo.save_decision_log.return_value = {"inserted": True}
    monkeypatch.setattr(wf_api, "MongoDocumentService", lambda: fake_mongo)
    monkeypatch.setattr(wf_api, "PostgresDataService", lambda _db: MagicMock())
    monkeypatch.setattr(wf_api, "DecisionMemoryService", lambda **_kw: MagicMock())

    app = FastAPI()
    app.include_router(api_router)
    app.dependency_overrides[get_db] = lambda: MagicMock()
    app.dependency_overrides[get_v2_workflow] = lambda: MagicMock()
    client = TestClient(app)

    r1 = client.post("/api/v2/workflow/turn", json={"session_id": "api-fresh-isolated-1", "raw_message": "Hello"})
    assert r1.status_code == 200
    assert r1.json()["visit_id"] is None
    assert r1.json()["current_stage"] == "greeting"

    r2 = client.post(
        "/api/v2/workflow/turn",
        json={"session_id": "api-fresh-isolated-1", "raw_message": "My refrigerator is not cooling properly."},
    )
    assert r2.status_code == 200
    assert r2.json()["current_stage"] == "confirm_issue"
    assert r2.json()["detail_result"]["details"]["appliance_type"] == "Refrigerator"
