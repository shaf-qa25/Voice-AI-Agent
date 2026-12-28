"""Mocked tests for B3 Step 4 Decision Agent persistence integration."""

from datetime import date, datetime, timezone
from types import SimpleNamespace
from typing import Any
from unittest.mock import MagicMock

import pytest
from pymongo.errors import PyMongoError
from sqlalchemy.exc import IntegrityError, SQLAlchemyError

from app.db.models import Customer, FinalSchedule, Visit, WaitingListEntry
from app.schemas.calling import (
    CallIntent,
    CallingAction,
    CallingDecisionResult,
    CallingOutcome,
)
from app.schemas.decision import DecisionType, DetailUrgencyContext
from app.schemas.detail import CollectedApplianceDetails, DetailHandoffPayload
from app.services.decision_memory import DecisionMemoryService
from app.services.decision_service import DecisionService
from app.services.mongo_service import MongoDocumentService
from app.services.postgres_service import PostgresDataService

TARGET_DATE = date(2026, 12, 30)
NOW = datetime(2026, 12, 28, 15, 30, tzinfo=timezone.utc)


def _sample_handoff(*, slot: str = "14:00-16:00", appliance: str = "AC") -> DetailHandoffPayload:
    return DetailHandoffPayload(
        call_id="call-d-1",
        visit_id=20,
        customer_id=10,
        language="hinglish",
        details=CollectedApplianceDetails(
            appliance_type=appliance,
            appliance_problem="Not cooling",
            address_area="Indiranagar",
            address_landmark="Near Metro",
            preferred_date=TARGET_DATE,
            preferred_time_slot=slot,
        ),
    )


def _make_pg_mock(
    *,
    visit_status: str = "confirmed",
    do_not_call: bool = False,
    technicians: list[dict[str, Any]] | None = None,
    occupied_slots: list[dict[str, Any]] | None = None,
    waitlist_candidates: list[dict[str, Any]] | None = None,
    persist_return: dict[str, Any] | None = None,
) -> MagicMock:
    pg = MagicMock()
    pg.get_visit_call_context.return_value = {
        "customer": {
            "id": 10,
            "name": "Aarav",
            "phone": "+919876543210",
            "preferred_language": "hinglish",
            "do_not_call": do_not_call,
        },
        "booking": {
            "id": 20,
            "booking_date": TARGET_DATE,
            "current_status": visit_status,
            "assigned_slot": "14:00-16:00",
            "appliance_type": "AC",
            "priority": "normal",
        },
    }
    pg.get_scheduling_context.return_value = {
        "technicians": technicians
        if technicians is not None
        else [
            {
                "technician_id": 1,
                "name": "Ravi",
                "skills": ["AC"],
                "available_slots": ["14:00-16:00", "16:00-18:00"],
                "is_active": True,
            }
        ],
        "occupied_slots": occupied_slots if occupied_slots is not None else [],
        "waitlist_candidates": waitlist_candidates if waitlist_candidates is not None else [],
    }
    pg.persist_decision_outcome.return_value = persist_return or {
        "visit_id": 20,
        "customer_id": 10,
        "decision": "schedule",
        "visit_status": "confirmed",
        "visit_priority": "normal",
        "do_not_call": do_not_call,
        "schedule_id": 501,
        "waitlist_entry_id": None,
        "already_assigned": False,
        "duplicate_waitlist": False,
        "conflict": False,
    }
    return pg


def _make_mongo_mock(*, return_val: Any = {"inserted": True}) -> MagicMock:
    mongo = MagicMock()
    mongo.save_decision_log.return_value = return_val
    return mongo


