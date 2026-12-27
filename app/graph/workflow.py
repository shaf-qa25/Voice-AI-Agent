import os
import re
from typing import Any

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START, StateGraph
from sqlalchemy.orm import Session

from app.agents.calling_agent import (
    NOT_HOME_OR_CANCEL_PATTERNS,
    OPT_OUT_PATTERNS,
    CallingAgent,
)
from app.agents.decision_agent import DecisionAgent
from app.agents.detail_agent import DetailAgent
from app.config import get_settings
from app.graph.checkpointer import get_checkpointer
from app.graph.state import VoiceAgentState
from app.rag.service import RAGService
from app.schemas.calling import CallSimulationInput
from app.schemas.detail import DetailExtractionInput
from app.schemas.rag import RagQueryInput

FAQ_QUESTION_PATTERNS = re.compile(
    r"("
    r"\bprice\b|\bcost\b|\bcharge\b|\bcharges\b|\bfee\b|\bwarranty\b|"
    r"\bpolicy\b|\bpayment\b|\bupi\b|\bhow much\b|\bkitna\b|\bkitne\b|"
    r"\bkharcha\b|\brate\b|\btiming\b|\bhours\b|\brefund\b|\bcompressor\b"
    r")",
    re.IGNORECASE,
)

DEFAULT_MAX_RETRIES = 3


def configure_langsmith_env() -> dict[str, object]:
    """Configure currently supported LangSmith env vars without exposing secrets.

    Disables tracing gracefully if LANGSMITH_API_KEY is missing.
    """
    settings = get_settings()
    project = settings.effective_langsmith_project
    key_configured = bool(settings.langsmith_api_key)
    tracing_active = bool(settings.effective_langsmith_tracing)

    if tracing_active:
        os.environ["LANGSMITH_TRACING"] = "true"
        os.environ["LANGSMITH_PROJECT"] = project
        os.environ["LANGSMITH_API_KEY"] = settings.langsmith_api_key
        if settings.langsmith_endpoint:
            os.environ["LANGSMITH_ENDPOINT"] = settings.langsmith_endpoint
            os.environ["LANGCHAIN_ENDPOINT"] = settings.langsmith_endpoint
        if settings.langsmith_workspace_id:
            os.environ["LANGSMITH_WORKSPACE_ID"] = settings.langsmith_workspace_id
        # Keep legacy LangChain v2 flags in sync for compatibility
        os.environ["LANGCHAIN_TRACING_V2"] = "true"
        os.environ["LANGCHAIN_PROJECT"] = project
    else:
        os.environ["LANGSMITH_TRACING"] = "false"
        os.environ["LANGCHAIN_TRACING_V2"] = "false"

    return {
        "tracing_active": tracing_active,
        "api_key_configured": key_configured,
        "project": project,
        "endpoint": settings.langsmith_endpoint or "default",
        "workspace_id_configured": bool(settings.langsmith_workspace_id),
    }


def _looks_like_faq_question(message: str | None) -> bool:
    if not message:
        return False
    return bool(FAQ_QUESTION_PATTERNS.search(message))


