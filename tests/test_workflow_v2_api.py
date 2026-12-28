"""Mocked FastAPI and checkpointing tests for B4 Step 2 v2 workflow endpoint."""

from datetime import date
from typing import Any
from unittest.mock import MagicMock

from fastapi.testclient import TestClient
from langgraph.checkpoint.memory import MemorySaver
from pymongo.errors import PyMongoError
from sqlalchemy.exc import SQLAlchemyError

from app.api.workflow_v2 import get_v2_workflow
from app.graph.workflow_v2 import VoiceAgentV2Workflow
from app.main import create_app
from app.services.calling_memory import CallingMemoryService
from app.services.calling_service import CallingService
from app.services.decision_memory import DecisionMemoryService
from app.services.decision_service import DecisionService
from app.services.detail_memory import DetailMemoryService
from app.services.detail_service import DetailService

REF_DATE = "2026-12-28"
TARGET_DATE = date(2026, 12, 30)


def _build_mocked_workflow(*, checkpointer: Any = None) -> tuple[VoiceAgentV2Workflow, MagicMock]:
    pg = MagicMock()
    pg.get_visit_call_context.return_value = {
        "customer": {
            "id": 10,
            "name": "Priya Verma",
            "phone": "+919876543210",
            "preferred_language": "hinglish",
            "do_not_call": False,
        },
        "booking": {
            "id": 20,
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
        "visit_id": 20,
        "customer_id": 10,
        "visit_status": "confirmed",
        "response_status": "confirmed",
        "do_not_call": False,
        "attempt_number": 1,
    }
    pg.update_visit_details.return_value = {
        "visit_id": 20,
        "customer_id": 10,
        "updated_fields": ["visits.issue_description"],
        "visit_status": "confirmed",
        "visit_priority": "normal",
    }
    pg.persist_decision_outcome.return_value = {
        "visit_id": 20,
        "customer_id": 10,
        "decision": "schedule",
        "visit_status": "confirmed",
        "visit_priority": "normal",
        "do_not_call": False,
        "schedule_id": 101,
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
        checkpointer=checkpointer or MemorySaver(),
    )
    return wf, pg


def _make_client(monkeypatch: Any, workflow: Any) -> TestClient:
    monkeypatch.setattr("app.main.init_checkpointer", lambda: None)
    monkeypatch.setattr("app.main.close_checkpointer", lambda: None)
    monkeypatch.setattr("app.main.close_postgres_engine", lambda: None)
    monkeypatch.setattr("app.main.close_mongo_client", lambda: None)
    app = create_app()
    app.dependency_overrides[get_v2_workflow] = lambda: workflow
    return TestClient(app)


def test_workflow_v2_api_resumes_same_session_id(monkeypatch: Any) -> None:
    wf, _pg = _build_mocked_workflow()
    with _make_client(monkeypatch, wf) as client:
        r1 = client.post(
            "/api/v2/workflow/turn",
            json={
                "session_id": "sess-100",
                "visit_id": 20,
                "dtmf_input": "1",
                "reference_date": REF_DATE,
            },
        )
        assert r1.status_code == 200
        b1 = r1.json()
        assert b1["session_id"] == "sess-100"
        assert b1["current_stage"] == "detail"
        assert b1["status"] == "awaiting_input"

        # Second turn with same session_id resumes directly into Detail -> Decision
        r2 = client.post(
            "/api/v2/workflow/turn",
            json={
                "session_id": "sess-100",
                "visit_id": 20,
                "raw_message": "AC cooling nahi kar raha, Indiranagar, Metro ke paas, parso 14:00-16:00",
                "reference_date": REF_DATE,
            },
        )
        assert r2.status_code == 200
        b2 = r2.json()
        assert b2["status"] == "completed"
        assert b2["decision_result"]["decision"] == "schedule"
        assert b2["decision_result"]["technician_id"] == 1


def test_workflow_v2_api_validation_errors(monkeypatch: Any) -> None:
    wf, _pg = _build_mocked_workflow()
    with _make_client(monkeypatch, wf) as client:
        assert client.post("/api/v2/workflow/turn", json={"session_id": "   ", "visit_id": 20}).status_code == 422
        assert client.post("/api/v2/workflow/turn", json={"session_id": "s1", "visit_id": 0}).status_code == 422
        assert client.post("/api/v2/workflow/turn", json={"session_id": "s1", "visit_id": 20, "dtmf_input": "12345678901"}).status_code == 422


def test_workflow_v2_api_safe_error_handling(monkeypatch: Any) -> None:
    bad_wf = MagicMock()

    # ValueError -> 400
    bad_wf.run_turn.side_effect = ValueError("Visit with id=999 not found.")
    with _make_client(monkeypatch, bad_wf) as client:
        r = client.post("/api/v2/workflow/turn", json={"session_id": "s1", "visit_id": 999})
        assert r.status_code == 400
        assert "not found" in r.json()["detail"]

    # SQLAlchemyError -> 500 without leaking secrets
    bad_wf.run_turn.side_effect = SQLAlchemyError("postgresql://user:SECRET_PW@neon/db down")
    with _make_client(monkeypatch, bad_wf) as client:
        r = client.post("/api/v2/workflow/turn", json={"session_id": "s1", "visit_id": 20})
        assert r.status_code == 500
        assert "SECRET_PW" not in r.text

    # PyMongoError -> 503 without leaking secrets
    bad_wf.run_turn.side_effect = PyMongoError("mongodb+srv://user:SECRET_MONGO@cluster down")
    with _make_client(monkeypatch, bad_wf) as client:
        r = client.post("/api/v2/workflow/turn", json={"session_id": "s1", "visit_id": 20})
        assert r.status_code == 503
        assert "SECRET_MONGO" not in r.text

    # Unexpected error -> 500 safe message
    bad_wf.run_turn.side_effect = RuntimeError("internal secret traceback")
    with _make_client(monkeypatch, bad_wf) as client:
        r = client.post("/api/v2/workflow/turn", json={"session_id": "s1", "visit_id": 20})
        assert r.status_code == 500
        assert "secret" not in r.text


def test_get_v2_workflow_uses_postgres_checkpointer(monkeypatch: Any) -> None:
    from app.api import workflow_v2

    fake_cp = MemorySaver()
    get_cp_mock = MagicMock(return_value=fake_cp)
    monkeypatch.setattr(workflow_v2, "get_checkpointer", get_cp_mock)

    wf = workflow_v2.get_v2_workflow(db=MagicMock())
    get_cp_mock.assert_called_once()
    assert wf.checkpointer is fake_cp
