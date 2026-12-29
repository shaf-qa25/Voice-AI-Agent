"""v2 LangGraph workflow connecting B1 Calling, B2 Detail, and B3 Decision services."""

from datetime import date
import re
from typing import Any

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.checkpoint.memory import MemorySaver
from langgraph.graph import END, START, StateGraph

from app.graph.state import VoiceAgentV2State
from app.rag.service import RAGService
from app.schemas.calling import (
    CallIntent,
    CallState,
    CallingAction,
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
from app.schemas.rag import RagQueryInput
from app.services.calling_intent import detect_intent
from app.services.calling_memory import CallingMemoryService
from app.services.decision_memory import DecisionMemoryService
from app.services.detail_extractor import (
    detect_safety_hazard,
    extract_appliance_problem,
    extract_appliance_type,
)
from app.services.detail_memory import DetailMemoryService

_REPEAT_REQUEST_RE = re.compile(
    r"samajh nahi|dobara bata|phir se bata|fir se bata|repeat|say that again|"
    r"didn't understand|did not understand|could you repeat|pardon|"
    r"समझ नहीं|दोबारा बता|फिर से बता|दोहरा",
    re.IGNORECASE,
)

_GREETING_RE = re.compile(
    r"^\s*(?:hello|hi|hey|namaste|नमस्ते|हेलो|हैलो|सुनो)\b|"
    r"awaaz aa rahi|awaz aa rahi|can you hear me|आवाज़ आ रही|आवाज आ रही|सुन रहे हो|सुन रही हो",
    re.IGNORECASE,
)


class VoiceAgentV2Workflow:
    """Thin LangGraph orchestrator over B1, B2, B3, and RAG services (zero duplicated logic)."""

    def __init__(
        self,
        *,
        calling_memory: CallingMemoryService,
        detail_memory: DetailMemoryService,
        decision_memory: DecisionMemoryService,
        rag_service: RAGService | None = None,
        db_session: Any | None = None,
        checkpointer: BaseCheckpointSaver[Any] | None = None,
    ) -> None:
        self.calling_memory = calling_memory
        self.detail_memory = detail_memory
        self.decision_memory = decision_memory
        self.rag_service = rag_service
        self.db_session = db_session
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
            if raw:
                intent_res = detect_intent(raw, previously_confirmed=True)
                # Always allow DNC, safety, cancel, changed_mind, reschedule, and FAQ to escape detail collection
                if intent_res.detected_intent in (
                    CallIntent.DO_NOT_CALL,
                    CallIntent.CANCEL,
                    CallIntent.CHANGED_MIND,
                    CallIntent.RESCHEDULE,
                    CallIntent.FAQ_QUESTION,
                ):
                    return "calling"
                if detect_safety_hazard(raw):
                    return "safety_escalation"
                if _REPEAT_REQUEST_RE.search(raw):
                    return "repeat_prompt"
                if _GREETING_RE.search(raw):
                    return "greeting_prompt"
            return "detail"

        if raw and dtmf is None and not no_answer:
            intent_res = detect_intent(raw, previously_confirmed=False)
            # DNC always wins first
            if intent_res.detected_intent == CallIntent.DO_NOT_CALL:
                return "calling"
            # Urgent safety hazards escalate immediately even before Confirm
            if detect_safety_hazard(raw):
                return "safety_escalation"
            # Helpful repeat without burning a retry attempt
            if _REPEAT_REQUEST_RE.search(raw):
                return "repeat_prompt"
            # Natural greeting check before calling retries
            if intent_res.detected_intent == CallIntent.INVALID_INPUT and _GREETING_RE.search(raw):
                return "greeting_prompt"
            # Route spoken appliance issue statements directly into Detail Agent
            confirmed_prob, vague_prob = extract_appliance_problem(raw)
            if intent_res.detected_intent == CallIntent.INVALID_INPUT and (
                extract_appliance_type(raw) is not None
                or confirmed_prob is not None
                or vague_prob is not None
            ):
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

        if (
            calling_res.get("detected_intent") == CallIntent.FAQ_QUESTION.value
            or calling_res.get("proposed_action") == CallingAction.ANSWER_FAQ.value
        ):
            return "rag"

        if outcome in (CallingOutcome.NO_ANSWER.value, CallingOutcome.INVALID_INPUT.value):
            return END

        if outcome in (CallingOutcome.CONFIRMED.value, CallingOutcome.RESCHEDULE_REQUESTED.value):
            raw = (state.get("raw_message") or "").strip()
            if raw:
                confirmed_prob, vague_prob = extract_appliance_problem(raw)
                has_detail_hint = (
                    extract_appliance_type(raw) is not None
                    or confirmed_prob is not None
                    or vague_prob is not None
                )
                if outcome == CallingOutcome.CONFIRMED.value or has_detail_hint:
                    return "detail"
            return END

        return END

    def _after_rag(self, state: VoiceAgentV2State) -> str:
        if state.get("requires_human_review"):
            return "human_escalation"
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

    def _rag_node(self, state: VoiceAgentV2State) -> dict[str, Any]:
        question = (state.get("raw_message") or "").strip()
        calling_state = state.get("calling_state") or {}
        customer = calling_state.get("customer") or {}
        language = str(customer.get("preferred_language") or "hinglish")

        if self.rag_service is None or self.db_session is None:
            reason = "Knowledge base service is not configured."
            return {
                "rag_result": {
                    "question": question,
                    "answer": "",
                    "answered_from_context": False,
                    "needs_human_escalation": True,
                    "reason": reason,
                    "top_similarity": 0.0,
                    "sources": [],
                },
                "requires_human_review": True,
                "escalation_reason": reason,
                "current_stage": "human_escalation",
                "status": "escalated_human",
                "awaiting_customer_input": False,
                "response_message": (
                    "I cannot access our knowledge base right now. "
                    "Escalating your question to a human coordinator."
                ),
            }

        try:
            result = self.rag_service.answer_question(
                self.db_session,
                RagQueryInput(question=question or "FAQ", language=language),
            )
        except Exception as exc:
            reason = f"RAG lookup failed ({type(exc).__name__})."
            return {
                "rag_result": {
                    "question": question,
                    "answer": "",
                    "answered_from_context": False,
                    "needs_human_escalation": True,
                    "reason": reason,
                    "top_similarity": 0.0,
                    "sources": [],
                },
                "requires_human_review": True,
                "escalation_reason": reason,
                "current_stage": "human_escalation",
                "status": "escalated_human",
                "awaiting_customer_input": False,
                "response_message": (
                    "I could not verify an answer right now. "
                    "Escalating your question to a human coordinator."
                ),
            }

        rag_dump = result.model_dump(mode="json")
        if result.needs_human_escalation or not result.answered_from_context:
            reason = result.reason or "Information is not available in the knowledge base."
            return {
                "rag_result": rag_dump,
                "requires_human_review": True,
                "escalation_reason": reason,
                "current_stage": "human_escalation",
                "status": "escalated_human",
                "awaiting_customer_input": False,
                "response_message": result.answer,
            }

        resume_stage = (
            "detail"
            if state.get("detail_state") is not None and state.get("detail_handoff") is None
            else "calling"
        )
        return {
            "rag_result": rag_dump,
            "requires_human_review": False,
            "escalation_reason": None,
            "current_stage": resume_stage,
            "status": "awaiting_input",
            "awaiting_customer_input": True,
            "response_message": result.answer,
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

    def _safety_escalation_node(self, state: VoiceAgentV2State) -> dict[str, Any]:
        raw = (state.get("raw_message") or "").strip()
        hazard = detect_safety_hazard(raw) or "Urgent safety hazard reported."
        return {
            "urgency_flag": True,
            "requires_human_review": True,
            "escalation_reason": hazard,
            "current_stage": "human_escalation",
            "status": "escalated_human",
            "awaiting_customer_input": False,
            "response_message": (
                "Safety alert: Kripya surakshit ho toh appliance ka power ya gas supply turant band kar dein. "
                f"{hazard} Hum aapki request turant human coordinator ko escalate kar rahe hain."
            ),
        }

    def _repeat_prompt_node(self, state: VoiceAgentV2State) -> dict[str, Any]:
        stage = state.get("current_stage") or "calling"
        if stage == "detail":
            msg = (
                "Koi baat nahi! Kripya apni appliance problem, landmark, preferred date, "
                "aur time slot (09:00-11:00, 11:00-13:00, 14:00-16:00, 16:00-18:00) bata dijiye."
            )
        else:
            msg = (
                "Koi baat nahi! Aap apni booking confirm, cancel, ya reschedule kar sakte hain. "
                "Price ya warranty pooch sakte hain, ya seedhe apni appliance problem bata sakte hain."
            )
        return {
            "current_stage": stage,
            "status": "awaiting_input",
            "awaiting_customer_input": True,
            "response_message": msg,
        }

    def _greeting_prompt_node(self, state: VoiceAgentV2State) -> dict[str, Any]:
        stage = state.get("current_stage") or "calling"
        return {
            "current_stage": stage,
            "status": "awaiting_input",
            "awaiting_customer_input": True,
            "response_message": (
                "Haan, mujhe aapki awaaz bilkul saaf aa rahi hai! Main Shramii Voice AI hoon. "
                "Aap apni booking confirm, cancel, ya reschedule kar sakte hain, "
                "price pooch sakte hain, ya apni appliance problem bata sakte hain."
            ),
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
        builder.add_node("rag", self._rag_node)
        builder.add_node("detail", self._detail_node)
        builder.add_node("decision", self._decision_node)
        builder.add_node("safety_escalation", self._safety_escalation_node)
        builder.add_node("repeat_prompt", self._repeat_prompt_node)
        builder.add_node("greeting_prompt", self._greeting_prompt_node)
        builder.add_node("human_escalation", self._human_escalation_node)

        builder.add_conditional_edges(
            START,
            self._entry_router,
            {
                "calling": "calling",
                "detail": "detail",
                "safety_escalation": "safety_escalation",
                "repeat_prompt": "repeat_prompt",
                "greeting_prompt": "greeting_prompt",
                "stop_dnc": END,
            },
        )
        builder.add_edge("safety_escalation", END)
        builder.add_edge("repeat_prompt", END)
        builder.add_edge("greeting_prompt", END)
        builder.add_conditional_edges(
            "calling",
            self._after_calling,
            {
                "rag": "rag",
                "detail": "detail",
                "decision": "decision",
                "human_escalation": "human_escalation",
                END: END,
            },
        )
        builder.add_conditional_edges(
            "rag",
            self._after_rag,
            {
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
