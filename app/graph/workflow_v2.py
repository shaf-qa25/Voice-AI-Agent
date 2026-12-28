"""v2 LangGraph workflow connecting B1 Calling, B2 Detail, and B3 Decision services."""

from datetime import date
from typing import Any

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.checkpoint.memory import MemorySaver
from langgraph.graph import END, START, StateGraph

from app.graph.state import VoiceAgentV2State
from app.schemas.calling import (
    CallState,
    CallingDecisionResult,
    CallingOutcome,
)
from app.schemas.decision import (
    DecisionType,
    DetailUrgencyContext,
)
from app.schemas.detail import (
    DetailHandoffPayload,
    DetailState,
)
from app.services.calling_memory import CallingMemoryService
from app.services.decision_memory import DecisionMemoryService
from app.services.detail_memory import DetailMemoryService


class VoiceAgentV2Workflow:
    """Thin LangGraph orchestrator over B1, B2, and B3 memory services (zero duplicated logic)."""

    def __init__(
        self,
        *,
        calling_memory: CallingMemoryService,
        detail_memory: DetailMemoryService,
        decision_memory: DecisionMemoryService,
        checkpointer: BaseCheckpointSaver[Any] | None = None,
    ) -> None:
        self.calling_memory = calling_memory
        self.detail_memory = detail_memory
        self.decision_memory = decision_memory
        self.checkpointer: BaseCheckpointSaver[Any] = (
            checkpointer if checkpointer is not None else MemorySaver()
        )
        self.graph = self._build_graph()

    # -------- Routers --------

    def _entry_router(self, state: VoiceAgentV2State) -> str:
        if state.get("dnc_requested"):
            return "stop_dnc"

        stage = state.get("current_stage")
        dtmf = state.get("dtmf_input")
        no_answer = bool(state.get("no_answer"))
        raw = (state.get("raw_message") or "").strip()

        if stage == "detail" and dtmf is None and not no_answer:
            return "detail"

        calling_res = state.get("calling_result") or {}
        if (
            calling_res.get("final_outcome") in (CallingOutcome.CONFIRMED.value, CallingOutcome.RESCHEDULE_REQUESTED.value)
            and raw
            and dtmf is None
            and not no_answer
            and not state.get("detail_handoff")
        ):
            return "detail"

        return "calling"

    def _after_calling(self, state: VoiceAgentV2State) -> str:
        calling_res = state.get("calling_result") or {}
        outcome = calling_res.get("final_outcome")

        if state.get("dnc_requested") or outcome == CallingOutcome.DO_NOT_CALL.value:
            return END

        if outcome in (CallingOutcome.CANCELLED.value, CallingOutcome.CHANGED_MIND.value):
            return "decision"

        if outcome == CallingOutcome.ESCALATED_HUMAN.value or state.get("requires_human_review"):
            return "human_escalation"

        if outcome in (CallingOutcome.NO_ANSWER.value, CallingOutcome.INVALID_INPUT.value):
            return END

        if outcome in (CallingOutcome.CONFIRMED.value, CallingOutcome.RESCHEDULE_REQUESTED.value):
            if (state.get("raw_message") or "").strip():
                return "detail"
            return END

        return END

    def _after_detail(self, state: VoiceAgentV2State) -> str:
        if state.get("urgency_flag") or state.get("requires_human_review"):
            return "human_escalation"
        if state.get("detail_handoff") is not None:
            return "decision"
        return END

    def _after_decision(self, state: VoiceAgentV2State) -> str:
        if state.get("requires_human_review"):
            return "human_escalation"
        return END

    # -------- Nodes --------

    def _calling_node(self, state: VoiceAgentV2State) -> dict[str, Any]:
        call_id = state["call_id"]
        visit_id = state["visit_id"]
        max_retries = state.get("max_retries", 3)

        raw_call_state = state.get("calling_state")
        if raw_call_state is not None:
            call_state = CallState.model_validate(raw_call_state)
        else:
            call_state = self.calling_memory.start_or_resume_call(
                visit_id,
                call_id=call_id,
                max_retries=max_retries,
            )

        turn = self.calling_memory.process_and_persist_turn(
            call_state,
            raw_response=state.get("raw_message"),
            dtmf_input=state.get("dtmf_input"),
            no_answer=bool(state.get("no_answer")),
            message_id=state.get("message_id"),
        )
        decision = turn.decision
        warnings = list(state.get("warnings") or []) + list(turn.warnings)

        outcome = decision.final_outcome
        dnc = bool(decision.dnc_requested or outcome == CallingOutcome.DO_NOT_CALL)
        next_stage = "calling"
        status = "awaiting_input"
        awaiting = True

        if dnc:
            next_stage = "done"
            status = "stopped_dnc"
            awaiting = False
        elif outcome in (CallingOutcome.CANCELLED, CallingOutcome.CHANGED_MIND):
            next_stage = "decision"
            status = "completed"
            awaiting = False
        elif outcome == CallingOutcome.ESCALATED_HUMAN or decision.requires_human_review:
            next_stage = "human_escalation"
            status = "escalated_human"
            awaiting = False
        elif outcome in (CallingOutcome.NO_ANSWER, CallingOutcome.INVALID_INPUT):
            next_stage = "calling"
            status = "awaiting_retry"
            awaiting = True
        elif outcome in (CallingOutcome.CONFIRMED, CallingOutcome.RESCHEDULE_REQUESTED):
            next_stage = "detail"
            status = "awaiting_input"
            awaiting = True

        last_agent = next(
            (m.content for m in reversed(turn.state.conversation_history) if m.role == "agent"),
            decision.reason or outcome.value,
        )
        return {
            "calling_state": turn.state.model_dump(mode="json"),
            "calling_result": decision.model_dump(mode="json"),
            "dnc_requested": dnc,
            "requires_human_review": bool(decision.requires_human_review),
            "escalation_reason": decision.reason if decision.requires_human_review else None,
            "current_stage": next_stage,
            "status": status,
            "awaiting_customer_input": awaiting,
            "warnings": warnings,
            "response_message": last_agent,
        }

    def _detail_node(self, state: VoiceAgentV2State) -> dict[str, Any]:
        call_id = state["call_id"]
        visit_id = state["visit_id"]
        max_turns = state.get("max_detail_turns", 5)
        ref_date = date.fromisoformat(state["reference_date"]) if state.get("reference_date") else date.today()

        raw_detail_state = state.get("detail_state")
        if raw_detail_state is not None:
            detail_state = DetailState.model_validate(raw_detail_state)
        else:
            detail_state = self.detail_memory.start_or_resume_detail(
                visit_id,
                call_id=call_id,
                max_turns=max_turns,
            )

        turn = self.detail_memory.process_and_persist_turn(
            detail_state,
            state.get("raw_message") or "",
            reference_date=ref_date,
            message_id=state.get("message_id"),
        )
        res = turn.result
        warnings = list(state.get("warnings") or []) + list(turn.warnings)

        detail_urgency: dict[str, Any] | None = None
        if res.urgency_flag or res.human_escalation_required:
            reason = res.escalation_reason or "Detail Agent escalation required."
            detail_urgency = DetailUrgencyContext(
                urgency_flag=res.urgency_flag,
                urgency_reason=reason if res.urgency_flag else None,
                human_escalation_required=res.human_escalation_required,
                escalation_reason=reason if res.human_escalation_required else None,
            ).model_dump(mode="json")

        if res.urgency_flag or res.human_escalation_required:
            stage = "human_escalation"
            status = "escalated_human"
            awaiting = False
            reply = res.next_question or res.escalation_reason or "Escalated to human coordinator."
        elif res.ready_for_decision and res.handoff_payload is not None:
            stage = "decision"
            status = "awaiting_input"
            awaiting = False
            reply = "All required details collected. Proceeding to scheduling decision."
        else:
            stage = "detail"
            status = "awaiting_input"
            awaiting = True
            reply = res.next_question or "Please provide the remaining booking details."

        return {
            "detail_state": turn.state.model_dump(mode="json"),
            "detail_result": res.model_dump(mode="json"),
            "detail_handoff": (
                res.handoff_payload.model_dump(mode="json")
                if res.handoff_payload is not None
                else None
            ),
            "detail_urgency": detail_urgency,
            "urgency_flag": bool(res.urgency_flag),
            "requires_human_review": bool(res.human_escalation_required),
            "escalation_reason": res.escalation_reason,
            "current_stage": stage,
            "status": status,
            "awaiting_customer_input": awaiting,
            "warnings": warnings,
            "response_message": reply,
        }

    def _decision_node(self, state: VoiceAgentV2State) -> dict[str, Any]:
        calling_decision = (
            CallingDecisionResult.model_validate(state["calling_result"])
            if state.get("calling_result") is not None
            else None
        )
        detail_handoff = (
            DetailHandoffPayload.model_validate(state["detail_handoff"])
            if state.get("detail_handoff") is not None
            else None
        )
        detail_urgency = (
            DetailUrgencyContext.model_validate(state["detail_urgency"])
            if state.get("detail_urgency") is not None
            else None
        )

        persisted = self.decision_memory.decide_and_persist_visit(
            call_id=state["call_id"],
            visit_id=state["visit_id"],
            calling_decision=calling_decision,
            detail_handoff=detail_handoff,
            detail_urgency=detail_urgency,
        )
        decision = persisted.decision
        warnings = list(state.get("warnings") or []) + list(persisted.warnings)

        if decision.decision in (DecisionType.URGENT_ESCALATION, DecisionType.HUMAN_REVIEW):
            stage = "human_escalation"
            status = "escalated_human"
        else:
            stage = "done"
            status = "completed"

        return {
            "decision_result": decision.model_dump(mode="json"),
            "requires_human_review": bool(decision.requires_human_review),
            "escalation_reason": decision.reason if decision.requires_human_review else None,
            "current_stage": stage,
            "status": status,
            "awaiting_customer_input": False,
            "warnings": warnings,
            "response_message": decision.reason,
        }

    def _human_escalation_node(self, state: VoiceAgentV2State) -> dict[str, Any]:
        reason = state.get("escalation_reason") or "Escalated to human coordinator for manual review."
        return {
            "current_stage": "human_escalation",
            "status": "escalated_human",
            "requires_human_review": True,
            "awaiting_customer_input": False,
            "escalation_reason": reason,
            "response_message": f"Escalated to human coordinator: {reason}",
        }

    def _build_graph(self):
        builder = StateGraph(VoiceAgentV2State)

        builder.add_node("calling", self._calling_node)
        builder.add_node("detail", self._detail_node)
        builder.add_node("decision", self._decision_node)
        builder.add_node("human_escalation", self._human_escalation_node)

        builder.add_conditional_edges(
            START,
            self._entry_router,
            {
                "calling": "calling",
                "detail": "detail",
                "stop_dnc": END,
            },
        )
        builder.add_conditional_edges(
            "calling",
            self._after_calling,
            {
                "detail": "detail",
                "decision": "decision",
                "human_escalation": "human_escalation",
                END: END,
            },
        )
        builder.add_conditional_edges(
            "detail",
            self._after_detail,
            {
                "decision": "decision",
                "human_escalation": "human_escalation",
                END: END,
            },
        )
        builder.add_conditional_edges(
            "decision",
            self._after_decision,
            {
                "human_escalation": "human_escalation",
                END: END,
            },
        )
        builder.add_edge("human_escalation", END)

        return builder.compile(checkpointer=self.checkpointer)

    def run_turn(
        self,
        *,
        visit_id: int,
        call_id: str,
        raw_message: str | None = None,
        dtmf_input: str | None = None,
        no_answer: bool = False,
        message_id: str | None = None,
        reference_date: date | None = None,
        max_retries: int = 3,
        max_detail_turns: int = 5,
    ) -> VoiceAgentV2State:
        """Execute one stateful turn across the B1 -> B2 -> B3 LangGraph pipeline."""
        turn_input: VoiceAgentV2State = {
            "visit_id": visit_id,
            "call_id": call_id,
            "raw_message": raw_message,
            "dtmf_input": dtmf_input,
            "no_answer": no_answer,
            "message_id": message_id,
            "max_retries": max_retries,
            "max_detail_turns": max_detail_turns,
            "reference_date": (reference_date or date.today()).isoformat(),
        }
        config = {"configurable": {"thread_id": call_id}}
        return self.graph.invoke(turn_input, config=config)
