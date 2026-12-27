from typing import Any, TypedDict


class VoiceAgentState(TypedDict, total=False):
    """Shared typed state passed across all LangGraph workflow nodes."""

    # Identifiers & session
    visit_id: int
    thread_id: str

    # Current turn inputs
    dtmf_input: str | None
    raw_message: str | None
    faq_question: str | None
    no_answer: bool
    preferred_language: str | None

    # Control flow & safety guards
    retry_count: int
    max_retries: int
    current_step: str
    awaiting_customer_input: bool
    do_not_call: bool
    urgency_flag: bool
    human_handoff_required: bool
    handoff_reason: str | None
    scheduling_completed: bool

    # Serialized outputs from each agent/service
    calling_result: dict[str, Any] | None
    detail_result: dict[str, Any] | None
    rag_result: dict[str, Any] | None
    decision_result: dict[str, Any] | None

    # User-facing status & reply
    response_message: str
    status: str  # awaiting_input | completed | escalated_human | stopped_dnc