def test_decide_and_persist_schedule_order_and_customer_id() -> None:
    events: list[str] = []
    pg = _make_pg_mock()
    pg.persist_decision_outcome.side_effect = lambda **kw: (
        events.append("postgres")
        or {
            "visit_id": 20,
            "customer_id": 10,
            "decision": kw["decision"],
            "visit_status": "confirmed",
            "visit_priority": "normal",
            "do_not_call": False,
            "schedule_id": 501,
            "waitlist_entry_id": None,
            "already_assigned": False,
            "duplicate_waitlist": False,
            "conflict": False,
        }
    )
    mongo = _make_mongo_mock()
    mongo.save_decision_log.side_effect = lambda **kw: (events.append("mongo") or {"inserted": True})

    svc = DecisionMemoryService(
        decision_service=DecisionService(),
        postgres_service=pg,
        mongo_service=mongo,
    )
    res = svc.decide_and_persist_visit(
        call_id="call-d-1",
        visit_id=20,
        detail_handoff=_sample_handoff(),
        decision_id="dec-1",
        decided_at=NOW,
    )
    assert events == ["postgres", "mongo"]
    assert res.decision.decision == DecisionType.SCHEDULE
    assert res.decision.customer_id == 10
    assert res.postgres_persisted is True
    assert res.mongo_persisted is True
    assert res.schedule_id == 501
    assert res.warnings == []


def test_decide_and_persist_waitlist_and_duplicate_flag() -> None:
    pg = _make_pg_mock(
        occupied_slots=[
            {
                "visit_id": 99,
                "technician_id": 1,
                "scheduled_date": TARGET_DATE,
                "time_slot": "14:00-16:00",
                "status": "assigned",
            }
        ],
        persist_return={
            "visit_id": 20,
            "customer_id": 10,
            "decision": "waitlist",
            "visit_status": "confirmed",
            "visit_priority": "normal",
            "do_not_call": False,
            "schedule_id": None,
            "waitlist_entry_id": 71,
            "already_assigned": False,
            "duplicate_waitlist": True,
            "conflict": False,
        },
    )
    mongo = _make_mongo_mock()
    svc = DecisionMemoryService(
        decision_service=DecisionService(),
        postgres_service=pg,
        mongo_service=mongo,
    )
    res = svc.decide_and_persist_visit(
        call_id="call-d-wl",
        visit_id=20,
        detail_handoff=_sample_handoff(),
        decided_at=NOW,
    )
    assert res.decision.decision == DecisionType.WAITLIST
    assert res.waitlist_entry_id == 71
    assert res.duplicate_waitlist is True
    assert res.schedule_id is None


def test_dnc_and_cancellation_use_authoritative_pg_customer_id() -> None:
    # DNC without detail_handoff -> must still use authoritative customer_id=10 (not visit_id=20!)
    pg_dnc = _make_pg_mock(do_not_call=True)
    mongo_dnc = _make_mongo_mock()
    svc_dnc = DecisionMemoryService(
        decision_service=DecisionService(),
        postgres_service=pg_dnc,
        mongo_service=mongo_dnc,
    )
    res_dnc = svc_dnc.decide_and_persist_visit(call_id="call-dnc", visit_id=20, decided_at=NOW)
    assert res_dnc.decision.decision == DecisionType.REJECT
    assert res_dnc.decision.customer_id == 10
    assert pg_dnc.persist_decision_outcome.call_args.kwargs["customer_id"] == 10
    assert pg_dnc.persist_decision_outcome.call_args.kwargs["is_dnc"] is True

    # Cancelled visit recommends candidate without auto-assigning
    pg_cancel = _make_pg_mock(
        visit_status="cancelled",
        waitlist_candidates=[
            {
                "waiting_list_id": 5,
                "customer_id": 40,
                "appliance_type": "AC",
                "preferred_date": TARGET_DATE,
                "preferred_slot": "14:00-16:00",
                "priority": "urgent",
                "created_at": NOW,
            }
        ],
    )
    svc_cancel = DecisionMemoryService(
        decision_service=DecisionService(),
        postgres_service=pg_cancel,
        mongo_service=_make_mongo_mock(),
    )
    res_cancel = svc_cancel.decide_and_persist_visit(
        call_id="call-cancel",
        visit_id=20,
        calling_decision=CallingDecisionResult(
            call_id="call-cancel",
            detected_intent=CallIntent.CANCEL,
            proposed_action=CallingAction.REALLOCATE_SLOT,
            final_outcome=CallingOutcome.CANCELLED,
        ),
        decided_at=NOW,
    )
    assert res_cancel.decision.decision == DecisionType.REJECT
    assert res_cancel.decision.waitlist_backfill_candidate_id == 5
    assert res_cancel.decision.assigned_slot is None
    assert res_cancel.decision.customer_id == 10


