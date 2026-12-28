"""Thin orchestration service connecting DecisionService with PostgreSQL and MongoDB."""

from datetime import datetime, timezone
from typing import Any
from uuid import uuid4

from pydantic import BaseModel, Field

from app.schemas.calling import BookingContext, CallingDecisionResult, CallingOutcome
from app.schemas.decision import (
    DecisionInput,
    DecisionResult,
    DecisionType,
    DetailUrgencyContext,
    ExistingBookingSlot,
    TechnicianAvailability,
    WaitlistCandidate,
)
from app.schemas.detail import DetailHandoffPayload
from app.services.decision_service import DecisionService
from app.services.mongo_service import MongoDocumentService
from app.services.postgres_service import PostgresDataService


class DecisionPersistenceResult(BaseModel):
    """Structured result of evaluating and persisting a single Decision Agent outcome."""

    decision: DecisionResult
    postgres_persisted: bool = False
    mongo_persisted: bool = False
    decision_id: str | None = None
    schedule_id: int | None = None
    waitlist_entry_id: int | None = None
    already_assigned: bool = False
    duplicate_waitlist: bool = False
    conflict: bool = False
    warnings: list[str] = Field(default_factory=list)


class DecisionMemoryService:
    """Coordinates DecisionService (logic), PostgresDataService (truth), and MongoDocumentService (audit)."""

    def __init__(
        self,
        *,
        decision_service: DecisionService,
        postgres_service: PostgresDataService,
        mongo_service: MongoDocumentService,
    ) -> None:
        self.decision_service = decision_service
        self.postgres_service = postgres_service
        self.mongo_service = mongo_service

    def decide_and_persist_visit(
        self,
        *,
        call_id: str,
        visit_id: int,
        calling_decision: CallingDecisionResult | None = None,
        detail_handoff: DetailHandoffPayload | None = None,
        detail_urgency: DetailUrgencyContext | None = None,
        decision_id: str | None = None,
        decided_at: datetime | None = None,
    ) -> DecisionPersistenceResult:
        """Load authoritative PG context, run DecisionService, commit PG first, then log MongoDB.

        - PostgreSQL is authoritative for ``customer_id``, ``do_not_call``, bookings, and schedules.
        - Cancellation backfill candidates are only recommended (never auto-assigned).
        - If PostgreSQL raises, propagates the original exception and skips MongoDB logging.
        - If MongoDB fails after PostgreSQL commits, returns ``mongo_persisted=False`` and a warning.
        """
        clean_call_id = call_id.strip() if isinstance(call_id, str) else ""
        if not clean_call_id:
            raise ValueError("call_id must be a non-empty string.")
        if decision_id is not None:
            clean_decision_id = decision_id.strip() if isinstance(decision_id, str) else ""
            if not clean_decision_id:
                raise ValueError("decision_id must be a non-empty string.")
        else:
            clean_decision_id = f"{clean_call_id}-dec-{uuid4().hex[:12]}"

        now = decided_at or datetime.now(timezone.utc)

        # 1. Load authoritative customer & booking context from PostgreSQL
        visit_ctx = self.postgres_service.get_visit_call_context(visit_id)
        if visit_ctx is None:
            raise ValueError(f"Visit with id={visit_id} not found.")

        cust_data = visit_ctx["customer"]
        booking_data = visit_ctx["booking"]
        auth_customer_id = int(cust_data["id"])
        target_date = (
            detail_handoff.details.preferred_date
            if detail_handoff is not None and detail_handoff.details.preferred_date is not None
            else booking_data["booking_date"]
        )

        # 2. Load authoritative scheduling context for target date
        sched_ctx = self.postgres_service.get_scheduling_context(target_date)
        technicians = [TechnicianAvailability(**t) for t in sched_ctx["technicians"]]
        occupied = [ExistingBookingSlot(**s) for s in sched_ctx["occupied_slots"]]
        waitlist = [WaitlistCandidate(**w) for w in sched_ctx["waitlist_candidates"]]

        booking_ctx = BookingContext(
            booking_id=booking_data["id"],
            booking_date=booking_data["booking_date"],
            current_status=booking_data["current_status"],
            assigned_slot=booking_data["assigned_slot"],
        )

        decision_input = DecisionInput(
            call_id=clean_call_id,
            booking=booking_ctx,
            customer_dnc=bool(cust_data["do_not_call"]),
            calling_decision=calling_decision,
            detail_handoff=detail_handoff,
            detail_urgency=detail_urgency,
            technicians=technicians,
            occupied_slots=occupied,
            waitlist_candidates=waitlist,
        )

        # 3. Execute deterministic DecisionService and enforce authoritative PG customer_id
        decision = self.decision_service.decide_visit(decision_input, decided_at=now)
        if decision.customer_id != auth_customer_id:
            decision = decision.model_copy(update={"customer_id": auth_customer_id})

        is_dnc = bool(
            cust_data["do_not_call"]
            or (
                calling_decision is not None
                and (
                    calling_decision.dnc_requested
                    or calling_decision.final_outcome == CallingOutcome.DO_NOT_CALL
                )
            )
            or booking_data["current_status"] == "do_not_call"
        )
        is_cancelled = bool(
            (
                calling_decision is not None
                and calling_decision.final_outcome in (CallingOutcome.CANCELLED, CallingOutcome.CHANGED_MIND)
            )
            or booking_data["current_status"] == "cancelled"
        )

        # 4. Persist PostgreSQL first (atomic transaction; exceptions abort before MongoDB)
        pg_res = self.postgres_service.persist_decision_outcome(
            visit_id=decision.visit_id,
            customer_id=auth_customer_id,
            decision=decision.decision.value,
            reason=decision.reason,
            scheduled_date=decision.scheduled_date,
            requested_slot=decision.requested_slot,
            assigned_slot=decision.assigned_slot,
            technician_id=decision.technician_id,
            assignment_source=decision.assignment_source,
            is_dnc=is_dnc,
            is_cancelled=is_cancelled,
        )

        warnings: list[str] = []
        conflict = bool(pg_res.get("conflict", False))
        if conflict:
            warnings.append(
                "Concurrent scheduling conflict detected by database unique constraint; no double booking occurred."
            )

        # 5. Persist MongoDB audit log second (agent_name='decision_agent_v2')
        mongo_payload: dict[str, Any] = {
            **decision.model_dump(mode="json"),
            "postgres_visit_status": pg_res.get("visit_status"),
            "schedule_id": pg_res.get("schedule_id"),
            "waitlist_entry_id": pg_res.get("waitlist_entry_id"),
            "already_assigned": bool(pg_res.get("already_assigned", False)),
            "duplicate_waitlist": bool(pg_res.get("duplicate_waitlist", False)),
            "conflict": conflict,
        }
        mongo_res = self.mongo_service.save_decision_log(
            call_id=clean_call_id,
            decision_id=clean_decision_id,
            visit_id=decision.visit_id,
            customer_id=auth_customer_id,
            payload=mongo_payload,
            timestamp=now,
        )
        mongo_persisted = mongo_res is not None
        if not mongo_persisted:
            warnings.append("Decision audit log was not persisted to MongoDB.")

        return DecisionPersistenceResult(
            decision=decision,
            postgres_persisted=not conflict,
            mongo_persisted=mongo_persisted,
            decision_id=clean_decision_id,
            schedule_id=pg_res.get("schedule_id"),
            waitlist_entry_id=pg_res.get("waitlist_entry_id"),
            already_assigned=bool(pg_res.get("already_assigned", False)),
            duplicate_waitlist=bool(pg_res.get("duplicate_waitlist", False)),
            conflict=conflict,
            warnings=warnings,
        )
