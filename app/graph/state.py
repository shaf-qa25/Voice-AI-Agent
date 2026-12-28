from typing import Any, TypedDict


class CallingGraphState(TypedDict, total=False):
    """LangGraph TypedDict state contract for the v2 Calling Agent subgraph."""

    call_id: str
    customer_context: dict[str, Any]
    booking_context: dict[str, Any]
    conversation_status: str
    retry_count: int
    max_retries: int
    dnc_requested: bool
    dnc_reason: str | None
    conversation_history: list[dict[str, Any]]
    last_customer_response: dict[str, Any] | None
    calling_decision: dict[str, Any] | None
    requires_human_review: bool
    reason: str | None


class DetailGraphState(TypedDict, total=False):
    """LangGraph TypedDict state contract for the v2 Detail Agent subgraph."""

    call_id: str
    customer_context: dict[str, Any]
    booking_context: dict[str, Any]
    details: dict[str, Any]
    field_sources: dict[str, str]
    ambiguous_candidates: dict[str, str]
    refused_fields: list[str]
    missing_fields: list[str]
    urgency_flag: bool
    urgency_reason: str | None
    human_escalation_required: bool
    escalation_reason: str | None
    detail_status: str
    turn_count: int
    max_turns: int
    last_asked_field: str | None
    conversation_history: list[dict[str, Any]]
    handoff_payload: dict[str, Any] | None


class DecisionGraphState(TypedDict, total=False):
    """LangGraph TypedDict state contract for the v2 Decision Agent subgraph."""

    call_id: str
    booking_context: dict[str, Any]
    customer_dnc: bool
    calling_decision: dict[str, Any] | None
    detail_handoff: dict[str, Any] | None
    detail_urgency: dict[str, Any] | None
    decision_result: dict[str, Any] | None
    decision_type: str | None
    requires_human_review: bool
    decision_reason: str | None


class VoiceAgentV2State(TypedDict, total=False):
    """Shared LangGraph state connecting B1 Calling, B2 Detail, and B3 Decision services."""

    # Session & turn identifiers
    call_id: str
    visit_id: int
    reference_date: str
    max_retries: int
    max_detail_turns: int

    # Current turn inputs
    raw_message: str | None
    dtmf_input: str | None
    no_answer: bool
    message_id: str | None

    # Control flow & safety flags
    current_stage: str  # calling | detail | decision | human_escalation | done
    status: str  # awaiting_input | awaiting_retry | completed | escalated_human | stopped_dnc
    awaiting_customer_input: bool
    dnc_requested: bool
    urgency_flag: bool
    requires_human_review: bool
    escalation_reason: str | None

    # Serialized B1/B2/B3 payloads (JSON-safe for checkpointers)
    calling_state: dict[str, Any] | None
    calling_result: dict[str, Any] | None
    rag_result: dict[str, Any] | None
    detail_state: dict[str, Any] | None
    detail_result: dict[str, Any] | None
    detail_handoff: dict[str, Any] | None
    detail_urgency: dict[str, Any] | None
    decision_result: dict[str, Any] | None

    # Warnings & user-facing reply
    warnings: list[str]
    response_message: str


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
