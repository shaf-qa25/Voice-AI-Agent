"""Thin orchestration service connecting DetailService with PostgreSQL and MongoDB."""

from datetime import date, datetime, timezone
from typing import Any
from uuid import uuid4

from pydantic import BaseModel, Field

from app.schemas.calling import BookingContext, CustomerContext, MessageReference
from app.schemas.detail import (
    CollectedApplianceDetails,
    DetailField,
    DetailHandoffPayload,
    DetailState,
    DetailStatus,
    DetailTurnResult,
    FieldConfidenceSource,
)
from app.services.detail_service import DetailService
from app.services.mongo_service import MongoDocumentService
from app.services.postgres_service import PostgresDataService

_VALID_ROLES: frozenset[str] = frozenset({"agent", "customer", "system"})
_VALID_LANGUAGES: frozenset[str] = frozenset({"english", "hindi", "hinglish"})
_VALID_DETAIL_FIELDS: frozenset[str] = frozenset(f.value for f in DetailField)
_VALID_SOURCES: frozenset[str] = frozenset(s.value for s in FieldConfidenceSource)
_VALID_STATUSES: frozenset[str] = frozenset(s.value for s in DetailStatus)


def _require_positive_int(value: object, field_name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        raise ValueError(f"{field_name} must be a positive integer.")
    return value


def _parse_timestamp(raw: Any) -> datetime:
    if isinstance(raw, datetime):
        return raw
    if isinstance(raw, str):
        try:
            return datetime.fromisoformat(raw)
        except ValueError:
            pass
    return datetime.now(timezone.utc)


def _restore_history(raw_history: Any) -> list[MessageReference]:
    if not isinstance(raw_history, list):
        return []
    messages: list[MessageReference] = []
    for item in raw_history:
        if not isinstance(item, dict):
            continue
        role = item.get("role")
        content = item.get("content")
        if role not in _VALID_ROLES or not isinstance(content, str) or not content.strip():
            continue
        language = item.get("language")
        if language not in _VALID_LANGUAGES:
            language = None
        messages.append(
            MessageReference(
                message_id=item.get("message_id") if isinstance(item.get("message_id"), str) else None,
                role=role,
                content=content,
                language=language,
                timestamp=_parse_timestamp(item.get("timestamp")),
            )
        )
    return messages


class DetailTurnPersistenceResult(BaseModel):
    """Structured outcome of processing and persisting a single Detail Agent turn."""

    state: DetailState
    result: DetailTurnResult
    postgres_persisted: bool = False
    updated_postgres_fields: list[str] = Field(default_factory=list)
    mongo_persisted: bool = False
    snapshot_id: str | None = None
    duplicate_skipped: bool = False
    warnings: list[str] = Field(default_factory=list)


class DetailMemoryService:
    """Coordinates DetailService (logic), PostgresDataService (truth), and MongoDocumentService (snapshots)."""

    def __init__(
        self,
        *,
        detail_service: DetailService,
        postgres_service: PostgresDataService,
        mongo_service: MongoDocumentService,
    ) -> None:
        self.detail_service = detail_service
        self.postgres_service = postgres_service
        self.mongo_service = mongo_service

    def start_or_resume_detail(
        self,
        visit_id: int,
        *,
        call_id: str,
        max_turns: int = 5,
    ) -> DetailState:
        """Load authoritative PostgreSQL context and restore the latest MongoDB snapshot if present.

        MongoDB snapshots never override PostgreSQL customer or booking identity.
        """
        clean_visit_id = _require_positive_int(visit_id, "visit_id")
        clean_call_id = call_id.strip() if isinstance(call_id, str) else ""
        if not clean_call_id:
            raise ValueError("call_id must be a non-empty string.")
        if isinstance(max_turns, bool) or not isinstance(max_turns, int) or not (1 <= max_turns <= 20):
            raise ValueError("max_turns must be an integer between 1 and 20.")

        context = self.postgres_service.get_visit_call_context(clean_visit_id)
        if context is None:
            raise ValueError(f"Visit with id={clean_visit_id} not found.")

        cust_data = context["customer"]
        booking_data = context["booking"]
        customer_ctx = CustomerContext(
            customer_id=cust_data["id"],
            name=cust_data["name"],
            phone=cust_data["phone"],
            preferred_language=cust_data["preferred_language"],
        )
        booking_ctx = BookingContext(
            booking_id=booking_data["id"],
            booking_date=booking_data["booking_date"],
            current_status=booking_data["current_status"],
            assigned_slot=booking_data["assigned_slot"],
        )

        initial = self.detail_service.create_initial_state(
            call_id=clean_call_id,
            customer=customer_ctx,
            booking=booking_ctx,
            existing_appliance_type=booking_data.get("appliance_type"),
            max_turns=max_turns,
        )

        snapshot = self.mongo_service.get_latest_detail_snapshot(clean_call_id)
        if snapshot is None:
            return initial

        # Restore validated details & progress while preserving authoritative PG customer/booking
        details_raw = snapshot.get("details")
        if isinstance(details_raw, dict):
            try:
                details = CollectedApplianceDetails.model_validate(details_raw)
            except Exception:
                details = initial.details
        else:
            details = initial.details

        sources_raw = snapshot.get("field_sources")
        field_sources: dict[DetailField, FieldConfidenceSource] = {}
        if isinstance(sources_raw, dict):
            for k, v in sources_raw.items():
                if k in _VALID_DETAIL_FIELDS and v in _VALID_SOURCES:
                    field_sources[DetailField(k)] = FieldConfidenceSource(v)

        amb_raw = snapshot.get("ambiguous_candidates")
        ambiguous: dict[DetailField, str] = {}
        if isinstance(amb_raw, dict):
            for k, v in amb_raw.items():
                if k in _VALID_DETAIL_FIELDS and isinstance(v, str) and v.strip():
                    ambiguous[DetailField(k)] = v

        refused_raw = snapshot.get("refused_fields")
        refused_fields = [
            DetailField(f)
            for f in (refused_raw if isinstance(refused_raw, list) else [])
            if f in _VALID_DETAIL_FIELDS
        ]

        missing_raw = snapshot.get("missing_fields")
        missing_fields = [
            DetailField(f)
            for f in (missing_raw if isinstance(missing_raw, list) else [])
            if f in _VALID_DETAIL_FIELDS
        ]

        status_raw = snapshot.get("status")
        status = DetailStatus(status_raw) if status_raw in _VALID_STATUSES else initial.status

        last_asked_raw = snapshot.get("last_asked_field")
        last_asked = DetailField(last_asked_raw) if last_asked_raw in _VALID_DETAIL_FIELDS else None

        turn_raw = snapshot.get("turn_number")
        turn_count = (
            turn_raw
            if isinstance(turn_raw, int) and not isinstance(turn_raw, bool) and turn_raw >= 0
            else 0
        )

        return initial.model_copy(
            update={
                "details": details,
                "field_sources": field_sources or initial.field_sources,
                "ambiguous_candidates": ambiguous,
                "refused_fields": refused_fields,
                "missing_fields": missing_fields,
                "urgency_flag": bool(snapshot.get("urgency_flag", False)),
                "urgency_reason": snapshot.get("urgency_reason") if isinstance(snapshot.get("urgency_reason"), str) else None,
                "human_escalation_required": bool(snapshot.get("human_escalation_required", False)),
                "escalation_reason": snapshot.get("escalation_reason") if isinstance(snapshot.get("escalation_reason"), str) else None,
                "status": status,
                "turn_count": turn_count,
                "last_asked_field": last_asked,
                "conversation_history": _restore_history(snapshot.get("conversation_history")),
            }
        )

    def _build_duplicate_result(self, state: DetailState, message_id: str) -> DetailTurnPersistenceResult:
        handoff: DetailHandoffPayload | None = None
        ready = state.status == DetailStatus.READY_FOR_DECISION and not state.urgency_flag and not state.human_escalation_required
        if ready:
            try:
                handoff = DetailHandoffPayload(
                    call_id=state.call_id,
                    visit_id=state.booking.booking_id,
                    customer_id=state.customer.customer_id,
                    language=state.customer.preferred_language,
                    details=state.details,
                    field_sources=state.field_sources,
                    refused_fields=state.refused_fields,
                    urgency_flag=False,
                    collected_at=state.updated_at,
                )
            except Exception:
                ready = False
                handoff = None

        last_agent_msg = next(
            (m.content for m in reversed(state.conversation_history) if m.role == "agent"),
            None,
        )
        turn_result = DetailTurnResult(
            state=state,
            status=state.status,
            next_question=None if ready else last_agent_msg,
            urgency_flag=state.urgency_flag,
            human_escalation_required=state.human_escalation_required,
            escalation_reason=state.escalation_reason,
            ready_for_decision=ready,
            handoff_payload=handoff,
        )
        return DetailTurnPersistenceResult(
            state=state,
            result=turn_result,
            postgres_persisted=False,
            updated_postgres_fields=[],
            mongo_persisted=False,
            snapshot_id=f"{state.call_id}-detail-t{state.turn_count}" if state.turn_count > 0 else None,
            duplicate_skipped=True,
            warnings=[f"Duplicate message_id '{message_id}' skipped; reused existing state."],
        )

    def process_and_persist_turn(
        self,
        state: DetailState,
        customer_message: str,
        *,
        reference_date: date,
        message_id: str | None = None,
        timestamp: datetime | None = None,
    ) -> DetailTurnPersistenceResult:
        """Process one detail turn with message-level idempotency, PG-first then Mongo-second.

        - When ``message_id`` is provided and already exists in ``state.conversation_history``
          as a customer message, skips reprocessing and returns the existing state cleanly.
        - When ``message_id`` is omitted, generates a unique ID so unrelated messages are
          never silently treated as duplicates.
        - If PostgreSQL raises, the original exception propagates and MongoDB is not written.
        - If MongoDB fails after PostgreSQL commits, returns ``mongo_persisted=False`` and a
          clear non-secret warning while preserving the committed PostgreSQL state.
        """
        if message_id is not None:
            clean_message_id = message_id.strip() if isinstance(message_id, str) else ""
            if not clean_message_id:
                raise ValueError("message_id must be a non-empty string.")
            if any(
                msg.role == "customer" and msg.message_id == clean_message_id
                for msg in state.conversation_history
            ):
                return self._build_duplicate_result(state, clean_message_id)
        else:
            clean_message_id = f"{state.call_id}-detail-m-{uuid4().hex[:12]}"

        now = timestamp or datetime.now(timezone.utc)

        # 1. Pure deterministic DetailService transition
        turn_result = self.detail_service.process_turn(
            state,
            customer_message,
            reference_date=reference_date,
            message_id=clean_message_id,
            timestamp=now,
        )
        updated_state = turn_result.state

        # Stamp stable message_id onto newly appended agent message if present
        history = list(updated_state.conversation_history)
        if history and history[-1].role == "agent" and history[-1].message_id is None:
            history[-1] = history[-1].model_copy(
                update={"message_id": f"{clean_message_id}-agent"}
            )
            updated_state = updated_state.model_copy(update={"conversation_history": history})
            turn_result = turn_result.model_copy(update={"state": updated_state})

        # 2. PostgreSQL first (only explicitly customer-confirmed factual updates + urgency/escalation)
        updates = turn_result.extracted_updates
        appliance_update = updates.get(DetailField.APPLIANCE_TYPE)
        problem_update = updates.get(DetailField.APPLIANCE_PROBLEM)
        landmark_update = updates.get(DetailField.ADDRESS_LANDMARK)
        should_write_pg = bool(
            appliance_update
            or problem_update
            or landmark_update
            or turn_result.urgency_flag
            or turn_result.human_escalation_required
        )

        postgres_persisted = False
        updated_pg_fields: list[str] = []
        if should_write_pg:
            pg_res = self.postgres_service.update_visit_details(
                visit_id=updated_state.booking.booking_id,
                customer_id=updated_state.customer.customer_id,
                appliance_type=appliance_update,
                appliance_problem=problem_update,
                address_landmark=landmark_update,
                urgency_flag=turn_result.urgency_flag,
                escalate=turn_result.human_escalation_required,
            )
            updated_pg_fields = list(pg_res.get("updated_fields", []))
            postgres_persisted = bool(updated_pg_fields)

        # 3. MongoDB second (idempotent snapshot keyed on (call_id, snapshot_id))
        snapshot_id = f"{updated_state.call_id}-detail-t{updated_state.turn_count}"
        payload: dict[str, Any] = {
            "language": updated_state.customer.preferred_language,
            "status": updated_state.status.value,
            "last_asked_field": (
                updated_state.last_asked_field.value
                if updated_state.last_asked_field is not None
                else None
            ),
            "details": updated_state.details.model_dump(mode="json"),
            "field_sources": {k.value: v.value for k, v in updated_state.field_sources.items()},
            "ambiguous_candidates": {
                k.value: v for k, v in updated_state.ambiguous_candidates.items()
            },
            "refused_fields": [f.value for f in updated_state.refused_fields],
            "missing_fields": [f.value for f in updated_state.missing_fields],
            "urgency_flag": updated_state.urgency_flag,
            "urgency_reason": updated_state.urgency_reason,
            "human_escalation_required": updated_state.human_escalation_required,
            "escalation_reason": updated_state.escalation_reason,
            "ready_for_decision": turn_result.ready_for_decision,
            "handoff_payload": (
                turn_result.handoff_payload.model_dump(mode="json")
                if turn_result.handoff_payload is not None
                else None
            ),
            "conversation_history": [
                m.model_dump(mode="json") for m in updated_state.conversation_history
            ],
            "postgres_updated_fields": updated_pg_fields,
        }

        warnings: list[str] = []
        mongo_res = self.mongo_service.save_detail_snapshot(
            call_id=updated_state.call_id,
            snapshot_id=snapshot_id,
            visit_id=updated_state.booking.booking_id,
            customer_id=updated_state.customer.customer_id,
            turn_number=updated_state.turn_count,
            payload=payload,
            timestamp=now,
        )
        mongo_persisted = mongo_res is not None
        if not mongo_persisted:
            warnings.append("Detail snapshot was not persisted to MongoDB.")

        return DetailTurnPersistenceResult(
            state=updated_state,
            result=turn_result,
            postgres_persisted=postgres_persisted,
            updated_postgres_fields=updated_pg_fields,
            mongo_persisted=mongo_persisted,
            snapshot_id=snapshot_id,
            duplicate_skipped=False,
            warnings=warnings,
        )
