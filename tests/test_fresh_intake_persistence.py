"""Persistence, idempotency, restart recovery, scheduling handoff & escalation tests for fresh intake."""

from datetime import date, datetime, timezone
from typing import Any
from unittest.mock import MagicMock

from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from app.db.models import Base, Customer, FinalSchedule, Technician, Visit
from app.schemas.rag import RagAnswerResult
from app.services.decision_memory import DecisionMemoryService
from app.services.decision_service import DecisionService
from app.services.intake_flow import IntakeSessionManager, extract_indian_phone, run_intake_turn
from app.services.postgres_service import PostgresDataService

REF_DATE = date(2026, 12, 29)
TOMORROW = date(2026, 12, 30)


class InMemoryMongoService:
    """Deterministic in-memory MongoDocumentService verifying idempotency & restart recovery."""

    def __init__(self) -> None:
        self.transcripts: dict[tuple[str, str], dict[str, Any]] = {}
        self.snapshots: dict[tuple[str, str], dict[str, Any]] = {}
        self.decisions: dict[tuple[str, str], dict[str, Any]] = {}

    def append_call_message(self, **kwargs: Any) -> dict[str, Any]:
        key = (kwargs["call_id"], kwargs["message_id"])
        inserted = key not in self.transcripts
        if inserted:
            self.transcripts[key] = dict(kwargs)
        return {"call_id": key[0], "message_id": key[1], "inserted": inserted, "id": str(len(self.transcripts))}

    def save_detail_snapshot(self, **kwargs: Any) -> dict[str, Any]:
        key = (kwargs["call_id"], kwargs["snapshot_id"])
        inserted = key not in self.snapshots
        if inserted:
            doc = dict(kwargs["payload"])
            doc["call_id"] = kwargs["call_id"]
            doc["snapshot_id"] = kwargs["snapshot_id"]
            doc["visit_id"] = kwargs.get("visit_id")
            doc["customer_id"] = kwargs.get("customer_id")
            doc["turn_number"] = kwargs["turn_number"]
            doc["agent_name"] = kwargs.get("agent_name", "detail_agent_v2")
            doc["created_at"] = kwargs.get("timestamp") or datetime.now(timezone.utc)
            self.snapshots[key] = doc
        return {"call_id": key[0], "snapshot_id": key[1], "inserted": inserted, "id": str(len(self.snapshots))}

    def get_latest_intake_snapshot(self, call_id: str) -> dict[str, Any] | None:
        matches = [
            d
            for d in self.snapshots.values()
            if d["call_id"] == call_id and d.get("agent_name") == "fresh_intake_v2"
        ]
        if not matches:
            return None
        return max(matches, key=lambda d: (d["turn_number"], d["created_at"]))

    def save_decision_log(self, **kwargs: Any) -> dict[str, Any]:
        key = (kwargs["call_id"], kwargs["decision_id"])
        inserted = key not in self.decisions
        if inserted:
            doc = dict(kwargs["payload"])
            doc["call_id"] = kwargs["call_id"]
            doc["decision_id"] = kwargs["decision_id"]
            doc["visit_id"] = kwargs.get("visit_id")
            doc["customer_id"] = kwargs.get("customer_id")
            doc["agent_name"] = kwargs.get("agent_name", "decision_agent_v2")
            self.decisions[key] = doc
        return {"call_id": key[0], "decision_id": key[1], "inserted": inserted, "id": str(len(self.decisions))}


def _build_sqlite_pg() -> tuple[PostgresDataService, Any]:
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine)()
    session.add(
        Technician(
            name="Ravi Verma",
            phone="+919800000001",
            skills="AC,Refrigerator",
            available_slots="09:00-11:00,11:00-13:00,14:00-16:00,16:00-18:00",
            is_active=True,
        )
    )
    session.commit()
    return PostgresDataService(session), session


def test_extract_indian_phone_requires_real_mobile() -> None:
    assert extract_indian_phone("My number is 9876543210") == "+919876543210"
    assert extract_indian_phone("+91 98765-43210") == "+919876543210"
    assert extract_indian_phone("Hello, no phone here") is None
    assert extract_indian_phone("12345") is None


