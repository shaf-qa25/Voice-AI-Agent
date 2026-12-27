from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

CallResponseStatus = Literal[
    "confirmed",
    "cancelled",
    "reschedule_requested",
    "invalid_input",
    "no_answer",
    "changed_mind",
    "do_not_call",
]

NextAction = Literal[
    "collect_details",
    "reallocate_slot",
    "retry_call",
    "escalate_human",
    "stop_contact",
]


class CallSimulationInput(BaseModel):
    """Input payload for simulating one outbound call turn with Agent 1."""

    visit_id: int = Field(..., gt=0)
    dtmf_input: str | None = Field(default=None, description="Keypad press: '1', '2', '3', or invalid key like '7'")
    raw_message: str | None = Field(default=None, description="Optional spoken/text reply from customer")
    no_answer: bool = Field(default=False, description="True if the customer did not pick up the call")
    attempt_number: int | None = Field(default=None, ge=1, description="Auto-incremented from DB if omitted")


class CallingAgentResult(BaseModel):
    """Structured outcome returned by CallingAgent after persisting to Postgres + Mongo."""

    visit_id: int
    customer_id: int
    customer_name: str
    attempt_number: int
    dtmf_input: str | None
    response_status: CallResponseStatus
    visit_status: str
    agent_prompt: str
    changed_mind: bool = False
    do_not_call: bool = False
    slot_freed: bool = False
    next_action: NextAction
    call_response_id: int | None = None
    transcript_id: str | None = None
    timestamp: datetime
