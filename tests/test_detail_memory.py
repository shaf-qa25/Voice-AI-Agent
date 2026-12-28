"""Mocked tests for B2 Step 4 Detail Agent persistence (MongoDB, PostgreSQL, DetailMemoryService)."""

from datetime import date, datetime, timezone
from types import SimpleNamespace
from typing import Any
from unittest.mock import MagicMock

import pytest
from pymongo.errors import PyMongoError
from sqlalchemy.exc import SQLAlchemyError

from app.db.models import Customer, Visit
from app.schemas.detail import DetailField, DetailStatus, FieldConfidenceSource
from app.services.detail_memory import DetailMemoryService
from app.services.detail_service import DetailService
from app.services.mongo_service import MongoDocumentService
from app.services.postgres_service import PostgresDataService

REF_DATE = date(2026, 12, 28)
NOW = datetime(2026, 12, 28, 14, 30, tzinfo=timezone.utc)


class _FakeUpdateResult:
    def __init__(self, upserted_id: Any) -> None:
        self.upserted_id = upserted_id


class _FakeExtractedCollection:
    def __init__(self) -> None:
        self.docs: list[dict[str, Any]] = []
        self._counter = 0

    def update_one(
        self,
        filter_doc: dict[str, Any],
        update_doc: dict[str, Any],
        *,
        upsert: bool = False,
    ) -> _FakeUpdateResult:
        for existing in self.docs:
            if (
                existing.get("call_id") == filter_doc.get("call_id")
                and existing.get("snapshot_id") == filter_doc.get("snapshot_id")
            ):
                return _FakeUpdateResult(upserted_id=None)
        if not upsert:
            return _FakeUpdateResult(upserted_id=None)
        self._counter += 1
        new_id = f"ext-{self._counter}"
        payload = dict(update_doc.get("$setOnInsert", {}))
        payload["_id"] = new_id
        self.docs.append(payload)
        return _FakeUpdateResult(upserted_id=new_id)

    def find_one(self, filter_doc: dict[str, Any], sort: Any = None) -> dict[str, Any] | None:
        matches = [
            d
            for d in self.docs
            if d.get("call_id") == filter_doc.get("call_id")
            and d.get("agent_name") == filter_doc.get("agent_name")
        ]
        if not matches:
            return None
        matches.sort(key=lambda d: (d.get("turn_number", 0), d.get("created_at")), reverse=True)
        return matches[0]


def _make_customer(*, customer_id: int = 10, landmark: str | None = "Old Landmark") -> SimpleNamespace:
    return SimpleNamespace(
        id=customer_id,
        name="Aarav Sharma",
        phone="+919876543210",
        preferred_language="hinglish",
        do_not_call=False,
        landmark=landmark,
    )


def _make_visit(
    *,
    visit_id: int = 20,
    customer_id: int = 10,
    appliance_type: str = "AC",
    status: str = "confirmed",
    priority: str = "normal",
    time_slot: str = "10:00-12:00",
    scheduled_date: date = date(2026, 12, 30),
    customer: SimpleNamespace | None = None,
) -> SimpleNamespace:
    return SimpleNamespace(
        id=visit_id,
        customer_id=customer_id,
        appliance_type=appliance_type,
        issue_description=None,
        status=status,
        priority=priority,
        time_slot=time_slot,
        scheduled_date=scheduled_date,
        customer=customer,
    )


def _mock_pg_session(visit: SimpleNamespace, customer: SimpleNamespace) -> MagicMock:
    session = MagicMock()
    session.execute.return_value.scalar_one_or_none.return_value = visit

    def _get(model: type, obj_id: int):
        if model is Visit:
            return visit if visit.id == obj_id else None
        if model is Customer:
            return customer if customer.id == obj_id else None
        return None

    session.get.side_effect = _get
    return session


# ---------------------------------------------------------------------------
# MongoDB snapshot helper tests
# ---------------------------------------------------------------------------