def test_full_fresh_intake_persists_to_sqlite_mongo_and_schedules_real_technician() -> None:
    pg, db = _build_sqlite_pg()
    mongo = InMemoryMongoService()
    dec_mem = DecisionMemoryService(
        decision_service=DecisionService(),
        postgres_service=pg,
        mongo_service=mongo,
    )
    sess = IntakeSessionManager().get_or_create("persist-s1")

    turns = [
        "Hello",
        "My refrigerator is not cooling properly.",
        "Yes, that is correct.",
        "Yes please book a technician.",
        "Heerapatti, Azamgarh",
        "Near City Hospital",
        "9876543210",
        "Tomorrow",
        "14:00-16:00",
    ]
    last_resp = None
    for idx, msg in enumerate(turns, start=1):
        last_resp = run_intake_turn(
            sess,
            raw_message=msg,
            message_id=f"m-{idx}",
            reference_date=REF_DATE,
            postgres_service=pg,
            mongo_service=mongo,
            decision_memory=dec_mem,
        )

    assert last_resp is not None
    assert last_resp["status"] == "completed"
    assert last_resp["visit_id"] is not None
    assert last_resp["decision_result"]["decision"] == "schedule"
    assert last_resp["decision_result"]["technician_name"] == "Ravi Verma"
    assert last_resp["decision_result"]["assigned_slot"] == "14:00-16:00"
    assert last_resp["decision_result"]["postgres_persisted"] is True

    # Real PostgreSQL rows exist (NO fabricated phone!)
    customers = db.scalars(select(Customer)).all()
    visits = db.scalars(select(Visit)).all()
    schedules = db.scalars(select(FinalSchedule)).all()
    assert len(customers) == 1
    assert customers[0].phone == "+919876543210"
    assert len(visits) == 1
    assert visits[0].appliance_type == "Refrigerator"
    assert len(schedules) == 1
    assert schedules[0].time_slot == "14:00-16:00"

    # Real MongoDB transcripts + snapshots + decision log exist
    assert len(mongo.transcripts) == len(turns) * 2
    assert len(mongo.snapshots) == len(turns)
    assert any(d["decision"] == "schedule" for d in mongo.decisions.values())

    # Exact duplicate message_id retry creates NO duplicates
    retry = run_intake_turn(
        sess,
        raw_message="14:00-16:00",
        message_id="m-9",
        reference_date=REF_DATE,
        postgres_service=pg,
        mongo_service=mongo,
        decision_memory=dec_mem,
    )
    assert retry["visit_id"] == last_resp["visit_id"]
    assert db.query(Customer).count() == 1
    assert db.query(Visit).count() == 1
    assert db.query(FinalSchedule).count() == 1


def test_restart_recovery_rehydrates_from_mongo_snapshot() -> None:
    mongo = InMemoryMongoService()
    mgr1 = IntakeSessionManager()
    s1 = mgr1.get_or_create("restart-s1")

    run_intake_turn(s1, raw_message="My refrigerator is not cooling.", reference_date=REF_DATE, mongo_service=mongo)
    run_intake_turn(s1, raw_message="Yes", reference_date=REF_DATE, mongo_service=mongo)

    # Simulate backend restart: brand-new empty IntakeSessionManager
    mgr2 = IntakeSessionManager()
    s2 = mgr2.get_or_create("restart-s1")
    r3 = run_intake_turn(s2, raw_message="Yes please", reference_date=REF_DATE, mongo_service=mongo)

    assert r3["current_stage"] == "detail"
    assert r3["detail_result"]["details"]["appliance_type"] == "Refrigerator"
    assert r3["detail_result"]["details"]["appliance_problem"] == "Not cooling"
    assert r3["detail_result"]["details"]["booking_consented"] is True


