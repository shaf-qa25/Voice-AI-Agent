"""Thin orchestration service connecting CallingService with PostgreSQL and MongoDB."""

from datetime import datetime, timezone
from typing import Any
from uuid import uuid4

from pydantic import BaseModel, Field

from app.schemas.calling import (
    BookingContext,
    CallIntent,
    CallState,
    CallingDecisionResult,
    CallingOutcome,
    ConversationStatus,
    CustomerContext,
    MessageReference,
)
from app.services.calling_service import CallingService
from app.services.mongo_service import MongoDocumentService
from app.services.postgres_service import PostgresDataService

_VALID_ROLES: frozenset[str] = frozenset({"agent", "customer", "system"})
_VALID_LANGUAGES: frozenset[str] = frozenset({"english", "hindi", "hinglish"})
_RETRY_INTENTS: frozenset[str] = frozenset(
    {CallIntent.NO_ANSWER.value, CallIntent.INVALID_INPUT.value}
)
_VALID_CONVERSATION_STATUSES: frozenset[str] = frozenset(s.value for s in ConversationStatus)
_MAX_DTMF_LENGTH = 10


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


def _to_message_reference(doc: dict[str, Any]) -> MessageReference | None:
    role = doc.get("role")
    content = doc.get("content")
    if role not in _VALID_ROLES or not isinstance(content, str) or not content.strip():
        return None
    language = doc.get("language")
    if language not in _VALID_LANGUAGES:
        language = None
    return MessageReference(
        message_id=doc.get("message_id") if isinstance(doc.get("message_id"), str) else None,
        role=role,
        content=content,
        language=language,
        timestamp=_parse_timestamp(doc.get("created_at")),
    )


def generate_call_id(visit_id: int) -> str:
    """Generate a unique, deterministic-prefix call ID for a visit call session."""
    clean_visit_id = _require_positive_int(visit_id, "visit_id")
    return f"call-{clean_visit_id}-{uuid4().hex[:12]}"


class CallingTurnPersistenceResult(BaseModel):
    """Structured result of processing and persisting a single Calling Agent turn."""

    state: CallState
    decision: CallingDecisionResult
    call_response_id: int | None = None
    postgres_persisted: bool = False
    mongo_customer_persisted: bool = False
    mongo_agent_persisted: bool = False
    warnings: list[str] = Field(default_factory=list)


