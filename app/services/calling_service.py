"""Deterministic Calling Agent conversation & decision service (no LLM/DB/telephony)."""

from datetime import datetime, timezone

from app.schemas.calling import (
    CallIntent,
    CallState,
    CallingAction,
    CallingDecisionResult,
    CallingOutcome,
    ConversationStatus,
    CustomerResponse,
    MessageReference,
)
from app.services.calling_intent import detect_intent


def _customer_history_content(response: CustomerResponse) -> str:
    cleaned = response.raw_response.strip()
    if cleaned:
        return response.raw_response
    if response.dtmf_input is not None:
        return f"[DTMF:{response.dtmf_input}]"
    return "[no answer]"


class CallingService:
    """Pure, deterministic state-transition service for the v2 Calling Agent.

    Never mutates the caller's ``CallState``; always returns an updated copy
    with full conversation history preserved.
    """

    def handle_turn(
        self,
        state: CallState,
        *,
        raw_response: str | None = None,
        dtmf_input: str | None = None,
        no_answer: bool = False,
        message_id: str | None = None,
        timestamp: datetime | None = None,
    ) -> tuple[CallState, CallingDecisionResult]:
        """Detect intent from raw inputs and process the turn against ``state``."""
        previously_confirmed = state.booking.current_status == "confirmed"
        customer_response = detect_intent(
            raw_response,
            dtmf_input=dtmf_input,
            no_answer=no_answer,
            preferred_language=state.customer.preferred_language,
            previously_confirmed=previously_confirmed,
        )
        return self.process_turn(
            state,
            customer_response,
            message_id=message_id,
            timestamp=timestamp,
        )

    def process_turn(
        self,
        state: CallState,
        response: CustomerResponse,
        *,
        message_id: str | None = None,
        timestamp: datetime | None = None,
    ) -> tuple[CallState, CallingDecisionResult]:
        """Apply a structured ``CustomerResponse`` to ``state`` and produce a decision."""
        now = timestamp or datetime.now(timezone.utc)
        history = list(state.conversation_history)
        history.append(
            MessageReference(
                message_id=message_id,
                role="customer",
                content=_customer_history_content(response),
                language=response.language,
                timestamp=now,
            )
        )

        # 1. Persistent DNC guard — once DNC is set, never restart or retry
        if state.dnc_requested or state.conversation_status == ConversationStatus.STOPPED_DNC:
            dnc_reason = state.dnc_reason or "Customer previously requested Do-Not-Call."
            agent_msg = "Do-Not-Call is active for this customer. No further contact will be made."
            history.append(
                MessageReference(
                    role="agent",
                    content=agent_msg,
                    language=state.customer.preferred_language,
                    timestamp=now,
                )
            )
            updated_state = state.model_copy(
                update={
                    "conversation_status": ConversationStatus.STOPPED_DNC,
                    "dnc_requested": True,
                    "dnc_reason": dnc_reason,
                    "conversation_history": history,
                    "updated_at": now,
                }
            )
            decision = CallingDecisionResult(
                call_id=state.call_id,
                detected_intent=response.detected_intent,
                proposed_action=CallingAction.STOP_CONTACT,
                final_outcome=CallingOutcome.DO_NOT_CALL,
                requires_human_review=False,
                reason=dnc_reason,
                dnc_requested=True,
                retry_count=state.retry_count,
                timestamp=now,
            )
            return updated_state, decision

        intent = response.detected_intent
        previously_confirmed = state.booking.current_status == "confirmed"
        updated_booking = state.booking.model_copy()
        retry_count = state.retry_count
        dnc_requested = False
        dnc_reason: str | None = state.dnc_reason
        requires_human_review = False
        reason: str | None = None

        # 2. New DNC request
        if intent == CallIntent.DO_NOT_CALL:
            dnc_requested = True
            dnc_reason = "Customer requested Do-Not-Call."
            conversation_status = ConversationStatus.STOPPED_DNC
            updated_booking.current_status = "do_not_call"
            proposed_action = CallingAction.STOP_CONTACT
            final_outcome = CallingOutcome.DO_NOT_CALL
            reason = dnc_reason
            agent_msg = (
                "Understood. We have added your number to the Do-Not-Call list "
                "and will not contact you again."
            )

        # 3. Changed mind (explicit, or cancel after prior confirmation)
        elif intent == CallIntent.CHANGED_MIND or (
            previously_confirmed and intent == CallIntent.CANCEL
        ):
            conversation_status = ConversationStatus.COMPLETED
            updated_booking.current_status = "cancelled"
            proposed_action = CallingAction.REALLOCATE_SLOT
            final_outcome = CallingOutcome.CHANGED_MIND
            reason = "Customer changed mind after previous confirmation; slot released."
            agent_msg = (
                "Understood. Your previous confirmation has been cancelled and "
                "the slot will be offered to another customer."
            )

        # 4. Confirm booking
        elif intent == CallIntent.CONFIRM:
            conversation_status = ConversationStatus.COMPLETED
            updated_booking.current_status = "confirmed"
            proposed_action = CallingAction.COLLECT_DETAILS
            final_outcome = CallingOutcome.CONFIRMED
            agent_msg = "Thank you for confirming your booking. Collecting remaining details."

        # 5. Cancel booking
        elif intent == CallIntent.CANCEL:
            conversation_status = ConversationStatus.COMPLETED
            updated_booking.current_status = "cancelled"
            proposed_action = CallingAction.REALLOCATE_SLOT
            final_outcome = CallingOutcome.CANCELLED
            agent_msg = "Your booking has been cancelled. The slot will be reallocated."

        # 6. Reschedule booking
        elif intent == CallIntent.RESCHEDULE:
            conversation_status = ConversationStatus.COMPLETED
            updated_booking.current_status = "rescheduled"
            proposed_action = CallingAction.COLLECT_DETAILS
            final_outcome = CallingOutcome.RESCHEDULE_REQUESTED
            agent_msg = "Sure, let us reschedule your booking. Collecting your preferred slot."

        # 7. FAQ question (keeps booking status unchanged and awaits follow-up)
        elif intent == CallIntent.FAQ_QUESTION:
            conversation_status = ConversationStatus.AWAITING_RESPONSE
            proposed_action = CallingAction.ANSWER_FAQ
            final_outcome = CallingOutcome.PENDING
            agent_msg = "Routing your question to the knowledge base before continuing confirmation."

        # 8. No answer or invalid/unclear input -> bounded retry or escalate
        else:
            retry_count = min(state.retry_count + 1, state.max_retries)
            is_no_answer = intent == CallIntent.NO_ANSWER
            key_detail = f" (DTMF '{response.dtmf_input}')" if response.dtmf_input else ""

            if retry_count >= state.max_retries:
                conversation_status = ConversationStatus.ESCALATED_HUMAN
                updated_booking.current_status = "escalated"
                proposed_action = CallingAction.ESCALATE_HUMAN
                final_outcome = CallingOutcome.ESCALATED_HUMAN
                requires_human_review = True
                if is_no_answer:
                    reason = (
                        f"No answer reached retry limit ({retry_count}/{state.max_retries})."
                    )
                else:
                    reason = (
                        f"Invalid or unclear response{key_detail} reached retry limit "
                        f"({retry_count}/{state.max_retries})."
                    )
                agent_msg = f"Escalating to a human coordinator: {reason}"
            else:
                conversation_status = ConversationStatus.RETRY_SCHEDULED
                if is_no_answer:
                    updated_booking.current_status = "no_answer"
                    final_outcome = CallingOutcome.NO_ANSWER
                    reason = f"No answer on attempt {retry_count}/{state.max_retries}. Retry scheduled."
                    agent_msg = f"No answer received. Scheduling retry {retry_count}/{state.max_retries}."
                else:
                    final_outcome = CallingOutcome.INVALID_INPUT
                    reason = (
                        f"Unsupported or unclear input{key_detail} on attempt "
                        f"{retry_count}/{state.max_retries}. Retry scheduled."
                    )
                    agent_msg = (
                        "Invalid option. Please press 1 to confirm, 2 to cancel, or 3 to reschedule."
                    )
                proposed_action = CallingAction.RETRY_CALL

        history.append(
            MessageReference(
                role="agent",
                content=agent_msg,
                language=state.customer.preferred_language,
                timestamp=now,
            )
        )

        updated_state = state.model_copy(
            update={
                "booking": updated_booking,
                "conversation_status": conversation_status,
                "retry_count": retry_count,
                "dnc_requested": dnc_requested,
                "dnc_reason": dnc_reason,
                "conversation_history": history,
                "updated_at": now,
            }
        )

        decision = CallingDecisionResult(
            call_id=state.call_id,
            detected_intent=intent,
            proposed_action=proposed_action,
            final_outcome=final_outcome,
            requires_human_review=requires_human_review,
            reason=reason,
            dnc_requested=dnc_requested,
            retry_count=retry_count,
            timestamp=now,
        )
        return updated_state, decision