def test_escalation_persisted_consistently_across_all_three_mongo_collections() -> None:
    # 1. Safety hazard
    m1 = InMemoryMongoService()
    s1 = IntakeSessionManager().get_or_create("esc-safety")
    r1 = run_intake_turn(s1, raw_message="There is a burning smell.", reference_date=REF_DATE, mongo_service=m1)
    assert r1["status"] == "escalated_human"
    assert r1["urgency_flag"] is True
    assert any(t.get("final_outcome") == "escalated_human" and t.get("requires_human_review") for t in m1.transcripts.values())
    assert any(d.get("human_escalation_required") and d.get("urgency_flag") for d in m1.snapshots.values())
    assert any(d.get("decision") == "urgent_escalation" and d.get("requires_human_review") for d in m1.decisions.values())

    # 2. Unknown FAQ price
    m2 = InMemoryMongoService()
    rag = MagicMock()
    rag.answer_question.return_value = RagAnswerResult(
        question="Commercial wine cooler price?",
        answer="I don't have verified pricing. Escalating to a human coordinator.",
        answered_from_context=False,
        needs_human_escalation=True,
        reason="Top similarity (0.25) below threshold (0.55).",
        top_similarity=0.25,
        sources=[],
    )
    s2 = IntakeSessionManager().get_or_create("esc-faq")
    r2 = run_intake_turn(s2, raw_message="Commercial wine cooler price?", reference_date=REF_DATE, rag_service=rag, db_session=MagicMock(), mongo_service=m2)
    assert r2["status"] == "escalated_human"
    assert any(d.get("decision") == "human_review" and d.get("requires_human_review") for d in m2.decisions.values())

    # 3. Max detail turns reached
    m3 = InMemoryMongoService()
    s3 = IntakeSessionManager().get_or_create("esc-max")
    run_intake_turn(s3, raw_message="My refrigerator is not cooling.", reference_date=REF_DATE, mongo_service=m3)
    run_intake_turn(s3, raw_message="Yes", reference_date=REF_DATE, mongo_service=m3)
    run_intake_turn(s3, raw_message="Yes please", reference_date=REF_DATE, mongo_service=m3)
    r3 = None
    for _ in range(3):
        r3 = run_intake_turn(s3, raw_message="not sure yet", reference_date=REF_DATE, max_detail_turns=3, mongo_service=m3)
    assert r3 is not None and r3["status"] == "escalated_human"
    assert "maximum detail-collection turns" in r3["escalation_reason"].lower()
    assert any(d.get("decision") == "human_review" and d.get("requires_human_review") for d in m3.decisions.values())


def test_db_failure_never_claims_booking_success() -> None:
    pg = MagicMock()
    pg.get_or_create_fresh_intake_booking.side_effect = RuntimeError("DB down")
    mongo = InMemoryMongoService()
    dec_mem = MagicMock()

    sess = IntakeSessionManager().get_or_create("fail-db")
    for msg in [
        "My refrigerator is not cooling.",
        "Yes",
        "Yes please",
        "Heerapatti, Azamgarh",
        "Near City Hospital",
        "9876543210",
        "Tomorrow",
    ]:
        run_intake_turn(sess, raw_message=msg, reference_date=REF_DATE, postgres_service=pg, mongo_service=mongo, decision_memory=dec_mem)

    final_resp = run_intake_turn(
        sess,
        raw_message="14:00-16:00",
        reference_date=REF_DATE,
        postgres_service=pg,
        mongo_service=mongo,
        decision_memory=dec_mem,
    )
    assert final_resp["status"] == "escalated_human"
    assert final_resp["requires_human_review"] is True
    assert final_resp["decision_result"] is None
    assert "could not confirm" in final_resp["response_message"].lower()


def test_dnc_marks_real_customer_without_fabricating_phone() -> None:
    pg, db = _build_sqlite_pg()
    db.add(Customer(name="Real User", phone="+919999988888", address="Test Area", preferred_language="english"))
    db.commit()

    assert pg.mark_customer_dnc_by_phone("+919999988888") is True
    assert db.scalar(select(Customer).where(Customer.phone == "+919999988888")).do_not_call is True
    assert pg.mark_customer_dnc_by_phone("+919000000000") is False
    assert db.query(Customer).count() == 1