def test_mongo_save_and_get_latest_detail_snapshot(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = _FakeExtractedCollection()
    # Add a legacy v1 doc that must be ignored by v2 lookup
    fake.docs.append({"call_id": "call-1", "agent_name": "detail_agent", "turn_number": 99})
    monkeypatch.setattr("app.services.mongo_service.get_extracted_details_collection", lambda: fake)
    svc = MongoDocumentService()

    first = svc.save_detail_snapshot(
        call_id="call-1",
        snapshot_id="call-1-detail-t1",
        visit_id=20,
        customer_id=10,
        turn_number=1,
        payload={"status": "collecting", "details": {"appliance_type": "AC"}},
        timestamp=NOW,
    )
    dup = svc.save_detail_snapshot(
        call_id="call-1",
        snapshot_id="call-1-detail-t1",
        visit_id=20,
        customer_id=10,
        turn_number=1,
        payload={"status": "overwritten"},
        timestamp=NOW,
    )
    assert first is not None and first["inserted"] is True
    assert dup is not None and dup["inserted"] is False

    latest = svc.get_latest_detail_snapshot("call-1")
    assert latest is not None
    assert latest["agent_name"] == "detail_agent_v2"
    assert latest["status"] == "collecting"
    assert latest["turn_number"] == 1


def test_mongo_detail_snapshot_validation_and_error_degradation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    svc = MongoDocumentService()
    with pytest.raises(ValueError, match="visit_id"):
        svc.save_detail_snapshot(
            call_id="c1",
            snapshot_id="s1",
            visit_id=True,  # type: ignore[arg-type]
            customer_id=1,
            turn_number=1,
            payload={},
        )
    with pytest.raises(ValueError, match="call_id"):
        svc.get_latest_detail_snapshot("   ")

    def _boom():
        raise PyMongoError("mongodb+srv://user:SECRET@cluster down")

    monkeypatch.setattr("app.services.mongo_service.get_extracted_details_collection", _boom)
    assert (
        svc.save_detail_snapshot(
            call_id="c1",
            snapshot_id="s1",
            visit_id=1,
            customer_id=1,
            turn_number=1,
            payload={},
        )
        is None
    )
    assert svc.get_latest_detail_snapshot("c1") is None


# ---------------------------------------------------------------------------
# PostgreSQL update_visit_details tests
# ---------------------------------------------------------------------------


def test_postgres_update_visit_details_and_safety_boundaries() -> None:
    cust = _make_customer(landmark="Old Landmark")
    visit = _make_visit(
        appliance_type="AC",
        status="confirmed",
        priority="normal",
        time_slot="10:00-12:00",
        scheduled_date=date(2026, 12, 30),
        customer=cust,
    )
    session = _mock_pg_session(visit, cust)

    res = PostgresDataService(session).update_visit_details(
        visit_id=20,
        customer_id=10,
        appliance_type="Refrigerator",
        appliance_problem="Not cooling",
        address_landmark="Near Metro",
        urgency_flag=True,
        escalate=True,
    )
    assert res["visit_priority"] == "urgent"
    assert res["visit_status"] == "escalated"
    assert visit.appliance_type == "Refrigerator"
    assert visit.issue_description == "Not cooling"
    assert cust.landmark == "Near Metro"
    # Never touched by Detail Agent
    assert visit.time_slot == "10:00-12:00"
    assert visit.scheduled_date == date(2026, 12, 30)
    assert cust.do_not_call is False
    session.flush.assert_called_once()
    session.commit.assert_called_once()


def test_postgres_update_visit_details_rolls_back_on_refresh_failure() -> None:
    cust = _make_customer()
    visit = _make_visit(customer=cust)
    session = _mock_pg_session(visit, cust)
    original_exc = SQLAlchemyError("refresh failed")
    session.refresh.side_effect = original_exc

    with pytest.raises(SQLAlchemyError) as exc_info:
        PostgresDataService(session).update_visit_details(
            visit_id=20,
            customer_id=10,
            appliance_problem="Not cooling",
        )
    assert exc_info.value is original_exc
    session.flush.assert_called_once()
    session.commit.assert_not_called()
    session.rollback.assert_called_once()


# ---------------------------------------------------------------------------
# DetailMemoryService integration tests
# ---------------------------------------------------------------------------


def _build_memory_service(
    monkeypatch: pytest.MonkeyPatch,
    *,
    visit: SimpleNamespace,
    customer: SimpleNamespace,
    fake_mongo: _FakeExtractedCollection | None = None,
) -> tuple[DetailMemoryService, MagicMock, _FakeExtractedCollection]:
    fake = fake_mongo if fake_mongo is not None else _FakeExtractedCollection()
    monkeypatch.setattr("app.services.mongo_service.get_extracted_details_collection", lambda: fake)
    session = _mock_pg_session(visit, customer)
    svc = DetailMemoryService(
        detail_service=DetailService(),
        postgres_service=PostgresDataService(session),
        mongo_service=MongoDocumentService(),
    )
    return svc, session, fake


def test_detail_memory_multi_turn_persistence_and_recovery(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    cust = _make_customer(landmark=None)
    visit = _make_visit(appliance_type="AC", status="confirmed", customer=cust)
    svc, _session, fake = _build_memory_service(monkeypatch, visit=visit, customer=cust)

    state = svc.start_or_resume_detail(20, call_id="call-d-recover")
    assert state.details.appliance_type == "AC"
    assert state.field_sources[DetailField.APPLIANCE_TYPE] == FieldConfidenceSource.EXISTING_BOOKING

    # Turn 1: explicit correction + problem + vague time (vague must NOT go to PG)
    r1 = svc.process_and_persist_turn(
        state,
        "Actually it is my refrigerator, not cooling, after lunch maybe",
        reference_date=REF_DATE,
        message_id="msg-1",
        timestamp=NOW,
    )
    assert r1.postgres_persisted is True
    assert r1.mongo_persisted is True
    assert visit.appliance_type == "Refrigerator"
    assert visit.issue_description == "Not cooling"
    assert visit.time_slot == "10:00-12:00"
    assert r1.state.ambiguous_candidates[DetailField.PREFERRED_TIME_SLOT] == "after lunch maybe"

    # Simulate restart and resume using same call_id
    resumed = svc.start_or_resume_detail(20, call_id="call-d-recover")
    assert resumed.turn_count == 1
    assert resumed.details.appliance_type == "Refrigerator"
    assert resumed.details.appliance_problem == "Not cooling"
    assert resumed.ambiguous_candidates[DetailField.PREFERRED_TIME_SLOT] == "after lunch maybe"
    assert len(resumed.conversation_history) == 2

    # Turn 2: complete remaining fields
    r2 = svc.process_and_persist_turn(
        resumed,
        "Indiranagar, near Metro Station, tomorrow 14:00-16:00",
        reference_date=REF_DATE,
        message_id="msg-2",
        timestamp=NOW,
    )
    assert r2.result.ready_for_decision is True
    assert r2.result.handoff_payload is not None
    assert cust.landmark == "Near Metro Station"
    assert len(fake.docs) == 2


def test_duplicate_message_id_skipped_without_incrementing_turn(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    cust = _make_customer()
    visit = _make_visit(customer=cust)
    svc, session, fake = _build_memory_service(monkeypatch, visit=visit, customer=cust)

    state = svc.start_or_resume_detail(20, call_id="call-d-dup")
    r1 = svc.process_and_persist_turn(
        state,
        "AC is not cooling",
        reference_date=REF_DATE,
        message_id="stable-msg-1",
        timestamp=NOW,
    )
    assert r1.state.turn_count == 1
    assert len(r1.state.conversation_history) == 2
    assert len(fake.docs) == 1
    initial_commits = session.commit.call_count

    # Replay exact same message_id -> skipped cleanly
    r_dup = svc.process_and_persist_turn(
        r1.state,
        "AC is not cooling",
        reference_date=REF_DATE,
        message_id="stable-msg-1",
        timestamp=NOW,
    )
    assert r_dup.duplicate_skipped is True
    assert r_dup.state.turn_count == 1
    assert len(r_dup.state.conversation_history) == 2
    assert len(fake.docs) == 1
    assert session.commit.call_count == initial_commits
    assert r_dup.warnings


def test_unrelated_messages_without_message_id_are_not_deduplicated(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    cust = _make_customer()
    visit = _make_visit(customer=cust)
    svc, _session, fake = _build_memory_service(monkeypatch, visit=visit, customer=cust)

    state = svc.start_or_resume_detail(20, call_id="call-d-nomsgid")
    r1 = svc.process_and_persist_turn(state, "hello", reference_date=REF_DATE, timestamp=NOW)
    r2 = svc.process_and_persist_turn(r1.state, "hello", reference_date=REF_DATE, timestamp=NOW)
    assert r1.duplicate_skipped is False
    assert r2.duplicate_skipped is False
    assert r2.state.turn_count == 2
    assert len(fake.docs) == 2


def test_pg_failure_prevents_mongo_snapshot_write(monkeypatch: pytest.MonkeyPatch) -> None:
    cust = _make_customer()
    visit = _make_visit(customer=cust)
    svc, session, fake = _build_memory_service(monkeypatch, visit=visit, customer=cust)
    original_exc = SQLAlchemyError("neon unavailable")
    session.commit.side_effect = original_exc

    state = svc.start_or_resume_detail(20, call_id="call-d-pgfail")
    with pytest.raises(SQLAlchemyError) as exc_info:
        svc.process_and_persist_turn(
            state,
            "AC is not cooling",
            reference_date=REF_DATE,
            message_id="m1",
            timestamp=NOW,
        )
    assert exc_info.value is original_exc
    assert fake.docs == []


def test_mongo_failure_preserves_pg_commit_and_warns(monkeypatch: pytest.MonkeyPatch) -> None:
    cust = _make_customer()
    visit = _make_visit(customer=cust)
    session = _mock_pg_session(visit, cust)

    def _boom():
        raise PyMongoError("atlas down")

    monkeypatch.setattr("app.services.mongo_service.get_extracted_details_collection", _boom)
    svc = DetailMemoryService(
        detail_service=DetailService(),
        postgres_service=PostgresDataService(session),
        mongo_service=MongoDocumentService(),
    )

    state = svc.start_or_resume_detail(20, call_id="call-d-mfail")
    res = svc.process_and_persist_turn(
        state,
        "AC se jalne ki smell aa rahi hai",
        reference_date=REF_DATE,
        message_id="m-urgent",
        timestamp=NOW,
    )
    assert visit.priority == "urgent"
    assert visit.status == "escalated"
    assert res.postgres_persisted is True
    assert res.mongo_persisted is False
    assert res.result.handoff_payload is None
    assert len(res.warnings) == 1


def test_refused_landmark_does_not_clear_existing_landmark(monkeypatch: pytest.MonkeyPatch) -> None:
    cust = _make_customer(landmark="Existing Gate 2")
    visit = _make_visit(appliance_type="AC", customer=cust)
    svc, _session, _fake = _build_memory_service(monkeypatch, visit=visit, customer=cust)

    state = svc.start_or_resume_detail(20, call_id="call-d-refuse")
    r1 = svc.process_and_persist_turn(
        state,
        "Not cooling, Indiranagar, tomorrow 11:00-13:00",
        reference_date=REF_DATE,
        message_id="m1",
        timestamp=NOW,
    )
    r2 = svc.process_and_persist_turn(
        r1.state,
        "I don't want to share a landmark",
        reference_date=REF_DATE,
        message_id="m2",
        timestamp=NOW,
    )
    assert r2.result.ready_for_decision is True
    assert r2.result.status == DetailStatus.READY_FOR_DECISION
    assert cust.landmark == "Existing Gate 2"