class CallingMemoryService:
    """Coordinates CallingService (logic), PostgresDataService (truth), and MongoDocumentService (history)."""

    def __init__(
        self,
        *,
        calling_service: CallingService,
        postgres_service: PostgresDataService,
        mongo_service: MongoDocumentService,
    ) -> None:
        self.calling_service = calling_service
        self.postgres_service = postgres_service
        self.mongo_service = mongo_service

    def start_or_resume_call(
        self,
        visit_id: int,
        *,
        call_id: str | None = None,
        max_retries: int = 3,
    ) -> CallState:
        """Load authoritative PostgreSQL context and optionally restore MongoDB history.

        MongoDB history never overrides PostgreSQL customer, booking, or DNC state.
        """
        clean_visit_id = _require_positive_int(visit_id, "visit_id")
        if isinstance(max_retries, bool) or not isinstance(max_retries, int) or not (1 <= max_retries <= 10):
            raise ValueError("max_retries must be an integer between 1 and 10.")
        is_resume = call_id is not None
        if call_id is not None:
            clean_call_id = call_id.strip() if isinstance(call_id, str) else ""
            if not clean_call_id:
                raise ValueError("call_id must be a non-empty string.")
        else:
            clean_call_id = generate_call_id(clean_visit_id)

        context = self.postgres_service.get_visit_call_context(clean_visit_id)
        if context is None:
            raise ValueError(f"Visit with id={clean_visit_id} not found.")

        cust_data = context["customer"]
        booking_data = context["booking"]
        dnc_active = bool(cust_data["do_not_call"])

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

        history: list[MessageReference] = []
        restored_retry_count = 0
        restored_status: ConversationStatus | None = None
        if is_resume:
            raw_messages = self.mongo_service.get_call_messages(clean_call_id)
            for doc in raw_messages:
                if not isinstance(doc, dict):
                    continue
                msg = _to_message_reference(doc)
                if msg is None:
                    continue
                history.append(msg)
                # Accurately count retry-triggering customer intents (never total message count).
                if msg.role == "customer" and doc.get("detected_intent") in _RETRY_INTENTS:
                    restored_retry_count += 1
                meta = doc.get("metadata")
                if isinstance(meta, dict):
                    meta_status = meta.get("conversation_status")
                    if isinstance(meta_status, str) and meta_status in _VALID_CONVERSATION_STATUSES:
                        restored_status = ConversationStatus(meta_status)

        retry_count = min(restored_retry_count, max_retries)
        if dnc_active:
            status = ConversationStatus.STOPPED_DNC
            dnc_reason = "Customer is marked Do-Not-Call in PostgreSQL."
        else:
            status = restored_status if restored_status is not None else ConversationStatus.INITIATED
            dnc_reason = None

        return CallState(
            call_id=clean_call_id,
            customer=customer_ctx,
            booking=booking_ctx,
            conversation_status=status,
            retry_count=retry_count,
            max_retries=max_retries,
            dnc_requested=dnc_active,
            dnc_reason=dnc_reason,
            conversation_history=history,
        )

    def _map_outcome_to_postgres(
        self,
        decision: CallingDecisionResult,
    ) -> tuple[str, str | None]:
        if decision.final_outcome == CallingOutcome.ESCALATED_HUMAN:
            trigger = (
                "no_answer"
                if decision.detected_intent == CallIntent.NO_ANSWER
                else "invalid_input"
            )
            return trigger, "escalated"
        return decision.final_outcome.value, None

    def process_and_persist_turn(
        self,
        state: CallState,
        *,
        raw_response: str | None = None,
        dtmf_input: str | None = None,
        no_answer: bool = False,
        message_id: str | None = None,
        timestamp: datetime | None = None,
    ) -> CallingTurnPersistenceResult:
        """Process one turn in memory, commit PostgreSQL first, then persist MongoDB messages.

        - ``PENDING`` (FAQ) turns skip PostgreSQL ``CallResponse`` insertion.
        - Turns for already-DNC customers skip redundant PostgreSQL outcome writes.
        - If PostgreSQL raises, the original exception propagates and MongoDB is not written.
        - If MongoDB fails after PostgreSQL commits, accurate persistence flags and warnings
          are returned while preserving the committed PostgreSQL state.
        """
        if dtmf_input is not None:
            if not isinstance(dtmf_input, str):
                raise ValueError("dtmf_input must be a string or None.")
            clean_dtmf: str | None = dtmf_input.strip() or None
            if clean_dtmf is not None and len(clean_dtmf) > _MAX_DTMF_LENGTH:
                raise ValueError(f"dtmf_input must not exceed {_MAX_DTMF_LENGTH} characters.")
        else:
            clean_dtmf = None

        prior_customer_turns = sum(1 for msg in state.conversation_history if msg.role == "customer")
        attempt_number = prior_customer_turns + 1

        if message_id is not None:
            clean_customer_msg_id = message_id.strip() if isinstance(message_id, str) else ""
            if not clean_customer_msg_id:
                raise ValueError("message_id must be a non-empty string.")
        else:
            clean_customer_msg_id = f"{state.call_id}-t{attempt_number}-customer"
        agent_msg_id = f"{clean_customer_msg_id}-agent"

        now = timestamp or datetime.now(timezone.utc)
        was_already_dnc = (
            state.dnc_requested or state.conversation_status == ConversationStatus.STOPPED_DNC
        )

        # 1. Pure deterministic CallingService transition
        updated_state, decision = self.calling_service.handle_turn(
            state,
            raw_response=raw_response,
            dtmf_input=clean_dtmf,
            no_answer=no_answer,
            message_id=clean_customer_msg_id,
            timestamp=now,
        )

        # Stamp deterministic message_id onto the newly appended agent message
        history = list(updated_state.conversation_history)
        customer_msg = history[-2]
        agent_msg = history[-1].model_copy(update={"message_id": agent_msg_id})
        history[-1] = agent_msg
        updated_state = updated_state.model_copy(update={"conversation_history": history})

        # 2. Persist PostgreSQL first (authoritative business outcome & DNC state)
        postgres_persisted = False
        call_response_id: int | None = None
        should_write_pg = (
            not was_already_dnc and decision.final_outcome != CallingOutcome.PENDING
        )
        if should_write_pg:
            response_status, visit_status_override = self._map_outcome_to_postgres(decision)
            pg_result = self.postgres_service.record_calling_outcome(
                visit_id=updated_state.booking.booking_id,
                customer_id=updated_state.customer.customer_id,
                response_status=response_status,
                attempt_number=attempt_number,
                visit_status=visit_status_override,
                dtmf_input=clean_dtmf,
                raw_message=raw_response,
                do_not_call=decision.dnc_requested,
            )
            postgres_persisted = True
            call_response_id = pg_result.get("call_response_id")

        # 3. Persist MongoDB second (both customer and agent messages, correlated by call_id & call_response_id)
        warnings: list[str] = []
        shared_metadata: dict[str, Any] = {
            "call_response_id": call_response_id,
            "attempt_number": attempt_number,
            "conversation_status": updated_state.conversation_status.value,
            "dtmf_input": clean_dtmf,
        }

        cust_mongo_res = self.mongo_service.append_call_message(
            call_id=updated_state.call_id,
            message_id=clean_customer_msg_id,
            visit_id=updated_state.booking.booking_id,
            customer_id=updated_state.customer.customer_id,
            role=customer_msg.role,
            content=customer_msg.content,
            timestamp=customer_msg.timestamp,
            language=customer_msg.language,
            detected_intent=decision.detected_intent.value,
            metadata=shared_metadata,
        )
        mongo_customer_persisted = cust_mongo_res is not None
        if not mongo_customer_persisted:
            warnings.append("Customer transcript message was not persisted to MongoDB.")

        agent_mongo_res = self.mongo_service.append_call_message(
            call_id=updated_state.call_id,
            message_id=agent_msg_id,
            visit_id=updated_state.booking.booking_id,
            customer_id=updated_state.customer.customer_id,
            role=agent_msg.role,
            content=agent_msg.content,
            timestamp=agent_msg.timestamp,
            language=agent_msg.language,
            detected_intent=decision.detected_intent.value,
            metadata=shared_metadata,
        )
        mongo_agent_persisted = agent_mongo_res is not None
        if not mongo_agent_persisted:
            warnings.append("Agent transcript message was not persisted to MongoDB.")

        return CallingTurnPersistenceResult(
            state=updated_state,
            decision=decision,
            call_response_id=call_response_id,
            postgres_persisted=postgres_persisted,
            mongo_customer_persisted=mongo_customer_persisted,
            mongo_agent_persisted=mongo_agent_persisted,
            warnings=warnings,
        )

    def get_customer_history(self, customer_id: int, *, limit: int = 50) -> list[dict[str, Any]]:
        """Retrieve long-term customer transcript history separately from active CallState."""
        return self.mongo_service.get_customer_transcripts(customer_id, limit=limit)