class VoiceAgentWorkflow:
    """Stateful LangGraph orchestrator connecting Calling, Detail, RAG, Decision, and Human Handoff."""

    def __init__(
        self,
        session: Session,
        *,
        calling_agent: CallingAgent | None = None,
        detail_agent: DetailAgent | None = None,
        rag_service: RAGService | None = None,
        decision_agent: DecisionAgent | None = None,
        checkpointer: BaseCheckpointSaver[Any] | None = None,
        persist_mongo: bool = True,
    ) -> None:
        self.session = session
        self.calling_agent = calling_agent or CallingAgent(persist_mongo=persist_mongo)
        self.detail_agent = detail_agent or DetailAgent(persist_mongo=persist_mongo)
        self.rag_service = rag_service or RAGService()
        self.decision_agent = decision_agent or DecisionAgent(persist_mongo=persist_mongo)
        self.checkpointer = checkpointer if checkpointer is not None else get_checkpointer()
        self.langsmith_status = configure_langsmith_env()
        self.graph = self._build_graph()

    # -------- Routers --------

    def _entry_router(self, state: VoiceAgentState) -> str:
        if state.get("do_not_call"):
            return "stop_dnc"

        # If caller asks a FAQ/price question explicitly or in free text
        if state.get("faq_question") or _looks_like_faq_question(state.get("raw_message")):
            return "rag"

        dtmf = state.get("dtmf_input")
        raw = (state.get("raw_message") or "").strip()
        no_answer = bool(state.get("no_answer"))
        calling_res = state.get("calling_result")

        # Handle DNC or changed mind mid-conversation (e.g., pressed 1 earlier, now says not home)
        if raw and OPT_OUT_PATTERNS.search(raw):
            return "calling"
        if (
            raw
            and calling_res
            and calling_res.get("response_status") == "confirmed"
            and NOT_HOME_OR_CANCEL_PATTERNS.search(raw)
        ):
            return "calling"

        # Fresh call, keypad input, or no-answer turn
        if dtmf is not None or no_answer or (not calling_res and not raw):
            return "calling"

        # Free-text appliance/detail turn
        if raw:
            return "detail"

        return "calling"

    def _after_calling(self, state: VoiceAgentState) -> str:
        if state.get("do_not_call"):
            return END

        calling_res = state.get("calling_result") or {}
        next_action = calling_res.get("next_action")
        retry_count = state.get("retry_count", 0)
        max_retries = state.get("max_retries", DEFAULT_MAX_RETRIES)

        if next_action == "stop_contact":
            return END
        if next_action == "escalate_human":
            return "human_handoff"
        if next_action == "retry_call":
            if retry_count >= max_retries:
                return "human_handoff"
            return END
        if next_action == "reallocate_slot":
            return "decision"
        if next_action == "collect_details":
            # Only jump straight to detail_node if the caller also supplied a message this turn
            if (state.get("raw_message") or "").strip():
                return "detail"
            return END
        return END

    def _after_detail(self, state: VoiceAgentState) -> str:
        if state.get("urgency_flag") or state.get("human_handoff_required"):
            return "human_handoff"

        detail_res = state.get("detail_result") or {}
        extracted = detail_res.get("extracted") or {}

        if extracted.get("is_complete") and not extracted.get("is_ambiguous"):
            if state.get("scheduling_completed"):
                return END
            return "decision"

        # Incomplete or ambiguous -> pause and wait for clarification
        return END

    def _after_rag(self, state: VoiceAgentState) -> str:
        if state.get("human_handoff_required"):
            return "human_handoff"
        return END

    def _after_decision(self, state: VoiceAgentState) -> str:
        if state.get("human_handoff_required"):
            return "human_handoff"
        return END

    # -------- Nodes --------

    def _calling_node(self, state: VoiceAgentState) -> dict[str, Any]:
        result = self.calling_agent.handle_call(
            self.session,
            CallSimulationInput(
                visit_id=state["visit_id"],
                dtmf_input=state.get("dtmf_input"),
                raw_message=state.get("raw_message"),
                no_answer=bool(state.get("no_answer")),
            ),
        )
        retry_count = state.get("retry_count", 0)
        if result.response_status in ("invalid_input", "no_answer"):
            retry_count += 1

        max_retries = state.get("max_retries", DEFAULT_MAX_RETRIES)
        handoff_required = result.next_action == "escalate_human" or (
            result.next_action == "retry_call" and retry_count >= max_retries
        )
        handoff_reason = None
        if handoff_required:
            handoff_reason = f"Calling failed ({result.response_status}) after {result.attempt_number} attempt(s)."

        # If customer changed mind / cancelled after earlier scheduling, allow decision_node to re-run
        scheduling_completed = state.get("scheduling_completed", False)
        if result.slot_freed:
            scheduling_completed = False

        status = "awaiting_input"
        if result.do_not_call:
            status = "stopped_dnc"
        elif handoff_required:
            status = "escalated_human"

        return {
            "calling_result": result.model_dump(mode="json"),
            "retry_count": retry_count,
            "do_not_call": result.do_not_call,
            "human_handoff_required": handoff_required,
            "handoff_reason": handoff_reason,
            "scheduling_completed": scheduling_completed,
            "awaiting_customer_input": result.next_action in ("collect_details", "retry_call") and not handoff_required,
            "current_step": "calling",
            "response_message": result.agent_prompt,
            "status": status,
        }

    def _detail_node(self, state: VoiceAgentState) -> dict[str, Any]:
        result = self.detail_agent.extract_details(
            self.session,
            DetailExtractionInput(
                visit_id=state["visit_id"],
                customer_message=state.get("raw_message") or "",
                preferred_language=state.get("preferred_language"),  # type: ignore[arg-type]
            ),
        )
        extracted = result.extracted
        handoff_required = bool(extracted.urgency_flag or extracted.human_escalation_required)
        handoff_reason = None
        if extracted.urgency_flag:
            handoff_reason = f"Urgent safety hazard detected: {extracted.appliance_problem or 'safety risk'}."
        elif extracted.human_escalation_required:
            handoff_reason = "Detail extraction requires human review."

        if extracted.clarification_question:
            reply = extracted.clarification_question
        elif extracted.is_complete:
            reply = "Got all required details. Proceeding to schedule your technician."
        else:
            reply = "Thanks! Could you share the remaining missing details?"

        return {
            "detail_result": result.model_dump(mode="json"),
            "urgency_flag": extracted.urgency_flag,
            "human_handoff_required": handoff_required,
            "handoff_reason": handoff_reason,
            "awaiting_customer_input": not extracted.is_complete and not handoff_required,
            "current_step": "detail",
            "response_message": reply,
            "status": "escalated_human" if handoff_required else "awaiting_input",
        }

    def _rag_node(self, state: VoiceAgentState) -> dict[str, Any]:
        question = (state.get("faq_question") or state.get("raw_message") or "").strip()
        language = state.get("preferred_language") or "english"
        result = self.rag_service.answer_question(
            self.session,
            RagQueryInput(question=question, language=language),
        )
        handoff_required = bool(result.needs_human_escalation)
        handoff_reason = (
            f"Knowledge base could not verify answer for: '{question}' ({result.reason})"
            if handoff_required
            else None
        )
        return {
            "rag_result": result.model_dump(mode="json"),
            "human_handoff_required": handoff_required,
            "handoff_reason": handoff_reason,
            "awaiting_customer_input": not handoff_required,
            "current_step": "rag",
            "response_message": result.answer,
            "status": "escalated_human" if handoff_required else "completed",
        }

    def _decision_node(self, state: VoiceAgentState) -> dict[str, Any]:
        # Duplicate scheduling guard when resuming an already-scheduled conversation
        if state.get("scheduling_completed") and state.get("decision_result"):
            return {
                "current_step": "decision",
                "response_message": state["decision_result"].get("decision_reason", "Visit is already scheduled."),
                "status": "completed",
            }

        result = self.decision_agent.process_visit(self.session, state["visit_id"])
        escalated_outcomes = ("urgent_escalated", "full_slot_alternatives", "skill_mismatch_escalated")
        handoff_required = result.outcome in escalated_outcomes
        handoff_reason = result.decision_reason if handoff_required else None

        return {
            "decision_result": result.model_dump(mode="json"),
            "scheduling_completed": result.outcome in ("assigned", "waiting_list_assigned", "cancelled_no_replacement"),
            "human_handoff_required": handoff_required,
            "handoff_reason": handoff_reason,
            "awaiting_customer_input": False,
            "current_step": "decision",
            "response_message": result.decision_reason,
            "status": "escalated_human" if handoff_required else "completed",
        }

    def _human_handoff_node(self, state: VoiceAgentState) -> dict[str, Any]:
        reason = state.get("handoff_reason") or "Escalated to human coordinator for manual review."
        return {
            "current_step": "human_handoff",
            "human_handoff_required": True,
            "awaiting_customer_input": False,
            "handoff_reason": reason,
            "response_message": f"Escalated to human coordinator: {reason}",
            "status": "escalated_human",
        }

    def _build_graph(self):
        builder = StateGraph(VoiceAgentState)

        builder.add_node("calling", self._calling_node)
        builder.add_node("detail", self._detail_node)
        builder.add_node("rag", self._rag_node)
        builder.add_node("decision", self._decision_node)
        builder.add_node("human_handoff", self._human_handoff_node)

        builder.add_conditional_edges(
            START,
            self._entry_router,
            {
                "calling": "calling",
                "detail": "detail",
                "rag": "rag",
                "stop_dnc": END,
            },
        )
        builder.add_conditional_edges(
            "calling",
            self._after_calling,
            {
                "detail": "detail",
                "decision": "decision",
                "human_handoff": "human_handoff",
                END: END,
            },
        )
        builder.add_conditional_edges(
            "detail",
            self._after_detail,
            {
                "decision": "decision",
                "human_handoff": "human_handoff",
                END: END,
            },
        )
        builder.add_conditional_edges(
            "rag",
            self._after_rag,
            {
                "human_handoff": "human_handoff",
                END: END,
            },
        )
        builder.add_conditional_edges(
            "decision",
            self._after_decision,
            {
                "human_handoff": "human_handoff",
                END: END,
            },
        )
        builder.add_edge("human_handoff", END)

        return builder.compile(checkpointer=self.checkpointer)

    def run_turn(
        self,
        *,
        visit_id: int,
        thread_id: str,
        dtmf_input: str | None = None,
        raw_message: str | None = None,
        faq_question: str | None = None,
        no_answer: bool = False,
        preferred_language: str | None = None,
        max_retries: int = DEFAULT_MAX_RETRIES,
    ) -> VoiceAgentState:
        """Execute one stateful conversation turn under a persistent LangGraph thread_id."""
        turn_input: VoiceAgentState = {
            "visit_id": visit_id,
            "thread_id": thread_id,
            "dtmf_input": dtmf_input,
            "raw_message": raw_message,
            "faq_question": faq_question,
            "no_answer": no_answer,
            "max_retries": max_retries,
        }
        if preferred_language is not None:
            turn_input["preferred_language"] = preferred_language

        config = {
            "configurable": {"thread_id": thread_id},
            "run_name": f"shramii-visit-{visit_id}",
            "tags": ["shramii", "voice-agent", f"visit:{visit_id}"],
        }
        return self.graph.invoke(turn_input, config=config)