def test_urgent_escalation_and_pg_failure_prevents_mongo_log() -> None:
    pg = _make_pg_mock()
    original = SQLAlchemyError("pg down")
    pg.persist_decision_outcome.side_effect = original
    mongo = _make_mongo_mock()
    svc = DecisionMemoryService(
        decision_service=DecisionService(),
        postgres_service=pg,
        mongo_service=mongo,
    )
    with pytest.raises(SQLAlchemyError) as exc_info:
        svc.decide_and_persist_visit(
            call_id="call-urg",
            visit_id=20,
            detail_urgency=DetailUrgencyContext(urgency_flag=True, urgency_reason="Gas leak"),
            decided_at=NOW,
        )
    assert exc_info.value is original
    mongo.save_decision_log.assert_not_called()


def test_mongo_failure_preserves_pg_and_warns() -> None:
    pg = _make_pg_mock()
    mongo = _make_mongo_mock(return_val=None)
    svc = DecisionMemoryService(
        decision_service=DecisionService(),
        postgres_service=pg,
        mongo_service=mongo,
    )
    res = svc.decide_and_persist_visit(
        call_id="call-mfail",
        visit_id=20,
        detail_handoff=_sample_handoff(),
        decided_at=NOW,
    )
    assert res.postgres_persisted is True
    assert res.mongo_persisted is False
    assert len(res.warnings) == 1
    assert "MongoDB" in res.warnings[0]


def test_postgres_persist_decision_outcome_conflict_and_rollback() -> None:
    cust = SimpleNamespace(id=10, do_not_call=False)
    visit = SimpleNamespace(
        id=20,
        customer_id=10,
        scheduled_date=TARGET_DATE,
        time_slot="14:00-16:00",
        appliance_type="AC",
        issue_description="Not cooling",
        status="confirmed",
        priority="normal",
    )
    session = MagicMock()
    session.get.side_effect = lambda model, oid: visit if model is Visit else cust
    session.scalar.return_value = None
    session.begin_nested.return_value.__enter__.return_value = None
    session.begin_nested.return_value.__exit__.return_value = False
    session.flush.side_effect = IntegrityError("stmt", "params", Exception("uq_technician_date_slot"))

    res = PostgresDataService(session).persist_decision_outcome(
        visit_id=20,
        customer_id=10,
        decision="schedule",
        reason="Test conflict",
        scheduled_date=TARGET_DATE,
        assigned_slot="14:00-16:00",
        technician_id=1,
    )
    assert res["conflict"] is True
    assert res["schedule_id"] is None
    session.commit.assert_not_called()


def test_postgres_persist_decision_outcome_waitlist_prevents_duplicate() -> None:
    cust = SimpleNamespace(id=10, do_not_call=False)
    visit = SimpleNamespace(
        id=20,
        customer_id=10,
        scheduled_date=TARGET_DATE,
        time_slot="14:00-16:00",
        appliance_type="AC",
        issue_description="Not cooling",
        status="confirmed",
        priority="normal",
    )
    existing_wl = SimpleNamespace(id=77)
    session = MagicMock()
    session.get.side_effect = lambda model, oid: visit if model is Visit else cust
    session.scalar.return_value = existing_wl

    res = PostgresDataService(session).persist_decision_outcome(
        visit_id=20,
        customer_id=10,
        decision="waitlist",
        reason="Slot full",
        scheduled_date=TARGET_DATE,
        requested_slot="14:00-16:00",
    )
    assert res["duplicate_waitlist"] is True
    assert res["waitlist_entry_id"] == 77
    session.add.assert_not_called()


def test_mongo_save_decision_log_idempotent_and_safe_on_error(monkeypatch: pytest.MonkeyPatch) -> None:
    def _boom():
        raise PyMongoError("mongodb+srv://user:SECRET@cluster unreachable")

    monkeypatch.setattr("app.services.mongo_service.get_agent_decision_logs_collection", _boom)
    assert (
        MongoDocumentService().save_decision_log(
            call_id="c1",
            decision_id="d1",
            visit_id=1,
            customer_id=1,
            payload={"decision": "schedule"},
        )
        is None
    )
    with pytest.raises(ValueError, match="visit_id"):
        MongoDocumentService().save_decision_log(
            call_id="c1",
            decision_id="d1",
            visit_id=True,  # type: ignore[arg-type]
            customer_id=1,
            payload={},
        )
